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
sys.path[:0] = [str(ROOT / 'hooks'), str(ROOT / 'scripts')]
import ace_apply_gate as apply_gate
import ace_db_guard as guard
import doctor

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
        for sql in ("USE LIVE_DATA; SELECT 1; WITH X AS (SELECT 2 AS ID) SELECT * FROM X;",
                    "BEGIN TRAN; SELECT 'UPDATE'; ROLLBACK;",
                    "EXEC sys.sp_helptext 'dbo.SP_FIXTURE_SELECT';",
                    "EXEC (N'SELECT 1');", "EXEC sys.sp_executesql N'SELECT 1';",
                    "IF 1=1 SELECT 1; ELSE SELECT 2;",
                    "SELECT * FROM LIVE_DATA.dbo.FIXTURE_T"):
            with self.subTest(sql=sql):
                self.assertIsNone(guard.decide(self.event(sql)))
        for sql in ('SELECT 1 AS ID INTO FIXTURE_T', 'EXEC dbo.SP_FIXTURE_SAVE',
                    "EXEC sys.sp_executesql N'DELETE FIXTURE_T'", 'EXEC(@SQL)',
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
        self.assertTrue(self.hook(native_event, 'antigravity')[0])
        self.records(dict(native, source='MODEL'))
        self.assertTrue(self.hook(native_event, 'antigravity')[0])

    def test_text_only_and_malformed_events_fail_closed_only_when_applicable(self):
        self.user('FIXTURE_T 수정문만 줘')
        for alias in (ALIAS, 'TEST_ERP'):
            for sql in (SQL, 'SELECT 1'):
                self.assertIn('SQL text only', guard.decide(self.event(sql, alias)))
            self.assertIn('SQL text only', guard.decide(self.event('', alias, tool='mssql_list_databases')))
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


@unittest.skipUnless(shutil.which('node'), 'Node.js is required for the fake hub integration')
class Hub701Tests(ProtectedFixture):
    def test_hub_reads_and_denies_without_fresh_exact_single_use_approval(self):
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

        def send(q, alias=ALIAS, *, extra_arguments=None, **params):
            body = Guard701Tests.rpc(q, **params)
            if extra_arguments:
                body['params']['arguments'] = {**extra_arguments, **body['params']['arguments']}
            req = Request(url + '/mcp/' + alias, data=json.dumps(body).encode(),
                          headers={'content-type': 'application/json'}, method='POST')
            with urlopen(req, timeout=10) as response:
                return json.load(response)['result']

        for query in (SQL, 'SELECT 1 AS ID INTO FIXTURE_T', 'EXEC SP_FIXTURE_SAVE', 'EXEC(@SQL)'):
            self.assertTrue(send(query)['isError'])
        self.assertTrue(send(SQL, extra_arguments={'sql': 'SELECT 1', 'Query': 'SELECT 2'})['isError'])
        self.assertTrue(send('USE LIVE_DATA; ' + SQL, 'TEST_ON_LIVE')['isError'])
        self.assertFalse((self.folder / 'fake-executed').exists())
        self.assertEqual(send('USE LIVE_DATA; SELECT 1')['fakeQuery'], 'USE LIVE_DATA; SELECT 1')
        self.assertEqual(send(SQL, 'TEST_ERP')['fakeQuery'], SQL)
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


if __name__ == '__main__':
    unittest.main()
