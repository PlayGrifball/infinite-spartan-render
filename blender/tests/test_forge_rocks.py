"""A rock baked whole: its three layers under its mask and its own normal picture, as the game's rock shader works
them out."""
import math
from types import SimpleNamespace

import pytest

import forge
from test_forge import Paints, Thing, data_with, probe

LAYERS = forge.ROCK_LAYERS
MACRO = forge.ROCK_MACRO


def fields(changed=None):
    """A rock's buffer as the game's rocks have it: grey layers under a darker third, each repeated its own way."""
    found = {MACRO.strength: [1.0], MACRO.start: [0.0001], MACRO.end: [0.0]}
    for number, at in enumerate(LAYERS):
        found.update({at.bottom: [0.0, 0.0, 0.0], at.mid: [0.5, 0.5, 0.5, 0.0], at.top: [1.0, 1.0, 1.0, 0.0], at.white: [1.0], at.black: [0.0],
                      at.scale: [2.0 + number, 2.0 + number], at.offset: [0.0, 0.5 * number], at.strength: [1.0], at.height: [1.0]})
        if at.opacity is not None:
            found.update({at.opacity: [1.0], at.previous: [1.0], at.blend: [0.0], at.lift: [0.0]})
    found[LAYERS[1].second] = [1e-45]
    found.update(changed or {})
    return found


def pictures(changed=None):
    found = {MACRO.normal: 10, MACRO.mask: 11}
    for number, at in enumerate(LAYERS):
        found.update({at.control: 20 + number, at.normal: 30 + number})
    found.update(changed or {})
    return {offset: bitmap for offset, bitmap in found.items() if bitmap is not None}


def rock(tmp_path, name="80", own=None, textures=None):
    data = probe(data_with(tmp_path), name, forge.ROCK_SHADER, own or fields(), textures or pictures())
    return data, forge.Materials(data, None, None, Paints({"22_0.png": (0.5, 1.0, 0.3, 0.25)})).paint_of(name, 0, 0)


def test_a_rock_is_read_whole_with_its_three_layers_its_mask_and_its_own_normals(tmp_path):
    data, paint = rock(tmp_path)

    file = lambda bitmap: str(data / "probe" / "bitmaps" / f"{bitmap}_0.png")
    whole = paint.rock
    assert (whole.macro, whole.mask, whole.strength) == (file(10), file(11), 1.0)
    assert [(layer.control, layer.bumps) for layer in whole.layers] == [(file(20), file(30)), (file(21), file(31)), (file(22), file(32))]
    assert [layer.frame for layer in whole.layers] == [((2.0, 2.0), (0.0, 0.0)), ((3.0, 3.0), (0.0, 0.5)), ((4.0, 4.0), (0.0, 1.0))]
    assert [layer.second for layer in whole.layers] == [False, True, False]
    assert whole.layers[0][9:] == (1.0, 0.0, 0.0, 0.0), "the first layer lies under the others: nothing to blend it by"
    assert whole.layers[2].colours == ((0.0, 0.0, 0.0), (0.5, 0.5, 0.5), (1.0, 1.0, 1.0)) and whole.layers[2].rough == (0.0, 1.0)
    assert paint.tiles is not None, "the one layer it repeats where it cannot be baked stays"


def test_a_layers_pictures_repeat_by_its_scale_and_offset_then_by_their_own_transform(tmp_path):
    _, paint = rock(tmp_path, own=fields({LAYERS[0].transform: [2.0, 0.5, 0.25, 0.0], LAYERS[0].offset: [0.5, 1.0]}))

    assert paint.rock.layers[0].frame == ((4.0, 1.0), (1.25, 0.5))
    assert paint.rock.layers[0].bumps_frame == ((2.0, 2.0), (0.5, 1.0)), "each picture has its own"


@pytest.mark.parametrize("own, textures", [
    (None, pictures({MACRO.normal: None})),
    (None, pictures({MACRO.mask: None})),
    (None, pictures({LAYERS[0].normal: None})),
    (fields({LAYERS[1].world: [1e-45]}), None),
    (fields({MACRO.end: [50.0]}), None),
    (fields({MACRO.transform: [2.0, 2.0, 0.0, 0.0]}), None),
])
def test_a_rock_that_lacks_a_picture_or_is_drawn_another_way_keeps_its_one_repeated_layer(tmp_path, own, textures):
    _, paint = rock(tmp_path, own=own, textures=textures)

    assert paint.rock is None and paint.tiles is not None


