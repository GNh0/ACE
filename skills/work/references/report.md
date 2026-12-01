# Final report and evidence

Read this before the final answer of a development task and before any "done", "applied" or "works" claim. Part of [work Finish](../SKILL.md#finish).

## Verification order

Verify through source → DB query → screen (screen only when the user asks). Do not use GUI tools (computer use, browsers) for what source or DB can show; never close a window the user opened. DB runs follow the [DB modes](db-modes.md).

## Evidence per claim

| Claim | Evidence needed | Not enough |
| --- | --- | --- |
| Source changed | Changed `file:line` | A plan, "반영했다" |
| Applied to the DB | Definition hash or `OBJECT_DEFINITION` compared after applying | Having sent the command |
| It builds | Build command and its result (0 errors) | Checker PASS |
| It works on screen | What you saw on screen when asked, or the user's confirmation | DB rows, "나와야 함" |
| The data the user named is now right | A successful tool result for the changed object and the named key and condition; use the committed run for keep test data or apply | A submitted command, a failed run, other data, checker PASS |
| The cause is X / since when | A rerun on the definition and data of that time (backup SP, copy DB) | A guess from today's data |
| Layout rules kept | The checker's `ACE-CHECK` line | — (proves layout only) |

Red flag: `~일 것`, `~해야 함`, `범위 밖` or `PASS` offered as proof of done. Stop and fill the table.

## Report template

Fix real review findings and list the rest. Then go back to the contract's instruction list:

```
결론: <됐다 / 일부 / 안 됐다> 한 줄
| # | 지시(사용자 말) | 상태 | 위치·증거 |
| ① | … | 완료 / 부분 / 안 함(이유) | file:line, 실행 결과, 또는 미확인 |
추가한 것: <지시에 없는데 넣은 것과 이유, 없으면 "없음">
범위 밖 위반: <지정 수정에서 남긴 기존 위반 file:line, 없으면 "없음">
DB: <텍스트만 / 롤백 테스트 / 테스트 데이터 유지(DB·키) / 반영(DB·객체·해시)>
확인하지 않은 것: <빌드·DB 반영·화면 중 하지 않은 것>
```
