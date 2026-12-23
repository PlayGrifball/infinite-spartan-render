"""A level's Dynamic World State globals (its `dwsg` tag) as far as its sky needs them: the sun, the dynamic sky and the
atmosphere the game's sky shader (sky_atmospheric_scattering_rendering) draws with. Pure; environment_dump.py calls it
with the raw tag the dump tool's probe writes (header included).

The tag file's layout is infinite-rs's (TheHaloArchive/infinite-rs, src/tag): an 80-byte header; dependencies (24 bytes
each), data blocks (16), structs (32), data references (20) and tag references (16); then the data, from header_size.
The main struct is the struct table's entry of type 0; a block field's elements are in the data block of the entry whose
parent is the field's struct and whose field_offset is the field's place in that struct. The fields' offsets are those
of TheHaloArchive/TagStructs' Structs/dwsg.xml (DynamicWorldStateGlobals, game version 6.10025.16143.0), checked against
the tag's struct table: its main struct is 0x1888 bytes."""
import struct

MAIN_SIZE = 0x1888
# A data block's section: 1 the tag data, 2 the resource data that follows all of it
RESOURCE_SECTION = 2
GLOBAL_STATE = 0x48
# Within the global state (StateDefinition)
DYNAMIC_SUNS, DYNAMIC_SKY, DYNAMIC_ATMOSPHERE = 12, 32, 260
# The level's reflections (README, "Reflections"): the tint and the reach of its cubemaps, and the one global cubemap
DYNAMIC_CUBEMAP_TINTING, DYNAMIC_CUBEMAP_TRANSITION, GLOBAL_CUBEMAP = 0x19C, 0x1B0, 0x1748
# A tag reference field's global tag id (-1: none), and the Global Cubemap Texture reference in its struct
TAG_REFERENCE_ID, GLOBAL_CUBEMAP_TEXTURE = 8, 4
# The sky dome's own strengths (pvDwsVista): what its star sphere and its nebula are multiplied by
DYNAMIC_VISTA = 0x17C4
# The panning cloud shadows on the sun (README, "Cloud shadows"): the clouds' wind and shadow settings, and the cascades
# (a block of the Dynamic Sun Shadow struct)
DYNAMIC_CLOUDS, CLOUD_WIND_DIRECTION, CLOUD_SHADOWS = 0x9B4, 0x38, 0x19C
PANNING_CLOUDS = 0xB74 + 0xBC0
PANNING_CLOUD_SIZE, PANNING_CLOUD_TEXTURE = 0x40, 0x24
SUN_SIZE = 52
# (name, offset, kind): f a float, c an RGB colour (3 floats), v a vector (3 floats)
SUN_FIELDS = (("color", 4, "c"), ("intensity", 20, "f"), ("intensityEvScalar", 24, "f"), ("distance", 28, "f"),
              ("timeOfDayAngle", 32, "f"), ("latitudeModifier", 36, "f"), ("azimuth", 40, "f"), ("seasonModifier", 44, "f"),
              ("size", 48, "f"))
SKY_FIELDS = (("staticTint", 4, "c"), ("staticTintIntensity", 16, "f"), ("skyTint", 20, "c"), ("colorPositiveZ", 32, "c"),
              ("colorPositiveX", 44, "c"), ("colorNegativeX", 56, "c"), ("colorPositiveY", 68, "c"),
              ("colorNegativeY", 80, "c"), ("intensity", 92, "f"))
ATMOSPHERE_FIELDS = (
    ("sunLightColor", 4, "c"), ("wavelengthVariance", 16, "v"), ("sunDiskSize", 28, "f"), ("atmosphereDensity", 32, "f"),
    ("aerosolDensity", 36, "f"), ("ozoneContribution", 40, "f"), ("cameraHeight", 44, "f"), ("rayleighScale", 48, "f"),
    ("mieScale", 52, "f"), ("rayleighMultipliedTintStrength", 56, "f"), ("rayleighMultipliedTint", 60, "c"),
    ("rayleighAdditiveTintStrength", 72, "f"), ("rayleighAdditiveTint", 76, "c"), ("mieMultipliedTintStrength", 88, "f"),
    ("mieMultipliedTint", 92, "c"), ("mieAdditiveTintStrength", 104, "f"), ("mieAdditiveTint", 108, "c"),
    ("atmosphericScatteringAlpha", 120, "f"), ("falloffMinAlpha", 124, "f"), ("falloffStart", 128, "f"),
    ("falloffEnd", 132, "f"), ("autoExposureScalar", 136, "f"), ("falloffDirection", 140, "v"))
CUBEMAP_TINTING_FIELDS = (("tint", 4, "c"), ("tintIntensity", 16, "f"))
CUBEMAP_TRANSITION_FIELDS = (("transitionFar", 4, "f"), ("transitionNear", 8, "f"))
VISTA_FIELDS = (("starIntensity", 0x28, "f"), ("nebulaIntensity", 0x2C, "f"))
CLOUD_SHADOW_FIELDS = (("minimumStrength", 4, "f"), ("gradient", 8, "f"), ("maximumStrength", 12, "f"), ("contrastFactor", 16, "f"),
                       ("contrastThreshold", 20, "f"), ("opacity", 24, "f"), ("scalar", 28, "f"), ("tilt", 32, "f"))
PANNING_CLOUD_FIELDS = (("scale", 0, "f"), ("rangeStart", 4, "f"), ("rangeEnd", 8, "f"), ("windInfluence", 12, "f"),
                        ("offsetX", 16, "f"), ("offsetY", 20, "f"))


