#!/usr/bin/env python3
"""pm-voice: aggregate what customers and POCs say across calls, emails, Slack and tickets.

Claude does the reading (the voice skill); this script does everything that must be exact:
reading the files, matching accounts, checking every quote word for word, scoring and the report.
Standard library only, Python 3.10+.

  voice.py init <folder> [--example]   make a workspace (or copy the example company)
  voice.py ingest                      read every source into .voice/docs
  voice.py todo [--batch N]            documents not yet read by Claude, in batches
  voice.py verify                      check every item Claude wrote, quote by quote
  voice.py themes                      theme names Claude proposed that are not yet on the list
  voice.py review <action> ...         reject an item, merge or rename a theme, move an item
  voice.py build                       verify, score, write report.html and summary.md
  voice.py status                      what is read, what is left

Run from the workspace folder or pass --ws <folder>.
"""
from __future__ import annotations

import argparse
import csv
import io
import json
import os
import re
import shutil
import sys
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from voice_sources import LEFT_OUT, Doc, by_type, collect  # noqa: E402
from voice_score import (  # noqa: E402
    CUSTOMER_TYPES, FACTORS, GAP_TYPES, RANKED_TYPES, STAGES, TYPES, apply_weigh_on, find_quote, merged_weights, norm,
    score_themes, account_values,
)

HERE = Path(__file__).resolve().parent
PLUGIN = HERE.parent
CONFIG = "voice.config.json"
STATE = ".voice"


def die(msg: str) -> None:
    print(f"error: {msg}", file=sys.stderr)
    sys.exit(2)


def out(s: str = "") -> None:
    sys.stdout.write(s + "\n")


# ---------- workspace ----------

class WS:
    def __init__(self, root: Path):
        self.root = root.resolve()
        cfg = self.root / CONFIG
        if not cfg.exists():
            die(f"no {CONFIG} in {self.root}. Run: voice.py init <folder>, or the voice skill's setup")
        try:
            self.cfg = json.loads(cfg.read_text(encoding="utf-8-sig"))
        except ValueError as e:
            die(f"{cfg} is not readable JSON: {e}")
        if not isinstance(self.cfg, dict):
            die(f"{cfg} must hold one JSON object")
        self.state = self.root / STATE
        self.report = self.root / self.cfg.get("report", "report.html")
        self.summary = self.root / "summary.md"
        (self.state / "items").mkdir(parents=True, exist_ok=True)
        (self.state / "docs").mkdir(parents=True, exist_ok=True)
        self.weigh_on = self.cfg.get("weigh_on")
        if self.weigh_on is not None:
            unknown = [f for f in self.weigh_on if f not in FACTORS]
            if unknown:
                die(f"weigh_on has {unknown}; use any of {FACTORS}")
        self.weights = apply_weigh_on(merged_weights(self.cfg.get("weights")), self.weigh_on)
        self.account_problems: list[str] = []
        self.accounts = load_accounts(self.root / self.cfg.get("accounts_file", "accounts.csv"), self.account_problems)
        v = self.cfg.get("vendor", {})
        self.vendor_name = (v.get("name") or "").lower()
        self.vendor_domains = [d.lower().lstrip("@") for d in v.get("domains", [])]
        self.vendor_people = [p.lower() for p in v.get("people", [])]
        t = self.cfg.get("today")
        self.today = date.fromisoformat(t) if t else date.today()

    def path(self, name: str) -> Path:
        return self.state / name

    def is_vendor(self, who: str) -> bool:
        w = (who or "").lower().strip()
        if not w:
            return False
        if self.vendor_name and has_words(self.vendor_name, w):
            return True
        if self.on_vendor_domain(w):
            return True
        # whole names only: "Dan" is not Daniela and not Dan-Ola
        return any(re.match(re.escape(p) + r"(?!\w|-\w)", w) for p in self.vendor_people)

    def on_vendor_domain(self, who: str) -> bool:
        return any(re.search("@" + re.escape(d) + r"(?![\w-]|\.\w)", (who or "").lower()) for d in self.vendor_domains)

    def is_vendor_turn(self, t: dict) -> bool:
        """Whose side said this turn: by the speaker's name, or by the address the source gives for them."""
        return self.is_vendor(t["speaker"]) or self.on_vendor_domain(t.get("email", ""))


def has_words(words: str, text: str) -> bool:
    """words stands in text as whole words, not as part of a longer one."""
    return re.search(r"(?<!\w)" + re.escape(words) + r"(?!\w)", text) is not None


def to_int(s) -> int | None:
    s = str(s or "").replace(",", "").replace("$", "").strip()
    if not s:
        return None
    m = re.match(r"^(\d+(?:\.\d+)?)\s*([kKmM]?)$", s)
    if not m:
        return None
    n = float(m.group(1)) * {"k": 1e3, "m": 1e6}.get(m.group(2).lower(), 1)
    return int(n)


def iso_date(s: str) -> str:
    """The date when it is a real YYYY-MM-DD date, else nothing."""
    try:
        return s if re.match(r"^\d{4}-\d\d-\d\d$", s) and date.fromisoformat(s) else ""
    except ValueError:
        return ""


def said_on(at: str, doc_date: str) -> str:
    """The day a line was said: its own date when the source gives one, else the document's. A ticket can run for years."""
    return iso_date(at[:10]) if at[10:11] in ("", "T", " ") and iso_date(at[:10]) else doc_date


