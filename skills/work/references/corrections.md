# Corrections

When SessionStart hooks run, they inject readable corrections newest first until the next entry exceeds the cap. When none were injected or the note says more did not fit, read the file of each skill in use (`dbhub` and `dispatch` included). Apply global and matching-project entries only; newest applicable wins.

Use `~/.claude/ace/lessons/<skill>.md` on every host (`ACE_LESSONS_DIR` overrides), never the installed plugin (updates overwrite it). Choose the owner: `work` for shared methods, `sql`, `csharp`, `pb`, or `erp` for framework, domain or project rules even in SQL/C#; `dbhub` and `dispatch` for their own tools.

| Case | Write | Not | Enf |
| --- | --- | --- | --- |
| User correction, repeated instruction or requested alternative | Reusable rule | Any task-only requirement, even repeated | |
| Failed verification or differing results | Missing or wrong rule that caused it | Your own unconfirmed guess | |

1. File changes forbidden in this conversation: show the line, say it was not saved and stop.
2. Append without asking; create missing folders and start new files with `# <Skill> local lessons`. Use one actionable line: `- <do / do not> (YYYY-MM-DD, all | <project>)`. Edit an existing match instead. Keep older multiline entries valid.
3. Report `교정 기록에 추가: <제목>` or `교정 기록 수정: <제목>`.

- Overflow: read the files as above; never offer consolidation unasked.
- Promote only on request. Locate the local ACE repository (ask if unknown). Check all seven files; merge duplicates, discard stale entries and resolve conflicts against current decisions. Put each rule in its one home per [Changing rules](../../../README.md), then delete moved local lines. Follow the [release checklist](../../../CONTRIBUTING.md), including scenarios on the user's hosts. List moved lines, homes, deleted lines and new version.
