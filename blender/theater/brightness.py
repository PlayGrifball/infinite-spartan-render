"""brightness.py: the camera's own brightness into the file (match_light.py), before the glow."""

import bpy

from theater.job import plays

s = bpy.context.scene
g = bpy.data.node_groups["Look"]
if "brightness" not in g.nodes:
    glare = next(n for n in g.nodes if n.type == "GLARE")
    source = glare.inputs["Image"].links[0].from_socket
    e = g.nodes.new("CompositorNodeExposure")
    e.name = e.label = "brightness"
    g.links.new(source, e.inputs["Image"])
    g.links.new(e.outputs["Image"], glare.inputs["Image"])
plays("match_light.py")
