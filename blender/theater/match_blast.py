# The hammers' blasts: the air waves, the streaks and the blue light, as Grif's gameHammerBlast.ts draws them (the numbers are the game's own).
# The ring that bends the picture is in its last steps (ripple_build.py): where it is on the picture is told them here.
import json
import math

import bpy
import numpy
from bpy.app.handlers import persistent
from mathutils import Matrix, Vector

AT_ONCE = 8
KEPT = {}


def hashed(*numbers):
    h = 2166136261
    for v in numbers:
        h = ((h ^ (int(v) & 0xFFFFFFFF)) * 16777619) & 0xFFFFFFFF
    h = ((h ^ (h >> 15)) * 2246822507) & 0xFFFFFFFF
    h = ((h ^ (h >> 13)) * 3266489909) & 0xFFFFFFFF
    return (h ^ (h >> 16)) / 4294967296


def grown(f, age):
    x = min(1.0, max(0.0, age))
    s = next((s for s in f["segments"] if x <= s[0]), f["segments"][-1])
    return f["min"] + (f["max"] - f["min"]) * (((s[1] * x + s[2]) * x + s[3]) * x + s[4])


def in_blender(x, y, z):
    return Vector((x, -z, y))


def home():
    return bpy.data.collections.get("Hammer blasts")


def begin():
    KEPT.clear()
    KEPT["blast"], KEPT["floor"] = json.loads(home()["blast"]), home().get("floor", 152.4)
    KEPT["list"] = numpy.array(json.loads(home()["list"]), float)
    KEPT["waves"] = sorted((o for o in home().objects if o.get("blast") == "wave"), key=lambda o: o.name)
    KEPT["lights"] = sorted((o for o in home().objects if o.get("blast") == "light"), key=lambda o: o.name)
    KEPT["streaks"] = next(o for o in home().objects if o.get("blast") == "streaks")


def seen(o, on):
    if o.hide_render is on:
        o.hide_render = o.hide_viewport = not on


@persistent
def on_blasts(scene, *_):
    if not home():
        return
    if not KEPT:
        begin()
    blast, unit = KEPT["blast"], 3.048
    lasts = max(blast["lifespan"] + max(blast["waves"]), blast["streaks"]["lifespan"][1], blast["light"]["seconds"])
    frame = scene.frame_current + scene.frame_subframe
    since = (frame - KEPT["list"][:, 0]) / 30
    out = [(since[i], KEPT["list"][i]) for i in numpy.nonzero((since >= 0) & (since < lasts))[0]][-AT_ONCE:]
    waves, lights, corners, look = 0, 0, [], []
    streaks = blast["streaks"]
    eye = scene.camera.matrix_world.translation if scene.camera else Vector((0, 0, 160))
    for age_s, (_, x, y, z, yaw, pitch, seed) in out:
        origin = in_blender(x, y, z) + Vector((0, 0, KEPT["floor"]))
        ahead = in_blender(math.cos(yaw) * math.cos(pitch), math.sin(pitch), -math.sin(yaw) * math.cos(pitch))
        right = in_blender(math.sin(yaw), 0, math.cos(yaw))
        up = right.cross(ahead)
        for late in blast["waves"]:
            t = age_s - late
            if not 0 <= t < blast["lifespan"] or waves >= len(KEPT["waves"]):
                continue
            age, o = t / blast["lifespan"], KEPT["waves"][waves]
            waves += 1
            size = blast["size"] * grown(blast["scale"], age) * unit
            turn = Matrix((right, up, ahead)).transposed().to_4x4()
            o.matrix_world = Matrix.Translation(origin) @ turn @ Matrix.Diagonal((size * grown(blast["scaleX"], age), size, size, 1))
            # What the material reads of it: its age, how solid it is, and its seconds
            o.color = (age, grown(blast["alpha"], age), t, 1)
            seen(o, True)
        shining = age_s / blast["light"]["seconds"]
        if shining < 1:
            o = KEPT["lights"][lights]
            lights += 1
            o.location = origin
            o.data.energy = home().get("light strength", 60.0) * grown(blast["light"]["intensity"], shining)
            seen(o, True)
        for i in range(streaks["count"]):
            chance = [hashed(seed, i, k) for k in range(6)]
            age = age_s / (streaks["lifespan"][0] + (streaks["lifespan"][1] - streaks["lifespan"][0]) * chance[0])
            if age >= 1:
                continue
            speed = streaks["speed"][0] + (streaks["speed"][1] - streaks["speed"][0]) * chance[1]
            lean, round_, start, far = (
                math.sqrt(chance[3]) * math.radians(streaks["angle"]),
                chance[4] * math.tau,
                chance[5] * math.tau,
                streaks["radius"] * unit,
            )
            way = ahead * math.cos(lean) + right * (math.sin(lean) * math.cos(round_)) + up * (math.sin(lean) * math.sin(round_))
            at = (
                origin + right * (math.cos(start) * far * streaks["axis"][1]) + up * (math.sin(start) * far * streaks["axis"][2]) + way * (speed * age_s * unit)
            )
            size = streaks["size"] * grown(streaks["scale"], age) * unit
            long = way * (size * (streaks["stretch"][0] + (streaks["stretch"][1] - streaks["stretch"][0]) * speed / streaks["speed"][1]))
            wide = way.cross(eye - at)
            wide = (wide.normalized() if wide.length > 1e-6 else up) * (size * streaks["thin"])
            corners += [at - long - wide, at + long - wide, at + long + wide, at - long + wide]
            look += [(grown(streaks["palette"], age), grown(streaks["alpha"], age), 0, 1)] * 4
    for o in KEPT["waves"][waves:] + KEPT["lights"][lights:]:
        seen(o, False)
    o = KEPT["streaks"]
    seen(o, bool(corners))
    if corners:
        mesh = o.data
        places, looks = numpy.zeros((len(mesh.vertices), 3), numpy.float32), numpy.zeros((len(mesh.vertices), 4), numpy.float32)
        n = min(len(corners), len(places))
        places[:n], looks[:n] = [tuple(c) for c in corners[:n]], look[:n]
        places[n:] = places[0]
        mesh.vertices.foreach_set("co", places.ravel())
        mesh.attributes["look"].data.foreach_set("color", looks.ravel())
        mesh.update()


