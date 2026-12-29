"""medals.py: the medals the watched player earns, over the picture (match_marks.py shows them): the game's own pictures of them, and their names."""

import json

import bpy
import numpy

import gamesky
from theater.job import JOB, MATCH, has, told
from theater.marks import add, home, text

# As many as the site shows at once
MOST = 5
facts = told("medals/medals.json")
home["medals"] = json.dumps(facts)
# Which cameras are with a player
for player in MATCH["players"]:
    for which in ("Follow", "Behind helmet", "Visor", "First person"):
        camera = bpy.data.objects.get(f"{which} {player['name']}")
        if camera and camera.type == "CAMERA":
            camera["with"] = player["k"]
sheet = bpy.data.images.load(f"{JOB}/medals/medals.webp")
sheet.name = "medals"
sheet.pack()


# The medals are over the picture, not in the scene: what the view's curves and the camera's brightness will do to them is undone beforehand, so that they are on the
# screen as they are in the game's files. How much light the view shows as so much of white (it shows white itself only for far more)
SHOWN = (0, 0.02, 0.05, 0.1, 0.15, 0.2, 0.3, 0.4, 0.5, 0.6, 0.7, 0.8, 0.9, 0.95)
if has("display.json"):
    light = numpy.concatenate([[0.0], numpy.geomspace(1e-4, 200.0, 6000)])
    wanted = [float(v) for v in numpy.interp(SHOWN, gamesky.shown(told("display.json"), light)[:, 1], light)]
else:
    wanted = list(SHOWN)
WHITE = wanted[-1]


def seen_through(name, colour=None, picture=None, added=False):
    """A material as much of which is there as its object's own color has alpha, so many times as bright as that color's blue. A picture's place in the
    sheet is its red and green."""
    m = bpy.data.materials.get(name) or bpy.data.materials.new(name)
    m.use_nodes = True
    t = m.node_tree
    t.nodes.clear()
    N, L = t.nodes.new, t.links.new
    own, glow, clear, out = N("ShaderNodeObjectInfo"), N("ShaderNodeEmission"), N("ShaderNodeBsdfTransparent"), N("ShaderNodeOutputMaterial")
    parts, bright = N("ShaderNodeSeparateColor"), N("ShaderNodeMath")
    bright.operation, bright.inputs[1].default_value = "MULTIPLY", WHITE if picture else 1.0
    L(own.outputs["Color"], parts.inputs[0])
    L(parts.outputs["Blue"], bright.inputs[0])
    if picture:
        place, cell, tex, shown, curve = (N(k) for k in ("ShaderNodeUVMap", "ShaderNodeVectorMath", "ShaderNodeTexImage", "ShaderNodeMath", "ShaderNodeRGBCurve"))
        line = curve.mapping.curves[3]
        for at, much in zip(SHOWN, wanted):
            point = line.points[0] if at == 0 else line.points.new(at, much / WHITE)
            point.location, point.handle_type = (at, much / WHITE), "AUTO_CLAMPED"
        curve.mapping.update()
        cell.operation, shown.operation, tex.image, tex.extension = "ADD", "MULTIPLY", picture, "CLIP"
        L(place.outputs[0], cell.inputs[0])
        L(own.outputs["Color"], cell.inputs[1])
        L(cell.outputs[0], tex.inputs[0])
        L(tex.outputs["Color"], curve.inputs["Color"])
        L(curve.outputs["Color"], glow.inputs["Color"])
        L(tex.outputs["Alpha"], shown.inputs[0])
        L(own.outputs["Alpha"], shown.inputs[1])
        much = shown.outputs[0]
    else:
        glow.inputs["Color"].default_value, much = (*colour, 1), own.outputs["Alpha"]
    if added:
        both, some = N("ShaderNodeAddShader"), N("ShaderNodeMath")
        some.operation = "MULTIPLY"
        L(much, some.inputs[0])
        L(bright.outputs[0], some.inputs[1])
        L(some.outputs[0], glow.inputs["Strength"])
    else:
        both = N("ShaderNodeMixShader")
        L(much, both.inputs[0])
        L(bright.outputs[0], glow.inputs["Strength"])
    L(clear.outputs[0], both.inputs[-2])
    L(glow.outputs[0], both.inputs[-1])
    L(both.outputs[0], out.inputs[0])
    m.surface_render_method, m.use_transparent_shadow = "BLENDED", True
    return m


pictures, names, shades = seen_through("medal pictures", picture=sheet), seen_through("medal name", (WHITE,) * 3), seen_through("medal name shadow", (0.0,) * 3)
light = seen_through("medal light", tuple(c * 2.4 for c in (0.0203, 0.1002, 0.1274)), added=True)


def square(mark, material, left, low, across, up):
    """A square of one unit a side, from its left and its lower edge, that shows so much of a picture."""
    mesh = bpy.data.meshes.new(f"mark {mark}")
    mesh.from_pydata([(left, low, 0), (left + 1, low, 0), (left + 1, low + 1, 0), (left, low + 1, 0)], [], [(0, 1, 2, 3)])
    mesh.uv_layers.new().data.foreach_set("uv", [0, 0, across, 0, across, up, 0, up])
    return add(mark, mesh, [material])


for i in range(MOST):
    square(f"medal picture {i}", pictures, -0.5, -0.5, 1 / facts["columns"], 1 / facts["rows"])
    # (Blender's own letters are thinner than the site's)
    for what, material in (("name", names), ("shadow", shades)):
        text(f"medal {what} {i}", "", [material], "RIGHT").data.offset = 0.018
    square(f"medal light {i}", light, 0, -0.5, 1, 1)
print("MEDALS", len(facts["earned"]), "earned, with a player:", sum("with" in o for o in bpy.data.objects if o.type == "CAMERA"), "cameras", flush=True)
