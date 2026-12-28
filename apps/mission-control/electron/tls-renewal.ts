/**
 * Renews the certificates of the studio's PostgreSQL and Redis before they expire.
 *
 * Every certificate comes with an authority of its own, whose key is not kept. So a new
 * certificate also means a new authority, and the services have to trust it before a server
 * shows the new certificate. That order keeps every connection working:
 *
 * 1. `next/` gets the new certificates, `previous/` a copy of the old ones.
 * 2. `ca.crt` names both authorities. PgBouncer reads it again; the services that keep it in
 *    memory are restarted.
 * 3. The servers get the new certificate and read it without a restart. Open connections stay.
 * 4. A new connection that trusts only the new authority must work. If it does not, the old
 *    certificate goes back, and the app tries again the next day.
 * 5. Only then does the old authority go.
 *
 * `previous/` stays until the end. When the app or the PC stops half way, the files on disk
 * work with either certificate, and the next try goes on with the same new ones.
 */
import crypto from "crypto";
import fs from "fs";
import path from "path";

import {
  TLS_BUNDLES,
  createTlsBundle,
  ensureTlsCertificates,
  readBundle,
  replaceFile,
  writeBundle,
  type CertBundle,
  type TlsServer,
} from "./tls-certs";

const DAY_MS = 86_400_000;
/** Long enough to wait for a quiet moment, and for a person who is away for a month. */
export const RENEW_DAYS = 60;
/** With so little time left it no longer waits until the studio has nothing to do. */
export const URGENT_DAYS = 7;
const RETRY_MS = DAY_MS;

const CHECK_CA = "check-ca.crt";
/** They read ca.crt once and keep it: only a restart makes them read it again. */
const TRUST_AT_START = ["orchestrator", "api-gateway", "protocol-bus-mcp"];

/**
 * Run inside the container, like the copying in deploy/<server>/entrypoint.sh. Process 1 is
 * the server. A reload changes new connections only.
 */
export const RELOAD: Record<TlsServer, string> = {
  postgres:
    "set -e; from=/run/postgres-certs; to=/var/lib/postgresql; " +
    "cp $from/server.crt $to/server.crt; cp $from/server.key $to/server.key; " +
    "chown postgres:postgres $to/server.crt $to/server.key; chmod 600 $to/server.key; kill -HUP 1",
  redis:
    "set -e; from=/usr/local/etc/redis/certs; to=/tmp/redis-runtime-certs; " +
    "trust=$(mktemp); cat $to/ca.crt $from/ca.crt > $trust; " +
    "cp $from/ca.crt $to/ca.crt; cp $from/redis.crt $to/redis.crt; cp $from/redis.key $to/redis.key; " +
    "chown redis:redis $to/ca.crt $to/redis.crt $to/redis.key; chmod 600 $to/redis.key; " +
    "redis-cli --tls --cacert $trust -p 6380 CONFIG SET " +
    "tls-cert-file $to/redis.crt tls-key-file $to/redis.key tls-ca-cert-file $to/ca.crt | grep -x OK; rm -f $trust",
};

/** A new connection that trusts nothing but the authority in check-ca.crt. */
export const CHECK: Record<TlsServer, string> = {
  postgres:
    'PGPASSWORD="$POSTGRES_PASSWORD" PGCONNECT_TIMEOUT=5 psql "host=localhost dbname=$POSTGRES_DB user=$POSTGRES_USER ' +
    `sslmode=verify-full sslrootcert=/run/postgres-certs/${CHECK_CA}" -tAc "select 1" | grep -x 1`,
  redis: `redis-cli --tls --cacert /usr/local/etc/redis/certs/${CHECK_CA} -p 6380 ping | grep -x PONG`,
};

export type RenewalDeps = {
  /** The folder with postgres-certs and redis-certs. */
  root: string;
  /** Runs `docker compose <args>` for the installed studio; true when it worked. */
  compose: (args: string[]) => Promise<boolean>;
  redisPassword: () => string;
  /** Waits until the studio answers; false when it does not in good time. */
  ready: () => Promise<boolean>;
  log: (line: string) => void;
  now?: () => number;
  wait?: (ms: number) => Promise<void>;
};