def test_a_rock_whose_buffer_ends_early_is_not_read_whole(tmp_path):
    data = probe(data_with(tmp_path), "80", forge.ROCK_SHADER, {k: v for k, v in fields().items() if k < 600}, pictures(), rows=150)
    short = forge.read_probed({"shader": forge.ROCK_SHADER, "post_process": [{"constants": [[0.0] * 4] * 20, "textures": []}]})

    assert forge.rock_of(short, lambda bitmap: "file") is None
    assert forge.Materials(data, None, None, Paints({"22_0.png": (0.5, 1.0, 0.3, 0.25)})).paint_of("80", 0, 0).rock is not None


def lerp(a, b, t):
    return a + (b - a) * t


def sat(v):
    return min(max(v, 0.0), 1.0)


def quaternion_turn(start, end, v):
    """The shader's turn of v as start turns onto end (its quaternion, written out as its bytecode has it)."""
    cross = lambda a, b: (a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0])
    dot = lambda a, b: sum(x * y for x, y in zip(a, b))
    d = dot(start, end) + 1.0
    s = math.sqrt(d * 2.0)
    u, w = tuple(c / s for c in cross(start, end)), d / s
    side = cross(u, v)
    return tuple(2.0 * u[i] * dot(u, v) + 2.0 * w * side[i] + (w * w - dot(u, u)) * v[i] for i in range(3))


def shader(whole, texels, frames, surface, macro):
    """The rock shader's material, straight from its bytecode: `texels` {(kind, layer) or (mask,): channels}."""
    mask = texels[(forge.MASK,)]
    layers = []
    for number, layer in enumerate(whole.layers):
        r, g, b, a = texels[(forge.CONTROL, number)]
        high = 1.0 if a >= 0.5 else 0.0
        t = (a - high * 0.5) * 2.0
        colour = tuple(bottom * (1 - t) * (1 - high) + mid * ((1 - t) * high + t * (1 - high)) + top * t * high for bottom, mid, top in zip(*layer.colours))
        x, y = ((2.0 * c - 1.0) * layer.strength for c in texels[(forge.BUMPS, number)][:2])
        normal = frames[number](x, -y, math.sqrt(sat(1.0 - x * x - y * y)))
        layers.append((colour, r * layer.rough[1] + layer.rough[0], sat(sat(layer.strength) * (g - 1.0) + 1.0), layer.height * (b - 0.5), normal))
    one, two, three = layers
    second, third = whole.layers[1], whole.layers[2]
    over = sat((10 * second.blend + 1) * sat(two[3] - 1.0 - second.previous * one[3] + 3.0 * sat(mask[0] + second.lift)) - 5 * second.blend) * second.opacity
    colour = tuple(lerp(a, b, over) for a, b in zip(one[0], two[0]))
    rough, shade, height = (lerp(one[i], two[i], over) for i in (1, 2, 3))
    normal = tuple(lerp(a, b, over) for a, b in zip(one[4], two[4]))
    top = sat((10 * third.blend + 1) * sat(three[3] - 1.0 + 3.0 * sat(mask[1] + third.lift) - third.previous * height) - 5 * third.blend) * third.opacity
    laid = tuple(2.0 * c * under if c <= 0.5 else 1.0 - 2.0 * (1.0 - c) * (1.0 - under) for c, under in zip(three[0], colour))
    colour = tuple(lerp(under, l, top) for under, l in zip(colour, laid))
    normal = tuple(lerp(n, t, top) for n, t in zip(normal, quaternion_turn(surface, three[4], normal)))
    return SimpleNamespace(colour=colour, rough=lerp(rough, three[1], top), shade=lerp(shade, three[2], top),
                           normal=quaternion_turn(surface, tuple(c * whole.strength for c in macro), normal))


def tilted(lean):
    """A layer's frame: a tangent normal carried into the world by a frame that leans along x."""
    length = math.hypot(1.0, lean)
    tangent, normal = (1.0 / length, 0.0, -lean / length), (lean / length, 0.0, 1.0 / length)
    return lambda x, y, z: tuple(x * t + y * b + z * n for t, b, n in zip(tangent, (0.0, 1.0, 0.0), normal))


SURFACE = (0.0, 0.0, 1.0)
OWN = (0.6, 0.0, 0.8)


