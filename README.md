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

| Task | Skills loaded |
| --- | --- |
| SQL layout only | work, sql |
| Change a SAVE SP in a framework project | work, sql, erp |
| New framework screen with its SPs | work, then per object csharp + erp or sql + erp |
| C# screen outside the framework | work, csharp |
| PowerBuilder analysis or migration | work, pb (plus csharp, sql for the target code) |

`erp` applies when the target project is a framework project named in the local profile, and never to format-only SQL. Each `SKILL.md` names the references to open and when; rules live in one file each. The user's corrections are kept locally and shown to the agent at every session start.

## Install and update

Hosts cache a plugin by version, so every release bumps the version in all four manifests ([CONTRIBUTING.md](CONTRIBUTING.md)); releases are on the `release` branch. Keep the three hosts on the same version.

| Host | Install | Update |
| --- | --- | --- |
| Claude Code | `/plugin marketplace add GNh0/ACE`, `/plugin install ace@gnho-labs` (shell: `claude plugin marketplace add GNh0/ACE`, `claude plugin install ace@gnho-labs`) | `claude plugin marketplace update gnho-labs`, then `claude plugin update ace@gnho-labs` |
| Codex | `codex plugin marketplace add GNh0/ACE`, then enable `ace@gnho-labs` in the plugin list | `codex plugin marketplace upgrade gnho-labs` |
| Antigravity | From the plugin settings, or `agy plugin install <folder>`; check first with `agy plugin validate --json <folder>` | Install the new version |

Codex asks once to trust a new or changed hook; until then hooks do not run there and only the skills' self-checks apply. Hooks need Python.

## Hooks

Turn all of them off with `ACE_HOOK=off`. They read facts (files, SQL, tool results, the agent's contract lines), never the user's wording, and a hook error never blocks work.

| Hook | Event | Does |
| --- | --- | --- |
| `ace_db_guard.py` | PreToolUse | On connections in `protected_db` (`mssql_*` MCP calls, `sqlcmd`, `osql`, `Invoke-Sqlcmd`): reads pass; a write passes only after the agent asked whether to apply to that connection and the user answered; `UPDATE`/`DELETE` without `WHERE` is refused. Fails closed on parse or config errors for protected targets only; no config means nothing is protected. On Antigravity without a transcript the write goes to the host's own permission prompt |
| `ace_apply_gate.py` | PreToolUse | Stops the first ALTER or DROP of an SP in a turn until its definition hash was read |
| `ace_skill_gate.py` | PreToolUse | Stops the first SQL, C# or PowerBuilder change of a session until `work` and the language skill are loaded; once per session and skill |
| `ace_hints.py` | UserPromptSubmit, PostToolUse | A short reply right after a turn that changed files or data gets a one-line reminder of the correction steps; an MSSQL tool with no connection gets "connect first" |
| `ace_state.py` | SessionStart, PreCompact | Session bootstrap: precedence, reply language, direct DBs, the user's corrections. Saves requests, written files, applied SPs and hashes to `~/.claude/ace/state/` before compaction and points the next session to it |
| `ace_stop_check.py` | Stop, SubagentStop | Runs the checkers on changed `.sql` and `.cs` by task type, and asks once for missing execution evidence, a missing per-instruction report, a "changed" claim with no write, or missing skills (a minor code-behind edit is exempt from the skill check only). Notices, never blocks: no review, no `형제 파일:`, no `배정:`, no `작업 유형:` |
| `dbhub.py ensure` | SessionStart | Starts an installed DB hub that is down; never installs |

## DB hub quick start

`python -B skills/dbhub/scripts/dbhub.py install` moves the `mssql` connections of all three hosts into one local hub (`127.0.0.1:8765`), so a dozen connections no longer start a process each per session. Then `add NAME …` registers a DB (password by `--password-prompt` or stdin, never on the command line), `protect NAME` guards a live DB, `direct NAME` marks a dev DB with no test copy (work to be run there is applied without asking; text-only requests stay text only), `list`, `check --fix` and `diagnose NAME` show and repair. Ask the agent; the `dbhub` skill does the rest.

## Local files

Nothing below is in the repository or overwritten by updates.

| Path | Holds |
| --- | --- |
| `~/.claude/ace/config.json` | `protected_db`, `direct_db` (connection names) |
| `~/.claude/ace/lessons/<skill>.md` | The user's corrections, one line each (`ACE_LESSONS_DIR` overrides) |
| `~/.claude/ace/profile/` | Real framework and project names: `profile.md`, `profile.json`, `designer.json`, `projects/<PROJECT>.md` |
| `~/.claude/ace/dbhub/` | `connections.json` (the only place passwords live), `hub.log`, `backup/` (`ACE_DBHUB_DIR` overrides) |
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

Dispatch (`skills/dispatch/scripts/dispatch.py`): `usage` (remaining usage per host, no model turn), `skills`, `models [--refresh \| --map … \| --stats]`, `whoami`, `run plan.json [--dry-run]` (validates, runs CLI pieces two at a time, prepares Orca pieces), `orca-launch`, `collect`, `review`, `ledger`. Codex pieces run with `codex exec`, Claude pieces with `claude -p`, Antigravity only as an Orca chat. Every worker gets `skills/dispatch/base/worker.md`, runs on the host's signed-in subscription with API keys removed and DB MCP servers off unless the piece needs a DB, and is killed with its process tree when it ends. A run folder holds per piece `prompt.md`, `raw.jsonl`, `final.md`, `diff.patch`, `result.json`, plus `summary.md` and `log.md`.

### Changing rules

| Evidence | Change |
| --- | --- |
| The agent misread a sufficient rule | Record a correction (`skills/work/references/corrections.md`); do not rewrite the skill |
| The rule is absent, contradictory or routed wrongly | Change the one file that owns the rule |
| The output shape is wrong | Add a template with the required fields |
| A deterministic check missed a case | Add a fixture that fails before the fix, then fix the checker |

- One home per rule, in the layer it belongs to: a reference holds the full rule, examples and exceptions; `SKILL.md` holds the task order, each reference with its read condition, and at most a one-line link per never-break rule. Other files link or say nothing. Reply language and precedence live in `skills/work/SKILL.md`; the session bootstrap repeats them.
- A description says when to use the skill and what it is not for, by situation. Nothing keys on the user's wording: no quoted user phrases as triggers or examples. Korean only in what the agent writes for the user; invented names only.
- Short imperative English; rule tables show the wanted and unwanted form side by side.
- A new rule, or one that keeps being missed, gets a scenario in `comply/scenarios/`; a rule that fails under the neutral or competing prompt becomes a checker or hook item, or a shorter line.
- Checker profile items read the local `profile.json` and `designer.json` (formats: `skills/erp/data/*.example.json`) and are skipped without them. A new domain gets `skills/erp/references/domain-<name>.md` with its first real rule; a new framework project a local `projects/<PROJECT>.md`.
- `python -B scripts/check_public.py --staged` refuses the real names of the local profile; install it as the clone's pre-commit hook yourself.

## Credits

The scope rules against unrequested helpers and leftovers restate ideas from [andrej-karpathy-skills](https://github.com/multica-ai/andrej-karpathy-skills). comply, the apply gate, style mining, the SP impact step, the reviewer, the compare batch, project mapping, the DB guard, hints and state save take ideas from [everything-claude-code](https://github.com/affaan-m/everything-claude-code) (MIT).
