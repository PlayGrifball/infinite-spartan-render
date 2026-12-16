# Run by Blender: blender -b --python court.py -- job.json output.glb
# Exports the part of a Forge map around its court (the map's origin) as a GLB in the viewer's space: see forge.ROOT.
# This is the part that needs Blender and Ekur; every decision is forge.py's.
import importlib
import json
import os
import sys
import time
from pathlib import Path
from types import SimpleNamespace

import addon_utils
import bpy
import numpy
from mathutils import Matrix, Vector

sys.path.insert(0, str(Path(sys.argv[sys.argv.index("--python") + 1]).resolve().parent))
import forge  # noqa: E402

DATA = os.environ.get("ISR_DATA", "/data")
MOD = "bl_ext.user_default.ekur"

_last = time.monotonic()


def phase(name):
    global _last
    now = time.monotonic()
    print(f"ISR_PHASE {name} {now - _last:.2f}", flush=True)
    _last = now


def refuse(reason):
    """Ends the run with a reason the service passes on to the caller: asking again would not help."""
    print(f"ISR_COURT_REFUSED {reason}", flush=True)
    sys.exit(reason)


def size(mesh):
    return tuple(max(corner[i] for corner in mesh.bound_box) - min(corner[i] for corner in mesh.bound_box) for i in range(3))


def moved(position, location, scale, quat):
    offset = Vector((location[0] * scale[0], location[1] * scale[1], location[2] * scale[2]))
    offset.rotate(quat)
    return Vector(position) + offset


MEAN_SIDE = 64


def image_mean(path):
    """The mean red, green, blue and alpha of a picture as stored (no colour management), or None when it cannot be
    read. Scaled down first: the mean stays, and only a small picture is read into Python."""
    try:
        image = bpy.data.images.load(path)
    except RuntimeError:
        return None
    try:
        image.colorspace_settings.name = "Non-Color"
        if not image.size[0] or not image.size[1]:
            return None
        image.scale(min(MEAN_SIDE, image.size[0]), min(MEAN_SIDE, image.size[1]))
        pixels = numpy.empty(image.size[0] * image.size[1] * 4, dtype=numpy.float32)
        image.pixels.foreach_get(pixels)
        return tuple(float(c) for c in pixels.reshape(-1, 4).mean(axis=0))
    finally:
        bpy.data.images.remove(image)


def new_material(name, look):
    material = bpy.data.materials.new(name)
    material.use_nodes = True
    shader = material.node_tree.nodes["Principled BSDF"]
    shader.inputs["Base Color"].default_value = (*look.color, 1.0)
    shader.inputs["Roughness"].default_value = look.roughness
    shader.inputs["Metallic"].default_value = look.metallic
    shader.inputs["Alpha"].default_value = look.alpha
    if any(look.emissive):
        shader.inputs["Emission Color"].default_value = (*look.emissive, 1.0)
        shader.inputs["Emission Strength"].default_value = 1.0
    if look.alpha < 1:
        material.surface_render_method = "BLENDED"
    return material


def paint(instance, slot, material):
    while len(instance.material_slots) <= slot:  # a mesh without a material has no slot to paint
        instance.data.materials.append(None)
    instance.material_slots[slot].link = "OBJECT"
    instance.material_slots[slot].material = material


job_path, out = sys.argv[sys.argv.index("--") + 1:][:2]
# NOSONAR below: the job file is the service's own, written for this run and given by its path
map_path, radius, draco = forge.read_job(Path(job_path).read_text())  # NOSONAR
objects_path = Path(DATA, "forge_objects.json")
if not objects_path.is_file():
    refuse("The data folder has no forge_objects.json: it holds no Forge data.")

addon_utils.enable(MOD, default_set=True)
bpy.context.preferences.addons[MOD].preferences.data_folder = DATA
src = MOD + ".src"
reader = importlib.import_module(src + ".forge_level_reader")
ModelImporter = importlib.import_module(src + ".model.importer.model_importer").ModelImporter
constants = importlib.import_module(src + ".constants")

try:
    level = reader.get_forge_map("", "", map_path)
except Exception as e:  # Ekur's reader raises whatever the bytes made it trip on
    print(f"The map could not be read: {type(e).__name__}: {e}", flush=True)
    refuse("The map file could not be read as a Forge map.")
catalog = json.loads(objects_path.read_text())
definitions = catalog["objects"]
for leftover in list(bpy.data.objects):
    bpy.data.objects.remove(leftover)
masters = bpy.data.collections.new("masters")
collection = bpy.data.collections.new("court")
bpy.context.scene.collection.children.link(collection)
phase("map")

materials = forge.Materials(DATA, catalog.get("root_categories"), level.materials, SimpleNamespace(
    image_mean=image_mean, new_material=new_material, paint=paint, any_region=constants.ANY_REGION))
court = forge.Court(DATA, definitions, SimpleNamespace(
    import_model=lambda path: ModelImporter().start_import(path, bones=False),
    new_object=bpy.data.objects.new, masters=masters, court=collection,
    blockers=constants.BLOCKER_MATERIAL, incorrect=constants.INCORRECT_RTGOS,
    quaternion=lambda rows: Matrix(rows).to_quaternion(), moved=moved, size=size), materials,
    forge.category_models(catalog.get("root_categories"), forge.BLOCKER_CATEGORY))
tally = court.add(level.objects, radius)
phase("import")

if tally.missing:
    print(f"Models missing from the data folder: {sorted(tally.missing)}", flush=True)
problem = tally.problem()
if problem:
    refuse(problem)

root = bpy.data.objects.new("court", None)
root.matrix_world = Matrix(forge.ROOT).to_4x4()
court.root_all(root)
bpy.context.view_layer.update()
for candidate in bpy.data.objects:
    candidate.select_set(candidate.name in collection.objects)
phase("scene")

bpy.ops.export_scene.gltf(**forge.export_options(out, draco))
phase("export")
print(f"Materials: {len(materials.made)}", flush=True)
print(tally.summary(), flush=True)
