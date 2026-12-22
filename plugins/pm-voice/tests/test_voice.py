"""Tests for pm-voice. Run: python -B -m unittest discover -s plugins/pm-voice/tests"""
from __future__ import annotations

import io
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from datetime import date
from pathlib import Path

HERE = Path(__file__).resolve().parent
PLUGIN = HERE.parent
sys.path.insert(0, str(PLUGIN / "scripts"))

import voice  # noqa: E402
from voice_score import find_quote, merged_weights, score_themes, account_values  # noqa: E402
from voice_sources import collect  # noqa: E402


def run(*args) -> str:
    buf = io.StringIO()
    with redirect_stdout(buf):
        voice.main(list(args))
    return buf.getvalue()


class Workspace(unittest.TestCase):
    """A copy of the example company, read and built."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = Path(tempfile.mkdtemp())
        cls.ws = cls.tmp / "ws"
        run("init", str(cls.ws), "--example")
        cls.ingest = run("--ws", str(cls.ws), "ingest")
        cls.build = run("--ws", str(cls.ws), "build")
        cls.data = json.loads((cls.ws / ".voice" / "data.json").read_text(encoding="utf-8"))

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def items_file(self, doc_prefix: str) -> Path:
        return next((self.ws / ".voice" / "items").glob(doc_prefix + "*.json"))


class TestReaders(Workspace):
    def test_every_example_file_is_read(self):
        self.assertIn("Read 35 documents: 14 call, 6 email, 5 slack, 10 ticket", self.ingest)

    def test_every_document_finds_its_account(self):
        self.assertNotIn("unassigned:", self.ingest)
        how = {d["path"]: d for d in map(json.loads, (self.ws / ".voice" / "docs.jsonl").read_text(encoding="utf-8").splitlines())}
        self.assertEqual(how["sources/slack/ext-willowbrook/2026-11-03.json"]["account_how"], "slack channel")
        self.assertEqual(how["sources/email/2026-11-24-bramble-pricing.eml"]["account_how"], "email domain")
        self.assertEqual(how["sources/tickets/support.csv#T-1041"]["account_how"], "column")

    def test_example_needs_no_new_reading(self):
        self.assertIn("Left for Claude to read: 0 of 35", self.ingest)

    def test_vtt_speakers(self):
        txt = next((self.ws / ".voice" / "docs").glob("2026-11-18-harborline-qbr-*.txt")).read_text(encoding="utf-8")
        self.assertIn("Marta Okafor (customer): Exactly. Fill the shifts from availability", txt)
        self.assertIn("Dana (your team):", txt)

    def test_email_drops_signature_quote_lines(self):
        p = self.tmp / "mail"
        p.mkdir()
        (p / "a.eml").write_bytes((
            "From: A <a@x.example>\r\nTo: b@y.example\r\nSubject: Hi\r\nDate: Tue, 01 Dec 2026 10:00:00 +0000\r\n\r\n"
            "We need bulk close.\r\n\r\nOn Mon, 30 Nov 2026 someone wrote:\r\n> old text\r\n").encode("utf-8"))
        docs, _ = collect(self.tmp, [{"path": "mail"}])
        self.assertEqual(len(docs), 1)
        self.assertEqual(docs[0].date, "2026-12-01")
        self.assertEqual([t.text for t in docs[0].turns], ["We need bulk close."])

    def test_mbox(self):
        p = self.tmp / "box"
        p.mkdir()
        msg = "From: A <a@x.example>\nSubject: S{n}\nDate: Tue, 0{n} Dec 2026 10:00:00 +0000\n\nBody number {n} is here.\n\n"
        (p / "m.mbox").write_text("".join("From a@x.example Tue Dec  1 10:00:00 2026\n" + msg.format(n=n) for n in (1, 2)), encoding="utf-8")
        docs, _ = collect(self.tmp, [{"path": "box"}])
        self.assertEqual(sorted(d.title for d in docs), ["S1", "S2"])

    def test_gong_json(self):
        p = self.tmp / "gong"
        p.mkdir()
        (p / "call.json").write_text(json.dumps({
            "title": "Demo", "date": "2026-11-02T10:00:00Z",
            "parties": [{"speakerId": "1", "name": "Ana Customer"}, {"speakerId": "2", "name": "Rep Person"}],
            "callTranscripts": [{"callId": "9", "transcript": [
                {"speakerId": "1", "sentences": [{"start": 1, "text": "We need an API"}, {"start": 2, "text": "for real time."}]},
                {"speakerId": "2", "sentences": [{"start": 3, "text": "Noted."}]}]}]}), encoding="utf-8")
        docs, _ = collect(self.tmp, [{"path": "gong"}])
        d = docs[0]
        self.assertEqual(d.date, "2026-11-02")
        self.assertEqual(d.turns[0].speaker, "Ana Customer")
        self.assertEqual(d.turns[0].text, "We need an API for real time.")

    def test_unresolved_workspace_path(self):
        p = self.tmp / "unresolved"
        p.mkdir()
        (p / "a.txt").write_text("Title: X\nDate: 2026-11-01\n\nAna: We need an audit log export.\n", encoding="utf-8")
        docs, skipped = collect(self.tmp / "mail" / "..", [{"path": "unresolved"}])
        self.assertEqual([d.path for d in docs], ["unresolved/a.txt"])

    def test_same_text_twice_counts_once(self):
        p = self.tmp / "dupe"
        p.mkdir()
        for n in ("a.txt", "b.txt"):
            (p / n).write_text("Title: X\nDate: 2026-11-01\n\nAna: We need bulk close badly.\n", encoding="utf-8")
        docs, skipped = collect(self.tmp, [{"path": "dupe"}])
        self.assertEqual(len(docs), 1)
        self.assertTrue(any("counted once" in s for s in skipped))


class TestQuoteCheck(unittest.TestCase):
    turns = [{"speaker": "Ana", "text": "We need to close fifty alerts in one go."},
             {"speaker": "Rep", "text": "Bulk close is on the list."}]

    def test_exact_quote_passes(self):
        self.assertEqual(find_quote("close fifty alerts in one go", self.turns), (0, ""))

    def test_case_spacing_and_curly_quotes_pass(self):
        self.assertEqual(find_quote("We  NEED to close", self.turns)[0], 0)
        self.assertEqual(find_quote("\u201cBulk close is on the list\u201d", self.turns)[0], 1)

    def test_invented_quote_refused(self):
        self.assertEqual(find_quote("We need to close a hundred alerts", self.turns), (-1, "quote not found in the source"))

    def test_stitched_quote_refused(self):
        self.assertEqual(find_quote("close fifty ... in one go", self.turns)[1], "quote joins two places with an ellipsis")
        self.assertEqual(find_quote("in one go. Bulk close is", self.turns)[1], "quote runs across two speaker turns")

    def test_too_short_refused(self):
        self.assertEqual(find_quote("bulk close", self.turns)[1], "quote shorter than 3 words")


class TestVerify(Workspace):
    def setUp(self):
        self.path = self.items_file("2026-11-18-harborline-qbr-")
        self.saved = self.path.read_text(encoding="utf-8")

    def tearDown(self):
        self.path.write_text(self.saved, encoding="utf-8")

    def add(self, item: dict) -> list:
        data = json.loads(self.saved)
        data["items"].append(item)
        self.path.write_text(json.dumps(data), encoding="utf-8")
        ws = voice.WS(self.ws)
        good, bad, _ = voice.verify(ws)
        return [b for b in bad if b["id"].startswith(data["doc_id"])]

    def test_example_has_no_refusals(self):
        self.assertEqual(self.data["coverage"]["refused"], [])

    def test_invented_quote_is_refused(self):
        bad = self.add({"type": "request", "theme": "X", "quote": "We will cancel unless you ship SSO", "speaker": "Marta Okafor"})
        self.assertEqual(bad[0]["why"], "quote not found in the source")

    def test_wrong_speaker_is_refused(self):
        bad = self.add({"type": "request", "theme": "X", "quote": "One view for all my cafes and let me move people", "speaker": "Marta Okafor"})
        self.assertIn("said by Ben Ruiz", bad[0]["why"])

    def test_customer_cannot_make_a_promise(self):
        bad = self.add({"type": "promise", "theme": "X", "quote": "One view for all my cafes and let me move people", "speaker": "Ben Ruiz"})
        self.assertEqual(bad[0]["why"], "a promise must be said by your team")

    def test_unknown_type_and_account_refused(self):
        self.assertIn("unknown type", self.add({"type": "idea", "theme": "X", "quote": "One view for all my cafes"})[0]["why"])
        self.assertIn("not in the accounts file", self.add({"type": "request", "theme": "X", "quote": "One view for all my cafes", "account": "Nobody Inc"})[0]["why"])

    def test_rep_saying_a_customer_point_is_relayed(self):
        self.add({"type": "request", "theme": "Automatic scheduling", "quote": "So you need the schedule to build itself", "speaker": "Noa"})
        good, _, _ = voice.verify(voice.WS(self.ws))
        it = [i for i in good if i["quote"] == "So you need the schedule to build itself"][0]
        self.assertTrue(it["relayed"])
        self.assertEqual(it["side"], "your team")

    def test_changed_document_is_read_again(self):
        data = json.loads(self.saved)
        data["doc_hash"] = "0000"
        self.path.write_text(json.dumps(data), encoding="utf-8")
        out = run("--ws", str(self.ws), "todo")
        self.assertEqual(json.loads(out)["left"], 1)


class TestScoring(unittest.TestCase):
    today = date(2026, 12, 9)
    accounts = {
        "Big": {"stage": "customer", "tier": 1, "arr": 400000},
        "Small": {"stage": "customer", "tier": 3, "arr": 40000},
        "Trial": {"stage": "poc", "tier": 2, "potential_arr": 200000},
    }

    def item(self, acct, theme="T", sev=2, d="2026-12-01", kind="call", t="request", relayed=False):
        return {"account": acct, "theme": theme, "severity": sev, "date": d, "kind": kind, "type": t, "relayed": relayed}

    def test_one_account_repeating_counts_once(self):
        w = merged_weights({"depth": 0})
        one = score_themes([self.item("Small")], self.accounts, w, self.today)[0]["score"]
        ten = score_themes([self.item("Small")] * 10, self.accounts, w, self.today)[0]["score"]
        self.assertAlmostEqual(one, ten)

    def test_breadth_beats_one_loud_account(self):
        w = merged_weights({})
        items = [self.item("Small", "Loud")] * 8 + [self.item("Trial", "Loud", sev=1, d="2026-06-01"),
                                                    self.item("Small", "Broad"), self.item("Trial", "Broad")]
        rows = score_themes(items, self.accounts, w, self.today)
        self.assertEqual(rows[0]["theme"], "Broad")
        loud = [r for r in rows if r["theme"] == "Loud"][0]
        self.assertTrue(loud["loud"])
        self.assertEqual(loud["top_account"], "Small")

    def test_revenue_weight_moves_the_ranking(self):
        items = [self.item("Big", "A"), self.item("Small", "B", sev=3)]
        no_money = score_themes(items, self.accounts, merged_weights({"revenue": 0, "tier": 0}), self.today)
        money = score_themes(items, self.accounts, merged_weights({"revenue": 5}), self.today)
        self.assertEqual(no_money[0]["theme"], "B")
        self.assertEqual(money[0]["theme"], "A")

    def test_recency_half_life(self):
        w = merged_weights({"half_life_days": 30})
        new = score_themes([self.item("Big", d="2026-12-09")], self.accounts, w, self.today)[0]["score"]
        old = score_themes([self.item("Big", d="2026-11-09")], self.accounts, w, self.today)[0]["score"]
        self.assertAlmostEqual(old / new, 0.5)
        w0 = merged_weights({"half_life_days": 0})
        self.assertAlmostEqual(score_themes([self.item("Big", d="2025-01-01")], self.accounts, w0, self.today)[0]["score"],
                               score_themes([self.item("Big")], self.accounts, w0, self.today)[0]["score"])

    def test_relayed_weighs_less(self):
        w = merged_weights({})
        own = score_themes([self.item("Big")], self.accounts, w, self.today)[0]["score"]
        rel = score_themes([self.item("Big", relayed=True)], self.accounts, w, self.today)[0]["score"]
        self.assertAlmostEqual(rel / own, 0.5)

    def test_praise_and_promises_do_not_rank(self):
        rows = score_themes([self.item("Big", t="praise"), self.item("Big", t="promise")], self.accounts, merged_weights({}), self.today)
        self.assertEqual(rows, [])

    def test_stage_weight(self):
        vals = account_values(self.accounts, merged_weights({"stage": {"poc": 2.0}}))
        base = account_values(self.accounts, merged_weights({}))
        self.assertAlmostEqual(vals["Trial"] / base["Trial"], 2.0 / 0.9, places=5)


class TestWeighOn(unittest.TestCase):
    accounts = {"Big": {"stage": "customer", "tier": 1, "arr": 400000},
                "Small": {"stage": "churned", "tier": 3, "arr": 40000}}

    def test_none_makes_every_account_equal(self):
        from voice_score import apply_weigh_on
        w = apply_weigh_on(merged_weights({}), [])
        vals = account_values(self.accounts, w)
        self.assertEqual(vals["Big"], vals["Small"])
        self.assertEqual((w["half_life_days"], w["severity"]), (0, 0))
        self.assertEqual(set(w["source"].values()), {1.0})

    def test_none_makes_every_mention_equal(self):  # u06-M16
        from voice_score import apply_weigh_on
        accounts = {a: {"stage": "customer"} for a in "ABC"}
        items = [{"account": a, "theme": t, "type": k, "date": "2026-12-01", "kind": "call"}
                 for a, t, k in (("A", "one", "blocker"), ("B", "two", "question"), ("C", "two", "question"))]

        def order(weigh_on):
            return [(r["theme"], r["score"]) for r in score_themes(items, accounts, apply_weigh_on(merged_weights({}), weigh_on), date(2026, 12, 9))]
        self.assertEqual(order([]), [("two", 2.0), ("one", 1.0)])
        self.assertEqual([t for t, _ in order(["revenue"])], ["one", "two"])  # control: any factor on keeps the type weights

    def test_only_picked_factors_stay_on(self):
        from voice_score import apply_weigh_on
        w = apply_weigh_on(merged_weights({"revenue": 5, "tier": 4}), ["revenue", "recency"])
        self.assertEqual((w["revenue"], w["tier"], w["half_life_days"]), (5, 0, 90))
        self.assertEqual(set(w["stage"].values()), {1.0})

    def test_config_weigh_on_reaches_the_report(self):
        tmp = Path(tempfile.mkdtemp())
        try:
            ws = tmp / "ws"
            run("init", str(ws), "--example")
            cfg = json.loads((ws / "voice.config.json").read_text(encoding="utf-8"))
            cfg["weigh_on"] = ["recency"]
            (ws / "voice.config.json").write_text(json.dumps(cfg), encoding="utf-8")
            run("--ws", str(ws), "ingest")
            run("--ws", str(ws), "build")
            data = json.loads((ws / ".voice" / "data.json").read_text(encoding="utf-8"))
            self.assertEqual(data["weigh_on"], ["recency"])
            self.assertEqual(len(set(data["account_values"].values())), 1)
            self.assertIn("Not weighed: revenue, tier, stage, severity, channel", (ws / "summary.md").read_text(encoding="utf-8"))
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


class TestReportMatchesPython(Workspace):
    def test_sliders_use_the_same_math(self):
        node = shutil.which("node")
        if not node:
            self.skipTest("node not installed")
        html = (self.ws / "report.html").read_text(encoding="utf-8")
        script = html.split("<script>", 1)[1].split("</script>", 1)[0]
        js = self.tmp / "report.js"
        js.write_text("const document = undefined;\n" + script.replace("const $ =", "const $$unused =") +
                      "\nconst r = score(DATA.items, DATA.accounts, DATA.weights, DATA.today);"
                      "\nconsole.log(JSON.stringify(r.map(x => [x.theme, x.score, x.loud])));", encoding="utf-8")
        got = json.loads(subprocess.run([node, str(js)], capture_output=True, text=True, check=True).stdout)
        want = [[r["theme"], r["score"], r["loud"]] for r in self.data["ranked"]]
        self.assertEqual([g[0] for g in got], [w[0] for w in want])
        for g, w in zip(got, want):
            self.assertAlmostEqual(g[1], w[1], places=3)
            self.assertEqual(g[2], w[2])


class TestViews(Workspace):
    def test_top_theme(self):
        self.assertEqual(self.data["ranked"][0]["theme"], "Automatic scheduling")

    def test_revenue_at_risk(self):
        risk = {r["account"] for r in self.data["views"]["at_risk"]}
        self.assertIn("Willowbrook Pharmacies", risk)
        self.assertNotIn("Northgate Hotels", risk)

    def test_promise_slip_found(self):
        p = [p for p in self.data["views"]["promises"] if p["account"] == "Northgate Hotels" and p["theme"] == "Automatic scheduling"][0]
        self.assertTrue(p["slipped"])
        self.assertGreater(p["times"], 1)

    def test_competitors_named_by_lost_accounts(self):
        c = self.data["views"]["competitors"][0]
        self.assertEqual(c["competitor"], "Clockwell")
        self.assertEqual(c["named_by_lost"], ["Emberline Cinemas", "Tidewell Garden Centres"])

    def test_lost_deal_gap_shows_customers_who_stayed(self):
        g = {r["theme"]: r for r in self.data["views"]["lost_gaps"]}
        self.assertIn("Tidewell Garden Centres", g["Payroll export"]["lost_accounts"])
        self.assertIn("Copperpot Bakeries", g["Payroll export"]["won_accounts"])

    def test_report_is_one_file_with_data(self):
        html = (self.ws / "report.html").read_text(encoding="utf-8")
        self.assertNotIn("/*__DATA__*/null", html)
        self.assertNotIn("<script src", html)
        self.assertIn("Rosterkind", html)


class TestReview(Workspace):
    def test_reject_and_merge_survive_a_rebuild(self):
        ws = str(self.ws)
        item = self.data["items"][0]["id"]
        run("--ws", ws, "review", "reject", item, "wrong")
        run("--ws", ws, "review", "merge", "Import failure alerts", "Time clock import reliability")
        run("--ws", ws, "build")
        data = json.loads((self.ws / ".voice" / "data.json").read_text(encoding="utf-8"))
        self.assertNotIn(item, {i["id"] for i in data["items"]})
        self.assertNotIn("Import failure alerts", {i["theme"] for i in data["items"]})
        run("--ws", ws, "review", "unreject", item)


if __name__ == "__main__":
    unittest.main()
