---
name: review
description: Use when work Finish calls for a fresh-eyes review of an SP or screen change, or the user asks for a review. Not for fixing; it finds, the author fixes.
---

# ACE review

**Find, don't fix**: review the change against the ACE rules with fresh eyes and report; the author decides. When to run and what is handed over: [work Finish](../work/SKILL.md#finish).

## Start
1. Scope = the files the change touched (diff against the original copy, `_BAK`, SVN base or the DB definition). Read each changed file whole, plus the other side of the SP contract (changed SP → calling screens; changed screen → called SPs).
2. Task type per object, from the hand-over or the request ([work Scope](../work/SKILL.md#scope)); it decides which original lines count as findings.
3. Read the rules of the layers involved: [sql](../sql/SKILL.md), [csharp](../csharp/SKILL.md), [erp](../erp/SKILL.md) (names: [profile](../erp/references/profile.md)).
4. Run each layer's checker on every changed file with `--original <orig>` (commands: sql and csharp SKILL.md); keep its `[실패]` and `[확인]` lines.

## Beyond the checkers
- Silent failures (wrong result, no error): `RAISERROR` without `RETURN` outside TRY; a check placed after the write it guards; a pre-check ignoring this save's own rows; a LEFT JOIN whose joined-table filter sits in WHERE when the query only attaches names (silently INNER; a WHERE filter removing rows that must not be processed is correct, sql [style](../sql/references/style.md)); an INNER JOIN dropping rows the user expects; a `catch` that is empty or only logs; `QuerySP(...).Tables[0]` without a null check; a save path returning `true` after a failed call.
- Screen ↔ SP contract: first the `ace` MCP tool `contract_diff` (shell `python -B <ACE>/skills/erp/scripts/contract_diff.py`): `mismatch` is a finding once you read the cited lines, `check` needs your reading, `match` is static only. Then the rows of the [SP contract table](../csharp/references/verify.md) (framework strings: [contract](../erp/references/contract.md)) it could not settle, and that the key shown and the `@OUTPUT` key are the same expression.
- Scope and behaviour: changes outside what the task type allows; results changed without being listed at the top of the answer; existing user edits (widths, order, captions) undone. Targeted: violations on untouched lines are `기존`. Format-only: changed logic (JOINs, conditions, lock hints) is a finding.
- Not findings (the user accepts either form): the empty-XML early `RETURN`, `SELECT *` vs a column list when staging OPENXML, the header comment form.

## Report
Most severe first, one line each, then the evidence:

| 심각도 | 위치 | 문제 | 근거 |
| --- | --- | --- | --- |
| 오류 / 위험 / 규칙 / 기존 / 확인 필요 | `file:line` | what breaks or which rule | the quoted line, the rule link, or the other side of the SP contract (`file:line`) |

Unsure: `확인 필요`, not `오류`. End with `검토 결과: 오류 N, 위험 N, 규칙 N, 기존 N, 확인 필요 N` and the checkers' last lines. Nothing found: say so and list what was checked. Never claim a finding you did not see in the file.
