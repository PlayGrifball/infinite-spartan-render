"""What a court export decides without Blender: which Forge objects are near the court, which model stands for each,
how each is turned, the space the GLB is in, and the flat colour each material gets. court.py does the Blender part."""
import json
import math
from pathlib import Path
from typing import NamedTuple

# An engine unit is 10 ft; the GLB is in meters.
ENGINE_UNIT_METERS = 3.048

# The court's root, as the rows of a rotation and scale (engine space to Blender's): a quarter turn about z and
# engine units to meters, so Blender holds (-3.048 y, 3.048 x, 3.048 z). The glTF exporter then turns Blender's z-up
# into y-up (x, z, -y), and the file is in the viewer's space: x = film x, y up, z = -film y, in meters, where a film
# position is in feet with film x = -10 engine y and film y = 10 engine x. The court (the map's origin) is the origin.
ROOT = ((0.0, -ENGINE_UNIT_METERS, 0.0), (ENGINE_UNIT_METERS, 0.0, 0.0), (0.0, 0.0, ENGINE_UNIT_METERS))

IDENTITY = ((1.0, 0.0, 0.0), (0.0, 1.0, 0.0), (0.0, 0.0, 1.0))

def read_job(text):
    """The job file the service writes: the map file, the radius (engine units) and whether to compress the meshes."""
    job = json.loads(text)
    radius = float(job.get("Radius") or 0)
    if not job.get("Map") or not math.isfinite(radius) or radius <= 0:
        raise ValueError("a court job needs a Map file and a Radius above 0")
    return str(job["Map"]), radius, bool(job.get("Draco"))


def to_viewer(engine):
    """Where an engine position is in the GLB: the root, then the exporter's y-up."""
    x, y, z = (sum(row[i] * engine[i] for i in range(3)) for row in ROOT)
    return (x, z, -y)


def near(position, radius):
    """Within the radius of the map's origin, measured on the ground (height does not count)."""
    return math.hypot(position[0], position[1]) <= radius


def representation(definition, variant, incorrect):
    """The representation Ekur's Forge map import picks for an object: `definition` is its entry in forge_objects.json,
    `variant` the map object's, `incorrect` whether its id is one of Ekur's INCORRECT_RTGOS. None when it has none."""
    every = (definition or {}).get("representations") or []
    models = [r for r in every if not r["is_rtgo"]]
    matching = [r for r in models if r["name_int"] == variant]
    if (variant == 0 and models) or len(models) == 1:
        return models[0]
    if not matching and len(models) > 1:
        return models[0] if incorrect else models[1]
    if not models and every:
        return every[0]
    return matching[0] if matching else None


def named_geometry(definition, variant):
    """The runtime geometry a map object's variant names, when the definition has several models and the variant names
    none of them (a rock's Small, Medium and Large, a block's sizes; the variant is the game's "default"): the game
    shows that geometry, which carries no materials, so the court shows the model of the same size. Returns its
    representation and the models to choose from, or None when the variant settles the model by itself."""
    every = (definition or {}).get("representations") or []
    models = [r for r in every if not r["is_rtgo"]]
    if variant == 0 or len(models) < 2 or any(r["name_int"] == variant for r in models):
        return None
    named = next((r for r in every if r["is_rtgo"] and r["name_int"] == variant), None)
    return None if named is None else (named, models)


def closest(sizes, target):
    """Which of the sizes (each the extent along x, y and z) is nearest the target; None among them is never it, and
    None is the answer when there is nothing to compare."""
    if target is None:
        return None
    known = [i for i, size in enumerate(sizes) if size is not None]
    return min(known, key=lambda i: sum(abs(a - b) for a, b in zip(sizes[i], target)), default=None)


def model_file(data, model):
    """The model's file in the data folder (models/, else runtime_geo/), or None when the folder lacks it."""
    for folder in ("models", "runtime_geo"):
        path = Path(data, folder, f"{model}.ekur")
        if path.is_file():
            return path
    return None


