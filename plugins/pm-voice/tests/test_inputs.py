"""What each source format gives: every word kept, under the right speaker and account, or named as not read."""
from __future__ import annotations

import io
from contextlib import redirect_stderr

from helpers import HEAD, SmallWorkspace


class TestBadFiles(SmallWorkspace):
    def test_a_slack_day_file_with_no_date_in_its_name_is_undated_and_named(self):
        self.source("slack/users.json", [{"id": "U1", "real_name": "Ana"}])
        self.source("slack/ext/notes.json", [{"user": "U1", "ts": "1", "text": "We need the export."}])
        said = self.ingest()
        self.assertEqual([d.date for d in self.docs()], [""])
        self.assertIn("the date 'notes' is not YYYY-MM-DD", said)

    def test_a_config_with_a_bom_loads_and_a_broken_one_gives_one_line(self):
        self.source("c.txt", "Date: 2026-12-01\n\nAna: We need the export.\n")
        p = self.ws / "voice.config.json"
        good = p.read_bytes()
        p.write_bytes(b"\xef\xbb\xbf" + good)
        self.ingest()
        for bad in (good[:-3], b"", b"[]"):
            p.write_bytes(bad)
            with redirect_stderr(io.StringIO()) as err, self.assertRaises(SystemExit):
                self.run_voice("status")
            self.assertEqual(err.getvalue().count("\n"), 1, err.getvalue())
            self.assertIn("voice.config.json", err.getvalue())


class TestWhoseSide(SmallWorkspace):
    def test_first_names_match_whole(self):
        self.config(vendor={"name": "Arc", "domains": ["acme.co"], "people": ["Dan", "Sam"]})
        self.source("c.txt", "Date: 2026-12-01\n\nDaniela Cruz: We will cancel without the export.\nSamantha Lee: Same here.\n"
                             "Marcus: We agree.\nDan-Ola: Yes we do.\nAna <ana@acme.com>: And us.\n"
                             "Dan: Understood.\nDan Levi (AE): Noted.\nSam: Ok.\nKim (Arc): Ok.\nLee <lee@acme.co>: Ok.\n")
        sides = [x.split("(")[-1].split(")")[0] for x in self.lines()]
        self.assertEqual(sides, ["customer"] * 5 + ["your team"] * 5)
        self.read("c.txt", {"type": "promise", "theme": "X", "quote": "We will cancel without the export", "speaker": "Daniela Cruz"})
        self.assertEqual(self.verify()[1][0]["why"], "a promise must be said by your team")

    def test_vendor_domain_decides_for_email_and_slack_senders(self):
        self.config(vendor={"name": "", "domains": ["vendo.example"], "people": []})
        self.source("e.eml", HEAD.replace("Ana <ana@acme.example>", "Priya Shah <priya@vendo.example>") + "\nYou need automatic scheduling.\n")
        self.source("f.eml", HEAD + "\nWe need the export.\n")
        self.source("slack/users.json", [{"id": "U1", "real_name": "Priya Shah", "profile": {"email": "priya@vendo.example"}},
                                         {"id": "U2", "real_name": "Ana", "profile": {"email": "ana@acme.example"}}])
        self.source("slack/ext/2026-12-01.json", [{"user": "U1", "ts": "1", "text": "We ship it in March."}, {"user": "U2", "ts": "2", "text": "Good."}])
        self.source("j.json", {"date": "2026-12-01", "attendees": [{"name": "Priya Shah", "email": "priya@vendo.example"}, {"name": "Ana"}],
                               "transcript": [{"speaker": "Priya Shah", "text": "Hello all."}, {"speaker": "Ana", "text": "Hi."}]})
        self.source("t.csv", "id,date,requester,email,body\n1,2026-12-01,Priya Shah,priya@vendo.example,Logged for a customer\n")
        for name in ("e.eml", "slack", "j.json", "t.csv"):
            self.assertIn("Priya Shah (your team)", self.lines(name)[0], name)
        self.assertIn("Ana (customer)", self.lines("f.eml")[0])
        self.assertIn("Ana (customer)", self.lines("slack")[1])
        self.read("e.eml", {"type": "pain", "theme": "S", "quote": "You need automatic scheduling"})
        self.read("slack", {"type": "promise", "theme": "S", "quote": "We ship it in March"})
        good, bad = self.verify()
        self.assertEqual(bad, [])
        self.assertEqual({(i["type"], i["side"], i["relayed"]) for i in good}, {("pain", "your team", True), ("promise", "your team", False)})


