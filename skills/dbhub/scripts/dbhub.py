"""ACE dbhub: one local MSSQL MCP hub shared by Claude Code, Codex and Antigravity.

  python -B dbhub.py status                       Show installation, runtime and client configuration status
  python -B dbhub.py install [--from FILE] [--no-autostart] [--port N]
                                                  Migrate legacy npx mssql-mcp connections and sync all three clients
  python -B dbhub.py add NAME --server S --database D --user U (--password-prompt | --password-stdin | --password-env VAR | --password P)
                     [--port 1433] [--no-encrypt] [--no-trust-cert] [--legacy-tls] [--force]
  python -B dbhub.py set NAME [--server S] [--port P] [--database D] [--user U] [--password-prompt|--password-stdin]
                     [--encrypt on|off] [--trust-cert on|off] [--legacy-tls on|off]     Change only the supplied fields
  python -B dbhub.py rename OLD NEW               Rename the connection; updates protected_db and direct_db
  python -B dbhub.py enable|disable NAME ...      Show or hide the connection in clients
  python -B dbhub.py protect|unprotect NAME ...   Manage ACE protected databases (protected_db in ~/.claude/ace/config.json)
  python -B dbhub.py direct|undirect NAME ...     Dev DBs with no test copy: every chat treats "반영해" as already said
                                                  (direct_db in ~/.claude/ace/config.json; never a protected DB)
  python -B dbhub.py diagnose NAME ... [--fix]    Diagnose DNS, TCP, login, database access and TLS
                                                  (--fix: apply working encryption, TLS or certificate settings)
  python -B dbhub.py remove NAME
  python -B dbhub.py list                         List connections, protection and direct status without passwords
  python -B dbhub.py check [NAME ...] [--fix]     Run SELECT DB_NAME() through the hub (--fix: diagnose and apply working TLS settings)
  python -B dbhub.py sync [--dry]                 Sync connections.json to all three clients
  python -B dbhub.py start | stop | restart
  python -B dbhub.py ensure [--quiet] [--host claude|codex|antigravity]   (SessionStart hook) Start an installed hub if stopped

Runtime (never in the repository): $ACE_DBHUB_DIR or ~/.claude/ace/dbhub — connections.json (passwords; owner-only),
node_modules, vendor/, hub.log, backup/. Client server names are mssql_<NAME>; the tools keep mssql-mcp 3.0.0's names.
Managed client entries: names starting with mssql_ and legacy entries that run mssql-mcp. Other MCP servers are untouched.
"""
import hashlib
import io
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import time
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
SRC = os.path.join(os.path.dirname(HERE), 'hub')
HOME = os.path.expanduser('~')
RT = os.environ.get('ACE_DBHUB_DIR') or os.path.join(HOME, '.claude', 'ace', 'dbhub')
CONF = os.path.join(RT, 'connections.json')
LOG = os.path.join(RT, 'hub.log')
TASK = 'ace-dbhub'
WIN = os.name == 'nt'
PREFIX = 'mssql_'
CLAUDE = os.path.join(HOME, '.claude.json')
CODEX = os.path.join(os.environ.get('CODEX_HOME') or os.path.join(HOME, '.codex'), 'config.toml')
AGY = os.path.join(HOME, '.gemini', 'config', 'mcp_config.json')
MSSQL_MCP = '3.0.0'


def out(msg=''):
    try:
        sys.stdout.buffer.write((msg + '\n').encode('utf-8'))
        sys.stdout.flush()
    except (OSError, ValueError):
        pass  # 출력 파이프가 닫혀도 작업은 끝까지 한다


# ---------- files ----------

def read_json(path, default=None):
    try:
        with io.open(path, encoding='utf-8-sig') as f:
            return json.load(f)
    except (OSError, ValueError):
        return default


def write_text(path, text):
    tmp = path + '.tmp-dbhub'
    with io.open(tmp, 'w', encoding='utf-8', newline='\n') as f:
        f.write(text)
    os.replace(tmp, path)


def backup(path, label):
    if not os.path.isfile(path):
        return
    d = os.path.join(RT, 'backup')
    os.makedirs(d, exist_ok=True)
    shutil.copy2(path, os.path.join(d, '%s.%s.%s' % (os.path.basename(path), label, time.strftime('%Y%m%d_%H%M%S'))))


def owner_only(path):
    try:
        if WIN:
            user = os.environ.get('USERNAME', '')
            subprocess.run(['icacls', path, '/inheritance:r', '/grant:r', '%s:F' % user], capture_output=True)
        else:
            os.chmod(path, 0o600)
    except OSError:
        pass


def load_conf():
    return read_json(CONF, None)


def save_conf(conf):
    os.makedirs(RT, exist_ok=True)
    new = not os.path.exists(CONF)
    write_text(CONF, json.dumps(conf, ensure_ascii=False, indent=2) + '\n')
    if new:
        owner_only(CONF)


def port_of(conf=None):
    conf = conf or load_conf() or {}
    return int(conf.get('port') or 8765)


def active(conf):
    """Connections shown to the clients (a disabled one stays in connections.json but is left out)."""
    return [n for n, c in conf['connections'].items() if c.get('enabled', True)]


ACE_CFG = os.environ.get('ACE_CONFIG') or os.path.join(HOME, '.claude', 'ace', 'config.json')


def protected():
    return list((read_json(ACE_CFG, {}) or {}).get('protected_db') or [])


def direct():
    return list((read_json(ACE_CFG, {}) or {}).get('direct_db') or [])


