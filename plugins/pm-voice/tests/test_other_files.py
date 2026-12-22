"""Files of a type ingest does not read are named and counted, never dropped in silence."""
from __future__ import annotations

import os
import shutil
import subprocess
import unittest

from helpers import SmallWorkspace

CALL = "Date: 2026-12-01\n\nAna: We need payroll export.\n"


class TestOtherFiles(SmallWorkspace):
    def raw(self, name: str, data: bytes = b"%PDF-1.7\n\x00\xff\xfe") -> None:
        p = self.ws / "sources" / name
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(data)

    def skips(self, said: str) -> list[str]:
        return [x.strip() for x in said.split("\n") if x.strip().startswith("skipped:")]

    def test_each_type_gets_one_line_with_a_count_and_the_first_names(self):
        self.source("a.txt", CALL)
        for i in range(12):
            self.raw(f"calls/c{i:02}.pdf")
        for name in ("shot.png", "photo.JPG", "photo2.jpeg", "notes.docx", "README"):
            self.raw(name)
        said = self.ingest()
        self.assertIn("Read 1 documents", said)
        lines = self.skips(said)
        self.assertEqual(len(lines), 6, lines)
        self.assertEqual(lines[0], "skipped: 12 .pdf files, a type ingest does not read: "
                                   "sources/calls/c00.pdf, sources/calls/c01.pdf, sources/calls/c02.pdf and 9 more")
        self.assertIn("skipped: 1 .jpg file, a type ingest does not read: sources/photo.JPG", lines)
        self.assertIn("skipped: 1 file with no extension, a type ingest does not read: sources/README", lines)
        self.assertEqual(said.count("Export their text"), 1)

    def test_the_summary_and_the_data_count_them(self):
        self.source("a.txt", CALL)
        self.raw("b.pdf")
        self.raw("c.pdf")
        self.raw("d.png")
        self.ingest()
        data = self.build()
        self.assertEqual([(g["ext"], g["paths"]) for g in data["coverage"]["other_files"]],
                         [(".pdf", ["sources/b.pdf", "sources/c.pdf"]), (".png", ["sources/d.png"])])
        self.assertIn("## Coverage", self.summary)
        self.assertIn("- Files of a type ingest does not read, so not counted: 3 (2 .pdf, 1 .png)", self.summary)
        self.assertIn("skipped: 2 .pdf files", self.said)

    def test_a_file_that_left_the_sources_is_no_longer_counted(self):
        self.source("a.txt", CALL)
        self.raw("b.pdf")
        self.ingest()
        (self.ws / "sources" / "b.pdf").unlink()
        self.assertEqual(self.skips(self.ingest()), [])
        self.assertEqual(self.build()["coverage"]["other_files"], [])
        self.assertNotIn("does not read", self.summary)

    def test_a_workspace_ingested_by_an_older_version_still_builds(self):
        self.source("a.txt", CALL)
        self.ingest()
        (self.ws / ".voice" / "other_files.json").unlink()
        self.assertEqual(self.build()["coverage"]["other_files"], [])

    def test_files_that_are_no_source_stay_silent(self):  # control
        self.source("a.txt", CALL)
        for name in (".DS_Store", "Thumbs.db", "thumbs.db", "Desktop.ini", ".hidden.pdf", "~$notes.docx", ".git/x.pdf"):
            self.raw(name)
        said = self.ingest()
        self.assertEqual(self.skips(said), [])
        self.assertNotIn("Export their text", said)

    def test_the_tools_own_output_is_no_source(self):  # control
        self.source("a.txt", CALL)
        self.config(sources=[{"path": "."}], report="out/voice.html")
        self.ingest()
        (self.ws / "out").mkdir()
        self.build()
        said = self.ingest()
        self.assertNotIn("voice.html", said)
        self.assertNotIn("summary.md", said)
        self.assertFalse([d.path for d in self.docs() if "summary" in d.path])

    def test_a_folder_with_a_kind_reads_text_of_any_extension_and_names_the_rest(self):
        self.config(sources=[{"path": "sources", "kind": "note"}])
        self.source("a.log", CALL)
        self.raw("b.pdf")
        self.raw("plain.pdf", b"%PDF-1.4\n1 0 obj\n")
        self.raw("c.docx", b"PK\x03\x04\x00\x00")
        said = self.ingest()
        self.assertEqual([d.path for d in self.docs()], ["sources/a.log"])
        self.assertEqual(self.skips(said), [
            "skipped: 2 .pdf files, a type ingest does not read: sources/b.pdf, sources/plain.pdf",
            "skipped: 1 .docx file, a type ingest does not read: sources/c.docx"])

    def test_a_file_inside_a_slack_export_is_named(self):
        self.source("slack/channels.json", [])
        self.source("slack/ext/2026-12-01.json", [{"user": "U1", "text": "We need SSO", "ts": "1"}])
        self.raw("slack/ext/files/plan.pdf")
        self.raw("slack/ext/.DS_Store")
        said = self.ingest()
        self.assertIn("Read 1 documents", said)
        self.assertEqual(self.skips(said), ["skipped: 1 .pdf file, a type ingest does not read: sources/slack/ext/files/plan.pdf"])

    def slack(self) -> None:
        self.source("slack/channels.json", [])
        self.source("slack/ext/2026-12-01.json", [{"user": "U1", "text": "We need SSO", "ts": "1"}])

    def test_a_readable_file_inside_a_slack_export_is_named_and_counted(self):
        self.slack()
        for name in ("call.txt", "ext/notes.txt", "ext/files/mail.eml", "ext/old/2026-11-01.json", "call.json"):
            self.source(f"slack/{name}", CALL)
        self.raw("slack/ext/plan.pdf")
        said = self.ingest()
        self.assertIn("Read 1 documents", said)
        self.assertEqual(self.skips(said), [
            "skipped: 1 .pdf file, a type ingest does not read: sources/slack/ext/plan.pdf",
            "skipped: 2 .json files, inside a Slack export, not read: sources/slack/call.json, sources/slack/ext/old/2026-11-01.json",
            "skipped: 2 .txt files, inside a Slack export, not read: sources/slack/call.txt, sources/slack/ext/notes.txt",
            "skipped: 1 .eml file, inside a Slack export, not read: sources/slack/ext/files/mail.eml"])
        self.assertIn("Move them out of the Slack export", said)
        self.build()
        self.assertIn("- Files of a type ingest does not read, so not counted: 1 (1 .pdf)", self.summary)
        self.assertIn("- Files inside a Slack export, not read: 5 (2 .json, 2 .txt, 1 .eml)", self.summary)
        self.assertIn("skipped: 2 .txt files, inside a Slack export", self.said)

    def test_slacks_own_files_stay_silent(self):  # control
        self.slack()
        for name in ("users", "groups", "dms", "mpims", "integration_logs", "canvases", "lists", "huddle_transcripts"):
            self.source(f"slack/{name}.json", [])
        said = self.ingest()
        self.assertIn("Read 1 documents", said)
        self.assertEqual(self.skips(said), [])
        self.assertEqual(self.build()["coverage"]["other_files"], [])

    def test_a_slack_day_with_no_message_from_a_person_is_named_and_counted(self):
        self.slack()
        self.source("slack/ext/2026-12-02.json", [{"subtype": "channel_join", "user": "U1", "text": "joined"}])
        self.source("slack/ext/2026-12-03.json", [{"subtype": "bot_message", "text": "Ticket opened"}])
        said = self.ingest()
        self.assertEqual(self.skips(said), ["skipped: 2 .json files, a Slack day with only join, leave or bot messages: "
                                            "sources/slack/ext/2026-12-02.json, sources/slack/ext/2026-12-03.json"])
        self.assertNotIn("Export their text", said)
        self.build()
        self.assertIn("- Slack days with only join, leave or bot messages, so not counted: 2 (2 .json)", self.summary)

    def test_a_folder_with_its_own_entry_inside_a_slack_export_is_not_named(self):  # control
        self.slack()
        self.source("slack/calls/a.txt", CALL)
        self.config(sources=[{"path": "sources"}, {"path": "sources/slack/calls"}])
        said = self.ingest()
        self.assertIn("Read 2 documents", said)
        self.assertEqual(self.skips(said), [])

    def test_a_readable_file_with_nothing_in_it_keeps_its_own_line(self):  # control
        self.source("empty.txt", "")
        self.assertEqual(self.skips(self.ingest()), ["skipped: sources/empty.txt: no readable text"])

    @unittest.skipUnless(shutil.which("node"), "node not installed")
    def test_the_coverage_tab_lists_them_only_when_there_are_any(self):
        self.source("a.txt", CALL)
        self.ingest()
        self.build()
        self.assertNotIn("does not read", self.coverage_tab())
        self.raw("b<i>.pdf" if os.name != "nt" else "b&i.pdf")
        self.raw("d.png")
        self.ingest()
        self.build()
        shown = self.coverage_tab()
        self.assertIn("Files of a type ingest does not read, so not counted (2: 1 .pdf, 1 .png)", shown)
        self.assertIn("sources/d.png", shown)
        self.slack()
        self.source("slack/ext/notes.txt", CALL)
        self.ingest()
        self.build()
        self.assertIn("Files inside a Slack export, not read (1: 1 .txt)", self.coverage_tab())
        self.assertIn("&lt;i&gt;.pdf" if os.name != "nt" else "b&amp;i.pdf", shown)

    def coverage_tab(self) -> str:
        html = (self.ws / "report.html").read_text(encoding="utf-8")
        js = self.tmp / "view.js"
        js.write_text("const document = undefined;\n" + html.split("<script>", 1)[1].split("</script>", 1)[0] +
                      "\nconsole.log(viewCoverage());", encoding="utf-8")
        return subprocess.run([shutil.which("node"), str(js)], capture_output=True, text=True, encoding="utf-8", check=True).stdout


if __name__ == "__main__":
    unittest.main()
