# Feature-level requests

One instruction often covers several objects: a new screen, a new SP and changes to related screens/SPs, e.g. "PROJECT_B_1 에서 XD100100 를 참조만 하고 이걸 XQ500100으로 … XS100500랑 XS200100 … 단조LOTNUM도 같이 저장". The most frequent corrections are a misunderstood business flow, then missing DB application and missed dependent screens/tables.

## Steps

1. **Work contract and change list first** (contract: [SKILL.md](../SKILL.md#start) step 4), in the user's order and words: new objects, objects to modify, references, data flow with key columns, objects to back up.
2. **Investigate source and DB before writing.** Read the real rows of the tables in the flow and the key links of the existing SPs; fill keys, units and process decisions in the change list from them.
3. **Impacted objects.** Search other SPs and screens that use the changed tables/columns (query, save and delete paths). Add each to "modify" or mark it "건드리지 않음". Example: deleting in XP500100 must also delete the XS210T rows that XP200100/XP200500 save.
4. **Ask only real decisions**: irreversible DDL, display choices the source cannot decide, business rules that split (when a receipt becomes possible, which C/T when an item has several). One or two short questions; never ask what the user already said, never guess instead of asking.
5. **Per object, apply the language skills**: screens csharp, SPs sql, plus erp on framework-based projects. Write each object's style basis (target-project sibling, [reference vs target](../SKILL.md#reference-vs-target)) in the change list.
6. **Verify the whole flow**: screen ↔ SP contract tables, and one rollback test across the flow (save on the earlier screen → appears in the later screen's query) per the sql skill's verification.
7. **Report** the change list as a table with each object's state: done / DB applied / not built / UI unverified ([Finish](../SKILL.md#finish)).

## Scope of a change

- Copy requested wording and values verbatim from the contract, without extra labels or suffixes. Show requested and saved values side by side. Keep additions to commented-out code commented. Do not guess who changed an object.
- A follow-up without a subject refers to the last named item, not every column, panel or sibling. Use the narrower reading and note it; ask before changing anything whose meaning is still unclear.
- For an addition to a running system, deliver only the new steps. Check a rerun will not drop or recreate existing objects. Flag unavoidable changes to existing objects on the first line before proceeding.
- Extend what already works before adding a parallel path: reuse the same SP's compatible derived table, the screen's existing helper or the sibling's pattern. Write the shortest form a same-role sibling uses. Add no helper, converter, wrapper, parameter, temp structure or defensive branch unless the user asked or the sibling has it. If a simpler way than the requested one exists, say so in one line and still do as asked.
- Remove usings, variables, handlers and members that your own change left unused. Pre-existing dead code is only listed.
- Keep a supplied script's discovery logic and target range. When asked to split inspection from changes, deliver a read-only file and a standalone change file including the same inspection logic.

## Interpreting filters

For a double negative, write `보이는 행 = …` in the contract before editing. Translate it back to the user's words, then show the retained values beside the counts. When the original is already supplied, compare the named filter and its dependent totals with that original; preserve and note the user's later conditions. Explain why a required condition matters, what it changes today and what it could exclude later.

## Choosing examples

Search the target for the same function in the user's own recent work before writing it again. Read the matching implementation, not just its name. Carry over the structure and error path, not unrelated features. For SQL, see [block layout](../../sql/references/style.md#sql-precedence).
