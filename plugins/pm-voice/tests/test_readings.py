"""What happens to the items Claude wrote: the quote check, themes, review decisions and views."""
from __future__ import annotations

import json
import unittest
from datetime import date

from helpers import SmallWorkspace
from voice_score import find_quote, merged_weights, score_themes


def item(quote: str, theme: str = "T", type: str = "request", **more) -> dict:
    return {"type": type, "theme": theme, "quote": quote, **more}


class TestQuotes(SmallWorkspace):
    def test_words_said_twice_go_to_the_named_speaker(self):  # u06-M02
        self.config(vendor={"name": "", "domains": [], "people": ["Dan"]})
        self.source("a.txt", "Dan: So you need the payroll export by March.\nAna: Yes, we need the payroll export by March.\n")
        self.ingest()
        q = "need the payroll export by March"
        self.read("a.txt", item(q, "A", speaker="Ana"), item(q, "B"), item(q, "C", speaker="Dan"), item(q, "D", "promise"))
        good, bad = self.verify()
        self.assertEqual(bad, [])
        self.assertEqual([(i["theme"], i["speaker"], i["relayed"]) for i in good],
                         [("A", "Ana", False), ("B", "Ana", False), ("C", "Dan", True), ("D", "Dan", False)])
        self.read("a.txt", item("So you need the payroll", speaker="Ana"))
        self.assertEqual(self.verify()[1][0]["why"], "quote is said by Dan, not Ana")

    def test_a_longer_name_is_another_person(self):  # u06-M11, the speaker check
        self.source("a.txt", "Daniela: We need the payroll export.\nBen Ruiz: And we need the hours file.\n")
        self.ingest()
        self.read("a.txt", item("need the payroll export", speaker="Dan"), item("need the hours file", speaker="Ben"))
        good, bad = self.verify()
        self.assertEqual([b["why"] for b in bad], ["quote is said by Daniela, not Dan"])
        self.assertEqual(good[0]["speaker"], "Ben Ruiz")

    def test_a_quote_cut_inside_a_word_is_refused(self):  # u06-M36
        turns = [{"text": "We are unable to export payroll hours."}, {"text": "I'm sure we can't wait. \"It costs $500 per site\", the team's lead said."}]
        why = "quote starts or ends in the middle of a word"
        for q in ("able to export payroll hours", "unable to export pay", "I'm sure we can", "t wait. It costs"):
            self.assertLess(find_quote(q, turns)[0], 0, q)
        self.assertEqual(find_quote("able to export payroll hours", turns), (-1, why))
        self.assertEqual(find_quote("unable to export payroll", turns)[0], 0)
        for q in ("we can't wait", "$500 per site", "It costs $500 per site\", the team's lead"):
            self.assertEqual(find_quote(q, turns)[0], 1, q)

    def test_two_points_in_one_sentence_are_both_kept(self):  # u06-M10
        self.accounts("Acme,customer,1,100,,,,,,,", "Globex,customer,1,100,,,,,,,")
        self.source("a.txt", "Ana: We are looking at Clockwell and Deputy this month.\n")
        self.ingest()
        q = "looking at Clockwell and Deputy"
        self.read("a.txt", item(q, "C", "competitor", competitor="Clockwell"), item(q, "C", "competitor", competitor="Deputy"),
                  item(q, "One"), item(q, "Two"), item(q, "One"), item(q, "One", account="Acme"), item(q, "One", account="Globex"))
        good, _ = self.verify()
        self.assertEqual([i["id"][-1] for i in good], ["0", "1", "2", "3", "5", "6"])

    def test_malformed_readings_are_refused_not_fatal(self):  # u06-M23
        self.source("a.txt", "Ana: We need the payroll export.\n")
        self.ingest()
        ok = item("need the payroll export")
        self.read("a.txt", "We need the payroll export", {**ok, "theme": 5}, {**ok, "type": ["pain"]}, {**ok, "account": 7}, ok)
        good, bad = self.verify()
        self.assertEqual((len(good), [b["why"] for b in bad]),
                         (1, ["item is not an object", "theme is not text", "type is not text", "account is not text"]))
        p = next((self.ws / ".voice" / "items").glob("a-*.json"))
        for text, why in (('{"items": null}', "items is not a list"), ('"x"', "the file is not a JSON object")):
            p.write_text(text, encoding="utf-8")
            self.assertEqual([(b["id"], b["why"]) for b in self.verify()[1]], [(p.stem, why)])
            self.build()
            self.assertIn("left: 1", self.run_voice("status"))

    def test_old_readings_are_not_counted_as_refused(self):  # u06-M25
        self.source("a.txt", "Ana: We need the payroll export.\n")
        self.ingest()
        old = self.read("a.txt", item("need the payroll export"))
        self.source("a.txt", "Ana: We need the payroll export.\nAna: Thanks a lot.\n")
        self.ingest()
        self.read("a.txt", item("need the payroll export"))
        said = self.run_voice("verify")
        self.assertIn("Checked: 1 items kept, 0 refused", said)
        self.assertIn(f"Old readings not used, their document changed or left the sources: {old}", said)
        self.assertEqual(self.build()["coverage"]["old_readings"], [old])
        self.assertNotIn("refused by the quote check", self.summary)


