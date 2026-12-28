---
name: voice
description: Aggregate what customers and POCs say across calls, emails, Slack and tickets into ranked pain points, requests, blockers, promises, competitor mentions and revenue at risk, weighted by how much each account matters and how recent it is. Every point carries a checked word-for-word quote. Use for /pm-voice:voice, "set up customer voice", "what are customers asking for", "top pain points", "voice of customer", "aggregate customer feedback", "what did POCs say", "what did we promise customers", "what is blocking deals", "who is at risk", "add these calls", "rebuild the voice report".
---

# voice

The tool is `${CLAUDE_PLUGIN_ROOT}/scripts/voice.py` (Python 3.10+, standard library only). If that variable is empty, the script sits two folders up from this file, in `scripts/`. Run it with the first that works: `py -3`, `python` on Windows; `python3`, `python` on Mac and Linux. Below, `voice.py` means that command with `--ws <workspace>`.

**No Python 3.10 or later?** Check before anything else. Ask the user with AskUserQuestion: "pm-voice needs Python, which is not on this computer. Install it now?" On a yes, install it: Windows `winget install -e --id Python.Python.3.13 --accept-package-agreements --accept-source-agreements`; Mac `brew install python`, or the installer from python.org when there is no brew; Linux the system's package manager. Then go on with what they asked. A new install is often not on this session's PATH: run it by its full path. On a no, stop and say what cannot run. On Windows, a `python` that prints "Python was not found" is a store stub, not Python.

You do the reading; the script does what must be exact: reading files, matching accounts, checking every quote, scoring and the report. Never write the report or the scores yourself, and never show the user a quote the script refused.

Pick the section from the ask:

| Ask | Section |
| --- | --- |
| No workspace yet, "set up", "add a source" | A. Setup |
| "Change my weights", "stop weighing by revenue" | A, steps 5 to 8 |
| "Update", "pull new calls", "I added files", first run after setup | B. Collect, C. Read, D. Themes, E. Build |
| "What are the top pains", "what did Northgate say", "what did we promise" | F. Answer from the data |
| "That item is wrong", "merge these themes" | G. Review |
| "example", "try it", "demo" | The example, below |

The example is a made-up company that ships already read, so skip B to E: with `<folder>` set to `pm-voice-example` in the current folder, or the next free name, run `voice.py init <folder> --example`, then `voice.py --ws <folder> ingest` and `voice.py --ws <folder> build`. Show the top 5 themes from its `summary.md` and the path of `report.html`, then offer to set up their own customers (A).

## A. Setup

Ask with AskUserQuestion, at most 4 questions per call. Each question names what it is about and puts the recommended option first. Then write `voice.config.json` and `accounts.csv` (start from `voice.py init <folder>`).

1. **Workspace, with what it needs.** The first question asks for the folder, in an AskUserQuestion call of its own, and its `question` text is this, word for word. It is the only place the user learns what setup will ask for:

   ```text
   pm-voice needs four things. Only the first three are required.
   1. Conversations: calls, emails, Slack threads, tickets or CRM notes, from tools connected here or files you export.
   2. Your team: names and email domain, so your reps' words are never counted as customer voice.
   3. Your accounts: the companies you talk to, with their email domains or Slack channels.
   4. Weighing data, if you want it: revenue, tier, deal stage, renewal dates. Skip it and every account counts the same.

   First, which folder should hold the workspace? It will keep copies of customer conversations, so not a shared or pushed repo.
   ```

2. **Make the folder.** Default: `./customer-voice`. Add it to `.gitignore` if it sits inside a repo.
3. **Your team.** Product name, your company's email domains, and the first names of the people who talk to customers (sales, success, solutions, product). Ask in free text. Never suggest a product, company or domain taken from the account this session is signed in with.
4. **Conversations.** One multi-select question. Offer each connector this session actually has (look at your tools: call recorders such as Gong, Granola, Zoom, Fathom; Slack; Gmail or Outlook; support or CRM tools such as Zendesk, Intercom, HubSpot, Salesforce), plus "Files I export into a folder". Name only connectors you can see. For each pick, ask how far back to pull (30, 90 or 180 days, 90 recommended).
   - Files: one folder per kind under `sources/` (calls, email, slack, tickets). The script reads `.vtt`, `.srt`, `.txt`, `.md`, transcript `.json` (Granola, Gong, generic), `.eml`, `.mbox`, a Slack export folder (`channels.json` plus a folder per channel) and `.csv` (tickets or CRM notes: it finds the date, account, subject and body columns). It does not read PDFs, Word files or images: ask for their text as `.txt` or `.md` instead
   - Connectors: write each as `{"path": "sources/<name>", "connector": "<name>", "kind": "<kind>", "since": "YYYY-MM-DD"}` in `sources`. `kind` is `call`, `email`, `slack`, `ticket` or `note` (CRM notes); it sets the channel weight. Leave it out for a connector that returns several kinds and put it in each file instead
