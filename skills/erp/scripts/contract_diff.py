"""Compare a screen's calls to a stored procedure with the procedure's definition (static facts, never run).
python contract_diff.py <screen.cs> <procedure.sql> [--source <select_procedure.sql> ...]

Rows follow erp contract.md: call and transaction (1), parameters sent vs declared (2, 3), @WORKTYPE values (4),
XML TableName vs OPENXML node (5), row states sent vs GBN read (6), OPENXML WITH columns vs the screen's field
names and the given SELECT procedures' result columns (7), OUTPUT parameters (12).
Status `mismatch` only when the source settles it (every argument of the call was read, the guard is unconditional,
the TableName is set in the calling method before the XML is built); anything the tool could not follow is `check`,
and `match` is static only.
The ace MCP server serves it as `contract_diff`.
"""
import json
import os
import re
import sys

sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.abspath(__file__))
SKILLS = os.path.dirname(os.path.dirname(HERE))
for sub in (('csharp', 'scripts'), ('sql', 'scripts')):
    sys.path.insert(0, os.path.join(SKILLS, *sub))
import cs_outline as CS  # noqa: E402
import cs_parse  # noqa: E402
import sp_outline as SP  # noqa: E402
import tsql_parse as T  # noqa: E402

STATES = {'Added': 'NEW', 'Modified': 'MOD', 'Deleted': 'DEL', 'Unchanged': 'UNC'}


def split_name(name):
    parts = name.replace('[', '').replace(']', '').split('.')
    return (parts[-2] if len(parts) > 1 else None), parts[-1]


def same_procedure(literal, sp):
    """The screen literal names this procedure: same name, and the same schema when the literal gives one."""
    schema, name = split_name(literal)
    if name.upper() != sp['name'].upper():
        return False
    return schema is None or schema.upper() == (sp.get('schema') or 'dbo').upper()


def row(no, title, status, details):
    return {'row': no, 'contract': title, 'status': status, 'details': details}


def worst(statuses):
    return 'mismatch' if 'mismatch' in statuses else 'check' if 'check' in statuses else 'match'


def through_wrapper(c):
    return any(u['issue'].startswith('the call goes through') for u in c['unresolved_args'])


def doubt(c, p=None):
    """Why the call or the parameter cannot settle a verdict (None when it can)."""
    if c.get('preprocessor'):
        return 'the call is inside #if %s' % c['preprocessor']
    if through_wrapper(c):
        return 'the call goes through a method of this file'
    if p is not None:
        if p.get('unsure'):
            return p['unsure']
        if p.get('conditional'):
            return 'sent on some paths only'
        if p.get('value_varies'):
            return 'the value differs by path'
        if p.get('direction_varies'):
            return 'the direction differs by path'
    return None


