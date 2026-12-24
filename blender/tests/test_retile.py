import numpy

import retile


def face(u_axis, v_axis, origin=(0.0, 0.0, 0.0), repeats=1.0):
    """A triangle whose u runs along one axis of the mesh and its v along another, `repeats` to a unit."""
    origin, u_axis, v_axis = (numpy.array(a, dtype=float) for a in (origin, u_axis, v_axis))
    positions = numpy.array([origin, origin + u_axis, origin + v_axis])
    return positions, numpy.array([[positions[k] @ u_axis, positions[k] @ v_axis] for k in range(3)]) * repeats


def test_an_object_is_scaled_when_any_axis_is_not_one():
    assert not retile.scaled((1.0, 1.0, 1.0))
    assert not retile.scaled((1.0, -1.0, 1.00001)), "a mirrored object shows its mesh at its own size"
    assert retile.scaled((0.72, 0.97, 1.0))


def test_a_floor_stretches_each_axis_by_the_scale_it_runs_along():
    # The court's floor: u runs along the block's y, v against its x
    positions, uvs = face((0.0, 1.0, 0.0), (-1.0, 0.0, 0.0))
    assert numpy.allclose(retile.stretch(positions, uvs, [0], (0.72, 0.97, 1.0)), [[0.97, 0.72]])


def test_a_side_face_takes_the_two_scales_it_spans():
    positions, uvs = face((1.0, 0.0, 0.0), (0.0, 0.0, 1.0), origin=(0.0, 16.0, 0.0), repeats=1.25)
    assert numpy.allclose(retile.stretch(positions, uvs, [0], (2.0, 3.0, 5.0)), [[2.0, 5.0]])


def test_a_slanted_axis_stretches_by_the_length_it_gains():
    # u runs along the diagonal of x and y: scaled 3 and 1 it is sqrt(10) / sqrt(2) as long
    positions, uvs = face((1.0, 1.0, 0.0), (0.0, 0.0, 1.0))
    assert numpy.allclose(retile.stretch(positions, uvs, [0], (3.0, 1.0, 1.0)), [[numpy.sqrt(5.0), 1.0]])


def test_a_mirrored_object_stretches_as_its_size():
    positions, uvs = face((1.0, 0.0, 0.0), (0.0, 1.0, 0.0))
    assert numpy.allclose(retile.stretch(positions, uvs, [0], (-2.0, 0.5, 1.0)), [[2.0, 0.5]])


def test_a_face_without_area_in_its_uv_set_keeps_its_own():
    positions = numpy.array([[0.0, 0.0, 0.0], [1.0, 0.0, 0.0], [0.0, 1.0, 0.0]])
    uvs = numpy.array([[0.25, 0.5], [0.25, 0.5], [0.25, 0.5]])
    assert numpy.allclose(retile.stretch(positions, uvs, [0], (2.0, 3.0, 5.0)), [[1.0, 1.0]])


def test_a_scaled_floor_repeats_once_a_unit_of_its_size_about_the_half_of_its_uv_set():
    # A 32-unit floor's quarter, one panel to a unit; scaled 0.72 by 0.97 its far corner is 11.52 and 15.52 units out
    positions = numpy.array([[0.0, 0.0, 0.0], [0.0, 16.0, 0.0], [-16.0, 0.0, 0.0]])
    uvs = numpy.array([[20.0, 1.0], [36.0, 1.0], [20.0, 17.0]])  # u along y, v against x; the block's middle at (20, 1), as the game's floor has it
    out = retile.retiled(positions, uvs, [0], [3], (0.72, 0.97, 1.0))
    middle = numpy.array([19.5 * 0.97 + 0.5, 0.5 * 0.72 + 0.5])
    assert numpy.allclose(out, middle + [[0.0, 0.0], [16.0 * 0.97, 0.0], [0.0, 16.0 * 0.72]]), "the far corners are as many panels out as units"
    # Measured in five in-game pictures, in panels: the seams lie this far from where they were counted from the middle
    assert numpy.allclose((middle - [20.0, 1.0]) % 1.0, [0.415, 0.86]), "0.39 (scale 0.96875) and -0.14 of a panel"


