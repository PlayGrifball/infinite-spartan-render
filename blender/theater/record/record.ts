// record.ts : a match's movement by the site's own replay scene, in Node, with nothing drawn (movement.ts), and all else its Blender file is made of (data.ts). It works in the folder it is
// started in, which has replay.json, court.glb, clips-{hammer,sword,ball,shared}.glb, fpclips-{hammer,sword,ball}.glb, ball.glb, thruster.glb, sounds.glb, medals.glb, goals.json (the map's goal plates: [{ team, x, y, z }], in the film's feet) and, for each player, full-<id>.glb,
// lite-<id>.glb and fp-<id>.glb.
import { element, graphics } from './browser';
import fs from 'node:fs';
import type * as THREE from 'three';
import { createReplayScene } from '@replay/replayScene';
import { looseBallAt, momentsAt, readReplay, Replay } from '@replay/replayFile';
import { FEET, prepare } from './data';
import { BY, Recorder } from './movement';

const WEAPONS = ['hammer', 'sword', 'ball'],
  began = performance.now();
const log = (...a: unknown[]): void => console.log(`${((performance.now() - began) / 1000).toFixed(1)} s`, ...a);
const have = (name: string): string => (fs.existsSync(name) ? name : '');
const needed = (name: string): string => {
  if (!have(name)) throw new Error('the folder has no ' + name);
  return name;
};
const each = (names: string[], prefix: string): Record<string, string> =>
  Object.fromEntries(names.map(n => [n, have(`${prefix}-${n}.glb`)]).filter(([, file]) => file));

/** A model without its pictures (nobody sees them here), as an address the scene loads it from. */
function bare(file: string): string {
  const b = fs.readFileSync(file),
    n = b.readUInt32LE(12),
    doc = JSON.parse(b.subarray(20, 20 + n).toString());
  for (const part of ['images', 'textures', 'samplers']) delete doc[part];
  doc.materials = (doc.materials ?? []).map((m: any) => ({ name: m.name }));
  for (const list of ['extensionsUsed', 'extensionsRequired'])
    if (doc[list]) doc[list] = doc[list].filter((x: string) => !/texture|materials|INFINITE|ENERGY|LIGHT/i.test(x));
  const text = Buffer.from(JSON.stringify(doc)),
    json = Buffer.concat([text, Buffer.alloc((4 - (text.length % 4)) % 4, ' ')]),
    rest = b.subarray(20 + n),
    head = Buffer.alloc(20);
  [0x46546c67, 2, 20 + json.length + rest.length, json.length, 0x4e4f534a].forEach((v, i) => head.writeUInt32LE(v, i * 4));
  return URL.createObjectURL(new Blob([head, json, rest], { type: 'model/gltf-binary' }));
}

/** A court of one triangle far below: on a map of its own the players stand as the film has them, in its pits too, not held up to the plain court's floor. */
function farBelow(): string {
  const corners = new Float32Array([0, -900, 0, 1, -900, 0, 0, -900, 1]);
  const doc = {
    asset: { version: '2.0' },
    scene: 0,
    scenes: [{ nodes: [0] }],
    nodes: [{ mesh: 0, name: 'court' }],
    meshes: [{ primitives: [{ attributes: { POSITION: 0 } }] }],
    accessors: [{ bufferView: 0, componentType: 5126, count: 3, type: 'VEC3', min: [0, -900, 0], max: [1, -900, 1] }],
    bufferViews: [{ buffer: 0, byteLength: 36 }],
    buffers: [{ byteLength: 36, uri: 'data:application/octet-stream;base64,' + Buffer.from(corners.buffer).toString('base64') }],
  };
  return URL.createObjectURL(new Blob([JSON.stringify(doc)], { type: 'model/gltf+json' }));
}

/** The site's replay scene with the match's models in it: how to show a moment of it, and the scene it is shown in. */
async function theater(
  replay: Replay,
  lite: Record<string, string>,
): Promise<{ show: (tick: number) => void; down: (player: number) => unknown; scene: THREE.Scene }> {
  let seen: THREE.Scene | null = null;
  const colors: any = new Proxy({}, { get: () => '#888888' }),
    warn = (...a: unknown[]) => log('WARN', ...a.map(x => (typeof x === 'string' ? x : JSON.stringify(x)).slice(0, 300)));
  const api = await createReplayScene(
    element() as any,
    replay,
    null,
    colors,
    () => undefined,
    { warn, info: () => undefined } as any,
    graphics(scene => (seen ??= scene)) as any,
  );
  for (const [kind, file] of Object.entries(each([...WEAPONS, 'shared'], 'clips'))) log('clips', kind, await api.animations(kind as any, bare(file)));
  if (have('thruster.glb')) log('thruster', await api.thruster(bare('thruster.glb')));
  log('ball', await api.ballModel(bare(needed('ball.glb'))));
  log('court', await api.court(farBelow()));
  const without = replay.players.filter(p => !lite[p.id]).map(p => p.id);
  if (without.length) throw new Error('no model of player ' + without.join(', '));
  for (const player of replay.players) log('spartan', player.id, await api.spartan(player.id, bare(lite[player.id])));
  const show = (tick: number) => api.show(momentsAt(replay, tick), looseBallAt(replay, tick), tick);
  show(replay.start + 60);
  if (!seen) throw new Error('nothing was shown');
  return { show, down: player => api.down(player), scene: seen };
}

async function main(): Promise<void> {
  const replay = readReplay(JSON.parse(fs.readFileSync(needed('replay.json'), 'utf8'))),
    court = needed('court.glb'),
    ids = replay.players.map(p => p.id).sort((a, b) => a - b),
    people = ids.map(String);
  const { show, down, scene } = await theater(replay, each(people, 'lite'));
  const movement = new Recorder(scene, ids, show, replay.start, replay.end, down).record(f => log('frame', f));
  fs.writeFileSync('movement.bin', movement.file);
  log('recorded', process.memoryUsage().rss >> 20, 'MB');
  const files = { court, sounds: have('sounds.glb'), medals: have('medals.glb'), goals: have('goals.json'), clips: each(WEAPONS, 'clips'), firstPerson: each(WEAPONS, 'fpclips'), full: each(people, 'full') };
  log('prepared', JSON.stringify(prepare(files, replay, ids, movement)));
  const players = ids.map((id, k) => ({ k, id, name: replay.players.find(p => p.id === id)!.name, team: replay.players.find(p => p.id === id)!.team }));
  const { thruster, frames } = movement;
  fs.writeFileSync(
    'match.json',
    JSON.stringify({ start: replay.start, end: replay.end, by: BY, frames, floor: +(replay.floor * FEET).toFixed(4), thruster, players }),
  );
}

try {
  await main();
} catch (e) {
  console.log('FAILED', (e as Error).stack);
  process.exitCode = 1;
}
