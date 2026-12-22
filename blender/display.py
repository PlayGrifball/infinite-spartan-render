"""Halo Infinite's SDR display grade, baked: the game's own tone mapping as a 32^3 table a viewer can sample.

The game builds this table with a compute shader (cs 1302639880, entry 0 of exsh 19) from two 33^3 lookup bitmaps, the
"Reference Rendering Transform" (bitm -83272743) and the "HDR Output LUT" (bitm -1386738012), and a few grading values.
This module ports that shader's DXIL line by line; the constants are the listing's. Pure (numpy only); environment_dump.py
calls it with the raw bitmap tags the dump tool's probe writes.

The lookup bitmaps are plain bitm tags whose pixels are the last 33 * 33 * 33 * 4 bytes of the file: a 3D texture of
R10G10B10A2_UNORM texels, one little-endian uint32 each, R in bits 0-9, G in 10-19, B in 20-29, value / 1023. The texel
at (x, y, z) is number (z * 33 + y) * 33 + x; x is the R input, y the G input, z the B input. Inputs and outputs are PQ
(SMPTE ST 2084) code values. The shader samples them trilinearly, clamped, at uvw = (pq - 0.5) * (32 / 33) + 0.5 (the
scale is a constant buffer value; 32 / 33 is what the game sets for both).

What is exact and what is inferred:
- exact: everything in `bake` down to the shoulder (the listing's arithmetic), and the sampling.
- inferred (the host side is not in the listing): the grading values (DEFAULTS: the Forge level's, taken to be what the
  game's runtime struct holds), the paper white 200 and the programmatic gamma 1.3 (the SDR defaults), the two sampling
  scales (32 / 33) and, at the end, that the colour matrix and the brightness exponent are the identity (no camera effect
  sets them): the shader's last step is out = M * o + t, then out * max(1e-5, dot(out, 0.333)) ** exponent.
- not ported: the shader's debug switch (psHdrDebugParams.w == 1 writes the RRT's output instead)."""
import itertools
import numpy

N = 33  # the lookup bitmaps' side
SIZE = 32  # the baked table's side
SAMPLE_SCALE = 32 / 33
# ST 2084 (PQ), as the listing has them: m1 = 0.159301758 (1 / m1 = 6.27739477), m2 = 78.84375 (1 / m2 = 0.0126833133)
M1, M2 = 0.159301758, 78.84375
C1, C2, C3 = 0.8359375, 18.8515625, 18.6875
# The listing's sRGB (BT.709, D65) RGB -> XYZ and XYZ -> RGB rows
RGB_TO_XYZ = ((0.412400007, 0.357600003, 0.180500001), (0.212599993, 0.715200007, 0.0722000003),
              (0.0193000007, 0.119199999, 0.950500011))
XYZ_TO_RGB = ((3.24060011, -1.53719997, -0.498600006), (-0.968900025, 1.87580001, 0.0414999984),
              (0.0557000004, -0.203999996, 1.05700004))
WHITE_XY = (0.312700003, 0.328999996)  # the chromaticity a black pixel gets
Y_SCALE = 0.430000007
SHOULDER_START, SHOULDER_RANGE, SHOULDER_RATE = 0.649999976, 0.450000048, 3.20598865
EPSILON = 9.99999975e-06  # the grading's 1e-5 added to the luma
# The shader's constant buffer values. Inferred (see the module doc) except where the listing has the number inline.
DEFAULTS = {
    "paperWhite": 200.0,
    "gamma": 1 / 1.3,  # cbPostprocessColorGradingParameters[20].z: sdrProgrammaticGamma 1.3
    "weight": 1.0, "twoToExposure": 1.0, "saturation": 1.0, "contrast": 1.0,
    "contrastMidpoint": float(numpy.log(1 + 0.0001)),
    "lift": (0.0, 0.0, 0.0), "oneOverGamma": (1.0, 1.0, 1.0), "gain": (1.0, 1.0, 1.0),
}


def read_lut(tag_bytes):
    """The 33 x 33 x 33 lookup bitmap tag's texels as float (33, 33, 33, 3), indexed [z (B), y (G), x (R)] and holding
    value / 1023 (PQ code values)."""
    count = N ** 3
    if len(tag_bytes) < count * 4:
        raise ValueError("not a 33^3 lookup bitmap")
    texels = numpy.frombuffer(bytes(tag_bytes[len(tag_bytes) - count * 4:]), dtype="<u4")
    rgb = numpy.stack([texels & 1023, (texels >> 10) & 1023, (texels >> 20) & 1023], axis=-1)
    return (rgb / 1023.0).reshape(N, N, N, 3)


def sample(lut, uvw):
    """What a GPU's trilinear, clamping sampler gives at uvw (..., 3), u along x (R), v along y (G), w along z (B): the
    texel centres are at (i + 0.5) / 33."""
    t = numpy.clip(numpy.asarray(uvw, dtype=float) * N - 0.5, 0, N - 1)
    i0 = numpy.minimum(numpy.floor(t).astype(int), N - 2)
    f = (t - i0)[..., None]
    x, y, z = (i0[..., k] for k in range(3))
    # Each axis's two weights (the near texel's, the far one's), then the eight corners' products
    weights = [(1 - f[..., k, :], f[..., k, :]) for k in range(3)]
    out = 0.0
    for dx, dy, dz in itertools.product((0, 1), repeat=3):
        out = out + weights[0][dx] * weights[1][dy] * weights[2][dz] * lut[z + dz, y + dy, x + dx]
    return out


