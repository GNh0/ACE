"""Claude Code and Codex adapters for ace_stop_check.py (Antigravity: ace_antigravity.py): one Turn per stop.

Turn = skills used in the session, files written in the current turn (path, written text, original if it can be
rebuilt), DB tool inputs of the turn, and the final assistant messages. Standard library only.
"""
import difflib
import json
import os
import re

DOC_PATH = re.compile(r'[\\/]skills[\\/]+(work|sql|csharp|pb|erp|review|style|comply|dispatch)[\\/]+references[\\/]'
                      r'|[\\/]ace[\\/]+lessons[\\/]+(work|sql|csharp|pb|erp)\.md', re.I)


# Inside the ACE plugin folder itself a rule file is often opened by a relative path (`Get-Content
# skills/work/SKILL.md`); only there does a bare `skills/<name>/` path name an ACE skill.
REL_SKILL = re.compile(r'(?<![\w.\\/-])(?:\.[\\/])?skills[\\/](work|sql|csharp|pb|erp)[\\/]+(?:SKILL\.md|references[\\/])', re.I)
REL_DOC = re.compile(r'(?<![\w.\\/-])(?:\.[\\/])?skills[\\/](work|sql|csharp|pb|erp|review|style|comply|dispatch)[\\/]+'
                     r'references[\\/]', re.I)


def ace_root(cwd):
    """True when cwd is an ACE plugin folder (relative skill paths resolve to ACE's own rule files)."""
    return bool(cwd) and os.path.isfile(os.path.join(cwd, 'hooks', 'ace_stop_check.py')) \
        and os.path.isfile(os.path.join(cwd, 'skills', 'work', 'SKILL.md'))


def docs_in(text, cwd=None):
    found = {(m.group(1) or m.group(2)).lower() for m in DOC_PATH.finditer(text or '')}
    if ace_root(cwd):
        found |= {m.group(1).lower() for m in REL_DOC.finditer(text or '')}
    return found


SKILL_PATH = re.compile(r'[\\/]ace[\\/](?:[^\s\'"`<>|]*?[\\/])?skills[\\/](work|sql|csharp|pb|erp)(?=[\\/\'"`\s]|$)', re.I)
NOT_USER = re.compile(r'^\s*(<|\[dispatch|\[ACE|# AGENTS\.md instructions|The following is the Codex agent history)', re.I)
JS_CONST = re.compile(r'\b(?:const|let|var)\s+(\w+)\s*=\s*(["\'`])((?:\\.|(?!\2).)*?)\2', re.S)
PATCH = re.compile(r'\*\*\* Begin Patch(.*?)\*\*\* End Patch', re.S)
MAX_WRITES = 64
# A shell command that writes a .cs/.sql file (a write verb or a redirect aimed at one); `2>$null`, builds and reads
# do not count.
SHELL_WRITE = re.compile(r'(?:Set-Content|Add-Content|Out-File|Copy-Item|Move-Item|New-Item|\bsed\s+-i|\btee\b|'
                         r'WriteAll(?:Text|Lines|Bytes))[^\n;|]*\.(?:cs|sql)\b'
                         r'|(?<![0-9])>>?\s*["\']?[^\s&|"\'>]*\.(?:cs|sql)\b', re.I)


# A SQL tool result that reports a failure (MCP error object, SQL Server error message, non-zero shell exit).
RESULT_ERROR = re.compile(r'"?(?:isError|is_error)"?\s*:\s*true|"error"\s*:\s*(?!null)["{\[]|\bMsg\s+\d+,\s*Level\s+(?:1[1-9]|2\d)'
                          r'|\bSqlException\b|Invalid object name|Could not find stored procedure|"success"\s*:\s*false'
                          r'|Sqlcmd:\s*Error|"?(?:exit_code|exitCode)"?\s*[:=]\s*[1-9]|Process exited with code [1-9]'
                          r'|No active database connection', re.I)


