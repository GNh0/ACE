# Allocation and quantity limits

Framework issue + receipt pairs: [erp domain-erp](../../erp/references/domain-erp.md).

## Allocation INSERT
One INSERT allocates stock or receipts to requests in arrival order, no loop or intermediate table: running start/end quantities per grouping key for requests (`A`) and stock with a remainder (`B`), joined where ranges overlap; allocated = smaller end − larger start (`ALLOCQTY`, named in a `CROSS APPLY` so the grid stays on one line). `STOCK_RECEIPT` is unique by `COMPANY_ID`, `RECEIPT_NO`, `RECEIPT_LINE`; fix the company before grouping by the latter two.

Before writing:
- `IF EXISTS` per grouping key requested total (`A` by `ITEM_CODE`, `LOT_NO`) > remaining stock (`B` remainder by key, LEFT OUTER JOINed, `ISNULL(…, 0)`) → `RAISERROR('The stock is not enough for the requested quantity.', 16, 1)`, `RETURN`.
- Derive the allocation and compare each request line's `QTY` with its allocated total (by `LINE_NO`, LEFT OUTER JOIN, `ISNULL(…, 0)`); reject a mismatch with the same error.

Assume a new issue number and unique line numbers within the document. Only overlapping ranges produce issues.
```sql
INSERT INTO STOCK_ISSUE
(
       COMPANY_ID  , ISSUE_NO  , ISSUE_LINE
     , RECEIPT_NO   , RECEIPT_LINE   , DOCUMENT_NO
     , LINE_NO      , QTY
)
SELECT @COMPANY_ID , @ISSUE_NO , ROW_NUMBER() OVER (ORDER BY A.LINE_NO, B.RECEIPT_DT, B.RECEIPT_NO, B.RECEIPT_LINE)
     , B.RECEIPT_NO , B.RECEIPT_LINE , @DOCUMENT_NO
     , A.LINE_NO    , C.ALLOCQTY
FROM (
      SELECT T.LINE_NO
           , T.ITEM_CODE
           , T.LOT_NO
           , SUM(T.QTY) OVER (PARTITION BY T.ITEM_CODE, T.LOT_NO ORDER BY T.LINE_NO ROWS UNBOUNDED PRECEDING)
             - T.QTY AS START_QTY
           , SUM(T.QTY) OVER (PARTITION BY T.ITEM_CODE, T.LOT_NO ORDER BY T.LINE_NO ROWS UNBOUNDED PRECEDING) AS END_QTY
      FROM DOCUMENT_DETAIL T
      WHERE T.COMPANY_ID = @COMPANY_ID
        AND T.DOCUMENT_NO = @DOCUMENT_NO
     ) A
        INNER JOIN (
                    SELECT T.RECEIPT_NO
                         , T.RECEIPT_LINE
                         , T.RECEIPT_DT
                         , T.ITEM_CODE
                         , T.LOT_NO
                         , SUM(T2.REMAINQTY) OVER (PARTITION BY T.ITEM_CODE, T.LOT_NO
                                                   ORDER BY T.RECEIPT_DT, T.RECEIPT_NO, T.RECEIPT_LINE
                                                   ROWS UNBOUNDED PRECEDING) - T2.REMAINQTY AS START_QTY
                         , SUM(T2.REMAINQTY) OVER (PARTITION BY T.ITEM_CODE, T.LOT_NO
                                                   ORDER BY T.RECEIPT_DT, T.RECEIPT_NO, T.RECEIPT_LINE
                                                   ROWS UNBOUNDED PRECEDING) AS END_QTY
                    FROM STOCK_RECEIPT T
                            LEFT OUTER JOIN (
                                             SELECT T.RECEIPT_NO
                                                  , T.RECEIPT_LINE
                                                  , SUM(T.QTY) AS ISSUEQTY
                                             FROM STOCK_ISSUE T
                                             WHERE T.COMPANY_ID = @COMPANY_ID
                                             GROUP BY T.RECEIPT_NO, T.RECEIPT_LINE
                                            ) T1
                                            ON T.RECEIPT_NO = T1.RECEIPT_NO
                                            AND T.RECEIPT_LINE = T1.RECEIPT_LINE
                            CROSS APPLY (
                                         SELECT T.QTY - ISNULL(T1.ISSUEQTY, 0) AS REMAINQTY
                                        ) T2
                    WHERE T.COMPANY_ID = @COMPANY_ID
                      -- 입고수량 > 누적출고수량
                      AND T.QTY > ISNULL(T1.ISSUEQTY, 0)
                   ) B
                   ON A.ITEM_CODE = B.ITEM_CODE
                   AND A.LOT_NO = B.LOT_NO
                   AND A.START_QTY < B.END_QTY
                   AND B.START_QTY < A.END_QTY
        CROSS APPLY (
                     SELECT (CASE WHEN A.END_QTY < B.END_QTY THEN A.END_QTY ELSE B.END_QTY END)
                            - (CASE WHEN A.START_QTY > B.START_QTY THEN A.START_QTY ELSE B.START_QTY END)
                            AS ALLOCQTY
                    ) C
```
Reallocating some rows in EDIT: add their business-key condition to `A` (e.g. rows without issues yet). Test two requests with one key, several stock rows, short stock, the same LOT in another company.

## Edited-quantity check
- In EDIT never count the document's stored contribution twice, miss repeated source keys or change units. Nullable quantities: learn what NULL means; never treat it as 0 silently or add a required-value rule.
- Shape, `@TMP_PROPOSAL` = the document's complete final contribution (retained rows in, deleted out; units, receipt existence, non-null keys and quantities already validated): `A` = `SUM(proposed quantity) AS PROPQTY` per full receipt key (repeated receipt keys summed); `B` = the already-validated matching receipt, `INNER JOIN STOCK_RECEIPT B` on `B.COMPANY_ID = @COMPANY_ID` and the receipt key; `C` = `SUM(T.QTY) AS ISSUEQTY` of `STOCK_ISSUE` of other documents only (`T.DOCUMENT_NO <> @DOCUMENT_NO`, same company) per the same key, LEFT OUTER JOINed; `-- 이번 제안수량 + 다른 문서 출고수량 > 입고수량` over `WHERE A.PROPQTY + ISNULL(C.ISSUEQTY, 0) > B.QTY` → `RAISERROR('The proposed quantity exceeds the receipt quantity.', 16, 1)`, `RETURN`.
- A caller sending only changed rows: derive its final contribution by its full-key/state flow first (else retained rows drop).
- Test at and over the limit, duplicate source keys, retained and deleted rows, the receipt in another company, EDIT with an existing contribution; shape proves neither units nor concurrency.
