import argparse
import json
import io
import os
import shutil
import stat
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from contextlib import contextmanager, redirect_stdout
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
SCRIPTS = os.path.dirname(HERE)
if SCRIPTS not in sys.path:
    sys.path.insert(0, SCRIPTS)

os.environ.setdefault('ACE_TEST_NO_USAGE', '1')  # no live usage reads (auto_reroute) in tests
import dispatch as D  # noqa: E402


FAKE_AGY_MODELS = {
    'gemini-4-carbon-high',
    'gemini-4-neon-high',
    'gemini-4-hydrogen-medium',
    'gemini-4-hydrogen-low',
}
FAKE_CODEX_MODELS = {'gpt-6.2-sol', 'gpt-6.3-astra'}
FAKE_CLAUDE_MODELS = {'claude-opus-5-5', 'claude-sonnet-5-5', 'claude-haiku-5-5', 'opus', 'sonnet', 'haiku'}


def fake_host_models(host, table=None):
    return {'agy': FAKE_AGY_MODELS, 'codex': FAKE_CODEX_MODELS, 'claude': FAKE_CLAUDE_MODELS}.get(host)


def build_fake_orca_exe(directory):
    """Create a real native executable (no cmd.exe/PowerShell wrapper) that writes its argv as JSON to
    FAKE_ORCA_ARGV_OUT and prints FAKE_ORCA_STDOUT (default: structured chat launch JSON) to stdout."""
    if os.name == 'nt':
        csc = r'C:\Windows\Microsoft.NET\Framework64\v4.0.30319\csc.exe'
        if not os.path.isfile(csc):
            return None
        cs_path = os.path.join(directory, 'fake_orca.cs')
        exe_path = os.path.join(directory, 'fake_orca.exe')
        cs_code = r'''
using System;
using System.IO;
using System.Text;

class FakeOrca {
    static string Esc(string s) {
        var sb = new StringBuilder("\"");
        foreach (char c in s) {
            if (c == '\\') sb.Append("\\\\");
            else if (c == '"') sb.Append("\\\"");
            else if (c == '\r') sb.Append("\\r");
            else if (c == '\n') sb.Append("\\n");
            else if (c == '\t') sb.Append("\\t");
            else if (c < 32) sb.AppendFormat("\\u{0:x4}", (int)c);
            else sb.Append(c);
        }
        sb.Append("\"");
        return sb.ToString();
    }
    static int Main(string[] args) {
        string outPath = Environment.GetEnvironmentVariable("FAKE_ORCA_ARGV_OUT");
        if (!string.IsNullOrEmpty(outPath)) {
            var sb = new StringBuilder("[");
            for (int i = 0; i < args.Length; i++) {
                if (i > 0) sb.Append(",");
                sb.Append(Esc(args[i]));
            }
            sb.Append("]");
            File.WriteAllText(outPath, sb.ToString(), new UTF8Encoding(false));
        }
        string reply = Environment.GetEnvironmentVariable("FAKE_ORCA_STDOUT");
        if (string.IsNullOrEmpty(reply)) {
            reply = "{\"ok\":true,\"result\":{\"launch\":{\"outcome\":{\"kind\":\"structured\",\"handle\":\"orca_session_id:fake-1\"},\"prompt\":{\"outcome\":\"journaled\"}}}}";
        }
        Console.OutputEncoding = new UTF8Encoding(false);
        Console.WriteLine(reply);
        string rc = Environment.GetEnvironmentVariable("FAKE_ORCA_RC");
        int code = 0;
        if (!string.IsNullOrEmpty(rc)) int.TryParse(rc, out code);
        return code;
    }
}
'''
        with open(cs_path, 'w', encoding='utf-8') as f:
            f.write(cs_code)
        r = subprocess.run([csc, '/nologo', '/out:' + exe_path, cs_path], capture_output=True, text=True)
        if r.returncode != 0 or not os.path.isfile(exe_path):
            raise RuntimeError('csc.exe failed: ' + r.stdout + r.stderr)
        return exe_path

    exe_path = os.path.join(directory, 'fake_orca')
    with open(exe_path, 'w', encoding='utf-8') as f:
        f.write('#!' + sys.executable + '\n'
                'import json, os, sys\n'
                'p = os.environ.get("FAKE_ORCA_ARGV_OUT")\n'
                'if p:\n'
                '    with open(p, "w", encoding="utf-8") as fh: json.dump(sys.argv[1:], fh, ensure_ascii=False)\n'
                'print(os.environ.get("FAKE_ORCA_STDOUT") or json.dumps({"ok": True, "result": {"launch": '
                '{"outcome": {"kind": "structured", "handle": "orca_session_id:fake-1"}, '
                '"prompt": {"outcome": "journaled"}}}}))\n'
                'sys.exit(int(os.environ.get("FAKE_ORCA_RC") or "0"))\n')
    os.chmod(exe_path, os.stat(exe_path).st_mode | stat.S_IXUSR)
    return exe_path


