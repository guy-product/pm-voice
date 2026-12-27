"""Read calls, emails, Slack exports and ticket files into one document list.

Every reader returns Doc objects: who said what, when, for which account.
Standard library only.
"""
from __future__ import annotations

import csv
import email
import email.policy
import email.utils
import hashlib
import html.parser
import json
import mailbox
import os
import re
from collections import Counter
from dataclasses import dataclass, field, asdict
from datetime import datetime, timezone
from pathlib import Path

DATE_RE = re.compile(r"(20\d\d-\d\d-\d\d)")
EMAIL_RE = re.compile(r"[\w.+'-]+@[\w.-]+")
HEADER_RE = re.compile(r"^(title|date|attendees|participants|account|customer|source|kind)\s*:\s*(.*)$", re.I)
SPEAKER_RE = re.compile(r"^\s*([^\W\d_][^:\n]{0,60}?)\s*:\s+(.+)$")
VTT_VOICE_RE = re.compile(r"^<v\s+([^>]+)>(.*?)(?:</v>)?$")
VTT_TIME_RE = re.compile(r"^(\d\d:)?\d\d:\d\d[.,]\d{3}\s+-->")

KIND_BY_EXT = {
    ".vtt": "call", ".srt": "call", ".txt": "call", ".md": "call", ".json": "call",
    ".eml": "email", ".mbox": "email", ".csv": "ticket",
}
# A connector saves every record as .json, so a file that names no kind takes it from its connector.
KIND_BY_CONNECTOR = {"slack": "slack", "gmail": "email", "outlook": "email", "zendesk": "ticket", "intercom": "ticket"}


@dataclass
class Turn:
    speaker: str
    text: str
    at: str = ""
    email: str = ""  # the speaker's address when the source gives one; the name alone cannot show whose side they are on


@dataclass
class Doc:
    id: str
    kind: str
    path: str
    title: str
    date: str
    account: str = ""
    account_how: str = ""
    participants: list[str] = field(default_factory=list)
    turns: list[Turn] = field(default_factory=list)
    connector: str = ""
    hash: str = ""
    date_raw: str = ""  # a date the source gives in a form that could not be read
    numbered: str = ""  # set when the id holds a position in the file: the id without that number
    notes: list[str] = field(default_factory=list)  # what ingest must tell the user about this document

    def text(self) -> str:
        return "\n".join(f"{t.speaker}: {t.text}" if t.speaker else t.text for t in self.turns)

    def to_json(self) -> dict:
        d = asdict(self)
        d["turns"] = [asdict(t) for t in self.turns]
        return d

    @staticmethod
    def from_json(d: dict) -> "Doc":
        turns = [Turn(**t) for t in d.get("turns", [])]
        return Doc(**{**d, "turns": turns})


def slug(s: str, n: int = 60) -> str:
    s = re.sub(r"[^a-zA-Z0-9]+", "-", s).strip("-").lower()
    return s[:n] or "doc"


def finish(doc: Doc, rel: str) -> Doc:
    h = hashlib.sha256((doc.title + doc.date + doc.text()).encode("utf-8")).hexdigest()
    doc.hash = h[:16]
    doc.id = f"{slug(Path(rel).stem, 50)}-{h[:6]}"
    if not doc.date:
        m = DATE_RE.search(rel)
        doc.date = m.group(1) if m else ""
    known: dict[str, set] = {}
    for p in doc.participants:
        m = EMAIL_RE.search(p)
        if m:
            known.setdefault(re.split(r"[<(]", p)[0].strip(' "').lower(), set()).add(m.group(0))
    for t in doc.turns:
        found = known.get(t.speaker.lower(), ())
        if not t.email and len(found) == 1:
            t.email = next(iter(found))
    return doc


def row_base(stem: str) -> str:
    """The id prefix that finish() gives a numbered entry of this file, without the number."""
    return re.sub(r"-1?$", "", slug(Path(f"{stem}-1").stem, 50))


def with_email(name: str, addr: str) -> str:
    return f"{name} <{addr}>" if name and addr and addr not in name else name or addr


def match_speaker(line: str):
    """A 'Name: text' line. The name starts with a capital, or with a letter of a script that has no capitals."""
    m = SPEAKER_RE.match(line)
    return m if m and not m.group(1)[0].islower() else None


# ---------- transcripts ----------

