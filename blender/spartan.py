# Run by Blender: blender -b --python spartan.py -- loadout.json output-path
import hashlib
import importlib
import os
import json
import re
import shutil
import subprocess
import tempfile
import sys
import time
from pathlib import Path
from types import SimpleNamespace

import addon_utils
import bmesh
import bpy
import mathutils
import numpy

sys.path.insert(0, str(Path(sys.argv[sys.argv.index("--python") + 1]).resolve().parent))
import clips  # noqa: E402
import coating as infinite_coating  # noqa: E402 - the loadout's coating is 'coating' below
import floss  # noqa: E402
import fparms  # noqa: E402
import lite  # noqa: E402
import post  # noqa: E402
import rig  # noqa: E402

DATA = os.environ.get("ISR_DATA", "/data")
WEAPONS = Path(os.environ.get("ISR_WEAPONS") or Path(sys.argv[sys.argv.index("--python") + 1]).resolve().parent / "weapons.json")
POSES = Path(os.environ.get("ISR_POSES") or Path(sys.argv[sys.argv.index("--python") + 1]).resolve().parent / "poses.json")
# Each core's body types and prosthetics: the pieces its theme puts in place of the base body (Halo's CoreRegionData)
BODIES = Path(os.environ.get("ISR_BODIES") or Path(sys.argv[sys.argv.index("--python") + 1]).resolve().parent / "bodies.json")
EKUR_ASSETS = "/opt/ekur/assets"
DEFAULT_STANCE = -1258174396
# The clips of the model that are not game animations (blender/floss.py, blender/clips.py), each with what keys it
# (None: the floss); no weapon is held in them
OWN_CLIPS = clips.own_clips()
MOD = "bl_ext.user_default.ekur"
HASHED = re.compile(r"-?\d+_-?\d+_-?\d+(\.\d+)?")

_t0 = _last = time.monotonic()


def phase(name):
    global _last
    now = time.monotonic()
    print(f"ISR_PHASE {name} {now - _last:.2f}", flush=True)
    _last = now


loadout_path, out = sys.argv[sys.argv.index("--") + 1:][:2]
# A picture may also draw more of its set's pictures, each name=path (rig.more_pictures), sparing their jobs the setup; a
# model may also write its light model (lite=path)
more = rig.parse_more_pictures(sys.argv[sys.argv.index("--") + 1:][2:])
loadout = json.loads(Path(loadout_path).read_text())
core = loadout["Core"]
armor = loadout.get("Armor") or {}
coating = loadout.get("Coating") or ""
visor = loadout.get("Visor") or ""
disable_damage = bool(loadout.get("DisableDamage"))
parts = {int(p["Region"]): int(p["Permutation"]) for p in (loadout.get("Parts") or [])}
# Medium and no prosthetics when left out: the core's base body
body_type = loadout.get("BodyType") or ""
limbs = {"leftArm": loadout.get("LeftArm"), "rightArm": loadout.get("RightArm"), "leftLeg": loadout.get("LeftLeg"), "rightLeg": loadout.get("RightLeg")}
output = loadout.get("Output", "png")
full = loadout.get("Size") == "full"
stance_id = loadout.get("Stance")
if stance_id is None:
    stance_id = DEFAULT_STANCE
framing = loadout.get("Framing", "body")
# The light model (blender/lite.py): all a model of size lite is, and what any other model's run also writes when asked
lite_only = output == "glb" and loadout.get("Size") == "lite"
lite_path = (out if lite_only else more.get("lite")) if output == "glb" else None
weapon = loadout.get("Weapon") or ""
weapon_coating = loadout.get("WeaponCoating") or ""
# A model can carry more poses of poses.json as clips (by stance id), each holding its weapon in the coating WeaponCoatings names; the light model carries those weapons, hidden
extra_poses = set(loadout.get("ExtraPoses") or []) if output == "glb" else set()
weapon_coatings = loadout.get("WeaponCoatings") or {}
# The first-person arms (blender/fparms.py): the loadout's arm pieces on the game's first-person model, holding the hammer and the sword
first_person = output == "glb" and loadout.get("Size") == fparms.SIZE

addon_utils.enable(MOD, default_set=True)
bpy.context.preferences.addons[MOD].preferences.data_folder = DATA
ext = Path(bpy.utils.extension_path_user(MOD, create=True)) / "regions_and_permutations.json"
if not ext.exists():
    shutil.copy(f"{EKUR_ASSETS}/regions_and_permutations.json", ext)


def tool_version():
    # What an imported core and a bake depend on besides their own inputs: Blender, the Ekur add-on and the game data
    # (ISR_DATA_VERSION, from the service), so a new data folder never reuses an import or a bake made from the old one.
    manifest = Path(importlib.import_module(MOD).__file__).parent / "blender_manifest.toml"
    return "\n".join([bpy.app.version_string, manifest.read_text() if manifest.exists() else "", os.environ.get("ISR_DATA_VERSION", "")])


def cached_import(name=None, cache=None):
    name, cache = name or core, cache or os.environ.get("ISR_IMPORT_CACHE")
    if not cache:
        return None
    key = hashlib.sha256("\n".join([name, tool_version()]).encode()).hexdigest()[:16]
    return Path(cache) / f"{re.sub(r'[^a-z0-9]+', '-', name.lower()).strip('-')}-{key}.blend"


def import_core():
    # Importing a core takes minutes and does not depend on the loadout or the stance: keep the imported scene.
    cached = cached_import()
    if cached:
        if cached.exists():
            bpy.ops.wm.open_mainfile(filepath=str(cached), load_ui=False)
            os.utime(cached)
            print("IMPORT reused", cached.name, flush=True)
            return
    o = bpy.context.scene.spartan_properties
    o.import_specific_core = True
    o.core = core
    o.use_purp_rig = False
    bpy.ops.ekur.importspartan()
    if cached:
        cached.parent.mkdir(parents=True, exist_ok=True)
        part = cached.with_name(f"{cached.name}.{os.getpid()}.part")
        bpy.ops.wm.save_as_mainfile(filepath=str(part), copy=True)
        os.replace(part, cached)
        print("IMPORT saved", cached.name, flush=True)


# A warm only makes sure the import is saved: when it is, touch it (so the sweep keeps it) and stop.
if output == "warm":
    saved = cached_import()
    if saved and saved.exists():
        os.utime(saved)
        phase("import_cached")
        Path(out).write_text("warm")
        sys.exit(0)
