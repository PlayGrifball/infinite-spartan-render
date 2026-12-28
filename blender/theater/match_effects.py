# What plays by itself on the map, as the game's own particles: the waterfall's steam and splashes, and the birds (a port of Grif's gameEffects.ts, which has the
# numbers from the game's files). The same moment of the match always has the same particles.
import json
import math

import bpy
import numpy
from bpy.app.handlers import persistent
from mathutils import Vector
from mathutils.bvhtree import BVHTree

KEPT = {}
# A square is so many smaller ones a side, whose corners fade out by themselves where something solid stands close behind
SIDE = 12
GRID = [(x / SIDE * 2 - 1, y / SIDE * 2 - 1) for y in range(SIDE + 1) for x in range(SIDE + 1)]
EACH = len(GRID)
GRID_X, GRID_Y = numpy.array(GRID).T
SOFT_WITHIN = 70.0
CORNERS = [j * (SIDE + 1) + i for y in range(SIDE) for x in range(SIDE) for i, j in ((x, y), (x + 1, y), (x + 1, y + 1), (x, y + 1))]
BEFORE = 60.0


def hashed(*numbers):
    """A number from 0 to 1 that is the same every time for the same numbers (the site's own hash)."""
    h = 2166136261
    for v in numbers:
        h = ((h ^ (int(v) & 0xFFFFFFFF)) * 16777619) & 0xFFFFFFFF
    h = ((h ^ (h >> 15)) * 2246822507) & 0xFFFFFFFF
    h = ((h ^ (h >> 13)) * 3266489909) & 0xFFFFFFFF
    return (h ^ (h >> 16)) / 4294967296


def segment(segments, x):
    s = next((s for s in segments if x <= s[0]), segments[-1])
    return ((s[1] * x + s[2]) * x + s[3]) * x + s[4]


def function(f, age, chance, system=0.0):
    x = min(1.0, max(0.0, {"age": age, "system": system, "random": chance}[f["of"]]))
    if f.get("ranged") and f.get("fA") and f.get("fB"):
        b, a = segment(f["fB"], x), segment(f["fA"], x)
        v = b + (a - b) * (x if f.get("rangeOf") == "age" else chance)
    else:
        v = segment(f.get("segments") or [[1, 0, 0, 0, 0]], x)
    if f.get("clamp"):
        v = min(1.0, max(0.0, v))
    return f["min"] + (f["max"] - f["min"]) * v


def value(f, otherwise, age, seed, which):
    if f is None:
        return otherwise
    return f if isinstance(f, (int, float)) else function(f, age, hashed(seed, which))


def wander(x):
    p = x - math.floor(x)
    quick = math.cos(p * 2 * math.pi / 7) * math.cos(p * 8 * math.pi) + math.sin(p * math.pi / 2) * math.cos(p * 14 * math.pi)
    return 1 + 0.5 * (math.sin(p * math.pi) * math.cos(p * 2 * math.pi) + 0.5 * quick)


def wander_sums(phase, age):
    key = ("wander", phase)
    if key not in KEPT:
        once, twice, step = [0.0], [0.0], 1 / 256
        for i in range(256):
            w = wander(phase + (i + 0.5) * step)
            twice.append(twice[-1] + once[-1] * step + w * step * step / 2)
            once.append(once[-1] + w * step)
        KEPT[key] = (once, twice)
    once, twice = KEPT[key]
    at = min(1.0, max(0.0, age)) * 256
    i = min(255, int(at))
    return once[i] + (once[i + 1] - once[i]) * (at - i), twice[i] + (twice[i + 1] - twice[i]) * (at - i)


def bursts_until(name, bursts, seconds, seed):
    made = KEPT.setdefault(("bursts", name, seed), [])
    between = lambda pair, t: pair[0] + (pair[1] - pair[0]) * t
    rest = bursts["rest"]
    while not made or (made[-1][0] <= seconds and len(made) < 100000):
        n = len(made)
        start = (
            -BEFORE
            if n == 0
            else made[-1][1]
            + (0 if hashed(seed, n - 1, 3) < rest["skip"] else between(rest["wait"], hashed(seed, n - 1, 4)) + between(rest["last"], hashed(seed, n - 1, 5)))
        )
        begins = start + between(bursts["wait"], hashed(seed, n, 1))
        made.append((begins, begins + max(between(bursts["emit"], hashed(seed, n, 2)), 1e-3)))
    return made


