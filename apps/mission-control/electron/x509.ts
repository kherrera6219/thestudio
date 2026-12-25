import crypto from "crypto";

// Just enough DER to write an X.509 v3 certificate with Node's own `crypto`, for the
// installed app: it cannot count on OpenSSL being on someone's PC.

// Minimal ASN.1 DER encoding helpers for X.509 v3 certificate synthesis.
function derLength(length: number): Buffer {
  if (length < 0x80) {
    return Buffer.from([length]);
  }
  const bytes: number[] = [];
  let remaining = length;
  while (remaining > 0) {
    bytes.unshift(remaining & 0xff);
    remaining >>= 8;
  }
  return Buffer.from([0x80 | bytes.length, ...bytes]);
}

export function derTlv(tag: number, content: Buffer): Buffer {
  return Buffer.concat([Buffer.from([tag]), derLength(content.length), content]);
}

export function derSequence(items: Buffer[]): Buffer {
  return derTlv(0x30, Buffer.concat(items));
}

function derSet(items: Buffer[]): Buffer {
  return derTlv(0x31, Buffer.concat(items));
}

function derInteger(value: number): Buffer {
  return derTlv(0x02, Buffer.from([value & 0xff]));
}

export function derBoolean(value: boolean): Buffer {
  return derTlv(0x01, Buffer.from([value ? 0xff : 0x00]));
}

function derOctetString(content: Buffer): Buffer {
  return derTlv(0x04, content);
}

export function derBitString(content: Buffer, unusedBits = 0): Buffer {
  return derTlv(0x03, Buffer.concat([Buffer.from([unusedBits]), content]));
}

function derUtf8String(text: string): Buffer {
  return derTlv(0x0c, Buffer.from(text, "utf8"));
}

export function derOid(oid: string): Buffer {
  const parts = oid.split(".").map((n) => parseInt(n, 10));
  const bytes: number[] = [40 * parts[0] + parts[1]];
  for (let i = 2; i < parts.length; i += 1) {
    let val = parts[i];
    const encoded: number[] = [val & 0x7f];
    val >>= 7;
    while (val > 0) {
      encoded.unshift((val & 0x7f) | 0x80);
      val >>= 7;
    }
    bytes.push(...encoded);
  }
  return derTlv(0x06, Buffer.from(bytes));
}

function derUtcOrGeneralizedTime(date: Date): Buffer {
  const year = date.getUTCFullYear();
  const pad2 = (n: number) => String(n).padStart(2, "0");
  const rest =
    pad2(date.getUTCMonth() + 1) +
    pad2(date.getUTCDate()) +
    pad2(date.getUTCHours()) +
    pad2(date.getUTCMinutes()) +
    pad2(date.getUTCSeconds()) +
    "Z";
  if (year >= 1950 && year <= 2049) {
    return derTlv(0x17, Buffer.from(pad2(year % 100) + rest, "ascii"));
  }
  return derTlv(0x18, Buffer.from(String(year) + rest, "ascii"));
}

/** Who a certificate names: a common name and, where one is needed, an organization. */
export type X509Name = { commonName: string; organization?: string };

function derDistinguishedName(name: X509Name): Buffer {
  // Name ::= SEQUENCE { RelativeDistinguishedName ::= SET { AttributeTypeAndValue } }
  // OIDs 2.5.4.3 = id-at-commonName, 2.5.4.10 = id-at-organizationName
  const part = (oid: string, text: string) =>
    derSet([derSequence([derOid(oid), derUtf8String(text)])]);
  return derSequence([
    part("2.5.4.3", name.commonName),
    ...(name.organization ? [part("2.5.4.10", name.organization)] : []),
  ]);
}

export function derExtension(oid: string, critical: boolean, extnValue: Buffer): Buffer {
  const items: Buffer[] = [derOid(oid)];
  if (critical) {
    items.push(derBoolean(true));
  }
  items.push(derOctetString(extnValue));
  return derSequence(items);
}

function derPemFromCertDer(certDer: Buffer): string {
  const b64 = certDer.toString("base64");
  const lines = b64.match(/.{1,64}/g) ?? [b64];
  return `-----BEGIN CERTIFICATE-----\n${lines.join("\n")}\n-----END CERTIFICATE-----\n`;
}

// SHA256withRSA AlgorithmIdentifier:SEQUENCE { OID 1.2.840.113549.1.1.11, NULL }
const SHA256_WITH_RSA_ALG_ID = derSequence([
  derOid("1.2.840.113549.1.1.11"),
  Buffer.from([0x05, 0x00]),
]);

// ECDSA with SHA-256: SEQUENCE { OID 1.2.840.10045.4.3.2 }
const ECDSA_WITH_SHA256_ALG_ID = derSequence([derOid("1.2.840.10045.4.3.2")]);

export function signX509Certificate(options: {
  serial: number;
  issuer: X509Name;
  subject: X509Name;
  notBefore: Date;
  notAfter: Date;
  subjectPublicKey: crypto.KeyObject;
  issuerPrivateKey: crypto.KeyObject;
  extensions: Buffer[];
}): string {
  const algorithm =
    options.issuerPrivateKey.asymmetricKeyType === "ec"
      ? ECDSA_WITH_SHA256_ALG_ID
      : SHA256_WITH_RSA_ALG_ID;
  const versionExplicit = derTlv(0xa0, derInteger(2)); // v3 = 2
  const validity = derSequence([
    derUtcOrGeneralizedTime(options.notBefore),
    derUtcOrGeneralizedTime(options.notAfter),
  ]);
  const spkiDer = options.subjectPublicKey.export({
    type: "spki",
    format: "der",
  }) as Buffer;
  const extensionsExplicit = derTlv(0xa3, derSequence(options.extensions));

  const tbsCertificate = derSequence([
    versionExplicit,
    derInteger(options.serial),
    algorithm,
    derDistinguishedName(options.issuer),
    validity,
    derDistinguishedName(options.subject),
    spkiDer,
    extensionsExplicit,
  ]);

  const signature = crypto.sign("sha256", tbsCertificate, options.issuerPrivateKey);
  const certDer = derSequence([
    tbsCertificate,
    algorithm,
    derBitString(signature, 0),
  ]);
  return derPemFromCertDer(certDer);
}

/** RFC 5280 key identifier: SHA-1 of the public key bits. An identifier, not a security hash. */
function keyIdentifier(publicKey: crypto.KeyObject): Buffer {
  // A P-256 public key ends with its uncompressed point: 0x04 and two 32-byte numbers.
  const bits =
    publicKey.asymmetricKeyType === "ec"
      ? (publicKey.export({ type: "spki", format: "der" }) as Buffer).subarray(-65)
      : (publicKey.export({ type: "pkcs1", format: "der" }) as Buffer);
  return crypto.createHash("sha1").update(bits).digest();
}

/** subjectKeyIdentifier (2.5.29.14). */
export function buildSubjectKeyIdExtension(publicKey: crypto.KeyObject): Buffer {
  return derExtension("2.5.29.14", false, derOctetString(keyIdentifier(publicKey)));
}

/** authorityKeyIdentifier (2.5.29.35), keyIdentifier [0]. Python 3.13+ refuses a
 * leaf without it, which kept every service from connecting to Redis. */
export function buildAuthorityKeyIdExtension(issuerKey: crypto.KeyObject): Buffer {
  return derExtension("2.5.29.35", false, derSequence([derTlv(0x80, keyIdentifier(issuerKey))]));
}

export function notAfter(days: number): Date {
  const date = new Date();
  date.setDate(date.getDate() + days);
  return date;
}