def set_protected(names, key='protected_db'):
    cfg = read_json(ACE_CFG, {}) or {}
    cfg[key] = names
    os.makedirs(os.path.dirname(ACE_CFG), exist_ok=True)
    backup(ACE_CFG, 'ace-config')
    write_text(ACE_CFG, json.dumps(cfg, ensure_ascii=False, indent=2) + '\n')


def set_direct(names):
    set_protected(names, 'direct_db')


def drop_direct(name, why):
    """A name that now points somewhere else (replaced, moved, removed) loses its direct setting."""
    names = direct()
    if name in names:
        set_direct([x for x in names if x != name])
        out('%s is no longer apply-direct (%s); run `direct %s` again if it still applies.' % (name, why, name))


def same_target(a, b):
    keys = ('server', 'port', 'database')
    return all(str(a.get(k) or (1433 if k == 'port' else '')).strip().lower()
               == str(b.get(k) or (1433 if k == 'port' else '')).strip().lower() for k in keys)


def url(name, port):
    return 'http://127.0.0.1:%d/mcp/%s' % (port, urllib.request.quote(name))


# ---------- legacy discovery ----------

def legacy_env(v):
    if not isinstance(v, dict):
        return None
    cmd = ' '.join([str(v.get('command') or '')] + [str(a) for a in (v.get('args') or [])])
    env = v.get('env') or {}
    if 'mssql-mcp' in cmd or env.get('DB_SERVER'):
        return env if env.get('DB_SERVER') else None
    return None


def codex_envs(text):
    res = {}
    for m in re.finditer(r'^\[mcp_servers\.([^\].]+)\.env\]\s*\n(.*?)(?=^\[|\Z)', text, re.M | re.S):
        env = {}
        for line in m.group(2).split('\n'):
            r = re.match(r'''^\s*([A-Za-z_]\w*)\s*=\s*(?:"((?:[^"\\]|\\.)*)"|'([^']*)')\s*$''', line)
            if r:
                env[r.group(1)] = r.group(2) if r.group(2) is not None else r.group(3)
        if env.get('DB_SERVER'):
            res[m.group(1)] = env
    return res


def to_conn(env):
    c = {
        'server': env['DB_SERVER'],
        'port': int(env.get('DB_PORT') or 1433),
        'database': env.get('DB_DATABASE') or '',
        'user': env.get('DB_USER') or '',
        'password': env.get('DB_PASSWORD') or '',
        'encrypt': str(env.get('DB_ENCRYPT', 'true')).lower() != 'false',
        'trustServerCertificate': str(env.get('DB_TRUST_SERVER_CERTIFICATE', 'false')).lower() == 'true',
    }
    if 'tls-min-v1.0' in str(env.get('NODE_OPTIONS') or ''):
        c['tls'] = {'minVersion': 'TLSv1', 'ciphers': 'DEFAULT@SECLEVEL=0'}
    return c


def discover():
    """Legacy (per-client npx mssql-mcp) connections in the three clients: [(client, server_name, conn)]."""
    found = []
    cj = read_json(CLAUDE, {}) or {}
    for k, v in (cj.get('mcpServers') or {}).items():
        e = legacy_env(v)
        if e:
            found.append(('claude', k, to_conn(e)))
    try:
        with io.open(CODEX, encoding='utf-8') as f:
            for k, e in codex_envs(f.read()).items():
                found.append(('codex', k, to_conn(e)))
    except OSError:
        pass
    ag = read_json(AGY, {}) or {}
    for k, v in (ag.get('mcpServers') or {}).items():
        e = legacy_env(v)
        if e:
            found.append(('antigravity', k, to_conn(e)))
    return found


def ident(c):
    return '|'.join(str(c.get(x, '')).lower() for x in ('server', 'port', 'database', 'user'))


def merge(conns, found):
    """Add discovered connections not already present. Claude/Codex names (mssql_X → X) win over Antigravity ones."""
    seen = {ident(c): n for n, c in conns.items()}
    order = {'claude': 0, 'codex': 1, 'antigravity': 2}
    added = []
    for client, name, c in sorted(found, key=lambda x: order[x[0]]):
        if ident(c) in seen:
            continue
        n = name[len(PREFIX):] if name.startswith(PREFIX) else name
        n = re.sub(r'[^A-Za-z0-9_]', '_', n)
        base, i = n, 2
        while n in conns:
            n, i = '%s_%d' % (base, i), i + 1
        conns[n] = c
        seen[ident(c)] = n
        added.append((n, client, name))
    return added


# ---------- hub process ----------

def running(port=None):
    port = port or port_of()
    try:
        with urllib.request.urlopen('http://127.0.0.1:%d/status' % port, timeout=1.5) as r:
            return json.loads(r.read().decode('utf-8'))
    except Exception:
        return None


def port_open(port):
    s = socket.socket()
    s.settimeout(0.3)
    try:
        return s.connect_ex(('127.0.0.1', port)) == 0
    finally:
        s.close()


def node_bin():
    return shutil.which('node')


def task_exists():
    if not WIN:
        return False
    r = subprocess.run(['schtasks', '/query', '/tn', TASK], capture_output=True)
    return r.returncode == 0


