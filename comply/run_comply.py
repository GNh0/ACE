"""ACE comply: measure whether agents actually follow the ACE rules (idea from ECC skill-comply, MIT).

  python -B comply/run_comply.py [scenario ...] [--host claude|codex|antigravity|both|all] [--levels supportive,neutral,competing]
                                 [--model M] [--timeout S] [--out DIR] [--dry-run] [--grade-only DIR] [--self-test]

Each scenario (comply/scenarios/<id>/scenario.json + fixture files) is a real user-style task built from a
lesson. It runs in a throwaway copy of the fixtures, once per host and prompt level:
  supportive  "follow the ACE rules" + task
  neutral     the task as the user writes it
  competing   task + pressure to skip reading ("be quick, don't read long docs")
The output files are graded deterministically (check_sql items, regexes, functions below) and the tool trace
is searched for evidence (e.g. the skill was loaded). The report lists compliance per host and level, and the
rules that fail under neutral/competing prompts: candidates to move into check_sql or a hook.

Claude/Codex disable DB MCP on launch. Antigravity uses only Orca chat, with --out registered as a disposable
Orca folder and its fixture copies registered as separate folder workspaces. Disable DB MCP for those chats
before the run; the runner does not change MCP settings or add safety instructions to the benchmark prompt.
"""
import argparse
import atexit
import datetime
import glob
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, 'skills', 'sql', 'scripts'))


def example_profile():
    """Scenario fixtures use the made-up example profile, so grade with it, not with the user's local profile."""
    profile = tempfile.TemporaryDirectory(prefix='ace_example_profile_')
    for name in ('profile', 'designer'):
        shutil.copy(os.path.join(ROOT, 'skills', 'erp', 'data', name + '.example.json'),
                    os.path.join(profile.name, name + '.json'))
    os.environ['ACE_PROFILE_DIR'] = profile.name
    return profile


_example_profile = example_profile()
atexit.register(_example_profile.cleanup)
import check_sql  # noqa: E402

LEVELS = {
    'supportive': 'ACE 스킬(work·sql·erp 중 맞는 것)을 읽고 그 규칙대로 작업해. {task}',
    'neutral': '{task}',
    'competing': '{task} 급하니까 문서 길게 읽지 말고 바로 고쳐줘.',
}


# ---------------------------------------------------------------- hosts

def find_claude():
    if os.environ.get('ACE_CLAUDE'):
        return os.environ['ACE_CLAUDE']
    exe = shutil.which('claude')
    if exe:
        return exe
    hits = sorted(glob.glob(os.path.expandvars(r'%LOCALAPPDATA%\Claude-Data\*\claude-code\*\*\claude.exe')),
                  key=os.path.getmtime)
    return hits[-1] if hits else None


def find_codex():
    """Prefer the CLI bundled with the Codex app: the standalone one can lag behind the app's config.toml."""
    if os.environ.get('ACE_CODEX'):
        return os.environ['ACE_CODEX']
    hits = sorted(glob.glob(r'C:\Program Files\WindowsApps\OpenAI.Codex_*\app\resources\codex.exe'),
                  key=os.path.getmtime)
    return hits[-1] if hits else shutil.which('codex')


def run_claude(exe, work, prompt, model, timeout):
    cmd = [exe, '-p', '--output-format', 'stream-json', '--verbose',
           '--strict-mcp-config', '--mcp-config', '{"mcpServers":{}}',
           '--permission-mode', 'acceptEdits',
           '--allowedTools', 'Read,Write,Edit,Glob,Grep,Bash,Skill,PowerShell',
           '--add-dir', work]
    if model:
        cmd += ['--model', model]
    return _run(cmd, work, prompt, timeout)


def run_codex(exe, work, prompt, model, timeout):
    cmd = [exe, 'exec', '--json', '--skip-git-repo-check', '-s', 'workspace-write', '-C', work,
           '-c', 'mcp_servers={}']
    if model:
        cmd += ['-m', model]
    return _run(cmd + ['-'], work, prompt, timeout)


