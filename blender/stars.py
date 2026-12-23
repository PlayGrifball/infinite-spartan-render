"""The stars a Forge level's sky dome draws, for the theater to draw: the level's environment "stars" (describe). Pure.

The chain, read from the tags (TheHaloArchive/TagStructs layouts): the level (levl 426470249, fo11_blank) names one sky
object, "default_sky": scenery 1498766675 (forge_wetlands_skydome) -> model 2022934723 -> render model 2111888500. Its
three materials are the star sphere (-1094149138 island_stardome), a nebula (-321442371 nebula_1) and shooting stars
(-732691263). The star sphere and, further down, the nebula are described here; the shooting stars (six thin streaks,
0.11 steradians in all) are not.

The star sphere (exact, from its material and its shader's DXIL, shdv 1148988738, pixel shader -883505125), drawn
additively over the sky pass, which is why the stars show by day:

    C = color(uv * tiling)                      the star picture, sRGB (its bitmap's curve is 5), tiled 8 x 8
    base = colorIntensity * C.rgb * tint
    light = (skyColorPosZ + pvSkyTint) * skyIntensity + primarySunColor * pvSunIntensity + staticTint * staticTintIntensity
    em = emissive(uv * emissiveTiling).rgb * emissiveColor      the twinkle mask, linear (curve 3)
    rgb = light * base + (em + base) * emissiveIntensity ; alpha = C.a (1 everywhere) ; blend additive
    out = rgb * lerp(pvExposure, pvAltExposure, saturate(luminance(rgb)))

The material's UV offset map (bitm 10070) is one texel of BC5 signed zero, so the offset it scrolls is nothing: the
stars neither drift nor twinkle. pvSkyTint, pvSunIntensity and the exposures are per-view values the game's native
code sets, so `light` is the viewer's to give: pvSkyTint is the level's sky tint times the sky light intensity (the
map's own when it sets one), the environment's dws.sky.skyTint and mapLighting.skyLightIntensity. MEASURED against
in-game pictures of the test map: that light (about 90) draws too many stars, about an eighth of it their count, which
is what the level's fog lets through from far away (INFERRED from this: the fog covers the sky).

The dome's UVs (MEASURED on the render model's mesh, fit rms 0.00005 of the picture): two stereographic discs, one a
hemisphere, split at z = 0.0512 of the unit direction (2.9 degrees above the horizon; z up in the game's axes):

    above:  q = (x, y) / (1 + z) ; uv = center + matrix q
    below:  q = (x, y) / (1 - z) ; uv = center + matrix q

with v down the picture's rows, as the game samples it. INFERRED: the sky object stands unturned at the level's origin
(its placement in the level was not read), so the model's axes are the level's."""
import base64
import math

import bitmap

# The star sphere's bitmaps: its colour map (stardome_color) and its emissive map (stars_twinkle_mask), 1024 x 1024 BC1
BITMAPS = {"color": 1258696670, "twinkle": -1491683396}
# Each bitmap's curve (BitmapData @0xD): 5 sRGB, 3 linear
CURVES = {"color": "srgb", "twinkle": "linear"}
# The material's constants (mat -1094149138), by the shader's own parameter names
MATERIAL = {
    "tint": [1.0, 1.0, 1.0], "colorIntensity": 5.0, "tiling": [8.0, 8.0],
    "emissiveColor": [1.0, 1.0, 1.0], "emissiveIntensity": 0.86275, "emissiveTiling": [8.0, 8.0],
    "skyColorPosZ": [1.0, 1.0, 1.0], "skyIntensity": 1.0, "primarySunColor": [1.0, 1.0, 1.0],
    "staticTint": [1.0, 1.0, 1.0], "staticTintIntensity": 0.0,
}
# The dome's two discs: where the unit direction's z splits them, and each disc's centre and matrix (uv = center +
# matrix q, rows u and v; v down the picture)
DOME = {
    "split": 0.0512,
    "upper": {"center": [0.713813, 0.301376], "matrix": [[0.176438, 0.242769], [0.242769, -0.176438]]},
    "lower": {"center": [0.294825, 0.705723], "matrix": [[-0.164458, 0.226283], [-0.226285, -0.164459]]},
}