class TestEmail(SmallWorkspace):
    HTML = HEAD + "Content-Type: text/html; charset=utf-8\n\n"

    def said(self, mail: str) -> list[str]:
        self.source("m.eml", mail)
        return [x.split(": ", 1)[1] for x in self.lines("m.eml")]

    def test_html_history_is_cut(self):
        gmail = ('<div>We need payroll export.</div><div class="gmail_quote"><div>On Mon, Nov 30, 2026 Dan &lt;<a href="mailto:dan@v.example">'
                 'dan@v.example</a>&gt; wrote:<br></div><blockquote>We will ship SSO in March.</blockquote></div>')
        outlook = ("<p>We need payroll export.</p><div style='border-top:solid'><p><b>From:</b> Dan Levi<br><b>Sent:</b> Monday<br>"
                   "<b>To:</b> Ana<br><b>Subject:</b> plan</p></div><p>We will ship SSO in March.</p>")
        for body in (gmail, outlook):
            self.assertEqual(self.said(self.HTML + body + "\n"), ["We need payroll export."])

    def test_html_text_reads_as_the_customer_wrote_it(self):
        got = self.said(self.HTML + "<style>p{color:red}</style><p>We can&#39;t export&nbsp;payroll &amp; <b>all</b>\nhours.</p><p>Second<br>point.</p>\n")
        self.assertEqual([" ".join(x.split()) for x in got], ["We can't export payroll & all hours.", "Second point."])
        self.read("m.eml", {"type": "pain", "theme": "X", "quote": "We can't export payroll & all hours"})
        self.assertEqual(self.verify()[1], [])

    def test_answers_below_and_between_quoted_lines_are_kept(self):
        self.assertEqual(self.said(HEAD + "\nOn Mon, 30 Nov 2026 Dan wrote:\n> What blocks you?\n\nWe cannot go live without SSO.\n"),
                         ["We cannot go live without SSO."])
        self.assertEqual(self.said(HEAD + "\nAnswers inline.\n\n> Do you need SSO?\nYes, it blocks go-live.\n> And hours?\nNo.\n"),
                         ["Answers inline.", "Yes, it blocks go-live. No."])
        self.assertEqual(self.said(HEAD + "\nFine.\n\nOn Mon, 30 Nov 2026 at 10:00, Dan Levi the Second\n<dan@v.example> wrote:\n> old\n"), ["Fine."])

    def test_history_without_marks_is_still_cut_to_the_end(self):  # control
        self.assertEqual(self.said(HEAD + "\nWe need it.\n\nOn Mon, 30 Nov 2026 Dan wrote:\n\nWe will ship SSO.\n"), ["We need it."])
        self.assertEqual(self.said(HEAD + "\nWe need it.\n\n-----Original Message-----\nWe will ship SSO.\n"), ["We need it."])

    def test_the_wrapped_end_of_a_quoted_line_is_not_the_senders(self):  # control
        self.source("m.eml", HEAD + "\nOk.\n\n> We are going to ship the single sign-on work for all of your sites in the\nmarch release\n\nThanks.\n")
        self.assertIn('check: sources/m.eml: took "march release"', self.ingest())
        self.assertEqual([x.split(": ", 1)[1] for x in self.lines()], ["Ok.", "Thanks."])

    def test_an_email_with_no_own_text_is_named(self):
        self.source("m.eml", HEAD + "\n> only the old text\n")
        said = self.ingest()
        self.assertIn("Read 0 documents", said)
        self.assertIn("skipped: sources/m.eml: nothing the sender wrote", said)

    def test_outlook_block_without_an_address_is_cut(self):
        self.assertEqual(self.said(HEAD + "\nWe need SSO.\n\nFrom: Dan Levi\nSent: Monday\nTo: Ana\nSubject: hi\n\nYou should buy the bigger plan.\n"), ["We need SSO."])
        self.assertEqual(self.said(HEAD + "\nWe need SSO.\n\nFrom: now on we pay monthly.\n\nThanks.\n"),
                         ["We need SSO.", "From: now on we pay monthly.", "Thanks."])

    def test_one_unreadable_message_does_not_drop_the_mbox(self):
        one = "From a@x Tue Dec  1 10:00:00 2026\n" + HEAD
        self.source("m.mbox", "".join(f"{one}\nMessage number {i} is fine.\n\n" for i in range(5)) +
                    one + "Content-Type: text/plain; charset=no-such-charset\n\nHi there\n\n")
        said = self.ingest()
        self.assertIn("Read 5 documents", said)
        self.assertIn("skipped: sources/m.mbox#6: LookupError", said)


