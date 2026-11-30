"""ACE 7.0.1 Stop check: task type per object, report contract, execution evidence, small change, siblings."""
import json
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
import ace_stop_check as stop  # noqa: E402

TABLE = '결론: 됐다\n| # | 지시(사용자 말) | 상태 | 위치·증거 |\n| ① | 조건 추가 | 완료 | fixture.sql:3 |'
SKIP = '실행 검증: 하지 않음 - 가짜 이벤트'
OLD_SP = ('CREATE PROCEDURE SP_FIXTURE_SELECT\nAS\nSELECT X\nFROM DBO.FIXTURE_T (NOLOCK)\nWHERE X IS NULL;\n')


class Base(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.dir = Path(directory.name)

    def turn(self, name, text, request='고쳐', original=None, added=False, skills=('sql',), finals=(SKIP,),
             host='claude'):
        path = self.dir / name
        path.write_text(text, encoding='utf-8')
        turn = hosts.Turn()
        turn.host = host
        turn.skills = set(skills)
        turn.docs = set(skills)
        turn.request = request
        turn.finals = list(finals)
        turn.add_write(str(path), text, original=original, added=added)
        return turn


class TaskTypeTests(Base):
    def write(self, name='fixture.sql', added=False):
        path = self.dir / name
        if not path.exists():
            path.write_text(OLD_SP, encoding='utf-8')
        return {'path': str(path), 'body': '', 'added': added, 'original': OLD_SP}

    def test_request_fallback_honors_negation_narrow_cleanup_and_requested_changes(self):
        w = self.write()
        cases = {
            '주석 정리해줘': 'targeted',
            '재작성하지 말고 한 줄만 고쳐': 'targeted',
            '새로 만들지 말고 기존 SP 고쳐': 'targeted',
            '들여쓰기가 이상한데 조건 하나만 추가해': 'targeted',
            '이 조건만 고쳐, 기존 결과가 바뀌면 안 돼': 'targeted',
            '안 쓰는 변수만 정리해': 'targeted',
            '분기 하나 새로 만들어': 'targeted',
            '정리는 하지 마. 조건만 바꿔': 'targeted',
            '서식만 정리해줘': 'format-only',
            '결과가 바뀌면 안 돼': 'format-only',
            '들여쓰기만 고쳐줘': 'format-only',
            '정리해줘': 'rewrite',
            '우리 스타일로': 'rewrite',
            '다시 짜줘': 'rewrite',
        }
        for request, expected in cases.items():
            with self.subTest(request=request):
                self.assertEqual(stop.task_type(request, w), expected)

    def test_mixed_request_classifies_each_object_by_its_kind(self):
        request = '새 조회 SP는 우리 스타일로 정리해줘. 호출 화면은 인자 하나만 고쳐.'
        self.assertEqual(stop.task_type(request, self.write('fixture.sql')), 'rewrite')
        screen = self.dir / 'XX100100.cs'
        screen.write_text('class X {}', encoding='utf-8')
        self.assertEqual(stop.task_type(request, {'path': str(screen), 'added': False}), 'targeted')

    def test_contract_type_lines_win_over_the_request(self):
        w = self.write()
        turn = hosts.Turn()
        turn.request = '우리 스타일로 정리해줘'
        for answer, expected in (
                ('지시: ① 정리\n작업 유형: 지정 수정', 'targeted'),
                ('작업 유형: fixture.sql = 동작 보존 정리, XX100100.cs = 지정 수정', 'format-only'),
                ('작업 유형: SP_FIXTURE_SELECT = 지정 수정', 'targeted'),
                ('작업 유형:\n- SP = 동작 보존 정리\n- 화면 = 지정 수정', 'format-only'),
                ('**작업 유형**: targeted', 'targeted'),
                # the template copied as is decides nothing: the request decides
                ('작업 유형: 지정 수정 | 동작 보존 정리 | 규칙에 맞춘 재작성', 'rewrite')):
            with self.subTest(answer=answer):
                turn.answers = [answer]
                self.assertEqual(stop.task_type(turn.request, w, turn), expected)

    def test_new_file_is_rewrite_only_for_a_new_object(self):
        sql = self.dir / 'fixture.sql'
        sql.write_text(OLD_SP + 'SELECT 2;\n', encoding='utf-8')
        w = {'path': str(sql), 'body': '', 'added': True, 'original': None}
        turn = hosts.Turn()
        turn.request = '한 줄만 고쳐. 다른 건 건드리지 마'
        self.assertEqual(stop.task_type(turn.request, w, turn), 'rewrite')
        turn.db = ["EXEC sp_helptext 'SP_FIXTURE_SELECT'"]
        self.assertFalse(stop.new_object(turn, w))
        self.assertEqual(stop.task_type(turn.request, w, turn), 'targeted')
        turn.db = []
        turn.request = '새로 만들지 말고 기존 SP 고쳐'
        self.assertFalse(stop.new_object(turn, w))
        turn.request = '기존 SP 참고해서 새 SP 만들어'
        self.assertTrue(stop.new_object(turn, w))
        sql.write_text(OLD_SP.replace('CREATE', 'ALTER'), encoding='utf-8')
        turn.request = '고쳐'
        self.assertFalse(stop.new_object(turn, w))

    def test_existing_sp_saved_as_new_file_blocks_only_on_contract_or_new_object(self):
        text = OLD_SP + 'SELECT 2;\n'
        turn = self.turn('fixture.sql', text, '한 줄만 고쳐. 다른 건 건드리지 마', added=True, finals=(SKIP, TABLE))
        turn.writes[0]['added'] = True
        turn.db = ["SELECT OBJECT_DEFINITION(OBJECT_ID('SP_FIXTURE_SELECT'))"]
        self.assertEqual(stop.sql_reasons(turn), [])
        self.assertTrue(any('no reliable original' in n for n in turn.notes))
        new = self.turn('fixture.sql', text, '한 줄만 고쳐', added=True)
        new.writes[0]['added'] = True
        self.assertIn('lock hints', stop.sql_reasons(new)[0])


class ReportTests(Base):
    def test_changed_source_needs_the_instruction_table_on_every_host(self):
        text = OLD_SP + 'SELECT 2;\nSELECT 3;\n'
        for host in ('claude', 'codex', 'antigravity'):
            with self.subTest(host=host):
                turn = self.turn('fixture.sql', text, original=OLD_SP, host=host)
                reasons = stop.report_reasons(turn)
                self.assertEqual(len(reasons), 1)
                self.assertIn('No per-instruction report', reasons[0])
                turn.finals.append(TABLE)
                self.assertEqual(stop.report_reasons(turn), [])

    def test_one_line_change_accepts_instruction_and_type_lines(self):
        one = OLD_SP.replace('WHERE X IS NULL;', 'WHERE X = 1;')
        turn = self.turn('fixture.sql', one, original=OLD_SP)
        self.assertTrue(stop.report_reasons(turn))
        turn.answers = ['지시: ① 조건을 X = 1로\n작업 유형: 지정 수정']
        self.assertEqual(stop.report_reasons(turn), [])
        two = self.turn('fixture.sql', one + 'SELECT 4;\n', original=OLD_SP)
        two.answers = ['지시: ① 조건을 X = 1로\n작업 유형: 지정 수정']
        self.assertTrue(stop.report_reasons(two))

    def test_subagent_copy_and_untouched_turns_are_not_asked_for_a_report(self):
        turn = self.turn('fixture.sql', OLD_SP + 'SELECT 2;\n', original=OLD_SP)
        turn.subagent = True
        self.assertEqual(stop.report_reasons(turn), [])
        backup = self.turn('fixture_bak.sql', OLD_SP + 'SELECT 2;\n', original=OLD_SP)
        self.assertEqual(stop.report_reasons(backup), [])

    def test_change_claim_without_any_write_is_blocked(self):
        turn = hosts.Turn()
        turn.request = 'fixture.sql 조건 고쳐줘'
        turn.finals = ['결론: 됐다. 조건을 수정했습니다.']
        self.assertIn('wrote no file', stop.report_reasons(turn)[0])
        for change in ('tools', 'db', 'earlier', 'question'):
            with self.subTest(change=change):
                other = hosts.Turn()
                other.request, other.finals = turn.request, list(turn.finals)
                if change == 'tools':
                    other.tools = ['Agent']
                elif change == 'db':
                    other.db = ['UPDATE FIXTURE_T SET X = 1 WHERE K = 1']
                elif change == 'earlier':
                    other.finals = ['그 조건은 이미 지난 턴에 수정했습니다.']
                else:
                    other.request = '조건 수정했어?'
                self.assertEqual(stop.report_reasons(other), [])

    def test_judge_adds_report_checks_to_file_checks(self):
        turn = self.turn('fixture.sql', OLD_SP + 'SELECT 2;\n', original=OLD_SP)
        self.assertEqual(stop.analyze(turn), [])
        self.assertIn('No per-instruction report', stop.judge(turn)[0])


class EvidenceTests(Base):
    SAVE = 'CREATE PROCEDURE SP_FIXTURE_SAVE\nAS\nUPDATE FIXTURE_T SET X = 2 WHERE K = 1;\n'
    SELECT = 'CREATE PROCEDURE SP_FIXTURE_SELECT\nAS\nSELECT X FROM FIXTURE_T;\n'

    def evidence(self, runs, body=None, request='고쳐', answers=()):
        turn = self.turn('fixture.sql', body or self.SAVE, request, original=body or self.SAVE, finals=(TABLE,))
        turn.answers = list(answers)
        for query, ok in runs:
            turn.add_db([query], ok)
        return stop.sql_reasons(turn)

    def blocked(self, *args, **kwargs):
        return any('No SP execution verification' in r for r in self.evidence(*args, **kwargs))

    def test_query_text_is_not_evidence_only_a_successful_run_of_the_changed_object(self):
        self.assertTrue(self.blocked([('SELECT 1 EXCEPT SELECT 2', True)]))
        self.assertTrue(self.blocked([('BEGIN TRAN; EXEC SP_OTHER; ROLLBACK;', True)]))
        self.assertTrue(self.blocked([('BEGIN TRAN; EXEC SP_FIXTURE_SAVE; ROLLBACK;', False)]))
        self.assertTrue(self.blocked([('BEGIN TRAN; EXEC SP_FIXTURE_SAVE; ROLLBACK;', None)]))
        self.assertFalse(self.blocked([('BEGIN TRAN; EXEC dbo.SP_FIXTURE_SAVE @K = 1; ROLLBACK;', True)]))
        self.assertFalse(self.blocked([('BEGIN TRAN; EXEC #SP_FIXTURE_SAVE_NEW; ROLLBACK;', True)]))

    def test_committed_run_counts_only_in_keep_or_apply_mode(self):
        commit = [('EXEC SP_FIXTURE_SAVE @K = 1', True)]
        self.assertTrue(self.blocked(commit))
        self.assertFalse(self.blocked(commit, request='테스트 DB에 데이터 남겨줘, 보고 싶어'))
        self.assertFalse(self.blocked(commit, answers=['DB: 테스트 데이터 유지 — TEST_ERP']))
        self.assertFalse(self.blocked(commit, request='TEST_ERP에 반영해'))
        self.assertTrue(self.blocked(commit, request='반영하지 말고 확인만 해'))
        self.assertFalse(self.blocked([('EXEC SP_FIXTURE_SELECT', True)], body=self.SELECT))

    def test_tool_results_are_read_on_claude_and_codex(self):
        sql = 'BEGIN TRAN; EXEC SP_FIXTURE_SAVE; ROLLBACK;'
        for output, ok in (('{"rows": []}', True), ('Msg 208, Level 16, State 1 Invalid object name', False),
                           ('{"error": "timeout"}', False)):
            with self.subTest(output=output):
                claude = [
                    {'type': 'user', 'message': {'content': '확인해'}},
                    {'type': 'assistant', 'message': {'content': [
                        {'type': 'tool_use', 'id': 'q1', 'name': 'mcp__mssql_TEST__run_sql_query',
                         'input': {'query': sql}}]}},
                    {'type': 'user', 'message': {'content': [
                        {'type': 'tool_result', 'tool_use_id': 'q1', 'content': output}]}}]
                self.assertEqual(hosts.claude_turn(claude, {}).db_runs, [{'query': sql, 'ok': ok}])
                response = lambda **p: {'type': 'response_item', 'payload': p}
                codex = [response(type='function_call', name='mcp__mssql_TEST__run_sql_query', call_id='c1',
                                  arguments=json.dumps({'query': sql})),
                         response(type='function_call_output', call_id='c1', output=output)]
                self.assertEqual(hosts.codex_turn(codex, {}).db_runs, [{'query': sql, 'ok': ok}])
        missing = [{'type': 'assistant', 'message': {'content': [
            {'type': 'tool_use', 'id': 'q1', 'name': 'mcp__mssql_TEST__run_sql_query', 'input': {'query': sql}}]}}]
        self.assertEqual(hosts.claude_turn(missing, {}).db_runs, [{'query': sql, 'ok': None}])


class SmallChangeAndSkillTests(Base):
    CODE = 'class Form1\n{\n    void Run()\n    {\n        Load();\n    }\n}\n'

    def cs(self, new_line, extra='', host='codex'):
        original = self.CODE.replace('{\n    void', '{\n' + extra + '    void')
        text = original.replace('        Load();\n', '        Load();\n' + new_line + '\n')
        turn = self.turn('Form1.cs', text, original=original, skills=(), host=host)
        return stop.small_change(stop.doc_files(turn), turn)

    def test_small_change_is_host_independent_and_ignores_column_keys(self):
        for host in ('claude', 'codex', 'antigravity'):
            with self.subTest(host=host):
                self.assertTrue(self.cs('        if (dr["QTY"] == null) return;', host=host))
        self.assertFalse(self.cs('        lbl.Text = "Total";'))
        self.assertFalse(self.cs('        XtraMessageBox.Show("Saved");'))
        self.assertFalse(self.cs('        var s = "합계";'))

    def test_multiline_strings_count_only_when_the_change_is_inside_one(self):
        other = '    const string Sql = @"SELECT X\n        FROM FIXTURE_T";\n'
        self.assertTrue(self.cs('        if (dr["QTY"] == null) return;', extra=other))
        original = self.CODE.replace('{\n    void', '{\n' + other + '    void')
        text = original.replace('        FROM FIXTURE_T";', '        FROM FIXTURE_T WHERE X = 1";')
        turn = self.turn('Form1.cs', text, original=original, skills=(), host='codex')
        self.assertFalse(stop.small_change(stop.doc_files(turn), turn))

    def test_erp_does_not_exempt_the_language_skill(self):
        turn = self.turn('fixture.sql', OLD_SP + 'SELECT 2;\n', original=OLD_SP, skills=('erp',))
        reasons = stop.doc_reasons(turn)
        self.assertIn('sql', reasons[0])
        self.assertNotIn('csharp', reasons[0])


class DesignerSiblingTests(Base):
    def test_same_folder_designer_siblings_reach_the_checker(self):
        for name in ('XX100100.Designer.cs', 'XX100200.Designer.cs', 'XX100300_bak.Designer.cs', 'XX100100.cs'):
            (self.dir / name).write_text('partial class X {}', encoding='utf-8')
        target = str(self.dir / 'XX100100.Designer.cs')
        self.assertEqual(stop.designer_siblings(target), [str(self.dir / 'XX100200.Designer.cs')])
        self.assertEqual(stop.designer_siblings(str(self.dir / 'XX100100.cs')), [])
        turn = self.turn('XX100100.Designer.cs', 'partial class X { }', original='partial class X {}',
                         skills=('csharp',))
        ck = stop.checker('csharp', 'check_designer')
        with patch.object(ck, 'run', return_value=([], 'mode')) as run:
            self.assertEqual(stop.csharp_reasons(turn), [])
        self.assertEqual(run.call_args.kwargs['siblings'], [str(self.dir / 'XX100200.Designer.cs')])

        def old_run(path, orig_text=None):
            return [], 'mode'
        with patch.object(ck, 'run', side_effect=old_run):
            self.assertEqual(stop.csharp_reasons(turn), [])


class AntigravityReportTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.folder = Path(directory.name)
        self.base = {'conversationId': 'fixture', 'workspacePaths': [directory.name], 'lastUserInput': '조건 고쳐',
                     'transcriptPath': str(self.folder / 'transcript.jsonl')}
        for mock in (patch.object(ag, '_ag_state_path', return_value=str(self.folder / 'state.json')),
                     patch.object(ag, 'save_work_state')):
            mock.start()
            self.addCleanup(mock.stop)

    def test_contract_in_an_earlier_step_and_successful_runs_reach_the_stop(self):
        path = self.folder / 'fixture.sql'
        path.write_text(OLD_SP, encoding='utf-8')
        edit = {**self.base, 'toolCall': {'id': 't1', 'name': 'edit_file', 'args': {
            'Path': path.name, 'Target': 'WHERE X IS NULL;', 'Replacement': 'WHERE X = 1;'}}}
        ag.remember_whole_write(edit)
        path.write_text(OLD_SP.replace('WHERE X IS NULL;', 'WHERE X = 1;'), encoding='utf-8')
        ag.antigravity('PostToolUse', edit, stop.judge)
        run = {**self.base, 'toolCall': {'id': 't2', 'name': 'call_mcp_tool', 'args': {
            'ServerName': 'mssql_TEST_ERP', 'ToolName': 'run_sql_query',
            'Arguments': {'Query': 'BEGIN TRAN; EXEC SP_FIXTURE_SELECT; ROLLBACK;'}}}}
        ag.antigravity('PostToolUse', run, stop.judge)
        rows = [{'type': 'USER_INPUT', 'content': '조건 고쳐'},
                {'type': 'PLANNER_RESPONSE', 'source': 'MODEL', 'status': 'DONE',
                 'content': '지시: ① 조건 고쳐\n작업 유형: 지정 수정', 'tool_calls': [{'name': 'edit_file'}]},
                {'type': 'PLANNER_RESPONSE', 'source': 'MODEL', 'status': 'DONE', 'content': '결론: 됐다'}]
        Path(self.base['transcriptPath']).write_text('\n'.join(map(json.dumps, rows)), encoding='utf-8')
        captured = []

        def judge(turn):
            turn.skills, turn.docs = {'sql'}, {'sql'}
            captured.append(turn)
            return stop.judge(turn)
        result = ag.antigravity('Stop', {**self.base, 'fullyIdle': True, 'terminationReason': 'NO_TOOL_CALL'}, judge)
        self.assertEqual(result, {})
        self.assertEqual(captured[0].db_runs[0]['ok'], True)
        self.assertEqual(len(captured[0].answers), 2)


if __name__ == '__main__':
    unittest.main()
