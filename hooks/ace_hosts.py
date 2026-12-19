"""Claude and Codex transcript events, turn evidence and patch recovery."""
from collections import namedtuple
import json
import os
import re
import ace_io

SKILL = r'(work|sql|csharp|pb|erp|review)'
REFERENCE = r'references[\\/](?![\\/]*lessons(?:-checked)?\.md\b)'
DOC_PATH = re.compile(r'[\\/]skills[\\/]+' + SKILL + r'[\\/]+' + REFERENCE, re.I)
# A bare skills/<name> path is ACE's only inside the plugin folder.
RELATIVE = r'(?<![\w.\\/-])(?:\.[\\/])?skills[\\/]' + SKILL + r'[\\/]+'
REL_SKILL = re.compile(RELATIVE + r'(?:SKILL\.md|' + REFERENCE + ')', re.I)
REL_DOC = re.compile(RELATIVE + REFERENCE, re.I)


def ace_root(cwd):
    return bool(cwd) and os.path.isfile(os.path.join(cwd, 'hooks', 'ace_stop_check.py')) \
        and os.path.isfile(os.path.join(cwd, 'skills', 'work', 'SKILL.md'))


def relative_skill(text, cwd, roots):
    if 'skills' not in (text or '').lower():
        return False
    if roots is None:
        return ace_root(cwd)
    if cwd not in roots:
        roots[cwd] = ace_root(cwd)
    return roots[cwd]


def docs_in(text, cwd=None, roots=None):
    found = {m.group(1).lower() for m in DOC_PATH.finditer(text or '')}
    if relative_skill(text, cwd, roots):
        found |= {m.group(1).lower() for m in REL_DOC.finditer(text or '')}
    return found


SKILL_PATH = re.compile(r'[\\/]ace[\\/](?:[^\s\'"`<>|]*?[\\/])?skills[\\/]' + SKILL +
                        r'(?![\\/]+references[\\/]+lessons(?:-checked)?\.md\b)(?=[\\/\'"`\s]|$)', re.I)
LOCAL_SKILL = re.compile(r'(?<![\w.:\\/])((?:[A-Z]:)?[\\/](?![\\/])[^"`\x27<>|\r\n]{1,1024}?)[\\/]skills[\\/]' + SKILL +
                         r'[\\/]+(?:SKILL\.md|' + REFERENCE + ')', re.I)
NOT_USER = re.compile(r'^\s*(<|\[dispatch|\[ACE|# AGENTS\.md instructions|The following is the Codex agent history)', re.I)
JS_CONST = re.compile(r'\b(?:const|let|var)\s+(\w+)\s*=\s*(["\'`])((?:\\.|(?!\2).)*?)\2', re.S)
PATCH = re.compile(r'\*\*\* Begin Patch(.*?)\*\*\* End Patch', re.S)
MAX_WRITES = 64
# Shell verbs that write a file: one list for every shell-write pattern below and in ace_hints.
WRITE_VERBS = r'Set-Content|Add-Content|Out-File|Copy-Item|Move-Item|New-Item|\bsed\s+-i|\btee\b|WriteAll(?:Text|Lines|Bytes)'
# A shell command that writes a .cs/.sql file (a write verb or a redirect aimed at one); `2>$null`, builds and reads
# do not count.
SHELL_WRITE = re.compile(r'(?:' + WRITE_VERBS + r')[^\n;|]*\.(?:cs|sql)\b'
                         r'|(?<![0-9])>>?\s*["\']?[^\s&|"\'>]*\.(?:cs|sql)\b', re.I)
# A shell command that edits some file (a patch, or a write verb with an argument): the previous turn's change.
SHELL_EDIT = re.compile(r'\bapply_patch\b|(?:' + WRITE_VERBS + r')\s+[^;\n]+', re.I)
# A shell command that may change any file (write verbs, a redirect into a file, deletes, patches). Over-matching only
# lets a "changed it" report through; it never blocks.
SHELL_CHANGE = re.compile(WRITE_VERBS + r'|Remove-Item'
                          r'|\bapply_patch\b|\bgit\s+(?:apply|checkout\s+--|restore)\b'
                          r'|\b(?:rm|del|mv|cp)\s|(?<![0-9&=>-])>>?\s*(?!&|\$null\b|/dev/null\b|nul\b)["\']?[\w.~/\\-]',
                          re.I)
SHELL_TOOLS = {'bash', 'powershell', 'shell', 'exec', 'exec_command', 'run_command', 'terminal', 'shell_command',
               'local_shell'}
