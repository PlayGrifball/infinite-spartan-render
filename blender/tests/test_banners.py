"""A map's team banners: where they are and whose, and how one is drawn, from its effect's pictures."""
import base64
from types import SimpleNamespace

import numpy
import pytest

import banners
import bitmap
import environment_dump
import forge


def item(index, global_id=banners.BANNER, position=(-11.225, 0.3, 51.2875), up=(0.0, 0.0, 1.0)):
    return SimpleNamespace(index=index, global_id=global_id, position=position, scale=(1.0, 1.0, 1.0),
                           rotation_forward=(1.0, 0.0, 0.0), rotation_up=up)


def test_each_banner_gives_its_team_and_its_effects_marker_and_nothing_else_of_the_map_does():
    found = banners.placed([item(2006), item(2007, position=(-11.225, -0.3, 51.2875)), item(5, global_id=999), item(9)],
                           {2006: 0, 2007: 1, 5: 1}, forge.to_viewer, forge.usable)

    assert [(b["place"], b["team"]) for b in found] == [(2006, 0), (2007, 1), (9, None)]
    # Its marker, half a unit up the object's up
    assert found[0]["position"] == pytest.approx(list(forge.to_viewer((-11.225, 0.3, 51.2875 + 0.504485))), abs=1e-4)
    assert found[0]["up"] == pytest.approx([0, 1, 0])
    assert sum(v * v for v in found[0]["forward"]) == pytest.approx(1)


def test_a_banner_with_numbers_no_model_can_take_is_left_out():
    assert banners.placed([item(1, position=(float("nan"), 0.0, 0.0))], {}, forge.to_viewer, forge.usable) == []


def element(block):
    return SimpleNamespace(get_by_id=lambda key: SimpleNamespace(get_by_id=lambda inner: block) if key == 8 else None)


def test_an_objects_team_is_the_maps_own_property_and_a_number_that_is_no_team_is_none():
    elements = [element([{1: 3, 8: 0}]), element([{8: 1}]), element([{1: 3}]), element([{8: 9}]), element([{8: True}]), element(None),
                SimpleNamespace(get_by_id=lambda key: None), element([{8: 1}, {8: 0}])]

    assert banners.teams_of(elements, lambda block: block) == {0: 0, 1: 1}


def grey(side, value):
    return numpy.full((side, side, 4), value, numpy.uint8)


def test_a_banner_is_drawn_from_its_effects_pictures_the_nine_emblems_in_one(monkeypatch):
    sides = {tag_id: side for tag_id, side in ((221719615, 512), (922637927, 128), (1791769601, 56))}
    monkeypatch.setattr(bitmap, "decode_layers", lambda data: [grey(512, 10 * n) for n in range(9)])
    monkeypatch.setattr(bitmap, "decode", lambda data, resources: grey(sides[int(data)], 200))
    shapes = []
    encode = bitmap.encode_png
    monkeypatch.setattr(bitmap, "encode_png", lambda picture: shapes.append(picture.shape) or encode(picture))

    described = banners.describe({tag_id: (str(tag_id).encode(), []) for tag_id in banners.bitmaps()}, 3.048)

    assert shapes == [(256, 256, 4), (128, 128, 4), (56, 56, 4), (768, 768, 4)]
    assert {name: (p.get("columns"), p.get("rows")) for name, p in described["pictures"].items()} == {
        "panel": (None, None), "stripes": (None, None), "palette": (None, None), "emblems": (3, 3)}
    assert all(base64.b64decode(p["uri"].split(",")[1]).startswith(b"\x89PNG") for p in described["pictures"].values())
    assert (described["unitMeters"], described["sizeScale"], described["brightness"]) == (3.048, 1.03, 0.5)
    # The sprite covers the model's own film (0.4592 x 0.82 units)
    assert described["panel"]["size"] == pytest.approx([0.2296, 0.41])


def test_the_dump_writes_a_banner_only_when_its_folder_holds_every_picture(tmp_path, monkeypatch):
    monkeypatch.setattr(banners, "describe", lambda tags, meters: {"tags": sorted(tags), "unitMeters": meters})
    assert environment_dump.team_banner(tmp_path) is None
    for tag_id in banners.bitmaps():
        (tmp_path / f"bitm_{tag_id}.bin").write_bytes(b"tag")
    assert environment_dump.team_banner(tmp_path) == {"tags": sorted(banners.bitmaps()), "unitMeters": 3.048}
