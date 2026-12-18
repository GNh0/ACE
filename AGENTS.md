# Developing ACE

Reply to the user in Korean. Precedence: user instruction > same-role sibling files in the target project > ACE rules > general habits (SQL exception: user's SQL layout rules win; target sibling wins for structure/approach).

ACE helps agents follow a target project's own SQL Server, WinForms/DevExpress, PowerBuilder, and ERP conventions. Claude Code, Codex, and Antigravity are equal hosts. Antigravity model turns use a Google-signed-in Orca chat; never start a model turn with headless Antigravity (`agy -p`). Local commands that start no model turn (`agy -p "/usage"`, `agy plugin install`) are fine.

| Area | Responsibility |
| --- | --- |
| `skills/` | Task routing, work rules, project-profile examples, and language checkers |
| `hooks/` | Session bootstrap, conditional hints, protected-DB gate, and Stop checks; adapters translate host payloads |
| `scripts/` | Repository checks and read-only installation diagnostics |
| `mcp/` | The `ace` MCP server; each tool lives next to its skill and runs as a CLI there. Read-only, no DB |
| `comply/` | Isolated fixtures, host runners, and deterministic grading |

## Change safely

Read the named files and their callers before editing. Follow existing sibling patterns. Keep the patch within the request; do not change database state or install/update plugins for development tests. Use invented project, database, table, screen, and person names in all public files. Real names and private profiles stay local.

Start with the smallest read, tool response, or test that can settle the question. Keep per-prompt hooks silent by default. Reuse a session already connected to the same host and target when it supports this task. Start processes and connect only for this task. Release task-owned resources on completion, failure, or cancellation, and verify disposal. Do not stop shared or app-managed resources. Use documented lifecycle controls; report what the host cannot verify. Follow [work file and cleanup rules](skills/work/references/files.md#cleanup).

## Verify

Run the applicable static checker for changed SQL or Designer fixtures and report its exact `ACE-CHECK` line. A static pass is not evidence of a DB operation, build, or UI result. Test hooks with fake host payloads and with no database; test comply fixtures without model turns.

~~~text
python -B -m unittest discover tests
python -B -m unittest discover -s skills/dispatch/scripts/tests
python -B comply/run_comply.py --self-test
python -B scripts/check_public.py
python -B scripts/doctor.py --json
~~~

Use [CONTRIBUTING.md](CONTRIBUTING.md) for skill edits and the publishing policy. Commits follow Conventional Commits, for example `fix(hooks): keep protected database writes fail-closed`.
