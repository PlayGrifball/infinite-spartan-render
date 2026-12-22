"""BC7 blocks: a few known ones per mode, and (when texture2ddecoder is installed) every mode against that decoder."""
import time

import numpy
import pytest

import bc6h
import bc7

# (mode, the 16 bytes in hex, the 16 RGBA texels row by row), from texture2ddecoder (which has no code in common
# with bc7.py; it returns BGRA, swapped here)
BLOCKS = [
    (0, "8b4ae5f1a94106a0956a26afbccdafe5",
     [74, 255, 8, 255, 76, 230, 8, 255, 33, 0, 165, 255, 146, 184, 207, 255, 86, 125, 8, 255, 83, 150, 8, 255, 33, 0, 165, 255, 52, 30, 172, 255, 88, 99, 8, 255, 83, 150, 8, 255, 140, 57, 90, 255, 206, 48, 81, 255, 86, 125, 8, 255, 86, 125, 8, 255, 189, 50, 83, 255, 206, 48, 81, 255]),
    (1, "62f90a945f5693c642276ad5ab2da739",
     [213, 117, 30, 255, 181, 103, 41, 255, 44, 196, 162, 255, 44, 196, 162, 255, 189, 107, 38, 255, 173, 100, 44, 255, 213, 117, 30, 255, 109, 166, 87, 255, 189, 107, 38, 255, 189, 107, 38, 255, 197, 110, 36, 255, 65, 186, 138, 255, 213, 117, 30, 255, 205, 114, 32, 255, 181, 103, 41, 255, 221, 121, 27, 255]),
    (2, "4451370e99b2d74c3427fa48d732a1df",
     [66, 41, 206, 255, 123, 100, 163, 255, 115, 156, 123, 255, 93, 134, 137, 255, 49, 90, 165, 255, 115, 156, 123, 255, 66, 74, 33, 255, 55, 135, 171, 255, 66, 74, 33, 255, 66, 74, 33, 255, 123, 100, 163, 255, 239, 222, 74, 255, 239, 222, 74, 255, 239, 222, 74, 255, 93, 134, 137, 255, 71, 112, 151, 255]),
    (3, "78aca1e926115901dd06f27f8f063cd2",
     [197, 139, 77, 255, 197, 139, 77, 255, 215, 137, 111, 255, 197, 139, 77, 255, 160, 144, 6, 255, 215, 137, 111, 255, 215, 137, 111, 255, 211, 43, 229, 255, 178, 142, 40, 255, 160, 144, 6, 255, 193, 50, 238, 255, 211, 43, 229, 255, 197, 139, 77, 255, 173, 58, 246, 255, 173, 58, 246, 255, 193, 50, 238, 255]),
    (4, "5019a621f9bd0ccc21397c1ec795ca77",
     [182, 173, 175, 58, 182, 44, 175, 58, 206, 198, 148, 74, 206, 44, 148, 74, 156, 198, 204, 40, 182, 69, 175, 58, 156, 198, 204, 40, 132, 69, 231, 24, 206, 94, 148, 74, 206, 173, 148, 74, 182, 173, 175, 58, 156, 94, 204, 40, 206, 120, 148, 74, 132, 44, 231, 24, 182, 94, 175, 58, 206, 147, 148, 74]),
    (5, "60dc03d17a88934d85527357a2e64647",
     [94, 149, 84, 129, 100, 137, 14, 185, 89, 137, 14, 185, 89, 149, 84, 129, 89, 149, 84, 129, 94, 161, 157, 70, 89, 161, 157, 70, 83, 161, 157, 70, 89, 149, 84, 129, 94, 161, 157, 70, 100, 173, 227, 14, 94, 161, 157, 70, 83, 173, 227, 14, 94, 161, 157, 70, 100, 161, 157, 70, 94, 137, 14, 185]),
    (6, "c03e2fb81f223f4192c58efd5185f071",
     [242, 137, 135, 66, 173, 199, 140, 102, 207, 168, 137, 84, 146, 222, 142, 116, 128, 239, 143, 126, 181, 192, 139, 98, 138, 230, 143, 120, 120, 246, 144, 130, 242, 137, 135, 66, 207, 168, 137, 84, 207, 168, 137, 84, 181, 192, 139, 98, 250, 130, 134, 62, 120, 246, 144, 130, 242, 137, 135, 66, 189, 184, 139, 94]),
    (7, "80f7677a1f132a818d882195a100b28d",
     [251, 56, 32, 16, 251, 56, 32, 16, 216, 64, 84, 127, 218, 118, 57, 104, 215, 12, 109, 150, 251, 56, 32, 16, 251, 56, 32, 16, 215, 12, 109, 150, 218, 118, 57, 104, 215, 12, 109, 150, 101, 52, 134, 28, 150, 53, 101, 24, 202, 55, 65, 20, 219, 170, 32, 81, 215, 12, 109, 150, 150, 53, 101, 24]),
    (4, "90452a44f318337f08cd1e614f235d3f",
     [86, 75, 182, 142, 86, 75, 182, 180, 103, 73, 189, 161, 41, 82, 165, 180, 133, 68, 200, 199, 133, 68, 200, 199, 86, 75, 182, 199, 71, 78, 177, 142, 86, 75, 182, 142, 103, 73, 189, 161, 103, 73, 189, 142, 133, 68, 200, 180, 118, 71, 194, 180, 133, 68, 200, 161, 148, 66, 206, 180, 56, 80, 171, 161]),
    (4, "506aaf61b288fbd0aecfa76661622361",
     [82, 176, 49, 90, 222, 189, 206, 24, 222, 163, 206, 24, 128, 176, 101, 68, 82, 214, 49, 90, 176, 163, 154, 46, 176, 138, 154, 46, 128, 176, 101, 68, 222, 163, 206, 24, 128, 189, 101, 68, 128, 202, 101, 68, 222, 151, 206, 24, 222, 163, 206, 24, 128, 163, 101, 68, 176, 138, 154, 46, 222, 176, 206, 24]),
    (5, "e04fc78f2562b8701097a55b5510543d",
     [159, 126, 46, 68, 71, 100, 40, 38, 159, 126, 40, 68, 71, 100, 40, 38, 28, 88, 46, 24, 71, 100, 46, 38, 159, 126, 40, 68, 28, 88, 46, 24, 71, 100, 46, 38, 159, 126, 40, 68, 116, 114, 40, 54, 28, 88, 40, 24, 116, 114, 40, 54, 28, 88, 28, 24, 71, 100, 28, 38, 71, 100, 46, 38]),
    (5, "601c927b931fe8f16e795b9b331767e7",
     [144, 166, 165, 61, 122, 166, 165, 61, 188, 54, 6, 72, 122, 109, 84, 67, 188, 221, 243, 56, 144, 54, 6, 72, 144, 54, 6, 72, 122, 109, 84, 67, 188, 166, 165, 61, 144, 54, 6, 72, 166, 109, 84, 67, 144, 109, 84, 67, 188, 166, 165, 61, 144, 54, 6, 72, 166, 221, 243, 56, 188, 54, 6, 72]),
    (3, "18dbe8f5331dd9917f01e64710dd3c25",
     [109, 233, 191, 255, 192, 173, 63, 255, 234, 58, 204, 255, 109, 233, 191, 255, 149, 204, 128, 255, 206, 228, 30, 255, 225, 114, 147, 255, 206, 228, 30, 255, 109, 233, 191, 255, 232, 144, 0, 255, 206, 228, 30, 255, 109, 233, 191, 255, 149, 204, 128, 255, 149, 204, 128, 255, 192, 173, 63, 255, 109, 233, 191, 255]),
    (1, "f6d21690a049453135550ec0193a8bed",
     [87, 139, 148, 255, 72, 129, 197, 255, 6, 82, 78, 255, 6, 82, 78, 255, 93, 143, 129, 255, 87, 139, 148, 255, 127, 72, 85, 255, 6, 82, 78, 255, 46, 79, 80, 255, 147, 70, 86, 255, 88, 75, 83, 255, 107, 73, 84, 255, 72, 129, 197, 255, 87, 139, 148, 255, 87, 139, 148, 255, 108, 153, 80, 255]),
    (0, "1783d53ec944658d1d28960c44b0382e",
     [105, 131, 164, 255, 68, 104, 137, 255, 179, 61, 217, 255, 128, 154, 17, 255, 140, 156, 189, 255, 105, 131, 164, 255, 198, 99, 198, 255, 128, 154, 17, 255, 140, 156, 189, 255, 88, 118, 151, 255, 193, 90, 203, 255, 234, 60, 65, 255, 123, 143, 176, 255, 33, 79, 112, 255, 174, 52, 222, 255, 107, 173, 8, 255]),
]


