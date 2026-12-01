namespace ExampleApp.Forms
{
    partial class XF540100
    {
        private void InitializeComponent()
        {
            this.grdList = new ExampleLib.uxGridControl();
            this.gvwList = new ExampleLib.uxGridView();
            this.colList_ITEMCD = new DevExpress.XtraGrid.Columns.GridColumn();
            this.colList_TOTQTY = new DevExpress.XtraGrid.Columns.GridColumn();
            this.colList_TOTAMT = new DevExpress.XtraGrid.Columns.GridColumn();
            this.rpsSpinQTY = new DevExpress.XtraEditors.Repository.RepositoryItemSpinEdit();
            this.rpsSpinAMT = new DevExpress.XtraEditors.Repository.RepositoryItemSpinEdit();

            this.grdList.Dock = System.Windows.Forms.DockStyle.Fill;
            this.grdList.Location = new System.Drawing.Point(0, 0);
            this.grdList.MainView = this.gvwList;
            this.grdList.Name = "grdList";
            this.grdList.RepositoryItems.AddRange(new DevExpress.XtraEditors.Repository.RepositoryItem[] {
            this.rpsSpinQTY,
            this.rpsSpinAMT});
            this.grdList.Size = new System.Drawing.Size(800, 460);

            this.gvwList.Columns.AddRange(new DevExpress.XtraGrid.Columns.GridColumn[] {
            this.colList_ITEMCD,
            this.colList_TOTQTY,
            this.colList_TOTAMT});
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

            this.colList_TOTQTY.AppearanceCell.Options.UseFont = true;
            this.colList_TOTQTY.AppearanceHeader.Options.UseFont = true;
            this.colList_TOTQTY.AppearanceHeader.Options.UseTextOptions = true;
            this.colList_TOTQTY.AppearanceHeader.TextOptions.HAlignment = DevExpress.Utils.HorzAlignment.Center;
            this.colList_TOTQTY.AppearanceHeader.TextOptions.VAlignment = DevExpress.Utils.VertAlignment.Center;
            this.colList_TOTQTY.Caption = "합계수량";
            this.colList_TOTQTY.ColumnEdit = this.rpsSpinQTY;
            this.colList_TOTQTY.FieldName = "TOTQTY";
            this.colList_TOTQTY.Name = "colList_TOTQTY";
            this.colList_TOTQTY.OptionsColumn.AllowEdit = false;
            this.colList_TOTQTY.OptionsColumn.ReadOnly = true;
            this.colList_TOTQTY.Summary.AddRange(new DevExpress.XtraGrid.GridSummaryItem[] {
            new DevExpress.XtraGrid.GridColumnSummaryItem(DevExpress.Data.SummaryItemType.Sum, "TOTQTY", "{0:#,##0.##}")});
            this.colList_TOTQTY.Visible = true;
            this.colList_TOTQTY.VisibleIndex = 1;

            this.colList_TOTAMT.AppearanceCell.Options.UseFont = true;
            this.colList_TOTAMT.AppearanceHeader.Options.UseFont = true;
            this.colList_TOTAMT.AppearanceHeader.Options.UseTextOptions = true;
            this.colList_TOTAMT.AppearanceHeader.TextOptions.HAlignment = DevExpress.Utils.HorzAlignment.Center;
            this.colList_TOTAMT.AppearanceHeader.TextOptions.VAlignment = DevExpress.Utils.VertAlignment.Center;
            this.colList_TOTAMT.Caption = "합계금액";
            this.colList_TOTAMT.ColumnEdit = this.rpsSpinAMT;
            this.colList_TOTAMT.FieldName = "TOTAMT";
            this.colList_TOTAMT.Name = "colList_TOTAMT";
            this.colList_TOTAMT.OptionsColumn.AllowEdit = false;
            this.colList_TOTAMT.OptionsColumn.ReadOnly = true;
            this.colList_TOTAMT.Summary.AddRange(new DevExpress.XtraGrid.GridSummaryItem[] {
            new DevExpress.XtraGrid.GridColumnSummaryItem(DevExpress.Data.SummaryItemType.Sum, "TOTAMT", "{0:#,##0}")});
            this.colList_TOTAMT.Visible = true;
            this.colList_TOTAMT.VisibleIndex = 2;

            this.rpsSpinQTY.AutoHeight = false;
            this.rpsSpinQTY.Name = "rpsSpinQTY";

            this.rpsSpinAMT.AutoHeight = false;
            this.rpsSpinAMT.Name = "rpsSpinAMT";

            this.Controls.Add(this.grdList);
        }
    }
}
