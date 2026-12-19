# SAVE SP: skeleton, transaction, numbering, closing

Header block: [sp-select](sp-select.md). Generic SAVE rules (fixed rules, sequences, paired rows, errors, debug SELECT, audit columns, kept variables, row states): sql [save](../../sql/references/save.md). Mode names: [screen](screen.md).

The common objects (`SP_LOG_XML`, `SP_NEW_KEY`, `F_IS_CLOSED`, `F_SPLIT_KEY`, name functions) are listed in [profile](profile.md); in another database first check each exists with the same arguments, and change them only when asked.

## Skeleton: header + detail

For a single-table save keep one side. This SaveTrn excerpt assumes one header, shows normal XML cleanup only and omits the marked business writes and checks. Resolve [error cleanup](../../sql/references/save.md) before use.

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

    DECLARE @TMPXX110T TABLE
    (
          GBN     VARCHAR(3)
        , DOCNUM  VARCHAR(20)
        , SEQ     INT
        , ITEMCD  VARCHAR(20)
        , QTY     NUMERIC(18, 4)
        , ROWNO   INT IDENTITY(1, 1)
    );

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
    SET @DOC_ID = NULL;

    IF ISNULL(@XMLDETAIL, '') <> ''
    BEGIN
        EXEC SP_XML_PREPAREDOCUMENT @DOC_ID OUTPUT, @XMLDETAIL;

        INSERT INTO @TMPXX110T
        (
               GBN   , DOCNUM   , SEQ
             , ITEMCD   , QTY
        )
        SELECT T.GBN , T.DOCNUM , T.SEQ
             , T.ITEMCD , T.QTY
        FROM OPENXML(@DOC_ID, '/ROOT/XX110T', 1)
        WITH
        (
              GBN     VARCHAR(3)
            , DOCNUM  VARCHAR(20)
            , SEQ     INT
            , ITEMCD  VARCHAR(20)
            , QTY     NUMERIC(18, 4)
        ) T;

        EXEC SP_XML_REMOVEDOCUMENT @DOC_ID;
        SET @DOC_ID = NULL;
    END

    -- checks for every mode, once, before any write.
    -- Illustrative block only: a stock-changing save needs all four closing blocks below.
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
        -- NEW/EDIT checks (rows with GBN <> 'DEL'), before either mode writes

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

            -- header UPDATE; detail GBN = 'DEL' DELETE

            UPDATE A
            SET A.ITEMCD = B.ITEMCD
              , A.QTY = B.QTY
              , A.MODDT = GETDATE()
              , A.MODEMPNO = @USERID
              , A.MODIP = @USERIP
            FROM XX110T A
                    INNER JOIN @TMPXX110T B
                            ON A.DOCNUM = B.DOCNUM
                            AND A.SEQ = B.SEQ
            WHERE A.ORGDIV = @ORGDIV
              AND A.DOCNUM = @DOCNUM
              AND B.GBN = 'MOD';
        END

        -- detail 'NEW' rows, once for NEW and EDIT, after the mode-specific writes
        INSERT INTO XX110T
        (
               ORGDIV    , DOCNUM   , SEQ
             , ITEMCD    , QTY      , REGDT
             , REGEMPNO  , REGIP
        )
        SELECT @ORGDIV   , @DOCNUM  , ISNULL(B.MAXSEQ, 0) + ROW_NUMBER() OVER (ORDER BY A.ROWNO)
             , A.ITEMCD  , A.QTY    , GETDATE()
             , @USERID   , @USERIP
        FROM @TMPXX110T A
                LEFT OUTER JOIN (
                                 SELECT T.ORGDIV
                                      , T.DOCNUM
                                      , MAX(T.SEQ) AS MAXSEQ
                                 FROM XX110T T
                                 WHERE T.ORGDIV = @ORGDIV
                                   AND T.DOCNUM = @DOCNUM
                                 GROUP BY T.ORGDIV, T.DOCNUM
                                ) B
                                ON B.ORGDIV = @ORGDIV
                                AND B.DOCNUM = @DOCNUM
        WHERE A.GBN = 'NEW';

        SET @OUTPUT = @DOCNUM; -- the key the screen refocuses, built like KEYCODE
    END
