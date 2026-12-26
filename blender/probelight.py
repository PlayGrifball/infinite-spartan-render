"""A map's baked light in its Blender file: what its light probes (lightprobes.py) leave of the sky's light at a place, and the light
that comes back from what stands round it. Every surface reads it by where it is and the way it faces.

EXACT, as Grif's gameProbes.ts and gameAmbient.ts have it from the game's shaders (cs -712368761, ps 975957751): how the eight probes
round a place are weighed, by the way it faces and by what each sees, the sky's five colours, the level's scalars by the distance to the camera,
and the share of the light a surface keeps (1 - its Fresnel term).
OURS: Blender reads no picture of three sides and has no room for eight probes a pixel, so the light is worked out here for points FINER
times as close together as the probes, for the six ways along the axes, and lies in one flat picture: a surface mixes the three it faces.
A probe's look from the camera's side is taken from the surface's."""
import math

import numpy

import blocks
import gamesky
import lightprobes
import mirrors
import rocks
import sunlight
from nodemath import ONE, THREE, Nodes, Wire

NAME = "baked light"
# Points along each axis for one probe (they stand some 40 m apart; four look no different, and take 60 MB of the file)
FINER = 2
UNIT = gamesky.UNIT
# The ways along the game's axes, in the order the picture has them: a pair for each axis, the way up it first
WAYS = numpy.array([(1, 0, 0), (-1, 0, 0), (0, 1, 0), (0, -1, 0), (0, 0, 1), (0, 0, -1)], float)
# The level's scalars by the distance to the camera, in the game's units (gameAmbient.ts SKY_VISIBILITY): the sky's share near by, and where
# the probes' light goes over into the sky's own
NEAR_SHARE, FAR_FROM, FAR_TO = 0.5, 300.0, 400.0
# FITTED on the game's own pictures of a court, as the sun's is (blendfile.BAKED_SUN_REACH): how much of the light from all round arrives
REACH = 0.63


def small_floats(raw):
    """The light's packed numbers (R11F_G11F_B10F, four bytes, the lowest first) as three floats."""
    value = raw.astype(numpy.uint32)
    whole = value[..., 0] | value[..., 1] << 8 | value[..., 2] << 16 | value[..., 3] << 24
    out = []
    for shift, bits in ((0, 6), (11, 6), (22, 5)):
        part = whole >> shift
        low, high = (part & (1 << bits) - 1) / (1 << bits), (part >> bits & 31).astype(int)
        out.append(numpy.where(high == 0, low * 2.0 ** -14, (1.0 + low) * numpy.exp2(high - 15.0)))
    return numpy.stack(out, axis=-1)


def seen_at(way):
    """Where a probe's octahedral picture has a way (..., 3): across and down it, 0 to 1."""
    way = way / numpy.maximum(numpy.abs(way).sum(-1, keepdims=True), 1e-9)
    x, y = way[..., 0], way[..., 1]
    under = way[..., 2] < 0
    a = numpy.where(under, (1.0 - numpy.abs(y)) * numpy.where(x >= 0, 1.0, -1.0), x)
    b = numpy.where(under, (1.0 - numpy.abs(x)) * numpy.where(y >= 0, 1.0, -1.0), y)
    return 0.5 + 0.5 * a, 0.5 - 0.5 * b


def read(pictures, probe, across, down):
    """The probes' pictures (n, side, side, ...) between their texels; the border round each has the texels over the edge."""
    side = pictures.shape[1]
    x, y = 0.5 + across * (side - 2.0), 0.5 + down * (side - 2.0)
    x0, y0 = numpy.clip(numpy.floor(x), 0, side - 2).astype(int), numpy.clip(numpy.floor(y), 0, side - 2).astype(int)
    fx, fy = x - x0, y - y0
    if pictures.ndim == 4:
        fx, fy = fx[..., None], fy[..., None]
    return (pictures[probe, y0, x0] * (1 - fx) + pictures[probe, y0, x0 + 1] * fx) * (1 - fy) \
        + (pictures[probe, y0 + 1, x0] * (1 - fx) + pictures[probe, y0 + 1, x0 + 1] * fx) * fy


