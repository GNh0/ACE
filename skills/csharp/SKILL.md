---
name: csharp
description: Use before creating or editing a C# WinForms/DevExpress screen, Designer file, grid, UserControl, XtraReport or workbook export, or when checking a screen's calls against its SPs. Not for SQL-only or PowerBuilder-only tasks.
---

# C# screens

Follow [work](../work/SKILL.md); in a framework project (named in the local [profile](../erp/references/profile.md)) also [erp](../erp/SKILL.md).

## Start
1. Before editing read a same-role sibling screen of the target project, the changed code's callers, callees and init path, and the original Designer.
2. A screen you did not write: `ace` MCP `cs_outline`, `cs_field_usage` (shell `python -B <ACE>/skills/csharp/scripts/cs_outline.py <X.cs>` or `--field <FIELD> <paths>`); read the cited lines before editing.

| Read | When the task |
| --- | --- |
| [designer](references/designer.md) | creates a screen; adds, moves, renames, hides controls; captions; migration |
| [grid](references/grid.md) | creates a grid or changes columns, repositories, footer, selection |
| [screen](references/screen.md) | connects logic to an existing screen; UserControls, timers, repeated queries, rebinding |
| [coding-style](references/coding-style.md) | writes code-behind; assembly or DLL errors |
| [reports](references/reports.md) | report definitions, previews, printing, workbook exports |
| [verify](references/verify.md) | reviews a screen ↔ SP contract, or changes a call, binding, serialized field, result consumer or the supplying SP |

## Rules
| Case | Write | Not | Enf |
| --- | --- | --- | --- |
| Scope | only requested members; keep existing properties, events, branches, transactions, bindings, user edits (`Width`, order, `Font`, `Visible`) | other members | ? |
| Control | project UserControl (profile prefix, e.g. `ux…`), else DevExpress; containers and alignment as siblings (`GroupControl`, `SplitterControl`) | plain WinForms (`TextBox`, `Label`, `Button`, `DataGridView`) | |
| Placed beside a group | next to it, same parent | inside it | ? |
| Existing layout | parents, group sides, unspecified sizes and positions, even when tight; report each change as asked or revert it | shrinking or moving for room | ? |
| Library members | only what the target type actually exposes (verify manually); a supported equivalent; re-check after each regeneration | members from a reference or regeneration (`_isPecentType`, `HideGroupHeaderOnExport`) | c (token check below) |
| Layout, events | static layout in Designer; handlers per [coding-style](references/coding-style.md) | new `+=` in `InitializeComponent` | c |
| Data access | the project's `db` | own `SqlConnection`/`SqlCommand` | |
| Screen + SP | sql skill and the [contract table](references/verify.md) | | |
| Layout changed | answer has `컨트롤 \| 부모 \| X, Y \| W, H` | no-overlap claims from arithmetic or a build | |

`?` rows: listed for existing controls only, with `--original`. On profile-prefixed controls the checker compares leaf property names with original tokens, sibling property names and solution tokens. An unknown name fails only with a complete scan; otherwise it is listed.

## Self-check
Run it yourself every time (hooks may skip): fix `[실패]`, rerun, paste `ACE-CHECK: PASS …`, judge `[확인]`.

```
python -B <ACE>/skills/csharp/scripts/check_designer.py <X.Designer.cs> --original <orig> --sibling <sibling.Designer.cs> [<more-siblings> …]
python -B <ACE>/skills/csharp/scripts/check_designer.py <X.cs> --original <orig>
```

New file: no `--original`. Rewrite: also run without `--original`, as the Stop hook does; use the original run for the structural diff. No `.sln` above it: `--project <solution root>`.
Report: sibling adherence (`file:line`); scenarios (normal, none/multi-select, empty, deleted row's Original key, locked, failed save keeping edits, re-query/resize) as `실행 / 정적 대조(파일:줄) / 미확인`.
