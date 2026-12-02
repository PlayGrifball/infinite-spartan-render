"""More clips of our own for the model, beside the floss: each is a short table of key poses, eased from one to the next.

A pose says where the hips, chest and head are and where each hand is, from the middle of the shoulders (metres: forward,
to the Spartan's left, up; the Spartan faces +X). The arms bend at the elbow to reach, the feet stay planted, and what a
pose leaves out is as in REST: standing, arms hanging. A clip's last key is its first, so it loops.
"""
import math

from floss import FINGERS, aim, bend_for, head, is_upper, make_fists, plant_feet, reach_leg, untwist_shoulder
from vecmath import add, cross, dot, length, q_axis_angle, q_between, q_conj, q_mul, q_part, q_rotate, scale, sub, unit

# The neutral stance's fingers are curled nearly into fists, so the fingers are not taken from it: they start from the
# rig's rest pose, an open hand, and are curled by each pose's amount.
RELAXED = 0.3


def is_held(name):
    """The bones whose neutral-stance pose a clip starts from: the arms and hands, but not the fingers."""
    return is_upper(name) and not any(finger in name for finger in FINGERS)


REST = {
    "hips": (0.0, 0.015),  # metres: to the left, down (a little, so the knees are never locked)
    "seat": (0.0,),  # metres the hips go back, as in a crouch
    "tilt": (0.0,),  # degrees the pelvis tips forward on its own, the seat coming up and back; the chest stays put
    "wide": (0.0,),  # metres each foot is set further out
    "on_thighs": (0.0,),  # 1 puts each hand on its own thigh, wherever that is, instead of where l and r have it
    "chest": (0.0, 0.0, 0.0),  # degrees: leaning to the left, bent forward, turned to the left
    "head": (0.0, 0.0),  # degrees: turned to the left, bowed
    "l": (0.05, 0.33, -0.52), "r": (0.05, -0.33, -0.52),  # the hands
    "l_elbow": (-1.0, 0.4, 0.0), "r_elbow": (-1.0, -0.4, 0.0),  # the way each elbow bends
    "l_roll": (0.0,), "r_roll": (0.0,),  # degrees each forearm is turned about its own length
    # Which way each palm faces and each hand's fingers point (forward, left, up); a shorter arrow counts for less, and
    # none leaves the hand as the forearm carries it
    "l_palm": (0.0, 0.0, 0.0), "r_palm": (0.0, 0.0, 0.0),
    "l_fingers": (0.0, 0.0, 0.0), "r_fingers": (0.0, 0.0, 0.0),
    "l_fist": (RELAXED,), "r_fist": (RELAXED,),  # how far each hand is closed: 0 flat and open, 1 a fist
    "l_toe": (0.0,), "r_toe": (0.0,),  # degrees each foot's toes are lifted
}


def pose(**changes):
    return {**REST, **changes}


DAB_POSE = pose(l=(0.05, 0.62, 0.42), l_elbow=(0.0, 0.0, -1.0), r=(0.24, 0.26, 0.30), r_elbow=(0.6, -0.5, 0.2),
                l_fist=(1.0,), r_fist=(1.0,), head=(10.0, 32.0), chest=(12.0, 4.0, 10.0), hips=(-0.04, 0.03))
# The flat of the hand to the ground, fingertips at the brow
SALUTE_POSE = pose(r=(0.16, -0.24, 0.33), r_elbow=(0.2, -1.0, -0.2), r_fist=(0.0,), r_palm=(0.0, 0.0, -1.0),
                   r_fingers=(0.15, 1.0, 0.35))
# The palm to whoever is in front, the hand tipping with the forearm
WAVE_OUT = pose(r=(0.12, -0.64, 0.38), r_elbow=(0.1, -1.0, -0.5), r_fist=(0.0,), r_palm=(1.0, 0.0, 0.0),
                r_fingers=(0.0, -0.45, 1.0))
WAVE_IN = pose(r=(0.12, -0.22, 0.46), r_elbow=(0.1, -1.0, -0.5), r_fist=(0.0,), r_palm=(1.0, 0.0, 0.0),
               r_fingers=(0.0, 0.45, 1.0))
