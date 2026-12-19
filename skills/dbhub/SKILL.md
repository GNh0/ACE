---
name: dbhub
description: Use to manage the DB connections of the shared local MSSQL MCP hub (`mssql_*`) for Claude Code, Codex and Antigravity - register, list, edit, rename, switch on or off, protect, mark direct, remove, diagnose a failing or slow connection, sync, or set the hub up on a new PC. Not for writing SQL or SPs (sql).
---

# ACE dbhub

One local hub (`127.0.0.1:<port>`, default 8765) serves `mssql_<NAME>` to all three hosts.
Script: `python -B <ACE>/skills/dbhub/scripts/dbhub.py <command>`. Runtime folder, never in a repository: `$ACE_DBHUB_DIR` or `~/.claude/ace/dbhub` (`connections.json`, `hub.log`, `backup/`).

1. Run `status`. For registration, settle the choices below first. Install or change the hub only within authorized setup scope.
2. Not installed, or per-client entries remain: tell the user in one line that the hub is set up first, then `install` (needs Node.js 20+ and npm; `--no-autostart` skips the logon task `ace-dbhub`; `--from <connections.json>` imports).
3. Run the command for what the user wants:

| Wanted | Command |
| --- | --- |
| A DB registered | [Registration](references/details.md) |
| Connections listed | `list` (no passwords) |
| Password, address or option changed | `set NAME` `--password-prompt` / `--server` / `--port` / `--database` / `--user` / `--encrypt on\|off` / `--trust-cert on\|off` / `--legacy-tls on\|off` |
| Renamed | `rename OLD NEW` (keeps its protected or direct role; say that Codex approvals under the old name drop) |
| Off for a while, back on | `disable NAME …` / `enable NAME …` |
| A live DB guarded | `protect NAME …`; `unprotect NAME …` only after confirming |
| A dev DB marked direct across chats | `direct NAME …` / `undirect NAME …`; suggest `undirect` or `protect` when the project goes live |
| Removed | `remove NAME`, after confirming |
| A failing connection explained | `check [NAME …] [--fix]`, `diagnose NAME … [--fix]` ([details](references/details.md)) |
| A hand-edited `connections.json` applied | `sync [--dry]` |
| Hub started or stopped | `start` / `stop` / `restart` (`http://127.0.0.1:<port>/status`) |

4. After any command changing client entries, name the open clients to restart (Claude, Codex, Antigravity). Call a connection by its tool name `mssql_<NAME>`.

- Never print, log or commit a password; `connections.json` stays in the runtime folder.
- `NAME`: letters, digits, `_`, no `mssql_` prefix. Keep the names the user already has.
- Before registering or renaming, or when a role is disputed: database identity in [details](references/details.md). Before a write on a protected DB: the protected-DB rule there.
- Record an authorized standing choice with `direct NAME` and report it in one line. Recheck direct status after replacement, retargeting (server, port or database), protection or removal: these clear it.
- Never hand-edit `mssql_*` entries in client configs; use `sync`. Roll back by restoring the files from `backup/` and running `stop`.
