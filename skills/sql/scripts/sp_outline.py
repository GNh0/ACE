"""Outline a stored procedure definition with line numbers: facts only, no verdicts.
python sp_outline.py <definition.sql>

Parameters (type, default, OUTPUT), @WORKTYPE comparisons and the guards that reject values, transaction statements,
OPENXML sources and WITH columns, written tables, result-set SELECTs and their column names, RAISERROR/THROW,
EXEC calls and OUTPUT assignments. Statements come from a token parser (tsql_parse.py), not line patterns.
The ace MCP server serves it as `sql_outline`.
"""
import json
import os
import re
import sys

sys.dont_write_bytecode = True
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from check_sql import read_sql, write_targets, statement_end  # noqa: E402
from make_rollback_test import parse  # noqa: E402
import tsql_parse as T  # noqa: E402

LIST_END = {'FROM', 'INTO', 'WHERE', 'GROUP', 'HAVING', 'ORDER', 'UNION', 'EXCEPT', 'INTERSECT', 'OPTION', 'FOR'}
NOT_ALIAS = {'END', 'NULL', 'ASC', 'DESC'}
NOT_BEFORE_ALIAS = {'AND', 'OR', 'NOT', 'IS', 'LIKE', 'IN', 'BETWEEN', 'COLLATE', 'THEN', 'ELSE', 'WHEN', 'CASE',
                    'SELECT', 'DISTINCT', 'TOP', 'AS'}
RAISES = {'RAISERROR', 'THROW', 'RETURN'}
STOPS = {'RAISERROR', 'THROW'}
QUIET = {'RETURN', 'ROLLBACK', 'PRINT', 'SET'}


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
    body = st['children'] if st['kind'] == 'BEGIN' else [st]
    flat = []
    for c in body:
        flat += c['children'] if c['kind'] == 'BEGIN' else [c]
    for c in flat:
        if c['kind'] == 'SET' and any(t.up in ('SELECT', 'EXEC', 'EXECUTE') for t in toks[c['a']:c['b']]):
            return False
    kinds = [c['kind'] for c in flat]
    return any(k in STOPS for k in kinds) and all(k in STOPS | QUIET for k in kinds)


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


def worktype(src, sts, body):
    toks = src.toks
    comps = T.comparisons(src, body, len(toks), lambda t: t.up == '@WORKTYPE')
    spans = []  # (a, b, context, nested)
    for st, depth, _ in T.walk(sts):
        if 'cond' in st:
            spans.append((st['cond'][0], st['cond'][1], st['kind'], depth > 0))
        elif not st.get('children'):
            spans.append((st['a'], st['b'], st['kind'], depth > 0))
    checks = []
    for c in comps:
        inside = [s for s in spans if s[0] <= c['tok'] < s[1]]
        ctx = min(inside, key=lambda s: s[1] - s[0]) if inside else (0, 0, None, False)
        checks.append({'line': src.line(toks[c['tok']].start), 'op': c['op'], 'values': c['values'],
                       'statement': ctx[2], 'nested': ctx[3]})
    exits = sorted(st['a'] for st, _, _ in T.walk(sts) if st['kind'] in ('RETURN', 'GOTO'))
    guards, chained = [], set()
    for st, depth, _ in T.walk(sts):
        if st['kind'] != 'IF' or st['a'] in chained:
            continue
        cur = st.get('else')
        while cur is not None and cur['kind'] == 'IF':  # an ELSE IF is judged with its chain
            chained.add(cur['a'])
            cur = cur.get('else')
        a, b = st['cond']
        own = [c for c in comps if a <= c['tok'] < b]
        if not own:
            continue
        g = {'line': src.line(toks[st['a']].start), 'nested': depth > 0}
        before = [x for x in exits if x < st['a']]
        if before:  # a value that leaves through an earlier RETURN/GOTO never reaches this guard
            g['after_exit_line'] = src.line(toks[before[-1]].start)
        if raises(st.get('then'), toks):
            verdict = accepts_or_rejects(src, a, b, own)
            if verdict:
                guards.append(dict(g, **verdict))
            continue
        chain, cur = [], st  # IF … ELSE IF … ELSE <raise>
        while cur is not None and cur['kind'] == 'IF':
            ca, cb = cur['cond']
            chain.append(accepts_or_rejects(src, ca, cb, [c for c in comps if ca <= c['tok'] < cb]))
            cur = cur.get('else')
        if cur is not None and raises(cur, toks) and all(chain):
            if all('rejects' in c for c in chain):  # positive tests only: the final ELSE rejects the rest
                g['accepts'] = sorted({v for c in chain for v in c['rejects']})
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


def write_kind(line, table):
    """INSERT/UPDATE/DELETE/MERGE/TRUNCATE that writes `table` on this line (`IF … INSERT INTO T` → INSERT)."""
    up = line.upper()
    at = up.find(table.upper())
    found = [(m.start(), m.group(1)) for m in re.finditer(r'\b(INSERT|UPDATE|DELETE|MERGE|TRUNCATE)\b', up)]
    before = [k for p, k in found if at < 0 or p < at]
    if before:
        return before[-1]
    return found[0][1] if found else (up.split() or [''])[0]


def outline(path):
    raw = read_sql(path)
    src = T.Source(raw)
    toks = src.toks
    info = parse(raw, src)
    body = T.header(toks)['body']
    sts = T.statements(toks, body)
    every = [st for st, _, _ in T.walk(sts)]
    res = {'file': os.path.abspath(path), 'name': info['name'], 'schema': info['schema'],
           'lines': raw.count('\n') + 1, 'body_line': info['body_line']}
    res['params'] = [{'name': p['name'], 'type': p['type'], 'default': p['default'], 'output': p['output'],
                      'line': src.line(p['pos'])} for p in info['params']]
    res['worktype_checks'], res['worktype_guards'] = worktype(src, sts, body)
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
    lines = src.code.split('\n')
    writes = []
    for table, ln in write_targets(raw, src.code):
        writes.append({'line': ln, 'end_line': statement_end(lines, ln - 1) + 1,
                       'kind': write_kind(lines[ln - 1], table), 'table': table})
    res['writes'] = writes
    outs = {p['name'] for p in info['params'] if p['output']}
    result, assigns, errors, calls = [], [], [], []
    for st in every:
        k, a = st['kind'], st['a']
        if k == 'SELECT':
            items, end = select_items(toks, st)
            if items and items[0][0].kind == 'var' and len(items[0]) > 1 and items[0][1].up in T.ASSIGN:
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
    sys.stdout.reconfigure(encoding='utf-8')
    print(json.dumps(outline(sys.argv[1]), ensure_ascii=False, indent=1))