def is_cue_id(lines: list[str], i: int) -> bool:
    """The line above a cue's timing line. A number inside the text of a cue is something the speaker said."""
    alone = i == 0 or not lines[i - 1]
    if i + 1 < len(lines) and "-->" in lines[i + 1]:
        return alone or lines[i].isdigit()
    return alone and lines[i].isdigit() and "-->" in next((x for x in lines[i + 1:] if x), "")


def read_vtt(path: Path) -> tuple[dict, list[Turn]]:
    meta: dict = {}
    turns: list[Turn] = []
    at = ""
    lines = [raw.strip() for raw in path.read_text(encoding="utf-8-sig").splitlines()]
    # Without <v Name> tags, a cue can still open with "Name: text" (Zoom). A label counts as a name when each of its
    # words starts with a capital or it comes back, so "The problem is: ..." in plain captions stays text.
    tagged = any(VTT_VOICE_RE.match(x) for x in lines)
    labels = Counter(m.group(1) for m in map(match_speaker, lines) if m and len(m.group(1).split()) <= 6)
    for i, line in enumerate(lines):
        if not line or line == "WEBVTT" or is_cue_id(lines, i) and not line.startswith("NOTE"):
            continue
        if not at and re.match(r"(WEBVTT|Kind:|Language:)", line):
            continue
        if line.startswith("NOTE"):
            note = line[4:].strip()
            m = re.search(r"Attendees:\s*(.*)$", note)
            if m:
                meta["attendees"] = split_people(m.group(1))
                note = note[: m.start()].strip().rstrip(".")
            if note and "title" not in meta:
                meta["title"] = note
            continue
        if VTT_TIME_RE.match(line):
            at = line.split("-->")[0].strip()
            continue
        m = VTT_VOICE_RE.match(line)
        if not m and not tagged:
            m = match_speaker(line)
            if m and labels[m.group(1)] < 2 and (not labels[m.group(1)] or any(w[0].islower() for w in m.group(1).split())):
                m = None
        if m:
            turns.append(Turn(m.group(1).strip(), m.group(2).strip(), at))
        elif turns and not turns[-1].at == "" and turns[-1].at == at:
            turns[-1].text += " " + line
        else:
            turns.append(Turn("", line, at))
    return meta, turns


def read_srt(path: Path) -> tuple[dict, list[Turn]]:
    turns: list[Turn] = []
    at = ""
    lines = [raw.strip() for raw in path.read_text(encoding="utf-8-sig").splitlines()]
    for i, line in enumerate(lines):
        if not line or is_cue_id(lines, i):
            continue
        if "-->" in line:
            at = line.split("-->")[0].strip()
            continue
        m = match_speaker(line)
        if m:
            turns.append(Turn(m.group(1), m.group(2), at))
        elif at and turns and turns[-1].at == at:
            turns[-1].text += " " + line
        else:
            turns.append(Turn("", line, at))
    return {}, turns


def split_people(s: str) -> list[str]:
    out, depth, cur = [], 0, ""
    for ch in s:
        if ch == "(":
            depth += 1
        elif ch == ")":
            depth -= 1
        if ch in ",;" and depth == 0:
            out.append(cur.strip())
            cur = ""
        else:
            cur += ch
    if cur.strip():
        out.append(cur.strip())
    return [p for p in out if p]


def read_text(path: Path) -> tuple[dict, list[Turn]]:
    meta: dict = {}
    turns: list[Turn] = []
    in_header = True
    for raw in path.read_text(encoding="utf-8-sig").splitlines():
        line = raw.rstrip()
        if not line.strip():
            in_header = False if turns else in_header
            continue
        h = HEADER_RE.match(line) if in_header else None
        if h:
            key, val = h.group(1).lower(), h.group(2).strip()
            if key in ("attendees", "participants"):
                meta["attendees"] = split_people(val)
            elif key == "customer":  # an account header or the customer speaking: keep it as both
                meta[key] = val
                if val:
                    turns.append(Turn(h.group(1), val))
            else:
                meta[key] = val
            continue
        in_header = False
        m = match_speaker(line)
        if m and len(m.group(1).split()) <= 6:
            turns.append(Turn(m.group(1).strip(), m.group(2).strip()))
        elif turns:
            turns[-1].text += " " + line.strip()
        else:
            turns.append(Turn("", line.strip()))
    return meta, turns


