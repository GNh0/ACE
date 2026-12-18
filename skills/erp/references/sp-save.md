# SAVE SP: skeleton, transaction, numbering, closing

Header block: [sp-select](sp-select.md). Generic SAVE rules (fixed rules, kept variables, row states, validation): sql [save](../../sql/references/save.md).

The common objects (`SP_LOG_XML`, `SP_NEW_KEY`, `F_IS_CLOSED`, `F_SPLIT_KEY`, name functions) are listed in [profile](profile.md); in another database first check each exists with the same arguments, and change them only when asked.

## Skeleton: header + detail

A single-table save keeps one side. Branch names are what the caller really sends (`m_EditState.ToString().ToUpper()`; enum names differ per project and screen).

```sql
CREATE PROCEDURE [dbo].[sp_XX000100_SAVE]
      @WORKTYPE  VARCHAR(20)
    , @ORGDIV    VARCHAR(2)
    , @USERID    VARCHAR(20)
    , @USERIP    VARCHAR(50)
    , @XML       VARCHAR(MAX)
    , @XMLDETAIL VARCHAR(MAX) = NULL
    , @OUTPUT    VARCHAR(20) OUTPUT
AS
BEGIN
    SET NOCOUNT ON;

    EXEC SP_LOG_XML @@PROCID, @WORKTYPE, @USERID, @XML, @XMLDETAIL;

    IF (ISNULL(@XML, '') = '') RETURN; -- optional

    SET @OUTPUT = '';

    DECLARE @DOC_ID INT;
    DECLARE @DOCDT  VARCHAR(8);
    DECLARE @NEWSEQ INT;
    DECLARE @DOCNUM VARCHAR(20);

    DECLARE @TMPXX100T TABLE
    (
          GBN     VARCHAR(3)
        , DOCNUM  VARCHAR(20)
        , DOCDT   VARCHAR(8)
    );

    -- @TMPXX110T: same form (GBN, DOCNUM, SEQ, ITEMCD, QTY)

    EXEC SP_XML_PREPAREDOCUMENT @DOC_ID OUTPUT, @XML;

    INSERT INTO @TMPXX100T
    SELECT *
    FROM OPENXML(@DOC_ID, '/ROOT/XX100T', 1)
    WITH
    (
          GBN     VARCHAR(3)
        , DOCNUM  VARCHAR(20)
        , DOCDT   VARCHAR(8)
    );

    EXEC SP_XML_REMOVEDOCUMENT @DOC_ID;

    IF ISNULL(@XMLDETAIL, '') <> ''
    BEGIN
        -- parse '/ROOT/XX110T' into @TMPXX110T the same way
    END

    -- checks for every mode, once
    IF EXISTS (
               SELECT 1
               FROM @TMPXX100T A
               WHERE DBO.F_IS_CLOSED(@ORGDIV, 'MA', '2', LEFT(A.DOCDT, 6), '1') = 'Y'
              )
    BEGIN
        RAISERROR('월 마감이 완료되었습니다. 년/월마감 프로그램에서 월마감 해제 후 처리 가능합니다.', 16, 9);
        RETURN;
    END

    IF @WORKTYPE = 'DELETE'
    BEGIN
        -- DELETE checks (later documents exist → RAISERROR … RETURN); details first, header last
        DELETE A
        FROM XX110T A
                INNER JOIN @TMPXX100T B
                        ON A.DOCNUM = B.DOCNUM
        WHERE A.ORGDIV = @ORGDIV;
    END
    ELSE IF @WORKTYPE IN ('NEW', 'EDIT')
    BEGIN
        -- NEW/EDIT checks (rows with GBN <> 'DEL')

        IF @WORKTYPE = 'NEW'
        BEGIN
            SELECT @DOCDT = A.DOCDT
            FROM @TMPXX100T A;

            EXEC SP_NEW_KEY @ORGDIV, 'XX100T', @DOCDT, @NEWSEQ OUTPUT;

            SET @DOCNUM = @DOCDT + '-' + CONVERT(VARCHAR(10), @NEWSEQ);

            -- XX100T INSERT (REGDT = GETDATE(), REGEMPNO = @USERID, REGIP = @USERIP)
        END
        ELSE IF @WORKTYPE = 'EDIT'
        BEGIN
            SELECT @DOCNUM = A.DOCNUM
            FROM @TMPXX100T A;

            -- header UPDATE → detail GBN 'DEL' DELETE → detail 'MOD' UPDATE (MODIP = @USERIP)
        END

        -- detail 'NEW' rows, once for NEW and EDIT
        INSERT INTO XX110T
        (
               ORGDIV    , DOCNUM   , SEQ
             , ITEMCD    , QTY      , REGDT
             , REGEMPNO  , REGIP
        )
        SELECT @ORGDIV   , @DOCNUM  , ISNULL(B.MAXSEQ, 0) + ROW_NUMBER() OVER (ORDER BY A.SEQ)
             , A.ITEMCD  , A.QTY    , GETDATE()
             , @USERID   , @USERIP
        FROM @TMPXX110T A
                LEFT OUTER JOIN (
                                 SELECT T.DOCNUM
                                      , MAX(T.SEQ) AS MAXSEQ
                                 FROM XX110T T
                                 WHERE T.ORGDIV = @ORGDIV
                                   AND T.DOCNUM = @DOCNUM
                                 GROUP BY T.DOCNUM
                                ) B
                                ON A.DOCNUM = B.DOCNUM
        WHERE A.GBN = 'NEW';

        SET @OUTPUT = @DOCNUM; -- the key the screen refocuses, built like KEYCODE
    END
END;
```

