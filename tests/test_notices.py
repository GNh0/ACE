"""Host parity and notices: rule documents read before the first write on Codex, the previous-change condition on
Antigravity, review/sibling/type notices and the session corrections. Fake payloads only, no database."""
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'hooks'))
import ace_antigravity as ag  # noqa: E402
import ace_hosts as hosts  # noqa: E402
import ace_state  # noqa: E402
import ace_stop_check as stop  # noqa: E402

OLD_SP = 'CREATE PROCEDURE SP_FIXTURE_SELECT\nAS\nSELECT X\nFROM FIXTURE_T\nWHERE X IS NULL;\n'


def response(**payload):
    return {'type': 'response_item', 'payload': payload}


def user(text):
    return response(type='message', role='user', content=[{'type': 'input_text', 'text': text}])


def patch_call(path):
    body = '*** Begin Patch\n*** Update File: %s\n@@\n-WHERE X IS NULL;\n+WHERE X = 1;\n*** End Patch' % path
    return response(type='custom_tool_call', name='apply_patch', call_id='p1', input=body)


def read_call(path):
    return response(type='function_call', name='shell', call_id='r1',
                    arguments='{"command": ["Get-Content", "%s"]}' % path.replace('\\', '/'))


class CodexDocsBeforeWriteTests(unittest.TestCase):
    def test_a_rule_file_read_after_the_first_write_does_not_count(self):
        style = 'C:/plugins/ace/skills/sql/references/style.md'
        before = [user('fixture.sql 조건 고쳐'), read_call(style), patch_call('fixture.sql')]
        after = [user('fixture.sql 조건 고쳐'), patch_call('fixture.sql'), read_call(style)]
        self.assertEqual(hosts.codex_turn(before, {'cwd': 'C:/work'}).docs_before_write, {'sql'})
        turn = hosts.codex_turn(after, {'cwd': 'C:/work'})
        self.assertEqual(turn.docs_before_write, set())
        self.assertIn('sql', turn.docs)


    def test_obsolete_records_count_as_neither_skills_nor_docs(self):
        for path in ('C:/plugins/ace/skills/sql/references/lessons.md', 'skills/sql/references/lessons-checked.md',
                     'C:/Users/u/.claude/ace/lessons/sql.md'):
            turn = hosts.codex_turn([read_call(path)], {'cwd': str(ROOT)})
            self.assertEqual((turn.skills, turn.docs, turn.docs_before_write), (set(), set(), set()))


class AntigravityPreviousChangeTests(unittest.TestCase):
    def test_only_a_change_or_a_run_with_a_result_counts(self):
        cases = (({'writes': [{'ok': False}]}, False), ({'db_runs': [{'ok': None}]}, False),
                 ({'writes': [{'ok': True}]}, True), ({'db_runs': [{'ok': True}]}, True), ({'shell_edit': True}, True))
        for state, expected in cases:
            with self.subTest(state=state):
                new = ag.current_request({'lastUserInput': '다음'}, {'request': '이전', **state})
                self.assertIs(new['previous_edit'], expected)


