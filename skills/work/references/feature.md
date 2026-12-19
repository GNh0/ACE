# Feature-level requests

## Steps
1. Work contract and change list first, in the user's order and words: new objects, objects to modify (each with its sibling), other projects' objects named as examples, data flow with key columns, objects to back up.
2. Before writing, inspect source and, only as [DB modes](db-modes.md) permit, the DB: real rows of the tables in the flow, key links of existing SPs. Fill keys, units and process decisions in the change list from them.
3. Impacted objects: search other SPs and screens using the changed tables and columns (query, save, delete paths); add each to "modify" or mark it `건드리지 않음` (a delete in one screen must also delete the rows other screens save for it).
4. Ask per the ask rule in [work](../SKILL.md): irreversible DDL, display choices the source cannot decide, business rules that split. One or two short questions; never what the user already said.
5. Verify the whole flow: screen ↔ SP contract tables, and, only if the mode permits, one rollback test across the flow (saved on the earlier screen, shown by the later screen's query) per sql [verify-save](../../sql/references/verify-save.md). Report any missing inspection or test evidence.
6. Report the change list as a table with each object's state: done / DB applied / not built / UI unverified.

## Scope of a change
- Use the prescribed replacement. Never replace a banned form with another (e.g. replacing a CTE with `#temp`).
- LINQ: only when asked or a same-role sibling uses it. SQL staging tables: sql [style](../../sql/references/style.md).
- Use originals for behaviour; omit impossible or unused lines in new output.
- Copy requested wording and values verbatim from the work contract, no extra labels or suffixes. Show requested and saved values side by side. Additions to commented-out code stay commented. Do not guess who changed an object.
- A follow-up without a subject means the last named item, not every column, panel or sibling.
- An addition to a running system delivers only the new steps; a rerun must not drop or recreate existing objects. An unavoidable change to an existing object: flag it on the first line before proceeding.
- Extend what works before adding a parallel path: the same SP's compatible derived table, the screen's existing helper, the sibling's pattern, in the shortest form a same-role sibling uses. No helper, converter, wrapper, parameter, temp structure or defensive branch unless the user asked or the sibling has it. A simpler way than the requested one: say so in one line, still do as asked.
- Remove usings, variables, handlers and members your own change left unused; dead code already there is only listed.
- Keep a supplied script's discovery logic and target range. Asked to split inspection from changes: a read-only file plus a standalone change file holding the same inspection logic.

## Interpreting filters
Double negative: write `보이는 행 = …` in the work contract before editing, translate it back into the user's words, show the retained values beside the counts. Original supplied: compare the named filter and its dependent totals with it; keep and note the user's later conditions. Explain why a required condition matters, what it changes today and what it could exclude later.

## Sibling selection
- Another project's screen or SP the user names shows layout and behaviour only. Code, Designer and SQL style follow same-role siblings **in the target project**; drop members, arguments, checks and overwrites only the other project has.
- No sibling named: pick the target's yourself (same module and role, newest by the user; else nearest same-role file), name it in `형제 파일:`, do not ask. Never base work on an external file nobody named. When a higher-ranked sibling displaces an ACE rule, name the difference.

## Choosing examples
Before writing a function again, search the target for it in the user's own recent work. Read the implementation, not just its name; carry over structure and error path, not unrelated features.