def light_at(box, lit, places, n):
    """The bounced light and the sky's share at places (the game's units, (m, 3)) that face `n`: (m, 4). `lit` is the box's light as floats."""
    low, high, count = (numpy.array(box[name], float) for name in ("min", "max", "count"))
    spacing, whole = (high - low) / count, count.astype(int)
    at = (places - low) / spacing - 0.5
    first = numpy.clip(numpy.floor(at), 0, count - 2)
    share = numpy.clip(at - first, 0.0, 1.0)
    # The look from the camera (four parts of five) and along the normal: here all of it along the normal
    toward = min(1.0, 0.1 * spacing.min()) * 5.0 * n
    facing = [float(v) for v in seen_at(n)]
    total, weights = numpy.zeros((len(places), 4)), numpy.zeros((len(places), 1))
    for corner in range(8):
        step = numpy.array([corner & 1, corner >> 1 & 1, corner >> 2 & 1])
        probe = first + step
        index = ((probe[:, 2] * whole[1] + probe[:, 1]) * whole[0] + probe[:, 0]).astype(int)
        linear = numpy.maximum(0.001, numpy.where(step, share, 1.0 - share)).prod(1)
        off = places - (low + (probe + 0.5) * spacing)
        k = (-(off @ n) / numpy.maximum(numpy.linalg.norm(off, axis=1), 1e-4) * 0.5 + 0.5) ** 2 + 0.2
        seen = off + toward
        far, stands = numpy.linalg.norm(seen, axis=1), read(box["depth"], index, *seen_at(seen))
        mean, square = stands[:, 0], stands[:, 1]
        spread = numpy.maximum(0.0, square - mean * mean) + 0.02
        chance = spread / (spread + (far - mean) ** 2)
        k = numpy.where(far > mean, k * numpy.maximum(0.05, numpy.maximum(0.0, chance ** 3 - 0.07) * 1.0752688), k)
        k = numpy.where(k < 0.2, 25.0 * k ** 3, k) * linear
        sky = read(box["sky"], index, *facing) / 255.0
        total += k[:, None] * numpy.concatenate([read(lit, index, *facing), (sky * sky)[:, None]], axis=1)
        weights += k[:, None]
    return total / weights


def bounce(environment):
    """How strong the light that comes back is, a colour: the level's, but for what the map sets."""
    sky, lighting = environment["dws"]["sky"], environment.get("mapLighting") or {}
    strength = gamesky.number(lighting.get("lightBounceIntensity") if gamesky.overrides(lighting, 11, 3) else None, gamesky.number(sky.get("staticTintIntensity"), 1.0))
    return numpy.array(gamesky.colour(sky.get("staticTint"), (1.0, 1.0, 1.0))) * max(0.0, strength)


def sky_ways(environment):
    """The sky's light on a surface that faces each of WAYS: under it, half of what is over it."""
    given = {tuple(way): numpy.array(light) for way, light in (gamesky.sky_light(environment) or ())}
    lights = [given.get(tuple(gamesky.in_the_glb(tuple(int(v) for v in way)))) for way in WAYS]
    lights[5] = lights[4] * 0.5
    return numpy.array(lights)


def outside(sky):
    """The light by WAYS where no probe is: the sky's, by the way a surface faces alone; and the share of the sky it sees."""
    share = (0.6 + 0.4 * WAYS[:, 2:]) * NEAR_SHARE
    return numpy.concatenate([sky * share, share], axis=1)


def field(box, environment, finer=FINER):
    """The light for each of WAYS at the points between the probes: (6, z, y, x, 4), the last of the
    four the share of the sky that is seen. The outermost points, but for the lowest, have the light
    outside of the box."""
    low, high, count = (numpy.array(box[name], float) for name in ("min", "max", "count"))
    points = (count * finer).astype(int)
    axes = [low[k] + (numpy.arange(points[k]) + 0.5) * (high[k] - low[k]) / points[k] for k in range(3)]
    z, y, x = numpy.meshgrid(axes[2], axes[1], axes[0], indexing="ij")
    places, lit = numpy.stack([x, y, z], axis=-1), small_floats(box["light"])
    sky, tint, out = sky_ways(environment), bounce(environment), numpy.zeros((6, *x.shape, 4), numpy.float32)
    for k, n in enumerate(WAYS):
        for level in range(len(places)):
            light = light_at(box, lit, places[level].reshape(-1, 3), n)
            share = light[:, 3:] * NEAR_SHARE
            out[k, level] = numpy.concatenate([light[:, :3] * tint + share * sky[k], share], axis=1).reshape(*places.shape[1:3], 4)
    for k, open_sky in enumerate(outside(sky)):
        out[k, -1] = out[k, :, 0] = out[k, :, -1] = out[k, :, :, 0] = out[k, :, :, -1] = open_sky
    return out


