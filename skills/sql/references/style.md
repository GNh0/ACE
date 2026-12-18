# SQL style

Rules for every SQL line you write; which existing lines change: [task types](../../work/SKILL.md#scope).

## Scope
- Use the user's formulas, conditions and the sibling's way exactly as given; filter rows or block a save only when the query's job needs it; show worrying rows, never add caps or NULL replacements.
- Targeted: keep the supplied shape, joins, expressions; a rename changes only the name. List other violations under `범위 밖 위반` without asking.
- Format-only: whole-SP layout, untouched parts too (one-line `INSERT INTO @T (A, B…)`, multi-column table-variable lines, `WHERE @WORKTYPE IN` in `EXISTS`, lines over 120); aliases, joins, lock hints, transaction code stay, logic lines listed.
- Rewrite, new SP: rules beat the original (master INNER → LEFT OUTER, fallback → one source, `FORMAT` → `CONVERT`, HAVING/ON filters → WHERE, `IS NULL` → ISNULL, name functions → JOIN; lock hints and unneeded transaction code incl. `SET XACT_ABORT ON`, `THROW` go). List rows or values that can differ at the top; never keep a `[실패]` for behaviour.
- Keep output columns (order, type, fields), literals, Korean text, comments, the meaning of required JOINs, `IF EXISTS`, business functions, constants. Comment-out keeps the body.
- Function/subquery → JOIN: check full key, NULLs, duplicates, aggregation unit, semantics; several result sets: period, filter, key, UNION, ratios.
- Code-to-key conversion: original codes straight to final keys, one UPDATE per table. One UPDATE asked: one complete `UPDATE … FROM` (`CROSS APPLY` if needed). Split scripts: [feature](../../work/references/feature.md).
- Value-changing UPDATEs, data fixes too, set `MODDT = GETDATE()`, `MODEMPNO`, `MODIP` (given or marked to fill in).
- Where rules leave a choice, match the block in 3–5 recent SPs by the user; `;` as the sibling. Read generated SQL whole before applying.

## Rule table

| Case | Write | Not | Enf |
| --- | --- | --- | --- |
| Case | UPPERCASE outside literals, comments, `[…]`, `"…"` | lower case | c |
| Clauses | FROM, WHERE, GROUP BY, ORDER BY in SELECT's column; AND/OR two in; ≤ 100 wide if possible, ≤ 120; spaces | `  FROM`; tabs | c |
| Lists | one SELECT column per line, leading comma; short GROUP/ORDER BY on one line; SET one per line; SELECT, SET, arguments, defaults in one order | trailing comma | c (SAVE: commas only) |
| Joins | `LEFT OUTER JOIN` 8 in from FROM; ON, ANDs on next lines under JOIN's I; aliases without AS, output names with AS | `LEFT JOIN`; ON on the JOIN line | c |
| Derived | parentheses in one column, inner lines one in, its ON/AND in that column; nesting, UNION follow each parenthesis; first table of `JOIN (SELECT` is `T`/`T1`/`TT` | `E`/`F` by name | c |
| Staging | one query: derived JOINs, `CROSS APPLY` (hierarchies: the existing table function), window functions; a derived table repeated per result set; table variables only for SAVE `OPENXML` staging (`@TMP<TABLE>`) or on request | CTE, `#temp`, table variable in a SELECT SP, intermediate tables in a SAVE | c |
| Schema, text | `FROM XX100T A`; `DBO.F_SPLIT_KEY(`; `'텍스트'`; `A.X + B.Y` | table `DBO.`; `N'…'` outside the `sp_executesql` statement and parameters; `CONCAT(` | c |
| Columns | named; `*` only from `OPENXML` (preferred) or table functions | `SELECT *` | c |
| Existence | [EXISTS → JOIN](select.md#exists--join); SAVE `IF EXISTS` stays: parenthesis in one column, inner SQL one in | `WHERE EXISTS`, `IN (SELECT` | c |
| CASE | `ELSE ''`, `ELSE 0` or the current value | no ELSE | c |
| Empty test | `ISNULL(A.X, '') <> ''`, `ISNULL(@X, '') = ''`, not found `ISNULL(B.KEY, '') = ''`; numbers `ISNULL(X, 0) = 0` if 0 is invalid, else test a string key | `IS [NOT] NULL` | c |
| One source | the value from its one table; SAVE: the staging value | `ISNULL(B.X, A.X)`, `COALESCE` | c |
| Lock hints | none, none copied; only if the user asks in this task | `NOLOCK`, `UPDLOCK`… | c |
| Modes | `IF @WORKTYPE` branches | `WHERE @WORKTYPE IN` | c |
| Grids | [INSERT grid](#insert-grid); one column per line in table variables and `OPENXML WITH` | one-line lists | c |
| Quantities | aggregates named by kind: `OUTQTY` issue, `INQTY` receipt, `PRODQTY`, `PURQTY` | `SUM(T.QTY) AS QTY`; `QTY` twice in a comparison | c |
| Masters | LEFT OUTER JOIN to profile `master_table_regex`/`master_tables` (`MS0xxT`) | INNER outside `IF EXISTS` | c (profile) |
| To text | `CONVERT(VARCHAR(n), x[, style])`; `FORMAT` only for fixed display (leading digits, separators, mask) | other `FORMAT` | ? |
| CONVERT, BETWEEN | convert once; BETWEEN's AND inside its expression | into the value's own type | |

## Joins
Decide by what the join does here, never habit or today's data; a key with several rows: check the unit first. A LEFT OUTER JOIN's ON never drops rows. Other INNER JOINs and non-key ON filters are `?`.

| The join | Write | Not |
| --- | --- | --- |
| Attaches names or values | LEFT OUTER, ON keys only (`A.ORGDIV = @ORGDIV` allowed); inactive masters still name | INNER; `USEYN` |
| Code table | ON keys plus `B.MAINCD = 'BA030'`; `AND F1.USEYN = 'Y'` in ON only if the sibling's code joins have it | `USEYN` in WHERE |
| Literal on an optional lookup (`C1.DWG = 'D'`) | in ON | in WHERE |
| Filter deciding result rows (state, flag, date, quantity) | outer WHERE, aggregates compared there (`A.QTY > ISNULL(B.OUTQTY, 0)`) | long INNER ON; `HAVING` |
| Excludes rows not to process (only items in use go to production) | `AND D.USEYN = 'Y'` in WHERE, even if all pass today | |
| Exclusion (not yet processed) | full key and its filters in ON; `ISNULL(A1.<non-null key>, '') = ''` in WHERE | filters in WHERE |
| Missing master stops the save (on request) | before the first write `IF EXISTS (… LEFT OUTER JOIN … WHERE ISNULL(B.KEY, '') = '') RAISERROR` (master INNER inside `IF EXISTS` passes) | INNER in the write |
| SAVE write from staging; rows the user called required | INNER JOIN (`@TMP<TABLE> B`) | |
| Derived table whose matches define the result (latest revision, range overlap) | INNER JOIN ([BOM](complex-select.md#bom-expansion), [allocation](save-stock.md#allocation-insert)) | |

## NULL handling

| Context | Write | Enf |
| --- | --- | --- |
| Lines you did not write | keep | |
| LEFT OUTER JOINed value compared or in `* /` | `A.PURQTY + ISNULL(C.OUTQTY, 0) > ISNULL(B.QTY, 0)`; `SUM(ISNULL(B.QTY, 0) * ISNULL(B.UNP, 0))` | c |
| Shown number from a LEFT OUTER JOIN, new SP | `ISNULL(B.AMT, 0)` unless the user wants NULL; text may stay NULL | |
| Ratio | operands wrapped, denominator `NULLIF(…, 0)`; result NULL unless the user asks for 0 | |
| `NULLIF` | output showing NULL for `''` (dates: `TRY_CONVERT(DATE, NULLIF(A.X, ''), 112) AS X`), denominators; never conditions | c |

## Layout example
```sql
SELECT A.ORDNUM
     , B.ITEMNM
     , (CASE WHEN A.QTY > ISNULL(C.OUTQTY, 0) THEN 'N' ELSE 'Y' END) AS ENDYN
FROM XX100T A
        LEFT OUTER JOIN MS030T B
                     ON A.ITEMCD = B.ITEMCD
        LEFT OUTER JOIN (
                         SELECT T.ORDNUM
                              , SUM(T.QTY) AS OUTQTY
                         FROM XX110T T
                         GROUP BY T.ORDNUM
                        ) C
                        ON A.ORDNUM = C.ORDNUM
WHERE A.ORGDIV = @ORGDIV
  -- 주문수량 > 누적출고수량
  AND A.QTY > ISNULL(C.OUTQTY, 0)
```

## CASE
Always in parentheses. Short: one line. Long: WHEN/ELSE/END one column after CASE:
```sql
UPDATE A
SET A.PLANTIME = (CASE WHEN A.QTY = 0 THEN A.PLANTIME
                       ELSE ROUND(A.PLANTIME / A.QTY, 0) * @PLANQTY
                  END)
FROM DOC_HEADER A
```

## INSERT grid
Columns and values match in order, line groups and start column; each cell padded to the longer of the two. A long value (30+ characters) ends its line and the column list breaks there too ([example](save-stock.md#allocation-insert)). Never a long value mid-line pushing cells apart, alone on a line (one-cell `, SEQ` line) or over two lines; over 120 shorten it (staging `SEQ INT IDENTITY(1, 1)`). Keep an existing `SEQ IDENTITY`. Close gaps a long value widened; with multi-line values or comments check each cell's start column in the final text.

## Condition comments
- Quantity and state comparisons, checks, key selection conditions: a one-line business comment directly above, same indentation, term order and operator, naming each quantity (example above); never at line end. Base columns: name their table; screen output columns keep their FieldName.
- Check block: pass condition (`<=`) above the block, error condition (`>`) above the deciding line. None on plain key conditions; a multi-statement SAVE gets one per major step. Keep existing comments; update one when you change its condition.

## Aliases
Rewrite or new SP only; first write `alias | table | business role | link key`. Main target `A`; same business as a lettered table (its detail, a standard/setting/approval helper, a derived split of the same source) → that letter plus a number, even before its base; new business → next letter by appearance. Never reorder JOINs. Example: plan `A`, its standard time `A1`, order header `B`, code `C`, order detail `B1`, totals split by flag `D`/`D1`. Judge from table descriptions, link keys, used columns; thin evidence → the sibling's aliases; none → keep the original, `미확인` with why. Do not ask; list original → new with basis.
