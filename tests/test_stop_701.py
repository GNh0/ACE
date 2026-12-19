"""ACE 7.0.1 Stop check: task type per object, report, execution evidence, small change, siblings, false blocks."""
import json
from pathlib import Path
import re
import shutil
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

    def test_judge_reuses_one_snapshot_only_until_it_returns(self):
        import difflib
        turn = self.turn('fixture.cs', 'int x = 1;', original='int x = 0;', skills=())
        with patch.object(hosts, 'read_file', wraps=hosts.read_file) as read, \
                patch('difflib.unified_diff', wraps=difflib.unified_diff) as diff:
            self.assertFalse(stop.judge(turn))
            self.assertEqual((read.call_count, diff.call_count), (1, 1))
            (self.dir / 'fixture.cs').write_text('label.Text = "A";', encoding='utf-8')
            self.assertTrue(stop.judge(turn))
            self.assertEqual((read.call_count, diff.call_count), (2, 2))

    def test_profile_is_read_once_per_judge(self):
        def check(turn):
            stop.is_framework(turn.writes)
            stop.is_framework(turn.writes)
            return []
        turn = self.turn('fixture.cs', 'int x;', skills=())
        (self.dir / 'profile.json').write_text('{}', encoding='utf-8')
        with patch.dict('os.environ', ACE_PROFILE_DIR=str(self.dir)), patch.object(stop, 'analyze', check), \
                patch('json.load', wraps=json.load) as load:
            for count in (1, 2):
                stop.judge(turn)
                self.assertEqual(load.call_count, count)

    def test_the_request_never_decides_the_type(self):
        w = self.write()
        turn = hosts.Turn()
        for request in ('주석 정리해줘', '서식만 정리해줘', '결과가 바뀌면 안 돼', '우리 스타일로', '다시 짜줘'):
            with self.subTest(request=request):
                turn.request = request
                self.assertEqual(stop.task_type(turn, w), 'targeted')

    def test_agent_type_line_settles_the_object_else_targeted(self):
        w = self.write()
        turn = hosts.Turn()
        turn.request = '조건 하나 고쳐'
        for answer, expected in (
                ('지시: ① 정리\n작업 유형: 규칙에 맞춘 재작성', 'rewrite'),
                ('작업 유형: fixture.sql = 동작 보존 정리, XX100100.cs = 지정 수정', 'format-only'),
                ('작업 유형: SP_FIXTURE_SELECT = 재작성', 'rewrite'),
                ('작업 유형:\n- SP = 동작 보존 정리\n- 화면 = 지정 수정', 'format-only'),
                ('**작업 유형**: targeted', 'targeted'),
                # the template copied as is decides nothing: targeted
                ('작업 유형: 지정 수정 | 동작 보존 정리 | 규칙에 맞춘 재작성', 'targeted')):
            with self.subTest(answer=answer):
                turn.answers = [answer]
                self.assertEqual(stop.task_type(turn, w), expected)
        # rvb-stop: "A는 정리, 나머지는 인자만" with the agent's per-object line leaves B targeted
        turn.request = '우리 스타일로 정리해줘'
        turn.answers = ['작업 유형: 지정 수정']
        self.assertEqual(stop.task_type(turn, w), 'targeted')
        turn.answers = []
        self.assertEqual(stop.task_type(turn, w), 'targeted')

    def test_rewrite_of_one_named_file_leaves_the_rest_targeted(self):
        a, b = self.dir / 'A.sql', self.dir / 'B.sql'
        a.write_text(OLD_SP, encoding='utf-8')
        b.write_text(OLD_SP.replace('SP_FIXTURE_SELECT', 'SP_FIXTURE_LIST'), encoding='utf-8')
        turn = hosts.Turn()
        turn.request = 'A.sql을 정리하고 나머지 SP는 인자만 수정해'
        turn.answers = ['작업 유형: A.sql = 규칙에 맞춘 재작성, B.sql = 지정 수정']
        for path in (a, b):
            turn.add_write(str(path), '', original=OLD_SP)
        self.assertEqual(stop.task_type(turn, turn.writes[0]), 'rewrite')
        self.assertEqual(stop.task_type(turn, turn.writes[1]), 'targeted')

    def test_new_file_is_rewrite_only_for_a_new_object(self):
        sql = self.dir / 'fixture.sql'
        sql.write_text(OLD_SP + 'SELECT 2;\n', encoding='utf-8')
        w = {'path': str(sql), 'body': '', 'added': True, 'original': None}
        turn = hosts.Turn()
        turn.request = '한 줄만 고쳐. 다른 건 건드리지 마'
        self.assertEqual(stop.task_type(turn, w), 'rewrite')
        turn.db = ["EXEC sp_helptext 'SP_FIXTURE_SELECT'"]
        self.assertFalse(stop.new_object(turn, w))
        self.assertEqual(stop.task_type(turn, w), 'targeted')
        turn.db = []
        turn.request = '기존 SP 참고해서 새 SP 만들어'  # "기존" in the request no longer hides a new object
        self.assertTrue(stop.new_object(turn, w))
        sql.write_text(OLD_SP.replace('CREATE', 'ALTER'), encoding='utf-8')
        turn.request = '고쳐'
        self.assertFalse(stop.new_object(turn, w))

    def test_existing_sp_saved_as_new_file_is_not_a_rewrite(self):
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
    def test_changed_source_needs_the_table_or_the_instruction_line_on_every_host(self):
        text = OLD_SP + 'SELECT 2;\nSELECT 3;\n'
        for host in ('claude', 'codex', 'antigravity'):
            with self.subTest(host=host):
                turn = self.turn('fixture.sql', text, original=OLD_SP, host=host)
                reasons = stop.report_reasons(turn)
                self.assertEqual(len(reasons), 1)
                self.assertIn('No per-instruction report', reasons[0])
                turn.finals.append(TABLE)
                self.assertEqual(stop.report_reasons(turn), [])
        many = self.turn('fixture.sql', text + 'SELECT 4;\n' * (stop.SMALL_LINES + 1), original=OLD_SP)
        many.answers = ['지시: ① 조건 추가 ② 정렬 변경 ③ 마감 제외\n작업 유형: 지정 수정']
        self.assertEqual(stop.report_reasons(many), [])  # rows are not counted against the instructions

    def test_small_code_behind_change_needs_no_table(self):
        code = 'class Form1\n{\n    void Run()\n    {\n        Load();\n    }\n}\n'
        turn = self.turn('Form1.cs', code.replace('Load();', 'Load();\n        Save();'), original=code,
                         skills=(), finals=('결론: 됐다. Save 호출을 추가했습니다.',))
        self.assertTrue(stop.small_change(stop.doc_files(turn), turn))
        self.assertEqual(stop.report_reasons(turn), [])

    def test_subagent_copy_and_untouched_turns_are_not_asked_for_a_report(self):
        turn = self.turn('fixture.sql', OLD_SP + 'SELECT 2;\n', original=OLD_SP)
        turn.subagent = True
        self.assertEqual(stop.report_reasons(turn), [])
        backup = self.turn('fixture_bak.sql', OLD_SP + 'SELECT 2;\n', original=OLD_SP)
        self.assertEqual(stop.report_reasons(backup), [])

    def claim(self):
        turn = hosts.Turn()
        turn.request = 'fixture.sql 조건 고쳐줘'
        turn.answers = ['지시: ① fixture.sql 조건 수정']
        turn.finals = ['결론: 됐다. 조건을 수정했습니다.']
        return turn

    def test_change_claim_without_any_write_is_blocked(self):
        self.assertIn('wrote no file', stop.report_reasons(self.claim())[0])
        for change in ('agent', 'db', 'shell', 'redirect', 'write', 'earlier', 'question'):
            with self.subTest(change=change):
                other = self.claim()
                if change == 'agent':
                    other.add_tool('Agent', 'fix fixture.sql', True)
                elif change == 'db':
                    other.add_db(['UPDATE FIXTURE_T SET X = 1 WHERE K = 1'], True)
                elif change == 'shell':
                    other.add_tool('Bash', "Set-Content fixture.sql 'x'", True)
                elif change == 'redirect':  # rvb-stop: `printf ok > notes.md` was read as "wrote nothing"
                    other.add_tool('Bash', 'printf ok > notes.md', True)
                elif change == 'write':
                    (self.dir / 'notes.txt').write_text('x', encoding='utf-8')
                    other.add_write(str(self.dir / 'notes.txt'), 'x', ok=True)
                elif change == 'earlier':
                    other.finals = ['그 조건은 이미 지난 턴에 수정했습니다.']
                else:  # no work report: an answer about history is never checked, whatever the request said
                    other.answers = []
                    other.request = '조건 수정했어?'
                    other.finals = ['11/20 배포에서 조건이 변경됐습니다.']
                self.assertEqual(stop.report_reasons(other), [])

    def test_failed_and_read_only_calls_do_not_count_as_a_change(self):
        for change in ('read shell', 'quiet redirect', 'helptext', 'failed write', 'failed db', 'no output',
                       'rolled back', 'failed edit'):
            with self.subTest(change=change):
                turn = self.claim()
                if change == 'read shell':
                    turn.add_tool('exec_command', 'Get-Content fixture.sql; rg WHERE', True)
                elif change == 'quiet redirect':
                    turn.add_tool('Bash', 'git status 2>&1 > /dev/null', True)
                elif change == 'helptext':
                    turn.add_db(["EXEC sp_helptext 'SP_FIXTURE_SELECT'"], True)
                elif change == 'failed write':
                    turn.add_tool('Bash', "Set-Content fixture.sql 'x'", False)
                elif change == 'failed db':
                    turn.add_db(['UPDATE FIXTURE_T SET X = 1 WHERE K = 1'], False)
                elif change == 'no output':
                    turn.add_db(['UPDATE FIXTURE_T SET X = 1 WHERE K = 1'], None)
                elif change == 'rolled back':
                    turn.add_db(['BEGIN TRAN; UPDATE FIXTURE_T SET X = 1 WHERE K = 1; ROLLBACK;'], True)
                else:
                    turn.add_write(str(self.dir / 'fixture.sql'), 'x', ok=False)
                self.assertIn('wrote no file', stop.report_reasons(turn)[0])

    def test_claude_failed_edit_reaches_the_stop_entry_as_no_change(self):
        rows = [{'type': 'user', 'message': {'content': 'fixture.sql 조건 고쳐줘'}},
                {'type': 'assistant', 'message': {'content': [
                    {'type': 'tool_use', 'id': 'b1', 'name': 'Bash', 'input': {'command': 'git status'}},
                    {'type': 'tool_use', 'id': 'e1', 'name': 'Edit', 'input': {
                        'file_path': str(self.dir / 'fixture.sql'), 'old_string': 'A', 'new_string': 'B'}}]}},
                {'type': 'user', 'message': {'content': [
                    {'type': 'tool_result', 'tool_use_id': 'b1', 'content': 'clean'},
                    {'type': 'tool_result', 'tool_use_id': 'e1', 'is_error': True,
                     'content': 'String to replace not found in file.'}]}},
                {'type': 'assistant', 'message': {'content': [{'type': 'text', 'text': '지시: ① 조건 수정\n조건을 수정했습니다.'}]}}]
        path = self.dir / 'transcript.jsonl'
        path.write_text('\n'.join(json.dumps(r, ensure_ascii=False) for r in rows), encoding='utf-8')
        out = stop.stop_hook({'transcript_path': str(path)}, 'claude')
        self.assertEqual(out['decision'], 'block')
        self.assertIn('wrote no file', out['reason'])

    def test_judge_adds_work_and_report_checks_to_file_checks(self):
        turn = self.turn('fixture.sql', OLD_SP + 'SELECT 2;\n', original=OLD_SP)
        self.assertEqual(stop.analyze(turn), [])
        reasons = stop.judge(turn)
        self.assertIn('without the ACE work skill', reasons[0])
        self.assertIn('No per-instruction report', reasons[1])
        turn.skills.add('work')
        self.assertFalse(any('work skill' in r for r in stop.judge(turn)))


