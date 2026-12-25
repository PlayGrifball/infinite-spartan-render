# The rigged GLB's pose clips and export. Takes Blender's modules as arguments so tests run without Blender.

import hashlib
import json
import math
import os
import re
import struct
import subprocess
import tempfile
from pathlib import Path

import numpy

import kept

# The Principled inputs of a material's own light
BASE_COLOUR = "Base Color"
EMISSION_COLOUR, EMISSION_STRENGTH = "Emission Color", "Emission Strength"

# Pieces the game's data does not give a permutation of their own: shoulder pads are attachments linked into their
# region's collection, and chest, wrist, hip and helmet attachments sit in the core's [ATTACHMENTS] collection. All of
# them carry the same placeholder ids, so what tells them apart is the object's name.

ITEM_ID = re.compile(r"\d{3}-\d{3}-[a-z]+-[0-9a-f]{8}")
# The name Ekur leaves a mesh it has no title for: its ids
MESH_IDS = re.compile(r"-?\d+_-?\d+_-?\d+")
ATTACHMENT_SLOTS = (("helmet", "helmet_attachment"), ("head", "helmet_attachment"), ("torso", "chest_attachment"),
                    ("spine", "chest_attachment"), ("forearm", "wrist_attachment"), ("pelvis", "hip_attachment"),
                    ("upperleg", "hip_attachment"))


def base_name(object_name):
    """An object's or material's name without the number Blender adds to a second one of that name (.001 ... .999,
    .1000). Only that suffix: a Halo name can hold a dot of its own ("Series 110.2"), so never cut at the first dot."""
    return re.sub(r"\.\d{3,}$", "", object_name)


def is_piece(object_name, wanted):
    """Whether an object is the piece `wanted` or one of Blender's copies of it ("Rectifier.001" is "Rectifier").
    Blender reads a name's own trailing ".<digits>" as its counter, so the copies of "Series 110.2" are named
    "Series 110.001", "Series 110.002", ...: those count too. Such a name could also be a copy of a "Series 110", so
    callers that can tell try the exact name first."""
    if object_name == wanted or base_name(object_name) == wanted:
        return True
    stem = re.sub(r"\.\d+$", "", wanted)
    return stem != wanted and re.fullmatch(re.escape(stem) + r"\.\d{3,}", object_name) is not None


def named_meshes(objects, wanted):
    """The objects that are the piece `wanted` and Blender's copies of it (is_piece). A dotted name's copies
    ("Series 110.001" for "Series 110.2") look like copies of the undotted piece too, so when that piece is also here
    ("Series 110"), only the exact name counts."""
    stem = re.sub(r"\.\d+$", "", wanted)
    if stem != wanted and any(x.name == stem for x in objects):
        return [x for x in objects if x.name == wanted]
    return [x for x in objects if is_piece(x.name, wanted)]


def ends_with_piece(object_name, wanted):
    """is_piece for a name with a prefix, "<region>_<piece>": the piece is any tail after an underscore."""
    return any(is_piece(object_name[i + 1:], wanted) for i, c in enumerate(object_name) if c == "_")


def named_after_region(object_name, key):
    """The piece an attachment linked into a region is: "l_shoulder_pad_Karmawall Augmentor" in l_shoulder_pad is
    "Karmawall Augmentor". None for a mesh not named so, or named only by an item id."""
    name = base_name(object_name)
    if not name.startswith(key + "_"):
        return None
    piece = name[len(key) + 1:]
    return None if ITEM_ID.fullmatch(piece) else piece


def attachment_slot(bone):
    """The armor key of an attachment by the bone it rides, or None for a bone no slot is on."""
    return next((slot for part, slot in ATTACHMENT_SLOTS if part in bone), None)


def piece_id(name):
    """A stable id for a piece that has only a name: the catalog tells pieces apart by id."""
    value = int.from_bytes(hashlib.sha256(name.encode()).digest()[:4], "big")
    return value - (1 << 32) if value >= 1 << 31 else value


def attachment_rows(objects, bone_of):
    """The catalog rows (kind, key, region, permutation, display) of a core's attachments that have a title."""
    rows = []
    for obj in objects:
        # Blender's copies (".001") are left to their original, which carries the whole name: a dotted title's copies
        # have lost part of it ("Series 110.001" for "Series 110.2")
        name, slot = obj.name, attachment_slot(bone_of(obj) or "")
        if base_name(name) == name and slot and not (ITEM_ID.fullmatch(name) or MESH_IDS.fullmatch(name)):
            rows.append({"kind": "REGION", "key": slot, "region": 0, "permutation": piece_id(name), "display": name})
    return rows


def chosen_attachments(armor, objects, bone_of):
    """The attachment meshes `armor` asks for, and the (key, name) pairs the core has no attachment for."""
    kept, missing = [], []
    slots = {slot for _, slot in ATTACHMENT_SLOTS}
    for key, wanted in armor.items():
        if key not in slots:
            continue
        # One item: its meshes carry the one name, numbered by Blender
        found = named_meshes([x for x in objects if attachment_slot(bone_of(x) or "") == key], wanted)
        kept += found
        if not found:
            missing.append((key, wanted))
    return kept, missing


def is_attachment_key(key):
    return any(key == slot for _, slot in ATTACHMENT_SLOTS)


def region_titles(entry, names):
    """The titles of the permutations a core's region entry offers."""
    asked = {str(p["name"]) for p in entry["permutations"]}
    tables = ((names.get(str(region_id)) or {}).get("permutations") or {} for region_id in entry["permutation_regions"])
    return {table[p].get("name") for table in tables for p in asked if p in table}


def donor_core(customization, names, core, region, wanted):
    """The first other core whose `region` has a permutation titled `wanted`, for a piece worn across cores."""
    offers = (theme["name"] for theme in customization["themes"] for entry in theme["regions"]
              if theme["name"] != core and str(entry["name"]) == region and wanted in region_titles(entry, names))
    return next(offers, None)


def bone_of(obj):
    """The bone an attachment rides: its mesh is wholly in that one vertex group."""
    return obj.vertex_groups[0].name if obj.vertex_groups else None


def attachment_objects(collections):
    return [x for c in collections if c.name.startswith("[ATTACHMENTS]") for x in c.objects if x.type == "MESH"]


def catalog_piece(kind, key, object_name, permutation, display):
    """The (id, name) the catalog lists a region's mesh under: its own, or for a shoulder pad (which has neither) those
    its object name gives."""
    attached = None if display or kind != "REGION" else named_after_region(object_name, key)
    return (piece_id(attached), attached) if attached else (permutation, display)


def borrow_helmet(data, collection, wanted, core, customization, names, cached_import, blender, run):
    """A helmet worn across cores: its mesh taken from a core that has it and hung on our rig, or None when no core has
    it. `cached_import(core, cache)` is where a core's import is saved; `customization` and `names` are the game's files."""
    donor = donor_core(json.loads(customization.read_text()), json.loads(names.read_text()), core, "helmet", wanted)
    if donor is None:
        return None
    cache = os.environ.get("ISR_IMPORT_CACHE") or tempfile.mkdtemp(prefix="isr-donor-")
    piece = borrow_object(data, saved_import(cached_import(donor, cache), donor, cache, blender, run), f"helmet_{wanted}", collection)
    if piece:
        print("BORROWED", wanted, "from", donor, flush=True)
    return piece


