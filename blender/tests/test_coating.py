import json
import struct
from types import SimpleNamespace

import pytest

import coating
import rig


class Sockets(list):
    def get(self, name):
        return next((s for s in self if s.name == name), None)

    def __getitem__(self, key):
        if isinstance(key, str):
            found = self.get(key)
            if found is None:
                raise KeyError(key)
            return found
        return list.__getitem__(self, key)


def socket(name, value=0.0, source=None):
    """An input: unlinked with `value`, or linked from `source` = (node, output socket)."""
    links = [SimpleNamespace(from_node=source[0], from_socket=source[1])] if source else []
    return SimpleNamespace(name=name, default_value=value, is_linked=bool(links), links=links)


def node(kind, inputs=(), outputs=(), **more):
    n = SimpleNamespace(bl_idname=kind, inputs=Sockets(inputs), outputs=Sockets(SimpleNamespace(name=o) for o in outputs), name=kind, label="", **more)
    return n


def picture(name):
    return node("ShaderNodeTexImage", outputs=["Color"], image=SimpleNamespace(name=name))


def out(n, name):
    return n, n.outputs.get(name)


SWATCH_OUTPUTS = ["Gradient Out", "Rough Out", "Norm Out", "Scratch Metallic", "Scratch Roughness", "Metallic", "TopColor", "MidColor", "BotColor", "Scratch Color"]


def swatch(gradient, normal, mid=(0.2, 0.4, 0.6), density=(4.0, 2.0)):
    tree = SimpleNamespace(name="swatch", nodes=[
        SimpleNamespace(bl_idname="ShaderNodeTexImage", image=SimpleNamespace(name=gradient), label="Gradient Map", name="a"),
        SimpleNamespace(bl_idname="ShaderNodeTexImage", image=SimpleNamespace(name=normal), label="Normal Map", name="b"),
    ])
    values = {"Base-Scale_X": density[0], "Base-Scale_Y": density[1], "Gradient-Scale_X": 2.0, "Gradient-Scale_Y": 3.0,
              "Normal-Scale_X": 5.0, "Normal-Scale_Y": 6.0, "Material Transform X": 0.0, "Material Transform Y": 1.0,
              "Roughness": 0.8, "Roughness Black": 0.1, "Roughness White": 0.9, "Metallic": 0.3,
              "TopColor": (1.0, 1.0, 1.0, 1.0), "MidColor": (*mid, 1.0), "BotColor": (0.0, 0.0, 0.0, 1.0),
              "Scratch Color": (0.5, 0.5, 0.5, 1.0), "Scratch Metallic": 1.0, "Scratch Roughness": 0.2}
    return node("ShaderNodeGroup", [socket(k, v) for k, v in values.items()], SWATCH_OUTPUTS, node_tree=tree)


def material(name="armor", zones=2, mask1=True):
    """An Ekur material: its HIMS node fed by the part's pictures (the ASG through an Invert, as a transparent part's is)
    and `zones` zone swatches and a grime one; zone 3's emissive plugged from zone 2's mid colour, as Ekur does."""
    swatches = [swatch(f"grad{k}", f"norm{k}") for k in range(zones)]
    grime = swatch("gradG", "normG")
    invert = node("ShaderNodeInvert", [socket("Fac"), socket("Color", source=out(picture("asg"), "Color"))], ["Color"])
    reroute = node("NodeReroute", [socket("Input", source=out(picture("mask0"), "Color"))], ["Output"])
    inputs = [
        socket("ASG Texture", source=out(invert, "Color")),
        socket("Mask 0", source=out(reroute, "Output")),
        socket("Mask 1", source=out(picture("mask1"), "Color") if mask1 else None),
        socket("Normal", source=out(picture("normal"), "Color")),
        socket("Detail Normal Toggle", True), socket("Grime Amount", 0.85), socket("AO Amount", 1.0),
        socket("", True), socket("Zone 1 Scratch Amount", 0.8),
    ]
    for k in range(7):
        prefix = f"Zone {k + 1}"
        if k:
            inputs.append(socket(f"{prefix} Toggle", k < zones))
        inputs.append(socket(f"{prefix} Gradient Out", source=out(swatches[k], "Gradient Out") if k < zones else None))
        emissive = socket(f"{prefix} Emissive Amount", 0.0)
        if k == 2 and zones > 1:
            emissive = socket(f"{prefix} Emissive Amount", source=out(swatches[1], "MidColor"))
        inputs.append(emissive)
    inputs += [socket("Grime Gradient Out", source=out(grime, "Gradient Out")), socket("Grime Emissive Amount", 0.0)]
    hims = node("ShaderNodeGroup", inputs, ["BSDF"], node_tree=SimpleNamespace(name="Halo Infinite Shader 3.1.2 by Chunch and ChromaCore"))
    return SimpleNamespace(name=name, node_tree=SimpleNamespace(nodes=[node("ShaderNodeOutputMaterial"), hims]))


