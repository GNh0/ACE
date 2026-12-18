"""Token and member structure of a C# file, for outline tools (no build, no runtime claims).

mask_cs(src)        comments and preprocessor lines → spaces, literal contents → '_' (offsets kept); string spans;
                    #if/#elif/#else sections with their condition
Source(raw)         tokens over the masked text, bracket matching, line lookup
structure(src)      types, methods (incl. expression-bodied and local functions) and conditional regions
"""
import bisect
import re

CONTROL = {'if', 'for', 'foreach', 'while', 'switch', 'catch', 'using', 'lock', 'fixed', 'else', 'do', 'try',
           'finally', 'checked', 'unchecked', 'unsafe', 'get', 'set', 'init', 'add', 'remove'}
NOT_NAME = CONTROL | {'new', 'return', 'throw', 'await', 'yield', 'base', 'this', 'typeof', 'nameof', 'sizeof',
                      'default', 'when', 'case', 'goto', 'var', 'is', 'as', 'in', 'out', 'ref', 'operator', 'stackalloc',
                      'delegate'}
NOT_PREFIX = {'return', 'throw', 'await', 'yield', 'case', 'goto', 'else', 'is', 'as', 'in', 'using', 'lock'}
TYPE_WORDS = {'class', 'struct', 'interface', 'record', 'enum', 'namespace'}
BRANCH = {'if', 'else', 'for', 'foreach', 'while', 'switch', 'catch', 'case', 'do'}
TOKEN = re.compile(r'\s+|@?(?:[A-Za-z_]|[^\x00-\x7f\s])(?:\w|[^\x00-\x7f\s])*|0[xX][0-9a-fA-F_]+\w*|\d[\d_]*(?:\.\d+)?(?:[eE][+-]?\d+)?\w*|'
                   r'\.\d+\w*|=>|==|!=|<=|>=|&&|\|\||\?\?=?|\?\.|\+\+|--|[+\-*/%&|^]=|<<=?|::|.', re.S)


def mask_cs(src):
    """(masked text, {start: (end, content_start, content_end)} for string and char literals,
    [(start, end, condition)] for #if/#elif/#else sections)."""
    out, spans, i, n = list(src), {}, 0, len(src)
    regions, open_ = [], []  # (start, end, condition) of #if/#elif/#else sections; open: [start, condition]

    def blank(a, b, ch):
        for k in range(a, b):
            if out[k] != '\n':
                out[k] = ch
    line_start = True
    while i < n:
        c = src[i]
        if line_start and c == '#':
            j = src.find('\n', i)
            j = n if j < 0 else j
            m = re.match(r'#\s*(if|elif|else|endif)\b\s*([^/\n]*)', src[i:j])
            if m:
                word, cond = m.group(1), m.group(2).strip()
                if word != 'if' and open_:
                    regions.append((open_[-1][0], i, open_[-1][1]))
                    prev = open_.pop()[1]
                    if word == 'elif':
                        open_.append([j, cond])
                    elif word == 'else':
                        open_.append([j, 'not (%s)' % prev])
                if word == 'if':
                    open_.append([j, cond])
            blank(i, j, ' ')
            i = j
            continue
        if c == '\n':
            line_start = True
            i += 1
            continue
        if not c.isspace():
            line_start = False
        if src.startswith('//', i):
            j = src.find('\n', i)
            j = n if j < 0 else j
            blank(i, j, ' ')
            i = j
        elif src.startswith('/*', i):
            j = src.find('*/', i + 2)
            j = n if j < 0 else j + 2
            blank(i, j, ' ')
            i = j
        elif c == '"' or (c in '$@' and re.match(r'[$@]+"', src[i:i + 8])):
            end, a, b = string_end(src, i)
            blank(a, b, '_')
            spans[i] = (end, a, b)
            i = end
        elif c == "'":
            j = i + 1
            while j < n and src[j] not in "'\n":
                j += 2 if src[j] == '\\' else 1
            j = min(j, n)
            blank(i + 1, j, '_')
            spans[i] = (min(j + 1, n) if j < n and src[j] == "'" else j, i + 1, j)
            i = spans[i][0]
        else:
            i += 1
    for start, cond in open_:
        regions.append((start, n, cond))
    return ''.join(out), spans, regions


