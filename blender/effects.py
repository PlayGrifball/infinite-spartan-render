"""Forge effect objects a viewer draws as the game plays them: the waterfall a map builds from "Steam Falling Large Unlit"
and "Water Tubulent Splashes 4x16", and the flocks of "Birds Distant". Pure: court.py gives the map's placed effects (`placed`), environment_dump.py the
level environment's "effects" entry (`describe`): each effect's particle system as read from its tags (prt3, effe, the
particle shaders' DXIL; render README, "Waterfall") and its flipbook as one picture.

Lengths are in the game's units (the entry's `unitMeters` turns them into the file's meters), times in seconds. A
property is a game function (beams.function): lerp(min, max, v) of the particle's age, the system age or a random
number of its own. Camera-distance properties are given at the distance the game uses for them here (its lod curve
clamps the input to 1 for the steam; the splashes' cut-off only applies within a unit of the camera)."""
import base64
import json
import math
import struct
from pathlib import Path

import numpy

import bitmap
import palettes
from beams import BITMAPS as BEAM_BITMAPS
from beams import PICTURE_SIDE, constant, cubic, function, ranged
from dws import TagFile

# The Forge objects that are these effects (forge_objects.json: global id -> its name in the Forge menu), and the
# effect each plays (its bloc's effect, marker 0x991df5a2: 0.2 units up the object's up; EXACT, from the marker in each one's
# render model: its x runs along the object's up, its y along its left and its z against its forward)
PLACED = {1694480405: "steamFalling", -106979345: "splashes", -735518571: "energyStream", -1542820153: "birds"}
MARKER_UP = 0.2

# The colours the map's effects pick (property block #25 keys 4 and 6): indexes into forg 81 "forge colors". The energy
# stream's own defaults (its bloc's 0x5f61bb75) are not an index this table names: none (a colour it has no entry for is
# given as None, not as another colour)
FORGE_COLORS = palettes.BASIC
DEFAULT_COLORS = {"steamFalling": (55, 55), "splashes": (0, 0), "energyStream": (None, None), "birds": (0, 0)}

# The gravity the particle simulation's multiplier scales (units/s^2). EXACT: the program's own world gravity, which it gives
# the particles' constant buffer
GRAVITY = 4.1712594

# Each effect's particle system: the waterfall's prt3s, effe -590121296 (steam) and 807061757 (splashes); and the birds'
# (effe -1324560775), a white dove flying in 16 frames. EXACT (its acceleration's wander function: the particle update
# shader, shbc -2016091880).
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
        "depthFade": 1.0, "picture": "steam", "frames": 15, "frameIndex": 0, "animationRate": 0.4, "blend": "alpha",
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
        "depthFade": 0.25, "picture": "splash", "frames": 2, "frameIndex": 0.75, "animationRate": 0, "blend": "additive",
    },
    "birds": {
        "effect": -1324560775, "prt3": 1325925273, "color": "primary",
        # A flock, over and over (the effect is forced to loop): a wait, then birds for a while; then three times in four
        # a second wait and a while without any (an event that emits nothing)
        "bursts": {"wait": [0.0, 2.5], "emit": [1.0, 2.0], "rest": {"skip": 0.25, "wait": [3.0, 8.0], "last": [7.5, 15.0]}},
        "emitters": [{"shape": "cube", "radius": ranged(2.0, 4.0), "angle": 0, "rate": 6.5, "leastRate": 3.0}],
        "lifespan": ranged(10.0, 20.0), "speed": ranged(2.0, 5.0), "gravity": 0, "drag": constant(0.0),
        # In the game's axes (z up), as the update shader adds it, beside its gravity: a + (b - a) x a wander function of the
        # bird's age, mixed between its two phases by a number of the bird's own (the shader's function 10, up to 1.75: past b)
        "acceleration": {"a": [0.0, -1.0, 1.25], "b": [0.25, -0.25, 0.0], "phases": [0.5, 0.75]},
        "size": ranged(1.0, 0.5), "scale": function(0, 0.2, [cubic(1e30, -1.44393, -10.079879, 11.523809, 0)], clamp=False),
        # The sprite lies along its way ("parallel to direction"), the picture's left ahead: the particle vertex shader lays the
        # picture's right along the velocity, and the material turns the picture half round (its texture transform is -1, -1)
        "billboard": "velocity",
        "intensity": ranged(1.5, 0.5), "tint": {"a": [1.0, 1.0, 1.0], "b": [0.226966, 0.226966, 0.226966]},
        "alpha": constant(1.0), "alphaWhite": ranged(1.0, 0.25),
        "fades": {"nearCutoff": 10.0, "nearRange": 20.0, "farRange": 200.0, "farCutoff": 250.0}, "lodDropDistance": 150.0,
        "depthFade": 0.25, "exposureAmount": 0.3, "picture": "birds", "frames": 16, "frameIndex": ranged(0.0, 1.0), "animationRate": ranged(1.1, 2.4), "blend": "alpha",
    },
}