def load_accounts(p: Path, problems: list[str]) -> dict:
    """The accounts by name. A value that cannot be read is left out and named in problems."""
    if not p.exists():
        return {}
    acc = {}
    try:
        text = p.read_text(encoding="utf-8-sig")
    except UnicodeDecodeError:
        die(f"{p} is not saved as UTF-8. In Excel use Save As, 'CSV UTF-8 (Comma delimited)', then run this again")
    with io.StringIO(text, newline="") as f:
        for row in csv.DictReader(f):
            row = {k.strip().lower(): (v or "").strip() for k, v in row.items() if k}
            name = row.get("account") or row.get("name")
            if not name:
                continue
            stage = (row.get("stage") or "customer").lower()

            def bad(col: str, want: str) -> None:
                if row.get(col, "").lower() not in ("", "-", "n/a", "na", "none"):
                    problems.append(f"{name}: {col} {row[col]!r} is not {want}")

            if stage not in STAGES:
                bad("stage", f"one of {', '.join(STAGES)}, so it counts as customer")
            for col in ("tier", "arr", "potential_arr"):
                if to_int(row.get(col)) is None:
                    bad(col, "a plain number, so it is left out" if col == "tier" else "a plain number such as 420000 or 420K, so it is left out")
            if not iso_date(row.get("renewal", "")):
                bad("renewal", "a YYYY-MM-DD date, so it is left out")
            acc[name] = {
                "stage": stage if stage in STAGES else "customer",
                "tier": to_int(row.get("tier")),
                "arr": to_int(row.get("arr")),
                "potential_arr": to_int(row.get("potential_arr")),
                "renewal": iso_date(row.get("renewal", "")),
                "domains": [d.strip().lower() for d in re.split(r"[;,\s]+", row.get("domains", "")) if d.strip()],
                "slack_channels": [c.strip().lstrip("#").lower() for c in re.split(r"[;,\s]+", row.get("slack_channels", "")) if c.strip()],
                "aliases": [a.strip() for a in re.split(r"[;|]", row.get("aliases", "")) if a.strip()],
                "owner": row.get("owner", ""),
                "segment": row.get("segment", ""),
            }
    return acc


def match_account(doc: Doc, ws: WS) -> tuple[str, str]:
    accts = ws.accounts
    if doc.account:
        for a, r in accts.items():
            if norm(doc.account) in [norm(a)] + [norm(x) for x in r["aliases"]]:
                return a, doc.account_how or "named"
    if doc.kind == "slack" and doc.title.startswith("#"):
        ch = doc.title[1:].lower()
        for a, r in accts.items():
            if ch in r["slack_channels"]:
                return a, "slack channel"
    hits = {}
    listed = " ".join(doc.participants)
    for p in doc.participants + [t.speaker for t in doc.turns] + sorted({t.email for t in doc.turns if t.email not in listed}):
        for dom in re.findall(r"@([\w.-]+)", p.lower()):
            for a, r in accts.items():
                if dom in r["domains"]:
                    hits[a] = hits.get(a, 0) + 1
    if len(hits) == 1:
        return next(iter(hits)), "email domain"
    hay = " ".join([doc.title, doc.path, " ".join(doc.participants)]).lower()
    named = [a for a, r in accts.items()
             if any(re.search(r"\b" + re.escape(x.lower()) + r"\b", hay) for x in [a] + r["aliases"])]
    if not named:  # a file name joins the words of a name with hyphens or underscores
        def spaced(s: str) -> str:
            return re.sub(r"[\s_-]+", " ", s.lower())
        named = [a for a, r in accts.items() if any(has_words(spaced(x), spaced(hay)) for x in [a] + r["aliases"])]
    if len(named) == 1:
        return named[0], "name in title or attendees"
    if hits:
        best = max(hits, key=hits.get)
        return best, "email domain (most participants)"
    return "", "unassigned"


# ---------- init ----------

def cmd_init(args) -> None:
    root = Path(args.folder).resolve()
    if (root / CONFIG).exists() and not args.force:
        die(f"{root / CONFIG} exists; pass --force to overwrite")
    root.mkdir(parents=True, exist_ok=True)
    if args.example:
        src = PLUGIN / "examples" / "rosterkind"
        shipped = {"items", "themes.json", "review.json"}
        for p in src.rglob("*"):
            rel = p.relative_to(src).parts
            if rel[0] == STATE and (len(rel) < 2 or rel[1] not in shipped):
                continue
            if p.is_file() and p.name not in ("report.html", "summary.md"):
                dst = root / p.relative_to(src)
                dst.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(p, dst)
        out(f"Example workspace (Rosterkind, a made-up staff scheduling app) copied to {root}, with Claude's reading of it")
        out(f"Next: voice.py --ws {root} ingest, then voice.py --ws {root} build")
        return
    (root / "sources").mkdir(exist_ok=True)
    tmpl = json.loads((PLUGIN / "examples" / "config.template.json").read_text(encoding="utf-8"))
    (root / CONFIG).write_text(json.dumps(tmpl, indent=2) + "\n", encoding="utf-8")
    acc = root / "accounts.csv"
    if not acc.exists():
        acc.write_text("account,stage,tier,arr,potential_arr,renewal,domains,slack_channels,aliases,owner,segment\n",
                       encoding="utf-8")
    out(f"Workspace made at {root}: {CONFIG}, accounts.csv, sources/")


# ---------- ingest ----------

def doc_text_file(doc: Doc, ws: WS) -> str:
    lines = [f"doc_id: {doc.id}", f"kind: {doc.kind}", f"date: {doc.date}", f"title: {doc.title}",
             f"account: {doc.account or '(unassigned)'} ({doc.account_how})",
             f"source: {doc.path}"]
    if doc.participants:
        lines.append("participants: " + "; ".join(
            f"{p} [{'your team' if ws.is_vendor(p) else 'customer'}]" for p in doc.participants))
    lines.append("")
    for i, t in enumerate(doc.turns):
        side = "your team" if ws.is_vendor_turn(vars(t)) else ("customer" if t.speaker else "unknown")
        at = f" {t.at}" if t.at else ""
        lines.append(f"[{i}]{at} {t.speaker or '(no speaker)'} ({side}): {t.text}")
    return "\n".join(lines) + "\n"


