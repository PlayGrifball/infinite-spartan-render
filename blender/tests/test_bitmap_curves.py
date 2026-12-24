import json

import numpy
import pytest

import bitmap
import bitmap_curves
import rig
from test_bitmap import bitmap_tag


def tag_of(curve):
    tag = bytearray(bitmap_tag(1, 1, bitmap.BC1, 1, b""))
    tag[-0x28 + 0xD] = curve
    return bytes(tag)


def dump(tmp_path):
    for folder in ("materials", "styles"):
        (tmp_path / folder).mkdir()
    (tmp_path / "materials" / "1.json").write_text(json.dumps({"shader_type": "Layered", "textures": {"Asg": 11, "Mask0": 12, "Normal": -1}}))
    (tmp_path / "materials" / "2.json").write_text(json.dumps({"shader_type": "Diffuse", "textures": {"Color": 99}}))
    (tmp_path / "styles" / "3.json").write_text(json.dumps({"regions": {"10": {"layers": {"5": {"gradient_bitmap": 13, "normal_bitmap": 0}}}}}))
    (tmp_path / "forge_materials.json").write_text(json.dumps({"layers": {"Moss": {"layer": {"gradient_bitmap": 14, "normal_bitmap": 15}}}}))
    return tmp_path


def test_the_list_holds_every_picture_a_layered_material_or_a_swatch_names_by_its_own_tags_curve(tmp_path):
    data, tags = dump(tmp_path), tmp_path / "tags"
    tags.mkdir()
    for picture, curve in {11: 5, 12: 3, 13: 3, 14: 5, 15: 3}.items():
        (tags / f"bitm_{picture}.bin").write_bytes(tag_of(curve))

    bitmap_curves.main(data, tags, tmp_path / "list.json")

    assert json.loads((tmp_path / "list.json").read_text()) == {"srgb": [11, 14], "linear": [12, 13, 15]}
    assert bitmap_curves.read(tmp_path / "list.json") == {11: "srgb", 14: "srgb", 12: "linear", 13: "linear", 15: "linear"}


def test_no_list_is_made_when_a_picture_has_no_tag(tmp_path):
    with pytest.raises(ValueError, match="no tag for 1 pictures: \\[12\\]"):
        bitmap_curves.curves({11, 12}, {11: tag_of(3)}.get)


def test_a_picture_is_read_by_its_curve_and_one_the_list_lacks_as_it_is_stored_and_named():
    curves = bitmap_curves.Curves({-11: "srgb", 12: "linear"})

    assert curves.srgb("-11") and curves.srgb("-11.001") and not curves.srgb("12")
    assert curves.unknown == set()
    assert not curves.srgb("77") and curves.unknown == {77}
    assert not curves.srgb("-1") and not curves.srgb("Render Result") and curves.unknown == {77}


def test_the_carried_list_has_pictures_of_both_kinds():
    listed = bitmap_curves.read()

    assert listed[-1347193143] == "srgb", "the wear of the light bridges' emitters"
    assert listed[1579806628] == "linear", "the wear of the hex towers"
    assert bitmap_curves.read("no such file") == {}


class Picture:
    """A picture as Blender loads it: a row of texels, scaled by averaging neighbours."""

    def __init__(self, texels):
        self.texels, self.colorspace_settings = numpy.array(texels, dtype=numpy.float32), type("Space", (), {"name": "sRGB"})()
        self.size, self.saved = (len(texels), 1), None

    @property
    def pixels(self):
        return self

    def __len__(self):
        return self.texels.size

    def foreach_get(self, out):
        out[:] = self.texels.ravel()

    def foreach_set(self, values):
        self.texels = numpy.array(values).reshape(-1, 4)

    def scale(self, width, _):
        self.texels = self.texels.reshape(width, -1, 4).mean(axis=1)

    def save(self, quality):
        open(self.filepath_raw, "wb").write(b"scaled")


@pytest.mark.parametrize("srgb, shown", [(True, 0.10702), (False, 0.25)])
def test_an_srgb_picture_is_made_linear_before_it_is_scaled_and_a_linear_one_is_scaled_as_it_is(tmp_path, srgb, shown):
    picture = Picture([(0.5, 0.5, 0.5, 1.0), (0.0, 0.0, 0.0, 1.0)])
    (tmp_path / "a.png").write_bytes(b"stored")
    blender = type("Bpy", (), {"data": type("Data", (), {"images": type("Images", (), {"load": staticmethod(lambda *_, **__: picture), "remove": staticmethod(lambda _: None)})})})

    assert rig.scaled_picture(blender, tmp_path / "a.png", 1, tmp_path, srgb=srgb) == b"scaled"
    assert picture.texels[0, 0] == pytest.approx(shown, abs=1e-4)


def test_a_picture_that_fits_is_kept_as_it_is_stored_only_when_it_is_linear(tmp_path):
    picture = Picture([(0.5, 0.03, 0.0, 0.5)])
    (tmp_path / "a.png").write_bytes(b"stored")
    blender = type("Bpy", (), {"data": type("Data", (), {"images": type("Images", (), {"load": staticmethod(lambda *_, **__: picture), "remove": staticmethod(lambda _: None)})})})

    assert rig.scaled_picture(blender, tmp_path / "a.png", 4, tmp_path) == b"stored"
    assert rig.scaled_picture(blender, tmp_path / "a.png", 4, tmp_path, srgb=True) == b"scaled"
    assert picture.texels[0] == pytest.approx([0.21404, 0.03 / 12.92, 0.0, 0.5], abs=1e-4), "its alpha is no colour"
