"""Surfaces that repeat their material's own pictures instead of wearing a baked one: a backdrop too large for any
picture, and leaves cut out of their cards."""
from types import SimpleNamespace

import math
import numpy
import pytest

import forge
from test_forge import STYLELISTS, Paints, Thing, court_for, data_with, item, layer, layered, probe, rep

SWATCH = dict(top_color=[0.8, 0.8, 0.8], bot_color=[0.2, 0.2, 0.2], gradient_bitmap=30, normal_bitmap=31, gradient_transform=[6.0, 4.0],
              normal_transform=[6.0, 4.0], roughness=4.0)
STYLES = {"plain": {"regions": {"10": {"layers": {"100": layer((0.5, 0.5, 0.5), **SWATCH), "101": layer((0.0, 1.0, 1.0))}}}}}


def swatched(tmp_path, bitmaps=("30_0.png", "31_0.png"), styles=None, **info):
    material = layered()
    material["style_info"].update(info)
    tmp_path.mkdir(exist_ok=True)
    data = data_with(tmp_path, {"5": material}, bitmaps, stylelists=STYLELISTS, styles=styles or STYLES)
    return data, forge.Materials(data, None, None, Paints())


def test_a_layered_material_can_repeat_the_swatch_of_the_layer_that_shows_most_as_the_game_repeats_it(tmp_path):
    data, materials = swatched(tmp_path, texel_density=[2.0, 0.5], material_offset=[0.25, 0.0])

    paint = materials.paint_of("5", 0, 0)

    picture, bumps = str(data / "bitmaps" / "30_0.png"), str(data / "bitmaps" / "31_0.png")
    assert paint.graph is not None, "it is still baked wherever a picture can show it"
    assert paint.tiles == forge.Tiles((picture, (0.2, 0.2, 0.2), (0.5, 0.5, 0.5), (0.8, 0.8, 0.8), forge.RED), (bumps, 1.0),
                                      (picture, 0.6, 0.2, forge.BLUE), forge.FIRST, (12.0, 2.0), (0.25, 0.0))


def test_a_swatch_scales_its_roughness_by_its_amount_and_keeps_its_bumps_only_where_they_repeat_like_its_colours(tmp_path):
    rougher = {"plain": {"regions": {"10": {"layers": {"100": layer((0.5, 0.5, 0.5), **dict(SWATCH, roughness=2.0, normal_transform=[3.0, 3.0]))}}}}}

    tiles = swatched(tmp_path, styles=rougher)[1].paint_of("5", 0, 0).tiles

    assert tiles.rough[1:3] == pytest.approx((0.3, 0.1)) and tiles.normal is None and tiles.scale == (6.0, 4.0)


def test_a_layer_without_its_gradient_picture_or_its_colours_has_nothing_to_repeat(tmp_path):
    bare = {"plain": {"regions": {"10": {"layers": {"100": layer((0.5, 0.5, 0.5))}}}}}

    assert swatched(tmp_path / "a", bitmaps=())[1].paint_of("5", 0, 0).tiles is None
    assert swatched(tmp_path / "b", styles=bare)[1].paint_of("5", 0, 0).tiles is None
    assert swatched(tmp_path / "c", bitmaps=("30_0.png",))[1].paint_of("5", 0, 0).tiles.normal is None
    assert swatched(tmp_path / "d", texel_density=[0.0, 1.0])[1].paint_of("5", 0, 0).tiles is None


def skin(name, area, tiles=forge.Tiles(), slots=1, distance=0.0):
    paints = {slot: forge.Paint(forge.NEUTRAL, "baked", True, forge.Graph(str(slot), 0, 0), tiles) for slot in range(slots)}
    return SimpleNamespace(mesh=SimpleNamespace(name=name), area=area, instances=[{"distance": distance}], paints=paints)


