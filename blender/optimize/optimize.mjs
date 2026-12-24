// The court GLB's step after the export (run by court.py with Node, in the same image; no network):
//   node optimize.mjs in.glb out.glb --centre <x> <z> [--far 150] [--phone phone.glb]
// 1. Objects that stand only far from the court (beyond --far meters from --centre on the ground, to their nearest
//    corner, the way the export measures it) and share a mesh with another such object become one EXT_mesh_gpu_instancing
//    node. Objects nearer are left as they are: a viewer hides single near walls and pieces that stand between the camera
//    and a player, by mesh.
// 2. Meshes are quantized (KHR_mesh_quantization) and compressed (EXT_meshopt_compression).
// 3. With --phone, a copy whose pictures are PHONE_SIDE at most (phone.mjs) is written there too.
// 4. Both are packed (pack.mjs): vertices that are the same are one, copies of a block share what they have in common,
//    and pictures are stored as lossless WebP. A file that cannot be packed is written as it is ("ISR_COURT_PACK_FAILED").
// The near surfaces' PLAYGRIFBALL_infinite_coating (coating.py) is kept, with its textures; the phone copy leaves it out
// (a phone draws the bake) with its pictures (extensions.mjs), and the environment's game sky, display transform and
// beacon effect, which a phone does not draw either.
// Prints "ISR_COURT_OPTIMIZED ..." with what it did; exits non-zero (and writes nothing) when it could not.
import { writeFile } from 'node:fs/promises';
import { pathToFileURL } from 'node:url';
import { Logger, NodeIO } from '@gltf-transform/core';
import { ALL_EXTENSIONS, EXTMeshGPUInstancing } from '@gltf-transform/extensions';
import { meshopt } from '@gltf-transform/functions';
import { MeshoptDecoder, MeshoptEncoder } from 'meshoptimizer';
import { mat3, mat4, quat } from 'gl-matrix';
import { EXTENSIONS, withoutCoatings, withoutDesktopEnvironment } from './extensions.mjs';
import { pack } from './pack.mjs';
import { pictureSize, shrinkPictures } from './phone.mjs';

export { pictureSize };

export const FAR_METERS = 150;
/** The largest side of a phone copy's pictures: what a phone shows a court's at (the Grif theater's phone cap). */
export const PHONE_SIDE = 256;

function cross(o, a, b) {
  return (a[0] - o[0]) * (b[1] - o[1]) - (a[1] - o[1]) * (b[0] - o[0]);
}

/** The convex outline of 2D points (monotone chain), counter-clockwise. */
export function hull(points) {
  const sorted = [...points].sort((a, b) => a[0] - b[0] || a[1] - b[1]);
  if (sorted.length < 3) return sorted;
  const half = (list) => {
    const out = [];
    for (const p of list) {
      while (out.length >= 2 && cross(out[out.length - 2], out[out.length - 1], p) <= 0) out.pop();
      out.push(p);
    }
    out.pop();
    return out;
  };
  return [...half(sorted), ...half([...sorted].reverse())];
}

function segmentDistance(a, b) {
  // distance from the origin to the segment a-b
  const dx = b[0] - a[0], dy = b[1] - a[1];
  const length = dx * dx + dy * dy;
  const t = length === 0 ? 0 : Math.max(0, Math.min(1, -(a[0] * dx + a[1] * dy) / length));
  return Math.hypot(a[0] + t * dx, a[1] + t * dy);
}

/** How far the point `centre` [x, z] is on the ground from what `corners` ([x, y, z] each) span: 0 when it is under or over it. */
export function groundDistance(corners, centre) {
  const outline = hull(corners.map((c) => [c[0] - centre[0], c[2] - centre[1]]));
  if (outline.length === 0) return Infinity;
  if (outline.length >= 3 && outline.every((p, i) => cross(p, outline[(i + 1) % outline.length], [0, 0]) >= 0)) return 0;
  return Math.min(...outline.map((p, i) => segmentDistance(p, outline[(i + 1) % outline.length])));
}

/** The lowest and highest corner of a mesh's positions, as every primitive's accessor says. */
export function meshBox(mesh) {
  const min = [Infinity, Infinity, Infinity], max = [-Infinity, -Infinity, -Infinity];
  for (const prim of mesh.listPrimitives()) {
    const position = prim.getAttribute('POSITION');
    if (!position) continue;
    const lo = position.getMin([]), hi = position.getMax([]);
    for (let i = 0; i < 3; i++) {
      min[i] = Math.min(min[i], lo[i]);
      max[i] = Math.max(max[i], hi[i]);
    }
  }
  return [min, max];
}