def sheet(light):
    """The field as one flat picture, (height, width, 4), rows from the bottom up: a column of tiles for each way, a tile for each height."""
    ways, levels, rows, columns = light.shape[:4]
    return light.transpose(1, 2, 0, 3, 4).reshape(levels * rows, ways * columns, 4)


def group(bpy, box, light, around, volume, sun, clouds):
    """The node group that gives a surface's light from all round, of its colour: `Color`, `Metallic`, `Roughness` and `Normal` in, `Shade` and
    `Grain` what its own hollows leave (blocks.py, rocks.py), `Light` out, with what it mirrors.
    `around` are the pictures of its surroundings (mirrors.sheets), `volume` its Reflection Volume (mirrors.volume_box);
    `sun` the way to it in the game's axes, `clouds` its clouds' settings and picture (None without). `Base`, `Mirror` and `Tint` are what the
    surface is under the lamp (sunlight.lit)."""
    tree = bpy.data.node_groups.new(NAME, "ShaderNodeTree")
    for name, way, kind in (("Color", "INPUT", "Color"), ("Metallic", "INPUT", "Float"), ("Roughness", "INPUT", "Float"), ("Normal", "INPUT", "Vector"),
                            ("Shade", "INPUT", "Float"), ("Grain", "INPUT", "Float"), ("Light", "OUTPUT", "Color"),
                            ("Base", "OUTPUT", "Color"), ("IOR", "OUTPUT", "Float"), ("Tint", "OUTPUT", "Color")):
        tree.interface.new_socket(name=name, in_out=way, socket_type=f"NodeSocket{kind}")
    picture = sheet(light)
    height, width = picture.shape[:2]
    image = mirrors.image_of(bpy, NAME, picture)
    seen = [mirrors.image_of(bpy, name, picture) for name, picture in zip(mirrors.NAMES, around)]

    m = Nodes(tree)
    given, out = m.node("NodeGroupInput"), m.node("NodeGroupOutput")
    geometry = m.node("ShaderNodeNewGeometry")
    place, incoming = (Wire(m, geometry.outputs[name], THREE) for name in ("Position", "Incoming"))
    normal = Wire(m, given.outputs["Normal"], THREE)
    # Blender's axes to the game's (gamesky.directions)
    game = lambda v: (m.part(v, 1), m.part(v, 0) * -1.0, m.part(v, 2))
    at, n = game(place), game(normal)
    levels, rows, columns = light.shape[1:4]
    low, high = numpy.array(box["min"], float) * UNIT, numpy.array(box["max"], float) * UNIT
    # In points along each axis, held inside the tile's edge: what is beyond it is another way's or height's. (Cubic reads two points to each
    # side, and no blur of the whole sheet where the way jumps from one pixel to the next)
    x, y, z = (m.least(m.most((at[k] - float(low[k])) * float(size / (high[k] - low[k])), edge), size - edge)
               for k, (size, edge) in enumerate(((columns, 1.5), (rows, 1.5), (levels, 0.5))))
    level = m.least(m.floor(z - 0.5), levels - 2.0)
    above = z - 0.5 - level

    def tile(way, up):
        found = m.node("ShaderNodeTexImage", image=image, extension="EXTEND", interpolation="Cubic")
        m.put(m.join((way * float(columns) + x) / float(width), ((level + float(up)) * float(rows) + y) / float(height), 0.0), found.inputs["Vector"])
        return Wire(m, found.outputs["Color"], THREE), Wire(m, found.outputs["Alpha"])

    total, share = None, None
    for axis in range(3):
        way = m.over(0.0, n[axis]) + 2.0 * axis
        (light0, share0), (light1, share1), part = tile(way, 0), tile(way, 1), n[axis] * n[axis]
        here, sky = m.mix(light0, light1, above) * part, m.mix(share0, share1, above) * part
        total, share = (here, sky) if total is None else (total + here, share + sky)
    # Far from the camera the probes' light goes over into the sky's: twice the share it has near by
    away = m.clamp((Wire(m, m.node("ShaderNodeCameraData").outputs["View Distance"]) - FAR_FROM * UNIT) / ((FAR_TO - FAR_FROM) * UNIT))
    colour, metal, rough = Wire(m, given.outputs["Color"], THREE), Wire(m, given.outputs["Metallic"]), Wire(m, given.outputs["Roughness"])
    facing = m.power(1.0 - m.clamp(m.dot(normal, incoming)), 5.0)
    shade, grain = Wire(m, given.outputs["Shade"]), Wire(m, given.outputs["Grain"])
    given_back = total * ((away + 1.0) * REACH * m.least(shade, grain)) * (colour * ((1.0 - metal) * kept(m, colour, metal, rough, facing)))
    mirror = mirrors.mirrored(m, seen, place, normal, incoming, rough, share * (away + 1.0), volume)
    m.put(given_back + mirror * sunlight.fresnel(m, sunlight.straight_on(m, colour, metal), rough, facing), out.inputs["Light"])
    under = sunlight.through_clouds(m, clouds[1], clouds[0], at, sun) if clouds else 1.0
    to_sun = (-float(sun[1]), float(sun[0]), float(sun[2]))
    base, grey, tint = sunlight.lit(m, colour, metal, rough, normal, incoming, to_sun, sunlight.hollows(m, normal, to_sun, shade, grain) * under)
    root = m.power(grey, 0.5)
    for value, name in ((base, "Base"), ((1.0 + root) / m.most(1.0 - root, 0.001), "IOR"), (tint, "Tint")):
        m.put(value, out.inputs[name])
    return tree


