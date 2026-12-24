"""shadowmeshes.py: the game's shadow meshes, from a model tag's bytes to a court's environment."""
import base64
import json
import struct
from types import SimpleNamespace

import numpy
import pytest

import shadowmeshes
from test_effects import tag_file

BOX = (-1.0, 1.0, 0.0, 4.0, 0.0, 2.0)
SEEN, CASTER = 0x124, 0x2C


def model_tag(sections, permutations, buffers, bounds=BOX):
    """A render model tag: `sections` [(flags, proxy, vertex buffer, index buffer)], `permutations` [(name, first
    section, count)] of its one region (77), `buffers` [(vertex (use, stride, count, start) or None, index (kind, size, count, start))]."""
    main = bytearray(0x200)
    region = struct.pack("<i", 77) + bytes(20)
    held = b"".join(struct.pack("<ihH4x", *row) for row in permutations)
    flags = b"".join(bytes(0x14) + struct.pack("<H", f) + bytes(0x3C - 0x16) for f, _, _, _ in sections)
    lods = []
    for _, proxy, vertex, index in sections:
        lod = bytearray(0x94)
        struct.pack_into("<19h", lod, 100, *([vertex] + [-1] * 18))
        struct.pack_into("<h", lod, 138, index)
        struct.pack_into("<H", lod, 142, proxy)
        lods.append(bytes(lod))
    box = bytes(4) + struct.pack("<6f", *bounds) + bytes(84 - 28)
    group, api = bytes(32), bytes(40)
    vertices = b"".join(struct.pack("<2iB3x2i", use, 0, stride, count, start) + bytes(60) for (use, stride, count, start), _ in buffers)
    indices = b"".join(struct.pack("<BB2x2i", kind, size, count, start) + bytes(60) for _, (kind, size, count, start) in buffers)
    parts = [bytes(main), region, held, flags, box, group, api, vertices, indices, *lods]
    blocks, at = [], 0
    for part in parts:
        blocks.append((len(part), 1, at))
        at += len(part)
    structs = [(0, 0, 0, -1, 0), (1, 0, 1, 0, 0x28), (1, 0, 2, 1, 4), (1, 0, 3, 0, 0xC0), (1, 0, 4, 0, 0xE8), (1, 0, 5, 0, 0x144),
               (4, 0, 6, 5, 0), (1, 0, 7, 6, 0), (1, 0, 8, 6, 20)]
    structs += [(1, 0, 9 + i, 3, i * 0x3C) for i in range(len(lods))]
    return tag_file(blocks, structs, b"".join(parts), at)


def corners(*rows):
    return b"".join(struct.pack("<4H", *row, 9) for row in rows)


SQUARE = corners((0, 0, 0), (65535, 0, 0), (65535, 65535, 0), (0, 65535, 0))


def test_a_models_shadow_mesh_is_read_for_the_permutation_it_belongs_to_and_the_seen_mesh_is_not():
    chunk = SQUARE + struct.pack("<6H", 0, 1, 2, 0, 2, 3)
    tag = model_tag([(CASTER, 1, 0, 0), (SEEN, 0, 0, 0)], [(-5, 0, 2), (6, 1, 1)], [((0, 8, 4, 0), (3, 2, 6, len(SQUARE)))])

    # The buffers lie across the resource's chunks as they fall
    found = shadowmeshes.read(tag, [chunk[:21], chunk[21:]])

    assert list(found) == ["77_-5"]
    (mesh,) = found["77_-5"]
    assert (mesh["min"], mesh["max"]) == ([-1.0, 0.0, 0.0], [1.0, 4.0, 0.0])
    positions, triangles = shadowmeshes.unpacked(mesh)
    assert numpy.allclose(positions[triangles], [[(-1, 0, 0), (1, 0, 0), (1, 4, 0)], [(-1, 0, 0), (1, 4, 0), (-1, 4, 0)]])


def test_a_strip_gives_its_triangles_wound_alike_and_none_that_is_a_line():
    chunk = corners((0, 0, 0), (65535, 0, 0), (0, 65535, 0), (65535, 65535, 0)) + struct.pack("<5I", 0, 1, 2, 3, 3)
    tag = model_tag([(CASTER, 1, 0, 0)], [(1, 0, 1)], [((0, 8, 4, 0), (5, 4, 5, 32))])

    positions, triangles = shadowmeshes.unpacked(shadowmeshes.read(tag, [chunk])["77_1"][0])

    normals = [numpy.cross(b - a, c - a)[2] for a, b, c in positions[triangles]]
    assert len(normals) == 2 and all(n > 0 for n in normals)


def test_a_mesh_marked_a_caster_without_being_the_proxy_is_left_and_so_is_one_without_a_triangle():
    chunk = SQUARE + struct.pack("<6H", 0, 1, 2, 0, 2, 3)
    buffers = [((0, 8, 4, 0), (3, 2, 6, 32)), ((0, 8, 4, 0), (3, 2, 0, 32))]
    tag = model_tag([(CASTER, 0, 0, 0), (CASTER, 1, 0, 1)], [(1, 0, 2)], buffers)

    assert shadowmeshes.read(tag, [chunk]) == {}


