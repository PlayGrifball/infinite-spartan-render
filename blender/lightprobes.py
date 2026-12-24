"""A map's baked light probes, carried in a court's environment (`lightProbes`) for a viewer to light it by.

A Forge map's author bakes them; the game keeps them beside the map's own file (`lightprobes.blob`), and the caller posts
that file with the map (README, "Light probes": the layout and how the game reads it). Pure (numpy); court.py calls this.

The file: a header (three big-endian numbers), a Bond value and in it a zlib stream. Unpacked: how many regions there are,
then a region's box, its count of probes along each axis, its fades and its size, and the probes, x fastest, z slowest.
A probe is three octahedral pictures with a one-texel border that repeats the texels across it: the bounced light (8 x 8
R11F_G11F_B10F), the distance to what the probe sees and its square (16 x 16 of two half floats), and the square root of
the sky's visibility (8 x 8 bytes)."""
import base64
import math
import struct
import zlib

import numpy

# No map's blob is near this unpacked (Sigma Stadium's: 16 MB)
MOST_BYTES = 128 * 1024 * 1024
MOST_ALONG = 128
HEADER = 72
LIGHT, DEPTH = 8, 16
PROBE = LIGHT * LIGHT * 4 + DEPTH * DEPTH * 4 + LIGHT * LIGHT
# A surface is sampled this often (engine units), against a spacing of 13 and more
STEP = 3.0
MOST_STEPS = 400
# A face with a longer side than this is a backdrop's, far outside any box of probes
BACKDROP = 5000.0


def unpack(blob):
    """The bytes the blob's zlib stream holds; ValueError when there is none in it, or too much."""
    for at in range(12, min(len(blob) - 2, 64)):
        if blob[at] & 15 != 8 or blob[at] >> 4 > 7 or (blob[at] << 8 | blob[at + 1]) % 31:
            continue
        stream = zlib.decompressobj()
        try:
            data = stream.decompress(blob[at:], MOST_BYTES)
        except zlib.error:
            continue
        if stream.unconsumed_tail:
            raise ValueError("the light probes are too large")
        if len(data) >= HEADER:
            return data
    raise ValueError("no light probes in the file")


def region(data):
    """The one region of probes: its box, its counts, its fades, and its pictures as arrays by probe (z, y, x in that order)."""
    low, high = struct.unpack_from("<3f", data, 8), struct.unpack_from("<3f", data, 24)
    count, fade = struct.unpack_from("<3I", data, 40), struct.unpack_from("<2f", data, 52)
    if not all(2 <= n <= MOST_ALONG for n in count) or not all(math.isfinite(v) for v in (*low, *high, *fade)) or min(fade) <= 0:
        raise ValueError("the light probes' box is not one")
    if not all(a < b for a, b in zip(low, high)) or len(data) != HEADER + math.prod(count) * PROBE:
        raise ValueError("the light probes are not one region")
    probes = numpy.frombuffer(data, numpy.uint8, offset=HEADER).reshape(-1, PROBE)
    split = LIGHT * LIGHT * 4
    return {"min": low, "max": high, "count": count, "fade": fade,
            "light": probes[:, :split].reshape(-1, LIGHT, LIGHT, 4),
            "depth": probes[:, split:split + DEPTH * DEPTH * 4].copy().view("<f2").reshape(-1, DEPTH, DEPTH, 2).astype(numpy.float32),
            "sky": probes[:, split + DEPTH * DEPTH * 4:].reshape(-1, LIGHT, LIGHT)}


