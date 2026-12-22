// The light Spartan's step after the export (run by spartan.py with Node, in the same image; no network):
//   node spartan.mjs in.glb out.glb [--phone phone.glb]
// 1. Its meshes are compressed (EXT_meshopt_compression, by filters: no quantizing, which would move an animated
//    node's mesh onto a new nameless child, and a viewer finds a weapon by its node).
// 2. With --phone, a copy whose pictures are PHONE_SIDE at most (phone.mjs) is written there too.
// The PLAYGRIFBALL_energy_sword (rig.py) and PLAYGRIFBALL_infinite_coating (coating.py) material extensions are kept,
// with their textures and samplers; the phone copy leaves the coating out (a phone draws the bake) with its pictures.
// Prints "ISR_LITE_OPTIMIZED ..." with what it did; exits non-zero (and writes nothing) when it could not.
import { writeFile } from 'node:fs/promises';
import { pathToFileURL } from 'node:url';
import { Logger } from '@gltf-transform/core';
import { EXTMeshoptCompression } from '@gltf-transform/extensions';
import { reorder } from '@gltf-transform/functions';
import { MeshoptDecoder, MeshoptEncoder } from 'meshoptimizer';
import { io as courtIo } from './optimize.mjs';
import { withoutCoatings } from './extensions.mjs';
import { shrinkPictures } from './phone.mjs';

/** The largest side of a phone copy's pictures: what a phone shows a Spartan's at (the Grif theater's phone cap). */
export const PHONE_SIDE = 128;

export { ENERGY_SWORD, EnergySword, EnergySwordExtension, INFINITE_COATING, InfiniteCoating, InfiniteCoatingExtension, mergePrimitives, texturePlaces, withoutCoatings } from './extensions.mjs';

export function io() {
  return courtIo();
}

/** Compresses the meshes of `document` by meshopt's filters, leaving its nodes as they are. */
export async function compress(document) {
  await MeshoptEncoder.ready;
  await MeshoptDecoder.ready;
  await document.transform(reorder({ encoder: MeshoptEncoder, target: 'size' }));
  document.createExtension(EXTMeshoptCompression).setRequired(true).setEncoderOptions({ method: EXTMeshoptCompression.EncoderMethod.FILTER });
}

async function main(argv) {
  const [source, target] = argv;
  const at = argv.indexOf('--phone');
  const phone = at < 0 ? null : argv[at + 1];
  if (!source || !target || (at >= 0 && !phone)) throw new Error('usage: spartan.mjs in.glb out.glb [--phone phone.glb]');
  const client = io();
  const document = await client.read(source);
  document.setLogger(new Logger(Logger.Verbosity.ERROR));
  await compress(document);
  // Both made before either is written: a failure leaves neither
  const light = await client.writeBinary(document);
  let small = null, shrunk = 0;
  if (phone) {
    await withoutCoatings(document);
    shrunk = shrinkPictures(document, PHONE_SIDE);
    small = await client.writeBinary(document);
  }
  await writeFile(target, light);
  if (small) await writeFile(phone, small);
  console.log(`ISR_LITE_OPTIMIZED bytes ${light.length}${small ? ` phone_bytes ${small.length} phone_pictures_shrunk ${shrunk}` : ''}`);
}

if (process.argv[1] && import.meta.url === pathToFileURL(process.argv[1]).href) {
  main(process.argv.slice(2)).catch((error) => {
    console.error(error?.stack ?? String(error));
    process.exit(1);
  });
}