class NoticeTests(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.dir = Path(self.folder.name)

    def turn(self, answers=(), added=False, skills=('work', 'sql')):
        path = self.dir / 'fixture.sql'
        text = OLD_SP + 'SELECT 2;\n'
        path.write_text(text, encoding='utf-8')
        turn = hosts.Turn()
        turn.skills, turn.docs = set(skills), set(skills)
        turn.answers = list(answers)
        turn.finals = ['실행 검증: 하지 않음 - 가짜 이벤트']
        turn.add_write(str(path), text, original=None if added else OLD_SP, added=added)
        return turn

    def test_missing_type_review_and_sibling_are_notices(self):
        turn = self.turn(added=True)
        files = stop.doc_files(turn)
        notes = stop.type_notes(turn, files) + stop.work_notes(turn, files)
        self.assertEqual(stop.type_notes(turn, files), [])  # a new object is a rewrite, not an assumption
        self.assertTrue(any('fresh-eyes review' in n for n in notes))
        self.assertTrue(any('형제 파일' in n for n in notes))
        self.assertTrue(any('배정:' in n for n in notes))
        done = self.turn(['작업 유형: 재작성\n형제 파일: SP_FIXTURE_LIST.sql → 따른 점: 머리말\n'
                          '배정: 여기 — 사용량 claude 11% · codex 7% · agy 2%, 맥락 필요'], added=True,
                         skills=('work', 'sql', 'review'))
        self.assertEqual(stop.work_notes(done, stop.doc_files(done)), [])

    def test_an_assignment_line_without_usage_numbers_is_noted(self):
        turn = self.turn(['배정: 여기 (작은 작업)'], added=True)
        self.assertTrue(any('배정:' in n for n in stop.work_notes(turn, stop.doc_files(turn))))

    def test_a_routed_worker_needs_no_assignment_line(self):
        with patch.dict(os.environ, {'ACE_DISPATCH_CHILD': '1'}):
            turn = self.turn(added=True)
            self.assertFalse(any('배정:' in n for n in stop.work_notes(turn, stop.doc_files(turn))))

    def test_existing_object_without_a_type_line_is_checked_as_targeted(self):
        turn = self.turn()
        self.assertIn('지정 수정', stop.type_notes(turn, stop.doc_files(turn))[0])
        turn.answers = ['작업 유형: 지정 수정']
        self.assertEqual(stop.type_notes(turn, stop.doc_files(turn)), [])

    def test_corrections_replace_count_and_keep_newest_whole_rules(self):
        with patch.object(ace_state, 'LESSONS_DIR', str(self.dir)):
            old = '### entry (2026-01-01, A)\n- Mistake: private\n- Rule: Keep\n  keys.\n- Scope: all\n- Evidence: private\n'
            (self.dir / 'sql.md').write_text('# SQL\n' + old * 11, encoding='utf-8-sig')
            text = ace_state.corrections()
            self.assertEqual(text.count('- Keep keys. (2026-01-01, all)'), 11)
            self.assertNotIn('private', text)
            self.assertNotIn('consolidation', text)
            (self.dir / 'work.md').write_text('- Keep ' + '가' * 1750 + ' (2026-10-01, all)\n', encoding='utf-8')
            (self.dir / 'pb.md').write_text('- Keep names. (2026-11-01, A)\n', encoding='utf-8')
            text = ace_state.corrections()
            self.assertLessEqual(len(text), 2000)
            self.assertIn('Keep names.', text.splitlines()[2])
            self.assertEqual(text.count('가'), 1750)
            self.assertEqual(text.count('More corrections did not fit'), 1)
            self.assertNotIn('consolidation', text)
        with patch.object(ace_state, 'LESSONS_DIR', os.path.join(str(self.dir), 'missing')):
            self.assertEqual(ace_state.corrections(), '')

    def test_correction_variants_and_legacy_headings(self):
        with patch.object(ace_state, 'LESSONS_DIR', str(self.dir)):
            text = ('- Keep dates. (2026-01-01, all)  \r\n- Keep keys.\r\n* Keep names. (2026-01-02, all)\r\n'
                    '# Earlier (2026-01-03, PROJECT_A)\r\n- **Rule:** Preserve rows.\r\n- **Evidence:** private\r\n'
                    '#### Next (2026-01-04, PROJECT_A)\r\n* **Rule**: Preserve order.\r\n* Scope: all\r\n'
                    '# Last (2026-01-05, all)\r\n**Rule:** Preserve\r\n  spacing.\r\n**Mistake:** private\r\n')
            (self.dir / 'sql.md').write_bytes(text.encode())
            (self.dir / 'pb.md').write_bytes(b'\xff')
            output = ace_state.corrections()
            for line in ('Keep dates. (2026-01-01, all)', 'Keep keys.', 'Keep names. (2026-01-02, all)',
                         'Preserve rows. (2026-01-03, PROJECT_A)', 'Preserve order. (2026-01-04, all)',
                         'Preserve spacing. (2026-01-05, all)'):
                self.assertIn('- ' + line, output.splitlines())
            self.assertNotIn('private', output)

    def test_legacy_entries_keep_only_rules_and_tool_skills_are_read(self):
        with patch.object(ace_state, 'LESSONS_DIR', str(self.dir)):
            (self.dir / 'csharp.md').write_text(
                '## Field list (2026-12-16, PROJECT_A)\n- Wrong: private wrong\n- Right: Copy the caller source.\n'
                '- Also: Set fonts in Shown.\n## Undated\n- 상황: private situation\n- 규칙: Use the script.\n',
                encoding='utf-8')
            (self.dir / 'dbhub.md').write_text('- Roles come from settings. (2026-12-11, all)\n', encoding='utf-8')
            (self.dir / 'dispatch.md').write_text('- Triage findings first. (2026-12-18, all)\n', encoding='utf-8')
            lines = ace_state.corrections().splitlines()
            self.assertNotIn('private', '\n'.join(lines))
            self.assertIn('- Copy the caller source. (2026-12-16, PROJECT_A)', lines)
            self.assertIn('- Also: Set fonts in Shown. (2026-12-16, PROJECT_A)', lines)
            self.assertIn('- Roles come from settings. (2026-12-11, all)', lines)
            self.assertIn('- Triage findings first. (2026-12-18, all)', lines)
            self.assertEqual(lines[-1], '- Use the script.')  # undated entries never outrank dated ones

    def test_state_headings_describe_attempts(self):
        text = ace_state.render('PROJECT_A', [], ['x.sql'], ['SP_A'])
        self.assertIn('Attempted file edits', text)
        self.assertIn('Attempted procedure changes', text)
        self.assertIn('verify outcomes', text)
        self.assertNotIn('created or updated in the database', text)

    def test_all_session_starts_deliver_the_same_corrections(self):
        import ace_ag_context
        with patch.object(ace_state, 'LESSONS_DIR', str(self.dir)), patch.object(ace_state, 'STATE_DIR', str(self.dir)):
            rule = '- Keep names. (2026-11-01, A)'
            (self.dir / 'erp.md').write_text(rule, encoding='utf-8')
            (self.dir / 'other.md').write_text('- Ignore. (2026-12-01, all)', encoding='utf-8')
            text = ace_state.bootstrap(str(self.dir))
            self.assertIn(rule, text)
            self.assertEqual(text.count('precedence 2'), 1)
            self.assertNotIn('Ignore.', text)
            for host in ('claude', 'codex'):
                with patch('ace_io.event', return_value={'cwd': str(self.dir)}), patch('ace_io.context') as emit:
                    ace_state.main(['SessionStart', '--host', host])
                    emit.assert_called_once_with('SessionStart', text)
            for event in ({'cwd': str(self.dir)}, {}):
                self.assertEqual(ace_ag_context.session_start(event), [text])

    def test_saved_hash_from_the_verify_report_query(self):
        query = ("SELECT A.NAME\n     , CONVERT(VARCHAR(64), HASHBYTES('SHA2_256', TRIM(CHAR(32) + CHAR(9) + CHAR(10)\n"
                 "  FROM REPLACE(B.DEFINITION, CHAR(13), ''))), 2) AS DBHASH\nFROM SYS.OBJECTS A\n"
                 "        INNER JOIN SYS.SQL_MODULES B\n                ON A.OBJECT_ID = B.OBJECT_ID\n"
                 "WHERE A.NAME = 'sp_XX000100_SAVE';")
        digest = 'ab12' * 16
        records = [{'type': 'assistant', 'message': {'role': 'assistant', 'content': [
                       {'type': 'tool_use', 'id': 't1', 'name': 'mcp__mssql_TEST_ERP__mssql_run_sql_query',
                        'input': {'query': query}}]}},
                   {'type': 'user', 'message': {'role': 'user', 'content': [
                       {'type': 'tool_result', 'tool_use_id': 't1',
                        'content': '[{"NAME":"sp_XX000100_SAVE","DBHASH":"%s"}]' % digest}]}}]
        self.assertIn('- sp_XX000100_SAVE = %s' % digest.upper(), ace_state.build(records, 'C:/p'))
        old = "SELECT LEFT(CONVERT(VARCHAR(64), HASHBYTES('SHA2_256', OBJECT_DEFINITION(OBJECT_ID('SP_FIXTURE_SAVE'))), 2), 16) AS H"
        records[0]['message']['content'][0]['input'] = {'query': old}
        records[1]['message']['content'][0]['content'] = '[{"H":"0123456789ABCDEF"}]'
        self.assertIn('- SP_FIXTURE_SAVE = 0123456789ABCDEF', ace_state.build(records, 'C:/p'))
        records[1]['message']['content'][0]['content'] = '[{"H":"0123456789ABC"}]'  # too short: not a hash
        self.assertIn('## Last observed SP definition hashes\n\n- None', ace_state.build(records, 'C:/p'))


if __name__ == '__main__':
    unittest.main()
