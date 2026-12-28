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


def wandered(push, chance, share, alive, lifespan, game):
    """What a particle's own acceleration has done to it so far: to its speed and to its place."""
    (a1, a2), (b1, b2) = (wander_sums(phase, share) for phase in push["phases"])
    once, twice = (a1 + (b1 - a1) * chance) * lifespan, (a2 + (b2 - a2) * chance) * lifespan * lifespan

    def turned(steady, wandering):
        return [sum((push["a"][j] * steady + (push["b"][j] - push["a"][j]) * wandering) * game[j][i] for j in range(3)) for i in range(3)]

    return turned(alive, once), turned(alive * alive / 2, twice)


def particle(system, emitter, seed, lifespan, alive, pull, game, shape_scale):
    """Where a live particle is in the effect's frame, and the way it goes."""
    start = [v * shape_scale for v in start_of(emitter, seed)]
    tilt, turn = math.acos(1 - hashed(seed, 9) * (1 - math.cos(math.radians(emitter["angle"])))), hashed(seed, 10) * 2 * math.pi
    way = (math.cos(tilt), math.sin(tilt) * math.cos(turn), math.sin(tilt) * math.sin(turn))
    v0, k = value(system["speed"], 0, 0, seed, 11), value(system["drag"], 0, 0, seed, 12)
    glide = (1 - math.exp(-k * alive)) / k if k > 1e-6 else alive
    fall = alive / k - (1 - math.exp(-k * alive)) / (k * k) if k > 1e-6 else alive * alive / 2
    push = system.get("acceleration")
    faster, moved = wandered(push, hashed(seed, 13), alive / lifespan, alive, lifespan, game) if push else ((0, 0, 0), (0, 0, 0))
    at = [start[i] + shape_scale * (way[i] * v0 * glide - game[2][i] * pull * fall + moved[i]) for i in range(3)]
    return at, [way[i] * v0 * math.exp(-k * alive) - game[2][i] * pull * glide + faster[i] for i in range(3)]


def particles(name, system, seconds, gravity, game, shape_scale, seed_of_all):
    """What is alive: (its place in the effect's frame, its age 0 to 1, its seconds, its seed, its emitter, the way it goes)."""
    longest, pull = max(system["lifespan"]["min"], system["lifespan"]["max"]), system["gravity"] * gravity
    for e, emitter in enumerate(system["emitters"]):
        for born, seed in births(name, system, emitter, e, seconds, longest, seed_of_all):
            lifespan, alive = value(system["lifespan"], 1, 0, seed, 1), seconds - born
            if 0 <= alive < lifespan:
                at, goes = particle(system, emitter, seed, lifespan, alive, pull, game, shape_scale)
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


def is_solid(o):
    """Whether something of the map's stops the eye: not what is ours, the sky, hidden or seen through."""
    if o.type != "MESH" or "match" in o or o.name.startswith("Sky") or o.hide_render or o.name not in bpy.context.view_layer.objects:
        return False
    return not any(m and m.surface_render_method == "BLENDED" for m in o.data.materials)


def reaches(o, origin, reach):
    """Whether the box round something comes within so far of a place."""
    box = [o.matrix_world @ Vector(c) for c in o.bound_box]
    return all(min(b[i] for b in box) <= origin[i] + reach and max(b[i] for b in box) >= origin[i] - reach for i in range(3))


def triangles_near(o, origin, reach):
    """A piece's triangles within so far of a place, in the world: their corners' places, and which three each has."""
    mesh = o.data
    mesh.calc_loop_triangles()
    co, tri = numpy.empty(len(mesh.vertices) * 3, numpy.float32), numpy.empty(len(mesh.loop_triangles) * 3, numpy.int32)
    mesh.vertices.foreach_get("co", co)
    mesh.loop_triangles.foreach_get("vertices", tri)
    m = numpy.array(o.matrix_world)
    co, tri = co.reshape(-1, 3) @ m[:3, :3].T + m[:3, 3], tri.reshape(-1, 3)
    tri = tri[(numpy.abs(co[tri].mean(axis=1) - numpy.array(origin)) < reach).all(axis=1)]
    used, tri = numpy.unique(tri, return_inverse=True)
    return co[used], tri.reshape(-1, 3)


