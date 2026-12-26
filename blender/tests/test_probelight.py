from types import SimpleNamespace

import numpy
import pytest

import lightprobes
import probelight
from fake_blender import Image, Tree
from nodemath import Nodes
from test_lightprobes import blob

WHITE = (1.0, 1.0, 1.0)


def surroundings(**more):
    sky = {"skyTint": WHITE, "intensity": 2.0, "staticTint": (1.0, 0.5, 0.0), "staticTintIntensity": 3.0, "colorPositiveZ": (4.0, 4.0, 4.0),
           "colorPositiveX": (1.0, 0.0, 0.0), "colorNegativeX": (0.0, 1.0, 0.0), "colorPositiveY": (0.0, 0.0, 1.0), "colorNegativeY": WHITE}
    return {"dws": {"sky": sky}, **more}


def box(light=(0, 0, 0, 0), sky=255, far=1000.0, count=(4, 3, 5)):
    """Probes that all have the same light, see the same of the sky and see as far."""
    probes = lightprobes.region(lightprobes.unpack(blob(count=count)))
    probes["light"] = numpy.broadcast_to(numpy.array(light, numpy.uint8), probes["light"].shape)
    probes["sky"] = numpy.full_like(probes["sky"], sky)
    probes["depth"] = numpy.broadcast_to(numpy.array([far, far * far], numpy.float32), probes["depth"].shape).copy()
    return probes


def packed(red, green, blue):
    """An R11F_G11F_B10F of three numbers' bits (exponent, fraction)."""
    whole = red[0] << 6 | red[1] | (green[0] << 6 | green[1]) << 11 | (blue[0] << 5 | blue[1]) << 22
    return list(whole.to_bytes(4, "little"))


def test_the_packed_light_is_read_as_three_numbers():
    # 1, 1.5 x 2 and 0.5; the smallest have no leading one
    assert probelight.small_floats(numpy.array(packed((15, 0), (16, 32), (14, 0)))) == pytest.approx((1.0, 3.0, 0.5))
    assert probelight.small_floats(numpy.array(packed((0, 32), (0, 0), (0, 0)))) == pytest.approx((2.0 ** -15, 0.0, 0.0))


@pytest.mark.parametrize(("way", "at"), [((0, 0, 1), (0.5, 0.5)), ((1, 0, 0), (1.0, 0.5)), ((0, 2, 0), (0.5, 0.0)), ((0, 0, -1), (1.0, 0.0)), ((-1, 0, -1), (0.0, 0.25))])
def test_a_way_has_its_place_in_a_probes_picture(way, at):
    assert probelight.seen_at(numpy.array(way, float)) == pytest.approx(at)


def test_a_picture_is_read_between_its_texels_inside_the_border():
    pictures = numpy.tile(numpy.arange(8.0), (2, 8, 1))
    # The six inner texels lie over 0 to 1: their middles are at 1/12, 3/12 and on
    assert probelight.read(pictures, numpy.array([1, 1]), numpy.array([1 / 12, 0.5]), 0.5) == pytest.approx([1.0, 3.5])


def test_a_place_among_equal_probes_has_their_light():
    probes = box(light=packed((15, 0), (16, 0), (14, 0)), sky=128)
    light = probelight.light_at(probes, probelight.small_floats(probes["light"]), numpy.array([(0.0, 0.0, 25.0), (13.0, -7.0, 11.0)]), numpy.array((0.0, 0.0, 1.0)))
    assert light == pytest.approx(numpy.array([(1.0, 2.0, 0.5, (128 / 255) ** 2)] * 2))


def test_a_probe_behind_a_wall_counts_for_little():
    probes = box(sky=0)
    # The probes of the higher x have the whole sky, and see no further than a wall close by
    beyond = numpy.arange(60) % 4 >= 2
    probes["sky"] = numpy.where(beyond[:, None, None], 255, 0) * numpy.ones((1, 8, 8))
    at, n, lit = numpy.array([(0.0, 0.0, 25.0)]), numpy.array((0.0, 0.0, 1.0)), numpy.zeros((60, 8, 8, 3))
    assert probelight.light_at(probes, lit, at, n)[0, 3] == pytest.approx(0.5)
    probes["depth"][beyond] = (1.0, 1.0)
    assert probelight.light_at(probes, lit, at, n)[0, 3] < 0.02


def test_the_light_that_comes_back_is_as_strong_as_the_map_sets_it():
    assert probelight.bounce(surroundings()) == pytest.approx((3.0, 1.5, 0.0))
    assert probelight.bounce(surroundings(mapLighting={"lightBounceIntensity": 2.0, "fields": {"11": [3]}})) == pytest.approx((2.0, 1.0, 0.0))
    # Not where the map does not say that it sets it
    assert probelight.bounce(surroundings(mapLighting={"lightBounceIntensity": 2.0, "fields": {"11": []}})) == pytest.approx((3.0, 1.5, 0.0))


