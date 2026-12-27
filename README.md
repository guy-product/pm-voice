# pm-voice

[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)

pm-voice reads every customer call, email, Slack thread and ticket you give it and tells you what customers and POCs need, ranked by the accounts behind each need, weighted by revenue, tier, deal stage or recency only if you choose. Every point it shows carries a word-for-word quote, and a script refuses any quote it cannot find in the source.

What it does for you:

- **Ranks needs by accounts, not noise.** Each account counts once per theme, however many calls, emails and threads repeat it. A theme that rests mostly on one account says so
- **Weighs only what you choose.** Setup explains what it needs, asks what to weigh on (revenue, tier, stage, recency, severity, channel, or none of them) and where that data lives: your CRM, a spreadsheet, typed in, or read from the conversations. Sliders in the report move what is on, except channel, which changes only in the config
- **Tracks promises.** What your team committed to, to whom and by when, and which promises slipped or fall after the renewal date
- **Follows POCs.** Each POC's success criteria and their latest status, its blockers and the competitors in play
- **Explains lost deals.** Gaps raised by lost and churned accounts, next to the customers who raise the same gap and stayed
- **Finds revenue at risk.** Customers renewing soon who show churn signals or below-zero sentiment, with the themes driving it
- **Keeps the customer's words.** A rep repeating a customer point counts as relayed and weighs less; your team's pitch is not customer voice

## See it

```text
Top themes (Rosterkind, a made-up staff scheduling app for cafes, shops and gyms, 35 documents, 131 checked items)

| # | Theme                       | Score | Accounts | ARR   | Pipeline |
| 1 | Automatic scheduling        | 100   | 3        | $420K | $450K    |
| 2 | Live time clock connection  | 63    | 2        |       | $450K    |  65% from Northgate Hotels
| 3 | Too many swap approvals     | 40    | 4        | $870K |          |
| 4 | Payroll export              | 39    | 4        | $450K |          |

Promise slipped: Northgate Hotels, automatic scheduling before the pilot ends (Rafi, 2026-11-10), now mid-January (Noa, 2026-12-03)
Revenue at risk: Willowbrook Pharmacies, $60K, renews in 22 days: bulk edit shifts, payroll export, swap approvals
Clockwell, named by lost accounts: Emberline Cinemas (churned), Tidewell Garden Centres (lost)
```

The report is one HTML file with tabs for themes, accounts, promises, POCs, competitors, lost deals, risk and coverage.

## Try it (2 minutes)

Needs Python 3.10 or later. The example company ships with Claude's reading of it, so the report builds without Claude (`py -3` in place of `python3` on Windows):

```bash
git clone https://github.com/guy-product/pm-voice && cd pm-voice
python3 plugins/pm-voice/scripts/voice.py init demo --example
python3 plugins/pm-voice/scripts/voice.py --ws demo ingest
python3 plugins/pm-voice/scripts/voice.py --ws demo build
```

Open `demo/report.html`.

For your own customers, install the plugin and say "set up customer voice" in Claude Code:

```bash
claude plugin install pm-voice --marketplace guy-product/pm-voice
```

Quotes are checked word by word, so the text must be in a language that puts spaces between words. Chinese, Japanese and Thai are not read yet.

## More

[How it works](docs/how-it-works.md) · [Sources](docs/sources.md) · [Weights](docs/weights.md) · [Trust and privacy](docs/privacy.md)

MIT license, see [LICENSE](LICENSE).
