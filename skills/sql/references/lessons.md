# SQL lessons

Matching entries override rules, except what to change per task type: that is always the [task-type table](../../work/SKILL.md#scope), and entries below are written to agree with it. Format: [compound.md](../../work/references/compound.md). (c) = enforced by `check_sql.py`, body in [lessons-checked.md](lessons-checked.md).

---

## Layout

### Read matching blocks before formatting (2026-12-14)
- Mistake: A cleanup invented new line breaks and generated a truncated branch.
- Rule: Compare recent matching blocks by the user and read the entire generated result. [style.md](style.md#sql-precedence)

- (c) [All identifiers uppercase (v3.6.3)](lessons-checked.md#all-identifiers-uppercase-v363)
- (c) [Long INSERT values go at the line end (v3.6.8)](lessons-checked.md#long-insert-values-go-at-the-line-end-v368)
- (c) [Clauses are left-aligned (2026-11-20)](lessons-checked.md#clauses-are-left-aligned-2026-11-20)
- (c) [Do not break the INSERT grid into one-cell lines (2026-11-20, PROJECT_A XM100500)](lessons-checked.md#do-not-break-the-insert-grid-into-one-cell-lines-2026-11-20-project_a-xm100500)

### Aliases by business role (v3.6.2)
- Mistake: chose aliases by JOIN order or the table name's first letter.
- Rule: same-business tables take the base letter plus a number; only a new business takes the next letter. [style-alias.md](style-alias.md#alias-roles)

### Key conditions get a business comment (2026-11-20)
- Mistake: wrote quantity/exclusion conditions without a comment, or with a comment that just repeated column names.
- Rule: comment directly above in business terms with the same operator, and name derived aggregates `OUTQTY`/`INQTY`. [style-insert.md](style-insert.md#condition-comments)

### Also format the untouched original parts (2026-11-20, three-model test)
- Mistake: all three models kept the original's one-line `INSERT INTO @T (…)`, multi-column table variable lines, 120+ lines and `SET XACT_ABORT ON`.
- Rule: in format-only or rewrite bring the whole SP to the layout; in targeted format only the lines you write and list the rest. [style.md](style.md#formatting-untouched-parts)
- Revised (2026-11-25): the user limited a fix to one link ("다른거 수정없이 지금은 환산 연결 그거만 건드려 … sp 다른부분은 건드리지마"), so the whole-SP rule no longer applies to a named fix.

## SELECT

- (c) [No CTE, no #temp tables (2026-11-20, PROJECT_A XQ500100)](lessons-checked.md#no-cte-no-temp-tables-2026-11-20-project_a-xq500100)
- (c) [Banning one pattern made the model swap to another (2026-11-20, PROJECT_A XQ500100)](lessons-checked.md#banning-one-pattern-made-the-model-swap-to-another-2026-11-20-project_a-xq500100)
- (c) [EXISTS/IN subquery → JOIN (v3.6.4)](lessons-checked.md#existsin-subquery--join-v364)
- (c) [No table variables in a SELECT SP (2026-11-27)](lessons-checked.md#no-table-variables-in-a-select-sp-2026-11-27)
- (c) [DBO. on write targets, N'…', CONCAT( (2026-11-24)](lessons-checked.md#dbo-on-write-targets-n-concat-2026-11-24)

## SAVE structure

- (c) [No lock hints (repeated since before 2026-11-20)](lessons-checked.md#no-lock-hints-repeated-since-before-2026-11-20)
- (c) [Sequence MAX derived table shape (2026-11-24, ACE comply run 3)](lessons-checked.md#sequence-max-derived-table-shape-2026-11-24-ace-comply-run-3)
- (c) [PROJECT_B style analysis (2026-11-24, 119 SPs + 30 screens by the user and the earlier AI plugin)](lessons-checked.md#project_b-style-analysis-2026-11-24-119-sps--30-screens-by-the-user-and-the-earlier-ai-plugin)
- (c) [LEFT JOIN values in comparisons need ISNULL (2026-11-24, PROJECT_A XM200150 / XM100500)](lessons-checked.md#left-join-values-in-comparisons-need-isnull-2026-11-24-project_a-xm200150--xm100500)

### Fix SAVE fixed-rule violations even in the original (v3.6.5)
- Mistake: kept count variables, several COMMITs and early RETURNs because the original had them.
- Rule: lines you write follow the fixed rules; original lines are fixed in a new SAVE or rewrite and listed in targeted or format-only. [save.md](save.md#save-fixed-rules)
- Revised (2026-11-30): was "when changing SAVE logic apply the fixed rules", which contradicted a targeted change limited to one link (2026-11-25); now follows the task-type table.

### Minimize @variables (v3.6.6)
- Mistake: created assign-once-read-once variables and variables copying header values.
- Rule: write the expression in place or JOIN the table variable / target rows. [save.md](save.md#save-fixed-rules)

### Set-based allocation (v3.6.7)
- Mistake: allocated row by row with WHILE/cursor/`SELECT TOP 1 @var` and copied the code into NEW and EDIT.
- Rule: one INSERT with a running-range JOIN; shared processing once. [save-stock.md](save-stock.md#allocation-insert)

### Same row unit for SELECT and SAVE (2026-11-20, PROJECT_A XM100500)
- Mistake: the save merged rows with `GROUP BY` but DETAIL returned child rows with the merged amount; re-saves multiplied it.
- Rule: check that one saved detail row and one DETAIL row are the same unit. [save-edit.md](save-edit.md#same-row-unit-for-select-and-save)

### EDIT works by row state (2026-11-20, PROJECT_A XM100500)
- Mistake: EDIT deleted and re-inserted all details, overwriting registrant/date and renumbering.
- Rule: split by `GBN`: DEL deletes, only MOD updates, only NEW inserts, number only when NEW rows exist. [save-edit.md](save-edit.md#row-states-in-edit)

### MOD rows also UPDATE the paired table (2026-11-20, three-model test)
- Mistake: updated `MOD` details but deleted/re-inserted their paired issue rows, renumbering them.
- Rule: `MOD` rows are UPDATEd in every target table. [save-edit.md](save-edit.md#row-states-in-edit)

### No unrequested validation (2026-11-20, three-model test)
- Mistake: added "duplicate selection" / "unregistered item" checks to keep sequence pairs or JOINs safe.
- Rule: make it work without new checks; propose needed ones in the answer. [save.md](save.md#unrequested-validation)

## Way of working

### Keep the expression behind a renamed column (2026-12-14)
- Mistake: An alias change also rewrote a formula and supplied an unrequested NULL default.
- Rule: Preserve the supplied expression and query shape in a targeted rename. [style.md](style.md#supplied-sql)

### Verify replacement boundaries (2026-12-14)
- Mistake: A line-ending mismatch and a separate header batch changed the stored definition.
- Rule: Save and recheck the baseline, replacement boundaries and header before applying. [verify.md](verify.md#before-replacing-a-procedure)

### Verify each approved application (2026-12-14)
- Mistake: A change stopped at test or was reported live while its batch was still running.
- Rule: Complete the authorized rollout and verify each stored definition before reporting it applied. [verify-report.md](verify-report.md#applied-check-hash)

### Do not hide cases that change behavior (2026-11-20, three complex-SP test)
- Mistake: a set-based rewrite changed results for "delete then re-add" and "same key twice"; noted low in the report, change made anyway.
- Rule: in targeted or format-only make no change whose results can differ beyond the instruction; in a rewrite the differences are allowed and go at the top of the answer, never low in the report. [work SKILL.md](../../work/SKILL.md#scope)
- Revised (2026-11-30): was "if results can differ, do not make the change", which contradicted the rewrite rule below; now follows the task-type table.

### Filters in WHERE, not in INNER JOIN ON or HAVING (2026-11-24)
- Mistake: results used INNER JOIN with long ON condition lists and derived tables filtered by HAVING (partly because select.md prescribed INNER JOIN for EXISTS conversion); user: "INNER JOIN으로해서 안에 조건을 HAVING이나 아니면 JOIN에 AND 를 엄청 나열하는거같은데 … LEFT OUTER JOIN에 밖의 WHERE 절에 조건을 쓰는걸 더 선호".
- Rule: LEFT OUTER JOIN on join keys; filters and aggregate comparisons in the outer WHERE. [style.md](style.md#sql-layout)

### Empty checks: ISNULL(X, '') <> '', not NULLIF IS NOT NULL (2026-11-24)
- Mistake: conditions like `AND NULLIF(A.LOTNUM, '') IS NOT NULL`; user: "조회할때 빈값을 표시할땐 NULLIF 를 쓰지만 조건같은곳에 쓸땐 ISNULL(A.LOTNUM, '') <> '' 이런방식을 더 선호함".
- Rule: conditions use `ISNULL(X, '') <> ''` / `= ''`; NULLIF only for displayed columns. [style.md](style.md#sql-layout)
- Follow-up (same day): user: "IS NULL, IS NOT NULL 자체를 그렇게 선호하는편이 아니거든? 웬만하면 잘 안쓰는편이야" — the ISNULL form also replaces `IS (NOT) NULL`, including LEFT JOIN found/not-found tests.

### No column fallback with ISNULL (2026-11-24)
- Mistake: SELECTs like `ISNULL(B.INVUNIT, A.INVUNIT)` (also in Codex logs: "ISNULL(B.INVUNIT, A.INVUNIT)이딴식으로 하지말랬지"); user: "ISNULL로 다른컬럼 대체하는형태 별로 안좋아하고 … SELECT 문쓸때".
- Rule: one correct source per value; no ISNULL/COALESCE fallback to another column. [style.md](style.md#sql-layout)

### CONVERT before FORMAT (2026-11-24)
- Mistake: `FORMAT(x, '##0')` in key expressions where `CONVERT` was used elsewhere in the same SP (PROJECT_A `sp_XS100100_SELECT`); user: "convert가 속도가 더 빠른걸로알고있고 format형태는 앞에 고정적으로 몇자리 표현되거나 보여야할 포맷이 지정된 형태가 아닐경우는 Convert 우선사용".
- Rule: `CONVERT` by default; `FORMAT` only for fixed display formats. [style.md](style.md#sql-layout)

### Master tables: LEFT OUTER JOIN, existence only via IF EXISTS (2026-11-24, PROJECT_A XM100500)
- Mistake: SPs joined `MS020T`/`MS030T` with INNER JOIN (rows silently dropped when the master row is missing); user: "내가 품목이나 업체가 없으면 처리안되게 해달라고한적도 없는데 전부 INNER JOIN으로 처리됐거든? … 쟤네가 있어야하면 IF EXISTS 로 예외처리가 되게 해달라고 하는거지 저렇게 INNER JOIN을 걸필요가 없어".
- Rule: master tables LEFT OUTER JOIN; a required master row is an explicit IF EXISTS check, only when asked. [style.md](style.md#sql-layout)
- Follow-up (same day): "그 두개뿐만 아니라 INNER JOIN을 왜이렇게 쓰는지 잘 모르겠거든 필수테이블 연결아닌데도" — LEFT OUTER JOIN is the default for every non-required table; INNER only for the staging table in SAVE writes or user-stated required rows.

### Decide each join by what the query does (2026-11-26, PROJECT_A XP200500 LOT popup)
- Mistake: a LOT popup whose picks go straight into production kept `INNER JOIN MS030T` on item masters, and the agent wanted to leave out the item's `USEYN = 'Y'` because every row was 'Y' today. User: "도대체 왜 (품목 마스터)같은애들을 inner join 쳐 걸어놓는지 이유를 모르겠네?", "그래도 걸어야한다고 야 그럼 나중에 사용안함 체크할때도 지금 똑같다고 그냥 처리되도록 두게?", "USEYN = 'Y' 이 꼭 필요한건 아닌데 저런곳은 품목으로 이제 생산들어가는거니깐 품목마스터에 사용중인지 아닌지 체크하니깐", "ON에 넣을지 WHERE 에 넣을지는 처리방식에 따라서 정해야지".
- Rule: use the [join table](style.md#sql-layout) to decide from the query's purpose, never from habit or today's data.

### CASE always has ELSE (2026-11-24, XM200150)
- Mistake: `(CASE WHEN C.PROCCD = '06' THEN A.CUSTLOTNUM END)`; user: "ELSE NULL이나 ELSE '' 같은거 가져다 팔아먹었네?".
- Rule: every CASE has ELSE. [style.md](style.md#sql-layout)

### Validations before writes (2026-11-24, XM200150)
- Mistake: quantity checks (`IF EXISTS … RAISERROR`) ran after the INSERT, relying on the caller's rollback; user: "IF EXISTS는 항상 최우선으로 먼저 처리하고 난뒤에 들어가야지 … 먼저 처리하고 이거 안맞네 하고 예외발생시킬거냐".
- Rule: every check runs before the first write; a post-save total is computed from existing rows not being changed + the staging rows. [save.md](save.md#save-fixed-rules)

### Style rules win in a cleanup (2026-11-24, ACE comply run 1)
- Mistake: asked to clean up a SELECT SP "우리 스타일로", Codex saw `[실패] 마스터 테이블(MS0xxT)은 LEFT OUTER JOIN` and kept the INNER JOINs, HAVING, FORMAT and the ISNULL fallback "to preserve rows" (all three prompt levels).
- Rule: in a rewrite ("정리해줘", "우리 스타일로") or a new SP the user's style rules win; change and list differing rows/values at the top. [style.md](style.md#style-rules-win)

### Header change that changes details stamps the modifier (2026-11-24, PROJECT_A XM200150)
- Mistake: the header-to-detail sync UPDATE dropped `MODDT/MODEMPNO/MODIP` (ACE said "without a modifier stamp"), so details changed by a header edit kept no modifier. User: "만약 헤더가 수정되어서 상세의 값이 바뀌는게 있으면 같이 바뀌어야지?".
- Rule: stamp the modifier on details whose copied values change; rows left as they were are not touched. [save-edit.md](save-edit.md#row-states-in-edit)

### Approval is the meaning of the answer, not its words (2026-12-07, ACE guard)
- Mistake: the protected-DB guard approved writes from keyword lists of the user's reply ("네", "ㅇㅇ", "적용해", negation and "전체/모두" lists), so ordinary answers were refused or misread. User: "이런 키워드를 하드코딩해가지고 반영하는쪽에 구분을 하면 장난치냐??", "그냥 승인하는 뉘앙스의 응답이면 되는거지".
- Rule: ask "<connection>에 적용할까요?" with the DB, statement and keys; whether the answer agrees is your judgment, in any words. Hooks check only facts: you asked about that DB, a real user turn followed, and an UPDATE/DELETE has a WHERE (`WHERE 1 = 1` for every row). [protected DB](../../dbhub/references/details.md#protected-db)
