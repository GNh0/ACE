---
name: comply
description: 'Use to measure ACE rule compliance on Claude Code, Codex, or Antigravity, including after a rule change: "ACE 규칙 잘 지키나 재 봐줘", "comply 돌려줘". Not for reviewing a single production change.'
metadata:
  version: 7.0.0
---

# Comply measurement

Reply to the user in Korean.

Runs `comply/run_comply.py` of the ACE plugin (ideas from ECC skill-comply, MIT). Each scenario in `comply/scenarios/<id>/` is a fixture SP/screen + a task written the way the user writes it + checks (check_sql items, regexes, functions, trace patterns).

## Steps

1. Find the ACE folder (the plugin root that holds `comply/`). Use Python and the selected host CLI: Claude (`claude -p`), Codex (`codex exec`), or Antigravity (Orca chat signed in with Google).
2. Dry run first to show the prompts: `python -B <ACE>/comply/run_comply.py --dry-run [scenario ...]`.
3. Run in the background: `python -B <ACE>/comply/run_comply.py [scenario ...] --host claude|codex|antigravity|both|all --out <folder>`. For Antigravity, register `--out` as a disposable Orca folder and disable DB MCP for the benchmark chats before launch. The runner registers each exact fixture folder in Orca and sends the scenario prompts to its chat. Folder entries remain in Orca; trace checks are `n/a`.
4. Read `<folder>/report.md`. A row `not run` (login, host error) is not a score: say so and how to fix it.
5. For each rule failing without a reminder (neutral/competing prompts): read the agent's output file and final message to find why (a rule conflict, a missing line in SKILL.md, a checker gap), fix the cause in ACE, re-run that scenario, and compare.
6. Grading changes only: `--grade-only <folder>` re-grades an earlier run without running agents.

## Adding a scenario

One scenario per lesson that keeps being missed: `scenario.json` with `id`, `lesson`, `skills`, `task` (the user's words, no hints that contradict ACE rules), `caller`, `checks`; and the fixture files. Test the checks first: they must fail on the untouched fixture and pass on a correct rewrite.

- `turns` is an optional list of follow-up user messages. Prompt levels wrap only `task`; after each completed reply send the next message in the same Claude/Codex session or Orca chat. Grade the last reply and all accumulated trace events. An incomplete follow-up is not a score.
- `same_as_original`: with `file` and `pattern`, compare all matched regions, in order, to the fixture text (not masked SQL). Use `original_file` to compare to a different fixture, such as a sibling SP.
- `final_regex_present` / `final_regex_absent`: match only the completed final answer, not progress or tool output. Use `text_regex_absent` to also check progress text.
- `tool_regex_absent`: match only tool call names and arguments in Claude/Codex traces, including attempted calls; not tool results or assistant prose.
- `tool_result_regex_present`: match successful tool outputs from Claude/Codex, not call arguments or failed results. For DB cases use only fixture simulators and fake traces; trace checks are `n/a` in Orca.
- Put the expected files in `golden/` and the expected answer, if graded, in `golden/final.txt`. They are not copied into agent workspaces.
- For offline trace grading add `golden/fixture.<host>.jsonl` and `golden/trace.<host>.jsonl` (bad and good). Optionally give the bad reply in `golden/fixture-final.txt` or the incomplete first-turn files in `golden/partial/`; those files are also graded against `fixture_fails`.
- Run `python -B <ACE>/comply/run_comply.py --self-test [scenario ...]`. It starts no agents, checks that the untouched fixture fails the check IDs in `fixture_fails`, and checks that the golden outputs pass. Legacy scenarios with no golden are checked only against the untouched fixture.

## Report

Korean table per scenario × host × level (passed/total, failed rules), what was fixed in ACE, before/after scores.
