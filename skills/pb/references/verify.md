# Source ↔ result mapping

A migration is hard to run, so compare with a mapping list that has `file:line` evidence on both sides. Only items whose lines you found and copied are confirmed; a list alone is not verification.

| Source (PB file:line) | Result (file:line) | State | Note |
| --- | --- | --- | --- |
| `w_….srw:120` `ue_retrieve` → `dw_list.Retrieve(ls_fr, ls_to)` | `XX000100.cs:210` `QuerySP(SelectType.LIST)` | moved | 2 args → `@FRDT`, `@TODT` |
| `d_detail.srd:12` compute `qty * unp` | `sp_XX000100_SELECT.sql:52` `A.QTY * A.UNP AS AMT` | changed | calculation moved screen → SP |
| `w_….srw:300` `itemchanged` amount recalculation | none | **미확인** | target event not found |

- State: `moved` (same behaviour), `changed` (place or method differs; reason in the note), `dropped` (excluded on purpose; reason required), `미확인` (not found).
- Analysis only (describing PB behaviour): instead of the result write the **link target**, where the line leads in the same PB source (`w_xx_pop.srw:200` `dw_list.Retrieve(…)` → `d_xx_list.srd:67` `arguments=`); state `확인` (both lines found) or `미확인` (e.g. no ancestor export).
- Source lines come from the `pb_export`/`pb_object` cache files (`.srw`, `.srd`, `.sru`; [pbl-source](pbl-source.md)) or the user's export files; with only a PBL, export first. Result lines are C# files, Designer, `.sql` files or DB definitions (SP definition line numbers: csharp [verify](../../csharp/references/verify.md)).
- List the easy-to-miss items one by one: retrieve args, DataWindow SQL, update properties (table, keys, updatable columns), computes, protect and tab order (edit protection), events (`itemchanged`, `itemfocuschanged`, `updatestart`, `clicked`), embedded SQL, numbering, output (report bands, groups), values exchanged with other windows (`OpenWithParm`, `Message.PowerObjectParm`/`StringParm`; write the caller's line too).
- Names decided at run time (dynamic `DataObject`) stay `미확인`; do not guess.
- Wide items (DataWindow columns ↔ grid columns) are counted (`17/17 moved`); name only the mismatches, with lines.
- Scope. Full migration: the whole screen. Partial move or fix: only items touching changed events, DataWindows and SQL, plus one line `out of scope` for the rest. Analysis only: the objects the question touches (one window, its DataWindows, windows it calls directly); unread ancestors and global functions stay `미확인`.
- Search terms in `.srw`/`.sru`: `dataobject =`, `from …` (ancestor), `Retrieve(`, `Update(`, `SetItem(`, `GetItem`, `OpenWithParm(`, `Message.`, `RowsCopy(`, embedded SQL (`SELECT`/`UPDATE`/`INSERT`/`DELETE` … `;`). In `.srd`: `retrieve=`, `arguments=`, `update=`, `updatewhere=`, `key=yes`, `column=(type=`, `compute(`, `tabsequence=`, `protect=`, `dddw.name=`.
- New or changed SP with a dev DB allowed: SELECT comparison and rollback test per sql [verify](../../sql/references/verify.md) and [verify-save](../../sql/references/verify-save.md); write "same" only with results from the same arguments as PB.
