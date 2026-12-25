// The court GLB's step after the export (run by court.py with Node, in the same image; no network):
//   node court.mjs in.glb out.glb --centre <x> <z> [--far 150] [--phone phone.glb]
// It makes the court lighter as optimize.mjs does (its steps 1, 2 and 4), and a phone's copy that is lit as the game
// lights the court: beside what optimize.mjs keeps for a phone it keeps the game's display transform, the map's
// reflection volumes and the panes' own look (PLAYGRIFBALL_hard_light). Its far shapes have fewer triangles (lighterShapes),
// and the court's own coating pictures are JPEGs where that is smaller (coatingJpegs).
// A file of its own: a Spartan's step reads optimize.mjs and extensions.mjs too, so a change there gives every Spartan
// a new id and empties their cache; one here makes the courts anew alone. (optimize.mjs's command line is no longer run.)
import { writeFile } from 'node:fs/promises';
import { pathToFileURL } from 'node:url';
import { Logger, PropertyType } from '@gltf-transform/core';
import { compactPrimitive, dedup, prune, weldPrimitive } from '@gltf-transform/functions';
import { MeshoptSimplifier } from 'meshoptimizer';
import sharp from 'sharp';
import { HARD_LIGHT, INFINITE_COATING, mergePrimitives, PHONE_ENVIRONMENT, ROCK } from './extensions.mjs';
import { GLASS, GlassExtension } from './glass.mjs';
import { FAR_METERS, io, optimize, PHONE_SIDE } from './optimize.mjs';
import { kept } from './kept.mjs';
import { losslessWebp, mapSome, pack } from './pack.mjs';
import { shrinkPictures } from './phone.mjs';

/** What a phone reads of a court's environment: the game's grade (260 KB), what its floor mirrors and the teams' banners
 *  on the scoreboard (260 KB), beside the rest. */
export const PHONE_KEEPS = [...PHONE_ENVIRONMENT, 'display', 'reflectionVolumes', 'teamBanner', 'teamBanners'];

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

/** How far a far shape's surface may move in a phone's copy, in meters: a phone's pixel is 0.2 m wide at 150 m, where they begin. */
export const SHAPE_ERROR = 0.1;
/** How much a turned normal and a moved picture count beside a moved surface (meshoptimizer's attribute weights). */
const NORMAL_WEIGHT = 0.5, PICTURE_WEIGHT = 1;

/** The largest size a far mesh is drawn at: its node's scale times its instances' own. */
function largestScale(node) {
  const scales = node.getExtension('EXT_mesh_gpu_instancing').getAttribute('SCALE');
  let most = 0;
  for (let i = 0; i < scales.getCount(); i++) most = Math.max(most, ...scales.getElement(i, []).map(Math.abs));
  return most * Math.max(...node.getWorldScale().map(Math.abs));
}

/** Where a primitive's vertices are, and beside each what a turned surface shows: its normal and its picture's place. */
function verticesOf(primitive) {
  const position = primitive.getAttribute('POSITION'), count = position.getCount(), element = [];
  const places = new Float32Array(count * 3), looks = new Float32Array(count * 5);
  const read = (attribute, size, into, stride, at) => {
    if (attribute) for (let i = 0; i < count; i++) into.set(attribute.getElement(i, element).slice(0, size), i * stride + at);
  };
  read(position, 3, places, 3, 0);
  read(primitive.getAttribute('NORMAL'), 3, looks, 5, 0);
  read(primitive.getAttribute('TEXCOORD_0'), 2, looks, 5, 3);
  return { places, looks, count };
}

/** A primitive with as few triangles as keep its surface within the error, drawn `scale` times as large as it is. */
function lighter(document, primitive, scale) {
  const { places, looks, count } = verticesOf(primitive), corners = new Uint32Array(primitive.getIndices().getArray());
  const error = Math.min(1, SHAPE_ERROR / (MeshoptSimplifier.getScale(places, 3) * scale));
  const [kept] = MeshoptSimplifier.simplifyWithAttributes(corners, places, 3, looks, 5, [NORMAL_WEIGHT, NORMAL_WEIGHT, NORMAL_WEIGHT, PICTURE_WEIGHT, PICTURE_WEIGHT], null, 0, error, []);
  // A shape smaller than the error would be gone
  if (!kept.length || kept.length === corners.length) return;
  primitive.setIndices(document.createAccessor().setType('SCALAR').setBuffer(document.getRoot().listBuffers()[0]).setArray(count > 65535 ? kept : new Uint16Array(kept)));
  compactPrimitive(primitive);
}

