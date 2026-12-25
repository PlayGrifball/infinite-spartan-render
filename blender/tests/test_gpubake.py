from types import SimpleNamespace

import numpy
import pytest

import gpubake

CARD = "AMD Radeon Graphics (radeonsi, rembrandt)"
NODES = ["/dev/dri/renderD128"]


class Socket:
    # Equal only to itself, as Blender's are
    def __init__(self, name, value=0.0):
        self.name, self.default_value = name, value


class Node:
    def __init__(self, kind, name=None, inputs=(), outputs=("Color",), node_tree=None):
        self.type, self.name = kind, name or kind
        self.inputs = {n: Socket(n, 1.0 if n == "Alpha" else 0.0) for n in inputs}
        self.outputs = {n: Socket(n) for n in outputs}
        if node_tree is not None:
            self.node_tree = node_tree


class Links(list):
    def new(self, a, b):
        self.append(SimpleNamespace(from_socket=a, to_socket=b))


class Tree:
    def __init__(self, *nodes):
        self.nodes, self.links = list(nodes), Links()

    def join(self, a, output, b, name):
        self.links.append(SimpleNamespace(from_node=a, from_socket=a.outputs[output], to_node=b, to_socket=b.inputs[name]))


def shader():
    return Node("BSDF_PRINCIPLED", inputs=("Base Color", "Roughness", "Metallic", "Emission Color", "Emission Strength", "Alpha", "Coat Weight", "Sheen Weight", "Normal", "Specular IOR Level"))


def seen(tree):
    return gpubake.flat(tree, (gpubake.EMISSION, gpubake.STRENGTH))


@pytest.fixture(autouse=True)
def not_chosen(monkeypatch):
    monkeypatch.setattr(gpubake, "_chosen", None)
    monkeypatch.delenv("ISR_DEVICE", raising=False)


@pytest.mark.parametrize(("value", "nodes", "renderer", "device"), [
    ("auto", NODES, CARD, "gpu"), ("", NODES, CARD, "gpu"), (None, NODES, CARD, "gpu"), ("GPU", NODES, CARD, "gpu"),
    ("cpu", NODES, CARD, "cpu"), ("auto", [], CARD, "cpu"), ("auto", NODES, "llvmpipe (LLVM 20)", "cpu"), ("auto", NODES, "", "cpu"),
])
def test_the_switch_takes_the_card_when_there_is_one_unless_told_otherwise(value, nodes, renderer, device):
    assert gpubake.choose(value, nodes, lambda: renderer) == device


@pytest.mark.parametrize("nodes", [[], NODES])
def test_asked_for_the_card_without_one_it_says_so(nodes):
    with pytest.raises(RuntimeError, match="no graphics card"):
        gpubake.choose("gpu", nodes, lambda: "llvmpipe")


def test_the_driver_is_not_started_without_a_device_or_for_the_cpu():
    def started():
        raise AssertionError("the driver was started")

    assert gpubake.choose("auto", [], started) == "cpu"
    assert gpubake.choose("cpu", NODES, started) == "cpu"


def test_a_switch_that_is_no_device_is_an_error():
    with pytest.raises(ValueError, match="fast"):
        gpubake.wanted("fast")


def test_a_driver_that_does_not_start_leaves_the_cpu_and_is_announced_first(monkeypatch, capsys):
    def broken():
        raise SystemError("no display")

    monkeypatch.setattr(gpubake.glob, "glob", lambda _: NODES)
    monkeypatch.setattr(gpubake.os, "access", lambda *_: True)
    monkeypatch.setattr(gpubake, "_renderer", broken)

    assert gpubake.device() == "cpu"
    said = capsys.readouterr().out.splitlines()
    assert said[0] == "ISR_GPU starting", "the service makes the run again on the CPU when the driver kills Blender"
    assert said[-1] == "ISR_DEVICE cpu"


