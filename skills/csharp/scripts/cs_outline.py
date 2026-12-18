"""Outline a WinForms screen with line numbers: facts only, no verdicts, no runtime claims.
python cs_outline.py <X.cs | X.Designer.cs>          outline (a code file also outlines its .Designer.cs)
python cs_outline.py --field <NAME> <file|folder>... where a column/field name is used

Designer: controls with type and parent, grid columns (FieldName, Caption, Visible), *Field* properties such as
binding fields, event wiring, and how many `this.` lines in InitializeComponent were not understood.
Code: methods with line ranges, stored-procedure calls with the parameters they send, resolved in source order
inside the calling method (inline, variable, parameter list or array, Add/Clear/reassignment), values that may be
null, the XML each parameter carries (builder, table, TableName set before the builder ran), TableName assignments,
*Xml* builder calls and reads of output parameters. Tokens come from cs_parse.py, not line patterns.
The ace MCP server serves these as `cs_outline` and `cs_field_usage`.
"""
import bisect
import json
import os
import re
import sys

sys.dont_write_bytecode = True
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from check_designer import Designer, read_text  # noqa: E402
import cs_parse as P  # noqa: E402

OBJECT_NAME = re.compile(r'^(?:\[?\w+\]?\.){0,2}\[?\w+\]?$')
SP_PREFIX = re.compile(r'^(?:\[?\w+\]?\.)?\[?(?:sp|usp|up|proc|p)_\w+\]?$', re.I)
SP_STRICT = re.compile(r'^(?:\[?\w+\]?\.)?\[?(?:sp|usp|up|proc)_\w+\]?$', re.I)
DB_WORDS = {'exec', 'execute', 'proc', 'procedure', 'sp', 'query', 'fill', 'select', 'save', 'run', 'call', 'scalar',
            'reader', 'nonquery', 'dataset', 'datatable', 'command', 'load', 'retrieve'}
ENUM_ARG = re.compile(r'^(?:[\w.]*\.)?(?:\w*DbType|ParameterDirection)\.\w+$')
DIRECTION = {'Output': 'output', 'InputOutput': 'inputoutput', 'ReturnValue': 'return'}
LIST_OPS = {'Add', 'AddWithValue', 'AddRange', 'Insert', 'Clear', 'Remove', 'RemoveAt', 'RemoveAll'}
ALIAS_OPS = {'Copy', 'GetChanges', 'Clone'}
# First/Last/Find hand out an element the caller may change, so they are not reads
READ_OPS = {'ToArray', 'ToList', 'Count', 'Any', 'All', 'Where', 'Select',
            'Contains', 'Exists', 'IndexOf', 'GetEnumerator', 'ToString', 'Equals',
            'GetHashCode', 'GetType', 'Copy', 'Clone', 'GetChanges', 'Select', 'Compute', 'AcceptChanges'}
ASSIGNING = ('assign', 'param', 'list', 'table', 'xml', 'alias')
EMPTY_TEXT = ('""', 'string.Empty', 'String.Empty', "''")


COMPOUND = {'+=', '-=', '*=', '/=', '%=', '&=', '|=', '^=', '<<=', '??='}
CONTROL_WORDS = P.NOT_NAME
DECL_NOT = (P.NOT_NAME - {'var'}) | {'params', 'null', 'true', 'false'}
# Parameter and table members that do not change which value or name is sent
HARMLESS_PROPS = {'DbType', 'SqlDbType', 'Size', 'Precision', 'Scale', 'IsNullable', 'SourceColumn', 'SourceVersion',
                  'TypeName', 'UdtTypeName', 'OracleDbType', 'MySqlDbType', 'NpgsqlDbType', 'Namespace', 'Prefix',
                  'Locale', 'CaseSensitive', 'PrimaryKey', 'DisplayExpression', 'MinimumCapacity', 'RemotingFormat'}

def words(name):
    return {w.lower() for w in re.findall(r'[A-Z]+(?![a-z])|[A-Z]?[a-z]+|\d+', name)}


def receiver(src, k):
    """('a.b.c', first token index) for the member chain ending at id token k; `this.` dropped."""
    toks = src.toks
    parts, j = [toks[k].text], k
    while j >= 2 and toks[j - 1].text in ('.', '?.') and toks[j - 2].kind == 'id':
        parts.insert(0, toks[j - 2].text)
        j -= 2
    if parts[0] == 'this' and len(parts) > 1:
        parts = parts[1:]
    return '.'.join(parts), j


def is_xml_name(name):
    return 'xml' in name.lower()


def region_kind(cond):
    """'dead' (never compiled), 'live' (always compiled) or 'maybe' for an #if/#elif/#else section."""
    c = re.sub(r'\s+', '', (cond or '').lower())
    if c in ('false', '0', 'not(true)', 'not(1)'):
        return 'dead'
    if c in ('true', '1', 'not(false)', 'not(0)'):
        return 'live'
    return 'maybe'


class Spans(object):
    """Which conditional spans enclose an offset: binary search over precomputed segments."""

    def __init__(self, spans):
        spans = [(a, b) for a, b in spans if a < b]
        evs = sorted([(a, 1, k) for k, (a, b) in enumerate(spans)] + [(b, 0, k) for k, (a, b) in enumerate(spans)])
        self.bounds, self.sets, active, i = [], [], set(), 0
        while i < len(evs):
            x = evs[i][0]
            while i < len(evs) and evs[i][0] == x:
                _, start, k = evs[i]
                if start:
                    active.add(k)
                else:
                    active.discard(k)
                i += 1
            self.bounds.append(x)
            self.sets.append(frozenset(active))

    def at(self, pos):
        k = bisect.bisect_right(self.bounds, pos) - 1
        return self.sets[k] if k >= 0 else frozenset()