class TestTranscripts(SmallWorkspace):
    def test_every_call_of_a_gong_export_is_read(self):
        call = lambda n, **more: {"callId": str(n), "transcript": [{"speakerId": "1", "sentences": [{"text": f"text of call {n}"}]}], **more}
        self.source("g.json", {"parties": [{"speakerId": "1", "name": "Ana"}], "callTranscripts": [
            call(1), call(2, metaData={"title": "Second", "started": "2026-11-02T10:00:00Z"}), {"callId": "3", "transcript": []}]})
        said = self.ingest()
        self.assertIn("Read 2 documents", said)
        self.assertIn("skipped: sources/g.json#3: no readable text", said)
        self.assertEqual({(d.path, d.date, d.turns[0].text) for d in self.docs()},
                         {("sources/g.json#1", "", "text of call 1"), ("sources/g.json#2", "2026-11-02", "text of call 2")})

    def test_attendee_addresses_match_the_account(self):
        self.accounts("Acme,customer,1,100,,,acme.example,,,,")
        self.source("k.json", {"title": "weekly", "date": "2026-12-02", "attendees": [{"name": "Ana Ruiz", "email": "ana@acme.example"}],
                               "transcript": [{"speaker": "Ana Ruiz", "text": "We need payroll export"}]})
        self.source("g.json", {"title": "g", "date": "2026-12-02", "parties": [{"speakerId": "1", "name": "Ana Ruiz", "emailAddress": "ana@acme.example"}],
                               "callTranscripts": [{"transcript": [{"speakerId": "1", "sentences": [{"text": "We need an API"}]}]}]})
        self.assertIn("By account: Acme 2", self.ingest())
        self.assertTrue(all(x.startswith("[0] Ana Ruiz (customer)") for x in self.lines()))

    def test_line_separators_inside_a_text_do_not_break_the_workspace(self):
        self.source("a.json", {"date": "2026-12-02", "transcript": [{"speaker": "Ana", "text": "We need\u2028payroll\u2029export\u0085now"}]})
        self.ingest()
        self.read("a.json", {"type": "request", "theme": "X", "quote": "We need payroll export now"})
        self.assertEqual([len(x) for x in self.verify()], [1, 0])

    def test_an_opening_customer_line_is_kept(self):
        self.accounts("Acme,customer,1,100,,,,,,,")
        for n, head in enumerate(("", "Title: Call\nDate: 2026-11-01\n\n", "Title: Call\n")):
            self.source(f"c{n}.txt", head + f"Customer: We cannot close payroll {n}.\nRep: Noted.\n")
            self.assertEqual(self.lines(f"c{n}.txt"), [f"[0] Customer (customer): We cannot close payroll {n}.", "[1] Rep (customer): Noted."])
        self.source("h.txt", "Customer: Acme\nDate: 2026-11-01\n\nAna: Hello there.\n")
        self.ingest()
        d = next(d for d in self.docs() if "h.txt" in d.path)
        self.assertEqual((d.account, d.date), ("Acme", "2026-11-01"))

    def test_names_outside_a_to_z_are_speakers(self):
        self.source("c.txt", "Dana: Any issues?\n\u00c9lodie Martin: We need a payroll export.\n\u05d3\u05e0\u05d4: \u05db\u05df.\nDana: Two things\nwe have one ask: hours.\n")
        self.assertEqual([t.speaker for d in (self.ingest(), self.docs())[1] for t in d.turns], ["Dana", "\u00c9lodie Martin", "\u05d3\u05e0\u05d4", "Dana"])

    def test_srt_cue_over_two_lines_is_one_turn(self):
        self.source("c.srt", "1\n00:00:01,000 --> 00:00:03,000\nDana: We will ship the payroll\nexport by the end of March\n\n"
                             "2\n00:00:04,000 --> 00:00:05,000\nAna: Our sites are\n50\n\n3\n00:00:06,000 --> 00:00:07,000\nDana: Hi\nAna: Hello\n")
        self.ingest()
        self.assertEqual([(t.speaker, t.text) for t in self.docs()[0].turns],
                         [("Dana", "We will ship the payroll export by the end of March"), ("Ana", "Our sites are 50"), ("Dana", "Hi"), ("Ana", "Hello")])

    def test_vtt_names_without_tags(self):
        self.source("z.vtt", "WEBVTT\n\n1\n00:00:01.000 --> 00:00:03.000\nDana Levi: We will ship the export in March\n\n"
                             "2\n00:00:04.000 --> 00:00:05.000\nAna: Good\nto hear\n")
        self.source("plain.vtt", "WEBVTT\nKind: captions\nLanguage: en\n\n00:00:01.000 --> 00:00:03.000\nThe problem is: we cannot export\n")
        self.source("tag.vtt", "WEBVTT\n\n00:00:01.000 --> 00:00:03.000\n<v Ana>Two asks</v>\nHours: weekly\n")
        self.ingest()
        got = {d.path: [(t.speaker, t.text) for t in d.turns] for d in self.docs()}
        self.assertEqual(got["sources/z.vtt"], [("Dana Levi", "We will ship the export in March"), ("Ana", "Good to hear")])
        self.assertEqual(got["sources/plain.vtt"], [("", "The problem is: we cannot export")])
        self.assertEqual(got["sources/tag.vtt"], [("Ana", "Two asks Hours: weekly")])

    def test_vtt_cue_ids_are_not_speech(self):
        self.source("t.vtt", "WEBVTT\n\nNOTE Attendees: Ana, Dana\n\n0a1b-1/12-0\n00:00:01.000 --> 00:00:04.000\n<v Ana>We need exports</v>\n\n"
                             "0a1b-1/13-0\n00:00:05.000 --> 00:00:07.000\n<v Dana>Got it</v>\n")
        self.ingest()
        d = self.docs()[0]
        self.assertEqual([(t.speaker, t.text) for t in d.turns], [("Ana", "We need exports"), ("Dana", "Got it")])
        self.assertEqual(d.participants, ["Ana", "Dana"])


