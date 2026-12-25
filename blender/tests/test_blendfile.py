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
    share = next(node for node in tree.nodes if node.kind == "ShaderNodeMapRange")
    assert (share.inputs["To Min"].default_value, share.inputs["To Max"].default_value) == (0.055, 1.0)
    assert ("Is Camera Ray", "Value") in linked and scene.world.node_tree is tree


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
    assert side.energy == pytest.approx(0) and (up.use_shadow, up.specular_factor) == (False, 0.0)
    assert turned == [(0, 0, -1), (-1, 0, 0)]