def string_end(src, i):
    """(end, content start, content end) of the string literal whose prefix starts at i.

    Regular, verbatim @"", interpolated $"" with nested holes, raw \"\"\"…\"\"\" (with $ prefixes); an
    unterminated regular string ends at the line end."""
    n, j, dollars, verbatim = len(src), i, 0, False
    while j < n and src[j] in '$@':
        dollars += src[j] == '$'
        verbatim = verbatim or src[j] == '@'
        j += 1
    q = j
    while q < n and src[q] == '"':
        q += 1
    quotes = q - j
    if quotes >= 3 and not verbatim:
        k = src.find('"' * quotes, q)
        return (n, q, n) if k < 0 else (k + quotes, q, k)
    if quotes == 2 and not verbatim:
        return j + 2, j + 1, j + 1
    k = j + 1
    while k < n:
        c = src[k]
        if c == '"':
            if verbatim and src.startswith('""', k):
                k += 2
                continue
            return k + 1, j + 1, k
        if c == '\\' and not verbatim:
            k += 2
            continue
        if c == '\n' and not verbatim:
            return k, j + 1, k
        if c == '{' and dollars:
            if src.startswith('{{', k):
                k += 2
                continue
            k = hole_end(src, k + 1)
            continue
        k += 1
    return n, j + 1, n


def hole_end(src, k):
    """Index after the '}' closing an interpolation hole that starts at k."""
    n, depth = len(src), 1
    while k < n:
        c = src[k]
        if c == '"' or (c in '$@' and re.match(r'[$@]+"', src[k:k + 8])):
            k = string_end(src, k)[0]
            continue
        if c == "'":
            k += 1
            while k < n and src[k] not in "'\n":
                k += 2 if src[k] == '\\' else 1
            k += 1
            continue
        if c == '{':
            depth += 1
        elif c == '}':
            depth -= 1
            if depth == 0:
                return k + 1
        k += 1
    return n


ESCAPES = {'n': '\n', 'r': '\r', 't': '\t', '0': '\0', 'a': '\a', 'b': '\b', 'f': '\f', 'v': '\v',
           'e': '\x1b'}
ESCAPE = re.compile(r'\\(?:u([0-9a-fA-F]{4})|U([0-9a-fA-F]{8})|x([0-9a-fA-F]{1,4})|(.))', re.S)


def unescape(text):
    """The run-time text of a regular (non-verbatim, non-raw) C# literal's content."""
    def one(m):
        hexa = m.group(1) or m.group(2) or m.group(3)
        if hexa:
            try:
                return chr(int(hexa, 16))
            except (ValueError, OverflowError):
                return m.group(0)
        c = m.group(4)
        return ESCAPES.get(c, c)
    return ESCAPE.sub(one, text) if '\\' in text else text


def regular_literal(raw, i):
    """True when the literal starting at i is a regular or interpolated string/char (escapes apply)."""
    j = i
    while j < len(raw) and raw[j] in '$@':
        if raw[j] == '@':
            return False
        j += 1
    return not raw.startswith('"""', j)


class Tok(object):
    __slots__ = ('kind', 'text', 'start', 'end', 'value')

    def __init__(self, kind, text, start, end, value=None):
        self.kind, self.text, self.start, self.end, self.value = kind, text, start, end, value

    def __repr__(self):
        return '%s@%d' % (self.text, self.start)