def dome_uv(direction):
    """Where the dome's mesh puts a direction (the game's axes, z up; any length but 0) in the star picture, before
    the material's tiling: (u, v), v down the rows."""
    x, y, z = (float(v) for v in direction)
    length = (x * x + y * y + z * z) ** 0.5
    if not length:
        raise ValueError("a direction has a length")
    x, y, z = x / length, y / length, z / length
    upper = z >= DOME["split"]
    disc = DOME["upper" if upper else "lower"]
    pole = 1.0 + z if upper else 1.0 - z
    qx, qy = x / pole, y / pole
    (a, b), (c, d) = disc["matrix"]
    return disc["center"][0] + a * qx + b * qy, disc["center"][1] + c * qx + d * qy


def describe(tags):
    """The environment's "stars" entry: the material's constants, the dome's UVs and the two pictures as PNG data URIs
    at their own size (a star is a texel or two across: made smaller they would be gone), from
    `tags`: {bitmap id: (tag bytes, [resource chunk bytes])}."""
    pictures = {}
    for name, tag_id in BITMAPS.items():
        tag, resources = tags[tag_id]
        pictures[name] = "data:image/png;base64," + base64.b64encode(bitmap.encode_png(bitmap.decode(tag, resources))).decode()
    return {
        **MATERIAL, "blend": "additive", "dome": DOME, "curves": CURVES, "pictures": pictures,
        "source": "mat -1094149138 on mode 2111888500 (scen 1498766675, the level's default_sky); see the render README, \"Stars\"",
    }


# The nebula (mat -321442371, shdv -184509665, pixel shader -1314808864): the same sky dome's second material, one band
# of the Milky Way's kind across the sky, added to the sky pass like the stars (exact, from its material and DXIL):
#
#     C = color(uv)                               nebula_1 (bitm -286329574, 4096 x 1024 BC7, sRGB: curve 5), untiled
#     base = colorIntensity * C.rgb * tint
#     light = (skyColorPosZ + pvSkyTint) * skyIntensity + primarySunColor * pvSunIntensity + staticTint * staticTintIntensity
#     rgb = light * base + (emissive * emissiveColor + base) * emissiveIntensity * nebulaIntensity
#     alpha = nebulaIntensity * vertex alpha * C.a ; blend: destination + rgb * alpha
#
# nebulaIntensity is the level's (dws.read_dwsg's vista.nebulaIntensity, 1 on the Forge canvas); the picture's alpha is
# 1 everywhere and its emissive colour 0. INFERRED: the vertex alpha is 1 (the dump tool does not read it; the picture
# itself goes to black toward the band's two edges). The same fog branch as the stars': it is fogged as they are.
#
# The band (MEASURED on the render model's mesh, 13 rings of 80 segments): a surface of revolution about an axis tilted
# 20 degrees from the zenith, whose centre is a little off the level's origin. u is the angle about the axis (fit rms
# 0.00001 of the picture), v goes from 1 at the lowest ring to 0 at the highest, evenly ring by ring; between two rings
# the mesh is flat, read here as an arc (under 0.2 percent of the radius apart).
NEBULA_BITMAP = -286329574
# The picture a court's file carries: the bitmap's second mip (2048 x 512), a resource chunk of its own
NEBULA_MIP = 1
NEBULA_MATERIAL = {
    "tint": [1.0, 1.0, 1.0], "colorIntensity": 1.0, "emissiveColor": [0.0, 0.0, 0.0], "emissiveIntensity": 1.0,
    "skyColorPosZ": [1.0, 1.0, 1.0], "skyIntensity": 1.0, "primarySunColor": [1.0, 1.0, 1.0],
    "staticTint": [1.0, 1.0, 1.0], "staticTintIntensity": 0.0,
}
# In the game's axes (z up), lengths in units of the band's mean radius (about 2.73 million of the mesh's units):
# the centre the rings turn about, their axis, the two directions the angle u is measured between (u = uOffset +
# atan2(e . side, e . zero) / 2 pi for a direction e from the centre), and each ring's latitude about the axis
# (degrees, from the centre) and radius, from v = 1 (the first) to v = 0 (the last)
NEBULA_BAND = {
    "center": [-0.019512, -0.027102, 0.049435],
    "axis": [0.252001, -0.232726, 0.939326],
    "zero": [-0.678454, -0.734643, 0.0],
    "side": [0.690069, -0.63729, -0.343024],
    "uOffset": 0.5753,
    "rings": [[-16.565, 1.048288], [-10.6395, 1.019197], [-2.9518, 0.997799], [4.2048, 0.989714], [10.0623, 0.986463],
              [15.8177, 0.984374], [21.4244, 0.982847], [27.0169, 0.982494], [32.7333, 0.985033], [38.5487, 0.991472],
              [44.3937, 1.003845], [50.1592, 1.023847], [55.7163, 1.052604]],
}
ITERATIONS = 4


