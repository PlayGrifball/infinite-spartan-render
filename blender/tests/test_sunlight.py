import numpy
import pytest

import sunlight
from nodemath import Nodes

CLOUDS = {"minimumStrength": 0, "gradient": 0, "maximumStrength": 1, "contrastFactor": 1, "contrastThreshold": 0.5, "opacity": 1, "scalar": 1, "tilt": 0,
          "cascades": [{"scale": 1200, "offsetX": 500, "offsetY": 50, "picture": "7"}], "pictures": {"7": "data:"}}


class Worked(Nodes):
    """Nodes that work a formula out on plain numbers."""

    def __init__(self):
        super().__init__(None)

    def dot(self, a, b):
        return sum(x * y for x, y in zip(a, b))

    def join(self, *parts):
        return parts

    def half(self, a, b):
        way = numpy.array(a) + numpy.array(b)
        return tuple(way / numpy.linalg.norm(way))

    def math(self, operation, a, b):
        a, b = (tuple(v) if isinstance(v, numpy.ndarray) else v for v in (a, b))
        return super().math(operation, a, b)


def test_clouds_without_a_remap_let_through_what_their_picture_says():
    m = Nodes(None)
    assert [sunlight.left(m, CLOUDS, v) for v in (0.0, 0.4, 1.0)] == pytest.approx([0.0, 0.4, 1.0])
    # A darkest and a lightest value, and how much of it all is taken
    held = {**CLOUDS, "minimumStrength": 0.2, "maximumStrength": 0.8, "scalar": 0.5}
    assert [sunlight.left(m, held, v) for v in (0.1, 0.4, 1.0)] == pytest.approx([0.5, 0.7, 0.9])
    assert sunlight.left(m, {**held, "gradient": 2.0}, 0.1) == pytest.approx(1 + 0.5 * (0.15 - 1))


def test_the_clouds_lie_square_to_the_sun():
    sun = numpy.array((0.3, -0.5, 0.8))
    right, up = sunlight.basis(sun, 0.0)
    assert [right @ sun, up @ sun, right @ up, right[1]] == pytest.approx([0.0] * 4) and [right @ right, up @ up] == pytest.approx([1.0, 1.0])


@pytest.mark.parametrize(("clouds", "all_there"), [(CLOUDS, True), (None, False), ({**CLOUDS, "tilt": None}, False), ({**CLOUDS, "cascades": []}, False), ({**CLOUDS, "pictures": {}}, False)])
def test_a_level_without_all_of_its_cloud_settings_has_no_clouds(clouds, all_there):
    assert sunlight.readable(clouds) is all_there


def test_a_surface_mirrors_its_colour_where_it_is_metal():
    m = Worked()
    assert sunlight.straight_on(m, (0.9, 0.5, 0.1), 1.0) == pytest.approx((0.9, 0.5, 0.1))
    assert sunlight.straight_on(m, (0.9, 0.5, 0.1), 0.5) == pytest.approx((0.47, 0.27, 0.07))
    # At a low angle to its smoothness, and no further
    assert sunlight.fresnel(m, (0.9, 0.5, 0.1), 0.7, 0.0) == pytest.approx((0.9, 0.5, 0.1))
    assert sunlight.fresnel(m, (0.9, 0.5, 0.1), 0.7, 1.0) == pytest.approx((0.9, 0.5, 0.3))
