import http from "node:http";
import { PGlite } from "@electric-sql/pglite";

const PORT = Number(process.env.PGLITE_PORT || 5435);
const db = await PGlite.create();

// Provision restricted reader role inside PGlite
try {
  await db.exec(`
    DO $$
    BEGIN
      IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'sandbox_reader') THEN
        CREATE ROLE sandbox_reader NOLOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT;
      END IF;
    END
    $$;
  `);
} catch (err) {
  console.warn("Role init note:", err?.message || err);
}

// Serialize access to the single WASM PGlite instance
let mutex = Promise.resolve();
function withLock(fn) {
  const next = mutex.then(fn, fn);
  mutex = next.catch(() => {});
  return next;
}

function readJsonBody(req) {
  return new Promise((resolve, reject) => {
    const chunks = [];
    let size = 0;
    const MAX_BYTES = 128 * 1024 * 1024;
    req.on("data", (chunk) => {
      size += chunk.length;
      if (size > MAX_BYTES) {
        reject(new Error("Payload too large"));
        req.destroy();
        return;
      }
      chunks.push(chunk);
    });
    req.on("end", () => {
      try {
        const raw = Buffer.concat(chunks).toString("utf8");
        resolve(raw ? JSON.parse(raw) : {});
      } catch (e) {
        reject(e);
      }
    });
    req.on("error", reject);
  });
}

function sendJson(res, status, data) {
  const body = JSON.stringify(data);
  res.writeHead(status, {
    "Content-Type": "application/json",
    "Content-Length": Buffer.byteLength(body),
  });
  res.end(body);
}

const server = http.createServer(async (req, res) => {
  try {
    if (req.method === "GET" && req.url === "/health") {
      await withLock(() => db.query("SELECT 1"));
      return sendJson(res, 200, { status: "ok", engine: "pglite-pg17" });
    }

    if (req.method !== "POST") {
      return sendJson(res, 405, { detail: "Method not allowed" });
    }

    const body = await readJsonBody(req);

    if (req.url === "/query") {
      const result = await withLock(() => db.query(body.sql, body.params || []));
      return sendJson(res, 200, { rows: result.rows });
    }

    if (req.url === "/exec") {
      await withLock(() => db.exec(body.sql));
      return sendJson(res, 200, { ok: true });
    }

    if (req.url === "/copy") {
      const { qualified_table, columns, tsv } = body;
      const blob = new Blob([tsv]);
      const colList = columns.join(", ");
      await withLock(() =>
        db.query(`COPY ${qualified_table} (${colList}) FROM '/dev/blob'`, [], { blob })
      );
      return sendJson(res, 200, { ok: true });
    }

    if (req.url === "/explain") {
      const { schema_name, query_sql, statement_timeout_ms = 3000, temp_file_limit = "50MB" } = body;
      const cleanSql = String(query_sql).trim().replace(/;+\s*$/, "");

      const plan = await withLock(async () => {
        await db.exec("BEGIN READ ONLY;");
        try {
          await db.exec(`SET LOCAL search_path TO ${schema_name};`);
          await db.exec(`SET LOCAL statement_timeout = '${Number(statement_timeout_ms)}ms';`);
          await db.exec(`SET LOCAL temp_file_limit = '${temp_file_limit}';`);
          await db.exec("SET LOCAL ROLE sandbox_reader;");
          const resExplain = await db.query(
            `EXPLAIN (ANALYZE, BUFFERS, FORMAT JSON) ${cleanSql}`
          );
          const firstRow = resExplain.rows?.[0];
          const payload = firstRow ? Object.values(firstRow)[0] : null;
          return payload?.[0] ?? null;
        } finally {
          await db.exec("ROLLBACK;");
        }
      });

      return sendJson(res, 200, { plan });
    }

    return sendJson(res, 404, { detail: "Not found" });
  } catch (err) {
    return sendJson(res, 400, { detail: err?.message || String(err) });
  }
});

server.listen(PORT, "127.0.0.1", () => {
  console.log(`PGlite HTTP bridge listening on http://127.0.0.1:${PORT}`);
});