def births(name, system, emitter, e, seconds, longest, seed):
    rate = emitter["rate"]
    if rate <= 0:
        return
    if "bursts" not in system:
        for n in range(max(0, math.ceil((seconds - longest) * rate)), math.floor(seconds * rate) + 1):
            yield n / rate, hashed(e, n) * 4294967296
        return
    for burst, (begins, ends) in enumerate(bursts_until(name, system["bursts"], seconds, seed)):
        if begins > seconds or ends + longest < seconds:
            continue
        own, n = rate + (emitter.get("leastRate", rate) - rate) * hashed(seed, burst, 6), 0
        while begins + n / own < min(ends, seconds):
            yield begins + n / own, hashed(seed, e, burst, n) * 4294967296
            n += 1


def start_of(emitter, seed):
    offset = emitter.get("offset")
    o = hashed(seed, 2) if offset else 0
    start = [offset[0][i] + (offset[1][i] - offset[0][i]) * o for i in range(3)] if offset else [0.0, 0.0, 0.0]
    if emitter["shape"] == "plane" and emitter.get("axis"):
        start[1] += (hashed(seed, 3) * 2 - 1) * emitter["axis"][1]
        start[2] += (hashed(seed, 4) * 2 - 1) * emitter["axis"][2]
        return start
    if emitter["shape"] == "cube":
        half = value(emitter.get("radius"), 0, 0, seed, 5)
        return [v + (hashed(seed, 6 + i) * 2 - 1) * half for i, v in enumerate(start)]
    r = value(emitter.get("radius"), 0, 0, seed, 5) * hashed(seed, 6) ** (1 / 3)
    theta, z = hashed(seed, 7) * 2 * math.pi, hashed(seed, 8) * 2 - 1
    across = math.sqrt(1 - z * z)
    return [start[0] + r * z, start[1] + r * across * math.cos(theta), start[2] + r * across * math.sin(theta)]


def particles(name, system, seconds, gravity, game, shape_scale, seed_of_all):
    """What is alive: (its place in the effect's frame, its age 0 to 1, its seconds, its seed, its emitter, the way it goes)."""
    longest, pull = max(system["lifespan"]["min"], system["lifespan"]["max"]), 0.5 * system["gravity"] * gravity
    for e, emitter in enumerate(system["emitters"]):
        for born, seed in births(name, system, emitter, e, seconds, longest, seed_of_all):
            lifespan, alive = value(system["lifespan"], 1, 0, seed, 1), seconds - born
            if alive < 0 or alive >= lifespan:
                continue
            start = [v * shape_scale for v in start_of(emitter, seed)]
            tilt, turn = math.acos(1 - hashed(seed, 9) * (1 - math.cos(math.radians(emitter["angle"])))), hashed(seed, 10) * 2 * math.pi
            way = (math.cos(tilt), math.sin(tilt) * math.cos(turn), math.sin(tilt) * math.sin(turn))
            v0, k = value(system["speed"], 0, 0, seed, 11), value(system["drag"], 0, 0, seed, 12)
            glide = (1 - math.exp(-k * alive)) / k if k > 1e-6 else alive
            fall = alive / k - (1 - math.exp(-k * alive)) / (k * k) if k > 1e-6 else alive * alive / 2
            faster, moved = (0, 0, 0), (0, 0, 0)
            push = system.get("acceleration")
            if push:
                mixed = hashed(seed, 13)
                (a1, a2), (b1, b2) = (wander_sums(phase, alive / lifespan) for phase in push["phases"])
                once, twice = (a1 + (b1 - a1) * mixed) * lifespan, (a2 + (b2 - a2) * mixed) * lifespan * lifespan
                turned = lambda steady, wandering: [
                    sum((push["a"][j] * steady + (push["b"][j] - push["a"][j]) * wandering) * game[j][i] for j in range(3)) for i in range(3)
                ]
                faster, moved = turned(alive, once), turned(alive * alive / 2, twice)
            at = [start[i] + way[i] * v0 * glide - game[2][i] * pull * fall + moved[i] for i in range(3)]
            goes = [way[i] * v0 * math.exp(-k * alive) - game[2][i] * pull * glide + faster[i] for i in range(3)]
            yield at, alive / lifespan, alive, seed, e, goes


