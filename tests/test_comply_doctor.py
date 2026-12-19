import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
sys.path.insert(0, str(ROOT / 'comply'))
import doctor

# Comply configures a synthetic profile while it imports the checker.
with patch.dict(os.environ):
    import run_comply as comply


class ComplyTests(unittest.TestCase):
    def test_failed_single_turn_is_not_graded_even_with_complete_reply(self):
        scenario = {'id': 'fixture', 'task': 'task', 'checks': [
            {'id': 'reply', 'rule': '', 'type': 'final_regex_present', 'pattern': 'done'},
        ]}
        trace = (comply.trace_record('assistant', message={'content': [{'type': 'text', 'text': 'done'}]})
                 + comply.trace_record('result', subtype='success', result='done'))
        with tempfile.TemporaryDirectory() as directory:
            fixture = Path(directory, 'fixture')
            fixture.mkdir()
            for rc, timeout, expected in ((7, False, 'host exited with code 7'),
                                          (-1, True, 'timed out'), (0, False, '1/1')):
                with self.subTest(rc=rc, timeout=timeout):
                    out = Path(directory, 'run-%d' % rc)
                    args = ['--host', 'claude', '--levels', 'neutral']
                    with patch.object(comply, 'load', return_value=[(scenario, str(fixture))]), \
                            patch.object(comply, 'find_claude', return_value='fake'), \
                            patch.object(comply, 'run_claude', return_value=(trace, rc, timeout)) as runner, \
                            patch.object(comply, 'json_records', wraps=comply.json_records) as parser, \
                            patch.object(sys, 'stdout', io.StringIO()):
                        self.assertEqual(comply.main(args + ['--out', str(out)]), 0)
                        self.assertEqual(parser.call_count, 1)
                        run_dir = out / 'fixture' / 'claude-neutral'
                        self.assertEqual(json.loads((run_dir / 'run.json').read_text(encoding='utf-8')),
                                         {'returncode': rc, 'timeout': timeout})
                        report = (out / 'report.md').read_text(encoding='utf-8')
                        self.assertIn(expected, report)
                        self.assertIn('Overall: 0/0' if rc or timeout else 'Overall: 1/1', report)
                        if rc or timeout:
                            self.assertIn('not run', report)
                        self.assertEqual(comply.main(args + ['--grade-only', str(out)]), 0)
                        self.assertEqual(parser.call_count, 2)
                        self.assertEqual(runner.call_count, 1)
                        self.assertEqual((out / 'report.md').read_text(encoding='utf-8').splitlines()[4:],
                                         report.splitlines()[4:])

    def test_grade_only_legacy_run_keeps_trace_verdict_and_timeout_label(self):
        scenario = {'id': 'fixture', 'task': 'task', 'checks': [
            {'id': 'reply', 'rule': '', 'type': 'final_regex_present', 'pattern': 'done'},
        ]}
        trace = (comply.trace_record('assistant', message={'content': [{'type': 'text', 'text': 'done'}]})
                 + comply.trace_record('result', subtype='success', result='done'))
        with tempfile.TemporaryDirectory() as directory:
            out = Path(directory)
            run_dir = out / 'fixture' / 'claude-neutral'
            (run_dir / 'work').mkdir(parents=True)
            (run_dir / 'trace.jsonl').write_text(trace, encoding='utf-8')
            args = ['--host', 'claude', '--levels', 'neutral', '--grade-only', str(out)]
            with patch.object(comply, 'load', return_value=[(scenario, str(out))]), \
                    patch.object(comply, 'find_claude', return_value='fake'), \
                    patch.object(comply, 'run_claude') as runner, patch.object(sys, 'stdout', io.StringIO()):
                for timeout in (False, True):
                    if timeout:
                        (run_dir / 'TIMEOUT').touch()
                    self.assertEqual(comply.main(args), 0)
                    report = (out / 'report.md').read_text(encoding='utf-8')
                    self.assertIn('1/1 (timeout)' if timeout else '1/1 |', report)
                    self.assertIn('legacy run: no exit status record', report)
                    self.assertIn('Overall: 1/1', report)
                runner.assert_not_called()

    def test_orca_chat_poll_is_scoped_to_disposable_fixture(self):
        with tempfile.TemporaryDirectory() as folder:
            out = Path(folder).resolve()
            work = out / 'scenario' / 'antigravity-neutral' / 'work'
            work.mkdir(parents=True)
            answers = [
                {'worktree': {'path': str(out), 'id': 'folder:out'}},
                {'repo': {'path': str(work)}},
                {'worktree': {'path': str(work), 'id': 'folder:fixture'}},
                {'outcome': {'kind': 'structured', 'sessionId': 'fixture'}, 'worktreeId': 'folder:fixture',
                 'prompt': {'outcome': 'journaled'}},
                {'state': 'working', 'entries': [{'kind': 'message', 'role': 'assistant', 'text': 'not final'}]},
                {'state': 'done', 'entries': [{'kind': 'message', 'role': 'assistant', 'text': 'final reply'}]},
            ]
            with patch.object(comply, 'orca_json', side_effect=answers) as cli, patch.object(comply.time, 'sleep'):
                trace, rc, timeout = comply.run_antigravity('fake_orca', str(work), 'task', None, 20)
            self.assertEqual((rc, timeout), (0, False))
            self.assertEqual(comply.trace_events(trace)[1], 'final reply')
            self.assertEqual(cli.call_args_list[1].args[3:], ('repo', 'add', '--kind', 'folder', '--path', str(work)))
            self.assertEqual(cli.call_args_list[2].args[3:], ('worktree', 'show', '--worktree', 'path:' + str(work)))
            launch = cli.call_args_list[3].args
            self.assertEqual(launch[1], work)
            self.assertEqual(launch[3:12], ('agent', 'launch', '--agent', 'antigravity', '--surface', 'chat',
                                            '--worktree', 'path:' + str(work), '--model'))
            self.assertIn('gemini-4-hydrogen-high', launch)
            self.assertEqual(launch[-1], 'task')
            self.assertEqual(cli.call_args.args[3:6], ('agent', 'read', 'orca_session_id:fixture'))

    def test_refuses_shared_orca_workspace_without_starting_agent(self):
        with tempfile.TemporaryDirectory() as folder:
            work = Path(folder) / 'scenario' / 'antigravity-neutral' / 'work'
            work.mkdir(parents=True)
            with patch.object(comply, 'orca_json', return_value={'worktree': {'path': str(ROOT)}}) as cli:
                trace, rc, _ = comply.run_antigravity('fake_orca', str(work), 'task', None, 20)
            self.assertEqual(rc, 1)
            self.assertIn('refusing a shared workspace', comply.run_error(trace, []))
            self.assertEqual(cli.call_count, 1)

    def test_orca_accepts_delivered_and_requires_a_delivery_receipt(self):
        with tempfile.TemporaryDirectory() as folder:
            work = Path(folder).resolve() / 'scenario' / 'antigravity-neutral' / 'work'
            work.mkdir(parents=True)
            for outcome in ('delivered', None, 'failed'):
                with self.subTest(outcome=outcome):
                    responses = [
                        {'worktree': {'path': str(work), 'id': 'folder:fixture'}},
                        {'launch': {'worktreeId': 'folder:fixture',
                                    'outcome': {'kind': 'structured', 'handle': 'orca_session_id:fixture'},
                                    'prompt': {'outcome': outcome}}},
                        {'state': 'done', 'lastAssistantMessage': 'final reply'},
                    ]
                    with patch.object(comply, 'orca_json', side_effect=responses) as cli:
                        trace, rc, _ = comply.run_antigravity('fake_orca', str(work), 'task', None, 20)
                    if outcome == 'delivered':
                        self.assertEqual(rc, 0)
                        self.assertEqual(comply.trace_events(trace)[1], 'final reply')
                        self.assertEqual(cli.call_count, 3)
                    else:
                        self.assertEqual(rc, 1)
                        self.assertIn('did not confirm prompt delivery', comply.run_error(trace, []))
                        self.assertEqual(cli.call_count, 2)

    def test_orca_final_uses_assistant_roles_and_skips_non_final_messages(self):
        for role in ('assistant', 'agent', 'model'):
            with self.subTest(role=role):
                entries = [{'sender': role, 'content': [{'type': 'text', 'text': 'final answer'}]},
                           {'role': role, 'phase': 'commentary', 'text': 'progress'},
                           {'role': 'tool', 'text': 'tool result'}, {'role': 'user', 'text': 'user input'}]
                self.assertEqual(comply.orca_answer({'state': {'status': 'done'}, 'entries': entries}), 'final answer')
                self.assertIsNone(comply.orca_answer({'state': 'working', 'entries': entries}))
        self.assertEqual(comply.orca_answer({'state': 'done', 'lastAssistantMessage': {'body': 'final'}}), 'final')
        with self.assertRaisesRegex(RuntimeError, 'shortened'):
            comply.orca_answer({'state': 'done', 'entries': [{'role': 'agent', 'text': 'clip', 'shortened': True}]})

    def test_never_launches_from_registered_parent_when_exact_registration_fails(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder).resolve()
            work = root / 'scenario' / 'antigravity-neutral' / 'work'
            work.mkdir(parents=True)
            parent = {'worktree': {'path': str(root), 'id': 'folder:parent'}}
            with patch.object(comply, 'orca_json', side_effect=[parent, {}, parent]) as cli:
                trace, rc, _ = comply.run_antigravity('fake_orca', str(work), 'task', None, 20)
            self.assertEqual(rc, 1)
            self.assertIn('exact fixture workspace', comply.run_error(trace, []))
            self.assertEqual(cli.call_count, 3)

    def test_trace_checks_are_na_but_final_and_files_are_graded(self):
        scn = {'checks': [
            {'id': 'trace', 'rule': '', 'type': 'trace', 'pattern': 'anything'},
            {'id': 'tool', 'rule': '', 'type': 'tool_regex_absent', 'pattern': 'anything'},
            {'id': 'progress', 'rule': '', 'type': 'text_regex_absent', 'pattern': 'anything'},
            {'id': 'final', 'rule': '', 'type': 'final_regex_present', 'pattern': 'done'},
            {'id': 'file', 'rule': '', 'type': 'regex_present', 'file': 'fixture.sql', 'pattern': 'SELECT 1'},
        ]}
        with tempfile.TemporaryDirectory() as directory:
            (Path(directory) / 'fixture.sql').write_text('SELECT 1', encoding='utf-8')
            grades = comply.grade(scn, directory, directory, [], 'done', trace_available=False)
            rows = [{'scenario': 'fixture', 'host': 'antigravity', 'level': 'neutral', 'grades': grades, 'timeout': False}]
            path, passed, total = comply.report(rows, directory)
            self.assertEqual([g['ok'] for g in grades], [None, None, None, True, True])
            self.assertEqual((passed, total), (2, 2))
            self.assertIn('n/a', Path(path).read_text(encoding='utf-8'))


