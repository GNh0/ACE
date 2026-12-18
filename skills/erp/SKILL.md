---
name: erp
description: Use together with sql or csharp when the target project is a framework project in the local ACE profile (a business system such as ERP or MES on an in-house base form) and you build or change its screens or SPs - save calls, screen-SP contracts, numbering, closing checks, composite keys, code and user names, stock moves. Not for SQL layout work that must leave results unchanged, projects without an in-house framework, or questions that change no file.
---

# Business-system layer

Adds to [sql](../sql/SKILL.md) and [csharp](../csharp/SKILL.md); their rules and self-checks still apply. Scope per task type: [work](../work/SKILL.md#scope).

## Start

1. Read `<profile>/profile.md` and `<profile>/projects/<PROJECT>.md` (`<profile>` = `$ACE_PROFILE_DIR`, else `~/.claude/ace/profile`). No profile for this framework project yet: map it first ([profile](references/profile.md)).
2. Every concrete name in the references (`FrmBase`, `ux…`, `SaveTrn`, `SP_NEW_KEY`, `MS011T` …) is a made-up example profile: translate it through the local profile, never write it into real code.

| When the task involves | Read |
| --- | --- |
| A SELECT SP, any SP header, code or user names in a query | [sp-select](references/sp-select.md) |
| A SAVE SP: skeleton, transaction, null arguments, numbering, closing check | [sp-save](references/sp-save.md) |
| Composite keys: build, name, split, grid, screen | [keys](references/keys.md) |
| Checking screen against SP, XML a screen sends, changing an existing SP, migrating a screen | [contract](references/contract.md) |
| A new screen, its save and delete flow, button actions, business checks, upload templates | [screen](references/screen.md) |
| Which event or common method a behaviour uses, locking, shared popups | [behaviors](references/behaviors.md) |
| Adding, naming or sizing controls, Designer blocks | [controls](references/controls.md) |
| How the profile binds panels, builds XML, calls the DB | [framework](references/framework.md) |
| Stock moves, paired issue and receipt rows, opening balances | [domain-erp](references/domain-erp.md) |
| No local profile yet, role names, the checkers' profile files | [profile](references/profile.md) |

## Self-check

Run both yourself (a host hook may not run): `python -B <ACE>/skills/sql/scripts/check_sql.py <file> --caller trn|plain|unknown` (caller owns the transaction / has none / not found; the profile's call name also works) and `python -B <ACE>/skills/csharp/scripts/check_designer.py <file>` (control-library items need the local `designer.json`).
