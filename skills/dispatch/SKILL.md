---
name: dispatch
description: Split development work into disjoint pieces across Claude Code, Codex, and Antigravity (via Orca), route by task kind and headroom, and verify every returned diff. Use when the user asks to split or delegate ("나눠서 시켜줘", "코덱스한테 맡겨", "안티그래비티한테 맡겨") or when another host or model fits a piece better than the current host. Not for quick context-bound answers or single-file edits kept here.
metadata:
  version: 7.0.0
---

# ACE dispatch

Reply to the user in Korean. Precedence: user instruction > same-role sibling files in the target project > ACE rules > general habits.
Split tasks across **Claude Code**, **Codex**, and **Antigravity** (equal workers), verify every diff, and report results.
Script: `python -B <ACE>/skills/dispatch/scripts/dispatch.py <usage|skills|models|run|orca-launch|collect|review|ledger|whoami>`

## 1. Read usage

Run once per task (in background): `dispatch.py whoami`, `credit_run.py status` ([credit](../credit/SKILL.md)), `dispatch.py skills` (live per-host skills; never route from memory), `dispatch.py usage` (local commands, no model turns) and `dispatch.py models` (current tier table). Move multi-file or Tier 1–2 pieces off any host with ≥ 85% used on any window or status `unknown`.

## 2. Split

Follow [work](../work/SKILL.md). Each piece gets:
- `tier`: required `1`–`4`; `dispatch.py` fills `model` from `~/.claude/ace/models.json` (else the defaults below), swaps a configured model the host no longer lists for the nearest one of the same tier (reported), warns when an explicit `model` disagrees, and refuses models the host does not list.
- `kind` (optional, e.g. `feature`, `review`, `edit`, `lookup`; default `edit` / `read-only`): the ledger records it for `models --stats`.
- `files`: disjoint paths/globs inside `dir` for editing pieces (`read_only: true` needs none). Never mix a read-only Orca piece with editing pieces in the same, parent, or child `dir` in one plan.
- Standalone `prompt`/`prompt_file`: goal, files, named ACE skills/references, done criteria (the worker never sees this chat).
- `needs_db: false` unless DB reads are required; live-DB writes are never dispatched (Orca briefs forbid DB tools).
- Keep single-file edits touching ≤ 20 lines, context-bound pieces, or same-file edits here unless `"allow_self": true` or Claude credit billing applies.

## 3. Choose tier, host, model

Pick the **tier** by the work, the host by kind (host-only skills go to that host) and headroom, then the host's model for the tier. Within a tier, prefer the host/model with the better recent record (`dispatch.py models --stats`; `run` prints a `ROUTING:` line when another host is clearly better). **Antigravity runs via Orca only** (`"via": "orca"`); headless `agy -p` is refused.

| Tier | Work | Claude | Codex | Antigravity (`via: orca`) |
| --- | --- | --- | --- | --- |
| 1 | Very complex work, analysis, review, planning | `claude-opus-5-5` high | `gpt-6.2-astra` high | `gemini-4-carbon-high` |
| 2 | Coding with volume that must be precise | `claude-opus-5-5` | `gpt-6.2-sol` high | `gemini-4-neon-high` |
| 3 | Easy edits, everyday debugging | `claude-sonnet-5-5` | `gpt-6.2-sol` medium | `gemini-4-hydrogen-medium` |
| 4 | Simple lookups, questions, read-only batches | `claude-haiku-5-5` | `gpt-6.2-sol` low | `gemini-4-hydrogen-low` |

These are built-in defaults; `models.json` (written by `models --refresh` from leaderboard scores and host lists) wins. When `run` prints a `MODELS:` line (tier file older than 7 days, or a host lists a model with no tier), run `dispatch.py models --refresh` before routing, then `models --map <host> <model> <tier> --why "<evidence>"` for anything still unmapped. Never overwrite `"pinned": true` entries. Sources, bands and rules: [models](references/models.md).

| Piece kind | Tier | First choice | Alternatives |
| --- | --- | --- | --- |
| Multi-file feature, refactor, migration | 2 | Codex | Antigravity, Claude |
| ACE rules, style-strict SP, complex analysis | 1 | Claude | Antigravity, Codex |
| Self-contained edit / execution piece | 3 | Codex or Antigravity | Claude |
| Read-only batch (find, list, summarize) | 4 | Claude (credit) | Codex, Antigravity |
| Diff review, second opinion, planning (read-only) | 1 | A host other than the writer | Orchestrator (when it did not write it) |
| Host-only skill (`dispatch.py skills`) / Image gen | 1–4 | The host owning the skill, `"skills": ["<name>"]` | — |

## 4. Run

Write `plan.json` (`task`, `decisions`, `cwd`, `pieces` with `"tier"`). Read [runner](references/runner.md) for `billing`, `via: orca`, `resume`, context block and Orca launch/collect steps.
1. `dispatch.py run plan.json --dry-run`: check tiers, listed models, billing route (`크레딧` / `OpenAI API` / `구독`), hosts, disjoint scopes, commands, and any `MODELS:`/`ROUTING:` line.
2. `dispatch.py run plan.json --out <folder>` in background (do not poll).
3. `via: orca` pieces: `agy` → `dispatch.py orca-launch <out> <id>`; `claude`/`codex` → `orca orchestration worker-start`; wait for `done` with a non-empty report, then `dispatch.py collect` ([runner](references/runner.md#via-orca-via-orca)).

## 5. Check every returned diff

Accept a piece only after: `status == done` (`scope-violation` → revert/explain outside-scope edits first); cross-review by a platform other than the writer (skip only for single-file changes of ≤ 20 changed lines with no logic or contract change, stating why); `diff.patch` read whole; [review](../review/SKILL.md) + `check_sql.py`/`check_designer.py` (`--original` from `a/`); SQL verification here; then `dispatch.py review <out> <id> "통과" | "수정 후 통과" | "반려 (이유)"` (feeds `models --stats`).

## 6. Report (Korean)

| 조각 | 호스트 (via) / 티어 / 모델 / 추론 | 결제 | 결과 | 변경 파일 | 토큰 | 검사 | 세션 |
| --- | --- | --- | --- | --- | --- | --- | --- |
| id: one-line job | codex (cli) / T2 / gpt-6.2-sol / high | 구독 | done 312s | `A.cs` | 48,120 (…) | 통과 (…) | `codex resume <id>` |

Trailing `처리:` line from billing evidence only ([runner](references/runner.md#billing)). Also report: log path, post-run `dispatch.py usage`, items redone here, unverified items. Lessons: [references/lessons.md](references/lessons.md) (override rules above).

## Self-check

- [ ] `usage`, `skills`, `models`, `credit` read; every piece has `tier` 1–4 and a host-listed model; no multi-file or Tier 1–2 piece on a host with ≥ 85% used or `unknown`; `agy` uses `via: orca`; any `MODELS:` line handled
- [ ] Disjoint scopes; dry-run passed; no live-DB writes; `decisions` written; Orca launch/done verified, `git status` checked after read-only `agy`
- [ ] Cross-platform review done (or ≤ 20-line skip stated), `diff.patch` read, checkers (`ACE-CHECK`) run, `review` recorded, report table complete
