import struct
import zlib

import numpy
import pytest

import bitmap

HEADER = 80


def bitmap_tag(width, height, fmt, mips, pixels, depth=1, kind=0):
    """A bitm tag as the dump tool's probe writes it: the main struct (0xE8 bytes) with one BitmapData element in a
    block the struct table hangs on its "bitmaps" field, then the pixels as the tag's last bytes."""
    main_size, element = 0xE8, 0x28
    blocks = [(main_size, 1, 0), (element, 1, main_size)]
    structs = [(0, 0, 0, -1, 0), (1, 0, 1, 0, bitmap.BITMAPS)]
    header_size = HEADER + len(blocks) * 16 + len(structs) * 32
    head = struct.pack("<4sIqq", b"ucsh", 27, 0, 0) + struct.pack("<IIIIIIIIIIII", 0, len(blocks), len(structs), 0, 0, 0, 0, 0,
                                                                   header_size, 0, 0, 0) + bytes(8)
    table = b"".join(struct.pack("<IHHQ", size, 0, section, offset) for size, section, offset in blocks)
    table += b"".join(bytes(16) + struct.pack("<HHiiI", *s) for s in structs)
    main = bytearray(main_size)
    struct.pack_into("<I", main, bitmap.BITMAPS + 16, 1)
    data = bytearray(element)
    struct.pack_into("<HH", data, 0, width, height)
    struct.pack_into("<H", data, 8, fmt)
    data[0xC] = mips
    data[4], data[6] = depth, kind
    return bytes(head + table + main + data + pixels)


def bc3_block(alpha0, alpha1, alpha_indices, colour0, colour1, colour_indices):
    alpha_bits = sum(i << (3 * k) for k, i in enumerate(alpha_indices))
    colour_bits = sum(i << (2 * k) for k, i in enumerate(colour_indices))
    return bytes([alpha0, alpha1]) + alpha_bits.to_bytes(6, "little") + struct.pack("<HHI", colour0, colour1, colour_bits)


def test_bc3_reads_its_colours_and_eight_step_alpha_texel_by_texel():
    # white and black end points; texel k takes colour index k % 4 and alpha index k % 8 (a0 > a1: 8 steps)
    block = bc3_block(255, 0, [k % 8 for k in range(16)], 0xFFFF, 0x0000, [k % 4 for k in range(16)])
    picture = bitmap.decode(bitmap_tag(4, 4, bitmap.BC3, 1, block))

    assert picture.shape == (4, 4, 4)
    assert list(picture[0, 0]) == [255, 255, 255, 255]
    assert list(picture[0, 1]) == [0, 0, 0, 0]
    assert list(picture[0, 2, :3]) == [170, 170, 170]  # two thirds of the way from black: (2 * c0 + c1) / 3
    assert picture[0, 2, 3] == round(255 * 6 / 7)  # alpha step 2 of 8: (6 * a0 + a1) / 7


def test_bc3_six_step_alpha_has_its_zero_and_full():
    block = bc3_block(0, 200, [6, 7] + [0] * 14, 0, 0, [0] * 16)
    picture = bitmap.decode(bitmap_tag(4, 4, bitmap.BC3, 1, block))
    assert (picture[0, 0, 3], picture[0, 1, 3]) == (0, 255)


def test_the_largest_mip_comes_first_of_the_tags_last_bytes():
    big = bc3_block(255, 0, [0] * 16, 0xFFFF, 0xFFFF, [0] * 16) * 4  # 8 x 8: four white blocks
    small = bc3_block(0, 0, [0] * 16, 0, 0, [0] * 16)  # 4 x 4: one black block
    picture = bitmap.decode(bitmap_tag(8, 8, bitmap.BC3, 2, big + small))
    assert picture.shape == (8, 8, 4)
    assert picture.min() == 255


def test_r16_grey_is_its_value_in_every_channel():
    values = numpy.array([[0, 65535], [32896, 257]], dtype="<u2")
    picture = bitmap.decode(bitmap_tag(2, 2, bitmap.R16_UNORM_RRR0, 1, values.tobytes()))
    assert picture[:, :, 0].tolist() == [[0, 255], [128, 1]]
    assert (picture[..., 0] == picture[..., 3]).all()


def test_an_uncompressed_bitmap_has_its_blue_first_in_the_tag():
    picture = bitmap.decode(bitmap_tag(2, 1, bitmap.BGRA8, 1, bytes([1, 2, 3, 4, 5, 6, 7, 8])))
    assert picture.tolist() == [[[3, 2, 1, 4], [7, 6, 5, 8]]]


