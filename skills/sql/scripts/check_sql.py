"""Static ACE SQL checks. Output ends with ACE-CHECK; it does not prove runtime behavior.

python check_sql.py <file.sql> [--caller trn|plain|unknown|<profile save-call name>] [--original <before.sql>]
Framework settings come from $ACE_PROFILE_DIR/profile.json (default ~/.claude/ace/profile).
An original separates existing findings from new ones. Dynamic SQL bodies inside strings are not linted.
"""
import argparse
import difflib
import io
import json
import os
import re
import sys

PASS, FAIL, CHECK = '통과', '실패', '확인'
PRE_EXISTING = ' - pre-existing'


def load_profile():
    d = os.environ.get('ACE_PROFILE_DIR') or os.path.join(os.path.expanduser('~'), '.claude', 'ace', 'profile')
    try:
        with io.open(os.path.join(d, 'profile.json'), encoding='utf-8') as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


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


def read_sql(path):
    """Read UTF-8, UTF-16 with BOM or NUL bytes, or CP949."""
    with io.open(path, 'rb') as f:
        data = f.read()
    encs = ['utf-8-sig', 'cp949']
    if data[:2] in (b'\xff\xfe', b'\xfe\xff') or b'\x00' in data[:200]:
        encs.insert(1, 'utf-16' if data[:2] in (b'\xff\xfe', b'\xfe\xff') else 'utf-16-le')
    for enc in encs:
        try:
            return data.decode(enc).replace('\r\n', '\n').replace('\r', '\n')
        except UnicodeError:
            continue
    raise ValueError('Cannot decode SQL file: ' + path)


def mask(sql):
    """Mask comments with spaces and literals or quoted identifiers with underscores, preserving offsets."""
    out, i, n = list(sql), 0, len(sql)

    def blank(a, b, ch):
        for k in range(a, b):
            if out[k] != '\n':
                out[k] = ch

    while i < n:
        c = sql[i]
        if sql.startswith('--', i):
            j = sql.find('\n', i)
            j = n if j < 0 else j
            blank(i, j, ' ')
            i = j
        elif sql.startswith('/*', i):
            depth, j = 1, i + 2
            while j < n and depth:
                if sql.startswith('/*', j):
                    depth, j = depth + 1, j + 2
                elif sql.startswith('*/', j):
                    depth, j = depth - 1, j + 2
                else:
                    j += 1
            blank(i, j, ' ')
            i = j
        elif c in "'[\"":
            close = {'\'': '\'', '[': ']', '"': '"'}[c]
            j = i + 1
            while j < n:
                if sql[j] == close:
                    if j + 1 < n and sql[j + 1] == close:
                        j += 2
                        continue
                    break
                j += 1
            blank(i + 1, j, '_')
            i = j + 1
        else:
            i += 1
    return ''.join(out)


def line_of(text, pos):
    return text.count('\n', 0, pos) + 1


def find_lines(pattern, code, flags=0):
    return sorted({line_of(code, m.start()) for m in re.finditer(pattern, code, flags)})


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


def left_join_bare(up, lines):
    """Lines where a column of a LEFT OUTER JOINed alias is compared or multiplied/divided without ISNULL.
    The alias is looked up only inside the statement that joins it (aliases are reused across statements)."""
    offs = [0]
    for l in lines:
        offs.append(offs[-1] + len(l) + 1)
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
        alias, jl = a.group(1), line_of(up, m.start()) - 1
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
                hits.add(line_of(up, offs[st] + s))
    return sorted(hits)


def write_targets(raw, code):
    """Return (table, line) write targets, resolving aliases from the same statement's FROM or JOIN."""
    lines, up = code.split('\n'), code.upper()
    raw_lines = raw.split('\n')
    res = []
    pat = (r'\b(?:INSERT\s+(?:INTO\s+)?|MERGE\s+(?:INTO\s+)?|UPDATE\s+|DELETE\s+(?:FROM\s+)?)'
           + TOP_TARGET + r'(%s)' % QUALIFIED)
    for m in re.finditer(pat, up):
        ln = line_of(up, m.start())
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


def procedure_role(raw, code):
    name = procedure(raw, code)
    if not name:
        return None
    if re.search(r'_SELECT(?:_\d{8})?(?:_BAK)?$', name):
        return 'select'
    if re.search(r'_SAVE(?:_\d{8})?(?:_BAK)?$', name):
        return 'save'
    if any(not t.startswith(('@', '#')) for t, _ in write_targets(raw, code)):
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


