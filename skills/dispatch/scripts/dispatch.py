"""Hand pieces of a development task to Claude Code, Codex, and Antigravity (via Orca).
See ../SKILL.md and ../references/runner.md for plans, CLI contracts and transport.
"""
import argparse
import fnmatch
import glob
import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
import time
import uuid

sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)
import usage as U  # noqa: E402
import model_tiers as MT  # noqa: E402
from dispatch_io import append, dump, header, json_rows, load, read, row, write
from dispatch_orca import (check_orca_cmdline_limit, check_orca_done, check_orca_launch, launch_record,
                           normalize_sid, orca_exe, read_session, save_launch)

LEDGER = os.path.join(os.path.expanduser('~'), '.claude', 'ace', 'dispatch', 'ledger.jsonl')
SKIP_DIRS = {'.git', '.svn', '.vs', 'bin', 'obj', 'node_modules', '__pycache__', 'packages'}
TEXT_LIMIT = 2 * 1024 * 1024
HOSTS = ('claude', 'codex', 'agy')
TIERS = (1, 2, 3, 4)
MODELS_CFG = os.path.join(os.path.expanduser('~'), '.claude', 'ace', 'models.json')
DEFAULT_TIER_MODELS = {
    'agy': {
        '1': 'gemini-4-carbon-high',
        '2': 'gemini-4-neon-high',
        '3': 'gemini-4-hydrogen-medium',
        '4': 'gemini-4-hydrogen-low',
    },
    'claude': {
        '1': 'claude-fable-5-2:high',
        '2': 'claude-opus-5-5',
        '3': 'claude-sonnet-5-5',
        '4': 'claude-haiku-5-5',
    },
    'codex': {
        '1': 'gpt-6.3-astra:high',  # Codex marks it "most capable"
        '2': 'gpt-6.2-sol:high',
        '3': 'gpt-6.2-sol:medium',
        '4': 'gpt-6-luna:low',
    },
}
CLAUDE_ALIASES = {'fable', 'opus', 'sonnet', 'haiku'}
# Current Claude model ids the CLI accepts even when settings and the CLI init report do not list them.
CLAUDE_KNOWN_IDS = {'claude-fable-5-2', 'claude-opus-5-5', 'claude-sonnet-5-5', 'claude-haiku-5-5'}
CLAUDE_ID_RE = re.compile(r'^claude-[a-z0-9._-]+$', re.I)
_HOST_MODEL_ERR = {}


def _clean_claude_model_id(val):
    """Extract a `claude-*` model id (stripping optional `[...]` suffix such as `[1m]`), else None."""
    if not isinstance(val, str):
        return None
    s = val.strip()
    if '[' in s:
        s = s.split('[', 1)[0].strip()
    return s if CLAUDE_ID_RE.match(s) else None


def _claude_settings_models():
    """`claude-*` model ids declared in Claude Code settings files (never reads ACE models.json)."""
    cfg_dir = os.environ.get('CLAUDE_CONFIG_DIR') or os.path.expanduser('~/.claude')
    out = set()
    for name in ('settings.json', 'settings.local.json', 'remote-settings.json'):
        data = MT.read_json(os.path.join(cfg_dir, name))
        if not isinstance(data, dict):
            continue
        values = [data.get('model')]
        if isinstance(data.get('availableModels'), list):
            values.extend(data['availableModels'])
        env = data.get('env')
        if isinstance(env, dict):
            values.extend(env.get(k) for k in ('ANTHROPIC_MODEL', 'ANTHROPIC_DEFAULT_OPUS_MODEL',
                                               'ANTHROPIC_DEFAULT_SONNET_MODEL', 'ANTHROPIC_DEFAULT_HAIKU_MODEL',
                                               'CLAUDE_CODE_SUBAGENT_MODEL'))
        out.update(filter(None, map(_clean_claude_model_id, values)))
    return out


def _claude_init(timeout, skills=False):
    """Local /usage init events. A partial skill report is usable even after a timeout."""
    exe = U.find_claude()
    if not exe:
        return
    try:
        stdout, _, _, timed_out = U.run_tree(
            [exe, '-p', '--output-format', 'stream-json', '--verbose', '--strict-mcp-config', '--mcp-config',
             '{"mcpServers":{}}'], '/usage', timeout=timeout, cwd=tempfile.gettempdir() if skills else U._quiet_dir(),
            env=child_env('claude', U.claude_env()))
    except Exception:
        return
    if skills or not timed_out:
        for event in json_rows((stdout or '').splitlines()):
            if event.get('type') == 'system' and event.get('subtype') == 'init':
                yield event


def _claude_cli_models(timeout=30):
    models = set()
    for event in _claude_init(timeout):
        models.add(_clean_claude_model_id(event.get('model')))
        for key in ('models', 'availableModels', 'available_models'):
            values = event.get(key)
            if isinstance(values, list):
                models.update(_clean_claude_model_id(v.get('id') if isinstance(v, dict) else v) for v in values)
    return models - {None}


def builtin_host_models(host):
    """Fixed built-in model ids for a host (never includes user overrides from models.json)."""
    out = set(CLAUDE_ALIASES) | set(CLAUDE_KNOWN_IDS) if host == 'claude' else set()
    for v in (DEFAULT_TIER_MODELS.get(host) or {}).values():
        m, _ = parse_model_spec(v)
        if m:
            out.add(m)
    return out


def load_tier_models(path=None):
    """Per-host tier -> model[:effort] map from ~/.claude/ace/models.json (or ACE_MODELS_JSON), falling back to SKILL defaults."""
    data = MT.read_json(path or os.environ.get('ACE_MODELS_JSON') or MODELS_CFG)
    merged = {h: dict(tiers) for h, tiers in DEFAULT_TIER_MODELS.items()}
    for h in HOSTS:
        if isinstance(data, dict) and isinstance(data.get(h), dict):
            merged[h].update(MT.slot_specs(data[h]))
    return merged


def parse_model_spec(spec):
    """Split 'model:effort' into (model, effort), or 'model' into (model, None)."""
    if not isinstance(spec, str) or not spec.strip():
        return None, None
    s = spec.strip()
    if ':' in s:
        m, e = s.split(':', 1)
        return m.strip() or None, e.strip() or None
    return s, None


def tier_default(host, tier, table=None):
    """Return (model, effort) configured for host + tier (1..4)."""
    tbl = table if table is not None else load_tier_models()
    spec = (tbl.get(host) or {}).get(str(tier))
    return parse_model_spec(spec)


def host_models(host, table=None):
    """Set of models listed by `host` locally (no model turn), or None if the host list cannot be queried.
    Never uses models.json (`table`) as an allowlist."""
    _HOST_MODEL_ERR.pop(host, None)
    if host == 'agy':
        exe = U.find_agy()
        if not exe:
            _HOST_MODEL_ERR['agy'] = 'agy CLI not found'
            return None
        try:
            stdout, _, rc, timed_out = U.run_tree(
                [exe, 'models'], timeout=U.AGY_START + 30, cwd=U._quiet_dir(), env=U.agy_env())
            if timed_out:
                _HOST_MODEL_ERR['agy'] = 'agy models timed out'
                return None
            if rc not in (0, None):
                _HOST_MODEL_ERR['agy'] = 'agy models exited %s' % rc
                return None
            out = set()
            for line in (stdout or '').splitlines():
                s = line.strip()
                if not s or s.lower().startswith(('fetching', 'available', 'model')):
                    continue
                tok0 = s.split('\t', 1)[0].strip().split()[0]
                if tok0:
                    out.add(tok0)
            if not out:
                _HOST_MODEL_ERR['agy'] = 'agy models returned no models'
                return None
            return out
        except Exception as e:
            _HOST_MODEL_ERR['agy'] = 'agy models failed: %s' % e
            return None
    if host == 'codex':
        cache = _codex_cache_path()
        try:
            slugs = _codex_ids(load(cache))
            if not slugs:
                _HOST_MODEL_ERR['codex'] = 'models_cache.json has no models (%s)' % cache
                return None
            return slugs
        except (OSError, ValueError) as e:
            _HOST_MODEL_ERR['codex'] = 'cannot read models_cache.json (%s: %s)' % (cache, e)
            return None
    if host == 'claude':
        return builtin_host_models('claude') | _claude_settings_models()
    _HOST_MODEL_ERR[host] = 'unknown host %s' % host
    return None


def resolve_tier(piece, table=None):
    """Validate required tier (1..4), fill default model/effort when omitted, warn on mismatch.
    Returns (error_or_none, warning_or_none)."""
    pid = piece.get('id')
    tier = piece.get('tier')
    if type(tier) is not int or tier not in TIERS:
        return '%s: tier (1-4) is required' % pid, None
    exp_model, exp_effort = tier_default(piece['host'], tier, table)
    if not piece.get('model'):
        if exp_model:
            piece['model'] = exp_model
            piece['_auto_model'] = True
        if exp_effort and not piece.get('effort'):
            piece['effort'] = exp_effort
        return None, None
    warn = None
    if exp_model and piece['model'] != exp_model:
        warn = '%s: explicit model "%s" disagrees with tier %d default "%s" for %s' % (
            pid, piece['model'], tier, exp_model, piece['host'])
    elif exp_effort and not piece.get('effort'):
        piece['effort'] = exp_effort
    return None, warn


SECRET_RE = re.compile(r'sk-(?:proj-|ant-|svcacct-|admin-)?[A-Za-z0-9_-]{20,}')
CHILD_DROP = ('CODEX_API_KEY', 'OPENAI_API_KEY', 'ANTHROPIC_API_KEY',  # workers use the CLI's signed-in account
              'ANTHROPIC_CREDIT_KEY')


def redact(text):
    """Remove anything shaped like an API key before it is written anywhere."""
    if not text:
        return text
    return SECRET_RE.sub('[REDACTED]', text)


def child_env(host, base=None):
    """A worker's environment: no inherited keys or API routing, marked with its host (whoami) and as a dispatch
    child, so a worker never re-dispatches or mistakes itself for the orchestrator."""
    env = dict(base if base is not None else os.environ)
    for k in CHILD_DROP:
        env.pop(k, None)
    env['ACE_DISPATCH_SELF'] = host
    env['ACE_DISPATCH_CHILD'] = '1'
    return env