class Reach:
    """Which probes a surface can take light from: the eight round every place that has one, and those of the cell over
    it, for what moves there (a player's jump)."""

    def __init__(self, box):
        self.low, high = numpy.array(box["min"]), numpy.array(box["max"])
        self.count = numpy.array(box["count"])
        self.spacing = (high - self.low) / self.count
        self.edge = numpy.array([box["fade"][0], box["fade"][0], box["fade"][1]])
        self.high = high
        self.cells = numpy.zeros(self.count, bool)

    def mark(self, places):
        """Places (engine units, n x 3) where there is a surface."""
        inside = ((places >= self.low - self.edge) & (places <= self.high + self.edge)).all(1)
        cell = numpy.floor((places[inside] - self.low) / self.spacing - 0.5).astype(int)
        cell = numpy.clip(cell, 0, self.count - 2)
        self.cells[cell[:, 0], cell[:, 1], cell[:, 2]] = True

    def surface(self, corners, triangles):
        """A mesh in engine units: its corners, and the inside of every face too large for them to stand for it."""
        self.mark(corners)
        a, b, c = (corners[triangles[:, k]] for k in range(3))
        longest = numpy.sqrt(numpy.maximum.reduce([((b - a) ** 2).sum(1), ((c - a) ** 2).sum(1), ((c - b) ** 2).sum(1)]))
        # A face away from the box cannot reach it
        near = ((numpy.minimum(numpy.minimum(a, b), c) <= self.high + self.edge) & (numpy.maximum(numpy.maximum(a, b), c) >= self.low - self.edge)).all(1)
        wide = near & (longest > STEP) & (longest <= BACKDROP)
        steps = numpy.minimum(numpy.ceil(longest / STEP), MOST_STEPS).astype(int)
        for n in numpy.unique(steps[wide]):
            u, v = numpy.meshgrid(numpy.arange(n + 1) / n, numpy.arange(n + 1) / n)
            keep = u + v <= 1 + 1e-9
            u, v = u[keep][None, :, None], v[keep][None, :, None]
            of = numpy.nonzero(wide & (steps == n))[0]
            # A few million places at once, no more
            many = max(1, 2_000_000 // u.shape[1])
            for part in range(0, len(of), many):
                some = of[part:part + many]
                self.mark((a[some, None] + (b[some, None] - a[some, None]) * u + (c[some, None] - a[some, None]) * v).reshape(-1, 3))

    def probes(self):
        """By probe, in the file's order (x fastest): whether anything reads it."""
        cells = self.cells.copy()
        cells[:, :, 1:-1] |= self.cells[:, :, :-2]
        read = numpy.zeros(self.count, bool)
        for x in (0, 1):
            for y in (0, 1):
                for z in (0, 1):
                    read[x:, y:, z:] |= cells[:cells.shape[0] - x, :cells.shape[1] - y, :cells.shape[2] - z]
        return read.transpose(2, 1, 0).reshape(-1)


KINDS = {5120: numpy.int8, 5121: numpy.uint8, 5122: numpy.int16, 5123: numpy.uint16, 5125: numpy.uint32, 5126: numpy.float32}
WIDTH = {"SCALAR": 1, "VEC3": 3}


def _accessor(document, binary, index):
    accessor = document["accessors"][index]
    view, kind, width = document["bufferViews"][accessor["bufferView"]], KINDS[accessor["componentType"]], WIDTH[accessor["type"]]
    size = numpy.dtype(kind).itemsize * width
    at = view.get("byteOffset", 0) + accessor.get("byteOffset", 0)
    stride = view.get("byteStride", size)
    raw = numpy.lib.stride_tricks.as_strided(numpy.frombuffer(binary, numpy.uint8, (accessor["count"] - 1) * stride + size, at), (accessor["count"], size), (stride, 1))
    return raw.copy().view(kind).reshape(accessor["count"], width)


def _matrix(node):
    if "matrix" in node:
        return numpy.array(node["matrix"], float).reshape(4, 4).T
    x, y, z, w = node.get("rotation", (0, 0, 0, 1))
    turned = numpy.array([[1 - 2 * (y * y + z * z), 2 * (x * y - z * w), 2 * (x * z + y * w)],
                          [2 * (x * y + z * w), 1 - 2 * (x * x + z * z), 2 * (y * z - x * w)],
                          [2 * (x * z - y * w), 2 * (y * z + x * w), 1 - 2 * (x * x + y * y)]])
    matrix = numpy.eye(4)
    matrix[:3, :3] = turned * numpy.array(node.get("scale", (1, 1, 1)), float)
    matrix[:3, 3] = node.get("translation", (0, 0, 0))
    return matrix


def reached(document, binary, box, from_file):
    """By probe: whether a surface of the exported court (a GLB's JSON and its binary chunk, plain meshes) can read it.
    `from_file` is the 3 x 3 matrix of a place in the file to one in engine units."""
    reach, scene = Reach(box), document["scenes"][document.get("scene", 0)]
    meshes = {}
    waiting = [(index, numpy.eye(4)) for index in scene.get("nodes", [])]
    while waiting:
        index, above = waiting.pop()
        node = document["nodes"][index]
        world = above @ _matrix(node)
        waiting += [(child, world) for child in node.get("children", [])]
        if "mesh" not in node:
            continue
        if node["mesh"] not in meshes:
            meshes[node["mesh"]] = [
                (_accessor(document, binary, p["attributes"]["POSITION"]).astype(float), _accessor(document, binary, p["indices"]).astype(int).reshape(-1, 3))
                for p in document["meshes"][node["mesh"]]["primitives"] if p.get("mode", 4) == 4 and "indices" in p]
        for corners, triangles in meshes[node["mesh"]]:
            reach.surface((corners @ world[:3, :3].T + world[:3, 3]) @ from_file.T, triangles)
    return reach.probes()


def packed(box, read=None):
    """What a viewer reads (`environment.lightProbes`): the box, its counts and fades, and the pictures of the probes in
    `read` (all of them without it; another's are zeros), deflated, in base64: plane by plane, each probe's texels inside
    the borders, rows first: the light's four bytes, the sky's byte, the distances' mean over `farthest` and their spread
    over `widest`, in 255ths."""
    if read is None:
        read = numpy.ones(len(box["sky"]), bool)
    inner = slice(1, -1)
    spacing = (numpy.array(box["max"]) - numpy.array(box["min"])) / numpy.array(box["count"])
    # The game's bake keeps no distance past one and a half of a cell's diagonal: the pictures' largest is this
    farthest = float(1.5 * numpy.linalg.norm(spacing))
    mean, square = box["depth"][:, inner, inner, 0], box["depth"][:, inner, inner, 1]
    spread = numpy.sqrt(numpy.maximum(0, square - mean * mean))
    widest = float(spread.max()) or 1.0
    light = box["light"][:, inner, inner]

    def plane(values):
        return numpy.where(read[:, None], values.reshape(len(read), -1), 0).astype(numpy.uint8).tobytes()

    planes = [plane(light[..., k]) for k in range(4)] + [plane(box["sky"][:, inner, inner])]
    planes += [plane(numpy.clip(numpy.rint(values * 255 / most), 0, 255)) for values, most in ((mean, farthest), (spread, widest))]
    return {"min": list(box["min"]), "max": list(box["max"]), "count": list(box["count"]), "fade": list(box["fade"]),
            "farthest": farthest, "widest": widest, "data": base64.b64encode(zlib.compress(b"".join(planes), 9)).decode()}
