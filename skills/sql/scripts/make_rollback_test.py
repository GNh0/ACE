"""Draft a SAVE procedure rollback test batch.
python make_rollback_test.py <definition.sql> [--out <batch.sql>]
Extract what the definition provides and mark decisions with '-- TODO:'. See references/verify.md.
"""
import argparse
import os
import re
import sys

sys.dont_write_bytecode = True
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from check_sql import read_sql  # noqa: E402
import tsql_parse as T  # noqa: E402

GBN = {'NEW': 'NEW', 'EDIT': 'MOD', 'DELETE': 'DEL'}


def split_top(s):
    """Split on commas outside parentheses."""
    out, depth, cur = [], 0, ''
    for ch in s:
        depth += (ch == '(') - (ch == ')')
        if ch == ',' and depth == 0:
            out.append(cur)
            cur = ''
        else:
            cur += ch
    out.append(cur)
    return [x.strip() for x in out if x.strip()]


def close_paren(code, i):
    """Find the closing parenthesis for code[i]."""
    depth = 0
    for k in range(i, len(code)):
        depth += (code[k] == '(') - (code[k] == ')')
        if depth == 0:
            return k
    return len(code) - 1


def parse(raw, src=None, name=None):
    src, hd, others = T.procedure(src or T.Source(raw), name)
    toks = src.toks
    info = {'name': T.ident(src, hd['name']) if hd['name'] else '',
            'schema': T.ident(src, hd['schema']) if hd['schema'] else None, 'body_line': src.line(toks[hd['body']].start)
            if hd['body'] < len(toks) else None, 'end_line': src.line(toks[-1].end - 1)}
    if others:
        info['other_procedures'] = others
    params = []
    for part in hd['params']:
        p = [toks[i] for i in part]
        a = p[0].start
        start, end = (2 if len(p) > 1 and p[1].up == 'AS' else 1), len(p)
        if end > start and p[end - 1].up == 'READONLY':
            end -= 1
        output = end > start and p[end - 1].up in ('OUTPUT', 'OUT')
        if output:
            end -= 1
        eq = next((i for i in range(start, end) if p[i].up == '='), end)
        if eq <= start:
            continue
        typ = ' '.join(src.text(p[start].start, p[eq - 1].end).split()).upper()
        default = src.text(p[eq + 1].start, p[end - 1].end) if eq + 1 < end else None
        params.append({'name': p[0].up, 'type': typ, 'default': default, 'output': output, 'pos': a})
    info['params'] = params
    info['xmls'] = openxml_sources(src, body=hd['body'])
    order = ['NEW', 'EDIT', 'DELETE']
    wt = {}
    for c in T.comparisons(src, hd['body'], len(toks), lambda t: t.up == '@WORKTYPE'):
        for v in c['values']:
            if re.match(r'^\w+$', v):
                wt.setdefault(v.upper(), len(wt))
    info['worktypes'] = sorted(wt, key=lambda w: (order.index(w) if w in order else 9, wt[w]))
    info['targets'] = targets_with_conds(src, T.statements(toks, hd['body']))
    return info


def openxml_sources(src, name=None, body=None):
    """OPENXML(@handle, path[, flags]) [WITH (col type ['pattern'], …)] in source order, literal or not."""
    if body is None:
        src, hd, _ = T.procedure(src, name)
        body = hd['body']
    toks, out, prepared = src.toks, [], {}
    for i in range(body, len(toks)):
        t = toks[i]
        if t.up == 'SP_XML_PREPAREDOCUMENT' and i + 4 < len(toks) and toks[i + 1].kind == 'var' \
                and toks[i + 2].up in ('OUTPUT', 'OUT') and toks[i + 3].up == ',' and toks[i + 4].kind == 'var':
            prepared[toks[i + 1].up] = toks[i + 4].up
        if t.up != 'OPENXML' or i + 1 >= len(toks) or toks[i + 1].up != '(':
            continue
        e = T.close(toks, i + 1)
        args = [x for x in toks[i + 2:e] if x.depth == toks[i + 1].depth + 1]
        handle = args[0].up if args and args[0].kind == 'var' else None
        path_tok = args[2] if len(args) > 2 and args[1].up == ',' else None
        path = (src.literal(path_tok) if path_tok is not None and path_tok.kind == 'str'
                and (len(args) == 3 or args[3].up == ',') else None)
        prep = prepared.get(handle)
        cols, names = [], []
        if e + 2 < len(toks) and toks[e + 1].up == 'WITH' and toks[e + 2].up == '(':
            w_end = T.close(toks, e + 2)
            d = toks[e + 2].depth + 1
            part = []
            for k in range(e + 3, w_end + 1):
                if k == w_end or (toks[k].up == ',' and toks[k].depth == d):
                    if len(part) >= 2 and part[0].kind in ('word', 'ident'):
                        name = T.ident(src, part[0])
                        typ = re.sub(r'\s+', '', src.text(part[1].start, part[-1].end)).upper()
                        pat = src.literal(part[-1]) if part[-1].kind == 'str' else None
                        if pat is not None:
                            typ = re.sub(r"'.*$", '', re.sub(r'\s+', '', src.text(part[1].start, part[-2].end))).upper()
                        cols.append((name.upper(), typ))
                        names.append({'name': name, 'pattern': pat,
                                      'xml_name': xml_name(name, pat), 'line': src.line(part[0].start)})
                    part = []
                else:
                    part.append(toks[k])
        leaf = path.rstrip('/').split('/')[-1] if path else ''
        out.append({'param': prep, 'path': path, 'node': leaf if re.fullmatch(r'\w+', leaf) else None,
                    'cols': cols, 'columns': names, 'pos': t.start, 'line': src.line(t.start)})
    return out


