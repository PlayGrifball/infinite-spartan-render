"""beams.py: the two light beams into the file (match_effects.py plays them)."""

import json
import math

import bpy

from theater.job import JOB, told

s = bpy.context.scene
facts = told("fx/fx.json")
beam = facts["beam"]
home = bpy.data.collections["Effects"]
known = json.loads(home["facts"])
known["beam"], known["beacons"] = beam, facts["beacons"]
packed = json.dumps(known)
del home["facts"]
home["facts"] = packed
assert home["facts"] == packed
haze = bpy.data.node_groups["distance haze"]


class Tree:
    def __init__(self, name):
        self.m = bpy.data.materials.new(name)
        self.m.use_nodes = True
        self.t = self.m.node_tree
        self.t.nodes.clear()
        self.m.surface_render_method, self.m.show_transparent_back, self.m.use_transparent_shadow, self.m.use_backface_culling = "BLENDED", True, True, False

    def node(self, kind, **k):
        n = self.t.nodes.new(kind)
        for a, b in k.items():
            setattr(n, a, b)
        return n

    def put(self, v, i):
        if hasattr(v, "links"):
            self.t.links.new(v, i)
        else:
            i.default_value = v

    def num(self, op, a, b=0.0):
        n = self.node("ShaderNodeMath", operation=op)
        self.put(a, n.inputs[0])
        self.put(b, n.inputs[1])
        return n.outputs[0]

    def vec(self, op, a, b):
        n = self.node("ShaderNodeVectorMath", operation=op)
        self.put(a, n.inputs[0])
        self.put(b, n.inputs["Scale"] if op == "SCALE" else n.inputs[1])
        return n.outputs["Value"] if op == "DOT_PRODUCT" else n.outputs[0]

    def join(self, x, y, z=0.0):
        n = self.node("ShaderNodeCombineXYZ")
        for v, i in zip((x, y, z), n.inputs):
            self.put(v, i)
        return n.outputs[0]

    def parts(self, v):
        n = self.node("ShaderNodeSeparateXYZ")
        self.put(v, n.inputs[0])
        return n.outputs

    def picture(self, name, uv):
        """A picture at (u, v), its rows running up as in the file's shader (three.js turns them over as it loads)."""
        i = bpy.data.images.load(f"{JOB}/fx/beam-{name}.webp", check_existing=True)
        i.colorspace_settings.name = "sRGB" if beam["curves"].get(name, "srgb") == "srgb" else "Non-Color"
        i.alpha_mode = "CHANNEL_PACKED"
        i.pack()
        n = self.node("ShaderNodeTexImage", image=i, extension="REPEAT")
        self.put(uv, n.inputs["Vector"])
        return n.outputs

    def attribute(self, name):
        return self.node("ShaderNodeAttribute", attribute_name=name).outputs

    def value(self, name, v=0.0):
        n = self.node("ShaderNodeValue", name=name, label=name)
        n.outputs[0].default_value = v
        return n.outputs[0]

    def bend(self, uv, scale, slide, seconds, off=(0, 0)):
        """The distortion map at a place that slides: its red and green, signed, half a one off."""
        x, y, _ = self.parts(uv)
        at = [
            self.num("MULTIPLY", self.num("SUBTRACT", self.num("ADD", c, o), self.num("MULTIPLY", seconds, sl)), sc)
            for c, o, sl, sc in zip((x, y), off, slide, scale)
        ]
        c = self.parts(self.picture("distortion", self.join(*at))["Color"])
        return [self.num("SUBTRACT", self.num("DIVIDE", self.num("SUBTRACT", self.num("MULTIPLY", c[k], 255.0), 128.0), 127.0), 0.5) for k in (0, 1)]

    def added(self, rgb, alpha, fog=False):
        """Added to what is behind it, by its alpha."""
        if fog:
            far = self.node("ShaderNodeGroup")
            far.node_tree = haze
            far.inputs["Color"].default_value = (0, 0, 0, 1)
            far.inputs["Strength"].default_value = 1.0
            self.put(rgb, far.inputs["Glow"])
            # What the haze lets through alone: its own light is not added a second time
            none = self.node("ShaderNodeGroup")
            none.node_tree = haze
            none.inputs["Color"].default_value = (0, 0, 0, 1)
            none.inputs["Glow"].default_value = (0, 0, 0, 1)
            none.inputs["Strength"].default_value = 1.0
            rgb = self.vec("SUBTRACT", far.outputs["Glow"], none.outputs["Glow"])
        glow, clear, add, out = (self.node(k) for k in ("ShaderNodeEmission", "ShaderNodeBsdfTransparent", "ShaderNodeAddShader", "ShaderNodeOutputMaterial"))
        self.put(self.vec("SCALE", rgb, self.num("MINIMUM", self.num("MAXIMUM", alpha, 0.0), 1.0)), glow.inputs["Color"])
        for a, b in ((clear.outputs[0], add.inputs[0]), (glow.outputs[0], add.inputs[1]), (add.outputs[0], out.inputs["Surface"])):
            self.t.links.new(a, b)
        return self.m


