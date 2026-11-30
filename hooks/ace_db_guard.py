"""Guard SQL batches on Claude Code, Codex and Antigravity without connecting to a database."""
import json
import os
import re
import stat
import sys

sys.dont_write_bytecode = True
import ace_hosts

CONFIG = os.environ.get('ACE_CONFIG') or os.path.join(os.path.expanduser('~'), '.claude', 'ace', 'config.json')
BAD_EVENT = '[ACE] Blocked: could not read the SQL tool event.'
BAD_CONFIG = '[ACE] Blocked: could not read the protected database configuration.'
BAD_SQL = '[ACE] Blocked: could not classify the SQL batch.'
BAD_TARGET = '[ACE] Blocked: could not verify the target of a potentially writing SQL batch.'
SHELL_SQL = re.compile(r'(?:sqlcmd(?:\.exe)?|Invoke-Sqlcmd)', re.I)
SHELL_PART = re.compile(r"""'(?:''|[^'])*'|"(?:`.|\\"|""|[^"])*"|[^\s'"#;|&{}()]+""")
SHELL_WORD = re.compile(r"""#[^\r\n]*|&&|\|\||[;|&\r\n{}()]|(?:%s)+|['"]""" % SHELL_PART.pattern)
SQLCMD_FLAGS = {'d': 'database', 'S': 'server', 'Q': 'query', 'q': 'query', 'i': 'file', 'v': 'variable'}
INVOKE_FLAGS = {'database': 'database', 'serverinstance': 'server', 'query': 'query', 'inputfile': 'file',
                'variable': 'variable', 'connectionstring': 'connectionstring'}
SHELL_END = {';', '|', '||', '&&', '&', '\r', '\n', '{', '}', '(', ')'}
SHELL_WRAPPERS = {'cmd': {'/c', '/k'}, 'powershell': {'-c', '-command'}, 'pwsh': {'-c', '-command'}}
SHELL_CWD = {'cd', 'chdir', 'pushd', 'popd', 'set-location', 'push-location', 'pop-location', 'sl'}
SHELL_TOOLS = {'bash', 'powershell', 'shell', 'exec', 'exec_command', 'run_command', 'terminal', 'shell_command'}
SQL_TOOLS = re.compile(r'(?:^|[.:_])(?:mssql|run_sql|execute_sql|sql_query)(?:[.:_]|$)', re.I)
MCP_WRAPPER = re.compile(r'\btools\.mcp__\w*(?:mssql|run_sql|execute_sql|sql_query)\w*\s*\(', re.I)
MUTATION = set('INSERT UPDATE DELETE MERGE TRUNCATE DROP ALTER CREATE GRANT REVOKE DENY UPDATETEXT '
               'WRITETEXT BULK BACKUP RESTORE DBCC RECONFIGURE KILL SEND RECEIVE'.split())
READ_PROCS = {'SP_HELPTEXT', 'SP_HELP', 'SP_HELPINDEX', 'SP_HELPSTATS', 'SP_COLUMNS', 'SP_TABLES',
              'SP_DESCRIBE_FIRST_RESULT_SET', 'SP_XML_PREPAREDOCUMENT', 'SP_XML_REMOVEDOCUMENT'}
READ_TOOLS = {'connect_database', 'disconnect_database', 'connection_status', 'list_database', 'list_databases',
              'list_schema_objects', 'describe_table', 'describe_table_columns', 'get_schema', 'get_table_data',
              'read_table_rows'}
HEAD = {'SELECT', 'WITH', 'DECLARE', 'SET', 'IF'}
TOKEN = re.compile(r"(?P<string>N?'(?:''|[^'])*')|(?P<identifier>\[(?:\]\]|[^\]])*\]|\"(?:\"\"|[^\"])*\")"
                   r"|(?P<word>[\w@#$]+)|(?P<symbol>[.,;()*+=<>!~%/&|^?:-])", re.I)
COMMENT_EDGE = re.compile(r'/\*|\*/')
NEWLINE = re.compile(r'[\r\n]')


def protected():
    try:
        with open(CONFIG, encoding='utf-8-sig') as f:
            cfg = json.load(f)
    except FileNotFoundError:
        return []
    keys = cfg.get('protected_db', []) if isinstance(cfg, dict) else None
    if not isinstance(keys, list) or any(not isinstance(k, str) or not k.strip() for k in keys):
        raise ValueError('protected_db must be a list of connection names')
    return [k.strip() for k in keys]


