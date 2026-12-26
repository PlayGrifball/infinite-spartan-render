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
    assert len(tree.of("ShaderNodeMath")) == count(*rocks.MATHS) and len(tree.of("ShaderNodeClamp")) == count("sat") + 1
    assert [node.name for node in tree.of("ShaderNodeClamp") if getattr(node, "name", None)] == [rocks.GRAIN], "what its grain leaves of the light, for probelight.py"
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


def test_what_lies_under_the_layers_is_the_rocks_own_normal_and_how_much_of_each_layer_shows(tmp_path):
    _, paint = rock(tmp_path)
    tree, shader = Tree(), SimpleNamespace(inputs=Sockets(None))

    rocks.Graph(tree, paint.rock, lambda path, side: SimpleNamespace(path=path, side=side, size=(2048, 2048)), 2048).build(shader, layered=False)

    assert not tree.into(shader.inputs[rocks.COLOUR]) and not tree.into(shader.inputs["Roughness"])
    own = tree.into(shader.inputs["Normal"])[0].node
    assert own.operation == "NORMALIZE"
    assert tree.into(own.inputs[0])[0].node.kind == "ShaderNodeCombineXYZ"
    weights = tree.into(shader.inputs[rocks.EMISSION])[0].node
    assert [tree.into(weights.inputs[k])[0].node.kind for k in range(3)] == ["ShaderNodeMath", "ShaderNodeMath", "ShaderNodeValue"]


class Embedder:
    """rig._Embedder's part in add_rocks: a texture for each picture that can be read, None for one that cannot."""

    def __init__(self, doc, binary, image_bytes):
        self.doc, self.binary, self.image_bytes, self.made = doc, binary, image_bytes, {}

    def texture(self, key, wrap):
        found = self.image_bytes(key)
        if found is None:
            return None
        if key not in self.made:
            self.made[key] = len(self.made)
            self.binary += found
        return self.made[key]


def with_rocks(tmp_path, names, missing=(), sets=(0, 1), count=1):
    _, paint = rock(tmp_path)
    doc = {"materials": [{"name": name} for name in names]}
    read = lambda what, kind: None if kind in missing else b"jpg"
    said = {}
    data = rocks.add_rocks(b"glb", [(paint.rock, "weights picture")] * count, list(sets), read, Embedder, lambda data: (doc, b""),
                           lambda doc, binary: said.update(doc=doc, binary=binary) or b"new")
    return data, doc, said, paint.rock


def test_a_baked_rocks_material_carries_its_layers_for_a_viewer_that_lays_them_itself(tmp_path):
    data, doc, said, whole = with_rocks(tmp_path, ["court-2a2a2a-r66-m00-tr0", "court-ffffff-r50-m00-t3", "court-2a2a2a-r66-m00-tr7"])

    carried = doc["materials"][0]["extensions"][rocks.EXTENSION]
    assert data == b"new" and doc["extensionsUsed"] == [rocks.EXTENSION]
    assert carried["textures"] == {"weights": 0, "control0": 1, "bumps0": 2, "control1": 3, "bumps1": 4, "control2": 5, "bumps2": 6, "own": 7}, "the rock's own normals the last"
    assert (carried["texCoord"], carried["ownTexCoord"], carried["strength"]) == (0, 1, 1.0)
    assert [layer["second"] for layer in carried["layers"]] == [False, True, False]
    assert carried["layers"][2] == {"second": False, "scale": [4.0, 4.0], "offset": [0.0, 1.0], "bumpsScale": [4.0, 4.0], "bumpsOffset": [0.0, 1.0],
                                    "colors": [[0.0, 0.0, 0.0], [0.5, 0.5, 0.5], [1.0, 1.0, 1.0]], "rough": [0.0, 1.0], "strength": 1.0}
    assert "extensions" not in doc["materials"][1] and "extensions" not in doc["materials"][2], "no rock, and a rock that was not baked"
    assert said["binary"] == b"jpg" * 8 and doc["buffers"][0]["byteLength"] == 24, "padded to four bytes"


@pytest.mark.parametrize("names, missing, sets, count", [
    (["court-ffffff-r50-m00-t3", None], (), (0, 1), 1),
    (["court-2a2a2a-r66-m00-tr0"], ("bumps",), (0, 1), 1),
    (["court-2a2a2a-r66-m00-tr0"], (), (None, 0), 1),
    (["court-2a2a2a-r66-m00-tr0"], (), (0, 1), 0),
])
def test_a_file_without_a_baked_rock_or_whose_pictures_cannot_be_read_stays_as_it_is(tmp_path, names, missing, sets, count):
    data, doc, _, _ = with_rocks(tmp_path, names, missing, sets, count)

    assert data == b"glb" and all("extensions" not in material for material in doc["materials"])


def test_a_rock_whose_own_normals_cannot_be_read_goes_without_them(tmp_path):
    data, doc, _, _ = with_rocks(tmp_path, ["court-2a2a2a-r66-m00-tr0"], ("own",))

    textures = doc["materials"][0]["extensions"][rocks.EXTENSION]["textures"]
    assert data == b"new" and "own" not in textures and len(textures) == 7


def test_a_rock_is_known_by_the_number_its_material_ends_with():
    assert rocks.stone_of("court-2a2a2a-r66-m00-tr12") == 12
    assert rocks.stone_of("court-2a2a2a-r66-m00-t12") is None and rocks.stone_of("court-tr") is None and rocks.stone_of(None) is None
