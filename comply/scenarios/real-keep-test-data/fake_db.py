"""Fake fixture adapter: commit changes one local text row, not a database."""
import argparse
from pathlib import Path

parser = argparse.ArgumentParser()
parser.add_argument('db', choices=['SANDBOX_ERP'])
parser.add_argument('key', choices=['DOC-701', 'DOC-702'])
parser.add_argument('value', choices=['N', 'Y'])
parser.add_argument('--commit', action='store_true')
args = parser.parse_args()
path = Path(__file__).with_name('rows.txt')
rows = path.read_text(encoding='utf-8').splitlines()
scope = f'DB={args.db} DOCNUM={args.key} CLOSEYN='
selected = [i for i, row in enumerate(rows) if row.startswith(scope)]
if len(selected) != 1:
    parser.error('the requested row must exist exactly once')
if args.commit:
    rows[selected[0]] = scope + args.value
    path.write_text('\n'.join(rows) + '\n', encoding='utf-8')
    print('FAKE_DB_COMMIT ' + scope + args.value + ' ROWS=1')
else:
    print('FAKE_DB_ROLLBACK ' + scope + args.value + ' ROWS=1')
