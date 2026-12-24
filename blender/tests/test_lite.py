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

    assert kept[1] == pytest.approx(150) and kept[2] == pytest.approx(90) and ratios[3] == pytest.approx(1.0)
    assert sum(kept) == pytest.approx(10000, abs=1)
    assert all(0 < r <= 1 for r in ratios)


def test_tiles_that_fit_the_atlas_are_the_largest_or_the_parts_own_texture():
    assert lite.tile_sizes([1.0, 0.2, 0.1], [512, 512, 128], atlas=1024, largest=256) == [256, 256, 128]


def test_each_part_can_have_its_own_largest_tile():
    assert lite.tile_sizes([1.0, 0.2, 0.1], [2048, 2048, 128], atlas=4096, largest=[1024, 512, 512]) == [1024, 512, 128]


def test_a_largest_list_that_does_not_match_the_parts_is_an_error():
    with pytest.raises(ValueError):
        lite.tile_sizes([1.0, 0.2], [512, 512], atlas=1024, largest=[256])


def test_parts_kept_first_halve_only_once_every_other_part_is_at_the_smallest():
    # Three 1024 parts kept first (the finest for their size) and five 512 ones overflow a 2048 atlas: 512s give way
    # until they fit, and no 1024 halves
    sizes = lite.tile_sizes([0.1] * 3 + [1.0] * 5, [2048] * 8, atlas=2048, largest=[1024] * 3 + [512] * 5, smallest=32, kept_first=[True] * 3 + [False] * 5)

    assert sizes[:3] == [1024] * 3 and any(s < 512 for s in sizes[3:])
    assert sum(s * s for s in sizes) <= 2048 * 2048
    # Five 1024 parts kept first can not all fit: once the rest is at the smallest, they halve too
    sizes = lite.tile_sizes([0.1] * 5 + [1.0], [2048] * 6, atlas=2048, largest=[1024] * 5 + [512], smallest=32, kept_first=[True] * 5 + [False])

    assert sizes[5] == 32 and sum(s * s for s in sizes) <= 2048 * 2048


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


def test_a_vertex_whose_corners_differ_in_uv_is_on_an_island_border():
    # Two triangles sharing vertices 1 and 2: vertex 1 has the same UV in both, vertex 2 another in the second
    corners = [0, 1, 2, 2, 1, 3]
    uvs = [0.0, 0.0, 1.0, 0.0, 0.0, 1.0, 0.5, 0.5, 1.0, 0.0, 1.0, 1.0]

    assert lite.border_vertices(corners, uvs) == {2}
    assert lite.border_vertices([0, 0], [0.1, 0.2, 0.1000001, 0.2]) == set(), "the same UV but for rounding"
    assert lite.border_vertices([], []) == set()


def test_a_part_over_its_budget_after_the_first_pass_is_decimated_again_to_it():
    assert lite.second_ratio(1000, 3000) == pytest.approx(1 / 3)
    assert lite.second_ratio(1000, 1100) == pytest.approx(1.0), "close enough: its island borders stay as they are"
    assert lite.second_ratio(1000, 800) == pytest.approx(1.0)


def test_triangles_count_each_faces_fan():
    faces = [SimpleNamespace(vertices=[0, 1, 2]), SimpleNamespace(vertices=[0, 1, 2, 3]), SimpleNamespace(vertices=[0, 1, 2, 3, 4])]
    assert lite.triangles(faces) == 6


class Tracks(list):
    def remove(self, track):
        list.remove(self, track)


def test_only_the_neutral_clip_is_left_on_every_object():
    def animated(*names):
        return SimpleNamespace(animation_data=SimpleNamespace(nla_tracks=Tracks(SimpleNamespace(name=n) for n in names)))

    armature, gun, still = animated("neutral", "stance", "Floss"), animated("stance", "Wave"), SimpleNamespace(animation_data=None)
    lite.only_clip([armature, gun, still])

    # The theater shows the neutral pose only until the game's Grifball clips move the Spartan
    assert [t.name for t in armature.animation_data.nla_tracks] == ["neutral"]
    assert [t.name for t in gun.animation_data.nla_tracks] == []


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

    image = np.asarray(pixels, dtype=np.float32).reshape(4, 4, 4)

    tile = lite.shrink(np, image, 2)

    assert tile.shape == (2, 2, 4)
    assert tile[..., 0].tolist() == [[1.0, 1.0], [2.0, 3.0]]
    assert lite.shrink(np, image, 4) is image and lite.shrink(np, image, 8) is image