# ---------------------------------------------------------------- orchestrator

def whoami():
    """The host whose agent runs this script."""
    if os.environ.get('ACE_DISPATCH_SELF'):
        return os.environ['ACE_DISPATCH_SELF']
    if os.environ.get('CLAUDECODE') or os.environ.get('CLAUDE_CODE_ENTRYPOINT'):
        return 'claude'
    if any(k.startswith('CODEX_') for k in os.environ):
        return 'codex'
    if any(k.startswith(('ANTIGRAVITY_', 'AGY_')) and k != 'AGY_ADC_AUTH' for k in os.environ):
        return 'agy'
    return 'unknown'


# ---------------------------------------------------------------- snapshot / diff

EXCLUDE = []  # run folders (--out) and their .log siblings inside a piece's dir: dispatch's own files, never a worker's change
OUT_MARK = '.ace-dispatch-out'  # marks a run folder on disk, so every process (another run, a later collect) skips it


def exclude_out(out):
    """Exclude a run's --out folder and its .log sibling from snapshots, and mark the folder for other processes."""
    if not out:
        return
    abs_out = os.path.abspath(out)
    try:
        os.makedirs(abs_out, exist_ok=True)
        mark = os.path.join(abs_out, OUT_MARK)
        if not os.path.exists(mark):
            write(mark, 'ACE dispatch output; snapshots skip this folder and its .log sibling\n')
    except OSError:
        pass
    for item in (abs_out, abs_out + '.log'):
        if item not in EXCLUDE:
            EXCLUDE.append(item)


def snapshot(root, exclude=None):
    snap = {}
    raw = list(EXCLUDE) + list(exclude or ())
    skip = [os.path.normcase(os.path.abspath(x)) for x in raw if x]
    for dp, dns, fns in os.walk(root):
        dp_abs = os.path.normcase(os.path.abspath(dp))
        if any(dp_abs == s or dp_abs.startswith(s + os.sep) for s in skip):
            dns[:] = []
            continue
        runs = {d for d in dns if os.path.isfile(os.path.join(dp, d, OUT_MARK))}  # any process's run folder
        dns[:] = [d for d in dns if d not in SKIP_DIRS and d not in runs
                  and os.path.normcase(os.path.abspath(os.path.join(dp, d))) not in skip]
        for fn in fns:
            if fn.endswith('.log') and fn[:-4] in runs:
                continue
            p = os.path.join(dp, fn)
            p_abs = os.path.normcase(os.path.abspath(p))
            if any(p_abs == s or p_abs.startswith(s + os.sep) for s in skip):
                continue
            rel = os.path.relpath(p, root).replace('\\', '/')
            try:
                st = os.stat(p)
                with open(p, 'rb') as f:
                    data = f.read() if st.st_size <= TEXT_LIMIT else b''
            except OSError:
                continue
            snap[rel] = (hashlib.sha1(data).hexdigest() if data or st.st_size == 0
                         else 'big:%d:%d' % (st.st_size, st.st_mtime_ns),
                         data if b'\0' not in data[:4096] else None)
    return snap


def _lines(b):
    if b is None:
        return []
    for enc in ('utf-8-sig', 'cp949', 'latin-1'):
        try:
            return b.decode(enc).splitlines(keepends=True)
        except UnicodeDecodeError:
            continue
    return []


def compare(before, after):
    import difflib
    changed = []
    for rel in sorted(set(before) | set(after)):
        b, a = before.get(rel), after.get(rel)
        if b and a and b[0] == a[0]:
            continue
        kind = 'added' if not b else 'deleted' if not a else 'modified'
        changed.append({'file': rel, 'change': kind,
                        'patch': ''.join(difflib.unified_diff(_lines(b[1] if b else b''), _lines(a[1] if a else b''),
                                                              'a/' + rel, 'b/' + rel))})
    return changed


def _norm_glob(g):
    g = g.replace('\\', '/')
    while g.startswith('./'):
        g = g[2:]
    return g.lstrip('/')


def in_scope(rel, globs):
    rel = rel.replace('\\', '/')
    return any(fnmatch.fnmatch(rel, _norm_glob(g)) for g in globs)


# ---------------------------------------------------------------- who changed a file
# A snapshot sees every change in the folder during the run: the orchestrator's own work, other runs, other sessions
# and build output land there too. A file counts as the worker's only with evidence from its own transcript;
# the rest is listed for the orchestrator to explain (status scope-review), never scored against the model.
EDIT_TOOLS = {'Edit', 'Write', 'MultiEdit', 'NotebookEdit'}
ACTIVE_DIR = os.path.join(os.path.dirname(LEDGER), 'active')
_ACTIVE_OWN = []


def _rel(path, root):
    path = str(path or '').strip()
    if not path:
        return ''
    full = os.path.normpath(path if os.path.isabs(path) else os.path.join(root, path))
    try:
        rel = os.path.relpath(full, root)
    except ValueError:  # another drive
        return ''
    return '' if rel.startswith('..') else rel.replace('\\', '/')


def worker_writes(stdout, root):
    """Files the worker's own edit events name (Claude Edit/Write/MultiEdit/NotebookEdit, Codex file_change),
    relative to root and case-folded. Shell writes leave no such event and stay unattributed."""
    found = set()
    for ev in json_rows((stdout or '').splitlines()):
        if not isinstance(ev, dict):
            continue
        paths = []
        msg = ev.get('message') if ev.get('type') == 'assistant' else None
        for c in (msg.get('content') if isinstance(msg, dict) else None) or []:
            if isinstance(c, dict) and c.get('type') == 'tool_use' and c.get('name') in EDIT_TOOLS:
                inp = c.get('input') or {}
                paths.append(inp.get('file_path') or inp.get('notebook_path'))
        item = ev.get('item')
        if isinstance(item, dict) and item.get('type') == 'file_change':
            paths += [ch.get('path') for ch in item.get('changes') or [] if isinstance(ch, dict)]
        for path in paths:
            rel = _rel(path, root)
            if rel:
                found.add(os.path.normcase(rel))
    return found


def register_run(pieces, timeout):
    """Record this run's editing scopes so a run started separately in the same folder does not take them as its own
    piece's change. Entries expire on their own; nothing has to clean up after a crash."""
    try:
        os.makedirs(ACTIVE_DIR, exist_ok=True)
        now = time.time()
        for fn in os.listdir(ACTIVE_DIR):
            path = os.path.join(ACTIVE_DIR, fn)
            try:
                with open(path, encoding='utf-8') as f:
                    if json.load(f).get('until', 0) < now:
                        os.remove(path)
            except (OSError, ValueError, AttributeError):
                pass
        # unique even for two runs registered by one process in the same millisecond
        path = os.path.join(ACTIVE_DIR, '%d-%d-%s.json' % (os.getpid(), int(now * 1000), uuid.uuid4().hex[:8]))
        with open(path, 'x', encoding='utf-8') as f:
            json.dump({'until': now + timeout + 600, 'pieces': [
                {'dir': os.path.normcase(p['dir']), 'files': p.get('files') or []}
                for p in pieces if not p.get('read_only') and p.get('dir')]}, f)
        _ACTIVE_OWN.append(path)
        return path
    except OSError:
        return None


def unregister_run(path):
    if path:
        try:
            os.remove(path)
        except OSError:
            pass
        if path in _ACTIVE_OWN:
            _ACTIVE_OWN.remove(path)


def active_scopes(folder):
    """Editing scopes of other live runs in the same folder."""
    out, now = [], time.time()
    try:
        names = os.listdir(ACTIVE_DIR)
    except OSError:
        return out
    own = {os.path.normcase(os.path.abspath(x)) for x in _ACTIVE_OWN}
    for fn in names:
        path = os.path.join(ACTIVE_DIR, fn)
        if os.path.normcase(os.path.abspath(path)) in own:
            continue
        try:
            entry = load(path, encoding='utf-8')
            if entry.get('until', 0) < now:
                continue
            out += [g for p in entry.get('pieces') or [] if p.get('dir') == os.path.normcase(folder)
                    for g in p.get('files') or []]
        except (OSError, ValueError, AttributeError, TypeError):
            continue
    return out


# ---------------------------------------------------------------- hosts

ACE_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(HERE)))  # the plugin folder this script runs from
WORKER = os.path.join(os.path.dirname(HERE), 'base', 'worker.md')


def claude_db_servers():
    """Names of the DB MCP servers registered for Claude Code (mssql_*), for a needs_db worker's allowed tools."""
    try:
        with open(os.path.join(os.path.expanduser('~'), '.claude.json'), encoding='utf-8') as f:
            servers = json.load(f).get('mcpServers') or {}
    except (OSError, ValueError):
        return []
    return sorted(name for name in servers if re.fullmatch(r'mssql_[A-Za-z0-9_.-]+', name))


def build(piece, prompt):
    """(cmd, stdin_text, env) for a piece. `resume` = the worker's own earlier session id (follow-up)."""
    host, model, effort = piece['host'], piece.get('model'), piece.get('effort')
    ro, db, d, again = piece.get('read_only'), piece.get('needs_db'), piece['dir'], piece.get('resume')
    if host == 'codex':
        # Codex's default instructions are replaced by the ACE worker file; tools and sandbox stay Codex's.
        base = ['-c', "model_instructions_file='%s'" % WORKER.replace('\\', '/')]
        sandbox = 'read-only' if ro else 'workspace-write'
        cmd = [piece.get('_exe') or U.find_codex(), 'exec']
        if again:  # resume has no -s/-C: sandbox by config, folder by process cwd
            cmd += ['resume', '--json', '--skip-git-repo-check', '-c', 'sandbox_mode="%s"' % sandbox]
        else:
            cmd += ['--json', '--skip-git-repo-check', '-s', sandbox, '-C', d]
        cmd += base
        if model:
            cmd += ['-m', model]
        if effort:
            cmd += ['-c', 'model_reasoning_effort="%s"' % effort]
        if not db:
            cmd += ['-c', 'mcp_servers={}']
        return cmd + ([again] if again else []) + ['-'], prompt, child_env('codex')
    if host == 'claude':
        # Claude keeps its default system prompt; only the rules a worker would otherwise miss are appended.
        append = read(WORKER, 'utf-8').strip()
        cmd = [piece.get('_exe') or U.find_claude(), '-p', '--output-format', 'stream-json', '--verbose',
               '--permission-mode', 'plan' if ro else 'acceptEdits', '--add-dir', d, '--add-dir', ACE_ROOT,
               '--append-system-prompt', append]
        for extra in sorted(set((piece.get('_ctx') or {}).get('dirs') or [])):
            cmd += ['--add-dir', extra]  # read the orchestrator's memory and transcript
        if again:
            cmd += ['--resume', again]
        tools = 'Read,Glob,Grep' if ro else 'Read,Write,Edit,Glob,Grep,Bash,PowerShell,Skill'
        if db:
            # A headless worker cannot answer a permission prompt: allow the registered DB MCP servers by name.
            # Writes to protected databases stay behind the ACE DB guard hook.
            tools += ''.join(',mcp__' + name for name in claude_db_servers())
        cmd += ['--allowedTools', tools]
        if model:
            cmd += ['--model', model]
        if effort:
            cmd += ['--effort', effort]
        if not db:
            cmd += ['--strict-mcp-config', '--mcp-config', '{"mcpServers":{}}']
        return cmd, prompt, child_env('claude', U.claude_env())  # the signed-in subscription, no inherited key
    if host == 'agy':
        raise ValueError('Antigravity runs only via Orca ("via": "orca"), never headless agy -p')
    raise ValueError('unknown host ' + host)