def saved_import(saved, core, cache, blender, run):
    """`saved`, the import of another core in `cache`, made first when there is none: by its own Blender (`blender` runs
    the render script), since this one holds our core."""
    if not saved.exists():
        folder = Path(tempfile.mkdtemp(prefix="isr-warm-"))
        request = folder / "loadout.json"
        request.write_text(json.dumps({"Core": core, "Output": "warm"}))
        command = [*blender, "--", str(request), str(folder / "warm")]
        done = run(command, env={**os.environ, "ISR_IMPORT_CACHE": str(cache)}, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        # Its output is passed on marked as its own, so its phases are not read as this render's
        for line in done.stdout.splitlines():
            print("DONOR", line.replace("ISR_PHASE", "PHASE"), flush=True)
        done.check_returncode()
    os.utime(saved)
    return saved


def borrow_object(data, blend, name, collection):
    """The mesh called `name` in the saved import `blend`, appended into `collection` and hung on our rig, wearing our
    materials where we have them; None when the import has no such mesh. `data` is bpy.data."""
    rigs = [x for x in data.objects if x.type == "ARMATURE"]
    with data.libraries.load(str(blend), link=False) as (there, here):
        here.objects = [n for n in there.objects if base_name(n) == name][:1]
    if not here.objects:
        return None
    piece = here.objects[0]
    collection.objects.link(piece)
    # Both cores are the one rig at the one scale, so its own transforms stay (its world matrix is not computed yet)
    if piece.parent:
        piece.parent = rigs[0]
    for modifier in piece.modifiers:
        if modifier.type == "ARMATURE":
            modifier.object = rigs[0]
    for slot in piece.material_slots:
        ours = data.materials.get(base_name(slot.material.name)) if slot.material else None
        if ours:
            slot.material = ours
    # The donor's rig came along with its mesh
    for extra in [x for x in data.objects if x.type == "ARMATURE" and x not in rigs]:
        data.objects.remove(extra, do_unlink=True)
    return piece


def find_stance(data, stance_id):
    return next(iter(sorted((Path(data) / "stances").glob(f"anim_{stance_id}_*.ekuranim"))), None)

# The frames a second the game's animations are played at; Blender's own default is 24.
FRAME_RATE = 30

def set_frame_rate(scene):
    scene.render.fps, scene.render.fps_base = FRAME_RATE, 1

def read_clip(anim_data, anim_import, armature, path, name, still=False):
    # still: only the first frame, all a picture needs (every frame is keyed on every bone, which takes a while)
    clip = anim_data.AnimationData()
    with open(path, "rb") as fh:
        clip.read(fh)
    if still:
        clip.frames, clip.total_frames = clip.frames[:1], 1
    return anim_import.import_animation(armature, clip, name)

def add_pose_clips(armature, clips, load, posed=None):
    # One NLA track per pose, so the glTF exporter writes each as its own animation; the rig is left at rest.
    # posed(name) runs while that pose is the rig's action, to key what follows it (a held weapon) into the same clip.
    animation = armature.animation_data_create()
    for name, path in clips:
        action = load(path, name)
        if posed:
            posed(name)
        track = animation.nla_tracks.new()
        track.name = name
        track.strips.new(name, 1, action)
        animation.action = None
    rest_pose(armature.pose.bones)


def rest_pose(bones):
    """Every pose bone back at rest."""
    for bone in bones:
        bone.location = (0, 0, 0)
        bone.rotation_quaternion = (1, 0, 0, 0)
        bone.rotation_euler = (0, 0, 0)
        bone.rotation_axis_angle = (0, 0, 1, 0)
        bone.scale = (1, 1, 1)

def show_armature_modifiers(objects):
    for obj in objects:
        for modifier in obj.modifiers:
            if modifier.type == "ARMATURE":
                modifier.show_viewport = True

def remove_all_but(objects, kept, batch_remove):
    # The exporter evaluates the whole scene for every frame of every clip, and an imported core brings thousands of
    # marker empties: with them gone an animated model exports in a third of the time. In one batch (bpy.data.batch_remove):
    # removed one by one they took 15 s.
    keep = {id(x) for x in kept}
    batch_remove([x for x in objects if id(x) not in keep])

def export_glb(gltf_export, path, objects, armature, **options):
    # options: more of the exporter's, for the light model (blender/lite.py); the model itself is exported with none
    for obj in objects:
        obj.select_set(True)
    armature.select_set(True)
    gltf_export(
        filepath=path,
        export_format="GLB",
        use_selection=True,
        export_apply=True,
        export_skins=True,
        export_animations=True,
        export_animation_mode="NLA_TRACKS",
        # Keys start at frame 1: without this a looping clip holds its first pose a frame longer
        export_anim_slide_to_zero=True,
        # While a clip's bones are sampled the meshes are hidden, so they are not deformed on every frame
        export_optimize_disable_viewport=True,
        # A weapon's visibility clip is one constant key; the exporter drops constant object channels unless told to keep them.
        export_optimize_animation_keep_anim_object=True,
        export_image_format="JPEG",
        # The exporter has one format for every picture: at 85, a normal map's JPEG blocks shaded as lumps up close
        export_jpeg_quality=95,
        # The tangents the normal maps were baked with (MikkTSpace): a viewer that works its own out bends their light
        export_tangents=True,
        **options,
    )


def texture_size(full):
    # 24 parts x 4 maps at 1024 is ~500 MB on the GPU, which kills a phone's tab.
    return 2048 if full else 512


def other_framing(framing):
    """The picture of the same pose a body picture also draws, and the reverse: one Blender run draws both."""
    return "body" if framing == "head" else "head"


MORE_PICTURES = ("body", "head", "neutral-body", "neutral-head")
# What a model's run can write besides the model: its light model (blender/lite.py)
MORE_MODELS = ("lite",)


def parse_more_pictures(args):
    """The more files a run writes, from its name=path arguments: {name: path}, names from MORE_PICTURES (a picture's
    run) and MORE_MODELS (a model's)."""
    more = {}
    for arg in args:
        name, sep, path = arg.partition("=")
        if sep and path and name in MORE_PICTURES + MORE_MODELS:
            more[name] = path
    return more


def more_pictures(more, framing, armed):
    """The order a run draws its more pictures in, as (framing, path, pose): the same pose's other framing, then - for
    an armed picture (a stance or a weapon) - the neutral pose's body and head, which an unarmed picture's run draws
    as its own pose."""
    pictures = []
    other = other_framing(framing)
    if other in more:
        pictures.append((other, more[other], "same"))
    if armed:
        pictures += [(which, more[f"neutral-{which}"], "neutral") for which in ("body", "head") if f"neutral-{which}" in more]
    return pictures


STARTUP_OBJECTS = (("Camera", "CAMERA"), ("Light", "LIGHT"))


def remove_startup_camera_and_lights(objects, batch_remove):
    """Removes Blender's startup camera and lamp before a picture sets up its own; a light or camera an import brought
    stays."""
    batch_remove([x for x in objects if (x.name, x.type) in STARTUP_OBJECTS])


# The lamp of Blender 5.0's startup scene, which lit every picture before the pictures had one of their own: a 1000 W
# point light of radius 0.1 m, up and to the front-right of the Spartan. Kept so the pictures look as they always have.
FILL_LAMP = {"location": (4.076245307922363, 1.0054539442062378, 5.903861999511719), "energy": 1000.0, "radius": 0.10000000149011612}


def set_fill_lamp(obj):
    """Makes `obj`, a new point light, the pictures' fill lamp (FILL_LAMP), with the startup lamp's other render
    settings as Blender 5.0 has them (read from its startup scene), so a release with other defaults keeps the look."""
    obj.location = FILL_LAMP["location"]
    obj.visible_camera = False
    obj.visible_diffuse = obj.visible_glossy = obj.visible_shadow = obj.visible_transmission = obj.visible_volume_scatter = True
    light = obj.data
    light.energy = FILL_LAMP["energy"]
    light.color = (1.0, 1.0, 1.0)
    light.shadow_soft_size = FILL_LAMP["radius"]
    light.use_shadow = True
    light.use_soft_falloff = True
    light.specular_factor = light.diffuse_factor = light.volume_factor = 1.0
    light.exposure = 0.0
    light.use_temperature = False
    light.normalize = True
    light.cycles.max_bounces = 1024
    light.cycles.use_multiple_importance_sampling = True
    light.cycles.is_caustics_light = False


def cpu_limit(cpu_max):
    """The CPUs a cgroup v2 `cpu.max` ("<quota> <period>", or "max <period>") allows, at least 1; None when unlimited or
    unreadable; a part of a CPU counts as one. Cycles starts a thread per host CPU: above the limit they are throttled,
    and a body render took 49 s with 16 threads on 4 CPUs, 38 s with 4 - the same pixels."""
    try:
        quota, period = cpu_max.split()
        return None if quota == "max" else max(1, math.ceil(int(quota) / int(period)))
    except (AttributeError, ValueError, ZeroDivisionError):
        return None


def read_cpu_limit(path):
    """cpu_limit of the file at `path`: None when it is missing or cannot be read, so the threads stay automatic."""
    try:
        return cpu_limit(Path(path).read_text())
    except OSError:
        return None


def limit_threads(render, cpus):
    """Cycles' threads (bakes and renders) fixed to the container's CPUs, left automatic when there is no limit."""
    if cpus:
        render.threads_mode = "FIXED"
        render.threads = cpus


def with_threads(environment, cpus):
    """The environment for the Node steps: as many pictures encoded at once as the container has CPUs. Node's own pool, which
    its picture library works in, has four threads whatever the machine."""
    return {**environment, "UV_THREADPOOL_SIZE": str(min(cpus or os.cpu_count() or 4, 16))}


def has_light(rgba):
    return any(any(rgba[channel::4]) for channel in range(3))


# A weapon's model origin is its grip; the game's rig moves this bone to where the right hand holds it.
WEAPON_BONE = "b_r_grip"
# A held weapon's right_hand_spartan marker sits on the Spartan model's primary_weapon marker, which is on that bone
# (spartan_armor): position in Halo units, rotation x, y, z, w as Halo stores it.
SPARTAN_WEAPON_MARKER = ((-0.004, 0.004, -0.001), (-0.02, 0.029, 0.769, 0.638))
# The weapon markers that meet it, best first.
WEAPON_HAND_MARKERS = ("right_hand_spartan", "right_hand")
# Metres per Halo unit, as Ekur imports models.
UNIT = 3.048


def key_clip(obj, name, shown, new_action, full=None):
    # The object as it is now, as one NLA track named like the rig's clip, so the exporter merges them; scaled to nothing
    # when not shown. It is left at its full size (an earlier clip's keys may have written another scale to it).
    animation = obj.animation_data_create()
    scale = tuple(full) if full is not None else tuple(obj.scale)
    animation.action = new_action(f"{obj.name}-{name}")
    if not shown:
        obj.scale = (0, 0, 0)
    for path in ("location", "rotation_quaternion", "scale"):
        obj.keyframe_insert(data_path=path, frame=1)
    track = animation.nla_tracks.new()
    track.name = name
    track.strips.new(name, 1, animation.action)
    animation.action = None
    obj.scale = scale


def mute_clips(objects, mute):
    # A baked object must be at its full size: its clips are muted while it bakes
    for obj in objects:
        for track in obj.animation_data.nla_tracks if obj.animation_data else ():
            track.mute = mute


def apply_materials(slots, data, mo, read_material, done, missing, problems, unknown=None):
    # Ekur's material import of the selected objects, one material at a time: its own operator stops at the first missing JSON.
    for slot in slots:
        if slot.material and slot.material.node_tree:
            _apply_material(slot, Path(data), mo, read_material, done, missing, problems, unknown)


def _apply_material(slot, data, mo, read_material, done, missing, problems, unknown):
    name = base_name(slot.name)
    if name in done or name in missing:
        return
    path = data / "materials" / f"{name}.json"
    if not path.exists():
        missing.add(name)
        if re.fullmatch(r"-?\d+", name):
            problems.append(f"material {name}: no JSON in the data folder")
        return
    mo.remove_nodes(slot.material.node_tree)
    material = read_material(path)
    done.add(name)
    if material is None:
        problems.append(f"material {name}: unreadable JSON")
        return
    # Ekur's dump has no shader for these (plasma blades, holograms): Ekur builds nothing, so the caller draws them
    if unknown is not None and material.get("shader_type") == "Unknown":
        unknown.add(name)
    try:
        mo.run_material(material, slot.material.node_tree)
    except Exception as e:
        problems.append(f"material {name}: {e!r}"[:200])


# A weapon model has a permutation per region for each build; the standard build is every region's "Default" permutation.
DEFAULT_PERMUTATION = 1120495519


def weapon_entry(weapons_file, name):
    return next((w for w in json.loads(Path(weapons_file).read_text()) if w["name"] == name), None)


def weapon_model(weapons_file, data, name):
    entry = weapon_entry(weapons_file, name)
    model = Path(data) / "models" / f"{entry['model']}.ekur" if entry else None
    return model if model and model.exists() else None


def keep_default_build(meshes, permutation_of, remove, link):
    chosen = [x for x in meshes if permutation_of(x) == DEFAULT_PERMUTATION] or list(meshes)
    for x in meshes:
        if x not in chosen:
            remove(x)
        elif not x.users_collection:
            link(x)
    return chosen


def weapon_rests(objects):
    # Each part's transform as imported, which placing it in the hand builds on. Its own (matrix_basis: it has no
    # parent yet), not matrix_world: Ekur sets the 3.048 scale on the object, and the world matrix only shows it once
    # the view layer updates.
    return {x: x.matrix_basis.copy() for x in objects}


def hashed_defaults(objects, permutation_of, region_of):
    # The default pieces of a collection whose pieces have only hashed names: the permutation with pieces for the most
    # regions (the base body; a kit's permutation may have only one), then for any region it lacks, that region's first.
    regions = {}
    for x in objects:
        regions.setdefault(permutation_of(x), set()).add(region_of(x))
    first = {permutation_of(x): i for i, x in reversed(list(enumerate(sorted(objects, key=lambda o: o.name))))}
    best = max(regions, key=lambda p: (len(regions[p]), -first[p]))
    chosen = [x for x in objects if permutation_of(x) == best]
    for x in sorted(objects, key=lambda o: o.name):
        if region_of(x) not in {region_of(c) for c in chosen}:
            chosen.append(x)
    return chosen


def regions_without_mesh(regions, kept, region_of):
    # The regions nothing kept covers: a Spartan missing a piece (a neck, a forearm) is not rendered
    return sorted(set(regions) - {region_of(x) for x in kept})


BODY_LIMBS = ("leftArm", "rightArm", "leftLeg", "rightLeg")


def body_overrides(bodies, core, body_type, limbs):
    # The pieces a body type and prosthetics put in place of the core's base body (Medium, no prosthetics), from the core's
    # theme in bodies.json: region id to permutation id, 0 for a region that shows nothing. In the game's order, the body
    # type then each limb, so a prosthetic wins a region the body type also names. An option the core lacks changes nothing.
    entry = next((e for e in bodies if e.get("core") == core), None)
    if entry is None:
        return {}
    chosen = [(entry.get("bodyTypes") or {}, body_type)] + [(entry.get(limb) or {}, (limbs or {}).get(limb)) for limb in BODY_LIMBS]
    overrides = {}
    for options, choice in chosen:
        for region, permutation in options.get(choice or "", []):
            overrides[int(region)] = int(permutation)
    return overrides


def body_pieces(objects, overrides, region_of, permutation_of):
    # The meshes the overrides name; the regions they replace (a piece found, or emptied by permutation 0); and the
    # overrides with no mesh in the data, which leave the base piece in place (as Ekur's own vanity import does).
    pieces = []
    for x in objects:
        if overrides.get(region_of(x)) not in (None, 0) and permutation_of(x) == overrides[region_of(x)] and x not in pieces:
            pieces.append(x)
    found = {region_of(x) for x in pieces}
    replaced = found | {r for r, p in overrides.items() if p == 0}
    missing = {r: p for r, p in overrides.items() if p != 0 and r not in found}
    return pieces, replaced, missing


def lost_to_body(meshes, wanted, replaced, region_of):
    # Whether the armor piece named 'wanted' sits in a region the body replaced (a glove under a prosthetic hand): the body
    # wins it, as in the game, instead of the render failing for a piece it cannot find
    return any(region_of(x) in replaced and ends_with_piece(x.name, wanted) for x in meshes)


def missing_pieces(collections, kept, hashed, region_of, key_of, replaced=()):
    # Every slot must end with a piece. A named [REGION] collection is one slot (its pieces' region ids vary; a kit part
    # from a [KIT] collection fills it too); a hashed one is several body regions, each needing its own piece. A region
    # the body replaced (a prosthetic that empties it) is filled as the body wants it.
    replaced = set(replaced)
    kept_regions = {region_of(x) for x in kept} | replaced
    empty = []
    for col in collections:
        meshes = [x for x in col.objects if x.type == "MESH"] if col.name.startswith("[REGION]") else []
        if not meshes:
            continue
        if all(hashed(x.name) for x in meshes):
            regions = {region_of(x) for x in meshes} - replaced
            empty += [f"{key_of(col)}/{r}" for r in regions_without_mesh(regions, kept, region_of)]
        elif not any(x in kept for x in meshes) and not {region_of(x) for x in meshes} & kept_regions:
            empty.append(key_of(col))
    return sorted(empty)


def select_only(objects, chosen):
    for x in objects:
        x.select_set(False)
    for x in chosen:
        x.select_set(True)


def hand_matrix(armature, matrix, offset):
    # Where a held weapon's origin goes in the current pose: the grip bone, moved by the weapon's offset from it
    location, rotation, _ = (armature.matrix_world @ armature.pose.bones[WEAPON_BONE].matrix).decompose()
    return matrix.LocRotScale(location, rotation, (1, 1, 1)) @ offset


def own_materials(objects, others):
    # Ekur reuses a material by name, so a weapon can share one with the armor: give the weapon its own copy to coat.
    theirs = {id(s.material) for o in others for s in o.material_slots if s.material}
    for obj in objects:
        for slot in obj.material_slots:
            if slot.material and id(slot.material) in theirs:
                slot.material = slot.material.copy()


def skeleton_state(armature, bones, base):
    """What our own clips are keyed from, as plain values: the armature's name (a clip's slot is named after it) and
    place; each bone's parent, rest matrix, inherit flags and pose constraints; and the neutral pose (bone name to
    matrix_basis)."""
    def flat(matrix):
        return [[float(x) for x in row] for row in matrix]

    constraints = {b.name: [c.type for c in b.constraints] for b in armature.pose.bones}
    return {"armature": [armature.name, flat(armature.matrix_world)],
            "bones": [[b.name, b.parent.name if b.parent else None, flat(b.matrix_local),
                       [b.use_inherit_rotation, b.inherit_scale, b.use_local_location, b.use_connect], constraints.get(b.name, [])] for b in bones],
            "base": {name: flat(matrix) for name, matrix in sorted(base.items())}}


def own_clip_file(cache, scripts, name, state, version):
    """Where an own clip keyed from this skeleton state is kept: a .blend of its action, under the bake cache; version
    is the Blender and data (tool_version), as for bakes."""
    folder = bake_key(Path(cache) / "clips", scripts, "clip", [name, state, version])
    return folder.with_name(folder.name + ".blend")


def cached_or_keyed(path, load, key, write):
    """An own clip loaded from path, or keyed (and written there) when there is none or it cannot be loaded."""
    if path is not None and path.exists():
        try:
            return load(path)
        except (OSError, RuntimeError, IndexError, ValueError) as e:
            print("CLIP CACHE UNREADABLE", path, e, flush=True)
    action = key()
    if path is not None:
        write(action)
    return action


def keyed_rig_state(bones, identity):
    """The rig as keying an own clip leaves it: quaternion bones, every one at rest (identity)."""
    for bone in bones:
        bone.rotation_mode = "QUATERNION"
        bone.matrix_basis = identity


def bake_key(cache, scripts, kind, parts):
    # Baked textures depend on what is baked and on the scripts that built its materials, not on the stance.
    digest = hashlib.sha256()
    for script in scripts:
        digest.update(Path(script).read_bytes())
    digest.update(json.dumps([kind, parts], sort_keys=True).encode())
    return Path(cache) / digest.hexdigest()[:32]


def box(points, margin=0.015):
    """The bounding box of `points` (x, y, z), grown by `margin` on every side: ((lo, hi), (lo, hi), (lo, hi))."""
    return tuple((min(p[i] for p in points) - margin, max(p[i] for p in points) + margin) for i in range(3))


def inside_any(point, boxes):
    return any(all(b[i][0] <= point[i] <= b[i][1] for i in range(3)) for b in boxes)


def uncovered_share(points, boxes):
    """How much of `points` lies outside every box: a kit mesh's share that no piece of its region covers."""
    return sum(1 for p in points if not inside_any(p, boxes)) / len(points) if points else 0


def uncovered_kits(objs, hashed, placeholder, region_of, corners_of, points_of):
    """A [REGION] collection's kit meshes to keep under the piece shown, region by region (a collection can hold more than
    one). Some cores keep part of the body in an armor region's kit mesh (the hashed "<id>_<id>_<region>" one, which is
    never the piece shown): Chimera's right knee joint is in its knee pad region's kit, and every knee pad is
    front-only, so the back of the knee was missing. A kit with geometry none of its region's pieces covers stays,
    whole (trimmed to its uncovered faces it left jagged notches beside the pad, 2026-12-08).

    Judged against all the region's pieces, not the one shown: against the one shown, the default armor would stay
    under every smaller piece and show around it; Chimera's right knee kit is 36% outside all 13 pads together. Pieces
    are judged by their box corners (`corners_of`), kits by their points (`points_of`), and a region without a kit
    costs nothing. No kit: Ekur's placeholder boxes (24 vertices, no material); no piece: a named placeholder."""
    kept = []
    for region in dict.fromkeys(map(region_of, objs)):
        mine = [x for x in objs if region_of(x) == region]
        kits = [x for x in mine if hashed(x.name) and len(x.data.vertices) > 24 and any(s.material for s in x.material_slots)]
        if not kits:
            continue
        pieces = [x for x in mine if not hashed(x.name) and not placeholder(x.name)]
        kept += kits_to_keep(pieces, kits, corners_of, points_of)
    return kept


def kits_to_keep(pieces, kits, corners_of, points_of, share=0.05):
    """The kits that hold geometry none of the pieces covers (`share` of their points or more outside every piece's box,
    built from `corners_of`): body that must stay under whatever piece is shown."""
    boxes = [box(c) for c in map(corners_of, pieces) if c]
    return [k for k in kits if boxes and uncovered_share(points_of(k), boxes) >= share]


def own_mesh(obj):
    """Give `obj` a mesh of its own when another object shares it: the bake rewrites the mesh (a bake UV layer, the plain
    material), so a shared one would hand the other piece this one's leftovers, and the per-piece cache would keep them."""
    if obj.data.users > 1:
        obj.data = obj.data.copy()


def touch_reused(files, unwrap, touch=os.utime):
    """A reused bake's files, its unwrap with its textures: the CacheDays sweep goes file by file, and an unwrap left
    untouched would be dropped and force a re-bake of textures still in use."""
    for path in [*files, unwrap]:
        touch(path)


# How much of the game's pictures may stay read in memory between two pieces' bakes, in bytes
KEPT_PICTURES = 512 * 1024 * 1024


def release_pictures(images, keep=KEPT_PICTURES):
    """Lets go of the game's pictures read for the bakes so far once they take more than `keep`: Blender keeps each one it
    has read, whole, until it ends, and a map reads hundreds. One needed again is read from its file again. A picture
    made here (baked, or changed) has no file to come back from, and stays. Returns the bytes let go of."""
    # (has_data first: asking an unread picture for its size reads it)
    read = [x for x in images if x.source == "FILE" and x.has_data and not x.is_dirty and x.packed_file is None]
    held = sum(x.size[0] * x.size[1] * (16 if x.is_float else 4) for x in read)
    if held <= keep:
        return 0
    for image in read:
        image.gl_free()
        image.buffers_free()
    return held


def bake_alone(objects, obj, bake):
    """What `bake` gives, run with every mesh but `obj` hidden from render, which it shows again after. Each bake call makes Cycles
    sync every renderable mesh and its shaders (Ekur's are large), though no pass reads another object (no light, no
    selected-to-active): the textures come out the same, in about half the time. The armature stays: it poses the
    piece."""
    hidden = [x for x in objects if x.type == "MESH" and x is not obj and not x.hide_render]
    for x in hidden:
        x.hide_render = True
    try:
        return bake()
    finally:
        for x in hidden:
            x.hide_render = False


def piece_bake_key(cache, scripts, version, core, piece, coating, visor, disable_damage, size):
    """Where one armor piece's baked textures are kept. They depend on the piece (its object, region and permutation,
    which also tell a body type's, a prosthetic's and a kit's meshes apart), the core, what colours it (the coating,
    the visor, damage) and its texture size - not on the rest of the loadout: the passes (colour, roughness, normal,
    emission, metal) read the piece's own materials and no light, so another helmet changes nothing on the chest."""
    return bake_key(cache, scripts, "piece", [version, core, piece, coating, visor, disable_damage, size])


# The off hand's grip bone, which a two-handed pose puts where the gun's foregrip belongs.
OFF_HAND_BONE = "b_l_grip"
# The weapon marker a Spartan's off hand holds.
FOREGRIP_MARKER = "left_hand_spartan"


def markers_of(model, place=None):
    # A model's markers by name: (position in metres, rotation x, y, z, w), from each one's first instance. A marker is
    # relative to its node; place(node, position, rotation) puts it in the model's space (the node's rest transform).
    out = {}
    for marker in model.markers:
        if marker.instances:
            first = marker.instances[0]
            position, rotation = tuple(first.position.vector), tuple(first.rotation.vector)
            if place:
                position, rotation = place(first.node_index, position, rotation)
            out[str(marker.name)] = (tuple(v * UNIT for v in position), tuple(rotation))
    return out


def _qmul(a, b):
    aw, ax, ay, az = a
    bw, bx, by, bz = b
    return (aw * bw - ax * bx - ay * by - az * bz, aw * bx + ax * bw + ay * bz - az * by,
            aw * by - ax * bz + ay * bw + az * bx, aw * bz + ax * by - ay * bx + az * bw)


def _rotate(q, v):
    w, x, y, z = _qmul(_qmul(q, (0.0, *v)), (q[0], -q[1], -q[2], -q[3]))
    return (x, y, z)


def _wxyz(xyzw):
    # Stored rounded, so made unit length again; an empty one is no turn
    x, y, z, w = xyzw
    n = (w * w + x * x + y * y + z * z) ** 0.5
    return (w / n, x / n, y / n, z / n) if n > 1e-9 else (1.0, 0.0, 0.0, 0.0)


def hand_marker(weapon_markers):
    # The weapon marker a Spartan's right hand holds: (position in metres, rotation x, y, z, w), at the origin when it has none.
    return next((weapon_markers[n] for n in WEAPON_HAND_MARKERS if n in weapon_markers), ((0, 0, 0), (0, 0, 0, 1)))


def hand_offset(weapon_markers):
    # Where the weapon sits relative to the grip bone: the Spartan's weapon marker, less the weapon's own hand marker.
    # Returns (translation, rotation w, x, y, z).
    position, rotation = SPARTAN_WEAPON_MARKER
    spartan_t, spartan_q = tuple(v * UNIT for v in position), _wxyz(rotation)
    hand = hand_marker(weapon_markers)
    hand_q = _wxyz(hand[1])
    q = _qmul(spartan_q, (hand_q[0], -hand_q[1], -hand_q[2], -hand_q[3]))
    moved = _rotate(q, hand[0])
    return tuple(a - b for a, b in zip(spartan_t, moved)), q


# How far the pose's off-hand grip may be from a gun's foregrip and still be holding it; further, the hold is one-handed.
TWO_HAND_REACH = 0.35
# A foregrip (or off hand) closer to the grip than this is no direction to turn by (a pistol's cupped hands).
MIN_ARM = 0.08
# A larger turn than this means the off hand is not on the foregrip, whatever the distance.
MAX_TURN_DEGREES = 60


def _sub(a, b):
    return tuple(x - y for x, y in zip(a, b))


def _unit(v):
    n = sum(x * x for x in v) ** 0.5
    return tuple(x / n for x in v)


def aim_rotation(source, target):
    # The rotation (rows of a 3x3) turning the direction of source onto that of target, about their common perpendicular.
    a, b = _unit(source), _unit(target)
    c = sum(x * y for x, y in zip(a, b))
    axis = (a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0])
    s = sum(x * x for x in axis) ** 0.5
    if s < 1e-9:
        if c > 0:
            return ((1, 0, 0), (0, 1, 0), (0, 0, 1))
        # Opposite: half a turn about any axis perpendicular to them
        other = (0, 1, 0) if abs(a[0]) > 0.9 else (1, 0, 0)
        axis = _unit((a[1] * other[2] - a[2] * other[1], a[2] * other[0] - a[0] * other[2], a[0] * other[1] - a[1] * other[0]))
        s, c = 0.0, -1.0
    else:
        axis = tuple(x / s for x in axis)
    x, y, z = axis
    t = 1 - c
    return ((t * x * x + c, t * x * y - s * z, t * x * z + s * y),
            (t * x * y + s * z, t * y * y + c, t * y * z - s * x),
            (t * x * z - s * y, t * y * z + s * x, t * z * z + c))


