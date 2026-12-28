/** A picture from the person's disk, made small enough to send and without what hides in it. */

const LONGEST_SIDE = 1536;
// In base64 it must fit in a request of 2 MB together with everything else.
const MAX_BASE64 = 1_400_000;

/**
 * The picture as base64 JPEG. It is drawn again, so the place and the camera a photo carries
 * stay on this PC.
 */
export async function pictureForUpload(file: Blob): Promise<string> {
  const bitmap = await createImageBitmap(file).catch(() => {
    throw new Error("This file is not a picture that can be read. Use a PNG, JPEG or WebP.");
  });
  const scale = Math.min(1, LONGEST_SIDE / Math.max(bitmap.width, bitmap.height));
  const canvas = document.createElement("canvas");
  canvas.width = Math.max(1, Math.round(bitmap.width * scale));
  canvas.height = Math.max(1, Math.round(bitmap.height * scale));
  const context = canvas.getContext("2d");
  if (!context) throw new Error("The picture could not be prepared.");
  context.fillStyle = "white"; // JPEG has no see-through parts
  context.fillRect(0, 0, canvas.width, canvas.height);
  context.drawImage(bitmap, 0, 0, canvas.width, canvas.height);
  bitmap.close();
  for (const quality of [0.9, 0.75, 0.55, 0.35]) {
    const data = canvas.toDataURL("image/jpeg", quality).split(",")[1] ?? "";
    if (data && data.length <= MAX_BASE64) return data;
  }
  throw new Error("The picture is too large. Use a smaller one.");
}