END;
```

| Case | Write | Not | Enf |
| --- | --- | --- | --- |
| Staging | one table variable per XML named after its target (`@TMPXX110T`), same columns and order as the `WITH` list, types from the real schema; with identical schemas `SELECT *` or an explicit list are both fine (never a finding) | `SELECT *` when staging differs from the XML (extra `IDENTITY`, computed or renamed columns): then an explicit mapped list is required | |
| New detail order | new rows arrive with `SEQ` 0, so order them by a unique staging `IDENTITY` (`ROWNO`) | `ORDER BY A.SEQ` over new rows | |
| MAX join | filtered to the document number the SP resolved (`@DOCNUM`), so details without that number still find the existing MAX | joining on a document number the XML may lack | ? (non-key ON filter) |
| Error messages | polite Korean sentences, usually ending `확인 후 진행바랍니다.` or `~할 수 없습니다.` | | |

## Transaction follows the caller

Find the screen's call line before touching transaction code (`BEGIN TRAN`, `COMMIT`, `ROLLBACK`, `TRY/CATCH`, `THROW`, `XACT_ABORT`, `@STARTTRANCOUNT`). What the SP keeps per caller: sql [save](../../sql/references/save.md) fixed rules.

| Case | Write | Not | Enf |
| --- | --- | --- | --- |
| `db.SaveTrn` | `--caller trn` | | c |
| `db.SaveNoTrn` | `--caller plain` | | c (token only; see [fixed rules](../../sql/references/save.md)) |
| Another SP, external system or no caller found | `--caller unknown`; keep the SP transaction code and report which caller you sought and where | | ? |

- Under `SaveTrn` an SP `ROLLBACK` also ends the caller's transaction (error 266). Under `SaveNoTrn` the SP transaction is the only protection: without it a failing write (truncation, NOT NULL, deadlock) leaves earlier writes behind, checks first or not.
- On `SaveNoTrn`, report the call (file, line) and propose switching to `SaveTrn`, then dropping the SP transaction; only that switch waits for the user, other requested edits go ahead. A project can mix both; never infer from another screen.

## Null arguments

An XML or optional argument the screen can leave `null` in any mode (check the caller; e.g. detail XML on delete) gets `= NULL`, else the call fails "not supplied" ([framework](framework.md)). That is enough: `SP_XML_PREPAREDOCUMENT` accepts NULL and `OPENXML` returns no rows.

## Numbering

| Case | Write | Not | Enf |
| --- | --- | --- | --- |
| Header number | `EXEC SP_NEW_KEY @ORGDIV, '<table kind>', @DOCDT, @NEWSEQ OUTPUT;` (base date `YYYYMMDD`; table kind as in the existing SAVE of the same business), then the number as in the skeleton | bypassing the numbering SP even to remove a loop | c (profile numbering table writes) |
| Several numbers in one save | a small loop holding only the numbering `EXEC` and the statement recording the number into staging; real writes set-based outside it; say in the answer why the loop stays | business writes in the loop | c / ? per [loop checks](../../sql/references/save.md) |
| Detail sequence | MAX column `MAX<col>` (`MAXSEQ`, `MAXSEQ2`); several parents in one XML: `PARTITION BY A.<parent key>` | | |

## Closing check

`F_IS_CLOSED(@ORGDIV, <module>, <kind>, <period>, '1')`: module as in the existing SAVE of the same business (`'MA'` materials); kind `'1'` year (`LEFT(date, 4)`), `'2'` month (`LEFT(date, 6)`). Returns `''` no closing data, `'Y'` closed, else may proceed.

A stock-changing SAVE runs these four blocks (form as in the skeleton, `16, 9`) in order before any write, on the date the movement is booked on (receipt or issue date; an edit checks whether old and new date can differ):

| Call | Result | Message |
| --- | --- | --- |
| `F_IS_CLOSED(@ORGDIV, 'MA', '1', LEFT(A.OUTDT, 4), '1')` | `''` | `년마감 정보가 없습니다. 년/월마감 프로그램에서 년마감 정보를 생성한 후 처리 가능합니다.` |
| same | `'Y'` | `년 마감이 완료되었습니다. 년/월마감 프로그램에서 년마감 해제 후 처리 가능합니다.` |
| `F_IS_CLOSED(@ORGDIV, 'MA', '2', LEFT(A.OUTDT, 6), '1')` | `''` | `월마감 정보가 없습니다. 년/월마감 프로그램에서 월마감 정보를 생성한 후 처리 가능합니다.` |
| same | `'Y'` | `월 마감이 완료되었습니다. 년/월마감 프로그램에서 월마감 해제 후 처리 가능합니다.` |
