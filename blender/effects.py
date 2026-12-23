"""Forge effect objects a viewer draws as the game plays them: the waterfall a map builds from "Steam Falling Large Unlit"
and "Water Tubulent Splashes 4x16". Pure: court.py gives the map's placed effects (`placed`), environment_dump.py the
level environment's "effects" entry (`describe`): each effect's particle system as read from its tags (prt3, effe, the
particle shaders' DXIL; render README, "Waterfall") and its flipbook as one picture.

Lengths are in the game's units (the entry's `unitMeters` turns them into the file's meters), times in seconds. A
property is a game function (beams.function): lerp(min, max, v) of the particle's age, the system age or a random
number of its own. Camera-distance properties are given at the distance the game uses for them here (its lod curve
clamps the input to 1 for the steam; the splashes' cut-off only applies within a unit of the camera)."""
import base64
import math

import bitmap
import palettes
from beams import constant, cubic, function, ranged

# The Forge objects that are these effects (forge_objects.json: global id -> its name in the Forge menu), and the
# effect each plays (its bloc's effect, marker 0x991df5a2: 0.2 units up the object's up, its x along that up)
PLACED = {1694480405: "steamFalling", -106979345: "splashes", -735518571: "energyStream"}
MARKER_UP = 0.2

# The colours the map's effects pick (property block #25 keys 4 and 6): indexes into forg 81 "forge colors". The energy
# stream's own defaults (its bloc's 0x5f61bb75) are not an index this table names: none (a colour it has no entry for is
# given as None, not as another colour)
FORGE_COLORS = palettes.BASIC
DEFAULT_COLORS = {"steamFalling": (55, 55), "splashes": (0, 0), "energyStream": (None, None)}

# The gravity the particle simulation's multiplier scales (units/s^2; the sim adds -0.5 x multiplier x this x dt each
# step). INFERRED: the constant buffer's writer was not found and no other value is in the executable; 9.80665 m/s^2
# in units of 3.048 m
GRAVITY = 3.2174

# Each effect's particle system: the waterfall's prt3s, effe -590121296 (steam) and 807061757 (splashes)
SYSTEMS = {
    "steamFalling": {
        "effect": -590121296, "prt3": 208083685, "loop": 2.0, "color": "secondary",
        "emitters": [{"shape": "sprayer", "radius": ranged(0.02, 0.1), "angle": 0, "rate": 1.5}],
        "lifespan": ranged(5, 7), "speed": ranged(0.03, 0.05), "gravity": 0.2, "drag": ranged(2, 3),
        "size": constant(5.0),
        "scale": {"min": 0.15, "max": 0.85, "of": "age", "ranged": True, "rangeOf": "age",
                  "fB": [cubic(1e30, -0.217188, 0.82847, 0.388718, 0)], "fA": [cubic(1e30, 0.0851728, 0.218431, 0.248796, 0)]},
        "rotation": ranged(-0.01, 0.01), "rotationRate": ranged(-0.025, 0.025),
        "intensity": 3.0, "alpha2": 0.5, "tint": {"a": [0.917647, 0.917647, 0.917647], "b": [0.682353, 0.682353, 0.682353]},
        "alpha": {"min": 0, "max": 1, "of": "age", "ranged": True, "rangeOf": "age",
                  "fB": [cubic(0.2975, -69.632, 30.2019, 0.539166, 0), cubic(0.505, 0, 0, 0, 1), cubic(1e30, 14.8506, -33.9726, 22.9712, -3.84916)],
                  "fA": [cubic(0.3325, -29.3798, 14.6532, 0, 0), cubic(0.5525, 0, 0, 0, 0.54), cubic(1e30, 12.0516, -28.0652, 19.9755, -3.96196)]},
        "fades": {"nearCutoff": 0.2, "nearRange": 1.0, "farRange": 15.0, "farCutoff": 20.0}, "lodDropDistance": 20.0,
        "picture": "steam", "frames": 15, "frameIndex": 0, "animationRate": 0.4, "blend": "alpha",
    },
    "splashes": {
        "effect": 807061757, "prt3": -1301286196, "loop": 4.0, "color": "primary",
        "emitters": [{"shape": "plane", "axis": [0, 0.4, 0.2], "offset": [[0, 0, a], [0, 0, b]], "scale": ranged(s0, s1),
                      "radius": constant(1.0), "angle": 30, "rate": 4.0}
                     for a, b, s0, s1 in [(-1.5, -1.0, 0.28, 0.14), (-1.0, -0.5, 0.4, 0.2), (-0.5, 0.5, 0.4, 0.2),
                                          (0.5, 1.0, 0.4, 0.2), (1.0, 1.5, 0.4, 0.2)]],
        "lifespan": ranged(1, 0.75), "speed": ranged(0.6, 1.2), "gravity": 0.5, "drag": constant(0.1),
        "size": function(0.8, 1.5, [cubic(0.288333, -3.0313, 2.08384, 1.30435, 0), cubic(0.873333, 0.933053, -2.86387, 3.16879, -0.221276),
                                    cubic(1e30, 0, 0, 0.131579, 0.868421)]),
        "scaleX": 1.5, "scaleY": 1.5, "intensity": 4.0, "alpha2": 1.0,
        "alpha": function(0, 1, [cubic(0.465, -19.8917, 13.8744, 0, 0), cubic(0.738333, 10.6718, -24.3628, 15.7348, -2.12185),
                                 cubic(1e30, 16.212, -36.9453, 25.2546, -4.52128)]),
        "fades": {"nearCutoff": 1.0, "nearRange": 1.5, "farRange": 50.0, "farCutoff": 55.0}, "lodDropDistance": 57.0,
        "picture": "splash", "frames": 2, "frameIndex": 0.75, "animationRate": 0, "blend": "additive",
    },
}

