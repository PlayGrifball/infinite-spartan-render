"""rocks_in_the_lake.py: what stands out of the lake is solid in the lake's depth picture (lake_bed.py cut it off at the water, which left it hollow: the view went into the rocks)."""

import bpy
import numpy
from mathutils import Vector
from mathutils.bvhtree import BVHTree

from theater.job import told

s = bpy.context.scene
name = told("water/water.json")["material"]
waters = [o for o in bpy.data.objects if o.type == "MESH" and any(x.material and x.material.name == name for x in o.material_slots)]
box = lambda o: [o.matrix_world @ Vector(c) for c in o.bound_box]
b = [c for o in waters for c in box(o)]
low, high = [min(v[i] for v in b) for i in range(3)], [max(v[i] for v in b) for i in range(3)]
top, wide = high[2], max(high[0] - low[0], high[1] - low[1])
kept, count = 0, 0
deep = bpy.data.images["lake depth"]
N = deep.size[0]
x0, y0, cell, down = (low[0] + high[0]) / 2 - wide / 2, (low[1] + high[1]) / 2 - wide / 2, wide / N, Vector((0, 0, -1))
# How far over the water the highest thing out of it is, at each place: one thing after another, over its own places alone
over = numpy.full((N, N), -numpy.inf, numpy.float32)
for o in bpy.data.objects:
    if o.type != "MESH" or o.hide_render:
        continue
    z = [v.z for v in box(o)]
    # Only what goes through the water's surface: not what hangs over it
    if (
        o in waters
        or "match" in o
        or "mark" in o
        or min(z) > top - 0.2
        or max(z) < top
        or max(o.dimensions) > 3000
        or any(x.material and (x.material.surface_render_method == "BLENDED" or "hardlight" in x.material.name) for x in o.material_slots)
    ):
        continue
    mesh = o.data
    mesh.calc_loop_triangles()
    co = numpy.empty(len(mesh.vertices) * 3, numpy.float32)
    mesh.vertices.foreach_get("co", co)
    tri = numpy.empty(len(mesh.loop_triangles) * 3, numpy.int32)
    mesh.loop_triangles.foreach_get("vertices", tri)
    w = numpy.array(o.matrix_world)
    co = co.reshape(-1, 3) @ w[:3, :3].T + w[:3, 3]
    tri = tri.reshape(-1, 3)
    tri = tri[co[tri][:, :, 2].max(axis=1) > top]
    if not len(tri):
        continue
    used, tri = numpy.unique(tri, return_inverse=True)
    co = co[used]
    tree = BVHTree.FromPolygons(co.tolist(), tri.reshape(-1, 3).tolist(), all_triangles=True)
    count += len(used)
    kept += 1
    (left, near), (right, far) = co[:, :2].min(axis=0), co[:, :2].max(axis=0)
    for row in range(max(0, int((near - y0) / cell) - 1), min(N, int((far - y0) / cell) + 2)):
        y = y0 + (row + 0.5) * cell
        for column in range(max(0, int((left - x0) / cell) - 1), min(N, int((right - x0) / cell) + 2)):
            hit = tree.ray_cast((x0 + (column + 0.5) * cell, y, top + 400), down, 400.0)[3]
            if hit is not None:
                over[row, column] = max(over[row, column], 400.0 - hit)
print("WET pieces", kept, "corners", count, flush=True)
d = numpy.empty(N * N * 4, numpy.float32)
deep.pixels.foreach_get(d)
d = d.reshape(N, N, 4)
out_of_it = numpy.isfinite(over)
d[out_of_it, :3] = numpy.minimum(over[out_of_it], 20.0)[:, None]
deep.pixels.foreach_set(d.ravel())
deep.update()
deep.pack()
print("WET out of the water", round(float(out_of_it.mean()), 4), "of the picture", flush=True)
print("WET built", flush=True)