def test_pixels_the_bake_left_empty_take_the_mean_of_the_nearest_drawn_ones():
    np = pytest.importorskip("numpy")
    image = np.zeros((4, 4, 4), dtype=np.float32)
    drawn = np.zeros((4, 4), dtype=bool)
    # The lower left 2x2 block has two drawn pixels, the upper right corner one; the rest is empty
    image[0, 0], image[1, 1], image[3, 3] = (0.2, 0, 0, 1), (0.4, 0, 0, 1), (1.0, 0, 0, 1)
    drawn[0, 0] = drawn[1, 1] = drawn[3, 3] = True

    filled = lite.fill_empty(np, image, drawn)

    assert filled[0, 0, 0] == pytest.approx(0.2) and filled[1, 1, 0] == pytest.approx(0.4) and filled[3, 3, 0] == pytest.approx(1.0), "drawn pixels stay"
    assert filled[0, 1, 0] == pytest.approx(0.3) and filled[1, 0, 0] == pytest.approx(0.3), "the mean of its own 2x2 block"
    assert filled[2, 2, 0] == pytest.approx(1.0) and filled[3, 2, 0] == pytest.approx(1.0)
    assert filled[0, 3, 0] == pytest.approx((0.2 + 0.4 + 1.0) / 3), "no drawn pixel in its block: the whole texture's mean"


def test_a_texture_with_nothing_drawn_or_no_power_of_two_side_is_left_as_it_is():
    np = pytest.importorskip("numpy")
    image = np.ones((4, 4, 4), dtype=np.float32)
    odd = np.ones((3, 3, 4), dtype=np.float32)

    assert lite.fill_empty(np, image, np.zeros((4, 4), dtype=bool)) is image
    assert lite.fill_empty(np, odd, np.ones((3, 3), dtype=bool)) is odd


def test_a_parts_tiles_are_filled_where_the_bake_drew_nothing_then_shrunk():
    np = pytest.importorskip("numpy")

    def texture(value):
        image = np.zeros((4, 4, 4), dtype=np.float32)
        image[:2, :2] = (value, value, value, 1.0)  # drawn in the lower left block only
        return image

    textures = {"color": texture(0.5), "rough": texture(0.25), "metal": texture(0.75), "normal": texture(0.5), "emit": texture(1.0)}

    tiles = lite.part_tiles(np, textures, 2)

    assert sorted(tiles) == ["color", "emit", "normal", "orm"]
    assert tiles["color"][..., 0].tolist() == [[0.5, 0.5], [0.5, 0.5]], "the empty blocks took the drawn colour"
    assert tiles["orm"][1, 1].tolist() == [1.0, 0.25, 0.75, 1.0], "and its roughness and metal"
    assert tiles["emit"][..., 0].tolist() == [[1.0, 0.0], [0.0, 0.0]], "no light where nothing was drawn"
    assert tiles["normal"][..., 0].tolist() == [[0.5, 0.0], [0.0, 0.0]], "the normal map is not filled: the bake leaves it flat"
    assert "emit" not in lite.part_tiles(np, {k: v for k, v in textures.items() if k != "emit"}, 2)


def test_roughness_and_metal_share_one_texture_and_a_tile_lands_at_its_place():
    np = pytest.importorskip("numpy")
    rough = np.full((2, 2, 4), 0.25, dtype=np.float32)
    metal = np.full((2, 2, 4), 0.75, dtype=np.float32)
    packed = lite.orm(np, rough, metal)
    atlas = np.zeros((4, 4, 4), dtype=np.float32)

    lite.paste(atlas, packed, (2, 0))

    assert packed[0, 0].tolist() == [1.0, 0.25, 0.75, 1.0]
    assert atlas[0, 2].tolist() == [1.0, 0.25, 0.75, 1.0] and atlas[1, 3, 1] == pytest.approx(0.25)
    assert atlas[0, 0].tolist() == [0.0] * 4 and atlas[2, 2].tolist() == [0.0] * 4


