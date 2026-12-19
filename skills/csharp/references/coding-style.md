# C# code-behind

## Syntax
- 4 spaces; multi-statement blocks have braces on their own lines. A single-statement body may be braced or unbraced, on the guard's line or the next (`if (m_EditState != EditMode.Default) return;`). Keep else-if and early-return structure.
- Explicit `DataTable`/`DataRow`/`DataSet`/primitive types; keep get blocks, explicit assignments, switch branches. Locals `str`/`dt`/`dr`/`ds` + the screen's habits.
- `TryParse` success and value in separate `if`s; display strings interpolated; SQL/XML/key formats and external identifiers kept; action `Tag`s and `case`s uppercase; leading commas in multi-line arguments and enums; date inputs `ymd` + field.

Bound-table-only getter (when an empty schema is needed, use the framework getter, erp [behaviors](../../erp/references/behaviors.md)):

```csharp
DataTable dtList
{
    get
    {
        return grdList.DataSource as DataTable;
    }
}
```

## Dependencies
- New type: compare the assembly and version a working sibling uses with the target `.csproj` reference and its resolved HintPath; add the reference with the `using` when in scope, else flag it.
- Native DLL bitness: compare deployed path, deployment manifest, machine type with the running process (not build output); propose replacing only the mismatched binary where deployment allows; never embed it or change source.

## Events
- Subscribe in the constructor after `InitializeComponent()` (erp [screen](../../erp/references/screen.md)); leave Designer subscriptions unless asked. Never twice: Designer and constructor, dynamic removal, repository `ButtonClick` + grid `RowCellClick` on one popup.
- Form events in the sibling constructor's exact subscription order, only needed ones (`Shown`, `PrintCommand` too when present). Names: `GvwList_FocusedRowChanged` (control, capitalized, `_` event); form `<screen ID>_<event>`.
- A movement guard (no row change while editing) goes before every early return that could bypass it, including `FocusedRowChanged`'s `FocusedRowHandle < 0` return (filter row).
- Existing query/save calls: arguments, returns, failure/cancel, init/protect/re-query; shared handlers and helpers as they really behave.

## Rows and APIs
Add rows to the `DataTable` directly; check existing helpers before cloning a schema or building an intermediate table. Tell checked from focused rows; follow the real exception/`Msg` path.

```csharp
DataRow drNew = dtList.NewRow();
drNew["ITEMCD"] = drItem["ITEMCD"];
dtList.Rows.Add(drNew);
```

| Case | Write | Not | Enf |
| --- | --- | --- | --- |
| Message | `Msg…` | `MessageBox.Show` | c |
| Subscription | named method | lambda, `delegate` | c |
| Value change | `EditValueChanged` | `TextChanged`, `Leave`, `Validating` | |
| Date string | `ymd.YYYYMMDD()` | `DateTime….ToString("yyyyMMdd")` | |
| Before save | nothing (save reads the DataTable) | `PostEditor()`, `CloseEditor()`, `UpdateCurrentRow()` | c |
| Toolbar permission | program registration (MS060T) | `P_Add`/`Edit`/`Save`/`Delete`/`Copy`/`Print`/`Clear`/`Excel =` | c |
| Filter | `gvw.ActiveFilterString` as siblings | `ColumnFilterInfo`, `FilterInfo =` | c |
| Focus after search/add | `ui.GridRowIndex` where siblings use it | `FocusedRowHandle = GetRowHandle(…)`/number | c |
| Other focus | as siblings | added `FocusedRowHandle =`, `FocusedColumn =` | ? |
| Width, group title | Designer | `MinWidth =`, `grp….Text =` in code | c |
| Fit columns | after search as the skeleton; not with fixed widths asked | `BestFitColumns()` beyond the sibling | ? |
| Delete selected | `DeleteSelectedRows()` | a loop | |
| Row numbers | the SAVE SP | MAX+1 in the screen | |
| SP key | `EditValue` or a key control | a `Tag` | |
| Helpers, save checks | existing boundaries and UI/XML/SP checks; propose limits | a helper for brevity; unasked blocks or confirmations | |
| New detail row | fields XML/SP needs | all header values | |

Checks judge added lines (with `--original`); siblings do not change it. Framework APIs: erp [behaviors](../../erp/references/behaviors.md).

## Numeric formats
| Request | Format | Zero hidden on request |
| --- | --- | --- |
| Thousands, integer | `#,##0` | `#,###` |
| Up to two decimals | `#,##0.##` | `#,###.##` |
| Exactly two decimals | `#,##0.00` | confirm the notation |

- A required format as given, else custom over `N0`/`N2`; check constructor and shared repository init first.
- Totals: `SummaryItem.DisplayFormat`/`GridColumnSummaryItem`; keep suffix, alignment, `SummaryType`, `FieldName`; align related `ToString`/`string.Format`/interpolation.
- Keep type, precision, rounding, culture, negative/zero notation; touch display, masks, repositories only when that property must change.
