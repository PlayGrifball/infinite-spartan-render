import assert from 'node:assert/strict';
import { execFileSync, spawnSync } from 'node:child_process';
import { mkdtempSync, readFileSync, readdirSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { test } from 'node:test';
import { Document, Logger } from '@gltf-transform/core';
import { PNG } from 'pngjs';
import { DESKTOP_ONLY_ENVIRONMENT, HARD_LIGHT, HardLight, HardLightExtension, INFINITE_COATING, InfiniteCoating, InfiniteCoatingExtension, ROCK, Rock, RockExtension, withoutDesktopEnvironment } from './extensions.mjs';
import { decompose, drawCalls, farGroups, groundDistance, instanceFar, io, optimize, PHONE_SIDE, pictureSize } from './optimize.mjs';

const SCRIPT = new URL('./optimize.mjs', import.meta.url).pathname;

/** A court: a floor, 3 walls beside it and rocks, each a cube; `at` are [x, z] positions, `scale` may be negative. */
function court(rocksAt, { rockScale = [1, 1, 1] } = {}) {
  const document = new Document();
  document.setLogger(new Logger(Logger.Verbosity.SILENCE));
  const buffer = document.createBuffer();
  const scene = document.createScene('court').setExtras({ environment: { sun: { direction: [0, -1, 0] } } });
  const root = document.createNode('court').setScale([1, 1, 1]);
  scene.addChild(root);
  const cube = (name, half) => {
    const position = document.createAccessor().setType('VEC3').setBuffer(buffer).setArray(new Float32Array([
      -half, -half, -half, half, -half, -half, half, half, -half, -half, half, -half,
      -half, -half, half, half, -half, half, half, half, half, -half, half, half]));
    const indices = document.createAccessor().setType('SCALAR').setBuffer(buffer).setArray(new Uint16Array([0, 1, 2, 0, 2, 3, 4, 6, 5, 4, 7, 6, 0, 4, 5, 0, 5, 1, 1, 5, 6, 1, 6, 2, 2, 6, 7, 2, 7, 3, 3, 7, 4, 3, 4, 0]));
    const uv = document.createAccessor().setType('VEC2').setBuffer(buffer).setArray(new Float32Array(16).map((_, i) => (i % 5) / 5));
    // a picture's header says its size; nothing here decodes it
    const header = Buffer.alloc(33);
    Buffer.from([0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a]).copy(header);
    header.writeUInt32BE(128, 16);
    header.writeUInt32BE(64, 20);
    const material = document.createMaterial(name + '-material').setBaseColorTexture(document.createTexture(name).setMimeType('image/png').setImage(header));
    return document.createMesh(name).addPrimitive(document.createPrimitive().setAttribute('POSITION', position).setAttribute('TEXCOORD_0', uv).setIndices(indices).setMaterial(material));
  };
  const wall = cube('wall', 2), rock = cube('rock', 5);
  const place = (name, mesh, [x, z], scale = [1, 1, 1]) => root.addChild(document.createNode(name).setMesh(mesh).setTranslation([x, 0, z]).setScale(scale));
  place('floor', cube('floor', 10), [0, 0]);
  place('wall-a', wall, [20, 0]);
  place('wall-b', wall, [-20, 0]);
  rocksAt.forEach((at, i) => place('rock-' + i, rock, at, rockScale));
  return document;
}

const nodeNames = (document) => document.getRoot().listNodes().filter((n) => n.getMesh()).map((n) => n.getName());

test('a point over a box is at distance 0 from it and otherwise as far as its nearest side, on the ground', () => {
  const box = [[-1, 0, -1], [1, 5, 1]];
  const corners = [];
  for (const x of box.map((b) => b[0])) for (const y of box.map((b) => b[1])) for (const z of box.map((b) => b[2])) corners.push([x, y, z]);
  assert.equal(groundDistance(corners, [0, 0]), 0);
  assert.equal(groundDistance(corners, [4, 0]), 3);
  assert.ok(Math.abs(groundDistance(corners, [4, 5]) - 5) < 1e-9, 'to the nearest corner');
});

test('only objects beyond the far distance that share a mesh are instanced; near ones and lone ones are not', () => {
  const document = court([[200, 0], [0, 300], [-250, 40], [100, 0], [90, 0], [0, 1000]]);
  // rocks 0..2 and 5 are far (a rock is 10 m wide: 200 - 5 = 195 > 150), 3 and 4 are within 150 m
  const groups = farGroups(document, [0, 0], 150);
  assert.deepEqual([...groups.values()].map((nodes) => nodes.map((n) => n.node.getName())), [['rock-0', 'rock-1', 'rock-2', 'rock-5']]);
  assert.equal(groups.size, 1, 'the walls are near and shared by two, but never instanced');
});

test('the far distance is from the court centre, not from the files origin', () => {
  const document = court([[200, 0], [210, 0]]);
  assert.equal(farGroups(document, [0, 0], 150).size, 1);
  const names = [...farGroups(document, [200, 0], 150).values()].flat().map((n) => n.node.getName());
  assert.deepEqual(names, ['wall-a', 'wall-b'], 'the court is over there: both rocks are near it, and the walls are far from it');
});

test('a mirrored object is never instanced, since three.js draws an instance of it inside out', () => {
  const document = court([[300, 0], [320, 0]], { rockScale: [-1, 1, 1] });
  assert.equal(farGroups(document, [0, 0], 150).size, 0);
  assert.equal(decompose([-1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1]), null);
});

test('instancing keeps every placement: translation, rotation and scale of each, and the near nodes untouched', () => {
  const document = court([[200, 0], [0, 300]]);
  const rock = document.getRoot().listNodes().find((n) => n.getName() === 'rock-1');
  rock.setRotation([0, Math.SQRT1_2, 0, Math.SQRT1_2]).setScale([2, 3, 4]);
  const made = instanceFar(document, [0, 0], 150);
  assert.equal(made.groups, 1);
  assert.equal(made.instances, 2);
  assert.ok(made.nearest > 150);
  const instanced = document.getRoot().listNodes().find((n) => n.getExtension('EXT_mesh_gpu_instancing'));
  const batch = instanced.getExtension('EXT_mesh_gpu_instancing');
  assert.deepEqual(Array.from(batch.getAttribute('TRANSLATION').getArray()), [200, 0, 0, 0, 0, 300]);
  assert.deepEqual(Array.from(batch.getAttribute('SCALE').getArray()), [1, 1, 1, 2, 3, 4]);
  const rotation = Array.from(batch.getAttribute('ROTATION').getArray());
  assert.ok(Math.abs(rotation[5] - Math.SQRT1_2) < 1e-6 && Math.abs(rotation[7] - Math.SQRT1_2) < 1e-6);
  assert.deepEqual(nodeNames(document), ['floor', 'wall-a', 'wall-b', 'rock-0'], 'the instanced node takes the first one\'s name');
  assert.deepEqual(drawCalls(document), { nodes: 4, calls: 4, instanced: 1 });
});

test('the optimised file carries the three extensions, reads back with the meshopt decoder and keeps the scene extras', async () => {
  const document = court([[200, 0], [0, 300], [-250, 40]]);
  const result = await optimize(document, { centre: [0, 0], far: 150 });
  assert.deepEqual([result.before.nodes, result.after.nodes, result.groups, result.instances], [6, 4, 1, 3]);
  const client = io();
  const glb = await client.writeBinary(document);
  const back = await client.readBinary(glb);
  const used = back.getRoot().listExtensionsUsed().map((e) => e.extensionName).sort();
  assert.deepEqual(used, ['EXT_mesh_gpu_instancing', 'EXT_meshopt_compression', 'KHR_mesh_quantization']);
  assert.deepEqual(back.getRoot().listExtensionsRequired().map((e) => e.extensionName).sort(), used, 'all three are required');
  assert.deepEqual(back.getRoot().listScenes()[0].getExtras(), { environment: { sun: { direction: [0, -1, 0] } } });
  assert.equal(back.getRoot().listMeshes().length, 3, 'floor, wall, rock, and nothing lost');
  const position = back.getRoot().listMeshes().find((m) => m.getName() === 'floor').listPrimitives()[0].getAttribute('POSITION');
  assert.equal(position.getComponentType(), 5122, 'quantized to 16 bits');
});

test('the command line writes the file, says what it did, and fails without writing when it cannot read the input', async () => {
  const dir = mkdtempSync(join(tmpdir(), 'optimize-'));
  const source = join(dir, 'in.glb'), target = join(dir, 'out.glb.optimized');
  writeFileSync(source, await io().writeBinary(court([[200, 0], [0, 300]])));
  const said = execFileSync('node', [SCRIPT, source, target, '--centre', '0', '0', '--far', '150'], { encoding: 'utf8' });
  assert.match(said, /^ISR_COURT_PACKED bytes \d+->\d+ vertices 8->8 shared_meshes 0 webp_pictures 0 environment_bytes_saved 0\nISR_COURT_PICTURES \{"128":3\} count 3 rgba8_mips_mb 0.1\nISR_COURT_OPTIMIZED nodes 5->4 draw_calls 5->4 instanced_meshes 1 instances 2 nearest_instance_m 19\d\.\d largest_picture 128\n$/);
  assert.equal((await io().readBinary(readFileSync(target))).getRoot().listMeshes().length, 3, 'a GLB whatever the target is called');
  assert.deepEqual(readdirSync(dir).sort(), ['in.glb', 'out.glb.optimized'], 'and nothing beside it');

  const broken = join(dir, 'broken.glb');
  writeFileSync(broken, 'not a glb');
  const failed = spawnSync('node', [SCRIPT, broken, join(dir, 'never.glb'), '--centre', '0', '0'], { encoding: 'utf8' });
  assert.notEqual(failed.status, 0);
  assert.equal(spawnSync('node', [SCRIPT, source, target, '--centre', 'x', 'y'], { encoding: 'utf8' }).status, 1);
});

test('with --phone, the court also gets a copy whose pictures are phone sized; those small already are left as they are', async () => {
  const dir = mkdtempSync(join(tmpdir(), 'optimize-'));
  const document = court([[200, 0]]);
  // one real picture larger than a phone keeps (the rest are headers alone, 128 x 64)
  const big = new PNG({ width: 512, height: 512 });
  // not one colour: a phone copy's pruning makes a picture of one colour its material's factor
  big.data.forEach((_, i) => { big.data[i] = (i * 7) % 256; });
  document.getRoot().listMaterials()[0].setBaseColorTexture(document.createTexture('big').setMimeType('image/png').setImage(new Uint8Array(PNG.sync.write(big))));
  const source = join(dir, 'in.glb'), target = join(dir, 'out.glb'), phone = join(dir, 'phone.glb');
  writeFileSync(source, await io().writeBinary(document));

  const said = execFileSync('node', [SCRIPT, source, target, '--centre', '0', '0', '--phone', phone], { encoding: 'utf8' });
  assert.match(said, /^ISR_COURT_PHONE bytes \d+ pictures_shrunk 1 coatings_left_out 0 environment_left_out 0$/m);
  const sides = async (file) => (await io().read(file)).getRoot().listTextures().map((t) => pictureSize(Buffer.from(t.getImage()))[0]).sort((a, b) => a - b);
  assert.equal(Math.max(...await sides(target)), 512, 'the court itself keeps its pictures');
  assert.equal(Math.max(...await sides(phone)), PHONE_SIDE);
  assert.ok((await io().read(phone)).getRoot().listExtensionsUsed().some((e) => e.extensionName === 'EXT_meshopt_compression'), 'compressed as the court is');

  const usage = spawnSync('node', [SCRIPT, source, target, '--centre', '0', '0', '--phone'], { encoding: 'utf8' });
  assert.notEqual(usage.status, 0);
});

test('with --phone, the court keeps its coatings and hard lights with their pictures, and the phone copy leaves them out', async () => {
  const dir = mkdtempSync(join(tmpdir(), 'optimize-'));
  const document = court([[200, 0]]);
  document.createExtension(InfiniteCoatingExtension);
  const noise = (side) => {
    const png = new PNG({ width: side, height: side });
    png.data.forEach((_, i) => { png.data[i] = (i * 13) % 256; });
    return new Uint8Array(PNG.sync.write(png));
  };
  const coating = new InfiniteCoating(document.getGraph()).setDef({ texCoord: 1, swatchTexCoord: 0, density: [1, 1], zones: [{ on: true }] });
  coating.setTexture('textures.mask0', document.createTexture('mask0').setMimeType('image/png').setImage(noise(64)));
  coating.setTexture('zones.0.gradient', document.createTexture('tile').setMimeType('image/png').setImage(noise(64)));
  document.getRoot().listMaterials().find((m) => m.getName() === 'floor-material').setExtension(INFINITE_COATING, coating);
  document.createExtension(HardLightExtension);
  const light = new HardLight(document.getGraph()).setDef({ texCoord: 0, texCoord1: 1, scaleTexCoord: 2, values: { Global_Opacity: [0.5] } });
  light.setTexture('textures.pattern', document.createTexture('glyphs').setMimeType('image/png').setImage(noise(64)));
  document.getRoot().listMaterials().find((m) => m.getName() === 'wall-material').setExtension(HARD_LIGHT, light);
  document.createExtension(RockExtension);
  const stone = document.getRoot().listMaterials().find((m) => m.getName() === 'rock-material');
  const rock = new Rock(document.getGraph()).setDef({ texCoord: 0, ownTexCoord: 1, strength: 1, layers: [{ second: false }] });
  rock.setTexture('textures.weights', document.createTexture('weights').setMimeType('image/png').setImage(noise(64)));
  rock.setTexture('textures.control0', document.createTexture('control').setMimeType('image/png').setImage(noise(64)));
  stone.setExtension(ROCK, rock);
  const source = join(dir, 'in.glb'), target = join(dir, 'out.glb'), phone = join(dir, 'phone.glb');
  writeFileSync(source, await io().writeBinary(document));

  const said = execFileSync('node', [SCRIPT, source, target, '--centre', '0', '0', '--phone', phone], { encoding: 'utf8' });

  assert.match(said, /coatings_left_out 3 environment_left_out 0$/m);
  const stoneOf = async (file) => (await io().read(file)).getRoot().listMaterials().find((m) => m.getName() === 'rock-material');
  const laid = (await stoneOf(target)).getExtension(ROCK);
  assert.deepEqual([laid.getDef().ownTexCoord, laid.getDef().layers, laid.listPlaces().sort()], [1, [{ second: false }], ['textures.control0', 'textures.weights']]);
  assert.equal((await stoneOf(phone)).getExtension(ROCK), null, 'a phone draws the baked rock');
  const floorOf = async (file) => (await io().read(file)).getRoot().listMaterials().find((m) => m.getName() === 'floor-material');
  const kept = (await floorOf(target)).getExtension(INFINITE_COATING);
  assert.deepEqual([kept.getDef().texCoord, kept.getDef().swatchTexCoord, kept.listPlaces().sort()], [1, 0, ['textures.mask0', 'zones.0.gradient']]);
  assert.equal((await floorOf(phone)).getExtension(INFINITE_COATING), null);
  const wallOf = async (file) => (await io().read(file)).getRoot().listMaterials().find((m) => m.getName() === 'wall-material');
  const lit = (await wallOf(target)).getExtension(HARD_LIGHT);
  assert.deepEqual([lit.getDef().values.Global_Opacity, lit.getDef().scaleTexCoord, lit.listPlaces()], [[0.5], 2, ['textures.pattern']]);
  assert.equal((await wallOf(phone)).getExtension(HARD_LIGHT), null);
  const names = async (file) => (await io().read(file)).getRoot().listTextures().map((t) => t.getName());
  assert.ok(!(await names(phone)).some((n) => ['mask0', 'tile', 'glyphs', 'weights', 'control'].includes(n)), 'the phone copy has none of their pictures');
});

test('a phone copy leaves out the game sky, display transform, beacon effect, waterfall and stars, and keeps the rest of the environment', () => {
  const document = new Document();
  const scene = document.createScene('court');
  scene.setExtras({ environment: { sun: { direction: [0, 0, 1] }, dws: {}, display: {}, beam: {}, effects: {}, stars: {}, globalCubemap: {}, nebula: {}, cloudShadows: {}, mapLighting: {} }, other: 1 });

  assert.equal(withoutDesktopEnvironment(document), 8);

  assert.deepEqual(scene.getExtras(), { environment: { sun: { direction: [0, 0, 1] }, mapLighting: {} }, other: 1 });
  assert.deepEqual(DESKTOP_ONLY_ENVIRONMENT, ['dws', 'display', 'beam', 'effects', 'stars', 'globalCubemap', 'nebula', 'cloudShadows']);
  // A scene with no environment is left as it is
  const plain = document.createScene('plain');
  assert.equal(withoutDesktopEnvironment(document), 0);
  assert.deepEqual(plain.getExtras(), {});
});
