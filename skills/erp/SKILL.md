---
name: erp
description: Use together with sql or csharp before building or changing a business-system (ERP, MES, smart factory) screen or SP — base forms, save calls, screen ↔ SP contracts, numbering, closing, keys, code names, stock moves, project facts from the local profile ("화면 만들어줘", "저장 SP", "채번", "마감 체크"). Not for format-only SQL cleanup ("서식만", "줄만 맞춰").
---

# Business-system layer: framework roles, domain, projects

This layer sits below [sql](../sql/SKILL.md) and [csharp](../csharp/SKILL.md) (their self-checks still apply) and only adds to them. Follow [work](../work/SKILL.md); what to change per task type is its [task-type table](../work/SKILL.md#scope). Open only the references the table names, one at a time.

## Start

1. Read [lessons](references/lessons.md) and the local `erp.md` record.
2. Map the framework: read the local profile `~/.claude/ace/profile/profile.md` and `projects/<PROJECT>.md` there; a project without one gets a role mapping first ([profile](references/profile.md)). Names in the references (`FrmBase`, `ux` controls, `SaveTrn`, `SP_NEW_KEY` …) are a made-up example profile: translate them through the local profile, never write them into real code.

| Task | Read |
| --- | --- |
| New SELECT SP, SP header | [sp-skeleton](references/sp-skeleton.md) |
| New SAVE SP | [sp-save](references/sp-save.md), [common-sp](references/common-sp.md) |
| Closing, numbering, display keys, names | [common-sp](references/common-sp.md) |
| SAVE transaction, null arguments | [save-call](references/save-call.md) |
| Screen ↔ SP contract table, rollback-test XML | [contract](references/contract.md) |
| New list + detail screen | [screen-skeleton](references/screen-skeleton.md), [controls](references/controls.md) |
| Add controls | [controls](references/controls.md) |
| Save, delete, header + detail | [save-flow](references/save-flow.md), [behaviors](references/behaviors.md) |
| Upload template or import | [upload templates](references/save-flow.md#upload-templates), [XML schema](references/contract.md#xml-schema) |
| Migrating a screen and its SPs | [screen migration](references/contract.md#screen-migration) |
| Event or method per behavior | [behaviors](references/behaviors.md) |
| Map a new project's framework (roles → names) | [profile](references/profile.md) |
| Current profile's binding, XML and DB calls (`RowToPanel`, `TableToXml`, `SaveTrn` …) | [framework](references/framework.md) |
| Stock moves or opening balances | [domain-erp](references/domain-erp.md) |
| Changing an existing SP: parameters, result columns, rows written, numbering keys or `RAISERROR` conditions | [contract](references/contract.md#impact-before-changing-an-sp) |

## Always-keep rules

(c) = checked by `check_sql.py` / `check_designer.py`. Names in parentheses are the example profile; use the project's mapped name ([profile](references/profile.md)).

- Code names JOIN the code table (`MS011T`); user names JOIN the user table (`MS095T`), one JOIN per name; no new name-function calls. Existing function calls follow the task-type table. [common-sp](references/common-sp.md#name-lookup)
- Composite keys: `NUM + '-' + CONVERT(VARCHAR(10), SEQ…)`; the row's own key is `KEYCODE`, a referenced number `<FAMILY>NUMS`; parts are returned too; split with the key-split function (`F_SPLIT_KEY`); the grid shows the key, part columns stay hidden (no Visible line). [keys](references/keys.md)
- (c) Header numbers only via the numbering SP (`SP_NEW_KEY`), never by writing its table. [common-sp](references/common-sp.md#sp_new_key)
- The transaction follows the caller: when the save call owns it (`SaveTrn`) the SP has none; a call without one (`SaveNoTrn`), or a caller you cannot find, keeps the SP transaction. [save-call](references/save-call.md#transactions), [save-flow](references/save-flow.md#saving-rules)
- Arguments the screen may send as `null` get `= NULL`. [save-call](references/save-call.md#arguments-the-screen-may-pass-as-null)
- Match serialized XML names to `OPENXML` exactly, including case. [contract](references/contract.md#xml-schema)
- Use the project's control per role (`u_…`) and keep its defaults. [controls](references/controls.md#choosing-a-control)
- (c) Sizes match the neighboring controls, not one shrunk width; labels right-aligned; no overlap; height 25 unless the user asked for another. [controls](references/controls.md#size-and-placement)
- (c) Whole Designer block, prefixes. [controls](references/controls.md#designer-blocks)
- Command and value-change handlers check the edit mode (`m_EditState`) first. [behaviors](references/behaviors.md#inputs)

## Self-check

Run the sql and csharp checkers yourself (a host hook may not run); they cover the profile items: `check_sql.py --caller trn|plain|unknown` from the real call (caller owns the transaction / has none / not found), and `check_designer.py` with the profile's control defaults (skipped for other control libraries).
