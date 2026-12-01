using ExampleLib;

public partial class FrmTest720 : FrmBase
{
    private void SearchRows() { db.Search("SP_TEST720_SELECT", orgDiv, closeYn); }

    private void ClearCaption() { lblStatus.Text = ""; }
}