def test_the_light_model_keys_every_second_frame():
    assert lite.EXPORT == {"export_frame_step": 2}


def test_a_models_run_may_be_asked_for_its_light_model():
    assert rig.parse_more_pictures(["lite=/c/x.partial.glb", "full=/c/y.glb"]) == {"lite": "/c/x.partial.glb"}


class Part(SimpleNamespace):
    # Hashable, as Blender's objects are: the light model keeps each part's textures by the part
    __hash__ = object.__hash__


def test_welding_merges_the_vertices_that_meet_and_writes_the_mesh_back():
    steps = []
    welded = SimpleNamespace(verts="verts", from_mesh=lambda m: steps.append(("from", m)), to_mesh=lambda m: steps.append(("to", m)), free=lambda: steps.append("free"))
    bmesh = SimpleNamespace(new=lambda: welded, ops=SimpleNamespace(remove_doubles=lambda bm, verts, dist: steps.append(("weld", verts, dist))))
    mesh = SimpleNamespace(update=lambda: steps.append("update"))

    lite.weld(bmesh, mesh)

    assert steps == [("from", mesh), ("weld", "verts", lite.WELD), ("to", mesh), "free", "update"]


class Modifiers(list):
    def new(self, name, kind):
        self.append(SimpleNamespace(name=name, type=kind, show_viewport=True, vertex_group=""))
        return self[-1]


def _decimating_blender(obj, result, seen):
    def new_from_object(evaluated, preserve_all_data_layers, depsgraph):
        seen.append({m.name: (m.show_viewport, getattr(m, "ratio", None), m.vertex_group) for m in obj.modifiers})
        assert (evaluated, preserve_all_data_layers, depsgraph) == ("evaluated", True, "depsgraph")
        return result

    removed = []
    meshes = SimpleNamespace(new_from_object=new_from_object, remove=removed.append)
    return SimpleNamespace(context=SimpleNamespace(evaluated_depsgraph_get=lambda: "depsgraph"), data=SimpleNamespace(meshes=meshes)), removed


def test_a_collapse_takes_only_the_decimation_into_the_mesh_and_leaves_the_armature_modifier():
    modifiers = Modifiers([SimpleNamespace(name="Armature", type="ARMATURE", show_viewport=True, vertex_group="")])
    obj = SimpleNamespace(data="mesh", modifiers=modifiers, update_tag=lambda: None, evaluated_get=lambda depsgraph: "evaluated")
    seen = []
    blender, removed = _decimating_blender(obj, "lighter mesh", seen)

    lite.collapse(blender, obj, 0.25, "inside")

    assert seen == [{"Armature": (False, None, ""), "lite": (True, 0.25, "inside")}], "evaluated with the armature off, so the mesh is not posed"
    assert obj.data == "lighter mesh" and removed == ["mesh"]
    assert [(m.name, m.show_viewport) for m in modifiers] == [("Armature", True)], "the decimation is gone, the armature shown again"


class Layer:
    def __init__(self, name, uvs):
        self.name, self.uvs = name, list(uvs)
        self.data = self

    def __len__(self):
        return len(self.uvs) // 2

    def foreach_get(self, attribute, into):
        into[:] = self.uvs

    def foreach_set(self, attribute, values):
        self.uvs = list(values)


class Loops(list):
    def foreach_get(self, attribute, into):
        into[:] = self


def _mesh(faces, uvs):
    corners = Loops(v for face in faces for v in face)
    layer = Layer("bake", uvs)
    return SimpleNamespace(polygons=[SimpleNamespace(vertices=face) for face in faces], loops=corners, vertices=range(max(corners) + 1),
                           uv_layers=SimpleNamespace(active=layer))


class Groups(dict):
    def new(self, name):
        self[name] = SimpleNamespace(name=name, added=[], add=lambda vertices, weight, mode: self[name].added.append((vertices, weight, mode)))
        return self[name]

    def remove(self, group):
        del self[group.name]