# SQL tools and shell SQL clients: the guard, hints and work state all recognize DB calls with these two.
SQL_TOOLS = re.compile(r'(?:^|[.:_])(?:mssql|run_sql|execute_sql|sql_query)(?:[.:_]|$)', re.I)
SHELL_SQL = re.compile(r'(?:(?:sqlcmd|osql)(?:\.exe)?|Invoke-Sqlcmd)', re.I)  # osql takes sqlcmd's flags
# The head of a stored procedure definition (CREATE, ALTER or CREATE OR ALTER).
PROC_HEAD = r'\b(?:CREATE|ALTER)\s+(?:OR\s+ALTER\s+)?PROC(?:EDURE)?'
DELEGATE_TOOL = re.compile(r'^(?:Agent|Task|invoke_subagent|run_workflow)$|subagent', re.I)
# A shell command that runs a dispatch piece on another host: a delegation like the Agent tool (Codex, Antigravity).
DELEGATE_SHELL = re.compile(r'\bdispatch\.py["\']?\s+(?:run|orca-launch)\b|\borca(?:\.exe)?\s+orchestration\s+worker-start\b',
                            re.I)
# A tool result that reports a failure (MCP error object, SQL Server error message, non-zero shell exit).
RESULT_ERROR = re.compile(r'"?(?:isError|is_error)"?\s*:\s*true|"error"\s*:\s*(?!null)["{\[]|\bMsg\s+\d+,\s*Level\s+(?:1[1-9]|2\d)'
                          r'|\bSqlException\b|Invalid object name|Could not find stored procedure|"success"\s*:\s*false'
                          r'|Sqlcmd:\s*Error|"?(?:exit_code|exitCode)"?\s*[:=]\s*[1-9]|Process exited with code [1-9]'
                          r'|No active database connection', re.I)
# A file edit or patch that did not apply (Claude Edit errors, Codex apply_patch failures, shell exit codes, a
# PreToolUse hook that stopped the call).
WRITE_FAILED = re.compile(r'verification failed|failed to apply|^error:|"?(?:exit_code|exitCode)"?\s*[:=]\s*[1-9]'
                          r'|Process exited with code [1-9]|String to replace not found|has not been read yet'
                          r'|Failed to find (?:expected lines|context)|Invalid (?:patch|hunk)|apply_patch\W+(?:failed|error)'
                          r'|"?(?:isError|is_error)"?\s*:\s*true|"success"\s*:\s*false'
                          r'|^PreToolUse:\S+ hook error|\bblocked by (?:a |the )?(?:PreToolUse )?hook', re.I | re.M)


def child_context(data):
    """A subagent / worker event: its prompt was written by an agent, never by the user."""
    for k, v in data.items():
        field = k.lower().replace('_', '')
        if field in ('agentid', 'subagentid', 'parentthreadid', 'parentconversationid', 'issidechain', 'issubagent') \
                and v:
            return True
        if field in ('agenttype', 'source') and re.search('subagent|sidechain|worker', str(v), re.I):
            return True
    return False


def may_query(name):
    # Broad prefilter only: the guard still decides which shell and MCP variants count.
    lower = name.lower()
    return ('mssql' in lower or SQL_TOOLS.search(name) or lower.split('.')[-1] in SHELL_TOOLS
            or lower.split('__')[-1] in SHELL_TOOLS)


def result_ok(text, is_error=False):
    """True: the tool answered without an error; False: it failed; None: no result was seen."""
    if text is None:
        return None
    return not is_error and not RESULT_ERROR.search(text)


def write_ok(text, is_error=False):
    """Like result_ok for file edits: None when no result was seen."""
    if text is None:
        return None
    return not is_error and not WRITE_FAILED.search(text)


def merge_ok(a, b):
    """One applied edit makes the file changed; all edits failed = not changed; otherwise unknown."""
    return True if True in (a, b) else (None if None in (a, b) else False)


