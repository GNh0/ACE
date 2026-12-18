# Work lessons

Matching entries override rules, except what to change per task type: that is always the [task-type table](../SKILL.md#scope). Format: [compound.md](compound.md).

---

### SQL files go in the solution's parent folder (2026-11-20, PROJECT_A XM100500)
- Mistake: saved the SP under `SQL\date\` inside the solution, then moved it wrongly twice more.
- Rule: follow [where files go](files.md#where-files-go) to choose and report the destination without asking.

### The reference is for layout and function only (2026-11-20)
- Mistake: copied another project's screen verbatim ("진짜 복사해서 쳐 가져오셨네요").
- Rule: style from same-role siblings of the target. [SKILL.md](../SKILL.md#reference-vs-target)

### ACE not used on its own (2026-11-25, PROJECT_A XM200150 label)
- Mistake: a Claude session changed `XM200150.cs` and `XM200150_LABEL_RPT.*` for three turns without any ACE skill, then loaded only the csharp SKILL.md (no lessons, no reports.md) and never the erp skill. User: "XM200150 라벨 출력 수정 채팅에서는 스킬 알아서 안쓴거같은데".
- Rule: SQL/C# edits load the language skill (+ erp for framework screens/SPs) and read its lessons and the task-table document before the first edit.
- Check: Stop hook `doc_reasons` (no ACE skill on .sql/.cs edits; skill loaded but no rule document opened before the first write; framework screen without erp), block once.
- Revision (2026-12-09, PROJECT_A screen and SP fixes over four days): a chat that began with a pasted query and "원인파악만" changed SPs on the DB and two screens through short replies ("이걸로", "익설로") without one ACE skill; the Stop check skipped both (small code-behind edits, DB-side changes). User: "애새끼들이 c#,sql개발하는데 왜 계속 ace스킬을 쳐 알아서 안쓰지??". Check: PreToolUse `ace_skill_gate.py` stops the first SQL/C# change of a session (a written .sql/.cs source or a writing SQL batch) until work and the language skill are loaded, once per session and skill.
- Exception (2026-11-27, PROJECT_B event-handler removal): two blocks for a one-handler removal re-read the skills and found nothing; user: "너무 빡빡한거같은데? 필요없이 훅을 가져다 쓴거같은?". The exception is the Stop check's: it does not block a small code-behind change (≤ 15 changed lines per file, at most 3 files, no Designer file, no .sql, no caption/text assignment, not a new file) for missing skills or rule documents; `check_designer.py` still runs on it and blocks on a failure. The PreToolUse skill gate (the 2026-12-09 revision above) still asks once per session for work and the language skill. When a block is due it names every missing skill at once (csharp·erp). Ambiguous correction phrases ("그게 아니라 ~되게", "~하지 마") trigger the lesson hint only after the agent's own edit in the previous turn.

### Dispatch only on explicit words (2026-11-25)
- Mistake: the dispatch skill triggered only on phrases like "나눠서 시켜줘"; work never pointed to it, so multi-object and batch tasks ran on one host.
- Mistake (2026-12-09): the 7.0 rebuild kept only a multi-object pointer to dispatch and dropped "without being asked" and the headroom read, so new chats never checked usage or credit and never routed. User: "Open AI 크레딧이나 아니면 다른 모델들 사용량같은거 원래 계속 체크했었잖아 그거 아예 체크를 안한다?? 분배도 아예 없고?" (decision 2026-11-25: "그냥 어떤 작업에 더 좋은 모델이면 그냥 알아서 그 플랫폼 그 모델로 쓰는거아냐?").
- Rule: work Start [step 3](../SKILL.md#routing) — beyond a small change, read `dispatch.py usage` without being asked, pick the best host and model per piece, write it in the contract's `배정:` line, and send what does not belong here through dispatch; context-bound and same-file edits stay here.
- Check: Stop hook `work_notes` — a change beyond a small change with no `배정:` line gets a notice (never a block); dispatch workers are exempt. API credit routing was removed in 7.1.0 (user, 2026-12-14: "api호출해서 크레딧 쓰는부분 그냥 빼줄래?? cli 호출들만 있으면 될거같네"). Size limits are in [dispatch](../../dispatch/SKILL.md).

### No real data in the public repository (2026-11-25)
- Mistake: README listed the real project files, framework names and a live DB connection name although the user had said not to; the rest of the repository also carried real project, DB, table, screen, framework and person names as examples. User: "README에 저렇게 넣지말라고했는데 실제 프로젝트명을 왜넣었지", "GITHUB 예시같은곳에 실제 사용하는 데이터들의 예시를 왜 넣어두냐고".
- Rule: everything in the repository (README, SKILL.md, references, lessons, scripts, comply fixtures) uses the made-up example profile (`ExampleLib`, `FrmBase`, `ux` controls, `SY100T`, `XX100100`, `PROJECT_A`, `PROD_ERP`). Real names live only in the local `~/.claude/ace/profile/` (profile.md, profile.json, designer.json, projects/). Before every commit `python -B scripts/check_public.py` must pass. [erp profile](../../erp/references/profile.md)

### Hooks read facts, never the user's words (2026-12-07, ACE hooks)
- Mistake: hooks classified the user's request and replies with word lists (approval phrases, "정리해줘" = rewrite, protest words, "work request" regexes), so ordinary wording was misread and blocked. User: "이런 키워드를 하드코딩해가지고 반영하는쪽에 구분을 하면 장난치냐??".
- Rule: what the user meant is your judgment; state it in the contract (`작업 유형:`, `DB:`) and the report. Hooks check only what they can see: files, SQL, tool results, your contract lines, whether you asked and the user answered.

## Scope

### Keep the requested change exact (2026-12-14)
- Mistake: Requested text grew extra words, commented code became active and a rerun recreated existing objects.
- Rule: Preserve the exact text and execution state and make additions safe to rerun. [feature.md](feature.md#scope-of-a-change)

### Resolve short follow-ups narrowly (2026-12-14)
- Mistake: A request about one cell was applied to every column.
- Rule: Use the last named target when a follow-up omits it. [feature.md](feature.md#scope-of-a-change)

### Preserve script discovery (2026-12-14)
- Mistake: A supplied script lost automatic discovery when fixed targets replaced it.
- Rule: Keep discovery and the target range in both the inspection and standalone change files. [feature.md](feature.md#scope-of-a-change)

### State which rows remain (2026-12-14)
- Mistake: A double negative reversed a filter and changed the result.
- Rule: Write the retained values into the contract and check the counts against the supplied baseline. [feature.md](feature.md#interpreting-filters)

### Keep product documentation focused (2026-12-14)
- Mistake: A product introduction described other tools and previous attempts.
- Rule: Document the product and its implementation without internal history or comparisons. [files.md](files.md#product-documentation)

## Verification

### Reproduce the reported output (2026-12-14)
- Mistake: Current source was used to dismiss an earlier result and date the failure.
- Rule: Trace the actual output and verify the historical definition and data before dating a fault. [report.md](report.md#reproducing-a-failure)

### Rate each requirement first (2026-12-14)
- Mistake: An incidental benefit was called partial support for an impossible core feature.
- Rule: Rate each core requirement against current evidence before suggesting alternatives. [report.md](report.md#requirements-review)

### Recheck every listed file (2026-12-14)
- Mistake: Only the cited lines were fixed and later correction turns skipped verification.
- Rule: Check the entire list against the rules and user examples, completing authorized fixes and verification in the same turn. [report.md](report.md#full-recheck)
