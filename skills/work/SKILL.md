---
name: work
description: Use with sql, csharp or pb before SQL, C# or PowerBuilder development, debugging, SQL or data-fix text and corrections to prior work. Not for explanation alone.
---

# Work

Reply to the user in Korean, conclusion first (됐다 / 일부 / 안 됐다, 예 / 아니오). Use their screen and column names; invent no terms.
Precedence: user instruction in this conversation > recorded corrections > SQL layout and fixed SAVE rules (SQL only) > same-role target siblings (structure, names, keys, calls, helpers, open choices) > other ACE rules and examples > general habits. What a task type may change is always set by [Scope](#scope), never widened by a correction.
Ask only about result-changing choices sources cannot settle; otherwise state the narrower reading. Open named references one at a time. `<ACE>` = plugin root. `Enf`: `c` checker failure, `?` checker review, blank manual judgment.

## Start
1. Decide by intent, not keywords:
   - Question, review, handover or text only: change no file or DB. Read as needed; map in memory and cite definitions directly.
   - Objection: [correct](#when-corrected), no progress update.
   - Image: first line `이미지에서 읽은 대상: …`.
   - Failure (cause and fix first) or requirements assessment: [report](references/report.md).
   - SQL text or DB access: [DB modes](references/db-modes.md).
   - Any edit: [feature](references/feature.md) Scope and sibling selection. Also open it for new features, untargeted follow-ups, supplied or rerunnable scripts and double negatives. Steps: multi-object features only.
   - Backups, new `.sql`, product docs, builds, project runs, commits, cleanup or operations: [files](references/files.md).
   - No session-start corrections in context, or a note that more did not fit: read `~/.claude/ace/lessons/<skill>.md` of each ACE skill you use ([corrections](references/corrections.md)).
2. **Small change**: ≤15 added plus removed lines per file against the original, ≤3 files, none new. Unknown size counts as larger. If larger, run [dispatch](../dispatch/SKILL.md) Route without asking.
   Keep small, context-bound, same-file and locally routed pieces here unless explicitly delegated. Merge overlapping edits or keep them here. Announce each transfer (`<host>(<model>)에 맡깁니다: …`), dispatch it and check returns.
3. Before edits, SQL calls or SQL text, write the **work contract** (names, formulas and conditions verbatim). Small: first two lines plus `DB:` for SQL text or DB work. Use `데이터:` for data tasks, `DB:` for SQL text or DB work. Every run: `DB: <one mode> — <connection>`. An unclear or absent mode makes Stop expect rollback evidence; it authorizes no run. For unreadable usage write `unknown` and why.
   ```
   지시: ① <verbatim> ② …
   작업 유형: 지정 수정 | 동작 보존 정리 | 규칙에 맞춘 재작성  (several objects: <object> = <type>, …)
   바뀌면 안 되는 것: <result columns, amount basis, exclusions>
   데이터: 한 행 = <unit> / 키 = <columns> / 값 출처 = <column ← table> / 식 = <verbatim formula>
   DB: 텍스트만 | 롤백 테스트 | 테스트 데이터 유지 | 반영 — <connection>
   형제 파일: <same-role target file> → 따른 점: <2-3 items>
   배정: 여기 | <host>(<model>) — 사용량 claude <n>% · codex <n>% · agy <n>%, <이유>  (per piece when split)
   ```

## Scope
Classify per object (new SP: rewrite; existing caller: targeted). Honor exclusions. A new `.sql` keeps the existing object's type.

| Type | Asked | You may change |
| --- | --- | --- |
| targeted (지정 수정; default if unclear) | Change, add or fix a named part | Only that part, following rules on written lines. List other violations by `file:line`; neither fix nor keep asking. |
| format-only (동작 보존 정리) | Layout only, same results | Whole-file layout. List logic violations only. |
| rewrite (규칙에 맞춘 재작성) | Whole object to rules, new object or copy into one | Whole file. If existing results may change, lead with `원본과 달라지는 경우` (rows and values). |

- Logic can affect rows, values, locks or writes; the rest is layout. For boundaries see the language skill.
- Only at equal rank prefer fewer result changes; lead with that choice.

Do only and exactly what was asked. Claim only verified results.
- Preserve the user's formula and business conditions despite suspected errors or identical current results. Show concerning rows.

## When corrected
1. Name the mistake in one line; at most one line of apology. Fix now.
2. Reread this task's changed files; fix all like cases (`같은 유형 N곳 수정: file:line, …`), respecting exclusions (`제외 유지: file:line`). If asked for all, include this session and same-day SPs. Full recheck: [report](references/report.md).
3. [Record corrections](references/corrections.md) (also for tidying or promotion).

## Finish
1. Verify per [report](references/report.md).
2. Get a fresh-eyes [review](../review/SKILL.md) per report's handoff when an SP or screen changed beyond small and not layout only. For dispatched edits require another host to review each diff unless small with no logic or contract change.
3. As author, fix confirmed findings; reviewers only report.
4. [Report](references/report.md) evidence per instruction, even small, before any final answer or done claim.

Keep work files in a task folder in `%TEMP%`, not source.
