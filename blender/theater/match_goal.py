# The explosion the mode sets off at a goal, as Grif's gameGoalExplosion.ts, gameGoalAir.ts and gameGoalSparks.ts draw it (the numbers are the game's own): its fire and smoke, flash, sparks,
# light, lens flare and kick to the camera. What it does to the whole picture is in the picture's last steps (goal_look.py): how much is told them here.
import json
import math

import bpy
import numpy
from bpy.app.handlers import persistent
from mathutils import Matrix, Quaternion, Vector

KEPT = {}
# What the floor mirrors of the explosion (floor.py): so many seconds after the goal, how bright the fire's middle is, how far it reaches and how high over the plate it is, in meters.
# MEASURED on pictures of three goals' explosions alone, their mean
MIRRORED = (
    (0, 42, 6, 2.2), (0.033, 49, 6.4, 3.8), (0.067, 87, 6.4, 5.3), (0.1, 74, 7.5, 5.5), (0.133, 52, 8, 5.4), (0.2, 25, 8.4, 5.5), (0.267, 12, 8.8, 5.4),
    (0.333, 5.1, 9.1, 5), (0.433, 1.2, 9.6, 3.3), (0.533, 0.8, 8, 1), (0.833, 0.4, 8.4, 1.1), (1.467, 0.2, 9, 1.7),
)  # fmt: skip
WHOLE = [[1, 0, 0, 0, 0]]
UP = Vector((0, 0, 1))
SPARK = 9


def hashed(*numbers):
    h = 2166136261
    for v in numbers:
        h = ((h ^ (int(v) & 0xFFFFFFFF)) * 16777619) & 0xFFFFFFFF
    h = ((h ^ (h >> 15)) * 2246822507) & 0xFFFFFFFF
    h = ((h ^ (h >> 13)) * 3266489909) & 0xFFFFFFFF
    return (h ^ (h >> 16)) / 4294967296


def segment(segments, x):
    s = next((s for s in segments if x <= s[0]), segments[-1])
    return ((s[1] * x + s[2]) * x + s[3]) * x + s[4]


def drawn(f, age=0.0, camera=0.0, numbers=(0.0,) * 8, speed=0.0):
    """A property's value: by the particle's age, how far the camera is, how fast it goes or a number of its own."""
    number = numbers[f.get("by", 0)]
    x = min(1.0, max(0.0, {"age": age, "camera": camera, "random": number, "speed": speed}[f["of"]]))
    if f.get("ranged"):
        low, high = segment(f["fB"], x), segment(f["fA"], x)
        v = low + (high - low) * number
    else:
        v = segment(f.get("segments") or WHOLE, x)
    return f["min"] + (f["max"] - f["min"]) * v


def between(x, first, last):
    return min(1.0, max(0.0, (x - first) / (last - first)))


def smooth(x):
    t = min(1.0, max(0.0, x))
    return t * t * (3 - 2 * t)


def in_blender(v):
    """The site's axes (y up) in Blender's."""
    return Vector((v[0], -v[2], v[1]))


def home():
    return bpy.data.collections.get("Goal explosions")


def begin():
    """What is kept of the file while it plays: the numbers, the goals, the sparks' ways and the things that show them."""
    own = home()
    goal = json.loads(own["goal"])
    KEPT.update(goal=goal, floor=own["floor"], list=json.loads(own["list"]), born={})
    parts = {o["goal"]: o for o in own.objects if "goal" in o}
    KEPT["parts"] = parts
    kept = parts["sparks kept"].data
    ways = numpy.empty(len(kept.vertices) * 3, numpy.float32)
    kept.vertices.foreach_get("co", ways)
    KEPT["ways"] = ways.reshape(len(KEPT["list"]), max(1, len(goal.get("sparks", []))), goal["frames"], goal["most"], SPARK)
    along = goal["along"]
    # The map's axes in Blender's, as the site has them turned to its own
    KEPT["along"] = in_blender((along[0], along[2], -along[1]))


