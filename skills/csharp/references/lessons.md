# C# lessons

Matching entries override rules; format: [compound.md](../../work/references/compound.md). (c) = enforced by `check_designer.py`, body in [lessons-checked.md](lessons-checked.md).

## Designer and grids

### Trace all uses of a shared editor (2026-12-14)
- Mistake: A lookup change missed a second grid with a different value source.
- Rule: Trace every linked column through its actual query modes. [grid.md](grid.md#repository-editors)

### Separate captions from field replacements (2026-12-14)
- Mistake: A wording change moved controls and a replacement used the wrong stored field.
- Rule: Limit wording edits to captions and trace actual replacements through their bindings. [designer.md](designer.md#captions-and-fields)

### Verify dock order (2026-12-14)
- Mistake: A misplaced splitter separated controls meant to be adjacent.
- Rule: Check the parent, add order and final indices against the sibling layout. [designer.md](designer.md#dock-order)

### Measure without launching the form (2026-12-14)
- Mistake: A scale factor was guessed and a live form opened an error dialog during measurement.
- Rule: Measure the effective font and bounds offscreen without opening the application. [designer.md](designer.md#measuring-layout)

### Verify column order and button visibility (2026-12-14)
- Mistake: A new column displaced its neighbor and editor buttons disappeared.
- Rule: Verify unique visible indices, button options and the field controlling visibility. [grid.md](grid.md#column-order-and-buttons)

### Use the actual selection and shortcut paths (2026-12-14)
- Mistake: A hidden value replaced checked selection and custom events duplicated built-in behavior.
- Rule: Check selectors, grid options and existing shortcut handlers before adding code. [grid.md](grid.md#selection-and-shortcuts)

- (c) [Grid names follow the screen role (2026-11-20, XQ500100)](lessons-checked.md#grid-names-follow-the-screen-role-2026-11-20-xq500100)
- (c) [Repository editors by default (2026-11-20, XQ500100; count rule revised 2026-11-24)](lessons-checked.md#repository-editors-by-default-2026-11-20-xq500100-count-rule-revised-2026-11-24)
- (c) [Footer count: record grids yes, aggregate grids no; first non-editable column, `건` (2026-11-24)](lessons-checked.md#footer-count-record-grids-yes-aggregate-grids-no-first-non-editable-column-건-2026-11-24)
- (c) [No font on grid columns; centre every header (2026-11-20)](lessons-checked.md#no-font-on-grid-columns-centre-every-header-2026-11-20)
- (c) [Height check only when the height changed (2026-11-24, PROJECT_A XP200500)](lessons-checked.md#height-check-only-when-the-height-changed-2026-11-24-project_a-xp200500)

### Grid defaults only from the HTML output (2026-09-08)
- Mistake: added cell alignment, DisplayFormat, EditMask, view-wide Editable=false from other screens.
- Rule: only the `DataWindowToXml.html` output plus the user's footer/repository habits. [grid.md](grid.md)

### Checking a SpinEdit connection is not a format request
- Mistake: answered "SpinEdit이 연결되지 않은 것 같다" with DisplayFormat/EditMask.
- Rule: check declaration, construction, registration, `ColumnEdit`; formats only on request. [screen-behavior.md](screen-behavior.md#grid-connections-and-overwrite-paths)

## Code-behind

### Check the deployed binary first (2026-12-14)
- Mistake: A source fix was considered before checking the deployed native DLL.
- Rule: Compare the deployed binary and process architecture before proposing a packaging fix. [coding-style.md](coding-style.md#dependencies)

### Verify references for imported types (2026-12-14)
- Mistake: A copied control failed to compile because the target lacked its assembly reference.
- Rule: Check the target project reference for each new dependency. [coding-style.md](coding-style.md#dependencies)

- (c) [No editor commits, permission flags or string filters (2026-11-20)](lessons-checked.md#no-editor-commits-permission-flags-or-string-filters-2026-11-20)

### One-statement braces: both forms allowed, not checked (2026-11-20, revised 2026-11-24)
- Mistake (11-20): copied `if (...) return;` from the existing screen. Revised 11-24 after PROJECT_B analysis (one-line guards in 29 of 30 screens).
- Rule: braced and brace-less one-statement bodies are both fine (multi-line blocks use braces on their own lines); not checked by `check_designer.py`. [coding-style.md](coding-style.md#syntax-and-naming), history in [lessons-checked.md](lessons-checked.md#braces-when-the-body-is-on-the-next-line-2026-11-20-revised-2026-11-24).

## Way of working

### Open references one at a time (2026-11-20)
- Mistake: printed SKILL.md and all references at once; cut at ~44,570 tokens, label rules unseen.
- Rule: only the task table's documents, one per read. [work SKILL.md](../../work/SKILL.md)

## Reports and exports

### Keep output ownership and compare renders (2026-12-14)
- Mistake: A report changed appearance and an export introduced unnecessary processing.
- Rule: Keep existing binding ownership, write the specified cells directly and compare like-for-like renders. [reports.md](reports.md#place-behavior-at-its-verified-owner)
