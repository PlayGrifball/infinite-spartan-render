import types

import numpy
import pytest

import forge
import telescope
from test_retile import Items, Mesh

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


def test_an_uncoated_mesh_is_built_in_place_by_its_vertices_alone():
    mesh = Mesh()  # a floor 16 x 16 at z 0: x from -16 to 0, y from 0 to 16, u along y from 20, v against x
    mesh.update = lambda: None
    # The band along y from 4 to 12 goes to 4..28 (16 more), along x nothing moves
    telescope.apply(mesh, FLOOR)
    assert numpy.allclose(mesh.vertices.rows, [[0.0, 0.0, 0.0], [0.0, 32.0, 0.0], [-16.0, 0.0, 0.0], [-16.0, 32.0, 0.0]])
    assert numpy.allclose(mesh.uv_layers["UV0"].data.rows[1], [36.0, 0.0])


# The floor of test_retile.Mesh with a band along y from 4 to 12 that goes to 4..28, three times as long
FLOOR = [(-16.0, 0.0, -16.0, 0.0), (4.0, 12.0, 4.0, 28.0), (-1.0, 1.0, -1.0, 1.0)]
# The long face of the block under a court's walls: two triangles, u along y and v down z, a unit of each 0.8 long
FACE = numpy.array([(0.1, -0.4, 0.0), (0.1, 0.4, 0.0), (0.1, 0.4, 0.8), (0.1, -0.4, 0.0), (0.1, 0.4, 0.8), (0.1, -0.4, 0.8)]).reshape(2, 3, 3)
STRETCH = 1 + 27.125 * 0.8 / 0.0399


def face(normal=(1.0, 0.0, 0.0)):
    uvs = numpy.stack([FACE[..., 1] / 0.8 + 0.5, 1 - FACE[..., 2] / 0.8], axis=-1)
    source, shares, long = telescope.pieced(FACE, numpy.broadcast_to(normal, FACE.shape), uvs, forge.pieces(BLOCK, SCALE, LOW, HIGH))
    places = numpy.einsum("tcs,tsx->tcx", shares, FACE[source])
    middle = places.mean(axis=1)
    return places, long, {"face": (abs(middle[:, 1]) < 0.0199) & (abs(middle[:, 2] - 0.276) < 0.0199), "edge": (abs(middle[:, 1]) < 0.0199) & (middle[:, 2] > 0.297),
                          "corner": (middle[:, 1] > 0.021) & (middle[:, 2] > 0.297)}


def test_a_block_is_cut_where_its_pieces_meet_and_covers_what_it_covered():
    places, _, _ = face()
    edges = places[:, [1, 2, 0]] - places
    area = numpy.linalg.norm(numpy.cross(edges[:, 0], edges[:, 1]), axis=1) / 2
    assert area.sum() == pytest.approx(0.64) and (area > 0).all()
    for axis, (start, end, _, _) in enumerate(forge.pieces(BLOCK, SCALE, LOW, HIGH)):
        for at in (start, end):
            low, high = places[:, :, axis].min(axis=1), places[:, :, axis].max(axis=1)
            assert not ((low < at - 1e-5) & (high > at + 1e-5)).any(), "no triangle lies on two pieces"


