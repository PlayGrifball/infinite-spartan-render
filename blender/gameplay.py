"""The game's own third-person Spartan clips for one weapon class, as one animation-only GLB: the skeleton every Spartan
model shares (the same bone names and rest pose) and the clips, each under its game name, with no mesh. A viewer loads
it once and plays its clips on every Spartan model by bone name.

Run by Blender for its Python (it needs nothing of Blender's own):
    blender -b --python gameplay.py -- job.json output.glb
The job: {"WeaponClass": "hammer", "Crouch": false}. The clips are read from
<ISR_DATA>/anims/spartan_armor/<layer>/anim_<id>_*.ekuranim, where <id> is the hash of the clip's name. The class
"shared" is not a weapon's: what every Spartan does whatever they hold (the deaths, the lean) and how their ragdoll is made.

In the file, as in the Spartan models: the armature node scales Halo units to metres, the Spartan faces +X, +Y is up
and its left is -Z. A clip's keys are the bones' own (parent-relative) rotations and positions.
"""
import json
import math
import os
import struct
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from vecmath import IDENTITY, q_mul, q_rotate, q_unit  # noqa: E402

# The frames a second the game's clips are sampled at
FRAME_RATE = 30
# Metres per Halo unit, as the Spartan models are scaled
UNIT = 3.048
ARMATURE = "spartan_armor_Armature"
# The bone the game moves a Spartan by: a clip's travel and turning are on it
ROOT = "b_pedestal"
WEAPON_CLASSES = ("hammer", "sword", "ball")
SHARED = "shared"
# The recorded deaths. The game's names for these files are not known, only their ids and what its graph plays them for:
# how hard the blow was, the way it pushes, where it struck. With each, the frame the ragdoll takes over from it and the
# one the weapon is let go at (the graph's ragdoll_keyframe and drop_weapon_keyframe events; the first of several).
DEATHS = {
    "death:soft:front:gut": (-1291695670, 46, 9),
    "death:soft:front:head": (371890949, 22, 2),
    "death:soft:left:gut": (-1589440718, 71, 18),
    "death:soft:left:head": (1646199614, 36, 12),
    "death:soft:right:gut": (-992954899, 21, 4),
    "death:soft:right:head": (497665148, 36, 0),
    "death:soft:back:gut": (-1255762962, 54, 54),
    "death:soft:back:head": (-1984570121, 36, 19),
    "death:hard:front:gut": (-57927940, 30, 13),
    "death:hard:front:head": (733184324, 35, 3),
    "death:hard:left:gut": (-253630746, 23, 5),
    "death:hard:left:head": (1544197810, 19, 11),
    "death:hard:right:gut": (1546202639, 22, 3),
    "death:hard:right:head": (287399737, 38, 12),
    "death:hard:back:gut": (-2142325303, 30, 9),
    "death:hard:back:head": (-1857586161, 30, 1),
}
# How a Spartan leans as they speed up and brake: an overlay by the way of the acceleration
LEANS = {"lean:any": -329675042}
# The bodies, joints and limits of the Spartan's ragdoll, from the game's physics model (metres, kilograms, degrees; each
# body in its bone's own axes). It is game data: it comes with the data folder, never with this repository
RAGDOLL = "spartan_ragdoll.json"
DIRECTIONS = ("front", "frontleft", "left", "backleft", "back", "backright", "right", "frontright")
# Played over the base clips while a melee, a draw or a put-away lasts
MELEE = ("melee_lunge", "melee_lunge_unaimed", "melee_lunge_airborne", "melee_dash", "melee_strike_dash", "ready", "put_away")
OWN_MELEE = {"ball": ("melee_strike_1", "throw_ball")}
# Poses laid over the base clip by the way a Spartan aims, one a frame
AIMS = ("aim_still_up", "aim_airborne_arc_up", *(f"aim_locomote_run_{way}_up" for way in ("front", "back", "left", "right")))
AIM_BONES = ("b_aim_yaw", "b_aim_pitch")
# The bones of the lower body: a clip that moves none of them leaves the legs to the clip under it
LOWER = ("pedestal", "pelvis", "thigh", "upperleg", "knee", "calf", "foot", "toe")
# Turns a vector or a root bone's rotation from the game's axes (Z up) to the file's (Y up)
UPRIGHT = (math.sqrt(0.5), -math.sqrt(0.5), 0.0, 0.0)
# Keys are kept every so many frames, as far apart as leaves every skipped frame this close to the game's own pose
STEPS = (6, 5, 4, 3, 2)
ROTATION_TOLERANCE = math.radians(0.5)
POSITION_TOLERANCE = 0.0005  # Halo units: 1.5 mm
SAME = 1e-5
# An overlay's turn smaller than this (a component of the rotation: a tenth of a degree) is none
OVERLAY_SAME = 0.001


