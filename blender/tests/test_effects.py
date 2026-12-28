import base64
import struct
from types import SimpleNamespace

import numpy
import pytest

import bitmap
import effects
import environment
import environment_dump
import forge


def placed(index, global_id=1694480405, position=(10.0, 20.0, 30.0), up=(0.0, 0.0, 1.0)):
    return SimpleNamespace(index=index, global_id=global_id, position=position, scale=(1.0, 1.0, 1.0),
                           rotation_forward=(1.0, 0.0, 0.0), rotation_up=up)


def test_each_effect_object_gives_its_marker_its_scale_and_its_colours():
    objects = [placed(0), placed(1, global_id=-106979345), placed(2, global_id=999)]
    settings = {0: {4: 55, 6: 47, 7: 6.0}, 1: {4: 5, 7: 3.5}}

    found = effects.placed(objects, settings, forge.to_viewer, forge.usable)

    assert [f["effect"] for f in found] == ["steamFalling", "splashes"]
    steam, splash = found
    # The marker 0.2 units up the object's up
    assert steam["position"] == pytest.approx(list(forge.to_viewer((10.0, 20.0, 30.2))), abs=1e-4)
    assert (steam["fxScale"], steam["primary"], steam["secondary"]) == (6.0, effects.FORGE_COLORS[55], effects.FORGE_COLORS[47])
    # The splash's colour from the map (a grey); its secondary the effect's default (white)
    assert (splash["fxScale"], splash["primary"], splash["secondary"]) == (3.5, effects.FORGE_COLORS[5], effects.FORGE_COLORS[0])


def test_an_effect_without_settings_takes_its_defaults_and_one_with_numbers_no_model_can_take_is_left_out():
    found = effects.placed([placed(0), placed(1, position=(float("nan"), 0.0, 0.0))], {0: {4: 12345, 7: -1}}, forge.to_viewer, forge.usable)

    assert len(found) == 1
    assert (found[0]["fxScale"], found[0]["primary"], found[0]["secondary"]) == (1.0, effects.FORGE_COLORS[55], effects.FORGE_COLORS[55])


def test_the_energy_stream_is_placed_with_its_scale_and_a_colour_the_table_lacks_is_none_not_another():
    # As the map places it: on its side (its up level), FX scale 5, colour indexes 7 (a grey) and 10 (black)
    stream = placed(0, global_id=-735518571, position=(-32.2, -35.4, 49.8), up=(0.5, -0.866027, 0.0))

    [found] = effects.placed([stream], {0: {4: 7, 6: 10, 7: 5.0}}, forge.to_viewer, forge.usable)

    assert (found["effect"], found["fxScale"]) == ("energyStream", 5.0)
    assert (found["primary"], found["secondary"]) == (effects.FORGE_COLORS[7], [0, 0, 0])
    # An index the table has no colour for: none, as its own default is none
    [odd] = effects.placed([stream], {0: {4: 7, 6: 12345}}, forge.to_viewer, forge.usable)
    assert odd["secondary"] is None
    # The marker 0.2 units along the object's up
    assert found["position"] == pytest.approx(list(forge.to_viewer((-32.2 + 0.1, -35.4 - 0.2 * 0.866027, 49.8))), abs=1e-3)
    # Without settings: no colour of its own the table names
    [bare] = effects.placed([stream], {}, forge.to_viewer, forge.usable)
    assert (bare["fxScale"], bare["primary"], bare["secondary"]) == (1.0, None, None)