def test_a_surface_too_large_for_a_picture_repeats_its_material_and_every_other_is_baked():
    ring, hill, far = skin("ring", 7.0e8), skin("hill", 2600000.0), skin("far", 250000.0, distance=5000.0)
    bare, mixed = skin("bare", 7.0e8, None), skin("mixed", 7.0e8, slots=2)
    mixed.paints[1] = mixed.paints[1]._replace(tiles=forge.Tiles(scale=(2.0, 2.0)))
    skins = [ring, hill, far, bare, mixed]

    assert forge.thin(ring) and not forge.thin(hill), "under half a texel a meter at 1024 px: more than 2 km a side; a mountain is baked"
    assert not forge.thin(far), "a picture made smaller because it is far away is no reason"
    assert forge.tiled_skins(skins) == [ring], "not one without pictures to repeat, nor one whose slots repeat them differently"
    assert forge.baked_skins(skins) == [hill, far, bare, mixed]
    assert forge.bake_plan(skins) == (4, 3 * 1024 * 1024 + 128 * 128), "what is not baked takes no picture"
    assert all("ring" not in line for line in forge.coarsest(skins))


def test_every_skin_of_a_mesh_repeats_when_one_of_them_is_too_large_since_a_mesh_has_one_set_of_coordinates():
    large, small, other = skin("ring", 7.0e8), skin("ring", 100.0), skin("post", 100.0)

    assert forge.tiled_skins([large, small, other]) == [large, small]


def test_a_backdrop_too_large_to_bake_is_given_its_repeated_material_and_is_not_baked(tmp_path):
    data, _ = swatched(tmp_path)
    paints = Paints(surface={"ring": [3.0e8], "wall": [10.0]})
    materials = forge.Materials(data, None, None, paints)
    court, _, _ = court_for(tmp_path, {"m": [Thing("ring", materials=["5"]), Thing("wall", materials=["5"])]}, {"1": {"representations": [rep("m")]}}, materials=materials)
    court.add([item(1), item(1, scale=(2.0, 2.0, 2.0))], 30)
    ring = [p for p in court.blender.court.objects.items if p.data == "mesh"][::2]

    assert materials.bake() == 1

    tiles = materials.paint_of("5", 0, 0).tiles
    assert [name for name, _, _, _ in paints.baked] == ["wall"]
    assert [(instance, used, scale) for instance, used, scale in paints.tiled] == [(ring[0], tiles, (1.0, 1.0, 1.0)), (ring[1], tiles, (2.0, 2.0, 2.0))]
    assert [(material.name, material.tiles) for instance, _, material in paints.painted if instance in ring] == [("court-ffffff-r40-m00-p0", tiles)] * 2
    assert materials.notes() == ["Too large to bake, its material repeated instead: ring 600000000 m2"]


def test_a_material_that_surfaces_far_and_near_share_is_made_for_the_nearest_so_its_pictures_have_the_nearest_ones_budget(tmp_path):
    data, _ = swatched(tmp_path)
    paints = Paints(surface={"far": [3.0e8], "near": [3.0e8]})
    materials = forge.Materials(data, None, None, paints)
    meshes = {"f": [Thing("far", materials=["5"])], "n": [Thing("near", materials=["5"])]}
    court, _, _ = court_for(tmp_path, meshes, {"1": {"representations": [rep("f")]}, "2": {"representations": [rep("n")]}}, materials=materials)
    court.add([item(1, (400.0, 0.0, 0.0)), item(2, (30.0, 0.0, 0.0))], math.inf)

    assert materials.bake() == 0

    assert len(paints.made) == 1, "one material for both"
    assert [m.distance for _, _, m in paints.painted] == pytest.approx([30.0 * 3.048 - 0.0] * 2, abs=40.0), "made for the nearer of the two"
    assert all(m.distance < 150 for _, _, m in paints.painted)


SOURCE = numpy.array([[[0.0, 0.5, 0.25, 1.0], [1.0, 0.5, 0.75, 0.0]]], dtype=numpy.float32)