function boxCorners(box, world) {
  const out = [];
  for (const x of [box[0][0], box[1][0]]) for (const y of [box[0][1], box[1][1]]) for (const z of [box[0][2], box[1][2]]) {
    out.push([
      world[0] * x + world[4] * y + world[8] * z + world[12],
      world[1] * x + world[5] * y + world[9] * z + world[13],
      world[2] * x + world[6] * y + world[10] * z + world[14],
    ]);
  }
  return out;
}

/** A world matrix as translation, rotation and scale (null for a mirror image: three.js draws an instance of one inside out). */
export function decompose(world) {
  if (mat4.determinant(world) <= 0) return null;
  const scale = [Math.hypot(world[0], world[1], world[2]), Math.hypot(world[4], world[5], world[6]), Math.hypot(world[8], world[9], world[10])];
  if (scale.some((s) => !(s > 0))) return null;
  const rotation = mat3.fromValues(
    world[0] / scale[0], world[1] / scale[0], world[2] / scale[0],
    world[4] / scale[1], world[5] / scale[1], world[6] / scale[1],
    world[8] / scale[2], world[9] / scale[2], world[10] / scale[2]);
  return { translation: [world[12], world[13], world[14]], rotation: Array.from(quat.normalize(quat.create(), quat.fromMat3(quat.create(), rotation))), scale };
}

/** Which mesh nodes stand only far from the court, grouped by mesh: Map(mesh -> [{node, world, parts}]), the groups
 *  of 2 or more only. A node nearer than `far`, with children, or a mirror image is never in one. */
export function farGroups(document, centre, far = FAR_METERS) {
  const boxes = new Map();
  const groups = new Map();
  for (const node of document.getRoot().listNodes()) {
    const mesh = node.getMesh();
    if (!mesh || node.listChildren().length || node.getExtension('EXT_mesh_gpu_instancing')) continue;
    if (!boxes.has(mesh)) boxes.set(mesh, meshBox(mesh));
    const world = node.getWorldMatrix();
    const distance = groundDistance(boxCorners(boxes.get(mesh), world), centre);
    if (distance <= far) continue;
    const parts = decompose(world);
    if (!parts) continue;
    if (!groups.has(mesh)) groups.set(mesh, []);
    groups.get(mesh).push({ node, parts, distance });
  }
  for (const [mesh, nodes] of groups) if (nodes.length < 2) groups.delete(mesh);
  return groups;
}

/** Replaces each far group's nodes with one instanced node. Returns {groups, instances}. */
export function instanceFar(document, centre, far = FAR_METERS) {
  const groups = farGroups(document, centre, far);
  if (!groups.size) return { groups: 0, instances: 0, nearest: null };
  const extension = document.createExtension(EXTMeshGPUInstancing).setRequired(true);
  const buffer = document.getRoot().listBuffers()[0] ?? document.createBuffer();
  const scene = document.getRoot().getDefaultScene() ?? document.getRoot().listScenes()[0];
  let instances = 0, nearest = Infinity;
  const attribute = (type, values) => document.createAccessor().setType(type).setArray(new Float32Array(values.flat())).setBuffer(buffer);
  for (const [mesh, members] of groups) {
    const batch = extension.createInstancedMesh()
      .setAttribute('TRANSLATION', attribute('VEC3', members.map((m) => m.parts.translation)))
      .setAttribute('ROTATION', attribute('VEC4', members.map((m) => m.parts.rotation)))
      .setAttribute('SCALE', attribute('VEC3', members.map((m) => m.parts.scale)));
    scene.addChild(document.createNode(members[0].node.getName() || mesh.getName() || 'far').setMesh(mesh).setExtension('EXT_mesh_gpu_instancing', batch));
    instances += members.length;
    for (const { distance } of members) nearest = Math.min(nearest, distance);
    for (const { node } of members) node.dispose();
  }
  return { groups: groups.size, instances, nearest };
}

