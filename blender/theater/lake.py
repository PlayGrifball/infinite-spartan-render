"""lake.py: the map's water by the game's own shader (Grif's gameWater.ts): its bed shows through by its depth, with light patterns on it, under two layers of waves."""

import bpy
import numpy

from nodemath import THREE, Nodes, Wire
from theater.job import JOB, UNIT, told

s = bpy.context.scene
# The picture of what lies under the water
BED = "lake bed"
water = told("water/water.json")
if BED in bpy.data.images:
    # Built once already: its bed is in the file, and lies where lake_bed.py had it
    from mathutils import Vector

    box = [
        o.matrix_world @ Vector(c)
        for o in bpy.data.objects
        if o.type == "MESH" and any(x.material and x.material.name == water["material"] for x in o.material_slots)
        for c in o.bound_box
    ]
    lows, highs = [min(b[i] for b in box) for i in range(2)], [max(b[i] for b in box) for i in range(2)]
    bed = {"middle": [(lows[i] + highs[i]) / 2 for i in range(2)], "wide": max(highs[i] - lows[i] for i in range(2))}
    print("WATER bed", bed, flush=True)
else:
    bed = told("water/bed.json")
v, REACH = water["values"], 2.5
LIGHT = (4.4, 8.0, 13.0)


def image(name, shape, pixels, colour, kind, depth):
    """A picture kept in the file; `pixels(a, b)` gives its rows a to b, asked for a few at a time."""
    old = bpy.data.images.get(name)
    if old:
        bpy.data.images.remove(old)
    h, w = shape
    made = bpy.data.images.new(name, w, h, alpha=False, float_buffer=not colour)
    made.colorspace_settings.name = "sRGB" if colour else "Non-Color"
    q = numpy.ones((h, w, 4), numpy.float32)
    for a in range(0, h, 256):
        q[a : a + 256, :, :3] = pixels(a, a + 256)
    made.pixels.foreach_set(q.ravel())
    made.file_format = kind
    made.update()
    made.pack()
    return made


srgb = lambda x: numpy.where(x <= 0.0031308, x * 12.92, 1.055 * numpy.clip(x, 1e-9, None) ** (1 / 2.4) - 0.055)
if BED in bpy.data.images:
    under_image, deep_image = bpy.data.images[BED], bpy.data.images["lake depth"]
else:
    data = numpy.load(f"{JOB}/water/bed.npy", mmap_mode="r")
    under_image = image(BED, data.shape[:2], lambda a, b: srgb(numpy.clip(data[a:b, :, :3] / REACH, 0, 1)), True, "PNG", 8)
    half = data[::2, ::2, 3:]
    deep_image = image("lake depth", half.shape[:2], lambda a, b: half[a:b], False, "OPEN_EXR", 16)
material = bpy.data.materials[water["material"]]
t = material.node_tree
shader = next(n for n in t.nodes if n.type == "BSDF_PRINCIPLED")
out = next(n for n in t.nodes if n.type == "OUTPUT_MATERIAL")
for n in [n for n in t.nodes if n not in (shader, out)]:
    t.nodes.remove(n)
m = Nodes(t)
one = lambda k, i=0: float(v[k][i])
g = m.node("ShaderNodeNewGeometry")
P, I = Wire(m, g.outputs["Position"], THREE), Wire(m, g.outputs["Incoming"], THREE)
px, py = m.part(P, 0), m.part(P, 1)
ix, iy, iz = (m.part(I, k) for k in range(3))
low, wide = [bed["middle"][k] - bed["wide"] / 2 for k in (0, 1)], bed["wide"]


def look(img, x, y, uvs=False):
    n = m.node("ShaderNodeTexImage", image=img, extension="EXTEND" if not uvs else "REPEAT")
    m.put(m.join(x, y, 0.0) if uvs else m.join((x - low[0]) / wide, (y - low[1]) / wide, 0.0), n.inputs["Vector"])
    return Wire(m, n.outputs["Color"], THREE), n