def parts(sources, variant):
    """The meshes of a model that a map object shows: its variant's permutation, else its region, else all of them."""
    for key in ("permutation_name", "region_name"):
        chosen = [s for s in sources if s.get(key) == variant]
        if chosen:
            return chosen
    return list(sources)


def basis(forward, up):
    """A map object's rotation as the rows of a matrix whose columns are forward, left and up (Ekur's). An object with
    no usable forward and up (none stored, or parallel) is not turned."""
    f, u = _unit(forward), _unit(up)
    if f is None or u is None:
        return IDENTITY
    r = _unit((f[1] * u[2] - f[2] * u[1], f[2] * u[0] - f[0] * u[2], f[0] * u[1] - f[1] * u[0]))
    if r is None:
        return IDENTITY
    return tuple((f[i], -r[i], u[i]) for i in range(3))


def _unit(v):
    size = math.sqrt(sum(c * c for c in v))
    return None if size < 1e-9 else tuple(c / size for c in v)


class Tally:
    """What became of the map's objects within the radius. `placed` are the ones in the GLB (as `instances` nodes, one
    for each mesh of an object); `skipped` the ones whose model file the data folder lacks; the rest have nothing to
    show (Forge's own markers, such as spawns, and blockers, which the game does not draw)."""

    def __init__(self):
        self.objects = self.placed = self.skipped = self.instances = 0
        self.models = set()
        self.missing = set()

    def summary(self):
        return f"ISR_COURT objects {self.objects} placed {self.placed} skipped {self.skipped} models {len(self.models)} instances {self.instances}"

    def problem(self):
        """Why this is no court to keep, or None: a result with nothing of the map in it is never cached."""
        if self.objects == 0:
            return "The map has no objects within the radius."
        if not self.models:
            return "None of the models of the map's objects are in the data folder."
        if self.placed == 0:
            return "None of the map's objects within the radius has a mesh."
        return None


def export_options(path, draco):
    """What the glTF exporter is asked for: the selected objects as one GLB whose materials are flat colours (Look).
    No textures, so no texture coordinates, and no vertex colours. Draco makes the file several times smaller, but a
    three.js GLTFLoader reads it only with a DRACOLoader set."""
    return {
        "filepath": path, "export_format": "GLB", "use_selection": True, "export_apply": False, "export_animations": False,
        "export_materials": "EXPORT", "export_image_format": "NONE", "export_texcoords": False,
        "export_vertex_color": "NONE", "export_skins": False, "export_morph": False,
        "export_draco_mesh_compression_enable": bool(draco),
    }


class Look(NamedTuple):
    """A material as the GLB carries it: one colour (linear), no textures. `alpha` below 1 is see-through, and
    `emissive` is the colour it glows with (black for none)."""
    color: tuple
    roughness: float = 0.8
    metallic: float = 0.0
    emissive: tuple = (0.0, 0.0, 0.0)
    alpha: float = 1.0

    def name(self):
        """Named after what it looks like, so two materials that look the same are one in the file."""
        text = "court-" + _hex(self.color) + f"-r{round(self.roughness * 100):02d}-m{round(self.metallic * 100):02d}"
        if any(self.emissive):
            text += "-e" + _hex(self.emissive)
        return text if self.alpha >= 1 else text + f"-a{round(self.alpha * 100):02d}"


# A material nothing is known of (its shader is not one Ekur reads), and a see-through one of those.
NEUTRAL = Look((0.5, 0.5, 0.5))
GLASS = Look((0.55, 0.7, 0.75), roughness=0.1, alpha=0.25)
# Forge's water objects (a water plane is often a court's floor) have a shader Ekur does not read either.
WATER = Look((0.45, 0.62, 0.72), roughness=0.1)
WATER_CATEGORY = "Water"
# Forge's blockers stop players, vehicles or one team, and the game draws none of them.
BLOCKER_CATEGORY = "Blockers"
# Decals lie on another surface and show a picture: as a flat colour they would hide what is under them.
DECALS = ("Decal", "ColorDecal", "ColorTintDecal")
# A mask picture has a layer in each of its red, green and blue.
LAYERS_A_MASK = 3