def tokens(query, strict=True):
    """Scan comments (including nested blocks), literals and identifiers in source order."""
    pos, depth, out = 0, 0, []
    while pos < len(query):
        if query[pos].isspace():
            pos += 1
        elif query.startswith('--', pos):
            newline = NEWLINE.search(query, pos + 2)
            pos = newline.start() if newline else len(query)
        elif query.startswith('/*', pos):
            nested, pos = 1, pos + 2
            while nested:
                end = COMMENT_EDGE.search(query, pos)
                if end is None:
                    if strict:
                        raise ValueError('unclosed comment')
                    return out
                pos = end.end()
                nested += 1 if end.group() == '/*' else -1
        else:
            m = TOKEN.match(query, pos)
            if m is None:
                if strict:
                    raise ValueError('unrecognized SQL token')
                if query[pos] in "'[\"":
                    break  # the remainder may be an unclosed literal or identifier
                out.append(('unknown', query[pos]))
                pos += 1
                continue
            kind, value = m.lastgroup, m.group()
            if kind == 'symbol' and value == '(':
                depth += 1
            elif kind == 'symbol' and value == ')':
                depth -= 1
                if strict and depth < 0:
                    raise ValueError('unbalanced parentheses')
            out.append((kind, value))
            pos = m.end()
    if strict and depth:
        raise ValueError('unbalanced parentheses')
    return out


def sql_effect(query, level=0):
    """Return read, write, or unknown. Only a literal read-only dynamic batch is exempt."""
    parts = tokens(query)
    words = [val.upper() if kind in ('word', 'symbol') else '' for kind, val in parts]
    first = next((i for i, w in enumerate(words) if w != ';'), len(words))
    if first == len(words):
        return 'read'
    if ({'USE', 'OPENQUERY', 'OPENROWSET', 'OPENDATASOURCE'}.intersection(words) or ':' in words[:first + 1]
            or ('AT' in words and ('EXEC' in words or 'EXECUTE' in words))):
        return 'unknown'  # the SQL can change the connection context
    for i, w in enumerate(words):
        if w in MUTATION and not (w == 'UPDATE' and i and words[i - 1] == 'FOR'):
            return write_effect(parts)
        if w == 'INTO':
            return write_effect(parts)  # SELECT INTO also creates an object
        if w not in ('EXEC', 'EXECUTE'):
            continue
        j = i + 1
        if j < len(words) and words[j].startswith('@') and words[j + 1:j + 2] == ['=']:
            j += 2  # return status assignment
        if words[j:j + 1] == ['(']:
            if (level >= 4 or words[j + 2:j + 3] != [')'] or len(parts) <= j + 1
                    or parts[j + 1][0] != 'string'):
                return write_effect(parts)
            effect = literal_effect(parts[j + 1][1], level)
            if effect != 'read':
                return effect
            continue
        name = []
        while j < len(parts) and parts[j][0] in ('word', 'identifier'):
            name.append(parts[j][1].strip('[]"').upper())
            j += 1
            if words[j:j + 1] != ['.']:
                break
            j += 1
        if not name or any(n.startswith('@') for n in name):
            return write_effect(parts)
        if len(name) > 2:
            return 'unknown'  # includes DB/server-qualified procedure calls
        if name[:-1] not in ([], ['SYS'], ['DBO']):
            return write_effect(parts)  # a custom schema can own a different procedure
        if name[-1] in READ_PROCS:
            continue
        if name[-1] != 'SP_EXECUTESQL' or level >= 4:
            return write_effect(parts)
        if words[j:j + 2] == ['@STMT', '=']:
            j += 2
        if len(parts) <= j or parts[j][0] != 'string' or words[j + 1:j + 2] not in ([], [','], [';']):
            return write_effect(parts)
        effect = literal_effect(parts[j][1], level)
        if effect != 'read':
            return effect
    if words[first] not in HEAD | {'EXEC', 'EXECUTE'}:
        return 'unknown'  # includes implicit procedure invocation
    for i, w in enumerate(words[:-1]):
        if w in (';', 'GO') and words[i + 1] not in HEAD | {'EXEC', 'EXECUTE', ';', 'GO'}:
            return 'unknown'
    return 'read'


def literal_effect(literal, level):
    return sql_effect(literal[literal.index("'") + 1:-1].replace("''", "'"), level + 1)


def write_effect(parts):
    return 'unknown' if next(batch_targets(parts), None) is not None else 'write'