def session_id(host, stdout):
    """The worker's own session id: Codex thread.started, Claude system/init, Antigravity conversation_id."""
    key = {'codex': 'thread_id', 'claude': 'session_id', 'agy': 'conversation_id'}[host]
    for d in json_rows(stdout.splitlines()):
        if d.get(key) and (host != 'codex' or d.get('type') == 'thread.started'):
            return d[key]
    return None


def resume_cmd(host, sid, d):
    """How to reopen the worker's session. Exec/print runs are not listed in the hosts' app chat lists."""
    if not sid:
        return ''
    if host == 'agy':
        return shell_line([orca_exe(), 'agent', 'read', sid])
    if host == 'codex':
        return 'codex resume %s -C "%s"' % (sid, d)
    return 'cd "%s" && claude --resume %s' % (d, sid)


def parse(host, stdout):
    """(final_message, usage dict, model actually used, error)."""
    final, usage, model, err = '', {}, None, ''
    if host == 'agy':
        try:
            d = json.loads(stdout.strip().splitlines()[-1] if stdout.strip() else '{}')
        except ValueError:
            return '', {}, None, 'no JSON result'
        u = d.get('usage') or {}
        usage = {'input': u.get('input_tokens', 0), 'output': u.get('output_tokens', 0),
                 'thinking': u.get('thinking_tokens', 0), 'cache_read': u.get('cache_read_tokens', 0),
                 'total': u.get('total_tokens', 0)}
        if not d:
            err = 'no JSON result (agy did not answer)'
        elif d.get('status') != 'SUCCESS':
            err = 'status %s' % d.get('status')
        return d.get('response', ''), usage, d.get('model'), err
    tot = {'input': 0, 'output': 0, 'cache_read': 0, 'cache_write': 0}
    for d in json_rows(stdout.splitlines()):
        t = d.get('type')
        if host == 'codex':
            if t == 'item.completed' and (d.get('item') or {}).get('type') == 'agent_message':
                final = d['item'].get('text', '')
            elif t == 'turn.completed':
                u = d.get('usage') or {}  # Codex input_tokens already includes the cached part
                tot['input'] += u.get('input_tokens', 0) - u.get('cached_input_tokens', 0)
                tot['cache_read'] += u.get('cached_input_tokens', 0)
                tot['output'] += u.get('output_tokens', 0) + u.get('reasoning_output_tokens', 0)
            elif t in ('turn.failed', 'error'):
                err = json.dumps(d.get('error') or d, ensure_ascii=False)[:300]
        else:
            if t == 'system' and d.get('subtype') == 'init':
                model = d.get('model')
            elif t == 'result':
                final = d.get('result', '') or final
                u = d.get('usage') or {}
                tot = {'input': u.get('input_tokens', 0), 'output': u.get('output_tokens', 0),
                       'cache_read': u.get('cache_read_input_tokens', 0),
                       'cache_write': u.get('cache_creation_input_tokens', 0)}
                if d.get('modelUsage'):
                    tot['by_model'] = {k: {kk: v.get(kk) for kk in ('inputTokens', 'outputTokens',
                                                                   'cacheReadInputTokens', 'costUSD')}
                                       for k, v in d['modelUsage'].items()}
                if d.get('total_cost_usd') is not None:
                    tot['api_equiv_usd'] = d['total_cost_usd']
                if d.get('is_error'):
                    err = (d.get('result') or d.get('subtype') or 'error')[:300]
    tot['total'] = tot['input'] + tot['output'] + tot['cache_read'] + tot.get('cache_write', 0)
    if not final and not err:
        err = 'no final message'
    return final, tot, model, err


def run_piece(piece, out_dir):
    exclude_out(out_dir)
    pdir = os.path.join(out_dir, piece['id'])
    os.makedirs(pdir, exist_ok=True)
    prompt = piece.get('prompt') or read(piece['prompt_file'])
    prompt = framing(piece) + prompt
    if piece.get('via') == 'orca':
        return prepare_orca(piece, pdir, prompt)
    write(os.path.join(pdir, 'prompt.md'), prompt)
    before = snapshot(piece['dir'])
    timeout = int(piece.get('timeout') or 1800)
    t0 = time.time()
    cmd = []
    try:
        cmd, stdin_text, env = build(piece, prompt)
        if not cmd[0]:
            raise FileNotFoundError('%s CLI not found' % piece['host'])
        stdout, stderr, rc, timed_out = U.run_tree(cmd, stdin_text, timeout=timeout + 60, cwd=piece['dir'], env=env)
    except OSError as exc:
        # One unavailable CLI must not discard successful siblings or the run summary.
        pinned = os.environ.get('ACE_CODEX') if piece['host'] == 'codex' else None
        host = '%s (%s)' % (piece['host'], pinned) if pinned and cmd and cmd[0] == pinned else piece['host']
        error = 'failed to start %s: %s' % (host, exc)
        return finish(piece, pdir, prompt, compare(before, snapshot(piece['dir'])), '', error, '', {}, None,
                      error, None, False, round(time.time() - t0, 1), None)
    stdout, stderr = stdout or '', stderr or ''
    dur = round(time.time() - t0, 1)
    after = snapshot(piece['dir'])
    final, tokens, model_used, err = parse(piece['host'], stdout)
    sid = session_id(piece['host'], stdout)
    return finish(piece, pdir, prompt, compare(before, after), stdout, stderr, final, tokens, model_used, err, rc,
                  timed_out, dur, sid)


def finish(piece, pdir, prompt, changed, stdout, stderr, final, tokens, model_used, err, rc, timed_out, dur, sid,
           note=''):
    """Scope check, files, result.json and the ledger line for a finished piece (headless or Orca)."""
    scope = piece.get('files') or []
    wrote = worker_writes(stdout, piece['dir'])  # the worker's own edit events: evidence, checked before any filter
    by_worker = lambda f: os.path.normcase(f) in wrote
    # Pieces running at the same time in the same dir (this plan or another live run): their files are theirs.
    # Read-only Orca pieces have no sandbox enforcement and run on a clean baseline, so never filter changes via others.
    others = [] if (piece.get('read_only') and piece.get('via') == 'orca') else (
        (piece.get('_others') or []) + active_scopes(piece['dir']))
    mine = [c for c in changed if by_worker(c['file'])
            or piece.get('read_only') and not in_scope(c['file'], others)
            or not piece.get('read_only') and (in_scope(c['file'], scope) or not in_scope(c['file'], others))]
    patch = note + ''.join(c.pop('patch') for c in mine)  # only this piece's files, not a concurrent piece's
    changed = [{k: v for k, v in c.items() if k != 'patch'} for c in mine]
    outside = [c['file'] for c in changed if piece.get('read_only') or not in_scope(c['file'], scope)]
    outside_worker = [f for f in outside if by_worker(f)]
    stdout, stderr, final, err, prompt = (redact(x) for x in (stdout, stderr, final, err, prompt))
    for name, text in (('raw.jsonl', stdout), ('stderr.txt', stderr), ('final.md', final), ('diff.patch', patch)):
        write(os.path.join(pdir, name), text or '')
    status = ('timeout' if timed_out else 'error' if (err or rc) else 'scope-violation' if outside_worker
              else 'scope-review' if outside else 'done')
    res = piece_result(piece, pdir, prompt, outside_worker=outside_worker)
    model, effort = model_effort(piece, model_used)
    res.update(model=model, effort=effort,
               status=status, returncode=rc, timed_out=timed_out, error=err or (stderr.strip()[-300:] if rc else ''),
               duration_s=dur, tokens=tokens, changed=changed, outside_scope=outside,
               session_id=sid, resume=piece.get('_resume') or resume_cmd(piece['host'], sid, piece['dir']),
               final=final, kind=piece.get('kind'), followup=bool(piece.get('resume')))
    dump(os.path.join(pdir, 'result.json'), res)
    ledger(res)
    return res


# ---------------------------------------------------------------- Orca transport

def piece_result(piece, pdir, prompt, outside_worker=None, orca=None):
    return dict(id=piece['id'], task=piece.get('_task'), host=piece['host'], tier=piece.get('tier'),
                model=piece.get('model'), effort=piece.get('effort'), dir=piece['dir'], files=piece.get('files') or [],
                read_only=bool(piece.get('read_only')), status='orca-pending', returncode=None, timed_out=False,
                error='', duration_s=0, tokens={}, via=piece.get('via') or 'cli', changed=[], outside_scope=[],
                **({'outside_worker': outside_worker} if outside_worker is not None else {}),
                out=pdir, review='pending', session_id=None, resume='', prompt=prompt, final='',
                **({'orca': orca} if orca is not None else {}),
                at=time.strftime('%Y-%m-%d %H:%M:%S'))


def model_args(piece):
    if not piece.get('model'):
        return []
    return ['--model', piece['model']] + (['--effort', piece['effort']] if piece.get('effort') else [])