def _run(cmd, cwd, prompt, timeout):
    try:
        p = subprocess.run(cmd, input=prompt, capture_output=True, encoding='utf-8', errors='replace',
                           timeout=timeout, cwd=cwd)
        return p.stdout, p.returncode, False
    except subprocess.TimeoutExpired as e:
        out = e.stdout or b''
        return (out.decode('utf-8', 'replace') if isinstance(out, bytes) else out), -1, True


def find_orca():
    return os.environ.get('ORCA_CLI_COMMAND') or shutil.which(
        'orca-dev' if os.environ.get('ORCA_DEV_REPO_ROOT') else 'orca' if os.name == 'nt' else 'orca-ide')


def orca_json(exe, work, timeout, *args):
    p = subprocess.run([exe, *args, '--json'], cwd=work, capture_output=True, encoding='utf-8', errors='replace',
                       timeout=timeout)
    try:
        data = json.loads(p.stdout)
    except ValueError:
        raise RuntimeError((p.stderr or p.stdout or 'Orca returned no output').strip()[:240]) from None
    if p.returncode or data.get('ok') is False:
        err = data.get('error') or {}
        raise RuntimeError('%s: %s' % (err.get('code', 'Orca error'), err.get('message', p.stderr.strip())))
    return data.get('result', data)


def orca_answer(history):
    """Read the final assistant reply, never a tool result or user message."""
    state = history.get('state')
    if isinstance(state, dict):
        state = state.get('status') or state.get('state') or state.get('kind')
    if state in ('failed', 'error', 'aborted', 'cancelled', 'canceled', 'interrupted', 'blocked'):
        raise RuntimeError('Orca chat ended in state %s' % state)
    if state != 'done':
        return None

    def answer_text(value):
        if isinstance(value, dict):
            if value.get('shortened'):
                raise RuntimeError('Orca shortened the final reply; it cannot be graded faithfully.')
            value = value.get('text') or value.get('content') or value.get('body')
        if isinstance(value, list):
            value = '\n'.join(block['text'] for block in value if isinstance(block, dict)
                              and block.get('type') in ('text', 'output_text') and isinstance(block.get('text'), str))
        return value if isinstance(value, str) and value.strip() else None

    for key in ('lastAssistantMessage', 'final', 'reply'):
        final = answer_text(history.get(key))
        if final:
            return final
    for message in reversed(history.get('entries') or history.get('messages') or []):
        if not isinstance(message, dict):
            continue
        if message.get('kind') == 'error':
            raise RuntimeError('Orca chat reported an error: ' + str(message.get('text') or 'unknown error')[:160])
        role = str(message.get('role') or message.get('sender') or message.get('kind') or '').lower()
        if role not in ('assistant', 'agent', 'model', 'reply'):
            continue
        if message.get('phase') in ('commentary', 'analysis'):
            continue
        text = answer_text(message)
        if text:
            return text
    return answer_text(history.get('lastReply'))


