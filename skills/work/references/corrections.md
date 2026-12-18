# Corrections

The user's one-line rules, kept outside the plugin and shown at every session start (rank 2 in the work precedence).

File: `~/.claude/ace/lessons/<skill>.md` (`ACE_LESSONS_DIR` overrides the folder; same file on every host). `<skill>` = the layer owning the rule: `work` (language-independent method), `sql`, `csharp`, `pb`, `erp` (in-house framework, business domain, one project, even when found while writing SQL or C#). Never write into an installed plugin folder; updates overwrite it.

| Record | Do not record |
| --- | --- |
| The user called the result wrong, repeated an instruction, or asked for another approach | A requirement of this task only (a column name, a one-off exception) |
| A verification run or comparison failed or disagreed because a rule was missing or wrong | Your own guess the user did not call wrong |

1. Fix first; recording never replaces the fix.
2. Append one line without asking (create folder and file if missing; a new file starts `# <Skill> local lessons`): `- <rule in do / do-not form> (YYYY-MM-DD, all | <project>)`. Write a rule the next task can follow as is, not "be careful". If a line already covers it, edit that line. Older multi-line entries stay valid.
3. Tell the user `교정 기록에 추가: <제목>` (edited line: `교정 기록 수정: <제목>`).
4. The user said in this conversation not to create or change files: do not write; show the line and say it was not saved.

Tidy or move:
- Session start says corrections were left out: propose a tidy-up (merge duplicates, drop stale lines) at the end of one answer; do nothing until asked.
- Move into the repository only when asked: find the local ACE repository (ask if unknown), check all five files, write each rule in its one home, delete the local line, follow [CONTRIBUTING](../../../CONTRIBUTING.md). List the lines moved, homes written, lines deleted and the new version.
