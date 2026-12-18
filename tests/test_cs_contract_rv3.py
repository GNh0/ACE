"""cs_outline and contract_diff on values the tool cannot follow: they become checks, never mismatches.

Real mismatches (settled by the source) must stay mismatches. Invented names only.
"""
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
for sub in ('sql', 'csharp', 'erp', 'pb'):
    sys.path.insert(0, str(ROOT / 'skills' / sub / 'scripts'))
import contract_diff  # noqa: E402
import cs_outline  # noqa: E402
import pb_mcp  # noqa: E402

PARAMS = '@WORKTYPE VARCHAR(10), @USERID VARCHAR(20), @XML VARCHAR(MAX)'
XML_SP = ("IF @WORKTYPE NOT IN ('NEW', 'EDIT') BEGIN RAISERROR('x', 16, 1) RETURN END\n"
          "EXEC SP_XML_PREPAREDOCUMENT @D OUTPUT, @XML\n"
          "SELECT ID FROM OPENXML(@D, '/ROOT/XX991T', 1) WITH (ID INT, GBN VARCHAR(3)) WHERE GBN = 'NEW'")


def proc(body, params=PARAMS, name='sp_XX990100_SAVE'):
    return 'CREATE PROCEDURE %s\n    %s\nAS\nBEGIN\n%s\nEND\n' % (name, params, body)


def screen(body, members=''):
    return ('namespace Demo\n{\n    public partial class XX990100 : FrmBase\n    {\n%s\n        private void Save()\n'
            '        {\n            DataTable dt = (DataTable)grd.DataSource;\n            dt.TableName = "XX991T";\n'
            '%s\n        }\n    }\n}\n' % (members, body))


CALL = ('            db.SaveTrn("sp_XX990100_SAVE", new DbParameter("@WORKTYPE", "NEW"), '
        'new DbParameter("@USERID", u), new DbParameter("@XML", XmlUtil.TableToXml(dt)));')


class UnsureIsCheckTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def write(self, name, text):
        p = self.dir / name
        p.write_text(text, encoding='utf-8')
        return str(p)

    def diff(self, cs_text, sp_text=XML_SP, sp_file=None):
        sp = self.write('sp.sql', sp_file or proc(sp_text))
        d = contract_diff.diff(self.write('XX990100.cs', cs_text), sp)
        return {str(r['row']): r['status'] for r in d['rows']}, d

    def code(self, cs_text):
        return cs_outline.outline_code(self.write('XX990100.cs', cs_text))

    def test_baseline_has_no_mismatch(self):
        rows, _ = self.diff(screen(CALL))
        self.assertEqual((rows['2, 3'], rows['4'], rows['5']), ('match', 'check', 'match'))  # 4: no NEW branch

    def test_list_given_to_a_method_is_check(self):
        for helper in ('AddCommon(ps);', 'AddCommon(ref ps);', 'this.AddCommon(ps);', 'var copy = ps;'):
            rows, _ = self.diff(screen(
                '            var ps = new List<DbParameter>();\n'
                '            ps.Add(new DbParameter("@WORKTYPE", "NEW"));\n'
                '            ps.Add(new DbParameter("@XML", XmlUtil.TableToXml(dt)));\n'
                '            %s\n            db.SaveTrn("sp_XX990100_SAVE", ps.ToArray());' % helper))
            self.assertEqual(rows['2, 3'], 'check', helper)

    def test_call_through_a_method_of_the_file_is_check(self):
        rows, d = self.diff(screen(
            '            SaveData("sp_XX990100_SAVE", new DbParameter("@WORKTYPE", "NEW"), '
            'new DbParameter("@XML", XmlUtil.TableToXml(dt)));',
            '        void SaveData(string sp, params DbParameter[] ps) { db.SaveTrn(sp, ps); }\n'))
        self.assertEqual(rows['2, 3'], 'check')  # SaveData may add @USERID
        self.assertNotIn('mismatch', rows.values())

    def test_preprocessor_add_is_check_and_dead_region_ignored(self):
        rows, _ = self.diff(screen(
            '            var ps = new List<DbParameter>();\n'
            '            ps.Add(new DbParameter("@WORKTYPE", "NEW"));\n#if OLD_API\n'
            '            ps.Add(new DbParameter("@USER_ID", u));\n#else\n'
            '            ps.Add(new DbParameter("@USERID", u));\n#endif\n#if false\n'
            '            ps.Add(new DbParameter("@GONE", u));\n#endif\n'
            '            ps.Add(new DbParameter("@XML", XmlUtil.TableToXml(dt)));\n'
            '            db.SaveTrn("sp_XX990100_SAVE", ps.ToArray());'))
        self.assertEqual(rows['2, 3'], 'check')
        _, d = self.diff(screen(
            '            var ps = new List<DbParameter>();\n#if false\n'
            '            ps.Add(new DbParameter("@GONE", u));\n#endif\n'
            '            ps.Add(new DbParameter("@WORKTYPE", "NEW"));\n            ps.Add(new DbParameter("@USERID", u));\n'
            '            ps.Add(new DbParameter("@XML", XmlUtil.TableToXml(dt)));\n'
            '            db.SaveTrn("sp_XX990100_SAVE", ps.ToArray());'))
        self.assertEqual(d['rows'][1]['status'], 'match')

    def test_parameter_changed_elsewhere_is_check(self):
        cases = [
            ('            var px = new DbParameter("@XML", null);\n            FillXml(px);\n'
             '            db.SaveTrn("sp_XX990100_SAVE", new DbParameter("@WORKTYPE", "NEW"), '
             'new DbParameter("@USERID", u), px);',
             '        void FillXml(DbParameter p) { p.Value = XmlUtil.TableToXml(dt); }\n'),
            ('            var ps = new List<DbParameter> { new DbParameter("@WORKTYPE", "NEW"), '
             'new DbParameter("@USERID", u), new DbParameter("@XML", null) };\n'
             '            ps.Find(x => x.ParameterName == "@XML").Value = XmlUtil.TableToXml(dt);\n'
             '            db.SaveTrn("sp_XX990100_SAVE", ps.ToArray());', ''),
            ('            var ps = new List<DbParameter> { new DbParameter("@WORKTYPE", "NEW"), '
             'new DbParameter("@USERID", u), new DbParameter("@XML", null) };\n'
             '            DbParameter px = ps[2];\n            px.Value = XmlUtil.TableToXml(dt);\n'
             '            db.SaveTrn("sp_XX990100_SAVE", ps.ToArray());', ''),
            ('            var ps = new List<DbParameter> { new DbParameter("@WORKTYPE", "NEW"), '
             'new DbParameter("@USERID", null), new DbParameter("@XML", XmlUtil.TableToXml(dt)) };\n'
             '            foreach (DbParameter p in ps) if (p.Value == null) p.Value = DBNull.Value;\n'
             '            db.SaveTrn("sp_XX990100_SAVE", ps.ToArray());', ''),
        ]
        for body, members in cases:
            rows, _ = self.diff(screen(body, members))
            self.assertEqual(rows['2, 3'], 'check', body)

    def test_settled_mismatches_stay(self):
        rows, _ = self.diff(screen(CALL.replace('"@USERID"', '"@USER_ID"')))
        self.assertEqual(rows['2, 3'], 'mismatch')
        rows, _ = self.diff(screen(CALL.replace('"NEW"', '"DELETE"')))
        self.assertEqual(rows['4'], 'mismatch')
        rows, _ = self.diff(screen(CALL).replace('"XX991T"', '"XX992T"'))
        self.assertEqual(rows['5'], 'mismatch')
        rows, _ = self.diff(screen('            string user = null;\n' + CALL.replace(', u)', ', user)')))
        self.assertEqual(rows['2, 3'], 'mismatch')  # null on every path: ADO.NET sends nothing

    def test_index_filled_array(self):
        rows, _ = self.diff(screen(
            '            var ps = new DbParameter[3];\n'
            '            ps[0] = new DbParameter("@WORKTYPE", "NEW");\n            ps[1] = new DbParameter("@USERID", null);\n'
            '            ps[2] = new DbParameter("@XML", XmlUtil.TableToXml(dt));\n            ps[1].Value = u;\n'
            '            db.SaveTrn("sp_XX990100_SAVE", ps);'))
        self.assertEqual(rows['2, 3'], 'match')
        rows, _ = self.diff(screen(
            '            var ps = new DbParameter[3];\n'
            '            ps[0] = new DbParameter("@WORKTYPE", "NEW");\n            ps[2] = new DbParameter("@XML", null);\n'
            '            db.SaveTrn("sp_XX990100_SAVE", ps);'))
        self.assertEqual(rows['2, 3'], 'check')  # slot 1 never set where the tool can see it

    def test_unsettled_slot_keeps_the_original_parameter(self):
        for assignment in ('ps[i] = p;', 'if (flag) ps[0] = p;', 'ps[0] = Lookup();'):
            code = self.code(screen(
                'var ps = new DbParameter[] { new DbParameter("@USERID", u) };\n'
                'var p = new DbParameter("@OTHER", 1);\n' + assignment +
                '\ndb.SaveTrn("sp_XX990100_SAVE", ps);'))
            call = code['sp_calls'][0]
            self.assertEqual([p['name'] for p in call['params']], ['@USERID'], assignment)
            self.assertIn('set at line', call['unresolved_args'][0]['issue'])

    def test_value_changed_after_add_is_followed(self):
        o = self.code(screen(
            '            var ps = new List<DbParameter>();\n            var p = new DbParameter("@USERID", u);\n'
            '            ps.Add(p);\n            p.Value = null;\n            db.SaveTrn("sp_XX990100_SAVE", ps.ToArray());'))
        self.assertEqual(o['sp_calls'][0]['params'][0]['null'], 'explicit')

    def test_lambda_and_branch_changes_are_conditional(self):
        o = self.code(screen(
            '            var ps = new List<DbParameter>();\n            ps.Add(new DbParameter("@WORKTYPE", "NEW"));\n'
            '            Action reset = () => ps.Clear();\n            db.SaveTrn("sp_XX990100_SAVE", ps.ToArray());'))
        self.assertTrue(o['sp_calls'][0]['params'][0].get('conditional') or o['sp_calls'][0]['unresolved_args'])

    def test_conditional_xml_and_tablename(self):
        rows, _ = self.diff(screen(
            '            string x = XmlUtil.TableToXml(dt);\n            if (preview) x = XmlUtil.TableToXml(dt2);\n'
            + CALL.replace('XmlUtil.TableToXml(dt)', 'x')))
        self.assertEqual(rows['5'], 'check')
        rows, _ = self.diff(screen('#if NEW_TABLE\n            dt.TableName = "XX992T";\n#endif\n' + CALL))
        self.assertEqual(rows['5'], 'check')
        o = self.code(screen(CALL.replace('TableToXml', 'TableToXML')))
        self.assertEqual(o['sp_calls'][0]['params'][2]['xml']['builder'], 'TableToXML')

    def test_procedure_reassigns_worktype(self):
        rows, _ = self.diff(screen(CALL.replace('"NEW"', '"SAVE"')),
                            "IF @WORKTYPE = 'SAVE' SET @WORKTYPE = 'NEW'\n" + XML_SP)
        self.assertEqual(rows['4'], 'check')

    def test_else_if_that_raises_is_not_a_branch(self):
        sp = ("IF @WORKTYPE = 'NEW' SELECT 1 AS V ELSE IF @WORKTYPE = 'EDIT' RAISERROR('x', 16, 1)\n"
              "EXEC SP_XML_PREPAREDOCUMENT @D OUTPUT, @XML\n"
              "SELECT ID FROM OPENXML(@D, '/ROOT/XX991T', 1) WITH (ID INT)")
        rows, _ = self.diff(screen(CALL.replace('"NEW"', '"EDIT"')), sp)
        self.assertEqual(rows['4'], 'mismatch')
        rows, _ = self.diff(screen(CALL), sp)
        self.assertEqual(rows['4'], 'match')

    def test_file_with_two_procedures(self):
        text = (proc("IF @WORKTYPE <> 'X' RAISERROR('x', 16, 1)", name='sp_XX990100_OTHER') + 'GO\n' + proc(XML_SP))
        rows, d = self.diff(screen(CALL), sp_file=text)
        self.assertEqual(d['sp'], 'sp_XX990100_SAVE')
        self.assertEqual(d['other_procedures_in_file'], ['sp_XX990100_OTHER'])
        self.assertNotIn('mismatch', rows.values())

    def test_gbn_tied_to_nodes(self):
        sp = XML_SP + "\nIF EXISTS(SELECT 1 FROM XX993T WHERE GBN = 'DEL') PRINT 1"
        rows, _ = self.diff(screen(CALL.replace('TableToXml(dt)', 'TableToXml(dt, DataRowState.Added)')), sp)
        self.assertEqual(rows['6'], 'check')  # a GBN check the tool cannot tie to the XML node
        rows, _ = self.diff(screen(CALL.replace('TableToXml(dt)', 'TableToXml(dt, DataRowState.Added)')))
        self.assertEqual(rows['6'], 'match')

    def test_optional_parameter_default_is_not_an_assignment(self):
        rows, _ = self.diff(screen('            Run();', '        void Run(string user = null)\n        {\n'
                                   '            DataTable dt = (DataTable)grd.DataSource;\n            dt.TableName = "XX991T";\n'
                                   + CALL.replace(', u)', ', user)') + '\n        }\n'))
        self.assertEqual(rows['2, 3'], 'check')  # may be null: the caller may pass a value

    def test_xml_built_in_each_branch(self):
        body = ('            string x = string.Empty;\n            if (del)\n            {\n'
                '                dt.TableName = "%s";\n                x = XmlUtil.TableToXml(dt, DataRowState.Deleted);\n'
                '            }\n            else\n            {\n                dt.TableName = "%s";\n'
                '                x = XmlUtil.TableToXml(dt);\n            }\n' + CALL.replace('XmlUtil.TableToXml(dt)', 'x'))
        for names, want in ((('XX992T', 'XX992T'), 'mismatch'), (('XX991T', 'XX991T'), 'match'),
                            (('XX991T', 'XX992T'), 'check')):
            rows, _ = self.diff(screen(body % names))
            self.assertEqual(rows['5'], want, names)

    def test_procedure_trims_worktype(self):
        sp = "SET @WORKTYPE = ISNULL(NULLIF(LTRIM(RTRIM(@WORKTYPE)), ''), 'NEW')\n" + XML_SP
        rows, _ = self.diff(screen(CALL.replace('"NEW"', '"DELETE"')), sp)
        self.assertEqual(rows['4'], 'mismatch')  # trimming keeps DELETE, which the guard rejects
        rows, _ = self.diff(screen(CALL.replace('"NEW"', '""')), sp)
        self.assertEqual(rows['4'], 'check')

    def test_review4_list_changes(self):
        sp = 'SELECT 1 AS ONE'
        one = '@A INT'
        cases = [  # (screen body, fields, expected row 2-3)
            ('            var ps = new List<DbParameter> { new DbParameter("@A", 1), new DbParameter("@EXTRA", 2) };\n'
             '            ps.RemoveAt(1);\n            db.SaveTrn("sp_XX990100_SAVE", ps.ToArray());', '', 'check'),
            ('            var p = ps.First();\n            p.ParameterName = "@B";\n'
             '            db.SaveTrn("sp_XX990100_SAVE", ps.ToArray());',
             '        List<DbParameter> ps = new List<DbParameter> { new DbParameter("@A", 1) };\n', 'check'),
            ('            db.SaveTrn("sp_XX990100_SAVE", ps.ToArray());\n        }\n'
             '        List<DbParameter> ps = new List<DbParameter> { new DbParameter("@A", 1) };\n        void X()\n'
             '        {', '', 'match'),
            ('            db.SaveTrn("sp_XX990100_SAVE", ps.ToArray());',
             '        List<DbParameter> ps = new List<DbParameter> { new DbParameter("@A", 1) };\n'
             '        void Init() { ps.Clear(); ps.Add(new DbParameter("@EXTRA", 2)); }\n', 'check'),
        ]
        for body, fields, want in cases:
            rows, _ = self.diff(screen(body, fields), sp_file=proc(sp, one))
            self.assertEqual(rows['2, 3'], want, body)

    def test_review4_parameter_paths(self):
        sp, one = 'SELECT 1 AS ONE', '@A INT'
        rows, _ = self.diff(screen('            var p = new DbParameter("@A", 1);\n'
                                   '            if (flag) p = new DbParameter("@B", 2);\n'
                                   '            db.SaveTrn("sp_XX990100_SAVE", p);'), sp_file=proc(sp, one))
        self.assertEqual(rows['2, 3'], 'check')
        rows, _ = self.diff(screen('            var ps = new List<DbParameter>();\n            var p = new DbParameter("@A", 1);\n'
                                   '            ps.Add(p);\n            if (flag) p = new DbParameter("@A", 2); '
                                   'else p.Value = null;\n            db.SaveTrn("sp_XX990100_SAVE", ps.ToArray());'),
                            sp_file=proc(sp, one))
        self.assertEqual(rows['2, 3'], 'check')

    def test_review4_sql_side(self):
        sp = XML_SP.replace("GBN = 'NEW'", "GBN <> 'NEW'")
        rows, _ = self.diff(screen(CALL.replace('TableToXml(dt)', 'TableToXml(dt, DataRowState.Added)')), sp)
        self.assertEqual(rows['6'], 'check')

    def test_review4_cli_surrogate(self):
        path = self.write('XX990100.cs', screen('            db.ExecProc("sp_XX990100_SAVE", new DbParameter("@\\uD800", 1));'))
        r = subprocess.run([sys.executable, '-B', str(ROOT / 'skills' / 'csharp' / 'scripts' / 'cs_outline.py'), path],
                           capture_output=True, timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr[-300:])

    def test_field_usage_reports_missing_paths(self):
        res = cs_outline.field_usage('XX', [str(self.dir / 'nope')])
        self.assertEqual(len(res['missing_paths']), 1)

    def test_parser_limits(self):
        o = self.code(screen('            db.ExecProc("sp_XX990100_SAVE", new DbParameter("\\u0040USERID", F<int, string>(1)));'))
        self.assertEqual([p['name'] for p in o['sp_calls'][0]['params']], ['@USERID'])
        deep = '$"{' * 400 + '}"' * 400
        try:  # deep nesting is read or refused with ValueError, never a RecursionError
            self.code(screen('            var s = %s;' % deep))
        except ValueError:
            pass

    def test_pb_commented_dataobject(self):
        text = ('global type w_x from window\nend type\nevent open;\n// dw_a.dataobject = "d_a"\n'
                '/* dw_b.dataobject = "d_b"\n*/ dw_c.dataobject = "d_c"\nend event\n')
        self.assertEqual([d['control'] for d in pb_mcp.parse_script_object(text)['dataobject_assignments']], ['dw_c'])

    def test_server_edge_requests(self):
        lines = ['{"jsonrpc":"2.0","id":1,"method":"\\ud800"}',
                 '{"jsonrpc":"2.0","id":2,"method":"tools/call","params":{"name":["x"]}}',
                 '{"jsonrpc":"2.0","id":3,"method":"tools/call","params":{"name":"sql_outline",'
                 '"arguments":{"path":null}}}',
                 '{"jsonrpc":"2.0","id":4,"method":"ping"}']
        out = subprocess.run([sys.executable, '-B', str(ROOT / 'mcp' / 'ace_mcp.py')], input='\n'.join(lines) + '\n',
                             capture_output=True, text=True, encoding='utf-8', timeout=60).stdout
        replies = {r['id']: r for r in map(json.loads, out.splitlines())}
        self.assertEqual(replies[1]['error']['code'], -32601)  # a lone surrogate echoed back does not end the server
        self.assertEqual(replies[2]['error']['code'], -32602)
        self.assertTrue(replies[3]['result']['isError'])
        self.assertEqual(replies[4]['result'], {})


if __name__ == '__main__':
    unittest.main()