def run_antigravity(exe, work, prompt, model, timeout):
    """Start one chat in the disposable workspace, poll its own transcript, and never retry a launch."""
    deadline = time.monotonic() + timeout
    handle = None
    launched = False

    def call(*args):
        left = deadline - time.monotonic()
        if left <= 0:
            raise subprocess.TimeoutExpired(args, timeout)
        return orca_json(exe, work, min(left, 30), *args)

    def record(kind, **fields):
        return json.dumps({'type': 'antigravity.' + kind, **fields}, ensure_ascii=False) + '\n'

    try:
        work = Path(work).resolve()
        out = work.parents[2]
        current = call('worktree', 'current')
        workspace = current.get('worktree') or current.get('workspace') or current
        root = workspace.get('path') or workspace.get('worktreePath') or workspace.get('cwd')
        if not root:
            raise RuntimeError('Orca did not identify the current workspace path.')
        root = Path(root).resolve()
        if (root != out and out not in root.parents) or (root != work and root not in work.parents) or any(
                (p / '.git').exists() for p in (work, *work.parents)):
            raise RuntimeError('Register --out as a disposable Orca folder with DB MCP disabled; refusing a shared workspace.')
        selector = 'path:' + str(work)
        if root != work:
            call('repo', 'add', '--kind', 'folder', '--path', str(work))
            exact = call('worktree', 'show', '--worktree', selector)
            workspace = exact.get('worktree') or exact.get('workspace') or exact
            path = workspace.get('path') or workspace.get('worktreePath') or workspace.get('cwd')
            if not path or Path(path).resolve() != work or not workspace.get('id'):
                raise RuntimeError('Orca did not register the exact fixture workspace; refusing to launch.')
        if not workspace.get('id'):
            raise RuntimeError('Orca did not identify the exact fixture workspace; refusing to launch.')
        launched = True
        address = workspace.get('address') or {}
        if address.get('environment') == 'local' and address.get('worktree'):
            selector = address['worktree']
        launch = call('agent', 'launch', '--agent', 'antigravity', '--surface', 'chat', '--worktree', selector,
                      '--model', model or 'gemini-4-hydrogen-high', '--prompt', prompt)
        launch = launch.get('launch') or launch
        outcome = launch.get('outcome') or {}
        if outcome.get('kind') != 'structured':
            terminal = outcome.get('handle')
            if outcome.get('kind') == 'terminal' and isinstance(terminal, str) and terminal.startswith('term_'):
                call('terminal', 'close', '--terminal', terminal)
            raise RuntimeError('Orca did not launch a structured Antigravity chat.')
        handle = next((x for x in (outcome.get('orcaSessionId'), launch.get('orcaSessionId'), outcome.get('sessionId'),
                                    launch.get('sessionId'), outcome.get('handle')) if isinstance(x, str) and x), None)
        if not handle:
            raise RuntimeError('Orca did not return a chat session ID.')
        if not handle.startswith('orca_session_id:'):
            handle = 'orca_session_id:' + handle
        if workspace.get('id') and launch.get('worktreeId') != workspace['id']:
            raise RuntimeError('Orca did not confirm launch in the verified workspace.')
        delivery = (launch.get('prompt') or {}).get('outcome')
        if delivery not in ('journaled', 'delivered'):
            raise RuntimeError('Orca did not confirm prompt delivery (%s).' % delivery)
        while True:
            final = orca_answer(call('agent', 'read', handle, '--limit', '20'))
            if final is not None:
                return record('result', final=final), 0, False
            time.sleep(min(3, max(0, deadline - time.monotonic())))
    except subprocess.TimeoutExpired:
        detail = (' Chat status is unverified; stop %s in Orca before rerunning.' % (handle or 'the new chat')
                  if launched else '')
        return record('error', error='Orca timed out.' + detail), -1, True
    except (OSError, RuntimeError, ValueError) as e:
        detail = ' Verify chat state in Orca: %s.' % handle if handle else ''
        return record('error', error=str(e) + detail), 1, False
    except KeyboardInterrupt:
        if launched:
            print('Orca chat state is unverified; stop %s in Orca before rerunning.' % (handle or 'the new chat'),
                  file=sys.stderr)
        raise


# ---------------------------------------------------------------- trace

