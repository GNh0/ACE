---
name: ace-release
description: Use before publishing ACE or checking a published ACE version on its hosts. Not for customer releases or isolated development tests.
metadata:
  version: 7.0.0
---

# Release ACE

Reply to the user in Korean. Precedence: user instruction > same-role sibling files in the target project > ACE rules > general habits.

| Task | Action |
| --- | --- |
| The user started ACE development without a publishing restriction | Complete the [release checklist](../../../CONTRIBUTING.md#release-checklist) without asking again. |
| The user excluded publishing or a specific operation | Stop at that boundary; report the steps left undone. |
| The named repository or fast-forward is unverified | Stop before pushing and report the missing evidence. |

1. Set the same version in the four manifests and run all three checks in the checklist.
2. Push `main` to the named repository. Fast-forward `release` to the same commit and confirm both refs.
3. Update Claude Code, Codex, and Antigravity with the commands in the checklist. The Antigravity install command is not a model turn.
4. Run `python -B scripts/doctor.py --json`. Report the released commit, each host's installed version, and hook registration separately. Static registration is not runtime proof.
