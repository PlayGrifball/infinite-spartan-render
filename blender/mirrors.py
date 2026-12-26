"""What a map's surfaces mirror in its Blender file: pictures of what stands round them, as the game draws them of a Forge map.

EXACT, as Grif's gameBakedMirrors.ts and gameReflections.ts have it from the game: a surface mirrors the picture taken over the map, as
much of it as it sees of the sky (its light probes: probelight.py), and in a Reflection Volume that volume's own picture whole, read to
the side of its box that the ray meets; the ray is the plain mirror's, and what comes back is the Fresnel term's share, which rises at a
low angle to 1 - the roughness and no further.
OURS: the pictures are not drawn of the map but made of its sky and its haze: over the map its ground lies under the horizon, and in a volume its
cliffs stand up to CLIFF. They are blurred for LEVELS roughnesses, by the game's own lobe (GGX) round the mirrored ray."""
import math

import numpy

import gamesky
from nodemath import THREE, Wire

NAMES = ("mirrored over the map", "mirrored in a volume")
LEVELS, WIDTH, HEIGHT = 4, 96, 48
# How high over the horizon a map's cliffs end, seen from its court (sines: all cliff up to the first, all sky from the second)
CLIFF = (0.45, 0.65)
# ... and seen from over the map, the mountains round it, which stand further off (meters)
PEAKS, PEAKS_AT = (0.35, 0.6), 600.0
# How far the cliffs stand, and how high over the ground the picture of the map is taken (meters)
CLIFFS_AT, OVER_GROUND = 150.0, 155.0
# FITTED: the light of the map's own rocks and water before the haze lies on them
GROUND = 0.12
# FITTED: how much of the sky a volume's picture has, and the least roughness it is read for: its blue patch on a court's floor is faint and soft
VOLUME_SKY, SOFTEST = 0.4, 0.34
# The sun is a lamp in the file: its glare is no brighter than this here
GLARE = 8.0
# Exact: a volume's picture comes in over this distance into its box, where the map does not say otherwise (meters)
BLEND = 0.5 * gamesky.UNIT


def surroundings(environment, reach):
    """The two pictures, over the map and in a volume: (HEIGHT, WIDTH, 3) each, rows from the bottom up as Blender has a sky's.
    `reach` is how much of the haze's light there is."""
    turn, up = angles()
    ways = numpy.stack([numpy.cos(up) * numpy.sin(turn), -numpy.cos(up) * numpy.cos(turn), numpy.maximum(numpy.sin(up), gamesky.LOWEST)], axis=-1)
    sky = numpy.minimum(numpy.nan_to_num(gamesky.radiance(gamesky.settings(environment), ways / numpy.linalg.norm(ways, axis=-1, keepdims=True), disc=False)), GLARE)
    rise = numpy.sin(up[:, 0])
    away = numpy.append(numpy.where(rise < 0, OVER_GROUND / numpy.maximum(-rise, 1e-3), 1.0), (CLIFFS_AT, PEAKS_AT))
    haze = gamesky.haze(environment, numpy.minimum(away, 3000.0))
    light, left = haze if haze else (numpy.zeros((len(away), 3)), numpy.ones((len(away), 3)))
    seen = light * reach + left * GROUND
    cliff, peak = (numpy.clip((high - rise) / (high - low), 0.0, 1.0)[:, None, None] for low, high in (CLIFF, PEAKS))
    return numpy.where(rise[:, None, None] < 0, seen[:-2, None], sky * (1.0 - peak) + seen[-1] * peak), sky * VOLUME_SKY * (1.0 - cliff) + seen[-2] * cliff


def angles():
    """Where each pixel looks, in Blender's axes: round the vertical from -x over -y, and up from the horizon."""
    return numpy.meshgrid((numpy.arange(WIDTH) + 0.5) / WIDTH * 2.0 * math.pi - math.pi, ((numpy.arange(HEIGHT) + 0.5) / HEIGHT - 0.5) * math.pi)


def blurred(picture, roughness):
    """A picture of all round as a surface of that roughness mirrors it."""
    if roughness < 0.05:
        return picture
    turn, up = angles()
    ways = numpy.stack([numpy.cos(up) * numpy.cos(turn), numpy.cos(up) * numpy.sin(turn), numpy.sin(up)], axis=-1).reshape(-1, 3).astype(numpy.float32)
    light, size, a2 = picture.reshape(-1, 3), numpy.cos(up).reshape(-1), roughness ** 4
    # The lobe by the half way between the ray and what it brings, cos^2 = (1 + cos) / 2, and by how straight it falls in
    cosine = numpy.clip(ways @ ways.T, -1.0, 1.0)
    lobe = a2 / ((1.0 + cosine) * 0.5 * (a2 - 1.0) + 1.0) ** 2 * numpy.maximum(cosine, 0.0) * size
    return (lobe @ light / lobe.sum(1, keepdims=True)).reshape(picture.shape)