NOD_POSE = pose(head=(0.0, 16.0), chest=(0.0, 3.0, 0.0))
# Open hands, palm to palm, the fingers pointing forward and up; the wrists come to a hand's thickness apart
CLAP_HANDS = {"l_elbow": (-0.2, 0.6, -1.0), "r_elbow": (-0.2, -0.6, -1.0), "l_fist": (0.0,), "r_fist": (0.0,),
              "l_palm": (0.0, -1.0, 0.0), "r_palm": (0.0, 1.0, 0.0), "l_fingers": (1.0, 0.0, 0.5), "r_fingers": (1.0, 0.0, 0.5)}
CLAP_APART = pose(l=(0.34, 0.20, -0.18), r=(0.34, -0.20, -0.18), **CLAP_HANDS)
CLAP_TOGETHER = pose(l=(0.34, 0.03, -0.18), r=(0.34, -0.03, -0.18), **CLAP_HANDS)
CROSSED = pose(r=(0.25, 0.10, -0.22), l=(0.29, -0.10, -0.26), r_elbow=(0.2, -0.8, -0.6), l_elbow=(0.2, 0.8, -0.6),
               hips=(0.05, 0.03), chest=(-3.0, 0.0, 0.0), head=(-8.0, 4.0))
TAPPING = {**CROSSED, "r_toe": (16.0,)}

# A crouch, bobbing: the Halo taunt. Hips down and back, the chest leaning over them, the head up, arms forward for balance
CROUCH_ARMS = {"l_elbow": (-0.6, 1.0, -0.3), "r_elbow": (-0.6, -1.0, -0.3), "l_fist": (0.8,), "r_fist": (0.8,)}
CROUCH_HIGH = pose(hips=(0.0, 0.14), seat=(0.08,), chest=(0.0, 14.0, 0.0), head=(0.0, -10.0),
                   l=(0.22, 0.34, -0.40), r=(0.22, -0.34, -0.40), **CROUCH_ARMS)
CROUCH_LOW = pose(hips=(0.0, 0.46), seat=(0.22,), chest=(0.0, 30.0, 0.0), head=(0.0, -22.0),
                  l=(0.36, 0.32, -0.30), r=(0.36, -0.32, -0.30), **CROUCH_ARMS)

# A low, wide squat with the hands on the thighs, the pelvis popping the seat up and back and tucking it under again
THIGH_ALONG, THIGH_OFF = 0.72, (0.02, 0.03, 0.13)  # how far from hip to knee a hand rests, and where from there
TWERK_HANDS = {"on_thighs": (1.0,), "l_elbow": (-0.2, 1.0, 0.1), "r_elbow": (-0.2, -1.0, 0.1), "l_fist": (0.1,), "r_fist": (0.1,),
               "l_palm": (-0.3, 0.0, -1.0), "r_palm": (-0.3, 0.0, -1.0), "l_fingers": (0.5, -0.7, -0.5),
               "r_fingers": (0.5, 0.7, -0.5)}
TWERK = pose(hips=(0.0, 0.30), seat=(0.17,), wide=(0.10,), chest=(0.0, 36.0, 0.0), head=(0.0, -28.0), **TWERK_HANDS)
TWERK_POP = {**TWERK, "tilt": (26.0,), "seat": (0.21,), "hips": (0.0, 0.25)}
TWERK_TUCK = {**TWERK, "tilt": (-14.0,), "seat": (0.13,), "hips": (0.0, 0.33)}


def bounce(start, side):
    """One pop and tuck, eight frames from start, the hips off to a side."""
    pop, tuck = ({**p, "hips": (side, p["hips"][1])} for p in (TWERK_POP, TWERK_TUCK))
    return [(start, tuck), (start + 4, pop)]


