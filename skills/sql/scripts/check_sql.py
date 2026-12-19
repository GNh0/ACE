"""Static ACE SQL checks. Dynamic SQL bodies inside strings are not linted."""
import re
import sys

import ace_lang
from ace_lang import PASS, FAIL, CHECK, mask, load_profile, read_sql

PRE_EXISTING = ' - pre-existing'
PROFILE = load_profile()
NUMBER_TABLE = (PROFILE.get('number_table') or '').upper()      # No direct writes to the numbering table.
NUMBERING_SP = (PROFILE.get('numbering_sp') or '').upper()      # Only per-row numbering calls can justify a loop.
SAVE_CALLS = {k.lower(): v for k, v in (PROFILE.get('save_calls') or {}).items()}  # Save-call name -> trn/plain.
STMT = (r'INSERT|UPDATE|DELETE|MERGE|IF|ELSE|EXEC|EXECUTE|SET|DECLARE|END|BEGIN|WHILE|RETURN|RAISERROR'
        r'|PRINT|TRUNCATE|DROP|CREATE|ALTER|COMMIT|ROLLBACK|THROW|FETCH|OPEN|CLOSE|DEALLOCATE')


IDENT = r'(?:\[(?:\]\]|[^\]])+\]|"(?:""|[^"])+"|[@#\w]+)'
QUALIFIED = r'%s(?:\s*\.\s*%s)*' % (IDENT, IDENT)
PROC_HEADER = re.compile(r'\b(?:CREATE\s+(?:OR\s+ALTER\s+)?|ALTER\s+)PROC(?:EDURE)?\s+(%s)' % QUALIFIED, re.I)
SQL_TOKEN = re.compile(r"N?'(?:''|[^'])*'|%s|[^\s]" % IDENT, re.I)
JOIN_TABLE = re.compile(r'\b(?:(INNER|LEFT|RIGHT|FULL|CROSS)\s+(?:OUTER\s+)?)?JOIN\s+(%s)' % QUALIFIED, re.I)
TOP_TARGET = r'(?:TOP\s*(?:\([^)]*\)|\d+)(?:\s+PERCENT)?\s+(?:INTO\s+|FROM\s+)?)?'
TABLE_TARGET = re.compile(r'\b(?:FROM|JOIN|INTO|INSERT(?:\s+INTO)?|MERGE(?:\s+INTO)?|UPDATE|DELETE(?:\s+FROM)?)'
                          r'\s+' + TOP_TARGET + r'(%s)' % QUALIFIED, re.I)
TABLE_HINT = re.compile(r'\s*\(\s*(?:NOLOCK|HOLDLOCK|UPDLOCK|ROWLOCK|TABLOCKX?|PAGLOCK|READPAST|XLOCK'
                        r'|READUNCOMMITTED|READCOMMITTED(?:LOCK)?|REPEATABLEREAD|SERIALIZABLE|NOWAIT'
                        r'|INDEX|FORCESEEK|FORCESCAN|NOEXPAND)\b', re.I)


def table_function(tail):
    return re.match(r'\s*\(', tail) and not TABLE_HINT.match(tail)


def identifiers(s):
    return [m.group().strip('[]"').upper() for m in re.finditer(IDENT, s)]


def master_pattern(prof):
    """Match the normalized base table name, not its schema or quoting."""
    parts = [prof.get('master_table_regex') or '']
    parts += [re.escape(ids[-1]) for t in prof.get('master_tables') or [] if (ids := identifiers(str(t)))]
    return '|'.join(x for x in parts if x)


MASTER = master_pattern(PROFILE)  # Master tables must not use INNER JOIN.
TYPES = (r'\b(VARCHAR|NVARCHAR|CHAR|NCHAR|INT|BIGINT|SMALLINT|TINYINT|NUMERIC|DECIMAL|DATETIME2?|DATE'
         r'|BIT|FLOAT|MONEY|TEXT|NTEXT|XML|UNIQUEIDENTIFIER|VARBINARY)\b')


def cases(up):
    """Yield CASE offsets and ELSE presence, including unfinished nested cases."""
    stack = []
    for m in re.finditer(r'\b(?:CASE|END|ELSE)\b', up):
        if m.group() == 'CASE':
            stack.append([m.start(), False])
        elif stack and m.group() == 'END':
            yield stack.pop()
        elif stack:
            stack[-1][1] = True
    yield from stack


def statement_end(lines, start):
    """Return the zero-based end line before the next statement at the same or lower indent."""
    base = len(lines[start]) - len(lines[start].lstrip())
    if ';' in lines[start]:
        return start
    is_update = re.match(r'\s*UPDATE\b', lines[start].upper())
    for k in range(start + 1, len(lines)):
        s = lines[k].strip()
        if not s:
            continue
        ind = len(lines[k]) - len(lines[k].lstrip())
        if is_update and re.match(r'SET\b', s.upper()):
            continue
        if ind <= base and re.match(r'(%s)\b' % STMT, s.upper()):
            return k - 1
        if ';' in s:
            return k
    return len(lines) - 1


