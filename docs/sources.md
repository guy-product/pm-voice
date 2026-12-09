# Sources

Put exported files under the workspace's `sources/` folder, one folder per kind, or let the setup pull from the connectors your Claude Code session has.

| Source | Files | Notes |
| --- | --- | --- |
| Call transcripts | `.vtt`, `.srt`, `.txt`, `.md`, `.json` | VTT voice tags (`<v Name>`) give the speaker. Text files: `Name: what they said` per line, with optional `Title:`, `Date:`, `Attendees:` and `Account:` lines at the top. JSON: Granola-style `{"title", "date", "attendees", "transcript": [{"speaker", "text", "start"}]}` or a Gong `callTranscripts` export with a `parties` list |
| Email | `.eml`, `.mbox` | Quoted replies and forwarded history are cut, so each message counts once |
| Slack | A Slack export folder | `channels.json`, `users.json` and one folder per channel. Each channel-day is one document. Map shared channels to accounts in `accounts.csv` |
| Tickets and CRM notes | `.csv` | Finds the id, date, account, subject, body and requester columns by common names. Set `"kind": "note"` on the source for CRM notes |

Connectors: the setup offers each one your session has (call recorders, Slack, Gmail or Outlook, CRM and support tools). Claude reads them with their read tools only and saves each record as a JSON file in the same format as above, so the rest of the pipeline is the same for files and connectors.

## Matching documents to accounts

In order: an `Account:` line or column, the Slack channel, the email domains of the people on it, then the account name or an alias in the title, file name or attendee list. Documents nothing matches are listed after ingest; add a domain, alias or channel to `accounts.csv`.

## The accounts file

```text
account,stage,tier,arr,potential_arr,renewal,domains,slack_channels,aliases,owner,segment
Harborline Cafes,customer,1,420000,,2027-02-15,harborline.example,,Harborline,Dana (CSM),
Northgate Hotels,poc,1,,300000,,northgate.example,,Northgate,Rafi (AE),
```

Stage is `customer`, `poc`, `prospect`, `churned` or `lost`. Separate several domains, channels or aliases with `;`.
