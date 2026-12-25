from types import SimpleNamespace

import numpy
import pytest

import banners
import boards
from fake_blender import blender

BOARD = {"teams": [{"team": 0, "segments": [1, 2, 3], "scores": {0: [1, 2], 1: [3]}}, {"team": 1, "segments": [4, 5], "scores": {"0": [5]}}]}


def test_the_digits_show_no_score_yet():
    assert boards.unlit(BOARD) == {3, 4}
    assert boards.unlit(None) == set()


def test_what_is_out_is_hidden_with_all_under_it():
    piece = lambda name, *under: SimpleNamespace(name=name, children_recursive=under, hide_render=False, hide_viewport=False)
    lamp = piece("lamp")
    three, four, other = piece("Bar @3", lamp), piece("Bar @4.001"), piece("Bar @30")
    assert boards.hide([three, four, other, lamp], {3, 4}) == 2
    assert [part.hide_render for part in (three, lamp, four, other)] == [True, True, True, False]


def described(panel=1.0):
    picture = lambda value, side=4: numpy.full((side, side, 4), value, numpy.float32)
    emblems = numpy.zeros((6, 6, 4), numpy.float32)
    emblems[0:2, 2:4] = 1.0  # team 1's
    banner = {"panel": {**banners.PANEL, "levels": None}, "emblem": banners.EMBLEM, "brightness": 0.5, "teamColors": banners.TEAM_COLORS,
              "pictures": {"emblems": {"columns": 3, "rows": 3, "neutral": 8}}}
    palette = numpy.zeros((2, 8, 4), numpy.float32)
    palette[:, 4:] = 1.0
    return banner, {"panel": picture(panel), "stripes": picture(1.0), "palette": palette, "emblems": emblems}


def test_a_banner_has_its_teams_colour_and_emblem():
    banner, pictures = described()
    red = boards.banner_picture(banner, pictures, 1)
    assert red.shape == (boards.HEIGHT, round(boards.HEIGHT * 0.56), 4)
    corner, middle = red[2, 2], red[boards.HEIGHT // 2, red.shape[1] // 2]
    # The panel alone in a corner: the team's colour, at the strength of its brightness and the distance
    strength = 1 + (9 - 1) * 0.5 + 1
    assert corner[:3] == pytest.approx([c * strength for c in banners.TEAM_COLORS["1"]])
    assert (middle[:3] > corner[:3]).all(), "the emblem is over it"
    assert corner[3] == pytest.approx(1), "its film hides what is behind"
    # The other team's cell is empty here
    blue = boards.banner_picture(banner, pictures, 0)
    assert blue[boards.HEIGHT // 2, blue.shape[1] // 2, :3] == pytest.approx(blue[2, 2, :3])


def test_a_banner_stands_upright_the_way_it_faces():
    at = boards.corners({"position": (1, 2, 3), "forward": (0, 0, 1), "up": (0, 1, 0)}, (0.5, 1.0, 0.1))
    assert at[0] == pytest.approx((0.5, 1, 3.1)) and at[2] == pytest.approx((1.5, 3, 3.1))


def test_the_games_pictures_are_read_as_srgb():
    assert boards.linear(numpy.array([0.0, 0.5, 1.0])) == pytest.approx([0, 0.2140, 1], abs=1e-3)


def test_a_map_without_banners_gets_none():
    assert boards.add_banners(None, None, None, []) == 0


def test_each_banner_has_its_teams_picture_over_its_board():
    bpy, placed, collection = blender()
    uri = "data:image/png;base64,AAAA"
    banner = {**described()[0], "sizeScale": 1.0, "unitMeters": 3.0}
    banner["pictures"] = {**{name: {"uri": uri} for name in ("panel", "stripes", "palette")}, "emblems": {**banner["pictures"]["emblems"], "uri": uri}}
    at = {"position": (1, 2, 3), "forward": (0, 0, 1), "up": (0, 1, 0)}
    assert boards.add_banners(bpy, collection, banner, [{**at, "place": 7, "team": 0}, {**at, "place": 8, "team": 1}, {**at, "place": 9, "team": 1}]) == 3
    assert [obj.name for obj in placed] == ["team banner @7", "team banner @8", "team banner @9"]
    first, second, third = (obj.data.materials[0] for obj in placed)
    assert second is third and first is not second
    picture = next(node.image for node in first.node_tree.made if node.type == "TEX_IMAGE")
    assert picture.size == (round(boards.HEIGHT * 0.56), boards.HEIGHT) and picture.file_format == "OPEN_EXR"
    # Blender's axes: the GLB's y is up
    assert placed[0].data.points[2][2] == pytest.approx(2 + 0.41 * 3)


def test_a_picture_of_numbers_is_packed_as_one():
    bpy, *_ = blender()
    image = boards.picture(bpy, "data:image/png;base64,AAAA", plain=True)
    assert image.packed and image.colorspace_settings.name == "Non-Color"
