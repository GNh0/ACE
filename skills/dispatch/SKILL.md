---
name: dispatch
description: Split development work into disjoint pieces across Claude Code, Codex, and Antigravity (via Orca), route by task kind and headroom, and verify every returned diff. Use when the user asks to split or delegate ("나눠서 시켜줘", "코덱스한테 맡겨", "안티그래비티한테 맡겨") or when another host or model fits a piece better than the current host. Not for quick context-bound answers or single-file edits kept here.
metadata:
  version: 7.0.0
---

# ACE dispatch

Reply to the user in Korean. Precedence: user instruction > same-role sibling files in the target project > ACE rules > general habits.
Split tasks across **Claude Code**, **Codex**, and **Antigravity** (equal workers), verify every diff, and report results.

Script: `python -B <ACE>/skills/dispatch/scripts/dispatch.py <usage|skills|run|orca-launch|collect|review|ledger|whoami>`

## 1. Read usage

Run once per task (in background): `dispatch.py whoami`, `credit_run.py status` ([credit](../credit/SKILL.md)), `dispatch.py skills` (live per-host skills; never route from memory), and `dispatch.py usage` (reads `claude,codex,agy` via local commands with no model turns). Move multi-file or Tier 1–2 pieces off any host with ≥ 85% used on any window or status `unknown`.

## 2. Split

Follow [work](../work/SKILL.md). Each piece gets:
- `tier`: required integer `1`–`4` (`dispatch.py` fills `model` from `~/.claude/ace/models.json` or the defaults below, warns when an explicit `model` disagrees with the tier, and refuses models the host does not list).
- `files`: disjoint paths/globs inside `dir` for editing pieces (`read_only: true` needs no `files`). Never mix a read-only Orca piece with editing pieces in the same, parent, or child `dir` in one plan; run read-only Orca pieces in a separate plan after editing pieces finish.
- Standalone `prompt`/`prompt_file`: goal, files, named ACE skills/references, done criteria (worker never sees this chat).
- `needs_db: false` unless DB reads are required; live-DB writes are never dispatched. CLI workers turn MCP servers off; Orca cannot disable MCP servers, so the brief instructs Orca workers not to call DB tools.

Keep single-file edits touching ≤ 20 lines, context-bound pieces, or same-file edits here unless `"allow_self": true` or Claude credit billing applies.

## 3. Choose host, model, effort

Pick by task kind first (host-only skills go to that host), then remaining headroom.
**Antigravity runs via Orca only** (`"via": "orca"`, Orca chat on Google-account sign-in: `orca agent launch --agent antigravity --surface chat --model <gemini-4-…>`). Headless `agy -p` (`agy` + `via: cli`) is refused. Both `read_only: true` and editing pieces are allowed (Orca cannot enforce read-only; the brief states it and the orchestrator checks `git status` after).

Pick a **tier** first, then the host by kind and headroom, then that host's model for the tier:

| Tier | Work | Claude | Codex effort | Antigravity (`via: orca`) |
| --- | --- | --- | --- | --- |
| 1 | Very complex work, analysis, review, planning | `claude-opus-5-5` high | `xhigh`/`high` | Carbon (`gemini-4-carbon-high`) |
| 2 | Coding with volume that must be precise | `claude-opus-5-5` / `claude-sonnet-5-5` | `high` | Neon (`gemini-4-neon-high`) |
| 3 | Easy edits, everyday debugging | `claude-sonnet-5-5` | `medium` | Hydrogen (`gemini-4-hydrogen-medium`) |
| 4 | Simple lookups, questions, read-only batches | `claude-haiku-5-5` | `low` | Helium when it ships; Hydrogen (`-low`) until then |

The model names above are defaults. Before writing the plan, read `~/.claude/ace/models.json` if it exists (`{"agy": {"1": "<model>", …}, "claude": {…}, "codex": {…}}`; its entries win) and use only models the host lists (`agy models` is a local command, no model turn). A removed model (e.g. Argon) or a new one (Helium) is a change to that file, not to this skill.

| Piece kind | Tier | First choice | Alternatives |
| --- | --- | --- | --- |
| Multi-file feature, refactor, migration | 2 | Codex | Antigravity Neon, Claude |
| ACE rules, style-strict SP, complex analysis | 1 | Claude | Antigravity Carbon, Codex |
| Self-contained edit / execution piece | 3 | Codex or Antigravity Hydrogen | Claude |
| Read-only batch (find, list, summarize) | 4 | Claude (credit) | Codex, Antigravity |
| Diff review, second opinion, planning (read-only) | 1 | A host other than the writer: Antigravity Carbon, Claude, or Codex | Orchestrator (when it did not write it) |
| Host-only skill (`dispatch.py skills`) / Image gen | Per task (1–4) | The host owning the skill with `"skills": ["<name>"]` | — (`agy` runs `via: orca`) |

