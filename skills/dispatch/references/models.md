# Model tiers: sources, bands, upkeep and records

Read this when `run` prints a `MODELS:` or `ROUTING:` line, when a host adds, renames or drops a model, or before changing `models.json` by hand.

## Named models

Before using a model the user names, check the provider's current documentation for the exact ID, native output formats and request fields. Confirm the chosen host exposes those options. A missing tier entry is not proof the model does not exist. Check before proposing a substitute or emulating the output; dispatch still uses only the supported hosts.

## Commands

| Command | What it does |
| --- | --- |
| `dispatch.py models` | Prints the current tier table (`~/.claude/ace/model-tiers.json`) |
| `dispatch.py models --refresh` | Reads the leaderboard (when `AA_API_KEY` is set) and the local host lists, then rewrites `model-tiers.json` and the unpinned slots of `models.json`. No model turn |
| `dispatch.py models --map <host> <model> <tier> --why "<evidence>"` | Records a model → tier mapping in `models.json` → `<host>.models` with `why`, `source`, `date`, `pinned: false`, then rebuilds the tiers from the stored scores (no network) |
| `dispatch.py models --stats [--days 90]` | Outcome record per host/model × piece kind from `~/.claude/ace/dispatch/ledger.jsonl` |

`run`/`--dry-run` print one `MODELS:` line when the tier file is missing, older than 7 days, or a host lists a model with no tier. When you see that line, run `--refresh` first. Then map each model it still reports as unmapped, citing evidence: release notes, the host's own description, or a leaderboard entry. Never guess a tier without evidence.

## Leaderboard source

**Artificial Analysis free Data API**: `GET https://artificialanalysis.ai/api/v2/language/models/free` with header `x-api-key: $AA_API_KEY`.
- Why this source: it is vendor-neutral and has an official, documented API. Its docs say "Use the Free API for exploration and internal workflows", and the free tier allows 100 requests per day; a refresh needs 1–2 requests. Attribution is required ("credit Artificial Analysis as the source"), so the tier file stores `https://artificialanalysis.ai/` in `source`. Its site Terms of Use forbid scraping the web pages ("generate automated searches … scrape, or mine data from the Site"), so only the API is read, never the HTML. The legacy `/api/v2/data/*` paths return 410 since 2026-11-04.
- Rejected: **LMArena**. Its Terms of Use forbid "access the Services through programmatic or automated means" and scraping model names, and it has no keyless API. **llm-stats.com**. Its `robots.txt` disallows `/api/`, and its terms page did not respond when checked (2026-11-30).
- Key: a human creates a free key at artificialanalysis.ai (Insights Platform → API keys) and sets it as the user environment variable `AA_API_KEY` (or `ACE_AA_API_KEY`). The key is never written to a file or a log. Without a key, `--refresh` uses the fallbacks below and says so in `source`.
- Score: `artificial_analysis_coding_index` when it is published; otherwise `artificial_analysis_intelligence_index` (Artificial Analysis stopped publishing the coding index, so today it is the intelligence index). Several variants of one model, such as `(max)` and `(low)`, keep the best score.

## Evidence order and bands

For each current model of each host, the strongest available evidence below sets its tier:
1. The `models.json` mapping (`--map`, or a user entry; `pinned: true` is never overwritten).
2. Leaderboard score ÷ best current score: ≥ 0.93 → T1, ≥ 0.80 → T2, ≥ 0.65 → T3, otherwise T4.
3. Host hint: the Codex `models_cache.json` description ("most capable" → T1; "affordable", "easier tasks", "mini" → T4; any other description → T2) or the Claude CLI alias rank (`fable` T1, `opus` T2, `sonnet` T3, `haiku` T4).
4. Leaderboard output price ÷ highest price, used when the model has no score: ≥ 0.60 → T1, ≥ 0.30 → T2, ≥ 0.10 → T3, otherwise T4.
5. The tier a slot in `models.json` or the built-in defaults gave the same family (for example `gemini-carbon`). This keeps Antigravity families known when no leaderboard key is set.
A model with none of these is **unmapped**. It gets no slot, and `run` asks for `--map`.

Only current general-purpose models are ranked. A model is excluded when it is:
- hidden (Codex `visibility` ≠ `list`).
- superseded: Codex `upgrade` set (the successor chain is followed to the current model), a description saying "previous generation" or "legacy", or an older version of the same family on the same host.
- specialised: visual, computer use, review, orchestrator, image, audio or embedding.
- a `claude-*` model listed by Antigravity, because the claude host serves it directly.

Slots: each tier takes the best model of that tier. When no model has that tier, the slot takes the nearest tier, stronger first. The slot effort is T1 `high`, T2 `high`, T3 `medium`, T4 `low` (Codex and Antigravity; an Antigravity id carries its effort as a suffix). Claude uses `high` at T1 and the CLI default effort otherwise.

When the configured model of a tier is not listed by its host, `validate` uses the nearest listed model of the same tier. That is the Codex `upgrade` successor when there is one; otherwise the best model of the same tier, then the nearest tier. `validate` prints a warning naming both models.

## Files

- `~/.claude/ace/model-tiers.json`: `updated`, `updated_at`, `source`, `bands`, `scores` (leaderboard rows, reused by `--map`), and `hosts.<host>`, which holds `models` (tier, score, basis, variants), `excluded` (model → reason), `unmapped` and `slots`.
- `~/.claude/ace/models.json`: `"<host>": {"1": "model[:effort]" | {"model": "…", "pinned": true}, …, "models": {"<model>": {"tier", "why", "source", "date", "pinned"}}}`, plus `_updated` (date and source of the last refresh). Slot entries win over the built-in defaults. Pin a slot or a mapping by hand to keep it through refreshes.

## Outcome record and routing rule

`models --stats` groups the ledger by host, model and piece kind (`kind`, else `edit`/`read-only`). For each group it shows: runs, done, scope violations, errors and timeouts, review results (`통과`, `수정 후 통과`, `반려`, not yet reviewed), rework, tokens and cost. Review results come from the `dispatch.py review` lines in the ledger. Rework counts follow-up runs (`resume`) and repeated runs of the same task/piece.

Record score = (통과 + 0.5 × 수정 후 통과) ÷ reviewed − 0.1 × rework ÷ runs − 0.2 × (scope violations + errors) ÷ runs. A score needs at least 3 reviewed runs of the same kind.
Rule: kind and headroom rules come first. Within the same tier, prefer the host/model with the higher record score. `run` prints `ROUTING:` when another host's slot model for that tier scores ≥ 0.15 higher, or ≥ 0.8 when the chosen one has no score yet. Name the switch, or the reason not to switch, in one line of the plan.
