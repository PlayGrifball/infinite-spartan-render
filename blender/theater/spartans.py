"""spartans.py: every Spartan of the match on Purplmunkii's control rig (purp.blend, from Ekur), what they hold and carry, the ball, the cameras, the kills on the timeline,
and the packed movement (pack.py) that match_play.py plays."""

import itertools
import json
import lzma
import math
import struct
import time
from pathlib import Path

import bpy
import numpy
from mathutils import Matrix, Quaternion, Vector

import probelight
from nodemath import Nodes
from theater.job import FLOOR, JOB, MATCH, RIG, UNIT, told

SWORD = "Energy Sword"
# The hammer's and the sword's meshes in a full model, by their model's id; and the sword's handle, which is what shows of a stowed one
WEAPONS = {"Gravity Hammer": "-1920253304", SWORD: "765117097"}
HANDLE = "765117097_1120495519_1216764162"
# Where a weapon is carried that is not in the hands (Grif's replayStowed.ts): its bone, the body's marker and the weapon's own, each a place and a turn (x, y, z, w)
STOWED = {
    SWORD: ("b_r_thigh", ((0.04379, 0.04691, -0.00195), (0.00272, 0.00464, 0.7266, 0.68704)), ((-0.00116, 0.01086, -0.00186), (0, 0, 0, 1))),
    "Gravity Hammer": (
        "b_torso",
        ((-0.08218, -0.01305, 0.02919), (0.66745, 0.69752, -0.1728, 0.19522)),
        ((0.00005, -0.00276, 0.09506), (-0.44532, 0.10113, -0.88932, 0.02387)),
    ),
}
# ... and the Thruster (replayThruster.ts)
THRUSTER = ("b_pelvis", ((-0.0529, 0.0301, 0.0009), (-0.59437, -0.38304, 0.38304, 0.59437)))
AXES = numpy.array([[1, 0, 0, 0], [0, 0, -1, 0], [0, 1, 0, 0], [0, 0, 0, 1]], float)
scene, layer = bpy.context.scene, bpy.context.view_layer
stats = {}


def opened(path):
    glb = Path(path).read_bytes()
    n = struct.unpack("<I", glb[12:16])[0]
    return json.loads(glb[20 : 20 + n]), glb[20 + n + 8 :]


def bind_places(path):
    """{bone: where it stands at rest, 4 x 4, in the GLB's axes}."""
    doc, body = opened(path)
    skin = max(doc["skins"], key=lambda s: len(s["joints"]))
    accessor = doc["accessors"][skin["inverseBindMatrices"]]
    at = doc["bufferViews"][accessor["bufferView"]].get("byteOffset", 0) + accessor.get("byteOffset", 0)
    inverse = numpy.frombuffer(body, numpy.float32, accessor["count"] * 16, at).reshape(-1, 4, 4).transpose(0, 2, 1).astype(float)
    return {doc["nodes"][j]["name"]: numpy.linalg.inv(m) for j, m in zip(skin["joints"], inverse)}


def marker(place, turn):
    x, y, z, w = turn
    return numpy.array(Matrix.LocRotScale(Vector(place), Quaternion((w, x, y, z)).normalized(), (1, 1, 1)))


def in_the_hand(path):
    """{weapon: where it is held, 4 x 4, from the grip's bone}: a light model says it for each."""
    held = {}
    for node in opened(path)[0]["nodes"]:
        weapon = (node.get("extras") or {}).get("weapon")
        if weapon:
            held[weapon] = marker(node["translation"], node["rotation"])
    return held


def light(materials):
    """The map's own light on what comes in: its shade is baked for whatever stands there, and there is no lamp for it."""
    for material in materials:
        for shader in [n for n in material.node_tree.nodes if n.type == "BSDF_PRINCIPLED"]:
            m = Nodes(material.node_tree)
            lit = m.node("ShaderNodeGroup")
            lit.node_tree = bpy.data.node_groups[probelight.NAME]
            probelight.tell(m, shader, lit)
            probelight.take(m, shader, lit)


def worn(objects):
    return {s.material for o in objects for s in getattr(o, "material_slots", ()) if s.material}


