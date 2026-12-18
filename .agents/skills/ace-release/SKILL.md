---
name: ace-release
description: Use before publishing ACE or checking a published ACE version on its hosts. Not for customer releases or isolated development tests.
---

# Release ACE

Follow the [release checklist](../../../CONTRIBUTING.md#release-checklist) in order; it says when to release without asking.

- The user excluded publishing or one operation: stop at that boundary and report the steps left undone.
- The named repository or the fast-forward is unverified: stop before pushing and report the missing evidence.

Report the released commit, each host's installed version, and hook registration separately. Static registration is not runtime proof.
