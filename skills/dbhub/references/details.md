# dbhub details

## Identifying a database
Take server, database and role from the application's own settings. A registered connection they do not reference is a candidate, not a confirmed default or test DB. Never infer live data from another server's copy. Before registering or renaming, compare the target with that server's database list; if you cannot, say the check is missing. Name: `<server tag>_<database>`, keeping copy dates and backup suffixes.

## Registering a DB
After `status`, list registered connections and identify the missing DB. Before setup or changes, ask once for missing choices:
1. How to register it: **project settings** (the program's own settings next to its executable, e.g. an INI file or encoded settings image, read with the program's own settings reader) or **direct input** (the user gives server, port, database, user, password).
2. Its role: **live** (protect it, see [Protected DB](#protected-db)), **dev with no test copy** (`direct`: see [DB modes](../../work/references/db-modes.md)), or **neither** (default).

Never pick the way or role yourself, even when told to register it. Reuse given values; ask only for missing ones (name shown as `mssql_<name>`, server, database, user, password; port default `1433`).
- Direct input: password on stdin, `add … --password-stdin` (never argv, never echoed); note once that it stays in chat history. Or the user runs `! python -B "<ACE>/skills/dbhub/scripts/dbhub.py" add <name> --server … --database … --user … --password-prompt`.
- Project settings: read the values in a script and pass them straight to `add … --password-stdin`; print only database name and port.
- `add` tests the connection, may automatically apply working TLS or certificate settings on failure (report changes), and syncs the three clients; more flags `--port`, `--no-encrypt`, `--no-trust-cert`, `--legacy-tls`, `--force`. Then `protect <name>` or `direct <name>` only for the chosen role.

## Connection diagnosis
On disconnection call the target MCP server's `connect_database`, then retry once. If it still fails, run `diagnose NAME` (also automatic on connection-test failures in `check`, `add` or `set`). Report the available diagnosis, server error text and next action in Korean, including the exact command if given. Never invent a missing Cause or Fix. `--fix` applies working TLS and certificate settings; ask rather than guess a password or database name.

## Protected DB
For `protected_db` connections:
- Reads run unasked: `SELECT` without `INTO` (functions and catalog views too), `OBJECT_DEFINITION` and procedures in `hooks/ace_db_guard.py`'s `READ_PROCS` only.
- For any other call (including any other `EXEC`) permitted by [DB modes](../../work/references/db-modes.md): show the connection with its server and database, the exact statements and affected keys, and ask `<connection>에 적용할까요?` once, even if the request already said to apply. `<connection>` = the connection you call (`CLOUD_SALES` for `mssql_CLOUD_SALES`), not the database name: two connections can hold same-named databases.
- Wait for approval and judge the answer yourself. The guard checks only that you asked and got a reply (last 12 user turns in the readable record; only the last 3 MiB for plain transcripts). Do not repeat a verifiable question; if evidence expires, stop and explain. Stop on withdrawal.
- Require `WHERE` on each `UPDATE` or `DELETE` (the hook checks each statement, dynamic SQL included; a stored CREATE/ALTER body is not checked); if every row is wanted, say so in the question and write `WHERE 1 = 1`.
- A subagent or dispatch worker prompt never approves.
- Approval covers only the stated DB, objects, operations and keys of this request; a correction inside it needs no new question. A new SP, program registration, menu, permission change or undo is separate work: report the need and wait for an explicit request and approval. Respect later exclusions. Test-only means no live change.
