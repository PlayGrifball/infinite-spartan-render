"""A telescoping Forge object's mesh, built as the game builds the object: piece by piece.

The game does not scale a block, a post or a wedge it stores as a telescoping asset: it keeps the object's corner
pieces at the model's size, moves them apart, and stretches the face and edge pieces between them (forge.pieces, from
the object's telescoping tag). The court shows the object's one model, so its mesh is taken apart the same way: along
each axis, what lies below the band between the corner pieces moves with the low corners, what lies above it with the
high ones, and only the band stretches. The box is the scaled model's; a trim along an edge keeps its width.

A block that wears a coating is cut where the pieces meet (pieced), for in the game each piece is an object of its own
with a scale of its own, and its layered shader reads its swatches and its grime at (set - 0.5) * lengths + 0.5, the
lengths its scale gives a corner's tangent and bitangent (retile; exact: vertex shader 1440994712). Those lengths carry
the game's own ROUNDING, copied here on purpose (lengths): a tangent is stored in 8 bits a number, whose nearest to zero
reads back as 0.003 with the shader's constants. On a piece stretched 545 times along its u that spills into the length
of its bitangent: 1.89 on the flat, 2.32 to 2.49 where its normals turn toward the bevel, where 1 is meant. So the
swatches on the upper edge piece of the blocks under a court's walls, most of what one sees of them, repeat about twice
as densely upward as they were made to, and unevenly: fine grain in the game's pictures, where lengths without the
rounding show clean panels.

Exact, read from the game: the shader's formula and constants, the pieces' scales, the stored tangents and normals of the
two upper edge pieces. Inferred: that the graphics card hands the shader a stored byte over 255; that the model's normals
and the direction its u runs in are its pieces'; and, for every other piece, that it is turned so that the zeros of its
tangent add up as those two pieces' do (an edge piece is one mesh turned to its place: where its zeros point depends on
the turn)."""
import numpy

import retile

# What the game's vertex shader makes of a stored number (0..1): times the one, less the other (exact). Made for normals
# in 10 bits, whose 512 of 1023 it turns into 0
_TIMES, _LESS = 2.0019569396972656, 1.0019569396972656
NORMAL_STEPS, TANGENT_STEPS = 1023, 255
# A corner this near a cut lies on it
_ON = 1e-6


def remapped(positions, axes):
    """The corners of a mesh (`positions`, rows of x, y, z) where the pieces put them: `axes` has for each axis (from,
    to, where from goes, where to goes); below `from` and above `to` a corner moves as they do, between them it
    is carried along evenly."""
    positions = numpy.asarray(positions, dtype=numpy.float64)
    out = numpy.empty_like(positions)
    for axis, (start, end, lower, upper) in enumerate(axes):
        at = positions[:, axis]
        between = lower + (at - start) * ((upper - lower) / (end - start) if end > start else 0.0)
        out[:, axis] = numpy.where(at <= start, at + (lower - start), numpy.where(at >= end, at + (upper - end), between))
    return out


def _unit(vectors):
    return vectors / numpy.maximum(numpy.linalg.norm(vectors, axis=-1, keepdims=True), 1e-12)


def as_stored(vectors, steps):
    """Unit vectors as the game's vertex shader reads them back from `steps` steps a number."""
    kept = numpy.round((numpy.asarray(vectors, dtype=numpy.float64) + 1) / 2 * steps) / steps
    return _unit(numpy.maximum(kept * _TIMES - _LESS, -1.0))


def lengths(tangents, normals, scales):
    """The lengths `scales` gives the stored tangent and bitangent of each corner (rows of x, y, z): (corner, 2)."""
    tangents = numpy.asarray(tangents, dtype=numpy.float64)
    along, up = as_stored(tangents, TANGENT_STEPS), as_stored(normals, NORMAL_STEPS)
    # What a stored zero reads back as points the way that adds to the bitangent (inferred for most pieces: see the top)
    zero = numpy.abs(tangents) < 1 / TANGENT_STEPS
    along = numpy.where(zero, numpy.abs(along) * numpy.where(numpy.cross(tangents, up) < 0, -1.0, 1.0), along)
    across = _unit(numpy.cross(up, along))
    return numpy.column_stack([numpy.linalg.norm(each * scales, axis=1) for each in (along, across)])


def _shared(shares, values):
    """What corners have that lie in a triangle by `shares` of its three corners, whose `values` (triangle, corner, any) are."""
    return numpy.einsum("tcs,tsx->tcx", shares, values)


def _cut_one(shares, places, axis, at):
    """Triangles cut by the plane where `axis` is `at`: `shares` (triangle, corner, share of each corner of the one it
    came from) and `places` (triangle, corner, xyz) give (triangle it was, shares) of those there are after it."""
    side = places[:, :, axis] - at
    side = numpy.where(numpy.abs(side) < _ON, 0.0, side)
    crossed = (side.min(axis=1) < 0) & (side.max(axis=1) > 0)
    source, out = [numpy.flatnonzero(~crossed)], [shares[~crossed]]
    for t in numpy.flatnonzero(crossed):
        ring = []
        for i in range(3):
            j = (i + 1) % 3
            ring.append((side[t, i], shares[t, i]))
            if side[t, i] * side[t, j] < 0:
                far = side[t, i] / (side[t, i] - side[t, j])
                ring.append((0.0, shares[t, i] + far * (shares[t, j] - shares[t, i])))
        for part in ([share for d, share in ring if d <= 0], [share for d, share in ring if d >= 0]):
            fan = [[part[0], part[k], part[k + 1]] for k in range(1, len(part) - 1)]
            source.append(numpy.full(len(fan), t))
            out.append(numpy.array(fan))
    return numpy.concatenate(source), numpy.concatenate(out)