import_core()
sc = bpy.context.scene
rig.limit_threads(sc.render, rig.read_cpu_limit("/sys/fs/cgroup/cpu.max"))
phase("import")
if output == "warm":
    Path(out).write_text("warm")
    sys.exit(0)

def region_key(col):
    name = col.name.removeprefix("[REGION] ")
    return name.split("_", 1)[1] if "_" in name else name


PLACEHOLDER = re.compile(r"\d{3}-\d{3}-[a-z]+-[0-9a-f]{8}")


def uncovered_kits(col):
    # Body a region's kit mesh holds and no piece covers stays under the piece shown (rig.uncovered_kits: Chimera's right
    # knee), whatever chose that piece: an armor name, a part's ids, or the default.
    meshes = [x for x in col.objects if x.type == "MESH"]
    kept = rig.uncovered_kits(meshes, HASHED.fullmatch, PLACEHOLDER.search, lambda x: prop_id(x, "region_name"),
                              lambda x: [x.matrix_world @ mathutils.Vector(c) for c in x.bound_box],
                              lambda x: [x.matrix_world @ v.co for v in x.data.vertices])
    for k in kept:
        print("UNCOVERED", k.name, flush=True)
    return kept


def default_permutation(objs, core):
    # Placeholder boxes (24 vertices, no material) sort before the real pieces; skip them.
    real = [x for x in objs if not HASHED.fullmatch(x.name) and not PLACEHOLDER.search(x.name)] or objs
    named = next((x for x in real if rig.base_name(x.name).lower().endswith("_" + core.lower())), None)
    return named or real[0]


def as_id(value):
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


_piece_names = None


def piece_names():
    # The game's name of each (region id, permutation id), as strings, from Ekur's regions_and_permutations.json: the
    # names the catalog lists and clients ask for.
    global _piece_names
    if _piece_names is None:
        _piece_names = {}
        for rid, region in json.loads(ext.read_text()).items():
            for pid, perm in (region.get("permutations") or {}).items():
                _piece_names[(str(rid), str(pid))] = perm.get("name")
    return _piece_names


def listing():
    # Every mesh in the region and kit collections with its ids and the display name of its permutation.
    display = piece_names()
    rows = []
    for col in bpy.data.collections:
        if not col.name.startswith(("[REGION]", "[KIT]")):
            continue
        kind, _, rest = col.name[1:].partition("] ")
        for x in col.objects:
            if x.type != "MESH":
                continue
            pid = x.get("permutation_name")
            want = display.get((str(x.get("region_name")), str(pid)))
            key = rest.split("_", 1)[1] if "_" in rest else rest
            pid, want = rig.catalog_piece(kind, key, x.name, pid, want)
            rows.append({
                "collection": col.name, "kind": kind, "key": key,
                "object": x.name, "region": x.get("region_name"), "permutation": pid,
                "display": want, "hashed": bool(HASHED.fullmatch(x.name)),
                "nameMatches": bool(want) and rig.ends_with_piece(x.name, want),
                "truncated": len(x.name) >= 63,
            })
    return rows


if output == "names":
    Path(out).write_text(json.dumps(listing()))
    sys.exit(0)

if output == "catalog":
    # What this core can wear: per region (or kit region) the pieces, by the game's ids and, when it has one, a name.
    regions = {}
    for r in listing() + rig.attachment_rows(rig.attachment_objects(bpy.data.collections), rig.bone_of):
        region, permutation = as_id(r["region"]), as_id(r["permutation"])
        if region is None or permutation is None:
            continue
        g = regions.setdefault((r["kind"], r["key"]), {"kind": r["kind"], "key": r["key"], "region": region, "pieces": {}})
        g["pieces"].setdefault(permutation, {"permutation": permutation, "name": r["display"]})
    doc = {"core": core, "regions": [
        {**g, "pieces": sorted(g["pieces"].values(), key=lambda p: (p["name"] is None, p["name"] or "", p["permutation"]))}
        for g in sorted(regions.values(), key=lambda g: (g["kind"], g["key"]))]}
    Path(out).write_text(json.dumps(doc))
    sys.exit(0)


def prop_id(obj, name):
    return as_id(obj.get(name))


def borrow_helmet(collection, wanted):
    script = Path(sys.argv[sys.argv.index("--python") + 1]).resolve()
    blender = [bpy.app.binary_path, "-b", "--factory-startup", "--python-use-system-env", "--python", str(script)]
    return rig.borrow_helmet(bpy.data, collection, wanted, core, Path(DATA) / "customization_globals.json", ext, cached_import, blender, subprocess.run)


# The body type's and prosthetics' pieces ([BT], [PROSTH], or a base region's) take their regions before anything else,
# as in the game: a prosthetic hand replaces the glove. A piece the data lacks leaves the base one.
overrides = rig.body_overrides(json.loads(BODIES.read_text()) if BODIES.exists() else [], core, body_type, limbs)
body_meshes = [x for c in bpy.data.collections if c.name.startswith(("[REGION]", "[BT]", "[PROSTH]")) for x in c.objects if x.type == "MESH"]
keep, body_regions, body_missing = rig.body_pieces(body_meshes, overrides, lambda x: prop_id(x, "region_name"), lambda x: prop_id(x, "permutation_name"))
for r, p in sorted(body_missing.items()):
    print("BODY no mesh, base piece kept", r, p, flush=True)
matched_parts = set(body_regions)
# Pieces by id: a kit's meshes can sit in a [KIT] collection as well as in a [REGION] one.
for col in bpy.data.collections:
    if not col.name.startswith(("[REGION]", "[KIT]")):
        continue
    for x in col.objects:
        r = prop_id(x, "region_name")
        if x.type == "MESH" and r in parts and r not in body_regions and prop_id(x, "permutation_name") == parts[r]:
            keep.append(x)
            matched_parts.add(r)
