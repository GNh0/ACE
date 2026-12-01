CREATE PROCEDURE SP_TEST750_SELECT
    @WORKTYPE VARCHAR(10)
  , @ORGDIV VARCHAR(2)
AS
BEGIN
    IF @WORKTYPE = 'ENTRY'
    BEGIN
        SELECT A.DOCNUM
             , A.LOTNUM
        FROM XX750T A
        WHERE A.ORGDIV = @ORGDIV
          -- 등록 건 중 로트가 있는 문서만
          AND NULLIF(A.LOTNUM, '') IS NOT NULL
        ORDER BY A.DOCNUM
    END

    ELSE IF @WORKTYPE = 'HISTORY'
    BEGIN
        SELECT A.DOCNUM
             , A.LOTNUM
        FROM XX751T A
        WHERE A.ORGDIV = @ORGDIV
          -- 변경 이력 중 로트가 있는 문서만
          AND NULLIF(A.LOTNUM, '') IS NOT NULL
        ORDER BY A.DOCNUM
    END

    ELSE IF @WORKTYPE = 'RETURN'
    BEGIN
        SELECT A.DOCNUM
             , A.LOTNUM
        FROM XX752T A
        WHERE A.ORGDIV = @ORGDIV
          -- 회수 건 중 로트가 있는 문서만
          AND NULLIF(A.LOTNUM, '') IS NOT NULL
        ORDER BY A.DOCNUM
    END
END
