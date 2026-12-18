"""Outline a stored procedure definition with line numbers: facts only, no verdicts.
python sp_outline.py <definition.sql>

Parameters (type, default, OUTPUT), @WORKTYPE comparisons and the guards that reject values, transaction statements,
OPENXML sources and WITH columns, written tables, result-set SELECTs and their column names, RAISERROR/THROW,
EXEC calls and OUTPUT assignments. Statements come from a token parser (tsql_parse.py), not line patterns.
The ace MCP server serves it as `sql_outline`.
"""
import json
import bisect
import os
import re
import sys

sys.dont_write_bytecode = True
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from check_sql import read_sql  # noqa: E402
from make_rollback_test import parse  # noqa: E402
import tsql_parse as T  # noqa: E402

LIST_END = {'FROM', 'INTO', 'WHERE', 'GROUP', 'HAVING', 'ORDER', 'UNION', 'EXCEPT', 'INTERSECT', 'OPTION', 'FOR'}
NOT_ALIAS = {'END', 'NULL', 'ASC', 'DESC', 'CURRENT_TIMESTAMP', 'CURRENT_USER', 'SESSION_USER', 'SYSTEM_USER', 'USER', 'DEFAULT'}
NOT_BEFORE_ALIAS = {'AND', 'OR', 'NOT', 'IS', 'LIKE', 'IN', 'BETWEEN', 'COLLATE', 'THEN', 'ELSE', 'WHEN', 'CASE',
                    'SELECT', 'DISTINCT', 'TOP', 'AS'}
EXITS = {'RETURN', 'GOTO', 'BREAK', 'CONTINUE'}
QUIET = EXITS | {'ROLLBACK', 'PRINT', 'SET'}


def select_items(toks, st):
    """(items as token lists, token that ends the list) for a SELECT statement."""
    i = st['head'] + 1
    d0 = toks[st['head']].depth
    if i < st['b'] and toks[i].up in ('ALL', 'DISTINCT'):
        i += 1
    if i < st['b'] and toks[i].up == 'TOP':
        i += 1
        i = T.close(toks, i) + 1 if i < st['b'] and toks[i].up == '(' else i + 1
        if i < st['b'] and toks[i].up == 'PERCENT':
            i += 1
        if i + 1 < st['b'] and toks[i].up == 'WITH' and toks[i + 1].up == 'TIES':
            i += 2
    items, cur, case, end = [], [], 0, None
    for k in range(i, st['b']):
        t = toks[k]
        if t.depth == d0 and t.kind == 'word':
            if t.up == 'CASE':
                case += 1
            elif t.up == 'END' and case:
                case -= 1
            elif not case and t.up in LIST_END:
                end = t
                break
        if t.depth == d0 and t.up == ',':
            items.append(cur)
            cur = []
        elif t.up != ';':
            cur.append(t)
    if cur:
        items.append(cur)
    return items, end


def output_name(src, item):
    """Column name a select-list item produces, '' for an expression without alias, '*' for a star."""
    if len(item) >= 3 and item[-2].up == 'COLLATE':
        item = item[:-2]
    if not item:
        return ''
    first, last = item[0], item[-1]
    if len(item) == 1 and first.kind == 'word' and first.up in NOT_ALIAS:
        return ''
    if len(item) >= 3 and first.kind in ('word', 'ident', 'str') and item[1].up == '=':
        return src.literal(first) if first.kind == 'str' else T.ident(src, first)
    if len(item) >= 3 and item[-2].up == 'AS' and last.kind in ('word', 'ident', 'str'):
        return src.literal(last) if last.kind == 'str' else T.ident(src, last)
    if last.up == '*':
        return '*'
    if all((t.kind in ('word', 'ident')) if n % 2 == 0 else t.up == '.' for n, t in enumerate(item)) and len(item) % 2:
        return T.ident(src, last)
    if len(item) >= 2 and last.kind in ('word', 'ident', 'str') and last.up not in NOT_ALIAS:
        prev = item[-2]
        if (prev.up == ')' or prev.kind in ('word', 'ident', 'str', 'num', 'var')) and prev.up not in NOT_BEFORE_ALIAS:
            return src.literal(last) if last.kind == 'str' else T.ident(src, last)
    return ''


