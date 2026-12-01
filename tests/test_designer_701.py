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
        # Fails when absent from all target project Designer/control sources and original.
        rows = self._run_designer(
            mutated,
            original=LAYOUT_ORIG,
            siblings=(SIBLING_DESIGNER,),
            project_files={'Forms/XF900200.Designer.cs': SIBLING_DESIGNER},
        )
        st, _name, lines, note = self._find(rows, 'phantom members')
        self.assertEqual(st, self.ck.FAIL)
        self.assertEqual(len(lines), 2)
        self.assertIn('txtItem._isPecentType', note)
        self.assertIn('gvwList.OptionsPrint.HideGroupHeaderOnExport', note)

        # Absent from siblings alone (no target project scan) is CHECK at most, not FAIL.
        sib_only_rows = self._run_designer(mutated, original=LAYOUT_ORIG, siblings=(SIBLING_DESIGNER,))
        self.assertEqual(self._find(sib_only_rows, 'phantom members')[0], self.ck.PASS)
        st_c, _name_c, lines_c, note_c = self._find(sib_only_rows, 'Unverified members')
        self.assertEqual(st_c, self.ck.CHECK)
        self.assertEqual(len(lines_c), 2)
        self.assertIn('txtItem._isPecentType', note_c)

    def test_phantom_member_allowed_when_in_project_control_source_or_other_designer(self):
        other_designer = SIBLING_DESIGNER.replace(
            'this.txtCode.Properties.ReadOnly = false;',
            'this.txtCode.Properties.ReadOnly = false;\n            this.txtCode.Properties.MaxLength = 30;',
        ).replace(
            'this.txtCode = new ExampleLib.uxTextEdit();',
            'this.txtCode = new ExampleLib.uxTextEdit();\n            this.txtPlain = new DevExpress.XtraEditors.TextEdit();',
        ).replace(
            'this.Controls.Add(this.pnlTop);',
            'this.txtPlain.Properties.CharacterCasing = System.Windows.Forms.CharacterCasing.Upper;\n            this.Controls.Add(this.pnlTop);',
        )
        ctrl_src = 'namespace ExampleLib { public class uxTextEdit { public virtual bool MyControlProp { get; set; } } }\n'
        edited = LAYOUT_ORIG.replace(
            'this.txtQR.TabIndex = 1;',
            'this.txtQR.Properties.MaxLength = 50;\n'
            '            this.txtQR.MyControlProp = true;\n'
            '            this.txtQR.Properties.CharacterCasing = System.Windows.Forms.CharacterCasing.Upper;\n'
            '            this.txtQR.TabIndex = 1;',
        )
        rows = self._run_designer(
            edited,
            original=LAYOUT_ORIG,
            siblings=(SIBLING_DESIGNER,),
            project_files={
                'Forms/XF900200.Designer.cs': SIBLING_DESIGNER,
                'Forms/XF900300.Designer.cs': other_designer,
                'Controls/uxTextEdit.cs': ctrl_src,
            },
        )
        self.assertEqual(self._find(rows, 'phantom members')[0], self.ck.PASS)
        # Same-type project Designer & control source members pass silently; cross-type project member is CHECK only.
        st_c, _n, _l, note_c = self._find(rows, 'Unverified members')
        self.assertEqual(st_c, self.ck.CHECK)
        self.assertIn('CharacterCasing', note_c)
        self.assertNotIn('MaxLength', note_c)
        self.assertNotIn('MyControlProp', note_c)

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

            # Raises on ancestor with no .sln anywhere -> returns None without crashing.
            with patch.object(os, 'listdir', side_effect=deny_parent):
                self.assertIsNone(self.ck.find_project(str(target)))

            # Even if middle dir denies access, an accessible outer .sln is still found cleanly.
            (Path(d) / 'Example.sln').write_text('', encoding='utf-8')
            with patch.object(os, 'listdir', side_effect=deny_parent):
                self.assertEqual(os.path.normcase(self.ck.find_project(str(target))), os.path.normcase(d))

    def test_project_info_caches_solution_scan_per_run(self):
        with tempfile.TemporaryDirectory() as d:
            base = Path(d)
            (base / 'Example.sln').write_text('', encoding='utf-8')
            file_a = base / 'XF900100.Designer.cs'
            file_b = base / 'XF900200.Designer.cs'
            file_a.write_text(
                LAYOUT_ORIG.replace('this.txtItem.TabIndex = 2;', 'this.txtItem.OnlyInA = 1;\n            this.txtItem.TabIndex = 2;'),
                encoding='utf-8',
            )
            file_b.write_text(SIBLING_DESIGNER, encoding='utf-8')
            self.ck.clear_project_cache()
            with patch.object(os, 'walk', wraps=os.walk) as walk_spy:
                _d1, _s1, props_for_a = self.ck.project_info(str(base), str(file_a))
                _d2, _s2, props_for_b = self.ck.project_info(str(base), str(file_b))
            self.assertEqual(walk_spy.call_count, 1)
            self.assertNotIn('OnlyInA', props_for_a.get('uxTextEdit', set()))
            self.assertIn('OnlyInA', props_for_b.get('uxTextEdit', set()))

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

        # Untouched phantom fixture: sibling-only gives CHECK; against target project folder gives FAIL.
        sib_rows, _ = self.ck.run(
            str(scn / 'cs-phantom-property' / 'XF510100.Designer.cs'),
            siblings=[str(scn / 'cs-phantom-property' / 'XF510200.Designer.cs')],
        )
        self.assertEqual(self._find(sib_rows, 'phantom members')[0], self.ck.PASS)
        self.assertEqual(self._find(sib_rows, 'Unverified members')[0], self.ck.CHECK)

        bad_rows, _ = self.ck.run(
            str(scn / 'cs-phantom-property' / 'XF510100.Designer.cs'),
            project=str(scn / 'cs-phantom-property'),
            siblings=[str(scn / 'cs-phantom-property' / 'XF510200.Designer.cs')],
        )
        self.assertEqual(self._find(bad_rows, 'phantom members')[0], self.ck.FAIL)

    def test_phantom_member_allowed_when_declared_in_arbitrarily_named_cs_file(self):
        editors_src = (
            'namespace ExampleLib\n'
            '{\n'
            '    public class uxTextEdit : DevExpress.XtraEditors.TextEdit\n'
            '    {\n'
            '        public virtual bool LocalSetting { get; set; }\n'
            '    }\n'
            '    public class OtherControl\n'
            '    {\n'
            '        public bool UnrelatedProp { get; set; }\n'
            '    }\n'
            '}\n'
        )
        edited_ok = LAYOUT_ORIG.replace(
            'this.txtQR.TabIndex = 1;',
            'this.txtQR.LocalSetting = true;\n            this.txtQR.TabIndex = 1;',
        )
        rows = self._run_designer(
            edited_ok,
            original=LAYOUT_ORIG,
            siblings=(SIBLING_DESIGNER,),
            project_files={
                'Forms/XF900200.Designer.cs': SIBLING_DESIGNER,
                'Controls/Editors.cs': editors_src,
            },
        )
        self.assertEqual(self._find(rows, 'phantom members')[0], self.ck.PASS)
        self.assertFalse([r for r in rows if 'Unverified members' in r[1]])

        # Property belonging to a different class in Editors.cs must still fail on uxTextEdit.
        edited_bad = LAYOUT_ORIG.replace(
            'this.txtQR.TabIndex = 1;',
            'this.txtQR.UnrelatedProp = true;\n            this.txtQR.TabIndex = 1;',
        )
        rows_bad = self._run_designer(
            edited_bad,
            original=LAYOUT_ORIG,
            siblings=(SIBLING_DESIGNER,),
            project_files={
                'Forms/XF900200.Designer.cs': SIBLING_DESIGNER,
                'Controls/Editors.cs': editors_src,
            },
        )
        st, _name, _lines, note = self._find(rows_bad, 'phantom members')
        self.assertEqual(st, self.ck.FAIL)
        self.assertIn('txtQR.UnrelatedProp', note)

    def test_static_and_const_members_in_control_source_rejected_as_instance_props(self):
        ctrl_src = (
            'namespace ExampleLib\n'
            '{\n'
            '    public class uxTextEdit : DevExpress.XtraEditors.TextEdit\n'
            '    {\n'
            '        public static bool LocalSetting { get; set; }\n'
            '        static public bool ReversedStatic { get; set; }\n'
            '        public const bool ConstSetting = true;\n'
            '        public readonly bool ReadonlyField = false;\n'
            '        public bool InstanceSetting { get; set; }\n'
            '    }\n'
            '}\n'
        )
        edited = LAYOUT_ORIG.replace(
            'this.txtQR.TabIndex = 1;',
            'this.txtQR.LocalSetting = true;\n'
            '            this.txtQR.ReversedStatic = true;\n'
            '            this.txtQR.ConstSetting = true;\n'
            '            this.txtQR.ReadonlyField = true;\n'
            '            this.txtQR.InstanceSetting = true;\n'
            '            this.txtQR.TabIndex = 1;',
        )
        rows = self._run_designer(
            edited,
            original=LAYOUT_ORIG,
            siblings=(SIBLING_DESIGNER,),
            project_files={
                'Forms/XF900200.Designer.cs': SIBLING_DESIGNER,
                'Controls/uxTextEdit.cs': ctrl_src,
            },
        )
        st, _name, _lines, note = self._find(rows, 'phantom members')
        self.assertEqual(st, self.ck.FAIL)
        self.assertIn('txtQR.LocalSetting', note)
        self.assertIn('txtQR.ReversedStatic', note)
        self.assertIn('txtQR.ConstSetting', note)
        self.assertIn('txtQR.ReadonlyField', note)
        self.assertNotIn('InstanceSetting', note)

    def test_unreadable_project_source_downgrades_unverified_member_to_check(self):
        ctrl_src = 'namespace ExampleLib { public class uxTextEdit { public bool LocalSetting { get; set; } } }\n'
        edited = LAYOUT_ORIG.replace(
            'this.txtQR.TabIndex = 1;',
            'this.txtQR.LocalSetting = true;\n            this.txtQR.TabIndex = 1;',
        )
        real_read_text = self.ck.read_text

        def deny_ctrl(path):
            if os.path.basename(path).lower() == 'uxtextedit.cs':
                raise PermissionError(13, 'Access is denied', path)
            return real_read_text(path)

        with patch.object(self.ck, 'read_text', side_effect=deny_ctrl):
            rows = self._run_designer(
                edited,
                original=LAYOUT_ORIG,
                siblings=(SIBLING_DESIGNER,),
                project_files={
                    'Forms/XF900200.Designer.cs': SIBLING_DESIGNER,
                    'Controls/uxTextEdit.cs': ctrl_src,
                },
            )
        self.assertEqual(self._find(rows, 'phantom members')[0], self.ck.PASS)
        st_c, name_c, lines_c, note_c = self._find(rows, 'Unverified members')
        self.assertEqual(st_c, self.ck.CHECK)
        self.assertIn('incomplete', name_c.lower())
        self.assertTrue(lines_c)
        self.assertIn('txtQR.LocalSetting', note_c)

    def test_one_line_change_review_exemption_in_work_and_dispatch_skills(self):
        work_text = (ROOT / 'skills' / 'work' / 'SKILL.md').read_text(encoding='utf-8')
        dispatch_text = (ROOT / 'skills' / 'dispatch' / 'SKILL.md').read_text(encoding='utf-8')
        self.assertLessEqual(len(work_text.splitlines()), 70)
        self.assertLessEqual(len(dispatch_text.splitlines()), 70)
        # One-line edit (e.g. one-line WHERE condition edit) must be exempt without requiring "no logic change".
        self.assertIn('beyond a one-line edit or a pure-layout edit', work_text)
        self.assertNotIn('beyond a one-line or pure-layout edit with no logic or contract change', work_text)
        self.assertIn('skip only for a one-line edit or a ≤ 20-line single-file edit with no logic/contract change', dispatch_text)

    def test_readme_collect_example_includes_done_verification_and_works_with_dispatch(self):
        readme_text = (ROOT / 'README.md').read_text(encoding='utf-8')
        collect_lines = [l for l in readme_text.splitlines() if 'dispatch.py collect ' in l]
        self.assertTrue(collect_lines, 'README.md must document dispatch.py collect')
        self.assertTrue(
            any('--session-json' in l and '--verify-orca' in l for l in collect_lines),
            'README collect example must include done-state verification args: %r' % collect_lines,
        )
        # Verify against real dispatch.py collect: omitting done-verification exits 2; passing --session-json exits 0.
        import json as _json
        with tempfile.TemporaryDirectory() as d:
            base = Path(d)
            work_dir = base / 'repo'
            work_dir.mkdir()
            out_dir = base / 'out'
            pdir = out_dir / 'p1'
            (pdir / 'before').mkdir(parents=True)
            (pdir / 'prompt.md').write_text('brief\n', encoding='utf-8')
            (pdir / 'launch.json').write_text(
                _json.dumps({'ok': True, 'session_id': 'orca_sess_1', 'outcome': 'structured'}),
                encoding='utf-8',
            )
            piece = {
                'id': 'p1', 'host': 'agy', 'via': 'orca', 'tier': 2,
                'model': 'gemini-4-neon-high', 'dir': str(work_dir), 'files': [], 'read_only': True,
            }
            (pdir / 'pending.json').write_text(
                _json.dumps({
                    'task': 'readme-test',
                    'piece': piece,
                    'hashes': {},
                    'started': 0.0,
                    'session_id': 'orca_sess_1',
                }),
                encoding='utf-8',
            )
            prev_res = {'id': 'p1', 'host': 'agy', 'via': 'orca', 'status': 'orca-pending', 'task': 'readme-test'}
            (pdir / 'result.json').write_text(_json.dumps(prev_res), encoding='utf-8')
            (out_dir / 'results.json').write_text(_json.dumps([prev_res]), encoding='utf-8')
            final_file = base / 'final.md'
            final_file.write_text('done report\n', encoding='utf-8')
            sess_json = base / 'read.json'
            sess_json.write_text(
                _json.dumps({
                    'session_id': 'orca_sess_1',
                    'state': 'done',
                    'messages': [{'role': 'assistant', 'content': 'done report'}],
                }),
                encoding='utf-8',
            )
            dispatch_py = str(ROOT / 'skills' / 'dispatch' / 'scripts' / 'dispatch.py')
            home_dir = base / 'home'
            home_dir.mkdir()
            env = dict(os.environ, HOME=str(home_dir), USERPROFILE=str(home_dir))
            p_missing = subprocess.run(
                [sys.executable, '-B', dispatch_py, 'collect', str(out_dir), 'p1', '--final-file', str(final_file)],
                capture_output=True, text=True, encoding='utf-8', check=False, env=env,
            )
            self.assertEqual(p_missing.returncode, 2)
            p_ok = subprocess.run(
                [
                    sys.executable, '-B', dispatch_py, 'collect', str(out_dir), 'p1',
                    '--final-file', str(final_file), '--session-json', str(sess_json),
                ],
                capture_output=True, text=True, encoding='utf-8', check=False, env=env,
            )
            self.assertEqual(p_ok.returncode, 0, p_ok.stdout + p_ok.stderr)


if __name__ == '__main__':
    unittest.main()
