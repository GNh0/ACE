---
name: csharp
description: WinForms/DevExpress screens, Designer, grids, UserControls, and XtraReports. Use before creating or editing C# forms, Designer files, grids, or reports ("화면 고쳐", "그리드 추가", "디자이너 수정", "보고서"). Not for SQL-only or PowerBuilder-only tasks.
---

# C# screens

Follow [work](../work/SKILL.md). Framework projects (the base library, base forms and projects named in the local [profile](../erp/references/profile.md)): also follow [erp](../erp/SKILL.md). Read only the reference row below that matches the task, one file per read.

## Start

1. Read [lessons](references/lessons.md) and the local `csharp.md` record.
2. Read a same-role sibling screen in the target project plus callers/callees, init, and the original Designer before editing; record the sibling and followed patterns in the work contract.

| Condition | Read |
| --- | --- |
| New screen or adding controls | [designer](references/designer.md), [grid](references/grid.md); framework skeleton/`ux` controls: erp skill |
| Adding or changing grid columns | [grid](references/grid.md) |
| Connecting logic to an existing screen | [screen-change](references/screen-change.md); framework save/delete/events: erp skill |
| Syntax, event wiring, formats, banned APIs, assembly references or DLL errors | [coding-style](references/coding-style.md) |
| Screen ↔ SP contract check | `ace` MCP `contract_diff` first, then [verify](references/verify.md), [verify-evidence](references/verify-evidence.md); framework rows: erp skill |
| Reading a screen you did not write (SP calls and their parameters, grid columns, binding fields, where a field is used) | `ace` MCP `cs_outline`, `cs_field_usage` (shell: `python -B <skill folder>/scripts/cs_outline.py`); read the cited lines before editing |
| Migration, UserControls/timers, XtraReports or workbook exports | [designer](references/designer.md); [screen-behavior](references/screen-behavior.md); [reports](references/reports.md) |

## Always-keep rules

`(c)` = checked by `check_designer.py`.

```
Follow target siblings for structure and alignment, keep unspecified sizes and placements, and use only members present in the target library.
```

- Change only requested members; keep existing properties, events, and user edits (`Width`, order, `Font`, `Visible`). [coding-style](references/coding-style.md#priority-of-requirements)
- Target `u_…` UserControl first, DevExpress otherwise, never plain WinForms. [designer](references/designer.md#choosing-a-control)
- Follow target siblings for `GroupControl` containers, `SplitterControl`, and alignment; place beside a group ("옆에 두라"), never inside it; keep existing control parents, group sides, and unspecified sizes (the checker lists changes as `[확인]`: report each as asked or revert it). [designer](references/designer.md#structural-review)
- (c) Verify every property/member exists in the target library (on the profile's own control types: fails when the name is in no other `.cs` of the target solution and not in the original; `[확인]` when the solution cannot be scanned), and re-check after every Designer regeneration. [designer](references/designer.md#structural-review)
- (c) No Designer default names (`uxLabel17`, `gridColumn3`); `grdList`/`gvwList`/`colList_…`; no column `Font`/alignment. [grid](references/grid.md)
- Grid options stay at the HTML defaults; no column formats unless asked. [grid](references/grid.md)
- (c) Numeric columns `rpsSpin…`, code columns `rpscbo…`; add a `…건` Count footer on the first non-editable column only for record grids when the same-role sibling grid has one (leave it out on statistics/aggregate grids or when the sibling has none). [grid](references/grid.md#footer)
- (c) Layout in Designer; named `+=` handlers in constructor; no `MessageBox`, `CloseEditor`, `P_*`, `FilterInfo` (braced and brace-less one-statement bodies are both allowed; not checked). [coding-style](references/coding-style.md#not-used)
- No own DB. [coding-style](references/coding-style.md#not-used)
- Screen + SP change: follow sql skill and verify arguments (null defaults), `TableName`, row states, result order, `FieldName`. [verify](references/verify.md#contract-table)

| Excuse | Reality |
| --- | --- |
| "Copied from reference / Designer regenerated it" | Remove properties absent from the target library (`_isPecentType`, `HideGroupHeaderOnExport`); re-check after every Designer regeneration. |
| "Tight space, so I shrunk sizes / put it in the group" | Follow "옆에 두라" literally (beside, not inside); keep unspecified sizes unchanged; match sibling group controls and splitters. |
| "Grids always get a Count footer" | Add Count (`…건`) on the first non-editable column only on record grids whose same-role sibling grid has one; omit it on statistics/aggregate grids or when the sibling has none. |
| "Math shows no overlap / build passed" | Include a coordinate table (`컨트롤 \| 부모 \| X, Y \| W, H`) in the answer for every layout change; build never checks alignment. |

## Self-check

Run `check_designer.py` yourself every time (host hooks may skip); fix `[실패]`, rerun, paste `ACE-CHECK: PASS …`, and judge `[확인]`:

```
python <ACE>/skills/csharp/scripts/check_designer.py <X.Designer.cs> --original <orig> --sibling <sibling.Designer.cs>
python <ACE>/skills/csharp/scripts/check_designer.py <X.cs> --original <orig>
```

New file: omit `--original`; pass `--project <solution root>` if the project root is not detected.
Report: sibling adherence (`file:line`), layout coordinate table (when layout changed), [contract table](references/verify.md) (when SP calls changed), and scenario table (normal, none/multi-select, empty, deleted Original key, locked, failed save keeping edits, re-query/resize) with evidence `실행 / 정적 대조(파일:줄) / 미확인`.