def explicit_targets(query):
    """Find named targets even if syntax elsewhere prevented classification."""
    yield from batch_targets(tokens(query, strict=False))


def batch_targets(parts):
    # XML column methods (alias.column.value(...), etc.) are not multipart DB objects.
    dot = ('symbol', '.')
    identifiers = {'word', 'identifier'}
    xml_methods = {'VALUE', 'QUERY', 'EXIST', 'NODES', 'MODIFY'}
    words = [value.upper() if kind in ('word', 'symbol') else '' for kind, value in parts]
    object_heads = MUTATION | {'TABLE', 'INTO', 'FROM', 'JOIN', 'EXEC', 'EXECUTE', 'REFERENCES',
                               'PROC', 'PROCEDURE', 'VIEW', 'FUNCTION', 'SYNONYM'}
    object_starts = set()
    ddl_on = False
    for j, word in enumerate(words):
        if word in ('INDEX', 'TRIGGER') and any(w in ('CREATE', 'ALTER') for w in words[max(0, j - 3):j]):
            ddl_on = True
        elif word in ('SELECT', 'JOIN', ';', 'GO'):
            ddl_on = False
        if word not in object_heads and not (word == 'ON' and ddl_on):
            continue
        first = j + 1
        if words[first:first + 1] == ['TOP']:
            first += 1
            if words[first:first + 1] == ['(']:
                nesting = 1
                first += 1
                while first < len(words) and nesting:
                    nesting += (words[first] == '(') - (words[first] == ')')
                    first += 1
            else:
                first += 1
            if words[first:first + 1] == ['PERCENT']:
                first += 1
        elif (word in ('EXEC', 'EXECUTE') and first < len(words) and words[first].startswith('@')
              and words[first + 1:first + 2] == ['=']):
            first += 2
        object_starts.add(first)
    i = 0
    while i < len(parts):
        kind, word = parts[i]
        i += 1
        if kind not in identifiers:
            continue
        if kind == 'word' and word.upper() == 'USE' and i < len(parts) and parts[i][0] in identifiers:
            yield parts[i][1].strip('[]"')
        start = i - 1
        name = [word.strip('[]"')]
        while parts[i:i + 1] == [dot]:
            i += 1
            if i < len(parts) and parts[i][0] in identifiers:
                name.append(parts[i][1].strip('[]"'))
                i += 1
            elif parts[i:i + 1] == [dot]:
                name.append('')
            else:
                break
        if len(name) < 3:
            continue
        if (len(name) == 3 and name[1] and words[i - 1] in xml_methods and words[i:i + 1] == ['(']
                and start not in object_starts):
            continue
        yield from name[:-2]


def server_of(name):
    if name.startswith('mcp__') and name.count('__') >= 2:
        return name.split('__')[1]
    if re.fullmatch(r'(?:mssql_\w+|run_sql\w*|execute_sql\w*|sql_query\w*)', name, re.I) and not re.search(
            r'_mssql_', name, re.I):
        return ''
    m = re.match(r'^(?:mcp[_:.]+)?(.+?)[._:]+(mssql_\w+|run_sql\w*|execute_sql\w*|sql_query\w*)$', name, re.I)
    return m.group(1) if m else ''


def input_value(inp, names):
    return next((inp[k] for k in inp if k.lower() in names), None) if isinstance(inp, dict) else inp


def shell_value(word):
    return ''.join(part[1:-1].replace(part[0] * 2, part[0]).replace(r'\"', '"')
                   if part.startswith('"') else part[1:-1].replace("''", "'")
                   if part.startswith("'") else part for part in SHELL_PART.findall(word))


def shell_expands(word, cmdline):
    return bool((cmdline and re.search(r'%[^%\s]+%', word)) or any(
        not part.startswith("'") and re.search(r'[$`]', part) for part in SHELL_PART.findall(word)))


def shell_input(path, cwd):
    """Read literal, local SQL input without opening a pipe, device or network path."""
    if not path or path.startswith(('//', '\\\\')) or re.search(r'[$%`{},]', path):
        return None
    if cwd is False and not os.path.isabs(path):
        return None  # the preceding shell command may have changed the relative base
    path = os.path.join(cwd or '', path)
    if path.startswith(('//', '\\\\')):
        return None
    try:
        if not stat.S_ISREG(os.stat(path).st_mode):
            return None
        with open(path, 'rb') as f:
            data = f.read(4 * 1024 * 1024 + 1)
        if len(data) <= 4 * 1024 * 1024:
            if data.startswith((b'\xff\xfe', b'\xfe\xff')):
                return data.decode('utf-16')
            try:
                return data.decode('utf-8-sig')
            except UnicodeError:
                return data.decode('cp949')
    except (OSError, UnicodeError, ValueError):
        return None


