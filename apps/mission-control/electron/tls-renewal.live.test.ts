// @vitest-environment node
/**
 * The renewal against a real PostgreSQL, PgBouncer and Redis, with the commands that the app
 * runs inside the containers. Skipped on a PC without these programs.
 */
import { execFile, execFileSync, spawn, type ChildProcess } from "child_process";
import crypto from "crypto";
import fs from "fs";
import { createServer, type AddressInfo } from "net";
import os from "os";
import path from "path";

import { afterEach, beforeEach, describe, expect, it } from "vitest";

import { CERT_DAYS, TLS_BUNDLES, createTlsBundle, writeBundle } from "./tls-certs";
import { TlsRenewal, daysLeft } from "./tls-renewal";

const DAY = 86_400_000;
const PASSWORD = "only-for-this-test";
const PG_ROOT = "/usr/lib/postgresql";
const pgBin = fs.existsSync(PG_ROOT) ? path.join(PG_ROOT, fs.readdirSync(PG_ROOT).sort().at(-1)!, "bin") : "";
const has = (...programs: string[]) =>
  programs.every((program) => (process.env.PATH ?? "").split(":").some((dir) => fs.existsSync(path.join(dir, program))));
const redisHasTls = () => {
  try {
    return /ssl/.test(execFileSync("ldd", [execFileSync("which", ["redis-server"], { encoding: "utf-8" }).trim()], { encoding: "utf-8" }));
  } catch {
    return false;
  }
};
const possible = process.platform === "linux" && Boolean(pgBin) && has("psql", "redis-server", "redis-cli", "pgbouncer") && redisHasTls();

// PostgreSQL and PgBouncer refuse to run as root.
const isRoot = process.getuid?.() === 0;
const numberOf = (flag: string) => Number(execFileSync("id", [flag, "postgres"], { encoding: "utf-8" }));
const servant = () => (isRoot ? { uid: numberOf("-u"), gid: numberOf("-g") } : {});

let dir = "";
let children: ChildProcess[] = [];

async function freePort(): Promise<number> {
  return new Promise((resolve) => {
    const probe = createServer();
    probe.listen(0, "127.0.0.1", () => {
      const { port } = probe.address() as AddressInfo;
      probe.close(() => resolve(port));
    });
  });
}

type Answer = { ok: boolean; output: string };
function run(command: string, args: string[], env: Record<string, string> = {}): Promise<Answer> {
  return new Promise((resolve) => {
    execFile(command, args, { env: { ...process.env, ...env }, timeout: 10_000 }, (error, stdout, stderr) =>
      resolve({ ok: !error, output: `${stdout}${stderr}`.trim() }),
    );
  });
}

async function until(check: () => Promise<boolean>): Promise<void> {
  for (let i = 0; i < 100; i += 1) {
    if (await check()) return;
    await new Promise((resolve) => setTimeout(resolve, 100));
  }
  throw new Error("a server did not start");
}

function start(command: string, args: string[], options: object = {}): ChildProcess {
  const child = spawn(command, args, { stdio: "ignore", ...options });
  children.push(child);
  return child;
}