def murmur3(data, seed=0):
    """MurmurHash3 (32 bits) of bytes, as a signed number."""
    h = seed
    whole = len(data) - len(data) % 4
    for at in range(0, whole, 4):
        h ^= _scramble(int.from_bytes(data[at:at + 4], "little"))
        h = (_rotl(h, 13) * 5 + 0xE6546B64) & 0xFFFFFFFF
    if whole < len(data):
        h ^= _scramble(int.from_bytes(data[whole:], "little"))
    h ^= len(data)
    h = ((h ^ h >> 16) * 0x85EBCA6B) & 0xFFFFFFFF
    h = ((h ^ h >> 13) * 0xC2B2AE35) & 0xFFFFFFFF
    h ^= h >> 16
    return h - (1 << 32) if h & 0x80000000 else h


def _rotl(x, by):
    return ((x << by) | (x >> (32 - by))) & 0xFFFFFFFF


def _scramble(k):
    return (_rotl((k * 0xCC9E2D51) & 0xFFFFFFFF, 15) * 0x1B873593) & 0xFFFFFFFF


def clip_id(name):
    """The number a clip's file is named by: the hash of its game name (mode:weapon_class:action)."""
    return murmur3(name.encode())


def clip_names(weapon_class, crouch=False):
    """Every clip the file carries for a weapon class, in the file's order: (game name, layer, whether it loops)."""
    combat, low, sprint = (f"{mode}:{weapon_class}:" for mode in ("combat", "crouch", "sprint"))
    clips = [(combat + "idle", "base", True)]
    clips += _locomotion(combat)
    clips.append((sprint + "move_front_fast", "base", True))
    clips += [(combat + action, "base", False) for action in ("turn_left", "turn_right", "airborne_arc", "land_hard")]
    clips.append((low + "slide", "base", False))
    clips += [(f"{combat}dodge_{way}", "base", False) for way in ("front", "back", "left", "right")]
    clips += [(f"combat:any:{action}", "base", False) for action in ("airborne_dead", "landing_dead")]
    clips += [(combat + action, "replacement", False) for action in (*MELEE, *OWN_MELEE.get(weapon_class, ()))]
    clips.append((combat + "idle_reset", "base", False))
    clips.append((combat + "locomote_walk_inplace", "base", True))
    clips += [(f"{combat}locomote_walkslow_{way}", "base", True) for way in DIRECTIONS]
    clips += [(combat + action, "overlay", False) for action in AIMS]
    if crouch:
        clips.append((low + "idle", "base", True))
        clips += _locomotion(low)
        clips += [(low + action, "base", False) for action in ("turn_left", "turn_right")]
        clips += [(low + action, "replacement", False) for action in ("melee_lunge", "melee_strike_1")]
    return clips


def _locomotion(prefix):
    return [(f"{prefix}locomote_{gait}_{way}", "base", True) for gait in ("run", "walk") for way in DIRECTIONS]


def find_clip(data, layer, name):
    """The file of a clip in the data folder, or None. A clip whose name is not known is asked for by its id."""
    folder = Path(data) / "anims" / "spartan_armor" / layer
    return next(iter(sorted(folder.glob(f"anim_{name if isinstance(name, int) else clip_id(name)}_*.ekuranim"))), None)