def control_rig(name):
    """Purplmunkii's rig for one player: arms and legs turned joint by joint, its handles shown."""
    with bpy.data.libraries.load(RIG) as (there, here):
        here.objects = list(there.objects)
    rig = next(o for o in here.objects if o and o.type == "ARMATURE")
    rig.name = name
    for limb in ("Arm.L", "Arm.R", "Leg.L", "Leg.R"):
        rig.pose.bones["Root"][f"{limb} FK/IK"], rig.pose.bones["Root"][f"{limb} Prosthetic"] = 0.0, True
    for bone in rig.pose.bones:
        if bone.name in FACTS["names"]:
            bone.rotation_mode = "QUATERNION"
    for group in rig.data.collections_all:
        group.is_visible = group.name.startswith(("IK", "FK")) or group.name == "Credits"
    return rig


def imported(path):
    """What a GLB has, without its clips and with nothing in any collection yet."""
    objects, actions = set(bpy.data.objects), set(bpy.data.actions)
    bpy.ops.import_scene.gltf(filepath=path)
    came = [o for o in bpy.data.objects if o not in objects]
    for o in came:
        o.animation_data_clear()
        for c in list(o.users_collection):
            c.objects.unlink(o)
    for action in set(bpy.data.actions) - actions:
        bpy.data.actions.remove(action)
    return came


def hang(o, rig, bone, place):
    """An object from a rig's bone, standing at `place` when the rig is at rest (which it has to be)."""
    o.parent, o.parent_type, o.parent_bone = rig, "BONE", bone
    layer.update()
    o.matrix_world = Matrix(place.tolist())


def sorted_out(came, group):
    """What a full model has, into the player's collection: its skeleton, its armor's pieces, and each weapon's. What else its pose holds goes."""
    held, body = {weapon: [] for weapon in WEAPONS}, []
    for o in came:
        weapon = next((w for w, i in WEAPONS.items() if o.type == "MESH" and o.name.startswith(i)), None)
        in_hand = o.type == "MESH" and o.parent_type == "BONE" and o.parent_bone == "b_r_grip"
        if o.type not in ("MESH", "ARMATURE", "EMPTY") or o.name.startswith("Icosphere") or in_hand and not weapon:
            bpy.data.objects.remove(o)
            continue
        group.objects.link(o)
        if o.type == "MESH":
            (held[weapon] if weapon else body).append(o)
    return max((o for o in group.objects if o.type == "ARMATURE"), key=lambda o: len(o.data.bones)), body, held


def take_over(rig, armature, group):
    """The control rig in the place of the game's bare skeleton. At rest the two are bone on bone: what hangs from the one hangs from the other the same."""
    for o in [o for o in bpy.data.objects if o.parent is armature]:
        world, bone = o.matrix_world.copy(), o.parent_bone if o.parent_type == "BONE" else ""
        o.parent, o.parent_type = rig, "BONE" if bone else "OBJECT"
        if bone:
            o.parent_bone = bone
        layer.update()
        o.matrix_world = world
    for modifier in (m for o in group.objects for m in o.modifiers if m.type == "ARMATURE" and m.object is armature):
        modifier.object = rig
    bpy.data.objects.remove(armature)


def arm(player, rig, group, weapon, parts, rests, grip):
    """A weapon in the hand, and its copies: where it is carried on the body, and one that goes its own way once it is let go of."""
    k, name = player["k"], player["name"]
    bone, on_body, anchor = STOWED[weapon]
    for o in parts:
        hang(o, rig, "b_r_grip", AXES @ rests["b_r_grip"] @ grip @ AXES.T)
        o["match"] = f"held:{k}:{weapon}"
        loose = bpy.data.objects.new(f"{name}: {weapon}, dropped", o.data)
        group.objects.link(loose)
        loose.rotation_mode, loose.scale, loose["match"] = "QUATERNION", (UNIT,) * 3, f"loose:{k}:{weapon}"
        if weapon == SWORD and not o.name.startswith(HANDLE):
            continue
        carried = bpy.data.objects.new(f"{name}: {weapon}, stowed", o.data)
        group.objects.link(carried)
        # The game's axes are Blender's own (z up): AXES takes the file's to them and back
        hang(carried, rig, bone, AXES @ rests[bone] @ marker(*on_body) @ numpy.linalg.inv(marker(*anchor)) @ AXES @ AXES.T)
        carried["match"] = f"stowed:{k}:{weapon}"


