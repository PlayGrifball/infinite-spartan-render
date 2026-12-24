import assert from 'node:assert/strict';
import { execFileSync, spawnSync } from 'node:child_process';
import { existsSync, mkdtempSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { test } from 'node:test';
import { Document } from '@gltf-transform/core';
import { EXTMeshGPUInstancing } from '@gltf-transform/extensions';
import { unweldPrimitive } from '@gltf-transform/functions';
import { PNG } from 'pngjs';
import { coatingJpegs, courtIo, lighterShapes, phoneEnvironment } from './court.mjs';
import { HARD_LIGHT, HardLight, HardLightExtension, INFINITE_COATING, InfiniteCoating, InfiniteCoatingExtension } from './extensions.mjs';
import { GLASS, Glass, GlassExtension } from './glass.mjs';
import { PHONE_SIDE, pictureSize } from './optimize.mjs';

const SCRIPT = new URL('./court.mjs', import.meta.url).pathname;

/** A coated floor, a pane of hard light and one of glass, each a triangle with its own pictures and three sets of coordinates. */
function court() {
  const document = new Document(), buffer = document.createBuffer(), scene = document.createScene('court');
  document.createExtension(InfiniteCoatingExtension);
  document.createExtension(HardLightExtension);
  document.createExtension(GlassExtension);
  scene.setExtras({ environment: { sun: {}, display: { size: 32 }, reflectionVolumes: [{}], teamBanner: {}, teamBanners: [], water: {}, lightProbes: {} } });
  const picture = (name, side) => {
    const png = new PNG({ width: side, height: side });
    png.data.forEach((_, i) => { png.data[i] = (i * 13) % 256; });
    return document.createTexture(name).setMimeType('image/png').setImage(new Uint8Array(PNG.sync.write(png)));
  };
  const vectors = (type, values) => document.createAccessor().setType(type).setBuffer(buffer).setArray(new Float32Array(values));
  const piece = (name) => {
    const material = document.createMaterial(name), primitive = document.createPrimitive().setMaterial(material).setAttribute('POSITION', vectors('VEC3', [0, 0, 0, 1, 0, 0, 0, 0, 1]));
    for (const set of [0, 1, 2]) primitive.setAttribute(`TEXCOORD_${set}`, vectors('VEC2', [0, 0, 1, set / 2, 0, 1]));
    scene.addChild(document.createNode(name).setMesh(document.createMesh(name).addPrimitive(primitive)));
    return material;
  };
  const coating = new InfiniteCoating(document.getGraph()).setDef({ texCoord: 1, swatchTexCoord: 0, density: [1, 1], zones: [{ on: true }] });
  coating.setTexture('textures.mask0', picture('mask', 64));
  piece('floor').setBaseColorTexture(picture('bake', 64)).setExtension(INFINITE_COATING, coating);
  const light = new HardLight(document.getGraph()).setDef({ texCoord: 0, texCoord1: 1, scaleTexCoord: 2, values: { Global_Opacity: [0.5] } });
  light.setTexture('textures.pattern', picture('glyphs', 512));
  piece('pane').setExtension(HARD_LIGHT, light);
  const glass = new Glass(document.getGraph()).setOpacity(picture('mottles', 512));
  glass.getOpacityInfo().setTexCoord(1);
  piece('glass').setExtension(GLASS, glass);
  return document;
}

test('the phone copy draws the panes as the game does and the floor as it is baked, in the game\'s light', async () => {
  const dir = mkdtempSync(join(tmpdir(), 'court-')), source = join(dir, 'in.glb'), target = join(dir, 'out.glb'), phone = join(dir, 'phone.glb');
  writeFileSync(source, await courtIo().writeBinary(court()));

  const said = execFileSync('node', [SCRIPT, source, target, '--centre', '0', '0', '--phone', phone], { encoding: 'utf8' });

  assert.match(said, /^ISR_COURT_PHONE bytes \d+ pictures_shrunk 1 coatings_left_out 2 environment_left_out 2 far_triangles 0->0$/m);
  assert.match(said, /^ISR_COURT_OPTIMIZED nodes 3->3 /m);
  const [whole, small] = [(await courtIo().read(target)).getRoot(), (await courtIo().read(phone)).getRoot()];
  const material = (root, name) => root.listMaterials().find((m) => m.getName() === name);
  assert.ok(material(whole, 'floor').getExtension(INFINITE_COATING));
  assert.equal(material(small, 'floor').getExtension(INFINITE_COATING), null);
  const [lit, kept] = [whole, small].map((root) => material(root, 'pane').getExtension(HARD_LIGHT));
  // Which texture of its file its picture is, is the file's own
  const fields = ({ textures, ...rest }) => rest;
  assert.deepEqual([fields(kept.getDef()), kept.listPlaces()], [fields(lit.getDef()), ['textures.pattern']]);
  const pane = small.listMeshes().flatMap((m) => m.listPrimitives()).find((p) => p.getMaterial().getName() === 'pane');
  assert.deepEqual(pane.listSemantics().filter((n) => n.startsWith('TEXCOORD')).sort(), ['TEXCOORD_0', 'TEXCOORD_1', 'TEXCOORD_2'], 'every set its pictures are read through');
  const mottled = material(whole, 'glass').getExtension(GLASS);
  assert.deepEqual([mottled.getOpacity().getName(), mottled.getOpacityInfo().getTexCoord(), pictureSize(Buffer.from(mottled.getOpacity().getImage()))[0]], ['mottles', 1, 512]);
  assert.equal(material(small, 'glass').getExtension(GLASS), null, 'a phone keeps a pane\'s one opacity');
  const clear = whole.listMeshes().flatMap((m) => m.listPrimitives()).find((p) => p.getMaterial().getName() === 'glass');
  assert.ok(clear.getAttribute('TEXCOORD_1'), 'the coordinates its picture is read through');
  const sides = Object.fromEntries(small.listTextures().map((t) => [t.getName(), pictureSize(Buffer.from(t.getImage()))[0]]));
  assert.deepEqual(sides, { bake: 64, glyphs: PHONE_SIDE }, 'none of the coating\'s pictures, and the pane\'s phone sized');
  assert.deepEqual(Object.keys(small.listScenes()[0].getExtras().environment).sort(), ['display', 'reflectionVolumes', 'sun', 'teamBanner', 'teamBanners']);
  assert.equal(Object.keys(whole.listScenes()[0].getExtras().environment).length, 7, 'the court itself keeps it all');
});

/** A flat plate of 20 x 20 squares with a step up in its middle, drawn `scale` times as large as it is, far off (instanced) or near. */
function plate(document, scale, far) {
  const buffer = document.getRoot().listBuffers()[0] ?? document.createBuffer(), side = 21, places = [], normals = [], corners = [];
  for (let z = 0; z < side; z++) for (let x = 0; x < side; x++) {
    places.push(x, x < 10 ? 0 : 5, z);
    normals.push(0, 1, 0);
    if (x + 1 < side && z + 1 < side) corners.push(z * side + x, (z + 1) * side + x, z * side + x + 1, z * side + x + 1, (z + 1) * side + x, (z + 1) * side + x + 1);
  }
  const made = (type, values) => document.createAccessor().setType(type).setBuffer(buffer).setArray(values);
  const mesh = document.createMesh('plate').addPrimitive(document.createPrimitive().setAttribute('POSITION', made('VEC3', new Float32Array(places))).setAttribute('NORMAL', made('VEC3', new Float32Array(normals))).setIndices(made('SCALAR', new Uint16Array(corners))));
  const node = document.createNode('plate').setMesh(mesh);
  if (far) node.setExtension('EXT_mesh_gpu_instancing', document.createExtension(EXTMeshGPUInstancing).createInstancedMesh().setAttribute('SCALE', made('VEC3', new Float32Array([1, 1, 1, scale, scale, scale]))));
  return mesh.listPrimitives()[0];
}
const trianglesOf = (primitive) => primitive.getIndices().getCount() / 3;

test('a far shape has as many triangles as it needs to stand within the error at its largest; a near one keeps them all', async () => {
  const document = new Document(), far = plate(document, 1, true), near = plate(document, 1, false);

  const said = await lighterShapes(document);

  assert.deepEqual(said, { before: 800, after: trianglesOf(far) });
  assert.ok(trianglesOf(far) <= 40, `${trianglesOf(far)} for two flats and the step between them`);
  assert.equal(trianglesOf(near), 800);
  const place = far.getAttribute('POSITION'), heights = new Set();
  for (let i = 0; i < place.getCount(); i++) heights.add(place.getElement(i, [])[1]);
  assert.deepEqual([...heights].sort(), [0, 5], 'the step is there');
  assert.ok(place.getCount() < 100, 'and only the vertices its triangles name');
});

test('a far shape whose triangles each have vertices of their own is made lighter all the same, as the export writes them', async () => {
  const document = new Document(), far = plate(document, 1, true);
  unweldPrimitive(far);

  await lighterShapes(document);

  assert.ok(trianglesOf(far) <= 40, `${trianglesOf(far)}`);
});

test('a shape smaller than the error is kept as it is', async () => {
  const document = new Document(), tiny = plate(document, 0, true);
  tiny.getAttribute('POSITION').setArray(tiny.getAttribute('POSITION').getArray().map((v) => v / 10000));

  await lighterShapes(document);

  assert.ok(trianglesOf(tiny) > 0);
});

test('a coating\'s picture is a JPEG where that is smaller and it hides nothing behind see-through pixels; no other picture is', async () => {
  const picture = (document, name, alpha) => {
    const png = new PNG({ width: 128, height: 128 });
    // Grain, which a lossless picture cannot make small
    let seed = 7;
    png.data.forEach((_, i) => { seed = (seed * 1103515245 + 12345) % 2147483648; png.data[i] = i % 4 === 3 ? alpha : 100 + (seed >> 16) % 40; });
    return document.createTexture(name).setMimeType('image/png').setImage(new Uint8Array(PNG.sync.write(png)));
  };
  const document = new Document();
  document.createExtension(InfiniteCoatingExtension);
  const coating = new InfiniteCoating(document.getGraph()).setDef({ zones: [{ on: true }] });
  coating.setTexture('zones.0.gradient', picture(document, 'grain', 255)).setTexture('textures.mask0', picture(document, 'mask', 9));
  document.createMaterial('floor').setBaseColorTexture(picture(document, 'bake', 255)).setExtension(INFINITE_COATING, coating);

  const { changed, saved } = await coatingJpegs(document);

  assert.deepEqual([changed, saved > 0], [1, true]);
  assert.deepEqual(document.getRoot().listTextures().map((t) => [t.getName(), t.getMimeType()]), [['grain', 'image/jpeg'], ['mask', 'image/png'], ['bake', 'image/png']]);
});

test('a court without an environment is left alone', () => {
  const document = new Document();
  document.createScene('plain');
  assert.equal(phoneEnvironment(document), 0);
});

test('nothing is written when it is asked wrongly or cannot read the court', () => {
  const dir = mkdtempSync(join(tmpdir(), 'court-')), target = join(dir, 'out.glb');
  writeFileSync(join(dir, 'bad.glb'), 'not a court');
  for (const args of [[], ['--centre', 'a', '0'], ['--centre', '0', '0', '--phone'], ['--centre', '0', '0']]) {
    assert.notEqual(spawnSync('node', [SCRIPT, join(dir, 'bad.glb'), target, ...args]).status, 0);
    assert.ok(!existsSync(target));
  }
});
