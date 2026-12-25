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
  notAfter,
  signX509Certificate,
} from "./x509";

// Replicates scripts/generate_dev_tls_certs.sh using Node's native `crypto`
// module (no external JS ASN.1 library and no openssl CLI dependency) for the
// packaged Electron installer, which cannot assume an end-user's machine has
// OpenSSL on PATH. Produces the same file layout (ca.crt, <base>.crt,
// <base>.key) with matching CN/SAN/validity so the bundled Redis/Postgres
// images' TLS-only configs accept the connection.

const CERT_DAYS = 825;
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
function generateBundle(options: {
  commonName: string;
  caName: string;
  sans: Array<{ type: "DNS" | "IP"; value: string }>;
}): CertBundle {
  const now = new Date();
  const validUntil = notAfter(CERT_DAYS);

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

function writeBundle(dir: string, base: string, bundle: CertBundle): void {
  fs.mkdirSync(dir, { recursive: true });
  fs.writeFileSync(path.join(dir, "ca.crt"), bundle.caCertPem, { mode: 0o644 });
  fs.writeFileSync(path.join(dir, `${base}.crt`), bundle.certPem, { mode: 0o644 });
  fs.writeFileSync(path.join(dir, `${base}.key`), bundle.keyPem, { mode: 0o600 });
}

function bundleExists(dir: string, base: string): boolean {
  return (
    fs.existsSync(path.join(dir, "ca.crt")) &&
    fs.existsSync(path.join(dir, `${base}.crt`)) &&
    fs.existsSync(path.join(dir, `${base}.key`))
  );
}

/** Generate the Postgres + Redis TLS bundles under certsRoot if they don't
 * already exist. Mirrors generate_dev_tls_certs.sh's postgres-certs/
 * redis-certs layout so the bundled compose volume mounts resolve the same
 * way regardless of whether certs came from the shell script (dev) or here
 * (packaged installer). */
export function ensureTlsCertificates(certsRoot: string): void {
  fs.mkdirSync(certsRoot, { recursive: true, mode: 0o700 });
  const postgresDir = path.join(certsRoot, "postgres-certs");
  const redisDir = path.join(certsRoot, "redis-certs");

  if (!bundleExists(postgresDir, "server")) {
    const bundle = generateBundle({
      commonName: "postgres",
      caName: "theFactory Postgres Dev CA",
      sans: [
        { type: "DNS", value: "postgres" },
        { type: "DNS", value: "localhost" },
        { type: "IP", value: "127.0.0.1" },
      ],
    });
    writeBundle(postgresDir, "server", bundle);
  }

  if (!bundleExists(redisDir, "redis")) {
    const bundle = generateBundle({
      commonName: "redis",
      caName: "theFactory Redis Dev CA",
      sans: [
        { type: "DNS", value: "redis" },
        { type: "DNS", value: "localhost" },
        { type: "IP", value: "127.0.0.1" },
      ],
    });
    writeBundle(redisDir, "redis", bundle);
  }
}

/** Keep TLS writes out of the application bundle, including machine-wide installs. */
export function desktopTlsMounts(userData: string) {
  const root = path.join(userData, "tls");
  ensureTlsCertificates(root);
  return {
    FACTORY_REDIS_CERTS: path.join(root, "redis-certs").replaceAll("\\", "/"),
    FACTORY_POSTGRES_CERTS: path.join(root, "postgres-certs").replaceAll("\\", "/"),
  };
}