def read_json_calls(path: Path) -> list[tuple[dict, list[Turn]]]:
    """One transcript per file, or every call of a Gong export."""
    data = json.loads(path.read_text(encoding="utf-8-sig"))
    if isinstance(data, list):
        data = {"transcript": data}
    calls = data.get("callTranscripts")
    if not isinstance(calls, list) or len(calls) < 2:
        return [read_json_transcript(data)]
    out = []
    for call in calls:
        own = call.get("metaData") or {}
        meta, turns = read_json_transcript({
            **data, "callTranscripts": [call],
            "title": call.get("title") or own.get("title") or data.get("title"),
            "date": call.get("date") or own.get("started") or own.get("scheduled") or data.get("date")})
        out.append(({**meta, "call_id": str(call.get("callId") or "")}, turns))
    return out


def read_json_transcript(data: dict) -> tuple[dict, list[Turn]]:
    # Gong: {"callTranscripts": [{"callId", "transcript": [{"speakerId", "sentences": [...]}]}]}, with an optional
    # "parties" list ({"speakerId", "name", "affiliation"}) copied in from the calls API
    if isinstance(data.get("callTranscripts"), list) and data["callTranscripts"]:
        call = data["callTranscripts"][0]
        meta_src = data.get("metaData") or call.get("metaData") or {}
        data = {**data, **call, "title": data.get("title") or meta_src.get("title"),
                "date": data.get("date") or meta_src.get("started") or meta_src.get("scheduled")}
    names, emails = {}, {}
    parties = data.get("parties") or []
    for party in parties:
        if party.get("speakerId"):
            names[str(party["speakerId"])] = party.get("name") or party.get("emailAddress") or str(party["speakerId"])
            emails[str(party["speakerId"])] = party.get("emailAddress") or ""
    meta = {k: data.get(k) for k in ("title", "date", "account", "kind", "connector") if data.get(k)}
    people = data.get("attendees") or data.get("participants") or parties
    people = [p if isinstance(p, str) else with_email(p.get("name") or "", p.get("email") or p.get("emailAddress") or "")
              for p in people]
    meta["attendees"] = [p for p in people if p]
    turns: list[Turn] = []
    rows = data.get("transcript") or data.get("messages") or data.get("utterances") or []
    if isinstance(rows, str):
        _, turns = read_text_blob(rows)
    for r in rows if isinstance(rows, list) else []:
        spk = r.get("speaker") or r.get("speaker_name") or r.get("user") or r.get("from") or ""
        addr = ""
        if not spk and r.get("speakerId") is not None:
            spk = names.get(str(r["speakerId"]), f"Speaker {r['speakerId']}")
            addr = emails.get(str(r["speakerId"]), "")
        if isinstance(spk, dict):
            addr = spk.get("email") or ""
            spk = spk.get("name") or addr
        text = r.get("text") or r.get("content") or ""
        if not text and r.get("sentences"):
            text = " ".join(s.get("text", "") for s in r["sentences"])
        turns.append(Turn(str(spk).strip(), str(text).strip(), str(r.get("start") or r.get("at") or ""), addr))
    if not turns and data.get("text"):
        _, turns = read_text_blob(data["text"])
    return meta, turns


def read_text_blob(s: str) -> tuple[dict, list[Turn]]:
    turns = []
    for line in s.splitlines():
        m = match_speaker(line)
        if m:
            turns.append(Turn(m.group(1), m.group(2)))
        elif line.strip():
            if turns:
                turns[-1].text += " " + line.strip()
            else:
                turns.append(Turn("", line.strip()))
    return {}, turns


# ---------- email ----------

WROTE_RE = re.compile(r"^On .{5,200}wrote:\s*$", re.I)
HISTORY_RE = re.compile(r"^(-----\s*Original Message|\*?From:\*? .+@)", re.I)
FROM_RE = re.compile(r"^\*?From:\*?\s*\S", re.I)
FROM_NEXT_RE = re.compile(r"^\*?(Sent|Date|To|Cc|Subject):", re.I)