def kept(m, colour, metal, rough, facing):
    """The share of the light from all round a surface does not mirror: 1 - F, F its Fresnel term as grey."""
    smooth, grey = 1.0 - rough, m.mix(0.04, m.dot(colour, sunlight.GREY), metal)
    held = m.mix(m.least(grey, smooth), grey, m.most(smooth, metal))
    return 1.0 - (held + (m.most(smooth, held) - held) * facing)


def light_up(bpy, shaders, box, environment, volumes, reach, clouds=None):
    """Gives every Principled BSDF of `shaders` ((tree, node) each) the map's baked light and what it mirrors, on top of its own glow. How many.
    `volumes` are the map's Reflection Volumes (reflections.py: the first is taken), `reach` how much of the haze's light there is, `clouds`
    the settings and the picture of its clouds' shadows."""
    made = group(bpy, box, field(box, environment), mirrors.sheets(environment, reach), mirrors.volume_box(volumes[0]) if volumes else None,
                 gamesky.settings(environment)["sun"], clouds)
    for tree, shader in shaders:
        m = Nodes(tree)
        lit = m.node("ShaderNodeGroup")
        lit.node_tree = made
        tell(m, shader, lit)
        take(m, shader, lit)
    return len(shaders)


def tell(m, shader, lit):
    """Plugs what a surface is into the group: its shader's inputs, and what its own hollows leave (1 where it says nothing of them)."""
    for name, socket in (("Color", "Base Color"), ("Metallic", "Metallic"), ("Roughness", "Roughness"), ("Normal", "Normal")):
        own = shader.inputs[socket]
        if own.links:
            m.tree.links.new(own.links[0].from_socket, lit.inputs[name])
        elif name == "Normal":
            m.tree.links.new(m.node("ShaderNodeNewGeometry").outputs["Normal"], lit.inputs[name])
        else:
            lit.inputs[name].default_value = own.default_value
    for name, held in (("Shade", blocks.SHADE), ("Grain", rocks.GRAIN)):
        found = m.tree.nodes.get(held)
        if found:
            m.tree.links.new(found.outputs[0], lit.inputs[name])
        else:
            lit.inputs[name].default_value = 1.0


def take(m, shader, lit):
    """Plugs what the group makes of a surface into its shader: its light on top of the glow, and what it is under the lamp."""
    glow, strength = shader.inputs["Emission Color"], shader.inputs["Emission Strength"]
    own = m.math("MULTIPLY", wire(m, glow, THREE), wire(m, strength, ONE))
    m.put(Wire(m, lit.outputs["Light"], THREE) + own, glow)
    for socket, plain in ((strength, 1.0), (shader.inputs["Metallic"], 0.0)):
        for link in list(socket.links):
            m.tree.links.remove(link)
        socket.default_value = plain
    for name, socket in (("Base", "Base Color"), ("IOR", "IOR"), ("Tint", "Specular Tint")):
        m.put(Wire(m, lit.outputs[name], ONE if name == "IOR" else THREE), shader.inputs[socket])


def wire(m, socket, width):
    """What goes into a socket: a Wire, or its plain number or three."""
    if socket.links:
        return Wire(m, socket.links[0].from_socket, width)
    return tuple(socket.default_value)[:3] if width == THREE else socket.default_value


def region(path):
    """The probes in the file at `path`, as lightprobes.region has them."""
    return lightprobes.region(lightprobes.unpack(path.read_bytes()))
