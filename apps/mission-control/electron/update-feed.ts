/**
 * The notice that a new version exists, and how to tell that it is genuine.
 *
 * Every stable release carries `update.json`: the version and the exact size and sha256 of its
 * installer, signed with the owner's Ed25519 key (scripts/update_feed.mjs). The app has the public
 * half in update-keys.json. The signature covers product, channel, version and file together, so
 * a changed file, an older release offered as new, and the notice of another product or channel
 * are all refused.
 *
 * As long as update-keys.json is empty the app can't tell a genuine notice from a false one. It
 * then only says that there is something newer and opens the release page, which is an address
 * in this file and never one from the notice. Nothing here touches Electron or the network.
 */
import { createHash, createPublicKey, verify } from "crypto";

export const PRODUCT = "com.thestudio.console";
export const CHANNEL = "stable";
const REPOSITORY = "https://github.com/kherrera6219/thestudio";
/** GitHub's "latest" is never a pre-release, so a release candidate is not found here. */
export const FEED_URL = `${REPOSITORY}/releases/latest/download/update.json`;
export const RELEASE_PAGE = `${REPOSITORY}/releases/latest`;
/** Signed along with the notice, so that a signature made for something else never fits. */
export const SIGNED_AS = "theStudio update notice v1\n";
const MAX_INSTALLER_BYTES = 2_000_000_000;

export type UpdateNotice = { version: string; file: string; size: number; sha256: string; publishedAt: string };
/** Raw Ed25519 public keys, base64. A list, so that a new key can come before the old one goes. */
export type UpdateKeys = string[];

/** The notice is not to be trusted. Written for the person. */
export class NoticeRefused extends Error {}

const VERSION = /^(\d+)\.(\d+)\.(\d+)(?:-([0-9A-Za-z.-]+))?$/;

export function isStable(version: string): boolean {
  return VERSION.test(version) && !version.includes("-");
}

/** Below 0 when `a` is older. A release candidate is older than its release. */
export function compareVersions(a: string, b: string): number {
  const [left, right] = [VERSION.exec(a), VERSION.exec(b)];
  if (!left || !right) throw new NoticeRefused("The version in the update notice is not a version.");
  for (const part of [1, 2, 3]) {
    const difference = Number(left[part]) - Number(right[part]);
    if (difference !== 0) return difference;
  }
  if (left[4] === right[4]) return 0;
  if (!left[4]) return 1;
  if (!right[4]) return -1;
  return left[4].localeCompare(right[4], "en", { numeric: true });
}

export function installerName(version: string): string {
  return `theStudio-Console-Setup-${version}.exe`;
}

/** Made here from the version, so that a notice can't name a place. */
export function installerUrl(notice: UpdateNotice): string {
  return `${REPOSITORY}/releases/download/v${notice.version}/${notice.file}`;
}

export function releasePage(version: string): string {
  return `${REPOSITORY}/releases/tag/v${version}`;
}

export function keyId(key: string): string {
  return createHash("sha256").update(Buffer.from(key, "base64")).digest("hex").slice(0, 16);
}

function signedBy(payload: string, signatures: unknown, keys: UpdateKeys): boolean {
  if (!Array.isArray(signatures)) return false;
  return keys.some((key) =>
    signatures.some((entry: { key?: unknown; signature?: unknown } | null) => {
      if (entry?.key !== keyId(key) || typeof entry.signature !== "string") return false;
      try {
        const publicKey = createPublicKey({
          key: { kty: "OKP", crv: "Ed25519", x: Buffer.from(key, "base64").toString("base64url") },
          format: "jwk",
        });
        return verify(null, Buffer.from(SIGNED_AS + payload), publicKey, Buffer.from(entry.signature, "base64"));
      } catch {
        return false;
      }
    }),
  );
}

const broken = () => new NoticeRefused("The update notice cannot be read.");

type Envelope = { payload: string; signatures: unknown };

function openEnvelope(text: string): { envelope: Envelope; payload: Record<string, unknown> } {
  try {
    const envelope = JSON.parse(text) as { format?: unknown; payload?: unknown; signatures?: unknown } | null;
    if (envelope?.format !== 1 || typeof envelope.payload !== "string") throw broken();
    const payload = JSON.parse(Buffer.from(envelope.payload, "base64").toString("utf-8")) as Record<string, unknown> | null;
    return { envelope: { payload: envelope.payload, signatures: envelope.signatures }, payload: payload ?? {} };
  } catch {
    throw broken();
  }
}

const isInstallerSize = (size: unknown): size is number =>
  Number.isSafeInteger(size) && (size as number) > 0 && (size as number) <= MAX_INSTALLER_BYTES;

const isDigest = (sha256: unknown): sha256 is string => typeof sha256 === "string" && /^[0-9a-f]{64}$/.test(sha256);

function noticeOf({ product, channel, version, file, size, sha256, published_at: at }: Record<string, unknown>): UpdateNotice {
  if (product !== PRODUCT || channel !== CHANNEL) throw new NoticeRefused("The update notice is for something else.");
  if (typeof version !== "string" || !isStable(version)) throw new NoticeRefused("The update notice names no finished version.");
  const installer = installerName(version);
  if (file !== installer || !isInstallerSize(size) || !isDigest(sha256)) throw broken();
  return { version, file: installer, size, sha256, publishedAt: typeof at === "string" ? at : "" };
}

/** `proven` is true only when one of `keys` signed exactly this notice. */
export function readNotice(text: string, keys: UpdateKeys): { notice: UpdateNotice; proven: boolean } {
  const { envelope, payload } = openEnvelope(text);
  // Before anything in it is believed.
  const proven = signedBy(envelope.payload, envelope.signatures, keys);
  if (keys.length > 0 && !proven) {
    throw new NoticeRefused("The update notice is not signed by the maker of theStudio, so it is ignored.");
  }
  return { notice: noticeOf(payload), proven };
}
