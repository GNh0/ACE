import { z } from "zod";
import { DEFAULT_PORT, DEFAULT_ENCRYPT, DEFAULT_TRUST_SERVER_CERTIFICATE, DEFAULT_CONNECTION_TIMEOUT, DEFAULT_REQUEST_TIMEOUT, } from "./constants.js";
export const ConfigSchema = z.object({
    server: z.string().min(1, "Server address is required"),
    database: z.string().optional(),
    user: z.string().optional(),
    password: z.string().optional(),
    port: z.number().int().min(1).max(65535).optional().default(DEFAULT_PORT),
    encrypt: z.boolean().optional().default(DEFAULT_ENCRYPT),
    trustServerCertificate: z.boolean().optional().default(DEFAULT_TRUST_SERVER_CERTIFICATE),
    connectionTimeout: z.number().int().min(1000).max(60000).optional().default(DEFAULT_CONNECTION_TIMEOUT),
    requestTimeout: z.number().int().min(1000).max(300000).optional().default(DEFAULT_REQUEST_TIMEOUT),
});
function number(value, fallback) {
    return value ? parseInt(value, 10) : fallback;
}
export function loadConfigFromEnv() {
    // ACE dbhub 패치: 허브가 지금 요청의 연결 설정을 넘겨주면 그것을 쓴다(환경 변수 대신)
    const hub = globalThis.__dbhub?.currentConfig();
    if (hub) {
        const { tls, ...rest } = hub;
        return { ...ConfigSchema.parse(rest), tls };
    }
    const env = process.env;
    return ConfigSchema.parse({
        server: env.DB_SERVER, database: env.DB_DATABASE, user: env.DB_USER, password: env.DB_PASSWORD,
        port: number(env.DB_PORT, DEFAULT_PORT),
        encrypt: env.DB_ENCRYPT !== "false",
        trustServerCertificate: env.DB_TRUST_SERVER_CERTIFICATE === "true",
        connectionTimeout: number(env.DB_CONNECTION_TIMEOUT, DEFAULT_CONNECTION_TIMEOUT),
        requestTimeout: number(env.DB_REQUEST_TIMEOUT, DEFAULT_REQUEST_TIMEOUT),
    });
}
export function loadHttpConfig() {
    return {
        host: process.env.MCP_HOST ?? "127.0.0.1",
        port: number(process.env.MCP_PORT, 3001),
    };
}
