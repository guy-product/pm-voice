# How to read a document

You read one customer document at a time: a call transcript, an email, a day of a Slack channel, or a ticket. You write what the customer said that a product team can act on, each point tied to a quote. A script checks every quote afterwards and refuses any it cannot find.

## The file you read

Each line of the conversation is numbered: `[3] 00:01:06 Ben Ruiz (customer): text`. The label in brackets after the name says whose side the speaker is on: `customer` or `your team` (the vendor: sales, success, product). The header names the account, date and kind.

## What to write

Write `<out>` as JSON:

```json
{
  "doc_id": "2026-11-18-harborline-qbr-68a61b",
  "doc_hash": "<the hash from the batch>",
  "sentiment": -1,
  "items": [
    {
      "type": "request",
      "theme": "Automatic scheduling",
      "summary": "Needs shifts filled from staff availability, with the manager fixing the gaps, before summer hiring",
      "quote": "Fill the shifts from availability and let the manager fix the gaps",
      "speaker": "Marta Okafor",
      "severity": 3,
      "area": "Scheduling"
    }
  ]
}
```

- `sentiment`: the customer's overall mood in this document, from -2 (angry, leaving) to 2 (delighted). 0 when neutral or unclear
- `items`: an empty list is a valid answer. A thank-you email has nothing to extract

## Item fields

| Field | Rule |
| --- | --- |
| `type` | One of the types below |
| `theme` | A short name for the underlying need, 2 to 6 words, the same name every time the same need comes up: "Bulk edit shifts", not "Gail wants bulk editing". Name the need, not the solution the customer guessed at, unless the solution is the ask |
| `summary` | One sentence in your words: what they need or said, with the number or detail that matters. No invented facts |
| `quote` | Copied character for character from ONE numbered line. At least 3 words, at most about 40. No `...`, no joining two lines, no fixing grammar. Shorter is fine: pick the words that carry the point |
| `speaker` | The name exactly as the line shows it |
| `severity` | 1 minor or nice to have; 2 real pain or a clear ask; 3 blocks a deal, a go-live, a renewal or a regulator, or the customer says it is urgent |
| `area` | Optional: the product area, in the product's own words if the document uses them |
| `competitor` | Required for `competitor`: the competitor's name as said |
| `due` | For `promise` and `poc_criterion` when a date is said or clearly implied: `YYYY-MM-DD`. A quarter means its last day: Q1 2027 is 2027-03-31. Leave it out when no date was given |
| `status` | For `poc_criterion`: `met`, `open` or `failed`, from what this document shows. For `promise`: `kept` only when the document shows it delivered |
| `account` | Only when the item is about a different account than the document's (an internal note about several deals) |

## Types

| Type | Use when | Said by |
| --- | --- | --- |
| `pain` | A problem they live with today: time lost, risk, cost, frustration | customer |
| `request` | They ask for a capability or change | customer |
| `bug` | Something that exists does not work as it should | customer |
| `workaround` | What they do today because the product falls short (the spreadsheet, the second tab). Strong evidence: it shows the cost | customer |
| `question` | They ask whether something exists or how it works, and the answer matters to them | customer |
| `objection` | A reason not to buy or expand that is not a missing feature: price, pricing model, security review, timing | customer |
| `blocker` | A missing capability or condition they say stops a deal, a go-live, a renewal or an approval. Severity 3 | customer |
| `churn_risk` | They say or plainly show they may leave, downgrade or not renew | customer |
| `competitor` | A competitor is named: compared, evaluated, switched to, or held up as the bar | either side |
| `praise` | Something they value. Theme = what they value | customer |
| `promise` | Your team commits to something: a feature, a date, a fix, a follow-up that matters | your team only |
| `poc_criterion` | A success criterion for a trial or POC, agreed or stated. Status from this document | either side |

- One line can give several items: a pain and a request from the same sentence are two items with the same quote when both are real
- A point your team repeats on the customer's behalf ("Felix told me payroll decided it") is still extracted: the script marks it relayed and weighs it less. Prefer the customer's own line when the document has both
- Your team's opinions, sales pitch and recaps are not customer voice. Skip them, except promises and POC criteria
- An internal note (a loss review, a CRM note) about a lost deal: extract the reasons as `blocker`, `objection` or `competitor`

## What never goes in

- A quote you rebuilt from memory, shortened with `...` or stitched from two lines
- A fact, number or name the document does not hold
- Personal data beyond the speaker's name: no phone numbers, addresses, account numbers or customer IDs in the summary
- Small talk, scheduling and greetings