/** Whole days until the first certificate ends; negative when one has, or can't be read. */
export function daysLeft(root: string, now: number): number {
  const ends = TLS_BUNDLES.flatMap((bundle) => {
    const found = readBundle(root, bundle);
    if (!found) return [now - DAY_MS];
    return [found.certPem, found.caCertPem].map((pem) => Date.parse(new crypto.X509Certificate(pem).validTo));
  });
  return Math.floor((Math.min(...ends) - now) / DAY_MS);
}

type Bundles = Record<TlsServer, CertBundle>;

function readAll(root: string): Bundles | null {
  const found = TLS_BUNDLES.map((bundle) => [bundle.service, readBundle(root, bundle)] as const);
  return found.every(([, bundle]) => bundle) ? (Object.fromEntries(found) as Bundles) : null;
}

/** Writes a whole set beside its place first, so that a set that is there is complete. */
function keepAll(folder: string, bundles: Bundles): void {
  fs.rmSync(`${folder}.partial`, { recursive: true, force: true });
  for (const bundle of TLS_BUNDLES) writeBundle(`${folder}.partial`, bundle, bundles[bundle.service]);
  fs.rmSync(folder, { recursive: true, force: true });
  fs.renameSync(`${folder}.partial`, folder);
}

function createAll(now: number): Bundles {
  return Object.fromEntries(TLS_BUNDLES.map((bundle) => [bundle.service, createTlsBundle(bundle, now)])) as Bundles;
}

export class TlsRenewal {
  private readonly next: string;
  private readonly previous: string;
  private readonly now: () => number;
  private triedAt = -Infinity;
  private failed = false;

  constructor(private readonly deps: RenewalDeps) {
    this.next = path.join(deps.root, "next");
    this.previous = path.join(deps.root, "previous");
    this.now = deps.now ?? Date.now;
  }

  /**
   * Before the services start: finishes what a stop in the middle left, and replaces
   * certificates that have ended. Then nothing can connect any more, so there is nothing to
   * keep; `stopFirst` ends the containers, which read their certificates when they start.
   */
  async beforeStart(stopFirst: () => Promise<unknown>): Promise<void> {
    const { root, log } = this.deps;
    if (fs.existsSync(this.previous)) this.mendPairs();
    if (!fs.existsSync(root) || daysLeft(root, this.now()) >= 0) return;
    log("the certificates of the database and the queue have ended or are damaged; making new ones");
    await stopFirst();
    const bundles = createAll(this.now());
    for (const bundle of TLS_BUNDLES) writeBundle(root, bundle, bundles[bundle.service]);
    this.finish();
  }

  /** Whether to renew now. `idle` says that no production is being worked on. */
  due(idle: boolean): boolean {
    if (this.now() - this.triedAt < RETRY_MS) return false;
    const left = daysLeft(this.deps.root, this.now());
    if (left < URGENT_DAYS) return true;
    return idle && (left < RENEW_DAYS || fs.existsSync(this.previous));
  }

  /** A sentence for the person when renewing keeps failing and time runs out; else null. */
  problem(): string | null {
    const left = daysLeft(this.deps.root, this.now());
    if (!this.failed || left >= RENEW_DAYS / 2) return null;
    return `The studio's own certificates could not be renewed and end in ${Math.max(0, left)} days. Restart the PC and open theStudio. If this message comes back, make a support file in Settings.`;
  }

  /** Renews while the studio runs. True when the new certificates are in use. */
  async renew(): Promise<boolean> {
    const { root, log } = this.deps;
    this.triedAt = this.now();
    this.failed = true;
    log(`renewing the certificates of the database and the queue; ${daysLeft(root, this.now())} days left`);
    const old = this.oldBundles();
    const fresh = this.newBundles();

    this.trust(old, fresh);
    if (!(await this.restartClients())) {
      log("the studio did not come back after it was told about the new certificates; going back");
      this.trust(old);
      await this.restartClients();
      return false;
    }
    this.install(fresh);
    if ((await this.reload()) && (await this.deps.ready())) {
      this.trust(fresh);
      this.finish();
      this.failed = false;
      log(`the new certificates are in use for ${daysLeft(root, this.now())} days`);
      return true;
    }
    log("the new certificates did not work; going back to the old ones, trying again tomorrow");
    this.install(old);
    if (!(await this.reload())) {
      // The servers copy their certificate when they start.
      await this.deps.compose(["restart", ...TLS_BUNDLES.map(({ service }) => service)]);
      if (!(await this.reload())) log("the old certificates did not answer either");
    }
    return false;
  }

