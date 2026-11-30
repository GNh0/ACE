---
name: sql
description: Use before writing, changing, cleaning up or reviewing a SQL Server query or stored procedure — SELECT SPs, SAVE SPs, UPDATE and data-fix statements, T-SQL reviews ("SP 정리해줘", "조회 SP 만들어줘", "UPDATE문 줘", "우리 스타일로"). Not for C#-only screen changes or DB connection management (dbhub).
metadata:
  version: 7.0.0
---

# SQL

Reply to the user in Korean. Follow [work](../work/SKILL.md) too: contract, [task types](../work/SKILL.md#scope), [DB modes](../work/references/db-modes.md), evidence, finish, lessons. Framework projects (ExampleLib / FrmBase / PROJECT_*): also [erp](../erp/SKILL.md), except for format-only objects. Open only the references the table names, one at a time.

## Start

1. Read [lessons](references/lessons.md) and the local `sql.md` record.
2. Changing an SP: read all of it and its real caller (C#/PB). New SP: find a same-role SP in the target project yourself (same module, same SELECT/SAVE role, newest by the user) and read it to the end; no same-role SP → the nearest same-role file in the target, named in the contract; do not ask. Name it in `형제 파일` and follow [SQL precedence](references/style.md#sql-precedence).

| Task | Read |
| --- | --- |
| format-only ("서식만", "줄만 맞춰"), no erp | [style](references/style.md), [style-insert](references/style-insert.md); aliases change (rewrite only): [style-alias](references/style-alias.md) |
| SELECT, new SELECT SP (BOM, pivot: [complex-select](references/complex-select.md)) | [select](references/select.md), [style](references/style.md) |
| New SAVE SP | [save](references/save.md) |
| Change a SAVE SP (allocation, quantity limits: [save-stock](references/save-stock.md)) | [save](references/save.md), [save-edit](references/save-edit.md) |
| Run checks on a DB | [verify](references/verify.md), [verify-save](references/verify-save.md), [verify-report](references/verify-report.md) |
| Compare an existing SP before/after | `python <skill folder>/scripts/make_compare_test.py --sp dbo.<SP> --new <new.sql> --cases <cases.json>` → each case on both versions inside a rollback, SAME/DIFF ([verify-save](references/verify-save.md#shape)) |
| New project or style reference DB | `python <skill folder>/scripts/mine_style.py <SP folder> [--author <name>]`; `rule`/`dont` rows become rules, `ask` rows go to the user one at a time |

## Logic and layout in SQL

What to change per object is the [task-type table](../work/SKILL.md#scope). For SQL, **logic** = join kind and join conditions, lock hints, ISNULL wraps, EXISTS/IN → JOIN, CTE/`#temp`/table-variable restructuring, `CONCAT(` → `+` when an argument can be NULL or non-text, `N'` removal on non-ASCII text, transaction code and the SAVE fixed rules. **Layout** = everything else, including dropping `DBO.` on tables and aliases kept as they are. So format-only keeps lock hints and lists them; rewrite removes them. Details: [style](references/style.md#style-rules-win).

## Checked rules (c)

(c) = `check_sql.py` fails it. Layout and example: [style](references/style.md#sql-layout), [style-insert](references/style-insert.md).

- (c) Uppercase outside literals and comments, leading commas, one SELECT column per line, left-aligned clauses, ON on the line after JOIN, `LEFT OUTER JOIN`, no `SELECT *`, ≤ 120 characters, no tabs.
- (c) No `DBO.` on tables (FROM, JOIN, INSERT and UPDATE targets); function calls keep `DBO.F_…(`. No `N'…'` (except the statement for `sp_executesql`); `+` instead of `CONCAT(`.
- (c) Every `CASE` has `ELSE`. Empty checks are `ISNULL(X, '') <> ''` / `= ''`, never `IS (NOT) NULL`. No column fallback `ISNULL(B.X, A.X)` / `COALESCE`. A LEFT OUTER JOINed value in a comparison or calculation is `ISNULL(X, 0)`.
- (c) No CTE, no `#temp`. No table variable in a SELECT SP: one query with derived-table JOINs, `CROSS APPLY`, window functions. Table variables only for SAVE staging from OPENXML (`@TMP<TABLE>`).
- (c) WHERE EXISTS/IN subqueries → JOIN (SAVE `IF EXISTS` stays). (c) No lock hints in lines you write.
- (c) Master tables (local profile `master_table_regex` / `master_tables`; example profile `MS0xxT`) are never INNER JOINed; the form per join purpose: [join table](references/style.md#sql-layout).
- (c) INSERT columns and values as a grid; derived totals named `OUTQTY`/`INQTY`, not `QTY`; a business comment above key conditions.
- (c) SAVE: no debug `SELECT`, `MODIP = @USERIP`, business `RAISERROR(…, 16, 1)` and closing `16, 9`, no count or MAX-sequence variables, loops or intermediate tables. [save](references/save.md#save-fixed-rules), [sp-save](../erp/references/sp-save.md)
- Number or date → text: `CONVERT` first; `FORMAT` only for a fixed display format. Never `CONVERT` into the type a value already has.

<a id="judged-rules"></a>
## Judged rules

```
Use the user's formulas and conditions and the sibling SP's way as given; filter rows or block a save only when what the query does requires it.
```

- A join is decided by what it does in this query ([join table](references/style.md#sql-layout)), never by today's data. INNER JOIN only for the `@TMP` staging table in SAVE writes and rows the user called required.
- SAVE `IF EXISTS` checks all run before the first write. No unrequested validation; propose it. [save](references/save.md#save-fixed-rules)
- EDIT: `DEL` deletes, only `MOD` updates (paired tables too), only `NEW` inserts. [save-edit](references/save-edit.md#row-states-in-edit)
- Any UPDATE that changes values sets `MODDT = GETDATE()`, `MODEMPNO`, and `MODIP`, including data-fix SQL supplied as text. Use the given modifier values or mark them for the user to fill in. The rollback test calls the SP the way the screen does. [verify-save](references/verify-save.md#must-keep)

| Excuse | Reality |
| --- | --- |
| "The original had this INNER JOIN / layout / lock hint" | targeted: list it. format-only: layout fixed, logic (lock hints too) listed. rewrite: fix it and list rows that can differ |
| "CTE was banned, so `#temp` / a table variable" | A SELECT is one query with derived tables, `CROSS APPLY`, window functions |
| "I capped it so stock cannot go negative" | Use the user's formula as given; show the worrying rows as examples |
| "Rollback testing is the rule" | The [DB mode](../work/references/db-modes.md) decides: "보고 싶다 / 남겨" keeps the data and reports DB and keys |
| "ACE-CHECK PASS" | Layout only; the instruction's effect needs the work evidence table |

## Self-check

Run it yourself every time; a host hook may not run. **Checker PASS proves layout only, never done.**

1. Rules without (c) and every matching lesson: yes/no with evidence (caller `file:line`; definition hash when applied).
2. Scenario table: [verify-report](references/verify-report.md). Run it per the DB mode; otherwise write exactly `실행 검증: 하지 않음 - <이유>`.
3. Run `python <skill folder>/scripts/check_sql.py <final.sql> --caller trn|plain|unknown --original <copy of the original.sql>`, fix `[실패]`, rerun, paste the last line (`ACE-CHECK: PASS 32/32`), judge each `[확인]` (lines already in the original) by the task-type table. `--caller`: `trn` = the save call owns the transaction (`SaveTrn`), `plain` = `SaveNoTrn`, `unknown` = caller not found or no such call.