class Code(object):
    """Events in source order and their resolution at a call position.

    A value is settled only when every use of its variable is one this class reads. Any other use (passed to a
    method, ref/out, aliased, changed through an indexer or a member it does not follow) becomes a `touched` event,
    and code inside a lambda or an #if section counts as running on some paths only; either makes the result unsure,
    so contract_diff reports a check instead of a verdict."""

    def __init__(self, src):
        self.src = src
        self.st = P.structure(src)
        self.meths = sorted(self.st['methods'], key=lambda m: m['_start'])
        self.types = sorted([t for t in self.st['types'] if t['kind'] != 'namespace' and '_end' in t],
                            key=lambda t: t['_start'])
        self.local_names = {m['name'] for m in self.meths}
        self.dead = [(a, b) for a, b, c in src.regions if region_kind(c) == 'dead']
        maybe = [(a, b) for a, b, c in src.regions if region_kind(c) == 'maybe']
        self.spans = Spans(P.branch_spans(self.st) + self.lambda_spans() + maybe)
        self.seg_starts, self.seg_owners = self.segments()
        self.headers = self.parameter_lists()
        self.events = {}
        self.builders = []
        self.explained = set()
        self.odd_table_names = []  # TableName set on an expression, not a variable (`ds.Tables[0].TableName =`)
        self.collect()
        self.account()
        self.setters = {e['method']['name'] for evs in self.events.values() for e in evs
                        if e['kind'] == 'table_name' and e['method'] is not None}

    def segments(self):
        """Sorted (offset, innermost method from there on) so method_at is a binary search."""
        points = sorted([(m['_start'], 1, n, m) for n, m in enumerate(self.meths)] +
                        [(m['_end'] + 1, 0, n, m) for n, m in enumerate(self.meths)], key=lambda x: x[:3])
        stack, starts, owners = [], [], []
        for pos, is_start, _, m in points:
            if is_start:
                stack.append(m)
            elif m in stack:
                stack.remove(m)
            starts.append(pos)
            owners.append(stack[-1] if stack else None)
        return starts, owners

    def method_at(self, pos):
        k = bisect.bisect_right(self.seg_starts, pos) - 1
        return self.seg_owners[k] if k >= 0 else None

    def type_at(self, pos):
        inside = [t for t in self.types if t['_start'] <= pos < t['_end']]
        return inside[-1] if inside else None

    def parameter_lists(self):
        """Sorted (start, end) of method parameter lists: `string key = null` there is a default, not code."""
        src, toks = self.src, self.src.toks
        starts = [t.start for t in toks]
        out = []
        for m in self.meths:
            i = bisect.bisect_left(starts, m['_start'])
            paren = src.call_paren(i) if i < len(toks) else None
            if paren is not None and paren in src.match:
                out.append((toks[paren].start, toks[src.match[paren]].end))
        return sorted(out)

    def in_header(self, pos):
        k = bisect.bisect_right(self.headers, (pos, float('inf'))) - 1
        return k >= 0 and self.headers[k][0] <= pos < self.headers[k][1]

    def in_dead(self, pos):
        return any(a <= pos < b for a, b in self.dead)

    def lambda_spans(self):
        """Bodies of lambdas and anonymous methods: they run when called, not where they are written."""
        src, toks = self.src, self.src.toks
        n, out, own = len(toks), [], set()
        starts = [t.start for t in toks]
        for m in self.st['methods']:
            if m.get('expression_bodied'):
                i = bisect.bisect_left(starts, m['_start'])
                while i < n and toks[i].text != '=>':
                    i += 1
                own.add(i)
        for i, t in enumerate(toks):
            body = None
            if t.text == '=>' and t.kind == 'op' and i not in own:
                body = i + 1
            elif t.text == 'delegate' and i + 1 < n:
                j = src.match.get(i + 1, i) + 1 if toks[i + 1].text == '(' else i + 1
                if j < n and toks[j].text == '{':
                    body = j
            if body is None or body >= n:
                continue
            if toks[body].text == '{':
                out.append((toks[body].start, toks[src.match.get(body, n - 1)].end))
            else:
                e = src.end_of(body)
                out.append((toks[body].start, toks[e].start if e < n else len(src.raw)))
        return out

    def conditional(self, pos, call_pos):
        """Code at pos runs only on some paths that reach call_pos (a branch, a lambda or an #if section that holds
        pos but not call_pos)."""
        return bool(self.spans.at(pos) - self.spans.at(call_pos))

    def add(self, kind, var, i, payload=None):
        pos = self.src.toks[i].start
        if self.in_dead(pos):
            return None
        self.events.setdefault(var, []).append({'kind': kind, 'var': var, 'pos': pos, 'line': self.src.line(pos),
                                                'method': self.method_at(pos), 'payload': payload})
        return None

    def touch(self, var, i, how, text, target=None):
        self.add('touched', var, i, {'how': how, 'text': text, 'target': target})

    # --- constructions -------------------------------------------------------------------------------------------
    def construction(self, i):
        """`new …` at token i → (kind, payload, end index) or None. Kinds: param, list, table."""
        src, toks = self.src, self.src.toks
        n = len(toks)
        if i >= n or toks[i].text != 'new':
            return None
        j, names = i + 1, []
        while j < n and (toks[j].kind == 'id' or toks[j].text in ('.', '::')):
            if toks[j].kind == 'id':
                names.append(toks[j].text)
            j += 1
        generic = ''
        if j < n and toks[j].text == '<':
            g0, depth = j, 0
            while j < n:
                depth += (toks[j].text == '<') - (toks[j].text == '>')
                j += 1
                if depth == 0:
                    break
            generic = src.text(g0 + 1, j - 1)
        tname = names[-1] if names else ''
        if j < n and toks[j].text == '[':  # array: new T[] { … } / new T[n] / new[] { … }
            close = src.match.get(j, n - 1)
            if close + 1 < n and toks[close + 1].text == '{':
                items = self.items(close + 1)
                if tname.endswith('Parameter') or (not tname and any(x[0] == 'param' for x in items[0])):
                    return 'list', items, src.match.get(close + 1, n - 1) + 1
                return None
            return ('list', ([], False), close + 1) if tname.endswith('Parameter') else None
        if tname == 'List' and 'Parameter' in generic:
            end, items, partial = j, [], False
            if j < n and toks[j].text == '(':
                partial = bool(src.args(j))  # copied from another collection
                end = src.match.get(j, n - 1) + 1
            if end < n and toks[end].text == '{':
                got, part2 = self.items(end)
                items, partial = got, partial or part2
                end = src.match.get(end, n - 1) + 1
            return 'list', (items, partial), end
        if j < n and toks[j].text == '(' and tname.endswith('Parameter'):
            return self.param(i, j)
        if j < n and toks[j].text == '(' and tname == 'DataTable':
            args = src.args(j)
            lit = toks[args[0][0]].value if args and args[0][1] - args[0][0] == 1 and toks[args[0][0]].kind == 'str' \
                else None
            return 'table', lit, src.match.get(j, n - 1) + 1
        return None

    def param(self, i, j):
        src, toks = self.src, self.src.toks
        n = len(toks)
        close = src.match.get(j, n - 1)
        args = src.args(j)
        name = None
        if args and args[0][1] - args[0][0] == 1 and toks[args[0][0]].kind == 'str':
            name = '@' + toks[args[0][0]].value.lstrip('@').upper()
        texts = [src.text(a, b) for a, b in args]
        end, init = close + 1, []
        if end < n and toks[end].text == '{':
            init = src.args(end)
            end = src.match.get(end, n - 1) + 1
        value = texts[1] if len(texts) >= 2 and not ENUM_ARG.match(texts[1]) else None
        value_tok = args[1] if len(args) >= 2 else None
        direction = 'input'
        for t in texts + [src.text(a, b) for a, b in init]:
            m = re.search(r'ParameterDirection\.(Output|InputOutput|ReturnValue)\b', t)
            if m:
                direction = DIRECTION[m.group(1)]
        for a, b in init:  # an object initializer runs after the constructor: its Value and name win
            if toks[a].text == 'Value' and a + 1 < b and toks[a + 1].text == '=':
                value, value_tok = src.text(a + 2, b), (a + 2, b)
            elif toks[a].text == 'ParameterName' and a + 1 < b and toks[a + 1].text == '=':
                lit = b - a == 3 and toks[a + 2].kind == 'str'
                name = '@' + toks[a + 2].value.lstrip('@').upper() if lit else None
                texts[:1] = [src.text(a + 2, b)]
        if value_tok and value_tok[1] - value_tok[0] == 1 and toks[value_tok[0]].kind == 'id':
            self.explained.add(value_tok[0])
        p = {'name': name, 'value': None if direction in ('output', 'return') else value, 'direction': direction,
             'line': src.line(toks[i].start), '_value_tok': value_tok, '_at': toks[i].start}
        if name is None:
            p['name_text'] = texts[0] if texts else ''
        return 'param', p, end

    def items(self, brace):
        """Items of an initializer `{ … }`: ([(kind, payload)], partial); a variable item is ('var', name)."""
        src, toks = self.src, self.src.toks
        out, partial = [], False
        for a, b in src.args(brace):
            c = self.construction(a)
            if c and c[0] == 'param' and c[2] == b:
                out.append(('param', c[1]))
            elif b - a == 1 and toks[a].kind == 'id':
                out.append(('var', toks[a].text))
                self.explained.add(a)
            else:
                partial = True
        return out, partial

    # --- events --------------------------------------------------------------------------------------------------
    def rhs(self, var, i, a, b):
        """Record what `var = toks[a:b]` assigns."""
        src, toks = self.src, self.src.toks
        while a < b and toks[a].text == '(' and src.match.get(a, b) + 1 < b and \
                all(t.kind == 'id' or t.text in ('.', '<', '>', '[', ']', ',') for t in toks[a + 1:src.match[a]]):
            a = src.match[a] + 1  # a cast
        if a >= b:
            return self.add('assign', var, i, {'null': False, 'text': ''})
        if b - a == 1 and toks[a].text == 'null':
            return self.add('assign', var, i, {'null': True})
        c = self.construction(a)
        if c and c[2] == b:
            return self.add(c[0], var, i, c[1])
        if toks[a].text == '{' and src.match.get(a) == b - 1:  # `T[] x = { … }` array initializer
            items = self.items(a)
            if any(kind == 'param' for kind, _ in items[0]):
                return self.add('list', var, i, items)
        call = self.call_at(a, b)
        if call:
            name, args, chain = call
            if is_xml_name(name):
                return self.add('xml', var, i, self.builder(name, args, a))
            if name in ALIAS_OPS and '.' in chain:
                return self.add('alias', var, i, chain.rsplit('.', 1)[0])
        if b - a == 1 and toks[a].kind == 'id':  # `t = dt`: both names hold one object from here on
            self.explained.add(a)
            self.touch(toks[a].text, a, 'alias', '%s aliased as %s (line %d)' % (toks[a].text, var,
                                                                              src.line(toks[a].start)), var)
            return self.add('assign', var, i, {'null': False, 'text': toks[a].text, 'from': toks[a].text})
        return self.add('assign', var, i, {'null': False, 'text': src.text(a, b)[:120]})

    def call_at(self, a, b):
        """(method name, '(' index, receiver chain) when toks[a:b] is exactly one call `x.y.M(…)` / `M<T>(…)`."""
        toks = self.src.toks
        k = a
        while k + 2 < b and toks[k].kind == 'id' and toks[k + 1].text in ('.', '?.'):
            k += 2
        if k < b and toks[k].kind == 'id':
            paren = self.src.call_paren(k)
            if paren is not None and paren < b and self.src.match.get(paren) == b - 1:
                return toks[k].text, paren, receiver(self.src, k)[0]
        return None

    def builder(self, name, paren, a):
        src, toks = self.src, self.src.toks
        args = src.args(paren)
        table = None
        if args:
            x, y = args[0]
            if y - x == 1 and toks[x].kind == 'id':
                table = toks[x].text
            elif y - x == 3 and toks[x].text == 'this' and toks[x + 1].text == '.':
                table = toks[x + 2].text
        text = src.text(paren + 1, src.match.get(paren, len(toks) - 1))
        states = [s for s in ('Added', 'Modified', 'Deleted', 'Unchanged') if 'DataRowState.' + s in text]
        name_arg = next((toks[x].value for x, y in args[1:] if y - x == 1 and toks[x].kind == 'str'), None)
        return {'call': name, 'table_var': table, 'states': states, 'args': text[:200], 'name_arg': name_arg,
                'line': src.line(toks[a].start), 'pos': toks[a].start}

    def var_token(self, j):
        """Token index of the variable at the start of a member chain that begins at j (`this.x` → x)."""
        toks = self.src.toks
        return j + 2 if toks[j].text == 'this' and j + 2 < len(toks) else j

    def literal_index(self, open_i):
        src, toks = self.src, self.src.toks
        if src.match.get(open_i) == open_i + 2 and toks[open_i + 1].kind == 'num' and \
                re.fullmatch(r'\d+', toks[open_i + 1].text):
            return int(toks[open_i + 1].text)
        return None

    def collect(self):
        src, toks = self.src, self.src.toks
        rmatch = {v: k for k, v in src.match.items()}
        for k, t in enumerate(toks):
            if t.kind == 'op' and t.text in COMPOUND and k > 0:
                if toks[k - 1].kind == 'id':
                    chain, j = receiver(src, k - 1)
                    if '.' not in chain:
                        self.explained.add(k - 1)
                        self.touch(chain, k - 1, 'compound', '%s %s … (line %d)' % (chain, t.text, src.line(t.start)))
                continue
            if t.kind == 'op' and t.text == '=' and k > 0:
                self.assignment(k, rmatch)
                continue
            if t.kind != 'id':
                continue
            paren = src.call_paren(k)
            if paren is None or t.text in CONTROL_WORDS:
                continue
            if is_xml_name(t.text) and not (k > 0 and toks[k - 1].text == 'new') and not self.in_dead(t.start):
                self.builders.append(self.builder(t.text, paren, k))
            if k >= 2 and toks[k - 1].text in ('.', '?.') and toks[k - 2].kind == 'id':
                obj, j = receiver(src, k - 2)
                if '.' not in obj:
                    if t.text in LIST_OPS:
                        self.explained.add(self.var_token(j))
                        self.list_op(t.text, obj, k, paren)
                    elif t.text in READ_OPS:
                        self.explained.add(self.var_token(j))
            args = src.args(paren)
            if args and args[0][1] - args[0][0] == 1 and toks[args[0][0]].kind == 'str' and \
                    OBJECT_NAME.match(toks[args[0][0]].value or '') and t.text not in self.local_names:
                for a, b in args[1:]:  # a database call only reads its arguments
                    if b - a == 1 and toks[a].kind == 'id':
                        self.explained.add(a)
                    elif b - a == 3 and toks[a].text == 'this' and toks[a + 1].text == '.':
                        self.explained.add(a + 2)
                    elif b - a == 5 and toks[a].kind == 'id' and toks[a + 1].text == '.' and \
                            toks[a + 2].text in ('ToArray', 'ToList'):
                        self.explained.add(a)

    def assignment(self, k, rmatch):
        src, toks = self.src, self.src.toks
        if self.in_header(toks[k].start):
            self.explained.add(k - 1)
            return None
        b = src.end_of(k + 1)
        lhs = toks[k - 1]
        if lhs.kind == 'id' and k >= 3 and toks[k - 2].text in ('.', '?.') and toks[k - 3].text in (']', ')'):
            return self.element_member(k, lhs.text, k - 3, rmatch, b)
        if lhs.kind == 'id':
            chain, j = receiver(src, k - 1)
            if '.' not in chain:
                self.explained.add(k - 1)
                return self.rhs(chain, k, k + 1, b)
            obj, member = chain.rsplit('.', 1)
            if '.' in obj:  # `frm.grid.TableName =`: a member of another object, not a table this method holds
                return None
            var_i = self.var_token(j)
            self.explained.add(var_i)
            if member == 'Value':
                if b - (k + 1) == 1 and toks[k + 1].kind == 'id':
                    self.explained.add(k + 1)
                return self.add('value', obj, k, {'text': src.text(k + 1, b), 'range': (k + 1, b)})
            if member == 'Direction':
                m = re.search(r'ParameterDirection\.(\w+)', src.text(k + 1, b))
                return self.add('direction', obj, k, DIRECTION.get(m.group(1), 'input') if m else None)
            if member == 'TableName':
                lit = toks[k + 1].value if b - k == 2 and toks[k + 1].kind == 'str' else None
                return self.add('table_name', obj, k, lit)
            if member not in HARMLESS_PROPS:
                self.touch(obj, var_i, 'member', '%s.%s set (line %d)' % (obj, member, src.line(toks[k].start)))
            return None
        if lhs.text == ']' and k - 1 in rmatch and rmatch[k - 1] > 0 and toks[rmatch[k - 1] - 1].kind == 'id':
            open_i = rmatch[k - 1]
            obj, j = receiver(src, open_i - 1)
            if '.' in obj:
                return None
            self.explained.add(self.var_token(j))
            idx = self.literal_index(open_i)
            c = self.construction(k + 1)
            if c and c[0] == 'param' and c[2] == b:
                return self.add('slot', obj, k, (idx, ('param', c[1])))
            if b - (k + 1) == 1 and toks[k + 1].kind == 'id':
                self.explained.add(k + 1)
                return self.add('slot', obj, k, (idx, ('var', toks[k + 1].text)))
            return self.add('slot', obj, k, (idx, None))
        return None

    def element_member(self, k, member, close_i, rmatch, b):
        """`x[i].Value = …`, and assignments to a member of an element or an expression."""
        src, toks = self.src, self.src.toks
        line = src.line(toks[k].start)
        if toks[close_i].text == ']' and close_i in rmatch and rmatch[close_i] > 0 and \
                toks[rmatch[close_i] - 1].kind == 'id':
            open_i = rmatch[close_i]
            obj, j = receiver(src, open_i - 1)
            if '.' not in obj:
                var_i = self.var_token(j)
                self.explained.add(var_i)
                if member == 'Value':
                    return self.add('slot_value', obj, k, (self.literal_index(open_i),
                                                           {'text': src.text(k + 1, b), 'range': (k + 1, b)}))
                if member not in HARMLESS_PROPS and member != 'TableName':
                    return self.touch(obj, var_i, 'member', '%s[…].%s set (line %d)' % (obj, member, line))
        if toks[close_i].text == ')' and close_i in rmatch and member not in HARMLESS_PROPS:
            c = rmatch[close_i] - 1  # `x.Find(…).Value =`, `x.First().TableName =`: a member of what x hands out
            if c >= 0 and toks[c].text == '>':
                while c > 0 and toks[c].text != '<':
                    c -= 1
                c -= 1
            if c >= 2 and toks[c].kind == 'id' and toks[c - 1].text in ('.', '?.') and toks[c - 2].kind == 'id':
                obj, j = receiver(src, c - 2)
                if '.' not in obj:
                    self.touch(obj, self.var_token(j), 'member', '%s.%s(…).%s set (line %d)'
                               % (obj, toks[c].text, member, line))
        if member == 'TableName':
            self.odd_table_names.append({'pos': toks[k].start, 'line': line, 'target': src.text(close_i, close_i + 1)})
        return None

    def list_op(self, op, obj, k, paren):
        src, toks = self.src, self.src.toks
        n = len(toks)
        args = src.args(paren)
        close = src.match.get(paren, n - 1)
        if op == 'Clear':
            return self.add('reset', obj, k)
        if op in ('Remove', 'RemoveAt', 'RemoveAll'):
            return self.add('removed', obj, k, '%s.%s(…) (line %d)' % (obj, op, src.line(toks[k].start)))
        if op == 'Insert':
            args = args[1:]
        if op == 'AddRange':
            if len(args) == 1:
                c = self.construction(args[0][0])
                if c and c[0] == 'list' and c[2] == args[0][1]:
                    items, partial = c[1]
                    for kind, payload in items:
                        self.add('add' if kind == 'param' else 'add_var', obj, k, payload)
                    if partial:
                        self.add('add_unknown', obj, k)
                    return None
            return self.add('add_unknown', obj, k)
        if len(args) == 1:
            a, b = args[0]
            c = self.construction(a)
            if c and c[0] == 'param' and c[2] == b:
                return self.add('add', obj, k, c[1])
            if b - a == 1 and toks[a].kind == 'id':
                self.explained.add(a)
                return self.add('add_var', obj, k, toks[a].text)
            return self.add('add_unknown', obj, k)
        if len(args) >= 2 and args[0][1] - args[0][0] == 1 and toks[args[0][0]].kind == 'str':
            value, vt = (src.text(*args[1]), args[1]) if op == 'AddWithValue' else (None, None)
            if close + 3 < n and toks[close + 1].text == '.' and toks[close + 2].text == 'Value' and \
                    toks[close + 3].text == '=':
                e = src.end_of(close + 4)
                value, vt = src.text(close + 4, e), (close + 4, e)
            if vt and vt[1] - vt[0] == 1 and toks[vt[0]].kind == 'id':
                self.explained.add(vt[0])
            return self.add('add', obj, k, {'name': '@' + toks[args[0][0]].value.lstrip('@').upper(), 'value': value,
                                            'direction': 'input', 'line': src.line(toks[k].start),
                                            '_value_tok': vt, '_at': toks[k].start})
        return self.add('add_unknown', obj, k)

    def account(self):
        """Every other use of a tracked variable becomes a `touched` event: what a method, an alias, a loop or an
        expression does with the object is not followed."""
        src, toks = self.src, self.src.toks
        n = len(toks)
        names = set(self.events)
        parent, stack = [None] * n, []  # innermost open bracket of each token
        for k, t in enumerate(toks):
            if t.kind == 'op' and t.text in ')]}' and stack:
                stack.pop()
            parent[k] = stack[-1] if stack else None
            if t.kind == 'op' and t.text in '([{':
                stack.append(k)
        for k, t in enumerate(toks):
            if t.kind != 'id' or k in self.explained or t.text not in names or self.in_dead(t.start):
                continue
            prev = toks[k - 1].text if k else ''
            if prev in ('.', '?.'):
                if not (k >= 2 and toks[k - 2].text == 'this' and (k < 3 or toks[k - 3].text not in ('.', '?.'))):
                    continue  # a member name, not the variable
                prev = toks[k - 3].text if k >= 3 else ''
            how = self.use(k, prev, parent)
            if how:
                self.touch(t.text, k, how[0], '%s %s (line %d)' % (t.text, how[1], src.line(t.start)), how[2])

    def use(self, k, prev, parent):
        """(how, words, target) for a use of the variable at token k that is not a plain read, else None."""
        src, toks = self.src, self.src.toks
        n = len(toks)
        nxt = toks[k + 1].text if k + 1 < n else ''
        if nxt in ('.', '?.'):
            j = k
            while j + 2 < n and toks[j + 1].text in ('.', '?.') and toks[j + 2].kind == 'id':
                j += 2
            after = toks[j + 1].text if j + 1 < n else ''
            if j == k + 2 and src.call_paren(j) is not None and toks[j].text not in READ_OPS:
                return 'call', 'has .%s(…) called' % toks[j].text, toks[j].text
            if j == k + 2 and (after == '=' or after in COMPOUND):
                return 'member', 'has .%s set' % toks[j].text, None
            return None
        if nxt == '[':
            close = src.match.get(k + 1, n - 1)
            after = toks[close + 1].text if close + 1 < n else ''
            if after in ('.', '?.'):
                j = close + 1
                while j + 2 < n and toks[j].text in ('.', '?.') and toks[j + 1].kind == 'id':
                    j += 2
                changes = j < n and (toks[j].text == '=' or toks[j].text in COMPOUND)
                return ('index', 'has an element changed', None) if changes else None
            if after in ('==', '!='):
                return None
            return 'index', 'hands out an element', None
        if prev in ('ref', 'out'):
            return 'ref', 'is passed by %s' % prev, None
        o = parent[k]
        if prev == 'in' and o is not None and o > 0 and toks[o - 1].text == 'foreach':
            return 'loop', 'is iterated by foreach', None
        if nxt in ('==', '!=', 'is', '=>') or prev in ('==', '!=', 'return', 'nameof', 'typeof'):
            return None
        if nxt in (';', ',', ')', '=', 'in') and ((toks[k - 1].kind == 'id' and toks[k - 1].text not in DECL_NOT) or
                                                  prev in ('>', ']', '?')):
            return None  # a declaration (`DbParameter p;`, a method parameter, a foreach variable)
        if prev == '=' and k >= 2 and toks[k - 2].kind == 'id' and nxt in (';', ')', ','):
            return 'alias', 'is aliased as %s' % toks[k - 2].text, toks[k - 2].text
        if o is not None and toks[o].text == '(' and o > 0 and (toks[o - 1].kind == 'id' or toks[o - 1].text == '>'):
            callee = toks[o - 1].text
            if callee == '>':
                g = o - 1
                while g > 0 and toks[g].text != '<':
                    g -= 1
                callee = toks[g - 1].text if g > 0 else ''
            if callee in CONTROL_WORDS:
                return None
            return 'arg', 'is passed to %s(…)' % callee, callee
        return 'use', 'is used in an expression', None

    # --- resolution ----------------------------------------------------------------------------------------------
    def before(self, var, pos, meth):
        """(events of var that ran before pos, scope): inside the calling method, else the field initializers of the
        same type."""
        evs = self.events.get(var, [])
        inside = [e for e in evs if meth is not None and e['method'] is meth and e['pos'] < pos]
        if inside:
            return inside, 'method'
        typ = self.type_at(pos)
        fields = [e for e in evs if e['method'] is None and self.type_at(e['pos']) is typ]
        if fields:
            return fields, 'class'
        return [], 'elsewhere' if evs else None

    def apply(self, p, e, pos):
        """Apply a member event of the parameter variable (value, direction, touched) to the dict p."""
        k, cond = e['kind'], self.conditional(e['pos'], pos)
        if k == 'value':
            if cond:
                p['value_varies'] = True
                p.setdefault('alternatives', []).append(e['payload']['text'])
            else:
                p['value'], p['value_line'] = e['payload']['text'], e['line']
                p['_value_tok'], p['_at'] = e['payload']['range'], e['pos']
                p.pop('alternatives', None)
                p.pop('value_varies', None)
        elif k == 'direction' and e['payload']:
            if cond and e['payload'] != p['direction']:
                p['direction_varies'] = True
            else:
                p['direction'] = e['payload']
        elif k == 'touched':
            p['_unsure'] = e['payload']['text']

    def resolve_param(self, var, pos, meth):
        """The parameter object var holds at pos. Changes made only on some paths keep the main value and are listed
        as alternatives (value_varies), so no verdict rests on one path."""
        evs, scope = self.before(var, pos, meth)
        p = None
        for e in evs:
            k, cond = e['kind'], self.conditional(e['pos'], pos)
            if k == 'param':
                old, p = p, dict(e['payload'])
                if cond:
                    p['value_varies'] = True
                    if old is not None:
                        p['alternatives'] = [old.get('value')]
                        if old.get('name') != p.get('name') or old.get('direction') != p.get('direction'):
                            p['_replaced'] = '%s holds another parameter object on some paths (line %d)' % (
                                var, e['line'])
                            p['_unsure'] = p['_replaced']
            elif k in ASSIGNING:
                if not cond:
                    p = None
                elif p is not None:
                    p['value_varies'] = True
            elif p is not None:
                self.apply(p, e, pos)
        if p is not None and scope == 'class' and any(e['method'] is not None and e['method'] is not meth
                                                      for e in self.events.get(var, [])):
            p['_unsure'] = '%s is a field also changed in another method' % var
        return p

    def follow(self, var, p, start, pos, meth):
        """p as changed through var after it was put in a list at start, until pos (`ps.Add(p); p.Value = 1`)."""
        for e in self.events.get(var, []):
            if e['method'] is not meth or not start < e['pos'] < pos:
                continue
            if e['kind'] in ASSIGNING:  # var names another object from here on; the list keeps the first one
                if self.conditional(e['pos'], pos):
                    p['_unsure'] = '%s is reassigned on some paths (line %d); later changes may still reach the ' \
                                   'listed object' % (var, e['line'])
                break
            self.apply(p, e, pos)
        return p

    def item_of(self, kind, payload, at, at_meth, pos, meth):
        if kind == 'param':
            return dict(payload)
        p = self.resolve_param(payload, at, at_meth)
        return self.follow(payload, dict(p), at, pos, meth) if p else None

    def resolve_list(self, var, pos, meth):
        """(params, partial, found) of a parameter list or array as it stands at pos. partial is False, True or the
        reason the list may hold more or other items than the tool read; items added or cleared on some paths only
        are conditional."""
        every = self.events.get(var, [])
        typ = self.type_at(pos)
        fields = [e for e in every if e['method'] is None and self.type_at(e['pos']) is typ]
        inside = [e for e in every if meth is not None and e['method'] is meth and e['pos'] < pos]
        evs = sorted(fields + inside, key=lambda e: (e['method'] is not None, e['pos']))  # initializers run first
        elsewhere = any(e['method'] is not None and e['method'] is not meth for e in every)
        items, partial, found, origin = [], False, False, False

        def maybe(xs):
            return [dict(x, conditional=True) if x else x for x in xs]
        for e in evs:
            k, cond = e['kind'], self.conditional(e['pos'], pos)
            if k == 'list':
                found = True
                got, part = e['payload']
                new = []
                for kind, payload in got:
                    p = self.item_of(kind, payload, e['pos'], e['method'], pos, meth)
                    if p:
                        new.append(dict(p, conditional=cond))
                    else:
                        part = True
                items = maybe(items) + new if cond else new
                partial = (partial or part) if cond else part
                origin = origin or not cond
            elif k == 'reset':
                items, found = (maybe(items) if cond else []), True
                origin = origin or not cond
            elif k in ('add', 'add_var'):
                found = True
                p = self.item_of('param' if k == 'add' else 'var', e['payload'], e['pos'], e['method'], pos, meth)
                if p:
                    items.append(dict(p, line=p.get('line') if k == 'add' else e['line'], conditional=cond))
                else:
                    partial = partial or True
            elif k == 'slot':
                found = True
                idx, item = e['payload']
                p = self.item_of(item[0], item[1], e['pos'], e['method'], pos, meth) if item else None
                if idx is None or cond or p is None:
                    partial = '%s[…] set at line %d; read it' % (var, e['line'])
                    continue
                while len(items) < idx:
                    items.append(None)
                if idx < len(items):
                    items[idx] = dict(p, conditional=False)
                else:
                    items.append(dict(p, conditional=False))
            elif k == 'slot_value':
                idx, val = e['payload']
                if idx is None or idx >= len(items) or items[idx] is None:
                    partial = '%s[…].Value set at line %d; read it' % (var, e['line'])
                else:
                    self.apply(items[idx], dict(e, kind='value', payload=val), pos)
            elif k == 'add_unknown':
                partial = partial or True
            elif k == 'removed':
                partial = '%s may remove items; read it' % e['payload']
            elif k == 'touched':
                partial = '%s, which may change it; read it' % e['payload']['text']
            elif k in ASSIGNING:
                found = True
                what = e['payload'].get('text') if isinstance(e['payload'], dict) else None
                partial = 'assigned from %s (line %d); read it' % (what or 'a %s value' % k, e['line'])
                items = maybe(items) if cond else []
                origin = True
        if fields and elsewhere and not partial:
            partial = '%s is a field also changed in another method; read it' % var
        if any(x is None for x in items):
            partial = partial or 'an array slot is never set where this tool can see it'
            items = [x for x in items if x]
        if found and not origin and not partial:
            partial = 'the list is created outside this method (a parameter or another method); read it'
        return items, partial, found

    def null_state(self, var, at, meth):
        """(line, certain): where var may still hold null at `at` (declared/assigned null, a `= null` method argument);
        certain when an unconditional `= null` ran last and nothing else could change the variable."""
        if meth is None:
            return None, False
        state, certain = (meth['line'], False) if (var, True) in meth.get('params', []) else (None, False)
        evs, scope = self.before(var, at, meth)
        for e in evs if scope == 'method' else []:
            k = e['kind']
            if k == 'touched':
                if e['payload']['how'] in ('ref', 'compound'):
                    certain = False
                continue
            if k not in ASSIGNING:
                continue
            cond = self.conditional(e['pos'], at)
            if k == 'assign' and e['payload'].get('null'):
                state, certain = e['line'], not cond
            elif not cond:
                state, certain = None, False
            else:
                certain = False
        return state, bool(certain and state is not None)

    def resolve_table(self, var, pos, meth, depth=0):
        """TableName of table variable var as it stands at pos: (name, line, scope, candidates, unsure).

        scope is where the deciding assignment was found (the copied table's own scope for Copy/GetChanges);
        unsure is None or why another assignment could change the name (some paths only, ref/out, an alias whose
        TableName is set, a method of this file that sets a TableName, a TableName set on an expression)."""
        evs, scope = self.before(var, pos, meth)
        name, line, sc, why, cands = None, None, scope, None, []
        for e in evs:
            cond = self.conditional(e['pos'], pos)
            k = e['kind']
            if k in ('table_name', 'table'):
                if cond:
                    why = why or 'TableName set on some paths only (line %d)' % e['line']
                    name, line = (e['payload'], e['line']) if name is None else (name, line)
                else:
                    name, line, sc, why = e['payload'], e['line'], scope, None
            elif k == 'alias' and depth < 3:
                n2, l2, s2, c2, w2 = self.resolve_table(e['payload'], e['pos'], e['method'], depth + 1)
                if cond:
                    why = why or 'copied on some paths only (line %d)' % e['line']
                else:
                    name, line, sc, cands, why = n2, l2, s2, c2, w2
            elif k == 'touched':
                pl = e['payload']
                if pl['how'] == 'ref' or (pl['how'] == 'alias' and any(
                        x['kind'] == 'table_name' for x in self.events.get(pl['target'] or '', []))) or \
                        (pl['how'] in ('arg', 'call') and pl['target'] in self.setters):
                    why = pl['text']
            elif k in ASSIGNING:
                if cond:
                    why = why or 'reassigned on some paths only (line %d)' % e['line']
                else:
                    name, line, sc, why = None, None, scope, None
        typ = self.type_at(pos)
        odd = [o for o in self.odd_table_names if self.type_at(o['pos']) is typ]
        if odd and name is not None and not why:
            why = 'a TableName is also set on %s (line %d); it may be this table' % (odd[0]['target'], odd[0]['line'])
        if name is not None:
            return name, line, sc, cands, why
        cands = cands or [{'name': e['payload'], 'line': e['line'],
                           'in_method': e['method']['name'] if e['method'] else None}
                          for e in self.events.get(var, []) if e['kind'] in ('table_name', 'table') and e['payload']]
        return None, None, 'elsewhere' if cands else None, cands, why

    def xml_var(self, var, at, meth, depth=0):
        """(builder a string variable holds at `at`, why that is unsure, candidates).

        why: assigned on some paths, ref/out, +=. candidates: what the variable may hold when assignments on some paths
        follow the last unconditional one (`xml = ""; if (a) xml = Build(t1); else xml = Build(t2);`): builder dicts,
        'empty' (an empty string or null, which sends no rows) or 'unknown'."""
        b_info, why, cands = None, None, []

        def value(e):
            if e['kind'] == 'xml':
                return e['payload'], None
            p = e['payload'] if isinstance(e['payload'], dict) else {}
            if e['kind'] == 'assign' and p.get('from') and depth < 3:
                got, w, _ = self.xml_var(p['from'], e['pos'], e['method'], depth + 1)
                return got, w
            if e['kind'] == 'assign' and (p.get('null') or p.get('text') in EMPTY_TEXT):
                return 'empty', None
            return None, None
        for e in self.before(var, at, meth)[0]:
            k, cond = e['kind'], self.conditional(e['pos'], at)
            if k == 'touched':
                if e['payload']['how'] in ('ref', 'compound'):
                    why, cands = e['payload']['text'], cands + ['unknown']
                continue
            if k not in ASSIGNING:
                continue
            got, w = value(e)
            if cond:
                why = 'the XML variable is assigned on some paths only (line %d)' % e['line']
                cands.append(got if got and not w else 'unknown')
                continue
            b_info, why = (got if got != 'empty' else None), w
            cands = [got if got and not w else 'unknown']
        return b_info, why, cands

    def xml_of(self, value_range, at, meth):
        """Builder and table behind a parameter value (inline builder call or a variable assigned from one)."""
        toks = self.src.toks
        a, b = value_range
        call = self.call_at(a, b)
        why = None
        if call and is_xml_name(call[0]):
            b_info = self.builder(call[0], call[1], a)
        elif b - a == 1 and toks[a].kind == 'id':
            b_info, why, cands = self.xml_var(toks[a].text, at, meth)
            built = [c for c in cands if isinstance(c, dict)]
            if b_info is None and built:  # built on several paths: each candidate, and what else it may hold
                out = self.xml_out(built[0], why)
                out['alternatives'] = [self.xml_out(c) for c in built]
                out['other_values'] = sorted({c for c in cands if not isinstance(c, dict)})
                return out
        else:
            b_info = None
        return self.xml_out(b_info, why)

    def xml_out(self, b_info, why=None):
        if not b_info:
            return None
        out = {'builder': b_info['call'], 'builder_line': b_info['line'], 'table_var': b_info['table_var'],
               'states': b_info['states']}
        if why:
            out['xml_unsure'] = why
        if b_info.get('name_arg'):
            out['element_name_arg'] = b_info['name_arg']
        if b_info['table_var']:
            name, line, scope, cands, tw = self.resolve_table(b_info['table_var'], b_info['pos'],
                                                              self.method_at(b_info['pos']))
            out.update({'table_name': name, 'table_name_line': line, 'table_name_scope': scope})
            if tw:
                out['table_name_unsure'] = tw
            if cands:
                out['table_name_elsewhere'] = cands
        return out

    def arg_params(self, a, b, pos, meth):
        """Parameters one call argument sends: (params, unresolved reason or None)."""
        toks = self.src.toks
        c = self.construction(a)
        if c and c[2] == b:
            if c[0] == 'param':
                return [self.finish(c[1], pos, meth, False)], None
            if c[0] == 'list':
                items, partial = c[1]
                out = []
                for kind, payload in items:
                    p = self.item_of(kind, payload, pos, meth, pos, meth)
                    if p:
                        out.append(self.finish(p, pos, meth, False))
                    else:
                        partial = True
                return out, 'an item of the array was not read' if partial else None
            return [], 'not a parameter'
        var = None
        if b - a == 1 and toks[a].kind == 'id':
            var = toks[a].text
        elif b - a == 3 and toks[a].text == 'this' and toks[a + 1].text == '.':
            var = toks[a + 2].text
        elif b - a == 5 and toks[a].kind == 'id' and toks[a + 1].text == '.' and \
                toks[a + 2].text in ('ToArray', 'ToList') and toks[a + 3].text == '(':
            var = toks[a].text
        if var:
            p = self.resolve_param(var, pos, meth)
            if p:
                return [self.finish(p, pos, meth, False)], p.get('_replaced')
            items, partial, found = self.resolve_list(var, pos, meth)
            if found:
                why = partial if isinstance(partial, str) else \
                    'the list is also changed where this tool cannot follow' if partial else None
                return [self.finish(x, pos, meth, x.get('conditional')) for x in items], why
        return [], 'not traced'

    def finish(self, p, pos, meth, conditional):
        """Public view of a parameter: value null-ness and the XML it carries, judged where the value was taken."""
        at = p.get('_at', pos)
        at_meth = self.method_at(at) or meth
        q = {k: v for k, v in p.items() if not k.startswith('_') and k != 'conditional'}
        if conditional:
            q['conditional'] = True
        if p.get('_unsure'):
            q['unsure'] = p['_unsure']
        v = (q.get('value') or '').strip()
        if q['direction'] in ('input', 'inputoutput') and q.get('value') is not None:
            values = [v] + [(x or '').strip() for x in q.get('alternatives', [])]
            if all(x == 'null' for x in values):
                q['null'] = 'explicit'
            elif 'null' in values:
                q['null'] = 'may_be_null'
                q['null_line'] = q.get('line')
            elif re.fullmatch(r'(?:this\.)?\w+', v):
                line, certain = self.null_state(v.split('.')[-1], at, at_meth)
                if line:
                    q['null'] = 'explicit' if certain and not q.get('value_varies') else 'may_be_null'
                    q['null_line'] = line
        if q['direction'] in ('input', 'inputoutput'):
            vt = p.get('_value_tok')
            x = self.xml_of(vt, at, at_meth) if vt is not None else None
            if x:
                q['xml'] = x
        return q