LJ_OP = r'(?:>=|<=|<>|!=|>|<|\*|/)'
LJ_START = re.compile(r'\s*(SELECT|UPDATE|DELETE|INSERT|IF|WHILE|SET)\b')


def left_join_bare(up, lines, source):
    """Lines where a column of a LEFT OUTER JOINed alias is compared or multiplied/divided without ISNULL.
    The alias is looked up only inside the statement that joins it (aliases are reused across statements)."""
    offs = [0] + [pos + 1 for pos in source.newlines] + [len(up)]
    hits = set()
    for m in re.finditer(r'\bLEFT\s+(?:OUTER\s+)?JOIN\s+', up):
        k = m.end()
        if k < len(up) and up[k] == '(':
            depth = 0
            while k < len(up):
                depth += {'(': 1, ')': -1}.get(up[k], 0)
                k += 1
                if depth == 0:
                    break
            a = re.match(r'\s*(?:AS\s+)?(\w+)', up[k:])
        else:
            a = re.match(r'[\w\.\[\]@#]+\s+(?:AS\s+)?(?!ON\b)(\w+)', up[k:])
        if not a:
            continue
        alias, jl = a.group(1), source.line(m.start()) - 1
        ind = len(lines[jl]) - len(lines[jl].lstrip())
        st = next((i for i in range(jl - 1, -1, -1)
                   if LJ_START.match(lines[i]) and len(lines[i]) - len(lines[i].lstrip()) < ind), 0)
        en = statement_end(lines, st)
        seg = up[offs[st]:offs[en + 1]]
        for u in re.finditer(r'(?<![\w.])%s\.\w+' % re.escape(alias), seg):
            s, e = u.start(), u.end()
            if re.search(r'ISNULL\s*\(\s*$', seg[max(0, s - 12):s]):
                continue
            if re.match(r'\s*' + LJ_OP, seg[e:e + 4]) or re.search(LJ_OP + r'\s*$', seg[max(0, s - 4):s]):
                hits.add(source.line(offs[st] + s))
    return sorted(hits)


def write_targets(raw, code, source=None):
    """Return (table, line) write targets, resolving aliases from the same statement's FROM or JOIN."""
    lines, up = code.split('\n'), code.upper()
    source = source or ace_lang.SourceText(up)
    raw_lines = raw.split('\n')
    res = []
    pat = (r'\b(?:INSERT\s+(?:INTO\s+)?|MERGE\s+(?:INTO\s+)?|UPDATE\s+|DELETE\s+(?:FROM\s+)?)'
           + TOP_TARGET + r'(%s)' % QUALIFIED)
    for m in re.finditer(pat, up):
        ln = source.line(m.start())
        tok_raw = raw[m.start(1):m.end(1)]
        name = identifiers(tok_raw)[-1]
        if name in ('SET', 'FROM', 'TOP', 'STATISTICS'):
            continue
        if not name.startswith(('@', '#')):
            end = statement_end(lines, ln - 1)
            seg = '\n'.join(raw_lines[ln - 1:end + 1]).upper()
            alias = re.search(r'(?:FROM|JOIN)\s+([@#\w.\[\]]+)\s+(?:AS\s+)?%s\b' % re.escape(name), seg)
            if alias and re.match(r'(?:UPDATE|DELETE)', m.group(0)):
                name = alias.group(1).replace('[', '').replace(']', '').split('.')[-1].upper()
        res.append((name, ln))
    return res


def procedure(raw, code):
    m = PROC_HEADER.search(code)
    return identifiers(raw[m.start(1):m.end(1)])[-1] if m else ''


def procedure_role(raw, code, source=None):
    name = procedure(raw, code)
    if not name:
        return None
    if re.search(r'_SELECT(?:_\d{8})?(?:_BAK)?$', name):
        return 'select'
    if re.search(r'_SAVE(?:_\d{8})?(?:_BAK)?$', name):
        return 'save'
    if any(not t.startswith(('@', '#')) for t, _ in write_targets(raw, code, source)):
        return 'save'
    return 'select' if re.search(r'\bSELECT\b', code, re.I) else None


def call_arguments(tokens, start, closing=None):
    """Yield top-level argument tokens; multiline and nested expressions retain their source positions."""
    arg, depth, cases = [], 0, 0
    for t in tokens[start:]:
        token = t.group().upper()
        if not depth and not cases and (token == closing or (closing is None and
                          (token in (';', 'GO', 'SELECT') or re.fullmatch(STMT, token)))):
            break
        if token == ',' and not depth and not cases:
            yield arg
            arg = []
            continue
        depth += (token == '(') - (token == ')')
        if token == 'CASE':
            cases += 1
        elif token == 'END' and cases:
            cases -= 1
        arg.append(t)
    if arg:
        yield arg


