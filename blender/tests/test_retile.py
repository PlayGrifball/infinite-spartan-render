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


def test_a_scaled_floor_repeats_once_a_unit_of_its_size_from_its_middle():
    # A 32-unit floor's quarter, one panel to a unit; scaled 0.72 by 0.97 its far corner is 11.52 and 15.52 units out
    positions = numpy.array([[0.0, 0.0, 0.0], [0.0, 16.0, 0.0], [-16.0, 0.0, 0.0]])
    uvs = numpy.array([[20.0, 0.0], [36.0, 0.0], [20.0, 16.0]])  # u along y, v against x; the block's middle at (20, 0), as the game's floor has it
    out = retile.retiled(positions, uvs, [0], [3], (0.72, 0.97, 1.0))
    assert numpy.allclose(out, [[20.0, 0.0], [20.0 + 16.0 * 0.97, 0.0], [20.0, 16.0 * 0.72]]), "the middle stays, the far corners are as many panels out as units"


def test_the_middle_is_where_the_objects_origin_falls_in_a_faces_uv_set():
    # A face away from the origin and off its plane: u along x from 3 at x = 2, v along y from 5 at y = 4
    positions = numpy.array([[2.0, 4.0, 7.0], [3.0, 4.0, 7.0], [2.0, 5.0, 7.0]])
    uvs = numpy.array([[3.0, 5.0], [4.0, 5.0], [3.0, 6.0]])
    assert numpy.allclose(retile.middle(positions, uvs, [0]), [[1.0, 1.0]])
    assert numpy.allclose(retile.middle(positions, numpy.full((3, 2), 0.25), [0]), [[0.25, 0.25]]), "no area in its UV set: its own"


def test_each_face_is_stretched_on_its_own():
    top, top_uv = face((0.0, 1.0, 0.0), (-1.0, 0.0, 0.0))
    side, side_uv = face((1.0, 0.0, 0.0), (0.0, 0.0, 1.0))
    out = retile.retiled(numpy.vstack([top, side]), numpy.vstack([top_uv, side_uv]), [0, 3], [3, 3], (0.5, 1.0, 4.0))
    assert numpy.allclose(out[:3], [[0.0, 0.0], [1.0, 0.0], [0.0, 0.5]]), "the top: u along y (1), v along x (0.5)"
    assert numpy.allclose(out[3:], [[0.0, 0.0], [0.5, 0.0], [0.0, 4.0]]), "the side: u along x (0.5), v along z (4)"
