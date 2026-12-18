"""Token and statement structure of a T-SQL procedure, for outline tools (no DB, no verdicts).

tokens(raw)            tokens over the masked text (comments blanked, literals kept as spans of the raw text)
header(toks)           procedure name, schema, parameter tokens and the index where the body starts
statements(toks, i)    statement tree of the body: kind, token range, children (BEGIN … END), IF/WHILE branches
comparisons(...)       `<operand> = 'X'`, `<>`, `!=`, `[NOT] IN (...)` with literal values only
"""
import bisect
import copy
import re

from check_sql import mask

TOKEN = re.compile(r"\s+|[Nn]?'[^']*'?|\[[^\]]*\]?|\"[^\"]*\"?|(?:[A-Za-z_@#$]|[^\x00-\x7f\s])(?:[\w@#$]|[^\x00-\x7f\s])*|"
                   r"\d+(?:\.\d*)?(?:[Ee][+-]?\d+)?|\.\d+|[+\-*/%&|^]=|<>|!=|>=|<=|!<|!>|::|.", re.S)
HEADS = {'SELECT', 'INSERT', 'UPDATE', 'DELETE', 'MERGE', 'IF', 'WHILE', 'SET', 'DECLARE', 'EXEC', 'EXECUTE',
         'RETURN', 'BEGIN', 'END', 'ELSE', 'PRINT', 'RAISERROR', 'THROW', 'COMMIT', 'ROLLBACK', 'OPEN', 'FETCH',
         'CLOSE', 'DEALLOCATE', 'TRUNCATE', 'WITH', 'GO', 'WAITFOR', 'GOTO', 'BREAK', 'CONTINUE', 'SAVE', 'GRANT',
         'DENY', 'REVOKE'}
PERMISSIONS = {'GRANT', 'DENY', 'REVOKE'}
BLOCK_NOT = {'TRAN', 'TRANSACTION', 'DISTRIBUTED', 'DIALOG', 'CONVERSATION'}
SET_OPS = {'UNION', 'ALL', 'EXCEPT', 'INTERSECT'}
MAX_DEPTH = 300
ASSIGN = {'=', '+=', '-=', '*=', '/=', '%=', '&=', '|=', '^='}
EXPR_OPS = {'+', '-', '*', '/', '%', '&', '|', '^', '||', 'COLLATE'}


class Tok(object):
    __slots__ = ('kind', 'up', 'start', 'end', 'depth')

    def __init__(self, kind, up, start, end, depth):
        self.kind, self.up, self.start, self.end, self.depth = kind, up, start, end, depth

    def __repr__(self):
        return '%s@%d' % (self.up, self.start)


class Source(object):
    """Raw text, masked text, tokens and a fast offset → line lookup."""

    def __init__(self, raw):
        self.raw = raw
        self.code = mask(raw)
        self.newlines = [i for i, c in enumerate(raw) if c == '\n']
        self.toks = tokens(self.code)

    def line(self, pos):
        return bisect.bisect_left(self.newlines, pos) + 1

    def text(self, a, b):
        """raw[a:b] with comments removed (mask turns comment characters into spaces, literals into '_')."""
        return ''.join(' ' if c == ' ' and r not in ' \t\n' else r for c, r in zip(self.code[a:b], self.raw[a:b]))

    def literal(self, tok):
        """Value of a string literal token, from the raw text."""
        s = self.raw[tok.start:tok.end]
        s = s[1:] if s[:1] in 'Nn' else s
        return s[1:-1].replace("''", "'") if len(s) >= 2 and s.endswith("'") else s[1:]


def ident(src, tok):
    """Identifier text without [ ] or quotes, from the raw text."""
    s = src.raw[tok.start:tok.end]
    if s.startswith('['):
        return s[1:-1].replace(']]', ']')
    if s.startswith('"'):
        return s[1:-1].replace('""', '"')
    return s


def tokens(code):
    out, depth = [], 0
    for m in TOKEN.finditer(code):
        s = m.group(0)
        c = s[0]
        if c.isspace():
            continue
        if c == "'" or (c in 'Nn' and s[1:2] == "'"):
            kind = 'str'
        elif c == '[' or c == '"':
            kind = 'ident'
        elif c.isalpha() or c in '_#$' or c > '\x7f':
            kind = 'word'
        elif c == '@':
            kind = 'var'
        elif c.isdigit() or (c == '.' and len(s) > 1):
            kind = 'num'
        else:
            kind = 'op'
        if s == ')':
            depth -= 1
        out.append(Tok(kind, s.upper(), m.start(), m.end(), depth))
        if s == '(':
            depth += 1
    return out


