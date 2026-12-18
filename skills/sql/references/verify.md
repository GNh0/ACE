# Verification

A filled scenario table is not verification. Run whenever the DB mode allows; review statically only when it does not.

## What each DB mode runs
Modes: [db-modes](../../work/references/db-modes.md). First confirm connection, keys, transaction, changed/excluded rows. Text only: no run, cells `정적 대조`, `실행 검증: 하지 않음 - 텍스트만 요청`. Rollback test: reads or one fully rolled-back batch on a non-protected DB. Keep test data: the same, committed; report DB and keys left. Apply: only the named objects or rows on the named connection, then the [applied check](#applied-check-hash).

- Never test on a protected DB (apply only, after its question); no other DB: `실행 검증: 하지 않음 - 보호 DB` and a command for the user.
- Rollback tests lock target and numbering tables: one short batch, no transaction open across calls.
- SP not yet applied: apply mode creates a new SP there and tests it; an existing one is compared first ([verify-save](verify-save.md#shape)) and ALTERed after the DIFFs are explained. Otherwise a session temp procedure (`CREATE PROCEDURE #sp_XX000100_SAVE`), no permanent object; create and run in separate calls (CREATE starts its batch) with the same `@@SPID`; its `OBJECT_NAME(@@PROCID)` is NULL (empty name in the log).
- New SELECT branch: run it ad hoc with declared variables, unapplied.

## Before replacing a procedure
Save the current definition to a task file, even for a test; right before applying reread and compare, keep intervening edits, recheck the merge, stop on conflict. Text replacements: detect CR by `CHARINDEX(NCHAR(13), @SQL COLLATE Latin1_General_BIN)`, handle LF-only text, verify old match and new text in place. Keep the header comment in the `ALTER` batch.

## SELECT comparison
Same arguments and data, one test DB, per branch count and content. Already replaced: the saved original as a session temp procedure, dropped after.
- Arguments must return rows (two empty results are never equal). `EXCEPT` both ways, order-free; check duplicate counts when possible; compare `ORDER BY` in the statements.
- `INSERT INTO @OLD EXEC <SP> …`; the new branch SELECT unchanged, no ORDER BY, `INSERT INTO @NEW SELECT …`; columns from `SYS.DM_EXEC_DESCRIBE_FIRST_RESULT_SET(@SQL, N'<parameters>', 0)` (`COLUMN_ORDINAL, NAME, SYSTEM_TYPE_NAME`) on the branch SELECT, not the SP. An original using `INSERT … EXEC` itself or with several sets per branch: run its branch ad hoc too. Test batch:
```sql
SELECT (SELECT COUNT(*) FROM @OLD) AS OLDCNT, (SELECT COUNT(*) FROM @NEW) AS NEWCNT
     , (SELECT COUNT(*) FROM (SELECT * FROM @OLD EXCEPT SELECT * FROM @NEW) T) AS OLDONLY
     , (SELECT COUNT(*) FROM (SELECT * FROM @NEW EXCEPT SELECT * FROM @OLD) T) AS NEWONLY;
```
Equal: `OLDCNT = NEWCNT > 0`, `OLDONLY = NEWONLY = 0`; else show the `EXCEPT` rows.

## Applied check (hash)
Finish the approved scope (no stopping at test when a compatible apply is approved); keep apply and slow comparisons apart. Then reread `sys.sql_modules` per target, verify the changed block, report its place and `sys.objects.modify_date`; a queued batch is not applied. Compare dependent screens' test and live definitions where allowed; lead with unapplied or unverified dependencies.

Prove by hash that the DB definition equals the file: the file's first `ALTER PROC` becomes `CREATE PROC` (SQL Server stores CREATE); both sides drop CR and trim spaces, tabs, LF; hash the file as UTF-16LE like `HASHBYTES` on `NVARCHAR` (BOM dropped).
```sql
SELECT A.NAME
     , CONVERT(VARCHAR(64), HASHBYTES('SHA2_256', TRIM(CHAR(32) + CHAR(9) + CHAR(10)
                                                       FROM REPLACE(B.DEFINITION, CHAR(13), ''))), 2) AS DBHASH
FROM SYS.OBJECTS A
        INNER JOIN SYS.SQL_MODULES B
                ON A.OBJECT_ID = B.OBJECT_ID
WHERE A.NAME = 'sp_XX000100_SAVE';
```
```powershell
$t = [System.IO.File]::ReadAllText('<path>\sp_XX000100_SAVE.sql').Replace("`r", "")
$t = [regex]::Replace($t, '^(\s*(?:--[^\n]*\n\s*)*)ALTER(\s+PROC)', '${1}CREATE${2}', 'IgnoreCase')
$t = $t.Trim(" `t`n".ToCharArray())
$sha = [System.Security.Cryptography.SHA256]::Create()
($sha.ComputeHash([System.Text.Encoding]::Unicode.GetBytes($t)) | ForEach-Object { $_.ToString('X2') }) -join ''
```
`TRIM(… FROM …)` needs SQL Server 2017+; older: hash the fetched definition in PowerShell. Write "applied" only when the hashes match.

## Scenario table
For every changed SELECT/SAVE path; one side matching is not done; a cell that does not apply gets its reason.

| Kind | Cases |
| --- | --- |
| Normal | rows that must be included or updated |
| Round trip | query → save unchanged → query: quantity, amount, sequence unchanged |
| Exclusion/edge | done previous/current process rows, the document's own quantity in EDIT, partial composite-key mismatch, unrequested WORKTYPE branches, NULL/empty/0, several or no rows selected |

Evidence: `실행 결과` with before/after numbers (`수량 18 → 18`), `정적 대조` with why not run (`대상 데이터 없음`), or `미확인` with why. Not run at all: `실행 검증: 하지 않음 - <이유>` exactly.
