from types import SimpleNamespace

import pytest

import forge
import lights
import palettes


def placed(index, global_id=-722308271, position=(10.0, 20.0, 30.0), forward=(1.0, 0.0, 0.0), up=(0.0, 0.0, 2.0)):
    return SimpleNamespace(index=index, global_id=global_id, position=position, scale=(1.0, 1.0, 1.0),
                           rotation_forward=forward, rotation_up=up)


def axis(engine):
    v = [a - b for a, b in zip(forge.to_viewer(engine), forge.to_viewer((0.0, 0.0, 0.0)))]
    length = sum(x * x for x in v) ** 0.5
    return [x / length for x in v]


def test_a_light_gives_its_marker_the_way_it_shines_and_its_settings_with_their_defaults():
    objects = [placed(0), placed(1, global_id=12345), placed(2, global_id=-2901354)]
    settings = {0: {0: 0, 1: 61, 2: 25.0, 18: 110, 19: 20.0, 20: 100.0, 21: False, 28: 1, 31: {0: 125, 1: 125, 2: 125}},
                2: {1: 74, 2: 3.5, 18: 170, 20: 4.8, 22: True, 28: 2}}

    found = lights.forge_lights(objects, settings, forge.to_viewer, forge.usable)

    assert [light["object"] for light in found] == ["Light", "Forerunner Light C w/Light"]
    point, spot = found
    # The Light's marker just above its origin, shining down its own z
    assert point["position"] == pytest.approx(list(forge.to_viewer((10.0, 20.0, 30.007237))), abs=1e-4)
    assert point["direction"] == pytest.approx(axis((0.0, 0.0, -1.0)), abs=1e-6)
    assert (point["type"], point["brightness"], point["outerCone"], point["nearAttenuation"], point["range"]) == (0, 25, 110, 20, 100)
    assert (point["innerCone"], point["staticShadows"], point["dynamicShadows"], point["fogIntensity"]) == (0, False, False, 1)
    assert point["color"] == palettes.BASIC[61]
    assert point["fields"]["31"] == {0: 125, 1: 125, 2: 125}
    # The Forerunner Light C: a spot by default (no type in the file), shining along the object's left (+y), from its marker
    assert spot["type"] == 1 and spot["staticShadows"] is True and spot["dynamicShadows"] is True
    assert spot["direction"] == pytest.approx(axis((0.0, 1.0, 0.0)), abs=1e-6)
    assert spot["position"] == pytest.approx(list(forge.to_viewer((10.0, 20.036566, 30.0 - 0.037911))), abs=1e-4)
    assert spot["color"] == palettes.LIGHTING[74]


def test_colors_come_from_the_palette_the_light_names():
    assert lights.color_of(1, 61) == palettes.BASIC[61]
    assert lights.color_of(2, 74) == palettes.LIGHTING[74]
    assert lights.color_of(1, None) == [1.0, 1.0, 1.0] and lights.color_of(1, 9999) == [1.0, 1.0, 1.0]
    # No palette (the game's default, 0) is white, whatever the index
    assert lights.color_of(0, 55) == [1.0, 1.0, 1.0] and lights.color_of(None, 55) == [1.0, 1.0, 1.0]


def test_a_light_with_numbers_no_model_can_take_is_left_out_and_one_without_settings_takes_the_defaults():
    assert lights.forge_lights([placed(0, position=(float("nan"), 0.0, 0.0))], {}, forge.to_viewer, forge.usable) == []
    [plain] = lights.forge_lights([placed(0, forward=(0.0, 0.0, 0.0))], {}, forge.to_viewer, forge.usable)
    assert (plain["type"], plain["outerCone"], plain["range"], plain["brightness"], plain["color"]) == (1, 60, 10, None, [1.0, 1.0, 1.0])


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


def test_the_maps_reflection_volumes_are_given_where_they_stand():
    volume = placed(3, global_id=lights.REFLECTION_VOLUME, position=(0.0, 0.0, 50.75))

    found = lights.reflection_volumes([placed(1), volume, placed(4, global_id=lights.REFLECTION_VOLUME, position=(float("nan"), 0.0, 0.0))],
                                      forge.to_viewer, forge.usable)

    assert found == [{"position": pytest.approx([0.0, 154.686, 0.0], abs=1e-3)}], "in the file's axes and meters; a light is none, nor one with no place"