def test_a_materials_first_layer_can_leave_an_axis_unscaled():
    positions, uvs = face((1.0, 0.0, 0.0), (0.0, 1.0, 0.0))
    three = numpy.vstack([positions] * 4), numpy.vstack([uvs] * 4), [0, 3, 6, 9], [3] * 4
    out = retile.retiled(*three, (3.0, 2.0, 1.0), [retile.SCALED, retile.KEEPS_V, retile.KEEPS_U, retile.UNSCALED_LAYER])
    u, v = [-1.0, 2.0, -1.0], [-0.5, -0.5, 1.5]
    assert numpy.allclose(out[:3], numpy.column_stack([u, v]))
    assert numpy.allclose(out[3:6], numpy.column_stack([u, uvs[:, 1]])) and numpy.allclose(out[6:9], numpy.column_stack([uvs[:, 0], v]))
    assert numpy.allclose(out[9:], uvs)


def test_a_material_is_known_by_the_id_ekur_names_it_by():
    assert retile.option("-1685433360") == retile.option("-1685433360.004") == retile.UNSCALED_LAYER, "an open barrel's"
    assert retile.option("85215879") == retile.KEEPS_V and retile.option("232336236") == retile.KEEPS_U
    assert retile.option("439925141") == retile.option("Material") == retile.option(None) == retile.SCALED


def test_each_face_is_stretched_on_its_own():
    top, top_uv = face((0.0, 1.0, 0.0), (-1.0, 0.0, 0.0))
    side, side_uv = face((1.0, 0.0, 0.0), (0.0, 0.0, 1.0))
    out = retile.retiled(numpy.vstack([top, side]), numpy.vstack([top_uv, side_uv]), [0, 3], [3, 3], (0.5, 1.0, 4.0))
    assert numpy.allclose(out[:3], [[0.0, 0.25], [1.0, 0.25], [0.0, 0.75]]), "the top: u along y (1), v along x (0.5)"
    assert numpy.allclose(out[3:], [[0.25, -1.5], [0.75, -1.5], [0.25, 2.5]]), "the side: u along x (0.5), v along z (4)"


class Items:
    """A Blender collection of one property, read and written flat as Blender does."""

    def __init__(self, name, rows):
        self.name, self.rows = name, numpy.asarray(rows, dtype=float)

    def __len__(self):
        return len(self.rows)

    def foreach_get(self, name, flat):
        assert name == self.name
        flat[:] = self.rows.ravel()

    def foreach_set(self, name, flat):
        assert name == self.name
        self.rows = numpy.asarray(flat, dtype=float).reshape(self.rows.shape)


class Layer:
    def __init__(self, rows):
        self.data = Items("uv", rows)


class Layers(dict):
    def new(self, name, do_init):
        assert not do_init
        self[name] = Layer(numpy.zeros((6, 2)))
        return self[name]


class Mesh:
    """Two triangles sharing an edge of a floor (u along y from 20 at the middle, v against x), four vertices; the second
    of the mesh's second material."""

    def __init__(self):
        self.vertices = Items("co", [[0.0, 0.0, 0.0], [0.0, 16.0, 0.0], [-16.0, 0.0, 0.0], [-16.0, 16.0, 0.0]])
        self.loops = Items("vertex_index", [0, 1, 2, 2, 1, 3])
        self.polygons = SimplePolygons([0, 3], [3, 3], [0, 1])
        self.uv_layers = Layers({"UV0": Layer([[20.0, 0.0], [36.0, 0.0], [20.0, 16.0], [20.0, 16.0], [36.0, 0.0], [36.0, 16.0]]), "UV1": Layer(numpy.zeros((6, 2)))})


class SimplePolygons:
    def __init__(self, starts, totals, materials):
        self.values = {"loop_start": starts, "loop_total": totals, "material_index": materials}

    def __len__(self):
        return len(self.values["loop_start"])

    def foreach_get(self, name, flat):
        flat[:] = self.values[name]


