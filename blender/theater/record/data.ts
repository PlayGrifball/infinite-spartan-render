// data.ts : what a match's Blender file needs beside the movement, all by the site's own code: the blasts, the sounds, what is written over the picture, the first-person arms,
// and the map's own numbers and pictures out of its court file. Each into a folder of the job.
import fs from 'node:fs';
import { Replay, ReplayCourt, momentsAt } from '@replay/replayFile';
import { blastsAt, BLAST_AFTER } from '@replay/gameHammerBlast';
import { Announcer, heardLines, linesOf } from '@replay/replayAnnouncer';
import { medalsAt, MedalSheet } from '@replay/replayMedals';
import { musicOf } from '@replay/replayMusic';
import { Cue, cuesOf, loudness, recordingsOf, SoundSheet } from '@replay/replaySounds';
import { playerMover } from '@replay/replayMover';
import { weaponClassOf } from '@replay/replayAnimation';
import { feedLine } from '@replay/replayEvents';
import { firstPersonLayers, firstPersonMotion, firstPersonWeapon, FirstPersonClipFacts } from '@replay/replayFirstPerson';
import { chaseShot, eyeShot } from '@replay/replayCamera';
import { readGameFog } from '@replay/gameFog';
import { readGameStars, starsLight, starsView } from '@replay/gameStars';
import { readGameNebula, nebulaStrength } from '@replay/gameNebula';
import { explosionsOf } from '@replay/replayGoals';
import { readGoalExplosion } from '@replay/gameGoalExplosion';
import { GoalSparks, sparksOf } from '@replay/gameGoalSparks';
import { BY, Movement } from './movement';

/** A foot, the film's own measure, in meters. */
export const FEET = 0.3048;
const CLASSES = ['hammer', 'sword', 'ball'] as const;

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
    for (const b of blastsAt(replay, landed, (1 / 60) * 1.01).filter(b => Math.abs(b.since) < 1e-6)) {
      const up = ((b.z ?? replay.floor) - replay.floor) * FEET,
        a = [Math.cos(b.yaw) * Math.cos(b.pitch), Math.sin(b.pitch), -Math.sin(b.yaw) * Math.cos(b.pitch)];
      const row = [(landed - replay.start) / BY + 1, b.x * FEET + a[0] * 1.5, up + a[1] * 1.5 + 1.1, -b.y * FEET + a[2] * 1.5, b.yaw, b.pitch, b.seed];
      if (!out.some(o => o[0] === +row[0].toFixed(5) && o[6] === row[6])) out.push(row.map((v, i) => (i === 6 ? v : +v.toFixed(5))));
    }
  }
  return out;
}

type Triple = [number, number, number];
const crossed = (a: Triple, b: Triple): Triple => [a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0]];
/** How many numbers a spark has in goal/sparks.bin: where it is and the way it flies (the scene's axes, meters from the marker), its size before it is stretched, its age and its speed (0 to 1 each). */
const OF_A_SPARK = 9;

/** The sparks of a moment, each as its numbers, one after another. */
function sparkRows(flight: ReturnType<typeof sparksOf>, sparks: GoalSparks, axes: Triple[], unit: number, since: number): number[] {
  const turned = (v: Triple, by: number) => [0, 1, 2].map(i => axes.reduce((sum, axis, a) => sum + axis[i] * v[a] * by, 0));
  return flight(since).flatMap(spark => {
    const speed = Math.min(Math.hypot(...spark.going) * sparks.fastest, 1);
    return [...turned(spark.at, unit), ...turned(spark.going, 1), spark.size * unit, spark.since / spark.lifetime, speed];
  });
}

/**
 * What the mode sets off at every goal, on the plate of the team that did not score (`plates`: the map's; where who scored stood when they are not known): each one's frame, place and number,
 * and its sparks as the site steps them, a match frame at a time (goal/sparks.bin: for each goal, each kind of spark and each frame `most` of them, a size of 0 for none).
 */
