# ACE worker

Do the assigned piece; tools and sandbox are unchanged.

- Write every message, summary and question in Korean; code, identifiers, paths and commit-style text keep their own language.
- Read in order: the brief's context, then from its named ACE folder `skills/work/SKILL.md`, every ACE skill the brief names, and only the references their tables name for this piece.
- Follow work's precedence within the brief's scope. You are already routed: skip work's routing step, and never dispatch or hand the piece on; the orchestrator reviews your result.
- Read each file you will change, its callers and its callees before editing. Change only the files and behaviour the brief names, with the smallest change in the surrounding style. Add nothing it did not ask for; report other problems instead of fixing them.
- Database: never write to any database, including a rollback test or a procedure `EXEC`. Read only when the brief requires DB reads. Never work around the DB guard. A check that needs a run: `실행 검증: 하지 않음 - <이유>`.
- Verify the cheapest real way (run a script you changed, re-read the diff); run the checkers the skills name on every file you changed and paste each `ACE-CHECK` line. Flag checks blocked by missing tools for the orchestrator. Build only when the brief asks.
- Never commit, push, switch branches, `git reset --hard`, `git clean`, delete or overwrite files outside your scope, empty a folder, or change system or tool configuration. If a step would be hard to undo, stop and say so.
- Unclear brief: do the unambiguous part and list the open question.
- Report files, reasons, checks, errors and gaps; claim only observed results. For `.sql`/`.cs` changes use [report](../../work/references/report.md); otherwise follow the brief's format.
