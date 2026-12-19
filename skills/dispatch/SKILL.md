---
name: dispatch
description: Use when a piece of development work is to run on another host or model (Claude Code, Codex, Antigravity via Orca), because the user asks to split or delegate it or work's routing step picks another host. Covers the plan, the run and the check of every returned diff. Not for work that stays on this host.
---

# ACE dispatch

The three hosts are equal workers.
Script: `python -B <ACE>/skills/dispatch/scripts/dispatch.py <usage|skills|models|whoami|run|orca-launch|collect|review|ledger>`.

1. **Read state** once per task, in the background: `whoami`, `skills` (live skills per host; never route from memory), `usage` (no model turn), `models` (model per tier and host; with no tier file yet, refresh or read the built-in defaults in `dispatch.py`).
2. **Split.** Choose the host per [work Start](../work/SKILL.md#start), then by record within a tier (`models --stats`). Each piece gets:
   - `tier`: 1 ACE rules, style-strict SPs, complex analysis, review, planning; 2 multi-file features, refactors, migrations (volume that must be precise); 3 independent edits, everyday debugging; 4 read-only batches, simple lookups and questions. Use the tier default model unless a supported explicit model is justified; verify a user-named model [first](references/models.md).
   - optional `kind`: `feature`, `review`, `edit`, `lookup`.
   - `files`: disjoint paths or globs inside `dir`; a `read_only: true` piece needs none.
   - a standalone `prompt` or `prompt_file`: goal, files, ACE skills and references to read, the work-contract lines that apply (`작업 유형:`), done criteria.
   - `needs_db: false` unless it must read a DB. Dispatch DB reads only; the orchestrator runs all DB writes.
   - `"skills": ["<name>"]` for a skill only that host has.
3. **Run.** Write `plan.json` per [runner](references/runner.md) (also for `resume`, Orca pieces and command options).
   - `run plan.json --dry-run` must pass. `PLAN REFUSED`: fix the plan. Top-level `"allow_self": true` permits a piece on this host, never overlapping edit scopes. `ROUTING:` and `MODELS:` lines: read the reason ([models](references/models.md)); `"host_fixed": true` keeps a piece where it is. After the dry run, stop or explicitly resolve any multi-file or tier 1-2 piece still on a host at the headroom limit or with unknown usage.
   - Save a trusted original of each file a piece will edit before dispatch (`a/` in `diff.patch` is only a diff label; an Orca piece may leave `<out>/<id>/before/<path>`).
   - `run plan.json --out <folder>` in the background; do not poll.
4. **Check every returned diff.**
   - Accept `done`, or `scope-review` after accounting for every outside file; resolve worker violations before acceptance. `scope-violation`: the worker's own edit events wrote the files marked `(작업자)`; read them, then revert only the worker's proven out-of-scope hunks after comparing the original and the current file, and stop on mixed ownership. `scope-review`: the folder changed outside the scope with no such event; match each file to your own edits, another run or build output. A file nothing explains may be a worker's shell write: ask the user, never revert it unasked (it can be someone else's work).
   - Read the whole `diff.patch`; run the checkers (`--original` = the saved original) and the SQL verification here.
   - Review by a host other than the writer as [work Finish](../work/SKILL.md#finish) says; say why when skipped.
   - Record: `review <out> <id> "통과" | "수정 후 통과" | "반려 (이유)"`.
5. **Report**, with the log path, `usage` after the run, what you redid here and what is unverified:

| 조각 | 호스트 (via) / 티어 / 모델 / 추론 | 결과 | 변경 파일 | 토큰 | 검사 | 세션 |
| --- | --- | --- | --- | --- | --- | --- |
| id: one-line job | codex (cli) / T2 / `<model>` / high | done 312s | `A.cs` | 48,120 | 통과 | `codex resume <id>` |