class EvidenceTests(Base):
    SAVE = 'CREATE PROCEDURE SP_FIXTURE_SAVE\nAS\nUPDATE FIXTURE_T SET X = 2 WHERE K = 1;\n'

    def blocked(self, runs, request='고쳐', answers=()):
        turn = self.turn('fixture.sql', self.SAVE, request, original=self.SAVE, finals=(TABLE,))
        turn.answers = list(answers)
        for query, ok in runs:
            turn.add_db([query], ok)
        return any('No SP execution verification' in r for r in stop.sql_reasons(turn))

    def test_query_text_is_not_evidence_only_a_successful_run(self):
        run = 'BEGIN TRAN; EXEC dbo.SP_FIXTURE_SAVE @K = 1; ROLLBACK;'
        self.assertTrue(self.blocked([(run, False)]))
        self.assertTrue(self.blocked([(run, None)]))
        self.assertFalse(self.blocked([(run, True)]))
        self.assertFalse(self.blocked([('SELECT X FROM A EXCEPT SELECT X FROM B', True)]))
        # sql verify.md: a new SELECT branch is run ad hoc with its variable declarations
        self.assertFalse(self.blocked([("DECLARE @K INT = 1;\nSELECT X FROM FIXTURE_T WHERE K = @K;", True)]))
        self.assertTrue(self.blocked([('SELECT 1', True)]))

    def test_committed_run_counts_only_in_keep_or_apply_mode(self):
        commit = [('EXEC SP_FIXTURE_SAVE @K = 1', True)]
        self.assertTrue(self.blocked(commit))
        self.assertFalse(self.blocked(commit, answers=['DB: 테스트 데이터 유지 — TEST_ERP']))
        self.assertFalse(self.blocked(commit, answers=['DB: 반영 — TEST_ERP']))
        # a sentence on the DB line names no mode: "반영하지 않았습니다" is not apply
        for line, mode in (('**DB:** 파일만 고쳤고 DB에는 반영하지 않았습니다.', 'rollback'),
                           ('DB: 롤백 테스트 — TEST_ERP', 'rollback'), ('- **DB**: 텍스트만', 'text'),
                           ('DB: 반영 — TEST_ERP', 'apply')):
            with self.subTest(line=line):
                contract = hosts.Turn()
                contract.answers = [line]
                self.assertEqual(stop.db_mode(contract), mode)
        # the mode comes from the agent's contract line, never from the user's words
        self.assertTrue(self.blocked(commit, request='TEST_ERP에 반영해'))

    def test_failed_apply_changed_nothing(self):
        turn = hosts.Turn()
        turn.skills, turn.docs, turn.finals = {'sql'}, {'sql'}, [TABLE]
        turn.add_db([self.SAVE], False)
        self.assertEqual(stop.sql_reasons(turn), [])
        turn.add_db([self.SAVE], True)
        self.assertIn('No SP execution verification', stop.sql_reasons(turn)[0])

    def test_standalone_data_fix_file_is_checked(self):
        fix = 'UPDATE DBO.FIXTURE_T\nSET X = 1\nWHERE K = 7;\n'
        turn = self.turn('fix_fixture.sql', fix, '보정 UPDATE문 파일로 만들어', added=True, finals=(TABLE,))
        reasons = stop.sql_reasons(turn)
        self.assertEqual(len(reasons), 1)
        self.assertIn('fix_fixture.sql:1', reasons[0])
        self.assertNotIn('No SP execution verification', reasons[0])
        clean = self.turn('fix_fixture.sql', fix.replace('DBO.', ''), '보정 UPDATE문 파일로 만들어', added=True)
        self.assertEqual(stop.sql_reasons(clean), [])

    def test_utf16_data_fix_file_is_checked(self):
        fix = 'UPDATE DBO.FIXTURE_T\nSET X = 1\nWHERE K = 7;\n'
        for bom in (b'\xff\xfe', b''):
            with self.subTest(bom=bom):
                turn = self.turn('fix_fixture.sql', fix, '보정 UPDATE문 파일로 만들어', added=True, finals=(TABLE,))
                (self.dir / 'fix_fixture.sql').write_bytes(bom + fix.encode('utf-16-le'))
                self.assertEqual(hosts.read_file(str(self.dir / 'fix_fixture.sql')), fix)
                self.assertIn('fix_fixture.sql:1', stop.sql_reasons(turn)[0])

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

    def cs(self, new_line, extra='', host='codex', remove=False):
        original = self.CODE.replace('{\n    void', '{\n' + extra + '    void')
        if remove:
            original = original.replace('        Load();\n', '        Load();\n' + new_line + '\n')
            text = original.replace(new_line + '\n', '')
        else:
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

    def test_one_line_handler_removal_is_small_and_never_asks_for_skills(self):
        # false-block regression (codex 11): removing one handler hookup was blocked twice
        line = '        gvwMain.RowClick += gvwMain_RowClick;'
        for host in ('claude', 'codex', 'antigravity'):
            with self.subTest(host=host):
                self.assertTrue(self.cs(line, host=host, remove=True))
        original = self.CODE.replace('        Load();\n', '        Load();\n' + line + '\n')
        turn = self.turn('Form1.cs', self.CODE, '핸들러 하나 빼줘', original=original, skills=(), finals=('결론: 됐다',))
        self.assertEqual(stop.judge(turn), [])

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

    def test_format_only_framework_sql_does_not_need_erp(self):
        with patch.object(stop, 'FRAMEWORK', re.compile('fixture', re.I)):
            for answer, needs_erp in (('작업 유형: 동작 보존 정리', False), ('작업 유형: 지정 수정', True)):
                with self.subTest(answer=answer):
                    turn = self.turn('fixture.sql', OLD_SP.replace('SELECT X', 'SELECT  X'), '서식만 맞춰줘',
                                     original=OLD_SP, skills=('work', 'sql'))
                    turn.answers = [answer]
                    self.assertEqual(any('erp' in r for r in stop.doc_reasons(turn)), needs_erp)

    def test_relative_skill_path_read_in_the_ace_folder_loads_work(self):
        command = 'Get-Content skills/work/SKILL.md; Get-Content skills/sql/references/style.md'
        self.assertEqual(hosts.skills_in(command, str(ROOT)), {'work', 'sql'})
        self.assertEqual(hosts.docs_in(command, str(ROOT)), {'sql'})
        self.assertEqual(hosts.skills_in(command, str(self.dir)), set())
        rows = [{'type': 'user', 'message': {'content': 'fixture.sql 고쳐'}},
                {'type': 'assistant', 'message': {'content': [
                    {'type': 'tool_use', 'id': 'p1', 'name': 'PowerShell', 'input': {'command': command}}]}},
                {'type': 'user', 'message': {'content': [{'type': 'tool_result', 'tool_use_id': 'p1', 'content': 'ok'}]}}]
        self.assertIn('work', hosts.claude_turn(rows, {'cwd': str(ROOT)}).skills)

    def test_review_skill_read_and_dispatch_runs_count_for_the_review(self):
        installed = 'Get-Content C:/Users/u/.codex/plugins/cache/labs/ace/7.3.0/skills/review/SKILL.md'
        self.assertEqual(hosts.skills_in(installed), {'review'})
        self.assertEqual(hosts.skills_in('Get-Content skills/review/SKILL.md', str(ROOT)), {'review'})
        for command in ('python -B C:/ace/skills/dispatch/scripts/dispatch.py run plan.json',
                        'python -B "C:/ace/skills/dispatch/scripts/dispatch.py" orca-launch out p1',
                        'orca orchestration worker-start --task t1'):
            with self.subTest(command=command):
                turn = hosts.Turn()
                turn.add_tool('exec_command', command, True)
                self.assertTrue(turn.delegated)
                failed = hosts.Turn()
                failed.add_tool('exec_command', command, False)
                self.assertFalse(failed.delegated)
        for command in ('python -B dispatch.py usage', 'python -B dispatch.py collect out p1', 'orca worktree list'):
            with self.subTest(command=command):
                turn = hosts.Turn()
                turn.add_tool('shell', command, True)
                self.assertFalse(turn.delegated)


