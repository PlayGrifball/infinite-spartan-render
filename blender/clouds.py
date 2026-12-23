"""The panning cloud shadows a level lays on its sun, for a viewer to dim the sun's light with: the level's environment
"cloudShadows" (describe). Pure; no game data is in this file.

Exact, from the game's code and its fullscreen pixel shader (cbPerViewConstants' m_cloudShadows): after the sun's
shadows are resolved into one screen mask, a pass multiplies that mask by a cloud picture laid over the world. The sun's
direct light takes it; the sky's light and the reflections do not. For a pixel at world position p (the engine's axes
and units, z up), d its horizontal distance from the camera:

    cascade: the first whose [rangeStart, rangeEnd] holds d; where the next one's holds d too, the two are blended
             over the overlap (the first by (itsEnd - d) / (itsEnd - nextStart), the next by the rest)
    uv = (p . right, p . up) / scale + (offsetX, offsetY) + time * wind      ; the picture wraps
    c = picture(uv).r                                                        ; sRGB picture, read linear
    c = c < minimumStrength ? (gradient == 0 ? 0 : c / gradient + (1 - 1 / gradient) * minimumStrength)
                            : min(c, maximumStrength)
    c = saturate((c - contrastThreshold) * contrastFactor + contrastThreshold)
    sun *= saturate((1 + scalar * (c - 1)) * opacity)

right and up are at right angles to the way to the sun, s: right = normalize(s x (0, 1, 0)), up = right x s (`basis`;
with a tilt t the way is first leaned to the zenith: normalize((1 - t) s + t (0, 0, 1))). No pixel is in two cascades at
the court's own distances. The wind is the level's cloud wind direction times its speed: (0, 0, 0) on the Forge
canvas, so its clouds stand still and a place is always under the same part of the picture. Its origin is on the
picture's corner (whole offsets), a tile 1200 units wide.

INFERRED: the order the game tries the cascades in is by their range start (its code sorts them; the comparison was not
read). A cascade without a scale or without a range (the canvas's first) covers nothing and is left out; so is one whose
picture the probe folder does not hold or whose format is not read here."""
import math

import bitmap
import hdrsky

UP = (0.0, 1.0, 0.0)
ZENITH = (0.0, 0.0, 1.0)
SETTINGS = ("minimumStrength", "gradient", "maximumStrength", "contrastFactor", "contrastThreshold", "opacity", "scalar", "tilt")


def _cross(a, b):
    return (a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0])


def _dot(a, b):
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]


def _unit(v):
    length = math.sqrt(sum(c * c for c in v))
    if not length:
        raise ValueError("a direction has a length")
    return tuple(c / length for c in v)


def basis(sun, tilt=0.0):
    """The two directions the picture is laid along, (right, up), for the way to the sun (the engine's axes, any length
    but 0) and the level's tilt. ValueError for a sun along the engine's y, where the game takes another axis (not read)."""
    way = _unit(tuple((1.0 - tilt) * s + tilt * z for s, z in zip(_unit(sun), ZENITH)))
    right = _cross(way, UP)
    if sum(c * c for c in right) < 1e-4:
        raise ValueError("the sun is along the engine's y")
    right = _unit(right)
    return right, _cross(right, way)


def uv(position, sun, cascade, tilt=0.0):
    """Where a world position (the engine's units) lies in a cascade's picture, before it wraps: (u, v), v down the rows."""
    right, up = basis(sun, tilt)
    return (_dot(position, right) / cascade["scale"] + cascade["offsetX"], _dot(position, up) / cascade["scale"] + cascade["offsetY"])


def describe(settings, tags):
    """The environment's "cloudShadows" entry from the dwsg's cloud shadow settings (dws.read_dwsg's "cloudShadows") and
    the cascades' bitmaps ({tag id: (tag bytes, [resource chunk bytes])}, those the probe folder holds): the settings,
    the cascades that cover something (sorted by their range start, each naming its picture) and the pictures as grey
    PNG data URIs (sRGB). None when no cascade is left."""
    pictures, cascades = {}, []
    for cascade in sorted(settings.get("cascades", []), key=lambda c: c["rangeStart"]):
        texture = cascade.get("texture")
        if cascade["scale"] <= 0 or cascade["rangeEnd"] <= cascade["rangeStart"] or texture not in tags:
            continue
        if str(texture) not in pictures:
            try:
                picture = bitmap.decode(*tags[texture])
            except ValueError:
                continue
            pictures[str(texture)] = hdrsky.data_uri(hdrsky.encode_png(picture[..., :3]))
        cascades.append({**{k: v for k, v in cascade.items() if k != "texture"}, "picture": str(texture)})
    if not cascades:
        return None
    return {
        **{name: settings[name] for name in SETTINGS}, "wind": settings["windDirection"], "cascades": cascades,
        "pictures": pictures, "curve": "srgb", "axes": "engine: x forward, y left, z up; units of 3.048 m",
        "source": "the level's dwsg Panning Cloud Settings and Cloud Shadows; see the render README, \"Cloud shadows\"",
    }
