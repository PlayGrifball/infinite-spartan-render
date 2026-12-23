"""The sky a light-probe cube gives: where its faces look, where the sun is, and the picture."""
import json
import struct

import numpy
import pytest

import environment
import hdrsky


def cube(size=8, fill=None):
    faces = numpy.zeros((6, size, size, 3))
    for index, colour in (fill or {}).items():
        faces[index] = colour
    return faces


def test_the_cube_faces_are_those_of_the_engines_axes_in_direct3d_order():
    directions = numpy.array([[1, 0, 0], [-1, 0, 0], [0, 1, 0], [0, -1, 0], [0, 0, 1], [0, 0, -1]], dtype=float)

    face, u, v = hdrsky.face_and_uv(directions)

    assert face.tolist() == [0, 1, 2, 3, 4, 5]
    assert numpy.allclose(u, 0.5) and numpy.allclose(v, 0.5), "the middle of each face"


def test_engine_and_scene_directions_turn_into_each_other():
    engine = numpy.array([[1.0, 0.0, 0.0], [0.0, 1.0, 0.0], [0.0, 0.0, 1.0]])

    scene = hdrsky.to_scene(engine)

    assert scene.tolist() == [[0, 0, -1], [-1, 0, 0], [0, 1, 0]], "an engine point (x, y, z) is (-y, z, -x) in the file"
    assert numpy.allclose(hdrsky.to_engine(scene), engine)


def test_up_in_the_picture_is_the_cubes_up_face_and_down_its_down_face():
    faces = cube(fill={4: (1, 0, 0), 5: (0, 0, 1)})

    picture = hdrsky.equirect(faces, 64, 32)

    assert numpy.allclose(picture[0, 10], (1, 0, 0)) and numpy.allclose(picture[-1, 10], (0, 0, 1))


def test_the_sun_is_the_brightest_place_above_the_ground_and_points_from_the_scene_to_it():
    picture = numpy.full((64, 128, 3), 0.1)
    directions = hdrsky.equirect_directions(128, 64)
    wanted = numpy.array([0.6, 0.64, 0.48])
    wanted /= numpy.linalg.norm(wanted)
    near = directions @ wanted > numpy.cos(numpy.radians(2))
    picture[near] = (50.0, 25.0, 5.0)
    picture[directions[..., 1] < -0.5] = 500.0, 500.0, 500.0  # a bright ground does not count

    direction, colour, brightness = hdrsky.sun(picture)

    assert numpy.dot(direction, wanted) > 0.99
    assert colour.tolist() == pytest.approx([1.0, 0.5, 0.1], abs=0.01)
    assert brightness == pytest.approx(0.2126 * 50 + 0.7152 * 25 + 0.0722 * 5, rel=0.01)


def test_a_picture_is_stored_scaled_and_in_srgb_and_a_png_reads_back_as_the_same_pixels():
    linear = numpy.array([[[0.0, hdrsky.PICTURE_SCALE, hdrsky.PICTURE_SCALE * 2]]])

    pixels = hdrsky.to_srgb8(linear)
    png = hdrsky.encode_png(numpy.repeat(pixels, 2, axis=0))

    assert pixels.tolist() == [[[0, 255, 255]]]
    assert png[:8] == b"\x89PNG\r\n\x1a\n"
    width, height = struct.unpack(">II", png[16:24])
    assert (width, height) == (1, 2)


def test_describe_gives_colours_and_a_sun_for_a_cube_with_a_sky_and_a_ground():
    faces = cube(16, fill={4: (0.2, 0.3, 0.8), 5: (0.1, 0.05, 0.02)})
    faces[0, :6, :6] = (80.0, 60.0, 10.0)

    png, described = hdrsky.describe(faces, 128, 64)
    picture, with_picture = hdrsky.describe(faces, 128, 64, picture=True)

    assert png is None and "equirect" not in described["sky"], "the picture is only made when asked for"
    assert picture.startswith(b"\x89PNG") and with_picture["sky"]["equirect"]["scale"] == hdrsky.PICTURE_SCALE
    assert described["source"] == "level-template-probe"
    assert described["sky"]["zenith"] == pytest.approx([0.2, 0.3, 0.8], abs=0.01)
    assert described["sun"]["intensity"] > 50
    assert max(described["sun"]["color"]) == pytest.approx(1.0)
    assert set(described) == {"sky", "sun", "ambient", "source"}
    json.dumps(described)


def test_the_environment_kept_for_a_level_is_read_with_its_picture_and_none_is_nothing(tmp_path):
    folder = tmp_path / "environment"
    folder.mkdir()
    (folder / "7.json").write_text(json.dumps({"sky": {"zenith": [0, 0, 1], "equirect": {"scale": 4.0}}}))
    (folder / "7.png").write_bytes(b"png")

    read = environment.read_environment(tmp_path, 7)

    assert read["sky"]["equirect"]["uri"] == "data:image/png;base64,cG5n"
    assert environment.read_environment(tmp_path, 8) is None
    (folder / "9.json").write_text("not json")
    assert environment.read_environment(tmp_path, 9) is None
    (folder / "10.json").write_text("[1]")
    assert environment.read_environment(tmp_path, 10) is None


