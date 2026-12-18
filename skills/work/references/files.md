# Backups, file placement, cleanup, operations

## Backups
Only when asked: screen `<ID>_BAK` (.cs/.Designer.cs/.resx, csproj registration; the backup screen calls the backup SP), SP `sp_<ID>_<TYPE>_<YYYYMMDD>_BAK`, table `<TABLE>_<YYYYMMDD>_BAK`; then change the object that keeps the original name. Never invent another name. Never edit `_BAK`/`_bak` objects; leave them out of search results.

## Where files go
- New `.sql` file with no named destination: walk up from the target file's folder to the nearest `.sln` (several at one level: first by name); save to `SQL\<YYYYMMDD>\` under that solution folder's parent (`…\<customer>\SQL\20261120\`), never inside the solution folder. No `.sln`: the `%TEMP%` task folder. Do not ask; report the solution chosen or the fallback, and the saved path.
- Source folder: final deliverables only, at the path you were given.
- A new README or design document describes only the product's features and how they work: no internal tools, competing products, personal names, conversation history, abandoned attempts or sales claims.

## Cleanup
Stop your own processes, never others'. Remove your temp files (`git status`) except those the next step needs (give their paths). Report files you do not recognise instead of deleting them.

## Operations
| Without asking | Only when the user says so | Never |
| --- | --- | --- |
| Reconnect MCP or DB; restart your own hub or process; stop processes you started; publish ACE work per [CONTRIBUTING](../../../CONTRIBUTING.md) | Commit customer project sources and `.sql` files; build | Push to a repository not named in this task; touch other people's processes, windows the user opened, shared resources |

What you truly cannot do (missing permission, a secret only the user can type, an interactive login): one line with the reason, one with the exact command for the user to run.
