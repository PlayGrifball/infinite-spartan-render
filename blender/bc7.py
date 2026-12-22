"""Decoding of BC7 (BC7_UNORM) blocks, the format the game stores its colour textures in. Pure numpy, exact.

The format is Microsoft's BPTC (DXGI_FORMAT_BC7_UNORM): eight modes, one to three subsets, 2 to 4 bit indices,
optional p-bits, channel rotation (modes 4 and 5) and a second index set for alpha (modes 4 and 5). A block is 16
bytes; the first set bit of the first byte is the mode, and an all-zero first byte is the reserved mode, which decodes
to all zeros (the D3D rule). Each mode is decoded for all its blocks at once, so a 1024 by 1024 texture takes a second
or so.

The partition tables are the ones in the MIT/Unlicense decoder bcdec (github.com/iOrange/bcdec, bcdec_bc7), which
notes that Khronos' published tables hold mistakes. The first 32 two-subset tables are the same as the BC6H ones in
bc6h.py. The anchor tables hold, for each partition, the texel that has the implied top index bit in subset 1 (and 2).
"""
import numpy

# 64 two-subset partitions: the subset (0 or 1) of each of the 16 texels, row by row
PARTITIONS2 = [
    "0011001100110011", "0001000100010001", "0111011101110111", "0001001100110111",
    "0000000100010011", "0011011101111111", "0001001101111111", "0000000100110111",
    "0000000000010011", "0011011111111111", "0000000101111111", "0000000000010111",
    "0001011111111111", "0000000011111111", "0000111111111111", "0000000000001111",
    "0000100011101111", "0111000100000000", "0000000010001110", "0111001100010000",
    "0011000100000000", "0000100011001110", "0000000010001100", "0111001100110001",
    "0011000100010000", "0000100010001100", "0110011001100110", "0011011001101100",
    "0001011111101000", "0000111111110000", "0111000110001110", "0011100110011100",
    "0101010101010101", "0000111100001111", "0101101001011010", "0011001111001100",
    "0011110000111100", "0101010110101010", "0110100101101001", "0101101010100101",
    "0111001111001110", "0001001111001000", "0011001001001100", "0011101111011100",
    "0110100110010110", "0011110011000011", "0110011010011001", "0000011001100000",
    "0100111001000000", "0010011100100000", "0000001001110010", "0000010011100100",
    "0110110010010011", "0011011011001001", "0110001110011100", "0011100111000110",
    "0110110011001001", "0110001100111001", "0111111010000001", "0001100011100111",
    "0000111100110011", "0011001111110000", "0010001011101110", "0100010001110111",
]
# the texel of subset 1 that has an implied top index bit
ANCHORS2 = [15, 15, 15, 15, 15, 15, 15, 15, 15, 15, 15, 15, 15, 15, 15, 15, 15, 2, 8, 2, 2, 8, 8, 15, 2, 8, 2, 2, 8, 8, 2, 2, 15, 15, 6, 8, 2, 8, 15, 15, 2, 8, 2, 2, 2, 15, 15, 6, 6, 2, 6, 8, 15, 15, 2, 2, 15, 15, 15, 15, 15, 2, 2, 15]
# 64 three-subset partitions
PARTITIONS3 = [
    "0011001102212222", "0001001122112221", "0000200122112211", "0222002200110111",
    "0000000011221122", "0011001100220022", "0022002211111111", "0011001122112211",
    "0000000011112222", "0000111111112222", "0000111122222222", "0012001200120012",
    "0112011201120112", "0122012201220122", "0011011211221222", "0011200122002220",
    "0001001101121122", "0111001120012200", "0000112211221122", "0022002200221111",
    "0111011102220222", "0001000122212221", "0000001101220122", "0000110022102210",
    "0122012200110000", "0012001211222222", "0110122112210110", "0000011012211221",
    "0022110211020022", "0110011020022222", "0011012201220011", "0000200022112221",
    "0000000211221222", "0222002200120011", "0011001200220222", "0120012001200120",
    "0000111122220000", "0120120120120120", "0120201212010120", "0011220011220011",
    "0011112222000011", "0101010122222222", "0000000021212121", "0022112200221122",
    "0022001100220011", "0220122102201221", "0101222222220101", "0000212121212121",
    "0101010101012222", "0222011102220111", "0002111200021112", "0000211221122112",
    "0222011101110222", "0002111211120002", "0110011001102222", "0000000021122112",
    "0110011022222222", "0022001100110022", "0022112211220022", "0000000000002112",
    "0002000100020001", "0222122202221222", "0101222222222222", "0111201122012220",
]
# the texels of subsets 1 and 2 that have an implied top index bit
ANCHORS3 = [(3, 15), (3, 8), (15, 8), (15, 3), (8, 15), (3, 15), (15, 3), (15, 8), (8, 15), (8, 15), (6, 15), (6, 15), (6, 15), (5, 15), (3, 15), (3, 8), (3, 15), (3, 8), (8, 15), (15, 3), (3, 15), (3, 8), (6, 15), (10, 8), (5, 3), (8, 15), (8, 6), (6, 10), (8, 15), (5, 15), (15, 10), (15, 8), (8, 15), (15, 3), (3, 15), (5, 10), (6, 10), (10, 8), (8, 9), (15, 10), (15, 6), (3, 15), (15, 8), (5, 15), (15, 3), (15, 6), (15, 6), (15, 8), (3, 15), (15, 3), (5, 15), (5, 15), (5, 15), (8, 15), (5, 15), (10, 15), (5, 15), (10, 15), (8, 15), (13, 15), (15, 3), (12, 15), (3, 15), (3, 8)]

