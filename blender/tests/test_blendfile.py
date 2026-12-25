import math
from types import SimpleNamespace

import numpy
import pytest

import blendfile



def picture(name="p", users=1, packed=None, source="FILE", fails=False, size=(64, 64)):
    made = SimpleNamespace(name=name, users=users, packed_file=packed, source=source, size=size, scaled=None, freed=False)
    made.scale = lambda *size: setattr(made, "scaled", size)
    made.buffers_free = lambda: setattr(made, "freed", True)

    def pack():
        if fails:
            raise RuntimeError("no such file")
        made.packed_file = b"png"
    made.pack = pack
    return made


def test_only_the_map_stays_in_the_file():
    cube, wall, master = (SimpleNamespace(name=name) for name in ("Cube", "wall", "master"))
    used, unused = picture("used"), picture("unused", users=0)
    gone = []
    data = SimpleNamespace(objects=[cube, wall, master], images=[used, unused], batch_remove=gone.extend)
    blendfile.keep_only(data, SimpleNamespace(all_objects=[wall]))
    assert gone == [cube, master, unused]


def test_every_picture_goes_into_the_file_no_larger_than_it_may_be(capsys):
    baked, there, unused, missing = picture("baked", source="GENERATED"), picture(packed=b"x"), picture(users=0), picture("missing", fails=True)
    large, small = picture(size=(4096, 2048)), picture(size=(512, 512))
    assert blendfile.pack([baked, there, unused, missing, large, small], 1024) == 1
    assert (baked.packed_file, there.packed_file, unused.packed_file) == (b"png", b"x", None)
    assert (large.scaled, small.scaled, large.freed) == ((1024, 512), None, True)
    assert "ISR_BLEND_NOT_PACKED missing" in capsys.readouterr().out


def test_a_suns_light_goes_away_from_it_in_blenders_axes():
    assert blendfile.shines((0, 1, 0)) == (0, 0, -1), "a sun overhead shines down"
    assert blendfile.shines((1, 0, 0)) == (-1, 0, 0)
    assert blendfile.shines((0, 0, 1)) == (0, 1, 0), "the GLB's z is Blender's -y"


class Things(list):
    """A list of a node's sockets, by name too."""

    def __getitem__(self, key):
        return next(t for t in self if t.name == key) if isinstance(key, str) else list.__getitem__(self, key)


def blender():
    """As much of bpy as the lamp, the sky and the view need."""
    linked = []

    def node(kind):
        names = ("Color", "Strength", "Is Camera Ray", "Value", "Result", "To Min", "To Max")
        return SimpleNamespace(kind=kind, type=kind, inputs=Things(SimpleNamespace(name=n, default_value=0.0) for n in names),
                               outputs=Things(SimpleNamespace(name=n) for n in names))

    class Nodes(list):
        def new(self, kind):
            self.append(node(kind))
            return self[-1]

    tree = SimpleNamespace(nodes=Nodes([node("BACKGROUND")]), links=SimpleNamespace(new=lambda a, b: linked.append((a.name, b.name))))
    image = SimpleNamespace(colorspace_settings=SimpleNamespace(name=""), pixels=SimpleNamespace(foreach_set=lambda values: setattr(image, "values", values)), update=lambda: None)
    data = SimpleNamespace(lights=SimpleNamespace(new=lambda name, kind: SimpleNamespace(name=name, energy=0, color=(1, 1, 1), angle=0)),
                           objects=SimpleNamespace(new=lambda name, lamp: SimpleNamespace(name=name, data=lamp)),
                           images=SimpleNamespace(new=lambda *a, **k: image), worlds=SimpleNamespace(new=lambda name: SimpleNamespace(name=name, node_tree=tree)))
    placed = []
    scene = SimpleNamespace(collection=SimpleNamespace(objects=SimpleNamespace(link=placed.append)), world=None)
    return SimpleNamespace(data=data), scene, placed, tree, image, linked


def test_the_lamp_gives_the_games_light():
    bpy, scene, placed, *_ = blender()
    turned = []
    vector = lambda way: SimpleNamespace(to_track_quat=lambda *axes: turned.append((way, axes)) or "turned")
    blendfile.light(bpy, scene, (0, 1, 0), vector, (4.0, 2.0, 1.0))
    lamp = placed[0].data
    assert lamp.energy == pytest.approx(4 * math.pi * blendfile.SUN_REACH) and lamp.color == pytest.approx([1, 0.5, 0.25])
    assert turned == [((0, 0, -1), ("-Z", "Y"))]


