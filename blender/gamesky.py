"""The game's own sky, sun and colours for a Blender file: the picture around the scene, the lamp and the view's curves.

EXACT, read from the game's shaders and executable (Grif's gameSky.ts and gameDisplay.ts are the same port for a browser, with where
each number is in the game): the sky_atmospheric_scattering_rendering pixel shader over the two tables its precompute
shaders build (the transmittance, and the first order of in-scattering), the sun's direction and light as its code makes
them of the level's and the map's settings, and the display's shoulder and grade table. The tables are worked out here for
the lowest layers of the air alone, where a viewer on a map stands.
FITTED: the grade table as one curve a colour, which is what Blender's view can hold: 5 of 255 from it on the whole."""
import base64
import math

import numpy

RG, RT, RL = 6360.0, 6420.0, 6421.0  # km
HR_BASE, HM = 8.0, 1.2
BETA_M_SCA, BETA_M_EX = 0.004, 0.00444  # per km
BETA_R, BETA_O = numpy.array((0.0058, 0.0135, 0.0331)), numpy.array((0.0020556, 0.0049788, 0.0002136))
TRANSMITTANCE = (256, 64)
LAYERS, MU, MU_S, NU = 32, 128, 32, 8
# The camera's exposure in stops where the game's meter leaves it in most views of a map (its range's least), and its paper white
EXPOSURE_EV = -1.0
# The brightest a glow is made in a Blender file (for_the_view)
MOST_SHOWN = 6.0
# A map's sky settings: (the field, its override's bit in the first flag set)
MAP_SKY = {"rayleighScale": (23, 25), "mieScale": (24, 26), "rayleighTintStrength": (27, 28), "mieTintStrength": (30, 30)}
# The game's "forge colors" that maps use for their sun, by index
FORGE_COLOURS = {103: (0.875138, 0.827726, 0.68002)}
# The lowest the picture is worked out for (the sine of the angle over the horizon): what is under it has the horizon's light
LOWEST = 0.004


def number(value, otherwise):
    return float(value) if isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value) else otherwise


def colour(value, otherwise):
    return tuple(float(v) for v in value[:3]) if isinstance(value, (list, tuple)) and len(value) >= 3 else otherwise


def overrides(lighting, flags, bit):
    """Whether the map sets a Light & Atmosphere setting: its bit is in one of the two flag sets (fields 11 and 12). A file
    without them sets what it carries."""
    fields = (lighting or {}).get("fields")
    if not isinstance(fields, dict):
        return True
    bits = fields.get(flags, fields.get(str(flags)))
    return isinstance(bits, (list, tuple)) and bit in bits


def sun_direction(time_of_day, latitude, azimuth, season):
    """Toward the sun, in the game's axes (z up)."""
    t = math.radians((time_of_day + 180.0) % 360.0 - 180.0)
    lat, turn = math.radians(latitude), math.radians(azimuth)
    v = (-math.sin(lat) * math.cos(t), math.cos(lat) * math.cos(t), math.sin(t))
    x, y, z = v[0] * math.cos(turn) + v[2] * math.sin(turn), v[1] + season, v[2] * math.cos(turn) - v[0] * math.sin(turn)
    length = math.sqrt(x * x + y * y + z * z)
    return -z / length, -x / length, y / length


def of_the_map(lighting, name, otherwise):
    """One of the map's sky settings (MAP_SKY), where the map sets it."""
    field, bit = MAP_SKY[name]
    fields = lighting.get("fields") or {}
    if not fields or not overrides(lighting, 11, bit):
        return otherwise
    named = (lighting.get("skyRendering") or {}).get(name)
    return number(named, number(fields.get(field, fields.get(str(field))), otherwise))


