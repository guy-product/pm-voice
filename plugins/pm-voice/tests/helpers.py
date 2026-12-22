"""A small workspace for one test: source files in, documents, items and views out."""
from __future__ import annotations

import io
import json
import shutil
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))

import voice  # noqa: E402

HEAD = "From: Ana <ana@acme.example>\nTo: dan@v.example\nSubject: Re: plan\nDate: Tue, 01 Dec 2026 10:00:00 +0000\n"


class SmallWorkspace(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.ws = self.tmp / "ws"
        self.run_voice("init", str(self.ws), ws=False)
        self.config(today="2026-12-09")

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def run_voice(self, *args, ws=True) -> str:
        buf = io.StringIO()
        with redirect_stdout(buf):
            voice.main((["--ws", str(self.ws)] if ws else []) + list(args))
        return buf.getvalue()

    def config(self, **changes) -> None:
        p = self.ws / "voice.config.json"
        cfg = json.loads(p.read_text(encoding="utf-8"))
        cfg.update(changes)
        p.write_text(json.dumps(cfg), encoding="utf-8")

    def accounts(self, *rows: str) -> None:
        p = self.ws / "accounts.csv"
        p.write_text(p.read_text(encoding="utf-8").splitlines()[0] + "\n" + "".join(r + "\n" for r in rows), encoding="utf-8")

    def source(self, name: str, text) -> None:
        p = self.ws / "sources" / name
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes((text if isinstance(text, str) else json.dumps(text)).encode("utf-8"))

    def ingest(self) -> str:
        return self.run_voice("ingest")

    def docs(self) -> list:
        return voice.load_docs(voice.WS(self.ws))

    def lines(self, name: str = "") -> list[str]:
        """The numbered lines Claude reads, for the documents whose source path holds name."""
        self.ingest()
        return [x for d in self.docs() if name in d.path
                for x in (self.ws / ".voice" / "docs" / f"{d.id}.txt").read_text(encoding="utf-8").split("\n") if x.startswith("[")]

    def read(self, name: str, *items, **extra) -> str:
        """Write a reading for the document whose source path holds name; returns its id."""
        d = next(d for d in self.docs() if name in d.path)
        (self.ws / ".voice" / "items" / f"{d.id}.json").write_text(
            json.dumps({"doc_id": d.id, "doc_hash": d.hash, "items": list(items), **extra}), encoding="utf-8")
        return d.id

    def verify(self) -> tuple[list, list]:
        good, bad, _ = voice.verify(voice.WS(self.ws))
        return good, bad

    def build(self) -> dict:
        self.said = self.run_voice("build")
        self.summary = (self.ws / "summary.md").read_text(encoding="utf-8")
        return json.loads((self.ws / ".voice" / "data.json").read_text(encoding="utf-8"))
