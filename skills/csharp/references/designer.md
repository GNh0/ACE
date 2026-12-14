# Designer: controls, names, migration, structural review

framework `u_…` controls, sizes, prefixes and Designer blocks: erp [controls.md](../../erp/references/controls.md). Grids: [grid.md](grid.md).

## Choosing a control

**Use the project's UserControl (`u_…`) when one exists; otherwise the DevExpress control. Never plain WinForms (`TextBox`, `Label`, `Button`, `DataGridView`).** In another project first list which `u_…` exist and say which ones you replaced.

## Names

Inputs by bound field (`txtITEMNM`), containers by screen role (`pnMaster`). (c) No Designer default names (`uxLabel17`, `gridColumn3`, `repositoryItemSpinEdit1`) on new controls. Rename only when asked ([migration](#migration-with-source-preservation)).

## Migration with source preservation

- Keep the original C#, Designer and resx as comparison copies (in `%TEMP%`). When bringing an original screen over, copy its Designer and resx and apply only the requested renames, deletions and edits. Screenshots confirm target and scope.
- A rename touches declaration, `Name`, references, events and resx keys. A deletion covers field, construction, registration, events and resources. Replace parts only where the target API differs.
- Compare remaining controls' Font, Size, AutoHeight, alignment, buttons, masks, display properties and Visible with the original diff (`check_designer.py --original` lists them). Check indirect init and resources separately.

Compare public members of each source and target control, including declarations outside the Designer. Filter unsupported properties in the generator. For moved framework controls, check [initialization and protection](../../erp/references/behaviors.md#toolbar-commands). Preserve existing line endings and trailing whitespace in both C# files; verify the diff after regeneration.

## Captions and fields

For wording only, edit just `Text` or `Caption` and retain the original subject. If two readings fit, show both before editing. For replacements, trace label and grid caption through binding to the actual SP field; report `양식 항목 ← 기존 명칭(필드)`. Identify ambiguous removals by label and control before deleting anything.

Compare missing template fields against both inputs and columns. Explain keys kept for links. When asked to hide and tuck controls away, set `Visible = false` and keep their reduced bounds within the existing layout. Compare against the latest saved positions, sizes and visibility before regenerating.

## Dock order

Inspect the sibling's `Controls.Add` hierarchy. Place adjacent groups under the same parent; add the fill area, splitter, then docked area, with the splitter docked to the same side as the latter. Check actual indices: higher indices on one side dock farther out. Keep adjacent buttons consecutive with no spacer and match their size. Align fixed-row inputs and buttons by Y and height, not docking. Allow more room for the name than its code without moving unrelated controls.

## Measuring layout

Use screenshot pixels unless scaling is known. Measure the longest value with the effective font after Load and Shown overrides. Include indicators, selectors, columns and scrollbar in the initial width. Check bounds and overlaps with coordinates, `TextRenderer.MeasureText` or an isolated offscreen control. Do not instantiate or show a form that may open windows or dialogs without permission.

## Structural review

- Follow target siblings for `GroupControl` containers, `SplitterControl`, and control/label alignment. Place controls where requested ("옆에 두라" = beside the group, never inside it), and keep every unspecified control size unchanged. After any layout edit, record the control coordinates (`control | parent | X, Y | W, H`) for the answer.
- Slides as requirements: read the whole rendered slide (text, shapes, tables, images) and the latest corrections; compare final captions, field order and editable columns. Extracts stay outside the source.
- Fields and static controls, columns and repositories are created, placed and set in a form Visual Studio Designer can read. Dynamic binding and business code go to code-behind; named handlers are wired once where the target subscribes.
- Check the right-side space for buttons, `TabIndex` and container order.
- Totals, counts and their positions, group footers, merging, EvenRow, and the real bindings of `colList_`/`colDetail_`/`col<TABLE>_` columns. Properties overwritten after query or resize follow [screen-behavior.md](screen-behavior.md#grid-connections-and-overwrite-paths).
- Check the referenced DevExpress/control library version and csproj/resx registration. Never add or keep properties/members absent from the target library (`_isPecentType`, `HideGroupHeaderOnExport`, etc.), and re-check after every Designer regeneration. Replace unsupported properties with supported ones of the same behaviour. DB/Task shutdown cleanup goes into the existing close/cancel path without duplicating inherited or partial `Dispose`.

## Preserving control defaults

- Before overriding, read the real control's constructor, `InitializeComponent`, helpers and base class; separate event/culture/mode-dependent changes from fixed defaults. Formats, masks, Enter-move, colours and borders may change in callbacks.
- The screen owns names, placement, text, bindings and events. Override only what a requirement needs; keep existing serialization and user edits.
- Keep required `Buttons.AddRange` of editors and calendars, even buttons that shared init hides later. A RepositoryItem follows its own class's init path.
- A screen-only large font needs a basis: the user's existing setting, the same-role control, or the approved reference Designer.

## Existing grids

`--original` lists unrequested option changes. View-wide `Appearance.*` is not set by column defaults; for font/alignment changes trace control/base/shared init and layout loading (normal, focused, selected) and don't reset shared properties to silence a warning.
