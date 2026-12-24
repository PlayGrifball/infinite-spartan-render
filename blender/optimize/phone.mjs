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

// sRGB to linear light, by byte; and back
const LINEAR = Float64Array.from({ length: 256 }, (_, i) => {
  const c = i / 255;
  return c <= 0.04045 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4;
});
const toSrgb = (l) => Math.round(255 * (l <= 0.0031308 ? l * 12.92 : 1.055 * l ** (1 / 2.4) - 0.055));

/** A summed pixel's RGB as `kind` reads it: colour ('srgb') in linear light, a normal map's as a unit vector, data as it is. */
const KINDS = {
  data: { read: (v) => v, write: (sum, count) => sum.map((s) => Math.round(s / count)) },
  srgb: { read: (v) => LINEAR[v], write: (sum, count) => sum.map((s) => toSrgb(s / count)) },
  normal: {
    read: (v) => v / 255 * 2 - 1,
    write: (sum) => {
      const length = Math.hypot(...sum) || 1;
      return sum.map((s) => Math.round((s / length + 1) / 2 * 255));
    },
  },
};

/** The average RGBA of the source pixels in [left, right) x [top, bottom), written at `at` in `out`; its RGB read as `kind`. */
function average(pixels, sourceWidth, [left, right], [top, bottom], out, at, kind) {
  const { read, write } = KINDS[kind];
  const rgb = [0, 0, 0];
  let alpha = 0;
  for (let sy = top; sy < bottom; sy++)
    for (let sx = left; sx < right; sx++) {
      const i = (sy * sourceWidth + sx) * 4;
      for (let c = 0; c < 3; c++) rgb[c] += read(pixels[i + c]);
      alpha += pixels[i + 3];
    }
  const count = (bottom - top) * (right - left);
  out.set([...write(rgb, count), Math.round(alpha / count)], at);
}

/** RGBA pixels made `width` x `height` (smaller) by averaging the pixels each new one covers: colour ('srgb') in
 *  linear light, a normal map's ('normal') turned back to unit length, anything else ('data') as it is. */
export function boxShrink(pixels, sourceWidth, sourceHeight, width, height, kind = 'data') {
  const out = new Uint8Array(width * height * 4);
  for (let y = 0; y < height; y++) {
    const rows = span(y, height, sourceHeight);
    for (let x = 0; x < width; x++) average(pixels, sourceWidth, span(x, width, sourceWidth), rows, out, (y * width + x) * 4, kind);
  }
  return out;
}

/** A picture's width and height from its PNG, JPEG or lossless WebP header. */
export function pictureSize(bytes) {
  if (bytes[0] === 0x89) return [bytes.readUInt32BE(16), bytes.readUInt32BE(20)];
  if (bytes.toString('latin1', 8, 16) === 'WEBPVP8L') {
    // Two 14-bit numbers after the chunk's length and a signature byte, each one less than the side
    const sides = bytes.readUInt32LE(21);
    return [(sides & 0x3fff) + 1, ((sides >>> 14) & 0x3fff) + 1];
  }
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
export function shrinkPicture(bytes, mimeType, side, kind = 'data') {
  const png = mimeType === 'image/png', jpg = mimeType === 'image/jpeg';
  if (!png && !jpg) return null;
  // Read from its header first: most of a court's pictures are small already and need no decoding
  const [w, h] = pictureSize(Buffer.from(bytes));
  if (w > 0 && Math.max(w, h) <= side) return null;
  const decoded = png ? PNG.sync.read(Buffer.from(bytes)) : jpeg.decode(bytes, { useTArray: true, formatAsRGBA: true, maxMemoryUsageInMB: 1024 });
  const [width, height] = shrunkSize(decoded.width, decoded.height, side);
  if (width === decoded.width && height === decoded.height) return null;
  const data = boxShrink(decoded.data, decoded.width, decoded.height, width, height, kind);
  if (png) {
    const out = new PNG({ width, height });
    out.data = Buffer.from(data);
    return new Uint8Array(PNG.sync.write(out));
  }
  return new Uint8Array(jpeg.encode({ data, width, height }, JPEG_QUALITY).data);
}

/** Makes every picture of `document` at most `side` on its longer side. Returns how many were made smaller. */
/** How each of a file's pictures is read, by its materials: Map(texture -> 'normal' | 'srgb' | 'data'). */
export function kindsOf(document) {
  const kinds = new Map();
  for (const material of document.getRoot().listMaterials()) {
    for (const texture of [material.getBaseColorTexture(), material.getEmissiveTexture()]) if (texture && !kinds.has(texture)) kinds.set(texture, 'srgb');
    const normal = material.getNormalTexture();
    if (normal) kinds.set(normal, 'normal');
  }
  return kinds;
}

export function shrinkPictures(document, side) {
  let shrunk = 0;
  const kinds = kindsOf(document);
  for (const texture of document.getRoot().listTextures()) {
    const smaller = shrinkPicture(texture.getImage(), texture.getMimeType(), side, kinds.get(texture) ?? 'data');
    if (!smaller) continue;
    texture.setImage(smaller);
    shrunk++;
  }
  return shrunk;
}