5. **What to weigh on.** One AskUserQuestion call with two multi-select questions. Say that a need always ranks by how many accounts raise it, and these only decide which accounts and mentions count more:
   - "Which facts about an account should make its needs rank higher?" Options: Revenue (ARR for customers, deal size for POCs and prospects); Tier (your own account tiers); Deal stage (customer, POC, prospect, churned, lost); None, every account counts the same
   - "Which facts about a mention should make it count more?" Options: Recency (newer counts more); Severity (a deal blocker or urgent ask counts more than a nice-to-have); Channel (calls and emails count more than Slack and tickets); None, every mention counts the same
   - "None" with another option picked: ask which they meant. Recency, severity and channel come from the conversations, so they need no data
6. **Where the data comes from.** Ask only about what step 5 picked, one question per item, all in one call:
   - Accounts list with domains or Slack channels (always asked): your CRM (name each CRM connector you can see), a CSV or spreadsheet export, type them in chat, or build it from the conversations (you list the companies you find by email domain and Slack channel, and the user confirms each one)
   - Revenue: your CRM, a billing tool you can see, a CSV or spreadsheet, type it in chat, or "Don't weigh on revenue after all". Ask in the same question for renewal dates from the same place, and say that without renewal dates the Risk tab stays empty
   - Tier: a CRM field, a CSV or spreadsheet, type it in chat, set from revenue bands (top third by ARR is tier 1, then 2, then 3), or "Don't weigh on tier after all"
   - Deal stage: your CRM, a CSV or spreadsheet, type it in chat, read it from the conversations (you propose a stage per account with the quote that shows it, and the user confirms), or "Don't weigh on stage after all"
   - Deal stage not picked: say that stage also fills the POCs, Lost deals and Risk tabs, and ask whether to collect it for those tabs only. Collected that way, it gives every stage the weight 1.0
   - Read connectors with their read tools only. Write what you get to `accounts.csv`: `account, stage, tier, arr, potential_arr, renewal, domains, slack_channels, aliases, owner, segment`. Stage is `customer`, `poc`, `prospect`, `churned` or `lost`; ARR for customers and churned, potential_arr for POCs and prospects. `renewal` is `YYYY-MM-DD`, tier a number, money a plain number such as 420000 or 420K. Leave a column blank when it was not picked or not found, and list the accounts missing a value the user picked
7. **How much.** One question per factor still picked, in one or two calls. Map each answer to the config value in brackets:
   - Revenue: Some (2), A lot (3, recommended), Most of all (5) → `weights.revenue`
   - Tier: Some (2, recommended), A lot (4) → `weights.tier`
   - Deal stage: Customers first (customer 1.0, poc 0.9, prospect 0.6, churned 0.4, lost 0.5; recommended), Pipeline first (poc 1.2, prospect 1.0, customer 0.9, churned 0.3, lost 0.6), Retention first (customer 1.2, churned 0.8, poc 0.7, prospect 0.4, lost 0.3) → `weights.stage`
   - Recency: a mention loses half its weight after 30 days, 90 days (recommended) or 180 days → `weights.half_life_days`
   - Severity: Little (1), Some (3, recommended), A lot (5) → `weights.severity`
   - Channel: Calls and emails count most (call 1.0, email 1.0, slack 0.8, ticket 0.7, note 0.6; recommended), or set each yourself → `weights.source`
8. **Write the config.** Put what was picked in `weigh_on` (any of `revenue`, `tier`, `stage`, `recency`, `severity`, `channel`; `[]` for none). Everything not picked is off: revenue 0, tier 0, every stage 1.0, half_life_days 0, severity 0, every channel 1.0. With `[]` every item type is 1.0 too, so a blocker counts like a question; with anything picked, the `type` weights stay on. Two settings keep their defaults whatever was picked, because they guard against noise rather than weigh accounts: repeats from one account (`depth` 0.3) and points a rep relayed (`relayed` 0.5). Tell the user both in one line each.
   Then show what is on and off in a short table, with what each off item means (for example "Tier: off, all tiers count the same"), and say that `/pm-voice:voice` "change my weights" reruns steps 5 to 8, and that the report's sliders move only what is on, except the channel and item type weights, which change only in the config.