def test_a_map_whose_sun_is_not_known_has_one_from_above():
    bpy, scene, placed, *_ = blender()
    blendfile.light(bpy, scene, None, None)
    assert placed[0].data.energy == blendfile.SUN_STRENGTH and not hasattr(placed[0], "rotation_quaternion")


def test_the_sky_is_seen_as_it_is_and_mirrored_less():
    bpy, scene, _, tree, image, linked = blender()
    blendfile.sky(bpy, scene, numpy.full((2, 4, 3), 1000.0, numpy.float32), 0.055)
    assert max(image.values) == blendfile.BRIGHTEST and len(image.values) == 2 * 4 * 4
    share = next(node for node in tree.nodes if getattr(node, "operation", None) == "MULTIPLY_ADD")
    part = [0.055 * reach for reach in blendfile.MIRROR_REACH]
    assert share.inputs[2].default_value == pytest.approx(part)
    assert [a + b for a, b in zip(share.inputs[1].default_value, part)] == pytest.approx([1, 1, 1]), "to the eye it is whole"
    assert "Is Camera Ray" in [start for start, _ in linked] and scene.world.node_tree is tree


def test_the_view_has_the_games_grade_as_its_curves():
    class Points(list):
        def new(self, x, y):
            self.append(SimpleNamespace(location=(x, y), handle_type=""))
    curves = [SimpleNamespace(points=Points()) for _ in range(4)]
    mapping = SimpleNamespace(curves=curves, use_clip=True, update=lambda: None)
    scene = SimpleNamespace(view_settings=SimpleNamespace(curve_mapping=mapping), display_settings=SimpleNamespace())
    blendfile.view(scene, lambda light: numpy.stack([numpy.array(light) * k for k in (1, 2, 3)], axis=1))
    assert [p.location for p in curves[1].points] == [(at, 2 * at) for at in blendfile.CURVE]
    assert curves[3].points == [] and scene.view_settings.view_transform == "Standard"


def test_the_skys_light_is_a_lamp_for_each_way_a_surface_faces():
    bpy, scene, placed, *_ = blender()
    turned = []
    vector = lambda way: SimpleNamespace(to_track_quat=lambda *axes: turned.append(way))
    blendfile.sky_lamps(bpy, scene, [((0, 1, 0), (16.0, 8.0, 0.0)), ((1, 0, 0), (0.0, 0.0, 0.0))], vector)
    up, side = (obj.data for obj in placed)
    assert up.energy == pytest.approx(16 * math.pi * blendfile.SKY_REACH) and up.color == pytest.approx([1, 0.5, 0])
    assert side.energy == pytest.approx(0) and (up.use_shadow, up.specular_factor, side.use_shadow) == (True, 0.0, False)
    assert turned == [(0, 0, -1), (-1, 0, 0)]


class Graph:
    """A node tree as the haze needs one: nodes with sockets by name and number, and links that know both ends."""

    def __init__(self):
        self.nodes, self.links, self.sockets = SimpleNamespace(new=self.node), self, []
        self.made, self.joined = [], []
        self.interface = SimpleNamespace(new_socket=lambda name, in_out, socket_type: self.sockets.append((name, in_out)))

    def node(self, kind):
        names = ("Color", "Glow", "Strength", "Scale", "View Distance", "Is Camera Ray", "Base Color", "Emission Color", "Emission Strength")
        socket = lambda name, owner: SimpleNamespace(name=name, default_value=0.0, links=[], node=owner)
        node = SimpleNamespace(kind=kind)
        node.inputs, node.outputs = (Things(socket(name, node) for name in names) for _ in range(2))
        elements = Things(SimpleNamespace(position=p, color=None) for p in (0.0, 1.0))

        def new(position):
            elements.append(SimpleNamespace(position=position, color=None))
            return elements[-1]
        elements.new = new
        node.color_ramp = SimpleNamespace(elements=elements)
        self.made.append(node)
        return node

    def new(self, start, end):
        link = SimpleNamespace(from_socket=start, to_socket=end)
        end.links.append(link)
        self.joined.append(link)

    def remove(self, link):
        link.to_socket.links.remove(link)
        self.joined.remove(link)


def in_haze(light, left):
    trees = []
    bpy = SimpleNamespace(data=SimpleNamespace(node_groups=SimpleNamespace(new=lambda name, kind: trees.append(Graph()) or trees[-1])))
    tree = Graph()
    shader, picture = tree.node("principled"), tree.node("picture")
    shader.inputs["Emission Strength"].default_value = 4.0
    tree.new(picture.outputs["Color"], shader.inputs["Base Color"])
    count = blendfile.in_the_haze(bpy, [(tree, shader)], None if light is None else (light, left))
    return count, trees, tree, shader, picture