def xml_name(column, pattern):
    """Name the XML must carry for a WITH column: its own name, or the leaf of an explicit '@Attr' / 'Elem' pattern;
    None when the pattern is an expression the leaf cannot express (parent steps, functions, predicates)."""
    if pattern is None:
        return column
    p = pattern.strip()
    if re.fullmatch(r'@?[\w.\-]+', p):
        return p.lstrip('@')
    return None


def targets_with_conds(src, sts):
    """Find target tables and alias.column predicates common to their UPDATE and DELETE statements."""
    toks, res = src.toks, {}
    for st, _, _ in T.walk(sts):
        t = T.write_target(src, st)
        if not t or t.startswith(('@', '#')):
            continue
        res.setdefault(t, None)
        if st['kind'] not in ('UPDATE', 'DELETE'):
            continue
        a, b = st['head'], st['b']
        lo, hi = toks[a].start, toks[b - 1].end
        seg_u = src.code[lo:hi].upper()
        aliases = [alias for _, parts, alias in T.table_refs(src, a, b) if parts[-1] == t]
        alias = aliases[0] if aliases else t
        conds = set()
        cut = re.search(r'\b(FROM|WHERE)\b', seg_u) if st['kind'] == 'UPDATE' else None
        start = cut.start() if cut else 0
        for cm in re.finditer(r"(?<![\w.])%s\.(\w+)\s*=\s*(@\w+|'_*')" % re.escape(alias), seg_u[start:]):
            cm_s, cm_e = cm.start(2) + start + lo, cm.end(2) + start + lo
            val = src.raw[cm_s:cm_e]
            conds.add('%s = %s' % (cm.group(1), val.upper() if val.startswith('@') else val))
        res[t] = conds if res[t] is None else (res[t] & conds)
    return res


def value_for(p):
    n = p['name']
    if re.search(r'USERID|EMPNO|USERNM', n):
        return "'ACETEST'"
    if re.search(r'IP$', n):
        return "'ACE'"
    if p['default'] is not None and p['default'].strip().upper() != 'NULL':
        return p['default'].strip()
    return None


def xml_select(x, state, indent, targets):
    pad = ' ' * indent
    cols = []
    for (c, typ), col in zip(x['cols'], x['columns']):
        name = col['xml_name'] or '<XML_NAME>'
        alias = '[' + name.replace(']', ']]') + ']' if name != c or not re.fullmatch(r'\w+', name) else name
        if c == 'GBN':
            cols.append("'%s' AS %s" % (state, alias))
        elif typ == 'VARCHAR(8)' and c.endswith('DT'):
            cols.append('CONVERT(VARCHAR(8), A.%s, 112) AS %s' % (c, alias))
        else:
            cols.append('A.' + c + (' AS ' + alias if name != c else ''))
    # An unknown source is a syntax placeholder, not a missing table that could leave a transaction open.
    node = x['node'] or '<NODE>'
    src = node.upper() if node.upper() in targets else '<SOURCE>'
    out = ['%sSET %s = @XMLHEAD' % (pad, x['param']), '%s    + (' % pad]
    p2 = pad + ' ' * 7
    out.append('%sSELECT %s' % (p2, cols[0] if cols else "'%s' AS GBN" % state))
    out += ['%s     , %s' % (p2, c) for c in cols[1:]]
    out.append('%sFROM %s A -- TODO: Source table and keys for %s row state %s' % (p2, src, node, state))
    out.append('%sWHERE 1 = 0 -- TODO: Key filter' % p2)
    out.append("%sFOR XML RAW('%s'), ROOT('ROOT')" % (p2, node))
    out.append('%s   );' % pad)
    out.append("%sIF %s IS NULL RAISERROR('No row for %s (%s)', 16, 1);" % (pad, x['param'], x['param'], state))
    return out


