"""The floss, keyed onto a Spartan's skeleton, for a clip of the model. Written for this renderer (not a game animation).

It works from joint positions in the world, so the bones' own axes do not matter. The Spartan faces +X and its left is
+Y. The arms stay straight and swing together from side to side, the hips going the other way, so that the hips pass
between the fists. Two swings make a loop (30 frames a second). At the end of every swing both arms point to one side,
split front and back: the arm of that side is swung back behind its own hip and the other is swung forward across the
front of the body, so from the side one arm is ahead of the body and one behind it. They change over as they sweep
across: an arm comes forward round its own hip (never through the body or across the back) and goes across the front.

The motion is written against a skeleton that can say where a bone is and turn it (Skeleton in this module's
BlenderSkeleton, and a stand-in in the tests); make() is the Blender end of it.
"""
import math

from vecmath import add, cross, length, q_axis_angle, q_between, q_conj, q_mul, q_part, q_rotate, scale, sub, unit

SWING = 10  # frames a swing
# The end each swing starts from: the side the arms are on (1 the Spartan's left, -1 its right), and the arm behind the
# body there (the other is across the front)
ENDS = [(1, "l"), (-1, "r")]
FRAMES = SWING * len(ENDS)
# Where a fist is headed, in metres from the middle of the hips (the arm stays straight, so it is the way the arm points)
OWN, CROSS = 0.64, 0.34  # to the side while in front: out on its own side, and across the body at the end of a swing
HANG = 0.22  # to its own side as it passes the middle
FRONT = 0.44  # forward, in front of the body
BEHIND = (-0.50, 0.30, 0.02)  # behind the body: back, to its own side, up
CLEAR = 0.08  # further out as it passes its own hip on the way behind
DROP = -0.02  # up, in front of the body
SWITCH = 0.8  # the share of a swing, either side of its end, an arm takes to go behind the body and come back
HIPS = 0.14  # metres to the side
DIP = 0.045  # metres the hips sit down, so the legs can reach out
BOUNCE = 0.03  # metres lower again at the ends of a swing
LEAD = 1.0  # frames the hips (and chest) go ahead of the arms
YAW = 4.0  # degrees the pelvis turns with the arms
TWIST = 18.0  # degrees the chest turns the arms' way
EASE = 0.6  # below 1 the arms snap through the middle of a swing and settle at the ends
LEAN = 0.22  # how far the chest leans the arms' way
HEAD_HELD = 0.8  # how much of the chest's lean and turn the head stays out of
PAULDRON_HELD = 0.8  # how much of an arm's swing the shoulder armour stays out of
STANCE = 0.03  # metres the feet are set further apart than the rig's rest pose has them (the legs are not taken from the neutral stance)
# The bones the neutral stance's pose is kept for, so the shoulder armour and the helper bones sit as the game puts them
UPPER = ("clav", "scap", "shoulder", "upperarm", "forearm", "elbow", "hand", "index", "middle", "ring", "pinky", "thumb", "grip")
FINGERS = ("index", "middle", "ring", "pinky", "thumb")
CURL = {"thumb": (20, 30, 25), "other": (45, 65, 45)}  # degrees, per joint
UP = (0.0, 0.0, 1.0)