# Each clip: (frame, pose) keys, 30 frames a second, the first at frame 0
CLIPS = {
    "Dab": [(0, REST), (8, REST), (14, DAB_POSE), (44, DAB_POSE), (52, REST), (60, REST)],
    # Held, not moving: two frames of the one pose, as the model's neutral clip is
    "Salute": [(0, SALUTE_POSE), (1, SALUTE_POSE)],
    "Wave": [(6 * i, WAVE_IN if i % 2 else WAVE_OUT) for i in range(9)],
    "Teabag": [(0, CROUCH_HIGH), (5, CROUCH_LOW), (10, CROUCH_HIGH)],
    # Two pops in the middle, then one to each side
    "Twerk": [*bounce(0, 0.0), *bounce(8, 0.0), *bounce(16, 0.07), *bounce(24, -0.07), bounce(32, 0.0)[0]],
    "Nod": [(0, REST), (7, NOD_POSE), (15, REST), (22, NOD_POSE), (30, REST)],
    "Clap": [(5 * i, CLAP_TOGETHER if i % 2 else CLAP_APART) for i in range(5)],
    "Impatient": [(5 * i, TAPPING if i % 2 else CROSSED) for i in range(9)],
}


def mix(a, b, u):
    return tuple(x + (y - x) * u for x, y in zip(a, b))


def pose_at(keys, frame):
    """The pose at a frame: eased between the keys either side of it."""
    after = next(i for i, (at, _) in enumerate(keys) if at >= frame)
    if after == 0:
        return keys[0][1]
    (start, a), (end, b) = keys[after - 1], keys[after]
    u = (frame - start) / (end - start)
    u = u * u * (3 - 2 * u)
    return {part: mix(a[part], b[part], u) for part in REST}


def turn_degrees(skeleton, bone, axis, degrees):
    if degrees:
        skeleton.turn(bone, q_axis_angle(axis, math.radians(degrees)))


def move_body(skeleton, at):
    """The hips, then the chest and the head on them."""
    left, down = at["hips"]
    skeleton.shift("b_pelvis", (-at["seat"][0], left, -down))
    turn_degrees(skeleton, "b_pelvis", (0.0, 1.0, 0.0), at["tilt"][0])
    turn_degrees(skeleton, "b_spine1", (0.0, 1.0, 0.0), -at["tilt"][0])
    lean, bend, twist = at["chest"]
    turn_degrees(skeleton, "b_spine1", (1.0, 0.0, 0.0), -lean)
    turn_degrees(skeleton, "b_spine1", (0.0, 1.0, 0.0), bend)
    turn_degrees(skeleton, "b_spine1", (0.0, 0.0, 1.0), twist)
    if skeleton.has("b_head"):
        turned, bowed = at["head"]
        turn_degrees(skeleton, "b_head", (0.0, 0.0, 1.0), turned)
        yaw = math.radians(turned + twist)
        turn_degrees(skeleton, "b_head", (-math.sin(yaw), math.cos(yaw), 0.0), bowed)


def palm_of(skeleton, s):
    """Which way a hand's palm faces, read off the hand itself: square to its fingers and to the line of its knuckles
    (index to little finger), on the side the hand it is makes the palm."""
    hand, index, middle, little = (f"b_{s}_{bone}" for bone in ("hand", "index1", "middle1", "pinky1"))
    if not all(skeleton.has(bone) for bone in (index, middle, little)):
        # No knuckles to read: as a hand hanging at the side has it, towards the body
        carried = q_mul(skeleton.world(hand)[0], q_conj(skeleton.rest_rotation(hand)))
        return q_rotate(carried, (0.0, -1.0 if s == "l" else 1.0, 0.0))
    fingers = sub(head(skeleton, middle), head(skeleton, hand))
    knuckles = sub(head(skeleton, little), head(skeleton, index))
    return unit(cross(knuckles, fingers) if s == "l" else cross(fingers, knuckles))


def face_palm(skeleton, s, bone, axis, wanted):
    """Turns a bone of the arm about an axis so the palm faces the way wanted, as nearly as turning about it can; by
    less for an arrow shorter than 1."""
    axis = unit(axis)
    now, to = (unit(sub(v, scale(axis, dot(v, axis)))) for v in (palm_of(skeleton, s), wanted))
    angle = math.atan2(dot(cross(now, to), axis), dot(now, to))
    skeleton.turn(bone, q_axis_angle(axis, angle * min(length(wanted), 1.0)))


