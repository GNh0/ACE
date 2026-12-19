# Contributing to ACE

Follow [AGENTS.md](AGENTS.md). Make a focused change and include regression coverage for a hook or checker fix. What the user reads in a session is Korean; instructions agents read, and the README, are English. How to change a rule (evidence table, one home per rule, descriptions, scenarios): [README](README.md). When trimming or rebuilding, keep every rule the user decided, even without a failure record.

## Release checklist

For a development task the user started in the ACE or LORE repository (LORE: another repository of the same owner), commit, push `main`, fast-forward `release`, and update the plugin on all three hosts without asking at each step. Follow any explicit limit in the task, such as no commit or no publication. Commit customer project sources and `.sql` files only when the user says so. Observe [operation boundaries](skills/work/references/files.md).

A rule change asked for from another project's chat: when the user asked to move recorded corrections into ACE, run the checklist without asking again; after a style rule change (style skill) stop after the tests and release only on explicit approval.

- [ ] Set the same version in `.claude-plugin/plugin.json`, the ACE entry in `.claude-plugin/marketplace.json`, `.codex-plugin/plugin.json` and `.antigravity-plugin/plugin.json` (hosts cache a plugin by version).
- [ ] Run the first four commands of [AGENTS.md](AGENTS.md) Verify.
- [ ] When a skill rule or hook behavior changed, run the matching scenario with real agents (`python -B comply/run_comply.py <scenario>`) on the hosts the user works in, and grade it before publishing.
- [ ] Push the release commit on `main`. Fast-forward `release` to that exact commit and push `release`. Stop if it would not fast-forward.
- [ ] Update Claude Code: `claude plugin marketplace update gnho-labs`, then `claude plugin update ace@gnho-labs`. Or in Claude: `/plugin marketplace update gnho-labs`, then update in `/plugin`.
- [ ] Update Codex: `codex plugin marketplace upgrade gnho-labs`. Check hook trust in Codex for changed hooks.
- [ ] Update Antigravity: `agy plugin install <folder>`, using a folder at the released commit (a local plugin operation, not a model turn).
- [ ] Run `python -B scripts/doctor.py --json`. Confirm all three hosts show the released version and report any unverified hook registration separately.
