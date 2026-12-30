// movement.ts : where everyone and the ball are in every frame of a replay, read off the scene that shows it.
import * as THREE from 'three';

/** Every second tick of the film's 60: a frame at 30 a second. */
export const BY = 2;
/** How far apart the frames are that are looked at first, to learn which bones move and how the weapons are held. */
const LOOK = 62;
/** Ticks after the start in which how a weapon lies in the hand is learned. */
const LEARN = 7200;
const THRUSTER = 'thruster';

/** A player in the scene: their bones in the order all players' are in, and the weapons they hold or wear. */
interface Seat {
  id: number;
  group: THREE.Object3D;
  bones: THREE.Object3D[];
  weapons: THREE.Object3D[];
}

const shown = (o: THREE.Object3D): boolean => {
  for (let n: THREE.Object3D | null = o; n; n = n.parent) if (!n.visible) return false;
  return true;
};
const round = (v: number, places: number): number => +v.toFixed(places);

function seatOf(scene: THREE.Scene, id: number): Seat {
  const group = scene.getObjectByName('player-' + id),
    bones = new Map<string, THREE.Object3D>(),
    weapons: THREE.Object3D[] = [];
  if (!group) throw new Error(`player ${id} is not in the scene`);
  group.traverse(o => {
    if ((o as THREE.Bone).isBone && o.name.startsWith('b_') && !bones.has(o.name)) bones.set(o.name, o);
    if (typeof o.userData?.['weapon'] === 'string') weapons.push(o);
  });
  return { id, group, bones: [...bones.values()], weapons };
}

/** The players' bones all in the first's order. */
function seatsOf(scene: THREE.Scene, ids: number[]): Seat[] {
  const seats = ids.map(id => seatOf(scene, id)),
    names = seats[0].bones.map(b => b.name);
  for (const seat of seats) {
    const by = new Map(seat.bones.map(b => [b.name, b]));
    seat.bones = names.map(name => {
      const bone = by.get(name);
      if (!bone) throw new Error(`player ${seat.id} has no ${name}`);
      return bone;
    });
  }
  return seats;
}

/** How a weapon lies in its player's hand. */
function inTheHand(seat: Seat, weapon: THREE.Object3D): number[] {
  const hand = seat.bones.find(b => b.name === 'b_r_grip')!;
  hand.updateWorldMatrix(true, false);
  weapon.updateWorldMatrix(true, false);
  return new THREE.Matrix4().copy(hand.matrixWorld).invert().multiply(weapon.matrixWorld).elements;
}

export interface Movement {
  players: number[];
  frames: number;
  /** Where the scene has each player's feet: three numbers a player a frame. */
  stood: Float32Array;
  /** When the body of someone who died comes down, and whose it is: [tick, player]. */
  falls: [number, number][];
  /** Whether anyone wears a Thruster. */
  thruster: boolean;
  /** The file pack.py reads: its head (JSON, after its length), then the moving bones' places, the ball, and every bone's turn. */
  file: Buffer;
}

export class Recorder {
  private readonly seats: Seat[];
  private readonly names: string[];
  private readonly parents: number[];
  private readonly p = new THREE.Vector3();
  private readonly q = new THREE.Quaternion();
  private readonly s = new THREE.Vector3();
  private moving: number[] = [];
  private held: Record<string, number[]> = {};

  constructor(
    private readonly scene: THREE.Scene,
    ids: number[],
    private readonly show: (tick: number) => void,
    private readonly start: number,
    private readonly end: number,
    /** Where the body of a player who died has come down; null while it falls, and for the living. */
    private readonly down: (player: number) => unknown,
  ) {
    this.seats = seatsOf(scene, ids);
    this.names = this.seats[0].bones.map(b => b.name);
    this.parents = this.seats[0].bones.map(b => this.names.indexOf(b.parent?.name ?? ''));
  }

  /** Which bones change place from their parent, and how each weapon lies in the hand (mostly: a death throws it). */
  private learn(): void {
    const first = this.seats.map(seat => seat.bones.map(b => b.position.clone())),
      most = this.names.map(() => 0),
      ways: Record<string, Map<string, number>> = {};
    for (let tick = this.start; tick < this.end; tick += LOOK) {
      this.show(tick);
      this.seats.forEach((seat, k) => {
        seat.bones.forEach((b, i) => (most[i] = Math.max(most[i], ...b.position.clone().sub(first[k][i]).toArray().map(Math.abs))));
        if (tick >= this.start + LEARN || !seat.group.visible) return;
        for (const weapon of seat.weapons.filter(w => !w.userData['stowed'])) {
          const way = JSON.stringify([...inTheHand(seat, weapon)].map(v => round(v, 3))),
            seen = (ways[weapon.userData['weapon']] ??= new Map<string, number>());
          seen.set(way, (seen.get(way) ?? 0) + 1);
        }
      });
    }
    this.held = Object.fromEntries(Object.entries(ways).map(([name, seen]) => [name, JSON.parse([...seen].sort((a, b) => b[1] - a[1])[0][0])]));
    this.moving = this.names.map((_, i) => i).filter(i => this.parents[i] < 0 || most[i] > 2e-4);
  }

