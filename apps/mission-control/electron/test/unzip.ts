import yauzl from "yauzl";

/** Every file in a zip, read by a library that did not write it. It checks the checksums. */
export async function unzipTexts(zip: Buffer): Promise<Record<string, string>> {
  const found: Record<string, string> = {};
  const file = await yauzl.fromBufferPromise(zip);
  for await (const entry of file.eachEntry()) {
    const chunks: Buffer[] = [];
    for await (const chunk of await file.openReadStreamPromise(entry)) chunks.push(chunk as Buffer);
    found[entry.fileName] = Buffer.concat(chunks).toString("utf-8");
  }
  return found;
}
