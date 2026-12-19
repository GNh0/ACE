# SAVE SP rollback test

Only when the [DB mode](verify.md#what-each-db-mode-runs) allows. Test SQL.

## Draft
Generate a draft. Fill TODOs and adjust EXEC arguments, state-specific XML, expected-error blocks and snapshots to match the caller.
1. SP definition in a file (edited `.sql` or from the DB), then `python -B <ACE>/skills/sql/scripts/make_rollback_test.py <SP definition.sql> --out <task folder>\<SP>_test.sql`.
2. It declares arguments, one `FOR XML RAW` SELECT per XML (all `WITH` columns), count snapshots, an EXEC block per `@WORKTYPE`, rollback and after checks; check its top comment's extraction against the SP.
3. Fill values, XML source tables and keys, value snapshots; a `WITH` column missing from the source: change only the `FROM` to a derived table. Copy a WORKTYPE block for mixed-edit or failed-check scenarios.
4. Reject unresolved `<SOURCE>`, `<NODE>`, `<XML_NAME>` even in strings. Replace `WHERE 1 = 0` (otherwise a `No row for …` error and rollback). Only for intentional empty XML remove the corresponding `IF … IS NULL` guard.
5. Run the XML source SELECTs alone before the batch. A name-resolution error can escape CATCH with an open transaction: `IF @@TRANCOUNT > 0 ROLLBACK TRANSACTION;` on that connection.

## Shape
Start at `@@TRANCOUNT = 0`. The draft takes before counts, opens one transaction and outer TRY, then constructs XML, executes with all arguments and snapshots each mode into `@RESULT`. CATCH records message and line. `IF @@TRANCOUNT > @TRANCOUNT ROLLBACK TRANSACTION`, after counts, one final `SELECT * FROM @RESULT` (it survives rollback; tools may show only one set).

Existing SP: `python -B <ACE>/skills/sql/scripts/make_compare_test.py --sp dbo.<SP> --new <new.sql> --cases <cases.json>` generates, never runs, a comparison against `#ACE_<SP>_NEW`. Use unique names: `{"setup":"…","cases":[{"name":"case1","sql":"EXEC @PROC …","snapshot":"SELECT … FOR XML RAW"}]}`. Keep setup to declarations and reads: it precedes all case transactions. Check the generated batch before an allowed run: each case must roll back. Add an abort on transaction loss (the generated CATCH records the error and continues); reject nonzero final `@@TRANCOUNT`. Distinguish SAME, DIFF, SAME ERROR, NO SNAPSHOT and MISSING.

## Must keep
- Mirror the caller's path, encoding and state: `FOR XML RAW('<TableName>'), ROOT('ROOT')` with `dt.TableName` and e.g. `'NEW' AS GBN`. For Korean VARCHAR XML prefix `<?xml version="1.0" encoding="euc-kr"?>` to avoid SP_XML_PREPAREDOCUMENT character errors. Transform NULLs and dates by row state and overload [before serialization](../../erp/references/framework.md) (`CONVERT(VARCHAR(8), col, 112)` for date only); default RAW omissions differ. Check GBN/NUM attributes and DateTime handling in the target's DataUtil.cs.
- Omit an argument the caller omits or leaves null in that mode.
- No `SET XACT_ABORT ON`. Add an inner TRY/CATCH for expected failures. Check the actual transaction state before continuing.
- Registrant `'ACETEST'`, modifier `'ACETEST2'`; round-trip XML from the SELECT SP via `INSERT INTO @DETAIL EXEC …`.
- Count snapshots: keys in `VALUES`, counted with `LEFT OUTER JOIN` (grouping existing rows alone hides 0-row keys). Judge "nothing written" by business tables (common SPs' log and numbering writes, the log even before a failing check).

## Required scenarios

| Scenario | Check |
| --- | --- |
| NEW | header, detail, paired rows right; detail seq ↔ paired seq match; ≥ 2 details |
| Round trip | perform the [round trip](verify.md#scenario-table) twice; check the document number too |
| Mixed edit | unchanged header; one each `MOD`, `DEL`, `NEW`, `UNC`: only `MOD` changes value and modifier, registrant and date kept, `DEL` gone from the paired table too, `NEW` gets the next sequence |
| Changed header copy | update copied values and modifier stamps only where a copied field differs |
| Failed check | over-limit value shows the target check's message, no business-table write |
| Delete | only the target document goes |
| After rollback | counts, values as before; `@@TRANCOUNT` 0 |

Scenarios you cannot run (no data …): `미확인` with the reason, never inferred.

## Template
Test batch excerpt: splice into the generated TRY/CATCH and rollback frame. Take arguments, paths and table names from the real `OBJECT_DEFINITION`. Save the NEW key in `@DOCNUM` before later calls overwrite `@OUTPUT`.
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
    IF @@TRANCOUNT <> @TRANCOUNT + 1 OR XACT_STATE() <> 1
        RAISERROR('Test transaction unusable', 16, 1);

    -- 5. Insert the generated DELETE call and transaction check here.
    INSERT INTO @RESULT (SCENARIO, TBL, KEYVAL, CNT)
    SELECT '5.DELETE', A.TBL, A.DOCNUM, COUNT(B.DOCNUM)
    FROM (VALUES ('DOC_HEADER', @DOCNUM), ('DOC_DETAIL', @DOCNUM)) A(TBL, DOCNUM)
        LEFT JOIN (
            SELECT 'DOC_HEADER' AS TBL, DOCNUM FROM DOC_HEADER WHERE ORGDIV = @ORGDIV
            UNION ALL
            SELECT 'DOC_DETAIL', DOCNUM FROM DOC_DETAIL WHERE ORGDIV = @ORGDIV
        ) B ON A.TBL = B.TBL AND A.DOCNUM = B.DOCNUM
    GROUP BY A.TBL, A.DOCNUM;
END TRY
-- outer CATCH (ERROR row with ERROR_LINE()), rollback, after counts, final SELECT: as generated
```
- Delete: `@XMLDETAIL = '<ROOT/>'` only if the screen sends empty XML.
- Scenarios reuse one document (NEW → mixed edit → failed check → delete); after an early failure the `ERROR` row shows the line, later ones are `미확인`.
- New details' sources (stock, receipts): keys with remainders from the SELECT SP's candidate branch; stay within them.
- Failing values come from the target check; another check firing proves nothing.
- Afterwards recount outside the transaction against the before counts.
