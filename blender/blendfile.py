"""A map as a Blender file (.blend), for people who make things of their own with it (POST /blends): the scene court.py
built for the GLB, with its pictures packed in the file.

The court's see-through walls are the game's own (walls.py). The rest is what a plain glTF viewer shows of a court: the materials'
baked pictures on Blender's own shader. What the replay viewer draws itself from the GLB's other extensions (the coatings' fine
layers, water, the sky) has no counterpart in it."""
from pathlib import Path

SUN = "sun"
# Radiation of the sun lamp, in watts a square metre, and the angle the game's sun fills (the real one's), in radians
SUN_STRENGTH, SUN_ANGLE = 4.0, 0.00918


def keep_only(data, collection):
    """Takes out of the file all that is not the map: Blender's own scene, and the model each object was copied from."""
    kept = {obj.name for obj in collection.all_objects}
    data.batch_remove([obj for obj in data.objects if obj.name not in kept])
    data.batch_remove([image for image in data.images if not image.users])


def pack(images):
    """Every picture into the file: a path to the data folder is nothing to who opens it. How many could not be."""
    lost = 0
    for image in images:
        if image.packed_file or not image.has_data and image.source == "GENERATED":
            continue
        try:
            image.pack()
        except RuntimeError as e:
            lost += 1
            print(f"ISR_BLEND_NOT_PACKED {image.name}: {e}", flush=True)
    return lost


def shines(towards):
    """Which way the light of a sun goes, in Blender's axes (z up): `towards` points at it, in the GLB's (y up)."""
    x, y, z = towards
    return -x, z, -y


def light(bpy, scene, towards, vector):
    """A sun where the map's own stands (`towards` it, in the GLB's axes), so the file is not dark when it is opened. A map
    whose sun is not known gets one from above."""
    lamp = bpy.data.lights.new(SUN, "SUN")
    lamp.energy, lamp.angle = SUN_STRENGTH, SUN_ANGLE
    sun = bpy.data.objects.new(SUN, lamp)
    if towards:
        sun.rotation_mode = "QUATERNION"
        sun.rotation_quaternion = vector(shines(towards)).to_track_quat("-Z", "Y")
    scene.collection.objects.link(sun)


def save(bpy, scene, collection, path, towards, vector):
    """The scene as the Blender file `path`: the map in its collection, a sun, and its pictures."""
    keep_only(bpy.data, collection)
    light(bpy, scene, towards, vector)
    lost = pack(bpy.data.images)
    scene.render.engine = "BLENDER_EEVEE"
    bpy.data.orphans_purge(do_recursive=True)
    bpy.ops.wm.save_as_mainfile(filepath=str(path), compress=True, check_existing=False)
    print(f"ISR_BLEND objects {len(collection.all_objects)} meshes {len(bpy.data.meshes)} pictures {len(bpy.data.images)} "
          f"not_packed {lost} bytes {Path(path).stat().st_size}", flush=True)
