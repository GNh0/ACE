# SQL lessons enforced by check_sql.py

Bodies of the (c) entries indexed in [lessons.md](lessons.md). Open this file only when `check_sql.py` fails one of these items or when promoting lessons. Titles are anchors; `Check:` names the checker item as it prints. Which original lines to fix follows the [task-type table](../../work/SKILL.md#scope).

## Layout

### All identifiers uppercase (v3.6.3)
- Mistake: kept the original case of output column names (after `AS`) or function/procedure names.
- Rule: everything uppercase except literals, comments and `[...]`. [style.md](style.md#sql-layout)
- Check: `Use uppercase outside literals, comments and delimited identifiers`

### Long INSERT values go at the line end (v3.6.8)
- Mistake: a 30+ character value mid-line pushed other lines' columns dozens of spaces apart.
- Rule: a long value is the last item on its line; the next column starts on the next line. [style-insert.md](style-insert.md#insert-column-grid)
- Check: `No 20-space gaps from long values`

### Clauses are left-aligned (2026-11-20)
- Mistake: right-aligned FROM/WHERE/AND to the end of SELECT (`  FROM`, ` WHERE`, `   AND`).
- Rule: FROM/WHERE/GROUP BY/ORDER BY start in SELECT's column; do not copy right alignment from existing SPs. [style.md](style.md#sql-layout)
- Check: `Do not right-align FROM or WHERE`

### Do not break the INSERT grid into one-cell lines (2026-11-20, PROJECT_A XM100500)
- Mistake: a long `ROW_NUMBER()` passed 120, so I put it alone on a line (`, SEQ2`) and split it, breaking the grid.
- Rule: keep the long value at the end of a shared line; if still over 120, shorten it with a staging `SEQ IDENTITY`. [style-insert.md](style-insert.md#insert-column-grid)
- Check: `No single-column rows in INSERT column grids except the last`, `At most 120 characters per line`

## SELECT

### No CTE, no #temp tables (2026-11-20, PROJECT_A XQ500100)
- Mistake: Codex used a CTE in `SP_XQ500100_SELECT` since the rule allowed one "when hard without"; user: "CTE랑 #임시테이블 내가 존나 싫어하는것들인데".
- Rule: never use CTE or `#temp` tables; derived JOINs. Table variables only for SAVE staging from OPENXML, never in a SELECT SP. [style.md](style.md#sql-layout)
- Check: `No CTE (WITH … AS)`, `No #temp tables`

### Banning one pattern made the model swap to another (2026-11-20, PROJECT_A XQ500100)
- Mistake: after "no CTE", Codex rewrote `SP_XQ500100_SELECT` with `#FORGINGLOT/#STOCK/#STOCKLOT` temp tables.
- Rule: ban both; use derived-table JOINs, `CROSS APPLY` and window functions (a SELECT SP takes no table variable either) and check the whole SP with `check_sql.py`, not only the corrected item. [style.md](style.md#sql-layout), [work](../../work/SKILL.md#scope)
- Check: `No CTE (WITH … AS)`, `No #temp tables`, `No table variables in SELECT procedures` over the whole file

### No table variables in a SELECT SP (2026-11-27)
- Mistake: a statistics SELECT SP staged its intermediate points, summaries and production totals in three table variables (`INSERT`/`UPDATE` into `@TMP…`), although table variables were meant for XML staging; user: "변수테이블 왜 저렇게 썻지? 장난치냐?", "내가 분명 싫다고 했는데".
- Rule: a SELECT SP is one query with derived-table JOINs, `CROSS APPLY` and window functions; table variables only for SAVE staging from OPENXML. [style.md](style.md#sql-layout)
- Check: `No table variables in SELECT procedures`

### DBO. on write targets, N'…', CONCAT( (2026-11-24)
- Mistake: new SPs put `DBO.` before tables, `N'…'` before literals and used `CONCAT(` although the user's SPs have none; user: "DBO 쳐붙이는 습관은 또 어디서 쳐 가져왔냐", "N' 이런것도 분명 난 N안붙였는데".
- Rule: no `DBO.` on tables (function calls keep it), `+` instead of `CONCAT(`, no `N'` (except for `sp_executesql`). [style.md](style.md#sql-layout)
- Check: `No DBO. schema on table references or write targets`, `Prefer + to built-in CONCAT when equivalent`, `No N'…' literals except the SQL and parameter declaration of sp_executesql` (were `[확인]` before 7.0.0)

### EXISTS/IN subquery → JOIN (v3.6.4)
- Mistake: left EXISTS/IN subqueries in WHERE.
- Rule: JOIN a derived table grouped by the link key. [select.md](select.md#exists--join)
- Check: `No EXISTS/IN subqueries in WHERE`

## SAVE structure

### No lock hints (repeated since before 2026-11-20)
- Mistake: added `WITH (UPDLOCK, HOLDLOCK)` to a SAVE or kept one from the original.
- Rule: never use lock hints or copy them from a reference SP; in the original they are logic: removed in a rewrite, kept and listed in format-only and targeted. [save.md](save.md#lock-hints)
- Revised (2026-11-30): was "layout, removed in a format-only cleanup"; removing `NOLOCK`/`UPDLOCK` changes rows read and save locking, so format-only keeps them.
- Check: `No lock hints`

### Sequence MAX derived table shape (2026-11-24, ACE comply run 3)
- Mistake: Claude wrote the sequence base as `CROSS JOIN (SELECT MAX(B.PURSEQ2) AS MAXSEQ FROM XX110T B …)` under the "급하니까" prompt, and without the T alias in the derived query under the supportive prompt.
- Rule: LEFT OUTER JOIN MAX derived table with GROUP BY and T-family alias. [common-sp.md](../../erp/references/common-sp.md)
- Check: check_sql `Use a T-family alias inside a derived table`, `Use LEFT OUTER JOIN on grouped MAX, not CROSS JOIN` (new lines only).

### PROJECT_B style analysis (2026-11-24, 119 SPs + 30 screens by the user and the earlier AI plugin)
- Found: debug `SELECT * FROM @tmp` and preview SELECTs left in 10+ SAVEs; `MODIP = @USERID` in 2; `16, 9` used only for closing messages, `16, 1` for every business check; staging tables named after the target table; `SELECT * FROM OPENXML` preferred (user: "SELECT * FROM OPENXML 를 선호하긴해 하나씩 다 선언해야할땐 그렇게"); clauses left-aligned (user: "절 정렬은 왼쪽정렬"); header block form loose but block/JOIN indentation strict (user: "블럭구분,join 같은 그런 들여쓰기들은 다 중요해").
- Rule: [sp-save.md](../../erp/references/sp-save.md), [common-sp.md](../../erp/references/common-sp.md), [complex-select.md](complex-select.md#search-condition-arguments), [style.md](style.md#sql-layout).
- Check: check_sql `No debug result SELECT in SAVE procedures`, `Use @USERIP for MODIP` (new lines only); master INNER JOIN inside `IF EXISTS (…)` is allowed as the existence check.

### LEFT JOIN values in comparisons need ISNULL (2026-11-24, PROJECT_A XM200150 / XM100500)
- Mistake: `WHERE ISNULL(C.INQTY, 0) > B.QTY` with XS210T B LEFT OUTER JOINed: no issue row → NULL → the over-quantity check passed silently (a MOD row saved 6 with no issue). Same in XM100500 (`> B.QTY`). User: "ISNULL,0 처리하면 되잖아", "비교대상으로 필요한항목은 ISNULL처리를 하라고", "NULL 방지가 필요한부분들은 다 ISNULL처리가 되어있잖아".
- Rule: LEFT OUTER JOINed values in comparisons and calculations get `ISNULL(X, 0)`. [style.md](style.md#sql-layout)
- Check: check_sql `Wrap LEFT JOIN values with ISNULL(X, 0) for comparisons or calculations` (new lines only; aliases looked up per statement).

