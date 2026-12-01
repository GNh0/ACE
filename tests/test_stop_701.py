"""ACE 7.0.1 Stop check: task type per object, report contract, execution evidence, small change, siblings."""
import json
import os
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

    def test_contract_type_lines_settle_the_object_but_never_go_below_the_request(self):
        w = self.write()
        turn = hosts.Turn()
        turn.request = '조건 하나 고쳐'
        for answer, expected in (
                ('지시: ① 정리\n작업 유형: 규칙에 맞춘 재작성', 'rewrite'),
                ('작업 유형: fixture.sql = 동작 보존 정리, XX100100.cs = 지정 수정', 'format-only'),
                ('작업 유형: SP_FIXTURE_SELECT = 재작성', 'rewrite'),
                ('작업 유형:\n- SP = 동작 보존 정리\n- 화면 = 지정 수정', 'format-only'),
                ('**작업 유형**: targeted', 'targeted'),
                # the template copied as is decides nothing: the request decides
                ('작업 유형: 지정 수정 | 동작 보존 정리 | 규칙에 맞춘 재작성', 'targeted')):
            with self.subTest(answer=answer):
                turn.answers = [answer]
                self.assertEqual(stop.task_type(turn.request, w, turn), expected)

    def test_agent_type_line_cannot_downgrade_a_rewrite_the_user_asked_for(self):
        w = self.write()
        turn = hosts.Turn()
        turn.request = '우리 스타일로 정리해줘'
        for answer in ('작업 유형: 지정 수정', '작업 유형: fixture.sql = 동작 보존 정리', '**작업 유형**: targeted'):
            with self.subTest(answer=answer):
                turn.answers = [answer]
                self.assertEqual(stop.task_type(turn.request, w, turn), 'rewrite')
        turn.request = '서식만 맞춰줘'
        turn.answers = ['작업 유형: 지정 수정']
        self.assertEqual(stop.task_type(turn.request, w, turn), 'format-only')

    def test_stop_entry_blocks_old_lock_hint_when_agent_downgrades_a_rewrite(self):
        old = OLD_SP
        turn = self.turn('fixture.sql', old + 'SELECT 2;\n', '우리 스타일로 정리해줘', original=old,
                         skills=('work', 'sql'), finals=(SKIP, TABLE))
        turn.answers = ['지시: ① 우리 스타일로 정리\n작업 유형: 지정 수정']
        self.assertTrue(any('lock hints' in r for r in stop.judge(turn)))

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

    def test_short_single_instruction_change_accepts_instruction_and_type_lines(self):
        one = OLD_SP.replace('WHERE X IS NULL;', 'WHERE X = 1;')
        turn = self.turn('fixture.sql', one, original=OLD_SP)
        self.assertTrue(stop.report_reasons(turn))
        turn.answers = ['지시: ① 조건을 X = 1로\n작업 유형: 지정 수정']
        self.assertEqual(stop.report_reasons(turn), [])
        # proportional: a three-line change with one instruction is not asked for the table either
        three = self.turn('fixture.sql', one + 'SELECT 4;\n', original=OLD_SP)
        three.answers = ['지시: ① 조건을 X = 1로\n작업 유형: 지정 수정']
        self.assertEqual(stop.report_reasons(three), [])
        # more than SMALL_LINES changed lines, or two instructions, need the table
        many = self.turn('fixture.sql', one + 'SELECT 4;\n' * (stop.SMALL_LINES + 1), original=OLD_SP)
        many.answers = ['지시: ① 조건을 X = 1로\n작업 유형: 지정 수정']
        self.assertTrue(stop.report_reasons(many))
        two = self.turn('fixture.sql', one, original=OLD_SP)
        two.answers = ['지시: ① 조건을 X = 1로 ② 정렬 추가\n작업 유형: 지정 수정']
        self.assertTrue(stop.report_reasons(two))

    def test_small_code_behind_change_needs_no_table(self):
        code = 'class Form1\n{\n    void Run()\n    {\n        Load();\n    }\n}\n'
        turn = self.turn('Form1.cs', code.replace('Load();', 'Load();\n        Save();'), original=code,
                         skills=(), finals=('결론: 됐다. Save 호출을 추가했습니다.',))
        self.assertTrue(stop.small_change(stop.doc_files(turn), turn))
        self.assertEqual(stop.report_reasons(turn), [])

    def test_table_rows_must_cover_every_contract_instruction(self):
        turn = self.turn('fixture.sql', OLD_SP + 'SELECT 2;\nSELECT 3;\n', original=OLD_SP, finals=(SKIP, TABLE))
        turn.answers = ['지시: ① 조건 추가 ② 정렬 변경 ③ 마감 제외\n작업 유형: 지정 수정']
        reasons = stop.report_reasons(turn)
        self.assertEqual(len(reasons), 1)
        self.assertIn('1 row(s)', reasons[0])
        self.assertIn('3 instructions', reasons[0])
        turn.finals = [SKIP, '결론: 일부\n\n| # | 지시(사용자 말) | 상태 | 위치·증거 |\n|---|---|---|---|\n'
                             '| ① | 조건 추가 | 완료 | fixture.sql:3 |\n| ② | 정렬 변경 | 완료 | fixture.sql:4 |\n'
                             '| ③ | 마감 제외 | 안 함 | 사유 |']
        self.assertEqual(stop.report_reasons(turn), [])
        self.assertEqual(stop.table_rows(turn.finals[1]), 3)
        self.assertEqual(stop.instruction_count('지시:\n1. 조건 추가\n2. 정렬\n작업 유형: 지정 수정'), 2)

    def test_subagent_copy_and_untouched_turns_are_not_asked_for_a_report(self):
        turn = self.turn('fixture.sql', OLD_SP + 'SELECT 2;\n', original=OLD_SP)
        turn.subagent = True
        self.assertEqual(stop.report_reasons(turn), [])
        backup = self.turn('fixture_bak.sql', OLD_SP + 'SELECT 2;\n', original=OLD_SP)
        self.assertEqual(stop.report_reasons(backup), [])

    def claim(self):
        turn = hosts.Turn()
        turn.request = 'fixture.sql 조건 고쳐줘'
        turn.finals = ['결론: 됐다. 조건을 수정했습니다.']
        return turn

    def test_change_claim_without_any_write_is_blocked(self):
        self.assertIn('wrote no file', stop.report_reasons(self.claim())[0])
        for change in ('agent', 'db', 'shell', 'write', 'earlier', 'question'):
            with self.subTest(change=change):
                other = self.claim()
                if change == 'agent':
                    other.add_tool('Agent', 'fix fixture.sql', True, '조건을 고쳤습니다. agentId: a1')
                elif change == 'db':
                    other.add_db(['UPDATE FIXTURE_T SET X = 1 WHERE K = 1'], True)
                elif change == 'shell':
                    other.add_tool('Bash', "Set-Content fixture.sql 'x'", True, '')
                elif change == 'write':
                    (self.dir / 'notes.txt').write_text('x', encoding='utf-8')
                    other.add_write(str(self.dir / 'notes.txt'), 'x', ok=True)
                elif change == 'earlier':
                    other.finals = ['그 조건은 이미 지난 턴에 수정했습니다.']
                else:
                    other.request = '조건 수정했어?'
                self.assertEqual(stop.report_reasons(other), [])

    def test_read_only_failed_unseen_and_started_calls_do_not_count_as_a_change(self):
        for change in ('read shell', 'helptext', 'failed write', 'failed db', 'no output', 'rolled back', 'started',
                       'spawn', 'failed edit'):
            with self.subTest(change=change):
                turn = self.claim()
                if change == 'read shell':
                    turn.add_tool('exec_command', 'Get-Content fixture.sql; rg WHERE', True, 'Process exited with code 0')
                elif change == 'helptext':
                    turn.add_db(["EXEC sp_helptext 'SP_FIXTURE_SELECT'"], True)
                elif change == 'failed write':
                    turn.add_tool('Bash', "Set-Content fixture.sql 'x'", False, 'Process exited with code 1')
                elif change == 'failed db':
                    turn.add_db(['UPDATE FIXTURE_T SET X = 1 WHERE K = 1'], False)
                elif change == 'no output':
                    turn.add_db(['UPDATE FIXTURE_T SET X = 1 WHERE K = 1'], None)
                elif change == 'rolled back':
                    turn.add_db(['BEGIN TRAN; UPDATE FIXTURE_T SET X = 1 WHERE K = 1; ROLLBACK;'], True)
                elif change == 'started':
                    turn.add_tool('Agent', 'fix it', True, 'Async agent launched successfully. agentId: a1')
                elif change == 'spawn':
                    turn.add_tool('spawn_agent', 'fix it', True, '{"agent_id": "a1"}')
                else:
                    turn.add_write(str(self.dir / 'fixture.sql'), 'x', ok=False)
                self.assertIn('wrote no file', stop.report_reasons(turn)[0])

    def test_claude_failed_edit_and_read_shell_reach_the_stop_entry_as_no_change(self):
        rows = [{'type': 'user', 'message': {'content': 'fixture.sql 조건 고쳐줘'}},
                {'type': 'assistant', 'message': {'content': [
                    {'type': 'tool_use', 'id': 'b1', 'name': 'Bash', 'input': {'command': 'git status'}},
                    {'type': 'tool_use', 'id': 'e1', 'name': 'Edit', 'input': {
                        'file_path': str(self.dir / 'fixture.sql'), 'old_string': 'A', 'new_string': 'B'}}]}},
                {'type': 'user', 'message': {'content': [
                    {'type': 'tool_result', 'tool_use_id': 'b1', 'content': 'clean'},
                    {'type': 'tool_result', 'tool_use_id': 'e1', 'is_error': True,
                     'content': 'String to replace not found in file.'}]}},
                {'type': 'assistant', 'message': {'content': [{'type': 'text', 'text': '조건을 수정했습니다.'}]}}]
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
    SELECT = 'CREATE PROCEDURE SP_FIXTURE_SELECT\nAS\nSELECT X FROM FIXTURE_T;\n'

    def evidence(self, runs, body=None, request='고쳐', answers=(), deploy=True):
        """runs: (query, ok) or (query, ok, db, empty). deploy: the changed file was applied to TEST first."""
        body = body or self.SAVE
        turn = self.turn('fixture.sql', body, request, original=body, finals=(TABLE,))
        turn.answers = list(answers)
        for run in ([(body.replace('CREATE', 'ALTER', 1), True)] if deploy else []) + list(runs):
            query, ok, db, empty = (tuple(run) + ('test', None))[:4]
            turn.add_db([query], ok, db, empty)
        return stop.sql_reasons(turn)

    def blocked(self, *args, **kwargs):
        return any('No SP execution verification' in r for r in self.evidence(*args, **kwargs))

    def test_query_text_is_not_evidence_only_a_successful_run_of_the_changed_object(self):
        self.assertTrue(self.blocked([('SELECT 1 EXCEPT SELECT 2', True)]))
        self.assertTrue(self.blocked([('BEGIN TRAN; EXEC SP_OTHER; ROLLBACK;', True)]))
        self.assertTrue(self.blocked([('BEGIN TRAN; EXEC SP_FIXTURE_SAVE; ROLLBACK;', False)]))
        self.assertTrue(self.blocked([('BEGIN TRAN; EXEC SP_FIXTURE_SAVE; ROLLBACK;', None)]))
        self.assertFalse(self.blocked([('BEGIN TRAN; EXEC dbo.SP_FIXTURE_SAVE @K = 1; ROLLBACK;', True)]))
        temp = 'CREATE PROCEDURE #SP_FIXTURE_SAVE_NEW\nAS\nUPDATE FIXTURE_T SET X = 2 WHERE K = 1;'
        self.assertFalse(self.blocked([(temp, True), ('BEGIN TRAN; EXEC #SP_FIXTURE_SAVE_NEW; ROLLBACK;', True)],
                                      deploy=False))

    def test_run_of_the_old_definition_is_not_evidence(self):
        # rvb-stop (1): the file changed but was never applied; the DB still runs the old procedure
        run = [('BEGIN TRAN; EXEC SP_FIXTURE_SAVE @K = 1; ROLLBACK;', True)]
        self.assertTrue(self.blocked(run, deploy=False))
        self.assertFalse(self.blocked(run))
        # applied to another database than the one that ran it
        self.assertTrue(self.blocked([('BEGIN TRAN; EXEC SP_FIXTURE_SAVE @K = 1; ROLLBACK;', True, 'other')]))
        # a #temp copy that this turn never created
        self.assertTrue(self.blocked([('BEGIN TRAN; EXEC #SP_FIXTURE_SAVE_NEW; ROLLBACK;', True)], deploy=False))
        # a failed apply did not change the database
        self.assertTrue(self.blocked([(self.SAVE.replace('CREATE', 'ALTER'), False),
                                      ('BEGIN TRAN; EXEC SP_FIXTURE_SAVE @K = 1; ROLLBACK;', True)], deploy=False))

    def test_same_name_in_two_schemas_needs_each_run(self):
        # rvb-stop (1): ALPHA.SP_LOOKUP ran, BETA.SP_LOOKUP did not
        turn = hosts.Turn()
        turn.skills, turn.docs, turn.finals = {'sql'}, {'sql'}, [TABLE]
        for schema in ('ALPHA', 'BETA'):
            body = 'CREATE PROCEDURE %s.SP_LOOKUP\nAS\nSELECT X FROM FIXTURE_T;\n' % schema
            path = self.dir / ('%s.sql' % schema)
            path.write_text(body, encoding='utf-8')
            turn.add_write(str(path), body, original=body)
            turn.add_db([body.replace('CREATE', 'ALTER')], True, 'test')
        turn.add_db(['EXEC ALPHA.SP_LOOKUP'], True, 'test')
        self.assertEqual(stop.evidence_gaps(turn, stop.deliverables(turn, '.sql')), ['BETA.SP_LOOKUP'])
        turn.add_db(['EXEC BETA.SP_LOOKUP'], True, 'test')
        self.assertEqual(stop.evidence_gaps(turn, stop.deliverables(turn, '.sql')), [])

    def test_committed_run_counts_only_in_keep_or_apply_mode(self):
        commit = [('EXEC SP_FIXTURE_SAVE @K = 1', True)]
        reread = commit + [('SELECT X FROM FIXTURE_T WHERE K = 1', True)]
        self.assertTrue(self.blocked(commit))
        self.assertFalse(self.blocked(reread, request='테스트 DB에 데이터 남겨줘, 보고 싶어'))
        self.assertFalse(self.blocked(reread, answers=['DB: 테스트 데이터 유지 — TEST_ERP']))
        self.assertFalse(self.blocked(commit, request='TEST_ERP에 반영해'))
        self.assertTrue(self.blocked(commit, request='반영하지 말고 확인만 해'))
        self.assertFalse(self.blocked([('EXEC SP_FIXTURE_SELECT', True)], body=self.SELECT))

    def test_keep_mode_needs_a_commit_and_a_read_of_the_kept_rows(self):
        keep = '테스트 DB에 데이터 남겨줘'
        # committed but never read back
        self.assertTrue(self.blocked([('EXEC SP_FIXTURE_SAVE @K = 1', True)], request=keep))
        # rolled back: nothing was kept
        self.assertTrue(self.blocked([('BEGIN TRAN; EXEC SP_FIXTURE_SAVE @K = 1; ROLLBACK;', True),
                                      ('SELECT X FROM FIXTURE_T WHERE K = 1', True)], request=keep))
        # the read failed or saw no result, or read another table
        self.assertTrue(self.blocked([('EXEC SP_FIXTURE_SAVE @K = 1', True),
                                      ('SELECT X FROM FIXTURE_T WHERE K = 1', None)], request=keep))
        self.assertTrue(self.blocked([('EXEC SP_FIXTURE_SAVE @K = 1', True),
                                      ('SELECT X FROM OTHER_T', True)], request=keep))
        # same batch: EXEC then SELECT of the written table
        self.assertFalse(self.blocked([('EXEC SP_FIXTURE_SAVE @K = 1; SELECT X FROM FIXTURE_T WHERE K = 1;', True)],
                                      request=keep))
        reasons = self.evidence([('EXEC SP_FIXTURE_SAVE @K = 1', True)], request=keep)
        self.assertIn('reads the kept rows back', reasons[0])

    def test_keep_mode_read_must_be_same_database_same_key_with_rows_after_a_commit(self):
        # rvb-stop (1): K=1 kept on TEST_A, K=2 read on TEST_B with 0 rows; BEGIN TRAN never committed
        keep = '테스트 DB에 데이터 남겨줘'
        run = ('EXEC SP_FIXTURE_SAVE @K = 1', True, 'test')
        good = ('SELECT X FROM FIXTURE_T WHERE K = 1', True, 'test', False)
        self.assertFalse(self.blocked([run, good], request=keep))
        self.assertTrue(self.blocked([run, ('SELECT X FROM FIXTURE_T WHERE K = 1', True, 'other', False)],
                                     request=keep))
        self.assertTrue(self.blocked([run, ('SELECT X FROM FIXTURE_T WHERE K = 2', True, 'test', False)],
                                     request=keep))
        self.assertTrue(self.blocked([run, ('SELECT X FROM FIXTURE_T WHERE K = 1', True, 'test', True)],
                                     request=keep))
        self.assertTrue(self.blocked([('BEGIN TRAN; EXEC SP_FIXTURE_SAVE @K = 1; SELECT X FROM FIXTURE_T WHERE K = 1;',
                                       True, 'test', False)], request=keep))
        self.assertFalse(self.blocked([('BEGIN TRAN; EXEC SP_FIXTURE_SAVE @K = 1; COMMIT; '
                                        'SELECT X FROM FIXTURE_T WHERE K = 1;', True, 'test', False)], request=keep))
        self.assertIs(hosts.empty_result('{"rows": []}'), True)
        self.assertIs(hosts.empty_result('{"rows": [{"X": 2}]}'), False)

    def test_every_changed_procedure_needs_its_own_run(self):
        turn = self.turn('fixture.sql', self.SAVE, original=self.SAVE, finals=(TABLE,))
        second = self.dir / 'fixture2.sql'
        other = self.SELECT.replace('SP_FIXTURE_SELECT', 'SP_FIXTURE_LIST')
        second.write_text(other, encoding='utf-8')
        turn.add_write(str(second), other, original=other)
        for body in (self.SAVE, other):
            turn.add_db([body.replace('CREATE', 'ALTER')], True)
        turn.add_db(['BEGIN TRAN; EXEC SP_FIXTURE_SAVE @K = 1; ROLLBACK;'], True)
        reasons = stop.sql_reasons(turn)
        self.assertIn('SP_FIXTURE_LIST', reasons[0])
        self.assertNotIn('SP_FIXTURE_SAVE,', reasons[0])
        turn.add_db(['EXEC SP_FIXTURE_LIST'], True)
        self.assertFalse(any('No SP execution verification' in r for r in stop.sql_reasons(turn)))

    def test_applied_procedure_without_a_file_needs_its_run(self):
        turn = hosts.Turn()
        turn.skills, turn.docs, turn.request, turn.finals = {'sql'}, {'sql'}, 'TEST_ERP에 반영해', [TABLE]
        turn.add_db([self.SAVE], True)
        self.assertIn('SP_FIXTURE_SAVE', stop.sql_reasons(turn)[0])
        turn.add_db(['EXEC SP_FIXTURE_SAVE @K = 1'], True)
        self.assertEqual(stop.sql_reasons(turn), [])

    def test_failed_apply_of_one_procedure_needs_no_run_of_it(self):
        # rvb-stop (2): A's apply failed, B applied and verified; A never changed
        turn = hosts.Turn()
        turn.skills, turn.docs, turn.finals = {'sql'}, {'sql'}, [TABLE]
        turn.add_db([self.SAVE], False)
        turn.add_db([self.SELECT], True)
        turn.add_db(['EXEC SP_FIXTURE_SELECT'], True)
        self.assertEqual(stop.sql_reasons(turn), [])
        only_failed = hosts.Turn()
        only_failed.skills, only_failed.finals = {'sql'}, [TABLE]
        only_failed.add_db([self.SAVE], False)
        self.assertEqual(stop.sql_reasons(only_failed), [])

    def test_standalone_data_fix_file_is_checked(self):
        fix = 'UPDATE DBO.FIXTURE_T\nSET X = 1\nWHERE K = 7;\n'
        turn = self.turn('fix_fixture.sql', fix, '보정 UPDATE문 파일로 만들어', added=True, finals=(TABLE,))
        reasons = stop.sql_reasons(turn)
        self.assertEqual(len(reasons), 1)
        self.assertIn('check_sql.py', reasons[0])
        self.assertIn('fix_fixture.sql:1', reasons[0])
        self.assertNotIn('No SP execution verification', reasons[0])
        clean = self.turn('fix_fixture.sql', fix.replace('DBO.', ''), '보정 UPDATE문 파일로 만들어', added=True)
        self.assertEqual(stop.sql_reasons(clean), [])

    def test_utf16_data_fix_file_is_checked(self):
        # rvb-stop (1): the same data fix saved as UTF-16LE (SSMS "Unicode") was not recognized as DML
        fix = 'UPDATE DBO.FIXTURE_T\nSET X = 1\nWHERE K = 7;\n'
        for encoding, bom in (('utf-16-le', b'\xff\xfe'), ('utf-16-le', b'')):
            with self.subTest(bom=bom):
                turn = self.turn('fix_fixture.sql', fix, '보정 UPDATE문 파일로 만들어', added=True, finals=(TABLE,))
                (self.dir / 'fix_fixture.sql').write_bytes(bom + fix.encode(encoding))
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
                runs = hosts.claude_turn(claude, {}).db_runs
                self.assertEqual([(r['query'], r['ok'], r['db']) for r in runs], [(sql, ok, 'test')])
                response = lambda **p: {'type': 'response_item', 'payload': p}
                codex = [response(type='function_call', name='mcp__mssql_TEST__run_sql_query', call_id='c1',
                                  arguments=json.dumps({'query': sql})),
                         response(type='function_call_output', call_id='c1', output=output)]
                runs = hosts.codex_turn(codex, {}).db_runs
                self.assertEqual([(r['query'], r['ok'], r['db']) for r in runs], [(sql, ok, 'test')])
        missing = [{'type': 'assistant', 'message': {'content': [
            {'type': 'tool_use', 'id': 'q1', 'name': 'mcp__mssql_TEST__run_sql_query', 'input': {'query': sql}}]}}]
        self.assertEqual([(r['query'], r['ok']) for r in hosts.claude_turn(missing, {}).db_runs], [(sql, None)])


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

    def test_format_only_framework_sql_does_not_need_erp(self):
        old = OLD_SP
        with patch.object(stop, 'FRAMEWORK', re.compile('fixture', re.I)):
            for request, needs_erp in (('서식만 맞춰줘', False), ('조건 하나 고쳐', True)):
                with self.subTest(request=request):
                    turn = self.turn('fixture.sql', old.replace('SELECT X', 'SELECT  X'), request, original=old,
                                     skills=('work', 'sql'))
                    reasons = stop.doc_reasons(turn)
                    self.assertEqual(any('erp' in r for r in reasons), needs_erp)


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


