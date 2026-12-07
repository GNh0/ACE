"""Hand pieces of a development task to Claude Code, Codex, and Antigravity (via Orca).

Antigravity runs only through Orca ("via": "orca", an Orca chat on the user's Google-account sign-in:
`orca agent launch --agent antigravity --surface chat`), never headless `agy -p`. A plan piece with
"host": "agy" and "via": "cli" is refused. Both read-only and editing Antigravity pieces are allowed
(Orca cannot enforce read-only, so the brief states it and the orchestrator checks `git status` after).

  python -B dispatch.py usage [--json]                      remaining usage per host (see usage.py)
  python -B dispatch.py run plan.json [--out DIR] [--dry-run] run the pieces of a plan in parallel
  python -B dispatch.py orca-launch OUT ID [--again]        launch an Antigravity Orca chat without shell re-parsing
  python -B dispatch.py ledger [--last N]                   past pieces: host, tier, model, effort, tokens, result
  python -B dispatch.py whoami                              which host is running this (the orchestrator)
  python -B dispatch.py skills [--json]                     installed skills per host; the ones only one host has
  python -B dispatch.py review OUT ID "통과"                 record a piece's check result (rewrites the log)
  python -B dispatch.py collect OUT ID --final-file F (--session-json S | --verify-orca)  finish an Orca piece
  python -B dispatch.py models [--refresh | --map HOST MODEL TIER --why E | --stats [--days N]]  model tiers and records

plan.json:
  {"task": "short name", "decisions": "what the user and the orchestrator decided (goes into every brief)",
   "cwd": "the orchestrator's working folder (default: this process's cwd)",
   "pieces": [{"id": "a", "host": "codex|claude|agy", "tier": 2, "kind": "feature|edit|review|lookup",
               "model": "...", "effort": "low|medium|high|xhigh",
               "dir": "C:/work/folder", "files": ["src/A.cs", "sql/*.sql"], "read_only": false,
               "needs_db": false, "timeout": 1800, "prompt": "..." | "prompt_file": "piece-a.md",
               "resume": "<worker session id of an earlier run of this piece: follow-up in that session>",
               "billing": "auto|credit|sub", "via": "cli|orca", "skills": ["imagegen"]}]}

Skills: a piece that needs a skill only one host has (dispatch.py skills) goes to that host and lists it in "skills";
the plan is refused when the host does not have it. The brief tells the worker to use it and to copy what it creates
outside its folder (a generated image) into the folder. A Codex piece with "skills" and "billing": "auto" runs on
the subscription: host-only skills lean on the subscription's built-in tools (imagegen's image_gen).

Billing (Claude pieces): "auto" (default) runs on the organization's API credit when the ACE credit key is registered
and the credit is not marked exhausted, else on the subscription; "credit" refuses the plan when the credit is not
usable; "sub" always uses the subscription. Key, exhaustion state and the clean environment come from the ACE credit
skill (ACE skills/credit/scripts/credit_run.py, or ACE_CREDIT_RUN). A Claude piece on the credit is a
different account, so a Claude orchestrator may dispatch it without "allow_self". "credit balance is too low" marks
the credit exhausted and an "auto" piece re-runs on the subscription.
Billing (Codex pieces): "credit" = the OpenAI API key of the Codex APIs launcher, decrypted per run (Windows DPAPI, the
launcher's own scheme) and passed only as CODEX_API_KEY to that `codex exec`; never printed or written. The vault path
is "openai_vault" in ~/.claude/ace/credit.json (or ACE_OPENAI_VAULT); without it Codex stays on its subscription. "auto" =
API first, except when the subscription's weekly window resets within BALANCE_HOURS with more than BALANCE_LEFT % left
(that headroom would be lost): then the subscription. insufficient_quota marks the API exhausted for 24 h
(openai-state.json) and an "auto" piece that changed nothing re-runs on the subscription.
Via (where a piece runs): "cli" (default for claude/codex) runs headless here. "orca" (default and only allowed
via for agy; also available for Codex or subscription Claude editing pieces inside Orca) is not run directly: `run`
writes its brief and a before-snapshot and prints the `orca` launch command (`orca agent launch --agent antigravity
--surface chat` for agy, `orca orchestration worker-start` for claude/codex); the orchestrator starts it and runs
`collect` for the diff and the result.

Base instructions: Codex runs with -c model_instructions_file=<ACE>/skills/dispatch/base/codex.md (replaces Codex's
default instructions; tools and sandbox stay Codex's). Claude keeps its default system prompt plus
--append-system-prompt base/claude-append.md (never --system-prompt).
Context block (every new brief): the plan's decisions, the orchestrator's memory paths (Claude
~/.claude/projects/<key>/memory/MEMORY.md, Codex ~/.codex/memories/ and AGENTS.md), the ACE state file
~/.claude/ace/state/<key>.md inlined (max 3000 chars), the orchestrator's transcript path, and this ACE folder.

Every piece runs headless in its `dir`:
  codex  : codex exec --json --skip-git-repo-check -s workspace-write|read-only -C dir -m model
           -c model_reasoning_effort=... [-c mcp_servers={}] -      (prompt on stdin; the CLI bundled with the
           Codex app first, since the standalone one fails on the app's config.toml; config.toml is never written)
  claude : claude -p --output-format stream-json --verbose --permission-mode acceptEdits|plan --model --effort
           [--strict-mcp-config --mcp-config {"mcpServers":{}}]      (prompt on stdin)
Each worker runs in a job object: its whole process tree (MCP servers too) is killed when it ends
or times out. DB MCP servers are off unless the piece says needs_db. Codex and Claude keep ACE hooks/ace_db_guard.py when the plugin and its hooks are installed.

Checks before running: the hosts exist, no two pieces share a file (same dir, overlapping globs), the
orchestrator's own host is only used when the plan asks for it. After each piece: the trace (raw.jsonl), the final
message (final.md), changed files and a unified diff (diff.patch) from a before/after snapshot of `dir`, files
changed outside the piece's scope, token usage, duration and timeout. result.json per piece, summary.md for the
run, log.md (request, final answer, changed files, check, worker session id and how to reopen it) copied to
~/.claude/ace/dispatch/<yyyymmdd-hhmm>-<task>.md, and one line per piece in ~/.claude/ace/dispatch/ledger.jsonl.
Exec/print runs are not listed in the hosts' app chat lists, so the log is the record. For project work set
`dir` to the project folder itself (Codex -C), never a temp copy. Nothing here reads credentials.
"""
import argparse
import difflib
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
from concurrent.futures import ThreadPoolExecutor

sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)
import usage as U  # noqa: E402
import model_tiers as MT  # noqa: E402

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
        '1': 'gpt-6.2-astra:high',  # Codex marks it "most capable"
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
WIN_CMDLINE_LIMIT = 32766
CMD_BAT_LIMIT = 8191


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
    cfg_dir = os.environ.get('CLAUDE_CONFIG_DIR') or os.path.join(os.path.expanduser('~'), '.claude')
    out = set()
    for name in ('settings.json', 'settings.local.json', 'remote-settings.json'):
        path = os.path.join(cfg_dir, name)
        try:
            with open(path, encoding='utf-8-sig') as f:
                data = json.load(f)
        except (OSError, ValueError):
            continue
        if not isinstance(data, dict):
            continue
        m = _clean_claude_model_id(data.get('model'))
        if m:
            out.add(m)
        avail = data.get('availableModels')
        if isinstance(avail, list):
            for item in avail:
                m = _clean_claude_model_id(item)
                if m:
                    out.add(m)
        env = data.get('env')
        if isinstance(env, dict):
            for k in ('ANTHROPIC_MODEL', 'ANTHROPIC_DEFAULT_OPUS_MODEL', 'ANTHROPIC_DEFAULT_SONNET_MODEL',
                      'ANTHROPIC_DEFAULT_HAIKU_MODEL', 'CLAUDE_CODE_SUBAGENT_MODEL'):
                m = _clean_claude_model_id(env.get(k))
                if m:
                    out.add(m)
    return out