def pieced(places, normals, uvs, axes):
    """A model's triangles (`places` (triangle, corner, xyz), `normals` the same, `uvs` its UV0 (triangle, corner, 2))
    cut where the game's pieces meet (`axes`: remapped). For each triangle there is then: the one it is of, the share
    each of its corners has of that one's three (triangle, corner, 3), and the two lengths its piece's scale gives each
    corner's tangent and bitangent (lengths; triangle, corner, 2)."""
    places, normals, uvs = (numpy.asarray(each, dtype=numpy.float64) for each in (places, normals, uvs))
    source, shares = numpy.arange(len(places)), numpy.broadcast_to(numpy.eye(3), (len(places), 3, 3))
    for axis, (start, end, _, _) in enumerate(axes):
        for at in (start, end):
            was, shares = _cut_one(shares, _shared(shares, places[source]), axis, at)
            source = source[was]
    middles = _shared(shares, places[source]).mean(axis=1)
    scales = numpy.ones_like(middles)
    for axis, (start, end, lower, upper) in enumerate(axes):
        if end > start:
            scales[(middles[:, axis] > start) & (middles[:, axis] < end), axis] = (upper - lower) / (end - start)
    corners = places[source].reshape(-1, 3)
    along, _, _ = retile._axes(corners, uvs[source].reshape(-1, 2), numpy.arange(0, len(corners), 3))
    facing = _unit(_shared(shares, normals[source]))
    long = lengths(numpy.repeat(_unit(along), 3, axis=0), facing.reshape(-1, 3), numpy.repeat(scales, 3, axis=0))
    return source, shares, long.reshape(-1, 3, 2)


def coated(bpy, mesh, axes, layer, own, grime):
    """A new Blender mesh: the coated `mesh` built to size piece by piece (pieced, remapped), its UV layer `layer` read
    as the game reads its swatches' set, and a layer `grime` more, the last: `own`, the set its own pictures are read
    through, as the game reads its grime's. Its other layers, materials and normals are the model's."""
    mesh.calc_loop_triangles()
    loops = retile._numbers(mesh.loop_triangles, "loops", 3, numpy.int32)
    polygons = retile._numbers(mesh.loop_triangles, "polygon_index", 1, numpy.int32)
    vertices = retile._numbers(mesh.vertices, "co", 3, numpy.float32)
    places = vertices[retile._numbers(mesh.loops, "vertex_index", 1, numpy.int32)][loops].astype(numpy.float64)
    normals = retile._numbers(mesh.corner_normals, "vector", 3, numpy.float32)[loops].astype(numpy.float64)
    sets = {each.name: retile._numbers(each.data, "uv", 2, numpy.float32)[loops].astype(numpy.float64) for each in mesh.uv_layers}
    source, shares, long = pieced(places, normals, sets[layer], axes)

    def carried(values):
        return _shared(shares, values[source]).reshape(-1, values.shape[-1])

    found, corners = numpy.unique(numpy.round(remapped(carried(places), axes), 6), axis=0, return_inverse=True)
    corners = corners.reshape(-1, 3)
    # A triangle with two corners on one place covers nothing, and Blender 5.0.1 crashes when a mesh with one is given normals
    whole = (corners != numpy.roll(corners, 1, axis=1)).all(axis=1)
    corners, source, shares, long = corners[whole], source[whole], shares[whole], long[whole]
    made = bpy.data.meshes.new(mesh.name)
    made.from_pydata(found.tolist(), [], corners.tolist())
    for material in mesh.materials:
        made.materials.append(material)
    made.polygons.foreach_set("material_index", retile._numbers(mesh.polygons, "material_index", 1, numpy.int32)[polygons][source])
    made.polygons.foreach_set("use_smooth", numpy.ones(len(source), dtype=bool))
    long = long.reshape(-1, 2)
    for name, read in [*((name, name) for name in sets), (grime, own)]:
        uvs = carried(sets[read])
        if name in (layer, grime):
            uvs = (uvs - 0.5) * long + 0.5
        made.uv_layers.new(name=name, do_init=False).data.foreach_set("uv", uvs.astype(numpy.float32).ravel())
    made.normals_split_custom_set(_unit(carried(normals)).tolist())
    return made


def apply(mesh, axes):
    """Moves a Blender mesh's vertices in place to where the pieces put them (remapped)."""
    moved = remapped(retile._numbers(mesh.vertices, "co", 3, numpy.float32), axes)
    mesh.vertices.foreach_set("co", numpy.asarray(moved, dtype=numpy.float32).ravel())
    mesh.update()
