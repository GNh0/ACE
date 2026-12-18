# ACE

A plugin for Claude Code, Codex and Google Antigravity that makes SQL Server procedures, WinForms/DevExpress screens and PowerBuilder migrations follow the user's own way of working.

## Layers

Rules are split by level so that a task loads only the layers that apply and every rule has one obvious home:

```
work      language-independent work method (work contract, task types, evidence per claim, per-instruction report, Compound)
  │
sql       SQL Server language layer          csharp    C# + WinForms/DevExpress platform layer      pb   PowerBuilder analysis/migration
  │                                             │
  └──────────────┬──────────────────────────────┘
erp      business-system layer: framework roles (base form, controls, save call, numbering, closing, keys) mapped per project
  ├─ profile   references/profile.md (roles; example names are made up)
  ├─ domain    references/domain-erp.md (MES / smart factory files added when real rules exist)
  └─ local     ~/.claude/ace/profile/ (real names: profile.md, profile.json, designer.json, projects/<PROJECT>.md; never committed)
```

A lower layer only adds; it links to the rule above instead of repeating it. Rules that hold for every language (Korean replies, lessons, scope, "keep behavior", rule conflicts, LINQ/builds, finish, cleanup, Compound) live only in `work`. Any project can use `erp`: the rules name roles, and a new project maps them to its own names first (`references/profile.md`, then a small `projects/<PROJECT>.md`). Framework-specific checker items fire only when the code uses the profile's names.