def fade_at(fades, distance):
    near = (distance - fades["nearCutoff"]) / fades["nearRange"] if fades["nearRange"] > 0 else 1
    far = (fades["farCutoff"] - distance) / (fades["farCutoff"] - fades["farRange"]) if fades["farCutoff"] > fades["farRange"] else 1
    return min(1, max(0, near)) * min(1, max(0, far))


def in_blender(v):
    """From the map file's axes (y up) to Blender's."""
    return Vector((v[0], -v[2], v[1]))


def frame_of(placed):
    """The effect's own axes in Blender's, and the game's axes in the effect's."""
    up = Vector(placed["up"]).normalized()
    across = Vector(placed.get("forward") or (1, 0, 0))
    across = across - up * across.dot(up)
    if across.length_squared < 1e-8:
        across = Vector((up.y, up.z, up.x)).cross(up)
    across.normalize()
    third = -across
    across = up.cross(across)
    game = [[Vector(axis).dot(up), Vector(axis).dot(across), Vector(axis).dot(third)] for axis in ((0, 0, -1), (-1, 0, 0), (0, 1, 0))]
    return [in_blender(v) for v in (up, across, third)], game


def solid_near(o, origin, reach):
    """What stands round an effect, for looking how close it is behind a sprite."""
    key = ("solid", o["effect"])
    if key not in KEPT:
        points, corners = [], []
        for other in bpy.data.objects:
            if (
                other.type != "MESH"
                or "match" in other
                or other.name.startswith("Sky")
                or other.name not in bpy.context.view_layer.objects
                or other.hide_render
            ):
                continue
            if any(m and m.surface_render_method == "BLENDED" for m in other.data.materials):
                continue
            box = [other.matrix_world @ Vector(c) for c in other.bound_box]
            if any(min(b[i] for b in box) > origin[i] + reach or max(b[i] for b in box) < origin[i] - reach for i in range(3)):
                continue
            mesh = other.data
            mesh.calc_loop_triangles()
            co = numpy.empty(len(mesh.vertices) * 3, numpy.float32)
            mesh.vertices.foreach_get("co", co)
            tri = numpy.empty(len(mesh.loop_triangles) * 3, numpy.int32)
            mesh.loop_triangles.foreach_get("vertices", tri)
            m = numpy.array(other.matrix_world)
            co = co.reshape(-1, 3) @ m[:3, :3].T + m[:3, 3]
            tri = tri.reshape(-1, 3)
            near = (numpy.abs(co[tri].mean(axis=1) - numpy.array(origin)) < reach).all(axis=1)
            tri = tri[near]
            if len(tri):
                used, tri = numpy.unique(tri, return_inverse=True)
                corners.append(tri.reshape(-1, 3) + sum(map(len, points)))
                points.append(co[used])
        KEPT[key] = BVHTree.FromPolygons(numpy.concatenate(points).tolist(), numpy.concatenate(corners).tolist(), all_triangles=True) if points else None
    return KEPT[key]


def room(tree, eye, place, range_):
    """How far something solid lies behind a sprite there, in the ranges it fades over: below 0 in front of it. The shader cuts it to 0 to 1 at every pixel, so
    that what is between two of these corners fades where it should."""
    way = place - eye
    away = way.length
    hit = tree.ray_cast(eye, way / away, away + range_ * 4)[3]
    return 4.0 if hit is None else max(-12.0, min(4.0, (hit - away) / range_))


