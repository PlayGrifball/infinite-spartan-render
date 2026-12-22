import base64
import json

import numpy
import pytest

import display
import environment_dump

N = display.N


def tag_bytes(texels, prefix=b"header and other bytes"):
    """A bitmap tag file: anything, then the 33^3 uint32 texels (the last bytes)."""
    return prefix + numpy.asarray(texels, dtype="<u4").tobytes()


def identity_lut(quantize=True):
    """A lookup whose output is its input: texel (x, y, z) holds (x, y, z) / 32."""
    ids = numpy.arange(N) / 32
    z, y, x = numpy.meshgrid(ids, ids, ids, indexing="ij")
    rgb = numpy.stack([x, y, z], axis=-1)
    return numpy.round(rgb * 1023) / 1023 if quantize else rgb


def identity_tag():
    rgb = numpy.round(identity_lut(False) * 1023).astype("<u4")
    return tag_bytes((rgb[..., 0] | (rgb[..., 1] << 10) | (rgb[..., 2] << 20) | (3 << 30)).reshape(-1))


def test_read_lut_bit_layout():
    texels = numpy.zeros(N ** 3, dtype="<u4")
    # texel (x=1, y=2, z=3): R 100, G 200, B 1023, alpha bits set
    texels[(3 * N + 2) * N + 1] = 100 | (200 << 10) | (1023 << 20) | (3 << 30)
    lut = display.read_lut(tag_bytes(texels))
    assert lut.shape == (N, N, N, 3)
    assert lut[3, 2, 1] == pytest.approx([100 / 1023, 200 / 1023, 1.0])
    assert lut[1, 2, 3] == pytest.approx([0, 0, 0])


def test_read_lut_takes_the_last_bytes_and_refuses_a_short_tag():
    texels = numpy.full(N ** 3, 1023, dtype="<u4")
    assert display.read_lut(tag_bytes(texels, prefix=bytes(1000)))[0, 0, 0] == pytest.approx([1 / 1.0, 0, 0])
    with pytest.raises(ValueError):
        display.read_lut(bytes(100))


def test_sample_corners_centre_and_clamp():
    lut = identity_lut(False)
    assert display.sample(lut, [0.0, 0.0, 0.0]) == pytest.approx([0, 0, 0])
    assert display.sample(lut, [1.0, 1.0, 1.0]) == pytest.approx([1, 1, 1])
    assert display.sample(lut, [-3.0, 0.5, 9.0]) == pytest.approx([0, 0.5, 1])  # clamped
    assert display.sample(lut, [0.5, 0.5, 0.5]) == pytest.approx([0.5, 0.5, 0.5])  # texel 16's centre
    # the game's uvw maps a PQ value to itself on an identity lookup
    for value in (0.1, 0.37, 0.8):
        uvw = (numpy.array([value, 1 - value, 0.5]) - 0.5) * display.SAMPLE_SCALE + 0.5
        assert display.sample(lut, uvw) == pytest.approx([value, 1 - value, 0.5])


def test_sample_interpolates_between_texels():
    lut = numpy.zeros((N, N, N, 3))
    lut[:, :, 1:, 0] = 1.0  # R steps from 0 to 1 between x = 0 and x = 1
    assert display.sample(lut, [1 / N, 0.5, 0.5])[0] == pytest.approx(0.5)  # texel coordinate 0.5


def test_pq_round_trip_and_known_values():
    assert display.pq(0.0) == pytest.approx(0, abs=1e-6)
    assert display.pq(1.0) == pytest.approx(1.0)
    assert display.pq(0.01) == pytest.approx(0.5081, abs=1e-3)  # 100 nits
    values = numpy.array([0.0, 0.001, 0.02, 0.3, 1.0])
    assert display.pq_inverse(display.pq(values)) == pytest.approx(values, abs=1e-6)


def expected_grey(code, paper=200.0, gamma=1 / 1.3):
    """The chain on the grey axis with identity lookups: white stays white, so out = shoulder((0.43 Y) ** gamma)."""
    lin = float(display.pq_inverse(code)) * 1e4 / paper
    v = (0.43 * lin) ** gamma
    if v >= 0.65:
        v = 0.65 + 0.45 * (1 - 2 ** (-(v - 0.65) * 3.20598865))
    return float(display.pq(v * paper / 1e4))


def test_bake_with_identity_lookups_is_the_analytic_chain():
    table = display.bake(identity_lut(), identity_lut())
    assert table.shape == (32, 32, 32, 3)
    for i in (0, 8, 16, 24, 31):
        code = i / 31
        assert table[i, i, i] == pytest.approx([expected_grey(code)] * 3, abs=3e-3)
    assert table.min() >= 0 and table.max() <= 1


def test_bake_grading_weight_zero_ignores_the_grade_and_exposure_brightens():
    plain = display.bake(identity_lut(), identity_lut())
    ignored = display.bake(identity_lut(), identity_lut(), {"weight": 0.0, "twoToExposure": 8.0})
    assert ignored == pytest.approx(plain, abs=1e-9)
    brighter = display.bake(identity_lut(), identity_lut(), {"twoToExposure": 2.0})
    assert brighter[8, 8, 8, 0] > plain[8, 8, 8, 0]


def test_encode_round_trip_and_order():
    table = numpy.random.default_rng(1).random((32, 32, 32, 3))
    raw = display.encode(table)
    assert len(raw) == 32 ** 3 * 6
    back = numpy.frombuffer(raw, dtype="<u2").reshape(32, 32, 32, 3) / 65535
    assert back == pytest.approx(table, abs=1 / 65535)
    marked = numpy.zeros((32, 32, 32, 3))
    marked[0, 0, 1] = (1.0, 0.0, 0.5)  # x = 1 is the second texel; y, then z, are slower
    marked[0, 1, 0] = (0.0, 1.0, 0.0)
    values = numpy.frombuffer(display.encode(marked), dtype="<u2").reshape(-1, 3)
    assert values[1].tolist() == [65535, 0, 32768]
    assert values[32].tolist() == [0, 65535, 0]


def test_environment_dump_writes_display(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(environment_dump.hdrsky, "describe", lambda cube, picture=False: (None, {"sky": 1}))
    monkeypatch.setattr(environment_dump, "read_cube", lambda raw: numpy.zeros((6, 2, 2, 3)))
    cube, rrt, lut = tmp_path / "cube.bin", tmp_path / "rrt.bin", tmp_path / "lut.bin"
    cube.write_bytes(b"x")
    rrt.write_bytes(identity_tag())
    lut.write_bytes(identity_tag())
    environment_dump.main(["environment_dump.py", str(cube), "7", str(tmp_path), "--display", str(rrt), str(lut)])
    written = json.loads((tmp_path / "environment" / "7.json").read_text())
    shown = written["display"]
    assert (shown["size"], shown["encoding"], shown["paperWhite"], shown["shoulder"]) == (32, "uint16-le-rgb", 200, [10, 50])
    assert shown["source"] == "cs 1302639880 bake of bitm -83272743 and -1386738012"
    assert len(base64.b64decode(shown["lut"])) == 32 ** 3 * 6
    assert written["sky"] == 1
    # The log gets one short line, never the environment itself (megabytes: over Loki's entry limit)
    said = capsys.readouterr().out.strip().splitlines()
    assert said == [f"environment written: sky 1 B, display {len(json.dumps(shown))} B"]