def across_at(frame):
    """Where the arms are sideways at a frame: 1 to the Spartan's left, -1 to the right, eased at each end."""
    where = frame % FRAMES
    swing = int(where // SWING)
    c = math.cos(math.pi * (where / SWING - swing))
    return math.copysign(abs(c) ** EASE, c) * ENDS[swing][0]


def behind_at(frame):
    """How far behind the body each arm is, (right, left): 1 at the end of a swing that has it behind, 0 in front."""
    at = (frame % FRAMES) / SWING
    return tuple(behind_near(at, s) for s in "rl")


def behind_near(at, arm):
    """How far behind an arm is, by how many swings it is from the nearest end that has it there (the loop goes round)."""
    away = min(min(abs(at - end), len(ENDS) - abs(at - end)) for end, (_, behind) in enumerate(ENDS) if behind == arm)
    u = min(max(1 - away / SWITCH, 0.0), 1.0)
    return u * u * (3 - 2 * u)


def is_upper(name):
    return any(part in name for part in UPPER)


def head(skeleton, bone):
    return skeleton.world(bone)[1]


def aim(skeleton, bone, child, direction):
    """Turns a bone about its own head so that it points at the child's head along the direction; the turn."""
    rotation = q_between(sub(head(skeleton, child), head(skeleton, bone)), direction)
    skeleton.turn(bone, rotation)
    return rotation


def move_hips(skeleton, body):
    """The hips to the other side from the arms and down, the chest leaning and turning the arms' way."""
    skeleton.shift("b_pelvis", (0.0, -HIPS * body, -DIP - BOUNCE * abs(body)))
    skeleton.turn("b_pelvis", q_between(UP, (0.0, -0.10 * body, 1.0)))
    skeleton.turn("b_pelvis", q_axis_angle(UP, math.radians(YAW) * body))
    skeleton.turn("b_spine1", q_between(UP, (0.0, LEAN * body, 1.0)))
    skeleton.turn("b_spine1", q_axis_angle(UP, math.radians(TWIST) * body))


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
    line = sub(ankle, hip)
    d = min(length(line), (upper_leg + lower_leg) * 0.999)
    line = unit(line)
    along = (upper_leg * upper_leg - lower_leg * lower_leg + d * d) / (2 * d)
    forward = sub((1.0, 0.0, 0.0), scale(line, line[0]))
    out = math.sqrt(max(upper_leg * upper_leg - along * along, 0.0))
    return add(add(hip, scale(line, along)), scale(unit(forward), out))


def reach_leg(skeleton, s, ankle, foot_rotation):
    thigh, calf, foot = f"b_{s}_thigh", f"b_{s}_calf", f"b_{s}_foot"
    hip = head(skeleton, thigh)
    upper_leg = length(sub(head(skeleton, calf), hip))
    lower_leg = length(sub(head(skeleton, foot), head(skeleton, calf)))
    knee = knee_for(hip, ankle, upper_leg, lower_leg)
    aim(skeleton, thigh, calf, sub(knee, hip))
    aim(skeleton, calf, foot, sub(ankle, head(skeleton, calf)))
    skeleton.turn(foot, q_mul(foot_rotation, q_conj(skeleton.world(foot)[0])))


def fist_target(s, across, behind):
    """Where an arm's fist is headed from the middle of the hips: (forward, to the Spartan's left, up)."""
    outward = 1 if s == "l" else -1
    own = (1 + across * outward) / 2  # 1 at its own side, 0 across the body
    # Kept apart from the other fist as they pass the middle
    side = across * (CROSS + (OWN - CROSS) * own) + outward * HANG * (1 - abs(across))
    back, out, up = BEHIND
    # Round its own hip, not through it
    clear = outward * CLEAR * math.sin(math.pi * behind)
    return (FRONT + (back - FRONT) * behind, side + (outward * out - side) * behind + clear, DROP + (up - DROP) * behind)


def make_fists(skeleton, s, upper):
    """Curls every finger joint of a hand towards its palm."""
    outward = 1 if s == "l" else -1
    swing = q_mul(skeleton.world(upper)[0], q_conj(skeleton.rest_rotation(upper)))
    palm = q_rotate(swing, (0.0, -outward, 0.0))
    for finger in FINGERS:
        degrees = CURL["thumb" if finger == "thumb" else "other"]
        for joint in (1, 2, 3):
            bone = f"b_{s}_{finger}{joint}"
            if skeleton.has(bone):
                curl_joint(skeleton, bone, f"b_{s}_{finger}{joint + 1}", f"b_{s}_{finger}{joint - 1}", palm, degrees[joint - 1] * (0.35 if finger == "thumb" else 1))


def curl_joint(skeleton, bone, after, before, palm, degrees):
    neighbour = after if skeleton.has(after) else before
    if not skeleton.has(neighbour):
        return
    here = head(skeleton, bone)
    along = sub(head(skeleton, after), here) if neighbour == after else sub(here, head(skeleton, before))
    axis = cross(along, palm)
    if length(axis) > 1e-6:
        skeleton.turn(bone, q_axis_angle(axis, math.radians(degrees)))


def swing_arm(skeleton, s, across, behind):
    """One straight arm, from the shoulder towards where its fist is headed; the shoulder armour follows part of the
    swing."""
    upper, fore, hand = f"b_{s}_upperarm", f"b_{s}_forearm", f"b_{s}_hand"
    direction = sub(add(head(skeleton, "b_pelvis"), fist_target(s, across, behind)), head(skeleton, upper))
    swung = aim(skeleton, upper, fore, direction)
    if skeleton.has(f"{upper}_fixup"):
        skeleton.turn(f"{upper}_fixup", q_part(q_conj(swung), PAULDRON_HELD))
    aim(skeleton, fore, hand, direction)
    make_fists(skeleton, s, upper)


def pose_frame(skeleton, frame, ankles, level):
    across, body, behind = across_at(frame), across_at(frame + LEAD), behind_at(frame)
    move_hips(skeleton, body)
    steady_head(skeleton, level)
    for s in "lr":
        reach_leg(skeleton, s, *ankles[s])
    for i, s in enumerate("rl"):
        swing_arm(skeleton, s, across, behind[i])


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


def make(armature, base=None, name="Floss"):
    """The action, one key a frame over FRAMES + 1 frames (the last is the first, to loop). base is the neutral pose,
    {bone name: matrix_basis}. The bones and the armature's other clips are left as they were found."""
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
        key_floss(skeleton)
        skeleton.reset(lambda _: False)
    finally:
        for x, was in hidden:
            x.hide_viewport = was
        animation.action = kept_action
        for track, was in muted:
            track.mute = was
    return action
