"""Protect SQL targets. Deny unreadable guard events, not unprotected queries."""
import sys
import ace_io

ace_io.exit_if_off(__name__, 'gate')

import json
import os
import re
import stat

import ace_hosts
from ace_hosts import child_context

CONFIG = os.environ.get('ACE_CONFIG') or os.path.join(os.path.expanduser('~'), '.claude', 'ace', 'config.json')
HUB_DIR = os.environ.get('ACE_DBHUB_DIR') or os.path.join(os.path.expanduser('~'), '.claude', 'ace', 'dbhub')
BAD_EVENT = ace_io.BAD_EVENT
BAD_CONFIG = '[ACE] Unreadable protected DB settings.' + ace_io.DB_HELP
BAD_SQL = '[ACE] Unclassified SQL.' + ace_io.DB_HELP
BAD_TARGET = '[ACE] Unverified write target.' + ace_io.DB_HELP
SHELL_SQL = ace_hosts.SHELL_SQL
SHELL_PART = re.compile(r"""'(?:''|[^'])*'|"(?:`.|\\"|""|[^"])*"|[^\s'"#;|&{}()]+""")
SHELL_WORD = re.compile(r"""#[^\r\n]*|&&|\|\||[;|&\r\n{}()]|(?:%s)+|['"]""" % SHELL_PART.pattern)
SQLCMD_FLAGS = {'d': 'database', 'S': 'server', 'Q': 'query', 'q': 'query', 'i': 'file', 'v': 'variable'}
INVOKE_FLAGS = {'database': 'database', 'serverinstance': 'server', 'query': 'query', 'inputfile': 'file',
                'variable': 'variable', 'connectionstring': 'connectionstring'}
SHELL_END = {';', '|', '||', '&&', '&', '\r', '\n', '{', '}', '(', ')'}
SHELL_WRAPPERS = {'cmd': {'/c', '/k'}, 'powershell': {'-c', '-command'}, 'pwsh': {'-c', '-command'}}
SHELL_CWD = {'cd', 'chdir', 'pushd', 'popd', 'set-location', 'push-location', 'pop-location', 'sl'}
SHELL_TOOLS = ace_hosts.SHELL_TOOLS - {'local_shell'}
SQL_TOOLS = ace_hosts.SQL_TOOLS
MCP_WRAPPER = re.compile(r'\btools\.mcp__\w*(?:mssql|run_sql|execute_sql|sql_query)\w*\s*\(', re.I)
MUTATION = set('INSERT UPDATE DELETE MERGE TRUNCATE DROP ALTER CREATE GRANT REVOKE DENY UPDATETEXT '
               'WRITETEXT BULK BACKUP RESTORE DBCC RECONFIGURE KILL SEND RECEIVE'.split())
READ_PROCS = {'SP_HELPTEXT', 'SP_HELP', 'SP_HELPINDEX', 'SP_HELPSTATS', 'SP_COLUMNS', 'SP_TABLES',
              'SP_DESCRIBE_FIRST_RESULT_SET', 'SP_XML_PREPAREDOCUMENT', 'SP_XML_REMOVEDOCUMENT'}
READ_TOOLS = {'connect_database', 'disconnect_database', 'connection_status', 'list_database', 'list_databases',
              'list_schema_objects', 'describe_table', 'describe_table_columns', 'get_schema', 'get_table_data',
              'read_table_rows'}
# Statement heads of a read batch (a write is caught by MUTATION/INTO before these are checked).
HEAD = {'SELECT', 'WITH', 'DECLARE', 'SET', 'IF', 'ELSE', 'BEGIN', 'END', 'GO', 'PRINT', 'RETURN'}
MODULES = {'PROC', 'PROCEDURE', 'VIEW', 'FUNCTION', 'TRIGGER'}
TOKEN = re.compile(r"(?P<string>N?'(?:''|[^'])*')|(?P<identifier>\[(?:\]\]|[^\]])*\]|\"(?:\"\"|[^\"])*\")"
                   r"|(?P<word>[\w@#$]+)|(?P<symbol>[.,;()*+=<>!~%/&|^?:-])", re.I)