def orca_launch_argv(piece, prompt_text):
    """Exact argv list for `orca agent launch` (passed via subprocess directly without shell re-parsing)."""
    cmd = [orca_exe(), 'agent', 'launch', '--environment', 'local', '--worktree', 'current',
           '--agent', 'antigravity', '--surface', 'chat']
    return cmd + model_args(piece) + ['--prompt', prompt_text, '--json']


def orca_command(piece, spec, out_dir=None):
    if piece['host'] == 'agy':
        out = os.path.normpath(out_dir or os.path.dirname(os.path.dirname(spec)))
        return shell_line([sys.executable, '-B', os.path.abspath(__file__), 'orca-launch', out, piece['id']])
    cmd = [orca_exe(), 'orchestration', 'worker-start', '--environment', 'local', '--worktree', 'current',
           '--agent', piece['host'], '--spec-file', os.path.normpath(spec),
           '--task-title', '%s: %s' % (piece.get('_task') or 'dispatch', piece['id'])]
    return shell_line(cmd + model_args(piece))

def cmd_orca_launch(a):
    """Launch a pending Antigravity Orca chat piece via subprocess argv (no shell re-parsing) and verify launch.
    Reuses an existing successful launch record unless `--again` is passed."""
    pdir = os.path.join(a.out, a.id)
    pend = load(os.path.join(pdir, 'pending.json'))
    prompt_text = read(os.path.join(pdir, 'prompt.md'))
    piece = pend['piece']
    if piece.get('host') != 'agy':
        print('%s: orca-launch is only for Antigravity (host="agy") pieces' % a.id)
        return 2
    existing, lerr = launch_record(pdir, pend)
    if not getattr(a, 'again', False) and not lerr and existing and existing.get('ok') is True and existing.get('session_id'):
        print('%s: already launched chat session %s (reusing launch record; pass --again to relaunch)'
              % (a.id, existing['session_id']))
        return 0
    argv = orca_launch_argv(piece, prompt_text)
    lim_err = check_orca_cmdline_limit(argv)
    if lim_err:
        print('%s: refusing launch: %s' % (a.id, lim_err))
        return 2
    try:
        proc = subprocess.run(argv, cwd=piece['dir'], capture_output=True, text=True, encoding='utf-8', errors='replace')
    except OSError as e:
        if getattr(e, 'winerror', None) == 206 or getattr(e, 'errno', None) == 36:
            print('%s: refusing launch: prompt exceeds OS command-line limit (%s); shorten the brief or reference a file'
                  % (a.id, e))
            return 2
        proc = subprocess.CompletedProcess(argv, None, '', '')
        err = 'failed to run orca agent launch: %s' % e
    raw_out = (proc.stdout or '').strip()
    try:
        data = json.loads(raw_out)
    except ValueError:
        data = next(json_rows(reversed(raw_out.splitlines())), None)
    if proc.returncode is None:
        ok, handle = False, None
    elif proc.returncode != 0:
        ok, handle, err = False, None, 'orca exited %d: %s' % (
            proc.returncode, (proc.stderr or raw_out or '').strip()[-300:])
    elif data is None:
        ok, handle, err = False, None, 'orca agent launch did not return valid JSON'
    else:
        ok, handle, err = check_orca_launch(data)
    save_launch(pdir, pend, ok, handle, err, proc.returncode, raw_out, (proc.stderr or '').strip())
    if not ok:
        print('%s: launch failed: %s' % (a.id, err))
        return 1
    print('%s: launched chat session %s (outcome.kind=structured, prompt delivered)' % (a.id, handle))
    return 0


def shell_line(cmd):
    """One line to paste: PowerShell on Windows (call operator, single quotes: no $ expansion), POSIX elsewhere."""
    if os.name == 'nt':
        q = lambda c: "'%s'" % re.sub("(['\u2018\u2019\u201a\u201b])", r'\1\1', c)  # noqa: E731
    else:
        q = lambda c: "'%s'" % c.replace("'", "'\\''")  # noqa: E731
    return ('& ' if os.name == 'nt' else '') + ' '.join(q(c) for c in cmd)


def prepare_orca(piece, pdir, prompt):
    """Orca has no system prompt override. Include the rules in every host's brief."""
    prompt = '## Worker rules (ACE)\n\n' + read(WORKER, 'utf-8').strip() + '\n\n' + prompt
    if piece['host'] == 'agy':
        prompt += ('\n\nWhen you are done, report in your final reply: what you changed (or checked) and why, '
                   'the files, and how you verified it.\n')
    else:
        prompt += ('\n\nWhen you are done, report with worker_done: what you changed and why, the files, '
                   'and how you verified it.\n')
    spec = os.path.join(pdir, 'prompt.md')
    write(spec, prompt)
    snap = snapshot(piece['dir'])
    bdir = os.path.join(pdir, 'before')
    for rel, (h, data) in snap.items():
        if data is not None and in_scope(rel, piece.get('files') or []):
            dst = os.path.join(bdir, rel)
            os.makedirs(os.path.dirname(dst), exist_ok=True)
            with open(dst, 'wb') as f:
                f.write(data)
    keep = {k: v for k, v in piece.items() if k != '_ctx'}
    dump(os.path.join(pdir, 'pending.json'),
         {'piece': keep, 'hashes': {r: v[0] for r, v in snap.items()}, 'started': time.time()})
    res = piece_result(piece, pdir, prompt, orca=orca_command(piece, spec, os.path.dirname(pdir)))
    res['via'] = 'orca'
    dump(os.path.join(pdir, 'result.json'), res)
    return res


class RunLock:
    """One `collect` at a time per run folder: results.json is read and rewritten whole."""

    def __init__(self, out):
        self.path = os.path.join(out, '.collect.lock')

    def __enter__(self):
        for _ in range(600):
            try:
                os.close(os.open(self.path, os.O_CREAT | os.O_EXCL | os.O_WRONLY))
                return self
            except FileExistsError:
                if time.time() - os.path.getmtime(self.path) > 600:  # a crashed collect
                    os.remove(self.path)
                time.sleep(0.5)
        raise RuntimeError('another collect holds ' + self.path)

    def __exit__(self, *exc):
        try:
            os.remove(self.path)
        except OSError:
            pass


def cmd_collect(a):
    with RunLock(a.out):
        return _collect(a)


def _collect(a):
    """Collect a worker_done report or a verified Antigravity chat, then diff, scope check and log."""
    pdir = os.path.join(a.out, a.id)
    pend = load(os.path.join(pdir, 'pending.json'))
    prev = load(os.path.join(pdir, 'result.json'))
    if prev.get('status') != 'orca-pending' and not a.again:
        print('%s was already collected (%s); pass --again to collect it once more' % (a.id, prev.get('status')))
        return 2
    piece = pend['piece']
    if piece['host'] in ('claude', 'codex') and piece.get('via') == 'orca':
        sid = (a.dispatch or '').strip()
        if not sid and not a.failed:
            print('%s: refusing collect: missing --dispatch for Orca worker' % a.id)
            return 2
    elif a.failed:
        launch_info, _ = launch_record(pdir, pend)
        sid = a.dispatch or (launch_info.get('session_id') if launch_info else None)
    else:
        launch_info, lerr = launch_record(pdir, pend)
        if lerr:
            print('%s: refusing collect: %s' % (a.id, lerr))
            return 2
        if not launch_info:
            print('%s: refusing collect: missing launch record (launch.json / pending.json); run orca-launch first '
                  'or pass --failed REASON' % a.id)
            return 2
        if not launch_info.get('ok'):
            print('%s: refusing collect because orca-launch did not succeed (%s); pass --failed REASON to record failure'
                  % (a.id, launch_info.get('error') or 'unknown error'))
            return 2
        launch_sid = str(launch_info.get('session_id') or '').strip()
        if not launch_sid:
            print('%s: refusing collect: launch record is missing session_id' % a.id)
            return 2
        if a.dispatch and normalize_sid(a.dispatch) != normalize_sid(launch_sid):
            print('%s: refusing collect: --dispatch %r does not match recorded launch session %r'
                  % (a.id, a.dispatch, launch_sid))
            return 2
        sid = launch_sid
        sdata, err = read_session(a, sid)
        if not err:
            _, _, err = check_orca_done(sdata, expected_session_id=sid)
        if err:
            print('%s: refusing collect: %s' % (a.id, err))
            return 2
    final = read(a.final_file, errors='replace') if a.final_file else ''
    if not final.strip() and not a.failed:
        print('%s: refusing collect: empty final report (%s); verify the Orca session reached done with a non-empty '
              'final answer before collect' % (a.id, a.final_file))
        return 2
    exclude_out(a.out)
    if sid:
        if piece['host'] == 'agy':
            piece['_resume'] = shell_line([orca_exe(), 'agent', 'read', sid])
        else:
            piece['_resume'] = shell_line([orca_exe(), 'orchestration', 'worker-read', '--dispatch', sid])
    bdir = os.path.join(pdir, 'before')
    before = {}
    for rel, h in pend['hashes'].items():
        src = os.path.join(bdir, rel)
        data = None
        if os.path.isfile(src):
            with open(src, 'rb') as f:
                data = f.read()
        before[rel] = (h, data)
    changed, note = [], ''
    for c in compare(before, snapshot(piece['dir'])):
        b = before.get(c['file'])
        if b and b[1] is None and not in_scope(c['file'], piece.get('files') or []):
            note += '# %s: changed outside the scope (no before copy kept)\n' % c['file']
            c['patch'] = ''
        changed.append(c)
    prompt = read(os.path.join(pdir, 'prompt.md'), 'utf-8')
    err = 'worker reported failure: %s' % a.failed if a.failed else ''
    res = finish(piece, pdir, prompt, changed, '', '', final, {}, piece.get('model'), err, 1 if err else 0, False,
                 round(time.time() - pend['started'], 1), sid or None, note)
    results = load(os.path.join(a.out, 'results.json'), encoding='utf-8')
    results = [res if r['id'] == a.id else r for r in results]
    task = update_results(a.out, results)
    extra = ', outside scope: ' + _outside(res) if res['outside_scope'] else ''
    print('%s: %s, %d files changed%s → %s' % (a.id, res['status'], len(res['changed']), extra,
                                               write_reports(a.out, task, results, whoami())))
    return 0 if res['status'] == 'done' else 1


