# Screen ↔ SP contract

With no build or run (the default), screen verification is this table, never "should match". Build or run results only when the user asked or allowed; a build proves no display, binding or query timing. Screen-only changes to SP-calling code fill it too. Test a changed SP as the DB mode allows: sql [verify-save](../../sql/references/verify-save.md), [verify](../../sql/references/verify.md).

Start with `contract_diff` (`ace` MCP; shell `python -B <ACE>/skills/erp/scripts/contract_diff.py <screen.cs> <sp.sql> [--source <select.sql>]`). It can supply candidate evidence for rows 1-7 and 12; rows it does not return and its `check` rows you complete yourself, and its `match` is static: read every cited line. The tool may flag even a deliberately rejected literal; classify it by row 4.

Fill the rows the change touches; one line `범위 밖` for the rest. All rows only for a new screen or a full review.

| Changed | Rows |
| --- | --- |
| Save call, SP name | 1, 2 |
| Parameter added, removed, reordered, value | 2, 3 |
| Mode value sent, mode assignment or check | 4 |
| Serialized (XML) table name, saved table | 5, 6, 7 |
| Row states before serializing | 6 |
| Panel binding, panel → table copy | 7, 10 |
| Grid column, `FieldName` | 9 |
| Result table index, `DataSource =` | 8, 9 |
| `dr["…"]`, `NewRow` assignment, `Select` filter | 11 |
| Output argument, re-query/focus after save | 12 |
| SP arguments, XML path, parsed columns, branches, `SELECT` columns | every screen row it reaches |

| # | Contract | Screen (`fw:` framework) | SP | Verdict |
| --- | --- | --- | --- | --- |
| 1 | Transaction owner | call wraps a transaction? (quote the call line) | transaction code? | exactly one owner = match; both or neither = mismatch ([caller table](../../sql/references/save.md); fw: erp [sp-save](../../erp/references/sp-save.md)) |
| 2 | Arguments | SP name, parameters, Output direction/size; fw: `new DbParameter("@…"` | `CREATE PROCEDURE` list | name, order, count, `OUTPUT`; input and output SQL types, lengths, precision, scale compatible with the values sent; commented on both sides |
| 3 | Null arguments | possible `null`: arguments defaulting to `null`, `int?`, locals set in some branches, `EditValue` | `= NULL` | a `null` value is not sent ([framework](../../erp/references/framework.md)): no default = mismatch ("not supplied") |
| 4 | Mode value | every sendable value: enum members, conversions, default mode when the handler has no mode check; fw: `SelectType`, `m_EditState.ToString()`/`ToUpper()`, `GetEditModeWorkType()`, `DEFAULT`, `EditMode` names from the target `FrmBase.cs` (`<profile>/projects/<PROJECT>.md`) | branches, allowed-value check | read the caller first: a value for a valid action has its branch = match; rejected or passing silently = mismatch; an invalid/default mode the SP rejects with an error = handled guard (match) |
| 5 | Serialized table name | name on the serialized table; fw: `dt.TableName = "…"` on that same object (a getter returning a new table loses it) | `OPENXML(…, '/ROOT/…', 1)` | case-sensitive |
| 6 | Row states | states sent, lines changing them; fw: `TableToXml` state argument, `SetModified`/`AcceptChanges`/`DeleteSelectedRows`/`ImportRow` | state branches (fw: `GBN` `NEW`/`MOD`/`DEL`/`UNC`) | each handled or skipped on purpose; states not read = match |
| 7 | Serialized columns | columns and value source: grid schema, panel binding (fw: `BindingField` via `PanelToTable`), code | `WITH` columns | each read column exists and is filled, names compared case-sensitively; a missing one is NULL silently, and NULL in `UPDATE … SET` |
| 8 | Result tables | each `ds.Tables[n]` with its mode | `SELECT` order in that branch | per mode and n |
| 9 | Grid columns | `FieldName`s in `Columns.AddRange`, the mode feeding the grid | that mode's columns | all visible match; hidden per criteria |
| 10 | Panel binding | each control's field (fw: `BindingField`, `RowToPanel`) | columns of the row shown | per control and result |
| 11 | Names in code | `dr["…"]`, `NewRow` assignments, `Select`/`GridRowIndex` filters | columns of the mode that built the row | per column; generated values in the SP's format |
| 12 | Key after save | Output read ([framework](../../erp/references/framework.md)) → re-query/focus (fw: `GridRowIndex`) | `SET @OUTPUT` per branch | survives branches without a value (delete); unused = `해당 없음` |

- Cells: path, line and the strings copied from both sides (`dt.TableName = "DOC_DETAIL"` ↔ `'/ROOT/DOC_DETAIL'`). Rows 7, 9, 11: `24/24 일치` plus each mismatch's name and line.
- Not found: `미확인` + reason. `불일치`: in implementation fix the in-scope ones or lead the answer with them; in a review report them without editing; not executed: `불일치(정적, 실행 미확인)`.

## Criteria
- One SELECT SP, several modes: pair each mode with its grid, panel, table (`DataSource =`, panel fill); rows 8-11 per mode.
- A column or control missing from the result is harmless (`영향 없음`, count only) only when it is hidden (check actual visibility, including omitted Designer settings), not parsed by the SP and not read by code; if it is visible, parsed or read → mismatch.
- Popup or other-grid values: compare with the SP/mode that built that row (rows 10, 11); popup SP unread = `미확인`.
- Columns built in code: cite `Columns.Add`/`FieldName`; auto-generated from `DataSource` → row 9 `해당 없음`.
- Framework criteria and a worked example: erp [contract](../../erp/references/contract.md).

## Finding evidence
Run `cs_outline`, `cs_field_usage`, `sql_outline`; read the cited lines. Without the tools:
- Screen: DB call lines (`SqlCommand`/`ExecuteNonQuery`/`Fill` or the wrapper), argument sources, enum members and mode assignments to the sent string, `TableName =`, serializer, panel → table copies, `.DataSource =`, `Tables[`, the mode that built the saved schema (getters often query an empty key).
- Designer: [membership](grid.md), then search `^\s+this\.col\w+[,}]`, `\.FieldName = `, the panel binding property, `\.Visible = (true|false)`, `<panel>\.Controls\.Add\(`, `Expression = `.
- SP: cite the `.sql` file’s own line numbers. Otherwise, only when [DB reads](../../work/references/db-modes.md) are allowed, number the definition in memory and cite `DB 정의`. Diagnostic batch for compatibility levels without STRING_SPLIT ordinal:

```sql
-- diagnostic batch
WITH D AS (SELECT REPLACE(OBJECT_DEFINITION(OBJECT_ID('dbo.sp_XX000100_SAVE')), CHAR(13), '') + CHAR(10) AS T),
L AS (SELECT CAST(1 AS INT) AS LN, CAST(1 AS BIGINT) AS S, CAST(CHARINDEX(CHAR(10), T) AS BIGINT) AS E, T FROM D
      UNION ALL
      SELECT LN + 1, E + 1, CAST(CHARINDEX(CHAR(10), T, E + 1) AS BIGINT), T FROM L WHERE CHARINDEX(CHAR(10), T, E + 1) > 0)
SELECT LN, SUBSTRING(T, S, E - S) AS TXT FROM L OPTION (MAXRECURSION 0)
```

These differ from SSMS "Modify" line numbers (it prepends `SET` lines); a blank line before the definition is line 1. Never cite code inside `/* */`. No DB and no file: SP cells `미확인`.
