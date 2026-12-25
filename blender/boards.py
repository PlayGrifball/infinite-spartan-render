"""The scoreboard of a map's Blender file (blendfile.py): its team banners with their colour and emblem, which are no part of the
banner's model (banners.py), as one still picture a team, and the digits of no score yet (scoreboard.py)."""
import base64
import math
import re
import tempfile
from pathlib import Path

import numpy

# The height of a banner's picture, and what its colours are measured by (the shader's own weights)
HEIGHT, LUMINANCE = 512, numpy.array((0.2125, 0.7154, 0.0721))
PLACE = re.compile(r" @(\d+)(?:\.\d+)?$")
# How far a banner's picture stands off its board, in the game's units: the sprites' own
OFF = 0.02


def unlit(board):
    """The places in the map of the digits' parts that do not show 0 (a digit of all its parts is an 8)."""
    out = set()
    for team in (board or {}).get("teams") or []:
        scores = team["scores"]
        out |= set(team["segments"]) - set(scores.get(0, scores.get("0", ())))
    return out


def hide(objects, places):
    """Puts the map's objects of these places out of sight, with all under them: they stay in the file. How many."""
    count = 0
    # (hiding one has Blender make its list of them anew)
    for obj in list(objects):
        found = PLACE.search(obj.name)
        if found and int(found.group(1)) in places:
            for part in (obj, *obj.children_recursive):
                part.hide_render = part.hide_viewport = True
            count += 1
    return count


def linear(values):
    return numpy.where(values <= 0.04045, values / 12.92, ((values + 0.055) / 1.055) ** 2.4)


def sampled(picture, u, v):
    """The nearest texels of a picture (rows from the top, repeated) at coordinates."""
    height, width = picture.shape[:2]
    return picture[(v * height).astype(int) % height, (u * width).astype(int) % width]


def sprite_light(sprite, pictures, cell, tint, brightness, u, v):
    """A sprite's light at its own coordinates (0 to 1, from the top left), seen from afar: the particles' pixel shader (Grif's
    gameBanner.ts BANNER_FRAGMENT)."""
    (left, top, across, down), (low, high) = cell, sprite["intensity"]
    where = sampled(pictures[sprite["picture"]], left + u * across, top + v * down)[..., 0]
    colour = sampled(pictures["palette"], numpy.minimum(where, 0.999), numpy.zeros_like(where))[..., :3]
    levels = sprite["levels"]
    if levels:
        light = colour @ LUMINANCE
        upper = light >= levels["mid"]
        start = numpy.where(upper, levels["mid"], levels["black"])
        over = numpy.maximum(numpy.where(upper, levels["white"], levels["mid"]) - start, 1e-4)
        to = 0.5 * numpy.clip((light - start) / over, 0, 1) + 0.5 * upper
        colour = colour * numpy.where(light > 0, to / numpy.maximum(light, 1e-6), 1.0)[..., None]
    white = sprite["whitePoint"][1]
    line, middle = sampled(pictures["stripes"], u * sprite["stripes"][0], v * sprite["stripes"][1])[..., 0], white * 0.5
    alpha = numpy.where(line > middle, 1 - numpy.clip(white - line, 0, 1), numpy.clip(line / middle, 0, 1) * (1 - white + middle))
    return colour * numpy.array(tint) * ((low + (high - low) * brightness + 1.0) * alpha)[..., None]