def cmd_ingest(ws: WS, args) -> None:
    sources = [s for s in ws.cfg.get("sources", [{"path": "sources"}]) if s.get("path")]
    read = {p.stem: read_items_file(p).get("doc_hash") for p in ws.path("items").glob("*.json")}
    other: list[tuple[str, str]] = []
    docs, skipped = collect(ws.root, sources, lambda d: match_account(d, ws)[0], read, other, (ws.report, ws.summary))
    save_json(ws.path("other_files.json"), sorted(other))
    for d in docs:
        d.account, d.account_how = match_account(d, ws)
    docs.sort(key=lambda d: (d.date, d.path))
    keep_sources(ws)
    docdir = ws.path("docs")
    keep = set()
    with ws.path("docs.jsonl").open("w", encoding="utf-8") as f:
        for d in docs:
            f.write(json.dumps(d.to_json(), ensure_ascii=False) + "\n")
            (docdir / f"{d.id}.txt").write_text(doc_text_file(d, ws), encoding="utf-8")
            keep.add(f"{d.id}.txt")
    for p in docdir.glob("*.txt"):
        if p.name not in keep:
            p.unlink()
    by_kind, by_acct = {}, {}
    for d in docs:
        by_kind[d.kind] = by_kind.get(d.kind, 0) + 1
        by_acct[d.account or "(unassigned)"] = by_acct.get(d.account or "(unassigned)", 0) + 1
    out(f"Read {len(docs)} documents: " + ", ".join(f"{n} {k}" for k, n in sorted(by_kind.items())))
    out("By account: " + ", ".join(f"{a} {n}" for a, n in sorted(by_acct.items(), key=lambda x: -x[1])))
    missing = [a for a in ws.accounts if a not in by_acct]
    if missing:
        out("Accounts with no documents: " + ", ".join(missing))
    un = [d for d in docs if not d.account]
    for d in un:
        out(f"  unassigned: {d.path} ({d.title}). Add a domain, alias or Slack channel to accounts.csv, or an 'Account:' line, then run ingest again")
    show_undated(docs)
    for d in docs:
        for n in d.notes:
            out(f"  check: {d.path}: {n}")
    show_account_problems(ws)
    for s in skipped:
        out(f"  skipped: {s}")
    show_other_files(by_type(other))
    todo = pending(ws, docs)
    out(f"Left for Claude to read: {len(todo)} of {len(docs)}")


def show_undated(docs: list[Doc]) -> None:
    """One line per source file whose dates are missing or not YYYY-MM-DD."""
    files: dict[str, list[Doc]] = {}
    for d in docs:
        if d.date_raw or not d.date:
            files.setdefault(d.path.split("#")[0], []).append(d)
    for path, ds in files.items():
        raw = next((d.date_raw for d in ds if d.date_raw), "")
        why = f"the date {raw!r} is not YYYY-MM-DD" if raw else "it gives no date"
        got = f"{ds[0].date} from the file name is used" if ds[0].date else "it stays undated and never loses weight with age"
        out(f"  date not read: {path}{f' ({len(ds)} entries)' if len(ds) > 1 else ''}: {why}, so {got}")


def show_other_files(groups: list[dict]) -> None:
    """One line per reason and file type, however many files it has."""
    for g in groups:
        ext, paths = g["ext"], g["paths"]
        what = f"{len(paths)} {'' if ext == 'no extension' else ext + ' '}file{'' if len(paths) == 1 else 's'}"
        what += " with no extension" if ext == "no extension" else ""
        more = f" and {len(paths) - 3} more" if len(paths) > 3 else ""
        out(f"  skipped: {what}, {LEFT_OUT[g['why']][0]}: {', '.join(paths[:3])}{more}")
    whys = {g["why"] for g in groups}
    if "type" in whys:
        out("  Files of a type ingest does not read are not counted. Export their text to .txt or .md, put that in the source folder in their place, then run ingest again")
    if "slack" in whys:
        out("  Files put inside a Slack export are not counted. Move them out of the Slack export to another folder under the sources, then run ingest again")


def load_other_files(ws: WS) -> list[dict]:
    p = ws.path("other_files.json")  # missing when an older version ran the last ingest
    return by_type(json.loads(p.read_text(encoding="utf-8"))) if p.exists() else []


def show_account_problems(ws: WS) -> None:
    for p in ws.account_problems:
        out(f"  accounts file: {p}")


def load_docs(ws: WS) -> list[Doc]:
    p = ws.path("docs.jsonl")
    if not p.exists():
        die("no documents yet. Run: voice.py ingest")
    # not splitlines(): it also splits on U+2028 and U+0085, which can stand inside a JSON string
    return [Doc.from_json(json.loads(l)) for l in p.read_text(encoding="utf-8").split("\n") if l.strip()]


def read_items_file(p: Path) -> dict:
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
    except ValueError as e:
        return {"error": f"not valid JSON: {e}"}
    if isinstance(data, list):
        data = {"items": data}
    if not isinstance(data, dict):
        return {"error": "the file is not a JSON object"}
    if not isinstance(data.get("items", []), list):
        return {"error": "items is not a list"}
    return data


def pending(ws: WS, docs: list[Doc]) -> list[Doc]:
    todo = []
    for d in docs:
        p = ws.path("items") / f"{d.id}.json"
        if not p.exists():
            todo.append(d)
            continue
        data = read_items_file(p)
        if data.get("error") or data.get("doc_hash") not in (None, d.hash):
            todo.append(d)
    return todo


def cmd_todo(ws: WS, args) -> None:
    docs = load_docs(ws)
    todo = pending(ws, docs)
    batches, cur, words = [], [], 0
    for d in todo:
        n = len(d.text().split())
        if cur and (len(cur) >= args.batch or words + n > args.words):
            batches.append(cur)
            cur, words = [], 0
        cur.append({"doc_id": d.id, "hash": d.hash, "file": str(ws.path("docs") / f"{d.id}.txt"),
                    "out": str(ws.path("items") / f"{d.id}.json"), "kind": d.kind, "account": d.account,
                    "words": n})
        words += n
    if cur:
        batches.append(cur)
    print(json.dumps({"left": len(todo), "of": len(docs), "batches": batches}, indent=1))


# ---------- verify ----------

def load_themes(ws: WS) -> dict:
    p = ws.path("themes.json")
    t = json.loads(p.read_text(encoding="utf-8")) if p.exists() else {}
    t.setdefault("themes", {})
    t.setdefault("map", {})
    return t


def load_review(ws: WS) -> dict:
    p = ws.path("review.json")
    r = json.loads(p.read_text(encoding="utf-8")) if p.exists() else {}
    r.setdefault("rejected", {})
    r.setdefault("moved", {})
    r.setdefault("items", {})
    r.setdefault("sources", {})
    return r


def item_key(it: dict) -> list[str]:
    """What an item says. A review decision keeps it, because the number in an item id is only a place in a list."""
    return [norm(str(it.get(k) or "")) for k in ("type", "quote", "theme", "competitor", "account")]


def source_of(d: Doc) -> str:
    """Where a document comes from, the same before and after an edit. A numbered entry's place in its file can shift,
    so only the file names it."""
    return d.path.rsplit("#", 1)[0] if d.numbered else d.path


