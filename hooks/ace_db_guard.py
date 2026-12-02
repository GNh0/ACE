"""Guard SQL batches on Claude Code, Codex and Antigravity without connecting to a database.

Only MCP `mssql_*` tools and `sqlcmd` / `Invoke-Sqlcmd` in a shell are DB calls. In order: a "~문 줘" request (SQL as
text, no run verb) refuses every write on any DB; reads pass. With `protected_db` set, a call to a protected DB (MCP
alias, or sqlcmd -S/-d matched against the dbhub registry) passes when it only reads (no INTO, EXEC only of sp_help*
and definition reads); a write needs the root session's latest user message to name that DB (or 운영) with a run verb
and no negation, and an UPDATE/DELETE without WHERE also needs 전체/모두/all.
"""
import json
import os
import re
import stat
import sys
from dataclasses import dataclass

sys.dont_write_bytecode = True
import ace_hosts

CONFIG = os.environ.get('ACE_CONFIG') or os.path.join(os.path.expanduser('~'), '.claude', 'ace', 'config.json')
HUB_DIR = os.environ.get('ACE_DBHUB_DIR') or os.path.join(os.path.expanduser('~'), '.claude', 'ace', 'dbhub')
BAD_EVENT = '[ACE] Blocked: could not read the SQL tool event.'
BAD_CONFIG = '[ACE] Blocked: could not read the protected database configuration.'
BAD_SQL = '[ACE] Blocked: could not classify the SQL batch.'
BAD_TARGET = '[ACE] Blocked: could not verify the target of a potentially writing SQL batch.'
TEXT_BLOCK = ('[ACE] Blocked: the user asked for SQL text only. Give the statement as text; reads are fine, writes '
              'run only when the user asks to run them.')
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
# Statement heads of a read batch (a write is caught by MUTATION/INTO before these are checked).
HEAD = {'SELECT', 'WITH', 'DECLARE', 'SET', 'IF', 'ELSE', 'BEGIN', 'END', 'GO', 'PRINT', 'RETURN'}
TOKEN = re.compile(r"(?P<string>N?'(?:''|[^'])*')|(?P<identifier>\[(?:\]\]|[^\]])*\]|\"(?:\"\"|[^\"])*\")"
                   r"|(?P<word>[\w@#$]+)|(?P<symbol>[.,;()*+=<>!~%/&|^?:-])", re.I)
COMMENT_EDGE = re.compile(r'/\*|\*/')
NEWLINE = re.compile(r'[\r\n]')


@dataclass
class Target:
    alias: str = ''      # MCP server alias (mssql_<ALIAS>)
    server: str = ''     # sqlcmd -S / Invoke-Sqlcmd -ServerInstance
    database: str = ''   # sqlcmd -d / -Database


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
    """{alias: (server, port, database)} from the dbhub registry; {} when there is none."""
    try:
        with open(os.path.join(HUB_DIR, 'connections.json'), encoding='utf-8-sig') as f:
            conf = json.load(f)
    except FileNotFoundError:
        return {}
    conns = conf.get('connections') if isinstance(conf, dict) else None
    if not isinstance(conns, dict):
        raise ValueError('invalid hub registry')
    return {alias.casefold(): (*server_name(c['server'], c.get('port')), str(c.get('database', '')).casefold())
            for alias, c in conns.items()}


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