def shell_sql(cmd, cwd=None, depth=0, cmdline=False):
    """Yield SQL client invocations, not mentions in arguments or comments."""
    if not SHELL_SQL.search(cmd):
        return
    if depth >= 8:
        yield None, [], True
        return
    words = []
    for match in SHELL_WORD.finditer(cmd):
        word = match.group()
        if word not in SHELL_END and not word.startswith('#'):
            words.append(word)
            continue
        if words:
            if words[0].lower() in SHELL_CWD:
                cwd = False
            else:
                yield from shell_sql_command(words, cwd, depth, cmdline)
            words = []
    if words:
        yield from shell_sql_command(words, cwd, depth, cmdline)


def shell_sql_command(words, cwd, depth, cmdline):
    executable = re.split(r'[/\\]', shell_value(words[0]))[-1].lower().removesuffix('.exe')
    if executable in SHELL_WRAPPERS:
        for i, word in enumerate(words[1:], 1):
            if word.lower() in SHELL_WRAPPERS[executable]:
                rest = words[i + 1:]
                if rest:
                    command = ' '.join(rest)
                    expands = False
                    if len(rest) == 1 and rest[0].startswith(("'", '"')):
                        expands = shell_expands(rest[0], cmdline)
                        command = shell_value(rest[0])
                    elif executable == 'cmd' and rest[0].startswith('"') and (
                            rest[0].startswith('""') or not rest[0].endswith('"')):
                        command = command[1:].removesuffix('"')  # cmd's additional outer quotes
                    for query, candidates, ambiguous in shell_sql(command, cwd, depth + 1, executable == 'cmd'):
                        yield (None, candidates, True) if expands else (query, candidates, ambiguous)
                break
        return
    if not SHELL_SQL.fullmatch(executable):
        return
    values, opaque, ambiguous = {}, False, False
    native = executable == 'sqlcmd'
    j = 1
    while j < len(words):
        word = words[j]
        j += 1
        if not word.startswith('-'):
            continue
        if native:
            flag, arg = SQLCMD_FLAGS.get(word[1:2]), word[2:]
            bound = bool(arg)
        else:
            option, colon, arg = word[1:].partition(':')
            flag, bound = INVOKE_FLAGS.get(option.lower()), bool(colon)
        if flag is None:
            continue
        if not bound and j < len(words) and not words[j].startswith('-'):
            arg = words[j]
            j += 1
        if not arg or flag in values or flag in ('variable', 'connectionstring'):
            opaque |= flag in ('query', 'file', 'variable', 'connectionstring')
            ambiguous |= flag in ('database', 'server', 'connectionstring')
        values[flag] = arg
    candidates = []
    for flag in ('server', 'database'):
        value = shell_value(values.get(flag, '')).strip()
        if re.search(r'[$%`{}]', value):
            ambiguous = True
        elif value:
            candidates.append(value)
        elif flag == 'database':
            ambiguous = True  # server alone does not identify the login's default database
    if native and 'server' not in values:
        candidates.append('localhost')
    query = values.get('query', '')
    if shell_expands(query, cmdline):
        opaque = True
    query = shell_value(query)
    if 'file' in values:
        body = shell_input(shell_value(values['file']), cwd)
        if body is None:
            opaque = True
        else:
            query = '\n'.join(q for q in (query, body) if q)
    if re.search(r'^\s*(?::(?:r|connect)\b|!!)|\$\(', query, re.I | re.M):
        ambiguous = opaque = True  # SQLCMD may include new commands or change connections
    yield None if opaque else query or None, candidates, ambiguous


RUN = re.compile(r'(?<![가-힣])(?:실행|반영|적용|커밋|수정|업데이트|삭제|변경)\s*(?:해(?!도|야|보면)|하세요|시켜)'
                 r'|(?<![가-힣])지워(?:\s*줘)?|\b(?:DELETE|UPDATE|INSERT|ALTER)\s+해'
                 r'|(?<![가-힣])돌려\s*서\s*반영'
                 r'|(?:^|[.!;\n]\s*)(?:please\s+)?(?:execute|apply|commit)\b', re.I)
