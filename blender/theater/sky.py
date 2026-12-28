"""sky.py: the sky's stars and nebula (Grif's gameStars.ts and gameNebula.ts), the sun's rays over the picture (gameRays.ts), and no empty scenes left over."""

import math

import bpy
import numpy

import gamesky
from nodemath import THREE, Nodes, Wire
from theater.job import JOB, plays, told

s = bpy.context.scene
HERE = f"{JOB}/sky"
for other in [x for x in bpy.data.scenes if x is not s and x.name.startswith("gpu-bake") and not x.objects]:
    bpy.data.scenes.remove(other)
for c in [c for c in bpy.data.collections if c.name.startswith(("gpu-bake", "Scene.")) and not c.all_objects]:
    bpy.data.collections.remove(c)
env, nums, display = (told(f) for f in ("sky/env.json", "sky/nums.json", "display.json"))
# What is added to the sky, as the view's curves need it to show it as the game's grade does (look.py's seen_as): by each part of the sky, for a light of LEVEL
light = numpy.concatenate([[0.0], numpy.geomspace(1e-4, 200.0, 6000)])
curves = gamesky.shown(display, light)


def seen_as(colours):
    wanted = gamesky.graded(display, colours)
    return numpy.stack([numpy.interp(wanted[..., k], curves[:, k], light) for k in range(3)], axis=-1)


W, H, LEVEL = 512, 256, 4.0
ways = gamesky.directions(W, H)
plain = gamesky.picture(gamesky.settings(env), W, H).reshape(-1, 3)
fog = nums["fog"]
up = numpy.abs(ways.reshape(-1, 3)[:, 2])
left = 1 - (1 - fog["fakeInscatteringExtinction"] * fog["inscatteringStrength"]) * (1 - numpy.clip(up / fog["falloffEndUp"], 0, 1))
left *= math.exp(-fog["volume"]["extinction"] * (fog["volume"]["farRange"] - fog["volume"]["nearRange"]))
share = numpy.clip((seen_as(plain + LEVEL) - seen_as(plain)) / LEVEL, 0, 8) * left[:, None]
print(
    "SKY share",
    share.min(0).round(4),
    share.mean(0).round(4),
    share.max(0).round(4),
    "sky",
    plain.mean(0).round(2),
    "left",
    left.min().round(3),
    left.max().round(3),
    flush=True,
)


def kept(name, pixels, colour, kind):
    old = bpy.data.images.get(name)
    if old:
        bpy.data.images.remove(old)
    h, w = pixels.shape[:2]
    i = bpy.data.images.new(name, w, h, alpha=False, float_buffer=not colour)
    i.colorspace_settings.name = "sRGB" if colour else "Non-Color"
    q = numpy.ones((h, w, 4), numpy.float32)
    q[:, :, :3] = pixels
    i.pixels.foreach_set(q.ravel())
    i.file_format = kind
    i.update()
    i.pack()
    return i


share_image = kept("added to the sky", share.reshape(H, W, 3), False, "OPEN_EXR")
# The nebula's band, laid round the sky once
pic = bpy.data.images.load(f"{HERE}/nebula.webp")
pw, ph = pic.size
p = numpy.empty(pw * ph * 4, numpy.float32)
pic.pixels.foreach_get(p)
p = p.reshape(ph, pw, 4)[::-1, :, :3]
band = nums["band"]
NW, NH = 3072, 1536
d = gamesky.directions(NW, NH).reshape(-1, 3)
c, axis, zero, side = (numpy.array(band[k]) for k in ("center", "axis", "zero", "side"))
rings = numpy.array(band["rings"])
e, along, off = d, d @ c, c @ c
lat = lambda v: numpy.degrees(numpy.arcsin(numpy.clip(v @ axis, -1, 1)))
for _ in range(4):
    r = numpy.interp(lat(e), rings[:, 0], rings[:, 1])
    e = (along + numpy.sqrt(along**2 - off + r * r))[:, None] * d - c
    e /= numpy.linalg.norm(e, axis=1, keepdims=True)