def decisions(ws: WS, review: dict, docs: list[Doc]) -> tuple[dict, dict]:
    """The review decisions on the current readings: {kind: {doc id: {place in items: value}}}, and {item id: why} for
    those that are not applied. An edited document has a new id; a decision on the old one follows it when exactly one
    item in the new reading of the same source has the same type and quote."""
    by_id = {d.id: d for d in docs}
    unread = {d.id for d in pending(ws, docs)}
    keys = {}

    def keys_of(d: Doc) -> list:
        if d.id not in keys:
            p = ws.path("items") / f"{d.id}.json"
            keys[d.id] = [item_key(it) if isinstance(it, dict) else []
                          for it in (read_items_file(p).get("items", []) if p.exists() else [])]
        return keys[d.id]

    placed, lost = {"rejected": {}, "moved": {}}, {}
    for kind in placed:
        for iid, value in review[kind].items():  # in the order they were made, so the newest one wins
            doc, _, n = iid.rpartition(":")
            said = review["items"].get(iid)
            if doc in by_id:
                if not (ws.path("items") / f"{doc}.json").exists():
                    continue
                ks = keys_of(by_id[doc])
                if said is None:  # decided before decisions kept what the item says
                    places = [int(n)] if n.isdigit() and int(n) < len(ks) else []
                else:
                    places = [i for i, k in enumerate(ks) if k == said]
                    if not places:  # its theme or account was edited; the same type and quote still name it when only one has them
                        near = [i for i, k in enumerate(ks) if k[:2] == said[:2]]
                        places = near if len(near) == 1 else []
                found = [(doc, i) for i in places]
                if not found:
                    lost[iid] = "fits no item now and is not applied. Review that document's items again"
            else:
                found = []
                said = said or reviewed_item(ws, iid)
                src = review["sources"].get(doc)
                now = [d for d in docs if source_of(d) == src]
                if said is None or src is None:
                    lost[iid] = "is not applied: its document changed or left the sources, and what it was on is not known. Review the new items again"
                elif not now:
                    lost[iid] = "is not applied: its document is no longer in the sources"
                elif any(d.id in unread for d in now):
                    lost[iid] = f"waits until {src} is read again"
                else:
                    found = [(d.id, i) for d in now for i, k in enumerate(keys_of(d)) if k[:2] == said[:2]]
                    if len(found) != 1:
                        lost[iid] = (f"fits {len(found) or 'no'} item{'s' if found else ''} in the new reading of {src} and is not applied. "
                                     "Review that document's items again")
                        found = []
            for d_id, i in found:
                placed[kind].setdefault(d_id, {})[i] = value
    return placed, lost


def keep_sources(ws: WS) -> None:
    """Before ingest replaces the document list: note the source of each document with a review decision."""
    p = ws.path("docs.jsonl")
    review = load_review(ws)
    decided = {iid.rpartition(":")[0] for kind in ("rejected", "moved") for iid in review[kind]}
    if not decided or not p.exists():
        return
    try:
        found = {d.id: source_of(d) for d in load_docs(ws) if d.id in decided}
    except (ValueError, TypeError, KeyError):  # a broken list is rebuilt by this ingest
        return
    if any(review["sources"].get(i) != s for i, s in found.items()):
        review["sources"].update(found)
        save_json(ws.path("review.json"), review)


def canonical(theme: str, themes: dict) -> str:
    seen = set()
    t = theme.strip()
    while t in themes["map"] and t not in seen:
        seen.add(t)
        t = themes["map"][t]
    return t


def same_person(a: str, b: str) -> bool:
    a, b = norm(a), norm(b)
    if not a or not b:
        return True
    ta, tb = re.split(r"[\s(<]", a)[0], re.split(r"[\s(<]", b)[0]
    return has_words(a, b) or has_words(b, a) or ta == tb


def locate(it: dict, turns: list[dict], ws: WS) -> tuple[int, str]:
    """The turn a quote comes from. When several turns hold the words, the one by the speaker the item names,
    then the one from the side that says this type of item."""
    who = it.get("speaker") or ""

    def rank(t: dict) -> tuple:
        if not who:
            fit = 0
        elif norm(t["speaker"]) == norm(who):
            fit = 0
        else:
            fit = (1 if t["speaker"] else 2) if same_person(who, t["speaker"]) else 3
        vendor = ws.is_vendor_turn(t)
        return fit, vendor if it["type"] in CUSTOMER_TYPES else not vendor if it["type"] == "promise" else False

    return find_quote(it.get("quote") or "", turns, rank)


def old_readings(ws: WS, docs: list[Doc]) -> list[str]:
    """Items files whose document was changed, renamed or removed since. They are not used."""
    ids = {d.id for d in docs}
    return sorted(p.stem for p in ws.path("items").glob("*.json") if p.stem not in ids)


def verify(ws: WS) -> tuple[list[dict], list[dict], dict]:
    docs = {d.id: d for d in load_docs(ws)}
    themes = load_themes(ws)
    placed, _ = decisions(ws, load_review(ws), list(docs.values()))
    good, bad, sentiment = [], [], {}
    seen = set()
    for p in sorted(ws.path("items").glob("*.json")):
        doc_id = p.stem
        data = read_items_file(p)
        d = docs.get(doc_id)
        if d is None:
            continue  # reported by old_readings, no quote failed
        if data.get("error"):
            bad.append({"id": doc_id, "why": data["error"]})
            continue
        if data.get("doc_hash") not in (None, d.hash):
            bad.append({"id": doc_id, "why": "the document changed since Claude read it; run todo and read it again"})
            continue
        if isinstance(data.get("sentiment"), (int, float)):
            sentiment[doc_id] = max(-2, min(2, data["sentiment"]))
        turns = [vars(t) for t in d.turns]
        items = data.get("items", [])
        rejected, moved = placed["rejected"].get(doc_id, {}), placed["moved"].get(doc_id, {})
        for n, it in enumerate(items):
            iid = f"{doc_id}:{n}"
            why = check_item(it, d, turns, ws)
            if why:
                it = it if isinstance(it, dict) else {"quote": str(it)}
                bad.append({"id": iid, "why": why, "quote": str(it.get("quote") or ""), "type": str(it.get("type") or "")})
                continue
            if n in rejected:
                continue
            ti, _ = locate(it, turns, ws)
            spk = turns[ti]["speaker"]
            vendor = ws.is_vendor_turn(turns[ti])
            acct = it.get("account") or d.account
            for a in ws.accounts:
                if norm(acct) == norm(a) or norm(acct) in [norm(x) for x in ws.accounts[a]["aliases"]]:
                    acct = a
            theme = canonical(moved.get(n) or it["theme"], themes)
            key = (doc_id, norm(it["quote"]), it["type"], theme, norm(it.get("competitor") or ""), acct)
            if key in seen:
                continue
            seen.add(key)
            good.append({
                "id": iid, "doc_id": doc_id, "type": it["type"], "theme": theme, "proposed_theme": it["theme"].strip(),
                "summary": (it.get("summary") or "").strip(), "quote": it["quote"].strip(),
                "speaker": spk, "side": "your team" if vendor else "customer",
                "relayed": bool(vendor and it["type"] in CUSTOMER_TYPES),
                "severity": int(it.get("severity") or 2), "competitor": (it.get("competitor") or "").strip(),
                "due": it.get("due") or "", "status": (it.get("status") or "").strip().lower(),
                "area": (it.get("area") or "").strip(),
                "account": acct, "stage": ws.accounts.get(acct, {}).get("stage", ""),
                "kind": d.kind, "date": said_on(turns[ti]["at"], d.date), "title": d.title, "path": d.path,
                "at": turns[ti]["at"], "turn": ti,
            })
    return good, bad, sentiment


