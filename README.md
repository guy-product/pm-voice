# pm-voice

[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)

Give it your customer calls, emails, Slack threads and tickets. It tells you what customers and POCs need, ranked by the accounts behind each need, and every quote is checked word for word against the source.

- **Ranks needs by accounts, not noise.** An account counts once, however often it repeats itself
- **Weighs only what you choose.** Revenue, tier, stage, recency, or nothing
- **Tracks promises and POCs.** What your team committed to, and what slipped
- **Shows what costs you.** Lost deals and revenue at risk, with the themes behind them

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

## Try it

```bash
claude plugin install pm-voice --marketplace guy-product/pm-voice
claude "/pm-voice:voice example"
```

## More

[How it works](docs/how-it-works.md) · [Sources](docs/sources.md) · [Weights](docs/weights.md) · [Trust and privacy](docs/privacy.md)

MIT license, see [LICENSE](LICENSE).