def raises(st, toks):
    """The branch only rejects the call: RAISERROR/THROW, with nothing but RETURN, ROLLBACK, PRINT or a SET without a
    query around it. A branch that does work and then RETURNs, or only RETURNs, is not a guard."""
    if st is None:
        return False
    stack, raised = [st], False
    while stack:
        c = stack.pop()
        k, a, b = c['kind'], c['a'], c['b']
        if k == 'BEGIN':
            stack.extend(reversed(c['children']))
        elif k in EXITS:
            return raised
        elif k == 'THROW':
            raised = True
        elif k == 'RAISERROR':
            if a + 1 >= b or toks[a + 1].up != '(':
                return None
            e = T.close(toks, a + 1)
            commas = [j for j in range(a + 2, e) if toks[j].up == ',' and toks[j].depth == toks[a + 1].depth + 1]
            if len(commas) < 2 or commas[1] != commas[0] + 2:
                return None
            sev = toks[commas[0] + 1]
            if sev.kind != 'num' or not sev.up.isdecimal():
                return None
            raised = raised or int(sev.up) > 10
        elif k not in QUIET or (k == 'SET' and any(t.up in ('SELECT', 'EXEC', 'EXECUTE') for t in toks[a:b])):
            return False
    return raised


def shape(src, a, b, comps):
    """'and' / 'or' / 'one' / 'mixed' when condition toks[a:b] holds only these comparisons and connectors;
    None when it also tests something else (a row check, another variable): then it is not a value guard."""
    covered = set()
    for c in comps:
        covered.update(range(c['lo'], c['hi'] + 1))
    rest = {t.up for k, t in enumerate(src.toks[a:b], a) if k not in covered and t.up not in ('(', ')')}
    if not comps or not rest <= {'AND', 'OR'}:
        return None
    return 'mixed' if len(rest) > 1 else (rest.pop().lower() if rest else 'one')


def accepts_or_rejects(src, a, b, comps):
    """{'accepts': …} / {'rejects': …} / {'complex': True} / None for a raising IF condition."""
    sh = shape(src, a, b, comps)
    if sh is None:
        return None
    vals = sorted({v.upper() for c in comps for v in c['values']})
    neg = [c['op'] in ('<>', 'NOT IN') for c in comps]
    if all(neg) and sh in ('one', 'and'):
        return {'accepts': vals}
    if not any(neg) and sh in ('one', 'or'):
        return {'rejects': vals}
    return {'complex': True}


def statement_spans(sts):
    """Non-overlapping ranges: a condition or a simple statement, not its enclosing block."""
    for st, depth, _ in T.walk(sts):
        if 'cond' in st:
            yield *st['cond'], st, depth
        elif st['kind'] not in ('BEGIN', 'BEGIN TRY', 'BEGIN CATCH'):
            yield st['a'], st['b'], st, depth


def worktype(src, sts, body):
    toks = src.toks
    checks, facts = [], {}
    for a, b, st, depth in statement_spans(sts):
        own = T.comparisons(src, a, b, lambda t: t.up == '@WORKTYPE')
        raised = raises(st.get('then'), toks) if st['kind'] == 'IF' else False
        if st['kind'] == 'IF':
            facts[st['a']] = (raised, accepts_or_rejects(src, a, b, own))
        for c in own:
            checks.append({'line': src.line(toks[c['tok']].start), 'op': c['op'], 'values': c['values'],
                           'statement': st['kind'], 'nested': depth > 0, 'raises': raised is True})
    exits = sorted(st['a'] for st, _, _ in T.walk(sts) if st['kind'] in ('RETURN', 'GOTO', 'BREAK', 'CONTINUE'))

    def guard(st, depth):
        g = {'line': src.line(toks[st['a']].start), 'nested': depth > 0}
        before = bisect.bisect_left(exits, st['a'])
        if before:
            g['after_exit_line'] = src.line(toks[exits[before - 1]].start)
        return g

    guards, chained = [], set()
    for st, depth, _ in T.walk(sts):
        if st['kind'] != 'IF' or st['a'] in chained:
            continue
        chain, cur = [], st
        while cur is not None and cur['kind'] == 'IF':
            chain.append(cur)
            chained.add(cur['a'])
            cur = cur.get('else')
        verdicts = [facts[c['a']] for c in chain]
        raised, verdict = verdicts[0]
        positive = all(v and 'rejects' in v for _, v in verdicts)
        if len(chain) > 1 and positive:
            seen, accepted = set(), set()
            for member, (r, v) in zip(chain, verdicts):
                values = set(v['rejects']) - seen
                seen.update(v['rejects'])
                if r is True and values:
                    guards.append(dict(guard(member, depth), chain=True, rejects=sorted(values)))
                elif r is False:
                    accepted.update(values)
            if raises(cur, toks) and all(r is not None for r, _ in verdicts):
                guards.append(dict(guard(st, depth), accepts=sorted(accepted),
                                   else_line=src.line(toks[cur['a']].start)))
        elif raised and verdict:
            guards.append(dict(guard(st, depth), **verdict))
        elif raises(cur, toks) and all(v for _, v in verdicts):
            g = guard(st, depth)
            if positive and raised is False:
                g['accepts'] = verdict['rejects']
            else:
                g['complex'] = True
            g['else_line'] = src.line(toks[cur['a']].start)
            guards.append(g)
    return checks, guards