def check_item(it: dict, d: Doc, turns: list[dict], ws: WS) -> str:
    if not isinstance(it, dict):
        return "item is not an object"
    for k in ("type", "theme", "summary", "quote", "speaker", "competitor", "due", "status", "area", "account"):
        if it.get(k) is not None and not isinstance(it[k], str):
            return f"{k} is not text"
    t = it.get("type")
    if t not in TYPES:
        return f"unknown type {t!r}; use one of {', '.join(TYPES)}"
    if not (it.get("theme") or "").strip():
        return "no theme"
    ti, why = locate(it, turns, ws)
    if ti < 0:
        return why
    spk = turns[ti]["speaker"]
    if it.get("speaker") and spk and not same_person(it["speaker"], spk):
        return f"quote is said by {spk}, not {it['speaker']}"
    vendor = ws.is_vendor_turn(turns[ti])
    if t == "promise" and not vendor:
        return "a promise must be said by your team"
    sev = it.get("severity", 2)
    if sev not in (1, 2, 3, None, ""):
        return "severity must be 1, 2 or 3"
    if t == "competitor" and not (it.get("competitor") or "").strip():
        return "competitor mention with no competitor name"
    if it.get("due") and not re.match(r"^\d{4}-\d\d-\d\d$", str(it["due"])):
        return "due must be YYYY-MM-DD"
    acct = it.get("account")
    if acct and not any(norm(acct) == norm(a) or norm(acct) in [norm(x) for x in r["aliases"]]
                        for a, r in ws.accounts.items()):
        return f"account {acct!r} is not in the accounts file"
    return ""


def cmd_verify(ws: WS, args, quiet: bool = False):
    good, bad, sentiment = verify(ws)
    with ws.path("items.jsonl").open("w", encoding="utf-8") as f:
        for it in good:
            f.write(json.dumps(it, ensure_ascii=False) + "\n")
    with ws.path("rejected.jsonl").open("w", encoding="utf-8") as f:
        for b in bad:
            f.write(json.dumps(b, ensure_ascii=False) + "\n")
    ws.path("sentiment.json").write_text(json.dumps(sentiment, indent=1), encoding="utf-8")
    if not quiet or bad:
        out(f"Checked: {len(good)} items kept, {len(bad)} refused")
        for b in bad:
            q = f' "{b["quote"][:70]}"' if b.get("quote") else ""
            out(f"  refused {b['id']}: {b['why']}{q}")
    docs = load_docs(ws)
    old = old_readings(ws, docs)
    if old and not quiet:
        out(f"Old readings not used, their document changed or left the sources: {', '.join(old)}")
    for iid, why in sorted(decisions(ws, load_review(ws), docs)[1].items()):
        out(f"  review decision on {iid} {why}")
    return good, bad, sentiment


# ---------- themes and review ----------

def cmd_themes(ws: WS, args) -> None:
    good, _, _ = verify(ws)
    themes = load_themes(ws)
    known = set(themes["themes"])
    by = {}
    for it in good:
        by.setdefault(it["theme"], []).append(it)
    new = {t: v for t, v in by.items() if t not in known}
    out(f"Themes on the list: {len(known)}. New names to place: {len(new)}")
    for t in sorted(known):
        n = len(by.get(t, []))
        out(f"  [list] {t} ({n} items){': ' + themes['themes'][t].get('description', '') if themes['themes'][t].get('description') else ''}")
    for t, v in sorted(new.items(), key=lambda x: -len(x[1])):
        accts = sorted({i["account"] for i in v})
        out(f"  [new]  {t} ({len(v)} items, {', '.join(accts)})")
        for i in v[:3]:
            out(f"           {i['type']}: {i['summary'][:90]}")


def save_json(p: Path, data) -> None:
    p.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def reviewed_item(ws: WS, iid: str) -> list[str] | None:
    doc, _, n = iid.rpartition(":")
    p = ws.path("items") / f"{doc}.json"
    items = read_items_file(p).get("items", []) if doc and p.exists() else []
    return item_key(items[int(n)]) if n.isdigit() and int(n) < len(items) and isinstance(items[int(n)], dict) else None


def pin_decision(ws: WS, review: dict, iid: str) -> None:
    """Keep what the item says with the decision, for this one and for older decisions that lack it."""
    said = reviewed_item(ws, iid)
    if said is None:
        die(f"no item {iid}. Item ids are in the report, as doc:n")
    held = review["items"].get(iid)
    if held is not None and held != said:  # the id now names another item: the older decision stays with its own
        other = iid
        while other in review["items"]:
            other += "?"
        for part in ("rejected", "moved", "items"):
            if iid in review[part]:
                review[part][other] = review[part].pop(iid)
    review["items"][iid] = said
    for old in [*review["rejected"], *review["moved"]]:
        if old not in review["items"]:
            was = reviewed_item(ws, old)
            if was is not None:
                review["items"][old] = was