| Skill | For |
| --- | --- |
| `work` | Every development task: the work contract before the first edit (instructions in the user's words, task type, what must not change, sibling file), intent ("~문 줘" = text only, short protests = fix the last result), one iron law with its excuse table, evidence per claim, the per-instruction finish report, feature-level requests, reference vs target, `_BAK` backups, work files, Compound procedure |
| `sql` | Writing, cleaning up and reviewing queries, SELECT SPs and SAVE SPs |
| `csharp` | WinForms/DevExpress screens, Designer, grids, reports, the generic screen ↔ SP contract table |
| `pb` | PBL source via the `ace` MCP server (`pb_*` tools), DataWindow analysis, migration to C#/SQL |
| `erp` | Business-system screens and SPs (ERP, MES, smart factory): framework roles and the per-project profile, screen ↔ SP contract rows, rollback-test XML, domain flows, project facts |

## Which skills load

| Task | Skills (SKILL.md, then the references their task table names) |
| --- | --- |
| SQL cleanup (format only), framework project or not | work, sql (style, style-insert) — no erp |
| Change a framework SAVE SP | work, sql (save, save-edit), erp (save-call; common-sp for numbering) |
| New framework list + detail screen with SP (feature-level) | work (feature), then per object: csharp + erp (screen-skeleton, controls, grid), sql + erp (sp-skeleton / sp-save) |
| Add a grid column | work, csharp (grid), erp if framework-based |
| PB screen analysis | work, pb (orca, verify) |
| Non-framework C# WinForms task | work, csharp |

Every skill has the same shape:

- `SKILL.md`: what to do first, the task table of references, always-keep rules, the self-check. Kept under 5,000 characters so it is read whole; open only the references the table names, one per read (a combined dump gets truncated).
- `references/`: the full rules and example code, split by task (each under 8 KB).
- `references/verify*.md`: **verification (EDD)** — how to build the evidence for the final scenario table.
  - `sql`: run when possible. On a dev DB, SELECTs compare the old and new query with the same arguments; SAVEs run new/round-trip/mixed edit/failed validation/delete inside a transaction and roll everything back. Protected or unknown DB: no test run; write `실행 검증: 하지 않음 - <이유>`.
  - `csharp`: compare screen calls with the SP contract (arguments, mode values, serialized table name, row states, result order, FieldName) with file and line numbers; framework strings in `erp/references/contract.md`.
  - `pb`: a source (PB) ↔ result mapping list with file:line on both sides.
- `references/lessons.md` in each skill and the one procedure `skills/work/references/compound.md`: **corrections (Compound)** in two steps.
  - Local record: on a correction the model writes to `~/.claude/ace/lessons/<skill>.md` (the layer that owns the rule) without asking. The same file is used on every host; plugin updates don't erase it.
  - Promotion: when the user says "교정 기록 정리해줘", local entries move into the owning skill's `lessons.md`, settled rules go to their reference, and a new version is released.
  - Lessons whose rule a checker enforces are marked `(c)`: `lessons.md` keeps a one-line link, the body lives in `references/lessons-checked.md`, opened only when that check fails or during promotion.

The main agent reads the skills, does the work and runs the self-check (only the optional fresh-eyes review uses the read-only `ace-reviewer` agent). Some rules are not kept from documents alone (models differ in how well they follow layout and prohibition rules, and filled tables with static guesses instead of runs). **When a rule exists but is not followed, it becomes a mechanical check instead of more prose.** So there are small scripts and hooks:

| File | Does | Does not |
| --- | --- | --- |
| `skills/sql/scripts/check_sql.py` | Checks the layout and prohibition rules that can be judged reliably (transactions, lock hints, 120 chars, INSERT grid, uppercase, one SELECT column per line, `DBO.` on tables and write targets, `CONCAT(`, `N'…'`, CTE/`#temp`, table variables in a SELECT SP, INNER JOINs to the profile's master tables …; with `--original`, lines already in the original show as `[확인]`) and prints failing line numbers and `ACE-CHECK: PASS/FAIL n/m`. A PASS proves layout only, never that the request was done. Profile-driven items read the local `profile.json` (`number_table`, `numbering_sp`, `master_table_regex`/`master_tables`, `save_calls`) and are skipped without it; `--caller trn|plain|unknown` (or a save-call name mapped in `save_calls`) sets who owns the transaction | Business comments, `RAISERROR` severity (`16, 1`, closing `16, 9`), unrequested validation, EDIT handling — judgement calls stay in SKILL.md |
| `skills/sql/scripts/make_rollback_test.py` | Drafts a rollback test batch from the SP definition (arguments, XML path, `WITH` columns, WORKTYPE, target tables) | Never runs it; source data and keys stay `-- TODO:` |
| `skills/csharp/scripts/check_designer.py` | `*.Designer.cs`: phantom members on the profile's own control types (fails when the name is in no other `.cs` of the target solution and not in the original; `[확인]` when the solution cannot be scanned), label alignment, default sizes and "shrunk to one width", overlap, height 25, prefixes and default names, `grd/gvw/col` naming, required block lines, column appearance, `rpsSpin`/`rpscbo` on numeric/code columns, footer count (missing: `[실패]` when a same-role sibling grid has one, else `[확인]`, ignored for statistics/aggregate grids; an added count must sit on the first non-editable column and end in `건`), `+=` in `InitializeComponent`; with `--original`, existing controls moved to another parent, across a group boundary or resized, and other changed properties, as `[확인]`. Other `.cs`: multiset diff of added `PostEditor`/`CloseEditor`/`UpdateCurrentRow`, `P_*` flags, `FilterInfo`, forced focus, `MinWidth`, `grp….Text`, `MessageBox`, lambda subscriptions. Profile values come from `~/.claude/ace/profile/designer.json` (format in `skills/erp/data/designer.example.json`); the project's own control sources win for sizes (one solution scan per run) | Choices that need the screen (a grid's role, whether a size or a move was asked for) are reported as `[확인]`; an own DB connection (`SqlConnection`), column formats and grid layout defaults are not checked |
| `hooks/ace_stop_check.py` + host adapters `hooks/ace_hosts.py` (Claude Code, Codex), `hooks/ace_antigravity.py` (Stop, SubagentStop) | Task type per object: the agent's `작업 유형:` line, else a file created this turn holding a new object is a rewrite, else targeted (the user's words are never classified; a missing line is a notice, not a block); targeted blocks only violations introduced in changed hunks, format-only blocks layout items, rewrite blocks the whole file; an existing SP saved to a new `.sql` keeps its type. For SQL: `check_sql.py` and execution evidence (a SQL tool result without an error: rolled-back EXEC, EXCEPT comparison, ad hoc branch run; a committed EXEC in keep-test-data/apply modes) or `실행 검증: 하지 않음 - <이유>`. For C#: `check_designer.py` against the turn's original and same-folder siblings. Also the work skill and rule reads (a small code-behind edit is exempt here; the PreToolUse skill gate still asks once per session), a `| # | 지시` table or `지시:` line when .sql/.cs changed, and a "changed it" claim with no successful write, shell write, SQL write or delegation | Never injects reminder text; prints nothing when fine; never blocks twice for the same stop; a hook error never blocks work |

The hook reads each host's own record:

| Host | Hook file | What it reads |
| --- | --- | --- |
| Claude Code | `hooks/hooks.json` (`--host claude`) | the session transcript: `Skill`/`Read` of an ACE skill, `Write`/`Edit`/`MultiEdit`, `mssql` tools; the original from `toolUseResult.originalFile` |
| Codex | `hooks/codex-hooks.json` (`--host codex`), named by `.codex-plugin/plugin.json` | the rollout file (`.jsonl` or `.jsonl.zst`) since the turn's `task_started`: ACE skill paths in any tool input, `apply_patch` blocks (also inside `exec` code), `.sql`/`.cs` files named in a PowerShell write and changed during the turn, `mssql` calls inside `exec`; the original is rebuilt by undoing the turn's patches. The Codex hooks have no `matcher` on purpose: SQL and patches can run inside `exec` code, so a tool-name filter would let them pass unseen |
| Antigravity | root `hooks.json` (`--host antigravity`) | `PostToolUse` events (`read_file`, `write_file`, `edit_file`, legacy `view_file`/`write_to_file`/`replace_file_content`/`multi_replace_file_content`, `run_command`, `call_mcp_tool`, tools named `*sql*`) with their result (success or error only) kept per conversation in `%TEMP%\ace-hook\`; judged at `Stop` with `fullyIdle` and `terminationReason: NO_TOOL_CALL`, never again while `continuationActive`. It asks once (`decision: continue`) and then lets the turn end; each `Stop` also writes the work-state file. `hooks/ace_ag_context.py`: `SessionStart` restores that file; `PreInvocation` injects correction reminders and connect-first hints. `PreToolUse` runs `hooks/ace_ag_pretool.py`: the live-DB guard (the event's `lastUserInput` is the user's message; a child conversation never approves), the SP apply gate and the skill gate in one hook, answering `deny` or `ask` (ASCII-escaped JSON) |

Turn the hook off with `ACE_HOOK=off`. A host may not run plugin hooks (not trusted yet, Python missing, older host), so **every SKILL.md self-check tells the model to run the checker itself** and paste the `ACE-CHECK` line. The older KH plugin grew a large checker and a hook that injected text every turn, and work turned into fighting the hook; so there is one hook, and each script is standard-library Python.

## Changing rules

Write a rule in one place only (`SKILL.md` or one `references/*.md`) in the layer it belongs to; other layers link to it. "Work files and cleanup" and the Compound procedure live only in the `work` skill. Corrections go to the local record first, move into `lessons.md` on promotion, and become reference rules once settled. Procedure: `skills/work/references/compound.md`.

- Profile items in the checkers: `check_sql.py` values in the local `profile.json` (numbering table and SP, master tables, `save_calls` for `--caller`); `check_designer.py` values in the local `designer.json` (control sizes, block lines, grid roles); formats in `skills/erp/data/*.example.json`. Without a local profile these items are skipped.
- New domain (MES, smart factory): `skills/erp/references/domain-<name>.md` when its first real rule is promoted, plus a row in the erp task table. New framework project: `~/.claude/ace/profile/projects/<PROJECT>.md` with project-only facts (local, not in the repo).

## Measuring compliance (comply)

`comply/run_comply.py` runs real user-style tasks on Claude Code (`claude -p`), Codex (`codex exec`) and Antigravity (Orca chat) in a temp copy of each scenario's fixtures, at three prompt levels (supportive, neutral, competing), grades the files with `check_sql` items, regexes and functions, and writes `report.md` with the rules that fail without a reminder. DB MCP servers are off during runs. Scenarios: `comply/scenarios/<id>/scenario.json` + fixture files; add one per lesson that keeps being missed. `--dry-run` prints the prompts; `--grade-only <out>` re-grades a run.

## Dispatching work to other hosts (dispatch)

The `dispatch` skill lets the host you are working in (the orchestrator: Claude Code, Codex or Antigravity) split a task into pieces with disjoint file scopes and hand them to Claude Code, Codex (via CLI or Orca), and Antigravity (via Orca chat only — headless `agy -p` is refused), then review every returned diff before accepting it. Everything goes through `skills/dispatch/scripts/dispatch.py` (standard library), so the flow is the same on every host.

| Command | Does |
| --- | --- |
| `dispatch.py usage` | Remaining usage per host, read-only: Claude `claude -p "/usage"` (5-hour, weekly), Codex the last `rate_limits` event in the newest `~/.codex/sessions/<y>/<m>/<d>/*.jsonl` plus `model`/`model_reasoning_effort` from `~/.codex/config.toml` (never written); Antigravity `agy -p "/usage" --output-format json` (no model turn), included by default (`--host` narrows the hosts). Unreadable → cached read marked `cached <time>`, else `unknown` with the reason. No credential file is opened |
| `dispatch.py skills` | Lists installed skills per host and host-only skills so routing uses live state instead of memory |
| `dispatch.py models [--refresh \| --map … \| --stats]` | Reads or refreshes the model tier table (`~/.claude/ace/models.json`, `~/.claude/ace/model-tiers.json`) and shows per-model ledger outcomes |
| `dispatch.py run plan.json [--dry-run]` | Validates the plan (hosts found, tiers 1–4 and listed models, editing pieces have disjoint scopes, the orchestrator's own host only with `allow_self`, Antigravity only with `"via": "orca"`) and runs CLI pieces in parallel, two at a time by default (`--parallel N`) / prepares Orca pieces |
| `dispatch.py orca-launch <out> <id>` | Launches an Antigravity Orca chat piece without shell re-parsing |
| `dispatch.py collect <out> <id> --final-file <report> (--session-json <read.json> \| --verify-orca \| --dispatch <id>)` | Finishes a `"via": "orca"` piece after its worker completes (`agy` requires `--session-json` or `--verify-orca` to verify `state == "done"` against `launch.json`; `claude`/`codex` Orca workers pass `--dispatch <id>`): diff against the before-snapshot, scope check, result and log (`--failed <reason>` when the worker failed) |
| `dispatch.py ledger` | Past pieces from `~/.claude/ace/dispatch/ledger.jsonl`: time, task, host, tier, model, effort, result, changed files, tokens, duration |
| `dispatch.py whoami` | The orchestrator's host (from the environment; `ACE_DISPATCH_SELF` overrides) |
| `dispatch.py review <out> <id> "<status>"` | Records the orchestrator's check result for a piece and rewrites the summary and the log |

How each piece runs (in its `dir`, prompt framed with its scope and "no DB writes, no commits"):

| Host | Command | Read-only piece | Tokens from |
| --- | --- | --- | --- |
| Codex | `codex exec --json --skip-git-repo-check -s workspace-write -C <dir> -c model_instructions_file='<ACE>/skills/dispatch/base/codex.md' -m <model> -c model_reasoning_effort=… -c mcp_servers={} -` (prompt on stdin; follow-up uses `codex exec resume … <id> -`), using the CLI bundled with the Codex app first (`C:\Program Files\WindowsApps\OpenAI.Codex_*\app\resources\codex.exe`) | `-s read-only` | `turn.completed` |
| Claude Code | `claude -p --output-format stream-json --verbose --permission-mode acceptEdits --add-dir <dir> --add-dir <ACE> --append-system-prompt <base/claude-append.md> --model … --effort … --strict-mcp-config` (prompt on stdin; parent session vars dropped; follow-up adds `--resume <id>`) | `--permission-mode plan`, Read/Glob/Grep only | `result` (`usage`, `modelUsage`) |
| Antigravity | **`"via": "orca"` only** (`dispatch.py orca-launch` → `orca agent launch --agent antigravity --surface chat --model <gemini-4-…>`); headless `agy -p` is refused (`"via": "cli"` rejected). Both read-only and editing pieces are supported | Brief states read-only; orchestrator verifies `git status` and `collect` | Orca session / `collect` |

**Workers run under ACE's instructions, not each platform's default harness.** Codex's default instructions are replaced by `skills/dispatch/base/codex.md` (`-c model_instructions_file`; or prepended in Orca briefs). Claude keeps its own default system prompt; `--append-system-prompt` adds only `base/claude-append.md`, never `--system-prompt`. Antigravity runs via Orca chat with the brief and context block, and is verified via `collect` and diff checks.

**Conversation context.** Every new brief gets a context block: the plan's `decisions` (written by the orchestrator), the orchestrator's memory to read (Claude `~/.claude/projects/<key>/memory/MEMORY.md` and its files; Codex `~/.codex/memories/memory_summary.md`, with `~/.codex/AGENTS.md` inlined so `~/.codex` itself is never opened to a worker), the ACE state file `~/.claude/ace/state/<key>.md` of the orchestrator's folder inlined (≤ 3000 chars), the orchestrator's transcript path (search only), and the orchestrator's ACE folder so the worker reads the same ACE version. A follow-up on a piece sets `"resume": "<session id>"` and continues the worker's own session instead of starting fresh.

Per piece the run folder holds `prompt.md`, `raw.jsonl` (trace), `final.md`, `diff.patch` (before/after snapshot of `dir`), `result.json` (status `done`/`error`/`timeout`/`scope-violation`/`scope-review` (changes outside the scope not made by the worker, for the orchestrator to explain), changed files, files outside scope, tokens, duration, the worker's session id); `summary.md` is the run's table. Exec/print runs are saved by each host (Codex: `~/.codex/sessions`, `originator: codex_exec`) but are **not listed in the hosts' app chat lists**, so every run also writes a readable log, `log.md`, copied to `~/.claude/ace/dispatch/<yyyymmdd-hhmm>-<task>.md`: per piece the request, host/tier/model/effort, final answer, changed files, check result, session id and how to reopen it (`codex resume <id> -C <dir>`, `claude --resume <id>`). For project work a piece's `dir` is the project folder itself (Codex `-C`), not a temp copy. Every CLI call runs inside a Windows job object that kills the worker's whole process tree when it ends or times out. DB MCP servers are off unless a piece sets `needs_db`. Workers read the orchestrator's ACE folder named in the brief, while their hooks come from **their own host's** installed ACE copy (Codex hooks only when trusted; all three hosts ship the live-DB guard and `ace_stop_check.py`), so keep all three hosts on the same ACE version, and the orchestrator re-runs the review and checkers itself before accepting a diff.

## Shared DB MCP hub (dbhub)

Each client normally starts one `npx mssql-mcp` per DB connection per session, so a dozen connections across Claude Code, Codex and Antigravity become 100+ node processes and gigabytes of memory. The `dbhub` skill handles every DB MCP list request and replaces that with one local hub: `skills/dbhub/scripts/dbhub.py install` moves every legacy connection from the three clients' configs into `~/.claude/ace/dbhub/connections.json` (owner-only; the only place passwords live), installs mssql-mcp 3.0.0 once, starts the hub (`127.0.0.1:8765`, one process, one pool per connection opened on first use) and rewrites the clients to `mssql_<NAME>` HTTP entries (other MCP servers untouched, every config backed up first). The tools keep mssql-mcp's names, so the live-DB guard matches the same server names on all three hosts. `add`/`set`/`rename`/`remove`/`enable`/`disable`/`protect`/`unprotect`/`direct`/`undirect`/`list`/`check [--fix]`/`diagnose`/`sync` manage the list; a failed connection is diagnosed step by step (DNS, TCP port, SQL login error number, DB name/permission with the closest names, encryption/TLS) with the cause and the fix (passwords via a hidden `--password-prompt` or stdin, never the command line); `check --fix` tries encrypt off and legacy TLS for old servers. `direct NAME` marks a dev DB with no test copy: every new chat on the three hosts is told at session start that "apply" is already said for it (text-only requests stay text only; never allowed for a protected DB, and `protect`, `remove` or pointing the name at another database clears it). On Windows a logon task (`ace-dbhub`) starts the hub; every host's SessionStart hook runs `ensure`, which starts it when installed but down and never installs anything.

## Hooks

| Hook | Event | Does |
| --- | --- | --- |
| `hooks/ace_db_guard.py` | PreToolUse (MSSQL MCP tools, shell) | Sees MCP `mssql_*` calls and `sqlcmd` / `Invoke-Sqlcmd`. On DBs listed in `~/.claude/ace/config.json` (`{"protected_db": ["<connection name>"]}`, the MCP server name without `mssql_`; `sqlcmd -S/-d` matched against the dbhub registry) reads pass (no `INTO`; `EXEC` only of `sp_help*`); a write passes only after the agent asked "<connection>에 적용할까요?" (the connection name, not the database name) and a real root-session user turn answered it (never a subagent or dispatch prompt); whether the answer agrees is the model's judgment, not a word list. `UPDATE`/`DELETE` without `WHERE` is blocked (`WHERE 1 = 1` for every row). @table/#temp writes are fine |
| `hooks/ace_apply_gate.py` | PreToolUse | Stops the first ALTER/CREATE OR ALTER/DROP of a real SP in a turn unless its DB hash was read first or the batch has a hash guard; a second attempt passes |
| `hooks/ace_skill_gate.py` | PreToolUse | Stops the first SQL, C# or PowerBuilder change of a session (a written .sql/.cs/PowerBuilder source, or a SQL batch that writes), small code-behind edits included, until `work` and the language skill are loaded; once per session and skill, so it never deadlocks. ACE's own folder and dispatch workers pass |
| `hooks/ace_hints.py` | UserPromptSubmit, PostToolUse | A short reply right after a turn that changed files or ran SQL → a conditional hint: if it objects to that result, say what was wrong, fix it and the same kind across the task's files, then record the lesson (whether it objects is the model's judgment; no word lists); an MSSQL "No active database connection" → connect first |
| `hooks/ace_state.py` | PreCompact, SessionStart | Saves recent user requests, files written, SPs applied and last DB hashes to `~/.claude/ace/state/<folder>.md` before compaction; restores it at session start (≤ 3 days) |
| `hooks/ace_stop_check.py` | Stop, SubagentStop | Execution evidence, checker failures, report table and no-change completion checks (see above); `.sql`/`.cs` edited without an ACE skill, with a skill but no rule document opened before the first edit, or a framework screen/non-format-only SP without `erp` → block once (not for a small code-behind edit; the skill gate covers that) |

Tools and helper skills:

- `review` skill + `agents/ace-reviewer.md`: fresh-eyes review of SP/screen changes (silent failures, screen ↔ SP contract, rules), find-only.
- `style` skill: turns a reference codebase into rules (counts, subagent batches, ask the splits); `skills/sql/scripts/mine_style.py` counts SQL habits.
- `comply` skill: runs `comply/run_comply.py` and acts on the report.
- `dispatch` skill + `skills/dispatch/scripts/dispatch.py`, `usage.py`, `model_tiers.py`: split a task across Claude Code, Codex and Antigravity (via Orca) by tier, usage and task kind, review returned diffs, report host/tier/model/effort/tokens (see above).
- `ace` MCP server (`mcp/ace_mcp.py`, standard library, read-only by design so it never bypasses the live-DB guard; registered in `.claude-plugin/plugin.json`, `.codex-mcp.json` and `mcp_config.json`). `sql_outline` (SP parameters, @WORKTYPE checks and the guards that reject values, transaction, OPENXML columns, writes, result-set columns, errors; parsed by statement), `cs_outline` (screen SP calls with the parameters sent resolved in source order, values that may be null, the XML each parameter carries and its TableName, output reads; Designer controls, grid columns, binding fields, lines it did not understand), `cs_field_usage` and `contract_diff` (screen ↔ SP contract rows with `mismatch`/`check`/`match` and file lines; `mismatch` only when the source settles it, anything the tool cannot follow is `check`; static, never proof of a save) return facts with line numbers; each also runs as a CLI next to its skill. PowerBuilder: `pb_list`, `pb_export`, `pb_object` and `pb_search` read object source straight from `.pbl` files, with no PowerBuilder install, into a self-cleaning cache under `%TEMP%\ace-pb`. `pb_object` summarizes a DataWindow (retrieve SQL or PBSELECT, arguments, columns, update table and keys, computes) or a window (ancestor, controls with `dataobject`, events, functions) with line numbers. When a library cannot be read directly, the bundled x86 helper (`PblExporter.exe`, source `PblExporter.cs`) exports through an installed ORCA runtime (12.5, 10.5, 7.0). The PB tools run from a shell too: `python -B skills/pb/scripts/pb_mcp.py list|export|search|object`.
- `skills/sql/scripts/make_compare_test.py`: old vs new SP comparison batch (temp proc, rollback, SAME/DIFF).
- `skills/erp/scripts/map_project.py`: drafts the framework profile of an unfamiliar solution.

The scope rules against unrequested helpers and leftovers restate ideas from [andrej-karpathy-skills](https://github.com/multica-ai/andrej-karpathy-skills) in ACE's own words. comply, the apply gate, style mining, the SP impact step, the reviewer, the compare batch, project mapping, the live-DB guard, hints and state save take ideas from [everything-claude-code](https://github.com/affaan-m/everything-claude-code) (skill-comply, gateguard, inherit-legacy-style, change-impact, csharp/database-reviewer, silent-failure-hunter, module-regression, codebase-onboarding, hookify, config-protection, continuous-learning, mcp-health-check, pre-compact/session-start; MIT).

## Install and update

Hosts cache a plugin by its version, so **every release bumps the version** in `.claude-plugin/plugin.json`, `.claude-plugin/marketplace.json`, `.codex-plugin/plugin.json` and `.antigravity-plugin/plugin.json`; without a bump a host keeps the old copy. Releases are published on the `release` branch. Run `python -B scripts/check_public.py --staged` before every commit (install it as the clone's pre-commit hook yourself; ACE does not): it refuses the real names of the user's local profile (`~/.claude/ace/profile/`), so examples stay on the made-up `ExampleLib` profile.

**Claude Code**

```
/plugin marketplace add GNh0/ACE
/plugin install ace@gnho-labs
```

Update: `/plugin marketplace update gnho-labs`, then update the plugin in `/plugin`. From a shell: `claude plugin marketplace add GNh0/ACE`, `claude plugin install ace@gnho-labs`, `claude plugin marketplace update gnho-labs`.

**Codex** (marketplace `.agents/plugins/marketplace.json`, plugin `.codex-plugin/plugin.json`)

```
codex plugin marketplace add GNh0/ACE
codex plugin marketplace upgrade gnho-labs
```

Then enable `ace@gnho-labs` in the plugin list. Codex asks once to trust a new or changed hook (`hooks/codex-hooks.json`); until it is trusted the hook does not run and only the self-check applies. Installed copies live in `~/.codex/plugins/cache/gnho-labs/ace/<version>`.

**Antigravity** (`.antigravity-plugin/plugin.json`, root `hooks.json`)

Install the repository as a plugin from the Antigravity plugin settings; the host starts hooks with the plugin root as working directory (`python -B hooks/ace_stop_check.py --host antigravity <Event>`, `python -B hooks/ace_ag_pretool.py`, `python -B hooks/ace_ag_context.py <Event>`). Where the `agy` CLI exists, check the folder before installing with `agy plugin validate --json <ACE folder>`. Update by installing the new version.