# Effects that are a model, not sprites: "Forerunner Energy Stream Long 02" (Forge object -735518571, bloc -788514390,
# effe -1153166606), the long streaks of a map's waterfall. Its two particle systems are local, hold one particle each
# that never dies and does not move (starting and max count 1, "particles live forever", "disable velocity"), billboard
# style 10 ("local"), and the particle is the model pmdf 279794466 drawn through shdv 106108867: six pictures, four of
# them (system 1: with two more functions) sliding by "offset v"/"offset u" material functions of period 1 s, added to
# the scene (blend 9, source x its alpha). With the model's and the layers' tags (describe's `stream`) the model, the
# pictures its shader samples and each layer's material constants are in the entry too (STREAM_MATERIAL below).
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

# The Gravity Hammer's blast, what goes out from its head as a swing lands: weap 32486's hit effect -1465803216. It fires three shots
# (proj -1893216031 and, from it, 987379636 twice) that each carry the wave, effe -421839187: one particle a wave, the model pmdf
# -1177732635 drawn through prt3 1813567568 (shbc -861437242 and -2087468055). With it: streaks (prt3 287235177), a ring that bends the
# picture (prt3 -1632800235: its normal map) and a light (gldf 715907552). EXACT (tags) but `waves`, when each shot leaves, which
# is INFERRED (the second and third leave the first at its end, 0.01 s on). Lengths in units, times in seconds; the curves are of
# each particle's age, the light's of its own 1 s. Not described: the shimmer behind each wave (prt3 -836796763), the generator's
# pieces (efge 1544191730) and the screen's kick.
MODELS["hammerBlast"] = {
    "effect": -1465803216, "model": -1177732635, "prt3": 1813567568, "waves": [0.0, 0.01, 0.02], "lifespan": 0.5, "size": 6.5,
    "scale": function(0.5, 1.0, [cubic(1e30, 0.947368, -2.89474, 2.94737, 0)]),
    "scaleX": function(0.25, 1.0, [cubic(1e30, 2.71429, -6.42857, 4.71429, 0)]),
    "alpha": function(0.0, 1.0, [cubic(0.09, 0, 0, 11.1111, 0), cubic(1e30, 0.9634, -0.80594, -1.27833, 1.12086)]),
    "tint": [1.0, 1.0, 1.0], "intensity": 1.0, "exposureAmount": 0.25, "depthFade": 2.0, "fresnel": {"intensity": 1.2, "power": 2.0},
    "distortion": {"scale": [1.25, 0.25], "slide": [0.0, -1.0], "strength": 0.1}, "slide": [0.0, -0.25],
    "streaks": {"count": 15, "lifespan": [0.1, 0.3], "speed": [4.0, 15.0], "angle": 23.0, "radius": 0.5, "axis": [0.1, 0.5, 1.0], "size": 0.15,
                "scale": function(0.25, 1.0, [cubic(1e30, -0.194444, -0.611111, 1.80556, 0)]), "stretch": [1.0, 8.0], "thin": 0.1, "intensity": 10.0,
                "tint": [1.0, 1.0, 1.0], "alpha": function(0.0, 1.0, [cubic(1e30, -0.0625, 1.125, -2.0625, 1.0)]),
                "palette": function(0.0, 1.0, [cubic(1e30, 0, 0.5, 0.5, 0)])},
    "ripple": {"lifespan": 0.12, "size": 0.5, "scale": function(1.5, 4.0, [cubic(1e30, 1.17475, -3.3494, 3.17465, 0)]),
               "alpha": function(0.0, 0.5, [cubic(1e30, 2.0, -3.0, 0, 1.0)]), "strength": 0.378},
    "light": {"color": [0.274, 0.723, 1.0], "intensity": function(0.0, 10.0, [cubic(1e30, 0.26316, 0.47368, -1.73684, 1.0)]), "seconds": 1.0, "radius": 2.0},
    # The bitmaps, by what they are to the drawing
    "pictures": {"pattern": 1722828573, "distortion": 561571200, "alpha": -505930262, "palette": -757917367, "streak": 1922547406,
                 "streakAlpha": 1367936301, "ripple": -1903044088},
}

