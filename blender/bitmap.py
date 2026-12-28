"""A bitmap tag's first picture (its largest mip) as RGBA bytes, for the few formats the court's extras need: the tag
as the dump tool's probe writes it (header included). Pure; environment_dump.py calls it.

The tag's layout is TheHaloArchive/TagStructs' Structs/bitm.xml (BitmapGroup, its "bitmaps" block at 0xD4 of
BitmapData elements: width @0, height @2, format @8, mipmap count @0xC). The pixels are the tag's last section, whose
size its header gives: every mip of the first bitmap from the largest down, often one more of them than its count says
(counted back from the tag's end by that count, such a picture began one smallest mip too early: 36 pixels of 512
sideways in an array of nine, and a round glow of the beam a tenth of its height off its middle). Largest first is checked on the beam's picture, bitm -1520873208: read the other way
round its rows break apart at the mip edges. A bigger bitmap keeps its pixels in resource chunks of its own instead
(the dump tool's probe writes them beside the tag as <tag>_resource_<n>.bin): one chunk a mip from the mip tail up, so
the largest mip is the chunk of exactly its size.

Formats: BC1 (dxt1), BC3 (dxt5), BC7 (bc7.py), BC5 signed (bc5_snorm: a UV distortion map's two signed channels, written as
128 + 127·value in red and green, to the nearest step; blue 128, alpha 255), r16 grey and ay8 grey (the value in every
channel; written opaque, so that nothing that reads the picture weighs its colours by it)."""
import struct
import zlib

import numpy

import bc7
from dws import TagFile

BITMAPS = 0xD4
# The header's word with the size of the tag's last section, its pixels (0 in a tag without them)
PIXEL_SECTION = 0x44
AY8, BGRA8, BC1, BC3, R16_UNORM_RRR0, BC5_SNORM, BC7 = 2, 11, 14, 16, 32, 39, 49  # BitmapFormat: ay8, a8r8g8b8, bc1_unorm (dxt1), bc3_unorm (dxt5), r16_unorm_rrr0 (L16), bc5_snorm (dxn), bc7_unorm
BYTES_PER_BLOCK = {BC1: 8, BC3: 16, BC5_SNORM: 16, BC7: 16}
BYTES_PER_PIXEL = {AY8: 1, R16_UNORM_RRR0: 2, BGRA8: 4}
LINEAR_CURVE, SRGB_CURVE = 3, 5  # BitmapCurve: linear, sRGB
NO_BITMAP = "the tag has no bitmap"