def result_ok(text, is_error=False):
    """True: the tool answered without an error; False: it failed; None: no result was seen."""
    if text is None:
        return None
    return not is_error and not RESULT_ERROR.search(text)


# A SQL result that shows no rows (an empty row set, a zero row count); None = cannot tell.
EMPTY_RESULT = re.compile(r'"(?:rows|recordset|recordsets|data|results?)"\s*:\s*\[\s*\]|"(?:rowCount|row_count|rows)"\s*:\s*0\b'
                          r'|\(\s*0\s+rows?\s+affected\s*\)|\b(?:0|no)\s+rows?\b(?!\s+affected)|\bempty result\b', re.I)
SOME_ROWS = re.compile(r'"(?:rows|recordset|data|results?)"\s*:\s*\[\s*[\[{"\d-]|"(?:rowCount|row_count)"\s*:\s*[1-9]'
                       r'|\(\s*[1-9]\d*\s+rows?\s+affected\s*\)|\b[1-9]\d*\s+rows?\b', re.I)


def empty_result(text):
    if not isinstance(text, str):
        return None
    if SOME_ROWS.search(text):
        return False
    return True if EMPTY_RESULT.search(text) else None


def db_key(target):
    """One string per connection: the hub alias, else server/database ('' when unknown)."""
    if target is None:
        return ''
    alias = (getattr(target, 'alias', '') or '').casefold()
    if alias:
        return alias
    server, database = (getattr(target, 'server', '') or '').casefold(), (getattr(target, 'database', '') or '').casefold()
    return '%s/%s' % (server, database) if server or database else ''


# A file edit or patch that did not apply (Claude Edit errors, Codex apply_patch failures, shell exit codes).
WRITE_FAILED = re.compile(r'verification failed|failed to apply|^error:|"?(?:exit_code|exitCode)"?\s*[:=]\s*[1-9]'
                          r'|Process exited with code [1-9]|String to replace not found|has not been read yet'
                          r'|Failed to find (?:expected lines|context)|Invalid (?:patch|hunk)|apply_patch\W+(?:failed|error)'
                          r'|"?(?:isError|is_error)"?\s*:\s*true|"success"\s*:\s*false', re.I | re.M)


def write_ok(text, is_error=False):
    """Like result_ok for file edits: None when no result was seen."""
    if text is None:
        return None
    return not is_error and not WRITE_FAILED.search(text)


OUTPUT_KEEP = 2000  # characters of a tool input/output kept per call (launch acknowledgements, shell commands)


class Turn:
    def __init__(self):
        self.skills, self.writes, self.db, self.finals = set(), [], [], []
        self.db_runs = []  # {'query', 'ok'}: ok True/False/None (no result seen) for each SQL statement of the turn
        self.answers = []  # every assistant text of the turn (the contract can be written before the first edit)
        self.tools = []    # tool names called in the turn
        # {'name', 'input', 'ok', 'output'} per tool call: ok True/False/None (no result seen); texts are shortened
        self.tool_runs = []
        self.subagent = False
        self.shell_writes = False
        self.docs = set()  # ACE skills whose references/lessons were opened in the session
        self.request = ''
        self.caller = 'unknown'
        self.caller_paths = []
        self.notes = []

    def add_db(self, queries, ok=None, db='', empty=None):
        """db: the connection the call went to ('' = unknown); empty: True when its result showed no rows."""
        for q in queries:
            if isinstance(q, str):
                self.db.append(q)
                self.db_runs.append({'query': q, 'ok': ok, 'db': db, 'empty': empty})

    def add_sql_calls(self, calls, ok=None, output=None):
        """ace_db_guard.sql_calls tuples of one tool call, with that call's result."""
        empty = empty_result(output)
        for call in calls:
            self.add_db([call[0]], ok, db_key(call[1]), empty)

    def add_write(self, path, body='', original=None, added=False, hunks=(), whole=False, ok=None):
        """path None = written but the path is not known (a JS template the adapter cannot resolve).
        ok False = the edit failed (its result said so); True or None = applied or no result seen."""
        if len(self.writes) < MAX_WRITES:
            self.writes.append({'path': path, 'body': body, 'original': original, 'added': added,
                                'hunks': list(hunks), 'whole': whole, 'ok': ok})

    def add_tool(self, name, text='', ok=None, output=None):
        self.tools.append(name)
        self.tool_runs.append({'name': name, 'input': (text or '')[:OUTPUT_KEEP], 'ok': ok,
                               'output': None if output is None else str(output)[:OUTPUT_KEEP]})