class HtmlText(html.parser.HTMLParser):
    """The text of an HTML email, one line per block, with quoted blocks marked '>' as in a plain-text reply."""
    LINE = {"div", "tr", "li", "ul", "ol", "table", "blockquote", "hr", "pre", "section", "article", "header", "footer"}
    PARA = {"p", "h1", "h2", "h3", "h4", "h5", "h6"}
    HIDDEN = {"style", "script", "title"}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.lines, self.cur, self.quoted, self.hidden, self.pre = [], "", 0, 0, 0

    def flush(self, blank: bool = False) -> None:
        text = self.cur.strip()
        self.cur = ""
        if text or (blank and self.lines and self.lines[-1]):
            self.lines.append(("> " if self.quoted else "") + text if text else "")

    def handle_starttag(self, tag, attrs):
        if tag == "br":
            had = self.cur.strip()
            self.flush()
            if not had:
                self.flush(blank=True)
        elif tag in self.LINE or tag in self.PARA:
            self.flush()
            if tag in self.PARA:
                self.flush(blank=True)
        elif tag in ("td", "th"):
            self.cur += " "
        self.quoted += tag == "blockquote"
        self.pre += tag == "pre"
        self.hidden += tag in self.HIDDEN
        if tag == "body":
            self.hidden = 0

    def handle_endtag(self, tag):
        if tag in self.LINE or tag in self.PARA:
            self.flush()
            if tag in self.PARA:
                self.flush(blank=True)
        if tag == "blockquote":
            self.quoted = max(0, self.quoted - 1)
        elif tag == "pre":
            self.pre = max(0, self.pre - 1)
        elif tag in self.HIDDEN:
            self.hidden = max(0, self.hidden - 1)

    def handle_data(self, data):
        if self.hidden:
            return
        if not self.pre:
            self.cur += re.sub(r"\s+", " ", data)
            return
        for n, line in enumerate(data.split("\n")):
            if n:
                self.flush()
            self.cur += line


def html_text(s: str) -> str:
    p = HtmlText()
    p.feed(s)
    p.close()
    p.flush()
    return "\n".join(p.lines)


def own_text(text: str) -> tuple[str, list[str]]:
    """What the sender wrote: quoted lines go, answers between and below them stay.
    History that carries no '>' marks has no visible end, so there everything after its first line goes."""
    raw = text.splitlines()
    lines = [x.strip() for x in raw]
    out, notes, i = [], [], 0
    while i < len(lines):
        line = lines[i]
        # "On <date>, <name> wrote:" on one line, or wrapped over up to three
        for n in (1, 2, 3):
            joined = " ".join(lines[i:i + n])
            if WROTE_RE.match(joined) and (n == 1 or re.search(r"\d", line)) and all(lines[i:i + n]):
                break
        else:
            n = 0
        if n:
            if next((x for x in lines[i + n:] if x), "").startswith(">"):
                i += n
                continue
            break
        if HISTORY_RE.match(line):
            break
        if FROM_RE.match(line) and any(FROM_NEXT_RE.match(x) for x in [x for x in lines[i + 1:i + 6] if x][:2]):
            break
        if line.startswith(">"):
            i += 1
            # a mail client that wraps a long quoted line leaves its last words unmarked
            if len(line) >= 70 and line[-1] not in ".?!:;" and i < len(lines) and lines[i][:1].islower():
                notes.append(f'took "{lines[i][:80]}" as the end of the quoted line above it, not as the sender\'s words')
                i += 1
            continue
        out.append(raw[i])
        i += 1
    return "\n".join(out).strip(), notes


def email_body(msg) -> tuple[str, list[str]]:
    part = msg.get_body(preferencelist=("plain", "html")) if hasattr(msg, "get_body") else None
    text = part.get_content() if part is not None else (msg.get_payload(decode=True) or b"").decode("utf-8", "replace")
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    if part is not None and part.get_content_type() == "text/html":
        text = html_text(text)
    return own_text(text)


def email_doc(msg, rel: str) -> Doc:
    frm = msg.get("From", "")
    name, addr = email.utils.parseaddr(frm)
    people = [frm] + [a for h in ("To", "Cc") for a in (msg.get_all(h) or [])]
    when = ""
    try:
        dt = email.utils.parsedate_to_datetime(msg.get("Date"))
        when = dt.astimezone(timezone.utc).date().isoformat()
    except Exception:
        pass
    body, notes = email_body(msg)
    paras = [p.strip().replace("\n", " ") for p in re.split(r"\n\s*\n", body) if p.strip()]
    speaker = name or addr
    doc = Doc(id="", kind="email", path=rel, title=str(msg.get("Subject", "")), date=when,
              participants=[p for addrs in people for p in split_people(str(addrs))],
              turns=[Turn(speaker, p, email=addr) for p in paras],
              date_raw="" if when else str(msg.get("Date") or ""), notes=notes)
    return doc


