# dbhub registration and diagnosis details

Read the matching section when registering a DB with missing details, diagnosing a connection failure, or working on a protected DB.

## Identifying a database

Use the application's settings to establish server, database and role. A registered connection not referenced there is a candidate, not a confirmed default or test DB. Never infer live data from another server's copy. Before registration or rename, compare the target with the database list on that server when accessible; if not, flag the missing check. Use `<server tag>_<database>` and keep copy dates and backup suffixes.

## Registering a DB

When a database the task needs is not registered, say so with the registered list. Then ask in one message, before doing anything:
1. How to register it: **from project settings** (the program's own settings next to its executable, such as an INI file or an encoded settings image, read with the program's own settings reader), or **direct input** (the user gives server, port, database, user and password, and you register them).
2. Its role: **live** (protect it, see [Protected DB](#protected-db)), **dev with no test copy** (`direct`: every chat applies there without asking), or **neither** (the default).

Never pick the way or the role on your own, even when the user said "register it". Reuse values the user already gave and ask only for missing ones (name shown as `mssql_<name>`, server, database, user, password; port defaults to `1433`). Check [target and name](#identifying-a-database).

- **Direct input**: pipe the password on stdin with `add … --password-stdin` (never on argv, never echoed back), and note once that it remains in chat history. The user may instead run `! python -B "<ACE>/skills/dbhub/scripts/dbhub.py" add <name> --server … --database … --user … --password-prompt` themselves.
- **Project settings**: read the values in a script and pass them straight to `add … --password-stdin`; print only the database name and port.

`add` tests the connection (retrying encrypt off / legacy TLS on failure), syncs all three clients, and reports. Extra flags: `--port`, `--no-encrypt`, `--no-trust-cert`, `--legacy-tls`, `--force`. Run `protect <name>` or `direct <name>` only for the role the user chose.

## Connection diagnosis

`diagnose NAME` runs automatically on failed `check`/`add`/`set` and tests in order:
1. DNS resolution
2. TCP port reachability (5 s timeout = VPN/firewall/server down; refused = wrong port or TCP disabled)
3. SQL login error codes (`18456` user/password, `18452` SQL auth off, `18470` disabled, `18486` locked, `18487`/`18488` password expired)
4. Database access (`master` ok, target DB wrong or unauthorized; lists accessible DBs and closest names)
5. Encryption / legacy TLS / trust certificate (`diagnose --fix` or `check --fix` applies working TLS/cert settings; never guess passwords or DB names — ask the user)

Report the script's **Cause** and **Fix** lines to the user in Korean; preserve the exact command and any server error text.

## Protected DB

This section is the one home of the protected-DB rule; other skills link here. `hooks/ace_db_guard.py` sees MCP
`mssql_*` calls and `sqlcmd` / `osql` / `Invoke-Sqlcmd` in a shell. On a DB listed in
`protected_db` (an MCP alias, or `sqlcmd -S/-d` matched against `connections.json`), reads run without asking:
`SELECT` without `INTO`, functions and catalog views included, and definition reads (`sp_help*`, `OBJECT_DEFINITION`).
Everything else, `EXEC` of a SELECT procedure included, runs after one confirmation: show the user the DB, the
exact statements and the affected keys, and ask "<connection>에 적용할까요?" once. `<connection>` is the name of the
connection you will call (the MCP server name without `mssql_`, e.g. `CLOUD_SALES` for `mssql_CLOUD_SALES`), not the
database name: two connections can hold databases of the same name, so the hook matches only the connection name.
Show the server and database next to it. The hook checks only that you asked about
that DB and that the user answered after it; whether the answer agrees is your judgment of what the user meant, in any
words; an apply request in the first message still gets the question. Never ask again for the same work; when the user
later says to stop, stop. An `UPDATE`/`DELETE` with no
`WHERE` is blocked; when the user wants every row, say so in the question and write `WHERE 1 = 1`. A subagent or
dispatch worker prompt never approves. On Antigravity the hook reads the conversation's transcript; without one, the
write goes to Antigravity's own permission prompt. Whether the user wanted SQL as text only is the model's call; the
hook never reads the request.

Approval covers only the stated DB, objects, operations and keys for this request. A correction within that scope does not need another question. A new SP, program registration, menu, permission change or undo is separate work: report the need and wait for an explicit request and approval. Respect later exclusions. Test-only means no live changes.

## Hooks

SessionStart runs `ensure` across all hosts: starts the hub if installed and stopped, and restarts it when a plugin update changes hub code (never installs).