def close(toks, i):
    """Index of the ')' matching the '(' at toks[i]."""
    d = toks[i].depth
    for k in range(i + 1, len(toks)):
        if toks[k].up == ')' and toks[k].depth == d:
            return k
    return len(toks) - 1


def is_header(toks, i):
    if toks[i].up not in ('CREATE', 'ALTER') or toks[i].depth != 0:
        return False
    if toks[i].up == 'ALTER' and i >= 2 and toks[i - 2].up == 'CREATE' and toks[i - 1].up == 'OR':
        return False
    k = i + 1
    if k + 1 < len(toks) and toks[k].up == 'OR' and toks[k + 1].up == 'ALTER':
        k += 2
    return k < len(toks) and toks[k].up in ('PROC', 'PROCEDURE')


def procedure(src, name=None):
    """View of one procedure's tokens; all offsets and line numbers remain file-relative."""
    toks = src.toks
    starts = [i for i in range(len(toks)) if is_header(toks, i)]
    offsets = [t.start for t in toks]
    separators = [bisect.bisect_left(offsets, m.start()) for m in
                  re.finditer(r'^[^\S\n]*GO(?:[^\S\n]+\d+)?[^\S\n]*$', src.code, re.I | re.M)]
    choices = []
    for i, start in enumerate(starts):
        end = starts[i + 1] if i + 1 < len(starts) else len(toks)
        go = bisect.bisect_right(separators, start)
        if go < len(separators):
            end = min(end, separators[go])
        selected = copy.copy(src)
        selected.toks = toks[start:end]
        hd = header(selected.toks)
        if hd and hd['name']:
            parts = [ident(src, hd[k]) for k in ('schema', 'name') if hd[k]]
            choices.append((selected, hd, parts))
    wanted = None
    if name is not None:
        name_src = Source(name)
        wanted = [ident(name_src, t).upper() for t in name_src.toks if t.up != '.']
    for i, (selected, hd, parts) in enumerate(choices):
        if wanted is None or wanted == [p.upper() for p in parts[-len(wanted):]]:
            return selected, hd, ['.'.join(c[2]) for j, c in enumerate(choices) if j != i]
    raise ValueError('CREATE/ALTER PROCEDURE was not found' + (': ' + name if name else ''))


def header(toks):
    """{'name', 'schema', 'params': [token ranges], 'body': index of the first body token} or None."""
    for i, t in enumerate(toks):
        if is_header(toks, i):
            k = i + 1
            if k + 1 < len(toks) and toks[k].up == 'OR' and toks[k + 1].up == 'ALTER':
                k += 2
            if k < len(toks) and toks[k].up in ('PROC', 'PROCEDURE'):
                break
    else:
        return None
    k += 1
    parts = []
    while k < len(toks) and toks[k].kind in ('word', 'ident'):  # name or schema.name
        parts.append(k)
        k += 1
        if k + 1 < len(toks) and toks[k].up == '.' and toks[k + 1].kind in ('word', 'ident'):
            k += 1
        else:
            break
    if k < len(toks) and toks[k].up == ';' and toks[k - 1].kind != 'op':  # numbered procedure `name;1`
        k += 2
    d0 = toks[k].depth if k < len(toks) else 0
    a, body, prev = k, None, None
    for j in range(k, len(toks)):
        t = toks[j]
        if t.depth == d0 and t.up == 'AS' and t.kind == 'word' and not (prev and (prev.kind == 'var' or
                                                                                 prev.up in ('EXECUTE', 'EXEC'))):
            body = j
            break
        prev = t
    if body is None:
        return None
    end = body
    for j in range(a, body):  # WITH RECOMPILE / ENCRYPTION / EXECUTE AS … and FOR REPLICATION end the list
        t = toks[j]
        if t.depth == d0 and t.kind == 'word' and (t.up == 'WITH' or (t.up == 'FOR' and j + 1 < body and
                                                                       toks[j + 1].up == 'REPLICATION')):
            end = j
            break
    if end > a and toks[a].up == '(' and close(toks, a) == end - 1:
        a, end = a + 1, end - 1
    params, cur = [], []
    for j in range(a, end):
        t = toks[j]
        if t.up == ',' and t.depth == toks[a].depth:
            params.append(cur)
            cur = []
        else:
            cur.append(j)
    if cur:
        params.append(cur)
    names = [toks[p] for p in parts]
    return {'name': names[-1] if names else None, 'schema': names[-2] if len(names) > 1 else None,
            'params': [p for p in params if p and toks[p[0]].kind == 'var'], 'body': body + 1}