class TestThemesAndReview(SmallWorkspace):
    def setUp(self):
        super().setUp()
        self.source("a.txt", "Ana: We need the payroll export.\nAna: We need the hours file.\nAna: We need the bulk edit.\n")
        self.ingest()
        self.items = [item("need the payroll export", "A"), item("need the hours file", "B"), item("need the bulk edit", "C")]
        self.doc = self.read("a.txt", *self.items)

    def themes(self) -> list[str]:
        return [i["theme"] for i in self.verify()[0]]

    def review(self, *args) -> str:
        return self.run_voice("review", *args)

    def test_a_moved_item_follows_a_later_merge(self):  # u06-M22
        self.review("move", f"{self.doc}:0", "Payroll")
        self.assertEqual(self.themes()[0], "Payroll")
        self.review("merge", "Payroll", "Payroll export")
        self.assertEqual(self.themes()[0], "Payroll export")
        self.assertIn("to Payroll export (Payroll was merged into it)", self.review("move", f"{self.doc}:1", "Payroll"))
        self.review("add", "Payroll")
        self.assertEqual(self.themes()[1], "Payroll")

    def test_merging_back_does_not_split_the_theme(self):  # u06-M06
        self.review("merge", "A", "B")
        self.review("rename", "B", "A")
        self.assertEqual(self.themes(), ["A", "A", "C"])
        self.review("merge", "A", "C")
        self.review("merge", "C", "B")
        self.assertEqual(self.themes(), ["B", "B", "B"])
        p = self.ws / ".voice" / "themes.json"  # a loop an earlier version left behind
        p.write_text(json.dumps({"themes": {"A": {}}, "map": {"A": "B", "B": "A"}}), encoding="utf-8")
        self.review("merge", "B", "A")
        self.assertEqual(self.themes(), ["A", "A", "C"])

    def test_decisions_stay_with_their_item(self):  # u06-N02
        self.read("a.txt", item("never said this at all"), *self.items)
        self.review("reject", f"{self.doc}:2", "wrong")
        self.review("move", f"{self.doc}:3", "Moved")
        self.assertEqual(self.themes(), ["A", "Moved"])
        self.read("a.txt", *self.items)  # the refused item is deleted, as the skill says
        self.assertEqual(self.themes(), ["A", "Moved"])
        self.review("reject", f"{self.doc}:2", "also wrong")  # :2 is now another item than the one rejected before
        self.assertEqual(self.themes(), ["A"])
        self.assertIn("Nothing is rejected as", self.review("unreject", f"{self.doc}:0"))
        self.review("unreject", f"{self.doc}:2")
        self.assertEqual(self.themes(), ["A", "Moved"])

    def test_a_decision_that_fits_no_item_is_named(self):  # u06-N02
        self.review("reject", f"{self.doc}:1", "wrong")
        self.read("a.txt", self.items[0], self.items[2])
        self.assertEqual(self.themes(), ["A", "C"])
        self.assertIn(f"review decision on {self.doc}:1 fits no item now", self.run_voice("verify"))

    def test_decisions_from_an_earlier_version_still_apply(self):  # u06-N02 control
        (self.ws / ".voice" / "review.json").write_text(json.dumps({"rejected": {f"{self.doc}:1": "wrong"}, "moved": {}}), encoding="utf-8")
        self.assertEqual(self.themes(), ["A", "C"])
        self.review("move", f"{self.doc}:2", "D")
        self.read("a.txt", self.items[1], self.items[2])
        self.assertEqual(self.themes(), ["D"])


