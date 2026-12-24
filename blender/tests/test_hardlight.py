from pathlib import Path

import forge
import hardlight
import rig


def probed(missing=None):
    """A hard light panel's probed material: every field of the buffer numbered by its float's place, every picture."""
    constants = tuple(float(i) for i in range(130))
    textures = {offset: f"b{slot}" for slot, offset in forge.HARD_LIGHT_TEXTURES if slot != missing}
    return forge.Probed(forge.BRIDGE_SHADER, constants, textures)


def test_a_face_takes_the_two_scales_it_spans_as_the_shader_picks_them():
    scale = (2.0, 3.0, 5.0)
    assert hardlight.face_scale((1.0, 0.0, 0.0), scale) == (3.0, 5.0), "facing x: y and z"
    assert hardlight.face_scale((0.0, -1.0, 0.0), scale) == (2.0, 5.0), "facing y: x and z"
    assert hardlight.face_scale((0.0, 0.0, 1.0), scale) == (2.0, 3.0), "facing z: x and y"
    # The normal is weighed by the scales: 0.6 / 2 against 0.8 / 5 points along x
    assert hardlight.face_scale((0.6, 0.0, 0.8), scale) == (3.0, 5.0)


def test_the_scales_are_stored_so_the_exporters_v_flip_gives_them_back():
    stored = hardlight.scale_uv((2.5, 3.0))
    assert (stored[0], 1.0 - stored[1]) == (2.5, 3.0)


def test_a_panel_reads_every_field_by_its_offset_and_its_pictures():
    light = forge.hard_light(probed(), lambda bitmap: Path(f"/data/probe/bitmaps/{bitmap}_0.png"))

    values = dict(light.values)
    assert values["Color_Emissive"] == (12.0, 13.0, 14.0), "byte 48: the 13th float, three of them"
    assert values["Global_Opacity"] == (114.0,)
    assert values["Pattern_Tile"] == (84.0, 85.0)
    assert dict(light.textures)["pattern"] == "/data/probe/bitmaps/bpattern_0.png"
    assert len(light.values) == len(forge.HARD_LIGHT_FIELDS)


def test_a_panel_missing_a_picture_or_a_field_has_no_hard_light():
    picture = lambda bitmap: None if bitmap is None else Path(f"{bitmap}.png")
    assert forge.hard_light(probed(missing="border"), picture) is None
    short = probed()._replace(constants=tuple(range(100)))
    assert forge.hard_light(short, picture) is None
    assert forge.hard_light(probed(), lambda bitmap: None) is None


def test_a_hard_lights_material_is_named_for_it():
    name = forge.hard_light_name("court-0060c6-r80-m00-e0060c6-a15", 2)
    assert forge.hard_light_of(name) == 2
    assert forge.hard_light_of("court-0060c6-r80-m00") is None
    assert forge.hard_light_of(None) is None


def glb_with(materials):
    doc = {"asset": {"version": "2.0"}, "materials": materials, "buffers": [{"byteLength": 4}], "bufferViews": [], "images": [], "textures": []}
    return rig._glb(doc, b"\0\0\0\0")


def light():
    return forge.HardLight((("Global_Opacity", (0.8,)), ("Pattern_Tile", (2.0, 4.0))), (("pattern", "/p/a.png"), ("energy", "/p/b.png")))


def test_the_glb_gets_the_extension_on_each_hard_lights_material_with_its_sets_values_and_pictures():
    asked = []

    def png(path, slot):
        asked.append((path, slot))
        return b"\x89PNG" + path.encode()

    data = glb_with([{"name": "flat"}, {"name": forge.hard_light_name("flat", 0)}])
    doc, _ = rig._glb_chunks(hardlight.add_hard_lights(data, [light()], {"hardLight": [0, 1, 2]}, png, rig._Embedder, rig._glb_chunks, rig._glb))

    assert hardlight.EXTENSION in doc["extensionsUsed"]
    assert "extensions" not in doc["materials"][0]
    ext = doc["materials"][1]["extensions"][hardlight.EXTENSION]
    assert (ext["shader"], ext["texCoord"], ext["texCoord1"], ext["scaleTexCoord"]) == ("hardLight", 0, 1, 2)
    assert ext["values"] == {"Global_Opacity": [0.8], "Pattern_Tile": [2.0, 4.0]}
    assert set(ext["textures"]) == {"pattern", "energy"}
    assert sorted(asked) == [("/p/a.png", "pattern"), ("/p/b.png", "energy")]


def test_without_its_sets_or_a_picture_the_panel_stays_flat():
    data = glb_with([{"name": forge.hard_light_name("flat", 0)}])
    assert hardlight.add_hard_lights(data, [light()], None, lambda *a: b"x", rig._Embedder, rig._glb_chunks, rig._glb) == data
    assert hardlight.add_hard_lights(data, [light()], {"hardLight": [0, None, 2]}, lambda *a: b"x", rig._Embedder, rig._glb_chunks, rig._glb) == data
    assert hardlight.add_hard_lights(data, [light()], {"lightBeam": [0, 0, 0]}, lambda *a: b"x", rig._Embedder, rig._glb_chunks, rig._glb) == data, "its shader's sets"
    assert hardlight.add_hard_lights(data, [light()], {"hardLight": [0, 1, 2]}, lambda *a: None, rig._Embedder, rig._glb_chunks, rig._glb) == data


def test_a_pane_of_glass_gets_an_extension_of_its_own_with_its_opacity_picture():
    pane = forge.HardLight((), ((forge.GLASS_OPACITY, "/p/glass.png"),), forge.GLASS_LAYER)
    data = glb_with([{"name": forge.hard_light_name("flat", 0)}, {"name": forge.hard_light_name("glass", 1)}])
    sets = {"hardLight": [0, 1, 2], forge.GLASS_LAYER: [0, 0, 0]}
    doc, _ = rig._glb_chunks(hardlight.add_hard_lights(data, [light(), pane], sets, lambda path, slot: b"\x89PNG" + path.encode(), rig._Embedder, rig._glb_chunks, rig._glb))

    assert set(doc["extensionsUsed"]) >= {hardlight.EXTENSION, hardlight.GLASS_EXTENSION}
    own = doc["materials"][1]["extensions"]
    assert list(own) == [hardlight.GLASS_EXTENSION], "a viewer of hard lights leaves it alone"
    assert own[hardlight.GLASS_EXTENSION] == {"texCoord": 0, "textures": {forge.GLASS_OPACITY: own[hardlight.GLASS_EXTENSION]["textures"][forge.GLASS_OPACITY]}}
    # No mesh shows the pane with its coordinates, or its picture cannot be read: the pane keeps its one opacity
    for lacking, picture in (({"hardLight": [0, 1, 2]}, b"x"), ({**sets, forge.GLASS_LAYER: [None] * 3}, b"x"), (sets, None)):
        doc, _ = rig._glb_chunks(hardlight.add_hard_lights(data, [light(), pane], lacking, lambda path, slot, picture=picture: picture, rig._Embedder, rig._glb_chunks, rig._glb))
        assert "extensions" not in doc["materials"][1] and hardlight.GLASS_EXTENSION not in doc.get("extensionsUsed", [])