function explosions(env: any, replay: Replay, plates: ReplayCourt['goals']): number {
  const explosion = readGoalExplosion(env),
    models = env.effects?.modelPictures ?? {};
  if (!explosion) return 0;
  const listed = explosionsOf(replay, plates.length > 0 ? { goals: plates, ball: null, spawns: [] } : null).map(({ tick, at }) =>
    [+((tick - replay.start) / BY + 1).toFixed(5), +(at.x * FEET).toFixed(4), +(((at.z ?? replay.floor) - replay.floor) * FEET).toFixed(4), +(-at.y * FEET).toFixed(4), tick]);
  const showers = explosion.sparks ?? [],
    unit = explosion.unitMeters,
    frames = Math.ceil(explosion.seconds * 30) + 1,
    along: Triple = [explosion.along[0], explosion.along[2], -explosion.along[1]],
    left = crossed(along, [0, 1, 0]),
    most = Math.max(0, ...showers.map(s => s.most)),
    all = new Float32Array(listed.length * showers.length * frames * most * OF_A_SPARK);
  listed.forEach(([frame, , , , seed], g) =>
    showers.forEach((sparks, s) => {
      const axes: Triple[] = sparks.turned ? [along, left, [0, -1, 0]] : [[0, 1, 0], left, along],
        flight = sparksOf(sparks, seed + s, { scale: explosion.scale, gravity: explosion.gravity, up: sparks.turned ? [0, 0, -1] : [1, 0, 0] }, explosion.marker);
      for (let f = 0; f < frames; f++) all.set(sparkRows(flight, sparks, axes, unit, (Math.ceil(frame) + f - frame) / 30), ((g * showers.length + s) * frames + f) * most * OF_A_SPARK);
    }),
  );
  const { pictures: _, ...own } = env.effects.models.goalExplosion;
  write('goal', 'goal.json', { ...own, unit, frames, most, pictures: keepAll('goal', Object.fromEntries(idsOf(own).map(id => [id, models[id]]))) });
  write('goal', 'list.json', listed);
  write('goal', 'sparks.bin', new Uint8Array(all.buffer));
  return listed.length;
}
/** Every picture an explosion's parts name, by its bitmap's number. */
const idsOf = (own: any): string[] => {
  const parts = [...own.systems, own.flash, ...(own.sparks ?? [])].flatMap((part: any) => Object.values(part.pictures));
  return [...new Set([...parts, own.wave?.picture, own.wave?.mask, ...(own.flare?.rings ?? []).map((ring: any) => ring.picture)].filter(Boolean) as string[])];
};

/** What the site's mover asks of a weapon class's clips: how long each lasts and how fast it walks. */
function clipFacts(file: string): any {
  const facts = new Map(),
    { doc } = opened(file);
  for (const a of doc.animations) {
    const { layer, speed, ragdoll } = a.extras ?? {};
    if (ragdoll !== undefined || layer === 'overlay') continue;
    const duration = Math.max(...a.samplers.map((s: any) => doc.accessors[s.input].max[0]));
    facts.set(a.name, { duration, speed: typeof speed === 'number' ? speed : 0, replacement: layer === 'replacement' });
  }
  return { facts, falls: new Map() };
}

/** Every step a player takes: as the foot of the walk or the run they are in comes down. */
function steps(replay: Replay, clips: Record<string, string>): Cue[] {
  const sets = Object.fromEntries(CLASSES.map(weapon => [weapon, clipFacts(clips[weapon])])),
    mover = playerMover(replay, FEET),
    out: Cue[] = [],
    had = new Map<number, number | null>();
  for (let tick = replay.start; tick <= replay.end; tick++)
    for (const m of momentsAt(replay, tick)) {
      const w = weaponClassOf(m.weapon, m.hasBall),
        now = mover.steps(m, w, sets[w]),
        before = had.get(m.player.id) ?? null;
      had.set(m.player.id, now);
      if (before !== null && now !== null && now > before && now - before <= 2)
        out.push({ tick, player: m.player.id, sound: m.speed < 10 ? 'stepWalk' : 'stepRun' });
    }
  return out;
}

/** Who makes the sounds that come from nowhere (a goal's, a killed carrier's), and from which number down the places are that sounds come from without a player (the plates where goals explode). */
const NOWHERE = -1,
  PLACES = -2;
/** Two ways of fading with distance count as one when neither is ever this much louder than the other: each is a speaker of its own for each player. */
const ALIKE = 0.3;
/** Two places this near each other, in meters, are one. */
const BESIDE = 3;
/** As far as anything on the map is heard, in meters. */
const FARTHEST = 100;