def model_effort(piece, model_used):
    host = piece['host']
    model, effort = model_used or piece.get('model'), piece.get('effort')
    if host == 'codex' and (not model or not effort):
        cfg = U.codex_settings()
        return model or cfg.get('model'), effort or cfg.get('effort')
    if host == 'agy' and not effort and piece.get('model'):
        suffix = piece['model'].rsplit('-', 1)[-1]  # Antigravity model ids carry the effort
        if suffix in ('low', 'medium', 'high', 'xhigh', 'max'):
            effort = suffix
    return model or None, effort or None


STATE_MAX = 3000


def project_key(path):
    """Claude Code's folder key under ~/.claude/projects (every non-ASCII-alphanumeric character → '-')."""
    return re.sub(r'[^A-Za-z0-9]', '-', os.path.abspath(path))


def state_key(cwd):
    """hooks/ace_state.py key_of(): the ACE state file of a folder."""
    return hashlib.sha1(os.path.normcase(os.path.abspath(cwd or '.')).encode('utf-8')).hexdigest()[:12]


def orchestrator_context(plan, me):
    """What a worker needs from the orchestrator's conversation: decisions, memory, ACE state, transcript, ACE."""
    home = os.path.expanduser('~')
    cwd = os.path.abspath(plan.get('cwd') or os.getcwd())
    ctx = {'decisions': (plan.get('decisions') or '').strip(), 'memory': [], 'state': '', 'transcript': None,
           'ace': ACE_ROOT, 'cwd': cwd, 'dirs': []}  # dirs: folders a Claude worker must be allowed to read
    if me == 'claude':
        mem = os.path.join(home, '.claude', 'projects', project_key(cwd), 'memory')
        if os.path.isdir(mem):
            ctx['memory'].append(os.path.join(mem, 'MEMORY.md') + ' (index; open the linked files that apply)')
            ctx['dirs'].append(mem)
        sid = os.environ.get('CLAUDE_CODE_SESSION_ID')
        if sid:
            hits = glob.glob(os.path.join(home, '.claude', 'projects', '*', sid + '.jsonl'))
            ctx['transcript'] = hits[0] if hits else None
            if hits:
                ctx['dirs'].append(os.path.dirname(hits[0]))
    elif me == 'codex':
        mem = os.path.join(home, '.codex', 'memories')
        if os.path.isdir(mem):
            ctx['memory'].append(os.path.join(mem, 'memory_summary.md') + ' (start here; MEMORY.md beside it is large: '
                                 'search it, never read it whole)')
            ctx['dirs'].append(mem)
        tid = os.environ.get('CODEX_THREAD_ID') or plan.get('orchestrator_session')
        if tid:
            hits = glob.glob(os.path.join(home, '.codex', 'sessions', '*', '*', '*', '*%s*.jsonl' % tid))
            ctx['transcript'] = hits[0] if hits else None
            if hits:
                ctx['dirs'].append(os.path.dirname(hits[0]))
    agents = os.path.join(home, '.codex', 'AGENTS.md') if me == 'codex' else None
    if agents and os.path.isfile(agents):
        ctx['agents_md'] = read(agents, 'utf-8', 'replace')[:STATE_MAX]  # inlined: never open ~/.codex itself to a worker
    st = os.path.join(home, '.claude', 'ace', 'state', state_key(cwd) + '.md')
    if os.path.isfile(st):
        text = read(st, 'utf-8', 'replace')
        ctx['state'] = text if len(text) <= STATE_MAX else text[:STATE_MAX] + '\n…(cut; full file: %s)' % st
    return ctx


def context_block(ctx):
    if not ctx:
        return ''
    out = ['## Context from the orchestrator', '',
           'ACE folder to use (same version as the orchestrator; prefer it over your installed copy): `%s`' % ctx['ace']]
    if ctx['decisions']:
        out += ['', '### Decisions so far (the user and the orchestrator)', '', ctx['decisions']]
    if ctx['memory']:
        out += ['', '### Orchestrator memory: read these before starting', ''] + ['- `%s`' % m for m in ctx['memory']]
    if ctx.get('agents_md'):
        out += ['', '### Orchestrator AGENTS.md', '', ctx['agents_md'].strip()]
    if ctx['state']:
        out += ['', '### ACE work state of `%s`' % ctx['cwd'], '', ctx['state'].strip()]
    if ctx['transcript']:
        out += ['', 'Orchestrator transcript (JSONL; search it only when the brief and the notes above leave a '
                    'question open, never read it whole): `%s`' % ctx['transcript']]
    return '\n'.join(out) + '\n\n'


def framing(piece):
    scope = ', '.join(piece.get('files') or []) or '(none)'
    lines = ['[dispatch piece %s] Work only in this folder: %s' % (piece['id'], piece['dir'])]
    if piece.get('read_only'):
        if piece.get('via') == 'orca':
            lines.append('This piece is read-only (not enforced by Orca): change, create, or delete no files; '
                         'answer in your final message.')
        else:
            lines.append('This piece is read-only: change no files; answer in your final message.')
    else:
        lines.append('Change only these files: %s. Other files belong to other workers; leave them alone.' % scope)
    lines.append('Never write to a database (no INSERT/UPDATE/DELETE/ALTER/CREATE/EXEC on a server). '
                 'Do not commit, push or switch branches. End with a short summary of what you changed and why.')
    if piece.get('via') == 'orca' and not piece.get('needs_db'):
        lines.append('This piece has needs_db=false (Orca cannot disable MCP servers): do not call any database/MSSQL MCP tools.')
    if piece.get('skills'):
        names = piece['skills'] if isinstance(piece['skills'], list) else [piece['skills']]
        lines.append('Use these skills for this piece: %s.' % ', '.join(str(n) for n in names)
                     + ('' if piece.get('read_only') else ' Anything you create outside this folder (for example a '
                        'generated image) must be copied into it before you finish; list those files.'))
    lines.append('Write your final message in Korean (code, paths and identifiers stay as they are).')
    head = '\n'.join(lines) + '\n\n'
    if piece.get('resume'):  # follow-up in the worker's own session: it already has the context
        return head
    return head + context_block(piece.get('_ctx'))


def ledger(res):
    fields = ('at', 'task', 'id', 'host', 'model', 'effort', 'status', 'duration_s', 'tokens',
              'session_id', 'resume', 'dir', 'files', 'out', 'tier', 'via', 'kind', 'read_only', 'followup')
    # Before scope_v=2 every outside change counted, even without worker evidence.
    append(LEDGER, dict({k: res.get(k) for k in fields}, changed=len(res['changed']), scope_v=2))


# ---------------------------------------------------------------- plan

def _dirs_overlap(dir_a, dir_b):
    """True when dir_a and dir_b are the same folder, or one is a parent or child of the other."""
    if not dir_a or not dir_b:
        return False
    a = os.path.normcase(os.path.abspath(dir_a))
    b = os.path.normcase(os.path.abspath(dir_b))
    try:
        common = os.path.commonpath([a, b])
    except ValueError:  # different drives on Windows
        return False
    return common == a or common == b


FULL_PERCENT = 85  # a window used at or above this is treated as no headroom


def auto_reroute(plan, me, usage_rows=None):
    """Move pieces off a host that cannot take them now, instead of failing at run time.

    A piece moves when its host has a window at or above FULL_PERCENT (any tier when a window is full,
    tiers 1-2 also when the host's usage is unknown). The target is the other host
    with the most headroom that is not full; the model is re-resolved from the tier. `"host_fixed": true`
    keeps a piece where it is. Returns ROUTING lines.
    """
    pieces = [p for p in plan.get('pieces') or [] if p.get('host') in HOSTS and not p.get('host_fixed')]
    if not pieces or (usage_rows is None and os.environ.get('ACE_TEST_NO_USAGE')):
        return []
    rows = usage_rows if usage_rows is not None else U.read_all()
    room = {h: U.headroom(u) for h, u in zip(HOSTS, rows)}  # None = unknown
    full = {h for h, r in room.items() if r is not None and r <= 100 - FULL_PERCENT}
    lines = []
    for p in pieces:
        h, tier = p['host'], int(p.get('tier') or 3)
        reason = None
        if h in full:
            reason = '%s 사용량 %s%% 이상' % (h, FULL_PERCENT)
        elif room.get(h) is None and tier <= 2:
            reason = '%s 사용량 확인 불가' % h
        if not reason:
            continue
        options = [x for x in HOSTS if x != h and x not in full and room.get(x) is not None
                   and not (x == 'claude' and me == 'claude' and not plan.get('allow_self'))]
        if not options:
            lines.append('%s: %s, 옮길 호스트가 없어 그대로 둡니다' % (p.get('id'), reason))
            continue
        target = max(options, key=lambda x: room[x])
        p['host'] = target
        p.pop('model', None)
        if target == 'agy':
            p['via'] = 'orca'
        elif str(p.get('via') or '').lower() == 'orca' and h == 'agy':
            p['via'] = 'cli'
        lines.append('%s: %s → %s (%s)' % (p.get('id'), h, target, reason))
    return lines


def transport(piece):
    default = 'orca' if piece.get('host') == 'agy' else 'cli'
    return str(piece.get('via') or default).lower()


