# Weights

Set at setup in `voice.config.json` under `weights`. The report's Weights panel moves the main ones live; the config keeps the defaults you return to.

| Key | Default | Meaning |
| --- | --- | --- |
| `revenue` | 3 | 0 to 5. How much ARR, or potential ARR for POCs and prospects, lifts an account |
| `tier` | 2 | 0 to 5. How much tier 1 lifts an account over your lowest tier |
| `half_life_days` | 90 | A mention loses half its weight after this many days. 0: nothing fades |
| `severity` | 3 | 0 to 5. How much a severity 3 item (blocks a deal, a go-live, a renewal or a regulator) outweighs a severity 1 |
| `depth` | 0.3 | 0 to 1. What an account's repeats add. Each account always counts once per theme; this only sets the extra |
| `relayed` | 0.5 | 0 to 1. Weight of a customer point your team repeated, against the customer's own words |
| `stage` | customer 1.0, poc 0.9, prospect 0.6, churned 0.4, lost 0.5 | Multiplier per stage |
| `source` | call 1.0, email 1.0, slack 0.8, ticket 0.7, note 0.6 | Multiplier per channel |
| `type` | blocker 1.5, churn_risk 1.5, pain 1.0, request 1.0, workaround 1.0, bug 0.8, objection 0.8, question 0.4 | Multiplier per item type |

Other settings: `risk_window_days` (default 120) sets how close a renewal must be to count as at risk; `today` pins the date, used by the example so its report never changes.
