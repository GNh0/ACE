# Work files, backups, cleanup, operations

Read this when the task makes backups, writes `.sql` files, leaves files behind, commits or pushes, or needs an operation (reconnect, process cleanup).

## Backups

When the user asks: screen `<ID>_BAK` (.cs/.Designer.cs/.resx, csproj registration; the backup screen calls the backup SP), SP `sp_<ID>_<TYPE>_<YYYYMMDD>_BAK`, table `<TABLE>_<YYYYMMDD>_BAK`; then change the original name. Never invent another name. Never edit `_BAK`/`_bak` objects; leave them out of search results.

## Where files go

- Work files (drafts, copies, exports, tests, logs) go to a task folder in `%TEMP%`, never the source.
- For a new `.sql` file without a named destination, walk upward from the target file's folder and use the nearest `.sln`; at the same level pick the first filename in alphabetical order (the destination is the same). Save to `SQL\<YYYYMMDD>\` under that solution folder's parent (`…\<customer>\SQL\20261120\`), never inside the solution folder. If no `.sln` is found, use the task folder in `%TEMP%`. Do not ask; report the chosen solution or the fallback and the saved path.
- Write only the final deliverables to the source folder, and only to the path you were given.

## Product documentation

Describe only the product's features and how they work in a new README or design document. Omit internal tools, competing products, personal names, conversation history, abandoned attempts and sales claims.

## Cleanup

Stop your own processes, never others'. Remove your temp files (`git status`) except ones the next step needs (give their paths). Report files you do not recognise instead of deleting them.

<a id="publishing"></a>
## Publishing

- ACE / LORE repositories in a development task the user started: commit, push main, fast-forward release, update plugins on the three hosts — without asking (the user asked for the whole job; asking each step was a recorded complaint).
- Customer project sources and `.sql` files: commit only when the user says so.
- Never push to a repository the user did not name in this task.

## Operations

| Do it yourself, without asking | Only when the user says so | Never |
| --- | --- | --- |
| Reconnect MCP or DB; restart your own hub or process; stop processes you started; publishing of ACE / LORE work per [Publishing](#publishing) | Commit customer project source and `.sql` files; build | Push to a repository not named in this task; touch other people's processes, windows the user opened, shared resources |

What you truly cannot do (missing permission, a secret only the user can type, an interactive login): write one line with the reason and one line with the exact command the user should run.