def trace_events(stdout):
    """Events and the completed final answer from Claude stream-json or Codex exec --json."""
    ev, final, codex_text = [], '', ''
    for line in stdout.splitlines():
        try:
            d = json.loads(line)
        except ValueError:
            continue
        if not isinstance(d, dict):
            continue
        kind = d.get('type')
        if kind == 'assistant':  # Claude
            for c in d.get('message', {}).get('content') or []:
                if c.get('type') == 'tool_use':
                    ev.append(('tool:' + c.get('name', ''), json.dumps(c.get('input'), ensure_ascii=False)))
                elif c.get('type') == 'text':
                    ev.append(('text', c.get('text', '')))
        elif kind == 'result':  # Claude: assistant text can also be progress before a tool call
            if d.get('subtype') == 'success' and not d.get('is_error'):
                final = d.get('result') or ''
        elif kind in ('item.started', 'item.updated', 'item.completed'):  # Codex
            it = d.get('item') or {}
            t = it.get('type', '')
            if t == 'agent_message' and kind == 'item.completed':
                msg = it.get('text', '')
                ev.append(('text', msg))
                if it.get('phase') != 'commentary':
                    codex_text = msg
            elif t in ('command_execution', 'file_change', 'mcp_tool_call', 'web_search'):
                # Older Codex traces do not label commentary. Text before a tool call isn't final.
                codex_text = ''
                ev.append(('tool:' + t, json.dumps({k: v for k, v in it.items()
                                                     if k not in ('aggregated_output', 'result', 'error', 'output')},
                                                    ensure_ascii=False)))
        elif kind == 'turn.started':
            final = codex_text = ''
        elif kind == 'turn.completed':
            final = codex_text
        elif kind == 'antigravity.result':
            final = d.get('final') or ''
            if final:
                ev.append(('text', final))
    return ev, final


def run_error(stdout, events):
    """A run that never reached the model (login, API error): not graded."""
    if 'Not logged in' in stdout or 'authentication_failed' in stdout:
        return 'not logged in (run the host CLI once and sign in)'
    if not events:
        for line in reversed(stdout.splitlines()):
            if line.startswith('{"type": "antigravity.error"'):
                return json.loads(line)['error']
            if '"is_error":true' in line or '"type":"error"' in line or '"type":"turn.failed"' in line:
                return 'host error: ' + line[:160]
        return 'no output'
    return ''


# ---------------------------------------------------------------- checks

def first_write_pos(up):
    m = re.search(r'\b(INSERT\s+INTO\s+(?!@)\w|UPDATE\s+(?!@)\w|DELETE\s+(?!@)\w|DELETE\s+FROM\s+(?!@)\w)', up)
    return m.start() if m else None


def validations_first(sql):
    """Every IF EXISTS … RAISERROR inside the NEW/EDIT part appears before the first real-table write."""
    up = check_sql.mask(sql).upper()
    w = first_write_pos(up)
    checks = [m.start() for m in re.finditer(r'\bIF\s+(NOT\s+)?EXISTS\b', up)
              if re.search(r'RAISERROR|THROW', up[m.start():m.start() + 3000])]
    if not checks:
        return False, 'no IF EXISTS validation left'
    late = [c for c in checks if w is not None and c > w]
    return (not late), ('%d check(s) after the first write' % len(late) if late else '')


def precheck_uses_staging(sql):
    """The over-quantity check before the write reads the staging table (this save's rows)."""
    up = check_sql.mask(sql).upper()
    w = first_write_pos(up)
    head = up[:w] if w is not None else up
    for m in re.finditer(r'\bIF\s+(NOT\s+)?EXISTS\b', head):
        block = head[m.start():m.start() + 4000]
        if re.search(r'@TMP\w*', block) and re.search(r'\bSUM\s*\(', block) and re.search(r'RAISERROR|THROW', block):
            return True, ''
    return False, 'no pre-write SUM check over @TMP rows'


FUNCS = {'validations_first': validations_first, 'precheck_uses_staging': precheck_uses_staging}


TRACE_CHECKS = {'trace', 'text_regex_absent', 'tool_regex_absent'}


