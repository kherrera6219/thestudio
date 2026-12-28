// @vitest-environment node
/** The renewal with a clock and a Docker of the test. Real servers: tls-renewal.live.test.ts. */
import crypto from "crypto";
import fs from "fs";
import os from "os";
import path from "path";

import { afterEach, beforeEach, describe, expect, it } from "vitest";

import { CERT_DAYS, TLS_BUNDLES, ensureTlsCertificates, readBundle } from "./tls-certs";
import { RENEW_DAYS, TlsRenewal, URGENT_DAYS, daysLeft } from "./tls-renewal";

const DAY = 86_400_000;
const START = Date.parse("2026-01-10T12:00:00Z");
let root = "";
let clock = START;

beforeEach(() => {
  root = path.join(fs.mkdtempSync(path.join(os.tmpdir(), "tls-")), "tls");
  clock = START;
  ensureTlsCertificates(root, clock);
});
afterEach(() => fs.rmSync(path.dirname(root), { recursive: true, force: true }));

const file = (name: string) => fs.readFileSync(path.join(root, name), "utf-8");
const authorities = () => file("postgres-certs/ca.crt").match(/BEGIN CERTIFICATE/g)!.length;
const leaf = () => new crypto.X509Certificate(file("postgres-certs/server.crt"));

function renewal(options: { fails?: (args: string[]) => boolean; ready?: () => boolean; onCall?: (args: string[]) => void } = {}) {
  const calls: string[][] = [];
  const log: string[] = [];
  const made = new TlsRenewal({
    root,
    compose: async (args) => {
      calls.push(args);
      options.onCall?.(args);
      return !options.fails?.(args);
    },
    redisPassword: () => "redis-password",
    ready: async () => options.ready?.() ?? true,
    log: (line) => log.push(line),
    now: () => clock,
    wait: async () => undefined,
  });
  return { made, calls, log };
}

describe("when certificates are renewed", () => {
  it("goes by the clock: 60 days before the end, when the studio is idle, or at the last moment", () => {
    const { made } = renewal();
    expect(daysLeft(root, clock)).toBe(CERT_DAYS);
    const at = (left: number) => { clock = START + (CERT_DAYS - left) * DAY; };
    at(RENEW_DAYS);
    expect(made.due(true)).toBe(false);
    at(RENEW_DAYS - 1);
    expect([made.due(true), made.due(false)]).toEqual([true, false]);
    at(URGENT_DAYS);
    expect(made.due(false)).toBe(false);
    at(URGENT_DAYS - 1);
    expect(made.due(false)).toBe(true);
  });

  it("renews again and again over ten years, and never lets one end", async () => {
    const { made } = renewal();
    let renewed = 0;
    for (; clock < START + 3650 * DAY; clock += DAY) {
      expect(daysLeft(root, clock)).toBeGreaterThan(50);
      if (made.due(true)) {
        expect(await made.renew()).toBe(true);
        renewed += 1;
      }
    }
    expect(renewed).toBe(4);
  }, 20_000);
});

