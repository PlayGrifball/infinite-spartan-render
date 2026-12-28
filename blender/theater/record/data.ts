// data.ts : what a match's Blender file needs beside the movement, all by the site's own code: the blasts, the sounds, what is written over the picture, the first-person arms,
// and the map's own numbers and pictures out of its court file. Each into a folder of the job.
import fs from 'node:fs';
import { Replay, momentsAt } from '@replay/replayFile';
import { blastsAt, BLAST_AFTER } from '@replay/gameHammerBlast';
import { Cue, cuesOf, recordingsOf } from '@replay/replaySounds';
import { playerMover } from '@replay/replayMover';
import { weaponClassOf } from '@replay/replayAnimation';
import { feedLine } from '@replay/replayEvents';
import { firstPersonLayers, firstPersonMotion, firstPersonWeapon, FirstPersonClipFacts } from '@replay/replayFirstPerson';
import { chaseShot, eyeShot } from '@replay/replayCamera';
import { readGameFog } from '@replay/gameFog';
import { readGameStars, starsLight, starsView } from '@replay/gameStars';
import { readGameNebula, nebulaStrength } from '@replay/gameNebula';

const FEET = 0.3048,
  UNIT = 3.048,
  BY = 2,
  CLASSES = ['hammer', 'sword', 'ball'] as const;

/** A GLB's JSON and its binary part. */
export const opened = (file: string): { doc: any; body: Buffer } => {
  const b = fs.readFileSync(file),
    n = b.readUInt32LE(12);
  return { doc: JSON.parse(b.subarray(20, 20 + n).toString()), body: b.subarray(28 + n) };
};
const piece = (doc: any, body: Buffer, view: number): Buffer => {
  const v = doc.bufferViews[view],
    at = v.byteOffset ?? 0;
  return body.subarray(at, at + v.byteLength);
};
const write = (folder: string, name: string, what: unknown): void => {
  fs.mkdirSync(folder, { recursive: true });
  fs.writeFileSync(`${folder}/${name}`, what instanceof Uint8Array ? what : JSON.stringify(what));
};
/** A data URI's bytes and its file ending. */
const picture = (uri: string): { bytes: Buffer; kind: string } => {
  const m = /^data:image\/(\w+);base64,/.exec(uri);
  if (!m) throw new Error('a picture that is not in the file');
  return { bytes: Buffer.from(uri.slice(m[0].length), 'base64'), kind: m[1] };
};
const keep = (folder: string, name: string, uri: string): string => {
  const p = picture(uri),
    file = `${name}.${p.kind}`;
  write(folder, file, p.bytes);
  return file;
};

/** Every hammer blast: its frame, where from, which way, and its streaks' own number. */
function blasts(replay: Replay): number[][] {
  const out: number[][] = [];
  for (const swing of replay.swings) {
    const landed = swing.tick + BLAST_AFTER * replay.tickRate;
    for (const b of blastsAt(replay, landed, (1 / 60) * 1.01))
      if (Math.abs(b.since) < 1e-6) {
        const up = ((b.z ?? replay.floor) - replay.floor) * FEET,
          a = [Math.cos(b.yaw) * Math.cos(b.pitch), Math.sin(b.pitch), -Math.sin(b.yaw) * Math.cos(b.pitch)];
        const row = [(landed - replay.start) / BY + 1, b.x * FEET + a[0] * 1.5, up + a[1] * 1.5 + 1.1, -b.y * FEET + a[2] * 1.5, b.yaw, b.pitch, b.seed];
        if (!out.some(o => o[0] === +row[0].toFixed(5) && o[6] === row[6])) out.push(row.map((v, i) => (i === 6 ? v : +v.toFixed(5))));
      }
  }
  return out;
}

