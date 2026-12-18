# C# and SELECT/SAVE migration

## Mapping
- Move PB retrieve and update paths to C# parameters and XML, SP result sets, numbering, NEW/MOD/DEL and the places of the checks. Both SELECT and SAVE requested: finish both.
- Do not delete original checks or replace them with a bulk overwrite in C#.
- Compare each call's parameter names and required flags with the real SP definition; computed parameter names stay `미확인`. Check OUTPUT direction, return value and XML content separately.
- DB-only SQL files are not added as C# project items.

## Finding SQL in PB source
Tell apart DataWindow retrieve SQL (the quoted value), PowerScript embedded SQL, and SQL built from string pieces; for built SQL check the real assembly order.

## Result check
- A detailed plan links screens, events, DataWindows, DB, fields, I/O, save order, open questions and implementation order so someone else can continue.
- Trace input, query, edit protection, save and output in real source. Compare query, edit protection, new/edit/delete, XML, SP, re-query/restore and output between source and target. Missing events, fields and indirect calls are `미확인`.
- Equal values, row counts, query counts or performance may be claimed only after a real comparison under the same conditions.