def place_hand(skeleton, s, at, along):
    """The hand on its forearm (which runs along): the forearm twists to turn the palm, then the wrist bends to point
    the fingers and takes up what is left."""
    fore, hand, knuckle = f"b_{s}_forearm", f"b_{s}_hand", f"b_{s}_middle1"
    palm, fingers = at[f"{s}_palm"], at[f"{s}_fingers"]
    if length(palm) > 0:
        face_palm(skeleton, s, fore, along, palm)
    if length(fingers) > 0 and skeleton.has(knuckle):
        bend = q_between(sub(head(skeleton, knuckle), head(skeleton, hand)), fingers)
        skeleton.turn(hand, q_part(bend, min(length(fingers), 1.0)))
        if length(palm) > 0:
            face_palm(skeleton, s, hand, sub(head(skeleton, knuckle), head(skeleton, hand)), palm)


def on_thigh(skeleton, s):
    """Where a hand rests on its thigh: most of the way down to the knee, on top of the armour."""
    hip, knee = head(skeleton, f"b_{s}_thigh"), head(skeleton, f"b_{s}_calf")
    return add(add(hip, scale(sub(knee, hip), THIGH_ALONG)), (THIGH_OFF[0], THIGH_OFF[1] if s == "l" else -THIGH_OFF[1], THIGH_OFF[2]))


def place_arm(skeleton, s, at, chest):
    """One arm, bent at the elbow so the hand is where the pose has it."""
    upper, fore, hand = f"b_{s}_upperarm", f"b_{s}_forearm", f"b_{s}_hand"
    shoulder, elbow = head(skeleton, upper), head(skeleton, fore)
    lengths = (length(sub(elbow, shoulder)), length(sub(head(skeleton, hand), elbow)))
    free, thigh, rest = add(chest, at[s]), on_thigh(skeleton, s), at["on_thighs"][0]
    target = add(free, scale(sub(thigh, free), rest))
    aim(skeleton, upper, fore, sub(bend_for(shoulder, target, lengths, at[f"{s}_elbow"]), shoulder))
    untwist_shoulder(skeleton, s)
    along = sub(target, head(skeleton, fore))
    aim(skeleton, fore, hand, along)
    turn_degrees(skeleton, fore, along, at[f"{s}_roll"][0])
    place_hand(skeleton, s, at, along)
    if at[f"{s}_fist"][0] > 0:
        make_fists(skeleton, s, hand, at[f"{s}_fist"][0])


def apply_pose(skeleton, at, ankles):
    move_body(skeleton, at)
    for s in "lr":
        ankle, flat = ankles[s]
        reach_leg(skeleton, s, add(ankle, (0.0, at["wide"][0] if s == "l" else -at["wide"][0], 0.0)), flat)
        # Toes up: the foot turns about the ankle, the heel staying down
        turn_degrees(skeleton, f"b_{s}_foot", (0.0, 1.0, 0.0), -at[f"{s}_toe"][0])
    chest = scale(add(head(skeleton, "b_l_upperarm"), head(skeleton, "b_r_upperarm")), 0.5)
    for s in "lr":
        place_arm(skeleton, s, at, chest)


def key_clip(skeleton, keys):
    """Poses and keys every frame of a clip, from its first key to its last."""
    skeleton.reset(is_held)
    ankles = plant_feet(skeleton)
    for frame in range(keys[-1][0] + 1):
        skeleton.reset(is_held)
        apply_pose(skeleton, pose_at(keys, frame), ankles)
        skeleton.key(frame + 1)


def own_clips():
    """Every clip of our own by name, with what keys it onto a skeleton for floss.make (None: the floss itself)."""
    return {"Floss": None, **{name: keyer(name) for name in CLIPS}}


def keyer(name):
    """What keys the clip of that name onto a skeleton, for floss.make."""
    return lambda skeleton: key_clip(skeleton, CLIPS[name])
