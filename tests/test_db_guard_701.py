"""ACE 7.0.1 DB guard: text-only requests, protected reads, root-only polite approval, registry routes, false blocks."""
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
import ace_db_guard as guard  # noqa: E402

MCP = 'mcp__mssql_PROD_ERP__mssql_run_sql_query'
TEST_MCP = 'mcp__mssql_TEST_ERP__mssql_run_sql_query'


class Base(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.dir = Path(directory.name)
        self.config = self.dir / 'config.json'
        self.config.write_text('{"protected_db":["PROD_ERP"]}', encoding='utf-8')
        self.transcript = self.dir / 'transcript.jsonl'
        for setting in (patch.object(guard, 'CONFIG', str(self.config)),
                        patch.object(guard, 'HUB_DIR', str(self.dir)),
                        patch.dict(os.environ, {'ACE_DISPATCH_CHILD': '', 'CREDIT_FIRST_CHILD': ''})):
            setting.start()
            self.addCleanup(setting.stop)

    ASKED = 'PROD_ERP에 아래 UPDATE를 적용할까요?'  # the agent's confirmation question (user rule for protected DBs)

    def event(self, sql, prompt='', name=MCP, asked=None, **extra):
        records = [{'type': 'user', 'message': {'role': 'user', 'content': 'PROD_ERP 값 고쳐줘'}}]
        asked = self.ASKED if asked is None else asked
        if asked:
            records.append({'type': 'assistant', 'message': {'role': 'assistant', 'content': [{'type': 'text', 'text': asked}]}})
        records.append({'type': 'user', 'message': {'role': 'user', 'content': prompt}})
        self.transcript.write_text(''.join(json.dumps(r, ensure_ascii=False) + '\n' for r in records), encoding='utf-8')
        return {'tool_name': name, 'tool_input': {'query': sql}, 'transcript_path': str(self.transcript), **extra}

    def shell(self, command, prompt=''):
        event = self.event('', prompt, name='Bash')
        event['tool_input'] = {'command': command}
        return event

    def registry(self, **connections):
        (self.dir / 'connections.json').write_text(json.dumps({'port': 8765, 'connections': connections}),
                                                   encoding='utf-8')


class FalseBlockTests(Base):
    """Plan §4 step 7: the 7.0.1 false blocks stay fixed."""

    def test_non_sql_shell_commands_pass_with_a_protected_db(self):
        for command in ('npm.cmd install', r'.\build.cmd', 'dotnet build Fixture.sln', 'git status',
                        'python -B scripts/check_public.py', 'printf ok > notes.md'):
            with self.subTest(command=command):
                self.assertIsNone(guard.decide(self.shell(command)))
        for tool in ('mcp__filesystem__write_file', 'mcp__orca__send', 'Agent'):
            with self.subTest(tool=tool):
                self.assertIsNone(guard.decide({'tool_name': tool, 'tool_input': {'path': 'x', 'content': 'UPDATE T'}}))

    def test_protected_reads_with_functions_pass(self):
        for sql in ("SELECT DBO.F_ITEMNM(A.ITEMCD) AS ITEMNM FROM XX100T A WHERE A.DOCNO = '1'",
                    "SELECT STUFF((SELECT ',' + ITEMCD FROM XX100T FOR XML PATH('')), 1, 1, '')",
                    "SELECT CHARINDEX('A', NAME), ISNULL(QTY, 0) FROM XX100T",
                    "SELECT OBJECT_DEFINITION(OBJECT_ID('dbo.SP_FIXTURE_SAVE'))",
                    "EXEC sp_helptext 'SP_FIXTURE_SAVE'",
                    "IF EXISTS (SELECT 1 FROM XX100T) BEGIN SELECT 1 END ELSE PRINT 'none'"):
            with self.subTest(sql=sql):
                self.assertIsNone(guard.decide(self.event(sql)))

    def test_run_on_live_with_the_db_named_by_its_role(self):
        sql = "UPDATE XX100T SET QTY = 0 WHERE DOCNO = 'A1'"
        for prompt in ('운영에 반영해', '운영 DB에 반영해줘', 'PROD_ERP에 적용해', '운영 DB에 반영해줄래?',
                       '운영에 적용해 주실래요?'):
            with self.subTest(prompt=prompt):
                self.assertIsNone(guard.decide(self.event(sql, prompt)))
        alter = 'ALTER PROCEDURE dbo.SP_FIXTURE_SAVE AS SELECT 1'
        self.assertIsNone(guard.decide(self.event(alter, '운영에 반영해')))

    def test_text_only_request_still_allows_reads(self):
        for prompt in ('DB 조회해서 보정 쿼리 짜줘', 'UPDATE문 줘', '쿼리만 줘'):
            with self.subTest(prompt=prompt):
                self.assertIsNone(guard.decide(self.event('SELECT QTY FROM XX100T WHERE DOCNO = 1', prompt)))
                self.assertIsNone(guard.decide(self.event('SELECT 1', prompt, name=TEST_MCP)))
                # a write is refused on every DB, protected or not
                self.assertEqual(guard.decide(self.event('UPDATE XX100T SET QTY = 0 WHERE DOCNO = 1', prompt,
                                                         name=TEST_MCP)), guard.TEXT_BLOCK)
        # a run verb next to the text request is a run request
        self.assertIsNone(guard.decide(self.event('UPDATE XX100T SET QTY = 0 WHERE DOCNO = 1',
                                                  'UPDATE문 짜서 TEST_ERP에 실행해줘', name=TEST_MCP)))


class ApprovalTests(Base):
    def test_question_negation_and_subagent_never_approve(self):
        sql = "UPDATE XX100T SET QTY = 0 WHERE DOCNO = 'A1'"
        for prompt in ('운영에 반영했어?', '운영에 반영해도 되는지 알려줘', '운영에는 반영하지 말고 확인만 해', ''):
            with self.subTest(prompt=prompt):
                self.assertIn('does not explicitly authorize', guard.decide(self.event(sql, prompt)))
        for marker in ({'agent_id': 'a1'}, {'isSidechain': True}, {'agent_type': 'subagent'}):
            with self.subTest(marker=marker):
                self.assertIn('does not explicitly authorize', guard.decide(self.event(sql, '운영에 반영해', **marker)))
        with patch.dict(os.environ, {'ACE_DISPATCH_CHILD': '1'}):
            self.assertIn('does not explicitly authorize', guard.decide(self.event(sql, '운영에 반영해')))

    def test_exec_of_a_procedure_needs_approval_on_a_protected_db(self):
        self.assertIn('does not explicitly authorize', guard.decide(self.event('EXEC SP_FIXTURE_SELECT @K = 1')))
        self.assertIsNone(guard.decide(self.event('EXEC SP_FIXTURE_SELECT @K = 1', '운영에서 실행해')))
        self.assertIsNone(guard.decide(self.event('EXEC SP_FIXTURE_SELECT @K = 1', name=TEST_MCP)))

    def test_update_or_delete_without_where_needs_the_whole_table(self):
        for sql in ('UPDATE XX100T SET QTY = 0', 'DELETE FROM XX100T'):
            with self.subTest(sql=sql):
                self.assertIn('without WHERE', guard.decide(self.event(sql, '운영에 반영해')))
                self.assertIsNone(guard.decide(self.event(sql, '운영 XX100T 전체에 반영해')))

    def test_antigravity_child_conversation_cannot_approve(self):
        event = {'toolCall': {'name': 'call_mcp_tool', 'args': {
            'ServerName': 'mssql_PROD_ERP', 'ToolName': 'run_sql_query',
            'Arguments': {'query': "UPDATE XX100T SET QTY = 0 WHERE DOCNO = 'A1'"}}},
            'lastUserInput': '운영에 반영해', 'conversationId': 'c1'}
        self.assertIsNone(guard.decide(ag.ag_guard_event(event)))
        self.assertIsNotNone(guard.decide(ag.ag_guard_event({**event, 'isSubagent': True})))
        self.assertIsNotNone(guard.decide(ag.ag_guard_event({**event, 'parentConversationId': 'root'})))


class RouteTests(Base):
    def test_sqlcmd_target_is_matched_against_the_registry(self):
        self.registry(PROD_ERP={'server': 'prod-host', 'database': 'ERP'},
                      TEST_ERP={'server': 'test-host,1433', 'database': 'ERP'})
        write = 'UPDATE XX100T SET QTY = 0 WHERE DOCNO = 1'
        # the same database name on the test server is not the protected one
        self.assertIsNone(guard.decide(self.shell('sqlcmd -S test-host -d ERP -Q "%s"' % write)))
        self.assertIn('does not explicitly authorize',
                      guard.decide(self.shell('sqlcmd -S prod-host -d ERP -Q "%s"' % write)))
        self.assertIsNone(guard.decide(self.shell('sqlcmd -S prod-host -d ERP -Q "%s"' % write, 'PROD_ERP에 반영해')))
        self.assertEqual(guard.decide(self.shell('sqlcmd -S prod-host -Q "%s"' % write)), guard.BAD_TARGET)
        self.assertIsNone(guard.decide(self.shell('sqlcmd -S other-host -Q "%s"' % write)))
        self.assertIsNone(guard.decide(self.shell('Invoke-Sqlcmd -ServerInstance prod-host -Database ERP '
                                                  '-Query "SELECT 1"')))

    def test_another_alias_of_the_protected_database_is_protected(self):
        self.registry(PROD_ERP={'server': 'prod-host', 'database': 'ERP'},
                      PROD_COPY={'server': 'PROD-HOST', 'database': 'erp'})
        sql = "UPDATE XX100T SET QTY = 0 WHERE DOCNO = 'A1'"
        self.assertIn('does not explicitly authorize',
                      guard.decide(self.event(sql, name='mcp__mssql_PROD_COPY__mssql_run_sql_query')))

    def test_broken_registry_fails_closed_only_with_protection(self):
        (self.dir / 'connections.json').write_text('{"connections": []}', encoding='utf-8')
        self.assertEqual(guard.decide(self.event('UPDATE XX100T SET QTY = 0 WHERE DOCNO = 1')), guard.BAD_CONFIG)
        self.assertIsNone(guard.decide(self.event('SELECT 1')))
        self.config.write_text('{"protected_db":[]}', encoding='utf-8')
        self.assertIsNone(guard.decide(self.event('UPDATE XX100T SET QTY = 0 WHERE DOCNO = 1')))


if __name__ == '__main__':
    unittest.main()


class ConfirmTests(Base):
    """User rule: on a protected DB the agent asks "<DB>에 적용할까요?" and runs the write only after a yes."""
    SQL = "UPDATE FIXTURE_T SET X = 1 WHERE K = 'A'"

    def test_instruction_alone_is_not_enough(self):
        self.assertIn('적용할까요', guard.decide(self.event(self.SQL, 'PROD_ERP에 반영해', asked='')))

    def test_yes_after_the_question_runs(self):
        for reply in ('네', '응 적용해', 'ㅇㅇ', '진행해', 'PROD_ERP에 반영해'):
            with self.subTest(reply=reply):
                self.assertIsNone(guard.decide(self.event(self.SQL, reply)))

    def test_question_about_another_db_or_a_no_does_not_count(self):
        self.assertIsNotNone(guard.decide(self.event(self.SQL, '네', asked='TEST_ERP에 적용할까요?')))
        for reply in ('아니 하지 마', '적용하지 말고 쿼리만 줘', '잠깐'):
            with self.subTest(reply=reply):
                self.assertIsNotNone(guard.decide(self.event(self.SQL, reply)))


class AskOnceTests(Base):
    """The tern chat (2026-12-02): after one question, any go-ahead counts; never ask twice."""
    SQL = "UPDATE FIXTURE_T SET X = 1 WHERE K = 'A'"

    def convo(self, *turns):
        records = []
        for role, text in turns:
            if role == 'user':
                records.append({'type': 'user', 'message': {'role': 'user', 'content': text}})
            else:
                records.append({'type': 'assistant', 'message': {'role': 'assistant', 'content': [{'type': 'text', 'text': text}]}})
        self.transcript.write_text(''.join(json.dumps(r, ensure_ascii=False) + '\n' for r in records), encoding='utf-8')
        return {'tool_name': MCP, 'tool_input': {'query': self.SQL}, 'transcript_path': str(self.transcript)}

    def test_angry_reminder_without_db_name_counts(self):
        ev = self.convo(('user', 'PROD_ERP SP 고쳐서 적용해'), ('assistant', 'PROD_ERP에 아래 두 SP를 적용할까요?'),
                             ('user', '아 내가 적용하라고 했잖아'))
        self.assertIsNone(guard.decide(ev))

    def test_go_ahead_survives_later_turns_and_other_statements(self):
        ev = self.convo(('assistant', 'PROD_ERP SP 적용은 답을 기다리고 있습니다'), ('user', 'ㅇㅇ 그거 넣어줘'),
                             ('assistant', '적용합니다.'), ('user', '몇번 물어보냐'))
        self.assertIsNone(guard.decide(ev))

    def test_no_question_yet_or_a_stop_blocks(self):
        self.assertIsNotNone(guard.decide(self.convo(('user', 'PROD_ERP에 적용해'))))
        ev = self.convo(('assistant', 'PROD_ERP에 적용할까요?'), ('user', '네'), ('user', '아니 잠깐 하지 마'))
        self.assertIsNotNone(guard.decide(ev))