def mip_bytes(fmt, width, height):
    """The bytes of one mip of a size."""
    if fmt in BYTES_PER_BLOCK:
        return max(1, (width + 3) // 4) * max(1, (height + 3) // 4) * BYTES_PER_BLOCK[fmt]
    return width * height * BYTES_PER_PIXEL[fmt]


def describe(data):
    """The first bitmap's width, height, format and mipmap count. ValueError for a tag without one."""
    tag = TagFile(data)
    index, _, _ = tag.main()
    at, count = tag.elements(index, BITMAPS)
    if at is None or not count:
        raise ValueError(NO_BITMAP)
    width, height = struct.unpack_from("<HH", data, at)
    fmt = struct.unpack_from("<H", data, at + 8)[0]
    mips = data[at + 0xC]
    return width, height, fmt, max(1, mips)


def curve(data):
    """The first bitmap's curve (BitmapData's curve byte @0xD): "srgb" (5: the sampler turns its colours linear), "linear"
    (3: its values are numbers, a distortion map's) or the number itself for another."""
    tag = TagFile(data)
    index, _, _ = tag.main()
    at, count = tag.elements(index, BITMAPS)
    if at is None or not count:
        raise ValueError(NO_BITMAP)
    return {SRGB_CURVE: "srgb", LINEAR_CURVE: "linear"}.get(data[at + 0xD], data[at + 0xD])


def _rgb565(v):
    return numpy.stack([(v >> 11) & 31, (v >> 5) & 63, v & 31], axis=-1) * (255 / numpy.array([31, 63, 31]))


def decode_bc3(block_bytes, width, height):
    """BC3 (DXT5) blocks to float RGBA 0-255, (height, width, 4)."""
    blocks = numpy.frombuffer(block_bytes, dtype=numpy.uint8).reshape(-1, 16)
    a0, a1 = blocks[:, 0].astype(float), blocks[:, 1].astype(float)
    # 8-alpha mode when a0 > a1, else 6 steps and 0, 255
    eight = numpy.stack([a0, a1] + [((7 - i) * a0 + i * a1) / 7 for i in range(1, 7)], axis=-1)
    six = numpy.stack([a0, a1] + [((5 - i) * a0 + i * a1) / 5 for i in range(1, 5)] + [numpy.zeros_like(a0), numpy.full_like(a0, 255)], axis=-1)
    alphas = numpy.where((a0 > a1)[:, None], eight, six)
    alpha_bits = numpy.zeros(len(blocks), dtype=numpy.uint64)
    for k in range(6):
        alpha_bits |= blocks[:, 2 + k].astype(numpy.uint64) << numpy.uint64(8 * k)
    alpha_index = ((alpha_bits[:, None] >> (numpy.arange(16, dtype=numpy.uint64) * numpy.uint64(3))) & numpy.uint64(7)).astype(int)
    c0 = blocks[:, 8].astype(int) | blocks[:, 9].astype(int) << 8
    c1 = blocks[:, 10].astype(int) | blocks[:, 11].astype(int) << 8
    p0, p1 = _rgb565(c0), _rgb565(c1)
    colours = numpy.stack([p0, p1, (2 * p0 + p1) / 3, (p0 + 2 * p1) / 3], axis=1)
    colour_bits = blocks[:, 12:16].astype(numpy.uint32)
    colour_bits = colour_bits[:, 0] | colour_bits[:, 1] << 8 | colour_bits[:, 2] << 16 | colour_bits[:, 3] << 24
    colour_index = (colour_bits[:, None] >> (numpy.arange(16, dtype=numpy.uint32) * 2)) & 3
    rows = numpy.arange(len(blocks))[:, None]
    rgb = colours[rows, colour_index]
    a = alphas[rows, alpha_index]
    texels = numpy.concatenate([rgb, a[..., None]], axis=-1).reshape(-1, 4, 4, 4)
    across = max(1, (width + 3) // 4)
    picture = texels.reshape(-1, across, 4, 4, 4).transpose(0, 2, 1, 3, 4).reshape(-1, across * 4, 4)
    return picture[:height, :width]


def decode_bc1(block_bytes, width, height):
    """BC1 (DXT1) blocks to float RGBA 0-255: four colours when the first end point is the greater, else three and a
    transparent black."""
    blocks = numpy.frombuffer(block_bytes, dtype=numpy.uint8).reshape(-1, 8)
    c0 = blocks[:, 0].astype(int) | blocks[:, 1].astype(int) << 8
    c1 = blocks[:, 2].astype(int) | blocks[:, 3].astype(int) << 8
    p0, p1 = _rgb565(c0), _rgb565(c1)
    four = (c0 > c1)[:, None]
    third = numpy.where(four, (2 * p0 + p1) / 3, (p0 + p1) / 2)
    fourth = numpy.where(four, (p0 + 2 * p1) / 3, 0)
    colours = numpy.stack([p0, p1, third, fourth], axis=1)
    alphas = numpy.stack([numpy.full(len(blocks), 255.0)] * 3 + [numpy.where(four[:, 0], 255.0, 0.0)], axis=1)
    bits = blocks[:, 4:8].astype(numpy.uint32)
    bits = bits[:, 0] | bits[:, 1] << 8 | bits[:, 2] << 16 | bits[:, 3] << 24
    index = (bits[:, None] >> (numpy.arange(16, dtype=numpy.uint32) * 2)) & 3
    rows = numpy.arange(len(blocks))[:, None]
    texels = numpy.concatenate([colours[rows, index], alphas[rows, index][..., None]], axis=-1)
    across = max(1, (width + 3) // 4)
    picture = texels.reshape(-1, across, 4, 4, 4).transpose(0, 2, 1, 3, 4).reshape(-1, across * 4, 4)
    return picture[:height, :width]


def decode_bc4_snorm(block_bytes):
    """BC4 signed blocks (8 bytes each) to values -1..1, (blocks, 16): endpoints int8 (-128 reads as -127), 8 steps when
    the first is the greater, else 6 steps and -1, 1."""
    blocks = numpy.frombuffer(block_bytes, dtype=numpy.uint8).reshape(-1, 8)
    e0 = numpy.maximum(blocks[:, 0].astype(numpy.int8).astype(float), -127)
    e1 = numpy.maximum(blocks[:, 1].astype(numpy.int8).astype(float), -127)
    eight = numpy.stack([e0, e1] + [((7 - i) * e0 + i * e1) / 7 for i in range(1, 7)], axis=-1)
    six = numpy.stack([e0, e1] + [((5 - i) * e0 + i * e1) / 5 for i in range(1, 5)] + [numpy.full_like(e0, -127), numpy.full_like(e0, 127)], axis=-1)
    steps = numpy.where((e0 > e1)[:, None], eight, six)
    bits = numpy.zeros(len(blocks), dtype=numpy.uint64)
    for k in range(6):
        bits |= blocks[:, 2 + k].astype(numpy.uint64) << numpy.uint64(8 * k)
    index = ((bits[:, None] >> (numpy.arange(16, dtype=numpy.uint64) * numpy.uint64(3))) & numpy.uint64(7)).astype(int)
    return steps[numpy.arange(len(blocks))[:, None], index] / 127.0


def decode_bc5_snorm(block_bytes, width, height):
    """BC5 signed (two BC4 signed channels a block) to RGBA 0-255: 128 + 127·value in red and green, blue 128, alpha 255."""
    blocks = numpy.frombuffer(block_bytes, dtype=numpy.uint8).reshape(-1, 16)
    red, green = decode_bc4_snorm(blocks[:, :8].tobytes()), decode_bc4_snorm(blocks[:, 8:].tobytes())
    texels = numpy.stack([128 + 127 * red, 128 + 127 * green, numpy.full_like(red, 128), numpy.full_like(red, 255)], axis=-1)
    across = max(1, (width + 3) // 4)
    picture = texels.reshape(-1, across, 4, 4, 4).transpose(0, 2, 1, 3, 4).reshape(-1, across * 4, 4)
    return picture[:height, :width]


def pixels_at(data, total):
    """Where the pixels start, for a bitmap whose mips by its count take `total` bytes: at the tag's pixel section (the
    last of the four section sizes in its header), else, for a tag that says no size, that far from its end.
    ValueError when what there is does not hold them."""
    section = struct.unpack_from("<I", data, PIXEL_SECTION)[0]
    start = len(data) - (section or total)
    if start < 0 or 0 < section < total:
        raise ValueError("the tag does not hold every mip")
    return start


def layers(data):
    """How many pictures the first bitmap holds: a 2D array's layers (its depth byte @4, type 3 @6), else 1."""
    tag = TagFile(data)
    index, _, _ = tag.main()
    at, count = tag.elements(index, BITMAPS)
    if at is None or not count:
        raise ValueError(NO_BITMAP)
    return max(1, data[at + 4]) if data[at + 6] == 3 else 1


def decode_layers(data):
    """Every layer of a 2D array bitmap (a flipbook's frames) at its largest mip, as uint8 RGBA (height, width, 4) each.
    The pixels are the tag's last section, mip by mip from the largest, each mip every layer in turn (checked on the
    steam's flipbook, bitm 631483598: read layer by layer its frames break into pieces). BC7, and BC5 signed (a map of how a
    flipbook moves from frame to frame)."""
    width, height, fmt, mips = describe(data)
    count = layers(data)
    if fmt not in (BC7, BC5_SNORM):
        raise ValueError(f"array bitmap format {fmt} is not read here")
    sizes = [mip_bytes(fmt, max(1, width >> m), max(1, height >> m)) for m in range(mips)]
    total = sum(sizes) * count
    tail = data[pixels_at(data, total):]
    blocks = [tail[i * sizes[0]:(i + 1) * sizes[0]] for i in range(count)]
    if fmt == BC5_SNORM:
        return [numpy.round(decode_bc5_snorm(each, width, height)).astype(numpy.uint8) for each in blocks]
    return [bc7.decode(each, width, height) for each in blocks]


def shrink(picture, step):
    """A picture (h, w, 4 uint8) made `step` times smaller each way: the average of each step x step block."""
    h, w, _ = picture.shape
    h, w = h // step * step, w // step * step
    small = picture[:h, :w].reshape(h // step, step, w // step, step, 4).mean(axis=(1, 3))
    return numpy.round(small).astype(numpy.uint8)


def atlas(frames, side, columns):
    """Frames (each (h, w, 4) uint8) shrunk to `side` pixels square (an average of whole blocks) and laid in a grid of
    `columns`, left to right then top to bottom: a flipbook as one picture. Unused cells are clear."""
    rows = -(-len(frames) // columns)
    out = numpy.zeros((rows * side, columns * side, 4), numpy.uint8)
    for i, frame in enumerate(frames):
        h, w, _ = frame.shape
        step = max(1, h // side)
        small = frame[:side * step, :side * step].reshape(side, step, side, step, 4).mean(axis=(1, 3))
        r, c = divmod(i, columns)
        out[r * side:(r + 1) * side, c * side:(c + 1) * side] = numpy.round(small).astype(numpy.uint8)
    return out


def largest_mip(data, fmt, width, height, mips, resources=()):
    """The bytes of the largest mip: the resource chunk of exactly its size, else the tag's last bytes (every mip,
    the largest first). ValueError when neither holds it."""
    size = mip_bytes(fmt, width, height)
    for chunk in resources:
        if len(chunk) == size:
            return chunk
    total = sum(mip_bytes(fmt, max(1, width >> m), max(1, height >> m)) for m in range(mips))
    if resources:
        raise ValueError("neither the tag nor its resource chunks hold the largest mip")
    return data[pixels_at(data, total):][:size]


def decode(data, resources=(), mip=0):
    """The tag's first bitmap's largest mip as uint8 RGBA (height, width, 4), its pixels from the tag or from its
    resource chunks (bytes each). With `mip`, that smaller mip instead (each a half of the one before), which must be a
    resource chunk of its own. ValueError for a format not read here, or a mip the chunks do not hold."""
    width, height, fmt, mips = describe(data)
    if fmt not in BYTES_PER_BLOCK and fmt not in BYTES_PER_PIXEL:
        raise ValueError(f"bitmap format {fmt} is not read here")
    if mip:
        width, height = max(1, width >> mip), max(1, height >> mip)
        size = mip_bytes(fmt, width, height)
        first = next((chunk for chunk in resources if len(chunk) == size), None)
        if first is None:
            raise ValueError(f"no resource chunk holds mip {mip}")
    else:
        first = largest_mip(data, fmt, width, height, mips, resources)
    if fmt == BC3:
        rgba = decode_bc3(first, width, height)
    elif fmt == BC1:
        rgba = decode_bc1(first, width, height)
    elif fmt == BC7:
        return bc7.decode(first, width, height)
    elif fmt == BGRA8:
        return numpy.frombuffer(first, numpy.uint8).reshape(height, width, 4)[:, :, [2, 1, 0, 3]].copy()
    elif fmt == AY8:
        grey = numpy.frombuffer(first, numpy.uint8).reshape(height, width)
        return numpy.stack([grey, grey, grey, numpy.full_like(grey, 255)], axis=-1)
    elif fmt == BC5_SNORM:
        rgba = decode_bc5_snorm(first, width, height)
    else:
        grey = numpy.frombuffer(first, dtype="<u2").reshape(height, width) / 257.0
        # r16_unorm_rrr0: the value in red, green and blue, alpha 0 (shown here as the value itself, so a picture
        # of it is not empty; its shader reads the colour)
        rgba = numpy.stack([grey, grey, grey, grey], axis=-1)
    return numpy.clip(numpy.round(rgba), 0, 255).astype(numpy.uint8)


def encode_png(rgba8):
    """A PNG (bytes) of an (h, w, 4) uint8 picture."""
    height, width, _ = rgba8.shape
    raw = b"".join(b"\0" + rgba8[y].tobytes() for y in range(height))

    def chunk(kind, body):
        return struct.pack(">I", len(body)) + kind + body + struct.pack(">I", zlib.crc32(kind + body) & 0xFFFFFFFF)

    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 6, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(raw, 9)) + chunk(b"IEND", b""))
