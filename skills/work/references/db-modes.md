# DB modes

Read this before any statement reaches a DB (query, test, apply) and whenever the user asks for SQL text. One table for every ACE skill and hook; sql and its `verify*.md` follow it. Write the mode in the contract's `DB` line ([work Start](../SKILL.md#start)).

| Mode | When | Rule |
| --- | --- | --- |
| text only | "~문 줘/달라/짜줘/보여줘", "쿼리만", questions about what happened | Give SQL as text. No DB calls (including reads) on any DB. |
| test with rollback | verification, default for checks | Run on a non-protected DB inside a transaction and roll back. |
| keep test data | "보고 싶다", "남겨", "넣어 놔" | Commit on the non-protected DB the user named (or the test DB in the profile); report DB and keys. Never on a protected DB without the apply rule. |
| apply | explicit execute verb on that DB ("반영해", "적용해", "실행해", "수정해/지워/변경해" on data) not negated ("말고", "하지 마", "건드리지 마", "~만 줘") and not aimed at another DB | Execute exactly the named objects/rows. Protected DBs only with this; guard fails closed on parse/config errors **for protected targets only**. A missing config means "nothing protected", not an error. |

- Protected = listed in `protected_db` of `~/.claude/ace/config.json` ([dbhub](../../dbhub/SKILL.md)). Protected writes require approval from the real user message in the root session, not from an agent's subagent prompt. A polite request to execute ("반영해줄래?", "적용해 주실래요?") counts; asking whether it already happened does not.
- Approval covers only the protected DB, named tables/SPs, and any specified keys/rows. An UPDATE/DELETE without WHERE on a protected DB needs an explicit "전체" / "모두" / "all". The guard is the first check; dbhub independently requires a fresh guard approval record (DB, objects, expiry at most five minutes).
- Keep test data uses the rows the user picked, never a made-up test row.
- How each mode runs a check (rollback batch, temp procedure, hash after apply): sql [verify](../../sql/references/verify.md#1-is-it-safe-to-run).