def _length(v):
    return sum(x * x for x in v) ** 0.5


def off_hand_turn(grip, foregrip, off_grip, reach=TWO_HAND_REACH):
    # A two-handed hold: the turn about the grip that points the gun's foregrip at the pose's off-hand grip. None when one-handed.
    arm, target = _sub(foregrip, grip), _sub(off_grip, grip)
    if _length(_sub(foregrip, off_grip)) > reach or _length(arm) < MIN_ARM or _length(target) < MIN_ARM:
        return None
    cos = sum(a * b for a, b in zip(_unit(arm), _unit(target)))
    if cos < math.cos(math.radians(MAX_TURN_DEGREES)):
        return None
    return aim_rotation(arm, target)


def both_hands(hand, pivot, off_grip, foregrip, matrix):
    # The gun turned about its own grip point (pivot) so its foregrip (in the gun's space) points at the off hand's grip.
    if foregrip is None:
        return hand
    turn = off_hand_turn(tuple(pivot), tuple(hand @ foregrip), tuple(off_grip))
    if turn is None:
        return hand
    return matrix.Translation(pivot) @ matrix(turn).to_4x4() @ matrix.Translation(-pivot) @ hand


def pose_clips(poses, weapons):
    # The clips of an all-poses model: each pose's title, stance and the weapon it holds (None for empty hands or an
    # unmapped weapon).
    by_tag = {}
    for w in weapons:
        for tag in w["tags"]:
            by_tag.setdefault(tag, w["name"])
    return [(p["pose"], p["stance"], by_tag.get(p["weaponTag"])) for p in poses]