WEIGHTS = {2: (0, 21, 43, 64), 3: (0, 9, 18, 27, 37, 46, 55, 64),
           4: (0, 4, 9, 13, 17, 21, 26, 30, 34, 38, 43, 47, 51, 55, 60, 64)}

# subsets, partition bits, rotation bits, index selection bit, colour bits, alpha bits (0: opaque), p-bits (none,
# one per endpoint, one per subset), index bits, second index bits (0: none)
_NONE, _EACH, _SHARED = 0, 1, 2
MODES = [
    {"subsets": 3, "partition": 4, "rotation": 0, "select": 0, "color": 4, "alpha": 0, "pbits": _EACH, "index": 3, "index2": 0},
    {"subsets": 2, "partition": 6, "rotation": 0, "select": 0, "color": 6, "alpha": 0, "pbits": _SHARED, "index": 3, "index2": 0},
    {"subsets": 3, "partition": 6, "rotation": 0, "select": 0, "color": 5, "alpha": 0, "pbits": _NONE, "index": 2, "index2": 0},
    {"subsets": 2, "partition": 6, "rotation": 0, "select": 0, "color": 7, "alpha": 0, "pbits": _EACH, "index": 2, "index2": 0},
    {"subsets": 1, "partition": 0, "rotation": 2, "select": 1, "color": 5, "alpha": 6, "pbits": _NONE, "index": 2, "index2": 3},
    {"subsets": 1, "partition": 0, "rotation": 2, "select": 0, "color": 7, "alpha": 8, "pbits": _NONE, "index": 2, "index2": 2},
    {"subsets": 1, "partition": 0, "rotation": 0, "select": 0, "color": 7, "alpha": 7, "pbits": _EACH, "index": 4, "index2": 0},
    {"subsets": 2, "partition": 6, "rotation": 0, "select": 0, "color": 5, "alpha": 5, "pbits": _EACH, "index": 2, "index2": 0},
]

_SUBSET = {2: numpy.array([[int(c) for c in row] for row in PARTITIONS2], dtype=numpy.int64),
           3: numpy.array([[int(c) for c in row] for row in PARTITIONS3], dtype=numpy.int64)}
_ANCHOR = {2: numpy.array([(0, a) for a in ANCHORS2], dtype=numpy.int64),
           3: numpy.array([(0,) + a for a in ANCHORS3], dtype=numpy.int64)}


def _read(bits, position, count):
    """The unsigned values of `count` bits starting at stream bit `position` (the same for every block)."""
    value = numpy.zeros(len(bits), dtype=numpy.int64)
    for k in range(count):
        value |= bits[:, position + k].astype(numpy.int64) << k
    return value


def _indices(bits, position, width, anchors):
    """The 16 indices of `width` bits each (an anchor texel has one bit less) that start at the per-block bit
    `position` (N,), and the bit where they end (N,)."""
    count = len(bits)
    size = numpy.full((count, 16), width, dtype=numpy.int64)
    for k in range(anchors.shape[1]):
        size[numpy.arange(count), anchors[:, k]] -= 1
    start = position[:, None] + numpy.cumsum(size, axis=1) - size
    values = numpy.zeros((count, 16), dtype=numpy.int64)
    rows = numpy.arange(count)[:, None]
    for k in range(width):
        values |= (bits[rows, numpy.minimum(start + k, 127)].astype(numpy.int64) << k) * (k < size)
    return values, position + size.sum(axis=1)


def _interpolate(low, high, weight):
    return ((64 - weight) * low + weight * high + 32) >> 6


def _read_header(bits, mode, number):
    """The partition, rotation and index selection bit (each (N,) and zero when the mode has none), and the bit
    where the endpoints begin."""
    count = len(bits)
    position = number + 1
    fields = []
    for size in (mode["partition"], mode["rotation"], mode["select"]):
        if size:
            fields.append(_read(bits, position, size))
            position += size
        else:
            fields.append(numpy.zeros(count, dtype=numpy.int64))
    return fields[0], fields[1], fields[2], position