class TestWhoChanged(unittest.TestCase):
    """A snapshot sees every change in the folder; only the worker's own edit events make a scope violation."""

    def run_finish(self, tmp, piece, changed, stdout=''):
        pdir = os.path.join(tmp, 'out', piece['id'])
        os.makedirs(pdir, exist_ok=True)
        with mock.patch.object(D, 'ledger'), mock.patch.object(D, 'ACTIVE_DIR', os.path.join(tmp, 'active')):
            return D.finish(piece, pdir, 'prompt', changed, stdout, '', 'done', {}, 'm', '', 0, False, 1.0, 'sid')

    @staticmethod
    def change(name):
        return {'file': name, 'change': 'modified', 'patch': '--- a/%s\n+++ b/%s\n' % (name, name)}

    def test_edit_events_of_both_hosts(self):
        with tempfile.TemporaryDirectory() as tmp:
            claude = json.dumps({'type': 'assistant', 'message': {'content': [
                {'type': 'tool_use', 'name': 'Edit', 'input': {'file_path': os.path.join(tmp, 'src', 'a.py')}},
                {'type': 'tool_use', 'name': 'Read', 'input': {'file_path': os.path.join(tmp, 'notes.md')}}]}})
            codex = json.dumps({'type': 'item.completed', 'item': {'type': 'file_change', 'changes': [
                {'path': 'src/b.py', 'kind': 'update'}, {'path': os.path.join(tmp, '..', 'elsewhere.txt')}]}})
            found = D.worker_writes('\n'.join([claude, 'not json', codex]), tmp)
            self.assertEqual(found, {os.path.normcase('src/a.py'), os.path.normcase('src/b.py')})

    def test_outside_change_without_evidence_is_for_review(self):
        with tempfile.TemporaryDirectory() as tmp:
            piece = {'id': 'p', 'host': 'codex', 'dir': tmp, 'files': ['src/**']}
            res = self.run_finish(tmp, piece, [self.change('src/a.py'), self.change('notes/build.log')])
            self.assertEqual((res['status'], res['outside_scope'], res['outside_worker']),
                             ('scope-review', ['notes/build.log'], []))
            self.assertIn('notes/build.log', D.summary('t', [res], 'claude'))

    def test_outside_edit_by_the_worker_is_a_violation_even_in_another_pieces_scope(self):
        with tempfile.TemporaryDirectory() as tmp:
            ev = json.dumps({'type': 'item.completed', 'item': {'type': 'file_change',
                                                                 'changes': [{'path': 'docs/b.md'}]}})
            piece = {'id': 'p', 'host': 'codex', 'dir': tmp, 'files': ['src/**'], '_others': ['docs/**']}
            res = self.run_finish(tmp, piece, [self.change('docs/b.md')], ev)
            self.assertEqual((res['status'], res['outside_worker']), ('scope-violation', ['docs/b.md']))
            self.assertIn('docs/b.md (작업자)', D.summary('t', [res], 'claude'))

    def test_another_live_run_in_the_same_folder_keeps_its_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            active = os.path.join(tmp, 'active')
            with mock.patch.object(D, 'ACTIVE_DIR', active):
                other = D.register_run([{'id': 'x', 'dir': tmp, 'files': ['sql/**']}], 60)
                D._ACTIVE_OWN.remove(other)  # as if a separate `dispatch.py run` wrote it
                mine = D.register_run([{'id': 'p', 'dir': tmp, 'files': ['src/**']}], 60)
                self.assertEqual(D.active_scopes(tmp), ['sql/**'])
                piece = {'id': 'p', 'host': 'codex', 'dir': tmp, 'files': ['src/**']}
                res = self.run_finish(tmp, piece, [self.change('src/a.py'), self.change('sql/x.sql')])
                self.assertEqual((res['status'], [c['file'] for c in res['changed']]), ('done', ['src/a.py']))
                D.unregister_run(mine)
                with open(other, 'w', encoding='utf-8') as f:
                    json.dump({'until': 1, 'pieces': [{'dir': os.path.normcase(tmp), 'files': ['sql/**']}]}, f)
                self.assertEqual(D.active_scopes(tmp), [])  # expired entries are ignored

    def test_marked_run_folder_is_skipped_by_every_process(self):
        with tempfile.TemporaryDirectory() as tmp:
            put(Path(tmp) / 'a.txt', 'a')
            other_out = os.path.join(tmp, 'runs', 'r1')
            with mock.patch.object(D, 'EXCLUDE', []):
                D.exclude_out(other_out)  # another process marks its run folder
            put(Path(other_out) / 'results.json', '{}')
            put(other_out + '.log', 'log')
            with mock.patch.object(D, 'EXCLUDE', []):
                self.assertEqual(sorted(D.snapshot(tmp)), ['a.txt'])


def piece(folder, pid='p1', host='agy', tier=1, prompt='x', **options):
    result = dict(id=pid, host=host, tier=tier, dir=folder, prompt=prompt, **options)
    if 'files' not in options:
        result['read_only'] = True
    return result


@contextmanager
def workspace(folder):
    old = os.getcwd()
    try:
        os.chdir(folder)
        with mock.patch.dict(os.environ, {'ORCA_CLI_COMMAND': 'orca'}):
            yield
    finally:
        os.chdir(old)


def put(path, data, bom=False):
    text = data if isinstance(data, str) else json.dumps(data)
    Path(path).write_text(text, encoding='utf-8-sig' if bom else 'utf-8')
    return str(path)


def session(sid, answer='완료', state='done'):
    result = dict(state=state, lastAssistantMessage=answer)
    if sid:
        result['orcaSessionId'] = sid
    return dict(ok=True, result=result)


def launch_reply(sid):
    launch = dict(outcome=dict(kind='structured', handle=sid), prompt=dict(outcome='journaled'))
    return subprocess.CompletedProcess(['orca'], 0, json.dumps(dict(ok=True, result=dict(launch=launch))), '')


