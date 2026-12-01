"""The floss, keyed onto a Spartan's skeleton, for a clip of the model. Written for this renderer (not a game animation).

It works from joint positions in the world, so the bones' own axes do not matter. The Spartan faces +X and its left is
+Y. Four swings make a loop of 40 frames (30 a second), the hips going the other way to the arms. An arm can only change
from in front of the body to behind it on its own side (anywhere else it would pass through the body), so the arms
change over in turn: (right, left) = (front, back), (back, back), (back, front), (front, front).
"""
import math

SWING = 10  # frames a swing
FRAMES = SWING * 4
# Per swing: the right arm, the left arm; 1 in front of the body, -1 behind it
PLANES = [(1, -1), (-1, -1), (-1, 1), (1, 1)]
ACROSS, OUT = 1.50, 0.82  # sideways reach at each end: of the arm crossing the body, and of the one on its own side
DEPTH_FRONT, DEPTH_BACK = 0.95, 0.80
HIPS = 0.20  # metres to the side
DIP = 0.045  # metres the hips sit down, so the legs can reach out
BOUNCE = 0.035  # metres lower again at the ends of a swing
LEAD = 1.5  # frames the hips (and chest) go ahead of the arms
YAW = 8.0  # degrees the pelvis turns with the hips
EASE = 0.6  # below 1 the arms snap through the middle of a swing and settle at the ends
SWITCH = 0.5  # the share of a swing an arm takes to change from in front to behind, centred on the end
PAULDRON_HELD = 0.6  # how much of an arm's swing the shoulder armour stays out of
# The bones the neutral stance's pose is kept for, so the shoulder armour and the helper bones sit as the game puts them
UPPER = ("clav", "scap", "shoulder", "upperarm", "forearm", "elbow", "hand", "index", "middle", "ring", "pinky", "thumb", "grip")


