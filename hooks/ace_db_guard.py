"""Guard SQL batches on Claude Code, Codex and Antigravity without connecting to a database."""
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import sys
import tempfile
import time
from dataclasses import dataclass
from urllib.parse import unquote, urlsplit

sys.dont_write_bytecode = True

CONFIG = os.environ.get('ACE_CONFIG') or os.path.join(os.path.expanduser('~'), '.claude', 'ace', 'config.json')
HUB_DIR = Path(os.environ.get('ACE_DBHUB_DIR') or Path.home() / '.claude' / 'ace' / 'dbhub')
TTL = 300
BAD_EVENT = '[ACE] Blocked: could not read the SQL tool event.'
BAD_CONFIG = '[ACE] Blocked: could not read the protected database configuration.'
BAD_SQL = '[ACE] Blocked: could not classify the SQL batch.'
BAD_TARGET = '[ACE] Blocked: could not verify the target of a potentially writing SQL batch.'
SHELL_SQL = re.compile(r'(?:sqlcmd|Invoke-Sqlcmd|Invoke-DbaQuery|mssql-cli|osql|bcp)(?:\.exe)?', re.I)
SHELL_PART = re.compile(r"""'(?:''|[^'])*'|"(?:`.|\\"|""|[^"])*"|[^\s'"#;|&{}()]+""")
SHELL_WORD = re.compile(r"""#[^\r\n]*|&&|\|\||[;|&\r\n{}()]|(?:%s)+|['"]""" % SHELL_PART.pattern)
SQLCMD_FLAGS = {'d': 'database', 'S': 'server', 'Q': 'query', 'q': 'query', 'i': 'file', 'v': 'variable'}
INVOKE_FLAGS = {'database': 'database', 'serverinstance': 'server', 'query': 'query', 'inputfile': 'file',
                'variable': 'variable', 'connectionstring': 'connectionstring'}
SHELL_END = {';', '|', '||', '&&', '\r', '\n', '{', '}', '(', ')'}
SHELL_WRAPPERS = {'cmd': {'/c', '/k'}, 'powershell': {'-c', '-command'}, 'pwsh': {'-c', '-command'},
                  'bash': {'-c', '-lc', '-cl'}, 'sh': {'-c', '-lc', '-cl'}}
SHELL_CWD = {'cd', 'chdir', 'pushd', 'popd', 'set-location', 'push-location', 'pop-location', 'sl'}
SHELL_TOOLS = {'bash', 'powershell', 'shell', 'exec', 'exec_command', 'run_command', 'terminal', 'shell_command'}
SQL_TOOLS = re.compile(r'(?:mssql_\w+|(?:run|execute)_sql(?:_query|_statement)?|sql_query|execute_query|'
                       r'execute_(?:stored_)?procedure)', re.I)
MCP_WRAPPER = re.compile(r'\btools\.(mcp__\w+)\s*\(', re.I)
MUTATION = set('INSERT UPDATE DELETE MERGE TRUNCATE DROP ALTER CREATE GRANT REVOKE DENY UPDATETEXT '
               'WRITETEXT BULK BACKUP RESTORE DBCC RECONFIGURE KILL SEND RECEIVE ENABLE DISABLE '
               'NEXT CHECKPOINT SHUTDOWN'.split())
READ_PROCS = {'SP_HELPTEXT', 'SP_HELP', 'SP_HELPINDEX', 'SP_HELPSTATS', 'SP_COLUMNS', 'SP_TABLES',
              'SP_DESCRIBE_FIRST_RESULT_SET', 'SP_XML_PREPAREDOCUMENT', 'SP_XML_REMOVEDOCUMENT'}
READ_TOOLS = {'connect_database', 'disconnect_database', 'connection_status', 'list_database', 'list_databases',
              'list_schema_objects', 'describe_table', 'describe_table_columns', 'get_schema', 'get_table_data',
              'read_table_rows'}
ROW_TOOLS = {'get_table_data', 'read_table_rows'}
QUERY_TOOLS = {'run_sql_query', 'execute_query'}
PROC_TOOLS = {'execute_procedure', 'execute_stored_procedure'}
HEAD = {'SELECT', 'WITH', 'DECLARE', 'SET', 'IF', 'ELSE', 'USE', 'BEGIN', 'END', 'COMMIT', 'ROLLBACK',
        'GO', 'PRINT', 'RETURN', 'THROW', 'RAISERROR'}
TOKEN = re.compile(r"(?P<string>N?'(?:''|[^'])*')|(?P<identifier>\[(?:\]\]|[^\]])*\]|\"(?:\"\"|[^\"])*\")"
                   r"|(?P<word>[\w@#$]+)|(?P<symbol>[.,;()*+=<>!~%/&|^?:-])", re.I)
COMMENT_EDGE = re.compile(r'/\*|\*/')
NEWLINE = re.compile(r'[\r\n]')


@dataclass
class Target:
    alias: str = ''
    server: str = ''
    database: str = ''
    tool: str = ''
    arguments: object = None
    hub: bool = False


def registry():
    try:
        with (HUB_DIR / 'connections.json').open(encoding='utf-8-sig') as f:
            conf = json.load(f)
    except FileNotFoundError:
        return {}
    if not isinstance(conf, dict) or not isinstance(conf.get('connections'), dict):
        raise ValueError('invalid hub registry')
    return conf


def server_name(name, port=1433):
    name = re.sub(r'^(?:tcp|np|lpc):', '', name.strip().lower())
    host, comma, suffix = name.rpartition(',')
    if comma:
        name, port = host, suffix
    elif name.count(':') == 1 and name.split(':')[1].isdigit():
        name, port = name.split(':')
    local, sep, instance = name.partition('\\')
    if local in ('.', '(local)', 'localhost', '127.0.0.1', '::1', '[::1]'):
        name = 'localhost' + sep + instance
    return name, str(port or 1433)


def routes(conf):
    return {alias.casefold(): (*server_name(c['server'], c.get('port')), c.get('database', '').casefold())
            for alias, c in conf.get('connections', {}).items()}


def physical(target, aliases):
    if target.alias.casefold() in aliases:
        return aliases[target.alias.casefold()]
    if target.server:
        return (*server_name(target.server), target.database.casefold())
    return '', '', target.database.casefold()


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