/** Every sound and which recording of it plays: [player, seconds from the first frame, where in the recordings, how long, sound]. */
function sounds(replay: Replay, sheet: any, clips: Record<string, string>): unknown[][] {
  const sets: any = {};
  for (const weapon of CLASSES) {
    const facts = new Map(),
      { doc } = opened(clips[weapon]);
    for (const a of doc.animations) {
      const { layer, speed, ragdoll } = a.extras ?? {};
      if (ragdoll === undefined && layer !== 'overlay')
        facts.set(a.name, {
          duration: Math.max(...a.samplers.map((s: any) => doc.accessors[s.input].max[0])),
          speed: typeof speed === 'number' ? speed : 0,
          replacement: layer === 'replacement',
        });
    }
    sets[weapon] = { facts, falls: new Map() };
  }
  const mover = playerMover(replay, FEET),
    cues: Cue[] = [...cuesOf(replay)],
    had = new Map<number, number | null>();
  for (let tick = replay.start; tick <= replay.end; tick++)
    for (const m of momentsAt(replay, tick)) {
      const w = weaponClassOf(m.weapon, m.hasBall),
        now = mover.steps(m, w, sets[w]),
        before = had.get(m.player.id) ?? null;
      had.set(m.player.id, now);
      if (before !== null && now !== null && now > before && now - before <= 2)
        cues.push({ tick, player: m.player.id, sound: m.speed < 10 ? 'stepWalk' : 'stepRun' });
    }
  return cues.flatMap(cue => recordingsOf(sheet, cue).map(([at, length]) => [cue.player, +((cue.tick - replay.start) / 60).toFixed(4), at, length, cue.sound]));
}

/** What the site writes over the picture. Its times are frames. */
function marks(replay: Replay): any {
  const f = (t: number) => +((t - replay.start) / BY + 1).toFixed(1);
  return {
    start: f(replay.start),
    players: replay.players.map(p => ({ id: p.id, name: p.name, team: p.team, lives: p.lives.map(l => [f(l.t[0]), f(l.death ?? l.t[l.t.length - 1])]) })),
    scores: replay.scores.map(s => [f(s.tick), s.team, s.score]),
    carries: replay.carries.map(c => [c.player, f(c.from), f(c.to)]),
    kills: replay.kills.map(k => {
      const l = feedLine(replay, k);
      return [f(k.tick), l.killer?.id ?? null, l.victim?.id ?? null, l.weapon ?? null];
    }),
  };
}

/** Which first-person clips each player's arms play in each frame, and where their eyes are (`stood`: where the scene has their feet, 3 a player a frame). */
function arms(replay: Replay, files: Record<string, string>, ids: number[], stood: Float32Array, frames: number, folder: string): number {
  const facts = new Map(
    CLASSES.map(c => [
      c,
      new Map<string, FirstPersonClipFacts>(opened(files[c]).doc.animations.map((a: any) => [a.name, { duration: a.extras.duration, layer: a.extras.layer }])),
    ]),
  );
  const LAYERS = 8,
    WIDTH = 2 + LAYERS * 3,
    P = ids.length,
    used = new Map<string, number>(),
    rows = new Uint16Array(frames * P * WIDTH),
    places = new Int32Array(frames * P * 5);
  let most = 0;
  const last = ids.map(id => {
    const l = replay.players.find(p => p.id === id)!.lives[0];
    return { feet: (l ? [l.x[0] * FEET, 0, -l.y[0] * FEET] : [0, 0, 0]) as [number, number, number], yaw: 0 };
  });
  const seen = (shot: { position: ArrayLike<number>; target: ArrayLike<number> }, yaw: number) => {
    const [x, y, z] = [0, 1, 2].map(i => shot.target[i] - shot.position[i]);
    return [...Array.from(shot.position, v => Math.round(v * 10000)), Math.round(yaw * 100000), Math.round(Math.atan2(y, Math.hypot(x, z)) * 100000)];
  };
  for (let f = 0; f < frames; f++) {
    const tick = replay.start + f * BY,
      at = new Map(momentsAt(replay, tick).map(m => [m.player.id, m]));
    ids.forEach((id, k) => {
      const m = at.get(id),
        o = (f * P + k) * 3,
        r = (f * P + k) * WIDTH;
      // Down: seen from behind and above where they lie, as the site has it
      if (!m) {
        places.set(seen(chaseShot(last[k].feet, last[k].yaw, -0.6), last[k].yaw), (f * P + k) * 5);
        return;
      }
      const feet: [number, number, number] = [stood[o], stood[o + 1], stood[o + 2]],
        yaw = m.yaw ?? m.heading ?? 0;
      last[k] = { feet, yaw };
      places.set(seen(eyeShot(feet, yaw, m.pitch), yaw), (f * P + k) * 5);
      const motion = firstPersonMotion(replay, m, tick, FEET),
        weapon = firstPersonWeapon(motion, m.weapon, m.hasBall, facts.get('ball')!.get('throw_weapon')!.duration);
      // A row: the class (0 none) + 4 with the ball, how many layers; each layer: clip, weight in 1/60000, place in it in 1/10000 s
      rows[r] = 4;
      if (!weapon) return;
      const layers = firstPersonLayers(weapon, facts.get(weapon)!, motion);
      most = Math.max(most, layers.length);
      if (most > LAYERS) throw new Error('more layers than room');
      rows[r] = 4 + CLASSES.indexOf(weapon) + 1 + (m.hasBall ? 8 : 0);
      rows[r + 1] = layers.length;
      layers.forEach((l, i) => {
        const key = weapon + ':' + l.clip;
        if (!used.has(key)) used.set(key, used.size);
        rows.set([used.get(key)!, Math.round(l.weight * 60000), Math.round(l.time * 10000)], r + 2 + i * 3);
      });
    });
  }
  write(folder, 'rows.bin', new Uint8Array(rows.buffer));
  write(folder, 'places.bin', new Uint8Array(places.buffer));
  write(folder, 'facts.json', {
    frames,
    width: WIDTH,
    players: P,
    clips: [...used.keys()],
    layer: [...used.keys()].map(k => facts.get(k.split(':')[0] as any)!.get(k.split(':')[1])!.layer),
  });
  return most;
}

