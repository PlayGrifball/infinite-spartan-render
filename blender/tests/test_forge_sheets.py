"""The layered shader that cuts out (the firs), and the surfaces that are metal in some places only."""
import numpy
import pytest

import forge
from test_forge import STYLELISTS, Paints, Thing, data_with, layer, layered

NEEDLES, BARK = "1543728914", "-403852575"
ON_SHEET = dict(top_color=[0.4, 0.4, 0.4], bot_color=[0.0, 0.0, 0.0], gradient_bitmap=30, normal_bitmap=31, gradient_transform=[1.0, 1.0],
                normal_transform=[1.0, 1.0], roughness=4.0)
PICTURES = ["20_0.png", "21_0_t.png", "30_0.png", "31_0.png"]


def firs(tmp_path, bitmaps=PICTURES, means=None, style=None, **more):
    material = {**layered({"Mask0": 20, "Asg": 21}), "shader": forge.CUT_SHADER}
    layers = {"100": layer((0.2, 0.2, 0.2), **{**ON_SHEET, **more}), "101": layer((0.8, 0.8, 0.8), **ON_SHEET)}
    styles = {"plain": {"regions": {"10": {"layers": layers}}, **(style or {})}}
    data = data_with(tmp_path, {NEEDLES: material, BARK: material}, bitmaps, stylelists=STYLELISTS, styles=styles)
    return data, forge.Materials(data, None, None, Paints(means or {"20_0.png": (0.1, 0.0, 1.0, 1.0)}))


def test_the_firs_needles_are_cut_out_of_their_sheet_and_never_baked(tmp_path):
    data, materials = firs(tmp_path)

    paint = materials.paint_of(NEEDLES, 0, 0)

    at = lambda name: str(data / "bitmaps" / name)
    sheet = paint.tiles.colour
    assert paint.graph is None and paint.tiles.cut == pytest.approx(0.3)
    assert paint.look.one_sided, "each card is there twice, back to back"
    assert (sheet.wear, sheet.mask) == (at("21_0_t.png"), at("20_0.png"))
    assert sheet.layers[0] == forge.SheetLayer(at("30_0.png"), at("31_0.png"), (0.0,) * 3, (0.2,) * 3, (0.4,) * 3, 0.6, 0.2, 0.0)
    assert [paint.tiles.colour.kind, paint.tiles.normal.kind, paint.tiles.rough.kind] == [forge.COLOUR_TILE, forge.NORMAL_TILE, forge.ROUGH_TILE]
    assert forge.cut_out(forge.COLOUR_TILE, sheet) and not forge.cut_out(forge.NORMAL_TILE, paint.tiles.normal)
    assert forge.rough_entry(paint.tiles.rough, 0.5) is paint.tiles.rough


def test_their_bark_repeats_its_swatch_beside_them_on_the_same_mesh(tmp_path):
    _, materials = firs(tmp_path)
    needles, bark = materials.paint_of(NEEDLES, 0, 0), materials.paint_of(BARK, 0, 0)

    assert bark.graph is None and bark.tiles.cut is None and not bark.look.one_sided
    assert bark.tiles.frame() == needles.tiles.frame()
    tree = Thing("fir", ["a", "b"])
    materials.dress(tree, tree, [needles, bark], (1.0, 1.0, 1.0))
    assert len(materials.tiled) == 2, "both keep their pictures"


@pytest.mark.parametrize("change", [dict(gradient_transform=[2.0, 2.0]), dict(style={"scratch_amount": 0.5}), dict(style={"grime_amount": 0.5}),
                                    dict(bitmaps=["20_0.png", "30_0.png", "31_0.png"]), dict(bitmaps=["21_0_t.png", "30_0.png", "31_0.png"])])
def test_what_does_not_lie_on_one_sheet_repeats_the_swatch_that_shows_most(tmp_path, change):
    paint = firs(tmp_path, **change)[1].paint_of(NEEDLES, 0, 0)

    assert paint.graph is None and not isinstance(paint.tiles.colour, forge.Sheet)


def sheet(kind):
    base = forge.SheetLayer("p", "b", (0.0,) * 3, (0.1, 0.2, 0.3), (1.0,) * 3, 0.8, 0.9, 0.0)
    twig = forge.SheetLayer("p", "b", (0.5,) * 3, (0.5,) * 3, (0.5,) * 3, 0.2, 0.2, 1.0)
    return forge.Sheet("w", "m", (base, twig, None), kind)


