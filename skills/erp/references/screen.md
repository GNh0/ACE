# Screen skeleton and save flow

Real names come from same-role siblings. Steps inside each handler: [behaviors](behaviors.md). Logic on an existing screen: csharp [screen](../../csharp/references/screen.md).

## Shape

- Read edit modes from the target base form. Map `m_EditState` to `@WORKTYPE` as the caller does; here `Default` never saves and `New`/`Edit`/`Delete` map to uppercase [branches](sp-save.md).
- Member order: `enum SelectType` → fields → constructor → Load → commands (Search, New, Edit, Clear, Save, Delete) → grid events → `QuerySP` → `CallSaveProcedure`.

List search variant (use instead of the header search below):
```csharp
private void XX000100_SearchCommand(object sender, SearchCommandEventArgs e)
{
    if (m_EditState != EditMode.Default) return;

    DataSet ds = QuerySP(SelectType.LIST);
    if (ds == null || ds.Tables.Count == 0) return;

    grdList.DataSource = ds.Tables[0];
    gvwList.BestFitColumns();
    ui.ProtectControls(grdList, true);
}
```

Header + detail excerpts (use only the subscriptions the screen needs):
```csharp
enum SelectType
{
    LIST
  , HEADER
  , DETAIL
}

DataTable dtMaster = null;
string strKeycode = string.Empty;

public XX000100()
{
    InitializeComponent();
    this.Load += XX000100_Load;
    this.SearchCommand += XX000100_SearchCommand;
    this.NewCommand += XX000100_NewCommand;
    this.EditCommand += XX000100_EditCommand;
    this.SaveCommand += XX000100_SaveCommand;
    this.ClearCommand += XX000100_ClearCommand;
    this.DeleteCommand += XX000100_DeleteCommand;

    gvwList.FocusedRowChanged += GvwList_FocusedRowChanged; // with a list
    btnADD.Click += BtnADD_Click;
}

private void XX000100_SearchCommand(object sender, SearchCommandEventArgs e)
{
    if (!(m_EditState == EditMode.Default))
    {
        return;
    }

    ui.ProtectControls(pnMaster, true);
    ui.ProtectControls(grpDetail, true);
    ui.InitControl(grpMaster);
    dtMaster = null;
    grdDetail.DataSource = null;

    DataSet ds = QuerySP(SelectType.HEADER, strKeycode);
    if (ds == null || ds.Tables.Count == 0 || ds.Tables[0].Rows.Count == 0)
    {
        return;
    }

    dtMaster = ds.Tables[0];
    ui.RowToPanel(dtMaster.Rows[0], pnMaster);
    ymdDOCDT.EditValue = dtMaster.Rows[0]["DOCDT"]; // unbound; use the target date conversion

    ds = QuerySP(SelectType.DETAIL, strKeycode);
    if (ds == null || ds.Tables.Count == 0)
    {
        return;
    }

    grdDetail.DataSource = ds.Tables[0];
    gvwDetail.BestFitColumns();
}

private void XX000100_SaveCommand(object sender, SaveCommandEventArgs e)
{
    if (!(m_EditState == EditMode.Edit || m_EditState == EditMode.New))
    {
        return;
    }

    if (MsgYesNo("정말로 선택한 데이터를 저장하시겠습니까?") != DialogResult.Yes)
    {
        return;
    }

    if (CallSaveProcedure() == true)
    {
        Msg("정상처리되었습니다.");
        RunCommand(Cmd.Search);
    }
}

private void BtnADD_Click(object sender, EventArgs e)
{
    if (m_EditState != EditMode.Edit && m_EditState != EditMode.New)
    {
        return;
    }

    DataTable dtDetail = grdDetail.DataSource as DataTable;
    if (dtDetail == null)
    {
        return;
    }

    DataRow drNew = dtDetail.NewRow();
    drNew["DOCNUM"] = strKeycode;
    drNew["SEQ"] = 0;
    drNew["QTY"] = 1; // example default
    dtDetail.Rows.Add(drNew);
}

private DataSet QuerySP(SelectType _selectType, string strKeycode = null)
{
    try
    {
        return db.GetDataSetFromSP("sp_XX000100_SELECT"
                , new DbParameter("@WORKTYPE", _selectType.ToString())
                , new DbParameter("@ORGDIV", userInfo.Orgdiv)
                , new DbParameter("@FRDT", ymdFRDT.YYYYMMDD())
                , new DbParameter("@TODT", ymdTODT.YYYYMMDD())
                , new DbParameter("@DOCNUM", strKeycode)
                );
    }
    catch (Exception ee)
    {
        MsgError(ee.Message);
        return null;
    }
}

private bool CallSaveProcedure()
{
    try
    {
        if (!(m_EditState == EditMode.New || m_EditState == EditMode.Edit) || dtMaster == null)
        {
            return false;
        }

        DataTable dtDetail = grdDetail.DataSource as DataTable;
        if (dtDetail == null)
        {
            return false;
        }

        dtDetail.TableName = "XX110T";
        string strXmlDetail = DataUtil.TableToXml(dtDetail, DataRowState.Added | DataRowState.Modified | DataRowState.Deleted);

        DataTable dtHeader = ui.PanelToTable(DevFunction.MasterDataRowState.New, dtMaster.Clone(), pnMaster);
        if (dtHeader == null || dtHeader.Rows.Count == 0) return false;

        dtHeader.Rows[0]["DOCNUM"] = strKeycode;
        dtHeader.Rows[0]["DOCDT"] = ymdDOCDT.YYYYMMDD();
        dtHeader.TableName = "XX100T";
        string strXml = DataUtil.TableToXml(dtHeader, DataRowState.Added | DataRowState.Modified | DataRowState.Deleted);

        DbParameter dbOutput = new DbParameter("@OUTPUT", ParameterDirection.Output, DbType.String, 20);
        db.SaveTrn("sp_XX000100_SAVE"
                , new DbParameter("@WORKTYPE", m_EditState.ToString().ToUpper())
                , new DbParameter("@ORGDIV", userInfo.Orgdiv)
                , new DbParameter("@USERID", userInfo.UserId)
                , new DbParameter("@USERIP", ui.GetUserPCData())
                , new DbParameter("@XML", strXml)
                , new DbParameter("@XMLDETAIL", strXmlDetail)
                , dbOutput
                );

        strKeycode = dbOutput.Value?.ToString() ?? string.Empty;
        m_EditState = EditMode.Default;
        return true;
    }
    catch (Exception ee)
    {
        ShowExcetion(ee);
        return false;
    }
}
```