def test_a_material_named_for_its_coating_says_which_one_it_wears():
    assert coating.material_name("Series 110.2", 3) == "Series 110.2|coating:3"
    assert coating.coating_of(coating.material_name("Series 110.2", 3)) == 3
    assert coating.coating_of("Series 110.2") is None
    assert coating.coating_of(None) is None


def test_a_number_input_is_its_value_or_the_luminance_of_the_colour_plugged_in():
    assert coating.amount(socket("x", 0.5)) == pytest.approx(0.5)
    sw = swatch("g", "n", mid=(1.0, 0.0, 0.0))
    assert coating.amount(socket("x", source=out(sw, "MidColor"))) == pytest.approx(0.2126)
    assert coating.amount(socket("x", source=out(node("ShaderNodeMath", outputs=["Value"]), "Value"))) == pytest.approx(0.0)


def test_an_ekur_material_reads_as_its_pictures_its_zones_and_the_parts_numbers():
    read = coating.read(material())

    assert {key: read[key] for key in ("asg", "mask0", "mask1", "normal")} == {"asg": "asg", "mask0": "mask0", "mask1": "mask1", "normal": "normal"}, \
        "the ASG through its Invert, Mask 0 through a reroute"
    assert read["density"] == pytest.approx([4.0, 2.0]) and read["offset"] == pytest.approx([0.0, 1.0])
    assert (read["grime"], read["scratch"], read["ao"]) == pytest.approx((0.85, 0.8, 1.0))
    assert read["detailNormals"] is True
    zones = read["zones"]
    assert len(zones) == coating.ZONES
    assert [z is not None for z in zones] == [True, True, False, False, False, False, False, True], "two zones, then grime"
    first = zones[0]
    assert (first["gradient"], first["normal"], first["gradientScale"], first["normalScale"]) == ("grad0", "norm0", [2.0, 3.0], [5.0, 6.0])
    assert (first["roughness"], first["roughnessBlack"], first["roughnessWhite"], first["metallic"]) == pytest.approx((0.8, 0.1, 0.9, 0.3))
    assert first["mid"] == pytest.approx([0.2, 0.4, 0.6]), "a colour without its alpha"
    assert (first["scratchColor"], first["scratchMetallic"], first["scratchRoughness"]) == ([0.5, 0.5, 0.5], 1.0, 0.2)
    assert zones[1]["on"] and zones[7]["gradient"] == "gradG"
    assert "density" not in first, "the part's own, said once"


def test_a_zone_plugged_with_a_colour_glows_by_its_luminance_as_in_blender():
    m = material(zones=3)
    assert coating.read(m)["zones"][2]["emissive"] == pytest.approx(0.2126 * 0.2 + 0.7152 * 0.4 + 0.0722 * 0.6)


def test_a_zone_switched_off_is_said_off_and_a_missing_mask_is_none():
    m = material(zones=2, mask1=False)
    hims = m.node_tree.nodes[1]
    hims.inputs.get("Zone 2 Toggle").default_value = False
    read = coating.read(m)
    assert read["zones"][1]["on"] is False
    assert read["mask1"] is None


def test_a_material_that_is_not_ekurs_layered_shader_has_no_coating():
    assert coating.read(SimpleNamespace(name="plain", node_tree=None)) is None
    assert coating.read(SimpleNamespace(name="other", node_tree=SimpleNamespace(nodes=[node("ShaderNodeBsdfPrincipled")]))) is None
    no_zone = material(zones=0)
    assert coating.read(no_zone) is None


def test_the_table_reads_each_material_once_and_numbers_its_coatings():
    table = coating.Table()
    a, b = material("a"), material("b")
    assert [table.index(a), table.index(b), table.index(a), table.index(SimpleNamespace(name="plain", node_tree=None))] == [0, 1, 0, -1]
    assert len(table.coatings) == 2


