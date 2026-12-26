import base64
import math

import numpy
import pytest

import blendfile
import gamesky

WHITE = [1, 1, 1]
LEVEL = {"dws": {"sun": {"color": [0.8, 0.6, 0.4], "intensity": 5, "intensityEvScalar": 0, "timeOfDayAngle": 0, "latitudeModifier": 65, "azimuth": 230, "seasonModifier": 0},
                 "atmosphere": {"sunLightColor": WHITE, "wavelengthVariance": [0, 0, 0], "sunDiskSize": 1.5, "atmosphereDensity": 5, "aerosolDensity": 10000,
                                "ozoneContribution": 0.6, "rayleighScale": 22, "mieScale": 150, "rayleighMultipliedTintStrength": 1, "rayleighMultipliedTint": WHITE,
                                "rayleighAdditiveTintStrength": 0, "mieMultipliedTintStrength": 0.06, "mieMultipliedTint": WHITE}}}
MAP = {**LEVEL, "mapLighting": {"sunIntensity": 4, "sunColorIndex": 103, "sunDirection": {"yaw": 210, "pitch": 35}, "skyRendering": {"rayleighScale": 100, "rayleighTintStrength": 4},
                                "fields": {"11": [0, 1, 25, 28], "12": [8, 9], "23": 100, "24": 15, "27": 4}}}


def test_a_maps_sun_stands_where_the_map_puts_it_and_has_its_colour():
    told = gamesky.settings(MAP)
    # Measured on the game's own pictures within a degree: Grif's gameSky.spec.ts
    assert told["sun"] == pytest.approx((0.2868, -0.4967, 0.8192), abs=1e-4)
    assert told["sunLight"] == pytest.approx([4 * c for c in gamesky.FORGE_COLOURS[103]])
    assert gamesky.in_the_glb(told["sun"]) == pytest.approx((0.4967, 0.8192, -0.2868), abs=1e-4)


def test_what_a_map_does_not_set_is_the_levels():
    told, level = gamesky.settings(MAP), gamesky.settings(LEVEL)
    assert (told["rayleigh"], told["mie"]) == (100, 150), "its Mie scale is in the file, but not set"
    assert level["sunLight"] == pytest.approx([4, 3, 2]) and level["rayleigh"] == 22
    assert gamesky.settings({}) is None and gamesky.settings(None) is None


def test_the_sky_is_blue_overhead_and_pale_at_the_horizon_and_brightest_by_the_sun():
    told = gamesky.settings(LEVEL)
    sun = numpy.array(told["sun"])
    views = numpy.array([[0, 0, 1], [math.sqrt(1 - 0.01 ** 2), 0, 0.01], sun, [-sun[0], -sun[1], sun[2]]])
    overhead, horizon, by_it, across = gamesky.radiance(told, views, disc=False)
    assert overhead[2] > 2 * overhead[0]
    assert horizon.sum() > overhead.sum() and horizon[2] / horizon[0] < overhead[2] / overhead[0]
    assert by_it.sum() > across.sum()


def test_blenders_picture_looks_where_blender_reads_it():
    looks = gamesky.directions(8, 4)
    assert looks.shape == (4, 8, 3) and numpy.linalg.norm(looks, axis=2) == pytest.approx(1)
    assert (looks[:2, :, 2] > 0).all(), "under the horizon it has the horizon's light"
    # The middle of the picture is Blender's +x, the scene's right: the game's -y
    middle = looks[2, 3:5].mean(axis=0)
    assert middle[1] < -0.8 and abs(middle[0]) < 1e-6


def plain_display(size=32):
    """The game's own display, but for a grade that changes nothing."""
    ramp = numpy.arange(size) / (size - 1)
    table = numpy.zeros((size, size, size, 3))
    table[..., 0], table[..., 1], table[..., 2] = ramp[None, None, :], ramp[None, :, None], ramp[:, None, None]
    lut = base64.b64encode((table * 65535).round().astype("<u2").tobytes()).decode()
    return {"size": size, "lut": lut, "paperWhite": 200, "shoulder": [10, 50]}


def test_a_grey_goes_through_the_exposure_and_the_grade():
    display = plain_display()
    out = gamesky.shown(display, [0.2, 1.0, 1000.0])
    assert out[:, 0] == pytest.approx(out[:, 2]) and (numpy.diff(out[:, 0]) >= 0).all() and out.max() <= 1


