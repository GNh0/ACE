---
name: style
description: Use to derive a user's SQL and C# coding conventions from an existing project or DB that serves as the style baseline, and to turn them into ACE rules. Not for editing a single screen or SP.
---

# Style analysis

Turns a baseline codebase into ACE rules (user's words > counts > guesses). Follow [work](../work/SKILL.md). Stop at the stage asked for: analysis only (steps 1-4, read-only, no ACE edit), rule change (steps 1-6, in the ACE repository, never an installed plugin folder), release (separate, only as [CONTRIBUTING](../../CONTRIBUTING.md) allows).

1. Find the baseline in source first: target folder, recent SP headers (`AUTHOR: <name>`), git history, `~/.claude/ace/profile/`. Ask only when several candidates remain or source cannot settle the project, DB or author. Exclude AI-generated code unless asked; where old and new differ, newest wins.
2. List the objects. SQL: a read-only `SELECT` (fine on a live DB) over `sys.sql_modules` joined to `sys.objects` for name, create and modify dates and definition length, `WHERE M.definition LIKE '%AUTHOR%<name>%'`. Screens: matching `<code>.cs`/`.Designer.cs` pairs; `python -B <ACE>/skills/erp/scripts/map_project.py <solution>` for framework names.
3. Count. Local SP files: `python -B <ACE>/skills/sql/scripts/mine_style.py <folder> [--author <name>]` (`rule` / `dont` / `ask`). DB-only definitions: batches by module (10-15 SAVE SPs or 20-30 SELECT SPs) to read-only subagents that read `SELECT OBJECT_DEFINITION` and report `CONFIRMED`, `CONTRADICTS`, `MISSING`, `INCONSISTENT` with counts and `name: excerpt` evidence; one subagent for screens.
4. Merge. Keep user-decided rules; classify clear patterns (`rule` / `dont`); project-only facts (mode names, call kinds) go to `~/.claude/ace/profile/projects/<PROJECT>.md`; clear slips (a debug `SELECT`, `MODIP = @USERID`) become "don't" plus checker candidates; queue the splits. Analysis only: report and stop.
5. Ask the splits: short options with both forms and counts, at most 4 per round, in Korean; apply each answer at once.
6. Write each rule in its one home; add checker items verified against the baseline (no failure on its original lines) and comply scenarios for recurring misses; run the tests and `check_public.py`.

Report: counted objects and author (how identified), stage completed, ACE changes or candidates (rules, checker items, project facts), the user's decisions, open items.