def strings(obj):
    if isinstance(obj, str):
        yield obj
    elif isinstance(obj, dict):
        for v in obj.values():
            yield from strings(v)
    elif isinstance(obj, list):
        for v in obj:
            yield from strings(v)


def unquoted(text):
    text = re.sub(r'\x60{3}.*?(?:\x60{3}|\Z)|(?m:^[ \t]*~{3}).*?(?:(?m:^[ \t]*~{3})|\Z)', ' ', text, flags=re.S)
    text = re.sub(r'(?m)^[ \t]*>[^\n]*', ' ', text)
    text = re.sub(r'\x60[^\x60\n]*\x60|"[^"\n]*"|(?<![A-Za-z0-9])\x27[^\x27\n]*\x27|“[^”\n]*”|‘[^’\n]*’|「[^」\n]*」|『[^』\n]*』',
                  ' ', text)
    return text


def user_message(d):
    """Text of a real user message, not host output or a tool response."""
    if isinstance(d.get('message'), dict) and _claude_real_user(d):
        c = d['message'].get('content')
        return c if isinstance(c, str) else ' '.join(
            x.get('text', '') for x in c if isinstance(x, dict) and not NOT_USER.match(x.get('text', '')))
    p = d.get('payload')
    if d.get('type') == 'response_item' and isinstance(p, dict) and p.get('type') == 'message' \
            and p.get('role') == 'user' and _codex_user(p):
        return ' '.join(x.get('text', '') for x in p.get('content') or [] if isinstance(x, dict)
                        and not NOT_USER.match(x.get('text', '')))
    return ''


def skills_in(text, cwd=None):
    found = {m.group(1).lower() for m in SKILL_PATH.finditer(text or '')}
    if ace_root(cwd):
        found |= {m.group(1).lower() for m in REL_SKILL.finditer(text or '')}
    return found


def read_jsonl(path, strict=False):
    if path.endswith('.zst'):
        from compression import zstd  # Python 3.14+
        f = zstd.open(path, 'rt', encoding='utf-8')
    else:
        f = open(path, encoding='utf-8')
    out = []
    with f:
        for line in f:
            if not line.strip():
                continue
            try:
                d = json.loads(line)
            except ValueError:
                if strict:
                    raise
                continue
            if isinstance(d, dict):
                out.append(d)
            elif strict:
                raise ValueError('expected a transcript record')
    return out


def detect_host(records):
    for d in records[:20]:
        if d.get('type') in ('session_meta', 'turn_context', 'response_item', 'event_msg'):
            return 'codex'
    return 'claude'


# ---------------------------------------------------------------- apply_patch (Codex)

def _unescape_js(s):
    return re.sub(r'\\(.)', lambda m: {'n': '\n', 't': '\t', 'r': ''}.get(m.group(1), m.group(1)), s, flags=re.S)


def _js_consts(text):
    consts = {}
    for name, _, value in JS_CONST.findall(text):
        consts.setdefault(name, _unescape_js(value))
    return consts


def _subst(text, consts):
    for _ in range(3):
        text = re.sub(r'\$\{(\w+)\}', lambda v: consts.get(v.group(1), v.group(0)), text)
    return text


def patches_in(text):
    """Every file block of every `*** Begin Patch` in a tool input (raw patch, JSON arguments or exec JS code)."""
    if not text or '*** Begin Patch' not in text:
        return []
    consts, out = _js_consts(text), []
    for m in PATCH.finditer(text):
        body = m.group(1)
        if body.count('\\n') > body.count('\n'):
            body = _unescape_js(body)
        out += _parse_patch(_subst(body, consts))
    return out


