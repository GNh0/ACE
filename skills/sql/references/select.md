# SELECT patterns

- Detail totals per header: GROUP BY the detail on the full header key in a derived table, then LEFT OUTER JOIN it; missing totals per [NULL handling](style.md#null-handling).
- Several result sets in one mode: one branch, the caller's read order; shared processing and other modes' conditions stay in scope.

## EXISTS → JOIN
Report these subqueries in review.
1. Equalities with the outer row (`T.KEY = A.KEY`) are link keys; other conditions go into the derived table's WHERE.
2. GROUP BY the link keys and LEFT OUTER JOIN on them (rows do not multiply); `ISNULL(B.KEY, '') <> ''` in WHERE = EXISTS, `= ''` = NOT EXISTS.
3. `OR` with different link keys: one derived table per branch, combined as `(ISNULL(B.KEY, '') <> '' OR ISNULL(B1.KEY, '') <> '')`.
4. Non-equality with the outer row (`>=` …): return the value as a key or aggregate (`SUM(T.QTY) AS OUTQTY`) and compare in the outer WHERE (`A.QTY > ISNULL(B.OUTQTY, 0)`), not in ON or HAVING. Require at most one matching derived row per outer key. If grouping or aggregation changes existence semantics, keep the original and [report why](style.md#rule-table).
5. Check against the original that every condition moved once.

Original: `EXISTS (SELECT 1 FROM WORK_RESULT T WHERE T.ITEMCD = A.ITEMCD AND T.FINYN = 'Y' AND (T.PROCCD = '00' OR T.ORDNUM = A.ORDNUM))`.
```sql
SELECT A.ORDNUM
     , A.ITEMCD
FROM WORK_PLAN A
        LEFT OUTER JOIN (
                         SELECT T.ITEMCD
                         FROM WORK_RESULT T
                         WHERE T.PROCCD = '00'
                           AND T.FINYN = 'Y'
                         GROUP BY T.ITEMCD
                        ) B
                        ON A.ITEMCD = B.ITEMCD
        LEFT OUTER JOIN (
                         SELECT T.ORDNUM
                              , T.ITEMCD
                         FROM WORK_RESULT T
                         WHERE T.FINYN = 'Y'
                         GROUP BY T.ORDNUM, T.ITEMCD
                        ) B1
                        ON A.ORDNUM = B1.ORDNUM
                        AND A.ITEMCD = B1.ITEMCD
WHERE (ISNULL(B.ITEMCD, '') <> '' OR ISNULL(B1.ITEMCD, '') <> '')
```

## Eligibility, exclusion and result order
Return an approved, unposted document and its lines. Assume one approval at most per company/document, a nonempty posted key and a caller that expects an empty second set when ineligible.
```sql
IF @WORKTYPE = 'DETAIL'
BEGIN
    SELECT A.DOCUMENT_NO
         , B.CUSTOMER_NAME
    FROM DOCUMENT_HEADER A
            LEFT OUTER JOIN DOCUMENT_APPROVAL A1
                         ON A.COMPANY_ID = A1.COMPANY_ID
                         AND A.DOCUMENT_NO = A1.DOCUMENT_NO
            LEFT OUTER JOIN POSTED_DOCUMENT A2
                         ON A.COMPANY_ID = A2.COMPANY_ID
                         AND A.DOCUMENT_NO = A2.DOCUMENT_NO
            LEFT OUTER JOIN CUSTOMER_MASTER B
                         ON A.COMPANY_ID = B.COMPANY_ID
                         AND A.CUSTOMER_ID = B.CUSTOMER_ID
    WHERE A.COMPANY_ID = @COMPANY_ID
      AND A.DOCUMENT_NO = @DOCUMENT_NO
      -- 승인 완료, 미전기
      AND A1.APPROVAL_STATE = 'APPROVED'
      AND ISNULL(A2.DOCUMENT_NO, '') = ''

    SELECT A.DOCUMENT_NO
         , A.LINE_NO
         , A.QTY
    FROM DOCUMENT_DETAIL A
            LEFT OUTER JOIN DOCUMENT_APPROVAL A1
                         ON A.COMPANY_ID = A1.COMPANY_ID
                         AND A.DOCUMENT_NO = A1.DOCUMENT_NO
            LEFT OUTER JOIN POSTED_DOCUMENT A2
                         ON A.COMPANY_ID = A2.COMPANY_ID
                         AND A.DOCUMENT_NO = A2.DOCUMENT_NO
    WHERE A.COMPANY_ID = @COMPANY_ID
      AND A.DOCUMENT_NO = @DOCUMENT_NO
      -- 승인 완료, 미전기
      AND A1.APPROVAL_STATE = 'APPROVED'
      AND ISNULL(A2.DOCUMENT_NO, '') = ''
    ORDER BY A.LINE_NO
END
```
