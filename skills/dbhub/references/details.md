# dbhub registration and diagnosis details

Read the matching section when registering a DB with missing details, diagnosing a connection failure, or working on a protected DB.

## Registering a DB

Reuse every value the user already provided (name, server, port, database, user, password delivery method, or whether it is a live/protected DB). Ask once in one message **only** for missing required values (from: name shown as `mssql_<name>`, server address, database name, user, and how to pass the password; port defaults to `1433`) and, if not yet stated, whether `<name>` is a live DB to add to `protected_db`:

- **Terminal prompt (recommended)**: give the full command to run themselves (`! python -B "<ACE>/skills/dbhub/scripts/dbhub.py" add <name> --server … --database … --user … --password-prompt` in Claude Code). Password stays out of chat; then run `check <name>` and report.
- **Via chat**: pipe the pasted password on stdin with `add … --password-stdin` (never on argv, never echoed back), and note once that it remains in chat history.

`add` tests the connection (retrying encrypt off / legacy TLS on failure), syncs all three clients, and reports. Extra flags: `--port`, `--no-encrypt`, `--no-trust-cert`, `--legacy-tls`, `--force`. If `<name>` was marked as a live DB, run `protect <name>` after `add` without asking again.

## Connection diagnosis

`diagnose NAME` runs automatically on failed `check`/`add`/`set` and tests in order:
1. DNS resolution
2. TCP port reachability (5 s timeout = VPN/firewall/server down; refused = wrong port or TCP disabled)
3. SQL login error codes (`18456` user/password, `18452` SQL auth off, `18470` disabled, `18486` locked, `18487`/`18488` password expired)
4. Database access (`master` ok, target DB wrong or unauthorized; lists accessible DBs and closest names)
5. Encryption / legacy TLS / trust certificate (`diagnose --fix` or `check --fix` applies working TLS/cert settings; never guess passwords or DB names — ask the user)

Report the script's **Cause** and **Fix** lines to the user in Korean; preserve the exact command and any server error text.

## Protected DB

`hooks/ace_db_guard.py` sees MCP `mssql_*` calls and `sqlcmd` / `Invoke-Sqlcmd` in a shell. On a DB listed in
`protected_db` (an MCP alias, or `sqlcmd -S/-d` matched against `connections.json`), reads run without asking:
`SELECT` without `INTO`, functions and catalog views included, and definition reads (`sp_help*`, `OBJECT_DEFINITION`).
Everything else, `EXEC` of a SELECT procedure included, needs the root user's latest message to name that DB (or
운영) with a run verb (`반영해`, `적용해`, `실행해`, `반영해줄래?`) and no negation; an `UPDATE`/`DELETE` without `WHERE`
also needs "전체", "모두" or "all". A subagent or dispatch worker prompt never approves. A "~문 줘" request (SQL as text)
refuses writes on every DB; reads still run.

## Hooks

SessionStart runs `ensure` across all hosts: starts the hub if installed and stopped, and restarts it when a plugin update changes hub code (never installs).