  private place(o: THREE.Object3D): number[] {
    o.updateWorldMatrix(true, false);
    o.matrixWorld.decompose(this.p, this.q, this.s);
    return [...this.p.toArray(), ...this.q.toArray()];
  }

  /** What a player holds or wears: its name; "~" and its name on the back; or its name and its own place, once it is let go of. */
  private weapon(seat: Seat, on: boolean, o: THREE.Object3D): unknown {
    if (o.userData['stowed']) return '~' + o.userData['stowed'];
    const name: string = o.userData['weapon'],
      own = inTheHand(seat, o),
      hand = this.held[name];
    if (!on || !hand || Math.hypot(own[12] - hand[12], own[13] - hand[13], own[14] - hand[14]) < 0.02) return name;
    return [name, ...this.place(o).map(v => round(v, 4))];
  }

  record(say: (frame: number) => void): Movement {
    this.learn();
    const { seats, names, moving } = this,
      N = names.length,
      M = moving.length,
      P = seats.length,
      frames = Math.floor((this.end - this.start) / BY) + 1,
      still = seats.map(seat => seat.bones.map((b, i) => (moving.includes(i) ? null : b.position.toArray().map(v => round(v, 6)))));
    const turns = new Int16Array(frames * P * N * 4),
      places = new Float32Array(frames * P * M * 3),
      ball = new Float32Array(frames * 7),
      stood = new Float32Array(frames * P * 3),
      rows: unknown[] = [];
    const falls: [number, number][] = [],
      lay = new Map<number, boolean>();
    let thruster = false;
    for (let f = 0; f < frames; f++) {
      this.show(this.start + f * BY);
      const row = seats.map((seat, k) => {
        const lies = this.down(seat.id) !== null;
        if (lies && lay.get(seat.id) === false) falls.push([this.start + f * BY, seat.id]);
        lay.set(seat.id, lies);
        const on = shown(seat.group),
          at = f * P + k,
          seen = seat.weapons.filter(shown);
        thruster ||= on && seen.some(w => w.userData['stowed'] === THRUSTER);
        stood.set(seat.group.position.toArray(), at * 3);
        if (on)
          seat.bones.forEach((b, i) => {
            const own = this.parents[i] < 0 ? this.place(b) : [...b.position.toArray(), ...b.quaternion.toArray()],
              m = moving.indexOf(i);
            turns.set(
              own.slice(3).map(v => Math.round(v * 32767)),
              (at * N + i) * 4,
            );
            if (m >= 0) places.set(own.slice(0, 3), (at * M + m) * 3);
          });
        return [+on, seen.filter(w => w.userData['stowed'] !== THRUSTER).map(w => this.weapon(seat, on, w))];
      });
      const o = this.scene.getObjectByName('ball'),
        there = !!o && shown(o);
      // (what turns as it flies and rolls is the ball itself: what is drawn round it lies level)
      if (there) ball.set([...this.place(o).slice(0, 3), ...this.place(this.scene.getObjectByName('ball-pivot') ?? o).slice(3)], f * 7);
      rows.push([+there, row]);
      if (f % 3000 === 0) say(f);
    }
    const bytes = places.byteLength + ball.byteLength + turns.byteLength,
      head = {
        from: this.start,
        by: BY,
        count: frames,
        players: seats.map(s => s.id),
        names,
        parents: this.parents,
        moving,
        still,
        held: this.held,
        bytes,
        frames: rows,
      };
    const text = Buffer.from(JSON.stringify(head)),
      size = Buffer.alloc(4);
    size.writeUInt32LE(text.length);
    // (the numbers begin at a multiple of four)
    const file = Buffer.concat([size, text, Buffer.alloc((4 - (text.length % 4)) % 4), ...[places, ball, turns].map(a => Buffer.from(a.buffer))]);
    return { players: head.players, frames, stood, falls, thruster, file };
  }
}
