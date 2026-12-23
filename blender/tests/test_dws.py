import struct

import pytest

import dws

HEADER = 80


def tag(sun=True, main_size=dws.MAIN_SIZE):
    """A dwsg tag file as the dump tool's probe writes it: the main struct (one data block) and, with `sun`, one dynamic
    sun in a block of its own that the struct table hangs on the global state's Dynamic Suns field."""
    blocks = [(main_size, 1, 0)] + ([(dws.SUN_SIZE, 1, main_size)] if sun else [])
    structs = [(0, 0, 0, -1, 0)] + ([(1, 0, 1, 0, dws.GLOBAL_STATE + dws.DYNAMIC_SUNS)] if sun else [])
    header_size = HEADER + len(blocks) * 16 + len(structs) * 32
    head = struct.pack("<4sIqq", b"ucsh", 27, 0, 0) + struct.pack("<IIIIIIIIIIII", 0, len(blocks), len(structs), 0, 0, 0, 0, 0,
                                                                   header_size, 0, 0, 0) + bytes(8)
    table = b"".join(struct.pack("<IHHQ", size, 0, section, offset) for size, section, offset in blocks)
    table += b"".join(bytes(16) + struct.pack("<HHiiI", *s) for s in structs)
    main = bytearray(main_size)
    state = dws.GLOBAL_STATE
    struct.pack_into("<I", main, state + dws.DYNAMIC_SUNS + 16, 1 if sun else 0)
    atmosphere = state + dws.DYNAMIC_ATMOSPHERE
    struct.pack_into("<f", main, atmosphere + 28, 1.5)
    struct.pack_into("<3f", main, atmosphere + 60, 0.27, 0.46, 0.51)
    struct.pack_into("<f", main, atmosphere + 136, 4.0)
    struct.pack_into("<f", main, state + dws.DYNAMIC_SKY + 92, 1.0)
    sun_block = bytearray(dws.SUN_SIZE)
    struct.pack_into("<3f", sun_block, 4, 0.81, 0.6, 0.42)
    struct.pack_into("<ffffff", sun_block, 20, 5.0, 0.0, 2e6, 0.0, 65.0, 230.0)
    data = head + table
    assert len(data) == header_size
    return bytes(data + main + (sun_block if sun else b""))


def test_the_sun_sky_and_atmosphere_are_read_at_their_offsets():
    read = dws.read_dwsg(tag())

    assert read["sun"]["color"] == pytest.approx([0.81, 0.6, 0.42])
    assert (read["sun"]["intensity"], read["sun"]["latitudeModifier"], read["sun"]["azimuth"]) == pytest.approx((5, 65, 230))
    assert read["atmosphere"]["sunDiskSize"] == pytest.approx(1.5)
    assert read["atmosphere"]["rayleighMultipliedTint"] == pytest.approx([0.27, 0.46, 0.51])
    assert read["atmosphere"]["autoExposureScalar"] == pytest.approx(4)
    assert read["sky"]["intensity"] == pytest.approx(1)


def test_a_level_without_a_dynamic_sun_has_none():
    assert dws.read_dwsg(tag(sun=False))["sun"] is None


def test_a_tag_that_is_not_the_dws_globals_is_refused():
    with pytest.raises(ValueError):
        dws.read_dwsg(tag(main_size=dws.MAIN_SIZE + 16))
    with pytest.raises(ValueError):
        dws.read_dwsg(b"not a tag" * 20)


def test_a_resource_block_lies_after_all_the_tag_data_and_a_main_field_finds_its_block():
    # Main struct in block 1 (as a prt3's), a child block on its field 80, and one resource block (section 2)
    blocks = [(16, 1, 0), (96, 1, 16), (8, 1, 112), (32, 2, 0)]
    structs = [(0, 0, 1, -1, 0), (1, 0, 2, 1, 80), (1, 0, -1, 1, 60)]
    header_size = HEADER + len(blocks) * 16 + len(structs) * 32
    head = struct.pack("<4sIqq", b"ucsh", 27, 0, 0) + struct.pack("<IIIIIIIIIIII", 0, len(blocks), len(structs), 0, 0, 0, 0, 0,
                                                                   header_size, 120, 32, 0) + bytes(8)
    table = b"".join(struct.pack("<IHHQ", size, 0, section, offset) for size, section, offset in blocks)
    table += b"".join(bytes(16) + struct.pack("<HHiiI", *s) for s in structs)
    read = dws.TagFile(head + table + bytes(152))

    # Section 2 starts at the header's size plus the tag data's (120 bytes), not at the header's size
    assert read.block(3) == (header_size + 120, 32)
    assert read.resources() == [(header_size + 120, 32)]
    assert read.block(2) == (header_size + 112, 8)
    assert read.child(80) == (header_size + 112, 8)
    # A field without a block (target -1), or one the table does not have
    assert read.child(60) is None and read.child(4) is None


def test_the_cubemap_settings_and_the_sky_domes_strengths_are_read_at_their_offsets():
    data = bytearray(tag())
    state = dws.TagFile(bytes(data)).main()[1] + dws.GLOBAL_STATE
    struct.pack_into("<4f", data, state + dws.DYNAMIC_CUBEMAP_TINTING + 4, 1.0, 0.9, 0.8, 2.0)
    struct.pack_into("<2f", data, state + dws.DYNAMIC_CUBEMAP_TRANSITION + 4, 180.0, 150.0)
    struct.pack_into("<i", data, state + dws.GLOBAL_CUBEMAP + dws.GLOBAL_CUBEMAP_TEXTURE + dws.TAG_REFERENCE_ID, 874868237)
    struct.pack_into("<2f", data, state + dws.DYNAMIC_VISTA + 0x28, 1.0, 0.5)

    read = dws.read_dwsg(bytes(data))

    assert read["cubemap"]["tint"] == pytest.approx([1.0, 0.9, 0.8]) and read["cubemap"]["tintIntensity"] == pytest.approx(2)
    assert (read["cubemap"]["transitionFar"], read["cubemap"]["transitionNear"]) == pytest.approx((180, 150))
    assert read["cubemap"]["texture"] == 874868237
    assert read["vista"] == pytest.approx({"starIntensity": 1.0, "nebulaIntensity": 0.5})
    # a level that names no global cubemap
    struct.pack_into("<i", data, state + dws.GLOBAL_CUBEMAP + dws.GLOBAL_CUBEMAP_TEXTURE + dws.TAG_REFERENCE_ID, -1)
    assert dws.read_dwsg(bytes(data))["cubemap"]["texture"] is None
