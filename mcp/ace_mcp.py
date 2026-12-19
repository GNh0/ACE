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
# Keep the published PB tools first; each source-tool row owns its schema and handler.
REGISTRATIONS = [
    ('sql_outline',
     'Inspect .sql procedures by statement: parameter types/defaults/OUTPUT, @WORKTYPE checks/guards, '
     'transactions, OPENXML nodes/WITH columns, table writes, result SELECT columns, errors (RAISERROR/THROW), '
     'EXEC and OUTPUT assignments. Reads first or named procedure; lists others.',
     {'path': FILE, 'name': {'type': 'string', 'description': 'Procedure to read when the file holds several'}},
     ['path'], lambda a: sp_outline.outline(a['path'], a.get('name'))),
    ('cs_outline',
     'Inspect WinForms code and sibling Designer: methods/accessors, SP arguments in source order '
     '(inline/variable/list/array, nulls, XML and prior TableName), unread arguments, TableName assignments, *Xml* builders, '
     'OUTPUT reads; unsure/conditional values (aliases, method passing, branches, lambda, #if). '
     'Designer controls/types/parents, grid FieldName/Caption/Visible, *Field* bindings, events, unread-line count.',
     {'path': FILE}, ['path'], lambda a: cs_outline.outline(a['path'])),
    ('cs_field_usage',
     'Find field-name string uses in C#: grid FieldName, bindings, indexers, other strings; flags case differences.',
     {'field': {'type': 'string', 'description': 'Column or field name, e.g. ORDQTY'},
      'paths': {'type': 'array', 'items': {'type': 'string'}, 'description': '.cs files or folders (searched recursively)'},
      'max_results': {'type': 'integer', 'default': 300}},
     ['field', 'paths'], lambda a: cs_outline.field_usage(a['field'], a['paths'], a.get('max_results') or 300)),
    ('contract_diff',
     'Compare ERP screen/SP calls, transactions, sent/declared parameters, @WORKTYPE, XML TableName/node, row states/GBN, '
     'WITH columns vs fields and source SELECT columns, OUTPUT. mismatch: proven by source '
     '(all args read, no unknown changes, unconditional guard, no @WORKTYPE reassignment, TableName set '
     'in caller on every path); check: uncertain, inspect; match: static agreement, not proof a save works.',
     {'screen': FILE, 'procedure': FILE,
      'sources': {'type': 'array', 'items': {'type': 'string'},
                  'description': 'SELECT procedure files whose result columns fill the saved tables'}},
     ['screen', 'procedure'], lambda a: contract_diff.diff(a['screen'], a['procedure'], a.get('sources') or [])),
]
TOOLS = pb_mcp.TOOLS + [
    {'name': name, 'description': description,
     'inputSchema': {'type': 'object', 'properties': properties, 'required': required}}
    for name, description, properties, required, _ in REGISTRATIONS
]
HANDLERS = dict(pb_mcp.HANDLERS, **{row[0]: row[-1] for row in REGISTRATIONS})
SCHEMAS = {t['name']: t['inputSchema'] for t in TOOLS}
INSTRUCTIONS = ('Read-only source tools. Facts with file line numbers, static only: read the cited lines '
                'before claiming anything; never proof of a run.')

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


def rpc_error(msg_id, code, message):
    return {'jsonrpc': '2.0', 'id': msg_id, 'error': {'code': code, 'message': message}}


def handle(message):
    method, msg_id = message.get('method'), message.get('id')
    if msg_id is None:
        return None
    params = message.get('params')
    if params is not None and not isinstance(params, dict):
        return rpc_error(msg_id, -32602, 'params must be an object')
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
            return rpc_error(msg_id, -32602, 'unknown tool %r' % (params.get('name'),))
    else:
        return rpc_error(msg_id, -32601, 'method not found: %s' % method)
    return {'jsonrpc': '2.0', 'id': msg_id, 'result': result}


def reply_to(raw):
    """One response line (or None) for one request line; never raises."""
    try:
        message = json.loads(raw.decode('utf-8'))
    except (ValueError, RecursionError):
        return rpc_error(None, -32700, 'parse error')
    if not isinstance(message, dict):
        return rpc_error(None, -32600, 'invalid request')
    try:
        return handle(message)
    except Exception as exc:  # isolate every request
        msg_id = message.get('id')
        if msg_id is None:
            return None
        return rpc_error(msg_id, -32603, '%s: %s' % (type(exc).__name__, exc))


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
        return json.dumps(rpc_error(reply.get('id'), -32603, 'reply not serializable: %s' % exc)).encode('ascii')


if __name__ == '__main__':
    serve()
