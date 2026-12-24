// A finished court GLB packed smaller, with nothing in it changed that a viewer could show:
//   node pack.mjs in.glb out.glb
// (optimize.mjs packs a court and its phone copy with this before it writes them.) It works on the file itself, not
// through gltf-transform, so what it does not name stays byte for byte as it was. It does four things:
// 1. Welds. The export gives nearly every triangle its own three vertices; the ones that are the same in every attribute,
//    byte for byte, become one. No position, normal or coordinate changes.
// 2. Shares. The copies of a block that differ only in how often its swatches repeat (retile.py: one float coordinate
//    set each) name one set of positions, normals, other coordinates and indices, and keep their own coordinates.
// 3. Rounds the float coordinates to 1/65536 (packCoordinates), which lets meshopt's exponential filter pack them. A
//    set with numbers too large for that keeps its floats.
// 4. Stores PNG pictures as lossless WebP (EXT_texture_webp), every pixel's four channels as they were, also those in
//    the scene's environment (data: addresses), where that is smaller; a picture that is in the file twice, once.
// Prints "ISR_COURT_PACKED ..." with what it did.
import { readFile, writeFile } from 'node:fs/promises';
import { pathToFileURL } from 'node:url';
import { MeshoptDecoder, MeshoptEncoder } from 'meshoptimizer';
import sharp from 'sharp';

const MESHOPT = 'EXT_meshopt_compression';
const WEBP = 'EXT_texture_webp';
const FLOAT = 5126, UINT16 = 5123, UINT32 = 5125, TRIANGLES = 4;
const COMPONENT_BYTES = { 5120: 1, 5121: 1, 5122: 2, 5123: 2, 5125: 4, 5126: 4 };
const COMPONENTS = { SCALAR: 1, VEC2: 2, VEC3: 3, VEC4: 4 };

/** Float texture coordinates are rounded to 1/65536: 1/128 of a texel of a 512 px picture, half that off at most. A GPU
 *  finds its place between two texels to 1/256 of one, so what is lost is less than it can show. */
export const TEXCOORD_STEP_BITS = 16;
/** The largest whole number of steps the filter's 24-bit signed mantissa holds. */
const LARGEST_MANTISSA = 2 ** 23 - 1;
/** How many pictures are encoded at once. */
const AT_ONCE = 4;
/** WebP's effort (0 to 6): the last levels take most of the time for the last percent. */
const EFFORT = 4;

/** A GLB's JSON and its binary chunk. */
export function readGlb(bytes) {
  const file = Buffer.from(bytes.buffer, bytes.byteOffset, bytes.byteLength);
  if (file.length < 20 || file.readUInt32LE(0) !== 0x46546c67) throw new Error('not a GLB');
  const length = file.readUInt32LE(12);
  const json = JSON.parse(file.toString('utf8', 20, 20 + length));
  const at = 20 + length;
  return { json, bin: at + 8 <= file.length ? file.subarray(at + 8, at + 8 + file.readUInt32LE(at)) : Buffer.alloc(0) };
}

/** `bytes` with as many `fill` after them as make their length a multiple of 4. */
const padded = (bytes, fill = 0) => (bytes.length % 4 ? Buffer.concat([bytes, Buffer.alloc(4 - (bytes.length % 4), fill)]) : bytes);

export function writeGlb(json, bin) {
  const text = padded(Buffer.from(JSON.stringify(json)), 0x20), data = padded(bin);
  const header = Buffer.alloc(20), chunk = Buffer.alloc(8);
  [0x46546c67, 2, 28 + text.length + data.length, text.length, 0x4e4f534a].forEach((v, i) => header.writeUInt32LE(v, i * 4));
  chunk.writeUInt32LE(data.length, 0);
  chunk.writeUInt32LE(0x004e4942, 4);
  return Buffer.concat([header, text, chunk, data]);
}

