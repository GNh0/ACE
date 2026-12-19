# SP header, SELECT SP, name lookup

Real arguments and types come from the caller and the schema. Layout: sql [style](../../sql/references/style.md).

## Procedure header

Every new SP starts with this block; keep its three items (label case and date form are free).

```sql
-- =============================================
-- AUTHOR:      {작성자명}
-- CREATE DATE: {첫작성일}
-- DESCRIPTION: {프로그램명} {저장 또는 조회}
-- =============================================
```

Author: the name in the newest same-role SP's header in the target (ask only if none has one). Date: first creation. Description: program name + `저장` or `조회`. An existing SP's author and date change only when asked. The header block is loose, structure is not: align matching `BEGIN`/`END` and indent their contents consistently.

## SELECT SP

```sql
CREATE PROCEDURE [dbo].[sp_XX000100_SELECT]
      @WORKTYPE VARCHAR(20) = NULL
    , @ORGDIV   VARCHAR(2)  = NULL
    , @FRDT     VARCHAR(8)  = NULL
    , @TODT     VARCHAR(8)  = NULL
    , @DOCNUM   VARCHAR(20) = NULL
AS
BEGIN
    SET NOCOUNT ON;
    SET ARITHABORT ON; -- C#(ADO.NET) 호출 시 SSMS와 실행계획이 달라 느려지는 것 방지

    IF @WORKTYPE = 'LIST'
    BEGIN
        SELECT 'N' AS CHK
             , A.DOCNUM
             , B.ITEMNM
        FROM XX100T A
                LEFT OUTER JOIN ITEM_MASTER B
                             ON A.ITEMCD = B.ITEMCD
        WHERE A.ORGDIV = @ORGDIV
          AND A.DOCDT BETWEEN @FRDT AND @TODT
        ORDER BY A.DOCDT DESC, A.DOCNUM;
    END
    ELSE IF @WORKTYPE = 'HEADER'
    BEGIN
        SELECT A.DOCNUM
             , A.DOCDT
        FROM XX100T A
        WHERE A.ORGDIV = @ORGDIV
          AND A.DOCNUM = @DOCNUM;
    END
    ELSE IF @WORKTYPE = 'DETAIL'
    BEGIN
        SELECT A.DOCNUM
             , A.SEQ
             , A.ITEMCD
             , A.QTY
        FROM XX110T A
        WHERE A.ORGDIV = @ORGDIV
          AND A.DOCNUM = @DOCNUM
        ORDER BY A.SEQ;
    END
END;
```

- Arguments: name, type and default aligned; SELECT arguments `= NULL`.
- `@WORKTYPE` values = the screen's `enum SelectType` members, one `IF … ELSE IF` branch each; every mode the screen queries (`HEADER` too) needs its own branch. The HEADER and DETAIL results are the schemas the screen saves, so they return the document key (`DOCNUM`). A check column is `'N' AS CHK`, first.
- An existing screen SP keeps its template and call contract (`@WORKTYPE`, `@ORGDIV`, `NULL` defaults).
- Carry length, Unicode, precision, scale and nullability from the schema through arguments, XML, staging, result and caller. Display digits belong to the screen; convert a calculation type only when the consumer needs it; mind the wider type `SUM` returns. Save times follow the existing `GETDATE()` style.

## Name lookup

| Case | Write | Not | Enf |
| --- | --- | --- | --- |
| Common-code name (process, kind …) | `LEFT OUTER JOIN MS011T` on `MAINCD = '<code kind>'` and the code value; PK `(MAINCD, SUBCD)` so rows do not multiply; one JOIN with its own alias per code kind | new `F_CODE_NAME` calls | |
| User name (registrant, modifier, person in charge …) | `LEFT OUTER JOIN MS095T` once per name (`B1` registrant, `B2` modifier): `ON A.ORGDIV = B1.ORGDIV AND A.REGEMPNO = B1.USERID` → `B1.USERNM AS REGEMPNM` | new `F_FIND_USERNM` calls | |
| User table where `USERID` can repeat (its PK is `(USERID, PRSNNUM)`) | JOIN `(SELECT T.ORGDIV, T.USERID, MAX(T.USERNM) AS USERNM FROM MS095T T GROUP BY T.ORGDIV, T.USERID)` | a plain JOIN that multiplies rows | |

```sql
SELECT A.DOCNUM
     , B.SUBNM AS PROCNM
     , B1.USERNM AS REGEMPNM
FROM XX100T A
        LEFT OUTER JOIN MS011T B
                     ON B.MAINCD = 'XP001'
                     AND A.PROCCD = B.SUBCD
        LEFT OUTER JOIN MS095T B1
                     ON A.ORGDIV = B1.ORGDIV
                     AND A.REGEMPNO = B1.USERID
WHERE A.ORGDIV = @ORGDIV
```

- The scalar functions run per row and are far slower on large tables.
- `USEYN`: keep an existing code-table `USEYN` restriction in ON; for a new lookup decide explicitly whether inactive codes may supply names (OPEN; join forms: sql [style](../../sql/references/style.md)).
- Existing name-function calls: a rewrite replaces them with the JOIN; targeted and format-only work keep and list them.
