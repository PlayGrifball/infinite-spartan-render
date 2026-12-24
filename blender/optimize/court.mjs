// The court GLB's step after the export (run by court.py with Node, in the same image; no network):
//   node court.mjs in.glb out.glb --centre <x> <z> [--far 150] [--phone phone.glb]
// It makes the court lighter as optimize.mjs does (its steps 1, 2 and 4), and a phone's copy that is lit as the game
// lights the court: beside what optimize.mjs keeps for a phone it keeps the game's display transform, the map's
// reflection volumes and the panes' own look (PLAYGRIFBALL_hard_light).
// A file of its own: a Spartan's step reads optimize.mjs and extensions.mjs too, so a change there gives every Spartan
// a new id and empties their cache; one here makes the courts anew alone. (optimize.mjs's command line is no longer run.)
import { writeFile } from 'node:fs/promises';
import { pathToFileURL } from 'node:url';
import { Logger, PropertyType } from '@gltf-transform/core';
import { dedup, prune } from '@gltf-transform/functions';
import { HARD_LIGHT, INFINITE_COATING, mergePrimitives, PHONE_ENVIRONMENT, ROCK } from './extensions.mjs';
import { GLASS, GlassExtension } from './glass.mjs';
import { FAR_METERS, io, optimize, PHONE_SIDE } from './optimize.mjs';
import { pack } from './pack.mjs';
import { shrinkPictures } from './phone.mjs';

/** What a phone reads of a court's environment: the game's grade (260 KB) and what its floor mirrors, beside the rest. */
export const PHONE_KEEPS = [...PHONE_ENVIRONMENT, 'display', 'reflectionVolumes'];

/** The court's environment with only what a phone reads; how many entries were left out. */
export function phoneEnvironment(document) {
  let removed = 0;
  for (const scene of document.getRoot().listScenes()) {
    const extras = scene.getExtras(), environment = extras?.environment;
    if (!environment || typeof environment !== 'object') continue;
    const entries = Object.entries(environment), kept = entries.filter(([key]) => PHONE_KEEPS.includes(key));
    removed += entries.length - kept.length;
    scene.setExtras({ ...extras, environment: Object.fromEntries(kept) });
  }
  return removed;
}

/** What reads and writes a court's GLB, its panes of glass too. */
export const courtIo = () => io().registerExtensions([GlassExtension]);

/** The coatings and rock layers left out of a phone's copy (it draws the bake) and the panes' mottles (at its 256 texels
 *  they are gone: a pane's one opacity stays), with the pictures only they held. The hard lights stay: a court has a few
 *  panes of them, of a few triangles. How many were left out. */
export async function phoneMaterials(document) {
  const left = [INFINITE_COATING, GLASS, ROCK], root = document.getRoot();
  let removed = 0;
  for (const material of root.listMaterials())
    for (const name of left) {
      if (!material.getExtension(name)) continue;
      material.setExtension(name, null);
      removed++;
    }
  for (const name of left) root.listExtensionsUsed().find((e) => e.extensionName === name)?.dispose();
  // Split by coating, one copy of its material each: alike again, they are one material and one draw
  await document.transform(dedup({ propertyTypes: [PropertyType.MATERIAL] }));
  mergePrimitives(document);
  // prune drops the texture coordinates that no picture of glTF's own is looked up by, a pane's among them, whose
  // pictures are all its extension's. Under a name of their own meanwhile, it leaves them
  const panes = root.listMeshes().flatMap((mesh) => mesh.listPrimitives()).filter((p) => p.getMaterial()?.getExtension(HARD_LIGHT));
  const rename = (from, to) => {
    for (const p of panes) for (const name of p.listSemantics().filter((n) => n.startsWith(from))) p.setAttribute(name.replace(from, to), p.getAttribute(name)).setAttribute(name, null);
  };
  rename('TEXCOORD_', '_PANE_UV_');
  await document.transform(prune({ propertyTypes: [PropertyType.TEXTURE, PropertyType.MATERIAL, PropertyType.ACCESSOR] }));
  rename('_PANE_UV_', 'TEXCOORD_');
  return removed;
}

/** The file packed, or as it is when that fails: a court that is only larger is still the court. */
async function packedOrPlain(bytes) {
  try {
    const packed = await pack(bytes);
    console.log(packed.line);
    return packed.bytes;
  } catch (error) {
    console.log(`ISR_COURT_PACK_FAILED ${String(error?.message ?? error).split('\n')[0]}`);
    return bytes;
  }
}

async function main(argv) {
  const [source, target] = argv, after = (name) => (argv.includes(name) ? argv[argv.indexOf(name) + 1] : null), at = argv.indexOf('--centre');
  const phone = after('--phone'), far = Number(after('--far') ?? FAR_METERS), centre = [Number(argv[at + 1]), Number(argv[at + 2])];
  if (!source || !target || at < 0 || (argv.includes('--phone') && !phone)) throw new Error('usage: court.mjs in.glb out.glb --centre <x> <z> [--far <meters>] [--phone phone.glb]');
  if (![...centre, far].every(Number.isFinite)) throw new Error('--centre needs two numbers, --far one');
  const client = courtIo(), document = await client.read(source);
  document.setLogger(new Logger(Logger.Verbosity.ERROR));
  const result = await optimize(document, { centre, far });
  // Both made before either is written: a failure leaves neither
  const court = await packedOrPlain(await client.writeBinary(document));
  let small = null, said = '';
  if (phone) {
    const coatings = await phoneMaterials(document), environment = phoneEnvironment(document), shrunk = shrinkPictures(document, PHONE_SIDE);
    small = await packedOrPlain(await client.writeBinary(document));
    said = `ISR_COURT_PHONE bytes ${small.length} pictures_shrunk ${shrunk} coatings_left_out ${coatings} environment_left_out ${environment}`;
  }
  await writeFile(target, court);
  if (small) {
    await writeFile(phone, small);
    console.log(said);
  }
  console.log(`ISR_COURT_PICTURES ${JSON.stringify(result.pictures.sides)} count ${result.pictures.count} rgba8_mips_mb ${result.pictures.megabytes}`);
  console.log(`ISR_COURT_OPTIMIZED nodes ${result.before.nodes}->${result.after.nodes} draw_calls ${result.before.calls}->${result.after.calls} instanced_meshes ${result.groups} instances ${result.instances} nearest_instance_m ${result.nearest === null ? 'none' : result.nearest.toFixed(1)} largest_picture ${Math.max(0, ...Object.keys(result.pictures.sides).map(Number))}`);
}

if (process.argv[1] && import.meta.url === pathToFileURL(process.argv[1]).href) {
  main(process.argv.slice(2)).catch((error) => {
    console.error(error?.stack ?? String(error));
    process.exit(1);
  });
}