def placing_poses(poses, placed):
    """The poses that place the weapons of a light model: each weapon's first pose (title, stance, weapon from
    pose_clips) in the list, but not a weapon in `placed` (the stance's weapon is placed by the stance)."""
    first = {}
    for pose in poses:
        if pose[2] and pose[2] not in placed:
            first.setdefault(pose[2], pose)
    return list(first.values())


# The node of a weapon in the light model is named WEAPON_NODE + the weapon's name; its extras say which weapon it is
# (a viewer's loader may rename a node, extras stay as they are)
WEAPON_NODE = "weapon:"


def mark_weapons(data, names):
    """The GLB with `extras: {"weapon": name}` on the node WEAPON_NODE + name of each weapon in `names`, and each of those nodes
    hidden: at scale 0 (a clip that shows one scales it up)."""
    doc, binary = _glb_chunks(data)
    found = False
    for node in doc.get("nodes", []):
        name = node.get("name", "")
        if name.startswith(WEAPON_NODE) and name[len(WEAPON_NODE):] in names:
            node["extras"] = {"weapon": name[len(WEAPON_NODE):]}
            node["scale"] = [0, 0, 0]
            found = True
    return _glb(doc, binary) if found else data


ENERGY_SWORD_EXTENSION = "PLAYGRIFBALL_energy_sword"
# The blade samples its palette and its reveal gradient clamped, its masks and flowing layers repeated
_CLAMPED = {"Palette", "RevealGradient"}
_REPEAT, _CLAMP = 10497, 33071


