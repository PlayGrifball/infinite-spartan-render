"""goal.py: the explosion the mode sets off at every goal into the file (match_goal.py plays it)."""

import json
import math

import bpy
import numpy

from nodemath import THREE, Nodes, Wire
from theater.job import FLOOR, JOB, plays, told

s = bpy.context.scene
goal, listed = told("goal/goal.json"), told("goal/list.json")
home = bpy.data.collections.new("Goal explosions")
s.collection.children.link(home)
home["goal"], home["list"], home["floor"] = json.dumps(goal), json.dumps(listed), FLOOR
# How far a pixel is, as the camera tells a material
AWAY = "View Distance"


def image(name, colour):
    i = bpy.data.images.load(f"{JOB}/goal/{goal['pictures'][name]}", check_existing=True)
    i.colorspace_settings.name, i.alpha_mode = "sRGB" if colour else "Non-Color", "CHANNEL_PACKED"
    if not i.packed_file:
        i.pack()
    return i


class Look(Nodes):
    """A material that is all glow: `finish` makes it of a color and how solid it is, added to what is behind or laid over it."""

    def __init__(self, name):
        self.material = bpy.data.materials.new(name)
        self.material.use_nodes = True
        self.material.node_tree.nodes.clear()
        super().__init__(self.material.node_tree)

    def read(self, name):
        """The four numbers a square has under a name."""
        n = self.node("ShaderNodeAttribute", attribute_name=name)
        colour = Wire(self, n.outputs["Color"], THREE)
        return [*(self.part(colour, k) for k in range(3)), Wire(self, n.outputs["Alpha"])]

    def place(self):
        uv = Wire(self, self.node("ShaderNodeUVMap").outputs[0], THREE)
        return self.part(uv, 0), self.part(uv, 1)

    def picture(self, name, colour, x, y, repeat=False):
        """What a picture has at a place (its first row at 0): its color and its alpha."""
        n = self.node("ShaderNodeTexImage", image=image(name, colour), extension="REPEAT" if repeat else "EXTEND")
        self.put(self.join(x, 1.0 - y, 0.0), n.inputs["Vector"])
        return Wire(self, n.outputs["Color"], THREE), Wire(self, n.outputs["Alpha"])

    def soft(self, far, moved=0.0):
        """How far over the floor it is along the view, up to 1: it ends there softly, not in a line. `moved`: how much farther than it is drawn it stands."""
        geometry, camera = self.node("ShaderNodeNewGeometry"), self.node("ShaderNodeCameraData")
        rise = self.part(Wire(self, geometry.outputs["Incoming"], THREE), 2)
        height = self.part(Wire(self, geometry.outputs["Position"], THREE), 2) - FLOOR - rise * Wire(self, camera.outputs[AWAY]) * moved
        straight = Wire(self, camera.outputs["View Z Depth"]) / Wire(self, camera.outputs[AWAY])
        behind = self.clamp(height / self.most(rise, 1e-4) * straight / far)
        return self.most(behind, 1.0 - self.over(rise, 1e-4))

    def finish(self, colour, alpha, over=False):
        t = self.material.node_tree
        glow, clear, both, out = (self.node(k) for k in ("ShaderNodeEmission", "ShaderNodeBsdfTransparent", "ShaderNodeMixShader" if over else "ShaderNodeAddShader", "ShaderNodeOutputMaterial"))
        self.put(colour if over else colour * alpha, glow.inputs["Color"])
        if over:
            self.put(alpha, both.inputs[0])
        t.links.new(clear.outputs[0], both.inputs[1 if over else 0])
        t.links.new(glow.outputs[0], both.inputs[2 if over else 1])
        t.links.new(both.outputs[0], out.inputs["Surface"])
        m = self.material
        m.surface_render_method, m.show_transparent_back, m.use_transparent_shadow, m.use_backface_culling = "BLENDED", True, True, False
        return m


def mix(a, b, share):
    return a + (b - a) * share