def sun_settings(sun, lighting):
    """Where the sun stands and its light, the level's (`sun`) but for what the map sets."""
    turned, all_of_it = lighting.get("sunDirection") or {}, overrides(lighting, 11, 2)
    azimuth = number(turned.get("yaw") if all_of_it or overrides(lighting, 12, 8) else None, number(sun.get("azimuth"), 0.0))
    latitude = number(turned.get("pitch") if all_of_it or overrides(lighting, 12, 9) else None, number(sun.get("latitudeModifier"), 0.0))
    intensity = number(lighting.get("sunIntensity") if overrides(lighting, 11, 0) else None, number(sun.get("intensity"), 5.0))
    palette = FORGE_COLOURS.get(lighting.get("sunColorIndex")) if overrides(lighting, 11, 1) else None
    scale = intensity * 2.0 ** number(sun.get("intensityEvScalar"), 0.0)
    return {"sun": sun_direction(number(sun.get("timeOfDayAngle"), 0.0), latitude, azimuth, number(sun.get("seasonModifier"), 0.0)),
            "sunLight": tuple(c * scale for c in palette or colour(sun.get("color"), (1.0, 1.0, 1.0)))}


def settings(environment):
    """What the sky and the sun are drawn with, from a court's environment; None when it has no dws (the level's dynamic
    world state)."""
    dws = (environment or {}).get("dws")
    if not isinstance(dws, dict):
        return None
    air, lighting = dws.get("atmosphere") or {}, environment.get("mapLighting") or {}
    white, black = (1.0, 1.0, 1.0), 0.0
    return {
        **sun_settings(dws.get("sun") or {}, lighting),
        "sunColour": colour(air.get("sunLightColor"), white), "disc": number(air.get("sunDiskSize"), 1.5),
        "aerosol": number(air.get("aerosolDensity"), 10000.0), "height": number(air.get("cameraHeight"), 0.0),
        "hr": HR_BASE + number(air.get("atmosphereDensity"), 5.0),
        "betaR": BETA_R + numpy.array(colour(air.get("wavelengthVariance"), (0.0, 0.0, 0.0))),
        "betaO": BETA_O * number(air.get("ozoneContribution"), 0.6),
        "rayleigh": of_the_map(lighting, "rayleighScale", number(air.get("rayleighScale"), 22.0)),
        "mie": of_the_map(lighting, "mieScale", number(air.get("mieScale"), 150.0)),
        "rayleighTint": numpy.array(colour(air.get("rayleighMultipliedTint"), white)) * of_the_map(lighting, "rayleighTintStrength", number(air.get("rayleighMultipliedTintStrength"), 1.0)),
        "rayleighMore": numpy.array(colour(air.get("rayleighAdditiveTint"), white)) * number(air.get("rayleighAdditiveTintStrength"), black),
        "mieTint": numpy.array(colour(air.get("mieMultipliedTint"), white)) * of_the_map(lighting, "mieTintStrength", number(air.get("mieMultipliedTintStrength"), black)),
        "mieMore": numpy.array(colour(air.get("mieAdditiveTint"), white)) * number(air.get("mieAdditiveTintStrength"), black),
    }


def sky_light(environment):
    """The light the game gives a surface of the sky's by the way it faces (its deferred indirect irradiance: Grif's gameAmbient.ts):
    [(the way, in the GLB's axes, its colour)], before what a map's light probes leave of it. None without a dws."""
    dws = (environment or {}).get("dws")
    sky = (dws or {}).get("sky")
    if not isinstance(sky, dict):
        return None
    lighting = environment.get("mapLighting") or {}
    intensity = number(lighting.get("skyLightIntensity") if overrides(lighting, 11, 5) else None, number(sky.get("intensity"), 1.0))
    tint = [c * max(intensity, 0.0) for c in colour(sky.get("skyTint"), (1.0, 1.0, 1.0))]
    ways = {"colorPositiveZ": (0, 0, 1), "colorPositiveX": (1, 0, 0), "colorNegativeX": (-1, 0, 0), "colorPositiveY": (0, 1, 0), "colorNegativeY": (0, -1, 0)}
    return [(in_the_glb(way), tuple(c * t for c, t in zip(colour(sky.get(name), (0.0, 0.0, 0.0)), tint))) for name, way in ways.items()]


def reflected(environment):
    """How bright the sky is that a surface mirrors, of the one that is seen: the game mirrors the level's own sky, which its
    reflection probes were made under, and not the one the map sets (Grif's gameSky.ts, asLevelSky)."""
    levels = settings({**environment, "mapLighting": {"fields": {}}})
    maps = settings(environment)
    strength = lambda sky: sky["rayleigh"] * float(max(sky["rayleighTint"]))
    return min(1.0, strength(levels) / max(strength(maps), 1e-9))