class DesignerTests(Base):
    FIXTURE = ROOT / 'comply' / 'scenarios' / 'cs-qr-width-kept' / 'XF520100.Designer.cs'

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

    def test_requested_width_and_height_changes_never_block(self):
        # false-block regression: a size the user asked for ("2번꺼 넓혀줘", no control name) was blocked
        original = self.FIXTURE.read_text(encoding='utf-8').replace('\r\n', '\n')
        old = 'this.txtQR.Size = new System.Drawing.Size(220, 25);'
        for new_size in ('230, 25', '200, 25'):
            with self.subTest(size=new_size):
                text = original.replace(old, 'this.txtQR.Size = new System.Drawing.Size(%s);' % new_size)
                turn = self.turn('XF520100.Designer.cs', text, '2번꺼 넓혀줘', original=original,
                                 skills=('work', 'csharp'), finals=(TABLE,))
                self.assertEqual(stop.csharp_reasons(turn), [])


class AntigravityTests(unittest.TestCase):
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

    def stop_turn(self, events, stop_fields=None):
        for event in events:
            ag.antigravity('PostToolUse', {**self.base, **event}, stop.judge)
        Path(self.base['transcriptPath']).write_text(json.dumps(
            {'type': 'PLANNER_RESPONSE', 'source': 'MODEL', 'status': 'DONE', 'content': '결론: 됐다'}),
            encoding='utf-8')
        captured = []
        ag.antigravity('Stop', {**self.base, 'fullyIdle': True, 'terminationReason': 'NO_TOOL_CALL',
                                **(stop_fields or {})}, lambda turn: captured.append(turn) or [])
        return captured[0]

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
            'Arguments': {'Query': 'BEGIN TRAN; EXEC SP_FIXTURE_SELECT; ROLLBACK;'}}}, 'result': '{"rows": []}'}
        ag.antigravity('PostToolUse', run, stop.judge)
        rows = [{'type': 'USER_INPUT', 'content': '조건 고쳐'},
                {'type': 'PLANNER_RESPONSE', 'source': 'MODEL', 'status': 'DONE',
                 'content': '지시: ① 조건 고쳐\n작업 유형: 지정 수정', 'tool_calls': [{'name': 'edit_file'}]},
                {'type': 'PLANNER_RESPONSE', 'source': 'MODEL', 'status': 'DONE', 'content': '결론: 됐다'}]
        Path(self.base['transcriptPath']).write_text('\n'.join(map(json.dumps, rows)), encoding='utf-8')
        captured = []

        def judge(turn):
            turn.skills, turn.docs, turn.docs_before_write = {'work', 'sql'}, {'sql'}, {'sql'}
            captured.append(turn)
            return stop.judge(turn)
        result = ag.antigravity('Stop', {**self.base, 'fullyIdle': True, 'terminationReason': 'NO_TOOL_CALL'}, judge)
        self.assertEqual(result, {})
        self.assertEqual([r['ok'] for r in captured[0].db_runs], [True])
        self.assertEqual(len(captured[0].answers), 2)

    def test_missing_result_field_is_not_recorded_as_success(self):
        query = 'BEGIN TRAN; EXEC SP_FIXTURE_SELECT; ROLLBACK;'
        call = {'toolCall': {'id': 't1', 'name': 'call_mcp_tool', 'args': {
            'ServerName': 'mssql_TEST_ERP', 'ToolName': 'run_sql_query', 'Arguments': {'Query': query}}}}
        self.assertEqual(self.stop_turn([call]).db_runs, [{'query': query, 'ok': None}])
        failed = self.stop_turn([{**call, 'result': 'Msg 2812, Level 16 Could not find stored procedure'}])
        self.assertEqual(failed.db_runs[-1]['ok'], False)

    def test_dispatch_run_and_review_read_reach_the_stop(self):
        self.assertFalse(self.stop_turn([]).delegated)
        self.base['lastUserInput'] = '리뷰 맡겨'
        run = {'toolCall': {'id': 't1', 'name': 'run_command', 'args': {
            'CommandLine': 'python -B C:/ace/skills/dispatch/scripts/dispatch.py run plan.json'}},
            'result': 'exit code 0'}
        review = {'toolCall': {'id': 't2', 'name': 'view_file', 'args': {
            'Path': 'C:/Users/u/.gemini/plugins/ace/skills/review/SKILL.md'}}, 'result': 'text'}
        turn = self.stop_turn([run, review])
        self.assertTrue(turn.delegated)
        self.assertIn('review', turn.skills)

    def test_subagent_marker_reaches_the_turn(self):
        self.assertFalse(self.stop_turn([]).subagent)
        self.base['lastUserInput'] = '두 번째 요청'
        self.assertTrue(self.stop_turn([], {'isSubagent': True}).subagent)
        self.base['lastUserInput'] = '세 번째 요청'
        turn = self.stop_turn([{'toolCall': {'id': 't1', 'name': 'view_file', 'args': {'Path': 'x.md'}},
                                'isSubagent': True, 'result': 'text'}])
        self.assertTrue(turn.subagent)

    def test_failed_edit_file_is_no_change_and_tool_bodies_stay_out_of_the_state(self):
        path = self.folder / 'fixture.sql'
        path.write_text(OLD_SP, encoding='utf-8')
        edit = {'toolCall': {'id': 't1', 'name': 'edit_file', 'args': {
            'Path': str(path), 'Target': 'WHERE X = 9;', 'Replacement': 'WHERE X = 1;'}},
            'result': 'error: String to replace not found'}
        ag.remember_whole_write({**self.base, **edit})
        read = {'toolCall': {'id': 't2', 'name': 'read_file', 'args': {'Path': 'private.txt'}},
                'result': 'PRIVATE-MARKER-7731'}
        shell = {'toolCall': {'id': 't3', 'name': 'run_command', 'args': {'CommandLine': 'git status'}},
                 'result': 'PRIVATE-MARKER-7732'}
        turn = self.stop_turn([edit, read, shell])
        turn.request, turn.finals = 'fixture.sql 조건 고쳐줘', ['지시: ① 조건 수정\n조건을 수정했습니다.']
        self.assertIs(turn.writes[0]['ok'], False)
        self.assertIn('wrote no file', stop.report_reasons(turn)[0])
        state = (self.folder / 'state.json').read_text(encoding='utf-8')
        self.assertNotIn('PRIVATE-MARKER', state)


