# The whole match, played from numbers kept in this file: no keyframes until you ask for them.
# View3D > side bar (N) > Match: go to a kill, pick a Spartan and a stretch, "Make editable", then change it with the rig's handles.
import json
import lzma
import math

import bpy
import numpy
from bpy.app.handlers import persistent
from mathutils import Euler, Matrix, Quaternion, Vector

STORE = "Match movement"
# What a piece of the map has while the map is hidden, and the scene with it
MAP_HIDDEN = "map hidden"
# The ball's rim: its own color, or its carrier's team's (the first team is blue)
FREE, TEAMS = (160, 215, 235), ((76, 141, 255), (229, 72, 77))
SIDES = (("L", "l"), ("R", "r"))
# The handles in the order they hang from each other: those of a line move nothing of each other. (handle, the game's bone it carries)
LINES = [
    [("Spine_1", "b_pelvis")],
    [("Hips", "b_pelvis")],
    [("Spine_2", "b_spine1")],
    [("Spine_3", "b_spine3")],
    [("Neck", "b_neck0")] + [(f"Clavical.{s}", f"b_{g}_clav") for s, g in SIDES] + [(f"Thigh_FK.{s}", f"b_{g}_thigh") for s, g in SIDES],
    [("Head", "b_head")] + [(f"Armup_FK.{s}", f"b_{g}_upperarm") for s, g in SIDES] + [(f"Shin_FK.{s}", f"b_{g}_calf") for s, g in SIDES],
    [(f"Armfor_FK.{s}", f"b_{g}_forearm") for s, g in SIDES] + [(f"Foot_{k}.{s}", f"b_{g}_foot") for k in ("FK", "IK") for s, g in SIDES],
    [(f"Hand_FK.{s}", f"b_{g}_hand") for s, g in SIDES] + [(f"Arm_IK.{s}", f"b_{g}_hand") for s, g in SIDES] + [(f"Toe.{s}", f"b_{g}_toe") for s, g in SIDES],
]
LINES += [[(f"{f}_{k}.{s}", f"b_{g}_{f.lower()}{k}") for f in ("Thumb", "Index", "Middle", "Ring", "Pinky") for s, g in SIDES] for k in (1, 2, 3)]
POLES = [(f"Arm_Pole.{s}", (f"b_{g}_upperarm", f"b_{g}_forearm", f"b_{g}_hand")) for s, g in SIDES] + [
    (f"Leg_Pole.{s}", (f"b_{g}_thigh", f"b_{g}_calf", f"b_{g}_foot")) for s, g in SIDES
]
LIMBS = [f"{limb} FK/IK" for limb in ("Arm.L", "Arm.R", "Leg.L", "Leg.R")]
KEPT = 6  # blocks of ten seconds held unpacked, a player
now = {}


def store():
    return bpy.data.collections[STORE]


def begin():
    """What does not change, read once."""
    now.clear()
    facts = json.loads(lzma.decompress(bytes(store()["facts"])))
    facts.setdefault("floor", 152.4)
    facts.setdefault("teams", (0, 0, 1, 1, 0, 0, 1, 1))
    now.update(
        facts=facts,
        players=len(facts["rows"][0][1]),
        ground=facts["floor"] - 0.06,
        blocks={},
        rigs={},
        on={},
        bases=[numpy.array(store()[f"{k}_base"], numpy.float32).reshape(-1, 3) for k in range(len(facts["rows"][0][1]))],
        shown={},
        ball=numpy.frombuffer(lzma.decompress(bytes(store()["ball"])), numpy.float32).reshape(-1, 7),
    )
    parts = now["parts"] = {}
    for o in bpy.data.objects:
        if "match" in o:
            kind, player, *weapon = o["match"].split(":")
            parts.setdefault((kind, int(player), weapon[0] if weapon else ""), []).append(o)


def unpacked(raw, at, shape, kind):
    """The way back from pack.py: low and high bytes together, and each number the one before and a step."""
    count, size = shape[0] * shape[1], numpy.dtype(kind).itemsize
    steps = numpy.frombuffer(raw, numpy.uint8, count * size, at).reshape(size, count).T.copy().view(kind).reshape(shape[1], shape[0]).T
    return numpy.cumsum(steps, axis=0, dtype=kind), at + count * size


def block(player, index):
    held = now["blocks"].setdefault(player, {})
    if index not in held:
        facts, raw = now["facts"], lzma.decompress(bytes(store()[f"{player}_{index}"]))
        n, bones, kept = min(facts["block"], facts["total"] - index * facts["block"]), len(facts["names"]), [int(v) for v in store()[f"{player}_kept"]]
        turns, at = unpacked(raw, 0, (n, bones * 4), "<i2")
        places, at = unpacked(raw, at, (n, len(kept) * 3), "<i4")
        ring, at = unpacked(raw, at, (n, 2), "<i4")
        while len(held) >= KEPT:
            held.pop(next(iter(held)))
        held[index] = (turns.reshape(n, bones, 4), kept, places.reshape(n, len(kept), 3), ring)
    return held[index]