def check_params(calls, sp):
    declared = {p['name']: p for p in sp['params']}
    details, st = [], []
    for c in calls:
        sent = {}
        for p in c['params']:
            if p.get('name') and p['direction'] != 'return':  # a return value is not an argument of the procedure
                sent.setdefault(p['name'], []).append(p)
        unread = c['unresolved_args'] or any(not p.get('name') for p in c['params'])
        if unread:
            st.append('check')
            details.append({'call_line': c['line'], 'issue': 'arguments not read; a parameter reported missing may be '
                            'sent through them', 'args': c['unresolved_args'] or
                            [p.get('name_text') for p in c['params'] if not p.get('name')]})
        elif not c['params']:
            unread = True
            st.append('check')
            details.append({'call_line': c['line'], 'issue': 'the call passes only the procedure name; parameters may '
                            'be added elsewhere (a command object, a wrapper), so missing ones are checks'})
        if c.get('preprocessor'):
            unread = True
            st.append('check')
            details.append({'call_line': c['line'], 'issue': 'the call is inside #if %s' % c['preprocessor']})
        for ps in sent.values():
            for p in ps:
                if p.get('unsure'):
                    st.append('check')
                    details.append({'call_line': c['line'], 'param': p['name'], 'screen_line': p.get('line'),
                                    'issue': 'the parameter may be changed where this tool cannot follow: %s'
                                             % p['unsure']})
        for n, ps in sent.items():
            if n not in declared:
                st.append('check' if c['unresolved_args'] or any(doubt(c, p) for p in ps) else 'mismatch')
                details.append({'call_line': c['line'], 'param': n, 'screen_line': ps[0].get('line'),
                                'issue': 'sent but not declared by the procedure' +
                                         (' (on some paths)' if all(p.get('conditional') for p in ps) else '')})
        for n, d in declared.items():
            ps = sent.get(n)
            if d['output']:
                if not ps:
                    st.append('check')
                    details.append({'call_line': c['line'], 'param': n, 'issue': 'OUTPUT parameter not passed'})
                elif all(p['direction'] == 'input' for p in ps):
                    st.append('check')
                    details.append({'call_line': c['line'], 'param': n, 'screen_line': ps[0].get('line'),
                                    'issue': 'passed as input; the screen cannot read what the procedure sets'})
                continue
            if not ps:
                if d['default'] is None:
                    st.append('check' if unread else 'mismatch')
                    details.append({'call_line': c['line'], 'param': n, 'procedure_line': d['line'],
                                    'issue': 'declared without default, not sent' +
                                             (' among the arguments read' if unread else '')})
                continue
            if d['default'] is None and all(p.get('conditional') for p in ps):
                st.append('check')
                details.append({'call_line': c['line'], 'param': n, 'screen_line': ps[0].get('line'),
                                'procedure_line': d['line'], 'issue': 'sent only on some paths and the procedure '
                                'has no default'})
            for p in ps:
                if d['default'] is not None or p['direction'] != 'input':
                    continue
                if p.get('null') == 'explicit':
                    st.append('check' if doubt(c, p) or c['unresolved_args'] else 'mismatch')
                    details.append({'call_line': c['line'], 'param': n, 'screen_line': p.get('line'),
                                    'procedure_line': d['line'], 'issue': 'value null: ADO.NET does not send it and '
                                    'the procedure has no default'})
                elif p.get('null') == 'may_be_null':
                    st.append('check')
                    details.append({'call_line': c['line'], 'param': n, 'value': p.get('value'),
                                    'screen_line': p.get('null_line'), 'procedure_line': d['line'],
                                    'issue': 'value may be null (ADO.NET then sends nothing) and the procedure has '
                                             'no default; check every branch that reaches the call'})
    return row('2, 3', 'parameters', worst(st) if st else 'match', details or [
        '%d call(s): every sent parameter is declared and every parameter without default is sent' % len(calls)])


def check_worktype(calls, sp):
    # a guard decides only when every call reaches it: not nested, and no earlier RETURN/GOTO can leave first
    top = [g for g in sp['worktype_guards'] if not g['nested'] and 'after_exit_line' not in g]
    soft_guard = any(not g['nested'] and 'after_exit_line' in g for g in sp['worktype_guards'])
    accepted = None
    for g in top:
        if 'accepts' in g:
            accepted = set(g['accepts']) if accepted is None else accepted & set(g['accepts'])
    rejected = {v for g in top for v in g.get('rejects', [])}
    complex_guard = any(g.get('complex') for g in top) or soft_guard
    # a branch handles a value when it is not nested and does not raise (an IF that raises rejects the value)
    branch = sorted({v.upper() for w in sp['worktype_checks'] for v in w['values']
                     if w['op'] in ('=', 'IN') and not w['nested'] and not w.get('raises')})
    nested = {v.upper() for w in sp['worktype_checks'] for v in w['values']
              if w['op'] in ('=', 'IN') and w['nested'] and not w.get('raises')}
    norm = {n['line']: n['literals'] for n in sp.get('worktype_normalized', [])}
    assigned = [x for x in sp.get('worktype_assigned') or [] if x not in norm]  # trimming/defaulting is followed
    det = [{'branches': branch, 'accepted_by_guard': sorted(accepted) if accepted is not None else None,
            'rejected_by_guard': sorted(rejected) or None,
            'guards': [{k: g[k] for k in g} for g in sp['worktype_guards']] or None}]
    st = []
    for c in calls:
        ps = [p for p in c['params'] if p.get('name') == '@WORKTYPE']
        for p in ps:
            v = (p.get('value') or '').strip()
            lit = re.fullmatch(r'"(\w*)"', v)
            if p.get('value_varies') or doubt(c, p):
                st.append('check')
                det.append({'call_line': c['line'], 'sent': [v] + (p.get('alternatives') or []),
                            'issue': '%s; match each value to a branch' % (doubt(c, p) or 'the value differs by path')})
                continue
            if assigned:
                st.append('check')
                det.append({'call_line': c['line'], 'sent': v, 'procedure_lines': assigned,
                            'issue': 'the procedure assigns @WORKTYPE itself; the value the branches see may differ'})
                continue
            if not lit:
                st.append('check')
                det.append({'call_line': c['line'], 'sent': v or None, 'issue': 'value known only at run time; list '
                            'the values it can take (edit-mode enum, select type) and match each to a branch'})
                continue
            val = lit.group(1).upper()
            touched = [ln for ln, lits in norm.items() if val in lits or lit.group(1) != val]
            if touched:
                st.append('check')
                det.append({'call_line': c['line'], 'sent': lit.group(1), 'procedure_lines': touched,
                            'issue': 'the procedure rewrites this value before the branches; read those lines'})
                continue
            refused = (accepted is not None and val not in accepted) or val in rejected
            if refused and not complex_guard:
                st.append('mismatch')
                det.append({'call_line': c['line'], 'sent': lit.group(1), 'issue': 'the procedure rejects it',
                            'guard_lines': [g['line'] for g in top if 'complex' not in g]})
            elif refused or complex_guard:
                st.append('check')
                det.append({'call_line': c['line'], 'sent': lit.group(1), 'issue': 'a guard this tool cannot settle '
                            '(complex condition, or an earlier RETURN may leave first); read the guard lines'})
            elif val in branch:
                st.append('match')
                det.append({'call_line': c['line'], 'sent': lit.group(1), 'branch': True})
            else:
                st.append('check')
                det.append({'call_line': c['line'], 'sent': lit.group(1), 'issue':
                            'named only in a nested branch; read the conditions around it' if val in nested else
                            'no branch names it; it runs the statements outside the branches'})
    return row(4, '@WORKTYPE', worst(st) if st else 'check', det)