def cmd_review(ws: WS, args) -> None:
    themes = load_themes(ws)
    review = load_review(ws)
    a = args.action
    if a == "reject":
        pin_decision(ws, review, args.a)
        review["rejected"][args.a] = args.b or "rejected in review"
        save_json(ws.path("review.json"), review)
        out(f"Rejected {args.a}")
    elif a == "unreject":
        gone = review["rejected"].pop(args.a, None)
        save_json(ws.path("review.json"), review)
        out(f"Restored {args.a}" if gone is not None else
            f"Nothing is rejected as {args.a}. Rejected: {', '.join(review['rejected']) or 'none'}")
    elif a == "move":
        pin_decision(ws, review, args.a)
        review["moved"].pop(args.a, None)  # last again: the newest move wins
        review["moved"][args.a] = args.b
        save_json(ws.path("review.json"), review)
        to = canonical(args.b, themes)
        out(f"Moved {args.a} to {to}" + (f" ({args.b} was merged into it)" if to != args.b.strip() else ""))
    elif a in ("merge", "rename"):
        src, dst = args.a, args.b
        if not dst:
            die(f"review {a} needs two theme names")
        t, chain = dst, set()
        while t in themes["map"] and t not in chain:  # dst was merged into src before: that no longer holds
            chain.add(t)
            t = themes["map"][t]
            if t == src:
                del themes["map"][dst]
                break
        themes["map"][src] = dst
        info = themes["themes"].pop(src, None)
        themes["themes"].setdefault(dst, info or {"description": ""})
        save_json(ws.path("themes.json"), themes)
        out(f"{'Merged' if a == 'merge' else 'Renamed'} {src} into {dst}")
    elif a == "add":
        themes["map"].pop(args.a, None)  # back on the list, so no longer merged into another
        themes["themes"].setdefault(args.a, {"description": args.b or ""})
        if args.b:
            themes["themes"][args.a]["description"] = args.b
        save_json(ws.path("themes.json"), themes)
        out(f"Theme on the list: {args.a}")
    else:
        die("review actions: reject <item> [why], unreject <item>, move <item> <theme>, merge <from> <to>, rename <from> <to>, add <theme> [description]")


# ---------- build ----------

def views(ws: WS, items: list[dict], sentiment: dict, docs: list[Doc]) -> dict:
    """Everything the report and summary show besides the theme ranking."""
    today = ws.today
    risk_days = int(ws.cfg.get("risk_window_days", 120))
    acct_view = {}
    for a, r in ws.accounts.items():
        its = [i for i in items if i["account"] == a]
        dd = [d for d in docs if d.account == a]
        sents = [sentiment[d.id] for d in dd if d.id in sentiment]
        renew_in = None
        if r.get("renewal"):
            try:
                renew_in = (date.fromisoformat(r["renewal"]) - today).days
            except ValueError:
                pass
        acct_view[a] = {
            **{k: r[k] for k in ("stage", "tier", "arr", "potential_arr", "renewal", "owner", "segment")},
            "renewal_in_days": renew_in, "docs": len(dd), "items": len(its),
            "last_contact": max((d.date for d in dd), default=""),
            "sentiment": round(sum(sents) / len(sents), 2) if sents else None,
            "sentiment_trend": [(d.date, sentiment[d.id]) for d in sorted(dd, key=lambda x: x.date) if d.id in sentiment],
            "churn_signals": sum(1 for i in its if i["type"] == "churn_risk"),
        }
    at_risk = []
    for a, v in acct_view.items():
        if v["stage"] != "customer":
            continue
        soon = v["renewal_in_days"] is not None and 0 <= v["renewal_in_days"] <= risk_days
        signals = v["churn_signals"] > 0 or (v["sentiment"] is not None and v["sentiment"] < 0)
        if soon and signals:
            drivers = sorted({i["theme"] for i in items if i["account"] == a and i["type"] in ("churn_risk", "pain", "blocker", "request") and i["severity"] >= 2})
            at_risk.append({"account": a, "arr": v["arr"] or 0, "renewal": v["renewal"],
                            "renewal_in_days": v["renewal_in_days"], "sentiment": v["sentiment"],
                            "churn_signals": v["churn_signals"], "drivers": drivers})
    at_risk.sort(key=lambda x: (x["renewal_in_days"], -x["arr"]))
    # Promises: one row per account and theme. The first commitment sets the date the customer heard;
    # a later statement with a later date means the promise slipped. The latest dated statement decides whether it
    # is kept; one with no date or from the same day could be newer, so unless it is kept too the row stays open.
    def is_kept(i: dict) -> bool:
        return i["status"] in ("kept", "done", "met", "shipped")

    groups = {}
    for i in sorted((i for i in items if i["type"] == "promise"), key=lambda i: (i["date"], i["id"])):
        groups.setdefault((i["account"], i["theme"]), []).append(i)
    promises = []
    for (acct, theme), its in groups.items():
        kept = all(is_kept(i) for i in its if i["date"] in ("", its[-1]["date"]))
        settled = max((i["date"] for i in its if is_kept(i)), default="")
        # an open row tells what is still owed, not what an earlier kept statement closed
        told = its if kept else [i for i in its if not is_kept(i) and (not i["date"] or i["date"] >= settled)]
        first, last = told[0], told[-1]
        dated = [i for i in told if i["due"]]
        first_due = dated[0]["due"] if dated else ""
        due = dated[-1]["due"] if dated else ""
        r = ws.accounts.get(acct, {})
        state = "open"
        if kept:
            state = "kept"
        elif due and due < today.isoformat():
            state = "overdue"
        promises.append({
            "id": its[-1]["id"], "ids": [i["id"] for i in its], "account": acct, "theme": theme,
            "speaker": first["speaker"], "date": first["date"], "due": due, "first_due": first_due,
            "summary": first["summary"], "latest": last["summary"] if len(told) > 1 else "",
            "slipped": bool(first_due and due and due > first_due), "times": len(its), "state": state,
            "after_renewal": bool(due and r.get("renewal") and due > r["renewal"] and r.get("stage") == "customer"),
        })
    # POC criteria: one row per account and theme, latest status wins.
    poc = {}
    crit = {}
    for i in sorted((i for i in items if i["type"] == "poc_criterion"), key=lambda i: (i["date"], i["id"])):
        crit.setdefault((i["account"], i["theme"]), []).append(i)
    for (acct, theme), its in crit.items():
        last = its[-1]
        status = next((i["status"] for i in reversed(its) if i["status"]), "open")
        poc.setdefault(acct, []).append({
            "id": last["id"], "ids": [i["id"] for i in its], "theme": theme, "summary": its[0]["summary"],
            "status": status, "due": next((i["due"] for i in reversed(its) if i["due"]), ""),
            "date": last["date"], "speaker": last["speaker"], "times": len(its)})
    comps = {}
    for i in items:
        if i["type"] == "competitor" and i["competitor"]:
            c = comps.setdefault(norm(i["competitor"]), {"names": [], "accounts": set(), "items": []})
            c["names"].append(i["competitor"])
            c["accounts"].add(i["account"])
            c["items"].append(i["id"])
    comp_view = []
    for c in comps.values():
        name = max(c["names"], key=lambda n: (c["names"].count(n), n != n.lower()))  # the spelling used most
        accts = sorted(c["accounts"])
        comp_view.append({
            "competitor": name, "accounts": accts, "items": c["items"],
            "named_by_lost": [a for a in accts if ws.accounts.get(a, {}).get("stage") in ("churned", "lost")],
            "arr": sum((ws.accounts.get(a, {}).get("arr") or 0) for a in accts if ws.accounts.get(a, {}).get("stage") == "customer"),
            "pipeline": sum((ws.accounts.get(a, {}).get("potential_arr") or 0) for a in accts if ws.accounts.get(a, {}).get("stage") in ("poc", "prospect")),
        })
    comp_view.sort(key=lambda c: (-len(c["accounts"]), c["competitor"]))
    blockers = []
    for i in items:
        if i["type"] == "blocker":
            r = ws.accounts.get(i["account"], {})
            blockers.append({"id": i["id"], "account": i["account"], "stage": r.get("stage", ""),
                             "money": (r.get("arr") or r.get("potential_arr") or 0), "theme": i["theme"],
                             "summary": i["summary"], "date": i["date"]})
    # deal blockers: themes that show up in lost or churned accounts, and whether won accounts raise them too
    lost = {a for a, r in ws.accounts.items() if r["stage"] in ("churned", "lost")}
    won = {a for a, r in ws.accounts.items() if r["stage"] == "customer"}
    gap_rows = {}
    for i in items:
        if i["type"] in GAP_TYPES and i["account"] in lost:
            g = gap_rows.setdefault(i["theme"], {"theme": i["theme"], "lost_accounts": set(), "won_accounts": set(), "lost_money": 0})
            g["lost_accounts"].add(i["account"])
    for i in items:
        if i["type"] in GAP_TYPES and i["theme"] in gap_rows and i["account"] in won:
            gap_rows[i["theme"]]["won_accounts"].add(i["account"])
    gaps = []
    for g in gap_rows.values():
        g["lost_money"] = sum((ws.accounts[a].get("arr") or ws.accounts[a].get("potential_arr") or 0) for a in g["lost_accounts"])
        gaps.append({**g, "lost_accounts": sorted(g["lost_accounts"]), "won_accounts": sorted(g["won_accounts"])})
    gaps.sort(key=lambda g: (-g["lost_money"], g["theme"]))
    return {"accounts": acct_view, "at_risk": at_risk, "promises": promises, "poc": poc,
            "competitors": comp_view, "blockers": blockers, "lost_gaps": gaps}