class Source(object):
    def __init__(self, raw):
        self.raw = raw.replace('\r\n', '\n')
        try:
            self.code, self.spans, self.regions = mask_cs(self.raw)
        except RecursionError:
            raise ValueError('string literals nested too deeply to read')
        self.newlines = [i for i, c in enumerate(self.raw) if c == '\n']
        self.toks = tokenize(self.raw, self.code, self.spans)
        self.match = brackets(self.toks)

    def line(self, pos):
        return bisect.bisect_left(self.newlines, pos) + 1

    def text(self, a, b):
        """Raw tokens a..b-1 as one line, comments removed."""
        if a >= b:
            return ''
        s, e = self.toks[a].start, self.toks[b - 1].end
        return ' '.join(''.join(' ' if c == ' ' and r not in ' \t\n' else r
                                for c, r in zip(self.code[s:e], self.raw[s:e])).split())

    def generic_end(self, i):
        """Index after the `>` closing type arguments `<…>` at i when a call `(` follows them, else None
        (`F<int, string>(x)`; a `<` comparison is never followed by such a list)."""
        toks, n = self.toks, len(self.toks)
        if i >= n or toks[i].text != '<' or i == 0 or toks[i - 1].kind != 'id':
            return None
        depth, k = 0, i
        while k < n:
            x = toks[k].text
            if x == '<':
                depth += 1
            elif x == '>':
                depth -= 1
                if depth == 0:
                    return k + 1 if k + 1 < n and toks[k + 1].text == '(' else None
            elif not (toks[k].kind == 'id' or x in ('.', ',', '?', '[', ']', '::')):
                return None
            k += 1
        return None

    def call_paren(self, k):
        """Index of the `(` that calls the name at token k (`M(` or `M<T>(`), else None."""
        toks, n = self.toks, len(self.toks)
        if k + 1 < n and toks[k + 1].text == '(':
            return k + 1
        g = self.generic_end(k + 1)
        return g if g is not None else None

    def end_of(self, i):
        """Token index after the expression starting at i (stops at ; , ) ] } at its own level)."""
        toks, n = self.toks, len(self.toks)
        while i < n:
            x = toks[i].text
            if x == '<' and toks[i].kind == 'op':
                g = self.generic_end(i)
                if g is not None:
                    i = g
                    continue
            if toks[i].kind == 'op' and x in '([{':
                i = self.match.get(i, n - 1) + 1
                continue
            if toks[i].kind == 'op' and x in (';', ',', ')', ']', '}'):
                return i
            i += 1
        return n

    def args(self, open_i):
        """[(a, b)] token ranges of the comma-separated items inside the bracket at open_i."""
        close_i = self.match.get(open_i, len(self.toks) - 1)
        out, a = [], open_i + 1
        while a < close_i:
            b = self.end_of(a)
            b = min(b, close_i)
            out.append((a, b))
            a = b + 1
        return [x for x in out if x[0] < x[1]]


def tokenize(raw, code, spans):
    out, i, n = [], 0, len(code)
    while i < n:
        if i in spans:
            end, a, b = spans[i]
            kind = 'chr' if raw[i] == "'" else 'str'
            value = raw[a:b]
            out.append(Tok(kind, code[i:end], i, end, unescape(value) if regular_literal(raw, i) else value))
            i = end
            continue
        m = TOKEN.match(code, i)
        s = m.group(0)
        if not s[0].isspace():
            c = s[0]
            kind = 'id' if (c.isalpha() or c in '_@' or c > '\x7f') and len(s) > (c == '@') else \
                'num' if c.isdigit() or (c == '.' and len(s) > 1) else 'op'
            out.append(Tok(kind, s, i, m.end()))
        i = m.end()
    return out


def brackets(toks):
    """Opening token index → matching closing index (unbalanced input is closed at the end)."""
    pairs, stack = {}, []
    want = {')': '(', ']': '[', '}': '{'}
    for i, t in enumerate(toks):
        if t.kind != 'op':
            continue
        if t.text in '([{':
            stack.append(i)
        elif t.text in want:
            while stack and toks[stack[-1]].text != want[t.text]:
                pairs[stack.pop()] = i - 1
            if stack:
                pairs[stack.pop()] = i
    for k in stack:
        pairs[k] = len(toks) - 1
    return pairs


def skip_attributes(src, a, b):
    toks = src.toks
    while a < b and toks[a].text == '[' and toks[a].kind == 'op':
        a = src.match.get(a, b) + 1
    return a


def method_header(src, a, b, ctx_kind, type_name):
    """Method name token index and parameter '(' when toks[a:b] declares a method, else None."""
    toks = src.toks
    a = skip_attributes(src, a, b)
    p, k = None, a
    while k < b:  # the parameter list: a ( after a name that only `: base(…)` or `where …` may follow
        if toks[k].text == '(' and toks[k].kind == 'op':
            after = src.match.get(k, b) + 1
            if k > a and (toks[k - 1].kind == 'id' or toks[k - 1].text == '>') and \
                    (after >= b or toks[after].text in (':', 'where')):
                p = k
                break
            k = after  # a tuple type `(int, string)` or another group
            continue
        k += 1
    if p is None:
        return None
    k = p - 1
    if toks[k].text == '>':  # generic method name<T>
        depth = 0
        while k >= a:
            depth += (toks[k].text == '>') - (toks[k].text == '<')
            if depth == 0:
                break
            k -= 1
        k -= 1
    if k < a or toks[k].kind != 'id' or toks[k].text in NOT_NAME:
        return None
    prefix = toks[a:k]
    for n, t in enumerate(prefix):
        if t.kind == 'id':
            if t.text in NOT_PREFIX or (t.text == 'new' and n == len(prefix) - 1):
                return None
        elif t.text not in ('.', '<', '>', ',', '[', ']', '?', '*', '::', '(', ')'):
            return None
    if not prefix and not (ctx_kind == 'type' and toks[k].text == type_name):
        return None
    close = src.match.get(p, b)
    rest = toks[close + 1:b]
    if rest and rest[0].text not in (':', 'where'):
        return None
    return k, p


