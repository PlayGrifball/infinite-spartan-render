"""A level's global reflection cubemap, for a viewer to mirror in what no placed cubemap covers: the level's environment
"globalCubemap" (describe). Pure numpy; no game data is in this file.

The chain (exact, read from the game's code and tags): the level's Dynamic World State globals (dwsg) name one "Global
Cubemap Texture" (dws.read_dwsg's cubemap.texture), a bitmap the game's deferred reflection pass samples wherever none of
the level's placed cubemaps reaches (README, "Reflections"):

    reflection = cube(reflect(view, normal), mip) * tint * (skyVisibility^2 * skyVisibilityFactor)

`tint` is the dwsg's Cubemap Tint times its Cubemap Tint Intensity, `skyVisibility` the light probes' sky visibility at
the pixel and `skyVisibilityFactor` a render setting (RenderCubemapSkyvisFactor) whose default is 1. The reflected ray is
sampled as it is, in the level's own axes: the cube is not turned.

The bitmap (checked on the Forge canvas's, bitm 874868237: 128 pixels a face, 132052 bytes): a BC6H cube whose pixels are
the tag's last bytes, level by level from the largest, each level its six faces in Direct3D's order (+x -x +y -y +z -z
of the engine's axes: x forward, y left, z up). After the levels the tag counts (128 down to 2) come six blocks more: one level
more, 1 x 1 (a level smaller than a block is still one block; its six colours are the cube's averages). Read so, the faces join at their edges
(the mean step across an edge is that between neighbours inside a face); read from 8 x size^2 bytes before the end, as
this repo once read the level's light probe, every face is 40 pixels out of place. The smaller levels are not plain
averages: each is blurred further (the game reads a rougher surface's reflection from a smaller level).

The picture a viewer gets is the largest level alone, as an RGB PNG without alpha (a browser may change the colours of a
picture that has one): the six faces side by side in its top half, each pixel's colour scaled into 0..255 by a power of
two, and that power in its bottom half as a grey: colour = top / 255 * 2^(bottom - 128)."""
import base64

import numpy

import bc6h
import bitmap
import hdrsky

BC6H_UF16 = 47  # BitmapFormat: bc6h_uf16
FACES = ("+x", "-x", "+y", "-y", "+z", "-z")
BLOCK = 4
# What a pixel's colour is stored as: top / 255 * 2^(bottom - EXPONENT_BIAS)
EXPONENT_BIAS = 128
NOT_A_CUBE = "the bitmap is not a square BC6H cube"


def level_sizes(size, mipmaps):
    """Each level's side, from the largest: the bitmap's own and its `mipmaps` halvings (at least 1)."""
    return [max(1, size >> level) for level in range(mipmaps + 1)]


def level_bytes(side):
    """The bytes of one face of a level: BC6H's 16 bytes a 4 x 4 block, a smaller level one block still."""
    blocks = -(-side // BLOCK)
    return blocks * blocks * 16


def read_faces(raw, size, mipmaps, level=0):
    """The six faces (6, side, side, 3) of one level of a cube bitmap tag, linear. ValueError when the tag is too short
    to hold every level."""
    sizes = level_sizes(size, mipmaps)
    total = sum(len(FACES) * level_bytes(side) for side in sizes)
    if total > len(raw):
        raise ValueError("the tag does not hold every level of the cube")
    at = len(raw) - total + sum(len(FACES) * level_bytes(side) for side in sizes[:level])
    side, count = sizes[level], level_bytes(sizes[level])
    padded = -(-side // BLOCK) * BLOCK
    faces = [bc6h.decode(raw[at + k * count:at + (k + 1) * count], padded, padded)[0][:side, :side] for k in range(len(FACES))]
    return numpy.nan_to_num(numpy.stack(faces), nan=0.0, posinf=1e4)


def encode(faces):
    """The faces (6, size, size, 3), linear and not negative, as the picture's pixels (2 size, 6 size, 3) uint8: the faces
    side by side on top, each pixel's colour divided by the power of two that brings its largest channel into (0.5, 1],
    and under them that power plus EXPONENT_BIAS as a grey (0 for a black pixel)."""
    count, size, _, _ = faces.shape
    strip = numpy.concatenate(list(numpy.maximum(faces, 0.0)), axis=1)
    peak = strip.max(axis=-1)
    lit = peak > 0
    exponent = numpy.where(lit, numpy.ceil(numpy.log2(numpy.where(lit, peak, 1.0))), -EXPONENT_BIAS)
    exponent = numpy.clip(exponent, 1 - EXPONENT_BIAS, 255 - EXPONENT_BIAS)
    mantissa = numpy.where(lit[..., None], strip / numpy.exp2(exponent)[..., None], 0.0)
    out = numpy.zeros((2 * size, count * size, 3), numpy.uint8)
    out[:size] = numpy.clip(numpy.round(mantissa * 255), 0, 255)
    out[size:] = numpy.where(lit, exponent + EXPONENT_BIAS, 0)[..., None]
    return out


def decode(picture):
    """The faces (6, size, size, 3) of a picture `encode` made: what a viewer reads."""
    size = picture.shape[0] // 2
    values = picture[:size].astype(float) / 255 * numpy.exp2(picture[size:, :, :1].astype(float) - EXPONENT_BIAS)
    values = numpy.where(picture[size:, :, :1] == 0, 0.0, values)
    return numpy.stack([values[:, k * size:(k + 1) * size] for k in range(picture.shape[1] // size)])


def describe(raw, settings):
    """The environment's "globalCubemap" entry from the bitmap tag's bytes and the dwsg's cubemap settings
    (dws.read_dwsg's "cubemap"): the largest level as a picture (see the module's text), the tint the game multiplies it
    by, and what its faces are. ValueError for a tag that is not a square BC6H cube."""
    width, height, fmt, mipmaps = bitmap.describe(raw)
    if fmt != BC6H_UF16 or width != height:
        raise ValueError(NOT_A_CUBE)
    faces = read_faces(raw, width, mipmaps)
    intensity = settings.get("tintIntensity", 1.0)
    return {
        "size": width, "levels": mipmaps + 1, "faces": list(FACES), "axes": "engine: x forward, y left, z up; Direct3D face orientation",
        "encoding": "rgb / 255 * 2^(exponent - 128): faces side by side on top, the exponent as grey under them",
        "picture": hdrsky.data_uri(hdrsky.encode_png(encode(faces))),
        "tint": [round(c * intensity, 6) for c in settings.get("tint", [1.0, 1.0, 1.0])],
        "skyVisibilityFactor": 1.0,
        "mean": [round(float(c), 5) for c in faces.reshape(-1, 3).mean(axis=0)],
        "peak": [round(float(c), 3) for c in faces.reshape(-1, 3)[faces.reshape(-1, 3).sum(axis=1).argmax()]],
        "source": "the level's dwsg Global Cubemap Texture; see the render README, \"Reflections\"",
    }


def picture_bytes(entry):
    """The PNG bytes of an entry's picture (its data URI undone): for tests and tools."""
    return base64.b64decode(entry["picture"].split(",", 1)[1])
