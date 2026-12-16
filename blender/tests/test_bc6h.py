"""BC6H blocks: built here the way the format says, and read back."""
import numpy

import bc6h


def mode11(low, high, indices):
    """A one-subset block of mode 11 (10 bit endpoints, 4 bit indices) from two (r, g, b) triples and 16 indices."""
    bits, position = 0, 0

    def put(value, width):
        nonlocal bits, position
        bits |= value << position
        position += width

    put(0x03, 5)
    for channel in range(3):
        put(low[channel], 10)
    # the stream order is rw gw bw rx gx bx
    for channel in range(3):
        put(high[channel], 10)
    for pixel, index in enumerate(indices):
        put(index, 3 if pixel == 0 else 4)
    return bits.to_bytes(16, "little")


def test_a_block_of_mode_11_reads_back_its_endpoints_and_in_between():
    block = mode11((0, 0, 0), (1023, 512, 100), [0, 15] + [8] * 14)

    pixels = bc6h.decode_block(int.from_bytes(block, "little"))
    halves = numpy.array(pixels, dtype=numpy.uint16).view(numpy.float16).astype(float)

    assert halves[0].tolist() == [0.0, 0.0, 0.0], "index 0 is the first endpoint"
    assert halves[1, 0] > 1.9, "index 15 is the second: 1023 of 1023 is the top of the range (about 2)"
    assert 0 < halves[2, 0] < halves[1, 0], "the middle index is between them"
    assert halves[1, 0] > halves[1, 1] > halves[1, 2], "and each channel has its own"


def test_the_ten_bit_top_of_the_range_is_the_largest_half_before_the_scale():
    # 0xFFFF unquantized, times 31 over 64: the format's finish for unsigned halves
    block = mode11((1023, 1023, 1023), (1023, 1023, 1023), [0] * 16)

    pixels = bc6h.decode_block(int.from_bytes(block, "little"))

    assert pixels[0] == ((0xFFFF * 31) >> 6,) * 3


def test_a_reserved_mode_decodes_to_nothing_and_is_counted_and_left_black():
    assert bc6h.mode_of(0x13) is None
    data = (0x13).to_bytes(16, "little")

    picture, odd = bc6h.decode(data, 4, 4)

    assert odd == 1 and picture.shape == (4, 4, 3) and not picture.any()


def test_blocks_are_laid_out_in_rows_from_the_top_left():
    dark = mode11((0, 0, 0), (0, 0, 0), [0] * 16)
    bright = mode11((1023, 1023, 1023), (1023, 1023, 1023), [0] * 16)

    picture, odd = bc6h.decode(dark + bright + dark + dark, 8, 8)

    assert odd == 0 and picture.shape == (8, 8, 3)
    assert picture[0, 0, 0] == 0 and picture[0, 4, 0] > 1 and picture[4, 0, 0] == 0 and picture[4, 4, 0] == 0


def test_every_mode_lays_out_82_or_65_bits_before_the_indices():
    for mode in bc6h.MODES:
        width = sum(len(order) for _, order in mode["fields"])
        assert width == (82 if mode["subsets"] == 2 else 65), mode