def test_the_energy_stream_is_a_model_of_two_layers_with_the_numbers_of_its_tags():
    stream = effects.MODELS["energyStream"]

    # 7.5 units long (its y), 3 wide, shown to 200 units: the steam is dropped at 20
    size = [hi - lo for lo, hi in zip(stream["bounds"]["min"], stream["bounds"]["max"])]
    assert size == pytest.approx([0.7185, 7.5055, 2.9797], abs=1e-3)
    assert stream["lodDropDistance"] == pytest.approx(200.0)
    assert stream["lodDropDistance"] > effects.SYSTEMS["steamFalling"]["lodDropDistance"]
    assert [(layer["color"], layer["offset"][2], len(layer["pictures"])) for layer in stream["layers"]] == [("primary", -7.0, 6), ("secondary", -7.2, 6)]
    # The first layer's light: 250 until 0.796667 of the camera's range, down to 1 at its end (the segments meet)
    intensity = stream["layers"][0]["intensity"]
    hold, fall = intensity["segments"]
    assert (intensity["min"], intensity["max"], intensity["of"]) == (1.0, 250.0, "camera")
    assert fall[3] * hold[0] + fall[4] == pytest.approx(1.0, abs=1e-4) and fall[3] + fall[4] == pytest.approx(0.0, abs=1e-6)
    assert all(part["picture"] in range(6) for layer in stream["layers"] for part in layer["scroll"])


def bond(kind, value, field=0):
    """A value as Ekur's reader gives it: its field id, its type's name and its value (a struct's or a list's elements)."""
    return SimpleNamespace(id=field, type=SimpleNamespace(name=kind), value=value,
                           get_by_id=lambda key: next((e for e in value if e.id == key), None) if kind == "Struct" else None)


def fx_object(fields):
    """A map object whose #8/#25 is, as in the file, a list of one struct of FX properties."""
    properties = bond("Struct", [bond("Int32", v, k) if not isinstance(v, float) else bond("Float", v, k) for k, v in fields.items()])
    return bond("Struct", [bond("Struct", [bond("List", [properties], 25)], 8)])


def test_the_fx_settings_are_the_fields_of_the_one_struct_in_the_objects_list():
    stream = fx_object({0: 2, 3: 1, 4: 7, 6: 10, 7: 5.0})
    bare = bond("Struct", [bond("Struct", [], 8)])
    odd = bond("Struct", [bond("Struct", [bond("List", [], 25)], 8)])

    found = effects.settings_of([stream, bond("Struct", []), bare, odd, stream], environment.plain)

    assert found == {0: {0: 2, 3: 1, 4: 7, 6: 10, 7: 5.0}, 4: {0: 2, 3: 1, 4: 7, 6: 10, 7: 5.0}}
    # And placed takes them: the map's scale and colours, not the defaults
    item = placed(0, global_id=-735518571)
    [made] = effects.placed([item], found, forge.to_viewer, forge.usable)
    assert (made["fxScale"], made["primary"], made["secondary"]) == (5.0, effects.FORGE_COLORS[7], [0, 0, 0])


def test_frames_are_laid_out_as_one_picture_left_to_right_then_down():
    frames = [numpy.full((8, 8, 4), i * 10, numpy.uint8) for i in range(5)]

    sheet = bitmap.atlas(frames, 4, 2)

    assert sheet.shape == (12, 8, 4)
    assert (sheet[0, 0, 0], sheet[0, 4, 0], sheet[4, 0, 0], sheet[8, 0, 0]) == (0, 10, 20, 40)
    # The cell after the last frame is clear
    assert sheet[8, 4].tolist() == [0, 0, 0, 0]


def test_describe_gives_each_flipbook_as_a_grid_and_the_systems(monkeypatch):
    monkeypatch.setattr(bitmap, "decode_layers", lambda data: [numpy.zeros((512, 512, 4), numpy.uint8)] * (15 if data == b"steam" else 2))
    described = effects.describe({631483598: b"steam", 414382808: b"splash"}, 3.048)

    assert (described["pictures"]["steam"]["columns"], described["pictures"]["steam"]["rows"]) == (4, 4)
    assert (described["pictures"]["splash"]["columns"], described["pictures"]["splash"]["rows"]) == (2, 1)
    png = base64.b64decode(described["pictures"]["steam"]["uri"].split(",", 1)[1])
    assert png[:8] == b"\x89PNG\r\n\x1a\n"
    assert set(described["systems"]) == {"steamFalling", "splashes", "birds"} and described["unitMeters"] == pytest.approx(3.048)


