---
name: pb
description: PowerBuilder PBLs, DataWindows, PowerScript events, and migration to WinForms/DevExpress and SQL Server. Use before analyzing a PBL or DataWindow, exporting PBLs, or migrating PB screens ("PBL 분석", "데이터윈도우", "C# 이관", "PBL 내보내기"). Not for C#-only or SQL-only tasks with no PowerBuilder source.
metadata:
  version: 7.0.0
---

# PB analysis and migration

Reply to the user in Korean. Precedence: user instruction > same-role sibling files in the target project > ACE rules > general habits.
Follow [work](../work/SKILL.md). Open only the reference row below that matches the task, one file per read.

## Start

1. Read [lessons](references/lessons.md) and the local `pb.md` record.
2. Read the exact PBL/object, ancestor classes, linked DataWindows, real events, SQL, and report links first. Speak only within exported/read files; never claim to have analyzed unread PBLs.
3. Target code skills: [csharp](../csharp/SKILL.md) for C#, [sql](../sql/SKILL.md) for SQL, and [erp](../erp/SKILL.md) for framework-based targets. Behavior/layout comes from PB; writing style comes from target-project siblings.

| Condition | Read |
| --- | --- |
| Exporting source from a PBL | [orca](references/orca.md) |
| DataWindow/screen mapping or building a C# grid from a DW | [datawindow](references/datawindow.md) |
| SELECT/SAVE and C# call migration | [migration](references/migration.md) |
| Source↔result mapping (analysis or migration) | [verify](references/verify.md) |

## Always-keep rules

- Keep raw composite-key columns; build display keys separately; never hardcode component count or names. [datawindow](references/datawindow.md#datawindow-and-screen-mapping)
- Trace input, query, edit protection, save, and output in real source; compare source and target. [migration](references/migration.md#result-check)
- A simple SELECT extraction needs no migration plan document or C# generation. [migration](references/migration.md#result-check)
- Prefer target-project UserControls and their init defaults; add no PB properties or unrequested DevExpress options.

## Self-check

1. **Source↔result mapping**: map each changed event, DW, SQL, and field with `source (PB file:line)` and `result (file:line)` (or link target for analysis-only), marking missing items `미확인`. [verify](references/verify.md)
2. **Rules**: run csharp/sql self-checks and checkers yourself when C#/SQL changed; include the csharp contract table for new/changed C#.
3. **Scenario table**:

| Kind | Cases | Evidence |
| --- | --- | --- |
| Normal | Rows/states PB queried or saved behave the same in C#/SP | 실행 / 정적 대조 / 미확인 |
| Exclusion/edge | Protected/excluded rows, NULL retrieve args, empty result, partial composite-key mismatch, deleted rows | 실행 / 정적 대조 / 미확인 |

Separate statically checked scope, runtime results, and unverified screen/DB behavior. Delete temp export folders when done.