def reach(r, mu):
    """How far a ray goes to the top of the air or the ground, whichever is first (km)."""
    out = numpy.sqrt(RL * RL + r * r * (mu * mu - 1.0)) - r * mu
    delta = RG * RG + r * r * (mu * mu - 1.0)
    down = -r * mu - numpy.sqrt(numpy.maximum(delta, 0.0))
    return numpy.where((delta >= 0.0) & (down >= 0.0), numpy.minimum(out, down), out)


def grounded(r):
    """The least cosine a ray from r may have and still miss the ground."""
    return -numpy.sqrt(numpy.maximum(1.0 - (RG / r) ** 2, 0.0))


def transmittance_table(sky):
    """How much light is left to the top of the air, by height and direction: (64, 256, 3)."""
    width, height = TRANSMITTANCE
    x, y = numpy.meshgrid(numpy.arange(width) / width, numpy.arange(height) / height)
    r, mu = RG + y * y * (RT - RG), numpy.tan(x * 1.5) * 0.0815520659 - 0.150000006
    d = reach(r, mu)
    sums, before = {}, {}
    for i in range(501):
        xi = d * i / 500.0
        up = numpy.sqrt(xi * xi + 2.0 * r * mu * xi + r * r) - RG
        for scale in (sky["hr"], HM):
            now = numpy.exp(-up / scale)
            if i:
                sums[scale] = sums.get(scale, 0.0) + (now + before[scale]) * d * 0.001
            before[scale] = now
    depth = {scale: numpy.where(mu < grounded(r), 1e9, total)[..., None] for scale, total in sums.items()}
    return numpy.exp(-(sky["betaR"] * depth[sky["hr"]] + BETA_M_EX * depth[HM] + sky["betaO"] * depth[sky["hr"]]))


def read(table, u, v):
    """The transmittance table between its texels, its edges held."""
    height, width = table.shape[:2]
    x, y = u * width - 0.5, v * height - 0.5
    x0, y0 = numpy.floor(x), numpy.floor(y)
    fx, fy = (x - x0)[..., None], (y - y0)[..., None]
    at = lambda i, top: numpy.clip(i, 0, top - 1).astype(numpy.int32)
    xa, xb, ya, yb = at(x0, width), at(x0 + 1, width), at(y0, height), at(y0 + 1, height)
    return (table[ya, xa] * (1 - fx) + table[ya, xb] * fx) * (1 - fy) + (table[yb, xa] * (1 - fx) + table[yb, xb] * fx) * fy


def through(table, r, mu):
    return read(table, numpy.arctan((mu + 0.150000006) * 12.262105) * 0.666666687, numpy.sqrt(numpy.maximum(r - RG, 0.0) / (RT - RG)))


def inscatter(sky, table, r, mu, mu_s, nu):
    """The first order of in-scattering along rays (arrays of one shape) from a height `r` (km), `mu` the cosine of each against up, `mu_s`
    the sun's, `nu` of the angle between the two: Rayleigh's red, green and blue, and the Mie's red."""
    d = reach(r, mu)
    start = through(table, numpy.broadcast_to(r, mu.shape), numpy.abs(mu))
    total, before = numpy.zeros((*mu.shape, 4)), None
    for i in range(51):
        t = i * d / 50.0
        raw = numpy.sqrt(r * r + t * t + 2.0 * r * mu * t)
        sun, here = (nu * t + mu_s * r) / raw, numpy.maximum(RG, raw)
        end = through(table, raw, numpy.abs((r * mu + t) / raw))
        # The same stretch of the ray read upward, whichever way it goes: the smaller part over the larger
        left = numpy.where(mu[..., None] > 0, start / numpy.maximum(end, 1e-300), end / numpy.maximum(start, 1e-300))
        lit = numpy.minimum(left, 1.0) * through(table, here, sun) * (sun >= grounded(here))[..., None]
        now = numpy.concatenate([lit * numpy.exp(-(here - RG) / sky["hr"])[..., None], lit[..., :1] * numpy.exp(-(here - RG) / HM)[..., None]], axis=-1)
        if i:
            total += (before + now) * (d * 0.01)[..., None]
        before = now
    return total * numpy.array((*sky["betaR"], BETA_M_SCA))


