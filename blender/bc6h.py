"""Decoding of BC6H (unsigned half-float) blocks, the format the game stores its HDR cube maps in. Pure numpy.

The format is Microsoft's BC6H (DXGI_FORMAT_BC6H_UF16): fourteen modes, one or two subsets, 3 or 4 bit indices.
"""
import numpy

# (the mode's low bits and how many of them, transformed, partitions, base bits, delta bits r g b, fields)
# A field is a name and its bits: "rw9:0" is the bits 9 to 0 of rw in the stream, lowest first; "rw10:15" is the bits
# 15 down to 10, the highest first (the format writes some fields reversed).
_TWO = 82
_ONE = 65


def _mode(low, count, transformed, subsets, base, delta, layout):
    return {"low": low, "count": count, "transformed": transformed, "subsets": subsets, "base": base, "delta": delta,
            "fields": [_field(token) for token in layout.split()]}


def _field(token):
    name = token.rstrip("0123456789:")
    bits = token[len(name):]
    if ":" in bits:
        hi, lo = (int(x) for x in bits.split(":"))
        order = range(lo, hi + 1) if hi >= lo else range(lo, hi - 1, -1)
    else:
        order = [int(bits)]
    return name, list(order)


MODES = [
    _mode(0x00, 2, True, 2, 10, (5, 5, 5), "m1:0 gy4 by4 bz4 rw9:0 gw9:0 bw9:0 rx4:0 gz4 gy3:0 gx4:0 bz0 gz3:0 bx4:0 bz1 by3:0 ry4:0 bz2 rz4:0 bz3 d4:0"),
    _mode(0x01, 2, True, 2, 7, (6, 6, 6), "m1:0 gy5 gz4 gz5 rw6:0 bz0 bz1 by4 gw6:0 by5 bz2 gy4 bw6:0 bz3 bz5 bz4 rx5:0 gy3:0 gx5:0 gz3:0 bx5:0 by3:0 ry5:0 rz5:0 d4:0"),
    _mode(0x02, 5, True, 2, 11, (5, 4, 4), "m4:0 rw9:0 gw9:0 bw9:0 rx4:0 rw10 gy3:0 gx3:0 gw10 bz0 gz3:0 bx3:0 bw10 bz1 by3:0 ry4:0 bz2 rz4:0 bz3 d4:0"),
    _mode(0x06, 5, True, 2, 11, (4, 5, 4), "m4:0 rw9:0 gw9:0 bw9:0 rx3:0 rw10 gz4 gy3:0 gx4:0 gw10 gz3:0 bx3:0 bw10 bz1 by3:0 ry3:0 bz0 bz3 rz3:0 gy4 bz2 d4:0"),
    _mode(0x0A, 5, True, 2, 11, (4, 4, 5), "m4:0 rw9:0 gw9:0 bw9:0 rx3:0 rw10 by4 gy3:0 gx3:0 gw10 bz0 gz3:0 bx4:0 bw10 by3:0 ry3:0 bz1 bz3 rz3:0 bz4 bz2 d4:0"),
    _mode(0x0E, 5, True, 2, 9, (5, 5, 5), "m4:0 rw8:0 by4 gw8:0 gy4 bw8:0 bz4 rx4:0 gz4 gy3:0 gx4:0 bz0 gz3:0 bx4:0 bz1 by3:0 ry4:0 bz2 rz4:0 bz3 d4:0"),
    _mode(0x12, 5, True, 2, 8, (6, 5, 5), "m4:0 rw7:0 gz4 by4 gw7:0 bz2 gy4 bw7:0 bz3 bz4 rx5:0 gy3:0 gx4:0 bz1 gz3:0 bx4:0 bz0 by3:0 ry5:0 rz5:0 d4:0"),
    _mode(0x16, 5, True, 2, 8, (5, 6, 5), "m4:0 rw7:0 bz0 by4 gw7:0 gy5 gy4 bw7:0 gz5 bz4 rx4:0 gz4 gy3:0 gx5:0 gz3:0 bx4:0 bz1 by3:0 ry4:0 bz2 rz4:0 bz3 d4:0"),
    _mode(0x1A, 5, True, 2, 8, (5, 5, 6), "m4:0 rw7:0 bz1 by4 gw7:0 by5 gy4 bw7:0 bz5 bz4 rx4:0 gz4 gy3:0 gx4:0 bz0 gz3:0 bx5:0 by3:0 ry4:0 bz3 rz4:0 bz2 d4:0"),
    _mode(0x1E, 5, False, 2, 6, (6, 6, 6), "m4:0 rw5:0 gz4 bz0 bz1 by4 gw5:0 gy5 by5 bz2 gy4 bw5:0 gz5 bz3 bz5 bz4 rx5:0 gy3:0 gx5:0 gz3:0 bx5:0 by3:0 ry5:0 rz5:0 d4:0"),
    _mode(0x03, 5, False, 1, 10, (10, 10, 10), "m4:0 rw9:0 gw9:0 bw9:0 rx9:0 gx9:0 bx9:0"),
    _mode(0x07, 5, True, 1, 11, (9, 9, 9), "m4:0 rw9:0 gw9:0 bw9:0 rx8:0 rw10 gx8:0 gw10 bx8:0 bw10"),
    _mode(0x0B, 5, True, 1, 12, (8, 8, 8), "m4:0 rw9:0 gw9:0 bw9:0 rx7:0 rw10:11 gx7:0 gw10:11 bx7:0 bw10:11"),
    _mode(0x0F, 5, True, 1, 16, (4, 4, 4), "m4:0 rw9:0 gw9:0 bw9:0 rx3:0 rw10:15 gx3:0 gw10:15 bx3:0 bw10:15"),
]

