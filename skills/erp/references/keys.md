# Composite document keys

When an existing screen depends on another name or form (`GridRowIndex`, `Contains` on `PURKEY`/`ORDKEY`/`PORKEY`/`REQKEY`, `@KEYCODE`), keep the screen's.

## Families

| Family | Header key | Detail key |
| --- | --- | --- |
| Receipts, issues, results (`XM200T/XM210T`, `XS200T/XS210T`, `XP210T`) | `RECDT-SEQ1` | `RECDT-SEQ1-SEQ2` |
| Purchase order (`XX100T/XX110T`) | `PURNUM-PURSEQ1` | `PURNUM-PURSEQ1-PURSEQ2` |
| Sales order (`XS100T/XS110T`) | `ORDNUM` | `ORDNUM-ORDSEQ` (some 3 parts) |
| Request, shipping (`XM090T`, `XS150T/XS160T`) | `REQNUM` | `REQNUM-REQSEQ` |

A family can differ per project (`PURNUM` may already be `PURDT-seq`, with detail key `PURNUM-PURSEQ2`): check the tables and `<profile>/projects/<PROJECT>.md`.

## Build and name

| Case | Write | Not | Enf |
| --- | --- | --- | --- |
| Joining document parts | `'-'` only: `A.RECDT + '-' + CONVERT(VARCHAR(10), A.SEQ1) AS PRODNUM` | another separator; `CAST`, `FORMAT`, `CONCAT`, spaces, zero padding (numbering only), `CONVERT(VARCHAR, …)` without length | |
| Parts | returned as columns too; a detail key has every detail part, in the parts and order the screen compares (`strPURs.Contains(PURKEY)`) and same-output siblings use | fewer parts than the row's level | |
| Optional referenced number | `(CASE WHEN ISNULL(A.ORDNUM, '') = '' THEN '' ELSE A.ORDNUM + '-' + CONVERT(VARCHAR(10), A.ORDSEQ) END) AS ORDNUMS` | wrapping the row's own key | |
| Non-document grouping key | `'\|'` only: `A.CUSTCD + '\|' + A.AMTUNIT AS KEYCODE` | `'\|'` in document keys; parts with no separator | |
| Row's own key | `KEYCODE` (header list: header parts; detail list: all detail parts) | new `<FAMILY>KEY` names | |
| Referenced document number | `<FAMILY>NUMS` (`ORDNUMS`, `PURNUMS`, `REQNUMS`) beside `KEYCODE` | one expression under two names (`PORKEY` and `ORDNUMS`) | |
| Header and detail key in one result | header by family (`PRODNUM` = `RECDT-SEQ1`), detail `KEYCODE` | | |
| SAVE refocus key | `@OUTPUT` with the same expression | | |

## Split

`F_SPLIT_KEY` returns `CODE`, `SEQ1`, `SEQ2` (at most 3 parts; non-numeric SEQ part → NULL; no `'-'` → `CODE` NULL; one hyphen → `SEQ2` NULL). JOIN on every part the key has.

```sql
DELETE A
FROM STOCK_OUT A
        INNER JOIN (
                    SELECT T.GBN
                         , T1.CODE
                         , T1.SEQ1
                         , T1.SEQ2
                    FROM @TMP_LIST T
                            CROSS APPLY DBO.F_SPLIT_KEY(T.KEYCODE) T1
                   ) B
                   ON A.RECDT = B.CODE
                   AND A.SEQ1 = B.SEQ1
                   AND A.SEQ2 = B.SEQ2
WHERE A.ORGDIV = @ORGDIV
  AND B.GBN = 'DEL';
```

- An argument: `CROSS APPLY DBO.F_SPLIT_KEY(@KEYCODE) K`, then `A.RECDT = K.CODE AND A.SEQ1 = K.SEQ1 AND A.SEQ2 = K.SEQ2`. A 1-part key compares directly (`A.ORDNUM = @KEYCODE`).
- Several keys in one argument: `FROM DBO.SPLITTABLENVARCHAR(@KEYCODE, '|') T CROSS APPLY DBO.F_SPLIT_KEY(T.VALUE) T1`.
- Stored composite columns (`PRODNUM`, `REFKEYCODE`, `REQNUM`) split the same way, then join on parts.
- Never `LEFT`/`CHARINDEX`/`SUBSTRING`, a join on a concatenation (`T.PRODNUM = T1.CODE + '-' + …`) or an argument compared to one (`@KEYCODE = A.CUSTCD + '|' + A.AMTUNIT`).

## Grid and screen

- The combined key is the visible column with a business caption (입고번호, 발주번호, 수주번호, 관리번호): `Caption`, `FieldName = "KEYCODE"`, `Visible = true`, `VisibleIndex`. Part columns exist in the view with no `Visible`/`VisibleIndex` lines (not `Visible = false`) and `Caption` = `FieldName`. Some grids use the key only as a hidden row id or show a line number: follow the sibling. A detail line number (`SEQ2`, `PURSEQ2`) may show as "순번".
- Pass the focused row's `dr["KEYCODE"]` as a `string` to `@KEYCODE` (`QuerySP(SelectType.DETAIL, dr["KEYCODE"].ToString())`, then check the `DataSet` for null and no tables before `Tables[0]`); after a save refocus from `@OUTPUT` as in [behaviors](behaviors.md) (key after save).
- A row copied to another grid takes the parts and the combined key.
- Never split a key in C# (`Split('-')`); the SP splits it.
