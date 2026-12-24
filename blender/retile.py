"""A scaled Forge block's swatches, repeated as often as the game repeats them.

A Forge block's swatches (its floor's panels) repeat over its first UV set (UV0), which runs with the block: one panel
to an engine unit of the largest block, along both axes of a face. Scaling a mesh carries its UV set along, so a block
scaled 0.72 by 0.97 came out with panels 0.72 by 0.97 of a unit. The game does not draw it so: measured on a court's
floor (a block of those scales) in the game's own pictures, its panels are square and an engine unit a side, their
seams on whole units from the block's middle. So the game repeats a scaled block's swatches by the block's size, not
by its mesh's: what UV0 would be on a block built that size. (Measured, and the mechanism inferred from it: the
shader's own code for it was not read. The game's hard light shader does read the object's scales for the same
purpose: hardlight.face_scale.)

That is per face and per placed object: each axis of a face's UV0 is stretched by as much as the object's scales
stretch the direction it runs along on that face (stretch), about where the object's own middle falls in the face's
UV0 (middle): the seams stay where they are counted from, as the game's floor has one along each of its middle lines.
So each scaled object that wears a coating gets a mesh of its own (court.py)."""
import numpy

# A scale this near 1 is not one: the mesh is shared as it is
UNSCALED = 1e-4


def scaled(scale):
    """Whether an object of these scales shows its mesh at another size along some axis."""
    return any(abs(abs(s) - 1.0) > UNSCALED for s in scale)


def _axes(positions, uvs, starts):
    """Where a step of one in u, and in v, leads on each face (its first three corners), and the faces that have no
    area in their UV set: (face, 3), (face, 3), (face,)."""
    e1, e2 = positions[starts + 1] - positions[starts], positions[starts + 2] - positions[starts]
    d1, d2 = uvs[starts + 1] - uvs[starts], uvs[starts + 2] - uvs[starts]
    det = d1[:, 0] * d2[:, 1] - d1[:, 1] * d2[:, 0]
    flat = numpy.abs(det) < 1e-12
    det = numpy.where(flat, 1.0, det)[:, None]
    return (e1 * d2[:, 1:2] - e2 * d1[:, 1:2]) / det, (e2 * d1[:, 0:1] - e1 * d2[:, 0:1]) / det, flat


def _dot(a, b):
    """The dot product of each row of `a` with the same row of `b`."""
    return numpy.sum(a * b, axis=1)


def _read(positions, uvs, starts):
    return numpy.asarray(positions, dtype=numpy.float64), numpy.asarray(uvs, dtype=numpy.float64), numpy.asarray(starts, dtype=numpy.int64)


def stretch(positions, uvs, starts, scale):
    """How much longer each axis of UV0 gets on each face of a mesh scaled by `scale` (x, y, z): for a face (its first
    three corners: `starts` is each face's first corner among `positions` (corner, 3) and `uvs` (corner, 2)), the length
    of the direction u runs along once scaled over its length before, and v's: (face, 2). A face whose corners do not
    span its UV set (no area in it) keeps its own: 1, 1."""
    positions, uvs, starts = _read(positions, uvs, starts)
    size = numpy.abs(numpy.asarray(scale, dtype=numpy.float64))
    along_u, along_v, flat = _axes(positions, uvs, starts)
    out = numpy.ones((len(starts), 2))
    for axis, along in enumerate((along_u, along_v)):
        before, after = numpy.linalg.norm(along, axis=1), numpy.linalg.norm(along * size, axis=1)
        known = ~flat & (before > 1e-12)
        out[known, axis] = after[known] / before[known]
    return out


def grimed(positions, uvs, own, starts, totals, scale):
    """What the grime of an object scaled by `scale` is read through: the set its own pictures are (`own`, a row for
    each corner: UV1), about the picture's middle, by as much as each face is stretched along its UV0's axes (`uvs`,
    as they were before retiled: stretch). Exact, but for one thing: the game's vertex shader hands on the length its
    object's matrix gives the corner's tangent and bitangent, and the layered shader scales its grime's coordinates by
    them so. Inferred: that the tangent runs along UV0's u (the swatches, scaled by the same two numbers, are measured
    so: retiled)."""
    factor = numpy.repeat(stretch(positions, uvs, starts, scale), numpy.asarray(totals, dtype=numpy.int64), axis=0)
    return (numpy.asarray(own, dtype=numpy.float64) - 0.5) * factor + 0.5