def solid_near(o, origin, reach):
    """What stands round an effect, for looking how close it is behind a sprite."""
    key = ("solid", o["effect"])
    if key not in KEPT:
        points, corners = [], []
        for other in (other for other in bpy.data.objects if is_solid(other) and reaches(other, origin, reach)):
            co, tri = triangles_near(other, origin, reach)
            if len(tri):
                corners.append(tri + sum(map(len, points)))
                points.append(co)
        KEPT[key] = BVHTree.FromPolygons(numpy.concatenate(points).tolist(), numpy.concatenate(corners).tolist(), all_triangles=True) if points else None
    return KEPT[key]


def room(tree, eye, place, range_):
    """How far something solid lies behind a sprite there, in the ranges it fades over: below 0 in front of it. The shader cuts it to 0 to 1 at every pixel, so
    that what is between two of these corners fades where it should."""
    way = place - eye
    away = way.length
    hit = tree.ray_cast(eye, way / away, away + range_ * 4)[3]
    return 4.0 if hit is None else max(-12.0, min(4.0, (hit - away) / range_))


class Squares:
    """The corners of an effect's squares as they are filled in, and all that Blender's mesh of them has at each."""

    def __init__(self, most, origin):
        n = most * EACH
        self.most, self.count = most, 0
        self.corners, self.uvs, self.nexts = numpy.zeros((n, 3), numpy.float32), numpy.zeros((n, 2), numpy.float32), numpy.zeros((n, 2), numpy.float32)
        self.tints, self.extra = numpy.zeros((n, 4), numpy.float32), numpy.zeros((n, 3), numpy.float32)
        self.corners[:] = origin

    def put(self, mesh):
        mesh.vertices.foreach_set("co", self.corners.ravel())
        # The pictures' places go by face corner, all else by point
        loops = KEPT.setdefault(("loops", self.most), (numpy.arange(self.most)[:, None] * EACH + numpy.array(CORNERS)).ravel())
        mesh.uv_layers["now"].data.foreach_set("uv", self.uvs[loops].ravel())
        mesh.uv_layers["next"].data.foreach_set("uv", self.nexts[loops].ravel())
        mesh.attributes["tint"].data.foreach_set("color", self.tints.ravel())
        mesh.attributes["extra"].data.foreach_set("vector", self.extra.ravel())
        mesh.update()


def shades(system, colour, age, seed):
    """A particle's own color: the system's tint by chance, the place's color, and how bright it is."""
    light, tint = value(system["intensity"], 1, age, seed, 26), system.get("tint")
    if not tint:
        return [c * light for c in colour]
    shade = hashed(seed, 23)
    return [(a + (b - a) * shade) * c * light for a, b, c in zip(tint["a"], tint["b"], colour)]


def spread(system, axes, goes, toward, flat, seed, alive):
    """Which way a sprite's right and up are."""
    if system.get("billboard") == "velocity":
        ahead = (axes[0] * goes[0] + axes[1] * goes[1] + axes[2] * goes[2]).normalized()
        return -ahead, ahead.cross(toward).normalized()
    # Flat to the picture, as the game's: turned to the eye instead, a large one up close leans into the rock behind it
    right, upward = flat
    a = (value(system.get("rotation"), 0, 0, seed, 24) + value(system.get("rotationRate"), 0, 0, seed, 25) * alive) * 2 * math.pi
    return right * math.cos(a) + upward * math.sin(a), upward * math.cos(a) - right * math.sin(a)


def picture_place(picture, frame):
    """Where a frame of a picture's sheet lies on it, for each corner of a square."""
    column, row = frame % picture["columns"], frame // picture["columns"]
    return numpy.stack([(column + (GRID_X + 1) / 2) / picture["columns"], 1 - (row + (1 - GRID_Y) / 2) / picture["rows"]], axis=1)


