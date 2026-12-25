import io
import struct
from types import SimpleNamespace

import numpy
import pytest

import fastmodel


class Values:
    def __init__(self, values=()):
        self.values = values

    def __len__(self):
        return len(self.values)

    def foreach_get(self, _, into):
        into[:] = self.values

    def foreach_set(self, _, values):
        self.values = numpy.array(values)


class Buffer:
    pass


def test_a_layer_has_what_ekur_gave_each_corner_and_is_read_from_the_same_bytes():
    stored = [(0, 65535), (13107, 32768), (65535, 1)]
    data = struct.pack("<bI", 4, 3) + b"".join(struct.pack("<HH", *uv) for uv in stored) + b"next"
    reader, buffer, corners = io.BytesIO(data), Buffer(), [2, 0, 1, 1]
    # (lowest, highest, extent) of each axis
    scale = [(-2.0, 6.0, 8.0), (0.25, 1.25, 1.0)]

    fastmodel.read(buffer, reader, ValueError)
    layer = SimpleNamespace(data=Values())
    named = []
    mesh = SimpleNamespace(loops=Values(corners), uv_layers=SimpleNamespace(new=lambda name: named.append(name) or layer))
    fastmodel.lay_out(mesh, buffer.uv, scale, 1)

    single = lambda value: struct.unpack("f", struct.pack("f", value))[0]
    expected = [(single(single(u / 65535.0) * 8.0 - 2.0), single(1 - (single(v / 65535.0) * 1.0 + 0.25))) for u, v in (stored[c] for c in corners)]
    assert (named, buffer.stride, buffer.count, len(buffer.uv)) == (["UV1"], 4, 3, 3)
    assert layer.data.values.reshape(-1, 2).tolist() == [list(uv) for uv in expected]
    assert reader.read() == b"next", "the next buffer starts where it did"


def test_another_stride_is_refused_as_ekur_does():
    with pytest.raises(ValueError, match="stride"):
        fastmodel.read(Buffer(), io.BytesIO(struct.pack("<bI", 8, 0)), ValueError)


def test_ekur_s_own_classes_use_them():
    class Importer:
        def _create_uv(self, mesh, uv, uv_scale, index):
            raise AssertionError("a corner at a time")

    class Uvs:
        def read(self, reader):
            raise AssertionError("a number at a time")

    fastmodel.install(Importer, Uvs, ValueError)
    buffer = Uvs()
    buffer.read(io.BytesIO(struct.pack("<bIHH", 4, 1, 0, 0)))
    layer = SimpleNamespace(data=Values())
    Importer()._create_uv(SimpleNamespace(loops=Values([0]), uv_layers=SimpleNamespace(new=lambda name: layer)), buffer.uv, [(0, 1, 1), (0, 1, 1)], 0)
    assert layer.data.values.tolist() == [0.0, 1.0]
