import base64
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


def test_the_beam_entry_has_the_tracers_numbers_in_meters_and_both_pictures():
    tracer = bitmap_tag(4, 4, bitmap.BC3, 1, bytes(16))
    glow = bitmap_tag(2, 2, bitmap.R16_UNORM_RRR0, 1, numpy.full((2, 2), 65535, dtype="<u2").tobytes())

    beam = beams.describe(tracer, glow, 3.048)

    assert beam["profileSize"] == pytest.approx(0.08 * 3.048)
    assert beam["length"] == pytest.approx(0.5 * 25 * 1.5 ** 2 * 3.048)
    assert beam["uvTiling"] == pytest.approx([0.05 / 3.048, 1.0])
    assert beam["uvScrolling"] == pytest.approx([-0.15, 0.0])
    assert (beam["intensity"], beam["blend"], beam["sides"]) == (pytest.approx(50.0), "addSrcTimesSrcAlpha", 4)
    assert beam["glow"]["size"] == pytest.approx(7.5 * 3.048)
    for key in ("texture", "glowTexture"):
        prefix = "data:image/png;base64,"
        assert beam[key].startswith(prefix)
        assert base64.b64decode(beam[key][len(prefix):])[:4] == b"\x89PNG"
