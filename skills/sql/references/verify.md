# Execution verification (EDD)

Filling the scenario table is not verification. SAVE SPs with perfect static review have still failed when actually run. **Running is the default whenever the DB mode allows it; static review is only for when it does not.**

## 1. Is it safe to run

The [DB modes](../../work/references/db-modes.md) decide; read the user's words against that table before the first call:

| Mode | Verification here |
| --- | --- |
| text only | No run on any DB. Static review only; scenario cells `정적 대조`, and the report line `실행 검증: 하지 않음 - 텍스트만 요청` |
| test with rollback (default) | Read queries, or one batch inside a transaction that is fully rolled back, on a non-protected DB. Leave no data |
| keep test data | As above, but commit; report the DB and the keys left |
| apply | Only the named objects/rows on the named DB; then the [applied check](verify-report.md#applied-check-hash) |

A protected DB (`protected_db`) is never used for test runs, only for an apply after its one question ([protected DB](../../dbhub/references/details.md#protected-db)). With no other DB to test on, write `실행 검증: 하지 않음 - 보호 DB` and the command the user can run.
- During a rollback test the transaction locks target and numbering tables. Others use the same DB: keep it to one short batch and never leave a transaction open into the next call.
- To run an SP not yet applied:
  - In apply mode on that DB, a new SP may be created there and then tested; an existing SP is compared first (`make_compare_test.py`, [verify-save](verify-save.md)) and ALTERed after the DIFFs are explained.
  - Otherwise create `CREATE PROCEDURE #sp_XX000100_SAVE` (session temp procedure). Do not create new permanent objects.
  - `CREATE PROCEDURE` must be the first statement of its batch, so create and run in separate calls. A temp procedure is visible only to its session: check both calls have the same `@@SPID`.
  - Inside a temp procedure `OBJECT_NAME(@@PROCID)` is NULL, so `SP_LOG_XML` logs an empty SP name. It is rolled back, so fine.
- For a new SELECT branch, do not apply; run the branch's SELECT ad hoc with variable declarations.

## Before replacing a procedure

Save the current definition to a task file even on test. Immediately before applying, read it again and compare with the baseline; preserve intervening edits and recheck the merged result. Stop if changes conflict. For text replacements detect CR with `CHARINDEX(NCHAR(13), @SQL COLLATE Latin1_General_BIN)`, handle LF-only text too, and verify the old match and new text at the intended location. Keep the header comment in the same batch as `ALTER`.

## 2. SELECT SP comparison

Run the original and the new query **with the same arguments on the same data in one test DB** and compare count and content for each `@WORKTYPE` branch. If already replaced, use the saved original as a session-local procedure there and dispose of it after comparison. Compare rows independently of order and check duplicate counts per row when duplicates are possible.

- Choose arguments that return rows in real data. **Never call two 0-row results equal**; change arguments.
- Compare content with `EXCEPT` in both directions; one direction misses extra new rows.
- `ORDER BY` is not caught by result comparison; compare the statements.
- Receive the original with `INSERT INTO @OLD EXEC original_sp …`. Run the new branch's SELECT as `INSERT INTO @NEW SELECT …`.
- Get table variable columns/types by passing the branch SELECT to `SYS.DM_EXEC_DESCRIBE_FIRST_RESULT_SET`. Passing the whole SP (`…_FOR_OBJECT`) fails because branches differ.
- If the original uses `INSERT … EXEC` internally or one branch returns several result sets, `INSERT … EXEC` cannot receive it; run the original branch ad hoc too.

```sql
SELECT COLUMN_ORDINAL
     , NAME
     , SYSTEM_TYPE_NAME
FROM SYS.DM_EXEC_DESCRIBE_FIRST_RESULT_SET(@SQL, N'@ORGDIV VARCHAR(2), @FRDT VARCHAR(8), @TODT VARCHAR(8)', 0)
ORDER BY COLUMN_ORDINAL;
```

Comparison frame:

```sql
SET NOCOUNT ON;

DECLARE @ORGDIV VARCHAR(2) = '01';
DECLARE @FRDT   VARCHAR(8) = '20261101';
DECLARE @TODT   VARCHAR(8) = '20261130';

DECLARE @OLD TABLE
(
      DOCNUM  VARCHAR(20)
    , QTY     NUMERIC(38, 4)
);

DECLARE @NEW TABLE ( … same columns … );

INSERT INTO @OLD
EXEC SP_XX000100_SELECT @WORKTYPE = 'LIST', @ORGDIV = @ORGDIV, @FRDT = @FRDT, @TODT = @TODT;

-- paste the new LIST branch SELECT unchanged (leave out ORDER BY, compare it separately)
INSERT INTO @NEW
SELECT …;

SELECT 'LIST' AS WORKTYPE
     , (SELECT COUNT(*) FROM @OLD) AS OLDCNT
     , (SELECT COUNT(*) FROM @NEW) AS NEWCNT
     , (SELECT COUNT(*) FROM (SELECT * FROM @OLD EXCEPT SELECT * FROM @NEW) T) AS OLDONLY
     , (SELECT COUNT(*) FROM (SELECT * FROM @NEW EXCEPT SELECT * FROM @OLD) T) AS NEWONLY;
```

Equal when `OLDCNT = NEWCNT > 0` and `OLDONLY = NEWONLY = 0`. Otherwise show the `EXCEPT` rows to see which column differs.

## 3. SAVE SP: rollback test

[verify-save.md](verify-save.md): draft with `scripts/make_rollback_test.py`, must-keep rules, required scenarios.

## 4. Applied check and 5. Report

[verify-report.md](verify-report.md): hash check after applying, scenario table, evidence format.