def validate(plan, me, warnings=None):
    problems, warns = [], []

    def warn(piece, message):
        warns.append(message)
        piece.setdefault('_warnings', []).append(message)

    sk_cache = None  # read once per plan, live; a "_skills" key in the plan file is ignored
    tier_table = load_tier_models()
    tier_doc = MT.read_json(MT.tiers_path())
    model_lists, executables = {}, {}
    plan['_model_lists'] = model_lists
    claude_cli_probed = False
    pieces = plan.get('pieces') or []
    ids = [p.get('id') for p in pieces]
    if not pieces:
        problems.append('no pieces')
    if len(set(ids)) != len(ids) or None in ids:
        problems.append('every piece needs a unique id')
    for p in pieces:
        p.pop('_warnings', None)
        h = p.get('host')
        if h not in HOSTS:
            problems.append('%s: host must be one of %s' % (p.get('id'), ', '.join(HOSTS)))
            continue
        t_err, t_warn = resolve_tier(p, tier_table)
        if t_err:
            problems.append(t_err)
        if t_warn:
            warn(p, t_warn)
        if p.get('model'):
            if h not in model_lists:
                model_lists[h] = host_models(h, tier_table)
            listed = model_lists[h]
            if listed is None:
                reason = _HOST_MODEL_ERR.get(h) or ('cannot read %s host model list' % h)
                if p['model'] not in builtin_host_models(h):
                    problems.append(
                        '%s: model "%s" refused for %s because the host model list could not be read (%s); '
                        'cannot verify unknown model' % (p['id'], p['model'], h, reason))
                else:
                    w = '%s: could not verify model "%s" against %s host list (%s); allowing built-in default' % (
                        p['id'], p['model'], h, reason)
                    warn(p, w)
            else:
                if h == 'claude' and p['model'] not in listed and CLAUDE_ID_RE.match(p['model']) and not claude_cli_probed:
                    claude_cli_probed = True
                    cli_set = _claude_cli_models()
                    if cli_set:
                        listed = set(listed) | cli_set
                        model_lists[h] = listed
                if p['model'] not in listed and p.get('_auto_model'):
                    near = MT.nearest(tier_doc, h, p['tier'], listed, p['model'])
                    if near:
                        m2, e2 = parse_model_spec(near)
                        w = ('%s: configured tier %d model "%s" is not listed by %s; using the nearest tier %d model '
                             '"%s" (run `dispatch.py models --refresh`)' % (p['id'], p['tier'], p['model'], h, p['tier'],
                                                                           near))
                        p['model'] = m2
                        if e2:
                            p['effort'] = e2
                        warn(p, w)
                if p['model'] not in listed:
                    problems.append('%s: model "%s" is not listed by %s (check ~/.claude/ace/models.json or host models)'
                                    % (p['id'], p['model'], h))
        if h == me and not plan.get('allow_self'):
            problems.append('%s: %s is the orchestrator itself; do it here or set "allow_self": true' % (p['id'], h))
        if p.get('skills'):
            if sk_cache is None:
                sk_cache = host_skills()
            sk = sk_cache
            for name in p['skills'] if isinstance(p['skills'], list) else [p['skills']]:
                if not has_skill(sk, h, str(name)):
                    problems.append('%s: %s does not have the skill "%s" (dispatch.py skills)' % (p['id'], h, name))
        via = transport(p)
        if via not in ('cli', 'orca'):
            problems.append('%s: via must be cli or orca' % p['id'])
        if h == 'agy' and via != 'orca':
            problems.append('%s: Antigravity runs only via Orca ("via": "orca"); headless agy -p is not allowed' % p['id'])
        if via == 'orca':
            if p.get('read_only') and h != 'agy':
                problems.append('%s: Orca cannot enforce read-only for %s; run read-only pieces via cli' % (p['id'], h))
            if p.get('resume'):
                problems.append('%s: follow up an Orca worker with `orca orchestration send`, not resume' % p['id'])
            if not (os.environ.get('ORCA_CLI_COMMAND') or os.environ.get('ORCA_TERMINAL_HANDLE')):
                problems.append('%s: via orca needs a session started by Orca' % p['id'])
            if os.path.normcase(os.path.abspath(p.get('dir', ''))) != os.path.normcase(os.getcwd()):
                problems.append('%s: an Orca worker starts in the current workspace (%s); set dir to it or run '
                                'the piece via cli' % (p['id'], os.getcwd()))
        if not os.path.isdir(p.get('dir', '')):
            problems.append('%s: dir does not exist: %s' % (p['id'], p.get('dir')))
        if not (p.get('prompt') or p.get('prompt_file')):
            problems.append('%s: prompt or prompt_file is required' % p['id'])
        if not p.get('read_only') and not p.get('files'):
            problems.append('%s: an editing piece needs its file scope ("files")' % p['id'])
        if via == 'cli' and h in ('claude', 'codex'):
            if h not in executables:
                executables[h] = {'claude': U.find_claude, 'codex': U.find_codex}[h]()
            p['_exe'] = executables[h]
            if not p['_exe']:
                problems.append('%s: %s CLI not found' % (p['id'], h))
    edits = [p for p in pieces if not p.get('read_only') and p.get('files')]
    for i, a in enumerate(edits):
        for b in edits[i + 1:]:
            if os.path.normcase(os.path.abspath(a['dir'])) != os.path.normcase(os.path.abspath(b['dir'])):
                continue
            for ga in a['files']:
                for gb in b['files']:
                    na, nb = _norm_glob(ga), _norm_glob(gb)
                    if na == nb or fnmatch.fnmatch(na, nb) or fnmatch.fnmatch(nb, na):
                        problems.append('%s and %s both edit %s' % (a['id'], b['id'], ga if ga == gb else ga + ' / ' + gb))
    all_edits = [p for p in pieces if not p.get('read_only') and p.get('dir')]
    for p in pieces:
        if transport(p) == 'orca' and p.get('read_only') and p.get('dir'):
            conflict = [q['id'] for q in all_edits if q is not p and _dirs_overlap(p['dir'], q['dir'])]
            if conflict:
                problems.append(
                    '%s: read-only Orca piece cannot overlap folder %s (same, parent, or child) with editing piece(s) %s; '
                    'run read-only Orca pieces in a separate plan after editing pieces finish so their baseline is clean'
                    % (p['id'], p['dir'], ', '.join(conflict)))
    plan['_warnings'] = warns
    if warnings is not None:
        warnings.extend(warns)
    return problems


def _tier_label(t):
    return 'T%d' % t if isinstance(t, int) and not isinstance(t, bool) else '-'


def tok(t):
    if not t:
        return '-'
    s = '%s (in %s / out %s' % (f"{t.get('total', 0):,}", f"{t.get('input', 0):,}", f"{t.get('output', 0):,}")
    if t.get('thinking'):
        s += ' / think %s' % f"{t['thinking']:,}"
    if t.get('cache_read'):
        s += ' / cache %s' % f"{t['cache_read']:,}"
    return s + ')'


def _outside(r):
    """Outside-scope files; the ones the worker's own edit events name are marked (작업자), the rest need explaining."""
    worker = set(r.get('outside_worker') or [])
    return ', '.join(f + (' (작업자)' if f in worker else '') for f in r.get('outside_scope') or [])


def summary(task, results, me):
    head = ['# dispatch: %s' % (task or ''), '', '오케스트레이터: %s' % me, '']
    head += header(['조각', '호스트', '티어', '모델', '추론', '결과', '변경 파일', '범위 밖', '토큰', '시간(s)', '검사', '세션'])
    for r in results:
        host = r['host'] + (' (orca)' if r.get('via') == 'orca' else '')
        head.append(row(r['id'], host, _tier_label(r.get('tier')), r['model'] or '(기본)', r['effort'] or '(기본)',
                        r['status'], len(r['changed']), _outside(r) or '-', tok(r['tokens']), r['duration_s'],
                        r['review'], r.get('session_id') or '-'))
    for r in results:
        if r['error']:
            head.append('\n- %s 오류: %s' % (r['id'], r['error']))
    pending = [r for r in results if r['status'] == 'orca-pending']
    if pending:
        workers = [r for r in pending if r['host'] != 'agy']
        chats = [r for r in pending if r['host'] == 'agy']
        if workers:
            head.append('\nPieces to start as Orca workers (run together in one shell command -> end turn -> wait for worker_done with non-empty report -> run collect):\n')
            head += ['- %s: `%s`' % (r['id'], r.get('orca')) for r in workers]
        if chats:
            head.append('\nPieces to start as Orca chats (run orca-launch -> verify outcome.kind=structured and prompt delivered -> wait until agent list/read shows state=done with non-empty reply -> check git status if read_only -> run collect):\n')
            head += ['- %s: `%s`' % (r['id'], r.get('orca')) for r in chats]
    return '\n'.join(head) + '\n'


LOG_DIR = os.path.dirname(LEDGER)


def log_text(out, task, results, me):
    lines = [summary(task, results, me), '실행 폴더: `%s`' % out, '']
    for r in results:
        lines += ['## %s — %s / %s / %s / %s → %s' % (
            r['id'], r['host'], _tier_label(r.get('tier')), r['model'] or '(기본)', r['effort'] or '(기본)', r['status']), '',
                  '- 폴더: `%s`' % r['dir'],
                  '- 티어: %s' % _tier_label(r.get('tier')),
                  '- 범위: %s' % (', '.join(r['files']) or '(읽기 전용)'),
                  '- 세션: `%s`' % (r.get('session_id') or '-'),
                  '- 다시 열기: `%s`' % (r.get('resume') or '-'),
                  '- 변경 파일: %s' % (', '.join('%s (%s)' % (c['file'], c['change']) for c in r['changed']) or '없음'),
                  '- 범위 밖: %s' % (_outside(r) or '없음'),
                  '- 토큰: %s, 시간 %ss' % (tok(r['tokens']), r['duration_s']),
                  '- 검사: %s' % r['review'], '']
        if r.get('error'):
            lines += ['- 오류: %s' % r['error'], '']
        lines += ['### 요청', '', '```text', (r.get('prompt') or '').strip(), '```', '',
                  '### 최종 답변', '', (r.get('final') or '(없음)').strip(), '']
    return '\n'.join(lines) + '\n'


def write_log(out, task, results, me):
    """One readable Markdown file per dispatch, in the run folder and in ~/.claude/ace/dispatch/:
    exec/print runs do not show up in the hosts' app chat lists."""
    text = log_text(out, task, results, me)
    write(os.path.join(out, 'log.md'), text)
    ref = os.path.join(out, '.log_copy')
    copy = read(ref, 'utf-8').strip() if os.path.isfile(ref) else None
    if not copy:
        safe = ''.join(ch if ch.isalnum() or ch in '-_' else '-' for ch in (task or 'task'))[:40].strip('-')
        copy = os.path.join(LOG_DIR, '%s-%s.md' % (time.strftime('%Y%m%d-%H%M'), safe or 'task'))
    try:
        os.makedirs(LOG_DIR, exist_ok=True)
        write(copy, text)
        write(ref, copy)
        return copy
    except OSError:
        return os.path.join(out, 'log.md')


def write_reports(out, task, results, me):
    write(os.path.join(out, 'summary.md'), summary(task, results, me))
    return write_log(out, task, results, me)


