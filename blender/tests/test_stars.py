import base64
import json

import numpy
import pytest

import bitmap
import environment_dump
import stars


def test_the_zenith_and_the_nadir_are_the_centres_of_the_two_discs():
    assert stars.dome_uv((0.0, 0.0, 1.0)) == pytest.approx(stars.DOME["upper"]["center"])
    assert stars.dome_uv((0.0, 0.0, -2.0)) == pytest.approx(stars.DOME["lower"]["center"])


def test_a_direction_above_the_split_is_on_the_upper_disc_stereographic_from_the_nadir():
    # 45 degrees up toward x: q = x / (1 + z) = tan(22.5 degrees)
    q = numpy.tan(numpy.radians(22.5))
    u, v = stars.dome_uv((1.0, 0.0, 1.0))
    assert (u, v) == pytest.approx((0.713813 + 0.176438 * q, 0.301376 + 0.242769 * q))
    # toward y the picture's v goes the other way
    assert stars.dome_uv((0.0, 1.0, 1.0)) == pytest.approx((0.713813 + 0.242769 * q, 0.301376 - 0.176438 * q))


def test_the_horizon_and_below_are_on_the_lower_disc_stereographic_from_the_zenith():
    # The horizon is under the split (z 0.0512): q = (1, 0)
    assert stars.dome_uv((3.0, 0.0, 0.0)) == pytest.approx((0.294825 - 0.164458, 0.705723 - 0.226285))
    # just under the split still the lower disc, just over it the upper
    under = stars.dome_uv((1.0, 0.0, 0.05))
    over = stars.dome_uv((1.0, 0.0, 0.0525))
    assert under[0] < 0.2 and over[0] > 0.8


def test_the_discs_keep_their_size_a_hemisphere_each():
    # A disc's radius at the horizon is its matrix's scale: about 0.30 and 0.28 of the picture
    for name, scale in (("upper", 0.30011), ("lower", 0.27973)):
        (a, b), (c, d) = stars.DOME[name]["matrix"]
        assert numpy.hypot(a, b) == pytest.approx(scale, abs=1e-4)
        assert numpy.hypot(c, d) == pytest.approx(scale, abs=1e-4)
        # the two rows are at right angles: the mapping keeps shapes
        assert a * c + b * d == pytest.approx(0.0, abs=1e-5)


def test_a_direction_without_a_length_is_refused():
    with pytest.raises(ValueError):
        stars.dome_uv((0.0, 0.0, 0.0))


def test_describe_gives_the_material_the_dome_and_both_pictures_at_their_own_size(monkeypatch):
    seen = []

    def decode(tag, resources):
        seen.append((tag, list(resources)))
        picture = numpy.zeros((1024, 1024, 4), numpy.uint8)
        picture[3, 5] = (200, 180, 160, 255)
        return picture

    monkeypatch.setattr(bitmap, "decode", decode)
    described = stars.describe({1258696670: (b"color", []), -1491683396: (b"twinkle", [b"chunk"])})

    assert seen == [(b"color", []), (b"twinkle", [b"chunk"])]
    assert (described["colorIntensity"], described["emissiveIntensity"], described["tiling"]) == (5.0, 0.86275, [8.0, 8.0])
    assert (described["blend"], described["curves"]) == ("additive", {"color": "srgb", "twinkle": "linear"})
    assert described["dome"] == stars.DOME
    for name in ("color", "twinkle"):
        png = base64.b64decode(described["pictures"][name].split(",", 1)[1])
        assert png[:8] == b"\x89PNG\r\n\x1a\n"
        # IHDR: the picture is not made smaller (a star is a texel or two)
        assert (int.from_bytes(png[16:20], "big"), int.from_bytes(png[20:24], "big")) == (1024, 1024)