def layer(system):
    """A layer of fire or smoke as its shader draws it: two frames of its flipbook, each moved on toward the other, through its palette."""
    m = Look(f"goal {system['name']}")
    share, aged, light, alpha = m.read("look")
    cells = m.read("cells")
    burnt, nearer, *_ = m.read("more")
    u, v = m.place()
    columns, rows, _ = system["sheet"]
    pictures, scaled = system["pictures"], goal["scale"] * goal["unit"]

    def frame(name, which, x, y, colour):
        x, y = (m.least(m.most(k, 0.004), 0.996) for k in (x, y))
        return m.picture(name, colour, (cells[which * 2] + x) / columns, (cells[which * 2 + 1] + y) / rows)

    def moved(which, by):
        if not pictures["flow"]:
            return u, v
        way, _ = frame(pictures["flow"], which, u, v, False)
        return tuple(k + (m.part(way, i) * 255.0 - 128.0) / 127.0 * system["flowStrength"] * by for i, k in enumerate((u, v)))

    (one, one_solid), (then, then_solid) = (frame(pictures["base"], k, *moved(k, by), True) for k, by in ((0, 0.0 - share), (1, 1.0 - share)))
    bright = mix(m.part(one, 0), m.part(then, 0), share)
    solid = bright if system["solidRed"] else mix(one_solid, then_solid, share)
    colour = m.picture(pictures["palette"], False, bright, aged)[0] if pictures["palette"] else m.join(bright, bright, bright)
    if system["levels"]:
        black, white, middle = system["levels"]
        level = m.part(colour, 0) * 0.2125 + m.part(colour, 1) * 0.7154 + m.part(colour, 2) * 0.0721
        high = (level - middle) * (0.5 / (white - middle)) + 0.5
        low = m.most(level - black, 0.0) * (0.5 / (middle - black))
        colour = colour * (m.least(mix(low, high, m.over(level, middle)), 1.0) / m.most(level, 1e-6))
    # From where it burns away to the middle nothing to half, from there on all
    solid = solid * alpha * m.soft(system["depthFade"] * scaled, nearer)
    middle = (burnt + 1.0) * 0.5
    apart = mix(m.clamp((solid - burnt) / m.most(middle - burnt, 1e-4)) * middle, m.least(solid, 1.0), m.over(solid, middle))
    tint = tuple(goal["colors"][system["color"]])
    return m.finish(colour * light * tint, m.clamp(apart), over=system["blend"] == "over")


def flash():
    m, own = Look("goal flash"), goal["flash"]
    look = m.node("ShaderNodeObjectInfo")
    part = Wire(m, look.outputs["Color"], THREE)
    aged, light, alpha = (m.part(part, k) for k in range(3))
    u, v = m.place()
    level = m.part(m.picture(own["pictures"]["base"], False, u * own["repeat"], v * own["repeat"], True)[0], 0)
    colour = m.picture(own["pictures"]["palette"], True, level, aged)[0]
    # How far off edge on it is to the way from the eye to its middle
    geometry, camera = m.node("ShaderNodeNewGeometry"), m.node("ShaderNodeCameraData")
    place, incoming = Wire(m, geometry.outputs["Position"], THREE), Wire(m, geometry.outputs["Incoming"], THREE)
    away = Wire(m, look.outputs["Location"], THREE) - (place + incoming * Wire(m, camera.outputs[AWAY]))
    straight = m.node("ShaderNodeVectorMath", operation="NORMALIZE")
    m.put(away, straight.inputs[0])
    dot = m.node("ShaderNodeVectorMath", operation="DOT_PRODUCT")
    m.put(Wire(m, straight.outputs[0], THREE), dot.inputs[0])
    m.put(Wire(m, geometry.outputs["Normal"], THREE), dot.inputs[1])
    facing = m.math("ARCCOSINE", m.least(m.math("ABSOLUTE", Wire(m, dot.outputs["Value"]), 0.0), 1.0), 0.0) * (180 / math.pi)
    seen = m.clamp((90.0 - own["edge"][0] - facing) / own["edge"][1])
    return m.finish(colour * light * tuple(goal["colors"]["primary"]), m.clamp(alpha * seen * m.soft(own["depthFade"] * goal["scale"] * goal["unit"])))


def shower(sparks):
    m = Look(f"goal {sparks['name']}")
    _, _, light, alpha = m.read("look")
    u, v = m.place()
    colour = m.picture(sparks["pictures"]["base"], True, u, v)[0]
    return m.finish(colour * light * tuple(goal["colors"]["primary"]), m.clamp(m.part(m.picture(sparks["pictures"]["alpha"], False, u, v)[0], 0) * alpha))