def test_a_courts_coating_carries_the_games_emissive_amounts_its_graph_holds_over_the_materials_strength():
    table = coating.Table()
    lit = material("lit", zones=3)
    plain = coating.read(material("lit", zones=3))["zones"]
    assert table.index(lit, 13.0) == 0 and table.index(lit, 13.0) == 0, "read once: not multiplied again"
    zones = table.coatings[0]["zones"]
    assert [z["emissive"] for z in zones if z is not None] == pytest.approx([z["emissive"] * 13.0 for z in plain if z is not None])
    assert zones[2]["emissive"] > 0


class Attribute:
    def __init__(self, size):
        self.values = [0] * size
        self.data = SimpleNamespace(foreach_set=self._set, foreach_get=self._get)

    def _set(self, key, values):
        self.values = list(values)

    def _get(self, key, values):
        values[:] = self.values


class Mesh:
    def __init__(self, material_index):
        self.material_index = list(material_index)
        self.polygons = SimpleNamespace(foreach_get=lambda key, out: out.__setitem__(slice(None), self.material_index),
                                        foreach_set=lambda key, values: setattr(self, "material_index", list(values)))
        self.polygons.__len__ = lambda: len(self.material_index)
        self.materials = []
        self.found = {}
        self.attributes = SimpleNamespace(get=self.found.get, new=self._new)

    def _new(self, name, kind, domain):
        assert (kind, domain) == ("INT", "FACE")
        self.found[name] = Attribute(len(self.material_index))
        return self.found[name]


class Polygons(list):
    pass


def mesh(material_index):
    m = Mesh(material_index)
    faces = Polygons(material_index)
    faces.foreach_get = lambda key, out: out.__setitem__(slice(None), m.material_index)
    faces.foreach_set = lambda key, values: setattr(m, "material_index", list(values))
    m.polygons = faces
    return m


def test_each_face_keeps_the_coating_of_its_slots_material_and_is_split_by_it_after_a_bake():
    table = coating.Table()
    part = mesh([0, 1, 1, 2])
    slots = [SimpleNamespace(material=material("a")), SimpleNamespace(material=SimpleNamespace(name="plain", node_tree=None)), SimpleNamespace(material=material("b"))]
    coating.mark(part, slots, table)
    assert part.found[coating.ATTRIBUTE].values == [0, -1, -1, 1]

    made = {}

    def copy_of(material):
        def copy():
            c = SimpleNamespace(name=material.name + ".001", copy=None)
            made[id(c)] = c
            return c
        return copy

    baked = SimpleNamespace(name="baked")
    baked.copy = copy_of(baked)
    bpy = SimpleNamespace(data=SimpleNamespace(materials=SimpleNamespace(get=lambda name: None)))
    part.materials = []
    coating.split(bpy, part, baked)

    assert [m.name for m in part.materials] == ["baked", "baked|coating:0", "baked|coating:1"]
    assert part.material_index == [1, 0, 0, 2], "a face without a coating keeps the baked material"


def test_a_mesh_never_marked_is_left_as_it_is():
    part = mesh([0, 0])
    part.materials = ["kept"]
    coating.split(SimpleNamespace(), part, SimpleNamespace(name="baked"))
    assert part.materials == ["kept"] and part.material_index == [0, 0]


def test_the_coatings_uv_set_is_uv0s_place_among_the_layers_as_the_exporter_writes_them():
    def layers(*names):
        return SimpleNamespace(materials=[SimpleNamespace(name="x|coating:0")], uv_layers=SimpleNamespace(find=lambda n: names.index(n) if n in names else -1))

    assert coating.texcoord([layers("UV0", "bake"), layers("UV0", "bake")]) == 0
    assert coating.texcoord([layers("bake", "UV0"), layers("bake")]) == 1, "a mesh without it says nothing"
    assert coating.texcoord([layers("bake")]) is None
    with pytest.raises(ValueError):
        coating.texcoord([layers("UV0", "bake"), layers("bake", "UV0")])


