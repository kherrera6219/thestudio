import crypto from "crypto";
import fs from "fs";
import path from "path";

import {
  buildAuthorityKeyIdExtension,
  buildSubjectKeyIdExtension,
  derBitString,
  derBoolean,
  derExtension,
  derOid,
  derSequence,
  derTlv,
  signX509Certificate,
} from "./x509";

// Replicates scripts/generate_dev_tls_certs.sh using Node's native `crypto`
// module (no external JS ASN.1 library and no openssl CLI dependency) for the
// packaged Electron installer, which cannot assume an end-user's machine has
// OpenSSL on PATH. Produces the same file layout (ca.crt, <base>.crt,
// <base>.key) with matching CN/SAN/validity so the bundled Redis/Postgres
// images' TLS-only configs accept the connection.

export const CERT_DAYS = 825;
const DAY_MS = 86_400_000;
const KEY_BITS = 2048;

export type CertBundle = {
  caCertPem: string;
  certPem: string;
  keyPem: string;
};

function buildSubjectAltNameExtension(
  sans: Array<{ type: "DNS" | "IP"; value: string }>,
): Buffer {
  const generalNames = sans.map((san) => {
    if (san.type === "DNS") {
      // dNSName [2] IA5String (context-specific primitive tag 0x82)
      return derTlv(0x82, Buffer.from(san.value, "ascii"));
    }
    // iPAddress [7] OCTET STRING (context-specific primitive tag 0x87)
    const octets = san.value.split(".").map((part) => parseInt(part, 10) & 0xff);
    return derTlv(0x87, Buffer.from(octets));
  });
  // OID 2.5.29.17 = id-ce-subjectAltName
  return derExtension("2.5.29.17", false, derSequence(generalNames));
}

/** Generate a self-signed CA plus a leaf certificate signed by it, matching
 * generate_dev_tls_certs.sh's generate_bundle() (CN, CA name, SAN list). */
function generateBundle(
  options: {
    commonName: string;
    caName: string;
    sans: Array<{ type: "DNS" | "IP"; value: string }>;
  },
  at: number,
): CertBundle {
  // A day early: the clock inside Docker can be behind the PC's after it slept.
  const now = new Date(at - DAY_MS);
  const validUntil = new Date(at + CERT_DAYS * DAY_MS);

  const caKeys = crypto.generateKeyPairSync("rsa", { modulusLength: KEY_BITS });
  const caExtensions = [
    // basicConstraints (2.5.29.19): BasicConstraints ::= SEQUENCE { cA BOOLEAN TRUE }
    derExtension("2.5.29.19", true, derSequence([derBoolean(true)])),
    // keyUsage (2.5.29.15): digitalSignature (bit 0), keyCertSign (bit 5), cRLSign (bit 6)
    // Bits: 10000110 = 0x86, unused bits = 1
    derExtension("2.5.29.15", true, derBitString(Buffer.from([0x86]), 1)),
    buildSubjectKeyIdExtension(caKeys.publicKey),
  ];
  const caCertPem = signX509Certificate({
    serial: 1,
    issuer: { commonName: options.caName },
    subject: { commonName: options.caName },
    notBefore: now,
    notAfter: validUntil,
    subjectPublicKey: caKeys.publicKey,
    issuerPrivateKey: caKeys.privateKey,
    extensions: caExtensions,
  });

  const leafKeys = crypto.generateKeyPairSync("rsa", { modulusLength: KEY_BITS });
  const leafExtensions = [
    // basicConstraints (2.5.29.19): BasicConstraints ::= SEQUENCE {} (cA DEFAULT FALSE)
    derExtension("2.5.29.19", true, derSequence([])),
    // keyUsage (2.5.29.15): digitalSignature (bit 0), keyEncipherment (bit 2)
    // Bits: 10100000 = 0xa0, unused bits = 5
    derExtension("2.5.29.15", true, derBitString(Buffer.from([0xa0]), 5)),
    // extKeyUsage (2.5.29.37): id-kp-serverAuth (1.3.6.1.5.5.7.3.1)
    derExtension("2.5.29.37", false, derSequence([derOid("1.3.6.1.5.5.7.3.1")])),
    buildSubjectAltNameExtension(options.sans),
    buildSubjectKeyIdExtension(leafKeys.publicKey),
    buildAuthorityKeyIdExtension(caKeys.publicKey),
  ];
  const certPem = signX509Certificate({
    serial: 2,
    issuer: { commonName: options.caName },
    subject: { commonName: options.commonName },
    notBefore: now,
    notAfter: validUntil,
    subjectPublicKey: leafKeys.publicKey,
    issuerPrivateKey: caKeys.privateKey,
    extensions: leafExtensions,
  });

  const keyPem = leafKeys.privateKey.export({
    type: "pkcs1",
    format: "pem",
  }) as string;

  return {
    caCertPem,
    certPem,
    keyPem,
  };
}