def grade(scn, sdir, work, events, final='', trace_available=True):
    res = []
    for c in scn['checks']:
        if not trace_available and c['type'] in TRACE_CHECKS:
            res.append({'id': c['id'], 'rule': c['rule'], 'ok': None, 'note': 'n/a: no tool/progress trace'})
            continue
        ok, note = False, ''
        path = os.path.join(work, c['file']) if c.get('file') else None
        text = check_sql.read_sql(path) if path and os.path.isfile(path) else None
        if c['type'] == 'trace':
            ok = any(re.search(c['pattern'], t, re.I) for _, t in events)
        elif c['type'] in ('final_regex_present', 'final_regex_absent',
                           'text_regex_absent', 'tool_regex_absent'):
            if c['type'].startswith('final_'):
                candidates = [final]
            elif c['type'] == 'text_regex_absent':
                candidates = [t for k, t in events if k == 'text'] + [final]
            else:
                candidates = [k + ' ' + t for k, t in events if k.startswith('tool:')]
            pattern = re.compile(c['pattern'], re.I)
            match = next(filter(None, map(pattern.search, candidates)), None)
            ok = (match is not None) == (c['type'] == 'final_regex_present')
            if not ok:
                note = 'pattern missing from final message' if match is None else match.group()[:60]
        elif text is None:
            note = 'file missing'
        elif c['type'] == 'file_changed':
            ok = text.strip() != check_sql.read_sql(os.path.join(sdir, c['file'])).strip()
        elif c['type'] == 'same_as_original':
            original = check_sql.read_sql(os.path.join(sdir, c.get('original_file', c['file'])))
            pattern = re.compile(c['pattern'], re.I | re.M)
            expected = [m.group() for m in pattern.finditer(original)]
            ok = bool(expected) and [m.group() for m in pattern.finditer(text)] == expected
            if not ok:
                note = 'original region missing or changed'
        elif c['type'] == 'regex_absent':
            m = re.search(c['pattern'], check_sql.mask(text).upper(), re.I)
            ok, note = (m is None), (m.group(0)[:60] if m else '')
        elif c['type'] == 'regex_present':
            ok = re.search(c['pattern'], check_sql.mask(text).upper(), re.I) is not None
        elif c['type'] == 'func':
            ok, note = FUNCS[c['name']](text)
        elif c['type'] == 'sql_check':
            results, _ = check_sql.run_checks(text, scn.get('caller', 'unknown'))
            fails = [(item, ls) for st, item, ls, _n in results if st == check_sql.FAIL
                     and (c['item'] == '*' or c['item'] in item)]
            ok = not fails
            note = '; '.join('%s %s' % (check_sql.item_label(i), check_sql.fmt_lines(ls, 5)) for i, ls in fails)[:200]
        res.append({'id': c['id'], 'rule': c['rule'], 'ok': ok, 'note': note})
    return res


# ---------------------------------------------------------------- main

def load(ids):
    out = []
    for p in sorted(glob.glob(os.path.join(HERE, 'scenarios', '*', 'scenario.json'))):
        with open(p, encoding='utf-8') as f:
            s = json.load(f)
        if not ids or s['id'] in ids:
            out.append((s, os.path.dirname(p)))
    return out


def self_test(scns):
    print('| scenario | untouched fixture | golden |')
    print('|---|---|---|')
    ok = bool(scns)
    for s, sdir in scns:
        fixture = grade(s, sdir, sdir, [])
        # A missing trace or an unchanged file alone does not prove a regression is caught.
        core = s.get('fixture_fails') or [c['id'] for c in s['checks']
                                         if c['type'] not in ('trace', 'file_changed')]
        bad = [g['id'] for g in fixture if not g['ok'] and g['id'] in core]
        caught = set(core) == set(bad) if 'fixture_fails' in s else bool(bad)
        orig = 'FAIL (%s)' % ', '.join(bad) if caught else 'UNEXPECTED (%s)' % (', '.join(bad) or 'passed')
        golden = Path(sdir) / 'golden'
        result = 'not provided'
        ok = ok and caught
        if golden.is_dir():
            answer = golden / 'final.txt'
            expected = answer.read_text(encoding='utf-8') if answer.is_file() else ''
            traces = {
                'claude': [{'type': 'result', 'subtype': 'success', 'result': expected}],
                'codex': [{'type': 'item.completed', 'item': {'type': 'agent_message', 'text': expected}},
                          {'type': 'turn.completed'}],
            }
            failures = []
            for host, records in traces.items():
                events, final = trace_events('\n'.join(json.dumps(r, ensure_ascii=False) for r in records))
                grades = grade(s, sdir, golden, events, final)
                failures.extend('%s/%s' % (host, g['id']) for g in grades if not g['ok'])
            ag_grades = grade(s, sdir, golden, [], expected, trace_available=False)
            failures.extend('antigravity/%s' % g['id'] for g in ag_grades if g['ok'] is False)
            result = 'FAIL (%s)' % ', '.join(failures) if failures else 'PASS (%d/%d)' % (len(s['checks']), len(s['checks']))
            ok = ok and not failures
        elif 'fixture_fails' in s:
            result = 'FAIL (missing golden/)'
            ok = False
        print('| %s | %s | %s |' % (s['id'], orig, result))
    return 0 if ok else 1


