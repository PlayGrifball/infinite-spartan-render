"""The game's own first-person clips for one weapon class (GET /first-person-animations/{weaponClass}), as one
animation-only GLB: the skeleton of the first-person arms (the game's spartan_fp model: the same bone names, rest pose
and scale as a Spartan set's `fp-arms` model), the weapon's root node under the right hand, and one clip a game action,
named by the action (`idle`, `melee_strike_1`), with no mesh. A viewer loads it once and plays its clips on any
player's arms by bone name.

Made by gameplay.py when its job says {"WeaponClass": ..., "FirstPerson": true}. The clips are read from
<ISR_DATA>/anims/spartan_fp/<layer>/anim_<id>_<graph>.ekuranim: <id> is the hash of `first_person:<action>` (the
action alone: the weapon is in the graph), <graph> the weapon's first-person animation graph (GRAPHS).

The clips pose the arms' 80 bones and the weapon's chain: its root (b_c_root) under the right hand, which they move, and
the weapon's own bones under it, which they never move (each stays where its parent is). The weapon's own bones are
the weapon model's business (a hammer's head does not move in the hands), so only the root is in the file: the arms
model hangs each weapon from it, at the weapon model's own origin.
"""
from pathlib import Path

import gameplay
from vecmath import q_unit

ARMATURE = "spartan_fp_Armature"
# Each weapon class's first-person animation graph (a tag: objects\characters\storm_fp\weapons\...\storm_fp_<weapon>).
# The ball's is the graph the generic ball's weapon tag names (weap 1379616328, class `ball`, render model 359243980: the ball a Grifball
# map places). The oddball's (storm_fp_skull, -2077786621) holds a skull: a ball played on it hangs at the wrist.
GRAPHS = {"hammer": -1925568172, "sword": -308155202, "ball": 943299552}
# The node the weapon hangs from; the clip files name it by the hash of its name only
WEAPON_ROOT = "b_c_root"
WEAPON_ROOT_HASH = str(gameplay.murmur3(WEAPON_ROOT.encode()))
# The node the game's camera follows: the view is from it, looking along its +X with its +Z up
CAMERA = "b_camera_control"
# The clip of every bone at its rest pose, one key each: what an overlay is added to (three.js:
# AnimationUtils.makeClipAdditive(overlay, 0, rest))
REST = "rest"
# Ours, not the game's: the pose `ready` ends on, held (one key a bone). Every action starts and ends at it (the strikes,
# the evades, the clamber, the slide; `ready` draws into it), while the game's `idle` of the hammer and the ball is a
# fidget at a raised pose: a viewer plays `hold` while a player stands and crossfades into each action.
HOLD = "hold"
HOLD_FROM = "ready"
# What Grifball needs, in the file's order: (action, layer, whether it loops). A base clip is a whole pose; an overlay
# is added over one (its keys are differences from the rest pose). Left out: throw_grenade (no grenades in Grifball),
# look (the aim, which the viewer gives by turning the camera), weapon_empty, and the graphs' unnamed clips.
ACTIONS = (
    ("idle", "base", True),
    ("moving", "overlay", True),
    ("crouch", "overlay", True),
    ("sprint_enter", "base", False),
    ("sprint_loop", "base", True),
    ("sprint_exit", "base", False),
    ("slide_enter", "base", False),
    ("slide_loop", "base", True),
    ("slide_exit", "base", False),
    ("evade_front", "base", False),
    ("evade_back", "base", False),
    ("evade_left", "base", False),
    ("evade_right", "base", False),
    ("clamber", "base", False),
    ("land_soft", "overlay", False),
    ("land_hard", "overlay", False),
    ("melee_strike_1", "base", False),
    ("melee_strike_2", "base", False),
    ("melee_lunge", "base", False),
    ("melee_lunge_airborne", "base", False),
    ("melee_lunge_unaimed", "base", False),
    ("melee_lunge_unaimed_airborne", "base", False),
    ("melee_dash", "base", False),
    ("melee_dash_airborne", "base", False),
    ("melee_clang", "base", False),
    ("ready", "base", False),
    ("ready_initial", "base", False),
    ("put_away", "base", False),
    ("throw_weapon", "base", False),
)


