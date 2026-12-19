# PBL source (`ace` MCP `pb_*` tools)

`pb_list`, `pb_export`, `pb_object`, `pb_search` read object source straight from the `.pbl` (no PowerBuilder install) into a cache under `%TEMP%\ace-pb`, outside the project.

1. One screen: `pb_object` on the window or user object and on each DataWindow it names. Inspect PBSELECT, arguments, column attributes, computes, groups, nested reports and runtime DataObject assignments. The summary is an index; read the exported files for the lines you cite and quote from them.
2. Read the ancestors named in `ancestor` and in control classes (e.g. ``w_sheet_base`dw_list``) from their own libraries; unread ones stay `미확인`.
3. `not_compiled` = objects with source but no compiled entry; ORCA and the IDE may not list them, so say so when you cite one.
4. Where something is used: `pb_search` over the application's library folder (`recursive` for subfolders); report library, object and line per hit. If `truncated`, narrow or partition the search. Report failed exports and unread libraries from `errors`. A binary hit names a candidate library only.

Failures:
- `PBL not found`, `object ... not found`: check the path, or the name with `pb_list`.
- `direct_read_error`: the server uses the bundled x86 `PblExporter.exe` with an installed PowerBuilder ORCA runtime (12.5, 10.5, then 7.0), which needs that version's development DLLs, 12.5 also a license (SySAM); the error lists each version tried.
- No MCP server: `python -B "<ACE>/skills/pb/scripts/pb_mcp.py" list|export|search|object ...` (prints JSON).
- Otherwise continue from export files or source the user pastes, and state the missing evidence.