COMMENT_EDGE = re.compile(r'/\*|\*/')
NEWLINE = re.compile(r'[\r\n]')


class Target:
    def __init__(self, alias='', server='', database=''):
        self.alias, self.server, self.database = alias, server, database


def server_name(name, port=1433):
    """(host[\\instance], port) with local names folded to localhost."""
    name = re.sub(r'^(?:tcp|np|lpc):', '', (name or '').strip().lower())
    host, comma, suffix = name.rpartition(',')
    if comma:
        name, port = host, suffix
    local, sep, instance = name.partition('\\')
    if local in ('.', '(local)', 'localhost', '127.0.0.1', '::1', '[::1]'):
        name = 'localhost' + sep + instance
    return name, str(port or 1433)


def routes():
    return registry(HUB_DIR)[1]


def registry(folder, strict=True):
    """Keep registered spelling alongside case-insensitive server/port/database routes."""
    try:
        with open(os.path.join(folder, 'connections.json'), encoding='utf-8-sig') as f:
            conf = json.load(f)
    except FileNotFoundError:
        return {}, {}
    conns = conf.get('connections') if isinstance(conf, dict) else None
    if not isinstance(conns, dict):
        raise ValueError('invalid hub registry')
    aliases = {}
    for alias, c in conns.items():
        try:
            aliases[alias.casefold()] = (*server_name(c['server'], c.get('port')), str(c.get('database', '')).casefold())
        except (KeyError, TypeError, AttributeError):
            if strict:  # only the informational direct hint may ignore a broken entry
                raise ValueError('invalid connection')
    return conns, aliases


def protected():
    try:
        with open(CONFIG, encoding='utf-8-sig') as f:
            cfg = json.load(f)
    except FileNotFoundError:
        return []
    return protected_keys(cfg)


def protected_keys(cfg):
    keys = cfg.get('protected_db', []) if isinstance(cfg, dict) else None
    if not isinstance(keys, list) or any(not isinstance(k, str) or not k.strip() for k in keys):
        raise ValueError('protected_db must be a list of connection names')
    # a key may be written as the MCP server name (mssql_<NAME>); the connection name is <NAME>
    keys = [re.sub(r'^mssql_', '', k.strip(), flags=re.I) for k in keys]
    if any(not k for k in keys):
        raise ValueError('protected_db must be a list of connection names')
    return keys


def tokens(query, strict=True):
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


def sql_effect(query, level=0, parts=None):
    """Return read, write, or unknown. Only a literal read-only dynamic batch is exempt."""
    if parts is None:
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


def unquote(literal):
    return literal[literal.index("'") + 1:-1].replace("''", "'")


def literal_effect(literal, level):
    return sql_effect(unquote(literal), level + 1)


def batches(parts, level=0, keep=None):
    """Also inspect literal EXEC and sp_executesql bodies, not arbitrary string arguments."""
    if keep:
        parts = keep(parts)
    yield parts
    for i, (kind, value) in enumerate(parts):
        if kind != 'string' or not i:
            continue
        j = i - 1
        if j >= 2 and parts[j][1] == '=' and parts[j - 1][1].upper() == '@STMT':
            j -= 2
        proc = parts[j][1].strip('[]"').upper()
        if proc == '(' and j >= 3 and parts[j - 1][1] == '=' and parts[j - 2][1].startswith('@'):
            j -= 2  # EXEC @rc = (...)
        if proc == 'SP_EXECUTESQL' or (proc == '(' and j and parts[j - 1][1].upper() in ('EXEC', 'EXECUTE')):
            if level >= 4:
                raise ValueError('dynamic SQL nesting limit')
            yield from batches(tokens(unquote(value), strict=False), level + 1, keep)


def write_effect(parts):
    return 'unknown' if next(batch_targets(parts), None) is not None else 'write'


