---
name: sql
description: Use before writing, changing, reformatting or reviewing a SQL Server query, stored procedure or data-fix statement. Not for C#-only screen changes or DB connections (dbhub).
---

# SQL

Follow [work](../work/SKILL.md); in a framework project (local [erp profile](../erp/references/profile.md)) also [erp](../erp/SKILL.md), except format-only. Reference names are invented; real keys, types, states, XML paths come from the target. Protected-DB writes and `EXEC`: [dbhub](../dbhub/references/details.md).

## Start
1. Changing an SP: read it all and its caller (C#/PB). New SP: read the same-role target SP named in `형제 파일` whole.
2. An SP you did not write: `ace` MCP `sql_outline` (shell `python -B <ACE>/skills/sql/scripts/sp_outline.py <file.sql>`) lists parameters, branches, OPENXML columns, writes, result sets; read cited lines whole.

## Read

| When | Read |
| --- | --- |
| Any SQL you write or reformat | [style](references/style.md) |
| A SELECT | [select](references/select.md); BOM, pivot, search arguments: [complex-select](references/complex-select.md) |
| A new or changed SAVE SP | [save](references/save.md); allocation, quantity limits: [save-stock](references/save-stock.md) |
| Any changed SELECT/SAVE path, DB run or apply | [verify](references/verify.md) |
| A SAVE SP run on a DB; an existing SP compared before/after | [verify-save](references/verify-save.md) |
| A new project or style reference DB | [style](../style/SKILL.md); for `mine_style` ask one `ask` item at a time |

## Logic and layout
**Logic** = moving a mode condition between WHERE and control flow, join kind and conditions, lock hints, adding `ISNULL`, adding a non-NULL `ELSE`, EXISTS/IN → JOIN, CTE/`#temp`/table variable → derived tables, `CONCAT(` → `+` when an argument can be NULL or non-text, dropping `N'` from non-ASCII text, transaction code, SAVE fixed rules. **Layout** = the rest, table `DBO.` included. Test and diagnostic SQL (rollback and comparison batches, hash, definition, describe queries) is exempt from style and checker.

## Self-check
Run it yourself every time.
1. Each judged rule and matching recorded correction: yes/no with evidence (caller `file:line`; hash when applied).
2. [Scenario table](references/verify.md#scenario-table) as the DB mode allows.
3. `python -B <ACE>/skills/sql/scripts/check_sql.py <final.sql> --caller <caller> --original <orig.sql>` on the whole file. Use `trn` (caller owns the transaction, SaveTrn), `plain` (none, SaveNoTrn) or `unknown` for `<caller>`. Omit `--original` for a new file. Only mapped pre-existing failures become `[확인] … - pre-existing`; Stop counts these as failures in rewrite and layout ones in format-only. Fix each `[실패]`, rerun, paste `ACE-CHECK: PASS …`, judge each `[확인]` by task type.