QUOTED = re.compile(r'[\'"`]([^\'"`\n$]{1,260})[\'"`]')


def mentioned_files(text, cwd):
    """Existing .sql/.cs files named by quoted literals in a tool input (shell writes such as WriteAllText):
    a path, or a bare file name joined with a quoted directory of the same input."""
    lits = [x.strip() for x in QUOTED.findall(_subst(text, _js_consts(text)))]
    base = cwd or os.getcwd()
    full = [os.path.normpath(x if os.path.isabs(x) else os.path.join(base, x)) for x in lits if 2 < len(x)]
    dirs = [p for p in full if os.path.isdir(p)][:20]
    out = set()
    for lit, p in zip([x for x in lits if 2 < len(x)], full):
        if not lit.lower().endswith(('.sql', '.cs')):
            continue
        tries = [p] if re.search(r'[\\/]', lit) else [p] + [os.path.join(d, lit) for d in dirs]
        out.update(t for t in tries if os.path.isfile(t))
    return out


def changed_since(path, since, text):
    """Replaceable (tests): did this turn change the file?"""
    return since is not None and os.path.getmtime(path) >= since - 1


def _parse_patch(body):
    files, cur, hunk = [], None, None
    for line in body.replace('\r\n', '\n').split('\n'):
        head = re.match(r'\*\*\* (Add|Update|Delete) File: (.+)$', line)
        if head:
            cur = None
            if head.group(1) != 'Delete':
                cur = {'path': head.group(2).strip(), 'added': head.group(1) == 'Add', 'lines': [], 'hunks': []}
                files.append(cur)
            hunk = None
        elif cur is None or line.startswith('*** End of File'):
            continue
        elif line.startswith('*** Move to: '):
            cur['path'] = line[13:].strip()
        elif cur['added']:
            if line.startswith('+'):
                cur['lines'].append(line[1:])
        elif line.startswith('@@'):
            hunk = ([], [])
            cur['hunks'].append(hunk)
        elif line[:1] in (' ', '-', '+', ''):
            if hunk is None:
                hunk = ([], [])
                cur['hunks'].append(hunk)
            if line[:1] != '+':
                hunk[0].append(line[1:])
            if line[:1] != '-':
                hunk[1].append(line[1:])
    for f in files:
        f['body'] = '\n'.join(f['lines']) if f['added'] else '\n'.join('\n'.join(h[1]) for h in f['hunks'])
        if '${' in f['path']:
            f['path'] = None
    return files


def reverse_hunks(text, hunks):
    """Undo hunks (in application order) on text; None if any hunk is not found."""
    for old, new in reversed(hunks):
        new_block, old_block = '\n'.join(new), '\n'.join(old)
        if not new_block.strip() or text.count(new_block) != 1:
            return None
        text = text.replace(new_block, old_block, 1)
    return text


def read_file(path):
    try:
        with open(path, 'rb') as f:
            data = f.read()
        encs = ['utf-8-sig', 'cp949']
        if data[:2] in (b'\xff\xfe', b'\xfe\xff') or b'\x00' in data[:200]:  # UTF-16 (SSMS "Unicode" saves)
            encs.insert(0, 'utf-16' if data[:2] in (b'\xff\xfe', b'\xfe\xff') else 'utf-16-le')
        for enc in encs:
            try:
                return data.decode(enc).replace('\r\n', '\n')
            except UnicodeError:
                continue
    except OSError:
        pass
    return None