async function servers() {
  const root = path.join(dir, "tls");
  // Made so long ago that not quite 30 days are left.
  const madeAt = Date.now() - (CERT_DAYS - 30) * DAY;
  for (const bundle of TLS_BUNDLES) writeBundle(root, bundle, createTlsBundle(bundle, madeAt));
  const pgCerts = path.join(root, "postgres-certs");
  const redisCerts = path.join(root, "redis-certs");
  const inPg = path.join(dir, "pg-runtime");
  const inRedis = path.join(dir, "redis-runtime");
  const data = path.join(dir, "data");
  const bouncer = path.join(dir, "bouncer");
  for (const folder of [inPg, inRedis, data, bouncer]) fs.mkdirSync(folder);
  for (const file of ["server.crt", "server.key"]) fs.copyFileSync(path.join(pgCerts, file), path.join(inPg, file));
  for (const file of ["ca.crt", "redis.crt", "redis.key"]) fs.copyFileSync(path.join(redisCerts, file), path.join(inRedis, file));
  const [pgPort, bouncerPort, redisPort] = [await freePort(), await freePort(), await freePort()];

  fs.writeFileSync(path.join(dir, "password"), PASSWORD);
  fs.writeFileSync(path.join(bouncer, "users.txt"), `"postgres" "${PASSWORD}"\n`);
  fs.writeFileSync(path.join(bouncer, "pgbouncer.ini"), [
    "[databases]", `postgres = host=localhost port=${pgPort} dbname=postgres`,
    "[pgbouncer]", "listen_addr = 127.0.0.1", `listen_port = ${bouncerPort}`, "unix_socket_dir =",
    "pool_mode = transaction", "auth_type = scram-sha-256", `auth_file = ${bouncer}/users.txt`,
    "server_tls_sslmode = verify-full", `server_tls_ca_file = ${pgCerts}/ca.crt`,
    // Every query makes a new connection to the database, which is what has to go on working.
    "server_lifetime = 0", "",
  ].join("\n"));
  if (isRoot) execFileSync("chown", ["-R", "postgres", data, inPg, bouncer, path.join(dir, "password")]);

  execFileSync(path.join(pgBin, "initdb"), ["-D", data, "-U", "postgres", "-A", "scram-sha-256", `--pwfile=${dir}/password`, "--no-sync"], { stdio: "ignore", ...servant() });
  const postgres = start(path.join(pgBin, "postgres"), [
    "-D", data, "-p", String(pgPort), "-k", "", "-c", "fsync=off", "-c", "ssl=on",
    "-c", `ssl_cert_file=${inPg}/server.crt`, "-c", `ssl_key_file=${inPg}/server.key`,
  ], servant());
  const pgbouncer = start("pgbouncer", [path.join(bouncer, "pgbouncer.ini")], servant());
  start("redis-server", [
    "--port", "0", "--tls-port", String(redisPort), "--requirepass", PASSWORD, "--save", "", "--dir", dir,
    "--tls-cert-file", `${inRedis}/redis.crt`, "--tls-key-file", `${inRedis}/redis.key`,
    "--tls-ca-cert-file", `${inRedis}/ca.crt`, "--tls-auth-clients", "no",
  ]);

  const pgUrl = (port: number, tls: string) => `host=localhost port=${port} dbname=postgres user=postgres ${tls}`;
  const env = { PGPASSWORD: PASSWORD, REDISCLI_AUTH: PASSWORD };
  const ask = {
    postgres: () => run("psql", [pgUrl(pgPort, `sslmode=verify-full sslrootcert=${pgCerts}/ca.crt`), "-tAc", "select 1"], env),
    pgbouncer: () => run("psql", [pgUrl(bouncerPort, "sslmode=disable"), "-tAc", "select 1"], env),
    redis: () => run("redis-cli", ["--tls", "--cacert", `${redisCerts}/ca.crt`, "-p", String(redisPort), "ping"], env),
  };
  await until(async () => (await Promise.all(Object.values(ask).map((one) => one()))).every(({ ok }) => ok));

  /** What `docker compose` would do in the containers. */
  const calls: string[] = [];
  const compose = async (args: string[]): Promise<boolean> => {
    calls.push(args.slice(0, 1).concat(args.filter((arg) => /^[a-z-]+$/.test(arg)).slice(1)).join(" "));
    if (args[0] === "kill") return pgbouncer.kill("SIGHUP");
    if (args[0] !== "exec") return true;
    const script = args.at(-1)!
      .replaceAll("/run/postgres-certs", pgCerts).replaceAll("/var/lib/postgresql", inPg)
      .replaceAll("/usr/local/etc/redis/certs", redisCerts).replaceAll("/tmp/redis-runtime-certs", inRedis)
      .replace("kill -HUP 1", `kill -HUP ${postgres.pid}`).replace("host=localhost", `host=localhost port=${pgPort}`)
      .replaceAll("-p 6380", `-p ${redisPort}`)
      // Copying over a file keeps its owner, and only root may give a file away.
      .replace("chown ", "true ");
    const login = args[args.indexOf("-e") + 1];
    const extra = args.includes("-e") ? { REDISCLI_AUTH: login.split("=")[1] } : {};
    return (await run("sh", ["-c", script], { POSTGRES_PASSWORD: PASSWORD, POSTGRES_USER: "postgres", POSTGRES_DB: "postgres", ...extra })).ok;
  };
  return { root, ask, compose, calls, pgPort, redisPort, pgUrl, env, pgCerts };
}

/** A connection that stays open, as the ones of the running services do. */
function openConnection(url: string, env: Record<string, string>) {
  const child = spawn("psql", [url, "-qtA"], { env: { ...process.env, ...env } });
  children.push(child);
  let seen = "";
  child.stdout.on("data", (chunk: Buffer) => { seen += chunk.toString(); });
  return async () => {
    seen = "";
    child.stdin.write("select pg_backend_pid();\n");
    await until(async () => /\d+\n/.test(seen) || child.exitCode !== null);
    return seen.trim();
  };
}