def test_a_surface_goes_through_the_haze():
    n = len(blendfile.HAZE_AT)
    light, left = numpy.linspace(0, 8, n)[:, None] * (0.25, 0.5, 1.0), numpy.linspace(0.6, 0.12, n)[:, None] * (1, 1, 1)
    count, (group,), tree, shader, picture = in_haze(light, left)
    node = tree.made[-1]
    assert count == 1 and node.node_tree is group
    assert node.inputs["Color"].links[0].from_socket is picture.outputs["Color"] and node.inputs["Strength"].default_value == pytest.approx(4)
    assert [link.from_socket for link in shader.inputs["Base Color"].links] == [node.outputs["Color"]]
    assert shader.inputs["Emission Color"].links[0].from_socket is node.outputs["Glow"] and shader.inputs["Emission Strength"].default_value == pytest.approx(1)
    lit, dimmed = (made.color_ramp.elements for made in group.made if made.kind == "ShaderNodeValToRGB")
    assert len(lit) == len(dimmed) == n and lit[-1].color == pytest.approx((0.25, 0.5, 1.0, 1.0))
    # What is close is as it was: the lamps have the near haze in them
    assert dimmed[0].color == (1.0, 1.0, 1.0, 1.0) and dimmed[-1].color[0] == pytest.approx(0.2)
    assert (lit[0].position, lit[-1].position) == (pytest.approx(0, abs=0.01), 1.0)


def test_a_map_without_haze_keeps_its_materials():
    none = numpy.zeros((len(blendfile.HAZE_AT), 3))
    for light in (None, none):
        count, trees, _, shader, _ = in_haze(light, none)
        assert (count, trees, shader.inputs["Emission Strength"].default_value) == (0, [], 4.0)


WATER = (("fog_cloudiness", (0.4,)), ("surface_porosity", (0.5,)), ("surface_energy_loss", (0.25,)), ("fog_opacity", (0.4,)),
         ("fog_opacity_blend", (2.0,)), ("normalIntensityFar", (0.25,)), ("caustics_opacity", (0.5,)), ("caustics_color", (0.0, 0.0, 1.0)), ("fog_color_btm", (0.0, 1.0, 2.0)))


def test_water_shows_what_is_under_it():
    assert blendfile.under_water(WATER) == pytest.approx((0.225 * 0.6, 0.225 * 0.8, 0.225 * 1.5))
    socket = lambda name="": SimpleNamespace(name=name, links=[], default_value=None)
    made, joined = [], []

    def new(kind):
        made.append(SimpleNamespace(kind=kind, type=kind, inputs=Things((socket("Color"), socket("Shader"))), outputs=[socket()]))
        return made[-1]
    own, out = socket("own"), SimpleNamespace(type="OUTPUT_MATERIAL", inputs=Things([socket("Surface")]))
    out.inputs["Surface"].links.append(SimpleNamespace(from_socket=own))
    waves = SimpleNamespace(type="NORMAL_MAP", inputs=Things([socket("Strength")]))
    waves.inputs[0].default_value = 0.8
    deep = SimpleNamespace(type="BSDF_PRINCIPLED", inputs=Things([socket("Base Color")]))
    deep.inputs[0].default_value = (0.0, 0.1, 0.9, 1.0)
    nodes = Things([out, waves, deep])
    nodes.new = new
    material = SimpleNamespace(node_tree=SimpleNamespace(nodes=nodes, links=SimpleNamespace(new=lambda a, b: joined.append((a, b)))))
    blendfile.see_into(material, WATER)
    assert deep.inputs[0].default_value == pytest.approx((0, 0.1 * blendfile.WATER_REACH[1], 1, 1))
    through, both = made
    assert through.inputs["Color"].default_value[2] == pytest.approx(0.225 * 1.5)
    assert joined == [(own, both.inputs[0]), (through.outputs[0], both.inputs[1]), (both.outputs[0], out.inputs["Surface"])]
    assert material.surface_render_method == "DITHERED" and waves.inputs[0].default_value == pytest.approx(0.2)