# The explosion the Grifball mode sets off on a plate that is scored on, effe 1192997229 (goal_explosion.json): its fire and smoke
# ("systems"), its flash's dome, its light (gldf 1906711274), its sparks and embers (efge -402289237 and -2013405311), the wave that bends
# the picture (prt3 -977981258), its lens flare (lens 1018824038), and what it does to a camera near it (sefc 1695810265): the kick ("shake")
# and the blur and color over the whole picture ("screen"). EXACT (its tags, and the shaders and the program that play them) but how the
# flare's brightest parts turn white. Not described: the simpler versions it has for a camera over 20 units away. Lengths in units, times in
# seconds, colors linear; a layer's "sheet" is its flipbook's columns, rows and frames.
MODELS["goalExplosion"] = json.loads(Path(__file__).with_name("goal_explosion.json").read_text())
# A frame of its flipbooks as laid out, in pixels a side (they are 512 in the game)
GOAL_CELL = 256

# How a picture is written into the environment
DATA_URI = "data:image/png;base64,"

# The flipbooks: bitm id, and the atlas they are laid out in (cell side in pixels, columns)
BITMAPS = {"steam": (631483598, 256, 4), "splash": (414382808, 256, 2), "birds": (941494087, 256, 4)}

# The energy stream's material: shdv 106108867's `$Globals` as each layer's prt3 holds it ("material constants": 16-byte
# rows in the tag's resource section, byte offset = row x 16; the names are the DXIL reflection's, pixel shader shbc
# 1529962723). name: (row, component, kind): f a float, b a switch (an int, on when not 0).
STREAM_MATERIAL = {
    "premultipliedAlphaScale": (0, 2, "f"), "unpremultiplyAlpha": (0, 3, "b"),
    "depthFadeRange": (27, 0, "f"), "depthFadeAsVCoord": (1, 0, "b"), "exposureOverride": (1, 2, "b"), "exposureAmount": (1, 3, "f"),
    "distortTex01": (6, 0, "b"), "distortTex02": (6, 1, "b"),
    "tex01DistMultiplier": (9, 0, "f"), "tex02DistMultiplier": (9, 1, "f"), "tex01Pow": (9, 2, "f"), "tex01Mult": (9, 3, "f"),
    "tex02Pow": (10, 0, "f"), "tex02Mult": (10, 1, "f"), "texAlphaPow": (10, 2, "f"), "texAlphaMult": (10, 3, "f"),
    "distortionXStrength": (13, 0, "f"), "yDistortionPower": (13, 1, "f"),
    "texAlpha02Pow": (16, 0, "f"), "texAlpha02Mult": (16, 1, "f"),
    "uvCenterU": (19, 0, "f"), "uvCenterV": (19, 1, "f"), "texAlpha02Polar": (19, 2, "b"), "texAlpha01Polar": (19, 3, "b"),
    "texDistortPolar": (20, 0, "b"), "tex01Polar": (20, 1, "b"), "tex02Polar": (20, 2, "b"), "tex01RandOffset": (20, 3, "b"),
    "tex02RandOffset": (21, 0, "b"), "distRandOffset": (21, 1, "b"), "alpha01Rotate": (21, 2, "f"), "alpha01RandOffset": (21, 3, "b"),
    "alpha01UseAlpha": (22, 0, "b"), "alpha02UseAlpha": (22, 1, "b"), "tex01UseAlpha": (22, 2, "b"), "tex02UseAlpha": (22, 3, "b"),
    "distortAlpha01": (23, 2, "b"), "alpha01DistMultiplier": (23, 3, "f"),
    "alpha02Rotate": (24, 0, "f"), "alpha02RandOffset": (24, 1, "b"), "texAlpha01Invert": (24, 2, "b"), "texAlpha02Invert": (24, 3, "b"),
    "premultipliedAlpha": (25, 0, "b"), "tex02Invert": (25, 1, "b"), "tex01Invert": (25, 2, "b"), "multiplyTexs": (25, 3, "b"),
    "depthFadeRange": (27, 0, "f"), "depthFadeInvert": (27, 1, "b"), "depthFadeExponent": (27, 2, "f"),
}
# Each sampled picture's transform row (uv x its xy + its zw), in the order of a layer's `pictures`: Tex_Alpha, Tex_01,
# Texture_02, Tex_Distort, Tex_Alpha_02 (the sixth, Palette, is bound but the shader never samples it)
STREAM_TRANSFORMS = (3, 5, 8, 12, 15)
STREAM_ROWS = 28
# The curves of the two pictures the beam's entry carries (their tags' curve bytes: 3 and 5)
BEAM_CURVES = {1743576194: "linear", -72222524: "srgb"}
# pmdf: the model's compression bounds (a block on the main struct's field 80: flags, then the position's x, y and z
# ranges and the texcoord's u and v ranges as min, max pairs)
PMDF_COMPRESSION = 80