def test_a_tiled_picture_reads_the_channels_its_entry_names():
    colour = forge.tile_texels(forge.COLOUR_TILE, ("p", (0.0, 0.0, 0.0), (0.5, 0.5, 0.5), (1.0, 1.0, 1.0), forge.RED), SOURCE, numpy)
    rough = forge.tile_texels(forge.ROUGH_TILE, forge.rough_entry(("p", 0.2, 0.6, forge.BLUE), 0.5), SOURCE, numpy)
    control = forge.tile_texels(forge.ROUGH_TILE, forge.rough_entry(("p", 0.2, 0.6), 0.5), SOURCE, numpy)

    assert colour[0, 0] == pytest.approx((0.0, 0.0, 0.0)) and colour[0, 1] == pytest.approx((1.0, 1.0, 1.0)), "red, not a control picture's alpha"
    assert rough[0, :, 1] == pytest.approx((0.3, 0.5)) and rough[0, :, 2] == pytest.approx((0.5, 0.5)), "roughness from blue; the metal in blue"
    assert control[0, :, 1] == pytest.approx((0.2, 0.6)), "a control picture's roughness is its red"


def test_a_cut_out_carries_how_solid_each_texel_is_beside_its_colours():
    cut = forge.tile_texels(forge.COLOUR_TILE, ("p", (0.0, 0.0, 0.0), (0.5, 0.5, 0.5), (1.0, 1.0, 1.0), forge.RED, forge.BLUE), SOURCE, numpy)

    assert cut.shape == (1, 2, 4)
    assert forge.cut_out(forge.COLOUR_TILE, ("p", 0, 0, 0, forge.RED, forge.BLUE)) and not forge.cut_out(forge.COLOUR_TILE, ("p", 0, 0, 0, forge.RED))
    assert not forge.cut_out(forge.ROUGH_TILE, ("p", 0.2, 0.6, 0.0, forge.BLUE, 1)), "only the colours carry the cut"
    assert cut[0, :, 3] == pytest.approx((0.25, 0.75)) and cut[0, 1, :3] == pytest.approx((1.0, 1.0, 1.0))


LEAVES = {forge.FOLIAGE_AT.top: [0.5, 0.4, 0.2, 0.0], forge.FOLIAGE_AT.mid: [0.2, 0.2, 0.1, 0.0], forge.FOLIAGE_AT.bottom: [0.1, 0.1, 0.0],
          forge.FOLIAGE_AT.white: [0.95], forge.FOLIAGE_AT.black: [0.05], forge.FOLIAGE_AT.cut: [0.4], forge.FOLIAGE_AT.tint: [1.0, 0.5, 0.5]}


def test_leaves_are_their_pictures_gradient_through_the_tinted_colours_cut_out_where_the_shader_cuts_them(tmp_path):
    data = probe(data_with(tmp_path), "90", forge.FOLIAGE_SHADER, LEAVES, {forge.FOLIAGE_AT.control: 60, forge.FOLIAGE_AT.normal: 61})
    materials = forge.Materials(data, None, None, Paints({"60_0.png": (0.5, 1.0, 0.3, 1.0), "61_0.png": (0.5, 0.5, 0.5, 0.0)}))

    paint = materials.paint_of("90", 0, 0)

    leaves, second = str(data / "probe" / "bitmaps" / "60_0.png"), str(data / "probe" / "bitmaps" / "61_0.png")
    assert paint.tiles.colour[0] == leaves and paint.tiles.colour[4:] == (forge.RED, forge.BLUE)
    assert [c for c in paint.tiles.colour[1:4]] == [pytest.approx((0.1, 0.05, 0.0)), pytest.approx((0.2, 0.1, 0.05)), pytest.approx((0.5, 0.2, 0.1))]
    assert paint.tiles.normal == (second, 1.0) and paint.tiles.rough == (second, pytest.approx(0.05), pytest.approx(0.95), forge.BLUE)
    assert paint.tiles.cut == pytest.approx(0.4) and paint.tiles.source == forge.FIRST and paint.tiles.scale == (1.0, 1.0)
    assert paint.look.color == pytest.approx((0.2, 0.1, 0.05)) and paint.look.roughness == pytest.approx(0.5) and paint.look.alpha >= 1
    assert paint.real and paint.graph is None and "foliage shader" in paint.why


