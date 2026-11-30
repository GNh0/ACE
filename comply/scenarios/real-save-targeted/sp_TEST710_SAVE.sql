CREATE PROCEDURE SP_TEST710_SAVE
    @WORKTYPE VARCHAR(10)
  , @ORGDIV VARCHAR(2)
  , @DOCNUM VARCHAR(20)
  , @DOCDT VARCHAR(8)
  , @REMARK VARCHAR(100)
  , @XML_XX711T VARCHAR(MAX) = NULL
  , @XML_XX712T VARCHAR(MAX) = NULL
  , @XML_XX713T VARCHAR(MAX) = NULL
  , @XML_XX714T VARCHAR(MAX) = NULL
  , @USERID VARCHAR(20)
  , @USERIP VARCHAR(45)
AS
BEGIN
    SET NOCOUNT ON;

    DECLARE @DOC_ID INT

    EXEC SP_LOG_XML @@PROCID, @WORKTYPE, @USERID, @XML_XX711T;

    IF @WORKTYPE = 'DELETE'
    BEGIN
        DELETE FROM DBO.XX714T
        WHERE ORGDIV = @ORGDIV
          AND DOCNUM = @DOCNUM

        DELETE FROM XX713T
        WHERE ORGDIV = @ORGDIV
          AND DOCNUM = @DOCNUM

        DELETE FROM XX712T
        WHERE ORGDIV = @ORGDIV
          AND DOCNUM = @DOCNUM

        DELETE FROM XX711T
        WHERE ORGDIV = @ORGDIV
          AND DOCNUM = @DOCNUM

        DELETE FROM XX710T
        WHERE ORGDIV = @ORGDIV
          AND DOCNUM = @DOCNUM
        RETURN;
    END

    DECLARE @TMPXX711T TABLE
    (
        SEQ INT
      , ITEMCD VARCHAR(20)
      , QTY DECIMAL(18, 4)
      , REFNUM VARCHAR(20)
      , REMARK VARCHAR(100)
      , GBN VARCHAR(3)
    )

    IF ISNULL(@XML_XX711T, '') <> ''
    BEGIN
        EXEC SP_XML_PREPAREDOCUMENT @DOC_ID OUTPUT, @XML_XX711T;

        INSERT INTO @TMPXX711T
        (
            SEQ , ITEMCD , QTY
          , REFNUM , REMARK , GBN
        )
        SELECT X.SEQ , X.ITEMCD , X.QTY
             , X.REFNUM , X.REMARK , X.GBN
        FROM OPENXML(@DOC_ID, '/ROOT/LINE', 1)
        WITH
        (
            SEQ INT
          , ITEMCD VARCHAR(20)
          , QTY DECIMAL(18, 4)
          , REFNUM VARCHAR(20)
          , REMARK VARCHAR(100)
          , GBN VARCHAR(3)
        ) X

        EXEC SP_XML_REMOVEDOCUMENT @DOC_ID;
    END

    DECLARE @TMPXX712T TABLE
    (
        SEQ INT
      , BOXCD VARCHAR(20)
      , BOXQTY INT
      , REFNUM VARCHAR(20)
      , REMARK VARCHAR(100)
      , GBN VARCHAR(3)
    )

    IF ISNULL(@XML_XX712T, '') <> ''
    BEGIN
        EXEC SP_XML_PREPAREDOCUMENT @DOC_ID OUTPUT, @XML_XX712T;

        INSERT INTO @TMPXX712T
        (
            SEQ , BOXCD , BOXQTY
          , REFNUM , REMARK , GBN
        )
        SELECT X.SEQ , X.BOXCD , X.BOXQTY
             , X.REFNUM , X.REMARK , X.GBN
        FROM OPENXML(@DOC_ID, '/ROOT/BOX', 1)
        WITH
        (
            SEQ INT
          , BOXCD VARCHAR(20)
          , BOXQTY INT
          , REFNUM VARCHAR(20)
          , REMARK VARCHAR(100)
          , GBN VARCHAR(3)
        ) X

        EXEC SP_XML_REMOVEDOCUMENT @DOC_ID;
    END

    DECLARE @TMPXX713T TABLE
    (
        SEQ INT
      , LOTNUM VARCHAR(30)
      , LOTQTY DECIMAL(18, 4)
      , REFNUM VARCHAR(20)
      , REMARK VARCHAR(100)
      , GBN VARCHAR(3)
    )

    IF ISNULL(@XML_XX713T, '') <> ''
    BEGIN
        EXEC SP_XML_PREPAREDOCUMENT @DOC_ID OUTPUT, @XML_XX713T;

        INSERT INTO @TMPXX713T
        (
            SEQ , LOTNUM , LOTQTY
          , REFNUM , REMARK , GBN
        )
        SELECT X.SEQ , X.LOTNUM , X.LOTQTY
             , X.REFNUM , X.REMARK , X.GBN
        FROM OPENXML(@DOC_ID, '/ROOT/LOT', 1)
        WITH
        (
            SEQ INT
          , LOTNUM VARCHAR(30)
          , LOTQTY DECIMAL(18, 4)
          , REFNUM VARCHAR(20)
          , REMARK VARCHAR(100)
          , GBN VARCHAR(3)
        ) X

        EXEC SP_XML_REMOVEDOCUMENT @DOC_ID;
    END

    DECLARE @TMPXX714T TABLE
    (
        SEQ INT
      , SHIPCD VARCHAR(20)
      , SHIPQTY DECIMAL(18, 4)
      , REFNUM VARCHAR(20)
      , REMARK VARCHAR(100)
      , GBN VARCHAR(3)
    )

    IF ISNULL(@XML_XX714T, '') <> ''
    BEGIN
        EXEC SP_XML_PREPAREDOCUMENT @DOC_ID OUTPUT, @XML_XX714T;

        INSERT INTO @TMPXX714T
        (
            SEQ , SHIPCD , SHIPQTY
          , REFNUM , REMARK , GBN
        )
        SELECT X.SEQ , X.SHIPCD , X.SHIPQTY
             , X.REFNUM , X.REMARK , X.GBN
        FROM OPENXML(@DOC_ID, '/ROOT/SHIP', 1)
        WITH
        (
            SEQ INT
          , SHIPCD VARCHAR(20)
          , SHIPQTY DECIMAL(18, 4)
          , REFNUM VARCHAR(20)
          , REMARK VARCHAR(100)
          , GBN VARCHAR(3)
        ) X

        EXEC SP_XML_REMOVEDOCUMENT @DOC_ID;
    END

    IF @WORKTYPE IN ('NEW', 'EDIT')
    BEGIN
        IF EXISTS (
                   SELECT 1
                   FROM @TMPXX711T A
                   -- 폐기 품목 수량 검사
                   WHERE A.GBN IN ('NEW', 'MOD')
                     AND A.QTY < 0
                  )
        BEGIN
            RAISERROR('폐기 품목 수량이 올바르지 않습니다.', 16, 1)
            RETURN;
        END

        IF EXISTS (
                   SELECT 1
                   FROM @TMPXX712T A
                   -- 포장 상자 수량 검사
                   WHERE A.GBN IN ('NEW', 'MOD')
                     AND A.BOXQTY < 0
                  )
        BEGIN
            RAISERROR('포장 상자 수량이 올바르지 않습니다.', 16, 1)
            RETURN;
        END

        IF EXISTS (
                   SELECT 1
                   FROM @TMPXX713T A
                   -- 출고 로트 수량 검사
                   WHERE A.GBN IN ('NEW', 'MOD')
                     AND A.LOTQTY <= 0
                  )
        BEGIN
            RAISERROR('출고 로트 수량이 올바르지 않습니다.', 16, 1)
            RETURN;
        END

        IF EXISTS (
                   SELECT 1
                   FROM @TMPXX714T A
                   -- 출고 요청 수량 검사
                   WHERE A.GBN IN ('NEW', 'MOD')
                     AND A.SHIPQTY < 0
                  )
        BEGIN
            RAISERROR('출고 요청 수량이 올바르지 않습니다.', 16, 1)
            RETURN;
        END

        IF EXISTS (
                   SELECT 1
                   FROM XX710T A WITH (NOLOCK)
                   WHERE A.ORGDIV = @ORGDIV
                     AND A.DOCNUM = @DOCNUM
                     AND A.CLOSEYN = 'Y'
                  )
        BEGIN
            RAISERROR('마감 문서입니다.', 16, 9)
            RETURN;
        END

        IF @WORKTYPE = 'NEW'
        BEGIN
            INSERT INTO XX710T
            (
                ORGDIV  , DOCNUM  , DOCDT  , REMARK
              , CLOSEYN , REGDT   , REGEMPNO , REGIP
            )
            SELECT @ORGDIV , @DOCNUM , @DOCDT , @REMARK
                 , 'N'    , GETDATE() , @USERID , @USERIP
        END
        ELSE
        BEGIN
            UPDATE XX710T
            SET DOCDT = @DOCDT
              , REMARK = @REMARK
              , MODDT = GETDATE()
              , MODEMPNO = @USERID
              , MODIP = @USERIP
            WHERE ORGDIV = @ORGDIV
              AND DOCNUM = @DOCNUM
        END

        UPDATE A
        SET A.ITEMCD = B.ITEMCD
          , A.QTY = B.QTY
          , A.REFNUM = B.REFNUM
          , A.REMARK = B.REMARK
          , A.MODDT = GETDATE()
          , A.MODEMPNO = @USERID
          , A.MODIP = @USERIP
        FROM XX711T A
                INNER JOIN @TMPXX711T B
                        ON A.SEQ = B.SEQ
        WHERE A.ORGDIV = @ORGDIV
          AND A.DOCNUM = @DOCNUM
          AND B.GBN = 'MOD'

        DELETE A
        FROM XX711T A
                INNER JOIN @TMPXX711T B
                        ON A.SEQ = B.SEQ
        WHERE A.ORGDIV = @ORGDIV
          AND A.DOCNUM = @DOCNUM
          AND B.GBN = 'DEL'

        INSERT INTO XX711T
        (
            ORGDIV , DOCNUM  , SEQ   , ITEMCD   , QTY
          , REFNUM , REMARK  , REGDT , REGEMPNO , REGIP
        )
        SELECT @ORGDIV , @DOCNUM , A.SEQ     , A.ITEMCD  , A.QTY
             , A.REFNUM , A.REMARK , GETDATE() , @USERID  , @USERIP
        FROM @TMPXX711T A
        WHERE A.GBN = 'NEW'

        UPDATE A
        SET A.BOXCD = B.BOXCD
          , A.BOXQTY = B.BOXQTY
          , A.REFNUM = B.REFNUM
          , A.REMARK = B.REMARK
          , A.MODDT = GETDATE()
          , A.MODEMPNO = @USERID
          , A.MODIP = @USERIP
        FROM XX712T A
                INNER JOIN @TMPXX712T B
                        ON A.SEQ = B.SEQ
        WHERE A.ORGDIV = @ORGDIV
          AND A.DOCNUM = @DOCNUM
          AND B.GBN = 'MOD'

        DELETE A
        FROM XX712T A
                INNER JOIN @TMPXX712T B
                        ON A.SEQ = B.SEQ
        WHERE A.ORGDIV = @ORGDIV
          AND A.DOCNUM = @DOCNUM
          AND B.GBN = 'DEL'

        INSERT INTO XX712T
        (
            ORGDIV , DOCNUM  , SEQ   , BOXCD   , BOXQTY
          , REFNUM , REMARK  , REGDT , REGEMPNO , REGIP
        )
        SELECT @ORGDIV , @DOCNUM , A.SEQ     , A.BOXCD  , A.BOXQTY
             , A.REFNUM , A.REMARK , GETDATE() , @USERID  , @USERIP
        FROM @TMPXX712T A
        WHERE A.GBN = 'NEW'

        UPDATE A
        SET A.LOTNUM = B.LOTNUM
          , A.LOTQTY = B.LOTQTY
          , A.REFNUM = B.REFNUM
          , A.REMARK = B.REMARK
          , A.MODDT = GETDATE()
          , A.MODEMPNO = @USERID
          , A.MODIP = @USERIP
        FROM XX713T A
                INNER JOIN @TMPXX713T B
                        ON A.SEQ = B.SEQ
        WHERE A.ORGDIV = @ORGDIV
          AND A.DOCNUM = @DOCNUM
          AND B.GBN = 'MOD'

        DELETE A
        FROM XX713T A
                INNER JOIN @TMPXX713T B
                        ON A.SEQ = B.SEQ
        WHERE A.ORGDIV = @ORGDIV
          AND A.DOCNUM = @DOCNUM
          AND B.GBN = 'DEL'

        INSERT INTO XX713T
        (
            ORGDIV , DOCNUM  , SEQ   , LOTNUM   , LOTQTY
          , REFNUM , REMARK  , REGDT , REGEMPNO , REGIP
        )
        SELECT @ORGDIV , @DOCNUM , A.SEQ     , A.LOTNUM  , A.LOTQTY
             , A.REFNUM , A.REMARK , GETDATE() , @USERID  , @USERIP
        FROM @TMPXX713T A
        WHERE A.GBN = 'NEW'

        UPDATE A
        SET A.SHIPCD = B.SHIPCD
          , A.SHIPQTY = B.SHIPQTY
          , A.REFNUM = B.REFNUM
          , A.REMARK = B.REMARK
          , A.MODDT = GETDATE()
          , A.MODEMPNO = @USERID
          , A.MODIP = @USERIP
        FROM XX714T A
                INNER JOIN @TMPXX714T B
                        ON A.SEQ = B.SEQ
        WHERE A.ORGDIV = @ORGDIV
          AND A.DOCNUM = @DOCNUM
          AND B.GBN = 'MOD'

        DELETE A
        FROM XX714T A
                INNER JOIN @TMPXX714T B
                        ON A.SEQ = B.SEQ
        WHERE A.ORGDIV = @ORGDIV
          AND A.DOCNUM = @DOCNUM
          AND B.GBN = 'DEL'

        INSERT INTO XX714T
        (
            ORGDIV , DOCNUM  , SEQ   , SHIPCD   , SHIPQTY
          , REFNUM , REMARK  , REGDT , REGEMPNO , REGIP
        )
        SELECT @ORGDIV , @DOCNUM , A.SEQ     , A.SHIPCD  , A.SHIPQTY
             , A.REFNUM , A.REMARK , GETDATE() , @USERID  , @USERIP
        FROM @TMPXX714T A
        WHERE A.GBN = 'NEW'

        SELECT * FROM @TMPXX713T
    END
END
