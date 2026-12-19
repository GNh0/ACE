# SQL style

Rules for every SQL line you write; which existing lines change: [task types](../../work/SKILL.md#scope).

## Scope
- Copy a requested formula exactly. Filter rows or block a save only when the query needs it; never add caps, NULL replacements or other semantic substitutions. The NULL table applies to in-scope lines unless the user's formula specifies otherwise.
- Targeted: keep the supplied shape, joins, expressions; a rename changes only the name.
- Format-only: whole-SP layout, untouched parts too (one-line `INSERT INTO @T (A, B…)`, multi-column table-variable lines, lines over 120). Format-only keeps aliases. Moving a mode condition between WHERE and control flow (`WHERE @WORKTYPE IN`) is logic; keep and list it in format-only work.
- Rewrite, new SP: also remove lock hints and transaction code the caller does not need (`SET XACT_ABORT ON`, `THROW`); never keep a `[실패]` to preserve behaviour.
- Keep output columns (order, type, fields), literals, Korean text, comments, the meaning of required JOINs, `IF EXISTS`, business functions, constants. Comment-out keeps the body.
- Function/subquery → JOIN: check full key, NULLs, duplicates, aggregation unit, semantics; several result sets: period, filter, key, UNION, ratios.
- Code-to-key conversion: original codes straight to final keys, one UPDATE per table. One UPDATE asked: one complete `UPDATE … FROM` (`CROSS APPLY` if needed). Split scripts: [feature](../../work/references/feature.md).
- Value-changing UPDATEs, data fixes too, set `MODDT = GETDATE()`, `MODEMPNO`, `MODIP` (given or marked to fill in).
- For cleanup, compare 3–5 recent matching blocks by the user when available; match their line breaks, indentation and closing parentheses where the rules leave a choice. Follow the sibling's semicolon convention. Read generated SQL whole before applying.

## Rule table
`c` covers selected FROM/WHERE offsets, one-line JOIN/ON, recognized grid patterns and `NULLIF … IS NULL`; judge exact indentation, grouping, padding and other `NULLIF` uses yourself.

| Case | Write | Not | Enf |
| --- | --- | --- | --- |
| Case | UPPERCASE outside literals, comments, `[…]`, `"…"` | lower case | c |
| Clauses | FROM, WHERE, GROUP BY, ORDER BY in SELECT's column; AND/OR two in; ≤ 100 wide if possible, ≤ 120; spaces | `  FROM`; tabs | c |
| Blocks | matching BEGIN/END aligned, contents indented consistently | loose block indentation | |
| Lists | one SELECT column per line, leading comma; short GROUP/ORDER BY on one line; SET one per line; SELECT, SET, arguments, defaults in one order | trailing comma | c (SAVE: commas only) |
| Joins | JOIN 8 in from FROM; ON on the next line; plain JOIN: ON and its ANDs as in the layout example; derived JOIN: in the opening-parenthesis column | ON on the JOIN line | c |
| Outer joins | `LEFT OUTER JOIN`, `RIGHT OUTER JOIN`, `FULL OUTER JOIN` | without `OUTER` | c |
| AS | distinguish table aliases from output `AS` names; where unconstrained, the target's convention | | |
| Derived | parentheses in one column, inner lines one in; nesting, UNION follow each parenthesis; first table of `JOIN (SELECT` is `T`/`T1`/`TT` | `E`/`F` by name | c |
| Staging | one query: derived JOINs, `CROSS APPLY` (hierarchies: the existing table function), window functions; a derived table repeated per result set; table variables only for SAVE `OPENXML` staging (`@TMP<TABLE>`) or on request. The work staging-sibling exception does not authorize SELECT table variables or non-XML SAVE staging | CTE, `#temp`, table variable in a SELECT SP, intermediate tables in a SAVE | c |
| Schema, text | `FROM XX100T A`; `DBO.F_SPLIT_KEY(`; `'텍스트'`; `A.X + B.Y` | table `DBO.`; `N'…'` outside the `sp_executesql` statement and parameters; `CONCAT(` | c |
| Columns | named; `*` only from `OPENXML` (preferred) or table functions | `SELECT *` | c |
| Existence | [EXISTS → JOIN](select.md#exists--join); SAVE `IF EXISTS` stays: parenthesis in one column, inner SQL one in. If equivalence cannot be established, report the unresolved checker failure | `WHERE EXISTS`, `IN (SELECT`; claiming PASS; a result-changing JOIN | c |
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
Decide by what the join does here, never habit or today's data; a key with several rows: check the unit first. Default `LEFT OUTER JOIN`; INNER only per the rows below, never for masters, codes, details, history or sums. A LEFT OUTER JOIN's ON never drops rows; it only blanks the looked-up values. Other INNER JOINs and non-key ON filters are `?`.

| Case | Write | Not | Enf |
| --- | --- | --- | --- |
| Attaches names or values | LEFT OUTER, ON keys only (`A.ORGDIV = @ORGDIV` allowed); inactive masters still name | INNER; `USEYN` | |
| Code table | ON keys plus the fixed key and `USEYN` (`B.MAINCD = 'BA030'`, `AND F1.USEYN = 'Y'`); keep an existing code-table `USEYN` in ON; for a new lookup decide explicitly whether inactive codes may supply names (OPEN) | `USEYN` in WHERE | ? |
| Literal on an optional lookup (`C1.DWG = 'D'`) | in ON | in WHERE | ? |
| Filter deciding result rows (state, flag, date, quantity) | outer WHERE, aggregates compared there (`A.QTY > ISNULL(B.OUTQTY, 0)`) | long INNER ON; `HAVING` | ? |
| Excludes rows not to process (only items in use go to production) | `AND D.USEYN = 'Y'` in WHERE, even if all pass today | | |
| Exclusion (not yet processed) | full key and its filters in ON; `ISNULL(A1.<non-null key>, '') = ''` in WHERE | filters in WHERE | |
| Missing master stops the save (on request) | before the first write `IF EXISTS (… LEFT OUTER JOIN … WHERE ISNULL(B.KEY, '') = '') RAISERROR`; the checker allowing master INNER inside `IF EXISTS` is no permission to detect a missing master with INNER | INNER in the write or the check | |
| SAVE write from staging; rows the user called required | `INNER JOIN @TMP<TABLE> B` | | |
| Derived table whose matches define the result (latest revision, range overlap) | INNER only when existence of that match defines the result; document the missing-match behaviour (OPEN; [BOM](complex-select.md#bom-expansion), [allocation](save-stock.md#allocation-insert)) | | |

## NULL handling

| Case | Write | Not | Enf |
| --- | --- | --- | --- |
| Lines you did not write | keep (existing arithmetic is not wrapped unasked) | | |
| Optional (LEFT OUTER JOINed) numeric operand in a comparison or arithmetic, `+` and `-` included | `A.PURQTY + ISNULL(C.OUTQTY, 0) > ISNULL(B.QTY, 0)`; `SUM(ISNULL(B.QTY, 0) * ISNULL(B.UNP, 0))` | bare operand | c (`> < >= <= <> != * /` only) |
| Shown number from a LEFT OUTER JOIN, new SP | `ISNULL(B.AMT, 0)` unless the user wants NULL; text may stay NULL | | |
| Ratio | operands wrapped, denominator `NULLIF(…, 0)`; result NULL unless the user asks for 0 | | |
| `NULLIF` | output showing NULL for `''` (dates: `TRY_CONVERT(DATE, NULLIF(A.X, ''), 112) AS X`), denominators | in conditions | c (`IS NULL` only) |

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
Always in parentheses. Short: one line. Long: WHEN/ELSE/END one column after CASE. CASE expression fragment only; audit assignments and business-condition comment omitted:
```sql
UPDATE A
SET A.PLANTIME = (CASE WHEN A.QTY = 0 THEN A.PLANTIME
                       ELSE ROUND(A.PLANTIME / A.QTY, 0) * @PLANQTY
                  END)
FROM DOC_HEADER A
```

## INSERT grid
Columns and values match in order, line groups and start column; each cell padded to the longer of the two. A long value (30+ characters) ends its line and the column list breaks there too ([example](save-stock.md#allocation-insert)). Never a long value mid-line pushing cells apart, alone on a line (one-cell `, SEQ` line) or over two lines. When an expression cannot fit 120 characters, shorten it in the derived source and insert its named result (staging `SEQ INT IDENTITY(1, 1)`). Keep an existing `SEQ IDENTITY`. Close gaps a long value widened; with multi-line values or comments check each cell's start column in the final text.

## Condition comments
- Quantity and state comparisons, checks, key selection conditions: a one-line business comment directly above, same indentation, term order and operator, naming each quantity (example above); never at line end. Base columns: name their table; screen output columns keep their FieldName.
- Check block: pass condition (`<=`) above the block, error condition (`>`) above the deciding line. None on plain key conditions; a multi-statement SAVE gets one per major step. Update a comment when you change its condition.

## Aliases
Rewrite or new SP only; first write `alias | table | business role | link key`. Main target `A`; same business as a lettered table (its detail, a standard/setting/approval helper, a derived split of the same source) → that letter plus a number, even before its base; new business → next letter by appearance. Never reorder JOINs. Example: plan `A`, its standard time `A1`, order header `B`, code `C`, order detail `B1`, totals split by flag `D`/`D1`. Judge from table descriptions, link keys, used columns; thin evidence → the sibling's aliases; none → keep the original, `미확인` with why. Do not ask; list original → new with basis.