def finish_originals(turn, read=read_file):
    """Group a turn's patch writes per file and rebuild each file's text before the turn."""
    merged = {}
    for w in turn.writes:
        if not w['path']:
            continue
        key = os.path.normcase(os.path.abspath(w['path']))
        m = merged.setdefault(key, {'path': w['path'], 'body': '', 'added': False, 'hunks': [],
                                    'original': w['original'], 'whole': False, 'ok': False})
        # one applied edit makes the file changed; all edits failed = not changed; otherwise unknown
        ok = w.get('ok')
        m['ok'] = True if True in (m['ok'], ok) else (None if None in (m['ok'], ok) else False)
        if m['original'] is None and not m['whole'] and w['original'] is not None:
            m['original'] = reverse_hunks(w['original'], m['hunks'])
        m['body'] += '\n' + w['body']
        m['added'] = m['added'] or w['added']
        m['hunks'] += w['hunks']
        m['whole'] = m['whole'] or w.get('whole', False)
    for m in merged.values():
        if not m['added'] and not m['whole'] and m['hunks'] and m['original'] is None:
            current = read(m['path'])
            m['original'] = reverse_hunks(current, m['hunks']) if current is not None else None
    turn.writes = [w for w in turn.writes if not w['path']] + list(merged.values())
    return turn


# ---------------------------------------------------------------- Claude Code

def _claude_real_user(d):
    if d.get('type') != 'user' or d.get('isMeta'):
        return False
    c = d['message'].get('content')
    if isinstance(c, str):
        return bool(c.strip()) and not NOT_USER.match(c)
    if isinstance(c, list):
        if any(isinstance(x, dict) and x.get('type') == 'tool_result' for x in c):
            return False
        return any(isinstance(x, dict) and x.get('type') == 'text' and x.get('text', '').strip()
                   and not NOT_USER.match(x['text']) for x in c)
    return False


def _claude_uses(entries):
    for d in entries:
        c = d['message'].get('content') if d.get('type') == 'assistant' else None
        for x in c if isinstance(c, list) else []:
            if isinstance(x, dict) and x.get('type') == 'tool_use' and isinstance(x.get('input'), dict):
                yield x.get('name') or '', x['input']


def undo_structured_patch(text, patch_groups):
    """Undo Claude's numbered hunks using exact line ranges, never the first textual match."""
    if text is None:
        return None
    trailing = text.endswith('\n')
    lines = (text[:-1] if trailing else text).split('\n') if text else []
    for group in reversed(patch_groups):
        for hunk in reversed(group):
            if not isinstance(hunk, dict) or not isinstance(hunk.get('newStart'), int):
                return None
            patch, old_no_end, new_no_end = [], False, False
            for line in hunk.get('lines') or []:
                if line == r'\ No newline at end of file' and patch:
                    old_no_end |= patch[-1][0] != '+'
                    new_no_end |= patch[-1][0] != '-'
                elif isinstance(line, str) and line and line[0] in ' +-':
                    patch.append(line)
                else:
                    return None
            old = [l[1:] for l in patch if l.startswith((' ', '-'))]
            new = [l[1:] for l in patch if l.startswith((' ', '+'))]
            offset = max(0, hunk['newStart'] - (1 if new else 0))
            if lines[offset:offset + len(new)] != new:
                return None
            if offset + len(new) == len(lines):
                if new and trailing == new_no_end:
                    return None
                trailing = not old_no_end
            elif old_no_end or new_no_end:
                return None
            lines[offset:offset + len(new)] = old
    return '\n'.join(lines) + ('\n' if trailing and lines else '')


def hunk_lines(text, write):
    """Proven changed lines when the original cannot be recovered. No unique match means no evidence."""
    lines = text.split('\n')
    changed = set()
    for old, new in write.get('hunks', []):
        matches = [i for i in range(len(lines) - len(new) + 1) if lines[i:i + len(new)] == list(new)]
        if len(matches) == 1 and new:
            offset = matches[0]
            for op, _, _, a, b in difflib.SequenceMatcher(None, old, new, autojunk=False).get_opcodes():
                if op != 'equal':
                    changed.update(range(offset + a + 1, offset + b + 1))
    groups = write.get('numbered_hunks') or []
    if groups:
        for hunk in groups[-1]:
            if not isinstance(hunk, dict) or not isinstance(hunk.get('newStart'), int):
                continue
            patch = [x for x in hunk.get('lines') or [] if isinstance(x, str) and x[:1] in (' ', '+')]
            start = hunk['newStart'] - 1
            if start >= 0 and lines[start:start + len(patch)] == [x[1:] for x in patch]:
                changed.update(start + i + 1 for i, x in enumerate(patch) if x.startswith('+'))
    return changed