def add(player):
    k, name = player["k"], player["name"]
    path, lite = (f"{JOB}/{size}-{player['id']}.glb" for size in ("full", "lite"))
    group = bpy.data.collections.new(name)
    PLAYERS.children.link(group)
    armature, body, held = sorted_out(imported(path), group)
    for pose in armature.pose.bones:
        pose.matrix_basis = Matrix()
    armature.data.pose_position = "REST"
    layer.update()
    rests, grips = bind_places(path), in_the_hand(lite)
    light(worn(itertools.chain(body, *held.values())))
    rig = control_rig(name)
    group.objects.link(rig)
    rig.data.pose_position = "REST"
    layer.update()
    take_over(rig, armature, group)
    rig["match"], rig.show_in_front = f"rig:{k}", True
    if thruster:
        o = bpy.data.objects.new(f"{name}: Thruster", thruster)
        group.objects.link(o)
        hang(o, rig, THRUSTER[0], AXES @ rests[THRUSTER[0]] @ marker(*THRUSTER[1]) @ AXES @ AXES.T)
        body.append(o)
    for o in body:
        o["match"] = f"body:{k}"
    for weapon, parts in ((w, p) for w, p in held.items() if w in grips):
        arm(player, rig, group, weapon, parts, rests, grips[weapon])
    helmet_cameras(rig, name)
    rig.data.pose_position = "POSE"
    print("SPARTAN", k, "body", len(body), {w: len(p) for w, p in held.items()}, flush=True)


def camera(name, degrees, near=0.1):
    made = bpy.data.objects.new(name, bpy.data.cameras.new(name))
    CAMERAS.objects.link(made)
    made.data.angle, made.data.clip_start, made.data.clip_end, made.rotation_mode = math.radians(degrees), near, 50000, "QUATERNION"
    return made


def helmet_cameras(rig, name):
    """At rest a Spartan looks along +x. These hang from the head, so they go where it looks, in a stretch that was changed as well."""
    points = [o.matrix_world @ v.co for o in rig.children if o.type == "MESH" and o.name.startswith("helmet") for v in o.data.vertices]
    if not points:
        head = rig.matrix_world @ rig.data.bones["b_head"].head_local
        points = [head + Vector((x, y, z)) for x in (-0.15, 0.15) for y in (-0.12, 0.12) for z in (0, 0.3)]
    helmet = numpy.array(points)
    low, high = helmet.min(axis=0), helmet.max(axis=0)
    eyes = low[2] + 0.45 * (high[2] - low[2])
    for kind, place, down in (("Visor", (high[0] + 0.015, 0, eyes), 0.0), ("Behind helmet", (low[0] - 0.42, 0, high[2] + 0.1), 0.12)):
        made = camera(f"{kind} {name}", 78, 0.02)
        hang(made, rig, "b_head", numpy.array(Matrix.LocRotScale(Vector(place), Vector((1, 0, -down)).to_track_quat("-Z", "Y"), (1, 1, 1))))


def smooth(values, width):
    """A track without its shakes: the mean of what is within some frames of each."""
    bell = numpy.exp(-0.5 * (numpy.arange(-3 * width, 3 * width + 1) / width) ** 2)
    held = numpy.pad(values, ((3 * width, 3 * width), (0, 0)), mode="edge")
    return numpy.stack([numpy.convolve(held[:, k], bell / bell.sum(), mode="valid") for k in range(values.shape[1])], axis=1)


def follow(k, name, every=6):
    """A camera behind the way a player goes, a little over them; while they are down, where they were last."""
    made, total = camera(f"Follow {name}", 70), FACTS["total"]
    on = numpy.array([bool(r[1][k][0]) for r in FACTS["rows"]])
    track = DATA[f"{k}_hips"].astype(float)[numpy.maximum.accumulate(numpy.where(on, numpy.arange(total), 0))]
    middle, way = smooth(track, 4), smooth(numpy.gradient(track, axis=0).clip(-0.6, 0.6) * (1, 1, 0), 12)
    way /= numpy.maximum(numpy.linalg.norm(way, axis=1, keepdims=True), 1e-4)
    place = smooth(middle - way * 4.4, 5)
    place[:, 2] = numpy.maximum(middle[:, 2] + 1.5, FLOOR + 1.2)
    look, at = middle + way * 2.2 + (0, 0, 0.35), numpy.arange(0, total, every)
    turns = numpy.array([tuple(Vector(look[i] - place[i]).to_track_quat("-Z", "Y")) for i in at])
    turns[1:] *= numpy.cumprod(numpy.where((turns[1:] * turns[:-1]).sum(-1) < 0, -1, 1))[:, None]
    action = bpy.data.actions.new(made.name)
    made.animation_data_create().action = action
    for path, values in (("location", place[at]), ("rotation_quaternion", turns)):
        for i in range(values.shape[1]):
            curve = action.fcurve_ensure_for_datablock(made, path, index=i, group_name="Camera")
            curve.keyframe_points.add(len(at))
            curve.keyframe_points.foreach_set("co", numpy.stack([at + 1, values[:, i]], axis=1).ravel())
            curve.keyframe_points.foreach_set("interpolation", [1] * len(at))
            curve.update()