def seen(o, on):
    if o.hide_render is on:
        o.hide_render = o.hide_viewport = not on


class View:
    """Where it is looked at from: the camera's place, its axes, and how bright its picture is."""

    def __init__(self, scene, matrix):
        self.matrix, self.eye = matrix, matrix.translation.copy()
        self.right, self.up, self.back = (matrix.to_3x3().col[k].normalized() for k in range(3))
        corners = scene.camera.data.view_frame(scene=scene)
        deep = -corners[0].z
        # How far the picture reaches sideways and up a meter before the camera
        self.wide, self.tall = max(v.x for v in corners) / deep, max(v.y for v in corners) / deep
        self.exposed = 0.5 * 2.0 ** scene.get("brightness", 0.0)

    def taken(self, amount):
        """A glow that takes only `amount` of the camera's exposure: what of it it does not take is taken off here."""
        return (1 - amount + amount * self.exposed) / self.exposed

    def depth(self, place):
        return (self.eye - place).dot(self.back)


def panes():
    """The court's walls of light, each as its own box (from its axes to the map's and back): what glows is drawn over them in the game, while here they hide what is behind them a little at a
    time."""
    if "panes" not in KEPT:
        KEPT["panes"] = []
        for o in bpy.data.objects:
            if o.type == "MESH" and "match" not in o and any(slot.material and "hardlight" in slot.material.name for slot in o.material_slots):
                box = numpy.array([tuple(c) for c in o.bound_box])
                KEPT["panes"].append((numpy.array(o.matrix_world.inverted_safe()), box.min(axis=0), box.max(axis=0)))
    return KEPT["panes"]


def nearest_pane(eye, places):
    """How far from the eye to each of these places (n, 3) the nearest wall of light before it is, 0 to 1; 1 with none."""
    near = numpy.ones(len(places))
    for turned, low, high in panes():
        start = turned[:3, :3] @ numpy.array(eye) + turned[:3, 3]
        way = places @ turned[:3, :3].T + turned[:3, 3] - start
        way = numpy.where(numpy.abs(way) < 1e-9, 1e-9, way)
        first, last = (low - start) / way, (high - start) / way
        into, out = numpy.minimum(first, last).max(axis=1), numpy.maximum(first, last).min(axis=1)
        near = numpy.where((into <= out) & (into > 0.01) & (into < near), into, near)
    return near


GRID = numpy.array([((1 - u) * (1 - v), u * (1 - v), u * v, (1 - u) * v) for u in numpy.linspace(0, 1, 9) for v in numpy.linspace(0, 1, 9)])


def before_the_panes(eye, corners):
    """Squares (their corners, four after four) as large as they are seen, before the walls of light they reach through; and how much nearer each is."""
    if not corners:
        return corners, []
    square = numpy.array([tuple(c) for c in corners]).reshape(-1, 4, 3)
    near = nearest_pane(eye, numpy.einsum("gc,ncx->ngx", GRID, square).reshape(-1, 3)).reshape(len(square), -1).min(axis=1)
    near = numpy.where(near < 1, numpy.maximum(near * 0.995 - 0.0005, 0.05), 1.0)
    eye = numpy.array(eye)
    return (eye + (square - eye) * near[:, None, None]).reshape(-1, 3), near