def sheets(environment, reach):
    """Both pictures, each at every level in one sheet: a tile for each level, with the texels over a tile's sides round it. (Side by side in
    one, Blender's own blur of a picture that is seen from afar would run from the one into the other.)"""
    made = []
    for picture in surroundings(environment, reach):
        tiles = [blurred(picture, level / (LEVELS - 1.0)) for level in range(LEVELS)]
        made.append(numpy.concatenate([numpy.concatenate([t[:, -1:], t, t[:, :1]], axis=1) for t in tiles]).astype(numpy.float32))
    return made


def image_of(bpy, name, picture):
    """A picture of light, (height, width, 3 or 4), rows from the bottom up, as one of the file's."""
    height, width = picture.shape[:2]
    if picture.shape[2] == 3:
        picture = numpy.dstack([picture, numpy.ones((height, width, 1), numpy.float32)])
    image = bpy.data.images.new(name, width, height, alpha=True, float_buffer=True)
    image.colorspace_settings.name = "Linear Rec.709"
    image.alpha_mode = "CHANNEL_PACKED"
    image.pixels.foreach_set(picture.astype(numpy.float32).ravel())
    image.file_format = "OPEN_EXR"
    image.update()
    return image


def in_blender(point):
    """A place in the GLB's axes (y up) in Blender's."""
    return float(point[0]), -float(point[2]), float(point[1])


def volume_box(volume):
    """(where a Reflection Volume's picture is taken, its box's low and high corner) in Blender's axes."""
    a, b = in_blender(volume["min"]), in_blender(volume["max"])
    return in_blender(volume["position"]), tuple(map(min, a, b)), tuple(map(max, a, b))


def mirrored(m, images, place, normal, incoming, rough, sky_share, volume=None):
    """What a surface mirrors, before its Fresnel term, of the two pictures (sheets). `volume` is volume_box's; `sky_share` is how much it sees of the sky."""
    ray = normal * (2.0 * m.dot(normal, incoming)) - incoming

    def picture(way, image, rough):
        level = m.clamp(rough) * (LEVELS - 1.0)
        first = m.least(m.floor(level), LEVELS - 2.0)
        x, y, z = (m.part(way, k) for k in range(3))
        flat = m.power(x * x + y * y, 0.5)
        across = (m.angle(y, x) / (2.0 * math.pi) + 0.5) * float(WIDTH) + 1.0
        # (Cubic: the other ways read a blur of the whole sheet where the direction jumps from one pixel to the next. It reads two texels to each side)
        up = m.least(m.most((m.angle(z, flat) / math.pi + 0.5) * float(HEIGHT), 1.5), HEIGHT - 1.5)

        def tile(step):
            found = m.node("ShaderNodeTexImage", image=image, extension="EXTEND", interpolation="Cubic")
            m.put(m.join(across / (WIDTH + 2.0), ((first + step) * float(HEIGHT) + up) / float(LEVELS * HEIGHT), 0.0), found.inputs["Vector"])
            return Wire(m, found.outputs["Color"], THREE)
        return m.mix(tile(0.0), tile(1.0), level - first)

    over_the_map = picture(ray, images[0], rough) * sky_share
    if volume is None:
        return over_the_map
    return m.mix(over_the_map, picture(fitted(m, place, ray, volume), images[1], m.most(rough, SOFTEST)), inside(m, place, *volume[1:]))


def inside(m, place, low, high):
    """How much of a volume's picture a place takes: all of it from BLEND within its box on."""
    share = 1.0
    for k in range(3):
        at = m.part(place, k)
        deep = m.clamp(m.least(at - low[k], high[k] - at) / BLEND)
        share = deep * deep * (3.0 - 2.0 * deep) * share
    return share


def fitted(m, place, ray, volume):
    """Where a volume's picture is read for a ray: toward the side of its box that the ray meets."""
    centre, low, high = volume
    reach, parts = None, []
    for k in range(3):
        # (a hair aside, where the ray goes along a side)
        at, along = m.part(place, k), m.part(ray, k) + 1e-5
        side = m.most((high[k] - at) / along, (low[k] - at) / along)
        reach = side if reach is None else m.least(reach, side)
        parts.append((at, along))
    return m.join(*(at + along * reach - centre[k] for k, (at, along) in enumerate(parts)))