def test_a_glow_is_given_back_once_however_many_materials_share_the_group():
    copies = []

    def group():
        tree = Graph()
        shader = tree.node("principled")
        shader.type, shader.inputs["Emission Strength"].default_value = "BSDF_PRINCIPLED", 0.5
        shader.inputs["Emission Color"].default_value = (0.1, 0.5, 0.2, 1.0)
        nodes = Things([shader])
        nodes.new = tree.node
        tree.nodes, tree.name = nodes, "Ekur's"
        tree.copy = lambda: copies.append(group()) or copies[-1]
        return tree
    shared, made = group(), {}
    materials = [SimpleNamespace(nodes=[SimpleNamespace(type="GROUP", node_tree=shared)]) for _ in range(3)]
    for tree, strength in zip(materials, (50, 50, 12)):
        blendfile.glow_in_full(tree, strength, made)
    first, second, third = (tree.nodes[0].node_tree for tree in materials)
    assert first is second and first is not third and len(copies) == 2 and shared.joined == []
    for tree, strength in ((first, 50), (third, 12)):
        times, floor, most, held = (node for node in tree.made if node.kind == "ShaderNodeMath")
        assert [times.inputs[k].default_value for k in (0, 1)] == pytest.approx([0.5, strength])
        # Its strongest colour, 0.5, is no brighter than that
        assert (floor.operation, floor.inputs[0].default_value, most.inputs[0].default_value) == ("MAXIMUM", 0.5, blendfile.MOST_GLOW)
        assert held.operation == "MINIMUM" and [s.links[0].from_socket.node for s in held.inputs[:2]] == [times, most]
        assert tree.nodes[0].inputs["Emission Strength"].links[0].from_socket is held.outputs[0]


def test_the_grime_is_read_through_its_own_layer():
    def group(name, nodes):
        tree = SimpleNamespace(name=name, nodes=nodes)
        tree.copy = lambda: group(f"{name}.001", [SimpleNamespace(**vars(node)) for node in nodes])
        return tree
    scaling = group("scaling", [SimpleNamespace(type="UVMAP", uv_map="UV0")])
    swatch = group("swatch", [SimpleNamespace(type="GROUP", node_tree=scaling), SimpleNamespace(type="TEX_IMAGE")])

    def material():
        zone, grime = (SimpleNamespace(type="GROUP", node_tree=swatch, inputs={}) for _ in range(2))
        shader = SimpleNamespace(type="GROUP", node_tree=group("shader", []), inputs={"Grime Norm Out": SimpleNamespace(links=[SimpleNamespace(from_node=grime)])})
        return SimpleNamespace(node_tree=SimpleNamespace(nodes=[zone, grime, shader])), zone, grime
    (one, zone, grime), (two, _, other) = material(), material()
    plain = SimpleNamespace(node_tree=SimpleNamespace(nodes=[SimpleNamespace(type="BSDF_PRINCIPLED")]))
    assert blendfile.grime_by_its_own([one, two, plain], "own") == 2
    assert grime.node_tree.nodes[0].node_tree.nodes[0].uv_map == "own" and other.node_tree is grime.node_tree
    assert zone.node_tree.nodes[0].node_tree.nodes[0].uv_map == "UV0", "a zone's swatch repeats as before"


def test_a_piece_without_the_layer_gets_its_plain_one():
    class Layers(dict):
        def new(self, name, do_init):
            self[name] = layer([])
            return self[name]

    def layer(values):
        made = SimpleNamespace(values=values)
        made.data = SimpleNamespace(foreach_get=lambda _, into: into.__setitem__(slice(None), made.values), foreach_set=lambda _, given: setattr(made, "values", list(given)))
        return made
    plain, scaled, bare = (SimpleNamespace(loops=[0], uv_layers=Layers(given)) for given in ({"UV1": layer([1, 2])}, {"UV1": layer([1, 2]), "own": layer([3, 4])}, {}))
    blendfile.with_layer([plain, scaled, bare], "own", "UV1")
    assert (plain.uv_layers["own"].values, scaled.uv_layers["own"].values, dict(bare.uv_layers)) == ([1, 2], [3, 4], {})


def test_what_is_engraved_is_lit_deeper_once():
    line = SimpleNamespace(type="NORMAL_MAP", inputs={"Strength": SimpleNamespace(default_value=1.0)})
    shared = SimpleNamespace(name="shader", nodes=[line, SimpleNamespace(type="TEX_IMAGE")])
    tree = SimpleNamespace(nodes=[SimpleNamespace(type="GROUP", node_tree=shared, inputs={"Grime Norm Out": None}), SimpleNamespace(type="GROUP", node_tree=shared, inputs={})])
    assert blendfile.deepen([tree, tree]) == 1
    assert line.inputs["Strength"].default_value == pytest.approx(blendfile.DEPTH)


def test_the_files_views_reach_from_the_courts_lines_to_the_mountains():
    view, other = SimpleNamespace(type="VIEW_3D"), SimpleNamespace(type="OUTLINER")
    blendfile.look_from_afar([SimpleNamespace(areas=[SimpleNamespace(spaces=[view, other])])])
    assert (view.clip_start, view.clip_end) == (blendfile.NEAREST, blendfile.FARTHEST) and not hasattr(other, "clip_start")