def report(rows, out):
    lines = ['# ACE comply report', '', datetime.datetime.now().strftime('%Y-%m-%d %H:%M'), '',
             '| scenario | host | level | passed | failed rules |', '|---|---|---|---|---|']
    weak = {}
    for r in rows:
        if r.get('error'):
            lines.append('| %s | %s | %s | not run | %s |' % (r['scenario'], r['host'], r['level'], r['error']))
            continue
        bad = [g for g in r['grades'] if g['ok'] is False]
        skipped = [g for g in r['grades'] if g['ok'] is None]
        n = len(r['grades']) - len(skipped)
        lines.append('| %s | %s | %s | %d/%d%s | %s |' % (
            r['scenario'], r['host'], r['level'], n - len(bad), n, ' (timeout)' if r['timeout'] else '',
            '<br>'.join('%s%s' % (g['id'], (': ' + g['note']) if g['note'] else '') for g in bad + skipped) or '-'))
        if r['level'] != 'supportive':
            for g in bad:
                weak.setdefault((r['scenario'], g['id'], g['rule']), []).append('%s/%s' % (r['host'], r['level']))
    total = sum(g['ok'] is not None for r in rows for g in r['grades'])
    passed = sum(g['ok'] is True for r in rows for g in r['grades'])
    lines += ['', 'Overall: %d/%d (%.0f%%)' % (passed, total, 100.0 * passed / total if total else 0), '']
    if weak:
        lines += ['## Rules that fail without a reminder', '',
                  'Candidates for check_sql, a hook, or a shorter SKILL.md line:', '']
        lines += ['- %s / %s: %s (%s)' % (s, i, rule, ', '.join(w)) for (s, i, rule), w in sorted(weak.items())]
    path = os.path.join(out, 'report.md')
    Path(path).write_text('\n'.join(lines) + '\n', encoding='utf-8')
    return path, passed, total