def test_environment_dump_writes_the_stars_from_the_probe_folder(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(environment_dump.hdrsky, "describe", lambda cube, picture=False: (None, {"sky": 1}))
    monkeypatch.setattr(environment_dump, "read_cube", lambda raw: numpy.zeros((6, 2, 2, 3)))
    monkeypatch.setattr(bitmap, "decode", lambda tag, resources: numpy.full((4, 4, 4), len(resources), numpy.uint8))
    cube, folder = tmp_path / "cube.bin", tmp_path / "probe"
    cube.write_bytes(b"x")
    folder.mkdir()
    for tag_id in stars.BITMAPS.values():
        (folder / f"bitm_{tag_id}.bin").write_bytes(b"tag")
    (folder / "bitm_-1491683396_resource_7.bin").write_bytes(b"chunk")

    environment_dump.main(["environment_dump.py", str(cube), "7", str(tmp_path), "--stars", str(folder)])

    written = json.loads((tmp_path / "environment" / "7.json").read_text())
    assert written["stars"]["dome"]["split"] == pytest.approx(0.0512)
    assert set(written["stars"]["pictures"]) == {"color", "twinkle"}
    assert "stars" in capsys.readouterr().out


def engine(azimuth, elevation):
    a, e = numpy.radians(azimuth), numpy.radians(elevation)
    return (numpy.cos(e) * numpy.cos(a), numpy.cos(e) * numpy.sin(a), numpy.sin(e))


def test_the_nebulas_band_puts_a_direction_where_the_domes_mesh_does():
    # Measured on the mesh (a ray from the level's origin, the mesh's own UVs with v down the rows)
    for direction, uv in (((-90, 10), (0.686595, 0.507413)), ((180, 40), (0.418320, 0.485451)), ((120, 50), (0.283114, 0.397690))):
        assert stars.nebula_uv(engine(*direction)) == pytest.approx(uv, abs=5e-4)
    # any length of the direction
    assert stars.nebula_uv([3 * c for c in engine(-90, 10)]) == pytest.approx(stars.nebula_uv(engine(-90, 10)))


def test_the_band_does_not_reach_the_zenith_or_far_under_the_horizon():
    assert stars.nebula_uv((0.0, 0.0, 1.0)) is None
    assert stars.nebula_uv((0.0, 0.0, -1.0)) is None
    # toward the side its axis leans to it still shows under the horizon
    assert stars.nebula_uv(engine(-43, -5)) is not None
    with pytest.raises(ValueError):
        stars.nebula_uv((0.0, 0.0, 0.0))


def test_the_bands_rows_run_from_its_lowest_ring_to_its_highest():
    axis = numpy.array(stars.NEBULA_BAND["axis"])
    assert numpy.linalg.norm(axis) == pytest.approx(1, abs=1e-5)
    rings = stars.NEBULA_BAND["rings"]
    assert len(rings) == 13 and all(a[0] < b[0] for a, b in zip(rings, rings[1:]))
    # up a meridian of the band the picture's rows go from its bottom (v 1) toward its top (v 0), u unchanged
    side = numpy.array(stars.NEBULA_BAND["zero"])
    places = [stars.nebula_uv(numpy.cos(numpy.radians(t)) * side + numpy.sin(numpy.radians(t)) * axis) for t in (0, 20, 40)]
    assert places[0][1] > places[1][1] > places[2][1] and 0 < places[2][1] and places[0][1] < 1
    assert places[0][0] == pytest.approx(stars.NEBULA_BAND["uOffset"], abs=0.02)


def test_describe_nebula_gives_the_material_the_band_and_the_smaller_picture(monkeypatch):
    seen = []

    def decode(tag, resources, mip=0):
        seen.append((tag, list(resources), mip))
        return numpy.zeros((512, 2048, 4), numpy.uint8)

    monkeypatch.setattr(bitmap, "decode", decode)

    described = stars.describe_nebula(b"tag", [b"chunk"], 0.5)

    assert seen == [(b"tag", [b"chunk"], stars.NEBULA_MIP)]
    assert (described["nebulaIntensity"], described["colorIntensity"]) == pytest.approx((0.5, 1)) and described["curve"] == "srgb"
    assert described["band"] is stars.NEBULA_BAND
    png = base64.b64decode(described["picture"].split(",", 1)[1])
    assert (int.from_bytes(png[16:20], "big"), int.from_bytes(png[20:24], "big")) == (2048, 512)


def test_environment_dump_writes_the_nebula_when_the_probe_folder_holds_its_bitmap(tmp_path, monkeypatch):
    monkeypatch.setattr(environment_dump.hdrsky, "describe", lambda cube, picture=False: (None, {"sky": 1}))
    monkeypatch.setattr(environment_dump, "read_cube", lambda raw: numpy.zeros((6, 2, 2, 3)))
    monkeypatch.setattr(bitmap, "decode", lambda tag, resources, mip=0: numpy.full((4, 4, 4), mip, numpy.uint8))
    cube, folder = tmp_path / "cube.bin", tmp_path / "probe"
    cube.write_bytes(b"x")
    folder.mkdir()
    for tag_id in list(stars.BITMAPS.values()) + [stars.NEBULA_BITMAP]:
        (folder / f"bitm_{tag_id}.bin").write_bytes(b"tag")

    environment_dump.main(["environment_dump.py", str(cube), "7", str(tmp_path), "--stars", str(folder)])

    written = json.loads((tmp_path / "environment" / "7.json").read_text())
    assert written["nebula"]["band"]["uOffset"] == pytest.approx(0.5753)
    # no dws given: the level's nebula intensity is taken as 1
    assert written["nebula"]["nebulaIntensity"] == pytest.approx(1)
    assert environment_dump.nebula(tmp_path, 1.0) is None
