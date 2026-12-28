"""look.py: the site's look on the file: the floor in what the walls mirror, contact shading, softer shadows, the sky through the game's whole grade, and glow."""

import bpy
import numpy

import gamesky
import mirrors
from theater.job import told

s = bpy.context.scene
display = told("display.json")
light = numpy.concatenate([[0.0], numpy.geomspace(1e-4, 200.0, 6000)])
curves = gamesky.shown(display, light)


def seen_as(colours):
    """What the scene must have for the view's curves to show it as the game's grade shows it."""
    wanted = gamesky.graded(display, colours)
    return numpy.stack([numpy.interp(wanted[:, k], curves[:, k], light) for k in range(3)], axis=1)


def from_screen(rgb):
    linear = [((c / 255 + 0.055) / 1.055) ** 2.4 for c in rgb]
    return numpy.array([numpy.interp(linear[k], curves[:, k], light) for k in range(3)])


# The sky to the eye
sky = bpy.data.images["sky"]
if "graded" not in sky:
    p = numpy.empty(len(sky.pixels), numpy.float32)
    sky.pixels.foreach_get(p)
    p = p.reshape(-1, 4)
    p[:, :3] = numpy.minimum(seen_as(p[:, :3]), 14.0)
    sky.pixels.foreach_set(p.ravel())
    sky.update()
    sky.pack()
    sky["graded"] = True
# In the court's own reflections what lies below is its floor, as bright as it is
W, H, L = mirrors.WIDTH, mirrors.HEIGHT, mirrors.LEVELS
sheet = next(i for i in bpy.data.images if i.name.startswith("mirrored in a volume"))
floor = from_screen((112, 127, 143))
print("LOOK floor", floor.round(3).tolist(), sheet.size[:], (W, H, L), flush=True)
p = numpy.empty(len(sheet.pixels), numpy.float32)
sheet.pixels.foreach_get(p)
p = p.reshape(sheet.size[1], sheet.size[0], 4)
clear = p[:H, 1 : W + 1, :3].copy()
_, up = mirrors.angles()
clear[up < 0] = floor
tiles = [mirrors.blurred(clear, k / (L - 1.0)) for k in range(L)]
p[:, :, :3] = numpy.concatenate([numpy.concatenate([t[:, -1:], t, t[:, :1]], axis=1) for t in tiles])
sheet.pixels.foreach_set(p.ravel())
sheet.update()
sheet.pack()
# Where things touch, the light from all round is less
baked = bpy.data.node_groups["baked light"]
t = baked
if "contact" not in t.nodes:
    out = next(n for n in t.nodes if n.type == "GROUP_OUTPUT")
    mix = out.inputs["Light"].links[0].from_node
    first = next(i for i in mix.inputs if i.enabled and i.links and i.links[0].from_node.name != "own light")
    source = first.links[0].from_socket
    ao = t.nodes.new("ShaderNodeAmbientOcclusion")
    ao.name = "contact"
    ao.samples, ao.only_local = 16, False
    ao.inputs["Distance"].default_value = 1.2
    less = t.nodes.new("ShaderNodeVectorMath")
    less.operation = "SCALE"
    t.links.new(source, less.inputs[0])
    t.links.new(ao.outputs["AO"], less.inputs["Scale"])
    t.links.new(less.outputs[0], first)
# The sun's shadows
sun = bpy.data.objects["sun"]
game = list(s["game sun"])
game[9] = SOFT = 0.085
s["game sun"] = game
sun.data.angle = SOFT
sun.data.use_shadow_jitter, s.eevee.shadow_ray_count, s.eevee.use_shadow_jitter_viewport = True, 2, False
# A blade is light: it throws no shadow
for o in bpy.data.objects:
    if o.type == "MESH" and o.data.materials and all(m and m.name.startswith("energy sword") for m in o.data.materials):
        o.visible_shadow = False
# Glow
g = bpy.data.node_groups.new("Look", "CompositorNodeTree")
s.compositing_node_group = g
g.interface.new_socket(name="Image", in_out="OUTPUT", socket_type="NodeSocketColor")
layers, glare, out = g.nodes.new("CompositorNodeRLayers"), g.nodes.new("CompositorNodeGlare"), g.nodes.new("NodeGroupOutput")
print("LOOK glare", [(i.name, i.type, getattr(i, "default_value", None)) for i in glare.inputs], flush=True)
glare.inputs["Type"].default_value = "Bloom"
for name, v in (("Threshold", 2.0), ("Strength", 0.05), ("Size", 0.6), ("Clamp", True), ("Maximum", 3.0)):
    if name in glare.inputs:
        glare.inputs[name].default_value = v
g.links.new(layers.outputs["Image"], glare.inputs["Image"])
g.links.new(glare.outputs["Image"], out.inputs[0])
s.render.use_compositing = True