for col in bpy.data.collections:
    if not col.name.startswith("[REGION]"):
        continue
    # A part replaces the default piece of its own region only: other regions sharing the collection keep theirs.
    objs = sorted((x for x in col.objects if x.type == "MESH" and prop_id(x, "region_name") not in matched_parts), key=lambda x: x.name)
    if not objs:
        continue
    if all(HASHED.fullmatch(x.name) for x in objs):
        keep += rig.hashed_defaults(objs, lambda x: prop_id(x, "permutation_name"), lambda x: prop_id(x, "region_name"))
        continue
    wanted = armor.get(region_key(col))
    if wanted and rig.lost_to_body([x for x in col.objects if x.type == "MESH"], wanted, body_regions, lambda x: prop_id(x, "region_name")):
        wanted = None
    # The piece by its ids (the name the game gives them, as the catalog lists it), then by its object's name: exact, then
    # Blender's copies (rig.ends_with_piece). Names alone are not enough: Blender renames copies of a dotted name.
    chosen = wanted and (
        next((x for x in objs if piece_names().get((str(x.get("region_name")), str(x.get("permutation_name")))) == wanted), None)
        or next((x for x in objs if x.name.endswith("_" + wanted)), None)
        or next((x for x in objs if rig.ends_with_piece(x.name, wanted)), None))
    if wanted and chosen is None:
        chosen = borrow_helmet(col, wanted) if region_key(col) == "helmet" else None
    if wanted and chosen is None:
        sys.exit(f"No permutation '{wanted}' in region '{region_key(col)}'")
    chosen = chosen or default_permutation(objs, core)
    keep.append(chosen)

# Every region but the helmet (another helmet replaces the whole head), its full mesh list: a part chosen by ids or a
# region a body piece took still needs the body its kit holds
for col in bpy.data.collections:
    if col.name.startswith("[REGION]") and region_key(col) != "helmet":
        keep += [k for k in uncovered_kits(col) if k not in keep]

missing_parts = {r: p for r, p in parts.items() if r not in matched_parts}  # a body region took the part's place, or it has no mesh
if missing_parts:
    sys.exit(f"No mesh for parts (region: permutation): {missing_parts}")

# Every slot must end with a piece: a Spartan missing one (a neck, a shoulder pad) is not rendered. A named collection is
# one slot (its pieces' region ids vary); a hashed one is several body regions, each of which needs its own piece.
for x in sorted(keep, key=lambda o: str(prop_id(o, "region_name"))):
    print("PIECE", prop_id(x, "region_name"), prop_id(x, "permutation_name"), x.name, flush=True)
empty = rig.missing_pieces(bpy.data.collections, keep, HASHED.fullmatch, lambda x: prop_id(x, "region_name"), region_key, body_regions)
if empty:
    sys.exit(f"No piece kept for {empty} of core '{core}'; not rendering a Spartan with pieces missing")

attached, absent = rig.chosen_attachments(armor, rig.attachment_objects(bpy.data.collections), rig.bone_of)
if absent:
    sys.exit(f"No attachment for (armor key, name): {absent}")
keep += attached

unknown = {k for k in armor if not rig.is_attachment_key(k)} - {region_key(c) for c in bpy.data.collections if c.name.startswith("[REGION]")}
if unknown:
    sys.exit(f"Unknown regions: {sorted(unknown)}")

keep = list(dict.fromkeys(keep))


def first_person_wanted(worn, names):
    # What the first-person model should show for what the third-person loadout wears (fparms.wanted_pieces), and each
    # region's default piece of the core for a piece the first-person model lacks: {region: permutation}
    pad_of = {key: region for region, key in fparms.PADS.items()}
    pads, fallbacks = {}, {}
    for col in (c for c in bpy.data.collections if c.name.startswith("[REGION]")):
        objs = sorted((x for x in col.objects if x.type == "MESH"), key=lambda x: x.name)
        if not objs:
            continue
        region, standby = pad_of.get(region_key(col)), default_permutation(objs, core)
        if region is None or prop_id(standby, "region_name") == region:
            fallbacks[prop_id(standby, "region_name")] = prop_id(standby, "permutation_name")
            continue
        # Attachment pads (placeholder ids): by their names
        pads.update({region: fparms.pad_name(x.name, region) for x in worn if x in objs})
        by_name = fparms.pad_permutation(region, fparms.pad_name(standby.name, region), names)
        if by_name is not None:
            fallbacks[region] = by_name
    return fparms.wanted_pieces([(prop_id(x, "region_name"), prop_id(x, "permutation_name")) for x in worn], pads, names), fallbacks


def first_person_arms(worn):
    # The first-person model's pieces for what the third-person loadout wears (fparms.choose), linked into the scene,
    # and the first-person rig. A pad or another piece the first-person model lacks takes the core's default, or none.
    names = {(int(r), int(p)): title for (r, p), title in piece_names().items() if as_id(r) is not None and as_id(p) is not None}
    wanted, fallbacks = first_person_wanted(worn, names)
    importer = importlib.import_module(MOD + ".src.model.importer.model_importer").ModelImporter()
    meshes = [x for x in importer.start_import(str(Path(DATA) / "models" / f"{fparms.MODEL}.ekur"), bones=True) if x.type == "MESH"]
    available = {(prop_id(x, "region_name"), prop_id(x, "permutation_name")): x for x in meshes}
    kept, notes = fparms.choose(set(available), wanted, fallbacks)
    for region, asked, standby in notes:
        print("FP no piece", region, asked, "shows", standby, flush=True)
    arms = [available[k] for k in sorted(kept)]
    if not arms:
        sys.exit(f"The first-person model has none of the arm pieces of this loadout of core '{core}'")
    for x in [*arms, importer.rig]:
        if not x.users_collection:
            sc.collection.objects.link(x)
    for region, permutation in sorted(kept):
        print("FP PIECE", region, permutation, flush=True)
    return arms, importer.rig


fp_rig = None
if first_person:
    keep, fp_rig = first_person_arms(keep)
for x in list(bpy.data.objects):
    if x.type == "MESH" and x not in keep:
        bpy.data.objects.remove(x, do_unlink=True)
rig.select_only(bpy.data.objects, keep)

mp = sc.material_properties
mp.selected_only = True
mp.disable_damage = disable_damage
if coating:
    mp.use_default_coating = False
    mp.coating_id = coating
if visor:
    # Ekur lists visors from a file in its extension folder (read-only here), so fill the list it caches from the same names
    options = importlib.import_module(MOD + ".src.ui.material_options")
    names = sorted(json.loads(Path(f"{EKUR_ASSETS}/all_visors.json").read_text()), key=options.natural_sort_key)
    options.visor_cache = [(n, n, "") for n in names]
    mp.override_visor = True
    mp.visor = visor
    # The material code reads the same file from the extension folder too and, when it is missing, silently keeps the coating's own visor
    visor_shader = importlib.import_module(MOD + ".src.material_types.layered_shader")
    read_ekur_json = visor_shader.read_json_file
    visor_shader.read_json_file = lambda path, T: read_ekur_json(
        Path(f"{EKUR_ASSETS}/all_visors.json") if Path(path).name == "all_visors.json" else path, T)