def test_the_birds_are_placed_white_and_their_flipbook_is_left_out_when_the_probe_has_none(monkeypatch):
    [flock] = effects.placed([placed(0, global_id=-1542820153, position=(35.0, -20.0, 71.9))], {0: {0: 1, 3: 1}}, forge.to_viewer, forge.usable)
    assert (flock["effect"], flock["fxScale"], flock["primary"]) == ("birds", 1.0, effects.FORGE_COLORS[0])

    monkeypatch.setattr(bitmap, "decode_layers", lambda data: [numpy.zeros((256, 256, 4), numpy.uint8)] * 16)
    older = effects.describe({631483598: b"steam", 414382808: b"splash"}, 3.048)
    assert set(older["pictures"]) == {"steam", "splash"}
    newer = effects.describe({631483598: b"steam", 414382808: b"splash", 941494087: b"birds"}, 3.048)
    assert (newer["pictures"]["birds"]["columns"], newer["pictures"]["birds"]["rows"]) == (4, 4)


def test_every_effect_says_how_softly_it_meets_what_stands_behind_it():
    assert {name: system["depthFade"] for name, system in effects.SYSTEMS.items()} == {"steamFalling": 1.0, "splashes": 0.25, "birds": 0.25}
    assert effects.STREAM_MATERIAL["depthFadeRange"] == (27, 0, "f") and effects.STREAM_ROWS > 27
    assert effects.SYSTEMS["birds"]["exposureAmount"] == pytest.approx(0.3)


def test_a_probe_from_before_the_birds_still_gives_the_other_flipbooks(tmp_path):
    for tag_id in (631483598, 414382808):
        (tmp_path / f"bitm_{tag_id}.bin").write_bytes(b"tag")
    assert set(environment_dump.flipbook_tags(tmp_path)) == {631483598, 414382808}
    (tmp_path / "bitm_941494087.bin").write_bytes(b"birds")
    assert environment_dump.flipbook_tags(tmp_path)[941494087] == b"birds"


def test_a_bird_grows_from_nothing_and_shrinks_to_nothing_over_its_life():
    scale = effects.SYSTEMS["birds"]["scale"]
    [[_, c3, c2, c1, c0]] = scale["segments"]
    at = lambda age: c3 * age ** 3 + c2 * age ** 2 + c1 * age + c0

    assert at(0.0) == pytest.approx(0.0) and at(1.0) == pytest.approx(0.0, abs=1e-4) and at(0.5) == pytest.approx(3.0614, abs=1e-3)
    assert scale["clamp"] is False, "the function's flag does not clamp it: a bird is three times its scale's end half way"


def tag_file(blocks, structs, body, data_size):
    """A tag file as the dump tool's probe writes it: `blocks` [(size, section, offset)], `structs` the struct table's
    rows, `body` its data (section 1, `data_size` bytes, then section 2)."""
    header_size = 80 + len(blocks) * 16 + len(structs) * 32
    head = struct.pack("<4sIqq", b"ucsh", 27, 0, 0) + struct.pack("<IIIIIIIIIIII", 0, len(blocks), len(structs), 0, 0, 0, 0, 0,
                                                                   header_size, data_size, len(body) - data_size, 0) + bytes(8)
    table = b"".join(struct.pack("<IHHQ", size, 0, section, offset) for size, section, offset in blocks)
    table += b"".join(bytes(16) + struct.pack("<HHiiI", *s) for s in structs)
    return head + table + body


