---
name: work
description: Use before the first edit of any SQL, C# or PowerBuilder development request (file changes, new screens or SPs, bug causes, data-fix statements), and whenever the user objects to the previous result ("뭐하냐", "??", "~라니깐", "다보라고"). Use together with the language skill (sql, csharp, pb). Not for questions that only explain code and change nothing.
metadata:
  version: 7.0.0
---

# Work method

Reply to the user in Korean: conclusion first (됐다 / 일부 / 안 됐다, 예 / 아니오), in the user's own screen and column names, no invented terms.
Precedence: user instruction > same-role sibling files in the target project > ACE rules > general habits. For SQL, see [SQL precedence](../sql/references/style.md#sql-precedence).
Do the work and the self-checks yourself. Open only the references a step names, one at a time.

<a id="start"></a>
## Start

1. Lessons: read `references/lessons.md` of every ACE skill you use and the local record `~/.claude/ace/lessons/<skill>.md` (newer when they differ). Matching entries come before the rules, except the task-type table below.
2. Intent: a question or review, "전달해줘", "직접 생성하지 말고" → answer only, no file or DB change. A short protest ("뭐하냐", "??", ";;", "~라니깐", "~했잖아") → [When corrected](#when-corrected), no progress report. An image instruction → first line `이미지에서 읽은 대상: …`. "왜 안 돼", "원인" → cause and fix first. <a id="db-modes"></a>SQL text or anything reaching a DB → read [DB modes](references/db-modes.md) (text only / test with rollback / keep test data / apply) and write the mode in the contract.
3. Before the first edit, write the **work contract** at the top of the answer; names, formulas and conditions copied exactly. A one-line fix needs only the first two lines; `데이터`/`DB` only for data or DB tasks.

   ```
   지시: ① <user's words as written> ② …
   작업 유형: 지정 수정 | 동작 보존 정리 | 규칙에 맞춘 재작성  (several objects: <object> = <type>, …)
   바뀌면 안 되는 것: <result columns, amount basis, what the user said to leave>
   데이터: 한 행 = <unit> / 키 = <columns> / 값 출처 = <column ← table> / 식 = <user's formula as written>
   DB: 텍스트만 | 롤백 테스트 | 테스트 데이터 유지 | 반영 — <DB name>
   형제 파일: <same-role file in the target project> → 따른 점: <2–3 items>
   ```
4. A request spanning several objects (new screen + new SP + related screens/SPs): [feature](references/feature.md).
5. When another host or model fits the task, or an independent piece of it, better than this one, send it through [dispatch](../dispatch/SKILL.md). Keep here only work that needs this conversation's context and pieces that edit the same file. Say in one line where it goes before sending.

<a id="scope"></a>
## Task types and scope

One table for every ACE skill and hook; sql, erp, csharp and every lessons file follow it. Classify per object in `작업 유형:` (a new SP is `rewrite`, the existing screen that calls it stays `targeted`). The stated contract takes precedence over keyword guesses; honor negations such as "재작성하지 말고". A new `.sql` file for an existing object keeps that object's type. Ambiguous → targeted.

| Type | User words (examples, Korean as spoken) | Scope |
| --- | --- | --- |
| targeted (지정 수정) — default | "고쳐", "추가해", "바꿔", "~만", "다른 건 건드리지 마", feature add, bug fix | Only the asked part. Lines the agent writes follow the rules. Pre-existing violations elsewhere: list file:line, do not fix, do not ask each time. |
| format-only (동작 보존 정리) | "서식만", "줄만 맞춰", "들여쓰기", "결과 바뀌면 안 돼" | Whole-file layout (incl. dropping `DBO.` on tables). Logic, JOINs, conditions, lock hints, results unchanged; logic violations listed only. |
| rewrite (규칙에 맞춘 재작성) | "정리해줘", "우리 스타일로", "다시 짜줘", "재작성", new SP / new screen, copy-to-new object | Whole file to the rules (incl. removing lock hints). If results of an existing object can change, put `원본과 달라지는 경우` with rows/values at the top. |

- **Logic** = any change that can alter a result row, a value, a lock or what gets written; **layout** = everything else. The language skill names its borderline cases.
- Do not swap a banned pattern for another banned one (CTE → `#temp`); use the form the language skill names and run its checker on the whole file. Two rules conflict: follow the one that changes fewer results and name the conflict at the top.
- LINQ and staging tables only when the user asks or a same-role sibling uses them for the same job. Build only when asked.

<a id="reference-vs-target"></a>
## Reference vs target

A screen or SP from another project that the user names is a reference for layout and behavior only. Code, Designer and SQL style follow same-role siblings **in the target project**; members, arguments and flags that exist only in the reference are not used. When copying into a new object, drop arguments, checks and overwrites the new object never uses. No reference named: pick the sibling yourself (same module, same role, newest by the user). No same-role sibling: take the nearest same-role file in the target (same project, closest module) and say which in `형제 파일`; do not ask. Never base the work on another project's file the user did not name.

## Iron law

```
Do each instruction as the user said it, add nothing they did not ask for, and call done only what you have evidence for.
```

| Excuse | Reality |
| --- | --- |
| "It was in the original" | The original shows behavior. If the new result never uses it or it can never be true, drop it |
| "The ACE rules say so" | The user's words and the target's sibling code come first; follow the sibling and note the difference |
| "The checker passes" / "It should work" | PASS proves layout only. Paste the result for the user's own key and condition, or write `미확인` |
| "You stopped me / the connection dropped" | Without tool output saying so, state no cause; quote the failed command and its error |
| "A correction looked necessary" / "Today's data gives the same result" | Use the user's formula as given and keep business conditions; show worrying rows as examples |

<a id="when-corrected"></a>
## When corrected

1. Name in one line what was wrong in the last result; apology at most one line. Fix it now; ask only about a choice that changes the result and that the source cannot settle.
2. One spot is an example: re-read this task's created or changed files, fix every case of the same kind and write `같은 유형 N곳 수정: file:line, …`. Places the user excluded ("~만", "X는 건드리지 마") stay excluded: list them as `제외 유지: file:line`. "전부" widens to this session and SPs applied the same day.
3. Record it per [compound](references/compound.md) and write `교정 기록에 추가: <title>`. If the rule was right and you misread it, do not edit the skill.

<a id="finish"></a>
## Finish

Verify through source → DB query → screen (screen only when asked). When SPs or screens changed, have them reviewed with fresh eyes: [review](../review/SKILL.md) (Claude Code: the `ace-reviewer` agent). Then report each instruction with its evidence using the template and evidence table in [report](references/report.md); read it before the final answer or any "done" claim.

<a id="work-files-and-cleanup"></a>
## Files and operations

Work files go to a task folder in `%TEMP%`; for deliverables and `.sql` files, use [where files go](references/files.md#where-files-go). Reconnecting MCP/DB, stopping your own processes and removing your temp files need no question. Commits and pushes follow [publishing](references/files.md#publishing). Backups (`_BAK`), cleanup and the operations table: [files](references/files.md).
