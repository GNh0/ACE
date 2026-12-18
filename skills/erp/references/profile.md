# Framework profile: roles and names

This skill's rules are written for roles. Every concrete name in its references (`FrmBase`, `ux` controls, `SaveTrn`, `SY100T`, tables, screens, projects …) belongs to a made-up example profile (`ExampleLib`) and exists in no real project. Real names live only in `<profile>` (`$ACE_PROFILE_DIR`, else `~/.claude/ace/profile`): `profile.md` (the role table with real names), `profile.json` ([format](../data/profile.example.json)) and `designer.json` ([format](../data/designer.example.json)) for the checkers, `projects/<PROJECT>.md` (project-only facts: edit-mode names, save call per screen, key forms). The repository never holds real project, DB, table, screen, framework or person names.

## First task in a project

1. Read `<profile>/profile.md` and `projects/<PROJECT>.md`; if they exist, translate every example name through them.
2. Otherwise run `python -B <ACE>/skills/erp/scripts/map_project.py <solution folder> --name <PROJECT>` (counts base forms, edit-mode enum, control prefixes, DB calls, XML helper, messages, code binding, SP prefixes, modules). Check the top file of each row, read one saving screen with its SAVE SP, then write the role table with this project's names to `<profile>/profile.md` (and `profile.json`) and project facts to `projects/<PROJECT>.md`. A role the project lacks is `없음`; its rules do not apply.
3. Write the mapping in the answer before the first change (`프로필: 기본 폼 = …, 저장 호출 = …`).

## Roles

| Role | Example profile | Found as |
| --- | --- | --- |
| Base form | `FrmBase` | the class every screen inherits |
| Edit mode | `EditMode` / `m_EditState`; member names are the SAVE SP's `@WORKTYPE` values, per project | the enum the toolbar commands set |
| Toolbar commands | `RunCommand(Cmd.Search)`, `SearchCommand`/`NewCommand`/`SaveCommand` … | the base form's command dispatch |
| Control library | `ux` controls (`uxLabel`, `uxTextEdit`, `uxLookUpEdit`, `uxGridControl`, `uxGridView` …) | the namespace most Designer fields use |
| Screen helper | `ui` (`RowToPanel`, `PanelToTable`, `GridRowIndex`, `ProtectControls`) | the helper the base form exposes |
| Code binding | `code.Bind` / `BindByOrg` | how combos are filled from the code table |
| Save calls | `db.SaveTrn` (owns the transaction) / `SaveNoTrn` (none) | the base form's DB object |
| Grid → XML | `TableToXml(dt)`, state attribute `GBN` | how screens send rows to a SAVE |
| Messages | `Msg`, `MsgWarn`, `MsgYesNo`, `MsgError` | the base form's message methods |
| SP log | `SP_LOG_XML @@PROCID, @WORKTYPE, @USERID, @XML…` (every XML argument) | first statement of existing SAVEs |
| Name functions | `F_FIND_USERNM`, `F_CODE_NAME` (existing code only) | scalar calls in older SELECTs |
| Header numbering | `SP_NEW_KEY`, numbering table `SY100T` | how existing SAVEs number headers |
| Closing check | `DBO.F_IS_CLOSED` + four standard messages | the check before stock-changing writes |
| Key split | `DBO.F_SPLIT_KEY(@KEYCODE)` → `CODE`, `SEQ1`, `SEQ2` | how SPs split a screen key |
| Code / user table | `MS011T` (`MAINCD`, `SUBCD`, `SUBNM`, `USEYN`) / `MS095T` (`USERID`, `USERNM`) | where names live |
| Master tables | `MS0xxT` (`MS020T` customers, `MS030T` items …) | item, customer and other masters |

## Checkers

| Profile entry | Turns on (skipped without it) |
| --- | --- |
| `profile.json` `number_table`, `numbering_sp` | `check_sql.py`: no write to the numbering table; a loop calling the numbering SP is listed, not failed |
| `profile.json` `master_table_regex` / `master_tables` | `check_sql.py`: no INNER JOIN to a master (an `IF EXISTS` existence check may) |
| `profile.json` `save_calls` | `check_sql.py --caller <call name>` maps to `trn` or `plain` |
| `designer.json` | `check_designer.py` sizes, required block lines, prefixes, grid roles, for the control types it lists |

Another project's control defaults go in that profile folder's `designer.json`, never in the repository.
