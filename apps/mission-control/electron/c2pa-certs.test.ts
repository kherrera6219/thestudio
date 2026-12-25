import { X509Certificate, createPrivateKey } from "crypto";
import fs from "fs";
import os from "os";
import path from "path";
import { expect, it } from "vitest";

import { createC2paSigner, desktopC2paMount } from "./c2pa-certs";

it("makes a signer certificate that its own CA signed", () => {
  const { chainPem, keyPem } = createC2paSigner();
  const [signer, ca] = chainPem
    .split(/(?<=-----END CERTIFICATE-----\n)/)
    .filter(Boolean)
    .map((pem) => new X509Certificate(pem));

  expect(ca.ca).toBe(true);
  expect(signer.ca).toBe(false);
  expect(signer.verify(ca.publicKey)).toBe(true);
  expect(signer.checkIssued(ca)).toBe(true);
  expect(signer.checkPrivateKey(createPrivateKey(keyPem))).toBe(true);
  expect(signer.subject).toContain("O=theStudio");
  // emailProtection, which the C2PA specification accepts for a signer
  expect(signer.keyUsage).toEqual(["1.3.6.1.5.5.7.3.4"]);
});

it("makes the signer once and leaves a bought certificate alone", () => {
  const userData = fs.mkdtempSync(path.join(os.tmpdir(), "c2pa-"));
  const { STUDIO_C2PA_DIR: dir } = desktopC2paMount(userData);
  expect(dir).not.toContain("\\");
  const chain = path.join(userData, "c2pa", "chain.pem");
  expect(fs.readFileSync(chain, "utf-8")).toContain("BEGIN CERTIFICATE");

  fs.writeFileSync(chain, "bought");
  desktopC2paMount(userData);
  expect(fs.readFileSync(chain, "utf-8")).toBe("bought");
});
