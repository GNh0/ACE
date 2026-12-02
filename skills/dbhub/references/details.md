# dbhub registration and diagnosis details

Read the matching section when registering a DB with missing details, diagnosing a connection failure, or working on a protected DB.

## Registering a DB

When a database the task needs is not registered, say so with the registered list. Then ask in one message, before doing anything:
1. How to register it: **from project settings** (the program's own settings next to its executable, such as an INI file or an encoded settings image, read with the program's own settings reader), or **direct input** (the user gives server, port, database, user and password, and you register them).
2. Whether to protect it as a live DB (see [Protected DB](#protected-db)).

Never pick the way or protect it on your own, even when the user said "register it". Reuse values the user already gave and ask only for missing ones (name shown as `mssql_<name>`, server, database, user, password; port defaults to `1433`). Name the connection after the server and database it reaches, and mark copies (dated or `_BAK` databases) in the name.

- **Direct input**: pipe the password on stdin with `add … --password-stdin` (never on argv, never echoed back), and note once that it remains in chat history. The user may instead run `! python -B "<ACE>/skills/dbhub/scripts/dbhub.py" add <name> --server … --database … --user … --password-prompt` themselves.
- **Project settings**: read the values in a script and pass them straight to `add … --password-stdin`; print only the database name and port.

`add` tests the connection (retrying encrypt off / legacy TLS on failure), syncs all three clients, and reports. Extra flags: `--port`, `--no-encrypt`, `--no-trust-cert`, `--legacy-tls`, `--force`. Run `protect <name>` only when the user said yes to protection.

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
Everything else, `EXEC` of a SELECT procedure included, runs after one confirmation: show the user the DB, the
exact statements and the affected keys, and ask "<DB>에 적용할까요?" once. Any later go-ahead from the user opens writes
to that DB for the rest of the conversation: "네", "ㅇㅇ", "적용해", "적용하라고 했잖아"; the reply need not name the DB. Never
ask again for the same work; a later "하지 마"/"잠깐" withdraws it. An `UPDATE`/`DELETE` without `WHERE` also needs
"전체", "모두" or "all" from the user. A subagent or dispatch worker prompt never approves. Antigravity events carry no
transcript, so there the request itself must name the DB with a run verb. A "~문 줘" request (SQL as text) refuses
writes on every DB; reads still run.

## Hooks

SessionStart runs `ensure` across all hosts: starts the hub if installed and stopped, and restarts it when a plugin update changes hub code (never installs).
