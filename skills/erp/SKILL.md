---
name: erp
description: Use together with sql or csharp for a framework project (a business system such as ERP or MES on an in-house base form, mapped in the local ACE profile or being mapped now) when you build, change or review the contract of its screens or SPs - save calls, screen-SP contracts, numbering, closing checks, composite keys, code and user names, stock moves. Not for SQL layout work that must leave results unchanged, projects without an in-house framework, or questions that only explain code.
---

# Business-system layer

Adds to [sql](../sql/SKILL.md) and [csharp](../csharp/SKILL.md); their rules still apply, and run their self-checks with their documented arguments. Scope per task type: [work](../work/SKILL.md#scope).

## Start

1. Read `<profile>/profile.md` and `<profile>/projects/<PROJECT>.md` (`<profile>` = `$ACE_PROFILE_DIR`, else `~/.claude/ace/profile`). A confirmed framework project without its mapping: establish it first with [profile](references/profile.md); apply the role rules only after mapping.
2. Every concrete name in the references (`FrmBase`, `ux…`, `SaveTrn`, `SP_NEW_KEY`, `MS011T`, tables, screens, projects …) belongs to a made-up example profile (`ExampleLib`) and exists in no real project: translate it through the local profile, never write it into real code.

| When the task involves | Read |
| --- | --- |
| A SELECT SP, any SP header, code or user names in a query | [sp-select](references/sp-select.md) |
| A SAVE SP: skeleton, transaction, null arguments, numbering, closing check | [sp-save](references/sp-save.md) |
| Composite keys: build, name, split, grid, screen | [keys](references/keys.md) |
| Checking or reviewing screen against SP, XML a screen sends, changing an existing SP, migrating a screen | [contract](references/contract.md) |
| A new screen, its save and delete flow, button actions, business checks, upload templates | [screen](references/screen.md) |
| Which event or common method a behaviour uses, locking, shared popups | [behaviors](references/behaviors.md) |
| Adding, naming or sizing controls, Designer blocks | [controls](references/controls.md) |
| How the profile binds panels, builds XML, calls the DB | [framework](references/framework.md) |
| Stock moves, paired issue and receipt rows, opening balances | [domain-erp](references/domain-erp.md) |
| No local mapping yet, role names, the checkers' profile files | [profile](references/profile.md) |
