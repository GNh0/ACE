# Framework library: binding, XML, DB calls

The example library's behaviour; in a real project confirm overloads and calls in its framework source: panel mapping in `DevFunction` (`RowToPanel`, `PanelToTable`, `MakeDataRow`), XML in `DataUtil` (`TableToXml`), parameters and save calls in `DbParameter`/`DBConnect`, combo binding in `SystemCode`; the base form shows the `ui`, `code`, `db` objects it provides. Map these example names locally. Project-only differences: `<profile>/projects/<PROJECT>.md`.

| Task | Behaviour |
| --- | --- |
| Row → panel | `ui.RowToPanel` walks child controls recursively and fills each supported editor whose `BindingField` names a column; hidden controls too |
| Panel → table | `PanelToTable` clones the input schema and fills one row with each bound control's `Text`/`EditValue` as string (dates via `ToShortDateString()`); unbound controls and columns outside the schema are skipped, so unbound columns stay NULL. After `AcceptChanges`: New → Added, Mod → Modified |
| Hidden keys | `_isKey` only drives edit protection; mapping depends on `BindingField`, schema and container (a hidden control and a schema column both `ROW_KEY` put the key into the row) |
| Table → XML | `TableToXml(dt)` ends editing and takes Added/Modified/Deleted rows; the state argument is a bit mask (adding Unchanged sends untouched queried rows). Deleted rows use Original values |
| XML rows | root `ROOT`, row element = `TableName` (empty → `Table`; `SAMPLE_ROWS` needs `/ROOT/SAMPLE_ROWS`). Each row gets a `GBN` attribute first (`NEW`/`MOD`/`DEL`/`UNC`); a same-named column would overwrite it, so add none. No rows → root only |
| NULL values | a column missing from the table has no attribute → NULL in the SP. Present but NULL: non-deleted rows send `0` for Decimal (omitted when the third argument is `false`; the default overload passes `true`), an empty string otherwise; deleted rows omit NULL attributes |
| Dates, strings | DateTime with zero time → `yyyyMMdd`, else `yyyy-MM-dd HH:mm:ss`; `DateTime.MinValue` → empty; deleted rows always `yyyyMMdd`. String columns ending in `DT` lose `-` |
| Null argument | `new DbParameter("@X", null)` carries `null`, not `DBNull`; ADO.NET does not send it, so an argument without a default fails "expects parameter … which was not supplied" |
| Save call | `SaveTrn` begins and commits (or rolls back) a transaction on the connection, sets Output sizes to 8000, writes Output values back to `DbParameter.Value`, returns the last one as string. `SaveNoTrn` has no transaction and writes no Output back: read `.parm.Value` |
| Code combos | `code.Bind(id, …)` and `BindByOrg(id, orgdiv, …)` share the CODE/NAME path, without site filter, when the id is in the common code list; other ids go through `GetCode(id)` / `GetorgdivCode(id, orgdiv)` |
