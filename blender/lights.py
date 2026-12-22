"""The lights a Forge map places: the "Light" object, and the objects that carry one ("w/Light"), where each stands and
its settings as the map file has them, for a viewer to light the court with them. Pure: court.py reads the map file
(Ekur's objects, and each light's settings from the file's own Bond) and calls this.

A light's settings are its property block's #18 (#8/#18/#0 of the map file's object): numbered fields. They are named
after the game's own Forge menu (the Lua tag forge_menu_objectproperties_light, luas 1894347551: its entries' names and
ranges, in menu order), matched by range: see the README, "Map lights". Every field is also kept as the file has it."""
import math

# The Forge objects that are, or carry, a light (forge_objects.json: global id -> its name in the Forge menu)
LIGHT_OBJECTS = {-722308271: "Light", -2901354: "Forerunner Light C w/Light"}

# The settings' fields by name: the menu's entry, its range, and the test map's values (a Light, a Forerunner Light C)
FIELDS = {
    "type": 0,         # Type (a dropdown; 0 on the test map's Lights)
    "colorIndex": 1,   # Color: an index into the menu's colours (ForgeAvailableColors "BasicAndLighting"); 61, 74
    "brightness": 2,   # Brightness: 0.5..1000; 25, 3.5
    "outerCone": 18,   # Outer Cone Angle: 5..170 degrees; 110, 170
    "innerCone": 19,   # Inner Cone Angle; 20, 0.2
    "range": 20,       # Light Range: ..1500; 100, 4.8
}


def _number(fields, key):
    v = fields.get(key)
    return float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) else None


def _direction(vector, to_viewer):
    """An engine direction in the file's axes, unit length (None for a zero one)."""
    origin = to_viewer((0.0, 0.0, 0.0))
    axis = [a - b for a, b in zip(to_viewer([float(v) for v in vector]), origin)]
    length = math.sqrt(sum(v * v for v in axis))
    return [round(v / length, 6) for v in axis] if length > 0 else None


def forge_lights(objects, settings, to_viewer, usable):
    """The map's lights: [{"object", "position", "forward", "up", named settings (FIELDS, None when the file has no such
    number), "fields": the settings as the file has them}] in the file's axes and meters. `objects` are Ekur's (with
    .index, the object's place in the file); `settings` {index: plain #8/#18/#0}, the light settings of those that have
    them. An object that is no light, or whose numbers no model could take, is left out."""
    out = []
    for item in objects:
        name = LIGHT_OBJECTS.get(getattr(item, "global_id", None))
        if name is None or not usable(item):
            continue
        fields = settings.get(getattr(item, "index", None))
        fields = fields if isinstance(fields, dict) else {}
        light = {
            "object": name,
            "position": [round(v, 4) for v in to_viewer([float(p) for p in item.position])],
            "forward": _direction(item.rotation_forward, to_viewer),
            "up": _direction(item.rotation_up, to_viewer),
        }
        light.update({key: _number(fields, field) for key, field in FIELDS.items()})
        light["fields"] = {str(key): value for key, value in sorted(fields.items(), key=lambda kv: str(kv[0]))}
        out.append(light)
    return out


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