def test_a_layers_place_is_the_same_in_every_mesh_or_said_to_differ():
    def layers(*names):
        return SimpleNamespace(uv_layers=SimpleNamespace(find=lambda n: names.index(n) if n in names else -1))

    # A Forge object's coating reads its masks through UV1 and its swatches through UV0
    meshes = [layers("UV0", "UV1", "bake"), layers("UV0", "UV1", "bake")]
    assert (coating.place(meshes, coating.FORGE_UV), coating.place(meshes, coating.UV)) == (1, 0)
    assert coating.place([layers("bake")], coating.FORGE_UV) is None
    assert coating.place([], coating.UV) is None
    with pytest.raises(ValueError):
        coating.place([layers("UV0", "UV1"), layers("UV1", "UV0")], coating.UV)


def glb_with(materials):
    doc = {"asset": {"version": "2.0"}, "materials": materials, "buffers": [{"byteLength": 4}], "bufferViews": [], "images": [], "textures": []}
    return rig._glb(doc, b"\0\0\0\0")


def test_the_glb_gets_the_extension_on_each_coated_material_with_its_pictures_once_each():
    coatings = [coating.read(material("a")), coating.read(material("b"))]
    asked = []

    def png(name, kind):
        asked.append((name, kind))
        return b"\x89PNG" + name.encode()

    data = glb_with([{"name": "baked"}, {"name": "baked|coating:0"}, {"name": "baked|coating:1"}])
    doc, binary = rig._glb_chunks(coating.add_coatings(data, coatings, 1, png, rig._Embedder, rig._glb_chunks, rig._glb))

    assert coating.EXTENSION in doc["extensionsUsed"]
    assert coating.EXTENSION not in doc["materials"][0].get("extensions", {})
    ext = doc["materials"][1]["extensions"][coating.EXTENSION]
    assert ext["texCoord"] == 1
    assert set(ext["textures"]) == {"asg", "mask0", "mask1", "normal"}
    assert (ext["density"], ext["grime"], ext["detailNormals"]) == ([4.0, 2.0], 0.85, True)
    zone = ext["zones"][0]
    assert isinstance(zone["gradient"], int) and isinstance(zone["normal"], int)
    assert ext["zones"][2] is None
    # Both materials read the same pictures: each is in the file once
    assert sorted(asked) == sorted(set(asked))
    assert ("normal", "normal") in asked and ("mask0", "mask") in asked and ("grad0", "swatch") in asked and ("norm0", "swatchNormal") in asked
    image = doc["images"][doc["textures"][ext["textures"]["asg"]]["source"]]
    view = doc["bufferViews"][image["bufferView"]]
    assert binary[view["byteOffset"]:view["byteOffset"] + view["byteLength"]] == b"\x89PNGasg"
    assert doc["buffers"][0]["byteLength"] == len(binary)


def test_a_coating_whose_swatches_read_another_set_says_which():
    coatings = [coating.read(material("a"))]
    data = glb_with([{"name": "baked|coating:0"}])
    png = lambda name, kind: b"\x89PNG" + name.encode()

    forge_doc, _ = rig._glb_chunks(coating.add_coatings(data, coatings, 1, png, rig._Embedder, rig._glb_chunks, rig._glb, swatch_set=0))
    same_doc, _ = rig._glb_chunks(coating.add_coatings(data, coatings, 1, png, rig._Embedder, rig._glb_chunks, rig._glb, swatch_set=1))

    forge_ext = forge_doc["materials"][0]["extensions"][coating.EXTENSION]
    assert (forge_ext["texCoord"], forge_ext["swatchTexCoord"]) == (1, 0)
    assert "swatchTexCoord" not in same_doc["materials"][0]["extensions"][coating.EXTENSION], "one set: a Spartan's"


def test_a_scaled_blocks_stretched_set_is_named_with_grime_or_without():
    coatings = [coating.read(material("a")), dict(coating.read(material("b")), grime=0.0)]
    data = glb_with([{"name": "x|coating:0"}, {"name": "x|coating:1"}])
    doc, _ = rig._glb_chunks(coating.add_coatings(data, coatings, 1, lambda *a: b"\x89PNG", rig._Embedder, rig._glb_chunks, rig._glb, swatch_set=0, grime_set=3))

    worn = [m["extensions"][coating.EXTENSION] for m in doc["materials"]]
    assert [each["grimeTexCoord"] for each in worn] == [3, 3], "with grime or without: it says how a scaled block is stretched"