class Turn:
    def __init__(self):
        self.skills, self.writes, self.db, self.finals = set(), [], [], []
        self.db_runs = []   # {'query', 'ok'}: ok True/False/None (no result seen) per SQL statement of the turn
        self.answers = []   # every assistant text of the turn (the contract can be written before the first edit)
        self.subagent = False
        self.shell_acted = False  # a shell command that may change a file came back without an error
        self.delegated = False    # a delegation (subagent, workflow) came back without an error
        self.shell_writes = False
        self.docs = set()  # ACE skills whose references were opened in the session
        self.request = ''
        self.caller_paths = []
        self.notes = []

    def add_write(self, path, body='', original=None, added=False, hunks=(), whole=False, ok=None):
        """path None = written but the path is not known (a JS template the adapter cannot resolve).
        ok False = the edit failed (its result said so); True or None = applied or no result seen."""
        if len(self.writes) < MAX_WRITES:
            self.writes.append({'path': path, 'body': body, 'original': original, 'added': added,
                                'hunks': list(hunks), 'whole': whole, 'ok': ok})

    def add_db(self, queries, ok=None):
        for q in queries:
            if isinstance(q, str):
                self.db.append(q)
                self.db_runs.append({'query': q, 'ok': ok})

    def add_tool(self, name, text, ok, ag=False):
        """Only what the report check needs: did a shell write or a delegation come back without an error."""
        if ok is not True:
            return
        short = name if ag else (name or '').lower().rsplit('.', 1)[-1]
        if short in SHELL_TOOLS and SHELL_CHANGE.search(text or ''):
            self.shell_acted = True
        if DELEGATE_TOOL.search(name or '') or (short in SHELL_TOOLS and DELEGATE_SHELL.search(text or '')):
            self.delegated = True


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


def assistant_text(d):
    m = d.get('message')
    if isinstance(m, dict) and d.get('type') == 'assistant' and m.get('role', 'assistant') == 'assistant':
        c = m.get('content')
        return c if isinstance(c, str) else ' '.join(
            x.get('text', '') for x in c or [] if isinstance(x, dict) and x.get('type') == 'text')
    p = d.get('payload')
    if d.get('type') == 'response_item' and isinstance(p, dict) and p.get('type') == 'message' \
            and p.get('role') == 'assistant':
        return ' '.join(x.get('text', '') for x in p.get('content') or [] if isinstance(x, dict))
    return ''


def skills_in(text, cwd=None, roots=None):
    found = {m.group(1).lower() for m in SKILL_PATH.finditer(text or '')}
    if relative_skill(text, cwd, roots):
        found |= {m.group(1).lower() for m in REL_SKILL.finditer(text or '')}
    if 'skills' not in (text or '').lower():
        return found
    for root, name in LOCAL_SKILL.findall(text):
        if name.lower() not in found and relative_skill(text, root, roots) and os.path.isfile(
                os.path.join(root, 'skills', name, 'SKILL.md')):
            found.add(name.lower())
    return found


def read_jsonl(path, strict=False):
    if path.endswith('.zst'):
        from compression import zstd  # Python 3.14+
        f = zstd.open(path, 'rt', encoding='utf-8')
    else:
        f = open(path, encoding='utf-8')
    with f:
        return ace_io.records(f, strict)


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
    """Quoted bare filenames can be relative to a quoted folder in the same call."""
    lits = [x.strip() for x in QUOTED.findall(_subst(text, _js_consts(text)))]
    lits = [x for x in lits if len(x) > 2]
    if not any(x.lower().endswith(('.sql', '.cs')) for x in lits):
        return set()
    base = cwd or os.getcwd()
    full = [os.path.normpath(x if os.path.isabs(x) else os.path.join(base, x)) for x in lits]
    dirs = None
    out = set()
    for lit, p in zip(lits, full):
        if not lit.lower().endswith(('.sql', '.cs')):
            continue
        tries = [p]
        if not re.search(r'[\\/]', lit):
            if dirs is None:
                from itertools import islice
                dirs = list(islice(filter(os.path.isdir, full), 20))
            tries.extend(os.path.join(d, lit) for d in dirs)
        out.update(t for t in tries if os.path.isfile(t))
    return out


def changed_since(path, since, text):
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
    merged = {}
    for w in turn.writes:
        if not w['path']:
            continue
        key = os.path.normcase(os.path.abspath(w['path']))
        m = merged.setdefault(key, {'path': w['path'], 'body': '', 'added': False, 'hunks': [],
                                    'original': w['original'], 'whole': False, 'ok': False})
        m['ok'] = merge_ok(m['ok'], w.get('ok'))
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
    import difflib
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


Call = namedtuple('Call', 'index id name inp text codex')
Result = namedtuple('Result', 'index id text error raw codex')


