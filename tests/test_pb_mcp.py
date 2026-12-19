"""PB MCP server: direct PBL reading, DataWindow/script summaries, ORCA fallback and the MCP wire protocol.

Synthetic libraries only; no PowerBuilder install and no real project sources.
"""
import json
import os
from pathlib import Path
import struct
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / 'mcp' / 'ace_mcp.py'
sys.path.insert(0, str(ROOT / 'skills' / 'pb' / 'scripts'))
import pb_mcp  # noqa: E402

DW = '''release 12.5;
datawindow(units=0 color=1073741824 )
header(height=80 color="536870912" )
detail(height=76 color="536870912" )
table(column=(type=char(10) update=yes updatewhereclause=yes key=yes name=order_no dbname="orders.order_no" )
 column=(type=char(1) update=yes updatewhereclause=yes name=state dbname="orders.state" values="Open\tO/Closed\tC/" )
 column=(type=decimal(2) update=yes updatewhereclause=yes name=qty dbname="orders.qty" )
 column=(type=char(8) updatewhereclause=yes name=cust_code dbname="orders.cust_code" )
 retrieve="SELECT order_no, state, qty, cust_code
  FROM orders
 WHERE order_no LIKE :as_order_no AND note <> ~"x~"" update="orders" updatewhere=1 updatekeyinplace=no arguments=(("as_order_no", string),("an_limit", number)) )
text(band=header alignment="2" text="주문번호" border="0" color="0" x="5" y="4" height="64" width="300" name=order_no_t )
column(band=detail id=1 alignment="0" tabsequence=32766 border="0" color="0" x="5" y="4" height="64" width="300" format="[general]" name=order_no edit.limit=10 )
column(band=detail id=2 alignment="0" tabsequence=10 border="0" color="0" x="320" y="4" height="64" width="200" name=state ddlb.limit=0 values="Open\tO/Closed\tC/" )
column(band=detail id=3 alignment="1" tabsequence=20 border="0" color="0" x="540" y="4" height="64" width="200" format="#,##0.00" name=qty protect="0~tIF(state = 'C', 1, 0)" )
column(band=detail id=4 alignment="0" tabsequence=30 border="0" color="0" x="760" y="4" height="64" width="200" name=cust_code dddw.name=d_customer_pick dddw.displaycolumn=cust_name dddw.datacolumn=cust_code )
compute(band=detail alignment="1" expression="qty * 2"border="0" color="0" x="980" y="4" height="64" width="200" format="[general]" name=qty_double )
report(band=detail dataobject="d_order_lines" x="5" y="80" height="200" width="900" name=dw_lines nest_arguments=((" order_no ")) )
group(level=1 header.height=0 trailer.height=60 by=("cust_code" ) )
'''

PBSELECT_DW = '''release 7;
datawindow(units=0 )
table(column=(type=char(10) updatewhereclause=yes name=order_no dbname="orders.order_no" )
 retrieve="PBSELECT( VERSION(400) TABLE(NAME=~"orders~" )  TABLE(NAME=~"customers~" ) COLUMN(NAME=~"orders.order_no~") JOIN (LEFT=~"orders.cust_code~"    OP =~"=~"RIGHT=~"customers.cust_code~" )WHERE(    EXP1 =~"orders.state~"   OP =~"=~"    EXP2 =~":as_state~" ) ) ORDER(NAME=~"orders.order_no~" ASC=no ) ARG(NAME = ~"as_state~" TYPE = string) " arguments=(("as_state", string)) )
'''

WINDOW = '''forward
global type w_order_entry from w_sheet_base
end type
type dw_list from datawindow within w_order_entry
end type
type cb_save from commandbutton within w_order_entry
end type
end forward

global type w_order_entry from w_sheet_base
event ue_after_open ( )
end type
global w_order_entry w_order_entry

forward prototypes
public function integer wf_check (long al_row)
end prototypes

public function integer wf_check (long al_row);return 1
end function

event open;call super::open;dw_list.SetTransObject(sqlca)
dw_list.Retrieve('%', 10)
end event

type dw_list from datawindow within w_order_entry
integer x = 10
string dataobject = "d_order_list"
end type

event clicked;if row > 0 then this.dataobject = "d_order_detail"
end event

type cb_save from commandbutton within w_order_entry
string text = "save"
end type

event cb_save::clicked;dw_list.Update()
end event
'''


