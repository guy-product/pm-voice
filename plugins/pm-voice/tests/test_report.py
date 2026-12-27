"""The filter bar of the report reaches every tab."""
from __future__ import annotations

import json
import shutil
import subprocess
import unittest

from helpers import SmallWorkspace, voice


@unittest.skipUnless(shutil.which("node"), "node not installed")
class TestReportFilters(SmallWorkspace):
    """The report's own script, run in node with a stand-in page."""

    def run_js(self, tail: str) -> str:
        html = (self.ws / "report.html").read_text(encoding="utf-8")
        script = html.split("<script>", 1)[1].split("</script>", 1)[0]
        js = self.tmp / "view.js"
        js.write_text("const document = undefined;\n" + script + "\n" + tail, encoding="utf-8")
        return subprocess.run([shutil.which("node"), str(js)], capture_output=True, text=True, encoding="utf-8", check=True).stdout

    def view(self, tab: str, **state) -> str:
        sets = "".join(f"state.{k} = {'new Set(' + json.dumps(v) + ')' if k == 'stage' else json.dumps(v)};\n" for k, v in state.items())
        return self.run_js(sets + f"console.log(view{tab}(filtered()));")

    def test_a_theme_only_one_account_raised_is_marked(self):
        shutil.rmtree(self.ws)
        self.run_voice("init", str(self.ws), "--example", ws=False)
        self.ingest()
        self.build()
        one, flag = "Availability on schedule screen", "only Harborline Cafes</span>"
        self.assertIn(f"| {one} (only Harborline Cafes) |", (self.ws / "summary.md").read_text(encoding="utf-8"))
        self.assertIn(flag, self.view("Themes"))
        self.assertNotIn("No other account raised this\">only Northgate Hotels", self.view("Themes", stage=["poc"]))  # a filter hides accounts, it does not remove them
        self.assertNotIn(flag, self.view("Themes", account="Harborline Cafes"))  # every theme is, once the reader picks an account

    def test_the_weights_panel_names_what_has_no_slider(self):
        shutil.rmtree(self.ws)
        self.run_voice("init", str(self.ws), "--example", ws=False)
        self.ingest()
        for on, want in ((["revenue", "channel"], "No slider: channel, item type."), (["revenue"], "No slider: item type."), ([], "")):
            self.config(weigh_on=on)
            self.build()
            note = self.run_js("console.log(weighNote());")
            self.assertEqual("No slider" in note, bool(want), on)
            self.assertIn(want, note)
        self.assertIn("Not weighed: revenue, tier, stage, recency, severity, channel.", note)

    def test_filters_reach_every_tab(self):
        shutil.rmtree(self.ws)
        self.run_voice("init", str(self.ws), "--example", ws=False)
        self.ingest()
        self.build()
        risk = self.view("Risk")
        self.assertIn("Willowbrook", risk)
        self.assertNotIn("Willowbrook", self.view("Risk", account="Saltmarsh Fitness"))
        self.assertNotIn("Willowbrook", self.view("Risk", stage=["poc"]))
        self.assertNotIn("Willowbrook", self.view("Risk", since="2026-12-08"))
        self.assertEqual(self.view("Risk", account="Willowbrook Pharmacies").count("<tr><td>"), 1)
        every = self.view("Competitors")
        self.assertIn("Emberline", every)
        self.assertIn("<th>Named by lost accounts</th>", every)
        only = self.view("Competitors", account="Northgate Hotels")
        self.assertIn("Northgate", only)
        self.assertNotIn("Emberline", only)
        self.assertIn("No competitor mentions match", self.view("Competitors", text="no such words anywhere"))
        lost = self.view("Lost", account="Tidewell Garden Centres")
        self.assertIn("Tidewell", lost)
        self.assertNotIn("Emberline", lost)
        self.assertIn("No promises match", self.view("Promises", stage=["lost"], account="Northgate Hotels"))

    def test_text_from_a_source_stays_text(self):
        self.source("c.txt", "Date: 2026-12-01\nKind: <img src=x onerror=alert(1)>\n\nAna: Our page shows <!-- <script>alert(1)</script> here.\n")
        self.ingest()
        self.read("c.txt", {"type": "pain", "theme": "Widget", "quote": "Our page shows <!-- <script>alert(1)</script> here"})
        self.build()
        data = (self.ws / "report.html").read_text(encoding="utf-8").split("const DATA = ", 1)[1].split("\n", 1)[0]
        self.assertIn("alert(1)", data)
        self.assertNotIn("<", data)
        self.assertNotIn("<img", self.view("Coverage"))
        self.assertIn("Our page shows <!-- <script>", self.run_js("console.log(DATA.items[0].quote);"))

    def test_equal_scores_rank_as_the_summary_does(self):
        self.config(weigh_on=[])
        for i, theme in enumerate(("iOS app offline", "Zoom integration", "\u00e9tat export")):
            self.source(f"c{i}.txt", f"Date: 2026-12-01\nAccount: A{i}\n\nAna: We need this one here.\n")
            self.ingest()
            self.read(f"c{i}.txt", {"type": "request", "theme": theme, "quote": "We need this one here"})
        want = [r["theme"] for r in self.build()["ranked"]]
        self.assertEqual(len(want), 3)
        got = json.loads(self.run_js("console.log(JSON.stringify(score(DATA.items, DATA.accounts, DATA.weights, DATA.today).map(x => x.theme)));"))
        self.assertEqual(got, want)

    def test_without_filters_the_views_show_what_the_build_counted(self):  # control
        shutil.rmtree(self.ws)
        self.run_voice("init", str(self.ws), "--example", ws=False)
        self.ingest()
        v = self.build()["views"]
        for tab, n in (("Competitors", len(v["competitors"])), ("Promises", len(v["promises"])), ("Lost", len(v["lost_gaps"]))):
            self.assertEqual(self.view(tab).count('class="row"'), n, tab)
        shown = self.view("Competitors")
        for c in v["competitors"]:
            self.assertIn(f'<td class="num">{voice.money(c["arr"]) if c["arr"] else ""}</td>', shown)


if __name__ == "__main__":
    unittest.main()