def exec_call(src, i, b, outs, assigns):
    """EXEC [@rc =] name args | EXEC (@sql) | EXEC @sql: name (None when dynamic) and line."""
    toks = src.toks
    j = i + 1
    if j + 1 < b and toks[j].kind == 'var' and toks[j + 1].up == '=':
        if toks[j].up in outs:
            assigns.append({'line': src.line(toks[j].start), 'param': toks[j].up, 'via': 'EXEC RETURN'})
        j += 2
    names = []
    while j < b and toks[j].kind in ('word', 'ident'):  # name or schema.name: words joined only by '.'
        names.append(T.ident(src, toks[j]))
        j += 1
        if j + 1 < b and toks[j].up == '.' and toks[j + 1].kind in ('word', 'ident'):
            j += 1
        else:
            break
    for k in range(j, b - 1):
        if toks[k].up in outs and toks[k + 1].up in ('OUTPUT', 'OUT'):
            assigns.append({'line': src.line(toks[k].start), 'param': toks[k].up, 'via': 'EXEC OUTPUT'})
    return {'line': src.line(toks[i].start), 'name': '.'.join(names) if names else None, 'dynamic': not names}


NORMALIZE = {'ISNULL', 'NULLIF', 'COALESCE', 'LTRIM', 'RTRIM', 'TRIM', 'UPPER'}


def normalization(src, a, b):
    """Literals of `SET @WORKTYPE = <expr>` when expr only trims, uppercases or defaults @WORKTYPE itself, else None.
    Such an assignment keeps every trimmed, uppercase value that is not one of its literals."""
    toks, lits, seen = src.toks, [], False
    while b > a and toks[b - 1].up == ';':
        b -= 1
    for i in range(a, b):
        t = toks[i]
        if t.kind == 'str':
            lits.append(src.literal(t).upper())
        elif t.up == '@WORKTYPE':
            seen = True
        elif not (t.up == '@WORKTYPE' or t.up in NORMALIZE or t.up in ('(', ')', ',')):
            return None
    return lits if seen else None


def worktype_normalized(src, every):
    """{position: literals} for SET @WORKTYPE = ISNULL(NULLIF(LTRIM(RTRIM(@WORKTYPE)), ''), 'X') and the like."""
    toks, out = src.toks, {}
    for st in every:
        a, b = st['a'], st['b']
        if st['kind'] == 'SET' and a + 3 < b and toks[a + 1].up == '@WORKTYPE' and toks[a + 2].up == '=':
            lits = normalization(src, a + 3, b)
            if lits is not None:
                out[toks[a + 1].start] = sorted(set(lits))
    return out


