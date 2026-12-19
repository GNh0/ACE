"""ACE 7.0.1 Designer checker: phantom members by name search, layout kept as [확인], code-behind multiset diff."""
import importlib
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / 'skills' / 'csharp' / 'scripts'
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))


def load_checker_with_example_profile():
    tmp = tempfile.TemporaryDirectory(prefix='ace_designer_test_profile_')
    shutil.copy(ROOT / 'skills' / 'erp' / 'data' / 'designer.example.json', Path(tmp.name) / 'designer.json')
    prev = os.environ.get('ACE_PROFILE_DIR')
    os.environ['ACE_PROFILE_DIR'] = tmp.name
    try:
        import check_designer
        importlib.reload(check_designer)
    finally:
        if prev is None:
            os.environ.pop('ACE_PROFILE_DIR', None)
        else:
            os.environ['ACE_PROFILE_DIR'] = prev
    return check_designer, tmp


SIBLING_DESIGNER = """\
namespace ExampleApp.Forms
{
    partial class XF900200
    {
        private void InitializeComponent()
        {
            this.pnlTop = new DevExpress.XtraEditors.PanelControl();
            this.lblCode = new ExampleLib.uxLabel();
            this.txtCode = new ExampleLib.uxTextEdit();
            this.grdList = new ExampleLib.uxGridControl();
            this.gvwList = new ExampleLib.uxGridView();
            this.colList_ITEMCD = new DevExpress.XtraGrid.Columns.GridColumn();

            this.pnlTop.Controls.Add(this.lblCode);
            this.pnlTop.Controls.Add(this.txtCode);
            this.pnlTop.Dock = System.Windows.Forms.DockStyle.Top;
            this.pnlTop.Location = new System.Drawing.Point(0, 0);
            this.pnlTop.Name = "pnlTop";
            this.pnlTop.Size = new System.Drawing.Size(800, 60);

            this.lblCode.Appearance.TextOptions.HAlignment = DevExpress.Utils.HorzAlignment.Far;
            this.lblCode.Appearance.TextOptions.VAlignment = DevExpress.Utils.VertAlignment.Center;
            this.lblCode.AutoSizeMode = DevExpress.XtraEditors.LabelAutoSizeMode.None;
            this.lblCode.Location = new System.Drawing.Point(12, 16);
            this.lblCode.Name = "lblCode";
            this.lblCode.Size = new System.Drawing.Size(100, 25);
            this.lblCode.Text = "코드";

            this.txtCode.Location = new System.Drawing.Point(118, 16);
            this.txtCode.Name = "txtCode";
            this.txtCode.Properties.ReadOnly = false;
            this.txtCode.Size = new System.Drawing.Size(150, 25);
            this.txtCode.TabIndex = 1;

            this.grdList.Dock = System.Windows.Forms.DockStyle.Fill;
            this.grdList.Location = new System.Drawing.Point(0, 60);
            this.grdList.MainView = this.gvwList;
            this.grdList.Name = "grdList";
            this.grdList.Size = new System.Drawing.Size(800, 400);

            this.gvwList.Columns.AddRange(new DevExpress.XtraGrid.Columns.GridColumn[] {
            this.colList_ITEMCD});
            this.gvwList.GridControl = this.grdList;
            this.gvwList.Name = "gvwList";
            this.gvwList.OptionsView.ColumnAutoWidth = false;
            this.gvwList.OptionsView.ShowFooter = true;
            this.gvwList.OptionsView.ShowGroupPanel = false;

            this.colList_ITEMCD.AppearanceCell.Options.UseFont = true;
            this.colList_ITEMCD.AppearanceHeader.Options.UseFont = true;
            this.colList_ITEMCD.AppearanceHeader.Options.UseTextOptions = true;
            this.colList_ITEMCD.AppearanceHeader.TextOptions.HAlignment = DevExpress.Utils.HorzAlignment.Center;
            this.colList_ITEMCD.AppearanceHeader.TextOptions.VAlignment = DevExpress.Utils.VertAlignment.Center;
            this.colList_ITEMCD.Caption = "품목코드";
            this.colList_ITEMCD.FieldName = "ITEMCD";
            this.colList_ITEMCD.Name = "colList_ITEMCD";
            this.colList_ITEMCD.OptionsColumn.AllowEdit = false;
            this.colList_ITEMCD.OptionsColumn.ReadOnly = true;
            this.colList_ITEMCD.Visible = true;
            this.colList_ITEMCD.VisibleIndex = 0;

            this.Controls.Add(this.grdList);
            this.Controls.Add(this.pnlTop);
        }
    }
}
"""

