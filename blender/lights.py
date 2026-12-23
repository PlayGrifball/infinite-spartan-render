"""The lights a Forge map places: the "Light" object, and the objects that carry one ("w/Light"), where each shines from
and its settings, for a viewer to light the court with them. Pure: court.py reads the map file (Ekur's objects, and each
light's settings from the file's own Bond) and calls this.

A light's settings are its property block's #18 (#8/#18/#0 of the map file's object). The fields are the game's
m_lightProperties as its Bond (de)serialiser reads them (exe 0x14330d058, with its reflection names and defaults; the
struct's equality function agrees): see the README, "Map lights". Every field is also kept as the file has it."""
import math

import palettes

# The Forge objects that are, or carry, a light (forge_objects.json: global id -> its name in the Forge menu), and where
# the light is on the object's model: its marker 0x46e4ed91 on node 0 (game units, in the object's axes: x forward,
# y left, z up), and which way the marker's x (the way a spot shines) points in those axes
LIGHT_OBJECTS = {
    -722308271: ("Light", (0.0, 0.0, 0.007237), (0.0, 0.0, -1.0)),
    -2901354: ("Forerunner Light C w/Light", (0.0, 0.036566, -0.037911), (0.0, 1.0, 0.0)),
}

# The settings' fields: (field, default when the file leaves it out)
FIELDS = {
    "type": (0, 1),                # 0 point, 1 spot (INFERRED: the light tag's enum, Omni 0, Spot 1; the menu lists point, spot)
    "colorIndex": (1, None),
    "brightness": (2, None),
    "animationRate": (7, None),
    "innerCone": (17, 0),          # degrees
    "outerCone": (18, 60),         # degrees
    "nearAttenuation": (19, 0.1),  # where the light's distance window starts (units)
    "range": (20, 10),             # its far attenuation: Light Range (units)
    "staticShadows": (21, True),
    "dynamicShadows": (22, False),
    "shadowStart": (23, None),
    "palette": (28, None),         # 1 the Basic colours, 2 the Lighting colours; anything else is white
    "minimumRoughness": (38, None),
    "fogIntensity": (41, 1),
}


def _number(value):
    return float(value) if isinstance(value, (int, float)) and not isinstance(value, bool) else None


def color_of(palette, index):
    """A light's colour (linear RGB) from its palette and index, as the game's resolver picks it (exe 0x142a6f27c):
    palette 1 is the Basic colours, 2 the Lighting colours; any other palette, or an index the list does not have, is
    white."""
    if not isinstance(index, int) or isinstance(index, bool):
        return [1.0, 1.0, 1.0]
    table = {1: palettes.BASIC, 2: palettes.LIGHTING}.get(palette, {})
    return list(table.get(index, [1.0, 1.0, 1.0]))


def _direction(vector, to_viewer):
    """An engine direction in the file's axes, unit length (None for a zero one)."""
    origin = to_viewer((0.0, 0.0, 0.0))
    axis = [a - b for a, b in zip(to_viewer([float(v) for v in vector]), origin)]
    length = math.sqrt(sum(v * v for v in axis))
    return [round(v / length, 6) for v in axis] if length > 0 else None


def _unit(v):
    length = math.sqrt(sum(x * x for x in v))
    return [x / length for x in v] if length > 0 else None


def _named(fields):
    """The settings by name (FIELDS), their defaults where the file has none, and the light's colour."""
    named = {}
    for key, (field, default) in FIELDS.items():
        raw = fields.get(field)
        if isinstance(raw, bool) and isinstance(default, bool):
            named[key] = raw
        else:
            named[key] = _number(raw) if _number(raw) is not None else default
    palette = fields.get(28)
    named["color"] = color_of(palette if isinstance(palette, int) and not isinstance(palette, bool) else 0, fields.get(1))
    return named


def _placement(item, marker, shines, to_viewer):
    """Where the light is (its marker on the object, scaled with it) and the way it shines, in the file's axes."""
    forward = _unit([float(v) for v in item.rotation_forward]) or [1.0, 0.0, 0.0]
    up = _unit([float(v) for v in item.rotation_up]) or [0.0, 0.0, 1.0]
    left = [up[1] * forward[2] - up[2] * forward[1], up[2] * forward[0] - up[0] * forward[2], up[0] * forward[1] - up[1] * forward[0]]
    axes = (forward, left, up)
    scale = [float(s) for s in item.scale]
    offset = [sum(marker[k] * scale[k] * axes[k][i] for k in range(3)) for i in range(3)]
    way = [sum(shines[k] * axes[k][i] for k in range(3)) for i in range(3)]
    engine = [float(p) + d for p, d in zip(item.position, offset)]
    return [round(v, 4) for v in to_viewer(engine)], _direction(way, to_viewer)


def forge_lights(objects, settings, to_viewer, usable):
    """The map's lights: [{"object", "position" (the light's marker), "direction" (the way a spot shines), named
    settings (FIELDS, their defaults where the file has none), "color" (linear RGB), "fields": the settings as the file
    has them}] in the file's axes and meters. `objects` are Ekur's (with .index, the object's place in the file);
    `settings` {index: plain #8/#18/#0}. An object that is no light, or whose numbers no model could take, is left out."""
    out = []
    for item in objects:
        known = LIGHT_OBJECTS.get(getattr(item, "global_id", None))
        if known is None or not usable(item):
            continue
        name, marker, shines = known
        fields = settings.get(getattr(item, "index", None))
        fields = fields if isinstance(fields, dict) else {}
        position, direction = _placement(item, marker, shines, to_viewer)
        light = {"object": name, "position": position, "direction": direction, **_named(fields)}
        light["fields"] = {str(key): value for key, value in sorted(fields.items(), key=lambda kv: str(kv[0]))}
        out.append(light)
    return out


# Forge's "Reflection Volume": where the game makes the map's own reflection cubemap, for what stands in the volume
REFLECTION_VOLUME = 43333489


def reflection_volumes(objects, to_viewer, usable):
    """Where each of the map's Reflection Volumes stands: [{"position": [x, y, z]}] in the file's axes and meters."""
    return [{"position": [round(v, 4) for v in to_viewer([float(p) for p in item.position])]}
            for item in objects if getattr(item, "global_id", None) == REFLECTION_VOLUME and usable(item)]


def settings_of(elements, plain):
    """{index: plain #8/#18/#0} for the map file's objects (its #3 elements) that carry light settings."""
    found = {}
    for index, element in enumerate(elements):
        try:
            block = element.get_by_id(8).get_by_id(18).get_by_id(0)
        except AttributeError:
            continue
        if block is not None:
            found[index] = plain(block)
    return found