/** Float coordinates as the exponential filter's words (8 bits of exponent, 24 of mantissa), rounded to the step; null
 *  when one is too large for it (over 128 repeats: a surface kilometers across), where a coarser step would show. */
export function packCoordinates(floats) {
  const scale = 2 ** TEXCOORD_STEP_BITS, exponent = ((-TEXCOORD_STEP_BITS & 0xff) << 24) >>> 0;
  if (!floats.every((v) => Math.abs(v) * scale <= LARGEST_MANTISSA)) return null;
  return Uint32Array.from(floats, (v) => (exponent | (Math.round(v * scale) & 0xffffff)) >>> 0);
}

/** A PNG as lossless WebP, the colour under see-through pixels kept too; null when that is no smaller, when WebP
 *  would not hold all of it (it has 8 bits a channel), or when it cannot be read (it then stays as it is). */
export async function losslessWebp(png) {
  const BITS_AT = 24; // in a PNG's header
  if (png[BITS_AT] > 8) return null;
  const webp = await sharp(png).webp({ lossless: true, exact: true, effort: EFFORT }).toBuffer().catch(() => null);
  return webp && webp.length < png.length ? webp : null;
}

/** Reads a file's buffer views and accessors as they are stored: a filtered view's words before its filter, so that
 *  writing them again under the same filter gives the same numbers. */
class Reader {
  constructor(json, bin) {
    this.json = json;
    this.bin = bin;
    this.views = new Map();
  }

  stored(index) {
    const view = this.json.bufferViews[index];
    const from = view.extensions?.[MESHOPT] ?? view;
    return this.bin.subarray(from.byteOffset ?? 0, (from.byteOffset ?? 0) + from.byteLength);
  }

  view(index) {
    if (!this.views.has(index)) {
      const packed = this.json.bufferViews[index].extensions?.[MESHOPT];
      let bytes = this.stored(index);
      if (packed) {
        const out = new Uint8Array(packed.count * packed.byteStride);
        MeshoptDecoder.decodeGltfBuffer(out, packed.count, packed.byteStride, bytes, packed.mode, 'NONE');
        bytes = Buffer.from(out.buffer);
      }
      this.views.set(index, bytes);
    }
    return this.views.get(index);
  }

  /** An accessor's rows: their bytes, the bytes from one to the next, how many of them count, and their filter. */
  rows(index) {
    const accessor = this.json.accessors[index];
    const view = this.json.bufferViews[accessor.bufferView];
    const size = COMPONENT_BYTES[accessor.componentType] * COMPONENTS[accessor.type];
    const filter = view.extensions?.[MESHOPT]?.filter;
    const stride = view.byteStride ?? size;
    return { accessor, bytes: this.view(accessor.bufferView), offset: accessor.byteOffset ?? 0, stride, size: filter && filter !== 'NONE' ? stride : size, filter: filter ?? 'NONE' };
  }

  /** The vertex each corner of a primitive names. */
  indices(primitive) {
    if (primitive.indices === undefined) return Uint32Array.from({ length: this.json.accessors[primitive.attributes.POSITION].count }, (_, i) => i);
    const { accessor, bytes, offset } = this.rows(primitive.indices);
    const read = { [UINT32]: (at) => bytes.readUInt32LE(at), [UINT16]: (at) => bytes.readUInt16LE(at), 5121: (at) => bytes[at] }[accessor.componentType];
    const width = COMPONENT_BYTES[accessor.componentType];
    return Uint32Array.from({ length: accessor.count }, (_, i) => read(offset + i * width));
  }
}

/** Whether a primitive is one this packs: compressed triangles of plain vertex attributes. */
function packable(json, primitive) {
  if ((primitive.mode ?? TRIANGLES) !== TRIANGLES || primitive.targets?.length || primitive.indices === undefined) return false;
  if (primitive.extensions && Object.keys(primitive.extensions).length) return false;
  return [...Object.values(primitive.attributes), primitive.indices].every((index) => {
    const accessor = json.accessors[index];
    return accessor.bufferView !== undefined && !accessor.sparse && json.bufferViews[accessor.bufferView].extensions?.[MESHOPT];
  });
}

