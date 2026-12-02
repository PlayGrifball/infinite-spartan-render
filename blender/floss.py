"""The floss, keyed onto a Spartan's skeleton, for a clip of the model. Written for this renderer (not a game animation).

It works from joint positions in the world, so the bones' own axes do not matter. The Spartan faces +X and its left is
+Y. The arms stay straight and swing from side to side together, as a pair pointing the same way, while the hips go the
other way. Six swings make a loop (30 frames a second): arms to the left, both in front of the body; to the right with
the hips between them (the left arm sweeps across behind the back, the right is in front); to the left, both in front;
then the same mirrored. An arm changes between in front and behind only while it is out on its own side, round its own
hip, never through the body.

The motion is written against a skeleton that can say where a bone is and turn it (Skeleton in this module's
BlenderSkeleton, and a stand-in in the tests); make() is the Blender end of it.
"""
import math

from vecmath import add, cross, length, q_axis_angle, q_between, q_conj, q_mul, q_part, q_rotate, scale, sub, unit

SWING = 8  # frames a swing
# The end each swing starts from: the side the arms are on (1 the Spartan's left, -1 its right), and the arm that is
# across behind the back there (None: both are in front)
ENDS = [(1, None), (-1, "l"), (1, None), (-1, None), (1, "r"), (-1, None)]
FRAMES = SWING * len(ENDS)
# Degrees from straight down an arm points to the side at the end of a swing: out on its own side, and across the body
# (further, as its shoulder is the far one, so the fists end near each other beside the hip)
TILT_OWN, TILT_CROSS = 38.0, 52.0
HANG = 0.34  # how far out to its own side (a tangent) an arm is kept as it passes the middle, clear of its hip
FRONT_OWN, FRONT_CROSS = 16.0, 38.0  # degrees forward of straight down, in front: on its own side, and across the body
BACK_OWN, BACK_CROSS = 14.0, 34.0  # degrees back of straight down, behind: beside its own hip, and across the back
SWITCH = 0.75  # how far out on its own side an arm is before it starts round its hip to go behind
HIPS = 0.16  # metres to the side
DIP = 0.045  # metres the hips sit down, so the legs can reach out
BOUNCE = 0.03  # metres lower again at the ends of a swing
LEAD = 1.0  # frames the hips (and chest) go ahead of the arms
YAW = 4.0  # degrees the pelvis turns with the arms
# Degrees the chest turns: towards the arms while both are in front, and the other way while one is across the back, so
# the far shoulder leads and a straight arm passes outside the chest armour, not through it
TWIST = 32.0
EASE = 0.6  # below 1 the arms snap through the middle of a swing and settle at the ends
LEAN = 0.22  # how far the chest leans the arms' way
HEAD_HELD = 0.8  # how much of the chest's lean and turn the head stays out of
# The shoulder armour goes with its arm, covering the joint. On an arm across the back it is rolled this many degrees
# about the arm (towards the back of the shoulder), or it hangs under the arm like a bowl
PAD_ROLL_BEHIND = 100.0
STANCE = 0.03  # metres the feet are set further apart than the rig's rest pose has them (the legs are not taken from the neutral stance)
# The bones the neutral stance's pose is kept for, so the shoulder armour and the helper bones sit as the game puts them
UPPER = ("clav", "scap", "shoulder", "upperarm", "forearm", "elbow", "hand", "index", "middle", "ring", "pinky", "thumb", "grip")
# The shoulder's twist bones, children of the upper arm: each takes back out a share of the upper arm's turn about its own
# length (all of it at the shoulder, less towards the elbow), as the game's own animations have them, so the shoulder's
# skin is not wrung round with the arm
UNTWIST = {"shoulder_fixup": 1.0, "shoulder_helper1": 1.0, "shoulder_helper2": 0.75, "shoulder_helper3": 0.5, "shoulder_helper4": 0.25}
ALONG = (0.0, 1.0, 0.0)  # a bone's own length, in its own axes
FINGERS = ("index", "middle", "ring", "pinky", "thumb")
CURL = {"thumb": (20, 30, 25), "other": (45, 65, 45)}  # degrees, per joint
UP = (0.0, 0.0, 1.0)


