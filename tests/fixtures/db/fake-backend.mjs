// Create only in the per-test runtime folder. No SQL package or real connection.
import fs from "node:fs";
import path from "node:path";
import { pathToFileURL } from "node:url";

const dir = process.argv[2];
function write(name, content) {
    const file = path.join(dir, name);
    fs.mkdirSync(path.dirname(file), { recursive: true });
    fs.writeFileSync(file, content);
}

write("vendor/mssql-mcp/package.json", '{"type":"module"}');
write("vendor/mssql-mcp/dist/src/server.js", [
    "export const createServer = () => ({ connect: async () => {}, close: async () => {} });",
].join("\n"));
write("vendor/mssql-mcp/dist/src/config.js", "export const loadConfigFromEnv = () => ({});");
write("vendor/mssql-mcp/dist/src/db/connection.js", [
    "export const ensurePool = async () => {};",
    "export const closeNamed = async () => {};",
    "export const closePoolOnShutdown = async () => {};",
    "export const allStates = () => ({});",
].join("\n"));
write("node_modules/@modelcontextprotocol/node/package.json", '{"type":"module","main":"transport.js"}');
write("node_modules/@modelcontextprotocol/node/transport.js", [
    'import { appendFileSync } from "node:fs";',
    'export class NodeStreamableHTTPServerTransport {',
    '  async close() {}',
    '  async handleRequest(req, res, body) {',
    '    const query = body?.params?.arguments?.query;',
    '    appendFileSync("fake-executed", String(query) + "\\n");',
    '    res.writeHead(200, { "content-type": "application/json" });',
    '    res.end(JSON.stringify({ jsonrpc: "2.0", id: body.id, result: { fakeQuery: query } }));',
    '  }',
    '}',
].join("\n"));
await import(pathToFileURL(path.join(dir, "hub.mjs")));