def test_a_material_of_pictures_alone_is_flat_through_its_groups():
    picture, bsdf = Node("TEX_IMAGE", inputs=("Vector",)), shader()
    end = Node("GROUP_OUTPUT", inputs=("Shader",))
    start = Node("GROUP_INPUT", outputs=("Mask",))
    inner = Tree(start, bsdf, end)
    inner.join(start, "Mask", bsdf, "Emission Color")
    group = Node("GROUP", inputs=("Mask",), node_tree=inner)
    outer = Tree(picture, group)
    outer.join(picture, "Color", group, "Mask")
    assert seen(outer)

    # The surface's direction, given to the group from outside
    geometry = Node("NEW_GEOMETRY", outputs=("Normal",))
    outer.nodes.append(geometry)
    outer.join(geometry, "Normal", picture, "Vector")
    assert not seen(outer)


def test_a_bump_that_only_turns_the_surface_leaves_its_colour_flat():
    bsdf, bump = shader(), Node("BUMP", outputs=("Normal",))
    tree = Tree(bsdf, bump)
    tree.join(bump, "Normal", bsdf, "Normal")
    assert seen(tree)
    tree.join(bump, "Normal", bsdf, "Emission Color")
    assert not seen(tree)


def test_shape_inside_a_group_that_feeds_the_colour_is_found():
    geometry, end = Node("NEW_GEOMETRY", outputs=("Position",)), Node("GROUP_OUTPUT", inputs=("Color",))
    inner = Tree(geometry, end)
    inner.join(geometry, "Position", end, "Color")
    group, bsdf = Node("GROUP", node_tree=inner), shader()
    tree = Tree(group, bsdf)
    tree.join(group, "Color", bsdf, "Emission Color")
    assert not seen(tree)


@pytest.mark.parametrize(("output", "flat"), [("UV", True), ("Object", False)])
def test_texture_coordinates_are_the_mesh_s_own(output, flat):
    coordinates, bsdf = Node("TEX_COORD", outputs=("UV", "Object")), shader()
    tree = Tree(coordinates, bsdf)
    tree.join(coordinates, output, bsdf, "Emission Color")
    assert seen(tree) is flat


@pytest.mark.parametrize("kind", ["BSDF_TRANSPARENT", "BSDF_DIFFUSE", "BSDF_METALLIC", "ADD_SHADER", "EMISSION"])
def test_a_material_of_another_shader_is_left_to_cycles(kind):
    assert not seen(Tree(shader(), Node(kind)))


def test_a_layer_over_the_glow_is_left_to_cycles():
    for name, value in (("Coat Weight", 1.0), ("Sheen Weight", 0.2)):
        bsdf = shader()
        bsdf.inputs[name].default_value = value
        assert not seen(Tree(bsdf)), name
    mask, bsdf = Node("TEX_IMAGE"), shader()
    tree = Tree(mask, bsdf)
    tree.join(mask, "Color", bsdf, "Coat Weight")
    assert not seen(tree)


def test_islands_grow_by_the_margin_and_keep_their_own_texels():
    covered = numpy.zeros((9, 9), dtype=bool)
    covered[4, 4] = True
    pixels = numpy.zeros((9, 9, 4), dtype=numpy.float32)
    pixels[4, 4] = (0.2, 0.4, 0.6, 1)

    gpubake.grown(pixels, covered, 2)

    away = abs(numpy.arange(9) - 4)
    near = away[:, None] + away[None, :] <= 2
    assert numpy.allclose(pixels[near], (0.2, 0.4, 0.6, 1)), "beside, not across a corner: as Blender grows them"
    assert not pixels[~near].any()
    assert covered.sum() == 1, "the caller's own is left as it is"


