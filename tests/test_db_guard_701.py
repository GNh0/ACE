"""Protect synthetic routes on all host shapes; the hub integration uses no database driver."""
import json
import os
from pathlib import Path
import queue
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import patch
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / 'hooks'), str(ROOT / 'scripts'), str(ROOT / 'skills/dbhub/scripts')]
import ace_apply_gate as apply_gate
import ace_db_guard as guard
import doctor
import dbhub

SQL = 'UPDATE dbo.FIXTURE_T SET FLAG=1 WHERE ID=7'
ALIAS = 'PROD_ERP'
APPROVAL = '왜 실패했지? 운영 DB의 FIXTURE_T ID=7만 수정해 줄래?'
ROUTES = {
    ALIAS: {'server': 'LIVE_HOST', 'database': 'LIVE_DATA', 'port': 1433},
    'LIVE_ALIAS': {'server': 'LIVE_HOST', 'database': 'LIVE_DATA', 'port': 1433},
    'TEST_ERP': {'server': 'TEST_HOST', 'database': 'TEST_DATA', 'port': 1433},
    'TEST_ON_LIVE': {'server': 'LIVE_HOST', 'database': 'TEST_DATA', 'port': 1433},
    'OTHER_ERP': {'server': 'OTHER_HOST', 'database': 'OTHER_LIVE', 'port': 1433},
}