def particle(goal, system, numbers, age_s, camera, turned):
    """One particle's place from the plate and its way (units, Blender's axes) and its look; None once it is gone."""
    lifespan = max(drawn(system["lifespan"], camera=camera, numbers=numbers), 0.01)
    age = age_s / lifespan
    if age >= 1:
        return None

    def of(name, at=age):
        return drawn(system[name], at, camera, numbers)

    scale, along = goal["scale"], KEPT["along"]
    side = in_blender((0, 1, 0)).cross(along)
    lean, round_ = math.radians(of("angle", 0)), turned * math.tau
    outward = side * math.sin(round_) + along.cross(side) * math.cos(round_)
    speed = of("speed", 0)
    leaves = along * (math.cos(lean) * speed) + outward * (math.sin(lean) * speed)
    drag = system["drag"]
    kept = math.exp(-drag * age_s)
    slowed = (1 - kept) / drag if drag > 0 else age_s
    pull = -of("gravity", 0) * goal["gravity"]
    pulled = (age_s - slowed) / drag if drag > 0 else age_s * age_s / 2
    start = UP * goal["marker"] + along * (system["from"] * scale) + outward * (of("radius", 0) * scale)
    size = of("size") * of("scale") * scale
    return {
        "at": start + leaves * (slowed * scale) + UP * (pull * pulled * scale),
        "going": leaves * kept + UP * (pull * slowed),
        "wide": size * of("scaleX"),
        "high": size * of("scaleY"),
        "turn": of("rotation"),
        "mirror": [-1 if on and int(numbers[k] * 256) % 2 else 1 for k, on in enumerate(system["mirrored"])],
        **{k: of(k) for k in ("frame", "palette", "intensity", "alpha", "burnt")},
    }


def faded(of, away):
    """How much of a layer is seen from this far off along the view (units over the scale)."""
    (near, over), (far, under) = of["near"], of["far"]
    return between(away, near, near + over) * between(far - away, 0, under)


def edge_on(fade, normal, away):
    if not fade:
        return 1.0
    facing = min(1.0, abs(normal.normalized().dot(away.normalized())))
    return min(1.0, max(0.0, (90 - fade[0] - math.degrees(math.acos(facing))) / fade[1]))


CORNERS = ((-1, -1), (1, -1), (1, 1), (-1, 1))


def sprite(goal, system, p, plate, view):
    """A particle as the four corners of a square, and how much of it is seen."""
    unit, scaled = goal["unit"], goal["scale"] * goal["unit"]
    middle = plate + p["at"] * unit
    away = middle - view.eye
    middle = middle - away.normalized() * (system["toCamera"] * scaled)
    shown = faded(system, abs(view.depth(middle)) / scaled)
    if system["billboard"] == "flight":
        along = p["going"].normalized() if p["going"].length > 1e-6 else UP
        across = along.cross(middle - view.eye).normalized()
        shown *= edge_on(system["edge"], along.cross(across), middle - view.eye)
    else:
        a = p["turn"] * math.tau
        along, across = view.right * math.cos(a) + view.up * math.sin(a), view.up * math.cos(a) - view.right * math.sin(a)
    wide, high = along * (p["wide"] * unit), across * (p["high"] * unit)
    return [middle + wide * x + high * (y + system["center"] * 2) for x, y in CORNERS], shown


def cells(system, frame):
    """The flipbook's two frames of a moment (column and row each) and how far it is from one to the next."""
    columns, _, frames = system["sheet"]
    at = (frame % 1.0) * frames
    first = int(at)
    places = [divmod(min(n, frames - 1), columns) for n in (first, first + 1)]
    return (places[0][1], places[0][0], places[1][1], places[1][0]), at - first


def count_of(system, born):
    count = int(drawn(system["count"], camera=born) + 1e-6)
    return count if system["most"] is None else min(count, system["most"])


def fill(o, corners, uvs, looks):
    """A layer's squares and what its material reads of each: rows of four numbers by name."""
    seen(o, len(corners) > 0)
    if not len(corners):
        return
    mesh = o.data
    n, places = min(len(corners), len(mesh.vertices)), numpy.zeros((len(mesh.vertices), 3), numpy.float32)
    # (its own middle is what Blender puts what is seen through in order by)
    origin = o.matrix_world.translation
    places[:n] = numpy.array(corners[:n]) - numpy.array(origin)
    mesh.vertices.foreach_set("co", places.ravel())
    if uvs is not None:
        rows = numpy.zeros((len(mesh.vertices), 2), numpy.float32)
        rows[:n] = uvs[:n]
        mesh.uv_layers[0].data.foreach_set("uv", rows.ravel())
    for name, values in looks.items():
        rows = numpy.zeros((len(mesh.vertices), 4), numpy.float32)
        rows[:n] = numpy.repeat(numpy.array(values, numpy.float32), 4, axis=0)[:n]
        mesh.attributes[name].data.foreach_set("color", rows.ravel())
    mesh.update()


