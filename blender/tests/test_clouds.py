"""The panning cloud shadows: where the picture lies over the world, and what a court's file carries of them."""
import json

import numpy
import pytest

import bitmap
import clouds
import dws
import environment_dump

# The Forge canvas's settings, as dws.read_dwsg gives them
SETTINGS = {
    "minimumStrength": 0.0, "gradient": 0.0, "maximumStrength": 1.0, "contrastFactor": 1.0, "contrastThreshold": 0.5,
    "opacity": 1.0, "scalar": 1.0, "tilt": 0.0, "windDirection": [0.0, 0.0, 0.0],
    "cascades": [
        {"scale": 0.0, "rangeStart": 0.0, "rangeEnd": 0.0, "windInfluence": 1.0, "offsetX": 500.0, "offsetY": 50.0, "texture": 11},
        {"scale": 5000.0, "rangeStart": 3000.0, "rangeEnd": 12000.0, "windInfluence": 2.0, "offsetX": 500.0, "offsetY": 50.0, "texture": 22},
        {"scale": 1200.0, "rangeStart": 0.0, "rangeEnd": 3750.0, "windInfluence": 1.0, "offsetX": 500.0, "offsetY": 50.0, "texture": 22},
        {"scale": 3500.0, "rangeStart": 2812.5, "rangeEnd": 4000.0, "windInfluence": 2.0, "offsetX": 500.0, "offsetY": 50.0, "texture": 22},
    ],
}
# The way to the test map's sun, 55 degrees up
SUN = (0.287, -0.497, 0.819)


def test_the_picture_is_laid_at_right_angles_to_the_way_to_the_sun():
    right, up = clouds.basis(SUN)

    # As the game's own code builds them for this sun (its matrix, times the cascade's 1200 units)
    assert right == pytest.approx((-0.9437, 0.0, 0.3307), abs=5e-4)
    assert up == pytest.approx((0.1644, 0.8678, 0.4691), abs=5e-4)
    way = numpy.array(SUN) / numpy.linalg.norm(SUN)
    assert numpy.dot(right, way) == pytest.approx(0, abs=1e-6) and numpy.dot(up, way) == pytest.approx(0, abs=1e-6)
    assert numpy.dot(right, up) == pytest.approx(0, abs=1e-6)
    # any length of the way; a tilt of 1 lays the picture flat on the ground
    assert clouds.basis([3 * c for c in SUN])[0] == pytest.approx(right)
    flat_right, flat_up = clouds.basis(SUN, 1.0)
    assert flat_right == pytest.approx((-1.0, 0.0, 0.0)) and flat_up == pytest.approx((0.0, 1.0, 0.0))


def test_a_place_is_under_the_picture_by_its_cascades_scale_from_the_pictures_corner():
    cascade = SETTINGS["cascades"][2]

    # The level's origin is on the corner (whole offsets); the court's floor, 50 units up, a little inside
    assert clouds.uv((0.0, 0.0, 0.0), SUN, cascade) == pytest.approx((500.0, 50.0))
    u, v = clouds.uv((0.0, 0.0, 50.0), SUN, cascade)
    assert (u - 500, v - 50) == pytest.approx((0.01378, 0.01955), abs=2e-5)


def test_a_sun_along_the_engines_y_or_no_direction_is_refused():
    with pytest.raises(ValueError):
        clouds.basis((0.0, 1.0, 0.0))
    with pytest.raises(ValueError):
        clouds.basis((0.0, 0.0, 0.0))


def test_describe_keeps_the_cascades_that_cover_something_nearest_first_and_each_picture_once(monkeypatch):
    seen = []

    def decode(tag, resources):
        seen.append(tag)
        picture = numpy.zeros((4, 4, 4), numpy.uint8)
        picture[..., :3] = 200
        return picture

    monkeypatch.setattr(bitmap, "decode", decode)

    entry = clouds.describe(SETTINGS, {22: (b"clouds", []), 11: (b"first", [])})

    assert [c["scale"] for c in entry["cascades"]] == [1200.0, 3500.0, 5000.0]
    assert all(c["picture"] == "22" and "texture" not in c for c in entry["cascades"])
    assert seen == [b"clouds"] and list(entry["pictures"]) == ["22"]
    assert entry["pictures"]["22"].startswith("data:image/png;base64,")
    assert (entry["maximumStrength"], entry["contrastThreshold"]) == pytest.approx((1, 0.5))
    assert (entry["wind"], entry["curve"]) == ([0.0, 0.0, 0.0], "srgb")


def test_describe_has_nothing_without_a_picture_it_can_read(monkeypatch):
    assert clouds.describe(SETTINGS, {}) is None

    def refuse(tag, resources):
        raise ValueError("format")

    monkeypatch.setattr(bitmap, "decode", refuse)
    assert clouds.describe(SETTINGS, {22: (b"clouds", [])}) is None


def test_environment_dump_writes_the_cloud_shadows_from_the_dwsg_and_the_probe_folder(tmp_path, monkeypatch):
    monkeypatch.setattr(environment_dump.hdrsky, "describe", lambda cube, picture=False: (None, {"sky": 1}))
    monkeypatch.setattr(environment_dump, "read_cube", lambda raw: numpy.zeros((6, 2, 2, 3)))
    monkeypatch.setattr(dws, "read_dwsg", lambda data: {"cloudShadows": SETTINGS})
    monkeypatch.setattr(bitmap, "decode", lambda tag, resources: numpy.full((4, 4, 4), len(resources), numpy.uint8))
    cube, folder = tmp_path / "cube.bin", tmp_path / "probe"
    cube.write_bytes(b"x")
    folder.mkdir()
    (folder / "dwsg_1.bin").write_bytes(b"dwsg")
    (folder / "bitm_22.bin").write_bytes(b"tag")
    (folder / "bitm_22_resource_3.bin").write_bytes(b"chunk")

    environment_dump.main(["environment_dump.py", str(cube), "7", str(tmp_path), "--dwsg", str(folder / "dwsg_1.bin")])

    written = json.loads((tmp_path / "environment" / "7.json").read_text())
    assert [c["scale"] for c in written["cloudShadows"]["cascades"]] == [1200.0, 3500.0, 5000.0]
    assert environment_dump.cloud_shadows(folder, None) is None


def test_the_dwsg_gives_the_shadow_settings_the_wind_and_the_cascades():
    from test_dws import tag
    import struct

    data = bytearray(tag())
    file = dws.TagFile(bytes(data))
    state = file.main()[1] + dws.GLOBAL_STATE
    struct.pack_into("<3f", data, state + dws.DYNAMIC_CLOUDS + dws.CLOUD_SHADOWS + 12, 1.0, 1.0, 0.5)

    read = dws.read_dwsg(bytes(data))["cloudShadows"]

    assert (read["maximumStrength"], read["contrastFactor"], read["contrastThreshold"]) == pytest.approx((1.0, 1.0, 0.5))
    assert read["windDirection"] == [0.0, 0.0, 0.0]
    # the test tag has no cascade block
    assert read["cascades"] == []
