import numpy
import pytest

import forge
import telescope
from test_retile import Layer, Mesh

# The block under a court's walls (test_forge.BLOCK_SIDES) with the band between its corner pieces: 0.02 wide about
# x 0.061, 0.04 wide about y 0 and about z 0.276, in the object's frame (the model's is 0.0066 off along x)
BLOCK = [[0.02336, -0.11675, 0.06106, 0.0198], [0.00004, -0.4, 0.00004, 0.0399], [0.36196, -0.36196, 0.27632, 0.0399]]
LOW, HIGH, SCALE = (-0.1, -0.4, 0.0), (0.1, 0.4, 0.8), (1.0, 28.125, 3.5248)


def built(points, location=(0.0, 0.0, 0.0), scale=SCALE):
    """Where points of the block's model end up along the object's axes, from its pivot."""
    axes = forge.pieces(BLOCK, scale, LOW, HIGH, location)
    shift = forge.telescoped(BLOCK, scale, LOW)
    return telescope.remapped(numpy.array(points) - location, axes) + [s * at + by for s, at, by in zip(scale, location, shift)]


def test_the_built_block_fills_the_box_the_game_builds():
    low, high = built([LOW, HIGH])
    assert low == pytest.approx((-0.09339, -11.25, -0.91388), abs=1e-4)
    assert high == pytest.approx((0.10661, 11.25, 1.90592), abs=1e-4), "0.8 x 3.5248 high, its top 1.906 above the pivot"


def test_a_corner_piece_keeps_the_models_size_and_only_the_band_stretches():
    # A trim 0.002 wide along the block's top edge, and one beside its low end, are as wide built as modelled
    top = built([(0.0, 0.3, 0.798), (0.0, 0.3, 0.8)])
    end = built([(0.0, -0.4, 0.1), (0.0, -0.398, 0.1)])
    assert top[1][2] - top[0][2] == pytest.approx(0.002, abs=1e-6) and end[1][1] - end[0][1] == pytest.approx(0.002, abs=1e-6)
    # The band along y (0.04 wide at the model's size) is what the other 21.7 units of the length come from
    band = built([(0.0, -0.03, 0.1), (0.0, 0.03, 0.1)])
    assert band[1][1] - band[0][1] == pytest.approx(0.06 + 27.125 * 0.8, abs=1e-3)
    middle = built([(0.0, 0.0, 0.1)])
    assert middle[0][1] == pytest.approx(0.00004, abs=1e-3), "the band's middle stays where the object's own point along y is"


def test_a_mesh_that_is_not_at_the_models_origin_is_built_about_where_it_is():
    assert built([LOW, HIGH], location=(0.05, 0.1, 0.2)) == pytest.approx(built([LOW, HIGH]), abs=1e-6)


def test_an_unscaled_object_is_its_model_in_the_objects_frame():
    assert built([LOW, (0.02, 0.1, 0.3), HIGH], scale=(1.0, 1.0, 1.0)) == pytest.approx(numpy.array([LOW, (0.02, 0.1, 0.3), HIGH]) + (0.00661, 0.00004, 0.0), abs=1e-5)


def test_an_axis_without_a_band_is_the_model_scaled_and_moved_as_before():
    sides = [None, [0.0, -0.2], BLOCK[2]]
    axes = forge.pieces(sides, (3.0, 2.0, 3.5248), (-0.1, -0.3, 0.0), (0.1, 0.3, 0.8))
    points = numpy.array([(-0.1, -0.3, 0.0), (0.05, 0.1, 0.8)])
    shift = forge.telescoped(sides, (3.0, 2.0, 3.5248), (-0.1, -0.3, 0.0))
    out = telescope.remapped(points, axes) + shift
    assert out[:, 0] == pytest.approx(points[:, 0] * 3.0) and out[:, 1] == pytest.approx(points[:, 1] * 2.0 + 0.2)
    assert out[:, 2] == pytest.approx((-0.91388, 1.90592), abs=1e-4)


