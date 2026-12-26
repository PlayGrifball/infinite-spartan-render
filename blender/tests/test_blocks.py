import pytest

import blocks
from fake_blender import Tree
from nodemath import Nodes, Pair

M = Nodes(None)


def zone(colour=(0.2, 0.4, 0.4), emissive=0.0, **more):
    return {"on": True, "gradient": "g", "normal": "n", "gradientScale": [2, 3], "normalScale": [1, 1], "top": colour, "mid": colour, "bot": colour,
            "roughness": 4.0, "roughnessBlack": 0.2, "roughnessWhite": 0.6, "metallic": 0.5, "scratchColor": [1, 1, 1], "scratchMetallic": 1.0,
            "scratchRoughness": 0.1, "emissive": emissive, **more}


def coating(*zones, **more):
    return {"zones": [*zones, *[None] * (8 - len(zones))], "density": [1, 1], "offset": [0, 0], "grime": 0.0, "scratch": 0.0, "detailNormals": True,
            "asg": "a", "mask0": "m", "normal": None, **more}


def laid(made, mask=(0, 0, 0), asg=(1, 0, 0), pattern=(1, 1, 0.5)):
    return blocks.laid(M, made, asg, mask, lambda k: pattern, lambda k: Pair(0.1, 0.0))


def test_a_layer_over_a_glowing_one_does_not_put_its_glow_out():
    colour, _, _, lit, glow, _ = laid(coating(zone(emissive=12), zone((0.9, 0, 0)), zone()), mask=(0, 1, 0))
    assert glow == pytest.approx(12) and lit == pytest.approx((0.2, 0.4, 0.4)) and colour == pytest.approx(lit)
    assert laid(coating(zone(emissive=12), zone(emissive=3)), mask=(1, 0, 0))[4] == pytest.approx(15)


def test_a_layer_lies_where_its_mask_is_as_solid_as_its_patterns_green():
    colour, rough, metal, *_, slope = laid(coating(zone((0, 0, 0)), zone((1, 1, 1), metallic=1.0)), mask=(0.5, 0, 0), pattern=(1, 0.5, 1))
    assert colour == pytest.approx((0.25,) * 3)
    # The base takes half of its own, and the layer a quarter of the rest
    assert (rough, metal) == pytest.approx((0.3 + (0.6 - 0.3) * 0.25, 0.25 + (1 - 0.25) * 0.25))
    assert slope.x == pytest.approx(0.1 * 0.5 + 0.1 * 0.25)


def test_a_layer_that_is_off_is_not_there():
    assert laid(coating(zone(), zone((1, 0, 0), on=False)), mask=(1, 1, 1))[0] == pytest.approx((0.2, 0.4, 0.4))


def test_grime_covers_the_glow_and_scratches_cut_it():
    grimy = coating(zone(emissive=10), grime=1.0)
    grimy["zones"][7] = zone((0.1, 0.1, 0.1))
    colour, *_, glow, _ = laid(grimy, asg=(1, 0, 0.5))
    assert glow == pytest.approx(5) and colour == pytest.approx((0.15, 0.25, 0.25))
    assert laid(coating(zone(emissive=10), scratch=1.0), asg=(1, 0.25, 0))[4] == pytest.approx(7.5)


def test_a_swatch_is_read_by_the_blocks_density_and_its_own_scale():
    at = blocks.placed({"density": [2, 0.75], "offset": [0.25, 0]}, [3, 2], Pair(1.0, 1.0))
    assert (at.x, at.y) == pytest.approx((6.25, 1.5 + 1 + 1 - 0.5))


def test_a_blocks_material_gets_the_games_nodes():
    tree = Tree()
    made = type("Material", (), {"node_tree": tree})()
    shader = blocks.draw(made, coating(zone(emissive=12), zone(), normal="b"), {"g": "G", "n": "N", "a": "A", "m": "M", "b": "B"}, "UV1 grime")
    assert sorted(node.image for node in tree.made if node.image) == ["A", "B", "G", "G", "M", "N", "N"]
    for name in ("Base Color", "Roughness", "Metallic", "Emission Color", "Emission Strength", "Normal"):
        assert tree.into(shader.inputs[name]) is not None, name


def test_a_glow_is_made_for_the_view_by_the_layer_that_glows_the_most():
    asked = []
    factor = blocks.glow_factor(coating(zone(), zone((0.2, 0.4, 0.0), emissive=10), zone(emissive=3)), lambda light: asked.append(light) or (1.0, 6.0, 0.0))
    assert asked == [pytest.approx([2.0, 4.0, 0.0])] and factor == pytest.approx((0.5 * blocks.IN_THE_DAY[0], 1.5 * blocks.IN_THE_DAY[1], 1.0))
    assert blocks.glow_factor(coating(zone()), None) == pytest.approx((1.0, 1.0, 1.0))
