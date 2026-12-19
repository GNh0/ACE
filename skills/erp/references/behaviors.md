# Events and common methods per behaviour

Look here first, then in more sibling screens; a new helper is the last resort.

## Commands

Every command handler starts with the `m_EditState` check. After a save or delete refresh with `RunCommand(Cmd.Search)`, never a copy of the query code.

| Event | Inside the handler |
| --- | --- |
| `Load` | in `try`/`catch (Exception ee)`: `code.Bind`/`BindByOrg` for combos and repositories, `ymdFRDT.SetToDay(-90)`, `ymdTODT.SetToDay(0)`, `ui.ProtectControls(…, true)`; search on open only when asked (siblings keep `//RunCommand(Cmd.Search);` commented at the end) |
| `SearchCommand` | mode check → `QuerySP` → `DataSource` → `BestFitColumns()` → `ProtectControls(…, true)`; clear the detail with `ui.InitControl(group)` |
| `NewCommand` | mode check and change → `InitControl` → `ProtectControls(…, false)` → `SetToDay` where needed |
| `EditCommand` | mode check → `FocusedRowHandle < 0`: `MsgWarn("수정 할 행이 선택되지 않았습니다.")`, return → `m_EditState = EditMode.Edit` → `ProtectControls(…, false)` |
| `SaveCommand` | mode check → `MsgYesNo("정말로 선택한 데이터를 저장하시겠습니까?")` not Yes: return → only if `CallSaveProcedure()` returns `true`: `Msg("정상처리되었습니다.")` → search; otherwise the edits stay ([screen](screen.md)) |
| `ClearCommand` | already `Default` → return; else set `Default` → search |
| `DeleteCommand` | mode check → nothing selected: `MsgWarn("삭제 할 행이 선택되지 않았습니다.")` and return → `MsgYesNo(…) != DialogResult.Yes`: return → `EditMode.Delete` → `gvw.DeleteSelectedRows()` → `bool isSave = CallSaveProcedure()` → `Default` → on success `Msg`, search |
| `PrintCommand` | `GetFocusedDataRow()` → `QuerySP(SelectType.PRINT, …)` → build the report → `ShowRibbonPreview()` |
| `CopyCommand` | check selection → change mode → `ProtectControls(…, false)` → re-init keys and dates only |

A new screen compares the sibling's Load calls one by one (caption panel, binding, protection). Controls moved to another container: trace every use of the old parent in initialisation, protection and both directions of panel binding (Load, search, row change, new, edit, copy).

## Grid and inputs

Value-change handlers also fire when a query fills the control: their first line returns when `m_EditState == EditMode.Default`, else each search reruns the calculation and overwrites values.

| Event | Inside the handler |
| --- | --- |
| `gvw.FocusedRowChanged` (show detail) | edit-mode move guard → row `< 0`: `ui.InitControl(group)`, return → `GetFocusedDataRow()` → `QuerySP(SelectType.DETAIL, key)` → `DataSource` → `BestFitColumns()`, or `RowToPanel` |
| `gvw.CellValueChanged` (recalculate) | mode check → `e.Column.FieldName` → `GetRowCellValue` → `SetRowCellValue` |
| `gvw.ShowingEditor` (block editing) | `GetFocusedDataRow()`, mode → `e.Cancel = true` |
| `gvw.DoubleClick` (open or pick) | `GetFocusedDataRow()` → popup `ShowDialog()`, or pass the row back and close |
| `gvw.BeforeLeaveRow` (while editing) | mode check → `Msg` → cancel |
| `rpsbtn.ButtonClick` (cell find) | mode check → `GetFocusedDataRow()` → popup gets `userInfo`, `db` → `ShowDialog() == DialogResult.OK` → copy the picked row (`drItem`) into `dr["FIELD"]` |
| `grp.CustomButtonClick`, `btn.Click` (detail add/delete) | mode check; then the row APIs of csharp [coding-style](../../csharp/references/coding-style.md) |
| `spin.EditValueChanged` (totals) | `Default` → return → compute |
| `cbo.EditValueChanged`, `ymd.EditValueChanged` | mode check → assign, recalc or re-query (`ymd.YYYYMMDD()`) |
| `btn.ButtonClick` (`uxButtonEdit` find) | mode check → popup `ShowDialog()` → assign; attachments `ShowAttPop` |
| `btn.Click` (approve, finish, copy) | mode check → `MsgYesNo` → save ([screen](screen.md)) → `Msg` → search |
| `tab.SelectedPageChanged` | `RunCommand(Cmd.Search)` or `ProtectControls` |