def across_at(frame):
    """Where the arms are sideways at a frame: 1 to the Spartan's left, -1 to the right, eased at each end."""
    where = frame % FRAMES
    swing = int(where // SWING)
    c = math.cos(math.pi * (where / SWING - swing))
    return math.copysign(abs(c) ** EASE, c) * (1 if swing % 2 == 0 else -1)


def depths_at(frame):
    """How far in front (1) or behind (-1) the body each arm is, (right, left): a swing's own at its middle, and
    changing through the end between two swings."""
    at = (frame % FRAMES) / SWING - 0.5
    k = math.floor(at)
    u = min(max((at - k - (1 - SWITCH) / 2) / SWITCH, 0.0), 1.0)
    u = u * u * (3 - 2 * u)
    return tuple(PLANES[k % 4][i] * (1 - u) + PLANES[(k + 1) % 4][i] * u for i in range(2))


def make(armature, base=None, name="Floss"):
    """The action, one key a frame over FRAMES + 1 frames (the last is the first, to loop). base is the neutral pose,
    {bone name: matrix_basis}. The bones and the armature's other clips are left as they were found."""
    import bpy

    base = base or {}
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
    try:
        action = _key(bpy, armature, animation, base, name)
    finally:
        for x, was in hidden:
            x.hide_viewport = was
        animation.action = kept_action
        for track, was in muted:
            track.mute = was
    return action


def _key(bpy, armature, animation, base, name):
    from mathutils import Matrix, Quaternion, Vector

    world = armature.matrix_world
    to_local = world.inverted()
    bones = armature.pose.bones
    get = {b.name.lower(): b for b in bones}

    def update():
        bpy.context.view_layer.update()

    def head(bone):
        return world @ get[bone].head

    def turn(bone, rotation, pivot=None):
        # Turns a bone (and what hangs on it) about a point given in the world, by a world rotation
        b = get[bone]
        m = world @ b.matrix
        p = m.translation if pivot is None else pivot
        b.matrix = to_local @ (Matrix.Translation(p) @ rotation.to_matrix().to_4x4() @ Matrix.Translation(-p) @ m)
        update()

    def aim(bone, child, direction):
        rotation = (head(child) - head(bone)).rotation_difference(direction)
        turn(bone, rotation)
        return rotation

    for b in bones:
        b.matrix_basis = Matrix.Identity(4)
        b.rotation_mode = "QUATERNION"
    update()
    ankles = {s: head(f"b_{s}_foot") for s in "lr"}
    feet = {s: (world @ get[f"b_{s}_foot"].matrix).to_quaternion() for s in "lr"}
    for s, side in (("l", 1), ("r", -1)):
        ankles[s].y += side * 0.03

    action = bpy.data.actions.new(name)
    previous = {}
    for frame in range(FRAMES + 1):
        for b in bones:
            kept = b.name in base and any(part in b.name.lower() for part in UPPER)
            b.matrix_basis = base[b.name] if kept else Matrix.Identity(4)
        update()
        across = across_at(frame)
        body = across_at(frame + LEAD)
        depth = depths_at(frame)

        # Hips to the other side from the arms, the chest leaning back a little the arms' way
        pelvis = get["b_pelvis"]
        m = world @ pelvis.matrix
        m.translation += Vector((0, -HIPS * body, -DIP - BOUNCE * abs(body)))
        pelvis.matrix = to_local @ m
        update()
        turn("b_pelvis", Vector((0, 0, 1)).rotation_difference(Vector((0, -0.10 * body, 1))))
        turn("b_pelvis", Quaternion((0, 0, 1), math.radians(YAW) * body))
        turn("b_spine1", Vector((0, 0, 1)).rotation_difference(Vector((0, 0.13 * body, 1))))

        # Legs: two bones from the hip to where the ankle stays, knees forward; the feet stay flat
        for s in "lr":
            thigh, calf, foot = f"b_{s}_thigh", f"b_{s}_calf", f"b_{s}_foot"
            hip, target = head(thigh), ankles[s]
            upper_leg, lower_leg = (head(calf) - hip).length, (head(foot) - head(calf)).length
            line = target - hip
            d = min(line.length, (upper_leg + lower_leg) * 0.999)
            line.normalize()
            along = (upper_leg * upper_leg - lower_leg * lower_leg + d * d) / (2 * d)
            forward = Vector((1, 0, 0)) - line * line.x
            knee = hip + line * along + forward.normalized() * math.sqrt(max(upper_leg * upper_leg - along * along, 0))
            aim(thigh, calf, knee - hip)
            aim(calf, foot, target - head(calf))
            turn(foot, feet[s] @ (world @ get[foot].matrix).to_quaternion().inverted())

        # Arms: straight, from the shoulder
        for i, s in enumerate("rl"):
            front = depth[i]
            forward = front * (DEPTH_FRONT if front > 0 else DEPTH_BACK)
            outward = 1 if s == "l" else -1
            # The arm on its own side reaches a little further out than the one that has to cross the body
            own = (1 + across * outward) / 2  # 1 at its own side, 0 across the body
            reach = ACROSS + (OUT - ACROSS) * own
            # Kept just clear of its own hip when it hangs
            direction = Vector((forward, reach * across + 0.16 * outward * (1 - abs(across)), -1)).normalized()
            upper, fore, hand = f"b_{s}_upperarm", f"b_{s}_forearm", f"b_{s}_hand"
            swung = aim(upper, fore, direction)
            # The pauldron (on the upper arm's fixup bone) takes only part of the swing, or it flips up off the shoulder
            if f"{upper}_fixup" in get:
                turn(f"{upper}_fixup", Quaternion().slerp(swung.inverted(), PAULDRON_HELD))
            aim(fore, hand, direction)
            # Fists
            for finger in ("index", "middle", "ring", "pinky", "thumb"):
                for joint in (1, 2, 3):
                    bone = f"b_{s}_{finger}{joint}"
                    if bone not in get:
                        continue
                    next_one = f"b_{s}_{finger}{joint + 1}"
                    along = head(next_one) - head(bone) if next_one in get else head(bone) - head(f"b_{s}_{finger}{joint - 1}")
                    palm = (world @ get[upper].matrix).to_quaternion() @ (world @ get[upper].bone.matrix_local).to_quaternion().inverted() @ Vector((0, -outward, 0))
                    axis = along.cross(palm)
                    if axis.length > 1e-6:
                        angle = math.radians((20, 30, 25)[joint - 1] if finger == "thumb" else (45, 65, 45)[joint - 1])
                        turn(bone, Matrix.Rotation(angle * (0.35 if finger == "thumb" else 1), 4, axis.normalized()).to_quaternion())

        animation.action = action
        for b in bones:
            q = b.rotation_quaternion.copy()
            if b.name in previous and q.dot(previous[b.name]) < 0:
                q.negate()
                b.rotation_quaternion = q
            previous[b.name] = q
            for path in ("location", "rotation_quaternion", "scale"):
                b.keyframe_insert(path, frame=frame + 1, group=b.name)
        animation.action = None

    for b in bones:
        b.matrix_basis = Matrix.Identity(4)
    return action
