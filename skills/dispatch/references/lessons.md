# Dispatch lessons

Matching entries override rules; format: [compound.md](../../work/references/compound.md).

### Workers run under ACE's instructions and receive orchestrator context (2026-11-25)
- Mistake: workers ran with platform default instructions and knew nothing of the orchestrator's conversation beyond the piece prompt (user: "그렇게 고쳐줘 그리고 대화 기억같은건 방법이 없나?").
- Rule: Codex gets `base/codex.md` as `model_instructions_file` (or prepended in Orca briefs); Claude keeps its default prompt plus `--append-system-prompt base/claude-append.md`; Antigravity runs via Orca chat only (next entry). Every new brief carries the context block (`decisions`, memory paths, ACE state, transcript path, orchestrator's ACE folder); CLI follow-ups resume the worker's session. [SKILL.md](../SKILL.md#4-run)
- Check: Codex rollout `session_meta.base_instructions` starts with `# ACE worker (Codex)`; briefs include `## Context from the orchestrator`.

### Antigravity runs via Orca only, never headless `agy -p` (2026-11-30)
- Mistake: pieces were sent through headless `agy -p`, starting each run with a cold prompt cache and burning subscription quota 2.5–7× faster than interactive use, while wrapping `agy -p` is a grey area in terms (user first stopped `agy -p` with "agy 말고 다른걸로", then decided on 2026-11-30 that Antigravity is an equal worker when run as an Orca chat on the user's Google-account sign-in).
- Rule: Antigravity is an equal worker alongside Claude and Codex (Carbon for review/second opinion/planning; Hydrogen for execution pieces), and runs exclusively with `"via": "orca"` (`orca agent launch --agent antigravity --surface chat --model <gemini-4-…>`). Never invoke headless `agy -p` for pieces (`"host": "agy"` + `"via": "cli"` is refused). Both read-only and editing pieces are allowed; for read-only pieces the brief states read-only and the orchestrator verifies `git status` and `collect` after. `dispatch.py usage` may read Antigravity only through a local command that starts no model turn. [SKILL.md](../SKILL.md#3-choose-tier-host-model)
- Check: `dispatch.py run --dry-run` refuses `"host": "agy", "via": "cli"` and accepts `"host": "agy", "via": "orca"` for both `read_only: true` and editing pieces.

## Model selection

### Verify the requested model first (2026-12-11)
- Mistake: A guessed model ID failed and a workaround replaced an unchecked native output option.
- Rule: Check the provider documentation for the exact ID and native request fields before proposing alternatives. [models.md](models.md#named-models)
