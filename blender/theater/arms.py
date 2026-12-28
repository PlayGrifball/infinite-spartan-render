"""arms.py: every Spartan's own first-person arms into the file, the game's clips that move them, and a camera at their eyes (match_play.py, arms())."""

import json
import lzma
import math
import struct
from pathlib import Path

import bpy
import numpy

import probelight
from nodemath import Nodes
from theater.job import JOB, MATCH, told

s, layer = bpy.context.scene, bpy.context.view_layer
store = bpy.data.collections["Match movement"]


def opened(path):
    glb = Path(path).read_bytes()
    n = struct.unpack("<I", glb[12:16])[0]
    return json.loads(glb[20 : 20 + n]), glb[20 + n + 8 :]


def read(doc, body, index):
    a = doc["accessors"][index]
    view = doc["bufferViews"][a["bufferView"]]
    width = {"SCALAR": 1, "VEC3": 3, "VEC4": 4, "MAT4": 16}[a["type"]]
    kind = {5126: numpy.float32, 5122: numpy.int16}[a["componentType"]]
    assert view.get("byteStride", width * numpy.dtype(kind).itemsize) == width * numpy.dtype(kind).itemsize
    got = numpy.frombuffer(body, kind, a["count"] * width, view.get("byteOffset", 0) + a.get("byteOffset", 0)).reshape(-1, width).astype(float)
    return numpy.maximum(got / 32767, -1) if kind is numpy.int16 else got


def tree(doc):
    parents = {c: i for i, n in enumerate(doc["nodes"]) for c in n.get("children", ())}
    return parents


# The bones in the arms' order, each after the one it hangs from
doc, body = opened(f"{JOB}/fp-{MATCH['players'][0]['id']}.glb")
parents, order = tree(doc), []


def walk(i):
    if doc["nodes"][i].get("extras") or "mesh" in doc["nodes"][i]:
        return
    order.append(i)
    for c in doc["nodes"][i].get("children", ()):
        walk(c)


top = next(i for i, n in enumerate(doc["nodes"]) if n["name"] == "spartan_fp_Armature")
walk(top)
NODES = [doc["nodes"][i]["name"] for i in order]
PARENTS = [order.index(parents[i]) if parents.get(i) in order else -1 for i in order]
facts = told("arms/facts.json")


def quats(a, b, t):
    d = (a * b).sum(-1, keepdims=True)
    b = numpy.where(d < 0, -b, b)
    w = numpy.arccos(numpy.clip(numpy.abs(d), 0, 1))
    z = numpy.sin(w)
    near = z < 1e-6
    z = numpy.where(near, 1, z)
    q = numpy.where(near, 1 - t, numpy.sin((1 - t) * w) / z) * a + numpy.where(near, t, numpy.sin(t * w) / z) * b
    return q / numpy.linalg.norm(q, axis=-1, keepdims=True)


def clip(doc, body, animation, seconds):
    count = max(1, round(seconds * 30) + 1)
    at = numpy.arange(count) / 30
    turns, places, has = (
        numpy.tile(numpy.float32((0, 0, 0, 1)), (count, len(NODES), 1)),
        numpy.zeros((count, len(NODES), 3), numpy.float32),
        numpy.zeros((2, len(NODES)), numpy.uint8),
    )
    for c in animation["channels"]:
        name, path = doc["nodes"][c["target"]["node"]]["name"], c["target"]["path"]
        if name not in NODES or path not in ("rotation", "translation"):
            continue
        b, sampler = NODES.index(name), animation["samplers"][c["sampler"]]
        keys, values = read(doc, body, sampler["input"])[:, 0], read(doc, body, sampler["output"])
        i = numpy.clip(numpy.searchsorted(keys, at, side="right") - 1, 0, max(len(keys) - 2, 0))
        j = numpy.minimum(i + 1, len(keys) - 1)
        t = numpy.clip(numpy.where(keys[j] > keys[i], (at - keys[i]) / numpy.maximum(keys[j] - keys[i], 1e-9), 0), 0, 1)[:, None]
        if path == "rotation":
            turns[:, b], has[0, b] = quats(values[i], values[j], t), 1
        else:
            places[:, b], has[1, b] = values[i] + (values[j] - values[i]) * t, 1
    return turns, places, has


keys, blob = [], b""
for weapon in ("hammer", "sword", "ball"):
    cd, cb = opened(f"{JOB}/fpclips-{weapon}.glb")
    for a in cd["animations"]:
        name = f"{weapon}:{a['name']}"
        if name not in facts["clips"] and a["name"] not in ("hold", "rest"):
            continue
        turns, places, has = clip(cd, cb, a, a["extras"]["duration"])
        keys.append((name, len(turns)))
        blob += turns.astype(numpy.float32).tobytes() + places.astype(numpy.float32).tobytes() + has.tobytes()
facts.update(nodes=NODES, parents=PARENTS, keys=keys)
eyes = numpy.fromfile(f"{JOB}/arms/places.bin", numpy.int32).reshape(-1, 5 * len(MATCH["players"]))
for name, raw in (
    ("arms_facts", json.dumps(facts).encode()),
    ("arms_rows", Path(f"{JOB}/arms/rows.bin").read_bytes()),
    ("arms_places", numpy.diff(eyes, axis=0, prepend=0).astype(numpy.int32).tobytes()),
    ("arms_clips", blob),
):
    if name in store:
        del store[name]
    store[name] = small = lzma.compress(raw)
    assert bytes(store[name]) == small
    print("ARMS kept", name, len(small), flush=True)