def clip_id(action):
    """The number a first-person clip's file is named by: the hash of `first_person:<action>`."""
    return gameplay.murmur3(f"first_person:{action}".encode())


def find_clip(data, layer, action, graph):
    """The file of a weapon's clip in the data folder, or None."""
    path = Path(data) / "anims" / "spartan_fp" / layer / f"anim_{clip_id(action)}_{graph}.ekuranim"
    return path if path.exists() else None


def trimmed(clip):
    """The clip with the weapon's root under its name and without the weapon's own bones (every node under the root)."""
    names = [WEAPON_ROOT if name == WEAPON_ROOT_HASH else name for name in clip.names]
    root = names.index(WEAPON_ROOT) if WEAPON_ROOT in names else -1

    def under_root(node):
        parent = clip.parents[node]
        while parent >= 0:
            if parent == root:
                return True
            parent = clip.parents[parent]
        return False

    kept = [node for node in range(len(names)) if not under_root(node)]
    at = {old: new for new, old in enumerate(kept)}

    def pick(pose):
        return [pose[node] for node in kept]

    return gameplay.Clip([names[node] for node in kept], [at.get(clip.parents[node], -1) for node in kept],
                         pick(clip.rest) if clip.rest is not None else None, [pick(frame) for frame in clip.frames])


def animation(name, layer, loops, clip, skeleton):
    """A clip as the file carries it (gameplay.animation: an overlay has tracks only for the bones it moves), saying
    its layer, whether it loops and how long it lasts."""
    found = gameplay.animation(name, layer, loops, clip, skeleton)
    found.extras = {"layer": layer, "loop": loops, "duration": found.extras["duration"]}
    return found


def rest_animation(skeleton):
    """Every bone at its rest pose, one key a track."""
    tracks = {}
    for bone, pose in zip(skeleton.names, skeleton.rest):
        tracks[bone, "translation"] = [pose[0:3]]
        tracks[bone, "rotation"] = [q_unit(pose[3:7])]
    return gameplay.Animation(REST, [0], tracks, {"layer": REST, "loop": False, "duration": 0.0})


def hold_animation(ready, skeleton):
    """The last pose of `ready`, held: one key a track."""
    clip = gameplay.Clip(ready.names, ready.parents, None, [ready.frames[-1]])
    found = gameplay.animation(HOLD, "base", False, clip, skeleton)
    found.extras = {"layer": "base", "loop": True, "duration": 0.0, "from": HOLD_FROM}
    return found


def build(data, weapon_class, read=lambda path: Path(path).read_bytes()):
    """The first-person file for a weapon class, and the actions the data folder lacks (they are left out)."""
    graph = GRAPHS[weapon_class]
    clips, missing = [], []
    for action, layer, loops in ACTIONS:
        path = find_clip(data, layer, action, graph)
        if path is None:
            missing.append(action)
        else:
            clips.append((action, layer, loops, trimmed(gameplay.read_clip(read(path)))))
    skeleton = next((clip for *_, clip in clips if clip.rest is not None), None)
    if skeleton is None:
        raise gameplay.NoClips(f"The data folder has no first-person {weapon_class} clips with a rest pose under anims/spartan_fp")
    animations = [rest_animation(skeleton), *(animation(action, layer, loops, clip, skeleton) for action, layer, loops, clip in clips)]
    ready = next((clip for action, *_, clip in clips if action == HOLD_FROM), None)
    if ready is not None:
        # Right after the idle (the first clip, when the data has it)
        animations.insert(2 if clips and clips[0][0] == ACTIONS[0][0] else 1, hold_animation(ready, skeleton))
    extras = {"weaponClass": weapon_class, "firstPerson": True, "graph": graph, "frameRate": gameplay.FRAME_RATE, "camera": CAMERA,
              "weaponRoot": WEAPON_ROOT, "missing": missing}
    return gameplay.document(skeleton, animations, extras, ARMATURE), missing