# Effects that are a model, not sprites: "Forerunner Energy Stream Long 02" (Forge object -735518571, bloc -788514390,
# effe -1153166606), the long streaks of a map's waterfall. Its two particle systems are local, hold one particle each
# that never dies and does not move (starting and max count 1, "particles live forever", "disable velocity"), billboard
# style 10 ("local"), and the particle is the model pmdf 279794466 drawn through shdv 106108867: six pictures, four of
# them (system 1: with two more functions) sliding by "offset v"/"offset u" material functions of period 1 s, added to
# the scene (blend 9, source x its alpha). Numbers only: the model and its pictures are not exported.
# EXACT (tags): everything below but `axes`. `intensity` and `alpha2` are functions of the camera's distance over the
# effect's range [0, 200] units. `scroll`: cycles a second of each picture's slide, by its index in the material
# (INFERRED: the function's wave type 6 read as a sawtooth, 0 to -1 or, system 1's second u, 0 to 1).
# MEASURED (the game's pictures, at the map's FX scale of 5): the model's length (its y) stands up the world from the
# object, whichever way the object is turned there (it lies on its side), 7.5 units x the FX scale; its width (its z)
# runs along the object's up. How the game makes that frame from the marker is not read.
MODELS = {
    "energyStream": {
        "effect": -1153166606, "loop": 10.0, "model": 279794466, "vertices": 3456, "space": "local", "blend": "additive",
        "bounds": {"min": [-0.359251, -0.579164, -1.489831], "max": [0.359251, 6.926309, 1.489831]},
        "axes": {"length": "worldUp", "width": "objectUp", "source": "measured"},
        "fades": {"nearCutoff": 0.0, "nearRange": 0.0001, "farRange": 160.0, "farCutoff": 200.0}, "lodDropDistance": 200.0,
        "cameraRange": [0.0, 200.0],
        "layers": [
            {"prt3": 255473252, "color": "primary", "offset": [0.0, 0.0, -7.0], "size": 1.0, "scaleX": 0.75, "scaleY": 1.0,
             "intensity": function(1.0, 250.0, [cubic(0.796667, 0, 0, 0, 1.0), cubic(1e30, 0, 0, -4.91803, 4.91803)], of="camera"),
             "alpha": 1.0, "alpha2": constant(1.0), "frameIndex": 1.0,
             "pictures": [2085518271, -1466678930, 226144825, 1743576194, -1239267157, 909747215],
             "scroll": [{"picture": 0, "v": -1.0}, {"picture": 1, "v": -1.4}, {"picture": 2, "v": -2.0}, {"picture": 3, "v": -0.15}]},
            {"prt3": -1819255022, "color": "secondary", "offset": [0.0, 0.0, -7.2], "size": 1.0, "scaleX": 1.0, "scaleY": 1.05,
             "intensity": constant(30.0), "alpha": 1.0,
             "alpha2": function(0.0, 1.0, [cubic(0.805, 0, 0, 0, 1.0), cubic(1e30, 0, 0, -5.12821, 5.12821)], of="camera"),
             "frameIndex": 1.0,
             "pictures": [2085518271, -72222524, -1466678930, 1743576194, -525236736, -1473517142],
             "scroll": [{"picture": 0, "v": -1.0}, {"picture": 1, "v": -0.4, "u": -0.05}, {"picture": 2, "v": -0.8, "u": 0.2},
                        {"picture": 3, "v": -0.15}]},
        ],
        # Its third part, not read: a generator system (efge 1363059485: at most 58 quads, added, shown from 18 to 60
        # units of the camera) one unit under the marker
        "generator": {"tag": 1363059485, "offset": [-1.0, 0.0, 0.0], "instances": 58, "cameraRange": [18.0, 60.0], "decoded": False},
    },
}