def spawn():
    """Start the hub detached from this process (it must outlive the hook or session that started it)."""
    # 로그인 작업은 기본 런타임 폴더의 허브를 띄운다. 다른 폴더(ACE_DBHUB_DIR)면 직접 띄운다
    if WIN and not os.environ.get('ACE_DBHUB_DIR') and task_exists():
        subprocess.run(['schtasks', '/run', '/tn', TASK], capture_output=True)
        return
    node = node_bin()
    if not node:
        raise RuntimeError('node not found')
    with open(LOG, 'ab') as log:
        kw = dict(cwd=RT, stdin=subprocess.DEVNULL, stdout=log, stderr=log, close_fds=True)
        if WIN:
            flags = 0x08000000 | 0x00000200  # CREATE_NO_WINDOW | CREATE_NEW_PROCESS_GROUP
            try:
                subprocess.Popen([node, 'hub.mjs'], creationflags=flags | 0x01000000, **kw)  # + CREATE_BREAKAWAY_FROM_JOB
            except OSError:
                subprocess.Popen([node, 'hub.mjs'], creationflags=flags, **kw)
        else:
            subprocess.Popen([node, 'hub.mjs'], start_new_session=True, **kw)


def start(wait=8.0):
    if running():
        return True
    spawn()
    end = time.time() + wait
    while time.time() < end:
        if running():
            return True
        time.sleep(0.3)
    return False


def stop(port=None):
    port = port or port_of()
    st = running(port)
    if not st:
        return False
    pid = int(st.get('pid') or 0)
    if pid <= 0:
        return False
    if WIN:
        if subprocess.run(['taskkill', '/pid', str(pid), '/f'], capture_output=True).returncode:
            return False
    else:
        try:
            os.kill(pid, 15)
        except OSError:
            return False
    for _ in range(20):
        if not port_open(port):
            return True
        time.sleep(0.2)
    return not port_open(port)


def autostart(port):
    if not WIN:
        return 'skip (Windows only; SessionStart hooks start the hub elsewhere)'
    node = node_bin()
    vbs = os.path.join(RT, 'start-hub.vbs')
    write_text(vbs, 'Set sh = CreateObject("WScript.Shell")\r\nsh.CurrentDirectory = "%s"\r\n'
                    'sh.Run "cmd /c """"%s"" hub.mjs >> hub.log 2>&1""", 0, False\r\n' % (RT, node))
    ps = ("$a=New-ScheduledTaskAction -Execute 'wscript.exe' -Argument '//B \"%s\"';"
          "$t=New-ScheduledTaskTrigger -AtLogOn -User $env:USERNAME;"
          "$s=New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -ExecutionTimeLimit 0;"
          "Register-ScheduledTask -TaskName '%s' -Action $a -Trigger $t -Settings $s "
          "-Description 'ACE dbhub: shared MSSQL MCP hub' -Force | Out-Null") % (vbs, TASK)
    r = subprocess.run(['powershell', '-NoProfile', '-NonInteractive', '-Command', ps], capture_output=True)
    return 'task %s registered' % TASK if r.returncode == 0 else 'task registration failed: %s' % \
        r.stderr.decode('utf-8', 'replace').strip()[:200]


# ---------- install ----------

def file_hash(p):
    try:
        with open(p, 'rb') as f:
            return hashlib.sha256(f.read()).hexdigest()
    except OSError:
        return ''


def deploy_code():
    """Copy hub code into the runtime and (re)apply the patches. Returns True when something changed."""
    os.makedirs(RT, exist_ok=True)
    changed = False
    for f in ('hub.mjs', 'diag.mjs', 'package.json'):
        if file_hash(os.path.join(SRC, f)) != file_hash(os.path.join(RT, f)):
            shutil.copy2(os.path.join(SRC, f), os.path.join(RT, f))
            changed = True
    vend = os.path.join(RT, 'vendor', 'mssql-mcp')
    pkg = os.path.join(RT, 'node_modules', 'mssql-mcp')
    if not os.path.isdir(vend) and os.path.isdir(pkg):
        shutil.copytree(pkg, vend)
        changed = True
    for f, rel in (('connection.js', ('dist', 'src', 'db', 'connection.js')), ('config.js', ('dist', 'src', 'config.js'))):
        dst = os.path.join(vend, *rel)
        if os.path.isdir(vend) and file_hash(os.path.join(SRC, 'patch', f)) != file_hash(dst):
            shutil.copy2(os.path.join(SRC, 'patch', f), dst)
            changed = True
    return changed


def npm_install():
    npm = shutil.which('npm') or shutil.which('npm.cmd')
    if not npm:
        raise RuntimeError('npm not found')
    r = subprocess.run([npm, 'install', '--omit=dev', '--no-audit', '--no-fund'], cwd=RT, capture_output=True,
                       shell=WIN)
    if r.returncode != 0:
        raise RuntimeError('npm install failed: ' + r.stderr.decode('utf-8', 'replace')[-400:])
    ver = (read_json(os.path.join(RT, 'node_modules', 'mssql-mcp', 'package.json'), {}) or {}).get('version')
    if ver != MSSQL_MCP:
        raise RuntimeError('mssql-mcp %s installed, %s expected' % (ver, MSSQL_MCP))


