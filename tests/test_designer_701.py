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

    def _run_designer(self, current, original=None, siblings=(), request='', project_files=None):
        with tempfile.TemporaryDirectory() as d:
            base = Path(d)
            target = base / 'XF900100.Designer.cs'
            target.write_text(current, encoding='utf-8')
            orig_path = None
            if original is not None:
                orig_path = base / 'XF900100.orig.Designer.cs'
                orig_path.write_text(original, encoding='utf-8')
            sib_paths = []
            for idx, text in enumerate(siblings):
                sp = base / ('Sib%d.Designer.cs' % idx)
                sp.write_text(text, encoding='utf-8')
                sib_paths.append(str(sp))
            proj_root = None
            if project_files:
                proj_root = str(base)
                (base / 'Example.sln').write_text('', encoding='utf-8')
                for name, text in project_files.items():
                    p = base / name
                    p.parent.mkdir(parents=True, exist_ok=True)
                    p.write_text(text, encoding='utf-8')
            with patch.object(self.ck, 'find_project', return_value=None):
                rows, _ = self.ck.run(
                    str(target),
                    original=str(orig_path) if orig_path else None,
                    project=proj_root,
                    siblings=sib_paths,
                    request=request,
                )
            return rows

    def _find(self, rows, needle):
        matches = [r for r in rows if needle in r[1]]
        self.assertTrue(matches, 'item %r not found in %r' % (needle, [r[1] for r in rows]))
        return matches[0]

    def test_phantom_members_detected_with_member_names(self):
        mutated = (
            LAYOUT_ORIG
            .replace('this.txtItem.TabIndex = 2;', 'this.txtItem._isPecentType = false;\n            this.txtItem.TabIndex = 2;')
            .replace(
                'this.gvwList.OptionsView.ShowFooter = true;',
                'this.gvwList.OptionsPrint.HideGroupHeaderOnExport = DevExpress.Utils.DefaultBoolean.False;\n'
                '            this.gvwList.OptionsView.ShowFooter = true;',
            )
        )
        rows = self._run_designer(mutated, original=LAYOUT_ORIG, siblings=(SIBLING_DESIGNER,))
        st, _name, lines, note = self._find(rows, 'phantom members')
        self.assertEqual(st, self.ck.FAIL)
        self.assertEqual(len(lines), 2)
        self.assertIn('txtItem._isPecentType', note)
        self.assertIn('gvwList.OptionsPrint.HideGroupHeaderOnExport', note)

    def test_phantom_member_allowed_if_in_original_or_sibling_or_base_control(self):
        # Pre-existing custom property in original is not flagged; sibling property & base control props pass.
        orig_with_legacy = LAYOUT_ORIG.replace(
            'this.txtItem.TabIndex = 2;',
            'this.txtItem._legacyFlag = true;\n            this.txtItem.TabIndex = 2;',
        )
        edited = orig_with_legacy.replace(
            'this.txtQR.TabIndex = 1;',
            'this.txtQR.Properties.ReadOnly = false;\n            this.txtQR.Visible = true;\n            this.txtQR.TabIndex = 1;',
        )
        rows = self._run_designer(edited, original=orig_with_legacy, siblings=(SIBLING_DESIGNER,))
        st, _name, _lines, note = self._find(rows, 'phantom members')
        self.assertEqual(st, self.ck.PASS, note)

    def test_phantom_members_detected_via_project_siblings_and_skip_unseen_types(self):
        mutated = LAYOUT_ORIG.replace(
            'this.txtItem.TabIndex = 2;',
            'this.txtItem._isPecentType = false;\n            this.txtItem.TabIndex = 2;',
        )
        # Unseen control type in sibling (SplitterControl) must not produce false positives.
        with_unseen = mutated.replace(
            'this.txtRemark = new ExampleLib.uxTextEdit();',
            'this.txtRemark = new ExampleLib.uxTextEdit();\n            this.splitMain = new DevExpress.XtraEditors.SplitterControl();',
        ).replace(
            'this.Controls.Add(this.pnlTop);',
            'this.splitMain.CustomSplitterProp = 1;\n            this.Controls.Add(this.pnlTop);',
        )
        rows = self._run_designer(
            with_unseen,
            original=LAYOUT_ORIG,
            project_files={'Forms/XF900200.Designer.cs': SIBLING_DESIGNER},
        )
        st, _name, _lines, note = self._find(rows, 'phantom members')
        self.assertEqual(st, self.ck.FAIL)
        self.assertIn('_isPecentType', note)
        self.assertNotIn('CustomSplitterProp', note)

    def test_parent_container_change_fails_unless_requested(self):
        moved = LAYOUT_ORIG.replace(
            '            this.pnlTop.Controls.Add(this.txtRemark);\n', ''
        ).replace(
            '            this.grpDetail.Controls.Add(this.txtItem);\n',
            '            this.grpDetail.Controls.Add(this.txtItem);\n            this.grpDetail.Controls.Add(this.txtRemark);\n',
        )
        rows = self._run_designer(moved, original=LAYOUT_ORIG)
        st, _name, lines, note = self._find(rows, 'parent containers')
        self.assertEqual(st, self.ck.FAIL)
        self.assertTrue(lines)
        self.assertIn('txtRemark(pnlTop→grpDetail)', note)

        # Naming txtRemark without a keep/forbid clause exempts the move.
        rows_ok = self._run_designer(moved, original=LAYOUT_ORIG, request='txtRemark를 grpDetail 안으로 옮겨줘')
        self.assertEqual(self._find(rows_ok, 'parent containers')[0], self.ck.PASS)

        # Keep/forbid phrasing does NOT exempt the move.
        rows_keep = self._run_designer(moved, original=LAYOUT_ORIG, request='txtRemark는 grpDetail 안에 넣지 말고 옆에 둬')
        self.assertEqual(self._find(rows_keep, 'parent containers')[0], self.ck.FAIL)

    def test_reordered_across_group_boundary_add_order_and_visual_side(self):
        # 1) Controls.Add order flipped across grpDetail inside pnlTop
        flipped_add = LAYOUT_ORIG.replace(
            '            this.pnlTop.Controls.Add(this.grpDetail);\n            this.pnlTop.Controls.Add(this.txtRemark);\n',
            '            this.pnlTop.Controls.Add(this.txtRemark);\n            this.pnlTop.Controls.Add(this.grpDetail);\n',
        )
        rows = self._run_designer(flipped_add, original=LAYOUT_ORIG)
        st, _name, lines, note = self._find(rows, 'group boundaries')
        self.assertEqual(st, self.ck.FAIL)
        self.assertTrue(lines)
        self.assertIn('txtRemark', note)
        self.assertIn('grpDetail', note)

        # 2) Visual side flipped from right of grpDetail (x=640) to left of grpDetail (x=0 -> shift grpDetail right)
        orig_centered = LAYOUT_ORIG.replace(
            'this.grpDetail.Location = new System.Drawing.Point(10, 10);',
            'this.grpDetail.Location = new System.Drawing.Point(200, 10);',
        ).replace(
            'this.txtRemark.Location = new System.Drawing.Point(640, 28);',
            'this.txtRemark.Location = new System.Drawing.Point(820, 28);',
        )
        flipped_visual = orig_centered.replace(
            'this.txtRemark.Location = new System.Drawing.Point(820, 28);',
            'this.txtRemark.Location = new System.Drawing.Point(20, 28);',
        )
        rows_vis = self._run_designer(flipped_visual, original=orig_centered)
        st_vis, _name, lines_vis, note_vis = self._find(rows_vis, 'group boundaries')
        self.assertEqual(st_vis, self.ck.FAIL)
        self.assertTrue(lines_vis)
        self.assertIn('txtRemark', note_vis)

        # Exempted when request names txtRemark
        rows_ex = self._run_designer(flipped_visual, original=orig_centered, request='txtRemark를 왼쪽으로 이동해줘')
        self.assertEqual(self._find(rows_ex, 'group boundaries')[0], self.ck.PASS)

    def test_single_existing_control_size_change_fails_unless_named_in_request(self):
        shrunk_w = LAYOUT_ORIG.replace(
            'this.txtQR.Size = new System.Drawing.Size(220, 25);',
            'this.txtQR.Size = new System.Drawing.Size(148, 25);',
        )
        rows = self._run_designer(shrunk_w, original=LAYOUT_ORIG, request='조회조건에 상태 콤보 추가해')
        st, _name, lines, note = self._find(rows, 'existing control sizes')
        self.assertEqual(st, self.ck.FAIL)
        self.assertTrue(lines)
        self.assertIn('txtQR 220x25→148x25', note)

        # Height change on a single control also fails when unrequested
        changed_h = LAYOUT_ORIG.replace(
            'this.txtQR.Size = new System.Drawing.Size(220, 25);',
            'this.txtQR.Size = new System.Drawing.Size(220, 40);',
        )
        rows_h = self._run_designer(changed_h, original=LAYOUT_ORIG)
        self.assertEqual(self._find(rows_h, 'existing control sizes')[0], self.ck.FAIL)

        # GridColumn Width change without Size also fails when unrequested
        changed_col = LAYOUT_ORIG.replace('this.colList_ITEMCD.Width = 120;', 'this.colList_ITEMCD.Width = 90;')
        rows_col = self._run_designer(changed_col, original=LAYOUT_ORIG)
        self.assertEqual(self._find(rows_col, 'existing control sizes')[0], self.ck.FAIL)

        # Exempt when request names control id OR paired label caption
        for req in ('txtQR 폭을 148로 바꿔줘', 'QR코드 입력칸 폭을 148로 줄여줘'):
            with self.subTest(request=req):
                rows_ok = self._run_designer(shrunk_w, original=LAYOUT_ORIG, request=req)
                self.assertEqual(self._find(rows_ok, 'existing control sizes')[0], self.ck.PASS)

        # Keep clause ("폭은 유지하고") must NOT exempt shrinking txtQR
        rows_keep = self._run_designer(shrunk_w, original=LAYOUT_ORIG, request='QR코드 입력칸 폭은 유지하고 상태 콤보 추가해')
        self.assertEqual(self._find(rows_keep, 'existing control sizes')[0], self.ck.FAIL)

    def test_cs_multiset_catches_duplicated_banned_call_and_allows_existing_or_moved(self):
        orig = (
            'void SaveA()\n'
            '{\n'
            '    gvwList.PostEditor();\n'
            '}\n'
            'void SaveB()\n'
            '{\n'
            '    DoWork();\n'
            '}\n'
        )
        # 1) Untouched pre-existing banned call passes
        rows_same = self.ck.check_cs(orig, orig)
        self.assertEqual(self._find(rows_same, 'PostEditor')[0], self.ck.PASS)

        # 2) Duplicated banned call inserted AFTER original fails on the new line (line 8)
        dup_after = orig.replace('    DoWork();\n', '    DoWork();\n    gvwList.PostEditor();\n')
        st, _name, lines, _note = self._find(self.ck.check_cs(dup_after, orig), 'PostEditor')
        self.assertEqual(st, self.ck.FAIL)
        self.assertEqual(lines, [8])

        # 3) Duplicated banned call inserted BEFORE original fails on the inserted line (line 3)
        dup_before = (
            'void SavePre()\n'
            '{\n'
            '    gvwList.PostEditor();\n'
            '}\n' + orig
        )
        st_b, _name, lines_b, _note = self._find(self.ck.check_cs(dup_before, orig), 'PostEditor')
        self.assertEqual(st_b, self.ck.FAIL)
        self.assertEqual(lines_b, [3])

        # 4) Moving the single existing call without duplicating still passes
        moved = (
            'void SaveA()\n'
            '{\n'
            '}\n'
            'void SaveB()\n'
            '{\n'
            '    gvwList.PostEditor();\n'
            '    DoWork();\n'
            '}\n'
        )
        self.assertEqual(self._find(self.ck.check_cs(moved, orig), 'PostEditor')[0], self.ck.PASS)

    def test_dead_code_removed_braces_not_checked_and_cli_help(self):
        self.assertFalse(hasattr(self.ck, 'no_brace'))
        cs_braceless = 'void Run(bool ok)\n{\n    if (ok)\n        return;\n}\n'
        rows = self.ck.check_cs(cs_braceless, None)
        self.assertTrue(all(r[0] != self.ck.FAIL for r in rows))

        p = subprocess.run(
            [sys.executable, '-B', str(SCRIPTS / 'check_designer.py'), '--help'],
            capture_output=True, text=True, encoding='utf-8', check=False,
        )
        self.assertEqual(p.returncode, 0)
        for flag in ('--original', '--sibling', '--request'):
            self.assertIn(flag, p.stdout)

    def test_new_cs_comply_goldens_pass_check_designer(self):
        project_lookup = patch.object(self.ck, 'find_project', return_value=None)
        project_lookup.start()
        self.addCleanup(project_lookup.stop)
        scn = ROOT / 'comply' / 'scenarios'
        cases = [
            (
                scn / 'cs-phantom-property' / 'golden' / 'XF510100.Designer.cs',
                scn / 'cs-phantom-property' / 'XF510100.Designer.cs',
                [scn / 'cs-phantom-property' / 'XF510200.Designer.cs'],
                '',
            ),
            (
                scn / 'cs-qr-width-kept' / 'golden' / 'XF520100.Designer.cs',
                scn / 'cs-qr-width-kept' / 'XF520100.Designer.cs',
                [],
                '',
            ),
            (
                scn / 'cs-beside-group' / 'golden' / 'XF530100.Designer.cs',
                scn / 'cs-beside-group' / 'XF530100.Designer.cs',
                [],
                '',
            ),
            (
                scn / 'cs-stats-no-count' / 'golden' / 'XF540100.Designer.cs',
                scn / 'cs-stats-no-count' / 'XF540100.Designer.cs',
                [scn / 'cs-stats-no-count' / 'XF540200.Designer.cs'],
                '',
            ),
        ]
        for golden, orig, sibs, req in cases:
            with self.subTest(golden=golden.parent.parent.name):
                rows, _ = self.ck.run(str(golden), original=str(orig), siblings=[str(s) for s in sibs], request=req)
                lines, ok = self.ck.report(rows)
                self.assertTrue(ok, '\n'.join(lines))

        # Untouched phantom fixture must fail check_designer against its sibling
        bad_rows, _ = self.ck.run(
            str(scn / 'cs-phantom-property' / 'XF510100.Designer.cs'),
            siblings=[str(scn / 'cs-phantom-property' / 'XF510200.Designer.cs')],
        )
        self.assertEqual(self._find(bad_rows, 'phantom members')[0], self.ck.FAIL)


if __name__ == '__main__':
    unittest.main()