mo = importlib.import_module(MOD + ".src.operators.material_operator")
ju = importlib.import_module(MOD + ".src.utils")
jd = importlib.import_module(MOD + ".src.json_definitions")
done = set()
missing = set()
problems = []


def apply_materials(applied, unknown=None):
    rig.apply_materials(mo.get_materials(), DATA, mo, lambda p: ju.read_json_file(p, jd.CommonMaterial), applied, missing, problems, unknown)


# The energy sword blades among the held weapons' materials: {name: Ekur material JSON}. The PNG render draws them with
# Ekur's EnergySword material; a model carries them in its GLB for the viewer (rig.add_energy_sword).
blades = {}


def read_material_named(name):
    path = Path(DATA) / "materials" / f"{name}.json"
    return ju.read_json_file(path, jd.CommonMaterial) if path.exists() else None


def glow(material):
    # A shader Ekur's dump lacks (energy blades, holograms) would render as an empty black material: draw it as a pale plasma glow
    tree = material.node_tree
    tree.nodes.clear()
    out = tree.nodes.new("ShaderNodeOutputMaterial")
    emit = tree.nodes.new("ShaderNodeEmission")
    emit.inputs["Color"].default_value = (0.45, 0.75, 1.0, 1.0)
    emit.inputs["Strength"].default_value = 1.0
    tree.links.new(emit.outputs["Emission"], out.inputs["Surface"])


apply_materials(done)

model_importer = importlib.import_module(MOD + ".src.model.importer.model_importer")
bone_transforms = importlib.import_module(MOD + ".src.model.importer.bone").get_bone_transforms
held = {}


def import_weapon(name, weapon_coating):
    # A weapon's default build in its coating, joined into one object (one set of baked textures), with its markers
    model = rig.weapon_model(WEAPONS, DATA, name)
    if model is None:
        sys.exit(f"No model for weapon '{name}' in the data folder")
    importer = model_importer.ModelImporter()
    meshes = [x for x in importer.start_import(str(model), bones=False) if x.type == "MESH"]
    nodes = bone_transforms(importer.model) if importer.model.bones else []

    def place(node, position, rotation):
        # A marker is relative to its node (a pump or a hammer head may hold the foregrip): put it in the model's space
        if node >= len(nodes):
            return position, rotation
        x, y, z, w = rotation
        local = mathutils.Matrix.LocRotScale(position, mathutils.Quaternion((w, x, y, z)), (1, 1, 1))
        loc, rot, _ = (nodes[node] @ local).decompose()
        return tuple(loc), (rot.x, rot.y, rot.z, rot.w)

    markers = rig.markers_of(importer.model, place)
    objs = rig.keep_default_build(meshes, lambda x: prop_id(x, "permutation_name"), lambda x: bpy.data.objects.remove(x, do_unlink=True), sc.collection.objects.link)
    if not objs:
        sys.exit(f"The model of weapon '{name}' has no meshes")
    rig.own_materials(objs, keep + [x for e in held.values() for x in e["objs"]])
    rig.select_only(bpy.data.objects, objs)
    mp.use_default_coating = not weapon_coating
    mp.coating_id = weapon_coating
    mp.override_visor = False
    applied, unknown = set(), set()
    apply_materials(applied, unknown)
    for material in {s.material for x in objs for s in x.material_slots if s.material and rig.base_name(s.material.name) in unknown}:
        glow(material)
    done.update(applied)
    blades.update(rig.energy_sword_materials(sorted(applied), read_material_named))
    # The parts stay separate meshes: each part's UVs span its own texture, so one bake image per part
    for x in objs:
        x.rotation_mode = "QUATERNION"
    print("WEAPON", name, model.name, len(objs), "meshes", flush=True)
    return {"objs": objs, "markers": markers, "coating": weapon_coating, "rests": rig.weapon_rests(objs)}


pose_list = [p for p in rig.pose_clips(json.loads(POSES.read_text()), json.loads(WEAPONS.read_text())) if p[1] in extra_poses] if extra_poses else []
missing_poses = sorted(extra_poses - {stance for _, stance, _ in pose_list})
if missing_poses:
    sys.exit(f"Extra poses not in the pose list: {missing_poses}")
taken = sorted(title for title, _, _ in pose_list if title in OWN_CLIPS)
if taken:
    sys.exit(f"A pose cannot be titled {taken}: the model's own clips have those names")
# The first-person arms carry Grifball's two weapons
weapon_list = fparms.coatings(weapon_coatings) if first_person else [
    (name, weapon_coating if name == weapon else weapon_coatings.get(name, "")) for name in dict.fromkeys(([weapon] if weapon else []) + [w for _, _, w in pose_list if w])]
for name, coat in weapon_list:
    held[name] = import_weapon(name, coat)
weapon_of = {x: (name, e["coating"]) for name, e in held.items() for x in e["objs"]}
problems += rig.blade_palette_problems(blades, bpy.data.images.get)
print("MATS", len(done), "missing", sorted(missing))
phase("materials")
if problems:
    sys.exit("Materials failed, not rendering a degraded Spartan: " + "; ".join(problems))

stance_path = None if first_person else rig.find_stance(DATA, stance_id)
armature = fp_rig or next((o for o in bpy.data.objects if o.type == "ARMATURE"), None)
if armature is None or (stance_path is None and not first_person):
    sys.exit(f"The armature or stance {stance_id} is missing from the data folder")
# Ekur leaves the pauldrons' Armature modifier without an armature, so they would never follow the pose.
for x in keep:
    for m in x.modifiers:
        if m.type == "ARMATURE" and m.object is None:
            m.object = armature
anim_data = importlib.import_module(MOD + ".src.model.importer.animation.anim_data")
anim_import = importlib.import_module(MOD + ".src.model.importer.animation.importer")


neutral_pose = {}


# What our own clips are keyed by: a changed script keys them again
CLIP_SCRIPTS = [Path(sys.argv[sys.argv.index("--python") + 1]).resolve().parent / f for f in ("spartan.py", "rig.py", "floss.py", "clips.py", "vecmath.py")]