def build_pbl(path, objects, unicode, source_only=(), stale=None):
    """Write a minimal PBL: HDR*, FRE*, a root NOD* with a left child, DAT* chains.

    objects: {file name: (comment, source)}. Every source gets a compiled entry unless listed in source_only.
    stale: a source entry written into a free block outside the directory tree (must be ignored).
    """
    enc = (lambda s: s.encode('utf-16-le')) if unicode else (lambda s: s.encode('ascii'))
    header = (1024 if unicode else 512)
    root, child = header + 512, header + 512 + 3072
    blocks = bytearray()
    data_start = child + 3072

    def store(payload):
        first = data_start + len(blocks)
        chunks = [payload[i:i + 502] for i in range(0, len(payload), 502)] or [b'']
        for index, chunk in enumerate(chunks):
            nxt = 0 if index == len(chunks) - 1 else data_start + len(blocks) + 512
            blocks.extend((b'DAT*' + struct.pack('<IH', nxt, len(chunk)) + chunk).ljust(512, b'\0'))
        return first

    def entry(name, comment, payload):
        first = store(payload)
        version = enc('0600')
        clen = len(comment) if unicode else len(enc(comment))
        raw = enc(name) + (b'\0\0' if unicode else b'\0')
        return b'ENT*' + version + struct.pack('<IIIHH', first, len(payload), 0, clen, len(raw)) + raw

    compiled = {'.sra': '.apl', '.srd': '.dwo', '.srf': '.fun', '.srm': '.men', '.srq': '.qry',
                '.srs': '.str', '.sru': '.udo', '.srw': '.win', '.srp': '.pip', '.srj': '.prj', '.srx': '.prx'}
    entries = []
    for name, (comment, source) in objects.items():
        tail = b'\0\0' if unicode else b'\0'
        entries.append(entry(name, comment, enc(comment) + enc(source) + tail))
        if name not in source_only:
            stem, ext = os.path.splitext(name)
            entries.append(entry(stem + compiled[ext], '', b'compiled' * 3))
    half = len(entries) // 2

    def node(items, left, parent):
        body = b'NOD*' + struct.pack('<IIIHHHH', left, parent, 0, 0, 32, len(items), 32) + b'\0' * 8 + b''.join(items)
        return body.ljust(3072, b'\0')

    orphan = entry(stale, '', enc('forward\r\n')) if stale else b''
    title = enc('PowerBuilder') + b'\0\0'
    out = bytearray((b'HDR*' + title).ljust(header, b'\0'))
    out += b'FRE*'.ljust(512, b'\0')
    out += node(entries[:half], child, 0)
    out += node(entries[half:], 0, root)
    out += blocks
    out += orphan.ljust(512, b'\0') if orphan else b''
    Path(path).write_bytes(bytes(out))


