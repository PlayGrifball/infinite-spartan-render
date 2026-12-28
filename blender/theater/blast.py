"""blast.py: the hammers' blasts into the file (match_blast.py plays them)."""

import json

import bpy

from nodemath import THREE, Nodes, Wire
from theater.job import FLOOR, JOB, plays, told

s = bpy.context.scene
HERE = f"{JOB}/blast"
blast, listed = told("blast/blast.json"), told("blast/list.json")
old = bpy.data.collections.get("Hammer blasts")
if old:
    for o in list(old.objects):
        bpy.data.objects.remove(o)
    bpy.data.collections.remove(old)
home = bpy.data.collections.new("Hammer blasts")
s.collection.children.link(home)
home["blast"] = json.dumps({k: v for k, v in blast.items() if k != "mesh"})
home["list"] = json.dumps(listed)
home["light strength"], home["floor"] = 420.0, FLOOR


def image(name, colour):
    i = bpy.data.images.load(f"{HERE}/{blast['pictures'][name]}", check_existing=True)
    i.colorspace_settings.name = "sRGB" if colour else "Non-Color"
    i.alpha_mode = "CHANNEL_PACKED"
    if not i.packed_file:
        i.pack()
    return i


def finish(m, material, colour, alpha):
    t = material.node_tree
    glow, clear, add, out = (m.node(k) for k in ("ShaderNodeEmission", "ShaderNodeBsdfTransparent", "ShaderNodeAddShader", "ShaderNodeOutputMaterial"))
    m.put(colour * alpha, glow.inputs["Color"])
    t.links.new(clear.outputs[0], add.inputs[0])
    t.links.new(glow.outputs[0], add.inputs[1])
    t.links.new(add.outputs[0], out.inputs["Surface"])
    material.surface_render_method, material.show_transparent_back, material.use_transparent_shadow, material.use_backface_culling = (
        "BLENDED",
        True,
        True,
        False,
    )


def new(name):
    material = bpy.data.materials.new(name)
    material.use_nodes = True
    material.node_tree.nodes.clear()
    return material, Nodes(material.node_tree)


def tex(m, name, colour, x, y, repeat):
    n = m.node("ShaderNodeTexImage", image=image(name, colour), extension="REPEAT" if repeat else "EXTEND")
    m.put(m.join(x, 1.0 - y, 0.0), n.inputs["Vector"])
    return Wire(m, n.outputs["Color"], THREE)


# The wave: its own numbers are in the object's color
wave, m = new("hammer wave")
own = m.node("ShaderNodeObjectInfo")
part = Wire(m, own.outputs["Color"], THREE)
age, solid, seconds = (m.part(part, i) for i in range(3))
place = Wire(m, m.node("ShaderNodeUVMap").outputs[0], THREE)
u, v = m.part(place, 0), m.part(place, 1)
D = blast["distortion"]
d = tex(m, "distortion", False, u * D["scale"][0] + seconds * D["slide"][0], v * D["scale"][1] + seconds * D["slide"][1], True)
du, dv = (m.part(d, 0) * 2.0 - 1.0) * D["strength"], (m.part(d, 1) * 2.0 - 1.0) * D["strength"]
level = m.part(tex(m, "pattern", True, u + seconds * blast["slide"][0] + du, v + seconds * blast["slide"][1] + dv, True), 0)
colour = tex(m, "palette", True, level, age, False)
geo = m.node("ShaderNodeNewGeometry")
dot = m.node("ShaderNodeVectorMath", operation="DOT_PRODUCT")
wave.node_tree.links.new(geo.outputs["Normal"], dot.inputs[0])
wave.node_tree.links.new(geo.outputs["Incoming"], dot.inputs[1])
facing = m.math("ABSOLUTE", Wire(m, dot.outputs["Value"]), 0.0)
facing = facing * facing * blast["fresnel"]["intensity"]
alpha = m.clamp(m.part(tex(m, "alpha", True, u + du, v + dv, False), 0) * solid * facing)
# A quarter of the camera's exposure is taken off it, as on the site at the court's usual brightness
finish(m, wave, colour * 0.6, alpha)
P, N, U = (blast["mesh"][k] for k in ("positions", "normals", "uvs"))
count = len(P) // 3
dome = bpy.data.meshes.new("hammer wave")
dome.from_pydata([tuple(P[i * 3 : i * 3 + 3]) for i in range(count)], [], [(i, i + 1, i + 2) for i in range(0, count, 3)])
uv = dome.uv_layers.new(name="uv").data
uv.foreach_set("uv", [c for q in range(count) for c in U[q * 2 : q * 2 + 2]])
dome.polygons.foreach_set("use_smooth", [True] * len(dome.polygons))
dome.normals_split_custom_set_from_vertices([tuple(N[i * 3 : i * 3 + 3]) for i in range(count)])
dome.materials.append(wave)
for i in range(8 * len(blast["waves"])):
    o = bpy.data.objects.new(f"hammer wave {i:02d}", dome)
    home.objects.link(o)
    o["blast"], o["match"], o.visible_shadow = "wave", f"effect:{1000 + i}", False
    o.hide_render = o.hide_viewport = True
# The streaks, all in one mesh
streak, m = new("hammer streak")
look = m.node("ShaderNodeAttribute", attribute_name="look")
part = Wire(m, look.outputs["Color"], THREE)
place = Wire(m, m.node("ShaderNodeUVMap").outputs[0], THREE)
u, v = m.part(place, 0), m.part(place, 1)
level = m.part(tex(m, "streak", True, u, v, False), 0)
colour = tex(m, "palette", True, level, m.part(part, 0), False)
finish(m, streak, colour * blast["streaks"]["intensity"] * 0.45, m.clamp(m.part(tex(m, "streakAlpha", False, u, v, False), 0) * m.part(part, 1)))
most = blast["streaks"]["count"] * 8
mesh = bpy.data.meshes.new("hammer streaks")
mesh.from_pydata([(0, 0, 0)] * (most * 4), [], [tuple(range(q * 4, q * 4 + 4)) for q in range(most)])
mesh.uv_layers.new(name="uv").data.foreach_set("uv", [c for _ in range(most) for c in (0, 0, 1, 0, 1, 1, 0, 1)])
mesh.attributes.new("look", "FLOAT_COLOR", "POINT")
mesh.materials.append(streak)
o = bpy.data.objects.new("hammer streaks", mesh)
home.objects.link(o)
o["blast"], o["match"], o.visible_shadow = "streaks", "effect:2000", False
for i in range(8):
    lamp = bpy.data.lights.new(f"hammer light {i}", "POINT")
    lamp.color, lamp.shadow_soft_size, lamp.use_custom_distance, lamp.cutoff_distance, lamp.use_shadow = (
        (0.10, 0.38, 1.0),
        1.3,
        True,
        blast["light"]["radius"] * 3.048,
        False,
    )
    lamp.specular_factor = 0.04
    o = bpy.data.objects.new(lamp.name, lamp)
    home.objects.link(o)
    o["blast"] = "light"
    o.hide_render = o.hide_viewport = True
plays("match_blast.py")
print("BLAST built", len(listed), flush=True)