NO_RUN = re.compile(r'하지\s*(?:는\s*)?(?:말|마|않)|말고|돌리지|(?:실행|반영|적용|커밋)\s*(?:은|는)?\s*'
                    r'(?:전\b|금지|없이|말|마|않)|건드리지\s*(?:는\s*)?(?:마|말|않)|(?<![가-힣])안\s*해'
                    r'|(?<![가-힣])안\s*(?:실행|반영|적용|커밋|수정|삭제|변경|지워)'
                    r'|(?:있|없|되|나오|맞)(?:으)?면|나중에|확인\s*만|결과(?:를)?\s*(?:만\s*)?돌려'
                    r'|(?:문|쿼리|구문|스크립트|SQL|코드)\s*(?:을|를|만)?\s*(?:줘|주세|줄래|달라|짜\s*줘|보여)'
                    r'|(?:파일|소스|코드|화면)\s*(?:을|를|만)?\s*(?:수정|변경|삭제|업데이트|지워)'
                    r'|(?<![가-힣])(?:텍스트|조회|SELECT)\s*만|\b(?:do not|don.t|never)\b', re.I)
DB_PARTICLE = r'(?:에(?:서)?|으로|로|만|을|도|은|는)'
DB_NAME = r'[\w.-]+(?:[ \t]+[\w.-]+)*'
QUOTED_DB = re.compile(r"""(?:`(%s)`|"(%s)"|'(%s)'|“(%s)”|‘(%s)’|\[(%s)\])""" % ((DB_NAME,) * 6))
TARGET_CONTEXT = re.compile(r'\s*(?:(?:DB|서버)\s*)?' + DB_PARTICLE + r'|\s+(?:DB|서버)(?!\w)', re.I)
DESTINATION = r'(?:에서|에|으로|로)'
OTHER_TARGET = re.compile(r'(?<![\w§])(?:(?P<quoted>§' + DB_NAME + r'§)|(?P<bare>[A-Z0-9][A-Z0-9_.-]*))'
                          r'\s*(?:(?P<label>DB|서버)\s*(?P<labeled>' + DESTINATION + r')?'
                          r'|(?P<particle>' + DESTINATION + r'))(?![\w§])', re.I)


def allows_text(last, key):
    names = (r'(?<![\w])(?:' + re.escape(key).replace('_', r'[_ ]') + r'|live)(?![A-Za-z0-9_])'
             r'|(?<![가-힣])운영(?=$|[\s,.!?]|' + DB_PARTICLE + r'|DB)')
    if ace_hosts.NOT_USER.match(last):
        return False

    def mark_target(m):
        name = next(x for x in m.groups() if x)
        if TARGET_CONTEXT.match(last, m.end()):
            return '§' + name + '§'
        if re.search(r'\s(?:DB|서버)$', name, re.I):
            return '§' + name + '§ DB'
        return m.group()

    last = ace_hosts.unquoted(QUOTED_DB.sub(mark_target, last))
    if NO_RUN.search(last) or '?' in last or '？' in last or not any(
            RUN.search(clause) and re.search(names, clause, re.I)
            for clause in re.split(r'(?<=[.!;])\s+|\n', last)):
        return False
    if re.search(r'(?:테스트|개발|검증|스테이징)\s*(?:(?:DB|서버)\s*)?' + DESTINATION, last, re.I):
        return False
    matches = list(re.finditer(names, last, re.I))
    for other in OTHER_TARGET.finditer(last):
        start, end = other.span('quoted' if other['quoted'] else 'bare')
        name = last[start:end].strip('§')
        if other['quoted']:
            start, end = start + 1, end - 1
        if any(m.start() <= start and m.end() >= end for m in matches):
            continue
        nearby = [last[m.end():start].strip(' §') for m in matches if m.end() <= start]
        if name.upper() in ('DB', '서버') and '' in nearby:
            continue
        particle = other['particle']
        column = re.search(r'(?<!\w)([A-Z_][A-Z0-9_.]*)[을를]\s+$', last[:start].rstrip('§'), re.I)
        if particle in ('로', '으로') and column and column[1].upper() != 'DB':
            continue  # a value in “<column>을/를 <value>로 변경”
        if (not (other['quoted'] or other['label'])
                and (particle == '에서' and re.fullmatch(r'[A-Z_][\w.]*T', name, re.I)
                     or particle in ('로', '으로') and re.fullmatch(r'(?:\w+\.)?SP_[\w.]+', name, re.I))
                and any(re.fullmatch(r'(?:(?:DB|서버)\s*)?' + DB_PARTICLE + r'?', s, re.I) for s in nearby)):
            continue  # the object within a just-named protected database
        return False
    return True