def quads(o, facts, seconds, eye, flat):
    """The live particles of one placed effect as squares that face the eye."""
    placed = facts["placed"][o["effect"]]
    system, unit = facts["systems"][placed["effect"]], facts["unit"]
    picture = facts["pictures"][system["picture"]]
    axes, game = frame_of(placed)
    origin, sized = in_blender(placed["position"]), unit * placed["fxScale"]
    made, far = Squares(o["most"], origin), (eye - origin).length
    if far / unit > system["lodDropDistance"]:
        made.put(o.data)
        return 0
    range_, colour = system.get("depthFade", 0) * sized, placed["primary"] if system["color"] == "primary" else placed["secondary"]
    # (from far off no one sees where a sprite ends at a rock)
    tree = solid_near(o, origin, 40.0) if range_ > 0 and system.get("billboard") != "velocity" and far < SOFT_WITHIN else None
    every = particles(o["effect"], system, seconds, facts["gravity"], game, placed["fxScale"], hashed(facts["seed"], o["effect"]) * 4294967296)
    for at, age, alive, seed, e, goes in every:
        if made.count >= made.most:
            break
        where = origin + (axes[0] * at[0] + axes[1] * at[1] + axes[2] * at[2]) * unit
        size = value(system.get("size"), 1, age, seed, 20) * value(system["emitters"][e].get("scale") or system.get("scale"), 1, age, seed, 21) * sized
        alpha = value(system.get("alpha"), 1, age, seed, 22) * system.get("alpha2", 1) * fade_at(system["fades"], (where - eye).length / unit)
        if alpha <= 0 or size <= 0:
            continue
        right, upward = spread(system, axes, goes, (eye - where).normalized(), flat, seed, alive)
        phase = value(system["frameIndex"], 0, age, seed, 27) + value(system["animationRate"], 0, age, seed, 28) * alive
        p = (phase - math.floor(phase)) * system["frames"]
        f, own = math.floor(p), slice(made.count * EACH, (made.count + 1) * EACH)
        made.corners[own] = (
            numpy.array(where) + numpy.outer(GRID_X * size * system.get("scaleX", 1), right) + numpy.outer(GRID_Y * size * system.get("scaleY", 1), upward)
        )
        made.uvs[own], made.nexts[own] = picture_place(picture, f % system["frames"]), picture_place(picture, (f + 1) % system["frames"])
        made.tints[own] = (*shades(system, colour, age, seed), alpha)
        made.extra[own] = (p - f, max(value(system.get("alphaWhite"), 1, age, seed, 29), 1e-3), 1)
        if tree:
            made.extra[own, 2] = [room(tree, eye, Vector(corner), range_) for corner in made.corners[own]]
        made.count += 1
    made.put(o.data)
    return made.count


# A square's corners, round
SQUARE = ((-1, -1), (1, -1), (1, 1), (-1, 1))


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


def streak(system, emitter, e, cycle, n, late, alive, loop):
    """A streak alive: (how far up it is, across, its age 0 to 1, its seconds, its chance, its emitter); None when it is not."""
    lifespan = function(system["lifespan"], 0, hashed(cycle, e, n, 2))
    if alive < 0 or alive >= lifespan:
        return None
    v0, drag = function(system["speed"], 0, hashed(cycle, e, n, 1)) if "speed" in system else 0, system.get("drag", 0)
    fell = v0 / drag * (1 - math.exp(-drag * alive)) if drag > 0 else v0 * alive
    low, high = system["path"]
    return low + (high - low) * late / loop["main"] + fell, (0, 0), alive / lifespan, alive, hashed(cycle, e, n), e


def streaks(system, seconds, loop):
    period, (cycle_now, *_), out = loop["main"] + loop["delay"], beam_time(seconds, loop), []
    for cycle in (cycle_now - 1, cycle_now):
        start = cycle * period
        for e, emitter in enumerate(system["emitters"]):
            if "rate" not in emitter:
                continue
            born = [(-k, 0.0) for k in range(1, emitter.get("count", 0) + 1)] + list(enumerate(rate_births(emitter["rate"], loop["main"]), 1))
            out += [streak(system, emitter, e, cycle, n, late, seconds - (start + late), loop) for n, late in born]
    return [one for one in out if one]


def climbers(system, emitter, e, cycle, alive, loop):
    """The sprites that come with a cycle and climb with it."""
    (low, high), out = system["path"], []
    for n in range(emitter["count"]):
        chance = hashed(cycle, e, n)
        lifespan = function(system["lifespan"], 0, chance)
        if 0 <= alive < lifespan:
            out.append((low + (high - low) * min(1, alive / loop["main"]), (0, 0), alive / lifespan, alive, chance, e))
    return out


def left_behind(system, emitter, e, cycle, since, loop):
    """The sprites an emitter leaves along its way up."""
    (low, high), out = system["path"], []
    total = math.floor(abs(high - low) * emitter["perUnit"])
    spray = system.get("spray") or {"radius": 0, "angle": 0}
    for n in range(total):
        alive = since - n / total * loop["main"]
        if alive < 0:
            break
        lifespan = function(system["lifespan"], 0, hashed(cycle, e, n, 1))
        if alive >= lifespan:
            continue
        speed = function(system["speed"], 0, hashed(cycle, e, n, 2)) if "speed" in system else 0
        r, at = spray["radius"] * math.sqrt(hashed(cycle, e, n, 3)), hashed(cycle, e, n, 4) * 2 * math.pi
        tilt, turn, travel = math.radians(hashed(cycle, e, n, 5) * spray["angle"]), hashed(cycle, e, n, 6) * 2 * math.pi, speed * alive
        across = (r * math.cos(at) + math.sin(tilt) * math.cos(turn) * travel, r * math.sin(at) + math.sin(tilt) * math.sin(turn) * travel)
        out.append((low + (high - low) * n / total + math.cos(tilt) * travel, across, alive / lifespan, alive, hashed(cycle, e, n), e))
    return out


