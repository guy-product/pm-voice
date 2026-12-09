---
name: voice
description: Aggregate what customers and POCs say across calls, emails, Slack and tickets into ranked pain points, requests, blockers, promises, competitor mentions and revenue at risk, weighted by how much each account matters and how recent it is. Every point carries a checked word-for-word quote. Use for /pm-voice:voice, "set up customer voice", "what are customers asking for", "top pain points", "voice of customer", "aggregate customer feedback", "what did POCs say", "what did we promise customers", "what is blocking deals", "who is at risk", "add these calls", "rebuild the voice report".
---

# voice

The tool is `${CLAUDE_PLUGIN_ROOT}/scripts/voice.py` (Python 3.10+, standard library only). If that variable is empty, the script sits two folders up from this file, in `scripts/`. Run it with the first of `python3`, `python` or `py -3` that works. Below, `voice.py` means that command with `--ws <workspace>`.

You do the reading; the script does what must be exact: reading files, matching accounts, checking every quote, scoring and the report. Never write the report or the scores yourself, and never show the user a quote the script refused.

Pick the section from the ask:

| Ask | Section |
| --- | --- |
| No workspace yet, "set up", "change my weights", "add a source" | A. Setup |
| "Update", "pull new calls", "I added files", first run after setup | B. Collect, C. Read, D. Themes, E. Build |
| "What are the top pains", "what did Orvana say", "what did we promise" | F. Answer from the data |
| "That item is wrong", "merge these themes" | G. Review |

Try it on the example: `voice.py init <folder> --example`, then run B to E on that folder.

## A. Setup

Ask with AskUserQuestion, at most 4 questions per call. Each question names what it is about and puts the recommended option first. Then write `voice.config.json` and `accounts.csv` (start from `voice.py init <folder>`).

1. **Workspace.** A folder for this product's voice data. Default: `./customer-voice`. It will hold copies of calls and emails, so keep it out of any shared or pushed repo; add it to `.gitignore` if it sits inside one.
2. **Your team.** Product name, your company's email domains, and the first names of the people who talk to customers (sales, success, solutions, product). The script uses these to tell your team's words from the customer's. Ask for the list in free text.
3. **Sources.** One multi-select question. Offer each connector this session actually has (look at your tools: call recorders such as Gong, Granola, Zoom, Fathom; Slack; Gmail or Outlook; CRM or support tools such as HubSpot, Salesforce, Zendesk, Intercom), plus "Files I export into a folder". Mention only connectors you can see. For each pick, ask how far back to pull (30, 90 or 180 days, 90 recommended).
   - Files: one folder per kind under `sources/` (calls, email, slack, tickets). The script reads `.vtt`, `.srt`, `.txt`, `.md`, transcript `.json` (Granola, Gong, generic), `.eml`, `.mbox`, a Slack export folder (`channels.json` plus a folder per channel) and `.csv` (tickets or CRM notes: it finds the date, account, subject and body columns)
   - Connectors: write each as `{"path": "sources/<name>", "connector": "<name>", "since": "YYYY-MM-DD"}` in `sources`
4. **Accounts.** Ask where the account list lives: a CRM connector, a CSV they have, or typed in chat. Columns: `account, stage, tier, arr, potential_arr, renewal, domains, slack_channels, aliases, owner, segment`. Stage is `customer`, `poc`, `prospect`, `churned` or `lost`. ARR for customers and churned; potential_arr for POCs and prospects. Domains and Slack channels are how documents find their account, so ask for them. Any column can be blank.
5. **Weights.** Two AskUserQuestion calls. Map each answer to the config value in brackets:
   - Revenue: how much a bigger account should count. None (0), Some (2), A lot (3, recommended), Most of all (5) → `weights.revenue`
   - Tier: None (0), Some (2, recommended), A lot (4) → `weights.tier`
   - Recency: a mention loses half its weight after 30 days, 90 days (recommended), 180 days, or never (0) → `weights.half_life_days`
   - Severity: how much a blocker or urgent ask outweighs a nice-to-have. Little (1), Some (3, recommended), A lot (5) → `weights.severity`
   - Who counts most: Customers first (customer 1.0, poc 0.9, prospect 0.6, churned 0.4, lost 0.5; recommended), Pipeline first (poc 1.2, prospect 1.0, customer 0.9, churned 0.3, lost 0.6), Retention first (customer 1.2, churned 0.8, poc 0.7, prospect 0.4, lost 0.3), Equal (all 1.0) → `weights.stage`
   - One account repeating itself: Count once (0), Some extra (0.3, recommended), A lot extra (0.7). Each account counts once per theme whatever the answer; this only sets how much its repeats add → `weights.depth`
   - Channels: Calls and emails count most (recommended: call 1.0, email 1.0, slack 0.8, ticket 0.7, note 0.6), All equal (all 1.0) → `weights.source`
   - A customer point a rep repeated (in a CRM note or loss review): half weight (0.5, recommended), full (1.0), ignore (0) → `weights.relayed`
   Tell the user every weight can be changed later, and that the report has sliders for revenue, tier, recency, severity and repeats.