/** A primitive read: its corners, and its attributes in two parts: the float coordinate sets, rounded (`own`), and the
 *  rest (`common`), each as the text of its row at every vertex (a key to compare by). */
function readPrimitive(reader, primitive) {
  const own = [], common = [];
  for (const name of Object.keys(primitive.attributes).sort()) {
    const rows = reader.rows(primitive.attributes[name]);
    const { accessor } = rows;
    if (name.startsWith('TEXCOORD_') && accessor.componentType === FLOAT && accessor.type === 'VEC2' && rows.filter === 'NONE') {
      const floats = Float32Array.from({ length: accessor.count * 2 }, (_, i) => rows.bytes.readFloatLE(rows.offset + (i >> 1) * rows.stride + (i & 1) * 4));
      const words = packCoordinates(floats);
      own.push({ name, accessor, bytes: Buffer.from((words ?? floats).buffer), offset: 0, stride: 8, size: 8, filter: words ? 'EXPONENTIAL' : 'NONE' });
    } else common.push({ name, ...rows });
  }
  const text = (list) => Array.from({ length: reader.json.accessors[primitive.attributes.POSITION].count }, (_, i) =>
    list.map(({ bytes, offset, stride, size }) => bytes.toString('latin1', offset + i * stride, offset + i * stride + size)).join(''));
  const layout = common.map(({ name, accessor, stride, size, filter }) => [name, accessor.componentType, accessor.type, accessor.normalized, stride, size, filter].join()).join(';');
  return { primitive, corners: reader.indices(primitive), own, common, ownText: text(own), commonText: text(common), layout };
}

/** Each triangle of a read primitive by what its corners share with a copy's: [key, first corner turned to the front]. */
function triangles({ corners, commonText }) {
  const out = [];
  for (let t = 0; t < corners.length; t += 3) {
    const key = [0, 1, 2].map((k) => commonText[corners[t + k]]);
    let first = 0;
    for (const k of [1, 2]) if (key[k] < key[first]) first = k;
    out.push([key[first] + key[(first + 1) % 3] + key[(first + 2) % 3], first]);
  }
  return out;
}

/** `copy`'s corners in the order of `leader`'s, triangle by triangle, or null when they are not the same triangles (or
 *  two of them are alike, so that which is which cannot be told). */
export function inOrderOf(leader, copy) {
  if (leader.layout !== copy.layout || leader.corners.length !== copy.corners.length) return null;
  const places = new Map();
  for (const [t, [key, first]] of triangles(copy).entries()) {
    if (places.has(key)) return null;
    places.set(key, [t, first]);
  }
  const corners = new Uint32Array(copy.corners.length);
  for (const [t, [key, first]] of triangles(leader).entries()) {
    const found = places.get(key);
    if (!found) return null;
    for (let k = 0; k < 3; k++) corners[t * 3 + ((first + k) % 3)] = copy.corners[found[0] * 3 + ((found[1] + k) % 3)];
  }
  return corners;
}

/** The read primitives in groups that can share: each a list of {read, corners}, corners in its first one's order. */
function groupsOf(reads) {
  const groups = [];
  for (const read of reads) {
    let joined = false;
    if (read.own.length) {
      for (const group of groups) {
        const corners = group[0].read.own.length === read.own.length ? inOrderOf(group[0].read, read) : null;
        if (!corners) continue;
        group.push({ read, corners });
        joined = true;
        break;
      }
    }
    if (!joined) groups.push([{ read, corners: read.corners }]);
  }
  return groups;
}

/** A group's corners as one list of vertices: those alike in every attribute of every member are one, numbered in the
 *  order they are first drawn. `source` is, for each vertex, a corner that has it. */
