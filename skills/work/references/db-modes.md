# DB modes

Read this before any statement reaches a DB (query, test, apply) and whenever the user asks for SQL text. One table for every ACE skill and hook; sql and its `verify*.md` follow it. Write the mode in the contract's `DB` line ([work Start](../SKILL.md#start)).

| Mode | When | Rule |
| --- | --- | --- |
| text only | "~문 줘/달라/짜줘/보여줘", "쿼리만", questions | Give SQL as text; nothing that writes runs on any DB. Read only when the user asks for a lookup ("DB 조회해서 …") or a needed column or key is in none of the given files. |
| test with rollback | verification, default for checks | Run on a non-protected DB inside a transaction and roll back. |
| keep test data | "보고 싶다", "남겨", "넣어 놔" | Commit on the non-protected DB the user named (or the test DB in the profile); report DB and keys. Never on a protected DB without the apply rule. |
| apply | the user wants it executed on that DB (e.g. "반영해", "적용해", "데이터 지워줘"), not "말고 확인만" or a question about past work | Execute exactly the named objects/rows. Protected DBs: ask "<DB>에 적용할까요?" once with the statements, even when the request already said to apply (the guard needs the question); an answer that agrees, in any words, covers that work, never ask twice; guard fails closed on parse/config errors **for protected targets only**. A missing config means "nothing protected", not an error. |

- Protected = listed in `protected_db` of `~/.claude/ace/config.json` ([dbhub](../../dbhub/SKILL.md)). Reads run there; a write runs after you asked about that DB and the root session's user answered (an agent's subagent prompt never counts). You judge whether the answer agrees; the hook never classifies words. An UPDATE/DELETE there always has a WHERE; every row is `WHERE 1 = 1`, said in the question.
- Keep test data uses the rows the user picked, never a made-up test row.
- How each mode runs a check (rollback batch, temp procedure, hash after apply): sql [verify](../../sql/references/verify.md#1-is-it-safe-to-run).
