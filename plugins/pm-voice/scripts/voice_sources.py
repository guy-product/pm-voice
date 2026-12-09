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
import json
import mailbox
import os
import re
from dataclasses import dataclass, field, asdict
from datetime import datetime, timezone
from pathlib import Path

DATE_RE = re.compile(r"(20\d\d-\d\d-\d\d)")
HEADER_RE = re.compile(r"^(title|date|attendees|participants|account|customer|source|kind)\s*:\s*(.*)$", re.I)
SPEAKER_RE = re.compile(r"^\s*([A-Z][^:\n]{0,60}?)\s*:\s+(.+)$")
VTT_VOICE_RE = re.compile(r"^<v\s+([^>]+)>(.*?)(?:</v>)?$")
VTT_TIME_RE = re.compile(r"^(\d\d:)?\d\d:\d\d[.,]\d{3}\s+-->")

KIND_BY_EXT = {
    ".vtt": "call", ".srt": "call", ".txt": "call", ".md": "call", ".json": "call",
    ".eml": "email", ".mbox": "email", ".csv": "ticket",
}


@dataclass
class Turn:
    speaker: str
    text: str
    at: str = ""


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
    return doc


# ---------- transcripts ----------

def read_vtt(path: Path) -> tuple[dict, list[Turn]]:
    meta: dict = {}
    turns: list[Turn] = []
    at = ""
    for raw in path.read_text(encoding="utf-8-sig").splitlines():
        line = raw.strip()
        if not line or line == "WEBVTT" or line.isdigit():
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
    for raw in path.read_text(encoding="utf-8-sig").splitlines():
        line = raw.strip()
        if not line or line.isdigit():
            continue
        if "-->" in line:
            at = line.split("-->")[0].strip()
            continue
        m = SPEAKER_RE.match(line)
        turns.append(Turn(m.group(1), m.group(2), at) if m else Turn("", line, at))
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
            else:
                meta[key] = val
            continue
        in_header = False
        m = SPEAKER_RE.match(line)
        if m and len(m.group(1).split()) <= 6:
            turns.append(Turn(m.group(1).strip(), m.group(2).strip()))
        elif turns:
            turns[-1].text += " " + line.strip()
        else:
            turns.append(Turn("", line.strip()))
    return meta, turns


def read_json_transcript(path: Path) -> tuple[dict, list[Turn]]:
    data = json.loads(path.read_text(encoding="utf-8-sig"))
    if isinstance(data, list):
        data = {"transcript": data}
    # Gong: {"callTranscripts": [{"callId", "transcript": [{"speakerId", "sentences": [...]}]}]}, with an optional
    # "parties" list ({"speakerId", "name", "affiliation"}) copied in from the calls API
    if isinstance(data.get("callTranscripts"), list) and data["callTranscripts"]:
        call = data["callTranscripts"][0]
        meta_src = data.get("metaData") or call.get("metaData") or {}
        data = {**data, **call, "title": data.get("title") or meta_src.get("title"),
                "date": data.get("date") or meta_src.get("started") or meta_src.get("scheduled")}
    names = {}
    for party in data.get("parties") or []:
        if party.get("speakerId"):
            names[str(party["speakerId"])] = party.get("name") or party.get("emailAddress") or str(party["speakerId"])
    meta = {k: data.get(k) for k in ("title", "date", "account", "kind", "connector") if data.get(k)}
    people = data.get("attendees") or data.get("participants") or []
    meta["attendees"] = [p if isinstance(p, str) else (p.get("name") or p.get("email") or "") for p in people] or list(names.values())
    turns: list[Turn] = []
    rows = data.get("transcript") or data.get("messages") or data.get("utterances") or []
    if isinstance(rows, str):
        _, turns = read_text_blob(rows)
    for r in rows if isinstance(rows, list) else []:
        spk = r.get("speaker") or r.get("speaker_name") or r.get("user") or r.get("from") or ""
        if not spk and r.get("speakerId") is not None:
            spk = names.get(str(r["speakerId"]), f"Speaker {r['speakerId']}")
        if isinstance(spk, dict):
            spk = spk.get("name", "")
        text = r.get("text") or r.get("content") or ""
        if not text and r.get("sentences"):
            text = " ".join(s.get("text", "") for s in r["sentences"])
        turns.append(Turn(str(spk).strip(), str(text).strip(), str(r.get("start") or r.get("at") or "")))
    if not turns and data.get("text"):
        _, turns = read_text_blob(data["text"])
    return meta, turns


def read_text_blob(s: str) -> tuple[dict, list[Turn]]:
    turns = []
    for line in s.splitlines():
        m = SPEAKER_RE.match(line)
        if m:
            turns.append(Turn(m.group(1), m.group(2)))
        elif line.strip():
            if turns:
                turns[-1].text += " " + line.strip()
            else:
                turns.append(Turn("", line.strip()))
    return {}, turns


# ---------- email ----------

QUOTED_RE = re.compile(r"^(>|On .{5,200}wrote:\s*$|-----\s*Original Message|From: .+@)", re.I)