export function weld(members) {
  const numbers = new Map(), source = [];
  const indices = new Uint32Array(members[0].corners.length);
  for (let c = 0; c < indices.length; c++) {
    const key = members[0].read.commonText[members[0].corners[c]] + members.map(({ read, corners }) => read.ownText[corners[c]]).join('');
    let number = numbers.get(key);
    if (number === undefined) {
      number = source.length;
      numbers.set(key, number);
      source.push(c);
    }
    indices[c] = number;
  }
  return { indices, source };
}

/** Welded triangles in the order that packs smallest, and their vertices in the order those first draw them. */
export function ordered({ indices, source }) {
  const list = indices.slice();
  const [remap, count] = MeshoptEncoder.reorderMesh(list, true, true);
  const moved = new Array(count);
  source.forEach((corner, i) => { if (remap[i] !== 0xffffffff) moved[remap[i]] = corner; });
  return { indices: list, source: moved };
}

/** The new file's buffer views and its bytes. */
class Writer {
  constructor(buffers) {
    this.views = [];
    this.parts = [];
    this.length = 0;
    this.fallback = 0;
    this.buffers = buffers;
  }

  append(bytes) {
    const at = this.length;
    const whole = padded(bytes);
    this.parts.push(whole);
    this.length += whole.length;
    return at;
  }

  plain(view, bytes) {
    const { extensions, byteOffset, ...rest } = view;
    this.views.push({ ...rest, buffer: 0, byteOffset: this.append(bytes), byteLength: bytes.length });
    return this.views.length - 1;
  }

  /** A view of `count` rows of `stride` bytes, stored as `packed`. */
  compressed(rest, { count, stride, mode, filter }, packed) {
    const byteLength = count * stride;
    this.views.push({
      ...rest, buffer: 1, byteOffset: this.fallback, byteLength,
      extensions: { [MESHOPT]: { buffer: 0, byteOffset: this.append(packed), byteLength: packed.length, byteStride: stride, count, mode, ...(filter === 'NONE' ? {} : { filter }) } },
    });
    this.fallback += byteLength + ((4 - (byteLength % 4)) % 4);
    return this.views.length - 1;
  }

  attribute(rows, vertices) {
    const { stride, filter } = rows;
    const out = Buffer.alloc(vertices.length * stride);
    vertices.forEach((v, i) => rows.bytes.copy(out, i * stride, rows.offset + v * stride, rows.offset + v * stride + rows.size));
    return this.compressed({ target: 34962, byteStride: stride }, { count: vertices.length, stride, mode: 'ATTRIBUTES', filter }, Buffer.from(MeshoptEncoder.encodeGltfBuffer(out, vertices.length, stride, 'ATTRIBUTES')));
  }

  triangles(indices, wide) {
    const list = wide ? indices : Uint16Array.from(indices), stride = wide ? 4 : 2;
    const bytes = new Uint8Array(list.buffer, list.byteOffset, list.byteLength);
    return this.compressed({ target: 34963 }, { count: list.length, stride, mode: 'TRIANGLES', filter: 'NONE' }, Buffer.from(MeshoptEncoder.encodeGltfBuffer(bytes, list.length, stride, 'TRIANGLES')));
  }
}

/** Whether any of these primitives is see-through: what it shows depends on the order its triangles are drawn in. */
const blended = (json, primitives) => primitives.some(({ material }) => {
  const { alphaMode, extensions } = json.materials?.[material] ?? {};
  return alphaMode === 'BLEND' || Boolean(extensions?.PLAYGRIFBALL_hard_light);
});

