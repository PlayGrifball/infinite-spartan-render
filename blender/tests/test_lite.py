from types import SimpleNamespace

import pytest

import lite
import rig


def test_a_model_light_already_keeps_every_triangle():
    assert lite.keep_ratios([100, 200], total=300) == [1.0, 1.0]
    assert lite.keep_ratios([], total=300) == []


def test_every_part_keeps_the_same_share_and_together_they_keep_the_budget():
    counts = [40000, 10000, 50000]
    ratios = lite.keep_ratios(counts, total=20000, floor=100)

    assert ratios == pytest.approx([0.2, 0.2, 0.2], abs=1e-6)
    assert sum(c * r for c, r in zip(counts, ratios)) == pytest.approx(20000, abs=1)


def test_a_small_part_keeps_its_floor_and_the_others_give_way():
    counts = [50000, 400, 90, 0]
    ratios = lite.keep_ratios(counts, total=10000, floor=150)
    kept = [c * r for c, r in zip(counts, ratios)]

    assert kept[1] == pytest.approx(150) and kept[2] == pytest.approx(90) and ratios[3] == 1.0
    assert sum(kept) == pytest.approx(10000, abs=1)
    assert all(0 < r <= 1 for r in ratios)


def test_tiles_that_fit_the_atlas_are_the_largest_or_the_parts_own_texture():
    assert lite.tile_sizes([1.0, 0.2, 0.1], [512, 512, 128], atlas=1024, largest=256) == [256, 256, 128]


def test_tiles_that_do_not_fit_halve_the_finest_texture_first():
    # Five 256 tiles overflow a 512 atlas: the smallest parts, whose textures are the finest for their size, give way
    sizes = lite.tile_sizes([1.0, 0.9, 0.5, 0.2, 0.1], [512] * 5, atlas=512, largest=256, smallest=32)

    assert sum(s * s for s in sizes) <= 512 * 512
    assert sizes == sorted(sizes, reverse=True) and sizes[0] == 256 and sizes[-1] < 256


def test_tiles_stop_at_the_smallest_even_when_the_atlas_overflows():
    assert lite.tile_sizes([1.0] * 5, [64] * 5, atlas=64, largest=64, smallest=32) == [32] * 5


def _overlap(a, b):
    (ax, ay, asize), (bx, by, bsize) = a, b
    return ax < bx + bsize and bx < ax + asize and ay < by + bsize and by < ay + asize


def test_tiles_are_packed_inside_the_atlas_without_overlap_or_gap():
    sizes = [64, 256, 128, 128, 64, 256, 256, 128, 64, 64]
    side, places = lite.pack_tiles(sizes)
    squares = [(x, y, s) for (x, y), s in zip(places, sizes)]

    assert side == 512
    assert all(0 <= x and 0 <= y and x + s <= side and y + s <= side for x, y, s in squares)
    assert not any(_overlap(a, b) for i, a in enumerate(squares) for b in squares[i + 1:])
    # No gap: four 256 squares fill it exactly
    assert sorted(lite.pack_tiles([256] * 4)[1]) == [(0, 0), (0, 256), (256, 0), (256, 256)]


def test_the_atlas_grows_to_hold_its_tiles_and_one_tile_is_its_own_atlas():
    assert lite.pack_tiles([256] * 5)[0] == 1024
    assert lite.pack_tiles([128]) == (128, [(0, 0)])
    assert lite.pack_tiles([]) == (1, [])


def test_uvs_move_into_the_parts_square_of_the_atlas():
    assert lite.tile_uvs([0.0, 0.0, 1.0, 1.0, 0.5, 0.25], (256, 512), 256, 1024) == [0.25, 0.5, 0.5, 0.75, 0.375, 0.5625]


def test_triangles_count_each_faces_fan():
    faces = [SimpleNamespace(vertices=[0, 1, 2]), SimpleNamespace(vertices=[0, 1, 2, 3]), SimpleNamespace(vertices=[0, 1, 2, 3, 4])]
    assert lite.triangles(faces) == 6


class Tracks(list):
    def remove(self, track):
        list.remove(self, track)


