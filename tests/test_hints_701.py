"""Hints: a short reply after a change gets the conditional correction hint, DB runs count as prior work,
credit once per Claude Code session. The user's words are never classified."""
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
import ace_state  # noqa: E402

WEAK = '왜 이렇게 했어?'


class Base(unittest.TestCase):
    def setUp(self):
        env = patch.dict(os.environ, {'ACE_DISPATCH_CHILD': '', 'CREDIT_FIRST_CHILD': ''})
        env.start()
        self.addCleanup(env.stop)


class CorrectionTests(Base):
    def test_a_short_reply_after_a_change_gets_the_conditional_hint(self):
        # whether the reply objects is the model's judgment: protests, praise and ordinary follow-ups are alike
        for t in ('뭐하냐??', WEAK, '그게 아니고', '좋아 다음 거', '미친 듯이 빨라졌네', 'ㅡㅡ'):
            with self.subTest(prompt=t):
                self.assertFalse(hints.correction({'_previous_edit': False}, t))
                self.assertTrue(hints.correction({'_previous_edit': True}, t))
                self.assertEqual(hints.prompt_hint({'prompt': t, '_previous_edit': True}), hints.LESSON)
        long_request = 'XX100100 조회조건에 품목 추가해줘. ' * 12  # a new task description, not a reaction
        self.assertFalse(hints.correction({'_previous_edit': True}, long_request))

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
                    'Arguments': {'Query': 'EXEC SP_FIXTURE_SELECT'}}}, 'result': '{"rows": []}'}
                ag.antigravity('PostToolUse', run, lambda _: [])
                ag.antigravity('Stop', {**old, 'fullyIdle': True}, lambda _: [])
                self.assertEqual(ag_context.pre_invocation({**old, 'lastUserInput': WEAK}), [hints.LESSON])


class CreditTests(Base):
    def test_prompts_never_get_the_credit_hint(self):
        with patch.object(hints, 'credit_hint', return_value=hints.CREDIT):
            for host in ('claude', 'codex', 'antigravity'):
                self.assertIsNone(hints.prompt_hint({'prompt': 'fixture.sql 고쳐줘'}, host))

    def test_antigravity_context_never_injects_credit(self):
        with tempfile.TemporaryDirectory() as folder:
            with patch.object(ag, '_ag_state_path', return_value=str(Path(folder) / 'state.json')), patch.object(
                    hints, 'credit_hint', return_value=hints.CREDIT):
                event = {'conversationId': 'fixture', 'lastUserInput': 'fixture.cs 수정해줘'}
                self.assertEqual(ag_context.pre_invocation(event), [])

    def test_credit_comes_once_at_session_start_on_claude_code_only(self):
        payload = json.dumps({'cwd': str(ROOT)}).encode('utf-8')
        for host, expected in (('claude', True), ('codex', False)):
            with self.subTest(host=host), patch.object(hints, 'credit_hint', return_value=hints.CREDIT):
                out = io.BytesIO()
                stdin = io.TextIOWrapper(io.BytesIO(payload))
                stdout = io.TextIOWrapper(out)
                with patch.object(sys, 'stdin', stdin), patch.object(sys, 'stdout', stdout):
                    ace_state.main(['SessionStart', '--host', host])
                    stdout.flush()
                self.assertEqual(hints.CREDIT.encode('utf-8') in out.getvalue(), expected)
                self.assertIn(b'Precedence', out.getvalue())


if __name__ == '__main__':
    unittest.main()