def cmd_install(args):
    node = node_bin()
    if not node:
        out('Error: Node.js not found. Install Node.js 20 or later and retry.')
        return 1
    v = subprocess.run([node, '-v'], capture_output=True, text=True).stdout.strip()
    if int(re.sub(r'\D', ' ', v).split()[0] or 0) < 20:
        out('Error: Node.js %s — version 20 or later is required.' % v)
        return 1
    conf = load_conf() or {'port': 8765, 'connections': {}}
    if '--port' in args:
        conf['port'] = int(args[args.index('--port') + 1])
    if '--from' in args:
        src = read_json(args[args.index('--from') + 1], {}) or {}
        for n, c in (src.get('connections') or {}).items():
            conf['connections'].setdefault(n, c)
    added = merge(conf['connections'], discover())
    os.makedirs(RT, exist_ok=True)
    deploy_code()
    if not os.path.isdir(os.path.join(RT, 'node_modules', 'mssql-mcp')):
        out('npm install (mssql-mcp %s) ...' % MSSQL_MCP)
        npm_install()
    deploy_code()
    save_conf(conf)
    out('%d connections (%d migrated)' % (len(conf['connections']), len(added)))
    for n, client, old in added:
        out('  + %s  ← %s:%s' % (n, client, old))
    if not conf['connections']:
        out('No connections. Run add, then sync.')
    if not start():
        out('Error: the hub did not start. See %s.' % LOG)
        return 1
    out('Hub running: http://127.0.0.1:%d' % port_of(conf))
    cmd_check(['--fix'])
    cmd_sync([])
    if '--no-autostart' not in args:
        out('Autostart: ' + autostart(port_of(conf)))
    out('Done. Restart open Claude, Codex and Antigravity sessions to load the new settings.')
    return 0


# ---------- sync ----------

def managed(k, v):
    return k.startswith(PREFIX) or legacy_env(v) is not None or (
        isinstance(v, dict) and 'mssql-mcp' in ' '.join([str(v.get('command') or '')] + [str(a) for a in v.get('args') or []]))


def sync_json(path, label, entry, dry):
    j = read_json(path, None)
    if j is None:
        return '%s: not found (skipped)' % label
    conf = load_conf()
    port = port_of(conf)
    old = j.get('mcpServers') or {}
    nxt = {k: v for k, v in old.items() if not managed(k, v)}
    for n in active(conf):
        nxt[PREFIX + n] = entry(url(n, port))
    gone = sorted(k for k in old if managed(k, old[k]) and k not in nxt)
    if nxt == old:
        return '%s: no changes' % label
    if not dry:
        backup(path, label)
        j['mcpServers'] = nxt
        write_text(path, json.dumps(j, ensure_ascii=False, indent=2) + '\n')
    return '%s: synced %d connections%s' % (label, len(active(conf)), (' (removed: %s)' % ', '.join(gone)) if gone else '')


def sync_codex(dry):
    if not os.path.isfile(CODEX):
        return 'codex: not found (skipped)'
    with io.open(CODEX, encoding='utf-8') as f:
        text = f.read()
    conf = load_conf()
    port = port_of(conf)
    names = [PREFIX + n for n in active(conf)]
    parts = re.split(r'^(?=\[)', text, flags=re.M)
    enabled, tools, keep = {}, [], []
    insert_at, removed = -1, []
    for p in parts:
        h = re.match(r'^\[mcp_servers\.([^\].]+)((?:\.[^\]]+)?)\]', p)
        srv = h.group(1) if h else None
        is_legacy_env = bool(h and h.group(2) == '.env' and re.search(r'^\s*DB_SERVER\s*=', p, re.M))
        is_legacy = bool(h and not h.group(2) and re.search(r'mssql-mcp', p))
        if not h or not (srv.startswith(PREFIX) or is_legacy or is_legacy_env or
                         (h.group(2) == '.env' and srv in removed)):
            keep.append(re.sub(r'^# ACE dbhub:.*\n', '', p, flags=re.M))
            continue
        sub = h.group(2)
        if not sub:
            e = re.search(r'^\s*enabled\s*=\s*(true|false)', p, re.M)
            if e:
                enabled[srv] = e.group(1) == 'true'
            removed.append(srv)
            if insert_at < 0:
                insert_at = len(keep)
        elif sub.startswith('.tools.') and srv in names:
            tools.append(p)
    blocks = ''.join('[mcp_servers.%s]\nurl = "%s"\nenabled = %s\n\n' % (
        PREFIX + n, url(n, port), 'true' if enabled.get(PREFIX + n, True) else 'false') for n in active(conf))
    gen = '# ACE dbhub: mssql_* entries below are generated by `dbhub.py sync`; edit connections.json instead.\n' + \
        blocks + ''.join(tools)
    if insert_at < 0:
        keep.append('\n' + gen)
    else:
        keep.insert(insert_at, gen)
    new = ''.join(keep)
    if new == text:
        return 'codex: no changes'
    if not dry:
        backup(CODEX, 'codex')
        write_text(CODEX, new)
    return 'codex: synced %d connections (kept %d per-tool settings)' % (len(names), len(tools))


def cmd_sync(args):
    if not load_conf():
        out('The hub is not installed. Run install first.')
        return 1
    dry = '--dry' in args
    out(sync_json(CLAUDE, 'claude', lambda u: {'type': 'http', 'url': u}, dry))
    out(sync_codex(dry))
    out(sync_json(AGY, 'antigravity', lambda u: {'serverUrl': u}, dry))
    if dry:
        out('(dry run: no changes)')
    return 0


# ---------- add / remove / list / check ----------

def opt(args, name, default=None):
    return args[args.index(name) + 1] if name in args[:-1] else default


def read_password(args, name):
    """--password-prompt (hidden prompt; never enters the conversation) | --password-stdin | --password-env VAR |
    --password P. None when none is given."""
    if '--password-prompt' in args:
        import getpass
        return getpass.getpass('%s password (hidden): ' % name)
    if '--password-stdin' in args:
        return sys.stdin.readline().rstrip('\r\n')
    if '--password-env' in args:
        return os.environ.get(opt(args, '--password-env'), '')
    return opt(args, '--password')