def explicit_targets(query, parts=None):
    """Fall back to tolerant scanning when strict classification failed."""
    yield from batch_targets(tokens(query, strict=False) if parts is None else parts)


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
        yield None, Target(), True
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
                    for query, target, ambiguous in shell_sql(command, cwd, depth + 1, executable == 'cmd'):
                        yield (None, target, True) if expands else (query, target, ambiguous)
                break
        return
    if not SHELL_SQL.fullmatch(executable):
        return
    values, opaque, ambiguous = {}, False, False
    native = executable in ('sqlcmd', 'osql')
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
    target = Target()
    for flag in ('server', 'database'):
        value = shell_value(values.get(flag, '')).strip()
        if re.search(r'[$%`{}]', value):
            ambiguous = True
        else:
            setattr(target, flag, value)
    if native and not target.server:
        target.server = 'localhost'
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
    yield None if opaque else query or None, target, ambiguous


@ace_io.cached
def sql_calls(data):
    return list(_sql_calls(data))


def _sql_calls(data):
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
        yield query, Target(alias=re.sub(r'^mssql_', '', server, flags=re.I)), not server
    elif name.lower().split('.')[-1] in SHELL_TOOLS or name.lower().split('__')[-1] in SHELL_TOOLS:
        cmd = input_value(inp, {'command', 'commandline', 'command_line', 'cmd', 'code'})
        if not isinstance(cmd, str):
            return
        if name.lower().split('.')[-1] == 'exec' and MCP_WRAPPER.search(cmd):
            yield None, Target(), True
        cwd = input_value(inp, {'cwd', 'workdir', 'workingdirectory', 'working_directory'}) if isinstance(inp, dict) else None
        cwd = cwd or data.get('cwd')
        shell = inp.get('shell') if isinstance(inp, dict) else None
        cmdline = isinstance(shell, str) and re.split(r'[/\\]', shell)[-1].lower() in ('cmd', 'cmd.exe')
        yield from shell_sql(cmd, cwd if isinstance(cwd, str) else None, cmdline=cmdline)


def names_match(name, key):
    name, key = name.lower(), key.lower()
    return name == key or name.endswith('_' + key)


def protected_hits(keys, target, names, aliases):
    """Match MCP aliases, registered server/database routes and explicit SQL targets."""
    hits, unsure = set(), False
    for key in keys:
        route = aliases.get(key.casefold())
        if any(names_match(n, key) or (route and n.casefold() == route[2]) for n in names):
            hits.add(key)
        if target.alias:
            if names_match(target.alias, key) or (route and aliases.get(target.alias.casefold()) == route):
                hits.add(key)
        elif route:  # sqlcmd against a registered connection: the same server and database
            if target.server and server_name(target.server)[0] != route[0]:
                continue
            if not target.database:
                unsure = True  # the login's default database is unknown
            elif target.database.casefold() == route[2]:
                hits.add(key)
        elif any(names_match(c, key) for c in (target.server, target.database) if c):
            hits.add(key)
        elif not target.database:
            unsure = True
    return hits, unsure


def executed(parts):
    """Drop CREATE/ALTER module batches: the body is stored, not run, and has its own approval."""
    out, start = [], 0
    for i in range(len(parts) + 1):
        if i == len(parts) or parts[i][0] == 'word' and parts[i][1].upper() == 'GO':
            head = [value.upper() for _, value in parts[start:start + 4]]
            if not (head and head[0] in ('CREATE', 'ALTER') and MODULES.intersection(head[1:])):
                out += parts[start:i + 1]
            start = i + 1
    return out


def unbounded_write(query, parts=None):
    """Only the outer WHERE of the same statement bounds a write."""
    for batch in batches(tokens(query, strict=False) if parts is None else parts, keep=executed):
        depth = 0
        pending = last = None
        for kind, value in batch:
            if kind not in ('word', 'symbol'):
                continue
            word = value.upper()
            if word in ('UPDATE', 'DELETE'):
                if last == 'THEN':  # a MERGE action has no WHERE of its own: keep the batch-wide rule
                    if not any(k == 'word' and v.upper() == 'WHERE' for k, v in batch):
                        return True
                elif pending is not None:
                    return True
                else:
                    pending = depth
            elif depth == pending:
                if word in {';', ')', 'GO', 'SELECT', 'INSERT', 'MERGE', 'EXEC', 'EXECUTE'}:
                    return True
                if word == 'WHERE':
                    pending = None
            depth += (word == '(') - (word == ')')
            last = word
        if pending is not None:
            return True
    return False