BEND = 0.12


@persistent
def on_ripple(scene, *_):
    """Where the last two blasts' rings are on the picture, how large, and how far they bend it."""
    look = bpy.data.node_groups.get("Look")
    if not home() or not look or "ripple 0 x" not in look.nodes or not scene.camera or scene.camera.type != "CAMERA":
        return
    if not KEPT:
        begin()
    ring, unit = KEPT["blast"].get("ripple"), 3.048
    since = (scene.frame_current + scene.frame_subframe - KEPT["list"][:, 0]) / 30
    now = [(since[i], KEPT["list"][i]) for i in numpy.nonzero((since >= 0) & (since < ring["lifespan"]))[0]][-2:]
    corners = scene.camera.data.view_frame(scene=scene)
    right, top, deep = max(v.x for v in corners), max(v.y for v in corners), -corners[0].z
    seen_from = scene.camera.matrix_world.inverted()
    for k in range(2):
        told = {"x": -9.0, "y": -9.0, "wide": 0.1, "tall": 0.1, "push": 0.0}
        if k < len(now):
            age, (_, x, y, z, *_) = now[k][0] / ring["lifespan"], now[k][1]
            at = seen_from @ (in_blender(x, y, z) + Vector((0, 0, KEPT["floor"])))
            if at.z < -0.3:
                half, away = ring["size"] * grown(ring["scale"], age) * unit * deep / -at.z, -at.z / unit
                told = {
                    "x": 0.5 + at.x * deep / -at.z / right / 2,
                    "y": 0.5 + at.y * deep / -at.z / top / 2,
                    "wide": half / right / 2,
                    "tall": half / top / 2,
                    "push": ring["strength"] * grown(ring["alpha"], age) * BEND / max(away, 0.1),
                }
        for name, value in told.items():
            out = look.nodes[f"ripple {k} {name}"].outputs[0]
            if abs(out.default_value - value) > 1e-5:
                out.default_value = value


@persistent
def on_blasts_load(*_):
    KEPT.clear()


def register():
    for handler, own in (
        (bpy.app.handlers.frame_change_pre, on_blasts),
        (bpy.app.handlers.frame_change_post, on_ripple),
        (bpy.app.handlers.load_post, on_blasts_load),
    ):
        for old in [h for h in handler if h.__name__ == own.__name__]:
            handler.remove(old)
        handler.append(own)


register()