def test_only_the_stance_clip_is_left_on_every_object():
    def animated(*names):
        return SimpleNamespace(animation_data=SimpleNamespace(nla_tracks=Tracks(SimpleNamespace(name=n) for n in names)))

    armature, gun, still = animated("neutral", "stance", "Floss"), animated("stance", "Wave"), SimpleNamespace(animation_data=None)
    lite.only_clip([armature, gun, still])

    assert [t.name for t in armature.animation_data.nla_tracks] == ["stance"]
    assert [t.name for t in gun.animation_data.nla_tracks] == ["stance"]


def _texture(image):
    return SimpleNamespace(bl_idname="ShaderNodeTexImage", image=image, inputs=[])


def _through(kind, node):
    return SimpleNamespace(bl_idname=kind, inputs=[SimpleNamespace(links=[]), SimpleNamespace(links=[SimpleNamespace(from_node=node)])])


def _socket(node=None):
    return SimpleNamespace(links=[SimpleNamespace(from_node=node)] if node else [])


def _material(inputs):
    shader = SimpleNamespace(bl_idname="ShaderNodeBsdfPrincipled", inputs=inputs)
    return SimpleNamespace(node_tree=SimpleNamespace(nodes=[SimpleNamespace(bl_idname="ShaderNodeOutputMaterial"), shader]))


def test_a_baked_materials_textures_are_found_through_the_nodes_between():
    inputs = {"Base Color": _socket(_texture("c")), "Roughness": _socket(_through("ShaderNodeSeparateColor", _texture("r"))),
              "Metallic": _socket(_through("ShaderNodeSeparateColor", _texture("m"))), "Normal": _socket(_through("ShaderNodeNormalMap", _texture("n"))),
              "Emission Color": _socket()}

    assert lite.baked_images(_material(inputs)) == {"color": "c", "rough": "r", "metal": "m", "normal": "n"}
    inputs["Emission Color"] = _socket(_texture("e"))
    assert lite.baked_images(_material(inputs))["emit"] == "e"


def test_a_material_that_was_not_baked_has_no_textures():
    blade = {"Base Color": _socket(), "Roughness": _socket(), "Metallic": _socket(), "Normal": _socket(), "Emission Color": _socket()}

    assert lite.baked_images(_material(blade)) is None
    assert lite.baked_images(None) is None
    assert lite.baked_images(SimpleNamespace(node_tree=SimpleNamespace(nodes=[]))) is None
    # A link that ends in no image texture
    blade["Base Color"] = _socket(SimpleNamespace(bl_idname="ShaderNodeRGB", inputs=[]))
    assert lite.baked_images(_material(blade)) is None


def test_a_texture_shrinks_to_its_tile_by_the_mean_of_each_block():
    np = pytest.importorskip("numpy")
    # 4x4, each 2x2 block one value in red, alpha 1
    pixels = []
    for row in range(4):
        for column in range(4):
            pixels += [float((row // 2) * 2 + column // 2), 0.0, 0.0, 1.0]
    pixels[0] = 4.0  # one pixel of the first block differs: the block is their mean

    tile = lite.shrink(np, pixels, 2)

    assert tile.shape == (2, 2, 4)
    assert tile[..., 0].tolist() == [[1.0, 1.0], [2.0, 3.0]]
    assert lite.shrink(np, pixels, 4).shape == (4, 4, 4) and lite.shrink(np, pixels, 8).shape == (4, 4, 4)


def test_roughness_and_metal_share_one_texture_and_a_tile_lands_at_its_place():
    np = pytest.importorskip("numpy")
    rough = np.full((2, 2, 4), 0.25, dtype=np.float32)
    metal = np.full((2, 2, 4), 0.75, dtype=np.float32)
    packed = lite.orm(np, rough, metal)
    atlas = np.zeros((4, 4, 4), dtype=np.float32)

    lite.paste(atlas, packed, (2, 0))

    assert packed[0, 0].tolist() == [1.0, 0.25, 0.75, 1.0]
    assert atlas[0, 2].tolist() == [1.0, 0.25, 0.75, 1.0] and atlas[1, 3, 1] == 0.25
    assert atlas[0, 0].tolist() == [0.0] * 4 and atlas[2, 2].tolist() == [0.0] * 4


def test_the_light_model_keys_every_second_frame():
    assert lite.EXPORT == {"export_frame_step": 2}


def test_a_models_run_may_be_asked_for_its_light_model():
    assert rig.parse_more_pictures(["lite=/c/x.partial.glb", "full=/c/y.glb"]) == {"lite": "/c/x.partial.glb"}