class TestViews(SmallWorkspace):
    def test_praise_is_not_the_same_gap(self):  # u06-M14
        self.accounts("Globex,lost,1,,50000,,,,,,", "Acme,customer,1,100,,,,,,,", "Initech,customer,1,100,,,,,,,")
        for a, text, kind in (("Globex", "The payroll export was missing", "pain"), ("Acme", "The payroll export works great", "praise"),
                              ("Initech", "The payroll export is slow", "pain")):
            self.source(f"{a}.txt", f"Account: {a}\nDate: 2026-12-01\n\nAna: {text}.\n")
            self.ingest()
            self.read(f"{a}.txt", item(text, "Payroll export", kind))
        self.assertEqual(self.build()["views"]["lost_gaps"][0]["won_accounts"], ["Initech"])

    def test_one_competitor_in_two_spellings_is_one_row(self):  # u06-M24
        self.accounts("Acme,customer,1,100,,,,,,,", "Globex,customer,1,100,,,,,,,")
        for a, name in (("Acme", "clockwell"), ("Globex", "Clockwell")):
            self.source(f"{a}.txt", f"Account: {a}\nDate: 2026-12-01\n\nAna: then {name} gave us a price.\n")
            self.ingest()
            self.read(f"{a}.txt", item(f"then {name} gave us a price", "C", "competitor", competitor=name))
        self.build()
        self.assertIn("- Clockwell: 2 accounts (Acme, Globex)", self.summary)

    def test_a_competitor_a_lost_account_names_is_not_called_the_winner(self):  # u06-M21
        self.accounts("Globex,lost,1,,50000,,,,,,", "Acme,customer,1,100,,,,,,,")
        said = [("Globex", "We dropped Clockwell two years ago", "Clockwell"), ("Globex", "We chose Shiftly over you", "Shiftly"),
                ("Acme", "We also looked at Deputy", "Deputy")]
        for a in ("Globex", "Acme"):
            self.source(f"{a}.txt", f"Account: {a}\nDate: 2026-12-01\n\n" + "".join(f"Gus: {q}.\n" for b, q, _ in said if b == a))
            self.ingest()
            self.read(f"{a}.txt", *[item(q, "C", "competitor", competitor=c) for b, q, c in said if b == a])
        self.build()
        for c in ("Clockwell", "Shiftly"):
            self.assertIn(f"- {c}: 1 accounts (Globex); named by lost accounts: Globex", self.summary)
        self.assertNotIn("lost to them", self.summary)
        self.assertIn("- Deputy: 1 accounts (Acme)\n", self.summary)

    def promises(self, *said) -> dict:
        """One promise per (date, status, due), all in one theme; returns the row."""
        self.config(vendor={"name": "", "domains": [], "people": ["Dan"]})
        self.accounts("Acme,customer,1,100,,,,,,,")
        for n, (day, status, due) in enumerate(said):
            self.source(f"p{n}.txt", f"Account: Acme\n{f'Date: {day}' if day else 'Title: x'}\n\nDan: This is promise number {n} to you.\n")
            self.ingest()
            self.read(f"p{n}.txt", item(f"This is promise number {n}", "SSO", "promise", summary=f"promise {n}", status=status, due=due))
        rows = self.build()["views"]["promises"]
        self.assertEqual(len(rows), 1)
        return rows[0]

    def test_a_later_promise_is_not_hidden_by_a_kept_one(self):  # u06-N04
        p = self.promises(("2026-08-01", "kept", "2026-08-30"), ("2026-11-01", "", "2027-01-20"))
        self.assertEqual((p["state"], p["due"], p["summary"], p["slipped"], len(p["ids"])), ("open", "2027-01-20", "promise 1", False, 2))
        self.assertIn("- Acme: promise 1 (said by Dan on 2026-11-01, due 2027-01-20, open)", self.summary)

    def test_a_later_promise_past_its_date_is_overdue(self):  # u06-N04
        self.assertEqual(self.promises(("2026-08-01", "kept", ""), ("2026-11-01", "", "2026-12-05"))["state"], "overdue")

    def test_a_kept_promise_does_not_lend_its_date(self):  # u06-N04
        p = self.promises(("2026-08-01", "kept", "2026-08-30"), ("2026-11-01", "", ""))
        self.assertEqual((p["state"], p["due"]), ("open", ""))

    def test_undated_and_same_day_promises_stay_open(self):  # u06-N04
        self.assertEqual(self.promises(("", "", ""), ("2026-11-01", "kept", ""))["state"], "open")

    def test_same_day_promises_stay_open(self):  # u06-N04
        self.assertEqual(self.promises(("2026-11-01", "", ""), ("2026-11-01", "kept", ""))["state"], "open")

    def test_an_undated_kept_does_not_close_a_dated_promise(self):  # u06-N04
        self.assertEqual(self.promises(("", "kept", ""), ("2026-11-01", "", ""))["state"], "open")

    def test_a_promise_kept_last_is_kept(self):  # u06-N04 control
        p = self.promises(("2026-08-01", "", "2026-08-30"), ("2026-11-01", "shipped", ""))
        self.assertEqual((p["state"], p["due"], p["summary"]), ("kept", "2026-08-30", "promise 0"))
        self.assertNotIn("Promises not yet kept", self.summary)

    def test_a_single_undated_kept_promise_is_kept(self):  # u06-N04 control
        self.assertEqual(self.promises(("", "kept", ""))["state"], "kept")

    def test_small_scores_keep_their_order(self):  # u06-M13
        w = merged_weights({"half_life_days": 30})
        one = {"account": "A", "severity": 2, "kind": "call", "type": "request"}
        rows = score_themes([{**one, "theme": "Older", "date": "2026-01-01"}, {**one, "theme": "Recent", "date": "2026-02-01"}],
                            {"A": {"stage": "customer"}}, w, date(2028, 12, 9))
        self.assertEqual([r["theme"] for r in rows], ["Recent", "Older"])
        self.assertGreater(rows[0]["score"], rows[1]["score"])

    def test_a_top_score_of_zero_still_builds(self):  # u06-M13
        self.config(vendor={"name": "", "domains": [], "people": ["Dan"]}, weights={"relayed": 0})
        self.source("a.txt", "Dan: Ana told me they need the export.\n")
        self.ingest()
        self.read("a.txt", item("they need the export"))
        self.build()
        self.assertIn("| 1 | T | 0 |", self.summary)


if __name__ == "__main__":
    unittest.main()