class TestFilesAndFolders(SmallWorkspace):
    def test_the_same_ticket_from_two_accounts_counts_for_both(self):
        self.accounts("Acme,customer,1,100,,,acme.example,,,,", "Globex,customer,1,100,,,globex.example,,,,")
        self.source("t.csv", "id,date,account,subject,body\nT-1,2026-12-01,Acme,Import failed,The import failed\n"
                             "T-2,2026-12-01,Globex,Import failed,The import failed\nT-3,2026-12-01,Acme,Import failed,The import failed\n")
        for a in ("acme", "globex"):
            self.source(f"{a}/note.eml", HEAD.replace("Ana <ana@acme.example>", "Dan <dan@v.example>").replace("dan@v.example\nS", f"x@{a}.example\nS") + "\nSame news.\n")
        said = self.ingest()
        self.assertIn("By account: Acme 2, Globex 2", said)
        self.assertIn("skipped: sources/t.csv#T-3: same text as sources/t.csv#T-1, counted once", said)
        self.assertEqual(len({d.id for d in self.docs()}), 4)

    def test_connector_records_keep_their_kind(self):
        self.accounts("Globex,customer,1,100,,,,ext-gx,,,")
        self.config(sources=[{"path": "sources/sl", "connector": "slack"}, {"path": "sources/zd", "connector": "zendesk"},
                             {"path": "sources/hs", "connector": "hubspot", "kind": "note"}, {"path": "sources/gong", "connector": "gong"}])
        for folder, title in (("sl", "#ext-gx"), ("zd", "Ticket 4"), ("hs", "Note"), ("gong", "Call")):
            self.source(f"{folder}/2026-12-01-x.json", {"title": title, "date": "2026-12-01", "transcript": [{"speaker": "Ana", "text": f"From {folder} now"}]})
        said = self.ingest()
        self.assertIn("Read 4 documents: 1 call, 1 note, 1 slack, 1 ticket", said)
        self.assertIn("Globex 1", said)

    def test_a_shifted_row_or_message_keeps_its_reading(self):
        rows = ["2026-12-01,Acme,We need the payroll export", "2026-12-02,Acme,We need the bulk edit"]
        mail = lambda n: "From a@x Tue Dec  1 10:00:00 2026\n" + HEAD + f"\nBody {n} is here.\n\n"
        self.source("t.csv", "date,account,body\n" + "\n".join(rows) + "\n")
        self.source("m.mbox", mail(1) + mail(2))
        self.ingest()
        for d in self.docs():
            self.read(d.path, {"type": "pain", "theme": "X", "quote": d.turns[-1].text})
        before = {d.turns[-1].text: d.id for d in self.docs()}
        self.source("t.csv", "date,account,body\n2026-12-03,Acme,A brand new ticket here\n" + "\n".join(rows) + "\n")
        self.source("m.mbox", mail(3) + mail(1) + mail(2))
        self.assertIn("Left for Claude to read: 2 of 6", self.ingest())
        after = {d.turns[-1].text: d.id for d in self.docs()}
        self.assertEqual({k: after[k] for k in before}, before)
        self.assertEqual([len(x) for x in self.verify()], [4, 0])

    def test_one_bad_slack_file_is_named_and_the_rest_is_read(self):
        self.source("a.txt", "Ana: We need payroll export\n")
        self.source("slack/channels.json", [])
        self.source("slack/ext/2026-12-01.json", "[{bad")
        self.source("slack/ext/2026-12-02.json", [{"user": "U1", "ts": "1", "text": "Fine here."}])
        said = self.ingest()
        self.assertIn("Read 2 documents: 1 call, 1 slack", said)
        self.assertIn("skipped: sources/slack/ext/2026-12-01.json: JSONDecodeError", said)
        self.source("slack/users.json", "[{bad")
        said = self.ingest()
        self.assertIn("Read 1 documents: 1 call", said)
        self.assertIn("skipped: sources/slack: whole Slack export, users.json cannot be read", said)

    def test_a_source_folder_outside_the_workspace(self):
        (self.tmp / "exports").mkdir()
        (self.tmp / "exports" / "a.txt").write_text("Ana: We need payroll export\n", encoding="utf-8")
        (self.tmp / "exports" / "b.json").write_text("{bad", encoding="utf-8")
        self.config(sources=[{"path": "../exports"}])
        said = self.ingest()
        self.assertIn("Read 1 documents", said)
        self.assertIn("skipped: ../exports/b.json", said)
        self.assertEqual(self.docs()[0].path, "../exports/a.txt")

    def test_a_folder_with_its_own_entry_takes_its_kind(self):
        self.config(sources=[{"path": "sources"}, {"path": "sources/notes", "kind": "note"}])
        self.source("notes/n.csv", "id,date,account,body\n1,2026-12-01,Acme,Needs payroll export\n")
        self.source("t.csv", "id,date,account,body\n1,2026-12-01,Acme,Needs bulk edit\n")
        said = self.ingest()
        self.assertIn("Read 2 documents: 1 note, 1 ticket", said)
        self.assertNotIn("counted once", said)

    def test_account_names_joined_in_file_names(self):
        self.accounts("Acme Foods,customer,1,100,,,,,,,", "Globex,customer,1,100,,,,,,,")
        self.source("2026-11-03-acme-foods-qbr.txt", "Bob: hello there friend\n")
        self.source("globex_qbr_2026-11-02.txt", "Bob: hello there again\n")
        self.source("globexia_2026-11-04.txt", "Bob: hello from elsewhere\n")
        said = self.ingest()
        self.assertIn("Acme Foods 1", said)
        self.assertIn("Globex 1", said)
        self.assertEqual(said.count("unassigned: "), 1)

    def test_dates_in_another_form_are_named(self):
        self.source("t.csv", "id,created,body\n1,12/03/2023,We need the payroll export\n2,2026-06-01,We need the bulk edit\n")
        self.source("c.txt", "Date: Nov 18, 2024\n\nAna: Hello there.\n")
        self.source("2026-11-05-d.txt", "Ana: Dated by its file name.\n")
        said = self.ingest()
        self.assertIn("date not read: sources/t.csv: the date '12/03/2023' is not YYYY-MM-DD", said)
        self.assertIn("date not read: sources/c.txt: the date 'Nov 18, 2024' is not YYYY-MM-DD", said)
        self.assertEqual(said.count("date not read"), 2)
        self.assertEqual(len(self.build()["coverage"]["undated"]), 2)
        self.assertIn("No date read, so never faded with age: 2 documents", self.summary)