def string_findings(raw, code):
    """Inspect individual calls; do not interpret SQL embedded in string literals."""
    tokens = list(SQL_TOKEN.finditer(code))
    exempt, semantic, concat, concat_ws = set(), set(), set(), set()
    for i, t in enumerate(tokens):
        token = t.group().upper()
        if token in ('CONCAT', 'CONCAT_WS') and (not i or tokens[i - 1].group() != '.') \
                and i + 1 < len(tokens) and tokens[i + 1].group() == '(':
            args = list(call_arguments(tokens, i + 2, ')'))
            safe = token == 'CONCAT' and bool(args) and all(
                len(a) == 1 and re.fullmatch(r"N?'(?:''|[^'])*'", a[0].group(), re.I) for a in args)
            line = line_of(code, t.start())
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
            line = line_of(code, t.start())
            unicode_literals.add(line)
            if not raw[t.start():t.end()].isascii():
                non_ascii_literals.add(line)
    return sorted(concat), sorted(semantic), sorted(unicode_literals), non_ascii_literals, sorted(concat_ws)


def raiserror_msgs(raw, code):
    msgs = {}
    for m in re.finditer(r'\bRAISERROR\s*\(\s*N?\'', code, re.I):
        s = m.end()
        e = raw.find("'", s)
        while e >= 0 and raw.startswith("''", e):
            e = raw.find("'", e + 2)
        msgs.setdefault(raw[s:e], line_of(code, m.start()))
    return msgs