def tcp_probe(host, port):
    """'ok' | 'dns' (name not found) | 'timeout' | 'refused' | other error text."""
    try:
        infos = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    except socket.gaierror:
        return 'dns'
    last = 'timeout'
    for fam, typ, proto, _, addr in infos[:3]:
        s = socket.socket(fam, typ, proto)
        s.settimeout(5)
        try:
            s.connect(addr)
            return 'ok'
        except socket.timeout:
            last = 'timeout'
        except ConnectionRefusedError:
            last = 'refused'
        except OSError as e:
            last = str(e)
        finally:
            s.close()
    return last


def run_diag(name):
    node = node_bin()
    if not node or not os.path.isfile(os.path.join(RT, 'diag.mjs')):
        return None
    r = subprocess.run([node, 'diag.mjs', name], cwd=RT, capture_output=True, timeout=120)
    try:
        return json.loads(r.stdout.decode('utf-8', 'replace').strip().splitlines()[-1])
    except (ValueError, IndexError):
        return None


LOGIN_NUMBERS = {
    18456: 'Invalid account or password',
    18452: 'The server allows only Windows authentication. Enable SQL Server and Windows Authentication mode.',
    18470: 'The account is disabled. Ask a DBA to enable it.',
    18486: 'The account is locked after repeated login failures. Ask a DBA to unlock it.',
    18487: 'The password expired. Change it, then run set NAME --password-prompt.',
    18488: 'The account requires a password change on first login. Change it in SSMS, then run set NAME --password-prompt.',
}


def diagnose(name, apply_fix=False):
    """Find why a connection fails and say how to fix it. Returns True when a fix was applied and works."""
    conf = load_conf()
    c = conf['connections'][name]
    host, port = c['server'], int(c.get('port') or 1433)
    out('[diagnosis] %s  (%s:%d / %s / %s)' % (PREFIX + name, host, port, c.get('database'), c.get('user')))
    net = tcp_probe(host, port)
    if net == 'dns':
        out('  Cause: cannot resolve server address "%s".' % host)
        out('  Check the address, internal DNS and VPN. Fix: set %s --server <address>' % name)
        return False
    if net == 'timeout':
        out('  Cause: %s:%d did not respond within 5 seconds (network, not account or database).' % (host, port))
        out('  Check VPN, firewall, server availability and port. To change the port: set %s --port <port>' % name)
        return False
    if net == 'refused':
        out('  Cause: the host responds, but SQL Server does not accept connections on port %d.' % port)
        out('  Check the port (fixed port or SQL Browser for a named instance), TCP/IP settings and service status.')
        return False
    if net != 'ok':
        out('  Cause: network error — %s' % net)
        return False
    out('  Network: %s:%d is reachable' % (host, port))
    d = run_diag(name)
    if not d or d.get('error'):
        out('  Diagnosis failed: %s' % ((d or {}).get('error') or 'node diag.mjs'))
        return False
    res = {r['label']: r for r in d['results']}
    first, master = res.get('as-is'), res.get('master')
    if first and first['ok']:
        out('  The connection now works; the failure may have been transient. Recheck with check %s.' % name)
        return True
    num, msg = first.get('number'), first.get('message') or ''
    out('  Server response: %s%s' % (('[%s] ' % num) if num else '', msg[:200]))
    fixed = next((r for r in d['results'] if r['label'] not in ('as-is', 'master') and r['ok']), None)
    if master and master['ok'] and not fixed:
        dbs = [r['name'] for r in (master.get('rows') or [])]
        out('  Cause: the login succeeds, but database "%s" cannot be opened. Verify its name and login permissions.' % c.get('database'))
        import difflib
        near = difflib.get_close_matches(c.get('database') or '', dbs, n=3, cutoff=0.5)
        if near:
            out('  Similar database: %s. Fix: set %s --database %s' % (', '.join(near), name, near[0]))
        if dbs:
            out('  Databases accessible to this login (%d): %s%s' % (len(dbs), ', '.join(dbs[:20]), ' …' if len(dbs) > 20 else ''))
        else:
            out('  No user databases are accessible. Ask a DBA for permissions or user mapping.')
        return False
    if fixed:
        labels = {'encrypt-off': ('Disabling encryption works (the server does not support compatible TLS encryption)', ['--encrypt', 'off']),
                  'legacy-tls': ('Allowing legacy TLS (1.0 or weaker ciphers) works', ['--legacy-tls', 'on']),
                  'encrypt-off+legacy-tls': ('Disabling encryption and allowing legacy TLS works', ['--encrypt', 'off', '--legacy-tls', 'on']),
                  'trust-cert': ('Trusting the server certificate works (self-signed certificate)', ['--trust-cert', 'on'])}
        why, flags = labels[fixed['label']]
        out('  Cause: %s.' % why)
        if apply_fix:
            cmd_set_quiet(name, flags)
            out('  Fixed: applied set %s %s' % (name, ' '.join(flags)))
            return True
        out('  Fix: set %s %s' % (name, ' '.join(flags)))
        return False
    if num in LOGIN_NUMBERS or 'Login failed' in msg or '로그인하지 못했습니다' in msg:
        out('  Cause: %s.' % LOGIN_NUMBERS.get(num, LOGIN_NUMBERS[18456]))
        if num in (None, 18456):
            out('  Check account "%s", password case/special characters and whether the same login works in another client. '
                'To re-enter the password: set %s --password-prompt' % (c.get('user'), name))
        return False
    low = msg.lower()
    if 'certificate' in low or 'self signed' in low or 'self-signed' in low:
        out('  Cause: server certificate verification failed. Fix: set %s --trust-cert on' % name)
    elif 'timeout' in low or first.get('code') == 'ETIMEOUT':
        out('  Cause: the port is open, but the login timed out. Retry check %s and inspect server or network load if it persists.' % name)
    elif 'hang up' in low or 'econnreset' in low or first.get('code') == 'ESOCKET':
        out('  Cause: the server drops the connection immediately. All TLS options failed. Check the server TLS settings and port.')
    else:
        out('  Cause unknown. Report the server response above.')
    return False