def sql_words(parts):
    return [value.upper() if kind in ('word', 'symbol') else '' for kind, value in parts]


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
    """Legacy read/write/unknown classification for approvals and non-protected routes."""
    parts = tokens(query)
    words = [val.upper() if kind in ('word', 'symbol') else '' for kind, val in parts]
    first = next((i for i, w in enumerate(words) if w != ';'), len(words))
    if first == len(words):
        return 'read'
    if ({'OPENQUERY', 'OPENROWSET', 'OPENDATASOURCE'}.intersection(words) or ':' in words[:first + 1]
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
        if name[:-1] not in ([], ['SYS']):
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
    return 'write'


def dynamic_argument(parts, words, start):
    pos = start + 1
    if words[pos:pos + 1] and words[pos].startswith('@') and words[pos + 1:pos + 2] == ['=']:
        pos += 2
    if words[pos:pos + 1] == ['(']:
        return pos + 1
    if words[pos:pos + 1] and words[pos].startswith('@'):
        return pos
    while pos < len(parts) and parts[pos][0] in ('word', 'identifier'):
        name = identifier(parts[pos][1])
        pos += 1
        if words[pos:pos + 1] != ['.']:
            if name == 'sp_executesql':
                return pos + (2 if words[pos:pos + 2] == ['@STMT', '='] else 0)
            break
        pos += 1
        if words[pos:pos + 1] == ['.']:
            pos += 1
    return None


def context_sql(query, level=0, parameters=None):
    """Inspect visible dynamic SQL too; an opaque test call cannot hide an explicit protected target."""
    parts = tokens(query, strict=False)
    yield parts
    if level >= 4:
        return
    words = sql_words(parts)
    variables = set()

    def literal_prefix(pos):
        # Reassemble visible pieces for target detection only, never for approval.
        pieces = [literal_value(parts[pos][1], {})]
        while parts[pos + 1:pos + 2] == [('symbol', '+')] and parts[pos + 2:pos + 3] and parts[pos + 2][0] == 'string':
            pos += 2
            pieces.append(literal_value(parts[pos][1], {}))
        return ''.join(pieces)

    for i, word in enumerate(words):
        if word not in ('EXEC', 'EXECUTE'):
            continue
        pos = dynamic_argument(parts, words, i)
        if pos is None or pos >= len(parts):
            continue
        if parts[pos][0] == 'string':
            yield from context_sql(literal_prefix(pos), level + 1, parameters)
        elif words[pos:pos + 1] and words[pos].startswith('@'):
            variables.add(words[pos])
    for i, word in enumerate(words[:-2]):
        if word not in variables:
            continue
        pos = i + 1
        if words[pos:pos + 1] == ['AS']:
            pos += 1
        if words[pos:pos + 1] in (['VARCHAR'], ['NVARCHAR']):
            pos += 1
            if words[pos:pos + 1] == ['('] and words[pos + 2:pos + 3] == [')']:
                pos += 3
        if words[pos:pos + 1] == ['='] and pos + 1 < len(parts) and parts[pos + 1][0] == 'string':
            yield from context_sql(literal_prefix(pos + 1), level + 1, parameters)
    if isinstance(parameters, dict):
        for name, value in parameters.items():
            if '@' + name.upper().lstrip('@') in variables and isinstance(value, str):
                yield from context_sql(value, level + 1, parameters)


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


def linked_target(parts):
    source = ' '.join(v if k != 'string' else '?' for k, v in parts)
    return re.search(r'(?:\w+|\[[^\]]+\]|"[^"]+")(?:\s+\.\s*(?:\w+|\[[^\]]+\]|"[^"]+")?){3}', source)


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


def shell_input(path, cwd, *, missing=None):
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
    except FileNotFoundError:
        return missing
    except (OSError, UnicodeError, ValueError):
        return None


def http_calls(words, cwd):
    try:
        port = int(registry().get('port') or 8765)
    except (OSError, ValueError):
        port = None
    for word in words[1:]:
        try:
            url = urlsplit(re.sub(r'^-uri:', '', shell_value(word), flags=re.I))
            if (url.hostname not in ('127.0.0.1', 'localhost', '::1') or
                    (port is not None and url.port != port) or not url.path.startswith('/mcp/')):
                continue
        except ValueError:
            continue
        alias = unquote(url.path.removeprefix('/mcp/').strip('/'))
        target = Target(alias=alias, hub=True)
        for i, arg in enumerate(words[1:], 1):
            bound_body = re.fullmatch(r'(-body):(.+)', arg, re.I)
            if bound_body:
                flag, bound = bound_body.groups()
            else:
                flag, _, bound = arg.partition('=')
            if flag.lower() not in ('-d', '--data', '--data-raw', '--data-binary', '--json', '-body'):
                continue
            raw = bound or (words[i + 1] if i + 1 < len(words) else '')
            try:
                # Accept only literal JSON; shell expansion can change what is sent.
                if shell_expands(raw, False):
                    raise ValueError
                raw = shell_value(raw)
                if raw.startswith('@'):
                    raw = shell_input(raw[1:], cwd)
                messages = json.loads(raw or '')
                if not isinstance(messages, dict) or messages.get('method') != 'tools/call':
                    raise ValueError
                params = messages['params']
                yield mcp_call(alias, params['name'], params.get('arguments'), hub=True)
                return
            except (ValueError, TypeError, KeyError, AttributeError):
                break
        yield None, target, True
        return


DRIVER = re.compile(r'\b(?:SqlConnection|SqlCommand|pyodbc|pymssql|mssql)\b', re.I)
DRIVER_USE = re.compile(r"(?:\b(?:from|import)\s+(?:[\w.]+\s*,\s*)*(?:pyodbc|pymssql)\b|\b(?:pyodbc|pymssql)\s*\."
                        r"|(?:\b__import__|\bimport_module)\s*\(\s*['\"](?:pyodbc|pymssql)['\"]"
                        r"|\b(?:require|import)\s*\(\s*['\"]mssql(?:/[^'\"]+)?['\"]"
                        r"|\b(?:from|import)\s*['\"]mssql(?:/[^'\"]+)?['\"]"
                        r"|\bNew-Object\s+[\w.]*Sql(?:Connection|Command)\b|\[[\w.]*Sql(?:Connection|Command)\])", re.I)
CONNECT_STRING = re.compile(r'\b(?:server|data source|address|addr)\s*=\s*([^;\'"]+)', re.I)
DATABASE_STRING = re.compile(r'\b(?:database|initial catalog)\s*=\s*([^;\'"]+)', re.I)
DRIVER_URL = re.compile(r"""\bcreate_engine\s*\(\s*(['"])(mssql(?:\+\w+)?://[^'"]*)\1""", re.I)
DRIVER_QUERY = re.compile(r"""(?:\.(?:execute|query|batch)\s*\(|\bCommandText\s*=\s*|\bSqlCommand(?:\]::new)?\s*\()
                              \s*(?P<quote>['"])(?P<sql>(?:\\.|(?!(?P=quote))[\s\S])*?)(?P=quote)""", re.I | re.X)


def inline_driver_calls(cmd, cwd):
    # Scan actual interpreter/driver use, not SQL mentions in search or display commands.
    driver_source = cmd
    script = re.match(r'^\s*(?:python(?:3|\.exe)?|py|node(?:\.exe)?)\s+(' + SHELL_PART.pattern + r')', cmd, re.I)
    if script and shell_value(script[1]).lower().endswith(('.py', '.js', '.cjs', '.mjs')):
        driver_source = shell_input(shell_value(script[1]), cwd)
        if driver_source is None:
            return  # an unrelated or unavailable script cannot be classified here
    elif not re.search(r'^\s*(?:python(?:3|\.exe)?|py|node(?:\.exe)?|powershell|pwsh)\b|'
                       r'(?:\bNew-Object\s+[\w.]*Sql(?:Connection|Command)|'
                       r'\[[\w.]*Sql(?:Connection|Command)\]\s*::|\$\w+\.(?:CommandText|ExecuteNonQuery))',
                       cmd, re.I | re.M):
        return
    urls = list(DRIVER_URL.finditer(driver_source))
    if not urls and not DRIVER_USE.search(driver_source):
        return
    server, database = CONNECT_STRING.search(driver_source), DATABASE_STRING.search(driver_source)
    target = Target(server=server[1].strip() if server else '', database=database[1].strip() if database else '')
    if urls:
        target = Target()
        url = urls[0]
        try:
            route = urlsplit(url[2])
            # DSNs, custom creators and URL options can redirect the connection.
            if (len(urls) == 1 and not server and not database and
                    re.fullmatch(r'[a-z0-9_.-]+', route.hostname or '') and not route.query and not route.fragment and
                    re.fullmatch(r'/[\w.-]+', route.path) and
                    re.match(r'\s*\)', driver_source[url.end():])):
                target = Target(server=route.hostname + (',' + str(route.port) if route.port else ''),
                                database=route.path[1:])
        except ValueError:
            pass
    found = list(DRIVER_QUERY.finditer(driver_source))
    if not found:
        yield None, target, True
        return
    for match in found:
        sql = match['sql']
        tail = driver_source[match.end():]
        suffix = tail.lstrip(' \t') if re.search(r'\bCommandText\s*=', match[0], re.I) else tail.lstrip()
        literal = not suffix or suffix[0] in ';,)"\x27\r\n'
        opaque = not literal or '\\' in sql or '$' in sql
        direct = bool(urls and target.server and re.fullmatch(r'\s*\)\s*\.\s*connect\s*\(\s*\)\s*',
                                                              driver_source[urls[0].end():match.start()]))
        yield (None if opaque else sql), target if direct or not urls else Target(), opaque or not direct
    # A second, computed query or a non-query execution cannot borrow the literal's result.
    rest = DRIVER_QUERY.sub('', driver_source)
    if re.search(r'\.(?:execute|query|batch)\s*\(|\bCommandText\s*=|\bCommandType\b|\b(?:bulk|callproc)\s*\(',
                 rest, re.I):
        yield None, target, True


def shell_sql(cmd, cwd=None, depth=0, cmdline=False, script_dir=None):
    """Yield SQL client invocations, not mentions in arguments or comments."""
    if depth >= 8:
        yield None, Target(), True
        return
    words = []
    piped = False
    for match in SHELL_WORD.finditer(cmd):
        word = match.group()
        background = word == '&' and words and not (words[0].startswith('$') and words[-1] == '=')
        if not background and word not in SHELL_END and not word.startswith('#'):
            words.append(word)
            continue
        pipe_body = True
        if words:
            if words[0].lower() in SHELL_CWD or words[0].lower().startswith('cd '):
                cwd = False
            else:
                yield from shell_sql_command(words, cwd, depth, cmdline, piped, script_dir)
                if word == '|' and words[0].lower() in ('get-content', 'cat', 'type') and SHELL_SQL.search(
                        cmd, match.end()):
                    args = [w for w in words[1:] if w.lower() not in ('-raw', '-path', '-literalpath')]
                    if len(args) == 1 and not shell_expands(args[0], cmdline):
                        pipe_body = shell_input(shell_value(args[0]), cwd) or True
                if word == '|' and words[0].lower() in ('echo', 'write-output') and len(words) == 2:
                    if words[1].startswith(("'", '"')) and not shell_expands(words[1], cmdline):
                        pipe_body = shell_value(words[1]) or True
            words = []
        piped = pipe_body if word == '|' else False
    if words:
        yield from shell_sql_command(words, cwd, depth, cmdline, piped, script_dir)
    yield from inline_driver_calls(cmd, cwd)


def shell_script(word, cwd, depth, cmdline, script_dir):
    path = shell_value(word)
    resolved = False
    if script_dir:
        if cmdline and path.lower().startswith('%~dp0'):
            path = os.path.join(script_dir, path[5:])
            word = path
            resolved = True
        elif not cmdline and not word.startswith("'"):
            root = re.match(r'\$(?:PSScriptRoot\b|\{PSScriptRoot\})(?=[/\\])', path, re.I)
            if root:
                path = os.path.join(script_dir, path[root.end() + 1:])
                word = path
                resolved = True
    # A missing exact script-relative path cannot run, unlike an unresolved filename on PATH.
    body = None if shell_expands(word, cmdline) else shell_input(path, cwd, missing='' if resolved else None)
    if body is None:
        # Unqualified package-manager shims on PATH are not themselves SQL clients.
        if (cwd is False or path.lower() not in ('npm.cmd', 'pnpm.cmd', 'npx.cmd') or
                os.path.lexists(os.path.join(cwd or '', path))):
            yield None, Target(), True
    else:
        directory = (os.path.dirname(os.path.abspath(os.path.join(cwd or '', path)))
                     if path.lower().endswith(('.ps1', '.cmd', '.bat')) else None)
        yield from shell_sql(body, cwd, depth + 1, cmdline, directory)


def shell_sql_command(words, cwd, depth, cmdline, piped, script_dir=None):
    if words[:1] in (['&'], ['.']):
        words = words[1:]
    elif '=' in words and words[0].startswith('$'):
        words = words[words.index('=') + 1:]
        if words[:1] == ['&']:
            words = words[1:]
    if not words:
        return
    if cmdline and words[0].startswith('@'):
        words = [words[0][1:], *words[1:]]
    executable = re.split(r'[/\\]', shell_value(words[0]))[-1].lower().removesuffix('.exe')
    if (executable in ('call', 'source', 'wsl') or executable == 'start' and cmdline) and len(words) > 1:
        tail = words[1:]
        if executable == 'wsl' and tail[0] in ('--exec', '-e', '--'):
            tail = tail[1:]
        elif executable == 'start':
            if tail[0].startswith('"'):
                tail = tail[1:]  # START's first double-quoted argument is a window title.
            while tail and tail[0].lower() in ('/b', '/wait', '/min', '/max'):
                tail = tail[1:]
        if executable == 'source':
            yield from shell_script(tail[0], cwd, depth, False, script_dir)
        elif depth < 7:
            yield from shell_sql_command(tail, cwd, depth + 1, executable in ('call', 'start'), piped, script_dir)
        else:
            yield None, Target(), True
        return
    if executable in ('iex', 'invoke-expression'):
        args = words[2:] if words[1:2] and words[1].lower() == '-command' else words[1:]
        if len(args) == 1 and args[0].startswith(("'", '"')) and not shell_expands(args[0], cmdline):
            yield from shell_sql(shell_value(args[0]), cwd, depth + 1, cmdline)
        else:
            yield None, Target(), True
        return
    if (executable.endswith(('.bat', '.cmd', '.ps1', '.sh')) or
            executable in ('bash', 'sh') and words[1:2] and not words[1].startswith('-')):
        path = words[1] if executable in ('bash', 'sh') else words[0]
        yield from shell_script(path, cwd, depth, cmdline or executable.endswith(('.bat', '.cmd')), script_dir)
        return
    if executable == 'start-process':
        tail = words[1:]
        if tail and tail[0].lower() in ('-filepath', '-file'):
            tail = tail[1:]
        if tail and SHELL_SQL.fullmatch(re.split(r'[/\\]', shell_value(tail[0]))[-1]):
            args = tail[1:]
            if args and args[0].lower() in ('-argumentlist', '-args'):
                args = args[1:]
                if len(args) == 1 and ',' not in shell_value(args[0]):
                    yield from shell_sql(tail[0] + ' ' + shell_value(args[0]), cwd, depth + 1, cmdline)
                    return
                yield None, Target(), True
                return
            yield from shell_sql_command(tail, cwd, depth + 1, cmdline, piped, script_dir)
        return
    if executable in SHELL_WRAPPERS:
        for i, word in enumerate(words[1:], 1):
            if word.lower() in SHELL_WRAPPERS[executable]:
                rest = words[i + 1:]
                if executable in ('bash', 'sh'):
                    if not rest or shell_expands(rest[0], cmdline):
                        yield None, Target(), True
                    else:
                        yield from shell_sql(shell_value(rest[0]), cwd, depth + 1)
                    break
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
        else:
            file_arg = next((i for i, w in enumerate(words[1:], 1) if w.lower() in ('-file', '-f')), None)
            if executable in ('powershell', 'pwsh') and file_arg is not None:
                path = words[file_arg + 1] if file_arg + 1 < len(words) else ''
                yield from shell_script(path, cwd, depth, cmdline, script_dir)
            elif executable in ('powershell', 'pwsh') and any(w.lower() in ('-encodedcommand', '-enc', '-e') for w in words[1:]):
                yield None, Target(), True
        return
    if executable in ('curl', 'invoke-restmethod', 'irm', 'invoke-webrequest', 'iwr'):
        yield from http_calls(words, cwd)
        return
    if not SHELL_SQL.fullmatch(executable):
        return
    values, opaque, ambiguous = {}, piped is True, False
    redirected = None
    native = executable not in ('invoke-sqlcmd', 'invoke-dbaquery')
    invoke_flags = {**INVOKE_FLAGS, 'sqlinstance': 'server', 'filepath': 'file'} if executable == 'invoke-dbaquery' else INVOKE_FLAGS
    positional = []
    j = 1
    while j < len(words):
        word = words[j]
        j += 1
        if word.startswith('<'):
            arg = word[1:]
            if not arg and j < len(words):
                arg = words[j]
                j += 1
            if not shell_expands(arg, cmdline):
                redirected = shell_input(shell_value(arg), cwd)
            opaque |= redirected is None
            continue
        if not word.startswith(('-', '/')):
            positional.append(word)
            continue
        if native:
            flag, arg = SQLCMD_FLAGS.get(word[1:2]), word[2:]
            bound = bool(arg)
        else:
            option, colon, arg = word[1:].partition(':')
            matches = {value for name, value in invoke_flags.items() if name.startswith(option.lower())}
            flag = invoke_flags.get(option.lower()) or (next(iter(matches)) if len(matches) == 1 else None)
            bound = bool(colon)
        if flag is None:
            continue
        if not bound and j < len(words) and not words[j].startswith('-'):
            arg = words[j]
            j += 1
        if not arg or flag in values or flag == 'variable':
            opaque |= flag in ('query', 'file', 'variable')
            ambiguous |= flag in ('database', 'server', 'connectionstring')
        values[flag] = arg
    if not native and 'query' not in values and positional:
        if len(positional) == 1:
            values['query'] = positional[0]
        else:
            opaque = ambiguous = True
    if executable == 'bcp':
        if len(positional) >= 2 and positional[1].lower() == 'out':
            if re.fullmatch(r'[\w.\[\]]+', shell_value(positional[0])):
                yield 'SELECT 1', Target(), False
                return
        if len(positional) >= 2 and positional[1].lower() == 'queryout':
            values['query'] = positional[0]
        else:
            opaque = ambiguous = True
    target = Target(tool=executable)
    if 'connectionstring' in values:
        connection = shell_value(values['connectionstring'])
        server = CONNECT_STRING.search(connection)
        database = DATABASE_STRING.search(connection)
        if shell_expands(values['connectionstring'], cmdline) or not server or 'server' in values or 'database' in values:
            ambiguous = True
        else:
            target.server = server[1].strip()
            target.database = database[1].strip() if database else ''
    for flag in ('server', 'database'):
        value = shell_value(values.get(flag, '')).strip()
        if re.search(r'[$%`{}]', value) or (executable == 'invoke-dbaquery' and ',' in value and
                                            not re.fullmatch(r'[^,]+,\d+', value)):
            ambiguous = True
        elif value:
            setattr(target, flag, value)
    query = values.get('query', '')
    if shell_expands(query, cmdline):
        opaque = True
    query = shell_value(query)
    if 'file' in values:
        body = shell_input(shell_value(values['file']), cwd)
        if body is None:
            opaque = True
        else:
            query = ';\n'.join(q for q in (query, body) if q)
    query = ';\n'.join(q for q in (query, piped if isinstance(piped, str) else None, redirected) if q)
    if re.search(r'^\s*(?::(?:r|connect)\b|!!)|\$\(', query, re.I | re.M):
        ambiguous = opaque = True  # SQLCMD may include new commands or change connections
    yield None if opaque else query or None, target, ambiguous or opaque


RUN = re.compile(r'(?<![가-힣])(?:실행|반영|적용|커밋|수정|업데이트|삭제|변경|처리)\s*'
                 r'(?:해(?!도|야|보면|었|졌)|하세요|시켜)|(?<![가-힣])지워(?:\s*줘)?|\b(?:DELETE|UPDATE|INSERT|ALTER)\s+해'
                 r'|(?<![가-힣])(?:돌려\s*서\s*반영|올려\s*(?:줘|주세|줄래|주실래))'
                 r'|(?:^|[.!;\n]\s*)(?:please\s+)?(?:execute|apply|commit)\b', re.I)
NO_RUN = re.compile(r'하지\s*(?:는\s*)?(?:말|마|않)|말고|돌리지|(?:실행|반영|적용|커밋)\s*(?:은|는)?\s*'
                    r'(?:전\b|금지|없이|말|마|않)|건드리지\s*(?:는\s*)?(?:마|말|않)|(?<![가-힣])안\s*해'
                    r'|(?<![가-힣])안\s*(?:실행|반영|적용|커밋|수정|삭제|변경|지워)'
                    r'|(?:있|없|되|나오|맞)(?:으)?면|나중에|확인\s*만|결과(?:를)?\s*(?:만\s*)?돌려'
                    r'|올리지|주지\s*(?:는\s*)?(?:말|마|않)'
                    r'|(?:파일|소스|코드|화면)\s*(?:을|를|만)?\s*(?:수정|변경|삭제|업데이트|지워)'
                    r'|(?<![가-힣])(?:텍스트|조회|SELECT)\s*만|\b(?:do not|don.t|never)\b', re.I)
DB_PARTICLE = r'(?:에(?:서)?|으로|로|만|을|도|은|는|의)'
DB_NAME = r'[\w.-]+(?:[ \t]+[\w.-]+)*'
QUOTED_DB = re.compile(r"""(?:`(%s)`|"(%s)"|'(%s)'|“(%s)”|‘(%s)’|\[(%s)\])""" % ((DB_NAME,) * 6))
TARGET_CONTEXT = re.compile(r'\s*(?:(?:DB|서버)\s*)?' + DB_PARTICLE + r'|\s+(?:DB|서버)(?!\w)', re.I)
DESTINATION = r'(?:에서|에|으로|로)'
OTHER_TARGET = re.compile(r'(?<![\w§])(?:(?P<quoted>§' + DB_NAME + r'§)|(?P<bare>[A-Z0-9][A-Z0-9_.-]*))'
                          r'\s*(?:(?P<label>DB|서버)\s*(?P<labeled>' + DESTINATION + r')?'
                          r'|(?P<particle>' + DESTINATION + r'))(?![\w§])', re.I)
TEXT_ONLY = re.compile(r'(?<!\w)(?:(?:SELECT|INSERT|UPDATE|DELETE|MERGE|ALTER|CREATE|DDL|DML|SQL|수정|조회|보정|삭제|업데이트)\s*)?'
                       r'(?:쿼리\s*(?:문|구문)?|구문|문|스크립트|SQL)\s*(?:(?:만|으로|을|를)\s*)?'
                       r'(?:(?:짜|만들어|작성해)\s*)?(?:줘|주세|줄래|주실래|달라|보여)|'
                       r'(?<!\w)(?:쿼리|텍스트|SQL)\s*만(?:$|[.!?\s])|\b(?:sql|query)\s+only\b', re.I)
USER_EXECUTION = re.compile(r'(?<![가-힣])(?:내가|제가)\s*(?:직접\s*)?(?:실행|반영|적용|수정|삭제)'
                            r'|(?:실행|반영|적용)해\s*(?:볼게|보겠습니다|볼래)', re.I)
REPORTED_REQUEST = re.compile(r'(?:해\s*(?:달라|주라)|하라는)\s*(?:는\s*)?(?:말|요청|지시|문의)', re.I)
DB_INSPECTION = re.compile(r'\bDB\s*(?:를|에서|에)?\s*(?:조회\s*(?:해|하여|후)|읽어서|읽고)', re.I)
FILE_CONTEXT = re.compile(r'(?<![가-힣])(?:프로젝트|화면|그리드|파일|소스|코드|디자이너)'
                          r'(?=(?:에서|에|의|은|는|을|를|만|도)?(?![가-힣]))'
                          r'|(?<!\w)(?:project|screen|file|source|designer)\b|\.cs\b', re.I)
REQUEST_SPLIT = re.compile(r"\x60[^\x60\n]*\x60|'(?:''|[^'\n])*'|\"[^\"\n]*\"|“[^”\n]*”|‘[^’\n]*’|"
                           r"\[[^\]\n]*\]|(?P<paren>[()])|(?P<split>[!?？;]|[.,](?=\s|$)|\n|"
                           r"(?:하고|해서|한 뒤|(?<![가-힣])그리고)(?=\s)|(?<=말고)(?=\s))")
TEXT_NEGATED = re.compile(r'(?:주지|보여주지|만들지|작성하지)\s*(?:는\s*)?(?:말|마|않)', re.I)
GENERIC_REQUEST = re.compile(r'(?:실행|반영|적용|커밋|처리)\s*(?:해(?!도|야|보면|었|졌)|하세요|시켜)'
                             r'|올려\s*(?:줘|주세|줄래|주실래)|\b(?:execute|apply|commit)\b', re.I)
ALL_ROWS = re.compile(r'(?<![\w])(?:(?:전체|모두)(?![A-Za-z0-9_])|all\b)', re.I)
ROW_COUNT = re.compile(r'(?:\b\d+\s*(?:행|건|번|rows?)|(?:이|그|해당|지정한)\s*(?:행|건|키)|'
                       r'\b[A-Z_][A-Z0-9_]*\s+\d+(?![A-Za-z0-9_])|(?<![가-힣])키\s*(?:[:=]|\d))', re.I)
KEY_VALUE = r"(?:N?'(?:''|[^'])*'|\"[^\"]*\"|-?\d+(?:\.\d+)?(?![A-Za-z0-9_.-])|[A-Za-z0-9_-]+)"
USER_KEY = re.compile(r'(?<![\w.])([A-Z_][\w]*)\s*(?:=\s*(' + KEY_VALUE +
                      r')|\bIN\s*\(\s*(' + KEY_VALUE + r'(?:\s*,\s*' + KEY_VALUE + r')*)\s*\))', re.I)


def name_pattern(name):
    return re.escape(name).replace('_', r'[_ ]')


def unquoted_request(last):
    from ace_hosts import unquoted
    return unquoted(last)


def request_clauses(last, *, approval=False):
    start = depth = 0
    for m in REQUEST_SPLIT.finditer(last):
        if m['paren']:
            depth = max(0, depth + (1 if m['paren'] == '(' else -1))
        elif m['split'] is not None and not depth:
            prefix = last[start:m.start()]
            if approval and (
                    m['split'] == '해서' and prefix.endswith('접속') or
                    m['split'] == '하고' and re.search(r'[A-Za-z_][A-Za-z0-9_.]*\x60?$', prefix) or
                    m['split'] == ',' and re.fullmatch(
                        r'\s*(?:운영|live|[A-Za-z_][A-Za-z0-9_.-]*)\s*(?:DB\s*)?' + DESTINATION +
                        r'[ \t]*', prefix, re.I)):
                continue  # a connection phrase or list of objects, not a new instruction
            yield prefix
            start = m.end()
    yield last[start:]


def text_only(last):
    clauses = list(request_clauses(unquoted_request(last)))
    if any(RUN.search(c) and not NO_RUN.search(c) and not FILE_CONTEXT.search(c) and not TEXT_ONLY.search(c)
           and not USER_EXECUTION.search(c) and not REPORTED_REQUEST.search(c) and (
            GENERIC_REQUEST.search(c) or USER_KEY.search(c) or re.search(r'\b(?:DB|UPDATE|INSERT|DELETE|ALTER)\b', c, re.I))
           for c in clauses):
        return False
    return any(TEXT_ONLY.search(c) and not TEXT_NEGATED.search(c) for c in clauses)


def allows_text(last, key, names_for_db=(), *, generic=True, objects=()):
    from ace_hosts import NOT_USER
    names = r'(?<![\w])(?:' + '|'.join(name_pattern(n) for n in (key, *names_for_db)) + r')(?![A-Za-z0-9_])'
    if generic:
        names += (r'|(?<![\w])live(?![A-Za-z0-9_])'
                  r'|(?<![가-힣])운영(?=$|[\s,.!?]|' + DB_PARTICLE + r'|DB)')
    if NOT_USER.match(last):
        return False

    def mark_target(m):
        name = next(x for x in m.groups() if x)
        if TARGET_CONTEXT.match(last, m.end()):
            return '§' + name + '§'
        if re.search(r'\s(?:DB|서버)$', name, re.I):
            return '§' + name + '§ DB'
        return m.group()

    last = unquoted_request(QUOTED_DB.sub(mark_target, last))
    if (NO_RUN.search(last) or TEXT_ONLY.search(last) or not RUN.search(last) or not re.search(names, last, re.I)
            or USER_EXECUTION.search(last) or FILE_CONTEXT.search(last)):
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
        if (not other['label'] and name.casefold() in objects
                and any(re.fullmatch(r'(?:(?:DB|서버)\s*)?' + DB_PARTICLE + r'?', s, re.I) for s in nearby)):
            continue  # the object within a just-named protected database
        return False
    return True


def child_context(data):
    for k, v in data.items():
        field = k.lower().replace('_', '')
        if field in ('agentid', 'subagentid', 'parentthreadid', 'parentsessionid', 'parentconversationid',
                     'isagent', 'issidechain', 'issubagent', 'subagent', 'agentdepth', 'subagentdepth') and v:
            return True
        if field in ('agenttype', 'invocationtype', 'source') and re.search('subagent|sidechain|child|worker',
                                                                           str(v), re.I):
            return True
    return False


def transcript_tail(path):
    if path.endswith('.zst'):
        from ace_hosts import read_jsonl
        return read_jsonl(path, strict=True)
    with open(path, 'rb') as f:
        first = f.readline(256 * 1024 + 1)
        size = f.seek(0, os.SEEK_END)
        if size <= 256 * 1024:
            f.seek(0)
            lines = f.read().splitlines()
        else:
            f.seek(size - 256 * 1024 - 1)
            if f.read(1) != b'\n':
                f.readline()
            lines = [first, *f.read().splitlines()]
    rows = [json.loads(line) for line in lines if line.strip()]
    if any(not isinstance(row, dict) for row in rows):
        raise ValueError('invalid transcript row')
    return rows


def latest_user(data, host):
    from ace_hosts import user_message
    ag_input = data.get('lastUserInput') if host == 'antigravity' else ''
    ag_input = ag_input if isinstance(ag_input, str) else ''
    if child_context(data) or any(os.environ.get(k) for k in ('ACE_DISPATCH_CHILD', 'CREDIT_FIRST_CHILD')):
        return ag_input, False
    path = os.path.expanduser(str(data.get('transcript_path') or data.get('transcriptPath') or ''))
    if re.search(r'(?:^|[/\\])(?:subagents|agent-[^/\\]+)(?:[./\\]|$)', path, re.I):
        return '', False
    ag_root = (data.get('isSubagent') is False or data.get('agentType') in ('root', 'primary') or
               'parentConversationId' in data and data['parentConversationId'] is None)
    if not path or not os.path.isfile(path):
        return ag_input, host == 'antigravity' and ag_root
    try:
        records = transcript_tail(path)
    except (OSError, ValueError, ImportError):
        return ag_input, False
    if host == 'antigravity':
        # Delegation in the root's transcript is not child provenance. Require the native user event.
        for row in reversed(records):
            if child_context(row):
                return ag_input, False
            if row.get('type') == 'USER_INPUT':
                original = row.get('content')
                conversation = row.get('conversationId') or row.get('conversation_id')
                return ag_input, (row.get('source') == 'USER' and original == ag_input and
                                  (not conversation or conversation == data.get('conversationId')))
        return ag_input, False
    if any(child_context(r) for r in records):
        return '', False
    if host == 'codex' or any(r.get('type') == 'session_meta' for r in records):
        meta = next((r.get('payload') for r in records if r.get('type') == 'session_meta'), None)
        if not isinstance(meta, dict) or not meta.get('source') or child_context(meta):
            return '', False
        if data.get('session_id') and meta.get('id') != data['session_id']:
            return '', False
        for record in reversed(records):
            p = record.get('payload')
            if (record.get('type') == 'event_msg' and isinstance(p, dict) and p.get('type') == 'user_message'
                    and isinstance(p.get('message'), str)):
                return p['message'], True
        return '', False
    if data.get('session_id') and any(r.get('sessionId') not in (None, data['session_id']) for r in records
                                     if r.get('type') == 'user'):
        return '', False
    return next((s for r in reversed(records) if (s := user_message(r).strip())), ''), True


def mcp_call(server, tool, inp, hub=False):
    alias = re.sub(r'^mssql_', '', server, flags=re.I)
    tool = tool.lower().removeprefix('mssql_')
    target = Target(alias=alias, database=alias if server.lower().startswith('mssql_') else '',
                    tool=tool, arguments=inp, hub=hub)
    def argument(canonical, *other):
        # Match the backend field before accepting alternate hook payload casing.
        if isinstance(inp, dict) and canonical in inp:
            return inp[canonical]
        return input_value(inp, {canonical.lower(), *other})

    sql_fields = {'query', 'sql', 'statement', 'sqltext', 'sql_text'}
    if tool in QUERY_TOOLS and isinstance(inp, dict) and 'query' in inp:
        query = inp['query']
    else:
        fields = [v for k, v in inp.items() if k.lower() in sql_fields] if isinstance(inp, dict) else [inp]
        if len(fields) > 1 and any(v != fields[0] for v in fields[1:]):
            return None, target, True
        query = fields[0] if fields else None
    if tool in PROC_TOOLS:
        proc = argument('procedureName', 'procedure_name')
        schema = argument('schemaName', 'schema_name') or 'dbo'
        query = ('EXEC ' + schema + '.' + proc if all(
            isinstance(x, str) and re.fullmatch(r'[A-Za-z_][A-Za-z0-9_]*', x) for x in (schema, proc)) else None)
        params = inp.get('parameters') if isinstance(inp, dict) else None
        if query and isinstance(params, dict) and params and all(
                re.fullmatch(r'[A-Za-z_][A-Za-z0-9_]*', k) for k in params):
            query += ' ' + ', '.join('@' + k + ' = @' + k for k in params)
    elif tool in ROW_TOOLS:
        fragments = [argument(field) for field in ('whereClause', 'orderBy')]
        query = 'SELECT 1 ' + '; '.join(s for s in fragments if isinstance(s, str))
    elif tool in READ_TOOLS and query in (None, ''):
        query = 'SELECT 1'  # still a DB call in text-only mode
    return query, target, not bool(alias)


JS_STRING = re.compile(r"""(['"\x60])((?:\\.|(?!\1)[\s\S])*?)\1""")
JS_FIELD = re.compile(r"""(?:^|[,{])\s*['"]?(query|sql|statement|sqlText|sql_text|command|cmd)['"]?\s*:\s*""", re.I)


def sql_tool(server, tool):
    server = server.casefold()
    if (server == 'mssql' or server.startswith('mssql_') or SQL_TOOLS.fullmatch(tool) or
            server == 'db' and tool in ('query', 'read_query', 'write_query')):
        return True
    if server:
        try:
            return server.casefold() in {alias.casefold() for alias in registry().get('connections', {})}
        except (OSError, ValueError):
            pass
    return False


def wrapper_calls(cmd, cwd):
    for m in MCP_WRAPPER.finditer(cmd):
        name, tail = m[1], cmd[m.end():].lstrip()
        if sql_tool(server_of(name), name.lower().rsplit('__', 1)[-1]):
            args = {}
            try:
                args, _ = json.JSONDecoder().raw_decode(tail)
            except ValueError:
                f = JS_FIELD.match(tail)
                literal = JS_STRING.match(tail, f.end()) if f else None
                if literal and re.match(r'\s*}\s*\)', tail[literal.end():]) and '${' not in literal[2]:
                    args[f[1]] = re.sub(r'\\(.)', lambda m: {'r': '\r', 'n': '\n', 't': '\t'}.get(m[1], m[1]),
                                        literal[2], flags=re.S)
            yield from sql_calls({'tool_name': name, 'tool_input': args})
    for m in re.finditer(r'\btools\.exec_command\s*\(\s*\{\s*(?:["\x27])?cmd(?:["\x27])?\s*:\s*', cmd):
        literal = JS_STRING.match(cmd, m.end())
        if literal and '${' not in literal[2]:
            body = re.sub(r'\\(.)', lambda m: {'n': '\n', 'r': '\r'}.get(m[1], m[1]), literal[2], flags=re.S)
            yield from shell_sql(body, cwd)
        elif SHELL_SQL.search(cmd[m.end():]) or DRIVER.search(cmd[m.end():]):
            yield None, Target(), True


def sql_calls(data):
    """Normalize SQL MCP calls and shell invocations to (query, target, ambiguous target)."""
    name = str(data.get('tool_name') or '')
    inp = data.get('tool_input')
    server = server_of(name)
    leaf = re.split(r'__|[.:]', name.lower())[-1]
    if leaf in ('invoke_subagent', 'run_workflow', 'agent', 'task', 'spawn_agent'):
        return  # delegation is not an approval source
    if leaf == 'call_mcp_tool' and isinstance(inp, dict):
        spec = {k.lower(): v for k, v in inp.items()}
        if isinstance(spec.get('servername'), str) and isinstance(spec.get('toolname'), str):
            yield from sql_calls({'tool_name': 'mcp__' + spec['servername'] + '__' + spec['toolname'],
                                  'tool_input': spec.get('arguments')})
        else:
            yield None, Target(), True
    elif sql_tool(server, leaf):
        yield mcp_call(server, leaf, inp, hub=bool(server))
    elif name.lower().split('.')[-1] in SHELL_TOOLS or leaf in SHELL_TOOLS:
        cmd = input_value(inp, {'command', 'commandline', 'command_line', 'cmd', 'code'})
        if not isinstance(cmd, str):
            return
        cwd = input_value(inp, {'cwd', 'workdir', 'workingdirectory', 'working_directory'}) if isinstance(inp, dict) else None
        cwd = cwd or data.get('cwd')
        shell = inp.get('shell') if isinstance(inp, dict) else None
        cmdline = isinstance(shell, str) and re.split(r'[/\\]', shell)[-1].lower() in ('cmd', 'cmd.exe')
        cwd = cwd if isinstance(cwd, str) else None
        if name.lower() == 'functions.exec' or leaf == 'exec' and isinstance(inp, dict) and 'code' in inp:
            yield from wrapper_calls(cmd, cwd)
        else:
            yield from shell_sql(cmd, cwd, cmdline=cmdline)


IDENTIFIER = r'(?:\[[^\]]+\]|"[^"]+"|[A-Za-z_#@][\w$#@]*)'
NAME = IDENTIFIER + r'(?:\s*\.\s*' + IDENTIFIER + r'?){0,3}'
MUTATION_HEAD = re.compile(r'^\s*(?P<verb>INSERT|UPDATE|DELETE|MERGE|EXECUTE|EXEC|TRUNCATE|DROP|CREATE|ALTER)\b', re.I)
DYNAMIC_LITERAL = re.compile(r"EXEC(?:UTE)?\s*(?:\(\s*(N?'(?:''|[^'])*')\s*\)|"
                             r"\s+(?:SYS\s*\.\s*)?SP_EXECUTESQL\s+(?:@STMT\s*=\s*)?(N?'(?:''|[^'])*'))", re.I)
SQL_LITERAL = r"(?:@\w+|N?'(?:''|[^'])*'|(?:-\s*)?\d+(?:\s*\.\s*\d+)?)"
COLUMN = r'(?:(' + IDENTIFIER + r')\s*\.\s*)?(' + IDENTIFIER + r')'


def identifier(value):
    return value.strip('[]"').casefold()


def literal_value(value, parameters):
    if value.startswith('@'):
        return parameters[value[1:].casefold()]
    if value.upper().startswith("N'") or value.startswith("'"):
        return value[value.index("'") + 1:-1].replace("''", "'")
    if value.startswith('"'):
        return value[1:-1]
    if re.fullmatch(r'-?\s*\d+(?:\s*\.\s*\d+)?', value):
        return re.sub(r'\s+', '', value)
    return value


def dynamic_sql(source):
    match = DYNAMIC_LITERAL.fullmatch(source)
    if match:
        return literal_value(match[1] or match[2], {})
    return None


def split_sql(parts, delimiter):
    start = depth = 0
    for i, word in enumerate(sql_words(parts)):
        depth += (word == '(') - (word == ')')
        if depth == 0 and word == delimiter:
            yield parts[start:i]
            start = i + 1
    yield parts[start:]


class ReadBatch:
    """Consume a conservative T-SQL read grammar, never fall back to the write detector."""

    KEYWORDS = MUTATION | HEAD | set(
        'ALL AND ANY AS ASC AT BETWEEN BY CASE CROSS DESC DISTINCT EXEC EXECUTE EXISTS FETCH FIRST FOR FROM '
        'FULL GROUP HAVING IN INNER INTO IS JOIN LEFT LIKE NOT NULL OFF OFFSET ON ONLY OPTION OR ORDER OUTER '
        'PERCENT RIGHT ROW ROWS TABLE THEN TIES TOP UNION EXCEPT INTERSECT VALUES WHEN WHERE'.split())
    FUNCTIONS = set(
        'ABS AVG CAST CEILING COALESCE COL_LENGTH CONCAT CONVERT COUNT COUNT_BIG CURRENT_TIMESTAMP DATABASEPROPERTYEX '
        'DATEADD DATEDIFF DATEFROMPARTS DATEPART DB_ID DB_NAME DATALENGTH DAY FLOOR FORMAT GETDATE GETUTCDATE '
        'HASHBYTES IIF ISNULL ISNUMERIC LEFT LEN LOWER LTRIM MAX MIN MONTH NEWID NULLIF OBJECT_DEFINITION '
        'OBJECT_ID OBJECT_NAME OBJECT_SCHEMA_NAME OBJECTPROPERTY OBJECTPROPERTYEX PARSENAME REPLACE RIGHT ROUND '
        'ROW_NUMBER RTRIM SCHEMA_ID SCHEMA_NAME SERVERPROPERTY STRING_AGG SUBSTRING SUM SYSDATETIME '
        'TRY_CAST TRY_CONVERT UPPER YEAR'.split())
    SET_SWITCHES = set(
        'ANSI_DEFAULTS ANSI_NULL_DFLT_OFF ANSI_NULL_DFLT_ON ANSI_NULLS ANSI_PADDING ANSI_WARNINGS ARITHABORT '
        'ARITHIGNORE CONCAT_NULL_YIELDS_NULL IMPLICIT_TRANSACTIONS NOCOUNT NOEXEC NUMERIC_ROUNDABORT '
        'QUOTED_IDENTIFIER XACT_ABORT'.split())
    TYPES = set(
        'BIGINT BINARY BIT CHAR DATE DATETIME DATETIME2 DATETIMEOFFSET DECIMAL FLOAT INT MONEY NCHAR NTEXT NUMERIC '
        'NVARCHAR REAL SMALLDATETIME SMALLINT SMALLMONEY SYSNAME TEXT TIME TINYINT UNIQUEIDENTIFIER VARBINARY '
        'VARCHAR XML SQL_VARIANT'.split())
    NAME = re.compile(r'[^\W\d][\w$#@]*|#[\w$#@]+')
    VARIABLE = re.compile(r'@(?:@)?[^\W\d][\w$#@]*')
    NUMBER = re.compile(r'(?:\d+(?:E\d+)?|0X[0-9A-F]*)', re.I)

    def __init__(self, source):
        if any(c.isspace() and c not in ' \t\r\n' or c == '\0' for c in source):
            raise ValueError('unsupported SQL whitespace')
        self.parts = tokens(source) + [('end', '')]
        self.words = sql_words(self.parts)
        self.pos = 0

    def peek(self):
        return self.words[self.pos]

    def take(self, *words):
        if self.peek() in words:
            self.pos += 1
            return True
        return False

    def need(self, *words):
        if not self.take(*words):
            raise ValueError('expected read syntax')

    def name(self):
        kind, value = self.parts[self.pos]
        if kind != 'identifier' and not (kind == 'word' and self.NAME.fullmatch(value)
                                         and value.upper() not in self.KEYWORDS):
            raise ValueError('expected identifier')
        self.pos += 1
        if value.startswith('['):
            return value[1:-1].replace(']]', ']')
        if value.startswith('"'):
            return value[1:-1].replace('""', '"')
        return value

    def comma_list(self, item):
        item()
        while self.take(','):
            item()

    def variable(self):
        word = self.peek()
        if not self.VARIABLE.fullmatch(word):
            raise ValueError('expected variable')
        self.pos += 1
        return word

    def integer(self):
        if not self.peek().isascii() or not self.peek().isdigit():
            raise ValueError('expected integer')
        self.pos += 1

    def data_type(self):
        if self.peek() not in self.TYPES:
            raise ValueError('expected scalar SQL type')
        self.pos += 1
        if self.take('('):
            if not self.take('MAX'):
                self.integer()
                if self.take(','):
                    self.integer()
            self.need(')')

    def atom(self):
        kind, value = self.parts[self.pos]
        word = self.peek()
        if self.take('(', 'EXISTS'):
            if word == 'EXISTS':
                self.need('(')
            if word == 'EXISTS' or self.peek() == 'SELECT':
                self.select()
            else:
                self.expression()
            self.need(')')
        elif self.take('CASE'):
            if self.peek() != 'WHEN':
                self.expression()
            self.need('WHEN')
            while True:
                self.expression()
                self.need('THEN')
                self.expression()
                if not self.take('WHEN'):
                    break
            if self.take('ELSE'):
                self.expression()
            self.need('END')
        elif kind == 'string' or self.take('NULL', 'CURRENT_TIMESTAMP'):
            if kind == 'string':
                self.pos += 1
        elif kind == 'word' and self.VARIABLE.fullmatch(value):
            self.variable()
        elif kind == 'word' and self.NUMBER.fullmatch(value):
            self.pos += 1
            if word.isdigit() and self.take('.'):
                self.integer()
        elif word in self.FUNCTIONS and self.words[self.pos + 1:self.pos + 2] == ['(']:
            self.pos += 2
            if word in ('CAST', 'TRY_CAST'):
                self.expression()
                self.need('AS')
                self.data_type()
                self.need(')')
            elif word in ('CONVERT', 'TRY_CONVERT'):
                self.data_type()
                self.need(',')
                self.expression()
                if self.take(','):
                    self.expression()
                self.need(')')
            elif not self.take(')'):
                if not (word in ('COUNT', 'COUNT_BIG') and self.take('*')):
                    self.take('DISTINCT', 'ALL')
                    self.comma_list(self.expression)
                self.need(')')
            if self.take('OVER'):
                self.need('(')
                if self.take('PARTITION'):
                    self.need('BY')
                    self.comma_list(self.expression)
                if self.take('ORDER'):
                    self.need('BY')
                    self.comma_list(self.order_item)
                self.need(')')
        else:
            self.name()
            if self.take('.'):
                self.name()

    def expression(self, *, boolean=True):
        while True:
            while self.take('+', '-', '~', 'NOT'):
                pass
            self.atom()
            if self.take('<', '>', '!'):
                if self.words[self.pos - 1] == '!':
                    self.need('=', '<', '>')
                else:
                    self.take('=', '>')
            elif self.take('IS'):
                self.take('NOT')
                self.need('NULL')
                if not (boolean and self.take('AND', 'OR')):
                    return
            elif self.take('=', '+', '-', '*', '/', '%', '&', '|', '^', 'LIKE') or (
                    boolean and self.take('AND', 'OR')):
                continue
            else:
                negated = self.take('NOT')
                if self.take('IN'):
                    self.need('(')
                    if self.peek() == 'SELECT':
                        self.select()
                    else:
                        self.comma_list(self.expression)
                    self.need(')')
                elif self.take('BETWEEN'):
                    self.expression(boolean=False)
                    self.need('AND')
                    self.expression(boolean=False)
                elif negated:
                    self.need('LIKE')
                    continue
                else:
                    return
                if not (boolean and self.take('AND', 'OR')):
                    return

    def alias(self):
        if self.take('AS') or self.parts[self.pos][0] == 'identifier' or (
                self.NAME.fullmatch(self.peek()) and self.peek() not in self.KEYWORDS):
            self.name()
            return True
        return False

    def projection(self):
        if self.take('*'):
            return
        if self.words[self.pos + 1:self.pos + 3] == ['.', '*']:
            self.name()
            self.pos += 2
            return
        self.expression()
        self.alias()

    def table(self):
        if self.take('('):
            self.select()
            self.need(')')
            if not self.alias():
                raise ValueError('expected derived table alias')
            return
        self.name()
        if self.take('.'):
            if not self.take('.'):
                self.name()
                if not self.take('.'):
                    self.alias()
                    return
            self.name()
        self.alias()

    def order_item(self):
        self.expression()
        self.take('ASC', 'DESC')

    def select(self):
        while True:
            self.need('SELECT')
            self.take('ALL', 'DISTINCT')
            if self.take('TOP'):
                if self.take('('):
                    self.expression()
                    self.need(')')
                else:
                    self.integer()
                self.take('PERCENT')
                if self.take('WITH'):
                    self.need('TIES')
            self.comma_list(self.projection)
            if self.take('FROM'):
                self.table()
                while True:
                    if self.take(',', 'CROSS'):
                        if self.words[self.pos - 1] == 'CROSS':
                            self.need('JOIN')
                        self.table()
                        continue
                    if self.take('LEFT', 'RIGHT', 'FULL'):
                        self.take('OUTER')
                        self.need('JOIN')
                    elif self.take('INNER'):
                        self.need('JOIN')
                    elif not self.take('JOIN'):
                        break
                    self.table()
                    self.need('ON')
                    self.expression()
            if self.take('WHERE'):
                self.expression()
            if self.take('GROUP'):
                self.need('BY')
                self.comma_list(self.expression)
            if self.take('HAVING'):
                self.expression()
            if not self.take('UNION', 'EXCEPT', 'INTERSECT'):
                break
            if self.words[self.pos - 1] == 'UNION':
                self.take('ALL')
        if self.take('ORDER'):
            self.need('BY')
            self.comma_list(self.order_item)
            if self.take('OFFSET'):
                self.expression()
                self.need('ROW', 'ROWS')
                if self.take('FETCH'):
                    self.need('FIRST', 'NEXT')
                    self.expression()
                    self.need('ROW', 'ROWS')
                    self.need('ONLY')

    def cte(self):
        self.name()
        if self.take('('):
            self.comma_list(self.name)
            self.need(')')
        self.need('AS')
        self.need('(')
        self.select()
        self.need(')')

    def declare(self):
        if self.variable().startswith('@@'):
            raise ValueError('expected local variable')
        self.take('AS')
        self.data_type()
        if self.take('='):
            self.expression()

    def session_option(self):
        if self.peek() in self.SET_SWITCHES:
            self.pos += 1
            self.need('ON', 'OFF')
        elif self.take('ROWCOUNT', 'LOCK_TIMEOUT', 'DATEFIRST', 'TEXTSIZE'):
            self.take('-')
            self.integer()
        elif self.take('STATISTICS'):
            self.need('IO', 'TIME', 'PROFILE', 'XML')
            self.need('ON', 'OFF')
        elif self.take('DATEFORMAT'):
            self.need('MDY', 'DMY', 'YMD', 'YDM', 'MYD', 'DYM')
        elif self.take('LANGUAGE'):
            if self.parts[self.pos][0] == 'string':
                self.pos += 1
            else:
                self.name()
        elif self.take('TRANSACTION'):
            self.need('ISOLATION')
            self.need('LEVEL')
            if self.take('READ'):
                self.need('COMMITTED', 'UNCOMMITTED')
            elif self.take('REPEATABLE'):
                self.need('READ')
            else:
                self.need('SNAPSHOT', 'SERIALIZABLE')
        elif not self.variable().startswith('@@'):
            self.need('=')
            self.expression()
        else:
            raise ValueError('expected local variable')

    def helptext(self):
        name = self.name()
        if self.take('.'):
            if not name.isascii() or name.lower() != 'sys':
                raise ValueError('expected system schema')
            name = self.name()
            allowed = name.isascii() and name.lower() == 'sp_helptext'
        else:
            allowed = name == 'sp_helptext'  # exact spelling even in a case-sensitive database
        if not allowed:
            raise ValueError('expected definition read')
        if self.take('@OBJNAME'):
            self.need('=')
        kind, value = self.parts[self.pos]
        if kind != 'string' or not re.fullmatch(IDENTIFIER + r'(?:\.' + IDENTIFIER + r')?', literal_value(value, {})):
            raise ValueError('expected local object name')
        self.pos += 1

    def batch(self):
        read = False
        while self.parts[self.pos][0] != 'end':
            if self.take(';'):
                continue
            if self.take('WITH'):
                self.comma_list(self.cte)
                self.select()
                read = True
            elif self.peek() == 'SELECT':
                self.select()
                read = True
            elif self.take('DECLARE'):
                self.comma_list(self.declare)
            elif self.take('SET'):
                self.session_option()
            elif self.take('EXEC', 'EXECUTE'):
                self.helptext()
                read = True
            else:
                return False
            if self.parts[self.pos][0] != 'end' and not self.take(';') and (
                    self.peek() not in ('SELECT', 'SET', 'DECLARE', 'EXEC', 'EXECUTE')):
                return False
        return read


def read_only_call(query, target):
    if not isinstance(query, str):  # opaque SQL is normalized to None; a literal read needs no specific route
        return False
    if target.tool in QUERY_TOOLS | ROW_TOOLS and isinstance(target.arguments, dict):
        params = target.arguments.get('parameters', {})
        if not isinstance(params, dict) or any(
                not isinstance(key, str) or not re.fullmatch(r'[A-Za-z_][A-Za-z0-9_]*', key) for key in params):
            return False  # the driver forms a SQL parameter declaration from these names
    try:
        if target.tool in ROW_TOOLS:
            args = target.arguments
            if not isinstance(args, dict):
                return False
            for field in ('whereClause', 'orderBy'):
                fragment = args[field] if field in args else input_value(args, {field.lower()})
                if fragment is not None and fragment != '':
                    if not isinstance(fragment, str):
                        return False
                    part = ReadBatch(fragment)
                    if field == 'orderBy':
                        part.comma_list(part.order_item)
                    else:
                        part.expression()
                    if part.parts[part.pos][0] != 'end':
                        return False
            return True
        if target.tool in READ_TOOLS:
            return query == 'SELECT 1'
        return ((target.tool in QUERY_TOOLS or not target.hub and target.arguments is None)
                and ReadBatch(query).batch())
    except (ValueError, RecursionError):
        return False


def predicates(parts):
    words = sql_words(parts)
    if words[:1] == ['('] and words[-1:] == [')']:
        depth = 0
        for i, word in enumerate(words):
            depth += (word == '(') - (word == ')')
            if not depth:
                break
        if i == len(words) - 1:
            yield from predicates(parts[1:-1])
            return
    groups = list(split_sql(parts, 'AND'))
    if len(groups) == 1:
        yield ' '.join(v for _, v in parts)
    else:
        for group in groups:
            yield from predicates(group)


def read_keys(text, parameters, qualifier='', *, source='', source_values=None):
    """Return proven target equalities, and whether at least one target filter was present."""
    comparison = r'(?:[<>!]\s*=|<\s*>|[<>=])'
    operands = SQL_LITERAL + (r'|' + IDENTIFIER + r'\s*\.\s*' + IDENTIFIER if source else '')
    key = re.compile(r'(?:ISNULL\s*\(\s*' + COLUMN + r'\s*,\s*' + SQL_LITERAL + r'\s*\)|' + COLUMN +
                     r')\s*(?:(?P<op>' + comparison + r')\s*(?P<single>' + operands +
                     r')|IN\s*\(\s*(?P<many>' + SQL_LITERAL + r'(?:\s*,\s*' + SQL_LITERAL + r')*)\s*\))', re.I)
    keys = {}
    filtered = False
    for part in predicates(tokens(text)):
        m = key.fullmatch(part)
        if not m:
            return None, False
        alias, col = (m[1], m[2]) if m[2] else (m[3], m[4])
        col = identifier(col)
        if ((alias and identifier(alias) != qualifier) or (source and not alias) or col.startswith(('@', '#'))):
            return None, False
        single, many = m['single'], m['many']
        ref = re.fullmatch(COLUMN, single) if source and single and not re.fullmatch(SQL_LITERAL, single, re.I) else None
        if ref:
            if not ref[1] or identifier(ref[1]) != source or m['op'] != '=' or m[2]:
                return None, False
            if source_values is None:
                continue  # a join key does not restrict the target to a known set of rows
            vals = {source_values[identifier(ref[2])]}
        elif single is not None:
            vals = {literal_value(single, parameters)}
        else:
            vals = {literal_value(v, parameters) for v in re.findall(SQL_LITERAL, many, re.I)}
        filtered = True
        if not m[2] and (many or m['op'] == '='):
            if col in keys and keys[col] != vals:
                return None, False  # SQL type/collation conversions can equate different lexical values
            keys[col] = vals
    return keys, filtered


def insert_keys(tail, params):
    row = r'\(\s*' + SQL_LITERAL + r'(?:\s*,\s*' + SQL_LITERAL + r')*\s*\)'
    m = re.fullmatch(r'\s*\(\s*(' + IDENTIFIER + r'(?:\s*,\s*' + IDENTIFIER + r')*)\s*\)'
                     r'\s*VALUES\s*(' + row + r'(?:\s*,\s*' + row + r')*)\s*', tail, re.I)
    if not m:
        return {}
    cols = [identifier(c.strip()) for c in m[1].split(',')]
    if len(set(cols)) != len(cols):
        return {}
    found = {col: set() for col in cols}
    for values in re.findall(row, m[2], re.I):
        vals = re.findall(SQL_LITERAL, values, re.I)
        if len(vals) != len(cols):
            return {}
        for col, val in zip(cols, vals):
            found[col].add(literal_value(val, params))
    return found


def merge_actions(tail, params):
    """Prove each MERGE action against a named target, not just its ON clause."""
    clauses = [' '.join(v for _, v in part) for part in split_sql(tokens(tail), 'WHEN')]
    on = list(split_sql(tokens(clauses[0]), 'ON'))
    if len(on) != 2 or len(clauses) < 2:
        return None
    header, condition = (' '.join(v for _, v in p) for p in on)
    shape = re.fullmatch(r'(?:AS\s+)?(' + IDENTIFIER + r')\s+USING\s+(.+)', header, re.I | re.S)
    if not shape:
        return None
    target_alias = identifier(shape[1])
    cols = IDENTIFIER + r'(?:\s*,\s*' + IDENTIFIER + r')*'
    row = SQL_LITERAL + r'(?:\s*,\s*' + SQL_LITERAL + r')*'
    values = re.fullmatch(r'\(\s*VALUES\s*\(\s*(' + row + r')\s*\)\s*\)\s+(?:AS\s+)?(' +
                          IDENTIFIER + r')\s*\(\s*(' + cols + r')\s*\)', shape[2], re.I)
    source_values = None
    if values:
        source_alias = identifier(values[2])
        names = [identifier(c.strip()) for c in values[3].split(',')]
        vals = re.findall(SQL_LITERAL, values[1], re.I)
        if len(names) != len(set(names)) or len(names) != len(vals):
            return None
        source_values = dict(zip(names, (literal_value(v, params) for v in vals)))
    else:
        table = re.fullmatch(NAME + r'\s+(?:AS\s+)?(' + IDENTIFIER + r')', shape[2], re.I)
        if not table:
            return None
        source_alias = identifier(table[1])
    if source_alias == target_alias:
        return None
    out = []
    for clause in clauses[1:]:
        action = re.fullmatch(r'(MATCHED|NOT\s+MATCHED(?:\s+BY\s+TARGET)?)(?:\s+AND\s+(.+?))?\s+THEN\s+(.+)',
                              clause, re.I | re.S)
        if not action:
            return None  # BY SOURCE affects rows outside the ON match
        condition_sql = condition + (' AND (' + action[2] + ')' if action[2] else '')
        found, filtered = read_keys(condition_sql, params, target_alias, source=source_alias, source_values=source_values)
        if found is None:
            return None
        tail_words = sql_words(tokens(action[3]))
        verb = tail_words[0]
        if set(tail_words[1:]) & (MUTATION | {'EXEC', 'EXECUTE', 'SELECT', 'OUTPUT', 'USE', 'INTO', 'FROM'}):
            return None
        if action[1].upper() == 'MATCHED':
            if not (verb == 'DELETE' and len(tail_words) == 1 or verb == 'UPDATE' and tail_words[1:2] == ['SET']):
                return None
        else:
            if verb != 'INSERT':
                return None
            # The ON match cannot prove keys for rows that do not match. Resolve the actual inserted values instead.
            refs = r'(?:' + SQL_LITERAL + r'|' + IDENTIFIER + r'\s*\.\s*' + IDENTIFIER + r')'
            insert = re.fullmatch(r'INSERT\s*\(\s*(' + cols + r')\s*\)\s*VALUES\s*\(\s*(' + refs +
                                  r'(?:\s*,\s*' + refs + r')*)\s*\)', action[3], re.I)
            if not insert:
                return None
            names = [identifier(c.strip()) for c in insert[1].split(',')]
            vals = [' '.join(v for _, v in p) for p in split_sql(tokens(insert[2]), ',')]
            if len(names) != len(set(names)) or len(names) != len(vals):
                return None
            found = {}
            for col, val in zip(names, vals):
                if re.fullmatch(SQL_LITERAL, val, re.I):
                    found[col] = {literal_value(val, params)}
                else:
                    ref = re.fullmatch(COLUMN, val)
                    if not ref or not ref[1] or identifier(ref[1]) != source_alias:
                        return None
                    if source_values is not None:
                        found[col] = {source_values[identifier(ref[2])]}
        out.append((verb, condition_sql if filtered else None, found))
    return out


def scoped_writes(query, target, route, level=0):
    """Conservative SQL subset for approvals. Unsupported writes are never implicitly approved."""
    parts = tokens(query)
    params = (target.arguments or {}).get('parameters', {}) if isinstance(target.arguments, dict) else {}
    if not isinstance(params, dict):
        return None
    if len({k.casefold() for k in params}) != len(params):
        return None
    params = {k.casefold(): str(v) for k, v in params.items() if isinstance(v, (str, int, float))}
    # Parse DDL bodies as definitions, not as statements being executed. GO ends a SQLCMD batch.
    batches, batch = [], []
    for part in parts:
        if part[0] == 'word' and part[1].upper() == 'GO':
            batches.append(batch)
            batch = []
        else:
            batch.append(part)
    batches.append(batch)
    sql_server, port, current_db = route
    writes = []
    for parts in batches:
        while parts:
            if parts[0] == ('symbol', ';'):
                parts = parts[1:]
                continue
            head = sql_words(parts)[0]
            if head == 'USE' and len(parts) >= 2 and parts[1][0] in ('word', 'identifier'):
                current_db = identifier(parts[1][1])
                parts = parts[2:]
                continue
            ddl = head in ('CREATE', 'ALTER') and any(w in ('PROC', 'PROCEDURE', 'VIEW', 'FUNCTION', 'TRIGGER')
                                                       for w in sql_words(parts[:4]))
            end = len(parts) if ddl else next((i for i, p in enumerate(parts) if p == ('symbol', ';')), len(parts))
            stmt, parts = parts[:end], parts[end:]
            source = ' '.join(v for _, v in stmt)
            words = sql_words(stmt)
            if sql_effect(source) == 'read':
                continue
            if 'USE' in words and not ddl:
                return None  # an embedded USE context could not be resolved by the statement parser
            nested = dynamic_sql(source) if level < 4 else None
            if nested is not None:
                inner = scoped_writes(nested, target, (sql_server, port, current_db), level + 1)
                if not inner:
                    return None
                writes.extend(inner)
                continue
            qualifier = ''
            if not MUTATION_HEAD.match(source):
                # SELECT INTO writes the destination, not the sources.
                if head != 'SELECT' or words.count('INTO') != 1 or set(words) & (MUTATION | {'EXEC', 'EXECUTE'}):
                    return None
                m = re.search(r'\bINTO\s+(' + NAME + r')', source, re.I)
                if not m:
                    return None
                verb, obj, tail = 'INTO', m[1], ''
            else:
                m = re.match(r'(?P<verb>INSERT|UPDATE|DELETE|MERGE|EXECUTE|EXEC|TRUNCATE|DROP|CREATE|ALTER)'
                             r'\s+(?:(?:OR\s+ALTER|TOP\s+\(\s*\d+\s*\)|TOP\s+\d+)\s+)?'
                             r'(?:(?:FROM|INTO|TABLE|PROC(?:EDURE)?|VIEW|FUNCTION|TRIGGER|IF\s+EXISTS)\s+)*'
                             r'(?P<name>' + NAME + r')(?P<tail>.*)', source, re.I | re.S)
                if not m:
                    return None
                verb, obj, tail = m['verb'].upper(), m['name'], m['tail']
                if verb in ('DROP', 'CREATE', 'ALTER', 'TRUNCATE') and not any(
                        w in ('TABLE', 'PROC', 'PROCEDURE', 'VIEW', 'FUNCTION', 'TRIGGER')
                        for w in words[1:4]):
                    return None
                if not ddl and verb != 'MERGE' and (set(sql_words(tokens(tail))) &
                                (MUTATION | {'EXEC', 'EXECUTE', 'INTO', 'USE', 'JOIN', 'OPENQUERY', 'OPENROWSET'})):
                    return None
                if verb in ('UPDATE', 'DELETE'):
                    from_parts = list(split_sql(tokens(tail), 'FROM'))
                    if len(from_parts) > 1:
                        if len(from_parts) != 2 or not re.fullmatch(IDENTIFIER, obj):
                            return None
                        table = re.fullmatch(r'(' + NAME + r')\s+(?:AS\s+)?(' + IDENTIFIER + r')(\s+WHERE\b.*)?',
                                             ' '.join(v for _, v in from_parts[1]), re.I | re.S)
                        if not table or identifier(table[2]) != identifier(obj):
                            return None  # only a single, directly bound target alias is provable here
                        qualifier, obj = identifier(obj), table[1]
                        tail = ' '.join(v for _, v in from_parts[0]) + (table[3] or '')
            names = [identifier(n) for n in re.split(r'\s*\.\s*', obj)]
            if len(names) > 3 or not names[-1] or names[-1].startswith(('@', '#')):
                return None
            if len(names) == 3 and not names[0]:
                return None
            db = names[0] if len(names) == 3 else current_db
            schema = names[-2] if len(names) >= 2 else ''
            obj = names[-1]
            where = None
            found = {}
            if verb == 'MERGE':
                if parts != [('symbol', ';')]:
                    return None  # SQL Server requires MERGE to end in a semicolon
                actions = merge_actions(tail, params)
                if not actions:
                    return None
                writes.extend(((sql_server, port, db), schema, obj, action, where, found)
                              for action, where, found in actions)
                continue
            if verb in ('UPDATE', 'DELETE'):
                where_parts = list(split_sql(tokens(tail), 'WHERE'))
                if len(where_parts) == 2:
                    source_where = ' '.join(v for _, v in where_parts[1])
                    try:
                        found, filtered = read_keys(source_where, params, qualifier or obj)
                        if filtered:
                            where = source_where
                    except KeyError:
                        found = None
                elif len(where_parts) != 1:
                    return None
                # Reject a trailing SQL statement even without a semicolon.
                if 'SELECT' in sql_words(tokens(tail)):
                    found = None
            elif verb in ('EXECUTE', 'EXEC'):
                arg = r'(?:@(\w+)\s*=\s*)?(' + SQL_LITERAL + ')'
                if obj == 'sp_executesql' or not re.fullmatch(r'\s*(?:' + arg +
                                                              r'(?:\s*,\s*' + arg + r')*)?\s*', tail, re.I):
                    return None
                try:
                    found = {m[1].casefold(): {literal_value(m[2], params)}
                             for m in re.finditer(arg, tail, re.I) if m[1]}
                except KeyError:
                    found = None
            elif verb == 'INSERT':
                try:
                    found = insert_keys(tail, params)
                except KeyError:
                    found = None
            writes.append(((sql_server, port, db), schema, obj, verb, where, found))
    return writes or None


def normalized_key(key):
    return re.sub(r'^mssql_', '', key.strip(), flags=re.I).casefold()


def eligible(key, target, route, dbs, names=()):
    """True if the alias or real database identity can resolve to this protected key."""
    k = normalized_key(key)
    protected_route = dbs.get(k)
    if normalized_key(target.alias) == k or any(n.casefold() == k for n in names):
        return True
    if target.server and server_name(target.server)[0] == k:
        return True  # older configurations sometimes list a server directly
    if not protected_route:
        return route[2] == k
    server, port, db = route
    ps, pp, pd = protected_route
    return bool(server or db) and (not server or (server, port) == (ps, pp)) and (not db or not pd or db == pd)


ALL_NEGATED = re.compile(r'(?:전체|모두)\s*(?:가|를|는|은)?\s*(?:빼고|제외|아니|말고|대신)|\bnot\s+all\b', re.I)
DELETE_REQUEST = re.compile(r'삭제\s*해|지워|\bdelete\b', re.I)
UPDATE_REQUEST = re.compile(r'(?:수정|변경|업데이트)\s*해|\bupdate\b', re.I)


def object_id(schema, obj):
    return schema + '.' + obj if schema else obj


def requests_filter(clause, where):
    """Match a verbatim WHERE or a literal condition the root user supplied."""
    run = RUN.search(clause)
    if not run:
        return False
    prefix = clause[:run.start()].rstrip()
    sql = tokens(where)
    marked = re.search(r'(?<!\w)WHERE\s+(.+)$', prefix, re.I | re.S)
    if marked:
        stated = tokens(marked[1], strict=False)
    elif re.search(r'\s조건으로$', prefix):
        stated = tokens(prefix.removesuffix('조건으로'), strict=False)[-len(sql):]
    else:
        return False

    def normalize(parts):
        return [(k, v.casefold() if k in ('word', 'identifier') else v) for k, v in parts]

    return normalize(sql) == normalize(stated)


def scope_approval(last, route, writes, key, keys, aliases):
    from ace_hosts import NOT_USER
    if not writes or NOT_USER.match(last):
        return None
    # Keep identifier markup, not quoted examples. Each object must belong to an execution clause.
    clean = re.sub(r'(?m)^\s*>.*$|(?s:\x60\x60\x60.*?\x60\x60\x60)', '', last)
    clauses = list(request_clauses(clean, approval=True))
    names = {n for n, r in aliases.items() if r == route} if route[0] and route[2] else set()
    names = tuple(names | {'mssql_' + n for n in names} | ({route[2]} - {''}))
    objects = {name for _, s, o, _, _, _ in writes for name in (o, object_id(s, o))}
    objects |= {name + '.sql' for name in objects}
    scope_names = set(names) | {key.casefold(), 'live', '운영'} | objects
    other_dbs = (set(aliases) | {r[2] for r in aliases.values()} | {k.casefold() for k in keys}) - scope_names
    for clause in clauses:
        visible = unquoted_request(clause)
        if REPORTED_REQUEST.search(visible):
            return None
        veto = NO_RUN.search(visible)
        if not veto:
            continue
        # A separate prohibition on the screen/source or a different named DB/object is not a cancellation.
        direct = re.fullmatch(r'\s*(?P<subject>[A-Z_][A-Z0-9_.-]*|[가-힣]+)\s*(?:DB\s*)?(?:은|는|을|를)\s*'
                              r'(?:(?:아직|절대)\s*)?(?:(?:실행|반영|적용|커밋|수정|업데이트|삭제|변경)\s*)?',
                              visible[:veto.start()], re.I)
        if not direct:
            return None
        subject = direct['subject'].casefold()
        if subject in scope_names or not (FILE_CONTEXT.fullmatch(subject) or subject in other_dbs or
                                          re.fullmatch(r'[a-z][a-z0-9]*_[a-z0-9_.]+', subject)):
            return None
    scoped = {}
    for _, schema, obj, verb, where, actual in writes:
        qualified = object_id(schema, obj)
        mention = (r'(?<![\w.])(?:' + re.escape(qualified) +
                   (r'|' + re.escape(obj) if schema in ('', 'dbo') else '') + r')(?:\.sql)?(?![A-Za-z0-9_.])')
        match = None
        for clause in clauses:
            named = re.search(mention, clause, re.I)
            if not named or ALL_NEGATED.search(clause):
                continue
            # “SP_X.sql 파일 반영해” names the deployment artifact, not a local-only file edit.
            request = re.sub(r'(\.sql(?:\x60|")?)\s+파일(?:을|를)?\s+(?=(?:반영|적용|실행|올려))',
                             r'\1 ', clause, flags=re.I)
            if not allows_text(request, key, names, generic=len(keys) == 1, objects=objects):
                continue
            if not GENERIC_REQUEST.search(clause):
                if DELETE_REQUEST.search(clause) and verb != 'DELETE':
                    continue
                if UPDATE_REQUEST.search(clause) and verb not in ('UPDATE', 'ALTER'):
                    continue
            clean_clause = re.sub(r'(?<![\w.])@(?=[A-Za-z_])|\x60', '', clause)
            expected = {}
            repeated = False
            for entry in USER_KEY.finditer(clean_clause):
                col, single, many = entry.groups()
                col = col.casefold()
                if col in expected:
                    repeated = True
                    break
                expected[col] = {literal_value(v, {}) for v in
                                 ([single] if single else re.findall(KEY_VALUE, many, re.I))}
            numbered = re.match(r'\x60?\s+(?P<id>[0-9]+)번(?:을|만)?(?=\s|$)', clause[named.end():])
            if numbered and verb in ('UPDATE', 'DELETE'):
                row = {numbered['id']}
                if 'id' in expected and expected['id'] != row:
                    continue
                expected['id'] = row
            if repeated or ROW_COUNT.search(clean_clause) and not expected:
                continue
            all_rows = ALL_ROWS.search(unquoted_request(clause))
            if verb in ('UPDATE', 'DELETE') and not all_rows:
                if actual is None or not where:
                    continue
                has_range = any(w in ('<', '>', '!') for w in sql_words(tokens(where)))
                if not expected and (not actual or has_range) and not requests_filter(clean_clause, where):
                    continue
            if expected and (not actual or any(col not in actual or not actual[col] <= vals
                                              for col, vals in expected.items())):
                continue
            if match is not None and match != expected:
                return None  # multiple different possible scopes; require one exact clause
            match = expected
        if match is None:
            return None
        previous = scoped.setdefault(qualified, match)
        if previous != match:
            return None
    return {'objects': sorted(scoped),
            'keys': {obj: {col: sorted(vals) for col, vals in scope.items()} for obj, scope in scoped.items()}}


def statement_hash(target, query):
    params = (target.arguments or {}).get('parameters', {}) if isinstance(target.arguments, dict) else {}
    return hashlib.sha256(json.dumps([target.tool, query, params], ensure_ascii=False, sort_keys=True,
                                     separators=(',', ':'), allow_nan=False).encode('utf-8')).hexdigest()


def approval_path(route, digest):
    identity = hashlib.sha256(json.dumps(route, separators=(',', ':')).encode()).hexdigest()
    return HUB_DIR / 'approvals' / (identity + '-' + digest + '.json')


def publish_approval(route, digest, scope):
    path = approval_path(route, digest)
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    now = time.time()
    for old in path.parent.glob('*.json'):
        if old != path:
            try:
                if now - old.stat().st_mtime > TTL:
                    old.unlink()
            except FileNotFoundError:
                pass
    name = None
    try:
        with tempfile.NamedTemporaryFile(mode='w', encoding='utf-8', dir=path.parent, delete=False) as f:
            name = f.name
            json.dump({'db': list(route), 'hash': digest, 'issued': now, 'expires': now + TTL, **scope}, f)
        os.replace(name, path)
    finally:
        if name and os.path.exists(name):
            os.unlink(name)


def consume_approval(route, digest, writes):
    path = approval_path(route, digest)
    claimed = path.with_name('.used-' + str(os.getpid()) + '-' + path.name)
    try:
        # A single atomic rename wins even for concurrent hub calls.
        os.replace(path, claimed)
    except FileNotFoundError:
        return False
    try:
        with claimed.open(encoding='utf-8') as f:
            record = json.load(f)
        now = time.time()
        return (record['db'] == list(route) and record['hash'] == digest and
                record['issued'] <= now < record['expires'] <= record['issued'] + TTL and
                set(record['objects']) == {object_id(s, o) for _, s, o, _, _, _ in writes} and all(
                    k in (actual or {}) and actual[k] <= set(v)
                    for _, s, o, _, _, actual in writes for k, v in record['keys'][object_id(s, o)].items()))
    except (OSError, ValueError, TypeError, KeyError):
        return False
    finally:
        claimed.unlink(missing_ok=True)


def need_protection():
    try:
        return bool(protected())
    except (OSError, ValueError):
        return True


def test_schema_read(query, target, inspect_rows=False):
    parts = tokens(query)
    if inspect_rows:
        words = sql_words(parts)
        if (words[:1] != ['SELECT'] or set(words) & {'USE', 'GO', 'EXEC', 'EXECUTE'} or
                ';' in words[:-1] or linked_target(parts)):
            return False
    elif not (target.tool in READ_TOOLS - {'get_table_data', 'read_table_rows'} and query == 'SELECT 1'):
        source = ' '.join(v if k != 'string' else '?' for k, v in parts)
        if not re.fullmatch(r'SELECT 1\s*;?', source, re.I):
            words = sql_words(parts)
            sources = re.findall(r'\b(?:FROM|JOIN)\s+(' + NAME + ')', source, re.I)
            if (words[:1] != ['SELECT'] or not sources or set(words) & {'USE', 'GO', 'EXEC', 'EXECUTE', 'APPLY'} or
                    words.count('FROM') + words.count('JOIN') != len(sources) or ',' in words[words.index('FROM'):] or
                    not all(re.fullmatch(r'(?:' + IDENTIFIER + r'\s*\.\s*)?(?:sys|information_schema)\s*\.\s*' +
                                         IDENTIFIER, n, re.I) for n in sources)):
                return False
    try:
        keys, aliases = protected(), routes(registry())
        route = physical(target, aliases)
        named = [(route[0], route[1], n.casefold()) for n in batch_targets(parts)]
        return bool(route[2] and (route[0] or not inspect_rows)) and not any(eligible(k, target, route, aliases) or any(
            eligible(k, Target(), dst, aliases, (dst[2],)) for dst in named) for k in keys)
    except (OSError, TypeError, ValueError, KeyError):
        return False


def approval_request(key, writes):
    phrases = []
    for _, schema, obj, verb, where, keys in writes:
        detail = ' 전체를' if verb in ('UPDATE', 'DELETE') and not where else ''
        for col, values in sorted((keys or {}).items() if where or verb not in ('UPDATE', 'DELETE') else ()):
            vals = ["'" + v.replace("'", "''") + "'" for v in sorted(values)]
            if vals:
                detail += ' ' + col + ('=' + vals[0] if len(vals) == 1 else ' IN (' + ', '.join(vals) + ')')
        if where and not keys:
            detail += ' WHERE ' + where
        phrases.append(f'{key} DB에 {object_id(schema, obj)}{detail} 실행해줘')
    return ' Ask the root user to type: ' + '; '.join(dict.fromkeys(phrases)) + '.'


def protected_deny(keys, detail=''):
    return ('[ACE] 보호 DB %s: 허용된 조회가 아니므로 사용자의 명시적 실행 지시가 필요합니다.' %
            ', '.join(sorted(keys))) + (' ' + detail if detail else '')


def decide(data, host='auto', *, hub=False, approvals=None):
    if not data.get('tool_name'):
        return BAD_EVENT if need_protection() else None
    last, root = '', False
    have_request = hub
    only_text = inspect_rows = False
    for query, target, ambiguous in sql_calls(data):
        if not have_request:
            last, root = latest_user(data, host)
            only_text = bool(last and text_only(last))
            if only_text and root:
                visible = unquoted_request(last)
                inspect_rows = bool(DB_INSPECTION.search(visible) and not NO_RUN.search(visible))
            have_request = True
        try:
            effect = sql_effect(query) if isinstance(query, str) and query.strip() else None
        except (ValueError, RecursionError):
            effect = None
        if only_text and not (effect == 'read' and not ambiguous and test_schema_read(query, target, inspect_rows)):
            return ('[ACE] Blocked: the user requested SQL text only. Only schema reads or explicitly requested '
                    'data reads on a confirmed non-protected DB are permitted.')
        if read_only_call(query, target):
            continue
        try:
            keys = protected()
            if not keys:
                continue
            aliases = routes(registry())
        except (OSError, TypeError, ValueError, KeyError):
            return BAD_CONFIG
        # Without -S a native client may use the local server, even with a named database.
        # A legacy localhost protection entry is server-wide, not a database alias.
        if (not target.server and target.tool in ('sqlcmd', 'osql') and 'localhost' not in aliases
                and any(normalized_key(k) == 'localhost' for k in keys)):
            return protected_deny({target.database or 'localhost'}, BAD_TARGET)
        route = physical(target, aliases)
        if hub:
            snapshot = data.get('hub_route')
            if (not isinstance(snapshot, dict) or target.alias.casefold() not in aliases or
                    route != (*server_name(snapshot['server'], snapshot.get('port')), snapshot['database'].casefold())):
                return '[ACE] Blocked: the database route changed; retry after the hub reloads its registry.'
        params = target.arguments.get('parameters') if isinstance(target.arguments, dict) else None
        contexts = list(context_sql(query, parameters=params)) if isinstance(query, str) else []
        names = [n for parts in contexts for n in batch_targets(parts)]
        initial = {k for k in keys if eligible(k, target, route, aliases)}
        try:
            writes = scoped_writes(query, target, route) if effect in ('write', 'unknown') else None
        except (ValueError, RecursionError, TypeError, KeyError):
            writes = None
        hits = {k for k in keys if any(eligible(k, Target(), dst, aliases) for dst, *_ in writes or ())}
        explicit = {k for k in keys if not writes and any(
            eligible(k, Target(), (route[0], route[1], n.casefold()), aliases, (n,)) for n in names)}
        matched = hits | initial | explicit
        known = bool(route[0] or route[2] or target.alias.casefold() in aliases)
        if effect == 'read' and not (matched or ambiguous or not known):
            continue  # keep the old read behavior on non-protected targets only
        # Cross-context operations without a provable target are unsafe even from a test alias.
        context_opaque = False
        if not writes:
            isolated = bool(route[0] and route[2] and route in aliases.values()) and all(
                normalized_key(k) in aliases and aliases[normalized_key(k)][:2] != route[:2] for k in keys)
            for parts in contexts:
                words = sql_words(parts)
                execs = [i for i, w in enumerate(words) if w in ('EXEC', 'EXECUTE')]
                dynamic = any(dynamic_argument(parts, words, i) is not None for i in execs)
                if (linked_target(parts) or {'OPENQUERY', 'OPENROWSET', 'OPENDATASOURCE'}.intersection(words) or
                        execs and 'AT' in words or dynamic and not isolated):
                    context_opaque = True
                    break
        if not (matched or ambiguous or not known or context_opaque):
            continue
        if effect is None:
            return protected_deny(matched, BAD_SQL) if matched else BAD_TARGET
        if (ambiguous or context_opaque or not writes or not writes[0][0][2] or
                len(matched) != 1 or target.tool in ROW_TOOLS or
                len({dst for dst, *_ in writes}) != 1):
            # A resolved single-context write from some client paths may start in a different DB.
            return protected_deny(matched, BAD_TARGET) if matched else BAD_TARGET
        key = next(iter(matched))
        actual = writes[0][0]
        # Do not issue a grant based on the initial alias for a write to another database.
        if not eligible(key, target if actual == route else Target(), actual, aliases):
            return protected_deny(matched, BAD_TARGET)
        if hub:
            if not consume_approval(actual, statement_hash(target, query), writes):
                return protected_deny(matched, 'A fresh, unused ACE approval for this exact SQL is required.')
        else:
            scope = scope_approval(last, actual, writes, key, keys, aliases) if root else None
            if not scope:
                question = approval_request(key, writes)
                if root and len(keys) != 1 and re.search(r'\b(?:운영|live)\b', last, re.I):
                    return protected_deny(matched, 'Please name the protected database explicitly; more than one is '
                                          'protected.' + question)
                return protected_deny(matched, 'The latest root user message does not explicitly authorize this '
                                      'write.' + question)
            if approvals is not None:
                from ace_apply_gate import guarded, protected_message, targets
                if targets(query) and not guarded(query):
                    return protected_message()
                if target.hub and target.alias.casefold() in aliases:
                    approvals.append((actual, statement_hash(target, query), scope))
    return None


def hub_main():
    try:
        job = json.load(sys.stdin)
        server, tool, args = job['connection'], job['tool'], job['arguments']
        name = 'mcp__mssql_' + server + '__mssql_' + tool.removeprefix('mssql_')
        reason = decide({'tool_name': name, 'tool_input': args, 'hub_route': job.get('route')}, hub=True)
    except (OSError, ValueError, TypeError, KeyError, AttributeError):
        reason = BAD_EVENT
    if reason:
        sys.stdout.buffer.write(reason.encode('utf-8') + b'\n')
        return 2
    return 0


def ag_event(event):
    import ace_antigravity
    try:
        return {**event, **ace_antigravity.ag_guard_event(event)}
    except (TypeError, ValueError, AttributeError):
        return {}


def main(argv):
    if '--hub' in argv:
        return hub_main()
    host = argv[argv.index('--host') + 1] if '--host' in argv[:-1] else 'auto'
    reason = None
    if os.environ.get('ACE_HOOK', '').strip().lower() != 'off':
        try:
            event = json.loads(sys.stdin.buffer.read().decode('utf-8-sig'))
            if not isinstance(event, dict):
                raise ValueError('expected a hook event')
            data = ag_event(event) if host == 'antigravity' else event
            approvals = []
            reason = decide(data, host, approvals=approvals)
            if not reason and data.get('tool_name'):
                import ace_apply_gate
                reason = (ace_apply_gate.decide_antigravity(event) if host == 'antigravity'
                          else ace_apply_gate.decide(data, host))
            if not reason:
                for approval in approvals:
                    publish_approval(*approval)
                if host == 'antigravity' and data.get('tool_name'):
                    import ace_antigravity
                    ace_antigravity.remember_whole_write(event)
        except (OSError, ValueError, TypeError, KeyError, AttributeError, ImportError, RecursionError):
            reason = BAD_EVENT if need_protection() else None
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
