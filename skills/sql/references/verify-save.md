# SAVE SP rollback test

Only when the [DB mode](verify.md#what-each-db-mode-runs) allows. Test SQL.

## Draft
Generate a draft and fill only its `-- TODO:` lines.
1. SP definition in a file (edited `.sql` or from the DB), then `python -B <ACE>/skills/sql/scripts/make_rollback_test.py <SP definition.sql> --out <task folder>\<SP>_test.sql` (task folder under `%TEMP%`).
2. It declares arguments, one `FOR XML RAW` SELECT per XML (all `WITH` columns), count snapshots, an EXEC block per `@WORKTYPE`, rollback and after checks; check its top comment's extraction against the SP.
3. Fill values, XML source tables and keys, value snapshots; a `WITH` column missing from the source: change only the `FROM` to a derived table. Copy a WORKTYPE block for mixed-edit or failed-check scenarios.
4. Run the XML source SELECTs alone first. A name-resolution error escapes `CATCH` with the transaction open: `IF @@TRANCOUNT > 0 ROLLBACK TRANSACTION;` on that connection.
5. Run. Leftover `<SOURCE>`/`<NODE>`: syntax error; leftover `WHERE 1 = 0`: a `No row for …` `ERROR` row and full rollback. Empty XML on purpose (detail on delete): delete that `IF … IS NULL` line.

## Shape
Draft order: before counts, XML, `BEGIN TRANSACTION`, per scenario `TRY` EXEC + snapshot into `@RESULT` / `CATCH` message and line, `IF @@TRANCOUNT > @TRANCOUNT ROLLBACK TRANSACTION`, after counts, one final `SELECT * FROM @RESULT` (it survives rollback; tools may show only one set).

Existing SP: `python -B <ACE>/skills/sql/scripts/make_compare_test.py --sp dbo.<SP> --new <new.sql> --cases <cases.json>` (cases: setup, per-case EXEC with `@PROC`, snapshot `SELECT … FOR XML`) runs each case on the current SP and `#ACE_<SP>_NEW` in `BEGIN TRAN … ROLLBACK`: SAME/DIFF, `@@TRANCOUNT`. Apply after explaining the DIFFs.

## Must keep
- Build each XML as the screen serializes it (path, row-state attribute, encoding, date format), not `FOR XML` defaults. Framework (`TableToXml`): `FOR XML RAW('<TableName>'), ROOT('ROOT')` with the screen's `dt.TableName`; `'NEW' AS GBN`; Korean text: prefix `<?xml version="1.0" encoding="euc-kr"?>` (`VARCHAR` XML, else `SP_XML_PREPAREDOCUMENT` fails: "텍스트 내용에 잘못된 문자가 있습니다"); dates `CONVERT(VARCHAR(8), col, 112)` (`yyyy-MM-dd HH:mm:ss` with time). Check NULL omission (`FOR XML RAW` omits too), `GBN`/`NUM` attributes, DateTime format once in the target's `DataUtil.cs`.
- Call the SP as the screen does: omit an argument it omits or leaves `null` in that mode (ADO.NET sends no `null`).
- No `SET XACT_ABORT ON`. Scenarios that must fail get an inner `BEGIN TRY / BEGIN CATCH` (`RAISERROR … 16` leaves `XACT_STATE() = 1`).
- Registrant `'ACETEST'`, modifier `'ACETEST2'`; round-trip XML from the SELECT SP via `INSERT INTO @DETAIL EXEC …`.
- Count snapshots: keys in `VALUES`, counted with `LEFT OUTER JOIN` (`GROUP BY` hides 0-row keys). Judge "nothing written" by business tables (common SPs' log and numbering writes, the log even before a failing check).

## Required scenarios

| Scenario | Check |
| --- | --- |
| NEW | header, detail, paired rows right; detail seq ↔ paired seq match; ≥ 2 details |
| Round trip | saving what was queried keeps quantity, amount, sequence, number, twice |
| Mixed edit | one each `MOD`, `DEL`, `NEW`, `UNC`: only `MOD` changes value and modifier, registrant and date kept, `DEL` gone from the paired table too, `NEW` gets the next sequence |
| Failed check | over-limit value shows the target check's message, no business-table write |
| Delete | only the target document goes |
| After rollback | counts, values as before; `@@TRANCOUNT` 0 |

Scenarios you cannot run (no data …): `미확인` with the reason, never inferred.

## Template
Beyond the draft; real arguments, paths, columns from `OBJECT_DEFINITION`.
```sql
DECLARE @TRANCOUNT INT = @@TRANCOUNT;  -- arguments, @RESULT (STEP, SCENARIO, TBL, QTY, MSG …) as generated
BEGIN TRANSACTION;
BEGIN TRY
    -- 1~3. NEW / round trip / mixed edit: generated blocks
    BEGIN TRY  -- 4. failed check: must raise
        EXEC SP_XX000100_SAVE @WORKTYPE = 'EDIT', @ORGDIV = @ORGDIV, @USERID = 'ACETEST2', @USERIP = 'ACE'
                            , @XML = @XML, @XMLDETAIL = @XMLDETAIL, @OUTPUT = @OUTPUT OUTPUT;
        INSERT INTO @RESULT (SCENARIO, MSG) VALUES ('4.FAIL', '차단되지 않음');
    END TRY
    BEGIN CATCH
        INSERT INTO @RESULT (SCENARIO, MSG)
        VALUES ('4.FAIL', ERROR_MESSAGE() + ' / XACT_STATE = ' + CONVERT(VARCHAR(2), XACT_STATE()));
    END CATCH
    -- 5. delete: count snapshot per key (Must keep)
END TRY
-- outer CATCH (ERROR row with ERROR_LINE()), rollback, after counts, final SELECT: as generated
```
- Delete: `@XMLDETAIL = '<ROOT/>'` only if the screen sends empty XML; `null` → omit.
- Scenarios reuse one document (NEW → mixed edit → failed check → delete); after an early failure the `ERROR` row shows the line, later ones are `미확인`.
- New details' sources (stock, receipts): keys with remainders from the SELECT SP's candidate branch; stay within them.
- Failing values come from the target check; another check firing proves nothing.
- Afterwards recount outside the transaction against the before counts.