def middle(positions, uvs, starts):
    """Where the mesh's own middle (its origin) falls in each face's UV0, the face's plane carried on to it: (face, 2).
    A face without area in its UV set has its first corner's."""
    positions, uvs, starts = _read(positions, uvs, starts)
    along_u, along_v, flat = _axes(positions, uvs, starts)
    # The origin from the first corner, as steps along u and v (least squares: what lies off the plane is left out)
    uu, uv, vv = _dot(along_u, along_u), _dot(along_u, along_v), _dot(along_v, along_v)
    to = -positions[starts]
    tu, tv = _dot(to, along_u), _dot(to, along_v)
    det = uu * vv - uv * uv
    known = ~flat & (numpy.abs(det) > 1e-18)
    det = numpy.where(known, det, 1.0)
    steps = numpy.column_stack([(tu * vv - tv * uv) / det, (tv * uu - tu * uv) / det])
    return uvs[starts] + numpy.where(known[:, None], steps, 0.0)


def retiled(positions, uvs, starts, totals, scale):
    """A mesh's UV0 (`uvs`, a row for each corner) for an object scaled by `scale`: each face's stretched by as much
    as the scales stretch it (stretch), about where the object's middle falls in it (middle). `starts` and `totals`
    are each face's first corner and how many it has."""
    uvs = numpy.asarray(uvs, dtype=numpy.float64)
    totals = numpy.asarray(totals, dtype=numpy.int64)
    factor = numpy.repeat(stretch(positions, uvs, starts, scale), totals, axis=0)
    about = numpy.repeat(middle(positions, uvs, starts), totals, axis=0)
    return about + (uvs - about) * factor


def followed(positions, moved, uvs, starts, totals):
    """A mesh's UV0 (`uvs`, a row for each corner) for a mesh whose corners went from `positions` to `moved` other
    than by one scale (a telescoping object's, built piece by piece): each corner's goes as far as its own move is
    along its face's u and v, so the swatches repeat as often over a length as before. For a mesh scaled about its
    origin that is retiled's."""
    positions, uvs, starts = _read(positions, uvs, starts)
    totals = numpy.asarray(totals, dtype=numpy.int64)
    along_u, along_v, flat = _axes(positions, uvs, starts)
    uu, uv, vv = _dot(along_u, along_u), _dot(along_u, along_v), _dot(along_v, along_v)
    det = uu * vv - uv * uv
    known = ~flat & (numpy.abs(det) > 1e-18)
    det = numpy.where(known, det, 1.0)
    along_u, along_v, uu, uv, vv, det, known = (numpy.repeat(each, totals, axis=0) for each in (along_u, along_v, uu, uv, vv, det, known))
    by = numpy.asarray(moved, dtype=numpy.float64) - positions
    tu, tv = _dot(by, along_u), _dot(by, along_v)
    steps = numpy.column_stack([(tu * vv - tv * uv) / det, (tv * uu - tu * uv) / det])
    return uvs + numpy.where(known[:, None], steps, 0.0)


def _numbers(items, name, width, kind):
    """A Blender collection's property `name` as rows of `width` numbers."""
    flat = numpy.empty(len(items) * width, dtype=kind)
    items.foreach_get(name, flat)
    return flat.reshape(-1, width) if width > 1 else flat


def apply(mesh, layer, scale, own=None, grime=None):
    """Stretches the UV layer `layer` of a Blender mesh in place for an object scaled by `scale` (retiled); with
    `grime`, first gives it a layer of that name, the last, what its grime is read through (grimed: `own` stretched)."""
    corners = _numbers(mesh.loops, "vertex_index", 1, numpy.int32)
    positions = _numbers(mesh.vertices, "co", 3, numpy.float32)[corners]
    starts, totals = _numbers(mesh.polygons, "loop_start", 1, numpy.int32), _numbers(mesh.polygons, "loop_total", 1, numpy.int32)
    data = mesh.uv_layers[layer].data
    if grime:
        through = grimed(positions, _numbers(data, "uv", 2, numpy.float32), _numbers(mesh.uv_layers[own].data, "uv", 2, numpy.float32), starts, totals, scale)
        mesh.uv_layers.new(name=grime, do_init=False).data.foreach_set("uv", numpy.asarray(through, dtype=numpy.float32).ravel())
        data = mesh.uv_layers[layer].data  # a new layer moves the others' data
    out = retiled(positions, _numbers(data, "uv", 2, numpy.float32), starts, totals, scale)
    data.foreach_set("uv", numpy.asarray(out, dtype=numpy.float32).ravel())
