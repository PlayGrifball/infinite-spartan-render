from types import SimpleNamespace

import numpy

import pieces


class Data:
    def __init__(self, values, attribute, size=1):
        self.values, self.attribute, self.size = numpy.asarray(values).ravel(), attribute, size

    def __len__(self):
        return len(self.values) // self.size

    def foreach_get(self, attribute, into):
        assert attribute in (self.attribute if isinstance(self.attribute, tuple) else (self.attribute,))
        into[:] = self.values


def mesh(co=(0, 0, 0, 1, 0, 0, 0, 1, 0), slot=0, uv=(0, 0, 1, 0, 0, 1)):
    layers = {"UV0": SimpleNamespace(data=Data(uv, "uv", 2))}
    return SimpleNamespace(vertices=Data(co, "co", 3), loops=Data([0, 1, 2], "vertex_index"), polygons=OnePolygon(slot), uv_layers=layers)


class OnePolygon:
    def __init__(self, slot):
        self.slot = slot

    def __len__(self):
        return 1

    def foreach_get(self, attribute, into):
        into[:] = {"loop_start": 0, "material_index": self.slot}[attribute]


def test_a_mesh_is_told_by_its_shape_its_faces_materials_and_its_coordinates():
    key = pieces.mesh_key(numpy, mesh(), ["UV0", "UV1"])
    assert key == pieces.mesh_key(numpy, mesh(), ["UV1", "UV0"])
    others = [mesh(co=(0, 0, 0, 2, 0, 0, 0, 1, 0)), mesh(slot=1), mesh(uv=(0, 0, 1, 0, 0, 0.5))]
    assert len({key, *(pieces.mesh_key(numpy, other, ["UV0"]) for other in others)}) == 4


def test_parts_without_a_name_of_their_own_have_no_key():
    assert pieces.key_of("a", 1, (2.5, None)) == pieces.key_of("a", 1, (2.5, None)) != pieces.key_of("a", 2, (2.5, None))
    assert pieces.key_of(object()) is None


def test_a_piece_is_found_by_the_next_map_and_not_when_a_picture_of_it_is_gone(tmp_path):
    write = lambda text: lambda file: file.write_text(text)
    first = pieces.Pieces(tmp_path)
    assert first.pictures("key") is None
    files = first.keep_pictures("key", {"Base Color": (write("colour"), "sRGB"), "Roughness": (write("rough"), "Non-Color")})
    first.keep_coordinates("mesh", b"uv")

    second = pieces.Pieces(tmp_path)
    found = second.pictures("key")
    assert {what: (path.read_text(), space) for what, (path, space) in found.items()} == {"Base Color": ("colour", "sRGB"), "Roughness": ("rough", "Non-Color")}
    assert files == {what: path for what, (path, _) in found.items()}
    assert (second.coordinates("mesh"), second.coordinates("other")) == (b"uv", None)
    assert (first.reused, first.made, second.reused, second.made) == (0, 1, 1, 0)

    files["Roughness"].unlink()
    assert second.pictures("key") is None


def test_nothing_is_kept_without_a_folder_or_a_key_nor_when_it_cannot_be_written(tmp_path):
    for kept, key in ((pieces.Pieces(None), "key"), (pieces.Pieces(tmp_path), None)):
        assert kept.pictures(key) is None
        assert kept.keep_pictures(key, {}) is None
        kept.keep_coordinates(key, b"uv")
        assert kept.coordinates(key) is None

    def fails(_):
        raise RuntimeError("disk full")

    kept = pieces.Pieces(tmp_path)
    assert kept.keep_pictures("key", {"Base Color": (fails, "sRGB")}) is None
    assert kept.pictures("key") is None