@pytest.mark.parametrize("mask, third_colours, changed", [
    ((1.0, 1.0), ((0.07, 0.07, 0.07), (0.22, 0.22, 0.22), (0.3, 0.3, 0.3)), {}),
    ((0.0, 0.0), ((0.07, 0.07, 0.07), (0.22, 0.22, 0.22), (0.3, 0.3, 0.3)), {}),
    ((0.45, 0.55), ((0.1, 0.2, 0.3), (0.6, 0.7, 0.8), (0.9, 0.9, 1.0)), {}),
    ((0.5, 0.4), ((0.1, 0.2, 0.3), (0.6, 0.7, 0.8), (0.9, 0.9, 1.0)), dict(blend=0.3, opacity=0.8, previous=0.5, lift=0.1, strength=0.6, height=1.5)),
])
def test_a_rocks_surface_is_worked_out_as_its_shader_does(tmp_path, mask, third_colours, changed):
    _, paint = rock(tmp_path)
    layers = list(paint.rock.layers)
    layers[1] = layers[1]._replace(**changed)
    layers[2] = layers[2]._replace(colours=third_colours, rough=(0.1, 0.8), **changed)
    whole = paint.rock._replace(layers=tuple(layers), strength=0.9)
    texels = {(forge.MASK,): mask, (forge.CONTROL, 0): (0.7, 0.9, 0.6, 0.3), (forge.CONTROL, 1): (0.4, 0.8, 0.7, 0.8), (forge.CONTROL, 2): (0.9, 0.5, 0.45, 0.65),
              (forge.BUMPS, 0): (0.6, 0.45), (forge.BUMPS, 1): (0.4, 0.55), (forge.BUMPS, 2): (0.55, 0.7)}
    frames = [tilted(0.0), tilted(0.2), tilted(-0.1)]

    def read(leaf):
        if leaf[0] == "picture":
            return texels[leaf[1]][leaf[2]]
        if leaf[0] == "frame":
            return frames[leaf[1]](*leaf[2:])
        return SURFACE if leaf[0] == forge.SURFACE else OWN

    sums, surface = forge.rock_surface(whole)
    values = sums.worked(read)
    wanted = shader(whole, texels, frames, SURFACE, OWN)

    assert [values[i] for i in surface.colour] == pytest.approx(wanted.colour)
    assert [values[i] for i in surface.normal] == pytest.approx(wanted.normal)
    assert values[surface.rough] == pytest.approx(wanted.rough) and values[surface.shade] == pytest.approx(wanted.shade)


def test_the_third_layer_all_over_darkens_the_layers_under_it_rather_than_hiding_them(tmp_path):
    _, paint = rock(tmp_path)
    layers = list(paint.rock.layers)
    layers[2] = layers[2]._replace(colours=((0.2, 0.2, 0.2),) * 3)
    sums, surface = forge.rock_surface(paint.rock._replace(layers=tuple(layers)))

    def flat(leaf):
        if leaf[0] == "frame":
            return leaf[2:]
        if leaf[0] != "picture":
            return SURFACE
        return 0.5 if leaf[1][0] == forge.BUMPS else (1.0, 1.0, 0.5, 0.8)[leaf[2]] if leaf[1][0] == forge.CONTROL else 1.0

    values = sums.worked(flat)

    assert [values[i] for i in surface.colour] == pytest.approx([2 * 0.2 * 0.8] * 3), "a hard light of the third's colour over the second's"
    assert [values[i] for i in surface.normal] == pytest.approx(SURFACE), "flat pictures on a rock whose own normal is its surface's leave it"


def test_a_step_is_written_once_and_numbers_are_worked_out_at_once():
    sums = forge.Sums()
    a = sums.picture((forge.MASK,), 0)

    assert sums.add(a, 1.0) == sums.add(a, 1.0) and len(sums.steps) == 3
    assert (sums.mul(2.0, 3.0), sums.sat(1.5), sums.root(4.0)) == pytest.approx((6.0, 1.0, 2.0)) and len(sums.steps) == 3
    under, half = sums.below(a, 0.5), sums.div(sums.root(a), 4.0)
    assert (sums.worked(lambda leaf: 0.25)[under], sums.worked(lambda leaf: 0.75)[under]) == pytest.approx((1.0, 0.0))
    assert sums.worked(lambda leaf: 4.0)[half] == pytest.approx(0.5)


def test_a_vector_is_turned_the_way_one_normal_turns_onto_another():
    sums = forge.Sums()
    start, end = sums.parts(sums.step(forge.SURFACE)), sums.parts(sums.step(forge.MACRO))
    turned = sums.turned(start, end, start)
    values = sums.worked(lambda leaf: SURFACE if leaf[0] == forge.SURFACE else OWN)

    assert [values[i] for i in turned] == pytest.approx(OWN)


def test_a_rocks_pictures_are_whole_near_the_court_and_fill_a_view_further_out():
    assert forge.rock_side(100.0, 0.0) == forge.rock_side(100.0, 60.0) == 1024
    assert forge.rock_side(100.0, 200.0) == 512, "a small rock far off: the smallest a rock's pictures are"
    assert forge.rock_side(1.0e6, 2000.0) == 512 and forge.rock_side(1.0e6, 800.0) == 1024, "a mountain: what fills a view at its distance"
    assert forge.rock_side(0.0, 500.0) == 1024, "a surface that was not measured is not made small"


