"""goal_look.py: what a goal's explosion does to the whole picture, in its last steps (Grif's gameGoalAir.ts): the dome that bends what is seen through it, the blur away from it and its
color over all. Each is behind a switch that match_goal.py turns on for as long as it lasts, so that it takes no time from the rest of the match."""

import json
import math

import bpy
import numpy

import gamesky
from nodemath import THREE, Nodes, Wire
from theater.job import JOB, plays, told

look = bpy.data.node_groups["Look"]
c = Nodes(look)
home, goal, display = bpy.data.collections["Goal explosions"], told("goal/goal.json"), told("display.json")
bright, end = look.nodes["brightness"], next(n for n in look.nodes if n.type == "GROUP_OUTPUT")


def number(name, first=0.0):
    n = c.node("ShaderNodeValue", name=f"goal {name}")
    n.outputs[0].default_value = first
    return Wire(c, n.outputs[0])


def switched(name, before, after):
    """The picture after a step while its switch is on, and as it was while it is off."""
    n = c.node("CompositorNodeSwitch", name=f"goal {name} on")
    n.inputs["Switch"].default_value = False
    look.links.new(before, n.inputs["Off"])
    look.links.new(after, n.inputs["On"])
    return n.outputs[0]


def picture(name):
    n = c.node("CompositorNodeImage")
    n.image = bpy.data.images.load(f"{JOB}/goal/{goal['pictures'][name]}", check_existing=True)
    n.image.colorspace_settings.name = "Non-Color"
    if not n.image.packed_file:
        n.image.pack()
    return n


def at_uv(name, u, v):
    """A picture's color at a place of its own (its first row at 0)."""
    n = c.node("CompositorNodeMapUV")
    look.links.new(picture(name).outputs["Image"], n.inputs["Image"])
    c.put(c.join(u, 1.0 - v, 1.0), n.inputs["UV"])
    return Wire(c, n.outputs["Image"], THREE)


def aside(image, x, y):
    """The picture read from this many pixels aside."""
    n = c.node("CompositorNodeDisplace")
    look.links.new(image, n.inputs["Image"])
    c.put(c.join(0.0 - x, 0.0 - y, 0.0), next(i for i in n.inputs if i.type == "VECTOR"))
    return n.outputs["Image"]


def one(operation, a, b=0.0):
    return c.math(operation, a, b)


source = bright.inputs["Image"].links[0].from_socket
size, at = c.node("CompositorNodeImageInfo"), c.node("CompositorNodeImageCoordinates")
look.links.new(source, size.inputs[0])
look.links.new(source, at.inputs[0])
wide, tall = (c.part(Wire(c, size.outputs["Dimensions"], THREE), k) for k in range(2))
px, py = (c.part(Wire(c, at.outputs["Normalized"], THREE), k) for k in range(2))


def bent():
    """The dome: where the look through each pixel meets it, what its picture has there, and how far that moves the picture."""
    wave = goal["wave"]
    lens = number("wide", 1.0), number("tall", 1.0)
    # The way of a look a meter deep, and the dome's middle, in the camera's own axes
    ray = [(px * 2.0 - 1.0) * lens[0], (py * 2.0 - 1.0) * lens[1], -1.0]
    middle, radius = [number(f"at {k}") for k in "xyz"], number("radius", 1.0)
    turn = [[number(f"{k}{j}") for j in range(3)] for k in "xyz"]

    def dot(a, b):
        return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]

    a, b = dot(ray, ray), dot(ray, middle)
    left = b * b - a * (dot(middle, middle) - radius * radius)
    deep = (b - one("SQRT", c.most(left, 0.0))) / a
    met = c.over(left, 0.0) * c.over(deep, 0.02)
    out = [(ray[k] * deep - middle[k]) / radius for k in range(3)]
    # The same way in Blender's axes, then the site's (y up), which its ball is made in
    own = [out[0] * turn[0][j] + out[1] * turn[1][j] + out[2] * turn[2][j] for j in range(3)]
    x, y, z = own[0], own[2], 0.0 - own[1]
    down = one("ARCCOSINE", c.least(c.most(y, -1.0), 1.0))
    round_ = one("ARCTAN2", z, 0.0 - x)
    u, v = one("FRACT", round_ / math.tau + 1.0), 1.0 - down / math.pi
    sin, cos = one("SINE", round_), one("COSINE", round_)
    flat, high = c.most(one("SINE", down), 1e-4), one("COSINE", down)

    def as_seen(way):
        """A way in the site's axes, across the picture and up it."""
        way = [way[0], 0.0 - way[2], way[1]]
        return [way[0] * turn[k][0] + way[1] * turn[k][1] + way[2] * turn[k][2] for k in range(2)]

    # Which way the picture runs across it, and up it
    across, up = as_seen([sin, 0.0, cos]), as_seen([cos * high, flat, 0.0 - sin * high])
    slope = at_uv(wave["picture"], one("FRACT", u * wave["repeat"]), one("FRACT", v * wave["repeat"]))
    nx, ny = ((c.part(slope, k) * 255.0 - 128.0) / 127.0 for k in range(2))
    # Gone edge on, and where it comes to the floor
    reach = one("SQRT", dot(middle, middle))
    facing = one("ARCCOSINE", c.least(one("ABSOLUTE", dot(out, middle) / reach), 1.0)) * (180 / math.pi)
    seen = c.clamp((90.0 - wave["edge"][0] - facing) / wave["edge"][1])
    fall = 0.0 - (ray[0] * turn[0][2] + ray[1] * turn[1][2] + ray[2] * turn[2][2])
    over = number("high") / c.most(fall, 1e-4) - deep
    soft = c.most(c.clamp(over / number("soft", 1.0)), 1.0 - c.over(fall, 1e-4))
    far = c.part(at_uv(wave["mask"], u, v), 0) * seen * soft * met * number("bend") / c.most(deep, 0.1 * goal["unit"])
    # (as the site has it: read from the other side)
    moved = [0.0 - (across[k] * nx - up[k] * ny) * far / lens[k] * side for k, side in enumerate((wide, tall))]
    return switched("wave", source, aside(source, *moved))