- Pair the queries with [sp-select](sp-select.md). The save excerpt covers New/Edit only; use the [delete flow](behaviors.md) and the target’s selected master keys for Delete.
- Before `Tables[n]` require a non-null `DataSet` with more than n tables; before `Rows[0]` require a row. Clear `dtMaster` before querying a header, so a failed query never saves against the previous header.
- Clone only a loaded header schema; for New clear the key and use the sibling’s empty header and detail schemas. If [PanelToTable](framework.md) clones internally, pass the original. Assign [unbound values](contract.md) the SP reads. For an unbound date, also load the control explicitly from the queried row.
- Send the grid table as is. Copy only needed header keys. Leave permanent `SEQ` at 0 on new rows; see [staging order](sp-save.md).
- List screen saving its own rows: `TableToXml(dt, DataRowState.Deleted)` in delete mode, else `Modified`; empty XML returns `false`.

## Saving rules

| Case | Write | Not | Enf |
| --- | --- | --- | --- |
| Save call | `db.SaveTrn`; existing `SaveNoTrn` saves: [sp-save](sp-save.md) | transaction code in the screen; `SaveNoTrn` for a new save | |
| Rows to send | the row-state argument of `TableToXml` | comparing original values column by column | |
| Arguments | `@USERID` = `userInfo.UserId`, `@USERIP` = `ui.GetUserPCData()` (keep `userInfo.UserIP` where used); one `DbParameter` per line, leading commas, SP order, `);` alone | | |
| Date controls | `SetToDay(n)` | `DateTime.Today` | |
| Queries | `QuerySP(SelectType, string key)`; result tables in SP order | `DataRow` arguments; invented flags or signatures (`isBindingList`) instead of the sibling's (`isFlagRowChanged`) | |
| Saves | `CallSaveProcedure()` returns `bool`; success message and re-query only when it returns `true` | success message after a failed save | |
| Exceptions | `catch (Exception ee)` → `MsgError(ee.Message)` or the screen's `ShowExcetion(ee)` | empty `catch {}` | |
| Existing screen | keep its save call, edit mode, `TableName`, row states, result-table order | | |

## Button actions and business checks

- Keep distinct action handlers (approve, finish …) unless asked to combine them. Confirm once, pass the action as `@WORKTYPE` and let its own SP branch set fixed codes, times and amounts, never the new-row branch.
- Selection and edit-mode checks stay on the screen. Required business rules (status, missing values, valid master codes, counts) live once in the SAVE SP before its writes, `RAISERROR` naming the affected codes. On a recheck compare every screen warning with the SP; remove duplicates only within the task's scope.

## Upload templates

- One plain sheet: screen captions in row 1, data from row 2; no guides, styling, examples, markers, dropdowns or extra key column; explain required values, defaults and grouping outside the workbook.
- One row per detail with header inputs repeated. Consecutive rows equal in all required header and business grouping fields form one document; equal rows that are not adjacent start separate documents.
- Ask only for values the program cannot derive, look up or default; omit optional fields unless requested. Accept displayed names, resolve them to codes and report ambiguous matches; use codes where names mean nothing.
- An existing download: read its generator first; import only cells people fill in, never totals or a calculated difference in place of an entered quantity. Compare at least one loaded row with the user's sheet.
- Follow the target's upload and parsing code without extra conversion or rounding, and send rows through the business checks. If the serializer turns missing numbers into zero, carry a parse-error flag in the query schema and XML so the SP can tell invalid input from a real zero.
