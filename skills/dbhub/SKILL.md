---
name: dbhub
description: Manage the shared local MSSQL MCP hub (mssql_* connections) across Claude Code, Codex, and Antigravity. Use for registering, listing, editing, renaming, toggling, protecting, diagnosing, or syncing DB connections ("DB 등록할거야", "DB 목록 보여줘", "어떤 DB 붙어 있어?", "비번 바뀌었어", "이 DB 빼줘", "이름 바꿔줘", "운영 DB로 막아줘", "DB 연결 안 돼", "MCP가 느려", "새 PC에 DB MCP 세팅"). Not for writing SQL or SPs (use sql skill).
---

# ACE dbhub

One local hub (`127.0.0.1:<port>`, default 8765) serves `mssql_<NAME>` to Claude Code, Codex, and Antigravity, keeping ACE live-DB guard (`~/.claude/ace/config.json` `protected_db`) active across all three hosts.

Script: `python -B <ACE>/skills/dbhub/scripts/dbhub.py <command>`.
Runtime folder (never in the repo): `$ACE_DBHUB_DIR` or `~/.claude/ace/dbhub` (`connections.json`, `hub.log`, `backup` directory).

## Steps

Read [lessons](references/lessons.md) and the local `dbhub.md` record; for registration, rename or a disputed role check [database identity](references/details.md#identifying-a-database).

1. Run `status`.
2. If not installed or legacy per-client entries remain: run `install` first (tell the user in one line: `"허브 구조가 아니라 먼저 구축한다"`). Needs Node.js 20+ and npm; migrates Claude/Codex/Antigravity configs into `connections.json`, rewrites clients to hub URLs, and registers Windows logon task `ace-dbhub` (skip with `--no-autostart`; import with `--from <connections.json>`).
3. Run the matching command:

| Request | Command |
| --- | --- |
| Register DB ("등록할거야") | Ask how and the role in one question per [registering](references/details.md#registering-a-db), then `add`, and `protect <NAME>` / `direct <NAME>` per the answer |
| List ("뭐 붙어 있어?") | `list` (enabled, protected or direct, server/DB, user, options; no passwords) |
| Edit ("비번 바뀌었어", "주소 바뀜") | `set NAME` (`--password-prompt` / `--server` / `--port` / `--database` / `--user` / `--encrypt on\|off` / `--trust-cert on\|off` / `--legacy-tls on\|off`) |
| Rename ("이름 바꿔줘") | `rename OLD NEW` (updates `protected_db` and `direct_db`; note Codex old-name approvals drop) |
| Toggle ("잠깐 빼줘/다시 넣어") | `disable NAME …` / `enable NAME …` |
| Live-DB guard ("운영 DB로 막아줘") | `protect NAME …` / `unprotect NAME …` (confirm before `unprotect`) |
| Dev DB applied directly in every chat ("여긴 본DB에 바로 해도 돼", "개발 DB라 바로 넣어") | `direct NAME …` / `undirect NAME …` (refused for a protected DB; `protect` clears it; suggest `undirect` or `protect` when the project goes live) |
| Remove ("이 DB 빼줘") | `remove NAME` (confirm first) |
| Check / Diagnose ("왜 안 돼?") | `check [NAME …] [--fix]` / `diagnose NAME … [--fix]` (see [details](references/details.md)) |
| After manual `connections.json` edit | `sync [--dry]` |
| Hub lifecycle | `start` / `stop` / `restart` (`http://127.0.0.1:<port>/status`) |

4. After `install`, `add`, `remove`, or `sync`, tell the user to restart open Claude/Codex/Antigravity sessions and refer to the connection as `mssql_<NAME>` (the tool name); an apply question names the connection (`<NAME>에 적용할까요?`).

## Rules

- Never print, log, or commit a password (`connections.json` stays in the runtime folder only).
- `NAME`: letters, digits, `_`. Keep existing user names (without `mssql_` prefix).
- On a protected DB only reads run directly; a write follows [protected DB](references/details.md#protected-db) (ask "<connection>에 적용할까요?" once, run when the answer agrees).
- Adding a connection: ask how (from the program's own settings, or values the user gives you) and its role (live: protect / dev with no test copy: direct / neither), in one question; set a role only on the user's answer ([registering](references/details.md#registering-a-db)).
- When the user says in chat that a DB may always be applied directly, run `direct NAME` so other chats and hosts know it too, and tell them in one line.
- Never hand-edit `mssql_*` entries in client configs; use `sync`. Rollback: restore files from `backup` and run `stop`.