def prt3_tag(rows):
    """A prt3 with 100 bytes of tag data (all -1.0, -1.0, 2.0, 2.0: what a read at the section's wrong start finds) and
    its material constants in the resource section: `rows` {row: 16 bytes}."""
    constants = bytearray(effects.STREAM_ROWS * 16)
    for row, raw in rows.items():
        constants[row * 16:row * 16 + 16] = raw
    data = struct.pack("<4f", -1.0, -1.0, 2.0, 2.0) * 7
    return tag_file([(len(data), 1, 0), (len(constants), 2, 0)], [(0, 0, 0, -1, 0), (1, 0, 1, 0, 88)], data + bytes(constants), len(data))


def test_the_material_constants_are_read_from_the_resource_section_after_all_the_tag_data():
    tag = prt3_tag({5: struct.pack("<4f", 1.0, 1.0, 0.5, 0.0), 6: struct.pack("<4i", 1, 0, 7, 7), 8: struct.pack("<4f", 2.0, 1.5, 0.0, 0.0),
                    9: struct.pack("<4f", 0.1, 0.1, 0.15, 0.4), 13: struct.pack("<4f", 0.025, 0.08, 0.0, 0.0),
                    15: struct.pack("<4f", 1.0, -0.7, 0.0, 0.0), 25: struct.pack("<4i", 0, 0, 0, 1)})

    read = effects.material(tag)

    # Tex_01 (row 5), Texture_02 (8) and Tex_Alpha_02 (15) in the pictures' order; not the tag data's (-1, -1, 2, 2)
    assert read["transforms"][1] == pytest.approx([1.0, 1.0, 0.5, 0.0])
    assert read["transforms"][2] == pytest.approx([2.0, 1.5, 0.0, 0.0])
    assert read["transforms"][4] == pytest.approx([1.0, -0.7, 0.0, 0.0])
    constants = read["constants"]
    assert (constants["distortTex01"], constants["distortTex02"], constants["multiplyTexs"], constants["premultipliedAlpha"]) == (True, False, True, False)
    assert (constants["tex01DistMultiplier"], constants["tex01Pow"], constants["tex01Mult"]) == pytest.approx((0.1, 0.15, 0.4))
    assert (constants["distortionXStrength"], constants["yDistortionPower"]) == pytest.approx((0.025, 0.08))


def test_a_tag_without_material_constants_is_refused():
    data = bytes(64)
    with pytest.raises(ValueError):
        effects.material(tag_file([(len(data), 1, 0)], [(0, 0, 0, -1, 0)], data, len(data)))
    with pytest.raises(ValueError):
        effects.material(prt3_tag({})[:-16])


def pmdf_tag(positions, uvs, bounds, uv_bounds):
    """A pmdf: the main struct, its compression block on field 80, then the position and texcoord buffers as resource
    blocks."""
    main = bytes(96)
    compression = struct.pack("<HH", 3, 0) + struct.pack("<6f", *bounds) + struct.pack("<4f", *uv_bounds) + bytes(40)
    first = b"".join(struct.pack("<4H", *p, 0) for p in positions)
    second = b"".join(struct.pack("<2H", *uv) for uv in uvs)
    data = main + compression
    blocks = [(len(main), 1, 0), (len(compression), 1, len(main)), (len(first), 2, 0), (len(second), 2, len(first))]
    return tag_file(blocks, [(0, 0, 0, -1, 0), (1, 0, 1, 0, effects.PMDF_COMPRESSION)], data + first + second, len(data))