blades = {key: bpy.data.materials.get(f"energy sword {key}") for key in ("-516629453", "-281267878", "-689489181")}
print("ARMS blades", blades, flush=True)
baked = bpy.data.node_groups["baked light"]
if "Arms" in bpy.data.collections:
    for o in list(bpy.data.collections["Arms"].objects):
        bpy.data.objects.remove(o)
    bpy.data.collections.remove(bpy.data.collections["Arms"])
group = bpy.data.collections.new("Arms")
s.collection.children.link(group)
for player in MATCH["players"]:
    k, user, name = player["k"], player["id"], player["name"]
    raw = Path(f"{JOB}/fp-{user}.glb").read_bytes()
    n = struct.unpack("<I", raw[12:16])[0]
    doc, body = opened(f"{JOB}/fp-{user}.glb")
    order_here = {node["name"]: i for i, node in enumerate(doc["nodes"])}
    # The weapons come at no size, to be shown when they are held
    for node in doc["nodes"]:
        if (node.get("extras") or {}).get("weapon"):
            node.pop("scale", None)
    text = json.dumps(doc).encode()
    text += b" " * (-len(text) % 4)
    rest = raw[20 + n :]
    Path(f"{JOB}/arms/now.glb").write_bytes(raw[:8] + struct.pack("<I", 20 + len(text) + len(rest)) + struct.pack("<I", len(text)) + raw[16:20] + text + rest)
    before, had = set(bpy.data.objects), set(bpy.data.materials)
    bpy.ops.import_scene.gltf(filepath=f"{JOB}/arms/now.glb")
    came = [o for o in bpy.data.objects if o not in before]
    rig = next(o for o in came if o.type == "ARMATURE")
    for o in came:
        for c in list(o.users_collection):
            c.objects.unlink(o)
        if o.type not in ("MESH", "ARMATURE", "EMPTY"):
            bpy.data.objects.remove(o)
            continue
        group.objects.link(o)
        o.animation_data_clear()
    for o in [o for o in group.objects if o.name.startswith("Icosphere")]:
        bpy.data.objects.remove(o)
    came = [o for o in group.objects if o not in before]
    layer.update()
    skin = doc["skins"][0]
    inverse = {doc["nodes"][j]["name"]: m.reshape(4, 4).T for j, m in zip(skin["joints"], read(doc, body, skin["inverseBindMatrices"]))}
    nodes = [doc["nodes"][order_here[b]] for b in NODES]
    rig["arms rest"] = [
        float(v) for node in nodes for v in (*node.get("rotation", (0, 0, 0, 1)), *node.get("translation", (0, 0, 0)), *node.get("scale", (1, 1, 1)))
    ]
    rig["arms place"] = [float(v) for row in rig.matrix_world for v in row]
    rig["arms inverse"] = [float(v) for b in NODES for v in inverse.get(b, numpy.eye(4)).ravel()]
    rig.name = f"First person arms {name}"
    for p in rig.pose.bones:
        p.rotation_mode = "QUATERNION"
    if k == 0:
        print(
            "ARMS",
            [(o.name, o.type, o.parent and o.parent.name, o.parent_type, o.parent_bone) for o in came],
            "place",
            [round(v, 3) for v in rig["arms place"]],
            "missing",
            [b.name for b in rig.pose.bones if b.name not in NODES or b.name not in inverse],
            flush=True,
        )
    for o in came:
        up, weapon = o, ""
        while up and up.type != "ARMATURE":
            weapon = up.get("weapon", weapon) or weapon
            up = up.parent
        if o.type != "MESH":
            if o is rig:
                o["match"] = f"arms:{k}:"
            continue
        o["match"], o.visible_shadow = f"arms:{k}:{weapon}", False
        for slot in o.material_slots:
            blade = blades.get(slot.material.name.split(".")[0])
            if blade:
                slot.material = blade
    for material in {m.material for o in came if o.type == "MESH" for m in o.material_slots if m.material} - had:
        for shader in [n for n in material.node_tree.nodes if n.type == "BSDF_PRINCIPLED"]:
            m = Nodes(material.node_tree)
            lit = m.node("ShaderNodeGroup")
            lit.node_tree = baked
            probelight.tell(m, shader, lit)
            probelight.take(m, shader, lit)
            material.node_tree.links.new(lit.outputs["Metal"], shader.inputs["Metallic"])
    rig.hide_viewport = rig.hide_render = False
    old = bpy.data.objects.get(f"First person {name}")
    if old:
        bpy.data.objects.remove(old)
    camera = bpy.data.objects.new(f"First person {name}", bpy.data.cameras.new(f"First person {name}"))
    bpy.data.collections["Cameras"].objects.link(camera)
    camera["eyes of"], camera.rotation_mode = k, "QUATERNION"
    camera.data.sensor_fit, camera.data.angle, camera.data.clip_start, camera.data.clip_end = "HORIZONTAL", math.radians(78), 0.004, 50000
    print("ARMS of", name, len(came), flush=True)
world = bpy.data.objects["Ball"]
holder = bpy.data.objects.new("Ball in the hand", None)
group.objects.link(holder)
holder["match"], holder.rotation_mode = "armsballholder:0", "QUATERNION"
layer.update()
for o in [o for o in bpy.data.objects if o.get("match") == "ball:0" and o.type == "MESH"]:
    copy = bpy.data.objects.new("Ball in the hand", o.data)
    group.objects.link(copy)
    copy.parent, copy["match"], copy.visible_shadow = holder, "armsball:0", False
    copy.matrix_local = world.matrix_world.inverted() @ o.matrix_world