def in_order(o, plate, view, order):
    """Puts a layer's own middle where Blender draws it after those of a lower order: nearer the camera."""
    middle = plate + UP * KEPT["goal"]["marker"] * KEPT["goal"]["unit"]
    o.matrix_world = Matrix.Translation(middle + (view.eye - middle).normalized() * (0.01 * order))


def version_of(units):
    """Which of its versions is seen from this far off (units): 0 the whole one, -1 for none."""
    starts = KEPT["goal"].get("versions")
    if not starts:
        return 0
    version = sum(units >= start for start in starts) - 1
    return version if version < len(starts) - 1 else -1


def show_layers(seed, age_s, plate, view, born, version, camera):
    goal = KEPT["goal"]
    for layer, system in enumerate(goal["systems"]):
        o, corners, uvs, looks = KEPT["parts"][system["name"]], [], [], {"look": [], "cells": [], "more": []}
        in_order(o, plate, view, 20 - system["sort"])
        own = 0 if system["synchronized"] else layer + 1
        first, last = system.get("versions") or (0, version)
        for i in range(count_of(system, born) if 0 <= first <= version <= last else 0):
            numbers = [hashed(seed, own, i, k) for k in range(9)]
            p = particle(goal, system, numbers, age_s, camera, numbers[8])
            if not p:
                continue
            made, shown = sprite(goal, system, p, plate, view)
            places, share = cells(system, p["frame"])
            corners += made
            uvs += [(0.5 + x * 0.5 * p["mirror"][0], 0.5 - y * 0.5 * p["mirror"][1]) for x, y in CORNERS]
            looks["look"].append((share, p["palette"], p["intensity"] * view.taken(system["exposureAmount"]), p["alpha"] * shown))
            looks["cells"].append(places)
            looks["more"].append((p["burnt"], 0, 0, 0))
        corners, near = before_the_panes(view.eye, corners)
        looks["more"] = [(burnt, 1 / k - 1, 0, 0) for (burnt, *_), k in zip(looks["more"], near)]
        fill(o, corners, uvs, looks)


def show_flash(age_s, plate, view, camera):
    goal, flash, o = KEPT["goal"], KEPT["goal"]["flash"], KEPT["parts"]["flash"]
    age = age_s / flash["lifespan"]
    seen(o, age < 1)
    if age >= 1:
        return
    unit, scaled = goal["unit"], goal["scale"] * goal["unit"]
    at = plate + UP * (goal["marker"] * unit)
    size = drawn(flash["size"], age, camera) * drawn(flash["scale"], age, camera) * scaled
    o.matrix_world = Matrix.Translation(at) @ Matrix.Diagonal((size, size, size, 1))
    alpha = drawn(flash["alpha"], age, camera) * faded(flash, abs(view.depth(at)) / scaled)
    o.color = (drawn(flash["palette"], age, camera), drawn(flash["intensity"], age, camera) * view.taken(flash["exposureAmount"]), alpha, 1)


