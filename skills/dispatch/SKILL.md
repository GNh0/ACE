---
name: dispatch
description: Split development work into disjoint pieces across Claude Code, Codex, and Antigravity (via Orca), route by task kind and headroom, and verify every returned diff. Use when the user asks to split or delegate ("나눠서 시켜줘", "코덱스한테 맡겨", "안티그래비티한테 맡겨") or when another host or model fits a piece better than the current host. Not for quick context-bound answers or single-file edits kept here.
metadata:
  version: 7.0.0
---

# ACE dispatch

Reply to the user in Korean. Precedence: user instruction > same-role sibling files in the target project > ACE rules > general habits (SQL exception: user's SQL layout rules win; target sibling wins for structure/approach).
Split tasks across **Claude Code**, **Codex**, and **Antigravity** (equal workers), verify every diff, and report results.
Script: `python -B <ACE>/skills/dispatch/scripts/dispatch.py <usage|skills|models|run|orca-launch|collect|review|ledger|whoami>`

## 1. Read usage
Run once per task (in background): `dispatch.py whoami`, `credit_run.py status` ([credit](../credit/SKILL.md)), `dispatch.py skills` (live per-host skills; never route from memory), `dispatch.py usage` (no model turns), and `dispatch.py models`. `run` moves `billing: auto` pieces off a host with a window ≥ 85% (Tier 1–2 also on `unknown`) and Claude pieces off a Claude orchestrator while the credit is exhausted, printing `ROUTING:`; `"host_fixed": true` keeps a piece.

## 2. Split
Follow [work](../work/SKILL.md). Each piece gets:
- `tier` (`1`–`4`, required) and optional `kind` (`feature`, `review`, `edit`, `lookup`; recorded for `models --stats`). `dispatch.py` resolves `model` from `~/.claude/ace/models.json` (else defaults below), swaps unlisted models to the nearest same-tier model, warns on tier disagreement, and refuses unlisted explicit models.
- `files`: disjoint paths/globs inside `dir` for editing pieces (`read_only: true` needs none; never mix a read-only Orca piece with editing pieces in the same/parent/child `dir`).
- Standalone `prompt`/`prompt_file` (goal, files, ACE skills/refs, done criteria) and `needs_db: false` unless DB reads are needed (never dispatch live-DB writes).
- Keep ≤ 20-line single-file, context-bound, or same-file edits here unless the plan sets top-level `"allow_self": true` or Claude credit billing applies.

## 3. Choose tier, host, model
Pick **tier** by work, host by kind (host-only skills → owning host) and headroom, then the tier's model. Within a tier, prefer the host/model with the better record (`dispatch.py models --stats`; `run` prints `ROUTING:`). **Antigravity runs via Orca only** (`"via": "orca"`); headless `agy -p` is refused.

| Tier | Work | Claude | Codex | Antigravity (`via: orca`) |
| --- | --- | --- | --- | --- |
| 1 | Very complex work, analysis, review, planning | `claude-fable-5-2` high | `gpt-6.2-astra` high | `gemini-4-carbon-high` |
| 2 | Coding with volume that must be precise | `claude-opus-5-5` | `gpt-6.2-sol` high | `gemini-4-neon-high` |
| 3 | Easy edits, everyday debugging | `claude-sonnet-5-5` | `gpt-6.2-sol` medium | `gemini-4-hydrogen-medium` |
| 4 | Simple lookups, questions, read-only batches | `claude-haiku-5-5` | `gpt-6-luna` low | `gemini-4-hydrogen-low` |

Built-in defaults; `~/.claude/ace/models.json` (from `models --refresh`) wins. On a `MODELS:` line, run `models --refresh` and `--map` unmapped models with evidence; never overwrite `"pinned": true`. Read [models](references/models.md) for sources, bands, and refresh/map rules.

| Piece kind | Tier | First choice | Alternatives |
| --- | --- | --- | --- |
| Multi-file feature, refactor, migration | 2 | Codex | Antigravity, Claude |
| ACE rules, style-strict SP, complex analysis | 1 | Claude | Antigravity, Codex |
| Self-contained edit / execution piece | 3 | Codex or Antigravity | Claude |
| Read-only batch (find, list, summarize) | 4 | Claude (credit) | Codex, Antigravity |
| Diff review, second opinion, planning (read-only) | 1 | A host other than the writer | Orchestrator (when it did not write it) |
| Host-only skill (`dispatch.py skills`) / Image gen | 1–4 | The host owning the skill, `"skills": ["<name>"]` | — |

## 4. Run
Write `plan.json` (`task`, `decisions`, `cwd`, `pieces` with `"tier"`). Read [runner](references/runner.md) for `billing`, `via: orca`, `resume`, context block, and Orca launch/collect.
1. `dispatch.py run plan.json --dry-run`: verify tiers, listed models, billing route (`크레딧` / `OpenAI API` / `구독`), hosts, disjoint scopes, and any `MODELS:`/`ROUTING:` line.
2. `dispatch.py run plan.json --out <folder>` in background (do not poll).
3. `via: orca`: `agy` → `dispatch.py orca-launch <out> <id>`; `claude`/`codex` → `orca orchestration worker-start`; wait for `done` with a non-empty report, then `dispatch.py collect` ([runner](references/runner.md#via-orca-via-orca)).

## 5. Check every returned diff
Accept only after: `status == done` (`scope-violation` → revert/explain outside-scope edits first); cross-review by another host (skip only for a one-line edit or a ≤ 20-line single-file edit with no logic/contract change, stating why); full `diff.patch` read; [review](../review/SKILL.md) (same skip) + `check_sql.py`/`check_designer.py` (`--original` from `a/`); SQL verification here; then `dispatch.py review <out> <id> "통과" | "수정 후 통과" | "반려 (이유)"`.

## 6. Report (Korean)
| 조각 | 호스트 (via) / 티어 / 모델 / 추론 | 결제 | 결과 | 변경 파일 | 토큰 | 검사 | 세션 |
| --- | --- | --- | --- | --- | --- | --- | --- |
| id: one-line job | codex (cli) / T2 / gpt-6.2-sol / high | 구독 | done 312s | `A.cs` | 48,120 (…) | 통과 (…) | `codex resume <id>` |

Trailing `처리:` line from billing evidence only ([runner](references/runner.md#billing)). Also report log path, post-run `dispatch.py usage`, items redone here, and unverified items. Lessons: [references/lessons.md](references/lessons.md) (override rules above).

## Self-check
- [ ] `usage`, `skills`, `models`, `credit` read; every piece has `tier` 1–4 and a listed model; no multi-file/T1–2 on ≥ 85% or `unknown`; `agy` uses `via: orca`; `MODELS:` handled
- [ ] Disjoint scopes; dry-run passed; no live-DB writes; `decisions` written; Orca launch/done verified; `git status` checked after read-only `agy`
- [ ] Cross-review done (or one-line / ≤ 20-line layout skip stated), `diff.patch` read, `ACE-CHECK` run, `review` recorded, report table complete