def cmd_build(ws: WS, args) -> None:
    good, bad, sentiment = cmd_verify(ws, args, quiet=True)
    docs = load_docs(ws)
    themes = load_themes(ws)
    ranked = score_themes(good, ws.accounts, ws.weights, ws.today)
    v = views(ws, good, sentiment, docs)
    todo = pending(ws, docs)
    new_names = sorted({i["theme"] for i in good} - set(themes["themes"]))
    data = {
        "product": ws.cfg.get("product", ""), "today": ws.today.isoformat(), "weights": ws.weights,
        "weigh_on": FACTORS if ws.weigh_on is None else ws.weigh_on,
        "risk_window_days": int(ws.cfg.get("risk_window_days", 120)),
        "types": TYPES, "ranked_types": sorted(RANKED_TYPES), "gap_types": sorted(GAP_TYPES), "stages": STAGES,
        "accounts": ws.accounts, "account_values": account_values(ws.accounts, ws.weights),
        "items": good, "themes": themes["themes"], "ranked": ranked, "views": v,
        "left_out": {why: title for why, (_, title) in LEFT_OUT.items()},
        "docs": [{"id": d.id, "kind": d.kind, "date": d.date, "title": d.title, "path": d.path,
                  "account": d.account, "sentiment": sentiment.get(d.id)} for d in docs],
        "coverage": {"docs": len(docs), "read": len(docs) - len(todo), "unread": [d.path for d in todo],
                     "refused": bad, "unassigned": [d.path for d in docs if not d.account],
                     "undated": [d.path for d in docs if not d.date], "account_problems": ws.account_problems,
                     "other_files": load_other_files(ws),
                     "old_readings": old_readings(ws, docs), "new_theme_names": new_names},
    }
    save_json(ws.path("data.json"), data)
    tmpl = (PLUGIN / "scripts" / "report_template.html").read_text(encoding="utf-8")
    # every "<": "</script" ends the block, and "<!--" then "<script" hides its end
    blob = json.dumps(data, ensure_ascii=False).replace("<", "\\u003c")
    html = tmpl.replace("/*__DATA__*/null", blob).replace("__TITLE__", html_escape(ws.cfg.get("product") or "Customer voice"))
    ws.report.write_text(html, encoding="utf-8")
    ws.summary.write_text(summary_md(data), encoding="utf-8")
    out(f"Report: {ws.report}")
    out(f"Summary: {ws.summary}")
    out(f"{len(good)} items from {data['coverage']['read']} of {len(docs)} documents, {len(bad)} refused, "
        f"{len(ranked)} ranked themes")
    if todo:
        out(f"Not read yet: {len(todo)} documents. Run the voice skill's read step, then build again")
    if new_names:
        out(f"Theme names not on the list yet: {len(new_names)}. Run themes and place them")
    show_undated(docs)
    show_account_problems(ws)
    show_other_files(data["coverage"]["other_files"])
    acc = ws.root / ws.cfg.get("accounts_file", "accounts.csv")
    if acc.exists() and acc.stat().st_mtime > ws.path("docs.jsonl").stat().st_mtime:
        out(f"{acc.name} changed after the last ingest, which matches documents to accounts. Run ingest, then build again")


