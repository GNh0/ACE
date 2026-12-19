---
name: review
description: Use when work Finish calls for a fresh-eyes review of a change, or the user asks for a review. Not for fixing.
---

# ACE review

See [work Finish](../work/SKILL.md#finish) and [review handoff](../work/references/report.md).

## Start
1. Scope = the files the change touched (diff against the original copy, `_BAK`, SVN base or the DB definition). Read each changed file whole, plus the other side of the SP contract (changed SP → calling screens; changed screen → called SPs).
2. Task type per object, from the hand-over or the request ([work Scope](../work/SKILL.md#scope)); it decides which original lines count as findings.
3. Read the rules of the layers involved: [sql](../sql/SKILL.md), [csharp](../csharp/SKILL.md), and for framework screens and non-format-only SP work in the local profile [erp](../erp/SKILL.md) (names: [profile](../erp/references/profile.md)).
4. Run each layer's checker on every changed file (commands: sql and csharp SKILL.md), with `--original` only when a trustworthy original exists (omit it for new files); keep its `[실패]` and `[확인]` lines. A tool you lack (shell, MCP): mark that check unverified; the orchestrator must run it before acceptance.

## Beyond the checkers
- Silent failures (wrong result, no error): [errors and pre-checks](../sql/references/save.md), [join purpose](../sql/references/style.md), empty or log-only catches, unchecked `Tables[0]`, success returned after a failed call. Manually check optional JOIN values without `ISNULL`, column fallbacks, `NULLIF` conditions, missing CASE defaults for NOT NULL columns and extra SAVE result sets (including debug SELECTs).
- Screen ↔ SP contract: the [SP contract table](../csharp/references/verify.md), all rows for a full review; a static `match` still needs its evidence read. Confirm `contract_diff` mismatches against the cited caller and SP lines; distinguish rejected valid actions from handled invalid modes. The key shown and the `@OUTPUT` key are the same expression ([keys](../erp/references/keys.md)).
- Flag [scope](../work/SKILL.md#scope) violations, unreported result changes and undone user edits (widths, order, captions). Mark untouched targeted violations `기존`; do not count them against the change. Format-only: changed logic (JOINs, conditions, lock hints) is a finding.
- Accept alternatives allowed by erp [sp-save](../erp/references/sp-save.md) (empty XML, staging columns) and [sp-select](../erp/references/sp-select.md) (header).

## Report
Most severe first, one line each, then the evidence:

| 심각도 | 위치 | 문제 | 근거 |
| --- | --- | --- | --- |
| 오류 / 위험 / 규칙 / 기존 / 확인 필요 | `file:line` | what breaks or which rule | the quoted line, the rule link, or the other side of the SP contract (`file:line`) |

Unsure: `확인 필요`, not `오류`. End with `검토 결과: 오류 N, 위험 N, 규칙 N, 기존 N, 확인 필요 N` and the checkers' last lines. Nothing found: say so and list what was checked. Never claim a finding you did not see in the file.