l = lat(e)
u = (band["uOffset"] + numpy.arctan2(e @ side, e @ zero) / (2 * math.pi)) % 1
v = 1 - numpy.interp(l, rings[:, 0], numpy.arange(len(rings))) / (len(rings) - 1)
found = p[numpy.minimum((v * ph).astype(int), ph - 1), numpy.minimum((u * pw).astype(int), pw - 1)] * ((l >= rings[0, 0]) & (l <= rings[-1, 0]))[:, None]
nebula_image = kept("nebula", (found).reshape(NH, NW, 3), True, "PNG")
bpy.data.images.remove(pic)
print("SKY nebula", found.max().round(3), found.mean().round(4), (pw, ph), flush=True)
# In the world, to the eye alone
t = s.world.node_tree
m = Nodes(t)
back = next(n for n in t.nodes if n.type == "BACKGROUND")
sky = next(n for n in t.nodes if n.type == "TEX_ENVIRONMENT")
path = next(n for n in t.nodes if n.type == "LIGHT_PATH")
print("SKY world", [(n.name, n.type, [(i.name, i.links[0].from_node.name) for i in n.inputs if i.links]) for n in t.nodes], flush=True)
for n in [n for n in t.nodes if n.label == "stars"]:
    t.nodes.remove(n)
before = set(t.nodes)
G = Wire(m, m.node("ShaderNodeTexCoord").outputs["Generated"], THREE)
bx, by, z = (m.part(G, k) for k in range(3))
x, y = by, bx * -1.0
clock = m.node("ShaderNodeValue", name="time")
clock.outputs[0].driver_add("default_value").driver.expression = "frame / 30000"
T = Wire(m, clock.outputs[0])
S = nums["stars"]
above = m.over(z, S["split"])
pole = 1.0 + z * (above * 2.0 - 1.0)
qx, qy = x / pole, y / pole
place = lambda disc, row: qx * disc["matrix"][row][0] + qy * disc["matrix"][row][1] + disc["center"][row]
U, V = (place(S["lower"], k) + (place(S["upper"], k) - place(S["lower"], k)) * above for k in (0, 1))


def star(name, colour):
    i = bpy.data.images.load(f"{HERE}/{name}.webp", check_existing=True)
    i.colorspace_settings.name = "sRGB" if colour else "Non-Color"
    i.pack()
    n = m.node("ShaderNodeTexImage", image=i, extension="REPEAT")
    m.put(m.join(U * 8.0 + T, (V * 8.0 - T) * -1.0 + 1.0, 0.0), n.inputs["Vector"])
    return Wire(m, n.outputs["Color"], THREE)


def round_(image):
    n = m.node("ShaderNodeTexEnvironment", image=image)
    m.put(G, n.inputs["Vector"])
    return Wire(m, n.outputs["Color"], THREE)


lit = (
    star("stars", True) * (S["colorIntensity"] * (nums["light"][0] + S["emissiveIntensity"]))
    + star("twinkle", False) * S["emissiveIntensity"]
    + round_(nebula_image) * nums["nebula"][0]
)
extra = lit * round_(share_image) * Wire(m, path.outputs["Is Camera Ray"])
strong = m.node("ShaderNodeValue", name="stars")
strong.outputs[0].default_value = 1.0
into = back.inputs["Color"]
was = Wire(m, into.links[0].from_socket, THREE)
m.put(was + extra * Wire(m, strong.outputs[0]), into)
for n in set(t.nodes) - before:
    n.label = "stars"
# The rays, in the picture's last steps
look = bpy.data.node_groups["Look"]
c = Nodes(look)
layers = next(n for n in look.nodes if n.type == "R_LAYERS")
bright = look.nodes["brightness"]
s.view_layers[0].use_pass_z = True
for n in [n for n in look.nodes if n.label == "rays"]:
    look.nodes.remove(n)
before = set(look.nodes)
frame = Wire(c, layers.outputs["Image"], THREE)
far = c.over(Wire(c, layers.outputs["Depth"]), 300 * 3.048)
grey = c.dot(frame, (0.3086, 0.6094, 0.082))
caster = (c.join(grey, grey, grey) * 0.7 + frame * 0.3) * far
beams = c.node("CompositorNodeGlare", name="sun beams")
print("SKY beams", [(i.name, i.type, getattr(i, "default_value", None)) for i in beams.inputs], flush=True)
c.put(caster, beams.inputs["Image"])
beams.inputs["Type"].default_value = "Sun Beams"
for name, value in (("Threshold", 0.0), ("Smoothness", 0.0), ("Strength", 1.0), ("Saturation", 1.0), ("Size", 0.25)):
    if name in beams.inputs:
        beams.inputs[name].default_value = value
facing = c.node("ShaderNodeValue", name="rays")
facing.outputs[0].default_value = 0.0
into = next(i for i in bright.inputs if i.name == "Image")
was = Wire(c, into.links[0].from_socket, THREE)
c.put(was + Wire(c, beams.outputs["Glare"], THREE) * Wire(c, facing.outputs[0]), into)
for n in set(look.nodes) - before:
    n.label = "rays"
plays("match_light.py")
print("SKY built", [x.name for x in bpy.data.scenes], flush=True)