class Clip:
    """A clip file: each bone's name and parent (an index, -1 for a root), the rest pose when the file stores one, and
    the frames. A pose is one (x, y, z, qw, qx, qy, qz, scale) a bone, relative to its parent, in Halo units, Z up."""

    def __init__(self, names, parents, rest, frames):
        self.names, self.parents, self.rest, self.frames = names, parents, rest, frames


def read_clip(data):
    frames, nodes, has_rest = struct.unpack_from("<IIB", data, 0)
    at = 9
    names, children, siblings = [], [], []
    for _ in range(nodes):
        (size,) = struct.unpack_from("<I", data, at)
        names.append(data[at + 4:at + 4 + size].decode())
        child, sibling = struct.unpack_from("<hh", data, at + 4 + size)
        children.append(child)
        siblings.append(sibling)
        at += size + 8
    poses = []
    for _ in range(frames + (1 if has_rest else 0)):
        values = struct.unpack_from(f"<{nodes * 8}f", data, at)
        poses.append([values[i:i + 8] for i in range(0, nodes * 8, 8)])
        at += nodes * 32
    rest = poses.pop(0) if has_rest else None
    return Clip(names, parents_of(children, siblings), rest, poses)


def parents_of(children, siblings):
    """Each node's parent, from every node's first child and next sibling."""
    parents = [-1] * len(children)
    for node, child in enumerate(children):
        seen = set()
        while 0 <= child < len(children) and child not in seen:
            seen.add(child)
            parents[child] = node
            child = siblings[child]
    return parents


def is_lower(bone):
    return any(part in bone for part in LOWER)


def repeats_last(frames, root):
    """The game's clips end on a copy of the frame before (only the root moves on)."""
    if len(frames) < 2:
        return False
    return all(a == b for i, (a, b) in enumerate(zip(frames[-1], frames[-2])) if i != root)


def only_turns(roots):
    """Whether a root bone stays upright in every frame, turning about the vertical at most."""
    return all(abs(pose[4]) < 1e-4 and abs(pose[5]) < 1e-4 for pose in roots)


def _yaw(pose):
    return 2 * math.atan2(pose[6], pose[3])


def root_motion(roots):
    """What a clip's root does from its first frame to its last: the speed (m/s) and direction (degrees to the left of
    straight ahead, None when it stays in place) it travels over the ground, and the degrees it turns to the left."""
    seconds = (len(roots) - 1) / FRAME_RATE
    forward, left = roots[-1][0] - roots[0][0], roots[-1][1] - roots[0][1]
    travelled = math.hypot(forward, left) * UNIT
    speed = round(travelled / seconds, 3) if seconds and travelled > 1e-3 else 0.0
    direction = round(math.degrees(math.atan2(left, forward)), 1) + 0.0 if speed else None
    turn = math.degrees(_yaw(roots[-1]) - _yaw(roots[0])) if only_turns(roots) else 0.0
    turn = (turn + 180.0) % 360.0 - 180.0
    return speed, direction, round(turn, 1) + 0.0 if abs(turn) > 0.5 else 0.0


def in_place(pose, turning):
    """A root's pose without its travel over the ground, and without its turning when all it does is turn."""
    return (0.0, 0.0, pose[2], *(IDENTITY if turning else pose[3:7]), pose[7])


def keyed_frames(clip, loops):
    """The frames a clip is keyed from: without the repeated last one, the root in place, and for a loop its first
    frame again at the end, so the last key meets the first."""
    root = clip.names.index(ROOT) if ROOT in clip.names else -1
    frames = clip.frames[:-1] if repeats_last(clip.frames, root) else list(clip.frames)
    if root >= 0:
        turning = only_turns([frame[root] for frame in clip.frames])
        frames = [[in_place(pose, turning) if i == root else pose for i, pose in enumerate(frame)] for frame in frames]
    return [*frames, frames[0]] if loops else frames


def moved_bones(clip):
    """The bones a clip poses: all of them, or with a rest pose in the file only those that ever leave it."""
    if clip.rest is None:
        return list(range(len(clip.names)))
    return [i for i, rest in enumerate(clip.rest) if any(frame[i] != rest for frame in clip.frames)]