def scattering_layer(sky, table, layer):
    """One height of the first order of in-scattering: (128, 256, 4), its rows by the view's angle and its columns by the sun's
    (32) within the angle between the two (8); the last of the four is the Mie's red."""
    dr = layer / (LAYERS - 1)
    r = math.sqrt(dr * dr * (RT * RT - RG * RG) + RG * RG) + (0.00999999978 if layer == 0 else -0.001 if layer == LAYERS - 1 else 0.0)
    rho, half = math.sqrt(r * r - RG * RG), MU // 2
    y = numpy.arange(MU, dtype=float)
    down = numpy.minimum(numpy.maximum(r - RG, (1.0 - y / (half - 1.0)) * rho), rho * 0.999000013)
    longest = math.sqrt(RT * RT - RG * RG) + rho
    up = numpy.minimum(numpy.maximum(RT - r, (y - half) / (half - 1.0) * longest), longest * 0.999000013)
    mu = numpy.where(y < half, numpy.minimum((-r * r - down * down + RG * RG) / (2.0 * r * down), grounded(r) - 0.001),
                     (-r * r - up * up + RT * RT) / (2.0 * r * up))[:, None]
    x = numpy.arange(MU_S * NU)
    mu_s = (numpy.tan((x % MU_S) / (MU_S - 1.0) * 2.20000005 - 0.81400001) * 0.186929032)[None, :]
    nu = (x // MU_S / (NU - 1.0) * 2.0 - 1.0)[None, :]
    return inscatter(sky, table, r, *(numpy.broadcast_to(v, (MU, MU_S * NU)) for v in (mu, mu_s, nu)))


def scattering_table(sky, table, layers):
    return numpy.stack([scattering_layer(sky, table, layer) for layer in range(layers)])


def between(table, layers, rows, columns):
    """The in-scattering table between its texels."""
    out = 0.0
    corners = [(numpy.floor(v), v - numpy.floor(v)) for v in (layers, rows, columns)]
    for k in range(8):
        weight, at = 1.0, []
        for axis, ((base, share), size) in enumerate(zip(corners, table.shape)):
            step = k >> axis & 1
            weight = weight * (share if step else 1.0 - share)
            at.append(numpy.clip(base + step, 0, size - 1).astype(numpy.int32) if axis < 2 else ((base + step) % size).astype(numpy.int32))
        out = out + table[tuple(at)] * weight[..., None]
    return out


def radiance(sky, d, table=None, scattering=None, disc=True):
    """The sky's light in directions `d` (..., 3), unit vectors in the game's axes, before the camera's exposure."""
    table = transmittance_table(sky) if table is None else table
    s = numpy.array(sky["sun"])
    nu = d @ s
    glare = sky["aerosol"] * 9.5492787e-08 / numpy.power(numpy.maximum(1.9604001 - nu * 1.96000004, 1e-9), 1.5)
    face = numpy.where(nu < math.cos(sky["disc"] * 0.00872664619), 0.0, 20.0) if disc else 0.0
    sun = numpy.clip((face + glare)[..., None] * numpy.array(sky["sunColour"]), 0.0, 100.0)
    # The observer's radius (meters): looking down raises it
    r = 6360010.0 + sky["height"] + (numpy.clip(-d[..., 2], -0.01, 0.35) + 0.01) * 55555.5547
    rmu = r * d[..., 2]
    mu_s, mu = s[2], rmu / r
    ground2 = 40449599340544.0
    rho, inside = numpy.sqrt(r * r - ground2), rmu * rmu - r * r + ground2
    ground = (rmu < 0.0) & (inside > 0.0)
    sign, c1, c2, c3 = numpy.where(ground, 1.0, -1.0), numpy.where(ground, 0.0, 766802657280.0), numpy.where(ground, 0.0, 875672.6875), numpy.where(ground, 0.49609375, 0.50390625)
    u_r = rho * 1.1062923e-06 + 0.015625
    u_mu = c3 + (sign * rmu + numpy.sqrt(numpy.maximum(c1 + inside, 0.0))) / (c2 + rho) * 0.4921875
    u_sun = math.atan(max(mu_s, -0.197500005) * 5.34962368) * 0.440340906 + 0.374062508
    f = (nu + 1.0) * 3.5
    k = numpy.floor(f)
    layers = u_r * LAYERS - 0.5
    if scattering is None:
        scattering = scattering_table(sky, table, min(LAYERS, int(layers.max()) + 2))
    column = lambda k: (u_sun + k) * 0.125 * MU_S * NU - 0.5
    sc = between(scattering, layers, u_mu * MU - 0.5, column(k)) * (1.0 - (f - k))[..., None] \
        + between(scattering, layers, u_mu * MU - 0.5, column(k + 1.0)) * (f - k)[..., None]
    left = read(table, numpy.arctan((mu + 0.150000006) * 12.262105) * 0.666666687, numpy.clip(numpy.sqrt((r - 6360000.0) / 60000.0), 0.025, 1.0))
    p1 = (nu * nu + 1.0)[..., None]
    rayleigh = sky["rayleighTint"] * (p1 * 0.0596831031) * (sky["rayleighMore"] + sc[..., :3])
    phase = p1 * 0.0162772071 * numpy.power(numpy.maximum(0.0, 1.6400001 - nu * 1.60000002), -1.5)[..., None]
    mie = sc[..., :3] * sc[..., 3:] / numpy.maximum(sc[..., :1], 9.99999975e-05) * numpy.array((1.0, 0.429629624, 0.175226569))
    light = sky["rayleigh"] * (rayleigh + sky["mieTint"] * phase * (sky["mieMore"] + mie * sky["mie"]))
    return light * (1.0 + left * sun)


def directions(width, height):
    """Where each pixel of Blender's equirectangular picture looks, in the game's axes: rows from the bottom up."""
    u, v = numpy.meshgrid((numpy.arange(width) + 0.5) / width, (numpy.arange(height) + 0.5) / height)
    turn, up = (0.5 - u) * 2.0 * math.pi, (v - 0.5) * math.pi
    x, y, z = numpy.cos(up) * numpy.cos(turn), numpy.cos(up) * numpy.sin(turn), numpy.maximum(numpy.sin(up), LOWEST)
    # Blender's axes to the game's: the court's root is turned a quarter about the vertical
    d = numpy.stack([y, -x, z], axis=2)
    return d / numpy.linalg.norm(d, axis=2, keepdims=True)


def picture(sky, width=512, height=256):
    """The sky around the scene as Blender's world has it: (height, width, 3), linear."""
    return numpy.nan_to_num(radiance(sky, directions(width, height), disc=False)).astype(numpy.float32)


def haze_ways(environment):
    """How the haze's light goes by the direction of a view, for one that is the mean of the views all round (haze): (the way to the sun, in the
    game's axes, the mean of 1 + the squared cosine between the two, how far up and how far down the light falls off)."""
    sun, fog = numpy.array(settings(environment)["sun"]), ((environment or {}).get("mapLighting") or {}).get("atmosphericFog") or {}
    turn, flat = numpy.arange(HAZE_VIEWS) * 2.0 * math.pi / HAZE_VIEWS, math.sqrt(1.0 - HAZE_UP ** 2)
    cosines = flat * (numpy.cos(turn) * sun[0] + numpy.sin(turn) * sun[1]) + HAZE_UP * sun[2]
    ends = [max(number(fog.get(name), 1e6), 1e-6) for name in ("falloffUp", "falloffDown")]
    return tuple(sun), float((1.0 + cosines ** 2).mean()), ends


def low_sky(environment):
    """The sky's light a little over a map's cliffs, on the mean of the views all round."""
    sky, turn = settings(environment), numpy.arange(HAZE_VIEWS) * 2.0 * math.pi / HAZE_VIEWS
    flat = math.sqrt(1.0 - LOW_SKY ** 2)
    ways = numpy.stack([flat * numpy.cos(turn), flat * numpy.sin(turn), numpy.full(HAZE_VIEWS, LOW_SKY)], axis=1)
    return numpy.nan_to_num(radiance(sky, ways, disc=False)).mean(axis=0)


def in_the_glb(d):
    """A direction of the game's in the GLB's axes (y up)."""
    return -d[1], d[2], -d[0]


# The level's own fog settings, which a map does not set (its dwsg, fo11_blank -760765905: Grif's gameFog.ts LEVEL_FOG)
MIE_FADE, MIE_FOG = 20000.0, 400.0
FAKE_LEFT, FAKE_COLOUR = 0.25, numpy.array((0.35153, 0.56471, 0.84687))
UNIT = 3.048
# The views the haze is worked out for: all round, a little up
HAZE_VIEWS, HAZE_UP = 12, 0.05
# How high over the horizon a map's cliffs end (a sine)
LOW_SKY = 0.4


def haze(environment, distances):
    """The game's haze at distances from the camera (meters): its light and what it leaves of what is behind it, (n, 3) each, on
    the mean of the views all round; None for a map without. EXACT for a view: the "Screen Space Fog Pass" (compute shader
    -717736853: Grif's gameFog.ts), without its thin volumetric fog."""
    sky, fog = settings(environment), ((environment or {}).get("mapLighting") or {}).get("atmosphericFog")
    names = ("offset", "nearFalloff", "intensity", "depthScale", "skyFogIntensity", "inscattering")
    if sky is None or not isinstance(fog, dict) or any(not isinstance(fog.get(name), (int, float)) for name in names):
        return None
    offset, fade, intensity, depth, rayleigh_strength, inscattering = (float(fog[name]) for name in names)
    table, s = transmittance_table(sky), numpy.array(sky["sun"])
    turn = numpy.arange(HAZE_VIEWS) * 2.0 * math.pi / HAZE_VIEWS
    flat = math.sqrt(1.0 - HAZE_UP ** 2)
    n = numpy.stack([flat * numpy.cos(turn), flat * numpy.sin(turn), numpy.full(HAZE_VIEWS, HAZE_UP)], axis=1)[:, None]
    seen = numpy.asarray(distances, dtype=float)[None] / UNIT * 0.328083992
    shape = (HAZE_VIEWS, seen.shape[1])
    # In km: where the camera is taken to be, and the pixel, as far along as the map's depth scale says
    r = numpy.full(shape, 6366.3705)
    mu, mu_s, nu = numpy.full(shape, HAZE_UP), numpy.full(shape, s[2]), numpy.broadcast_to(n @ s, shape)
    far = numpy.broadcast_to(seen * depth / 1000.0, shape)
    r1 = numpy.clip(numpy.sqrt(far * far + 2.0 * r * mu * far + r * r), RG, RT)
    mu1, mu_s1 = numpy.clip((far + mu * r) / r1, -1.0, 1.0), (far * nu + mu_s * r) / r1
    left = numpy.minimum(through(table, r, mu) / numpy.maximum(through(table, r1, mu1), 1e-30), 1.0)
    near, beyond = inscatter(sky, table, r, mu, mu_s, nu), inscatter(sky, table, r1, mu1, mu_s1, nu)
    between_them = numpy.maximum(near[..., :3] - beyond[..., :3] * left, 0.0)
    share = numpy.clip(far * 1000.0 / max(fade * depth, 1.0), 0.0, 1.0)[..., None]
    more = numpy.clip((seen - fade) * depth, 0.0, 1.0)[..., None] / max(fade * depth, 1.0) * 0.2
    t = numpy.clip(left - share * left * offset - more, 0.0, 1.0)
    p1 = (nu * nu + 1.0)[..., None]
    rayleigh = rayleigh_strength * share * p1 * 0.0596831031 * sky["rayleighTint"] * (sky["rayleighMore"] + between_them)
    phase = p1 * 0.0162772071 * numpy.power(numpy.maximum(1.6400001 - nu * 1.60000002, 1e-9), -1.5)[..., None]
    mie_red = numpy.maximum(near[..., 3:] - beyond[..., 3:] * left[..., :1], 0.0)
    mie = mie_red * between_them / numpy.maximum(between_them[..., :1], 1e-5) * sky["mie"] * numpy.array((1.0, 0.429629624, 0.175226569))
    mie = MIE_FOG * numpy.clip(far * 1000.0 / (MIE_FADE * depth), 0.0, 1.0)[..., None] * phase * sky["mieTint"] * (sky["mieMore"] + mie)
    kept = 1.0 - inscattering
    rayleigh = rayleigh + (FAKE_COLOUR * rayleigh.mean(axis=2, keepdims=True) - rayleigh) * kept
    t = t + (FAKE_LEFT - t) * kept * (seen > 0)[..., None]
    return ((rayleigh + mie) * intensity).mean(axis=0), numpy.clip(intensity * (t - 1.0) + 1.0, 0.0, 1.0).mean(axis=0)


def to_pq(light):
    p = numpy.power(numpy.maximum(light, 0.0), 0.159301758)
    return numpy.power((p * 18.8515625 + 0.8359375) / (p * 18.6875 + 1.0), 78.84375)


def from_pq(value):
    p = numpy.power(numpy.maximum(value, 0.0), 1.0 / 78.84375)
    return numpy.power(numpy.maximum(p - 0.8359375, 0.0) / (18.8515625 - 18.6875 * p), 1.0 / 0.159301758)


def graded(display, colours, exposure=EXPOSURE_EV):
    """What colours of the scene's, (n, 3), are on the screen, linear, by the whole grade table: it takes the three channels together, and a
    strong colour keeps its hue in it where the view's curves (shown) let it go white."""
    size, (t0, t1), white = display["size"], display["shoulder"], display["paperWhite"]
    table = numpy.frombuffer(base64.b64decode(display["lut"]), "<u2").reshape(size, size, size, 3) / 65535.0
    c = numpy.asarray(colours, dtype=float) * 2.0 ** exposure
    c = numpy.where(c < t0, c, t0 + (t1 - t0) * (1.0 - numpy.exp2((c - t0) / (t1 - t0) * -1.44269502)))
    at = numpy.clip(((to_pq(c * 1e-4 * white) - 0.5) * (size - 1) / size + 0.5) * size - 0.5, 0.0, size - 1.0)
    first = numpy.minimum(at.astype(int), size - 2)
    share, out = at - first, 0.0
    for corner in range(8):
        step = numpy.array([corner & 1, corner >> 1 & 1, corner >> 2 & 1])
        i = first + step
        # (the table's rows run by blue, then green, then red)
        out = out + table[i[:, 2], i[:, 1], i[:, 0]] * numpy.where(step, share, 1.0 - share).prod(1)[:, None]
    return numpy.clip(from_pq(out) * 1e4 / white, 0.0, 1.0)


def for_the_view(display, colour):
    """The colour a glow must have for the view's curves to show it as the game's grade shows `colour`; none of it over MOST_SHOWN, from where
    on the curves tell little apart."""
    light = numpy.concatenate([[0.0], numpy.geomspace(1e-4, MOST_SHOWN, 2000)])
    curves, wanted = shown(display, light), graded(display, [colour])[0]
    return tuple(float(numpy.interp(wanted[k], curves[:, k], light)) for k in range(3))


def shown(display, light, exposure=EXPOSURE_EV):
    """What a grey of the scene's (an array) is on the screen, linear, one column a colour: the camera's exposure, the
    display's shoulder and its grade table (its diagonal)."""
    size, (t0, t1), white = display["size"], display["shoulder"], display["paperWhite"]
    table = numpy.frombuffer(base64.b64decode(display["lut"]), "<u2").reshape(size, size, size, 3) / 65535.0
    c = numpy.asarray(light, dtype=float) * 2.0 ** exposure
    c = numpy.where(c < t0, c, t0 + (t1 - t0) * (1.0 - numpy.exp2((c - t0) / (t1 - t0) * -1.44269502)))
    grey = table[range(size), range(size), range(size)]
    at = numpy.clip(((to_pq(c * 1e-4 * white) - 0.5) * (size - 1) / size + 0.5) * size - 0.5, 0.0, size - 1.0)
    return numpy.stack([numpy.clip(from_pq(numpy.interp(at, range(size), grey[:, i])) * 1e4 / white, 0.0, 1.0) for i in range(3)], axis=1)