LAYOUT_ORIG = """\
namespace ExampleApp.Forms
{
    partial class XF900100
    {
        private void InitializeComponent()
        {
            this.pnlTop = new DevExpress.XtraEditors.PanelControl();
            this.grpDetail = new DevExpress.XtraEditors.GroupControl();
            this.lblQR = new ExampleLib.uxLabel();
            this.txtQR = new ExampleLib.uxTextEdit();
            this.lblItem = new ExampleLib.uxLabel();
            this.txtItem = new ExampleLib.uxTextEdit();
            this.txtRemark = new ExampleLib.uxTextEdit();
            this.grdList = new ExampleLib.uxGridControl();
            this.gvwList = new ExampleLib.uxGridView();
            this.colList_ITEMCD = new DevExpress.XtraGrid.Columns.GridColumn();

            this.pnlTop.Controls.Add(this.grpDetail);
            this.pnlTop.Controls.Add(this.txtRemark);
            this.pnlTop.Dock = System.Windows.Forms.DockStyle.Top;
            this.pnlTop.Location = new System.Drawing.Point(0, 0);
            this.pnlTop.Name = "pnlTop";
            this.pnlTop.Size = new System.Drawing.Size(960, 120);

            this.grpDetail.Controls.Add(this.lblQR);
            this.grpDetail.Controls.Add(this.txtQR);
            this.grpDetail.Controls.Add(this.lblItem);
            this.grpDetail.Controls.Add(this.txtItem);
            this.grpDetail.Location = new System.Drawing.Point(10, 10);
            this.grpDetail.Name = "grpDetail";
            this.grpDetail.Size = new System.Drawing.Size(600, 100);
            this.grpDetail.Text = "상세정보";

            this.lblQR.Appearance.TextOptions.HAlignment = DevExpress.Utils.HorzAlignment.Far;
            this.lblQR.Appearance.TextOptions.VAlignment = DevExpress.Utils.VertAlignment.Center;
            this.lblQR.AutoSizeMode = DevExpress.XtraEditors.LabelAutoSizeMode.None;
            this.lblQR.Location = new System.Drawing.Point(12, 28);
            this.lblQR.Name = "lblQR";
            this.lblQR.Size = new System.Drawing.Size(100, 25);
            this.lblQR.Text = "QR코드";

            this.txtQR.Location = new System.Drawing.Point(118, 28);
            this.txtQR.Name = "txtQR";
            this.txtQR.Size = new System.Drawing.Size(220, 25);
            this.txtQR.TabIndex = 1;

            this.lblItem.Appearance.TextOptions.HAlignment = DevExpress.Utils.HorzAlignment.Far;
            this.lblItem.Appearance.TextOptions.VAlignment = DevExpress.Utils.VertAlignment.Center;
            this.lblItem.AutoSizeMode = DevExpress.XtraEditors.LabelAutoSizeMode.None;
            this.lblItem.Location = new System.Drawing.Point(344, 28);
            this.lblItem.Name = "lblItem";
            this.lblItem.Size = new System.Drawing.Size(100, 25);
            this.lblItem.Text = "품목";

            this.txtItem.Location = new System.Drawing.Point(450, 28);
            this.txtItem.Name = "txtItem";
            this.txtItem.Size = new System.Drawing.Size(140, 25);
            this.txtItem.TabIndex = 2;

            this.txtRemark.Location = new System.Drawing.Point(640, 28);
            this.txtRemark.Name = "txtRemark";
            this.txtRemark.Size = new System.Drawing.Size(150, 25);
            this.txtRemark.TabIndex = 3;

            this.grdList.Dock = System.Windows.Forms.DockStyle.Fill;
            this.grdList.Location = new System.Drawing.Point(0, 120);
            this.grdList.MainView = this.gvwList;
            this.grdList.Name = "grdList";
            this.grdList.Size = new System.Drawing.Size(960, 400);

            this.gvwList.Columns.AddRange(new DevExpress.XtraGrid.Columns.GridColumn[] {
            this.colList_ITEMCD});
            this.gvwList.GridControl = this.grdList;
            this.gvwList.Name = "gvwList";
            this.gvwList.OptionsView.ColumnAutoWidth = false;
            this.gvwList.OptionsView.ShowFooter = true;
            this.gvwList.OptionsView.ShowGroupPanel = false;

            this.colList_ITEMCD.AppearanceCell.Options.UseFont = true;
            this.colList_ITEMCD.AppearanceHeader.Options.UseFont = true;
            this.colList_ITEMCD.AppearanceHeader.Options.UseTextOptions = true;
            this.colList_ITEMCD.AppearanceHeader.TextOptions.HAlignment = DevExpress.Utils.HorzAlignment.Center;
            this.colList_ITEMCD.AppearanceHeader.TextOptions.VAlignment = DevExpress.Utils.VertAlignment.Center;
            this.colList_ITEMCD.Caption = "품목코드";
            this.colList_ITEMCD.FieldName = "ITEMCD";
            this.colList_ITEMCD.Name = "colList_ITEMCD";
            this.colList_ITEMCD.OptionsColumn.AllowEdit = false;
            this.colList_ITEMCD.OptionsColumn.ReadOnly = true;
            this.colList_ITEMCD.Visible = true;
            this.colList_ITEMCD.VisibleIndex = 0;
            this.colList_ITEMCD.Width = 120;

            this.Controls.Add(this.grdList);
            this.Controls.Add(this.pnlTop);
        }
    }
}
"""


