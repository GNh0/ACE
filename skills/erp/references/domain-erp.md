# ERP domain: stock moves

Stock-changing SAVEs. Generic SAVE rules: sql [save](../../sql/references/save.md); allocation: sql [save-stock](../../sql/references/save-stock.md); numbering and closing: [sp-save](sp-save.md).

## Stock periods

A changed detail period recomputes the opening balance as of the new start. Across items and months reconcile opening + receipts − issues with closing stock, and compare movements and closing balances with the summary grid.

## Stock move: issue + receipt in one save

One save writes paired rows into the issue and receipt tables; ledgers read both, so a broken pair corrupts stock.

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
                         -- REQUEST_REV latest revision only: its MAX(REVNO) per ORDNUM, ORDSEQ
                        ) B
                        ON A.ORDNUM = B.ORDNUM
                        AND A.ORDSEQ = B.ORDSEQ
WHERE A.CHK = 'Y';

INSERT INTO STOCK_IN
(
       ORGDIV   , RECDT   , SEQ1   , SEQ2
     , STORAGE
)
SELECT A.ORGDIV , A.RECDT , A.SEQ1 , A.SEQ2
     , (CASE WHEN B.LOCATION = '1' THEN '9999' ELSE '7777' END)
FROM STOCK_OUT A
        LEFT OUTER JOIN ORDER_HEADER B
                     ON A.ORGDIV = B.ORGDIV
                     AND A.ORDNUM = B.ORDNUM
WHERE A.ORGDIV = @ORGDIV
  AND A.RECDT = @OUTDT
  AND A.SEQ1 = @NEWSEQ;
```

- The receipt reads the issue rows just written by business key (`RECDT`, `SEQ1`), so both get the same `SEQ2` ([sp-save](sp-save.md) paired sequences); later steps read earlier rows instead of repeating a derived block.
- `ROW_NUMBER()` orders by real business keys, never a constant such as `@ORGDIV` (order changes per run).
- A conditional value (warehouse) is a `CASE` inside the INSERT; a condition with revisions JOINs a derived table keeping only the latest (`MAX(REVNO)`).
- `TOP 1` / `DISTINCT` to pick targets hides duplicated keys: `GROUP BY` the full key.

## Deleting a stock move

Delete both tables with the same key condition; no path deletes only one. First check that later results stay valid: `existing total − deleted < later results total` → error. Sum each quantity by the same key first, then JOIN (joining first multiplies rows).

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
                               -- SALES_RESULT summed the same way: SUM(T.QTY) AS SALEQTY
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

- A screen display key (`20260129-1`) is split with `F_SPLIT_KEY` and joined on its parts ([keys](keys.md)).
- The closing check uses the stored issue date of the target rows, not the XML date.