| Item | Rule | Enf |
| --- | --- | --- |
| XML | path `/ROOT/<name>` = the screen's `dt.TableName`; row state = `GBN` attribute (`NEW`/`MOD`/`DEL`; `UNC` only if the screen sends Unchanged) | |
| Staging | one table variable per XML named after its target, same columns and order as the `WITH` list, types from the real schema. `SELECT *` and an explicit column list are both fine, never a finding; list columns only when staging differs from the XML (extra `IDENTITY` `SEQ`, computed or renamed columns) | |
| Detail key | the MAX join is key-only: in EDIT new detail rows carry the document number the screen copies in; in NEW the number has no rows yet, so `MAXSEQ` is 0. If the screen sends detail rows without it, join on the staging column that holds it | |
| Errors | business checks `RAISERROR('…', 16, 1); RETURN;`; `16, 9` only for closing messages. Polite Korean sentences, usually ending `확인 후 진행바랍니다.` or `~할 수 없습니다.` | |
| Result sets | no debug `SELECT * FROM @TMP…` or preview `SELECT`: the screen would read the wrong result set | c |
| Audit columns | `MODIP = @USERIP`, never `@USERID` | c |

## Transaction follows the caller

Find the screen's call line before touching transaction code (`BEGIN TRAN`, `COMMIT`, `ROLLBACK`, `TRY/CATCH`, `THROW`, `XACT_ABORT`, `@STARTTRANCOUNT`).

| Caller | SP transaction | `--caller` | Enf |
| --- | --- | --- | --- |
| `db.SaveTrn` (every new save) | none; remove an existing one | `trn` | c |
| `db.SaveNoTrn` | keep the original `TRY`/`BEGIN TRANSACTION`/`COMMIT`/`CATCH ROLLBACK` | `plain` | c |
| another SP, external system, or none found | keep; report which caller you looked for and where | `unknown` | ? |

- Under `SaveTrn` an SP `ROLLBACK` also ends the caller's transaction (error 266). Under `SaveNoTrn` the SP transaction is the only protection: without it a failing write (truncation, NOT NULL, deadlock) leaves earlier writes behind, checks first or not.
- On `SaveNoTrn`, report the call (file, line) and propose switching to `SaveTrn`, then dropping the SP transaction; only that switch waits for the user. A project can mix both; never infer from another screen.

## Null arguments

An XML or optional argument the screen can leave `null` in any mode (check the caller; e.g. detail XML on delete) gets `= NULL`, else the call fails "not supplied" ([framework](framework.md)). That is enough: `SP_XML_PREPAREDOCUMENT` accepts NULL and `OPENXML` returns no rows. The rollback test omits it too (sql [verify-save](../../sql/references/verify-save.md)).

## Numbering

| Case | Write | Not | Enf |
| --- | --- | --- | --- |
| Header number | `EXEC SP_NEW_KEY @ORGDIV, '<table kind>', @DOCDT, @NEWSEQ OUTPUT;` (base date `YYYYMMDD`; variables, since EXEC takes no expressions; table kind as in the existing SAVE of the same business), then the number as in the skeleton | writing the numbering table (`SY100T`), also not to remove a loop | c |
| Several numbers in one save | a small loop holding only the numbering `EXEC` and the statement recording the number into staging; real writes set-based outside it; say why the loop stays | writes inside the loop (a loop without the numbering call fails) | ? |
| Detail sequence | inside each `INSERT … SELECT`: `ISNULL(B.MAXSEQ, 0) + ROW_NUMBER() OVER (ORDER BY A.SEQ)` over a `LEFT OUTER JOIN` MAX derived table, MAX column `MAX<col>` (`MAXSEQ`, `MAXSEQ2`); several parents in one XML: `PARTITION BY A.<parent key>` | `CROSS JOIN (SELECT MAX(…))`; `SELECT @SEQ = MAX(…)` | c |
| Where it is computed | in the INSERT | a staging `UPDATE` beforehand; the screen | |
| Two tables sharing a sequence | staging has a unique sort key (XML `SEQ`, staging `IDENTITY`): both INSERTs use the same expression and `ORDER BY` that key; otherwise the second INSERT reads the rows the first wrote, by business key | ordering by a non-unique expression | |

## Closing check

`F_IS_CLOSED(@ORGDIV, <module>, <kind>, <period>, '1')`: module as in the existing SAVE of the same business (`'MA'` materials); kind `'1'` year (`LEFT(date, 4)`), `'2'` month (`LEFT(date, 6)`). Returns `''` no closing data, `'Y'` closed, else may proceed.

A stock-changing SAVE runs these four blocks (form as in the skeleton, `16, 9`) in order before any write, on the date the movement is booked on (receipt or issue date; an edit checks whether old and new date can differ):

| Call | Result | Message |
| --- | --- | --- |
| `F_IS_CLOSED(@ORGDIV, 'MA', '1', LEFT(A.OUTDT, 4), '1')` | `''` | `년마감 정보가 없습니다. 년/월마감 프로그램에서 년마감 정보를 생성한 후 처리 가능합니다.` |
| same | `'Y'` | `년 마감이 완료되었습니다. 년/월마감 프로그램에서 년마감 해제 후 처리 가능합니다.` |
| `F_IS_CLOSED(@ORGDIV, 'MA', '2', LEFT(A.OUTDT, 6), '1')` | `''` | `월마감 정보가 없습니다. 년/월마감 프로그램에서 월마감 정보를 생성한 후 처리 가능합니다.` |
| same | `'Y'` | `월 마감이 완료되었습니다. 년/월마감 프로그램에서 월마감 해제 후 처리 가능합니다.` |
