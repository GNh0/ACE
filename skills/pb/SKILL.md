---
name: pb
description: Use before analyzing PowerBuilder source (PBLs, DataWindows, PowerScript events), exporting or searching PBLs, or migrating a PowerBuilder screen to WinForms/DevExpress and SQL Server. Not for C#-only or SQL-only tasks with no PowerBuilder source.
---

# PB analysis and migration

Follow [work](../work/SKILL.md). Open only the row that matches the task.

| Task | Read |
| --- | --- |
| Reading, exporting or searching PBL source (`ace` MCP `pb_*` tools) | [pbl-source](references/pbl-source.md) |
| DataWindow or screen mapping; a C# grid built from a DataWindow | [datawindow](references/datawindow.md) |
| SELECT/SAVE and C# call migration; finding SQL in PB source | [migration](references/migration.md) |
| Source ↔ result mapping (analysis or migration) | [verify](references/verify.md) |

- Read the exact PBL and object, its ancestors, linked DataWindows, real events, SQL and report links first. Speak only about files you exported or read; never claim to have analyzed an unread PBL.
- Target code follows [csharp](../csharp/SKILL.md), [sql](../sql/SKILL.md), and [erp](../erp/SKILL.md) on framework projects. Behaviour and layout come from PB, writing style from target-project siblings. Prefer the target's UserControls and their init defaults; add no PB property or DevExpress option nobody asked for.
- A simple SELECT extraction needs no migration plan document and no C# generation.

## Self-check
1. Source ↔ result mapping per [verify](references/verify.md) for each changed event, DataWindow, SQL and field.
2. C# or SQL changed: run the csharp and sql self-checks and checkers yourself; new or changed C# also gets the csharp SP contract table.
3. Scenario table; report what ran, what was only compared statically and what is unverified separately:

| Kind | Cases | Evidence |
| --- | --- | --- |
| Normal | Rows and states PB queried or saved behave the same in C#/SP | 실행 / 정적 대조 / 미확인 |
| Exclusion, edge | Protected or excluded rows, NULL retrieve arguments, empty result, partial composite-key mismatch, deleted rows | 실행 / 정적 대조 / 미확인 |

Delete temp export folders you made (the `pb_*` cache cleans itself).