def test_a_texel_between_two_islands_is_their_mean_and_a_corner_stays_inside():
    covered = numpy.array([[True, False, True]])
    pixels = numpy.array([[[0.0], [9.0], [1.0]]], dtype=numpy.float32)
    gpubake.grown(pixels, covered, 1)
    assert pixels[0, :, 0].tolist() == [0.0, 0.5, 1.0]
    empty = numpy.zeros((4, 4, 4), dtype=numpy.float32)
    assert not gpubake.grown(empty, numpy.zeros((4, 4), dtype=bool), 8).any()


def test_a_material_the_driver_could_not_make_is_seen():
    covered = numpy.ones((10, 10), dtype=bool)
    pixels = numpy.full((10, 10, 4), 0.5, dtype=numpy.float32)
    assert not gpubake.is_broken(pixels, covered)
    pixels[:2] = (1, 0, 1, 1)
    assert gpubake.is_broken(pixels, covered)
    assert not gpubake.is_broken(pixels, numpy.zeros((10, 10), dtype=bool))


class Blender:
    def __init__(self):
        self.baked = []
        self.data = SimpleNamespace(objects=[])
        self.ops = SimpleNamespace(object=SimpleNamespace(bake=lambda **how: self.baked.append(how["type"]) or self.extra.append(how.get("pass_filter"))))
        self.extra = []


class Switch:
    """Stands in for rig.Shown, which has tests of its own (test_rig.py)."""
    made = []

    def __init__(self, trees, names):
        self.names, self.showed, self.put_back = list(names), [], 0
        Switch.made.append(self)

    def show(self, name):
        self.showed.append(name)

    def back(self):
        self.put_back += 1


def piece(monkeypatch, device, names, draw=lambda *_: None, side=512, tree=None, modifiers=()):
    """Bakes a piece's passes; gives what baked each, what Blender's own bakes were, and the switches wired."""
    monkeypatch.setattr(gpubake, "_chosen", device)
    monkeypatch.setattr(gpubake.rig, "Shown", Switch)
    Switch.made = []
    tree = tree or Tree(shader())
    blender = Blender()
    obj = SimpleNamespace(name="piece", modifiers=modifiers, type="MESH", hide_render=False, material_slots=[SimpleNamespace(material=SimpleNamespace(node_tree=tree))])
    with gpubake.Bakes(blender, obj, [tree], names, draw=draw) as bakes:
        used = [bakes.bake(name, SimpleNamespace(size=(side, side)), 8) for name in names]
    assert all(switch.put_back == 1 for switch in Switch.made), "the material is as it was"
    return used, blender, Switch.made


def test_a_piece_s_passes_are_wired_once_on_the_card_and_its_directions_are_cycles_own(monkeypatch):
    used, blender, switches = piece(monkeypatch, "gpu", ["colour", "rough", "normal", "glow", "metal"])
    assert used == ["gpu", "gpu", "cpu", "gpu", "gpu"]
    assert blender.baked == ["NORMAL"]
    assert [(s.names, s.showed) for s in switches] == [(["colour", "rough", "glow", "metal"], ["colour", "rough", "glow", "metal"])]


def test_on_the_cpu_every_pass_is_blender_s_own(monkeypatch):
    used, blender, switches = piece(monkeypatch, "cpu", ["colour", "rough", "normal", "glow", "metal"])
    assert used == ["cpu"] * 5 and not switches
    assert blender.baked == ["DIFFUSE", "ROUGHNESS", "NORMAL", "EMIT", "EMIT"]
    assert blender.extra == [{"COLOR"}, None, None, None, None]


def test_a_pass_the_card_cannot_draw_is_baked_by_cycles_with_the_material_as_it_was(monkeypatch):
    for error in (gpubake.Unsupported("a shader too large"), RuntimeError("out of memory")):
        def fails(*_, error=error):
            raise error

        used, blender, switches = piece(monkeypatch, "gpu", ["colour"], draw=fails)
        assert (used, blender.baked, len(switches)) == (["cpu"], ["DIFFUSE"], 1)