def energy_sword_materials(names, read):
    # The materials Ekur dumped as the energy sword blade, by name: {name: material JSON}. A blade without its values
    # (an older dump) is left out, for the fallback glow.
    found = {}
    for name in names:
        material = read(name)
        if material and material.get("shader_type") == "EnergySword" and material.get("energy_sword"):
            found[name] = material
    return found


def _glb_chunks(data):
    import struct

    length = struct.unpack_from("<I", data, 12)[0]
    doc = json.loads(data[20:20 + length])
    rest = 20 + length
    binary = b""
    if rest < len(data):
        blen = struct.unpack_from("<I", data, rest)[0]
        binary = data[rest + 8:rest + 8 + blen]
    return doc, binary


def _glb(doc, binary):
    import struct

    body = json.dumps(doc, separators=(",", ":")).encode()
    body += b" " * (-len(body) % 4)
    binary += b"\0" * (-len(binary) % 4)
    chunks = struct.pack("<I4s", len(body), b"JSON") + body
    if binary:
        chunks += struct.pack("<I4s", len(binary), b"BIN\0") + binary
    return struct.pack("<4sII", b"glTF", 2, 12 + len(chunks)) + chunks


class _Embedder:
    # Appends textures to a GLB being edited: each bitmap once as a PNG image, one texture per (bitmap, wrap)
    def __init__(self, doc, binary, image_bytes):
        self.doc, self.binary, self.image_bytes = doc, binary, image_bytes
        samplers = doc.setdefault("samplers", [])
        self.sampler_of = {}
        for wrap in (_REPEAT, _CLAMP):
            self.sampler_of[wrap] = len(samplers)
            samplers.append({"magFilter": 9729, "minFilter": 9987, "wrapS": wrap, "wrapT": wrap})
        self.image_of, self.texture_of = {}, {}

    def _image(self, bitmap):
        if bitmap not in self.image_of:
            png = self.image_bytes(bitmap)
            if png is None:
                return None
            self.binary += b"\0" * (-len(self.binary) % 4)
            views = self.doc.setdefault("bufferViews", [])
            views.append({"buffer": 0, "byteOffset": len(self.binary), "byteLength": len(png)})
            self.binary += png
            images = self.doc.setdefault("images", [])
            images.append({"bufferView": len(views) - 1, "mimeType": "image/jpeg" if png[:3] == b"\xff\xd8\xff" else "image/png"})
            self.image_of[bitmap] = len(images) - 1
        return self.image_of[bitmap]

    def texture(self, bitmap, wrap):
        if (bitmap, wrap) not in self.texture_of:
            image = self._image(bitmap)
            if image is None:
                return None
            textures = self.doc.setdefault("textures", [])
            textures.append({"source": image, "sampler": self.sampler_of[wrap]})
            self.texture_of[(bitmap, wrap)] = len(textures) - 1
        return self.texture_of[(bitmap, wrap)]


