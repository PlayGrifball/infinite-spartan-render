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
stretch the direction it runs along on that face (stretch), about UV0's origin, which a block has at its middle. So
each scaled object that wears a coating gets a mesh of its own (court.py)."""
import numpy

# A scale this near 1 is not one: the mesh is shared as it is
UNSCALED = 1e-4
# Blender holds a UV set's v as 1 - the game's (Ekur's import, and the glTF exporter back): the game's origin is its v = 1
V_ORIGIN = 1.0


def scaled(scale):
    """Whether an object of these scales shows its mesh at another size along some axis."""
    return any(abs(abs(s) - 1.0) > UNSCALED for s in scale)


def stretch(positions, uvs, starts, scale):
    """How much longer each axis of UV0 gets on each face of a mesh scaled by `scale` (x, y, z): for a face (its first
    three corners: `starts` is each face's first corner among `positions` (corner, 3) and `uvs` (corner, 2)), the length
    of the direction u runs along once scaled over its length before, and v's: (face, 2). A face whose corners do not
    span its UV set (no area in it) keeps its own: 1, 1."""
    positions, uvs = numpy.asarray(positions, dtype=numpy.float64), numpy.asarray(uvs, dtype=numpy.float64)
    starts = numpy.asarray(starts, dtype=numpy.int64)
    size = numpy.abs(numpy.asarray(scale, dtype=numpy.float64))
    e1, e2 = positions[starts + 1] - positions[starts], positions[starts + 2] - positions[starts]
    d1, d2 = uvs[starts + 1] - uvs[starts], uvs[starts + 2] - uvs[starts]
    det = d1[:, 0] * d2[:, 1] - d1[:, 1] * d2[:, 0]
    flat = numpy.abs(det) < 1e-12
    det = numpy.where(flat, 1.0, det)[:, None]
    # Where a step of one in u, and in v, leads on the face
    along_u = (e1 * d2[:, 1:2] - e2 * d1[:, 1:2]) / det
    along_v = (e2 * d1[:, 0:1] - e1 * d2[:, 0:1]) / det
    out = numpy.ones((len(starts), 2))
    for axis, along in enumerate((along_u, along_v)):
        before, after = numpy.linalg.norm(along, axis=1), numpy.linalg.norm(along * size, axis=1)
        known = ~flat & (before > 1e-12)
        out[known, axis] = after[known] / before[known]
    return out


def retiled(positions, uvs, starts, totals, scale):
    """A mesh's UV0 (as Blender holds it: `uvs`, a row for each corner) for an object scaled by `scale`: each face's
    stretched about the game's origin by as much as the scales stretch it (stretch). `starts` and `totals` are each
    face's first corner and how many it has."""
    uvs = numpy.asarray(uvs, dtype=numpy.float64)
    factor = numpy.repeat(stretch(positions, uvs, starts, scale), numpy.asarray(totals, dtype=numpy.int64), axis=0)
    out = uvs.copy()
    out[:, 0] = uvs[:, 0] * factor[:, 0]
    out[:, 1] = V_ORIGIN - (V_ORIGIN - uvs[:, 1]) * factor[:, 1]
    return out