def _claude_cli_models(timeout=30):
    """`claude-*` model ids reported by the local Claude CLI init event (local `/usage`: no model turn, cost 0)."""
    exe = U.find_claude()
    if not exe:
        return set()
    try:
        stdout, _, _, timed_out = U.run_tree(
            [exe, '-p', '--output-format', 'stream-json', '--verbose', '--strict-mcp-config', '--mcp-config',
             '{"mcpServers":{}}'], '/usage', timeout=timeout, cwd=U._quiet_dir(),
            env=child_env('claude', U.claude_env()))
        if timed_out:
            return set()
    except Exception:
        return set()
    out = set()
    for line in (stdout or '').splitlines():
        try:
            d = json.loads(line)
        except ValueError:
            continue
        if d.get('type') == 'system' and d.get('subtype') == 'init':
            m = _clean_claude_model_id(d.get('model'))
            if m:
                out.add(m)
            for key in ('models', 'availableModels', 'available_models'):
                vals = d.get(key)
                if isinstance(vals, list):
                    for item in vals:
                        m = _clean_claude_model_id(item if isinstance(item, str) else
                                                   (item.get('id') if isinstance(item, dict) else None))
                        if m:
                            out.add(m)
    return out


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
    cfg_path = path or os.environ.get('ACE_MODELS_JSON') or MODELS_CFG
    merged = {h: dict(tiers) for h, tiers in DEFAULT_TIER_MODELS.items()}
    try:
        with open(cfg_path, encoding='utf-8-sig') as f:
            data = json.load(f)
        if isinstance(data, dict):
            for h in HOSTS:
                if isinstance(data.get(h), dict):
                    for k, v in MT.slot_specs(data[h]).items():  # "1": "model" or {"model": ..., "pinned": true}
                        merged[h][k] = v
    except (OSError, ValueError):
        pass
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
        cx_home = os.environ.get('CODEX_HOME') or os.path.join(os.path.expanduser('~'), '.codex')
        cache = os.path.join(cx_home, 'models_cache.json')
        try:
            with open(cache, encoding='utf-8-sig') as f:
                data = json.load(f)
            slugs = {m['slug'] for m in (data.get('models') or []) if isinstance(m, dict) and m.get('slug')}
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


CREDIT_DIR = os.environ.get('ACE_CREDIT_RUN') or os.path.join(os.path.dirname(os.path.dirname(HERE)), 'credit',
                                                                'scripts')  # ACE's own skills/credit
_CREDIT = []


def credit():
    """The ACE credit module (key lookup, exhaustion state, clean env), or None when it is not installed."""
    if not _CREDIT:
        mod = None
        if os.path.isfile(os.path.join(CREDIT_DIR, 'credit_run.py')):
            if CREDIT_DIR not in sys.path:
                sys.path.insert(0, CREDIT_DIR)
            try:
                import credit_run as mod  # noqa: E402
            except Exception:  # a broken credit module must not break dispatch
                mod = None
        _CREDIT.append(mod)
    return _CREDIT[0]


OPENAI_STATE = os.path.join(os.path.expanduser('~'), '.claude', 'ace', 'dispatch', 'openai-state.json')
OPENAI_LOW = re.compile(r'insufficient_quota|exceeded your current quota|billing_hard_limit|quota exceeded', re.I)
OPENAI_BAD = re.compile(r'invalid_api_key|incorrect api key', re.I)
BALANCE_HOURS, BALANCE_LEFT = 48, 40
# The Codex APIs launcher's DPAPI call (same entropy): base64 in on stdin, base64 out.
_DPAPI = ("Add-Type -AssemblyName System.Security; $b=[Convert]::FromBase64String([Console]::In.ReadToEnd()); "
          "$e=[Text.Encoding]::UTF8.GetBytes('Codex-Agents-API-v1'); "
          "$r=[Security.Cryptography.ProtectedData]::Unprotect($b,$e,"
          "[Security.Cryptography.DataProtectionScope]::CurrentUser); [Console]::Out.Write([Convert]::ToBase64String($r))")
_OPENAI = []


CREDIT_CFG = os.path.join(os.path.expanduser('~'), '.claude', 'ace', 'credit.json')


def openai_vault():
    """Local setting only: ACE_OPENAI_VAULT or "openai_vault" in ~/.claude/ace/credit.json. None (Codex stays on
    its subscription) when neither is set."""
    path = os.environ.get('ACE_OPENAI_VAULT')
    for cfg_path, field in ((CREDIT_CFG, 'openai_vault'),):
        if path:
            break
        try:
            with open(cfg_path, encoding='utf-8') as f:
                cfg = json.load(f)
            path = cfg.get(field) if isinstance(cfg, dict) else None
        except (OSError, ValueError):
            path = None
    return path if isinstance(path, str) and os.path.isfile(path) else None


def openai_key():
    """The launcher's OpenAI API key, decrypted once per dispatch process; None when unavailable. Never printed."""
    if not _OPENAI:
        key = None
        vault = openai_vault() if os.environ.get('ACE_CREDIT', '').strip().lower() != 'off' else None
        if vault and os.name == 'nt':
            try:
                import base64
                with open(vault, 'rb') as f:
                    blob = base64.b64encode(f.read()).decode('ascii')
                ps = os.path.join(os.environ.get('SystemRoot', r'C:\Windows'), 'System32', 'WindowsPowerShell',
                                  'v1.0', 'powershell.exe')
                r = subprocess.run([ps, '-NoLogo', '-NoProfile', '-NonInteractive', '-Command', _DPAPI], input=blob,
                                   capture_output=True, text=True, timeout=30)
                if r.returncode == 0 and r.stdout.strip():
                    key = (json.loads(base64.b64decode(r.stdout.strip())).get('apiKey') or '').strip() or None
            except Exception:
                key = None
        _OPENAI.append(key)
    return _OPENAI[0]


def openai_state():
    try:
        with open(OPENAI_STATE, encoding='utf-8') as f:
            st = json.load(f)
    except (OSError, ValueError):
        return {}
    if not isinstance(st, dict) or not isinstance(st.get('exhausted_at', 0), (int, float)):
        return {}
    return st


def openai_save(st):
    try:
        os.makedirs(os.path.dirname(OPENAI_STATE), exist_ok=True)
        with open(OPENAI_STATE, 'w', encoding='utf-8') as f:
            json.dump(st, f)
    except OSError:
        pass


def codex_balance_prefers_sub():
    """True when the Codex subscription's weekly headroom would expire unused soon."""
    try:
        u = U.codex_usage()
        if u.get('status') != 'ok' or u.get('reached'):
            return False
        as_of = time.mktime(time.strptime(u['as_of'], '%Y-%m-%d %H:%M')) if u.get('as_of') else 0
        if time.time() - as_of > 6 * 3600:  # stale sample: the current headroom is unknown
            return False
        if any(w.get('window') != 'weekly' and w.get('used_percent', 0) >= 90 for w in u.get('windows') or []):
            return False  # the short window is nearly used up: the subscription cannot take the piece now
        for w in u.get('windows') or []:
            if w.get('window') != 'weekly' or not w.get('resets'):
                continue
            left_h = (time.mktime(time.strptime(w['resets'], '%Y-%m-%d %H:%M')) - time.time()) / 3600
            if 0 < left_h <= BALANCE_HOURS and 100 - w['used_percent'] > BALANCE_LEFT and not u.get('reached'):
                return True
    except Exception:
        pass
    return False


def billing_of(piece):
    """'credit', 'sub' or 'credit-unavailable' for a piece. Only Claude pieces can use the API credit."""
    want = str(piece.get('billing') or 'auto').lower()
    if want == 'sub' or piece.get('host') == 'agy':
        return 'credit-unavailable' if want == 'credit' else 'sub'
    if want == 'auto' and str(piece.get('via') or 'cli').lower() == 'orca':
        return 'sub'  # Orca workers run on the signed-in account
    if piece.get('host') == 'codex' and piece.get('skills') and want == 'auto':
        return 'sub'  # host-only skills use the subscription's built-in tools (imagegen's image_gen)
    if piece.get('host') == 'codex':
        st = openai_state()
        ok = bool(openai_key()) and not (st.get('exhausted_at') and time.time() - st['exhausted_at'] < 24 * 3600)
        if want == 'credit':
            return 'credit' if ok else 'credit-unavailable'
        return 'credit' if ok and not codex_balance_prefers_sub() else 'sub'
    if piece.get('host') != 'claude':
        return 'sub'
    c = credit()
    key = c.get_key() if c else None
    ok = bool(key) and c.route(key, c.load_state(), 'unchecked') == 'credit'
    if ok:
        return 'credit'
    return 'credit-unavailable' if want == 'credit' else 'sub'


SECRET_RE = re.compile(r'sk-(?:proj-|ant-|svcacct-|admin-)?[A-Za-z0-9_-]{20,}')
CHILD_DROP = ('CODEX_API_KEY', 'OPENAI_API_KEY', 'ANTHROPIC_API_KEY',  # API routing of a credit run is set per piece
              'ANTHROPIC_CREDIT_KEY')


