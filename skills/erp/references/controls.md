# Controls: choice, size, names, Designer blocks

General rules: csharp [designer](../../csharp/references/designer.md); grid, column and repository names and blocks: csharp [grid](../../csharp/references/grid.md).

## Control per role

Role: control `prefix` constructor size. Label: `uxLabel` `lbl` 100×25 · one-line text: `uxTextEdit` `txt` 150×25 · code combo: `uxLookUpEdit` `cbo` 150×25 · date: `uxDateEdit` `ymd` (`ymdFRDT`/`ymdTODT`) 100×25, block 105×25 · number: `uxSpinEdit` `spin` 150×25 · input with find button: `uxButtonEdit` `btn` 150×25 · button: `uxButtonControl` `btn` 100×25 · check: `uxCheckEdit` `chk` 100×25, block height 20 · radio group: `uxRadioButton` `rad` 150×25 · multi-line: `uxMemoEdit` `memo` · titled box: `uxGroupControl` `grp` · panel: `uxPanel` `pn` (scrolling `uxScrollPanel`) · grid: `uxGridControl` + `uxGridView` · tabs: `uxTabControl` `tab` + `XtraTabPage` · picture: `uxPictureEdit` · combo in grid: `uxGridLookUpEdit` 150×25. DevExpress types as they are: `GridColumn` (`BandedGridColumn` + `GridBand`), `RepositoryItem…`, `SplitterControl` (`splitter`/`split`), `TreeList` (`treeList`), `ChartControl`.

## Size and placement

| Case | Write | Not | Enf |
| --- | --- | --- | --- |
| New control width | width of same-kind controls in the same row or column of that screen (pass it as `--sibling`); the profile default only when none is nearby | a width matching neither | ? |
| Several new labels and inputs | each kind keeps its own width | one common shrunk width | c for ≥3 new visible controls including a label and input sharing an unrecognized width more than 3 px below each default |
| Labels | `HAlignment = Far`, `VAlignment = Center`, `AutoSizeMode = None`; existing labels keep their alignment | other values | c |
| Height of labels and one-line inputs | 25, `MaximumSize`/`MinimumSize` heights 25 where the block has them; other heights only on request | | ? |
| Font, skin | as the same kind of control on that screen | | |
| Overlap | | overlapping controls in one parent | c (inspected non-docked visible bounds only, at least one control new) |
| Position | each input right of its label | | |

## Names

Prefixes as in the role list, checked from `designer.json` (c). Bound-field names: csharp [designer](../../csharp/references/designer.md).

## Designer blocks

Write every line of the block the target library has and change only `<…>`. Add no property overriding a constructor default (height, font, alignment, Enter-move) unless a requirement needs it and the target library supports it. Lines listed as required in the active profile's `designer.json` are c; the others, button lines included, verify yourself.

```csharp
this.lbl<FIELD>.Appearance.Font = new System.Drawing.Font("Pretendard GOV Variable", 10F);
this.lbl<FIELD>.Appearance.Options.UseFont = true;
this.lbl<FIELD>.Appearance.Options.UseTextOptions = true;
this.lbl<FIELD>.Appearance.TextOptions.HAlignment = DevExpress.Utils.HorzAlignment.Far;
this.lbl<FIELD>.Appearance.TextOptions.VAlignment = DevExpress.Utils.VertAlignment.Center;
this.lbl<FIELD>.AutoSizeMode = DevExpress.XtraEditors.LabelAutoSizeMode.None;
this.lbl<FIELD>.Location = new System.Drawing.Point(<X>, <Y>);
this.lbl<FIELD>.LookAndFeel.SkinName = "The Bezier";
this.lbl<FIELD>.LookAndFeel.UseDefaultLookAndFeel = false;
this.lbl<FIELD>.Margin = new System.Windows.Forms.Padding(1, 2, 1, 2);
this.lbl<FIELD>.MaximumSize = new System.Drawing.Size(74897, 25);
this.lbl<FIELD>.MinimumSize = new System.Drawing.Size(0, 25);
this.lbl<FIELD>.Name = "lbl<FIELD>";
this.lbl<FIELD>.Size = new System.Drawing.Size(<W>, 25);
this.lbl<FIELD>.TabIndex = <N>;
this.lbl<FIELD>.Text = "<캡션>";
this.lbl<FIELD>.UseMnemonic = false;
```

```csharp
this.txt<FIELD>._isKey = false;
this.txt<FIELD>.BindingField = "<FIELD>";
this.txt<FIELD>.EnterMoveNextControl = true;
this.txt<FIELD>.Location = new System.Drawing.Point(<X>, <Y>);
this.txt<FIELD>.Margin = new System.Windows.Forms.Padding(1, 2, 1, 2);
this.txt<FIELD>.MaximumSize = new System.Drawing.Size(74897, 25);
this.txt<FIELD>.MinimumSize = new System.Drawing.Size(0, 25);
this.txt<FIELD>.Name = "txt<FIELD>";
this.txt<FIELD>.Properties.Appearance.Font = new System.Drawing.Font("Pretendard GOV Variable", 10F);
this.txt<FIELD>.Properties.Appearance.Options.UseFont = true;
this.txt<FIELD>.Properties.AutoHeight = false;
this.txt<FIELD>.Properties.LookAndFeel.SkinName = "The Bezier";
this.txt<FIELD>.Properties.LookAndFeel.UseDefaultLookAndFeel = false;
this.txt<FIELD>.Size = new System.Drawing.Size(<W>, 25);
this.txt<FIELD>.TabIndex = <N>;
```

`_isKey = true` only on key controls (locked in edit mode). Other inputs = the text block plus (combo button = `Properties.Buttons.AddRange(…EditorButton(…ButtonPredefines.Combo)})`):

- `uxLookUpEdit`: combo button; `isUseCode = false`, `MainCode = "<code group>"`, `UseOrgdiv = false` (`true` per site); `Properties.DisplayMember = "NAME"`, `ValueMember = "CODE"`, `NullText = ""`, `PopupWidth = 227`, `TextEditStyle = Standard`. `MainCode` fills the list; other lists bind in code with `code.Bind`/`BindByOrg`.
- `uxDateEdit`: no `BindingField`; `EditValue = null`; `Margin(2, 3, 2, 3)`, `MaximumSize(57343, 25)`; `Properties.Appearance.Options.UseTextOptions = true` + `HAlignment = Center`; combo button on `Properties` and `Properties.CalendarTimeProperties`; `Properties.Mask.MaskType = DateTimeAdvancingCaret`; `Size(105, 25)`; first value in Load by `SetToDay(n)`.
- `uxSpinEdit`: `_isAllowBlank = true`, `isEnterBlock = true`, `_isPecentType = false` only if the target library's control has it; `Properties.AllowMouseWheel = false`; combo button; `DisplayFormat.FormatType`/`EditFormat.FormatType = Numeric`; `FormatString` (`N0` …) only on request.
- `uxButtonEdit`: its button line.
- `uxCheckEdit`: `_isAllowBlank = true`, `Properties.Caption`, `NullStyle = Unchecked`, `ValueChecked = "Y"`, `ValueUnchecked = "N"` (strings, never `true`/`1`); no Location, Margin, Maximum/MinimumSize or AutoHeight lines; `Size(<W>, 20)`.

## Containers

Inputs sit in `uxPanel` (`pn<Role>`, `BorderStyle = NoBorder`), titled groups in `uxGroupControl` (`grp<Role>`, `_isGrpEdit = false`), areas split by `SplitterControl`. Lock per container ([behaviors](behaviors.md)). Changing defaults of existing controls: csharp [designer](../../csharp/references/designer.md).