def _dot(a, b):
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]


def _ring(latitude):
    """Where a latitude about the band's axis (degrees) lies between its rings: (the place along them, 0 at the first
    ring to len - 1 at the last, clamped; the radius there)."""
    rings = NEBULA_BAND["rings"]
    if latitude <= rings[0][0]:
        return 0.0, rings[0][1]
    for i in range(len(rings) - 1):
        (low, r0), (high, r1) = rings[i], rings[i + 1]
        if latitude <= high:
            t = (latitude - low) / (high - low)
            return i + t, r0 + (r1 - r0) * t
    return float(len(rings) - 1), rings[-1][1]


def nebula_uv(direction):
    """Where the band puts a direction seen from the level's origin (the game's axes, z up; any length but 0) in the
    nebula's picture: (u, v), v down the rows; None where the band does not reach (above its last ring or under its
    first). The band's centre is off the origin, so the point the ray meets is found in a few steps: the ring radius at
    the latitude so far, the ray's crossing of the sphere of that radius about the centre, its latitude from there."""
    length = _dot(direction, direction) ** 0.5
    if not length:
        raise ValueError("a direction has a length")
    d = [float(v) / length for v in direction]
    band = NEBULA_BAND
    center, axis = band["center"], band["axis"]
    along = _dot(d, center)
    e = d
    for _ in range(ITERATIONS):
        latitude = math.degrees(math.asin(max(-1.0, min(1.0, _dot(e, axis)))))
        _, radius = _ring(latitude)
        t = along + (along * along - _dot(center, center) + radius * radius) ** 0.5
        p = [t * d[i] - center[i] for i in range(3)]
        norm = _dot(p, p) ** 0.5
        e = [v / norm for v in p]
    latitude = math.degrees(math.asin(max(-1.0, min(1.0, _dot(e, axis)))))
    rings = band["rings"]
    if latitude < rings[0][0] or latitude > rings[-1][0]:
        return None
    place, _ = _ring(latitude)
    u = (band["uOffset"] + math.atan2(_dot(e, band["side"]), _dot(e, band["zero"])) / (2 * math.pi)) % 1.0
    return u, 1.0 - place / (len(rings) - 1)


def describe_nebula(tag, resources, intensity=1.0):
    """The environment's "nebula" entry: the material's constants, the level's nebula intensity, the band and the picture
    (its NEBULA_MIP, a PNG data URI), from the bitmap's tag bytes and its resource chunks."""
    picture = bitmap.encode_png(bitmap.decode(tag, resources, NEBULA_MIP))
    return {
        **NEBULA_MATERIAL, "nebulaIntensity": intensity, "blend": "add source times source alpha", "band": NEBULA_BAND,
        "curve": "srgb", "picture": "data:image/png;base64," + base64.b64encode(picture).decode(),
        "source": "mat -321442371 on mode 2111888500 (scen 1498766675, the level's default_sky); see the render README, \"Stars\"",
    }