class TestDispatchScopeAndAgy(unittest.TestCase):
    def orca_case(self, tmp, run, pid='p1', body='check', framed=True):
        self.out = Path(tmp) / '.dispatch' / run
        self.folder = self.out / pid
        self.folder.mkdir(parents=True)
        self.piece = dict(id=pid, host='agy', via='orca', tier=1, model='gemini-4-carbon-high',
                          dir=tmp, files=[], read_only=True)
        D.exclude_out(str(self.out))
        prompt = (D.framing(self.piece) if framed else '') + body
        result = D.prepare_orca(self.piece, str(self.folder), prompt)
        put(self.out / 'results.json', [result])
        self.launch_args = argparse.Namespace(out=str(self.out), id=pid, again=False)
        return result

    def record_launch(self, sid, bom=False):
        launch = dict(ok=True, session_id='orca_session_id:' + sid, error='')
        put(self.folder / 'launch.json', launch, bom)
        path = self.folder / 'pending.json'
        pending = json.loads(path.read_text(encoding='utf-8'))
        put(path, dict(pending, launch=launch))

    def collect(self, report, session_file, dispatch=None):
        args = argparse.Namespace(out=str(self.out), id=self.folder.name, final_file=report, dispatch=dispatch,
                                  session_json=session_file, verify_orca=False, failed=None, again=False)
        with mock.patch.object(D, 'ledger'), mock.patch.object(D, 'write_log', return_value=str(self.out / 'log.md')):
            return D.cmd_collect(args)

    def setUp(self):
        self._orig_exclude = list(D.EXCLUDE)

    def tearDown(self):
        D.EXCLUDE[:] = self._orig_exclude

    def test_dotted_paths_in_scope(self):
        self.assertTrue(D.in_scope('.claude-plugin/plugin.json', ['.claude-plugin/plugin.json']))
        self.assertTrue(D.in_scope('.claude-plugin/plugin.json', ['./.claude-plugin/plugin.json']))
        self.assertTrue(D.in_scope('.claude-plugin/plugin.json', ['.claude-plugin/*.json']))
        self.assertTrue(D.in_scope('.antigravity-plugin/plugin.json', ['.antigravity-plugin/**']))
        self.assertFalse(D.in_scope('claude-plugin/plugin.json', ['.claude-plugin/plugin.json']))

    def test_out_folder_and_sibling_log_excluded(self):
        with tempfile.TemporaryDirectory() as tmp:
            plugin_dir = os.path.join(tmp, '.claude-plugin')
            os.makedirs(plugin_dir, exist_ok=True)
            plugin_file = os.path.join(plugin_dir, 'plugin.json')
            put(plugin_file, '{"version": "1.0"}\n')

            out_dir = os.path.join(tmp, '.dispatch', 'run-7')
            os.makedirs(out_dir, exist_ok=True)
            sibling_log = out_dir + '.log'
            put(sibling_log, 'initial log\n')

            D.exclude_out(out_dir)
            before = D.snapshot(tmp)

            put(plugin_file, '{"version": "2.0"}\n')
            put(Path(out_dir) / 'summary.md', 'summary\n')
            with open(sibling_log, 'a', encoding='utf-8') as f:
                f.write('more log output\n')

            after = D.snapshot(tmp)
            changed = D.compare(before, after)
            self.assertEqual([c['file'] for c in changed], ['.claude-plugin/plugin.json'])

            pdir = os.path.join(out_dir, 'piece-a')
            os.makedirs(pdir, exist_ok=True)
            piece = {'id': 'piece-a', 'host': 'claude', 'tier': 2, 'dir': tmp, 'files': ['.claude-plugin/plugin.json']}
            with mock.patch.object(D, 'ledger'):
                res = D.finish(piece, pdir, 'prompt', changed, '', '', 'done', {}, 'claude-opus-5-5',
                               '', 0, False, 1.0, 'sid-1')
            self.assertEqual(res['status'], 'done')
            self.assertEqual(res['outside_scope'], [])
            self.assertEqual(res['tier'], 2)

    def test_agy_cli_refused_and_agy_orca_allowed_separately(self):
        with tempfile.TemporaryDirectory() as tmp, workspace(tmp), mock.patch.object(D, 'host_models', fake_host_models):
            probs = D.validate({'pieces': [piece(tmp, via='cli', prompt='review')]}, 'claude')
            self.assertTrue(any('via' in p and 'Antigravity' in p for p in probs), probs)
            for work in (piece(tmp, 'p-ro', via='orca', prompt='review'),
                         piece(tmp, 'p-ed', tier=3, files=['.claude-plugin/plugin.json'], prompt='edit')):
                with self.subTest(id=work['id']):
                    self.assertEqual(D.validate({'pieces': [work]}, 'claude'), [])

    def test_read_only_orca_overlap_refused_and_never_masked_by_others(self):
        with tempfile.TemporaryDirectory() as tmp, workspace(tmp), mock.patch.object(D, 'host_models', fake_host_models), \
                mock.patch.object(D.U, 'find_codex', return_value='codex'):
            edit = piece(tmp, 'p-ed', 'codex', 2, files=['A.md'], prompt='edit A')
            ro = piece(tmp, 'p-ro', via='orca', prompt='review only')
            probs = D.validate({'pieces': [edit, ro]}, 'claude')
            self.assertTrue(any('p-ro' in p and 'p-ed' in p and 'read-only Orca' in p for p in probs), probs)
            pdir = Path(tmp) / 'out' / 'p-ro'
            pdir.mkdir(parents=True)
            ro.update(files=[], _others=['A.md'])
            changed = [TestWhoChanged.change('A.md')]
            with mock.patch.object(D, 'ledger'):
                res = D.finish(ro, str(pdir), 'prompt', changed, '', '', 'done', {}, 'gemini-4-carbon-high',
                               '', 0, False, 1.0, 'sid-ro')
            self.assertEqual(res['status'], 'scope-review')
            self.assertEqual(res['outside_scope'], ['A.md'])

    def test_windows_orca_argument_passing_byte_identical(self):
        with tempfile.TemporaryDirectory() as tmp:
            fake_exe = build_fake_orca_exe(tmp)
            if not fake_exe:
                self.skipTest('no native compiler available to build fake_orca.exe')
            argv_out = os.path.join(tmp, 'argv.json')
            tricky_body = (
                'Keep "only this" and {"host": "agy", "nested": ["a", "b"]}\n'
                "Line 2 with 'single quotes' and $env:TEMP and C:\\path\\to\\file\\\n"
                'Line 3: trailing quotes "end" and Korean 한글 점검\n'
            )
            res = self.orca_case(tmp, 'run-win', 'p-agy', tricky_body)
            pdir = self.folder
            self.assertNotIn('Get-Content', res['orca'])
            self.assertNotIn('$(cat', res['orca'])
            self.assertIn('orca-launch', res['orca'])

            with open(os.path.join(pdir, 'prompt.md'), encoding='utf-8') as f:
                expected_prompt = f.read()

            env = dict(os.environ)
            env['ORCA_CLI_COMMAND'] = fake_exe
            env['FAKE_ORCA_ARGV_OUT'] = argv_out
            if os.name == 'nt':
                ps = shutil.which('powershell.exe') or shutil.which('powershell')
                proc = subprocess.run([ps, '-NoLogo', '-NoProfile', '-NonInteractive', '-Command', res['orca']],
                                      cwd=tmp, env=env, capture_output=True, text=True, encoding='utf-8', errors='replace')
            else:
                proc = subprocess.run(['sh', '-c', res['orca']], cwd=tmp, env=env,
                                      capture_output=True, text=True, encoding='utf-8', errors='replace')
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            with open(argv_out, encoding='utf-8') as f:
                got_argv = json.load(f)
            self.assertIn('agent', got_argv)
            self.assertIn('antigravity', got_argv)
            self.assertIn('chat', got_argv)
            self.assertIn('--prompt', got_argv)
            got_prompt = got_argv[got_argv.index('--prompt') + 1]
            self.assertEqual(got_prompt, expected_prompt)
            self.assertIn(tricky_body, got_prompt)
            self.assertIn('needs_db=false', got_prompt)
            self.assertIn('do not call any database/MSSQL MCP tools', got_prompt)

            with open(os.path.join(pdir, 'pending.json'), encoding='utf-8') as f:
                pend = json.load(f)
            self.assertTrue(pend['launch']['ok'])
            self.assertEqual(pend['launch']['session_id'], 'orca_session_id:fake-1')

    def test_orca_start_finish_checks_and_empty_report_refused(self):
        # check_orca_launch validation
        ok, sid, err = D.check_orca_launch({'ok': True, 'result': {'launch': {
            'outcome': {'kind': 'structured', 'handle': 'orca_session_id:ok1'},
            'prompt': {'outcome': 'journaled'}}}})
        self.assertTrue(ok)
        self.assertEqual(sid, 'orca_session_id:ok1')
        self.assertEqual(err, '')

        ok_term, _, err_term = D.check_orca_launch({'ok': True, 'result': {'launch': {
            'outcome': {'kind': 'terminal', 'handle': 'term_1'},
            'receipt': {'detail': 'chat unavailable'},
            'prompt': {'outcome': 'handed-to-terminal'}}}})
        self.assertFalse(ok_term)
        self.assertIn('structured', err_term)

        ok_nop, _, err_nop = D.check_orca_launch({'ok': True, 'result': {'launch': {
            'outcome': {'kind': 'structured', 'handle': 'orca_session_id:ok2'},
            'prompt': {'outcome': 'failed'}}}})
        self.assertFalse(ok_nop)
        self.assertIn('prompt', err_nop)

        # check_orca_done validation
        self.assertFalse(D.check_orca_done({'ok': True, 'result': {'state': 'working', 'lastAssistantMessage': 'hi'}})[0])
        self.assertFalse(D.check_orca_done({'ok': True, 'result': {'lastAssistantMessage': 'hi'}})[0])  # missing state
        self.assertFalse(D.check_orca_done({'ok': True, 'result': {'state': 'done', 'lastAssistantMessage': '   '}})[0])
        ok_done, msg, _ = D.check_orca_done({'ok': True, 'result': {'state': 'done', 'lastAssistantMessage': '검토 완료'}})
        self.assertTrue(ok_done)
        self.assertEqual(msg, '검토 완료')
        # launch returns the chat handle; read reports the bare id
        done_read = {'ok': True, 'result': {'orcaSessionId': 'fake-7', 'state': 'done', 'lastAssistantMessage': 'ok'}}
        self.assertTrue(D.check_orca_done(done_read, 'structured-agent-session-fake-7')[0])
        self.assertFalse(D.check_orca_done(done_read, 'structured-agent-session-fake-8')[0])

        # collect refuses empty report and non-done session JSON, accepts done + non-empty
        with tempfile.TemporaryDirectory() as tmp:
            tracked = Path(tmp) / 'note.txt'
            put(tracked, 'before\n')
            self.orca_case(tmp, 'run-agy', 'ro-piece', 'review only')
            report = put(self.out / 'report.md', '검토 결과: 이상 없음\n')
            done = put(self.out / 'done.json', dict(session('123', '검토 완료'), id='rpc-req-1'))
            sid = 'orca_session_id:123'
            self.assertEqual(self.collect(report, done, sid), 2)
            self.record_launch('123')
            empty = put(self.out / 'empty.md', '   \n\t\n')
            working = put(self.out / 'working.json', session('123', 'partial', 'working'))
            for file, state in ((empty, done), (report, working)):
                with self.subTest(file=file, state=state):
                    self.assertEqual(self.collect(file, state, sid), 2)
            put(tracked, 'modified!\n')
            self.assertEqual(self.collect(report, done, sid), 1)
            collected = json.loads((self.folder / 'result.json').read_text(encoding='utf-8'))
            self.assertEqual(collected['status'], 'scope-review')
            self.assertEqual(collected['outside_scope'], ['note.txt'])

    def test_needs_db_false_on_orca_brief(self):
        p_no_db = {'id': 'a', 'host': 'agy', 'via': 'orca', 'dir': '.', 'read_only': True, 'needs_db': False}
        p_with_db = {'id': 'b', 'host': 'agy', 'via': 'orca', 'dir': '.', 'read_only': True, 'needs_db': True}
        self.assertIn('do not call any database/MSSQL MCP tools', D.framing(p_no_db))
        self.assertNotIn('do not call any database/MSSQL MCP tools', D.framing(p_with_db))

    def test_workers_use_the_cli_account_and_reports_have_no_billing(self):
        base = {'CODEX_API_KEY': 'x', 'OPENAI_API_KEY': 'x', 'ANTHROPIC_API_KEY': 'x', 'ANTHROPIC_CREDIT_KEY': 'x',
                'PATH': 'p'}
        env = D.child_env('codex', base)
        self.assertEqual({k for k in base if k in env}, {'PATH'})
        self.assertEqual(env['ACE_DISPATCH_CHILD'], '1')
        r = {'id': 'a', 'host': 'codex', 'tier': 2, 'model': 'm', 'effort': 'high', 'status': 'done', 'changed': [],
             'outside_scope': [], 'tokens': {}, 'duration_s': 1, 'review': 'pending', 'error': ''}
        text = D.summary('t', [r], 'claude')
        self.assertNotIn('결제', text)
        self.assertNotIn('처리:', text)

    def test_tier_required_models_json_warning_unlisted_refusal_and_reports(self):
        with tempfile.TemporaryDirectory() as tmp, workspace(tmp):
            def tiers(*models):
                return dict(zip('1234', models))

            mcfg = put(Path(tmp) / 'models.json', {
                'agy': tiers('gemini-4-carbon-high', 'gemini-4-neon-high', 'gemini-4-hydrogen-medium',
                             'gemini-4-hydrogen-low'),
                'codex': tiers(*('gpt-6.2-sol:' + e for e in ('xhigh', 'high', 'medium', 'low'))),
                'claude': tiers('claude-opus-5-5', 'claude-opus-5-5', 'claude-sonnet-5-5', 'claude-haiku-5-5'),
            })
            with mock.patch.dict(os.environ, {'ACE_MODELS_JSON': mcfg}), \
                    mock.patch.object(D, 'host_models', fake_host_models), \
                    mock.patch.object(D.U, 'find_codex', return_value='codex'), \
                    mock.patch.object(D.U, 'find_claude', return_value='claude'):
                cx = piece(tmp, 'p-cx', 'codex', 2, files=['a.py'])
                for tier in (None, 5):
                    invalid = dict(cx, id='p1', tier=tier)
                    if tier is None:
                        del invalid['tier']
                    with self.subTest(tier=tier):
                        self.assertTrue(any('tier' in x for x in D.validate({'pieces': [invalid]}, 'claude')))
                ag = piece(tmp, 'p-ag', files=['b.py'], prompt='y')
                warns = []
                self.assertEqual(D.validate({'pieces': [cx, ag]}, 'claude', warnings=warns), [])
                self.assertEqual(warns, [])
                self.assertEqual(cx['model'], 'gpt-6.2-sol')
                self.assertEqual(cx['effort'], 'high')
                self.assertEqual(ag['model'], 'gemini-4-carbon-high')
                explicit = piece(tmp, 'p-w', model='gemini-4-hydrogen-low')
                self.assertEqual(D.validate({'pieces': [explicit]}, 'claude', warnings=warns), [])
                self.assertEqual(len(warns), 1)
                self.assertIn('disagrees with tier 1', warns[0])
                missing = piece(tmp, 'p-u', tier=4, model='gemini-4-helium-low')
                probs = D.validate({'pieces': [missing]}, 'claude')
                self.assertTrue(any('not listed' in x for x in probs), probs)

            # Reports show tier and English agent-facing Orca instructions
            res_sample = [{
                'id': 'p-ag', 'task': 'demo', 'host': 'agy', 'via': 'orca', 'tier': 1,
                'model': 'gemini-4-carbon-high', 'effort': 'high', 'dir': tmp, 'files': [],
                'read_only': True, 'status': 'orca-pending', 'error': '', 'duration_s': 0,
                'tokens': {},
                'changed': [], 'outside_scope': [], 'review': 'pending', 'session_id': None,
                'resume': '', 'prompt': 'hi', 'final': '', 'orca': 'python -B dispatch.py orca-launch out p-ag',
            }]
            s = D.summary('demo', res_sample, 'claude')
            self.assertIn('| 티어 |', s)
            self.assertIn('| T1 |', s)
            self.assertIn('Pieces to start as Orca chats', s)
            self.assertNotIn('Orca 채팅으로 시작할 조각', s)
            lg = D.log_text(tmp, 'demo', res_sample, 'claude')
            self.assertIn('- 티어: T1', lg)

    def test_usage_cache_and_table(self):
        sample = {'host': 'claude', 'status': 'ok', 'as_of': '12:00',
                  'windows': [{'window': '5h', 'used_percent': 20, 'resets': '13:00'}]}
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(D.U, 'CACHE', os.path.join(tmp, '%s.json')):
            read = D.U.cached(mock.Mock(side_effect=[sample, {'status': 'unknown', 'reason': 'offline'}]), 'claude')
            self.assertEqual(read(), sample)
            cached = read()
            self.assertEqual(cached, dict(sample, cached=True, reason='offline'))
            self.assertEqual(D.U.table([cached]).splitlines()[-1], '| claude | cached 12:00 | 5h | 20 | 13:00 |')

    def test_codex_skips_unstartable_candidate(self):
        D.U._find_codex_auto.cache_clear()
        self.addCleanup(D.U._find_codex_auto.cache_clear)
        with mock.patch.dict(os.environ, ACE_CODEX=''), mock.patch.object(D.U.glob, 'glob', return_value=['app']), \
                mock.patch.object(os.path, 'getmtime', return_value=1), \
                mock.patch.object(D.U.shutil, 'which', return_value='path'), \
                mock.patch.object(D.U, 'run_tree', side_effect=[PermissionError(5, 'denied'), ('v', '', 0, False)]) as run:
            self.assertEqual(D.U.find_codex(), 'path')
            self.assertEqual(D.U.find_codex(), 'path')  # no second probe
            self.assertEqual([c.args[0] for c in run.call_args_list], [['app', '--version'], ['path', '--version']])

    def test_codex_all_automatic_candidates_fail(self):
        D.U._find_codex_auto.cache_clear()
        self.addCleanup(D.U._find_codex_auto.cache_clear)
        with mock.patch.dict(os.environ, ACE_CODEX=''), mock.patch.object(D.U.glob, 'glob', return_value=['app']), \
                mock.patch.object(os.path, 'getmtime', return_value=1), \
                mock.patch.object(D.U.shutil, 'which', return_value='path'), \
                mock.patch.object(D.U, 'run_tree', side_effect=[PermissionError(5, 'denied'), ('', 'bad', 1, False)]) as run:
            self.assertIsNone(D.U.find_codex())
            self.assertIsNone(D.U.find_codex())
            self.assertEqual([c.args[0] for c in run.call_args_list], [['app', '--version'], ['path', '--version']])

    def test_dry_run_reuses_single_automatic_probe(self):
        D.U._find_codex_auto.cache_clear()
        self.addCleanup(D.U._find_codex_auto.cache_clear)
        with tempfile.TemporaryDirectory() as tmp, mock.patch.dict(os.environ, ACE_CODEX='', ACE_DISPATCH_CHILD=''), \
                mock.patch.object(D, 'whoami', return_value='agy'), mock.patch.object(D, 'host_models', fake_host_models), \
                mock.patch.object(D, 'orchestrator_context', return_value={}), mock.patch.object(D, 'models_notes', return_value=[]), \
                mock.patch.object(D.U.glob, 'glob', return_value=['app']), mock.patch.object(os.path, 'getmtime', return_value=1), \
                mock.patch.object(D.U, 'run_tree', return_value=('v', '', 0, False)) as probe, redirect_stdout(io.StringIO()):
            plan = put(Path(tmp) / 'plan.json', {'pieces': [piece(tmp, name, 'codex', 2, model='gpt-6.2-sol')
                                                           for name in ('one', 'two')]})
            for _ in range(2):
                self.assertEqual(D.main(['run', plan, '--dry-run']), 0)
            probe.assert_called_once_with(['app', '--version'], timeout=10)

    def test_codex_pinned_path_is_authoritative(self):
        with tempfile.TemporaryDirectory() as tmp, mock.patch.dict(os.environ, ACE_CODEX='pinned.exe'), \
                mock.patch.object(D.U, '_find_codex_auto') as auto, mock.patch.object(D, 'ledger'), \
                mock.patch.object(D, 'active_scopes', return_value=[]), \
                mock.patch.object(D.U, 'run_tree', side_effect=PermissionError(5, 'denied')) as run:
            self.assertEqual(D.U.find_codex(), 'pinned.exe')
            run.assert_not_called()  # explicit paths are never probed or substituted
            work = piece(tmp, host='codex', model='gpt-6.2-sol', effort='high')
            result = D.run_piece(work, os.path.join(tmp, 'out'))
            self.assertEqual(result['status'], 'error')
            self.assertIn('pinned.exe', result['error'])
            self.assertIn('denied', result['error'])
            run.assert_called_once()
            self.assertEqual(run.call_args.args[0][0], 'pinned.exe')
            auto.assert_not_called()

    def test_missing_executable_and_finished_key_order(self):
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(D.U, 'find_codex', return_value=None), \
                mock.patch.object(D.U, 'codex_settings', return_value={'model': 'default', 'effort': 'medium'}) as settings, \
                mock.patch.object(D.U, 'run_tree') as run, mock.patch.object(D, 'ledger'), \
                mock.patch.object(D, 'active_scopes', return_value=[]):
            work = piece(tmp, host='codex')
            result = D.run_piece(work, os.path.join(tmp, 'out'))
            run.assert_not_called()
            settings.assert_called_once_with()
            self.assertEqual((result['status'], result['model'], result['effort']), ('error', 'default', 'medium'))
            self.assertIn('codex CLI not found', result['error'])
            saved = json.loads((Path(tmp) / 'out' / work['id'] / 'result.json').read_text(encoding='utf-8'))
            self.assertEqual(list(saved), ('id task host tier model effort dir files read_only status returncode '
                                         'timed_out error duration_s tokens via changed outside_scope outside_worker '
                                         'out review session_id resume prompt final at kind followup').split())

    def test_codex_usage_json_key_order(self):
        sample = {'model': 'example', 'effort': 'high'}
        with mock.patch.object(D.U, 'codex_settings', return_value=sample), \
                mock.patch.object(D.U.glob, 'iglob', return_value=iter(())), redirect_stdout(io.StringIO()) as output:
            self.assertEqual(D.U.main(['--host', 'codex', '--json']), 0)
        row = json.loads(output.getvalue())[0]
        self.assertEqual(list(row), ['host', 'status', 'model', 'effort', 'reason'])
        self.assertEqual(row['status'], 'unknown')

    def test_codex_defaults_read_only_when_needed(self):
        with mock.patch.object(D.U, 'codex_settings', return_value={'model': 'default', 'effort': 'medium'}) as settings:
            self.assertEqual(D.model_effort({'host': 'codex', 'effort': 'high'}, 'actual'), ('actual', 'high'))
            self.assertEqual(D.model_effort({'host': 'agy', 'model': 'example-low'}, 'actual'), ('actual', 'low'))
            self.assertEqual(D.model_effort({'host': 'claude'}, None), (None, None))
            settings.assert_not_called()
            self.assertEqual(D.model_effort({'host': 'codex', 'model': 'chosen'}, None), ('chosen', 'medium'))
            settings.assert_called_once_with()

    def test_worker_start_failure_preserves_siblings(self):
        def run(cmd, *args, **kwargs):
            if cmd[0] == 'codex':
                raise PermissionError(5, 'access denied')
            return '{"type":"result","result":"done"}', '', 0, False

        with tempfile.TemporaryDirectory() as tmp, mock.patch.dict(os.environ, ACE_DISPATCH_CHILD='', ACE_TEST_NO_USAGE='1'), \
                mock.patch.object(D, 'host_models', fake_host_models), mock.patch.object(D, 'whoami', return_value='agy'), \
                mock.patch.object(D, 'orchestrator_context', return_value={}), mock.patch.object(D, 'ledger'), \
                mock.patch.object(D, 'LOG_DIR', tmp), mock.patch.object(D, 'ACTIVE_DIR', os.path.join(tmp, 'active')), \
                mock.patch.object(D.U, 'find_codex', return_value='codex') as find, \
                mock.patch.object(D.U, 'find_claude', return_value='claude'), mock.patch.object(D.U, 'run_tree', run):
            plan = put(Path(tmp) / 'plan.json', {'pieces': [piece(tmp, h, h, 2, model=m) for h, m in
                                                           [('codex', 'gpt-6.2-sol'), ('claude', 'opus')]]})
            out = Path(tmp) / 'out'
            with redirect_stdout(io.StringIO()):
                self.assertEqual(D.main(['run', plan, '--out', str(out)]), 1)
            failed, done = json.loads((out / 'results.json').read_text(encoding='utf-8'))
            self.assertEqual((failed['status'], done['status']), ('error', 'done'))
            self.assertIn('access denied', failed['error'])
            find.assert_called_once()

    def test_job_closed_on_spawn_failure(self):
        with mock.patch.object(D.U, '_Job') as job, mock.patch.object(D.subprocess, 'Popen', side_effect=PermissionError):
            with self.assertRaises(PermissionError):
                D.U.run_tree(['fake'])
            job.return_value.close.assert_called_once()

    def test_worker_rules_on_every_transport(self):
        base = Path(SCRIPTS).parent / 'base' / 'worker.md'
        rules = base.read_text(encoding='utf-8').strip()
        self.assertTrue(rules)
        self.assertNotIn('lessons', rules.lower())
        self.assertNotIn("Codex's default", rules)
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(D.U, 'find_codex', return_value='codex'), \
                mock.patch.object(D.U, 'find_claude', return_value='claude'):
            for host in ('claude', 'codex', 'agy'):
                with self.subTest(host=host):
                    work = piece(tmp, host, host, files=['a.py'], via='orca')
                    folder = Path(tmp) / 'out' / host
                    folder.mkdir(parents=True)
                    D.exclude_out(str(folder.parent))
                    D.prepare_orca(work, str(folder), 'task')
                    saved = json.loads((folder / 'result.json').read_text(encoding='utf-8'))
                    self.assertEqual(list(saved), ('id task host tier model effort dir files read_only status returncode '
                                                  'timed_out error duration_s tokens via changed outside_scope out review '
                                                  'session_id resume prompt final orca at').split())
                    self.assertTrue((folder / 'prompt.md').read_text(encoding='utf-8').startswith(
                        '## Worker rules (ACE)\n\n' + rules + '\n\ntask'))
                    if host == 'agy':
                        continue
                    cmd, _, _ = D.build(dict(work, via='cli'), 'task')
                    if host == 'codex':
                        self.assertIn("model_instructions_file='%s'" % base.as_posix(), cmd)
                    else:
                        self.assertEqual(cmd[cmd.index('--append-system-prompt') + 1], rules)

    def test_agy_build_blocked(self):
        with self.assertRaises(ValueError):
            D.build({'id': 'p1', 'host': 'agy', 'tier': 1, 'dir': '.'}, 'hi')

    def test_collect_orca_worker_uses_dispatch_id_without_chat_launch(self):
        for host in ('claude', 'codex'):
            with self.subTest(host=host), tempfile.TemporaryDirectory() as tmp, \
                    mock.patch.object(D, 'orca_exe', return_value='fake-orca'), \
                    mock.patch.object(D, 'active_scopes', return_value=[]), mock.patch.object(D, 'read_session') as read:
                self.out = Path(tmp) / 'out'
                self.folder = self.out / 'p1'
                worker = piece(tmp, host=host, via='orca', files=['note.txt'], model='example', effort='high')
                pending = D.run_piece(worker, str(self.out))
                self.assertIn('worker-start', pending['orca'])
                put(self.out / 'results.json', [pending])
                report = put(self.out / 'report.md', '작업 완료')
                self.assertEqual(self.collect(report, None), 2)
                self.assertEqual(self.collect(put(self.out / 'empty.md', '  '), None, 'worker-1'), 2)
                self.assertEqual(self.collect(report, None, 'worker-1'), 0)
                read.assert_not_called()
                result = D.load(self.out / 'results.json')[0]
                self.assertEqual((result['status'], result['session_id'], result['final']), ('done', 'worker-1', '작업 완료'))
                self.assertIn('worker-read', result['resume'])

    def test_collect_requires_launch_record_and_matching_done_session(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.orca_case(tmp, 'run-id')
            report = put(self.out / 'report.md', '검토 완료\n')
            done = put(self.out / 'done-match.json', dict(session('sess-abc'), id='rpc-999'))
            self.assertEqual(self.collect(report, done), 2)
            self.record_launch('sess-abc')
            rpc = put(self.out / 'done-nosid.json', dict(session(None), id='sess-abc'))
            other = put(self.out / 'done-other.json', session('sess-other'))
            for state, dispatch in ((None, None), (rpc, None), (other, None), (done, 'orca_session_id:sess-other')):
                with self.subTest(state=state, dispatch=dispatch):
                    self.assertEqual(self.collect(report, state, dispatch), 2)
            self.assertEqual(self.collect(report, done), 0)

    def test_orca_launch_reuses_successful_record_unless_again(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.orca_case(tmp, 'run-reuse', body='short brief', framed=False)
            replies = [launch_reply('orca_session_id:' + sid) for sid in ('first-1', 'second-2')]
            with mock.patch.object(D.subprocess, 'run', side_effect=replies) as mrun:
                for again, count, sid in ((False, 1, None), (False, 1, 'first-1'), (True, 2, 'second-2')):
                    with self.subTest(again=again, sid=sid):
                        self.launch_args.again = again
                        self.assertEqual(D.cmd_orca_launch(self.launch_args), 0)
                        self.assertEqual(mrun.call_count, count)
                        if sid:
                            record = json.loads((self.folder / 'launch.json').read_text(encoding='utf-8'))
                            self.assertEqual(record['session_id'], 'orca_session_id:' + sid)

    def test_orca_launch_refuses_long_prompt_over_windows_limit(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.orca_case(tmp, 'run-long', 'p-long', 'X' * 33000, framed=False)
            argv = D.orca_launch_argv(self.piece, 'X' * 33000)
            err = D.check_orca_cmdline_limit(argv, is_windows=True)
            self.assertIsNotNone(err)
            self.assertIn('Windows limit', err)

            with mock.patch.object(D, 'check_orca_cmdline_limit', return_value=err), \
                    mock.patch.object(D.subprocess, 'run') as mrun:
                rc = D.cmd_orca_launch(self.launch_args)
            self.assertEqual(rc, 2)
            self.assertEqual(mrun.call_count, 0)

    def test_collect_reads_utf8_bom_session_json(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.orca_case(tmp, 'run-bom', 'p-bom', 'check bom')
            self.record_launch('bom-1', bom=True)
            report = put(self.out / 'report.md', 'BOM 보고서 통과\n', bom=True)
            done = put(self.out / 'session-bom.json', session('bom-1'), bom=True)
            self.assertEqual(self.collect(report, done), 0)

    def test_claude_model_validation_ignores_models_json_and_reads_settings_cli(self):
        with tempfile.TemporaryDirectory() as tmp:
            mcfg = put(Path(tmp) / 'models.json', {'claude': {'1': 'claude-fake-999'}})
            claude_dir = os.path.join(tmp, 'claude_cfg')
            os.makedirs(claude_dir)
            put(Path(claude_dir) / 'settings.json', {'model': 'claude-opus-4-6[1m]',
                                                    'availableModels': ['claude-haiku-4-5', 'not-claude']})

            with mock.patch.dict(os.environ, {'ACE_MODELS_JSON': mcfg, 'CLAUDE_CONFIG_DIR': claude_dir,
                                              'ACE_MODEL_TIERS': os.path.join(tmp, 'no-tiers.json')}), \
                    mock.patch.object(D, '_claude_cli_models', return_value={'claude-sonnet-4-6'}), \
                    mock.patch.object(D.U, 'find_claude', return_value='claude'):
                listed = D.host_models('claude')
                self.assertIn('opus', listed)
                self.assertIn('sonnet', listed)
                self.assertIn('haiku', listed)
                self.assertIn('claude-opus-4-6', listed)
                self.assertIn('claude-haiku-4-5', listed)
                self.assertNotIn('not-claude', listed)
                self.assertNotIn('claude-fake-999', listed)

                # Fake model injected via models.json is refused
                p_fake = {'pieces': [{'id': 'p1', 'host': 'claude', 'tier': 1, 'dir': tmp,
                                      'read_only': True, 'prompt': 'x'}]}
                probs = D.validate(p_fake, 'codex')
                self.assertTrue(any('claude-fake-999' in x and 'not listed' in x for x in probs), probs)

                # Alias, settings model, and CLI-reported claude-* model are accepted
                for m in ('opus', 'claude-opus-4-6', 'claude-sonnet-4-6'):
                    p_ok = {'pieces': [{'id': 'p-ok', 'host': 'claude', 'tier': 2, 'model': m,
                                        'dir': tmp, 'read_only': True, 'prompt': 'x'}]}
                    self.assertEqual(D.validate(p_ok, 'codex'), [], m)

    def test_unreadable_host_model_list_refuses_explicit_unknown_models(self):
        with tempfile.TemporaryDirectory() as tmp, workspace(tmp), \
                mock.patch.dict(os.environ, {'CODEX_HOME': os.path.join(tmp, 'empty_codex')}), \
                mock.patch.object(D.U, 'find_codex', return_value='codex'), \
                mock.patch.object(D.U, 'find_agy', return_value=None):
            os.makedirs(os.environ['CODEX_HOME'])
            cx = piece(tmp, 'cx1', 'codex', 2, files=['a.py'], model='gpt-99-fake')
            ag = piece(tmp, 'ag1', via='orca', model='gemini-4-fake')
            for work, reason in ((cx, 'models_cache.json'), (ag, 'agy CLI not found')):
                with self.subTest(host=work['host']):
                    probs = D.validate({'pieces': [work]}, 'claude')
                    self.assertTrue(any(work['model'] in x and reason in x for x in probs), probs)
            default = piece(tmp, 'cx2', 'codex', 2, files=['a.py'])
            warns = []
            self.assertEqual(D.validate({'pieces': [default]}, 'claude', warnings=warns), [])
            self.assertTrue(any('could not verify' in w for w in warns), warns)

    def test_read_only_orca_overlap_same_parent_child_refused(self):
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(D, 'host_models', fake_host_models), \
                mock.patch.object(D.U, 'find_codex', return_value='codex'):
            parent, sibling = os.path.join(tmp, 'repo'), os.path.join(tmp, 'repo2')
            child = os.path.join(parent, 'sub')
            os.makedirs(child)
            os.makedirs(sibling)
            for edit, ro, conflict in ((child, parent, True), (parent, child, True), (sibling, parent, False)):
                with self.subTest(edit=edit, ro=ro), workspace(ro):
                    ed_id = 'ed-child' if edit == child else 'ed-parent' if edit == parent else 'ed-sib'
                    ro_id = 'ro-child' if ro == child else 'ro-parent'
                    plan = {'pieces': [piece(edit, ed_id, 'codex', 2, files=['a.py'], prompt='edit'),
                                       piece(ro, ro_id, via='orca', prompt='review')]}
                    probs = D.validate(plan, 'claude')
                    if conflict:
                        self.assertTrue(any(ro_id in p and ed_id in p for p in probs), probs)
                    else:
                        self.assertEqual(probs, [])


if __name__ == '__main__':
    unittest.main()
