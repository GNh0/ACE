using ExampleLib;

public partial class FrmTest710 : FrmBase
{
    private void SaveDocument(string workType)
    {
        db.SaveTrn("SP_TEST710_SAVE", workType, orgDiv, docNum, docDate, remark,
            lineXml, boxXml, lotXml, shipXml, userId, userIp);
    }
}