def own_clip(name):
    # Ours, not the game's (the floss): keyed from the neutral stance's arms and hands. Keying one takes seconds, and the
    # same skeleton and neutral stance key the same clip: one keyed before is loaded from the cache, and the rig left as
    # keying leaves it (quaternion bones, at rest)
    cache = os.environ.get("ISR_BAKE_CACHE")
    state = rig.skeleton_state(armature, armature.data.bones, neutral_pose)
    path = rig.own_clip_file(cache, CLIP_SCRIPTS, name, state, tool_version()) if cache else None

    def load(found):
        with bpy.data.libraries.load(str(found), link=False) as (kept, loaded):
            loaded.actions = list(kept.actions)
        action = loaded.actions[0]
        rig.keyed_rig_state(armature.pose.bones, mathutils.Matrix.Identity(4))
        os.utime(found)
        return action

    def write(action):
        path.parent.mkdir(parents=True, exist_ok=True)
        part = path.with_name(f"{path.stem}.{os.getpid()}.part.blend")
        bpy.data.libraries.write(str(part), {action})
        os.replace(part, path)

    return rig.cached_or_keyed(path, load, lambda: floss.make(armature, neutral_pose, name, OWN_CLIPS[name]), write)


def load_clip(path, name):
    if path is None:
        return own_clip(name)
    action = rig.read_clip(anim_data, anim_import, armature, path, name, still=output != "glb")
    if name == "neutral":
        sc.frame_set(1)
        bpy.context.view_layer.update()
        neutral_pose.update({b.name: b.matrix_basis.copy() for b in armature.pose.bones})
    return action


def in_hand(entry):
    # Where a held weapon goes in the current pose: on the grip by its hand marker, then turned about its own grip point
    # so a two-handed pose puts the foregrip in the off hand
    markers = entry["markers"]
    offset, turn = rig.hand_offset(markers)
    hand = rig.hand_matrix(armature, mathutils.Matrix, mathutils.Matrix.LocRotScale(offset, mathutils.Quaternion(turn), (1, 1, 1)))
    foregrip = markers.get(rig.FOREGRIP_MARKER, (None,))[0]
    pivot = hand @ mathutils.Vector(rig.hand_marker(markers)[0])
    off_grip = armature.matrix_world @ armature.pose.bones[rig.OFF_HAND_BONE].head
    return rig.both_hands(hand, pivot, off_grip, mathutils.Vector(foregrip) if foregrip else None, mathutils.Matrix)


def place_weapon(entry):
    hand = in_hand(entry)
    for x, rest in entry["rests"].items():
        x.matrix_world = hand @ rest


# Where each weapon is in the hand, as its parts' transforms on the grip bone: the light model carries every weapon there
placed = {}


# Which weapon each clip holds: the player's in their stance, none in the neutral pose, each listed pose its own
clip_weapon = {"neutral": None, "stance": weapon or None, **{title: w for title, _, w in pose_list}}


def posed(name):
    # Every weapon is keyed into every clip: in the hand where the pose holds it, scaled to nothing elsewhere
    sc.frame_set(1)
    bpy.context.view_layer.update()
    for wname, entry in held.items():
        shown = clip_weapon.get(name) == wname
        if shown:
            place_weapon(entry)
            if lite.places(name):
                placed.setdefault(wname, {x: x.matrix_basis.copy() for x in entry["rests"]})
        for x, rest in entry["rests"].items():
            rig.key_clip(x, name, shown, bpy.data.actions.new, full=tuple(rest.to_scale()))


# The first-person arms' weapons, {name: their node on the weapon's root}
weapon_nodes = {}
if first_person:
    # No clip: the arms are at rest, their weapons hung from the weapon's root (the first-person clips move it)
    rig.remove_all_but(bpy.data.objects, [*keep, *weapon_of, armature], bpy.data.batch_remove)
    fparms.add_weapon_root(bpy, armature)

    def rigid(matrix):
        location, rotation, _ = matrix.decompose()
        return mathutils.Matrix.LocRotScale(location, rotation, mathutils.Vector((1, 1, 1)))

    for wname, entry in held.items():
        weapon_nodes[wname] = fparms.hang_weapon(bpy, armature, wname, entry["objs"], entry["rests"], rigid)
elif output == "glb":
    # Only what the model carries from here: every scene update while posing and every bake call evaluates all objects,
    # and the import's thousands of marker empties made each bake pass 0.3 s slower
    rig.remove_all_but(bpy.data.objects, [*keep, *weapon_of, armature], bpy.data.batch_remove)
    neutral_path = rig.find_stance(DATA, DEFAULT_STANCE)
    if neutral_path is None:
        sys.exit(f"The default stance {DEFAULT_STANCE} is missing from the data folder")
    pose_paths = [(title, rig.find_stance(DATA, stance)) for title, stance, _ in pose_list]
    absent = [title for title, path in pose_paths if path is None]
    if absent:
        sys.exit(f"The stances of these poses are missing from the data folder: {absent}")
    # Held weapons follow the grip bone, so whatever clip plays moves them with the hand
    for x in weapon_of:
        x.parent, x.parent_type, x.parent_bone = armature, "BONE", rig.WEAPON_BONE
    bpy.context.view_layer.update()
    rig.set_frame_rate(sc)
    # The light model made on its own keys the neutral pose and, to place each weapon in the hand, the first pose that holds it
    every_clip = [("neutral", neutral_path), ("stance", stance_path), *pose_paths, *[(name, None) for name in OWN_CLIPS]]
    placing = {title for title, _, _ in rig.placing_poses(pose_list, set())}
    lite_clips = [(lite.CLIP, neutral_path), *[(title, path) for title, path in pose_paths if title in placing]]
    rig.add_pose_clips(armature, lite_clips if lite_only else every_clip, load_clip, posed)
else:
    load_clip(stance_path, "stance")
    sc.frame_set(1)
    bpy.context.view_layer.update()
    if weapon:
        place_weapon(held[weapon])
keep += list(weapon_of)
phase("pose")


SCRIPTS = [Path(sys.argv[sys.argv.index("--python") + 1]).resolve(), Path(sys.argv[sys.argv.index("--python") + 1]).resolve().parent / "rig.py"]