def string_findings(raw, code, source=None):
    """Inspect individual calls; do not interpret SQL embedded in string literals."""
    source = source or ace_lang.SourceText(code)
    tokens = list(SQL_TOKEN.finditer(code))
    exempt, semantic, concat, concat_ws = set(), set(), set(), set()
    for i, t in enumerate(tokens):
        token = t.group().upper()
        if token in ('CONCAT', 'CONCAT_WS') and (not i or tokens[i - 1].group() != '.') \
                and i + 1 < len(tokens) and tokens[i + 1].group() == '(':
            args = list(call_arguments(tokens, i + 2, ')'))
            safe = token == 'CONCAT' and bool(args) and all(
                len(a) == 1 and re.fullmatch(r"N?'(?:''|[^'])*'", a[0].group(), re.I) for a in args)
            line = source.line(t.start())
            if token == 'CONCAT_WS':
                concat_ws.add(line)
            else:
                concat.add(line)
                if not safe:
                    semantic.add(line)
        if token not in ('EXEC', 'EXECUTE'):
            continue
        j = i + 1
        if j + 1 < len(tokens) and tokens[j].group().startswith('@') and tokens[j + 1].group() == '=':
            j += 2
        while j < len(tokens):
            if j + 1 >= len(tokens) or tokens[j + 1].group() != '.':
                break
            j += 2
        if j >= len(tokens) or raw[tokens[j].start():tokens[j].end()].strip('[]"').upper() != 'SP_EXECUTESQL':
            continue
        for pos, arg in enumerate(call_arguments(tokens, j + 1)):
            named = len(arg) > 1 and arg[0].group().startswith('@') and arg[1].group() == '='
            if ((named and arg[0].group().upper() in ('@STMT', '@PARAMS')) or (not named and pos < 2)):
                exempt.update(t.start() for t in arg)
    unicode_literals, non_ascii_literals = set(), set()
    for t in tokens:
        if t.start() not in exempt and t.group()[:2].upper() == "N'":
            line = source.line(t.start())
            unicode_literals.add(line)
            if not raw[t.start():t.end()].isascii():
                non_ascii_literals.add(line)
    return sorted(concat), sorted(semantic), sorted(unicode_literals), non_ascii_literals, sorted(concat_ws)


def raiserror_msgs(raw, code, source=None):
    source = source or ace_lang.SourceText(code)
    msgs = {}
    for m in re.finditer(r'\bRAISERROR\s*\(\s*N?\'', code, re.I):
        s = m.end()
        e = raw.find("'", s)
        while e >= 0 and raw.startswith("''", e):
            e = raw.find("'", e + 2)
        msgs.setdefault(raw[s:e], source.line(m.start()))
    return msgs


def unchanged_lines(raw, original):
    return _unchanged(raw, original, mask(raw), mask(original)) if original is not None else {}


def _unchanged(raw, original, code, old_code):
    def normalized(text, code):
        ignored = {}
        for m in TABLE_TARGET.finditer(code):
            prefix = re.match(r'(?:DBO|\[DBO\]|"DBO")\s*\.\s*(?=' + IDENT + r'$)',
                              text[m.start(1):m.end(1)], re.I)
            if prefix and not (m.group().split()[0].upper() in ('FROM', 'JOIN') and table_function(code[m.end():])):
                ignored[m.start(1)] = m.start(1) + prefix.end()
        # OUTER is optional in precisely these JOIN forms.
        ignored.update((m.start(1), m.end(1)) for m in re.finditer(r'\b(?:LEFT|RIGHT|FULL)\s+(OUTER)\s+JOIN\b',
                                                                  code, re.I))
        rows = []
        line, end, skip_to = 1, 0, 0
        for token in SQL_TOKEN.finditer(code):
            line += text.count('\n', end, token.start())
            skip_to = ignored.get(token.start(), skip_to)
            value = text[token.start():token.end()]
            fragments = value.split('\n')
            if token.start() >= skip_to:
                literal = value.startswith(("'", '[', '"')) or value[:2].upper() == "N'"
                rows.extend((fragment if literal else fragment.upper(), line + i)
                            for i, fragment in enumerate(fragments))
            line += len(fragments) - 1
            end = token.end()
        return rows

    old, new = normalized(original, old_code), normalized(raw, code)
    a, b = [t for t, _ in old], [t for t, _ in new]
    # Match the token stream: comma placement and JOIN/ON line breaks do not change its order.
    if a == b:
        blocks = [(0, 0, len(a))]
    else:
        import difflib
        blocks = difflib.SequenceMatcher(None, a, b, autojunk=False).get_matching_blocks()
    prior = {j + i: k + i for k, j, size in blocks for i in range(size)}
    matched = set(prior.values())
    changed_old = {line for i, (_, line) in enumerate(old) if i not in matched}
    by_line = {}
    for i, (_, line) in enumerate(new):
        by_line.setdefault(line, []).append(i)
    unchanged = {}
    for line, indices in by_line.items():
        if not all(i in prior for i in indices):
            continue
        start, end = prior[indices[0]], prior[indices[-1]]
        if end - start + 1 != len(indices):
            continue
        sources = {n for token, n in old[start:end + 1] if token != ','}
        if sources and not sources & changed_old:
            unchanged[line] = sources
    return unchanged


