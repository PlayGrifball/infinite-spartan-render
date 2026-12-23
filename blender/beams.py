"""The beams the Forge "Forerunner Beacon Flare Large" shoots into the sky, for the theater to draw: where each one
stands on a map (the court's extras, beacons) and how its effect plays (the level's environment, describe). Pure.

The chain, read from the tags (TheHaloArchive/TagStructs layouts): Forge object -374294945 -> bloc 1063257294, whose
attachment is effect -465505411 at the flare model's marker (0, 0, 0.2 model units, its x turned straight up).

The effect (exact, from its tags, its GPU shaders' DXIL and the executable; units are the game's, 3.048 m each, and
seconds): event "main" plays 4 s, then "delay" 4 s, looping. Over "main" every particle system's emitter rides the
marker's up axis from 0 to 80 units (the column's from 2.5 to 82.5) by "system age", which is the event's age over
its duration (exe 0x1405824ac: t / 4 s; 1 once "main" is over). Each system's property curves are the game's own
functions (segments of cubics and a range), of particle age (0..1 over its life), system age or a per-particle random
number. The systems drawn here, with their pictures and pixel shaders:
- column (PS7, prt3 2021781256): two world-space emitters dropping velocity-aligned streaks (sprite 16 x 2 units)
  that fall back down the axis at 2..4 units/s with drag 0.2; the streak bitmap -62213848 is read twice (colour and
  alpha, its red channel), its UVs warped by distortion bitmap 1743576194 (BC5 signed, strength 0.1, sliding
  (0.5 t, -0.5 t) at half scale in u); drawn without the camera's exposure.
- sparks (PS6, prt3 -1361917313): 12 a unit of the emitter's rise, 0.25..0.5 units/s, bitmap -217593546.
- base flash (PS5, prt3 123214818): one at the marker, bitmap -217593546.
- ball (PS2 prt3 1627651573, PS3 prt3 80701847) and haze (PS4 prt3 21216632): one sphere each (pmdf -556104262,
  radius 0.1 x size) at the emitter, fresnel-faded; bitmaps 182339382 / 1114614664 (PS2), -72222524 (PS3), 10098 (PS4).
Colours: the Forge object's default colours (forg 81 "forge colors"): override 1 forge_color_lightblue, override 2
forge_color_azul; which override is which is INFERRED (the object names primary and secondary, the effect 1 and 2).

Every system fades with its particle's depth from the camera (the particle vertex shader -1218669534: alpha x
saturate((depth - near cutoff) / near range) x saturate((far cutoff - depth) / far range), "fades", the prt3's own
numbers), and the effect's second level of detail, from 160 units, is non-rendering ("lodDrop"). Every picture but
the distortion map is an sRGB bitmap (its curve byte), which the game's sampler turns to linear light ("curves").

How the emitters play (exact, the executable's emitter update 0x14048de3c, its spawn 0x14063a428 and the constants it
hands the GPU, 0x14057bfc0): an emitter's place on its path is worked out again every update from the system age; a
world-space particle (the column's, the sparks') is born there and left, a local-space one (the ball's, the haze's,
the glows') is drawn through the emitter's own transform, so it rides; a system sends particles only while its event
plays: its "particle starting count" at the first update ("count"), its rate by the second ("rate"), its count a unit
by the distance the emitter moved ("perUnit"). The column's two emitters have a starting count of 1 and a rate.

Fog ("fog", a system): the particle vertex shader multiplies the tint by the atmospheric fog's transmittance at the
particle when cbParticleRenderConstants[15].z is set. The particle tags of the ball, its layer, the haze and the glows
PS9-PS14 carry the render flag "no atmosphere fog"; those of the column, the sparks and prt3 123214818 (the flash and
the bright glow PS8) do not: fogged. INFERRED: that the tag's flag is what sets that constant (its CPU writer was not
read).

Not described: the tracer -1175966207 (its spawn rate, size scale and start velocity are set by CPU code not found)
and the small glows PS0/1, PS8-PS14. G (the particles' size and step scale, set by CPU code) is taken as 1."""
import base64
import math

import bitmap