def bake_folder(size, obj):
    # The baked textures depend on what is baked, not on the stance (a pose moves vertices, not UVs): an armor piece's per
    # piece (rig.piece_bake_key: a loadout that changes one piece bakes only that one), a held weapon's per weapon.
    cache = os.environ.get("ISR_BAKE_CACHE")
    if not cache:
        return None
    if obj in weapon_of:
        name, weapon_coat = weapon_of[obj]
        return rig.bake_key(cache, SCRIPTS, "weapon", [tool_version(), rig.weapon_entry(WEAPONS, name), weapon_coat, disable_damage, size])
    piece = [obj.name, str(obj.get("region_name")), str(obj.get("permutation_name"))]
    return rig.piece_bake_key(cache, SCRIPTS, tool_version(), core, piece, coating, visor, disable_damage, size)


BAKE_UV = "bake"


def extent(objs):
    return rig.extent([x.matrix_world @ mathutils.Vector(c) for x in objs for c in x.bound_box])


def select_only(obj):
    for x in bpy.data.objects:
        x.select_set(False)
    obj.select_set(True)
    bpy.context.view_layer.objects.active = obj


def unwrap(obj):
    # The bake writes into a fresh unwrap (the active layer) while the materials still read the game's UVs
    rig.unwrap_part(obj, BAKE_UV, bpy.data, sc.collection.objects.link, select_only, bpy.ops)


def bake_object(obj, passes, size, images):
    unwrap(obj)
    rig.bake_alone(bpy.data.objects, obj, lambda: bake_passes(obj, passes, size, images))


def bake_passes(obj, passes, size, images):
    mats = [s.material for s in obj.material_slots if s.material]
    for key, bake_type, space in passes:
        img = bpy.data.images.new(f"{obj.name}_{key}", size, size, alpha=False)
        img.colorspace_settings.name = space
        images[key] = img
        temp = []
        for m in mats:
            node = m.node_tree.nodes.new("ShaderNodeTexImage")
            node.image = img
            temp.append((m, node))
            m.node_tree.nodes.active = node
        kwargs = {"pass_filter": {"COLOR"}} if bake_type == "DIFFUSE" else {}
        # The colour pass of a metal is black: bake its base colour, with metal off for that pass. Blender has no
        # metallic pass: the metal pass is an emission bake of each shader's Metallic.
        trees = [m.node_tree for m in mats]
        restore = rig.metal_off(trees) if bake_type == "DIFFUSE" else rig.metallic_as_emission(trees) if key == "metal" else (lambda: None)
        try:
            bpy.ops.object.bake(type=bake_type, margin=8, margin_type="EXTEND", **kwargs)
        finally:
            restore()
        phase("bake")
        for m, node in temp:
            m.node_tree.nodes.remove(node)


def plain_blade(obj):
    for m in {s.material for s in obj.material_slots if s.material}:
        rig.plain_blade_material(m)
    print("BLADE", obj.name, flush=True)


def blade_png(bitmap, size, folder):
    # A blade texture for the GLB, no larger than the model's textures
    path = Path(DATA) / "bitmaps" / f"{bitmap}_0.png"
    if not path.exists():
        return None
    img = bpy.data.images.load(str(path))
    w, h = img.size
    fit = rig.fit_size(w, h, size)
    if fit == (w, h):
        return path.read_bytes()
    img.scale(*fit)
    scaled = folder / f"blade-{bitmap}.png"
    img.filepath_raw = str(scaled)
    img.file_format = "PNG"
    img.save()
    return scaled.read_bytes()


# The coatings of the model's parts, each once: kept through the bake as a face attribute, put in the GLB at export
COATINGS = infinite_coating.Table()


def coating_picture(name, size, folder, jpeg):
    """An Ekur picture (by name) for the GLB's coating, no larger than `size`, as a PNG or (`jpeg`) a JPEG: read from its
    file, as Ekur loaded it, and written to `folder`. None for one without a file."""
    image = bpy.data.images.get(name)
    path = Path(bpy.path.abspath(image.filepath)) if image is not None and image.filepath else None
    if path is None or not path.is_file():
        print(f"ISR_COATING_MISSING {name}", flush=True)
        return None
    img = bpy.data.images.load(str(path), check_existing=False)
    try:
        w, h = img.size
        fit = rig.fit_size(w, h, size)
        if fit == (w, h) and path.suffix.lower() == ".png" and not jpeg:
            return path.read_bytes()
        if fit != (w, h):
            img.scale(*fit)
        scaled = folder / f"coating-{re.sub(r'[^A-Za-z0-9._-]+', '-', name)}-{size}.{'jpg' if jpeg else 'png'}"
        img.filepath_raw = str(scaled)
        img.file_format = "JPEG" if jpeg else "PNG"
        img.save(quality=95)
        return scaled.read_bytes()
    finally:
        bpy.data.images.remove(img)


