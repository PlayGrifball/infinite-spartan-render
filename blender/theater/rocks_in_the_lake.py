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
points, corners, kept, count = [], [], 0, 0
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
    corners.append(tri.reshape(-1, 3) + count)
    points.append(co[used])
    count += len(used)
    kept += 1
tree = BVHTree.FromPolygons(numpy.concatenate(points).tolist(), numpy.concatenate(corners).tolist(), all_triangles=True)
print("WET pieces", kept, "corners", count, flush=True)
deep = bpy.data.images["lake depth"]
N = deep.size[0]
d = numpy.empty(N * N * 4, numpy.float32)
deep.pixels.foreach_get(d)
d = d.reshape(N, N, 4)
x0, y0, cell, down, found = (low[0] + high[0]) / 2 - wide / 2, (low[1] + high[1]) / 2 - wide / 2, wide / N, Vector((0, 0, -1)), 0
for row in range(N):
    y = y0 + (row + 0.5) * cell
    for column in range(N):
        hit = tree.ray_cast((x0 + (column + 0.5) * cell, y, top + 400), down, 400.0)[3]
        if hit is not None:
            d[row, column, :3] = min(400.0 - hit, 20.0)
            found += 1
deep.pixels.foreach_set(d.ravel())
deep.update()
deep.pack()
print("WET out of the water", round(found / N / N, 4), "of the picture", flush=True)
print("WET built", flush=True)