## Common methods

Signatures in the target's framework source; the query and save calls are shown in [screen](screen.md), binding and XML in [framework](framework.md). Use before writing anything new: `ui.ProtectControls(control, bool)` lock/unlock · `code.Bind(code, control)` / `BindByOrg(code, orgdiv, control)` · `ui.InitControl(container)` · `RunCommand(Cmd.…)` · `gvw.BestFitColumns()` · `Msg` / `MsgWarn` / `MsgError` / `MsgYesNo` / `ShowExcetion(ee)` (real spelling) · `gvw.GetFocusedDataRow()` / `GetDataRow(handle)` / `GetSelectedRows()` · `ui.GridRowIndex(…)` (refocus after a re-query) · `ui.RowToPanel(row, panel)` / `PanelToTable` (`dtPanelToTable`).

One query calls the SP once with the project's date accessor and the focused row's key; the procedure mode picks the arguments it uses.

## Locking and popups

- Lock areas with `ProtectControls`; `.Enabled`/`.ReadOnly` only on one button or input toggled by state.
- Partly editable grid: the project's grid and column settings (csharp [grid](../../csharp/references/grid.md)); in edit mode run the sibling's unlock and colour routine after binding, then check no parent or grid lock overrides the editable columns.
- Shared popup: reuse it without adding lists or buttons; exchange only keys and results (display fields and business terms stay in the caller); match returned rows by key, not position. State kept until a screen closes uses one owning-form identity on read, write and close, resolved from the owning screen or active MDI child, never a caller label or the popup's name.

## Recurring patterns

Use one when the requested behaviour needs it:

- **Search bar**: `cboSelectType` (`MainCode = "<screen ID>"`) + `txtSelectText`; every select SP gets `@TYPE = cboSelectType.EditValue`, `@TEXT = txtSelectText.EditValue` as the last two arguments; `Shown`: `cboSelectType.Properties.Columns["CODE"].Visible = false; cboSelectType.ItemIndex = 0;`. Date-basis combo `cboDTGB` (Load, CODE/NAME `DataTable`) → `@DTGB`.
- **Key after save**: last argument `new DbParameter("@OUTPUT", ParameterDirection.Output, DbType.String, 20)` → `strFindKey = dbOutput.Value?.ToString() ?? string.Empty;` → in Search `int irow = ui.GridRowIndex(grd, "KEYCODE", strFindKey); if (irow >= 0) gvw.FocusedRowHandle = irow; strFindKey = string.Empty;`.
- **Row kept while editing**: New/Edit store `nEditBeforeRow = gvw.FocusedRowHandle`; FocusedRowChanged goes back with `MsgWarn("작업 중입니다. 다른행을 선택하실 수 없습니다.")` (guard placement: csharp [coding-style](../../csharp/references/coding-style.md)), else calls `fnFocusedRowChanged()` (detail query + `RowToPanel`).
- **List and edit tabs**: New shows `tabProcess`, hides `tabList`; Save and Clear return; the list tab's `SelectedPageChanged` searches; Load sets `isBtnEditModeSearch = true`.
- **Selected-row actions**: each selected row `if (dr.RowState == DataRowState.Unchanged) dr.SetModified();` → `TableToXml(dt, DataRowState.Modified)`, literal `@WORKTYPE` (`"APP"`, `"FIN"`).
- **List → detail screen**: double-click → `Hashtable ht = new Hashtable(); ht["ROW"] = dr; OpenMenuProgram("<namespace>", "<screen>", "<title>", ht)`; the detail screen overrides `OnTabCallChanged(Hashtable ht)` and searches.
- **Grid table getter**: a grid without a data source gets the sibling's getter, which queries the empty schema and returns the bound table: `DataTable dtList { get { if (grd.DataSource == null) { … QuerySP … } return grd.DataSource as DataTable; } }`. A getter that only returns the bound table is the plain csharp form; use this one when an empty schema is required.
- **Caption buttons**: `pn<Role>Button` in a `uxGroupControl` caption via `SetCaptionPanel(grp, pn)` in Load; else `CustomHeaderButtons` Tag `"ADD"`/`"DEL"` + `grp.CustomButtonClick`.