def html_escape(s: str) -> str:
    return s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def money(n) -> str:
    n = n or 0
    if n >= 1_000_000:
        return f"${n / 1_000_000:.1f}M"
    if n >= 1000:
        return f"${n / 1000:.0f}K"
    return f"${n}"


def summary_md(data: dict) -> str:
    items = {i["id"]: i for i in data["items"]}
    off = [f for f in FACTORS if f not in data["weigh_on"]]
    weigh = f"Weighed on: {', '.join(data['weigh_on']) or 'nothing, every account and mention counts the same'}."
    if off and data["weigh_on"]:
        weigh += f" Not weighed: {', '.join(off)}."
    L = [f"# Customer voice: {data['product'] or 'summary'}", "",
         f"As of {data['today']}. {len(data['items'])} checked items from {data['coverage']['read']} documents. {weigh}", "",
         "## Top themes", "", "| # | Theme | Score | Accounts | ARR | Pipeline | Last |", "|---|---|---|---|---|---|---|"]
    top = data["ranked"][:10]
    best = (top[0]["score"] if top else 0) or 1
    for n, r in enumerate(top, 1):
        flag = f" ({round(100 * r['top_share'])}% from {r['top_account']})" if r["loud"] else f" (only {r['top_account']})" if r["accounts"] == 1 and r["top_account"] in data["accounts"] else ""
        L.append(f"| {n} | {r['theme']}{flag} | {round(100 * r['score'] / best)} | {r['accounts']} | {money(r['arr'])} | {money(r['pipeline'])} | {r['last']} |")
    v = data["views"]
    if v["at_risk"]:
        L += ["", "## Revenue at risk", ""]
        for r in v["at_risk"]:
            L.append(f"- {r['account']}: {money(r['arr'])}, renews {r['renewal']} ({r['renewal_in_days']} days); drivers: {', '.join(r['drivers']) or 'none named'}")
    open_p = [p for p in v["promises"] if p["state"] != "kept"]
    if open_p:
        L += ["", "## Promises not yet kept", ""]
        for p in sorted(open_p, key=lambda p: p["due"] or "9999"):
            extra = ", due after renewal" if p["after_renewal"] else ""
            slip = f", slipped from {p['first_due']}" if p["slipped"] else ""
            L.append(f"- {p['account']}: {p['summary']} (said by {p['speaker']} on {p['date']}, due {p['due'] or 'no date'}{slip}, {p['state']}{extra})")
    if v["lost_gaps"]:
        L += ["", "## Gaps raised by lost and churned accounts", ""]
        for g in v["lost_gaps"]:
            won = f"; also raised by customers: {', '.join(g['won_accounts'])}" if g["won_accounts"] else "; no current customer raised it"
            L.append(f"- {g['theme']}: {', '.join(g['lost_accounts'])} ({money(g['lost_money'])}){won}")
    if v["competitors"]:
        L += ["", "## Competitors", ""]
        for c in v["competitors"]:
            lost = f"; named by lost accounts: {', '.join(c['named_by_lost'])}" if c["named_by_lost"] else ""
            L.append(f"- {c['competitor']}: {len(c['accounts'])} accounts ({', '.join(c['accounts'])}){lost}")
    if v["poc"]:
        L += ["", "## POC success criteria", ""]
        for a, cs in v["poc"].items():
            for c in cs:
                L.append(f"- {a}: {c['summary']} ({c['status'] or 'open'}{', due ' + c['due'] if c['due'] else ''})")
    cov = data["coverage"]
    if cov["refused"] or cov["unread"] or cov["unassigned"] or cov["undated"] or cov["account_problems"] or cov["other_files"]:
        L += ["", "## Coverage", ""]
        if cov["unread"]:
            L.append(f"- Not read yet: {len(cov['unread'])} documents")
        if cov["unassigned"]:
            L.append(f"- No account matched: {len(cov['unassigned'])} documents")
        if cov["undated"]:
            L.append(f"- No date read, so never faded with age: {len(cov['undated'])} documents")
        if cov["account_problems"]:
            L.append(f"- Values in the accounts file that could not be read: {len(cov['account_problems'])}")
        for why, (_, title) in LEFT_OUT.items():
            groups = [g for g in cov["other_files"] if g["why"] == why]
            if groups:
                kinds = ", ".join(str(len(g["paths"])) + " " + g["ext"] for g in groups)
                L.append(f"- {title}: {sum(len(g['paths']) for g in groups)} ({kinds})")
        if cov["refused"]:
            L.append(f"- Items refused by the quote check: {len(cov['refused'])}")
    return "\n".join(L) + "\n"


def cmd_status(ws: WS, args) -> None:
    docs = load_docs(ws)
    todo = pending(ws, docs)
    good, bad, _ = verify(ws)
    themes = load_themes(ws)
    out(f"Documents: {len(docs)}, read by Claude: {len(docs) - len(todo)}, left: {len(todo)}")
    out(f"Items: {len(good)} kept, {len(bad)} refused")
    out(f"Themes on the list: {len(themes['themes'])}, new names to place: {len({i['theme'] for i in good} - set(themes['themes']))}")


def main(argv=None) -> None:
    ap = argparse.ArgumentParser(prog="voice.py", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--ws", default=os.environ.get("VOICE_WS", "."), help="workspace folder (default: current folder)")
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("init")
    p.add_argument("folder")
    p.add_argument("--example", action="store_true")
    p.add_argument("--force", action="store_true")
    sub.add_parser("ingest")
    p = sub.add_parser("todo")
    p.add_argument("--batch", type=int, default=6)
    p.add_argument("--words", type=int, default=6000)
    sub.add_parser("verify")
    sub.add_parser("themes")
    p = sub.add_parser("review")
    p.add_argument("action")
    p.add_argument("a")
    p.add_argument("b", nargs="?", default="")
    sub.add_parser("build")
    sub.add_parser("status")
    args = ap.parse_args(argv)
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    if args.cmd == "init":
        return cmd_init(args)
    ws = WS(Path(args.ws))
    {"ingest": cmd_ingest, "todo": cmd_todo, "verify": cmd_verify, "themes": cmd_themes,
     "review": cmd_review, "build": cmd_build, "status": cmd_status}[args.cmd](ws, args)


if __name__ == "__main__":
    main()
