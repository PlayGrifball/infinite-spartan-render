import math
from types import SimpleNamespace

import pytest

import forge
import walls
from nodemath import Nodes, Pair, Wire

# A court's own hard light and light beam
HARD = {"Edge_Lerp_Mult": [1.5], "Density_Mult": [0.8], "Reveal_Pattern_Lead": [0.25], "Pattern_Tex_Mult": [0.1],
    "Pattern_transform": [1, 1, 0, 0], "Color_Emissive": [0, 0.37626222, 0.77582246], "Emissive_Mult": [1], "Circuits_Tex_Mult": [0.04],
    "Circuits_Tile": [3, 6], "Circuits_transform": [1, 1, 0, 0], "Density_Add": [0.15], "Energy_1_Scroll": [-0.08, -0.08],
    "Energy_1_Tile": [2, 3], "Energy_transform": [1, 1, 0, 0], "UVD_Tile": [2, 4], "Energy_2_Scroll": [0.04, 0.05],
    "Energy_2_Tile": [1.5, 1.5], "UVD_transform": [1, 1, 0, 0], "Energy_UVD_Mult": [0.03], "Energy_Mult": [0.1],
    "UVD_Scroll": [0.03, 0.02], "Pulse_UVD_Mult": [0], "Reveal_TValue": [1], "Pulse_Time_Mult": [0.3], "Reveal_Softness": [0.1],
    "Pulse_Tile_Mult": [1.5], "Pulse_Pow": [3.5], "Pulse_Mult": [2.5], "LongEdge_Steepness": [2], "LongEdge_Offset": [-0.975],
    "ShortEdge_Steepness": [2.4], "ShortEdge_Offset": [-0.915], "Color_Pulse": [0.45078585, 0.90466136, 1], "Reveal_Edge_Pow": [4],
    "Reveal_Edge_Mult": [1.5], "Reveal_UVD_Mult": [0.015], "Circuit_Parallax": [0.03], "Pattern_Tile": [1, 1], "Energy_Parallax": [0.02],
    "EdgeNoise_transform": [1, 1, 0, 0], "EdgeNoise_Scroll": [0.1, 0.05], "EdgeNoise_Tile": [0.01, 16], "EdgeNoise_Pow": [1.5],
    "EdgeNoise_Mult": [2.5], "LongEdge_Offset_02": [-0.925], "Border_transform": [1, 1, 0, 0], "Border_Tex_Pow": [1],
    "Border_Tex_Mult": [1], "Global_Opacity": [1]}
BEAM = {"diffuse_texture1_transform": [2, 2, 0, 0], "diffuse_texture1_tint": [0.06847818, 0.25415218, 0.8879232],
    "diffuse_texture1_intensity": [25], "diffuse_texture2_transform": [1, 1, 0, 0],
    "diffuse_texture2_tint": [0.02415763, 0.09305898, 0.89626956], "diffuse_texture2_intensity": [100],
    "mask_texture_transform": [0.5, 1.5, 0.25, 0], "mask_texture_bias": [-0.19999999], "alpha_map_transform": [1, 2, 0, 0],
    "use_alpha_map_red": [1], "keep_diffuse_textures_alphas": [0], "alpha_multiplier": [1], "fresnel_intensity": [2], "fresnel_power": [3],
    "fresnel_inv": [1], "map_slide_u": [0.01], "map_slide_v": [-0.1], "map_scale_u": [1], "map_scale_v": [1.5], "map_random_offset": [1],
    "map_random_seed": [0], "uv_distortion_map_transform": [0.5, 1, 0, 2], "uv_distortion_map_slide_u": [0],
    "uv_distortion_map_slide_v": [0], "basemap_uv_distortion_strength": [0.35], "alpha_map_uv_distortion_strength": [0],
    "mask_texture_uv_distortion_strength": [0.01], "time_multiplier": [1]}
SLOTS = {"pattern": 1, "circuits": 2, "energy": 3, "uvd": 4, "edgeNoise": 5, "border": 6, "diffuse1": 1, "diffuse2": 2, "mask": 3, "alpha": 4}


class Socket:
    def __init__(self, node, name, value=0.0):
        self.node, self.name, self.default_value, self.source = node, name, value, None

    def driver_add(self, _):
        self.driver = SimpleNamespace(expression="")
        return SimpleNamespace(driver=self.driver)


class Sockets(list):
    def __getitem__(self, key):
        return next(s for s in self if s.name == key) if isinstance(key, str) else list.__getitem__(self, key)