/** Puts the primitives' vertices and indices in the writer, welded and shared. How many vertices there were and are. */
function packMeshes(json, reader, writer, accessors) {
  const alike = new Map(); // objects of one mesh in other materials name the same attributes: read and written once
  for (const primitive of json.meshes?.flatMap((mesh) => mesh.primitives) ?? []) {
    if (!packable(json, primitive)) continue;
    const key = JSON.stringify([Object.entries(primitive.attributes).sort(), primitive.indices]);
    alike.set(key, [...(alike.get(key) ?? []), primitive]);
  }
  const uses = [...alike.values()];
  const reads = uses.map(([primitive]) => readPrimitive(reader, primitive));
  const before = reads.reduce((sum, read) => sum + read.commonText.length, 0);
  let after = 0, shared = 0;
  const add = (accessor) => accessors.push(accessor) - 1;
  for (const members of groupsOf(reads)) {
    const { indices, source } = members.some(({ read }) => blended(json, uses[reads.indexOf(read)])) ? weld(members) : ordered(weld(members));
    after += source.length;
    shared += members.length - 1;
    const wide = source.length > 65534;
    const triangleView = writer.triangles(indices, wide);
    const at = add({ bufferView: triangleView, byteOffset: 0, componentType: wide ? UINT32 : UINT16, count: indices.length, type: 'SCALAR' });
    const write = (rows, corners) => add({ ...rows.accessor, bufferView: writer.attribute(rows, source.map((c) => corners[c])), byteOffset: 0, count: source.length });
    const common = members[0].read.common.map((rows) => [rows.name, write(rows, members[0].corners)]);
    for (const { read, corners } of members) {
      const attributes = Object.fromEntries([...common, ...read.own.map((rows) => [rows.name, write(rows, corners)])]);
      for (const primitive of uses[reads.indexOf(read)]) Object.assign(primitive, { attributes: { ...attributes }, indices: at });
    }
  }
  return { before, after, shared };
}

/** `work` done on each of the `list`, AT_ONCE at a time; what each gave, in order. */
async function mapSome(list, work) {
  const out = new Array(list.length), left = list.entries();
  await Promise.all(Array.from({ length: AT_ONCE }, async () => {
    for (const [i, item] of left) out[i] = await work(item, i);
  }));
  return out;
}

/** Every `data:image/png` address under `value` as a lossless WebP one, where that is smaller. How many bytes went. */
async function packAddresses(value, made = new Map()) {
  let saved = 0;
  if (!value || typeof value !== 'object') return saved;
  for (const [key, child] of Object.entries(value)) {
    if (typeof child === 'string' && child.startsWith(PNG_ADDRESS)) {
      if (!made.has(child)) {
        const webp = await losslessWebp(Buffer.from(child.slice(PNG_ADDRESS.length), 'base64'));
        made.set(child, webp ? 'data:image/webp;base64,' + webp.toString('base64') : child);
      }
      value[key] = made.get(child);
      saved += child.length - value[key].length;
    } else saved += await packAddresses(child, made);
  }
  return saved;
}
const PNG_ADDRESS = 'data:image/png;base64,';

/** Puts the pictures in the writer: each once, a PNG as WebP when smaller. Gives json its images and textures. */
async function packImages(json, reader, writer) {
  const places = new Map(), images = [], moved = [];
  let webps = 0;
  const stored = (json.images ?? []).map(({ bufferView }) => (bufferView === undefined ? null : reader.stored(bufferView)));
  const smaller = await mapSome(stored, (bytes, i) => (bytes && json.images[i].mimeType === 'image/png' ? losslessWebp(bytes) : null));
  for (const [i, image] of (json.images ?? []).entries()) {
    const bytes = stored[i], webp = smaller[i];
    if (!bytes) {
      moved.push(images.push(image) - 1);
      continue;
    }
    const key = image.mimeType + bytes.toString('latin1');
    if (!places.has(key)) {
      if (webp) webps++;
      places.set(key, images.push({ ...image, mimeType: webp ? 'image/webp' : image.mimeType, bufferView: writer.plain({}, webp ?? bytes) }) - 1);
    }
    moved.push(places.get(key));
  }
  if (!json.images) return webps;
  json.images = images;
  for (const texture of json.textures ?? []) {
    if (texture.source === undefined) continue;
    const at = moved[texture.source];
    if (images[at].mimeType === 'image/webp') {
      delete texture.source;
      texture.extensions = { ...texture.extensions, [WEBP]: { source: at } };
    } else texture.source = at;
  }
  if (webps) {
    json.extensionsUsed = [...new Set([...(json.extensionsUsed ?? []), WEBP])];
    json.extensionsRequired = [...new Set([...(json.extensionsRequired ?? []), WEBP])];
  }
  return webps;
}

