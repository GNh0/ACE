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
READ_OPS = {'ToArray', 'ToList', 'Count', 'Any', 'All', 'Where', 'Select', 'First', 'FirstOrDefault', 'Last',
            'LastOrDefault', 'Contains', 'Find', 'Exists', 'IndexOf', 'GetEnumerator', 'ToString', 'Equals',
            'GetHashCode', 'GetType', 'Copy', 'Clone', 'GetChanges', 'Select', 'Compute', 'AcceptChanges'}
ASSIGNING = ('assign', 'param', 'list', 'table', 'xml', 'alias')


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


class Code(object):
    """Events in source order and their resolution at a call position."""

    def __init__(self, src):
        self.src = src
        self.st = P.structure(src)
        self.meths = sorted(self.st['methods'], key=lambda m: m['_start'])
        self.spans = P.branch_spans(self.st)
        self.seg_starts, self.seg_owners = self.segments()
        self.events = {}
        self.builders = []
        self.collect()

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

    def conditional(self, pos, call_pos):
        """Code at pos runs only on some paths that reach call_pos."""
        return any(a <= pos < b and not a <= call_pos < b for a, b in self.spans)

    def add(self, kind, var, i, payload=None):
        pos = self.src.toks[i].start
        self.events.setdefault(var, []).append({'kind': kind, 'var': var, 'pos': pos, 'line': self.src.line(pos),
                                                'method': self.method_at(pos), 'payload': payload})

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
        direction = 'input'
        for t in texts + [src.text(a, b) for a, b in init]:
            m = re.search(r'ParameterDirection\.(Output|InputOutput|ReturnValue)\b', t)
            if m:
                direction = DIRECTION[m.group(1)]
        for a, b in init:
            if toks[a].text == 'Value' and a + 1 < b and toks[a + 1].text == '=':
                value = src.text(a + 2, b)
        p = {'name': name, 'value': None if direction in ('output', 'return') else value, 'direction': direction,
             'line': src.line(toks[i].start), '_value_tok': args[1] if len(args) >= 2 else None}
        if name is None:
            p['name_text'] = texts[0] if texts else ''
        return 'param', p, end

    def items(self, brace):
        """Items of an initializer `{ … }`: ([(kind, payload)], partial)."""
        src, toks = self.src, self.src.toks
        out, partial = [], False
        for a, b in src.args(brace):
            c = self.construction(a)
            if c and c[0] == 'param' and c[2] == b:
                out.append(('param', c[1]))
            elif b - a == 1 and toks[a].kind == 'id':
                out.append(('var', toks[a].text))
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
            if 'Xml' in name:
                return self.add('xml', var, i, self.builder(name, args, a))
            if name in ALIAS_OPS and '.' in chain:
                return self.add('alias', var, i, chain.rsplit('.', 1)[0])
        self.add('assign', var, i, {'null': False, 'text': src.text(a, b)[:120]})

    def call_at(self, a, b):
        """(method name, '(' index, receiver chain) when toks[a:b] is exactly one call `x.y.M(…)`."""
        toks = self.src.toks
        k = a
        while k + 2 < b and toks[k].kind == 'id' and toks[k + 1].text in ('.', '?.'):
            k += 2
        if k + 1 < b and toks[k].kind == 'id' and toks[k + 1].text == '(' and self.src.match.get(k + 1) == b - 1:
            return toks[k].text, k + 1, receiver(self.src, k)[0]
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

    def collect(self):
        src, toks = self.src, self.src.toks
        n = len(toks)
        rmatch = {v: k for k, v in src.match.items()}
        opens = []
        for k, t in enumerate(toks):
            if t.kind == 'op' and t.text in '([{':
                opens.append(k)
            elif t.kind == 'op' and t.text in ')]}' and opens:
                opens.pop()
            if t.kind == 'id' and 0 < k < n - 1 and toks[k - 1].text in ('(', ',') and toks[k + 1].text in (')', ',') \
                    and opens and toks[opens[-1]].text == '(' and opens[-1] > 0 and toks[opens[-1] - 1].kind == 'id':
                first = opens[-1] + 1
                if not (toks[first].kind == 'str' and k > first):  # a DB call's own arguments are only read
                    self.add('touched', t.text, k, 'passed to %s' % toks[opens[-1] - 1].text)
            if t.kind == 'op' and t.text == '=' and k > 0:
                b = src.end_of(k + 1)
                lhs = toks[k - 1]
                if lhs.kind == 'id':
                    chain, _ = receiver(src, k - 1)
                    if '.' not in chain:
                        self.rhs(chain, k, k + 1, b)
                        continue
                    obj, member = chain.rsplit('.', 1)
                    if member == 'Value':
                        self.add('value', obj, k, src.text(k + 1, b))
                    elif member == 'Direction':
                        m = re.search(r'ParameterDirection\.(\w+)', src.text(k + 1, b))
                        self.add('direction', obj, k, DIRECTION.get(m.group(1), 'input') if m else None)
                    elif member == 'TableName':
                        lit = toks[k + 1].value if b - k == 2 and toks[k + 1].kind == 'str' else None
                        self.add('table_name', obj, k, lit)
                elif lhs.text == ']' and k - 1 in rmatch and rmatch[k - 1] > 0 and toks[rmatch[k - 1] - 1].kind == 'id':
                    obj, _ = receiver(src, rmatch[k - 1] - 1)
                    c = self.construction(k + 1)
                    if c and c[0] == 'param' and c[2] == b:
                        self.add('add', obj, k, c[1])
                    else:
                        self.add('add_unknown', obj, k)
            elif t.kind == 'id' and k + 1 < n and toks[k + 1].text == '(':
                if 'Xml' in t.text and not (k > 0 and toks[k - 1].text == 'new'):
                    self.builders.append(self.builder(t.text, k + 1, k))
                if t.text in LIST_OPS and k >= 2 and toks[k - 1].text in ('.', '?.') and toks[k - 2].kind == 'id':
                    self.list_op(t.text, receiver(src, k - 2)[0], k)
                elif k >= 2 and toks[k - 1].text in ('.', '?.') and toks[k - 2].kind == 'id' and t.text not in READ_OPS \
                        and not (k >= 3 and toks[k - 3].text in ('.', '?.')):
                    self.add('touched', toks[k - 2].text, k, '%s.%s(…)' % (toks[k - 2].text, t.text))

    def list_op(self, op, obj, k):
        src, toks = self.src, self.src.toks
        n = len(toks)
        args = src.args(k + 1)
        close = src.match.get(k + 1, n - 1)
        if op == 'Clear':
            return self.add('reset', obj, k)
        if op in ('Remove', 'RemoveAt', 'RemoveAll'):
            return self.add('add_unknown', obj, k)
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
                return self.add('add_var', obj, k, toks[a].text)
            return self.add('add_unknown', obj, k)
        if len(args) >= 2 and args[0][1] - args[0][0] == 1 and toks[args[0][0]].kind == 'str':
            texts = [src.text(a, b) for a, b in args]
            value = texts[1] if op == 'AddWithValue' else None
            if close + 3 < n and toks[close + 1].text == '.' and toks[close + 2].text == 'Value' and \
                    toks[close + 3].text == '=':
                value = src.text(close + 4, src.end_of(close + 4))
            return self.add('add', obj, k, {'name': '@' + toks[args[0][0]].value.lstrip('@').upper(), 'value': value,
                                            'direction': 'input', 'line': src.line(toks[k].start)})
        return self.add('add_unknown', obj, k)

    # --- resolution ----------------------------------------------------------------------------------------------
    def before(self, var, pos, meth):
        """(events of var that ran before pos, scope) — inside the calling method, else field initializers."""
        evs = self.events.get(var, [])
        inside = [e for e in evs if meth is not None and e['method'] is meth and e['pos'] < pos]
        if inside:
            return inside, 'method'
        fields = [e for e in evs if e['method'] is None]
        if fields:
            return fields, 'class'
        return [], 'elsewhere' if evs else None

    def resolve_param(self, var, pos, meth):
        """The parameter object var holds at pos. Changes made only on some paths keep the main value and are listed
        as alternatives (value_varies), so no verdict rests on one path."""
        p = None
        for e in self.before(var, pos, meth)[0]:
            k, cond = e['kind'], self.conditional(e['pos'], pos)
            if k == 'param':
                old, p = p, dict(e['payload'])
                if cond:
                    p['value_varies'] = True
                    if old is not None:
                        p['alternatives'] = [old.get('value')]
            elif k in ASSIGNING:
                if not cond:
                    p = None
                elif p is not None:
                    p['value_varies'] = True
            elif k == 'value' and p is not None:
                if cond:
                    p['value_varies'] = True
                    p.setdefault('alternatives', []).append(e['payload'])
                else:
                    p['value'], p['value_line'] = e['payload'], e['line']
                    p.pop('alternatives', None)
                    p.pop('value_varies', None)
            elif k == 'direction' and p is not None and e['payload']:
                if cond and e['payload'] != p['direction']:
                    p['direction_varies'] = True
                else:
                    p['direction'] = e['payload']
        return p

    def resolve_list(self, var, pos, meth):
        """(params, partial, found) of a parameter list or array as it stands at pos. partial is False, True or the
        reason the list may hold more than the tool read; items added or cleared on some paths only are conditional."""
        every = self.events.get(var, [])
        fields = [e for e in every if e['method'] is None]  # a list field: its initializer, then this method's changes
        inside = [e for e in every if meth is not None and e['method'] is meth and e['pos'] < pos]
        evs = sorted(fields + inside, key=lambda e: e['pos'])
        elsewhere = any(e['method'] is not None and e['method'] is not meth for e in every)
        items, partial, found, origin = [], bool(fields) and elsewhere, False, False

        def maybe(xs):
            return [dict(x, conditional=True) for x in xs]
        for e in evs:
            k, cond = e['kind'], self.conditional(e['pos'], pos)
            if k == 'list':
                found = True
                got, part = e['payload']
                new = []
                for kind, payload in got:
                    p = dict(payload) if kind == 'param' else self.resolve_param(payload, e['pos'], e['method'])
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
            elif k == 'add':
                found = True
                items.append(dict(e['payload'], conditional=cond))
            elif k == 'add_var':
                found = True
                p = self.resolve_param(e['payload'], e['pos'], e['method'])
                if p:
                    items.append(dict(p, line=e['line'], conditional=cond))
                else:
                    partial = True
            elif k == 'add_unknown':
                partial = True
            elif k == 'touched':
                partial = '%s (line %d) may change it; read it' % (e['payload'], e['line'])
            elif k in ASSIGNING:
                found = True
                what = e['payload'].get('text') if isinstance(e['payload'], dict) else None
                partial = 'assigned from %s (line %d); read it' % (what or 'a %s value' % k, e['line'])
                items = maybe(items) if cond else []
                origin = True
        if found and not origin and not partial:
            partial = 'the list is created outside this method (a parameter or another method); read it'
        return items, partial, found

    def null_state(self, var, pos, meth):
        """Line where var may still hold null at pos (declared/assigned null, or a `= null` method argument)."""
        if meth is None:
            return None
        state = meth['line'] if (var, True) in meth.get('params', []) else None
        evs, scope = self.before(var, pos, meth)
        for e in evs if scope == 'method' else []:
            if e['kind'] not in ASSIGNING:
                continue
            if e['kind'] == 'assign' and e['payload'].get('null'):
                state = e['line']
            elif not self.conditional(e['pos'], pos):
                state = None
        return state

    def resolve_table(self, var, pos, meth, depth=0):
        """TableName of table variable var as it stands at pos: (name, line, scope, candidates, conditional).

        scope is where the deciding assignment was found (the copied table's own scope for Copy/GetChanges);
        conditional is True when an assignment on some paths only could change the name."""
        evs, scope = self.before(var, pos, meth)
        name, line, sc, cond_flag, cands = None, None, scope, False, []
        for e in evs:
            cond = self.conditional(e['pos'], pos)
            if e['kind'] in ('table_name', 'table'):
                if cond:
                    cond_flag = True
                    name, line = (e['payload'], e['line']) if name is None else (name, line)
                else:
                    name, line, sc, cond_flag = e['payload'], e['line'], scope, False
            elif e['kind'] == 'alias' and depth < 3:
                n2, l2, s2, c2, f2 = self.resolve_table(e['payload'], e['pos'], e['method'], depth + 1)
                if cond:
                    cond_flag = True
                else:
                    name, line, sc, cands, cond_flag = n2, l2, s2, c2, f2
            elif e['kind'] in ASSIGNING:
                if cond:
                    cond_flag = True
                else:
                    name, line, sc, cond_flag = None, None, scope, False
        if name is not None:
            return name, line, sc, cands, cond_flag
        cands = cands or [{'name': e['payload'], 'line': e['line'],
                           'in_method': e['method']['name'] if e['method'] else None}
                          for e in self.events.get(var, []) if e['kind'] in ('table_name', 'table') and e['payload']]
        return None, None, 'elsewhere' if cands else None, cands, cond_flag

    def xml_var(self, var, pos, meth):
        """Builder a variable holds at pos (the last assignment before pos), or None."""
        b_info = None
        for e in self.before(var, pos, meth)[0]:
            if e['kind'] == 'xml':
                b_info = e['payload']
            elif e['kind'] in ASSIGNING:
                b_info = None
        return b_info

    def xml_of(self, value_range, pos, meth):
        """Builder and table behind a parameter value (inline builder call or a variable assigned from one)."""
        toks = self.src.toks
        a, b = value_range
        call = self.call_at(a, b)
        if call and 'Xml' in call[0]:
            b_info = self.builder(call[0], call[1], a)
        elif b - a == 1 and toks[a].kind == 'id':
            b_info = self.xml_var(toks[a].text, pos, meth)
        else:
            b_info = None
        return self.xml_out(b_info)

    def xml_out(self, b_info):
        if not b_info:
            return None
        out = {'builder': b_info['call'], 'builder_line': b_info['line'], 'table_var': b_info['table_var'],
               'states': b_info['states']}
        if b_info.get('name_arg'):
            out['element_name_arg'] = b_info['name_arg']
        if b_info['table_var']:
            name, line, scope, cands, cond = self.resolve_table(b_info['table_var'], b_info['pos'],
                                                                self.method_at(b_info['pos']))
            out.update({'table_name': name, 'table_name_line': line, 'table_name_scope': scope})
            if cond:
                out['table_name_conditional'] = True
            if cands:
                out['table_name_elsewhere'] = cands
        return out

    def arg_params(self, a, b, pos, meth):
        """Parameters one call argument sends: (params, unresolved reason or None)."""
        src, toks = self.src, self.src.toks
        c = self.construction(a)
        if c and c[2] == b:
            if c[0] == 'param':
                return [self.finish(c[1], pos, meth, False)], None
            if c[0] == 'list':
                items, partial = c[1]
                out = []
                for kind, payload in items:
                    p = payload if kind == 'param' else self.resolve_param(payload, pos, meth)
                    if p:
                        out.append(self.finish(p, pos, meth, False))
                    else:
                        partial = True
                return out, 'an item of the array was not read' if partial else None
            return [], 'not a parameter'
        var = None
        if b - a == 1 and toks[a].kind == 'id':
            var = toks[a].text
        elif b - a == 5 and toks[a].kind == 'id' and toks[a + 1].text == '.' and \
                toks[a + 2].text in ('ToArray', 'ToList') and toks[a + 3].text == '(':
            var = toks[a].text
        if var:
            p = self.resolve_param(var, pos, meth)
            if p:
                return [self.finish(p, pos, meth, False)], None
            items, partial, found = self.resolve_list(var, pos, meth)
            if found:
                why = partial if isinstance(partial, str) else \
                    'the list is also changed where this tool cannot follow' if partial else None
                return [self.finish(x, pos, meth, x.get('conditional')) for x in items], why
        return [], 'not traced'

    def finish(self, p, pos, meth, conditional):
        """Public view of a parameter: value null-ness and the XML it carries."""
        q = {k: v for k, v in p.items() if not k.startswith('_') and k != 'conditional'}
        if conditional:
            q['conditional'] = True
        v = (q.get('value') or '').strip()
        if q['direction'] in ('input', 'inputoutput') and q.get('value') is not None:
            values = [v] + [(x or '').strip() for x in q.get('alternatives', [])]
            if all(x == 'null' for x in values):
                q['null'] = 'explicit'
            elif 'null' in values:
                q['null'] = 'may_be_null'
                q['null_line'] = q.get('line')
            elif re.fullmatch(r'(?:this\.)?\w+', v):
                line = self.null_state(v.split('.')[-1], pos, meth)
                if line:
                    q['null'] = 'may_be_null'
                    q['null_line'] = line
        if q['direction'] in ('input', 'inputoutput'):
            vt = p.get('_value_tok')
            if vt is not None and 'value_line' not in p:
                x = self.xml_of(vt, pos, meth)
            else:
                x = self.xml_out(self.xml_var(v, pos, meth)) if re.fullmatch(r'\w+', v) else None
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
        if t.kind != 'id' or k + 1 >= n or toks[k + 1].text != '(' or (k > 0 and toks[k - 1].text == 'new' and
                                                                         not t.text.endswith('Command')):
            continue
        args = src.args(k + 1)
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
        if region and region[2].strip().lower() in ('false', '0'):
            dead.append({'line': src.line(pos), 'text': lit, 'context': 'call inside #if %s (never compiled)' % region[2]})
            continue
        calls.append({'line': src.line(pos), 'call': t.text, 'receiver': receiver(src, k)[0].rsplit('.', 1)[0]
                      if '.' in receiver(src, k)[0] else None, 'sp': lit.replace('[', '').replace(']', ''),
                      'in_method': meth['name'] if meth else None, 'identified_by': 'method name' if by_name else
                      'parameter arguments', 'params': params, 'unresolved_args': unresolved})
        if region:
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
    return {'field': field, 'files': out, 'hits': total, 'truncated': truncated}


if __name__ == '__main__':
    argv = sys.argv[1:]
    sys.stdout.reconfigure(encoding='utf-8')
    if len(argv) >= 3 and argv[0] == '--field':
        print(json.dumps(field_usage(argv[1], argv[2:]), ensure_ascii=False, indent=1))
    elif len(argv) == 1:
        print(json.dumps(outline(argv[0]), ensure_ascii=False, indent=1))
    else:
        print(__doc__)
        sys.exit(2)