def unchanged_lines(raw, original):
    if original is None:
        return {}

    def normalized(text):
        code = mask(text)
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

    old, new = normalized(original), normalized(raw)
    a, b = [t for t, _ in old], [t for t, _ in new]
    # Match the token stream: comma placement and JOIN/ON line breaks do not change its order.
    blocks = [(0, 0, len(a))] if a == b else difflib.SequenceMatcher(None, a, b, autojunk=False).get_matching_blocks()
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
    code = mask(raw)
    up = code.upper()
    lines, raw_lines = up.split('\n'), raw.split('\n')
    role = procedure_role(raw, code)
    save = role == 'save'
    r = []
    prior = unchanged_lines(raw, original)

    def item(name, hit_lines, note='', fail_state=FAIL):
        r.append((fail_state if hit_lines else PASS, name, hit_lines, note))

    item_new = item

    if save:
        tx = find_lines(r'\bBEGIN\s+TRAN(SACTION)?\b|\bSAVE\s+TRAN(SACTION)?\b|\bCOMMIT\b|\bROLLBACK\b'
                        r'|\bBEGIN\s+TRY\b|\bBEGIN\s+CATCH\b|\bTHROW\b|\bXACT_ABORT\b|\bXACT_STATE\b'
                        r'|\w*TRANCOUNT\b', up)
        # The caller decides transaction ownership (erp save-call.md): trn owns it, plain does not.
        c = (caller or 'unknown').lower()
        c = SAVE_CALLS.get(c, c)
        if c == 'trn':
            item('트랜잭션 코드 없음(호출부가 트랜잭션)', tx)
        elif c == 'plain':
            r.append((PASS if tx else FAIL, '트랜잭션 코드 유지(호출부 트랜잭션 없음)', [],
                      '' if tx else 'The caller does not own a transaction and the procedure has none.'))
        else:
            r.append((CHECK, '트랜잭션 코드(호출부 미확인)', tx,
                      'Transaction code is present.' if tx else 'No transaction code; confirm the caller owns it.'))
        # Per-row calls to the common numbering procedure are the only loop exception.
        loops = find_lines(r'\bWHILE\b|\bCURSOR\b', up)
        if loops and NUMBERING_SP and NUMBERING_SP in up:
            r.append((CHECK, '루프(WHILE·커서) 없음', loops, 'Confirm that the loop calls the numbering procedure per row.'))
        else:
            item('루프(WHILE·커서) 없음', loops)
        item('건수 변수·@@ROWCOUNT 없음', find_lines(r'@@ROWCOUNT\b|@(?!\w*TRANCOUNT\b)\w*(CNT|COUNT)\b', up))
        item('MAX 순번 변수 없음', find_lines(r'\bSELECT\s+@\w+\s*=\s*(ISNULL\s*\(\s*)?MAX\s*\(', up))
        inter = []
        for m in re.finditer(r'\bINSERT\s+(INTO\s+)?[@#]\w+', up):
            ln = line_of(up, m.start())
            seg = '\n'.join(lines[ln - 1:statement_end(lines, ln - 1) + 1])
            if 'OPENXML' not in seg:
                inter.append(ln)
        item('중간 결과 테이블(XML 파싱 외) 없음', inter)
        item('OUTPUT INSERTED/DELETED 없음', find_lines(r'\bOUTPUT\s+(INSERTED|DELETED)\b', up))
        # The common numbering procedure owns allocation.
        if NUMBER_TABLE:
            item('채번 테이블(%s) 직접 쓰기 없음' % NUMBER_TABLE,
                 sorted({ln for t, ln in write_targets(raw, code) if t == NUMBER_TABLE}))
    item('잠금 힌트 없음', find_lines(r'\b(UPDLOCK|HOLDLOCK|ROWLOCK|PAGLOCK|TABLOCKX?|XLOCK|NOLOCK|READPAST)\b', up))
    item('120자 이하', [i + 1 for i, l in enumerate(raw_lines) if len(l) > 120])
    item('탭 문자 없음', [i + 1 for i, l in enumerate(raw_lines) if '\t' in l])
    lower = [i + 1 for i, l in enumerate(code.split('\n'))
             if any(re.search('[a-z]', t) for t in re.findall(r'(?<![\w@#$])[A-Za-z_@#][\w@#$]*', l))]
    item('리터럴·주석·[...] 밖 소문자 없음', lower)
    item('LEFT/RIGHT/FULL JOIN에 OUTER', find_lines(r'\b(LEFT|RIGHT|FULL)\s+JOIN\b', up))
    item('선행 쉼표(줄 끝 쉼표 없음)', [i + 1 for i, l in enumerate(lines) if l.rstrip().endswith(',')])
    right = []
    for i, l in enumerate(lines):
        m = re.match(r'( *)(FROM|WHERE)\b', l)
        head = next((x for x in reversed(lines[max(0, i - 40):i]) if re.match(r'\s*SELECT\b', x)), None)
        if m and head is not None:
            diff = len(m.group(1)) - (len(head) - len(head.lstrip()))
            if diff == {'FROM': 2, 'WHERE': 1}[m.group(2)]:
                right.append(i + 1)
    item('오른쪽 맞춤 절(  FROM / WHERE) 없음', right)
    sub = re.sub(r'\bIF\s+(NOT\s+)?EXISTS\b', lambda m: ' ' * len(m.group(0)), up)
    item('WHERE의 EXISTS/IN 서브쿼리 없음',
         find_lines(r'\b(WHERE|AND|OR)\s+(NOT\s+)?EXISTS\s*\(|\bIN\s*\(\s*SELECT\b', sub))
    item('모드 조건을 쿼리 WHERE에 넣지 않음', find_lines(r'\bWHERE\s+\(?\s*@WORKTYPE\s*(IN\b|=|<>)', up))
    one = [line_of(up, m.start()) for m in re.finditer(r'\bINSERT\s+(INTO\s+)?[@#\w.\[\]_]+\s*\(([^)\n]*)\)', up)
           if m.group(2).count(',') >= 2]
    item('INSERT 열 목록을 한 줄로 쓰지 않음', one)
    single = []
    for m in re.finditer(r'\bINSERT\s+(INTO\s+)?[@#\w.\[\]_]+\s*\n\s*\(\s*\n(.*?)\n\s*\)', up, re.S):
        rows = m.group(2).split('\n')
        first = line_of(up, m.start(2))
        for k, row in enumerate(rows[:-1]):
            if re.match(r'^\s*,?\s*[\w@#]+\s*$', row):
                single.append(first + k)
    item('INSERT 열 목록에 한 칸짜리 줄 없음(마지막 줄 제외)', single)
    multi = []
    for m in re.finditer(r'(\bDECLARE\s+@\w+\s+TABLE|\bOPENXML\s*\([^)]*\)\s*WITH)\s*\((.*?)\n\s*\)', up, re.S):
        first = line_of(up, m.start(2))
        for k, row in enumerate(m.group(2).split('\n')):
            if len(re.findall(TYPES, row)) >= 2:
                multi.append(first + k)
    item('테이블 변수·OPENXML WITH 열은 한 줄에 하나', sorted(set(multi)))
    item('긴 값 때문에 벌어진 칸(20칸 이상 공백) 없음', find_lines(r'\S {20,},', up))
    agg = [line_of(up, m.start()) for m in re.finditer(r'\b(SUM|MAX|MIN|AVG)\s*\([^()]*(\([^()]*\)[^()]*)*\)\s+AS\s+QTY\b', up)
           if up[:m.start()].count('(') > up[:m.start()].count(')')]
    item('파생 테이블 집계 열 이름이 QTY가 아님', agg)
    twice = []
    for i, l in enumerate(lines):
        # Find repeated QTY references within one comparison.
        for part in re.split(r'\b(?:AND|OR|WHERE|ON|WHEN|THEN|ELSE|IF|CASE|END)\b', l):
            if re.search(r'<=|>=|<(?!>)|(?<!<)>', part) and len(re.findall(r'(?<!@)\bQTY\b', part)) >= 2:
                twice.append(i + 1)
                break
    item('한 비교식에 QTY 두 번 없음', twice)
    # Use derived joins or table variables instead of CTEs and #temp tables.
    item('CTE(WITH … AS) 없음', find_lines(r'(^|;)\s*WITH\s+\w+\s*(\([^)]*\))?\s*AS\s*\(', up, re.M))
    item('#임시 테이블 없음', find_lines(r'\bCREATE\s+TABLE\s+#|\bINTO\s+#\w+', up))
    # ON starts on the next line below the JOIN's I, except for a one-line IF EXISTS validation.
    item('ON은 JOIN 다음 줄', [i + 1 for i, l in enumerate(lines)
                               if re.search(r'\bJOIN\b.*\bON\b', l)
                               and not re.match(r'\s*IF\s+(NOT\s+)?EXISTS\b', l)
                               and not re.search(r'\bON\s*\(?\s*1\s*=\s*1\b', l)])
    # Allow SELECT * for OPENXML parsing and table-valued function results.
    star = []
    for ln in find_lines(r'\bSELECT\s+(DISTINCT\s+)?(TOP\s*\(?\d+\)?\s+)?(\w+\.)?\*', up):
        near = ' '.join(lines[ln - 1:ln + 2])
        prev = ' '.join(lines[max(0, ln - 2):ln])
        if not re.search(r'\bOPENXML\b|\bFROM\s+(DBO\.)?\w+\s*\(', near) and not re.search(r'\bEXISTS\s*\(\s*(SELECT\b|$)', prev):
            star.append(ln)
    item('SELECT * 없음(OPENXML·테이블 함수 제외)', star)
    # Omit DBO. for tables, including write targets, but not for function calls.
    dbo = set()
    for m in TABLE_TARGET.finditer(code):
        ids = identifiers(raw[m.start(1):m.end(1)])
        if len(ids) < 2 or ids[-2] != 'DBO':
            continue
        if m.group().split()[0].upper() in ('FROM', 'JOIN') and table_function(code[m.end():]):
            continue  # table-valued function, not a table
        dbo.add(line_of(code, m.start()))
    item('테이블(FROM/JOIN·쓰기 대상)에 DBO. 스키마 없음', sorted(dbo))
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
    if onf:
        r.append((CHECK, 'ON에 키 외 필터', onf, 'Check whether a move to outer WHERE would preserve the intended rows.'))
    # Use ISNULL(X, '') <> '' in conditions; NULLIF is for displayed values.
    item("조건의 빈 값 확인은 ISNULL(X, '') <> ''",
         find_lines(r'\bNULLIF\s*\([^()]*(\([^()]*\)[^()]*)*\)\s*IS\s+(NOT\s+)?NULL\b', up))
    # Use one source for each value rather than falling back to another column.
    item_new('ISNULL/COALESCE로 다른 열 대체 없음',
             find_lines(r'\b(ISNULL|COALESCE)\s*\(\s*[\w@]+\.\w+\s*,\s*(ISNULL\s*\(\s*)?[\w@]+\.\w+', up))
    item_new('IS NULL / IS NOT NULL 대신 ISNULL(X, \'\') = \'\' / <> \'\'', find_lines(r'\bIS\s+(NOT\s+)?NULL\b', up))
    # Every CASE needs ELSE, including nested expressions.
    noelse = []
    for m in re.finditer(r'\bCASE\b', up):
        depth, j, has_else = 1, m.end(), False
        for w in re.finditer(r'\b(CASE|END|ELSE)\b', up[m.end():]):
            if w.group(1) == 'CASE':
                depth += 1
            elif w.group(1) == 'END':
                depth -= 1
                if depth == 0:
                    break
            elif depth == 1:
                has_else = True
        if not has_else:
            noelse.append(line_of(up, m.start()))
    item_new('CASE에는 ELSE', sorted(set(noelse)))
    # The first table inside a derived JOIN takes a T-family alias.
    noalias = []
    for m in re.finditer(r'\bJOIN\s*\(\s*SELECT\b', up):
        fm = re.search(r'\bFROM\s+(@?\w+)(?:\s+(?:AS\s+)?(?!WHERE\b|GROUP\b|INNER\b|LEFT\b|RIGHT\b|FULL\b|JOIN\b'
                       r'|CROSS\b|OUTER\b|ORDER\b|UNION\b|WITH\b)(\w+))?', up[m.end():m.end() + 4000])
        if fm and not re.fullmatch(r'T\w*', fm.group(2) or '') and not fm.group(1).startswith('@'):
            noalias.append(line_of(up, m.end() + fm.start()))
    item_new('파생 테이블 안 별칭은 T 계열(FROM <테이블> T)', sorted(set(noalias)))
    # Join grouped sequence MAX with LEFT OUTER JOIN, not CROSS JOIN.
    item_new('MAX 파생 테이블은 CROSS JOIN이 아닌 LEFT OUTER JOIN(GROUP BY)',
             find_lines(r'\bCROSS\s+JOIN\s*\(\s*SELECT\b(?:(?!\bFROM\b)[\s\S]){0,400}\bMAX\s*\(', up))
    # Master tables use LEFT OUTER JOIN. An IF EXISTS check may join them to validate existence itself.
    exists_spans = []
    for m in re.finditer(r'\bIF\s+(NOT\s+)?EXISTS\s*\(', up):
        depth, k = 1, m.end()
        while k < len(up) and depth:
            depth += {'(': 1, ')': -1}.get(up[k], 0)
            k += 1
        exists_spans.append((line_of(up, m.start()), line_of(up, k - 1)))
    joined = []
    for m in JOIN_TABLE.finditer(code):
        if (m.group(1) or '').upper() not in ('', 'INNER') or table_function(code[m.end():]):
            continue
        ids = identifiers(raw[m.start(2):m.end(2)])
        if ids:
            joined.append((line_of(code, m.start()), ids[-1]))
    if MASTER:
        item_new('마스터 테이블은 LEFT OUTER JOIN',
                 sorted({ln for ln, base in joined if re.fullmatch(MASTER, base, re.I)
                         and not any(a <= ln <= b for a, b in exists_spans)}))
    # Wrap optional values with ISNULL(X, 0) in comparisons, multiplication and division.
    item_new('LEFT JOIN 값 비교·계산은 ISNULL(X, 0)', left_join_bare(up, lines))
    if save:
        # SAVE debug result sets can confuse the caller. Exclude INSERT SELECT, IF EXISTS and derived queries.
        dbg = []
        for m in re.finditer(r'(?m)^[ \t]*(SELECT\b)', up):
            ln = line_of(up, m.start(1))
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
        item_new('SAVE에 결과 집합 SELECT 없음(디버그 SELECT 제거)', dbg)
        item_new('MODIP에는 @USERIP', find_lines(r'\bMODIP\s*=\s*@USERID\b', up))
    # Use INNER JOIN only for SAVE staging or a user-required relationship.
    inner = sorted({ln for ln, base in joined if ln not in prior and not base.startswith(('@', '#'))
                    and not (MASTER and re.fullmatch(MASTER, base, re.I))})
    if inner:
        r.append((CHECK, 'INNER JOIN(스테이징 @TMP 외)', inner, 'Use LEFT OUTER JOIN for optional relationships.'))
    fmt = find_lines(r'\bFORMAT\s*\(', up)
    if fmt:
        r.append((CHECK, 'FORMAT 사용', fmt, 'Use CONVERT outside fixed display formats.'))
    hav = find_lines(r'\bHAVING\b', up)
    if hav:
        r.append((CHECK, 'HAVING 사용', hav, 'Check whether an outer WHERE over a derived column preserves results.'))
    # Unicode literals are allowed for the dynamic SQL statement and parameter definitions.
    concat, concat_review, unicode_literals, _, concat_ws = string_findings(raw, code)
    concat_id = 'CONCAT( 없음(문자열은 +로 잇는다)'
    item_new(concat_id, concat, 'Check NULL, numeric conversion and separator behavior before replacing with +.'
             if concat_review else '')
    if concat_ws:
        r.append((CHECK, concat_id, concat_ws, 'Preserve CONCAT_WS separator and NULL behavior.'))
    item_new("N'…' 리터럴 없음", unicode_literals)
    if role == 'select':
        # Use one SELECT with derived tables, CROSS APPLY or window functions, not staging variables.
        item_new('조회 SP에 변수테이블 없음', find_lines(r'\bDECLARE\s+@\w+\s+(AS\s+)?TABLE\b', up))
    if not save:
        # INSERT SELECT uses a column grid (style-insert.md).
        grid = set()
        for m in re.finditer(r'\bINSERT\s+(INTO\s+)?[@#\w.\[\]_]+', up):
            ln = line_of(up, m.start())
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
        item('SELECT 열은 한 줄에 하나(선행 쉼표)', many)
    if original is not None:
        old = raiserror_msgs(original, mask(original))
        for msg, ln in raiserror_msgs(raw, code).items():
            if msg not in old:
                r.append((CHECK, '요청에 없는 검증일 수 있음', [ln], "RAISERROR '%s'" % msg))
        before = {name: set(ls) for st, name, ls, _ in run_checks(original, caller)[0] if st == FAIL}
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
    return r, save