def source_path(path, cwd):
    return os.path.normpath(os.path.join(cwd, path)) if cwd and not os.path.isabs(path) else path


def claude_turn(records, event):
    from ace_db_guard import sql_calls
    entries = [d for d in records if d.get('type') in ('user', 'assistant') and isinstance(d.get('message'), dict)]
    turn = Turn()
    turn.caller = event.get('caller', 'unknown')
    for name, inp in _claude_uses(entries):
        skill = str(inp.get('skill', '')).lower() if name == 'Skill' else ''
        if skill.startswith(('ace:', 'ace/')):
            turn.skills.add(skill[4:])
        turn.skills |= skills_in(' '.join(strings(inp)), event.get('cwd'))
        turn.docs |= docs_in(' '.join(strings(inp)), event.get('cwd'))
        path = str(inp.get('file_path') or '')
        if name == 'Read' and path.lower().endswith('.cs'):
            turn.caller_paths.append(source_path(path, event.get('cwd')))
    start = max([i for i, d in enumerate(entries) if _claude_real_user(d)] or [0])
    window = entries[start:]
    turn.request = user_message(entries[start]) if entries else ''
    # rule documents opened before this turn's first .sql/.cs write (reading them only afterwards does not count)
    before, first_write = set(), False
    for i, d in enumerate(entries):
        for name, inp in _claude_uses([d]):
            p = str(inp.get('file_path', '')).lower()
            if i >= start and name in ('Write', 'Edit', 'MultiEdit') and p.endswith(('.sql', '.cs')):
                first_write = True
                break
            before |= docs_in(' '.join(strings(inp)), event.get('cwd'))
        if first_write:
            break
    turn.docs_before_write = before
    originals, patched, patch_groups, created = {}, {}, {}, set()
    for d in window:
        r = d.get('toolUseResult')
        if not (isinstance(r, dict) and r.get('filePath')):
            continue
        key = os.path.normcase(os.path.abspath(r['filePath']))
        if 'originalFile' in r:
            originals.setdefault(key, r.get('originalFile'))
        if r.get('type') == 'create':
            created.add(key)
        # Newer Claude Code keeps only the hunks (originalFile null): their +/- lines are the change itself.
        sp = r.get('structuredPatch')
        if isinstance(sp, list):
            patch_groups.setdefault(key, []).append(sp)
            lines = [l[1:] for h in sp if isinstance(h, dict) for l in h.get('lines') or []
                     if isinstance(l, str) and l[:1] in '+-']
            n, acc = patched.get(key, (0, []))
            patched[key] = (n + 1, acc + lines)
    results, texts = {}, {}
    for d in window:
        c = d['message'].get('content') if d.get('type') == 'user' else None
        for x in c if isinstance(c, list) else []:
            if isinstance(x, dict) and x.get('type') == 'tool_result' and x.get('tool_use_id'):
                text = ' '.join(strings(x.get('content')))
                results[x['tool_use_id']] = result_ok(text, bool(x.get('is_error')))
                texts[x['tool_use_id']] = (text, bool(x.get('is_error')))
    ids = [x.get('id') for d in window if d.get('type') == 'assistant' and isinstance(d['message'].get('content'), list)
           for x in d['message']['content'] if isinstance(x, dict) and x.get('type') == 'tool_use'
           and isinstance(x.get('input'), dict)]
    edits = {}
    seen = set()
    for (name, inp), tid in zip(_claude_uses(window), ids):
        out, is_error = texts.get(tid, (None, False))
        turn.add_tool(name, ' '.join(strings(inp)), results.get(tid), out)
        p = str(inp.get('file_path', ''))
        if name in ('Bash', 'PowerShell') and SHELL_WRITE.search(str(inp.get('command', ''))):
            turn.shell_writes = True  # a file may have changed outside Write/Edit
        if name in ('Write', 'Edit', 'MultiEdit') and p:
            key = os.path.normcase(os.path.abspath(p))
            orig = originals.get(key)
            body = ' '.join(strings({k: v for k, v in inp.items() if k != 'file_path'}))
            ok = write_ok(out, is_error)
            edits[key] = edits.get(key, 0) + 1
            if key in seen:
                for w in turn.writes:
                    if w['path'] and os.path.normcase(os.path.abspath(w['path'])) == key:
                        w['body'] += '\n' + body
                        w['ok'] = True if True in (w['ok'], ok) else (None if None in (w['ok'], ok) else False)
                continue
            seen.add(key)
            turn.add_write(p, body, orig.replace('\r\n', '\n') if isinstance(orig, str) else None, ok=ok)
        else:
            turn.add_sql_calls(sql_calls({'tool_name': name, 'tool_input': inp, 'cwd': event.get('cwd')}),
                               results.get(tid), out)
    for w in turn.writes:  # the changed lines, only when every edit of the file reported its hunks
        key = os.path.normcase(os.path.abspath(w['path'])) if w['path'] else None
        n, lines = patched.get(key, (0, None))
        if key in created:
            w['added'] = True
        elif lines is not None and n == edits.get(key):
            w['patch_lines'] = lines
            if w['original'] is None:
                w['numbered_hunks'] = patch_groups[key]
                w['original'] = undo_structured_patch(read_file(w['path']), w['numbered_hunks'])
    turn.subagent = bool(event.get('agent_transcript_path') or event.get('agent_id'))
    for d in window:
        if d.get('type') == 'assistant':
            c = d['message'].get('content')
            t = ' '.join(x.get('text', '') for x in c if isinstance(x, dict) and x.get('type') == 'text') \
                if isinstance(c, list) else str(c or '')
            if t.strip():
                turn.answers.append(t)
    turn.finals.append(str(event.get('last_assistant_message') or ''))
    for d in reversed(window):
        if d.get('type') == 'assistant':
            c = d['message'].get('content')
            t = ' '.join(x.get('text', '') for x in c if isinstance(x, dict) and x.get('type') == 'text') \
                if isinstance(c, list) else str(c or '')
            if t.strip():
                turn.finals.append(t)
                break
    turn.finals += [str(inp.get('message', '')) for name, inp in _claude_uses(window) if name == 'SubagentHandback'][-1:]
    return turn


