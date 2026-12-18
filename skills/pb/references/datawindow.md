# DataWindow and screen mapping

- Map the PBL and object, base classes, linked DataWindows, retrieve arguments, SQL, columns and computes, protect and tab order, update properties, events. Reflect groups, panels, grids, captions, column order and defaults from HTML-to-XML input in the actual layout.
- Requirements given as slides: inspect the complete rendered slide before mapping columns, captions and editable fields; separately exported embedded images do not show the composite layout. Follow csharp [designer](../../csharp/references/designer.md) and the user's latest corrections.
- Keep raw composite-key columns; build display keys separately. Derive component count and business names from the input; never hard-code the count or names like ORD/PUR/REC.
- Migrate read-only and editable states, list/detail links, selection and focus, user permissions, and lookup, numeric and button Repositories with the target's current C# patterns.
- Reports: preserve H/D/F, group, band and page order. For several reports converted to HTML through shared paths, check constructor side effects and render order. Check the actual contracts for missing bands and empty values. Never replace output behaviour with plain HTML concatenation.

## C# grid from a DataWindow
Write it by csharp [grid](../../csharp/references/grid.md) (blocks, fonts, editing modes, Spin Repositories, per-grid Repository names) with the DataWindow's real captions, column order, widths and visibility. On an existing screen the current Designer values win over template display values; never rename existing Repositories.
