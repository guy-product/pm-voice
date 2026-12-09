# Trust and privacy

- Everything stays on your machine: the sources, the readings and the report are files in your workspace. The script makes no network calls
- Claude reads your documents in your own Claude Code session, under the same terms as anything else you show it
- Connectors are read only: the skill tells Claude never to write, send or post to them
- The workspace holds copies of customer conversations. Keep it out of shared or pushed repos; the setup adds it to `.gitignore` when it sits inside one
- Every quote in the report passed a word-for-word check against the source. A summary is Claude's wording and can be wrong; the quote under it is what the customer said
- The reading rules tell Claude to leave phone numbers, addresses, account numbers and customer IDs out of summaries
- The example company, its accounts and its people are made up. Its domains use `.example`, which no real company can own
