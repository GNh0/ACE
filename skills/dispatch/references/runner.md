# Dispatch plan and Orca transport

All fields, for reference; use exactly one of `prompt` or `prompt_file`, and omit `model`, `effort`, `resume` and `skills` unless required (`resume` is CLI-only):

```json
{"task": "short-name", "decisions": "what the user and you decided: names, rules, what not to touch",
 "cwd": "C:/work/folder", "allow_self": false,
 "pieces": [{"id": "a", "host": "codex|claude|agy", "tier": 2, "kind": "feature|edit|review|lookup",
   "model": "(optional)", "effort": "low|medium|high|xhigh", "dir": "C:/work/folder",
   "files": ["src/A.cs", "sql/*.sql"], "read_only": false, "needs_db": false, "timeout": 1800,
   "prompt": "...", "prompt_file": "piece-a.md", "resume": "<session-id>", "via": "cli|orca",
   "skills": ["imagegen"], "host_fixed": false}]}
```
- Always fill `decisions`: the worker never sees this conversation. A new brief gets it in a context block with the orchestrator's memory paths, the ACE state of `cwd` (cut at 3,000 characters: check nothing needed was cut), the transcript path and this ACE folder. A `resume` gets no context block: give new decisions in its prompt.
- `dir` is the real project folder, never a temp copy.
- Follow up a CLI piece with `"resume": "<session_id>"` from its `result.json`; reopen it yourself with `codex resume <id> -C <dir>` or `claude --resume <id>`.
- Every worker gets [base/worker.md](../base/worker.md): as Codex's base instructions (replacing Codex's defaults; tools and sandbox stay), appended to Claude's default system prompt (never replacing it), and at the top of an Orca brief. Pieces run on each host's signed-in subscription, never on an API key.
- Options: `usage --host <hosts>` narrows the hosts; `run --parallel N` (default 2); `whoami` reads the environment (`ACE_DISPATCH_SELF` overrides).

## Via Orca (`"via": "orca"`)
Orca = the desktop app that runs agent chats. Needs a session started by Orca and `dir` equal to the current Orca workspace. Antigravity always runs this way, never headless `agy -p`; Codex and Claude editing pieces may. `run` prints each piece's command and the order of steps; follow it.
- Orca cannot enforce read-only: a `read_only` Orca piece whose `dir` is the same as, a parent or a child of an editing piece's is refused; run it in a separate plan after the editing pieces and check `git status` when it ends.
- Antigravity: `dispatch.py orca-launch <out> <id>` (never by hand; `--again` relaunches). Done = `orca agent read <session> --json` shows `state == "done"` with a non-empty final answer; no state is unknown, not done. Save the reply to `<report>`, then `dispatch.py collect <out> <id> --final-file <report> --session-json <read.json>` (or `--verify-orca`). Follow up: `orca orchestration send --to orca_session_id:<id>`.
- Codex, Claude: start all printed `orca orchestration worker-start` commands in one shell command (Orca's own `orchestration` skill), end the turn, wait for `worker_done` with a non-empty report, then `dispatch.py collect <out> <id> --final-file <report> --dispatch <dispatch_id>`.
- A worker that failed: `dispatch.py collect <out> <id> --final-file <existing-report> --failed <reason>`.

Results per piece are in `<out>/<id>/` (`final.md`, `diff.patch`, `result.json`); the run log is copied to `~/.claude/ace/dispatch/`; past pieces: `dispatch.py ledger`.
