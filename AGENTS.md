# Developing ACE

Reply to the user in Korean. ACE helps agents follow a target project's own SQL Server, WinForms/DevExpress, PowerBuilder and ERP conventions; its work rules and precedence are in [skills/work/SKILL.md](skills/work/SKILL.md), the repository layout in [README.md](README.md). Claude Code, Codex and Antigravity are equal hosts. Antigravity model turns use a Google-signed-in Orca chat; never start one with headless `agy -p`. Local commands that start no model turn (`agy -p "/usage"`, `agy plugin install`) are fine.

## Change safely
- Read the named files and their callers before editing. Follow sibling patterns. Keep the patch within the request. For development tests do not change database state or install or update plugins.
- Public files use only the invented example profile (`ExampleLib`, `FrmBase`, `ux` controls, `SY100T`, `XX100100`, `PROJECT_A`, `PROD_ERP`); real names and private profiles stay in `~/.claude/ace/profile/`.
- Hooks check facts they can see (files, SQL, tool results, the agent's contract lines, whether a question was asked and answered), never the user's wording. Keep per-prompt hooks silent by default.
- Start with the smallest read, tool response or test that can settle the question. Reuse what already runs for the same host and target (DB hub, Orca chat, CLI session); start processes and connect only for this task. Release task-owned resources on completion, failure or cancellation and verify disposal. Do not stop shared or app-managed resources. Use documented lifecycle controls; report what the host cannot verify. Follow the [cleanup rules](skills/work/references/files.md#cleanup).

## Verify
Run the static checker for changed SQL or Designer fixtures and report its exact `ACE-CHECK` line; a static pass is not evidence of a DB operation, build or UI result. Test hooks with fake host payloads and no database, comply fixtures without model turns. `check_public.py` must pass before every commit.

~~~text
python -B -m unittest discover tests
python -B -m unittest discover -s skills/dispatch/scripts/tests
python -B comply/run_comply.py --self-test
python -B scripts/check_public.py
python -B scripts/doctor.py --json
~~~

Rule changes and publishing: [CONTRIBUTING.md](CONTRIBUTING.md). Commits follow Conventional Commits, e.g. `fix(hooks): keep protected database writes fail-closed`.
