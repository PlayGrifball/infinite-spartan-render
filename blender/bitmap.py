"""A bitmap tag's first picture (its largest mip) as RGBA bytes, for the few formats the court's extras need: the tag
as the dump tool's probe writes it (header included). Pure; environment_dump.py calls it.

The tag's layout is TheHaloArchive/TagStructs' Structs/bitm.xml (BitmapGroup, its "bitmaps" block at 0xD4 of
BitmapData elements: width @0, height @2, format @8, mipmap count @0xC). The pixels are the tag's last bytes, every
mip of the first bitmap from the largest down (checked on the beam's picture, bitm -1520873208: read the other way
round its rows break apart at the mip edges)."""
import struct
import zlib

import numpy

from dws import TagFile

BITMAPS = 0xD4
BC3, R16_UNORM_RRR0 = 16, 32  # BitmapFormat: bc3_unorm (dxt5), r16_unorm_rrr0 (L16)
BYTES_PER_BLOCK = {BC3: 16}
BYTES_PER_PIXEL = {R16_UNORM_RRR0: 2}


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
        raise ValueError("the tag has no bitmap")
    width, height = struct.unpack_from("<HH", data, at)
    fmt = struct.unpack_from("<H", data, at + 8)[0]
    mips = data[at + 0xC]
    return width, height, fmt, max(1, mips)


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


def decode(data):
    """The tag's first bitmap's largest mip as uint8 RGBA (height, width, 4). ValueError for a format not read here."""
    width, height, fmt, mips = describe(data)
    if fmt not in BYTES_PER_BLOCK and fmt not in BYTES_PER_PIXEL:
        raise ValueError(f"bitmap format {fmt} is not read here")
    total = sum(mip_bytes(fmt, max(1, width >> m), max(1, height >> m)) for m in range(mips))
    if total > len(data):
        raise ValueError("the tag is shorter than its pixels")
    first = data[len(data) - total:][:mip_bytes(fmt, width, height)]
    if fmt == BC3:
        rgba = decode_bc3(first, width, height)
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
