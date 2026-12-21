# Verification

A filled scenario table is not verification. Run whenever the assignment and DB mode permit it; otherwise compare statically.

## What each DB mode runs
Modes: [db-modes](../../work/references/db-modes.md). First confirm connection, keys, transaction, changed/excluded rows. Text only: cells `정적 대조`, `실행 검증: 하지 않음 - 텍스트만 요청`. Apply: [applied check](#applied-check-hash). For dispatched work follow the [worker DB restriction](../../dispatch/base/worker.md) regardless of mode.

- Test only on an eligible non-protected connection. Protected apply ends with read-only verification; if no test DB, give `실행 검증: 하지 않음 - 보호 DB` and a command for the user.
- Rollback tests lock target and numbering tables: one short batch, no transaction open across calls.
- In apply mode you may create an approved new SP and test it where testing is allowed. For an existing SP with an eligible test connection, [compare](verify-save.md#shape) there first and explain differences before ALTER. For an unapplied SP in a permitted rollback test, use a session temp procedure (`CREATE PROCEDURE #sp_XX000100_SAVE`), no permanent object; create and run in separate calls (CREATE starts its batch) with the same `@@SPID`; its `OBJECT_NAME(@@PROCID)` is NULL (empty name in the log).
- New SELECT branch: run it ad hoc with declared variables, unapplied.

## Before replacing a procedure
Save the current definition to a task file, even for a test; right before applying reread and compare, keep intervening edits, recheck the merge, stop on conflict. Text replacements: detect CR by `CHARINDEX(NCHAR(13), @SQL COLLATE Latin1_General_BIN)`, handle LF-only text, verify old match and new text in place. Keep the header comment in the `ALTER` batch.

## SELECT comparison
Same arguments and data, one test DB, per branch count and content. Already replaced: the saved original as a session temp procedure, dropped after.
- Arguments must return rows (two empty results are never equal). `EXCEPT` both ways, order-free; when duplicates are possible compare multiplicity per complete row; compare `ORDER BY` in the statements.
- `INSERT INTO @OLD EXEC <SP> …`; the new branch SELECT unchanged, no ORDER BY, `INSERT INTO @NEW SELECT …`; columns from `SYS.DM_EXEC_DESCRIBE_FIRST_RESULT_SET(@SQL, N'<parameters>', 0)` (`COLUMN_ORDINAL, NAME, SYSTEM_TYPE_NAME`) on the branch SELECT, not the SP. An original using `INSERT … EXEC` itself or with several sets per branch: run its branch ad hoc too. Test batch for a two-column LIST (independent of the ERP example):
```sql
DECLARE @ORGDIV VARCHAR(2) = '01';
DECLARE @FRDT VARCHAR(8) = CONVERT(VARCHAR(8), GETDATE(), 112);
DECLARE @TODT VARCHAR(8) = @FRDT;
DECLARE @OLD TABLE (DOCNUM VARCHAR(20), QTY NUMERIC(38, 4));
DECLARE @NEW TABLE (DOCNUM VARCHAR(20), QTY NUMERIC(38, 4));

INSERT INTO @OLD
EXEC SP_XX000300_SELECT @WORKTYPE = 'LIST', @ORGDIV = @ORGDIV, @FRDT = @FRDT, @TODT = @TODT;

INSERT INTO @NEW
SELECT A.DOCNUM, A.QTY
FROM DOC_HEADER A
WHERE A.ORGDIV = @ORGDIV AND A.DOCDT BETWEEN @FRDT AND @TODT;

;WITH O AS (SELECT DOCNUM, QTY, COUNT(*) AS N FROM @OLD GROUP BY DOCNUM, QTY),
      N AS (SELECT DOCNUM, QTY, COUNT(*) AS N FROM @NEW GROUP BY DOCNUM, QTY)
SELECT (SELECT COUNT(*) FROM @OLD) AS OLDCNT, (SELECT COUNT(*) FROM @NEW) AS NEWCNT
     , (SELECT COUNT(*) FROM (SELECT * FROM O EXCEPT SELECT * FROM N) T) AS OLDONLY
     , (SELECT COUNT(*) FROM (SELECT * FROM N EXCEPT SELECT * FROM O) T) AS NEWONLY;
```
Equal only if `OLDCNT = NEWCNT > 0`, `OLDONLY = NEWONLY = 0` including multiplicities; else show the EXCEPT rows or choose a nonempty period.

## Applied check (hash)
Finish the approved scope (no stopping at test when a compatible apply is approved); keep apply and slow comparisons apart. Then reread `sys.sql_modules` per target, verify the changed block, report its place and `sys.objects.modify_date`; a queued batch is not applied. Compare dependent screens' test and live definitions where allowed; lead with unapplied or unverified dependencies.

Inspect the fetched definition first. Compare the exact stored verb in both headers; if different, normalize only the procedure verb in the comparison copy to the observed form. Drop CR and trim spaces, tabs and LF on both sides. Hash UTF-16LE without BOM like HASHBYTES on NVARCHAR. Diagnostic SQL:
```sql
SELECT A.NAME
     , CONVERT(VARCHAR(64), HASHBYTES('SHA2_256', TRIM(CHAR(32) + CHAR(9) + CHAR(10)
                                                       FROM REPLACE(B.DEFINITION, CHAR(13), ''))), 2) AS DBHASH
FROM SYS.OBJECTS A
        INNER JOIN SYS.SQL_MODULES B
                ON A.OBJECT_ID = B.OBJECT_ID
WHERE A.NAME = 'sp_XX000100_SAVE'
  AND A.SCHEMA_ID = SCHEMA_ID('dbo')
  AND A.TYPE = 'P';
```
```powershell
$t = [System.IO.File]::ReadAllText('<path>\sp_XX000100_SAVE.sql').Replace("`r", "")
$t = $t.Trim(" `t`n".ToCharArray())
# stored header says CREATE while the file says ALTER (or CREATE OR ALTER): compare as CREATE
$t = [regex]::Replace($t, '^((?:\s*--[^\n]*\n)*\s*)(?:CREATE\s+OR\s+)?ALTER(\s+PROC)', '${1}CREATE${2}', 'IgnoreCase')
$sha = [System.Security.Cryptography.SHA256]::Create()
($sha.ComputeHash([System.Text.Encoding]::Unicode.GetBytes($t)) | ForEach-Object { $_.ToString('X2') }) -join ''
```
If `TRIM(… FROM …)` is unavailable, hash the fetched definition in PowerShell too. For a procedure report "applied" only when the hashes match.

## Scenario table
For every changed SELECT/SAVE path; one side matching is not done; a cell that does not apply gets its reason.

| Kind | Cases |
| --- | --- |
| Normal | rows that must be included or updated |
| Round trip | query → save unchanged → query: quantity, amount, sequence unchanged |
| Exclusion/edge | done previous/current process rows, the document's own quantity in EDIT, partial composite-key mismatch, unrequested WORKTYPE branches, NULL/empty/0, several or no rows selected |
| Mixed edit | MOD qty 2 → 3, modifier ACETEST → ACETEST2, registration unchanged; DEL pair 2/2 gone; UNC 3/3 value and stamps unchanged; NEW pair 4/4 added |
| After rollback | header/detail/pair counts 1/3/3 → 1/3/3; quantities, keys and stamps restored; `@@TRANCOUNT` 0 |

Replace illustrative values with observations. Evidence: `실행 결과` with before/after numbers (`수량 18 → 18`), `정적 대조` with why not run (`대상 데이터 없음`), or `미확인` with why. Not run at all: `실행 검증: 하지 않음 - <이유>` exactly.