# ---------- slack ----------

def is_slack_export(d: Path) -> bool:
    return (d / "channels.json").exists() or (d / "users.json").exists() and any(p.is_dir() for p in d.iterdir())


def read_slack(root: Path, base: Path, skipped: list[str], other: list) -> list[Doc]:
    users = {}
    if (root / "users.json").exists():
        try:
            for u in json.loads((root / "users.json").read_text(encoding="utf-8")):
                users[u["id"]] = u.get("real_name") or u.get("profile", {}).get("real_name") or u.get("name") or u["id"]
                email_addr = u.get("profile", {}).get("email")
                if email_addr:
                    users[u["id"] + ":email"] = email_addr
        except Exception as e:  # without names nobody can tell the customer from your team
            skipped.append(f"{rel_path(root, base)}: whole Slack export, users.json cannot be read: {type(e).__name__}: {e}")
            return []
    docs = []
    for ch in sorted(p for p in root.iterdir() if p.is_dir()):
        for day in sorted(ch.glob("*.json")):
            try:
                doc = read_slack_day(day, ch.name, users, base)
            except Exception as e:  # one bad file never stops the run
                skipped.append(f"{rel_path(day, base)}: {type(e).__name__}: {e}")
                continue
            if doc:
                docs.append(doc)
            else:
                other.append(("no_words", rel_path(day, base)))
    return docs


def read_slack_day(day: Path, channel: str, users: dict, base: Path) -> Doc | None:
    msgs = json.loads(day.read_text(encoding="utf-8"))
    turns, people = [], set()
    for m in msgs:
        if m.get("subtype") in ("channel_join", "channel_leave", "bot_message"):
            continue
        uid = m.get("user", "")
        who = m.get("user_profile", {}).get("real_name") or users.get(uid, uid)
        at = ""
        try:
            at = datetime.fromtimestamp(float(m.get("ts", 0)), timezone.utc).strftime("%H:%M")
        except Exception:
            pass
        text = re.sub(r"<@(\w+)>", lambda x: "@" + users.get(x.group(1), x.group(1)), m.get("text", ""))
        addr = users.get(uid + ":email", "")
        turns.append(Turn(who, text.strip(), at, addr))
        people.add(who)
        if addr:
            people.add(addr)
    if not turns:
        return None
    dated = DATE_RE.fullmatch(day.stem)
    return Doc(id="", kind="slack", path=rel_path(day, base), title=f"#{channel}", date=day.stem if dated else "",
               date_raw="" if dated else day.stem, participants=sorted(people), turns=turns)


# ---------- csv ----------

def pick(row: dict, *names: str) -> str:
    low = {k.lower().strip(): v for k, v in row.items() if k}
    for n in names:
        if low.get(n):
            return str(low[n]).strip()
    return ""


def read_csv(path: Path, rel: str, kind: str) -> list[Doc]:
    docs = []
    with path.open(encoding="utf-8-sig", newline="") as f:
        for i, row in enumerate(csv.DictReader(f)):
            body = pick(row, "body", "description", "text", "comment", "notes", "message", "content")
            subject = pick(row, "subject", "title", "summary", "name")
            who = pick(row, "requester", "author", "from", "email", "user", "reporter")
            addr = pick(row, "email", "requester_email", "requester email", "author_email", "from_email")
            addr = addr if "@" in addr else ""
            own_id = pick(row, "id", "ticket", "key", "number")
            rid = own_id or str(i + 1)
            date = pick(row, "date", "created", "created_at", "createdat", "timestamp")
            m = DATE_RE.search(date)
            turns = [Turn(who, subject, email=addr)] if subject else []
            if body:
                turns.append(Turn(who, body, email=addr))
            doc = Doc(id="", kind=kind, path=f"{rel}#{rid}", title=subject or own_id or Path(rel).stem, date=m.group(1) if m else "",
                      account=pick(row, "account", "customer", "company", "organization", "org"),
                      participants=[with_email(who, addr)] if who else [], turns=turns,
                      date_raw="" if m else date, numbered="" if own_id else row_base(Path(rel).stem))
            if doc.account:
                doc.account_how = "column"
            docs.append(finish(doc, f"{Path(rel).stem}-{rid}"))
    return docs


# ---------- walk ----------

def rel_path(path: Path, base: Path) -> str:
    """The path as the report shows it: from the workspace, also for a source folder outside it."""
    try:
        return Path(os.path.relpath(path, base)).as_posix()
    except ValueError:  # another drive
        return path.as_posix()