# Only the agent's question and a later reply are observable. Interpreting approval is the agent's job.
ASKED = re.compile(r'(?:적용|반영|실행|진행|넣)\s*(?:할까요|하시겠|해도\s*될까요|할지)|apply\s+(?:it|this)\?', re.I)
LOOKBACK_USER_TURNS = 12


@ace_io.cached
def conversation(data):
    if child_context(data) or os.environ.get('ACE_DISPATCH_CHILD'):
        return []
    if isinstance(data, ace_io.Event) and hasattr(data, 'ag_path'):
        from ace_antigravity import conversation_turns
        return conversation_turns(data.ag_path) if data.ag_path else None
    path = os.path.expanduser(str(data.get('transcript_path') or ''))
    if not path or not os.path.isfile(path):
        return None
    from ace_hints import tail_records
    try:
        cache = data if isinstance(data, ace_io.Event) else None
        if path.endswith('.zst'):
            records = ace_hosts.read_jsonl(path, strict=True)
            if cache is not None:
                cache.records = records
        else:
            records = tail_records(path, strict=True, cache=cache)
    except (OSError, ValueError, ImportError):
        return []
    turns = []
    for record in records:
        user = ace_hosts.user_message(record).strip()
        if user:
            turns.append(('user', user))
            continue
        text = ace_hosts.assistant_text(record).strip()
        if text:
            turns.append(('assistant', text))
    return turns


def confirmed(data, key):
    turns = conversation(data)
    if turns is None:  # no readable transcript: only Antigravity's own permission prompt ("ask") can approve
        return bool(data.get('_last_user'))
    # its own name, also as the MCP server name (mssql_<NAME>): one question opens one DB
    names = r'(?<![\w])(?:mssql_)?' + re.escape(key).replace('_', r'[_ ]') + r'(?![A-Za-z0-9_])'
    users_seen = 0
    for i in range(len(turns) - 1, -1, -1):
        role, text = turns[i]
        if role == 'user':
            users_seen += 1
            if users_seen > LOOKBACK_USER_TURNS:
                break
        elif re.search(names, text, re.I) and ASKED.search(text):
            return any(role == 'user' for role, _ in turns[i + 1:])  # the latest question about this DB was answered
    return False


def decide(data):
    if not data.get('tool_name'):
        return BAD_EVENT
    keys = None
    for query, target, ambiguous in sql_calls(data):
        try:
            parts = tokens(query) if isinstance(query, str) and query.strip() else None
            effect = sql_effect(query, parts=parts) if parts is not None else None
        except (ValueError, RecursionError):
            parts = effect = None
        if effect and isinstance(data, ace_io.Event):
            target.effect = effect
        if effect == 'read':
            continue  # reads pass on every DB, protected ones included
        try:
            if keys is None:
                keys = protected()
                aliases = routes() if keys else {}
        except (OSError, ValueError, TypeError, KeyError):
            return BAD_CONFIG  # no reliable list to rule out a protected target
        if not keys:
            continue
        names = list(explicit_targets(query, parts)) if isinstance(query, str) else []
        matched, unsure = protected_hits(keys, target, names, aliases)
        if not matched and not (ambiguous or unsure):
            continue
        if effect is None:
            return BAD_SQL
        if effect == 'unknown' or ambiguous or unsure or len(matched) != 1:
            return BAD_TARGET
        key = next(iter(matched))
        if not confirmed(data, key):
            return ('[ACE] Protected DB: if you have not asked, show SQL and keys; '
                    'ask %s에 적용할까요? Wait for approval.' % key + ace_io.DB_HELP)
        try:
            if unbounded_write(query, parts):
                return '[ACE] UPDATE/DELETE without WHERE on %s.' % key + ace_io.DB_HELP
        except ValueError:
            return BAD_SQL
    return None


def main(argv):
    ag = ace_io.host(argv) == 'antigravity'
    try:
        data = ace_io.event(strict=True)
        if ag:
            import ace_antigravity
            data = ace_antigravity.ag_guard_event(data)
        reason = decide(data)
    except Exception:
        reason = BAD_EVENT
    return ace_io.decision(reason, ag)


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
