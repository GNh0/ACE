"""ACE MCP stdio server: read-only source tools for every host (Claude Code, Codex, Antigravity).

    python -B mcp/ace_mcp.py          serve MCP on stdio (newline-delimited JSON-RPC)

Tools read files only; none connects to a database or writes outside its own cache, so the server never bypasses
the live-DB guard. Each tool lives next to its skill and also runs as a CLI there:
  pb_*            skills/pb/scripts/pb_mcp.py           PowerBuilder libraries
  sql_outline     skills/sql/scripts/sp_outline.py      stored procedure definition
  cs_outline      skills/csharp/scripts/cs_outline.py   WinForms screen (code and Designer)
  cs_field_usage  skills/csharp/scripts/cs_outline.py   where a field name is used
  contract_diff   skills/erp/scripts/contract_diff.py   screen calls vs procedure definition
"""
import json
import os
import sys

sys.dont_write_bytecode = True
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
for sub in (('pb',), ('sql',), ('csharp',), ('erp',)):
    sys.path.insert(0, os.path.join(ROOT, 'skills', *sub, 'scripts'))
import pb_mcp  # noqa: E402
import sp_outline  # noqa: E402
import cs_outline  # noqa: E402
import contract_diff  # noqa: E402

SERVER_NAME = 'ace'
SERVER_VERSION = '1.2.0'
FILE = {'type': 'string', 'description': 'Absolute path; the file is only read.'}
TOOLS = pb_mcp.TOOLS + [
    {'name': 'sql_outline',
     'description': 'Outline a stored procedure definition file (.sql) with line numbers: parameters (type, default, '
                    'OUTPUT), @WORKTYPE comparisons and the guards that reject values, transaction statements, '
                    'OPENXML sources with WITH columns and XML names, written tables, result-set SELECTs with column '
                    'names, RAISERROR/THROW, EXEC calls, OUTPUT assignments. Parsed by statement, not by line. A '
                    'file with several procedures is read for the first one (or `name`) and lists the others. Facts '
                    'only; read the cited lines before judging.',
     'inputSchema': {'type': 'object', 'properties': {
         'path': FILE, 'name': {'type': 'string', 'description': 'Procedure to read when the file holds several'}},
         'required': ['path']}},
    {'name': 'cs_outline',
     'description': 'Outline a WinForms screen with line numbers. Code file (X.cs, its X.Designer.cs is read too): '
                    'methods and property accessors, stored-procedure calls with the parameters they send resolved in '
                    'source order (inline, variable, list or array; values that may be null; the XML each carries and '
                    'the TableName set before it was built), TableName assignments, *Xml* builder calls, output '
                    'parameter reads, and arguments it could not read. A value changed where the tool cannot follow '
                    '(passed to a method, aliased, set in a branch, lambda or #if) is marked unsure or conditional. '
                    'Designer: controls with type '
                    'and parent, grid columns (FieldName, Caption, Visible), *Field* properties such as binding '
                    'fields, events, and a count of lines it did not understand. No runtime claims.',
     'inputSchema': {'type': 'object', 'properties': {'path': FILE}, 'required': ['path']}},
    {'name': 'cs_field_usage',
     'description': 'Find where a column or field name is used as a string in C# files (grid FieldName, binding '
                    'properties, row indexers, other strings), flagging hits whose case differs.',
     'inputSchema': {'type': 'object', 'properties': {
         'field': {'type': 'string', 'description': 'Column or field name, e.g. ORDQTY'},
         'paths': {'type': 'array', 'items': {'type': 'string'}, 'description': '.cs files or folders (searched recursively)'},
         'max_results': {'type': 'integer', 'default': 300}}, 'required': ['field', 'paths']}},
    {'name': 'contract_diff',
     'description': 'Compare a screen code file (X.cs) with a stored procedure definition (.sql) along the ERP '
                    'screen-procedure contract: call and transaction, parameters sent vs declared, @WORKTYPE values, '
                    'XML TableName vs OPENXML node, row states vs GBN, OPENXML WITH columns vs screen fields (and the '
                    'result columns of the SELECT procedures given as sources), OUTPUT. Static: mismatch only when '
                    'the source settles it (every argument read, nothing the tool cannot follow changes the value, '
                    'the guard is unconditional and the procedure does not reassign @WORKTYPE, the TableName is set '
                    'in the calling method on every path); anything else is check, which needs your reading; match '
                    'is static only, never proof that a save works.',
     'inputSchema': {'type': 'object', 'properties': {
         'screen': FILE, 'procedure': FILE,
         'sources': {'type': 'array', 'items': {'type': 'string'},
                     'description': 'SELECT procedure files whose result columns fill the saved tables'}},
         'required': ['screen', 'procedure']}},
]
HANDLERS = dict(pb_mcp.HANDLERS, **{
    'sql_outline': lambda a: sp_outline.outline(a['path'], a.get('name')),
    'cs_outline': lambda a: cs_outline.outline(a['path']),
    'cs_field_usage': lambda a: cs_outline.field_usage(a['field'], a['paths'], a.get('max_results') or 300),
    'contract_diff': lambda a: contract_diff.diff(a['screen'], a['procedure'], a.get('sources') or []),
})
INSTRUCTIONS = ('ACE read-only source tools: PowerBuilder libraries, stored procedure and WinForms screen outlines, '
                'screen-procedure contract comparison. They return facts with file line numbers; read the cited '
                'lines before you claim anything, and never treat a static result as a run.')


