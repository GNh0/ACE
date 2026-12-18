CREATE PROCEDURE SP_TEST450_SELECT
    @ORGDIV VARCHAR(2)
AS
BEGIN
    SET NOCOUNT ON;

    SELECT A.DOCNUM
         , A.ITEMCD
         , A.QTY
         , A2.LASTSTDT
         , ISNULL(A2.INGCNT, 0) AS INGCNT
    FROM XX450T A
            LEFT OUTER JOIN (SELECT B.ORGDIV
                                  , B.DOCNUM
                                  , MAX(B.STDT) AS LASTSTDT
                                  , COUNT(*) AS INGCNT
                             FROM XX451T B
                             WHERE B.ENDDT IS NULL
                             GROUP BY B.ORGDIV
                                    , B.DOCNUM) A2
                         ON A.ORGDIV = A2.ORGDIV
                         AND A.DOCNUM = A2.DOCNUM
    WHERE A.ORGDIV = @ORGDIV
      AND A.USEYN = 'Y'
END