def same(a, b, eps=SAME):
    return all(abs(x - y) <= eps for x, y in zip(a, b))


def same_turn(a, b, eps=SAME):
    return same(a, b, eps) or same(a, tuple(-x for x in b), eps)


def continuous(rotations):
    """The same turns, each written on the side of the one before it, so a key blends into the next the short way."""
    out = [q_unit(rotations[0])]
    for q in rotations[1:]:
        q = q_unit(q)
        out.append(tuple(-x for x in q) if sum(x * y for x, y in zip(q, out[-1])) < 0 else q)
    return out


def _between(a, b, u):
    return tuple(x + (y - x) * u for x, y in zip(a, b))


def position_error(a, b, u, actual):
    return max(abs(x - y) for x, y in zip(_between(a, b, u), actual))


def rotation_error(a, b, u, actual):
    """Radians between a turn and what blending the keys either side of it gives."""
    blended = q_unit(_between(a, b, u))
    return 2 * math.acos(min(1.0, abs(sum(x * y for x, y in zip(blended, actual)))))


def kept(count, step):
    """Which of count frames are keyed at a step: every step-th, and always the last."""
    return sorted({*range(0, count, step), count - 1})


def _fits(values, keys, error, tolerance):
    for a, b in zip(keys, keys[1:]):
        for frame in range(a + 1, b):
            if error(values[a], values[b], (frame - a) / (b - a), values[frame]) > tolerance:
                return False
    return True


def step_for(positions, rotations, count):
    """The widest spacing of keys that leaves every skipped frame of every track within the tolerances."""
    for step in STEPS:
        keys = kept(count, step)
        if all(_fits(v, keys, position_error, POSITION_TOLERANCE) for v in positions) \
                and all(_fits(v, keys, rotation_error, ROTATION_TOLERANCE) for v in rotations):
            return step
    return 1


def posed(clip, frames, rests):
    """Each bone's positions and rotations over the frames, by bone, for the tracks a clip has."""
    replaces = clip.rest is not None
    positions, rotations = {}, {}
    for i in moved_bones(clip):
        bone = clip.names[i]
        if bone not in rests:
            continue
        at = [frame[i][0:3] for frame in frames]
        turned = continuous([frame[i][3:7] for frame in frames])
        if replaces or not all(same(p, rests[bone][0:3]) for p in at):
            positions[bone] = at
        if replaces or not all(same_turn(q, q_unit(rests[bone][3:7])) for q in turned):
            rotations[bone] = turned
    return positions, rotations


class Animation:
    """A clip ready for the file: the frame of each key, and each track's values (one for a track that never changes)
    by (bone, "translation" or "rotation"), in the game's axes."""

    def __init__(self, name, frames, tracks, extras):
        self.name, self.frames, self.tracks, self.extras = name, frames, tracks, extras


def animation(name, layer, loops, clip, skeleton):
    """A clip as the file carries it. A replacement has both tracks of every bone it poses and none of the others, so
    what it leaves alone is plain to see: those bones go on playing the base clip. A base clip poses every bone, and
    leaves out the tracks that never leave the skeleton's rest pose, which a bone without a track keeps."""
    frames = keyed_frames(clip, loops)
    positions, rotations = posed(clip, frames, dict(zip(skeleton.names, skeleton.rest)))
    step = step_for(list(positions.values()), list(rotations.values()), len(frames))
    keys = kept(len(frames), step)
    tracks = {}
    for path, values in (("translation", positions), ("rotation", rotations)):
        for bone, track in values.items():
            constant = all(same(v, track[0], 1e-6) for v in track)
            tracks[bone, path] = [track[0]] if constant else [track[k] for k in keys]
    speed, direction, turn = root_motion([frame[clip.names.index(ROOT)] for frame in clip.frames]) if ROOT in clip.names else (0.0, None, 0.0)
    extras = {
        "layer": layer,
        "loop": loops,
        "upperBodyOnly": layer == "replacement" and not any(is_lower(bone) for bone, _ in tracks),
        "duration": round((len(frames) - 1) / FRAME_RATE, 4),
        "speed": speed,
    }
    if direction is not None:
        extras["direction"] = direction
    if turn:
        extras["turn"] = turn
    return Animation(name, keys, tracks, extras)