def banner_picture(banner, pictures, team):
    """A team's banner (`banner`: the environment's "teamBanner"; `pictures`: its pictures as linear arrays): its light, and how
    solid its black film is: (height, width, 4), rows from the top."""
    panel, emblem, emblems = banner["panel"], banner["emblem"], banner["pictures"]["emblems"]
    width = round(HEIGHT * panel["size"][0] / panel["size"][1])
    u, v = numpy.meshgrid((numpy.arange(width) + 0.5) / width, (numpy.arange(HEIGHT) + 0.5) / HEIGHT)
    tint = banner["teamColors"].get(str(team), (1.0, 1.0, 1.0))
    light = sprite_light(panel, pictures, (0, 0, 1, 1), tint, banner["brightness"], u, v)
    # The emblem is a smaller picture in the middle
    eu, ev = ((c - 0.5) * whole / part + 0.5 for c, whole, part in zip((u, v), panel["size"], emblem["size"]))
    inside = (eu >= 0) & (eu < 1) & (ev >= 0) & (ev < 1)
    number = team if team is not None and 0 <= team < emblems["neutral"] else emblems["neutral"]
    across, down = 1 / emblems["columns"], 1 / emblems["rows"]
    cell = (number % emblems["columns"] * across, number // emblems["columns"] * down, across, down)
    light = light + sprite_light(emblem, pictures, cell, (1.0, 1.0, 1.0), banner["brightness"], numpy.clip(eu, 0, 0.999), numpy.clip(ev, 0, 0.999)) * inside[..., None]
    return numpy.dstack([light, sampled(pictures["panel"], u, v)[..., 0]]).astype(numpy.float32)


def corners(placed, size):
    """A banner's corners in the GLB's axes, from its picture's lower left round to the upper left: `size` its half width and
    height in meters."""
    out, up = (numpy.array(placed[name], dtype=float) for name in ("forward", "up"))
    out, up = out / numpy.linalg.norm(out), up / numpy.linalg.norm(up)
    side = numpy.cross(up, out)
    middle = numpy.array(placed["position"]) + out * size[2]
    return [middle + side * size[0] * x + up * size[1] * y for x, y in ((-1, -1), (1, -1), (1, 1), (-1, 1))]


def picture(bpy, uri, plain=False):
    """A PNG data URI as an image packed in the file; `plain`: its numbers are no colours."""
    with tempfile.TemporaryDirectory(prefix="isr-picture-") as folder:
        path = Path(folder) / "picture.png"
        path.write_bytes(base64.b64decode(uri.split(",", 1)[1]))
        image = bpy.data.images.load(str(path))
        image.colorspace_settings.name = "Non-Color" if plain else "sRGB"
        image.pack()
    return image


def _read(bpy, uri):
    """A PNG data URI's pixels, linear, rows from the top."""
    image = picture(bpy, uri)
    width, height = image.size
    texels = numpy.empty(width * height * 4, numpy.float32)
    image.pixels.foreach_get(texels)
    bpy.data.images.remove(image)
    return linear(texels.reshape(height, width, 4)[::-1])


def _material(bpy, name, picture):
    height, width = picture.shape[:2]
    image = bpy.data.images.new(name, width, height, alpha=True, float_buffer=True)
    image.colorspace_settings.name, image.alpha_mode = "Linear Rec.709", "CHANNEL_PACKED"
    image.pixels.foreach_set(picture[::-1].ravel())
    image.file_format = "OPEN_EXR"
    image.update()
    material = bpy.data.materials.new(name)
    material.use_nodes = True
    tree = material.node_tree
    tree.nodes.clear()
    seen, light, behind, film, both, out = (tree.nodes.new(f"ShaderNode{kind}") for kind in (
        "TexImage", "Emission", "BsdfTransparent", "Invert", "AddShader", "OutputMaterial"))
    seen.image = image
    tree.links.new(seen.outputs["Color"], light.inputs["Color"])
    tree.links.new(seen.outputs["Alpha"], film.inputs["Color"])
    tree.links.new(film.outputs["Color"], behind.inputs["Color"])
    tree.links.new(light.outputs[0], both.inputs[0])
    tree.links.new(behind.outputs[0], both.inputs[1])
    tree.links.new(both.outputs[0], out.inputs["Surface"])
    material.surface_render_method = "BLENDED"
    return material


def add_banners(bpy, collection, banner, placed):
    """Puts the picture of its team over each of the map's banners. How many."""
    if not banner or not placed:
        return 0
    pictures = {name: _read(bpy, banner["pictures"][name]["uri"]) for name in ("panel", "stripes", "palette", "emblems")}
    scale, made = banner["sizeScale"] * banner["unitMeters"], {}
    size = (*(half * scale for half in banner["panel"]["size"]), OFF * banner["unitMeters"])
    for one in placed:
        team = one["team"]
        if team not in made:
            made[team] = _material(bpy, f"team banner {team}", banner_picture(banner, pictures, team))
        mesh = bpy.data.meshes.new(f"team banner @{one['place']}")
        mesh.from_pydata([(x, -z, y) for x, y, z in corners(one, size)], [], [(0, 1, 2, 3)])
        mesh.uv_layers.new(name="UVMap").data.foreach_set("uv", (0.0, 0.0, 1.0, 0.0, 1.0, 1.0, 0.0, 1.0))
        mesh.materials.append(made[team])
        collection.objects.link(bpy.data.objects.new(mesh.name, mesh))
    return len(placed)
