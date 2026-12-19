from pathlib import Path
import sys
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'skills/sql/scripts'))
import check_sql as ck
import make_rollback_test as rollback
import make_compare_test as compare

N_LITERAL = "N'…' 리터럴 없음"
CONCAT = 'CONCAT( 없음(문자열은 +로 잇는다)'
DBO = '테이블(FROM/JOIN·쓰기 대상)에 DBO. 스키마 없음'
MASTER = '마스터 테이블은 LEFT OUTER JOIN'
TABLE_VARIABLE = '조회 SP에 변수테이블 없음'


def hits(raw, item, status=ck.FAIL, original=None):
    return [line for st, name, lines, _ in ck.run_checks(raw, original=original)[0]
            if st == status and name == item for line in lines]


class CheckSqlTests(unittest.TestCase):
    def test_sp_executesql_exempts_only_statement_and_params(self):
        sql = ("EXEC @RET = SYS.[SP_EXECUTESQL]\n"
               "     @STMT = N'SELECT @ITEM'\n"
               "   , @PARAMS = N'@ITEM NVARCHAR(30)'\n"
               "   , @ITEM = N'VALUE';\n"
               "EXEC SP_EXECUTESQL N'SELECT @ITEM', N'@ITEM NVARCHAR(30)', N'DATA';\n"
               "EXEC SP_EXECUTESQL N'SELECT 1'; SELECT N'OTHER';\n"
               "-- EXEC SP_EXECUTESQL N'COMMENT'")
        self.assertEqual(hits(sql, N_LITERAL), [4, 5, 6])
        self.assertFalse(hits("EXEC SP_EXECUTESQL\n     N'SELECT 1'\n   , N'@ITEM INT';", N_LITERAL))
        self.assertEqual(hits("EXEC SP_FIXTURE @STMT = N'A';", N_LITERAL), [1])
        self.assertEqual(hits("EXEC SP_EXECUTESQL @STMT=N'SELECT @N', @N=N'A';", N_LITERAL), [1])
        sql = ("EXEC SP_EXECUTESQL @STMT = CASE WHEN @X = 1 THEN N'SELECT 1' ELSE N'SELECT 2' END,\n"
               "     @PARAMS = N'@X INT', @X = N'OTHER';\nSELECT N'OUTSIDE';")
        self.assertEqual(hits(sql, N_LITERAL), [2, 3])

    def test_concat_builtin_only_and_per_call(self):
        sql = ("SELECT DBO.CONCAT('A', 'B');\n"
               "SELECT [DBO].[CONCAT]('A', 'B');\n"
               "SELECT CONCAT('A', 'B');\n"
               "SELECT CONCAT('A', @MAYBE_NULL);\n"
               "SELECT CONCAT('A', 123);\n"
               "SELECT CONCAT_WS('-', 'A', 'B');\n"
               "SELECT CONCAT('A', CONCAT('B', 'C'));\n"
               "SELECT 'CONCAT(A,B)'; -- CONCAT(A,B)\n"
               "SELECT CONCAT(A.DOCNUM, '-', A.LINECD);\n"
               "SELECT CONCAT(ISNULL(A.DOCNUM, ''), '-', ISNULL(A.LINECD, ''));")
        self.assertEqual(hits(sql, CONCAT), [3, 4, 5, 7, 9, 10])
        self.assertEqual(hits(sql, CONCAT, ck.CHECK), [6])

    def test_table_targets_and_table_valued_function_exception(self):
        sql = ("INSERT DBO.T (X) VALUES (1);\n"
               "INSERT INTO [DBO].[T] (X) VALUES (1);\n"
               "UPDATE TOP (2) [DBO].[T] SET X = 1;\n"
               "SELECT X FROM [DBO].[T];\n"
               "SELECT X FROM DBO.F_FIXTURE(@X);\n"
               "SELECT X FROM [DBO].[F_FIXTURE](@X);\n"
               "UPDATE TOP 10 DBO.T SET X = 1;")
        self.assertEqual(hits(sql, DBO), [1, 2, 3, 4, 7])
        self.assertIn(('T', 7), ck.write_targets(sql, ck.mask(sql)))

    def test_master_table_names_normalized_for_bare_and_explicit_inner_join(self):
        masters = ck.master_pattern({'master_tables': ['[MS030T]', 'dbo.MS040T']})
        sql = ('SELECT A.X\nFROM FIXTURE_T A\nJOIN MS030T B\nON A.X = B.X\n'
               'INNER JOIN [DBO].[MS040T] C\nON A.X = C.X\n'
               'INNER JOIN [ms030t] D\nON A.X = D.X\n'
               'LEFT OUTER JOIN MS030T E\nON A.X = E.X\n'
               'INNER JOIN MS030T (NOLOCK)\nON A.X = MS030T.X;')
        with patch.object(ck, 'MASTER', masters):
            self.assertEqual(hits(sql, MASTER), [3, 5, 7, 11])

    def test_only_select_procedures_have_table_variable_rule(self):
        sql = 'DECLARE @TMP TABLE (X INT);\nSELECT X FROM OPENXML(@HANDLE, \'/ROW\');'
        self.assertEqual(hits('CREATE OR ALTER PROC [DBO].[SP_FIXTURE_SELECT]\nAS\n' + sql, TABLE_VARIABLE), [3])
        for prefix in ('', 'CREATE FUNCTION F_FIXTURE() RETURNS TABLE AS RETURN\n',
                       'ALTER PROCEDURE SP_FIXTURE_SAVE\nAS\n'):
            self.assertFalse(hits(prefix + sql, TABLE_VARIABLE))

    def test_line_index_preserves_offsets_when_uppercase_expands(self):
        sql = ("SELECT " + 'ß' * 30 + ";\nSELECT CONCAT('a', N'한글')\n"
               "FROM DBO.T\nJOIN MS030T B\nON 1 = 1;\nRAISERROR ('new',16,1);")
        self.assertEqual(ck.string_findings(sql, ck.mask(sql)), ([2], [], [2], {2}, []))
        self.assertEqual(ck.unchanged_lines(sql, None), {})
        with patch.object(ck, 'MASTER', 'MS030T'):
            self.assertEqual(hits(sql, DBO), [3])
            self.assertEqual(hits(sql, MASTER), [4])
            self.assertEqual(hits(sql, N_LITERAL), [2])
            self.assertEqual(hits(sql, '요청에 없는 검증일 수 있음', ck.CHECK,
                                  original=sql.replace('new', 'old')), [6])

    def test_diff_distinguishes_literal_changes_and_repeated_lines(self):
        original = "SELECT N'OLD';\nSELECT 'MARK';\nSELECT 2;\n"
        changed = "SELECT N'NEW';\nSELECT 'MARK';\nSELECT 2;\n"
        repeated = original + "SELECT N'OLD';\n"
        self.assertEqual(hits(changed, N_LITERAL, original=original), [1])
        self.assertEqual(hits(repeated, N_LITERAL, original=original), [4])
        self.assertEqual(hits(repeated, N_LITERAL + ck.PRE_EXISTING, ck.CHECK, original), [1])
        before_case = 'SELECT CASE WHEN 1 = 1 THEN 2\n            ELSE 3\n       END;'
        after_case = 'SELECT CASE WHEN 1 = 1 THEN 2\n       END;'
        self.assertEqual(hits(after_case, 'CASE에는 ELSE', original=before_case), [1])

    def test_diff_ignores_whitespace_outside_literals(self):
        old = "SELECT X\nWHERE X IS NULL\nAND Y = 'T W O';"
        new = "  SELECT  X\n    WHERE X  IS NULL\n    AND Y='TWO';"
        self.assertEqual(ck.unchanged_lines(new, old), {1: {1}, 2: {2}})
        self.assertEqual(hits(new, "IS NULL / IS NOT NULL 대신 ISNULL(X, '') = '' / <> ''" + ck.PRE_EXISTING,
                              ck.CHECK, old), [2])
        self.assertNotIn(2, ck.unchanged_lines("SELECT 'A\nBC\nD'", "SELECT 'A\nB C\nD'"))

    def test_layout_normalization_does_not_hide_semantic_tokens(self):
        for old, new in [
                ('SELECT A, B;', 'SELECT A + B;'),
                ('SELECT X\nFROM DBO.F_FIXTURE(@X);', 'SELECT X\nFROM F_FIXTURE(@X);'),
                ('SELECT X\nFROM PROD_ERP.DBO.FIXTURE_T;', 'SELECT X\nFROM PROD_ERP.FIXTURE_T;'),
                ("WHERE X IS NULL AND Y = 'A';", "WHERE X IS NULL AND Y = 'a';")]:
            with self.subTest(old=old, new=new):
                self.assertNotIn(len(new.splitlines()), ck.unchanged_lines(new, old))

    def test_rollback_draft_and_parse_error_are_in_english(self):
        definition = ("CREATE PROCEDURE SP_FIXTURE_SAVE\n @WORKTYPE VARCHAR(10), @KEY INT\nAS\n"
                      "UPDATE TOP 10 FIXTURE_T SET X = @KEY;")
        draft = rollback.build(rollback.parse(definition), 'fixture.sql')
        self.assertIn('ACE SAVE rollback test draft: SP_FIXTURE_SAVE', draft)
        self.assertIn('-- TODO: Value', draft)
        self.assertIn('-- TODO: Key filter for FIXTURE_T', draft)
        self.assertNotRegex(draft, '[가-힣]')
        with self.assertRaisesRegex(ValueError, 'CREATE/ALTER PROCEDURE was not found'):
            rollback.parse('SELECT 1;')

    def test_rollback_draft_stops_when_the_procedure_ends_the_transaction(self):
        definition = ("CREATE PROCEDURE SP_FIXTURE_SAVE\n @WORKTYPE VARCHAR(10), @KEY INT\nAS\n"
                      "IF @WORKTYPE = 'NEW' INSERT INTO FIXTURE_T (X) VALUES (@KEY);\n"
                      "IF @WORKTYPE = 'EDIT' UPDATE FIXTURE_T SET X = @KEY WHERE X = 1;")
        draft = rollback.build(rollback.parse(definition), 'fixture.sql')
        exec_lines = [i for i, line in enumerate(draft.splitlines()) if line.strip().startswith('EXEC ')]
        self.assertEqual(len(exec_lines), 2)
        lines = draft.splitlines()
        for i in exec_lines:
            following = '\n'.join(lines[i:i + 6])
            self.assertIn('IF @@TRANCOUNT <= @TRANCOUNT', following)

    def test_compare_batch_checks_lost_transactions_and_labels_non_matches(self):
        spec = {'setup': 'DECLARE @A INT = 1;', 'cases': [{'name': 'T1', 'sql': 'EXEC @PROC @A = @A;'}]}
        batch = compare.build('dbo.SP_FIXTURE_SAVE', 'CREATE PROCEDURE dbo.SP_FIXTURE_SAVE @A INT AS SELECT @A;', spec)
        self.assertIn("IF @@TRANCOUNT = 0 RAISERROR('LOST TRAN", batch)
        for label in ("'MISSING'", "'NO SNAPSHOT'", "'SAME ERROR'", 'LEFT JOIN @V_R N'):
            self.assertIn(label, batch)


if __name__ == '__main__':
    unittest.main()
