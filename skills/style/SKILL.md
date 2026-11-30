---
name: style
description: Extract a user's SQL and C# coding conventions from a reference codebase and update ACE rules. Use when setting a style baseline from an existing project or DB ("스타일 분석해줘", "이 프로젝트 패턴 파악해줘", "내가 만든 SP 기준으로 규칙 맞춰줘"). Not for editing a single screen or SP.
metadata:
  version: 7.0.0
---

# Style analysis

Reply to the user in Korean. Precedence: user instruction > same-role sibling files in the target project > ACE rules > general habits.
Turns a reference codebase into ACE rules (user words > counts > guesses). Follow [work](../work/SKILL.md).

## Stages

Separate **analysis**, **rule change**, and **release** — stop at the stage the user asked for:

| Stage | Trigger | What runs |
| --- | --- | --- |
| 1. Analysis (read-only) | "스타일 분석해줘", "이 프로젝트 패턴 파악해줘" | Steps 1–4; report candidates without editing ACE rules |
| 2. Rule change | "내가 만든 SP 기준으로 규칙 맞춰줘", explicit rule-update request | Steps 1–6 (edit rules, checkers, comply scenarios; run tests + `check_public.py`) |
| 3. Release | Separate step; only in a user-started ACE dev task or with explicit release approval (`CONTRIBUTING.md`) | Version bump, commit, push `main` / fast-forward `release`, update plugins |

## Steps

1. **Find the reference in source first.** Inspect the target folder, recent SP headers (`AUTHOR: <name>`), git history, and `~/.claude/ace/profile/` to identify the reference project/DB and author before asking. Ask the user only when multiple candidates exist or source files cannot settle which project/DB or author is the baseline (exclude AI-generated code unless asked; newest code wins when old and new differ).
2. **List the objects.** SQL (read-only `SELECT` on live DB): `SELECT O.name, O.create_date, O.modify_date, LEN(M.definition) FROM sys.sql_modules M INNER JOIN sys.objects O ON O.object_id = M.object_id WHERE M.definition LIKE '%AUTHOR%<name>%'`. Screens: matching `<code>.cs`/`.Designer.cs` pairs; run `skills/erp/scripts/map_project.py <solution>` for framework names.
3. **Count.** Local SP files: `python <ACE>/skills/sql/scripts/mine_style.py <folder> [--author <name>]` (`rule` / `dont` / `ask`). DB-only definitions: split by module (10–15 SAVE SPs or 20–30 SELECT SPs per batch) across read-only subagents using `SELECT OBJECT_DEFINITION` to report `CONFIRMED`, `CONTRADICTS`, `MISSING`, and `INCONSISTENT` with counts and `name: excerpt` evidence; use one subagent for screens.
4. **Merge (end of Stage 1).** Keep user-decided rules; classify clear code patterns (`rule`/`dont`); separate project-specific facts (mode names, call kinds → `~/.claude/ace/profile/projects/<PROJECT>.md`); flag clear slips (debug `SELECT`, `MODIP = @USERID`) as "don't" + checker candidates; queue splits to ask. If the user asked for analysis only, report here and stop.
5. **Ask splits (Stage 2).** Present short options with both forms and counts (at most 4 per round, in Korean); apply each answer immediately.
6. **Write rules and checks (Stage 2).** Write each rule in its single home (`work` Compound), add regex checker items verified against the reference (zero original-line failures), add comply scenarios for recurring misses, and run tests + `check_public.py`. Keep version bump and release in Stage 3 (`CONTRIBUTING.md`).

## Report (Korean)

Summarize: counted objects and author (how identified), stage completed (analysis / rule change / release), ACE changes or candidates (rules, checker items, project facts), user decisions, and open items.