def material(data):
    """A stream layer's material from its prt3 tag: {"transforms": [[sx, sy, ox, oy] x 5], "constants": {name: value}}.
    The constants are the tag's first resource block (28 rows of 16 bytes). ValueError for a tag without them."""
    blocks = TagFile(data).resources()
    if not blocks or blocks[0][1] < STREAM_ROWS * 16 or blocks[0][0] + blocks[0][1] > len(data):
        raise ValueError("the tag has no material constants")
    at = blocks[0][0]
    constants = {}
    for name, (row, component, kind) in STREAM_MATERIAL.items():
        raw = data[at + row * 16 + component * 4:at + row * 16 + component * 4 + 4]
        constants[name] = struct.unpack("<i", raw)[0] != 0 if kind == "b" else round(struct.unpack("<f", raw)[0], 6)
    transforms = [[round(v, 6) for v in struct.unpack_from("<4f", data, at + row * 16)] for row in STREAM_TRANSFORMS]
    return {"transforms": transforms, "constants": constants}


def model(data):
    """A particle model (pmdf) as the viewer's mesh: {"vertices", "positions" (x, y, z), "uvs" (u, v) and "indices", each
    base64 of little-endian uint16, "bounds" and "uvBounds" ({"min", "max"}: a stored 0..65535 runs from min to max)}.
    The tag's vertices are compressed to 16 bits and unindexed (a triangle list: positions 8 bytes a vertex in its first
    resource block, texcoords 4 in its second); equal ones are joined here. ValueError for a tag that is not that."""
    tag = TagFile(data)
    compression, buffers = tag.child(PMDF_COMPRESSION), tag.resources()
    if compression is None or compression[1] < 44 or len(buffers) < 2 or buffers[0][1] % 24 or buffers[1][1] * 2 != buffers[0][1]:
        raise ValueError("not a compressed, unindexed particle model")
    x0, x1, y0, y1, z0, z1, u0, u1, v0, v1 = struct.unpack_from("<10f", data, compression[0] + 4)
    count = buffers[0][1] // 8
    positions = numpy.frombuffer(data, "<u2", count * 4, buffers[0][0]).reshape(count, 4)[:, :3]
    uvs = numpy.frombuffer(data, "<u2", count * 2, buffers[1][0]).reshape(count, 2)
    unique, indices = numpy.unique(numpy.concatenate([positions, uvs], axis=1), axis=0, return_inverse=True)

    def packed(values):
        return base64.b64encode(numpy.ascontiguousarray(values, "<u2").tobytes()).decode()

    return {"vertices": len(unique), "positions": packed(unique[:, :3]), "uvs": packed(unique[:, 3:]),
            "indices": packed(indices.reshape(-1)),
            "bounds": {"min": [round(v, 6) for v in (x0, y0, z0)], "max": [round(v, 6) for v in (x1, y1, z1)]},
            "uvBounds": {"min": [round(v, 6) for v in (u0, v0)], "max": [round(v, 6) for v in (u1, v1)]}}


def stream_bitmaps():
    """The bitmaps the stream's shader samples (each layer's first five pictures), once each."""
    return sorted({tag_id for layer in MODELS["energyStream"]["layers"] for tag_id in layer["pictures"][:len(STREAM_TRANSFORMS)]})


