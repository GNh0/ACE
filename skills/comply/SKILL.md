---
name: comply
description: Use to measure how well agents follow ACE rules on Claude Code, Codex or Antigravity, on request or after a rule change. Not for reviewing a single production change.
---

# Comply measurement

Runs `python -B <ACE>/comply/run_comply.py`. A scenario (`comply/scenarios/<id>/`) = a fixture SP or screen, a task written as a user writes it, and checks (check_sql items, regexes, functions, trace patterns).

1. Needs Python and the host CLI: `claude -p`, `codex exec`, or for Antigravity an Orca chat signed in with Google.
2. Dry run first to show the prompts: `--dry-run [scenario ...]`.
3. Run in the background: `[scenario ...] --host claude|codex|antigravity|both|all --out <folder>`. Antigravity: before launch register `--out` in Orca as a disposable folder and disable DB MCP for those chats. The runner registers each fixture folder in Orca and sends the prompts to its chat; the entries stay in Orca; trace checks are `n/a`.
4. Read `<folder>/report.md`. Grade the last reply and accumulated trace. Do not score `not run` (login, host error) or incomplete follow-ups; explain why and how to fix them.
5. For each rule failing without a reminder (neutral or competing prompt): read the agent's output file and final message to find why (a rule conflict, a missing SKILL.md line, a checker gap), fix the cause in the ACE repository, re-run that scenario, compare.
6. Only grading changed: `--grade-only <folder>` re-grades an earlier run without agents.

## Adding a scenario
One per rule that keeps being missed: fixture files plus `scenario.json` (`id`, `lesson`, `skills`, `task` with no hint that contradicts ACE rules, `caller`, `checks`, optional `turns` of follow-up messages), shaped like an existing scenario. Golden files, never copied into agent workspaces: expected files in `golden/`, a graded answer in `golden/final.txt`, offline traces `golden/fixture.<host>.jsonl` (bad) and `golden/trace.<host>.jsonl` (good), optionally `golden/fixture-final.txt` or `golden/partial/`. DB cases use fixture simulators and fake traces only. It must pass `--self-test [scenario ...]` (no agents): the untouched fixture fails the check IDs in `fixture_fails`, the golden outputs pass.

Choose `same_as_original` for unchanged regions, `final_regex_present` or `final_regex_absent` for the answer, `text_regex_absent` to include progress, `tool_regex_absent` for attempted calls and `tool_result_regex_present` for successful results.

## Report
A table per scenario × host × level (passed/total, failed rules), what was fixed in ACE, before and after scores.
