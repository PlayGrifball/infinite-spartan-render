import base64
from types import SimpleNamespace

import numpy
import pytest

import bitmap
import effects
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


class Bond:
    def __init__(self, fields=None):
        self.fields = fields or {}

    def get_by_id(self, key):
        return self.fields.get(key)


def test_the_fx_settings_are_read_from_the_objects_that_carry_them():
    fx = Bond({8: Bond({25: "fx"})})
    assert effects.settings_of([fx, Bond(), Bond({8: Bond()}), fx], lambda b: [b]) == {0: ["fx"], 3: ["fx"]}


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
    assert set(described["systems"]) == {"steamFalling", "splashes"} and described["unitMeters"] == pytest.approx(3.048)