def test_a_tag_that_is_no_such_model_is_refused():
    with pytest.raises(ValueError):
        shadowmeshes.read(b"no tag", [])
    with pytest.raises(ValueError, match="not a render model"):
        shadowmeshes.read(tag_file([(0x200, 1, 0)], [(0, 0, 0, -1, 0)], bytes(0x200), 0x200), [])
    # A caster whose buffers have no positions, or whose triangles name a corner there is not
    with pytest.raises(ValueError, match="without positions"):
        shadowmeshes.read(model_tag([(CASTER, 1, 0, 0)], [(1, 0, 1)], [((3, 8, 4, 0), (3, 2, 6, 32))]), [SQUARE + bytes(12)])
    with pytest.raises(ValueError, match="corners it has not"):
        shadowmeshes.read(model_tag([(CASTER, 1, 0, 0)], [(1, 0, 1)], [((0, 8, 4, 0), (3, 2, 3, 32))]), [SQUARE + struct.pack("<3H", 0, 1, 4)])


def test_equal_corners_are_one_unused_ones_go_and_more_than_16_bits_count_are_refused():
    mesh = shadowmeshes.packed([(0, 0, 0), (1, 0, 0), (0, 2, 0), (1, 0, 0), (9, 9, 9)], [(0, 1, 2), (0, 3, 2)])

    assert len(base64.b64decode(mesh["positions"])) == 3 * 6 and mesh["max"] == [1.0, 2.0, 0.0]
    line = numpy.stack([numpy.arange(65538) % 257, numpy.arange(65538) // 257, numpy.arange(65538) % 2], axis=1)
    with pytest.raises(ValueError, match="16 bits"):
        shadowmeshes.packed(line, numpy.arange(65538).reshape(-1, 3))


def test_the_build_writes_a_file_a_model_that_has_any(tmp_path, capsys):
    tags = tmp_path / "tags"
    tags.mkdir()
    chunk = SQUARE + struct.pack("<6H", 0, 1, 2, 0, 2, 3)
    buffers = [((0, 8, 4, 0), (3, 2, 6, 32))]
    (tags / "mode_-12.bin").write_bytes(model_tag([(CASTER, 1, 0, 0)], [(1, 0, 1)], buffers))
    # In the order of their numbers, not of their names
    (tags / "mode_-12_resource_9.bin").write_bytes(chunk[:8])
    (tags / "mode_-12_resource_10.bin").write_bytes(chunk[8:])
    (tags / "mode_13.bin").write_bytes(model_tag([(SEEN, 0, 0, 0)], [(1, 0, 1)], buffers))
    (tags / "mode_14.bin").write_bytes(b"no tag")

    shadowmeshes.main(["shadowmeshes.py", str(tags), str(tmp_path)])

    assert [p.name for p in (tmp_path / "shadows").iterdir()] == ["-12.json"]
    assert list(shadowmeshes.load(tmp_path, "-12")) == ["77_1"]
    assert shadowmeshes.load(tmp_path, "13") == {}
    assert "SHADOWS 1 of 3 models" in capsys.readouterr().out
    # A model the dump tool has a name for is called by it in the data folder
    (tmp_path / "names.txt").write_text("-12:fo_rock\r\n13:fo_glass\n\n")
    shadowmeshes.main(["shadowmeshes.py", str(tags), str(tmp_path / "named"), str(tmp_path / "names.txt")])
    assert [p.name for p in (tmp_path / "named" / "shadows").iterdir()] == ["fo_rock.json"]


class Placed(dict):
    def __init__(self, mesh, world, **props):
        super().__init__(props)
        self.data, self.matrix_world = SimpleNamespace(name=mesh), world


def test_a_courts_shadow_meshes_are_each_there_once_with_every_place_in_the_viewers_axes():
    square = shadowmeshes.packed([(0, 0, 0), (1, 0, 0), (1, 1, 0), (0, 1, 0)], [(0, 1, 2), (0, 2, 3)])
    at = lambda x: [[2, 0, 0, x], [0, 2, 0, 5], [0, 0, 2, 7], [0, 0, 0, 1]]
    objects = [
        (Placed("rock", at(1), model="12", part="1_1", casts=True), None),
        (Placed("rock.001", at(1), model="12", part="1_1", casts=False), None),
        (Placed("rock", at(3), model="12", part="1_1", casts=True), None),
        (Placed("post", at(1), model="12", part="1_1", casts=True), [(0.25, 0.75, 0.25, 10.75), (0, 1, 0, 1), (0, 0, 0, 0)]),
        (Placed("glass", at(1), model="13", part="1_1", casts=True), None),
        (Placed("own", at(1)), None),
    ]
    asked = []

    casters, seen = shadowmeshes.gather(objects, lambda model: asked.append(model) or ({"1_1": [square]} if model == "12" else {}), ("model", "part", "casts"))

    assert seen == {"rock", "rock.001", "post"} and asked == ["12", "13"]
    rock, post = json.loads(json.dumps(casters.entry()))
    # Blender's x, y and z are the file's x, -z and y
    places = numpy.frombuffer(base64.b64decode(rock["at"]), "<f4").reshape(-1, 3, 4)
    assert places.tolist() == [[[2, 0, 0, x], [0, 0, 2, 7], [0, -2, 0, -5]] for x in (1, 3)]
    # The post's is built to size as the post is: only its middle stretches
    assert post["max"] == [11.0, 1.0, 0.0]
    assert casters.triangles() == 6
    assert shadowmeshes.Casters().entry() is None


def test_the_seen_meshes_are_marked_in_the_file():
    document = {"meshes": [{"name": "rock", "extras": {"kept": 1}}, {"name": "glass"}, {}]}

    assert shadowmeshes.mark(document, {"rock"}) == 1
    assert document["meshes"] == [{"name": "rock", "extras": {"kept": 1, "shadowMesh": True}}, {"name": "glass"}, {}]
    assert shadowmeshes.mark({}, {"rock"}) == 0
