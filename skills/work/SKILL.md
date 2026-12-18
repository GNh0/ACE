---
name: work
description: Use before the first edit of any SQL, C# or PowerBuilder development request (file changes, new screens or SPs, bug causes, data-fix statements), and whenever the user objects to the previous result ("뭐하냐", "??", "~라니깐", "다보라고"). Use together with the language skill (sql, csharp, pb). Not for questions that only explain code and change nothing.
---

# Work method

Reply to the user in Korean: conclusion first (됐다 / 일부 / 안 됐다, 예 / 아니오), in the user's own screen and column names, no invented terms.
Precedence: user instruction > same-role sibling files in the target project > ACE rules > general habits (SQL exception: user's SQL layout rules win; target sibling wins for structure/approach; details: [SQL precedence](../sql/references/style.md#sql-precedence)).
Do the work and self-checks yourself, unless [step 3](#routing) sends a piece to another host. Open only the references a step names, one at a time.

<a id="start"></a>
## Start
1. Lessons: read `references/lessons.md` of each ACE skill you use and `~/.claude/ace/lessons/<skill>.md` (newer wins). Matching entries come before rules, except the task-type table below.
2. Intent: question/review/"전달해줘"/"직접 생성하지 말고" → answer only, no edits or DB calls. Short protest ("뭐하냐", "??", ";;", "~라니깐", "~했잖아") → [When corrected](#when-corrected), no progress report. Image → first line `이미지에서 읽은 대상: …`. "왜 안 돼"/"원인" → cause and fix first. <a id="db-modes"></a>SQL text or DB work → read [DB modes](references/db-modes.md) and write the mode in the contract.
3. <a id="routing"></a>Host and model, without being asked: for work beyond a small change (any new file, more than 3 files, or more than 15 changed lines in a file), read `dispatch.py usage` (Claude, Codex, Antigravity headroom). Pick the host and model that fit each piece best ([dispatch](../dispatch/SKILL.md) step 3; every piece runs on that host's CLI subscription). When that is not this host, send it through dispatch. Write the choice in the contract's `배정:` line and say it in one line before sending (`Codex(gpt-6.2-sol)에 맡깁니다: …`) and review what comes back. Keep here only small changes, decisions a brief cannot carry, and pieces that edit the same file as another.
4. Before the first edit, write the **work contract** at the top (copy names, formulas, conditions verbatim; a small change (≤ 15 changed lines per file in at most 3 files, no new file) needs lines 1–2, plus `DB:` when SQL text or DB work is involved (the Stop check reads a missing DB line as rollback); `데이터`/`DB` only for data/DB tasks):
   ```
   지시: ① <user's words as written> ② …
   작업 유형: 지정 수정 | 동작 보존 정리 | 규칙에 맞춘 재작성  (several objects: <object> = <type>, …)
   바뀌면 안 되는 것: <result columns, amount basis, what the user said to leave>
   데이터: 한 행 = <unit> / 키 = <columns> / 값 출처 = <column ← table> / 식 = <user's formula as written>
   DB: 텍스트만 | 롤백 테스트 | 테스트 데이터 유지 | 반영 — <DB name>
   형제 파일: <same-role file in the target project> → 따른 점: <2–3 items>
   배정: 여기 | <host>(<model>) — 사용량 claude <n>% · codex <n>% · agy <n>%, <이유>  (per piece when split)
   ```
5. Multi-object request (new screen + SP + related objects): read [feature](references/feature.md).

<a id="scope"></a>
## Task types and scope
One table for every ACE skill and hook. Classify per object in `작업 유형:` (new SP = `rewrite`, existing caller screen = `targeted`). Stated contract beats keyword guesses; honor negations ("재작성하지 말고"); new `.sql` for an existing object keeps its type. Ambiguous → targeted.

| Type | User words (examples, Korean as spoken) | Scope |
| --- | --- | --- |
| targeted (지정 수정) — default | "고쳐", "추가해", "바꿔", "~만", "다른 건 건드리지 마", feature add, bug fix | Only the asked part. Lines you write follow the rules. Pre-existing violations elsewhere: list file:line, do not fix or ask each time. |
| format-only (동작 보존 정리) | "서식만", "줄만 맞춰", "들여쓰기", "결과 바뀌면 안 돼" | Whole-file layout (incl. dropping `DBO.` on tables). Logic, JOINs, conditions, lock hints, results unchanged; logic violations listed only. |
| rewrite (규칙에 맞춘 재작성) | "정리해줘", "우리 스타일로", "다시 짜줘", "재작성", new SP / new screen, copy-to-new object | Whole file to the rules (incl. removing lock hints). If results of an existing object can change, put `원본과 달라지는 경우` with rows/values at the top. |

- **Logic** = anything that can change result rows, values, locks, or writes; **layout** = everything else (language skill names borderline cases). Never swap one banned pattern for another (CTE → `#temp`). Conflicting rules: take the one changing fewer results and note it at the top. LINQ/staging tables only when asked or a same-role sibling uses them; build only when asked.

<a id="reference-vs-target"></a>
## Reference vs target
For a new feature, look for [the user's implementation](references/feature.md#choosing-examples) first. For short follow-ups or rerunnable scripts check [scope](references/feature.md#scope-of-a-change); for double negatives check [retained rows](references/feature.md#interpreting-filters).
Another project's named screen/SP is a reference for layout and behavior only; code, Designer, and SQL style follow same-role siblings **in the target project** (drop reference-only members, args, checks, and overwrites). No reference named: pick the target sibling yourself (same module/role, newest by the user; else nearest same-role file in the target) and name it in `형제 파일`; do not ask, and never base work on an unnamed external file.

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
| "It is safer" / "It is more reusable" | Unasked helpers, checks and options are additions. Extend what exists or use the sibling's shortest form ([scope](references/feature.md#scope-of-a-change)) |
| "A correction looked necessary" / "Today's data gives the same result" | Use the user's formula as given and keep business conditions; show worrying rows as examples |

<a id="when-corrected"></a>
## When corrected
For a full recheck, [check every listed file](references/report.md#full-recheck) in the same turn.
1. State in one line what was wrong (apology ≤ 1 line) and fix it now; ask only when a choice changes the result and sources cannot settle it.
2. Re-read this task's changed files, fix every same-kind case (`같은 유형 N곳 수정: file:line, …`), keep user-excluded spots untouched (`제외 유지: file:line`), and widen "전부" to this session and same-day SPs.
3. Record per [compound](references/compound.md) (`교정 기록에 추가: <title>`); if you misread a right rule, do not edit the skill.

<a id="finish"></a>
## Finish
Verify source → DB → screen (screen only when asked). When SPs or screens changed beyond a small change or a pure-layout edit (no logic or contract change), run a fresh-eyes [review](../review/SKILL.md): Claude Code `ace-reviewer`; Codex and Antigravity a [dispatch](../dispatch/SKILL.md) review piece on another host, or the review skill in a fresh session. Report every instruction with evidence using [report](references/report.md) before the final answer or any "done" claim.

<a id="work-files-and-cleanup"></a>
## Files and operations
Work files go to a task folder in `%TEMP%`; deliverables, `.sql` placement, `_BAK` backups, cleanup, self-approved operations (reconnect, stop own processes, remove temp files), and publishing rules: read [files](references/files.md) when those apply.