class TagFile:
    """A tag file's data blocks and struct table."""

    def __init__(self, data):
        if len(data) < 80 or data[:4] != b"ucsh":
            raise ValueError("not a tag file")
        (deps, blocks, structs, _, _, _, _, _, header_size, data_size) = struct.unpack_from("<IIIIIIIIII", data, 24)
        self.data, self.header_size, self.data_size = data, header_size, data_size
        at = 80 + deps * 24
        self.blocks = [struct.unpack_from("<IHHQ", data, at + i * 16) for i in range(blocks)]
        at += blocks * 16
        self.structs = [struct.unpack_from("<HHiiI", data, at + i * 32 + 16) for i in range(structs)]

    def block(self, index):
        """A data block's start in the file and its size. A block of section 2 (resource data: a material's constants, a
        model's vertex buffers) lies after the whole of section 1 (the tag data), not at its start."""
        size, _, section, offset = self.blocks[index]
        return self.header_size + (self.data_size if section == RESOURCE_SECTION else 0) + offset, size

    def resources(self):
        """The blocks of section 2 in the tag's order: [(start, size)]."""
        return [self.block(i) for i, b in enumerate(self.blocks) if b[2] == RESOURCE_SECTION]

    def child(self, field_offset):
        """The (start, size) of the block a block field of the main struct points at; None when it has none."""
        main = self.structs[self.main()[0]][2]
        for kind, _, target, field_block, offset in self.structs:
            if kind == 1 and field_block == main and offset == field_offset and target >= 0:
                return self.block(target)
        return None

    def main(self):
        """The main struct's index in the struct table, its start and its size."""
        index = next(i for i, s in enumerate(self.structs) if s[0] == 0)
        start, size = self.block(self.structs[index][2])
        return index, start, size

    def elements(self, parent, field_offset):
        """The start of a block field's elements (None when it has none) and how many the field says."""
        _, start, _ = self.main()
        count = struct.unpack_from("<I", self.data, start + field_offset + 16)[0] if parent == self.main()[0] else 0
        for kind, _, target, field_block, offset in self.structs:
            if kind == 1 and field_block == parent and offset == field_offset and target >= 0:
                return self.block(target)[0], count
        return None, 0


def _fields(data, at, fields):
    out = {}
    for name, offset, kind in fields:
        if kind == "f":
            out[name] = round(struct.unpack_from("<f", data, at + offset)[0], 6)
        else:
            out[name] = [round(v, 6) for v in struct.unpack_from("<3f", data, at + offset)]
    return out


def _cascades(data, tag, index):
    """The panning cloud shadow cascades, in the tag's order: each one's scale, range, wind influence, offsets and its
    bitmap's tag id ("texture", None when it names none)."""
    at, count = tag.elements(index, GLOBAL_STATE + PANNING_CLOUDS)
    cascades = []
    for i in range(count if at is not None else 0):
        start = at + i * PANNING_CLOUD_SIZE
        texture = struct.unpack_from("<i", data, start + PANNING_CLOUD_TEXTURE + TAG_REFERENCE_ID)[0]
        cascades.append({**_fields(data, start, PANNING_CLOUD_FIELDS), "texture": texture if texture != -1 else None})
    return cascades


def read_dwsg(data):
    """A dwsg tag's sun (its primary dynamic sun, or None), dynamic sky, atmosphere, cubemap settings and sky dome
    strengths and panning cloud shadows: {"sun", "sky", "atmosphere", "cubemap", "vista", "cloudShadows"}. "cubemap" is the reflections' tint and its intensity,
    the distances between which a placed cubemap gives way to the global one, and the global cubemap's bitmap tag id
    ("texture", None when the level names none). ValueError for a file that is not a tag, or whose main struct is not
    DynamicWorldStateGlobals' size."""
    tag = TagFile(data)
    index, start, size = tag.main()
    if size != MAIN_SIZE:
        raise ValueError(f"the main struct is {size} bytes, not DynamicWorldStateGlobals' {MAIN_SIZE}")
    state = start + GLOBAL_STATE
    suns, count = tag.elements(index, GLOBAL_STATE + DYNAMIC_SUNS)
    texture = struct.unpack_from("<i", data, state + GLOBAL_CUBEMAP + GLOBAL_CUBEMAP_TEXTURE + TAG_REFERENCE_ID)[0]
    return {
        "sun": _fields(data, suns, SUN_FIELDS) if suns is not None and count else None,
        "sky": _fields(data, state + DYNAMIC_SKY, SKY_FIELDS),
        "atmosphere": _fields(data, state + DYNAMIC_ATMOSPHERE, ATMOSPHERE_FIELDS),
        "cubemap": {**_fields(data, state + DYNAMIC_CUBEMAP_TINTING, CUBEMAP_TINTING_FIELDS),
                    **_fields(data, state + DYNAMIC_CUBEMAP_TRANSITION, CUBEMAP_TRANSITION_FIELDS),
                    "texture": texture if texture != -1 else None},
        "vista": _fields(data, state + DYNAMIC_VISTA, VISTA_FIELDS),
        "cloudShadows": {**_fields(data, state + DYNAMIC_CLOUDS + CLOUD_SHADOWS, CLOUD_SHADOW_FIELDS),
                         **_fields(data, state + DYNAMIC_CLOUDS, (("windDirection", CLOUD_WIND_DIRECTION, "v"),)),
                         "cascades": _cascades(data, tag, index)},
    }
