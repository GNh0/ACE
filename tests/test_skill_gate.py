"""Skill gate: the first SQL/C# change of a session without the ACE skills is stopped once. Fake payloads, no DB."""
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'hooks'))
import ace_skill_gate as gate  # noqa: E402


def assistant(*uses):
    return {'type': 'assistant', 'message': {'role': 'assistant', 'content': [
        {'type': 'tool_use', 'name': n, 'input': i} for n, i in uses]}}


def codex_read(path):
    return {'type': 'response_item', 'payload': {'type': 'function_call', 'name': 'shell',
                                                 'arguments': json.dumps({'command': ['Get-Content', path]})}}


class SkillGateTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.dir = Path(folder.name)
        marker = patch.object(gate, 'MARKER_DIR', str(self.dir / 'markers'))
        marker.start()
        self.addCleanup(marker.stop)
        env = patch.dict(os.environ, {k: '' for k in gate.WORKER_ENV})
        env.start()
        self.addCleanup(env.stop)

    def run_gate(self, records, tool, inp, session='s1'):
        path = self.dir / (session + '.jsonl')
        path.write_text('\n'.join(json.dumps(r) for r in records) + '\n', encoding='utf-8')
        return gate.decide({'tool_name': tool, 'tool_input': inp, 'transcript_path': str(path),
                            'session_id': session, 'cwd': str(self.dir / 'project')}, 'claude')

    def test_verified_root_needs_no_ace_folder_name(self):
        root = self.dir / 'plugin folder'
        skill = root / 'skills/sql/SKILL.md'
        for path in (skill, root / 'skills/work/SKILL.md'):
            path.parent.mkdir(parents=True)
            path.touch()
        records = [codex_read(str(skill))]
        self.assertEqual(gate.session_skills(records, None), set())
        (root / 'hooks').mkdir()
        (root / 'hooks/ace_stop_check.py').touch()
        self.assertEqual(gate.session_skills(records, None), {'sql'})
        self.assertEqual(gate.session_skills([assistant(('Read', {'file_path': str(skill)}))], None), {'sql'})

    def test_needs_come_from_the_tool_call(self):
        self.assertEqual(gate.needed({'tool_name': 'Edit', 'tool_input': {'file_path': 'C:/p/FrmA.cs'}}),
                         {'work', 'csharp'})
        self.assertEqual(gate.needed({'tool_name': 'mcp__mssql_TEST_ERP__mssql_run_sql_query',
                                      'tool_input': {'query': 'ALTER PROCEDURE SP_A AS SELECT 1'}}), {'work', 'sql'})
        self.assertEqual(gate.needed({'tool_name': 'mcp__mssql_TEST_ERP__mssql_run_sql_query',
                                      'tool_input': {'query': 'SELECT 1 FROM XX100T'}}), set())
        self.assertEqual(gate.needed({'tool_name': 'Read', 'tool_input': {'file_path': 'C:/p/FrmA.cs'}}), set())
        self.assertEqual(gate.needed({'tool_name': 'Edit', 'tool_input': {'file_path': 'C:/p/notes.md'}}), set())
        patch_text = '*** Begin Patch\n*** Update File: sp_A.sql\n@@\n-x\n+y\n*** End Patch'
        self.assertEqual(gate.needed({'tool_name': 'apply_patch', 'tool_input': {'command': patch_text},
                                      'cwd': 'C:/p'}), {'work', 'sql'})
        self.assertEqual(gate.needed({'tool_name': 'PowerShell',
                                      'tool_input': {'command': 'Set-Content -Path C:/p/sp_A.sql -Value x'}}),
                         {'work', 'sql'})

    def test_powerbuilder_sources_need_pb(self):
        self.assertEqual(gate.needed({'tool_name': 'Edit', 'tool_input': {'file_path': 'C:/p/w_order.srw'}}),
                         {'work', 'pb'})
        for ext in ('srw', 'sru', 'srd', 'srf', 'srm', 'sra', 'srs', 'srj', 'srq', 'srp'):
            with self.subTest(ext=ext):
                self.assertEqual(gate.needed({'tool_name': 'PowerShell', 'tool_input': {
                    'command': 'Set-Content -Path C:/p/export/d_list.%s -Value x' % ext}}), {'work', 'pb'})
        self.assertEqual(gate.needed({'tool_name': 'PowerShell', 'tool_input': {
            'command': 'Set-Content -Path C:/p/notes.srx -Value x'}}), set())
        self.assertIn('SQL, C# or PowerBuilder change', gate.message(['pb', 'work']))

    def test_first_change_without_skills_is_stopped_once(self):
        records = [assistant(('Read', {'file_path': 'C:/p/FrmA.cs'}))]
        reason = self.run_gate(records, 'Edit', {'file_path': 'C:/p/FrmA.cs'})
        self.assertIn('csharp', reason)
        self.assertIn('work', reason)
        self.assertIsNone(self.run_gate(records, 'Edit', {'file_path': 'C:/p/FrmA.cs'}))  # never deadlocks
        self.assertIn('sql', self.run_gate(records, 'Edit', {'file_path': 'C:/p/sp_A.sql'}))  # a new skill asks once

    def test_loaded_skills_pass_on_every_host(self):
        claude = [assistant(('Skill', {'skill': 'ace:work'}), ('Skill', {'skill': 'ace:csharp'}))]
        self.assertIsNone(self.run_gate(claude, 'Edit', {'file_path': 'C:/p/FrmA.cs'}, 'claude'))
        codex = [codex_read('C:/Users/u/.codex/plugins/cache/gnho-labs/ace/7.0.6/skills/work/SKILL.md'),
                 codex_read('C:/Users/u/.codex/plugins/cache/gnho-labs/ace/7.0.6/skills/sql/SKILL.md')]
        self.assertIsNone(self.run_gate(codex, 'Edit', {'file_path': 'C:/p/sp_A.sql'}, 'codex'))

    def test_a_compaction_asks_for_the_skills_again(self):
        loaded = assistant(('Skill', {'skill': 'ace:work'}), ('Skill', {'skill': 'ace:csharp'}))
        boundary = {'type': 'system', 'subtype': 'compact_boundary', 'content': 'Conversation compacted'}
        edit = {'file_path': 'C:/p/FrmA.cs'}
        self.assertIsNone(self.run_gate([loaded], 'Edit', edit, 'long'))
        gate.reset('long')  # PreCompact
        reason = self.run_gate([loaded, boundary], 'Edit', edit, 'long')
        self.assertIn('csharp', reason)
        self.assertIn('work', reason)
        self.assertIsNone(self.run_gate([loaded, boundary, loaded], 'Edit', edit, 'long2'))
        self.assertEqual(gate.session_skills([loaded, {'type': 'compacted'}], None), set())  # Codex record

    def test_ace_development_and_workers_pass(self):
        self.assertEqual(gate.needed({'tool_name': 'Write', 'tool_input': {
            'file_path': str(ROOT / 'comply' / 'scenarios' / 'x' / 'sp_A.sql')}}), set())
        with patch.dict(os.environ, {'ACE_DISPATCH_CHILD': '1'}):
            self.assertIsNone(self.run_gate([], 'Edit', {'file_path': 'C:/p/FrmA.cs'}, 'worker'))

    def test_a_hook_blocked_edit_is_not_a_write(self):
        import ace_hosts
        blocked = ('PreToolUse:Edit hook error: [python -B hooks/ace_skill_gate.py --host claude]: [ACE] Load the ACE '
                   'skills before this SQL, C# or PowerBuilder change: csharp, work')
        self.assertIs(ace_hosts.write_ok(blocked), False)
        self.assertIs(ace_hosts.write_ok('The file C:/p/FrmA.cs has been updated.'), True)

    def test_antigravity_reads_the_session_state(self):
        import ace_antigravity as ag
        event = {'conversationId': 'c1', 'toolCall': {'name': 'write_to_file', 'args': {'TargetFile': 'C:/p/FrmA.cs'}},
                 'workspacePaths': ['C:/p']}
        with patch.object(ag, 'load', return_value={'skills': ['work']}):
            self.assertIn('csharp', gate.decide_antigravity(event))
        with patch.object(ag, 'load', return_value={'skills': ['work', 'csharp']}):
            event['conversationId'] = 'c2'
            self.assertIsNone(gate.decide_antigravity(event))


if __name__ == '__main__':
    unittest.main()