def check_xml(calls, sp):
    untied = sorted({v.upper() for g in sp.get('gbn_checks', []) if not g['nodes'] for v in g['values']})
    det5, st5, det6, st6 = [], [], [], []
    nodes = {}  # one XML parameter may feed several OPENXML nodes
    for x in sp['xml_sources']:
        nodes.setdefault((x['param'] or '').upper(), []).append(x['node'])
    for x in sp['xml_sources']:
        for c in calls:
            for p in [q for q in c['params'] if q.get('name') == (x['param'] or '').upper()]:
                xml = p.get('xml')
                base = {'call_line': c['line'], 'param': x['param'], 'node': x['node'], 'procedure_line': x['line']}
                if not xml:
                    st5.append('check')
                    det5.append(dict(base, value=p.get('value'), issue='XML not traced to a builder and table in '
                                     'this file; check its TableName'))
                    continue
                item = dict(base, builder_line=xml['builder_line'], table_var=xml['table_var'],
                            table_name=xml.get('table_name'), screen_line=xml.get('table_name_line'))
                alts = xml.get('alternatives')
                if alts and x['node'] is not None and not doubt(c, p):
                    names = [z.get('table_name') for z in alts]
                    settled = all(n is not None and z.get('table_name_scope') == 'method' and
                                  not z.get('table_name_unsure') and not z.get('element_name_arg')
                                  for n, z in zip(names, alts)) and 'unknown' not in xml.get('other_values', [])
                    item = dict(base, table_names=[{'name': z.get('table_name'), 'screen_line': z.get('table_name_line'),
                                                    'builder_line': z['builder_line']} for z in alts])
                    others = nodes.get(x['param'].upper(), [])
                    if settled and all(n == x['node'] for n in names):
                        st5.append('match')
                    elif settled and all(n != x['node'] and n not in others for n in names):
                        st5.append('mismatch')
                        item['issue'] = 'different name on every path that builds the XML'
                    else:
                        st5.append('check')
                        item['issue'] = 'the XML is built on several paths; compare each TableName'
                    det5.append(item)
                elif x['node'] is None:
                    st5.append('check')
                    det5.append(dict(item, issue='OPENXML path is not a literal'))
                elif xml.get('table_name') is None:
                    st5.append('check')
                    det5.append(dict(item, elsewhere=xml.get('table_name_elsewhere'),
                                     issue='no TableName set on this table before the XML is built in this method '
                                           '(a getter, another method or the base class may set it)'))
                else:
                    same = xml['table_name'] == x['node']
                    other_node = not same and xml['table_name'] in nodes.get(x['param'].upper(), [])
                    why = ('set outside the method' if xml.get('table_name_scope') != 'method' else
                           xml.get('table_name_unsure') or xml.get('xml_unsure') or
                           ('the builder also gets an element name "%s"' % xml['element_name_arg']
                            if xml.get('element_name_arg') else doubt(c, p)))
                    if other_node:
                        item['issue'] = 'feeds another OPENXML node of the same parameter'
                        st5.append('check')
                    else:
                        st5.append('match' if same and not why else 'check' if why else 'mismatch')
                        if not same:
                            item['issue'] = ('case differs' if xml['table_name'].upper() == x['node'].upper()
                                             else 'different name') + (' (%s)' % why if why else '')
                        elif why:
                            item['issue'] = why
                    det5.append(item)
                states = [STATES[s] for s in xml['states']]
                tied = [g for g in sp.get('gbn_checks', []) if x['node'] and x['node'] in g['nodes']]
                read = sorted({v.upper() for g in tied if g.get('op', '=') in ('=', 'IN') for v in g['values']})
                negated = sorted({v.upper() for g in tied if g.get('op', '=') not in ('=', 'IN') for v in g['values']})
                d6 = {'call_line': c['line'], 'param': x['param'], 'node': x['node'],
                      'builder_line': xml['builder_line'], 'builder': xml['builder'],
                      'states_sent': states or '(builder default)', 'procedure_reads_gbn': read or None}
                if untied:
                    d6['gbn_not_tied_to_a_node'] = untied
                if negated:
                    d6['gbn_other_comparisons'] = negated
                if not states or (read and any(s not in read for s in states)) or untied or negated or \
                        xml.get('xml_unsure') or doubt(c, p):
                    st6.append('check')
                det6.append(d6)
    det5 = [json.loads(d) for d in dict.fromkeys(json.dumps(d, sort_keys=True) for d in det5)]
    det6 = [json.loads(d) for d in dict.fromkeys(json.dumps(d, sort_keys=True) for d in det6)]
    return [row(5, 'XML TableName vs OPENXML node', worst(st5) if st5 else 'check', det5 or ['no XML parameter sent']),
            row(6, 'row states vs GBN', worst(st6) if st6 else 'match' if det6 else 'check',
                det6 or ['no XML builder traced'])]