def _aim(clip, frame):
    """The way the pose of a frame aims: degrees to the left, and up."""
    yaw, pitch = (q_unit(frame[clip.names.index(bone)][3:7]) for bone in AIM_BONES)
    angles = (2 * math.atan2(yaw[3], yaw[0]), -2 * math.atan2(pitch[2], pitch[0]))
    return [round((math.degrees(a) + 180.0) % 360.0 - 180.0, 1) + 0.0 for a in angles]


def overlay(name, clip):
    """An overlay as the file carries it: one key a frame, each a turn of a bone (and a move, where it moves) to put after
    the bone's own of the clip under it: `rotation * key`. Its frames are poses to choose among, not a movement: `aims`
    says which way each aims."""
    rotations, positions = {}, {}
    for i in moved_bones(clip):
        bone, rest = clip.names[i], clip.rest[i]
        if bone in AIM_BONES or bone == ROOT:
            continue
        w, x, y, z = q_unit(rest[3:7])
        turned = continuous([q_mul((w, -x, -y, -z), q_unit(frame[i][3:7])) for frame in clip.frames])
        if turned[0][0] < 0:
            turned = [tuple(-v for v in q) for q in turned]
        moved = [tuple(a - b for a, b in zip(frame[i][0:3], rest[0:3])) for frame in clip.frames]
        if not all(same_turn(q, IDENTITY, OVERLAY_SAME) for q in turned):
            rotations[bone, "rotation"] = turned
        if not all(same(p, (0.0, 0.0, 0.0), POSITION_TOLERANCE) for p in moved):
            positions[bone, "translation"] = moved
    extras = {"layer": "overlay", "loop": False, "duration": round((len(clip.frames) - 1) / FRAME_RATE, 4), "speed": 0.0}
    if all(bone in clip.names for bone in AIM_BONES):
        extras["aims"] = [_aim(clip, frame) for frame in clip.frames]
    return Animation(name, list(range(len(clip.frames))), {**positions, **rotations}, extras)


def death(name, clip, ragdoll, drops, skeleton):
    """A recorded death up to the frame the ragdoll takes over at: nothing after it is ever seen. Its travel over the ground
    stays on the root (the body goes where the death takes it), and its extras have the seconds of both frames."""
    frames = clip.frames[:ragdoll + 1]
    positions, rotations = posed(clip, frames, dict(zip(skeleton.names, skeleton.rest)))
    keys = kept(len(frames), step_for(list(positions.values()), list(rotations.values()), len(frames)))
    tracks = {}
    for path, values in (("translation", positions), ("rotation", rotations)):
        for bone, track in values.items():
            tracks[bone, path] = [track[0]] if all(same(v, track[0], 1e-6) for v in track) else [track[k] for k in keys]
    extras = {
        "layer": "base", "loop": False, "upperBodyOnly": False, "duration": round((len(frames) - 1) / FRAME_RATE, 4), "speed": 0.0,
        "travels": True, "ragdoll": round(ragdoll / FRAME_RATE, 4), "drops": round(drops / FRAME_RATE, 4),
    }
    return Animation(name, keys, tracks, extras)


def upright(pose):
    """A root bone's pose in the file's axes (Y up)."""
    return (*q_rotate(UPRIGHT, pose[0:3]), *q_mul(UPRIGHT, pose[3:7]), pose[7])


