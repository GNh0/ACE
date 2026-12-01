---
name: dbhub
description: Manage the shared local MSSQL MCP hub (mssql_* connections) across Claude Code, Codex, and Antigravity. Use for registering, listing, editing, renaming, toggling, protecting, diagnosing, or syncing DB connections ("DB 등록할거야", "DB 목록 보여줘", "어떤 DB 붙어 있어?", "비번 바뀌었어", "이 DB 빼줘", "이름 바꿔줘", "운영 DB로 막아줘", "DB 연결 안 돼", "MCP가 느려", "새 PC에 DB MCP 세팅"). Not for writing SQL or SPs (use sql skill).
metadata:
  version: 7.0.0
---

# ACE dbhub

Reply to the user in Korean. Precedence: user instruction > same-role sibling files in the target project > ACE rules > general habits.
One local hub (`127.0.0.1:<port>`, default 8765) serves `mssql_<NAME>` to Claude Code, Codex, and Antigravity. The hub independently enforces `protected_db` in `~/.claude/ace/config.json`, even for direct HTTP calls.

Script: `python -B <ACE>/skills/dbhub/scripts/dbhub.py <command>`.
Runtime folder (never in the repo): `$ACE_DBHUB_DIR` or `~/.claude/ace/dbhub` (`connections.json`, `hub.log`, `backup/`).

## Steps

1. Run `status`.
2. If not installed or legacy per-client entries remain: run `install` first (tell the user in one line: `"허브 구조가 아니라 먼저 구축한다"`). Needs Node.js 20+ and npm; migrates Claude/Codex/Antigravity configs into `connections.json`, rewrites clients to hub URLs, and registers Windows logon task `ace-dbhub` (skip with `--no-autostart`; import with `--from <connections.json>`).
3. Run the matching command:

| Request | Command |
| --- | --- |
| Register DB ("등록할거야") | Reuse any values already given; if any required value or live/protection status is undecided, read [details](references/details.md) and ask once before `add`, then run `add` (and `protect <NAME>` if live) |
| List ("뭐 붙어 있어?") | `list` (enabled, protected, server/DB, user, options; no passwords) |
| Edit ("비번 바뀌었어", "주소 바뀜") | `set NAME` (`--password-prompt` / `--server` / `--port` / `--database` / `--user` / `--encrypt on\|off` / `--trust-cert on\|off` / `--legacy-tls on\|off`) |
| Rename ("이름 바꿔줘") | `rename OLD NEW` (updates `protected_db`; note Codex old-name approvals drop) |
| Toggle ("잠깐 빼줘/다시 넣어") | `disable NAME …` / `enable NAME …` |
| Live-DB guard ("운영 DB로 막아줘") | `protect NAME …` / `unprotect NAME …` (confirm before `unprotect`) |
| Remove ("이 DB 빼줘") | `remove NAME` (confirm first) |
| Check / Diagnose ("왜 안 돼?") | `check [NAME …] [--fix]` / `diagnose NAME … [--fix]` (see [details](references/details.md)) |
| After manual `connections.json` edit | `sync [--dry]` |
| Hub lifecycle | `start` / `stop` / `restart` (`http://127.0.0.1:<port>/status`) |

4. After `install`, `add`, `remove`, or `sync`, tell the user to restart open Claude/Codex/Antigravity sessions and refer to the connection as `mssql_<NAME>`.

## Rules

- Never print, log, or commit a password (`connections.json` stays in the runtime folder only).
- On a protected DB, calls without approval must match the [read-only allow-list](references/details.md#protected-db). Approval still requires a real root user message naming the DB, objects and any intended keys; the hub consumes a statement-specific approval within five minutes.
- Report hub protection as active only when `/status` reports the current policy version. SessionStart never stops a shared hub; restart it explicitly when other sessions can tolerate the interruption.
- Hooks and the hub are safeguards, not a substitute for read-only SQL credentials. Direct connections outside a recognized hook or the hub, and processes with access to the user's local policy files, are outside the hub's enforcement boundary.
- `NAME`: letters, digits, `_`. Keep existing user names (without `mssql_` prefix).
- Never hand-edit `mssql_*` entries in client configs; use `sync`. Rollback: restore `backup/` files and run `stop`.