class DoctorTests(unittest.TestCase):
    def test_doctor_uses_only_manifest_and_registration_metadata(self):
        def write(folder, name, obj=None):
            path = folder / name
            path.parent.mkdir(exist_ok=True, parents=True)
            path.write_text(json.dumps(obj) if isinstance(obj, dict) else obj or '', encoding='utf-8')

        with tempfile.TemporaryDirectory() as directory, patch.dict(
                os.environ, {'ACE_PROFILE_DIR': '', 'CLAUDE_CONFIG_DIR': '', 'CODEX_HOME': ''}):
            home = Path(directory)
            repo = home / 'repo'
            claude_home, codex_home, ag_home = home / '.claude', home / '.codex', home / '.gemini/config'
            local_claude = home / 'installed-claude'
            local_codex = codex_home / 'plugins/cache/gnho-labs/ace/7.0.0'
            local_ag = ag_home / 'plugins/ace'
            hooks = {event: [{'hooks': ['test']}] for event in doctor.HOOK_EVENTS | {'UserPromptSubmit'}}
            codex_hooks = {event: [{'hooks': [{'type': 'command', 'command': 'fixture'}]}] for event in hooks}
            ag_hooks = {event: [{'hooks': ['test']}] for event in doctor.HOOK_EVENTS | {'PreInvocation'}}
            for name in doctor.HOST_MANIFESTS.values():
                write(repo, name, {'version': '7.0.0'})
            write(repo, '.claude-plugin/marketplace.json', {'plugins': [{'name': 'ace', 'version': '7.0.0'}]})
            write(local_claude, doctor.HOST_MANIFESTS['claude'], {'version': '6.7.1'})
            write(claude_home, 'plugins/installed_plugins.json', {'plugins': {doctor.ID: [{'installPath': str(local_claude)}]}})
            write(claude_home, 'settings.json', {'enabledPlugins': {doctor.ID: True}})
            write(local_claude, 'hooks/hooks.json', {'hooks': hooks})
            write(local_codex, doctor.HOST_MANIFESTS['codex'], {'version': '7.0.0', 'hooks': './hooks/codex-hooks.json'})
            write(local_codex, 'hooks/codex-hooks.json', {'hooks': codex_hooks})
            trust = ''.join(f'[hooks.state."{key}"]\ntrusted_hash = "{digest}"\n'
                            for key, digest in doctor.codex_declarations(local_codex, 'hooks/codex-hooks.json'))
            write(codex_home, 'config.toml', '[plugins."ace@gnho-labs"]\nenabled = true\n'
                  '[features]\ncodex_hooks = true\n' + trust)
            write(ag_home, 'config.json', {'plugins': {'ace': {'enabled': False}}})
            write(local_ag, doctor.HOST_MANIFESTS['antigravity'], {'version': '7.0.0'})
            write(local_ag, 'hooks.json', {'ace-synthetic': ag_hooks})
            write(claude_home, 'ace/profile/profile.json', {})
            write(claude_home, 'ace/lessons/sql.md')
            result = doctor.inspect(repo, home)
            self.assertFalse(result['hosts']['claude']['matches_repo'])
            self.assertTrue(result['hosts']['codex']['hooks_registered'])
            self.assertEqual(result['hosts']['codex']['recorded_trust_entries'], len(codex_hooks))
            self.assertIn('host activation was not observed', result['hosts']['codex']['detail'])
            self.assertEqual(result['registration_scope'], 'static configuration, not runtime')
            self.assertFalse(result['hosts']['antigravity']['hooks_registered'])
            self.assertTrue(result['profile_present'])
            self.assertTrue(result['lessons_present'])
            self.assertTrue(result['hosts']['claude']['hooks_registered'])
            # Force the 3.10 fallback even when the test runs on a newer Python.
            with patch.object(doctor, 'tomllib', None):
                config = ('notes = """\n[features]\nhooks = false\n"""\n'
                          'values = [\n  "other", # comment\n]\n'
                          '[plugins."ace@gnho-labs"]\nenabled = true # comment\n'
                          '[features]\nhooks = true\n' + trust)
                write(codex_home, 'config.toml', config)
                self.assertTrue(doctor.codex(codex_home)['hooks_registered'])
                write(codex_home, 'config.toml', config.replace('hooks = true', 'hooks = false'))
                self.assertFalse(doctor.codex(codex_home)['hooks_registered'])
                self.assertIn('is disabled', doctor.codex(codex_home)['detail'])
                write(codex_home, 'config.toml', config + '\nenabled = false\n')
                self.assertFalse(doctor.codex(codex_home)['hooks_registered'])
                write(codex_home, 'config.toml', config + '\ntrusted_hash = "duplicate"\n')
                self.assertFalse(doctor.codex(codex_home)['hooks_registered'])
                self.assertIn('could not be read or parsed', doctor.codex(codex_home)['detail'])
                write(codex_home, 'config.toml', config + "\n[plugins.'ace@gnho-labs']\n")
                self.assertFalse(doctor.codex(codex_home)['hooks_registered'])
                self.assertIn('could not be read or parsed', doctor.codex(codex_home)['detail'])
                write(codex_home, 'config.toml', config + '\n[[fixture]]\n[fixture.options]\nflag = true\n'
                      '[[fixture]]\n[fixture.options]\nflag = false\n')
                self.assertTrue(doctor.codex(codex_home)['hooks_registered'])
            write(claude_home, 'settings.json', {})
            write(ag_home, 'config.json', {})
            self.assertTrue(doctor.claude(claude_home)['hooks_registered'])
            self.assertTrue(doctor.antigravity(ag_home)['hooks_registered'])
            write(ag_home, 'config.json', {'plugins': {'ace': {'disabled': True}}})
            self.assertFalse(doctor.antigravity(ag_home)['hooks_registered'])
            write(ag_home, 'config.json', {})
            write(local_ag, 'hooks.json', {'ace-synthetic': {'enabled': False, **ag_hooks}})
            self.assertFalse(doctor.antigravity(ag_home)['hooks_registered'])
            older = local_codex.with_name('6.7.1')
            newer = local_codex.with_name('7.10.0')
            local = local_codex.with_name('local')
            for folder, v in ((older, '6.7.1'), (newer, '7.10.0')):
                write(folder, doctor.HOST_MANIFESTS['codex'], {'version': v})
            self.assertEqual(doctor.codex(codex_home)['version'], '7.10.0')
            write(local, doctor.HOST_MANIFESTS['codex'], {'version': '5.0.0'})
            self.assertEqual(doctor.codex(codex_home)['version'], '5.0.0')


