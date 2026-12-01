# dbhub registration and diagnosis details

Read the matching section when registering a DB with missing details, diagnosing a connection failure, or checking protected-DB policy.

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

Without approval, every statement must match the guard's read grammar: `SELECT` or `WITH … SELECT` without
`INTO`, scalar variable declarations and supported session settings for reads, catalog queries (including
`sys.*` and `INFORMATION_SCHEMA`), and definition reads via `OBJECT_DEFINITION` or the narrowly allowed
`EXEC sys.sp_helptext` with a literal local object name. Known MCP list/describe/schema/row tools remain
allowed; any SQL predicates or ordering they accept must also parse as reads.

Other `EXEC`/`EXECUTE` calls (including SELECT procedures and `sp_executesql`), DDL/DML, temp-table creation,
transaction commands, `USE`, unknown tools, and unsupported or malformed batches are blocked. Use a supported
read form rather than assuming SQL that starts with `SELECT` is allowed. Protection does not change behavior on
non-protected targets.

The approval path still requires an explicit request from the root user for the exact protected DB, objects and
any stated keys (e.g. `ID=7`). An update or delete without a verifiable filter requires explicit “전체”, “모두” or
“all”. If the target, caller ancestry or SQL scope cannot be proven, the guard refuses the call. A fresh hub
approval is statement-specific and expires within five minutes or on use.

## Hooks

SessionStart runs `ensure` across all hosts: starts the hub if installed and stopped (never installs). If a running
hub reports an older or missing policy version, `ensure` leaves the shared process alone and reports that the current
policy is not active. Run `restart` only when an interruption is acceptable; a failed stop or a stale `/status`
response is an error, not confirmation that protection is active.