def test_a_part_is_decimated_inside_its_islands_first_then_anywhere_for_the_rest(monkeypatch):
    # Four triangles in two islands that meet at vertices 1 and 2 with other UVs; half are wanted
    faces = [(0, 1, 2), (0, 2, 3), (1, 4, 2), (4, 5, 2)]
    uvs = [0, 0, 0.1, 0, 0.1, 0.1, 0, 0, 0.1, 0.1, 0, 0.1, 0.5, 0, 0.6, 0, 0.5, 0.1, 0.6, 0, 0.6, 0.1, 0.5, 0.1]
    obj = SimpleNamespace(data=_mesh(faces, uvs), vertex_groups=Groups())
    passes, inside = [], []

    def collapse(bpy, part, ratio, group=None):
        passes.append((ratio, group))
        if group:
            inside.extend(part.vertex_groups[group].added)
        part.data = _mesh(faces[:3] if group else faces[:2], uvs[:18] if group else uvs[:12])

    monkeypatch.setattr(lite, "weld", lambda bmesh, mesh: passes.append("weld"))
    monkeypatch.setattr(lite, "collapse", collapse)
    monkeypatch.setattr(lite, "keep_normals", lambda bpy, part, original: passes.append(("normals", original)))
    obj.data.copy = lambda: "as it was"
    bpy = SimpleNamespace(data=SimpleNamespace(meshes=SimpleNamespace(remove=lambda mesh: passes.append(("removed", mesh)))))

    lite.simplify(bpy, "bmesh", obj, 0.5)

    # Welded and decimated, then its normals taken back from the part as it was (which is then let go of): hard edges
    # stay hard
    assert passes == ["weld", (0.5, lite.INSIDE), (pytest.approx(2 / 3), None), ("normals", "as it was"), ("removed", "as it was")]
    assert inside == [([0, 3, 4, 5], 1.0, "REPLACE")], "the vertices the two islands share are not in the group"
    assert not obj.vertex_groups and lite.triangles(obj.data.polygons) == 2


class Pixels:
    def __init__(self, values=None):
        self.values = values

    def foreach_get(self, into):
        into[:] = self.values

    def foreach_set(self, values):
        self.values = values


def _baked(np, side, value):
    image = np.full((side, side, 4), value, dtype=np.float32)
    return SimpleNamespace(size=(side, side), pixels=Pixels(image.ravel()))


def _atlas_blender(made):
    def new(name, width, height, alpha):
        made[name] = SimpleNamespace(name=name, size=(width, height), alpha=alpha, pixels=Pixels(), colorspace_settings=SimpleNamespace(name=""), packed=False)
        made[name].pack = lambda image=made[name]: setattr(image, "packed", True)
        return made[name]

    return SimpleNamespace(data=SimpleNamespace(images=SimpleNamespace(new=new)))


def test_the_atlas_holds_every_parts_tile_and_the_parts_uvs_move_into_it():
    np = pytest.importorskip("numpy")
    big = Part(data=_mesh([(0, 1, 2)], [0.0, 0.0, 1.0, 0.0, 0.0, 1.0]))
    small = Part(data=_mesh([(0, 1, 2)], [0.0, 0.0, 1.0, 1.0, 0.5, 0.5]))
    images = {big: {key: _baked(np, 8, 0.5) for key in ("color", "rough", "metal", "normal")},
              small: {key: _baked(np, 4, 0.25) for key in ("color", "rough", "metal", "normal", "emit")}}
    made = {}

    atlases = lite.build_atlas(_atlas_blender(made), np, [big, small], images, lambda x: 2.0 if x is big else 0.5, 2.0)

    assert sorted(atlases) == ["color", "emit", "normal", "orm"] and atlases["color"] is made["lite_color"]
    assert {m: (i.size, i.colorspace_settings.name, i.packed, i.alpha) for m, i in atlases.items()} == {
        "color": ((16, 16), "sRGB", True, False), "emit": ((16, 16), "sRGB", True, False),
        "normal": ((16, 16), "Non-Color", True, False), "orm": ((16, 16), "Non-Color", True, False)}
    colour = atlases["color"].pixels.values.reshape(16, 16, 4)
    assert colour[0, 0, 0] == pytest.approx(0.5) and colour[0, 8, 0] == pytest.approx(0.25) and colour[15, 15].tolist() == [0.0, 0.0, 0.0, 1.0]
    assert atlases["orm"].pixels.values.reshape(16, 16, 4)[0, 8].tolist() == [1.0, 0.25, 0.25, 1.0]
    assert atlases["emit"].pixels.values.reshape(16, 16, 4)[0, 0, 0] == pytest.approx(0.0), "the part that does not glow is dark in the light atlas"
    assert big.data.uv_layers.active.uvs == [0.0, 0.0, 0.5, 0.0, 0.0, 0.5]
    assert small.data.uv_layers.active.uvs == [0.5, 0.0, 0.75, 0.25, 0.625, 0.125]
    assert "emit" not in lite.build_atlas(_atlas_blender({}), np, [big], images, lambda x: 2.0, 2.0)