def events(records, start=0, results=True, hint=False):
    """Ordered calls and results. Keep missing ids distinct from successful results."""
    for i in range(start, len(records)):
        d = records[i]
        kind = d.get('type')
        if kind == 'response_item' and isinstance(d.get('payload'), dict):
            p = d['payload']
            call = _codex_call(p)
            if call:
                name, text, inp = call
                yield Call(i, p.get('call_id'), name, inp, text, True)
            elif results and p.get('type') in ('function_call_output', 'custom_tool_call_output'):
                raw = p.get('output')
                text = raw if isinstance(raw, str) else json.dumps(raw, ensure_ascii=False)
                yield Result(i, p.get('call_id'), text, bool(p.get('is_error')), raw, True)
        elif kind in ('assistant', 'user') and isinstance(d.get('message'), dict):
            content = d['message'].get('content')
            for x in content if isinstance(content, list) else ():
                if not isinstance(x, dict):
                    continue
                inp = x.get('input')
                if kind == 'assistant' and x.get('type') == 'tool_use':
                    if hint and x.get('id'):
                        inp = inp or {}
                        if not isinstance(inp, dict):
                            raise ValueError('invalid tool input')
                    elif not isinstance(inp, dict):
                        continue
                    yield Call(i, x.get('id'), x.get('name') or '', inp, ' '.join(strings(inp)), False)
                elif results and kind == 'user' and x.get('type') == 'tool_result':
                    raw = x.get('content')
                    yield Result(i, x.get('tool_use_id'), ' '.join(strings(raw)), bool(x.get('is_error')), raw, False)


def call_skills(call, cwd, roots=None):
    found = skills_in(call.text, cwd, roots)
    if not call.codex and call.name == 'Skill':
        name = str(call.inp.get('skill', '')).lower()
        if name.startswith(('ace:', 'ace/')):
            found.add(name[4:])
    return found


def turn_calls(records, event, turn, codex, db_only):
    """Index results before judging calls. Session reads and this turn's writes have different boundaries."""
    cwd, start, by_id, last = event.get('cwd'), None, None, 0
    contexts, roots = [], {}
    for i, d in enumerate(records):
        if not codex:
            if isinstance(d.get('message'), dict) and _claude_real_user(d):
                last = i
            continue
        kind = d.get('type')
        p = d.get('payload') if isinstance(d.get('payload'), dict) else {}
        if (kind == 'session_meta' and not cwd) or (kind == 'turn_context' and p.get('cwd')):
            cwd = p.get('cwd')
            contexts.append((i, cwd))
        elif kind == 'event_msg' and p.get('type') == 'task_started':
            start = i
            if event.get('turn_id') and p.get('turn_id') == event['turn_id']:
                by_id = i
        elif kind == 'response_item' and p.get('type') == 'message' and p.get('role') == 'user' and _codex_user(p):
            last = i
    start = by_id if by_id is not None else (start if start is not None else last)
    if start <= last < len(records):
        turn.request = user_message(records[last])
    calls, results = [], {}
    before, writing = set(), False
    folder = event.get('cwd')
    contexts.reverse()  # match each skill read to the cwd active when it occurred
    for c in events(records, start if db_only else 0):
        if c.codex != codex:
            continue
        if isinstance(c, Result):
            if c.index >= start and c.id:
                if db_only and (c.raw is None or not c.text.strip()):
                    continue  # a result envelope without output cannot prove a definition read
                results[c.id] = c.text, c.error
            continue
        current = c.index >= start
        patches = patches_in(c.text) if current and codex and not db_only else []
        if current:
            calls.append((c, patches))
        if db_only:
            continue
        while contexts and contexts[-1][0] <= c.index:
            _, folder = contexts.pop()
        turn.skills |= call_skills(c, folder, roots)
        docs = docs_in(c.text, folder, roots)
        turn.docs |= docs
        if codex:
            if re.search(r'\b(?:Get-Content|cat|ReadAllText|read_file)\b', c.text, re.I):
                turn.caller_paths.extend(x for x in mentioned_files(c.text, folder) if x.lower().endswith('.cs'))
            writing |= current and bool(SHELL_WRITE.search(c.text) or any(
                (f['path'] or '').lower().endswith(('.sql', '.cs')) for f in patches))
        else:
            path = str(c.inp.get('file_path') or '')
            if c.name == 'Read' and path.lower().endswith('.cs'):
                turn.caller_paths.append(source_path(path, folder))
            writing |= current and c.name in EDIT_TOOLS and path.lower().endswith(('.sql', '.cs'))
        if not writing:
            before |= docs if folder == cwd else docs_in(c.text, cwd, roots)
    turn.docs_before_write = before
    return start, cwd, calls, results


EDIT_TOOLS = ('Write', 'Edit', 'MultiEdit')


def claude_turn(records, event, db_only=False):
    return build_turn(records, event, False, db_only)


def codex_turn(records, event, db_only=False):
    return build_turn(records, event, True, db_only)