def is_cte(toks, i):
    """WITH at toks[i] opens a common table expression: `WITH name [(cols)] AS (`."""
    k = i + 1
    if k >= len(toks) or toks[k].kind not in ('word', 'ident') or toks[k].up == 'XMLNAMESPACES':
        return toks[k].up == 'XMLNAMESPACES' if k < len(toks) else False
    k += 1
    if k < len(toks) and toks[k].up == '(':
        k = close(toks, k) + 1
    return k + 1 < len(toks) and toks[k].up == 'AS' and toks[k + 1].up == '('


def is_block(toks, i):
    return toks[i].up == 'BEGIN' and not (i + 1 < len(toks) and toks[i + 1].up in BLOCK_NOT)


class Parser(object):
    """Statement tree. A statement is {'kind', 'a', 'b' (exclusive), 'children', 'cond', 'then', 'else'}."""

    def __init__(self, toks):
        self.t = toks
        self.n = len(toks)
        self.depth = 0

    def block(self, i, stop_at_end):
        out = []
        while i < self.n:
            t = self.t[i]
            if t.up == 'END' and t.kind == 'word':
                if stop_at_end:
                    return out, i
                i += 1  # a stray END
                continue
            if t.up == ';':
                i += 1
                continue
            st = self.statement(i)
            out.append(st)
            i = st['b']
        return out, i

    def statement(self, i):
        self.depth += 1
        try:
            if self.depth > MAX_DEPTH:
                raise ValueError('statements nested deeper than %d levels' % MAX_DEPTH)
            return self._statement(i)
        finally:
            self.depth -= 1

    def _statement(self, i):
        t = self.t[i]
        if is_block(self.t, i):
            kind = 'BEGIN ' + self.t[i + 1].up if i + 1 < self.n and self.t[i + 1].up in ('TRY', 'CATCH') else 'BEGIN'
            j = i + (2 if kind != 'BEGIN' else 1)
            children, j = self.block(j, True)
            j += 1  # END
            if j < self.n and self.t[j].up in ('TRY', 'CATCH') and kind != 'BEGIN':
                j += 1
            return {'kind': kind, 'a': i, 'b': j, 'children': children}
        if t.up in ('IF', 'WHILE'):
            first, chain = None, []
            while True:  # IF … ELSE IF … ELSE IF …: a loop, so long chains cost no recursion
                t = self.t[i]
                j = self.scan(i + 1, 'COND')[0]
                st = {'kind': t.up, 'a': i, 'cond': (i + 1, j), 'then': None}
                if chain:
                    chain[-1]['else'] = st
                else:
                    first = st
                chain.append(st)
                if j >= self.n:
                    break
                st['then'] = self.statement(j)
                j = st['then']['b']
                while j < self.n and self.t[j].up == ';':
                    j += 1
                if t.up == 'IF' and j < self.n and self.t[j].up == 'ELSE':
                    if j + 1 < self.n and self.t[j + 1].up == 'IF':
                        i = j + 1
                        continue
                    st['else'] = self.statement(j + 1) if j + 1 < self.n else None
                    j = st['else']['b'] if st['else'] else j + 1
                break
            for st in chain:
                st['b'] = j
            return first
        kind = t.up if t.kind == 'word' and t.up in HEADS else 'OTHER'
        if kind == 'EXECUTE' or kind == 'EXEC':
            kind = 'EXECUTE AS' if i + 1 < self.n and self.t[i + 1].up == 'AS' else 'EXEC'
        if kind == 'BEGIN':
            kind = 'BEGIN TRAN'
        if kind == 'WITH' and not is_cte(self.t, i):
            kind = 'OTHER'
        j, kind, head = self.scan(i + 1, kind)
        return {'kind': kind, 'a': i, 'b': j, 'head': head if head is not None else i, 'children': []}

    def scan(self, i, kind):
        """End (exclusive) of a simple statement or IF/WHILE condition starting at token i."""
        toks, n = self.t, self.n
        d0 = toks[i - 1].depth if i > 0 else 0
        case, source, set_seen, head = 0, False, False, None
        while i < n:
            t = toks[i]
            if t.depth < d0:
                return i, kind, head
            if t.depth > d0 or t.kind != 'word':
                if t.up == ';' and t.depth == d0:
                    return (i if kind == 'COND' else i + 1), kind, head
                i += 1
                continue
            u = t.up
            prev = toks[i - 1].up if i > 0 else ''
            if u == 'CASE':
                case += 1
            elif u == 'END' and case:
                case -= 1
            elif u == 'ELSE' and case:
                pass
            elif u in HEADS:
                if kind == 'MERGE':
                    pass
                elif kind in PERMISSIONS and u in ('EXEC', 'EXECUTE', 'SELECT', 'INSERT', 'UPDATE', 'DELETE'):
                    pass  # GRANT EXECUTE ON …: a permission name, not a statement
                elif kind == 'WITH' and u in ('SELECT', 'INSERT', 'UPDATE', 'DELETE', 'MERGE'):
                    kind, head = u, i
                elif u == 'SELECT' and prev in SET_OPS:
                    pass
                elif kind == 'INSERT' and not source and u in ('SELECT', 'EXEC', 'EXECUTE', 'WITH'):
                    source = True
                elif kind == 'UPDATE' and u == 'SET' and not set_seen:
                    set_seen = True
                elif kind == 'DECLARE' and u == 'SELECT' and prev == 'FOR':
                    pass
                elif u == 'FETCH' and prev in ('ROWS', 'ROW'):
                    pass
                elif u == 'WITH' and not is_cte(toks, i):
                    pass
                else:
                    return i, kind, head
            elif kind == 'INSERT' and u in ('VALUES', 'DEFAULT'):
                source = True
            i += 1
        return n, kind, head