def test_a_format_not_read_here_or_a_short_tag_is_refused():
    with pytest.raises(ValueError):
        bitmap.decode(bitmap_tag(4, 4, 47, 1, bytes(16)))  # bc6h, not read here
    with pytest.raises(ValueError):
        bitmap.decode(bitmap_tag(4096, 4096, bitmap.BC3, 1, bytes(16)))


def test_the_png_is_rgba_of_the_picture():
    picture = numpy.array([[[1, 2, 3, 4], [5, 6, 7, 8]]], dtype=numpy.uint8)
    png = bitmap.encode_png(picture)
    assert png[:8] == b"\x89PNG\r\n\x1a\n"
    width, height, depth, colour = struct.unpack(">IIBB", png[16:26])
    assert (width, height, depth, colour) == (2, 1, 8, 6)
    idat = png.index(b"IDAT")
    length = struct.unpack(">I", png[idat - 4:idat])[0]
    assert zlib.decompress(png[idat + 4:idat + 4 + length]) == b"\0" + picture.tobytes()


def bc4_block(e0, e1, indices):
    bits = sum(i << (3 * k) for k, i in enumerate(indices))
    return struct.pack("<bb", e0, e1) + bits.to_bytes(6, "little")


def test_bc5_signed_reads_both_channels_as_128_plus_127_times_the_value():
    # red: e0 = 127 > e1 = -127, 8 steps (index 2: (6 * 127 - 127) / 7); green: e0 <= e1, 6 steps with -1 and 1 at 6, 7
    block = bc4_block(127, -127, [0, 1, 2] + [0] * 13) + bc4_block(-128, 0, [0, 6, 7] + [0] * 13)
    picture = bitmap.decode(bitmap_tag(4, 4, bitmap.BC5_SNORM, 1, block))
    assert picture[0, :3, 0].tolist() == [255, 1, round(128 + 127 * (6 * 127 - 127) / 7 / 127)]
    # -128 reads as -127
    assert picture[0, :3, 1].tolist() == [1, 1, 255]
    assert (picture[..., 2] == 128).all() and (picture[..., 3] == 255).all()


def test_bc7_goes_to_its_decoder():
    # mode 6 (bit 6 set first): a block whose two endpoints are all zero decodes to black, fully transparent
    block = bytes([0x40]) + bytes(15)
    picture = bitmap.decode(bitmap_tag(4, 4, bitmap.BC7, 1, block))
    assert picture.shape == (4, 4, 4) and picture.max() == 0


def test_a_bitmap_in_resource_chunks_takes_the_chunk_of_its_largest_mips_size():
    tail = bc3_block(0, 0, [0] * 16, 0, 0, [0] * 16)  # the mip tail, black
    largest = bc3_block(255, 0, [0] * 16, 0xFFFF, 0xFFFF, [0] * 16) * 4  # 8 x 8, white
    tag = bitmap_tag(8, 8, bitmap.BC3, 2, b"")
    picture = bitmap.decode(tag, [tail, largest])
    assert picture.shape == (8, 8, 4) and picture.min() == 255
    with pytest.raises(ValueError):
        bitmap.decode(tag, [tail])


def test_bc1_reads_four_colours_or_three_and_transparent_black():
    four = struct.pack("<HHI", 0xFFFF, 0x0000, 0b11100100)  # texels 0..3: white, black, 2/3 white, 1/3 white
    picture = bitmap.decode(bitmap_tag(4, 4, bitmap.BC1, 1, four))
    assert picture[0, :4, 0].tolist() == [255, 0, 170, 85] and (picture[0, :4, 3] == 255).all()
    three = struct.pack("<HHI", 0x0000, 0xFFFF, 0b11100100)  # c0 <= c1: black, white, half, transparent black
    picture = bitmap.decode(bitmap_tag(4, 4, bitmap.BC1, 1, three))
    assert picture[0, :4, 0].tolist() == [0, 255, 128, 0] and picture[0, :4, 3].tolist() == [255, 255, 255, 0]


