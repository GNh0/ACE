# ACE

A plugin for Claude Code, Codex and Google Antigravity that makes SQL Server procedures, WinForms/DevExpress screens and PowerBuilder migrations follow the user's own way of working. The agent reads layered skills; small standard-library scripts and hooks check what prose alone does not hold.

## Skills

| Skill | For |
| --- | --- |
| `work` | Every development task: work contract, task types, DB modes, precedence, evidence per claim, the final report, corrections |
| `sql` | Queries, SELECT SPs, SAVE SPs: layout, fixed rules, verification on a DB |
| `csharp` | WinForms/DevExpress screens, Designer, grids, reports, the screen ↔ SP contract table |
| `pb` | PBL source through the `ace` MCP `pb_*` tools, DataWindow analysis, migration to C# and SQL |
| `erp` | The in-house framework layer: base forms, save calls, numbering, keys, domain flows, per-project profile |
| `review`, `style`, `comply`, `dispatch`, `dbhub` | Fresh-eyes review; deriving rules from a baseline codebase; measuring rule compliance; sending pieces to other hosts; the shared DB hub |

For combinations see [work](skills/work/SKILL.md) and each skill description.

## Install and update

Use the `release` branch. Keep hosts on the same version: the brief selects skill text, not the worker host's installed, trusted hooks.

| Host | Install | Update |
| --- | --- | --- |
| Claude Code | `/plugin marketplace add GNh0/ACE`, `/plugin install ace@gnho-labs` (shell: `claude plugin marketplace add GNh0/ACE`, `claude plugin install ace@gnho-labs`) | [Update](CONTRIBUTING.md) |
| Codex | `codex plugin marketplace add GNh0/ACE`, then enable `ace@gnho-labs` in the plugin list | [Update](CONTRIBUTING.md) |
| Antigravity | From the plugin settings, or `agy plugin install <folder>`; check first with `agy plugin validate --json <folder>` | [Update](CONTRIBUTING.md) |

Codex caches ACE in `~/.codex/plugins/cache/gnho-labs/ace/<version>`. Codex asks once to trust a new or changed hook; until then hooks do not run there and only the skills' self-checks apply. Hooks need Python.

## Hooks

Turn all hooks off with `ACE_HOOK=off`. See [hook policy](AGENTS.md). Advisory hooks fail open; the DB guard denies unreadable tool events.

| Hook | Event | Does |
| --- | --- | --- |
| `ace_db_guard.py` | PreToolUse | Checks `mssql_*` MCP, `sqlcmd`, `osql` and `Invoke-Sqlcmd`. Reads pass; missing config protects nothing. Unreadable settings block non-reads before target matching. Ambiguous writes to potentially protected targets fail closed; see [approval and batch checks](skills/dbhub/references/details.md). Without a transcript Antigravity uses its own permission prompt |
| `ace_apply_gate.py` | PreToolUse | Blocks once per SP and turn on ALTER, CREATE OR ALTER or DROP without a recognized definition check or batch guard; compare [hashes](skills/sql/references/verify.md) independently |
| `ace_skill_gate.py` | PreToolUse | Blocks detected SQL, C# or PowerBuilder writes once per missing skill (`work` and language) per session; compaction resets the check |
| `ace_hints.py` | UserPromptSubmit, PostToolUse | May suggest corrections on a short follow-up after a successful edit or SQL call, including reads; hints at reconnecting a disconnected MSSQL tool |
| `ace_state.py` | SessionStart, PreCompact | Bootstraps precedence, language, direct DBs and [local corrections](skills/work/references/corrections.md). Points to recent state in `~/.claude/ace/state/`: requests and **attempted** edits and SP changes. Only Claude saves observed hashes when available. Antigravity saves at Stop. Verify outcomes |
| `ace_stop_check.py` | Stop, SubagentStop | Checks changed `.sql` and `.cs` by task type. Asks once about missing skills, references, report or execution evidence, or claimed edits without writes. Detects candidate runs, not the requested key, object or result. Notices only: review, `형제 파일:`, `배정:`, `작업 유형:`. Delegation can mask missing review; small logic and large format-only changes can go unnoticed. Minor code-behind edits (`small_change`, excluding shell, Designer, unknown size and caption edits) skip skill, document and report gates and work notices, not checkers |
| `dbhub.py ensure` | SessionStart | Starts a stopped installed hub or restarts it on a code update; never installs |

## DB hub quick start

Run `python -B skills/dbhub/scripts/dbhub.py install` to consolidate clients. See [commands](skills/dbhub/SKILL.md).

## Local files

Nothing below is in the repository or overwritten by updates.