class DesignerRequestStopTests(Base):
    """Through the Stop entry point (Claude transcript): the user's request reaches check_designer."""
    FIXTURE = ROOT / 'comply' / 'scenarios' / 'cs-qr-width-kept' / 'XF520100.Designer.cs'

    def stop(self, request, new_size='230, 25', answers='지시: ① 요청\n작업 유형: 지정 수정', moved=False):
        (self.dir / 'Fixture.sln').write_text('', encoding='utf-8')
        original = self.FIXTURE.read_text(encoding='utf-8').replace('\r\n', '\n')
        path = self.dir / 'XF520100.Designer.cs'
        old = 'this.txtQR.Size = new System.Drawing.Size(220, 25);'
        new = 'this.txtQR.Size = new System.Drawing.Size(%s);' % new_size
        text = original.replace(old, new)
        if moved:  # txtQR leaves grpSearch for the form itself
            text = text.replace('            this.grpSearch.Controls.Add(this.txtQR);\n', '').replace(
                'this.Controls.Add(this.grpSearch);', 'this.Controls.Add(this.grpSearch);\n            this.Controls.Add(this.txtQR);')
        path.write_text(text, encoding='utf-8')
        use = lambda i, name, inp: {'type': 'tool_use', 'id': i, 'name': name, 'input': inp}
        rows = [{'type': 'user', 'message': {'content': request}},
                {'type': 'assistant', 'message': {'content': [
                    use('s1', 'Skill', {'skill': 'ace:work'}), use('s2', 'Skill', {'skill': 'ace:csharp'}),
                    use('r1', 'Read', {'file_path': '/x/ace/skills/csharp/references/designer.md'}),
                    {'type': 'text', 'text': answers}]}},
                {'type': 'assistant', 'message': {'content': [
                    use('e1', 'Edit', {'file_path': str(path), 'old_string': old, 'new_string': new})]}},
                {'type': 'user', 'message': {'content': [
                    {'type': 'tool_result', 'tool_use_id': 'e1', 'content': 'The file has been updated.'}]},
                 'toolUseResult': {'filePath': str(path), 'originalFile': original}},
                {'type': 'assistant', 'message': {'content': [{'type': 'text', 'text': TABLE}]}}]
        transcript = self.dir / 'transcript.jsonl'
        transcript.write_text('\n'.join(json.dumps(r, ensure_ascii=False) for r in rows), encoding='utf-8')
        return stop.stop_hook({'transcript_path': str(transcript)}, 'claude')

    def test_requested_width_change_passes_and_unrequested_one_blocks(self):
        self.assertIsNone(self.stop('XF520100 화면 txtQR 폭을 230으로 늘려줘'))
        blocked = self.stop('XF520100 화면 grpSearch 그룹 제목만 바꿔줘')
        self.assertEqual(blocked['decision'], 'block')
        self.assertIn('Preserve existing control sizes', blocked['reason'])
        kept = self.stop('XF520100 화면 txtQR 폭은 그대로 두고 grpSearch만 고쳐')
        self.assertIn('Preserve existing control sizes', kept['reason'])

    def test_request_exempts_only_the_kind_of_change_it_asks_for(self):
        # rvb-stop (2): "TabIndex만" exempted the width and the parent; a requested 230 let 210 through
        tab = 'XF520100 화면 txtQR의 TabIndex만 고쳐'
        self.assertIn('Preserve existing control sizes', self.stop(tab, new_size='210, 25')['reason'])
        self.assertIn('Preserve existing control parent containers',
                      self.stop(tab, new_size='220, 25', moved=True)['reason'])
        wide = self.stop('XF520100 화면 txtQR 폭을 230으로 늘려줘', new_size='210, 25')
        self.assertIn('the request asked for 230', wide['reason'])
        self.assertIn('Preserve existing control parent containers',
                      self.stop('XF520100 화면 txtQR 폭을 230으로 늘려줘', moved=True)['reason'])
        self.assertIsNone(self.stop('XF520100 화면 txtQR 폭을 230으로 늘려줘. txtQR는 폼 위로 옮겨줘', moved=True))

    def test_rewrite_still_compares_against_the_original(self):
        out = self.stop('XF520100 화면 우리 스타일로 다시 짜줘', answers='지시: ① 다시 짜기\n작업 유형: 규칙에 맞춘 재작성')
        self.assertEqual(out['decision'], 'block')
        self.assertIn('Preserve existing control sizes', out['reason'])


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
        apply = {**self.base, 'toolCall': {'id': 't3', 'name': 'call_mcp_tool', 'args': {
            'ServerName': 'mssql_TEST_ERP', 'ToolName': 'run_sql_query',
            'Arguments': {'Query': OLD_SP.replace('CREATE', 'ALTER').replace('WHERE X IS NULL;', 'WHERE X = 1;')}}},
            'result': '{"rows": []}'}
        ag.antigravity('PostToolUse', apply, stop.judge)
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
            turn.skills, turn.docs = {'work', 'sql'}, {'sql'}
            captured.append(turn)
            return stop.judge(turn)
        result = ag.antigravity('Stop', {**self.base, 'fullyIdle': True, 'terminationReason': 'NO_TOOL_CALL'}, judge)
        self.assertEqual(result, {})
        self.assertEqual([r['ok'] for r in captured[0].db_runs], [True, True])
        self.assertEqual(len(captured[0].answers), 2)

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

    def test_missing_result_field_is_not_recorded_as_success(self):
        query = 'BEGIN TRAN; EXEC SP_FIXTURE_SELECT; ROLLBACK;'
        call = {'toolCall': {'id': 't1', 'name': 'call_mcp_tool', 'args': {
            'ServerName': 'mssql_TEST_ERP', 'ToolName': 'run_sql_query', 'Arguments': {'Query': query}}}}
        turn = self.stop_turn([call])
        self.assertEqual([(r['query'], r['ok']) for r in turn.db_runs], [(query, None)])
        self.assertIsNone(turn.tool_runs[0]['ok'])
        # the Stop evidence in the state keeps None; db_runs is ace_apply_gate's "no error" list, never evidence
        state = json.loads((self.folder / 'state.json').read_text(encoding='utf-8'))
        self.assertEqual([r['ok'] for r in state['db_results']], [None])
        failed = self.stop_turn([{**call, 'result': 'Msg 2812, Level 16 Could not find stored procedure'}])
        self.assertEqual(failed.db_runs[-1]['ok'], False)

    def test_subagent_marker_reaches_the_turn(self):
        self.assertFalse(self.stop_turn([]).subagent)
        self.base['lastUserInput'] = '두 번째 요청'
        self.assertTrue(self.stop_turn([], {'isSubagent': True}).subagent)
        self.base['lastUserInput'] = '세 번째 요청'
        self.assertTrue(self.stop_turn([], {'parentConversationId': 'root-1'}).subagent)