class Designer701Tests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.ck, cls._prof = load_checker_with_example_profile()

    @classmethod
    def tearDownClass(cls):
        cls._prof.cleanup()


    def _run_designer(self, current, original=None, siblings=(), project_files=None):
        with tempfile.TemporaryDirectory() as d:
            base = Path(d)
            target = base / 'XF900100.Designer.cs'
            target.write_text(current, encoding='utf-8')
            orig_path = None
            if original is not None:
                orig_path = base / 'XF900100.orig.txt'
                orig_path.write_text(original, encoding='utf-8')
            sib_paths = []
            for idx, text in enumerate(siblings):
                sp = base / ('Sib%d.Designer.cs' % idx)
                sp.write_text(text, encoding='utf-8')
                sib_paths.append(str(sp))
            proj_root = None
            if project_files:
                proj_root = str(base / 'sln')
                (base / 'sln').mkdir()
                (base / 'sln' / 'Example.sln').write_text('', encoding='utf-8')
                for name, text in project_files.items():
                    p = base / 'sln' / name
                    p.parent.mkdir(parents=True, exist_ok=True)
                    p.write_text(text, encoding='utf-8')
            self.ck._PROJECTS.clear()
            rows, _ = self.ck.run(str(target), original=str(orig_path) if orig_path else None, project=proj_root,
                                  siblings=sib_paths)
            return rows

    def _find(self, rows, needle):
        matches = [r for r in rows if needle in r[1]]
        self.assertTrue(matches, 'item %r not found in %r' % (needle, [r[1] for r in rows]))
        return matches[0]

    def test_rule_messages_use_current_reference_and_no_survey_counts(self):
        rows = self._run_designer(SIBLING_DESIGNER.replace('FieldName = "ITEMCD"', 'FieldName = "QTY"'))
        self.assertEqual(self._find(rows, 'Control name prefix')[1], 'Control name prefix (controls.md)')
        self.assertEqual(self._find(rows, 'Required property lines')[1], 'Required property lines (controls.md)')
        status, _, lines, note = self._find(rows, 'No Sum summary')
        self.assertEqual(status, self.ck.CHECK)
        self.assertTrue(lines)
        self.assertEqual(note, 'colList_ITEMCD. Check the same-role sibling.')

    def test_phantom_members_fail_only_when_absent_from_the_solution_and_the_original(self):
        mutated = (LAYOUT_ORIG
                   .replace('this.txtItem.TabIndex = 2;',
                            'this.txtItem._isPecentType = false;\n            this.txtItem.TabIndex = 2;')
                   .replace('this.gvwList.OptionsView.ShowFooter = true;',
                            'this.gvwList.OptionsPrint.HideGroupHeaderOnExport = DevExpress.Utils.DefaultBoolean.False;\n'
                            '            this.gvwList.OptionsView.ShowFooter = true;'))
        rows = self._run_designer(mutated, original=LAYOUT_ORIG, siblings=(SIBLING_DESIGNER,),
                                  project_files={'Forms/XF900200.Designer.cs': SIBLING_DESIGNER})
        st, _name, lines, note = self._find(rows, 'phantom members')
        self.assertEqual(st, self.ck.FAIL)
        self.assertEqual(len(lines), 2)
        self.assertIn('txtItem._isPecentType', note)
        self.assertIn('gvwList.OptionsPrint.HideGroupHeaderOnExport', note)
        # no solution to search (rvb-docs: a failed read is not "absent"): listed, never a failure
        sib_only = self._run_designer(mutated, original=LAYOUT_ORIG, siblings=(SIBLING_DESIGNER,))
        self.assertEqual(self._find(sib_only, 'phantom members')[0], self.ck.PASS)
        st_c, _name, lines_c, note_c = self._find(sib_only, 'Unverified members')
        self.assertEqual(st_c, self.ck.CHECK)
        self.assertEqual(len(lines_c), 2)
        self.assertIn('txtItem._isPecentType', note_c)

    def test_member_found_anywhere_in_the_solution_or_the_original_passes(self):
        ctrl_src = 'namespace ExampleLib { public class uxTextEdit { public virtual bool MyControlProp { get; set; } } }\n'
        other = 'namespace ExampleApp { class Helper { void Run() { var x = "Properties.MaxLength"; } } }\n'
        edited = LAYOUT_ORIG.replace(
            'this.txtQR.TabIndex = 1;',
            'this.txtQR.Properties.MaxLength = 50;\n            this.txtQR.MyControlProp = true;\n'
            '            this.txtQR.TabIndex = 1;')
        rows = self._run_designer(edited, original=LAYOUT_ORIG, siblings=(SIBLING_DESIGNER,),
                                  project_files={'Forms/XF900200.Designer.cs': SIBLING_DESIGNER,
                                                 'Controls/AnyName.cs': ctrl_src, 'Util/Helper.cs': other})
        self.assertEqual(self._find(rows, 'phantom members')[0], self.ck.PASS)
        self.assertFalse([r for r in rows if 'Unverified members' in r[1]])
        legacy = LAYOUT_ORIG.replace('this.txtItem.TabIndex = 2;',
                                     'this.txtItem._legacyFlag = true;\n            this.txtItem.TabIndex = 2;')
        rows = self._run_designer(legacy, original=legacy, project_files={'Forms/XF900200.Designer.cs': SIBLING_DESIGNER})
        self.assertEqual(self._find(rows, 'phantom members')[0], self.ck.PASS)
        # DevExpress types outside the profile prefix are not judged
        plain = LAYOUT_ORIG.replace('this.Controls.Add(this.pnlTop);',
                                    'this.pnlTop.CustomPanelProp = 1;\n            this.Controls.Add(this.pnlTop);')
        rows = self._run_designer(plain, original=LAYOUT_ORIG, project_files={'Forms/X.Designer.cs': SIBLING_DESIGNER})
        self.assertEqual(self._find(rows, 'phantom members')[0], self.ck.PASS)

    def test_unreadable_solution_file_downgrades_to_check(self):
        edited = LAYOUT_ORIG.replace('this.txtQR.TabIndex = 1;',
                                     'this.txtQR.LocalSetting = true;\n            this.txtQR.TabIndex = 1;')
        real_read_text = self.ck.read_text

        def deny(path):
            if os.path.basename(path).lower() == 'uxtextedit.cs':
                raise PermissionError(13, 'Access is denied', path)
            return real_read_text(path)
        with patch.object(self.ck, 'read_text', side_effect=deny):
            rows = self._run_designer(edited, original=LAYOUT_ORIG, project_files={
                'Forms/XF900200.Designer.cs': SIBLING_DESIGNER,
                'Controls/uxTextEdit.cs': 'class uxTextEdit { public bool LocalSetting { get; set; } }'})
        self.assertEqual(self._find(rows, 'phantom members')[0], self.ck.PASS)
        self.assertEqual(self._find(rows, 'Unverified members')[0], self.ck.CHECK)

    def test_find_project_handles_permission_error(self):
        with tempfile.TemporaryDirectory() as d:
            sub = Path(d) / 'a' / 'b'
            sub.mkdir(parents=True)
            target = sub / 'XF900100.Designer.cs'
            target.write_text(LAYOUT_ORIG, encoding='utf-8')
            parent_dir = os.path.normcase(str(Path(d) / 'a'))
            real_listdir = os.listdir

            def deny_parent(path):
                if os.path.normcase(os.path.abspath(path)) == parent_dir:
                    raise PermissionError(13, 'Access is denied', path)
                return real_listdir(path)
            (Path(d) / 'Example.sln').write_text('', encoding='utf-8')
            with patch.object(os, 'listdir', side_effect=deny_parent):
                self.assertEqual(os.path.normcase(self.ck.find_project(str(target))), os.path.normcase(d))

    def test_solution_is_scanned_once_per_run(self):
        with tempfile.TemporaryDirectory() as d:
            base = Path(d)
            (base / 'Example.sln').write_text('', encoding='utf-8')
            file_a, file_b = base / 'XF900100.Designer.cs', base / 'XF900200.Designer.cs'
            file_a.write_text(LAYOUT_ORIG.replace('this.txtItem.TabIndex = 2;', 'this.txtItem.OnlyInA = 1;'),
                              encoding='utf-8')
            file_b.write_text(SIBLING_DESIGNER, encoding='utf-8')
            self.ck._PROJECTS.clear()
            with patch.object(os, 'walk', wraps=os.walk) as walk_spy:
                words_a = self.ck.project_info(str(base), str(file_a))[2]
                words_b = self.ck.project_info(str(base), str(file_b))[2]
            self.assertEqual(walk_spy.call_count, 1)
            self.assertNotIn('OnlyInA', words_a)
            self.assertIn('OnlyInA', words_b)

    def test_existing_layout_changes_are_listed_never_failed(self):
        # false-block regression: a size, parent or side the user asked for by picture or position was blocked
        moved = LAYOUT_ORIG.replace('            this.pnlTop.Controls.Add(this.txtRemark);\n', '').replace(
            '            this.grpDetail.Controls.Add(this.txtItem);\n',
            '            this.grpDetail.Controls.Add(this.txtItem);\n            this.grpDetail.Controls.Add(this.txtRemark);\n')
        st, _name, lines, note = self._find(self._run_designer(moved, original=LAYOUT_ORIG), 'another parent')
        self.assertEqual(st, self.ck.CHECK)
        self.assertIn('txtRemark(pnlTop→grpDetail)', note)
        resized = LAYOUT_ORIG.replace('this.txtQR.Size = new System.Drawing.Size(220, 25);',
                                      'this.txtQR.Size = new System.Drawing.Size(148, 25);')
        rows = self._run_designer(resized, original=LAYOUT_ORIG)
        st, _name, _lines, note = self._find(rows, 'size changed')
        self.assertEqual(st, self.ck.CHECK)
        self.assertIn('txtQR 220x25→148x25', note)
        self.assertTrue(self.ck.report(rows)[1])
        crossed = LAYOUT_ORIG.replace('this.txtRemark.Location = new System.Drawing.Point(640, 28);',
                                      'this.txtRemark.Location = new System.Drawing.Point(20, 28);')
        rows = self._run_designer(crossed, original=LAYOUT_ORIG)
        self.assertFalse([r for r in rows if r[0] == self.ck.FAIL and 'group' in r[1]])

    def test_cs_multiset_catches_duplicated_banned_call_and_allows_existing_or_moved(self):
        orig = 'void SaveA()\n{\n    gvwList.PostEditor();\n}\nvoid SaveB()\n{\n    DoWork();\n}\n'
        self.assertEqual(self._find(self.ck.check_cs(orig, orig), 'PostEditor')[0], self.ck.PASS)
        dup_after = orig.replace('    DoWork();\n', '    DoWork();\n    gvwList.PostEditor();\n')
        st, _name, lines, _note = self._find(self.ck.check_cs(dup_after, orig), 'PostEditor')
        self.assertEqual((st, lines), (self.ck.FAIL, [8]))
        moved = 'void SaveA()\n{\n}\nvoid SaveB()\n{\n    gvwList.PostEditor();\n    DoWork();\n}\n'
        self.assertEqual(self._find(self.ck.check_cs(moved, orig), 'PostEditor')[0], self.ck.PASS)

    def test_braces_are_not_checked_and_cli_help(self):
        self.assertFalse(hasattr(self.ck, 'no_brace'))
        rows = self.ck.check_cs('void Run(bool ok)\n{\n    if (ok)\n        return;\n}\n', None)
        self.assertTrue(all(r[0] != self.ck.FAIL for r in rows))
        p = subprocess.run([sys.executable, '-B', str(SCRIPTS / 'check_designer.py'), '--help'],
                           capture_output=True, text=True, encoding='utf-8', check=False)
        self.assertEqual(p.returncode, 0)
        for flag in ('--original', '--sibling'):
            self.assertIn(flag, p.stdout)

    def test_cs_comply_goldens_pass_check_designer(self):
        scn = ROOT / 'comply' / 'scenarios'
        cases = [('cs-phantom-property', 'XF510100', ['XF510200']), ('cs-qr-width-kept', 'XF520100', []),
                 ('cs-beside-group', 'XF530100', []), ('cs-stats-no-count', 'XF540100', ['XF540200'])]
        for name, screen, sibs in cases:
            with self.subTest(golden=name):
                folder = scn / name
                rows, _ = self.ck.run(str(folder / 'golden' / (screen + '.Designer.cs')),
                                      original=str(folder / (screen + '.Designer.cs')),
                                      siblings=[str(folder / (s + '.Designer.cs')) for s in sibs])
                lines, ok = self.ck.report(rows)
                self.assertTrue(ok, '\n'.join(lines))
        folder = scn / 'cs-phantom-property'
        self.ck._PROJECTS.clear()
        bad, _ = self.ck.run(str(folder / 'XF510100.Designer.cs'), project=str(folder),
                             siblings=[str(folder / 'XF510200.Designer.cs')])
        self.assertEqual(self._find(bad, 'phantom members')[0], self.ck.FAIL)


if __name__ == '__main__':
    unittest.main()
