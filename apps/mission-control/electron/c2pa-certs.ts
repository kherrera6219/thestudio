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
  notAfter,
  signX509Certificate,
} from "./x509";

// The installed app's version of scripts/make_c2pa_cert.py: a signer of its own, so that
// masters carry signed Content Credentials without any setup. Viewers show such a video as
// signed by an unknown signer. A certificate from a CA on the C2PA trust list removes that.

const ORGANIZATION = "theStudio";
// The worker has no network and so adds no timestamp: a signature stops counting when its
// certificate ends. Hence a long life.
const SIGNER_DAYS = 3650;

/** A signer certificate with its CA, and the signer's private key, all PEM. */
export function createC2paSigner(): { chainPem: string; keyPem: string } {
  const issuer = { commonName: `${ORGANIZATION} local C2PA CA`, organization: ORGANIZATION };
  const notBefore = new Date(Date.now() - 5 * 60_000);
  const caKeys = crypto.generateKeyPairSync("ec", { namedCurve: "P-256" });
  const ca = signX509Certificate({
    serial: 1,
    issuer,
    subject: issuer,
    notBefore,
    notAfter: notAfter(SIGNER_DAYS + 1),
    subjectPublicKey: caKeys.publicKey,
    issuerPrivateKey: caKeys.privateKey,
    extensions: [
      derExtension("2.5.29.19", true, derSequence([derBoolean(true)])),
      // keyUsage: digitalSignature, keyCertSign, cRLSign
      derExtension("2.5.29.15", true, derBitString(Buffer.from([0x86]), 1)),
      buildSubjectKeyIdExtension(caKeys.publicKey),
    ],
  });
  const keys = crypto.generateKeyPairSync("ec", { namedCurve: "P-256" });
  const signer = signX509Certificate({
    serial: 2,
    issuer,
    subject: { commonName: `${ORGANIZATION} render signer`, organization: ORGANIZATION },
    notBefore,
    notAfter: notAfter(SIGNER_DAYS),
    subjectPublicKey: keys.publicKey,
    issuerPrivateKey: caKeys.privateKey,
    extensions: [
      derExtension("2.5.29.19", true, derSequence([])),
      // keyUsage: digitalSignature only
      derExtension("2.5.29.15", true, derBitString(Buffer.from([0x80]), 7)),
      // extKeyUsage: emailProtection, one of the uses the C2PA specification accepts
      derExtension("2.5.29.37", false, derSequence([derOid("1.3.6.1.5.5.7.3.4")])),
      buildSubjectKeyIdExtension(keys.publicKey),
      buildAuthorityKeyIdExtension(caKeys.publicKey),
    ],
  });
  return {
    chainPem: signer + ca,
    keyPem: keys.privateKey.export({ type: "pkcs8", format: "pem" }) as string,
  };
}

/** Makes the signer once. Files that are already there, such as a bought certificate, stay. */
export function desktopC2paMount(userData: string) {
  const dir = path.join(userData, "c2pa");
  const chain = path.join(dir, "chain.pem");
  const key = path.join(dir, "key.pem");
  if (!fs.existsSync(chain) && !fs.existsSync(key)) {
    const signer = createC2paSigner();
    fs.mkdirSync(dir, { recursive: true, mode: 0o700 });
    fs.writeFileSync(key, signer.keyPem, { mode: 0o600 });
    fs.writeFileSync(chain, signer.chainPem, { mode: 0o644 });
  }
  return { STUDIO_C2PA_DIR: dir.replaceAll("\\", "/") };
}
