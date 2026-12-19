# Events and common methods per behaviour

Look here first, then in more sibling screens; a new helper is the last resort.

## Commands

Start each command handler with the `m_EditState` check. Check search permission before any mode reset. Refresh only after a successful save or delete, via `RunCommand(Cmd.Search)`. For every query apply the [result guards](screen.md).

| Event | Inside the handler |
| --- | --- |
| `Load` | in `try`/`catch (Exception ee)`: `code.Bind`/`BindByOrg` for combos and repositories, `ymdFRDT.SetToDay(-90)`, `ymdTODT.SetToDay(0)`, `ui.ProtectControls(…, true)`; search on open only when asked (siblings keep `//RunCommand(Cmd.Search);` commented at the end) |
| `SearchCommand` | mode check → `QuerySP` → `DataSource` → `BestFitColumns()` → `ProtectControls(…, true)`; clear the detail with `ui.InitControl(group)` |
| `NewCommand` | mode check and change → `InitControl` → `ProtectControls(…, false)` → `SetToDay` where needed |
| `EditCommand` | mode check → `FocusedRowHandle < 0`: `MsgWarn` (수정 할 행이 선택되지 않았습니다.), return → `m_EditState = EditMode.Edit` → `ProtectControls(…, false)` |
| `SaveCommand` | mode check → `MsgYesNo` → [confirmation and success paths](screen.md); keep edits on cancellation or failure |
| `ClearCommand` | already `Default` → return; else set `Default` → search |
| `DeleteCommand` | mode check → nothing selected: `MsgWarn` (삭제 할 행이 선택되지 않았습니다.) and return → `MsgYesNo(…) != DialogResult.Yes`: return → `EditMode.Delete` → `gvw.DeleteSelectedRows()` → `bool isSave = CallSaveProcedure()` → `Default` → on success `Msg`, search |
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
| `btn.Click` (approve, finish, copy) | mode check → `MsgYesNo` → save ([screen](screen.md)) → on success `Msg`, search |
| `tab.SelectedPageChanged` | `RunCommand(Cmd.Search)` or `ProtectControls` |

## Common methods

Check signatures in the framework before writing new methods. Use `ui.ProtectControls(control, bool)`, `code.BindByOrg(code, orgdiv, control)`, `ui.InitControl(container)`, `gvw.GetDataRow(handle)`, `dtPanelToTable`; see [screen](screen.md) for calls and messages and [framework](framework.md) for binding and XML.

Call the SP once per query with the focused key and the [project date accessor](../../csharp/references/coding-style.md); each mode picks the arguments it uses.

## Locking and popups

- Lock areas with `ProtectControls`; `.Enabled`/`.ReadOnly` only on one button or input toggled by state.
- Partly editable grid: the project's grid and column settings (csharp [grid](../../csharp/references/grid.md)); in edit mode run the sibling's unlock and colour routine after binding, then check no parent or grid lock overrides the editable columns.
- Shared popup: reuse it without adding lists or buttons; exchange only keys and results (display fields and business terms stay in the caller); match returned rows by key, not position. State kept until a screen closes uses one owning-form identity on read, write and close, resolved from the owning screen or active MDI child, never a caller label or the popup's name.

## Recurring patterns

Use one when the requested behaviour needs it:

- **Search bar**: `cboSelectType` (`MainCode = "<screen ID>"`) + `txtSelectText`; every select SP gets `@TYPE = cboSelectType.EditValue`, `@TEXT = txtSelectText.EditValue` as the last two arguments; `Shown`: `cboSelectType.Properties.Columns["CODE"].Visible = false; cboSelectType.ItemIndex = 0;`. Date-basis combo `cboDTGB` (Load, CODE/NAME `DataTable`) → `@DTGB`.
- **Key after save**: last argument `new DbParameter("@OUTPUT", ParameterDirection.Output, DbType.String, 20)` → `strFindKey = dbOutput.Value?.ToString() ?? string.Empty;` → in Search `int irow = ui.GridRowIndex(grd, "KEYCODE", strFindKey); if (irow >= 0) gvw.FocusedRowHandle = irow; strFindKey = string.Empty;`.
- **Row kept while editing**: New/Edit store `nEditBeforeRow = gvw.FocusedRowHandle`; FocusedRowChanged goes back with `MsgWarn` (작업 중입니다. 다른행을 선택하실 수 없습니다.) (guard placement: csharp [coding-style](../../csharp/references/coding-style.md)), else calls `fnFocusedRowChanged()` (detail query + `RowToPanel`).
- **List and edit tabs**: New shows `tabProcess`, hides `tabList`; Save and Clear return; the list tab's `SelectedPageChanged` searches; Load sets `isBtnEditModeSearch = true`.
- **Selected-row actions**: each selected row `if (dr.RowState == DataRowState.Unchanged) dr.SetModified();` → `TableToXml(dt, DataRowState.Modified)`, literal `@WORKTYPE` (`"APP"`, `"FIN"`).
- **List → detail screen**: double-click → `Hashtable ht = new Hashtable(); ht["ROW"] = dr; OpenMenuProgram("<namespace>", "<screen>", "<title>", ht)`; the detail screen overrides `OnTabCallChanged(Hashtable ht)` and searches.
- **Grid table getter**: a grid without a data source gets the sibling's getter, which queries the empty schema and returns the bound table: `DataTable dtList { get { if (grd.DataSource == null) { … QuerySP … } return grd.DataSource as DataTable; } }`. See the [plain getter](../../csharp/references/coding-style.md).
- **Caption buttons**: `pn<Role>Button` in a `uxGroupControl` caption via `SetCaptionPanel(grp, pn)` in Load; else `CustomHeaderButtons` Tag `"ADD"`/`"DEL"` + `grp.CustomButtonClick`.