def blocks_of(mode, count, seed):
    """`count` random blocks forced into `mode` (its bit pattern in the first byte), as a (count, 16) array."""
    rng = numpy.random.default_rng(seed)
    data = rng.integers(0, 256, (count, 16), dtype=numpy.uint8)
    data[:, 0] = (data[:, 0] & ~((1 << (mode + 1)) - 1) & 0xFF) | (1 << mode)
    return data


@pytest.mark.parametrize("mode, block, texels", BLOCKS)
def test_a_known_block_decodes_to_its_known_texels(mode, block, texels):
    data = bytes.fromhex(block)
    assert data[0] & ((1 << (mode + 1)) - 1) == 1 << mode

    picture = bc7.decode(data, 4, 4)

    assert picture.shape == (4, 4, 4) and picture.dtype == numpy.uint8
    assert picture.reshape(-1).tolist() == texels


def test_every_mode_has_a_known_block():
    assert {mode for mode, _, _ in BLOCKS} == set(range(8))


def test_the_reserved_mode_decodes_to_zeros():
    data = bytes([0]) + bytes(range(1, 16))

    assert not bc7.decode(data, 4, 4).any()


def test_the_first_32_two_subset_partitions_are_the_bc6h_ones():
    assert bc7.PARTITIONS2[:32] == bc6h.PARTITIONS
    assert bc7.ANCHORS2[:32] == bc6h.ANCHORS


