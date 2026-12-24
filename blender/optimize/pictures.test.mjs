import assert from 'node:assert/strict';
import { spawnSync } from 'node:child_process';
import { existsSync, mkdtempSync, readFileSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { test } from 'node:test';
import { Document, Logger } from '@gltf-transform/core';
import sharp from 'sharp';
import { readGlb } from './pack.mjs';
import { webpPictures } from './pictures.mjs';
import { compress, ENERGY_SWORD, EnergySword, EnergySwordExtension, io } from './spartan.mjs';

const SCRIPT = new URL('./pictures.mjs', import.meta.url).pathname;

/** A picture whose every channel changes, the colours under a clear pixel too. */
const raw = (side, channels) => Buffer.from(Array.from({ length: side * side * channels }, (_, i) => (channels === 4 && i % 4 === 3 ? (i % 16 === 3 ? 0 : 200) : (i * 7 + (i >> 6)) % 256)));
const encoded = (side, channels, kind) => sharp(raw(side, channels), { raw: { width: side, height: side, channels } })[kind]().toBuffer();
const pixels = (bytes) => sharp(bytes).ensureAlpha().toColourspace('srgb').raw().toBuffer();

/** A light Spartan in small, compressed as spartan.mjs leaves it: skinned, moved by a clip, its atlas a JPEG and a PNG,
 *  and a blade whose own extension names a picture. */
async function spartan() {
  const document = new Document();
  document.setLogger(new Logger(Logger.Verbosity.SILENCE));
  const buffer = document.createBuffer();
  const accessor = (type, array) => document.createAccessor().setType(type).setBuffer(buffer).setArray(array);
  const texture = (name, kind, bytes) => document.createTexture(name).setMimeType(kind).setImage(new Uint8Array(bytes));
  const color = await encoded(64, 4, 'png');
  const body = document.createMaterial('body')
    .setBaseColorTexture(texture('color', 'image/png', color))
    .setEmissiveTexture(texture('again', 'image/png', color))
    .setNormalTexture(texture('normal', 'image/jpeg', await encoded(64, 3, 'jpeg')));
  document.createExtension(EnergySwordExtension);
  const sword = new EnergySword(document.getGraph()).setValues({ tex_01_power: 1 });
  sword.setTexture('AlphaMap', texture('alpha', 'image/png', await encoded(32, 1, 'png')));
  body.setExtension(ENERGY_SWORD, sword);
  const primitive = document.createPrimitive().setMaterial(body).setIndices(accessor('SCALAR', new Uint16Array([0, 1, 2])))
    .setAttribute('POSITION', accessor('VEC3', new Float32Array([0, 0, 0, 1, 0, 0, 0, 1, 0])))
    .setAttribute('JOINTS_0', accessor('VEC4', new Uint8Array(12))).setAttribute('WEIGHTS_0', accessor('VEC4', new Float32Array([1, 0, 0, 0, 1, 0, 0, 0, 1, 0, 0, 0])));
  const hip = document.createNode('hip');
  const node = document.createNode('body').setMesh(document.createMesh('body').addPrimitive(primitive)).setSkin(document.createSkin('rig').addJoint(hip));
  document.createScene('scene').addChild(hip).addChild(node);
  const sampler = document.createAnimationSampler().setInput(accessor('SCALAR', new Float32Array([0, 1]))).setOutput(accessor('VEC3', new Float32Array([0, 0, 0, 0, 1, 0])));
  document.createAnimation('neutral').addSampler(sampler).addChannel(document.createAnimationChannel().setTargetNode(hip).setTargetPath('translation').setSampler(sampler));
  await compress(document);
  return Buffer.from(await io().writeBinary(document));
}

/** The bytes of buffer view `index` as the file holds them. */
function stored({ json, bin }, index) {
  const view = json.bufferViews[index], from = view.extensions?.EXT_meshopt_compression ?? view;
  return bin.subarray(from.byteOffset ?? 0, (from.byteOffset ?? 0) + from.byteLength);
}

test('a Spartan\'s PNGs become lossless WebP, every channel of every pixel as it was, and nothing else changes', async () => {
  const source = await spartan();
  const { bytes, pngs, webps } = await webpPictures(source);

  assert.deepEqual([pngs, webps], [3, 3]);
  const before = readGlb(source), after = readGlb(bytes);
  assert.deepEqual(after.json.images.map((i) => i.mimeType).sort(), ['image/jpeg', 'image/webp', 'image/webp', 'image/webp']);
  for (const [i, image] of before.json.images.entries())
    assert.deepEqual(await pixels(stored(after, after.json.images[i].bufferView)), await pixels(stored(before, image.bufferView)), image.name);
  const pictures = new Set(before.json.images.map((i) => i.bufferView));
  for (const index of before.json.bufferViews.keys())
    if (!pictures.has(index)) assert.deepEqual(stored(after, index), stored(before, index), `buffer view ${index}`);
  for (const key of ['accessors', 'meshes', 'nodes', 'skins', 'animations', 'materials', 'scenes', 'samplers']) assert.deepEqual(after.json[key], before.json[key], key);
  assert.ok(before.json.bufferViews.some((v) => v.extensions?.EXT_meshopt_compression), 'the test file is compressed');
});

test('a viewer that reads the file finds each picture by the texture it had, as WebP', async () => {
  const { bytes } = await webpPictures(await spartan());
  const { json } = readGlb(bytes);

  for (const key of ['extensionsUsed', 'extensionsRequired']) assert.ok(json[key].includes('EXT_texture_webp') && json[key].includes('EXT_meshopt_compression'), key);
  for (const texture of json.textures) assert.equal(json.images[texture.extensions?.EXT_texture_webp.source ?? texture.source].mimeType, texture.extensions ? 'image/webp' : 'image/jpeg');
  const root = (await io().readBinary(new Uint8Array(bytes))).getRoot();
  const [body] = root.listMaterials();
  assert.equal(body.getBaseColorTexture().getMimeType(), 'image/webp');
  assert.equal(body.getNormalTexture().getMimeType(), 'image/jpeg');
  assert.deepEqual(await pixels(Buffer.from(body.getExtension(ENERGY_SWORD).getTexture('AlphaMap').getImage())), await pixels(await encoded(32, 1, 'png')));
  assert.deepEqual([root.listSkins().length, root.listAnimations().length], [1, 1]);
});

test('files given together have a picture they share made once, and are written beside the plain ones', async () => {
  const folder = mkdtempSync(join(tmpdir(), 'pictures-'));
  const paths = ['model.glb', 'light.glb'].map((name) => join(folder, name));
  const source = await spartan();
  for (const path of paths) writeFileSync(path, source);

  const run = spawnSync(process.execPath, [SCRIPT, ...paths], { encoding: 'utf8' });

  assert.equal(run.status, 0, run.stderr);
  assert.match(run.stdout, /^ISR_PICTURES_OPTIMIZED files 2 bytes \d+->\d+ pngs 6 webps 6 made 2\n$/);
  for (const path of paths) {
    assert.deepEqual(readFileSync(path), source);
    assert.deepEqual(readFileSync(path + '.pictures'), (await webpPictures(source)).bytes);
  }
});

test('a file it cannot read, or none, fails the step and writes nothing', async () => {
  const folder = mkdtempSync(join(tmpdir(), 'pictures-'));
  const good = join(folder, 'good.glb'), bad = join(folder, 'bad.glb');
  writeFileSync(good, await spartan());
  writeFileSync(bad, 'not a model');

  assert.equal(spawnSync(process.execPath, [SCRIPT, good, bad]).status, 1);
  assert.equal(existsSync(good + '.pictures'), false);
  assert.match(spawnSync(process.execPath, [SCRIPT], { encoding: 'utf8' }).stderr, /usage/);
});
