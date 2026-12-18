# dbhub details

## Identifying a database
Take server, database and role from the application's own settings. A registered connection they do not reference is a candidate, not a confirmed default or test DB. Never infer live data from another server's copy. Before registering or renaming, compare the target with that server's database list; if you cannot, say the check is missing. Name: `<server tag>_<database>`, keeping copy dates and backup suffixes.

## Registering a DB
A needed database is not registered: say so with the registered list, then ask in one message, before doing anything:
1. How to register it: **project settings** (the program's own settings next to its executable, e.g. an INI file or encoded settings image, read with the program's own settings reader) or **direct input** (the user gives server, port, database, user, password).
2. Its role: **live** (protect it, see [Protected DB](#protected-db)), **dev with no test copy** (`direct`: every chat applies there without asking), or **neither** (default).

Never pick the way or role yourself, even when told to register it. Reuse given values; ask only for missing ones (name shown as `mssql_<name>`, server, database, user, password; port default `1433`).
- Direct input: password on stdin, `add … --password-stdin` (never argv, never echoed); note once that it stays in chat history. Or the user runs `! python -B "<ACE>/skills/dbhub/scripts/dbhub.py" add <name> --server … --database … --user … --password-prompt`.
- Project settings: read the values in a script and pass them straight to `add … --password-stdin`; print only database name and port.
- `add` tests the connection, syncs the three clients and reports; more flags `--port`, `--no-encrypt`, `--no-trust-cert`, `--legacy-tls`, `--force`. Then `protect <name>` or `direct <name>` only for the chosen role.

## Connection diagnosis
`diagnose NAME` (automatic when `check`, `add` or `set` fails) prints **Cause** and **Fix**: report both in Korean with the exact command and server error text. `--fix` applies working TLS and certificate settings; never guess a password or database name, ask.

## Protected DB
The one home of this rule, for connections in `protected_db`.
- Reads run unasked: `SELECT` without `INTO` (functions and catalog views too), definition reads (`sp_help*`, `OBJECT_DEFINITION`).
- Anything else, `EXEC` of a SELECT procedure included: show the connection with its server and database, the exact statements and affected keys, and ask `<connection>에 적용할까요?` once, even if the request already said to apply. `<connection>` = the connection you call (`CLOUD_SALES` for `mssql_CLOUD_SALES`), not the database name: two connections can hold same-named databases.
- Whether the answer agrees is your judgment of what the user meant; the guard only sees that you asked and the user answered. Never ask again for the same work; if the user later says stop, stop.
- `UPDATE`/`DELETE` without `WHERE` is blocked; if every row is wanted, say so in the question and write `WHERE 1 = 1`.
- A subagent or dispatch worker prompt never approves.
- Approval covers only the stated DB, objects, operations and keys of this request; a correction inside it needs no new question. A new SP, program registration, menu, permission change or undo is separate work: report the need and wait for an explicit request and approval. Respect later exclusions. Test-only means no live change.
