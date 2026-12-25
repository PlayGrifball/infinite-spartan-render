"""A map as a Blender file (.blend), for people who make things of their own with it (POST /blends): the scene court.py built, with
the materials Ekur makes of the game's own in place of the pictures the GLB has of them, the see-through walls as the game draws
them (walls.py), and the game's sky, sun and colours (gamesky.py). Every picture is packed in the file.

Not in it: water, distance haze and the moving effects."""
import math
from pathlib import Path

import numpy

import gamesky

SUN, SKY = "sun", "sky"
# A sun lamp of a map whose own is not known, in watts a square metre, and the angle the real one fills, in radians
SUN_STRENGTH, SUN_ANGLE = 4.0, 0.00918
# The largest side of a picture in the file
PICTURE_SIDE = 1024
# FITTED on the game's own pictures of a court, whose light probes the file has not: how much of the sky's light reaches a surface that
# faces up, how much less one that faces to a side, and how much of the sun's
SKY_REACH, SIDE_REACH, SUN_REACH = 0.08, 0.6, 0.6
# The glare around the sun is no brighter in the picture than this: the lamp is the sun
BRIGHTEST = 60.0
# Where the view's curves have their points: the scene's light
CURVE = (0.0, 0.004, 0.02, 0.06, 0.15, 0.3, 0.6, 1.0, 1.6, 2.4, 4.0, 6.0, 9.0, 16.0)


def keep_only(data, collection):
    """Takes out of the file all that is not the map: Blender's own scene, and the model each object was copied from."""
    kept = {obj.name for obj in collection.all_objects}
    data.batch_remove([obj for obj in data.objects if obj.name not in kept])
    data.batch_remove([image for image in data.images if not image.users])


def pack(images, side=PICTURE_SIDE):
    """Every picture into the file, no larger than `side`: a path to the data folder is nothing to who opens it. How many could
    not be."""
    lost = 0
    for image in images:
        if image.packed_file or not image.users or image.source not in ("FILE", "GENERATED"):
            continue
        try:
            most = max(image.size)
            if most > side:
                image.scale(*(max(1, round(n * side / most)) for n in image.size))
            image.pack()
            image.buffers_free()
        except RuntimeError as e:
            lost += 1
            print(f"ISR_BLEND_NOT_PACKED {image.name}: {e}", flush=True)
    return lost


def shines(towards):
    """Which way the light of a sun goes, in Blender's axes (z up): `towards` points at it, in the GLB's (y up)."""
    x, y, z = towards
    return -x, z, -y


def light(bpy, scene, towards, vector, strength=None):
    """A sun where the map's own stands (`towards` it, in the GLB's axes), of the light the game gives it. A map whose sun is not known
    gets one from above, so the file is not dark when it is opened."""
    lamp = bpy.data.lights.new(SUN, "SUN")
    lamp.energy, lamp.angle = SUN_STRENGTH, SUN_ANGLE
    if strength:
        # The game shades with no 1 / pi, and Blender with it
        most = max(strength)
        lamp.energy, lamp.color = most * math.pi * SUN_REACH, [c / most for c in strength]
    sun = bpy.data.objects.new(SUN, lamp)
    if towards:
        sun.rotation_mode = "QUATERNION"
        sun.rotation_quaternion = vector(shines(towards)).to_track_quat("-Z", "Y")
    scene.collection.objects.link(sun)


def sky_lamps(bpy, scene, lights, vector):
    """The sky's light on the map as the game has it (gamesky.sky_light): a lamp for each way a surface can face, with no shadow and no
    gleam of its own."""
    for towards, strength in lights:
        most = max(strength)
        lamp = bpy.data.lights.new("sky light", "SUN")
        lamp.energy = most * math.pi * SKY_REACH * (1.0 if towards[1] else SIDE_REACH)
        lamp.color = [c / most for c in strength] if most else (1.0, 1.0, 1.0)
        lamp.use_shadow, lamp.specular_factor, lamp.angle = False, 0.0, 0.0
        obj = bpy.data.objects.new("sky light", lamp)
        obj.rotation_mode = "QUATERNION"
        obj.rotation_quaternion = vector(shines(towards)).to_track_quat("-Z", "Y")
        # (Cycles goes by this, not by the lamp's own setting)
        obj.visible_glossy = False
        scene.collection.objects.link(obj)


def sky(bpy, scene, picture, mirrored):
    """The game's sky around the scene: as it is to the eye, and `mirrored` of it in what the map's surfaces reflect."""
    height, width = picture.shape[:2]
    image = bpy.data.images.new(SKY, width, height, alpha=False, float_buffer=True)
    image.colorspace_settings.name = "Linear Rec.709"
    image.pixels.foreach_set(numpy.dstack([numpy.minimum(picture, BRIGHTEST), numpy.ones((height, width, 1), numpy.float32)]).ravel())
    image.file_format = "OPEN_EXR"
    image.update()
    world = bpy.data.worlds.new(SKY)
    world.use_nodes = True
    tree = world.node_tree
    around, seen, share = (tree.nodes.new(kind) for kind in ("ShaderNodeTexEnvironment", "ShaderNodeLightPath", "ShaderNodeMapRange"))
    around.image = image
    share.inputs["To Min"].default_value, share.inputs["To Max"].default_value = mirrored, 1.0
    background = next(node for node in tree.nodes if node.type == "BACKGROUND")
    tree.links.new(around.outputs["Color"], background.inputs["Color"])
    tree.links.new(seen.outputs["Is Camera Ray"], share.inputs["Value"])
    tree.links.new(share.outputs["Result"], background.inputs["Strength"])
    scene.world = world


def view(scene, shown):
    """The file's view as the game's display shows a frame: `shown(light)` is what a grey of the scene's is on the screen, a column a
    colour (gamesky.shown), as the view's own curves."""
    settings = scene.view_settings
    scene.display_settings.display_device = "sRGB"
    settings.view_transform, settings.look, settings.exposure, settings.gamma = "Standard", "None", 0.0, 1.0
    settings.use_curve_mapping = True
    mapping = settings.curve_mapping
    mapping.use_clip = False
    values = shown(CURVE)
    for k in range(3):
        points = mapping.curves[k].points
        while len(points) < len(CURVE):
            points.new(0.0, 0.0)
        for point, at, value in zip(points, CURVE, values[:, k]):
            point.location, point.handle_type = (at, float(value)), "VECTOR"
    mapping.update()


def save(bpy, scene, collection, path, environment, vector):
    """The scene as the Blender file `path`: the map in its collection, the game's sky, sun and colours, and every picture."""
    keep_only(bpy.data, collection)
    told = gamesky.settings(environment)
    light(bpy, scene, gamesky.in_the_glb(told["sun"]) if told else None, vector, told and told["sunLight"])
    if told:
        sky(bpy, scene, gamesky.picture(told), gamesky.reflected(environment))
        sky_lamps(bpy, scene, gamesky.sky_light(environment) or (), vector)
    if (environment or {}).get("display"):
        view(scene, lambda light: gamesky.shown(environment["display"], light))
    bpy.data.orphans_purge(do_recursive=True)
    lost = pack(bpy.data.images)
    scene.render.engine = "BLENDER_EEVEE"
    bpy.ops.wm.save_as_mainfile(filepath=str(path), compress=True, check_existing=False)
    print(f"ISR_BLEND objects {len(collection.all_objects)} meshes {len(bpy.data.meshes)} pictures {len(bpy.data.images)} "
          f"not_packed {lost} bytes {Path(path).stat().st_size}", flush=True)