def sprites(system, seconds, loop):
    period, (cycle_now, *_), out, (low, high) = loop["main"] + loop["delay"], beam_time(seconds, loop), [], system["path"]
    for cycle in (cycle_now - 1, cycle_now):
        since = seconds - cycle * period
        for e, emitter in enumerate(system["emitters"]):
            if emitter.get("count"):
                out += climbers(system, emitter, e, cycle, since, loop)
            elif emitter.get("perUnit") and high != low:
                out += left_behind(system, emitter, e, cycle, since, loop)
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


class BeamSquares:
    """A beam's squares at one moment: where they are, and what Blender's mesh of them has at each corner."""

    def __init__(self, o, facts, seconds, camera):
        beam, beacon = facts["beam"], facts["beacons"][o["beacon"]]
        self.beam, self.system, self.unit, self.camera = beam, next(s for s in beam["systems"] if s["name"] == o["system"]), beam["unitMeters"], camera
        self.eye, self.view = camera.matrix_world.translation, camera.matrix_world.to_quaternion()
        self.origin, self.up = in_blender(beacon["position"]), in_blender(beacon["up"]).normalized()
        # (the site's own sides of the up, in the file's axes)
        up = Vector(beacon["up"]).normalized()
        side = up.cross(Vector((0, 1, 0)) if abs(up.y) < 0.99 else Vector((1, 0, 0))).normalized()
        self.side, self.other = in_blender(side), in_blender(up.cross(side))
        self.seconds, self.age, self.most = seconds, beam_time(seconds, beam["loop"])[3], o["most"]
        self.wide, self.high = (self.system.get("sprite") or (-1, -1, 2, 2))[2:]
        n = self.most * 4
        self.corners, self.tints, self.extra = (
            numpy.tile(numpy.float32(self.origin), (n, 1)),
            numpy.zeros((n, 4), numpy.float32),
            numpy.zeros((n, 3), numpy.float32),
        )

    def of(self, name, otherwise, a, chance):
        return function(self.system[name], a, chance, self.age) if name in self.system else otherwise

    def color(self, e):
        return self.beam["colors"].get(self.system["emitters"][e]["color"], (1, 1, 1))

    def dropped(self):
        drop = self.beam.get("lodDrop")
        return bool(drop) and (self.eye - self.origin).length > drop * self.unit

    def sparks(self):
        """The many that an emitter sheds along its way, all at once."""
        system, unit = self.system, self.unit
        live = shed(system, self.seconds, self.beam["loop"])[: self.most]
        a, chance, count = live[:, 3], live[:, 4], len(live)
        if not count:
            return

        def of(name, otherwise):
            return function_all(system[name], a, chance, self.age) if name in system else numpy.full(count, otherwise, float)

        size = of("size", 1) * of("scale", 1) * unit
        w, h = size * of("scaleX", 1) * self.wide / 2, size * of("scaleY", 1) * self.high / 2
        turns = system.get("rotation", 0)
        turns = (function_all(turns, a, chance, self.age) if isinstance(turns, dict) else numpy.full(count, turns, float)) * 2 * math.pi
        X, Y = numpy.array(self.view @ Vector((1, 0, 0))), numpy.array(self.view @ Vector((0, 1, 0)))
        c, s = numpy.cos(turns)[:, None], numpy.sin(turns)[:, None]
        right, upward = (X * c + Y * s) * w[:, None], (Y * c - X * s) * h[:, None]
        at = numpy.array(self.origin) + (numpy.outer(live[:, 0], self.up) + numpy.outer(live[:, 1], self.side) + numpy.outer(live[:, 2], self.other)) * unit
        for j, (x, y) in enumerate(SQUARE):
            self.corners[j : count * 4 : 4] = at + right * x + upward * y
        colours = numpy.array([self.color(e) for e in range(len(system["emitters"]))])[live[:, 5].astype(int)]
        shown = numpy.clip(of("alpha", 1), 0, 1) * (0.0 if self.dropped() else 1.0)
        self.tints[: count * 4] = numpy.repeat(numpy.concatenate([colours * of("intensity", 1)[:, None], shown[:, None]], axis=1), 4, axis=0)

    def spread(self, at, a, chance, column):
        """Which way a square's right and up are."""
        if column:
            right = -self.up
            upward, turns = right.cross((self.eye - at).normalized()).normalized(), 0.5
        else:
            right, upward = (self.side, self.other) if self.system["billboard"] == "marker" else (self.view @ Vector((1, 0, 0)), self.view @ Vector((0, 1, 0)))
            turns = self.system.get("rotation", 0)
            turns = function(turns, a, chance, self.age) if isinstance(turns, dict) else turns
        c, s = math.cos(turns * 2 * math.pi), math.sin(turns * 2 * math.pi)
        return right * c + upward * s, upward * c - right * s

    def square(self, i, one, column):
        """One streak or sprite."""
        rise, across, a, alive, chance, e = one
        unit, of = self.unit, self.of
        at = self.origin + (self.up * rise + self.side * across[0] + self.other * across[1]) * unit
        size = of("size", 1, a, chance) * (1 if column else of("scale", 1, a, chance))
        w, h = size * of("scaleX", 1, a, chance) * self.wide / 2 * unit, size * of("scaleY", 1, a, chance) * self.high / 2 * unit
        right, upward = self.spread(at, a, chance, column)
        own = slice(i * 4, i * 4 + 4)
        self.corners[own] = [at + right * (x * w) + upward * (y * h) for x, y in SQUARE]
        light, solid = of("intensity", 1, a, chance), of("alpha", 1, a, chance) * (of("alpha2", 1, a, chance) if column else 1)
        shown = min(1, max(0, solid)) * beam_fade(self.system, self.origin, at, self.camera, unit, self.beam.get("lodDrop"))
        self.tints[own], self.extra[own] = (*(v * light for v in self.color(e)), shown), (alive, chance, 0)

    def put(self, mesh):
        mesh.vertices.foreach_set("co", self.corners.ravel())
        mesh.attributes["tint"].data.foreach_set("color", self.tints.ravel())
        mesh.attributes["extra"].data.foreach_set("vector", self.extra.ravel())
        mesh.update()