def pq(linear):
    """PQ code value of a linear value (1 = 10000 nits)."""
    with numpy.errstate(divide="ignore", invalid="ignore"):
        p = numpy.power(numpy.asarray(linear, dtype=float), M1)
        return numpy.power((C1 + C2 * p) / (1 + C3 * p), M2)


def pq_inverse(code):
    """The linear value (1 = 10000 nits) of a PQ code value, as the listing: max(0, e - c1) / (c2 - c3 e)."""
    with numpy.errstate(divide="ignore", invalid="ignore"):
        e = numpy.power(numpy.asarray(code, dtype=float), 1 / M2)
        return numpy.power(numpy.fmax(0.0, e - C1) / (C2 - C3 * e), 1 / M1)


def _power(base, exponent):
    with numpy.errstate(divide="ignore", invalid="ignore"):
        return numpy.exp2(numpy.log2(base) * exponent)


def _grade(x, g):
    """The listing's grading of linear x (..., 3), 1 = paper white."""
    x = x * g["twoToExposure"]
    luma = (x * (0.25, 0.5, 0.25)).sum(axis=-1, keepdims=True)
    x = luma + EPSILON + g["saturation"] * (x - luma)
    with numpy.errstate(divide="ignore", invalid="ignore"):
        x = numpy.exp((numpy.log(x) - g["contrastMidpoint"]) * g["contrast"] + g["contrastMidpoint"]) - EPSILON
    x = numpy.fmax(0.0, x)
    lift = numpy.asarray(g["lift"], dtype=float)
    x = (lift + (1 - lift) * x) * numpy.asarray(g["gain"], dtype=float)
    return _power(x, numpy.asarray(g["oneOverGamma"], dtype=float))


def _shoulder(v):
    """The listing's soft shoulder: unchanged below 0.65, then 0.65 + 0.45 * (1 - 2 ** (-(v - 0.65) * 3.206))."""
    above = SHOULDER_START + SHOULDER_RANGE * (1 - numpy.exp2(-(v - SHOULDER_START) * SHOULDER_RATE))
    return numpy.where(v < SHOULDER_START, v, above)


def to_display(h, paper_white, gamma):
    """The second half of the shader: the HDR Output LUT's result h (PQ, (..., 3)) to the SDR display's PQ values. The
    luminance is bent (0.43 * Y) ** gamma in xyY, the colours are brought back to sRGB, the shoulder is applied, and the
    result goes to PQ at the paper white."""
    rgb = pq_inverse(h) * 1e4 / paper_white
    xyz = rgb @ numpy.asarray(RGB_TO_XYZ).T
    total = xyz.sum(axis=-1)
    black = total < EPSILON
    with numpy.errstate(divide="ignore", invalid="ignore"):
        cx = numpy.where(black, WHITE_XY[0], xyz[..., 0] / total)
        cy = numpy.where(black, WHITE_XY[1], xyz[..., 1] / total)
    luma = _power(numpy.fmax(0.0, xyz[..., 1]) * Y_SCALE, gamma)
    with numpy.errstate(divide="ignore", invalid="ignore"):
        big_x = luma / cy * cx
        big_z = (1 - cx - cy) * (luma / cy)
    out = numpy.stack([big_x, luma, big_z], axis=-1) @ numpy.asarray(XYZ_TO_RGB).T
    # fmax like the GPU's: a 0 / 0 (black) is not a number and becomes 0
    out = numpy.fmax(0.0, _shoulder(out))
    return pq(out * paper_white * 1e-4)


def bake(rrt, output_lut, grading=None):
    """The 32 x 32 x 32 table of the shader: float (32, 32, 32, 3) indexed [z (B), y (G), x (R)] of PQ code values in
    [0, 1], for the input colour (x, y, z) / 31 in PQ. `rrt` and `output_lut` are read_lut's results."""
    g = {**DEFAULTS, **(grading or {})}
    paper = g["paperWhite"]
    ids = numpy.arange(SIZE, dtype=float)
    z, y, x = numpy.meshgrid(ids, ids, ids, indexing="ij")
    p = numpy.stack([x, y, z], axis=-1) * numpy.float32(1 / 31)  # the listing multiplies by 0.0322580636
    # the listing round-trips p through linear and back (PQ of PQ-inverse) before using it
    p = pq(pq_inverse(p) * 1e4 / paper * 1e-4 * paper)
    x = _grade(pq_inverse(p) * 1e4 / paper, g)
    q = p + (numpy.clip(pq(x * paper * 1e-4), 0.0, 1.0) - p) * g["weight"]
    r = sample(rrt, (q - 0.5) * SAMPLE_SCALE + 0.5)
    h = sample(output_lut, (r - 0.5) * SAMPLE_SCALE + 0.5)
    return numpy.clip(to_display(h, paper, g["gamma"]), 0.0, 1.0)


def encode(table):
    """The table as little-endian uint16 RGB bytes, round(o * 65535), x (R) fastest, then y (G), then z (B)."""
    return numpy.round(numpy.clip(table, 0.0, 1.0) * 65535).astype("<u2").tobytes()


def describe(rrt_bytes, output_lut_bytes, grading=None):
    """The environment's "display" entry."""
    import base64
    table = bake(read_lut(rrt_bytes), read_lut(output_lut_bytes), grading)
    return {"size": SIZE, "encoding": "uint16-le-rgb", "lut": base64.b64encode(encode(table)).decode("ascii"),
            "paperWhite": 200, "shoulder": [10, 50],
            "source": "cs 1302639880 bake of bitm -83272743 and -1386738012"}