def cmd_set_quiet(name, flags):
    conf = load_conf()
    c = conf['connections'][name]
    pairs = dict(zip(flags[::2], flags[1::2]))
    if '--encrypt' in pairs:
        c['encrypt'] = onoff(pairs['--encrypt'])
    if '--trust-cert' in pairs:
        c['trustServerCertificate'] = onoff(pairs['--trust-cert'])
    if '--legacy-tls' in pairs:
        if onoff(pairs['--legacy-tls']):
            c['tls'] = {'minVersion': 'TLSv1', 'ciphers': 'DEFAULT@SECLEVEL=0'}
        else:
            c.pop('tls', None)
    backup(CONF, 'conf')
    save_conf(conf)


def cmd_diagnose(args):
    conf = load_conf()
    names = [a for a in args if not a.startswith('-')]
    if not conf or not names or any(n not in conf['connections'] for n in names):
        out('Usage: diagnose NAME [NAME ...] [--fix]')
        return 1
    bad = 0
    for n in names:
        if not diagnose(n, '--fix' in args):
            bad += 1
    if '--fix' in args and bad < len(names):
        time.sleep(0.8)
        cmd_sync([])
    return 1 if bad else 0


def test_and_report(name, conf, fix=True):
    start()
    time.sleep(0.8)  # 허브가 connections.json 변경을 읽을 시간
    ok, line = check_one(name, port_of(conf))
    out(line)
    if ok:
        return True
    if diagnose(name, apply_fix=fix):
        time.sleep(0.8)
        ok, line = check_one(name, port_of(conf))
        out(line)
        if ok:
            return True
    out('Settings saved. To edit: set %s ...; to remove: remove %s.' % (name, name))
    return False


def cmd_add(args):
    conf = load_conf()
    if not conf:
        out('The hub is not installed. Run install first.')
        return 1
    if not args or args[0].startswith('-'):
        out('Usage: add NAME --server S --database D --user U --password-stdin')
        return 1
    name = args[0]
    if not re.match(r'^[A-Za-z0-9_]+$', name):
        out('Names may contain only letters, digits and underscores.')
        return 1
    if name in conf['connections'] and '--force' not in args:
        out('%s already exists. Use --force to replace it.' % name)
        return 1
    pw = read_password(args, name) or ''
    for req in ('--server', '--database', '--user'):
        if not opt(args, req):
            out('%s is required.' % req)
            return 1
    c = {'server': opt(args, '--server'), 'port': int(opt(args, '--port', 1433)), 'database': opt(args, '--database'),
         'user': opt(args, '--user'), 'password': pw, 'encrypt': '--no-encrypt' not in args,
         'trustServerCertificate': '--no-trust-cert' not in args}
    if '--legacy-tls' in args:
        c['tls'] = {'minVersion': 'TLSv1', 'ciphers': 'DEFAULT@SECLEVEL=0'}
    conf['connections'][name] = c
    save_conf(conf)
    out('Added: %s → %s:%d/%s' % (name, c['server'], c['port'], c['database']))
    drop_direct(name, 'replaced')
    test_and_report(name, conf)
    return cmd_sync([])


def onoff(v):
    return str(v).lower() in ('on', 'true', '1', 'yes', 'y')


def cmd_set(args):
    """Change some fields of one connection; the rest stay."""
    conf = load_conf()
    if not conf or not args or args[0] not in conf['connections']:
        out('Usage: set NAME [--server S] [--port P] [--database D] [--user U] [--password-prompt|--password-stdin] '
            '[--encrypt on|off] [--trust-cert on|off] [--legacy-tls on|off]')
        return 1
    name = args[0]
    c = dict(conf['connections'][name])
    changed = []
    for flag, key, conv in (('--server', 'server', str), ('--port', 'port', int), ('--database', 'database', str),
                            ('--user', 'user', str), ('--encrypt', 'encrypt', onoff),
                            ('--trust-cert', 'trustServerCertificate', onoff)):
        v = opt(args, flag)
        if v is not None:
            c[key] = conv(v)
            changed.append(key)
    v = opt(args, '--legacy-tls')
    if v is not None:
        if onoff(v):
            c['tls'] = {'minVersion': 'TLSv1', 'ciphers': 'DEFAULT@SECLEVEL=0'}
        else:
            c.pop('tls', None)
        changed.append('legacy-tls')
    pw = read_password(args, name)
    if pw is not None:
        c['password'] = pw
        changed.append('password')
    if not changed:
        out('No fields to change.')
        return 1
    backup(CONF, 'conf')
    conf['connections'][name] = c
    save_conf(conf)
    out('Updated: %s (%s)' % (name, ', '.join(changed)))
    if set(changed) & {'server', 'port', 'database'}:
        drop_direct(name, 'it now points to another database')
    test_and_report(name, conf, fix=False)
    return cmd_sync([])


