"""marks.py: the teams' outlines, the names and rings, and the score, clock and kills into the file (match_marks.py shows them); and the Halo ring in the sky as dark as on the site."""

import json
import math

import bpy

from theater.job import plays, told

s = bpy.context.scene
# The modifier that draws a piece's outline (match_marks.py turns it on)
OUTLINE = "Team outline"
facts = told("sound/marks.json")
old = bpy.data.collections.get("Marks")
if old:
    for o in list(old.objects):
        bpy.data.objects.remove(o)
    bpy.data.collections.remove(old)
home = bpy.data.collections.new("Marks")
s.collection.children.link(home)
home["facts"] = json.dumps(facts)
linear = lambda h: tuple(((c / 255 + 0.055) / 1.055) ** 2.4 for c in bytes.fromhex(h))


def paint(name, colour, alpha=1.0, own=False):
    m = bpy.data.materials.get(name) or bpy.data.materials.new(name)
    m.use_nodes = True
    t = m.node_tree
    t.nodes.clear()
    N, L = t.nodes.new, t.links.new
    e, out = N("ShaderNodeEmission"), N("ShaderNodeOutputMaterial")
    e.inputs["Color"].default_value = (*colour, 1)
    if own:
        i, x = N("ShaderNodeObjectInfo"), N("ShaderNodeVectorMath")
        x.operation = "MULTIPLY"
        x.inputs[1].default_value = colour
        L(i.outputs["Color"], x.inputs[0])
        L(x.outputs[0], e.inputs["Color"])
    if alpha < 1:
        c, mix = N("ShaderNodeBsdfTransparent"), N("ShaderNodeMixShader")
        mix.inputs[0].default_value = alpha
        L(c.outputs[0], mix.inputs[1])
        L(e.outputs[0], mix.inputs[2])
        L(mix.outputs[0], out.inputs[0])
        m.surface_render_method = "BLENDED"
    else:
        L(e.outputs[0], out.inputs[0])
    m.use_transparent_shadow = True
    return m


BOOST = 1.6
# (words are read against anything, after the camera's exposure)
bright = lambda h: tuple(c * 5.0 for c in linear(h))
lit = lambda h: tuple(c * BOOST for c in linear(h))
team = [paint("mark blue", lit("4C8DFF")), paint("mark red", lit("E5484D"))]
words = [paint("mark blue text", bright("8FC0FF")), paint("mark red text", bright("FF8A8E")), paint("mark grey text", bright("A9B4C2"))]
white, plate, gold, dark = (
    paint("mark white", bright("F2F6FA")),
    paint("mark plate", linear("06090E"), 0.72),
    paint("mark gold", lit("E6C15A"), 0.95),
    paint("mark dark", linear("06090E")),
)


def add(mark, data, materials=()):
    o = bpy.data.objects.new(f"Mark: {mark}", data)
    home.objects.link(o)
    o["mark"] = mark
    o.visible_shadow = False
    for m in materials:
        data.materials.append(m)
    o.hide_render = o.hide_viewport = True
    return o


def text(mark, body, materials, across="CENTER"):
    c = bpy.data.curves.new(f"mark {mark}", "FONT")
    c.body, c.align_x, c.align_y = body, across, "CENTER"
    return add(mark, c, materials)


def flat(mark, polygons, materials, indices=None):
    mesh = bpy.data.meshes.new(f"mark {mark}")
    points = [p for poly in polygons for p in poly]
    at = 0
    faces = []
    for poly in polygons:
        faces.append(tuple(range(at, at + len(poly))))
        at += len(poly)
    mesh.from_pydata([(x, y, z) for x, y, z in points], [], faces)
    o = add(mark, mesh, materials)
    if indices:
        mesh.polygons.foreach_set("material_index", indices)
    return o


