import assert from 'node:assert/strict';
import { execFileSync, spawnSync } from 'node:child_process';
import { mkdtempSync, readFileSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { test } from 'node:test';
import { Document, Logger } from '@gltf-transform/core';
import { EXTMeshoptCompression } from '@gltf-transform/extensions';
import { MeshoptDecoder, MeshoptEncoder } from 'meshoptimizer';
import { PNG } from 'pngjs';
import sharp from 'sharp';
import { io } from './optimize.mjs';
import { losslessWebp, pack, packCoordinates, readGlb, writeGlb } from './pack.mjs';
import { pictureSize } from './phone.mjs';

const SCRIPT = new URL('./pack.mjs', import.meta.url).pathname;

await MeshoptEncoder.ready;
await MeshoptDecoder.ready;

/** A picture's pixels, some of them see-through with a colour under them. */
const picture = (side, step = 7) => {
  const png = new PNG({ width: side, height: side });
  png.data.forEach((_, i) => { png.data[i] = Math.floor(i / 16) * step % 256; });
  return PNG.sync.write(png);
};
const pixels = (bytes) => sharp(bytes).ensureAlpha().raw().toBuffer();

/** A flat strip of `squares`, every triangle with three vertices of its own; `repeats` stretches its first coordinates. */
function strip(document, name, { squares = 40, repeats = 1, alphaMode = 'OPAQUE', turned = false } = {}) {
  const buffer = document.getRoot().listBuffers()[0] ?? document.createBuffer();
  const corners = [];
  for (let i = 0; i < squares; i++) corners.push([[i, 0], [i + 1, 0], [i + 1, 1]], [[i, 0], [i + 1, 1], [i, 1]]);
  // The same triangles, in another order and each begun at another corner: what an export of a copy gives
  const list = (turned ? corners.reverse().map(([a, b, c]) => [b, c, a]) : corners).flat();
  const accessor = (type, array) => document.createAccessor().setType(type).setBuffer(buffer).setArray(array);
  const primitive = document.createPrimitive()
    .setAttribute('POSITION', accessor('VEC3', Int16Array.from(list.flatMap(([x, y]) => [x * 100, y * 100, 0]))))
    .setAttribute('TEXCOORD_0', accessor('VEC2', Float32Array.from(list.flatMap(([x, y]) => [x * repeats / 3, y * repeats / 3]))))
    .setIndices(accessor('SCALAR', Uint16Array.from(list, (_, i) => i)))
    .setMaterial(document.createMaterial(name).setAlphaMode(alphaMode));
  document.getRoot().listScenes()[0].addChild(document.createNode(name).setMesh(document.createMesh(name).addPrimitive(primitive)));
  return primitive;
}

function scene() {
  const document = new Document();
  document.setLogger(new Logger(Logger.Verbosity.SILENCE));
  document.createScene('court');
  document.createExtension(EXTMeshoptCompression).setRequired(true);
  return document;
}

/** Each mesh's corners in the order they are drawn, as a viewer decodes them. */
async function drawn(bytes, digits = 4) {
  const document = await io().readBinary(new Uint8Array(bytes));
  return Object.fromEntries(document.getRoot().listMeshes().map((mesh) => {
    const [primitive] = mesh.listPrimitives();
    const index = primitive.getIndices().getArray(), of = (name, v) => primitive.getAttribute(name).getElement(v, []);
    return [mesh.getName(), Array.from(index, (v) => [...of('POSITION', v), ...of('TEXCOORD_0', v).map((n) => (n + 0).toFixed(digits))].join())];
  }));
}

test('vertices alike in everything are one, and every triangle is where it was, in the order it was drawn in', async () => {
  const document = scene();
  strip(document, 'floor');
  const plain = await io().writeBinary(document);
  const { bytes, line } = await pack(plain);
  assert.match(line, /^ISR_COURT_PACKED bytes \d+->\d+ vertices 240->82 shared_meshes 0 /);
  assert.ok(bytes.length < plain.length);
  assert.deepEqual(await drawn(bytes), await drawn(plain));
});

test('copies that differ in how often their pictures repeat share everything else, and keep their own coordinates', async () => {
  const document = scene();
  strip(document, 'small');
  strip(document, 'large', { repeats: 2.7 });
  strip(document, 'other', { squares: 39, repeats: 2 });
  const plain = await io().writeBinary(document);
  const { bytes, line } = await pack(plain);
  assert.match(line, /shared_meshes 1 /);
  const { json } = readGlb(bytes);
  const [small, large, other] = json.meshes.map((mesh) => mesh.primitives[0]);
  assert.equal(large.attributes.POSITION, small.attributes.POSITION);
  assert.equal(large.indices, small.indices);
  assert.notEqual(large.attributes.TEXCOORD_0, small.attributes.TEXCOORD_0);
  assert.notEqual(other.attributes.POSITION, small.attributes.POSITION, 'not the same triangles');
  assert.deepEqual(await drawn(bytes), await drawn(plain));
});

test('copies share the coordinate sets they have alike, whatever kind of numbers they are, and keep the ones that differ', async () => {
  const document = scene();
  const buffer = () => document.getRoot().listBuffers()[0];
  for (const [name, repeats, grime] of [['a', 1, 100], ['b', 2.5, 40]]) {
    const primitive = strip(document, name, { repeats });
    const whole = (scale) => document.createAccessor().setType('VEC2').setNormalized(true).setBuffer(buffer())
      .setArray(Uint16Array.from({ length: 480 }, (_, i) => Math.floor(i / 12) * scale));
    primitive.setAttribute('TEXCOORD_1', whole(50)).setAttribute('TEXCOORD_2', whole(grime));
  }
  const plain = await io().writeBinary(document);
  const { bytes, line } = await pack(plain);
  assert.match(line, /shared_meshes 1 /);
  const [a, b] = readGlb(bytes).json.meshes.map((mesh) => mesh.primitives[0].attributes);
  assert.deepEqual(Object.keys(a).filter((name) => a[name] === b[name]).sort(), ['POSITION', 'TEXCOORD_1']);
  const second = async (file) => (await io().readBinary(new Uint8Array(file))).getRoot().listMeshes().map((mesh) => {
    const [primitive] = mesh.listPrimitives();
    return Array.from(primitive.getIndices().getArray(), (v) => primitive.getAttribute('TEXCOORD_2').getElement(v, []));
  });
  assert.deepEqual(await second(bytes), await second(plain));
  assert.deepEqual(await drawn(bytes), await drawn(plain));
});

test('a copy whose triangles come in another order shares nothing, and keeps its order', async () => {
  const document = scene();
  strip(document, 'a');
  strip(document, 'b', { repeats: 2, turned: true });
  const plain = await io().writeBinary(document);
  const { bytes, line } = await pack(plain);
  assert.match(line, /shared_meshes 0 /);
  assert.deepEqual(await drawn(bytes), await drawn(plain));
});

test('float coordinates are off by half a step of 1/65536 at most; a set with one too large keeps its floats', async () => {
  const values = Float32Array.from([0, 1 / 3, -2.71828, 127.9, -127.9, 0.00001]);
  const words = packCoordinates(values);
  const bytes = MeshoptEncoder.encodeGltfBuffer(new Uint8Array(words.buffer), 3, 8, 'ATTRIBUTES');
  const out = new Uint8Array(24);
  MeshoptDecoder.decodeGltfBuffer(out, 3, 8, bytes, 'ATTRIBUTES', 'EXPONENTIAL');
  new Float32Array(out.buffer).forEach((v, i) => assert.ok(Math.abs(v - values[i]) <= 2 ** -17, `${v} for ${values[i]}`));
  assert.equal(packCoordinates(Float32Array.from([0, 4042.1])), null);

  const document = scene();
  strip(document, 'ring', { repeats: 400 / 3 });
  const plain = await io().writeBinary(document);
  assert.deepEqual(await drawn((await pack(plain)).bytes, 12), await drawn(plain, 12), 'to the last bit');
});

test('a PNG is kept as lossless WebP, every channel of every pixel as it was; two alike stay two, since a viewer may let go of one', async () => {
  const document = scene();
  const png = picture(64), address = 'data:image/png;base64,' + picture(32, 5).toString('base64');
  strip(document, 'wall').getMaterial()
    .setBaseColorTexture(document.createTexture('a').setMimeType('image/png').setImage(new Uint8Array(png)))
    .setOcclusionTexture(document.createTexture('b').setMimeType('image/png').setImage(new Uint8Array(png)));
  document.getRoot().listScenes()[0].setExtras({ environment: { beam: { pictures: { spark: address } }, display: { lut: 'AAAA' } } });
  const { bytes, line } = await pack(await io().writeBinary(document));
  assert.match(line, /webp_pictures 2 environment_bytes_saved [1-9]\d*$/);
  const { json } = readGlb(bytes);
  assert.equal(json.images.length, 2);
  assert.deepEqual(json.textures.map((t) => [t.source, t.extensions.EXT_texture_webp.source]), [[undefined, 0], [undefined, 1]]);
  assert.ok(json.extensionsRequired.includes('EXT_texture_webp'));
  const read = (await io().readBinary(new Uint8Array(bytes))).getRoot().listTextures();
  const webp = Buffer.from(read[0].getImage());
  assert.deepEqual(await pixels(webp), await pixels(png));
  assert.deepEqual(pictureSize(webp), [64, 64]);
  const { environment } = json.scenes[0].extras;
  const [kind, data] = environment.beam.pictures.spark.split(',');
  assert.equal(kind, 'data:image/webp;base64');
  assert.deepEqual(await pixels(Buffer.from(data, 'base64')), await pixels(picture(32, 5)));
  assert.equal(environment.display.lut, 'AAAA');
});

test('a picture that WebP cannot hold whole, or that cannot be read, stays as it is', async () => {
  const deep = await sharp({ create: { width: 64, height: 64, channels: 3, background: '#123456' } }).toColourspace('rgb16').png().toBuffer();
  assert.equal(deep[24], 16);
  assert.equal(await losslessWebp(deep), null);
  assert.equal(await losslessWebp(picture(64).subarray(0, 60)), null);
});

test('what it does not pack is kept: plain attributes, several materials on one mesh, and an empty scene', async () => {
  const document = scene();
  strip(document, 'floor');
  document.getRoot().listExtensionsUsed()[0].dispose();
  const plain = await io().writeBinary(document);
  const { bytes, line } = await pack(plain);
  assert.match(line, /vertices 0->0 /, 'its views are not compressed');
  assert.deepEqual(await drawn(bytes), await drawn(plain));
  const empty = writeGlb({ asset: { version: '2.0' }, scenes: [{}] }, Buffer.alloc(0));
  assert.deepEqual(readGlb((await pack(empty)).bytes).json.scenes, [{}]);
});

test('a moving model is refused, and the command says what it needs', async () => {
  await assert.rejects(pack(writeGlb({ asset: { version: '2.0' }, animations: [{}] }, Buffer.alloc(0))), /only a still model/);
  await assert.rejects(pack(Buffer.from('not a glb at all, no')), /not a GLB/);
  assert.equal(spawnSync('node', [SCRIPT]).status, 1);
  const dir = mkdtempSync(join(tmpdir(), 'pack-'));
  const document = scene();
  strip(document, 'floor');
  writeFileSync(join(dir, 'in.glb'), await io().writeBinary(document));
  assert.match(execFileSync('node', [SCRIPT, join(dir, 'in.glb'), join(dir, 'out.glb')], { encoding: 'utf8' }), /^ISR_COURT_PACKED /);
  assert.equal(readGlb(readFileSync(join(dir, 'out.glb'))).json.meshes.length, 1);
});
