# Changing an existing screen

Framework save/delete flow: erp [screen](../../erp/references/screen.md). Reports: [reports](reports.md).

## Connecting a function
Whole screen: Load/init → search → detail → edit lock → commands → re-query, focus. Local change: only related events, permissions, toolbar, buttons.

| Task | Keep |
| --- | --- |
| New / edit | existing init and the loaded header, detail and schema, no re-query on entering (empty DETAIL query only for a needed schema); edit keeps bound values, selects the existing mode/tab |
| Detail add / delete | [row APIs](coding-style.md); numbering with its owner |
| Delete saved documents | all checked master keys in one XML batch; focused row, display order, real selection kept apart |
| Save error | confirmations, checks, messages, unsaved edits; re-query only on success |
| Dates, amounts | real control, same-screen usage; type, precision, NULL from DB expression → DataColumn → editor |

- Save type, row selection: real caller and same-role reference; normal saves use the edit-mode API, only dedicated actions a fixed mode; SP strings match.
- Link checked keys, changed rows, `TableName`/XML, transaction; `Clone`/`ImportRow` for selected master keys only when needed; deleted rows send Original keys. Per-row printing never splits a save batch.
- Names and save codes on their own controls; hidden USERID from `EditValue`; compare `FieldName`, XML, SP arguments by real names. Query and edit fields are distinct (query `RTRUSER`, edit `USER`) unless the target shows an explicit mapping.
- Selection and detail kept; colour and enable stay in the protect routine; a status column alone adds no limits. Helpers, flags, re-queries, checks, delete-and-reinsert only when existing handling cannot do it; a server `GETDATE()` save time only if the caller needs it.
- Stopped integration: keep its body and commented JOINs/filters, block execution only; check call, fields, bindings, schema. Uploads: real headers, types, dates, keys; the target's loop; save-valid-rows-collect-errors only for that upload.
- Feedback fix: declaration, init, assignment, use together.

## Scope
- One project's screen names, WORKTYPE, periods, refresh seconds, row counts are no defaults elsewhere.
- Removing wording keeps date inputs and settings persistence.
- Several screens: the real project list, every screen; no full claim after one screen or generated code only. Wrong current source is never the original for an unchanged comparison.
- Audits separate unrequested additions before authorization from requested changes after it.

## Queries and timing
- A UserControl owning its query keeps its DB calls and binding; the parent does settings transfer and transitions; no queries or sample data moved up.
- Procedure names, WORKTYPE, parameters, result order from real definitions and the latest instruction. Callers-only work stays marked unimplemented; no invented procedures, preview INI branches or sample data posing as live. Removing samples: generation, return, call branches together.
- Read the specified Task manager's APIs for execution, repetition, cancellation, duplicate runs and UI dispatch; reuse what it actually implements instead of per-form `TaskCompletionSource`, cancellation registrations or loops. Keep UI-thread dispatch and shutdown waits. Task or Timer per project.
- Auto re-query, transition, list query, selected-key detail query are separate triggers. Periodic re-query runs on an unchanged page and with one screen. Requested list-on-entry and detail-on-key-change stay beside it; no full query of every control.
- Handle duplicate requests and late results. Settings dialog, pause, shutdown per real requirements and lifetimes; clock, transition, re-query complete separately.

## Overwrites and calculations
- Comparison screen display: trace shared form → init helper → repository loop and conditional formats; check the target runs it. A later explicit request for that format is followed.
- User widths, `MaxWidth`, `AutoWidth`, Font, column lists: find every rewrite (Load, post-query binding, page change, `SizeChanged`, `BestFitColumns`, `LayoutChanged`, layout restore, column regeneration); never reset other screens for one width.
- Compare the comparison screen's procedures and mode: period, filter, JOIN key, NULL, units across headers, grids, charts, UNION branches; similar conditions prove nothing. Data differences: dates, source rows, keys, duplicates, filters first.
- Overall ratio = numerator total / denominator total. Check zero denominators, rounding, integer/decimal, minute/hour. No re-conversion of SQL values, no C# copy of DB-returned fields. Footer, total column, header, `%` as requested.

## Verification
- Done = the relevant requested scenarios pass (periodic query, key change, page change, resize, empty result, shutdown); untested = `미확인`.
- A failing validation helper is not a failing app: check its exception, invocation, lifetime, exit; exclude that run. Separate verified-after-fix from not run; no speculative business edits; never hide results.