def test_the_model_is_its_compressed_vertices_joined_and_indexed_with_its_bounds():
    # Two triangles sharing an edge: six vertices in the tag, four different ones
    corners = [(0, 0, 0), (65535, 0, 0), (65535, 65535, 0), (0, 65535, 65535)]
    uvs = [(0, 0), (65535, 0), (65535, 65535), (0, 65535)]
    order = [0, 1, 2, 0, 2, 3]
    tag = pmdf_tag([corners[i] for i in order], [uvs[i] for i in order], (-0.5, 0.5, -1.0, 7.0, -1.5, 1.5), (0.0, 1.0, 0.25, 1.0))

    mesh = effects.model(tag)

    assert mesh["vertices"] == 4
    assert (mesh["bounds"], mesh["uvBounds"]) == ({"min": [-0.5, -1.0, -1.5], "max": [0.5, 7.0, 1.5]}, {"min": [0.0, 0.25], "max": [1.0, 1.0]})
    positions = numpy.frombuffer(base64.b64decode(mesh["positions"]), "<u2").reshape(-1, 3)
    texcoords = numpy.frombuffer(base64.b64decode(mesh["uvs"]), "<u2").reshape(-1, 2)
    indices = numpy.frombuffer(base64.b64decode(mesh["indices"]), "<u2")
    # Indexed, the triangles are the tag's own, vertex by vertex
    assert [tuple(positions[i]) for i in indices] == [corners[i] for i in order]
    assert [tuple(texcoords[i]) for i in indices] == [uvs[i] for i in order]


def test_a_model_that_is_not_a_compressed_triangle_list_is_refused():
    with pytest.raises(ValueError):
        effects.model(pmdf_tag([(0, 0, 0)] * 2, [(0, 0)] * 2, (0, 1, 0, 1, 0, 1), (0, 1, 0, 1)))
    data = bytes(96)
    with pytest.raises(ValueError):
        effects.model(tag_file([(len(data), 1, 0)], [(0, 0, 0, -1, 0)], data, len(data)))


def stream_tags():
    corners = [(0, 0, 0), (65535, 0, 0), (65535, 65535, 0)]
    stream = effects.MODELS["energyStream"]
    return {"model": pmdf_tag(corners, [(0, 0)] * 3, (0, 1, 0, 1, 0, 1), (0, 1, 0, 1)),
            "layers": {layer["prt3"]: prt3_tag({9: struct.pack("<4f", 0.1 * (i + 1), 0, 0, 0)}) for i, layer in enumerate(stream["layers"])},
            "bitmaps": {tag_id: (b"big" if tag_id == -1239267157 else b"small", []) for tag_id in effects.stream_bitmaps()}}


def test_the_stream_is_described_with_its_model_materials_and_pictures_and_none_twice(monkeypatch):
    monkeypatch.setattr(bitmap, "decode_layers", lambda data: [numpy.zeros((512, 512, 4), numpy.uint8)])
    monkeypatch.setattr(bitmap, "decode", lambda data, resources: numpy.zeros((1024, 2048, 4) if data == b"big" else (256, 256, 4), numpy.uint8))
    monkeypatch.setattr(bitmap, "curve", lambda data: "srgb")

    described = effects.describe({631483598: b"steam", 414382808: b"splash"}, 3.048, stream_tags())

    stream = described["models"]["energyStream"]
    assert stream["mesh"]["vertices"] == 3
    assert [layer["material"]["constants"]["tex01DistMultiplier"] for layer in stream["layers"]] == pytest.approx([0.1, 0.2])
    # The distortion map and the ball's layer are the beam's pictures already: named there, not written again
    assert stream["beamPictures"] == {"1743576194": "distortion", "-72222524": "ballLayer"}
    assert set(described["modelPictures"]) == {"2085518271", "-1466678930", "226144825", "-1239267157", "-525236736"}
    # Every picture's curve: its tag's, and the beam's two as their tags say
    assert stream["pictureCurves"] == {"1743576194": "linear", "-72222524": "srgb", "2085518271": "srgb", "-1466678930": "srgb",
                                       "226144825": "srgb", "-1239267157": "srgb", "-525236736": "srgb"}
    # A big picture is kept at the beam's side: 2048 x 1024 -> 512 x 256
    png = base64.b64decode(described["modelPictures"]["-1239267157"].split(",", 1)[1])
    assert struct.unpack(">II", png[16:24]) == (512, 256)
    # The table itself keeps the numbers only
    assert "mesh" not in effects.MODELS["energyStream"] and "material" not in effects.MODELS["energyStream"]["layers"][0]


