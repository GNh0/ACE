---
name: ace-skill-writing
description: Use before writing or changing an ACE skill or lesson. Not for applying ACE to a customer project's code.
---

# Write an ACE skill

| Evidence | Change |
| --- | --- |
| The agent misread a sufficient rule | Add a lesson; do not rewrite the skill. |
| The rule is absent, contradictory, or routed incorrectly | Change the skill or the one reference that owns the rule. |
| The output shape is wrong | Add a template with the required fields. |
| A deterministic check missed a case | Add a fixture that fails before the fix, then fix the checker. |

1. Read the current skill, the reference it routes to, and its lessons. Identify the exact failure before editing.
2. Use an English trigger-only description with a “Not for” sentence. Do not repeat the reply-language or precedence line (it lives in `work/SKILL.md` and the session bootstrap). Keep quoted Korean user phrases and Korean user-facing templates. Use synthetic names only.
3. When trimming or rebuilding, keep every rule the user decided (lessons and memory quoting the user, with a date) even without a failure record; 7.0 cut the user's 2026-11-25 routing decision because only failures were kept. Put routing before steps. Keep the entry point short, retain linked anchors, and put detail behind a specific read condition. Use at most one iron law, backed by a documented discipline failure.
4. Check callers and links, run the tests listed in [AGENTS.md](../../../AGENTS.md), and report what each check proved. Follow [CONTRIBUTING.md](../../../CONTRIBUTING.md) for publishing.