def build_turn(records, event, codex, db_only):
    turn = Turn()
    start, cwd, calls, results = turn_calls(records, event, turn, codex, db_only)
    shell, edits, seen = {}, {}, {}
    for c, patches in calls:
        name, inp, text = c.name, c.inp, c.text
        out, error = results.get(c.id, (None, False))
        queries = []
        if may_query(name):
            from ace_db_guard import sql_calls
            data = {'tool_name': name, 'tool_input': inp, 'cwd': cwd}
            queries = [q for q, _, _ in sql_calls(data) if isinstance(q, str)]
        if db_only and not queries:
            continue
        ok = result_ok(out, error)
        if queries:
            turn.add_db(queries, ok)
        if db_only:
            continue
        turn.add_tool(name, text, ok)
        if codex:
            for f in patches:
                path = source_path(f['path'], cwd) if f['path'] else None
                turn.add_write(path, f['body'], added=f['added'], hunks=f['hunks'], ok=write_ok(out, error))
            if re.search(r'WriteAllText|Set-Content|Out-File|Add-Content|Copy-Item|Move-Item', text):
                for p in mentioned_files(text, cwd):
                    shell.setdefault(os.path.normcase(p), (p, text))
        elif name in ('Bash', 'PowerShell') and SHELL_WRITE.search(str(inp.get('command', ''))):
            turn.shell_writes = True
        elif name in EDIT_TOOLS and inp.get('file_path'):
            path = str(inp['file_path'])
            key = os.path.normcase(os.path.abspath(path))
            body = ' '.join(strings({k: v for k, v in inp.items() if k != 'file_path'}))
            edits[key] = edits.get(key, 0) + 1
            applied = write_ok(out, error)
            if key in seen:
                w = seen[key]
                w['body'] += '\n' + body
                w['ok'] = merge_ok(w['ok'], applied)
            elif len(turn.writes) < MAX_WRITES:
                turn.add_write(path, body, ok=applied)
                seen[key] = turn.writes[-1]
    if db_only:
        return turn
    window = records[start:]
    turn.finals.append(str(event.get('last_assistant_message') or ''))
    final = ''
    for d in window:
        p = d.get('payload')
        if codex and d.get('type') == 'event_msg' and isinstance(p, dict) and p.get('type') == 'task_complete':
            final = p.get('last_agent_message') or final
        if d.get('type') == ('response_item' if codex else 'assistant'):
            text = assistant_text(d)
            if text.strip():
                turn.answers.append(text)
                final = text
    if final or codex:
        turn.finals.append(final)
    if codex:
        p = window[0].get('payload') if window else None
        since = p.get('started_at') if isinstance(p, dict) else None
        known = {os.path.normcase(os.path.abspath(w['path'])) for w in turn.writes if w['path']}
        for key, (path, text) in shell.items():
            if key not in known and isinstance(since, (int, float)) and changed_since(path, since, text):
                turn.add_write(path)
        return finish_originals(turn)
    turn.subagent = bool(event.get('agent_transcript_path') or event.get('agent_id'))
    turn.finals += [str(c.inp.get('message', '')) for c, _ in calls if c.name == 'SubagentHandback'][-1:]
    originals, patched, patch_groups, created = {}, {}, {}, set()
    for d in window:
        if d.get('type') not in ('user', 'assistant') or not isinstance(d.get('message'), dict):
            continue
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
    for w in turn.writes:  # the changed lines, only when every edit of the file reported its hunks
        key = os.path.normcase(os.path.abspath(w['path'])) if w['path'] else None
        orig = originals.get(key)
        if isinstance(orig, str):
            w['original'] = orig.replace('\r\n', '\n')
        n, lines = patched.get(key, (0, None))
        if key in created:
            w['added'] = True
        elif lines is not None and n == edits.get(key):
            w['patch_lines'] = lines
            if w['original'] is None:
                w['numbered_hunks'] = patch_groups[key]
                w['original'] = undo_structured_patch(read_file(w['path']), w['numbered_hunks'])
    return turn


# ---------------------------------------------------------------- Codex

def _codex_user(p):
    texts = [x.get('text', '') for x in p.get('content') or [] if isinstance(x, dict)
             and x.get('type') in ('input_text', 'text')]
    return any(t.strip() and not NOT_USER.match(t) for t in texts)


def _codex_call(p):
    name = p.get('name') or ''
    kind = p.get('type')
    if kind == 'function_call':
        raw = p.get('arguments') or ''
        text = str(raw)
        try:
            inp = json.loads(raw or '{}')
        except (TypeError, ValueError):
            inp = text
        if isinstance(inp, dict) and text.lstrip().startswith('{'):
            text = '\n'.join(strings(inp))
        return name, text, inp
    if kind == 'custom_tool_call':
        text = str(p.get('input') or '')
    elif kind == 'local_shell_call':
        name, text = 'shell', ' '.join(strings(p.get('action')))
    else:
        return None
    return name, text, text
