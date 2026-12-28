"""ripple.py: the ring of a hammer's blast that bends what is seen through it (Grif's gameHammerBlast.ts RIPPLE_FRAGMENT), in the picture's last steps: match_blast.py says where."""

import json

import bpy

from nodemath import THREE, Nodes, Wire
from theater.job import JOB, plays, told

s = bpy.context.scene
look = bpy.data.node_groups["Look"]
c = Nodes(look)
layers = next(n for n in look.nodes if n.type == "R_LAYERS")
for n in [n for n in look.nodes if n.label == "ripple"]:
    look.nodes.remove(n)
used = [l.to_socket for l in layers.outputs["Image"].links]
pic = bpy.data.images.load(f"{JOB}/blast/{told('blast/blast.json')['pictures']['ripple']}", check_existing=True)
pic.colorspace_settings.name = "Non-Color"
pic.pack()
before = set(look.nodes)
image = layers.outputs["Image"]
size = c.node("CompositorNodeImageInfo")
look.links.new(layers.outputs["Image"], size.inputs[0])
print("RIPPLE info", [(o.name, o.type) for o in size.outputs], flush=True)
at = c.node("CompositorNodeImageCoordinates")
look.links.new(layers.outputs["Image"], at.inputs[0])
print("RIPPLE coordinates", [(o.name, o.type) for o in at.outputs], flush=True)
place = Wire(c, at.outputs["Normalized"], THREE)
px, py = c.part(place, 0), c.part(place, 1)
wide = c.part(Wire(c, size.outputs["Dimensions"], THREE), 0)
tall = c.part(Wire(c, size.outputs["Dimensions"], THREE), 1)
for k in range(2):
    num = lambda what, first: (lambda n: (setattr(n.outputs[0], "default_value", first), Wire(c, n.outputs[0]))[1])(
        c.node("ShaderNodeValue", name=f"ripple {k} {what}")
    )
    x, y, w, h, push = num("x", -9.0), num("y", -9.0), num("wide", 0.1), num("tall", 0.1), num("push", 0.0)
    u, v = (px - x) / w * 0.5 + 0.5, (py - y) / h * 0.5 + 0.5
    # (Blender's pictures have their first row at the bottom)
    inside = c.over(u, 0.0) * c.over(1.0, u) * c.over(v, 0.0) * c.over(1.0, v)
    p = c.node("CompositorNodeImage")
    p.image = pic
    m = c.node("CompositorNodeMapUV")
    look.links.new(p.outputs["Image"], m.inputs["Image"])
    c.put(c.join(u, v, 1.0), m.inputs["UV"])
    way = Wire(c, m.outputs["Image"], THREE)
    far = push * inside
    bent = c.node("CompositorNodeDisplace")
    look.links.new(image, bent.inputs["Image"])
    print("RIPPLE displace", [(i.name, i.type) for i in bent.inputs], flush=True) if not k else None
    # Read from this much aside: outward along the ring's own slope
    c.put(
        c.join((c.part(way, 0) * 2.0 - 1.0) * far * wide, (c.part(way, 1) * -2.0 + 1.0) * far * tall, 0.0), next(i for i in bent.inputs if i.type == "VECTOR")
    )
    image = bent.outputs["Image"]
for n in set(look.nodes) - before:
    n.label = "ripple"
for socket in used:
    look.links.new(image, socket)
home = bpy.data.collections["Hammer blasts"]
told = json.loads(home["blast"])
told["ripple"] = told("blast/blast.json")["ripple"]
home["blast"] = json.dumps(told)
plays("match_blast.py")