def statements(toks, start):
    return Parser(toks).block(start, False)[0]


def walk(sts, depth=0, parent=None):
    """Yield (statement, nesting depth, enclosing IF/WHILE or None) in source order, without recursion."""
    stack = [(st, depth, parent) for st in reversed(sts)]
    while stack:
        st, d, par = stack.pop()
        yield st, d, par
        nxt = [(c, d + (st['kind'] == 'BEGIN CATCH'), par) for c in st.get('children') or []]
        nxt += [(st[key], d + 1, st) for key in ('then', 'else') if st.get(key)]
        stack.extend(reversed(nxt))


def qualified(src, i, b):
    """Read a table/alias name, keeping its components separate from punctuation."""
    toks, parts = src.toks, []
    while i < b and toks[i].kind in ('word', 'ident', 'var'):
        parts.append(ident(src, toks[i]).upper())
        i += 1
        if i + 1 < b and toks[i].up == '.' and toks[i + 1].kind in ('word', 'ident'):
            i += 1
        else:
            break
    return parts, i


def table_refs(src, a, b):
    """(source token, name parts, alias) for FROM/JOIN sources, including OPENXML."""
    toks = src.toks
    stop = HEADS | {'AS', 'ON', 'FROM', 'JOIN', 'WHERE', 'GROUP', 'HAVING', 'ORDER', 'OPTION',
                    'INNER', 'LEFT', 'RIGHT', 'FULL', 'CROSS', 'OUTER', 'UNION', 'EXCEPT', 'INTERSECT',
                    'FOR', 'USING', 'OFFSET', 'OUTPUT', 'VALUES', 'AND', 'OR'}
    for i in range(a, b - 1):
        if toks[i].up not in ('FROM', 'JOIN', 'APPLY'):
            continue
        j = i + 1
        parts, end = qualified(src, j, b)
        if not parts:
            continue
        if toks[j].up == 'OPENXML' and end < b and toks[end].up == '(':
            end = close(toks, end) + 1
            if end + 1 < b and toks[end].up == 'WITH':
                end += 1
                if toks[end].up == '(':
                    end = close(toks, end) + 1
                else:
                    _, end = qualified(src, end, b)
        if end < b and toks[end].up == 'AS':
            end += 1
        alias = (ident(src, toks[end]).upper() if end < b and toks[end].kind in ('word', 'ident')
                 and toks[end].up not in stop else parts[-1])
        yield j, parts, alias