# ---------------------------------------------------------------- Codex

def _codex_user(p):
    texts = [x.get('text', '') for x in p.get('content') or [] if isinstance(x, dict)
             and x.get('type') in ('input_text', 'text')]
    return any(t.strip() and not NOT_USER.match(t) for t in texts)


def _codex_call(p):
    """(name, text) of a tool call payload, or None."""
    kind = p.get('type')
    if kind == 'custom_tool_call':
        return p.get('name') or '', str(p.get('input') or '')
    if kind == 'function_call':
        text = str(p.get('arguments') or '')
        if text.lstrip().startswith('{'):
            try:
                text = '\n'.join(strings(json.loads(text)))
            except ValueError:
                pass
        return p.get('name') or '', text
    if kind == 'local_shell_call':
        return 'shell', ' '.join(strings(p.get('action')))
    return None


def codex_turn(records, event):
    from ace_db_guard import sql_calls
    turn, cwd, start, by_id, last_user = Turn(), event.get('cwd'), None, None, 0
    turn.caller = event.get('caller', 'unknown')
    for i, d in enumerate(records):
        t, p = d.get('type'), d.get('payload') if isinstance(d.get('payload'), dict) else {}
        if t == 'session_meta' and not cwd:
            cwd = p.get('cwd')
        elif t == 'turn_context' and p.get('cwd'):
            cwd = p['cwd']
        elif t == 'event_msg' and p.get('type') == 'task_started':
            start = i
            if event.get('turn_id') and p.get('turn_id') == event['turn_id']:
                by_id = i
        elif t == 'response_item' and p.get('type') == 'message' and p.get('role') == 'user' and _codex_user(p):
            last_user = i
        elif t == 'response_item':
            call = _codex_call(p)
            if call:
                turn.skills |= skills_in(call[1], cwd)
                turn.docs |= docs_in(call[1], cwd)
                if re.search(r'\b(?:Get-Content|cat|ReadAllText|read_file)\b', call[1], re.I):
                    turn.caller_paths.extend(x for x in mentioned_files(call[1], cwd) if x.lower().endswith('.cs'))
    start = by_id if by_id is not None else (start if start is not None else last_user)
    if last_user < len(records) and last_user >= start:
        turn.request = user_message(records[last_user])
    p0 = records[start].get('payload') if start < len(records) and isinstance(records[start].get('payload'), dict) else {}
    since = p0.get('started_at') if isinstance(p0.get('started_at'), (int, float)) else None
    final, shell, outputs, runs, texts, calls, patch_calls = None, {}, {}, [], {}, [], {}
    for d in records[start:]:
        t, p = d.get('type'), d.get('payload') if isinstance(d.get('payload'), dict) else {}
        if t == 'event_msg' and p.get('type') == 'task_complete' and p.get('last_agent_message'):
            final = p['last_agent_message']
        if t == 'response_item' and p.get('type') == 'message' and p.get('role') == 'assistant':
            text = ' '.join(x.get('text', '') for x in p.get('content') or [] if isinstance(x, dict))
            final = text if text.strip() else final
            if text.strip():
                turn.answers.append(text)
        if t == 'response_item' and p.get('type') in ('function_call_output', 'custom_tool_call_output') \
                and p.get('call_id'):
            out = p.get('output')
            out = out if isinstance(out, str) else json.dumps(out, ensure_ascii=False)
            outputs[p['call_id']] = result_ok(out, bool(p.get('is_error')))
            texts[p['call_id']] = (out, bool(p.get('is_error')))
        call = _codex_call(p) if t == 'response_item' else None
        if not call:
            continue
        name, text = call
        calls.append((name, text, p.get('call_id')))
        for f in patches_in(text):
            path = f['path']
            if path and cwd and not os.path.isabs(path):
                path = os.path.normpath(os.path.join(cwd, path))
            before = len(turn.writes)
            turn.add_write(path, f['body'], added=f['added'], hunks=f['hunks'])
            if len(turn.writes) > before:
                patch_calls[id(turn.writes[-1])] = p.get('call_id')
        inp = text
        if p.get('type') == 'function_call':
            try:
                inp = json.loads(p.get('arguments') or '{}')
            except (TypeError, ValueError):
                pass
        runs.append((list(sql_calls({'tool_name': name, 'tool_input': inp, 'cwd': cwd})), p.get('call_id')))
        if re.search(r'WriteAllText|Set-Content|Out-File|Add-Content|Copy-Item|Move-Item', text):
            for p in mentioned_files(text, cwd):
                shell.setdefault(os.path.normcase(p), (p, text))
    for found, call_id in runs:
        turn.add_sql_calls(found, outputs.get(call_id), texts.get(call_id, (None, False))[0])
    for name, text, call_id in calls:
        out, is_error = texts.get(call_id, (None, False))
        turn.add_tool(name, text, outputs.get(call_id), out)
    for w in turn.writes:
        if id(w) in patch_calls:
            out, is_error = texts.get(patch_calls[id(w)], (None, False))
            w['ok'] = write_ok(out, is_error)
    known = {os.path.normcase(os.path.abspath(w['path'])) for w in turn.writes if w['path']}
    for key, (p, text) in shell.items():
        if key not in known and changed_since(p, since, text):
            turn.add_write(p)
    turn.finals += [str(event.get('last_assistant_message') or ''), final or '']
    return finish_originals(turn)