def ring(k, own):
    m = Look(f"goal flare {k}")
    light = m.part(Wire(m, m.node("ShaderNodeObjectInfo").outputs["Color"], THREE), 0)
    u, v = m.place()
    colour = m.picture(own["picture"], True, u, v)[0]
    white = m.math("POWER", m.part(colour, 1), own["power"]) * own["modulation"]
    tint = goal["colors"]["primary"]
    return m.finish(colour * m.join(*(white * (1 - t) + t for t in tint)) * light, 1.0)


def put(name, mesh, material, number):
    mesh.materials.append(material)
    o = bpy.data.objects.new(f"goal {name}", mesh)
    home.objects.link(o)
    o["goal"], o["match"], o.visible_shadow = name, f"effect:{3000 + number}", False
    o.hide_render = o.hide_viewport = True
    return o


def squares(name, count, looks):
    mesh = bpy.data.meshes.new(f"goal {name}")
    mesh.from_pydata([(0, 0, 0)] * (count * 4), [], [tuple(range(q * 4, q * 4 + 4)) for q in range(count)])
    mesh.uv_layers.new(name="uv").data.foreach_set("uv", [c for _ in range(count) for c in (0, 1, 1, 1, 1, 0, 0, 0)])
    for look in looks:
        mesh.attributes.new(look, "FLOAT_COLOR", "POINT")
    return mesh


for n, system in enumerate(goal["systems"]):
    count = math.ceil(max(system["count"]["min"], system["count"]["max"]))
    count = count if system["most"] is None else min(count, system["most"])
    put(system["name"], squares(system["name"], count, ("look", "cells", "more")), layer(system), n)
for n, sparks in enumerate(goal.get("sparks", [])):
    put(f"shower {sparks['name']}", squares(sparks["name"], sparks["most"], ("look",)), shower(sparks), 20 + n)
for n, own in enumerate((goal.get("flare") or {}).get("rings", [])):
    square = bpy.data.meshes.new(f"goal flare {n}")
    square.from_pydata([(-1, -1, 0), (1, -1, 0), (1, 1, 0), (-1, 1, 0)], [], [(0, 1, 2, 3)])
    square.uv_layers.new(name="uv").data.foreach_set("uv", (0, 1, 1, 1, 1, 0, 0, 0))
    put(f"ring {n}", square, ring(n, own), 30 + n)
# The flash's dome: a ball as the site makes it, for its picture lies on it so
ACROSS, UP, R = 32, 20, goal["flash"]["radius"]
points = [(-R * math.cos(a) * math.sin(b), -R * math.sin(a) * math.sin(b), R * math.cos(b)) for j in range(UP + 1) for i in range(ACROSS + 1) for a, b in [(i / ACROSS * math.tau, j / UP * math.pi)]]
faces = [(j * (ACROSS + 1) + i, j * (ACROSS + 1) + i + 1, (j + 1) * (ACROSS + 1) + i + 1, (j + 1) * (ACROSS + 1) + i) for j in range(UP) for i in range(ACROSS)]
ball = bpy.data.meshes.new("goal flash")
ball.from_pydata(points, [], faces)
ball.uv_layers.new(name="uv").data.foreach_set("uv", [c for face in faces for p in face for c in (p % (ACROSS + 1) / ACROSS, 1 - p // (ACROSS + 1) / UP)])
ball.polygons.foreach_set("use_smooth", [True] * len(faces))
put("flash", ball, flash(), 40)
if goal.get("light"):
    lamp = bpy.data.lights.new("goal light", "POINT")
    strongest = max(goal["colors"]["primary"])
    lamp.color = [c / strongest for c in goal["colors"]["primary"]]
    lamp.shadow_soft_size, lamp.use_custom_distance, lamp.use_shadow = goal["light"]["begins"] * goal["unit"], True, False
    o = bpy.data.objects.new(lamp.name, lamp)
    home.objects.link(o)
    o["goal"], o.hide_render, o.hide_viewport = "light", True, True
# Every spark of every goal, a frame at a time, as the site moved it: points of a mesh that nobody sees
ways = numpy.fromfile(f"{JOB}/goal/sparks.bin", numpy.float32)
kept = bpy.data.meshes.new("goal sparks kept")
kept.vertices.add(len(ways) // 3)
kept.vertices.foreach_set("co", ways)
o = bpy.data.objects.new("goal sparks kept", kept)
home.objects.link(o)
o["goal"], o["match"], o.hide_render, o.hide_viewport = "sparks kept", "effect:3100", True, True
plays("match_goal.py")
print("GOAL built", len(listed), flush=True)
