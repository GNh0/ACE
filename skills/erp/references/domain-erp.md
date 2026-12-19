# ERP domain: stock moves

Stock-changing SAVEs. Generic SAVE rules: sql [save](../../sql/references/save.md); allocation: sql [save-stock](../../sql/references/save-stock.md); numbering and closing: [sp-save](sp-save.md).

## Stock periods

A changed detail period recomputes the opening balance as of the new start. Across items and months reconcile opening + receipts − issues with closing stock, and compare movements and closing balances with the summary grid.

## Stock move: issue + receipt in one save

One save writes paired rows into the issue and receipt tables; ledgers read both, so a broken pair corrupts stock. Require an existing, unique order header per company/order here: INNER excludes unmatched issues from receipts. Establish that invariant before writing either side. If the header is optional, preserve the issue with LEFT OUTER JOIN and specify the missing-header warehouse explicitly. Assume staging for one company and one row per order, line and item.

```sql
EXEC SP_NEW_KEY @ORGDIV, 'STOCK_OUT', @OUTDT, @NEWSEQ OUTPUT;

INSERT INTO STOCK_OUT
(
       ORGDIV   , RECDT     , SEQ1     , SEQ2
     , ORDNUM   , ORDSEQ    , ITEMCD   , QTY
     , OUTDT    , REGDT     , REGEMPNO , STORAGE
)
SELECT @ORGDIV  , @OUTDT    , @NEWSEQ  , ROW_NUMBER() OVER (ORDER BY A.ORDNUM, A.ORDSEQ, A.ITEMCD)
     , A.ORDNUM , A.ORDSEQ  , A.ITEMCD , A.QTY
     , @OUTDT   , GETDATE() , @USERID  , (CASE WHEN B.REQLOCA = '3' THEN '3000' ELSE '1001' END)
FROM @TMP_DETAIL A
        LEFT OUTER JOIN (
                         SELECT T.ORDNUM
                              , T.ORDSEQ
                              , T.REQLOCA
                         FROM REQUEST_REV T
                                 INNER JOIN (
                                             SELECT T.ORDNUM
                                                  , T.ORDSEQ
                                                  , MAX(T.REVNO) AS MAXREVNO
                                             FROM REQUEST_REV T
                                             WHERE T.ORGDIV = @ORGDIV
                                             GROUP BY T.ORDNUM, T.ORDSEQ
                                            ) T1
                                            ON T.ORDNUM = T1.ORDNUM
                                            AND T.ORDSEQ = T1.ORDSEQ
                                            AND T.REVNO = T1.MAXREVNO
                         WHERE T.ORGDIV = @ORGDIV
                        ) B
                        ON A.ORDNUM = B.ORDNUM
                        AND A.ORDSEQ = B.ORDSEQ
WHERE A.CHK = 'Y';

INSERT INTO STOCK_IN
(
       ORGDIV   , RECDT    , SEQ1   , SEQ2
     , ORDNUM   , ORDSEQ   , ITEMCD   , QTY
     , REGDT     , REGEMPNO , STORAGE
)
SELECT A.ORGDIV , A.RECDT  , A.SEQ1 , A.SEQ2
     , A.ORDNUM , A.ORDSEQ , A.ITEMCD , A.QTY
     , GETDATE() , @USERID  , (CASE WHEN B.LOCATION = '1' THEN '9999' ELSE '7777' END)
FROM STOCK_OUT A
        INNER JOIN ORDER_HEADER B
                ON A.ORGDIV = B.ORGDIV
                AND A.ORDNUM = B.ORDNUM
WHERE A.ORGDIV = @ORGDIV
  AND A.RECDT = @OUTDT
  AND A.SEQ1 = @NEWSEQ;
```

- Use the full issue key (`ORGDIV`, `RECDT`, `SEQ1`, `SEQ2`) for each receipt. Read earlier writes instead of repeating derived blocks.
- `ROW_NUMBER()` orders by real business keys, never a constant such as `@ORGDIV` (order changes per run).
- A conditional value (warehouse) is a `CASE` inside the INSERT; a condition with revisions JOINs a derived table keeping only the latest (`MAX(REVNO)`).
- `TOP 1` / `DISTINCT` to pick targets hides duplicated keys: `GROUP BY` the full key.

## Deleting a stock move

Delete both tables with the same key condition; no path deletes only one. First check that later results stay valid: `existing total − deleted < later results total` → error. Sum each quantity by the same key first, then JOIN (joining first multiplies rows). Assume selected rows are validated receipts of this company. Only keys with both totals enter this comparison: no sales means no later-result constraint; missing receipts must not be treated as a successful check.

```sql
IF EXISTS (
           SELECT 1
           FROM (
                 SELECT T1.CODE AS ORDNUM
                      , T1.SEQ1 AS ORDSEQ
                      , SUM(T.QTY) AS DELQTY
                 FROM @TMP_LIST T
                         CROSS APPLY DBO.F_SPLIT_KEY(T.ORDKEY) T1
                 WHERE T.GBN = 'DEL'
                 GROUP BY T1.CODE, T1.SEQ1
                ) A
                   INNER JOIN (
                               SELECT T.ORDNUM
                                    , T.ORDSEQ
                                    , SUM(T.QTY) AS INQTY
                               FROM STOCK_IN T
                               WHERE T.ORGDIV = @ORGDIV
                               GROUP BY T.ORDNUM, T.ORDSEQ
                              ) B
                              ON A.ORDNUM = B.ORDNUM
                              AND A.ORDSEQ = B.ORDSEQ
                   INNER JOIN (
                               SELECT T.ORDNUM
                                    , T.ORDSEQ
                                    , SUM(T.QTY) AS SALEQTY
                               FROM SALES_RESULT T
                               WHERE T.ORGDIV = @ORGDIV
                               GROUP BY T.ORDNUM, T.ORDSEQ
                              ) C
                              ON A.ORDNUM = C.ORDNUM
                              AND A.ORDSEQ = C.ORDSEQ
           -- 기존 입고수량 - 삭제수량 < 매출실적수량
           WHERE B.INQTY - A.DELQTY < C.SALEQTY
          )
BEGIN
    RAISERROR('매출실적 수량보다 출고수량이 적어질 수 없습니다. 삭제 불가 합니다.', 16, 1);
    RETURN;
END
```

- Display keys: [keys](keys.md).
- The closing check uses the stored issue date of the target rows, not the XML date.
