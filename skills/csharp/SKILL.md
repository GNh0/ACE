---
name: csharp
description: C# WinForms/DevExpress screens - forms, Designer files, grids, UserControls, XtraReports, workbook exports. Use before creating or editing any C# screen, Designer file, grid or report, or checking a screen's calls against its SPs. Not for SQL-only or PowerBuilder-only tasks.
---

# C# screens

Follow [work](../work/SKILL.md); in a framework project (named in the local [profile](../erp/references/profile.md)) also [erp](../erp/SKILL.md).

## Start
1. Before editing read a same-role sibling screen of the target project, the changed code's callers, callees and init path, and the original Designer; name the sibling and followed patterns in `형제 파일:`.
2. A screen you did not write: `ace` MCP `cs_outline`, `cs_field_usage` (shell `python -B <ACE>/skills/csharp/scripts/cs_outline.py <X.cs>` or `--field <FIELD> <paths>`); read the cited lines before editing.

| Read | When the task |
| --- | --- |
| [designer](references/designer.md) | creates a screen; adds, moves, renames, hides controls; captions; migration |
| [grid](references/grid.md) | creates a grid or changes columns, repositories, footer, selection |
| [screen](references/screen.md) | connects logic to an existing screen; UserControls, timers, repeated queries, rebinding |
| [coding-style](references/coding-style.md) | writes code-behind; assembly or DLL errors |
| [reports](references/reports.md) | report definitions, previews, printing, workbook exports |
| [verify](references/verify.md) | changes SP calls or the SP behind a screen |

## Rules
| Case | Write | Not | Enf |
| --- | --- | --- | --- |
| Scope | only requested members; keep existing properties, events, branches, transactions, bindings, user edits (`Width`, order, `Font`, `Visible`) | other members | ? |
| Control | project UserControl (profile prefix, e.g. `ux…`), else DevExpress; containers and alignment as siblings (`GroupControl`, `SplitterControl`) | plain WinForms (`TextBox`, `Label`, `Button`, `DataGridView`) | |
| Placed beside a group | next to it, same parent | inside it | ? |
| Existing layout | parents, group sides, unspecified sizes and positions, even when tight; report each change as asked or revert it | shrinking or moving for room | ? |
| Library members | only what the target library has; a supported equivalent; re-check after each regeneration | members from a reference or regeneration (`_isPecentType`, `HideGroupHeaderOnExport`) | c |
| Layout, events | static layout in Designer; named `+=` handlers in the constructor | new `+=` in `InitializeComponent` | c |
| Data access | the project's `db` | own `SqlConnection`/`SqlCommand` | |
| Screen + SP | sql skill and the [contract table](references/verify.md) | | |
| Layout changed | answer has `컨트롤 \| 부모 \| X, Y \| W, H` | no-overlap claims from arithmetic or a build | |

`?` rows: listed for existing controls only, with `--original`. `Library members`: on profile control types a name in no other solution `.cs` and not in the original fails; unscannable solution → listed.

## Self-check
Run it yourself every time (hooks may skip): fix `[실패]`, rerun, paste `ACE-CHECK: PASS …`, judge `[확인]`.

```
python -B <ACE>/skills/csharp/scripts/check_designer.py <X.Designer.cs> --original <orig> --sibling <sibling.Designer.cs> [...]
python -B <ACE>/skills/csharp/scripts/check_designer.py <X.cs> --original <orig>
```

New file: no `--original`. No `.sln` above it: `--project <solution root>`.
Report: sibling adherence (`file:line`); coordinate table (layout changed); contract table (SP calls changed); scenarios (normal, none/multi-select, empty, deleted row's Original key, locked, failed save keeping edits, re-query/resize) as `실행 / 정적 대조(파일:줄) / 미확인`.