def test_a_blender_meshs_layer_is_stretched_in_place_and_its_others_left():
    mesh = Mesh()
    retile.apply(mesh, "UV0", (0.72, 0.97, 1.0))
    u, v = 19.5 * 0.97 + 0.5, 0.5 - 0.5 * 0.72
    far_u, far_v = u + 16.0 * 0.97, v + 16.0 * 0.72
    whole = [[u, v], [far_u, v], [u, far_v], [u, far_v], [far_u, v], [far_u, far_v]]
    assert numpy.allclose(mesh.uv_layers["UV0"].data.rows, whole, atol=1e-5)
    assert not mesh.uv_layers["UV1"].data.rows.any()
    # The second material's first layer scales neither axis
    mesh, own = Mesh(), Mesh().uv_layers["UV0"].data.rows
    retile.apply(mesh, "UV0", (0.72, 0.97, 1.0), options=[retile.SCALED, retile.UNSCALED_LAYER])
    assert numpy.allclose(mesh.uv_layers["UV0"].data.rows, numpy.vstack([whole[:3], own[3:]]), atol=1e-5)


def test_a_scaled_objects_grime_is_read_through_its_own_set_stretched_about_the_pictures_middle():
    # UV0's u runs along y (scaled 3) and its v along x (scaled 2): so do the grime's u and v, whichever way UV1 runs
    mesh = Mesh()
    mesh.uv_layers["UV1"] = Layer([[0.5, 0.5], [0.5, 0.75], [0.25, 0.5], [0.25, 0.5], [0.5, 0.75], [0.25, 0.75]])
    retile.apply(mesh, "UV0", (2.0, 3.0, 1.0), "UV1", "grime")

    assert list(mesh.uv_layers) == ["UV0", "UV1", "grime"], "the last: the others keep their places"
    assert numpy.allclose(mesh.uv_layers["grime"].data.rows, [[0.5, 0.5], [0.5, 1.0], [-0.25, 0.5], [-0.25, 0.5], [0.5, 1.0], [-0.25, 1.0]], atol=1e-6)
    assert numpy.allclose(mesh.uv_layers["UV1"].data.rows[1], [0.5, 0.75]), "its pictures' own stays"
    plain = Mesh()
    retile.apply(plain, "UV0", (2.0, 3.0, 1.0))
    assert numpy.allclose(mesh.uv_layers["UV0"].data.rows, plain.uv_layers["UV0"].data.rows) and list(plain.uv_layers) == ["UV0", "UV1"]


def test_corners_moved_by_one_scale_repeat_their_swatches_as_far_as_they_moved():
    positions = numpy.array([[0.0, 0.0, 0.0], [0.0, 16.0, 0.0], [-16.0, 0.0, 0.0]])
    uvs = numpy.array([[20.0, 0.0], [36.0, 0.0], [20.0, 16.0]])
    followed = retile.followed(positions, positions * (0.72, 0.97, 1.0), uvs, [0], [3])
    assert numpy.allclose(followed, [[20.0, 0.0], [20.0 + 16.0 * 0.97, 0.0], [20.0, 16.0 * 0.72]])


def test_a_corner_that_moves_takes_its_swatches_as_far_and_one_that_stays_keeps_them():
    # u along x, two repeats to a unit: the far corner moved 3 units on is 6 repeats on; a move off the face changes nothing
    positions, uvs = face((1.0, 0.0, 0.0), (0.0, 1.0, 0.0), repeats=2.0)
    moved = positions + numpy.array([[0.0, 0.0, 0.0], [3.0, 0.0, 5.0], [0.0, 0.0, 0.0]])
    assert numpy.allclose(retile.followed(positions, moved, uvs, [0], [3]), uvs + [[0.0, 0.0], [6.0, 0.0], [0.0, 0.0]])


def test_a_face_without_area_in_its_uv_set_is_not_followed():
    positions = numpy.array([[0.0, 0.0, 0.0], [1.0, 0.0, 0.0], [0.0, 1.0, 0.0]])
    uvs = numpy.full((3, 2), 0.25)
    assert numpy.allclose(retile.followed(positions, positions * 3.0, uvs, [0], [3]), uvs)