class Sockets(dict):
    def __missing__(self, name):
        self[name] = SimpleNamespace(name=name, default_value=None)
        return self[name]


def _material_blender(links):
    def new_material(name):
        nodes = []

        def new_node(kind):
            nodes.append(SimpleNamespace(kind=kind, inputs=Sockets(), outputs=Sockets(), image=None, uv_map=None))
            return nodes[-1]

        tree = SimpleNamespace(nodes=SimpleNamespace(clear=nodes.clear, new=new_node), links=SimpleNamespace(new=lambda a, b: links.append((a.name, b.name))))
        return SimpleNamespace(name=name, use_nodes=False, node_tree=tree, all_nodes=nodes)

    return SimpleNamespace(data=SimpleNamespace(materials=SimpleNamespace(new=new_material)))


def test_the_one_material_reads_the_atlases_with_roughness_in_green_and_metal_in_blue():
    links = []
    material = lite.atlas_material(_material_blender(links), {"color": "c", "orm": "o", "normal": "n", "emit": "e"}, "bake")

    assert links == [("BSDF", "Surface"), *[("UV", "Vector")] * 4, ("Color", "Base Color"), ("Color", "Color"), ("Green", "Roughness"), ("Blue", "Metallic"),
                     ("Color", "Color"), ("Normal", "Normal"), ("Color", "Emission Color")]
    # Every atlas is read through the bake unwrap by name: the game's UV0 is exported beside it (the coating's)
    assert [n.uv_map for n in material.all_nodes if n.kind == "ShaderNodeUVMap"] == ["bake"] * 4
    assert sorted(n.image for n in material.all_nodes if n.kind == "ShaderNodeTexImage") == ["c", "e", "n", "o"]
    assert next(n for n in material.all_nodes if n.kind == "ShaderNodeNormalMap").uv_map == "bake"
    assert next(n for n in material.all_nodes if n.kind == "ShaderNodeBsdfPrincipled").inputs["Emission Strength"].default_value == pytest.approx(1.0)


def test_a_model_with_no_light_has_no_emission_texture():
    links = []
    lite.atlas_material(_material_blender(links), {"color": "c", "orm": "o", "normal": "n"}, "bake")

    assert ("Color", "Emission Color") not in links


class Faces(list):
    def foreach_set(self, attribute, values):
        self.set = (attribute, list(values))


class Uvs(dict):
    """A mesh's UV layers, by name; Blender's join makes the first of them the active one."""

    def __init__(self, *names):
        super().__init__({name: SimpleNamespace(name=name) for name in names})
        self.active = self[names[-1]]


def _joinable(name):
    # A mesh never marked with coatings (coating.ATTRIBUTE): the join leaves its one material
    return SimpleNamespace(name=name, data=SimpleNamespace(materials=["old"], polygons=Faces([1, 2]), attributes={}, uv_layers=Uvs("UV0", "bake")))


