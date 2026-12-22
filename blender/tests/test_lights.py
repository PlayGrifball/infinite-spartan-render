from types import SimpleNamespace

import pytest

import forge
import lights


def placed(index, global_id=-722308271, position=(10.0, 20.0, 30.0), forward=(1.0, 0.0, 0.0), up=(0.0, 0.0, 2.0)):
    return SimpleNamespace(index=index, global_id=global_id, position=position, scale=(1.0, 1.0, 1.0),
                           rotation_forward=forward, rotation_up=up)


def test_each_light_gives_its_place_its_axes_and_its_settings_by_name():
    objects = [placed(0), placed(1, global_id=12345), placed(2, global_id=-2901354, up=(0.0, 0.0, 0.0))]
    settings = {0: {0: 0, 1: 61, 2: 25.0, 18: 110.0, 19: 20.0, 20: 100.0, 21: False, 31: {0: 125, 1: 125, 2: 125}}}

    found = lights.forge_lights(objects, settings, forge.to_viewer, forge.usable)

    assert [light["object"] for light in found] == ["Light", "Forerunner Light C w/Light"]
    first, second = found
    assert first["position"] == pytest.approx(list(forge.to_viewer((10.0, 20.0, 30.0))), abs=1e-4)
    # Its axes in the file's axes, unit length
    assert sum(v * v for v in first["up"]) == pytest.approx(1.0)
    axis = [a - b for a, b in zip(forge.to_viewer((1.0, 0.0, 0.0)), forge.to_viewer((0.0, 0.0, 0.0)))]
    assert first["forward"] == pytest.approx([v / sum(w * w for w in axis) ** 0.5 for v in axis], abs=1e-6)
    assert (first["type"], first["colorIndex"], first["brightness"], first["outerCone"], first["innerCone"], first["range"]) == (0, 61, 25, 110, 20, 100)
    # Every field as the file has it, a flag not taken for a number
    assert first["fields"]["21"] is False and first["fields"]["31"] == {0: 125, 1: 125, 2: 125}
    # One without settings in the file: its names are None; a zero axis is no direction
    assert second["brightness"] is None and second["fields"] == {} and second["up"] is None


def test_a_light_with_numbers_no_model_can_take_is_left_out():
    assert lights.forge_lights([placed(0, position=(float("nan"), 0.0, 0.0))], {}, forge.to_viewer, forge.usable) == []


class Bond:
    """A Bond struct as Ekur's madeleine reader gives it, enough for settings_of: fields by id."""

    def __init__(self, fields=None):
        self.fields = fields or {}

    def get_by_id(self, key):
        return self.fields.get(key)


def test_the_settings_are_read_from_the_objects_that_carry_them():
    light = Bond({8: Bond({18: Bond({0: "settings"})})})
    elements = [light, Bond({8: Bond({23: Bond()})}), Bond(), light]

    assert lights.settings_of(elements, lambda block: {"plain": block}) == {0: {"plain": "settings"}, 3: {"plain": "settings"}}
