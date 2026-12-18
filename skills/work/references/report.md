# Final report and evidence

Read this before the final answer of a development task and before any "done", "applied" or "works" claim. Part of [work Finish](../SKILL.md#finish).

## Verification order

Verify through source → DB query → screen (screen only when the user asks). Do not use GUI tools (computer use, browsers) for what source or DB can show; never close a window the user opened. DB runs follow the [DB modes](db-modes.md).

### Reproducing a failure

Before changing anything, decide the check that shows the failure (the user's row, key or screen value) and run it; after the fix run the same check again and one for a case that must stay unchanged. Start with the actual file, export or row the user saw, not a newly generated substitute. If current source differs, trace how that output was produced. Use the definition and data from the reported period to date the change; an empty modification timestamp does not rule out a manual edit. State what could not be reproduced.

### Full recheck

Read every listed file in full, including code, Designer and called SPs. Reopen the applicable lessons and project notes. Compare each relevant rule table line by line with the files and the [user's examples](feature.md#choosing-examples), including rules the checker misses. Search all targets for the reported pattern before editing; check structure (e.g. parenthesis depth), not just text matches. Give a verdict per target.

For a correction, fix all in-scope occurrences in that turn, respecting exclusions and [task types](../SKILL.md#scope). A review alone makes no edits. On every correction repeat the applicable checks, contract and scenario tables and [review decision](../SKILL.md#finish); read the final output before claiming completion. For procedures use the [same-DB comparison](../../sql/references/verify.md#2-select-sp-comparison) when permitted.

### Requirements review

Before alternatives, rate each requirement against the current system in a table with file:line or table evidence. Use `가능` only for all conditions, `부분` only for a working part of the core function (name the gaps), and `불가` when the core cannot work even if a side effect matches. Mark missing evidence `미확인`.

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
