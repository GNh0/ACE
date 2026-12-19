# Complex SELECT

First write what one result row is (item? item × month?) and check every derived table keeps that unit; one that multiplies rows breaks all later totals.

## BOM expansion
```sql
SELECT B.PARENTID
     , B.ID
     , B.ITEMCD
     , B.SORTKEY
     , C.ITEMNM
FROM (
      SELECT T.PRNTITEMCD
      FROM BOM_DETAIL T
              INNER JOIN (
                          SELECT T.PRNTITEMCD
                               , MAX(T.RVNO) AS MAXRVNO
                          FROM BOM_REVISION T
                          GROUP BY T.PRNTITEMCD
                         ) T1
                         ON T.PRNTITEMCD = T1.PRNTITEMCD
                         AND T.RVNO = T1.MAXRVNO
      WHERE T.CHLDITEMCD = @ITEMCD
      GROUP BY T.PRNTITEMCD
     ) A
        CROSS APPLY DBO.ITEMBOMTREE(A.PRNTITEMCD) B
        LEFT OUTER JOIN ITEM_MASTER C
                     ON B.ITEMCD = C.ITEMCD
ORDER BY B.PARENTID, B.SORTKEY;
```
- `CROSS APPLY` the existing table function; check its return columns and sort key in its definition. A tree grid gets `PARENTID`, `ID`, `SORTKEY` unchanged.
- Latest revision: join the revision table grouped by item with `MAX(RVNO)`, exclude parents without a matching revision to avoid stale children.
- Reverse expansion: parents having the start item as child (derived `A`), then expand them.
- Multiply unit quantities along each level unless the function already returns cumulative quantities.

## Monthly pivot
```sql
SELECT P.GBCD
     , P.GBNM
     , P.[01] AS MON01
     , P.[02] AS MON02
     , P.[TOTAL] AS TOTAL
FROM (
      SELECT A2.GBCD
           , A2.GBNM
           , A.MON
           , A2.VAL
      FROM (
            VALUES ('01'), ('02'), ('TOTAL')
           ) A(MON)
              LEFT OUTER JOIN (
                               SELECT (CASE WHEN GROUPING(T.MON) = 1 THEN 'TOTAL' ELSE T.MON END) AS MON
                                    , SUM(T.BADQTY) AS BADQTY
                                    , SUM(T.PRODQTY) AS PRODQTY
                               FROM (
                                     SELECT SUBSTRING(T.RECDT, 5, 2) AS MON
                                          , SUM(T.QTY) AS BADQTY
                                          , 0 AS PRODQTY
                                     FROM BAD_RESULT T
                                     WHERE T.ORGDIV = @ORGDIV
                                       AND T.RECDT BETWEEN @FRDT AND @TODT
                                     GROUP BY SUBSTRING(T.RECDT, 5, 2)
                                     UNION ALL
                                     SELECT SUBSTRING(T.RECDT, 5, 2) AS MON
                                          , 0 AS BADQTY
                                          , SUM(T.QTY) AS PRODQTY
                                     FROM PROD_RESULT T
                                     WHERE T.ORGDIV = @ORGDIV
                                       AND T.RECDT BETWEEN @FRDT AND @TODT
                                     GROUP BY SUBSTRING(T.RECDT, 5, 2)
                                    ) T
                               GROUP BY ROLLUP(T.MON)
                              ) A1
                              ON A.MON = A1.MON
              CROSS APPLY (
                           VALUES ('A', '생산수량', ISNULL(A1.PRODQTY, 0))
                                , ('B', '불량수량', ISNULL(A1.BADQTY, 0))
                                , ('C', '불량율(%)', CONVERT(NUMERIC(18, 1), 100.0 * ISNULL(A1.BADQTY, 0)
                                                         / NULLIF(ISNULL(A1.PRODQTY, 0), 0)))
                          ) A2(GBCD, GBNM, VAL)
     ) A
PIVOT (
       MAX(VAL)
       FOR MON IN ([01], [02], [TOTAL])
      ) P
ORDER BY P.GBCD;
```
Use the first two months of one year here; extend the list and output together. Sources are UNION ALLed, never JOINed (rows multiply); `ROLLUP` adds the total row; the month list keeps empty months; `GBCD` sorts kinds; outer names match the screen FieldName.
- Divide totals by totals: the TOTAL rate (total defects / total production) is recomputed on the ROLLUP row, never a sum or average of monthly rates.
- Only if the chart needs a separate result, return the pre-PIVOT shape (kind, month, value) as a second result set in the branch, in read order. Fixed months: static PIVOT; dynamic SQL only for run-time columns, with the reason.

## Search arguments
Search-type combo `@TYPE` and text `@TEXT` (passed last) return everything when either is empty:
```sql
WHERE A.ORGDIV = @ORGDIV
  AND ((ISNULL(@TYPE, '') = '' OR ISNULL(@TEXT, '') = '' AND 1 = 1)
       OR (ISNULL(@TYPE, '') = 'ITEM' AND (ISNULL(A.ITEMCD, '') LIKE '%' + ISNULL(@TEXT, '') + '%'
                                            OR ISNULL(B.ITEMNM, '') LIKE '%' + ISNULL(@TEXT, '') + '%'))
       OR (ISNULL(@TYPE, '') = 'INSIZ' AND ISNULL(F.CNT, 0) >= 1))
```
- `@TYPE` = the combo's real codes (`cboSelectType.MainCode` = screen ID in `MS011T`); column and `@TEXT` both in ISNULL.
- Detail search from a header list: derived `F` = detail filtered by `@TYPE`/`@TEXT`, `COUNT(T.ORGDIV) AS CNT` per header key, LEFT OUTER JOINed (replaces `EXISTS`).
- Optional prefix: `AND A.X LIKE ISNULL(@X, '') + '%'`, not `@X = '' OR A.X = @X`.
- Date-type switch: `AND ((@DTGB = 'A' AND A.ORDDT BETWEEN @FRDT AND @TODT) OR (@DTGB = 'B' AND A.DLVDT BETWEEN @FRDT AND @TODT))`; `cboDTGB` gets CODE/NAME rows.
- Attachments: `SY905T` grouped by `DATNUM`, `COUNT(T.DATNUM) AS ATTCNT` (`STRING_AGG(T.REALNM, ', ')` for names).
- Done marks: `(CASE WHEN ISNULL(G.INDT, '') <> '' THEN '○' ELSE '' END) AS PRODFINYN`.