def snapshot(scn, targets, indent):
    pad = ' ' * indent
    out = ['%s-- TODO: Key filter for %s' % (pad, t) for t, c in targets.items() if not c]
    out.append('%sINSERT INTO @RESULT (SCENARIO, TBL, CNT)' % pad)
    rows = []
    for t, conds in targets.items():
        where = ' AND '.join('A.' + c for c in sorted(conds or [])) or '1 = 1'
        rows.append("%sSELECT '%s', '%s', COUNT(*) FROM %s A WHERE %s" % (pad, scn, t, t, where))
    out.append(('\n%sUNION ALL\n' % pad).join(rows) + ';')
    return out


def build(info, src):
    p, xmls, tg = info['params'], info['xmls'], info['targets']
    xml_params = {x['param'] for x in xmls}
    wts = info['worktypes'] or ['NEW']
    L = ['-- =============================================',
         '-- ACE SAVE rollback test draft: %s' % info['name'],
         '-- Original: %s' % os.path.basename(src),
         '-- Generated by make_rollback_test.py. Complete all "-- TODO:" markers before running.',
         '-- Safety',
         '--   - Run only on a non-protected development DB. Do not run on a protected or unknown DB.',
         '--   - Do not set XACT_ABORT ON. Use one short batch and do not leave a transaction open.',
         '--   - Wrap expected-error scenarios in their own inner TRY/CATCH.',
         '--   - A procedure whose CATCH runs ROLLBACK ends this test transaction too. Each EXEC is followed by a',
         '--     @@TRANCOUNT check that stops the batch; rows it wrote after its ROLLBACK (e.g. an error log) stay committed.',
         '--   - Invalid table or column names can bypass CATCH and leave a transaction open. Check XML source SELECTs first.',
         '--     After an interruption, run IF @@TRANCOUNT > 0 ROLLBACK TRANSACTION; on the same connection.',
         '--   - Recheck row counts outside the transaction and compare them to the initial counts.',
         '-- Required scenarios (verify.md). Copy and complete the WORKTYPE blocks below.',
         '--   [ ] 1 NEW: Check header, detail and paired rows and their keys, with at least two detail rows.',
         '--   [ ] 2 Round trip: EDIT twice using the unmodified SELECT output. Quantities, amounts and keys stay the same.',
         '--   [ ] 3 Mixed edit: One row each for MOD, DEL, NEW and UNC. Update MOD only and keep its original registrant.',
         '--   [ ] 4 Expected validation failure: Error returned and business tables unchanged.',
         '--   [ ] 5 Delete: Only the target document is deleted.',
         '--   [ ] 6 After rollback: Original row counts and @@TRANCOUNT = 0.',
         '-- Extracted metadata',
         '--   Parameters:']
    L += ['--     %s %s%s' % (x['name'], x['type'], ' OUTPUT' if x['output'] else '') for x in p]
    for x in xmls:
        miss = '' if x['param'] in {q['name'] for q in p} else ' (not in parameter list)'
        L.append('--   XML: %s -> %s (%d columns)%s' % (x['param'], x['path'], len(x['cols']), miss))
    L += ['--   WORKTYPE: ' + (', '.join(info['worktypes']) or 'not found'),
          '--   Target tables: ' + (', '.join(tg) or 'not found'),
          '-- =============================================',
          'SET NOCOUNT ON;', '',
          'DECLARE @TRANCOUNT INT = @@TRANCOUNT;',
          'DECLARE @XMLHEAD VARCHAR(50) = \'<?xml version="1.0" encoding="euc-kr"?>\';']
    for x in p:
        if x['name'] == '@WORKTYPE':
            continue
        if x['name'] in xml_params or x['output']:
            L.append('DECLARE %s %s;' % (x['name'], x['type']))
            continue
        v = value_for(x)
        L.append('DECLARE %s %s = %s' % (x['name'], x['type'], (v + ';') if v else 'NULL; -- TODO: Value'))
    for x in xmls:
        if x['param'] and x['param'] not in {q['name'] for q in p}:
            L.append('DECLARE %s VARCHAR(MAX); -- Not in the parameter list; check the procedure.' % x['param'])
    L += ['', 'DECLARE @RESULT TABLE', '(',
          '      STEP     INT IDENTITY(1, 1)', '    , SCENARIO VARCHAR(30)', '    , TBL      VARCHAR(30)',
          '    , KEYVAL   VARCHAR(100)', '    , CNT      INT', '    , QTY      NUMERIC(18, 4)',
          '    , AMT      NUMERIC(18, 4)', '    , REGEMPNO VARCHAR(50)', '    , MODEMPNO VARCHAR(50)',
          '    , MSG      VARCHAR(2000)', ');', '', '-- 0. Row counts before the test']
    L += snapshot('0.BEFORE', tg, 0)
    L += ['', 'BEGIN TRANSACTION;', '', 'BEGIN TRY']
    for n, w in enumerate(wts, 1):
        st = GBN.get(w, 'NEW')
        L.append('    -- %d. WORKTYPE = %s (row state %s). TODO: Choose scenario rows and values.' % (n, w, st))
        for x in xmls:
            if x['param']:
                L += xml_select(x, st, 4, tg) + ['']
        proc = '.'.join(part if re.fullmatch(r'\w+', part) else '[' + part.replace(']', ']]') + ']'
                        for part in (info['schema'], info['name']) if part)
        args = (["@WORKTYPE = '%s'" % w] if any(x['name'] == '@WORKTYPE' for x in p) else [])
        args += ['%s = %s%s' % (x['name'], x['name'], ' OUTPUT' if x['output'] else '')
                 for x in p if x['name'] != '@WORKTYPE']
        L.append('    EXEC ' + proc + (' ' + args[0] if args else ''))
        L += ['    %s, %s' % (' ' * (len(proc) + 4), a) for a in args[1:]]
        L[-1] += ';'
        L += ['    IF @@TRANCOUNT <= @TRANCOUNT  -- the procedure rolled back the test transaction; later steps would commit',
              "        RAISERROR('Test transaction lost after WORKTYPE = %s. Stopping; check rows the procedure wrote after its ROLLBACK (for example its error log).', 16, 1);" % w,
              '']
        L += snapshot('%d.%s' % (n, w), tg, 4)
        L.append('    -- TODO: Add a snapshot of quantities, amounts, keys and audit stamps to @RESULT.')
        L.append('')
    L += ['END TRY', 'BEGIN CATCH', '    INSERT INTO @RESULT (SCENARIO, MSG)',
          "    VALUES ('ERROR', ERROR_MESSAGE() + ' (LINE ' + CONVERT(VARCHAR(10), ERROR_LINE()) + ')');",
          'END CATCH', '', 'IF @@TRANCOUNT > @TRANCOUNT', '    ROLLBACK TRANSACTION;', '', '-- Row counts after rollback']
    L += snapshot('9.AFTER', tg, 0)
    L += ['', 'INSERT INTO @RESULT (SCENARIO, MSG)',
          "VALUES ('9.AFTER', 'TRANCOUNT = ' + CONVERT(VARCHAR(2), @@TRANCOUNT));", '',
          'SELECT * FROM @RESULT ORDER BY STEP;', '']
    return '\n'.join(L)


def main(argv=None):
    ap = argparse.ArgumentParser(description='Draft a SAVE procedure rollback test')
    ap.add_argument('file')
    ap.add_argument('--out')
    a = ap.parse_args(argv)
    if hasattr(sys.stdout, 'reconfigure'):
        sys.stdout.reconfigure(encoding='utf-8')
    try:
        info = parse(read_sql(a.file))
    except (OSError, ValueError) as e:
        print('Error: %s' % e)
        return 2
    text = build(info, a.file)
    if a.out:
        os.makedirs(os.path.dirname(os.path.abspath(a.out)), exist_ok=True)
        with open(a.out, 'w', encoding='utf-8-sig', newline='\r\n') as f:
            f.write(text)
        print('Draft: %s (%d TODOs)' % (a.out, text.count('TODO:') - 1))  # Exclude the header instructions.
    else:
        print(text)
    return 0


if __name__ == '__main__':
    sys.exit(main())
