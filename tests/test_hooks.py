import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'hooks'))
import ace_ag_context as ag_context
import ace_antigravity as ag
import ace_apply_gate as apply_gate
import ace_db_guard as guard
import ace_hints as hints
import ace_hosts as hosts
import ace_state as state
import ace_stop_check as stop


class GuardTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.config = Path(directory.name) / 'config.json'
        self.config.write_text('{"protected_db":["PROD_ERP"]}', encoding='utf-8')
        for setting in (patch.object(guard, 'CONFIG', str(self.config)),
                        patch.object(guard, 'HUB_DIR', str(self.config.parent)),
                        patch.dict(os.environ, {'ACE_DISPATCH_CHILD': ''})):
            setting.start()
            self.addCleanup(setting.stop)

    def approved(self):
        """A transcript where the agent asked about PROD_ERP and the user answered."""
        path = self.config.with_name('approved.jsonl')
        rows = [{'type': 'assistant', 'message': {'role': 'assistant', 'content': [
                    {'type': 'text', 'text': 'PROD_ERP에 적용할까요?'}]}},
                {'type': 'user', 'message': {'role': 'user', 'content': '응'}}]
        path.write_text(''.join(json.dumps(r, ensure_ascii=False) + '\n' for r in rows), encoding='utf-8')
        return {'transcript_path': str(path)}

    def event(self, sql, approved=False, name='mcp__mssql_PROD_ERP__mssql_run_sql_query'):
        return {'tool_name': name, 'tool_input': {'query': sql}, **(self.approved() if approved else {})}

    def test_protected_write_needs_an_answered_question_and_a_where(self):
        sql = 'UPDATE FIXTURE_T SET X = 1'
        self.assertIn('have not asked', guard.decide(self.event(sql + " WHERE K = '1'")))
        self.assertIsNone(guard.decide(self.event(sql + " WHERE K = '1'", True)))
        self.assertIn('without WHERE', guard.decide(self.event(sql, True)))
        self.assertIsNone(guard.decide(self.event(sql + ' WHERE 1 = 1', True)))

    def test_review_write_forms(self):
        for sql in [
            'SELECT X INTO COPY_T FROM FIXTURE_T', 'UPDATE TOP (2) FIXTURE_T SET X = 2',
            'UPDATE FIXTURE_T WITH (ROWLOCK) SET X = 2',
            "SELECT '--'; UPDATE FIXTURE_T SET X = 1",
            "EXEC SP_EXECUTESQL N'UPDATE FIXTURE_T SET X = 1'",
            "EXEC SYS.[SP_EXECUTESQL] @STMT = N'UPDATE FIXTURE_T SET X = 1'",
            'EXEC(@SQL)', "EXEC (N'DELETE FIXTURE_T')", 'EXEC SP_FIXTURE_REMOVE',
            '/* outer /* inner */ still comment */ MERGE INTO FIXTURE_T USING S ON 1=1 WHEN MATCHED THEN DELETE;',
            'INSERT FIXTURE_T VALUES (1)', 'DELETE FROM FIXTURE_T', 'TRUNCATE TABLE FIXTURE_T',
            'CREATE TABLE FIXTURE_T (X INT)', 'ALTER TABLE FIXTURE_T ADD Y INT', 'DROP TABLE FIXTURE_T',
        ]:
            with self.subTest(sql=sql):
                self.assertEqual(guard.sql_effect(sql), 'write')
                self.assertIsNotNone(guard.decide(self.event(sql)))

    def test_read_only_sql_and_dynamic_literals(self):
        for sql in [
            "SELECT '-- UPDATE FIXTURE_T', '/* DELETE */', 'quote''--' -- DROP",
            '/* outer /* inner */ UPDATE FIXTURE_T */ SELECT [UPDATE] FROM FIXTURE_T',
            "EXEC sp_helptext 'SP_FIXTURE_SELECT'",
            "EXEC SYS.SP_EXECUTESQL\n @STMT = N'SELECT @X', \n @PARAMS = N'@X INT', \n @X = 1",
            "EXEC (N'SELECT ''--''')",
            'DECLARE @X INT; SET @X = 1; SELECT @X;',
        ]:
            with self.subTest(sql=sql):
                self.assertEqual(guard.sql_effect(sql), 'read')
                self.assertIsNone(guard.decide(self.event(sql)))

    def test_fail_closed_config_parse_and_target(self):
        sql = 'UPDATE FIXTURE_T SET X = 1'
        self.assertIsNone(guard.decide(self.event(sql, name='mcp__mssql_TEST_ERP__mssql_run_sql_query')))
        self.assertEqual(guard.decide(self.event(sql, name='mssql_run_sql_query')), guard.BAD_TARGET)
        self.assertEqual(guard.decide(self.event("SELECT 'broken")), guard.BAD_SQL)
        self.assertEqual(guard.decide(self.event('USE OTHER_ERP; ' + sql, True)), guard.BAD_TARGET)
        for sql_text in ('UPDATE PROD_ERP.DBO.FIXTURE_T SET X = 1', "EXEC(@SQL) AT LINKED_DB",
                         "EXEC (N'USE OTHER_ERP; SELECT 1')"):
            self.assertEqual(guard.decide(self.event(sql_text, True)), guard.BAD_TARGET)
        for config in ('invalid', '{"protected_db": "PROD_ERP"}', '[]', '{"protected_db": [null]}'):
            self.config.write_text(config, encoding='utf-8')
            self.assertEqual(guard.decide(self.event(sql, True)), guard.BAD_CONFIG)
            self.assertIsNone(guard.decide(self.event('SELECT 1')))
        with patch.object(guard, 'CONFIG', str(self.config.with_name('missing.json'))):
            self.assertIsNone(guard.decide(self.event(sql)))
        self.config.write_text('{}', encoding='utf-8')
        self.assertIsNone(guard.decide(self.event(sql)))

    def test_non_protected_unknown_and_malformed_query(self):
        name = 'mcp__mssql_TEST_ERP__mssql_run_sql_query'
        for sql in ('IF EXISTS (SELECT 1) SELECT 1', 'BEGIN TRAN; SELECT 1; ROLLBACK;',
                    'CREATE PROC SP_FIXTURE_SELECT AS SELECT R.C.VALUE() FROM @X.NODES() R(C);', "SELECT 'broken"):
            with self.subTest(sql=sql):
                self.assertIsNone(guard.decide(self.event(sql, name=name)))
        for sql in ('UPDATE [PROD_ERP].[DBO].[FIXTURE_T] SET X = 1', 'USE [PROD_ERP]; DELETE FIXTURE_T'):
            self.assertEqual(guard.decide(self.event(sql, True, name)), guard.BAD_TARGET)

    def test_malformed_cross_database_write_still_checks_explicit_targets(self):
        name = 'mcp__mssql_TEST_ERP__mssql_run_sql_query'
        for q in ('{fn NOW()}', ')', 'SELECT 1; {fn NOW()}'):
            for sql in (f'USE [PROD_ERP]; TRUNCATE TABLE FIXTURE_T; SELECT {q};',
                        f'SELECT {q}; UPDATE TOP (2) [PROD_ERP].[DBO].[FIXTURE_T] SET X = 1;',
                        f'DELETE LINKED.PROD_ERP..FIXTURE_T; SELECT {q};'):
                with self.subTest(sql=sql):
                    self.assertEqual(guard.decide(self.event(sql, name=name)), guard.BAD_SQL)
        for sql in ("SELECT 'USE PROD_ERP'; SELECT {fn NOW()};",
                    '/* DELETE PROD_ERP.DBO.FIXTURE_T; */ SELECT {fn NOW()};'):
            self.assertIsNone(guard.decide(self.event(sql, name=name)))

    def test_protected_read_if_exists_and_approved_xml_ddl(self):
        read = 'IF EXISTS (SELECT 1 FROM FIXTURE_T) SELECT 1;'
        self.assertIsNone(guard.decide(self.event(read)))
        xml = 'ALTER VIEW V_FIXTURE AS SELECT R.C.VALUE() FROM @X.NODES() R(C);'
        self.assertIsNone(guard.decide(self.event(xml, True)))
        self.assertIn('have not asked', guard.decide(self.event(xml)))
        xml_proc = ('ALTER PROC SP_FIXTURE_SAVE AS SELECT TOP (1) @X = R.C.VALUE() FROM FIXTURE_T A '
                    'CROSS APPLY A.PAYLOAD.NODES() R(C);')
        self.assertIsNone(guard.decide(self.event(xml_proc, True)))
        self.assertIsNotNone(guard.decide(self.event('IF EXISTS (SELECT 1) DELETE FIXTURE_T;')))
        for cross in ('INSERT PROD_ERP.DBO.VALUE (X) SELECT 1;',
                      'INSERT TOP (2) PROD_ERP.DBO.VALUE (X) SELECT 1;',
                      'EXEC @R = PROD_ERP.DBO.VALUE;'):
            self.assertEqual(guard.decide(self.event(cross, name='mcp__mssql_TEST_ERP__mssql_run_sql_query')),
                             guard.BAD_TARGET)

    def test_only_actual_shell_invocations_and_default_server(self):
        proc = 'ALTER PROC SP_FIXTURE_SAVE AS SELECT 1'
        for cmd in ('rg "sqlcmd" hooks/', 'Write-Output "Invoke-Sqlcmd -Query ' + proc + '"',
                    'git log --grep=sqlcmd', 'echo sqlcmd', '# sqlcmd -d PROD_ERP'):
            event = {'tool_name': 'PowerShell', 'tool_input': {'command': cmd}}
            with self.subTest(cmd=cmd):
                self.assertIsNone(guard.decide(event))
                self.assertIsNone(apply_gate.decide(event, 'claude'))
        event = lambda cmd: {'tool_name': 'PowerShell', 'tool_input': {'command': cmd}}
        self.assertIsNone(guard.decide(event('sqlcmd -d TEST_ERP -Q "BEGIN TRAN; ROLLBACK;"')))
        self.config.write_text('{"protected_db":["localhost"]}', encoding='utf-8')
        self.assertIsNotNone(guard.decide(event('sqlcmd -Q "DELETE FIXTURE_T"')))
        self.assertIsNotNone(guard.decide(event('Write-Output ok; & "C:/bin/sqlcmd.exe" -Q "DELETE FIXTURE_T"')))
        self.assertEqual(guard.decide(event('sqlcmd -S TEST_HOST -Q "DELETE FIXTURE_T"')), guard.BAD_TARGET)
        self.assertIsNone(guard.decide(event('sqlcmd -S TEST_HOST -d TEST_ERP -Q "DELETE FIXTURE_T"')))

    def test_shell_query_parsing(self):
        q = 'UPDATE FIXTURE_T WITH (ROWLOCK) SET X = 1 WHERE K = 1'
        for shell, cmd in [
            ('PowerShell', 'Invoke-Sqlcmd -Database PROD_ERP -Query "' + q + '"'),
            ('run_command', 'sqlcmd -S localhost -d PROD_ERP -Q "' + q + '"'),
            ('Bash', 'osql -E -d PROD_ERP -Q "' + q + '"'),
        ]:
            with self.subTest(command=cmd):
                event = {'tool_name': shell, 'tool_input': {'CommandLine' if shell == 'run_command' else 'command': cmd}}
                self.assertIsNotNone(guard.decide(event))
                event.update(self.approved())
                self.assertIsNone(guard.decide(event))
        self.assertEqual(guard.decide({'tool_name': 'Bash',
                                       'tool_input': {'command': 'sqlcmd -d PROD_ERP -i worksheet.sql'}}),
                         guard.BAD_SQL)

    def test_shell_flags_wrappers_and_unresolved_targets_reach_both_gates(self):
        proc = 'ALTER PROC SP_FIXTURE_SAVE AS SELECT 1'
        protected = [
            f'sqlcmd -S PROD_ERP -d TEST_ERP -Q "{proc}"',
            f'sqlcmd -SPROD_ERP -dTEST_ERP -q"{proc}"',
            f'Invoke-Sqlcmd -ServerInstance:PROD_ERP -Database TEST_ERP -Query:"{proc}"',
            f'cmd /c sqlcmd -dPROD_ERP -Q "{proc}"',
            f'powershell -NoProfile -c \'Invoke-Sqlcmd -Database:PROD_ERP -Query "{proc}"\'',
            f'pwsh -Command "sqlcmd -d PROD_ERP -Q ""{proc}"""',
            f'cmd /c ""C:/Program Files/sqlcmd.exe" -d"PROD_ERP" -Q "{proc}""',
            f'pwsh -Command cmd /c sqlcmd -dPROD_ERP -q "{proc}"',
        ]
        unresolved = [f'Invoke-Sqlcmd -Query "{proc}"', f'sqlcmd -Q "{proc}"',
                      f'Invoke-Sqlcmd -Database:$target -Query "{proc}"',
                      f'Invoke-Sqlcmd -Database:PROD_ERP -Database:TEST_ERP -Query "{proc}"']
        with patch.object(apply_gate, 'first_attempts', side_effect=lambda names, _: names):
            for cmd in protected + unresolved:
                with self.subTest(cmd=cmd):
                    event = {'tool_name': 'PowerShell', 'tool_input': {'command': cmd}}
                    self.assertIsNotNone(guard.decide(event))
                    event.update(self.approved())
                    self.assertEqual(guard.decide(event), guard.BAD_TARGET if cmd in unresolved else None)
                    self.assertIn('sp_fixture_save', apply_gate.decide(event, 'codex'))
        self.assertIsNone(guard.decide({'tool_name': 'PowerShell', 'tool_input': {
            'command': 'Invoke-Sqlcmd -ServerInstance:TEST_HOST -Query:"SELECT 1"'}}))
        interpolated = 'pwsh -Command "sqlcmd -d PROD_ERP -Q \'SELECT 1 $env:PATCH\'"'
        self.assertEqual(guard.decide({'tool_name': 'PowerShell', 'tool_input': {'command': interpolated}}),
                         guard.BAD_SQL)

    def test_shell_input_files_used_by_guard_and_apply_gate(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'fixture batch.sql'
            path.write_text('ALTER PROC SP_FIXTURE_SAVE AS SELECT 1', encoding='utf-16')
            commands = ['sqlcmd -dPROD_ERP -i "fixture batch.sql"',
                        'Invoke-Sqlcmd -Database PROD_ERP -InputFile:\'fixture batch.sql\'',
                        'pwsh -Command \'Invoke-Sqlcmd -Database:PROD_ERP -InputFile "fixture batch.sql"\'']
            for cmd in commands:
                with self.subTest(cmd=cmd):
                    event = {'tool_name': 'exec_command', 'tool_input': {'command': cmd, 'workdir': folder}}
                    self.assertIn('have not asked', guard.decide(event))
                    self.assertEqual(apply_gate.pending_targets(event), {'sp_fixture_save'})
                    self.assertIsNone(guard.decide({**event, **self.approved()}))
            path.write_text('IF EXISTS (SELECT 1) SELECT 1;', encoding='utf-8')
            self.assertIsNone(guard.decide({'tool_name': 'exec_command', 'cwd': folder,
                                           'tool_input': {'command': 'sqlcmd -i "fixture batch.sql"'}}))
            self.assertEqual(guard.decide({'tool_name': 'PowerShell', 'cwd': folder, 'tool_input': {
                'command': 'Set-Location elsewhere; sqlcmd -d PROD_ERP -i "fixture batch.sql"'}}), guard.BAD_SQL)
            path.write_text('USE PROD_ERP; DELETE FIXTURE_T; SELECT {fn NOW()};', encoding='utf-8')
            self.assertEqual(guard.decide({'tool_name': 'Bash', 'cwd': folder, 'tool_input': {
                'command': 'sqlcmd -d TEST_ERP -i "fixture batch.sql"'}}), guard.BAD_SQL)
            path.write_text(':connect PROD_ERP\nSELECT 1;', encoding='utf-8')
            self.assertEqual(guard.decide({'tool_name': 'Bash', 'cwd': folder, 'tool_input': {
                'command': 'sqlcmd -d TEST_ERP -i "fixture batch.sql"'}}), guard.BAD_SQL)

    def test_guard_entrypoints_have_the_same_decision(self):
        env = {**os.environ, 'ACE_CONFIG': str(self.config), 'ACE_DBHUB_DIR': str(self.config.parent), 'ACE_HOOK': 'on'}
        for query, deny in [('SELECT 1', False), ('SELECT 1 AS X INTO FIXTURE_T', True)]:
            for host in ('claude', 'codex', 'antigravity'):
                with self.subTest(host=host, query=query):
                    ag_host = host == 'antigravity'
                    event = self.event(query)
                    if ag_host:
                        ag_path = self.config.with_name('ag.jsonl')
                        ag_path.write_text(json.dumps({'type': 'USER_INPUT', 'content': '운영 DB 확인만'}) + '\n',
                                           encoding='utf-8')
                        event = {'toolCall': {'name': 'call_mcp_tool', 'args': {'ServerName': 'mssql_PROD_ERP',
                                 'ToolName': 'mssql_run_sql_query', 'Arguments': {'Query': query}}},
                                 'lastUserInput': '운영 DB 확인만', 'transcriptPath': str(ag_path)}
                    script = 'ace_ag_pretool.py' if ag_host else 'ace_db_guard.py'
                    p = subprocess.run([sys.executable, '-B', str(ROOT / 'hooks' / script), '--host', host],
                                       input=json.dumps(event).encode(), env=env, capture_output=True, check=False)
                    self.assertEqual(json.loads(p.stdout)['decision'] == 'deny' if ag_host else p.returncode == 2, deny)
        for script in ('ace_db_guard.py', 'ace_ag_pretool.py'):
            p = subprocess.run([sys.executable, '-B', str(ROOT / 'hooks' / script)], input=b'{', env=env,
                               capture_output=True, check=False)
            self.assertIn(guard.BAD_EVENT.encode(), p.stdout + p.stderr)

    def test_each_write_needs_its_own_where(self):
        update = 'UPDATE SY100T SET A = 0'
        delete = 'DELETE FROM SY100T'
        bounded = update + ' WHERE K = 1'
        for query in (update + '; SELECT A FROM SY100T WHERE A = 1', bounded + '; ' + delete,
                      'SELECT 1 WHERE 1 = 1; ' + update, update + '\n' + bounded,
                      'INSERT SY100T SELECT * FROM (DELETE FROM SY100T OUTPUT DELETED.*) AS T WHERE A=1',
                      'UPDATE SY100T SET A = (SELECT 1 WHERE 1 = 1)', delete + " /* WHERE */; SELECT 'WHERE'",
                      "EXEC(N'%s; %s')" % (update, bounded), "EXEC(N'EXEC(''%s'')')" % delete,
                      "EXEC SYS.[sp_executesql] @stmt = N'%s; %s'" % (bounded, delete),
                      bounded + "; EXEC @rc = sys.sp_executesql N'%s'" % update, 'DROP PROC SP_A; ' + delete):
            with self.subTest(query=query):
                self.assertIn('without WHERE', guard.decide(self.event(query, True)))
        both = bounded + '; ' + delete + ' WHERE 1 = 1'
        for query in (both, "EXEC(N'%s')" % both, "EXEC sp_executesql N'%s'" % both,
                      "UPDATE SY100T SET A = (SELECT 1 WHERE 1=1) WHERE A = 0", "SELECT 'DELETE FROM SY100T'"):
            self.assertIsNone(guard.decide(self.event(query, True)), query)

    def test_stored_definitions_and_merge_actions_keep_the_previous_where_rule(self):
        body = 'UPDATE SY100T SET A = 0'
        for query in ('CREATE PROCEDURE SP_A AS ' + body, 'ALTER PROC SP_A AS DELETE FROM #T; ' + body,
                      'CREATE OR ALTER PROCEDURE SP_A AS EXEC(N\'DELETE FROM #T\')',
                      'CREATE TRIGGER TR_A ON SY100T AFTER INSERT, UPDATE, DELETE AS SET NOCOUNT ON',
                      "EXEC(N'CREATE PROCEDURE SP_A AS %s')" % body,
                      body + ' WHERE K = 1\nGO\nALTER PROCEDURE SP_A AS ' + body + '\nGO',
                      'MERGE SY100T T USING (SELECT K FROM SY100T WHERE K = 1) S ON T.K = S.K '
                      'WHEN MATCHED THEN UPDATE SET A = 0 WHEN NOT MATCHED THEN INSERT (K) VALUES (S.K);'):
            self.assertFalse(guard.unbounded_write(query), query)
        for query in ('ALTER PROCEDURE SP_A AS SELECT 1\nGO\n' + body, 'ALTER TABLE SY100T DISABLE TRIGGER TR_A; ' + body,
                      'MERGE SY100T T USING SY100T S ON T.K = S.K WHEN MATCHED THEN DELETE;'):
            self.assertTrue(guard.unbounded_write(query), query)

    def test_dynamic_definition_reads_are_exact_and_successful(self):
        for query in ("EXEC sp_executesql N'SELECT OBJECT_DEFINITION(OBJECT_ID(@n))', "
                      "N'@n sysname', @n = N'dbo.SP_B'",
                      "EXEC('SELECT OBJECT_DEFINITION(OBJECT_ID(''dbo.SP_B''))')",
                      "SELECT OBJECT_DEFINITION(OBJECT_ID('dbo.SP_B '))",
                      "SELECT A.NAME FROM SYS.SQL_MODULES A WHERE A.NAME = 'SP_B'"):
            for name, ok, expected in [('SP_B', True, True), ('SP_B2', True, False), ('SP_B%', True, False),
                                       ('SP_B', False, False), ('SP_B', None, False)]:
                run = {'query': query.replace('SP_B', name), 'ok': ok}
                self.assertEqual('sp_b' in apply_gate.checked_names([run]), expected, run)

    def test_apply_requires_a_successful_read_of_the_exact_name(self):
        log = self.config.with_name('log.jsonl')
        event = dict(self.event('ALTER PROC SP_A AS SELECT 1'), transcript_path=str(log))
        for name, output, passes in [('SP_AB', 'ok', False), ('OTHER_SP_A', 'ok', False), ('SP_A', None, False),
                                     ('SP_A', 'Msg 208, Level 16', False), ('dbo.[sp_a]', 'ok', True)]:
            query = "SELECT OBJECT_DEFINITION(OBJECT_ID(N'%s')) -- SP_A" % name
            tool = event['tool_name']
            claude = [{'type': 'assistant', 'message': {'content': [
                {'type': 'tool_use', 'id': 'c', 'name': tool, 'input': {'query': query}}]}},
                {'type': 'user', 'message': {'content': [
                    {'type': 'tool_result', 'tool_use_id': 'c', 'content': output}]}}]
            codex = [{'type': 'response_item', 'payload': p} for p in [
                {'type': 'function_call', 'call_id': 'c', 'name': tool, 'arguments': json.dumps({'query': query})},
                {'type': 'function_call_output', 'call_id': 'c', 'output': output}]]
            for host, rows in [('claude', claude), ('codex', codex)]:
                with self.subTest(host=host, name=name, output=output), \
                        patch.object(apply_gate, 'first_attempts', side_effect=lambda names, _: names):
                    log.write_text(''.join(json.dumps(row) + '\n' for row in rows), encoding='utf-8')
                    self.assertEqual(apply_gate.decide(event, host) is None, passes)

    def test_slow_advisory_cannot_swallow_guard_block(self):
        log = self.config.with_name('long.jsonl')
        call = {'type': 'assistant', 'message': {'content': [
            {'type': 'tool_use', 'id': 'r', 'name': 'Read', 'input': {}}]}}
        result = {'type': 'user', 'message': {'content': [
            {'type': 'tool_result', 'tool_use_id': 'r', 'content': 'a' * 6144}]}}
        log.write_bytes((json.dumps({'type': 'user', 'message': {'content': 'start'}}) + '\n' +
                         (json.dumps(call) + '\n' + json.dumps(result) + '\n') * 1024).encode())
        self.assertGreater(log.stat().st_size, hints.TAIL_BYTES)
        event = dict(self.event('ALTER PROC SP_B AS SELECT 2'), transcript_path=str(log))
        with patch.object(hosts, 'result_ok', side_effect=AssertionError):
            self.assertFalse(hosts.claude_turn([call, result], event, db_only=True).db_runs)
        code = ('import os, time, ace_apply_gate, ace_pretool; '
                'ace_apply_gate.decide = lambda *_: (os.write(2, b"[slow]"), time.sleep(12)); '
                'raise SystemExit(ace_pretool.main(["--host", "claude"]))')
        env = dict(os.environ, ACE_CONFIG=str(self.config), ACE_DBHUB_DIR=str(log.parent), ACE_HOOK='')
        out = subprocess.run([sys.executable, '-B', '-c', code], input=json.dumps(event).encode(),
                             cwd=ROOT / 'hooks', env=env, capture_output=True, timeout=4)
        self.assertEqual((out.returncode, out.stderr), (2, guard.decide(event).encode() + b'[slow]'))

    def test_denial_bounds_advisory_reads_without_losing_the_cached_turn(self):
        import ace_io
        import ace_pretool
        import ace_skill_gate
        log = self.config.with_name('long.jsonl')
        log.write_bytes(b'{"old":"' + b'x' * 4096 + b'"}\n{"type":"user","message":{"content":"current"}}\n')
        event = ace_io.Event(self.event('ALTER PROC SP_B AS SELECT 2'), transcript_path=str(log))
        with patch.object(hints, 'TAIL_BYTES', 128), patch.object(ace_io, 'event', return_value=event), \
                patch.object(ace_io, 'decision') as emit, patch.object(ace_skill_gate, 'session_skills') as scan, \
                patch.object(apply_gate, 'MARKER_DIR', str(log.parent / 'markers')):
            self.assertEqual(ace_pretool.main(['--host', 'claude']), 2)
            self.assertEqual([c.args for c in emit.call_args_list],
                             [(guard.decide(event),), ('\n' + apply_gate.message(['sp_b']),)])
            scan.assert_not_called()
            self.assertGreater(event.offset, 0)
            with self.assertRaises(ValueError):
                ace_io.transcript(event, str(log))

    def test_unreadable_edit_passes_but_sql_and_unknown_fail_closed(self):
        cmd = [sys.executable, '-B', str(ROOT / 'hooks/ace_pretool.py'), '--host', 'claude']
        for name in (b'Edit', b'Write', b'Bash', b'mcp__mssql_PROD_ERP__run_sql', b''):
            payload = b'{"tool_name":"' + name + b'","tool_input":{"file_path":"bad\xff.sql"}}'
            out = subprocess.run(cmd, input=payload, capture_output=True, env=dict(os.environ, ACE_HOOK=''))
            expected = (0, b'') if name in (b'Edit', b'Write') else (2, guard.BAD_EVENT.encode())
            self.assertEqual((out.returncode, out.stderr), expected)

    def test_prefilter_covers_guard_tool_names(self):
        names = ['mcp__mssql_PROD_ERP__query', 'mssql_PROD_ERP.run_sql', 'mcp:PROD_ERP:execute_sql',
                 'sql_query', 'run_sql', 'execute_sql', 'mssql']
        names += [prefix + tool for tool in guard.SHELL_TOOLS for prefix in ('', 'functions.', 'mcp__x__')]
        for name in names:
            event = self.event('SELECT 1', name=name)
            event['tool_input']['command'] = 'sqlcmd -d PROD_ERP -Q "SELECT 1"'
            self.assertTrue(guard.sql_calls(event), name)
            self.assertTrue(hosts.may_query(name), name)

    def test_combined_pretool_routes_edits_and_codex_tools(self):
        import ace_io
        import ace_pretool
        import ace_skill_gate
        log = self.config.with_name('empty.jsonl')
        log.touch()
        for name in ('Write', 'Edit', 'Read'):
            event = ace_io.Event(tool_name=name, tool_input={'file_path': str(log.with_suffix('.sql'))},
                                 session_id=name, transcript_path=str(log))
            with patch.object(ace_io, 'event', return_value=event), patch.object(guard, 'decide') as db, \
                    patch.object(ace_skill_gate, 'MARKER_DIR', str(log.parent / 'markers')), \
                    patch.object(apply_gate, 'decide') as apply, patch.object(ace_io, 'decision') as emit:
                ace_pretool.main(['--host', 'codex' if name == 'Read' else 'claude'])
                db.assert_not_called()
                apply.assert_not_called()
                emit.assert_called_once_with('' if name == 'Read' else ace_skill_gate.message(['sql', 'work']))

    def test_combined_pretool_runs_all_three_once(self):
        import ace_skill_gate
        for host in ('claude', 'codex'):
            folder = self.config.parent / host
            folder.mkdir()
            config = 'hooks.json' if host == 'claude' else 'codex-hooks.json'
            groups = json.loads((ROOT / 'hooks' / config).read_text(encoding='utf-8'))['hooks']['PreToolUse']
            command, = [cmd for group in groups for cmd in group['hooks']]
            for line in (command.get('args'), command.get('commandWindows'), command.get('command') if host == 'codex' else None):
                if line:
                    self.assertIn('ace_pretool.py', str(line))
            env = dict(os.environ, TEMP=str(folder), TMP=str(folder), TMPDIR=str(folder), ACE_CONFIG=str(self.config),
                       ACE_DBHUB_DIR=str(folder), ACE_HOOK='')
            log = folder / 'log.jsonl'
            log.write_text('', encoding='utf-8')
            event = dict(self.event('ALTER PROC SP_FIXTURE AS SELECT 1'), transcript_path=str(log))
            cmd = [sys.executable, '-B', str(ROOT / 'hooks/ace_pretool.py'), '--host', host]
            db = guard.decide(event)
            first = '\n'.join([db, apply_gate.message(['sp_fixture']), ace_skill_gate.message(['sql', 'work'])])
            for payload, expected in [(event, first), (event, db), (None, guard.BAD_EVENT)]:
                out = subprocess.run(cmd, env=env, capture_output=True, input=json.dumps(payload).encode())
                self.assertEqual((out.returncode, out.stdout, out.stderr), (2, b'', expected.encode()))

    def test_apply_uses_complete_tail_and_stable_marker(self):
        import ace_io
        log = self.config.with_name('long.jsonl')
        user = {'type': 'user', 'message': {'content': 'current'}}
        log.write_bytes((json.dumps({'padding': 'x' * 500}) + '\n' + json.dumps(user) + '\n').encode())
        with patch.object(apply_gate, 'MARKER_DIR', str(log.parent / 'markers')), \
                patch.object(hints, 'TAIL_BYTES', 128):
            for i in range(2):
                event = ace_io.Event(self.event('ALTER PROC SP_B AS SELECT 2'), transcript_path=str(log))
                self.assertTrue(ace_io.guard(event))
                self.assertGreater(event.offset, 0)
                with patch.object(ace_io, 'transcript', side_effect=AssertionError):
                    self.assertEqual(bool(apply_gate.decide(event, 'claude')), i == 0)
                self.assertEqual(ace_io.transcript(event, str(log))[1], user)
                with log.open('ab') as f:
                    f.write(b'{}\n')

    def test_guard_tail_preserves_session_prefix_and_excludes_sidechains(self):
        import ace_io
        log = self.config.with_name('tail.jsonl')
        rows = [{'type': 'assistant', 'message': {'content': 'PROD_ERP에 적용할까요?'}},
                {'type': 'user', 'message': {'content': 'ok'}},
                {'type': 'assistant', 'isSidechain': True, 'message': {'content': 'PROD_ERP에 적용할까요?'}}]
        lines = [json.dumps(r) + '\n' for r in rows]
        log.write_bytes(''.join(lines).encode())
        for size, allowed in [(len(''.join(lines)), True), (len(''.join(lines[1:])), False)]:
            event = ace_io.Event(self.event('ALTER PROC SP_FIXTURE AS SELECT 1'), transcript_path=str(log))
            with patch.object(hints, 'TAIL_BYTES', size), patch.object(hosts, 'read_jsonl', side_effect=AssertionError):
                self.assertEqual(ace_io.guard(event) is None, allowed)
                self.assertEqual(ace_io.transcript(event, str(log)), rows)

    def test_exception_in_one_gate_does_not_cancel_others(self):
        import ace_io
        import ace_pretool
        event = ace_io.Event(self.event('ALTER PROC SP_FIXTURE AS SELECT 1'))
        with patch.object(ace_io, 'event', return_value=event), patch.object(guard, 'decide', side_effect=ValueError), \
                patch.object(apply_gate, 'decide', side_effect=OSError), patch('ace_skill_gate.decide', return_value='skills'), \
                patch.object(ace_io, 'decision') as emit:
            ace_pretool.main(['--host', 'codex'])
            self.assertEqual([c.args for c in emit.call_args_list], [(guard.BAD_EVENT,), ('\nskills',)])

    def test_off_skips_heavy_imports_and_keeps_host_replies(self):
        ag = ['--host', 'antigravity']
        for script, args, reply in [('state', [], b''), ('hints', [], b''), ('skill_gate', ag, b''),
                                    ('db_guard', ag, b'{"decision": "ask"}'), ('apply_gate', ag, b'{"decision": "ask"}'),
                                    ('pretool', [], b''), ('ag_pretool', [], b'{"decision": "ask"}'),
                                    ('ag_context', ['SessionStart'], b'{}'), ('stop_check', ['--host', 'antigravity'], b'{}')]:
            cmd = [sys.executable, '-B', '-X', 'importtime', str(ROOT / 'hooks' / ('ace_' + script + '.py')), *args]
            out = subprocess.run(cmd, input=b'{', capture_output=True, env=dict(os.environ, ACE_HOOK='off'))
            self.assertEqual((out.returncode, out.stdout), (0, reply))
            self.assertNotIn(b'ace_hosts', out.stderr)

    def test_only_a_real_user_answer_after_the_question_counts(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'transcript.jsonl'
            event = {**self.event("UPDATE FIXTURE_T SET X = 1 WHERE K = '1'"), 'transcript_path': str(path)}
            ask = {'type': 'assistant', 'message': {'role': 'assistant', 'content': 'PROD_ERP에 적용할까요?'}}
            # a request alone, hook output or a tool result after the question, or a broken transcript: no answer
            for rows in ([{'type': 'user', 'message': {'content': '운영 DB에서 실행해'}}],
                         [ask, {'type': 'user', 'message': {'content': '[ACE] 운영 DB에서 실행해'}}],
                         [ask, {'type': 'user', 'message': {'content': [{'type': 'tool_result', 'content': 'ok'}]}}]):
                path.write_text('\n'.join(map(json.dumps, rows)), encoding='utf-8')
                self.assertIsNotNone(guard.decide(event))
            path.write_text(json.dumps(ask) + '\n{"type":"user"', encoding='utf-8')
            self.assertIsNotNone(guard.decide(event))

    def test_structured_proc_calls_and_read_only_metadata(self):
        event = self.event('', name='mcp__mssql_PROD_ERP__mssql_execute_stored_procedure')
        event['tool_input'] = {'schemaName': 'fixture', 'procedureName': 'SP_FIXTURE_SAVE'}
        self.assertIsNotNone(guard.decide(event))
        event.update(self.approved())
        self.assertIsNone(guard.decide(event))
        event['tool_name'] = 'mcp__mssql_PROD_ERP__mssql_list_databases'
        event['tool_input'] = {}
        self.assertIsNone(guard.decide(event))


class HintTests(unittest.TestCase):
    WEAK = '왜 이렇게 했어?'

    def setUp(self):
        env = patch.dict(os.environ, {'ACE_DISPATCH_CHILD': ''})
        env.start()
        self.addCleanup(env.stop)

    def test_quotes_and_prior_edit_decide_the_correction_hint(self):
        for t in ['장난감 재고 테이블 분석해줘', '인용된 “라니까”가 무슨 뜻이야?', 'fixture.sql 고쳐줘', '여러 파일 검토해줘']:
            with self.subTest(prompt=t):
                self.assertIsNone(hints.prompt_hint({'prompt': t, '_previous_edit': False}))
                self.assertEqual(hints.prompt_hint({'prompt': t, '_previous_edit': True}), hints.LESSON)
        quoted = '> ' + '인용한 이전 답변 문장입니다. ' * 20 + '\n뭐하냐'  # quoted text does not count toward length
        self.assertEqual(hints.prompt_hint({'prompt': quoted, '_previous_edit': True}), hints.LESSON)

    def test_strong_correction_still_requires_prior_edit(self):
        for t in ('입고 수량이 잘못된 행 조회해줘', '금액 계산이 틀렸는데 원인 분석해줘',
                  '마감 처리가 왜 자꾸 풀리는지 확인해줘'):
            self.assertFalse(hints.correction({}, t))
            self.assertTrue(hints.correction({'_previous_edit': True}, t))

    def test_previous_edit_needs_correlated_success_on_claude_and_codex(self):
        for host in ('claude', 'codex'):
            for result in ('missing', 'failed', 'unrelated', 'success', 'not_previous_turn'):
                with self.subTest(host=host, result=result), tempfile.TemporaryDirectory() as folder:
                    p = Path(folder) / 'transcript.jsonl'
                    if host == 'claude':
                        user = lambda t: {'type': 'user', 'message': {'content': t}}
                        records = [user('파일을 고쳐'), {'type': 'assistant', 'message': {'content': [
                            {'type': 'tool_use', 'id': 'edit', 'name': 'Edit', 'input': {'file_path': 'fixture.sql'}}
                        ]}}]
                        if result != 'missing':
                            records.append({'type': 'user', 'message': {'content': [
                                {'type': 'tool_result', 'tool_use_id': 'other' if result == 'unrelated' else 'edit',
                                 'is_error': result == 'failed', 'content': 'success'}]}})
                    else:
                        response = lambda **p: {'type': 'response_item', 'payload': p}
                        user = lambda t: response(type='message', role='user', content=[{'type': 'input_text', 'text': t}])
                        records = [user('파일을 고쳐'), response(type='custom_tool_call', name='apply_patch', call_id='edit')]
                        if result != 'missing':
                            records.append(response(type='custom_tool_call_output',
                                                    call_id='other' if result == 'unrelated' else 'edit',
                                                    output='Error: failed to apply' if result == 'failed'
                                                    else 'Success. Updated the following files:\nM fixture.sql'))
                    if result == 'not_previous_turn':
                        records.append(user('다른 질문'))
                    records.append(user(self.WEAK))
                    p.write_text('\n'.join(map(json.dumps, records)), encoding='utf-8')
                    self.assertEqual(hints.correction({'prompt': self.WEAK, 'transcript_path': str(p)}, self.WEAK),
                                     result == 'success')

    def test_antigravity_history_has_the_same_weak_correction_decision(self):
        for failure in (False, True):
            with self.subTest(failure=failure), tempfile.TemporaryDirectory() as folder:
                store = str(Path(folder) / 'state.json')
                with patch.object(ag, '_ag_state_path', return_value=store), patch.object(
                        ag, 'save_work_state'):
                    old = {'conversationId': 'fixture', 'lastUserInput': '파일을 고쳐'}
                    self.assertEqual(ag_context.pre_invocation(old), [])
                    result = {**old, 'toolCall': {'name': 'edit_file', 'args': {'Path': 'fixture.sql',
                                                                              'Target': 'A', 'Replacement': 'B'}}}
                    if failure:
                        result['error'] = 'edit failed'
                    ag.antigravity('PostToolUse', result, lambda _: [])
                    ag.antigravity('Stop', {**old, 'fullyIdle': True}, lambda _: [])
                    followup = {**old, 'lastUserInput': self.WEAK}
                    self.assertEqual(ag_context.pre_invocation(followup), [] if failure else [hints.LESSON])
                    self.assertEqual(ag_context.pre_invocation(followup), [])
                    ag.antigravity('Stop', {**followup, 'fullyIdle': True}, lambda _: [])
                    self.assertEqual(ag_context.pre_invocation(followup), [])

    def test_bootstrap_and_sql_failure_by_host(self):
        with tempfile.TemporaryDirectory() as d, patch.object(state, 'STATE_DIR', d), \
                patch.object(state, 'LESSONS_DIR', str(Path(d) / 'no-lessons')):
            base = state.bootstrap(d)
            self.assertIn('Reply to the user in Korean.', base)
            self.assertEqual(ag_context.session_start({'cwd': d}), [base])
            (Path(d) / (state.key_of(d) + '.md')).write_text('PRIVATE CONTENT', encoding='utf-8')
            resumed = state.bootstrap(d)
            self.assertNotIn('PRIVATE CONTENT', resumed)
            self.assertIn('only when resuming', resumed)
        event = {'tool_name': 'mssql', 'tool_response': {'error': 'No active database connection'}}
        hint = hints.tool_hint(event)
        with tempfile.TemporaryDirectory() as d, patch.object(ag, '_ag_state_path', return_value=str(Path(d) / 'ag.json')):
            base = {'conversationId': 'fixture', 'lastUserInput': '확인'}
            self.assertEqual(ag_context.pre_invocation(base), [])
            ag.antigravity('PostToolUse', {**base, 'toolCall': {'name': 'mssql'}, 'error': 'No active database connection'},
                           lambda _: [])
            self.assertEqual(ag_context.pre_invocation(base), [hint])
            self.assertEqual(ag_context.pre_invocation(base), [])

    def test_antigravity_compaction_bootstrap_is_not_repeated(self):
        with tempfile.TemporaryDirectory() as d, patch.object(ag, '_ag_state_path', return_value=str(Path(d) / 'ag.json')), \
                patch.object(state, 'LESSONS_DIR', str(Path(d) / 'no-lessons')):
            base = {'conversationId': 'fixture', 'lastUserInput': '확인', 'initialNumSteps': 120}
            self.assertEqual(ag_context.pre_invocation(base), [])
            compacted = {**base, 'initialNumSteps': 10}
            self.assertEqual(ag_context.pre_invocation(compacted), [hints.bootstrap_text()])
            self.assertEqual(ag_context.pre_invocation(compacted), [])


class StopTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / 'fixture.sql'
        self.orig = "CREATE PROCEDURE SP_FIXTURE_SELECT\nAS\nSELECT N'OLD';\n"

    def turn(self, updated, kind='지정 수정', before=None):
        """kind: the agent's `작업 유형:` line (지정 수정 / 동작 보존 정리 / 재작성); '' writes none."""
        self.path.write_text(updated, encoding='utf-8')
        turn = hosts.Turn()
        turn.skills = {'sql'}
        turn.docs = {'sql'}
        turn.request = '고쳐'
        turn.answers = ['작업 유형: ' + kind] if kind else []
        turn.finals = ['실행 검증: 하지 않음 - 가짜 이벤트']
        turn.add_write(str(self.path), updated, original=before if before is not None else self.orig)
        return turn

    def test_targeted_old_findings_are_report_only(self):
        turn = self.turn(self.orig + 'SELECT 2;\n')
        turn.skills.add('review')  # reviewed: only the SQL note is left
        self.assertEqual(stop.analyze(turn), [])
        self.assertIn('fixture.sql:3', turn.notes[0])
        self.assertIn('Do not edit', stop.report_notes(turn)[0])
        turn.finals.append('fixture.sql:3')
        self.assertEqual(stop.report_notes(turn), [])

    def test_new_vs_old_and_unknown_scope(self):
        new = self.orig + "SELECT N'NEW';\n"
        targeted = self.turn(new)
        self.assertIn('fixture.sql:4', stop.sql_reasons(targeted)[0])
        self.assertIn('fixture.sql:3', targeted.notes[0])
        unknown = self.turn(new)
        self.assertIn('fixture.sql:4', stop.sql_reasons(unknown)[0])
        style = self.turn(self.orig + 'select 2;\n')
        self.assertIn('Use uppercase', stop.sql_reasons(style)[0])

    def test_task_types_distinguish_old_dbo_lock_hint_and_logic_per_object(self):
        old = ('CREATE PROCEDURE SP_FIXTURE_SELECT\nAS\nSELECT X\nFROM DBO.FIXTURE_T (NOLOCK)\n'
               'WHERE X IS NULL;\n')
        raw = old + 'SELECT 2;\n'
        for kind in ('동작 보존 정리', '다른.sql = 재작성, fixture.sql = 동작 보존 정리'):
            with self.subTest(kind=kind):
                turn = self.turn(raw, kind, old)
                result = stop.sql_reasons(turn)[0]
                self.assertIn('No DBO.', result)
                self.assertNotIn('lock hints', result)
                self.assertIn('lock hints', turn.notes[0])
                self.assertIn('IS [NOT] NULL', turn.notes[0])
        for kind in ('재작성', '다른.sql = 지정 수정, fixture.sql = 규칙에 맞춘 재작성'):
            with self.subTest(kind=kind):
                result = stop.sql_reasons(self.turn(raw, kind, old))[0]
                self.assertIn('No DBO.', result)
                self.assertIn('lock hints', result)
                self.assertIn('IS [NOT] NULL', result)
        self.assertFalse(stop.sql_reasons(self.turn(raw, '지정 수정', old)))
        self.assertFalse(stop.sql_reasons(self.turn(raw, '', old)))  # no line: targeted, the request is never read
        new = self.turn(raw, '', old)
        new.writes[0]['original'] = None
        new.writes[0]['added'] = True
        self.assertIn('lock hints', stop.sql_reasons(new)[0])

    def test_unknown_original_blocks_only_proven_hunk(self):
        raw = self.orig + "SELECT N'NEW';\n"
        turn = self.turn(raw, '재작성')
        turn.writes[0].update(original=None, hunks=[(['SELECT 1;'], ["SELECT N'NEW';"]),
                                                    (['UNRECOVERABLE'], ['NOT IN FILE'])])
        reason = stop.sql_reasons(turn)[0]
        self.assertIn('fixture.sql:4', reason)
        self.assertNotIn('fixture.sql:3', reason)
        self.assertIn('fixture.sql:3', turn.notes[0])

    def test_format_preserves_existing_string_semantics_but_enforces_safe_layout(self):
        old = ("CREATE PROC SP_FIXTURE_SELECT\nAS\nSELECT CONCAT('A', 'B');\n"
               "SELECT CONCAT(A.X, A.Y)\nFROM FIXTURE_T A;\nSELECT N'ASCII';\nSELECT N'한글';\n")
        turn = self.turn(old + 'SELECT 2;\n', '동작 보존 정리', old)
        reasons = stop.sql_reasons(turn)[0]
        for line in (3, 6):
            self.assertIn('fixture.sql:%s' % line, reasons)
        for line in (4, 7):
            self.assertNotIn('fixture.sql:%s' % line, reasons)
            self.assertIn('fixture.sql:%s' % line, turn.notes[0])

    def test_format_only_normalization_keeps_logic_findings_pre_existing(self):
        old = ('create proc SP_FIXTURE_SELECT\nas\nselect A.X,\n'
               'case when A.X = 1 then 2 end\nfrom dbo.fixture_t A (nolock)\n'
               'left join dbo.other_t B on A.X = B.X\nwhere B.X is null;\n')
        new = ('CREATE PROC SP_FIXTURE_SELECT\nAS\nSELECT A.X\n'
               '     , CASE WHEN A.X = 1 THEN 2 END\nFROM FIXTURE_T A (NOLOCK)\n'
               'LEFT OUTER JOIN OTHER_T B\nON A.X = B.X\nWHERE B.X IS NULL;\n')
        turn = self.turn(new, '동작 보존 정리', old)
        self.assertEqual(stop.sql_reasons(turn), [])
        for rule in ('Include ELSE', 'No lock hints', 'IS [NOT] NULL'):
            self.assertIn(rule, turn.notes[0])
        edited = self.turn(new.replace('WHERE B.X IS NULL', 'WHERE B.Y IS NULL'), '동작 보존 정리', old)
        self.assertIn('IS [NOT] NULL', stop.sql_reasons(edited)[0])

    def test_csharp_unknown_original_checks_hunks_without_blocking_old_lines(self):
        path = self.path.with_suffix('.cs')
        raw = 'MessageBox.Show("old");\nMessageBox.Show("new");\n'
        path.write_text(raw, encoding='utf-8')
        turn = hosts.Turn()
        turn.skills = {'csharp'}
        turn.add_write(str(path), raw, hunks=[(['ShowHint("new");'], ['MessageBox.Show("new");'])])
        failure = stop.csharp_reasons(turn)[0]
        self.assertIn('MessageBox.Show', failure)
        self.assertIn(' 2', failure)
        self.assertNotIn(' 1', failure)

    def test_shell_text_does_not_count_as_db_evidence_on_claude_and_codex(self):
        command = 'Write-Output "Invoke-Sqlcmd -Query EXEC SP_FIXTURE_SAVE; ROLLBACK;"'
        for name, expected in ((command, []), ('sqlcmd -Q "SELECT 1"', ['SELECT 1'])):
            inp = {'command': name}
            claude = [{'type': 'assistant', 'message': {'content': [
                {'type': 'tool_use', 'name': 'PowerShell', 'input': inp}]}}]
            codex = [{'type': 'response_item', 'payload': {
                'type': 'function_call', 'name': 'exec_command', 'arguments': json.dumps(inp)}}]
            self.assertEqual(hosts.claude_turn(claude, {}).db, expected)
            self.assertEqual(hosts.codex_turn(codex, {}).db, expected)

    def test_passes_original_and_verified_caller_to_checker(self):
        ck = stop.checker()
        original = 'CREATE PROCEDURE SP_FIXTURE_SAVE\nAS\nUPDATE FIXTURE_T SET X = 2;\n'
        edited = original + 'BEGIN TRAN;\n'
        turn = self.turn(edited, before=original)
        caller_path = self.path.with_suffix('.cs')
        caller_path.write_text('SaveFixture("SP_FIXTURE_SAVE", arguments);', encoding='utf-8')
        turn.caller_paths = [str(caller_path)]
        with patch.object(ck, 'SAVE_CALLS', {'savefixture': 'trn'}), patch.object(
                ck, 'run_checks', wraps=ck.run_checks) as run:
            reasons = stop.sql_reasons(turn)
            self.assertIn('caller owns the transaction', reasons[0])
            self.assertEqual(run.call_args_list[0].kwargs, {'caller': 'trn', 'original': original})

    def test_numbered_hunks_rebuild_original(self):
        current = "HEAD\nSELECT N'OLD';\nSELECT 2;\nSELECT N'OLD';\n"
        hunks = [[{'newStart': 3, 'lines': ["-SELECT N'NEW';", '+SELECT 2;']}]]
        self.assertEqual(hosts.undo_structured_patch(current, hunks),
                         "HEAD\nSELECT N'OLD';\nSELECT N'NEW';\nSELECT N'OLD';\n")
        marker = r'\ No newline at end of file'
        hunk = lambda *lines: [[{'newStart': 1, 'lines': list(lines)}]]
        self.assertEqual(hosts.undo_structured_patch('B', hunk('-A', marker, '+B', marker)), 'A')
        self.assertEqual(hosts.undo_structured_patch('B\n', hunk('-A', marker, '+B')), 'A')
        self.assertEqual(hosts.undo_structured_patch('B', hunk('-A', '+B', marker)), 'A\n')


class AntigravityPayloadTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.folder = Path(directory.name)
        self.base = {'conversationId': 'fixture', 'workspacePaths': [directory.name],
                     'lastUserInput': 'fixture', 'transcriptPath': str(self.folder / 'transcript.jsonl')}
        for mock in (patch.object(ag, '_ag_state_path', return_value=str(self.folder / 'state.json')),
                     patch.object(ag, 'save_work_state'),
                     patch.object(apply_gate, 'first_attempts', side_effect=lambda names, _: names)):
            mock.start()
            self.addCleanup(mock.stop)

    def event(self, name, args, **fields):
        return {**self.base, 'toolCall': {'id': 'toolu_01', 'name': name, 'args': args}, 'stepIdx': 5, **fields}

    def sql_event(self, sql, **fields):
        return self.event('call_mcp_tool', {'ServerName': 'mssql_TEST_ERP', 'ToolName': 'mssql_run_sql_query',
                                            'Arguments': {'Query': sql}}, **fields)

    def test_non_sql_pretool_skips_tail_and_stop_reads_once(self):
        import ace_ag_pretool
        event = self.event('run_command', {'CommandLine': 'echo ok'})
        with patch.object(hints, 'tail_records', return_value=[]) as tail, \
                patch('ace_io.event', return_value=event), patch('ace_io.decision') as reply:
            ace_ag_pretool.main()
            reply.assert_called_once_with(None, True)
            tail.assert_not_called()
            ag.antigravity('PostToolUse', event, stop.judge)
            with patch.object(ag, 'save') as save:
                ag.antigravity('PostToolUse', event, stop.judge)
                save.assert_not_called()
            ag.antigravity('Stop', dict(event, fullyIdle=True), stop.judge)
            tail.assert_called_once_with(event['transcriptPath'])

    def test_lazy_mcp_applies_gate_keeps_success_evidence_and_hints(self):
        config = json.loads((ROOT / 'hooks.json').read_text(encoding='utf-8'))
        for group, event in (('ace-db-guard', 'PreToolUse'), ('ace-stop-check', 'PostToolUse')):
            self.assertRegex('call_mcp_tool', config[group][event][0]['matcher'])
        apply = self.sql_event('ALTER PROC SP_FIXTURE_SAVE AS SELECT 1')
        self.assertIn('sp_fixture_save', apply_gate.decide_antigravity(apply))
        # a plain CREATE fails on the server when the SP exists: it never overwrites, so the gate lets it pass
        self.assertIsNone(apply_gate.decide_antigravity(self.sql_event('CREATE PROC SP_FIXTURE_NEW AS SELECT 1')))
        read = "SELECT HASHBYTES('SHA2_256', OBJECT_DEFINITION(OBJECT_ID('SP_FIXTURE_SAVE')))"
        failed = self.sql_event(read, error='No active database connection')
        ag.antigravity('PostToolUse', failed, stop.analyze)
        self.assertEqual(ag.load(failed)['db'], [])
        hint = ag_context.pre_invocation(self.base)[0]
        self.assertIn('no active connection', hint)
        self.assertRegex(hint, 'connect_database.*retry once.*dbhub[.]py diagnose <connection>')
        for call in (self.sql_event(read), self.sql_event(read, result='Invalid object name'),
                     self.sql_event(read.replace('SAVE', 'SAVE2'), result='ok')):
            ag.antigravity('PostToolUse', call, stop.analyze)
            self.assertIn('sp_fixture_save', apply_gate.decide_antigravity(apply))
        ag.antigravity('PostToolUse', self.sql_event(read, result='ok'), stop.analyze)
        self.assertIsNone(apply_gate.decide_antigravity(apply))
        ag.antigravity('PostToolUse', apply, stop.analyze)
        evidence = 'BEGIN TRAN; EXEC SP_FIXTURE_SAVE; ROLLBACK;'
        ag.antigravity('PostToolUse', self.sql_event(evidence), stop.analyze)
        found = []
        self.assertEqual(ag.antigravity('Stop', {**self.base, 'fullyIdle': True, 'terminationReason': 'NO_TOOL_CALL'},
                                       lambda turn: found.extend(turn.db) or []), {})
        self.assertEqual(found, [read, read, read.replace('SAVE', 'SAVE2'), read,
                                 apply['toolCall']['args']['Arguments']['Query'], evidence])

    def test_whole_write_uses_pre_snapshot_and_real_transcript_for_stop(self):
        path = self.folder / 'fixture.sql'
        old = 'CREATE PROC SP_FIXTURE_SELECT\nAS\nSELECT 1;\n'
        new = old + "SELECT N'VIOLATION';\n"
        base = self.event('write_file', {'Path': path.name, 'Content': new, 'Overwrite': True})
        for exists in (False, True):
            with self.subTest(exists=exists):
                self.base['lastUserInput'] = 'existing' if exists else 'new'
                write = {**base, 'lastUserInput': self.base['lastUserInput']}
                if exists:
                    path.write_text(old, encoding='utf-8')
                ag.remember_whole_write(write)
                path.write_text(new, encoding='utf-8')
                ag.antigravity('PostToolUse', write, stop.analyze)
                rows = [{'type': 'PLANNER_RESPONSE', 'source': 'MODEL', 'status': 'DONE', 'content': 'old turn'},
                        {'type': 'USER_INPUT', 'source': 'USER', 'status': 'DONE', 'content': 'new turn'},
                        {'type': 'PLANNER_RESPONSE', 'source': 'MODEL', 'status': 'DONE',
                         'content': '실행 검증: 하지 않음 - 가짜 이벤트'}]
                Path(self.base['transcriptPath']).write_text('\n'.join(map(json.dumps, rows)), encoding='utf-8')
                def analyze(turn):
                    self.assertEqual(turn.writes[0]['added'], not exists)
                    self.assertEqual(turn.writes[0]['original'], old if exists else None)
                    turn.skills, turn.docs = {'sql'}, {'sql'}
                    return stop.analyze(turn)
                result = ag.antigravity('Stop', {**self.base, 'fullyIdle': True, 'terminationReason': 'NO_TOOL_CALL'},
                                        analyze, stop.report_notes)
                self.assertEqual(result['decision'], 'continue')
                self.assertIn('fixture.sql:4', result['reason'])
                self.assertNotIn('No SP execution verification', result['reason'])
                Path(self.base['transcriptPath']).write_text('\n'.join(map(json.dumps, rows[:2])), encoding='utf-8')
                self.assertEqual(ag.replies(self.base)[0], '')

    def test_stop_does_not_continue_on_a_note_only_turn_and_shell_edits_are_tracked(self):
        edit = self.event('run_command', {'CommandLine': "Set-Content -Path 'fixture.sql' -Value test"})
        ag.antigravity('PostToolUse', {**edit, 'error': 'exit status 1'}, stop.analyze)
        self.assertFalse(ag.load(edit).get('shell_edit'))
        ag.antigravity('PostToolUse', edit, stop.analyze)
        self.assertTrue(ag.load(edit)['shell_edit'])
        result = ag.antigravity('Stop', {**self.base, 'fullyIdle': True}, lambda _: [], lambda _: ['fixture.sql:4'])
        self.assertEqual(result, {})
        # the note comes back; after an edit turn a short reply also gets the conditional correction hint
        self.assertEqual(ag_context.pre_invocation({**self.base, 'lastUserInput': '다음 요청'}),
                         [hints.LESSON, '[ACE] fixture.sql:4'])

    def test_truncated_final_matches_full_transcript_step(self):
        final = {'type': 'PLANNER_RESPONSE', 'source': 'MODEL', 'status': 'DONE', 'step_index': 42}
        abbreviated = {**final, 'truncated_fields': ['content'], 'content': '시작<truncated 800 bytes>끝'}
        exact = {**final, 'content': '시작\n실행 검증: 하지 않음 - 모의 이벤트\nfixture.sql:7\n끝'}
        stale = {**exact, 'step_index': 21, 'content': '시작\n이전 응답\n끝'}
        boundary = {'type': 'USER_INPUT', 'step_index': 40}
        short_path = Path(self.base['transcriptPath'])
        short_path.write_text('\n'.join(map(json.dumps, [stale, boundary, abbreviated])), encoding='utf-8')
        full_path = short_path.with_name('transcript_full.jsonl')
        distractor = {**exact, 'step_index': 41, 'content': '시작\n다른 답변\n끝'}
        full_path.write_text('\n'.join(map(json.dumps, [stale, boundary, distractor, exact])), encoding='utf-8')
        self.assertEqual(ag.replies(self.base)[0], exact['content'])
        full_path.write_text('\n'.join(map(json.dumps, [stale, boundary, distractor])), encoding='utf-8')
        self.assertEqual(ag.replies(self.base)[0], abbreviated['content'])

    def test_edit_then_overwrite_recovers_pre_turn_original(self):
        path = self.folder / 'fixture.sql'
        old = 'CREATE PROC SP_FIXTURE_SELECT\nAS\nSELECT 1;\n'
        before_overwrite = old.replace('SELECT 1;', 'SELECT 2;')
        newest = old.replace('SELECT 1;', 'SELECT 3;')
        path.write_text(before_overwrite, encoding='utf-8')
        edit = self.event('edit_file', {'Path': path.name, 'Target': 'SELECT 1;', 'Replacement': 'SELECT 2;'})
        ag.antigravity('PostToolUse', edit, stop.analyze)
        for content in (newest, newest + 'SELECT 4;\n'):
            write = self.event('write_file', {'Path': path.name, 'Content': content, 'Overwrite': True})
            ag.remember_whole_write(write)
            path.write_text(content, encoding='utf-8')
            ag.antigravity('PostToolUse', write, stop.analyze)
        captured = []
        ag.antigravity('Stop', {**self.base, 'fullyIdle': True}, lambda turn: captured.extend(turn.writes) or [])
        self.assertEqual(len(captured), 1)
        self.assertFalse(captured[0]['added'])
        self.assertEqual(captured[0]['original'], old)

    def test_edit_snapshot_survives_ambiguous_hunk_and_overwrite(self):
        config = json.loads((ROOT / 'hooks.json').read_text(encoding='utf-8'))
        self.assertRegex('edit_file', config['ace-db-guard']['PreToolUse'][0]['matcher'])
        path = self.folder / 'fixture.sql'
        old = 'SELECT 1;\nSELECT 2;\n'
        path.write_text(old, encoding='utf-8')
        edit = self.event('edit_file', {'Path': path.name, 'Target': 'SELECT 1;', 'Replacement': 'SELECT 2;'})
        ag.remember_whole_write(edit)
        path.write_text('SELECT 2;\nSELECT 2;\n', encoding='utf-8')
        ag.antigravity('PostToolUse', edit, stop.analyze)
        write = self.event('write_file', {'Path': path.name, 'Content': 'SELECT 3;'})
        ag.remember_whole_write(write)
        path.write_text('SELECT 3;', encoding='utf-8')
        ag.antigravity('PostToolUse', write, stop.analyze)
        captured = []
        ag.antigravity('Stop', {**self.base, 'fullyIdle': True}, lambda turn: captured.extend(turn.writes) or [])
        self.assertEqual(captured[0]['original'], old)


if __name__ == '__main__':
    unittest.main()