def test_the_maps_light_probe_spacing_is_added_under_its_own_name_and_never_as_a_time_of_day():
    base = {"sun": {}}

    # the map's field 46 is m_automaticLightProbesSpacing (the game's own name for it): 13.5 is a distance, not an hour
    assert environment.with_map(base, 13.5)["automaticLightProbesSpacing"] == pytest.approx(13.5)
    assert environment.with_map(base, 99)["automaticLightProbesSpacing"] == pytest.approx(99), "a spacing has no 24 hour limit"
    for spacing in (None, True, -1, 0, float("nan"), float("inf"), "13.5"):
        assert "automaticLightProbesSpacing" not in environment.with_map(base, spacing)
    for spacing in (13.5, 99, None):
        assert "timeOfDay" not in environment.with_map(base, spacing), "no map setting is a time of day"
    assert environment.with_map(None, 13.5) is None
    assert "automaticLightProbesSpacing" not in base, "the kept environment is not changed"


class Bond:
    """A Bond value as Ekur's madeleine reader gives one: an id, a type (by name) and a value."""

    def __init__(self, id_, kind, value):
        self.id, self.value = id_, value
        self.type = type("T", (), {"name": kind})()


# The test map's #1/#39 (b529f70d), as far as these fields go
LIGHTING = Bond(39, "Struct", [
    Bond(0, "Float", 5.0), Bond(1, "Int32", 103), Bond(2, "Struct", [Bond(0, "Float", 210.0), Bond(1, "Float", 35.0)]),
    Bond(3, "Float", 0.5), Bond(5, "Float", 100.0), Bond(9, "Struct", [Bond(1, "Float", 90.0)]), Bond(10, "Float", 1.0),
    Bond(11, "Set", [Bond(0, "Int32", 0), Bond(0, "Int32", 1)]), Bond(16, "Float", 25.0), Bond(17, "Float", 100.0),
    Bond(18, "Int32", 1), Bond(23, "Float", 100.0), Bond(24, "Float", 15.0), Bond(27, "Float", 4.0), Bond(14, "Float", 0.1),
    Bond(31, "Float", 5.0), Bond(32, "Float", 300.0), Bond(34, "Float", 1500.0), Bond(38, "Float", 0.5)])


def test_the_maps_light_and_atmosphere_settings_are_named_and_kept_whole():
    sky = environment.with_map({"sun": {}}, 13.5, environment.plain(LIGHTING))["mapLighting"]

    assert (sky["sunIntensity"], sky["sunColorIndex"], sky["sunDirection"]) == (5.0, 103.0, {"yaw": 210.0, "pitch": 35.0})
    assert sky["windDirection"] == {"yaw": None, "pitch": 90.0}, "a field the map leaves out is None"
    assert sky["skyRendering"] == {"rayleighScale": 100.0, "mieScale": 15.0, "rayleighTintStrength": 4.0, "mieTintStrength": None}
    assert sky["volumetricFog"] == {"density": pytest.approx(0.1), "nearRange": 25.0, "farRange": 100.0}, "#16 and #17 are the fog's, not the sky's"
    assert sky["sunColorPalette"] == pytest.approx(1.0)
    assert (sky["atmosphericFog"]["offset"], sky["atmosphericFog"]["depthScale"], sky["atmosphericFog"]["intensity"]) == (5.0, 1500.0, None)
    assert sky["fields"]["11"] == [0, 1], "every field as the file has it, those not named too"


def test_a_map_without_light_settings_keeps_the_levels_sky():
    assert "mapLighting" not in environment.with_map({"sun": {}}, 13.5, None)
    assert environment.plain(None) is None


def glb(document, binary=b"\x01\x02\x03\x04"):
    body = json.dumps(document).encode()
    body += b" " * (-len(body) % 4)
    chunks = struct.pack("<II", len(body), environment.JSON_CHUNK) + body + struct.pack("<II", len(binary), environment.BINARY_CHUNK) + binary
    return struct.pack("<4sII", b"glTF", 2, 12 + len(chunks)) + chunks


def test_extras_go_into_the_scene_and_nothing_else_of_the_file_changes():
    original = glb({"asset": {"version": "2.0"}, "scenes": [{"nodes": [0]}], "scene": 0})

    changed = environment.add_scene_extras(original, {"environment": {"sun": {"intensity": 3}}})

    magic, version, total = struct.unpack_from("<4sII", changed, 0)
    assert (magic, version, total) == (b"glTF", 2, len(changed)) and len(changed) % 4 == 0
    length, kind = struct.unpack_from("<II", changed, 12)
    document = json.loads(changed[20:20 + length])
    assert document["scenes"][0]["extras"] == {"environment": {"sun": {"intensity": 3}}}
    assert document["scenes"][0]["nodes"] == [0]
    assert changed[20 + length:] == original[original.index(struct.pack("<I", environment.BINARY_CHUNK)) - 4:]


def test_a_file_that_is_no_glb_is_refused():
    with pytest.raises(ValueError):
        environment.add_scene_extras(b"RIFF" + bytes(30), {})
