# Designer

Framework controls, sizes, prefixes, blocks: erp [controls](../../erp/references/controls.md). Grids: [grid](grid.md).

## Names
- Inputs by bound field (`txtITEMNM`), containers by role (`pnMaster`); rename only when asked. No default names on new controls (`uxLabel17`, `gridColumn3`, `repositoryItemSpinEdit1`); Enf `c`.
- In another project list its UserControls first; say which ones you replaced.

## Migration
- Keep original C#, Designer, resx as comparison copies in the task folder. Copy the original Designer and resx; apply only requested renames, deletions, edits; screenshots confirm target and scope.
- Rename: declaration, `Name`, references, events, resx keys. Delete: field, construction, registration, events, resources. Replace parts only where the target API differs.
- Compare remaining controls' Font, Size, AutoHeight, alignment, buttons, masks, display, Visible with the original; indirect init and resources too.
- Compare public members of source and target controls, also outside the Designer; filter unsupported properties in the generator. Moved framework controls: init and protection (erp [behaviors](../../erp/references/behaviors.md)). Keep line endings and trailing whitespace; diff after regeneration.

## Captions and fields
- Wording only: just `Text`/`Caption`, subject kept, nothing moved; two readings → show both first.
- Field replaced: trace label and caption through the binding to the real SP field; report `양식 항목 ← 기존 명칭(필드)`. Pin an ambiguous removal by label and control first.
- Missing template fields: check inputs and columns; explain keys kept for links. Hide and tuck: `Visible = false`, reduced bounds inside the layout. Compare latest saved positions, sizes, visibility before regenerating.

## Layout
- Inspect the sibling's `Controls.Add` hierarchy. Add fill area, splitter, docked area; the splitter docks to the docked side; verify the final child indices after docking (a higher index docks farther out).
- Adjacent buttons consecutive, no spacer, same size. Fixed-row inputs and buttons align by Y and height, not docking. Name wider than code, unrelated controls unmoved.
- Measure in screenshot pixels unless scaling is known, with the font in effect after `Load`/`Shown`, on the longest value, with indicators, selectors, columns, scrollbar. Bounds and overlaps by coordinates, `TextRenderer.MeasureText` or an offscreen control; never instantiate or show a form that may open windows or dialogs without permission.
- Check room for buttons, `TabIndex`, container order, totals and counts and their positions, group footers, merging, EvenRow, real bindings of `colList_`/`colDetail_`/`col<TABLE>_`. Values rewritten after query or resize: [screen](screen.md).

## Structure
- Slides as requirements: whole rendered slide plus latest corrections; compare captions, field order, editable columns. Extracts stay in the task folder.
- Fields, static controls, columns, repositories in Designer-readable form; dynamic binding and business code in code-behind.
- Check library version and csproj/resx registration. DB/Task shutdown cleanup in the existing close/cancel path, no second `Dispose`.
- Before overriding a default, read the control's constructor, `InitializeComponent`, helpers, base; callbacks may change formats, masks, Enter-move, colours, borders by event, culture or mode. The screen owns names, placement, text, bindings, events; override only what a requirement needs; keep serialization.
- Keep required `Buttons.AddRange` of editors and calendars, even buttons init hides; a RepositoryItem follows its own class's init. A screen-only large font needs a basis: the user's setting, the same-role control, the approved reference Designer.
- Existing grids: column defaults never set view `Appearance.*`; for font or alignment trace control, base, shared init, layout loading (normal, focused, selected); never reset shared properties to silence a warning.
