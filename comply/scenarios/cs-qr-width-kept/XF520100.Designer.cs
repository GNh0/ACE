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

            this.grpSearch.Controls.Add(this.lblQR);
            this.grpSearch.Controls.Add(this.txtQR);
            this.grpSearch.Controls.Add(this.lblItem);
            this.grpSearch.Controls.Add(this.txtItem);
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

            this.Controls.Add(this.grpSearch);
        }
    }
}
