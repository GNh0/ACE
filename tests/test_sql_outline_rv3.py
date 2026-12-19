import sys
import tempfile
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'skills/sql/scripts'))
import make_rollback_test as rollback
import sp_outline
import tsql_parse as T


class SqlOutlineReview3Tests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = Path(self.tmp.name) / 'fixture.sql'

    def outline(self, definition, name=None):
        self.path.write_text(definition, encoding='utf-8')
        return sp_outline.outline(self.path, name)

    def sql(self, body, params='@WORKTYPE VARCHAR(10)'):
        return self.outline('CREATE PROC xx.SP_A ' + params + ' AS\n' + body)

    def test_source_text_restores_literals_not_comments(self):
        raw = "SELECT 'a b' /* masked */ AS V"
        src = T.Source(raw)
        self.assertEqual(src.text(0, len(raw)), "SELECT 'a b' " + ' ' * len('/* masked */') + ' AS V')

    def test_procedure_range(self):
        raw = ("CREATE PROC [xx].[SP_A] @WORKTYPE VARCHAR(10) AS\n"
               "IF @WORKTYPE NOT IN ('SAVE','DELETE') RAISERROR('x',16,1);\n"
               "SELECT ID FROM OPENXML(@D, '/ROOT/XX123T') WITH (ID INT);\n"
               "SELECT 'a\nGO\nb' AS V;\n/*\nGO\n*/\n"
               "gO 2 -- batch separator\n"
               "DECLARE @WORKTYPE VARCHAR(10); IF @WORKTYPE <> 'NEW' RAISERROR('z',16,1);\n"
               "CREATE OR ALTER PROCEDURE [yy].[SP_B] @O INT OUTPUT AS\n"
               "IF @WORKTYPE NOT IN ('LOG') RAISERROR('y',16,1);\n"
               "INSERT XX123L SELECT ID FROM OPENXML(@D, '/ROOT/XX123L') WITH (ID INT);\n"
               "BEGIN TRAN; EXEC @O = SP_C; COMMIT;\nSELECT 1 AS B;")
        a = self.outline(raw)
        self.assertEqual((a['name'], a['schema'], a['end_line']), ('SP_A', 'xx', 6))
        self.assertEqual(a['other_procedures'], ['yy.SP_B'])
        self.assertEqual([g['accepts'] for g in a['worktype_guards']], [['DELETE', 'SAVE']])
        self.assertEqual([x['node'] for x in a['xml_sources']], ['XX123T'])
        self.assertEqual([e['message'] for e in a['errors']], ['x'])
        for key in ('writes', 'exec_calls', 'transaction', 'output_assignments'):
            self.assertEqual(a[key], [])
        self.assertEqual([r['columns'] for r in a['result_sets']], [['ID'], ['V']])
        for name in ('[YY].[sp_b]', 'sp_b'):
            b = self.outline(raw, name)
            self.assertEqual(b['other_procedures'], ['xx.SP_A'])
            self.assertEqual([p['name'] for p in b['params']], ['@O'])
            self.assertEqual([g['accepts'] for g in b['worktype_guards']], [['LOG']])
            self.assertEqual([x['node'] for x in b['xml_sources']], ['XX123L'])
            self.assertEqual([w['table'] for w in b['writes']], ['XX123L'])
            self.assertEqual([e['name'] for e in b['exec_calls']], ['SP_C'])
            self.assertEqual([e['statement'] for e in b['transaction']], ['BEGIN TRAN', 'COMMIT'])
            self.assertEqual([e['param'] for e in b['output_assignments']], ['@O'])
            self.assertEqual([r['columns'] for r in b['result_sets']], [['B']])
        self.assertEqual(rollback.parse(raw)['targets'], {})
        self.assertEqual([x['node'] for x in rollback.openxml_sources(T.Source(raw))], ['XX123T'])
        self.assertEqual([x['node'] for x in rollback.parse(raw, name='yy.SP_B')['xmls']], ['XX123L'])
        self.assertEqual(self.outline('CREATE PROC SP_A AS SELECT 1 AS A\n'
                                      'ALTER PROC SP_B AS SELECT 2 AS B')['result_sets'][0]['columns'], ['A'])
        with self.assertRaises(ValueError):
            self.outline(raw, 'zz.SP_A')

    def test_worktype_reassigned(self):
        o = self.sql("IF @WORKTYPE='SAVE' SET @WORKTYPE = CASE WHEN EXISTS(SELECT 1 FROM XX123T) THEN 'EDIT' ELSE 'NEW' END;\n"
                     "IF @WORKTYPE NOT IN ('NEW','EDIT','DELETE') RAISERROR('x',16,1);\n"
                     "SET @WORKTYPE += 'X';\nSELECT @A = 1, @WORKTYPE = 'Y';\n"
                     "EXEC SP_B @WORKTYPE OUTPUT;\nEXEC SP_B @P = @WORKTYPE OUTPUT;\n"
                     "FETCH NEXT FROM C INTO @A, @WORKTYPE;\n"
                     "UPDATE XX123T SET @WORKTYPE = GBN;\n"
                     "UPDATE XX123T SET GBN='X' WHERE @WORKTYPE = 'Y';\n"
                     "EXEC SP_B @WORKTYPE = @A OUTPUT;")
        self.assertEqual(o['worktype_assigned'], [2, 4, 5, 6, 7, 8, 9])
        self.assertEqual(o['worktype_guards'][0]['accepts'], ['DELETE', 'EDIT', 'NEW'])

    def test_conditional_catch_while(self):
        o = self.sql("BEGIN TRY\nIF @WORKTYPE = 'X' RAISERROR('t',16,1);\nEND TRY\nBEGIN CATCH\n"
                     "IF @WORKTYPE='DELETE' RAISERROR('a',16,1) ELSE RAISERROR('b',16,1);\nEND CATCH\n"
                     "WHILE @A = 1 BEGIN IF @WORKTYPE='EDIT' RAISERROR('c',16,1); END")
        self.assertEqual([(g['line'], g['nested']) for g in o['worktype_guards']], [(3, False), (6, True), (8, True)])
        self.assertEqual([(c['line'], c['nested']) for c in o['worktype_checks']], [(3, False), (6, True), (8, True)])

    def test_wrapped_operands(self):
        o = self.sql("IF UPPER(@WORKTYPE + 'X') <> 'EDITX' RAISERROR('x',16,1);\n"
                     "IF 'X' = @WORKTYPE RAISERROR('y',16,1);\n"
                     "IF UPPER(LTRIM(ISNULL(@WORKTYPE, ''))) NOT IN ('EDIT','NEW') THROW 50000,'z',1;\n"
                     "IF COALESCE(@WORKTYPE,@OTHER) = 'EDIT' RAISERROR('a',16,1);\n"
                     "IF COALESCE(@WORKTYPE,'','X') = 'EDIT' RAISERROR('b',16,1);\n"
                     "IF 'X' = UPPER(@WORKTYPE) + 'Z' RAISERROR('c',16,1);")
        self.assertEqual([(c['line'], c['values']) for c in o['worktype_checks']], [(3, ['X']), (4, ['EDIT', 'NEW'])])
        self.assertEqual(o['worktype_guards'], [{'line': 3, 'nested': False, 'rejects': ['X']},
                                                {'line': 4, 'nested': False, 'accepts': ['EDIT', 'NEW']}])

    def test_raises_severity_order(self):
        o = self.sql("IF @WORKTYPE NOT IN ('NEW','EDIT') RAISERROR('legacy %s',10,1,@WORKTYPE) WITH NOWAIT;\n"
                     "IF @WORKTYPE='EDIT' BEGIN RETURN; RAISERROR('x',16,1); END\n"
                     "IF @WORKTYPE='NEW' RAISERROR('y',@S,1);\n"
                     "IF @WORKTYPE='A' BEGIN GOTO X; THROW 50000,'x',1; END\n"
                     "WHILE 1=1 BEGIN IF @WORKTYPE='B' BEGIN BREAK; RAISERROR('x',16,1); END\n"
                     "IF @WORKTYPE='C' BEGIN CONTINUE; THROW 50000,'x',1; END END\n"
                     "IF @WORKTYPE='D' BEGIN RAISERROR('x',16,1); RETURN; END")
        self.assertEqual([(c['line'], c['raises']) for c in o['worktype_checks']],
                         [(2, False), (3, False), (4, False), (5, False), (6, False), (7, False), (8, True)])
        self.assertEqual([g['rejects'] for g in o['worktype_guards']], [['D']])

    def test_else_if_chain(self):
        body = "IF @WORKTYPE = 'NEW' SELECT 1 AS V; ELSE IF @WORKTYPE = 'EDIT' RAISERROR('x',16,1);"
        o = self.sql(body)
        self.assertEqual([c['raises'] for c in o['worktype_checks']], [False, True])
        self.assertEqual(o['worktype_guards'], [{'line': 2, 'nested': False, 'chain': True, 'rejects': ['EDIT']}])
        o = self.sql(body + " ELSE RAISERROR('y',16,1)")
        self.assertEqual([g['accepts'] for g in o['worktype_guards'] if 'accepts' in g], [['NEW']])
        o = self.sql("IF @WORKTYPE = 'X' RETURN;\n" + body)
        self.assertEqual(o['worktype_guards'][0]['after_exit_line'], 2)
        o = self.sql("IF @WORKTYPE='A' PRINT 1 ELSE IF @WORKTYPE IN ('A','B') THROW 50000,'x',1;")
        self.assertEqual(o['worktype_guards'][0]['rejects'], ['B'])

    def test_gbn_per_xml_rows(self):
        o = self.sql("SELECT ID FROM OPENXML(@D, '/ROOT/XX123T') WITH (ID INT, GBN VARCHAR(5)) WHERE GBN='DEL';\n"
                     "SELECT 'OK' AS V FROM XX124T WHERE GBN='NEW';\n"
                     "INSERT INTO @STAGE SELECT ID, GBN FROM OPENXML(@D,'/ROOT/XX125T') WITH (ID INT, GBN VARCHAR(5));\n"
                     "SELECT ID FROM @STAGE S WHERE RTRIM(S.GBN)='MOD';\n"
                     "SELECT ID, GBN INTO #STAGE FROM OPENXML(@D,'/ROOT/XX126T') WITH (ID INT, GBN VARCHAR(5));\n"
                     "DECLARE C CURSOR FOR SELECT ID FROM #STAGE WHERE 'UNC'=GBN;\n"
                     "IF @GBN='DEL' PRINT 1;\n"
                     "SELECT A.ID FROM @STAGE A JOIN XX124T B ON A.ID=B.ID WHERE B.GBN='NEW' AND A.GBN='DEL';\n"
                     "IF EXISTS(SELECT 1 FROM XX124T WHERE GBN='NEW') SELECT ID FROM @STAGE WHERE GBN='DEL';\n"
                     "SELECT ID FROM @STAGE WHERE EXISTS(SELECT 1 FROM XX124T WHERE GBN='NEW') AND GBN='MOD';")
        self.assertEqual([(c['values'], c['nodes']) for c in o['gbn_checks']],
                         [(['DEL'], ['XX123T']), (['NEW'], []), (['MOD'], ['XX125T']), (['UNC'], ['XX126T']),
                          (['DEL'], []), (['NEW'], []), (['DEL'], ['XX125T']), (['NEW'], []),
                          (['DEL'], ['XX125T']), (['NEW'], []), (['MOD'], ['XX125T'])])

    def test_xml_literal_path(self):
        o = self.sql("SELECT ID FROM OPENXML(@D, '/ROOT/' + 'XX123T') WITH (ID INT);\n"
                     "SELECT ID FROM OPENXML(@D, @PATH) WITH (ID INT);\n"
                     "SELECT ID FROM OPENXML(@D, '/ROOT/XX123T',1) WITH (ID INT);\n"
                     "SELECT ID FROM OPENXML(@D, '/ROOT/XX124T') WITH (ID INT);")
        self.assertEqual([(x['path'], x['node']) for x in o['xml_sources']],
                         [(None, None), (None, None), ('/ROOT/XX123T','XX123T'), ('/ROOT/XX124T','XX124T')])

    def test_scale(self):
        chain = "IF @WORKTYPE='W0' PRINT 1\n" + ''.join(
            "ELSE IF @WORKTYPE='W%d' PRINT 1\n" % i for i in range(1, 5000)) + "ELSE RAISERROR('x',16,1)"
        many = ''.join("IF @WORKTYPE='W%d' RETURN\nPRINT 2\n" % i for i in range(3000))
        for body, count in ((chain, 5000), (many, 3000)):
            start = time.perf_counter()
            o = self.sql(body)
            elapsed = time.perf_counter() - start
            self.assertEqual(len(o['worktype_checks']), count)
            self.assertLess(elapsed, 3.0)
        self.assertEqual(len(self.sql(chain)['worktype_guards'][0]['accepts']), 5000)

    def test_statement_facts(self):
        o = self.sql("UPDATE XX123T SET X=1; DELETE FROM XX123T;\n"
                     "INSERT INTO @T SELECT 1; TRUNCATE TABLE XX123T;\n"
                     "MERGE XX123T AS A USING XX124T AS B ON A.ID=B.ID WHEN MATCHED THEN UPDATE SET A.X=1;\n"
                     "GRANT UPDATE, DELETE ON XX123T TO XXROLE; DENY INSERT ON XX123T TO XXROLE; REVOKE UPDATE ON XX123T FROM XXROLE;\n"
                     "UPDATE [XX(123T] SET X=1;\n"
                     "UPDATE A SET X=1 FROM XX123T AS A WHERE A.ID=1;\n"
                     "SELECT NULL, CURRENT_TIMESTAMP, 1, 'a', [Two]]X];\n"
                     "SELECT , 1 AS X;\nSELECT 1 INTO #T;\nEXEC @O = SP_B;",
                     "@A[int], @A# INT, @B VARCHAR(10) = 'a  b', @O INT OUTPUT")
        self.assertEqual([(p['name'], p['type'], p['default']) for p in o['params']][:3],
                         [('@A','[INT]',None), ('@A#','INT',None), ('@B','VARCHAR(10)',"'a  b'")])
        self.assertEqual([(w['line'], w['kind'], w['table']) for w in o['writes']],
                         [(2,'UPDATE','XX123T'), (2,'DELETE','XX123T'), (3,'INSERT','@T'), (3,'TRUNCATE','XX123T'),
                          (4,'MERGE','XX123T'), (6,'UPDATE','XX(123T'), (7,'UPDATE','XX123T')])
        self.assertEqual([r['columns'] for r in o['result_sets']],
                         [['(no name)','(no name)','(no name)','(no name)','Two]X'], ['(no name)', 'X']])
        self.assertEqual(o['output_assignments'], [{'line': 11, 'param': '@O', 'via': 'EXEC RETURN'}])

    def test_rollback_draft(self):
        raw = ("CREATE PROC xx.SP_A @XML VARCHAR(MAX) AS\n"
               "EXEC SP_XML_PREPAREDOCUMENT @D OUTPUT, @XML;\n"
               "INSERT XX123T SELECT ID FROM OPENXML(@D,'/ROOT/XX123T') WITH (ID INT '@Key');")
        draft = rollback.build(rollback.parse(raw), 'fixture.sql')
        self.assertIn('EXEC xx.SP_A @XML = @XML;', draft)
        self.assertNotIn('@WORKTYPE =', draft)
        self.assertIn('A.ID AS [Key]', draft)
        self.assertIn('EXEC xx.SP_A;', rollback.build(rollback.parse('CREATE PROC xx.SP_A AS SELECT 1'), 'fixture.sql'))


if __name__ == '__main__':
    unittest.main()