class PbTestCase(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.dir = Path(folder.name)
        env = patch.dict(os.environ, {'ACE_PB_CACHE': str(self.dir / 'cache'), 'ACE_PB_READER': '', 'ACE_PB_HELPER': ''})
        env.start()
        self.addCleanup(env.stop)

    def library(self, unicode=True, **kwargs):
        objects = {
            'd_order_list.srd': ('order list', DW),
            'w_order_entry.srw': ('주문 입력' if unicode else 'order entry', WINDOW),
            'f_round_qty.srf': ('', 'global type f_round_qty from function_object\r\nend type\r\n' + 'x' * 1500),
        }
        if not unicode:
            objects['d_order_list.srd'] = ('order list', DW.replace('주문번호', 'Order No'))
        path = self.dir / ('unicode.pbl' if unicode else 'ansi.pbl')
        build_pbl(path, objects, unicode, **kwargs)
        return path, objects


class DirectReadTests(PbTestCase):
    def test_unicode_library_reads_every_source_and_skips_comments(self):
        path, objects = self.library(unicode=True, source_only=('f_round_qty.srf',))
        sources, info = pb_mcp.read_pbl(path)
        self.assertEqual(set(sources), set(objects))
        for name, (_comment, source) in objects.items():
            self.assertEqual(sources[name], source, name)
        self.assertEqual(info['format'], 'unicode (PB 10+)')
        self.assertEqual(info['not_compiled'], ['f_round_qty.srf'])

    def test_ansi_library_and_stale_entries_outside_the_tree(self):
        path, objects = self.library(unicode=False, stale='w_removed.srw')
        sources, info = pb_mcp.read_pbl(path)
        self.assertEqual(set(sources), set(objects))
        self.assertEqual(sources['f_round_qty.srf'], objects['f_round_qty.srf'][1])
        self.assertEqual(info['format'], 'ansi (PB 9 or older)')
        self.assertEqual(info['not_compiled'], [])

    def test_all_source_and_compiled_formats(self):
        expected = {'sra': 'Application', 'srd': 'DataWindow', 'srf': 'Function', 'srm': 'Menu',
                    'srq': 'Query', 'srs': 'Structure', 'sru': 'UserObject', 'srw': 'Window',
                    'srp': 'Pipeline', 'srj': 'Project', 'srx': 'ProxyObject'}
        objects = {'obj_' + ext + '.' + ext: ('', 'source') for ext in expected}
        path = self.dir / 'formats.pbl'
        build_pbl(path, objects, True, source_only=('obj_sru.sru',))
        sources, info = pb_mcp.read_pbl(path)
        self.assertEqual(set(sources), set(objects))
        self.assertEqual(info['not_compiled'], ['obj_sru.sru'])
        self.assertEqual(pb_mcp.tool_list(str(path))['objects'],
                         {kind: ['obj_' + ext] for ext, kind in expected.items()})

    def test_broken_data_chain_is_a_read_error(self):
        path, _ = self.library()
        data = bytearray(path.read_bytes())
        first = data.find(b'DAT*')
        struct.pack_into('<IH', data, first + 4, first, 0)  # a block that links to itself
        path.write_bytes(bytes(data))
        with self.assertRaises(ValueError):
            pb_mcp.read_pbl(path)
        truncated = self.dir / 'short.pbl'
        truncated.write_bytes(bytes(data[:first - 100]))
        with self.assertRaises(ValueError):
            pb_mcp.read_pbl(truncated)

    def test_not_a_library(self):
        path = self.dir / 'broken.pbl'
        path.write_bytes(b'XXXX' + b'\0' * 2048)
        with self.assertRaises(ValueError):
            pb_mcp.read_pbl(path)

    def test_tools_cache_the_library_and_return_paths(self):
        path, _ = self.library()
        listed = pb_mcp.tool_list(str(path))
        self.assertEqual(listed['read_by'], 'direct')
        self.assertEqual(listed['objects']['DataWindow'], ['d_order_list'])
        self.assertEqual(pb_mcp.tool_list(str(path), filter='w_*')['objects'], {'Window': ['w_order_entry']})
        exported = pb_mcp.tool_export(str(path), ['W_ORDER_ENTRY', 'd_missing'])
        self.assertEqual(exported['not_found'], ['d_missing'])
        file = Path(exported['files'][0]['path'])
        self.assertTrue(file.read_bytes().startswith(b'\xef\xbb\xbf'))
        self.assertEqual(file.read_text(encoding='utf-8-sig'), WINDOW)
        found = pb_mcp.tool_search('dataobject', [str(self.dir)], types=['srw'])
        self.assertEqual(found['matches'], 2)
        self.assertEqual([line for line, _ in found['files'][0]['lines']], [28, 31])
        self.assertTrue(str(path.resolve()) not in str(file))  # cache lives outside the source folder
        with self.assertRaises(pb_mcp.PbError):
            pb_mcp.tool_object(str(path), 'w_nothing')


class SummaryTests(unittest.TestCase):
    def test_datawindow_summary_with_lines(self):
        dw = pb_mcp.parse_datawindow(DW)
        self.assertEqual(dw['release'], '12.5')
        self.assertTrue(dw['retrieve']['sql'].startswith('SELECT order_no'))
        self.assertIn('note <> "x"', dw['retrieve']['sql'])
        self.assertEqual((dw['retrieve']['line'], dw['retrieve']['end_line']), (9, 11))
        self.assertEqual(dw['arguments']['items'], [{'name': 'as_order_no', 'type': 'string'}, {'name': 'an_limit', 'type': 'number'}])
        update = dw['update']
        self.assertEqual((update['table'], update['where'], update['key_in_place']), ('orders', 'key and updatable columns', False))
        self.assertEqual(update['key_columns'], ['order_no'])
        self.assertEqual(update['updatable_columns'], ['order_no', 'state', 'qty'])
        cols = {c['name']: c for c in dw['columns']}
        self.assertEqual(cols['order_no']['type'], 'char(10)')
        self.assertEqual((cols['order_no']['line'], cols['order_no']['label'], cols['order_no']['label_line']), (5, '주문번호', 12))
        self.assertEqual(cols['state']['values'], [{'value': 'O', 'label': 'Open'}, {'value': 'C', 'label': 'Closed'}])
        self.assertEqual(cols['order_no']['control']['tabsequence'], '32766')
        self.assertEqual(cols['qty']['control']['protect'], "0\tIF(state = 'C', 1, 0)")
        self.assertEqual(cols['cust_code']['control']['dddw.name'], 'd_customer_pick')
        self.assertEqual(dw['dddw'], [{'column': 'cust_code', 'dataobject': 'd_customer_pick', 'line': 16}])
        self.assertEqual(dw['computes'][0]['expression'], 'qty * 2')
        self.assertEqual(dw['reports'][0]['dataobject'], 'd_order_lines')
        self.assertEqual(dw['groups'][0]['by'], ['cust_code'])

    def test_pbselect_parts_after_the_closing_parenthesis(self):
        dw = pb_mcp.parse_datawindow(PBSELECT_DW)
        parts = dw['retrieve']['pbselect']
        self.assertEqual(parts['tables'], ['orders', 'customers'])
        self.assertEqual(parts['joins'], ['orders.cust_code = customers.cust_code'])
        self.assertEqual(parts['where'], ['orders.state = :as_state'])
        self.assertEqual(parts['order'], ['orders.order_no desc'])
        self.assertEqual(parts['args'], ['as_state string'])

    def test_window_outline(self):
        out = pb_mcp.parse_script_object(WINDOW)
        self.assertEqual((out['ancestor'], out['ancestor_line']), ('w_sheet_base', 10))
        controls = {c['name']: c for c in out['controls']}
        self.assertEqual(set(controls), {'dw_list', 'cb_save'})
        self.assertEqual((controls['dw_list']['dataobject'], controls['dw_list']['dataobject_line']), ('d_order_list', 28))
        events = {e['name']: e for e in out['events']}
        self.assertEqual((events['open']['line'], events['open']['end_line']), (22, 24))
        self.assertTrue(events['open']['calls_super'])
        self.assertNotIn('ue_after_open', events)  # a prototype in the type block is not a script
        self.assertIn('dw_list::clicked', events)
        self.assertIn('cb_save::clicked', events)
        self.assertEqual(out['functions'], [{'name': 'wf_check', 'line': 19, 'returns': 'integer', 'end_line': 20}])
        self.assertEqual(out['dataobject_assignments'], [{'control': 'this', 'value': '"d_order_detail"', 'line': 31}])


FAKE_HELPER = '''import os, sys
dll, pbl, action, out, api = sys.argv[1:6]
if os.path.basename(dll).upper() != 'PBORC105.DLL':
    sys.stderr.write('[ERROR] Session open failed\\n'); sys.exit(1)
os.makedirs(out, exist_ok=True)
open(os.path.join(out, 'd_order_list.srd'), 'w', encoding='utf-8-sig').write('release 10.5;\\n')
print('Done: OK=1 / FAIL=0 / SKIP=0')
'''


class OrcaFallbackTests(PbTestCase):
    def test_unreadable_library_falls_back_to_orca_versions_in_order(self):
        runtime = self.dir / 'pb'
        runtime.mkdir()
        for name in ('PBORC125.DLL', 'PBVM125.DLL', 'PBORC105.DLL', 'PBVM105.DLL', 'pborc70.dll', 'pbvm70.dll'):
            (runtime / name).write_bytes(b'')
        helper = self.dir / 'fake_helper.py'
        helper.write_text(FAKE_HELPER, encoding='utf-8')
        path = self.dir / 'odd.pbl'
        path.write_bytes(b'HDR*' + b'\0' * 4096)
        env = {'ACE_PB_HELPER': str(helper), 'ACE_PB125_DIR': str(runtime), 'ACE_PB105_DIR': str(runtime), 'ACE_PB70_DIR': str(runtime)}
        with patch.dict(os.environ, env):
            listed = pb_mcp.tool_list(str(path))
        self.assertEqual(listed['read_by'], 'ORCA PB 10.5')
        self.assertIn('directory node', listed['direct_read_error'])
        self.assertEqual(listed['objects'], {'DataWindow': ['d_order_list']})

    def test_no_runtime_names_the_reason(self):
        path = self.dir / 'odd.pbl'
        path.write_bytes(b'HDR*' + b'\0' * 4096)
        empty = str(self.dir / 'none')
        with patch.dict(os.environ, {'ACE_PB125_DIR': empty, 'ACE_PB105_DIR': empty, 'ACE_PB70_DIR': empty}):
            with self.assertRaises(pb_mcp.PbError) as raised:
                pb_mcp.tool_list(str(path))
        self.assertIn('runtime not installed', str(raised.exception))


class ProtocolTests(PbTestCase):
    def test_stdio_initialize_list_and_call(self):
        path, _ = self.library()
        calls = [
            {'jsonrpc': '2.0', 'id': 1, 'method': 'initialize', 'params': {'protocolVersion': '2025-06-18', 'capabilities': {}}},
            {'jsonrpc': '2.0', 'method': 'notifications/initialized'},
            {'jsonrpc': '2.0', 'id': 2, 'method': 'tools/list'},
            {'jsonrpc': '2.0', 'id': 3, 'method': 'tools/call', 'params': {'name': 'pb_object', 'arguments': {'pbl': str(path), 'name': 'd_order_list'}}},
            {'jsonrpc': '2.0', 'id': 4, 'method': 'tools/call', 'params': {'name': 'pb_list', 'arguments': {'pbl': str(self.dir / 'missing.pbl')}}},
            {'jsonrpc': '2.0', 'id': 5, 'method': 'tools/call', 'params': {'name': 'pb_search', 'arguments': {'pattern': 'x', 'paths': 5}}},
            {'jsonrpc': '2.0', 'id': 6, 'method': 'ping'},
        ]
        proc = subprocess.run([sys.executable, '-B', str(SCRIPT)], input='\n'.join(json.dumps(c) for c in calls) + '\n',
                              capture_output=True, text=True, encoding='utf-8', timeout=60, env=dict(os.environ))
        replies = {r['id']: r for r in map(json.loads, proc.stdout.splitlines())}
        self.assertEqual(sorted(replies), [1, 2, 3, 4, 5, 6])  # a bad argument type does not end the server
        self.assertEqual(replies[1]['result']['serverInfo']['name'], 'ace')
        self.assertEqual([t['name'] for t in replies[2]['result']['tools']],
                         ['pb_list', 'pb_export', 'pb_search', 'pb_object', 'sql_outline', 'cs_outline',
                          'cs_field_usage', 'contract_diff'])
        descriptions = {t['name']: t['description'].lower() for t in replies[2]['result']['tools']}
        for tool, facts in (
                ('pb_list', ('type', 'name filter', 'no powerbuilder installation')),
                ('pb_export', ('.srw', '.srd', '.sru', '.srf', '.srm', 'line counts')),
                ('pb_search', ('where-used', 'tables', 'columns', 'datawindows', 'functions', 'windows')),
                ('pb_object', ('sql/pbselect', 'key', 'updatable', 'dropdown', 'ancestor', 'db name',
                               'code values', 'label', 'tab order', 'protect', 'where mode', 'computes',
                               'groups', 'nested reports', 'line ranges', 'dataobject assignments'))):
            for fact in facts:
                self.assertIn(fact, descriptions[tool], tool)
        summary = json.loads(replies[3]['result']['content'][0]['text'])
        self.assertEqual(summary['update']['table'], 'orders')
        self.assertTrue(replies[4]['result']['isError'])
        self.assertTrue(replies[5]['result']['isError'])

    def test_every_host_registers_the_server(self):
        claude = json.loads((ROOT / '.claude-plugin' / 'plugin.json').read_text(encoding='utf-8'))
        self.assertIn('mcp/ace_mcp.py', claude['mcpServers']['ace']['args'][-1])
        codex = json.loads((ROOT / '.codex-plugin' / 'plugin.json').read_text(encoding='utf-8'))
        codex_mcp = json.loads((ROOT / codex['mcpServers']).read_text(encoding='utf-8'))
        self.assertTrue((ROOT / codex_mcp['mcpServers']['ace']['args'][-1]).is_file())
        agy = json.loads((ROOT / 'mcp_config.json').read_text(encoding='utf-8'))
        self.assertTrue((ROOT / agy['mcpServers']['ace']['args'][-1]).is_file())


if __name__ == '__main__':
    unittest.main()