ACCESSORS = {'get', 'set', 'init', 'add', 'remove'}


def member_name(src, a, b, ctx_kind):
    """Name token of a property (`T Name {` / `T Name =>`) or accessor (`get =>`), else None."""
    toks = src.toks
    a = skip_attributes(src, a, b)
    if b - a < 1:
        return None
    if ctx_kind == 'property':
        return b - 1 if toks[b - 1].text in ACCESSORS else None
    if ctx_kind != 'type' or b - a < 2:
        return None
    if any(t.kind != 'id' and t.text not in ('.', '<', '>', ',', '[', ']', '?', '*', '::') for t in toks[a:b]):
        return None
    if any(t.kind == 'id' and t.text in NOT_PREFIX | TYPE_WORDS for t in toks[a:b]):
        return None
    return b - 1 if toks[b - 1].kind == 'id' and toks[b - 1].text not in NOT_NAME else None


def method_params(src, p):
    """[(name, defaults to null)] of the parameter list at '(' index p."""
    out = []
    for a, b in src.args(p):
        ids = [k for k in range(a, b) if src.toks[k].kind == 'id']
        eq = next((k for k in range(a, b) if src.toks[k].text == '='), None)
        names = [k for k in ids if eq is None or k < eq]
        if names:
            out.append((src.toks[names[-1]].text, eq is not None and eq + 1 < b and src.toks[eq + 1].text == 'null'))
    return out


def structure(src):
    """{'types', 'methods', 'branches'}: methods carry start/end offsets, body token range, line range."""
    toks, n = src.toks, len(src.toks)
    types, methods, branches = [], [], []
    stack = []  # (kind, record, saved paren depth)
    start, paren, i = 0, 0, 0
    while i < n:
        t = toks[i]
        x = t.text if t.kind == 'op' else None
        if x in ('(', '['):
            paren += 1
        elif x in (')', ']'):
            paren = max(0, paren - 1)
        elif x == '{':
            ctx = stack[-1] if stack else ('file', None, 0, False, -1)
            kind, rec = classify(src, start, i, paren, ctx, types, methods, branches)
            expr = bool(paren) or any(x2.text in ('=', '=>', 'switch', 'new', 'return') for x2 in toks[start:i])
            stack.append((kind, rec, paren, expr, i, start))
            paren, start = 0, i + 1
        elif x == '}':
            saved = None
            if stack:
                kind, rec, paren, _, _, saved = stack.pop()
                if rec is not None:
                    rec['_end'] = t.end
                    rec['end_line'] = src.line(t.start)
            # a block inside parentheses (`: base(new T { … })`, a lambda argument) is part of the enclosing header
            start = saved if saved is not None and paren else i + 1
        elif x == ';' and paren == 0:
            start = i + 1
        elif x == ',' and paren == 0 and stack and stack[-1][3]:  # items of an initializer or switch expression
            start = i + 1
        elif x == '=>' and paren == 0 and stack and stack[-1][0] in ('type', 'method', 'block', 'property'):
            kind = stack[-1][0]
            local = kind in ('method', 'block')
            h = None if kind == 'property' or (local and toks[i - 1].text != ')') else \
                method_header(src, start, i, kind, (stack[-1][1] or {}).get('name'))
            name_i = h[0] if h else (None if local else member_name(src, start, i, kind))
            if name_i is not None:
                e = src.end_of(i + 1)
                name = toks[name_i].text if kind != 'property' else '%s.%s' % (stack[-1][1]['name'], toks[name_i].text)
                if kind != 'property' and name_i > 0 and toks[name_i - 1].text == 'operator':
                    name = 'operator ' + name
                rec = {'name': name, 'line': src.line(toks[name_i].start), '_start': toks[name_i].start,
                       '_end': toks[min(e, n - 1)].end, 'end_line': src.line(toks[min(e, n - 1)].start),
                       'params': method_params(src, h[1]) if h else [], 'expression_bodied': True}
                methods.append(rec)
        elif t.kind == 'id' and t.text in ('if', 'while', 'for', 'foreach', 'else') and paren == 0:
            j = src.match.get(i + 1, i) + 1 if t.text != 'else' and i + 1 < n and toks[i + 1].text == '(' else i + 1
            if j < n and toks[j].text != '{' and not (t.text == 'else' and toks[j].text == 'if'):
                e = src.end_of(j)
                branches.append((toks[j].start, toks[min(e, n - 1)].end))
        elif t.kind == 'id' and paren == 0 and stack and stack[-1][0] == 'block' and \
                (t.text == 'case' or (t.text == 'default' and i + 1 < n and toks[i + 1].text == ':')):
            sec = case_section(src, i, src.match.get(stack[-1][4], n - 1))
            if sec:
                branches.append(sec)
        i += 1
    for kind, rec, _, _, _, _ in stack:
        if rec is not None and '_end' not in rec:
            rec['_end'] = len(src.raw)
            rec['end_line'] = src.line(len(src.raw))
    return {'types': types, 'methods': methods, 'branches': branches}


