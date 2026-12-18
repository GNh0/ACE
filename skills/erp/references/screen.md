# Screen skeleton and save flow

Names are the example profile's ([profile](profile.md)); real ones come from same-role siblings. Steps inside each handler: [behaviors](behaviors.md). Logic on an existing screen: csharp [screen](../../csharp/references/screen.md).

## Shape

- Edit-mode names come from the target base form's enum; `m_EditState.ToString().ToUpper()` is the SAVE SP's `@WORKTYPE`, so the SP branches use the same names. Examples here and in [sp-save](sp-save.md) use `Default`/`New`/`Edit`/`Delete`.
- Member order: `enum SelectType` (its members are the SELECT SP's `@WORKTYPE` values) → fields → constructor (`InitializeComponent()`, then every `+=`: Load, the toolbar commands, grid and button events; csharp [coding-style](../../csharp/references/coding-style.md)) → Load → commands (Search, New, Edit, Clear, Save, Delete) → grid events → `QuerySP` → `CallSaveProcedure`.

```csharp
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
    }
    return null;
}

private bool CallSaveProcedure()
{
    try
    {
        if (m_EditState == EditMode.Default)
        {
            return false;
        }

        DataTable dtDetail = grdDetail.DataSource as DataTable;
        if (dtDetail == null)
        {
            return false;
        }

        dtDetail.TableName = "DOC_DETAIL";
        string strXmlDetail = DataUtil.TableToXml(dtDetail, DataRowState.Added | DataRowState.Modified | DataRowState.Deleted);

        DataTable dtHeader = ui.PanelToTable(DevFunction.MasterDataRowState.New, dtMaster.Clone(), grpMaster);
        dtHeader.TableName = "DOC_HEADER";
        string strXml = DataUtil.TableToXml(dtHeader, DataRowState.Added | DataRowState.Modified | DataRowState.Deleted);

        db.SaveTrn("sp_XX000100_SAVE"
                , new DbParameter("@WORKTYPE", m_EditState.ToString().ToUpper())
                , new DbParameter("@ORGDIV", userInfo.Orgdiv)
                , new DbParameter("@USERID", userInfo.UserId)
                , new DbParameter("@USERIP", ui.GetUserPCData())
                , new DbParameter("@XML", strXml)
                , new DbParameter("@XMLDETAIL", strXmlDetail)
                );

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

- Header panel: Search sets `Default`, protects panel and detail, `InitControl`s the panel, queries `HEADER` and shows its one row with `ui.RowToPanel(dtMaster.Rows[0], pnMaster)`, then queries `DETAIL` into the grid. `ui.PanelToTable` turns the panel back into a one-row table with the queried schema (some projects clone inside, so the original table may be passed); only columns whose control `BindingField` equals the column get a value, so assign the others in code if the SP reads them.
- Detail grid: its table goes to XML as is; added, modified and deleted rows travel together and the SP splits them by `GBN`. A new row is `NewRow()` → assign → `Rows.Add()`, copying only the header keys the detail needs; `SEQ` stays 0 because the SP numbers it.
- List screen saving its own rows: `TableName` set, `TableToXml(dt, DataRowState.Deleted)` in delete mode, else `Modified`; empty XML returns `false`.
- Each `TableName` equals the SP's `OPENXML` path `/ROOT/<TableName>`.

## Saving rules

| Case | Write | Not |
| --- | --- | --- |
| Save call | `db.SaveTrn`; existing `SaveNoTrn` saves: [sp-save](sp-save.md) | transaction code in the screen; `SaveNoTrn` for a new save |
| Rows to send | the row-state argument of `TableToXml` | comparing original values column by column |
| Arguments | `@USERID` = `userInfo.UserId`, `@USERIP` = `ui.GetUserPCData()` (keep `userInfo.UserIP` where used); one `DbParameter` per line, leading commas, SP order, `);` alone | |
| Dates | `SetToDay(n)` to initialise, `YYYYMMDD()` for SP arguments | `DateTime.Today` into a date control |
| Queries | `QuerySP(SelectType, string key)`; result tables in SP order | `DataRow` arguments; invented flags or signatures (`isBindingList`) instead of the sibling's (`isFlagRowChanged`) |
| Saves | `CallSaveProcedure()` returns `bool`; success message and re-query in the caller | |
| Exceptions | `catch (Exception ee)` → `MsgError(ee.Message)` or the screen's `ShowExcetion(ee)` | empty `catch {}` |
| Existing screen | keep its save call, edit mode, `TableName`, row states, result-table order | |

## Button actions and business checks

- Keep distinct action handlers (approve, finish …) unless asked to combine them. Confirm once, pass the action as `@WORKTYPE` and let its own SP branch set fixed codes, times and amounts, never the new-row branch. Normal saves keep the project's edit mode.
- Selection and edit-mode checks stay on the screen. Required business rules (status, missing values, valid master codes, counts) live once in the SAVE SP before its writes, `RAISERROR` naming the affected codes. Invent no checks. On a recheck compare every screen warning with the SP; remove duplicates only within the task's scope.

## Upload templates

- One plain sheet: screen captions in row 1, data from row 2; no guides, styling, examples, markers, dropdowns or extra key column; explain required values, defaults and grouping outside the workbook.
- One row per detail with header inputs repeated. Consecutive rows equal in all required header and business grouping fields form one document; equal rows that are not adjacent start separate documents.
- Ask only for values the program cannot derive, look up or default; omit optional fields unless requested. Accept displayed names, resolve them to codes and report ambiguous matches; use codes where names mean nothing.
- An existing download: read its generator first; import only cells people fill in, never totals or a calculated difference in place of an entered quantity. Compare at least one loaded row with the user's sheet.
- Follow the target's upload and parsing code without extra conversion or rounding, and send rows through the business checks. If the serializer turns missing numbers into zero, carry a parse-error flag in the query schema and XML so the SP can tell invalid input from a real zero.