class Buffers:
    """The file's binary part: key times and positions as floats, rotations as normalised 16-bit numbers, each kind in
    a view of its own. The same values are stored once, however many tracks have them."""

    KINDS = {"times": ("<%df", 5126, "SCALAR", 1), "translation": ("<%df", 5126, "VEC3", 3), "rotation": ("<%dh", 5122, "VEC4", 4)}

    def __init__(self):
        self.data = {kind: bytearray() for kind in self.KINDS}
        self.accessors = []
        self._stored = {}

    def add(self, kind, rows):
        pack, component, shape, width = self.KINDS[kind]
        flat = [x for row in rows for x in row]
        if kind == "rotation":
            flat = [max(-32767, min(32767, round(x * 32767))) for x in flat]
        packed = struct.pack(pack % len(flat), *flat)
        if (kind, packed) not in self._stored:
            accessor = {"bufferView": list(self.KINDS).index(kind), "byteOffset": len(self.data[kind]), "componentType": component,
                        "count": len(flat) // width, "type": shape}
            if kind == "rotation":
                accessor["normalized"] = True
            if kind == "times":
                accessor["min"], accessor["max"] = [min(flat)], [max(flat)]
            self.data[kind] += packed
            self._stored[kind, packed] = len(self.accessors)
            self.accessors.append(accessor)
        return self._stored[kind, packed]

    def views(self):
        """The views, one after the other, each starting on a multiple of four bytes, and the bytes they are views of."""
        views, binary = [], bytearray()
        for data in self.data.values():
            views.append({"buffer": 0, "byteOffset": len(binary), "byteLength": len(data)})
            binary += data + b"\0" * (-len(data) % 4)
        return views, bytes(binary)


def _xyzw(q):
    return (q[1], q[2], q[3], q[0])


def _rounded(values):
    return [round(x, 7) + 0.0 for x in values]


def skeleton_nodes(skeleton, armature=ARMATURE):
    """The armature and its bones as nodes at the rest pose: the armature first, each bone at its index plus one."""
    nodes = [{"name": armature, "scale": [UNIT] * 3, "children": [i + 1 for i, p in enumerate(skeleton.parents) if p < 0]}]
    for i, (name, parent, pose) in enumerate(zip(skeleton.names, skeleton.parents, skeleton.rest)):
        pose = upright(pose) if parent < 0 else pose
        node = {"name": name, "translation": _rounded(pose[0:3]), "rotation": _rounded(_xyzw(q_unit(pose[3:7])))}
        children = [j + 1 for j, p in enumerate(skeleton.parents) if p == i]
        if children:
            node["children"] = children
        nodes.append(node)
    return nodes


def animation_json(found, skeleton, buffers):
    channels, samplers = [], []
    times = {}
    for (bone, path), values in found.tracks.items():
        index = skeleton.names.index(bone)
        frames = found.frames if len(values) > 1 else [0]
        if skeleton.parents[index] < 0:
            values = [q_rotate(UPRIGHT, v) if path == "translation" else q_mul(UPRIGHT, v) for v in values]
        if path == "rotation":
            values = [_xyzw(v) for v in values]
        if len(frames) not in times:
            times[len(frames)] = buffers.add("times", [(frame / FRAME_RATE,) for frame in frames])
        samplers.append({"input": times[len(frames)], "output": buffers.add(path, values)})
        channels.append({"sampler": len(samplers) - 1, "target": {"node": index + 1, "path": path}})
    return {"name": found.name, "channels": channels, "samplers": samplers, "extras": found.extras}


def glb(doc, binary):
    body = json.dumps(doc, separators=(",", ":")).encode()
    body += b" " * (-len(body) % 4)
    chunks = struct.pack("<I4s", len(body), b"JSON") + body + struct.pack("<I4s", len(binary), b"BIN\0") + binary
    return struct.pack("<4sII", b"glTF", 2, 12 + len(chunks)) + chunks


class NoClips(Exception):
    """The data folder cannot give the file: it lacks the weapon class's clips."""


def build(data, weapon_class, crouch=False, read=lambda path: Path(path).read_bytes()):
    """The file for a weapon class, and the names of the clips the data folder lacks (they are left out)."""
    clips, missing = [], []
    for name, layer, loops in clip_names(weapon_class, crouch):
        path = find_clip(data, layer, name)
        if path is None:
            missing.append(name)
        else:
            clips.append((name, layer, loops, read_clip(read(path))))
    skeleton = next((clip for *_, clip in clips if clip.rest is not None), None)
    if skeleton is None:
        raise NoClips(f"The data folder has no {weapon_class} clips with a rest pose under anims/spartan_armor")
    animations = [overlay(name, clip) if layer == "overlay" else animation(name, layer, loops, clip, skeleton) for name, layer, loops, clip in clips]
    extras = {
        "weaponClass": weapon_class,
        "crouch": crouch,
        "frameRate": FRAME_RATE,
        "lowerBodyBones": [name for name in skeleton.names if is_lower(name)],
        "missing": missing,
    }
    return document(skeleton, animations, extras), missing


def build_shared(data, read=lambda path: Path(path).read_bytes()):
    """The file of what no weapon changes: the recorded deaths, the lean, and the ragdoll in the scene's extras."""
    found, missing = {}, []
    wanted = [(name, "overlay", number) for name, number in LEANS.items()] + [(name, "base", number) for name, (number, *_) in DEATHS.items()]
    for name, layer, number in wanted:
        path = find_clip(data, layer, number)
        if path is None:
            missing.append(name)
        else:
            found[name] = read_clip(read(path))
    skeleton = next((clip for clip in found.values() if clip.rest is not None), None)
    if skeleton is None:
        raise NoClips("The data folder has no shared clips with a rest pose under anims/spartan_armor")
    animations = [overlay(name, clip) if name in LEANS else death(name, clip, *DEATHS[name][1:], skeleton) for name, clip in found.items()]
    extras = {
        "weaponClass": SHARED,
        "frameRate": FRAME_RATE,
        "missing": missing,
    }
    ragdoll = Path(data) / RAGDOLL
    if ragdoll.is_file():
        extras["ragdoll"] = json.loads(ragdoll.read_text())
    else:
        missing.append("ragdoll")
    return document(skeleton, animations, extras), missing


def document(skeleton, animations, extras, armature=ARMATURE):
    """The GLB of a skeleton (at rest, under the armature) and its clips (Animation), the scene's extras saying what it is."""
    buffers = Buffers()
    clips = [animation_json(found, skeleton, buffers) for found in animations]
    views, binary = buffers.views()
    doc = {
        "asset": {"version": "2.0", "generator": "infinite-spartan-render gameplay.py"},
        "scene": 0,
        "scenes": [{"name": "Scene", "nodes": [0], "extras": extras}],
        "nodes": skeleton_nodes(skeleton, armature),
        "animations": clips,
        "accessors": buffers.accessors,
        "bufferViews": views,
        "buffers": [{"byteLength": len(binary)}],
    }
    return glb(doc, binary)


def main(argv, data=None):
    started = time.monotonic()
    # NOSONAR below: both paths are the service's own, the job file it wrote and the output path it chose
    job_path, out = argv[argv.index("--") + 1:][:2]
    job = json.loads(Path(job_path).read_text())  # NOSONAR
    weapon_class = job.get("WeaponClass")
    first_person = bool(job.get("FirstPerson"))
    if weapon_class not in WEAPON_CLASSES and (first_person or weapon_class != SHARED):
        sys.exit(f"No such weapon class: {weapon_class}")
    data = data or os.environ.get("ISR_DATA", "/data")
    # The first-person clips (firstperson.py, beside this script). It imports this file as the module gameplay, which
    # is not this run's __main__: its NoClips is another class.
    import firstperson
    try:
        if weapon_class == SHARED:
            built, missing = build_shared(data)
        elif first_person:
            built, missing = firstperson.build(data, weapon_class)
        else:
            built, missing = build(data, weapon_class, bool(job.get("Crouch")))
    except (NoClips, firstperson.gameplay.NoClips) as e:
        sys.exit(str(e))
    part = Path(f"{out}.{os.getpid()}.part")
    part.write_bytes(built)  # NOSONAR
    os.replace(part, out)  # NOSONAR
    print("ISR_MISSING_CLIPS", json.dumps(missing), flush=True)
    print(f"ISR_PHASE export {time.monotonic() - started:.2f}", flush=True)


if __name__ == "__main__":
    main(sys.argv)