BEACON = -374294945
# The flare model's marker, model units above its origin along the object's up
MARKER_UP = 0.2
# The effect's two events (s) and the emitters' rise along the marker's up axis (units)
LOOP = {"main": 4.0, "delay": 4.0}
RISE = 80.0
# forg 81 "forge colors": the Forge object's default primary (lightblue) and secondary (azul) colours
COLORS = {"override1": [0.425905, 0.694080, 0.796917], "override2": [0.0, 0.163641, 0.487765]}
# The bitmaps the systems draw with, by name
BITMAPS = {"streak": -62213848, "distortion": 1743576194, "spark": -217593546, "ballBase": 182339382,
           "ballAlpha": 1114614664, "ballLayer": -72222524, "haze": 10098,
           "glow9": 374461505, "glow10": 2095881991, "glow11": 2080804338, "glow12": 1599782622, "glow13": -2123050213,
           "glow14": -506938818}
# The largest side a picture is kept at in the file (a bigger one is shrunk: the 1024-pixel glow is seen small)
PICTURE_SIDE = 512
# The effect's last level of detail (non-rendering): the camera distance, in units, it starts at
LOD_DROP = 160.0
# The systems' camera fades (units), as the effect's particle systems set them: none (the game's own "none": a tiny
# range and a far cutoff), the base's (the flash), the head's (the ball, the haze and the glows)
NO_FADES = {"nearCutoff": 0.0, "nearRange": 0.0001, "farRange": 0.0001, "farCutoff": 10000.0}
BASE_FADES = {"nearCutoff": 0.5, "nearRange": 1.0, "farRange": 80.0, "farCutoff": 100.0}
HEAD_FADES = {"nearCutoff": 0.5, "nearRange": 1.0, "farRange": 140.0, "farCutoff": 160.0}


def cubic(maximum, c3, c2, c1, c0):
    """A function segment, the game's type 7: c3 x^3 + c2 x^2 + c1 x + c0 for x up to `maximum`."""
    return [maximum, c3, c2, c1, c0]


def function(lo, hi, segments, of="age", clamp=True):
    """A property: lerp(lo, hi, v), v the first segment whose maximum x reaches saturate(input), clamped 0..1 when the
    function's flag says (bit 2: every function here). `of`: "age" (the particle's, 0..1 over its life), "system"
    (the system age) or "random" (a random number a particle)."""
    return {"min": lo, "max": hi, "of": of, "clamp": clamp, "segments": segments}


def constant(value):
    return function(value, value, [cubic(1.0, 0, 0, 0, 0)], clamp=False)


def ranged(lo, hi):
    """A ranged constant: lerp(lo, hi, a random number a particle)."""
    return function(lo, hi, [cubic(1.0, 0, 0, 1, 0)], of="random")