## 4. Run

Write `plan.json` (`task`, `decisions`, `cwd`, `pieces` with required `"tier": 1..4`). Read [runner](references/runner.md) when configuring `billing`, `via: orca`, `resume`, or `context_block` details.
1. `dispatch.py run plan.json --dry-run` — verify tiers, listed models, hosts, disjoint scopes, and commands.
2. `dispatch.py run plan.json --out <folder>` in background (do not poll).
3. For `via: orca` pieces (`agy`, or watched `claude`/`codex` edits):
   - `agy`: run the printed `dispatch.py orca-launch <out> <id>` (passes `--prompt` directly without shell re-parsing, reuses an existing successful launch unless `--again`, refuses oversized prompts over the Windows command-line limit, and verifies `outcome.kind == "structured"` and prompt delivery), wait until `orca agent list`/`read --json` shows `state == "done"` with a non-empty final answer, check `git status` on read-only pieces, save the reply, and run `dispatch.py collect <out> <id> --final-file <report> --session-json <read.json>` (or `--verify-orca`; `collect` requires the piece's launch record, a matching `done` session id, and a non-empty report).
   - `claude`/`codex`: run `orca orchestration worker-start`, wait for `worker_done` with a non-empty report, then run `dispatch.py collect`.

## 5. Check every returned diff

Accept a piece only after verifying: `status == done` (`scope-violation` → revert/explain outside-scope edits first); cross-review by a platform other than the writer (skip only for single-file changes of ≤ 20 changed lines with no logic or contract change, stating why); read `diff.patch` whole; run [review](../review/SKILL.md) + `check_sql.py`/`check_designer.py` (`--original` from `a/`); run SQL verification here; record `dispatch.py review <out> <id> "통과" | "수정 후 통과" | "반려 (이유)"`.

## 6. Report (Korean)

| 조각 | 호스트 (via) / 티어 / 모델 / 추론 | 결제 | 결과 | 변경 파일 | 토큰 | 검사 | 세션 |
| --- | --- | --- | --- | --- | --- | --- | --- |
| id: one-line job | codex (cli) / T2 / gpt-6.2-sol / high | 구독 | done 312s | `A.cs` | 48,120 (…) | 통과 (…) | `codex resume <id>` |
| id: one-line job | claude (cli) / T3 / claude-sonnet-5-5 / - | 크레딧 $0.41 | done 95s | `B.cs` | … | 통과 (…) | `claude --resume <id>` |
| id: one-line job | agy (orca) / T1 / gemini-4-carbon-high / - | 구독 | done 80s | - | - | 통과 (…) | `orca agent read …` |

Trailing line rule — ground on **actual billing evidence** (`cost_usd` or recorded API token usage), never the route string alone:
- Recorded Claude credit `cost_usd` (including `credit_attempt_usd`) → `처리: 크레딧 $<sum>`; recorded Codex OpenAI API token usage → `처리: OpenAI API` (or both).
- Claude piece routed directly to subscription because credit was already marked exhausted (no credit call attempted) → `처리: 구독(크레딧 소진)` (not `과금 미확인`).
- Any credit/API call that was actually attempted with no recorded `cost_usd` or API token usage → `처리: 과금 미확인`.
- Pure subscription runs (no credit/API attempt and no exhaustion fallback) → omit the `처리:` line completely.
Also report: log path, post-run `dispatch.py usage`, items redone here, and unverified items.
Lessons: [references/lessons.md](references/lessons.md) (override rules above).

## Self-check

- [ ] `usage`, `skills`, and `credit` status read; every piece has `tier` 1–4 and a host-listed model; no multi-file or Tier 1–2 piece on a host with ≥ 85% used or `unknown`; `agy` uses `via: orca`
- [ ] Disjoint scopes; no read-only Orca piece sharing a folder with editing pieces; dry-run passed; no live-DB writes; `decisions` written; Orca launch/done verified and `git status` checked after read-only `agy`
- [ ] Cross-platform review done (or ≤ 20-line skip stated), `diff.patch` read, checkers (`ACE-CHECK`) run, report table (with tier) complete
