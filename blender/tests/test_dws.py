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