def show_sparks(g, frame, plate, view):
    goal = KEPT["goal"]
    unit = goal["unit"]
    marker = plate + UP * (goal["marker"] * unit)
    away = (view.eye - marker).length / unit / goal["effectScale"]
    for s, sparks in enumerate(goal.get("sparks", [])):
        o, corners, looks = KEPT["parts"][f"shower {sparks['name']}"], [], {"look": []}
        in_order(o, plate, view, 20)
        near, far = sparks["cameraRange"] or (0, 1)
        camera, bright = between(away, near, far), sparks["intensity"] * view.taken(sparks["exposureAmount"])
        rows = KEPT["ways"][g, s, frame]
        for x, y, z, a, b, c, size, age, speed in rows[rows[:, 6] > 0].tolist():
            middle, going = marker + in_blender((x, y, z)), in_blender((a, b, c))
            to, way = (middle - view.eye), going.normalized() if going.length > 1e-9 else UP
            far_off = to.length / unit / goal["scale"]
            shown = smooth((sparks["far"][0] - far_off) / sparks["far"][1]) * (smooth((far_off - sparks["near"][0]) / sparks["near"][1]) if sparks["near"] else 1)
            to.normalize()
            aside = way.cross(to)
            size *= drawn(sparks["overall"], age, camera, speed=speed) * 0.5
            wide = way.lerp(aside, to.z) * (size * drawn(sparks["scaleX"], age, camera, speed=speed))
            high = aside.lerp(way, to.z) * (size * drawn(sparks["scaleY"], age, camera, speed=speed))
            corners += [middle + wide * u + high * v for u, v in CORNERS]
            looks["look"].append((0, 0, bright, shown))
        fill(o, before_the_panes(view.eye, corners)[0], None, looks)


def show_light(age_s, marker, view):
    goal, light, o = KEPT["goal"], KEPT["goal"].get("light"), KEPT["parts"].get("light")
    if not o:
        return
    unit, scale, age = goal["unit"], goal["scale"], age_s / light["seconds"]
    reach = drawn(light["range"], age) * scale if age < 1 else 0
    seen(o, reach > 0.01)
    if reach <= 0.01:
        return
    at = marker + KEPT["along"] * (light["from"] * unit)
    shown = 1 - between((view.eye - at).length / unit / scale, *light["fade"])
    # The game's light in Blender's watts: what a white thing sends back of it is the light over the distance squared, of Blender's the watts over (2 pi x the distance) squared
    strength = max(goal["colors"]["primary"]) * drawn(light["intensity"], age) * scale * scale * light["share"] * shown * unit * unit
    o.location, o.data.energy, o.data.cutoff_distance = at, strength * 4 * math.pi * math.pi, reach * unit


