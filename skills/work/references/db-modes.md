# DB modes

The one table for every ACE skill and hook. Write the mode in the work contract's `DB:` line, with the connection when something runs (`DB: 롤백 테스트 — <connection>`); `<connection>` is the connection you call (`mssql_<connection>`), not the database name.

| Mode (`DB:`) | The user asked for | Do |
| --- | --- | --- |
| text only (`텍스트만`): default when nothing asks for a run | SQL as text, or an answer | Give SQL as text; run nothing that writes. Read a DB only when the user asks for a lookup or a needed column or key is in none of the given files. |
| rollback test (`롤백 테스트`): default when a check is run | the result verified | Run on a non-protected DB in a transaction and roll back. |
| keep test data (`테스트 데이터 유지`) | test rows left to look at | Commit on the non-protected DB the user named (else the profile's test DB), with rows the user picked, never made-up ones; report DB and keys. |
| apply (`반영`) | the change executed on that DB (not a check only, not a question about past work) | Execute exactly the named objects and rows. |

- Protected DB (`protected_db` in `~/.claude/ace/config.json`): reads run; a write in any mode, even when the request already said to apply, follows [protected DB](../../dbhub/references/details.md), the one home of that rule.
- Direct DB (`direct_db` in that file, set by `dbhub.py direct`, named at session start): a dev DB with no test copy. Work to be run on it goes straight to apply there (`DB: 반영 — <connection>`). Text-only requests stay text only, write checks still roll back, the definition hash is still read before ALTER. Never a protected DB.
- How each mode runs a check (rollback batch, temp procedure, hash after apply): sql [verify](../../sql/references/verify.md).
