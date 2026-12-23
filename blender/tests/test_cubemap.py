"""The level's global reflection cubemap: where its levels and faces lie in the tag, and the picture a viewer reads."""
import json

import numpy
import pytest

import bc6h
import cubemap
import dws
import environment_dump
from test_bc6h import mode11
from test_bitmap import bitmap_tag


def flat(value):
    """One BC6H block of a single colour, and that colour as the decoder gives it."""
    block = mode11((value, value // 2, value // 4), (value, value // 2, value // 4), [0] * 16)
    return block, bc6h.decode(block, 4, 4)[0][0, 0]


def cube_pixels(size, mipmaps):
    """The pixels of a cube as the tag holds them: level by level, each its six faces, every face of every level a colour
    of its own. Gives the bytes and {(level, face): colour}."""
    data, colours = b"", {}
    for level, side in enumerate(cubemap.level_sizes(size, mipmaps)):
        for face in range(6):
            block, colour = flat(470 + 20 * level + 3 * face)  # about 1, each a little apart
            data += block * (cubemap.level_bytes(side) // 16)
            colours[level, face] = colour
    return data, colours


def test_a_cube_has_one_level_more_than_its_mipmap_count_down_to_one_pixel():
    assert cubemap.level_sizes(128, 7) == [128, 64, 32, 16, 8, 4, 2, 1]
    # a level smaller than a block is one block still
    assert [cubemap.level_bytes(side) for side in (128, 4, 2, 1)] == [16384, 16, 16, 16]


def test_the_faces_of_a_level_are_read_from_the_tags_last_bytes_level_by_level():
    pixels, colours = cube_pixels(8, 3)
    raw = b"header of any length" + pixels

    for level, side in enumerate((8, 4, 2, 1)):
        faces = cubemap.read_faces(raw, 8, 3, level)
        assert faces.shape == (6, side, side, 3)
        for face in range(6):
            assert numpy.allclose(faces[face], colours[level, face]), (level, face)


def test_a_tag_too_short_for_its_levels_is_refused():
    pixels, _ = cube_pixels(8, 3)
    with pytest.raises(ValueError):
        cubemap.read_faces(pixels[16:], 8, 3)


def test_the_picture_keeps_bright_and_dim_pixels_alike_and_black_is_black():
    faces = numpy.zeros((6, 2, 2, 3))
    faces[0, 0, 0] = (80.5625, 29.625, 2.709)   # the sun
    faces[1, 0, 0] = (0.03, 0.035, 0.074)       # the sky
    faces[5, 1, 1] = (1.0, 0.5, 0.25)

    picture = cubemap.encode(faces)
    back = cubemap.decode(picture)

    assert picture.shape == (4, 12, 3) and picture.dtype == numpy.uint8
    # the power of two is a grey under the faces: 2^7 holds the sun, 2^0 holds 1
    assert picture[2, 0].tolist() == [135, 135, 135] and picture[3, 11].tolist() == [128, 128, 128]
    assert picture[1, 11].tolist() == [255, 128, 64]
    assert back.shape == faces.shape
    assert numpy.allclose(back, faces, rtol=0, atol=numpy.maximum(faces.max(axis=-1, keepdims=True), 1e-9) / 255)
    assert not back[2].any() and not picture[:, 4:6].any()


def test_describe_gives_the_largest_level_as_a_picture_with_the_tint_times_its_intensity():
    pixels, colours = cube_pixels(8, 3)
    tag = bitmap_tag(8, 8, cubemap.BC6H_UF16, 3, pixels)

    entry = cubemap.describe(tag, {"tint": [1.0, 0.5, 0.25], "tintIntensity": 2.0})

    assert (entry["size"], entry["levels"], entry["faces"]) == (8, 4, ["+x", "-x", "+y", "-y", "+z", "-z"])
    assert entry["tint"] == pytest.approx([2.0, 1.0, 0.5]) and entry["skyVisibilityFactor"] == pytest.approx(1)
    png = cubemap.picture_bytes(entry)
    assert png[:8] == b"\x89PNG\r\n\x1a\n"
    # six faces side by side, the powers of two under them
    assert (int.from_bytes(png[16:20], "big"), int.from_bytes(png[20:24], "big")) == (48, 16)
    assert entry["peak"] == pytest.approx([float(c) for c in colours[0, 5]], abs=1e-3)


def test_a_bitmap_that_is_not_a_square_bc6h_cube_is_refused():
    with pytest.raises(ValueError):
        cubemap.describe(bitmap_tag(8, 8, 49, 3, bytes(16)), {})
    with pytest.raises(ValueError):
        cubemap.describe(bitmap_tag(8, 4, cubemap.BC6H_UF16, 3, bytes(16)), {})


def test_the_level_probe_is_read_from_where_its_levels_start():
    pixels, colours = cube_pixels(8, 3)

    faces = environment_dump.read_cube(bitmap_tag(8, 8, cubemap.BC6H_UF16, 3, pixels))

    assert faces.shape == (6, 8, 8, 3)
    assert all(numpy.allclose(faces[face], colours[0, face]) for face in range(6))


def test_environment_dump_writes_the_global_cubemap_the_dwsg_names_when_the_probe_holds_it(tmp_path, monkeypatch):
    monkeypatch.setattr(environment_dump.hdrsky, "describe", lambda cube, picture=False: (None, {"sky": 1}))
    monkeypatch.setattr(environment_dump, "read_cube", lambda raw: numpy.zeros((6, 2, 2, 3)))
    settings = {"tint": [1.0, 1.0, 1.0], "tintIntensity": 1.0, "texture": 874868237}
    monkeypatch.setattr(dws, "read_dwsg", lambda data: {"cubemap": settings})
    cube, folder = tmp_path / "cube.bin", tmp_path / "probe"
    cube.write_bytes(b"x")
    folder.mkdir()
    (folder / "dwsg_1.bin").write_bytes(b"dwsg")

    environment_dump.main(["environment_dump.py", str(cube), "7", str(tmp_path), "--dwsg", str(folder / "dwsg_1.bin")])
    assert "globalCubemap" not in json.loads((tmp_path / "environment" / "7.json").read_text())

    (folder / "bitm_874868237.bin").write_bytes(bitmap_tag(8, 8, cubemap.BC6H_UF16, 3, cube_pixels(8, 3)[0]))
    environment_dump.main(["environment_dump.py", str(cube), "7", str(tmp_path), "--dwsg", str(folder / "dwsg_1.bin")])
    written = json.loads((tmp_path / "environment" / "7.json").read_text())
    assert written["globalCubemap"]["size"] == 8 and written["globalCubemap"]["tint"] == [1.0, 1.0, 1.0]

    # a level that names no global cubemap has none
    settings["texture"] = None
    assert environment_dump.global_cubemap(folder, settings) is None