def redact(text):
    """Remove the known keys and anything shaped like an API key before it is written anywhere."""
    if not text:
        return text
    known = [k for k in (_OPENAI[0] if _OPENAI else None,) if k]
    c = _CREDIT[0] if _CREDIT else None
    try:
        if c and c.get_key():
            known.append(c.get_key())
    except Exception:
        pass
    for k in known:
        text = text.replace(k, '[REDACTED]')
    return SECRET_RE.sub('[REDACTED]', text)


def child_env(host, base=None):
    """A worker's environment: no inherited keys or API routing, marked with its host (whoami) and as a dispatch
    child, so a worker never re-dispatches or mistakes itself for the orchestrator."""
    env = dict(base if base is not None else os.environ)
    c = _CREDIT[0] if _CREDIT else credit()
    for k in set(CHILD_DROP) | set(getattr(c, 'KEY_VARS', ())):
        env.pop(k, None)
    env['ACE_DISPATCH_SELF'] = host
    env['ACE_DISPATCH_CHILD'] = '1'
    return env


def claude_credit_exhausted():
    """True when the Claude API credit key exists and is already marked exhausted before calling the API."""
    c = credit()
    if not c:
        return False
    key = c.get_key()
    return bool(key) and c.route(key, c.load_state(), 'unchecked') == 'subscription (credit exhausted)'


def _is_pre_exhausted(r):
    """True when a piece ran on subscription because credit/API was already marked exhausted before any call."""
    if r.get('billing') == 'credit':
        return False
    if r.get('credit_attempted') is True:
        return False
    spent = r.get('credit_attempt_usd')
    if isinstance(spent, (int, float)) and spent > 0:
        return False
    fb = str(r.get('fallback') or '')
    if r.get('credit_attempted') is False and fb:
        return True
    return fb in ('credit marked exhausted', 'API marked exhausted')


def _has_api_tokens(r):
    t = r.get('tokens') or {}
    return bool(t.get('total') or t.get('input') or t.get('output'))


def billing_text(r):
    if r.get('billing') == 'credit' and r.get('host') == 'codex':
        return 'OpenAI API' if _has_api_tokens(r) else '과금 미확인'
    if r.get('billing') == 'credit':
        cost = r.get('cost_usd')
        if isinstance(cost, (int, float)):
            return '크레딧 $%.2f' % cost
        return '크레딧 (금액 미상)' if _has_api_tokens(r) else '과금 미확인'
    if _is_pre_exhausted(r):
        return '구독(API 소진)' if r.get('host') == 'codex' else '구독(크레딧 소진)'
    spent = r.get('credit_attempt_usd')
    note = r.get('fallback') or ''
    if r.get('host') == 'codex' and r.get('fallback'):
        note += ', API 시도(과금 미확인)'
    elif isinstance(spent, (int, float)) and spent:
        note += '%s크레딧 시도 $%.2f' % (', ' if note else '', spent)
    elif r.get('fallback'):
        note += ', 과금 미확인'
    return '구독' + (' (%s)' % note if note else '')


def billing_footer(results):
    """Trailing `처리:` line grounded on billing evidence (cost_usd or recorded API usage), never route alone.
    Returns '' when all pieces ran purely on subscriptions with no API/credit attempt or exhaustion fallback."""
    credit_sum = 0.0
    has_credit_cost = False
    has_openai_usage = False
    has_sub_exhausted = False
    has_codex_sub_exhausted = False
    has_unknown = False
    for r in results:
        if r.get('billing') == 'credit':
            if r.get('host') == 'codex':
                if _has_api_tokens(r):
                    has_openai_usage = True
                else:
                    has_unknown = True
            else:
                cost = r.get('cost_usd')
                if isinstance(cost, (int, float)):
                    credit_sum += float(cost)
                    has_credit_cost = True
                else:
                    has_unknown = True
        else:
            if _is_pre_exhausted(r):
                if r.get('host') == 'codex':
                    has_codex_sub_exhausted = True
                else:
                    has_sub_exhausted = True
                continue
            spent = r.get('credit_attempt_usd')
            if isinstance(spent, (int, float)) and spent > 0:
                credit_sum += float(spent)
                has_credit_cost = True
            elif r.get('fallback'):
                has_unknown = True
    parts = []
    if has_credit_cost:
        parts.append('크레딧 $%.2f' % credit_sum)
    if has_openai_usage:
        parts.append('OpenAI API')
    if has_sub_exhausted:
        parts.append('구독(크레딧 소진)')
    if has_codex_sub_exhausted:
        parts.append('구독(API 소진)')
    if has_unknown:
        parts.append('과금 미확인')
    return ('처리: ' + ', '.join(parts)) if parts else ''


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


def exclude_out(out):
    """Exclude a run's --out folder and its .log sibling from snapshots."""
    if not out:
        return
    abs_out = os.path.abspath(out)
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
        dns[:] = [d for d in dns if d not in SKIP_DIRS
                  and os.path.normcase(os.path.abspath(os.path.join(dp, d))) not in skip]
        for fn in fns:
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
    changed, patch = [], []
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


# ---------------------------------------------------------------- hosts