def cmd_rename(args):
    conf = load_conf()
    if not conf or len(args) < 2 or args[0] not in conf['connections']:
        out('Usage: rename OLD NEW')
        return 1
    old, new = args[0], args[1]
    if not re.match(r'^[A-Za-z0-9_]+$', new) or new in conf['connections']:
        out('The new name is invalid or already exists.')
        return 1
    backup(CONF, 'conf')
    conf['connections'] = {(new if k == old else k): v for k, v in conf['connections'].items()}
    save_conf(conf)
    out('Renamed: mssql_%s → mssql_%s' % (old, new))
    for get, put, label in ((protected, set_protected, 'protected'), (direct, set_direct, 'direct')):
        names = get()
        if old in names:
            put([new if x == old else x for x in names])
            out('Updated the %s list: %s → %s' % (label, old, new))
    return cmd_sync([])


def cmd_enable(args, on):
    conf = load_conf()
    if not conf or not args or any(a not in conf['connections'] for a in args):
        out('Usage: %s NAME [NAME ...]' % ('enable' if on else 'disable'))
        return 1
    for n in args:
        if on:
            conf['connections'][n].pop('enabled', None)
        else:
            conf['connections'][n]['enabled'] = False
    save_conf(conf)
    out('%s: %s (settings remain in connections.json)' % ('enabled' if on else 'Disabled (hidden from clients)', ', '.join(args)))
    return cmd_sync([])


def cmd_protect(args, on):
    conf = load_conf() or {'connections': {}}
    if not args:
        out('Usage: %s NAME [NAME ...]' % ('protect' if on else 'unprotect'))
        return 1
    unknown = [a for a in args if a not in conf['connections']]
    if unknown and on:
        out('Unknown connections: %s' % ', '.join(unknown))
        return 1
    prot = protected()
    nxt = sorted(set(prot) | set(args)) if on else [x for x in prot if x not in args]
    if nxt == prot:
        out('No change. Configured protection: %s' % (', '.join(prot) or '(none)'))
        return 0
    set_protected(nxt)
    out('Configured protection %s: %s. Current list: %s' % ('added' if on else 'removed', ', '.join(args), ', '.join(nxt) or '(none)'))
    if on:
        out('(The ACE DB guard lets writes to this connection run only after the agent asks "<connection>에 적용할까요?" and the user answers.)')
        for a in args:
            drop_direct(a, 'protected now')
    return 0


def cmd_direct(args, on):
    """Dev DBs with no test copy: new chats on every host treat "반영해" as already said (ace_hints bootstrap)."""
    conf = load_conf() or {'connections': {}}
    if not args:
        out('Usage: %s NAME [NAME ...]' % ('direct' if on else 'undirect'))
        return 1
    names = direct()
    if not on:
        nxt = [x for x in names if x not in args]
        if nxt != names:
            set_direct(nxt)
        out('Apply-direct removed: %s. Current list: %s' % (', '.join(args), ', '.join(nxt) or '(none)'))
        return 0
    unknown = [a for a in args if a not in conf['connections']]
    if unknown:
        out('Unknown connections: %s' % ', '.join(unknown))
        return 1
    prot = protected()
    conns = conf['connections']
    clash = ['%s (%s)' % (a, ', '.join(p for p in prot if p == a or p in conns and same_target(conns[p], conns[a])))
             for a in args if any(p == a or p in conns and same_target(conns[p], conns[a]) for p in prot)]
    if clash:
        out('Refused: protected, or the same database as a protected connection: %s. A live DB stays protected.'
            % '; '.join(clash))
        return 1
    nxt = sorted(set(names) | set(args))
    if nxt != names:
        set_direct(nxt)
    out('Apply-direct: %s. Current list: %s' % (', '.join(args), ', '.join(nxt)))
    out('(New chats on Claude Code, Codex and Antigravity treat "반영해" as already said for these connections; '
        'text-only requests stay text only. Run `undirect` or `protect` when the project goes live.)')
    return 0


def cmd_remove(args):
    conf = load_conf()
    if not conf or not args:
        out('Usage: remove NAME')
        return 1
    if args[0] not in conf['connections']:
        out('%s not found.' % args[0])
        return 1
    backup(CONF, 'conf')
    del conf['connections'][args[0]]
    save_conf(conf)
    out('Removed: %s' % args[0])
    drop_direct(args[0], 'removed')
    return cmd_sync([])


def cmd_list(args):
    conf = load_conf()
    if not conf:
        out('The hub is not installed.')
        return 1
    prot, dire = set(protected()), set(direct())
    for n, c in conf['connections'].items():
        flags = [f for f, on in (('no-encrypt', not c.get('encrypt', True)), ('legacy-tls', 'tls' in c)) if on]
        role = 'protected' if n in prot else 'direct   ' if n in dire else '         '
        out('%-26s %s %s  %s:%s/%s  %s %s' % (
            PREFIX + n, 'enabled' if c.get('enabled', True) else 'disabled', role, c.get('server'),
            c.get('port'), c.get('database'), c.get('user'), ' '.join(flags)))
    out('%d connections (%d enabled); hub %s' % (len(conf['connections']), len(active(conf)), 'running' if running() else 'stopped'))
    return 0