  private oldBundles(): Bundles {
    const kept = readAll(this.previous);
    if (kept) return kept;
    ensureTlsCertificates(this.deps.root, this.now());
    const current = readAll(this.deps.root);
    if (!current) throw new Error("the certificates could not be read");
    keepAll(this.previous, current);
    return current;
  }

  private newBundles(): Bundles {
    // From a try that broke off: a server may be using one of these already.
    const kept = readAll(this.next);
    if (kept && daysLeft(this.next, this.now()) > RENEW_DAYS) return kept;
    keepAll(this.next, createAll(this.now()));
    return readAll(this.next)!;
  }

  /** Lets every client accept certificates from these authorities; the first one is the newest. */
  private trust(...sets: Bundles[]): void {
    for (const { service, dir } of TLS_BUNDLES) {
      const text = sets.map((set) => set[service].caCertPem).reverse().join("");
      replaceFile(path.join(this.deps.root, dir, "ca.crt"), text, 0o644);
    }
  }

  private install(bundles: Bundles): void {
    for (const { service, dir, base } of TLS_BUNDLES) {
      const folder = path.join(this.deps.root, dir);
      replaceFile(path.join(folder, `${base}.key`), bundles[service].keyPem, 0o600);
      replaceFile(path.join(folder, `${base}.crt`), bundles[service].certPem, 0o644);
      replaceFile(path.join(folder, CHECK_CA), bundles[service].caCertPem, 0o644);
    }
  }

  private async restartClients(): Promise<boolean> {
    const { compose, ready } = this.deps;
    return (
      (await compose(["kill", "-s", "HUP", "pgbouncer"])) &&
      (await compose(["restart", ...TRUST_AT_START])) &&
      (await ready())
    );
  }

  /** Makes the servers show the certificates that are on disk, and proves that they do. */
  private async reload(): Promise<boolean> {
    const { compose, wait = (ms) => new Promise((resolve) => setTimeout(resolve, ms)) } = this.deps;
    const inside = (service: TlsServer, script: string) => {
      const login = service === "redis" ? ["-e", `REDISCLI_AUTH=${this.deps.redisPassword()}`] : [];
      return compose(["exec", "-T", ...login, service, "sh", "-c", script]);
    };
    for (const { service } of TLS_BUNDLES) {
      if (!(await inside(service, RELOAD[service]))) return false;
      let works = false;
      for (let attempt = 0; attempt < 5 && !works; attempt += 1) {
        await wait(1000);
        works = await inside(service, CHECK[service]);
      }
      if (!works) return false;
    }
    return true;
  }

  /** A stop between two files can leave a key beside another's certificate. */
  private mendPairs(): void {
    for (const bundle of TLS_BUNDLES) {
      if (readBundle(this.deps.root, bundle)) continue;
      const kept = readBundle(this.previous, bundle);
      if (!kept) continue;
      const folder = path.join(this.deps.root, bundle.dir);
      replaceFile(path.join(folder, `${bundle.base}.key`), kept.keyPem, 0o600);
      replaceFile(path.join(folder, `${bundle.base}.crt`), kept.certPem, 0o644);
      this.deps.log(`put the ${bundle.service} certificate back after a renewal that broke off`);
    }
  }

  private finish(): void {
    for (const { dir } of TLS_BUNDLES) fs.rmSync(path.join(this.deps.root, dir, CHECK_CA), { force: true });
    for (const folder of [this.previous, this.next]) {
      fs.rmSync(folder, { recursive: true, force: true });
      fs.rmSync(`${folder}.partial`, { recursive: true, force: true });
    }
  }
}