/** The energy sword's materials out of a Spartan's file: their values and pictures. */
function blade(files: string[], folder: string): number {
  const out: any = {};
  for (const file of files) {
    const { doc, body } = opened(file);
    for (const m of doc.materials ?? []) {
      const e = m.extensions?.PLAYGRIFBALL_energy_sword;
      if (!e || out[m.name]) continue;
      const pictures: any = {};
      for (const [slot, i] of Object.entries(e.textures)) {
        const t = doc.textures[i as number],
          s = t.source ?? (Object.values(t.extensions)[0] as any).source,
          image = doc.images[s];
        pictures[slot] = `${m.name}-${slot}.${image.mimeType.split('/')[1]}`;
        write(folder, pictures[slot], piece(doc, body, image.bufferView));
      }
      out[m.name] = { values: e.values, pictures };
    }
  }
  write(folder, 'blade.json', out);
  return Object.keys(out).length;
}

const surroundings = (o: any): any => {
  if (!o || typeof o !== 'object') return null;
  if (o.environment?.effects || o.environment?.sky) return o.environment;
  for (const k in o) {
    if (k === 'bufferViews' || k === 'accessors') continue;
    const r = surroundings(o[k]);
    if (r) return r;
  }
  return null;
};

/** The map's own: its effects, beams, display, water, sky and scoreboard, out of its court file. What a map has none of is left out. */
function map(court: string, replay: Replay, out: string): string[] {
  const env = surroundings(opened(court).doc),
    had: string[] = [];
  if (!env) return had;
  const film = [replay.start, replay.end, replay.kills.length, replay.carries.length];
  if (env.effects) {
    const e = env.effects,
      fx: any = {
        unit: e.unitMeters,
        gravity: e.gravity,
        systems: e.systems,
        placed: (env.placedEffects ?? []).filter((p: any) => e.systems[p.effect]),
        pictures: {},
        film,
      };
    for (const [k, p] of Object.entries(e.pictures ?? {}) as [string, any][])
      fx.pictures[k] = { file: keep(out + '/fx', k, typeof p === 'string' ? p : (p.uri ?? p.picture)), columns: p.columns, rows: p.rows };
    if (env.beam && env.beacons?.length) {
      const { pictures, ...beam } = env.beam;
      for (const [k, p] of Object.entries(pictures)) keep(out + '/fx', 'beam-' + k, p as string);
      fx.beam = beam;
      fx.beacons = env.beacons;
      had.push('beam');
    }
    write(out + '/fx', 'fx.json', fx);
    had.push('effects');
    const blast = e.models?.hammerBlast;
    if (blast) {
      const pictures: any = {};
      for (const [k, i] of Object.entries(blast.pictures) as [string, string][]) pictures[k] = keep(out + '/blast', k, e.modelPictures[i]);
      write(out + '/blast', 'blast.json', { ...blast, pictures });
      had.push('blast');
    }
  }
  if (env.display) {
    write(out, 'display.json', env.display);
    had.push('display');
  }
  const surface = env.water?.surfaces?.[0];
  if (surface) {
    for (const [k, uri] of Object.entries(surface.pictures)) keep(out + '/water', k, uri as string);
    write(out + '/water', 'water.json', { material: surface.material, values: surface.values, curves: env.water.curves });
    had.push('water');
  }
  const stars = readGameStars(env),
    nebula = readGameNebula(env),
    fog = readGameFog(env);
  if (stars && nebula && fog) {
    const view = starsView(env);
    keep(out + '/sky', 'stars', env.stars.pictures.color);
    keep(out + '/sky', 'twinkle', env.stars.pictures.twinkle);
    keep(out + '/sky', 'nebula', env.nebula.picture);
    const { pictures: _, ...plain } = stars as any;
    write(out + '/sky', 'env.json', env);
    write(out + '/sky', 'nums.json', { fog, light: starsLight(stars, view), nebula: nebulaStrength(nebula, view), stars: plain, band: nebula.band });
    had.push('sky');
  }
  write(out, 'board.json', { board: env.scoreboard?.teams ?? [] });
  return had;
}

