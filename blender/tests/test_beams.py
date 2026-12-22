import base64
import struct
from types import SimpleNamespace

import numpy
import pytest

import beams
import bitmap
import forge
from test_bitmap import bitmap_tag


def beacon(position, up=(0.0, 0.0, 1.0), scale=(1.0, 1.0, 1.0), global_id=beams.BEACON):
    return SimpleNamespace(global_id=global_id, variant=0, position=position, scale=scale, rotation_forward=(1.0, 0.0, 0.0), rotation_up=up)


def test_each_large_beacon_gives_its_markers_place_in_the_files_meters():
    objects = [beacon((10.0, 20.0, 30.0)), beacon((1.0, 2.0, 3.0), global_id=12345), beacon((0.0, 0.0, 0.0), up=(0.0, 0.0, 2.0), scale=(2.0, 2.0, 2.0))]

    found = beams.beacons(objects, forge.to_viewer, forge.usable)

    assert len(found) == 2
    # The marker 0.2 units up the object's own up, then the file's root (y-up, 3.048 m a unit)
    assert found[0]["position"] == pytest.approx(list(forge.to_viewer((10.0, 20.0, 30.2))), abs=1e-4)
    # Its up is normalised and its scale stretches the marker
    assert found[1]["position"] == pytest.approx(list(forge.to_viewer((0.0, 0.0, 0.4))), abs=1e-4)


def test_a_beacon_with_numbers_no_model_can_take_is_left_out():
    assert beams.beacons([beacon((float("nan"), 0.0, 0.0))], forge.to_viewer, forge.usable) == []


def test_each_beacon_gives_its_up_axis_in_the_files_axes():
    found = beams.beacons([beacon((0.0, 0.0, 0.0), up=(0.0, 0.0, 2.0)), beacon((0.0, 0.0, 0.0), up=(1.0, 0.0, 0.0))], forge.to_viewer, forge.usable)
    # The game's z up is the file's y up; its x is the file's -z (forge.to_viewer)
    assert found[0]["up"] == pytest.approx([0.0, 1.0, 0.0])
    assert found[1]["up"] == pytest.approx([0.0, 0.0, -1.0])


def white_tags():
    """Every bitmap the beam draws with, as a 4 x 4 BC3 tag of one white block."""
    block = bytes([255, 0]) + bytes(6) + struct.pack("<HHI", 0xFFFF, 0xFFFF, 0)
    return {tag_id: (bitmap_tag(4, 4, bitmap.BC3, 1, block), []) for tag_id in beams.BITMAPS.values()}


def test_the_beam_entry_has_the_effects_loop_rise_colours_systems_and_pictures():
    beam = beams.describe(white_tags(), 3.048)

    assert beam["loop"] == {"main": 4.0, "delay": 4.0}
    assert (beam["rise"], beam["unitMeters"]) == (80.0, 3.048)
    assert beam["colors"]["override1"] == pytest.approx([0.425905, 0.694080, 0.796917])
    assert [s["name"] for s in beam["systems"]] == ["column", "sparks", "flash", "ball", "ballLayer", "haze"]
    assert set(beam["pictures"]) == set(beams.BITMAPS)
    for picture in beam["pictures"].values():
        assert base64.b64decode(picture.split(",", 1)[1])[:4] == b"\x89PNG"


def test_every_function_is_well_formed_and_its_segments_end_at_one():
    def functions(node):
        if isinstance(node, dict):
            if "segments" in node:
                yield node
            for value in node.values():
                yield from functions(value)
        elif isinstance(node, list):
            for value in node:
                yield from functions(value)

    found = list(functions(beams.SYSTEMS))
    assert len(found) > 20
    for f in found:
        assert f["of"] in ("age", "system", "random")
        maxima = [segment[0] for segment in f["segments"]]
        assert maxima == sorted(maxima) and maxima[-1] == pytest.approx(1.0)
        assert all(len(segment) == 5 for segment in f["segments"])


def test_the_columns_rate_starts_at_its_first_value_and_ends_at_its_last():
    rate = beams.SYSTEMS[0]["emitters"][0]["rate"]
    first, last = rate["segments"][0], rate["segments"][-1]
    # v(0) = 0 -> rate 6; v(1) = 1 -> rate 4 (the curve's own ends)
    assert first[4] == 0 and sum(last[1:]) == pytest.approx(1.0)
    assert (rate["min"], rate["max"]) == (6, 4)