def user_allows(data, key):
    if isinstance(data.get('_last_user'), str):
        return allows_text(data['_last_user'], key)
    path = os.path.expanduser(str(data.get('transcript_path') or ''))
    if not path or not os.path.isfile(path):
        return False
    from ace_hints import tail_records
    try:
        records = ace_hosts.read_jsonl(path, strict=True) if path.endswith('.zst') else tail_records(path, strict=True)
    except (OSError, ValueError, ImportError):
        return False
    last = next((s for record in reversed(records) if (s := ace_hosts.user_message(record).strip())), '')
    return allows_text(last, key)


def sql_calls(data):
    """Normalize SQL MCP calls and shell invocations to (query, target candidates, ambiguous target)."""
    name = str(data.get('tool_name') or '')
    inp = data.get('tool_input')
    server = server_of(name)
    if SQL_TOOLS.search(name) or (server and 'mssql' in server.lower()):
        tool = name.lower().rsplit('mssql_', 1)[-1]
        if tool in READ_TOOLS:
            return
        if tool in ('execute_procedure', 'execute_stored_procedure'):
            proc = input_value(inp, {'procedurename', 'procedure_name'})
            schema = input_value(inp, {'schemaname', 'schema_name'}) or 'dbo'
            query = ('EXEC ' + schema + '.' + proc if all(
                isinstance(x, str) and re.fullmatch(r'[A-Za-z_][A-Za-z0-9_]*', x) for x in (schema, proc)) else None)
        else:
            query = input_value(inp, {'query', 'sql', 'statement'})
        yield query, [server] if server else [], not server
    elif name.lower().split('.')[-1] in SHELL_TOOLS or name.lower().split('__')[-1] in SHELL_TOOLS:
        cmd = input_value(inp, {'command', 'commandline', 'command_line', 'cmd', 'code'})
        if not isinstance(cmd, str):
            return
        if name.lower().split('.')[-1] == 'exec' and MCP_WRAPPER.search(cmd):
            yield None, [], True
        cwd = input_value(inp, {'cwd', 'workdir', 'workingdirectory', 'working_directory'}) if isinstance(inp, dict) else None
        cwd = cwd or data.get('cwd')
        shell = inp.get('shell') if isinstance(inp, dict) else None
        cmdline = isinstance(shell, str) and re.split(r'[/\\]', shell)[-1].lower() in ('cmd', 'cmd.exe')
        yield from shell_sql(cmd, cwd if isinstance(cwd, str) else None, cmdline=cmdline)


def decide(data):
    if not data.get('tool_name'):
        return BAD_EVENT
    for query, candidates, ambiguous in sql_calls(data):
        try:
            effect = sql_effect(query) if isinstance(query, str) and query.strip() else None
        except (ValueError, RecursionError):
            effect = None
        if effect == 'read':
            continue
        try:
            keys = protected()
        except (OSError, ValueError):
            return BAD_CONFIG  # no reliable list to rule out a protected target
        if not keys:
            continue
        if effect in (None, 'unknown') and isinstance(query, str):
            candidates += list(explicit_targets(query))
        matched = {k for k in keys for c in candidates
                   if c.lower() == k.lower() or c.lower().endswith('_' + k.lower())}
        if not matched and not ambiguous:
            continue
        if effect is None:
            return BAD_SQL
        if effect == 'unknown' or ambiguous or len(matched) != 1:
            return BAD_TARGET
        key = next(iter(matched))
        if not user_allows(data, key):
            return '[ACE] Blocked: the latest user message does not explicitly authorize a write to %s.' % key
    return None


def main(argv):
    host = argv[argv.index('--host') + 1] if '--host' in argv[:-1] else 'auto'
    reason = None
    if os.environ.get('ACE_HOOK', '').strip().lower() != 'off':
        try:
            data = json.loads(sys.stdin.buffer.read().decode('utf-8-sig'))
            if not isinstance(data, dict):
                raise ValueError('expected a hook event')
            if host == 'antigravity':
                import ace_antigravity
                data = ace_antigravity.ag_guard_event(data)
            reason = decide(data)
        except Exception:
            reason = BAD_EVENT
    if host == 'antigravity':
        import ace_antigravity
        sys.stdout.write(ace_antigravity.ag_answer(reason))
        return 0
    if reason:
        sys.stderr.buffer.write(reason.encode('utf-8'))
        return 2
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
