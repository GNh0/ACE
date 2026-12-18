# SELECT patterns

- Detail totals per header: GROUP BY the detail on the full header key in a derived table, then LEFT OUTER JOIN it; missing totals per [NULL handling](style.md#null-handling).
- Excluding processed rows: [exclusion join](style.md#joins) on the full key.
- Several result sets in one mode: one branch, the caller's read order; shared processing and other modes' conditions stay in scope.

## EXISTS → JOIN
Your lines use JOINs; existing ones: a rewrite converts, targeted and format-only list (logic), a review reports. SAVE `IF EXISTS` stays.
1. Equalities with the outer row (`T.KEY = A.KEY`) are link keys; other conditions go into the derived table's WHERE.
2. GROUP BY the link keys and LEFT OUTER JOIN on them (rows do not multiply); `ISNULL(B.KEY, '') <> ''` in WHERE = EXISTS, `= ''` = NOT EXISTS.
3. `OR` with different link keys: one derived table per branch, combined as `(ISNULL(B.KEY, '') <> '' OR ISNULL(B1.KEY, '') <> '')`; same source → same letter plus number.
4. Non-equality with the outer row (`>=` …): return the value as a key or aggregate (`SUM(T.QTY) AS OUTQTY`) and compare in the outer WHERE (`A.QTY > ISNULL(B.OUTQTY, 0)`), not in ON or HAVING. Keep EXISTS only when impossible, and say why.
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