6. Run `voice.py ingest` and show its output. Fix every unassigned document by adding a domain, alias or Slack channel to `accounts.csv`, or ask the user which account it is. Then go to C.

## B. Collect

1. For each connector source in the config, pull what is new since its `since` date with that connector's read tools only. Never write, send, post or change anything in a connector.
2. Save each call, email thread, Slack channel-day or ticket as one JSON file in the source's folder, named `YYYY-MM-DD-<short-title>.json`:

   ```json
   {"title": "...", "date": "YYYY-MM-DD", "account": "<if the tool names it>", "connector": "gong",
    "attendees": ["Name (Company, role)"],
    "transcript": [{"speaker": "Name", "start": "00:01:05", "text": "..."}]}
   ```

   For emails and tickets one entry per message or comment, with the sender as speaker. Copy text exactly as the tool returns it: the quote check compares against these files.
3. Set each connector's `since` to today. Run `voice.py ingest`.

## C. Read

1. Run `voice.py todo`. It returns batches of documents not yet read (new or changed).
2. Start one `voice-reader` agent per batch, all in one message, at most 8 at a time, in the background. Brief each with: the batch JSON, and the path of `extraction.md` in this skill's folder. With no `voice-reader` agent available, read the batches yourself following `extraction.md`.
3. When they finish, run `voice.py verify`. For each refused item: open the document's file in `.voice/docs/`, and either fix the item's quote to the exact words of one line, or delete the item. Never loosen a quote to make it pass. Run verify again until nothing you can fix is left.

## D. Themes

The theme list keeps names stable between runs, so the same need is counted as one theme every time.

1. Run `voice.py themes`. It shows the themes on the list and the new names readers proposed.
2. Place every new name: `voice.py review merge "<new>" "<theme on the list>"` when it is the same need, or `voice.py review add "<new>" "<one-line description>"` when it is a new need. Merge only names for the same underlying need; two needs that share a word stay apart ("Bulk close alerts" and "Bulk assign alerts" are one theme, "Bulk close alerts" and "Alert volume" are not). A theme can sit apart from all others; a weak match is worse than a small theme.
3. Run `voice.py themes` again until it shows no new names.

## E. Build

1. Run `voice.py build`. It writes `report.html` and `summary.md` in the workspace.
2. Reply with the top 5 themes from `summary.md` (theme, accounts, ARR, pipeline), then the open promises, revenue at risk and lost-deal gaps, each one line, then the report path. Say how many items the quote check refused and how many documents are unread or unassigned.
3. Point out a theme marked "one loud account" before the user acts on it.

## F. Answer from the data

Answer questions from `.voice/data.json` (items, ranked themes, views) and `.voice/docs/`. Every claim names the account and date, and quotes come only from `data.json` items, which passed the check. A question the data does not answer: say so, and say which source or account would answer it. Rank with the scores the script computed; when the user wants a different weighting, change the config and rebuild rather than re-ranking by hand.

## G. Review

- Wrong item: `voice.py review reject <item id> "<why>"` (ids are in the report, `doc:n`)
- Item in the wrong theme: `voice.py review move <item id> "<theme>"`
- Two themes are one: `voice.py review merge "<from>" "<to>"`; rename with `review rename`
- Then `voice.py build`. Reviews are kept in `.voice/review.json` and survive every rebuild
