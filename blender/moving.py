"""What moves in a map's Blender file (blendfile.py) besides its walls: the long streaks of its waterfall, as the game's shader mixes
them, and the waves of its water. The rest of a waterfall, its steam and its splashes, are particles: not in the file."""
import base64
import math

import numpy

from nodemath import Nodes, Pair, Wire
from walls import seconds

# The pictures the streaks' shader samples, in its material's order (Grif's gameStream.ts)
ALPHA, FIRST, SECOND, DISTORTION, SECOND_ALPHA = range(5)
LINEAR = DISTORTION
STREAM = "energyStream"
# A stream's strength goes by the camera's distance: as it is from a map's court, over the effect's own range, and how far that is in meters
FROM_AFAR, AWAY = 0.3, 180.0
# FITTED on the game's own pictures of a court: how much of its light there is (the haze's own light over it is not drawn)
REACH = 2.5


def function_at(function, x):
    """One of the effect's numbers (effects.py: cubic segments between its least and its most) at a place along its input."""
    a, b, c, d = next((segment[1:] for segment in function["segments"] if x <= segment[0]), function["segments"][-1][1:])
    value = ((a * x + b) * x + c) * x + d
    value = min(1.0, max(0.0, value)) if function.get("clamp") else value
    return function["min"] + (function["max"] - function["min"]) * value


def geometry(mesh):
    """The streaks' model from the file's 16-bit numbers: its points, texture coordinates and triangles, (n, 3 or 2) each."""
    words = lambda name: numpy.frombuffer(base64.b64decode(mesh[name]), "<u2")
    between = lambda name, bounds, n: numpy.array(bounds["min"]) + (numpy.array(bounds["max"]) - bounds["min"]) * (words(name).reshape(-1, n) / 65535.0)
    return between("positions", mesh["bounds"], 3), between("uvs", mesh["uvBounds"], 2), words("indices").reshape(-1, 3).astype(int)


def stands(points, layer, placed, unit):
    """The model's points in the GLB's axes, in meters: its length down from the top, up the world, its width along the object's up."""
    up = numpy.array((0.0, 1.0, 0.0))
    width = numpy.array(placed["up"], dtype=float)
    width = width - up * (width @ up)
    if width @ width < 1e-8:
        width = numpy.array((1.0, 0.0, 0.0))
    width = width / numpy.linalg.norm(width)
    across, scale = numpy.cross(up, width), placed["fxScale"]
    x, y, z = points[:, :1] * layer["scaleX"] * scale, -(points[:, 1:2] * layer["scaleY"] + layer["offset"][2]) * scale, -points[:, 2:] * scale
    return numpy.array(placed["position"]) + (across * x + up * y + width * z) * unit


def draw(material, layer, colour, images):
    """The nodes of a layer of the streaks: the game's own pixel shader (shbc 1529962723), for the switches the waterfall's materials
    have. `colour` is its light where its pictures are white."""
    tree, made = material.node_tree, layer["material"]
    tree.nodes.clear()
    m, of = Nodes(tree), made["constants"]
    time = seconds(m)
    uv = m.node("ShaderNodeUVMap", uv_map="UVMap")
    uv = Wire(m, uv.outputs[0], 3)
    uv = Pair(m.part(uv, 0), 1.0 - m.part(uv, 1))
    slide = {part["picture"]: (part.get("u") or 0.0, part.get("v") or 0.0) for part in layer["scroll"]}

    def read(k, where):
        (across, down, left, top), (u, v) = made["transforms"][k], slide.get(k, (0.0, 0.0))
        at = where * (across, down) + (left, top)
        picture = m.node("ShaderNodeTexImage", image=images[k])
        m.put(m.join(at.x + time * u, 1.0 - (at.y + time * v), 0.0), picture.inputs["Vector"])
        return Wire(m, picture.outputs["Color"], 3)

    bent = read(DISTORTION, uv)
    # Its picture holds 128 + 127 x the value
    signed = lambda i: m.part(bent, i) * (255.0 / 127.0) - 128.0 / 127.0
    bend = Pair((signed(0) * 2.0 - 1.0) * of["distortionXStrength"], signed(1) * of["yDistortionPower"])
    level = lambda value, name: m.clamp(m.power(value, of[f"{name}Pow"]) * of[f"{name}Mult"])
    layers = [level(read(k, uv + bend * of[f"{name}DistMultiplier"] if of[f"distortT{name[1:]}"] else uv), name) for k, name in ((FIRST, "tex01"), (SECOND, "tex02"))]
    both = m.clamp(layers[0] + layers[1])
    solid = m.part(both, 0) * level(m.part(read(ALPHA, uv), 0), "texAlpha") * level(m.part(read(SECOND_ALPHA, uv), 0), "texAlpha02")
    front = m.node("ShaderNodeNewGeometry")
    light = m.node("ShaderNodeEmission")
    m.put(both * tuple(colour), light.inputs["Color"])
    # Only the sheet that faces the camera is drawn
    m.put(solid * (1.0 - Wire(m, front.outputs["Backfacing"])), light.inputs["Strength"])
    behind, add, out = m.node("ShaderNodeBsdfTransparent"), m.node("ShaderNodeAddShader"), m.node("ShaderNodeOutputMaterial")
    tree.links.new(light.outputs[0], add.inputs[0])
    tree.links.new(behind.outputs[0], add.inputs[1])
    tree.links.new(add.outputs[0], out.inputs["Surface"])
    material.surface_render_method = "BLENDED"