def blurred(image):
    """Six more looks along the way to where the explosion is seen, the farther from it the longer (the game's shbc 657998930)."""
    way = [(number(f"middle {k}") - p * side) * number_blur * 1e-4 * wide for k, p, side in (("x", px, wide), ("y", py, tall))]
    longest = (wide + tall) * (0.02 / 0.7)
    short = c.least(longest / c.most(one("SQRT", way[0] * way[0] + way[1] * way[1]), 1e-6), 1.0) * 0.7
    total = Wire(c, image, THREE)
    for k in range(1, 7):
        total = total + Wire(c, aside(image, *(w * short * (k / 6) for w in way)), THREE)
    return switched("blur", image, (total / 7.0).socket)


def graded(image):
    """The explosion's own color as the game's display shows it: a strong light keeps its hue there, where Blender's view lets it go white (gamesky.for_the_view). By how near a pixel's hue is
    to it: what has none of it stays as it is."""
    tint = numpy.array(goal["colors"]["primary"]) / max(goal["colors"]["primary"])
    colour = Wire(c, image, THREE)
    red, green, _ = (c.part(colour, k) for k in range(3))
    strong = c.most(red, 2.0**-10)
    share = c.clamp((1.0 - green / strong) / float(1 - tint[1]))
    # (over the logarithm of how strong it is: from 2 to the -10th to 2 to the 14th)
    coded, steps = (one("LOGARITHM", strong, 2.0) + 10.0) / 24.0, 48
    shown = [gamesky.for_the_view(display, tint * 2.0 ** (n / steps * 24 - 10)) for n in range(steps + 1)]
    curves = c.node("ShaderNodeRGBCurve")
    for k in range(3):
        points = curves.mapping.curves[k].points
        for n in range(1, steps):
            points.new(n / steps, 0.0)
        for n, point in enumerate(points):
            point.location, point.handle_type = (n / steps, shown[n][k] / gamesky.MOST_SHOWN if n else 0.0), "VECTOR"
    curves.mapping.update()
    c.put(c.join(coded, coded, coded), curves.inputs["Color"])
    own = Wire(c, curves.outputs["Color"], THREE) * gamesky.MOST_SHOWN
    return switched("grade", image, (colour + (own - colour) * c.join(share, share, share)).socket)


def washed(image):
    """Turned toward the explosion's color, by a curve for each of the three that match_goal.py bends (it is of the light's logarithm)."""
    colour = Wire(c, image, THREE)
    coded = [(one("LOGARITHM", c.most(c.part(colour, k), 2.0**-12), 2.0) + 12.0) / 20.0 for k in range(3)]
    curves = c.node("ShaderNodeRGBCurve", name="goal wash")
    for k in range(3):
        points = curves.mapping.curves[k].points
        for n in range(1, 32):
            points.new(n / 32, n / 32)
        for point in points:
            point.handle_type = "VECTOR"
    curves.mapping.update()
    c.put(c.join(*coded), curves.inputs["Color"])
    bent_ = Wire(c, curves.outputs["Color"], THREE)
    return switched("wash", image, c.join(*(one("POWER", 2.0, c.part(bent_, k) * 20.0 - 12.0) for k in range(3))).socket)


now, last = bent() if goal.get("wave") else source, graded(end.inputs[0].links[0].from_socket)
if goal.get("screen"):
    number_blur = number("blur")
    now, last = blurred(now), washed(last)
    light = numpy.concatenate([[0.0], numpy.geomspace(1e-4, 200.0, 400)])
    home["curves"], home["paper white"] = json.dumps(numpy.concatenate([light[:, None], gamesky.shown(display, light)], axis=1).round(6).tolist()), float(display["paperWhite"])
look.links.new(now, bright.inputs["Image"])
look.links.new(last, end.inputs[0])
plays("match_goal.py")
