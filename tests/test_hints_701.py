"""ACE 7.0.1 hints: strong corrections without a prior edit, DB runs count as prior work, credit by host and intent."""
import io
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'hooks'))
import ace_ag_context as ag_context  # noqa: E402
import ace_antigravity as ag  # noqa: E402
import ace_hints as hints  # noqa: E402

WEAK = '왜 이렇게 했어?'


class Base(unittest.TestCase):
    def setUp(self):
        env = patch.dict(os.environ, {'ACE_DISPATCH_CHILD': '', 'CREDIT_FIRST_CHILD': ''})
        env.start()
        self.addCleanup(env.stop)


class CorrectionTests(Base):
    def test_strong_protests_fire_without_a_prior_edit(self):
        for t in ('뭐하냐??', '업데이트문 달라니깐;;', '옆에 두라고 했잖아', ';;', '??', '？？', '다 보라고',
                  '말했잖아요', '라니까요 그거', '뭐 하세요?', '지금 뭐 하는 거예요', '말씀드렸잖아요', '시발 또 이러네'):
            with self.subTest(prompt=t):
                self.assertTrue(hints.correction({'_previous_edit': False}, t))
                self.assertEqual(hints.prompt_hint({'prompt': t, '_previous_edit': False}), hints.LESSON)

    def test_weak_and_ordinary_wording_still_need_prior_work(self):
        for t in (WEAK, '그게 아니고', '하지 마세요', '입고 수량이 잘못된 행 조회해줘', '금액 계산이 틀렸는데 원인 분석해줘',
                  '마감 처리가 왜 자꾸 풀리는지 확인해줘', '하라고 했는데요'):
            with self.subTest(prompt=t):
                self.assertFalse(hints.correction({'_previous_edit': False}, t))
                self.assertTrue(hints.correction({'_previous_edit': True}, t))
        self.assertFalse(hints.correction({'_previous_edit': True}, 'XX100100 조회조건에 품목 추가해줘'))

    def test_previous_db_run_counts_as_prior_work_on_claude_and_codex(self):
        for host in ('claude', 'codex'):
            for result in ('success', 'error', 'sql_error'):
                with self.subTest(host=host, result=result), tempfile.TemporaryDirectory() as folder:
                    p = Path(folder) / 'transcript.jsonl'
                    output = {'success': '{"rows": [{"X": 1}]}', 'error': 'failed',
                              'sql_error': 'Msg 2812, Level 16, State 62 Could not find stored procedure'}[result]
                    if host == 'claude':
                        user = lambda t: {'type': 'user', 'message': {'content': t}}
                        records = [user('SP 돌려봐'), {'type': 'assistant', 'message': {'content': [
                            {'type': 'tool_use', 'id': 'q', 'name': 'mcp__mssql_TEST_ERP__run_sql_query',
                             'input': {'query': 'EXEC SP_FIXTURE_SELECT'}}]}},
                            {'type': 'user', 'message': {'content': [
                                {'type': 'tool_result', 'tool_use_id': 'q', 'is_error': result == 'error',
                                 'content': output}]}}]
                    else:
                        response = lambda **x: {'type': 'response_item', 'payload': x}
                        user = lambda t: response(type='message', role='user',
                                                  content=[{'type': 'input_text', 'text': t}])
                        records = [user('SP 돌려봐'),
                                   response(type='function_call', name='mcp__mssql_TEST_ERP__run_sql_query',
                                            call_id='q', arguments=json.dumps({'query': 'EXEC SP_FIXTURE_SELECT'})),
                                   response(type='function_call_output', call_id='q', is_error=result == 'error',
                                            output=output)]
                    records.append(user(WEAK))
                    p.write_text('\n'.join(map(json.dumps, records)), encoding='utf-8')
                    self.assertEqual(hints.correction({'prompt': WEAK, 'transcript_path': str(p)}, WEAK),
                                     result == 'success')

    def test_antigravity_previous_sql_run_counts_as_prior_work(self):
        with tempfile.TemporaryDirectory() as folder:
            with patch.object(ag, '_ag_state_path', return_value=str(Path(folder) / 'state.json')), patch.object(
                    ag, 'save_work_state'), patch.object(hints, 'credit_hint', return_value=None):
                old = {'conversationId': 'fixture', 'lastUserInput': 'SP 돌려봐'}
                self.assertEqual(ag_context.pre_invocation(old), [])
                run = {**old, 'toolCall': {'name': 'call_mcp_tool', 'args': {
                    'ServerName': 'mssql_TEST_ERP', 'ToolName': 'run_sql_query',
                    'Arguments': {'Query': 'EXEC SP_FIXTURE_SELECT'}}}}
                ag.antigravity('PostToolUse', run, lambda _: [])
                ag.antigravity('Stop', {**old, 'fullyIdle': True}, lambda _: [])
                self.assertEqual(ag_context.pre_invocation({**old, 'lastUserInput': WEAK}), [hints.LESSON])


class CreditTests(Base):
    def test_credit_only_on_claude_code(self):
        with patch.object(hints, 'credit_hint', return_value=hints.CREDIT):
            self.assertEqual(hints.prompt_hint({'prompt': 'fixture.sql 고쳐줘'}), hints.CREDIT)
            self.assertEqual(hints.prompt_hint({'prompt': 'fixture.sql 고쳐줘'}, 'claude'), hints.CREDIT)
            for host in ('codex', 'antigravity'):
                self.assertIsNone(hints.prompt_hint({'prompt': 'fixture.sql 고쳐줘'}, host))

    def test_credit_only_for_edit_requests_not_reviews(self):
        with patch.object(hints, 'credit_hint', return_value=hints.CREDIT):
            for t in ('여러 파일 검토해줘', '저장소 전체 리뷰해줘', 'review the update across the repo',
                      '이 SP 분석해줘', 'ACE 7.0 릴리스를 검토하고 문제를 보고해줘'):
                with self.subTest(prompt=t):
                    self.assertIsNone(hints.prompt_hint({'prompt': t}))
            for t in ('여러 파일 검토하고 수정해줘', '이 화면 고쳐주시겠어요?', 'fixture.cs 수정해 주세요',
                      'fix the grid in fixture.cs'):
                with self.subTest(prompt=t):
                    self.assertEqual(hints.prompt_hint({'prompt': t}), hints.CREDIT)

    def test_antigravity_context_never_injects_credit(self):
        with tempfile.TemporaryDirectory() as folder:
            with patch.object(ag, '_ag_state_path', return_value=str(Path(folder) / 'state.json')), patch.object(
                    hints, 'credit_hint', return_value=hints.CREDIT):
                event = {'conversationId': 'fixture', 'lastUserInput': 'fixture.cs 수정해줘'}
                self.assertEqual(ag_context.pre_invocation(event), [])

    def test_main_passes_the_host_argument(self):
        payload = json.dumps({'prompt': 'fixture.sql 고쳐줘'}).encode('utf-8')
        for host, expected in (('codex', b''), ('claude', hints.CREDIT.encode('utf-8'))):
            with self.subTest(host=host), patch.object(hints, 'credit_hint', return_value=hints.CREDIT):
                out = io.BytesIO()
                stdin = io.TextIOWrapper(io.BytesIO(payload))
                stdout = io.TextIOWrapper(out)
                with patch.object(sys, 'stdin', stdin), patch.object(sys, 'stdout', stdout):
                    hints.main(['UserPromptSubmit', '--host', host])
                    stdout.flush()
                self.assertIn(expected, out.getvalue())
                if not expected:
                    self.assertEqual(out.getvalue(), b'')


if __name__ == '__main__':
    unittest.main()