export interface Job {
  replay: string;
  court: string;
  sounds?: string;
  clips: Record<string, string>;
  firstPerson: Record<string, string>;
  full: Record<string, string>;
}

/** Everything beside the movement, into the job's folder. Says what it made. */
export function prepare(job: Job, replay: Replay, ids: number[], stood: Float32Array, frames: number, out: string): Record<string, unknown> {
  // Players go by their place among the match's (`ids`), in every file
  const k = (id: number | null) => (id === null ? null : ids.indexOf(id)),
    told = marks(replay),
    said: Record<string, unknown> = {};
  told.players = told.players.filter((p: any) => ids.includes(p.id)).map((p: any) => ({ ...p, id: k(p.id) }));
  told.carries = told.carries.map(([p, ...rest]: number[]) => [k(p), ...rest]);
  told.kills = told.kills.map(([f, a, b, w]: any[]) => [f, k(a), k(b), w]);
  const hits = blasts(replay);
  write(out + '/blast', 'list.json', hits);
  said['blasts'] = hits.length;
  said['map'] = map(job.court, replay, out);
  const board = JSON.parse(fs.readFileSync(out + '/board.json', 'utf8'));
  const points = [0, 0];
  // The board on the wall: both teams' points from a whole frame on, and who has the ball
  write(out, 'board.json', {
    ...board,
    scores: told.scores.map(([f, team, score]: number[]) => {
      points[team] = score;
      return [Math.floor(f), ...points];
    }),
    carries: told.carries.map(([p, a, b]: number[]) => [p, Math.floor(a), Math.floor(b)]),
  });
  write(out + '/sound', 'marks.json', told);
  said['kills'] = told.kills.length;
  if (job.sounds) {
    const { doc, body } = opened(job.sounds),
      sheet = doc.extras.sounds,
      list = sounds(replay, sheet, job.clips).map(([p, ...rest]) => [k(p as number), ...rest]);
    write(out + '/sound', 'list.json', list);
    write(out + '/sound', 'all.mp3', piece(doc, body, doc.audio?.bufferView ?? sheet.bufferView ?? 0));
    said['sounds'] = list.length;
  }
  said['layers'] = arms(replay, job.firstPerson, ids, stood, frames, out + '/arms');
  said['blades'] = blade(Object.values(job.full), out + '/blade');
  return said;
}