def read_file(path: Path, base: Path, kind: str | None, skipped: list[str], connector: str = "") -> list[Doc]:
    rel = rel_path(path, base)
    ext = path.suffix.lower()
    k = kind or KIND_BY_EXT.get(ext)
    if not k:
        return []
    if ext == ".csv":
        return read_csv(path, rel, kind or "ticket")
    if ext == ".eml":
        with path.open("rb") as f:
            msg = email.message_from_binary_file(f, policy=email.policy.default)
        d = email_doc(msg, rel)
        d.kind = kind or "email"
        return [finish(d, rel)]
    if ext == ".mbox":
        out = []
        box = mailbox.mbox(str(path), create=False)
        msgs = list(box)
        box.close()
        for i, m in enumerate(msgs):
            try:  # one bad message never drops the mailbox
                m2 = email.message_from_bytes(m.as_bytes(), policy=email.policy.default)
                d = email_doc(m2, f"{rel}#{i + 1}")
            except Exception as e:
                skipped.append(f"{rel}#{i + 1}: {type(e).__name__}: {e}")
                continue
            d.kind = kind or "email"
            d.numbered = row_base(path.stem)
            out.append(finish(d, f"{path.stem}-{i + 1}"))
        return out
    if ext == ".vtt":
        calls = [read_vtt(path)]
    elif ext == ".srt":
        calls = [read_srt(path)]
    elif ext == ".json":
        calls = read_json_calls(path)
    else:
        calls = [read_text(path)]
    if not any(turns for _, turns in calls):
        return []
    docs = []
    for i, (meta, turns) in enumerate(calls):
        num = (meta.get("call_id") or str(i + 1)) if len(calls) > 1 else ""
        raw = str(meta.get("date") or "")
        read = DATE_RE.search(raw)
        k2 = meta.get("kind") or kind or KIND_BY_CONNECTOR.get(str(meta.get("connector") or connector).lower()) or k
        doc = Doc(id="", kind=str(k2).lower(), path=f"{rel}#{num}" if num else rel, title=meta.get("title") or path.stem,
                  date=(read or DATE_RE.search(rel) or [""])[0], date_raw="" if read else raw,
                  participants=meta.get("attendees", []), turns=turns, connector=meta.get("connector", ""),
                  numbered=row_base(path.stem) if num and not meta.get("call_id") else "")
        if meta.get("account") or meta.get("customer"):
            doc.account = meta.get("account") or meta.get("customer")
            doc.account_how = "header"
        docs.append(finish(doc, f"{path.stem}-{num}" if num else rel))
    return docs


NO_SOURCE = {"thumbs.db", "desktop.ini"}
# the lists Slack puts next to the channel folders of an export
SLACK_OWN = {f"{n}.json" for n in ("users", "org_users", "external_users", "channels", "groups", "dms", "mpims", "integration_logs",
                                   "canvases", "lists", "files", "huddle_transcripts", "workflows", "teams")}
# why a file of the sources is not counted, and the words ingest, the summary and the report use for it
LEFT_OUT = {
    "type": ("a type ingest does not read", "Files of a type ingest does not read, so not counted"),
    "slack": ("inside a Slack export, not read", "Files inside a Slack export, not read"),
    "no_words": ("a Slack day with only join, leave or bot messages", "Slack days with only join, leave or bot messages, so not counted"),
}


def no_source(p: Path) -> bool:
    """A file the system or an editor left behind, which nobody put there to be read."""
    return p.name.startswith((".", "~$")) or p.name.lower() in NO_SOURCE


def is_text(path: Path) -> bool:
    data = path.read_bytes()
    if b"\0" in data or data.startswith(b"%PDF"):
        return False
    try:
        data.decode("utf-8-sig")
    except UnicodeDecodeError:
        return False
    return True


def beside_slack(root: Path, others: set[Path], depth: int = 0) -> list[tuple[str, Path]]:
    """Every file in a Slack export that read_slack does not open and Slack did not write, with why it is left out."""
    found = []
    for p in sorted(root.iterdir()):
        ext = p.suffix.lower()
        if no_source(p) or p.resolve() in others or depth == 0 and p.name.lower() in SLACK_OWN:
            continue
        if p.is_dir():
            found += beside_slack(p, others, depth + 1)
        elif depth != 1 or ext != ".json":  # a channel folder's own .json files are its days
            found.append(("slack" if ext in KIND_BY_EXT else "type", p))
    return found