def bake_to_plain_materials(size):
    # Ekur's shader graph is not glTF-exportable: bake what it shows into plain textures on a Principled BSDF.
    sc.render.engine = "CYCLES"
    sc.cycles.device = "CPU"
    sc.cycles.samples = 1
    sc.cycles.use_denoising = False
    passes = (("color", "DIFFUSE", "sRGB"), ("rough", "ROUGHNESS", "Non-Color"), ("normal", "NORMAL", "Non-Color"), ("emit", "EMIT", "sRGB"),
              ("metal", "EMIT", "Non-Color"))
    body_height = extent([x for x in keep if x not in weapon_of])
    for obj in keep:
        if rig.blade_only(obj.material_slots, blades):
            plain_blade(obj)
            continue
        rig.own_mesh(obj)
        # Which coating each face wears, read from its Ekur material before the bake replaces it
        infinite_coating.mark(obj.data, obj.material_slots, COATINGS)
        rig.bake_layer(obj.data.uv_layers, BAKE_UV)
        part_size = (fparms.bake_size(obj in weapon_of) if first_person
                     else rig.part_texture_size(size, obj in weapon_of, extent([obj]), body_height))
        folder = bake_folder(part_size, obj)
        files = {key: folder / f"{re.sub(r'[^A-Za-z0-9._-]+', '-', obj.name)}_{key}.png" for key, _, _ in passes} if folder else {}
        unwrap = rig.unwrap_file(files["color"]) if files else None
        images = {}
        if files and all(f.exists() for f in files.values()) and rig.read_unwrap(unwrap, obj.data.uv_layers[BAKE_UV].data):
            for key, _, space in passes:
                img = bpy.data.images.load(str(files[key]))
                img.colorspace_settings.name = space
                img.pack()
                images[key] = img
            rig.touch_reused(files.values(), unwrap)
            phase("bake_reused")
        else:
            bake_object(obj, passes, part_size, images)
            for key, img in images.items() if folder else ():
                folder.mkdir(parents=True, exist_ok=True)
                part = files[key].with_name(f"{files[key].name}.{os.getpid()}.part")
                img.filepath_raw = str(part)
                img.file_format = "PNG"
                img.save()
                os.replace(part, files[key])
                img.filepath_raw = str(files[key])
            if folder:
                # Looked up again: the unwrap's trip through edit mode rebuilt the layers, and an older reference
                # crashes Blender
                rig.write_unwrap(unwrap, obj.data.uv_layers[BAKE_UV].data)
        plain = bpy.data.materials.new(obj.name)
        plain.use_nodes = True
        nt = plain.node_tree
        nt.nodes.clear()
        out_node = nt.nodes.new("ShaderNodeOutputMaterial")
        bsdf = nt.nodes.new("ShaderNodeBsdfPrincipled")
        nt.links.new(bsdf.outputs["BSDF"], out_node.inputs["Surface"])
        tex = {}
        for key, img in images.items():
            t = nt.nodes.new("ShaderNodeTexImage")
            t.image = img
            # The bake unwrap, named: the game's UV0 is exported too (the coating's)
            rig.read_through(nt, t, BAKE_UV)
            tex[key] = t
        nt.links.new(tex["color"].outputs["Color"], bsdf.inputs["Base Color"])
        split = nt.nodes.new("ShaderNodeSeparateColor")
        nt.links.new(tex["rough"].outputs["Color"], split.inputs["Color"])
        nt.links.new(split.outputs["Green"], bsdf.inputs["Roughness"])
        metal = nt.nodes.new("ShaderNodeSeparateColor")
        nt.links.new(tex["metal"].outputs["Color"], metal.inputs["Color"])
        nt.links.new(metal.outputs["Red"], bsdf.inputs["Metallic"])
        nmap = nt.nodes.new("ShaderNodeNormalMap")
        nmap.uv_map = BAKE_UV
        nt.links.new(tex["normal"].outputs["Color"], nmap.inputs["Color"])
        nt.links.new(nmap.outputs["Normal"], bsdf.inputs["Normal"])
        pixels = [0.0] * len(images["emit"].pixels)
        images["emit"].pixels.foreach_get(pixels)
        if rig.has_light(pixels):
            nt.links.new(tex["emit"].outputs["Color"], bsdf.inputs["Emission Color"])
            bsdf.inputs["Emission Strength"].default_value = 1.0
        else:
            nt.nodes.remove(tex["emit"])
        obj.data.materials.clear()
        obj.data.materials.append(plain)
        obj.data.polygons.foreach_set("material_index", [0] * len(obj.data.polygons))
        infinite_coating.split(bpy, obj.data, plain)
        rig.keep_only_uv(obj.data.uv_layers, BAKE_UV, also=infinite_coating.UV)
        print("BAKED", obj.name, flush=True)


def export_model(path, objects, texture, kind, **options):
    # kind: which pictures sizes the coating has (infinite_coating.SIZES: model, lite, arms)
    rig.export_glb(bpy.ops.export_scene.gltf, path, objects, armature, **options)
    glb = Path(path)
    sizes = infinite_coating.SIZES[kind]
    meshes = [o.data for o in objects if o.type == "MESH"]
    # The pictures are scaled in a folder of their own, gone after: never beside the job's file, in the cache
    with tempfile.TemporaryDirectory(prefix="isr-coating-") as folder:
        # NOSONAR below: path is the render job's own output path, given by the service, which the exporter just wrote
        glb.write_bytes(infinite_coating.add_coatings(glb.read_bytes(), COATINGS.coatings, infinite_coating.texcoord(meshes),  # NOSONAR
                                                      lambda name, k: coating_picture(name, sizes[k], Path(folder), k in infinite_coating.JPEG_KINDS),
                                                      rig._Embedder, rig._glb_chunks, rig._glb))
    if blades:
        # NOSONAR below: path is the render job's own output path, given by the service, which the exporter just wrote
        glb = Path(path)
        exported = glb.read_bytes()  # NOSONAR
        glb.write_bytes(rig.add_energy_sword(exported, blades, lambda b: blade_png(b, texture, glb.parent)))  # NOSONAR


def export_lite(path):
    # The baked scene made light, then exported as the model is. It ends the scene's use for the full model, so it
    # comes last. Every weapon the model holds goes in as a group on the grip bone, at the place it has in the hand.
    lite.strip_clips(weapon_of)
    weapons = []
    def rigid(location, rotation):
        return mathutils.Matrix.LocRotScale(location, rotation, mathutils.Vector((1, 1, 1)))

    # Grifball's weapons alone: the stance's own (a rifle, say) is never in a Grifball player's hands
    for name in lite.carried(held, fparms.WEAPONS, placed):
        for x, basis in placed[name].items():
            x.matrix_basis = basis
        frame = lite.frame_of(next(iter(placed[name].values())), rigid)
        weapons.append((name, list(placed[name]), frame, {x: lite.local_of(frame, basis) for x, basis in placed[name].items()}))
    body = [x for x in keep if x not in weapon_of]
    light, groups = lite.make(bpy, bmesh, numpy, body, weapons, armature, extent, rig.WEAPON_BONE)
    rig.select_only(bpy.data.objects, [])
    export_model(path, light, lite.TILE, "lite", **lite.EXPORT)
    glb = Path(path)
    glb.write_bytes(rig.mark_weapons(glb.read_bytes(), list(groups)))  # NOSONAR - the path the service gave this run, which the exporter just wrote
    optimize_lite(path)


LITE_STEP = Path(__file__).resolve().parent / "optimize" / "spartan.mjs"
NODE = os.environ.get("ISR_NODE", "node")


def optimize_lite(path):
    """The light model's meshes compressed by Node (optimize/spartan.mjs), and its phone copy beside it
    (post.phone_path), whose pictures are small. Never fails the light model (post.run_step): the plain GLB stays when it
    does, with no phone copy, and a phone is given the light model itself."""
    target = path + ".optimized"
    phone = post.phone_path(path)
    files = SimpleNamespace(exists=lambda p: Path(p).is_file(), replace=lambda p: os.replace(p, path), remove=lambda p: Path(p).unlink(missing_ok=True))
    run = lambda command: subprocess.run(command, capture_output=True, text=True, timeout=post.SECONDS, check=False)  # NOSONAR: our own script, fixed arguments
    for line in post.run_step(run, [NODE, str(LITE_STEP), path, target, "--phone", phone], target, files, "ISR_LITE", phone=phone):
        print(line, flush=True)