def _read_endpoints(bits, mode, position):
    """The endpoints (N, 2 * subsets, 4) expanded to 8 bits per channel, and the bit where the indices begin."""
    count, ends = len(bits), mode["subsets"] * 2
    precision = [mode["color"]] * 3 + ([mode["alpha"]] if mode["alpha"] else [])
    raw = numpy.zeros((count, ends, 4), dtype=numpy.int64)
    for channel, size in enumerate(precision):
        for end in range(ends):
            raw[:, end, channel] = _read(bits, position, size)
            position += size
    raw, position = _add_pbits(bits, mode, raw, position)
    extra = 1 if mode["pbits"] else 0
    endpoints = numpy.full((count, ends, 4), 255, dtype=numpy.int64)
    for channel, size in enumerate(precision):
        n = size + extra
        value = raw[:, :, channel]
        endpoints[:, :, channel] = (value << (8 - n)) | (value >> (2 * n - 8))
    return endpoints, position


def _add_pbits(bits, mode, raw, position):
    """`raw` with each endpoint's p-bit (its own, or its subset's shared one) appended as a low bit."""
    if mode["pbits"] == _EACH:
        for end in range(raw.shape[1]):
            raw[:, end, :] = (raw[:, end, :] << 1) | _read(bits, position, 1)[:, None]
            position += 1
    elif mode["pbits"] == _SHARED:
        for subset in range(mode["subsets"]):
            shared = _read(bits, position, 1)[:, None]
            position += 1
            for end in (2 * subset, 2 * subset + 1):
                raw[:, end, :] = (raw[:, end, :] << 1) | shared
    return raw, position


def _weights(values, width):
    return numpy.array(WEIGHTS[width], dtype=numpy.int64)[values]


def _blend(mode, low, high, first, second, select):
    """The texels (N, 16, 4) between the endpoints by the index sets: one set for every channel, or for mode 4 and 5
    a second set for alpha. Mode 4's selection bit says which of its 2 bit and 3 bit sets colour uses; mode 5's two
    sets are the same size and colour always uses the first."""
    primary = _weights(first, mode["index"])
    if second is None:
        return _interpolate(low, high, primary[:, :, None])
    secondary = _weights(second, mode["index2"])
    swap = (select == 1)[:, None]
    color_weight = numpy.where(swap, secondary, primary)
    alpha_weight = numpy.where(swap, primary, secondary)
    texels = numpy.empty_like(low)
    texels[:, :, :3] = _interpolate(low[:, :, :3], high[:, :, :3], color_weight[:, :, None])
    texels[:, :, 3] = _interpolate(low[:, :, 3], high[:, :, 3], alpha_weight)
    return texels


def _rotate(texels, rotation):
    """Swap alpha with red, green or blue for the blocks whose rotation is 1, 2 or 3."""
    for channel in range(3):
        chosen = rotation == channel + 1
        if chosen.any():
            kept = texels[chosen, :, channel].copy()
            texels[chosen, :, channel] = texels[chosen, :, 3]
            texels[chosen, :, 3] = kept


def _decode_mode(bits, number):
    """RGBA texels (N, 16, 4) of the blocks (as bit rows, N by 128) that are all in mode `number`."""
    mode = MODES[number]
    count, subsets = len(bits), mode["subsets"]
    partition, rotation, select, position = _read_header(bits, mode, number)
    endpoints, position = _read_endpoints(bits, mode, position)
    if subsets == 1:
        subset = numpy.zeros((count, 16), dtype=numpy.int64)
        anchors = numpy.zeros((count, 1), dtype=numpy.int64)
    else:
        subset = _SUBSET[subsets][partition]
        anchors = _ANCHOR[subsets][partition]
    first, position = _indices(bits, numpy.full(count, position), mode["index"], anchors)
    second = _indices(bits, position, mode["index2"], anchors[:, :1])[0] if mode["index2"] else None
    rows = numpy.arange(count)[:, None]
    texels = _blend(mode, endpoints[rows, 2 * subset], endpoints[rows, 2 * subset + 1], first, second, select)
    _rotate(texels, rotation)
    return texels


def decode(data, width, height):
    """An RGBA uint8 picture (height, width, 4) of BC7 data (16 bytes for each 4 by 4 texels, rows of blocks from the
    top, each block's texels row by row), width and height rounded up to whole blocks, then cropped."""
    across, down = (width + 3) // 4, (height + 3) // 4
    blocks = numpy.frombuffer(bytes(data), dtype=numpy.uint8, count=across * down * 16).reshape(-1, 16)
    out = numpy.zeros((across * down, 16, 4), dtype=numpy.uint8)
    first = blocks[:, 0]
    # the mode is the position of the lowest set bit of the first byte; zero is reserved and stays all zeros
    lowest = first & (-first.astype(numpy.int16)).astype(numpy.uint8)
    for number in range(8):
        chosen = numpy.nonzero(lowest == 1 << number)[0]
        if len(chosen):
            bits = numpy.unpackbits(blocks[chosen], axis=1, bitorder="little")
            out[chosen] = _decode_mode(bits, number).astype(numpy.uint8)
    picture = out.reshape(down, across, 4, 4, 4).transpose(0, 2, 1, 3, 4).reshape(down * 4, across * 4, 4)
    return picture[:height, :width].copy()
