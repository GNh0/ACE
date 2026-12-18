import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ACE_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(HERE))))
CSHARP_SCRIPTS = os.path.join(ACE_ROOT, 'skills', 'csharp', 'scripts')
if CSHARP_SCRIPTS not in sys.path:
    sys.path.insert(0, CSHARP_SCRIPTS)

import check_designer as CD  # noqa: E402


def _make_designer(grids):
    """Build a minimal valid DevExpress Designer.cs snippet.
    grids: list of (suffix, with_count) tuples."""
    lines = ['private void InitializeComponent() {']
    for sfx, with_count in grids:
        g, v, c = 'grd' + sfx, 'gvw' + sfx, 'col' + sfx + '_DOCNO'
        lines += [
            '    this.%s = new DevExpress.XtraGrid.GridControl();' % g,
            '    this.%s = new DevExpress.XtraGrid.Views.Grid.GridView();' % v,
            '    this.%s = new DevExpress.XtraGrid.Columns.GridColumn();' % c,
            '    this.%s.MainView = this.%s;' % (g, v),
            '    this.%s.Columns.AddRange(new DevExpress.XtraGrid.Columns.GridColumn[] { this.%s });' % (v, c),
            '    this.%s.OptionsView.ShowFooter = true;' % v,
            '    this.%s.AppearanceCell.Options.UseFont = true;' % c,
            '    this.%s.AppearanceHeader.Options.UseFont = true;' % c,
            '    this.%s.AppearanceHeader.Options.UseTextOptions = true;' % c,
            '    this.%s.AppearanceHeader.TextOptions.HAlignment = DevExpress.Utils.HorzAlignment.Center;' % c,
            '    this.%s.AppearanceHeader.TextOptions.VAlignment = DevExpress.Utils.VertAlignment.Center;' % c,
            '    this.%s.FieldName = "DOCNO";' % c,
            '    this.%s.OptionsColumn.AllowEdit = false;' % c,
            '    this.%s.OptionsColumn.ReadOnly = true;' % c,
            '    this.%s.Visible = true;' % c,
            '    this.%s.VisibleIndex = 0;' % c,
        ]
        if with_count:
            lines.append(
                '    this.%s.Summary.AddRange(new DevExpress.XtraGrid.GridSummaryItem[] {'
                ' new DevExpress.XtraGrid.GridColumnSummaryItem('
                'DevExpress.Data.SummaryItemType.Count, "DOCNO", "{0:#,##0}건")});' % c
            )
    lines.append('}')
    return '\n'.join(lines) + '\n'


class TestSkillsBChecks(unittest.TestCase):
    def test_check_designer_count_footer_compares_same_role_only(self):
        # Sibling has grdList (with Count) and grdSum (without Count)
        sib = CD.Designer(_make_designer([('List', True), ('Sum', False)]))

        for grids, expected in (([('Sum', False)], True),       # sibling lacks Count
                                ([('Stat', False)], True),      # no sibling role
                                ([('List', False)], False),     # sibling requires Count
                                ([('List', True), ('Sum', False)], True)):
            with self.subTest(grids=grids):
                roles = {'List', 'Sum'} if len(grids) == 2 else {'List', 'Sum', 'Stat'}
                result = CD.check_designer(_make_designer(grids), None, [sib], {}, roles)
                _, ok = CD.report(result)
                self.assertEqual(bool(ok), expected, result)
                if not expected:
                    self.assertTrue(any(st == CD.FAIL and 'Count' in name for st, name, _, _ in result), result)

    def test_csharp_grid_doc_has_no_missing_sibling_count_exception(self):
        grid_md = os.path.join(ACE_ROOT, 'skills', 'csharp', 'references', 'grid.md')
        with open(grid_md, encoding='utf-8') as f:
            text = f.read()
        self.assertNotIn('or when there is no same-role sibling', text)
        self.assertIn('same-role sibling grid has one', text)

    def test_dbhub_undecided_protection_question_in_one_place_only(self):
        skill_md = os.path.join(ACE_ROOT, 'skills', 'dbhub', 'SKILL.md')
        details_md = os.path.join(ACE_ROOT, 'skills', 'dbhub', 'references', 'details.md')
        with open(skill_md, encoding='utf-8') as f:
            skill_text = f.read()
        with open(details_md, encoding='utf-8') as f:
            details_text = f.read()
        # Step 4 after add/install must not ask the protection question a second time
        self.assertNotIn('If live/protection status was not decided during registration', skill_text)
        # Single pre-add question remains in details.md (referenced from Register DB row)
        self.assertIn('Its role: **live** (protect it', details_text)


if __name__ == '__main__':
    unittest.main()