def sheets(stream, uris, placed):
    """What there is to draw of the streaks: (the placed effect, a layer, its colour, its pictures) each. A layer that is black, or
    without its material or a picture, is not."""
    for one in (p for p in placed if p["effect"] == STREAM):
        for layer in stream["layers"]:
            colour, wanted = one.get(layer["color"]), [uris.get(str(i)) for i in layer["pictures"][:SECOND_ALPHA + 1]]
            if colour and max(colour) > 0 and layer.get("material") and all(wanted):
                yield one, layer, colour, wanted


def add_streams(bpy, collection, around, placed, load, through):
    """Puts the streaks of the map's waterfalls in the file: `placed` its effects (effects.placed), `load(uri, linear)` a picture of the
    environment's, `through` what the haze leaves of their light. How many sheets."""
    effects = (around or {}).get("effects") or {}
    stream = (effects.get("models") or {}).get(STREAM) or {}
    if not stream.get("mesh"):
        return 0
    beam = (around.get("beam") or {}).get("pictures") or {}
    uris = {**{str(k): beam.get(name) for k, name in (stream.get("beamPictures") or {}).items()}, **(effects.get("modelPictures") or {})}
    points, uvs, triangles = geometry(stream["mesh"])
    count = 0
    for one, layer, colour, wanted in sheets(stream, uris, placed):
        name = f"waterfall {count}"
        material = bpy.data.materials.new(name)
        material.use_nodes = True
        strength = function_at(layer["intensity"], FROM_AFAR) * layer["alpha"] * function_at(layer["alpha2"], FROM_AFAR) * through * REACH
        draw(material, layer, [c * strength for c in colour], [load(uri, i == LINEAR) for i, uri in enumerate(wanted)])
        mesh = bpy.data.meshes.new(name)
        mesh.from_pydata([(x, -z, y) for x, y, z in stands(points, layer, one, effects["unitMeters"]).tolist()], [], triangles.tolist())
        corners = uvs[triangles.ravel()]
        # (Blender's v runs up)
        mesh.uv_layers.new(name="UVMap").data.foreach_set("uv", numpy.stack([corners[:, 0], 1.0 - corners[:, 1]], axis=1).ravel())
        mesh.materials.append(material)
        obj = bpy.data.objects.new(name, mesh)
        obj.visible_shadow = False
        collection.objects.link(obj)
        count += 1
    return count


def waves(material, values):
    """Has the waves of a water's material run as fast as the game's first layer of them does."""
    tree, of = material.node_tree, dict(values)
    speed, repeat = of["water_normal_scrolling_speed"][0], of["waterLayer1_normal_texture_transform"]
    rate = [scroll * speed * scale for scroll, scale in zip(of["waterLayer1_scrolling"], repeat)]
    m = Nodes(tree)
    for link in [link for link in tree.links if link.from_node.type == "UVMAP" and link.to_node.type == "TEX_IMAGE"]:
        time = seconds(m)
        moved = Wire(m, link.from_socket, 3) + m.join(time * rate[0], time * rate[1], 0.0)
        tree.links.new(moved.socket, link.to_socket)
