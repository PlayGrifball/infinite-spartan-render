"""A level's sky read from its baked light-probe cube map (six HDR faces, stored in the engine's own axes: x forward,
y left, z up, the faces in Direct3D's order +x -x +y -y +z -z with Direct3D's face orientation): the picture to
show behind a court, where the sun is, and what colour the sky is. Pure numpy; no game data is in this file.

Directions below are the glTF scene's (y up, metres): an engine direction (x, y, z) is (-y, z, -x) there (forge.ROOT).
"""
import base64
import struct
import zlib

import numpy

FACES = 6
# the equirectangular picture's linear values are stored divided by this, so what is brighter than it clips
PICTURE_SCALE = 4.0
SUN_RADIUS_DEGREES = 3.0
# what the values were read from: the light-probe cube the game ships with a level, which for the Forge canvas is a
# default marker (cubemap_default_bsp01_marker) and not a capture of the sky the game shows
SOURCE = "level-template-probe"


def to_engine(direction):
    """A scene direction (x, y, z) as the engine's."""
    x, y, z = direction[..., 0], direction[..., 1], direction[..., 2]
    return numpy.stack([-z, -x, y], axis=-1)


def to_scene(direction):
    x, y, z = direction[..., 0], direction[..., 1], direction[..., 2]
    return numpy.stack([-y, z, -x], axis=-1)


def face_and_uv(direction):
    """For engine directions (n, 3): the Direct3D cube face (0 to 5) each looks at and its (u, v) in [0, 1], v down."""
    a = numpy.abs(direction)
    major = numpy.argmax(a, axis=-1)
    x, y, z = direction[..., 0], direction[..., 1], direction[..., 2]
    m = numpy.take_along_axis(a, major[..., None], axis=-1)[..., 0]
    m = numpy.where(m == 0, 1, m)
    face = numpy.zeros(major.shape, dtype=numpy.int64)
    u = numpy.zeros(major.shape)
    v = numpy.zeros(major.shape)
    cases = [
        (0, (major == 0) & (x > 0), -z, -y), (1, (major == 0) & (x <= 0), z, -y),
        (2, (major == 1) & (y > 0), x, z), (3, (major == 1) & (y <= 0), x, -z),
        (4, (major == 2) & (z > 0), x, -y), (5, (major == 2) & (z <= 0), -x, -y),
    ]
    for index, mask, cu, cv in cases:
        face = numpy.where(mask, index, face)
        u = numpy.where(mask, cu / m, u)
        v = numpy.where(mask, cv / m, v)
    return face, (u + 1) / 2, (v + 1) / 2


def sample_cube(faces, direction):
    """Colours (n, 3) of the cube, nearest pixel, for engine directions (n, 3); faces is (6, size, size, 3)."""
    size = faces.shape[1]
    face, u, v = face_and_uv(direction)
    x = numpy.clip((u * size).astype(int), 0, size - 1)
    y = numpy.clip((v * size).astype(int), 0, size - 1)
    return faces[face, y, x]


def equirect_directions(width, height):
    """Scene directions (height, width, 3) of an equirectangular picture, in three.js's convention: the top row is up,
    the middle column looks along -x... as THREE.EquirectangularReflectionMapping reads it (u = atan2(z, x) / 2pi + .5)."""
    u = (numpy.arange(width) + 0.5) / width
    v = 1 - (numpy.arange(height) + 0.5) / height
    phi = (u - 0.5) * 2 * numpy.pi
    theta = (v - 0.5) * numpy.pi
    cos = numpy.cos(theta)[:, None]
    return numpy.stack([cos * numpy.cos(phi)[None, :], numpy.sin(theta)[:, None] + 0 * phi[None, :],
                        cos * numpy.sin(phi)[None, :]], axis=-1)


def equirect(faces, width=1024, height=512):
    """The cube as an equirectangular picture (height, width, 3), linear."""
    directions = equirect_directions(width, height)
    return sample_cube(faces, to_engine(directions.reshape(-1, 3))).reshape(height, width, 3)


def sun(picture):
    """Where the brightest part of the sky is: its scene direction, its colour (the brightest channel 1) and its
    brightness (the picture's luminance there, as stored), from an equirectangular picture."""
    height, width, _ = picture.shape
    luminance = picture @ numpy.array([0.2126, 0.7152, 0.0722])
    directions = equirect_directions(width, height)
    upper = directions[..., 1] > -0.1
    flat = numpy.where(upper, luminance, 0)
    peak = numpy.unravel_index(numpy.argmax(flat), flat.shape)
    centre = directions[peak]
    near = (directions @ centre) > numpy.cos(numpy.radians(SUN_RADIUS_DEGREES))
    weights = luminance[near]
    colour = (picture[near] * weights[:, None]).sum(axis=0) / max(weights.sum(), 1e-9)
    direction = (directions[near] * weights[:, None]).sum(axis=0)
    direction = direction / numpy.linalg.norm(direction)
    return direction, colour / max(colour.max(), 1e-9), float(luminance[peak])


def band(picture, low, high):
    """The mean colour of the picture between two elevations (degrees)."""
    height, width, _ = picture.shape
    elevation = numpy.degrees(numpy.arcsin(equirect_directions(width, height)[..., 1]))
    inside = (elevation >= low) & (elevation <= high)
    return picture[inside].mean(axis=0)


def encode_png(rgb8):
    """A PNG (bytes) of an (h, w, 3) uint8 picture."""
    height, width, _ = rgb8.shape
    raw = b"".join(b"\0" + rgb8[y].tobytes() for y in range(height))

    def chunk(kind, body):
        return struct.pack(">I", len(body)) + kind + body + struct.pack(">I", zlib.crc32(kind + body) & 0xFFFFFFFF)

    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(raw, 9)) + chunk(b"IEND", b""))


def to_srgb8(linear):
    """Linear values divided by PICTURE_SCALE, clipped, as 8 bit sRGB."""
    v = numpy.clip(linear / PICTURE_SCALE, 0, 1)
    s = numpy.where(v <= 0.0031308, v * 12.92, 1.055 * v ** (1 / 2.4) - 0.055)
    return numpy.round(s * 255).astype(numpy.uint8)


def data_uri(png):
    return "data:image/png;base64," + base64.b64encode(png).decode()


def describe(faces, width=1024, height=512, picture=False):
    """Everything an environment needs from a cube: the PNG bytes of its equirectangular picture (None unless picture is asked for: the side faces of the cube the game ships for a level do not join) and a dict of what was read.
    Colours are linear; directions are the scene's and point from the scene towards the sun."""
    picked = numpy.nan_to_num(equirect(faces, width, height), nan=0.0, posinf=1e4)
    direction, colour, brightness = sun(picked)
    upper = band(picked, 5, 90)
    environment = {
        "sky": {
            "zenith": [round(float(c), 4) for c in band(picked, 75, 90)],
            "horizon": [round(float(c), 4) for c in band(picked, 2, 12)],
        },
        "source": SOURCE,
        "sun": {"direction": [round(float(c), 4) for c in direction], "color": [round(float(c), 4) for c in colour],
                "intensity": round(brightness, 3)},
        "ambient": [round(float(c), 4) for c in upper],
    }
    png = None
    if picture:
        environment["sky"]["equirect"] = {"scale": PICTURE_SCALE, "width": width, "height": height}
        png = encode_png(to_srgb8(picked))
    return png, environment
