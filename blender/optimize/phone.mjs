// A model's phone copy: the same file with its pictures made small. A phone shows a Spartan's pictures at 128 px and a
// court's at 256, but a picture can only be made smaller on the phone once it is decoded at full size: eight Spartans'
// 2048 px atlases decoded at once were more memory than a phone's tab has. Made here, once, a phone never gets a
// larger picture than it shows.
import jpeg from 'jpeg-js';
import { PNG } from 'pngjs';

/** JPEG quality of a shrunk picture: the size it is shown at hides any less. */
export const JPEG_QUALITY = 90;

/** The width and height a `width` x `height` picture has when its longer side is at most `side` (never larger). */
export function shrunkSize(width, height, side) {
  const scale = Math.min(1, side / Math.max(width, height));
  return [Math.max(1, Math.round(width * scale)), Math.max(1, Math.round(height * scale))];
}

/** The source pixels new pixel `i` of `size` covers along one side of `sourceSize`: [first, past the last). */
function span(i, size, sourceSize) {
  const first = Math.floor((i * sourceSize) / size);
  return [first, Math.max(first + 1, Math.floor(((i + 1) * sourceSize) / size))];
}

/** The average RGBA of the source pixels in [left, right) x [top, bottom), written at `at` in `out`. */
function average(pixels, sourceWidth, [left, right], [top, bottom], out, at) {
  const sum = [0, 0, 0, 0];
  for (let sy = top; sy < bottom; sy++)
    for (let sx = left; sx < right; sx++)
      for (let c = 0; c < 4; c++) sum[c] += pixels[(sy * sourceWidth + sx) * 4 + c];
  const count = (bottom - top) * (right - left);
  for (let c = 0; c < 4; c++) out[at + c] = Math.round(sum[c] / count);
}

/** RGBA pixels made `width` x `height` (smaller) by averaging the pixels each new one covers. */
export function boxShrink(pixels, sourceWidth, sourceHeight, width, height) {
  const out = new Uint8Array(width * height * 4);
  for (let y = 0; y < height; y++) {
    const rows = span(y, height, sourceHeight);
    for (let x = 0; x < width; x++) average(pixels, sourceWidth, span(x, width, sourceWidth), rows, out, (y * width + x) * 4);
  }
  return out;
}

/** A picture's width and height from its PNG or JPEG header. */
export function pictureSize(bytes) {
  if (bytes[0] === 0x89) return [bytes.readUInt32BE(16), bytes.readUInt32BE(20)];
  for (let i = 2; i + 9 < bytes.length;) {
    if (bytes[i] !== 0xff) { i++; continue; }
    const marker = bytes[i + 1];
    if (marker >= 0xc0 && marker <= 0xc2) return [bytes.readUInt16BE(i + 7), bytes.readUInt16BE(i + 5)];
    i += 2 + bytes.readUInt16BE(i + 2);
  }
  return [0, 0];
}

/** A PNG or JPEG picture whose longer side is at most `side`, in its own format; null when it is that small already
 *  (or not a PNG or a JPEG, which is left as it is). */
export function shrinkPicture(bytes, mimeType, side) {
  const png = mimeType === 'image/png', jpg = mimeType === 'image/jpeg';
  if (!png && !jpg) return null;
  // Read from its header first: most of a court's pictures are small already and need no decoding
  const [w, h] = pictureSize(Buffer.from(bytes));
  if (w > 0 && Math.max(w, h) <= side) return null;
  const decoded = png ? PNG.sync.read(Buffer.from(bytes)) : jpeg.decode(bytes, { useTArray: true, formatAsRGBA: true, maxMemoryUsageInMB: 1024 });
  const [width, height] = shrunkSize(decoded.width, decoded.height, side);
  if (width === decoded.width && height === decoded.height) return null;
  const data = boxShrink(decoded.data, decoded.width, decoded.height, width, height);
  if (png) {
    const out = new PNG({ width, height });
    out.data = Buffer.from(data);
    return new Uint8Array(PNG.sync.write(out));
  }
  return new Uint8Array(jpeg.encode({ data, width, height }, JPEG_QUALITY).data);
}

/** Makes every picture of `document` at most `side` on its longer side. Returns how many were made smaller. */
export function shrinkPictures(document, side) {
  let shrunk = 0;
  for (const texture of document.getRoot().listTextures()) {
    const smaller = shrinkPicture(texture.getImage(), texture.getMimeType(), side);
    if (!smaller) continue;
    texture.setImage(smaller);
    shrunk++;
  }
  return shrunk;
}