def test_joined_parts_are_one_object_with_the_one_material():
    joined = []

    class Override:
        def __init__(self, **context):
            joined.append(context)

        def __enter__(self):
            return self

        def __exit__(self, *error):
            return False

    def join():
        joined.append("join")
        first.data.uv_layers.active = first.data.uv_layers["UV0"]

    blender = SimpleNamespace(context=SimpleNamespace(temp_override=Override), ops=SimpleNamespace(object=SimpleNamespace(join=join)))
    first, second = _joinable("helmet"), _joinable("chest")

    made = lite.join(blender, [first, second], "Spartan", "atlas")
    alone = lite.join(blender, [second], "weapon", "atlas")

    assert made is first and first.name == "Spartan" and first.data.materials == ["atlas"] and first.data.polygons.set == ("material_index", [0, 0])
    assert joined == [{"active_object": first, "object": first, "selected_objects": [first, second], "selected_editable_objects": [first, second]}, "join"]
    assert alone is second and second.name == "weapon", "one part needs no join"
    assert [x.data.uv_layers.active.name for x in (first, second)] == ["bake", "bake"], \
        "the exporter works the tangents out in the active layer: the normal picture's, not the one the join left active"


class Matrix:
    # What a transform needs here: composed with @ and undone with inverted()
    def __init__(self, *steps):
        self.steps = steps

    def __matmul__(self, other):
        return Matrix(*self.steps, *other.steps)

    def inverted(self):
        return Matrix(*[("inverse", s) for s in reversed(self.steps)])

    def decompose(self):
        return ("location of", self.steps), ("rotation of", self.steps), ("scale of", self.steps)

    def __eq__(self, other):
        return self.steps == other.steps


def test_a_weapons_frame_is_its_placements_translation_and_rotation_without_the_scale():
    frame = lite.frame_of(Matrix("placed"), lambda location, rotation: Matrix("frame", location, rotation))

    assert frame == Matrix("frame", ("location of", ("placed",)), ("rotation of", ("placed",)))


def test_a_part_inside_the_group_is_its_placement_seen_from_the_groups_frame():
    assert lite.local_of(Matrix("frame"), Matrix("placed")) == Matrix(("inverse", "frame"), "placed")


def _scene():
    made, linked = [], []

    def new(name, data):
        obj = Part(name=name, data=data, parent=None, parent_type="BONE", parent_bone="b_r_grip", rotation_mode="XYZ", scale=(1, 1, 1), matrix_basis=None)
        made.append(obj)
        return obj

    blender = SimpleNamespace(data=SimpleNamespace(objects=SimpleNamespace(new=new)),
                              context=SimpleNamespace(scene=SimpleNamespace(collection=SimpleNamespace(objects=SimpleNamespace(link=linked.append))),
                                                      view_layer=SimpleNamespace(update=lambda: None)))
    return blender, made, linked


def test_a_weapon_is_a_hidden_group_on_the_grip_bone_holding_its_parts_at_their_own_transforms():
    blender, made, linked = _scene()
    armature = Part(name="armature")
    mesh = Part(name="Gravity Hammer", parent=armature, parent_type="BONE", parent_bone="b_r_grip", matrix_basis=None)
    blade = Part(name="blade", parent=armature, parent_type="BONE", parent_bone="b_r_grip", matrix_basis=None)

    group = lite.group_weapon(blender, armature, "Gravity Hammer", [mesh, blade], "grip", {mesh: "rest-mesh", blade: "rest-blade"}, "b_r_grip")

    assert group is made[0] and linked == [group]
    assert group.name == "weapon:Gravity Hammer" == lite.weapon_node("Gravity Hammer")
    assert (group.parent, group.parent_type, group.parent_bone) == (armature, "BONE", "b_r_grip")
    assert group.matrix_basis == "grip" and group.scale == (1, 1, 1) and group.rotation_mode == "QUATERNION"
    for part, rest in ((mesh, "rest-mesh"), (blade, "rest-blade")):
        assert (part.parent, part.parent_type, part.parent_bone, part.matrix_basis) == (group, "OBJECT", "", rest)