| Path | Holds |
| --- | --- |
| `~/.claude/ace/config.json` | `protected_db`, `direct_db` (connection names) |
| `~/.claude/ace/lessons/<skill>.md` | [Local corrections](skills/work/references/corrections.md) |
| `~/.claude/ace/profile/` | [Project profile](skills/erp/references/profile.md) |
| `~/.claude/ace/dbhub/` | [DB hub runtime](skills/dbhub/SKILL.md) |
| `~/.claude/ace/state/`, `models.json`, `model-tiers.json`, `dispatch/` | Work state per folder; model tiers; dispatch logs and `ledger.jsonl` |
| `%TEMP%\ace-pb`, `%TEMP%\ace-dispatch` | PBL source cache; dispatch run folders |

## Developer notes

Layout: `skills/` (rules, references, checkers), `hooks/` (bootstrap, gates, Stop check, host adapters), `mcp/` (the read-only `ace` MCP server: `sql_outline`, `cs_outline`, `cs_field_usage`, `contract_diff`, `pb_list`, `pb_export`, `pb_object`, `pb_search`; each tool also runs as a CLI next to its skill), `comply/` (fixtures, runners, grading), `scripts/` (`check_public.py`, `doctor.py`). Development rules: [AGENTS.md](AGENTS.md).

Host adapters. The same hook logic reads each host's own record: Claude Code the session transcript (`hooks/hooks.json`); Codex the rollout file since the turn started (`hooks/codex-hooks.json`, no tool matcher because SQL and patches can run inside `exec`); Antigravity its `PostToolUse` events kept per conversation in `%TEMP%\ace-hook\` and judged at `Stop` (root `hooks.json`, `ace_antigravity.py`, `ace_ag_context.py`, `ace_ag_pretool.py`).

What the checkers prove:

| Script | Proves | Does not prove |
| --- | --- | --- |
| `skills/sql/scripts/check_sql.py` | Layout and prohibition rules that can be judged reliably, with failing lines and `ACE-CHECK: PASS/FAIL n/m`; `--original` marks pre-existing lines `[확인]`; `--caller trn\|plain\|unknown` sets who owns the transaction; profile items need the local `profile.json` | That the request was done or the SP runs; business comments, error severities and unrequested validation are judged |
| `skills/csharp/scripts/check_designer.py` | Designer members, sizes, naming, block lines, footer count; with `--original` moved or resized controls as `[확인]`; profile values from the local `designer.json` | Choices that need the screen (a grid's role, whether a move was asked) |
| `make_rollback_test.py`, `make_compare_test.py`, `mine_style.py`, `map_project.py`, `contract_diff.py` | Draft a rollback batch, an old-vs-new comparison, style counts, a project profile, contract rows | Nothing runs on a DB; `match` is static only |

[Dispatch](skills/dispatch/SKILL.md) runs two CLI pieces in parallel by default, disables MCP unless requested and cleans up CLI process trees. Orca gets a no-DB instruction when `needs_db` is false, not MCP isolation. Verify [Orca completion](skills/dispatch/references/runner.md) separately.

### Changing rules

| Evidence | Change |
| --- | --- |
| The agent misread a sufficient rule | [Record a correction](skills/work/references/corrections.md); do not rewrite the skill |
| The rule is absent, contradictory or routed wrongly | Change the one file that owns the rule |
| The output shape is wrong | Add a template with the required fields |
| A deterministic check missed a case | Add a fixture that fails before the fix, then fix the checker |

- One home per rule, in the layer it belongs to: a reference holds the full rule, examples and exceptions; `SKILL.md` holds the task order, each reference with its read condition, and at most a one-line link per never-break rule. Keep `SKILL.md` below 5,000 characters and each reference below 8 KB. Other files link or say nothing. Reply language and precedence live in `skills/work/SKILL.md`; the session bootstrap repeats them.
- Start each description with the situation for use and add `Not for`. Never quote user utterances as triggers, examples or evidence.
- Use short imperatives. Pair wanted and unwanted forms in `| Case | Write | Not | Enf |` tables.
- A new rule, or one that keeps being missed, gets a scenario in `comply/scenarios/`; a rule that fails under the neutral or competing prompt becomes a checker or hook item, or a shorter line.
- For a new domain, add `skills/erp/references/domain-<name>.md` with its first real rule and a read condition in the erp task table. For a new project or checker profile use [profile](skills/erp/references/profile.md) (`skills/erp/data/*.example.json`); without local profiles the checkers skip profile items.
- Install the [staged public-name check](AGENTS.md) as the clone's pre-commit hook yourself.

## Credits

The scope rules against unrequested helpers and leftovers restate ideas from [andrej-karpathy-skills](https://github.com/multica-ai/andrej-karpathy-skills). comply, the apply gate, style mining, the SP impact step, the reviewer, the compare batch, project mapping, the DB guard, hints and state save take ideas from [everything-claude-code](https://github.com/affaan-m/everything-claude-code) (MIT).