RUN = re.compile(r'(?<![가-힣])(?:실행|반영|적용|커밋|수정|업데이트|삭제|변경)\s*(?:해(?!도|야|보면|었|졌)|하세요|시켜)'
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


# A polite request ("반영해줄래?", "적용해 주실래요?") is a request, not a question about what happened.
POLITE_ASK = re.compile(r'(해|지워)\s*(?:줘|줄래요?|주실래요?|주세요|주시겠어요|줄\s*수\s*있(?:어|나)요?'
                        r'|주실\s*수\s*있(?:나요|을까요))\s*[?？]+')
# The user wants SQL as text ("UPDATE문 줘", "보정 쿼리 짜줘", "쿼리만"): no write runs on any DB.
STATEMENT = r'(?:[A-Za-z]+\s*문|(?:수정|조회|보정|삭제|업데이트|변경)\s*문|쿼리\s*(?:문|구문)?|구문|스크립트|SQL)'
TEXT_ONLY = re.compile(STATEMENT + r'\s*(?:만|을|를|으로)?\s*(?:짜\s*|만들어\s*|작성해\s*)?(?:줘|주세|줄래|주실래|달라|보여)'
                       r'|(?:쿼리|텍스트|SQL)\s*만(?![가-힣])|\b(?:sql|query)\s+only\b', re.I)
NEGATION = re.compile(r'하지\s*(?:는\s*)?(?:말|마|않)|말고|돌리지|(?<![가-힣])안\s*해|(?:실행|반영|적용|커밋)\s*(?:은|는)?\s*'
                      r'(?:전\b|금지|없이|말|마|않)|\b(?:do not|don.t|never)\b', re.I)
CLAUSE = re.compile(r'[.!?？;,\n]|(?<=하고)\s+|(?<=해서)\s+')
ALL_ROWS = re.compile(r'(?<![\w])(?:(?:전체|모두)(?![A-Za-z0-9_])|all\b)', re.I)


def text_only(last):
    """SQL as text and no clause that asks to run it."""
    t = ace_hosts.unquoted(last or '')
    return bool(TEXT_ONLY.search(t)) and not any(RUN.search(c) and not NEGATION.search(c) for c in CLAUSE.split(t))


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

    last = ace_hosts.unquoted(QUOTED_DB.sub(mark_target, POLITE_ASK.sub(r'\1줘.', last)))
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


def latest_user(data):
    """The latest real user message of the root session ('' inside a subagent or a dispatch/credit worker)."""
    if child_context(data) or any(os.environ.get(k) for k in ('ACE_DISPATCH_CHILD', 'CREDIT_FIRST_CHILD')):
        return ''
    if isinstance(data.get('_last_user'), str):  # Antigravity: lastUserInput of the event
        return data['_last_user']
    path = os.path.expanduser(str(data.get('transcript_path') or ''))
    if not path or not os.path.isfile(path):
        return ''
    from ace_hints import tail_records
    try:
        records = ace_hosts.read_jsonl(path, strict=True) if path.endswith('.zst') else tail_records(path, strict=True)
    except (OSError, ValueError, ImportError):
        return ''
    return next((s for record in reversed(records) if (s := ace_hosts.user_message(record).strip())), '')


def sql_calls(data):
    """Normalize SQL MCP calls and shell invocations to (query, Target, ambiguous target)."""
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
    """Protected keys the call reaches: the MCP alias (or another alias of the same server/DB), sqlcmd -S/-d against
    the registry (by name when the key is not registered), and DB names written in the batch (USE, 3-part names)."""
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


def unbounded_write(query):
    """An UPDATE/DELETE batch with no WHERE at all (object definitions are judged by their own approval)."""
    words = {v.upper() for k, v in tokens(query, strict=False) if k == 'word'}
    return bool(words & {'UPDATE', 'DELETE'}) and 'WHERE' not in words and not words & {'PROC', 'PROCEDURE', 'VIEW',
                                                                                        'FUNCTION', 'TRIGGER'}


# Protected DBs (user rule, 2026-12-02): the agent asks once whether to apply, showing the DB and the statement.
# After that, any go-ahead from the user opens writes to that DB for the rest of the conversation — "네", "ㅇㅇ",
# "적용해", "적용하라고 했잖아" all count, the DB name is not required in the reply — until the user says stop.
# Never ask twice. An apply request in the very first message still gets that one question.
ASKED = re.compile(r'(?:적용|반영|실행|진행|넣)\s*(?:할까요|하시겠|해도\s*될까요|할지)|답을\s*기다리|apply\s+(?:it|this)\?', re.I)
GO = re.compile(r'^\s*(?:네|예|응|ㅇㅇ|ㅇㅋ|ㅇ\b|오케이|ok|okay|yes|y\b|그래|좋아|맞아|해|해줘|진행|적용|반영|실행)'
                r'|(?:적용|반영|실행|진행|넣|돌려|처리)\s*(?:해|하라|하라고|하세요|해요|해줘|해 줘|해주세요|해 주세요|시켜)'
                r'|하라고\s*(?:했|하잖|했잖)', re.I)
LOOKBACK_USER_TURNS = 12


def conversation(data):
    """Root-session turns, oldest first, as (role, text); None when the host gives no transcript."""
    if child_context(data) or any(os.environ.get(k) for k in ('ACE_DISPATCH_CHILD', 'CREDIT_FIRST_CHILD')):
        return []
    path = os.path.expanduser(str(data.get('transcript_path') or ''))
    if not path or not os.path.isfile(path):
        return None
    from ace_hints import tail_records
    try:
        records = ace_hosts.read_jsonl(path, strict=True) if path.endswith('.zst') else tail_records(path, strict=True)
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
    if turns is None:
        return allows_text(latest_user(data), key)  # no transcript (Antigravity): the request must name the DB
    names = r'(?<![\w])' + re.escape(key).replace('_', r'[_ ]') + r'(?![A-Za-z0-9_])|(?<![가-힣])운영'
    question, users_seen = None, 0
    for i in range(len(turns) - 1, -1, -1):
        role, text = turns[i]
        if role == 'user':
            users_seen += 1
            if users_seen > LOOKBACK_USER_TURNS:
                break
        elif re.search(names, text, re.I) and ASKED.search(text):
            question = i  # the latest time the agent asked about this DB
            break
    if question is None:
        return False
    approved = False
    for role, text in turns[question + 1:]:
        if role != 'user':
            continue
        plain = ace_hosts.unquoted(text)
        asking = re.search(r'[?？]|되는지|될까|해도\s*(?:되|돼)|했어|했나|인지\s*(?:알려|확인)', plain)             and not re.search(r'했잖|하라고|줄래|주실래|주시겠|줄\s*수\s*있|해\s*줘', plain)
        if GO.search(plain) and not asking:
            approved = True
        elif NEGATION.search(plain):
            approved = False  # "stop" after the go-ahead withdraws it
    return approved


def decide(data):
    if not data.get('tool_name'):
        return BAD_EVENT
    last = None
    for query, target, ambiguous in sql_calls(data):
        try:
            effect = sql_effect(query) if isinstance(query, str) and query.strip() else None
        except (ValueError, RecursionError):
            effect = None
        if last is None:
            last = latest_user(data)
        if effect != 'read' and text_only(last):
            return TEXT_BLOCK
        if effect == 'read':
            continue  # reads pass on every DB, protected ones included
        try:
            keys = protected()
            aliases = routes() if keys else {}
        except (OSError, ValueError, TypeError, KeyError):
            return BAD_CONFIG  # no reliable list to rule out a protected target
        if not keys:
            continue
        names = list(explicit_targets(query)) if isinstance(query, str) else []
        matched, unsure = protected_hits(keys, target, names, aliases)
        if not matched and not (ambiguous or unsure):
            continue
        if effect is None:
            return BAD_SQL
        if effect == 'unknown' or ambiguous or unsure or len(matched) != 1:
            return BAD_TARGET
        key = next(iter(matched))
        if not confirmed(data, key):
            return ('[ACE] Blocked: the conversation does not explicitly authorize a write to %s yet (protected DB). Show the user the DB, the exact statement and '
                    'the affected keys, ask "%s에 적용할까요?", and run it only after the user says yes.' % (key, key))
        if unbounded_write(query) and not ALL_ROWS.search(ace_hosts.unquoted(last)):
            return ('[ACE] Blocked: UPDATE/DELETE without WHERE on %s. Run it only when the user says the whole table '
                    '(전체/모두).' % key)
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