# Each system's numbers as its prt3 and the effect's emitters set them (lengths in units, times in s)
SYSTEMS = [
    {
        "name": "column", "prt3": 2021781256, "space": "world", "emitters": [
            {"color": "override1", "count": 1, "rate": function(6, 4, [cubic(0.388333, 1.656371, -7.917627, 5.4, 0), cubic(1.0, 0, 0, 0, 1)], of="system")},
            {"color": "override2", "count": 1, "rate": function(4, 3, [cubic(0.255, 19.189102, -25.165142, 9.090909, 0), cubic(1.0, 0, 0, 0, 1)], of="system")},
        ],
        "path": [2.5, 82.5], "speed": ranged(-4, -2), "drag": 0.2, "lifespan": ranged(1, 2),
        "size": constant(1.0), "sprite": [-8, -1, 16, 2], "billboard": "velocity",
        "scaleX": function(0.1, 1, [cubic(0.345, -26.555241, 9.92152, 2.636364, 0), cubic(1.0, 0, 0, 0, 1)], of="system"),
        "scaleY": {"min": 1, "max": 1.75, "of": "age", "ranged": True,
                   "fB": [cubic(0.208333, 5.663658, -5.173529, 0, 1), cubic(0.466667, 27.741173, -26.607059, 6.055958, 0.468986), cubic(1.0, 0, 0, -0.6, 0.6)],
                   "fA": [cubic(0.471667, 7.452863, -4.968647, -0.558305, 0.73), cubic(1.0, 0, 0, -0.271293, 0.271293)]},
        "intensity": function(1, 100, [cubic(0.513333, -0.452596, 3.643954, -3.55, 1), cubic(1.0, 0.041969, -0.066292, -0.131785, 0.156108)]),
        "alpha": function(0, 1, [cubic(0.205, -232.149902, 71.386108, 0, 0), cubic(1.0, 3.980418, -7.194605, 2.447957, 0.76623)]),
        "alpha2": function(0, 1, [cubic(0.185, -81.173256, 32.548126, 0, 0), cubic(0.65, 9.52471, -15.886428, 8.608357, -0.50914),
                                  cubic(1.0, 0, 0, 0.028571, 0.971429)], of="system"),
        "rotation": 0.5, "fades": NO_FADES,
        "pixel": {"base": "streak", "alpha": "streak", "red": True, "distortion": "distortion", "distortionStrength": 0.1,
                  "distortionScale": [0.5, 1.0], "distortionSlide": [-0.5, 0.5], "exposed": False},
    },
    {
        "name": "sparks", "prt3": -1361917313, "space": "world", "emitters": [{"color": "override2", "perUnit": 12}],
        "path": [0, RISE], "speed": ranged(0.25, 0.5), "spray": {"radius": 0.34, "angle": 90}, "drag": 0, "lifespan": ranged(1, 1.5),
        "size": ranged(0.02, 0.05), "scale": function(0, 1, [cubic(1.0, 2, -3, 0, 1)]), "sprite": [-1, -1, 2, 2], "billboard": "camera",
        "intensity": function(1, 15, [cubic(1.0, -0.349207, 1.460318, -2.111112, 1)]),
        "alpha": function(0, 1, [cubic(1.0, 0.552631, -1.552631, 0, 1)]),
        "rotation": ranged(0, 0.1), "fades": NO_FADES,
        "pixel": {"base": "spark", "alpha": "spark", "red": True, "exposed": False},
    },
    {
        "name": "flash", "prt3": 123214818, "space": "local", "emitters": [{"color": "override2", "count": 1}],
        "path": [0, 0], "lifespan": constant(1.0),
        "size": function(0.55, 1.25, [cubic(1.0, 0.205128, -1.410257, 2.205128, 0)]), "sprite": [-1, -1, 2, 2], "billboard": "marker",
        "intensity": function(50, 1200, [cubic(1.0, -0.923078, 2.846156, -2.923078, 1)]),
        "alpha": function(0, 1, [cubic(1.0, 0, 0, -1, 1)]), "fades": BASE_FADES,
        "pixel": {"base": "spark", "alpha": "spark", "red": True, "exposed": False},
    },
    {
        "name": "ball", "prt3": 1627651573, "space": "local", "emitters": [{"color": "override1", "count": 1}],
        "path": [0, RISE], "lifespan": constant(2.0), "size": constant(7.5), "model": "sphere",
        "intensity": constant(150.0), "alpha": constant(1.0), "fades": HEAD_FADES,
        "pixel": {"base": "ballBase", "baseTransform": [1, -0.8, 0, -0.4], "alpha": "ballAlpha", "alphaTransform": [2, 1, 0, 0],
                  "red": True, "scrollV": "alpha", "distortion": "distortion", "distortionScale": [2, 2], "distortionSlide": [-0.5, 0],
                  "baseDistortion": 0.05, "alphaDistortion": 0.02, "fresnel": [2, 3], "exposed": True},
    },
    {
        "name": "ballLayer", "prt3": 80701847, "space": "local", "emitters": [{"color": "override1", "count": 1}],
        "path": [0, RISE], "lifespan": constant(2.0), "size": constant(7.5), "model": "sphere",
        "intensity": constant(50.0), "alpha": constant(1.0), "fades": HEAD_FADES,
        "pixel": {"base": "ballLayer", "baseTransform": [1.5, 1, 0, 0], "scrollV": "base", "distortion": "distortion",
                  "distortionScale": [2, 2], "distortionSlide": [-0.5, 0], "baseDistortion": 0.02, "fresnel": [2, 4], "exposed": True},
    },
    {
        "name": "haze", "prt3": 21216632, "space": "local", "emitters": [{"color": "override1", "count": 1}],
        "path": [0, RISE], "lifespan": constant(4.0), "size": constant(16.0), "scaleX": constant(2.0), "model": "sphere",
        "intensity": constant(1.0), "alpha": constant(0.2), "fades": HEAD_FADES,
        "pixel": {"base": "haze", "fresnel": [1, 8], "exposed": True},
    },
]

