"""The files of GET /spartan-animations/{weaponClass}: the third-person clips of gameplay.py and what a replay needs beside
them. For a weapon class: how a Spartan settles after a stop, the slow paces, and the poses for the way they aim. As the
class "shared", what no weapon changes: the recorded deaths, the lean, and how their ragdoll is made.

Run by Blender for its Python, as gameplay.py is and with the same job. A script of its own because gameplay.py is part of
what makes a Spartan's model (rig.py and others use it): a change there makes every Spartan again.
"""
import json
import math
import os
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import firstperson  # noqa: E402
import gameplay  # noqa: E402
from gameplay import (  # noqa: E402
    DIRECTIONS, FRAME_RATE, POSITION_TOLERANCE, ROOT, WEAPON_CLASSES, Animation, NoClips, continuous, document, kept, moved_bones,
    posed, read_clip, same, same_turn, step_for,
)
from vecmath import IDENTITY, q_mul, q_unit  # noqa: E402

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
# Poses laid over the base clip by the way a Spartan aims, one a frame
AIMS = ("aim_still_up", "aim_airborne_arc_up", *(f"aim_locomote_run_{way}_up" for way in ("front", "back", "left", "right")))
AIM_BONES = ("b_aim_yaw", "b_aim_pitch")
# An overlay's turn smaller than this (a component of the rotation: a tenth of a degree) is none
OVERLAY_SAME = 0.001


def clip_names(weapon_class, crouch=False):
    """Every clip the file carries for a weapon class: gameplay.py's, then what is added to them, each (game name, layer, whether it loops)."""
    combat = f"combat:{weapon_class}:"
    clips = gameplay.clip_names(weapon_class, crouch)
    clips.append((combat + "idle_reset", "base", False))
    clips.append((combat + "locomote_walk_inplace", "base", True))
    clips += [(f"{combat}locomote_walkslow_{way}", "base", True) for way in DIRECTIONS]
    clips += [(combat + action, "overlay", False) for action in AIMS]
    return clips


def find_numbered(data, layer, number):
    """The file of a clip whose id alone is known, or None."""
    folder = Path(data) / "anims" / "spartan_armor" / layer
    return next(iter(sorted(folder.glob(f"anim_{number}_*.ekuranim"))), None)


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


def build(data, weapon_class, crouch=False, read=lambda path: Path(path).read_bytes()):
    """The file for a weapon class, and the names of the clips the data folder lacks (they are left out)."""
    clips, missing = [], []
    for name, layer, loops in clip_names(weapon_class, crouch):
        path = gameplay.find_clip(data, layer, name)
        if path is None:
            missing.append(name)
        else:
            clips.append((name, layer, loops, read_clip(read(path))))
    skeleton = next((clip for _, layer, _, clip in clips if layer == "replacement" and clip.rest is not None), None)
    if skeleton is None:
        raise NoClips(f"The data folder has no {weapon_class} clips with a rest pose under anims/spartan_armor")
    animations = [overlay(name, clip) if layer == "overlay" else gameplay.animation(name, layer, loops, clip, skeleton) for name, layer, loops, clip in clips]
    extras = {
        "weaponClass": weapon_class,
        "crouch": crouch,
        "frameRate": FRAME_RATE,
        "lowerBodyBones": [name for name in skeleton.names if gameplay.is_lower(name)],
        "missing": missing,
    }
    return document(skeleton, animations, extras), missing


def build_shared(data, read=lambda path: Path(path).read_bytes()):
    """The file of what no weapon changes: the recorded deaths, the lean, and the ragdoll in the scene's extras."""
    found, missing = {}, []
    wanted = [(name, "overlay", number) for name, number in LEANS.items()] + [(name, "base", number) for name, (number, *_) in DEATHS.items()]
    for name, layer, number in wanted:
        path = find_numbered(data, layer, number)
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


def main(argv, data=None):
    started = time.monotonic()
    # NOSONAR below: both paths are the service's own, the job file it wrote and the output path it chose
    job_path, out = argv[argv.index("--") + 1:][:2]
    job = json.loads(Path(job_path).read_text())  # NOSONAR
    weapon_class, first_person = job.get("WeaponClass"), bool(job.get("FirstPerson"))
    if weapon_class not in WEAPON_CLASSES and (first_person or weapon_class != SHARED):
        sys.exit(f"No such weapon class: {weapon_class}")
    data = data or os.environ.get("ISR_DATA", "/data")
    try:
        if weapon_class == SHARED:
            built, missing = build_shared(data)
        elif first_person:
            built, missing = firstperson.build(data, weapon_class)
        else:
            built, missing = build(data, weapon_class, bool(job.get("Crouch")))
    except NoClips as e:
        sys.exit(str(e))
    part = Path(f"{out}.{os.getpid()}.part")
    part.write_bytes(built)  # NOSONAR
    os.replace(part, out)  # NOSONAR
    print("ISR_MISSING_CLIPS", json.dumps(missing), flush=True)
    print(f"ISR_PHASE export {time.monotonic() - started:.2f}", flush=True)


if __name__ == "__main__":
    main(sys.argv)
