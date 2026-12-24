import assert from 'node:assert/strict';
import { spawnSync } from 'node:child_process';
import { existsSync, mkdtempSync, readFileSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { test } from 'node:test';
import { Document, Logger } from '@gltf-transform/core';
import jpeg from 'jpeg-js';
import { PNG } from 'pngjs';
import { boxShrink, kindsOf, shrinkPicture, shrinkPictures, shrunkSize } from './phone.mjs';
import { plain } from './plain.mjs';
import { compress, ENERGY_SWORD, EnergySword, EnergySwordExtension, INFINITE_COATING, InfiniteCoating, InfiniteCoatingExtension, io, PHONE_SIDE, texturePlaces, withoutCoatings } from './spartan.mjs';

const SCRIPT = new URL('./spartan.mjs', import.meta.url).pathname;
const REPEAT = 10497, CLAMP = 33071;

/** RGBA pixels: each `block` x `block` square one colour of `colours`, left to right, top to bottom. */
function blocks(width, height, block, colours) {
  const data = new Uint8Array(width * height * 4);
  for (let y = 0; y < height; y++)
    for (let x = 0; x < width; x++) {
      const colour = colours[(Math.floor(y / block) * (width / block) + Math.floor(x / block)) % colours.length];
      data.set(colour, (y * width + x) * 4);
    }
  return data;
}

const jpegOf = (width, height) => new Uint8Array(jpeg.encode({ data: blocks(width, height, width / 2, [[200, 30, 30, 255], [30, 200, 30, 255]]), width, height }, 95).data);

function pngOf(width, height, colours = [[255, 0, 0, 128], [0, 255, 0, 255], [0, 0, 255, 255], [255, 255, 255, 0]]) {
  const png = new PNG({ width, height });
  png.data = Buffer.from(blocks(width, height, width / 2, colours));
  return new Uint8Array(PNG.sync.write(png));
}

/** A light Spartan in small: a body and a hammer whose node a clip moves, a 512 px atlas, and a blade material whose
 *  PLAYGRIFBALL_energy_sword has a repeating and a clamped texture. */
function spartan() {
  const document = new Document();
  document.setLogger(new Logger(Logger.Verbosity.SILENCE));
  const buffer = document.createBuffer();
  const triangle = (name, material) => {
    const position = document.createAccessor().setType('VEC3').setBuffer(buffer).setArray(new Float32Array([0, 0, 0, 1, 0, 0, 0, 1, 0]));
    const uv = document.createAccessor().setType('VEC2').setBuffer(buffer).setArray(new Float32Array([0, 0, 1, 0, 0, 1]));
    const indices = document.createAccessor().setType('SCALAR').setBuffer(buffer).setArray(new Uint16Array([0, 1, 2]));
    return document.createMesh(name).addPrimitive(document.createPrimitive().setAttribute('POSITION', position).setAttribute('TEXCOORD_0', uv).setIndices(indices).setMaterial(material));
  };
  const atlas = document.createTexture('atlas').setMimeType('image/jpeg').setImage(jpegOf(512, 512));
  const body = document.createMaterial('body').setBaseColorTexture(atlas);
  const blade = document.createMaterial('blade');
  // as a read registers it: the writer writes an extension the document has
  document.createExtension(EnergySwordExtension);
  const sword = new EnergySword(document.getGraph()).setValues({ tex_01_power: 1 });
  sword.setTexture('AlphaMap', document.createTexture('alpha').setMimeType('image/png').setImage(pngOf(256, 256)));
  sword.setTexture('RevealGradient', document.createTexture('gradient').setMimeType('image/png').setImage(pngOf(64, 64)));
  sword.getTextureInfo('AlphaMap').setWrapS(REPEAT).setWrapT(REPEAT);
  sword.getTextureInfo('RevealGradient').setWrapS(CLAMP).setWrapT(CLAMP);
  blade.setExtension(ENERGY_SWORD, sword);
  const hammer = document.createNode('weapon:Gravity Hammer').setMesh(triangle('hammer', body));
  const root = document.createNode('spartan').addChild(document.createNode('body').setMesh(triangle('body', body))).addChild(hammer)
    .addChild(document.createNode('blade').setMesh(triangle('blade', blade)));
  document.createScene('scene').addChild(root);
  const times = document.createAccessor().setType('SCALAR').setBuffer(buffer).setArray(new Float32Array([0, 1]));
  const moves = document.createAccessor().setType('VEC3').setBuffer(buffer).setArray(new Float32Array([0, 0, 0, 0, 1, 0]));
  const sampler = document.createAnimationSampler().setInput(times).setOutput(moves);
  document.createAnimation('stance').addSampler(sampler).addChannel(document.createAnimationChannel().setTargetNode(hammer).setTargetPath('translation').setSampler(sampler));
  return document;
}

const sizeOf = (texture) => {
  const bytes = Buffer.from(texture.getImage());
  return texture.getMimeType() === 'image/png' ? [bytes.readUInt32BE(16), bytes.readUInt32BE(20)] : (({ width, height }) => [width, height])(jpeg.decode(bytes));
};

async function roundTrip(document) {
  return io().readBinary(await io().writeBinary(document));
}

test('a picture is made as small as its longer side allows, keeping its shape, and never larger', () => {
  assert.deepEqual(shrunkSize(2048, 2048, 128), [128, 128]);
  assert.deepEqual(shrunkSize(512, 128, 128), [128, 32]);
  assert.deepEqual(shrunkSize(512, 1, 128), [128, 1]);
  assert.deepEqual(shrunkSize(300, 100, 128), [128, 43]);
  assert.deepEqual(shrunkSize(64, 64, 128), [64, 64]);
});

test('each new pixel is the average of the pixels it covers', () => {
  const four = blocks(4, 4, 2, [[0, 0, 0, 255], [255, 255, 255, 255], [10, 20, 30, 40], [200, 100, 50, 0]]);
  assert.deepEqual([...boxShrink(four, 4, 4, 2, 2)], [0, 0, 0, 255, 255, 255, 255, 255, 10, 20, 30, 40, 200, 100, 50, 0]);
  // black and white columns become grey
  const stripes = blocks(4, 1, 1, [[0, 0, 0, 255], [255, 255, 255, 255]]);
  assert.deepEqual([...boxShrink(stripes, 4, 1, 1, 1)], [128, 128, 128, 255]);
});

test('a PNG stays a PNG with its transparency, a JPEG a JPEG, and one small enough already is left alone', () => {
  const png = shrinkPicture(pngOf(256, 256), 'image/png', 128);
  const decoded = PNG.sync.read(Buffer.from(png));
  assert.deepEqual([decoded.width, decoded.height], [128, 128]);
  assert.deepEqual([...decoded.data.subarray(0, 4)], [255, 0, 0, 128], 'the alpha of the first block');

  const jpg = shrinkPicture(jpegOf(512, 256), 'image/jpeg', 128);
  const back = jpeg.decode(Buffer.from(jpg));
  assert.deepEqual([back.width, back.height], [128, 64]);

  assert.equal(shrinkPicture(pngOf(64, 64), 'image/png', 128), null);
  assert.equal(shrinkPicture(new Uint8Array([1, 2, 3]), 'image/ktx2', 128), null, 'a format it cannot read is kept as it is');
});

test('every picture of a file is made phone sized, the energy sword\'s too', async () => {
  const document = await roundTrip(spartan());
  assert.equal(shrinkPictures(document, PHONE_SIDE), 2, 'the atlas and the alpha map; the 64 px gradient is small already');
  const back = await roundTrip(document);
  assert.deepEqual(back.getRoot().listTextures().map((t) => [t.getName(), ...sizeOf(t)]), [['atlas', 128, 128], ['alpha', 128, 128], ['gradient', 64, 64]]);
});

test('the energy sword extension survives a read and write: its values, its textures by slot and their wrapping', async () => {
  const back = await roundTrip(spartan());
  const sword = back.getRoot().listMaterials().find((m) => m.getName() === 'blade').getExtension(ENERGY_SWORD);
  assert.ok(sword, 'the blade keeps its extension');
  assert.deepEqual(sword.getValues(), { tex_01_power: 1 });
  assert.deepEqual(sword.listSlots().sort(), ['AlphaMap', 'RevealGradient']);
  assert.equal(sword.getTexture('AlphaMap').getName(), 'alpha');
  assert.deepEqual([sword.getTextureInfo('AlphaMap').getWrapS(), sword.getTextureInfo('RevealGradient').getWrapS()], [REPEAT, CLAMP]);

  // In the file: indices of textures (a viewer's parser.getDependency('texture', i)) whose samplers wrap so
  const json = JSON.parse(Buffer.from(await io().writeBinary(back)).subarray(20, 20 + Buffer.from(await io().writeBinary(back)).readUInt32LE(12)));
  const def = json.materials.find((m) => m.name === 'blade').extensions[ENERGY_SWORD];
  assert.equal(json.images[json.textures[def.textures.AlphaMap].source].name, 'alpha');
  assert.equal(json.samplers[json.textures[def.textures.RevealGradient].sampler].wrapS, CLAMP);
});

test('compressing keeps every node where it was and by its name, and the clip that moves the hammer', async () => {
  const document = await roundTrip(spartan());
  const names = (d) => d.getRoot().listNodes().map((n) => `${n.getName()}${n.getMesh() ? '*' : ''}`);
  const before = names(document);
  await compress(document);
  const back = await roundTrip(document);
  assert.deepEqual(names(back), before, 'no mesh moved onto a new nameless node (as quantizing does to an animated one)');
  assert.ok(back.getRoot().listExtensionsUsed().some((e) => e.extensionName === 'EXT_meshopt_compression'));
  const channel = back.getRoot().listAnimations()[0].listChannels()[0];
  assert.equal(channel.getTargetNode().getName(), 'weapon:Gravity Hammer');
  assert.deepEqual([...back.getRoot().listNodes().find((n) => n.getName() === 'body').getMesh().listPrimitives()[0].getAttribute('POSITION').getArray()],
    [0, 0, 0, 1, 0, 0, 0, 1, 0]);
});

test('the command line writes the light model and its phone copy, says what it did, and writes nothing when it cannot read the input', async () => {
  const dir = mkdtempSync(join(tmpdir(), 'spartan-'));
  const source = join(dir, 'lite.glb'), target = join(dir, 'out.glb'), phone = join(dir, 'phone.glb');
  writeFileSync(source, await io().writeBinary(spartan()));

  const done = spawnSync(process.execPath, [SCRIPT, source, target, '--phone', phone], { encoding: 'utf8' });
  assert.equal(done.status, 0, done.stderr);
  assert.match(done.stdout, /^ISR_LITE_OPTIMIZED bytes \d+ phone_bytes \d+ phone_pictures_shrunk 2$/m);
  const light = await io().read(target), small = await io().read(phone);
  assert.deepEqual(light.getRoot().listTextures().map((t) => sizeOf(t)[0]), [512, 256, 64]);
  assert.deepEqual(small.getRoot().listTextures().map((t) => sizeOf(t)[0]), [128, 128, 64]);
  assert.ok(small.getRoot().listMaterials().find((m) => m.getName() === 'blade').getExtension(ENERGY_SWORD));

  const alone = spawnSync(process.execPath, [SCRIPT, source, join(dir, 'alone.glb')], { encoding: 'utf8' });
  assert.equal(alone.status, 0, alone.stderr);
  assert.match(alone.stdout, /^ISR_LITE_OPTIMIZED bytes \d+$/m, 'without --phone, no copy');

  writeFileSync(join(dir, 'bad.glb'), 'not a glb');
  const bad = spawnSync(process.execPath, [SCRIPT, join(dir, 'bad.glb'), join(dir, 'x.glb'), '--phone', join(dir, 'y.glb')], { encoding: 'utf8' });
  assert.notEqual(bad.status, 0);
  assert.equal(existsSync(join(dir, 'x.glb')) || existsSync(join(dir, 'y.glb')), false);

  const usage = spawnSync(process.execPath, [SCRIPT, source, target, '--phone'], { encoding: 'utf8' });
  assert.notEqual(usage.status, 0);
  assert.match(usage.stderr, /usage/);
  assert.ok(readFileSync(target).length > 0);
});

/** A coated material as coating.py writes it: the part's pictures and two zones' swatches, as texture indices. */
async function coated() {
  const document = spartan();
  document.createExtension(InfiniteCoatingExtension);
  const picture = (name, side) => document.createTexture(name).setMimeType('image/png').setImage(pngOf(side, side));
  const coating = new InfiniteCoating(document.getGraph()).setDef({ texCoord: 0, density: [4, 2], zones: [{ on: true, roughness: 0.8 }, null, { on: false }] });
  coating.setTexture('textures.mask0', picture('mask0', 256));
  coating.setTexture('textures.normal', picture('partNormal', 256));
  coating.setTexture('zones.0.gradient', picture('grad0', 256));
  coating.setTexture('zones.0.normal', picture('norm0', 256));
  document.getRoot().listMaterials().find((m) => m.getName() === 'body').setExtension(INFINITE_COATING, coating);
  return document;
}

test('the coating extension survives a read and write: its numbers as they were, its pictures by place', async () => {
  const back = await roundTrip(await coated());
  const json = JSON.parse(Buffer.from(await io().writeBinary(back)).subarray(20, 20 + Buffer.from(await io().writeBinary(back)).readUInt32LE(12)));
  const def = json.materials.find((m) => m.name === 'body').extensions[INFINITE_COATING];

  assert.deepEqual([def.texCoord, def.density, def.zones[0].roughness, def.zones[1], def.zones[2].on], [0, [4, 2], 0.8, null, false]);
  const named = (index) => json.images[json.textures[index].source].name;
  assert.deepEqual([named(def.textures.mask0), named(def.textures.normal), named(def.zones[0].gradient), named(def.zones[0].normal)], ['mask0', 'partNormal', 'grad0', 'norm0']);
  assert.deepEqual(texturePlaces(def).map((p) => p.join('.')).sort(), ['textures.mask0', 'textures.normal', 'zones.0.gradient', 'zones.0.normal']);
});

test('the phone copy leaves the coating out, and the pictures only it held, and keeps the rest', async () => {
  const document = await roundTrip(await coated());
  const before = document.getRoot().listTextures().length;

  assert.equal(await withoutCoatings(document), 1);

  const back = await roundTrip(document);
  assert.equal(back.getRoot().listMaterials().find((m) => m.getName() === 'body').getExtension(INFINITE_COATING), null);
  assert.equal(back.getRoot().listTextures().length, before - 4, 'the four coating pictures gone, the atlas and the blade\'s kept');
  assert.ok(!back.getRoot().listExtensionsUsed().some((e) => e.extensionName === INFINITE_COATING));
  assert.ok(back.getRoot().listMaterials().find((m) => m.getName() === 'blade').getExtension(ENERGY_SWORD));
  // The blade's shader looks its pictures up by the mesh's texture coordinates, which no picture of glTF's own asks for
  const blade = back.getRoot().listMeshes().find((m) => m.getName() === 'blade').listPrimitives()[0];
  assert.deepEqual(blade.listSemantics().sort(), ['POSITION', 'TEXCOORD_0']);
  assert.deepEqual([...blade.getAttribute('TEXCOORD_0').getArray()], [0, 0, 1, 0, 0, 1]);
});

test('a colour picture is shrunk in linear light, a normal map\'s normals stay unit length, data as it is', () => {
  // A black and a white column: half the light, which sRGB writes as 188, not 128
  const stripes = blocks(2, 1, 1, [[0, 0, 0, 255], [255, 255, 255, 255]]);
  assert.deepEqual([...boxShrink(stripes, 2, 1, 1, 1, 'srgb')], [188, 188, 188, 255]);
  assert.deepEqual([...boxShrink(stripes, 2, 1, 1, 1)], [128, 128, 128, 255], 'data, as it is');
  // A normal pointing along x and one along z: their average turned back to unit length, 45 degrees between
  const normals = blocks(2, 1, 1, [[255, 128, 128, 255], [128, 128, 255, 255]]);
  const [x, y, z] = boxShrink(normals, 2, 1, 1, 1, 'normal');
  const v = [x, y, z].map((c) => c / 255 * 2 - 1);
  assert.ok(Math.abs(Math.hypot(...v) - 1) < 0.02, `unit length: ${v}`);
  assert.ok(Math.abs(v[0] - v[2]) < 0.02 && v[0] > 0.68);
});

test('the phone copy shrinks a material\'s normal map as normals and its colour as colour', async () => {
  const document = await roundTrip(spartan());
  const body = document.getRoot().listMaterials().find((m) => m.getName() === 'body');
  const normal = document.createTexture('normal').setMimeType('image/png').setImage(pngOf(256, 256, [[255, 128, 128, 255], [128, 128, 255, 255]]));
  body.setNormalTexture(normal);

  assert.deepEqual(kindsOf(document).get(normal), 'normal');
  assert.deepEqual(kindsOf(document).get(body.getBaseColorTexture()), 'srgb');
});

test('the phone copy wears one material where the coatings split it: one draw, not one a coating', async () => {
  const document = await roundTrip(await coated());
  const body = document.getRoot().listMaterials().find((m) => m.getName() === 'body');
  const mesh = document.getRoot().listNodes().find((n) => n.getName() === 'body').getMesh();
  // The light model's join splits its one mesh by coating: copies of its material, named for each
  const copy = body.clone().setName('body|coating:1');
  mesh.addPrimitive(mesh.listPrimitives()[0].clone().setMaterial(copy));

  // and skinned, as the light model's Spartan is (gltf-transform's join leaves a skinned mesh alone)
  const joint = document.createNode('hip');
  document.getRoot().listScenes()[0].addChild(joint);
  document.getRoot().listNodes().find((n) => n.getName() === 'body').setSkin(document.createSkin('rig').addJoint(joint));

  await withoutCoatings(document);

  const primitives = document.getRoot().listNodes().find((n) => n.getName() === 'body').getMesh().listPrimitives();
  assert.equal(primitives.length, 1);
  assert.equal(primitives[0].getAttribute('POSITION').getCount(), 6, 'both halves kept');
});

test('a compressed model\'s plain copy has no meshopt to decode, the same meshes, and its extensions', async () => {
  const document = await roundTrip(await coated());
  await compress(document);
  const compressed = await io().readBinary(await io().writeBinary(document));

  const copy = await io().readBinary(await io().writeBinary(await plain(compressed)));

  assert.ok(!copy.getRoot().listExtensionsUsed().some((e) => e.extensionName === 'EXT_meshopt_compression'));
  assert.ok(copy.getRoot().listMaterials().find((m) => m.getName() === 'body').getExtension(INFINITE_COATING), 'the coating kept');
  assert.deepEqual([...copy.getRoot().listNodes().find((n) => n.getName() === 'body').getMesh().listPrimitives()[0].getAttribute('POSITION').getArray()],
    [0, 0, 0, 1, 0, 0, 0, 1, 0]);
});
