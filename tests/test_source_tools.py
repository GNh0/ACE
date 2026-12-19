"""sql_outline, cs_outline, cs_field_usage and contract_diff on invented fixtures, directly and through the server."""
import json
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
for sub in ('sql', 'csharp', 'erp'):
    sys.path.insert(0, str(ROOT / 'skills' / sub / 'scripts'))
import contract_diff  # noqa: E402
import cs_outline  # noqa: E402
import sp_outline  # noqa: E402

SAVE_SP = """CREATE PROCEDURE [dbo].[sp_XX310100_SAVE]
    @WORKTYPE   VARCHAR(10)
  , @ORGDIV     VARCHAR(2)
  , @USERID     VARCHAR(20)
  , @XML_HEAD   VARCHAR(MAX)
  , @XML_LINE   VARCHAR(MAX)
  , @MEMO       VARCHAR(100)
  , @OUTPUT     VARCHAR(20) = '' OUTPUT
AS
BEGIN
    SET NOCOUNT ON
    DECLARE @DOC INT
    IF @WORKTYPE NOT IN ('NEW', 'EDIT')
    BEGIN
        RAISERROR('work type', 16, 1)
        RETURN
    END
    DECLARE @TMPLINE TABLE (GBN VARCHAR(3), DOCNUM VARCHAR(20), ITEMCD VARCHAR(20), ORDQTY NUMERIC(18, 3), LOTNO VARCHAR(20))
    EXEC SP_XML_PREPAREDOCUMENT @DOC OUTPUT, @XML_LINE
    INSERT INTO @TMPLINE
    (
        GBN, DOCNUM, ITEMCD, ORDQTY, LOTNO
    )
    SELECT GBN, DOCNUM, ITEMCD, ORDQTY, LOTNO  -- staging rows
    FROM OPENXML(@DOC, '/ROOT/xx311t', 1)
    WITH (GBN VARCHAR(3), DOCNUM VARCHAR(20), ITEMCD VARCHAR(20), ORDQTY NUMERIC(18, 3), LOTNO VARCHAR(20))
    EXEC SP_XML_REMOVEDOCUMENT @DOC
    IF @WORKTYPE = 'NEW'
    BEGIN
        INSERT INTO XX311T (DOCNUM, ITEMCD, ORDQTY) SELECT DOCNUM, ITEMCD, ORDQTY FROM @TMPLINE WHERE GBN = 'NEW'
    END
    UPDATE A
       SET A.ORDQTY = B.ORDQTY
      FROM XX311T A
     INNER JOIN @TMPLINE B
        ON B.DOCNUM = A.DOCNUM
     WHERE B.GBN = 'MOD'
    SET @OUTPUT = @ORGDIV
    SELECT A.DOCNUM
         , A.ITEMCD AS ITEM  -- shown as ITEM
         , ISNULL(A.ORDQTY, 0) AS ORDQTY
         , ISNULL(A.LOTNO, '')
      FROM XX311T A
END
"""
SELECT_SP = """CREATE PROCEDURE sp_XX310100_SELECT
    @WORKTYPE VARCHAR(10)
  , @DOCNUM   VARCHAR(20) = NULL
AS
IF @WORKTYPE = 'LIST'
BEGIN
    SELECT A.DOCNUM
         , A.LOTNO
      FROM XX311T A
END
"""
SCREEN = """using System;
namespace Demo.Screens
{
    public partial class XX310100 : FrmBase
    {
        public XX310100()
        {
            InitializeComponent();
        }

        private void Save()
        {
            string strHead = null;
            DataTable dtLine = (DataTable)grdLine.DataSource;
            dtLine.TableName = "XX311T";
            string strLine = XmlUtil.TableToXml(dtLine, DataRowState.Added | DataRowState.Modified);
            DbParameter parmOutput = new DbParameter("@OUTPUT", ParameterDirection.Output, DbType.String, 20);
            db.SaveTrn("sp_XX310100_SAVE"
                , new DbParameter("@WORKTYPE", "DELETE")   // delete, call (x, y)
                , new DbParameter("@ORGDIV", userInfo.Orgdiv)
                , new DbParameter("@USERID", userInfo.UserId)
                , new DbParameter("@XML_HEAD", strHead)
                , new DbParameter("@XML_LINE", strLine)
                , new DbParameter("@ITEMNM", txtItem.Text)
                , parmOutput);
            string key = parmOutput.Value.ToString();
            var parameters = new List<DbParameter>();
            parameters.Add(new DbParameter("@WORKTYPE", "LIST"));
            if (key != "")
                parameters.Add(new DbParameter("@DOCNUM", key));
            grdLine.DataSource = db.QuerySP("sp_XX310100_SELECT", parameters.ToArray());
            string note = "sp_XX310100_PRINT is printed elsewhere";
        }
    }
}
"""
DESIGNER = """namespace Demo.Screens
{
    partial class XX310100
    {
        private void InitializeComponent()
        {
            this.grdLine = new DevExpress.XtraGrid.GridControl();
            this.gvwLine = new DevExpress.XtraGrid.Views.Grid.GridView();
            this.colDOCNUM = new DevExpress.XtraGrid.Columns.GridColumn();
            this.colITEMCD = new DevExpress.XtraGrid.Columns.GridColumn();
            this.txtQty = new DevExpress.XtraEditors.TextEdit();
            this.grdLine.MainView = this.gvwLine;
            this.gvwLine.Columns.AddRange(new DevExpress.XtraGrid.Columns.GridColumn[] {
            this.colDOCNUM,
            this.colITEMCD});
            this.colDOCNUM.FieldName = "DOCNUM";
            this.colDOCNUM.Caption = "Document";
            this.colITEMCD.FieldName = "ITEMCD";
            this.txtQty.BindingField = "ORDQTY";
            this.Controls.Add(this.grdLine);
            this.Mystery.Thing(1);
            this.Text = "XX310100";
        }
    }
}
"""