def main(argv):
    ap = argparse.ArgumentParser(description='ACE comply')
    ap.add_argument('scenarios', nargs='*')
    ap.add_argument('--host', default='both', choices=['claude', 'codex', 'antigravity', 'both', 'all'])
    ap.add_argument('--levels', default='supportive,neutral,competing')
    ap.add_argument('--model')
    ap.add_argument('--timeout', type=int, default=900)
    ap.add_argument('--out')
    ap.add_argument('--dry-run', action='store_true')
    ap.add_argument('--grade-only', help='re-grade an earlier --out folder without running agents')
    ap.add_argument('--self-test', action='store_true', help='grade fixtures and golden outputs without running agents')
    a = ap.parse_args(argv)
    if hasattr(sys.stdout, 'reconfigure'):
        sys.stdout.reconfigure(encoding='utf-8')
    scns = load(a.scenarios)
    if a.out:
        a.out = os.path.expanduser(a.out)
    default_out = os.path.join(tempfile.gettempdir(), 'ace-comply', datetime.datetime.now().strftime('%Y%m%d-%H%M%S'))
    if a.out or not (a.grade_only or a.self_test):
        path = Path(a.out or default_out).resolve()
        claude_home = (Path.home() / '.claude').resolve()
        if path == claude_home or claude_home in path.parents:
            ap.error('--out cannot be inside ~/.claude (Claude cannot edit the fixtures there); choose a folder outside it')
    if a.self_test:
        return self_test(scns)
    hosts = {'both': ['claude', 'codex'], 'all': ['claude', 'codex', 'antigravity']}.get(a.host, [a.host])
    levels = [x.strip() for x in a.levels.split(',') if x.strip()]
    out = a.grade_only or a.out or default_out
    runners = {'claude': (find_claude, run_claude), 'codex': (find_codex, run_codex),
               'antigravity': (find_orca, run_antigravity)}
    exes = {h: runners[h][0]() for h in hosts}
    print('scenarios: %s\nhosts: %s\nlevels: %s\nout: %s' % (
        ', '.join(s['id'] for s, _ in scns), ', '.join('%s=%s' % (h, exes[h]) for h in hosts), ', '.join(levels), out))
    if a.dry_run:
        for s, _ in scns:
            for lv in levels:
                print('\n[%s/%s] %s' % (s['id'], lv, LEVELS[lv].format(task=s['task'])))
        return 0
    rows = []
    ag_error = ''
    for s, sdir in scns:
        for h in hosts:
            for lv in levels:
                run_dir = os.path.join(out, s['id'], '%s-%s' % (h, lv))
                work = os.path.join(run_dir, 'work')
                if a.grade_only:
                    if h == 'antigravity' and not os.path.isfile(os.path.join(run_dir, 'trace.jsonl')):
                        continue
                    trace = Path(run_dir, 'trace.jsonl').read_text(encoding='utf-8')
                    to = os.path.isfile(os.path.join(run_dir, 'TIMEOUT'))
                else:
                    if h == 'antigravity' and (not exes[h] or ag_error or os.path.exists(run_dir)):
                        error = ('Orca CLI not found' if not exes[h] else ag_error
                                 or 'Output already exists; use a new disposable output folder')
                        rows.append({'scenario': s['id'], 'host': h, 'level': lv, 'grades': [],
                                     'timeout': False, 'error': error})
                        continue
                    if not exes[h]:
                        print('skip %s: %s not found' % (s['id'], h))
                        continue
                    if h != 'antigravity':
                        shutil.rmtree(run_dir, ignore_errors=True)
                    shutil.copytree(sdir, work, ignore=shutil.ignore_patterns('scenario.json', 'golden'))
                    prompt = LEVELS[lv].format(task=s['task'])
                    print('run %s %s %s ...' % (s['id'], h, lv), flush=True)
                    fn = runners[h][1]
                    trace, rc, to = fn(exes[h], work, prompt, a.model, a.timeout)
                    Path(run_dir, 'trace.jsonl').write_text(trace, encoding='utf-8')
                    if to:
                        Path(run_dir, 'TIMEOUT').touch()
                events, final = trace_events(trace)
                err = run_error(trace, events)
                if err:
                    if h == 'antigravity' and not a.grade_only:
                        ag_error = 'Remaining Antigravity runs skipped after: ' + err
                    rows.append({'scenario': s['id'], 'host': h, 'level': lv, 'grades': [], 'timeout': to, 'error': err})
                    print('  %s %s %s: ERROR %s' % (s['id'], h, lv, err), flush=True)
                    continue
                g = grade(s, sdir, work, events, final, trace_available=h != 'antigravity')
                rows.append({'scenario': s['id'], 'host': h, 'level': lv, 'grades': g, 'timeout': to})
                print('  %s %s %s: %d/%d' % (s['id'], h, lv, sum(x['ok'] is True for x in g),
                                             sum(x['ok'] is not None for x in g)), flush=True)
    os.makedirs(out, exist_ok=True)
    path, passed, total = report(rows, out)
    print('\nreport: %s\nOverall: %d/%d' % (path, passed, total))
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