# The glows riding the head (PS8-PS14): one camera-facing particle each for the 4 s of "main", additive, no fade but
# the camera's (near 0.5..1, far 140..160), as their prt3s set them
def _glow(name, prt3, picture, size, intensity=1.0, sprite=(-1, -1, 2, 2), scale_x=1.0, rotation=0.0):
    return {"name": name, "prt3": prt3, "space": "local", "emitters": [{"color": "override1", "count": 1}],
            "path": [0, RISE], "lifespan": constant(4.0), "size": constant(size), "scaleX": constant(scale_x),
            "sprite": list(sprite), "billboard": "camera", "intensity": constant(intensity), "alpha": constant(1.0),
            "rotation": rotation, "fades": HEAD_FADES,
            "pixel": {"base": picture, "alpha": picture, "exposed": False}}


GLOWS = [
    _glow("glow8a", 123214818, "spark", 1.5, 150.0, rotation=ranged(0, 0.1)),
    _glow("glow8b", 123214818, "spark", 5.0, 1.5, rotation=ranged(0.2, 0.3)),
    _glow("glow9", -1882784862, "glow9", 1.0),
    _glow("glow10", -130786867, "glow10", 5.0, sprite=(-2, -1, 4, 2)),
    _glow("glow11", -153751691, "glow11", 6.0),
    _glow("glow12", -459000399, "glow12", 1.0, sprite=(-8, -1, 16, 2), scale_x=1.2),
    _glow("glow13", 1565349781, "glow13", 1.0, sprite=(-2, -1, 4, 2)),
    _glow("glow14", 566392183, "glow14", 4.0),
]
SYSTEMS += GLOWS
# The systems the game's atmospheric fog dims: every one whose particle tag lacks "no atmosphere fog"
FOGGED = {"column", "sparks", "flash", "glow8a", "glow8b"}
for _system in SYSTEMS:
    _system["fog"] = _system["name"] in FOGGED


def beacons(objects, to_viewer, usable):
    """Where each Large Beacon's effect stands: [{"position": [x, y, z], "up": [x, y, z]}] in the file's axes and meters
    (the marker, MARKER_UP along the object's own up, and that up)."""
    out = []
    for item in objects:
        if getattr(item, "global_id", None) != BEACON or not usable(item):
            continue
        up = [float(v) for v in item.rotation_up]
        norm = math.sqrt(sum(v * v for v in up)) or 1.0
        scale = float(item.scale[2]) if len(item.scale) > 2 else 1.0
        engine = [float(p) + u / norm * MARKER_UP * scale for p, u in zip(item.position, up)]
        origin = to_viewer((0.0, 0.0, 0.0))
        axis = [a - b for a, b in zip(to_viewer([u / norm for u in up]), origin)]
        length = math.sqrt(sum(v * v for v in axis)) or 1.0
        out.append({"position": [round(v, 4) for v in to_viewer(engine)], "up": [round(v / length, 6) for v in axis]})
    return out


def describe(tags, meters):
    """The environment's "beam" entry: the effect's loop, rise and colours, its systems (SYSTEMS) and their pictures
    as PNG data URIs and how each is sampled ("curves": "srgb", "linear" or the tag's own number), from `tags`:
    {bitmap id: (tag bytes, [resource chunk bytes])}. Lengths stay in the game's units; `meters` is one unit in the
    file's meters."""
    pictures, curves = {}, {}
    for name, tag_id in BITMAPS.items():
        tag, resources = tags[tag_id]
        curves[name] = bitmap.curve(tag)
        picture = bitmap.decode(tag, resources)
        if max(picture.shape[:2]) > PICTURE_SIDE:
            step = max(picture.shape[:2]) // PICTURE_SIDE
            picture = bitmap.shrink(picture, step)
        pictures[name] = "data:image/png;base64," + base64.b64encode(bitmap.encode_png(picture)).decode()
    return {
        "unitMeters": meters, "loop": LOOP, "rise": RISE, "colors": COLORS, "systems": SYSTEMS, "pictures": pictures,
        "curves": curves, "lodDrop": LOD_DROP,
        "source": "effe -465505411 (Forge object -374294945); see the render README, \"Tower beams\"",
    }