@pytest.mark.parametrize("sides, scale", [([None, [0.0, -0.2], None], (1.0, 2.0, 1.0)), (BLOCK, (1.0, 0.0, 1.0)), (BLOCK, (1.0, -2.0, 1.0))])
def test_an_object_without_a_band_or_with_a_scale_not_above_zero_stays_the_scaled_model(sides, scale):
    assert forge.pieces(sides, scale, LOW, HIGH) is None


def test_an_axis_scaled_down_until_its_corners_would_pass_each_other_is_the_scaled_model():
    axes = forge.pieces(BLOCK, (1.0, 0.5, 2.0), LOW, HIGH)  # along y: 0.04 + (0.5 - 1) x 0.8 is below nothing
    out = telescope.remapped(numpy.array([LOW, HIGH]), axes) + forge.telescoped(BLOCK, (1.0, 0.5, 2.0), LOW)
    assert out[:, 1] == pytest.approx((-0.2, 0.2), abs=1e-4)


def test_a_blender_mesh_is_built_in_place_and_its_layer_carried_along():
    mesh = Mesh()  # a floor 16 x 16 at z 0: x from -16 to 0, y from 0 to 16, u along y from 20, v against x
    mesh.update = lambda: None
    # The band along y from 4 to 12 goes to 4..28 (16 more), along x nothing moves
    telescope.apply(mesh, [(-16.0, 0.0, -16.0, 0.0), (4.0, 12.0, 4.0, 28.0), (-1.0, 1.0, -1.0, 1.0)], "UV0")
    assert numpy.allclose(mesh.vertices.rows, [[0.0, 0.0, 0.0], [0.0, 32.0, 0.0], [-16.0, 0.0, 0.0], [-16.0, 32.0, 0.0]])
    assert numpy.allclose(mesh.uv_layers["UV0"].data.rows, [[20.0, 0.0], [52.0, 0.0], [20.0, 16.0], [20.0, 16.0], [52.0, 0.0], [52.0, 16.0]])
    assert not mesh.uv_layers["UV1"].data.rows.any()


def test_a_built_blocks_grime_repeats_as_over_the_model_and_its_pictures_keep_their_set():
    mesh = Mesh()
    mesh.update = lambda: None
    # Its pictures' own set: u along y, v against x, the whole floor once
    own = [[0.0, 0.0], [1.0, 0.0], [0.0, 1.0], [0.0, 1.0], [1.0, 0.0], [1.0, 1.0]]
    mesh.uv_layers["UV1"] = Layer(own)
    telescope.apply(mesh, [(-16.0, 0.0, -16.0, 0.0), (4.0, 12.0, 4.0, 28.0), (-1.0, 1.0, -1.0, 1.0)], "UV0", "UV1", "grime")
    assert list(mesh.uv_layers) == ["UV0", "UV1", "grime"], "the last: the others keep their places"
    assert numpy.allclose(mesh.uv_layers["grime"].data.rows, [[0.0, 0.0], [2.0, 0.0], [0.0, 1.0], [0.0, 1.0], [2.0, 0.0], [2.0, 1.0]]), "twice as long, twice as often"
    assert numpy.allclose(mesh.uv_layers["UV1"].data.rows, own)
    assert numpy.allclose(mesh.uv_layers["UV0"].data.rows[1], [52.0, 0.0])


def test_without_a_layer_only_the_vertices_move():
    mesh = Mesh()
    mesh.update = lambda: None
    telescope.apply(mesh, [(-16.0, 0.0, -16.0, 0.0), (4.0, 12.0, 4.0, 28.0), (-1.0, 1.0, -1.0, 1.0)])
    assert numpy.allclose(mesh.vertices.rows[:, 1], [0.0, 32.0, 0.0, 32.0])
    assert numpy.allclose(mesh.uv_layers["UV0"].data.rows[1], [36.0, 0.0])
