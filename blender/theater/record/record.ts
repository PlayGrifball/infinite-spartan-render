// record.ts : a match's movement by the site's own replay scene, in Node, with nothing drawn, and all else its Blender file is made of (data.ts). node record.cjs <job folder>
// In the folder: replay.json, court.glb, clips-{hammer,sword,ball,shared}.glb, fpclips-{hammer,sword,ball}.glb, ball.glb, thruster.glb, sounds.glb and, for each player, full-<id>.glb, lite-<id>.glb, fp-<id>.glb.
import * as THREE from 'three';
import fs from 'node:fs';
import { createReplayScene } from '@replay/replayScene';
import { prepare } from './data';
import { looseBallAt, momentsAt, readReplay } from '@replay/replayFile';
const out = process.argv[2],
  g = globalThis as any,
  have = (name: string) => (fs.existsSync(`${out}/${name}`) ? `${out}/${name}` : '');
const each = (kinds: string[], prefix: string) => Object.fromEntries(kinds.map(k => [k, have(`${prefix}-${k}.glb`)]).filter(([, f]) => f));
const people = fs
    .readdirSync(out)
    .map(f => /^lite-(\d+)\.glb$/.exec(f)?.[1])
    .filter((x): x is string => !!x),
  WEAPON = ['hammer', 'sword', 'ball'];
const job = {
  replay: have('replay.json'),
  court: have('court.glb'),
  sounds: have('sounds.glb'),
  ball: have('ball.glb'),
  thruster: have('thruster.glb'),
  clips: each([...WEAPON, 'shared'], 'clips'),
  firstPerson: each(WEAPON, 'fpclips'),
  spartans: each(people, 'lite'),
  full: each(people, 'full'),
};
const nothing = () => undefined,
  quiet: any = new Proxy(
    function () {
      /* nothing */
    },
    { get: (_, k) => (k === Symbol.toPrimitive ? () => 0 : k === 'then' ? undefined : quiet), apply: () => quiet, construct: () => quiet },
  );
const element = () => ({
  style: {},
  getContext: () => null,
  addEventListener: nothing,
  removeEventListener: nothing,
  setAttribute: nothing,
  getRootNode: () => g.document,
  clientWidth: 640,
  clientHeight: 360,
  width: 640,
  height: 360,
  get ownerDocument() {
    return (globalThis as any).document;
  },
  getBoundingClientRect: () => ({ left: 0, top: 0, width: 640, height: 360 }),
  setPointerCapture: nothing,
  releasePointerCapture: nothing,
  focus: nothing,
});
g.window ??= g;
g.self ??= g;
g.document = {
  createElement: element,
  createElementNS: element,
  addEventListener: nothing,
  removeEventListener: nothing,
  hidden: false,
  body: element(),
  documentElement: element(),
};
g.matchMedia = () => ({ matches: false, addEventListener: nothing, removeEventListener: nothing });
g.IntersectionObserver = g.ResizeObserver = class {
  observe() {
    /* */
  }
  unobserve() {
    /* */
  }
  disconnect() {
    /* */
  }
  takeRecords() {
    return [];
  }
};
g.ProgressEvent ??= class extends Event {};
g.addEventListener ??= nothing;
g.removeEventListener ??= nothing;
g.requestAnimationFrame = () => 0;
g.cancelAnimationFrame = nothing;
g.devicePixelRatio = 1;
g.createImageBitmap = async () => ({ width: 1, height: 1, close: nothing });
let scene: THREE.Scene | null = null;
const graphics = async (_three: unknown, canvas: any) =>
  ({
    renderer: new Proxy(
      {
        domElement: canvas,
        capabilities: { maxTextureSize: 4096, getMaxAnisotropy: () => 1 },
        info: { render: {}, memory: {}, programs: [] },
        render: (s: THREE.Scene) => {
          scene ??= s;
        },
        setSize: nothing,
        dispose: nothing,
      },
      { get: (t: any, k) => (k in t ? t[k] : k === 'then' ? undefined : quiet) },
    ),
    environment: null,
    anisotropy: 1,
    gpu: { name: null, maxTextureSize: 4096 },
    dispose: nothing,
  }) as any;
