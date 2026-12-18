# SQL layout

INSERT grid and condition comments: [style-insert.md](style-insert.md).

## SQL precedence

After explicit user instructions, apply the user's SQL layout below to the lines in scope even when a sibling uses older formatting. Take the same-role target sibling's structure and approach (keys, calls, helpers, naming) over ACE examples; use the [task-type table](../../work/SKILL.md#scope) to decide which lines and logic may change.

For a cleanup, inspect the same block in three to five recent SPs by the user when available. Match line breaks, indentation and closing parentheses where the layout rules leave a choice. Read generated SQL in full before applying it.

## Supplied SQL

In a targeted edit, keep the supplied query shape, joins and expressions. For an alias change, change only the alias. When asked to match a formula, copy it exactly; show data differences or risks instead of adding caps or NULL replacements. For a code-to-key conversion, map original codes directly to final keys in one update per table, without intermediate rewrites. For split scripts see [scope](../../work/references/feature.md#scope-of-a-change).

## SQL layout

Lines marked (checked) are verified by `check_sql.py`.

```sql
SELECT A.ORDNUM
     , A.ITEMCD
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
  -- LOT가 있는 주문만
  AND ISNULL(A.LOTNUM, '') <> ''
```

- Choose aliases by [alias role](style-alias.md#alias-roles). (checked) Inside derived queries use the T family: the first table of a `JOIN (SELECT …)` gets `T`/`T1`/`TT` (`FROM XX110T T`). Do not pick E/F from the table name or MAINCD alone. A format-only object ("서식만") keeps the original aliases; when the alias role is unclear, follow the target sibling's aliasing ([alias role](style-alias.md#alias-roles)).
- (checked) Everything outside literals and comments is **UPPERCASE**: keywords, functions, tables, columns, aliases, output column names (after `AS`), user functions, procedures, variables (e.g. `DBO.F_CODE_NAME`). A case change of an output column or object name is no reason to keep the original spelling. Only string literals, comments and identifiers in `[...]`/`"..."` keep their text.
- (checked) FROM, WHERE, GROUP BY, ORDER BY start in the same column as SELECT (left-aligned). AND/OR in WHERE are indented two spaces. No right alignment to keyword ends (`  FROM`, ` WHERE`, `   AND`), even if the existing SP has it.
- (checked) Aim for ≤100 characters, never over 120. (checked) One SELECT column per line with a leading comma (INSERT…SELECT grids follow [style-insert.md](style-insert.md#insert-column-grid)); short simple GROUP BY/ORDER BY items on one line.
- JOIN is indented 8 spaces from FROM. (checked) LEFT/RIGHT/FULL JOIN always has `OUTER`.
- Default join is `LEFT OUTER JOIN`. Use `INNER JOIN` only (a) to join the XML staging table / `@` table variable in a SAVE write (`UPDATE A … FROM XX110T A INNER JOIN @TMPXX110T B`), or (b) when the user said the related rows are required. Not for masters, codes, details, history or sums. User SPs: 108 LEFT vs 13 INNER, and 11 of the 13 INNER join `@TMP…`/derived staging.
- (checked) Master/lookup tables (the local profile's `master_table_regex` / `master_tables`; example profile: `MS020T` customers, `MS030T` items, other `MS0xxT`) are never INNER JOINed, in SELECTs and in SAVE `INSERT … SELECT`. An INNER JOIN silently drops the row when the master row is missing. User SPs: 42 LEFT vs 1 INNER join to `MS0xxT`.
- Decide every master join by what it does in this query, not by habit and not by today's data. Three cases, one form each:

  | What the join does | Form |
  | --- | --- |
  | Attaches names/values only (lists, history, totals of existing records) | `LEFT OUTER JOIN … ON` keys only; no `USEYN`. An inactive master can still supply its name. |
  | Excludes rows that must not be processed (only items in use may go into production, only active customers for a new order) | `LEFT OUTER JOIN … ON` keys, the condition in WHERE (`WHERE … AND D.USEYN = 'Y'`); keep it even if every row passes today |
  | Stops the save when the master row is missing (only when the user asks) | Before the first write: `IF EXISTS (… LEFT OUTER JOIN … WHERE ISNULL(B.KEY, '') = '') RAISERROR` |

  In a `LEFT OUTER JOIN` a condition in ON never removes rows; it only blanks the looked-up values. Code tables keep their fixed key and `USEYN` in ON (next item).
- Joins: ON holds only the join keys (plus a fixed code-table key such as `B.MAINCD = 'BA030'`). Filters that decide which rows the result has — states, flags, dates, quantity comparisons, i.e. what an INNER JOIN's ON list was doing — go in the outer WHERE. A filter on an optional lookup that must keep the outer row stays in ON: the code-table `USEYN = 'Y'` (`ON F1.MAINCD = 'SA050' AND A.X = F1.SUBCD AND F1.USEYN = 'Y'`, 48 uses in PROJECT_B) and fixed literals on a LEFT OUTER JOINed lookup (`AND C1.DWG = 'D'`); moving them to WHERE drops rows. The company key `A.ORGDIV = @ORGDIV` may sit in ON with the other keys. Prefer `LEFT OUTER JOIN` + outer WHERE over an INNER JOIN with a long ON list or a derived table filtered by `HAVING`; compare aggregates in WHERE (`A.QTY > ISNULL(B.OUTQTY, 0)`). This is the user's current style. Exception: an exclusion join (`LEFT OUTER JOIN … WHERE ISNULL(B.KEY, '') = ''`) keeps the joined table's filters in ON — moving them to WHERE changes the result.
- (checked) Never use a CTE (`WITH … AS`) or a `#temp` table. (checked) A SELECT SP uses no table variable either: write one query with derived-table JOINs, `CROSS APPLY` and window functions (`AVG(…) OVER (PARTITION BY …)`); repeat a derived table when two result sets need it. Table variables are only for SAVE staging from `OPENXML` (`@TMP<TABLE>`). Hierarchies: `CROSS APPLY` the existing table function ([complex-select.md](complex-select.md#bom-expansion--reverse-expansion)).
- Do not wrap CONVERT twice in the same NUMERIC/DECIMAL type.
- From the user's own SPs (six PROJECT_B reference SPs, 2026-11-20: `DBO.` on 3 of 141 tables, `CONCAT(` 0, `N'` 0): (checked) no `DBO.` schema prefix on tables in FROM/JOIN and on INSERT/UPDATE targets (keep it on function calls such as `DBO.F_SPLIT_KEY(`, `DBO.F_FIND_USERNM(`); (checked) concatenate with `+`, not `CONCAT(`; (checked) no `N'…'` literals except the statement passed to `sp_executesql`. Lines already in the original (`--original`) show as `[확인]`.
- (checked) No `SELECT *`, except from `OPENXML` or a table function.
- (checked) Leading commas. Keep the order of SELECT list, UPDATE SET, SP arguments and defaults aligned. Distinguish alias AS from output column AS.
- (checked) ON goes on the line after JOIN. ON of a plain JOIN and its ANDs align with the I of JOIN. Derived FROM/JOIN: opening and closing parentheses align, inner clauses one more space. ON/AND/OR of a derived JOIN sit in the opening-parenthesis column. Nesting and UNION follow each parenthesis.
- EXISTS: parenthesis in the same column, inner SQL on the next line one more space. CASE follows [CASE](#case). BETWEEN's AND stays inside its expression.
- (checked) INSERT columns and values form a grid: [style-insert.md](style-insert.md#insert-column-grid). UPDATE SET is a vertical list.
- <a id="null-handling"></a>Lines you do not write keep their NULL handling (an existing SP's arithmetic is not wrapped unasked). Lines you write: LEFT OUTER JOINed values in a comparison or calculation get `ISNULL(X, 0)` (the checked rule below). In a new SP, numbers from a LEFT OUTER JOIN that the screen shows (totals, quantities, amounts) are written `ISNULL(B.AMT, 0)` by default (the screen expects 0, not NULL; the user asks when a column should stay NULL); this is a default, not a column fallback.
- (checked) Every `CASE` has an `ELSE` (`ELSE ''`, `ELSE 0`, or the current value); a CASE without ELSE silently yields NULL. User SPs: 24 of 26 CASEs have ELSE.
- Number/date to text: `CONVERT(VARCHAR(n), x[, style])` first (faster). `FORMAT` only when the output needs a fixed display format: fixed leading digits, thousands separators, a specific mask.
- (checked) Never fall back to another column with `ISNULL`/`COALESCE` (`ISNULL(B.INVUNIT, A.INVUNIT)`, `ISNULL(A.CT, ISNULL(B.CYCLETIME, …))`). Decide the one correct source table for the value and select it from there; in a SAVE, use the value from the XML staging table as it is.
- (checked) A value from a LEFT OUTER JOINed table that takes part in a comparison (`>`, `<`, `>=`, `<=`, `<>`) or a calculation (`*`, `/`, sums of products) is wrapped in `ISNULL(X, 0)`: `WHERE A.PURQTY + ISNULL(C.OUTQTY, 0) > ISNULL(B.QTY, 0)`; a header total from detail rows `SUM(ISNULL(B.QTY, 0) * ISNULL(B.UNP, 0))`. Without it a missing row makes the comparison unknown and the check passes silently. Display-only text columns (names, remarks) may stay NULL. User SPs: 138 wrapped vs 25 bare (old or AI-written).
- (checked) Null/empty checks in conditions use `ISNULL(A.LOTNUM, '') <> ''` (has a value) and `ISNULL(@LOTNUM, '') = ''` (empty); numbers `ISNULL(X, 0) = 0` / `<> 0` when 0 is not a valid value (otherwise test a string key of the same row). This includes "row found / not found" after a LEFT OUTER JOIN (`ISNULL(B.ITEMCD, '') = ''`) and variables (`IF ISNULL(@X, '') <> ''`). Avoid `IS NULL` / `IS NOT NULL` and `NULLIF(…) IS (NOT) NULL` — the user's SPs use the ISNULL form 25 times and IS (NOT) NULL 4 times. `NULLIF` is only for output columns that should show NULL instead of an empty string.
- Keep output column order/type/fields, literals, Korean text and existing comments; a format-only object also keeps JOIN kind/order/conditions and lock hints. A comment-out request keeps the original text. Keep the real meaning of required JOINs, IF EXISTS, business functions and constants.
- <a id="style-rules-win"></a>Which original lines change follows the [task-type table](../../work/SKILL.md#scope). In a rewrite ("정리해줘", "우리 스타일로", "다시 짜줘") and every new SP the style rules win over the original's habits: master INNER JOIN → LEFT OUTER JOIN, column fallback → its one source, `FORMAT` → `CONVERT`, `HAVING`/ON filters → outer WHERE, `IS NULL` → ISNULL form, name functions → JOIN, lock hints → none are intended changes; make them and list at the top which rows or values can now differ. Never keep a checker `[실패]` there to "preserve behavior". A format-only object gets layout over the whole SP (dropping table `DBO.` included) and keeps lock hints, which are logic; it lists the logic lines. A targeted change applies every rule to the lines it writes and lists the rest under `범위 밖 위반`, without asking about each.
- Borderline items are logic: lock hints (`NOLOCK` changes the rows read, `UPDLOCK`/`HOLDLOCK` the locking of concurrent saves), `CONCAT(` → `+` when an argument can be NULL or is not text (`+` yields NULL or converts), removing `N'` from a literal with non-ASCII text, adding `ELSE` with a value other than NULL, adding `ISNULL`, EXISTS/IN → JOIN, CTE/`#temp`/table variable → derived tables.
- When converting to JOIN check full key, NULL, duplicates, aggregation unit, the function's original and run semantics. For several result sets match period, filter, aggregation key, UNION and ratios.
- A request for one UPDATE completes that UPDATE FROM/CROSS APPLY. DB changes: run only per the [DB modes](../../work/references/db-modes.md); confirm the given connection/DB/key, transaction, and changed/excluded rows. Staging tables only when the user asks or a same-role sibling uses one for the same job.

## Formatting untouched parts

Which parts follow the layout is the [task-type table](../../work/SKILL.md#scope): targeted formats the lines it writes and lists the rest; format-only and rewrite bring the whole SP to this layout. There, do not leave the original's one-line `INSERT INTO @T (A, B, C…)` lists, table variables with several columns per line, `WHERE @WORKTYPE IN (…)` inside `EXISTS`, or lines over 120 characters. A rewrite also removes lock hints and transaction code the caller does not need (`SET XACT_ABORT ON` and `THROW` count, [transactions](../../erp/references/save-call.md#transactions)); format-only keeps both (logic) and lists them. Before finishing, run the SKILL.md check on the whole SP.

## Derived JOIN and UNION examples

The closing parenthesis, ON and AND of a derived JOIN are in the opening-parenthesis column. The real parenthesis position is the reference.

```sql
SELECT A.ORDERNO
     , B.QTY
FROM ORDERS A
        LEFT OUTER JOIN (
                         SELECT T.ORDERNO
                              , SUM(T.QTY) AS QTY
                         FROM WORK_LOG T
                         GROUP BY T.ORDERNO
                        ) B
                        ON A.ORDERNO = B.ORDERNO
                        AND A.QTY = B.QTY
```

```sql
    SELECT A.PERIOD
         , A.QTY
    FROM (
          SELECT T.PERIOD
               , SUM(T.QTY) AS QTY
          FROM (
                SELECT T.PERIOD
                     , T.QTY
                FROM HISTORY T

                UNION ALL

                SELECT T.PERIOD
                     , T.QTY
                FROM ORDERS T
               ) T
          GROUP BY T.PERIOD
         ) A
    ORDER BY A.PERIOD
```

## CASE

Short: one line. Long: align WHEN/ELSE/END one column after CASE. Wrap the whole CASE in parentheses.

```sql
UPDATE A
SET A.PLANTIME = (CASE WHEN A.QTY = 0 THEN A.PLANTIME
                       ELSE ROUND(A.PLANTIME / A.QTY, 0) * B.PLANQTY
                  END)
  , A.QTY = B.PLANQTY
FROM DOC_HEADER A
        INNER JOIN @TMP_DETAIL B
                ON A.DOCNUM = B.DOCNUM
WHERE A.ORGDIV = @ORGDIV
```

```sql
SELECT B.ITEMNM + (CASE WHEN ISNULL(B.SPEC, '') = '' THEN '' ELSE ' ' + B.SPEC END) AS ITEMNM
```
