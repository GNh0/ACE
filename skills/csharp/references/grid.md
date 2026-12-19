# Grids

New grids: only these blocks (the user's `DataWindowToXml.html` output) and the rules below; no options from other screens or DevExpress samples. Not for reports.

## Names
- `grd<X>`/`gvw<X>` share the suffix; new columns `col<X>_<FIELD>`. Enf `c`. Check view membership in `Columns.AddRange`, not prefixes.
- `<X>`: list `List`, its detail `Detail`; table screens the table (`grdXX110T`, `colXX110T_PURNUM`); else the reference's role word (`grdBad`, `grdLOT`). Other suffixes (none in the solution, sibling, original, profile roles): `c` on a one-grid screen, else `?`.
- Repositories `rpsSpin`/`rpscbo`/`rpsbtn`/`rpschk<FIELD>`; per-grid copies add the role after the kind (`rpsSpinListQTY`, `rpscboListQTYUNIT`). Enf `c`.

## Grid and view block
```csharp
this.grd<X>.Dock = System.Windows.Forms.DockStyle.Fill;
this.grd<X>.EmbeddedNavigator.Appearance.Font = new System.Drawing.Font("Pretendard GOV Variable", 10F);
this.grd<X>.EmbeddedNavigator.Appearance.Options.UseFont = true;
this.grd<X>.Font = new System.Drawing.Font("Pretendard GOV Variable", 10F);
this.grd<X>.isShowRowNumber = true;
this.grd<X>.MainView = this.gvw<X>;
this.grd<X>.Name = "grd<X>";
this.grd<X>.RepositoryItems.AddRange(new DevExpress.XtraEditors.Repository.RepositoryItem[] {
this.rpsSpinQTY,
this.rpscboQTYUNIT});
this.grd<X>.ViewCollection.AddRange(new DevExpress.XtraGrid.Views.Base.BaseView[] {
this.gvw<X>});
this.grd<X>.XmlTabelName = null;

this.gvw<X>.Appearance.HeaderPanel.Options.UseTextOptions = true;
this.gvw<X>.Appearance.HeaderPanel.TextOptions.HAlignment = DevExpress.Utils.HorzAlignment.Center;
this.gvw<X>.Columns.AddRange(new DevExpress.XtraGrid.Columns.GridColumn[] {
this.col<X>_<FIELD1>,
this.col<X>_<FIELD2>});
this.gvw<X>.GridControl = this.grd<X>;
this.gvw<X>.HorzScrollStep = 3;
this.gvw<X>.Name = "gvw<X>";
this.gvw<X>.OptionsView.ColumnAutoWidth = false;
this.gvw<X>.OptionsView.EnableAppearanceEvenRow = true;
this.gvw<X>.OptionsView.ShowAutoFilterRow = true;
this.gvw<X>.OptionsView.ShowFooter = true;
this.gvw<X>.OptionsView.ShowGroupPanel = false;
```

`ShowFooter = true` is required when the view has a summary (`c`), optional otherwise. Check-box multi-select adds `OptionsSelection.MultiSelect = true`, `MultiSelectMode = CheckBoxRowSelect`. Other values stay at generator defaults (`ShowViewCaption = false`, `FocusRectStyle = CellFocus`, live scrolling); `gridView1` becomes `gvw<X>`.

## Column block
```csharp
this.col<X>_<FIELD>.AppearanceCell.Options.UseFont = true;
this.col<X>_<FIELD>.AppearanceHeader.Options.UseFont = true;
this.col<X>_<FIELD>.AppearanceHeader.Options.UseTextOptions = true;
this.col<X>_<FIELD>.AppearanceHeader.TextOptions.HAlignment = DevExpress.Utils.HorzAlignment.Center;
this.col<X>_<FIELD>.AppearanceHeader.TextOptions.VAlignment = DevExpress.Utils.VertAlignment.Center;
this.col<X>_<FIELD>.Caption = "<캡션>";
this.col<X>_<FIELD>.FieldName = "<FIELD>";
this.col<X>_<FIELD>.Name = "col<X>_<FIELD>";
this.col<X>_<FIELD>.OptionsColumn.AllowEdit = false;
this.col<X>_<FIELD>.OptionsColumn.ReadOnly = true;
this.col<X>_<FIELD>.Visible = true;
this.col<X>_<FIELD>.VisibleIndex = <N>;
```

| Case | Write | Not | Enf |
| --- | --- | --- | --- |
| Appearance | the five lines above (`TreeListColumn`: `AppearanceHeader.Options.UseTextOptions = true` and both centred header alignments) | column `Font` | c |
| Cell alignment | none; short fixed lookups (code names, YN, kinds) `AppearanceCell.TextOptions.HAlignment = Center` | Far/right by hand (amounts use the spin's) | |
| Columns | source order, captions, `FieldName`, widths, visibility | | |
| Editing | display only: `AllowEdit = false` + `ReadOnly = true`; button works, value locked: `ReadOnly = true`; editable: neither line | view-wide `OptionsBehavior.Editable`/`ReadOnly` | |

Decide editing by repository type, events, request; not a button's name.

## Repository editors
| Case | Write | Not | Enf |
| --- | --- | --- | --- |
| `…QTY`, `…AMT`, `…UNP`, `…WGT` | `ColumnEdit = this.rpsSpin<FIELD>` (one may serve several) | | c |
| Numeric meaning | from returned type, scale and business use; an `HH:mm` string stays text (when its name has a numeric suffix the checker still fails it: keep the type and report the conflict) | a spin editor chosen by name | |
| Code shown as name: `…UNIT`/`…ACNT`/`…STS` (c), `…DIV`/`…EMP`/`…MAN` (?) | `rpscbo<FIELD>`, bound in Load: `code.Bind("BA015", rpscboQTYUNIT)` / `BindByOrg` | | c, ? |
| Each repository | declared, constructed, in the owning grid's `RepositoryItems.AddRange`, a `ColumnEdit` | | c (missing registration or `ColumnEdit` of a new repository; verify declaration, construction and owning grid yourself) |
| Formats | only when requested behaviour needs them, with the reason; keep a DateEdit's required mask | default `DisplayFormat`, `FormatType`/`FormatString`, `Mask.EditMask` (`N0`/`N2`); `yyyy-MM-dd` for a date | |
| Spin connection doubted | check the four links above, regeneration, value types and scales, and the control's actual init; trailing zeros prove nothing | adding formats or masks | |
| Mask removed | compare scope with the control's and init helper's defaults | automatic `DisplayFormat`/`EditFormat` | |

Excluded display properties stay out even when easier; another project's helper is no reason.

```csharp
this.rpsSpinQTY.AutoHeight = false;
this.rpsSpinQTY.Buttons.AddRange(new DevExpress.XtraEditors.Controls.EditorButton[] {
new DevExpress.XtraEditors.Controls.EditorButton(DevExpress.XtraEditors.Controls.ButtonPredefines.Combo)});
this.rpsSpinQTY.Name = "rpsSpinQTY";
```

- `rpscbo` adds `NullText = ""`; `rpschk`: `AutoHeight`, `Name`, `NullStyle = Unchecked`, `ValueChecked = "Y"`, `ValueUnchecked = "N"`, no buttons; `rpsbtn`: its button, `ButtonClick`. Cell combos `RepositoryItemLookUpEdit`, `uxrpsLookUpEdit` where the screen uses it.
- Shared editor: every `ColumnEdit` using it, every grid; trace each `FieldName` through every SP mode to the stored value; change only the requested lookup source.

## Order, selection, shortcuts
- `VisibleIndex` placement, later columns shifted, no ties; report index, name, caption. Match repositories, `ShowButtonMode`, edit options of the matching grid. Verify that the supplying mode actually returns every field that controls button visibility.
- Checked selection: visible selectors, `GetSelectedRows()` (not focused row, not a hidden field); compare with the first row of the existing loop; keep a single-choice popup that supplies the value.
- Sibling Designer options before handlers; persistent checks: `ResetSelectionClickOutsideCheckboxSelector = false`, `UseIndicatorForSelection = false` if the version has them; else say why before adding events.
- Trace `KeyDown`, `ProcessCmdKey`, grid and base-form mappings; shortcut and menu share one method; keep raw vs formatted copy.

## Footer
| Case | Write | Not | Enf |
| --- | --- | --- | --- |
| Aggregate rows (statistics, status, summary, one-row, pivot-like): decide this first | none; keep an existing requested Count; if the checker demands one only because an aggregate sibling has it, report the conflict | Count by habit | |
| Record/document grid, the same-role sibling grid has one (or the original grid) | Count | none | c |
| Record/document grid, no same-role grid with one | none (ignore the `?`) | Count by habit | ? |
| Count column | first non-editable: lowest `VisibleIndex` among visible `AllowEdit = false`/`ReadOnly = true`, or first visible if the view is read-only | editable (typed item code), check-box (the checker does not test editor type: flag a check-box-first conflict) | c |
| Count text | ends in `건` (check the suffix yourself; the checker tests only that `건` appears); reference format, else `{0:#,##0}건` | `개` | c |
| QTY, AMT | `Sum` as sibling: `"{0:#,##0.##}"`/`"{0:#,##0}"`; unit prices none | | ? |

```csharp
this.col<X>_<FIELD>.Summary.AddRange(new DevExpress.XtraGrid.GridSummaryItem[] {
new DevExpress.XtraGrid.GridColumnSummaryItem(DevExpress.Data.SummaryItemType.Count, "<FIELD>", "{0:#,##0}건")});
```

Summary formats never justify column formats. For Count, "same-role" also pairs two single-grid screens whose grids are table-named: verify their business roles.

Checker scope: appearance on new columns; editor and Sum suffix checks on new visible columns (also with trailing digits); file-wide registration and ColumnEdit references for recognized new repositories; footer presence on new views; Count position and text on newly added Count. Judge aggregate status yourself.