/** The file's pictures: how many there are of each side (the longer one) and what they take decoded (RGBA8 with mips, MB). */
export function pictures(document) {
  const sides = {};
  let texels = 0;
  for (const texture of document.getRoot().listTextures()) {
    const [w, h] = pictureSize(Buffer.from(texture.getImage()));
    sides[Math.max(w, h)] = (sides[Math.max(w, h)] ?? 0) + 1;
    texels += w * h;
  }
  return { count: Object.values(sides).reduce((a, b) => a + b, 0), sides, megabytes: Math.round(texels * 4 * (4 / 3) / 1e5) / 10 };
}

/** What a viewer draws if it draws everything: mesh nodes (an instanced one counts once) and their primitives. */
export function drawCalls(document) {
  let nodes = 0, calls = 0, instanced = 0;
  for (const node of document.getRoot().listNodes()) {
    const mesh = node.getMesh();
    if (!mesh) continue;
    nodes++;
    calls += mesh.listPrimitives().length;
    if (node.getExtension('EXT_mesh_gpu_instancing')) instanced++;
  }
  return { nodes, calls, instanced };
}

export function io() {
  return new NodeIO().registerExtensions([...ALL_EXTENSIONS, ...EXTENSIONS]).registerDependencies({ 'meshopt.decoder': MeshoptDecoder, 'meshopt.encoder': MeshoptEncoder });
}

export async function optimize(document, { centre, far = FAR_METERS }) {
  await MeshoptEncoder.ready;
  await MeshoptDecoder.ready;
  const before = drawCalls(document);
  const instanced = instanceFar(document, centre, far);
  // positions to 16 bits of their mesh's box (a millimeter for a floor 60 m across), the rest as meshopt's high level asks
  await document.transform(meshopt({ encoder: MeshoptEncoder, level: 'high', quantizePosition: 16, quantizeTexcoord: 14 }));
  return { before, after: drawCalls(document), pictures: pictures(document), ...instanced };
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
  const [source, target] = argv;
  const at = argv.indexOf('--centre');
  const phoneAt = argv.indexOf('--phone');
  const phone = phoneAt < 0 ? null : argv[phoneAt + 1];
  if (!source || !target || at < 0 || (phoneAt >= 0 && !phone)) throw new Error('usage: optimize.mjs in.glb out.glb --centre <x> <z> [--far <meters>] [--phone phone.glb]');
  const centre = [Number(argv[at + 1]), Number(argv[at + 2])];
  if (centre.some((v) => !Number.isFinite(v))) throw new Error('--centre needs two numbers');
  const farAt = argv.indexOf('--far');
  const far = farAt < 0 ? FAR_METERS : Number(argv[farAt + 1]);
  const client = io();
  const document = await client.read(source);
  document.setLogger(new Logger(Logger.Verbosity.ERROR));
  const result = await optimize(document, { centre, far });
  // always a GLB, whatever the target's name: NodeIO writes a .gltf and its files beside it for any other extension.
  // Both made before either is written: a failure leaves neither
  const court = await packedOrPlain(await client.writeBinary(document));
  let small = null, shrunk = 0;
  let coatings = 0, environment = 0;
  if (phone) {
    coatings = await withoutCoatings(document);
    environment = withoutDesktopEnvironment(document);
    shrunk = shrinkPictures(document, PHONE_SIDE);
    small = await packedOrPlain(await client.writeBinary(document));
  }
  await writeFile(target, court);
  if (small) await writeFile(phone, small);
  if (small) console.log(`ISR_COURT_PHONE bytes ${small.length} pictures_shrunk ${shrunk} coatings_left_out ${coatings} environment_left_out ${environment}`);
  console.log(`ISR_COURT_PICTURES ${JSON.stringify(result.pictures.sides)} count ${result.pictures.count} rgba8_mips_mb ${result.pictures.megabytes}`);
  console.log(`ISR_COURT_OPTIMIZED nodes ${result.before.nodes}->${result.after.nodes} draw_calls ${result.before.calls}->${result.after.calls} instanced_meshes ${result.groups} instances ${result.instances} nearest_instance_m ${result.nearest === null ? 'none' : result.nearest.toFixed(1)} largest_picture ${Math.max(0, ...Object.keys(result.pictures.sides).map(Number))}`);
}

if (process.argv[1] && import.meta.url === pathToFileURL(process.argv[1]).href) {
  main(process.argv.slice(2)).catch((error) => {
    console.error(error?.stack ?? String(error));
    process.exit(1);
  });
}