def quads(o, facts, seconds, eye, flat):
    """The live particles of one placed effect as squares that face the eye."""
    placed = facts["placed"][o["effect"]]
    system, unit = facts["systems"][placed["effect"]], facts["unit"]
    picture = facts["pictures"][system["picture"]]
    axes, game = frame_of(placed)
    origin, sized = in_blender(placed["position"]), unit * placed["fxScale"]
    most = o["most"]
    corners, uvs, nexts, tints, extra = (
        numpy.zeros((most * EACH, 3), numpy.float32),
        numpy.zeros((most * EACH, 2), numpy.float32),
        numpy.zeros((most * EACH, 2), numpy.float32),
        numpy.zeros((most * EACH, 4), numpy.float32),
        numpy.zeros((most * EACH, 3), numpy.float32),
    )
    corners[:] = origin
    range_ = system.get("depthFade", 0) * sized
    count = 0
    if (eye - origin).length / unit <= system["lodDropDistance"]:
        colour = placed["primary"] if system["color"] == "primary" else placed["secondary"]
        for at, age, alive, seed, e, goes in particles(
            o["effect"], system, seconds, facts["gravity"], game, placed["fxScale"], hashed(facts["seed"], o["effect"]) * 4294967296
        ):
            if count >= most:
                break
            where = origin + (axes[0] * at[0] + axes[1] * at[1] + axes[2] * at[2]) * unit
            size = value(system.get("size"), 1, age, seed, 20) * value(system["emitters"][e].get("scale") or system.get("scale"), 1, age, seed, 21) * sized
            alpha = value(system.get("alpha"), 1, age, seed, 22) * system.get("alpha2", 1) * fade_at(system["fades"], (where - eye).length / unit)
            if alpha <= 0 or size <= 0:
                continue
            tint = system.get("tint")
            shade, light = hashed(seed, 23) if tint else 0, value(system["intensity"], 1, age, seed, 26)
            rgb = [((tint["a"][i] + (tint["b"][i] - tint["a"][i]) * shade) if tint else 1) * colour[i] * light for i in range(3)]
            toward = (eye - where).normalized()
            if system.get("billboard") == "velocity":
                ahead = (axes[0] * goes[0] + axes[1] * goes[1] + axes[2] * goes[2]).normalized()
                right, upward = -ahead, ahead.cross(toward).normalized()
            else:
                # Flat to the picture, as the game's: turned to the eye instead, a large one up close leans into the rock behind it
                right, upward = flat
                a = (value(system.get("rotation"), 0, 0, seed, 24) + value(system.get("rotationRate"), 0, 0, seed, 25) * alive) * 2 * math.pi
                right, upward = right * math.cos(a) + upward * math.sin(a), upward * math.cos(a) - right * math.sin(a)
            wide, high = size * system.get("scaleX", 1), size * system.get("scaleY", 1)
            phase = value(system["frameIndex"], 0, age, seed, 27) + value(system["animationRate"], 0, age, seed, 28) * alive
            p = (phase - math.floor(phase)) * system["frames"]
            f = math.floor(p)
            # (from far off no one sees where a sprite ends at a rock)
            tree = solid_near(o, origin, 40.0) if range_ > 0 and system.get("billboard") != "velocity" and (eye - origin).length < SOFT_WITHIN else None
            own = slice(count * EACH, (count + 1) * EACH)
            corners[own] = numpy.array(where) + numpy.outer(GRID_X * wide, right) + numpy.outer(GRID_Y * high, upward)
            for frame, into in ((f, uvs), (f + 1, nexts)):
                frame %= system["frames"]
                into[own, 0] = (frame % picture["columns"] + (GRID_X + 1) / 2) / picture["columns"]
                into[own, 1] = 1 - (frame // picture["columns"] + (1 - GRID_Y) / 2) / picture["rows"]
            tints[count * EACH : (count + 1) * EACH] = (*rgb, alpha)
            extra[count * EACH : (count + 1) * EACH] = (p - f, max(value(system.get("alphaWhite"), 1, age, seed, 29), 1e-3), 1)
            if tree:
                for i in range(count * EACH, (count + 1) * EACH):
                    extra[i, 2] = room(tree, eye, Vector(corners[i]), range_)
            count += 1
    mesh = o.data
    mesh.vertices.foreach_set("co", corners.ravel())
    # The pictures' places go by face corner, all else by point
    loops = KEPT.setdefault(("loops", most), (numpy.arange(most)[:, None] * EACH + numpy.array(CORNERS)).ravel())
    mesh.uv_layers["now"].data.foreach_set("uv", uvs[loops].ravel())
    mesh.uv_layers["next"].data.foreach_set("uv", nexts[loops].ravel())
    mesh.attributes["tint"].data.foreach_set("color", tints.ravel())
    mesh.attributes["extra"].data.foreach_set("vector", extra.ravel())
    mesh.update()
    return count


# The two beams from the towers: a ball that climbs, streaks that fall behind it, its sparks, haze and glows, 4 seconds on and 4 off (a port of Grif's gameBeams.ts)
def beam_time(seconds, loop):
    period = loop["main"] + loop["delay"]
    at = seconds % period
    return math.floor(seconds / period), at, at < loop["main"], min(1.0, at / loop["main"])


def rate_births(rate, main):
    key = ("rates", json.dumps(rate), main)
    if key not in KEPT:
        out, count, step = [], 0.0, 1 / 120
        t = 0.0
        while t < main:
            count += function(rate, 0, 0, t / main) * step
            while count >= len(out) + 1:
                out.append(t)
            t += step
        KEPT[key] = out
    return KEPT[key]


def streaks(system, seconds, loop):
    period, (cycle_now, *_), out = loop["main"] + loop["delay"], beam_time(seconds, loop), []
    for cycle in (cycle_now - 1, cycle_now):
        start = cycle * period
        for e, emitter in enumerate(system["emitters"]):
            if "rate" not in emitter:
                continue
            born = [(-k, 0.0) for k in range(1, emitter.get("count", 0) + 1)] + [
                (i + 1, t) for i, t in enumerate(rate_births(emitter["rate"], loop["main"])) if start + t <= seconds
            ]
            for n, t in born:
                lifespan, alive = function(system["lifespan"], 0, hashed(cycle, e, n, 2)), seconds - (start + t)
                if alive < 0 or alive >= lifespan:
                    continue
                v0, drag = function(system["speed"], 0, hashed(cycle, e, n, 1)) if "speed" in system else 0, system.get("drag", 0)
                fell = v0 / drag * (1 - math.exp(-drag * alive)) if drag > 0 else v0 * alive
                out.append(
                    (
                        system["path"][0] + (system["path"][1] - system["path"][0]) * t / loop["main"] + fell,
                        (0, 0),
                        alive / lifespan,
                        alive,
                        hashed(cycle, e, n),
                        e,
                    )
                )
    return out


def sprites(system, seconds, loop):
    period, (cycle_now, *_), out, (low, high) = loop["main"] + loop["delay"], beam_time(seconds, loop), [], system["path"]
    for cycle in (cycle_now - 1, cycle_now):
        start = cycle * period
        for e, emitter in enumerate(system["emitters"]):
            if emitter.get("count"):
                for n in range(emitter["count"]):
                    chance, alive = hashed(cycle, e, n), seconds - start
                    lifespan = function(system["lifespan"], 0, chance)
                    if 0 <= alive < lifespan:
                        out.append((low + (high - low) * min(1, alive / loop["main"]), (0, 0), alive / lifespan, alive, chance, e))
                continue
            if not emitter.get("perUnit") or high == low:
                continue
            total = math.floor(abs(high - low) * emitter["perUnit"])
            for n in range(total):
                alive = seconds - (start + n / total * loop["main"])
                if alive < 0:
                    break
                lifespan = function(system["lifespan"], 0, hashed(cycle, e, n, 1))
                if alive >= lifespan:
                    continue
                speed, spray = (
                    function(system["speed"], 0, hashed(cycle, e, n, 2)) if "speed" in system else 0,
                    system.get("spray") or {"radius": 0, "angle": 0},
                )
                r, at = spray["radius"] * math.sqrt(hashed(cycle, e, n, 3)), hashed(cycle, e, n, 4) * 2 * math.pi
                tilt, turn, travel = math.radians(hashed(cycle, e, n, 5) * spray["angle"]), hashed(cycle, e, n, 6) * 2 * math.pi, speed * alive
                out.append(
                    (
                        low + (high - low) * n / total + math.cos(tilt) * travel,
                        (r * math.cos(at) + math.sin(tilt) * math.cos(turn) * travel, r * math.sin(at) + math.sin(tilt) * math.sin(turn) * travel),
                        alive / lifespan,
                        alive,
                        hashed(cycle, e, n),
                        e,
                    )
                )
    return out


def hashed_all(cycle, e, n, *more):
    """hashed() for many at once: `n` is an array."""
    mask = numpy.uint64(0xFFFFFFFF)
    h = numpy.full(len(n), 2166136261, numpy.uint64)
    for v in (cycle, e, n, *more):
        h = ((h ^ (numpy.asarray(v, numpy.int64).astype(numpy.uint64) & mask)) * numpy.uint64(16777619)) & mask
    h = ((h ^ (h >> numpy.uint64(15))) * numpy.uint64(2246822507)) & mask
    h = ((h ^ (h >> numpy.uint64(13))) * numpy.uint64(3266489909)) & mask
    return (h ^ (h >> numpy.uint64(16))).astype(float) / 4294967296


def segment_all(segments, x):
    s = numpy.array(segments, float)
    s = s[numpy.minimum(numpy.searchsorted(s[:, 0], x), len(s) - 1)]
    return ((s[:, 1] * x + s[:, 2]) * x + s[:, 3]) * x + s[:, 4]


def function_all(f, age, chance, system=0.0):
    x = numpy.clip({"age": age, "system": numpy.full(len(chance), system), "random": chance}[f["of"]], 0, 1)
    if f.get("ranged") and f.get("fA") and f.get("fB"):
        b, a = segment_all(f["fB"], x), segment_all(f["fA"], x)
        v = b + (a - b) * (x if f.get("rangeOf") == "age" else chance)
    else:
        v = segment_all(f.get("segments") or [[1, 0, 0, 0, 0]], x)
    if f.get("clamp"):
        v = numpy.clip(v, 0, 1)
    return f["min"] + (f["max"] - f["min"]) * v


def shed(system, seconds, loop):
    """The sparks (sprites() for an emitter that sheds them along its way), all at once: (rise, across, age, chance, emitter) as arrays."""
    period, (cycle_now, *_), out, (low, high) = loop["main"] + loop["delay"], beam_time(seconds, loop), [], system["path"]
    for cycle in (cycle_now - 1, cycle_now):
        for e, emitter in enumerate(system["emitters"]):
            total = math.floor(abs(high - low) * emitter["perUnit"])
            n = numpy.arange(total)
            alive = seconds - (cycle * period + n / total * loop["main"])
            n, alive = n[alive >= 0], alive[alive >= 0]
            if not len(n):
                continue
            of = lambda *more: hashed_all(cycle, e, n, *more)
            lifespan = function_all(system["lifespan"], numpy.zeros(len(n)), of(1))
            speed = function_all(system["speed"], numpy.zeros(len(n)), of(2)) if "speed" in system else numpy.zeros(len(n))
            spray = system.get("spray") or {"radius": 0, "angle": 0}
            r, at = spray["radius"] * numpy.sqrt(of(3)), of(4) * 2 * math.pi
            tilt, turn, travel = numpy.radians(of(5) * spray["angle"]), of(6) * 2 * math.pi, speed * alive
            made = numpy.stack(
                [
                    low + (high - low) * n / total + numpy.cos(tilt) * travel,
                    r * numpy.cos(at) + numpy.sin(tilt) * numpy.cos(turn) * travel,
                    r * numpy.sin(at) + numpy.sin(tilt) * numpy.sin(turn) * travel,
                    alive / lifespan,
                    of(),
                    numpy.full(len(n), e),
                ],
                axis=1,
            )
            out.append(made[alive < lifespan])
    return numpy.concatenate(out) if out else numpy.zeros((0, 6))


def beam_fade(system, origin, place, camera, unit, drop):
    f = system.get("fades")
    eye = camera.matrix_world.translation
    if drop and (eye - origin).length > drop * unit:
        return 0.0
    if not f:
        return 1.0
    depth = (place - eye).dot(camera.matrix_world.to_quaternion() @ Vector((0, 0, -1))) / unit
    return min(1, max(0, (depth - f["nearCutoff"]) / f["nearRange"])) * min(1, max(0, (f["farCutoff"] - depth) / f["farRange"]))


def beam_squares(o, facts, seconds, camera):
    beam = facts["beam"]
    system, beacon, unit = next(s for s in beam["systems"] if s["name"] == o["system"]), facts["beacons"][o["beacon"]], beam["unitMeters"]
    eye, origin, up = camera.matrix_world.translation, in_blender(beacon["position"]), in_blender(beacon["up"]).normalized()
    # (the site's own sides of the up, in the file's axes)
    fup = Vector(beacon["up"]).normalized()
    fside = fup.cross(Vector((0, 1, 0)) if abs(fup.y) < 0.99 else Vector((1, 0, 0))).normalized()
    side, other = in_blender(fside), in_blender(fup.cross(fside))
    most, age = o["most"], beam_time(seconds, beam["loop"])[3]
    corners, tints, extra = (
        numpy.tile(numpy.float32(origin), (most * 4, 1)),
        numpy.zeros((most * 4, 4), numpy.float32),
        numpy.zeros((most * 4, 3), numpy.float32),
    )
    column = system.get("billboard") == "velocity"
    of = lambda name, otherwise, a, c: function(system[name], a, c, age) if name in system else otherwise
    _, _, wide, high = system.get("sprite") or (-1, -1, 2, 2)
    view = camera.matrix_world.to_quaternion()
    if any(e.get("perUnit") for e in system["emitters"]) and system["billboard"] == "camera":
        live = shed(system, seconds, beam["loop"])[:most]
        a, chance, count = live[:, 3], live[:, 4], len(live)
        if count:
            all_of = lambda name, otherwise: function_all(system[name], a, chance, age) if name in system else numpy.full(count, otherwise, float)
            size = all_of("size", 1) * all_of("scale", 1) * unit
            w, h = size * all_of("scaleX", 1) * wide / 2, size * all_of("scaleY", 1) * high / 2
            turns = system.get("rotation", 0)
            turns = (function_all(turns, a, chance, age) if isinstance(turns, dict) else numpy.full(count, turns, float)) * 2 * math.pi
            X, Y = numpy.array(view @ Vector((1, 0, 0))), numpy.array(view @ Vector((0, 1, 0)))
            c, s = numpy.cos(turns)[:, None], numpy.sin(turns)[:, None]
            right, upward = (X * c + Y * s) * w[:, None], (Y * c - X * s) * h[:, None]
            at = numpy.array(origin) + (numpy.outer(live[:, 0], up) + numpy.outer(live[:, 1], side) + numpy.outer(live[:, 2], other)) * unit
            for j, (x, y) in enumerate(((-1, -1), (1, -1), (1, 1), (-1, 1))):
                corners[j : count * 4 : 4] = at + right * x + upward * y
            colours = numpy.array([beam["colors"].get(e["color"], (1, 1, 1)) for e in system["emitters"]])[live[:, 5].astype(int)]
            drop = beam.get("lodDrop")
            shown = numpy.clip(all_of("alpha", 1), 0, 1) * (0.0 if drop and (eye - origin).length > drop * unit else 1.0)
            tints[: count * 4] = numpy.repeat(numpy.concatenate([colours * all_of("intensity", 1)[:, None], shown[:, None]], axis=1), 4, axis=0)
        most = 0
    for i, (rise, across, a, alive, chance, e) in enumerate((streaks if column else sprites)(system, seconds, beam["loop"])[:most] if most else ()):
        at = origin + (up * rise + side * across[0] + other * across[1]) * unit
        size = of("size", 1, a, chance) * (1 if column else of("scale", 1, a, chance))
        w, h = size * of("scaleX", 1, a, chance) * wide / 2 * unit, size * of("scaleY", 1, a, chance) * high / 2 * unit
        if column:
            right = -up
            upward, turns = right.cross((eye - at).normalized()).normalized(), 0.5
        else:
            right, upward = (side, other) if system["billboard"] == "marker" else (view @ Vector((1, 0, 0)), view @ Vector((0, 1, 0)))
            turns = system.get("rotation", 0)
            turns = function(turns, a, chance, age) if isinstance(turns, dict) else turns
        c, s = math.cos(turns * 2 * math.pi), math.sin(turns * 2 * math.pi)
        right, upward = right * c + upward * s, upward * c - right * s
        for j, (x, y) in enumerate(((-1, -1), (1, -1), (1, 1), (-1, 1))):
            corners[i * 4 + j] = at + right * (x * w) + upward * (y * h)
        light = of("intensity", 1, a, chance)
        shown = min(1, max(0, of("alpha", 1, a, chance) * (of("alpha2", 1, a, chance) if column else 1))) * beam_fade(
            system, origin, at, camera, unit, beam.get("lodDrop")
        )
        tints[i * 4 : i * 4 + 4] = (*(v * light for v in beam["colors"].get(system["emitters"][e]["color"], (1, 1, 1))), shown)
        extra[i * 4 : i * 4 + 4] = (alive, chance, 0)
    mesh = o.data
    mesh.vertices.foreach_set("co", corners.ravel())
    mesh.attributes["tint"].data.foreach_set("color", tints.ravel())
    mesh.attributes["extra"].data.foreach_set("vector", extra.ravel())
    mesh.update()


def beam_ball(o, facts, seconds, camera):
    beam = facts["beam"]
    system, beacon, unit = next(s for s in beam["systems"] if s["name"] == o["system"]), facts["beacons"][o["beacon"]], beam["unitMeters"]
    _, at, main, age = beam_time(seconds, beam["loop"])
    lifespan = function(system["lifespan"], 0, 0)
    on = main and at < lifespan
    if o.hide_viewport == on:
        o.hide_viewport = o.hide_render = not on
    if not on:
        return
    a, origin, up = at / lifespan, in_blender(beacon["position"]), in_blender(beacon["up"]).normalized()
    o.location = origin + up * ((system["path"][0] + (system["path"][1] - system["path"][0]) * age) * unit)
    size, stretch = function(system["size"], a, 0, age) * unit, function(system["scaleX"], a, 0, age) if "scaleX" in system else 1
    o.scale = (size, size, size * stretch)
    values = o.material_slots[0].material.node_tree.nodes
    for name, v in (
        ("seconds", at),
        ("scroll", at % 1),
        ("intensity", function(system["intensity"], a, 0, age)),
        ("opacity", function(system["alpha"], a, 0, age) * beam_fade(system, origin, o.location, camera, unit, beam.get("lodDrop"))),
    ):
        values[name].outputs[0].default_value = v


def in_view(scene, place, radius):
    """Whether a ball lies in the camera's view, in part."""
    camera = scene.camera
    at = camera.matrix_world.inverted() @ place
    if -at.z < -radius:
        return False
    frame = camera.data.view_frame(scene=scene)
    right, top, deep = max(v.x for v in frame), max(v.y for v in frame), -frame[0].z
    for side, half in ((at.x, right), (at.y, top)):
        # How far outside the side of the view it lies, square to it
        if (abs(side) * deep + at.z * half) / math.hypot(deep, half) > radius:
            return False
    return True


def only_watched():
    """Whether the film is being played in Blender's window, not made into pictures: some of the work is then left out."""
    windows = bpy.context.window_manager.windows if bpy.context.window_manager else ()
    return any(w.screen.is_animation_playing for w in windows)


@persistent
def on_effects(scene, *_):
    if only_watched() and scene.frame_current % 3:
        return
    if "Effects" not in bpy.data.collections or not scene.camera:
        return
    home = bpy.data.collections["Effects"]
    if "facts" not in KEPT:
        KEPT["facts"] = json.loads(home["facts"])
    facts, eye = KEPT["facts"], scene.camera.matrix_world.translation
    turned = scene.camera.matrix_world.to_3x3().normalized()
    flat = (turned.col[0].copy(), turned.col[1].copy())
    seconds = (facts.get("first", 1888) + 2 * (scene.frame_current - 1)) / 60
    shown = KEPT.setdefault("shown", {})
    for o in home.objects:
        if "effect" in o:
            placed = facts["placed"][o["effect"]]
            reach = facts["systems"][placed["effect"]]["lodDropDistance"] * facts["unit"]
            on = (in_blender(placed["position"]) - eye).length <= reach and in_view(scene, in_blender(placed["position"]), 60.0)
        elif "beacon" in o:
            beam = facts["beam"]
            foot = in_blender(facts["beacons"][o["beacon"]]["position"])
            middle, half = foot + Vector((0, 0, beam["rise"] * beam["unitMeters"] / 2)), beam["rise"] * beam["unitMeters"] / 2 + 15
            on = in_view(scene, middle, half)
        else:
            continue
        # Out of the picture nothing of it is worked out: only its going out of it is
        if shown.get(o.name) != on:
            shown[o.name] = on
            o.hide_viewport = o.hide_render = not on
        if not on:
            continue
        if "effect" in o:
            quads(o, facts, seconds, eye, flat)
        else:
            (beam_ball if o["ball"] else beam_squares)(o, facts, seconds, scene.camera)


@persistent
def on_effects_load(*_):
    KEPT.clear()


def register():
    for handler, own in ((bpy.app.handlers.frame_change_post, on_effects), (bpy.app.handlers.load_post, on_effects_load)):
        for old in [h for h in handler if h.__name__ == own.__name__]:
            handler.remove(old)
        handler.append(own)


register()