def across_at(frame):
    """Where the arms are sideways at a frame: 1 to the Spartan's left, -1 to the right, eased at each end."""
    where = frame % FRAMES
    swing = int(where // SWING)
    c = math.cos(math.pi * (where / SWING - swing))
    return math.copysign(abs(c) ** EASE, c) * ENDS[swing][0]


def depths_at(frame):
    """Where each arm is against the body, (right, left): 1 in front, -1 behind. Only the arm an end of this swing has
    behind goes there, and by how far out on its own side it is, so it rounds its own hip."""
    where = frame % FRAMES
    swing = int(where // SWING)
    behind = {ENDS[swing][1], ENDS[(swing + 1) % len(ENDS)][1]}
    across = across_at(frame)
    return tuple(depth_of(across * outward) if s in behind else 1.0 for s, outward in (("r", -1), ("l", 1)))


def depth_of(own):
    """In front (1) while the arm is out on its own side, behind (-1) by the time it is back level with its hip, and
    on across the back."""
    u = min(max(own / SWITCH, 0.0), 1.0)
    return 2 * u * u * (3 - 2 * u) - 1


def end_twist(end):
    """Which way the chest is turned at an end: 1 to the Spartan's left, -1 to its right."""
    side, behind = ENDS[end % len(ENDS)]
    return side if behind is None else -side


def twist_at(frame):
    """How far the chest is turned at a frame, -1 to 1, easing from one end's turn to the next's."""
    where = frame % FRAMES
    swing = int(where // SWING)
    u = (1 - math.cos(math.pi * (where / SWING - swing))) / 2
    return end_twist(swing) + (end_twist(swing + 1) - end_twist(swing)) * u


def is_upper(name):
    return any(part in name for part in UPPER)


def head(skeleton, bone):
    return skeleton.world(bone)[1]


def aim(skeleton, bone, child, direction):
    """Turns a bone about its own head so that it points at the child's head along the direction; the turn."""
    rotation = q_between(sub(head(skeleton, child), head(skeleton, bone)), direction)
    skeleton.turn(bone, rotation)
    return rotation


def move_hips(skeleton, body, twist):
    """The hips to the other side from the arms and down, the chest leaning the arms' way and turned by twist."""
    skeleton.shift("b_pelvis", (0.0, -HIPS * body, -DIP - BOUNCE * abs(body)))
    skeleton.turn("b_pelvis", q_between(UP, (0.0, -0.10 * body, 1.0)))
    skeleton.turn("b_pelvis", q_axis_angle(UP, math.radians(YAW) * body))
    skeleton.turn("b_spine1", q_between(UP, (0.0, LEAN * body, 1.0)))
    skeleton.turn("b_spine1", q_axis_angle(UP, math.radians(TWIST) * twist))


def steady_head(skeleton, level):
    """The head kept facing ahead: most of what the hips and the chest turned it by is taken back out."""
    if skeleton.has("b_head"):
        skeleton.turn("b_head", q_part(q_mul(level, q_conj(skeleton.world("b_head")[0])), HEAD_HELD))


def plant_feet(skeleton):
    """Where each ankle stays, and how each foot lies."""
    ankles = {}
    for s, side in (("l", 1), ("r", -1)):
        ankle = head(skeleton, f"b_{s}_foot")
        ankles[s] = (add(ankle, (0.0, side * STANCE, 0.0)), skeleton.world(f"b_{s}_foot")[0])
    return ankles


def knee_for(hip, ankle, upper_leg, lower_leg):
    """Where the knee goes for two bones from the hip to the ankle, bending forward (+X)."""
    return bend_for(hip, ankle, (upper_leg, lower_leg), (1.0, 0.0, 0.0))


def bend_for(root, end, lengths, towards):
    """Where the middle joint goes for two bones of these lengths from root to end (a knee, an elbow), bending
    towards a direction. An end out of reach is reached for, the limb all but straight."""
    first, second = lengths
    line = sub(end, root)
    d = min(length(line), (first + second) * 0.999)
    line = unit(line)
    along = (first * first - second * second + d * d) / (2 * d)
    side = sub(towards, scale(line, towards[0] * line[0] + towards[1] * line[1] + towards[2] * line[2]))
    out = math.sqrt(max(first * first - along * along, 0.0))
    return add(add(root, scale(line, along)), scale(unit(side), out))


def reach_leg(skeleton, s, ankle, foot_rotation):
    thigh, calf, foot = f"b_{s}_thigh", f"b_{s}_calf", f"b_{s}_foot"
    hip = head(skeleton, thigh)
    upper_leg = length(sub(head(skeleton, calf), hip))
    lower_leg = length(sub(head(skeleton, foot), head(skeleton, calf)))
    knee = knee_for(hip, ankle, upper_leg, lower_leg)
    aim(skeleton, thigh, calf, sub(knee, hip))
    aim(skeleton, calf, foot, sub(ankle, head(skeleton, calf)))
    skeleton.turn(foot, q_mul(foot_rotation, q_conj(skeleton.world(foot)[0])))


def arm_direction(s, across, depth):
    """Which way a straight arm points from its shoulder: (forward, to the Spartan's left, up)."""
    outward = 1 if s == "l" else -1
    own = (1 + across * outward) / 2  # 1 at its own side, 0 across the body
    tilt = TILT_CROSS + (TILT_OWN - TILT_CROSS) * own
    side = math.tan(math.radians(tilt) * across) + outward * HANG * (1 - abs(across))
    front = FRONT_OWN + (FRONT_CROSS - FRONT_OWN) * (1 - own)
    back = BACK_OWN + (BACK_CROSS - BACK_OWN) * (1 - own)
    forward = math.tan(math.radians(-back + (front + back) * (depth + 1) / 2))
    return unit((forward, side, -1.0))


def make_fists(skeleton, s, upper, amount=1.0):
    """Curls every finger joint of a hand towards its palm (which way that is, is read from upper: the upper arm of a
    straight arm, else the hand); amount 1 is a fist."""
    outward = 1 if s == "l" else -1
    swing = q_mul(skeleton.world(upper)[0], q_conj(skeleton.rest_rotation(upper)))
    palm = q_rotate(swing, (0.0, -outward, 0.0))
    for finger in FINGERS:
        degrees = CURL["thumb" if finger == "thumb" else "other"]
        for joint in (1, 2, 3):
            bone = f"b_{s}_{finger}{joint}"
            if skeleton.has(bone):
                curl_joint(skeleton, bone, f"b_{s}_{finger}{joint + 1}", f"b_{s}_{finger}{joint - 1}", palm, amount * degrees[joint - 1] * (0.35 if finger == "thumb" else 1))


def curl_joint(skeleton, bone, after, before, palm, degrees):
    neighbour = after if skeleton.has(after) else before
    if not skeleton.has(neighbour):
        return
    here = head(skeleton, bone)
    along = sub(head(skeleton, after), here) if neighbour == after else sub(here, head(skeleton, before))
    axis = cross(along, palm)
    if length(axis) > 1e-6:
        skeleton.turn(bone, q_axis_angle(axis, math.radians(degrees)))


def twist_of(skeleton, bone, parent):
    """How far a bone is turned about its own length against its parent, from how the two rest: radians."""
    rest = q_mul(q_conj(skeleton.rest_rotation(bone)), skeleton.rest_rotation(parent))
    w, _, y, _ = q_mul(rest, q_mul(q_conj(skeleton.world(parent)[0]), skeleton.world(bone)[0]))
    angle = 2 * math.atan2(y, w)
    return (angle + math.pi) % (2 * math.pi) - math.pi


def untwist_shoulder(skeleton, s):
    """Sets the shoulder's twist bones for where the upper arm has got to."""
    upper, clav = f"b_{s}_upperarm", f"b_{s}_clav"
    if not skeleton.has(clav):
        return
    twist = twist_of(skeleton, upper, clav)
    carried = q_mul(skeleton.world(upper)[0], q_conj(skeleton.rest_rotation(upper)))
    for part, share in UNTWIST.items():
        bone = f"b_{s}_{part}"
        if skeleton.has(bone):
            wanted = q_mul(carried, q_mul(skeleton.rest_rotation(bone), q_axis_angle(ALONG, -twist * share)))
            skeleton.turn(bone, q_mul(wanted, q_conj(skeleton.world(bone)[0])))


def swing_arm(skeleton, s, across, depth):
    """One straight arm, from the shoulder; the shoulder armour goes with it."""
    upper, fore, hand = f"b_{s}_upperarm", f"b_{s}_forearm", f"b_{s}_hand"
    direction = arm_direction(s, across, depth)
    swung = aim(skeleton, upper, fore, direction)
    if skeleton.has(f"{upper}_fixup"):
        roll = math.radians(PAD_ROLL_BEHIND) * (-1 if s == "l" else 1) * (1 - depth) / 2
        skeleton.turn(f"{upper}_fixup", q_axis_angle(direction, roll))
    untwist_shoulder(skeleton, s)
    aim(skeleton, fore, hand, direction)
    make_fists(skeleton, s, upper)


def pose_frame(skeleton, frame, ankles, level):
    across, body, depth = across_at(frame), across_at(frame + LEAD), depths_at(frame)
    move_hips(skeleton, body, twist_at(frame + LEAD))
    steady_head(skeleton, level)
    for s in "lr":
        reach_leg(skeleton, s, *ankles[s])
    for i, s in enumerate("rl"):
        swing_arm(skeleton, s, across, depth[i])


def key_floss(skeleton):
    """Poses and keys every frame of the loop, the last being the first."""
    skeleton.reset(is_upper)
    ankles = plant_feet(skeleton)
    level = skeleton.world("b_head")[0] if skeleton.has("b_head") else None
    for frame in range(FRAMES + 1):
        skeleton.reset(is_upper)
        pose_frame(skeleton, frame, ankles, level)
        skeleton.key(frame + 1)


class MathutilsPose:
    """A pose bone's place in the world, in metres, through Blender's own matrices (the armature's scale is taken out
    of the rotations)."""

    def __init__(self, armature):
        from mathutils import Matrix, Quaternion, Vector

        self.Matrix, self.Quaternion, self.Vector = Matrix, Quaternion, Vector
        self.world_matrix = armature.matrix_world
        self.to_local = self.world_matrix.inverted()
        self.size = self.world_matrix.median_scale

    def world(self, bone):
        m = self.world_matrix @ bone.matrix
        return tuple(m.to_quaternion()), tuple(m.translation)

    def rest_rotation(self, bone):
        return tuple((self.world_matrix @ bone.bone.matrix_local).to_quaternion())

    def place(self, bone, rotation, position):
        m = self.Matrix.LocRotScale(self.Vector(position), self.Quaternion(rotation), (self.size,) * 3)
        bone.matrix = self.to_local @ m

    def identity(self):
        return self.Matrix.Identity(4)


class BlenderSkeleton:
    """The pose bones of an armature, to key a clip: a bone moves with everything on it. pose says where a bone is. A bone
    is placed at unit scale: the game's bones are all at scale 1 in the neutral stance."""

    def __init__(self, bpy, armature, base, action, pose):
        self.bpy, self.armature, self.base, self.action, self.pose = bpy, armature, base, action, pose
        self.bones = {b.name.lower(): b for b in armature.pose.bones}
        self.previous = {}

    def update(self):
        self.bpy.context.view_layer.update()

    def has(self, name):
        return name in self.bones

    def world(self, name):
        return self.pose.world(self.bones[name])

    def rest_rotation(self, name):
        return self.pose.rest_rotation(self.bones[name])

    def place(self, name, rotation, position):
        self.pose.place(self.bones[name], rotation, position)
        self.update()

    def turn(self, name, rotation):
        current, position = self.world(name)
        self.place(name, q_mul(rotation, current), position)

    def shift(self, name, offset):
        current, position = self.world(name)
        self.place(name, current, add(position, offset))

    def reset(self, keep):
        for b in self.bones.values():
            b.matrix_basis = self.base[b.name] if b.name in self.base and keep(b.name.lower()) else self.pose.identity()
        self.update()

    def key(self, frame):
        self.armature.animation_data.action = self.action
        for b in self.bones.values():
            q = b.rotation_quaternion.copy()
            if b.name in self.previous and q.dot(self.previous[b.name]) < 0:
                q.negate()
                b.rotation_quaternion = q
            self.previous[b.name] = q
            for path in ("location", "rotation_quaternion", "scale"):
                b.keyframe_insert(path, frame=frame, group=b.name)
        self.armature.animation_data.action = None


def make(armature, base=None, name="Floss", key=None):
    """The action of a clip, one key a frame (the last is the first, to loop): key(skeleton) poses and keys it, the
    floss when left out. base is the neutral pose, {bone name: matrix_basis}. The bones and the armature's other clips
    are left as they were found."""
    import bpy

    animation = armature.animation_data_create()
    # The other clips would pull the bones back to their poses as the scene updates
    muted = [(track, track.mute) for track in animation.nla_tracks]
    for track, _ in muted:
        track.mute = True
    kept_action = animation.action
    animation.action = None
    # Every update of the scene evaluates everything in it, and an imported core has thousands of marker objects and
    # the armour's meshes: only the skeleton is looked at here
    hidden = [(x, x.hide_viewport) for x in bpy.data.objects if x is not armature]
    for x, _ in hidden:
        x.hide_viewport = True
    action = bpy.data.actions.new(name)
    try:
        for b in armature.pose.bones:
            b.rotation_mode = "QUATERNION"
        skeleton = BlenderSkeleton(bpy, armature, base or {}, action, MathutilsPose(armature))
        (key or key_floss)(skeleton)
        skeleton.reset(lambda _: False)
    finally:
        for x, was in hidden:
            x.hide_viewport = was
        animation.action = kept_action
        for track, was in muted:
            track.mute = was
    return action