def outline_code(path):
    raw = read_text(path)
    src = P.Source(raw)
    code = Code(src)
    toks = src.toks
    n = len(toks)
    res = {'file': os.path.abspath(path), 'lines': src.raw.count('\n') + 1}
    cls = next((t for t in code.st['types'] if t['kind'] != 'namespace'), None)
    res['class'], res['base'] = (cls['name'], cls['base']) if cls else (None, None)
    res['methods'] = [{'name': m['name'], 'line': m['line'], 'end_line': m['end_line']} for m in code.meths]
    calls, used, dead = [], set(), []
    for k, t in enumerate(toks):
        if t.kind != 'id' or t.text in CONTROL_WORDS or (k > 0 and toks[k - 1].text == 'new' and
                                                         not t.text.endswith('Command')):
            continue
        paren = src.call_paren(k)
        if paren is None:
            continue
        args = src.args(paren)
        if not args or args[0][1] - args[0][0] != 1 or toks[args[0][0]].kind != 'str':
            continue
        lit = toks[args[0][0]].value
        if not OBJECT_NAME.match(lit):
            continue
        pos = t.start
        meth = code.method_at(pos)
        params, unresolved = [], []
        for a, b in args[1:]:
            got, why = code.arg_params(a, b, pos, meth)
            params += got
            if why:
                unresolved.append({'text': src.text(a, b)[:120], 'line': src.line(toks[a].start), 'issue': why})
        by_name = bool(words(t.text) & DB_WORDS)
        by_params = bool(params)
        if not ((SP_PREFIX.match(lit) and (by_name or by_params)) or (by_name and by_params)):
            continue
        used.add(toks[args[0][0]].start)
        region = next((r for r in src.regions if r[0] <= pos < r[1]), None)
        if region and region_kind(region[2]) == 'dead':
            dead.append({'line': src.line(pos), 'text': lit, 'context': 'call inside #if %s (never compiled)' % region[2]})
            continue
        if t.text in code.local_names:
            unresolved.append({'text': t.text, 'line': src.line(pos),
                               'issue': 'the call goes through %s defined in this file; what it sends to the '
                                        'database is decided there, read it' % t.text})
        calls.append({'line': src.line(pos), 'call': t.text, 'receiver': receiver(src, k)[0].rsplit('.', 1)[0]
                      if '.' in receiver(src, k)[0] else None, 'sp': lit.replace('[', '').replace(']', ''),
                      'in_method': meth['name'] if meth else None, 'identified_by': 'method name' if by_name else
                      'parameter arguments', 'params': params, 'unresolved_args': unresolved})
        if region and region_kind(region[2]) == 'maybe':
            calls[-1]['preprocessor'] = region[2]
    res['sp_calls'] = calls
    others = []
    for k, t in enumerate(toks):
        if t.kind == 'str' and t.start not in used and SP_STRICT.match(t.value or ''):
            ctx = 'string'
            if k >= 2 and toks[k - 1].text == '(' and toks[k - 2].kind == 'id':
                ctx = 'first argument of %s' % receiver(src, k - 2)[0]
            elif k >= 2 and toks[k - 1].text == '=' and toks[k - 2].kind == 'id':
                ctx = 'assigned to %s' % receiver(src, k - 2)[0]
            others.append({'line': src.line(t.start), 'text': t.value, 'context': ctx})
    res['other_sp_names'] = sorted(others + dead, key=lambda x: x['line'])
    res['table_names'] = [{'line': e['line'], 'target': e['var'], 'name': e['payload'],
                           'how': 'TableName =' if e['kind'] == 'table_name' else 'new DataTable(…)',
                           'in_method': e['method']['name'] if e['method'] else None}
                          for evs in code.events.values() for e in evs if e['kind'] in ('table_name', 'table')]
    res['table_names'].sort(key=lambda x: x['line'])
    res['xml_builders'] = [{'line': b['line'], 'call': b['call'], 'table_var': b['table_var'], 'states': b['states'],
                            'args': b['args']} for b in code.builders]
    reads = []
    for k, t in enumerate(toks):
        if t.text == 'Value' and k >= 2 and toks[k - 1].text in ('.', '?.') and toks[k - 2].kind == 'id' and \
                not (k + 1 < n and toks[k + 1].text == '='):
            var = receiver(src, k - 2)[0]
            p = code.resolve_param(var, t.start, code.method_at(t.start))
            if p and p['direction'] in ('output', 'inputoutput', 'return'):
                reads.append({'line': src.line(t.start), 'variable': var, 'param': p['name']})
    res['output_reads'] = reads
    return res