def test_each_partition_marks_its_anchors_inside_the_right_subsets():
    for table, anchors, subsets in ((bc7.PARTITIONS2, bc7.ANCHORS2, 2), (bc7.PARTITIONS3, bc7.ANCHORS3, 3)):
        assert len(table) == 64 and len(anchors) == 64
        for row, anchor in zip(table, anchors):
            anchor = (anchor,) if subsets == 2 else anchor
            assert row[0] == "0" and set(row) == set("012"[:subsets])
            assert [row[a] for a in anchor] == ["1", "2"][:subsets - 1]


def test_blocks_come_in_raster_order_and_the_picture_is_cropped():
    first = bytes.fromhex(BLOCKS[6][1])
    second = bytes.fromhex(BLOCKS[7][1])
    one = bc7.decode(first, 4, 4)
    two = bc7.decode(second, 4, 4)

    # 5 by 6 texels is 2 by 2 blocks: first, second, then two more
    picture = bc7.decode(first + second + second + first, 5, 6)

    assert picture.shape == (6, 5, 4)
    assert (picture[:4, :4] == one).all()
    assert (picture[:4, 4] == two[:, 0]).all()
    assert (picture[4:, :4] == two[:2]).all()
    assert (picture[4:, 4] == one[:2, 0]).all()


def test_a_texture_of_65536_blocks_decodes_in_seconds():
    data = numpy.concatenate([blocks_of(mode, 8192, mode) for mode in range(8)])

    start = time.perf_counter()
    picture = bc7.decode(data.tobytes(), 1024, 1024)
    seconds = time.perf_counter() - start

    assert picture.shape == (1024, 1024, 4)
    assert seconds < 30


@pytest.fixture
def reference():
    """texture2ddecoder's BC7 as (data, width, height) -> RGBA; the tests using it are skipped without the package."""
    texture2ddecoder = pytest.importorskip("texture2ddecoder")

    def decode(data, width, height):
        bgra = numpy.frombuffer(texture2ddecoder.decode_bc7(bytes(data), width, height), dtype=numpy.uint8)
        return bgra.reshape(height, width, 4)[:, :, [2, 1, 0, 3]]
    return decode


@pytest.mark.parametrize("mode", range(8))
def test_random_blocks_of_a_mode_match_the_reference_texel_for_texel(mode, reference):
    data = blocks_of(mode, 4096, 100 + mode)

    ours = bc7.decode(data.tobytes(), 256, 256)

    assert (ours == reference(data.tobytes(), 256, 256)).all()


def test_wholly_random_blocks_match_the_reference(reference):
    data = numpy.random.default_rng(5).integers(0, 256, (4096, 16), dtype=numpy.uint8)

    assert (bc7.decode(data.tobytes(), 256, 256) == reference(data.tobytes(), 256, 256)).all()


def test_a_cropped_texture_matches_the_reference(reference):
    data = numpy.concatenate([blocks_of(mode, 4, 200 + mode) for mode in range(8)]).tobytes()  # 32 blocks: 8 by 4

    assert (bc7.decode(data, 30, 14) == reference(data, 32, 16)[:14, :30]).all()


@pytest.mark.parametrize("mode", (0, 1, 2, 3, 7))
def test_every_partition_of_a_partitioned_mode_matches_the_reference(mode, reference):
    bits = 4 if mode == 0 else 6
    data = blocks_of(mode, 1024, 300 + mode)
    for number in range(1024):
        # the partition number sits just above the mode bits: walk through all of them
        value = int.from_bytes(data[number].tobytes(), "little")
        value &= ~(((1 << bits) - 1) << (mode + 1))
        value |= (number % (1 << bits)) << (mode + 1)
        data[number] = numpy.frombuffer(value.to_bytes(16, "little"), dtype=numpy.uint8)
    flat = data.tobytes()

    assert (bc7.decode(flat, 128, 128) == reference(flat, 128, 128)).all()
