import assert from 'node:assert/strict';
import { execFileSync, spawnSync } from 'node:child_process';
import { existsSync, mkdtempSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { test } from 'node:test';
import { Document } from '@gltf-transform/core';
import { PNG } from 'pngjs';
import { courtIo, phoneEnvironment } from './court.mjs';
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
  scene.setExtras({ environment: { sun: {}, display: { size: 32 }, reflectionVolumes: [{}], water: {}, lightProbes: {} } });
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

  assert.match(said, /^ISR_COURT_PHONE bytes \d+ pictures_shrunk 1 coatings_left_out 2 environment_left_out 2$/m);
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
  assert.deepEqual(Object.keys(small.listScenes()[0].getExtras().environment).sort(), ['display', 'reflectionVolumes', 'sun']);
  assert.equal(Object.keys(whole.listScenes()[0].getExtras().environment).length, 5, 'the court itself keeps it all');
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