def test_the_grime_a_far_surface_shows_once_over_all_of_it_keeps_a_larger_normal_map():
    asked = []
    coatings = [coating.read(material("a")), coating.read(material("b"))]
    data = glb_with([{"name": "x|coating:0"}, {"name": "x|coating:1"}])
    coating.add_coatings(data, coatings, 1, lambda name, kind: asked.append((name, kind)) or b"\x89PNG", rig._Embedder, rig._glb_chunks, rig._glb, once={1})

    grime = coatings[1]["zones"][coating.ZONES - 1]["normal"]
    assert [kind for name, kind in asked if name == grime] == ["swatchNormal", "once"], "the near one's as before"
    assert [name for name, kind in asked if kind == "once"] == [grime], "its other swatches repeat"
    assert coating.SIZES["court"]["once"] > coating.SIZES["court"]["swatchNormal"]
    assert coating.COURT_JPEG_KINDS == {"normal"}, "a court's swatch normal maps lose no channel to JPEG"
    assert coating.Table().once == set()


def test_a_glb_without_coated_materials_or_the_uv_set_is_left_as_it_was():
    coatings = [coating.read(material("a"))]
    plain = glb_with([{"name": "baked"}])
    assert coating.add_coatings(plain, coatings, 1, lambda *a: b"", rig._Embedder, rig._glb_chunks, rig._glb) == plain
    coated = glb_with([{"name": "baked|coating:0"}])
    assert coating.add_coatings(coated, coatings, None, lambda *a: b"", rig._Embedder, rig._glb_chunks, rig._glb) == coated


def test_a_picture_that_cannot_be_read_is_left_out_and_the_zone_says_so():
    coatings = [coating.read(material("a"))]
    data = glb_with([{"name": "x|coating:0"}])
    doc, _ = rig._glb_chunks(coating.add_coatings(data, coatings, 0, lambda name, kind: None if name in ("mask1", "grad1") else b"p", rig._Embedder, rig._glb_chunks, rig._glb))
    ext = doc["materials"][0]["extensions"][coating.EXTENSION]
    assert "mask1" not in ext["textures"]
    assert ext["zones"][1]["gradient"] is None


def test_a_jpeg_picture_is_said_to_be_one_in_the_glb():
    coatings = [coating.read(material("a"))]
    data = glb_with([{"name": "x|coating:0"}])
    jpeg = b"\xff\xd8\xff\xe0jpeg"
    doc, _ = rig._glb_chunks(coating.add_coatings(data, coatings, 0, lambda name, kind: jpeg if kind in coating.JPEG_KINDS else b"\x89PNG", rig._Embedder, rig._glb_chunks, rig._glb))
    ext = doc["materials"][0]["extensions"][coating.EXTENSION]
    mime = lambda t: doc["images"][doc["textures"][t]["source"]]["mimeType"]
    assert (mime(ext["textures"]["normal"]), mime(ext["textures"]["mask0"]), mime(ext["zones"][0]["normal"]), mime(ext["zones"][0]["gradient"])) == ("image/jpeg", "image/png", "image/jpeg", "image/png")


def test_a_material_that_cannot_be_read_is_drawn_baked_not_a_failed_render(capsys):
    broken = material("odd")
    swatch_node = broken.node_tree.nodes[1].inputs.get("Zone 1 Gradient Out").links[0].from_node
    # A swatch whose scale is plugged in rather than set: no value of its own to read
    swatch_node.inputs.remove(swatch_node.inputs.get("Base-Scale_X"))
    no_grime = material("variant")
    no_grime.node_tree.nodes[1].inputs.remove(no_grime.node_tree.nodes[1].inputs.get("Grime Amount"))
    table = coating.Table()

    assert [table.index(broken), table.index(no_grime), table.index(material("fine"))] == [-1, -1, 0]
    assert "ISR_COATING_UNREADABLE odd" in capsys.readouterr().out


def test_the_uv_set_is_read_from_the_coated_meshes_alone():
    def mesh_with(names, coated):
        mats = [SimpleNamespace(name=coating.material_name("m", 0) if coated else "blade")]
        return SimpleNamespace(materials=mats, uv_layers=SimpleNamespace(find=lambda n: names.index(n) if n in names else -1))

    # A blade keeps all its game layers, UV0 second: it wears no coating, and says nothing
    assert coating.texcoord([mesh_with(("UV0", "bake"), True), mesh_with(("UV1", "UV0"), False)]) == 0
    assert coating.texcoord([mesh_with(("UV1", "UV0"), False)]) is None