const t0 = performance.now(),
  log = (...a: unknown[]) => console.log(`${((performance.now() - t0) / 1000).toFixed(1)} s`, ...a);
process.on('unhandledRejection', e => {
  console.log('REJECTED', (e as Error)?.stack?.slice(0, 600));
});
/** A model without its pictures: nobody sees them here. */
const url = (file: string) => {
  const b = fs.readFileSync(file),
    n = b.readUInt32LE(12),
    j = JSON.parse(b.subarray(20, 20 + n).toString());
  delete j.images;
  delete j.textures;
  delete j.samplers;
  j.materials = (j.materials ?? []).map((m: any) => ({ name: m.name }));
  for (const k of ['extensionsUsed', 'extensionsRequired']) if (j[k]) j[k] = j[k].filter((x: string) => !/texture|materials|INFINITE|ENERGY|LIGHT/i.test(x));
  const json = Buffer.from(JSON.stringify(j)),
    pad = Buffer.concat([json, Buffer.alloc((4 - (json.length % 4)) % 4, 32)]),
    rest = b.subarray(20 + n),
    head = Buffer.alloc(20);
  head.writeUInt32LE(0x46546c67, 0);
  head.writeUInt32LE(2, 4);
  head.writeUInt32LE(20 + pad.length + rest.length, 8);
  head.writeUInt32LE(pad.length, 12);
  head.writeUInt32LE(0x4e4f534a, 16);
  return URL.createObjectURL(new Blob([head, pad, rest], { type: 'model/gltf-binary' }));
};
(async () => {
  for (const [file, name] of [[job.replay, 'replay.json'], [job.court, 'court.glb'], [job.ball, 'ball.glb']]) if (!file) throw new Error('the folder has no ' + name);
  const replay = readReplay(JSON.parse(fs.readFileSync(job.replay, 'utf8'))),
    colors: any = new Proxy({}, { get: () => '#888888' });
  const said =
    (kind: string) =>
    (...a: unknown[]) =>
      log(kind, ...a.map(x => (typeof x === 'string' ? x : JSON.stringify(x)).slice(0, 300)));
  const api = await createReplayScene(element() as any, replay, null, colors, nothing, { warn: said('WARN'), info: nothing } as any, graphics as any);
  log('scene');
  for (const kind of ['hammer', 'sword', 'ball', 'shared'].filter(k => job.clips[k]))
    log('clips', kind, await api.animations(kind as any, url(job.clips[kind])));
  if (job.thruster) log('thruster', await api.thruster(url(job.thruster)));
  if (job.ball) log('ball', await api.ballModel(url(job.ball)));
  // A court of one triangle far below: on a map of its own the players stand as the film has them, in its pits too, not held up to the plain court's floor
  const triangle = Buffer.from(new Float32Array([0, -900, 0, 1, -900, 0, 0, -900, 1]).buffer),
    doc = JSON.stringify({
      asset: { version: '2.0' },
      scene: 0,
      scenes: [{ nodes: [0] }],
      nodes: [{ mesh: 0, name: 'court' }],
      meshes: [{ primitives: [{ attributes: { POSITION: 0 } }] }],
      accessors: [{ bufferView: 0, componentType: 5126, count: 3, type: 'VEC3', min: [0, -900, 0], max: [1, -900, 1] }],
      bufferViews: [{ buffer: 0, byteLength: 36 }],
      buffers: [{ byteLength: 36, uri: 'data:application/octet-stream;base64,' + triangle.toString('base64') }],
    });
  log('court', await api.court(URL.createObjectURL(new Blob([doc], { type: 'model/gltf+json' }))));
  const without = replay.players.filter(p => !job.spartans[p.id]).map(p => p.id);
  if (without.length) throw new Error('no model of player ' + without.join(', '));
  for (const [player, file] of Object.entries(job.spartans)) log('spartan', player, await api.spartan(+player, url(file as string)));
  const at = (tick: number) => api.show(momentsAt(replay, tick), looseBallAt(replay, tick), tick);
  const FROM = replay.start,
    TO = replay.end,
    BY = 2;
  at(FROM + 60);
  const S = scene!;
  if (!S) throw new Error('nothing was shown');
  // Each player's bones in one order, each once, and what they hold and wear
  const seats = replay.players
    .map(p => p.id)
    .sort((a, b) => a - b)
    .map(id => {
      const group = S.getObjectByName('player-' + id)!,
        bones: THREE.Object3D[] = [],
        seen = new Set<string>(),
        weapons: THREE.Object3D[] = [];
      group.traverse(x => {
        if ((x as THREE.Bone).isBone && x.name.startsWith('b_') && !seen.has(x.name)) {
          seen.add(x.name);
          bones.push(x);
        }
        if (typeof x.userData?.['weapon'] === 'string') weapons.push(x);
      });
      return { id, group, bones, weapons };
    });
  const names = seats[0].bones.map(b => b.name),
    at_ = new Map(names.map((n, i) => [n, i]));
  for (const seat of seats) {
    const by = new Map(seat.bones.map(b => [b.name, b]));
    seat.bones = names.map(n => by.get(n)!);
  }
  const parents = seats[0].bones.map(b => at_.get(b.parent?.name ?? '') ?? -1),
    N = names.length;
  const shown = (o: THREE.Object3D) => {
    for (let n: THREE.Object3D | null = o; n; n = n.parent) if (!n.visible) return false;
    return true;
  };
  // Which bones change place from their parent, and how each weapon lies in the hand
  const first = seats.map(p => p.bones.map(b => b.position.toArray())),
    most = names.map(() => 0),
    grip = names.indexOf('b_r_grip'),
    held: Record<string, any> = {};
  const lies = (seat: (typeof seats)[0], w: THREE.Object3D) => {
    const h = seat.bones[grip];
    h.updateWorldMatrix(true, false);
    w.updateWorldMatrix(true, false);
    return new THREE.Matrix4().copy(h.matrixWorld).invert().multiply(w.matrixWorld).elements;
  };
  for (let t = FROM; t < TO; t += 62) {
    at(t);
    seats.forEach((p, k) => {
      p.bones.forEach((b, i) => {
        for (let c = 0; c < 3; c++) most[i] = Math.max(most[i], Math.abs(b.position.getComponent(c) - first[k][i][c]));
      });
      if (t < FROM + 7200 && p.group.visible)
        for (const w of p.weapons) {
          if (w.userData['stowed']) continue;
          const key = JSON.stringify([...lies(p, w)].map(v => +v.toFixed(3))),
            m = (held[w.userData['weapon']] ??= {});
          m[key] = (m[key] ?? 0) + 1;
        }
    });
  }
  for (const k in held) held[k] = JSON.parse((Object.entries(held[k]) as [string, number][]).sort((a, b) => b[1] - a[1])[0][0]);
  const moving = names.map((_, i) => i).filter(i => parents[i] < 0 || most[i] > 2e-4),
    M = moving.length,
    P = seats.length,
    count = Math.floor((TO - FROM) / BY) + 1;
  log('bones', N, 'moving', M, 'frames', count);
  const still = seats.map(seat => seat.bones.map((b, i) => (moving.includes(i) ? null : b.position.toArray().map(v => +v.toFixed(6)))));
  const turns = new Int16Array(count * P * N * 4),
    places = new Float32Array(count * P * M * 3),
    ball = new Float32Array(count * 7),
    stood = new Float32Array(count * P * 3),
    rows: unknown[] = [],
    p = new THREE.Vector3(),
    q = new THREE.Quaternion(),
    c = new THREE.Vector3();
  let thruster = false;
  for (let f = 0; f < count; f++) {
    at(FROM + f * BY);
    const row: unknown[] = [];
    seats.forEach((seat, k) => {
      const on = shown(seat.group);
      thruster ||= on && seat.weapons.some(w => w.userData['stowed'] === 'thruster' && shown(w));
      stood.set(seat.group.position.toArray(), (f * P + k) * 3);
      row.push([
        +on,
        seat.weapons
          .filter(w => shown(w) && w.userData['stowed'] !== 'thruster')
          .map(w => {
            const n = w.userData['weapon'];
            if (w.userData['stowed']) return '~' + w.userData['stowed'];
            const e = lies(seat, w),
              h = held[n];
            if (!on || !h || Math.hypot(e[12] - h[12], e[13] - h[13], e[14] - h[14]) < 0.02) return n;
            w.matrixWorld.decompose(p, q, c);
            return [n, ...[p.x, p.y, p.z, q.x, q.y, q.z, q.w].map(v => +v.toFixed(4))];
          }),
      ]);
      if (!on) return;
      for (let i = 0; i < N; i++) {
        const b = seat.bones[i];
        let r: THREE.Quaternion = b.quaternion,
          a: THREE.Vector3 = b.position;
        if (parents[i] < 0) {
          b.updateWorldMatrix(true, false);
          b.matrixWorld.decompose(p, q, c);
          r = q;
          a = p;
        }
        const o = ((f * P + k) * N + i) * 4;
        turns[o] = Math.round(r.x * 32767);
        turns[o + 1] = Math.round(r.y * 32767);
        turns[o + 2] = Math.round(r.z * 32767);
        turns[o + 3] = Math.round(r.w * 32767);
        const m = moving.indexOf(i);
        if (m >= 0) {
          const v = ((f * P + k) * M + m) * 3;
          places[v] = a.x;
          places[v + 1] = a.y;
          places[v + 2] = a.z;
        }
      }
    });
    const B = S.getObjectByName('ball');
    let there = 0;
    if (B && shown(B)) {
      B.updateWorldMatrix(true, false);
      B.matrixWorld.decompose(p, q, c);
      ball.set([p.x, p.y, p.z, q.x, q.y, q.z, q.w], f * 7);
      there = 1;
    }
    rows.push([there, row]);
    if (f % 3000 === 0) log('frame', f);
  }
  fs.mkdirSync(out, { recursive: true });
  const head = Buffer.from(
      JSON.stringify({
        from: FROM,
        by: BY,
        count,
        players: seats.map(x => x.id),
        names,
        parents,
        moving,
        still,
        held,
        bytes: places.byteLength + ball.byteLength + turns.byteLength,
        frames: rows,
      }),
    ),
    size = Buffer.alloc(4);
  size.writeUInt32LE(head.length);
  fs.writeFileSync(
    out + '/part-00.png',
    Buffer.concat([
      size,
      head,
      Buffer.alloc((4 - ((4 + head.length) % 4)) % 4),
      Buffer.from(places.buffer),
      Buffer.from(ball.buffer),
      Buffer.from(turns.buffer),
    ]),
  );
  log('written', process.memoryUsage().rss >> 20, 'MB');
  log(
    'prepared',
    JSON.stringify(
      prepare(
        job,
        replay,
        seats.map(x => x.id),
        stood,
        count,
        out,
      ),
    ),
  );
  fs.writeFileSync(
    out + '/match.json',
    JSON.stringify({
      start: FROM,
      end: TO,
      by: BY,
      frames: count,
      floor: +(replay.floor * 0.3048).toFixed(4),
      thruster,
      players: seats.map((x, k) => {
        const player = replay.players.find(y => y.id === x.id)!;
        return { k, id: x.id, name: player.name, team: player.team };
      }),
    }),
  );
})().catch(e => {
  console.log('FAILED', e.stack);
  process.exit(1);
});
