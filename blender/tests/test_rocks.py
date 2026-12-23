"""A rock's Blender material: a shader node for each step its surface is worked out in."""
from collections import defaultdict
from types import SimpleNamespace

import pytest

import forge
import rocks
from test_forge_rocks import rock


class Sockets(defaultdict):
    """A node's inputs or outputs, by name or by place: each made when first asked for."""

    def __init__(self, node):
        super().__init__()
        self.node = node

    def __missing__(self, key):
        self[key] = SimpleNamespace(node=self.node, name=key, default_value=None)
        return self[key]

    def __iter__(self):
        return (self[i] for i in range(3))


class Tree:
    def __init__(self):
        self.made, self.linked = [], []
        self.nodes = SimpleNamespace(new=self.new)
        self.links = SimpleNamespace(new=lambda source, target: self.linked.append((source, target)))

    def new(self, kind):
        node = SimpleNamespace(kind=kind)
        node.inputs, node.outputs = Sockets(node), Sockets(node)
        self.made.append(node)
        return node

    def of(self, kind):
        return [node for node in self.made if node.kind == kind]

    def into(self, socket):
        return [source for source, target in self.linked if target is socket]


def built(tmp_path, work=2048):
    _, paint = rock(tmp_path)
    tree, asked = Tree(), []

    def picture(path, side):
        asked.append((path.split("/")[-1], side))
        return SimpleNamespace(path=path, side=side, size=(4096, 2048))

    shader = SimpleNamespace(inputs=Sockets(None))
    rocks.Graph(tree, paint.rock, picture, work).build(shader)
    return tree, shader, asked, paint.rock


def test_a_rock_has_a_node_for_each_step_and_each_picture_once(tmp_path):
    tree, _, asked, whole = built(tmp_path)
    sums, _ = forge.rock_surface(whole)
    count = lambda *operations: sum(1 for step in sums.steps if step[0] in operations)

    assert len(tree.of("ShaderNodeTexImage")) == 8, "three control pictures, three normal pictures, the mask and the rock's own normals"
    assert len(tree.of("ShaderNodeMath")) == count(*rocks.MATHS) and len(tree.of("ShaderNodeClamp")) == count("sat")
    assert {node.operation for node in tree.of("ShaderNodeMath")} <= set(rocks.MATHS.values())
    assert len(tree.of("ShaderNodeNormalMap")) == 3 and len(tree.of("ShaderNodeNewGeometry")) == 1
    assert len(tree.of("ShaderNodeValue")) == count("value") + 1, "and the metal a rock has none of"
    assert ("11_0.png", None) in asked and ("10_0.png", None) in asked, "the mask and the rock's own normals as they are"


def test_a_layers_pictures_are_read_through_its_own_coordinates_no_finer_than_the_bake(tmp_path):
    tree, _, asked, whole = built(tmp_path)

    by_picture = {node.image.path.split("/")[-1]: node for node in tree.of("ShaderNodeTexImage")}
    mapping = lambda name: tree.into(by_picture[name].inputs["Vector"])[0].node
    source = lambda name: tree.into(mapping(name).inputs["Vector"])[0].node
    assert (source("20_0.png").uv_map, source("21_0.png").uv_map, source("11_0.png").uv_map) == ("UV0", "UV1", "UV1")
    assert mapping("22_0.png").inputs["Scale"].default_value == (4.0, 4.0, 1.0)
    assert mapping("22_0.png").inputs["Location"].default_value == pytest.approx((0.0, 1.0 - 4.0 - 1.0, 0.0)), "Blender's run up a picture"
    assert mapping("10_0.png").inputs["Scale"].default_value == (1.0, 1.0, 1.0)
    assert by_picture["22_0.png"].image.side == 512 and by_picture["20_0.png"].image.side == 1024, "2048 texels over 4 and over 2 repeats"
    assert [bumps.uv_map for bumps in tree.of("ShaderNodeNormalMap")] == ["UV0", "UV1", "UV0"]


def test_the_rocks_own_normals_are_carried_from_the_model_into_the_world(tmp_path):
    tree, _, _, _ = built(tmp_path)

    world = tree.of("ShaderNodeVectorTransform")[0]
    signed = tree.into(world.inputs["Vector"])[0].node
    assert (world.vector_type, world.convert_from, world.convert_to) == ("VECTOR", "OBJECT", "WORLD")
    assert (signed.operation, signed.inputs[1].default_value, signed.inputs[2].default_value) == ("MULTIPLY_ADD", (2.0,) * 3, (-1.0,) * 3)
    assert tree.into(signed.inputs[0])[0].node.image.path.endswith("10_0.png")


def test_the_surface_feeds_the_principled_shader_and_its_emission_carries_what_one_pass_bakes(tmp_path):
    tree, shader, _, _ = built(tmp_path)

    fed = {name: tree.into(shader.inputs[name]) for name in (rocks.COLOUR, "Normal", "Roughness", rocks.EMISSION)}
    assert all(len(sources) == 1 for sources in fed.values())
    assert fed["Normal"][0].node.operation == "NORMALIZE"
    packed = fed[rocks.EMISSION][0].node
    assert tree.into(packed.inputs[1])[0] is fed["Roughness"][0], "roughness in green"
    assert tree.into(packed.inputs[2])[0].default_value == pytest.approx(0.0), "no metal in blue"
    assert shader.inputs[rocks.STRENGTH].default_value == pytest.approx(1.0)