describe("how certificates are renewed", () => {
  beforeEach(() => { clock = START + (CERT_DAYS - 30) * DAY; });

  it("makes the services trust the new authority before a server shows its certificate", async () => {
    const before = leaf().fingerprint256;
    const seen: [string, number, boolean][] = [];
    const { made, calls } = renewal({ onCall: (args) => seen.push([args[0], authorities(), leaf().fingerprint256 === before]) });
    expect(await made.renew()).toBe(true);
    expect(seen).toEqual([
      ["kill", 2, true], ["restart", 2, true],
      ["exec", 2, false], ["exec", 2, false], ["exec", 2, false], ["exec", 2, false],
    ]);
    expect(calls[2].slice(0, 3)).toEqual(["exec", "-T", "postgres"]);
    expect(calls[4].slice(0, 5)).toEqual(["exec", "-T", "-e", "REDISCLI_AUTH=redis-password", "redis"]);
    expect(authorities()).toBe(1);
    expect(leaf().verify(new crypto.X509Certificate(file("postgres-certs/ca.crt")).publicKey)).toBe(true);
    expect(fs.readdirSync(root).sort()).toEqual(["postgres-certs", "redis-certs"]);
    expect(fs.readdirSync(path.join(root, "postgres-certs")).sort()).toEqual(["ca.crt", "server.crt", "server.key"]);
    expect(made.problem()).toBeNull();
  });

  it("goes back when a server does not work with it, tries again a day later, and says so in the end", async () => {
    const before = [file("postgres-certs/server.crt"), file("redis-certs/redis.key")];
    let broken = true;
    const isNew = () => file("redis-certs/redis.key") !== before[1];
    const { made, calls, log } = renewal({ fails: (args) => broken && args.at(-1)!.includes("ping") && isNew() });
    expect(await made.renew()).toBe(false);
    expect([file("postgres-certs/server.crt"), file("redis-certs/redis.key")]).toEqual(before);
    // The new authority stays trusted: a server that kept the new certificate can still be reached.
    expect(authorities()).toBe(2);
    expect(calls.slice(-4).every(([command]) => command === "exec")).toBe(true);
    expect(log.at(-1)).toContain("trying again tomorrow");
    expect(made.due(true)).toBe(false);
    clock += DAY;
    expect(made.due(true)).toBe(true);
    expect(made.problem()).toContain("end in 29 days");
    broken = false;
    expect(await made.renew()).toBe(true);
    expect(authorities()).toBe(1);
    expect(made.problem()).toBeNull();
  });

  it("restarts the servers when they don't read the old certificate again either", async () => {
    const { made, calls, log } = renewal({ fails: (args) => args[0] === "exec" });
    expect(await made.renew()).toBe(false);
    expect(calls).toContainEqual(["restart", "postgres", "redis"]);
    expect(log.at(-1)).toBe("the old certificates did not answer either");
  });

  it("changes no server when the studio does not come back with the new authority", async () => {
    const before = file("postgres-certs/ca.crt");
    const { made, calls } = renewal({ ready: () => false });
    expect(await made.renew()).toBe(false);
    expect(file("postgres-certs/ca.crt")).toBe(before);
    expect(calls.some(([command]) => command === "exec")).toBe(false);
  });

  it.each([1, 2, 3, 4, 5, 6])("is finished with the same certificates when the PC stops at step %i", async (step) => {
    let calls = 0;
    const { made } = renewal({ onCall: () => { if ((calls += 1) === step) throw new Error("the power went"); } });
    await expect(made.renew()).rejects.toThrow("the power went");
    const promised = fs.readFileSync(path.join(root, "next", "postgres-certs", "server.crt"), "utf-8");
    // Whatever a server or a service reads now fits together.
    for (const bundle of TLS_BUNDLES) expect(readBundle(root, bundle)).not.toBeNull();
    expect(authorities()).toBe(2);

    const { made: again } = renewal();
    let stopped = false;
    await again.beforeStart(async () => { stopped = true; });
    expect(stopped).toBe(false);
    expect(again.due(true)).toBe(true);
    expect(await again.renew()).toBe(true);
    expect(file("postgres-certs/server.crt")).toBe(promised);
    expect(authorities()).toBe(1);
  });

  it("puts a pair right that was half written", async () => {
    const { made } = renewal({ ready: () => false });
    await made.renew();
    const other = fs.readFileSync(path.join(root, "next", "redis-certs", "redis.key"), "utf-8");
    fs.writeFileSync(path.join(root, "redis-certs", "redis.key"), other);
    const { made: again, log } = renewal();
    await again.beforeStart(async () => undefined);
    expect(readBundle(root, TLS_BUNDLES[1])).not.toBeNull();
    expect(log.join()).toContain("put the redis certificate back");
  });
});

describe("certificates that have ended", () => {
  it("are replaced before the services start, after the old containers have stopped", async () => {
    clock = START + (CERT_DAYS + 3) * DAY;
    const before = leaf().fingerprint256;
    let stoppedWith = "";
    const { made } = renewal();
    await made.beforeStart(async () => { stoppedWith = leaf().fingerprint256; });
    expect(stoppedWith).toBe(before);
    expect(daysLeft(root, clock)).toBe(CERT_DAYS);
    expect(authorities()).toBe(1);
  });

  it("counts a file that can't be read as ended, and leaves good ones and a new PC alone", async () => {
    const { made } = renewal();
    let stops = 0;
    const stop = async () => { stops += 1; };
    await made.beforeStart(stop);
    expect(stops).toBe(0);
    fs.writeFileSync(path.join(root, "redis-certs", "redis.crt"), "damaged");
    await made.beforeStart(stop);
    expect(stops).toBe(1);
    expect(readBundle(root, TLS_BUNDLES[1])).not.toBeNull();
    fs.rmSync(root, { recursive: true });
    await made.beforeStart(stop);
    expect(stops).toBe(1);
  });
});