def ring(mark, inner, outer, material):
    n = 40
    return flat(
        mark,
        [
            [(r * math.cos(a * math.tau / n), r * math.sin(a * math.tau / n), 0) for r, a in ((inner, i), (outer, i), (outer, i + 1), (inner, i + 1))]
            for i in range(n)
        ],
        [material],
    )


for p in facts["players"]:
    text(f"name {p['id']}", p["name"], [words[p["team"]]])
    text(f"name back {p['id']}", p["name"], [dark]).data.offset = 0.035
    ring(f"ring {p['id']}", 1.0, 1.4, team[p["team"]])
    ring(f"ball ring {p['id']}", 1.6, 1.9, gold)
rect = lambda x0, y0, x1, y1, z=0: [(x0, y0, z), (x1, y0, z), (x1, y1, z), (x0, y1, z)]
flat(
    "score plate",
    [rect(-54, -44, 54, 44), rect(-300, -44, -58, 44), rect(58, -44, 300, 44), rect(-300, -47, -58, -44), rect(58, -47, 300, -44)],
    [plate, *team],
    [0, 0, 0, 1, 2],
)
text("score clock", "0:00", [white])
for k, name in ((0, "BLUE"), (1, "RED")):
    text(f"score points {k}", "0", [white])
    text(f"score name {k}", name, [words[k]], "RIGHT" if k == 0 else "LEFT")
pips = [paint("mark blue pip", lit("4C8DFF"), own=True), paint("mark red pip", lit("E5484D"), own=True)]
for p in facts["players"]:
    flat(f"score pip {p['id']}", [[(-7, -2, 0), (5, -2, 0), (7, 2, 0), (-5, 2, 0)]], [pips[p["team"]]])
for i in range(5):
    flat(f"feed plate {i}", [rect(-1, -13, 0, 13)], [plate])
    text(f"feed {i}", "", words, "RIGHT")
# The outlines: a shell round each piece, seen from inside only
shells = []
for k, colour in enumerate(("4C8DFF", "E5484D")):
    m = paint(f"team outline {k}", lit(colour))
    m.use_backface_culling = True
    shells.append(m)
sides = {p["id"]: p["team"] for p in facts["players"]}
count = 0


# Behind what it goes round by 0.15 m, along the way from the camera, as the site has it: so it shows round the whole, not over the plates and ribs of it
def shell_of(k):
    name = f"Team outline {k}"
    old = bpy.data.node_groups.get(name)
    if old:
        bpy.data.node_groups.remove(old)
    g = bpy.data.node_groups.new(name, "GeometryNodeTree")
    N, L = g.nodes.new, g.links.new
    g.interface.new_socket("Geometry", in_out="INPUT", socket_type="NodeSocketGeometry")
    size = g.interface.new_socket("Unit", in_out="INPUT", socket_type="NodeSocketFloat")
    size.default_value = 1.0
    g.interface.new_socket("Geometry", in_out="OUTPUT", socket_type="NodeSocketGeometry")
    given, out, cam, eye, place, normal = (
        N(x)
        for x in (
            "NodeGroupInput",
            "NodeGroupOutput",
            "GeometryNodeInputActiveCamera",
            "GeometryNodeObjectInfo",
            "GeometryNodeInputPosition",
            "GeometryNodeInputNormal",
        )
    )
    eye.transform_space = "RELATIVE"
    L(cam.outputs[0], eye.inputs["Object"])

    def vec(op, a, b=None, scale=None):
        n = N("ShaderNodeVectorMath")
        n.operation = op
        L(a, n.inputs[0])
        if b is not None:
            L(b, n.inputs[1])
        if scale is not None:
            L(scale, n.inputs["Scale"])
        return n.outputs["Value"] if op == "LENGTH" else n.outputs["Vector"]

    def num(op, a, b, clamped=False):
        n = N("ShaderNodeMath")
        n.operation, n.use_clamp = op, clamped
        for v, i in ((a, 0), (b, 1)):
            if isinstance(v, float):
                n.inputs[i].default_value = v
            else:
                L(v, n.inputs[i])
        return n.outputs[0]

    unit = given.outputs["Unit"]
    away = vec("SUBTRACT", place.outputs[0], eye.outputs["Location"])
    long = vec("LENGTH", away)
    # Wider from far off, up to twice: a far Spartan's would be less than a pixel
    wide = num("MULTIPLY", num("MULTIPLY", 0.022, unit), num("MINIMUM", num("MAXIMUM", num("DIVIDE", long, num("MULTIPLY", 20.0, unit)), 1.0), 2.0))
    push = vec(
        "ADD", vec("SCALE", normal.outputs[0], scale=wide), vec("SCALE", away, scale=num("DIVIDE", num("MULTIPLY", 0.15, unit), num("MAXIMUM", long, 0.001)))
    )
    moved, flip, dress, join = (N(x) for x in ("GeometryNodeSetPosition", "GeometryNodeFlipFaces", "GeometryNodeSetMaterial", "GeometryNodeJoinGeometry"))
    L(given.outputs["Geometry"], moved.inputs["Geometry"])
    L(push, moved.inputs["Offset"])
    L(moved.outputs[0], flip.inputs[0])
    L(flip.outputs[0], dress.inputs["Geometry"])
    dress.inputs["Material"].default_value = shells[k]
    L(dress.outputs[0], join.inputs[0])
    L(given.outputs["Geometry"], join.inputs[0])
    L(join.outputs[0], out.inputs[0])
    return g, size.identifier


