"""A scaled Forge block's swatches, repeated as often as the game repeats them.

A Forge block's swatches (its floor's panels) repeat over its first UV set (UV0), which runs with the block: one panel
to an engine unit of the largest block, along both axes of a face. The game's layered shader does not read that set as a
scaled object carries it along: it reads

    uv = (uv0 - 0.5) * scale + 0.5

(exact: pixel shader 1172209746, one branch per layer; `scale` is what the vertex shader hands on, the lengths the
object's matrix gives a corner's tangent and bitangent). So a block scaled 0.72 by 0.97 shows as many panels as one built
that size would, and their seams are counted from the 0.5 of its UV0, wherever that lies on the block: on a court's floor
0.39 of a panel along the court and 0.14 across it from the block's middle, as the game's own pictures have them.

A layer of an object's material can leave an axis out (its `uvScaleOption`: ONE_AXIS, UNSCALED). The court file has one
set of coordinates for all of an object's layers: the first layer's, which covers most of it.

That is per face and per placed object, so each scaled object that wears a coating gets a mesh of its own (court.py)."""
import numpy

# A scale this near 1 is not one: the mesh is shared as it is
UNSCALED = 1e-4
# The first layer's uvScaleOption of a Forge object's own material, and what it leaves as UV0 has it: v, u, or both (exact:
# the shader's branches). Any other number scales both.
SCALED, KEEPS_V, KEEPS_U, UNSCALED_LAYER = 0, 1, 2, 3
# The materials of Forge's objects (their `mat ` tags' ids) that set one, read from the tags of all 2617 of them
# (exe 6.10026.19225.0)
KEEPS_V_IDS = frozenset((
    -2066403516, -2054300558, -1993127778, -1972002521, -1970658639, -1926076283, -1887792619, -1843899927,
    -1838113597, -1769254572, -1767482441, -1727132064, -1710957518, -1709308443, -1708500023, -1638546320,
    -1623312340, -1616277112, -1594550790, -1572956134, -1566016989, -1537108962, -1519787031, -1507482994,
    -1491837759, -1452127865, -1433080236, -1203534082, -1183595433, -1161021700, -1143543747, -1092307408,
    -1072732154, -926167454, -870297765, -857170311, -782959533, -762372477, -731457169, -722439807, -678654110,
    -629931872, -529310827, -516548461, -443267082, -412982483, -396429012, -297859696, -288573432, -273465459,
    -199282258, -183456007, -180210265, -129620968, -92223647, -80763794, -52167415, 85215879, 97879005, 119832238,
    230110578, 255367648, 354013940, 421021441, 448237179, 505655311, 519015233, 534808309, 706698461, 753386080,
    784875815, 809283301, 883049431, 886300092, 934238369, 939721375, 1028472471, 1105163486, 1105418424, 1128503976,
    1147925322, 1153899469, 1166224220, 1214034308, 1227707385, 1414856548, 1423012915, 1468884193, 1558745182,
    1563316038, 1637443419, 1638671054, 1643449489, 1644643892, 1724183078, 1741063666, 1800072430, 1810135857,
    1838455589, 1841361371, 1900921565, 1943216997, 1946029250, 1963675097, 2029346137, 2091809553,
))
KEEPS_U_IDS = frozenset((
    -1779029668, -1754725621, -1618784531, -1300308109, -1168997446, -1143344669, -1126265101, -1048663351,
    -810533403, -746168217, -336413689, -194165408, -2544979, 232336236, 251630490, 326859643, 332518912, 340503052,
    500532021, 676557463, 702661769, 946961651, 1374384486, 1806011744, 1948474244,
))
UNSCALED_IDS = frozenset((
    -2098330621, -1854134109, -1742907114, -1685433360, -1651796496, -1613226666, -1544289683, -1434487477,
    -1374996160, -1263378270, -1115020263, -1032204190, -943378227, -846649125, -654171460, -637330638, -552970131,
    -466577777, -453582283, -403852575, -326714251, -211959373, -197272703, -93141247, 105087071, 118599149,
    161205094, 165233784, 206594317, 220078770, 435555595, 790985266, 954979612, 1027530457, 1214391888, 1261671492,
    1289318137, 1338310082, 1484588209, 1543728914, 1593719176, 1654253112, 1731057231, 1913700867,
))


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


def option(name):
    """What the first layer of a Forge object's own material (named by its id, as Ekur names it: "439925141.001") leaves
    unscaled: its uvScaleOption, 0 for none."""
    try:
        number = int(str(name).split(".")[0])
    except ValueError:
        return SCALED
    return UNSCALED_LAYER if number in UNSCALED_IDS else KEEPS_V if number in KEEPS_V_IDS else KEEPS_U if number in KEEPS_U_IDS else SCALED


def retiled(positions, uvs, starts, totals, scale, options=None):
    """A mesh's UV0 (`uvs`, a row for each corner) for an object scaled by `scale`: each face's stretched by as much
    as the scales stretch it (stretch), about the middle of the picture (0.5), as the game's shader does; but for the axes
    its material leaves out (`options`: one for each face, option). `starts` and `totals` are each face's first corner
    and how many it has."""
    uvs = numpy.asarray(uvs, dtype=numpy.float64)
    factor = stretch(positions, uvs, starts, scale)
    if options is not None:
        options = numpy.asarray(options)
        factor[(options == KEEPS_U) | (options == UNSCALED_LAYER), 0] = 1.0
        factor[(options == KEEPS_V) | (options == UNSCALED_LAYER), 1] = 1.0
    return (uvs - 0.5) * numpy.repeat(factor, numpy.asarray(totals, dtype=numpy.int64), axis=0) + 0.5


def followed(positions, moved, uvs, starts, totals):
    """A mesh's UV0 (`uvs`, a row for each corner) for a mesh whose corners went from `positions` to `moved` other
    than by one scale (a telescoping object's, built piece by piece): each corner's goes as far as its own move is
    along its face's u and v, so the swatches repeat as often over a length as before."""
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


def apply(mesh, layer, scale, own=None, grime=None, options=()):
    """Stretches the UV layer `layer` of a Blender mesh in place for an object scaled by `scale` (retiled; `options`: each
    of the mesh's materials' option, none said: SCALED); with
    `grime`, first gives it a layer of that name, the last, what its grime is read through (grimed: `own` stretched)."""
    corners = _numbers(mesh.loops, "vertex_index", 1, numpy.int32)
    positions = _numbers(mesh.vertices, "co", 3, numpy.float32)[corners]
    starts, totals = _numbers(mesh.polygons, "loop_start", 1, numpy.int32), _numbers(mesh.polygons, "loop_total", 1, numpy.int32)
    data = mesh.uv_layers[layer].data
    if grime:
        through = grimed(positions, _numbers(data, "uv", 2, numpy.float32), _numbers(mesh.uv_layers[own].data, "uv", 2, numpy.float32), starts, totals, scale)
        mesh.uv_layers.new(name=grime, do_init=False).data.foreach_set("uv", numpy.asarray(through, dtype=numpy.float32).ravel())
        data = mesh.uv_layers[layer].data  # a new layer moves the others' data
    each = numpy.asarray([*options, SCALED])[numpy.minimum(_numbers(mesh.polygons, "material_index", 1, numpy.int32), len(options))]
    out = retiled(positions, _numbers(data, "uv", 2, numpy.float32), starts, totals, scale, each)
    data.foreach_set("uv", numpy.asarray(out, dtype=numpy.float32).ravel())
