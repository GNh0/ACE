---
name: ace-skill-writing
description: Use before writing or changing an ACE skill or lesson. Not for applying ACE to a customer project's code.
metadata:
  version: 7.0.0
---

# Write an ACE skill

Reply to the user in Korean. Precedence: user instruction > same-role sibling files in the target project > ACE rules > general habits.

| Evidence | Change |
| --- | --- |
| The agent misread a sufficient rule | Add a lesson; do not rewrite the skill. |
| The rule is absent, contradictory, or routed incorrectly | Change the skill or the one reference that owns the rule. |
| The output shape is wrong | Add a template with the required fields. |
| A deterministic check missed a case | Add a fixture that fails before the fix, then fix the checker. |

1. Read the current skill, the reference it routes to, and its lessons. Identify the exact failure before editing.
2. Use an English trigger-only description with a “Not for” sentence and set `metadata.version`. Keep quoted Korean user phrases and Korean user-facing templates. Use synthetic names only.
3. Put routing before steps. Keep the entry point short, retain linked anchors, and put detail behind a specific read condition. Use at most one iron law, backed by a documented discipline failure.
4. Check callers and links, run the tests listed in [AGENTS.md](../../../AGENTS.md), and report what each check proved. Follow [CONTRIBUTING.md](../../../CONTRIBUTING.md) for publishing.