def export_first_person(path):
    # The baked arms and weapons joined onto one atlas (fparms.make), each weapon's node marked and hidden
    weapons = {name: (weapon_nodes[name], [x for x in weapon_of if weapon_of[x][0] == name]) for name in held}
    made = fparms.make(bpy, bmesh, numpy, [x for x in keep if x not in weapon_of], weapons, extent)
    rig.select_only(bpy.data.objects, [])
    export_model(path, made, lite.TILE, "arms")
    glb = Path(path)
    glb.write_bytes(rig.mark_weapons(glb.read_bytes(), list(weapon_nodes)))  # NOSONAR - the path the service gave this run, which the exporter just wrote


if output == "glb":
    rig.show_armature_modifiers(keep)
    rig.mute_clips(weapon_of, True)
    bpy.context.view_layer.update()
    phase("mesh")
    bake_to_plain_materials(rig.texture_size(full))
    rig.mute_clips(weapon_of, False)
    if first_person:
        export_first_person(out)
        phase("export")
        sys.exit(0)
    if not lite_only:
        export_model(out, keep, rig.texture_size(full), "model")
        phase("export")
    if lite_only:
        export_lite(lite_path)
        phase("lite")
    elif lite_path:
        try:
            export_lite(lite_path)
            phase("lite")
            # The service keeps the light model of another model's run only when it is named here
            print("ISR_DRAWN lite", flush=True)
        except Exception as e:  # noqa: BLE001 - the model asked for is written: a light model not made is made by its own job
            print("LITE FAILED", e, flush=True)
            Path(lite_path).unlink(missing_ok=True)  # NOSONAR - the path the service gave this run for the light model
            Path(post.phone_path(lite_path)).unlink(missing_ok=True)  # NOSONAR - its phone copy, beside it
    sys.exit(0)

depsgraph = bpy.context.evaluated_depsgraph_get()
head = [x for x in keep if any(col.name.endswith("_helmet") for col in x.users_collection)]
if framing == "head" and not head:
    sys.exit("Headshot requested but this core has no helmet region")
# Blender's startup scene brings a camera and a lamp: the picture's camera and lights are ours, set up below
rig.remove_startup_camera_and_lights(bpy.data.objects, bpy.data.batch_remove)
cd = bpy.data.cameras.new("cam")
cd.lens = 85
cam = bpy.data.objects.new("cam", cd)
sc.collection.objects.link(cam)
cam.rotation_euler = (1.5708, 0, 1.5708)
sc.camera = cam
for rot, energy in (((0.8, 0, 2.2), 4), ((1.0, 0, 0.6), 2)):
    s = bpy.data.objects.new("sun", bpy.data.lights.new("sun", "SUN"))
    s.data.energy = energy
    s.rotation_euler = rot
    sc.collection.objects.link(s)
fill = bpy.data.objects.new("fill", bpy.data.lights.new("fill", "POINT"))
rig.set_fill_lamp(fill)
sc.collection.objects.link(fill)
w = bpy.data.worlds.new("w")
w.use_nodes = True
w.node_tree.nodes["Background"].inputs[0].default_value = (0.3, 0.3, 0.32, 1)
sc.world = w
sc.render.engine = "CYCLES"
sc.cycles.device = "CPU"
sc.cycles.samples = 128 if full else 48
sc.cycles.use_denoising = True
scale = 3 if full else 1
sc.render.resolution_x = 700 * scale
sc.render.film_transparent = True
# Khronos PBR Neutral keeps saturated colours (the energy sword's blue, armour paint) where the default AgX washes
# bright ones toward white
sc.view_settings.view_transform = "Khronos PBR Neutral"
sc.view_settings.look = "None"
sc.render.image_settings.file_format = "PNG"
sc.render.image_settings.color_mode = "RGBA"
sc.render.use_file_extension = False


def picture(which, path, phases="", body=None):
    # The camera back from the whole Spartan (body: what it frames) or from its helmet, the picture as tall as that
    # framing's, drawn to path. The more pictures' phases are other_*: the service counts the picture asked for as drawn
    # once its render ends.
    pts = [x.matrix_world @ mathutils.Vector(c) for x in (head if which == "head" else body or keep) for c in x.evaluated_get(depsgraph).bound_box]
    lo = mathutils.Vector([min(p[i] for p in pts) for i in range(3)])
    hi = mathutils.Vector([max(p[i] for p in pts) for i in range(3)])
    c = (lo + hi) / 2
    cam.location = (c.x + (max(hi - lo) * 3.4 if which == "head" else (hi.z - lo.z) * 2.6), c.y, c.z)
    sc.render.resolution_y = (700 if which == "head" else 1000) * scale
    sc.render.filepath = path
    phase(phases + "scene")
    bpy.ops.render.render(write_still=True)
    phase(phases + "render")


def unarmed_neutral_pose():
    # The neutral pose as its own run draws it: no weapon, the neutral stance loaded onto the rest pose
    for x in weapon_of:
        x.hide_render = True
    rig.rest_pose(armature.pose.bones)
    load_clip(rig.find_stance(DATA, DEFAULT_STANCE), "stance")
    sc.frame_set(1)
    bpy.context.view_layer.update()


picture(framing, out)
neutral = False
for which, path, pose in rig.more_pictures(more, framing, armed=bool(weapon) or stance_id != DEFAULT_STANCE):
    if which == "head" and not head:
        continue
    try:
        if pose == "neutral" and not neutral:
            unarmed_neutral_pose()
            neutral = True
        picture(which, path, "other_", body=[x for x in keep if x not in weapon_of] if neutral else None)
        # The service keeps only the more pictures named here, should Blender die before it ends
        print("ISR_DRAWN", f"neutral-{which}" if pose == "neutral" else which, flush=True)
    except Exception as e:  # noqa: BLE001 - the picture asked for is done: a picture not drawn is drawn by its own job
        print("MORE PICTURE FAILED", which, pose, e, flush=True)
        if pose == "neutral" and not neutral:
            break