export type TlsServer = "postgres" | "redis";

/** The two servers with a certificate of their own, and where its files are. */
export const TLS_BUNDLES = [
  { service: "postgres", dir: "postgres-certs", base: "server", caName: "theStudio Postgres Dev CA" },
  { service: "redis", dir: "redis-certs", base: "redis", caName: "theStudio Redis Dev CA" },
] as const satisfies ReadonlyArray<{ service: TlsServer; dir: string; base: string; caName: string }>;
export type TlsBundle = (typeof TLS_BUNDLES)[number];

/** Replaces a file in one step, so that nobody ever reads half of it. */
export function replaceFile(file: string, text: string, mode: number): void {
  const partial = `${file}.partial`;
  fs.writeFileSync(partial, text, { mode, flush: true });
  fs.renameSync(partial, file);
}

export function writeBundle(root: string, { dir, base }: TlsBundle, bundle: CertBundle): void {
  const folder = path.join(root, dir);
  fs.mkdirSync(folder, { recursive: true });
  replaceFile(path.join(folder, "ca.crt"), bundle.caCertPem, 0o644);
  replaceFile(path.join(folder, `${base}.key`), bundle.keyPem, 0o600);
  replaceFile(path.join(folder, `${base}.crt`), bundle.certPem, 0o644);
}

/** A certificate with its key and authority; null when a file is missing or they don't fit. */
export function readBundle(root: string, { dir, base }: TlsBundle): CertBundle | null {
  try {
    const read = (name: string) => fs.readFileSync(path.join(root, dir, name), "utf-8");
    const bundle = { caCertPem: read("ca.crt"), certPem: read(`${base}.crt`), keyPem: read(`${base}.key`) };
    const leaf = new crypto.X509Certificate(bundle.certPem);
    return leaf.checkPrivateKey(crypto.createPrivateKey(bundle.keyPem)) ? bundle : null;
  } catch {
    return null;
  }
}

export function createTlsBundle({ service, caName }: TlsBundle, now: number): CertBundle {
  return generateBundle(
    {
      commonName: service,
      caName,
      sans: [
        { type: "DNS", value: service },
        { type: "DNS", value: "localhost" },
        { type: "IP", value: "127.0.0.1" },
      ],
    },
    now,
  );
}

/** Generate the Postgres + Redis TLS bundles under certsRoot if they don't
 * already exist. Mirrors generate_dev_tls_certs.sh's postgres-certs/
 * redis-certs layout so the bundled compose volume mounts resolve the same
 * way regardless of whether certs came from the shell script (dev) or here
 * (packaged installer). tls-renewal.ts replaces them before they expire. */
export function ensureTlsCertificates(certsRoot: string, now = Date.now()): void {
  fs.mkdirSync(certsRoot, { recursive: true, mode: 0o700 });
  for (const bundle of TLS_BUNDLES) {
    if (!readBundle(certsRoot, bundle)) writeBundle(certsRoot, bundle, createTlsBundle(bundle, now));
  }
}

/** Keep TLS writes out of the application bundle, including machine-wide installs. */
export function desktopTlsMounts(userData: string) {
  const root = tlsRoot(userData);
  ensureTlsCertificates(root);
  return {
    FACTORY_REDIS_CERTS: path.join(root, "redis-certs").replaceAll("\\", "/"),
    FACTORY_POSTGRES_CERTS: path.join(root, "postgres-certs").replaceAll("\\", "/"),
  };
}

export function tlsRoot(userData: string): string {
  return path.join(userData, "tls");
}
