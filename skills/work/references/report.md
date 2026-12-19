# Final report and evidence

## Verification order
Source → DB query → screen (screen only when the user asks). No GUI tools (computer use, browsers) for what source or DB can show. DB runs follow [DB modes](db-modes.md).

- **Reproducing a failure.** Before changing anything pick the check that shows the failure (the user's row, key or screen value) and run it; after the fix rerun it, plus one for a case that must stay unchanged. Start from the actual file, export or row the user saw, not a substitute; if current source differs, trace how that output was produced. Date a change from the definition and data of the reported period; an empty modification timestamp does not rule out a manual edit. State what could not be reproduced.
- **Full recheck.** Complete all authorized corrections and verification this turn; review alone authorizes no edits. Read every listed file whole (code, Designer, called SPs) and the corrections and project notes that apply. Compare each relevant rule table line by line with the files and the user's [examples](feature.md), including rules the checker misses. Search all targets for the reported pattern before editing; check structure (parenthesis depth), not just text matches. Give a verdict per target. On every correction repeat the applicable checks, SP contract and scenario tables and the [review decision](../SKILL.md#finish), and read the final output before claiming completion. Same-DB comparison: sql [verify](../../sql/references/verify.md), when the DB mode permits.
- **Requirements review.** Before alternatives, rate each requirement against the current system in a table with `file:line` or table evidence: `가능` only when all conditions hold, `부분` only for a working part of the core function (name the gaps), `불가` when the core cannot work even if a side effect matches, `미확인` without evidence.

## Evidence per claim
| Claim | Evidence needed | Not enough |
| --- | --- | --- |
| Source changed | Changed `file:line` | A plan, or a bare statement that it was applied |
| Applied to the DB | For an SP, matching normalized hashes after apply per [sql verify](../../sql/references/verify.md); otherwise compare the resulting definition | Having sent the command |
| It builds | Build command and its result (0 errors) | Checker PASS |
| It works on screen | What you saw on screen when asked, or the user's confirmation | DB rows, or an expectation that it should appear |
| The data the user named is now right | A successful tool result for the changed object, named key and condition; the committed run for keep test data or apply | A submitted command, a failed run, other data, checker PASS |
| The cause is X / since when | A rerun on the definition and data of that time (backup SP, copy DB) | A guess from today's data |
| You were stopped / the connection dropped | Tool output saying so: the failed command and its error | Assumption |
| Layout rules kept | The checker's `ACE-CHECK` line | - (proves layout only) |

Red flag: `~일 것`, `~해야 함`, `범위 밖` or `PASS` offered as proof of done. Stop and fill the table, or write `미확인`.

## Review handoff
When [Finish](../SKILL.md#finish) requires review, hand over the request, task type per object, changed files and originals. On Claude Code use its exclusive `ace-reviewer`; elsewhere use a [dispatch](../../dispatch/SKILL.md) review piece on another host or [review](../../review/SKILL.md) in a fresh session.

## Report template
List unresolved review findings and answer the work contract's instruction list:

```
결론: <됐다 / 일부 / 안 됐다> 한 줄
| # | 지시(사용자 말) | 상태 | 위치·증거 |
| ① | … | 완료 / 부분 / 안 함(이유) | file:line, 실행 결과, 또는 미확인 |
추가한 것: <지시에 없는데 넣은 것과 이유, 없으면 "없음">
범위 밖 위반: <지정 수정에서 남긴 기존 위반 file:line, 없으면 "없음">
DB: <텍스트만 / 롤백 테스트 / 테스트 데이터 유지(DB·키) / 반영(DB·객체·해시)>
확인하지 않은 것: <빌드·DB 반영·화면 중 하지 않은 것>
```
