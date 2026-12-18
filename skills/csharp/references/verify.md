# Screen ↔ SP contract

With no build or run (the default), screen verification is this table: `file:line` on both sides, strings copied from both, never "should match". Build or run results only when the user asked or allowed; a build proves no display, binding or query timing. Screen-only changes to SP-calling code fill it too. Test a changed SP as the DB mode allows: sql [verify-save](../../sql/references/verify-save.md), [verify](../../sql/references/verify.md).

Start with `contract_diff` (`ace` MCP; shell `python -B <ACE>/skills/erp/scripts/contract_diff.py <screen.cs> <sp.sql> [--source <select.sql>]`); it fills rows 1-7 and 12. Its `match` is static: read every cited line and settle its `check` rows yourself.

Fill the rows whose screen or SP side the change touches (a change to SP arguments, XML path, parsed columns, branches or `SELECT` columns touches every screen row it reaches); one line `범위 밖` for the rest. All rows only for a new screen or a full review.

| # | Contract | Screen (`fw:` framework) | SP | Verdict |
| --- | --- | --- | --- | --- |
| 1 | Transaction owner | save call wraps one? fw: `SaveTrn(` / `SaveNoTrn(` | transaction code? | one owner = match (fw: `SaveTrn` + none, `SaveNoTrn` + `BEGIN TRAN`/`COMMIT`/`CATCH` rollback); both or neither = mismatch. Never drop a `SaveNoTrn` SP's transaction |
| 2 | Arguments | SP name, parameters, Output direction/size; fw: `new DbParameter("@…"` | `CREATE PROCEDURE` list | name, order, count, `OUTPUT`; commented on both sides |
| 3 | Null arguments | possible `null`: arguments defaulting to `null`, `int?`, locals set in some branches, `EditValue` | `= NULL` | `null` is not sent (fw: `new DbParameter("@X", null)`): no default = mismatch ("not supplied") |
| 4 | Mode value | every sendable value: enum members, conversions, default mode when the handler has no mode check; fw: `SelectType`, `m_EditState.ToString()`/`ToUpper()`, `GetEditModeWorkType()`, `DEFAULT`, `EditMode` names from the target `FrmBase.cs` (`<profile>/projects/<PROJECT>.md`) | branches, allowed-value check | each branched or rejected with an error = match; silent pass = mismatch |
| 5 | Serialized table name | name on the serialized table; fw: `dt.TableName = "…"` on that same object (a getter returning a new table loses it) | `OPENXML(…, '/ROOT/…', 1)` | case-sensitive |
| 6 | Row states | states sent, lines changing them; fw: `TableToXml` state argument, `SetModified`/`AcceptChanges`/`DeleteSelectedRows`/`ImportRow` | state branches (fw: `GBN` `NEW`/`MOD`/`DEL`/`UNC`) | each handled or skipped on purpose; states not read = match |
| 7 | Serialized columns | columns and value source: grid schema, panel binding (fw: `BindingField` via `PanelToTable`), code | `WITH` columns | each read column exists and is filled; a missing one is NULL silently, and NULL in `UPDATE … SET` |
| 8 | Result tables | each `ds.Tables[n]` with its mode | `SELECT` order in that branch | per mode and n |
| 9 | Grid columns | `FieldName`s in `Columns.AddRange`, the mode feeding the grid | that mode's columns | all visible match; hidden per criteria |
| 10 | Panel binding | each control's field (fw: `BindingField`, `RowToPanel`) | columns of the row shown | per control and result |
| 11 | Names in code | `dr["…"]`, `NewRow` assignments, `Select`/`GridRowIndex` filters | columns of the mode that built the row | per column; generated values in the SP's format |
| 12 | Key after save | Output read → re-query/focus; fw: `parmOutput.Value` (`SaveTrn`), `.parm.Value` (`SaveNoTrn`) → `GridRowIndex` | `SET @OUTPUT` per branch | survives branches without a value (delete); unused = `해당 없음` |

- Cells: path, line, strings (`dt.TableName = "DOC_DETAIL"` ↔ `'/ROOT/DOC_DETAIL'`). Rows 7, 9, 11: `24/24 일치` plus each mismatch's name and line.
- Not found: `미확인` + reason. `불일치`: fix it or lead the answer with it; not executed: `불일치(정적, 실행 미확인)`.

## Criteria
- One SELECT SP, several modes: pair each mode with its grid, panel, table (`DataSource =`, panel fill); rows 8-11 per mode.
- Hidden column or control not in the result, `Visible = false`, not parsed, not read by code → `영향 없음`, count only; any one hit → mismatch.
- Popup or other-grid values: compare with the SP/mode that built that row (rows 10, 11); popup SP unread = `미확인`.
- Columns built in code: cite `Columns.Add`/`FieldName`; auto-generated from `DataSource` → row 9 `해당 없음`.
- Framework criteria and a worked example: erp [contract](../../erp/references/contract.md).

## Finding evidence
Run `cs_outline`, `cs_field_usage`, `sql_outline`; read the cited lines. Without the tools:
- Screen: DB call lines (`SqlCommand`/`ExecuteNonQuery`/`Fill` or the wrapper), argument sources, enum members and mode assignments to the sent string, `TableName =`, serializer, panel → table copies, `.DataSource =`, `Tables[`, the mode that built the saved schema (getters often query an empty key).
- Designer: membership from `Columns.AddRange`, not prefixes: `^\s+this\.col\w+[,}]`, `\.FieldName = `, the panel binding property, `\.Visible = (true|false)`, `<panel>\.Controls\.Add\(`, `Expression = `.
- SP: a `.sql` file's lines; else the DB definition saved to a task file (sql verify), cited `DB 정의` (reading is not running; lines differ from SSMS Modify, which prepends `SET` lines). Never cite code in `/* */`. No DB, no file: `미확인`.