/** The certificate a server shows to a new connection. */
async function shown(port: number, startTls?: string): Promise<string> {
  const { output } = await run("sh", ["-c", `echo | openssl s_client -connect localhost:${port} ${startTls ? `-starttls ${startTls}` : ""} 2>/dev/null | openssl x509`]);
  return new crypto.X509Certificate(output).fingerprint256;
}

beforeEach(() => {
  dir = fs.mkdtempSync(path.join(os.tmpdir(), "renewal-"));
  fs.chmodSync(dir, 0o755);
});
afterEach(async () => {
  await Promise.all(children.map((child) => new Promise<void>((resolve) => {
    if (child.exitCode !== null || child.signalCode) return resolve();
    child.once("exit", () => resolve());
    child.kill(child.spawnfile.endsWith("/postgres") ? "SIGQUIT" : "SIGTERM");
  })));
  children = [];
  fs.rmSync(dir, { recursive: true, force: true });
});

describe.skipIf(!possible)("renewing with real servers", () => {
  it("keeps open connections, refuses no new one, and ends on the new certificates", async () => {
    const { root, ask, compose, calls, pgPort, redisPort, pgUrl, env, pgCerts } = await servers();
    const before = [await shown(pgPort, "postgres"), await shown(redisPort)];
    const oldCa = path.join(dir, "old-ca.crt");
    fs.copyFileSync(path.join(pgCerts, "ca.crt"), oldCa);
    const backend = openConnection(pgUrl(pgPort, `sslmode=verify-full sslrootcert=${pgCerts}/ca.crt`), env);
    const pid = await backend();

    let going = true;
    const tried = { postgres: 0, pgbouncer: 0, redis: 0 };
    const refused: string[] = [];
    const clients = Object.entries(ask).map(async ([name, one]) => {
      while (going) {
        const { ok, output } = await one();
        tried[name as keyof typeof tried] += 1;
        if (!ok) refused.push(`${name}: ${output}`);
      }
    });
    const log: string[] = [];
    const renewal = new TlsRenewal({ root, compose, redisPassword: () => PASSWORD, ready: async () => true, log: (line) => log.push(line) });
    expect(daysLeft(root, Date.now())).toBe(29);
    expect(renewal.due(true)).toBe(true);
    expect(await renewal.renew()).toBe(true);
    // Some more after the old authority is gone.
    await new Promise((resolve) => setTimeout(resolve, 300));
    going = false;
    await Promise.all(clients);

    expect(refused).toEqual([]);
    expect(Math.min(...Object.values(tried))).toBeGreaterThan(5);
    expect(await backend()).toBe(pid);
    const after = [await shown(pgPort, "postgres"), await shown(redisPort)];
    expect(after.some((fingerprint) => before.includes(fingerprint))).toBe(false);
    expect((await run("psql", [pgUrl(pgPort, `sslmode=verify-full sslrootcert=${oldCa}`), "-c", "select 1"], env)).ok).toBe(false);
    expect(daysLeft(root, Date.now())).toBe(CERT_DAYS - 1);
    expect(fs.readdirSync(root).sort()).toEqual(["postgres-certs", "redis-certs"]);
    expect(calls.slice(0, 2)).toEqual(["kill -s pgbouncer", "restart orchestrator api-gateway protocol-bus-mcp"]);
    expect(renewal.due(true)).toBe(false);
  }, 60_000);

  it("goes back when the new certificate does not work, and nothing is refused after it", async () => {
    const { root, ask, compose, pgPort, redisPort } = await servers();
    const before = [await shown(pgPort, "postgres"), await shown(redisPort)];
    // Five checks of Redis with the new certificate fail; the one with the old one works.
    let checks = 0;
    const renewal = new TlsRenewal({
      root, redisPassword: () => PASSWORD, ready: async () => true, log: () => undefined,
      wait: () => new Promise((resolve) => setTimeout(resolve, 100)),
      compose: async (args) => (args.at(-1)!.includes("ping") && (checks += 1) <= 5 ? false : compose(args)),
    });
    expect(await renewal.renew()).toBe(false);
    expect([await shown(pgPort, "postgres"), await shown(redisPort)]).toEqual(before);
    for (const one of Object.values(ask)) expect(await one()).toMatchObject({ ok: true });
    expect(daysLeft(root, Date.now())).toBe(29);

    // The next day it works, with the certificates that were made the first time.
    expect(await renewal.renew()).toBe(true);
    for (const one of Object.values(ask)) expect(await one()).toMatchObject({ ok: true });
    expect(daysLeft(root, Date.now())).toBeGreaterThan(800);
  }, 60_000);
});
