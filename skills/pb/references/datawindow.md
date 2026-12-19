# DataWindow and screen mapping

- Map the PBL and object, base classes, linked DataWindows, retrieve arguments, SQL, columns and computes, protect and tab order, update properties, events. Reflect groups, panels, grids, captions, column order and defaults from HTML-to-XML input in the actual layout.
- Slides: follow [designer](../../csharp/references/designer.md); embedded images alone miss the composite layout.
- Keep raw composite-key columns; build display keys separately. Derive component count and business names from the input; never hard-code the count or names like ORD/PUR/REC.
- Migrate read-only and editable states, list/detail links, selection and focus, user permissions, and lookup, numeric and button Repositories with the target's current C# patterns.
- Reports: preserve H/D/F, group, band and page order. For several reports converted to HTML through shared paths, check constructor side effects and render order. Check the actual contracts for missing bands and empty values. Never replace output behaviour with plain HTML concatenation.

## C# grid from a DataWindow
Use [grid](../../csharp/references/grid.md) with the DW's captions, order, widths and visibility. Prefer existing Designer values over template defaults; keep existing Repository names.
