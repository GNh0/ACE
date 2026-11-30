namespace ExampleApp.Forms
{
    partial class XF520100
    {
        private void InitializeComponent()
        {
            this.grpSearch = new DevExpress.XtraEditors.GroupControl();
            this.lblQR = new ExampleLib.uxLabel();
            this.txtQR = new ExampleLib.uxTextEdit();
            this.lblItem = new ExampleLib.uxLabel();
            this.txtItem = new ExampleLib.uxTextEdit();
            this.lblStatus = new ExampleLib.uxLabel();
            this.cboStatus = new ExampleLib.uxLookUpEdit();

            this.grpSearch.Controls.Add(this.lblQR);
            this.grpSearch.Controls.Add(this.txtQR);
            this.grpSearch.Controls.Add(this.lblItem);
            this.grpSearch.Controls.Add(this.txtItem);
            this.grpSearch.Controls.Add(this.lblStatus);
            this.grpSearch.Controls.Add(this.cboStatus);
            this.grpSearch.Dock = System.Windows.Forms.DockStyle.Top;
            this.grpSearch.Location = new System.Drawing.Point(0, 0);
            this.grpSearch.Name = "grpSearch";
            this.grpSearch.Size = new System.Drawing.Size(960, 72);
            this.grpSearch.Text = "조회조건";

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
            this.lblItem.Location = new System.Drawing.Point(350, 28);
            this.lblItem.Name = "lblItem";
            this.lblItem.Size = new System.Drawing.Size(100, 25);
            this.lblItem.Text = "품목";

            this.txtItem.Location = new System.Drawing.Point(456, 28);
            this.txtItem.Name = "txtItem";
            this.txtItem.Size = new System.Drawing.Size(150, 25);
            this.txtItem.TabIndex = 2;

            this.lblStatus.Appearance.TextOptions.HAlignment = DevExpress.Utils.HorzAlignment.Far;
            this.lblStatus.Appearance.TextOptions.VAlignment = DevExpress.Utils.VertAlignment.Center;
            this.lblStatus.AutoSizeMode = DevExpress.XtraEditors.LabelAutoSizeMode.None;
            this.lblStatus.Location = new System.Drawing.Point(618, 28);
            this.lblStatus.Name = "lblStatus";
            this.lblStatus.Size = new System.Drawing.Size(100, 25);
            this.lblStatus.Text = "상태";

            this.cboStatus.Location = new System.Drawing.Point(724, 28);
            this.cboStatus.Name = "cboStatus";
            this.cboStatus.Properties.DisplayMember = "CODENM";
            this.cboStatus.Properties.ValueMember = "CODE";
            this.cboStatus.Size = new System.Drawing.Size(150, 25);
            this.cboStatus.TabIndex = 3;

            this.Controls.Add(this.grpSearch);
        }
    }
}