INPUTS = {"ShaderNodeMath": [("a", 0.0), ("b", 0.0)], "ShaderNodeVectorMath": [("a", (0.0,) * 3), ("b", (0.0,) * 3)],
          "ShaderNodeCombineXYZ": [("X", 0.0), ("Y", 0.0), ("Z", 0.0)], "ShaderNodeSeparateXYZ": [("Vector", (0.0,) * 3)],
          "ShaderNodeTexImage": [("Vector", (0.0,) * 3)], "ShaderNodeNormalMap": [("Strength", 1.0), ("Color", (0.5, 0.5, 1.0, 1.0))],
          "ShaderNodeEmission": [("Color", (1.0,) * 4), ("Strength", 1.0)], "ShaderNodeMixShader": [("Fac", 0.5), ("a", None), ("b", None)],
          "ShaderNodeAddShader": [("a", None), ("b", None)]}
INPUTS |= {"BSDF_PRINCIPLED": [("Alpha", 1.0), ("Specular IOR Level", 0.5), ("Emission Color", (1.0,) * 4), ("Emission Strength", 0.0)], "OUTPUT_MATERIAL": [("Surface", None)]}
OUTPUTS = {"ShaderNodeSeparateXYZ": ["X", "Y", "Z"], "ShaderNodeTexImage": ["Color", "Alpha"], "ShaderNodeVectorMath": ["Vector", "Value"],
           "ShaderNodeNewGeometry": ["Normal", "Incoming", "Backfacing"]}


class Tree:
    """As much of a bpy ShaderNodeTree as walls.py uses, whose sums can be worked out."""

    def __init__(self):
        self.nodes, self.links = self, self
        self.made = []

    def __iter__(self):
        return iter(list(self.made))

    def remove(self, node):
        self.made.remove(node)

    def new(self, kind, socket=None):
        if socket is not None:
            socket.source = kind
            return None
        node = SimpleNamespace(kind=kind, type=kind)
        node.inputs = Sockets(Socket(node, name, value) for name, value in INPUTS.get(kind, []))
        node.outputs = Sockets(Socket(node, name) for name in OUTPUTS.get(kind, ["out"]))
        self.made.append(node)
        return node


def triple(value):
    return tuple(value)[:3] if isinstance(value, (tuple, list)) else (value,) * 3


def worked_out(value):
    """What the nodes behind a Wire, a socket or a plain number make."""
    if isinstance(value, Wire):
        made = worked_out(value.socket)
        return triple(made) if value.width == 3 else made
    if not isinstance(value, Socket):
        return value
    if value.source is not None:
        return worked_out(value.source)
    node = value.node
    if value in node.inputs or value.name == "given":
        return value.default_value
    inputs = [worked_out(socket) for socket in node.inputs]
    if node.kind == "ShaderNodeCombineXYZ":
        return tuple(inputs)
    if node.kind == "ShaderNodeSeparateXYZ":
        return triple(inputs[0])["XYZ".index(value.name)]
    if node.kind == "ShaderNodeTexImage":
        u, v, _ = inputs[0]
        read = [0.12 + 0.1 * math.sin(SLOTS[node.image.slot] * (1.3 * u + 0.7 * (1 - v)) + c) for c in range(4)]
        return read[3] if value.name == "Alpha" else tuple(read[:3])
    how = {"ADD": lambda a, b: a + b, "SUBTRACT": lambda a, b: a - b, "MULTIPLY": lambda a, b: a * b, "DIVIDE": lambda a, b: a / b,
           "MINIMUM": min, "MAXIMUM": max, "POWER": lambda a, b: a ** b, "GREATER_THAN": lambda a, b: float(a > b), "SINE": lambda a, b: math.sin(a)}[node.operation]
    if node.kind == "ShaderNodeMath":
        return how(*inputs)
    return tuple(how(a, b) for a, b in zip(triple(inputs[0]), triple(inputs[1])))


def given(m, value):
    """A number the nodes cannot know before they run."""
    return Wire(m, Socket(SimpleNamespace(inputs=[], kind="given"), "given", value))


def drawn(shader, fields, *numbers):
    m = Nodes(Tree())
    images = {slot: SimpleNamespace(slot=slot, size=(512, 512)) for slot in SLOTS}
    wired = [Pair(given(m, n[0]), given(m, n[1])) if isinstance(n, tuple) else given(m, n) for n in numbers]
    colour, share = shader(m, fields, walls.Pictures(m, images), *wired)
    return [*worked_out(colour), worked_out(share)]