def outline_designer(path):
    raw = read_text(path).replace('\r\n', '\n')
    d = Designer(raw)
    res = {'file': os.path.abspath(path), 'lines': raw.count('\n') + 1}
    res['controls'] = [{'name': n, 'type': t, 'parent': d.parent.get(n), 'line': ln}
                       for n, (t, ln) in sorted(d.types.items(), key=lambda x: x[1][1])]
    grids = []
    for grid, view in d.main.items():
        cols = []
        for c, ln in d.cols.get(view, []):
            def pv(k):
                return (d.prop(c, k)[0] or '').strip('"') or None
            field_line = d.prop(c, 'FieldName')[1]
            cols.append({'name': c, 'field': pv('FieldName'), 'caption': pv('Caption'), 'visible': pv('Visible'),
                         'line': field_line or d.line(c) or ln})
        grids.append({'grid': grid, 'view': view, 'columns': cols})
    res['grids'] = grids
    res['field_properties'] = [{'control': n, 'property': k, 'value': v.strip('"'), 'line': ln}
                               for n, props in d.props.items() for k, (v, ln) in props.items()
                               if re.search(r'Field', k) and k != 'FieldName']
    res['events'] = [{'target': t, 'line': ln} for t, ln in d.events]
    known = {ln for _, ln in d.types.values()} | {ln for _, ln in d.events} | set(d.parent_line.values())
    known |= {ln for props in d.props.values() for _, ln in props.values()}
    known |= {ln for cols in d.cols.values() for _, ln in cols}
    lines = raw.split('\n')
    start = next((i for i, l in enumerate(lines) if 'void InitializeComponent' in l), 0)
    form, collections, i = [], {}, start
    while i < len(lines):  # collection AddRange blocks (buttons, summaries, tab pages …): membership, not settings
        m = re.match(r'\s*this\.(?:([\w.]+)\.)?(\w+)\.(?:AddRange|Add)\(', lines[i])
        if m:
            j = i
            while j < len(lines) and '});' not in lines[j] and not lines[j].rstrip().endswith(');'):
                j += 1
            key = m.group(2)
            collections[key] = collections.get(key, 0) + 1
            known |= set(range(i + 1, j + 2))
            i = j + 1
            continue
        m = re.match(r'\s*this\.(\w+)\s*=\s*(.*?);\s*$', lines[i])
        if m and m.group(1) not in d.types:
            form.append({'property': m.group(1), 'value': m.group(2), 'line': i + 1})
            known.add(i + 1)
        i += 1
    res['form_properties'] = form
    res['collections'] = collections
    layout = re.compile(r'\s*this\.(?:[\w.]+\.)?(?:BeginInit|EndInit|SuspendLayout|ResumeLayout|PerformLayout|'
                        r'SetChildIndex|BeginUpdate|EndUpdate)\(')
    missed = [i + 1 for i in range(start, len(lines)) if lines[i].strip().startswith('this.') and i + 1 not in known
              and not layout.match(lines[i])]
    res['not_understood'] = {'count': len(missed), 'lines': missed[:20]}
    return res