/** Fewer triangles for a phone in the shapes that stand only far from the court (the instanced ones): none of their
 *  surface moves more than SHAPE_ERROR, their normals and pictures weighed too. Sigma Stadium's 10.9 million triangles
 *  become 5.3 million. Returns the triangles of those shapes, before and after. */
export async function lighterShapes(document) {
  await MeshoptSimplifier.ready;
  const sizes = new Map();
  for (const node of document.getRoot().listNodes().filter((n) => n.getMesh() && n.getExtension('EXT_mesh_gpu_instancing')))
    sizes.set(node.getMesh(), Math.max(sizes.get(node.getMesh()) ?? 0, largestScale(node)));
  const primitives = [...sizes.keys()].flatMap((mesh) => mesh.listPrimitives());
  // The export gives most triangles vertices of their own, though they are the same: apart, no triangle has a neighbour
  for (const primitive of primitives) weldPrimitive(primitive);
  const triangles = () => primitives.reduce((sum, p) => sum + p.getIndices().getCount() / 3, 0);
  const before = triangles();
  for (const [mesh, scale] of sizes) for (const primitive of mesh.listPrimitives()) lighter(document, primitive, scale);
  return { before, after: triangles() };
}

/** Of 100. Sigma Stadium's floor from 2 m with its coating's pictures so: the frame changes by 0.9 of 255, no pixel by 24. */
export const COATING_JPEG_QUALITY = 92;

/** The coatings' pictures (their layers' grain and normals, the pieces' wear) as JPEGs with all of their color, where they
 *  hide nothing behind see-through pixels and that is smaller than without loss. Returns how many, and the bytes saved. */
export async function coatingJpegs(document) {
  const pictures = new Set();
  for (const material of document.getRoot().listMaterials()) {
    const coating = material.getExtension(INFINITE_COATING);
    for (const place of coating?.listPlaces() ?? []) pictures.add(coating.getTexture(place));
  }
  const saved = await mapSome([...pictures].filter((texture) => texture.getMimeType() === 'image/png'), async (texture) => {
    const png = Buffer.from(texture.getImage()), webp = await losslessWebp(png);
    if (!webp || !(await sharp(png).stats()).isOpaque) return 0;
    const jpeg = await kept(png, `jpeg ${COATING_JPEG_QUALITY}`, () => sharp(png).removeAlpha().jpeg({ quality: COATING_JPEG_QUALITY, chromaSubsampling: '4:4:4', mozjpeg: true }).toBuffer());
    if (jpeg.length >= webp.length) return 0;
    texture.setImage(new Uint8Array(jpeg)).setMimeType('image/jpeg');
    return webp.length - jpeg.length;
  });
  return { changed: saved.filter((bytes) => bytes > 0).length, saved: saved.reduce((sum, bytes) => sum + bytes, 0) };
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
  const jpegs = await coatingJpegs(document);
  // Both made before either is written: a failure leaves neither
  const court = await packedOrPlain(await client.writeBinary(document));
  let small = null, said = '';
  if (phone) {
    const coatings = await phoneMaterials(document), environment = phoneEnvironment(document), shrunk = shrinkPictures(document, PHONE_SIDE);
    // Its shapes are thinned as they come out of the packing, which rounds coordinates: what is the same vertex is only then the same
    const light = await client.readBinary(new Uint8Array(await packedOrPlain(await client.writeBinary(document)))), shapes = await lighterShapes(light);
    small = await packedOrPlain(await client.writeBinary(light));
    said = `ISR_COURT_PHONE bytes ${small.length} pictures_shrunk ${shrunk} coatings_left_out ${coatings} environment_left_out ${environment} far_triangles ${shapes.before}->${shapes.after}`;
  }
  await writeFile(target, court);
  if (small) {
    await writeFile(phone, small);
    console.log(said);
  }
  console.log(`ISR_COURT_JPEGS pictures ${jpegs.changed} bytes_saved ${jpegs.saved}`);
  console.log(`ISR_COURT_PICTURES ${JSON.stringify(result.pictures.sides)} count ${result.pictures.count} rgba8_mips_mb ${result.pictures.megabytes}`);
  console.log(`ISR_COURT_OPTIMIZED nodes ${result.before.nodes}->${result.after.nodes} draw_calls ${result.before.calls}->${result.after.calls} instanced_meshes ${result.groups} instances ${result.instances} nearest_instance_m ${result.nearest === null ? 'none' : result.nearest.toFixed(1)} largest_picture ${Math.max(0, ...Object.keys(result.pictures.sides).map(Number))}`);
}

if (process.argv[1] && import.meta.url === pathToFileURL(process.argv[1]).href) {
  main(process.argv.slice(2)).catch((error) => {
    console.error(error?.stack ?? String(error));
    process.exit(1);
  });
}