def square_look(system):
    t, p = Tree(f"beam {system['name']}"), system["pixel"]
    uv, tint, extra = t.node("ShaderNodeUVMap").outputs[0], t.attribute("tint"), t.parts(t.attribute("extra")["Vector"])
    if system.get("billboard") == "velocity":
        chance = extra[1]
        dx, dy = t.bend(uv, p["distortionScale"], p["distortionSlide"], extra[0], (chance, t.num("FRACT", t.num("MULTIPLY", chance, 7.0))))
        x, y, _ = t.parts(uv)
        k = p["distortionStrength"]
        red = t.parts(t.picture("streak", t.join(t.num("ADD", x, t.num("MULTIPLY", dx, k)), t.num("ADD", y, t.num("MULTIPLY", dy, k))))["Color"])[0]
        return t.added(t.vec("SCALE", tint["Color"], red), t.num("MULTIPLY", red, tint["Alpha"]), system.get("fog"))
    c = t.picture(p.get("base", "spark"), uv)
    if p.get("red"):
        red = t.parts(c["Color"])[0]
        return t.added(t.vec("SCALE", tint["Color"], red), t.num("MULTIPLY", red, tint["Alpha"]), system.get("fog"))
    return t.added(t.vec("MULTIPLY", c["Color"], tint["Color"]), t.num("MULTIPLY", c["Alpha"], tint["Alpha"]), system.get("fog"))


def ball_look(system):
    t, p = Tree(f"beam {system['name']}"), system["pixel"]
    uv = t.node("ShaderNodeUVMap").outputs[0]
    x, y, _ = t.parts(uv)
    seconds, scroll, intensity, opacity = (t.value(n) for n in ("seconds", "scroll", "intensity", "opacity"))
    dx, dy = t.bend(uv, p.get("distortionScale", (1, 1)), p.get("distortionSlide", (0, 0)), seconds) if p.get("distortion") else (0.0, 0.0)

    def at(transform, scrolls, k):
        a, b, c, d = transform
        v = t.num("ADD", t.num("MULTIPLY", y, b), d)
        return t.join(
            t.num("ADD", t.num("ADD", t.num("MULTIPLY", x, a), c), t.num("MULTIPLY", dx, k)),
            t.num("ADD", t.num("ADD", v, scroll) if scrolls else v, t.num("MULTIPLY", dy, k)),
        )

    base = t.picture(p["base"], at(p.get("baseTransform", (1, 1, 0, 0)), p.get("scrollV") == "base", p.get("baseDistortion", 0.0)))
    alpha = (
        t.parts(t.picture(p["alpha"], at(p.get("alphaTransform", (1, 1, 0, 0)), p.get("scrollV") == "alpha", p.get("alphaDistortion", 0.0)))["Color"])[0]
        if p.get("alpha")
        else base["Alpha"]
    )
    g = t.node("ShaderNodeNewGeometry").outputs
    k, power = p.get("fresnel", (1, 0))
    facing = t.num("MULTIPLY", t.num("POWER", t.num("ABSOLUTE", t.vec("DOT_PRODUCT", g["Normal"], g["Incoming"])), float(power)), float(k))
    colour = beam["colors"][system["emitters"][0]["color"]]
    return t.added(t.vec("SCALE", t.vec("MULTIPLY", base["Color"], (*colour,)), intensity), t.num("MULTIPLY", t.num("MULTIPLY", alpha, opacity), facing))


def sphere():
    """The particle's model: 0.1 across half, 48 by 24, its v up."""
    verts, faces, uvs = [], [], []
    for r in range(25):
        for c in range(49):
            u, v = c / 48, r / 24
            verts.append(
                (-0.1 * math.cos(u * math.tau) * math.sin(v * math.pi), -0.1 * math.sin(u * math.tau) * math.sin(v * math.pi), 0.1 * math.cos(v * math.pi))
            )
    for r in range(24):
        for c in range(48):
            q = [r * 49 + c, (r + 1) * 49 + c, (r + 1) * 49 + c + 1, r * 49 + c + 1]
            faces.append(q)
            uvs += [((i % 49) / 48, 1 - (i // 49) / 24) for i in q]
    mesh = bpy.data.meshes.new("beam ball")
    mesh.from_pydata(verts, [], faces)
    layer = mesh.uv_layers.new(name="UVMap")
    for i, uv in enumerate(uvs):
        layer.data[i].uv = uv
    mesh.shade_smooth()
    return mesh


ball = sphere()
for system in beam["systems"]:
    look = ball_look(system) if system.get("model") else square_look(system)
    for b in range(len(facts["beacons"])):
        if system.get("model"):
            o = bpy.data.objects.new(f"beam {b + 1}: {system['name']}", ball.copy())
            o.data.materials.append(look)
            o["ball"] = True
        else:
            low, high = system["path"]
            most = (
                64
                if system.get("billboard") == "velocity"
                else sum(e.get("count") or math.ceil(abs(high - low) * e.get("perUnit", 0)) for e in system["emitters"]) + 1
            )
            mesh = bpy.data.meshes.new(f"beam {system['name']}")
            mesh.from_pydata([(0, 0, 0)] * (most * 4), [], [tuple(range(i * 4, i * 4 + 4)) for i in range(most)])
            layer = mesh.uv_layers.new(name="UVMap")
            layer.data.foreach_set("uv", [0, 0, 1, 0, 1, 1, 0, 1] * most)
            mesh.attributes.new("tint", "FLOAT_COLOR", "POINT")
            mesh.attributes.new("extra", "FLOAT_VECTOR", "POINT")
            mesh.materials.append(look)
            o = bpy.data.objects.new(f"beam {b + 1}: {system['name']}", mesh)
            o["ball"], o["most"] = False, most
        home.objects.link(o)
        o["system"], o["beacon"], o["match"], o.visible_shadow = system["name"], b, f"beam:{b}", False