def outline(path):
    if path.lower().endswith('.designer.cs'):
        return {'designer': outline_designer(path)}
    res = {'code': outline_code(path)}
    des = path[:-3] + '.Designer.cs'
    if os.path.isfile(des):
        res['designer'] = outline_designer(des)
    return res


def cs_files(paths):
    for p in paths:
        if os.path.isdir(p):
            for dp, dns, fns in os.walk(p):
                dns[:] = sorted(x for x in dns if x not in ('bin', 'obj', '.git', '.vs', 'packages'))
                for fn in sorted(fns):
                    if fn.lower().endswith('.cs'):
                        yield os.path.join(dp, fn)
        elif os.path.isfile(p):
            yield p


def field_usage(field, paths, max_results=300):
    """Lines naming field `field` as a string literal (comments ignored): exact case, other casings flagged."""
    if isinstance(paths, str):
        paths = [paths]
    if not isinstance(field, str) or not field:
        raise ValueError('field must be a non-empty string')
    max_results = max(1, int(max_results))
    out, total, truncated = [], 0, False
    for f in cs_files(paths):
        try:
            src = P.Source(read_text(f))
        except (OSError, ValueError):
            continue
        lines = src.raw.split('\n')
        hits = []
        for t in src.toks:
            if t.kind != 'str' or (t.value or '').upper() != field.upper():
                continue
            if total + len(hits) >= max_results:
                truncated = True
                break
            ln = src.line(t.start)
            line = lines[ln - 1]
            col = t.start - (src.newlines[ln - 2] + 1 if ln > 1 else 0)
            kind = ('grid column FieldName' if re.search(r'\.FieldName\s*=\s*$', line[:col]) else
                    'field property' if re.search(r'\.\w*Field\w*\s*=\s*$', line[:col]) else
                    'row/column indexer' if re.search(r'\[\s*$', line[:col]) else 'string')
            hits.append({'line': ln, 'kind': kind, 'exact_case': t.value == field, 'text': line.strip()[:160]})
        if hits:
            total += len(hits)
            out.append({'file': os.path.abspath(f), 'hits': hits})
        if truncated:
            break
    res = {'field': field, 'files': out, 'hits': total, 'truncated': truncated}
    missing = [os.path.abspath(x) for x in paths if not os.path.exists(x)]
    if missing:
        res['missing_paths'] = missing  # zero hits there means nothing was searched, not that the field is unused
    return res


if __name__ == '__main__':
    argv = sys.argv[1:]
    sys.stdout.reconfigure(encoding='utf-8', errors='backslashreplace')
    if len(argv) >= 3 and argv[0] == '--field':
        print(json.dumps(field_usage(argv[1], argv[2:]), ensure_ascii=False, indent=1))
    elif len(argv) == 1:
        print(json.dumps(outline(argv[0]), ensure_ascii=False, indent=1))
    else:
        print(__doc__)
        sys.exit(2)