def test_an_array_is_read_mip_by_mip_each_mip_every_layer(monkeypatch):
    # 8x8 BC7, 2 mips (64 + 16 bytes a layer), 3 layers: mip 0 of each layer first, then mip 1 of each
    mip0 = [bytes([10 + i]) * 64 for i in range(3)]
    pixels = b"".join(mip0) + bytes(16) * 3
    tag = bitmap_tag(8, 8, bitmap.BC7, 2, pixels, depth=3, kind=3)
    monkeypatch.setattr(bitmap.bc7, "decode", lambda block, w, h: numpy.full((h, w, 4), block[0], numpy.uint8))

    layers = bitmap.decode_layers(tag)

    assert bitmap.layers(tag) == 3
    assert [int(layer[0, 0, 0]) for layer in layers] == [10, 11, 12]
    # Not an array (its type is not 3): one picture whatever its depth byte says
    assert bitmap.layers(bitmap_tag(8, 8, bitmap.BC7, 1, bytes(64), depth=6)) == 1
    with pytest.raises(ValueError):
        bitmap.decode_layers(bitmap_tag(64, 64, bitmap.BC7, 2, bytes(10), depth=3, kind=3))
    with pytest.raises(ValueError):
        bitmap.decode_layers(bitmap_tag(8, 8, bitmap.BC1, 1, bytes(32), depth=2, kind=3))


def test_a_grey_byte_a_pixel_is_read_opaque():
    picture = bitmap.decode(bitmap_tag(2, 2, bitmap.AY8, 1, bytes([0, 10, 128, 255])))
    assert picture.tolist() == [[[0, 0, 0, 255], [10, 10, 10, 255]], [[128, 128, 128, 255], [255, 255, 255, 255]]]


def test_an_array_of_signed_maps_is_read_layer_by_layer():
    def block(red):
        return bytes([red, 0]) + bytes(6) + bytes(8)  # every texel its first end point

    layers = bitmap.decode_layers(bitmap_tag(4, 4, bitmap.BC5_SNORM, 1, block(127) + block(0x81), depth=2, kind=3))

    assert [layer[0, 0].tolist() for layer in layers] == [[255, 128, 128, 255], [1, 128, 128, 255]]


def test_the_curve_is_the_bitmaps_curve_byte_srgb_linear_or_its_number():
    def with_curve(value):
        tag = bytearray(bitmap_tag(4, 4, bitmap.BC1, 1, bytes(8)))
        tag[len(tag) - 8 - 0x28 + 0xD] = value
        return bytes(tag)

    assert [bitmap.curve(with_curve(v)) for v in (5, 3, 1)] == ["srgb", "linear", 1]
    with pytest.raises(ValueError):
        bitmap.curve(bitmap_tag(4, 4, bitmap.BC1, 1, bytes(8))[:80] + bytes(400))


def test_a_smaller_mip_is_read_from_the_resource_chunk_of_its_size():
    big = bc3_block(255, 0, [0] * 16, 0xFFFF, 0, [0] * 16) * 4
    small = bc3_block(255, 0, [0] * 16, 0x001F, 0, [0] * 16)
    tag = bitmap_tag(8, 8, bitmap.BC3, 2, b"")

    picture = bitmap.decode(tag, [small, big], mip=1)

    assert picture.shape == (4, 4, 4)
    assert picture[0, 0].tolist() == [0, 0, 255, 255]
    with pytest.raises(ValueError):
        bitmap.decode(tag, [big], mip=1)


def with_pixel_section(tag, size):
    """A tag whose header says how big its pixel section is, as the game's own do (the last of its four section sizes)."""
    raw = bytearray(tag)
    struct.pack_into("<I", raw, 24 + 11 * 4, size)
    return bytes(raw)


def test_the_pixels_start_where_the_tags_pixel_section_does_not_by_counting_mips_back_from_its_end():
    # 8 x 4: two blocks, white then black, and the smaller mips: the game stores one more than its count says
    white, black = struct.pack("<HHI", 0xFFFF, 0xFFFF, 0), struct.pack("<HHI", 0, 0, 0)
    pixels = white + black + black * 3
    tag = with_pixel_section(bitmap_tag(8, 4, bitmap.BC1, 3, pixels), len(pixels))

    picture = bitmap.decode(tag)

    assert picture[0, :, 0].tolist() == [255] * 4 + [0] * 4


def test_an_arrays_layers_start_with_its_pixel_section_too(monkeypatch):
    monkeypatch.setattr(bitmap.bc7, "decode", lambda data, width, height: data)
    layers = [bytes([n]) * 16 for n in (1, 2, 3)]
    pixels = b"".join(layers) + bytes([9]) * 16 * 6
    tag = with_pixel_section(bitmap_tag(4, 4, bitmap.BC7, 2, pixels, depth=3, kind=3), len(pixels))

    assert bitmap.decode_layers(tag) == layers


def test_a_pixel_section_too_small_for_its_mips_is_refused():
    with pytest.raises(ValueError):
        bitmap.decode(with_pixel_section(bitmap_tag(8, 4, bitmap.BC1, 1, bytes(64)), 8))
