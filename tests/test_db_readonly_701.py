"""Exercise the protected read allow-list without any SQL Server connection."""
import shutil
import unittest

import test_db_guard_701 as fixture


READS = (
    "SELECT TOP (5) [ID], N'EXEC UPDATE' AS [Label] FROM dbo.FIXTURE_T WHERE ID = @ID;",
    "/* outer /* DELETE */ comment */ ;WITH A(ID) AS (SELECT 1), B AS (SELECT ID FROM A) SELECT * FROM B;",
    "SELECT M.DEFINITION FROM sys.sql_modules AS M JOIN sys.objects O ON O.object_id = M.object_id;",
    "SELECT TABLE_NAME FROM INFORMATION_SCHEMA.TABLES; SELECT OBJECT_DEFINITION(OBJECT_ID('dbo.SP_FIXTURE_SELECT'));",
    "EXEC [sys].[sp_helptext] @objname = N'[dbo].[SP_FIXTURE_SELECT]';",
    "SET NOCOUNT ON\nDECLARE @ID INT = 7; SET @ID = 8;\nSELECT @ID;",
    "SET TRANSACTION ISOLATION LEVEL READ COMMITTED; SELECT 1;",
)
DENIED = (
    'EXEC dbo.SP_FIXTURE_SELECT @ID = 7;',
    "EXEC sys.sp_executesql N'SELECT 1';",
    "EXEC (N'SELECT 1');",
    "EXEC dbo.sp_helptext N'dbo.SP_FIXTURE_SELECT';",
    "EXEC [[sys]]].sp_helptext N'dbo.SP_FIXTURE_SELECT';",
    "EXEC sys.sp_helptext 'dbo.SP_FIXTURE_SELECT'; EXEC dbo.SP_FIXTURE_SELECT;",
    'SP_FIXTURE_SELECT',
    'SELECT ID INTO #FIXTURE_COPY FROM FIXTURE_T;',
    'CREATE TABLE #FIXTURE_COPY (ID INT);',
    'DECLARE @R TABLE (ID INT); SELECT ID FROM @R;',
    'MERGE INTO FIXTURE_T T USING FIXTURE_S S ON T.ID=S.ID WHEN MATCHED THEN DELETE;',
    'WITH X AS (SELECT ID FROM FIXTURE_T) DELETE FROM X;',
    'WITH X AS (DELETE FROM FIXTURE_T) SELECT * FROM X;',
    'SELECT 1; /* nested /* read */ comment */\n\t ExEc dbo.SP_FIXTURE_SELECT;',
    'SELECT 1\nUPDATE FIXTURE_T SET FLAG = 1;',
    'SELECT 1; SELECT 2; UPDATE FIXTURE_T SET FLAG = 1;',
    'SELECT 1; USE TEST_DATA; SELECT 2;',
    'SELECT 1; BEGIN TRAN; SELECT 2; ROLLBACK;',
    'IF 1 = 1 SELECT 1; ELSE SELECT 2;',
    'SET CONTEXT_INFO 0x00; SELECT 1;',
    'SELECT NEXT VALUE FOR dbo.FIXTURE_SEQ;',
    'SELECT FROM dbo.FIXTURE_T;',
    'SELECT ID FROM;',
    'SELECT 1 + ;',
    'SELECT 1; UNKNOWN_STATEMENT;',
    'SELECT {fn NOW()};',
    "SELECT 'unclosed",
    'SELECT 1; /* unclosed',
)


class ReadOnly701Tests(fixture.FakeHubFixture):
    def assert_denied(self, reason):
        self.assertIn(fixture.ALIAS, reason)
        self.assertIn('사용자의 명시적 실행 지시', reason)

    def test_guard_read_batches_and_non_allowlisted_statements(self):
        for sql in READS + DENIED:
            with self.subTest(sql=sql):
                reason = fixture.guard.decide(self.event(sql))
                if sql in READS:
                    self.assertIsNone(reason)
                else:
                    self.assert_denied(reason)

    def test_guard_tools_and_routes(self):
        for tool in ('mssql_list_databases', 'mssql_list_schema_objects', 'mssql_describe_table_columns',
                     'mssql_read_table_rows'):
            with self.subTest(tool=tool):
                self.assertIsNone(fixture.guard.decide(self.event('', tool=tool)))
        rows = self.event('', tool='mssql_read_table_rows', tableName='FIXTURE_T',
                          whereClause='ID BETWEEN @MIN_ID AND @MAX_ID', orderBy='ID DESC',
                          parameters={'MIN_ID': 7, 'MAX_ID': 9})
        self.assertIsNone(fixture.guard.decide(rows))
        rows['tool_input']['whereClause'] = 'ID = @ID; DELETE FROM FIXTURE_T;'
        for event in (rows, self.event('SELECT 1', tool='mssql_unknown_tool'),
                      self.event('SELECT 1', tool='mssql_sqlcmd'),
                      self.event('SELECT 1', parameters={'invalid name': 7}),
                      self.event('', tool='mssql_execute_stored_procedure', procedureName='SP_FIXTURE_SELECT'),
                      self.event('EXEC LIVE_DATA.dbo.SP_FIXTURE_SELECT', alias='TEST_ON_LIVE'),
                      self.event('USE LIVE_DATA; SELECT 1;', alias='TEST_ON_LIVE')):
            with self.subTest(event=event):
                self.assert_denied(fixture.guard.decide(event))
        for sql in (fixture.SQL, "EXEC sys.sp_executesql N'SELECT 1';", 'BEGIN TRAN; SELECT 1; ROLLBACK;',
                    'IF 1 = 1 SELECT 1;', 'SELECT FROM;'):
            with self.subTest(sql=sql):
                self.assertIsNone(fixture.guard.decide(self.event(sql, alias='TEST_ERP')))

    @unittest.skipUnless(shutil.which('node'), 'Node.js is required for the fake hub integration')
    def test_fake_hub_enforces_reads_and_exact_approval(self):
        send = self.start_fake_hub()
        for sql in DENIED:
            with self.subTest(sql=sql):
                result = send(sql)
                self.assertTrue(result['isError'])
                self.assert_denied(result['content'][0]['text'])
        result = send('SELECT 1', tool='mssql_unknown_tool')
        self.assertTrue(result['isError'])
        self.assert_denied(result['content'][0]['text'])
        self.assertFalse((self.folder / 'fake-executed').exists())
        for sql in READS:
            with self.subTest(sql=sql):
                self.assertEqual(send(sql)['fakeQuery'], sql)
        self.assertEqual(send('', tool='mssql_list_databases')['fakeQuery'], '')
        self.assertEqual(send(fixture.SQL, 'TEST_ERP')['fakeQuery'], fixture.SQL)

        self.user(fixture.APPROVAL)
        self.assertFalse(self.hook(self.event())[0])
        self.assertEqual(send(fixture.SQL)['fakeQuery'], fixture.SQL)
        self.assertTrue(send(fixture.SQL)['isError'])
        self.user('PROD_ERP DB에서 dbo.SP_FIXTURE_SELECT를 실행해')
        sql = 'EXEC dbo.SP_FIXTURE_SELECT;'
        self.assertFalse(self.hook(self.event(sql))[0])
        self.assertEqual(send(sql)['fakeQuery'], sql)


if __name__ == '__main__':
    unittest.main()