# The flipbooks: bitm id, and the atlas they are laid out in (cell side in pixels, columns)
BITMAPS = {"steam": (631483598, 256, 4), "splash": (414382808, 256, 2)}


def _direction(vector, to_viewer):
    origin = to_viewer((0.0, 0.0, 0.0))
    axis = [a - b for a, b in zip(to_viewer([float(v) for v in vector]), origin)]
    length = math.sqrt(sum(v * v for v in axis))
    return [round(v / length, 6) for v in axis] if length > 0 else None


def _color(index, fallback):
    """The forge colour of a map's index, else the effect's default; None when neither is one the table has."""
    return FORGE_COLORS.get(index if isinstance(index, int) and not isinstance(index, bool) else fallback, FORGE_COLORS.get(fallback))


def placed(objects, settings, to_viewer, usable):
    """The map's effect objects: [{"effect", "position" (the marker, in the file's axes and meters), "up", "forward",
    "fxScale", "primary", "secondary" (linear RGB)}]. `settings` {index: plain #8/#25}, the FX properties of those that
    have them: key 7 the FX scale, keys 4 and 6 the primary and secondary colour indexes (inferred from the beacon,
    where they match the effect's colours)."""
    out = []
    for item in objects:
        name = PLACED.get(getattr(item, "global_id", None))
        if name is None or not usable(item):
            continue
        fields = settings.get(getattr(item, "index", None))
        fields = fields if isinstance(fields, dict) else {}
        up = [float(v) for v in item.rotation_up]
        norm = math.sqrt(sum(v * v for v in up)) or 1.0
        engine = [float(p) + u / norm * MARKER_UP for p, u in zip(item.position, up)]
        scale = fields.get(7)
        primary, secondary = DEFAULT_COLORS[name]
        out.append({
            "effect": name,
            "position": [round(v, 4) for v in to_viewer(engine)],
            "up": _direction(up, to_viewer),
            "forward": _direction(item.rotation_forward, to_viewer),
            "fxScale": float(scale) if isinstance(scale, (int, float)) and not isinstance(scale, bool) and scale > 0 else 1.0,
            "primary": _color(fields.get(4), primary),
            "secondary": _color(fields.get(6), secondary),
        })
    return out


def settings_of(elements, plain):
    """{index: plain #8/#25} for the map file's objects (its #3 elements) that carry FX properties."""
    found = {}
    for index, element in enumerate(elements):
        try:
            block = element.get_by_id(8).get_by_id(25)
        except AttributeError:
            continue
        if block is not None:
            found[index] = plain(block)
    return found


def describe(tags, meters):
    """The environment's "effects" entry: the systems (SYSTEMS), the gravity they fall by, and each flipbook as a PNG data
    URI (its frames in a grid: `columns` of `cell` pixels), from `tags`: {bitmap id: tag bytes}."""
    pictures = {}
    for name, (tag_id, cell, columns) in BITMAPS.items():
        frames = bitmap.decode_layers(tags[tag_id])
        png = bitmap.encode_png(bitmap.atlas(frames, cell, columns))
        pictures[name] = {"uri": "data:image/png;base64," + base64.b64encode(png).decode(), "columns": columns,
                          "rows": -(-len(frames) // columns)}
    return {"unitMeters": meters, "gravity": GRAVITY, "systems": SYSTEMS, "models": MODELS, "pictures": pictures,
            "source": "effe -590121296 and 807061757 (Forge objects 1694480405, -106979345); see the render README, \"Waterfall\""}