class TestAccountsFile(SmallWorkspace):
    def test_values_that_cannot_be_read_are_named(self):
        self.accounts("Acme,closed won,Tier 1,\u20ac420000,,12/31/2026,,,,,", "Globex,customer,1,420K,-,2026-12-31,,,,,")
        self.source("a.txt", "Account: Acme\nDate: 2026-12-01\n\nAna: We may leave.\n")
        said = self.ingest()
        for bad in ("Acme: stage 'closed won'", "Acme: tier 'Tier 1'", "Acme: arr '\u20ac420000'", "Acme: renewal '12/31/2026'"):
            self.assertIn(f"accounts file: {bad}", said)
        self.assertNotIn("accounts file: Globex", said)
        data = self.build()
        self.assertIn("accounts file: Acme: renewal", self.said)
        self.assertEqual(len(data["coverage"]["account_problems"]), 4)
        self.assertEqual((data["accounts"]["Globex"]["arr"], data["accounts"]["Globex"]["renewal"]), (420000, "2026-12-31"))

    def test_an_accounts_file_in_a_windows_code_page_says_so(self):
        import contextlib
        import io
        p = self.ws / "accounts.csv"
        p.write_bytes(p.read_bytes() + "Caf\u00e9 Noir,customer,1,100,,,,,,,\n".encode("cp1252"))
        err = io.StringIO()
        with self.assertRaises(SystemExit), contextlib.redirect_stderr(err):
            self.ingest()
        self.assertIn("accounts.csv is not saved as UTF-8", err.getvalue())
        p.write_bytes(p.read_bytes().decode("cp1252").encode("utf-8-sig"))
        self.assertIn("Accounts with no documents: Caf\u00e9 Noir", self.ingest())

    def test_an_accounts_fix_after_ingest_asks_for_another_ingest(self):
        import os
        self.source("a.txt", "Date: 2026-12-01\n\nAna: Hello there.\n")
        self.ingest()
        self.build()
        self.assertNotIn("changed after the last ingest", self.said)
        self.accounts("Acme,customer,1,100,,,,,,,")
        t = (self.ws / ".voice" / "docs.jsonl").stat().st_mtime
        os.utime(self.ws / "accounts.csv", (t + 5, t + 5))
        self.build()
        self.assertIn("accounts.csv changed after the last ingest", self.said)


if __name__ == "__main__":
    import unittest
    unittest.main()
