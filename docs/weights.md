# Weights

Setup asks what you want to weigh on, where that data comes from, and then how much. You can weigh on none of it: every account and mention then counts the same, and needs rank only by how many accounts raise them.

`weigh_on` in `voice.config.json` lists what is on: any of `revenue`, `tier`, `stage`, `recency`, `severity`, `channel`, or `[]` for none. With `[]` the `type` weights are off too, so a blocker counts like a question; `depth` and `relayed` stay on. A factor not listed is off whatever its value under `weights`, and the report hides its slider. Leave `weigh_on` out to keep all six on.

| Factor | Data it needs | Where setup can get it |
| --- | --- | --- |
| revenue | ARR, or deal size for POCs and prospects; renewal dates for the Risk tab | CRM or billing connector, CSV, typed in |
| tier | Your tier per account | CRM field, CSV, typed in, or set from revenue bands |
| stage | customer, poc, prospect, churned or lost | CRM, CSV, typed in, or proposed from the conversations for you to confirm |
| recency, severity, channel | Nothing: they come from the conversations | |

Stage also fills the POCs, Lost deals and Risk tabs, so setup offers to collect it for those tabs even when you do not weigh on it.

The values below apply to the factors that are on. The report's Weights panel moves them live, except `source` and `type`, which have no slider and change only in the config; the config keeps the values you return to.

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
