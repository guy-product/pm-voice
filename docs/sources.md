# Sources

Put exported files under the workspace's `sources/` folder, one folder per kind, or let the setup pull from the connectors your Claude Code session has.

| Source | Files | Notes |
| --- | --- | --- |
| Call transcripts | `.vtt`, `.srt`, `.txt`, `.md`, `.json` | VTT voice tags (`<v Name>`) or `Name: text` cues give the speaker. Text files: `Name: what they said` per line, with optional `Title:`, `Date:`, `Attendees:` and `Account:` lines at the top. JSON: Granola-style `{"title", "date", "attendees", "transcript": [{"speaker", "text", "start"}]}` or a Gong `callTranscripts` export with a `parties` list, one document per call. Dates are `YYYY-MM-DD` |
| Email | `.eml`, `.mbox` | Quoted replies and forwarded history are cut, so each message counts once. Answers written between or below lines quoted with `>` are kept |
| Slack | A Slack export folder | `channels.json`, `users.json` and one folder per channel. Each channel-day is one document. Map shared channels to accounts in `accounts.csv` |
| Tickets and CRM notes | `.csv` | Finds the id, date, account, subject, body and requester columns by common names. Dates are `YYYY-MM-DD`. For CRM notes add a source entry for their folder with `"kind": "note"`; a folder with its own entry is read only by that entry |

Connectors: the setup offers each one your session has (call recorders, Slack, Gmail or Outlook, CRM and support tools). Claude reads them with their read tools only and saves each record as a JSON file in the same format as above, with a `kind` (`call`, `email`, `slack`, `ticket` or `note`), so the rest of the pipeline is the same for files and connectors.

Ingest names everything it could not read: files of any other type, files and messages it skipped, dates it could not read, and values in the accounts file it left out. A document with no date never loses weight with age.

Files of any other type, such as `.pdf`, `.docx`, `.png` and `.jpg`, are not read and not counted. Ingest names them by type with a count, and the summary and the report's Coverage tab count them. To include one, export or copy its text into a `.txt` or `.md` file, put that in the same folder in place of the original, and run ingest again. A folder whose source entry has a `kind` also reads plain text files with any other extension.

A Slack export folder is read for its channel days only. Any other file put inside it is named as "inside a Slack export, not read" and counted the same way: move it to another folder under `sources/`. Days that hold only join, leave or bot messages are named and counted too. Slack's own lists, such as `users.json` and `integration_logs.json`, are not.

Quotes are checked word by word, so the text must be in a language that puts spaces between words. Chinese, Japanese and Thai are not read yet.

Hidden files and system files such as `Thumbs.db` are ignored without a message.

## Matching documents to accounts

In order: an `Account:` line or column, the Slack channel, the email domains of the people on it, then the account name or an alias in the title, file name or attendee list. Documents nothing matches are listed after ingest; add a domain, alias or channel to `accounts.csv`, then run ingest again.

## The accounts file

```text
account,stage,tier,arr,potential_arr,renewal,domains,slack_channels,aliases,owner,segment
Harborline Cafes,customer,1,420000,,2027-02-15,harborline.example,,Harborline,Dana (CSM),
Northgate Hotels,poc,1,,300000,,northgate.example,,Northgate,Rafi (AE),
```

Stage is `customer`, `poc`, `prospect`, `churned` or `lost`. Separate several domains, channels or aliases with `;`. Renewal is `YYYY-MM-DD`, tier a number, money a plain number such as `420000` or `420K`. Save the file as UTF-8 (in Excel: CSV UTF-8).
