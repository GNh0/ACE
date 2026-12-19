# Dispatch plan and Orca transport

Use exactly one of `prompt` or `prompt_file`, and omit `model`, `effort`, `resume` and `skills` unless required (`resume` is CLI-only):

```json
{"task": "check-call", "decisions": "Review argument order only; do not edit",
 "cwd": "C:/work/folder", "allow_self": false,
 "pieces": [{"id": "a", "host": "codex", "tier": 1, "kind": "review",
   "dir": "C:/work/folder", "via": "cli", "read_only": true, "needs_db": false,
   "prompt": "Compare src/A.cs with sql/A.sql using work, review, csharp and sql. Report mismatches with file:line evidence.",
   "timeout": 1800, "host_fixed": false}]}
```
- Replace paths and host (`codex`, `claude`, `agy`). For edits set `read_only` false and supply `files` (e.g. `["src/A.cs", "sql/*.sql"]`). Optional `effort`: `low`, `medium`, `high`, `xhigh`.
- Always fill `decisions`: the worker never sees this conversation. A new brief gets it in a context block with the orchestrator's memory paths, the ACE state of `cwd` (cut at 3,000 characters: check nothing needed was cut), the transcript path and this ACE folder. A `resume` gets no context block: give new decisions in its prompt.
- `dir` is the real project folder, never a temp copy.
- Follow up a CLI piece with `"resume": "<session_id>"` from its `result.json`; reopen it yourself with `codex resume <id> -C <dir>` or `claude --resume <id>`.
- Supply [base/worker.md](../base/worker.md) as base instructions for `codex exec` (replace defaults), appended to the default system prompt for `claude -p`, or at the top of an Orca brief. Use signed-in subscriptions; CLI workers strip inherited API keys. Read-only Claude CLI allows Read, Glob and Grep, plus registered DB tools if needed; plan shell checks on the orchestrator.
- Options: `usage --host <hosts>` narrows the hosts; `run --parallel N` sets CLI parallelism; `whoami` reads the environment (`ACE_DISPATCH_SELF` overrides).

## Via Orca (`"via": "orca"`)
Orca = the desktop app that runs agent chats. Needs a session started by Orca and `dir` equal to the current Orca workspace. Antigravity always runs this way, never headless `agy -p`; Codex and Claude editing pieces may. `run` prints each piece's command and the order of steps; follow it.
- Orca cannot enforce read-only: a `read_only` Orca piece whose `dir` is the same as, a parent or a child of an editing piece's is refused; run it in a separate plan after the editing pieces and check `git status` when it ends.
- Antigravity: `dispatch.py orca-launch <out> <id>` (never by hand; `--again` relaunches). Done = `orca agent read <session> --json` shows `state == "done"` with a non-empty final answer; no state is unknown, not done. Save the reply to `<report>`, then `dispatch.py collect <out> <id> --final-file <report> --session-json <read.json>` (or `--verify-orca`). Follow up: `orca orchestration send --to orca_session_id:<id>`.
- Codex, Claude: start all printed `orca orchestration worker-start` commands in one shell command (Orca's own `orchestration` skill), end the turn, wait for `worker_done` with a non-empty report, then `dispatch.py collect <out> <id> --final-file <report> --dispatch <dispatch_id>`.
- A worker that failed: `dispatch.py collect <out> <id> --final-file <existing-report> --failed <reason>`.

Results per piece are in `<out>/<id>/` (`prompt.md`, `final.md`, `diff.patch`, `result.json`, CLI `raw.jsonl`); see `<out>/summary.md` and `<out>/log.md`. The run log is copied to `~/.claude/ace/dispatch/`; past pieces: `dispatch.py ledger`.
