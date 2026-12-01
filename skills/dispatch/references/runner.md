# Dispatch runner, billing, and Orca transport

Read this only when setting `plan.json` fields (`billing`, `via`, `resume`), configuring credentials/vaults, or launching `via: orca` pieces.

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
      "billing": "auto|credit|sub",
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

## Billing

- **Claude (`cli`)**: `"auto"` (default) bills the organization's API credit ([credit](../../credit/SKILL.md)) while usable, keeping the orchestrator's subscription free; `"credit"` fails validation if unavailable; `"sub"` forces subscription. Low credit marks exhaustion (24 h) and re-runs an unchanged `auto` piece on subscription.
- **Codex (`cli`)**: `"credit"` decrypts `openai_vault` from `~/.claude/ace/credit.json` (DPAPI) into `CODEX_API_KEY` for that process only (ChatGPT login untouched). `"auto"` (default) uses API first unless the weekly subscription window resets within 48 h with > 40% remaining. `insufficient_quota` marks exhaustion (24 h) and re-runs an unchanged `auto` piece on subscription. Report shows `OpenAI API` only when API token usage is recorded (`과금 미확인` otherwise).
- **Antigravity (`orca`)** and any `via: orca` worker: runs on the signed-in Orca account (`sub`).
- **Dry-run** shows the planned route (`크레딧`, `OpenAI API`, `구독`, `구독(크레딧 소진)`); the report's billing column needs recorded evidence.

Trailing `처리:` line of the report, grounded on **actual billing evidence** (`cost_usd` or recorded API token usage), never the route string alone:
- Recorded Claude credit `cost_usd` (including `credit_attempt_usd`) → `처리: 크레딧 $<sum>`; recorded Codex OpenAI API token usage → `처리: OpenAI API` (or both).
- Claude piece routed to the subscription because credit was already marked exhausted (no credit call) → `처리: 구독(크레딧 소진)`.
- A credit/API call actually attempted with no recorded `cost_usd` or API token usage → `처리: 과금 미확인`.
- Pure subscription runs (no credit/API attempt, no exhaustion fallback) → no `처리:` line.

## Via Orca (`"via": "orca"`)

Requires an Orca-started session (`ORCA_CLI_COMMAND` or `ORCA_TERMINAL_HANDLE` set) and `dir` matching the current Orca workspace.
- **MCP servers (`needs_db: false`)**: CLI workers disable MCP servers (`--strict-mcp-config --mcp-config {"mcpServers":{}}` / `-c mcp_servers={}`). Orca cannot switch MCP servers off per launch, so `dispatch.py` writes an explicit instruction into the brief forbidding DB/MSSQL MCP tool calls whenever `needs_db` is false.
- **Read-only overlap**: Orca cannot enforce read-only at the sandbox level. Never put a `read_only: true` Orca piece in a `dir` that is the same folder, a parent, or a child of any editing piece's `dir` in one plan (`validate` refuses that plan shape); run read-only Orca pieces in a separate plan after editing pieces finish so the before-snapshot baseline is clean.
- **Antigravity (`host: agy`)**: `via: orca` is the default and only allowed transport (`via: cli` is refused). `dispatch.py run` writes `prompt.md`, saves a before-snapshot, and prints `dispatch.py orca-launch <out> <id>` (never passes `--prompt` through PowerShell `Get-Content` or shell expansion). `orca-launch` invokes `orca agent launch --environment local --worktree current --agent antigravity --surface chat ... --prompt <raw> --json` directly via subprocess argv (refusing prompts that exceed the Windows command-line limit because `orca agent launch` has no file/stdin prompt flag, and reusing an existing successful launch record unless `--again`), verifies `outcome.kind == "structured"` (not a terminal fallback) and prompt delivery (`prompt.outcome == "journaled"`), and records the session handle in `launch.json` and `pending.json`. Before `collect`, check `orca agent list --json` / `orca agent read <orca_session_id> --json` to confirm `state == "done"` (a missing state means unknown, never done) with a non-empty final assistant answer, check `git status` if `read_only: true`, save the reply to `<report>`, and run `dispatch.py collect <out> <id> --final-file <report> --session-json <read.json>` (or `--verify-orca`; `collect` requires the piece's launch record, a matching `done` session id read with UTF-8 BOM support, and a non-empty report — missing or mismatched records exit 2). Follow up with `orca orchestration send --to orca_session_id:<id>`.
- **Codex / subscription Claude editing pieces**: prints `orca orchestration worker-start ... --spec-file ...`. Load the `orchestration` skill, start workers in one shell command, end turn, wait for `worker_done` with a non-empty report, and run `dispatch.py collect <out> <id> --final-file <report> --dispatch <dispatch_id>`.
- Artifacts per piece (`<out>/<id>/`): `prompt.md`, `launch.json` (for `agy`), `raw.jsonl`, `final.md`, `diff.patch`, `result.json`, plus run `summary.md`, `~/.claude/ace/dispatch/<yyyymmdd-hhmm>-<task>.md`, and `ledger.jsonl`.