class MCPDescriptionTests(unittest.TestCase):
    def test_contract_match_description_warns_against_runtime_claim(self):
        request = {'jsonrpc': '2.0', 'id': 1, 'method': 'tools/list'}
        process = subprocess.run([sys.executable, '-B', str(ROOT / 'mcp/ace_mcp.py')],
                                 input=json.dumps(request) + '\n', capture_output=True,
                                 encoding='utf-8', check=True)
        tools = json.loads(process.stdout)['result']['tools']
        desc = next(tool['description'] for tool in tools if tool['name'] == 'contract_diff')
        self.assertIn('match: static', desc)
        self.assertIn('not proof a save works', desc)


class RepositoryDocsTests(unittest.TestCase):
    def test_publication_cleanup_and_comply_skill_contracts(self):
        docs = lambda name: (ROOT / name).read_text(encoding='utf-8')
        instructions = docs('AGENTS.md')
        self.assertNotIn('runtime-cleanup', instructions)
        self.assertIn('skills/work/references/files.md#cleanup', instructions)
        self.assertIn('## Cleanup', docs('skills/work/references/files.md'))
        contributing = docs('CONTRIBUTING.md')
        self.assertIn('without asking at each step', contributing)
        self.assertIn('Commit customer project sources and `.sql` files only when the user says so.', contributing)
        skill = docs('skills/comply/SKILL.md')
        frontmatter = skill.split('\n---', 1)[0]
        self.assertIn('Antigravity', frontmatter)
        # metadata.version is read by nothing; the reply-language and precedence lines live in work and the bootstrap
        for path in sorted((ROOT / 'skills').glob('*/SKILL.md')):
            with self.subTest(skill=path.parent.name):
                text = path.read_text(encoding='utf-8')
                self.assertNotIn('metadata:', text.split('\n---', 1)[0])
                if path.parent.name != 'work':
                    self.assertNotIn('Precedence: user instruction', text)
                    self.assertNotIn('Reply to the user in Korean', text)


if __name__ == '__main__':
    unittest.main()