def case_section(src, i, close):
    """(start, end) offsets of the statements under the `case …:` / `default:` label at token i."""
    toks = src.toks
    k = i + 1
    while k < close and toks[k].text != ':':
        if toks[k].text in (';', '{', '}'):
            return None
        k = src.match.get(k, k) + 1 if toks[k].text in ('(', '[') else k + 1
    j = k + 1
    while j < close:
        t = toks[j]
        if t.kind == 'id' and (t.text == 'case' or (t.text == 'default' and j + 1 < close and toks[j + 1].text == ':')):
            break
        j = src.match.get(j, j) + 1 if t.kind == 'op' and t.text in ('(', '[', '{') else j + 1
    if k + 1 >= len(toks) or k + 1 >= j:
        return None
    return toks[k + 1].start, toks[min(j, len(toks) - 1)].start


def classify(src, a, i, paren, ctx, types, methods, branches):
    toks = src.toks
    if paren:
        return 'block', None
    a2 = skip_attributes(src, a, i)
    words = [t.text for t in toks[a2:i] if t.kind == 'id']
    k = next((k for k in range(a2, i) if toks[k].kind == 'id' and toks[k].text in TYPE_WORDS), None)
    first_paren = next((k for k in range(a2, i) if toks[k].text in ('(', '=') and toks[k].kind == 'op'), i)
    if k is not None and k < first_paren:  # `where T : class` after a method's ( … ) is a constraint, not a type
        kw = toks[k].text
        name = toks[k + 1].text if k + 1 < i and toks[k + 1].kind == 'id' else None
        base = None
        colon = next((c for c in range(k, i) if toks[c].text == ':'), None)
        if colon is not None and colon + 1 < i:
            base = src.text(colon + 1, next((c for c in range(colon + 1, i) if toks[c].text in (',', 'where')), i))
        rec = {'kind': kw, 'name': name, 'base': base, 'line': src.line(toks[k].start), '_start': toks[k].start}
        types.append(rec)
        return ('namespace' if kw == 'namespace' else 'type'), rec
    h = method_header(src, a, i, ctx[0], (ctx[1] or {}).get('name') if ctx[0] == 'type' else None)
    if h and ctx[0] in ('type', 'method', 'block'):
        oper = h[0] > a and toks[h[0] - 1].text == 'operator'
        rec = {'name': ('operator ' if oper else '') + toks[h[0]].text, 'line': src.line(toks[h[0]].start), '_start': toks[h[0]].start,
               'params': method_params(src, h[1])}
        methods.append(rec)
        return 'method', rec
    if ctx[0] == 'property' and words and words[-1] in ACCESSORS:
        k = max(k for k in range(a2, i) if toks[k].text == words[-1])
        rec = {'name': '%s.%s' % (ctx[1]['name'], words[-1]), 'line': src.line(toks[k].start),
               '_start': toks[k].start, 'params': []}
        methods.append(rec)
        return 'method', rec
    if ctx[0] == 'type':
        k = member_name(src, a, i, 'type')
        if k is not None:
            return 'property', {'name': toks[k].text}
    if words and words[0] in BRANCH and ctx[0] in ('method', 'block'):
        rec = {'branch': words[0]}
        branches.append(rec)
        rec['_start'] = toks[i].start
        return 'block', rec
    return 'block', None


def branch_spans(st):
    """(start, end) offsets of code that runs only on some paths: if/else/loop/switch/catch bodies."""
    out = []
    for b in st['branches']:
        if isinstance(b, tuple):
            out.append(b)
        elif '_end' in b:
            out.append((b['_start'], b['_end']))
    return out