def worktype_assignments(src, every):
    toks, assigned = src.toks, set()
    var = '@WORKTYPE'
    for st in every:
        k, a, b = st['kind'], st['a'], st['b']
        if k == 'SET' and a + 2 < b and toks[a + 1].up == var and toks[a + 2].up in T.ASSIGN:
            assigned.add(toks[a + 1].start)
        elif k == 'SELECT':
            items, _ = select_items(toks, st)
            assigned.update(it[0].start for it in items if len(it) > 1 and it[0].up == var and it[1].up in T.ASSIGN)
        elif k == 'UPDATE':
            in_set = False
            for i in range(st['head'] + 1, b - 1):
                if toks[i].depth != toks[st['head']].depth:
                    continue
                if toks[i].up == 'SET':
                    in_set = True
                elif toks[i].up in ('FROM', 'WHERE', 'OUTPUT', 'OPTION'):
                    break
                elif in_set and toks[i].up == var and toks[i + 1].up in T.ASSIGN and toks[i - 1].up in ('SET', ','):
                    assigned.add(toks[i].start)
        elif k in ('EXEC', 'INSERT'):
            for i in range(a, b):
                if toks[i].up in ('EXEC', 'EXECUTE') and toks[i].depth == toks[a].depth:
                    for j in range(i + 1, b - 1):
                        if toks[j].up == var and (toks[j + 1].up in ('OUTPUT', 'OUT') or
                                                 j == i + 1 and toks[j + 1].up == '='):
                            assigned.add(toks[j].start)
        elif k == 'FETCH':
            into = next((i for i in range(a + 1, b) if toks[i].up == 'INTO'), b)
            assigned.update(t.start for t in toks[into:b] if t.up == var)
    return sorted({src.line(pos) for pos in assigned})


def gbn_checks(src, sts, xmls):
    """Tie row-state comparisons to XML row sources, not to unrelated table or variable checks."""
    toks = src.toks
    spans = list(statement_spans(sts))
    xml_at = {x['pos']: x['node'] for x in xmls if x['node']}
    tables = {}
    # First trace destinations filled directly from OPENXML, regardless of use order in the procedure.
    for a, b, st, _ in spans:
        nodes = {xml_at[t.start] for t in toks[a:b] if t.start in xml_at}
        if not nodes:
            continue
        dest = None
        if st['kind'] == 'INSERT':
            dest = T.write_target(src, st)
        elif st['kind'] == 'SELECT':
            _, end = select_items(toks, st)
            if end and end.up == 'INTO':
                i = next(i for i in range(a, b) if toks[i] is end)
                parts, _ = T.qualified(src, i + 1, b)
                dest = parts[-1] if parts else None
        if dest:
            tables.setdefault(dest, set()).update(nodes)

    def refs(a, b):
        sources = []
        for i, parts, alias in T.table_refs(src, a, b):
            nodes = ({xml_at[toks[i].start]} if toks[i].start in xml_at else tables.get(parts[-1], set()))
            sources.append((i, alias, nodes))
        return sources

    checks = []
    for a, b, st, _ in spans:
        comps = T.comparisons(src, a, b, lambda t: t.up == '@GBN' or
                              t.kind in ('word', 'ident') and T.ident(src, t).upper() == 'GBN')
        if not comps:
            continue
        # A SELECT inside parentheses has its own sources, but a function or predicate's parentheses do not.
        scope, parents, stack = {}, {-1: None}, [(-1, -1)]
        for j in range(a, b):
            if toks[j].up == '(':
                stack.append((j, stack[-1][1]))
            elif toks[j].up == ')' and len(stack) > 1:
                stack.pop()
            elif toks[j].up == 'SELECT' and len(stack) > 1 and stack[-1][0] != stack[-1][1]:
                opening, outer = stack[-1]
                parents[opening] = outer
                stack[-1] = (opening, opening)
            scope[j] = stack[-1][1]
        sources = {}
        for j, alias, nodes in refs(a, b):
            sources.setdefault(scope[j], []).append((alias, nodes))
        for c in comps:
            i = c['tok']
            nodes = set()
            if toks[i].kind != 'var':
                alias = T.ident(src, toks[i - 2]).upper() if i >= a + 2 and toks[i - 1].up == '.' else None
                current = scope[i]
                while current is not None:
                    candidates = [n for al, n in sources.get(current, []) if alias is None or alias == al]
                    if candidates:
                        if all(candidates):
                            nodes.update(set().union(*candidates))
                        break
                    current = parents[current] if alias is not None else None
            checks.append({'line': src.line(toks[i].start), 'op': c['op'], 'values': c['values'],
                           'nodes': sorted(nodes)})
    return checks