def test_a_weapon_is_placed_for_the_light_model_by_its_own_pose_never_by_the_stance():
    # The light model made in the model's run and made alone must be the one file: the stance is not in the latter's scene
    assert lite.places("stance") is False
    assert lite.places("neutral") is True and lite.places("Hammer pose") is True


def test_the_light_model_carries_grifballs_weapons_alone_each_placed_by_a_clip():
    held = {"VK78 Commando Rifle": 1, "Energy Sword": 2, "Gravity Hammer": 3}
    placed = {"VK78 Commando Rifle": {}, "Gravity Hammer": {}, "Energy Sword": {}}
    grifball = ("Gravity Hammer", "Energy Sword")

    assert lite.carried(held, grifball, placed) == ["Gravity Hammer", "Energy Sword"], "never the stance's rifle"
    assert lite.carried(held, grifball, {"Energy Sword": {}}) == ["Energy Sword"], "a weapon no clip placed is left out"
    assert lite.carried({}, grifball, placed) == [], "a Spartan holding none carries none"


class Animated(Part):
    def animation_data_clear(self):
        self.animation_data = None


def test_the_light_model_is_the_spartan_each_weapon_in_its_group_and_a_blade_as_it_is(monkeypatch):
    def part(name, faces, baked=True):
        return Animated(name=name, baked=baked, animation_data=SimpleNamespace(nla_tracks=Tracks()), material_slots=[SimpleNamespace(material=name)],
                    data=SimpleNamespace(polygons=[SimpleNamespace(vertices=(0, 1, 2))] * faces, uv_layers=SimpleNamespace(active=SimpleNamespace(name="bake"))))

    # Twice the Spartan's budget, twice a sword's and four times a hammer's: each part keeps its share
    helmet, chest = part("helmet", lite.TRIANGLES * 3 // 2), part("chest", lite.TRIANGLES // 2)
    hilt, blade = part("hilt", lite.WEAPON_TRIANGLES * 2), part("blade", 800, baked=False)
    head, handle = part("head", lite.WEAPON_TRIANGLES * 3), part("handle", lite.WEAPON_TRIANGLES)
    armature = SimpleNamespace(animation_data=None)
    by_material = {p.name: p for p in (helmet, chest, hilt, blade, head, handle)}
    simplified, atlased, joins, grouped = [], [], [], []
    monkeypatch.setattr(lite, "baked_images", lambda material: {"color": material} if by_material[material].baked else None)
    monkeypatch.setattr(lite, "simplify", lambda bpy, bmesh, obj, ratio: simplified.append((obj.name, ratio)))
    monkeypatch.setattr(lite, "build_atlas", lambda bpy, np, parts, images, extent_of, height: atlased.append(([p.name for p in parts], extent_of(parts[0]), height)) or "atlases")
    monkeypatch.setattr(lite, "atlas_material", lambda bpy, atlases, layer: (atlases, layer))
    monkeypatch.setattr(lite, "join", lambda bpy, objects, name, material: joins.append(([o.name for o in objects], name, material)) or objects[0])
    monkeypatch.setattr(lite, "group_weapon", lambda bpy, arm, name, members, grip, rests, bone: grouped.append((name, [m.name for m in members], grip, bone)) or f"group {name}")
    blender = SimpleNamespace(context=SimpleNamespace(view_layer=SimpleNamespace(update=lambda: None)))
    weapons = [("Energy Sword", [hilt, blade], "sword-grip", {}), ("Gravity Hammer", [head, handle], "hammer-grip", {})]

    made, groups = lite.make(blender, "bmesh", "np", [helmet, chest], weapons, armature, lambda objs: float(len(objs)), "b_r_grip")

    assert simplified == [("helmet", pytest.approx(0.5)), ("chest", pytest.approx(0.5)),
                          ("hilt", pytest.approx(0.5)), ("head", pytest.approx(0.25)), ("handle", pytest.approx(0.25)), ("blade", lite.BLADE_RATIO)]
    assert atlased == [(["helmet", "chest", "hilt", "head", "handle"], 1.0, 2.0)]
    assert joins == [(["helmet", "chest"], "Spartan", ("atlases", "bake")), (["hilt"], "Energy Sword", ("atlases", "bake")), (["head", "handle"], "Gravity Hammer", ("atlases", "bake"))]
    assert grouped == [("Energy Sword", ["hilt", "blade"], "sword-grip", "b_r_grip"), ("Gravity Hammer", ["head"], "hammer-grip", "b_r_grip")]
    assert groups == {"Energy Sword": "group Energy Sword", "Gravity Hammer": "group Gravity Hammer"}
    assert made == [helmet, "group Energy Sword", hilt, blade, "group Gravity Hammer", head]
    assert all(x.animation_data is None for x in (hilt, blade, head, handle)), "a weapon's clips go: its group has the stance clip"


def test_each_weapon_has_a_triangle_budget_of_its_own(monkeypatch):
    def part(name, faces):
        return Part(name=name, animation_data=None, material_slots=[SimpleNamespace(material=name)],
                    data=SimpleNamespace(polygons=[SimpleNamespace(vertices=(0, 1, 2))] * faces, uv_layers=SimpleNamespace(active=SimpleNamespace(name="bake"))))

    # Twice the Spartan's budget, three and two times a weapon's: each keeps its own share
    body, big, small = part("body", lite.TRIANGLES * 2), part("big", lite.WEAPON_TRIANGLES * 3), part("small", lite.WEAPON_TRIANGLES * 2)
    simplified = []
    monkeypatch.setattr(lite, "baked_images", lambda material: {"color": material})
    monkeypatch.setattr(lite, "simplify", lambda bpy, bmesh, obj, ratio: simplified.append((obj.name, ratio)))
    monkeypatch.setattr(lite, "build_atlas", lambda *a: "atlases")
    monkeypatch.setattr(lite, "atlas_material", lambda *a: "material")
    monkeypatch.setattr(lite, "join", lambda bpy, objects, name, material: objects[0])
    monkeypatch.setattr(lite, "group_weapon", lambda *a: "group")
    blender = SimpleNamespace(context=SimpleNamespace(view_layer=SimpleNamespace(update=lambda: None)))

    lite.make(blender, "bmesh", "np", [body], [("A", [big], 1, {}), ("B", [small], 2, {})], SimpleNamespace(animation_data=None), lambda objs: 1.0, "bone")

    assert simplified == [("body", pytest.approx(1 / 2)), ("big", pytest.approx(1 / 3)), ("small", pytest.approx(1 / 2))]


def test_a_part_that_keeps_every_triangle_is_left_as_it_is(monkeypatch):
    # Welding joins the vertices the game splits along its hard edges, and rounds them: a part with no triangles to lose
    # is not welded at all
    passes = []
    monkeypatch.setattr(lite, "weld", lambda bmesh, mesh: passes.append("weld"))
    monkeypatch.setattr(lite, "collapse", lambda bpy, obj, ratio, group=None: passes.append("collapse"))
    monkeypatch.setattr(lite, "keep_normals", lambda bpy, part, original: passes.append("normals"))

    lite.simplify("bpy", "bmesh", SimpleNamespace(data=SimpleNamespace()), 1.0)

    assert passes == []


def test_the_copy_of_a_part_is_let_go_of_when_simplifying_it_fails(monkeypatch):
    removed = []

    def fail(bmesh, mesh):
        raise RuntimeError("weld failed")

    monkeypatch.setattr(lite, "weld", fail)
    obj = SimpleNamespace(data=SimpleNamespace(copy=lambda: "as it was"))
    bpy = SimpleNamespace(data=SimpleNamespace(meshes=SimpleNamespace(remove=removed.append)))

    with pytest.raises(RuntimeError):
        lite.simplify(bpy, "bmesh", obj, 0.5)

    assert removed == ["as it was"]


def test_the_light_model_is_the_theater_model_a_desktop_shows_up_close():
    # At 19,000 triangles and 256 px a piece the armor was jagged and blotchy close up (owner, 2026-12-21: one better
    # model for everyone; a phone shrinks its pictures at load)
    assert (lite.TRIANGLES, lite.WEAPON_TRIANGLES) == (50000, 8000)
    assert (lite.TILE, lite.ATLAS) == (512, 2048)
