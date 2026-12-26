"""The game's sun on a surface of a Blender file: what its own shader takes of the light, and the clouds' shadows, as corrections of the
colours Blender's own surface is lit by. The sun is the file's only lamp, so what is worked out toward it holds for all the light of a lamp.

EXACT, as Grif's gameDiffuse.ts, gameReflections.ts and gameCloudShadows.ts have it from the game: a light S on a surface of albedo A, metal m
and roughness r gives A (1 - m) S N.L (1 - F) (1 - r / 3) x Disney's term, and S N.L F D V with V = 1 / ((N.L (1 - k) + k) (N.V (1 - k) + k)),
k = ((1 + r) / 2)^2, F rising at a low angle to 1 - r and no further; the clouds are a picture laid over the world toward the sun.
Blender's surface has the same D, a (1 - F) of its own, and V as Smith has it."""
import numpy

import gamesky
from nodemath import THREE, Wire

GREY = (0.3086, 0.6094, 0.082)
# The lamp's highlight counts this many times (blendfile.light), and a surface's share of it so much less: a tint over 1 takes from the
# flat light in Blender
GLEAM = 4.0
FIELDS = ("minimumStrength", "gradient", "maximumStrength", "contrastFactor", "contrastThreshold", "opacity", "scalar", "tilt")


def fresnel(m, straight, rough, facing):
    """How much a surface mirrors, a colour: `straight` on, and its smoothness at a low angle (`facing` 1)."""
    return m.mix(straight, m.most(m.join(*((1.0 - rough,) * 3)), straight), facing)


def straight_on(m, colour, metal):
    """What a surface mirrors straight on: 0.04 of it, and its colour where it is metal."""
    return m.mix((0.04, 0.04, 0.04), colour, metal)


def hollows(m, normal, sun, shade, grain):
    """What a surface's own hollows leave of the sun: three tenths of a block's baked occlusion (`shade`), and all of a rock's `grain`, with a shadow in it
    where the light comes in flat (gameAo.ts, gameAoLeft)."""
    flat = m.clamp(2.0 * grain * grain - 1.0 + m.clamp(m.dot(normal, sun)))
    return (1.0 + 0.3 * (shade - 1.0)) * grain * flat


def lit(m, colour, metal, rough, normal, incoming, sun, clouds):
    """(the flat colour, what is mirrored straight on as grey, its tint) of a surface without metal that the sun lights as the game's does.
    `sun` is the way to it, `clouds` how much of it they let through."""
    toward = m.clamp(m.dot(normal, sun))
    seen, half = m.most(m.dot(normal, incoming), 0.001), m.half(incoming, sun)
    bend = m.clamp(m.dot(sun, half))
    straight = straight_on(m, colour, metal)
    grazing = m.power(1.0 - bend, 5.0)
    # Disney's term, and what a rough surface loses
    back = rough * (2.0 * bend * bend + 0.5) - 1.0
    flat = (1.0 - rough / 3.0) * (1.0 + m.power(1.0 - toward, 5.0) * back) * (1.0 + m.power(1.0 - m.least(seen, 1.0), 5.0) * back)
    # The game's highlight over Blender's: its F, which rises less, and its V
    k = (1.0 + rough) * (1.0 + rough) * 0.25
    ours = 1.0 / ((toward * (1.0 - k) + k) * (seen * (1.0 - k) + k))
    a2 = m.power(m.most(rough, 0.05), 4.0)
    smith = 0.5 / m.most(toward * m.power(a2 + (1.0 - a2) * seen * seen, 0.5) + seen * m.power(a2 + (1.0 - a2) * toward * toward, 0.5), 0.001)
    grey = m.most(m.dot(straight, GREY), 0.02)
    rise = (1.0 + (1.0 - grey) * grazing / grey)
    mirrored = fresnel(m, straight, rough, grazing)
    tint = mirrored * (ours / smith / (grey * rise * GLEAM)) * clouds
    # Blender's flat light goes without what its highlight takes: the game's own share in its place
    taken = 1.0 - m.least(m.dot(tint, GREY) * grey, 0.9)
    return colour * ((1.0 - metal) * flat * clouds) * ((1.0, 1.0, 1.0) + mirrored * -1.0) / taken, grey, tint


def basis(sun, tilt):
    """The two ways the clouds' picture is laid along, in the game's axes (gameCloudShadows.ts, cloudBasis)."""
    way = numpy.array(sun, float) / numpy.linalg.norm(sun) * (1.0 - tilt) + numpy.array((0.0, 0.0, tilt))
    way = way / numpy.linalg.norm(way)
    right = numpy.cross(way, (0.0, 1.0, 0.0))
    right = right / numpy.linalg.norm(right)
    return right, numpy.cross(right, way)


def through_clouds(m, image, clouds, place, sun):
    """How much of the sun comes through the clouds at `place` (in the game's axes, meters): their nearest cascade's, which reaches further
    than a map."""
    right, up = basis(sun, clouds["tilt"])
    near = clouds["cascades"][0]
    along = lambda way: (place[0] * float(way[0]) + place[1] * float(way[1]) + place[2] * float(way[2])) / (gamesky.UNIT * near["scale"])
    made = m.node("ShaderNodeTexImage", image=image)
    # (the picture's rows run down)
    m.put(m.join(along(right) + near["offsetX"] % 1.0, 1.0 - (along(up) + near["offsetY"] % 1.0), 0.0), made.inputs["Vector"])
    return left(m, clouds, m.part(Wire(m, made.outputs["Color"], THREE), 0))


def left(m, clouds, value):
    """What the sun is multiplied by for the picture's `value` (the level's remap)."""
    low, gradient = clouds["minimumStrength"], clouds["gradient"]
    under = m.over(low, value)
    dark = value / gradient + (1.0 - 1.0 / gradient) * low if gradient else 0.0
    value = m.mix(m.least(value, clouds["maximumStrength"]), dark, under) if low > 0 else m.least(value, clouds["maximumStrength"])
    value = m.clamp((value - clouds["contrastThreshold"]) * clouds["contrastFactor"] + clouds["contrastThreshold"])
    return m.clamp((1.0 + clouds["scalar"] * (value - 1.0)) * clouds["opacity"])


def readable(clouds):
    """Whether a level's cloud shadows (clouds.py) are all there: their numbers, a cascade and its picture."""
    cascades = (clouds or {}).get("cascades") or [{}]
    return all(isinstance((clouds or {}).get(name), (int, float)) for name in FIELDS) and cascades[0].get("picture") in (clouds or {}).get("pictures", {})