def test_without_the_streams_tags_the_effects_are_its_numbers_only(monkeypatch):
    monkeypatch.setattr(bitmap, "decode_layers", lambda data: [numpy.zeros((512, 512, 4), numpy.uint8)])

    described = effects.describe({631483598: b"steam", 414382808: b"splash"}, 3.048)

    assert described["modelPictures"] == {} and "mesh" not in described["models"]["energyStream"]


def test_the_streams_tags_come_from_the_probe_folder_when_it_has_the_model(tmp_path):
    assert environment_dump.stream_tags(tmp_path) is None
    (tmp_path / "pmdf_279794466.bin").write_bytes(b"model")
    for prt3 in (255473252, -1819255022):
        (tmp_path / f"prt3_{prt3}.bin").write_bytes(b"layer")
    for tag_id in (2085518271, -1466678930, 226144825, -1239267157, -525236736):
        (tmp_path / f"bitm_{tag_id}.bin").write_bytes(b"tag")
    (tmp_path / "bitm_226144825_resource_7.bin").write_bytes(b"chunk")

    found = environment_dump.stream_tags(tmp_path)

    assert (found["model"], found["layers"]) == (b"model", {255473252: b"layer", -1819255022: b"layer"})
    # The beam's own pictures are not asked for again
    assert set(found["bitmaps"]) == {2085518271, -1466678930, 226144825, -1239267157, -525236736}
    assert found["bitmaps"][226144825] == (b"tag", [b"chunk"])


def blast_model():
    """The blast's model tag: a pmdf with a third buffer, its normals (10 bits each of x, y and z)."""
    corners, uvs = [(0, 0, 0), (65535, 0, 32768), (0, 65535, 65535)], [(0, 0), (65535, 0), (0, 65535)]
    compression = struct.pack("<HH", 3, 0) + struct.pack("<10f", -1, 1, 0, 2, -0.5, 0.5, 0, 1, 0, 1) + bytes(40)
    first = b"".join(struct.pack("<4H", *p, 0) for p in corners)
    second = b"".join(struct.pack("<2H", *uv) for uv in uvs)
    third = struct.pack("<3I", 1023 << 20 | 512 << 10 | 512, 512 << 20 | 512 << 10 | 1023, 512 << 20 | 512 << 10)
    data = bytes(96) + compression
    blocks = [(96, 1, 0), (len(compression), 1, 96), (len(first), 2, 0), (len(second), 2, len(first)), (len(third), 2, len(first) + len(second))]
    return tag_file(blocks, [(0, 0, 0, -1, 0), (1, 0, 1, 0, effects.PMDF_COMPRESSION)], data + first + second + third, len(data))


def test_the_hammers_blast_is_described_with_its_sheet_and_pictures(monkeypatch):
    monkeypatch.setattr(bitmap, "decode_layers", lambda data: [numpy.zeros((512, 512, 4), numpy.uint8)])
    monkeypatch.setattr(bitmap, "decode", lambda data, resources: numpy.zeros((1024, 1024, 4) if data == b"big" else (256, 256, 4), numpy.uint8))
    ids = effects.MODELS["hammerBlast"]["pictures"].values()
    blast = {"model": blast_model(), "bitmaps": {tag_id: (b"big" if tag_id == 1922547406 else b"small", []) for tag_id in ids}}

    described = effects.describe({631483598: b"steam", 414382808: b"splash"}, 3.048, None, blast)

    mesh = described["models"]["hammerBlast"]["mesh"]
    assert mesh["positions"] == pytest.approx([-1, 0, -0.5, 1, 0, 0, -1, 2, 0.5], abs=1e-4)
    assert mesh["uvs"] == [0, 0, 1, 0, 0, 1]
    assert mesh["normals"] == pytest.approx([0, 0, 1, 1, 0, 0, -1, 0, 0], abs=2e-3)
    assert set(described["modelPictures"]) == {str(i) for i in ids}
    png = base64.b64decode(described["modelPictures"]["1922547406"].split(",", 1)[1])
    assert struct.unpack(">II", png[16:24]) == (512, 512)
    # The table keeps the numbers only
    assert "mesh" not in effects.MODELS["hammerBlast"]


