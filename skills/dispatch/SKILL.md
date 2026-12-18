---
name: dispatch
description: Use when a piece of development work is to run on another host or model (Claude Code, Codex, Antigravity via Orca), because the user asks to split or delegate it or work's routing step picks another host. Covers the plan, the run and the check of every returned diff. Not for work that stays on this host.
---

# ACE dispatch

The three hosts are equal workers; this host (the orchestrator) checks every diff. Orca = the desktop app that runs agent chats; Antigravity runs only as an Orca chat (`"via": "orca"`), never headless `agy -p`.
Script: `python -B <ACE>/skills/dispatch/scripts/dispatch.py <usage|skills|models|whoami|run|orca-launch|collect|review|ledger>`.

1. **Read state** once per task, in the background: `whoami`, `skills` (live skills per host; never route from memory), `usage` (no model turn), `models` (model per tier and host).
2. **Split.** Host per piece: [work Start](../work/SKILL.md#start) step 2; within a tier prefer the better record (`models --stats`). Each piece gets:
   - `tier`: 1 very complex work, analysis, review, planning; 2 coding with volume that must be precise; 3 easy edits, everyday debugging; 4 simple lookups, questions, read-only batches. The tier sets the model; name a model only when the user named one, after [checking it](references/models.md).
   - optional `kind`: `feature`, `review`, `edit`, `lookup`.
   - `files`: disjoint paths or globs inside `dir`; a `read_only: true` piece needs none.
   - a standalone `prompt` or `prompt_file`: goal, files, ACE skills and references to read, the work-contract lines that apply (`작업 유형:`, `DB:`), done criteria.
   - `needs_db: false` unless it must read a DB. Never dispatch a write to a protected DB.
   - `"skills": ["<name>"]` for a skill only that host has.
3. **Run.** Write `plan.json` per [runner](references/runner.md) (also for `resume` and Orca pieces).
   - `run plan.json --dry-run` must pass. `PLAN REFUSED`: fix the plan (a piece on this host needs `"allow_self": true` in the plan). `ROUTING:`: a piece moved off a host at 85% usage or more (tier 1-2 also when usage is unknown; `"host_fixed": true` keeps it), or another host has the better record. `MODELS:` and `ROUTING:` details: [models](references/models.md).
   - `run plan.json --out <folder>` in the background; do not poll.
4. **Check every returned diff.**
   - Status must be `done`. `scope-violation`: the worker's own edit events wrote the files marked `(작업자)`; read them, then revert them. `scope-review`: the folder changed outside the scope with no such event; match each file to your own edits, another run or build output. A file nothing explains may be a worker's shell write: ask the user, never revert it unasked (it can be someone else's work).
   - Read the whole `diff.patch`; run the checkers (`--original` from `a/`) and the SQL verification here.
   - Review by a host other than the writer when [work Finish](../work/SKILL.md#finish) calls for one; say why when skipped.
   - Record: `review <out> <id> "통과" | "수정 후 통과" | "반려 (이유)"`.
5. **Report**, with the log path, `usage` after the run, what you redid here and what is unverified:

| 조각 | 호스트 (via) / 티어 / 모델 / 추론 | 결과 | 변경 파일 | 토큰 | 검사 | 세션 |
| --- | --- | --- | --- | --- | --- | --- |
| id: one-line job | codex (cli) / T2 / `<model>` / high | done 312s | `A.cs` | 48,120 | 통과 | `codex resume <id>` |
