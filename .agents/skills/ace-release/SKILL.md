---
name: ace-release
description: Use before publishing ACE or checking a published ACE version on its hosts. Not for customer releases or isolated development tests.
---

# Release ACE

| Task | Action |
| --- | --- |
| The user started ACE development without a publishing restriction | Complete the [release checklist](../../../CONTRIBUTING.md#release-checklist) without asking again. |
| The user excluded publishing or a specific operation | Stop at that boundary; report the steps left undone. |
| The named repository or fast-forward is unverified | Stop before pushing and report the missing evidence. |

Follow the checklist in order; it is the one home of the release steps. Report the released commit, each host's installed version, and hook registration separately. Static registration is not runtime proof.
