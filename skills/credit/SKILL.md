---
name: credit
description: Route a single Claude Code task to the organization's API credit before the subscription. Use when the ACE credit hint notifies that credit is available or when the user asks to spend API credit ("크레딧 먼저 써", "API 크레딧으로"). Not for multi-piece tasks across files or hosts (use dispatch) or quick context-bound answers.
metadata:
  version: 7.0.0
---

# ACE credit

Reply to the user in Korean. Precedence: user instruction > same-role sibling files in the target project > ACE rules > general habits (SQL exception: user's SQL layout rules win; target sibling wins for structure/approach).
Keep orchestration on the subscription and send real work through `credit_run.py run`. `ACE_CREDIT=off` disables credit routing.

Script: `python -B <ACE>/skills/credit/scripts/credit_run.py <status|setup|run|ledger>`.
Local settings (never in the repo): `~/.claude/ace/credit.json` (`anthropic_key_var`, `openai_vault`, `models`, `notes`). Read it when present.

## Decision table

Run `status` first and branch on `route`:

| `route` | Action |
| --- | --- |
| `here (this is a credit-first child run …)` | Do the work directly; never call `run`. |
| `credit` | Run Steps 1–4 below. |
| `subscription (no usable key: run setup)` | If the user asked for credit or key setup, read [setup](references/setup.md) (open the key page directly if they already asked for setup, else offer once per session); otherwise do the work here silently. |
| `subscription (credit exhausted)` | Do the work here; state `"크레딧 소진(재시도: <retry_credit_after>)"` once. |

## Steps

1. Keep here only work requiring this conversation's context, live-DB changes requiring user approval, or a read-only question answered in one turn. Tasks splitting across files or fitting Codex/Antigravity go to [dispatch](../dispatch/SKILL.md) (`"billing": "auto"`).
2. Write a standalone brief in the scratchpad: user request verbatim, decisions made here, target files/folders, done criteria, named ACE skills, and `"report in Korean: what changed, files, verification"`.
3. Run `run --brief <file> --cwd <project> --model <model>` (add `--plan` for read-only analysis; `--add-dir <folder>` for external folders and `<ACE>` when running checkers; run long tasks in background). Model: `models` in `credit.json` if set, else `opus` (edits), `sonnet` (judgment checks), `haiku` (simple find/check).
4. Inspect the JSON (`route`, `result.mode`, `result.result`, `result.cost_usd`, `result.usage`, `credit_attempt`). Verify changed files/diffs yourself before reporting. If `route: credit, failed`, read `error` and fix the brief or finish here (not re-run automatically).

## Report (Korean)

- Trailing line rule — base this on **actual billing evidence** (`cost_usd` or recorded API token usage), never on the `route` string alone:
  - Numeric `cost_usd` recorded on a credit call (`result.mode == "credit"` or `credit_attempt.cost_usd` after fallback): write `처리: 크레딧 $<cost>` (note fallback if the final run used subscription).
  - Credit already marked exhausted before calling the API (`route == "subscription"` with `credit_attempt: null` and `reason` indicating credit exhausted): write `처리: 구독(크레딧 소진)` (never `과금 미확인`, because no credit call was attempted).
  - Credit call attempted (`result.mode == "credit"` or `credit_attempt` present) with no recorded `cost_usd` and no confirmed zero charge (e.g. failed/rejected with `cost_usd: null`): write `처리: 과금 미확인`.
  - Other pure subscription runs (`route == "subscription"` with `credit_attempt: null` and not credit-exhausted): omit the `처리:` line completely.

Read [setup](references/setup.md) only when `status` reports `key: missing`/`invalid` or when checking fallback/ledger behavior.
