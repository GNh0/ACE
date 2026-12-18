CREATE PROCEDURE SP_TEST450_SELECT
    @ORGDIV VARCHAR(2)
AS
BEGIN
    SET NOCOUNT ON;

    SELECT A.DOCNUM
         , A.ITEMCD
         , A.QTY
         , A2.LASTSTDT
    FROM XX450T A
            LEFT OUTER JOIN (SELECT B.ORGDIV
                                  , B.DOCNUM
                                  , MAX(B.STDT) AS LASTSTDT
                             FROM XX451T B
                             WHERE B.ENDDT IS NULL
                             GROUP BY B.ORGDIV
                                    , B.DOCNUM) A2
                         ON A.ORGDIV = A2.ORGDIV
                         AND A.DOCNUM = A2.DOCNUM
    WHERE A.ORGDIV = @ORGDIV
      AND A.USEYN = 'Y'
END