ACE_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(HERE)))  # the plugin folder this script runs from
BASE_CODEX = os.path.join(os.path.dirname(HERE), 'base', 'codex.md')
BASE_CLAUDE_APPEND = os.path.join(os.path.dirname(HERE), 'base', 'claude-append.md')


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
        base = ['-c', "model_instructions_file='%s'" % BASE_CODEX.replace('\\', '/')]
        sandbox = 'read-only' if ro else 'workspace-write'
        if again:  # `exec resume` has no -s/-C: sandbox by config, folder by the process cwd
            cmd = [U.find_codex(), 'exec', 'resume', '--json', '--skip-git-repo-check',
                   '-c', 'sandbox_mode="%s"' % sandbox] + base
        else:
            cmd = [U.find_codex(), 'exec', '--json', '--skip-git-repo-check', '-s', sandbox, '-C', d] + base
        if model:
            cmd += ['-m', model]
        if effort:
            cmd += ['-c', 'model_reasoning_effort="%s"' % effort]
        if not db:
            cmd += ['-c', 'mcp_servers={}']
        env = child_env('codex')
        if piece.get('_billing') == 'credit':
            env['CODEX_API_KEY'] = openai_key()  # this run only; the ChatGPT login stays untouched
        return cmd + ([again] if again else []) + ['-'], prompt, env
    if host == 'claude':
        # Claude keeps its default system prompt; only the rules a worker would otherwise miss are appended.
        with open(BASE_CLAUDE_APPEND, encoding='utf-8') as f:
            append = f.read().strip()
        cmd = [U.find_claude(), '-p', '--output-format', 'stream-json', '--verbose',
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
        if piece.get('_billing') == 'credit':
            c = credit()
            env = child_env('claude', c.clean_env(None))
            env['ANTHROPIC_API_KEY'] = c.get_key()  # billed to the key; CREDIT_FIRST_CHILD keeps it local
            return cmd, prompt, env
        return cmd, prompt, child_env('claude', U.claude_env())  # the signed-in subscription, no inherited key
    if host == 'agy':
        raise ValueError('Antigravity runs only via Orca ("via": "orca"), never headless agy -p')
    raise ValueError('unknown host ' + host)


def session_id(host, stdout):
    """The worker's own session id: Codex thread.started, Claude system/init, Antigravity conversation_id."""
    key = {'codex': 'thread_id', 'claude': 'session_id', 'agy': 'conversation_id'}[host]
    for line in stdout.splitlines():
        try:
            d = json.loads(line)
        except ValueError:
            continue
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
    for line in stdout.splitlines():
        try:
            d = json.loads(line)
        except ValueError:
            continue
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
    prompt = piece.get('prompt') or open(piece['prompt_file'], encoding='utf-8-sig').read()
    prompt = framing(piece) + prompt
    if piece.get('via') == 'orca':
        return prepare_orca(piece, pdir, prompt)
    with open(os.path.join(pdir, 'prompt.md'), 'w', encoding='utf-8') as f:
        f.write(prompt)
    if piece.get('_billing') == 'credit' and str(piece.get('billing') or 'auto').lower() == 'auto' \
            and billing_of(piece) != 'credit':
        reason = 'API 소진' if piece['host'] == 'codex' else '크레딧 소진'
        if piece.get('_self') and not piece.get('_allow_self'):
            return finish(piece, pdir, prompt, [], '', '', '', {}, None,
                          '%s: skipped subscription run on orchestrator host — handle here or set "allow_self": true' % reason,
                          1, False, 0, None)
        piece['_billing'], piece['_fallback'], piece['_credit_attempted'] = 'sub', reason, False
    cmd, stdin_text, env = build(piece, prompt)
    before = snapshot(piece['dir'])
    timeout = int(piece.get('timeout') or 1800)
    t0 = time.time()
    # The worker's whole process tree (its MCP servers too) is killed when the piece ends or times out.
    stdout, stderr, rc, timed_out = U.run_tree(
        cmd, stdin_text, timeout=timeout + 60 + (U.AGY_START if piece['host'] == 'agy' else 0),
        cwd=piece['dir'], env=env)
    stdout, stderr = stdout or '', stderr or ''
    dur = round(time.time() - t0, 1)
    after = snapshot(piece['dir'])
    final, tokens, model_used, err = parse(piece['host'], stdout)
    sid = session_id(piece['host'], stdout)
    if piece.get('_billing') == 'credit':
        piece['_credit_attempted'] = True
        fallback = credit_outcome(piece, err or ('exit %s' % rc if rc else ''), stderr, '', tokens, sid, dur, t0)
        others = piece.get('_others') or []
        own = lambda snap: {k: v for k, v in snap.items() if not in_scope(k, others)}  # noqa: E731
        if fallback and own(before) == own(after):  # this worker changed nothing: re-run on the subscription
            piece['_credit_spent'] = (piece.get('_credit_spent') or 0) + (tokens.get('api_equiv_usd') or 0)
            if piece.get('_self') and not piece.get('_allow_self'):
                err = '%s: skipped subscription retry on orchestrator host — handle here or set "allow_self": true' % fallback
                piece['_fallback'] = fallback
            else:
                piece['_billing'], piece['_fallback'] = 'sub', fallback
                return run_piece(piece, out_dir)
    return finish(piece, pdir, prompt, compare(before, after), stdout, stderr, final, tokens, model_used, err, rc,
                  timed_out, dur, sid)


def credit_outcome(piece, err, stderr, final, tokens, sid, dur, t0):
    """Book a credit run in the credit ledger and state. Returns the fallback reason for an "auto" piece
    whose credit run failed on the credit itself (exhausted, key rejected), else None."""
    blob = ' '.join((err or '', stderr or '', final or ''))
    auto = str(piece.get('billing') or 'auto').lower() == 'auto'
    if piece['host'] == 'codex':
        st = openai_state()
        if not err:
            if st.get('exhausted_at') and st['exhausted_at'] < t0:
                st.pop('exhausted_at')
                openai_save(st)
            return None
        if OPENAI_LOW.search(blob):
            st['exhausted_at'] = time.time()
            openai_save(st)
            return 'API 잔액 부족' if auto else None
        return 'API 키 거부' if OPENAI_BAD.search(blob) and auto else None
    c = credit()
    try:
        c.ledger_add({'mode': 'credit', 'is_error': bool(err), 'cost_usd': tokens.get('api_equiv_usd'),
                      'usage': {'input_tokens': tokens.get('input'), 'output_tokens': tokens.get('output'),
                                'cache_read_input_tokens': tokens.get('cache_read')},
                      'session_id': sid, 'seconds': dur}, piece['dir'])
    except Exception:
        pass
    try:
        st = c.load_state()
        if not err:
            # a run that started before another piece marked the credit exhausted does not clear that mark
            if st.get('exhausted_at') and st['exhausted_at'] < t0:
                st.pop('exhausted_at')
                c.save_state(st)
            return None
        if c.CREDIT_LOW.search(blob):
            st['exhausted_at'] = time.time()
            c.save_state(st)
    except Exception:
        pass
    reason = None
    if c.CREDIT_LOW.search(blob):
        reason = '크레딧 소진'
    elif c.AUTH_BAD.search(blob):
        reason = '키 거부'
    return reason if reason and (piece.get('billing') or 'auto').lower() == 'auto' else None


def finish(piece, pdir, prompt, changed, stdout, stderr, final, tokens, model_used, err, rc, timed_out, dur, sid,
           note=''):
    """Scope check, files, result.json and the ledger line for a finished piece (headless or Orca)."""
    scope = piece.get('files') or []
    # Pieces running at the same time in the same dir: their files are theirs, not this piece's violation.
    # Read-only Orca pieces have no sandbox enforcement and run on a clean baseline, so never filter changes via _others.
    others = [] if (piece.get('read_only') and piece.get('via') == 'orca') else (piece.get('_others') or [])
    mine = [c for c in changed if piece.get('read_only') and not in_scope(c['file'], others)
            or not piece.get('read_only') and (in_scope(c['file'], scope) or not in_scope(c['file'], others))]
    patch = note + ''.join(c.pop('patch') for c in mine)  # only this piece's files, not a concurrent piece's
    changed = [{k: v for k, v in c.items() if k != 'patch'} for c in mine]
    outside = [c['file'] for c in changed if piece.get('read_only') or not in_scope(c['file'], scope)]
    stdout, stderr, final, err, prompt = (redact(x) for x in (stdout, stderr, final, err, prompt))
    for name, text in (('raw.jsonl', stdout), ('stderr.txt', stderr), ('final.md', final), ('diff.patch', patch)):
        with open(os.path.join(pdir, name), 'w', encoding='utf-8') as f:
            f.write(text or '')
    status = 'timeout' if timed_out else 'error' if (err or rc) else 'scope-violation' if outside else 'done'
    billing = piece.get('_billing') or 'sub'
    res = {'id': piece['id'], 'task': piece.get('_task'), 'host': piece['host'], 'tier': piece.get('tier'),
           'model': model_used or piece.get('model') or default_model(piece['host']),
           'effort': piece.get('effort') or default_effort(piece['host'], piece.get('model')), 'dir': piece['dir'], 'files': scope,
           'read_only': bool(piece.get('read_only')), 'status': status, 'returncode': rc, 'timed_out': timed_out,
           'error': err or (stderr.strip()[-300:] if rc else ''), 'duration_s': dur, 'tokens': tokens,
           'billing': billing, 'cost_usd': (tokens or {}).get('api_equiv_usd') if billing == 'credit' else None,
           'fallback': piece.get('_fallback'), 'via': piece.get('via') or 'cli',
           'credit_attempted': piece.get('_credit_attempted'),
           'credit_attempt_usd': piece.get('_credit_spent') if billing != 'credit' else None,
           'changed': changed, 'outside_scope': outside, 'out': pdir, 'review': 'pending',
           'session_id': sid, 'resume': piece.get('_resume') or resume_cmd(piece['host'], sid, piece['dir']),
           'prompt': prompt, 'final': final, 'at': time.strftime('%Y-%m-%d %H:%M:%S'),
           'kind': piece.get('kind'), 'followup': bool(piece.get('resume'))}
    with open(os.path.join(pdir, 'result.json'), 'w', encoding='utf-8') as f:
        json.dump(res, f, ensure_ascii=False, indent=1)
    ledger(res)
    return res


# ---------------------------------------------------------------- Orca transport

def orca_exe():
    env_cmd = os.environ.get('ORCA_CLI_COMMAND')
    if env_cmd:
        return env_cmd
    if os.name == 'nt':
        import shutil
        exe = shutil.which('orca.exe')
        if exe:
            return exe
    return 'orca'


def orca_launch_argv(piece, prompt_text):
    """Exact argv list for `orca agent launch` (passed via subprocess directly without shell re-parsing)."""
    cmd = [orca_exe(), 'agent', 'launch', '--environment', 'local', '--worktree', 'current',
           '--agent', 'antigravity', '--surface', 'chat']
    if piece.get('model'):
        cmd += ['--model', piece['model']]
        if piece.get('effort'):
            cmd += ['--effort', piece['effort']]
    cmd += ['--prompt', prompt_text, '--json']
    return cmd


def orca_command(piece, spec, out_dir=None):
    if piece['host'] == 'agy':
        out = os.path.normpath(out_dir or os.path.dirname(os.path.dirname(spec)))
        return shell_line([sys.executable, '-B', os.path.abspath(__file__), 'orca-launch', out, piece['id']])
    cmd = [orca_exe(), 'orchestration', 'worker-start', '--environment', 'local', '--worktree', 'current',
           '--agent', piece['host'], '--spec-file', os.path.normpath(spec),
           '--task-title', '%s: %s' % (piece.get('_task') or 'dispatch', piece['id'])]
    if piece.get('model'):
        cmd += ['--model', piece['model']]
        if piece.get('effort'):
            cmd += ['--effort', piece['effort']]
    return shell_line(cmd)


def check_orca_launch(data):
    """Verify `orca agent launch --json` opened a structured chat and delivered the prompt.
    Returns (ok, session_handle, error_message)."""
    if not isinstance(data, dict):
        return False, None, 'orca agent launch returned non-object JSON'
    if data.get('ok') is False:
        return False, None, 'orca agent launch failed: %s' % (data.get('error') or data.get('message') or 'ok=false')
    res = data.get('result') if isinstance(data.get('result'), dict) else data
    launch = res.get('launch') if isinstance(res.get('launch'), dict) else res
    outcome = launch.get('outcome') if isinstance(launch.get('outcome'), dict) else {}
    kind = outcome.get('kind')
    handle = outcome.get('handle') or launch.get('orcaSessionId') or res.get('orcaSessionId')
    receipt = launch.get('receipt') if isinstance(launch.get('receipt'), dict) else {}
    detail = receipt.get('detail') or ''
    if kind != 'structured':
        return False, handle, 'expected outcome.kind="structured" (chat), got %r%s' % (
            kind, (' (%s)' % detail) if detail else '')
    prompt_info = launch.get('prompt') if isinstance(launch.get('prompt'), dict) else {}
    p_out = prompt_info.get('outcome')
    if p_out not in ('journaled', 'delivered'):
        return False, handle, 'prompt was not delivered to chat (prompt.outcome=%r)' % (p_out,)
    if not handle:
        return False, None, 'missing session handle in launch response'
    return True, str(handle), ''


def _norm_orca_sid(sid):
    """Normalize Orca session id by stripping an optional `orca_session_id:` prefix."""
    s = str(sid or '').strip()
    if s.startswith('orca_session_id:'):
        s = s[len('orca_session_id:'):].strip()
    return s


def _extract_orca_session_id(data):
    """Extract the session id from an `orca agent read/list --json` payload (never top-level RPC `id`)."""
    if not isinstance(data, dict):
        return None
    res = data.get('result') if isinstance(data.get('result'), dict) else data
    for obj in (res, data):
        if not isinstance(obj, dict):
            continue
        for k in ('orcaSessionId', 'sessionId', 'session_id', 'handle'):
            v = obj.get(k)
            if isinstance(v, str) and v.strip():
                return v.strip()
    return None


def _load_orca_launch_record(pdir, pend):
    """Load and cross-check the launch record written by `orca-launch` (`launch.json` / `pending.json`).
    Returns (record_dict_or_none, error_message_or_empty)."""
    launch_path = os.path.join(pdir, 'launch.json')
    file_rec = None
    if os.path.isfile(launch_path):
        try:
            with open(launch_path, encoding='utf-8-sig') as f:
                raw = json.load(f)
            if not isinstance(raw, dict):
                return None, 'launch.json is not a JSON object'
            file_rec = raw
        except (OSError, ValueError) as e:
            return None, 'cannot read launch.json (%s)' % e
    pend_rec = pend.get('launch') if isinstance(pend.get('launch'), dict) else None
    if file_rec is not None and pend_rec is not None:
        if bool(file_rec.get('ok')) != bool(pend_rec.get('ok')):
            return None, 'launch.json and pending.json disagree on launch ok status'
        fsid = _norm_orca_sid(file_rec.get('session_id'))
        psid = _norm_orca_sid(pend_rec.get('session_id'))
        if fsid and psid and fsid != psid:
            return None, 'launch.json (%s) and pending.json (%s) disagree on session_id' % (
                file_rec.get('session_id'), pend_rec.get('session_id'))
    return (file_rec if file_rec is not None else pend_rec), ''


def check_orca_cmdline_limit(argv, is_windows=None):
    """Verify `orca agent launch` argv fits within the Windows CreateProcess / cmd.exe command-line limit.
    `orca agent launch` only accepts `--prompt <text>` (no file/stdin flag), so oversized prompts must be
    refused cleanly instead of crashing with WinError 206. Returns an error message or None."""
    win = (os.name == 'nt') if is_windows is None else bool(is_windows)
    if not win or not argv:
        return None
    limit = CMD_BAT_LIMIT if os.path.splitext(str(argv[0]))[1].lower() in ('.cmd', '.bat') else WIN_CMDLINE_LIMIT
    cmdline_len = len(subprocess.list2cmdline(argv))
    if cmdline_len > limit:
        return (
            'orca agent launch command line is %d chars, exceeding the Windows limit (%d chars); '
            'orca agent launch only accepts --prompt <text> (no file/stdin option), so shorten the brief '
            'or put long details in a file and point the prompt to it' % (cmdline_len, limit)
        )
    return None


def check_orca_done(data, expected_session_id=None):
    """Verify an Orca agent session reached state='done' with a non-empty final assistant answer, and when
    `expected_session_id` is given, that the session JSON belongs to that exact session.
    Returns (ok, final_text, error_message)."""
    if not isinstance(data, dict):
        return False, '', 'invalid Orca session JSON'
    if data.get('ok') is False:
        return False, '', 'Orca read failed: %s' % (data.get('error') or 'ok=false')
    res = data.get('result') if isinstance(data.get('result'), dict) else data
    state = res.get('state') if isinstance(res, dict) else None
    if not state:
        state = data.get('state')
    if state != 'done':
        return False, '', 'Orca session has not reached done (state=%r; missing means unknown, never done)' % (state,)
    if expected_session_id:
        actual_sid = _extract_orca_session_id(data)
        if not actual_sid:
            return False, '', 'Orca session JSON is missing session id (expected %r)' % (expected_session_id,)
        if _norm_orca_sid(actual_sid) != _norm_orca_sid(expected_session_id):
            return False, '', 'Orca session id mismatch: session JSON has %r, expected %r' % (
                actual_sid, expected_session_id)
    final = ''
    for key in ('lastAssistantMessage', 'final', 'reply'):
        v = res.get(key)
        if isinstance(v, str) and v.strip():
            final = v
            break
    if not final:
        entries = res.get('entries') or res.get('messages') or []
        if isinstance(entries, list):
            for item in reversed(entries):
                if not isinstance(item, dict):
                    continue
                role = str(item.get('role') or item.get('sender') or item.get('kind') or '').lower()
                if role in ('assistant', 'agent', 'model', 'reply'):
                    txt = item.get('text') or item.get('content') or item.get('body') or ''
                    if isinstance(txt, str) and txt.strip():
                        final = txt
                        break
    if not final.strip():
        return False, '', 'Orca session reached done but has no non-empty final answer'
    return True, final, ''


def cmd_orca_launch(a):
    """Launch a pending Antigravity Orca chat piece via subprocess argv (no shell re-parsing) and verify launch.
    Reuses an existing successful launch record unless `--again` is passed."""
    pdir = os.path.join(a.out, a.id)
    pend_path = os.path.join(pdir, 'pending.json')
    spec_path = os.path.join(pdir, 'prompt.md')
    with open(pend_path, encoding='utf-8-sig') as f:
        pend = json.load(f)
    with open(spec_path, encoding='utf-8-sig') as f:
        prompt_text = f.read()
    piece = pend['piece']
    if piece.get('host') != 'agy':
        print('%s: orca-launch is only for Antigravity (host="agy") pieces' % a.id)
        return 2
    existing, lerr = _load_orca_launch_record(pdir, pend)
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
        err = 'failed to run orca agent launch: %s' % e
        launch_info = {'ok': False, 'session_id': None, 'error': err, 'returncode': None, 'stdout': '', 'stderr': ''}
        with open(os.path.join(pdir, 'launch.json'), 'w', encoding='utf-8') as f:
            json.dump(launch_info, f, ensure_ascii=False, indent=1)
        pend['launch'] = {'ok': False, 'session_id': None, 'error': err}
        with open(pend_path, 'w', encoding='utf-8') as f:
            json.dump(pend, f, ensure_ascii=False, indent=1)
        print('%s: launch failed: %s' % (a.id, err))
        return 1
    raw_out = (proc.stdout or '').strip()
    data = None
    if raw_out:
        try:
            data = json.loads(raw_out)
        except ValueError:
            for line in reversed(raw_out.splitlines()):
                try:
                    data = json.loads(line)
                    break
                except ValueError:
                    continue
    if proc.returncode != 0:
        ok, handle, err = False, None, 'orca exited %d: %s' % (
            proc.returncode, (proc.stderr or raw_out or '').strip()[-300:])
    elif data is None:
        ok, handle, err = False, None, 'orca agent launch did not return valid JSON'
    else:
        ok, handle, err = check_orca_launch(data)
    launch_info = {'ok': ok, 'session_id': handle, 'error': err, 'returncode': proc.returncode,
                   'stdout': raw_out, 'stderr': (proc.stderr or '').strip()}
    with open(os.path.join(pdir, 'launch.json'), 'w', encoding='utf-8') as f:
        json.dump(launch_info, f, ensure_ascii=False, indent=1)
    pend['launch'] = {'ok': ok, 'session_id': handle, 'error': err}
    with open(pend_path, 'w', encoding='utf-8') as f:
        json.dump(pend, f, ensure_ascii=False, indent=1)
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
    """Brief + before-snapshot for a piece an Orca worker runs. Codex's ACE base instructions cannot be set through
    Orca, so they lead the brief. Hashes of every file and copies of the in-scope files are kept for `collect`."""
    if piece['host'] == 'codex':
        with open(BASE_CODEX, encoding='utf-8') as f:
            prompt = '## Worker rules (ACE)\n\n' + f.read().strip() + '\n\n' + prompt
    if piece['host'] == 'agy':
        prompt += ('\n\nWhen you are done, report in your final reply: what you changed (or checked) and why, '
                   'the files, and how you verified it.\n')
    else:
        prompt += ('\n\nWhen you are done, report with worker_done: what you changed and why, the files, '
                   'and how you verified it.\n')
    spec = os.path.join(pdir, 'prompt.md')
    with open(spec, 'w', encoding='utf-8') as f:
        f.write(prompt)
    snap = snapshot(piece['dir'])
    bdir = os.path.join(pdir, 'before')
    for rel, (h, data) in snap.items():
        if data is not None and in_scope(rel, piece.get('files') or []):
            dst = os.path.join(bdir, rel)
            os.makedirs(os.path.dirname(dst), exist_ok=True)
            with open(dst, 'wb') as f:
                f.write(data)
    keep = {k: v for k, v in piece.items() if k != '_ctx'}
    with open(os.path.join(pdir, 'pending.json'), 'w', encoding='utf-8') as f:
        json.dump({'piece': keep, 'hashes': {r: v[0] for r, v in snap.items()}, 'started': time.time()},
                  f, ensure_ascii=False, indent=1)
    command = orca_command(piece, spec, os.path.dirname(pdir))
    res = {'id': piece['id'], 'task': piece.get('_task'), 'host': piece['host'], 'tier': piece.get('tier'),
           'model': piece.get('model'),
           'effort': piece.get('effort'), 'dir': piece['dir'], 'files': piece.get('files') or [],
           'read_only': bool(piece.get('read_only')), 'status': 'orca-pending', 'returncode': None, 'timed_out': False, 'error': '',
           'duration_s': 0, 'tokens': {}, 'billing': 'sub', 'cost_usd': None, 'fallback': None, 'via': 'orca',
           'changed': [], 'outside_scope': [], 'out': pdir, 'review': 'pending', 'session_id': None,
           'resume': '', 'prompt': prompt, 'final': '', 'orca': command, 'at': time.strftime('%Y-%m-%d %H:%M:%S')}
    with open(os.path.join(pdir, 'result.json'), 'w', encoding='utf-8') as f:
        json.dump(res, f, ensure_ascii=False, indent=1)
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
    """After an Orca worker's completion: verify launch record + matching done session, diff, scope check, log."""
    pdir = os.path.join(a.out, a.id)
    with open(os.path.join(pdir, 'pending.json'), encoding='utf-8-sig') as f:
        pend = json.load(f)
    with open(os.path.join(pdir, 'result.json'), encoding='utf-8-sig') as f:
        prev = json.load(f)
    if prev.get('status') != 'orca-pending' and not a.again:
        print('%s was already collected (%s); pass --again to collect it once more' % (a.id, prev.get('status')))
        return 2
    piece = pend['piece']
    launch_info, lerr = _load_orca_launch_record(pdir, pend)
    if not a.failed:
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
        if a.dispatch and _norm_orca_sid(a.dispatch) != _norm_orca_sid(launch_sid):
            print('%s: refusing collect: --dispatch %r does not match recorded launch session %r'
                  % (a.id, a.dispatch, launch_sid))
            return 2
        sid = launch_sid
        session_json = getattr(a, 'session_json', None)
        verify_orca = getattr(a, 'verify_orca', False)
        if session_json:
            try:
                with open(session_json, encoding='utf-8-sig', errors='replace') as f:
                    sdata = json.load(f)
            except (OSError, ValueError) as e:
                print('%s: refusing collect: cannot read session JSON %s (%s)' % (a.id, session_json, e))
                return 2
            ok, _, serr = check_orca_done(sdata, expected_session_id=launch_sid)
            if not ok:
                print('%s: refusing collect: %s' % (a.id, serr))
                return 2
        elif verify_orca:
            try:
                proc = subprocess.run([orca_exe(), 'agent', 'read', sid, '--json'], capture_output=True, text=True,
                                      encoding='utf-8', errors='replace')
            except OSError as e:
                print('%s: refusing collect: failed to run orca agent read (%s)' % (a.id, e))
                return 2
            if proc.returncode != 0:
                print('%s: refusing collect: orca agent read failed (exit %d): %s' % (
                    a.id, proc.returncode, (proc.stderr or proc.stdout or '').strip()[-300:]))
                return 2
            try:
                sdata = json.loads((proc.stdout or '').lstrip('\ufeff').strip())
            except ValueError:
                print('%s: refusing collect: orca agent read did not return valid JSON' % a.id)
                return 2
            ok, _, serr = check_orca_done(sdata, expected_session_id=launch_sid)
            if not ok:
                print('%s: refusing collect: %s' % (a.id, serr))
                return 2
        else:
            print('%s: refusing collect: missing done-state verification; pass --session-json <read.json> or --verify-orca'
                  % a.id)
            return 2
    else:
        sid = a.dispatch or (launch_info.get('session_id') if launch_info else None)
    final = ''
    if a.final_file:
        with open(a.final_file, encoding='utf-8-sig', errors='replace') as f:
            final = f.read()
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
    with open(os.path.join(pdir, 'prompt.md'), encoding='utf-8') as f:
        prompt = f.read()
    err = 'worker reported failure: %s' % a.failed if a.failed else ''
    res = finish(piece, pdir, prompt, changed, '', '', final, {}, piece.get('model'), err, 1 if err else 0, False,
                 round(time.time() - pend['started'], 1), sid or None, note)
    path = os.path.join(a.out, 'results.json')
    with open(path, encoding='utf-8') as f:
        results = json.load(f)
    results = [res if r['id'] == a.id else r for r in results]
    with open(path, 'w', encoding='utf-8') as f:
        json.dump(results, f, ensure_ascii=False, indent=1)
    task = results[0].get('task') if results else None
    with open(os.path.join(a.out, 'summary.md'), 'w', encoding='utf-8') as f:
        f.write(summary(task, results, whoami()))
    extra = ', outside scope: ' + ', '.join(res['outside_scope']) if res['outside_scope'] else ''
    print('%s: %s, %d files changed%s → %s' % (a.id, res['status'], len(res['changed']), extra,
                                               write_log(a.out, task, results, whoami())))
    return 0 if res['status'] == 'done' else 1


def default_model(host):
    return U.codex_usage().get('model') if host == 'codex' else None


def default_effort(host, model=None):
    if host == 'agy' and model and model.rsplit('-', 1)[-1] in ('low', 'medium', 'high', 'xhigh', 'max'):
        return model.rsplit('-', 1)[-1]  # Antigravity model ids carry the effort (gemini-3.8-flash-low)
    return U.codex_usage().get('effort') if host == 'codex' else None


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
        with open(agents, encoding='utf-8', errors='replace') as f:
            ctx['agents_md'] = f.read()[:STATE_MAX]  # inlined: never open ~/.codex itself to a worker
    st = os.path.join(home, '.claude', 'ace', 'state', state_key(cwd) + '.md')
    if os.path.isfile(st):
        with open(st, encoding='utf-8', errors='replace') as f:
            text = f.read()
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
    try:
        os.makedirs(os.path.dirname(LEDGER), exist_ok=True)
        row = {k: res[k] for k in ('at', 'task', 'id', 'host', 'model', 'effort', 'status', 'duration_s', 'tokens',
                                   'session_id', 'resume',
                                   'dir', 'files', 'out')}
        row.update({k: res.get(k) for k in ('tier', 'billing', 'cost_usd', 'fallback', 'via', 'kind', 'read_only',
                                            'followup')})
        row['changed'] = len(res['changed'])
        with open(LEDGER, 'a', encoding='utf-8') as f:
            f.write(json.dumps(row, ensure_ascii=False) + '\n')
    except OSError:
        pass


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
    """Move `billing: auto` pieces off a host that cannot take them now, instead of failing at run time.

    A piece moves when its host has a window at or above FULL_PERCENT (any tier when a window is full,
    tiers 1-2 also when the host's usage is unknown), or when it is a Claude piece on a Claude
    orchestrator without `allow_self` while the API credit is exhausted. The target is the other host
    with the most headroom that is not full; the model is re-resolved from the tier. `"host_fixed": true`
    keeps a piece where it is. Returns ROUTING lines.
    """
    pieces = [p for p in plan.get('pieces') or [] if p.get('host') in HOSTS
              and str(p.get('billing') or 'auto').lower() == 'auto' and not p.get('host_fixed')]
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
        elif h == 'claude' and me == 'claude' and not plan.get('allow_self') and claude_credit_exhausted():
            reason = 'Claude 크레딧 소진, 오케스트레이터와 같은 구독'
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


def validate(plan, me, warnings=None):
    problems = []
    warns = []
    sk_cache = None  # read once per plan, live; a "_skills" key in the plan file is ignored
    tier_table = load_tier_models()
    tier_doc = MT.read_json(MT.tiers_path())
    model_lists = {}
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
            warns.append(t_warn)
            p.setdefault('_warnings', []).append(t_warn)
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
                    warns.append(w)
                    p.setdefault('_warnings', []).append(w)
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
                        warns.append(w)
                        p.setdefault('_warnings', []).append(w)
                if p['model'] not in listed:
                    problems.append('%s: model "%s" is not listed by %s (check ~/.claude/ace/models.json or host models)'
                                    % (p['id'], p['model'], h))
        bill = p.get('_billing') or billing_of(p)
        if str(p.get('billing') or 'auto').lower() not in ('auto', 'credit', 'sub'):
            problems.append('%s: billing must be auto, credit or sub' % p['id'])
        if bill == 'credit-unavailable':
            problems.append('%s: billing "credit" is not possible here (only Claude pieces, with a registered key '
                            'and credit not marked exhausted: credit_run.py status); use "auto" or "sub"' % p['id'])
        if h == me and not plan.get('allow_self') and bill != 'credit':
            problems.append('%s: %s is the orchestrator itself; do it here, set "allow_self": true, or bill it '
                            'to the API credit' % (p['id'], h))
        if p.get('skills'):
            if sk_cache is None:
                sk_cache = host_skills()
            sk = sk_cache
            for name in p['skills'] if isinstance(p['skills'], list) else [p['skills']]:
                if not has_skill(sk, h, str(name)):
                    problems.append('%s: %s does not have the skill "%s" (dispatch.py skills)' % (p['id'], h, name))
        default_via = 'orca' if h == 'agy' else 'cli'
        via = str(p.get('via') or default_via).lower()
        if via not in ('cli', 'orca'):
            problems.append('%s: via must be cli or orca' % p['id'])
        if h == 'agy' and via != 'orca':
            problems.append('%s: Antigravity runs only via Orca ("via": "orca"); headless agy -p is not allowed' % p['id'])
        if via == 'orca':
            if h not in ('claude', 'codex', 'agy'):
                problems.append('%s: via orca takes codex, claude, or agy pieces' % p['id'])
            if p.get('read_only') and h != 'agy':
                problems.append('%s: Orca cannot enforce read-only for %s; run read-only pieces via cli' % (p['id'], h))
            if bill == 'credit':
                problems.append('%s: Orca workers sign in with an account, not the API key; bill it "sub" or run '
                                'it via cli' % p['id'])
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
            exe = {'claude': U.find_claude, 'codex': U.find_codex}[h]()
            if not exe:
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
        h = p.get('host')
        default_via = 'orca' if h == 'agy' else 'cli'
        via = str(p.get('via') or default_via).lower()
        if via == 'orca' and p.get('read_only') and p.get('dir'):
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


def summary(task, results, me):
    head = ['# dispatch: %s' % (task or ''), '', '오케스트레이터: %s' % me, '',
            '| 조각 | 호스트 | 티어 | 모델 | 추론 | 결제 | 결과 | 변경 파일 | 범위 밖 | 토큰 | 시간(s) | 검사 | 세션 |',
            '| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |']
    for r in results:
        head.append('| %s | %s%s | %s | %s | %s | %s | %s | %d | %s | %s | %s | %s | %s |' % (
            r['id'], r['host'], ' (orca)' if r.get('via') == 'orca' else '', _tier_label(r.get('tier')),
            r['model'] or '(기본)',
            r['effort'] or '(기본)', billing_text(r), r['status'], len(r['changed']),
            ', '.join(r['outside_scope']) or '-', tok(r['tokens']), r['duration_s'], r['review'],
            r.get('session_id') or '-'))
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
    foot = billing_footer(results)
    if foot:
        head.append('\n' + foot)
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
                  '- 범위 밖: %s' % (', '.join(r['outside_scope']) or '없음'),
                  '- 결제: %s' % billing_text(r),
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
    with open(os.path.join(out, 'log.md'), 'w', encoding='utf-8') as f:
        f.write(text)
    ref = os.path.join(out, '.log_copy')
    copy = None
    if os.path.isfile(ref):
        with open(ref, encoding='utf-8') as f:
            copy = f.read().strip() or None
    if not copy:
        safe = ''.join(ch if ch.isalnum() or ch in '-_' else '-' for ch in (task or 'task'))[:40].strip('-')
        copy = os.path.join(LOG_DIR, '%s-%s.md' % (time.strftime('%Y%m%d-%H%M'), safe or 'task'))
    try:
        os.makedirs(LOG_DIR, exist_ok=True)
        with open(copy, 'w', encoding='utf-8') as f:
            f.write(text)
        with open(ref, 'w', encoding='utf-8') as f:
            f.write(copy)
        return copy
    except OSError:
        return os.path.join(out, 'log.md')


def cmd_review(a):
    """Record the orchestrator's check result for a piece, then rewrite summary.md and the log."""
    path = os.path.join(a.out, 'results.json')
    with open(path, encoding='utf-8') as f:
        results = json.load(f)
    hit = [r for r in results if r['id'] == a.id]
    if not hit:
        print('no piece %s in %s' % (a.id, path))
        return 2
    hit[0]['review'] = a.status
    with open(path, 'w', encoding='utf-8') as f:
        json.dump(results, f, ensure_ascii=False, indent=1)
    with open(os.path.join(a.out, a.id, 'result.json'), 'w', encoding='utf-8') as f:
        json.dump(hit[0], f, ensure_ascii=False, indent=1)
    task = results[0].get('task') if results else None
    try:  # models --stats joins this to the piece's ledger line by (out, id)
        os.makedirs(os.path.dirname(LEDGER), exist_ok=True)
        with open(LEDGER, 'a', encoding='utf-8') as f:
            f.write(json.dumps({'type': 'review', 'at': time.strftime('%Y-%m-%d %H:%M:%S'), 'task': task, 'id': a.id,
                                'out': hit[0].get('out'), 'host': hit[0].get('host'), 'model': hit[0].get('model'),
                                'review': a.status}, ensure_ascii=False) + '\n')
    except OSError:
        pass
    with open(os.path.join(a.out, 'summary.md'), 'w', encoding='utf-8') as f:
        f.write(summary(task, results, whoami()))
    print('%s: %s → %s' % (a.id, a.status, write_log(a.out, task, results, whoami())))
    return 0


def planned_billing(p):
    """The billing route a dry-run plans for a piece (no evidence yet, so never '과금 미확인')."""
    if p.get('_billing') == 'credit':
        return '크레딧' if p.get('host') == 'claude' else 'OpenAI API'
    return '구독(크레딧 소진)' if p.get('_fallback') else '구독'


def models_notes(plan):
    """Upkeep line (stale tier file, unmapped listed models) and within-tier routing notes for run/--dry-run."""
    doc = MT.read_json(MT.tiers_path())
    line = MT.upkeep_line(doc, plan.get('_model_lists') or {})
    notes = [line] if line else []
    st = MT.stats(MT.ledger_rows(LEDGER))
    return notes + MT.routing_notes(plan.get('pieces') or [], st, doc)


def _codex_cache():
    cx_home = os.environ.get('CODEX_HOME') or os.path.join(os.path.expanduser('~'), '.codex')
    return MT.read_json(os.path.join(cx_home, 'models_cache.json'))


def _recompute(rows, source, previous):
    """Rebuild the tier file and the unpinned models.json slots from local host lists (no model turn)."""
    cache = _codex_cache()
    codex_ids = {m['slug'] for m in (cache or {}).get('models') or [] if isinstance(m, dict) and m.get('slug')}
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
    with open(a.plan, encoding='utf-8-sig') as f:
        plan = json.load(f)
    base = os.path.dirname(os.path.abspath(a.plan))
    ctx = orchestrator_context(plan, whoami())
    for p in plan.get('pieces') or []:
        p['_task'] = plan.get('task')
        p['_ctx'] = ctx
        if p.get('prompt_file') and not os.path.isabs(p['prompt_file']):
            p['prompt_file'] = os.path.join(base, p['prompt_file'])
        p['dir'] = os.path.abspath(p.get('dir') or base)
        default_via = 'orca' if p.get('host') == 'agy' else 'cli'
        p['via'] = str(p.get('via') or default_via).lower()
        p['_billing'] = billing_of(p)
        if p.get('host') == 'claude' and p['_billing'] == 'sub' and p['via'] != 'orca' \
                and str(p.get('billing') or 'auto').lower() == 'auto' and claude_credit_exhausted():
            p['_fallback'] = '크레딧 소진'
            p['_credit_attempted'] = False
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
    if os.environ.get('CREDIT_FIRST_CHILD') or os.environ.get('ACE_DISPATCH_CHILD'):
        print('PLAN REFUSED:\n- this is a dispatch/credit-first worker: do the work directly, never re-dispatch')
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
                print('%s [%s, %s, orca, model=%s]: %s' % (
                    p['id'], _tier_label(p.get('tier')), planned_billing(p), p.get('model') or '-',
                    orca_command(p, os.path.join('<out>', p['id'], 'prompt.md'), '<out>')))
                continue
            cmd, stdin_text, _ = build(p, framing(p) + (p.get('prompt') or '<prompt_file>'))
            shown = [c if len(c) < 120 else c[:60] + '…' for c in cmd]
            print('%s [%s, %s, %s]: %s%s' % (p['id'], _tier_label(p.get('tier')), planned_billing(p),
                                             p.get('via') or 'cli',
                                             ' '.join(shown), '  < stdin' if stdin_text else ''))
        print('\n--- context block (new briefs) ---\n' + context_block(ctx))
        return 0
    out = a.out or os.path.join(tempfile.gettempdir(), 'ace-dispatch', time.strftime('%Y%m%d-%H%M%S'))
    os.makedirs(out, exist_ok=True)
    exclude_out(out)
    print('dispatch: %d pieces → %s' % (len(plan['pieces']), out), flush=True)
    with ThreadPoolExecutor(max(1, min(len(plan['pieces']), a.parallel))) as ex:
        futs = [ex.submit(run_piece, p, out) for p in plan['pieces']]
        results = []
        for fu in futs:
            r = fu.result()
            results.append(r)
            print('  %s %s/%s → %s (%ss, %s)' % (r['id'], r['host'], r['model'], r['status'], r['duration_s'],
                                                tok(r['tokens'])), flush=True)
    text = summary(plan.get('task'), results, me)
    log = write_log(out, plan.get('task'), results, me)
    with open(os.path.join(out, 'summary.md'), 'w', encoding='utf-8') as f:
        f.write(text)
    with open(os.path.join(out, 'results.json'), 'w', encoding='utf-8') as f:
        json.dump(results, f, ensure_ascii=False, indent=1)
    print(text)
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


def _latest(dirs):
    dirs = [d for d in dirs if os.path.isdir(d)]
    return max(dirs, key=os.path.getmtime) if dirs else None


def claude_live_skills(timeout=60):
    """The skills Claude Code itself reports in its init event (built-in, account and plugin skills without a
    SKILL.md on disk included). The input is the local command `/usage`: no model turn, cost 0 (checked
    2026-11-27: num_turns 0, total_cost_usd 0). run_tree bounds it and kills the whole process tree on timeout.
    None on failure."""
    exe = U.find_claude()
    if not exe:
        return None
    try:
        stdout, _, _, timed_out = U.run_tree(
            [exe, '-p', '--output-format', 'stream-json', '--verbose', '--strict-mcp-config', '--mcp-config',
             '{"mcpServers":{}}'], '/usage', timeout=timeout, cwd=tempfile.gettempdir(),
            env=child_env('claude', U.claude_env()))
    except Exception:
        return None
    for line in (stdout or '').splitlines():
        try:
            m = json.loads(line)
        except ValueError:
            continue
        if m.get('type') == 'system' and m.get('subtype') == 'init':
            return [str(x) for x in m.get('skills') or []]
    return None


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
        with open(os.path.join(cx, 'config.toml'), encoding='utf-8', errors='replace') as f:
            cfg = f.read()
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
        with open(SKILLS_CACHE, 'w', encoding='utf-8') as f:
            json.dump(sk, f, ensure_ascii=False, indent=1)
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
    print('| 시각 | 작업 | 조각 | 호스트 | 티어 | 모델 | 추론 | 결제 | 결과 | 변경 | 토큰 | 시간(s) |')
    print('| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |')
    for r in rows:
        print('| %s | %s | %s | %s | %s | %s | %s | %s | %s | %s | %s | %s |' % (
            r.get('at'), r.get('task') or '', r.get('id'), r.get('host'), _tier_label(r.get('tier')),
            r.get('model') or '(기본)',
            r.get('effort') or '(기본)', billing_text(r), r.get('status'), r.get('changed'), tok(r.get('tokens')), r.get('duration_s')))
    return 0


def main(argv):
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    sub = ap.add_subparsers(dest='cmd', required=True)
    s = sub.add_parser('usage')
    s.add_argument('--json', action='store_true')
    s.add_argument('--host', default='claude,codex,agy', help='comma-separated hosts (default: claude,codex,agy)')
    s = sub.add_parser('run')
    s.add_argument('plan')
    s.add_argument('--out')
    s.add_argument('--parallel', type=int, default=2)  # user rule: two pieces at a time
    s.add_argument('--dry-run', action='store_true')
    s = sub.add_parser('orca-launch')
    s.add_argument('out', help='dispatch run output folder')
    s.add_argument('id', help='piece id to launch via orca agent launch')
    s.add_argument('--again', action='store_true', help='launch a new session even if already launched')
    s = sub.add_parser('ledger')
    s.add_argument('--last', type=int, default=30)
    sub.add_parser('whoami')
    s = sub.add_parser('skills')
    s.add_argument('--json', action='store_true')
    s = sub.add_parser('review')
    s.add_argument('out')
    s.add_argument('id')
    s.add_argument('status')
    s = sub.add_parser('models')
    s.add_argument('--refresh', action='store_true', help='re-read the leaderboard and host model lists')
    s.add_argument('--leaderboard-file', help='use a saved leaderboard JSON instead of the network')
    s.add_argument('--map', nargs=3, metavar=('HOST', 'MODEL', 'TIER'), help='record a model -> tier mapping')
    s.add_argument('--why', help='evidence for --map')
    s.add_argument('--stats', action='store_true', help='outcome record per host/model and piece kind')
    s.add_argument('--days', type=int, default=90)
    s = sub.add_parser('collect')
    s.add_argument('out')
    s.add_argument('id')
    s.add_argument('--final-file', required=True, help="the worker's non-empty report (worker_done / agent read output)")
    s.add_argument('--dispatch', help='the Orca session/dispatch id, for agent read / worker-read later')
    s.add_argument('--session-json', help='JSON file from `orca agent read <id> --json` to verify state=done and non-empty answer')
    s.add_argument('--verify-orca', action='store_true', help='run `orca agent read <id> --json` and verify state=done before collecting')
    s.add_argument('--failed', metavar='REASON', help='the worker reported failure (worker_done says it failed)')
    s.add_argument('--again', action='store_true', help='collect a piece that was already collected')
    a = ap.parse_args(argv)
    if a.cmd == 'usage':
        return U.main((['--json'] if a.json else []) + ['--host', a.host])
    if a.cmd == 'whoami':
        print(whoami())
        return 0
    if a.cmd == 'review':
        return cmd_review(a)
    if a.cmd == 'collect':
        return cmd_collect(a)
    if a.cmd == 'orca-launch':
        return cmd_orca_launch(a)
    if a.cmd == 'skills':
        return cmd_skills(a)
    if a.cmd == 'models':
        return cmd_models(a)
    return cmd_run(a) if a.cmd == 'run' else cmd_ledger(a)


if __name__ == '__main__':
    if hasattr(sys.stdout, 'reconfigure'):
        sys.stdout.reconfigure(encoding='utf-8')
    sys.exit(main(sys.argv[1:]))
