"""Old vs new SP comparison batch (ECC module-regression / ai-regression-testing, MIT).
The setup runs outside test transactions: declarations and reads only. @PROC is replaced in
each case. Use variables or literals as EXEC arguments and reserve @V_ for batch locals.
"""
import argparse
import base64
import gzip
import io
import json
import os
import re
import sys

sys.dont_write_bytecode = True
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from ace_lang import read_sql  # noqa: E402


def temp_body(text, sp):
    short = sp.replace('[', '').replace(']', '').split('.')[-1]
    tmp = '#ACE_%s_NEW' % re.sub(r'\W', '_', short)[:100]
    pat = re.compile(r'\b(CREATE|ALTER)(\s+OR\s+ALTER)?\s+PROC(EDURE)?\s+[\w\[\]\.]+', re.I)
    if not pat.search(text):
        raise ValueError('CREATE/ALTER PROCEDURE not found in the new definition')
    return pat.sub('CREATE PROCEDURE ' + tmp, text, count=1), tmp


def encode(text):
    return base64.b64encode(gzip.compress(text.encode('utf-16-le'))).decode('ascii')


def lit(s):
    return "N'" + s.replace("'", "''") + "'"


def build(sp, new_text, spec):
    body, tmp = temp_body(new_text.replace('\r\n', '\n'), sp)
    out = [f"""SET NOCOUNT ON;
IF OBJECT_ID('tempdb..{tmp}') IS NOT NULL DROP PROCEDURE {tmp};
DECLARE @V_B64 VARCHAR(MAX) = '{encode(body)}';
DECLARE @V_NEWSP NVARCHAR(MAX) = CAST(DECOMPRESS(CAST('' AS XML).value('xs:base64Binary(sql:variable("@V_B64"))', 'VARBINARY(MAX)')) AS NVARCHAR(MAX));
EXEC (@V_NEWSP);
DECLARE @V_R TABLE (PROCNM NVARCHAR(200), TEST NVARCHAR(100), VAL NVARCHAR(MAX));
DECLARE @V_PROC NVARCHAR(200), @V_I INT = 1, @V_SNAP NVARCHAR(MAX);""",
           spec.get('setup', '').strip(),
           f"""WHILE @V_I <= 2
BEGIN
    SET @V_PROC = CASE WHEN @V_I = 1 THEN {lit(sp)} ELSE {lit(tmp)} END;"""]
    for c in spec['cases']:
        sql = re.sub(r'@PROC\b', '@V_PROC', c['sql']).strip()
        snap = c.get('snapshot', "SELECT 'NO SNAPSHOT'").strip().rstrip(';')
        name = lit(c['name'])
        out.append(f"""    -- {c['name']}
    BEGIN TRAN;
    BEGIN TRY
        {sql}
        IF @@TRANCOUNT = 0 RAISERROR('LOST TRAN: the procedure rolled back the test transaction', 16, 1);
        SET @V_SNAP = ({snap});
        INSERT INTO @V_R VALUES (@V_PROC, {name}, ISNULL(@V_SNAP, 'NO ROWS'));
    END TRY
    BEGIN CATCH
        INSERT INTO @V_R VALUES (@V_PROC, {name}, 'ERR ' + ERROR_MESSAGE());
    END CATCH
    IF @@TRANCOUNT > 0 ROLLBACK;""")
    out.append(f"""    SET @V_I += 1;
END
DROP PROCEDURE {tmp};
SELECT O.TEST
     , CASE WHEN N.VAL IS NULL THEN 'MISSING'
            WHEN O.VAL = 'NO SNAPSHOT' THEN 'NO SNAPSHOT'
            WHEN O.VAL LIKE 'ERR %' AND O.VAL = N.VAL THEN 'SAME ERROR'
            WHEN O.VAL = N.VAL THEN 'SAME' ELSE 'DIFF' END AS CMP
     , LEFT(O.VAL, 900) AS OLD_VAL
     , CASE WHEN O.VAL = N.VAL THEN '' ELSE LEFT(N.VAL, 900) END AS NEW_VAL
     , @@TRANCOUNT AS TRANCNT
FROM @V_R O
        LEFT JOIN @V_R N
               ON N.TEST = O.TEST
              AND N.PROCNM = {lit(tmp)}
WHERE O.PROCNM = {lit(sp)};""")
    return '\n'.join(x for x in out if x != '')


def main(argv=None):
    ap = argparse.ArgumentParser(description='old vs new SP comparison batch')
    ap.add_argument('--sp', required=True, help='current procedure, e.g. dbo.sp_XM200150_SAVE')
    ap.add_argument('--new', required=True, help='file with the new CREATE/ALTER PROCEDURE')
    ap.add_argument('--cases', required=True)
    ap.add_argument('--out')
    a = ap.parse_args(argv)
    spec = json.load(io.open(a.cases, encoding='utf-8-sig'))
    sql = build(a.sp, read_sql(a.new), spec)
    if a.out:
        io.open(a.out, 'w', encoding='utf-8').write(sql + '\n')
        print('written: %s (%d chars, %d cases)' % (a.out, len(sql), len(spec['cases'])))
    else:
        sys.stdout.reconfigure(encoding='utf-8') if hasattr(sys.stdout, 'reconfigure') else None
        print(sql)
    return 0


if __name__ == '__main__':
    sys.exit(main())
