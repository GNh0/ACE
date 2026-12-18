---
name: review
description: Use before reporting a finished SP or screen change, and when the user asks for a review ("리뷰해줘", "검토해줘", "이거 맞아?"). Not for fixing: it finds, the author fixes.
---

# ACE review

Review a change against the ACE rules with fresh eyes. **Find, don't fix**: report findings; the author decides. Ideas from ECC csharp-reviewer, database-reviewer and silent-failure-hunter (MIT), rewritten for SQL Server SPs and WinForms/DevExpress screens.

## Start

1. Scope = the files the change touched (diff against the original copy, `_BAK`, SVN base or the DB definition). Read each changed file whole, and the other side of the contract: a changed SP → its calling screen(s); a changed screen → the SP(s) it calls.
2. Find the task type per object from the request ([work task-type table](../work/SKILL.md#scope)); it decides which original lines count as findings.
3. Read the rules of the layers involved: [sql](../sql/SKILL.md), [csharp](../csharp/SKILL.md), [erp](../erp/SKILL.md) (profile names: [profile](../erp/references/profile.md)) and their `lessons.md`.
4. Run the checkers on every changed file and keep their `[실패]`/`[확인]` lines:
   `python <ACE>/skills/sql/scripts/check_sql.py <file.sql> --caller trn|plain|unknown --original <orig>` and
   `python <ACE>/skills/csharp/scripts/check_designer.py <file> --original <orig>`.

## What to look for (beyond the checkers)

**Silent failures**: a wrong result with no error.
- `RAISERROR` without `RETURN` outside TRY; a check placed after the write it guards; a pre-check that ignores this save's own rows.
- A LEFT OUTER JOINed value compared or multiplied without `ISNULL(X, 0)` (a missing row passes the check).
- `ISNULL`/`COALESCE` falling back to another column; `NULLIF … IS NULL` in conditions; CASE without ELSE feeding a NOT NULL column.
- A LEFT JOIN whose joined-table filter sits in WHERE when the query only attaches names (silently INNER); an INNER JOIN that drops rows the user expects (master tables). A WHERE filter that removes rows that must not be processed is correct ([sql join table](../sql/references/style.md#sql-layout)).
- Empty `catch { }`, a `catch` that only logs; `QuerySP(...).Tables[0]` without a null check; a save path that returns `true` after a failed call.
- A debug `SELECT` left in a SAVE (the screen reads the wrong result set).

**Screen ↔ SP contract** ([contract](../erp/references/contract.md)). Start with the `ace` MCP tool `contract_diff` (screen `.cs` + SP `.sql`, SELECT SPs as `sources`; shell: `python -B <ACE>/skills/erp/scripts/contract_diff.py`): `mismatch` rows are findings once you read the cited lines; `check` rows need your reading; `match` is static only. Then cover what it cannot see:
- Every `DbParameter` name exists in the SP with a compatible type; arguments the screen may send as null have `= NULL`.
- `dt.TableName` = the SP's `OPENXML` path; row states sent (`TableToXml` mask) = the GBN values the SP handles.
- `@WORKTYPE` values the screen sends = the SP's branches (project mode names).
- Result columns the grid binds (`FieldName`) exist in the SELECT; the key shown and the `@OUTPUT` key are the same expression.
- The transaction's place matches the call (`SaveTrn` → no SP transaction).

**Not findings** (the user decided either way is fine): the empty-XML early `RETURN`, `SELECT *` vs a column list when staging OPENXML, the header comment form.

**Scope and behavior**: changes outside what the task type allows; results changed without being listed at the top of the answer; existing user edits (widths, order, captions) undone. In a targeted change, violations on lines the change did not touch are `기존`, not findings against this change; in format-only, changed logic (JOINs, conditions, lock hints) is a finding.

## Report

Most severe first, one line each, then the evidence:

| 심각도 | 위치 | 문제 | 근거 |
| --- | --- | --- | --- |
| 오류 / 위험 / 규칙 / 기존 | `file:line` | what breaks or which rule | the quoted line, the rule link, or the other side of the contract (`file:line`) |

End with `검토 결과: 오류 N, 위험 N, 규칙 N, 기존 N` and the checkers' last lines. Nothing found: say so and list what was checked. Never claim a finding you did not see in the file.