/** The accessors nothing packed names any more left out, and the others' views copied as they are stored. */
function keepOthers(json, reader, writer, accessors) {
  const old = json.accessors ?? [], places = new Map(), views = new Map();
  const view = (index) => {
    if (!views.has(index)) {
      const from = json.bufferViews[index], packed = from.extensions?.[MESHOPT];
      const { buffer, byteOffset, byteLength, extensions, ...rest } = from;
      views.set(index, packed ? writer.compressed(rest, { count: packed.count, stride: packed.byteStride, mode: packed.mode, filter: packed.filter ?? 'NONE' }, reader.stored(index)) : writer.plain(from, reader.stored(index)));
    }
    return views.get(index);
  };
  return (index) => {
    if (!places.has(index)) {
      const accessor = { ...old[index] };
      if (accessor.sparse) throw new Error('a sparse accessor is not packed');
      if (accessor.bufferView !== undefined) accessor.bufferView = view(accessor.bufferView);
      places.set(index, accessors.push(accessor) - 1);
    }
    return places.get(index);
  };
}

/** The GLB `bytes` packed: {bytes, line}, `line` saying what was done. */
export async function pack(bytes) {
  await MeshoptEncoder.ready;
  await MeshoptDecoder.ready;
  const { json, bin } = readGlb(bytes);
  if (json.skins?.length || json.animations?.length) throw new Error('only a still model is packed');
  const reader = new Reader(json, bin), writer = new Writer(), accessors = [];
  const left = (json.meshes ?? []).flatMap((mesh) => mesh.primitives).filter((primitive) => !packable(json, primitive));
  const vertices = packMeshes(json, reader, writer, accessors);
  const keep = keepOthers(json, reader, writer, accessors);
  const kept = (attributes) => Object.fromEntries(Object.entries(attributes).map(([name, index]) => [name, keep(index)]));
  for (const primitive of left) {
    primitive.attributes = kept(primitive.attributes);
    if (primitive.indices !== undefined) primitive.indices = keep(primitive.indices);
    if (primitive.targets) primitive.targets = primitive.targets.map(kept);
  }
  for (const node of json.nodes ?? []) {
    const instances = node.extensions?.EXT_mesh_gpu_instancing;
    if (instances) instances.attributes = kept(instances.attributes);
  }
  const webps = await packImages(json, reader, writer);
  let environment = 0;
  for (const scene of json.scenes ?? []) environment += await packAddresses(scene.extras);
  if (accessors.length) json.accessors = accessors;
  json.bufferViews = writer.views;
  const out = Buffer.concat(writer.parts);
  json.buffers = [{ byteLength: out.length }];
  if (writer.fallback) json.buffers.push({ byteLength: writer.fallback, extensions: { [MESHOPT]: { fallback: true } } });
  const packed = writeGlb(json, out);
  return { bytes: packed, line: `ISR_COURT_PACKED bytes ${bytes.length}->${packed.length} vertices ${vertices.before}->${vertices.after} shared_meshes ${vertices.shared} webp_pictures ${webps} environment_bytes_saved ${environment}` };
}

async function main([source, target]) {
  if (!source || !target) throw new Error('usage: pack.mjs in.glb out.glb');
  const { bytes, line } = await pack(await readFile(source));
  await writeFile(target, bytes);
  console.log(line);
}

if (process.argv[1] && import.meta.url === pathToFileURL(process.argv[1]).href) {
  main(process.argv.slice(2)).catch((error) => {
    console.error(error?.stack ?? String(error));
    process.exit(1);
  });
}