def rig_of(player):
    """The player's rig, and what is to be written to its bones: (rig, turns, places, the game's bones' places in them, those that hang from a handle, and their ways)."""
    if player not in now["rigs"]:
        rig = now["parts"][("rig", player, "")][0]
        order = {b.name: i for i, b in enumerate(rig.pose.bones)}
        turns, euler, places = (
            numpy.tile(numpy.float32((1, 0, 0, 0)), (len(order), 1)),
            numpy.zeros((len(order), 3), numpy.float32),
            numpy.zeros((len(order), 3), numpy.float32),
        )
        names = now["facts"]["names"]
        # Those that hang from a handle: with the handles left at rest they carry where the player is on the court themselves
        hung = [n for n in names if rig.data.bones[n].parent and rig.data.bones[n].parent.name not in names]
        ways = numpy.array([numpy.array(rig.data.bones[n].matrix_local.to_quaternion().to_matrix()).T for n in hung])
        now["rigs"][player] = (rig, turns, euler, places, numpy.array([order[n] for n in names]), numpy.array([order[n] for n in hung]), ways)
    return now["rigs"][player]


def pose(rig, player, f):
    """Everything of the rig as the match has it: the handles at rest, the game's own bones moved."""
    _, turns, euler, places, at, hung, ways = rig_of(player)
    size = now["facts"]["block"]
    q, kept, x, ring = block(player, f // size)
    q, x, ring = q[f % size] / 8192, x[f % size] / 5000, ring[f % size] / 5000
    turns[at] = q[:, [3, 0, 1, 2]]
    places[at] = now["bases"][player]
    places[at[kept]] = x
    # The ring stays where it is: moved without the handles, the rig would stretch necks and fingers after it
    places[hung] += ways @ numpy.array((ring[0], ring[1], now["ground"]))
    rig.pose.bones.foreach_set("rotation_quaternion", turns.ravel())
    rig.pose.bones.foreach_set("rotation_euler", euler.ravel())
    rig.pose.bones.foreach_set("location", places.ravel())
    for limb in LIMBS:
        rig.pose.bones["Root"][limb] = 0.0
    rig.update_tag()


def stretch(rig, frame):
    """The stretch made editable that the frame is in: its action."""
    for name, (first, last) in json.loads(rig.get("stretches", "{}")).items():
        if first <= frame <= last and name in bpy.data.actions:
            return bpy.data.actions[name]
    return None


def helpers(rig, on):
    """The rig's constraints work where it is changed by hand. Played from the numbers they are off: some hold bones a little stretched even at rest."""
    for bone in rig.pose.bones:
        for constraint in bone.constraints:
            if constraint.mute is on:
                constraint.mute = not on


def handles(rig, on):
    if now["on"].get(rig.name) is on:
        return
    now["on"][rig.name] = on
    helpers(rig, on)
    for group in rig.data.collections_all:
        seen = on and group.name.startswith(("IK", "FK")) or group.name == "Credits"
        if group.is_visible != seen:
            group.is_visible = seen


def see(key, on):
    if now["shown"].get(key) == on:
        return
    now["shown"][key] = on
    for o in now["parts"].get(key, ()):
        o.hide_viewport = o.hide_render = not on


def carry(k, held, there):
    """What a player holds, has on the back and has let go of."""
    carried = {(w[0] if isinstance(w, list) else w): w for w in held}
    for weapon, worn in (("Gravity Hammer", "~hammer"), ("Energy Sword", "~sword")):
        w = carried.get(weapon)
        loose = isinstance(w, list)
        see(("held", k, weapon), w is not None and not loose)
        see(("loose", k, weapon), loose)
        see(("stowed", k, weapon), there and worn in carried)
        for o in now["parts"].get(("loose", k, weapon), ()) if loose else ():
            o.location, o.rotation_quaternion = placed(w[1:4], w[4:8])


def move(scene, k, f, there):
    """A player's rig: by its keys in a stretch that was made editable, else as the match has it."""
    rig = rig_of(k)[0]
    action = stretch(rig, scene.frame_current)
    data = rig.animation_data or rig.animation_data_create()
    if data.action is not action:
        data.action = action
        if action:
            data.action_slot = action.slots[0]
    handles(rig, action is not None)
    if action is None and there:
        pose(rig, k, f)


def scoreboard(f):
    """The map's own scoreboard: the parts of each team's number that are lit."""
    board, scores = now["facts"].get("board", ()), (0, 0)
    for first, *those in now["facts"].get("scores", ()):
        scores = those if first <= f else scores
    for team in board:
        lit = team["scores"].get(str(scores[team["team"]]), ())
        for place in team["segments"]:
            see(("segment", place, ""), place in lit)


def show(scene):
    if not now:
        begin()
    own = arms(scene)
    f = min(max(scene.frame_current - 1, 0), now["facts"]["total"] - 1)
    ball, players = now["facts"]["rows"][f]
    for k, (on, held) in enumerate(players):
        # Through their own eyes nobody sees their own body, only their arms
        there = bool(on) and k != own
        see(("body", k, ""), there)
        carry(k, held if k != own else [w for w in held if isinstance(w, list)], there)
        move(scene, k, f, there)
    scoreboard(f)
    held = next((k for k, first, last in now["facts"].get("carries", ()) if first <= f <= last), None)
    ball = bool(ball) and (held is None or held != own)
    see(("ball", 0, ""), ball)
    for o in now["parts"].get(("ballholder", 0, ""), ()) if ball else ():
        o.location, o.rotation_quaternion = placed(now["ball"][f][:3], now["ball"][f][3:])
    marks(scene, now["ball"][f] if ball else None, held)


# Through a Spartan's eyes: their own arms, posed by the game's first-person clips as Grif picks them (replayFirstPerson.ts, replayArms.ts)
AXES = numpy.array([[1, 0, 0, 0], [0, 0, -1, 0], [0, 1, 0, 0], [0, 0, 0, 1]], float)
# From the eye's bone (it looks along its x, z up) to a camera (it looks along its -z, y up)
TO_CAMERA = numpy.array([[0, 0, -1, 0], [-1, 0, 0, 0], [0, 1, 0, 0], [0, 0, 0, 1]], float)
# The arms are drawn small and close to the eye: from there they look the same, and no wall comes between
SMALL = 0.3
IN_HAND = ("hammer", "sword", "ball")
HELD = {"hammer": "Gravity Hammer", "sword": "Energy Sword"}


def begin_arms():
    kept = now["arms"] = {}
    if "arms_facts" not in store():
        return kept
    facts = kept["facts"] = json.loads(lzma.decompress(bytes(store()["arms_facts"])))
    kept["rows"] = numpy.frombuffer(lzma.decompress(bytes(store()["arms_rows"])), numpy.uint16).reshape(-1, now["players"], facts["width"])
    kept["places"] = numpy.cumsum(
        numpy.frombuffer(lzma.decompress(bytes(store()["arms_places"])), numpy.int32).reshape(-1, now["players"], 5), axis=0, dtype=numpy.int32
    )
    raw, at, kept["clips"] = lzma.decompress(bytes(store()["arms_clips"])), 0, {}
    n = len(facts["nodes"])
    for name, count in facts["keys"]:
        # Each bone's turn (x, y, z, w) and place through the clip, and which of the two the clip has
        turns = numpy.frombuffer(raw, numpy.float32, count * n * 4, at).reshape(count, n, 4)
        places = numpy.frombuffer(raw, numpy.float32, count * n * 3, at + turns.nbytes).reshape(count, n, 3)
        has = numpy.frombuffer(raw, numpy.uint8, n * 2, at + turns.nbytes + places.nbytes).reshape(2, n) > 0
        kept["clips"][name] = (turns, places, has)
        at += turns.nbytes + places.nbytes + has.size
    kept["who"] = {}
    return kept


def times(a, b):
    """Turns one after another, (n, 4) with x first."""
    ax, ay, az, aw = a.T
    bx, by, bz, bw = b.T
    return numpy.stack(
        [
            aw * bx + ax * bw + ay * bz - az * by,
            aw * by - ax * bz + ay * bw + az * bx,
            aw * bz + ax * by - ay * bx + az * bw,
            aw * bw - ax * bx - ay * by - az * bz,
        ],
        axis=1,
    )


def between(a, b, t):
    """From turns a to turns b, t (n) of the way, the short way round."""
    dot = (a * b).sum(axis=1)
    b, dot, t = numpy.where(dot[:, None] < 0, -b, b), numpy.minimum(numpy.abs(dot), 1.0), numpy.broadcast_to(t, dot.shape)
    angle = numpy.arccos(dot)
    sine = numpy.sin(angle)
    near = sine < 1e-5
    sine = numpy.where(near, 1.0, sine)
    u, v = numpy.where(near, 1 - t, numpy.sin((1 - t) * angle) / sine), numpy.where(near, t, numpy.sin(t * angle) / sine)
    made = u[:, None] * a + v[:, None] * b
    return made / numpy.linalg.norm(made, axis=1, keepdims=True)


def clip_at(name, seconds):
    turns, places, has = now["arms"]["clips"][name]
    at = min(max(seconds * 30, 0), len(turns) - 1)
    i = min(int(at), max(len(turns) - 2, 0))
    j, t = min(i + 1, len(turns) - 1), at - i
    return (between(turns[i], turns[j], t) if t else turns[i]).astype(float), places[i] + (places[j] - places[i]) * t, has


def placed_bones(who, turns, places):
    """Every bone in the model's own frame, 4 x 4."""
    x, y, z, w = turns.T
    local = numpy.zeros((len(turns), 4, 4))
    local[:, 0, 0], local[:, 0, 1], local[:, 0, 2] = 1 - 2 * (y * y + z * z), 2 * (x * y - z * w), 2 * (x * z + y * w)
    local[:, 1, 0], local[:, 1, 1], local[:, 1, 2] = 2 * (x * y + z * w), 1 - 2 * (x * x + z * z), 2 * (y * z - x * w)
    local[:, 2, 0], local[:, 2, 1], local[:, 2, 2] = 2 * (x * z - y * w), 2 * (y * z + x * w), 1 - 2 * (x * x + y * y)
    local[:, :3, :3] *= who["scales"][:, None]
    local[:, :3, 3], local[:, 3, 3] = places, 1
    for i, parent in enumerate(now["arms"]["facts"]["parents"]):
        # A bone comes after the one it hangs from
        if parent >= 0:
            local[i] = local[parent] @ local[i]
    return local


def arms_of(player):
    """What does not change of a player's arms: their rig, each bone's place at rest, and the way from a bone's place to the rig's."""
    who = now["arms"]["who"]
    if player not in who:
        rig = next(o for o in now["parts"][("arms", player, "")] if o.type == "ARMATURE")
        nodes = now["arms"]["facts"]["nodes"]
        rest = numpy.array(rig["arms rest"], float).reshape(-1, 10)
        made = {"rig": rig, "turns": rest[:, :4], "places": rest[:, 4:7], "scales": rest[:, 7:10]}
        own = numpy.array(rig["arms place"], float).reshape(4, 4)
        inverse = numpy.array(rig["arms inverse"], float).reshape(-1, 4, 4)
        made["own"], made["left"] = own, numpy.linalg.inv(own) @ AXES
        bones = rig.pose.bones
        made["at"] = numpy.array([nodes.index(b.name) for b in bones])
        order = {b.name: i for i, b in enumerate(bones)}
        made["parents"] = numpy.array([order[b.parent.name] if b.parent else len(bones) for b in bones])
        rests = numpy.array([numpy.array(b.bone.matrix_local) for b in bones])
        made["right"] = inverse[made["at"]] @ AXES.T @ own @ rests
        above = numpy.concatenate([rests, numpy.eye(4)[None]])[made["parents"]]
        made["step"] = numpy.linalg.inv(numpy.linalg.inv(above) @ rests)
        made["anchors"] = {}
        who[player] = made
    return who[player]


def anchor(who, weapon):
    """Where the eye is while standing with a weapon: what the arms are placed by."""
    if weapon not in who["anchors"]:
        turns, places, has = clip_at(f"{weapon}:hold", 0)
        eye = now["arms"]["facts"]["nodes"].index("b_camera_control")
        who["anchors"][weapon] = placed_bones(who, numpy.where(has[0][:, None], turns, who["turns"]), numpy.where(has[1][:, None], places, who["places"]))[eye]
    return who["anchors"][weapon]


def blended(who, weapon, layers):
    """The clips of a moment made into one pose, as the site's mixer does: whole poses by their weights (what is missing is the pose at rest), then what is added."""
    n = len(who["turns"])
    turns, places, share = who["turns"].copy(), who["places"].copy(), numpy.zeros((2, n))
    names, kinds = now["arms"]["facts"]["clips"], now["arms"]["facts"]["layer"]
    for clip, weight, at in layers:
        if kinds[clip] == "overlay":
            continue
        q, x, has = clip_at(names[clip], at / 10000)
        weight = weight / 60000
        part = numpy.where(has, weight / numpy.maximum(share + weight, 1e-9), 0.0)
        turns, places = between(turns, q, part[0]), places + (x - places) * part[1][:, None]
        share += has * weight
    rest = numpy.maximum(1 - share, 0.0)
    turns, places = between(turns, who["turns"], rest[0]), places + (who["places"] - places) * rest[1][:, None]
    for clip, weight, at in layers:
        if kinds[clip] != "overlay":
            continue
        q, x, has = clip_at(names[clip], at / 10000)
        base_q, base_x, _ = clip_at(f"{weapon}:rest", 0)
        more = between(numpy.tile((0.0, 0.0, 0.0, 1.0), (n, 1)), times(base_q * (-1, -1, -1, 1), q), weight / 60000)
        turns = numpy.where(has[0][:, None], times(turns, more), turns)
        places = places + (x - base_x) * (has[1] * weight / 60000)[:, None]
    return turns, places


def turned_by(yaw, pitch):
    """A camera's turn on the site for a way of looking, 4 x 4."""
    return numpy.array(Matrix.Rotation(yaw - math.pi / 2, 4, "Y") @ Matrix.Rotation(pitch, 4, "X"))


def see_arms(player, kind, ball):
    """Whose arms are seen (None: nobody's), with which weapon, and whether they hold the ball."""
    for k in range(now["players"]):
        see(("arms", k, ""), k == player)
        for i, weapon in enumerate(IN_HAND[:2], 1):
            see(("arms", k, HELD[weapon]), k == player and kind == i)
    see(("armsball", 0, ""), player is not None and ball)


def arms(scene):
    """Poses the arms of whoever the match is seen through now and puts the camera at their eye. Gives whose they are; None when nobody's, or they are down."""
    camera, kept = scene.camera, now.get("arms")
    if kept is None:
        kept = begin_arms()
    if not kept:
        return None
    player = camera.get("eyes of", -1) if camera else -1
    f = min(max(scene.frame_current - 1, 0), len(kept["rows"]) - 1)
    row = kept["rows"][f, player] if player >= 0 else (0,)
    alive, kind = bool(row[0] & 4), int(row[0] & 3)
    see_arms(player if alive and kind > 0 else None, kind, bool(row[0] & 8))
    if player < 0:
        return None
    x, y, z, yaw, pitch = (float(v) for v in kept["places"][f, player])
    eye, look = numpy.eye(4), turned_by(yaw / 1e5, pitch / 1e5)
    eye[:3, 3] = x / 1e4, y / 1e4, z / 1e4
    seen = eye @ look
    lift = numpy.eye(4)
    lift[2, 3] = now["facts"]["floor"]
    if alive and kind:
        who, weapon = arms_of(player), IN_HAND[kind - 1]
        turns, places = blended(who, weapon, [tuple(int(v) for v in row[2 + 3 * i : 5 + 3 * i]) for i in range(int(row[1]))])
        bones, stand = placed_bones(who, turns, places), rigid(Matrix(anchor(who, weapon).tolist()))
        holder = seen @ TO_CAMERA.T @ numpy.array(stand.inverted())
        nodes = kept["facts"]["nodes"]
        seen = holder @ numpy.array(rigid(Matrix(bones[nodes.index("b_camera_control")].tolist()))) @ TO_CAMERA
        at = (lift @ AXES @ seen)[:3, 3]
        small = numpy.eye(4) * SMALL
        small[:3, 3], small[3, 3] = at * (1 - SMALL), 1
        world = small @ lift @ AXES @ holder
        rig = who["rig"]
        rig.matrix_world = Matrix((world @ AXES.T @ who["own"]).tolist())
        stands = who["left"] @ bones[who["at"]] @ who["right"]
        above = numpy.concatenate([stands, numpy.eye(4)[None]])[who["parents"]]
        own = who["step"] @ numpy.linalg.inv(above) @ stands
        rig.pose.bones.foreach_set("matrix_basis", own.transpose(0, 2, 1).astype(numpy.float32).ravel())
        rig.update_tag()
        if row[0] & 8:
            root = numpy.array(rigid(Matrix(bones[nodes.index("b_c_root")].tolist())))
            for o in now["parts"].get(("armsballholder", 0, ""), ()):
                o.matrix_world = Matrix((world @ root @ AXES.T).tolist())
    camera.matrix_world = rigid(Matrix((lift @ AXES @ seen).tolist()))
    return player if alive else None


def marks(scene, ball, carrier):
    """The ball's rim and ring: two pixels and one and a half of 1080 wide from wherever they are seen (a carried ball's rim has the color of its carrier's team)."""
    rim, ring = (next(iter(now["parts"].get((kind, 0, ""), ())), None) for kind in ("ballrim", "ballring"))
    if not rim or not ring:
        return
    see(("ballrim", 0, ""), ball is not None)
    see(("ballring", 0, ""), ball is not None and carrier is None)
    colour = FREE if carrier is None else TEAMS[now["facts"]["teams"][carrier]]
    if now["shown"].get("rim colour") != colour:
        now["shown"]["rim colour"] = colour
        rim.data.materials[0].node_tree.nodes["Emission"].inputs["Color"].default_value = (*[((c / 255 + 0.055) / 1.055) ** 2.4 for c in colour], 1)
    camera = scene.camera
    if ball is None or not camera:
        return
    place = Vector(placed(ball[:3], ball[3:])[0])
    away = camera.matrix_world.translation - place
    share = (
        2
        * away.length
        * math.tan(
            (
                camera.data.angle_y
                if camera.data.sensor_fit == "VERTICAL"
                else 2 * math.atan(math.tan(camera.data.angle / 2) * scene.render.resolution_y / scene.render.resolution_x)
            )
            / 2
        )
        / 1080
    )
    rim.location = ring.location = place
    rim.rotation_quaternion = away.to_track_quat("Z", "Y")
    rim.data.bevel_depth, ring.data.bevel_depth = share, share * 0.75
    rim.scale = (1 + share / 0.15,) * 3


def placed(place, turn):
    """A place and a turn on the site (y up, its floor at 0) in Blender's axes."""
    x, y, z = (float(v) for v in place)
    a, b, c, w = (float(v) for v in turn)
    return (x, -z, y + now["facts"]["floor"]), (w, a, -c, b)


@persistent
def on_frame(scene, *_):
    if STORE in bpy.data.collections:
        show(scene)


@persistent
def on_load(*_):
    now.clear()
    if STORE in bpy.data.collections:
        show(bpy.context.scene)


def rigid(m):
    return Matrix.LocRotScale(m.to_translation(), m.to_quaternion(), (1, 1, 1))


def looks_at(rig, own):
    """A copied rig's switches work by drivers, and some bones by constraints: they are to look at the copy."""
    targets = [target for driver in rig.animation_data.drivers for variable in driver.driver.variables for target in variable.targets if target.id is own]
    for target in targets:
        target.id = rig
    for c in (c for p in rig.pose.bones for c in p.constraints):
        for t in [c] if hasattr(c, "target") else getattr(c, "targets", ()):
            if t.target is own:
                t.target = rig


def flat_runs(values):
    """A track, or its first value alone when it never changes."""
    values = numpy.array(values)
    return values[:1] if numpy.abs(values - values[:1]).max() < 1e-6 else values


class Keying:
    """A stretch of a player's movement, worked out on a copy of their rig in a scene of its own: the map and the others are not worked out again for each frame."""

    def __init__(self, own):
        self.own, self.room = own, bpy.data.scenes.new("Keying")
        self.rig = rig = own.copy()
        rig.animation_data.action = None
        looks_at(rig, own)
        self.room.collection.objects.link(rig)
        self.layer, self.bones = self.room.view_layers[0], rig.pose.bones
        self.rest = {b.name: rigid(b.matrix_local) for b in rig.data.bones}
        self.ringed = {p.name for p in self.bones if any(c.type == "ARMATURE" and c.targets[0].subtarget == "Root" for c in p.constraints)}
        depth = {b.name: len(b.parent_recursive) for b in rig.data.bones}
        self.game = sorted((n for n in now["facts"]["names"] if n in self.bones), key=depth.get)
        self.keyed = ["Root"] + [c for line in LINES for c, _ in line] + [c for c, _ in POLES] + self.game
        self.keys = {n: ([], []) for n in self.keyed}

    def away(self):
        bpy.data.objects.remove(self.rig)
        bpy.data.scenes.remove(self.room)

    def through(self, player, first, last):
        """Where every bone is through the stretch, before the helpers are on."""
        helpers(self.rig, False)
        found = []
        for frame in range(first, last + 1):
            pose(self.rig, player, frame - 1)
            self.layer.update()
            found.append({n: rigid(self.bones[n].matrix) for n in self.game})
        helpers(self.rig, True)
        return found

    def key(self, stands):
        """The handles and the game's own bones where one frame has them."""
        bones, rest = self.bones, self.rest
        moved = {n: stands[n] @ rest[n].inverted() for n in self.game}
        for n in self.keyed:
            bones[n].matrix_basis = Matrix()
        hips = stands["b_pelvis"].to_translation()
        ring = Matrix.Translation((hips.x, hips.y, now["ground"]))
        bones["Root"].matrix = ring @ rest["Root"]
        self.layer.update()
        for line in LINES:
            for control, bone in line:
                place = moved[bone] @ rest[control]
                bones[control].matrix = ring.inverted() @ place if control in self.ringed else place
            self.layer.update()
        for control, limb in POLES:
            self.point(control, limb, stands, moved)
        self.layer.update()
        for n in self.game:
            self.correct(n, stands)
        for n in self.keyed:
            self.keep(n)

    def point(self, control, limb, stands, moved):
        """A knee's or an elbow's own handle: on the side the joint bends to, as far off as at rest."""
        A, B, C = (stands[n].to_translation() for n in limb)
        ra, rb, rc = (self.rest[n].to_translation() for n in limb)
        line, held = C - A, rc - ra
        middle, before = A + line * ((B - A).dot(line) / line.length_squared), ra + held * ((rb - ra).dot(held) / held.length_squared)
        side, far = B - middle, (self.rest[control].to_translation() - before).length
        if side.length >= 0.02:
            place = moved[limb[0]] @ self.rest[control]
            place.translation = middle + side.normalized() * far
            self.bones[control].matrix = place

    def correct(self, n, stands):
        """What the handles cannot carry, on the game's own bone."""
        bone, parent = self.rig.data.bones[n], self.rig.data.bones[n].parent
        base, hung = Matrix(), Matrix()
        if parent:
            base = stands[parent.name] if parent.name in stands else rigid(self.bones[parent.name].matrix)
            hung = parent.matrix_local.inverted()
        local = (base @ hung @ bone.matrix_local).inverted() @ stands[n]
        self.bones[n].location, self.bones[n].rotation_quaternion = local.to_translation(), local.to_quaternion()

    def keep(self, n):
        bone, (places, turns) = self.bones[n], self.keys[n]
        places.append(tuple(bone.location))
        if bone.rotation_mode != "QUATERNION":
            turns.append(tuple(bone.rotation_euler))
            return
        q = bone.rotation_quaternion.copy()
        if turns and q.dot(type(q)(turns[-1])) < 0:
            q.negate()
        turns.append(tuple(q))

    def write(self, first, last):
        """The stretch as an action of the player's own rig."""
        own = self.own
        action = bpy.data.actions.new(f"{own.name} {first}-{last}")
        action.use_fake_user = True
        (own.animation_data or own.animation_data_create()).action = action

        def curve(path, index, values, group, flat):
            made = action.fcurve_ensure_for_datablock(own, path, index=index, group_name=group)
            made.keyframe_points.add(len(values))
            made.keyframe_points.foreach_set("co", numpy.stack([numpy.arange(first, first + len(values)), values], axis=1).ravel())
            made.keyframe_points.foreach_set("interpolation", [0 if flat else 1] * len(values))
            made.update()

        for n in self.keyed:
            turn = "rotation_quaternion" if self.bones[n].rotation_mode == "QUATERNION" else "rotation_euler"
            for what, values in zip(("location", turn), map(flat_runs, self.keys[n])):
                for k in range(values.shape[1]):
                    curve(own.pose.bones[n].path_from_id(what), k, values[:, k], n, False)
        for limb in LIMBS:
            curve(f'pose.bones["Root"]["{limb}"]', 0, numpy.zeros(1), "Root", True)
        return action


def make_editable(player, first, last, tell=lambda share: None):
    """Keys a stretch of a player's movement on the rig's handles, and what they cannot carry on the game's own bones."""
    own = rig_of(player)[0]
    keying = Keying(own)
    try:
        for done, stands in enumerate(keying.through(player, first, last), 1):
            keying.key(stands)
            tell(done / (last - first + 1))
        action = keying.write(first, last)
    finally:
        keying.away()
    known = json.loads(own.get("stretches", "{}"))
    known[action.name] = [first, last]
    own["stretches"] = json.dumps(known)
    return action


# Light of one's own: (the sun's way round and height in degrees, its strength and colour, the sky's strength)
LIGHTS = {
    "DAY": (210.0, 55.0, 4.0, (1.0, 0.95, 0.87), 0.25),
    "SUNSET": (285.0, 7.0, 4.0, (1.0, 0.5, 0.22), 0.25),
    "NIGHT": (210.0, 50.0, 1.1, (0.5, 0.65, 1.0), 0.03),
}


def switches():
    """The one value in each of the three places the light is worked out that says whose it is."""
    trees = [bpy.data.node_groups.get("baked light"), bpy.data.node_groups.get("distance haze"), bpy.context.scene.world and bpy.context.scene.world.node_tree]
    return [t.nodes["own light"].outputs[0] for t in trees if t and "own light" in t.nodes]


def relight(scene, _context=None):
    sun, own = bpy.data.objects.get("sun"), scene.match_light != "GAME"
    if not sun or "game sun" not in scene:
        return
    for value in switches():
        value.default_value = 1.0 if own else 0.0
    for material in bpy.data.materials:
        # The water gives off its own light: by one's own sun and sky as much as they are
        if material.node_tree and "own share" in material.node_tree.nodes:
            material.node_tree.nodes["own share"].outputs[0].default_value = (
                min(1.0, (scene.match_sun_power * math.sin(math.radians(scene.match_sun_height)) + 4 * scene.match_sky_power) / 4) if own else 1.0
            )
    if not own:
        game = list(scene["game sun"])
        sun.rotation_quaternion, sun.data.energy, sun.data.color, sun.data.specular_factor, sun.data.angle = (
            Quaternion(game[:4]),
            game[4],
            game[5:8],
            game[8],
            game[9],
        )
        return
    turn, height = math.radians(scene.match_sun_turn), math.radians(scene.match_sun_height)
    # The lamp shines along its -z: turned so its +z points at the sun
    sun.rotation_quaternion = Euler((0.0, math.pi / 2 - height, turn)).to_quaternion()
    sun.data.energy, sun.data.color, sun.data.specular_factor = scene.match_sun_power, scene.match_sun_colour, 1.0
    nodes = scene.world.node_tree.nodes
    nodes["own sky"].sun_elevation, nodes["own sky"].sun_rotation = height, math.pi / 2 - turn
    nodes["own sky strength"].inputs["Scale"].default_value = scene.match_sky_power


def pick_light(scene, context):
    if scene.match_light in LIGHTS:
        turn, height, power, colour, sky = LIGHTS[scene.match_light]
        scene.match_sun_turn, scene.match_sun_height, scene.match_sun_power, scene.match_sun_colour, scene.match_sky_power = turn, height, power, colour, sky
    relight(scene, context)


def match_time(frame):
    seconds = max(0, frame - 1) // 30
    return f"{seconds // 60}:{seconds % 60:02d}"


class MATCH_OT_editable(bpy.types.Operator):
    """Put this stretch of the Spartan's movement on the rig's handles, ready to change"""

    bl_idname, bl_label, bl_options = "match.make_editable", "Make editable", {"REGISTER", "UNDO"}

    def execute(self, context):
        scene = context.scene
        player, first, last = int(scene.match_player), max(1, scene.match_from), min(now["facts"]["total"], scene.match_to)
        rig = rig_of(player)[0]
        if last <= first:
            self.report({"ERROR"}, "The stretch ends before it starts")
            return {"CANCELLED"}
        if any(first <= b and a <= last for a, b in json.loads(rig.get("stretches", "{}")).values()):
            self.report({"ERROR"}, "Part of this stretch is editable already")
            return {"CANCELLED"}
        context.window_manager.progress_begin(0, 1)
        make_editable(player, first, last, context.window_manager.progress_update)
        context.window_manager.progress_end()
        scene.frame_set(first)
        for o in context.selected_objects:
            o.select_set(False)
        rig.select_set(True)
        context.view_layer.objects.active = rig
        self.report({"INFO"}, f"{rig.name}: {match_time(first)} to {match_time(last)} can be changed in Pose Mode")
        return {"FINISHED"}


class MATCH_OT_here(bpy.types.Operator):
    """Take the frame you are at"""

    bl_idname, bl_label = "match.here", "Here"
    which: bpy.props.StringProperty()

    def execute(self, context):
        setattr(context.scene, self.which, context.scene.frame_current)
        return {"FINISHED"}


class MATCH_OT_camera(bpy.types.Operator):
    """See the match through this camera of the Spartan you picked"""

    bl_idname, bl_label = "match.camera", "See through"
    which: bpy.props.StringProperty()

    def execute(self, context):
        camera = bpy.data.objects.get(f"{self.which} {rig_of(int(context.scene.match_player))[0].name}")
        if not camera:
            return {"CANCELLED"}
        context.scene.camera = camera
        if context.space_data and context.space_data.type == "VIEW_3D":
            context.space_data.region_3d.view_perspective = "CAMERA"
        return {"FINISHED"}


class MATCH_OT_spots(bpy.types.Operator):
    """Mark the goals, corners, lanes and where players spawn, or hide the marks. They are never in a picture"""

    bl_idname, bl_label = "match.spots", "Show the spots"

    def execute(self, context):
        spots = bpy.data.collections["Spots"]
        spots.hide_viewport = not spots.hide_viewport
        return {"FINISHED"}


class MATCH_OT_map(bpy.types.Operator):
    """Leave the map out of the view, or bring it back: the match plays smoother without it. Pictures and videos have it either way"""

    bl_idname, bl_label = "match.map", "Hide the map"

    def execute(self, context):
        hidden = [o for o in bpy.data.objects if MAP_HIDDEN in o]
        for o in hidden:
            o.hide_viewport = False
            del o[MAP_HIDDEN]
        if not hidden:
            for o in bpy.data.objects:
                if o.type == "MESH" and "match" not in o and not o.hide_viewport:
                    o.hide_viewport = True
                    o[MAP_HIDDEN] = True
        context.scene[MAP_HIDDEN] = not hidden
        return {"FINISHED"}


class MATCH_PT_panel(bpy.types.Panel):
    bl_idname, bl_label, bl_space_type, bl_region_type, bl_category = "MATCH_PT_panel", "Match", "VIEW_3D", "UI", "Match"

    @classmethod
    def poll(cls, context):
        return STORE in bpy.data.collections and bool(now)

    def draw(self, context):
        scene, box = context.scene, self.layout
        box.label(text=f"{match_time(scene.frame_current)} of {match_time(now['facts']['total'])}")
        row = box.row(align=True)
        row.operator("screen.marker_jump", text="Previous kill").next = False
        row.operator("screen.marker_jump", text="Next kill").next = True
        box.operator("match.map", text="Show the map" if scene.get(MAP_HIDDEN) else "Hide the map")
        box.separator()
        box.prop(scene, "match_player")
        row = box.row(align=True)
        for which, name in (("Follow", "Follow"), ("Behind helmet", "Helmet"), ("Visor", "Visor"), ("First person", "Eyes")):
            row.operator("match.camera", text=name).which = which
        for which in ("match_from", "match_to"):
            row = box.row(align=True)
            row.prop(scene, which)
            row.operator("match.here").which = which
        box.operator("match.make_editable", icon="ARMATURE_DATA")
        for name in json.loads(rig_of(int(scene.match_player))[0].get("stretches", "{}")):
            box.label(text=f"Editable: {name}")
        box.separator()
        box.prop(scene, "match_light")
        if scene.match_light != "GAME":
            for which in ("match_sun_turn", "match_sun_height", "match_sun_power", "match_sun_colour", "match_sky_power"):
                box.prop(scene, which)
        elif "auto brightness" in scene:
            box.prop(scene, '["auto brightness"]', text="Brighten dark views, as the game does")
        if "Spots" in bpy.data.collections:
            box.operator("match.spots", text="Show the spots" if bpy.data.collections["Spots"].hide_viewport else "Hide the spots")


def players(_self, _context):
    names = now.get("choices")
    if names is None and now:
        names = now["choices"] = [(str(k), rig_of(k)[0].name, "") for k in range(now["players"])]
    return names or [("0", "-", "")]


CLASSES = (MATCH_OT_editable, MATCH_OT_here, MATCH_OT_camera, MATCH_OT_spots, MATCH_OT_map, MATCH_PT_panel)


def register():
    for handler, own in ((bpy.app.handlers.frame_change_pre, on_frame), (bpy.app.handlers.load_post, on_load)):
        for old in [h for h in handler if h.__name__ == own.__name__]:
            handler.remove(old)
        handler.append(own)
    for made in CLASSES:
        if hasattr(bpy.types, made.__name__):
            bpy.utils.unregister_class(getattr(bpy.types, made.__name__))
        bpy.utils.register_class(made)
    bpy.types.Scene.match_player = bpy.props.EnumProperty(name="Spartan", items=players)
    bpy.types.Scene.match_light = bpy.props.EnumProperty(
        name="Light",
        items=[("GAME", "The game's", "As the map is lit in the game"), ("DAY", "Day", ""), ("SUNSET", "Sunset", ""), ("NIGHT", "Night", "")],
        update=pick_light,
    )
    bpy.types.Scene.match_sun_turn = bpy.props.FloatProperty(name="Sun, way round", default=210, min=0, max=360, update=relight)
    bpy.types.Scene.match_sun_height = bpy.props.FloatProperty(name="Sun, height", default=55, min=0, max=90, update=relight)
    bpy.types.Scene.match_sun_power = bpy.props.FloatProperty(name="Sun, strength", default=4, min=0, max=30, update=relight)
    bpy.types.Scene.match_sun_colour = bpy.props.FloatVectorProperty(name="Sun, color", subtype="COLOR", default=(1, 0.95, 0.87), min=0, max=1, update=relight)
    bpy.types.Scene.match_sky_power = bpy.props.FloatProperty(name="Sky, strength", default=0.25, min=0, max=5, update=relight)
    bpy.types.Scene.match_from = bpy.props.IntProperty(name="From frame", default=1, min=1)
    bpy.types.Scene.match_to = bpy.props.IntProperty(name="To frame", default=300, min=1)


register()
if STORE in bpy.data.collections:
    show(bpy.context.scene)
