"""The stars a Forge level's sky dome draws, for the theater to draw: the level's environment "stars" (describe). Pure.

The chain, read from the tags (TheHaloArchive/TagStructs layouts): the level (levl 426470249, fo11_blank) names one sky
object, "default_sky": scenery 1498766675 (forge_wetlands_skydome) -> model 2022934723 -> render model 2111888500. Its
three materials are the star sphere (-1094149138 island_stardome), a nebula (-321442371 nebula_1) and shooting stars
(-732691263). Only the star sphere is described here.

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