def email_body(msg) -> str:
    part = msg.get_body(preferencelist=("plain", "html")) if hasattr(msg, "get_body") else None
    text = part.get_content() if part is not None else (msg.get_payload(decode=True) or b"").decode("utf-8", "replace")
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    if part is not None and part.get_content_type() == "text/html":
        text = re.sub(r"<[^>]+>", " ", text)
    out = []
    for line in text.splitlines():
        if QUOTED_RE.match(line.strip()):
            break
        out.append(line)
    return "\n".join(out).strip()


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
    body = email_body(msg)
    paras = [p.strip().replace("\n", " ") for p in re.split(r"\n\s*\n", body) if p.strip()]
    speaker = name or addr
    doc = Doc(id="", kind="email", path=rel, title=str(msg.get("Subject", "")), date=when,
              participants=[p for addrs in people for p in split_people(str(addrs))],
              turns=[Turn(speaker, p) for p in paras])
    return doc


# ---------- slack ----------

def is_slack_export(d: Path) -> bool:
    return (d / "channels.json").exists() or (d / "users.json").exists() and any(p.is_dir() for p in d.iterdir())


def read_slack(root: Path, base: Path) -> list[Doc]:
    users = {}
    if (root / "users.json").exists():
        for u in json.loads((root / "users.json").read_text(encoding="utf-8")):
            users[u["id"]] = u.get("real_name") or u.get("profile", {}).get("real_name") or u.get("name") or u["id"]
            email_addr = u.get("profile", {}).get("email")
            if email_addr:
                users[u["id"] + ":email"] = email_addr
    docs = []
    for ch in sorted(p for p in root.iterdir() if p.is_dir()):
        for day in sorted(ch.glob("*.json")):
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
                turns.append(Turn(who, text.strip(), at))
                people.add(who)
                if users.get(uid + ":email"):
                    people.add(users[uid + ":email"])
            if not turns:
                continue
            rel = day.relative_to(base).as_posix()
            docs.append(Doc(id="", kind="slack", path=rel, title=f"#{ch.name}", date=day.stem,
                            participants=sorted(people), turns=turns))
    return docs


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
            rid = pick(row, "id", "ticket", "key", "number") or str(i + 1)
            date = pick(row, "date", "created", "created_at", "createdat", "timestamp")
            m = DATE_RE.search(date)
            turns = [Turn(who, subject)] if subject else []
            if body:
                turns.append(Turn(who, body))
            doc = Doc(id="", kind=kind, path=f"{rel}#{rid}", title=subject or rid, date=m.group(1) if m else "",
                      account=pick(row, "account", "customer", "company", "organization", "org"),
                      participants=[who] if who else [], turns=turns)
            if doc.account:
                doc.account_how = "column"
            docs.append(finish(doc, f"{Path(rel).stem}-{rid}"))
    return docs


# ---------- walk ----------

def read_file(path: Path, base: Path, kind: str | None) -> list[Doc]:
    rel = path.relative_to(base).as_posix()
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
        msgs = [m.as_bytes() for m in box]
        box.close()
        for i, raw in enumerate(msgs):
            m2 = email.message_from_bytes(raw, policy=email.policy.default)
            d = email_doc(m2, f"{rel}#{i + 1}")
            d.kind = kind or "email"
            out.append(finish(d, f"{path.stem}-{i + 1}"))
        return out
    if ext == ".vtt":
        meta, turns = read_vtt(path)
    elif ext == ".srt":
        meta, turns = read_srt(path)
    elif ext == ".json":
        meta, turns = read_json_transcript(path)
    else:
        meta, turns = read_text(path)
    if not turns:
        return []
    doc = Doc(id="", kind=meta.get("kind") or k, path=rel, title=meta.get("title") or path.stem,
              date=(DATE_RE.search(str(meta.get("date", ""))) or DATE_RE.search(rel) or [""])[0],
              participants=meta.get("attendees", []), turns=turns, connector=meta.get("connector", ""))
    if meta.get("account") or meta.get("customer"):
        doc.account = meta.get("account") or meta.get("customer")
        doc.account_how = "header"
    return [finish(doc, rel)]


def collect(base: Path, sources: list[dict]) -> tuple[list[Doc], list[str]]:
    docs: list[Doc] = []
    skipped: list[str] = []
    base = base.resolve()  # a symlinked or ".." path must match the resolved source folders below
    for src in sources:
        root = (base / src.get("path", "sources")).resolve()
        kind = src.get("kind")
        if not root.exists():
            skipped.append(f"{src.get('path')}: folder not found")
            continue
        stack = [root]
        while stack:
            d = stack.pop()
            if d.is_dir() and is_slack_export(d):
                for doc in read_slack(d, base):
                    if src.get("connector"):
                        doc.connector = src["connector"]
                    docs.append(finish(doc, f"{doc.title.lstrip('#')}-{doc.date}"))
                continue
            if d.is_file():
                files = [d]
            else:
                files = sorted(p for p in d.iterdir() if not p.name.startswith("."))
            for p in files:
                if p.is_dir():
                    stack.append(p)
                    continue
                try:
                    got = read_file(p, base, kind)
                except Exception as e:  # one bad file never stops the run
                    skipped.append(f"{p.relative_to(base).as_posix()}: {type(e).__name__}: {e}")
                    continue
                if not got and p.suffix.lower() not in (".png", ".jpg", ".pdf"):
                    skipped.append(f"{p.relative_to(base).as_posix()}: no readable text")
                for doc in got:
                    if src.get("connector") and not doc.connector:
                        doc.connector = src["connector"]
                docs.extend(got)
    seen, unique = set(), []
    for d in docs:
        if d.hash in seen:
            skipped.append(f"{d.path}: same text as another file, counted once")
            continue
        seen.add(d.hash)
        unique.append(d)
    return unique, skipped
