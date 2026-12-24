"""A telescoping Forge object's mesh, built as the game builds the object: piece by piece.

The game does not scale a block, a post or a wedge it stores as a telescoping asset: it keeps the object's corner
pieces at the model's size, moves them apart, and stretches the face and edge pieces between them (forge.pieces, from
the object's telescoping tag). The court shows the object's one model, so its mesh is taken apart the same way: along
each axis, what lies below the band between the corner pieces moves with the low corners, what lies above it with the
high ones, and only the band stretches. The box is the scaled model's; a trim along an edge keeps its width."""
import numpy

import retile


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


def apply(mesh, axes, layer=None, own=None, grime=None):
    """Moves a Blender mesh's vertices in place to where the pieces put them (remapped) and, with `layer`, carries
    that UV layer along (retile.followed): its swatches repeat over the built object as over the model. With `grime`
    the mesh gets a layer of that name, the last: `own`, the set the object's own pictures are read through, carried
    along the same way, which its grime is read through. The game's pieces are objects of their own, each with its scale:
    the face piece of the block under a court's walls is 0.04 units wide and 545 times as long, and the layered shader
    multiplies its UV1 by that for the grime (exact), so the grime repeats over the built object as over the model."""
    vertices = retile._numbers(mesh.vertices, "co", 3, numpy.float32)
    moved = remapped(vertices, axes)
    carried = [(layer, layer)] if layer is not None else []
    if grime is not None:
        mesh.uv_layers.new(name=grime, do_init=False)
        carried.append((own, grime))
    if carried:
        corners = retile._numbers(mesh.loops, "vertex_index", 1, numpy.int32)
        starts, totals = retile._numbers(mesh.polygons, "loop_start", 1, numpy.int32), retile._numbers(mesh.polygons, "loop_total", 1, numpy.int32)
        for read, written in carried:
            out = retile.followed(vertices[corners], moved[corners], retile._numbers(mesh.uv_layers[read].data, "uv", 2, numpy.float32), starts, totals)
            mesh.uv_layers[written].data.foreach_set("uv", numpy.asarray(out, dtype=numpy.float32).ravel())
    mesh.vertices.foreach_set("co", numpy.asarray(moved, dtype=numpy.float32).ravel())
    mesh.update()