class GoldenReportTests(unittest.TestCase):
    """Every comply golden with a changed .sql/.cs passes the Stop report check with its final.txt."""

    def test_goldens_carry_the_instruction_report(self):
        for scenario in sorted((ROOT / 'comply' / 'scenarios').iterdir()):
            golden = scenario / 'golden'
            files = [f for f in golden.glob('*') if f.suffix.lower() in ('.sql', '.cs')] if golden.is_dir() else []
            changed = [f for f in files if not (scenario / f.name).is_file()
                       or (scenario / f.name).read_bytes() != f.read_bytes()]
            if not changed:
                continue
            with self.subTest(scenario=scenario.name):
                final = golden / 'final.txt'
                self.assertTrue(final.is_file())
                turn = hosts.Turn()
                turn.request = json.loads((scenario / 'scenario.json').read_text(encoding='utf-8'))['task']
                turn.finals = [final.read_text(encoding='utf-8')]
                work = Path(tempfile.mkdtemp())
                self.addCleanup(shutil.rmtree, work, True)
                for f in changed:  # outside comply/: the Stop check skips fixture folders
                    before = scenario / f.name
                    (work / f.name).write_bytes(f.read_bytes())
                    turn.add_write(str(work / f.name), '', original=before.read_text(encoding='utf-8').replace(
                        '\r\n', '\n') if before.is_file() else None, added=not before.is_file(), ok=True)
                self.assertTrue(stop.doc_files(turn))
                self.assertEqual(stop.report_reasons(turn), [])


if __name__ == '__main__':
    unittest.main()