def glowing(name, colour):
    made = bpy.data.materials.new(name)
    made.use_nodes = True
    t = made.node_tree
    t.nodes.clear()
    glow, out = t.nodes.new("ShaderNodeEmission"), t.nodes.new("ShaderNodeOutputMaterial")
    glow.inputs["Color"].default_value, glow.inputs["Strength"].default_value = (*[((c + 0.055) / 1.055) ** 2.4 for c in colour], 1), 2.6
    t.links.new(glow.outputs[0], out.inputs["Surface"])
    return made


def band(name, radius, colour, what):
    """What the game draws round the ball so that one finds it (gameBallMarks.ts): match_play.py works out how wide, from the camera, each frame."""
    curve = bpy.data.curves.new(name, "CURVE")
    curve.dimensions, curve.fill_mode, curve.bevel_depth, curve.bevel_resolution = "3D", "FULL", 0.004, 1
    spline = curve.splines.new("POLY")
    spline.points.add(95)
    spline.use_cyclic_u = True
    for i, p in enumerate(spline.points):
        p.co = (radius * math.cos(i / 96 * math.tau), radius * math.sin(i / 96 * math.tau), 0, 1)
    curve.materials.append(glowing(name, colour))
    made = bpy.data.objects.new(name, curve)
    PLAYERS.objects.link(made)
    made.rotation_mode, made.visible_shadow, made["match"] = "QUATERNION", False, what


def ball():
    came = [o for o in imported(f"{JOB}/ball.glb")]
    holder = bpy.data.objects.new("Ball", None)
    PLAYERS.objects.link(holder)
    holder.rotation_mode, holder["match"] = "QUATERNION", "ballholder:0"
    for o in came:
        PLAYERS.objects.link(o)
        if o.parent is None:
            o.parent = holder
        if o.type == "MESH":
            o["match"] = "ball:0"
    light(worn(came))
    band("Ball: rim", 0.15, (0.627, 0.843, 0.922), "ballrim:0")
    band("Ball: ring", 0.79, (0.725, 0.863, 0.957), "ballring:0")


began = time.time()
DATA = numpy.load(f"{JOB}/movement.npz")
FACTS = json.loads(lzma.decompress(DATA["facts"].tobytes()))
FACTS.update(told("board.json"), floor=FLOOR, teams=[p["team"] for p in MATCH["players"]])
scene.render.fps, scene.frame_start, scene.frame_end, scene.sync_mode = 30, 1, FACTS["total"], "FRAME_DROP"
PLAYERS, CAMERAS, store = (bpy.data.collections.new(n) for n in ("Spartans", "Cameras", "Match movement"))
for c in (PLAYERS, CAMERAS, store):
    scene.collection.children.link(c)
packed = {"facts": lzma.compress(json.dumps(FACTS).encode()), "ball": lzma.compress(DATA["ball"].tobytes())}
packed.update(
    {key: DATA[key].tolist() if key.endswith(("kept", "base")) else DATA[key].tobytes() for key in DATA.files if key not in packed and not key.endswith("hips")}
)
for key, value in packed.items():
    store[key] = value
    assert not isinstance(value, bytes) or bytes(store[key]) == value, key
print("STORED", sum(len(v) for v in packed.values() if isinstance(v, bytes)), "bytes of movement", flush=True)
thruster = None
if MATCH.get("thruster"):
    came = imported(f"{JOB}/thruster.glb")
    thruster = next(o for o in came if o.type == "MESH").data
    light({m for m in thruster.materials if m})
    for o in came:
        bpy.data.objects.remove(o)
for player in MATCH["players"]:
    add(player)
    follow(player["k"], player["name"])
ball()
called = {p["k"]: p["name"] for p in MATCH["players"]}
for frame, killer, victim, *_ in told("sound/marks.json")["kills"]:
    if 1 <= frame <= FACTS["total"] and killer in called and victim in called:
        scene.timeline_markers.new(f"{called[killer]} kills {called[victim]}", frame=round(frame))
scene.camera = bpy.data.objects[f"Follow {MATCH['players'][0]['name']}"]
print("SPARTANS built", round(time.time() - began), "s", flush=True)
