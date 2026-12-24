import base64
import struct
import zlib

import numpy
import pytest

import lightprobes

COUNT = (4, 3, 5)
LOW, HIGH = (-40.0, -30.0, 0.0), (40.0, 30.0, 50.0)


def blob(count=COUNT, low=LOW, high=HIGH, fade=(0.5, 0.5), short=0, texels=None):
    """A map's lightprobes.blob: every probe's bytes say which probe it is."""
    probes = b""
    for k in range(count[0] * count[1] * count[2]):
        light = bytes((k, 1, 2, 3)) * 64
        depth = numpy.array([(6.0, 45.0)] * 256, "<f2").tobytes()
        sky = bytes([k] * 64) if texels is None else texels
        probes += light + depth + sky
    data = struct.pack("<2I3ff3ff3I2ffIi", 0, 1 << 24, *low, 0, *high, 0, *count, *fade, 0, len(probes), 0) + probes
    return struct.pack(">3I", 2, 0, 0x1FFFFF) + b"\x10\x02\x2b\x0e" + zlib.compress(data[:len(data) - short])


def planes(probes, count=COUNT):
    n = count[0] * count[1] * count[2]
    data = numpy.frombuffer(zlib.decompress(base64.b64decode(probes["data"])), numpy.uint8)
    assert len(data) == n * (36 * 5 + 196 * 2)
    return data[:n * 36 * 5].reshape(5, n, 36), data[n * 36 * 5:].reshape(2, n, 196)


def test_the_probes_are_unpacked_and_packed_again_without_their_borders():
    texels = bytes(range(64))
    probes = lightprobes.packed(lightprobes.region(lightprobes.unpack(blob(texels=texels))))

    assert probes["min"] == list(LOW) and probes["max"] == list(HIGH) and probes["count"] == list(COUNT) and probes["fade"] == [0.5, 0.5]
    # A spacing of 20, 20 and 10: one and a half of its diagonal; the spread of a mean of 6 and a mean square of 45
    assert probes["farthest"] == pytest.approx(45.0)
    assert probes["widest"] == pytest.approx(3.0)
    light, depth = planes(probes)
    assert light[0, :, 0].tolist() == list(range(60))
    assert [light[k, 7, 5] for k in (1, 2, 3)] == [1, 2, 3]
    # The rows inside the border: 9 to 14, 17 to 22 and on
    assert light[4, 0, :8].tolist() == [9, 10, 11, 12, 13, 14, 17, 18]
    assert depth[0, 3, 100] == 34 and depth[1, 3, 100] == 255


@pytest.mark.parametrize("bad", [b"", b"no probes here at all, only text of some length to look through ........", blob(short=100), blob(count=(1, 3, 5)),
                                 blob(low=(50.0, -30.0, 0.0)), blob(fade=(0.0, 0.5)), blob(high=(float("nan"), 30.0, 50.0))])
def test_a_file_that_is_not_one_region_of_probes_is_refused(bad):
    with pytest.raises(ValueError):
        lightprobes.region(lightprobes.unpack(bad))


def test_probes_that_unpack_to_too_much_are_refused(monkeypatch):
    monkeypatch.setattr(lightprobes, "MOST_BYTES", 1000)
    with pytest.raises(ValueError, match="too large"):
        lightprobes.unpack(blob())


def test_only_the_probes_round_a_surface_are_kept():
    box = lightprobes.region(lightprobes.unpack(blob()))
    reach = lightprobes.Reach(box)
    # One place: between the probes at x -30 and -10, y -20 and 0, z 5 and 15; and the cell over it
    reach.mark(numpy.array([[-20.0, -10.0, 10.0], [500.0, 0.0, 0.0]]))
    read = reach.probes()

    assert sorted(numpy.nonzero(read)[0]) == sorted(x + 4 * (y + 3 * z) for x in (0, 1) for y in (0, 1) for z in (0, 1, 2))
    light, depth = planes(lightprobes.packed(box, read))
    assert light[1].any(1).tolist() == read.tolist()
    assert depth[0].any(1).tolist() == read.tolist()


def test_a_large_face_is_sampled_inside_and_a_backdrops_is_not():
    box = lightprobes.region(lightprobes.unpack(blob()))
    corners = numpy.array([[-39.0, -29.0, 6.0], [39.0, -29.0, 6.0], [-39.0, 29.0, 6.0], [39.0, 29.0, 6.0]])
    reach = lightprobes.Reach(box)
    reach.surface(corners, numpy.array([[0, 1, 2], [1, 3, 2]]))
    assert reach.cells[:3, :2, 0].all() and not reach.cells[:, :, 1:].any()

    far = lightprobes.Reach(box)
    far.surface(corners * [1000, 1000, 1], numpy.array([[0, 1, 2], [1, 3, 2]]))
    assert not far.cells.any()


def test_a_courts_surfaces_are_read_from_its_file_where_its_nodes_stand():
    corners = numpy.array([[-1, 0, 0], [1, 0, 0], [0, 1, 0]], "<f4")
    binary = corners.tobytes() + numpy.array([0, 1, 2], "<u2").tobytes()
    document = {
        "scenes": [{"nodes": [0]}],
        # Turned a quarter about y and moved; the mesh stands on a child, and again with a matrix of its own
        "nodes": [{"children": [1, 2], "translation": [13, 0, 0], "rotation": [0, 0.70710678, 0, 0.70710678]}, {"mesh": 0, "translation": [0, 0, 20], "scale": [2, 2, 2]},
                  {"mesh": 0, "matrix": [1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0, 40, 0, 1]}, {"mesh": 0}],
        "meshes": [{"primitives": [{"attributes": {"POSITION": 0}, "indices": 1}, {"attributes": {"POSITION": 0}, "indices": 1, "mode": 1}]}],
        "accessors": [{"bufferView": 0, "componentType": 5126, "count": 3, "type": "VEC3"}, {"bufferView": 1, "componentType": 5123, "count": 3, "type": "SCALAR"}],
        "bufferViews": [{"byteLength": 36}, {"byteOffset": 36, "byteLength": 6}],
    }
    box = lightprobes.region(lightprobes.unpack(blob()))
    # The file's y is up: engine x, y, z are its x, -z and y
    read = lightprobes.reached(document, binary, box, numpy.array([[1, 0, 0], [0, 0, -1], [0, 1, 0]]))

    wanted = lightprobes.Reach(box)
    wanted.mark(numpy.array([[33.0, 2.0, 0.0], [33.0, -2.0, 0.0], [33.0, 0.0, 2.0], [13.0, 1.0, 40.0], [13.0, -1.0, 40.0], [13.0, 0.0, 41.0]]))
    assert read.tolist() == wanted.probes().tolist()
    assert 0 < read.sum() < len(read)