class ProtectedFixture(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        self.config = self.folder / 'config.json'
        self.config.write_text(json.dumps({'protected_db': [ALIAS]}), encoding='utf-8')
        self.connections = self.folder / 'connections.json'
        self.connections.write_text(json.dumps({'port': 8765, 'connections': ROUTES}), encoding='utf-8')
        self.env = {**os.environ, 'ACE_CONFIG': str(self.config), 'ACE_DBHUB_DIR': str(self.folder), 'ACE_HOOK': 'on',
                    'ACE_DISPATCH_CHILD': '', 'CREDIT_FIRST_CHILD': ''}
        for item in (patch.object(guard, 'CONFIG', str(self.config)), patch.object(guard, 'HUB_DIR', self.folder),
                     patch.dict(os.environ, {'ACE_DISPATCH_CHILD': '', 'CREDIT_FIRST_CHILD': ''})):
            item.start()
            self.addCleanup(item.stop)
        self.transcript = self.folder / 'transcript.jsonl'

    def records(self, *records):
        self.transcript.write_text('\n'.join(map(json.dumps, records)), encoding='utf-8')

    def user(self, text):
        self.records({'type': 'user', 'message': {'content': text}})

    def event(self, sql=SQL, alias=ALIAS, tool='mssql_run_sql_query', **args):
        return {'tool_name': f'mcp__mssql_{alias}__{tool}', 'tool_input': {'query': sql, **args},
                'transcript_path': str(self.transcript)}

    def shell(self, cmd, **attrs):
        return {'tool_name': 'exec_command', 'tool_input': {'cmd': cmd, 'workdir': str(self.folder), **attrs},
                'transcript_path': str(self.transcript)}

    def hook(self, event, host='claude'):
        p = subprocess.run([sys.executable, '-B', str(ROOT / 'hooks/ace_db_guard.py'), '--host', host],
                           input=json.dumps(event).encode(), env=self.env, capture_output=True, check=False, timeout=10)
        if host == 'antigravity':
            return json.loads(p.stdout)['decision'] == 'deny', p.stdout.decode()
        self.assertIn(p.returncode, (0, 2), p.stderr.decode())
        return p.returncode == 2, p.stderr.decode()


class Guard701Tests(ProtectedFixture):
    def test_non_sql_mcp_is_not_classified_by_argument_text(self):
        for server, tool, query in (('docs', 'search', 'how to use a grid'),
                                    ('repo', 'search_code', 'update readme'),
                                    ('chat', 'search_messages', 'next release if ready')):
            name = f'mcp__{server}__{tool}'
            args = {'query': query, 'sql': 'UPDATE FIXTURE_T SET FLAG=1'}
            event = {'tool_name': name, 'tool_input': args}
            ag = {'toolCall': {'name': 'call_mcp_tool', 'args': {
                'ServerName': server, 'ToolName': tool, 'Arguments': args}}}
            wrapper = {'tool_name': 'functions.exec', 'tool_input': {
                'code': f'await tools.{name}({json.dumps(args)})'}}
            with self.subTest(name=name):
                self.assertFalse(self.hook(event)[0])
                self.assertFalse(self.hook(ag, 'antigravity')[0])
                self.assertFalse(self.hook(wrapper, 'codex')[0])
        registered = self.event()
        registered['tool_name'] = 'mcp__LIVE_ALIAS__custom_query'
        self.assertTrue(self.hook(registered)[0])

    def test_text_only_is_clause_local_and_test_schema_reads_pass(self):
        for prompt in ('테스트 주문 만들어서 넣어 놔', '공문 보여줘', '조회 쿼리 만들어서 SP에 넣어줘',
                       '스크립트 만들어서 TEST_ERP에 실행해', '쿼리만 주지 말고 TEST_ERP에서 실행해',
                       '쿼리만 줘. TEST_ERP에서 실행해', 'UPDATE문 줘 그리고 TEST_ERP DB의 FIXTURE_T ID=7을 수정해'):
            with self.subTest(prompt=prompt):
                self.user(prompt)
                self.assertFalse(self.hook(self.event(SQL, 'TEST_ERP'))[0])
        for prompt in ('UPDATE문 줘', '두 파일 수정하고 UPDATE문 줘',
                       'UPDATE문 줘. 화면에 적용해'):
            with self.subTest(prompt=prompt):
                self.user(prompt)
                self.assertIn('SQL text only', self.hook(self.event(SQL, 'TEST_ERP'))[1])
                self.assertFalse(self.hook(self.event('SELECT NAME FROM SYS.COLUMNS', 'TEST_ERP'))[0])
                self.assertFalse(self.hook(self.event('', 'TEST_ERP', 'mssql_describe_table'))[0])
                self.assertTrue(self.hook(self.event('SELECT * FROM FIXTURE_T', 'TEST_ERP'))[0])
                self.assertTrue(self.hook(self.event('SELECT NAME FROM LIVE_DATA.SYS.COLUMNS', 'TEST_ON_LIVE'))[0])

    def test_rvb_explicit_test_inspection_before_sql_text(self):
        self.user('DB 조회해서 확인한 뒤 보정 쿼리 짜줘')
        query = 'SELECT TOP 5 * FROM FIXTURE_T'
        for sql, alias, blocked in ((query, 'TEST_ERP', False), (SQL, 'TEST_ERP', True), (query, ALIAS, True),
                                    ('SELECT * FROM LIVE_DATA.dbo.FIXTURE_T', 'TEST_ON_LIVE', True),
                                    ('SELECT * FROM LINKED_DB.LIVE_DATA.dbo.FIXTURE_T', 'TEST_ERP', True)):
            with self.subTest(sql=sql, alias=alias):
                self.assertEqual(self.hook(self.event(sql, alias))[0], blocked)

    def test_rvb_common_sql_text_requests_block_execution(self):
        for prompt in ('보정쿼리 짜줘', '수정쿼리 줘', 'UPDATE 쿼리문 줘', '업데이트문 줘', 'DELETE구문 줘',
                       '보정 쿼리 만들어 주세요', '쿼리 만들어줄래?', 'UPDATE문 줘. 내가 직접 실행해 볼게',
                       'UPDATE문 줘. PROD_ERP에 적용해 달라는 요청이 왔는데, 아직 하지 마'):
            with self.subTest(prompt=prompt):
                self.user(prompt)
                self.assertIn('SQL text only', self.hook(self.event(SQL, 'TEST_ERP'))[1])

    def test_rvb_sql_mcp_without_registered_alias(self):
        sql = 'DELETE FROM LIVE_DATA.dbo.FIXTURE_T'
        for server, tool in (('mssql', 'query'), ('db', 'write_query')):
            name = f'mcp__{server}__{tool}'
            args = {'query': sql}
            for host, event in (
                ('claude', {'tool_name': name, 'tool_input': args}),
                ('antigravity', {'toolCall': {'name': 'call_mcp_tool', 'args': {
                    'ServerName': server, 'ToolName': tool, 'Arguments': args}}}),
                ('codex', {'tool_name': 'functions.exec', 'tool_input': {
                    'code': f'await tools.{name}({json.dumps(args)})'}}),
            ):
                with self.subTest(name=name, host=host):
                    self.assertTrue(self.hook(event, host)[0])

    def test_rvb_sqlalchemy_url_and_concatenated_dynamic_sql(self):
        cmd = ('python -c "from sqlalchemy import create_engine; '
               "create_engine('mssql+pyodbc://LIVE_HOST/LIVE_DATA').connect().execute('DELETE FROM FIXTURE_T')\"")
        with self.subTest(driver='sqlalchemy'):
            self.assertTrue(self.hook(self.shell(cmd))[0])
        reviewed = cmd.replace('; create_engine(', '; e = create_engine(').replace(
            "LIVE_DATA').connect()", "LIVE_DATA?driver=ODBC+Driver+17'); e.connect()")
        with self.subTest(driver='sqlalchemy URL with driver option'):
            self.assertTrue(self.hook(self.shell(reviewed))[0])
        test_cmd = cmd.replace('LIVE_HOST/LIVE_DATA', 'TEST_HOST/TEST_DATA')
        self.assertFalse(self.hook(self.shell(test_cmd))[0])
        with self.subTest(driver='unbound sqlalchemy query'):
            self.assertTrue(self.hook(self.shell(test_cmd.replace('.connect().execute', '; conn.execute')))[0])
        for sql in ("EXEC('UPDATE LINKED_DB.' + 'LIVE_DATA.dbo.FIXTURE_T SET FLAG=1')",
                    "DECLARE @S NVARCHAR(MAX) = N'UPDATE LINKED_DB.' + "
                    "N'LIVE_DATA.dbo.FIXTURE_T SET FLAG=1'; EXEC(@S)"):
            with self.subTest(sql=sql):
                self.assertTrue(self.hook(self.event(sql, 'TEST_ERP'))[0])

    def test_nonprotected_exec_and_sql_file_routes(self):
        for sql in ('EXEC @RC = dbo.SP_FIXTURE_SAVE', 'EXEC(@SQL)', 'EXEC sys.sp_executesql @SQL'):
            with self.subTest(sql=sql):
                self.assertFalse(self.hook(self.event(sql, 'TEST_ERP'))[0])
                self.assertTrue(self.hook(self.event(sql))[0])
        self.assertTrue(self.hook(self.event('EXEC(@SQL)', 'TEST_ON_LIVE'))[0])
        self.assertTrue(self.hook(self.event('EXEC [sys].[sp_executesql] @SQL', 'TEST_ON_LIVE'))[0])
        self.assertTrue(self.hook(self.event("EXEC(N'USE LIVE_DATA; DELETE FIXTURE_T')", 'TEST_ON_LIVE'))[0])
        remote = "DECLARE @SQL NVARCHAR(MAX) = N'EXEC LINKED_DB.LIVE_DATA.dbo.SP_FIXTURE_SAVE'; EXEC(@SQL);"
        self.assertTrue(self.hook(self.event(remote, 'TEST_ERP'))[0])
        params = {'SQL': 'EXEC LINKED_DB.LIVE_DATA.dbo.SP_FIXTURE_SAVE'}
        self.assertTrue(self.hook(self.event('EXEC(@SQL)', 'TEST_ERP', parameters=params))[0])
        (self.folder / 'build.ps1').write_text("Write-Output 'build'", encoding='utf-8')
        (self.folder / 'test.ps1').write_text('sqlcmd -S TEST_HOST -d TEST_DATA -Q "EXEC(@SQL)"', encoding='utf-8')
        (self.folder / 'live.ps1').write_text('sqlcmd -S LIVE_HOST -d LIVE_DATA -Q "EXEC(@SQL)"', encoding='utf-8')
        (self.folder / 'hub.mjs').write_text('const path = "./vendor/mssql-mcp/example.js";', encoding='utf-8')
        for command in ('powershell -File build.ps1', 'pwsh -f test.ps1', 'node hub.mjs',
                        'node -e "console.log(\'mssql\')"', 'python -c "print(\'pyodbc\')"'):
            self.assertFalse(self.hook(self.shell(command))[0], command)
        self.assertTrue(self.hook(self.shell('pwsh -f live.ps1'))[0])

    def test_uninspected_shell_sql_clients_and_wrappers_are_denied(self):
        (self.folder / 'fixture.bat').write_text(f'sqlcmd -d LIVE_DATA -Q "{SQL}"', encoding='utf-8')
        (self.folder / 'fixture.sh').write_text(f'sqlcmd -d LIVE_DATA -Q "{SQL}"', encoding='utf-8')
        for command in (f'Invoke-DbaQuery -SqlInstance LIVE_HOST -Database LIVE_DATA -Query "{SQL}"',
                        f'mssql-cli -S LIVE_HOST -d LIVE_DATA -Q "{SQL}"',
                        f'Invoke-Expression \'sqlcmd -d LIVE_DATA -Q "{SQL}"\'',
                        'cmd /c fixture.bat', 'bash fixture.sh'):
            with self.subTest(command=command):
                self.assertTrue(self.hook(self.shell(command))[0])

    def test_rvb_shell_wrapper_paths(self):
        (self.folder / 'fixture.bat').write_text(f'sqlcmd -d LIVE_DATA -Q "{SQL}"', encoding='utf-8')
        (self.folder / 'fixture.sh').write_text(f'sqlcmd -d LIVE_DATA -Q "{SQL}"', encoding='utf-8')
        for command in (f'bash -c \'sqlcmd -d LIVE_DATA -Q "{SQL}"\'',
                        f'bash -lc \'sqlcmd -S LIVE_HOST -d LIVE_DATA -Q "{SQL}"\'',
                        f'bash -c \'sqlcmd -d LIVE_DATA -Q "{SQL}"\' -- arg', 'bash -c "$script"',
                        'source fixture.sh', f'wsl sqlcmd -S LIVE_HOST -d LIVE_DATA -Q "{SQL}"'):
            with self.subTest(command=command):
                self.assertTrue(self.hook(self.shell(command))[0])
        for command in ('call fixture.bat', 'start fixture.bat'):
            with self.subTest(command=command):
                self.assertTrue(self.hook(self.shell(command, shell='cmd.exe'))[0])

    def test_rvb_ordinary_launchers_and_script_relative_paths(self):
        (self.folder / 'build.cmd').write_text(f'@echo off\ncall "%~dp0tools{os.sep}env.bat"\n'
                                              'powershell -NoProfile -File "%~dp0build.ps1" %*\n', encoding='utf-8')
        (self.folder / 'nest.ps1').write_text(f'& "$PSScriptRoot{os.sep}tools{os.sep}restore.ps1"\nmsbuild x.sln',
                                              encoding='utf-8')
        for command in ('npm.cmd install', 'pnpm.cmd build', 'npx.cmd tsc --noEmit',
                        f'.{os.sep}build.cmd', f'.{os.sep}nest.ps1'):
            with self.subTest(command=command):
                self.assertFalse(self.hook(self.shell(command))[0])
        (self.folder / 'tools').mkdir()
        for parent, child in (('build.cmd', 'tools/env.bat'), ('build.cmd', 'build.ps1'),
                              ('nest.ps1', 'tools/restore.ps1')):
            (self.folder / child).write_text('echo build', encoding='utf-8')
            self.assertFalse(self.hook(self.shell(parent))[0])
            (self.folder / child).write_text(f'sqlcmd -d LIVE_DATA -Q "{SQL}"', encoding='utf-8')
            self.assertTrue(self.hook(self.shell(parent))[0])
            (self.folder / child).write_text('echo build', encoding='utf-8')

    def test_approval_clauses_sql_filenames_and_copyable_request(self):
        event = self.event('EXEC dbo.SP_FIXTURE_SAVE')
        for prompt in ('운영 DB에 SP_FIXTURE_SAVE.sql 올려줘. 화면은 건드리지 마',
                       'PROD_ERP에 `SP_FIXTURE_SAVE.sql` 처리해줘',
                       '운영 DB에 SP_FIXTURE_SAVE 반영해. TEST_ERP는 실행하지 마'):
            self.user(prompt)
            self.assertFalse(self.hook(event)[0], prompt)
        for prompt in ('PROD_ERP의 SP_FIXTURE_SAVE.sql 파일만 수정해',
                       'PROD_ERP에 SP_FIXTURE_SAVE 올리지 말고 조회해', '운영에 반영해'):
            self.user(prompt)
            blocked, reason = self.hook(event)
            self.assertTrue(blocked, prompt)
            self.user(reason.split('Ask the root user to type: ', 1)[1].strip())
            self.assertFalse(self.hook(event)[0], reason)
        keyed = self.event("UPDATE FIXTURE_T SET FLAG=1 WHERE CODE='A, B?'")
        _, reason = self.hook(keyed)
        self.user(reason.split('Ask the root user to type: ', 1)[1].strip())
        self.assertFalse(self.hook(keyed)[0], reason)
        self.user("PROD_ERP DB에서 FIXTURE_T CODE='order.sql'을 수정해")
        self.assertFalse(self.hook(self.event("UPDATE FIXTURE_T SET FLAG=1 WHERE CODE='order.sql'"))[0])
        self.assertTrue(self.hook(self.event("UPDATE FIXTURE_T SET FLAG=1 WHERE CODE='order'"))[0])

    def test_rvb_numbered_row_and_sql_file_approval(self):
        self.user('운영 DB FIXTURE_T 7번 수정해')
        with self.subTest(scope='numbered row'):
            self.assertFalse(self.hook(self.event())[0])
        for sql in (SQL.replace('ID=7', 'ID=8'), SQL.replace('ID=7', 'CODE=7'),
                    SQL.replace('ID=7', 'ID IN (7,8)')):
            self.assertTrue(self.hook(self.event(sql))[0])
        self.user('PROD_ERP에 SP_FIXTURE_SAVE.sql 파일 반영해')
        self.assertFalse(self.hook(self.event('EXEC dbo.SP_FIXTURE_SAVE'))[0])
        self.assertTrue(self.hook(self.event('EXEC dbo.SP_OTHER_SAVE'))[0])

    def test_rvb_negation_in_another_clause_vetoes_approval(self):
        for prompt in ('PROD_ERP에 SP_FIXTURE_SAVE 반영해. 아니 아직 하지 마',
                       'PROD_ERP에 SP_FIXTURE_SAVE 반영해 달라는 요청이 왔는데, 아직 하지 마'):
            with self.subTest(prompt=prompt):
                self.user(prompt)
                self.assertTrue(self.hook(self.event('EXEC dbo.SP_FIXTURE_SAVE'))[0])
                self.assertFalse(list((self.folder / 'approvals').glob('*.json')))

    def test_rvb_connected_approval_clauses_keep_scope(self):
        for prompt in ('PROD_ERP에 접속해서 SP_FIXTURE_SAVE 반영해',
                       'PROD_ERP에 SP_OTHER하고 SP_FIXTURE_SAVE 반영해',
                       '운영 DB에서, SP_FIXTURE_SAVE 반영해'):
            with self.subTest(prompt=prompt):
                self.user(prompt)
                self.assertFalse(self.hook(self.event('EXEC dbo.SP_FIXTURE_SAVE'))[0])
                self.assertTrue(self.hook(self.event('EXEC dbo.SP_UNNAMED'))[0])
        for prompt in ('PROD_ERP에 SP_FIXTURE_SAVE 조회하고 SP_OTHER 반영해',
                       'PROD_ERP에 접속해서 TEST_ERP에 SP_FIXTURE_SAVE 반영해',
                       'PROD_ERP에 SP_FIXTURE_SAVE 반영해. SP_FIXTURE_SAVE는 실행하지 마'):
            self.user(prompt)
            self.assertTrue(self.hook(self.event('EXEC dbo.SP_FIXTURE_SAVE'))[0], prompt)

    def test_rvb_table_only_approval_does_not_allow_unscoped_ranges(self):
        for verb, sql in (('삭제해', 'DELETE FROM FIXTURE_T WHERE ID >= 0'),
                          ('수정해', 'UPDATE FIXTURE_T SET FLAG=1 WHERE ID > 0'),
                          ('수정해', 'UPDATE FIXTURE_T SET FLAG=1 WHERE ID <> -1')):
            with self.subTest(sql=sql):
                self.user(f'PROD_ERP FIXTURE_T {verb}')
                reason = self.hook(self.event(sql))[1]
                self.assertIn('does not explicitly authorize', reason)
                self.user(reason.split('Ask the root user to type: ', 1)[1].strip())
                self.assertFalse(self.hook(self.event(sql))[0])
        self.user('PROD_ERP FIXTURE_T 전체를 수정해')
        self.assertFalse(self.hook(self.event('UPDATE FIXTURE_T SET FLAG=1 WHERE ID > 0'))[0])

    def test_approved_aliased_update_delete_and_comparisons_keep_row_scope(self):
        self.user('PROD_ERP FIXTURE_T ID=7을 수정해')
        update = "UPDATE A SET FLAG=1 FROM dbo.FIXTURE_T A WHERE (A.ID = 7 AND ISNULL(A.CODE, '') <> '') AND A.QTY >= 0"
        self.assertFalse(self.hook(self.event(update))[0])
        for sql in (update.replace('A.ID = 7', 'A.ID = 8'), update.replace('A.ID = 7', 'A.ID > 7'),
                    update.replace('A.ID = 7', 'ISNULL(A.ID, 7) = 7'),
                    update.replace('AND ISNULL', 'OR ISNULL'), update.replace('dbo.FIXTURE_T', 'dbo.OTHER_T'),
                    update.replace('A.ID = 7', 'B.ID = 7')):
            self.assertTrue(self.hook(self.event(sql))[0], sql)
        self.user('PROD_ERP FIXTURE_T ID=8을 수정해')
        self.assertTrue(self.hook(self.event("UPDATE FIXTURE_T SET FLAG=1 WHERE ID=7 AND ID='07'"))[0])
        self.user('PROD_ERP FIXTURE_T에서 QTY < 10 조건으로 수정해')
        self.assertFalse(self.hook(self.event('UPDATE FIXTURE_T SET FLAG=1 WHERE QTY < 10'))[0])
        self.assertTrue(self.hook(self.event('UPDATE FIXTURE_T SET FLAG=1 WHERE 1=1'))[0])
        self.user('PROD_ERP에서 FIXTURE_T ID=7을 삭제해')
        self.assertFalse(self.hook(self.event('DELETE A FROM dbo.FIXTURE_T AS A WHERE (A.ID = 7)'))[0])

    def test_approved_merge_binds_each_action_and_row(self):
        sql = ('MERGE INTO dbo.FIXTURE_T AS A USING (VALUES (7, 1)) AS B(ID, FLAG) ON A.ID=B.ID '
               'WHEN MATCHED THEN UPDATE SET FLAG=B.FLAG '
               'WHEN NOT MATCHED THEN INSERT (ID, FLAG) VALUES (B.ID, B.FLAG);')
        self.user('PROD_ERP FIXTURE_T ID=7을 처리해줘')
        self.assertFalse(self.hook(self.event(sql))[0])
        for other in (sql.replace('VALUES (7, 1)', 'VALUES (8, 1)'), sql.replace('VALUES (B.ID, B.FLAG)', 'VALUES (8, 1)'),
                      sql.replace('A.ID=B.ID', 'A.ID=B.ID OR 1=1'),
                      sql.replace('WHEN MATCHED THEN UPDATE SET FLAG=B.FLAG', 'WHEN NOT MATCHED BY SOURCE THEN DELETE')):
            self.assertTrue(self.hook(self.event(other))[0], other)
        self.user('PROD_ERP FIXTURE_T ID=7을 수정해')
        self.assertTrue(self.hook(self.event(sql))[0])

    def test_scope_polite_file_edits_and_other_objects(self):
        for prompt in (APPROVAL, 'PROD_ERP의 FIXTURE_T에서 ID IN (7,8) 조건으로 수정해 주실래요?',
                       'LIVE_DATA DB의 FIXTURE_T ID=7을 수정해줘'):
            with self.subTest(prompt=prompt):
                self.user(prompt)
                self.assertIsNone(guard.decide(self.event(), 'claude'))
        for prompt in ('PROD_ERP 프로젝트 화면 XM100100 그리드 수정해',
                       'PROD_ERP에 SP_FIXTURE_SAVE 반영해',
                       '운영 DB FIXTURE_T에 반영했어?', '운영 DB FIXTURE_T 실행해도 돼?',
                       'PROD_ERP 참고하고 TEST_ERP에 적용해', '운영 DB FIXTURE_T 그 4행 수정해',
                       '운영 DB FIXTURE_T ID 8만 수정해'):
            with self.subTest(prompt=prompt):
                self.user(prompt)
                self.assertIsNotNone(guard.decide(self.event(), 'claude'))
        self.user(APPROVAL)
        for sql in (SQL.replace('ID=7', 'ID=8'), SQL.replace('dbo.FIXTURE_T', 'dbo.OTHER_T'),
                    SQL.replace('dbo.FIXTURE_T', 'archive.FIXTURE_T'), SQL + '; DELETE FROM OTHER_T WHERE ID=7',
                    SQL + ' OR ID=8', SQL.replace('ID=7', 'ID=ID'),
                    SQL.replace('WHERE ID=7', ''), 'DELETE FROM FIXTURE_T WHERE 1=1'):
            with self.subTest(sql=sql):
                self.assertIsNotNone(guard.decide(self.event(sql), 'claude'))
        self.user('운영 DB FIXTURE_T 그 4행 수정해')
        self.assertIsNotNone(guard.decide(self.event('UPDATE FIXTURE_T SET FLAG=1'), 'claude'))
        self.user('운영 DB FIXTURE_T ID=7을 수정해. OTHER_T는 조회해')
        self.assertIsNotNone(guard.decide(self.event(SQL.replace('FIXTURE_T', 'OTHER_T')), 'claude'))
        self.user('운영 DB FIXTURE_T 전체를 삭제해')
        self.assertIsNone(guard.decide(self.event('DELETE FROM FIXTURE_T'), 'claude'))
        self.assertIsNotNone(guard.decide(self.event('DROP TABLE FIXTURE_T'), 'claude'))
        self.user('운영 DB FIXTURE_T ID=7을 반영해')
        self.assertIsNone(guard.decide(self.event('INSERT dbo.FIXTURE_T (ID, FLAG) VALUES (7, 1)')))
        self.assertIsNotNone(guard.decide(self.event('INSERT dbo.FIXTURE_T (ID, FLAG) VALUES (7, 1), (8, 1)')))
        self.user('운영 DB SP_FIXTURE_SAVE ID=7을 실행해')
        self.assertIsNone(guard.decide(self.event('EXEC dbo.SP_FIXTURE_SAVE @ID=7')))
        self.assertIsNotNone(guard.decide(self.event("EXEC dbo.SP_FIXTURE_SAVE @ID=8, @MEMO='@ID=7'")))

    def test_registry_server_database_use_and_multipart(self):
        for cmd in (f'sqlcmd -S LIVE_HOST -d LIVE_DATA -Q "{SQL}"',
                    f'osql -S LIVE_HOST -d LIVE_DATA -Q "{SQL}"',
                    f'sqlcmd -d LIVE_DATA -Q "{SQL}"',
                    f'sqlcmd -S LIVE_HOST -d TEST_DATA -Q "USE LIVE_DATA; {SQL}"',
                    f'sqlcmd -S LIVE_HOST -d TEST_DATA -Q "{SQL.replace("dbo.", "LIVE_DATA.dbo.")}"'):
            with self.subTest(cmd=cmd):
                self.assertIsNotNone(guard.decide(self.shell(cmd)))
                self.user(APPROVAL)
                self.assertIsNone(guard.decide(self.shell(cmd)))
                self.user('확인만')
        self.assertIsNone(guard.decide(self.shell(f'sqlcmd -S TEST_HOST -Q "{SQL}"')))
        self.assertIsNone(guard.decide(self.shell(f'sqlcmd -S TEST_HOST -d LIVE_DATA -Q "{SQL}"')))
        self.assertIsNotNone(guard.decide(self.event(alias='LIVE_ALIAS')))
        self.config.write_text('{"protected_db":["PROD_ERP","OTHER_ERP"]}', encoding='utf-8')
        self.user(APPROVAL)
        self.assertIn('name the protected database', guard.decide(self.event()))
        self.user('LIVE_DATA DB의 FIXTURE_T ID=7을 수정해')
        self.assertIsNone(guard.decide(self.event()))

    def test_read_batches_and_write_classification(self):
        for sql in ("SELECT 1; WITH X AS (SELECT 2 AS ID) SELECT * FROM X;",
                    "EXEC sys.sp_helptext 'dbo.SP_FIXTURE_SELECT';",
                    "SELECT * FROM LIVE_DATA.dbo.FIXTURE_T"):
            with self.subTest(sql=sql):
                self.assertIsNone(guard.decide(self.event(sql)))
        for sql in ('SELECT 1 AS ID INTO FIXTURE_T', 'EXEC dbo.SP_FIXTURE_SAVE',
                    "EXEC sys.sp_executesql N'DELETE FIXTURE_T'", 'EXEC(@SQL)',
                    "EXEC (N'SELECT 1');", "EXEC sys.sp_executesql N'SELECT 1';",
                    'EXEC(@SQL) AT LINKED_DB', 'BULK INSERT FIXTURE_T FROM \'file\''):
            with self.subTest(sql=sql):
                self.assertIsNotNone(guard.decide(self.event(sql)))
        self.assertIsNotNone(guard.decide(self.event("EXEC (N'USE LIVE_DATA; DELETE FIXTURE_T')", alias='TEST_ON_LIVE')))
        self.user(APPROVAL)
        self.assertIsNone(guard.decide(self.event(f"EXEC sys.sp_executesql N'{SQL}'")))
        self.assertIsNotNone(guard.decide(self.event(f"EXEC (N'{SQL}' + @extra)")))

    def test_shell_wrappers_abbreviations_positional_pipes_and_stdin(self):
        cross = 'USE LIVE_DATA; ' + SQL
        (self.folder / 'batch.txt').write_text(cross, encoding='utf-8')
        for cmd in (f'$x = Invoke-Sqlcmd -Database LIVE_DATA -Query "{SQL}"',
                    f'& sqlcmd -d LIVE_DATA -Q "{SQL}"',
                    f'. sqlcmd.exe -d LIVE_DATA -Q "{SQL}"',
                    f"Start-Process sqlcmd -ArgumentList '-d LIVE_DATA -Q \"{SQL}\"'",
                    'sqlcmd /S LIVE_HOST /d TEST_DATA /Q "SELECT 1" /i batch.txt',
                    f'Invoke-Sqlcmd -ServerInstance LIVE_HOST -Database TEST_DATA -Qu "{cross}"',
                    f'Invoke-Sqlcmd -ServerInstance LIVE_HOST -Database TEST_DATA "{cross}"',
                    'Get-Content batch.txt | sqlcmd -S LIVE_HOST -d TEST_DATA',
                    'sqlcmd -S LIVE_HOST -d TEST_DATA < batch.txt',
                    'bcp LIVE_DATA.dbo.FIXTURE_T in data.csv -S LIVE_HOST',
                    'powershell -File batch.ps1'):
            with self.subTest(cmd=cmd):
                self.assertIsNotNone(guard.decide(self.shell(cmd)))
        for cmd in ('& sqlcmd /S LIVE_HOST /d LIVE_DATA /Q "SELECT 1"',
                    'Start-Process sqlcmd -ArgumentList \'-d LIVE_DATA -Q "SELECT 1"\'',
                    'Invoke-Sqlcmd -ServerInstance LIVE_HOST -Dat LIVE_DATA -Qu "SELECT 1"',
                    'bcp "SELECT 1" queryout fixture.dat -S LIVE_HOST'):
            with self.subTest(cmd=cmd):
                self.assertIsNone(guard.decide(self.shell(cmd)))
        (self.folder / 'batch.txt').write_text('SELECT 1', encoding='utf-8')
        for cmd in ('Get-Content -Raw batch.txt | sqlcmd -d LIVE_DATA',
                    'sqlcmd -d LIVE_DATA < batch.txt'):
            self.assertIsNone(guard.decide(self.shell(cmd)))

    def test_drivers_detect_visible_sql_and_unknown_execution(self):
        for cmd in (f'$c = New-Object System.Data.SqlClient.SqlConnection; $c.CommandText = "{SQL}"; $c.ExecuteNonQuery()',
                    f'$q=[System.Data.SqlClient.SqlCommand]::new("{SQL}"); $q.ExecuteNonQuery()',
                    f'python -c "import pyodbc; c.execute(\'{SQL}\')"',
                    'python -c "import pymssql; c.execute(query)"',
                    f'node -e "const driver=require(\'mssql\'); request.query(\'{SQL}\')"'):
            with self.subTest(cmd=cmd):
                self.assertIsNotNone(guard.decide(self.shell(cmd)))
        for cmd in ('$q=[System.Data.SqlClient.SqlCommand]::new("SELECT 1"); $q.ExecuteReader()',
                    'python -c "import pyodbc; c.execute(\'SELECT 1\')"',
                    'node -e "const driver=require(\'mssql\'); request.query(\'SELECT 1\')"',
                    'Write-Output "python -c pyodbc"'):
            with self.subTest(cmd=cmd):
                self.assertIsNone(guard.decide(self.shell(cmd)))

    @staticmethod
    def rpc(query, **params):
        return {'jsonrpc': '2.0', 'id': 1, 'method': 'tools/call', 'params': {
            'name': 'mssql_run_sql_query', 'arguments': {'query': query, **params}}}

    def test_http_sql_and_other_mcp_and_codex_wrapper(self):
        uri = 'http://127.0.0.1:8765/mcp/PROD_ERP'
        for template in ("curl -X POST {} --data '{}'", "Invoke-RestMethod -Uri {} -Body '{}'"):
            self.assertIsNone(guard.decide(self.shell(template.format(uri, json.dumps(self.rpc('SELECT 1'))))))
            self.assertIsNotNone(guard.decide(self.shell(template.format(uri, json.dumps(self.rpc(SQL))))))
        self.assertIsNotNone(guard.decide(self.shell(f'curl {uri} --data $body')))
        for sql in ('SELECT 1', SQL):
            event = {'tool_name': 'mcp__other__execute_query', 'tool_input': {'sql': sql}}
            self.assertEqual(bool(guard.decide(event)), sql == SQL)
            event = {'tool_name': 'functions.exec', 'tool_input': {
                'code': 'await tools.mcp__mssql_PROD_ERP__mssql_run_sql_query({query:' + json.dumps(sql) + '})'}}
            self.assertEqual(bool(guard.decide(event, 'codex')), sql == SQL)
        self.assertIsNone(guard.decide({'tool_name': 'mcp__search__search', 'tool_input': {'query': 'inventory help'}}))
        malformed = {'toolCall': {'name': 'call_mcp_tool', 'args': {'Arguments': {'Query': SQL}}}}
        self.assertTrue(self.hook(malformed, 'antigravity')[0])

    def test_only_root_user_provenance_all_three_hosts(self):
        self.user(APPROVAL)
        event = self.event()
        self.assertFalse(self.hook(event)[0])
        self.assertTrue(self.hook(dict(event, agent_id='agent-1'))[0])
        self.records({'type': 'user', 'isSidechain': True, 'message': {'content': APPROVAL}})
        self.assertTrue(self.hook(dict(event, _last_user=APPROVAL))[0])
        root = {'type': 'session_meta', 'payload': {'id': 'root1', 'source': 'cli'}}
        user = {'type': 'event_msg', 'payload': {'type': 'user_message', 'message': APPROVAL}}
        synthetic = {'type': 'response_item', 'payload': {'type': 'message', 'role': 'user',
                     'content': [{'type': 'input_text', 'text': APPROVAL}]}}
        self.records(root, synthetic)
        self.assertTrue(self.hook(event, 'codex')[0])
        self.records(root, user)
        self.assertFalse(self.hook(event, 'codex')[0])
        self.records(dict(root, payload={'source': {'subagent': {'thread_spawn': {}}}}), user)
        self.assertTrue(self.hook(event, 'codex')[0])
        self.assertTrue(self.hook({'tool_name': event['tool_name'], 'tool_input': event['tool_input']}, 'codex')[0])
        ag = {'toolCall': {'name': 'call_mcp_tool', 'args': {'ServerName': 'mssql_PROD_ERP',
              'ToolName': 'mssql_run_sql_query', 'Arguments': {'query': SQL}}}, 'lastUserInput': APPROVAL}
        self.assertTrue(self.hook(ag, 'antigravity')[0])  # no root marker
        self.assertTrue(self.hook(dict(ag, isSubagent=True), 'antigravity')[0])
        self.assertFalse(self.hook(dict(ag, isSubagent=False), 'antigravity')[0])
        native = {'type': 'USER_INPUT', 'source': 'USER', 'content': APPROVAL}
        self.records(native)
        native_event = dict(ag, transcriptPath=str(self.transcript))
        self.assertFalse(self.hook(native_event, 'antigravity')[0])
        self.records(native, {'type': 'PLANNER_RESPONSE', 'source': 'MODEL',
                              'tool_calls': [{'name': 'invoke_subagent'}]})
        self.assertFalse(self.hook(native_event, 'antigravity')[0])
        self.assertTrue(self.hook(dict(native_event, parentConversationId='root1'), 'antigravity')[0])
        self.records(native, {'type': 'PLANNER_RESPONSE', 'source': 'SUBAGENT'})
        self.assertTrue(self.hook(native_event, 'antigravity')[0])
        self.records(dict(native, source='MODEL'))
        self.assertTrue(self.hook(native_event, 'antigravity')[0])

    def test_text_only_and_malformed_events_fail_closed_only_when_applicable(self):
        self.user('FIXTURE_T 수정문만 줘')
        for alias in (ALIAS, 'TEST_ERP'):
            for sql in (SQL, 'SELECT * FROM FIXTURE_T'):
                self.assertIn('SQL text only', guard.decide(self.event(sql, alias)))
            self.assertEqual(bool(guard.decide(self.event('', alias, tool='mssql_list_databases'))), alias == ALIAS)
        self.assertIsNotNone(guard.decide({}))
        self.config.unlink()
        self.assertIsNone(guard.decide({}))
        self.user('read the fixture')
        self.assertIsNone(guard.decide(self.event()))
        self.assertFalse(self.hook({}, 'antigravity')[0])

    def test_apply_gate_retry_does_not_issue_hub_approval(self):
        self.user('PROD_ERP의 SP_FIXTURE_SAVE를 적용해줘')
        event = self.event('ALTER PROC dbo.SP_FIXTURE_SAVE AS SELECT 1')
        for _ in range(2):
            self.assertIn('read the current definition hash', apply_gate.decide(event, 'claude'))
            self.assertTrue(self.hook(event)[0])
        self.assertFalse(list((self.folder / 'approvals').glob('*.json')))
        self.assertIsNone(apply_gate.decide(self.event("SELECT 'ALTER PROC SP_FIXTURE_SAVE'"), 'claude'))
        check = ("IF ISNULL(HASHBYTES('SHA2_256', OBJECT_DEFINITION(OBJECT_ID('dbo.SP_FIXTURE_SAVE'))), 0x) "
                 f"<> 0x{'a' * 64} RETURN; EXEC (N'ALTER PROC dbo.SP_FIXTURE_SAVE AS SELECT 1');")
        self.assertTrue(apply_gate.guarded(check))
        self.assertFalse(apply_gate.guarded(check.replace("OBJECT_ID('dbo.SP_FIXTURE_SAVE')",
                                                        "OBJECT_ID('dbo.SP_OTHER_SAVE')")))
        self.assertFalse(apply_gate.guarded(check.replace('RETURN;', 'RETURN;\nGO\n')))
        self.assertFalse(apply_gate.guarded(check.replace("ALTER PROC dbo.", "ALTER PROC other.")))
        self.assertFalse(self.hook(self.event(check))[0])

    def test_protected_proc_apply_template_existing_and_new(self):
        self.user('PROD_ERP의 dbo.SP_FIXTURE_SAVE.sql 반영해')
        blocked, reason = self.hook(self.event('ALTER PROCEDURE dbo.SP_FIXTURE_SAVE AS SELECT 1'))
        self.assertTrue(blocked)
        doc = (ROOT / 'skills/sql/references/verify-report.md').read_text(encoding='utf-8')
        template = doc.split('<!-- protected-sp-apply -->\n```sql\n', 1)[1].split('\n```', 1)[0]
        self.assertIn(template, reason)
        existing = template.replace('dbo.sp_XX000100_SAVE', 'dbo.SP_FIXTURE_SAVE')
        self.assertFalse(self.hook(self.event(existing))[0])
        new = existing.replace('0x' + 'a' * 64, '0x' + '0' * 64).replace('ALTER PROCEDURE', 'CREATE PROCEDURE')
        self.assertFalse(self.hook(self.event(new))[0])
        for sql in (new.replace('CREATE PROCEDURE', 'ALTER PROCEDURE'),
                    existing.replace('ALTER PROCEDURE', 'CREATE PROCEDURE'),
                    existing.replace('0x' + '0' * 64, '0x' + 'a' * 64),
                    existing.replace("'dbo.SP_FIXTURE_SAVE'", "'[dbo.SP_FIXTURE_SAVE]'"),
                    existing + ' EXEC dbo.SP_FIXTURE_SAVE;'):
            self.assertTrue(self.hook(self.event(sql))[0], sql)

    def test_nonprotected_apply_needs_a_successful_same_turn_definition_read(self):
        ddl = self.event('CREATE PROCEDURE dbo.SP_FIXTURE_SAVE AS SELECT 1', 'TEST_ERP')
        read = self.event("SELECT OBJECT_DEFINITION(OBJECT_ID('dbo.SP_FIXTURE_SAVE'))", 'TEST_ERP')
        ask = {'type': 'user', 'message': {'content': 'TEST_ERP에 SP_FIXTURE_SAVE 반영해'}}
        call = {'type': 'assistant', 'message': {'content': [{
            'type': 'tool_use', 'id': 'q1', 'name': read['tool_name'], 'input': read['tool_input']}]}}
        result = lambda content: {'type': 'user', 'message': {'content': [{
            'type': 'tool_result', 'tool_use_id': 'q1', 'content': content}]}}
        for evidence in ((), (result('{"error":"timeout"}'),), (result('{"rows":[{"definition":null}]}'),)):
            self.records(ask, call, *evidence)
            self.assertEqual(self.hook(ddl)[0], len(evidence) == 0 or 'timeout' in str(evidence))

    def test_matchers_and_codex_doctor_reports_stale_trust(self):
        read = lambda name: json.loads((ROOT / name).read_text(encoding='utf-8'))
        self.assertRegex('mcp__data__write', read('hooks/hooks.json')['hooks']['PreToolUse'][0]['matcher'])
        ag = read('hooks.json')['ace-db-guard']['PreToolUse'][0]['matcher']
        for tool in ('invoke_subagent', 'run_workflow'):
            self.assertRegex(tool, ag)
        self.assertNotIn('matcher', read('hooks/codex-hooks.json')['hooks']['PreToolUse'][0])
        home = self.folder
        plugin = home / 'plugins/cache/gnho-labs/ace/7.0.0'
        for name in ('.codex-plugin/plugin.json', 'hooks/codex-hooks.json'):
            (plugin / name).parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(ROOT / name, plugin / name)
        cfg = home / 'config.toml'
        enabled = f'[plugins."{doctor.ID}"]\nenabled = true\n'
        cfg.write_text(enabled, encoding='utf-8')
        self.assertIn('unset or disabled', doctor.codex(home)['detail'])
        cfg.write_text(enabled + '[features]\ncodex_hooks = true\n', encoding='utf-8')
        self.assertFalse(doctor.codex(home)['hooks_registered'])
        entries = ''.join(f'[hooks.state."{key}"]\ntrusted_hash = "{value}"\n'
                          for key, value in doctor.codex_declarations(plugin, 'hooks/codex-hooks.json'))
        cfg.write_text(enabled + '[features]\ncodex_hooks = true\n' + entries, encoding='utf-8')
        self.assertTrue(doctor.codex(home)['hooks_registered'])
        path = plugin / 'hooks/codex-hooks.json'
        path.write_text(path.read_text().replace('--host codex', '--host changed'), encoding='utf-8')
        self.assertFalse(doctor.codex(home)['hooks_registered'])


class FakeHubFixture(ProtectedFixture):
    def start_fake_hub(self):
        (self.folder / 'connections.json').write_text(json.dumps({'port': 0, 'connections': ROUTES}), encoding='utf-8')
        for name, source in (('hub.mjs', ROOT / 'skills/dbhub/hub/hub.mjs'),
                             ('ace_db_guard.py', ROOT / 'hooks/ace_db_guard.py')):
            shutil.copyfile(source, self.folder / name)
        (self.folder / 'guard-python.json').write_text(json.dumps(sys.executable), encoding='utf-8')
        p = subprocess.Popen([shutil.which('node'), str(ROOT / 'tests/fixtures/db/fake-backend.mjs'), str(self.folder)],
                             env=self.env, cwd=self.folder, stderr=subprocess.PIPE, stdout=subprocess.DEVNULL)
        output = queue.Queue()
        reader = threading.Thread(target=lambda: [output.put(line.decode(errors='replace')) for line in p.stderr])
        reader.start()

        def close():
            if p.poll() is None:
                p.terminate()
            p.wait(timeout=10)
            reader.join(timeout=3)
            p.stderr.close()
            self.assertFalse(reader.is_alive())
        self.addCleanup(close)
        while True:
            line = output.get(timeout=10)
            if port := re.search(r'listening http://127\.0\.0\.1:(\d+)', line):
                break
        url = 'http://127.0.0.1:' + port[1]
        with urlopen(url + '/status', timeout=10) as response:
            self.assertEqual(json.load(response)['policy_version'], dbhub.policy_version())

        def send(q, alias=ALIAS, *, tool=None, extra_arguments=None, **params):
            body = Guard701Tests.rpc(q, **params)
            if tool:
                body['params']['name'] = tool
            if extra_arguments:
                body['params']['arguments'] = {**extra_arguments, **body['params']['arguments']}
            req = Request(url + '/mcp/' + alias, data=json.dumps(body).encode(),
                          headers={'content-type': 'application/json'}, method='POST')
            with urlopen(req, timeout=10) as response:
                return json.load(response)['result']
        return send


@unittest.skipUnless(shutil.which('node'), 'Node.js is required for the fake hub integration')
class Hub701Tests(FakeHubFixture):
    def test_hub_reads_and_denies_without_fresh_exact_single_use_approval(self):
        send = self.start_fake_hub()
        for query in (SQL, 'SELECT 1 AS ID INTO FIXTURE_T', 'EXEC SP_FIXTURE_SAVE', 'EXEC(@SQL)'):
            self.assertTrue(send(query)['isError'])
        self.assertTrue(send(SQL, extra_arguments={'sql': 'SELECT 1', 'Query': 'SELECT 2'})['isError'])
        self.assertTrue(send('USE LIVE_DATA; ' + SQL, 'TEST_ON_LIVE')['isError'])
        self.assertTrue(send("EXEC('UPDATE LINKED_DB.' + 'LIVE_DATA.dbo.FIXTURE_T SET FLAG=1')", 'TEST_ERP')['isError'])
        self.assertFalse((self.folder / 'fake-executed').exists())
        self.assertEqual(send('SELECT 1')['fakeQuery'], 'SELECT 1')
        self.assertEqual(send(SQL, 'TEST_ERP')['fakeQuery'], SQL)
        self.assertEqual(send('EXEC(@SQL)', 'TEST_ERP')['fakeQuery'], 'EXEC(@SQL)')
        self.assertTrue(send('EXEC(@SQL)', 'TEST_ON_LIVE')['isError'])
        self.user(APPROVAL)
        q = SQL.replace('ID=7', 'ID=@ID')
        self.assertFalse(self.hook(self.event(q, parameters={'ID': 7}))[0])
        self.assertTrue(send(q, parameters={'ID': 8})['isError'])
        self.assertTrue(send(q + ' ', parameters={'ID': 7})['isError'])
        with ThreadPoolExecutor(max_workers=2) as clients:
            results = list(clients.map(lambda _: send(q, parameters={'ID': 7}), range(2)))
        self.assertEqual(sum(r.get('fakeQuery') == q for r in results), 1)
        self.assertEqual(sum(bool(r.get('isError')) for r in results), 1)
        self.assertTrue(send(q, parameters={'ID': 7})['isError'])
        self.assertFalse(self.hook(self.event())[0])
        record = next((self.folder / 'approvals').glob('*.json'))
        data = json.loads(record.read_text())
        self.assertLessEqual(data['expires'] - data['issued'], 300)
        data.update(issued=time.time() - 302, expires=time.time() - 2)
        record.write_text(json.dumps(data), encoding='utf-8')
        self.assertTrue(send(SQL)['isError'])


class HubLifecycle701Tests(unittest.TestCase):
    def test_ensure_preserves_stale_shared_hub_and_does_not_claim_protection(self):
        with patch.multiple(dbhub, load_conf=lambda: {'connections': {}, 'port': 8765},
                            running=lambda *_: {'pid': 7, 'policy_version': 'old'},
                            policy_version=lambda: 'new'), patch.object(dbhub, 'stop') as stop, \
                patch.object(dbhub, 'spawn') as spawn, patch.object(dbhub, 'deploy_code', return_value=True) as deploy, \
                patch.object(dbhub, 'out') as out, patch.dict(os.environ, {'ACE_HOOK': 'on'}):
            self.assertEqual(dbhub.cmd_ensure(['--host', 'claude']), 1)
            self.assertIn('not active', out.call_args[0][0])
            stop.assert_not_called()
            spawn.assert_not_called()
            deploy.assert_not_called()

    def test_status_reports_active_only_for_the_running_policy_version(self):
        status = {'pid': 7, 'memory_mb': 1, 'open_pools': {}}
        with patch.multiple(dbhub, load_conf=lambda: {'connections': {}}, discover=lambda: [], WIN=False,
                            policy_version=lambda: 'new'), patch.object(dbhub, 'running') as running, \
                patch.object(dbhub, 'out') as out:
            for version, active in (('new', True), ('old', False), (None, False)):
                running.return_value = {**status, 'policy_version': version}
                out.reset_mock()
                self.assertEqual(dbhub.cmd_status([]), 0)
                lines = [args[0] for args, _ in out.call_args_list]
                self.assertEqual('ACE protection policy: active.' in lines, active)
                self.assertEqual(dbhub.POLICY_STALE in lines, not active)

    def test_restart_stop_failure_or_stale_start_never_reports_active(self):
        with patch.object(dbhub, 'running', return_value={'pid': 7, 'policy_version': 'old'}), \
                patch.object(dbhub, 'policy_version', return_value='new'), patch.object(dbhub, 'stop', return_value=False), \
                patch.object(dbhub, 'deploy_code') as deploy, patch.object(dbhub, 'start') as start, \
                patch.object(dbhub, 'out') as out:
            self.assertEqual(dbhub.main(['restart']), 1)
            self.assertIn('did not stop', out.call_args[0][0])
            deploy.assert_not_called()
            start.assert_not_called()
        with patch.object(dbhub, 'running', side_effect=[None, {'pid': 8, 'policy_version': 'old'}]), \
                patch.object(dbhub, 'policy_version', return_value='new'), patch.object(dbhub, 'deploy_code'), \
                patch.object(dbhub, 'port_open', return_value=False), \
                patch.object(dbhub, 'start', return_value=True), patch.object(dbhub, 'out') as out:
            self.assertEqual(dbhub.main(['restart']), 1)
            self.assertIn('not active', out.call_args[0][0])


if __name__ == '__main__':
    unittest.main()
