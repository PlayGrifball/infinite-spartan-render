"""lake_bed.py -- <purp.blend> <water/bed.npy>: what lies under the map's water, seen from straight above without it: its light and how deep it lies (r, g, b, height). Run in the match's
folder on the map's own .blend, before the match is built (match.py): the picture takes every surface and picture of the map into memory, some 3 GB, which are given back as this ends."""

import json
import os
import sys
from pathlib import Path

import bpy
import numpy
import OpenImageIO as oiio
from mathutils import Vector

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import telemetry  # noqa: E402
from theater import own_light  # noqa: E402, F401 (its switch in the haze is what turns that off here)
from theater.job import JOB, told  # noqa: E402

phase = telemetry.Phases(lambda: bpy.data.images)

s = bpy.context.scene
SIDE = 4096
name = told("water/water.json")["material"]
waters = [o for o in bpy.data.objects if o.type == "MESH" and any(x.material and x.material.name == name for x in o.material_slots)]
b = [o.matrix_world @ Vector(c) for o in waters for c in o.bound_box]
low, high = [min(v[i] for v in b) for i in range(3)], [max(v[i] for v in b) for i in range(3)]
print("BED", [o.name for o in waters], [round(v, 2) for v in low], [round(v, 2) for v in high], flush=True)
s.frame_set(1)
for h in (bpy.app.handlers.frame_change_pre, bpy.app.handlers.frame_change_post):
    h.clear()
for o in bpy.data.objects:
    if o in waters or any(x.material and (x.material.surface_render_method == "BLENDED" or "hardlight" in x.material.name) for x in o.material_slots):
        o.hide_render = True
# No haze between: it is laid over the water itself
bpy.data.node_groups["distance haze"].nodes["own light"].outputs[0].default_value = 1.0
top, wide = high[2], max(high[0] - low[0], high[1] - low[1])
middle = Vector(((low[0] + high[0]) / 2, (low[1] + high[1]) / 2, top + 1000))
cam = bpy.data.objects.new("bed", bpy.data.cameras.new("bed"))
s.collection.objects.link(cam)
cam.location = middle
cam.data.type, cam.data.ortho_scale = "ORTHO", wide
cam.data.clip_start, cam.data.clip_end = 1000.0, 1200.0
s.camera = cam
s.compositing_node_group = None
s.render.use_compositing = False
s.render.resolution_x = s.render.resolution_y = SIDE
s.render.resolution_percentage = 100
s.eevee.taa_render_samples = 16
s.view_layers[0].use_pass_z = True
s.render.image_settings.media_type = "MULTI_LAYER_IMAGE" if hasattr(s.render.image_settings, "media_type") else s.render.image_settings.media_type
s.render.image_settings.file_format, s.render.image_settings.color_depth = "OPEN_EXR_MULTILAYER", "32"
s.render.filepath = f"{JOB}/water/bed.exr"
bpy.ops.render.render(write_still=True)
# How high each place is, as a light
m = bpy.data.materials.new("height")
m.use_nodes = True
t = m.node_tree
t.nodes.clear()
g, x, e, o = (t.nodes.new(k) for k in ("ShaderNodeNewGeometry", "ShaderNodeSeparateXYZ", "ShaderNodeEmission", "ShaderNodeOutputMaterial"))
t.links.new(g.outputs["Position"], x.inputs[0])
t.links.new(x.outputs[2], e.inputs["Strength"])
t.links.new(e.outputs[0], o.inputs["Surface"])
for v in s.view_layers:
    v.material_override = m
s.world = None
s.eevee.taa_render_samples = 1
s.render.filepath = f"{JOB}/water/height.exr"
bpy.ops.render.render(write_still=True)
print("BED rendered", flush=True)
Path(f"{JOB}/water/bed.json").write_text(json.dumps({"low": low, "wide": wide, "middle": list(middle), "top": top}))


def read(f):
    i = oiio.ImageInput.open(f)
    spec = i.spec()
    p = numpy.asarray(i.read_image("float")).reshape(spec.height, spec.width, -1)
    n = list(spec.channelnames)
    return numpy.stack([p[:, :, next(k for k, v in enumerate(n) if v.endswith("Combined." + c))] for c in "RGB"], axis=2)


colour, height = read(f"{JOB}/water/bed.exr"), read(f"{JOB}/water/height.exr")[:, :, 0]
for name in ("bed", "height"):
    Path(f"{JOB}/water/{name}.exr").unlink()
empty = height < top - 200
height = numpy.where(empty, top - 40, height)
print(
    "BED deep",
    numpy.percentile(top - height, [0, 10, 50, 90, 100]).round(2).tolist(),
    "light",
    numpy.percentile(colour, [1, 50, 99]).round(3).tolist(),
    "nothing under it",
    round(float(empty.mean()), 3),
    flush=True,
)
numpy.save(f"{JOB}/water/bed.npy", numpy.dstack([colour, height - top])[::-1].astype(numpy.float32))
phase("lake_bed")