def by_type(other: list) -> list[dict]:
    """The files left out by reason and extension, the most frequent first."""
    groups: dict[tuple[str, str], list[str]] = {}
    for why, p in sorted(map(tuple, other)):
        groups.setdefault((why, Path(p).suffix.lower() or "no extension"), []).append(p)
    order = list(LEFT_OUT)
    return [{"why": why, "ext": ext, "paths": paths} for (why, ext), paths in
            sorted(groups.items(), key=lambda g: (order.index(g[0][0]), -len(g[1]), g[0][1]))]


def settle_ids(docs: list[Doc], read: dict) -> None:
    """Keep the id a numbered entry was read under when its place in the file shifts, and make every id unique.
    read: the ids Claude has a reading for, each with the text hash it was read at (None: not recorded)."""
    used = set()
    for d in docs:
        if d.numbered:
            pat = re.compile(re.escape(d.numbered) + r"(-\d*)?-" + d.hash[:6])
            old = [i for i, h in read.items() if i not in used and h in (None, d.hash) and pat.fullmatch(i)]
            if old:
                d.id = min(old, key=lambda i: (len(i), i))
        own, n = d.id, 2
        while d.id in used:
            d.id = f"{own}-{n}"
            n += 1
        used.add(d.id)


def collect(base: Path, sources: list[dict], account_of=None, read: dict | None = None,
            other: list | None = None, own: tuple[Path, ...] = ()) -> tuple[list[Doc], list[str]]:
    """account_of(doc) names the account a document belongs to, so the same text sent by two accounts counts for both.
    other: takes (why, path) for every file left out, why a key of LEFT_OUT. own: the files build writes, never a source."""
    other = [] if other is None else other
    mine = {p.resolve() for p in own}
    docs: list[Doc] = []
    skipped: list[str] = []
    base = base.resolve()  # a symlinked or ".." path must match the resolved source folders below
    roots = [(base / src.get("path", "sources")).resolve() for src in sources]
    done = set()
    for src, root in zip(sources, roots):
        if root in done:
            continue
        done.add(root)
        kind = src.get("kind")
        # a folder with its own entry in sources is read by that entry, with its kind and connector
        others = {r for r in roots if r != root}
        if not root.exists():
            skipped.append(f"{src.get('path')}: folder not found")
            continue
        stack = [root]
        while stack:
            d = stack.pop()
            if d.is_dir() and is_slack_export(d):
                for doc in read_slack(d, base, skipped, other):
                    if src.get("connector"):
                        doc.connector = src["connector"]
                    docs.append(finish(doc, f"{doc.title.lstrip('#')}-{doc.date}"))
                other += [(why, rel_path(p, base)) for why, p in beside_slack(d, others | mine)]
                continue
            if d.is_file():
                files = [d]
            else:
                files = sorted(p for p in d.iterdir() if not no_source(p))
            for p in files:
                if p.resolve() in others | mine:
                    continue
                if p.is_dir():
                    stack.append(p)
                    continue
                before = len(skipped)
                try:
                    # a folder with a kind reads plain text of any extension
                    if p.suffix.lower() not in KIND_BY_EXT and not (kind and is_text(p)):
                        other.append(("type", rel_path(p, base)))
                        continue
                    got = read_file(p, base, kind, skipped, src.get("connector", ""))
                except Exception as e:  # one bad file never stops the run
                    skipped.append(f"{rel_path(p, base)}: {type(e).__name__}: {e}")
                    continue
                if not got and len(skipped) == before:
                    skipped.append(f"{rel_path(p, base)}: no readable text")
                for doc in got:
                    if src.get("connector") and not doc.connector:
                        doc.connector = src["connector"]
                docs.extend(got)
    seen, unique = {}, []
    for d in docs:
        if not any(t.text for t in d.turns):
            why = "nothing the sender wrote, only quoted history or an attachment" if d.kind == "email" else "no readable text"
            skipped.append(f"{d.path}: {why}")
            continue
        key = (d.hash, (account_of(d) if account_of else "") or d.account)
        if key in seen:
            skipped.append(f"{d.path}: same text as {seen[key]}, counted once")
            continue
        seen[key] = d.path
        unique.append(d)
    settle_ids(unique, read or {})
    return unique, skipped
