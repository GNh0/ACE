# dbhub registration and diagnosis details

Read this only when registering a DB with missing details or when `check`/`add`/`set`/`diagnose` reports a connection failure.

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

## Hooks

SessionStart runs `ensure` across all hosts: starts the hub if installed and stopped, and restarts it when a plugin update changes hub code (never installs).