class RoundTwoReportTests(Base):
    """rvb-stop reproductions for the report and "changed it" checks."""
    CODE = 'class Form1\n{\n    void Run()\n    {\n        Load();\n    }\n}\n'

    def test_inline_numbered_instructions_and_a_shrunk_list_still_count(self):
        self.assertEqual(stop.instruction_count('지시: 1) 조건 추가 2) 정렬 변경 3) 마감 제외'), 3)
        self.assertEqual(stop.instruction_count('지시: (1) 조건 (2) 정렬'), 2)
        self.assertEqual(stop.instruction_count('지시: 2026. 1. 기준일 조건'), 1)
        turn = self.turn('fixture.sql', OLD_SP + 'SELECT 2;\nSELECT 3;\n', original=OLD_SP, finals=(SKIP, TABLE))
        turn.answers = ['지시: 1) 조건 추가 2) 정렬 변경 3) 마감 제외\n작업 유형: 지정 수정']
        self.assertIn('3 instructions', stop.report_reasons(turn)[0])
        # declared three before the edit, one in the final answer
        turn.answers = ['지시: ① 조건 추가 ② 정렬 변경 ③ 마감 제외\n작업 유형: 지정 수정', '지시: ① 조건 추가']
        self.assertIn('3 instructions', stop.report_reasons(turn)[0])

    def test_small_code_behind_change_with_two_instructions_needs_every_row(self):
        text = self.CODE.replace('Load();', 'Load();\n        Save();')
        two = '지시: ① Save 호출 추가 ② Load 유지\n작업 유형: 지정 수정'
        row = '| # | 지시 | 상태 | 위치·증거 |\n|---|---|---|---|\n| ① | Save 호출 추가 | 완료 | Form1.cs:6 |'
        for final, blocked in (('결론: 됐다', True), (row, True), (row + '\n| ② | Load 유지 | 완료 | Form1.cs:5 |', False)):
            with self.subTest(final=final):
                turn = self.turn('Form1.cs', text, original=self.CODE, skills=(), finals=(final,))
                turn.answers = [two]
                self.assertEqual(bool(stop.report_reasons(turn)), blocked)
        one = self.turn('Form1.cs', text, original=self.CODE, skills=(), finals=('결론: 됐다',))
        one.answers = ['지시: ① Save 호출 추가\n작업 유형: 지정 수정']
        self.assertEqual(stop.report_reasons(one), [])

    def claim(self):
        turn = hosts.Turn()
        turn.request = 'fixture.sql 조건 고쳐줘'
        turn.finals = ['결론: 됐다. 조건을 수정했습니다.']
        return turn

    def test_unseen_edit_searched_write_verb_and_id_only_delegation_are_no_change(self):
        path = self.dir / 'fixture.sql'
        path.write_text(OLD_SP, encoding='utf-8')
        for change in ('edit without result', 'unchanged file', 'search', 'subagent id', 'bare id'):
            with self.subTest(change=change):
                turn = self.claim()
                if change == 'edit without result':
                    turn.add_write(str(path), 'x', ok=None)
                elif change == 'unchanged file':
                    turn.add_write(str(path), 'x', original=OLD_SP, ok=True)
                elif change == 'search':
                    turn.add_tool('PowerShell', "Select-String -Path *.ps1 -Pattern 'Set-Content fixture.sql'", True,
                                  'build.ps1:3: Set-Content fixture.sql')
                elif change == 'subagent id':
                    turn.add_tool('invoke_subagent', 'fix fixture.sql', True, '{"subagentId": "c0nv-4f1a-77"}')
                else:
                    turn.add_tool('invoke_subagent', 'fix fixture.sql', True, 'c0nv-4f1a-77b9-0021')
                self.assertTrue(any('wrote no file' in r for r in stop.report_reasons(turn)))

    def test_shell_redirect_into_any_file_is_a_change(self):
        turn = self.claim()
        turn.request = 'notes.md에 ok 추가해줘'
        turn.add_tool('Bash', 'printf ok > notes.md', True, '')
        self.assertEqual(stop.report_reasons(turn), [])
        for quiet in ('git status 2>$null', 'git status 2>&1', 'ls > /dev/null'):
            with self.subTest(command=quiet):
                self.assertFalse(stop.shell_changes(quiet))

    def test_codex_patch_that_failed_inside_exec_is_no_change(self):
        path = self.dir / 'fixture.sql'
        path.write_text(OLD_SP, encoding='utf-8')
        patch_text = ('const p = `*** Begin Patch\n*** Update File: %s\n@@\n-WHERE X IS NULL;\n+WHERE X = 1;\n'
                      '*** End Patch`;\nawait tools.apply_patch(p);' % path)
        response = lambda **p: {'type': 'response_item', 'payload': p}
        records = [response(type='message', role='user', content=[{'type': 'input_text', 'text': 'fixture.sql 조건 고쳐줘'}]),
                   response(type='function_call', name='functions.exec', call_id='x1',
                            arguments=json.dumps({'code': patch_text})),
                   response(type='function_call_output', call_id='x1', output='Process exited with code 0'),
                   response(type='message', role='assistant', content=[{'type': 'output_text',
                                                                         'text': '조건을 수정했습니다.'}])]
        turn = hosts.codex_turn(records, {})
        self.assertFalse(stop.acted(turn))
        self.assertTrue(any('wrote no file' in r for r in stop.report_reasons(turn)))
        path.write_text(OLD_SP.replace('WHERE X IS NULL;', 'WHERE X = 1;'), encoding='utf-8')
        self.assertTrue(stop.acted(hosts.codex_turn(records, {})))