def beam_squares(o, facts, seconds, camera):
    made = BeamSquares(o, facts, seconds, camera)
    system, column = made.system, made.system.get("billboard") == "velocity"
    if any(e.get("perUnit") for e in system["emitters"]) and system["billboard"] == "camera":
        made.sparks()
    else:
        for i, one in enumerate((streaks if column else sprites)(system, seconds, made.beam["loop"])[: made.most]):
            made.square(i, one, column)
    made.put(o.data)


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


def watched(o, facts, scene):
    """Whether an effect or a beam is near enough and in the picture."""
    if "effect" in o:
        placed = facts["placed"][o["effect"]]
        reach, place = facts["systems"][placed["effect"]]["lodDropDistance"] * facts["unit"], in_blender(placed["position"])
        return (place - scene.camera.matrix_world.translation).length <= reach and in_view(scene, place, 60.0)
    half = facts["beam"]["rise"] * facts["beam"]["unitMeters"] / 2
    return in_view(scene, in_blender(facts["beacons"][o["beacon"]]["position"]) + Vector((0, 0, half)), half + 15)


@persistent
def on_effects(scene, *_):
    if (only_watched() and scene.frame_current % 3) or "Effects" not in bpy.data.collections or not scene.camera:
        return
    home = bpy.data.collections["Effects"]
    if "facts" not in KEPT:
        KEPT["facts"] = json.loads(home["facts"])
    facts, eye = KEPT["facts"], scene.camera.matrix_world.translation
    turned = scene.camera.matrix_world.to_3x3().normalized()
    flat = (turned.col[0].copy(), turned.col[1].copy())
    seconds = (facts.get("first", 1888) + 2 * (scene.frame_current - 1)) / 60
    shown = KEPT.setdefault("shown", {})
    for o in [o for o in home.objects if "effect" in o or "beacon" in o]:
        # Out of the picture nothing of it is worked out: only its going out of it is
        on = watched(o, facts, scene)
        if shown.get(o.name) != on:
            shown[o.name] = on
            o.hide_viewport = o.hide_render = not on
        if on and "effect" in o:
            quads(o, facts, seconds, eye, flat)
        elif on:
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