def _hex(color):
    return "".join(f"{round(_clamp(c) * 255):02x}" for c in color)


def _clamp(value, low=0.0, high=1.0):
    return min(high, max(low, float(value)))


def _mix(a, b, t):
    return tuple(x + (y - x) * t for x, y in zip(a, b))


def linear(srgb):
    """An sRGB-encoded value as the linear one a glTF colour factor is."""
    c = _clamp(srgb)
    return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4


def read_json(path):
    """A file of the data folder, or None when the folder lacks it or it is not JSON."""
    try:
        return json.loads(Path(path).read_text())
    except (OSError, ValueError):
        return None


def bitmap_file(data, bitmap):
    """A bitmap's picture in the data folder (Ekur's dump names the ones with an alpha channel _t), or None."""
    for suffix in ("_0.png", "_0_t.png"):
        path = Path(data, "bitmaps", f"{bitmap}{suffix}")
        if path.is_file():
            return path
    return None


def category_models(categories, name, inside=False):
    """The models of the objects Forge lists under a category of that name, at any depth (forge_objects.json's
    root_categories). A map names an object by another id than the list does: the model is what they share."""
    found = set()
    for category in categories or []:
        here = inside or category.get("name") == name
        if here:
            found |= {str(rep["model"]) for entry in category.get("objects") or [] for rep in entry.get("representations") or []}
        found |= category_models(category.get("sub_categories"), name, here)
    return found


def style_reference(stylelist, style):
    """The style file a model's material takes its layers from: the one the object's representation names, else the
    style list's default (Ekur's choice)."""
    entry = ((stylelist or {}).get("styles") or {}).get(str(style)) or (stylelist or {}).get("default_style") or {}
    return entry.get("reference")


def _layer_in(intention, region, common):
    for layers in ((region or {}).get("layers") or {}, (common or {}).get("layers") or {}):
        if layers.get(intention):
            return layers[intention]
    return None


def _layer_at(region, index):
    return next((layer for layer in ((region or {}).get("layers") or {}).values() if layer.get("index") == index), None)


def intention_layer(intention, region, common, entries, old=False, index=0):
    """The layer a style gives an intention, as Ekur finds it: in the material's region, else the style's common
    region, else the globals (through their fallback; an old-system style takes its region's layer of that index)."""
    intention = str(intention)
    seen = set()
    while intention not in seen:
        seen.add(intention)
        found = _layer_in(intention, region, common)
        entry = (entries or {}).get(intention)
        if found or not entry:
            return found
        if old or not entry.get("fallback"):
            return (old and _layer_at(region, index)) or entry.get("layer")
        intention = str(entry["fallback"])
    return None


INTENTIONS = ("base_intention", "mask0_red_intention", "mask0_green_intention", "mask0_blue_intention",
              "mask1_red_intention", "mask1_green_intention", "mask1_blue_intention")


def style_layers(info, coating, entries, any_region, old=False):
    """The layers of a layered material, in the order its masks show them (the base, then mask 0's red, green and
    blue, then mask 1's): `info` is the material's style_info, `coating` its style file, `entries` the globals'."""
    regions = (coating or {}).get("regions") or {}
    region, common = regions.get(str(info.get("region_name"))), regions.get(str(any_region))
    count = int(info.get("supported_layers") or 0)
    if region and old and len(region.get("layers") or {}) > count:
        count = len(region["layers"])
    return [intention_layer(info.get(key, 0), region, common, entries, old, i) for i, key in enumerate(INTENTIONS[:count])]


def forge_layer(layer, choice, swatches, palette):
    """A layer as a map's own material changes it. `choice` is the map's layer (Ekur's ForgeLayer): its swatch
    replaces the layer (none chosen keeps the model's), its colour, when it is one of the palette's, replaces the
    swatch's as far as its intensity says, its roughness scales the swatch's, and metal can be forced on or off."""
    chosen = swatches.get(choice.swatch) if choice.swatch else None
    if chosen is None and layer is None:
        return None
    result = dict(chosen or layer)
    if chosen is None:
        return result
    if 0 <= choice.color < len(palette):
        result["mid_color"] = _mix(result["mid_color"], palette[choice.color], _clamp(choice.color_intensity))
    for key in ("roughness_white", "roughness_black"):
        result[key] = _clamp(result.get(key, 0.8) * choice.roughness)
    if choice.force_metallic:
        result["metallic"] = 1.0
    elif choice.force_off_metallic:
        result["metallic"] = 0.0
    result["disabled"] = False
    return result