def write_target(src, st):
    """One target per DML statement (including staging tables but not SELECT INTO)."""
    toks, kind, b = src.toks, st['kind'], st['b']
    if kind not in ('INSERT', 'UPDATE', 'DELETE', 'MERGE', 'TRUNCATE'):
        return None
    head = st['head']
    i = head + 1
    if i < b and toks[i].up == 'TOP':
        i += 1
        i = close(toks, i) + 1 if i < b and toks[i].up == '(' else i + 1
        if i < b and toks[i].up == 'PERCENT':
            i += 1
    if i < b and toks[i].up in ('INTO', 'FROM', 'TABLE'):
        i += 1
    parts, _ = qualified(src, i, b)
    if not parts or parts[-1] in ('SET', 'FROM', 'TOP', 'STATISTICS'):
        return None
    if kind in ('UPDATE', 'DELETE') and len(parts) == 1:
        for j, source, alias in table_refs(src, head, b):
            if toks[j].depth == toks[head].depth and alias == parts[-1]:
                return source[-1]
    return parts[-1]


def comparisons(src, a, b, operand):
    """Comparisons of `operand(tok)` in toks[a:b] with string literals.

    The operand may be wrapped in ISNULL/COALESCE/LTRIM/RTRIM/TRIM/UPPER/LOWER(…) as first argument, or stand on the
    right (`'X' = @A`). Assignments (`SET @A =`, `SELECT @A =`, `DECLARE @A … =`) are not comparisons.
    Yields {'tok': index, 'op': '=', '<>', 'IN', 'NOT IN', 'values': [...]}.
    """
    toks = src.toks
    out = []
    for i in range(a, b):
        if not operand(toks[i]):
            continue
        lo, hi = i, i  # operand span (qualified column or a bare variable)
        while lo >= a + 2 and toks[lo - 1].up == '.' and toks[lo - 2].kind in ('word', 'ident'):
            lo -= 2
        while lo >= a + 2 and toks[lo - 1].up == '(':
            wrapper = toks[lo - 2].up
            if wrapper in ('ISNULL', 'COALESCE'):
                if hi + 3 >= b or toks[hi + 1].up != ',' or toks[hi + 2].kind != 'str' or toks[hi + 3].up != ')':
                    break
                hi += 3
            elif wrapper in ('LTRIM', 'RTRIM', 'TRIM', 'UPPER', 'LOWER'):
                if hi + 1 >= b or toks[hi + 1].up != ')':
                    break
                hi += 1
            else:
                break
            lo -= 2
        before = toks[lo - 1].up if lo > a else ''
        if before in EXPR_OPS or hi + 1 < b and toks[hi + 1].up in EXPR_OPS:
            continue
        if before in ('SET', 'DECLARE', 'SELECT', ',') and hi + 1 < b and toks[hi + 1].up in ASSIGN:
            continue
        k = hi + 1
        if k < b and toks[k].up in ('=', '<>', '!='):
            vals = [toks[k + 1]] if k + 1 < b and toks[k + 1].kind == 'str' else []
            if vals and not (k + 2 < b and toks[k + 2].up in EXPR_OPS):
                out.append({'tok': i, 'lo': lo, 'hi': k + 1, 'op': toks[k].up if toks[k].up != '!=' else '<>',
                            'values': [src.literal(v) for v in vals]})
            continue
        neg = k < b and toks[k].up == 'NOT'
        if neg:
            k += 1
        if k + 1 < b and toks[k].up == 'IN' and toks[k + 1].up == '(':
            e = close(toks, k + 1)
            inner = toks[k + 2:e]
            if inner and all(x.kind == 'str' if n % 2 == 0 else x.up == ',' for n, x in enumerate(inner)):
                out.append({'tok': i, 'lo': lo, 'hi': e, 'op': 'NOT IN' if neg else 'IN',
                            'values': [src.literal(x) for x in inner[::2]]})
            continue
        if lo > a + 1 and toks[lo - 1].up in ('=', '<>', '!=') and toks[lo - 2].kind == 'str' and not (
                lo > a + 2 and toks[lo - 3].up in EXPR_OPS):
            out.append({'tok': i, 'lo': lo - 2, 'hi': hi, 'op': toks[lo - 1].up if toks[lo - 1].up != '!=' else '<>',
                        'values': [src.literal(toks[lo - 2])]})
    return out
