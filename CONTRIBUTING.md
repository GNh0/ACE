# Contributing to ACE

Follow [AGENTS.md](AGENTS.md). Make a focused change and include regression coverage for a hook or checker fix. Keep user-facing prose Korean and instructions read by agents English. Use Conventional Commits and only synthetic names in the public repository.

For skill edits, route by evidence. An agent misreading a sufficient rule belongs in lessons, not in the skill. Put triggers and a “Not for” line in the description and the decision table before the steps. The reply language and precedence line (with its SQL exception) live in `work/SKILL.md` and the session bootstrap (`hooks/ace_hints.py`); `AGENTS.md` carries the same line for ACE development. Keep instructions short and English; link details with explicit read conditions. Use report templates for format problems and tests for mechanical errors.

## Release checklist

For a development task the user started in the ACE or LORE repository, commit, push `main`, fast-forward `release`, and update the plugin on all three hosts without asking at each step. Follow any explicit limit in the task, such as no commit or no publication. Commit customer project sources and `.sql` files only when the user says so. Never push to a repository the user did not name in this task.

- [ ] Set the same version in `.claude-plugin/plugin.json`, the ACE entry in `.claude-plugin/marketplace.json`, `.codex-plugin/plugin.json`, and `.antigravity-plugin/plugin.json`.
- [ ] Run `python -B -m unittest discover tests`, `python -B -m unittest discover -s skills/dispatch/scripts/tests`, `python -B comply/run_comply.py --self-test`, and `python -B scripts/check_public.py`.
- [ ] When a skill rule or hook behavior changed, run the matching scenario with real agents (`python -B comply/run_comply.py <scenario>`) on the hosts the user works in, and grade it before publishing.
- [ ] Push the release commit on `main`. Fast-forward `release` to that exact commit and push `release`. Stop if it would not fast-forward.
- [ ] Update Claude Code: `claude plugin update ace@gnho-labs`.
- [ ] Update Codex: `codex plugin marketplace upgrade gnho-labs`. Check hook trust in Codex for changed hooks.
- [ ] Update Antigravity: `agy plugin install <folder>`, using a folder at the released commit. This is a local plugin operation, not a model turn.
- [ ] Run `python -B scripts/doctor.py --json`. Confirm all three hosts show the released version and identify any unverified hook registration separately.