def outline(path, name=None):
    raw = read_sql(path)
    src, hd, others = T.procedure(T.Source(raw), name)
    toks = src.toks
    info = parse(raw, src)
    body = hd['body']
    sts = T.statements(toks, body)
    every = [st for st, _, _ in T.walk(sts)]
    res = {'file': os.path.abspath(path), 'name': info['name'], 'schema': info['schema'],
           'lines': raw.count('\n') + 1, 'body_line': info['body_line'], 'end_line': info['end_line']}
    if others:
        res['other_procedures'] = others
    res['params'] = [{'name': p['name'], 'type': p['type'], 'default': p['default'], 'output': p['output'],
                      'line': src.line(p['pos'])} for p in info['params']]
    res['worktype_checks'], res['worktype_guards'] = worktype(src, sts, body)
    res['worktype_assigned'] = worktype_assignments(src, every)
    res['worktype_normalized'] = [{'line': src.line(p), 'literals': v}
                                  for p, v in sorted(worktype_normalized(src, every).items())]
    res['gbn_checks'] = gbn_checks(src, sts, info['xmls'])
    tran = []
    for st in every:
        k, a = st['kind'], st['a']
        words = [t.up for t in toks[a:min(a + 3, st['b'])]]
        if k in ('BEGIN TRAN', 'BEGIN TRY', 'BEGIN CATCH'):
            tran.append((a, ' '.join(words[:2])))
        elif k in ('COMMIT', 'ROLLBACK'):
            tran.append((a, ' '.join(words[:2] if words[1:2] in (['TRAN'], ['TRANSACTION']) else words[:1])))
        elif k == 'THROW':
            tran.append((a, 'THROW'))
        elif k == 'SET' and words[1:3] == ['XACT_ABORT', 'ON']:
            tran.append((a, 'SET XACT_ABORT ON'))
    res['transaction'] = [{'line': src.line(toks[a].start), 'statement': s} for a, s in sorted(tran)]
    res['xml_sources'] = [{'line': x['line'], 'param': x['param'], 'path': x['path'], 'node': x['node'],
                           'columns': [dict(c, type=t) for c, (_, t) in zip(x['columns'], x['cols'])]}
                          for x in info['xmls']]
    writes = []
    for st in every:
        table = T.write_target(src, st)
        if table:
            writes.append({'line': src.line(toks[st['head']].start),
                           'end_line': src.line(toks[st['b'] - 1].end - 1),
                           'kind': st['kind'], 'table': table})
    res['writes'] = writes
    outs = {p['name'] for p in info['params'] if p['output']}
    result, assigns, errors, calls = [], [], [], []
    for st in every:
        k, a = st['kind'], st['a']
        if k == 'SELECT':
            items, end = select_items(toks, st)
            if items and len(items[0]) > 1 and items[0][0].kind == 'var' and items[0][1].up in T.ASSIGN:
                for it in items:
                    if it and it[0].up in outs and len(it) > 1 and it[1].up in T.ASSIGN:
                        assigns.append({'line': src.line(it[0].start), 'param': it[0].up, 'via': 'SELECT'})
            elif items and not (end is not None and end.up == 'INTO'):
                result.append({'line': src.line(toks[st['head']].start),
                               'columns': [output_name(src, it) or '(no name)' for it in items]})
        elif k == 'SET' and a + 2 < st['b'] and toks[a + 1].up in outs and toks[a + 2].up in T.ASSIGN:
            assigns.append({'line': src.line(toks[a].start), 'param': toks[a + 1].up, 'via': 'SET'})
        elif k in ('RAISERROR', 'THROW'):
            lit = None
            if k == 'RAISERROR' and a + 2 < st['b'] and toks[a + 1].up == '(' and toks[a + 2].kind == 'str':
                lit = src.literal(toks[a + 2])
            elif k == 'THROW' and a + 3 < st['b'] and toks[a + 3].kind == 'str':
                lit = src.literal(toks[a + 3])
            errors.append({'line': src.line(toks[a].start), 'statement': k, 'message': lit})
        if k in ('EXEC', 'INSERT'):
            for i in range(a, st['b']):
                if toks[i].up in ('EXEC', 'EXECUTE') and toks[i].kind == 'word' and toks[i].depth == toks[a].depth:
                    calls.append(exec_call(src, i, st['b'], outs, assigns))
    res['result_sets'] = result
    res['errors'] = errors
    res['exec_calls'] = calls
    res['output_assignments'] = sorted(assigns, key=lambda x: x['line'])
    return res


if __name__ == '__main__':
    if len(sys.argv) != 2:
        print(__doc__)
        sys.exit(2)
    sys.stdout.reconfigure(encoding='utf-8', errors='backslashreplace')
    print(json.dumps(outline(sys.argv[1]), ensure_ascii=False, indent=1))