# What the same shader gives in Grif's hardLight.ts, a port of its own, for the same fields, places and pictures
@pytest.mark.parametrize("numbers, expected", zip(
    [((.2, .3), (.1, .05), (3, 1.5), (.2, -.4), 1.5), ((.5, .6), (.5, .5), (7, 2), (0, .3), 8), ((.9, .1), (.93, .4), (7, 2), (-1, .5), 3.2)],
    [[0.913283, 1.832825, 2.025979, 1], [0.000475, 0.547835, 1.128408, 0.454382], [0.131635, 0.807721, 1.444072, 0.759005]]))
def test_the_hard_light_is_what_the_viewers_port_makes_of_it(numbers, expected):
    assert drawn(walls.hard_light, HARD, *numbers) == pytest.approx(expected, abs=2e-5)


@pytest.mark.parametrize("numbers, expected", zip([((.2, .3), .4, 1.5), ((.7, .9), .95, 7)], [[0.238559, 1.353432, 4.46535, 0.069518], [0.31031, 0.550179, 0.502494, 0.000047]]))
def test_the_light_beam_is_what_the_viewers_port_makes_of_it(numbers, expected):
    assert drawn(walls.light_beam, BEAM, *numbers) == pytest.approx(expected, abs=2e-5)


def test_the_games_stand_in_picture_is_its_grey_alone():
    m = Nodes(Tree())
    read = walls.Pictures(m, {"mask": SimpleNamespace(slot="mask", size=(16, 16))})("mask", Pair(given(m, 0.99), given(m, 0.99)))
    assert worked_out(read.socket.node.inputs[0]) == (0.25, 0.75, 0.0)


def test_every_field_and_picture_a_wall_reads_is_carried():
    assert set(HARD) == {name for name, _, _ in forge.HARD_LIGHT_FIELDS}
    assert set(BEAM) == {name for name, _, _ in forge.LIGHT_BEAM_FIELDS}


def test_plain_numbers_make_no_node():
    tree = Tree()
    m = Nodes(tree)
    assert [m.mix(1.0, 3.0, 0.5), m.clamp(3.0), m.power(4.0, 0.5), m.sine(0.0)] == pytest.approx([2.0, 1.0, 2.0, 0.0])
    assert m.math("MULTIPLY", (1.0, 2.0, 3.0), 2.0) == pytest.approx((2.0, 4.0, 6.0))
    assert tree.made == []


def test_a_wall_is_thinnest_across_and_its_faces_enclose_the_panels():
    box = [(x, y, z) for x in (0, 10) for y in (-0.01, 0.01) for z in (0, 4)]
    assert walls.thin_axis(box) == 1
    assert walls.enclosing([-0.01, 0.01, 0.01], -0.05, 0.03, 0.02) == pytest.approx([-0.07, 0.05, 0.05])


def test_a_material_tells_its_layer():
    layer = walls.layers([SimpleNamespace(shader="hardLight"), SimpleNamespace(shader="glass")], {"a": 0, "b": 1, "c": 9}.get)
    assert [layer(SimpleNamespace(name=name)) for name in "abcd"] == ["hardLight", "glass", None, None]


class Placed:
    """A mathutils Matrix, as far as in_order goes: a scale, then a place."""

    def __init__(self, scale=1.0, at=(0.0, 0.0, 0.0)):
        self.scale, self.at = scale, at

    def to_3x3(self):
        return [[self.scale if i == k else 0.0 for k in range(3)] for i in range(3)]

    def __matmul__(self, point):
        return [self.scale * v + a for v, a in zip(point, self.at)]


def wall(shader, thick, scale=1.0, at=(0.0, 0.0, 0.0)):
    vertices = [SimpleNamespace(co=[x / scale, y / scale, z / scale]) for x in (0.0, 10.0) for y in (-thick, thick) for z in (0.0, 4.0)]
    mesh = SimpleNamespace(vertices=vertices)
    mesh.copy = lambda: mesh
    return SimpleNamespace(data=mesh, matrix_world=Placed(scale, at), material_slots=[SimpleNamespace(material=shader), SimpleNamespace(material=None)])


def faces(obj):
    places = [(obj.matrix_world @ vertex.co)[1] for vertex in obj.data.vertices]
    return [min(places), max(places)]


