# Screen ↔ SP contract: framework criteria

Contract table, its framework strings and `contract_diff`: csharp [verify](../../csharp/references/verify.md) (row numbers below are its rows). Rollback-test XML: sql [verify-save](../../sql/references/verify-save.md). Library facts: [framework](framework.md).

## XML schema

- A single value of a saved row travels in that row's XML, bound like the query column; no extra parameter or one-column XML. Only a separate collection gets its own rows.
- A new table for XML clones the sibling query's result schema, not the DB table. Compare each serialized `DataColumn.ColumnName`, case included, with the `OPENXML WITH` name or mapping; a case-insensitive C# assignment does not prove the emitted spelling.

## Criteria

- An SP expecting `UNC` needs the screen to add Unchanged; NULL and date serialization by row state and overload: [framework](framework.md).
- A getter calling `QuerySP(DETAIL, string.Empty)` when `DataSource == null` makes that mode's result the source of the save XML columns (row 7).
- For a `WITH` column without a `BindingField` cite the assignment (`dtMaster.Rows[0]["…"] = …`); none = mismatch.
- Panel headers use `PanelToTable(New)` and go out as `NEW` even in edit mode: SP ignoring header `GBN` = match, reading it = mismatch.
- Delete sent as list rows: cite the `ImportRow` (state kept, usually Unchanged) or `SetModified` line with the `TableToXml` state, and check in row 3 whether other XML arguments stay `null`.
- Mode values (row 4): a literal sent for a valid action that the SP rejects is a mismatch; an invalid or default mode the SP rejects on purpose is a handled guard (match). Classify after reading the caller.

## Example rows

From two screens (header panel + detail grid with `SaveTrn`; two XMLs with `SaveNoTrn`); matching rows are trimmed here, real answers list every row.

| # | Contract | Screen | SP | Verdict |
| --- | --- | --- | --- | --- |
| 1 | Save call | `XX000200.cs:336` `SaveNoTrn("sp_XX000200_SAVE"` | DB 정의 `:214-215` `BEGIN TRY`·`BEGIN TRANSACTION`, `:546` COMMIT, `:551` ROLLBACK | 일치 |
| 3 | Null arguments | `XX000100.cs:253` `string strXmlDetail = null;`, delete branch (254-265) never assigns → `:283` `@XML_DETAIL` | DB 정의 `:12` `@XML_DETAIL VARCHAR(MAX)`, no default | **불일치(정적, 실행 미확인)**: "not supplied" on delete |
| 4 | `@WORKTYPE` | `:278` `m_EditState.ToString()`; enum `DEFAULT`·`EDIT`·`NEW`·`DELETE`; save handler has no mode check → `DEFAULT` possible | DB 정의 `:70` `NOT IN ('NEW', 'EDIT', 'DELETE')` → RAISERROR | 일치 (SP rejects DEFAULT) |
| 7 | XML columns | detail schema = `sp_XX000100_SELECT` DETAIL `:71-102` | `sp_XX000100_SAVE` `:131-153` `WITH` 23 columns | **21/23 일치, 불일치 2**: `SPEC1` (`:137`), `SPEC2` (`:138`) missing → NULL; `:370-371` MOD UPDATE overwrites both with NULL |
| 12 | Key after save | `XX000100.cs:287` `strFindKey = parmOutput.Value` → `:121` `GridRowIndex(…, "DOCNUM", strFindKey)` | `:529` `SET @OUTPUT = @DOCNUM` (NEW·EDIT only) | 일치 (delete → NULL → empty string) |

## Impact before changing an SP

Any change to an existing SP's parameters, result columns, rows written (tables, keys, values), numbering keys or `RAISERROR` conditions, even with the same signature. Before it, list the dependents with evidence:

- Screens: search the solution for the SP name (`.cs`, `.Designer.cs`, string constants); note each call (`SaveTrn`/`SaveNoTrn`, `DbParameter` list, grid-bound columns).
- Other SPs and functions: `SELECT OBJECT_NAME(object_id) FROM sys.sql_modules WHERE definition LIKE '%<SP name>%'` on the project DB, only when the [DB mode](../../work/references/db-modes.md) permits reads; otherwise list the dependency as unverified.
- Tables written and the screens reading them (a changed key or sequence shows there).

Write `영향: 화면 …, SP …, 테이블 …` first and mark what you could not check `미확인`. Afterwards every changed item in the real diff must be in the list, and the scenario table covers each affected caller. An incompatible result change (return type, columns) also checks the deployed caller: lead with the rebuild and rollout order, and never apply the live definition before a compatible screen build is deployed with it.

## Screen migration

- Include called procedures. A missing target column never means skipping a procedure: comment the unavailable column, pair each omitted INSERT column with its value in comments, mark required target-only columns and verify their source. Keep active columns in the target layout.
- Test compilation and rollback with a temporary procedure when the [DB mode](../../work/references/db-modes.md) allows.
- New objects use the user's field terms and the target naming (`sp_<popup>_SELECT`, `sp_<popup>_SAVE`); settle ambiguous names in the contract. Omit unused modes, arguments and unreachable checks, never required common arguments; a required slot without a value follows the sibling's null convention.
