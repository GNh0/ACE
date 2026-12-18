"""Shared source decoding, positions and checker/outline output."""
import bisect
import json
import os
import re
import sys

PASS, FAIL, CHECK = '통과', '실패', '확인'


def profile_dir():
    return os.environ.get('ACE_PROFILE_DIR') or os.path.join(os.path.expanduser('~'), '.claude', 'ace', 'profile')


def load_profile(filename='profile.json'):
    try:
        with open(os.path.join(profile_dir(), filename), encoding='utf-8') as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def read_text(path, kind='file'):
    with open(path, 'rb') as f:
        data = f.read()
    encs = ['utf-8-sig', 'cp949']
    if data[:2] in (b'\xff\xfe', b'\xfe\xff'):
        encs.insert(0, 'utf-16')
    elif b'\0' in data[:200]:
        encs.insert(0, 'utf-16-le')
    for enc in encs:
        try:
            return data.decode(enc).replace('\r\n', '\n').replace('\r', '\n')
        except UnicodeError:
            continue
    raise ValueError('Cannot decode %s: ' % kind + path)


def read_sql(path):
    return read_text(path, 'SQL file')


class SourceText:
    def __init__(self, raw):
        self.raw = raw
        self.newlines = [m.start() for m in re.finditer('\n', raw)]

    def line(self, pos):
        return bisect.bisect_left(self.newlines, pos) + 1

    def text(self, a, b):
        """Restore literals but not comments from a masked character range."""
        return ''.join(' ' if c == ' ' and r not in ' \t\n' else r for c, r in zip(self.code[a:b], self.raw[a:b]))


def report(results, fmt_lines, label=str):
    out, passed, failed = [], 0, 0
    for st, name, ls, note in results:
        tail = ' / '.join(x for x in (fmt_lines(ls), note) if x)
        out.append('[%s] %s%s' % (st, label(name), ': ' + tail if tail else ''))
        passed += st == PASS
        failed += st == FAIL
    out.append('ACE-CHECK: %s %d/%d' % ('FAIL' if failed else 'PASS', passed, passed + failed))
    return out, not failed


def json_output():
    sys.stdout.reconfigure(encoding='utf-8', errors='backslashreplace')


def print_json(value):
    print(json.dumps(value, ensure_ascii=False, indent=1))


def mask(sql):
    """Blank comments and hide quoted contents without changing offsets or newlines."""
    out, i, n = [], 0, len(sql)
    starts = re.compile(r"""--|/\*|['"\[]""")
    while m := starts.search(sql, i):
        out.append(sql[i:m.start()])
        mark, i = m.group(), m.end()
        if mark == '--':
            i = sql.find('\n', i)
            i = n if i < 0 else i
        elif mark == '/*':
            depth = 1
            for edge in re.compile(r'/\*|\*/').finditer(sql, i):
                depth += 1 if edge.group() == '/*' else -1
                if not depth:
                    i = edge.end()
                    break
            else:
                i = n
        else:
            close = ']' if mark == '[' else mark
            j = i
            while (j := sql.find(close, j)) >= 0 and sql.startswith(close * 2, j):
                j += 2
            j = n if j < 0 else j
            out.extend((mark, re.sub('.', '_', sql[i:j]), sql[j:j + 1]))
            i = j + 1
            continue
        out.append(re.sub('.', ' ', sql[m.start():i]))
    out.append(sql[i:])
    return ''.join(out)