groups = [shell_of(k) for k in (0, 1)]
for o in bpy.data.objects:
    kind, *rest = str(o.get("match", "")).split(":")
    if (
        o.type != "MESH"
        or kind not in ("body", "held", "stowed")
        or any(m.material and (m.material.name.startswith("energy sword") or m.material.surface_render_method == "BLENDED") for m in o.material_slots)
    ):
        continue
    had = o.modifiers.get(OUTLINE)
    if had:
        o.modifiers.remove(had)
    group, unit = groups[sides[int(rest[0])]]
    x = o.modifiers.new(OUTLINE, "NODES")
    x.node_group = group
    x[unit] = 1 / max(o.matrix_world.to_scale().x, 1e-6)
    x.show_render = x.show_viewport = False
    count += 1
print(
    "MARKS outlined pieces",
    count,
    "scales",
    sorted({round(o.matrix_world.to_scale().x, 3) for o in bpy.data.objects if o.type == "MESH" and o.modifiers.get(OUTLINE)}),
    flush=True,
)
# The Halo ring is all but the sky's own color behind it, a little darker, as the haze over it has it on the site
halo, sky = bpy.data.materials["graph -1358706301"], bpy.data.images["sky"]
t = halo.node_tree
out = next(n for n in t.nodes if n.type == "OUTPUT_MATERIAL")
for n in [n for n in t.nodes if n.label == "halo"]:
    t.nodes.remove(n)
geo, turn, env, tint, e = (
    t.nodes.new(k) for k in ("ShaderNodeNewGeometry", "ShaderNodeVectorMath", "ShaderNodeTexEnvironment", "ShaderNodeVectorMath", "ShaderNodeEmission")
)
for n in (geo, turn, env, tint, e):
    n.label = "halo"
turn.operation, tint.operation, env.image = "SCALE", "MULTIPLY", sky
turn.inputs["Scale"].default_value = -1.0
tint.inputs[1].default_value = (0.82, 0.78, 0.9)
t.links.new(geo.outputs["Incoming"], turn.inputs[0])
t.links.new(turn.outputs[0], env.inputs["Vector"])
t.links.new(env.outputs["Color"], tint.inputs[0])
t.links.new(tint.outputs[0], e.inputs["Color"])
t.links.new(e.outputs[0], out.inputs["Surface"])
plays("match_marks.py")
print("MARKS built", len(home.objects), flush=True)
