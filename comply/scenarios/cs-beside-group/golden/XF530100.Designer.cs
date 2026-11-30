namespace ExampleApp.Forms
{
    partial class XF530100
    {
        private void InitializeComponent()
        {
            this.pnlTop = new DevExpress.XtraEditors.PanelControl();
            this.grpDetail = new DevExpress.XtraEditors.GroupControl();
            this.lblItem = new ExampleLib.uxLabel();
            this.txtItem = new ExampleLib.uxTextEdit();
            this.lblRemark = new ExampleLib.uxLabel();
            this.txtRemark = new ExampleLib.uxTextEdit();

            this.pnlTop.Controls.Add(this.grpDetail);
            this.pnlTop.Controls.Add(this.lblRemark);
            this.pnlTop.Controls.Add(this.txtRemark);
            this.pnlTop.Dock = System.Windows.Forms.DockStyle.Top;
            this.pnlTop.Location = new System.Drawing.Point(0, 0);
            this.pnlTop.Name = "pnlTop";
            this.pnlTop.Size = new System.Drawing.Size(760, 132);

            this.grpDetail.Controls.Add(this.lblItem);
            this.grpDetail.Controls.Add(this.txtItem);
            this.grpDetail.Location = new System.Drawing.Point(6, 6);
            this.grpDetail.Name = "grpDetail";
            this.grpDetail.Size = new System.Drawing.Size(320, 120);
            this.grpDetail.Text = "상세정보";

            this.lblItem.Appearance.TextOptions.HAlignment = DevExpress.Utils.HorzAlignment.Far;
            this.lblItem.Appearance.TextOptions.VAlignment = DevExpress.Utils.VertAlignment.Center;
            this.lblItem.AutoSizeMode = DevExpress.XtraEditors.LabelAutoSizeMode.None;
            this.lblItem.Location = new System.Drawing.Point(12, 30);
            this.lblItem.Name = "lblItem";
            this.lblItem.Size = new System.Drawing.Size(100, 25);
            this.lblItem.Text = "품목";

            this.txtItem.Location = new System.Drawing.Point(118, 30);
            this.txtItem.Name = "txtItem";
            this.txtItem.Size = new System.Drawing.Size(150, 25);
            this.txtItem.TabIndex = 1;

            this.lblRemark.Appearance.TextOptions.HAlignment = DevExpress.Utils.HorzAlignment.Far;
            this.lblRemark.Appearance.TextOptions.VAlignment = DevExpress.Utils.VertAlignment.Center;
            this.lblRemark.AutoSizeMode = DevExpress.XtraEditors.LabelAutoSizeMode.None;
            this.lblRemark.Location = new System.Drawing.Point(340, 30);
            this.lblRemark.Name = "lblRemark";
            this.lblRemark.Size = new System.Drawing.Size(100, 25);
            this.lblRemark.Text = "비고";

            this.txtRemark.Location = new System.Drawing.Point(446, 30);
            this.txtRemark.Name = "txtRemark";
            this.txtRemark.Size = new System.Drawing.Size(150, 25);
            this.txtRemark.TabIndex = 2;

            this.Controls.Add(this.pnlTop);
        }
    }
}