def test_each_walls_pane_and_beam_are_just_outside_its_own_panel():
    near, far = wall("hardLight", 0.05), wall("hardLight", 0.1, at=(0.0, 90.0, 0.0))
    # Off to one side in the panel, as a map has them, and of another scale
    pane, beam, floor = wall("glass", 0.005, scale=3.0, at=(0.0, 0.03, 0.0)), wall("lightBeam", 0.05, at=(0.0, 90.001, 0.0)), wall(None, 0.5)
    walls.in_order([near, far, pane, beam, floor], lambda shader: shader, "glass")
    assert faces(near) == pytest.approx([-0.05, 0.05]) and faces(floor) == pytest.approx([-0.5, 0.5])
    assert faces(pane) == pytest.approx([-0.07, 0.07])
    assert faces(beam) == pytest.approx([89.89, 90.11])


def flat(name="wall"):
    """A material as court.py makes it: one shader and the output."""
    tree = Tree()
    tree.new("BSDF_PRINCIPLED")
    tree.new("OUTPUT_MATERIAL")
    return SimpleNamespace(name=name, users=1, node_tree=tree, surface_render_method="", use_backface_culling=False)


def light(shader, fields=(), slots=()):
    return forge.HardLight(tuple((name, tuple(values)) for name, values in dict(fields).items()), tuple((slot, slot + ".png") for slot in slots), shader)


def picture(slot, size=(512, 512)):
    return SimpleNamespace(slot=slot, size=size, colorspace_settings=SimpleNamespace(name=""), scale=lambda *size: None)


@pytest.mark.parametrize("shader, fields, method, joined", [("hardLight", HARD, "DITHERED", "ShaderNodeMixShader"), ("lightBeam", BEAM, "BLENDED", "ShaderNodeAddShader")])
def test_a_lights_nodes_take_the_flat_shaders_place(shader, fields, method, joined):
    material = flat()
    walls.draw(material, light(shader, fields), {slot: picture(slot) for slot in SLOTS}, "glass")
    kinds = [node.kind for node in material.node_tree]
    output = next(node for node in material.node_tree if node.kind == "OUTPUT_MATERIAL")
    assert (material.surface_render_method, material.use_backface_culling) == (method, True)
    assert "BSDF_PRINCIPLED" not in kinds and output.inputs["Surface"].source.node.kind == joined
    clock = next(node for node in material.node_tree if node.kind == "ShaderNodeValue")
    assert clock.outputs[0].driver.expression == "frame / 24", "the patterns move with the file"


def test_a_pane_keeps_its_shader_and_takes_its_opacity_from_its_picture():
    material = flat()
    walls.draw(material, light("glass"), {"opacity": picture("opacity")}, "glass")
    shader = next(node for node in material.node_tree if node.kind == "BSDF_PRINCIPLED")
    assert shader.inputs["Alpha"].source is not None and shader.inputs["Specular IOR Level"].default_value == pytest.approx(0.0)
    assert shader.inputs["Emission Color"].default_value == pytest.approx((*walls.VEIL, 1.0)) and shader.inputs["Emission Strength"].default_value == pytest.approx(1.0)
    assert material.surface_render_method == "BLENDED"


def test_pictures_are_read_in_their_curve_and_no_larger_than_a_courts_file_has_them():
    scaled = []
    def load(path):
        made = picture(path, (2048, 1024))
        made.scale = lambda *size: scaled.append((path, size))
        return made
    made = walls.load(SimpleNamespace(load=load), light("hardLight", slots=("pattern", "uvd")))
    assert {slot: image.colorspace_settings.name for slot, image in made.items()} == {"pattern": "sRGB", "uvd": "Non-Color"}
    assert scaled == [("pattern.png", (1024, 512)), ("uvd.png", (256, 128))]


def test_every_wall_is_drawn_but_one_whose_picture_is_missing(capsys):
    def load(path):
        if path == "gone.png":
            raise RuntimeError("no such file")
        return picture("opacity")
    pane, lost, floor, unused = flat("0"), flat("1"), flat("floor"), flat("0")
    unused.users = 0
    bpy = SimpleNamespace(data=SimpleNamespace(materials=[pane, lost, floor, unused], images=SimpleNamespace(load=load)))
    lights = [light("glass", slots=("opacity",)), forge.HardLight((), (("opacity", "gone.png"),), "glass")]
    assert walls.draw_all(bpy, lights, {"0": 0, "1": 1}.get, "glass") == 1
    assert "ISR_WALL_FLAT 1: no such file" in capsys.readouterr().out