# Three texels: a needle, a twig, and nothing (outside the bough); the mask at half the size of the sheet's pictures
PIXELS = {"p": [[(0.5, 1.0, 0.5, 1.0), (0.5, 1.0, 0.5, 1.0), (0.5, 0.0, 0.5, 1.0)]], "b": [[(0.6, 0.4, 0.5, 1.0)] * 3],
          "w": [[(0.7, 0.0, 0.0, 0.4), (0.6, 0.0, 0.0, 0.4), (1.0, 0.0, 0.0, 0.0)]], "m": [[(0.0, 0.0, 1.0, 1.0), (1.0, 0.0, 1.0, 1.0), (0.0, 0.0, 1.0, 1.0)]]}


def texels(kind):
    return forge.sheet_texels(sheet(kind), lambda name: numpy.array(PIXELS[name], dtype=numpy.float32), numpy)[0]


def test_a_sheets_colours_are_its_layers_over_each_other_and_its_alpha_what_they_cover():
    needle, twig, nothing = texels(forge.COLOUR_TILE)

    assert needle == pytest.approx([*(forge.encoded(c) for c in (0.1, 0.2, 0.3)), 0.4], abs=1e-5), "the base covers its green x the wear's alpha"
    assert twig == pytest.approx([forge.encoded(0.5)] * 3 + [1.0], abs=1e-5), "a further layer covers by its mask alone"
    assert nothing == pytest.approx([0.0] * 4)


def test_a_sheets_bumps_add_up_and_its_rough_picture_holds_the_wears_occlusion_and_each_layers_roughness_and_metal():
    needle, twig, _ = texels(forge.NORMAL_TILE)
    assert needle[:2] == pytest.approx([0.6, 0.6], abs=1e-5) and twig[:2] == pytest.approx([0.7, 0.7], abs=1e-5)

    needle, twig, _ = texels(forge.ROUGH_TILE)
    assert needle == pytest.approx([0.7, 0.85, 0.0], abs=1e-5) and twig == pytest.approx([0.6, 0.2, 1.0], abs=1e-5)


def test_a_mask_of_one_texel_covers_the_whole_sheet():
    assert forge.sized(numpy.full((1, 1, 4), 0.5), (2, 3), numpy).shape == (2, 3, 4)


METAL, STONE = layer(metallic=1.0, scratch_metallic=1.0), layer(metallic=0.0)


@pytest.mark.parametrize("layers, covers, style, uneven", [
    ([METAL, METAL], [0.5], {}, False),
    ([METAL, STONE], [0.5], {}, True),
    ([METAL, STONE], [0.0], {}, False),
    ([METAL, {**STONE, "disabled": True}, None], [0.5, 0.5], {}, False),
    ([METAL], [], {"grime_amount": 0.7, "grime_swatch": STONE}, True),
    ([METAL], [], {"grime_amount": 0.0, "grime_swatch": STONE}, False),
    ([METAL], [], {"grime_amount": 0.7, "grime_swatch": {**STONE, "disabled": True}}, False),
    ([METAL], [], {"scratch_amount": 0.5}, False),
    ([layer(metallic=1.0)], [], {"scratch_amount": 0.5}, True),
])
def test_a_surface_is_uneven_where_some_of_what_shows_is_metal_and_some_is_not(layers, covers, style, uneven):
    assert forge.uneven_metal(layers, covers, style) is uneven


def test_an_uneven_surface_takes_one_more_picture_of_its_roughness_and_metal(tmp_path):
    data = data_with(tmp_path, {"5": layered({"Mask0": 20})}, ["20_0.png"], stylelists=STYLELISTS,
                     styles={"plain": {"regions": {"10": {"layers": {"100": METAL, "101": STONE}}}}})
    materials = forge.Materials(data, None, None, Paints({"20_0.png": (0.5, 0.0, 0.0, 1.0)}))
    paint = materials.paint_of("5", 0, 0)
    mesh = Thing("beam", ["5"])
    materials.dress(mesh, mesh, [paint], (1.0, 1.0, 1.0))

    assert paint.graph.uneven
    assert forge.bake_plan(materials.skins.values())[0] == 2