def layer_look(layer):
    """A layer as one colour: its middle colour (a layer's gradient runs bottom, middle, top), the middle of its
    roughness range, and a glow of its own colour when it is emissive."""
    color = tuple(_clamp(c) for c in layer["mid_color"])
    glow = _clamp(layer.get("emissive_amount") or 0.0)  # the game's amounts go far above 1: a glTF factor does not
    roughness = (_clamp(layer.get("roughness_white", 0.8)) + _clamp(layer.get("roughness_black", 0.8))) / 2
    return Look(color, roughness=round(roughness, 2), metallic=round(_clamp(layer.get("metallic") or 0.0), 2),
                emissive=tuple(c * glow for c in color))


def layer_shares(covers, count):
    """How much of a layered material each of its `count` layers shows. `covers` is how much of the surface each
    mask channel covers (mask 0's red, green, blue, then mask 1's; a missing mask covers nothing): a layer shows
    where its channel is and no later layer's is, and the base shows the rest."""
    covers = [_clamp(c) for c in list(covers)[:max(count - 1, 0)]]
    covers += [0.0] * (max(count - 1, 0) - len(covers))
    return [cover * math.prod(1.0 - c for c in covers[i:]) for i, cover in enumerate([1.0] + covers)][:count]


def main_look(layers, covers):
    """The look a layered material is painted with: the one that shows on most of it (a flat colour cannot mix, say,
    a floor and its lines). A layer that is missing or disabled shows nowhere and hides nothing, whatever its mask
    channel holds, and layers that look the same count together. None when no layer shows."""
    shown = [bool(layer) and not layer.get("disabled") for layer in layers]
    covers = [cover if on else 0.0 for cover, on in zip(list(covers) + [0.0] * len(layers), shown[1:])]
    shares = {}
    for share, layer, on in zip(layer_shares(covers, len(layers)), layers, shown):
        if on:
            look = layer_look(layer)
            shares[look] = shares.get(look, 0.0) + share
    return max(shares, key=shares.get) if shares else None


