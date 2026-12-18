# DB modes

Read this before any statement reaches a DB (query, test, apply) and whenever the user asks for SQL text. One table for every ACE skill and hook; sql and its `verify*.md` follow it. Write the mode in the contract's `DB` line ([work Start](../SKILL.md#start)).

| Mode | When | Rule |
| --- | --- | --- |
| text only | "~문 줘/달라/짜줘/보여줘", "쿼리만", questions | Give SQL as text; nothing that writes runs on any DB. Read only when the user asks for a lookup ("DB 조회해서 …") or a needed column or key is in none of the given files. |
| test with rollback | verification, default for checks | Run on a non-protected DB inside a transaction and roll back. |
| keep test data | "보고 싶다", "남겨", "넣어 놔" | Commit on the non-protected DB the user named (or the test DB in the profile); report DB and keys. Never on a protected DB without the apply rule. |
| apply | the user wants it executed on that DB (e.g. "반영해", "적용해", "데이터 지워줘"), not "말고 확인만" or a question about past work | Execute exactly the named objects/rows. Protected DBs: [protected DB](../../dbhub/references/details.md#protected-db), asked even when the request already said to apply; the guard fails closed on parse/config errors **for protected targets only**. A missing config means "nothing protected", not an error. |

- Direct = listed in `direct_db` of the same file (`dbhub.py direct`; the session-start line names them): a dev DB with no test copy. When the work is to be run on it, "apply" is already said for this chat: no apply question, no search for a test DB, contract line `DB: 반영 — <connection>`. Text-only requests stay text only, write checks still roll back, and the definition check before ALTER still runs. Never a protected DB.
- Protected = listed in `protected_db` of `~/.claude/ace/config.json`. Reads run there; writes follow [protected DB](../../dbhub/references/details.md#protected-db), the one home of that rule.
- Keep test data uses the rows the user picked, never a made-up test row.
- How each mode runs a check (rollback batch, temp procedure, hash after apply): sql [verify](../../sql/references/verify.md#1-is-it-safe-to-run).
