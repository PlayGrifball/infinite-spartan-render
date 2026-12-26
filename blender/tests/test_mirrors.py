import math

import numpy
import pytest

import gamesky
import mirrors
from nodemath import Nodes
from test_gamesky import MAP


def test_over_the_map_its_ground_lies_under_the_horizon_and_in_a_volume_its_cliffs_stand_round():
    above, court = mirrors.surroundings(MAP, 0.75)
    half, top = mirrors.HEIGHT // 2, mirrors.HEIGHT - 1
    assert above.shape == court.shape == (mirrors.HEIGHT, mirrors.WIDTH, 3)
    # Straight up both have the sky; under the horizon neither, and the volume's cliffs reach over it
    assert above[top] * mirrors.VOLUME_SKY == pytest.approx(court[top]) and (above[0] < above[top]).all()
    assert (court[half + 2] == court[0]).all() and (above[half + 2] < above[top]).all()
    # Over the mountains, which stand lower than the cliffs do from the court
    assert (above[half + 10] * mirrors.VOLUME_SKY > court[half + 10]).all()
    assert above.max() <= mirrors.GLARE


def test_a_rough_surface_mirrors_a_blur_with_as_much_light():
    picture = numpy.zeros((mirrors.HEIGHT, mirrors.WIDTH, 3))
    picture[mirrors.HEIGHT // 2:] = 1.0
    assert mirrors.blurred(picture, 0.0) is picture
    soft, softer = mirrors.blurred(picture, 0.4), mirrors.blurred(picture, 1.0)
    row = mirrors.HEIGHT // 2 + 3
    assert 0.5 < softer[row, 5, 0] < soft[row, 5, 0] < 1.0
    assert mirrors.blurred(numpy.ones_like(picture), 0.7) == pytest.approx(numpy.ones_like(picture))


def test_a_sheet_has_every_level_with_the_far_side_beside_each():
    sheet, court = mirrors.sheets(MAP, 0.75)
    assert sheet.shape == (mirrors.LEVELS * mirrors.HEIGHT, mirrors.WIDTH + 2, 3) == court.shape
    assert (sheet[:, 0] == sheet[:, mirrors.WIDTH]).all() and (sheet[:, mirrors.WIDTH + 1] == sheet[:, 1]).all()


def test_a_pixel_looks_where_blenders_sky_has_it():
    turn, up = mirrors.angles()
    # The middle of the picture is +x, a quarter on +y (gamesky.directions has the same turn the other way round)
    assert turn[0, mirrors.WIDTH // 2] == pytest.approx(math.pi / mirrors.WIDTH) and up[mirrors.HEIGHT - 1, 0] == pytest.approx(math.pi / 2 * (1 - 1 / mirrors.HEIGHT))


def test_a_volumes_box_stands_in_blenders_axes():
    place, low, high = mirrors.volume_box({"position": [1, 2, 3], "min": [-10, 0, -20], "max": [30, 5, 40]})
    assert (place, low, high) == ((1, -3, 2), (-10, -40, 0), (30, 20, 5))


class Lit(Nodes):
    """Nodes that work a formula out: a picture is its column, seen the same from everywhere."""

    def __init__(self):
        super().__init__(None)

    def dot(self, a, b):
        return sum(x * y for x, y in zip(a, b))

    def join(self, *parts):
        return parts


@pytest.mark.parametrize(("height", "whole"), [(5.0, 1.0), (gamesky.UNIT / 4, 0.5), (-1.0, 0.0), (11.0, 0.0)])
def test_a_volumes_picture_comes_in_from_its_boxs_sides(height, whole):
    assert float(mirrors.inside(Nodes(None), (0.0, 0.0, height), (-50.0, -50.0, 0.0), (50.0, 50.0, 10.0))) == pytest.approx(whole)


def test_a_ray_is_read_toward_where_it_meets_the_box():
    fitted = mirrors.fitted(Lit(), (10.0, 0.0, 0.0), (0.0, 0.0, 1.0), ((0.0, 0.0, 2.0), (-50.0, -50.0, 0.0), (50.0, 50.0, 10.0)))
    assert fitted == pytest.approx((10.0, 0.0, 8.0), abs=0.001)