def fmt_lines(ls, limit=12):
    s = ', '.join(str(x) for x in ls[:limit])
    return ('line(s) ' + s + (' and %d more' % (len(ls) - limit) if len(ls) > limit else '')) if ls else ''


# IDs are a compatibility contract for comply fixtures. Translate only their presentation.
LABELS = {
    '트랜잭션 코드 없음(호출부가 트랜잭션)': 'No transaction code when the caller owns the transaction',
    '트랜잭션 코드 유지(호출부 트랜잭션 없음)': 'Keep transaction code when the caller has no transaction',
    '트랜잭션 코드(호출부 미확인)': 'Transaction code (caller unknown)',
    '루프(WHILE·커서) 없음': 'No loops (WHILE or cursor)',
    '건수 변수·@@ROWCOUNT 없음': 'No count variables or @@ROWCOUNT',
    'MAX 순번 변수 없음': 'No MAX sequence variable',
    '중간 결과 테이블(XML 파싱 외) 없음': 'No staging result tables except XML parsing',
    'OUTPUT INSERTED/DELETED 없음': 'No OUTPUT INSERTED/DELETED',
    '잠금 힌트 없음': 'No lock hints',
    '120자 이하': 'At most 120 characters per line',
    '탭 문자 없음': 'No tabs',
    '리터럴·주석·[...] 밖 소문자 없음': 'Use uppercase outside literals, comments and delimited identifiers',
    'LEFT/RIGHT/FULL JOIN에 OUTER': 'Spell OUTER in LEFT/RIGHT/FULL JOIN',
    '선행 쉼표(줄 끝 쉼표 없음)': 'Use leading commas, not trailing commas',
    '오른쪽 맞춤 절(  FROM / WHERE) 없음': 'Do not right-align FROM or WHERE',
    'WHERE의 EXISTS/IN 서브쿼리 없음': 'No EXISTS/IN subqueries in WHERE',
    '모드 조건을 쿼리 WHERE에 넣지 않음': 'No mode condition in WHERE',
    'INSERT 열 목록을 한 줄로 쓰지 않음': 'No single-line INSERT column list',
    'INSERT 열 목록에 한 칸짜리 줄 없음(마지막 줄 제외)': 'No single-column rows in INSERT column grids except the last',
    '테이블 변수·OPENXML WITH 열은 한 줄에 하나': 'One column per line in table variables and OPENXML WITH',
    '긴 값 때문에 벌어진 칸(20칸 이상 공백) 없음': 'No 20-space gaps from long values',
    '파생 테이블 집계 열 이름이 QTY가 아님': 'Do not name derived aggregate columns QTY',
    '한 비교식에 QTY 두 번 없음': 'No repeated QTY in one comparison',
    'CTE(WITH … AS) 없음': 'No CTE (WITH … AS)',
    '#임시 테이블 없음': 'No #temp tables',
    'ON은 JOIN 다음 줄': 'Put ON on the line after JOIN',
    'SELECT * 없음(OPENXML·테이블 함수 제외)': 'No SELECT * except OPENXML and table-valued functions',
    '테이블(FROM/JOIN·쓰기 대상)에 DBO. 스키마 없음': 'No DBO. schema on table references or write targets',
    'ON에 키 외 필터': 'Non-key filter in ON',
    "조건의 빈 값 확인은 ISNULL(X, '') <> ''": "Check empty values with ISNULL(X, '') <> ''",
    'ISNULL/COALESCE로 다른 열 대체 없음': 'No column fallback with ISNULL/COALESCE',
    "IS NULL / IS NOT NULL 대신 ISNULL(X, '') = '' / <> ''": "Use ISNULL(X, '') = '' / <> '' instead of IS [NOT] NULL",
    'CASE에는 ELSE': 'Include ELSE in CASE',
    '파생 테이블 안 별칭은 T 계열(FROM <테이블> T)': 'Use a T-family alias inside a derived table',
    'MAX 파생 테이블은 CROSS JOIN이 아닌 LEFT OUTER JOIN(GROUP BY)': 'Use LEFT OUTER JOIN on grouped MAX, not CROSS JOIN',
    '마스터 테이블은 LEFT OUTER JOIN': 'Master tables use LEFT OUTER JOIN',
    'LEFT JOIN 값 비교·계산은 ISNULL(X, 0)': 'Wrap LEFT JOIN values with ISNULL(X, 0) for comparisons or calculations',
    'SAVE에 결과 집합 SELECT 없음(디버그 SELECT 제거)': 'No debug result SELECT in SAVE procedures',
    'MODIP에는 @USERIP': 'Use @USERIP for MODIP',
    'INNER JOIN(스테이징 @TMP 외)': 'INNER JOIN outside @TMP staging',
    'FORMAT 사용': 'FORMAT usage',
    'HAVING 사용': 'HAVING usage',
    'CONCAT( 없음(문자열은 +로 잇는다)': 'Prefer + to built-in CONCAT when equivalent',
    "N'…' 리터럴 없음": "No N'…' literals except the SQL and parameter declaration of sp_executesql",
    '조회 SP에 변수테이블 없음': 'No table variables in SELECT procedures',
    'SELECT 열은 한 줄에 하나(선행 쉼표)': 'One SELECT column per line, with leading commas',
    '요청에 없는 검증일 수 있음': 'Potentially unrequested validation',
}


