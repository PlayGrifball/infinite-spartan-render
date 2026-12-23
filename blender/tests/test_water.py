import base64

import pytest

import forge
import water


def lake(pictures=(("normal1", "/data/a.png"), ("caustics", "/data/c.png"))):
    return forge.Water((("fog_cloudiness", (0.4,)), ("fog_color_top", (0.7, 0.8, 0.5))), pictures)


def test_the_environment_lists_each_water_material_with_its_fields_and_pictures(capsys):
    described = water.describe({"court-070a0a-r04-m00-p0": lake()}, lambda path, slot: f"{slot}:{path}".encode())

    assert described["unitMeters"] == pytest.approx(3.048) and described["curves"] == water.CURVES
    surface, = described["surfaces"]
    assert surface["material"] == "court-070a0a-r04-m00-p0"
    assert surface["values"] == {"fog_cloudiness": [0.4], "fog_color_top": [0.7, 0.8, 0.5]}
    assert surface["pictures"]["caustics"] == "data:image/png;base64," + base64.b64encode(b"caustics:/data/c.png").decode()
    assert capsys.readouterr().out == ""


def test_a_water_whose_picture_cannot_be_read_is_left_out_and_said(capsys):
    assert water.describe({"lake": lake()}, lambda path, slot: None if slot == "caustics" else b"png") is None
    assert capsys.readouterr().out == "ISR_WATER_PICTURE_MISSING lake\n"
    assert water.describe({}, lambda path, slot: b"png") is None


def test_every_picture_of_the_shader_has_a_size_and_a_curve():
    slots = {slot for slot, _ in forge.WATER_TEXTURES}
    assert set(water.SIZES) == slots and set(water.CURVES) == slots
    assert water.CURVES["noise"] == "srgb", "its bitmap tag's curve byte is 5; the normals' and the caustics' are 3"


def test_a_courts_environment_takes_its_water_with_each_picture_at_its_size(capsys):
    environment, asked = {}, []

    def scaled(path, size, folder):
        asked.append((path, size, folder.rsplit("/", 1)[-1].startswith("isr-water-")))
        return b"png"

    assert water.add(environment, {"lake": lake()}, scaled) == 1
    assert environment["water"]["surfaces"][0]["material"] == "lake"
    assert asked == [("/data/a.png", 1024, True), ("/data/c.png", 512, True)]
    assert capsys.readouterr().out == "ISR_COURT_WATER 1\n"


def test_a_court_without_water_has_none_in_its_environment(capsys):
    environment = {"sun": 1}
    assert water.add(environment, {}, lambda path, size, folder: b"png") == 0
    assert "water" not in environment
    assert capsys.readouterr().out == "ISR_COURT_WATER 0\n"