down = m.most(iz, 0.12)
deep = lambda x, y: m.part(look(deep_image, x, y)[0], 0) * -1.0
at = lambda d: (px - ix / down * d, py - iy / down * d)
# Along the view, step by step (meters of it), to where it goes into the bed: short enough near by not to step over a rock
STEPS = [0.6, 1.4, 2.5, 4.0, 6.0, 8.5, 12.0, 17.0, 24.0, 34.0, 50.0, 80.0]
under = lambda long: m.over(down * long, deep(*at(down * long)))
found, near, beyond, before = 0.0, 80.0, 100.0, 0.0
for step in STEPS:
    now = under(step)
    first_time = now * (1.0 - found) if found else now
    near, beyond = (
        v + (first_time * -1.0 + 0.0) * v + first_time * to if isinstance(v, Wire) else m.mix(v, to, first_time) for v, to in ((near, before), (beyond, step))
    )
    found = m.most(found, now) if isinstance(found, Wire) else now
    before = step
# Where it goes in lies between the last step above the bed and the first one in it: halved four times
for _ in range(4):
    half = (near + beyond) * 0.5
    now = under(half)
    near, beyond = half + (near - half) * now, beyond + (half - beyond) * now
d2 = m.least((near + beyond) * 0.5 * down, 52.0)
near = near * down
# (its look from just before it goes in: at a steep rock's foot the picture from above has the rock's top right behind)
bx, by = at(near)
far = Wire(m, m.node("ShaderNodeCameraData").outputs["View Distance"]) / UNIT
first = m.most(d2, 0.0) / down / UNIT
clock = m.node("ShaderNodeValue", name="time")
clock.outputs[0].driver_add("default_value").driver.expression = "frame / 30"
T = Wire(m, clock.outputs[0])
# The game's axes, in its units
gx, gy = py / UNIT, px * -1.0 / UNIT


def pic(name):
    i = bpy.data.images.load(f"{JOB}/water/{name}.webp", check_existing=True)
    i.colorspace_settings.name = "sRGB" if water["curves"][name] == "srgb" else "Non-Color"
    i.pack()
    return i


nt, ns = v["packed_noise_texture_transform"], v["packed_noise_speed"]
noise = look(pic("noise"), gx * nt[0] + T * ns[0], gy * nt[1] + T * ns[1], True)[0]
clamp = m.clamp
vista = clamp((far - one("vista_fade_distance")) / (one("vista_fade_distance", 1) - one("vista_fade_distance")))
edge = 1.0 + (clamp(first / one("water_fade_edge_reflection")) - 1.0) * one("reflection_edge_fade_strength")
warp = m.part(noise, 1) * 0.02 * one("normalWarpIntensity") - 1.0


def wave(name, layer):
    a, c, k = v[f"waterLayer{layer}_normal_texture_transform"], v[f"waterLayer{layer}_scrolling"], one("water_normal_scrolling_speed")
    p = look(pic(name), (gx + warp + T * k * c[0]) * a[0] + a[2], (gy + warp + T * k * c[1]) * a[1] + a[3], True)[0]
    return m.part(p, 0), m.part(p, 1)