def test_only_the_passes_a_material_s_shape_has_a_part_in_are_cycles_own(monkeypatch):
    bsdf, geometry = shader(), Node("NEW_GEOMETRY", outputs=("Normal",))
    tree = Tree(bsdf, geometry)
    tree.join(geometry, "Normal", bsdf, "Base Color")
    used, blender, _ = piece(monkeypatch, "gpu", ["colour", "surface"], tree=tree)
    assert (used, blender.baked) == (["cpu", "gpu"], ["DIFFUSE"])


@pytest.mark.parametrize(("side", "device"), [(64, "cpu"), (128, "cpu"), (256, "gpu")])
def test_a_small_decal_keeps_cycles_edges(monkeypatch, side, device):
    bsdf = shader()
    bsdf.inputs["Alpha"].default_value = 0.5
    used, _, _ = piece(monkeypatch, "gpu", ["colour"], side=side, tree=Tree(bsdf))
    assert used == [device]


def test_a_mesh_that_a_modifier_changes_is_cycles_own(monkeypatch):
    for kind, device in (("ARMATURE", "gpu"), ("SUBSURF", "cpu")):
        used, _, _ = piece(monkeypatch, "gpu", ["glow"], modifiers=[SimpleNamespace(type=kind)])
        assert used == [device]


@pytest.mark.parametrize(("device", "full", "engine", "samples"), [("gpu", False, "BLENDER_EEVEE", 64), ("gpu", True, "BLENDER_EEVEE", 128), ("cpu", False, "CYCLES", 48), ("cpu", True, "CYCLES", 128)])
def test_the_still_pictures_are_drawn_on_the_device_chosen(monkeypatch, device, full, engine, samples):
    monkeypatch.setattr(gpubake, "_chosen", device)
    engines = [SimpleNamespace(identifier=name) for name in ("BLENDER_EEVEE", "CYCLES")]
    blender = SimpleNamespace(types=SimpleNamespace(RenderSettings=SimpleNamespace(bl_rna=SimpleNamespace(
        properties={"engine": SimpleNamespace(enum_items=engines)}))))
    scene = SimpleNamespace(render=SimpleNamespace(engine=None), eevee=SimpleNamespace(), cycles=SimpleNamespace())

    gpubake.picture_engine(blender, scene, full)

    assert scene.render.engine == engine
    assert (scene.eevee.taa_render_samples if device == "gpu" else scene.cycles.samples) == samples


class Kept(list):
    def get(self, name):
        return next((x for x in self if x.name == name), None)


@pytest.mark.parametrize("stage", [True, False])
def test_after_the_last_bake_the_card_lets_go_of_its_pictures_and_materials(stage):
    freed = []
    scenes = Kept([SimpleNamespace(name="Scene")] + ([SimpleNamespace(name="gpu-bake")] if stage else []))
    worn, baked = SimpleNamespace(users=2), SimpleNamespace(users=0)
    materials = Kept([worn, baked])
    images = [SimpleNamespace(gl_free=lambda: freed.append(1))]

    gpubake.finish(SimpleNamespace(data=SimpleNamespace(scenes=scenes, images=images, materials=materials)), [worn, baked])

    assert [x.name for x in scenes] == ["Scene"]
    assert len(freed) == int(stage)
    assert materials == [worn], "one still worn is exported"


def test_a_piece_s_next_pass_grows_as_its_first_and_another_piece_as_its_own():
    covered, other = numpy.zeros((8, 8), dtype=bool), numpy.zeros((8, 8), dtype=bool)
    covered[2, 2] = other[5, 5] = True
    for at, colour in ((covered, 0.25), (covered, 0.75), (other, 0.5)):
        pixels = numpy.zeros((8, 8, 4), dtype=numpy.float32)
        pixels[at] = colour
        gpubake.grown(pixels, at, 1)
        assert numpy.unique(pixels).tolist() == [0.0, colour]
        assert numpy.count_nonzero(pixels[..., 0]) == 5