def run_checks(raw, caller='unknown', original=None):
    """Return (status, stable item ID, lines, note) rows and whether this is a SAVE procedure."""
    rows, role = _checks(raw, mask(raw), caller, original)
    return rows, role == 'save'


def _checks(raw, code, caller, original):
    up = code.upper()
    source = ace_lang.SourceText(up)
    # Unicode uppercasing can expand characters, shifting offsets in the uppercase text.
    code_source = source if len(code) == len(up) else ace_lang.SourceText(code)
    line = source.line
    lines, raw_lines = up.split('\n'), raw.split('\n')
    role = procedure_role(raw, code, source)
    save = role == 'save'
    r = []
    old_code = mask(original) if original is not None else None
    prior = _unchanged(raw, original, code, old_code) if original is not None else {}

    def find_lines(pattern, text=up, flags=0):
        locate = line if text is up else ace_lang.SourceText(text).line
        return sorted({locate(m.start()) for m in re.finditer(pattern, text, flags)})

    def item(name, hits=None, note='', state=None):
        if hits is None:
            hits = find_lines(RULES[name][2])
        label = RULES[name][0] if name in RULES else name
        r.append((state or (FAIL if hits else PASS), label, hits, note))

    def review(name, hits, note):
        if hits:
            item(name, hits, note, CHECK)

    if save:
        tx = find_lines(r'\bBEGIN\s+TRAN(SACTION)?\b|\bSAVE\s+TRAN(SACTION)?\b|\bCOMMIT\b|\bROLLBACK\b'
                        r'|\bBEGIN\s+TRY\b|\bBEGIN\s+CATCH\b|\bTHROW\b|\bXACT_ABORT\b|\bXACT_STATE\b'
                        r'|\w*TRANCOUNT\b', up)
        # The caller decides transaction ownership (erp sp-save.md): trn owns it, plain does not.
        c = (caller or 'unknown').lower()
        c = SAVE_CALLS.get(c, c)
        if c == 'trn':
            item('tx_owned', tx)
        elif c == 'plain':
            item('tx_required', [], '' if tx else 'The caller does not own a transaction and the procedure has none.',
                 PASS if tx else FAIL)
        else:
            item('tx_unknown', tx, 'Transaction code is present.' if tx else
                 'No transaction code; confirm the caller owns it.', CHECK)
        # Per-row calls to the common numbering procedure are the only loop exception.
        loops = find_lines(r'\bWHILE\b|\bCURSOR\b')
        if loops and NUMBERING_SP and NUMBERING_SP in up:
            review('loop', loops, 'Confirm that the loop calls the numbering procedure per row.')
        else:
            item('loop', loops)
        item('count')
        item('max_seq')
        inter = []
        for m in re.finditer(r'\bINSERT\s+(INTO\s+)?[@#]\w+', up):
            ln = line(m.start())
            seg = '\n'.join(lines[ln - 1:statement_end(lines, ln - 1) + 1])
            if 'OPENXML' not in seg:
                inter.append(ln)
        item('staging', inter)
        item('output')
        # The common numbering procedure owns allocation.
        if NUMBER_TABLE:
            item('채번 테이블(%s) 직접 쓰기 없음' % NUMBER_TABLE,
                 sorted({ln for t, ln in write_targets(raw, code, source) if t == NUMBER_TABLE}))
    item('lock')
    item('width', [i + 1 for i, l in enumerate(raw_lines) if len(l) > 120])
    item('tab', [i + 1 for i, l in enumerate(raw_lines) if '\t' in l])
    lower = [i + 1 for i, l in enumerate(code.split('\n'))
             if any(re.search('[a-z]', t) for t in re.findall(r'(?<![\w@#$])[A-Za-z_@#][\w@#$]*', l))]
    item('uppercase', lower)
    item('outer')
    item('comma', [i + 1 for i, l in enumerate(lines) if l.rstrip().endswith(',')])
    right = []
    for i, l in enumerate(lines):
        m = re.match(r'( *)(FROM|WHERE)\b', l)
        if not m:
            continue
        head = next((x for x in reversed(lines[max(0, i - 40):i]) if re.match(r'\s*SELECT\b', x)), None)
        if head is not None:
            diff = len(m.group(1)) - (len(head) - len(head.lstrip()))
            if diff == {'FROM': 2, 'WHERE': 1}[m.group(2)]:
                right.append(i + 1)
    item('align', right)
    sub = re.sub(r'\bIF\s+(NOT\s+)?EXISTS\b', lambda m: ' ' * len(m.group(0)), up)
    item('subquery',
         find_lines(r'\b(WHERE|AND|OR)\s+(NOT\s+)?EXISTS\s*\(|\bIN\s*\(\s*SELECT\b', sub))
    item('mode')
    one = [line(m.start()) for m in re.finditer(r'\bINSERT\s+(INTO\s+)?[@#\w.\[\]_]+\s*\(([^)\n]*)\)', up)
           if m.group(2).count(',') >= 2]
    item('insert_row', one)
    single = []
    for m in re.finditer(r'\bINSERT\s+(INTO\s+)?[@#\w.\[\]_]+\s*\n\s*\(\s*\n(.*?)\n\s*\)', up, re.S):
        rows = m.group(2).split('\n')
        first = line(m.start(2))
        for k, row in enumerate(rows[:-1]):
            if re.match(r'^\s*,?\s*[\w@#]+\s*$', row):
                single.append(first + k)
    item('insert_grid', single)
    multi = []
    for m in re.finditer(r'(\bDECLARE\s+@\w+\s+TABLE|\bOPENXML\s*\([^)]*\)\s*WITH)\s*\((.*?)\n\s*\)', up, re.S):
        first = line(m.start(2))
        for k, row in enumerate(m.group(2).split('\n')):
            if len(re.findall(TYPES, row)) >= 2:
                multi.append(first + k)
    item('xml_grid', sorted(set(multi)))
    item('gap')
    agg = [line(m.start()) for m in re.finditer(r'\b(SUM|MAX|MIN|AVG)\s*\([^()]*(\([^()]*\)[^()]*)*\)\s+AS\s+QTY\b', up)
           if up[:m.start()].count('(') > up[:m.start()].count(')')]
    item('qty_alias', agg)
    twice = []
    for i, l in enumerate(lines):
        # Find repeated QTY references within one comparison.
        for part in re.split(r'\b(?:AND|OR|WHERE|ON|WHEN|THEN|ELSE|IF|CASE|END)\b', l):
            if re.search(r'<=|>=|<(?!>)|(?<!<)>', part) and len(re.findall(r'(?<!@)\bQTY\b', part)) >= 2:
                twice.append(i + 1)
                break
    item('qty_twice', twice)
    # Use derived joins or table variables instead of CTEs and #temp tables.
    item('cte', find_lines(r'(^|;)\s*WITH\s+\w+\s*(\([^)]*\))?\s*AS\s*\(', flags=re.M))
    item('temp')
    # ON starts on the next line below the JOIN's I, except for a one-line IF EXISTS validation.
    item('join_line', [i + 1 for i, l in enumerate(lines)
                       if re.search(r'\bJOIN\b.*\bON\b', l)
                       and not re.match(r'\s*IF\s+(NOT\s+)?EXISTS\b', l)
                       and not re.search(r'\bON\s*\(?\s*1\s*=\s*1\b', l)])
    # Allow SELECT * for OPENXML parsing and table-valued function results.
    star = []
    for ln in find_lines(r'\bSELECT\s+(DISTINCT\s+)?(TOP\s*\(?\d+\)?\s+)?(\w+\.)?\*'):
        near = ' '.join(lines[ln - 1:ln + 2])
        prev = ' '.join(lines[max(0, ln - 2):ln])
        if not re.search(r'\bOPENXML\b|\bFROM\s+(DBO\.)?\w+\s*\(', near) and not re.search(r'\bEXISTS\s*\(\s*(SELECT\b|$)', prev):
            star.append(ln)
    item('star', star)
    # Omit DBO. for tables, including write targets, but not for function calls.
    dbo = set()
    for m in TABLE_TARGET.finditer(code):
        ids = identifiers(raw[m.start(1):m.end(1)])
        if len(ids) < 2 or ids[-2] != 'DBO':
            continue
        if m.group().split()[0].upper() in ('FROM', 'JOIN') and table_function(code[m.end():]):
            continue  # table-valued function, not a table
        dbo.add(code_source.line(m.start()))
    item('dbo', sorted(dbo))
    # Keep join keys in ON; move filters and quantity comparisons to outer WHERE when results are preserved.
    onf, in_on = [], False
    for i, l in enumerate(lines):
        s = l.strip()
        if re.match(r'ON\b', s):
            in_on = True
        elif not re.match(r'(AND|OR)\b', s):
            in_on = False
        if in_on and re.match(r'(ON|AND|OR)\s+\w+\.\w+\s*(=|<>|!=|<=|>=|<|>|IN\b|LIKE\b|BETWEEN\b|IS\b)\s*(\'|@|\d|\(|NULL|NOT)', s) \
                and not re.search(r'\.(MAINCD|CODEID)\s*=', s):
            onf.append(i + 1)
    review('filter', onf, 'Check whether a move to outer WHERE would preserve the intended rows.')
    # Use ISNULL(X, '') <> '' in conditions; NULLIF is for displayed values.
    item('empty')
    # Use one source for each value rather than falling back to another column.
    item('fallback')
    item('null')
    # Every CASE needs ELSE, including nested expressions.
    item('case', sorted({line(pos) for pos, has_else in cases(up) if not has_else}))
    # The first table inside a derived JOIN takes a T-family alias.
    noalias = []
    for m in re.finditer(r'\bJOIN\s*\(\s*SELECT\b', up):
        fm = re.search(r'\bFROM\s+(@?\w+)(?:\s+(?:AS\s+)?(?!WHERE\b|GROUP\b|INNER\b|LEFT\b|RIGHT\b|FULL\b|JOIN\b'
                       r'|CROSS\b|OUTER\b|ORDER\b|UNION\b|WITH\b)(\w+))?', up[m.end():m.end() + 4000])
        if fm and not re.fullmatch(r'T\w*', fm.group(2) or '') and not fm.group(1).startswith('@'):
            noalias.append(line(m.end() + fm.start()))
    item('alias', sorted(set(noalias)))
    # Join grouped sequence MAX with LEFT OUTER JOIN, not CROSS JOIN.
    item('cross_max')
    # Master tables use LEFT OUTER JOIN. An IF EXISTS check may join them to validate existence itself.
    exists_spans = []
    for m in re.finditer(r'\bIF\s+(NOT\s+)?EXISTS\s*\(', up):
        depth, k = 1, m.end()
        while k < len(up) and depth:
            depth += {'(': 1, ')': -1}.get(up[k], 0)
            k += 1
        exists_spans.append((line(m.start()), line(k - 1)))
    joined = []
    for m in JOIN_TABLE.finditer(code):
        if (m.group(1) or '').upper() not in ('', 'INNER') or table_function(code[m.end():]):
            continue
        ids = identifiers(raw[m.start(2):m.end(2)])
        if ids:
            joined.append((code_source.line(m.start()), ids[-1]))
    if MASTER:
        item('master', sorted({ln for ln, base in joined if re.fullmatch(MASTER, base, re.I)
                               and not any(a <= ln <= b for a, b in exists_spans)}))
    # Wrap optional values with ISNULL(X, 0) in comparisons, multiplication and division.
    item('optional', left_join_bare(up, lines, source))
    if save:
        # SAVE debug result sets can confuse the caller. Exclude INSERT SELECT, IF EXISTS and derived queries.
        dbg = []
        for m in re.finditer(r'(?m)^[ \t]*(SELECT\b)', up):
            ln = line(m.start(1))
            before = up[:m.start(1)].rstrip()
            last = before.split('\n')[-1].strip() if before else ''
            if (any(a <= ln <= b for a, b in exists_spans)
                    or before.endswith((')', '(', 'UNION', 'ALL', 'EXCEPT', 'INTERSECT'))
                    or re.match(r'INSERT\s+(INTO\s+)?[@\w]', last) or re.search(r'\bFOR$', last)):
                continue
            stmt = up[m.start(1):m.start(1) + 600]
            head = re.match(r'SELECT\s+(TOP\s*\(?\s*\d+\s*\)?\s*)?@\w+\s*[-+*/|&]?=', stmt)  # Variable assignment is allowed.
            if not head:
                dbg.append(ln)
        item('debug', dbg)
        item('modip')
    # Use INNER JOIN only for SAVE staging or a user-required relationship.
    inner = sorted({ln for ln, base in joined if ln not in prior and not base.startswith(('@', '#'))
                    and not (MASTER and re.fullmatch(MASTER, base, re.I))})
    review('inner', inner, 'Use LEFT OUTER JOIN for optional relationships.')
    review('format', find_lines(r'\bFORMAT\s*\('), 'Use CONVERT outside fixed display formats.')
    review('having', find_lines(r'\bHAVING\b'), 'Check whether an outer WHERE over a derived column preserves results.')
    # Unicode literals are allowed for the dynamic SQL statement and parameter definitions.
    concat, concat_review, unicode_literals, _, concat_ws = string_findings(raw, code, code_source)
    item('concat', concat, 'Check NULL, numeric conversion and separator behavior before replacing with +.'
         if concat_review else '')
    review('concat', concat_ws, 'Preserve CONCAT_WS separator and NULL behavior.')
    item('unicode', unicode_literals)
    if role == 'select':
        # Use one SELECT with derived tables, CROSS APPLY or window functions, not staging variables.
        item('var_table')
    if not save:
        # INSERT SELECT uses a column grid (style.md).
        grid = set()
        for m in re.finditer(r'\bINSERT\s+(INTO\s+)?[@#\w.\[\]_]+', up):
            ln = line(m.start())
            grid.update(range(ln, statement_end(lines, ln - 1) + 2))
        many = []
        for i, l in enumerate(lines):
            m = re.match(r'\s*(SELECT\s+(DISTINCT\s+)?|,\s*)(.*)$', l)
            if not m or re.match(r'\s*SELECT\s+1\b', l) or (i + 1) in grid:
                continue
            body, depth, cut = m.group(3), 0, False
            for ch in body:
                depth += ch == '('
                depth -= ch == ')'
                if ch == ',' and depth == 0:
                    cut = True
                    break
            if cut:
                many.append(i + 1)
        item('select_row', many)
    if original is not None:
        old = raiserror_msgs(original, old_code)
        for msg, ln in raiserror_msgs(raw, code, code_source).items():
            if msg not in old:
                review('validation', [ln], "RAISERROR '%s'" % msg)
        before = {name: set(ls) for st, name, ls, _ in _checks(original, old_code, caller, None)[0] if st == FAIL}
        separated = []
        for st, name, ls, note in r:
            if st != FAIL or name not in before:
                separated.append((st, name, ls, note))
                continue
            existing = [ln for ln in ls if before[name].intersection(prior.get(ln, ()))]
            if existing or (not ls and not before[name]):
                new = [ln for ln in ls if ln not in existing]
                separated.append((FAIL if new else PASS, name, new, note if new else ''))
                separated.append((CHECK, name + PRE_EXISTING, existing, note))
            else:
                separated.append((st, name, ls, note))
        r = separated
    return r, role