turns = T * 0.05 * one("flow_blend_period")
saw = (turns - m.floor(turns)) * 2.0 - 1.0
blend = m.most(saw, saw * -1.0)
(a0, a1), (c0, c1) = wave("normal1", 1), wave("normal2", 2)
nx, ny = c0 + (a0 - c0) * blend, c1 + (a1 - c1) * blend
strong = (
    (
        one("normalIntensityNear")
        + (one("normalIntensityFar") - one("normalIntensityNear"))
        * clamp((far - one("normalIntensityStart")) / (one("normalIntensityEnd") - one("normalIntensityStart")))
    )
    * one("water_normalIntensity")
    * clamp(first / one("waterEdgeFadeNormal"))
)
nx, ny = (nx * 2.0 - 1.0) * strong, (1.0 - ny * 2.0) * strong
nz = m.power(clamp(1.0 - nx * nx - ny * ny), 0.5)
norm = m.node("ShaderNodeVectorMath", operation="NORMALIZE")
m.put(m.join(ny * -1.0, nx, nz), norm.inputs[0])
N = Wire(m, norm.outputs[0], THREE)
facing = clamp(m.dot(N, I))
mask = one("occlusion_opacity_mask", 1)
D = m.most(first + (((1 - one("globalWaterDepth")) * one("vistaWaterDepth")) + first * -1.0) * vista, 0.0) * mask
k = clamp(m.power(clamp(D * one("fog_opacity")), one("fog_opacity_blend")) + facing * one("fog_top_down_modifier"))
light = tuple(LIGHT)
ct, cs, cm = v["caustics_texture_transform"], v["caustics_speed"], one("caustics_noise_offset_multiplier")
cx, cy = by / UNIT * ct[0], bx * -1.0 / UNIT * ct[1]
sx, sy = T * 0.1 * cs[0] + m.part(noise, 1) * cm, T * 0.1 * cs[1] + m.part(noise, 2) * cm
caust = pic("caustics")
total = m.part(look(caust, cx + sx, cy + sy, True)[0], 0) + m.part(look(caust, 0.5 - cx + sx, 0.5 - cy + sy, True)[0], 0)
gather = total * one("occlusion_opacity_mask") / (D * one("fog_opacity") + 1.0) * one("caustics_opacity") * clamp(D * one("caustics_depth_falloff"))
under = look(under_image, bx, by)[0] * REACH
lit = m.math("MULTIPLY", tuple(c * l for c, l in zip(v["caustics_color"], light)), gather) + (1.0, 1.0, 1.0)
refracted = m.mix(under * lit, tuple(c * l for c, l in zip(v["vista_fallback_color"], light)), vista) * (1.0 - one("surface_porosity"))
fade = clamp(D * one("fog_blend_scale") + one("fog_blend_bias")) * mask
fog = m.math(
    "ADD", tuple(0.5 * c for c in v["fog_color_top"]), m.math("MULTIPLY", tuple(0.5 * (b - a) for a, b in zip(v["fog_color_top"], v["fog_color_btm"])), fade)
)
cloudy = m.mix(refracted, fog * light, k)
tint = clamp(clamp(D * one("fog_opacity_blend")) * one("fog_opacity"))
clear = refracted * (m.math("MULTIPLY", m.math("ADD", fog, (-1.0, -1.0, -1.0)), tint) + (1.0, 1.0, 1.0))
fresnel = m.power(1.0 - facing, 5.0) * 0.96 + 0.04
colour = m.mix(clear, cloudy, one("fog_cloudiness")) * (1.0 - one("surface_energy_loss")) * (1.0 - edge * vista * fresnel)
share = m.node("ShaderNodeValue", name="own share")
share.outputs[0].default_value = 1.0
colour = colour * Wire(m, share.outputs[0])
# What it mirrors, and the haze over it at its own distance, as on every other piece
mirror = m.node("ShaderNodeGroup")
mirror.node_tree = bpy.data.node_groups["baked light"]
mirror.inputs["Color"].default_value = (0, 0, 0, 1)
mirror.inputs["Metallic"].default_value = 0.0
mirror.inputs["Roughness"].default_value = one("water_roughness")
mirror.inputs["Shade"].default_value = mirror.inputs["Grain"].default_value = 1.0
m.put(N, mirror.inputs["Normal"])
whole = colour + Wire(m, mirror.outputs["Light"], THREE) * edge
haze = m.node("ShaderNodeGroup")
haze.node_tree = bpy.data.node_groups["distance haze"]
haze.inputs["Color"].default_value = (0, 0, 0, 1)
haze.inputs["Strength"].default_value = 1.0
m.put(whole, haze.inputs["Glow"])
for i in shader.inputs:
    for l in list(i.links):
        t.links.remove(l)
shader.inputs["Base Color"].default_value = (0, 0, 0, 1)
shader.inputs["Metallic"].default_value = 0.0
shader.inputs["Roughness"].default_value = 0.08
shader.inputs["IOR"].default_value = 1.5
m.put(N, shader.inputs["Normal"])
t.links.new(haze.outputs["Glow"], shader.inputs["Emission Color"])
shader.inputs["Emission Strength"].default_value = 1.0
t.links.new(shader.outputs[0], out.inputs["Surface"])
material.surface_render_method = "DITHERED"