def screen_indexers(screen):
    """Field names used as `["X"]` indexers in the screen code (string tokens, so comments do not count)."""
    src = cs_parse.Source(CS.read_text(screen))
    out = {}
    for k, t in enumerate(src.toks):
        if t.kind == 'str' and k and src.toks[k - 1].text == '[' and k + 1 < len(src.toks) and \
                src.toks[k + 1].text == ']' and re.fullmatch(r'\w+', t.value or ''):
            out.setdefault(t.value, 'indexer (%s:%d)' % (os.path.basename(screen), src.line(t.start)))
    return out


def check_columns(sp, screen, designer, sources):
    fields = {}
    for g in designer.get('grids', []):
        for col in g['columns']:
            if col['field']:
                fields.setdefault(col['field'], 'grid %s column %s (Designer:%d)' % (g['grid'], col['name'], col['line']))
    for fp in designer.get('field_properties', []):
        fields.setdefault(fp['value'], '%s.%s (Designer:%d)' % (fp['control'], fp['property'], fp['line']))
    for s in sources:
        so = SP.outline(s)
        for rs in so['result_sets']:
            for name in rs['columns']:
                fields.setdefault(name, '%s result set at line %d' % (so['name'], rs['line']))
    weak = screen_indexers(screen)
    upper = {}
    for k, v in list(fields.items()) + list(weak.items()):
        upper.setdefault(k.upper(), (k, v))
    det, st = [], []
    for x in sp['xml_sources']:
        missing, case, only_idx, unknown = [], [], [], []
        for col in x['columns']:
            n = col.get('xml_name')
            if n is None:
                unknown.append({'column': col['name'], 'pattern': col.get('pattern')})
                continue
            if n == 'GBN' or n in fields:
                continue
            if n in weak:
                only_idx.append({'column': n, 'where': weak[n]})
            elif n.upper() in upper:
                case.append({'column': n, 'screen_has': upper[n.upper()][0], 'where': upper[n.upper()][1]})
            else:
                missing.append(n)
        st.append('check' if missing or case or only_idx or unknown or not x['columns'] else 'match')
        det.append({'node': x['node'], 'procedure_line': x['line'], 'with_columns': len(x['columns']) or
                    'none read (WITH <table> or no WITH clause): compare with the table schema',
                    'not_found': missing, 'case_differs': case, 'only_in_indexers': only_idx,
                    'pattern_not_read': unknown})
    det.append('looked in: Designer grid FieldName and *Field* properties%s (exact case; XML names are case-sensitive),'
               ' then ["X"] indexers in the screen. A column not found arrives NULL unless the table gets it another '
               'way (the SELECT schema, a code assignment)'
               % ('; result columns of ' + ', '.join(os.path.basename(s) for s in sources) if sources else ''))
    return row(7, 'OPENXML WITH columns vs screen fields', worst(st) if st else 'check', det)