def add_energy_sword(data, blades, image_bytes):
    # The blade's shader is not glTF: its textures go into the GLB once each (PNG), and each blade material gets the
    # PLAYGRIFBALL_energy_sword extension with its values and those textures by slot, for a viewer to draw it.
    # blades: {material name: Ekur material JSON}; image_bytes(bitmap id) -> PNG bytes.
    if not blades:
        return data
    doc, binary = _glb_chunks(data)
    embed = _Embedder(doc, bytearray(binary), image_bytes)
    used = False
    for material in doc.get("materials", []):
        blade = blades.get(base_name(material.get("name", "")))
        if not blade:
            continue
        slots = {slot: embed.texture(bitmap, _CLAMP if slot in _CLAMPED else _REPEAT) for slot, bitmap in sorted(blade["textures"].items())}
        slots = {slot: index for slot, index in slots.items() if index is not None}
        if not slots:
            continue  # nothing to draw it with: the plain glow stays
        material.setdefault("extensions", {})[ENERGY_SWORD_EXTENSION] = {"textures": slots, "values": blade["energy_sword"]}
        used = True
    if not used:
        return data
    binary = embed.binary + b"\0" * (-len(embed.binary) % 4)
    doc["buffers"] = doc.get("buffers") or [{}]
    doc["buffers"][0]["byteLength"] = len(binary)
    if ENERGY_SWORD_EXTENSION not in doc.setdefault("extensionsUsed", []):
        doc["extensionsUsed"].append(ENERGY_SWORD_EXTENSION)
    return _glb(doc, bytes(binary))


def blade_only(slots, blades):
    # An object whose materials are all energy sword blades: it is not baked
    mats = [s.material for s in slots if s.material]
    return bool(mats) and all(base_name(m.name) in blades for m in mats)


def plain_blade_material(material):
    # A blade is not baked (its look is the viewer's shader): its material becomes a see-through glow, for any viewer
    # that does not know the extension, and keeps its name, which the extension is found by.
    nt = material.node_tree
    nt.nodes.clear()
    out_node = nt.nodes.new("ShaderNodeOutputMaterial")
    bsdf = nt.nodes.new("ShaderNodeBsdfPrincipled")
    bsdf.inputs[BASE_COLOUR].default_value = (0.0, 0.0, 0.0, 1.0)
    bsdf.inputs[EMISSION_COLOUR].default_value = (0.55, 0.8, 1.0, 1.0)
    bsdf.inputs[EMISSION_STRENGTH].default_value = 1.0
    bsdf.inputs["Alpha"].default_value = 0.6
    nt.links.new(bsdf.outputs["BSDF"], out_node.inputs["Surface"])
    material.surface_render_method = "BLENDED"