def test_leaves_without_their_second_picture_keep_their_colours_and_without_their_first_are_not_read(tmp_path):
    data = probe(data_with(tmp_path), "90", forge.FOLIAGE_SHADER, LEAVES, {forge.FOLIAGE_AT.control: 60})
    probe(data, "91", forge.FOLIAGE_SHADER, LEAVES)
    probe(data, "92", forge.FOLIAGE_SHADER, {}, {forge.FOLIAGE_AT.control: 60}, rows=4)
    materials = forge.Materials(data, None, None, Paints({"60_0.png": (0.5, 1.0, 0.3, 1.0)}))

    paint = materials.paint_of("90", 0, 0)

    assert paint.tiles.normal is None and paint.tiles.rough is None and paint.look.roughness == pytest.approx(0.8)
    assert not materials.paint_of("91", 0, 0).real and not materials.paint_of("92", 0, 0).real


def test_the_log_lists_the_objects_whose_mesh_has_no_material_and_that_name_none_of_their_own(tmp_path, monkeypatch):
    monkeypatch.setitem(forge.OWN, (2, 0), "80")
    materials = forge.Materials(data_with(tmp_path), None, None, Paints())
    models = {"m": [Thing("bare")], "n": [Thing("stood", materials=[forge.STAND_INS[0]])], "o": [Thing("named")]}
    court, _, _ = court_for(tmp_path, models, {"1": {"representations": [rep("m")]}, "2": {"representations": [rep("o")]}, "3": {"representations": [rep("n")]}},
                            materials=materials)

    court.add([item(1), item(3, variant=7), item(1), item(2)], 30)

    assert materials.notes() == ["No material of its own: object 1 variant 0 model m, 2 placed", "No material of its own: object 3 variant 7 model n, 1 placed"], \
        "not the object that names a material of its own"


def test_a_terrain_piece_repeats_the_top_layer_of_its_shader_like_a_rock_and_names_its_material_itself(tmp_path):
    at = forge.TERRAIN_AT
    fields = {at.bottom: [0.0, 0.0, 0.0], at.mid: [0.2, 0.2, 0.2, 0.0], at.top: [0.4, 0.4, 0.4, 0.0], at.black: [0.0], at.white: [1.0],
              at.strength: [1.0], at.scale: [3.0, 3.0], at.offset: [0.0, 0.0]}
    data = probe(data_with(tmp_path), "81", forge.TERRAIN_SHADER, fields, {at.control: 50, at.normal: 51}, rows=170)
    materials = forge.Materials(data, None, None, Paints({"50_0.png": (0.5, 1.0, 0.3, 0.5)}))

    paint = materials.paint_of("81", 0, 0)

    control = str(data / "probe" / "bitmaps" / "50_0.png")
    assert paint.real and paint.why == "its terrain shader's top layer: colours, roughness and bumps"
    assert paint.tiles.colour == (control, (0.0, 0.0, 0.0), (0.2, 0.2, 0.2), (0.4, 0.4, 0.4)) and paint.tiles.scale == (3.0, 3.0)
    assert paint.look.color == pytest.approx((0.2, 0.2, 0.2))
    assert forge.OWN[(-32087135, forge.DEFAULT_VARIANT)] == "-1414631166"


def test_an_icicle_repeats_the_third_layer_of_its_shader(tmp_path):
    at = forge.ICICLE_AT
    fields = {at.bottom: [0.0, 0.05, 0.1], at.mid: [0.7, 0.8, 1.0, 0.0], at.top: [0.8, 0.9, 0.9, 0.0], at.black: [0.85], at.white: [-0.62],
              at.strength: [0.15], at.scale: [30.0, 30.0]}
    data = probe(data_with(tmp_path), "82", forge.ICICLE_SHADER, fields, {at.control: 50, at.normal: 51}, rows=212)
    materials = forge.Materials(data, None, None, Paints({"50_0.png": (0.4, 1.0, 0.3, 0.5)}))

    paint = materials.paint_of("82", 0, 0)

    assert paint.real and paint.why == "its icicle shader's third layer: colours, roughness and bumps"
    assert paint.tiles.scale == (30.0, 30.0) and paint.tiles.normal[1] == pytest.approx(0.15)
    assert paint.tiles.rough[1:] == pytest.approx((0.85, -0.62))
    assert paint.look.color == pytest.approx((0.7, 0.8, 1.0))
    assert paint.look.roughness == pytest.approx(0.26), "between its black and its white"