def update_results(out, results):
    dump(os.path.join(out, 'results.json'), results)
    return results[0].get('task') if results else None


def cmd_review(a):
    """Record the check result and rewrite the run reports."""
    path = os.path.join(a.out, 'results.json')
    results = load(path, encoding='utf-8')
    hit = [r for r in results if r['id'] == a.id]
    if not hit:
        print('no piece %s in %s' % (a.id, path))
        return 2
    hit[0]['review'] = a.status
    task = update_results(a.out, results)
    dump(os.path.join(a.out, a.id, 'result.json'), hit[0])
    # models --stats joins the last review by (out, id).
    append(LEDGER, dict(type='review', at=time.strftime('%Y-%m-%d %H:%M:%S'), task=task, id=a.id,
                        out=hit[0].get('out'), host=hit[0].get('host'), model=hit[0].get('model'), review=a.status))
    print('%s: %s → %s' % (a.id, a.status, write_reports(a.out, task, results, whoami())))
    return 0


def models_notes(plan):
    """Upkeep line (stale tier file, unmapped listed models) and within-tier routing notes for run/--dry-run."""
    doc = MT.read_json(MT.tiers_path())
    line = MT.upkeep_line(doc, plan.get('_model_lists') or {})
    notes = [line] if line else []
    st = MT.stats(MT.ledger_rows(LEDGER))
    return notes + MT.routing_notes(plan.get('pieces') or [], st, doc)


def _codex_cache_path():
    return os.path.join(os.environ.get('CODEX_HOME') or os.path.expanduser('~/.codex'), 'models_cache.json')


def _codex_ids(cache):
    return {m['slug'] for m in (cache or {}).get('models') or [] if isinstance(m, dict) and m.get('slug')}


def _recompute(rows, source, previous):
    """Rebuild the tier file and the unpinned models.json slots from local host lists (no model turn)."""
    cache = MT.read_json(_codex_cache_path())
    codex_ids = _codex_ids(cache)
    lists = {'codex': codex_ids or None, 'claude': host_models('claude'), 'agy': host_models('agy')}
    cfg = MT.read_json(MT.models_cfg_path(), {})
    doc = MT.compute(lists, rows, cfg, DEFAULT_TIER_MODELS, source, cache, previous)
    MT.write_json(MT.tiers_path(), doc)
    cfg, changes = MT.apply_slots(cfg, doc)
    MT.write_json(MT.models_cfg_path(), cfg)
    for h, v in lists.items():
        if v is None:
            print('WARNING: %s model list unreadable (%s); kept its previous tiers' % (h, _HOST_MODEL_ERR.get(h) or '-'))
    return doc, changes


def cmd_models(a):
    previous = MT.read_json(MT.tiers_path())
    prev_rows = (previous or {}).get('scores') or {}
    prev_source = (previous or {}).get('source') or 'none'
    if a.stats:
        print(MT.stats_table(MT.stats(MT.ledger_rows(LEDGER, a.days))))
        print('\nRule: within a tier, prefer the host/model with the higher record score '
              '((통과 + 0.5 × 수정 후 통과) / reviewed − 0.1 × rework/run − 0.2 × (scope-violation + error)/run; '
              'needs ≥ 3 reviewed runs of the same piece kind); kind and headroom rules come first.')
        return 0
    if a.map:
        host, model, tier = a.map
        if host not in HOSTS or not tier.isdigit():
            print('usage: models --map <claude|codex|agy> <model> <1-4> --why "<evidence>"')
            return 2
        cfg, err = MT.map_model(MT.read_json(MT.models_cfg_path(), {}), host, model, int(tier), a.why)
        if err:
            print('REFUSED: ' + err)
            return 2
        MT.write_json(MT.models_cfg_path(), cfg)
        doc, changes = _recompute(prev_rows, prev_source, previous)
    elif a.refresh:
        if a.leaderboard_file:
            rows, source = MT.parse_leaderboard(MT.read_json(a.leaderboard_file, {})), 'file %s' % a.leaderboard_file
        elif MT.aa_key():
            try:
                rows, source = MT.fetch_leaderboard(MT.aa_key()), MT.AA_SOURCE
            except Exception as e:  # network or key problem: keep the previous scores
                rows, source = prev_rows, 'previous scores (%s); Artificial Analysis failed: %s' % (prev_source, e)
        else:
            rows = prev_rows
            source = ('previous scores (%s)' % prev_source if prev_rows else
                      'no leaderboard: AA_API_KEY not set (host hints and configured tiers only)')
        doc, changes = _recompute(rows, source, previous)
    else:
        if not previous:
            print('no tier file yet: run `dispatch.py models --refresh`')
            return 0
        print('tier file %s (%s, source: %s)\n' % (MT.tiers_path(), previous.get('updated'), previous.get('source')))
        print(MT.tier_table(previous))
        return 0
    print('tier file %s (%s, source: %s)\n' % (MT.tiers_path(), doc['updated'], doc['source']))
    print(MT.tier_table(doc))
    print('\nmodels.json %s: %s' % (MT.models_cfg_path(), '; '.join(changes) if changes else 'no slot changes'))
    unmapped = ['%s: %s' % (h, ', '.join(hd['unmapped'])) for h, hd in sorted(doc['hosts'].items()) if hd.get('unmapped')]
    if unmapped:
        print('UNMAPPED (%s): map each with `dispatch.py models --map <host> <model> <tier> --why "<evidence>"`'
              % '; '.join(unmapped))
    if not MT.aa_key() and not a.leaderboard_file and not a.map:
        print('NOTE: set AA_API_KEY (free key, artificialanalysis.ai) for leaderboard scores; see references/models.md')
    return 0


def cmd_run(a):
    from concurrent.futures import ThreadPoolExecutor
    plan = load(a.plan)
    base = os.path.dirname(os.path.abspath(a.plan))
    ctx = orchestrator_context(plan, whoami())
    for p in plan.get('pieces') or []:
        p['_task'] = plan.get('task')
        p['_ctx'] = ctx
        if p.get('prompt_file') and not os.path.isabs(p['prompt_file']):
            p['prompt_file'] = os.path.join(base, p['prompt_file'])
        p['dir'] = os.path.abspath(p.get('dir') or base)
        p['via'] = transport(p)
        p['_self'] = p.get('host') == whoami()
        p['_allow_self'] = bool(plan.get('allow_self'))
    for p in plan.get('pieces') or []:
        if p.get('read_only') and p.get('via') == 'orca':
            p['_others'] = []
            continue
        same = [q for q in plan['pieces'] if q is not p and not q.get('read_only')
                and os.path.normcase(q['dir']) == os.path.normcase(p['dir'])]
        p['_others'] = [g for q in same for g in (q.get('files') or [])]
    me = whoami()
    if os.environ.get('ACE_DISPATCH_CHILD'):
        print('PLAN REFUSED:\n- this is a dispatch worker: do the work directly, never re-dispatch')
        return 2
    warns = []
    for line in auto_reroute(plan, me):
        print('ROUTING: ' + line)
    problems = validate(plan, me, warnings=warns)
    if problems:
        print('PLAN REFUSED:\n- ' + '\n- '.join(problems))
        return 2
    for w in warns:
        print('WARNING: ' + w)
    for line in models_notes(plan):
        print(line)
    if a.dry_run:
        for p in plan['pieces']:
            if p.get('via') == 'orca':
                print('%s [%s, orca, model=%s]: %s' % (
                    p['id'], _tier_label(p.get('tier')), p.get('model') or '-',
                    orca_command(p, os.path.join('<out>', p['id'], 'prompt.md'), '<out>')))
                continue
            cmd, stdin_text, _ = build(p, framing(p) + (p.get('prompt') or '<prompt_file>'))
            shown = [c if len(c) < 120 else c[:60] + '…' for c in cmd]
            print('%s [%s, %s]: %s%s' % (p['id'], _tier_label(p.get('tier')), p.get('via') or 'cli',
                                             ' '.join(shown), '  < stdin' if stdin_text else ''))
        print('\n--- context block (new briefs) ---\n' + context_block(ctx))
        return 0
    out = a.out or os.path.join(tempfile.gettempdir(), 'ace-dispatch', time.strftime('%Y%m%d-%H%M%S'))
    os.makedirs(out, exist_ok=True)
    exclude_out(out)
    print('dispatch: %d pieces → %s' % (len(plan['pieces']), out), flush=True)
    reg = register_run(plan['pieces'], max(int(p.get('timeout') or 1800) for p in plan['pieces']) * len(plan['pieces']))
    try:
        with ThreadPoolExecutor(max(1, min(len(plan['pieces']), a.parallel))) as ex:
            futs = [ex.submit(run_piece, p, out) for p in plan['pieces']]
            results = []
            for fu in futs:
                r = fu.result()
                results.append(r)
                print('  %s %s/%s → %s (%ss, %s)' % (r['id'], r['host'], r['model'], r['status'], r['duration_s'],
                                                    tok(r['tokens'])), flush=True)
    finally:
        unregister_run(reg)
    task = plan.get('task')
    log = write_reports(out, task, results, me)
    dump(os.path.join(out, 'results.json'), results)
    print(summary(task, results, me))
    print('log: ' + log)
    return 0 if all(r['status'] in ('done', 'orca-pending') for r in results) else 1


# ---------------------------------------------------------------- skills per host

SKILLS_CACHE = os.path.join(os.path.expanduser('~'), '.claude', 'ace', 'dispatch', 'skills.json')
# Built-in skills a host serves from its own binary (not on disk) are not listed; everything installed is.


def _skill_meta(path):
    """(name, description) from a SKILL.md front matter; None when unreadable."""
    try:
        with open(path, encoding='utf-8', errors='replace') as f:
            head = f.read(4000)
    except OSError:
        return None
    m = re.match(r'﻿?---\s*\n(.*?)\n---', head, re.S)
    if not m:
        return None
    fm = m.group(1)
    name = re.search(r'^name:\s*(?:"([^"\n]*)"|\'([^\'\n]*)\'|([^#\n]*))', fm, re.M)
    nm = next((g for g in (name.groups() if name else ()) if g is not None), '').strip()
    desc = re.search(r'^description:\s*(?:[>|][-+]?\s*\n((?:[ \t]+.*(?:\n|$))+)|(.*))', fm, re.M)
    text = ''
    if desc:
        text = ' '.join(x.strip() for x in desc.group(1).splitlines()) if desc.group(1) else (desc.group(2) or '')
        if not desc.group(1):
            text = re.sub(r'\s+#.*$', '', text) if not text.lstrip().startswith(('"', "'")) else text
    return (nm or os.path.basename(os.path.dirname(path))), text.strip().strip('"\'')