def test_a_layers_picture_is_read_no_finer_than_the_bake_has_texels_for_one_repeat():
    assert forge.rock_picture_side(2048, 4096, 3.0) == 1024
    assert forge.rock_picture_side(2048, 4096, 20.0) == 128
    assert forge.rock_picture_side(2048, 512, 1.0) == 512, "never larger than the picture is"
    assert forge.rock_picture_side(2048, 4096, 0.0) == 2048 and forge.rock_picture_side(1, 4096, 8.0) == 1


class Rocks(Paints):
    """Paints with what court.py gives for rocks: the meshes that have both sets of coordinates, and the bakes asked for."""

    def __init__(self, ready=("large", "small"), **kwargs):
        super().__init__(**kwargs)
        self.ready, self.rocks, self.placed = ready, [], []

    def rock_ready(self, mesh):
        return mesh.name in self.ready

    def rock_coordinates(self, instance):
        self.placed.append(instance)

    def bake_rock(self, mesh, slot, rock, side):
        self.rocks.append((mesh.name, slot, rock, side))
        return f"rock pictures {len(self.rocks)}"


def dressed(tmp_path, blender, meshes):
    tmp_path.mkdir(exist_ok=True)
    data = probe(data_with(tmp_path), "80", forge.ROCK_SHADER, fields(), pictures())
    materials = forge.Materials(data, None, None, blender)
    paint = materials.paint_of("80", 0, 0)
    instances = []
    for mesh, distance in meshes:
        instance = Thing(f"placed {len(instances)}", distance=distance)
        materials.dress(instance, mesh, [paint] * len(mesh.material_slots), (1.0, 1.0, 1.0))
        instances.append(instance)
    return materials, paint, instances


def test_a_rocks_sizes_share_one_set_of_pictures_baked_on_the_one_that_shows_most(tmp_path):
    blender = Rocks(means={"22_0.png": (0.5, 1.0, 0.3, 0.25)}, surface={"large": [900.0], "small": [9.0]})
    large, small = Thing("large", materials=["80"]), Thing("small", materials=["80"])

    materials, paint, instances = dressed(tmp_path, blender, [(small, 20.0), (large, 300.0), (large, 500.0)])

    assert blender.painted == [] and blender.tiled == [], "nothing is repeated: the rock waits for its pictures"
    assert forge.rock_plan(materials.stones.values()) == (3, 3 * 1024 * 1024)
    assert materials.bake() == 0, "a rock is not one of the baked skins"
    assert blender.rocks == [("large", 0, paint.rock, 1024)], "as large as the nearest of them needs"
    assert blender.placed == instances
    worn = {material.name for _, _, material in blender.painted}
    assert len(blender.painted) == 3 and len(worn) == 1 and worn.pop().endswith("-tr0")
    assert blender.painted[0][2].pictures == "rock pictures 1"
    assert materials.notes()[0] == "Rock baked whole: large in 1024 px, 3 objects"


def test_a_rock_far_off_has_smaller_pictures(tmp_path):
    blender = Rocks(means={"22_0.png": (0.5, 1.0, 0.3, 0.25)}, surface={"large": [900.0]})

    materials, _, _ = dressed(tmp_path, blender, [(Thing("large", materials=["80"]), 300.0)])
    materials.bake()

    assert blender.rocks[0][3] == 512 and forge.rock_plan(materials.stones.values()) == (3, 3 * 512 * 512)


def test_a_rock_whose_mesh_lacks_the_coordinates_or_a_blender_without_rocks_repeats_its_layer(tmp_path):
    bare = Rocks(ready=(), means={"22_0.png": (0.5, 1.0, 0.3, 0.25)})
    materials, _, _ = dressed(tmp_path / "a", bare, [(Thing("large", materials=["80"]), 0.0)])
    plain = Paints({"22_0.png": (0.5, 1.0, 0.3, 0.25)})
    others, _, _ = dressed(tmp_path / "b", plain, [(Thing("large", materials=["80"]), 0.0)])

    assert not materials.stones and len(bare.tiled) == 1 and bare.painted[0][2].tiles is not None
    assert not others.stones and len(plain.tiled) == 1


def test_a_mesh_that_shows_something_besides_rock_is_not_baked_whole(tmp_path):
    blender = Rocks(ready=("mixed",), means={"22_0.png": (0.5, 1.0, 0.3, 0.25)})
    data = probe(data_with(tmp_path), "80", forge.ROCK_SHADER, fields(), pictures())
    materials = forge.Materials(data, None, None, blender)
    mesh = Thing("mixed", materials=["80", "9"])

    materials.dress(Thing("placed"), mesh, [materials.paint_of("80", 0, 0), forge.Paint(forge.NEUTRAL, "flat")], (1.0, 1.0, 1.0))

    assert not materials.stones and len(blender.painted) == 2