def diff(screen, procedure, sources=()):
    if screen.lower().endswith('.designer.cs'):
        raise ValueError('give the screen code file (X.cs); its Designer file is read with it')
    outline = CS.outline(screen)
    code_outline, designer = outline['code'], outline.get('designer') or {}
    sp = SP.outline(procedure)
    calls = [c for c in code_outline['sp_calls'] if same_procedure(c['sp'], sp)]
    for name in [] if calls else sp.get('other_procedures', []):  # the file holds several procedures
        other = SP.outline(procedure, name=name)
        found = [c for c in code_outline['sp_calls'] if same_procedure(c['sp'], other)]
        if found:
            sp, calls = other, found
            break
    res = {'screen': code_outline['file'], 'procedure': sp['file'], 'sp': sp['name'],
           'calls': [{'line': c['line'], 'call': c['call'], 'in_method': c['in_method']} for c in calls]}
    if sp.get('other_procedures'):
        res['other_procedures_in_file'] = sp['other_procedures']
    if not calls:
        named = [o for o in code_outline['other_sp_names'] if same_procedure(o['text'], sp)]
        res['rows'] = [row(0, 'call', 'check', ['the screen never calls %s in a form this tool reads; search the '
                                                'designer, base class and constants before comparing' % sp['name']]
                           + [{'named_at': o['line'], 'context': o['context']} for o in named])]
        res['summary'] = {'mismatch': 0, 'check': 1, 'match': 0}
        return res
    rows = [row(1, 'call and transaction', 'check', [{
        'screen': ['%s:%d %s(' % (os.path.basename(screen), c['line'], c['call']) for c in calls],
        'procedure': ['%s:%d %s' % (os.path.basename(procedure), t['line'], t['statement']) for t in sp['transaction']]
        or ['no transaction statement'],
        'rule': 'erp save-call.md: the call that opens the transaction decides what the procedure may hold'}]),
        check_params(calls, sp)]
    if sp['worktype_checks'] or sp['worktype_guards']:
        rows.append(check_worktype(calls, sp))
    if sp['xml_sources']:
        rows += check_xml(calls, sp)
        rows.append(check_columns(sp, screen, designer, list(sources)))
    if any(p['output'] for p in sp['params']):
        rows.append(row(12, 'OUTPUT', 'check', [{
            'procedure_sets': ['%s line %d (%s)' % (o['param'], o['line'], o['via']) for o in sp['output_assignments']]
            or 'never set',
            'screen_reads': ['%s line %d' % (r['param'], r['line']) for r in code_outline['output_reads']] or 'never read',
            'rule': 'a branch without SET leaves it NULL; check how the screen uses the value'}]))
    res['rows'] = rows
    res['summary'] = {s: sum(1 for r in rows if r['status'] == s) for s in ('mismatch', 'check', 'match')}
    return res


if __name__ == '__main__':
    argv = sys.argv[1:]
    srcs = [argv[i + 1] for i, a in enumerate(argv) if a == '--source' and i + 1 < len(argv)]
    pos = [a for i, a in enumerate(argv) if a != '--source' and (i == 0 or argv[i - 1] != '--source')]
    if len(pos) != 2:
        print(__doc__)
        sys.exit(2)
    sys.stdout.reconfigure(encoding='utf-8', errors='backslashreplace')
    print(json.dumps(diff(pos[0], pos[1], srcs), ensure_ascii=False, indent=1))