def item_label(name):
    base = name.removesuffix(PRE_EXISTING)
    if NUMBER_TABLE and base == '채번 테이블(%s) 직접 쓰기 없음' % NUMBER_TABLE:
        label = 'No direct write to numbering table %s' % NUMBER_TABLE
    else:
        label = LABELS.get(base, base)
    return label + name[len(base):]


def report(results):
    out = []
    for st, name, ls, note in results:
        tail = ' / '.join(x for x in (fmt_lines(ls), note) if x)
        out.append('[%s] %s%s' % (st, item_label(name), (': ' + tail) if tail else ''))
    judged = [x for x in results if x[0] in (PASS, FAIL)]
    ok = sum(1 for x in judged if x[0] == PASS)
    verdict = 'PASS' if ok == len(judged) else 'FAIL'
    out.append('ACE-CHECK: %s %d/%d' % (verdict, ok, len(judged)))
    return out, verdict == 'PASS'


def main(argv=None):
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
    results, _ = run_checks(raw, a.caller, orig)
    lines, ok = report(results)
    role = procedure_role(raw, mask(raw))
    print('Target: %s (%s, caller %s)' % (a.file, role.upper() + ' procedure' if role else 'SQL', a.caller))
    print('\n'.join(lines))
    return 0 if ok else 1


if __name__ == '__main__':
    sys.exit(main())