def fmt_lines(ls, limit=12):
    s = ', '.join(str(x) for x in ls[:limit])
    return ('line(s) ' + s + (' and %d more' % (len(ls) - limit) if len(ls) > limit else '')) if ls else ''


# IDs are a compatibility contract for comply fixtures. Translate only their presentation.
RULES = {
    'tx_owned': ('트랜잭션 코드 없음(호출부가 트랜잭션)', 'No transaction code when the caller owns the transaction'),
    'tx_required': ('트랜잭션 코드 유지(호출부 트랜잭션 없음)', 'Keep transaction code when the caller has no transaction'),
    'tx_unknown': ('트랜잭션 코드(호출부 미확인)', 'Transaction code (caller unknown)'),
    'loop': ('루프(WHILE·커서) 없음', 'No loops (WHILE or cursor)'),
    'count': ('건수 변수·@@ROWCOUNT 없음', 'No count variables or @@ROWCOUNT', r'@@ROWCOUNT\b|@(?!\w*TRANCOUNT\b)\w*(CNT|COUNT)\b'),
    'max_seq': ('MAX 순번 변수 없음', 'No MAX sequence variable', r'\bSELECT\s+@\w+\s*=\s*(ISNULL\s*\(\s*)?MAX\s*\('),
    'staging': ('중간 결과 테이블(XML 파싱 외) 없음', 'No staging result tables except XML parsing'),
    'output': ('OUTPUT INSERTED/DELETED 없음', 'No OUTPUT INSERTED/DELETED', r'\bOUTPUT\s+(INSERTED|DELETED)\b'),
    'lock': ('잠금 힌트 없음', 'No lock hints', r'\b(UPDLOCK|HOLDLOCK|ROWLOCK|PAGLOCK|TABLOCKX?|XLOCK|NOLOCK|READPAST)\b'),
    'width': ('120자 이하', 'At most 120 characters per line'),
    'tab': ('탭 문자 없음', 'No tabs'),
    'uppercase': ('리터럴·주석·[...] 밖 소문자 없음', 'Use uppercase outside literals, comments and delimited identifiers'),
    'outer': ('LEFT/RIGHT/FULL JOIN에 OUTER', 'Spell OUTER in LEFT/RIGHT/FULL JOIN',
              r'\b(LEFT|RIGHT|FULL)\s+JOIN\b'),
    'comma': ('선행 쉼표(줄 끝 쉼표 없음)', 'Use leading commas, not trailing commas'),
    'align': ('오른쪽 맞춤 절(  FROM / WHERE) 없음', 'Do not right-align FROM or WHERE'),
    'subquery': ('WHERE의 EXISTS/IN 서브쿼리 없음', 'No EXISTS/IN subqueries in WHERE'),
    'mode': ('모드 조건을 쿼리 WHERE에 넣지 않음', 'No mode condition in WHERE', r'\bWHERE\s+\(?\s*@WORKTYPE\s*(IN\b|=|<>)'),
    'insert_row': ('INSERT 열 목록을 한 줄로 쓰지 않음', 'No single-line INSERT column list'),
    'insert_grid': ('INSERT 열 목록에 한 칸짜리 줄 없음(마지막 줄 제외)', 'No single-column rows in INSERT column grids except the last'),
    'xml_grid': ('테이블 변수·OPENXML WITH 열은 한 줄에 하나', 'One column per line in table variables and OPENXML WITH'),
    'gap': ('긴 값 때문에 벌어진 칸(20칸 이상 공백) 없음', 'No 20-space gaps from long values',
            r'\S {20,},'),
    'qty_alias': ('파생 테이블 집계 열 이름이 QTY가 아님', 'Do not name derived aggregate columns QTY'),
    'qty_twice': ('한 비교식에 QTY 두 번 없음', 'No repeated QTY in one comparison'),
    'cte': ('CTE(WITH … AS) 없음', 'No CTE (WITH … AS)'),
    'temp': ('#임시 테이블 없음', 'No #temp tables', r'\bCREATE\s+TABLE\s+#|\bINTO\s+#\w+'),
    'join_line': ('ON은 JOIN 다음 줄', 'Put ON on the line after JOIN'),
    'star': ('SELECT * 없음(OPENXML·테이블 함수 제외)', 'No SELECT * except OPENXML and table-valued functions'),
    'dbo': ('테이블(FROM/JOIN·쓰기 대상)에 DBO. 스키마 없음', 'No DBO. schema on table references or write targets'),
    'filter': ('ON에 키 외 필터', 'Non-key filter in ON'),
    'empty': ("조건의 빈 값 확인은 ISNULL(X, '') <> ''", "Check empty values with ISNULL(X, '') <> ''",
              r'\bNULLIF\s*\([^()]*(\([^()]*\)[^()]*)*\)\s*IS\s+(NOT\s+)?NULL\b'),
    'fallback': ('ISNULL/COALESCE로 다른 열 대체 없음', 'No column fallback with ISNULL/COALESCE',
                 r'\b(ISNULL|COALESCE)\s*\(\s*[\w@]+\.\w+\s*,\s*(ISNULL\s*\(\s*)?[\w@]+\.\w+'),
    'null': ("IS NULL / IS NOT NULL 대신 ISNULL(X, '') = '' / <> ''", "Use ISNULL(X, '') = '' / <> '' instead of IS [NOT] NULL",
             r'\bIS\s+(NOT\s+)?NULL\b'),
    'case': ('CASE에는 ELSE', 'Include ELSE in CASE'),
    'alias': ('파생 테이블 안 별칭은 T 계열(FROM <테이블> T)', 'Use a T-family alias inside a derived table'),
    'cross_max': ('MAX 파생 테이블은 CROSS JOIN이 아닌 LEFT OUTER JOIN(GROUP BY)', 'Use LEFT OUTER JOIN on grouped MAX, not CROSS JOIN',
                  r'\bCROSS\s+JOIN\s*\(\s*SELECT\b(?:(?!\bFROM\b)[\s\S]){0,400}\bMAX\s*\('),
    'master': ('마스터 테이블은 LEFT OUTER JOIN', 'Master tables use LEFT OUTER JOIN'),
    'optional': ('LEFT JOIN 값 비교·계산은 ISNULL(X, 0)', 'Wrap LEFT JOIN values with ISNULL(X, 0) for comparisons or calculations'),
    'debug': ('SAVE에 결과 집합 SELECT 없음(디버그 SELECT 제거)', 'No debug result SELECT in SAVE procedures'),
    'modip': ('MODIP에는 @USERIP', 'Use @USERIP for MODIP', r'\bMODIP\s*=\s*@USERID\b'),
    'inner': ('INNER JOIN(스테이징 @TMP 외)', 'INNER JOIN outside @TMP staging'),
    'format': ('FORMAT 사용', 'FORMAT usage'),
    'having': ('HAVING 사용', 'HAVING usage'),
    'concat': ('CONCAT( 없음(문자열은 +로 잇는다)', 'Prefer + to built-in CONCAT when equivalent'),
    'unicode': ("N'…' 리터럴 없음", "No N'…' literals except the SQL and parameter declaration of sp_executesql"),
    'var_table': ('조회 SP에 변수테이블 없음', 'No table variables in SELECT procedures', r'\bDECLARE\s+@\w+\s+(AS\s+)?TABLE\b'),
    'select_row': ('SELECT 열은 한 줄에 하나(선행 쉼표)', 'One SELECT column per line, with leading commas'),
    'validation': ('요청에 없는 검증일 수 있음', 'Potentially unrequested validation'),
}
LABELS = {v[0]: v[1] for v in RULES.values()}


