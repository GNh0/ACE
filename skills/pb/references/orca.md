# PBL source (ace MCP server, pb_* tools)

Use the `ace` MCP server that ships with ACE (PowerBuilder tools `pb_*`). It reads object source straight from the `.pbl` file, so no PowerBuilder install is needed. The tools only read the PBL. They write source files to a cache under `%TEMP%\ace-pb`, outside the project.

| Tool | Use |
| --- | --- |
| `pb_list` | Objects in one library by type (`filter`: substring or `d_order*`) |
| `pb_export` | Source file paths and line counts for named objects; omit `objects` for the whole library's folder |
| `pb_object` | One object's summary with line numbers. DataWindow: retrieve SQL or PBSELECT parts, arguments, columns (db name, type, key, updatable, code values, label, tab order, protect, dropdown), update table and where mode, computes, nested reports, groups. Window/user object: ancestor, controls with `dataobject`, events and functions with line ranges, runtime `dataobject` assignments |
| `pb_search` | Case-insensitive text or regex search over the libraries or folders given; per matching object, its file and lines |

## Read

1. For one screen, call `pb_object` on the window (or user object) and on each DataWindow it names. Then read the exported files for the lines you cite. The summary is an index; quote evidence from the file.
2. Read the ancestors named in `ancestor` and in control classes (for example ``w_sheet_base`dw_list``) from their own libraries; leave unread ones `미확인`.
3. `not_compiled` lists objects that have source but no compiled entry. ORCA and the IDE may not list them, so say so when you cite one.

## Usage searches

For "where used", run `pb_search` over the application's library folder (`recursive` for subfolders) and report the library, object and line for each hit. A binary hit identifies a candidate library only.

## When the tools fail

- `PBL not found` or `object ... not found`: check the path or the name with `pb_list`.
- When the direct read fails (`direct_read_error`), the server falls back to the bundled x86 helper through an installed PowerBuilder ORCA runtime, trying 12.5, 10.5, then 7.0. ORCA needs the PowerBuilder development DLLs of that version; 12.5 also needs a license (SySAM). With no runtime that reads the PBL, the error lists each version tried.
- Without the MCP server, run the same tools from a shell: `python -B "<skill>\scripts\pb_mcp.py" list|export|search|object ...` (prints JSON).
- On failure, continue with export files or pasted source from the user, and state the missing evidence.