type Far = [number, number][];
/** The ways the match's sounds fade, each once: `of` says which one a layer's is. */
function fadings(): { ways: Far[]; of: (far: Far) => number } {
  const ways: Far[] = [],
    left = (far: Far, meters: number) => loudness({ db: 0, far }, meters),
    known = new Map<Far, number>();
  const alike = (one: Far, other: Far) => {
    for (let meters = 0; meters <= FARTHEST; meters += 0.25) if (Math.abs(left(one, meters) - left(other, meters)) >= ALIKE) return false;
    return true;
  };
  return {
    ways,
    of(far) {
      if (!known.has(far)) {
        let way = ways.findIndex(w => alike(w, far));
        if (way < 0) way = ways.push(far) - 1;
        known.set(far, way);
      }
      return known.get(far)!;
    },
  };
}

/**
 * Every sound and which recording of it plays: who makes it (a player, NOWHERE, or a place), how it fades (by its number in `ways`; -1: it does not), seconds from the first
 * frame, the recording (its number), how long, how loud, and which sound. And the announcer's: as a match watched with nobody has them, and as each player hears them;
 * and from when to when the deciding round's music plays, if there is one.
 */
function sounds(replay: Replay, sheet: SoundSheet, clips: Record<string, string>, falls: [number, number][], plates: ReplayCourt['goals'], ids: number[]) {
  const seconds = (tick: number) => +((tick - replay.start) / replay.tickRate).toFixed(4),
    round = (loud: number) => +loud.toFixed(5),
    fallen = falls.map(([tick, player]): Cue => ({ tick, player, sound: 'bodyFall' })),
    places: number[][] = [],
    { ways, of } = fadings();
  const placed = (place: readonly number[]) => {
    const at = places.findIndex(p => Math.hypot(...p.map((v, i) => v - place[i])) < BESIDE);
    return PLACES - (at < 0 ? places.push([...place]) - 1 : at);
  };
  const made = [...cuesOf(replay, plates.length > 0 ? { goals: plates, ball: null, spawns: [] } : null), ...steps(replay, clips), ...fallen].flatMap(cue => {
    const maker = cue.place ? placed(cue.place) : cue.mode ? NOWHERE : ids.indexOf(cue.player);
    return recordingsOf(sheet, cue).map(({ recording, seconds: long, layer }) => {
      const way = layer.far && maker !== NOWHERE ? of(layer.far) : -1;
      return [maker, way, +(seconds(cue.tick) + (layer.late ?? 0)).toFixed(4), recording, long, round(loudness({ db: layer.db }, 0)), cue.sound];
    });
  });
  const lines = linesOf(replay);
  const saidTo = (watched: number | null) => {
    const announcer = new Announcer();
    return heardLines(replay, lines, watched).flatMap(({ tick, sound }) =>
      recordingsOf(sheet, { tick, player: 0, sound }).flatMap(({ recording, seconds: long, layer }) => {
        const from = announcer.asks(sound, seconds(tick), long);
        return from === null ? [] : [[+from.toFixed(4), recording, long, round(loudness(layer, 0)), sound]];
      }),
    );
  };
  const piece = musicOf(replay);
  return { made, ways, places, said: { all: saidTo(null), players: ids.map(saidTo) }, music: piece && [seconds(piece.from), seconds(piece.to)] };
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
function arms(replay: Replay, files: Record<string, string>, ids: number[], stood: Float32Array, frames: number): number {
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
  write('arms', 'rows.bin', new Uint8Array(rows.buffer));
  write('arms', 'places.bin', new Uint8Array(places.buffer));
  write('arms', 'facts.json', {
    frames,
    width: WIDTH,
    players: P,
    clips: [...used.keys()],
    layer: [...used.keys()].map(k => facts.get(k.split(':')[0] as any)!.get(k.split(':')[1])!.layer),
  });
  return most;
}

/** The energy sword's materials out of the Spartans' files: their values and pictures. */
function blade(files: string[]): number {
  const out: any = {};
  for (const { doc, body } of files.map(opened))
    for (const m of doc.materials ?? []) {
      const sword = m.extensions?.PLAYGRIFBALL_energy_sword;
      if (!sword || out[m.name]) continue;
      const imageOf = (texture: any) => doc.images[texture.source ?? (Object.values(texture.extensions)[0] as any).source];
      const pictures = Object.entries(sword.textures as Record<string, number>).map(([slot, i]) => {
        const image = imageOf(doc.textures[i]),
          name = `${m.name}-${slot}.${image.mimeType.split('/')[1]}`;
        write('blade', name, piece(doc, body, image.bufferView));
        return [slot, name];
      });
      out[m.name] = { values: sword.values, pictures: Object.fromEntries(pictures) };
    }
  write('blade', 'blade.json', out);
  return Object.keys(out).length;
}

/** What a court's file says of the map round it (`environment`), wherever in the file that is. */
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

/** Pictures by name, as files of a folder: their files' names. */
const keepAll = (folder: string, pictures: Record<string, string>, prefix = ''): Record<string, string> =>
  Object.fromEntries(Object.entries(pictures).map(([name, uri]) => [name, keep(folder, prefix + name, uri)]));

/** The map's effects (its waterfall's steam and splashes, its birds), the beams of its towers and the hammer's blast. */
function effects(env: any, replay: Replay): string[] {
  const e = env.effects,
    had = ['effects'];
  if (!e) return [];
  const pictures = Object.fromEntries(
    Object.entries(e.pictures ?? {}).map(([k, p]: [string, any]) => [
      k,
      { file: keep('fx', k, typeof p === 'string' ? p : (p.uri ?? p.picture)), columns: p.columns, rows: p.rows },
    ]),
  );
  const fx: any = {
    unit: e.unitMeters,
    gravity: e.gravity,
    systems: e.systems,
    placed: (env.placedEffects ?? []).filter((p: any) => e.systems[p.effect]),
    pictures,
  };
  fx.film = [replay.start, replay.end, replay.kills.length, replay.carries.length];
  if (env.beam && env.beacons?.length) {
    const { pictures: seen, ...beam } = env.beam;
    keepAll('fx', seen, 'beam-');
    Object.assign(fx, { beam, beacons: env.beacons });
    had.push('beam');
  }
  write('fx', 'fx.json', fx);
  const blast = e.models?.hammerBlast;
  if (blast) {
    const own = Object.fromEntries(Object.entries(blast.pictures as Record<string, string>).map(([k, i]) => [k, e.modelPictures[i]]));
    write('blast', 'blast.json', { ...blast, pictures: keepAll('blast', own) });
    had.push('blast');
  }
  return had;
}

function water(env: any): string[] {
  const surface = env.water?.surfaces?.[0];
  if (!surface) return [];
  keepAll('water', surface.pictures);
  write('water', 'water.json', { material: surface.material, values: surface.values, curves: env.water.curves });
  return ['water'];
}

function sky(env: any): string[] {
  const stars = readGameStars(env),
    nebula = readGameNebula(env),
    fog = readGameFog(env);
  if (!stars || !nebula || !fog) return [];
  const view = starsView(env),
    { pictures, ...plain } = stars as any;
  keepAll('sky', { stars: env.stars.pictures.color, twinkle: env.stars.pictures.twinkle, nebula: env.nebula.picture });
  write('sky', 'env.json', env);
  write('sky', 'nums.json', { fog, light: starsLight(stars, view), nebula: nebulaStrength(nebula, view), stars: plain, band: nebula.band });
  return ['sky'];
}

/** The map's own, out of its court file: what it has is said, and what it has none of is left out. */
function map(env: any, replay: Replay): string[] {
  if (!env) return [];
  if (env.display) write('.', 'display.json', env.display);
  return [...effects(env, replay), ...(env.display ? ['display'] : []), ...water(env), ...sky(env)];
}

/** How long the site's moments of a medal are apart, and how many there are of one: until it is gone. */
const POSES = 60;

/**
 * The medals as they show over the picture: each earned (its frame, whose it is, which), and how the site has one on the screen from moment to moment, each as its numbers: how far
 * its line and its picture are from their places (units of a screen 2160 high), its picture's opacity and scale, its name's, and of the light along its name where it begins (0 left, 1
 * right), its width and its opacity.
 */
function medals(file: string, replay: Replay, ids: number[]): number {
  const { doc, body } = opened(file),
    { list, columns } = doc.extras.medals as MedalSheet,
    one = { tickRate: POSES, medals: [{ tick: 0, player: 0, medal: 0 }] } as unknown as Replay,
    poses: number[][] = [];
  for (let tick = 0; ; tick++) {
    const [medal] = medalsAt(one, 0, tick);
    if (!medal) break;
    const { down, drop, icon, name, shine } = medal.pose;
    poses.push([down, drop, icon.opacity, icon.scale, name.opacity, name.scale, shine.from, shine.width, shine.opacity].map(v => +v.toFixed(4)));
  }
  const earned = replay.medals.filter(m => ids.includes(m.player) && list[m.medal]).map(m => [+((m.tick - replay.start) / BY + 1).toFixed(2), ids.indexOf(m.player), m.medal]);
  write('medals', 'medals.webp', piece(doc, body, 0));
  write('medals', 'medals.json', { columns, rows: Math.ceil((Math.max(...list.map(m => m?.frame ?? 0)) + 1) / columns), list: list.map(m => m && [m.name, m.frame]), earned, poses, persecond: POSES });
  return earned.length;
}

/** The files of a match that the rest is worked out from. */
export interface Files {
  court: string;
  sounds: string;
  medals: string;
  goals: string;
  clips: Record<string, string>;
  firstPerson: Record<string, string>;
  full: Record<string, string>;
}

/** Everything beside the movement, into the folder it works in. Says what it made. */
export function prepare(files: Files, replay: Replay, ids: number[], { stood, frames, falls }: Movement): Record<string, unknown> {
  // Players go by their place among the match's (`ids`), in every file
  const k = (id: number | null): number | null => (id === null ? null : ids.indexOf(id)),
    told = marks(replay),
    hits = blasts(replay),
    env = surroundings(opened(files.court).doc),
    points = [0, 0];
  told.players = told.players.map((p: any) => ({ ...p, id: k(p.id) }));
  told.carries = told.carries.map(([p, ...rest]: number[]) => [k(p), ...rest]);
  told.kills = told.kills.map(([f, killer, victim, weapon]: any[]) => [f, k(killer), k(victim), weapon]);
  write('sound', 'marks.json', told);
  write('blast', 'list.json', hits);
  // The board on the wall: both teams' points from a whole frame on, and who has the ball
  const scores = told.scores.map(([f, team, score]: number[]) => {
    points[team] = score;
    return [Math.floor(f), ...points];
  });
  write('.', 'board.json', {
    board: env?.scoreboard?.teams ?? [],
    scores,
    carries: told.carries.map(([p, a, b]: number[]) => [p, Math.floor(a), Math.floor(b)]),
  });
  const plates = files.goals ? JSON.parse(fs.readFileSync(files.goals, 'utf8')) : [];
  const said: Record<string, unknown> = { blasts: hits.length, goals: env ? explosions(env, replay, plates) : 0, kills: told.kills.length, map: map(env, replay) };
  const { doc, body } = files.sounds ? opened(files.sounds) : { doc: null, body: Buffer.alloc(0) },
    pieces: [number, number][] | undefined = doc?.extras.sounds.recordings;
  // (an older file has all recordings in one: its match is silent)
  if (pieces) {
    const file = piece(doc, body, 0),
      list = sounds(replay, { mix: {}, ...doc.extras.sounds }, files.clips, falls, plates, ids);
    write('sound', 'list.json', list);
    // (a file may have no music)
    if (doc.bufferViews.length < 2) list.music = null;
    if (list.music) write('sound', 'music.mp3', piece(doc, body, 1));
    pieces.forEach(([from, bytes], number) => write('sound', `${number}.mp3`, file.subarray(from, from + bytes)));
    said['sounds'] = list.made.length;
    said['said'] = list.said.all.length;
    said['music'] = list.music;
  }
  if (files.medals && replay.medals.length > 0) said['medals'] = medals(files.medals, replay, ids);
  said['layers'] = arms(replay, files.firstPerson, ids, stood, frames);
  said['blades'] = blade(Object.values(files.full));
  return said;
}