def fit_size(width, height, size):
    # A texture no larger than size on its longer side, keeping its shape
    longest = max(width, height)
    if longest <= size:
        return width, height
    return max(1, width * size // longest), max(1, height * size // longest)


def _principled(trees):
    # Every Principled BSDF in these trees and the node groups they use, each tree once: (tree, node)
    # (`seen` holds the trees too: Blender may give a dropped one's id to another)
    found, seen = [], {}

    def visit(tree):
        if id(tree) in seen:
            return
        seen[id(tree)] = tree
        for node in tree.nodes:
            if node.type == "GROUP" and getattr(node, "node_tree", None) is not None:
                visit(node.node_tree)
            elif node.type == "BSDF_PRINCIPLED":
                found.append((tree, node))

    for tree in trees:
        visit(tree)
    return found


def _into(tree, socket):
    # The links into a socket (== not is: Blender hands out a new Python object for the same socket on each access)
    return [link for link in list(tree.links) if link.to_socket == socket]


def metal_off(trees):
    # A metal's diffuse colour is black, so a colour bake of a metal part comes out black: while it bakes, every
    # Principled BSDF has Metallic 0 and no texture driving it. Returns the function that puts them back.
    saved = []
    for tree, node in _principled(trees):
        socket = node.inputs["Metallic"]
        links = _into(tree, socket)
        saved.append((tree, socket, socket.default_value, [link.from_socket for link in links]))
        for link in links:
            tree.links.remove(link)
        socket.default_value = 0.0

    def restore():
        for tree, socket, value, sources in saved:
            socket.default_value = value
            for source in sources:
                tree.links.new(source, socket)

    return restore


def _cut(tree, socket):
    # Takes away what feeds a socket; returns the function that puts it and the socket's own value back
    value, sources = socket.default_value, [link.from_socket for link in _into(tree, socket)]
    for link in _into(tree, socket):
        tree.links.remove(link)

    def back():
        for link in _into(tree, socket):
            tree.links.remove(link)
        socket.default_value = value
        for source in sources:
            tree.links.new(source, socket)

    return back


def metallic_as_emission(trees):
    # Blender bakes no metallic pass: for one EMIT bake, every Principled BSDF shows its Metallic (texture or value) as
    # its emission, at strength 1, whatever feeds its strength: in Ekur's layered shader that is how much each place
    # glows, which left the metal of all that does not glow at none. Returns the function that puts its own emission back.
    undo = []
    for tree, node in _principled(trees):
        metallic, colour, strength = node.inputs["Metallic"], node.inputs[EMISSION_COLOUR], node.inputs[EMISSION_STRENGTH]
        undo += [_cut(tree, colour), _cut(tree, strength)]
        sources = [link.from_socket for link in _into(tree, metallic)]
        if sources:
            tree.links.new(sources[0], colour)
        else:
            m = metallic.default_value
            colour.default_value = (m, m, m, 1.0)
        strength.default_value = 1.0

    def restore():
        for back in undo:
            back()

    return restore


# Of a surface's colour, what its mirror takes at specular level 1: Cycles' colour pass is what is left (measured on a
# plain grey: 0.959 at the usual level 0.5, up to roughness 0.5; 0.982 at roughness 1)
MIRROR_TAKES = 0.082


class Shown:
    """Has every Principled BSDF of these trees give off one of what it is baked for, chosen by `show`: `colour`, `rough`,
    `metal`, `surface` (occlusion, roughness and metal as red, green and blue) or `glow`, as Cycles bakes it: less by how much
    shows through it (all but `rough`, a mean over what reflects) and, its colour, by what its mirror takes.

    All of `names` are wired in at once, each times a number that is 1 for the one shown: another is shown by changing
    numbers, where wiring each in turn is a new shader for the graphics driver to make. `back` puts the trees back."""

    # (by name: Blender lists sockets that cannot be asked for)
    READ = (BASE_COLOUR, "Roughness", "Metallic", "Specular IOR Level", "Alpha", EMISSION_COLOUR, EMISSION_STRENGTH)

    def __init__(self, trees, names):
        self.numbers, self.undo = {name: [] for name in names}, []
        for tree, node in _principled(trees):
            self._wire(tree, node, names)

    def show(self, name):
        for other, numbers in self.numbers.items():
            for number in numbers:
                number.outputs[0].default_value = float(other == name)

    def back(self):
        for back in reversed(self.undo):
            back()
        self.undo = []

    def _wire(self, tree, node, names):
        made = []

        def math(operation, *terms, kind="ShaderNodeMath"):
            made.append(_node(tree, kind, operation, *terms))
            return made[-1].outputs[0]

        given = {name: _given(tree, node.inputs[name]) for name in self.READ}
        alpha, last = given["Alpha"], None
        for name in names:
            number = tree.nodes.new("ShaderNodeValue")
            made.append(number)
            self.numbers[name].append(number)
            weight = number.outputs[0]
            if name != "rough" and alpha != 1:
                weight = math("MULTIPLY", weight, alpha)
            if name == "colour":
                weight = math("MULTIPLY", weight, math("MULTIPLY_ADD", given["Specular IOR Level"], -MIRROR_TAKES, 1.0))
            if name == "glow":
                weight = math("MULTIPLY", weight, given[EMISSION_STRENGTH])
            shown = math(None, *self._looks(tree, given, name, math), kind="ShaderNodeCombineColor") if name not in ("colour", "glow") else given[BASE_COLOUR if name == "colour" else EMISSION_COLOUR]
            part = _scaled(tree, made, shown, weight)
            last = part if last is None else math("ADD", last, part, kind="ShaderNodeVectorMath")
        colour, strength, opaque = node.inputs[EMISSION_COLOUR], node.inputs[EMISSION_STRENGTH], node.inputs["Alpha"]
        self.undo += [_removing(tree, made), _cut(tree, colour), _cut(tree, strength), _cut(tree, opaque)]
        strength.default_value = opaque.default_value = 1.0
        tree.links.new(last, colour)

    @staticmethod
    def _looks(tree, given, name, math):
        """The red, green and blue of a pass that is no colour of its own."""
        if name != "surface":
            return (given["Roughness" if name == "rough" else "Metallic"],) * 3
        wear = _wear(tree)
        occlusion = 1.0 if wear is None else math(None, wear, kind="ShaderNodeSeparateColor")
        return occlusion, given["Roughness"], given["Metallic"]


def see_through(tree):
    """Whether a Principled BSDF of this tree lets something show through it, by its own value or by a picture given from
    outside its group (a decal's; Ekur's armour works its own out, and is whole)."""
    for inner, node in _principled([tree]):
        alpha = _given(inner, node.inputs["Alpha"])
        source = next((link.from_node for link in _into(inner, node.inputs["Alpha"])), None)
        if (source is None and alpha != 1) or getattr(source, "type", None) in ("GROUP_INPUT", "TEX_IMAGE"):
            return True
    return False


def _given(tree, socket):
    """What a socket is given: the socket linked into it, or its own value."""
    links = _into(tree, socket)
    return links[0].from_socket if links else getattr(socket, "default_value", None)


def _feed(tree, socket, term):
    """Gives a socket a value (a number, or a colour's) or what another socket has."""
    if isinstance(term, (int, float)) or (hasattr(term, "__len__") and not hasattr(term, "default_value")):
        # (a colour's four into a vector's three)
        socket.default_value = term if isinstance(term, (int, float)) else tuple(term)[:len(socket.default_value)]
    else:
        tree.links.new(term, socket)


def _node(tree, kind, operation, *terms):
    """A new node of these terms, in the order of its inputs."""
    node = tree.nodes.new(kind)
    if operation:
        node.operation = operation
    for socket, term in zip(node.inputs, terms):
        _feed(tree, socket, term)
    return node


def _scaled(tree, made, colour, weight):
    """A colour times a number."""
    node = tree.nodes.new("ShaderNodeVectorMath")
    node.operation = "SCALE"
    made.append(node)
    _feed(tree, node.inputs[0], colour)
    _feed(tree, node.inputs["Scale"], weight)
    return node.outputs[0]


def _removing(tree, nodes):
    def remove():
        for node in nodes:
            tree.nodes.remove(node)

    return remove


def surface_as_emission(trees):
    """For one EMIT bake, every Principled BSDF of a court's materials shows as its emission, at strength 1 whatever feeds
    that: red the occlusion of its wear picture (the "ASG Texture" its group is given; none without one), green its
    roughness, blue its metal. Returns the function that puts all of it back."""
    undo = [_show_surface(tree, node) for tree, node in _principled(trees)]

    def restore():
        for back in undo:
            back()

    return restore


def _show_surface(tree, node):
    """surface_as_emission for one Principled BSDF."""
    colour, strength = node.inputs[EMISSION_COLOUR], node.inputs[EMISSION_STRENGTH]
    fed = [(link, socket, link.from_socket) for socket in (colour, strength) for link in _into(tree, socket)]
    value = strength.default_value
    sources = [source for _, _, source in fed]
    targets = [socket for _, socket, _ in fed]
    for link, _, _ in fed:
        tree.links.remove(link)
    strength.default_value = 1.0
    made = [tree.nodes.new("ShaderNodeCombineColor")]
    shown = made[0].inputs
    shown["Red"].default_value = 1.0
    wear = _wear(tree)
    if wear is not None:
        made.append(tree.nodes.new("ShaderNodeSeparateColor"))
        tree.links.new(wear, made[1].inputs["Color"])
        tree.links.new(made[1].outputs["Red"], shown["Red"])
    for channel, name in (("Green", "Roughness"), ("Blue", "Metallic")):
        shown[channel].default_value = node.inputs[name].default_value
        for link in _into(tree, node.inputs[name]):
            tree.links.new(link.from_socket, shown[channel])
    tree.links.new(made[0].outputs["Color"], colour)

    def back():
        for extra in made:
            tree.nodes.remove(extra)
        strength.default_value = value
        for source, socket in zip(sources, targets):
            tree.links.new(source, socket)

    return back


def _wear(tree):
    """The wear picture a group of Ekur's layered shader is given, as its own nodes read it; None in another tree."""
    given = [out for source in tree.nodes if source.type == "GROUP_INPUT" for out in source.outputs]
    return next((out for out in given if out.name == "ASG Texture"), None)


def occlusion_off(trees):
    """While colours are baked, Ekur's layered shaders among these trees do not darken them by their wear picture's
    occlusion. Returns the function that puts its amount back."""
    amounts = [node.inputs["AO Amount"] for tree in trees for node in tree.nodes if node.type == "GROUP" and "AO Amount" in node.inputs]
    before = [amount.default_value for amount in amounts]
    for amount in amounts:
        amount.default_value = 0.0

    def restore():
        for amount, value in zip(amounts, before):
            amount.default_value = value

    return restore


def uvs_bytes(uvs):
    # A UV layer's data (foreach_get) as little-endian floats, to cache with the textures baked through it
    flat = [0.0] * (len(uvs) * 2)
    uvs.foreach_get("uv", flat)
    return struct.pack(f"<{len(flat)}f", *flat)


def load_uvs(uvs, data):
    # Puts cached UVs back (foreach_set); False, leaving the layer alone, when they are not this mesh's
    count = len(uvs) * 2
    if len(data) != count * 4 or not count:
        return False
    uvs.foreach_set("uv", list(struct.unpack(f"<{count}f", data)))
    return True


def read_through(tree, texture, uv_map):
    # A texture node read through the UV layer `uv_map` (a UV Map node into its Vector), not the active one: the glTF
    # exporter then gives its texture that layer's TEXCOORD set ("Fixed": io_scene_gltf2 blender/exp/material/
    # texture_info.py), where a texture without one takes the active render layer's, the game's UV0 once that is kept too
    uv = tree.nodes.new("ShaderNodeUVMap")
    uv.uv_map = uv_map
    tree.links.new(uv.outputs["UV"], texture.inputs["Vector"])
    return uv


def keep_only_uv(layers, name, also=None):
    # The export carries the bake unwrap, which the baked textures are read through, and `also` (a name, or several:
    # the game's UV0, and a Forge object's UV1, which the coating is read through: coating.py) when given. Blender lists
    # its own edit-mode data (.uv_select_vert, ...) among the layers; that is not a UV map and stays. A removal shifts
    # the layers after it, so each one is looked up afresh. The layers kept stay in their order.
    kept = {name, *((also,) if isinstance(also, str) else (also or ()))}
    while extra := next((x for x in layers if x.name not in kept and not x.name.startswith(".")), None):
        layers.remove(extra)
    layers.get(name).active_render = True


def coating_picture(bpy, name, size, folder, jpeg, srgb=False):
    """An Ekur picture (by name) for a GLB's coating (coating.py), no larger than `size`, as a PNG or (`jpeg`) a JPEG:
    read from its file, as Ekur loaded it, and written to `folder`; one stored `srgb`-encoded is made linear, as the
    extension's pictures all are. None for one without a file."""
    image = bpy.data.images.get(name)
    path = Path(bpy.path.abspath(image.filepath)) if image is not None and image.filepath else None
    if path is None or not path.is_file():
        print(f"ISR_COATING_MISSING {name}", flush=True)
        return None
    return scaled_picture(bpy, path, size, folder, jpeg, name, srgb)


def made_linear(pixels):
    """Colours stored sRGB-encoded as the linear ones they stand for: RGBA texels (a numpy array), their alpha left."""
    colours = pixels[..., :3]
    low = colours <= 0.04045
    pixels[..., :3] = low * (colours / 12.92) + ~low * ((colours + 0.055) / 1.055) ** 2.4
    return pixels


def scaled_picture(bpy, path, size, folder, jpeg=False, name=None, srgb=False):
    """A picture file's bytes, no larger than `size`, as a PNG or (`jpeg`) a JPEG: as it is when it already fits as a
    PNG, else scaled and written to `folder` (named after `name`, or the file). One stored `srgb`-encoded is made linear
    before it is scaled, as the game's sampler does before it blends its texels. Kept between runs (kept.py)."""
    return kept.of(path, ["scaled", size, jpeg, srgb], lambda: _scale_picture(bpy, Path(path), size, folder, jpeg, name or Path(path).stem, srgb))


def _scale_picture(bpy, path, size, folder, jpeg, name, srgb):
    img = bpy.data.images.load(str(path), check_existing=False)
    try:
        w, h = img.size
        fit = fit_size(w, h, size)
        if fit == (w, h) and path.suffix.lower() == ".png" and not jpeg and not srgb:
            return path.read_bytes()
        if srgb:
            img.colorspace_settings.name = "Non-Color"
            texels = numpy.empty(len(img.pixels), dtype=numpy.float32)
            img.pixels.foreach_get(texels)
            img.pixels.foreach_set(made_linear(texels.reshape(-1, 4)).ravel())
        if fit != (w, h):
            img.scale(*fit)
        scaled = Path(folder) / f"coating-{re.sub(r'[^A-Za-z0-9._-]+', '-', name)}-{size}.{'jpg' if jpeg else 'png'}"
        img.filepath_raw = str(scaled)
        img.file_format = "JPEG" if jpeg else "PNG"
        img.save(quality=95)
        return scaled.read_bytes()
    finally:
        bpy.data.images.remove(img)


def part_texture_size(size, weapon, extent, body_height):
    # A weapon part is small on screen: half the texture size keeps a model with several weapons light. One at least
    # half a Spartan's height (the gravity hammer) keeps the full size.
    if not weapon or (body_height > 0 and extent >= body_height / 2):
        return size
    return size // 2


def bake_layer(layers, name):
    # The UV layer a part is baked into and exported with, made active for the bake; the game's layer stays the render
    # layer, which the part's materials read
    layer = layers.get(name) or layers.new(name=name)
    layers.active = layer
    return layer


def extent(points):
    # The longest side of the points' bounding box
    if not points:
        return 0.0
    return max(max(p[i] for p in points) - min(p[i] for p in points) for i in range(3))


def unwrap_file(color):
    # The cached unwrap beside a part's cached colour texture
    return color.with_name(color.name.replace("_color.png", "_uv.bin"))


def read_unwrap(path, uvs):
    return path.exists() and load_uvs(uvs, path.read_bytes())


def write_unwrap(path, uvs):
    part = path.with_name(f"{path.name}.{os.getpid()}.part")
    part.write_bytes(uvs_bytes(uvs))
    os.replace(part, path)


def smart_unwrap(ops):
    # A fresh unwrap of the whole part (bpy.ops, the part active), islands apart, into the active UV layer
    ops.object.mode_set(mode="EDIT")
    try:
        ops.mesh.select_all(action="SELECT")
        ops.uv.smart_project(angle_limit=math.radians(66), island_margin=0, scale_to_bounds=False)
        # Packed again with one margin for the whole square: a dense weapon has thousands of islands
        ops.uv.pack_islands(rotate=True, margin_method="FRACTION", margin=0.003, shape_method="AABB")
    finally:
        # Out of edit mode even on a failure: the welded copy is removed next, and removing it mid-edit can crash
        # Blender
        ops.object.mode_set(mode="OBJECT")


def same_corners(a, b, eps=1e-4):
    # Whether two meshes' face corners (their vertex positions, in loop order) are the same: a welded copy's UVs then
    # belong to the part corner by corner
    return len(a) == len(b) and all(abs(p - q) <= eps for u, v in zip(a, b) for p, q in zip(u, v))


def weld(points, faces, digits=5):
    # The game's meshes are split nearly face by face: a copy whose faces share vertices by position, every face kept
    # and in order, so its corners match the part's one for one. A face that would collapse keeps its own vertices.
    verts, index = [], {}

    def vertex(p, shared=True):
        key = tuple(round(c, digits) for c in p)
        if shared and key in index:
            return index[key]
        verts.append(tuple(p))
        if shared:
            index[key] = len(verts) - 1
        return len(verts) - 1

    welded = []
    for face in faces:
        shared = tuple(vertex(points[i]) for i in face)
        welded.append(shared if len(set(shared)) == len(shared) else tuple(vertex(points[i], shared=False) for i in face))
    return verts, welded


def corners(mesh):
    # A mesh's face corners as vertex positions, in loop order
    co = [0.0] * (len(mesh.vertices) * 3)
    mesh.vertices.foreach_get("co", co)
    index = [0] * len(mesh.loops)
    mesh.loops.foreach_get("vertex_index", index)
    return [(co[3 * i], co[3 * i + 1], co[3 * i + 2]) for i in index]


def unwrap_part(obj, layer, data, link, select, ops):
    # Unwraps a part into its active UV layer (named layer) for the bake (bpy.data, a scene collection's link, a
    # select-only, bpy.ops). The game's meshes are split nearly face by face, so unwrapped as they are every face is an
    # island and the islands shrink to dots: a welded copy unwraps into whole islands and hands its UVs back corner by
    # corner. Whether the copy was used.
    co = [0.0] * (len(obj.data.vertices) * 3)
    obj.data.vertices.foreach_get("co", co)
    verts, faces = weld(list(zip(co[0::3], co[1::3], co[2::3])), [tuple(p.vertices) for p in obj.data.polygons])
    mesh = data.meshes.new(f"{obj.name} unwrap")
    mesh.from_pydata(verts, [], faces)
    mesh.uv_layers.active = mesh.uv_layers.new(name=layer)
    copy = data.objects.new(f"{obj.name} unwrap", mesh)
    link(copy)
    try:
        select(copy)
        smart_unwrap(ops)
        welded = same_corners(corners(obj.data), corners(mesh))
        if welded:
            uvs = [0.0] * (len(mesh.loops) * 2)
            mesh.uv_layers.get(layer).data.foreach_get("uv", uvs)
            obj.data.uv_layers.get(layer).data.foreach_set("uv", uvs)
    finally:
        data.objects.remove(copy)
        data.meshes.remove(mesh)
    select(obj)
    if not welded:
        print("UNWRAP unwelded", obj.name, flush=True)
        smart_unwrap(ops)
    return welded


def blade_palette_problems(blades, image_named):
    # The energy sword palettes not loaded (an Ekur add-on without the EnergySword material) or not read as colour:
    # {material: Ekur JSON}, image_named(name) -> image or None
    problems = []
    for material, info in sorted(blades.items()):
        palette = info["textures"].get("Palette")
        if palette is None:
            continue
        image = image_named(str(palette))
        if image is None:
            problems.append(f"energy sword palette {palette} (material {material}) was not loaded: the blade material was not built")
        elif image.colorspace_settings.name != "sRGB":
            problems.append(f"energy sword palette {palette} (material {material}) is read as {image.colorspace_settings.name}, not sRGB")
    return problems