def describe_stream(stream):
    """The energy stream's model entry with what its tags give: `stream` {"model": pmdf bytes, "layers": {prt3 id: tag
    bytes}, "bitmaps": {id: (tag bytes, [resource chunk bytes])}}. -> (the entry, {str(bitmap id): PNG data URI}): the
    mesh as "mesh", each layer's "material", and the pictures no bigger than the beam's (beams.PICTURE_SIDE). A picture
    the beam's entry already carries (beams.BITMAPS: the distortion map, the ball's layer) is not written twice: the
    entry's "beamPictures" names it there ({str(bitmap id): the beam picture's name}). "pictureCurves" says how each is
    to be sampled ({str(bitmap id): "srgb" or "linear"}): the shader's mix is of linear light, and all but the distortion
    map are sRGB bitmaps."""
    entry = dict(MODELS["energyStream"], mesh=model(stream["model"]))
    entry["layers"] = [dict(layer, material=material(stream["layers"][layer["prt3"]])) for layer in entry["layers"]]
    shared = {tag_id: name for name, tag_id in BEAM_BITMAPS.items()}
    entry["beamPictures"] = {str(tag_id): shared[tag_id] for tag_id in stream_bitmaps() if tag_id in shared}
    # Each picture's curve as its tag says (the beam's two as theirs say: the distortion map linear, the ball's layer sRGB)
    entry["pictureCurves"] = {str(tag_id): curve for tag_id, curve in BEAM_CURVES.items() if tag_id in shared}
    pictures = {}
    for tag_id in stream_bitmaps():
        if tag_id in shared:
            continue
        tag, resources = stream["bitmaps"][tag_id]
        entry["pictureCurves"][str(tag_id)] = bitmap.curve(tag)
        picture = bitmap.decode(tag, resources)
        if max(picture.shape[:2]) > PICTURE_SIDE:
            picture = bitmap.shrink(picture, max(picture.shape[:2]) // PICTURE_SIDE)
        pictures[str(tag_id)] = DATA_URI + base64.b64encode(bitmap.encode_png(picture)).decode()
    return entry, pictures


def describe_blast(blast):
    """The hammer's blast with what its tags give: `blast` {"model": pmdf bytes, "bitmaps": {id: (tag bytes, [resource chunk
    bytes])}}. -> (the entry, {str(bitmap id): PNG data URI}): its sheet as "mesh", three corners a triangle: "positions"
    (units), "normals" and "uvs" as plain numbers (192 corners)."""
    tag = TagFile(blast["model"])
    data, compression, buffers = blast["model"], tag.child(PMDF_COMPRESSION), tag.resources()
    if compression is None or len(buffers) < 3 or buffers[1][1] * 2 != buffers[0][1] or buffers[2][1] != buffers[1][1]:
        raise ValueError("not a particle model with normals")
    count = buffers[0][1] // 8
    ranges = numpy.array(struct.unpack_from("<10f", data, compression[0] + 4)).reshape(5, 2)
    places = numpy.frombuffer(data, "<u2", count * 4, buffers[0][0]).reshape(count, 4)[:, :3] / 65535
    uvs = numpy.frombuffer(data, "<u2", count * 2, buffers[1][0]).reshape(count, 2) / 65535
    held = numpy.frombuffer(data, "<u4", count, buffers[2][0])
    normals = numpy.stack([numpy.maximum((held >> (10 * i) & 1023) / 1023 * 2.00098 - 1.00049, -1.0) for i in range(3)], axis=1)
    normals /= numpy.linalg.norm(normals, axis=1, keepdims=True)

    def plain(values, digits):
        return [round(float(v), digits) for v in values.reshape(-1)]

    mesh = {"positions": plain(ranges[:3, 0] + places * (ranges[:3, 1] - ranges[:3, 0]), 5), "normals": plain(normals, 4),
            "uvs": plain(ranges[3:, 0] + uvs * (ranges[3:, 1] - ranges[3:, 0]), 5)}
    entry, pictures = MODELS["hammerBlast"], {}
    for tag_id in entry["pictures"].values():
        picture = bitmap.decode(*blast["bitmaps"][tag_id])
        if max(picture.shape[:2]) > PICTURE_SIDE:
            picture = bitmap.shrink(picture, max(picture.shape[:2]) // PICTURE_SIDE)
        pictures[str(tag_id)] = DATA_URI + base64.b64encode(bitmap.encode_png(picture)).decode()
    return dict(entry, mesh=mesh), pictures


def goal_bitmaps():
    """The goal explosion's bitmaps: {id: how many columns its flipbook is laid out in, None for a single picture}."""
    goal = MODELS["goalExplosion"]
    found = {}
    for system in goal["systems"]:
        columns, _, frames = system["sheet"]
        found[system["pictures"]["base"]] = columns if frames > 1 else None
        found[system["pictures"]["palette"]] = None
        found[system["pictures"]["flow"]] = columns
    singles = [*goal["flash"]["pictures"].values(), goal["wave"]["picture"], goal["wave"]["mask"], *(ring["picture"] for ring in goal["flare"]["rings"]),
               *(picture for sparks in goal["sparks"] for picture in sparks["pictures"].values())]
    found.update(dict.fromkeys(singles))
    return {int(tag_id): columns for tag_id, columns in found.items() if tag_id is not None}


def describe_goal(tags):
    """The goal explosion's pictures, {str(bitmap id): PNG data URI}, from {id: (tag bytes, [resource chunk bytes])}: its flipbooks (and
    the maps of how they move from frame to frame) laid out as their layers' "sheet" says, the others as they are."""
    pictures = {}
    for tag_id, columns in goal_bitmaps().items():
        if columns is None:
            picture = bitmap.decode(*tags[tag_id])
        else:
            frames = bitmap.decode_layers(tags[tag_id][0])
            picture = bitmap.atlas(frames, min(GOAL_CELL, frames[0].shape[0]), columns)
        pictures[str(tag_id)] = DATA_URI + base64.b64encode(bitmap.encode_png(picture)).decode()
    return pictures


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
    """{index: the FX properties} for the map file's objects (its #3 elements) that carry them: #8/#25 is a list of one
    struct, and the properties are that struct's fields ({field id: value}). An object whose #25 is anything else has
    none (read as the list itself, `placed` found no field in it and every effect took scale 1 and its default colours)."""
    found = {}
    for index, element in enumerate(elements):
        try:
            block = element.get_by_id(8).get_by_id(25)
        except AttributeError:
            continue
        fields = plain(block) if block is not None else None
        if isinstance(fields, list) and len(fields) == 1:
            fields = fields[0]
        if isinstance(fields, dict):
            found[index] = fields
    return found


def describe(tags, meters, stream=None, blast=None, goal=None):
    """The environment's "effects" entry: the systems (SYSTEMS), the gravity they fall by, and each flipbook as a PNG data
    URI (its frames in a grid: `columns` of `cell` pixels), from `tags`: {bitmap id: tag bytes} (a flipbook without its tag is
    left out). With `blast` (see describe_blast) the hammer's blast's sheet and pictures, with `goal` (see describe_goal) the
    goal explosion's. With `stream` (see
    describe_stream) the energy stream's model, materials and pictures ("modelPictures", by bitmap id) too; without, its
    numbers only."""
    pictures = {}
    for name, (tag_id, cell, columns) in BITMAPS.items():
        if tag_id not in tags:
            continue  # a probe older than the effect: a viewer leaves out a system without its picture
        frames = bitmap.decode_layers(tags[tag_id])
        png = bitmap.encode_png(bitmap.atlas(frames, cell, columns))
        pictures[name] = {"uri": DATA_URI + base64.b64encode(png).decode(), "columns": columns,
                          "rows": -(-len(frames) // columns)}
    models, model_pictures = MODELS, {}
    if stream is not None:
        entry, model_pictures = describe_stream(stream)
        models = dict(MODELS, energyStream=entry)
    if blast is not None:
        entry, blast_pictures = describe_blast(blast)
        models, model_pictures = dict(models, hammerBlast=entry), {**model_pictures, **blast_pictures}
    if goal is not None:
        model_pictures = {**model_pictures, **describe_goal(goal)}
    return {"unitMeters": meters, "gravity": GRAVITY, "systems": SYSTEMS, "models": models, "pictures": pictures,
            "modelPictures": model_pictures,
            "source": "effe -590121296, 807061757 and -1324560775 (Forge objects 1694480405, -106979345, -1542820153); see the render README, \"Waterfall\" and \"Birds\""}