WEIGHTS3 = (0, 9, 18, 27, 37, 46, 55, 64)
WEIGHTS4 = (0, 4, 9, 13, 17, 21, 26, 30, 34, 38, 43, 47, 51, 55, 60, 64)


def mode_of(block):
    """The mode (index into MODES) a 128-bit block is in, or None for a reserved one."""
    for index, mode in enumerate(MODES):
        if block & ((1 << mode["count"]) - 1) == mode["low"]:
            return index
    return None


def read_fields(block, mode):
    """The values of a block's fields, by name ("rw", "rx", ...), and the bit where its indices begin."""
    values = {}
    position = 0
    for name, order in mode["fields"]:
        for bit in order:
            values[name] = values.get(name, 0) | (((block >> position) & 1) << bit)
            position += 1
    return values, position


def _sign_extend(value, bits):
    return value - (1 << bits) if value & (1 << (bits - 1)) else value


def _unquantize(value, bits):
    if bits >= 15:
        return value
    if value == 0:
        return 0
    if value == (1 << bits) - 1:
        return 0xFFFF
    return ((value << 15) + 0x4000) >> (bits - 1)


def endpoints(block, mode):
    """The block's endpoints as 16-bit integers: a list (one pair for each subset) of ((r, g, b), (r, g, b)), and the
    position of its indices."""
    values, position = read_fields(block, mode)
    base, delta = mode["base"], mode["delta"]
    mask = (1 << base) - 1
    points = {}
    for channel, letter in enumerate("rgb"):
        points[("w", channel)] = values.get(letter + "w", 0)
        for name in "xyz":
            raw = values.get(letter + name, 0)
            if mode["transformed"]:
                raw = (points[("w", channel)] + _sign_extend(raw, delta[channel])) & mask
            elif mode["subsets"] == 1 and name != "x":
                raw = 0
            points[(name, channel)] = raw
    names = "wxyz" if mode["subsets"] == 2 else "wx"
    pairs = []
    for first in range(0, len(names), 2):
        pair = tuple(tuple(_unquantize(points[(name, c)], base) for c in range(3)) for name in names[first:first + 2])
        pairs.append(pair)
    return pairs, position, values


def _finish(value):
    return (value * 31) >> 6


# The 32 ways to cut a block in two (the same as BC7's first 32), and the pixel that is the second subset's anchor
PARTITIONS = [
    "0011001100110011", "0001000100010001", "0111011101110111", "0001001100110111",
    "0000000100010011", "0011011101111111", "0001001101111111", "0000000100110111",
    "0000000000010011", "0011011111111111", "0000000101111111", "0000000000010111",
    "0001011111111111", "0000000011111111", "0000111111111111", "0000000000001111",
    "0000100011101111", "0111000100000000", "0000000010001110", "0111001100010000",
    "0011000100000000", "0000100011001110", "0000000010001100", "0111001100110001",
    "0011000100010000", "0000100010001100", "0110011001100110", "0011011001101100",
    "0001011111101000", "0000111111110000", "0111000110001110", "0011100110011100",
]
ANCHORS = [15, 15, 15, 15, 15, 15, 15, 15, 15, 15, 15, 15, 15, 15, 15, 15,
           15, 2, 8, 2, 2, 8, 8, 15, 2, 8, 2, 2, 8, 8, 2, 2]


def decode_block(block):
    """16 pixels of (r, g, b) as half-float bit patterns (a list of 16 triples), or None for a reserved mode."""
    index = mode_of(block)
    if index is None:
        return None
    mode = MODES[index]
    pairs, position, values = endpoints(block, mode)
    two = mode["subsets"] == 2
    width = 3 if two else 4
    weights = WEIGHTS3 if two else WEIGHTS4
    subset = [int(c) for c in PARTITIONS[values["d"]]] if two else [0] * 16
    anchors = {0, ANCHORS[values["d"]]} if two else {0}
    pixels = []
    for pixel in range(16):
        bits = width - 1 if pixel in anchors else width  # an anchor's top bit is implied
        weight = weights[(block >> position) & ((1 << bits) - 1)]
        position += bits
        low, high = pairs[subset[pixel]]
        pixels.append(tuple(_finish((low[c] * (64 - weight) + high[c] * weight + 32) >> 6) for c in range(3)))
    return pixels


def decode(data, width, height):
    """A float32 picture (height, width, 3) of BC6H data (16 bytes for each 4 by 4 pixels, rows of blocks from the top),
    and the number of blocks of a reserved mode (left black)."""
    across, down = (width + 3) // 4, (height + 3) // 4
    out = numpy.zeros((down * 4, across * 4, 3), dtype=numpy.uint16)
    odd = 0
    for number in range(across * down):
        block = int.from_bytes(data[number * 16:number * 16 + 16], "little")
        pixels = decode_block(block)
        if pixels is None:
            odd += 1
            continue
        y, x = divmod(number, across)
        out[y * 4:y * 4 + 4, x * 4:x * 4 + 4] = numpy.array(pixels, dtype=numpy.uint16).reshape(4, 4, 3)
    return out.view(numpy.float16)[:height, :width].astype(numpy.float32), odd
