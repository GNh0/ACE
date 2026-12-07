---
name: sql
description: Use before writing, changing, cleaning up or reviewing a SQL Server query or stored procedure — SELECT SPs, SAVE SPs, UPDATE and data-fix statements, T-SQL reviews ("SP 정리해줘", "조회 SP 만들어줘", "UPDATE문 줘", "우리 스타일로"). Not for C#-only screen changes or DB connection management (dbhub).
metadata:
  version: 7.0.0
---

# SQL

Reply to the user in Korean. Precedence: user instruction > same-role sibling files in the target project > ACE rules > general habits (SQL exception: user's SQL layout rules win; target sibling wins for structure/approach).
Follow [work](../work/SKILL.md) (contract, [task types](../work/SKILL.md#scope), [DB modes](../work/references/db-modes.md), finish, lessons). Framework projects (the base library, base forms and projects named in the local [profile](../erp/references/profile.md)): also [erp](../erp/SKILL.md), except format-only objects. Open only the table's references, one at a time.
- On a protected DB only reads run directly ([protected DB](../dbhub/references/details.md#protected-db)). Before any write or `EXEC` (other than `sp_help*`), show the DB, the exact statement and the affected keys, ask "<DB>에 적용할까요?" once, and run it when the answer agrees, in whatever words. Never ask twice: one agreement covers every statement you showed for that DB until the user says stop.

## Start
1. Read [lessons](references/lessons.md) and the local `sql.md` record.
2. Changing an SP: read all of it and its caller (C#/PB). New SP: pick a same-role target SP yourself (same module/role, newest by the user; else nearest same-role target SP, do not ask), read it whole, name it in `형제 파일`, and follow [SQL precedence](references/style.md#sql-precedence).

| Task | Read |
| --- | --- |
| format-only ("서식만", "줄만 맞춰"), no erp | [style](references/style.md), [style-insert](references/style-insert.md); aliases change (rewrite only): [style-alias](references/style-alias.md) |
| SELECT, new SELECT SP (BOM, pivot: [complex-select](references/complex-select.md)) | [select](references/select.md), [style](references/style.md) |
| New SAVE SP | [save](references/save.md) |
| Change a SAVE SP (allocation, quantity limits: [save-stock](references/save-stock.md)) | [save](references/save.md), [save-edit](references/save-edit.md) |
| Run checks on a DB | [verify](references/verify.md), [verify-save](references/verify-save.md), [verify-report](references/verify-report.md) |
| Compare an existing SP before/after | `python <skill folder>/scripts/make_compare_test.py --sp dbo.<SP> --new <new.sql> --cases <cases.json>` → SAME/DIFF in rollback ([verify-save](references/verify-save.md#shape)) |
| New project or style reference DB | `python <skill folder>/scripts/mine_style.py <SP folder> [--author <name>]`; `rule`/`dont` → rules, `ask` → ask one at a time |

## Logic and layout in SQL
Scope per object follows [task types](../work/SKILL.md#scope). **Logic** = join kind/conditions, lock hints, ISNULL wraps, EXISTS/IN → JOIN, CTE/`#temp`/table-variable restructuring, `CONCAT(` → `+` when nullable/non-text, `N'` removal on non-ASCII, transaction code, SAVE fixed rules. **Layout** = everything else (incl. dropping table `DBO.`, keeping aliases). Format-only keeps/lists lock hints; rewrite removes them. Details: [style](references/style.md#style-rules-win).

## Checked rules (c)
(c) = `check_sql.py` fails it. Layout & examples: [style](references/style.md#sql-layout), [style-insert](references/style-insert.md).
- (c) Uppercase outside literals/comments, leading commas, one SELECT column per line, left-aligned clauses, ON on line after JOIN, `LEFT OUTER JOIN`, no `SELECT *`, ≤ 120 chars, no tabs.
- (c) No `DBO.` on tables (FROM, JOIN, INSERT, UPDATE targets); functions keep `DBO.F_…(`. No `N'…'` (except `sp_executesql` statement); `+` instead of `CONCAT(`.
- (c) Every `CASE` has `ELSE`. Empty checks: `ISNULL(X, '') <> ''` / `= ''`, never `IS (NOT) NULL`. No column fallback `ISNULL(B.X, A.X)` / `COALESCE`. LEFT OUTER JOINed value in comparison/calc: `ISNULL(X, 0)`.
- (c) No CTE, no `#temp`. No table variable in a SELECT SP (use one query with derived-table JOINs, `CROSS APPLY`, window functions). Table variables only for SAVE OPENXML staging (`@TMP<TABLE>`).
- (c) WHERE EXISTS/IN subqueries → JOIN (SAVE `IF EXISTS` stays). (c) No lock hints in lines you write.
- (c) Master tables (profile `master_table_regex`/`master_tables`; example `MS0xxT`) are never INNER JOINed; form per join purpose: [join table](references/style.md#sql-layout).
- (c) INSERT columns and values as a grid; derived totals named `OUTQTY`/`INQTY` (not `QTY`); business comment above key conditions.
- (c) SAVE: no debug `SELECT`, `MODIP = @USERIP`, business `RAISERROR(…, 16, 1)` and closing `16, 9`, no count/MAX-sequence vars, loops, or intermediate tables. [save](references/save.md#save-fixed-rules), [sp-save](../erp/references/sp-save.md)
- Number/date → text: `CONVERT` first; `FORMAT` only for fixed display format. Never `CONVERT` into the type a value already has.

<a id="judged-rules"></a>
## Judged rules
```
Use the user's formulas and conditions and the sibling SP's way as given; filter rows or block a save only when what the query does requires it.
```
- Join kind follows what the query does ([join table](references/style.md#sql-layout)), never today's data. INNER JOIN only for `@TMP` staging in SAVE writes and rows the user called required.
- SAVE `IF EXISTS` checks all run before the first write. No unrequested validation; propose it. [save](references/save.md#save-fixed-rules)
- EDIT: `DEL` deletes, only `MOD` updates (paired tables too), only `NEW` inserts. [save-edit](references/save-edit.md#row-states-in-edit)
- Any UPDATE changing values sets `MODDT = GETDATE()`, `MODEMPNO`, and `MODIP`, including text-only data-fix SQL (use given modifier values or mark them to fill in). Rollback tests call the SP the way the screen does. [verify-save](references/verify-save.md#must-keep)

| Excuse | Reality |
| --- | --- |
| "The original had this INNER JOIN / layout / lock hint" | targeted: list it. format-only: layout fixed, logic (lock hints too) listed. rewrite: fix it and list rows that can differ |
| "CTE was banned, so `#temp` / a table variable" | A SELECT is one query with derived tables, `CROSS APPLY`, window functions |
| "I capped it so stock cannot go negative" | Use the user's formula as given; show the worrying rows as examples |
| "Rollback testing is the rule" | The [DB mode](../work/references/db-modes.md) decides: "보고 싶다 / 남겨" keeps the data and reports DB and keys |
| "ACE-CHECK PASS" | Layout only; the instruction's effect needs the work evidence table |

## Self-check
Run it yourself every time (host hooks may skip). **Checker PASS proves layout only, never done.**
1. Rules without (c) and every matching lesson: yes/no with evidence (caller `file:line`; definition hash when applied).
2. Scenario table: [verify-report](references/verify-report.md). Run per DB mode; else write `실행 검증: 하지 않음 - <이유>`.
3. Run `python <skill folder>/scripts/check_sql.py <final.sql> --caller trn|plain|unknown --original <orig.sql>`, fix `[실패]`, rerun, paste `ACE-CHECK: PASS …`, judge each `[확인]` by task type (`trn` = `SaveTrn`, `plain` = `SaveNoTrn`, `unknown` = other).