def test_the_skys_light_by_the_way_a_surface_faces_is_the_maps_strength_of_the_levels_colours():
    sky = {"skyTint": [0.5, 0.5, 0.5], "intensity": 1, "colorPositiveZ": [0.2, 0.3, 0.4], "colorPositiveX": [1, 0, 0]}
    level = {"dws": {**LEVEL["dws"], "sky": sky}}
    lit = {way: strength for way, strength in gamesky.sky_light({**level, "mapLighting": {"skyLightIntensity": 100, "fields": {"11": [5]}}})}
    assert lit[(0, 1, 0)] == pytest.approx((10, 15, 20)) and lit[(0, 0, -1)] == pytest.approx((50, 0, 0))
    assert dict(gamesky.sky_light(level))[(0, 1, 0)] == pytest.approx((0.1, 0.15, 0.2))
    assert gamesky.sky_light(None) is None


def test_a_surface_mirrors_the_levels_sky():
    assert gamesky.reflected(MAP) == pytest.approx(22 / 400)
    assert gamesky.reflected(LEVEL) == pytest.approx(1)



def test_the_haze_hides_more_the_farther_and_is_blue():
    fog = {"offset": 5, "nearFalloff": 300, "intensity": 1, "depthScale": 1500, "skyFogIntensity": 120, "inscattering": 0.5}
    lighting = {**MAP["mapLighting"], "atmosphericFog": fog}
    light, left = gamesky.haze({**MAP, "mapLighting": lighting}, [0, 0.01, 50, 400, 1600])
    assert light[0] == pytest.approx([0, 0, 0]) and left[0] == pytest.approx([1, 1, 1])
    # The game's own near haze: half way to a quarter, at any distance
    assert left[1] == pytest.approx([0.625] * 3, abs=1e-3)
    assert (numpy.diff(light, axis=0) > 0).all() and (numpy.diff(left, axis=0) <= 0).all()
    assert light[-1][2] > light[-1][1] > light[-1][0]


def test_a_map_without_fog_settings_has_no_haze():
    assert gamesky.haze(None, [1]) is None and gamesky.haze(MAP, [1]) is None


def test_the_far_haze_is_the_sky_over_the_cliffs():
    fog = {"offset": 5, "nearFalloff": 300, "intensity": 1, "depthScale": 1500, "skyFogIntensity": 120, "inscattering": 0.5}
    environment = {**MAP, "mapLighting": {**MAP["mapLighting"], "atmosphericFog": fog}}
    light, left = blendfile.haze_of(environment)
    sky = gamesky.low_sky(environment)
    assert light[-1] * blendfile.HAZE_REACH == pytest.approx(sky) and sky[2] > sky[0] > 0
    assert (left[-1] < 0.1 * left[0]).all()
    peaks = blendfile.HAZE_AT.index(3000.0)
    assert light[peaks] == pytest.approx(light[blendfile.HAZE_AT.index(600.0)]), "the peaks are in no more haze than the cliffs"
    assert blendfile.haze_of(MAP) is None


def test_the_whole_table_shows_a_grey_as_the_curves_do_and_a_colour_by_all_three_of_its_channels():
    display = plain_display()
    assert gamesky.graded(display, [(0.3, 0.3, 0.3)])[0] == pytest.approx(gamesky.shown(display, [0.3])[0])
    # One that takes from the red where there is much green, as the game's does
    table = numpy.frombuffer(base64.b64decode(display["lut"]), "<u2").reshape(32, 32, 32, 3).astype(float)
    table[..., 0] *= 1.0 - 0.1 * numpy.arange(32)[None, :, None] / 31
    display["lut"] = base64.b64encode(table.round().astype("<u2").tobytes()).decode()
    cyan = (0.3, 0.8, 0.8)
    made = gamesky.for_the_view(display, cyan)
    assert made[0] < 0.3 and made[1:] == pytest.approx(cyan[1:], rel=0.05)
    assert [gamesky.shown(display, [value])[0][k] for k, value in enumerate(made)] == pytest.approx(list(gamesky.graded(display, [cyan])[0]), abs=0.01)
    assert max(gamesky.for_the_view(display, (50.0, 50.0, 50.0))) <= gamesky.MOST_SHOWN


def test_the_haze_goes_by_the_direction_of_a_view():
    sun, mean, ends = gamesky.haze_ways({**MAP, "mapLighting": {**MAP["mapLighting"], "atmosphericFog": {"falloffUp": 5, "falloffDown": 4}}})
    assert sum(v * v for v in sun) == pytest.approx(1.0) and 1.0 < mean < 2.0 and ends == pytest.approx([5.0, 4.0])
