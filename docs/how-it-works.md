# How it works

Claude reads; a script does everything that has to be exact.

| Step | Who | What happens |
| --- | --- | --- |
| Setup | Claude asks, you answer | Your team's names and domain, the sources, the account list, the weights. Written to `voice.config.json` and `accounts.csv` |
| Collect | Claude, read-only | Pulls new calls, emails and threads from the connectors you picked and saves each as a file. Files you export go straight into `sources/` |
| Ingest | `voice.py ingest` | Reads every file into one list of documents, numbers each speaker turn, marks each speaker as customer or your team, and matches each document to an account by Slack channel, email domain, account name or a column |
| Read | Claude, one agent per batch | Writes the items in each document: type, theme, summary, quote, speaker, severity. Only new or changed documents are read again |
| Verify | `voice.py verify` | Refuses an item whose quote is not word for word inside one speaker turn, joins two places with `...`, cuts a word in half, names the wrong speaker, or is a promise a customer made |
| Themes | Claude, then you | New theme names are merged into a stable list, so a need keeps one name across runs |
| Build | `voice.py build` | Scores the themes and writes `report.html` and `summary.md` |
| Review | You | Reject an item, move it, merge or rename themes. Kept in `.voice/review.json` across rebuilds, each with the item's type and quote, so it stays with that item when the list around it changes. When the document itself is edited, the decision follows to the new reading if exactly one item there has the same type and quote; otherwise `verify` and `build` name the decision and do not apply it |

## What it does

- **Ranks needs by accounts, not noise.** Each account counts once per theme, however many calls, emails and threads repeat it. A theme that rests mostly on one account says so
- **Weighs only what you choose.** Setup explains what it needs, asks what to weigh on (revenue, tier, stage, recency, severity, channel, or none of them) and where that data lives: your CRM, a spreadsheet, typed in, or read from the conversations. Sliders in the report move what is on, except channel, which changes only in the config
- **Tracks promises.** What your team committed to, to whom and by when, and which promises slipped or fall after the renewal date
- **Follows POCs.** Each POC's success criteria and their latest status, its blockers and the competitors in play
- **Explains lost deals.** Gaps raised by lost and churned accounts, next to the customers who raise the same gap and stayed
- **Finds revenue at risk.** Customers renewing soon who show churn signals or below-zero sentiment, with the themes driving it
- **Keeps the customer's words.** A rep repeating a customer point counts as relayed and weighs less; your team's pitch is not customer voice

## Item types

Pain point, feature request, bug, workaround, question, objection, deal blocker, churn risk, competitor mention, praise, promise made, POC success criterion. The full reading rules are in [`extraction.md`](../plugins/pm-voice/skills/voice/extraction.md).

## The score

For each theme, every account that raised it adds:

```text
account value x its strongest mention x (1 + repeats weight x log2(its mentions))

account value     = stage weight x (1 + revenue weight x ARR share + tier weight x tier share)
strongest mention = type weight x severity factor x channel weight x relayed factor x 0.5^(age / half-life)
```

Age runs from the day the line was said when the source dates each message, as a pulled ticket or email thread does. Otherwise it runs from the document's date.

ARR share is the account's ARR, or potential ARR for POCs and prospects, over the largest account's. Praise, promises, competitor mentions and POC criteria have their own views and do not rank themes. The report's sliders run the same math in the browser; a test checks both give the same ranking.

## Views

- Themes: ranked, with every quote behind each one and a button that copies the evidence as Markdown for a PRD
- Accounts: stage, money, renewal, sentiment trend, top themes
- Promises: one row per account and theme; slipped dates, overdue, due after renewal. The latest dated statement decides whether it is kept. A promise with no date, or made the same day as the kept one, stays open
- POCs: success criteria with the latest status, blockers, competitors in play
- Competitors: accounts, customer ARR and pipeline where each is named, and the lost and churned accounts that named it, which does not prove it won them
- Lost deals: gaps raised by lost and churned accounts, next to the customers who raise the same gap and stayed
- Risk: customers renewing within the risk window with churn signals or below-zero sentiment
- Coverage: documents read, quotes refused and why, documents with no account or no date, accounts file values that could not be read, files ingest left out (a type it does not read, a file inside a Slack export, a Slack day with no message from a person), and old readings whose document changed or left the sources

The filter bar works on every tab but Coverage. On Risk, a date or a search keeps the accounts with a matching item.