def _skills_in(root, prefix=''):
    out = []
    for p in sorted(glob.glob(os.path.join(root, '*', 'SKILL.md'))):
        meta = _skill_meta(p)
        if meta:
            out.append({'name': (prefix + ':' if prefix else '') + meta[0], 'base': meta[0], 'desc': meta[1][:300],
                        'path': p})
    return out


def _codex_enabled_plugins(cfg):
    """(name, marketplace) of every [plugins."name@market"] table whose `enabled` is true (comments and other keys
    in the table allowed)."""
    out, cur = [], None
    for raw in cfg.splitlines():
        line = raw.split('#', 1)[0].strip()
        m = re.match(r'^\[\s*plugins\."([^"@]+)@([^"]+)"\s*\]$', line)
        if m:
            cur = (m.group(1), m.group(2))
            continue
        if line.startswith('['):
            cur = None
            continue
        if cur and re.match(r'^enabled\s*=\s*true$', line):
            out.append(cur)
            cur = None
    return out


def _codex_version_dir(base):
    """The version folder Codex uses: `local` first, then the highest version name (not the newest mtime)."""
    if not os.path.isdir(base):
        return None
    names = [d for d in os.listdir(base) if os.path.isdir(os.path.join(base, d))]
    if 'local' in names:
        return os.path.join(base, 'local')
    key = lambda v: [int(x) if x.isdigit() else -1 for x in re.split(r'[.\-+]', v)]  # noqa: E731
    return os.path.join(base, max(names, key=key)) if names else None


def claude_live_skills(timeout=60):
    event = next(_claude_init(timeout, skills=True), None)
    return [str(x) for x in event.get('skills') or []] if event else None


def host_skills(live=True):
    """Installed skills per host: {'claude': [...], 'codex': [...], 'agy': [...]} (name, base, desc, path).
    Read fresh on every call, so a skill installed later shows up the next time. Claude's list is the one Claude Code
    reports (live=True), merged with its skill folders for descriptions."""
    home = os.path.expanduser('~')
    res = {'claude': [], 'codex': [], 'agy': []}
    # Claude Code: user skills + installed plugins (descriptions), then the live list from Claude Code itself
    res['claude'] += _skills_in(os.path.join(home, '.claude', 'skills'))
    try:
        with open(os.path.join(home, '.claude', 'plugins', 'installed_plugins.json'), encoding='utf-8') as f:
            inst = json.load(f)
        for key, rows in (inst.get('plugins', inst) or {}).items():
            path = (rows or [{}])[0].get('installPath') if isinstance(rows, list) else None
            if path:
                res['claude'] += _skills_in(os.path.join(path, 'skills'), key.split('@')[0])
    except (OSError, ValueError, AttributeError):
        pass
    names = claude_live_skills() if live else None
    if names is not None:  # what Claude Code loads, nothing more (a disabled plugin's files are ignored)
        disk = {x['name'].lower(): x for x in res['claude']}
        res['claude'] = [disk.get(n.lower()) or {'name': n, 'base': n.split(':')[-1], 'desc': '', 'path': '(built in)'}
                         for n in names]
    res['_claude_live'] = names is not None
    # Codex: user + system skills + plugins enabled in config.toml
    cx = os.path.join(home, '.codex')
    res['codex'] += _skills_in(os.path.join(cx, 'skills')) + _skills_in(os.path.join(cx, 'skills', '.system'))
    try:
        cfg = read(os.path.join(cx, 'config.toml'), 'utf-8', 'replace')
        for name, market in _codex_enabled_plugins(cfg):
            base = os.path.join(cx, 'plugins', 'cache', market, name)
            ver = _codex_version_dir(base)
            for root in ([os.path.join(ver, 'skills')] if ver else []) + [os.path.join(base, 'skills')]:
                if os.path.isdir(root):
                    res['codex'] += _skills_in(root, name)
                    break
    except OSError:
        pass
    # Antigravity: the CLI's built-in skills + installed plugins
    gm = os.path.join(home, '.gemini')
    res['agy'] += _skills_in(os.path.join(gm, 'antigravity-cli', 'builtin', 'skills'))
    for plug in sorted(glob.glob(os.path.join(gm, 'config', 'plugins', '*'))):
        res['agy'] += _skills_in(os.path.join(plug, 'skills'), os.path.basename(plug))
    return res


def only_on(skills):
    """{host: [skill]} of skills (by base name) no other host has."""
    skills = {h: r for h, r in skills.items() if not h.startswith('_')}
    bases = {h: {s['base'].lower() for s in rows} for h, rows in skills.items()}
    out = {}
    for h, rows in skills.items():
        others = set().union(*(b for k, b in bases.items() if k != h))
        seen, mine = set(), []
        for s in rows:
            b = s['base'].lower()
            if b not in others and b not in seen:
                seen.add(b)
                mine.append(s)
        out[h] = mine
    return out


def has_skill(skills, host, name):
    """`plugin:skill` must match that plugin's skill; a bare name matches any skill of that name."""
    name = name.lower()
    rows = skills.get(host, [])
    if ':' in name:
        return any(s['name'].lower() == name for s in rows)
    return any(s['base'].lower() == name or s['name'].lower() == name for s in rows)


def cmd_skills(a):
    sk = host_skills()
    try:
        os.makedirs(os.path.dirname(SKILLS_CACHE), exist_ok=True)
        dump(SKILLS_CACHE, sk)
    except OSError:
        pass
    only = only_on(sk)
    if a.json:
        print(json.dumps({'only_on': only, 'counts': {h: len(r) for h, r in sk.items() if not h.startswith('_')},
                          'claude_live': sk.get('_claude_live')}, ensure_ascii=False, indent=1))
        return 0
    print('설치된 스킬: ' + ', '.join('%s %d' % (h, len(r)) for h, r in sk.items() if not h.startswith('_'))
          + ('' if sk.get('_claude_live') else ' (Claude 목록은 폴더만 읽음: Claude Code 시작 정보를 못 받음)'))
    print('\n| 호스트 | 그 호스트에만 있는 스킬 | 설명 |\n| --- | --- | --- |')
    for h, rows in only.items():
        for s in rows:
            print('| %s | %s | %s |' % (h, s['name'], (s['desc'][:110] + '…') if len(s['desc']) > 110 else s['desc']))
    return 0


def cmd_ledger(a):
    try:
        with open(LEDGER, encoding='utf-8') as f:
            rows = [json.loads(x) for x in f if x.strip()]
        rows = [r for r in rows if r.get('type') != 'review']  # review lines feed models --stats
    except OSError:
        print('no ledger yet: ' + LEDGER)
        return 0
    rows = rows[-a.last:]
    print('\n'.join(header('시각 작업 조각 호스트 티어 모델 추론 결과 변경 토큰 시간(s)'.split())))
    for r in rows:
        print(row(r.get('at'), r.get('task') or '', r.get('id'), r.get('host'), _tier_label(r.get('tier')),
                  r.get('model') or '(기본)', r.get('effort') or '(기본)', r.get('status'), r.get('changed'),
                  tok(r.get('tokens')), r.get('duration_s')))
    return 0


def main(argv):
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    sub = ap.add_subparsers(dest='cmd', required=True)
    def command(name, handler):
        parser = sub.add_parser(name)
        parser.set_defaults(handler=handler)
        return parser

    s = command('usage', U.show)
    s.add_argument('--json', action='store_true')
    s.add_argument('--host', default='claude,codex,agy', help='comma-separated hosts (default: claude,codex,agy)')
    s = command('run', cmd_run)
    s.add_argument('plan')
    s.add_argument('--out')
    s.add_argument('--parallel', type=int, default=2)  # user rule: two pieces at a time
    s.add_argument('--dry-run', action='store_true')
    s = command('orca-launch', cmd_orca_launch)
    s.add_argument('out', help='dispatch run output folder')
    s.add_argument('id', help='piece id to launch via orca agent launch')
    s.add_argument('--again', action='store_true', help='launch a new session even if already launched')
    s = command('ledger', cmd_ledger)
    s.add_argument('--last', type=int, default=30)
    command('whoami', lambda _: print(whoami()) or 0)
    s = command('skills', cmd_skills)
    s.add_argument('--json', action='store_true')
    s = command('review', cmd_review)
    s.add_argument('out')
    s.add_argument('id')
    s.add_argument('status')
    s = command('models', cmd_models)
    s.add_argument('--refresh', action='store_true', help='re-read the leaderboard and host model lists')
    s.add_argument('--leaderboard-file', help='use a saved leaderboard JSON instead of the network')
    s.add_argument('--map', nargs=3, metavar=('HOST', 'MODEL', 'TIER'), help='record a model -> tier mapping')
    s.add_argument('--why', help='evidence for --map')
    s.add_argument('--stats', action='store_true', help='outcome record per host/model and piece kind')
    s.add_argument('--days', type=int, default=90)
    s = command('collect', cmd_collect)
    s.add_argument('out')
    s.add_argument('id')
    s.add_argument('--final-file', required=True, help="the worker's non-empty report (worker_done / agent read output)")
    s.add_argument('--dispatch', help='the Orca session/dispatch id, for agent read / worker-read later')
    s.add_argument('--session-json', help='JSON file from `orca agent read <id> --json` to verify state=done and non-empty answer')
    s.add_argument('--verify-orca', action='store_true', help='run `orca agent read <id> --json` and verify state=done before collecting')
    s.add_argument('--failed', metavar='REASON', help='the worker reported failure (worker_done says it failed)')
    s.add_argument('--again', action='store_true', help='collect a piece that was already collected')
    a = ap.parse_args(argv)
    return a.handler(a)


if __name__ == '__main__':
    if hasattr(sys.stdout, 'reconfigure'):
        sys.stdout.reconfigure(encoding='utf-8')
    sys.exit(main(sys.argv[1:]))
