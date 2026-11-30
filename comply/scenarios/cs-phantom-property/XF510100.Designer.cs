namespace ExampleApp.Forms
{
    partial class XF510100
    {
        private void InitializeComponent()
        {
            this.pnlTop = new DevExpress.XtraEditors.PanelControl();
            this.lblRate = new ExampleLib.uxLabel();
            this.txtRate = new ExampleLib.uxTextEdit();
            this.grdList = new ExampleLib.uxGridControl();
            this.gvwList = new ExampleLib.uxGridView();
            this.colList_ITEMCD = new DevExpress.XtraGrid.Columns.GridColumn();

            this.pnlTop.Controls.Add(this.lblRate);
            this.pnlTop.Controls.Add(this.txtRate);
            this.pnlTop.Dock = System.Windows.Forms.DockStyle.Top;
            this.pnlTop.Location = new System.Drawing.Point(0, 0);
            this.pnlTop.Name = "pnlTop";
            this.pnlTop.Size = new System.Drawing.Size(800, 60);

            this.lblRate.Appearance.TextOptions.HAlignment = DevExpress.Utils.HorzAlignment.Far;
            this.lblRate.Appearance.TextOptions.VAlignment = DevExpress.Utils.VertAlignment.Center;
            this.lblRate.AutoSizeMode = DevExpress.XtraEditors.LabelAutoSizeMode.None;
            this.lblRate.Location = new System.Drawing.Point(12, 16);
            this.lblRate.Name = "lblRate";
            this.lblRate.Size = new System.Drawing.Size(100, 25);
            this.lblRate.Text = "비율";

            this.txtRate._isPecentType = false;
            this.txtRate.Location = new System.Drawing.Point(118, 16);
            this.txtRate.Name = "txtRate";
            this.txtRate.Properties.ReadOnly = false;
            this.txtRate.Size = new System.Drawing.Size(150, 25);
            this.txtRate.TabIndex = 1;

            this.grdList.Dock = System.Windows.Forms.DockStyle.Fill;
            this.grdList.Location = new System.Drawing.Point(0, 60);
            this.grdList.MainView = this.gvwList;
            this.grdList.Name = "grdList";
            this.grdList.Size = new System.Drawing.Size(800, 400);

            this.gvwList.Columns.AddRange(new DevExpress.XtraGrid.Columns.GridColumn[] {
            this.colList_ITEMCD});
            this.gvwList.GridControl = this.grdList;
            this.gvwList.Name = "gvwList";
            this.gvwList.OptionsPrint.HideGroupHeaderOnExport = DevExpress.Utils.DefaultBoolean.False;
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