def in_the_open(scene, depsgraph, at, view, wide):
    """How much of a place, of nine looks at it and round it, nothing stands before."""
    free = 0
    for i in range(9):
        there = at + view.right * ((i // 3 - 1) * wide) + view.up * ((i % 3 - 1) * wide)
        way = there - view.eye
        hit, where, _, _, o, _ = scene.ray_cast(depsgraph, view.eye + way.normalized() * 0.3, way.normalized(), distance=max(way.length - 0.35, 0.01))
        free += not hit or bool(o and str(o.get("match", "")).startswith("effect:"))
    return free / 9


def show_flare(scene, depsgraph, age_s, marker, view):
    goal, flare = KEPT["goal"], KEPT["goal"].get("flare")
    if not flare:
        return
    unit, scaled = goal["unit"], goal["scale"] * goal["unit"]
    at = marker + KEPT["along"] * (flare["from"] * unit)
    bright, deep = drawn(flare["brightness"], age_s / flare["seconds"]) if age_s < flare["seconds"] else 0, view.depth(at)
    bright *= between(flare["far"][1] - deep / scaled, 0, flare["far"][1] - flare["far"][0]) if deep > 0.1 else 0
    bright *= in_the_open(scene, depsgraph, at, view, 0.25 * scaled) if bright > 0 else 0
    x, y = (at - view.eye).dot(view.right), (at - view.eye).dot(view.up)
    turn = math.atan2(y, x)
    along, across = view.right * math.cos(turn) + view.up * math.sin(turn), view.up * math.cos(turn) - view.right * math.sin(turn)
    # Drawn over everything: right before the lens, as large there as it is seen
    close = 0.35 / deep if deep > 0.1 else 0
    for k, ring in enumerate(flare["rings"]):
        o = KEPT["parts"][f"ring {k}"]
        off = math.hypot(x / view.wide, y / view.tall) / max(deep, 1e-6) / math.sqrt(2)
        own = bright * ring["intensity"] * ((1 - min(off, 1)) if ring["nearMiddle"] else 1)
        seen(o, own > 1e-4)
        if own <= 1e-4:
            continue
        middle = view.eye + (view.right * x + view.up * y) * ((1 - 2 * ring["axis"]) * close) - view.back * (deep * close + 0.001 * k)
        size = ring["radius"] * scaled * close
        o.matrix_world = Matrix.Translation(middle) @ Matrix((along, across, view.back)).transposed().to_4x4() @ Matrix.Diagonal((size, size, 1, 1))
        o.color = (own, 0, 0, 1)


def felt(of, age_s, at, view):
    """How strongly a camera feels it, 0 to 1: by how far off it is, how long after, and how far off its aim."""
    goal = KEPT["goal"]
    to = at - view.eye
    far = to.length / goal["unit"] / goal["scale"] / of["distance"]
    if age_s >= of["seconds"] or far > 1:
        return 0.0
    angle = to.angle(-view.back, 0.0) / math.pi
    return drawn(of["byDistance"], far) * drawn(of["byTime"], age_s / of["seconds"]) * drawn(of["byAngle"], angle)


def kick(camera, frame, share):
    """Moves and turns the camera for this frame, any way."""
    goal, amount = KEPT["goal"], share * KEPT["goal"]["shake"]["amount"]

    def any_way(k):
        z, round_ = 2 * hashed(frame, k) - 1, math.tau * hashed(frame, k + 1)
        return Vector((math.sqrt(1 - z * z) * math.cos(round_), math.sqrt(1 - z * z) * math.sin(round_), z))

    camera.delta_location = any_way(0) * (amount * goal["unit"])
    turn = Quaternion(any_way(2), amount)
    camera.delta_rotation_quaternion, camera.delta_rotation_euler = turn, turn.to_euler(camera.rotation_mode if camera.rotation_mode in ("XYZ", "XZY", "YXZ", "YZX", "ZXY", "ZYX") else "XYZ")


def told(nodes, values):
    for name, value in values.items():
        node = nodes.get(f"goal {name}")
        if node and abs(node.outputs[0].default_value - value) > 1e-5:
            node.outputs[0].default_value = value


def switched(nodes, name, on):
    node = nodes.get(f"goal {name} on")
    if node and node.inputs["Switch"].default_value is not on:
        node.inputs["Switch"].default_value = on


def show_wave(nodes, age_s, marker, view, camera):
    """Tells the picture's last steps where the dome that bends it is, how large, and how far it bends."""
    goal, wave = KEPT["goal"], KEPT["goal"].get("wave")
    age = age_s / wave["lifespan"] if wave else 1
    switched(nodes, "wave", age < 1)
    if age >= 1:
        return
    unit, scaled = goal["unit"], goal["scale"] * goal["unit"]
    radius = wave["radius"] * drawn(wave["size"], age, camera) * drawn(wave["scale"], age, camera) * scaled
    away, turned = marker - view.eye, (view.right, view.up, view.back)
    places = {f"at {k}": away.dot(axis) for k, axis in zip("xyz", turned)}
    # The camera's axes in the map's: how a way as seen is turned to the dome's own
    turns = {f"{k}{j}": axis[j] for k, axis in zip("xyz", turned) for j in range(3)}
    bend = wave["strength"] * drawn(wave["alpha"], age, camera) * faded(wave, abs(view.depth(marker)) / scaled) / 64 * 0.5
    told(nodes, {**places, **turns, "radius": radius, "wide": view.wide, "tall": view.tall, "bend": bend * unit, "soft": wave["depthFade"] * scaled, "high": view.eye.z - KEPT["floor"]})


def show_blur(nodes, share, at, view, width, height):
    """Tells the picture's last steps how far the picture is blurred, and toward where."""
    screen = KEPT["goal"].get("screen")
    amount = share * screen["blur"] if screen else 0
    switched(nodes, "blur", amount > 1e-4)
    if amount <= 1e-4:
        return
    to = (at - view.eye).normalized()
    side = -1 if to.dot(-view.back) < 0 else 1
    to *= side
    deep = max(to.dot(-view.back), 1e-5)
    x, y = (0.5 + 0.5 * to.dot(view.right) / deep / view.wide) * width, (0.5 + 0.5 * to.dot(view.up) / deep / view.tall) * height
    far = max(1.0, math.hypot(x, y) / 10000)
    told(nodes, {"middle x": x / far, "middle y": y / far, "blur": amount * side})


def show_wash(nodes, share):
    """Turns the finished picture toward the explosion's color, in the numbers of the game's own display (PQ): as the view's curves will show it."""
    screen, node = KEPT["goal"].get("screen"), nodes.get("goal wash")
    amount = share * screen["replace"] if screen else 0
    switched(nodes, "wash", bool(node) and amount > 1e-3)
    if not node or amount <= 1e-3:
        return
    if "curves" not in KEPT:
        rows = numpy.array(json.loads(home()["curves"]))
        KEPT["curves"] = rows[:, 0], rows[:, 1:]
    light, shown = KEPT["curves"]
    white = home()["paper white"]
    for k, colour in enumerate(KEPT["goal"]["colors"]["primary"]):
        points = node.mapping.curves[k].points
        for point in points:
            x = point.location[0]
            before = numpy.interp(2.0 ** (x * 20 - 12), light, shown[:, k])
            after = from_pq(to_pq(before * white / 1e4) * (1 - amount) + colour * amount) * 1e4 / white
            point.location[1] = (math.log2(max(numpy.interp(min(after, shown[-1, k]), shown[:, k], light), 2.0**-12)) + 12) / 20
    node.mapping.update()
    node.update()


def to_pq(v):
    p = max(v, 0.0) ** 0.1593017578125
    return ((0.8359375 + 18.8515625 * p) / (1 + 18.6875 * p)) ** 78.84375


def from_pq(v):
    p = max(v, 0.0) ** (1 / 78.84375)
    return (max(p - 0.8359375, 0.0) / (18.8515625 - 18.6875 * p)) ** (1 / 0.1593017578125)


def show_mirrored(age_s=None, plate=None):
    """Tells the floor's materials of the explosion there is, or that there is none."""
    if "floors" not in KEPT:
        KEPT["floors"] = [m.node_tree.nodes for m in bpy.data.materials if m.node_tree and "explosion light" in m.node_tree.nodes]
    light, radius, height = (numpy.interp(age_s, [row[0] for row in MIRRORED], [row[k] for row in MIRRORED]) if age_s is not None else 0.0 for k in (1, 2, 3))
    values = {"light": light}
    if age_s is not None:
        values.update(x=plate.x, y=plate.y, z=plate.z + height, radius=radius)
    for nodes in KEPT["floors"]:
        for name, value in values.items():
            nodes[f"explosion {name}"].outputs[0].default_value = float(value)


def nothing(nodes):
    show_mirrored()
    for name, o in KEPT["parts"].items():
        if name != "sparks kept":
            seen(o, False)
    for name in ("wave", "blur", "grade", "wash"):
        switched(nodes, name, False)


@persistent
def on_still(scene, *_):
    """Puts back what the last frame's kick moved, before the camera is placed again."""
    camera = scene.camera
    if home() and camera and any(camera.delta_location):
        camera.delta_location, camera.delta_rotation_euler, camera.delta_rotation_quaternion = (0, 0, 0), (0, 0, 0), (1, 0, 0, 0)


def goal_at(frame):
    """The goal whose explosion is on at a frame, the newest one: its place in the list, None with none."""
    listed, lasts = KEPT["list"], KEPT["goal"]["seconds"]
    return next((g for g in reversed(range(len(listed))) if 0 <= (frame - listed[g][0]) / 30 < lasts), None)


def show_near(scene, depsgraph, g, age_s, plate, marker, view):
    """What only the whole explosion has: its sparks, light and glint. With no goal (`g` None) none of it. Gives how strongly the camera feels its color and blur."""
    goal = KEPT["goal"]
    if g is None:
        for name in [name for name in KEPT["parts"] if name.startswith(("shower", "ring")) or name == "light"]:
            seen(KEPT["parts"][name], False)
        return 0
    if goal["most"]:
        first = KEPT["list"][g][0]
        show_sparks(g, min(max(int(first + age_s * 30 - math.ceil(first) + 1e-3), 0), goal["frames"] - 1), plate, view)
    show_light(age_s, marker, view)
    show_flare(scene, depsgraph, age_s, marker, view)
    return felt(goal["screen"], age_s, marker, view) if goal.get("screen") else 0


def kicked(scene, age_s, marker, view, frame):
    goal = KEPT["goal"]
    share = felt(goal["shake"], age_s, marker, view) if goal.get("shake") and scene.camera.type == "CAMERA" else 0
    if share > 0:
        kick(scene.camera, int(frame), share)


@persistent
def on_goal(scene, depsgraph=None, *_):
    if not home() or not scene.camera or depsgraph is None:
        return
    if not KEPT:
        begin()
    goal, frame, look = KEPT["goal"], scene.frame_current + scene.frame_subframe, bpy.data.node_groups.get("Look")
    nodes, g = look.nodes if look else {}, goal_at(frame)
    if g is None:
        if KEPT.get("on") is not False:
            nothing(nodes)
            KEPT["on"] = False
        return
    KEPT["on"] = True
    switched(nodes, "grade", True)
    first, x, y, z, seed = KEPT["list"][g]
    age_s, plate = (frame - first) / 30, in_blender((x, y, z)) + UP * KEPT["floor"]
    marker = plate + UP * (goal["marker"] * goal["unit"])
    view = View(scene, scene.camera.evaluated_get(depsgraph).matrix_world.copy())
    units = (view.eye - marker).length / goal["unit"]
    camera = between(units / goal["effectScale"], *goal["cameraRange"])
    born, version = KEPT["born"].setdefault((seed, scene.camera.name), camera), version_of(units)
    if version == 0:
        kicked(scene, age_s, marker, view, frame)
    show_layers(seed, age_s, plate, view, born, version, camera)
    # (the flash and the wave are in the first two versions)
    late = age_s if version in (0, 1) else goal["seconds"]
    show_flash(late, plate, view, camera)
    show_mirrored(age_s, plate)
    show_wave(nodes, late, marker, view, camera)
    share = show_near(scene, depsgraph, g if version == 0 else None, age_s, plate, marker, view)
    size = scene.render.resolution_percentage / 100
    show_blur(nodes, share, marker, view, scene.render.resolution_x * size, scene.render.resolution_y * size)
    show_wash(nodes, share)


@persistent
def on_goal_load(*_):
    KEPT.clear()


def register():
    for handler, own, place in (
        (bpy.app.handlers.frame_change_pre, on_still, 0),
        (bpy.app.handlers.frame_change_post, on_goal, None),
        (bpy.app.handlers.load_post, on_goal_load, None),
    ):
        for old in [h for h in handler if h.__name__ == own.__name__]:
            handler.remove(old)
        handler.insert(len(handler) if place is None else place, own)


register()