9. Go to B, then C, D and E. With files only, start at B step 3.

## B. Collect

1. For each connector source in the config, pull what is new since its `since` date with that connector's read tools only. Never write, send, post or change anything in a connector.
2. Save each call, email thread, Slack channel-day or ticket as one JSON file in the source's folder, named after the tool's own id for it: `<kind>-<id>.json`, and `<channel>-YYYY-MM-DD.json` for a Slack channel-day. A record that was pulled before keeps its file: write it again in full over the old one. A second file for the same ticket or thread would count it twice.

   ```json
   {"title": "...", "date": "<day of the last message, YYYY-MM-DD>", "account": "<if the tool names it>", "connector": "gong", "kind": "call",
    "attendees": ["Name <address if the tool gives it> (Company, role)"],
    "transcript": [{"speaker": "Name", "start": "00:01:05", "text": "..."}]}
   ```

   `kind` is `call`, `email`, `slack`, `ticket` or `note`. For Slack the title is the channel alone, `#channel-name`: it matches the document to its account. The addresses tell your team from the customer. For emails and tickets one entry per message or comment, with the sender as speaker and its full date and time in `start` (`2026-10-22T10:33:26Z`): each point is then dated by the day it was said, not by the ticket's last reply. Copy text exactly as the tool returns it: the quote check compares against these files.
3. Set each connector's `since` to today. Run `voice.py ingest` and show its output, with every `skipped`, `check`, `date not read` and `accounts file` line. Files of a type it does not read are not counted: tell the user which, and ask for their text as `.txt` or `.md` in place of the originals. Files inside a Slack export are not counted either: offer to move them to another folder under `sources/`.
4. Fix every unassigned document by adding a domain, alias or Slack channel to `accounts.csv`, or ask the user which account it is. Then run `voice.py ingest` again: accounts are matched only there.

## C. Read

1. Run `voice.py todo`. It returns batches of documents not yet read (new or changed).
2. Start one `voice-reader` agent per batch, all in one message, at most 8 at a time, in the background. Brief each with: the batch JSON, and the path of `extraction.md` in this skill's folder. With no `voice-reader` agent available, read the batches yourself following `extraction.md`.
3. When they finish, run `voice.py verify`. For each refused item: open the document's file in `.voice/docs/`, and either fix the item's quote to the exact words of one line, or delete the item. Never loosen a quote to make it pass. Run verify again until nothing you can fix is left.

## D. Themes

The theme list keeps names stable between runs, so the same need is counted as one theme every time.

1. Run `voice.py themes`. It shows the themes on the list and the new names readers proposed.
2. Place every new name: `voice.py review merge "<new>" "<theme on the list>"` when it is the same need, or `voice.py review add "<new>" "<one-line description>"` when it is a new need. Merge only names for the same underlying need; two needs that share a word stay apart ("Bulk edit shifts" and "Bulk reassign shifts" are one theme, "Bulk edit shifts" and "Too many swap requests" are not). A theme can sit apart from all others; a weak match is worse than a small theme.
3. Run `voice.py themes` again until it shows no new names.

## E. Build

1. Run `voice.py build`. It writes `report.html` and `summary.md` in the workspace.
2. Reply with the top 5 themes from `summary.md` (theme, accounts, ARR, pipeline), then the open promises, revenue at risk and lost-deal gaps, each one line, then the report path. Say how many items the quote check refused and how many documents are unread or unassigned, and how many files ingest left out and why.
3. Point out a theme marked "N% from <account>" (one account gives most of its score) or "only <account>" (no other account raised it) before the user acts on it.

## F. Answer from the data

Answer questions from `.voice/data.json` (items, ranked themes, views) and `.voice/docs/`. Every claim names the account and date, and quotes come only from `data.json` items, which passed the check. A question the data does not answer: say so, and say which source or account would answer it. Rank with the scores the script computed; when the user wants a different weighting, change the config and rebuild rather than re-ranking by hand.

## G. Review

- Wrong item: `voice.py review reject <item id> "<why>"` (ids are in the report, `doc:n`)
- Item in the wrong theme: `voice.py review move <item id> "<theme>"`
- Two themes are one: `voice.py review merge "<from>" "<to>"`; rename with `review rename`
- Then `voice.py build`. Reviews are kept in `.voice/review.json` and survive every rebuild. After an edit to the source, a decision carries over when exactly one item in the new reading has the same type and quote. Show the user every `review decision on ...` line: that decision is not applied, so ask whether to make it again on the new item