class Materials:
    """Decides how each material of a court looks. `blender` is what court.py gives it: image_mean(path) (the mean
    red, green, blue and alpha of a picture as stored, or None), new_material(name, look), paint(object, slot,
    material) and any_region (Ekur's name for a style's common region). `custom` are the map's own materials (Ekur's
    ForgeMat), which its objects name by material_id, and `categories` Forge's object categories (forge_objects.json's
    root_categories), which say what is water."""

    def __init__(self, data, categories, custom, blender):
        self.data = data
        self.blender = blender
        self.water = category_models(categories, WATER_CATEGORY)
        forge_materials = read_json(Path(data, "forge_materials.json")) or {}
        self.swatches = {entry["name"]: entry["layer"] for entry in (forge_materials.get("layers") or {}).values()}
        self.palette = [tuple(color) for color in forge_materials.get("colors") or []]
        self.entries = (read_json(Path(data, "globals.json")) or {}).get("entries") or {}
        self.custom = {material.name: material for material in custom or [] if material.name}
        self.looks = {}
        self.made = {}
        self.means = {}

    def mean(self, bitmap):
        """The mean of a bitmap's picture, read once; None when the data folder lacks it."""
        if bitmap not in self.means:
            path = None if bitmap is None else bitmap_file(self.data, bitmap)
            self.means[bitmap] = None if path is None else self.blender.image_mean(str(path))
        return self.means[bitmap]

    def covers(self, textures):
        """How much of a layered material each mask channel covers: the masks' means."""
        covers = []
        for mask in ("Mask0", "Mask1"):
            mean = self.mean(textures.get(mask))
            covers += list(mean[:3]) if mean else [0.0] * LAYERS_A_MASK
        return covers

    def layered(self, material, style, custom):
        """The style's layers, repainted by the map's own material, and of those the look that shows most."""
        info = material.get("style_info") or {}
        reference = style_reference(read_json(Path(self.data, "stylelists", f"{info.get('stylelist')}.json")), style)
        coating = None if reference is None else read_json(Path(self.data, "styles", f"{reference}.json"))
        layers = style_layers(info, coating, self.entries, self.blender.any_region, old="_" in str(reference))
        for i, choice in enumerate(custom.layers if custom else []):
            if i < len(layers):
                layers[i] = forge_layer(layers[i], choice, self.swatches, self.palette)
        return main_look(layers, self.covers(material.get("textures") or {})) or NEUTRAL

    def diffuse(self, material):
        mean = self.mean((material.get("textures") or {}).get("Color"))
        return NEUTRAL if mean is None else Look(tuple(round(linear(c), 4) for c in mean[:3]))

    def glowing(self, material):
        info = material.get("illum_info") or {}
        color = tuple(_clamp(c) for c in info.get("color") or (1.0, 1.0, 1.0))
        return Look(color, emissive=tuple(c * _clamp(info.get("intensity", 1.0)) for c in color))

    def decide(self, name, style, custom):
        """A material's look by the kind of shader the data says it has; None for one that is not shown."""
        material = read_json(Path(self.data, "materials", f"{name}.json"))
        kind = (material or {}).get("shader_type")
        if kind in DECALS:
            return None
        if kind == "Layered" and material.get("style_info"):
            return self.layered(material, style, custom)
        if kind == "Diffuse":
            return self.diffuse(material)
        if kind == "SelfIllum":
            return self.glowing(material)
        return NEUTRAL if (material or {}).get("alpha_blend_mode", "Opaque") == "Opaque" else GLASS

    def look(self, name, style, material_id):
        """The look of a model's material on an object: `name` is the material's (Blender may have numbered it),
        `style` the object's representation's and `material_id` the map's own material for it (0 for none). None for
        a material that is not shown (a decal)."""
        key = (str(name).split(".")[0], style, material_id if material_id in self.custom else 0)
        if key not in self.looks:
            self.looks[key] = self.decide(key[0], style, self.custom.get(key[2]))
        return self.looks[key]

    def material(self, look):
        """The Blender material of a look: one for each look, shared by everything that looks so."""
        name = look.name()
        if name not in self.made:
            self.made[name] = self.blender.new_material(name, look)
        return self.made[name]

    def looks_of(self, mesh, rep, item):
        """The look of each material slot of a mesh on a map object (a mesh always has one to paint; one without a
        material is neutral, and a water object is water all over). None when none of its materials is shown: such a
        mesh is not worth placing."""
        slots = list(mesh.material_slots) or [None]
        if str(rep.get("model")) in self.water:
            return [WATER] * len(slots)
        style, material_id = rep.get("style", 0), getattr(item, "material_id", 0)
        looks = [self.look(slot.material.name, style, material_id) if slot and slot.material else NEUTRAL for slot in slots]
        return looks if any(looks) else None

    def dress(self, instance, looks):
        """Paints an instance of a mesh, slot by slot, on its object: the mesh stays shared by objects of other
        materials. A decal beside materials that are shown is there, and not seen."""
        for slot, look in enumerate(looks):
            self.blender.paint(instance, slot, self.material(look or HIDDEN))


# What a decal beside materials that are shown becomes.
HIDDEN = Look((0.0, 0.0, 0.0), alpha=0.0)


