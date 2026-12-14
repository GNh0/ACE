# Dispatch runner and Orca transport

Read this only when setting `plan.json` fields (`via`, `resume`) or launching `via: orca` pieces.

## `plan.json` schema

```json
{
  "task": "short-name",
  "decisions": "user/orchestrator decisions, names, rules, what not to touch",
  "cwd": "C:/work/folder",
  "allow_self": false,
  "pieces": [
    {
      "id": "a",
      "host": "codex|claude|agy",
      "tier": 2,
      "kind": "feature|edit|review|lookup (optional; ledger and models --stats group by it)",
      "model": "(optional; filled from ~/.claude/ace/models.json or SKILL defaults for host+tier)",
      "effort": "low|medium|high|xhigh",
      "dir": "C:/work/folder",
      "files": ["src/A.cs", ".claude-plugin/plugin.json"],
      "read_only": false,
      "needs_db": false,
      "timeout": 1800,
      "prompt": "..." ,
      "prompt_file": "piece-a.md",
      "resume": "<session-id>",
      "via": "cli|orca",
      "skills": ["imagegen"]
    }
  ]
}
```

- Always fill `decisions`: the worker never sees this conversation.
- New briefs receive an automatic **context block**: `decisions`, orchestrator memory paths (`~/.claude/projects/<key>/memory/MEMORY.md` or `~/.codex/memories/memory_summary.md` + `AGENTS.md`), inlined ACE state of `cwd` (≤ 3000 chars), orchestrator transcript path (search only), and this `<ACE>` folder path.
- Set `dir` to the actual project folder (never a temp copy).

## Base instructions and follow-ups

- **Codex (`cli`)**: runs with `model_instructions_file = base/codex.md` (replaces Codex defaults; tools/sandbox stay Codex's).
- **Claude (`cli`)**: keeps default prompt plus `--append-system-prompt base/claude-append.md` (never `--system-prompt`).
- **Follow-ups (`cli`)**: set `"resume": "<session_id>"` from `result.json` (`codex exec resume`, `claude --resume`); the context block is omitted.

## Accounts

Every piece runs on its host's signed-in CLI account: `claude -p` and `codex exec` on the subscription the CLI is logged in with, Antigravity and any `via: orca` worker on the signed-in Orca account. Worker environments drop `CODEX_API_KEY`, `OPENAI_API_KEY` and `ANTHROPIC_API_KEY`, so no piece is billed to an API key. A `billing` field in an older plan is ignored.

## Via Orca (`"via": "orca"`)

Requires an Orca-started session (`ORCA_CLI_COMMAND` or `ORCA_TERMINAL_HANDLE` set) and `dir` matching the current Orca workspace.
- **MCP servers (`needs_db: false`)**: CLI workers disable MCP servers (`--strict-mcp-config --mcp-config {"mcpServers":{}}` / `-c mcp_servers={}`). Orca cannot switch MCP servers off per launch, so `dispatch.py` writes an explicit instruction into the brief forbidding DB/MSSQL MCP tool calls whenever `needs_db` is false.
- **Read-only overlap**: Orca cannot enforce read-only at the sandbox level. Never put a `read_only: true` Orca piece in a `dir` that is the same folder, a parent, or a child of any editing piece's `dir` in one plan (`validate` refuses that plan shape); run read-only Orca pieces in a separate plan after editing pieces finish so the before-snapshot baseline is clean.
- **Antigravity (`host: agy`)**: `via: orca` is the default and only allowed transport (`via: cli` is refused). `dispatch.py run` writes `prompt.md`, saves a before-snapshot, and prints `dispatch.py orca-launch <out> <id>` (never passes `--prompt` through PowerShell `Get-Content` or shell expansion). `orca-launch` invokes `orca agent launch --environment local --worktree current --agent antigravity --surface chat ... --prompt <raw> --json` directly via subprocess argv (refusing prompts that exceed the Windows command-line limit because `orca agent launch` has no file/stdin prompt flag, and reusing an existing successful launch record unless `--again`), verifies `outcome.kind == "structured"` (not a terminal fallback) and prompt delivery (`prompt.outcome == "journaled"`), and records the session handle in `launch.json` and `pending.json`. Before `collect`, check `orca agent list --json` / `orca agent read <orca_session_id> --json` to confirm `state == "done"` (a missing state means unknown, never done) with a non-empty final assistant answer, check `git status` if `read_only: true`, save the reply to `<report>`, and run `dispatch.py collect <out> <id> --final-file <report> --session-json <read.json>` (or `--verify-orca`; `collect` requires the piece's launch record, a matching `done` session id read with UTF-8 BOM support, and a non-empty report — missing or mismatched records exit 2). Follow up with `orca orchestration send --to orca_session_id:<id>`.
- **Codex / subscription Claude editing pieces**: prints `orca orchestration worker-start ... --spec-file ...`. Load the `orchestration` skill, start workers in one shell command, end turn, wait for `worker_done` with a non-empty report, and run `dispatch.py collect <out> <id> --final-file <report> --dispatch <dispatch_id>`.
- Artifacts per piece (`<out>/<id>/`): `prompt.md`, `launch.json` (for `agy`), `raw.jsonl`, `final.md`, `diff.patch`, `result.json`, plus run `summary.md`, `~/.claude/ace/dispatch/<yyyymmdd-hhmm>-<task>.md`, and `ledger.jsonl`.
