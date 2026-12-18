import argparse
import json
import os
import shutil
import stat
import subprocess
import sys
import tempfile
import unittest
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
            with open(os.path.join(tmp, 'a.txt'), 'w', encoding='utf-8') as f:
                f.write('a')
            other_out = os.path.join(tmp, 'runs', 'r1')
            with mock.patch.object(D, 'EXCLUDE', []):
                D.exclude_out(other_out)  # another process marks its run folder
            with open(os.path.join(other_out, 'results.json'), 'w', encoding='utf-8') as f:
                f.write('{}')
            with open(other_out + '.log', 'w', encoding='utf-8') as f:
                f.write('log')
            with mock.patch.object(D, 'EXCLUDE', []):
                self.assertEqual(sorted(D.snapshot(tmp)), ['a.txt'])


class TestDispatchScopeAndAgy(unittest.TestCase):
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
            with open(plugin_file, 'w', encoding='utf-8') as f:
                f.write('{"version": "1.0"}\n')

            out_dir = os.path.join(tmp, '.dispatch', 'run-7')
            os.makedirs(out_dir, exist_ok=True)
            sibling_log = out_dir + '.log'
            with open(sibling_log, 'w', encoding='utf-8') as f:
                f.write('initial log\n')

            D.exclude_out(out_dir)
            before = D.snapshot(tmp)

            with open(plugin_file, 'w', encoding='utf-8') as f:
                f.write('{"version": "2.0"}\n')
            with open(os.path.join(out_dir, 'summary.md'), 'w', encoding='utf-8') as f:
                f.write('summary\n')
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
        with tempfile.TemporaryDirectory() as tmp:
            old_cwd = os.getcwd()
            os.chdir(tmp)
            try:
                with mock.patch.dict(os.environ, {'ORCA_CLI_COMMAND': 'orca'}), \
                        mock.patch.object(D, 'host_models', side_effect=fake_host_models):
                    # agy + via: cli must be refused
                    bad_plan = {
                        'pieces': [{
                            'id': 'p1', 'host': 'agy', 'via': 'cli', 'tier': 1, 'dir': tmp,
                            'read_only': True, 'prompt': 'review',
                        }]
                    }
                    probs = D.validate(bad_plan, 'claude')
                    self.assertTrue(any('via' in p and 'Antigravity' in p for p in probs), probs)

                    # Separate plans: read-only agy + via: orca allowed, editing agy + via: orca allowed
                    ro_plan = {'pieces': [{'id': 'p-ro', 'host': 'agy', 'via': 'orca', 'tier': 1,
                                           'dir': tmp, 'read_only': True, 'prompt': 'review'}]}
                    ed_plan = {'pieces': [{'id': 'p-ed', 'host': 'agy', 'tier': 3,
                                           'dir': tmp, 'files': ['.claude-plugin/plugin.json'], 'prompt': 'edit'}]}
                    self.assertEqual(D.validate(ro_plan, 'claude'), [])
                    self.assertEqual(D.validate(ed_plan, 'claude'), [])
            finally:
                os.chdir(old_cwd)

    def test_read_only_orca_overlap_refused_and_never_masked_by_others(self):
        with tempfile.TemporaryDirectory() as tmp:
            old_cwd = os.getcwd()
            os.chdir(tmp)
            try:
                with mock.patch.dict(os.environ, {'ORCA_CLI_COMMAND': 'orca'}), \
                        mock.patch.object(D, 'host_models', side_effect=fake_host_models), \
                        mock.patch.object(D.U, 'find_codex', return_value='codex'):
                    mixed_plan = {
                        'pieces': [
                            {'id': 'p-ed', 'host': 'codex', 'tier': 2, 'dir': tmp,
                             'files': ['A.md'], 'prompt': 'edit A'},
                            {'id': 'p-ro', 'host': 'agy', 'via': 'orca', 'tier': 1, 'dir': tmp,
                             'read_only': True, 'prompt': 'review only'},
                        ]
                    }
                    probs = D.validate(mixed_plan, 'claude')
                    self.assertTrue(any('p-ro' in p and 'p-ed' in p and 'read-only Orca' in p for p in probs), probs)

                # Even if _others is populated on a read-only Orca piece, finish() never masks edits to A.md
                pdir = os.path.join(tmp, 'out', 'p-ro')
                os.makedirs(pdir, exist_ok=True)
                piece = {'id': 'p-ro', 'host': 'agy', 'via': 'orca', 'tier': 1, 'dir': tmp,
                         'files': [], 'read_only': True, '_others': ['A.md']}
                changed = [{'file': 'A.md', 'change': 'modified', 'patch': '--- a/A.md\n+++ b/A.md\n'}]
                with mock.patch.object(D, 'ledger'):
                    res = D.finish(piece, pdir, 'prompt', changed, '', '', 'done', {}, 'gemini-4-carbon-high',
                                   '', 0, False, 1.0, 'sid-ro')
                self.assertEqual(res['status'], 'scope-review')  # flagged for the orchestrator, not hidden
                self.assertEqual(res['outside_scope'], ['A.md'])
            finally:
                os.chdir(old_cwd)

    def test_windows_orca_argument_passing_byte_identical(self):
        with tempfile.TemporaryDirectory() as tmp:
            fake_exe = build_fake_orca_exe(tmp)
            if not fake_exe:
                self.skipTest('no native compiler available to build fake_orca.exe')
            out_dir = os.path.join(tmp, '.dispatch', 'run-win')
            pdir = os.path.join(out_dir, 'p-agy')
            os.makedirs(pdir, exist_ok=True)
            argv_out = os.path.join(tmp, 'argv.json')
            tricky_body = (
                'Keep "only this" and {"host": "agy", "nested": ["a", "b"]}\n'
                "Line 2 with 'single quotes' and $env:TEMP and C:\\path\\to\\file\\\n"
                'Line 3: trailing quotes "end" and Korean 한글 점검\n'
            )
            piece = {'id': 'p-agy', 'host': 'agy', 'via': 'orca', 'tier': 1,
                     'model': 'gemini-4-carbon-high', 'dir': tmp, 'files': [], 'read_only': True}
            D.exclude_out(out_dir)
            res = D.prepare_orca(piece, pdir, D.framing(piece) + tricky_body)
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
            out_dir = os.path.join(tmp, '.dispatch', 'run-agy')
            pdir = os.path.join(out_dir, 'ro-piece')
            os.makedirs(pdir, exist_ok=True)
            tracked = os.path.join(tmp, 'note.txt')
            with open(tracked, 'w', encoding='utf-8') as f:
                f.write('before\n')

            piece = {'id': 'ro-piece', 'host': 'agy', 'via': 'orca', 'tier': 1, 'model': 'gemini-4-carbon-high',
                     'dir': tmp, 'files': [], 'read_only': True}
            D.exclude_out(out_dir)
            res = D.prepare_orca(piece, pdir, D.framing(piece) + 'review only')
            with open(os.path.join(out_dir, 'results.json'), 'w', encoding='utf-8') as f:
                json.dump([res], f)

            # Collect refuses missing launch record even with valid report and done JSON
            report_file = os.path.join(out_dir, 'report.md')
            with open(report_file, 'w', encoding='utf-8') as f:
                f.write('검토 결과: 이상 없음\n')
            done_json = os.path.join(out_dir, 'done.json')
            with open(done_json, 'w', encoding='utf-8') as f:
                json.dump({'id': 'rpc-req-1', 'ok': True, 'result': {
                    'orcaSessionId': '123', 'state': 'done', 'lastAssistantMessage': '검토 완료'}}, f)
            args_nolaunch = argparse.Namespace(out=out_dir, id='ro-piece', final_file=report_file,
                                               dispatch='orca_session_id:123', session_json=done_json,
                                               verify_orca=False, failed=None, again=False)
            self.assertEqual(D.cmd_collect(args_nolaunch), 2)

            # Write a valid launch record (as written by orca-launch)
            with open(os.path.join(pdir, 'launch.json'), 'w', encoding='utf-8') as f:
                json.dump({'ok': True, 'session_id': 'orca_session_id:123', 'error': ''}, f)
            with open(os.path.join(pdir, 'pending.json'), encoding='utf-8') as f:
                pend = json.load(f)
            pend['launch'] = {'ok': True, 'session_id': 'orca_session_id:123', 'error': ''}
            with open(os.path.join(pdir, 'pending.json'), 'w', encoding='utf-8') as f:
                json.dump(pend, f)

            empty_report = os.path.join(out_dir, 'empty.md')
            with open(empty_report, 'w', encoding='utf-8') as f:
                f.write('   \n\t\n')
            args_empty = argparse.Namespace(out=out_dir, id='ro-piece', final_file=empty_report,
                                            dispatch='orca_session_id:123', session_json=done_json,
                                            verify_orca=False, failed=None, again=False)
            self.assertEqual(D.cmd_collect(args_empty), 2)

            working_json = os.path.join(out_dir, 'working.json')
            with open(working_json, 'w', encoding='utf-8') as f:
                json.dump({'ok': True, 'result': {
                    'orcaSessionId': '123', 'state': 'working', 'lastAssistantMessage': 'partial'}}, f)
            args_working = argparse.Namespace(out=out_dir, id='ro-piece', final_file=report_file,
                                              dispatch='orca_session_id:123', session_json=working_json,
                                              verify_orca=False, failed=None, again=False)
            self.assertEqual(D.cmd_collect(args_working), 2)

            # Simulate read-only agy touching a file + matching done session JSON -> collect flags it for review
            with open(tracked, 'w', encoding='utf-8') as f:
                f.write('modified!\n')
            args_ok = argparse.Namespace(out=out_dir, id='ro-piece', final_file=report_file,
                                         dispatch='orca_session_id:123', session_json=done_json,
                                         verify_orca=False, failed=None, again=False)
            with mock.patch.object(D, 'ledger'), mock.patch.object(D, 'write_log', return_value=os.path.join(out_dir, 'log.md')):
                rc = D.cmd_collect(args_ok)
            self.assertEqual(rc, 1)
            with open(os.path.join(pdir, 'result.json'), encoding='utf-8') as f:
                collected = json.load(f)
            self.assertEqual(collected['status'], 'scope-review')  # an Orca chat leaves no edit events to attribute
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
        with tempfile.TemporaryDirectory() as tmp:
            old_cwd = os.getcwd()
            os.chdir(tmp)
            try:
                mcfg = os.path.join(tmp, 'models.json')
                with open(mcfg, 'w', encoding='utf-8') as f:
                    json.dump({
                        'agy': {'1': 'gemini-4-carbon-high', '2': 'gemini-4-neon-high',
                                '3': 'gemini-4-hydrogen-medium', '4': 'gemini-4-hydrogen-low'},
                        'codex': {'1': 'gpt-6.2-sol:xhigh', '2': 'gpt-6.2-sol:high',
                                  '3': 'gpt-6.2-sol:medium', '4': 'gpt-6.2-sol:low'},
                        'claude': {'1': 'claude-opus-5-5', '2': 'claude-opus-5-5',
                                   '3': 'claude-sonnet-5-5', '4': 'claude-haiku-5-5'},
                    }, f)
                with mock.patch.dict(os.environ, {'ORCA_CLI_COMMAND': 'orca', 'ACE_MODELS_JSON': mcfg}), \
                        mock.patch.object(D, 'host_models', side_effect=fake_host_models), \
                        mock.patch.object(D.U, 'find_codex', return_value='codex'), \
                        mock.patch.object(D.U, 'find_claude', return_value='claude'):
                    # Missing tier refused
                    p_notier = {'pieces': [{'id': 'p1', 'host': 'codex', 'dir': tmp, 'files': ['a.py'], 'prompt': 'x'}]}
                    self.assertTrue(any('tier' in x for x in D.validate(p_notier, 'claude')))

                    # Invalid tier refused
                    p_badtier = {'pieces': [{'id': 'p1', 'host': 'codex', 'tier': 5, 'dir': tmp, 'files': ['a.py'], 'prompt': 'x'}]}
                    self.assertTrue(any('tier' in x for x in D.validate(p_badtier, 'claude')))

                    # Auto-fill model + effort from models.json
                    p_auto = {'pieces': [
                        {'id': 'p-cx', 'host': 'codex', 'tier': 2, 'dir': tmp, 'files': ['a.py'], 'prompt': 'x'},
                        {'id': 'p-ag', 'host': 'agy', 'tier': 1, 'dir': tmp, 'files': ['b.py'], 'prompt': 'y'},
                    ]}
                    warns = []
                    self.assertEqual(D.validate(p_auto, 'claude', warnings=warns), [])
                    self.assertEqual(warns, [])
                    self.assertEqual(p_auto['pieces'][0]['model'], 'gpt-6.2-sol')
                    self.assertEqual(p_auto['pieces'][0]['effort'], 'high')
                    self.assertEqual(p_auto['pieces'][1]['model'], 'gemini-4-carbon-high')

                    # Explicit model disagrees with tier -> allowed with warning
                    p_warn = {'pieces': [
                        {'id': 'p-w', 'host': 'agy', 'tier': 1, 'model': 'gemini-4-hydrogen-low',
                         'dir': tmp, 'read_only': True, 'prompt': 'x'},
                    ]}
                    warns2 = []
                    self.assertEqual(D.validate(p_warn, 'claude', warnings=warns2), [])
                    self.assertEqual(len(warns2), 1)
                    self.assertIn('disagrees with tier 1', warns2[0])

                    # Model not listed by host -> refused
                    p_unlisted = {'pieces': [
                        {'id': 'p-u', 'host': 'agy', 'tier': 4, 'model': 'gemini-4-helium-low',
                         'dir': tmp, 'read_only': True, 'prompt': 'x'},
                    ]}
                    probs_u = D.validate(p_unlisted, 'claude')
                    self.assertTrue(any('not listed' in x for x in probs_u), probs_u)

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
            finally:
                os.chdir(old_cwd)

    def test_agy_build_blocked(self):
        with self.assertRaises(ValueError):
            D.build({'id': 'p1', 'host': 'agy', 'tier': 1, 'dir': '.'}, 'hi')

    def test_collect_requires_launch_record_and_matching_done_session(self):
        with tempfile.TemporaryDirectory() as tmp:
            out_dir = os.path.join(tmp, '.dispatch', 'run-id')
            pdir = os.path.join(out_dir, 'p1')
            os.makedirs(pdir, exist_ok=True)
            piece = {'id': 'p1', 'host': 'agy', 'via': 'orca', 'tier': 1,
                     'model': 'gemini-4-carbon-high', 'dir': tmp, 'files': [], 'read_only': True}
            D.exclude_out(out_dir)
            res = D.prepare_orca(piece, pdir, D.framing(piece) + 'check')
            with open(os.path.join(out_dir, 'results.json'), 'w', encoding='utf-8') as f:
                json.dump([res], f)
            report = os.path.join(out_dir, 'report.md')
            with open(report, 'w', encoding='utf-8') as f:
                f.write('검토 완료\n')

            # 1) Missing launch record -> exit 2 even when done JSON exists
            done_match = os.path.join(out_dir, 'done-match.json')
            with open(done_match, 'w', encoding='utf-8') as f:
                json.dump({'id': 'rpc-999', 'ok': True, 'result': {
                    'orcaSessionId': 'sess-abc', 'state': 'done', 'lastAssistantMessage': '완료'}}, f)
            self.assertEqual(D.cmd_collect(argparse.Namespace(
                out=out_dir, id='p1', final_file=report, dispatch=None,
                session_json=done_match, verify_orca=False, failed=None, again=False)), 2)

            # Record successful launch for orca_session_id:sess-abc
            with open(os.path.join(pdir, 'launch.json'), 'w', encoding='utf-8') as f:
                json.dump({'ok': True, 'session_id': 'orca_session_id:sess-abc', 'error': ''}, f)
            with open(os.path.join(pdir, 'pending.json'), encoding='utf-8') as f:
                pend = json.load(f)
            pend['launch'] = {'ok': True, 'session_id': 'orca_session_id:sess-abc', 'error': ''}
            with open(os.path.join(pdir, 'pending.json'), 'w', encoding='utf-8') as f:
                json.dump(pend, f)

            # 2) Missing done verification (neither --session-json nor --verify-orca) -> exit 2
            self.assertEqual(D.cmd_collect(argparse.Namespace(
                out=out_dir, id='p1', final_file=report, dispatch=None,
                session_json=None, verify_orca=False, failed=None, again=False)), 2)

            # 3) Done JSON missing session id (only top-level RPC id) -> exit 2
            done_nosid = os.path.join(out_dir, 'done-nosid.json')
            with open(done_nosid, 'w', encoding='utf-8') as f:
                json.dump({'id': 'sess-abc', 'ok': True, 'result': {
                    'state': 'done', 'lastAssistantMessage': '완료'}}, f)
            self.assertEqual(D.cmd_collect(argparse.Namespace(
                out=out_dir, id='p1', final_file=report, dispatch=None,
                session_json=done_nosid, verify_orca=False, failed=None, again=False)), 2)

            # 4) Done JSON from a DIFFERENT session -> exit 2
            done_other = os.path.join(out_dir, 'done-other.json')
            with open(done_other, 'w', encoding='utf-8') as f:
                json.dump({'ok': True, 'result': {
                    'orcaSessionId': 'sess-other', 'state': 'done', 'lastAssistantMessage': '완료'}}, f)
            self.assertEqual(D.cmd_collect(argparse.Namespace(
                out=out_dir, id='p1', final_file=report, dispatch=None,
                session_json=done_other, verify_orca=False, failed=None, again=False)), 2)

            # 5) Mismatched --dispatch -> exit 2
            self.assertEqual(D.cmd_collect(argparse.Namespace(
                out=out_dir, id='p1', final_file=report, dispatch='orca_session_id:sess-other',
                session_json=done_match, verify_orca=False, failed=None, again=False)), 2)

            # 6) Matching launch record + matching done JSON -> exit 0
            with mock.patch.object(D, 'ledger'), \
                    mock.patch.object(D, 'write_log', return_value=os.path.join(out_dir, 'log.md')):
                rc = D.cmd_collect(argparse.Namespace(
                    out=out_dir, id='p1', final_file=report, dispatch=None,
                    session_json=done_match, verify_orca=False, failed=None, again=False))
            self.assertEqual(rc, 0)

    def test_orca_launch_reuses_successful_record_unless_again(self):
        with tempfile.TemporaryDirectory() as tmp:
            out_dir = os.path.join(tmp, '.dispatch', 'run-reuse')
            pdir = os.path.join(out_dir, 'p1')
            os.makedirs(pdir, exist_ok=True)
            piece = {'id': 'p1', 'host': 'agy', 'via': 'orca', 'tier': 1,
                     'model': 'gemini-4-carbon-high', 'dir': tmp, 'files': [], 'read_only': True}
            D.exclude_out(out_dir)
            D.prepare_orca(piece, pdir, D.framing(piece) + 'short brief')

            replies = [
                subprocess.CompletedProcess(['orca'], 0, json.dumps({
                    'ok': True, 'result': {'launch': {
                        'outcome': {'kind': 'structured', 'handle': 'orca_session_id:first-1'},
                        'prompt': {'outcome': 'journaled'}}}}), ''),
                subprocess.CompletedProcess(['orca'], 0, json.dumps({
                    'ok': True, 'result': {'launch': {
                        'outcome': {'kind': 'structured', 'handle': 'orca_session_id:second-2'},
                        'prompt': {'outcome': 'journaled'}}}}), ''),
            ]
            with mock.patch.object(D.subprocess, 'run', side_effect=replies) as mrun:
                rc1 = D.cmd_orca_launch(argparse.Namespace(out=out_dir, id='p1', again=False))
                self.assertEqual(rc1, 0)
                self.assertEqual(mrun.call_count, 1)

                # Re-running without --again reuses existing record without invoking subprocess
                rc2 = D.cmd_orca_launch(argparse.Namespace(out=out_dir, id='p1', again=False))
                self.assertEqual(rc2, 0)
                self.assertEqual(mrun.call_count, 1)
                with open(os.path.join(pdir, 'launch.json'), encoding='utf-8') as f:
                    self.assertEqual(json.load(f)['session_id'], 'orca_session_id:first-1')

                # With --again, relaunches and updates record
                rc3 = D.cmd_orca_launch(argparse.Namespace(out=out_dir, id='p1', again=True))
                self.assertEqual(rc3, 0)
                self.assertEqual(mrun.call_count, 2)
                with open(os.path.join(pdir, 'launch.json'), encoding='utf-8') as f:
                    self.assertEqual(json.load(f)['session_id'], 'orca_session_id:second-2')

    def test_orca_launch_refuses_long_prompt_over_windows_limit(self):
        with tempfile.TemporaryDirectory() as tmp:
            out_dir = os.path.join(tmp, '.dispatch', 'run-long')
            pdir = os.path.join(out_dir, 'p-long')
            os.makedirs(pdir, exist_ok=True)
            piece = {'id': 'p-long', 'host': 'agy', 'via': 'orca', 'tier': 1,
                     'model': 'gemini-4-carbon-high', 'dir': tmp, 'files': [], 'read_only': True}
            D.exclude_out(out_dir)
            D.prepare_orca(piece, pdir, 'X' * 33000)

            argv = D.orca_launch_argv(piece, 'X' * 33000)
            err = D.check_orca_cmdline_limit(argv, is_windows=True)
            self.assertIsNotNone(err)
            self.assertIn('Windows limit', err)

            with mock.patch.object(D, 'check_orca_cmdline_limit', return_value=err), \
                    mock.patch.object(D.subprocess, 'run') as mrun:
                rc = D.cmd_orca_launch(argparse.Namespace(out=out_dir, id='p-long', again=False))
            self.assertEqual(rc, 2)
            self.assertEqual(mrun.call_count, 0)

    def test_collect_reads_utf8_bom_session_json(self):
        with tempfile.TemporaryDirectory() as tmp:
            out_dir = os.path.join(tmp, '.dispatch', 'run-bom')
            pdir = os.path.join(out_dir, 'p-bom')
            os.makedirs(pdir, exist_ok=True)
            piece = {'id': 'p-bom', 'host': 'agy', 'via': 'orca', 'tier': 1,
                     'model': 'gemini-4-carbon-high', 'dir': tmp, 'files': [], 'read_only': True}
            D.exclude_out(out_dir)
            res = D.prepare_orca(piece, pdir, D.framing(piece) + 'check bom')
            with open(os.path.join(out_dir, 'results.json'), 'w', encoding='utf-8') as f:
                json.dump([res], f)
            with open(os.path.join(pdir, 'launch.json'), 'w', encoding='utf-8-sig') as f:
                json.dump({'ok': True, 'session_id': 'orca_session_id:bom-1', 'error': ''}, f)
            with open(os.path.join(pdir, 'pending.json'), encoding='utf-8') as f:
                pend = json.load(f)
            pend['launch'] = {'ok': True, 'session_id': 'orca_session_id:bom-1', 'error': ''}
            with open(os.path.join(pdir, 'pending.json'), 'w', encoding='utf-8') as f:
                json.dump(pend, f)
            report = os.path.join(out_dir, 'report.md')
            with open(report, 'w', encoding='utf-8-sig') as f:
                f.write('BOM 보고서 통과\n')
            bom_json = os.path.join(out_dir, 'session-bom.json')
            with open(bom_json, 'w', encoding='utf-8-sig') as f:
                json.dump({'ok': True, 'result': {
                    'orcaSessionId': 'bom-1', 'state': 'done', 'lastAssistantMessage': '완료'}}, f)
            with mock.patch.object(D, 'ledger'), \
                    mock.patch.object(D, 'write_log', return_value=os.path.join(out_dir, 'log.md')):
                rc = D.cmd_collect(argparse.Namespace(
                    out=out_dir, id='p-bom', final_file=report, dispatch=None,
                    session_json=bom_json, verify_orca=False, failed=None, again=False))
            self.assertEqual(rc, 0)

    def test_claude_model_validation_ignores_models_json_and_reads_settings_cli(self):
        with tempfile.TemporaryDirectory() as tmp:
            mcfg = os.path.join(tmp, 'models.json')
            with open(mcfg, 'w', encoding='utf-8') as f:
                json.dump({'claude': {'1': 'claude-fake-999'}}, f)
            claude_dir = os.path.join(tmp, 'claude_cfg')
            os.makedirs(claude_dir, exist_ok=True)
            with open(os.path.join(claude_dir, 'settings.json'), 'w', encoding='utf-8') as f:
                json.dump({'model': 'claude-opus-4-6[1m]', 'availableModels': ['claude-haiku-4-5', 'not-claude']}, f)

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
        with tempfile.TemporaryDirectory() as tmp:
            old_cwd = os.getcwd()
            os.chdir(tmp)
            try:
                empty_cx = os.path.join(tmp, 'empty_codex')
                os.makedirs(empty_cx, exist_ok=True)
                with mock.patch.dict(os.environ, {'CODEX_HOME': empty_cx, 'ORCA_CLI_COMMAND': 'orca'}), \
                        mock.patch.object(D.U, 'find_codex', return_value='codex'), \
                        mock.patch.object(D.U, 'find_agy', return_value=None):
                    # Unknown explicit Codex model refused with reason when models_cache.json is missing
                    p_cx_bad = {'pieces': [{'id': 'cx1', 'host': 'codex', 'tier': 2, 'model': 'gpt-99-fake',
                                            'dir': tmp, 'files': ['a.py'], 'prompt': 'x'}]}
                    probs_cx = D.validate(p_cx_bad, 'claude')
                    self.assertTrue(any('gpt-99-fake' in x and 'models_cache.json' in x for x in probs_cx), probs_cx)

                    # Unknown explicit Agy model refused with reason when agy CLI is missing
                    p_ag_bad = {'pieces': [{'id': 'ag1', 'host': 'agy', 'via': 'orca', 'tier': 1,
                                            'model': 'gemini-4-fake', 'dir': tmp, 'read_only': True, 'prompt': 'x'}]}
                    probs_ag = D.validate(p_ag_bad, 'claude')
                    self.assertTrue(any('gemini-4-fake' in x and 'agy CLI not found' in x for x in probs_ag), probs_ag)

                    # Built-in default still allowed with warning when host list cannot be read
                    warns = []
                    p_cx_def = {'pieces': [{'id': 'cx2', 'host': 'codex', 'tier': 2,
                                            'dir': tmp, 'files': ['a.py'], 'prompt': 'x'}]}
                    self.assertEqual(D.validate(p_cx_def, 'claude', warnings=warns), [])
                    self.assertTrue(any('could not verify' in w for w in warns), warns)
            finally:
                os.chdir(old_cwd)

    def test_read_only_orca_overlap_same_parent_child_refused(self):
        with tempfile.TemporaryDirectory() as tmp:
            parent = os.path.join(tmp, 'repo')
            child = os.path.join(parent, 'sub')
            sibling = os.path.join(tmp, 'repo2')
            os.makedirs(child, exist_ok=True)
            os.makedirs(sibling, exist_ok=True)
            old_cwd = os.getcwd()
            try:
                with mock.patch.dict(os.environ, {'ORCA_CLI_COMMAND': 'orca'}), \
                        mock.patch.object(D, 'host_models', side_effect=fake_host_models), \
                        mock.patch.object(D.U, 'find_codex', return_value='codex'):
                    # Editing child dir + read-only Orca in parent dir -> refused
                    os.chdir(parent)
                    plan_child = {'pieces': [
                        {'id': 'ed-child', 'host': 'codex', 'tier': 2, 'dir': child, 'files': ['a.py'], 'prompt': 'edit'},
                        {'id': 'ro-parent', 'host': 'agy', 'via': 'orca', 'tier': 1, 'dir': parent,
                         'read_only': True, 'prompt': 'review'},
                    ]}
                    probs_child = D.validate(plan_child, 'claude')
                    self.assertTrue(any('ro-parent' in x and 'ed-child' in x for x in probs_child), probs_child)

                    # Editing parent dir + read-only Orca in child dir -> refused
                    os.chdir(child)
                    plan_parent = {'pieces': [
                        {'id': 'ed-parent', 'host': 'codex', 'tier': 2, 'dir': parent, 'files': ['a.py'], 'prompt': 'edit'},
                        {'id': 'ro-child', 'host': 'agy', 'via': 'orca', 'tier': 1, 'dir': child,
                         'read_only': True, 'prompt': 'review'},
                    ]}
                    probs_parent = D.validate(plan_parent, 'claude')
                    self.assertTrue(any('ro-child' in x and 'ed-parent' in x for x in probs_parent), probs_parent)

                    # Sibling folder with shared prefix (repo vs repo2) -> allowed
                    os.chdir(parent)
                    plan_sib = {'pieces': [
                        {'id': 'ed-sib', 'host': 'codex', 'tier': 2, 'dir': sibling, 'files': ['a.py'], 'prompt': 'edit'},
                        {'id': 'ro-parent', 'host': 'agy', 'via': 'orca', 'tier': 1, 'dir': parent,
                         'read_only': True, 'prompt': 'review'},
                    ]}
                    self.assertEqual(D.validate(plan_sib, 'claude'), [])
            finally:
                os.chdir(old_cwd)


if __name__ == '__main__':
    unittest.main()