class RoundTwoScopeTests(Base):
    """rvb-stop reproductions for task type per object, erp and the work skill."""

    def test_rewrite_of_one_named_file_leaves_the_rest_targeted(self):
        a, b = self.dir / 'A.sql', self.dir / 'B.sql'
        a.write_text(OLD_SP, encoding='utf-8')
        b.write_text(OLD_SP.replace('SP_FIXTURE_SELECT', 'SP_FIXTURE_LIST'), encoding='utf-8')
        turn = hosts.Turn()
        turn.request = 'A.sql을 정리하고 나머지 SP는 인자만 수정해'
        turn.answers = ['작업 유형: A.sql = 규칙에 맞춘 재작성, B.sql = 지정 수정']
        for path in (a, b):
            turn.add_write(str(path), '', original=OLD_SP)
        self.assertEqual(stop.task_type(turn.request, turn.writes[0], turn), 'rewrite')
        self.assertEqual(stop.task_type(turn.request, turn.writes[1], turn), 'targeted')

    def test_agent_format_only_label_on_framework_csharp_still_needs_erp(self):
        code = 'class XX100100 : FixtureBase\n{\n    void Save()\n    {\n        Run();\n    }\n}\n'
        changed = code.replace('Run();', 'Run();\n' + '        Step();\n' * 20)
        with patch.object(stop, 'FRAMEWORK', re.compile('FixtureBase')):
            turn = self.turn('XX100100.cs', changed, '저장 로직 정리', original=code, skills=('work', 'csharp'))
            turn.answers = ['작업 유형: 동작 보존 정리']
            self.assertTrue(any('erp' in r for r in stop.doc_reasons(turn)))
            sql = self.turn('fixture.sql', OLD_SP.replace('SELECT X', 'SELECT  X'), '조건 하나 고쳐', original=OLD_SP,
                            skills=('work', 'sql'))
            sql.answers = ['작업 유형: 동작 보존 정리']
            with patch.object(stop, 'FRAMEWORK', re.compile('fixture')):
                self.assertTrue(any('erp' in r for r in stop.doc_reasons(sql)))

    def test_relative_skill_path_read_in_the_ace_folder_loads_work(self):
        command = 'Get-Content skills/work/SKILL.md; Get-Content skills/sql/references/lessons.md'
        self.assertEqual(hosts.skills_in(command, str(ROOT)), {'work', 'sql'})
        self.assertEqual(hosts.docs_in(command, str(ROOT)), {'sql'})
        self.assertEqual(hosts.skills_in(command, str(self.dir)), set())
        rows = [{'type': 'user', 'message': {'content': 'fixture.sql 고쳐'}},
                {'type': 'assistant', 'message': {'content': [
                    {'type': 'tool_use', 'id': 'p1', 'name': 'PowerShell', 'input': {'command': command}}]}},
                {'type': 'user', 'message': {'content': [{'type': 'tool_result', 'tool_use_id': 'p1', 'content': 'ok'}]}}]
        self.assertIn('work', hosts.claude_turn(rows, {'cwd': str(ROOT)}).skills)


class RoundTwoAntigravityTests(unittest.TestCase):
    setUp, stop_turn = AntigravityReportTests.setUp, AntigravityReportTests.stop_turn

    def test_subagent_marker_on_an_earlier_event_reaches_the_stop(self):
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
        turn = self.stop_turn([edit, read])
        turn.request, turn.finals = 'fixture.sql 조건 고쳐줘', ['조건을 수정했습니다.']
        self.assertIs(turn.writes[0]['ok'], False)
        self.assertIn('wrote no file', stop.report_reasons(turn)[0])
        state = (self.folder / 'state.json').read_text(encoding='utf-8')
        self.assertNotIn('PRIVATE-MARKER-7731', state)
        self.assertNotIn('private.txt', state)


class GoldenReportTests(unittest.TestCase):
    """rvb-stop (1): every comply golden with a changed .sql/.cs passes the Stop report check with its final.txt."""

    def test_goldens_carry_the_instruction_table(self):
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