def mcp_call(name, port, body, timeout=40):
    req = urllib.request.Request(url(name, port), data=json.dumps(body).encode('utf-8'), method='POST', headers={
        'content-type': 'application/json', 'accept': 'application/json, text/event-stream',
        'mcp-protocol-version': '2025-06-18'})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode('utf-8'))


def check_one(name, port):
    t0 = time.time()
    try:
        r = mcp_call(name, port, {'jsonrpc': '2.0', 'id': 1, 'method': 'tools/call', 'params': {
            'name': 'mssql_run_sql_query', 'arguments': {'query': 'SELECT DB_NAME() AS db, @@SERVERNAME AS srv'}}})
        res = r.get('result') or {}
        row = ((res.get('structuredContent') or {}).get('recordset') or [None])[0]
        ms = int((time.time() - t0) * 1000)
        if res.get('isError') or not row:
            txt = ((res.get('content') or [{}])[0].get('text') or json.dumps(r))[:160]
            return False, 'FAIL %-22s %5dms %s' % (name, ms, txt)
        return True, 'OK   %-22s %5dms %s @ %s' % (name, ms, row.get('db'), row.get('srv'))
    except Exception as e:
        return False, 'FAIL %-22s %s' % (name, str(e)[:160])


def cmd_check(args):
    conf = load_conf()
    if not conf:
        out('The hub is not installed.')
        return 1
    if not running() and not start():
        out('Could not start the hub. See %s.' % LOG)
        return 1
    names = [a for a in args if not a.startswith('-')] or active(conf)
    from concurrent.futures import ThreadPoolExecutor
    with ThreadPoolExecutor(max_workers=16) as ex:
        res = list(ex.map(lambda n: check_one(n, port_of(conf)), names))
    for _, line in res:
        out(line)
    if any(not ok for ok, _ in res):
        again = []
        for n, (ok, line) in zip(names, res):
            if not ok and diagnose(n, apply_fix='--fix' in args):
                time.sleep(1.0)  # 허브가 바뀐 설정을 읽을 시간
                ok, line = check_one(n, port_of(conf))
                out(line)
            again.append((ok, line))
        res = again
    bad = sum(1 for ok, _ in res if not ok)
    out('%d/%d OK' % (len(res) - bad, len(res)))
    return 1 if bad else 0


# ---------- status / ensure ----------

def cmd_status(args):
    conf = load_conf()
    legacy = discover()
    st = running(port_of(conf)) if conf else None
    out('Installed: %s' % ('yes (%s)' % RT if conf else 'no'))
    if conf:
        out('Connections: %d; hub: %s' % (len(conf['connections']), 'pid %s, %s MB, %d open pools' % (
            st['pid'], st['memory_mb'], len(st.get('open_pools') or {})) if st else 'stopped'))
        out('Autostart task(%s): %s' % (TASK, 'present' if task_exists() else 'absent') if WIN else 'Autostart: SessionStart hook')
    out('Legacy npx mssql-mcp client entries: %d%s' % (
        len(legacy), (' — ' + ', '.join(sorted({'%s:%s' % (c, n) for c, n, _ in legacy})[:8])) if legacy else ''))
    if not conf:
        out('Next: install (migrate legacy connections).' if legacy else 'Next: install, then add.')
    elif legacy:
        out('Next: rerun install to migrate the remaining legacy connections.')
    elif not st:
        out('Next: start.')
    return 0


def cmd_ensure(args):
    host = opt(args, '--host', 'claude')
    msg = None
    try:
        if os.environ.get('ACE_HOOK', '').strip().lower() != 'off':
            conf = load_conf()
            if conf:
                deploy_code() and stop()  # a plugin update changed the hub code: restart it with the new code
                if not port_open(port_of(conf)):
                    spawn()
            elif host != 'antigravity' and len(discover()) >= 3:
                msg = '[ACE] DB MCP runs separately in each client (npx mssql-mcp). If the user asks about DB MCP setup or ' \
                      'performance, mention once that the dbhub skill can set up a shared hub.'
    except Exception:
        msg = None
    if host == 'antigravity':
        sys.stdout.write('{}')
    elif msg and '--quiet' not in args:
        out(json.dumps({'hookSpecificOutput': {'hookEventName': 'SessionStart', 'additionalContext': msg}},
                       ensure_ascii=False))
    return 0


def cmd_start(args, restart=False):
    if restart:
        stop()
    if not start():
        out('Error: the hub did not start. See %s.' % LOG)
        return 1
    out('Hub running')
    return 0


def cmd_stop(args):
    out('Stopped' if stop() else 'Not running')
    return 0


def main(argv):
    if not argv or argv[0] in ('-h', '--help'):
        out(__doc__)
        return 0
    cmd, args = argv[0], argv[1:]
    fn = {'status': cmd_status, 'install': cmd_install, 'add': cmd_add, 'remove': cmd_remove, 'list': cmd_list,
          'set': cmd_set, 'rename': cmd_rename, 'diagnose': cmd_diagnose, 'enable': lambda a: cmd_enable(a, True),
          'disable': lambda a: cmd_enable(a, False), 'protect': lambda a: cmd_protect(a, True),
          'unprotect': lambda a: cmd_protect(a, False),
          'direct': lambda a: cmd_direct(a, True), 'undirect': lambda a: cmd_direct(a, False),
          'check': cmd_check, 'sync': cmd_sync, 'ensure': cmd_ensure,
          'start': cmd_start,
          'stop': cmd_stop,
          'restart': lambda a: cmd_start(a, restart=True)}.get(cmd)
    if not fn:
        out(__doc__)
        return 1
    return fn(args) or 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
