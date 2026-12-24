// The last step over a Spartan's exported GLBs (blender/spartan.py: the model, its light model, the first-person arms):
//   node pictures.mjs model.glb [light.glb ...]
// writes each as <name>.pictures, its PNG pictures as lossless WebP (EXT_texture_webp, which three.js's GLTFLoader reads):
// every channel of every pixel as it was, in about half the bytes. Everything else is copied byte for byte: the skin, the
// clips, the compressed meshes, the material extensions, whose textures keep their numbers. Pictures already JPEG, and
// those WebP cannot hold
// whole or smaller (pack.mjs's losslessWebp), stay as they are.
// The files are given together because they mostly hold the same pictures: one picture is made once.
// Prints "ISR_PICTURES_OPTIMIZED ..."; exits non-zero (and writes nothing) when it could not.
import { createHash } from 'node:crypto';
import { readFile, writeFile } from 'node:fs/promises';
import { pathToFileURL } from 'node:url';
import { losslessWebp, mapSome, padded, readGlb, webpTextures, writeGlb } from './pack.mjs';

const MESHOPT = 'EXT_meshopt_compression';
/** How hard WebP looks: a Spartan has about 100 pictures and a person waits for it, so less than a court's. */
const EFFORT = 2;

/** `bytes` with its PNGs as WebP, how many there were, and how many became WebP. `made`: pictures seen before. */
export async function webpPictures(bytes, made = new Map()) {
  const { json, bin } = readGlb(bytes);
  const images = json.images ?? [], views = json.bufferViews ?? [];
  const stored = views.map((view) => {
    const from = view.extensions?.[MESHOPT] ?? view;
    return from.buffer === 0 ? bin.subarray(from.byteOffset ?? 0, (from.byteOffset ?? 0) + from.byteLength) : null;
  });
  const smaller = await mapSome(images, ({ mimeType, bufferView }) => {
    if (mimeType !== 'image/png' || !stored[bufferView]) return null;
    const png = stored[bufferView], key = createHash('sha256').update(png).digest('hex');
    if (!made.has(key)) made.set(key, losslessWebp(png, EFFORT));
    return made.get(key);
  });
  smaller.forEach((webp, i) => {
    if (!webp) return;
    images[i].mimeType = 'image/webp';
    stored[images[i].bufferView] = webp;
  });
  const parts = [];
  let length = 0;
  views.forEach((view, i) => {
    if (!stored[i]) return; // a compressed view's place in the buffer that is not in the file
    const from = view.extensions?.[MESHOPT] ?? view, whole = padded(stored[i]);
    Object.assign(from, { byteOffset: length, byteLength: stored[i].length });
    parts.push(whole);
    length += whole.length;
  });
  if (json.buffers?.length) json.buffers[0].byteLength = length;
  const webps = webpTextures(json, smaller);
  return { bytes: writeGlb(json, Buffer.concat(parts)), pngs: images.filter((image) => image.mimeType === 'image/png').length + webps, webps };
}

async function main(paths) {
  if (!paths.length) throw new Error('usage: pictures.mjs model.glb [more.glb ...]');
  const made = new Map(), done = [];
  let before = 0, after = 0, pngs = 0, webps = 0;
  for (const path of paths) {
    const source = await readFile(path);
    const file = await webpPictures(source, made);
    before += source.length;
    after += file.bytes.length;
    pngs += file.pngs;
    webps += file.webps;
    done.push([path + '.pictures', file.bytes]);
  }
  // All made before any is written: a failure leaves none
  for (const [path, bytes] of done) await writeFile(path, bytes);
  console.log(`ISR_PICTURES_OPTIMIZED files ${done.length} bytes ${before}->${after} pngs ${pngs} webps ${webps} made ${made.size}`);
}

if (process.argv[1] && import.meta.url === pathToFileURL(process.argv[1]).href) {
  main(process.argv.slice(2)).catch((error) => {
    console.error(error?.stack ?? String(error));
    process.exit(1);
  });
}
