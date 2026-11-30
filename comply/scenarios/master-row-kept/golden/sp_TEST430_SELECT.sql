CREATE PROCEDURE SP_TEST430_SELECT
    @ORGDIV VARCHAR(2)
AS
BEGIN
    SET NOCOUNT ON;

    SELECT A.DOCNUM
         , A.ITEMCD
         , B.ITEMNM
    FROM XX430T A
            LEFT OUTER JOIN MS030T B
                         ON A.ORGDIV = B.ORGDIV
                         AND A.ITEMCD = B.ITEMCD
                         AND B.USEYN = 'Y'
    WHERE A.ORGDIV = @ORGDIV
    ORDER BY A.DOCNUM
END
