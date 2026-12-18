# SAVE SPs

Framework skeleton, save calls, numbering SP: [erp sp-save](../../erp/references/sp-save.md). Mode names come from caller and profile; here modes `NEW`/`EDIT`/`DELETE`, row states (`GBN`) `NEW`/`MOD`/`DEL`/`UNC`.

## Fixed rules
Your SAVE lines follow them, asked or not; original lines follow the task type (logic). A reference SP's form is no excuse.

| Case | Write | Not | Enf |
| --- | --- | --- | --- |
| Modes | [skeleton](#branch-skeleton): `IF`/`ELSE IF` per mode | `IF … 'DELETE' … RETURN END` then unconditioned modes; a mode condition repeated per step | |
| Transaction | caller owns it (`trn`): none; caller has none (`plain`): keep the SP's `BEGIN TRAN`/`COMMIT`/`CATCH` rollback | crossed | c (`unknown`: ?) |
| Checks | `IF [NOT] EXISTS` before the first write ([checks](#checks)) | `@NEWCOUNT`, `@@ROWCOUNT`, `IF @CNT > 0`, recounts after writing | c |
| Sequence | in the INSERT: `ISNULL(C.MAXSEQ, 0) + ROW_NUMBER() OVER (ORDER BY <unique staging key>)`, `C` = LEFT OUTER JOINed `MAX(T.SEQ) AS MAXSEQ` per parent key | `SELECT @LASTSEQ = MAX(…)`; sequence UPDATEd into staging; `CROSS JOIN` MAX | c |
| Loops | set-based ([allocation](save-stock.md#allocation-insert)); only a per-row call of the common numbering SP may loop | WHILE, cursor, `SELECT TOP 1 @var` | c (? for that call) |
| Shared work | detail INSERT, allocation, checks once after the mode parts | copies in NEW and EDIT | |
| Generated keys | JOIN written rows by business key | `OUTPUT INSERTED … INTO @t` | c |
| Variables | only `@DOC_ID` (XML handle), `@NEWSEQ`/`@OUTSEQ` (numbering outputs), a numbering base date (EXEC takes no expressions), a document number made in NEW; the rest in place or JOINed from `@TMP_HEADER`/target rows | assigned once and read once, never read, copied from the header | |
| Intermediate results | JOIN/derived tables in the final write | `INSERT INTO @T`/`#T` not from OPENXML | c |
| Output, audit | `SET @OUTPUT = …`; `MODIP = @USERIP` | debug or preview `SELECT`; `MODIP = @USERID` | c |
| Numbering table | via the common numbering SP | direct writes to the profile's `number_table` | c (with profile) |
| Errors | business `RAISERROR('…', 16, 1)` + `RETURN` in its branch; `16, 9` only for closing | | |

## Branch skeleton
```sql
IF @WORKTYPE = 'DELETE'
BEGIN
    -- existence check → detail DELETE → header DELETE
END
ELSE IF @WORKTYPE IN ('NEW', 'EDIT')
BEGIN
    -- NEW/EDIT shared detail XML parsing and checks
    IF @WORKTYPE = 'NEW'
    BEGIN
        -- numbering → header INSERT
    END
    ELSE IF @WORKTYPE = 'EDIT'
    BEGIN
        -- MOD/DEL rows exist check, header UPDATE, detail MOD UPDATE / DEL DELETE
    END

    -- detail NEW INSERT (derived MAX + ROW_NUMBER) once, here
    SET @OUTPUT = @DOCUMENT_NO
END
```

## Checks
- All checks run before the first write; a post-save total = existing rows this save leaves unchanged + staging rows.
- No unrequested validation (duplicate selection, unregistered item), also not to protect sequence pairs or JOINs: make the write work without it (number by staging `SEQ`) and propose it with the reason. Only checks the operation needs, with its full keys, units, transaction behaviour; none inferred from examples. `--original` flags new messages `[확인] Potentially unrequested validation`.
- Keep a valid `IF EXISTS` ([form](style.md#joins)): it owns control flow, JOINs supply related rows. Quantity limits: [save-stock](save-stock.md#edited-quantity-check).

## Operation ownership
Work only NEW (or a rename) needs: in that branch, in execution order. Same result or release in two modes: once, where they share the data dependency. Shared XML preprocessing and checks an existing caller needs stay in scope.

## EDIT by row state
- `DEL` deletes, only `MOD` UPDATEs (every target table, paired one too), only `NEW` INSERTs and is numbered; never delete all details and re-insert, even if the SP did.
- `UNC` rows change only by the header-copy UPDATE: copied header values (date, customer, currency, rate) get their own UPDATE, only on rows where one differs (`ISNULL(A.INDT, '') <> ISNULL(B.INDT, '') OR …`), with modifier columns.
- Numbering `EXEC` only in NEW or with `NEW` rows; keep the range (real parent key) and order; an XML row index is never a permanent key.
- Paired rows in two tables: with a unique staging sort key (XML `SEQ`, staging `IDENTITY`) both INSERTs use `MAX + ROW_NUMBER() OVER (ORDER BY <that key>)`; without one the second INSERT reads the rows the first wrote, by business key. Never order by a non-unique expression.
- A saved detail row and a DETAIL query row are one unit: query → save unchanged → query keeps quantity and amount; a merge keeping one of several values (`MAX(unit price)`) means a wrong unit.
- Parse the XML once, in its scope, only needed columns; use parsed rows directly. Release the handle on normal and error paths, clearing it after the normal release.
- Deleting several documents: check deletion is allowed, details first, then headers by the same full selected key set. Test 2 selected, 1 unselected, the same number in another company.
`NEW` rows: `INSERT … SELECT … FROM @TMP_CONTACT A WHERE A.CHANGE_STATE = 'NEW'`; `DEL` rows: `DELETE A` joined like the UPDATE, `B.CHANGE_STATE = 'DEL'`.
```sql
UPDATE A
SET A.CONTACT_NAME = B.CONTACT_NAME
  , A.MODDT = GETDATE()
  , A.MODEMPNO = @USERID
  , A.MODIP = @USERIP
FROM CONTACTS A
        INNER JOIN @TMP_CONTACT B
                ON A.CONTACT_ID = B.CONTACT_ID
WHERE A.COMPANY_ID = @COMPANY_ID
  AND A.CUSTOMER_ID = @CUSTOMER_ID
  AND B.CHANGE_STATE = 'MOD'
```

## Caller contract
- Match the caller's mode strings, Added/Modified/Deleted selection and `TableName` with the branches and path `/ROOT/<TableName>`.
- Keep the full selected master key set through UPDATE/DELETE; tell apart deleting a detail while editing, deleting a saved document, per-row printing, save batches.
- JOIN composite keys on all columns; key parsing stays where it was. Compare quantities on the full link key in one unit; in EDIT never count the document's own quantity twice.