SCHEMAS = {t['name']: t['inputSchema'] for t in TOOLS}
TYPES = {'string': str, 'integer': int, 'boolean': bool, 'array': list, 'object': dict}


def check_arguments(name, args):
    """Raise ValueError unless args match the tool's input schema (required keys and JSON types)."""
    if not isinstance(args, dict):
        raise ValueError('arguments must be an object')
    schema = SCHEMAS.get(name, {})
    for key in schema.get('required', []):
        if args.get(key) is None:
            raise ValueError('missing argument %s' % key)
    for key, value in args.items():
        spec = schema.get('properties', {}).get(key)
        if spec is None or value is None:
            continue
        want = TYPES.get(spec.get('type'))
        if want and (not isinstance(value, want) or (want is int and isinstance(value, bool))):
            raise ValueError('argument %s must be %s' % (key, spec['type']))
        item = TYPES.get((spec.get('items') or {}).get('type'))
        if want is list and item and not all(isinstance(v, item) for v in value):
            raise ValueError('argument %s must be an array of %s' % (key, spec['items']['type']))
    for key in ('path', 'screen', 'procedure', 'pbl'):
        if key in args and not os.path.isfile(args[key]):
            raise FileNotFoundError('%s not found: %s' % (key, args[key]))


def call_tool(params):
    name = params.get('name')
    handler = HANDLERS.get(name) if isinstance(name, str) else None
    if handler is None:
        return None
    try:
        args = params.get('arguments') or {}
        check_arguments(name, args)
        data = handler(args)
        return {'content': [{'type': 'text', 'text': pb_mcp.compact(data)}]}
    except Exception as exc:  # a tool failure must never end the server
        if isinstance(exc, (pb_mcp.PbError, FileNotFoundError, ValueError)):
            text = str(exc)
        else:
            text = '%s: %s' % (type(exc).__name__, exc)
        return {'content': [{'type': 'text', 'text': text}], 'isError': True}


def handle(message):
    method, msg_id = message.get('method'), message.get('id')
    if msg_id is None:
        return None
    params = message.get('params')
    if params is not None and not isinstance(params, dict):
        return {'jsonrpc': '2.0', 'id': msg_id, 'error': {'code': -32602, 'message': 'params must be an object'}}
    params = params or {}
    if method == 'initialize':
        version = params.get('protocolVersion') or '2025-06-18'
        result = {'protocolVersion': version, 'capabilities': {'tools': {}},
                  'serverInfo': {'name': SERVER_NAME, 'version': SERVER_VERSION}, 'instructions': INSTRUCTIONS}
    elif method == 'ping':
        result = {}
    elif method == 'tools/list':
        result = {'tools': TOOLS}
    elif method == 'tools/call':
        result = call_tool(params)
        if result is None:
            return {'jsonrpc': '2.0', 'id': msg_id,
                    'error': {'code': -32602, 'message': 'unknown tool %r' % (params.get('name'),)}}
    else:
        return {'jsonrpc': '2.0', 'id': msg_id, 'error': {'code': -32601, 'message': 'method not found: %s' % method}}
    return {'jsonrpc': '2.0', 'id': msg_id, 'result': result}


def reply_to(raw):
    """One response line (or None) for one request line; never raises."""
    try:
        message = json.loads(raw.decode('utf-8'))
    except (ValueError, RecursionError):
        return {'jsonrpc': '2.0', 'id': None, 'error': {'code': -32700, 'message': 'parse error'}}
    if not isinstance(message, dict):
        return {'jsonrpc': '2.0', 'id': None, 'error': {'code': -32600, 'message': 'invalid request'}}
    try:
        return handle(message)
    except Exception as exc:  # isolate every request
        msg_id = message.get('id')
        if msg_id is None:
            return None
        return {'jsonrpc': '2.0', 'id': msg_id, 'error': {'code': -32603, 'message': '%s: %s' % (type(exc).__name__, exc)}}


def serve():
    stdin, stdout = sys.stdin.buffer, sys.stdout.buffer
    for raw in stdin:
        raw = raw.strip()
        if not raw:
            continue
        reply = reply_to(raw)
        if reply is not None:
            stdout.write(encode(reply) + b'\n')
            stdout.flush()


def encode(reply):
    """UTF-8 JSON line for a reply; text the client sent back (a lone surrogate) is escaped, never fatal."""
    try:
        return json.dumps(reply, ensure_ascii=False).encode('utf-8')
    except UnicodeEncodeError:
        return json.dumps(reply).encode('ascii')
    except (TypeError, ValueError, RecursionError) as exc:
        return json.dumps({'jsonrpc': '2.0', 'id': reply.get('id'),
                           'error': {'code': -32603, 'message': 'reply not serializable: %s' % exc}}).encode('ascii')


if __name__ == '__main__':
    serve()
