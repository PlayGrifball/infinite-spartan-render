# Run by Blender: blender -b --python court.py -- job.json output.glb
# Exports the part of a Forge map around its court (the map's origin) as a GLB in the viewer's space: see forge.ROOT.
import importlib
import json
import os
import sys
import time
from pathlib import Path

import addon_utils
import bpy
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
definitions = json.loads(objects_path.read_text())["objects"]
for leftover in list(bpy.data.objects):
    bpy.data.objects.remove(leftover)
scene = bpy.context.scene
# Each model is imported once, into a collection that is not exported; the court's objects share its meshes
masters = bpy.data.collections.new("masters")
court = bpy.data.collections.new("court")
scene.collection.children.link(court)
phase("map")

tally = forge.Tally()
imported = {}


def sources(model):
    """The model's meshes, imported once; None when the data folder lacks its file."""
    if model not in imported:
        path = forge.model_file(DATA, model)
        meshes = None if path is None else ModelImporter().start_import(str(path), bones=False)
        for mesh in meshes or []:
            for collection in list(mesh.users_collection):
                collection.objects.unlink(mesh)
            masters.objects.link(mesh)
        # A materials step goes here: Ekur's import_materials on each mesh, with the representation's style as the
        # coating, before the meshes are shared. Until then the GLB is geometry only (see the export below).
        imported[model] = meshes
    return imported[model]


def blocker(mesh):
    return any(slot.material and slot.material.name in constants.BLOCKER_MATERIAL for slot in mesh.material_slots)


def place(item, rep, meshes):
    """One object of the map: an instance of each of its meshes, where the map puts it. How many were placed."""
    quat = Matrix(forge.basis(item.rotation_forward, item.rotation_up)).to_quaternion()
    count = 0
    for mesh in forge.parts(meshes, item.variant):
        if mesh.data is None or blocker(mesh):
            continue
        offset = Vector((mesh.location[0] * item.scale[0], mesh.location[1] * item.scale[1], mesh.location[2] * item.scale[2]))
        offset.rotate(quat)
        instance = bpy.data.objects.new(str(rep["name"]), mesh.data)  # the mesh is shared: one copy a model in the file
        instance.location = Vector(item.position) + offset
        instance.rotation_mode = "QUATERNION"
        instance.rotation_quaternion = quat
        instance.scale = item.scale
        court.objects.link(instance)
        count += 1
    return count


for item in level.objects:
    if not forge.near(item.position, radius):
        continue
    tally.objects += 1
    rep = forge.representation(definitions.get(str(item.global_id)), item.variant, item.global_id in constants.INCORRECT_RTGOS)
    if rep is None:
        continue
    model = str(rep["model"])
    meshes = sources(model)
    if meshes is None:
        tally.skipped += 1
        tally.missing.add(model)
        continue
    tally.models.add(model)
    count = place(item, rep, meshes)
    tally.instances += count
    tally.placed += 1 if count else 0
phase("import")

if tally.missing:
    print(f"Models missing from the data folder: {sorted(tally.missing)}", flush=True)
problem = tally.problem()
if problem:
    refuse(problem)

root = bpy.data.objects.new("court", None)
root.matrix_world = Matrix(forge.ROOT).to_4x4()
court.objects.link(root)
for placed in list(court.objects):
    if placed is not root:
        placed.parent = root
bpy.context.view_layer.update()
for candidate in bpy.data.objects:
    candidate.select_set(candidate.name in court.objects)
phase("scene")

# Geometry only: no materials, so no texture coordinates or vertex colours either (the materials step turns them on).
# Draco makes the file several times smaller, but a three.js GLTFLoader reads it only with a DRACOLoader set.
bpy.ops.export_scene.gltf(filepath=out, export_format="GLB", use_selection=True, export_apply=False, export_animations=False,
                          export_materials="NONE", export_texcoords=False, export_vertex_color="NONE", export_skins=False,
                          export_morph=False, export_draco_mesh_compression_enable=draco)
phase("export")
print(tally.summary(), flush=True)