def write(folder, name, text, encoding='utf-8'):
    path = Path(folder) / name
    path.write_text(text, encoding=encoding)
    return str(path)


def proc(body, params='@WORKTYPE VARCHAR(10)'):
    return 'CREATE PROCEDURE sp_XX990100_SAVE\n    %s\nAS\n%s\n' % (params, body)


def screen(body, fields=''):
    return ('namespace Demo\n{\n    public partial class XX990100 : FrmBase\n    {\n%s\n        private void Save()\n'
            '        {\n%s\n        }\n    }\n}\n' % (fields, body))


class SourceToolTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        d = Path(self.tmp.name)
        self.save, self.select = d / 'sp_XX310100_SAVE.sql', d / 'sp_XX310100_SELECT.sql'
        self.screen, self.designer = d / 'XX310100.cs', d / 'XX310100.Designer.cs'
        for path, text in ((self.save, SAVE_SP), (self.select, SELECT_SP), (self.screen, SCREEN),
                           (self.designer, DESIGNER)):
            path.write_text(text, encoding='utf-8')

    def tearDown(self):
        self.tmp.cleanup()

    def sql(self, text):
        return sp_outline.outline(write(self.tmp.name, 'case.sql', text))

    def cs(self, text):
        return cs_outline.outline_code(write(self.tmp.name, 'XX990100.cs', text))

    def test_sql_outline(self):
        o = sp_outline.outline(str(self.save))
        self.assertEqual((o['name'], o['schema']), ('sp_XX310100_SAVE', 'dbo'))
        self.assertEqual([(p['name'], p['default'], p['output'], p['line']) for p in o['params']][-2:],
                         [('@MEMO', None, False, 7), ('@OUTPUT', "''", True, 8)])
        self.assertEqual([(w['line'], w['op'], w['values']) for w in o['worktype_checks']],
                         [(13, 'NOT IN', ['NEW', 'EDIT']), (28, '=', ['NEW'])])
        self.assertEqual(o['worktype_guards'], [{'line': 13, 'nested': False, 'accepts': ['EDIT', 'NEW']}])
        self.assertEqual([(x['line'], x['param'], x['node'], [c['name'] for c in x['columns']]) for x in o['xml_sources']],
                         [(25, '@XML_LINE', 'xx311t', ['GBN', 'DOCNUM', 'ITEMCD', 'ORDQTY', 'LOTNO'])])
        self.assertEqual([(w['kind'], w['table']) for w in o['writes'] if not w['table'].startswith('@')],
                         [('INSERT', 'XX311T'), ('UPDATE', 'XX311T')])
        # INSERT … SELECT feeds a table, not the caller: only the last SELECT returns rows
        self.assertEqual(o['result_sets'], [{'line': 39, 'columns': ['DOCNUM', 'ITEM', 'ORDQTY', '(no name)']}])
        self.assertEqual(o['errors'], [{'line': 15, 'statement': 'RAISERROR', 'message': 'work type'}])
        self.assertEqual(o['output_assignments'], [{'line': 38, 'param': '@OUTPUT', 'via': 'SET'}])

    def test_sql_header_forms(self):
        o = self.sql("CREATE PROC dbo.sp_A (@A INT, @B VARCHAR(10) = 'x')\nWITH RECOMPILE\nAS\nSELECT 1 AS X")
        self.assertEqual([(p['name'], p['default']) for p in o['params']], [('@A', None), ('@B', "'x'")])
        o = self.sql('CREATE PROC sp_A @A INT AS SELECT @A AS V')  # AS on the header line
        self.assertEqual(([p['name'] for p in o['params']], o['result_sets']), (['@A'], [{'line': 1, 'columns': ['V']}]))
        o = self.sql('CREATE PROC sp_A @A AS INT, @B AS VARCHAR(5) OUTPUT WITH EXECUTE AS OWNER AS SET @B = 1')
        self.assertEqual([(p['name'], p['type'], p['output']) for p in o['params']],
                         [('@A', 'INT', False), ('@B', 'VARCHAR(5)', True)])

    def test_sql_result_sets(self):
        o = self.sql('CREATE PROCEDURE sp_A\nAS SELECT 1 AS ONE\nINSERT INTO T (A) VALUES (1) SELECT A FROM T\n'
                     "IF @W = 'A' SELECT B FROM T ELSE SELECT C FROM T\n"
                     'DECLARE C CURSOR FOR SELECT D FROM T\nSELECT @V += 1\nSELECT E INTO #X FROM T')
        self.assertEqual([(r['line'], r['columns']) for r in o['result_sets']],
                         [(2, ['ONE']), (3, ['A']), (4, ['B']), (4, ['C'])])
        o = self.sql("CREATE PROC sp_A AS\nSELECT A.X Y, 'a,b' AS 'Q', CASE WHEN 1 = 1 THEN 2 ELSE 3 END Z, COUNT(*) CNT"
                     ", A.Q * B.R, [W] = 1 FROM T A\nCOMMIT\nSELECT 2 K\nPRINT 1\nSELECT 3 L\nWHILE 1 = 0 BREAK")
        self.assertEqual([r['columns'] for r in o['result_sets']],
                         [['Y', 'Q', 'Z', 'CNT', '(no name)', 'W'], ['K'], ['L']])
        o = self.sql("CREATE PROC sp_A AS\nSELECT 'abc AS X")  # unterminated literal: no crash
        self.assertEqual(len(o['result_sets']), 1)

    def test_sql_outputs_calls_and_xml(self):
        o = self.sql('CREATE PROC sp_A @O INT OUTPUT AS\nSELECT @O = 1\nEXEC sp_B @P = @O OUTPUT\n'
                     "EXECUTE AS USER = 'x'\nEXEC (@S)\nEXEC @R = dbo.sp_C 1\nREVERT")
        self.assertEqual([(a['line'], a['via']) for a in o['output_assignments']], [(2, 'SELECT'), (3, 'EXEC OUTPUT')])
        self.assertEqual([(c['line'], c['name'], c['dynamic']) for c in o['exec_calls']],
                         [(3, 'sp_B', False), (5, None, True), (6, 'dbo.sp_C', False)])
        o = self.sql("CREATE PROC sp_A @X VARCHAR(MAX) AS\nEXEC SP_XML_PREPAREDOCUMENT @D OUTPUT, @X\n"
                     "SELECT A FROM OPENXML(@D, @PATH, 1) WITH (A INT)\n"
                     "SELECT ID FROM OPENXML(@D, '/ROOT/t', 1) WITH (ID INT '@Key', NM VARCHAR(10) '../NM', Q INT)")
        self.assertEqual([(x['line'], x['node']) for x in o['xml_sources']], [(3, None), (4, 't')])
        self.assertEqual([(c['name'], c['xml_name']) for c in o['xml_sources'][1]['columns']],
                         [('ID', 'Key'), ('NM', None), ('Q', 'Q')])

    def test_sql_worktype_guards(self):
        o = self.sql(proc("IF ISNULL(@WORKTYPE, '') NOT IN ('NEW', 'EDIT') AND @FLAG = 'Y' RAISERROR('x', 16, 1)\n"
                          "SET @WORKTYPE = 'Z'\nIF @WORKTYPE <> 'NEW' -- 'BAD'\nBEGIN\n  RAISERROR('y', 16, 1)\n"
                          "  RETURN\nEND\nIF @WORKTYPE IN ('NEW', 'EDIT')\nBEGIN\n  SELECT 1 AS ONE\n  RETURN\nEND\n"
                          "IF @WORKTYPE = 'A' PRINT 1 ELSE\u3000IF @WORKTYPE IN ('B', 'C') PRINT 2 ELSE THROW 50000, 'no', 1;"))
        self.assertEqual([(c['line'], c['op'], c['values']) for c in o['worktype_checks']],
                         [(4, 'NOT IN', ['NEW', 'EDIT']), (6, '<>', ['NEW']), (11, 'IN', ['NEW', 'EDIT']),
                          (16, '=', ['A']), (16, 'IN', ['B', 'C'])])
        # a condition testing something else, and a branch that works and returns, are not guards
        self.assertEqual(o['worktype_guards'], [{'line': 6, 'nested': False, 'accepts': ['NEW']},
                                                {'line': 16, 'nested': False, 'after_exit_line': 14,
                                                 'accepts': ['A', 'B', 'C'], 'else_line': 16}])

    def test_cs_outline(self):
        o = cs_outline.outline(str(self.screen))
        code, des = o['code'], o['designer']
        self.assertEqual((code['class'], code['base']), ('XX310100', 'FrmBase'))
        self.assertEqual([(m['name'], m['line'], m['end_line']) for m in code['methods']],
                         [('XX310100', 6, 9), ('Save', 11, 33)])
        save, select = code['sp_calls']
        self.assertEqual((save['line'], save['call'], save['in_method'], save['unresolved_args']),
                         (18, 'SaveTrn', 'Save', []))
        self.assertEqual([(p['name'], p['value'], p['direction']) for p in save['params']][0], ('@WORKTYPE', '"DELETE"', 'input'))
        self.assertEqual(save['params'][-1], {'name': '@OUTPUT', 'value': None, 'direction': 'output', 'line': 17})
        self.assertEqual(save['params'][3]['null'], 'explicit')  # `= null` ran last and nothing else changes it
        self.assertEqual(save['params'][4]['xml'], {'builder': 'TableToXml', 'builder_line': 16, 'table_var': 'dtLine',
                                                    'states': ['Added', 'Modified'], 'table_name': 'XX311T',
                                                    'table_name_line': 15, 'table_name_scope': 'method'})
        self.assertEqual([(p['name'], p['line'], p.get('conditional')) for p in select['params']],
                         [('@WORKTYPE', 28, None), ('@DOCNUM', 30, True)])
        self.assertEqual(code['other_sp_names'], [])  # a sentence naming a procedure is not a call
        self.assertEqual([(t['line'], t['target'], t['name']) for t in code['table_names']], [(15, 'dtLine', 'XX311T')])
        self.assertEqual(code['output_reads'], [{'line': 26, 'variable': 'parmOutput', 'param': '@OUTPUT'}])
        self.assertEqual([(c['name'], c['field'], c['caption'], c['line']) for c in des['grids'][0]['columns']],
                         [('colDOCNUM', 'DOCNUM', 'Document', 16), ('colITEMCD', 'ITEMCD', None, 18)])
        self.assertEqual(des['field_properties'], [{'control': 'txtQty', 'property': 'BindingField', 'value': 'ORDQTY',
                                                    'line': 19}])
        self.assertEqual(des['not_understood'], {'count': 1, 'lines': [21]})
        self.assertEqual(des['form_properties'], [{'property': 'Text', 'value': '"XX310100"', 'line': 22}])

    def test_cs_call_identity(self):
        o = self.cs(screen('            Log.Write("sp_XX990100_SAVE");\n            var s = GetString("p_code");\n'
                           '            db.ExecProc("other.sp_XX990100_SAVE", new DbParameter("@A", 1));'))
        self.assertEqual([(c['line'], c['sp']) for c in o['sp_calls']], [(10, 'other.sp_XX990100_SAVE')])
        self.assertEqual([(x['line'], x['context']) for x in o['other_sp_names']],
                         [(8, 'first argument of Log.Write')])

    def test_cs_methods(self):
        o = self.cs('namespace Demo\n{\n    [Serializable]\n    public class XX990100 : FrmBase\n    {\n'
                    '        [Browsable(false)]\n\n        public async Task<List<int>> Load<T>(T x) where T : class\n'
                    '        {\n            var w = new Widget() { A = 1 };\n        }\n'
                    '        public int Calc() => Run("sp_XX990100_CALC", new DbParameter("@A", 1));\n'
                    '        DataTable dtList\n        {\n            get { return db.QuerySP("sp_XX990100_SELECT", '
                    'new DbParameter("@A", 1)); }\n        }\n    }\n}\n')
        self.assertEqual([(m['name'], m['line'], m['end_line']) for m in o['methods']],
                         [('Load', 8, 11), ('Calc', 12, 12), ('dtList.get', 15, 15)])
        self.assertEqual([c['in_method'] for c in o['sp_calls']], ['Calc', 'dtList.get'])

    def test_cs_source_order(self):
        o = self.cs(screen('            var ps = new List<DbParameter>();\n'
                           '            ps.Add(new DbParameter("@OLD", 1));\n            ps.Clear();\n'
                           '            ps.Add(new DbParameter("@A", Fn(new Dictionary<string, int>(), x)));\n'
                           '            string v = null;\n            v = "x";\n            string w = "y";\n'
                           '            db.RunProc("sp_XX990100_SAVE", ps.ToArray());\n'
                           '            db.RunProc("sp_XX990100_SAVE", new DbParameter("@B", v), new DbParameter("@C", w),'
                           ' new DbParameter("@D", null), helperParams);\n'
                           '            w = null;\n            ps = Build();\n            ps.Add(new DbParameter("@LATE", 2));'))
        first, second = o['sp_calls']
        self.assertEqual([(p['name'], p['value']) for p in first['params']],
                         [('@A', 'Fn(new Dictionary<string, int>(), x)')])
        self.assertEqual([(p['name'], p.get('null')) for p in second['params']],
                         [('@B', None), ('@C', None), ('@D', 'explicit')])
        self.assertEqual([u['text'] for u in second['unresolved_args']], ['helperParams'])

    def test_cs_strings_and_encoding(self):
        text = screen('            string a = $"{(x == null ? "a" : "b")} \\"q\\" {s}";\n'
                      '            string r = """\n              raw " text ("sp_XX990100_X")\n              """;\n'
                      '            db.RunProc("sp_XX990100_SAVE", new DbParameter("@A", a));\n'
                      '            string bad = "unterminated\n')
        o = cs_outline.outline_code(write(self.tmp.name, 'XX990100.cs', text, encoding='utf-16'))
        self.assertEqual([(c['line'], [p['name'] for p in c['params']]) for c in o['sp_calls']], [(12, ['@A'])])
        big = screen('\n'.join('            // %s' % ('x ' * 200) for _ in range(3000)))
        start = time.time()
        self.cs(big)
        self.assertLess(time.time() - start, 10)

    def test_field_usage(self):
        hits = cs_outline.field_usage('ORDQTY', [self.tmp.name])['files']
        self.assertEqual([(Path(f['file']).name, [(h['line'], h['kind']) for h in f['hits']]) for f in hits],
                         [('XX310100.Designer.cs', [(19, 'field property')])])
        lower = cs_outline.field_usage('docnum', [self.tmp.name])['files']
        self.assertTrue(all(not h['exact_case'] for f in lower for h in f['hits']))
        two = write(self.tmp.name, 'Two.cs', 'class Two { void A() { var a = r["ITEMCD"]; var b = r["ITEMCD"]; } }')
        one = cs_outline.field_usage('ITEMCD', two, max_results=1)  # a single path string, capped per hit
        self.assertEqual((one['hits'], one['truncated']), (1, True))

    def test_contract_diff(self):
        d = contract_diff.diff(str(self.screen), str(self.save))
        rows = {str(r['row']): r for r in d['rows']}
        self.assertEqual(d['calls'], [{'line': 18, 'call': 'SaveTrn', 'in_method': 'Save'}])
        self.assertEqual(rows['1']['details'][0]['rule'],
                         'erp sp-save.md: the call that opens the transaction decides what the procedure may hold')
        issues = {(x['param'], x['issue'].split(' (')[0]) for x in rows['2, 3']['details']}
        self.assertEqual(rows['2, 3']['status'], 'mismatch')
        self.assertIn(('@ITEMNM', 'sent but not declared by the procedure'), issues)
        self.assertIn(('@MEMO', 'declared without default, not sent'), issues)
        self.assertIn(('@XML_HEAD', 'value null: ADO.NET does not send it and the procedure has no default'), issues)
        self.assertEqual(rows['4']['status'], 'mismatch')  # DELETE is rejected by NOT IN ('NEW', 'EDIT')
        self.assertEqual((rows['5']['status'], rows['5']['details'][0]['issue']), ('mismatch', 'case differs'))
        self.assertEqual(rows['6']['status'], 'match')
        self.assertEqual((rows['7']['status'], rows['7']['details'][0]['not_found']), ('check', ['LOTNO']))
        with_source = contract_diff.diff(str(self.screen), str(self.save), [str(self.select)])
        self.assertEqual({str(r['row']): r['status'] for r in with_source['rows']}['7'], 'match')
        self.assertEqual(rows['12']['details'][0]['screen_reads'], ['@OUTPUT line 26'])
        none = contract_diff.diff(str(self.screen), str(self.select))
        self.assertEqual({str(r['row']): r['status'] for r in none['rows']}['2, 3'], 'match')

    def test_contract_diff_uncertain_is_check(self):
        sp = write(self.tmp.name, 'sp_XX990100_SAVE.sql', proc(
            "IF @WORKTYPE = 'X' PRINT 1\nIF @A = 1 BEGIN IF @WORKTYPE <> 'NEW' RAISERROR('n', 16, 1) END\n"
            "EXEC SP_XML_PREPAREDOCUMENT @D OUTPUT, @XML\n"
            "SELECT ID FROM OPENXML(@D, '/ROOT/XX991T', 1) WITH (ID INT '@Key', NM VARCHAR(10))",
            '@WORKTYPE VARCHAR(10), @A INT, @B INT, @XML VARCHAR(MAX)'))
        code = screen('            db.ExecProc("sp_XX990100_SAVE", new DbParameter("@WORKTYPE", "EDIT"),'
                      ' new DbParameter("@XML", strXml), extraParams);\n'
                      '            // var c = row["NM"];\n'
                      '            db.ExecProc("dbo.sp_XX990100_SAVE", new DbParameter("@WORKTYPE", "EDIT"),'
                      ' new DbParameter("@A", 1), new DbParameter("@B", null), new DbParameter("@XML", '
                      'XmlUtil.TableToXml(dtLine)));',
                      '        DataTable dtLine;\n        private void Init() { dtLine.TableName = "XX991T"; }\n')
        d = contract_diff.diff(write(self.tmp.name, 'XX990100.cs', code), sp)
        rows = {str(r['row']): r for r in d['rows']}
        p23 = [(x.get('call_line'), x.get('param'), x['issue'].split(' (')[0].split(';')[0])
               for x in rows['2, 3']['details']]
        # call 1 has an argument the tool could not read: a missing parameter is a check there, a mismatch in call 2
        self.assertIn((10, '@A', 'declared without default, not sent among the arguments read'), p23)
        self.assertIn((12, '@B', 'value null: ADO.NET does not send it and the procedure has no default'), p23)
        self.assertEqual(rows['2, 3']['status'], 'mismatch')
        self.assertEqual(rows['4']['status'], 'check')  # the only guard is nested under another IF
        # TableName is set in another method, so the XML table is a check, not a mismatch
        self.assertEqual(rows['5']['status'], 'check')
        self.assertEqual(rows['7']['details'][0]['not_found'], ['Key', 'NM'])  # the commented indexer does not count
        other = contract_diff.diff(write(self.tmp.name, 'XX990100.cs', code.replace('"dbo.sp_', '"other.sp_')), sp)
        self.assertEqual([c['line'] for c in other['calls']], [10])

    def rows(self, sp_text, cs_text, params='@WORKTYPE VARCHAR(10)'):
        sp = write(self.tmp.name, 'sp_XX990100_SAVE.sql', proc(sp_text, params))
        d = contract_diff.diff(write(self.tmp.name, 'XX990100.cs', cs_text), sp)
        return {str(r['row']): r for r in d['rows']}

    def test_review2_worktype_paths(self):
        # an earlier branch that returns: LIST never reaches the NOT IN guard
        r = self.rows("IF @WORKTYPE = 'LIST' BEGIN SELECT A FROM XX1T RETURN END\n"
                      "IF @WORKTYPE NOT IN ('NEW', 'EDIT') BEGIN RAISERROR('x', 16, 1) RETURN END",
                      screen('            db.ExecProc("sp_XX990100_SAVE", new DbParameter("@WORKTYPE", "LIST"));'))
        self.assertEqual(r['4']['status'], 'check')
        # a branch that only works or only returns is not a guard
        o = self.sql(proc("IF @WORKTYPE = 'CHK' BEGIN SET @CNT = (SELECT COUNT(*) FROM XX1T) RETURN END\n"
                          "IF @WORKTYPE = 'X' RETURN 0"))
        self.assertEqual(o['worktype_guards'], [])
        # a value changed on some paths only is a check, also for null
        r = self.rows("IF @WORKTYPE NOT IN ('NEW') RAISERROR('x', 16, 1)", screen(
            '            var pw = new DbParameter("@WORKTYPE", "NEW");\n            if (isDel) pw.Value = "DELETE";\n'
            '            var pb = new DbParameter("@B", 1);\n            if (clear) pb.Value = null;\n'
            '            db.ExecProc("sp_XX990100_SAVE", pw, pb);'), '@WORKTYPE VARCHAR(10), @B INT')
        self.assertEqual((r['4']['status'], r['2, 3']['status']), ('check', 'check'))

    def test_review2_lists_and_calls(self):
        sp = "SELECT 1 AS ONE"
        params = '@USERID VARCHAR(10), @A INT'
        r = self.rows(sp, screen('            var ps = new List<DbParameter>();\n'
                                 '            ps.Add(new DbParameter("@A", 1));\n            AddCommon(ps);\n'
                                 '            db.ExecProc("sp_XX990100_SAVE", ps.ToArray());'), params)
        self.assertEqual(r['2, 3']['status'], 'check')  # a helper may add @USERID
        r = self.rows(sp, screen('            var ps = new List<DbParameter>();\n'
                                 '            ps.Add(new DbParameter("@A", 1));\n            ps.AddUser(u);\n'
                                 '            db.ExecProc("sp_XX990100_SAVE", ps.ToArray());'), params)
        self.assertEqual(r['2, 3']['status'], 'check')  # so may an extension method
        r = self.rows(sp, screen('            var cmd = new SqlCommand("sp_XX990100_SAVE", conn);\n'
                                 '            cmd.Parameters.AddWithValue("@A", 1);'), params)
        self.assertEqual(r['2, 3']['status'], 'check')
        r = self.rows(sp, screen('            var rv = new SqlParameter("@RETURN_VALUE", SqlDbType.Int) '
                                 '{ Direction = ParameterDirection.ReturnValue };\n'
                                 '            db.ExecProc("sp_XX990100_SAVE", new DbParameter("@USERID", u),'
                                 ' new DbParameter("@A", 1), rv);'), params)
        self.assertEqual(r['2, 3']['status'], 'match')
        r = self.rows(sp, screen('            var ps = new List<DbParameter>();\n'
                                 '            ps.Add(new DbParameter("@USERID", u));\n'
                                 '            ps.Add(new DbParameter("@A", 1));\n            if (reset) ps.Clear();\n'
                                 '            db.ExecProc("sp_XX990100_SAVE", ps.ToArray());'), params)
        self.assertEqual(r['2, 3']['status'], 'check')
        r = self.rows(sp, screen('', '        void Fill(List<DbParameter> ps)\n        {\n'
                                     '            ps.Add(new DbParameter("@A", 1));\n'
                                     '            db.ExecProc("sp_XX990100_SAVE", ps.ToArray());\n        }\n'), params)
        self.assertEqual(r['2, 3']['status'], 'check')  # the list arrived as a parameter
        o = self.cs(screen('#if false\n            db.ExecProc("sp_XX990100_OLD", new DbParameter("@Z", 1));\n#endif\n'
                           '#if DEBUG\n            db.ExecProc("sp_XX990100_SAVE", new DbParameter("@Z", 1));\n#endif'))
        self.assertEqual([(c['sp'], c.get('preprocessor')) for c in o['sp_calls']], [('sp_XX990100_SAVE', 'DEBUG')])
        self.assertEqual(o['other_sp_names'][0]['context'], 'call inside #if false (never compiled)')
        o = self.cs(screen('            switch (k)\n            {\n                case 1:\n'
                           '                    ps.Add(new DbParameter("@A", 1));\n                    break;\n'
                           '                case 2:\n                    db.ExecProc("sp_XX990100_SAVE", ps);\n'
                           '                    break;\n            }',
                           '        List<DbParameter> ps = new List<DbParameter>();\n'))
        self.assertEqual([p.get('conditional') for p in o['sp_calls'][0]['params']], [True])

    def test_review2_table_names(self):
        sp = ("EXEC SP_XML_PREPAREDOCUMENT @D OUTPUT, @XML\n"
              "SELECT ID FROM OPENXML(@D, '/ROOT/XX991T', 1) WITH (ID INT)")
        params = '@XML VARCHAR(MAX)'
        r = self.rows(sp, screen('            if (isLine) dt.TableName = "XX991T"; else dt.TableName = "XX992T";\n'
                                 '            db.ExecProc("sp_XX990100_SAVE", new DbParameter("@XML", XmlUtil.TableToXml(dt)));'),
                      params)
        self.assertEqual(r['5']['status'], 'check')
        r = self.rows(sp, screen('            var ch = dtLine.GetChanges();\n'
                                 '            db.ExecProc("sp_XX990100_SAVE", new DbParameter("@XML", XmlUtil.TableToXml(ch)));',
                                 '        DataTable dtLine = new DataTable("XX999T");\n'
                                 '        void Init() { dtLine.TableName = "XX991T"; }\n'), params)
        self.assertEqual(r['5']['status'], 'check')
        for path in ("/ROOT/*", '/ROOT/XX991T[@GBN="NEW"]'):
            r = self.rows(sp.replace('/ROOT/XX991T', path.replace("'", "''")), screen(
                '            dt.TableName = "XX992T";\n'
                '            db.ExecProc("sp_XX990100_SAVE", new DbParameter("@XML", XmlUtil.TableToXml(dt)));'), params)
            self.assertEqual(r['5']['status'], 'check')
        r = self.rows(sp.replace('WITH (ID INT)', 'WITH XX991T'), screen(
            '            dt.TableName = "XX991T";\n'
            '            db.ExecProc("sp_XX990100_SAVE", new DbParameter("@XML", XmlUtil.TableToXml(dt)));'), params)
        self.assertEqual(r['7']['status'], 'check')  # no columns read is not a match

    def test_review2_outline_facts(self):
        o = self.sql('CREATE PROC sp_A @A INT AS\nEXEC sp_XX1 NULL, @A\nIF @A = 1 INSERT INTO XX1T (A) VALUES (1)\n'
                     'SELECT A COLLATE Korean_Wansung_CI_AS FROM XX1T\nGO\nGRANT EXECUTE ON dbo.sp_A TO XXROLE')
        self.assertEqual([c['name'] for c in o['exec_calls']], ['sp_XX1'])
        self.assertEqual([(w['kind'], w['table']) for w in o['writes']], [('INSERT', 'XX1T')])
        self.assertEqual(o['result_sets'][0]['columns'], ['A'])
        path = write(self.tmp.name, 'u16.sql', 'CREATE PROC sp_A AS SELECT 1 AS ONE', encoding='utf-16-le')
        self.assertEqual(sp_outline.outline(path)['name'], 'sp_A')
        o = self.cs(screen('', '        public (int, string) Load(int x)\n        {\n'
                               '            return db.ExecProc("sp_XX990100_SELECT", new DbParameter("@A", x));\n        }\n'))
        self.assertEqual(o['sp_calls'][0]['in_method'], 'Load')

    def test_review2_scale(self):
        chain = "IF @WORKTYPE = 'A0' PRINT 0\n" + ''.join("ELSE IF @WORKTYPE = 'A%d' PRINT %d\n" % (i, i)
                                                       for i in range(1, 1500)) + "ELSE RAISERROR('x', 16, 1)"
        self.assertEqual(len(self.sql(proc(chain))['worktype_guards'][0]['accepts']), 1500)
        with self.assertRaises(ValueError):
            self.sql('CREATE PROC sp_A AS\n' + 'BEGIN\n' * 2000 + 'END\n' * 2000)
        many = ''.join('        void M%d() { db.ExecProc("sp_XX990100_SAVE", new DbParameter("@A", %d)); }\n' % (i, i)
                       for i in range(3000))
        arms = 'var r = k switch { %s, _ => 0 };' % ', '.join('%d => %d' % (i, i) for i in range(4000))
        start = time.time()
        o = self.cs(screen('            ' + arms, many))
        self.assertEqual(len(o['sp_calls']), 3000)
        self.assertLess(time.time() - start, 8)

    def test_server_serves_the_tools(self):
        calls = [{'jsonrpc': '2.0', 'id': 1, 'method': 'tools/call',
                  'params': {'name': 'contract_diff', 'arguments': {'screen': str(self.screen), 'procedure': str(self.save)}}},
                 {'jsonrpc': '2.0', 'id': 2, 'method': 'tools/call',
                  'params': {'name': 'sql_outline', 'arguments': {'path': str(self.save) + '.missing'}}},
                 {'jsonrpc': '2.0', 'id': 3, 'method': 'tools/call',
                  'params': {'name': 'cs_outline', 'arguments': {'path': str(self.designer)}}},
                 {'jsonrpc': '2.0', 'id': 4, 'method': 'tools/call', 'params': [1]},
                 {'jsonrpc': '2.0', 'id': 5, 'method': 'tools/call',
                  'params': {'name': 'cs_field_usage', 'arguments': {'field': 'X', 'paths': 'C:/x', 'max_results': '5'}}},
                 {'jsonrpc': '2.0', 'id': 6, 'method': 'ping'}]
        lines = [json.dumps(c) for c in calls]
        lines.insert(3, '[' * 100000)
        proc_ = subprocess.run([sys.executable, '-B', str(ROOT / 'mcp' / 'ace_mcp.py')],
                               input='\n'.join(lines) + '\n', capture_output=True, text=True,
                               encoding='utf-8', timeout=60)
        replies = {r['id']: r for r in map(json.loads, proc_.stdout.splitlines())}
        self.assertEqual(json.loads(replies[1]['result']['content'][0]['text'])['summary']['mismatch'], 3)
        self.assertTrue(replies[2]['result']['isError'])
        self.assertIn('designer', json.loads(replies[3]['result']['content'][0]['text']))
        self.assertEqual(replies[None]['error']['code'], -32700)  # deep JSON is a parse error, not a crash
        self.assertEqual(replies[4]['error']['code'], -32602)
        self.assertIn('paths must be array', replies[5]['result']['content'][0]['text'])
        self.assertEqual(replies[6]['result'], {})


if __name__ == '__main__':
    unittest.main()
