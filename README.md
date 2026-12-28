# pm-voice

[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)

Give it your customer calls, emails, Slack threads and tickets, and it ranks what customers and POCs need by the accounts that raise it. A script checks every quote word for word against the source.

- **Ranks by accounts.** Each account counts once per theme
- **Weighs only what you choose.** That can be revenue, tier, recency or none
- **Tracks promises.** It shows what your team committed to and what slipped
- **Shows revenue at risk.** It finds customers who renew soon and show churn signals

## See it

```text
| # | Theme                       | Score | Accounts | ARR   | Pipeline |
| 1 | Automatic scheduling        | 100   | 3        | $420K | $450K    |
| 2 | Live time clock connection  | 63    | 2        |       | $450K    |
| 3 | Too many swap approvals     | 40    | 4        | $870K |          |
```

[The full example](docs/example.md), from a made-up company, also has promises and revenue at risk.

## Try it

```bash
claude plugin install pm-voice --marketplace guy-product/pm-voice
claude "/pm-voice:voice example"
```

## More

[How it works](docs/how-it-works.md) · [Sources](docs/sources.md) · [Weights](docs/weights.md) · [Trust and privacy](docs/privacy.md)

MIT license, see [LICENSE](LICENSE).
