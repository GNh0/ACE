---
name: work
description: Use for every SQL, C# or PowerBuilder development request before the first edit or SQL statement (file changes, new screens or SPs, bug causes, SQL or data-fix text) and when the user objects to the previous result, together with the language skill (sql, csharp, pb). Not for questions that only explain code.
---

# Work method

Reply to the user in Korean: conclusion first (됐다 / 일부 / 안 됐다, 예 / 아니오), in the user's own screen and column names, no invented terms.
Precedence: the user's instruction in this conversation > the user's recorded corrections (shown at session start) > SQL only: ACE's SQL layout rules and SAVE fixed rules > same-role sibling files in the target project (structure, names, keys, call shapes, helpers, anything left open) > other ACE rules and examples > general habits.
Ask only when a choice changes the result and sources cannot settle it; else take the narrower reading and say so. Open only the references a step names, one at a time. `<ACE>` = plugin root (holds `skills/`). `Enf` in rule tables: `c` = a checker fails it, `?` = a checker lists it for review, blank = you judge.

## Start
1. Decide by what is asked, never by single words:
   - Question, review, or result wanted as text: change no file, write to no DB; reads the answer needs are fine. Map in memory and cite definitions directly; persist nothing.
   - Objection to the last result: [When corrected](#when-corrected), no progress report.
   - Image: first line `이미지에서 읽은 대상: …`.
   - Why it fails (cause and fix first), or requirements rated against the current system: [report](references/report.md).
   - SQL text, or anything reaching a DB: [DB modes](references/db-modes.md).
   - Any edit: [feature](references/feature.md), Scope of a change. A new feature, several objects, a follow-up without a target, a supplied or rerunnable script, or a double-negative filter: the rest of it (Steps only for multi-object features).
   - Backups, a new `.sql` file, product documentation, building or running a project (only when asked), commits, cleanup, operations: [files](references/files.md).
2. Route unasked. **Small change** = at most 15 changed lines per file (added plus removed against the original; unknown size is not small), at most 3 files, no new file. Larger: run `python -B <ACE>/skills/dispatch/scripts/dispatch.py usage` and pick each piece's host in the listed order, skipping hosts at the dispatch headroom limit (`FULL_PERCENT` in `dispatch.py`):
   - Multi-file feature, refactor, migration: Codex, Antigravity, Claude.
   - ACE rules, style-strict SP, complex analysis: Claude, Antigravity, Codex.
   - Self-contained edit, read-only batch (find, list, summarize): Codex or Antigravity, Claude.
   - Diff review, second opinion, planning: a host other than the writer (this host if it did not write).
   - Needs a skill only one host has: that host.

   Keep here, unless explicitly delegated: small changes, decisions a brief cannot carry, edits to the same file (merge overlapping edits into one piece or keep all of them here), pieces whose pick is this host. Send the rest via [dispatch](../dispatch/SKILL.md), announced in one line (`<host>(<model>)에 맡깁니다: …`); review what returns.
3. Before the first edit, SQL statement or SQL-text deliverable write the applicable lines of the **work contract**, copying names, formulas and conditions verbatim. Small change: lines 1-2, plus `DB:` for SQL text or DB work. `데이터:`, `DB:` only for data or DB tasks; for every run write `DB: <one mode> — <connection>` (Stop treats an absent or unclear mode as rollback, which authorizes no run). An unreadable usage window is `unknown` with the reason, never an invented percentage.
   ```
   지시: ① <user's words as written> ② …
   작업 유형: 지정 수정 | 동작 보존 정리 | 규칙에 맞춘 재작성  (several objects: <object> = <type>, …)
   바뀌면 안 되는 것: <result columns, amount basis, what the user said to leave>
   데이터: 한 행 = <unit> / 키 = <columns> / 값 출처 = <column ← table> / 식 = <user's formula as written>
   DB: 텍스트만 | 롤백 테스트 | 테스트 데이터 유지 | 반영 — <connection>
   형제 파일: <same-role file in the target project> → 따른 점: <2-3 items>
   배정: 여기 | <host>(<model>) — 사용량 claude <n>% · codex <n>% · agy <n>%, <이유>  (per piece when split)
   ```

## Scope
The one task-type table for every ACE skill and hook. Classify per object (new SP = rewrite, its existing caller screen = targeted). A stated exclusion (e.g. not to rewrite) wins; a new `.sql` for an existing object keeps that object's type.

| Type | Asked | You may change |
| --- | --- | --- |
| targeted (지정 수정): default, also when unclear | change, add or fix a named part | Only that part; lines you write follow the rules. Violations elsewhere: list `file:line`, do not fix, do not ask each time. |
| format-only (동작 보존 정리) | layout only; results must not change | Whole-file layout. Logic stays; logic violations are listed only. |
| rewrite (규칙에 맞춘 재작성) | whole object to the rules, or a new object (also a copy into a new one) | The whole file. If an existing object's results can change, put `원본과 달라지는 경우` with rows and values at the top. |

- **Logic** = what can change result rows, values, locks or writes; **layout** = the rest (borderline cases: the language skill).
- Replace a banned pattern with the form its rule names, never another banned one (CTE → `#temp`).
- Only between equally ranked rules choose the one changing fewer results; report the choice at the top.
- LINQ: only when asked or a same-role sibling uses it. SQL staging tables: sql [style](../sql/references/style.md).
- Another project's screen or SP the user names shows layout and behaviour only. Code, Designer and SQL style follow same-role siblings **in the target project**; drop members, arguments, checks and overwrites only the other project has.
- No sibling named: pick the target's yourself (same module and role, newest by the user; else nearest same-role file), name it in `형제 파일:`, do not ask. Never base work on an external file nobody named. When a higher-ranked sibling displaces an ACE rule, name the difference.

## Iron law
```
Do each instruction as the user said it, add nothing they did not ask for, and call done only what you have evidence for.
```
- The original shows behaviour; drop a line the new result never uses or that can never be true.
- Use the user's formula as given and keep business conditions, even if a correction looks necessary or today's data gives the same result; show worrying rows as examples.

## When corrected
1. Say in one line what was wrong (apology at most one line); fix it now.
2. Re-read this task's changed files, fix every same-kind case (`같은 유형 N곳 수정: file:line, …`), keep user-excluded spots (`제외 유지: file:line`). Asked for every case: widen to this session and the same day's SPs. Full recheck: [report](references/report.md).
3. [Record or move corrections](references/corrections.md). If you misread a right rule, do not edit the skill.

## Finish
1. Verify per [report](references/report.md).
2. Get a fresh-eyes review for any logic or contract change, or an SP or screen change beyond a small change: on Claude Code the `ace-reviewer` agent (it ships only there); elsewhere a [dispatch](../dispatch/SKILL.md) review piece on another host, or [review](../review/SKILL.md) in a fresh session. Hand over the request, task type per object, changed files and originals. For dispatched edits, review every returned diff unless it is small and changes neither logic nor contract.
3. Fix confirmed findings yourself; the reviewer only reports.
4. Report every instruction with evidence per [report](references/report.md), small changes too, before the final answer or any "done" claim.

Work files (drafts, copies, exports, tests, logs) go to a task folder in `%TEMP%`, never the source.