def item_label(name):
    base = name.removesuffix(PRE_EXISTING)
    if NUMBER_TABLE and base == '채번 테이블(%s) 직접 쓰기 없음' % NUMBER_TABLE:
        label = 'No direct write to numbering table %s' % NUMBER_TABLE
    else:
        label = LABELS.get(base, base)
    return label + name[len(base):]


def report(results):
    return ace_lang.report(results, fmt_lines, item_label)


def main(argv=None):
    import argparse
    ap = argparse.ArgumentParser(description='ACE SQL static checks')
    ap.add_argument('file')
    ap.add_argument('--caller', default='unknown',
                    help='trn (caller owns the transaction), plain (no transaction), unknown, or a save-call name '
                         'mapped in the local profile.json save_calls')
    ap.add_argument('--original')
    a = ap.parse_args(argv)
    if hasattr(sys.stdout, 'reconfigure'):
        sys.stdout.reconfigure(encoding='utf-8')
    try:
        raw = read_sql(a.file)
        orig = read_sql(a.original) if a.original else None
    except (OSError, ValueError) as e:
        print('ACE-CHECK: ERROR %s' % e)
        return 2
    results, role = _checks(raw, mask(raw), a.caller, orig)
    lines, ok = report(results)
    print('Target: %s (%s, caller %s)' % (a.file, role.upper() + ' procedure' if role else 'SQL', a.caller))
    print('\n'.join(lines))
    return 0 if ok else 1


if __name__ == '__main__':
    sys.exit(main())