def test_a_blast_model_without_normals_is_refused():
    with pytest.raises(ValueError):
        effects.describe_blast({"model": pmdf_tag([(0, 0, 0)] * 3, [(0, 0)] * 3, (0, 1, 0, 1, 0, 1), (0, 1, 0, 1)), "bitmaps": {}})


def test_the_blasts_tags_come_from_the_probe_folder_when_it_has_the_model(tmp_path):
    assert environment_dump.blast_tags(tmp_path) is None
    (tmp_path / "pmdf_-1177732635.bin").write_bytes(b"model")
    for tag_id in effects.MODELS["hammerBlast"]["pictures"].values():
        (tmp_path / f"bitm_{tag_id}.bin").write_bytes(b"tag")
    (tmp_path / "bitm_1922547406_resource_3.bin").write_bytes(b"chunk")

    found = environment_dump.blast_tags(tmp_path)

    assert found["model"] == b"model"
    assert found["bitmaps"][1922547406] == (b"tag", [b"chunk"])


def test_the_goals_explosion_is_described_with_its_flipbooks_laid_out(monkeypatch):
    monkeypatch.setattr(bitmap, "decode_layers", lambda data: [numpy.zeros((512, 512, 4) if data == b"fire" else (64, 64, 4), numpy.uint8)] * (20 if data == b"fire" else 15))
    monkeypatch.setattr(bitmap, "decode", lambda data, resources: numpy.zeros((128, 64, 4), numpy.uint8))
    ids = effects.goal_bitmaps()
    # The fire's flipbook in 5 columns, how its frames move in 4, its colors a picture of its own
    assert (ids[-489437364], ids[1431440175], ids[1553981230], len(ids)) == (5, 4, None, 18)

    pictures = effects.describe({}, 3.048, goal={tag_id: (b"fire" if tag_id == -489437364 else b"other", []) for tag_id in ids})["modelPictures"]

    def size(tag_id):
        return struct.unpack(">II", base64.b64decode(pictures[str(tag_id)].split(",", 1)[1])[16:24])

    assert set(pictures) == {str(tag_id) for tag_id in ids}
    assert (size(-489437364), size(1431440175), size(1553981230)) == ((1280, 1024), (256, 256), (64, 128))


def test_the_goals_explosion_names_its_curves_and_pictures_whole():
    goal = effects.MODELS["goalExplosion"]

    assert len(goal["systems"]) == 10 and goal["gravity"] == effects.GRAVITY
    for system in goal["systems"]:
        assert (system["pictures"]["flow"] is not None) == (system["sheet"][2] > 1)
        assert system["sheet"][0] * system["sheet"][1] >= system["sheet"][2]
    # Whole near by, then in two versions with fewer layers, then not at all
    layers = [sum(first <= n <= last for first, last in (system["versions"] for system in goal["systems"])) for n in range(3)]
    assert (goal["versions"], layers) == ([0, 20, 40, 120], [9, 7, 3])
    assert (goal["screen"]["blur"], goal["screen"]["replace"], goal["shake"]["amount"]) == (0.7, 0.5, 0.01)


def test_the_goals_tags_come_from_the_probe_folder_when_it_has_every_one(tmp_path):
    ids = list(effects.goal_bitmaps())
    for tag_id in ids[1:]:
        (tmp_path / f"bitm_{tag_id}.bin").write_bytes(b"tag")
    assert environment_dump.goal_tags(tmp_path) is None
    (tmp_path / f"bitm_{ids[0]}.bin").write_bytes(b"first")

    found = environment_dump.goal_tags(tmp_path)

    assert set(found) == set(ids) and found[ids[0]] == (b"first", [])