def test_the_sky_lights_a_surface_by_the_way_it_faces():
    sky = probelight.sky_ways(surroundings())
    assert sky.tolist() == [[2, 0, 0], [0, 2, 0], [0, 0, 2], [2, 2, 2], [8, 8, 8], [4, 4, 4]]
    # Where no probe is: all of it from above, 0.6 of it from a side, 0.2 from below; half of that near the camera
    assert probelight.outside(sky)[[0, 4, 5], 0] == pytest.approx((0.6, 4.0, 0.4))
    assert probelight.outside(sky)[[0, 4, 5], 3] == pytest.approx((0.3, 0.5, 0.1))


def test_the_field_has_the_probes_light_inside_and_the_skys_at_its_edges():
    light = probelight.field(box(light=packed((15, 0), (15, 0), (15, 0)), sky=255), surroundings(), 2)
    assert light.shape == (6, 10, 6, 8, 4)
    assert light[4, 5, 3, 4] == pytest.approx((3.0 + 4.0, 1.5 + 4.0, 4.0, 0.5))
    assert light[0, 5, 3, 4] == pytest.approx((3.0 + 1.0, 1.5, 0.0, 0.5))
    for edge in (light[4, -1], light[4, :, 0], light[4, :, -1], light[4, :, :, 0], light[4, :, :, -1]):
        assert (edge == (4.0, 4.0, 4.0, 0.5)).all()


def test_the_field_lies_in_one_picture_by_way_and_height():
    light = numpy.zeros((6, 3, 4, 5, 4))
    light[2, 1, 3, 4] = 1.0
    picture = probelight.sheet(light)
    assert picture.shape == (12, 30, 4)
    assert picture[1 * 4 + 3, 2 * 5 + 4, 0] == pytest.approx(1.0) and picture.sum() == pytest.approx(4.0)


def test_what_a_surface_mirrors_it_does_not_give_back():
    m = Nodes(None)
    m.dot = lambda a, b: sum(x * y for x, y in zip(a, b))
    # Seen straight on: a rough surface that is no metal mirrors nothing (its smoothness is the most it can), a smooth one 0.04, and a metal its colour
    assert probelight.kept(m, WHITE, 0.0, 1.0, 0.0) == pytest.approx(1.0)
    assert probelight.kept(m, WHITE, 0.0, 0.0, 0.0) == pytest.approx(0.96)
    assert probelight.kept(m, (0.7, 0.7, 0.7), 1.0, 0.5, 0.0) == pytest.approx(0.3)


class Whole(Tree):
    """A tree whose nodes have every socket that is asked for."""

    def __init__(self):
        super().__init__()
        self.interface = SimpleNamespace(new_socket=lambda **_: None)

    def node(self, kind):
        made = super().node(kind)
        socket = type(made.inputs[0])
        for sockets, names in ((made.inputs, "Vector_1 Factor Light Base IOR Tint Specular_Tint Shade Grain"), (made.outputs, "Position Normal Incoming Light Value X Metallic Roughness Base IOR Tint Shade Grain")):
            sockets.extend(socket(name.replace("_Tint", " Tint"), made, None) for name in names.split())
        made.outputs.extend([socket("View Distance", made, None)])
        return made


def test_every_surface_reads_the_light_on_top_of_its_own_glow():
    groups, pictures = [], []

    def new_image(name, width, height, **_):
        pictures.append(Image(name, width, height))
        return pictures[-1]

    bpy = SimpleNamespace(data=SimpleNamespace(images=SimpleNamespace(new=new_image),
                                               node_groups=SimpleNamespace(new=lambda *_: groups.append(Whole()) or groups[-1])))
    tree = Whole()
    shader, paint = tree.nodes.new("ShaderNodeBsdfPrincipled"), tree.nodes.new("ShaderNodeTexImage")
    tree.links.new(paint.outputs["Color"], shader.inputs["Base Color"])
    shader.inputs["Metallic"].default_value, shader.inputs["Emission Strength"].default_value = 0.7, 2.0
    shader.inputs["Emission Color"].default_value = (1.0, 0.5, 0.25, 1.0)

    assert probelight.light_up(bpy, [(tree, shader)], box(count=(2, 2, 2)), surroundings(), [], 0.75) == 1

    lit = next(node for node in tree.made if node.kind == "ShaderNodeGroup")
    assert lit.node_tree is groups[0] and tree.into(lit.inputs["Color"]) is paint and lit.inputs["Metallic"].default_value == pytest.approx(0.7)
    both = tree.into(shader.inputs["Emission Color"])
    assert both.operation == "ADD" and both.inputs[1].default_value[:3] == pytest.approx((2.0, 1.0, 0.5))
    assert shader.inputs["Emission Strength"].default_value == pytest.approx(1.0)
    # The lamp finds what the sun leaves of it (sunlight.py), and no metal
    assert all(tree.into(shader.inputs[name]) is lit for name in ("Base Color", "IOR", "Specular Tint")) and shader.inputs["Metallic"].default_value == pytest.approx(0.0)
    # Two heights for each of the three ways it faces, all of the one picture
    light, above, _ = pictures
    assert [node.image for node in groups[0].made if node.kind == "ShaderNodeTexImage"] == [light] * 6 + [above] * 2
    assert light.size == (6 * 4, 4 * 4)