def test_each_pieces_scale_reaches_its_swatches_with_the_games_rounding():
    _, long, where = face()
    # The face piece is stretched both ways: what a stored zero adds to such lengths is nothing beside them
    assert long[where["face"]].reshape(-1, 2) == pytest.approx(numpy.broadcast_to((STRETCH, 1 + 2.5248 * 0.8 / 0.0399), (long[where["face"]].size // 2, 2)), rel=2e-3)
    # The upper edge piece is stretched along alone. Its bitangent's length would be 1, were the tangent's stored zeros none:
    # the game's own is 1.89, and 2.32 at a corner whose normal turns 22 degrees up to the bevel (both read from its tag)
    edge = long[where["edge"]].reshape(-1, 2)
    assert edge[:, 0] == pytest.approx(STRETCH, rel=1e-3) and edge[:, 1] == pytest.approx(1.89, abs=0.01)
    for normal in ((0.9262, 0.0, 0.377), (0.9262, 0.0, -0.377)):
        _, turned, where = face(normal)
        assert turned[where["edge"]].reshape(-1, 2)[:, 1] == pytest.approx(2.32, abs=0.01)
    # A corner piece is not stretched at all
    assert long[where["corner"]] == pytest.approx(1.0, abs=1e-4)


def test_a_stored_number_reads_back_as_the_games_shader_has_it():
    assert telescope.as_stored([[0.0, 1.0, 0.0]], telescope.TANGENT_STEPS)[0] == pytest.approx((0.00295, 1.0, 0.00295), abs=1e-5)
    assert telescope.as_stored([[1.0, 0.0, 0.0]], telescope.NORMAL_STEPS)[0] == pytest.approx((1.0, 0.0, 0.0), abs=1e-7)


class Made:
    """The Blender mesh telescope.coated makes, as far as it makes it."""

    def __init__(self, name):
        self.name, self.materials, self.uv_layers = name, [], Named()

    def from_pydata(self, vertices, _, faces):
        self.places, self.faces = numpy.array(vertices), numpy.array(faces)
        self.polygons = Values()
        self.uv_layers.corners = self.faces.size

    def normals_split_custom_set(self, normals):
        self.normals = numpy.array(normals)


class Values(dict):
    def foreach_set(self, name, flat):
        self[name] = numpy.array(flat)


class Named(dict):
    def new(self, name, do_init):
        assert not do_init
        self[name] = types.SimpleNamespace(data=Values())
        return self[name]


def coated(loops, polygons):
    """What telescope.coated makes of a block with these loop triangles."""
    model = Mesh()
    model.name, model.materials = "block", ["wall", "trim"]
    model.calc_loop_triangles = lambda: None
    model.loop_triangles = Pairs({"loops": loops, "polygon_index": polygons})
    model.corner_normals = Items("vector", [[0.0, 0.0, 1.0]] * 6)
    own = [[0.0, 0.0], [1.0, 0.0], [0.0, 1.0], [0.0, 1.0], [1.0, 0.0], [1.0, 1.0]]
    layers = {"UV0": model.uv_layers["UV0"].data, "UV1": Items("uv", own)}
    model.uv_layers = [types.SimpleNamespace(name=name, data=data) for name, data in layers.items()]

    return telescope.coated(types.SimpleNamespace(data=types.SimpleNamespace(meshes=types.SimpleNamespace(new=Made))), model, FLOOR, "UV0", "UV1", "grime")


def test_a_triangle_with_two_corners_on_one_place_is_left_out():
    # Blender crashes on such a mesh's normals: here the model's own third triangle, whose first corner comes twice
    whole, made = coated([0, 1, 2, 3, 4, 5], [0, 1]), coated([0, 1, 2, 3, 4, 5, 0, 0, 1], [0, 1, 1])

    assert all(len(set(face)) == 3 for face in made.faces.tolist())
    assert len(made.faces) == len(whole.faces) == len(made.polygons["material_index"]) == len(made.polygons["use_smooth"])
    assert len(made.normals) == made.faces.size
    assert all(layer.data["uv"].size == 2 * made.faces.size for layer in made.uv_layers.values())


def test_a_coated_mesh_is_made_anew_piece_by_piece_with_all_it_had_and_a_layer_for_its_grime():
    made = coated([0, 1, 2, 3, 4, 5], [0, 1])

    assert made.name == "block" and made.materials == ["wall", "trim"]
    corners = made.places[made.faces.ravel()]
    assert (corners.min(axis=0), corners.max(axis=0)) == (pytest.approx((-16.0, 0.0, 0.0)), pytest.approx((0.0, 32.0, 0.0)))
    assert len(numpy.unique(made.places, axis=0)) == len(made.places), "a place is one vertex"
    # Each triangle keeps the material of the one it is of: the second's lie beyond the floor's diagonal
    assert set(made.polygons["material_index"]) == {0, 1} and made.polygons["use_smooth"].all()
    assert made.normals == pytest.approx(numpy.broadcast_to((0.0, 0.0, 1.0), made.normals.shape))
    sets = {name: layer.data["uv"].reshape(-1, 2) for name, layer in made.uv_layers.items()}
    assert list(sets) == ["UV0", "UV1", "grime"], "the last: the others keep their places"
    # Its pictures' set goes with the model's places: the band's 4 to 12 of 16
    band = (corners[:, 1] > 4.001) & (corners[:, 1] < 27.999)
    assert not band.any(), "all corners lie at the pieces' ends"
    assert sorted(set(numpy.round(sets["UV1"][:, 0], 3))) == [0.0, 0.25, 0.75, 1.0]
    # Both others are stretched about the half, by each piece's own scale: three in the band, one beside it
    stretched = {round(float(u), 2) for u in (sets["grime"][:, 0] - 0.5) / numpy.where(numpy.abs(sets["UV1"][:, 0] - 0.5) < 1e-6, 1.0, sets["UV1"][:, 0] - 0.5)}
    assert stretched == {1.0, 3.0}
    assert sets["UV0"][:, 0].max() == pytest.approx((32.0 - 0.5) * 3 + 0.5, rel=1e-3)


class Pairs:
    """Blender's loop triangles: two properties of one collection."""

    def __init__(self, values):
        self.values = values

    def __len__(self):
        return len(self.values["polygon_index"])

    def foreach_get(self, name, flat):
        flat[:] = self.values[name]
