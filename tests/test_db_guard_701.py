"""DB guard: protected writes run after the agent asked about that DB and the user answered; registry routes."""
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
                        patch.dict(os.environ, {'ACE_DISPATCH_CHILD': ''})):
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

    def test_reads_pass_and_unprotected_writes_are_left_to_the_model(self):
        # "SQL as text only" is the model's call: the hook never reads the request to block a write
        for prompt in ('DB 조회해서 보정 쿼리 짜줘', 'UPDATE문 줘', '쿼리만 줘'):
            with self.subTest(prompt=prompt):
                self.assertIsNone(guard.decide(self.event('SELECT QTY FROM XX100T WHERE DOCNO = 1', prompt, asked='')))
                self.assertIsNone(guard.decide(self.event('UPDATE XX100T SET QTY = 0 WHERE DOCNO = 1', prompt,
                                                          name=TEST_MCP, asked='')))


class ApprovalTests(Base):
    def test_subagent_and_dispatch_never_approve(self):
        sql = "UPDATE XX100T SET QTY = 0 WHERE DOCNO = 'A1'"
        for marker in ({'agent_id': 'a1'}, {'isSidechain': True}, {'agent_type': 'subagent'}):
            with self.subTest(marker=marker):
                self.assertIn('have not asked', guard.decide(self.event(sql, '네', **marker)))
        with patch.dict(os.environ, {'ACE_DISPATCH_CHILD': '1'}):
            self.assertIn('have not asked', guard.decide(self.event(sql, '네')))

    def test_exec_of_a_procedure_needs_approval_on_a_protected_db(self):
        self.assertIn('have not asked', guard.decide(self.event('EXEC SP_FIXTURE_SELECT @K = 1', asked='')))
        self.assertIsNone(guard.decide(self.event('EXEC SP_FIXTURE_SELECT @K = 1', '네')))
        self.assertIsNone(guard.decide(self.event('EXEC SP_FIXTURE_SELECT @K = 1', name=TEST_MCP, asked='')))

    def test_update_or_delete_without_where_states_every_row(self):
        for sql in ('UPDATE XX100T SET QTY = 0', 'DELETE FROM XX100T'):
            with self.subTest(sql=sql):
                self.assertIn('without WHERE', guard.decide(self.event(sql, '전체 다 해')))
                self.assertIsNone(guard.decide(self.event(sql + ' WHERE 1 = 1', '네')))

    def test_antigravity_uses_its_transcript_or_its_own_prompt(self):
        sql = "UPDATE XX100T SET QTY = 0 WHERE DOCNO = 'A1'"
        event = {'toolCall': {'name': 'call_mcp_tool', 'args': {
            'ServerName': 'mssql_PROD_ERP', 'ToolName': 'run_sql_query', 'Arguments': {'query': sql}}},
            'lastUserInput': '운영에 반영해', 'conversationId': 'c1'}
        # no transcript: a pass is "ask", the host's own permission prompt; a child never passes
        self.assertIsNone(guard.decide(ag.ag_guard_event(event)))
        self.assertIsNotNone(guard.decide(ag.ag_guard_event({**event, 'isSubagent': True})))
        self.assertIsNotNone(guard.decide(ag.ag_guard_event({**event, 'parentConversationId': 'root'})))
        path = self.dir / 'ag.jsonl'
        event['transcriptPath'] = str(path)
        rows = [{'type': 'USER_INPUT', 'content': '운영에 반영해'}]
        path.write_text(''.join(json.dumps(r, ensure_ascii=False) + '\n' for r in rows), encoding='utf-8')
        self.assertIn('have not asked', guard.decide(ag.ag_guard_event(event)))
        rows += [{'type': 'PLANNER_RESPONSE', 'source': 'MODEL', 'content': 'PROD_ERP에 적용할까요?'},
                 {'type': 'USER_INPUT', 'content': 'ㅇㅋ'}]
        path.write_text(''.join(json.dumps(r, ensure_ascii=False) + '\n' for r in rows), encoding='utf-8')
        self.assertIsNone(guard.decide(ag.ag_guard_event(event)))


class RouteTests(Base):
    def test_sqlcmd_target_is_matched_against_the_registry(self):
        self.registry(PROD_ERP={'server': 'prod-host', 'database': 'ERP'},
                      TEST_ERP={'server': 'test-host,1433', 'database': 'ERP'})
        write = 'UPDATE XX100T SET QTY = 0 WHERE DOCNO = 1'
        # the same database name on the test server is not the protected one
        self.assertIsNone(guard.decide(self.shell('sqlcmd -S test-host -d ERP -Q "%s"' % write)))
        self.assertIn('have not asked',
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
        self.assertIn('have not asked',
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

    def test_an_answer_after_the_question_runs_whatever_its_words(self):
        # whether the answer agrees is the model's judgment; the hook never reads the words
        for reply in ('네', '응 적용해', 'ㅇㅇ', '진행해', '그렇게 해', '아까 말한 대로'):
            with self.subTest(reply=reply):
                self.assertIsNone(guard.decide(self.event(self.SQL, reply)))

    def test_question_about_another_db_or_no_answer_does_not_count(self):
        self.assertIsNotNone(guard.decide(self.event(self.SQL, '네', asked='TEST_ERP에 적용할까요?')))
        self.assertIsNotNone(guard.decide(self.event(self.SQL, '')))

    def test_mcp_server_name_in_config_or_question_is_the_connection(self):
        self.config.write_text('{"protected_db":["mssql_PROD_ERP"]}', encoding='utf-8')
        self.assertEqual(guard.protected(), ['PROD_ERP'])
        self.assertIn('have not asked', guard.decide(self.event(self.SQL, '네', asked='')))
        self.assertIsNone(guard.decide(self.event(self.SQL, '네')))
        self.config.write_text('{"protected_db":["PROD_ERP"]}', encoding='utf-8')
        self.assertIsNone(guard.decide(self.event(self.SQL, '네', asked='mssql_PROD_ERP에 적용할까요?')))
        self.assertIsNone(guard.decide(self.event(self.SQL, '네', asked='MSSQL_PROD_ERP에 적용할까요?')))
        # one question opens one DB: a longer name never confirms this one
        for asked in ('PROD_ERP2에 적용할까요?', 'mssql_PROD_ERP2에 적용할까요?'):
            with self.subTest(asked=asked):
                self.assertIsNotNone(guard.decide(self.event(self.SQL, '네', asked=asked)))
        self.config.write_text('{"protected_db":["mssql_"]}', encoding='utf-8')
        self.assertEqual(guard.decide(self.event(self.SQL, '네')), guard.BAD_CONFIG)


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
        ev = self.convo(('assistant', 'PROD_ERP에 SP를 적용할까요?'), ('user', 'ㅇㅇ 그거 넣어줘'),
                             ('assistant', '적용합니다.'), ('user', '몇번 물어보냐'))
        self.assertIsNone(guard.decide(ev))

    def test_no_question_yet_blocks(self):
        self.assertIsNotNone(guard.decide(self.convo(('user', 'PROD_ERP에 적용해'))))
        self.assertIsNotNone(guard.decide(self.convo(('user', 'PROD_ERP에 적용해'), ('assistant', '적용할까요?'),
                                                     ('user', '네'))))  # the question did not name the DB