class Court:
    """Puts a map's objects into Blender. `blender` is what court.py gives it of Blender and Ekur:
    import_model(path) (a model's mesh objects), new_object(name, mesh), the masters and court collections, the
    blockers (material names) and incorrect (object ids) lists of Ekur's constants, quaternion(rows), and
    moved(position, location, scale, quaternion): a position plus a mesh's own offset, scaled and turned, and
    size(mesh): its extent along x, y and z. `materials` (a Materials) paints what is placed; without it the court is
    bare geometry. `unseen` are the models of objects the game never draws (Forge's blockers): they are not placed."""

    def __init__(self, data, definitions, blender, materials=None, unseen=()):
        self.data = data
        self.definitions = definitions
        self.blender = blender
        self.materials = materials
        self.unseen = set(unseen)
        self.imported = {}
        self.chosen = {}
        self.tally = Tally()

    def sources(self, model):
        """The model's meshes, imported once into the masters collection (which is not exported: the court's objects
        share its meshes); None when the data folder lacks its file."""
        if model not in self.imported:
            path = model_file(self.data, model)
            meshes = None if path is None else list(self.blender.import_model(str(path)))
            for mesh in meshes or []:
                for collection in list(mesh.users_collection):
                    collection.objects.unlink(mesh)
                self.blender.masters.objects.link(mesh)
            # The masters keep the materials of the import: an instance is painted on its own object (Materials.dress).
            self.imported[model] = meshes
        return self.imported[model]

    def size(self, model, variant):
        """How big what a model shows for a variant is (the extent along x, y and z); None when the data folder lacks
        the model or it has no mesh."""
        sizes = [self.blender.size(mesh) for mesh in parts(self.sources(model) or [], variant) if mesh.data is not None]
        return tuple(max(axis) for axis in zip(*sizes)) if sizes else None

    def shown(self, item):
        """The representation a map object shows: Ekur's choice, but among several models none of which the variant
        names, the one as big as the runtime geometry the variant does name (Ekur takes the second, so a small rock
        came out as its medium one, four times the size). Without that geometry to measure, Ekur's choice stands."""
        key = (item.global_id, item.variant)
        if key not in self.chosen:
            definition = self.definitions.get(str(item.global_id))
            rep = representation(definition, item.variant, item.global_id in self.blender.incorrect)
            named = named_geometry(definition, item.variant)
            if named:
                geometry, models = named
                same = closest([self.size(str(model["model"]), item.variant) for model in models],
                               self.size(str(geometry["model"]), item.variant))
                rep = rep if same is None else models[same]
            self.chosen[key] = rep
        return self.chosen[key]

    def blocker(self, mesh):
        return any(slot.material and slot.material.name in self.blender.blockers for slot in mesh.material_slots)

    def place(self, item, rep, meshes):
        """One object of the map: an instance of each of its meshes, where the map puts it. How many were placed."""
        quat = self.blender.quaternion(basis(item.rotation_forward, item.rotation_up))
        count = 0
        for mesh in parts(meshes, item.variant):
            if mesh.data is None or self.blocker(mesh):
                continue
            looks = self.materials.looks_of(mesh, rep, item) if self.materials else []
            if looks is None:
                continue
            instance = self.blender.new_object(str(rep["name"]), mesh.data)  # the mesh is shared: one copy a model in the file
            instance.location = self.blender.moved(item.position, mesh.location, item.scale, quat)
            instance.rotation_mode = "QUATERNION"
            instance.rotation_quaternion = quat
            instance.scale = item.scale
            if looks:
                self.materials.dress(instance, looks)
            self.blender.court.objects.link(instance)
            count += 1
        return count

    def add(self, objects, radius):
        """Every object of the map within the radius; the tally says what became of them."""
        for item in objects:
            if not near(item.position, radius):
                continue
            self.tally.objects += 1
            rep = self.shown(item)
            if rep is None or str(rep["model"]) in self.unseen:
                continue
            model = str(rep["model"])
            meshes = self.sources(model)
            if meshes is None:
                self.tally.skipped += 1
                self.tally.missing.add(model)
                continue
            self.tally.models.add(model)
            count = self.place(item, rep, meshes)
            self.tally.instances += count
            self.tally.placed += 1 if count else 0
        return self.tally

    def root_all(self, root):
        """Everything placed becomes a child of the root, which carries the court into the viewer's space (ROOT)."""
        self.blender.court.objects.link(root)
        for placed in list(self.blender.court.objects):
            if placed is not root:
                placed.parent = root
