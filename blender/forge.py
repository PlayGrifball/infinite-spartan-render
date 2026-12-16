"""What a court export decides without Blender: which Forge objects are near the court, which model stands for each,
how each is turned, the space the GLB is in, and how each material is shown: baked from the graph Ekur builds for it,
or a flat stand-in when the data does not describe it. court.py does the Blender part."""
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
    """The job file the service writes: the map file, the radius (engine units; none is the whole map, a radius
    without end) and whether to compress the meshes."""
    job = json.loads(text)
    radius = math.inf if job.get("Radius") is None else float(job["Radius"])
    if not job.get("Map") or math.isnan(radius) or radius <= 0:
        raise ValueError("a court job needs a Map file and, when it has a Radius, one above 0")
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
        # Of the objects: `reaching` have their origin beyond the radius and stand partly within it, `unseen` are
        # ones the game never draws, and `unreadable` have a position, scale or rotation that is no usable number.
        self.reaching = self.unseen = self.unreadable = 0

    def summary(self):
        return f"ISR_COURT objects {self.objects} placed {self.placed} skipped {self.skipped} models {len(self.models)} instances {self.instances}"

    def problem(self):
        """Why this is no court to keep, or None: a result with nothing of the map in it is never cached."""
        if self.objects == 0:
            return "The map has no objects within the radius."
        if not self.models and not self.skipped:
            return "None of the map's objects within the radius has anything to show."
        if not self.models:
            return "None of the models of the map's objects are in the data folder."
        if self.placed == 0:
            return "None of the map's objects within the radius has a mesh."
        return None

    def notes(self):
        """What the summary line does not say, for the export's log."""
        return [f"Objects beyond the radius that reach within it: {self.reaching}; never drawn (blockers): {self.unseen}; "
                f"with an unusable position, scale or rotation: {self.unreadable}"]


class Limits(NamedTuple):
    """How much one court may be, from the job file (MaxObjects, MaxPictures, MaxPixels; 0 or left out: no limit):
    the map's objects within the radius, the pictures baked for them and those pictures' pixels together. A court is
    the part of a map around its origin; a whole map at a large radius would bake for the better part of an hour."""
    objects: int = 0
    pictures: int = 0
    pixels: int = 0


def read_limits(text):
    """The limits in the job file the service writes."""
    job = json.loads(text)
    return Limits(*(max(int(job.get(key) or 0), 0) for key in ("MaxObjects", "MaxPictures", "MaxPixels")))


def over(limits, objects=0, pictures=0, pixels=0):
    """Why a court of that many objects, pictures and pixels is more than one court may be (a reason the caller is
    told: asking again would not help, a smaller radius would), or None."""
    if limits.objects and objects > limits.objects:
        return f"The map has {objects} objects within the radius, more than the {limits.objects} a court may have: ask for a smaller radius."
    if limits.pictures and pictures > limits.pictures:
        return f"The court needs {pictures} baked pictures, more than the {limits.pictures} a court may have: ask for a smaller radius."
    if limits.pixels and pixels > limits.pixels:
        return (f"The court's baked pictures come to {round(pixels / 1e6)} megapixels, more than the {round(limits.pixels / 1e6)} "
                "a court may have: ask for a smaller radius.")
    return None


def bake_plan(skins):
    """What baking the skins takes, before any of it is done: how many pictures (a skin that may glow has a second
    one, its emission) and how many pixels they have together."""
    pictures = pixels = 0
    for skin in skins:
        passes = 2 if any(paint.graph.glow for paint in skin.paints.values()) else 1
        pictures += passes
        pixels += passes * picture_size(skin.area, nearest(skin.instances)) ** 2
    return pictures, pixels


# How long Ekur's reader may take over a map file (seconds; a real one takes about one): the file is anyone's bytes.
MAP_SECONDS = 60
# Beyond this (engine units, or times its size) a map object's position or scale is no real one.
FURTHEST = 1e6


def usable(item):
    """Whether a map object's position, scale and rotation are numbers a model can be placed by: a NaN or an
    infinity would go into the file as it is, and no viewer reads such a file."""
    try:
        values = [float(value) for part in (item.position, item.scale, item.rotation_forward, item.rotation_up) for value in part]
    except (TypeError, ValueError):
        return False
    return all(math.isfinite(value) and abs(value) <= FURTHEST for value in values)


def blocker_name(name, blockers):
    """Whether a material is one of Ekur's blocker materials, whatever number Blender gave its copy."""
    return str(name).split(".")[0] in blockers


def union(boxes):
    """The box around boxes (each its lowest and its highest corner), or None without any."""
    boxes = list(boxes)
    if not boxes:
        return None
    return (tuple(min(low[i] for low, _ in boxes) for i in range(3)), tuple(max(high[i] for _, high in boxes) for i in range(3)))


def corners(box):
    """The eight corners of a box (its lowest and its highest corner)."""
    return [(box[i][0], box[j][1], box[k][2]) for i in (0, 1) for j in (0, 1) for k in (0, 1)]


def _cross(o, a, b):
    return (a[0] - o[0]) * (b[1] - o[1]) - (a[1] - o[1]) * (b[0] - o[0])


def _hull(points):
    """The convex outline of points on the ground, counter-clockwise."""
    points = sorted(set(points))
    if len(points) < 3:
        return points
    halves = []
    for run in (points, points[::-1]):
        half = []
        for point in run:
            while len(half) >= 2 and _cross(half[-2], half[-1], point) <= 0:
                half.pop()
            half.append(point)
        halves.append(half[:-1])
    return halves[0] + halves[1]


def _to_segment(a, b):
    """How far the origin is from the stretch between two points on the ground."""
    dx, dy = b[0] - a[0], b[1] - a[1]
    length = dx * dx + dy * dy
    t = 0.0 if length == 0 else _clamp(-(a[0] * dx + a[1] * dy) / length)
    return math.hypot(a[0] + t * dx, a[1] + t * dy)


def ground_distance(points):
    """How far the map's origin is, on the ground, from what the points span (their convex outline; height does not
    count): 0 when it stands over the origin."""
    outline = _hull([(float(point[0]), float(point[1])) for point in points])
    if not outline:
        return math.inf
    edges = list(zip(outline, outline[1:] + outline[:1]))
    if len(outline) >= 3 and all(_cross(a, b, (0.0, 0.0)) >= 0 for a, b in edges):
        return 0.0
    return min(_to_segment(a, b) for a, b in edges)


def measure(box, permutation, region):
    """One mesh of a model as the court measures it, and as the measures file keeps it: its box in the model and
    the variant names it is shown for."""
    return {"box": [list(box[0]), list(box[1])], "permutation_name": permutation, "region_name": region}


def read_measures(text):
    """The models measured by an earlier export ({model: its meshes' measures}); nothing from a file that is not
    one, so a damaged file only costs the time to measure again."""
    try:
        kept = json.loads(text)
        return {str(model): [measure(m["box"], m.get("permutation_name"), m.get("region_name")) for m in meshes]
                for model, meshes in kept.items() if all(len(m["box"]) == 2 and all(len(corner) == 3 for corner in m["box"]) for m in meshes)}
    except (ValueError, TypeError, KeyError, AttributeError):
        return {}


def write_measures(measured):
    """The measures file: every model that was measured and is in the data folder."""
    return json.dumps({model: meshes for model, meshes in measured.items() if meshes is not None})


# Blend modes that hide what is behind them; a material of any other is see-through, as far as the data says.
OPAQUE_BLENDS = ("Opaque", "DecalOpaque")


def blended(material, paint):
    """A baked paint as the material's blend mode shows it: an opaque material's as it is; one that blends keeps
    its baked colours and is see-through (that it blends is in the data, how much is not, and the bake has no
    alpha), which is not the game's own look, but hides nothing behind it as an opaque one would."""
    blend = (material or {}).get("alpha_blend_mode") or "Opaque"
    if blend in OPAQUE_BLENDS:
        return paint
    return paint._replace(look=paint.look._replace(alpha=SEE_THROUGH.alpha), why=f"{paint.why}, see-through: it blends ({blend})", real=False)


JPEG_QUALITY = 85


def export_options(path, draco):
    """What the glTF exporter is asked for: the selected objects as one GLB with their materials, the baked pictures
    as JPEG (a stock three.js GLTFLoader reads those) and the texture coordinates they are read through; no vertex
    colours. Draco makes the meshes several times smaller, but a GLTFLoader reads them only with a DRACOLoader set."""
    return {
        "filepath": path, "export_format": "GLB", "use_selection": True, "export_apply": False, "export_animations": False,
        "export_materials": "EXPORT", "export_image_format": "JPEG", "export_jpeg_quality": JPEG_QUALITY, "export_texcoords": True,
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


# A material nothing is known of (its shader is not one Ekur reads) is a plain grey, never a made-up colour; one that
# blends is that grey, see-through (that it blends is in the data, how much is not).
NEUTRAL = Look((0.5, 0.5, 0.5))
SEE_THROUGH = Look((0.5, 0.5, 0.5), alpha=0.25)
# Forge's water objects have no material in the data at all.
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


# A layer's colours: its gradient picture runs from the bottom one through the middle one to the top one.
GRADIENT = ("top_color", "mid_color", "bot_color")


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
        for key in GRADIENT:
            if key in result:
                result[key] = _mix(result[key], palette[choice.color], _clamp(choice.color_intensity))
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


class Graph(NamedTuple):
    """A material Ekur builds a shader graph for, as an object shows it: the material, the style of the object's
    representation and the map's own material that repaints it (0 for none). Blender bakes its colours into a picture;
    `glow` says it may give off light, so its emission is baked as well."""
    name: str
    style: int
    custom: int
    glow: bool = False


class Paint(NamedTuple):
    """How one material of an object is shown. `look` is the flat part, and all of it without a `graph`; with one the
    colour is the picture baked from the graph, and the look gives the roughness and metal. `real` says whether that
    is the game's own look, and `why` what it was made from, or what the data lacks."""
    look: Look
    why: str
    real: bool = True
    graph: Graph = None


class Skin:
    """A mesh in one set of baked materials: the graphs of its baked slots, the paint of each, the objects that wear
    it and the largest surface (m2) one of them shows of it."""

    def __init__(self, mesh, paints):
        self.mesh = mesh
        self.paints = paints
        self.instances = []
        self.area = 0.0


# A baked picture has this many texels along a meter of a square as large as the surface, within these sizes.
TEXELS_A_METER = 32
SMALLEST_PICTURE, LARGEST_PICTURE = 64, 1024


# Within this many meters of the map's origin (the court and what stands at it) a picture has all its texels; further
# out as many fewer as it is further: at twice as far half along a meter, which is what a viewer at the court sees of it.
CLOSE_METERS = 150.0


def picture_size(area, distance=0.0):
    """The side of the picture a surface of that many m2 is baked into, for the nearest object that shows it
    `distance` meters from the map's origin on the ground: a power of two, and never above the largest, so a
    court's pictures stay a few MB however large its objects are."""
    texels = TEXELS_A_METER * min(1.0, CLOSE_METERS / distance) if distance > 0 else TEXELS_A_METER
    size = SMALLEST_PICTURE
    while size < LARGEST_PICTURE and size < math.sqrt(max(area, 0.0)) * texels:
        size *= 2
    return size


def nearest(instances):
    """How far from the map's origin the nearest of the objects is (meters, on the ground; an object that does not
    say is at the origin)."""
    return min((float(instance.get("distance", 0.0)) for instance in instances), default=0.0)


def picture_glow(layer):
    """A layer whose glow fits a picture: the game's emissive amounts go far above 1, which a baked picture can only
    show as white, so the layer glows with its own colour at most."""
    if not layer or (layer.get("emissive_amount") or 0.0) <= 1.0:
        return layer
    return dict(layer, emissive_amount=1.0)


def restyle(style, custom, swatches):
    """A style as a map's own material changes it beyond the layers: its grime swatch (none chosen keeps the
    style's) and how much grime and scratching shows."""
    if custom is None:
        return style
    return dict(style, grime_swatch=swatches.get(custom.grime) or style.get("grime_swatch"),
                grime_amount=custom.grime_amount, scratch_amount=custom.scratch_amount)


class Materials:
    """Decides how each material of a court looks. `blender` is what court.py gives it: image_mean(path) (the mean
    red, green, blue and alpha of a picture as stored, or None), new_material(name, look, pictures) (pictures: what a
    bake gave, or None for a flat colour), paint(object, slot, material), areas(mesh, scale) (the surface in m2 of each
    material slot of a mesh at an object's scale), bake(mesh, graphs, size, glow) (the pictures of a mesh's slots
    {slot: Graph}) and any_region (Ekur's name for a style's common region). `custom` are the map's own materials
    (Ekur's ForgeMat), which its objects name by material_id, and `categories` Forge's object categories
    (forge_objects.json's root_categories), which say what is water."""

    def __init__(self, data, categories, custom, blender):
        self.data = data
        self.blender = blender
        self.water = category_models(categories, WATER_CATEGORY)
        forge_materials = read_json(Path(data, "forge_materials.json")) or {}
        self.swatches = {entry["name"]: entry["layer"] for entry in (forge_materials.get("layers") or {}).values()}
        self.palette = [tuple(color) for color in forge_materials.get("colors") or []]
        self.entries = (read_json(Path(data, "globals.json")) or {}).get("entries") or {}
        self.custom = {material.name: material for material in custom or [] if material.name}
        self.paints = {}
        self.made = {}
        self.means = {}
        self.skins = {}
        self.surface = {}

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

    def definition(self, name):
        """A material's file in the data folder, or None."""
        return read_json(Path(self.data, "materials", f"{name}.json"))

    def repaint(self, custom, index, layer):
        """A layer of a material's style (its `index` counts from the base) as the map's own material `custom` (an id,
        0 for none) shows it: what Blender puts in Ekur's graph in its place."""
        choice = next(iter(self.custom[custom].layers[index:index + 1]), None) if custom in self.custom else None
        return picture_glow(layer if choice is None else forge_layer(layer, choice, self.swatches, self.palette))

    def restyle(self, custom, style):
        """A style as the map's own material `custom` changes its grime and scratches."""
        return restyle(style, self.custom.get(custom), self.swatches)

    def layered(self, name, material, style, custom):
        """A layered material: its colours are baked from Ekur's graph, with the style's layers repainted by the map's
        own material; one roughness and metal, those of the layer that shows most."""
        info = material.get("style_info") or {}
        reference = style_reference(read_json(Path(self.data, "stylelists", f"{info.get('stylelist')}.json")), style)
        coating = None if reference is None else read_json(Path(self.data, "styles", f"{reference}.json"))
        if coating is None:
            return Paint(NEUTRAL, "its style is not in the data", False)
        layers = style_layers(info, coating, self.entries, self.blender.any_region, old="_" in str(reference))
        layers = [self.repaint(custom, i, layer) for i, layer in enumerate(layers)]
        most = main_look(layers, self.covers(material.get("textures") or {})) or NEUTRAL
        glow = any(layer and not layer.get("disabled") and layer.get("emissive_amount") for layer in layers)
        return blended(material, Paint(Look(WHITE, most.roughness, most.metallic), "baked from its layers", True, Graph(name, style, custom, glow)))

    def diffuse(self, name, material):
        """A material of one colour picture: baked from Ekur's graph (the picture, tinted)."""
        textures = material.get("textures") or {}
        if bitmap_file(self.data, textures.get("Color")) is None:
            return Paint(NEUTRAL, "its colour picture is not in the data", False)
        info = material.get("diffuse_info") or {}
        roughness = (_clamp(info.get("roughness_white", 0.8)) + _clamp(info.get("roughness_black", 0.8))) / 2
        metallic = (_clamp(info.get("metallic_white", 0.0)) + _clamp(info.get("metallic_black", 0.0))) / 2
        return blended(material, Paint(Look(WHITE, round(roughness, 2), round(metallic, 2)), "baked from its colour picture", True,
                                       Graph(name, 0, 0, "Emissive" in textures)))

    def glowing(self, material):
        info = material.get("illum_info") or {}
        color = tuple(_clamp(c) for c in info.get("color") or (1.0, 1.0, 1.0))
        return Paint(Look(color, emissive=tuple(c * _clamp(info.get("intensity", 1.0)) for c in color)), "its own light colour")

    def decide(self, name, style, custom):
        """How a material is shown, by the kind of shader the data says it has; None for one that is not (a decal)."""
        material = None if name in STAND_INS else self.definition(name)
        if material is None:
            return Paint(NEUTRAL, "the game's stand-in for a material it lacks" if name in STAND_INS else "not in the data", False)
        kind = material.get("shader_type")
        if kind in DECALS:
            return None
        if kind == "Layered" and material.get("style_info"):
            return self.layered(name, material, style, custom)
        if kind == "Diffuse":
            return self.diffuse(name, material)
        if kind == "LayeredLevel":
            return Paint(Look(WHITE), "baked from its layers", True, Graph(name, style, 0))
        if kind == "SelfIllum":
            return self.glowing(material)
        blend = material.get("alpha_blend_mode", "Opaque")
        return Paint(NEUTRAL if blend == "Opaque" else SEE_THROUGH, f"its shader is not in the data ({kind}, {blend})", False)

    def paint_of(self, name, style, material_id):
        """How a model's material is shown on an object: `name` is the material's (Blender may have numbered it),
        `style` the object's representation's and `material_id` the map's own material for it (0 for none). None for
        a material that is not shown (a decal)."""
        key = (str(name).split(".")[0], style, material_id if material_id in self.custom else 0)
        if key not in self.paints:
            self.paints[key] = self.decide(*key)
        return self.paints[key]

    def material(self, look, pictures=None, skin=None):
        """The Blender material of a look: one for each look, shared by everything that looks so; a baked one is its
        skin's alone."""
        name = look.name() if skin is None else f"{look.name()}-t{skin}"
        if name not in self.made:
            self.made[name] = self.blender.new_material(name, look, pictures)
        return self.made[name]

    def paints_of(self, mesh, rep, item):
        """The paint of each material slot of a mesh on a map object (a mesh always has one to paint; one without a
        material is neutral, and a water object is neutral all over: Forge's water has no material in the data). None
        when none of its materials is shown: such a mesh is not worth placing."""
        slots = list(mesh.material_slots) or [None]
        if str(rep.get("model")) in self.water:
            return [WATER] * len(slots)
        style, material_id = rep.get("style", 0), getattr(item, "material_id", 0)
        paints = [self.paint_of(slot.material.name, style, material_id) if slot and slot.material else NO_MATERIAL for slot in slots]
        return paints if any(paints) else None

    def dress(self, instance, mesh, paints, scale):
        """Paints an instance of a mesh, slot by slot, on its object: the mesh stays shared by objects of other
        materials. A flat slot is painted now, a baked one once its picture is (bake); a decal beside materials that
        are shown is there, and not seen. The surface of each is counted for the report."""
        areas = list(self.blender.areas(mesh, scale))
        baked = {}
        for slot, paint in enumerate(paints):
            area = areas[slot] if slot < len(areas) else 0.0
            if paint is None:
                self.blender.paint(instance, slot, self.material(HIDDEN))
                continue
            name = mesh.material_slots[slot].material.name.split(".")[0] if slot < len(mesh.material_slots) and mesh.material_slots[slot].material else "-"
            key = (name, paint.why, paint.real)
            self.surface[key] = self.surface.get(key, 0.0) + area
            if paint.graph is None:
                self.blender.paint(instance, slot, self.material(paint.look))
            else:
                baked[slot] = (paint, area)
        if baked:
            key = (mesh.name, tuple((slot, paint.graph) for slot, (paint, _) in baked.items()))
            skin = self.skins.setdefault(key, Skin(mesh, {slot: paint for slot, (paint, _) in baked.items()}))
            skin.instances.append(instance)
            skin.area = max(skin.area, sum(area for _, area in baked.values()))

    def bake(self):
        """Bakes each skin's picture, as large as the largest surface an object shows of it needs, and paints the
        objects that wear it. How many pictures were baked."""
        for number, skin in enumerate(self.skins.values()):
            graphs = {slot: paint.graph for slot, paint in skin.paints.items()}
            pictures = self.blender.bake(skin.mesh, graphs, picture_size(skin.area, nearest(skin.instances)), any(graph.glow for graph in graphs.values()))
            for instance in skin.instances:
                for slot, paint in skin.paints.items():
                    self.blender.paint(instance, slot, self.material(paint.look, pictures, number))
        return len(self.skins)

    def report(self):
        """What the court's surface is made of, largest first: a line for each material and reason, saying whether it
        is the game's own look (real) or a neutral stand-in (fallback), over how many m2."""
        rows = sorted(self.surface.items(), key=lambda row: -row[1])
        lines = [f"ISR_COURT_MATERIAL {'real' if real else 'fallback'} {area:.0f} {name} {why}" for (name, why, real), area in rows]
        real = sum(area for (_, _, real), area in rows if real)
        return lines + [f"ISR_COURT_SURFACE real {real:.0f} fallback {sum(self.surface.values()) - real:.0f}"]


WHITE = (1.0, 1.0, 1.0)
# What a decal beside materials that are shown becomes.
HIDDEN = Look((0.0, 0.0, 0.0), alpha=0.0)
# The game's own stand-in for a material it could not load (shaders\missingruntime, a checker picture): some models'
# default materials are it in the data, the alpine rocks' among them.
STAND_INS = ("4349481",)
NO_MATERIAL = Paint(NEUTRAL, "the mesh has no material", False)
WATER = Paint(NEUTRAL, "Forge water: no material in the data", False)


class Court:
    """Puts a map's objects into Blender. `blender` is what court.py gives it of Blender and Ekur:
    import_model(path) (a model's mesh objects), new_object(name, mesh), the masters and court collections, the
    blockers (material names) and incorrect (object ids) lists of Ekur's constants, quaternion(rows), and
    moved(position, location, scale, quaternion): a position plus a mesh's own offset, scaled and turned, and
    box(mesh): its lowest and its highest corner in its model, at the mesh's own offset; and optionally measures:
    the models an earlier export measured (read_measures), which are then not read again just to be measured. `materials` (a Materials) paints what is placed; without it the court is
    bare geometry. `unseen` are the models of objects the game never draws (Forge's blockers): they are not placed."""

    def __init__(self, data, definitions, blender, materials=None, unseen=()):
        self.data = data
        self.definitions = definitions
        self.blender = blender
        self.materials = materials
        self.unseen = set(unseen)
        self.imported = {}
        self.measured = dict(getattr(blender, "measures", None) or {})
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
        box = self.box(model, variant)
        return None if box is None else tuple(high - low for low, high in zip(*box))

    def measures(self, model):
        """The measures of a model's meshes (measure), taken once: from an earlier export's when it has them, else
        by reading the model. None when the data folder lacks its file."""
        if model not in self.measured:
            meshes = self.sources(model)
            self.measured[model] = None if meshes is None else [
                measure(self.blender.box(mesh), mesh.get("permutation_name"), mesh.get("region_name")) for mesh in meshes if mesh.data is not None]
        return self.measured[model]

    def box(self, model, variant):
        """The box around what a model shows for a variant: all of its meshes, each where it is in the model (two
        halves side by side are as wide as both, not as one)."""
        return union((tuple(m["box"][0]), tuple(m["box"][1])) for m in parts(self.measures(model) or [], variant))

    def reaches(self, item, radius):
        """Whether an object whose origin is beyond the radius still stands within it: a floor, a wall, a hill or a
        backdrop is placed by one point of it and may reach far from there, so how far out that point is does not
        count. Measured on the ground by the box around what it shows, turned and scaled as the object is."""
        rep = self.shown(item)
        if rep is None or str(rep["model"]) in self.unseen:
            return False
        box = self.box(str(rep["model"]), item.variant)
        if box is None:
            return False
        quat = self.blender.quaternion(basis(item.rotation_forward, item.rotation_up))
        return ground_distance(self.blender.moved(item.position, corner, item.scale, quat) for corner in corners(box)) <= radius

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
                same = self.same_size(models, self.size(str(geometry["model"]), item.variant), item.variant)
                rep = rep if same is None else models[same]
            self.chosen[key] = rep
        return self.chosen[key]

    def same_size(self, models, target, variant):
        """Which of the models is as big as the target: the first within a twentieth of it along every axis (the
        rest are then not even read: a rock's model takes seconds), else the closest; None without a target."""
        sizes = []
        for model in models if target is not None else []:
            sizes.append(self.size(str(model["model"]), variant))
            if sizes[-1] is not None and all(abs(a - b) <= b / 20 for a, b in zip(sizes[-1], target)):
                break
        return closest(sizes, target)

    def takes(self, item, radius):
        """Whether a map object is the court's: one with usable numbers, placed within the radius or reaching within
        it from beyond."""
        if not usable(item):
            self.tally.unreadable += 1
            return False
        if near(item.position, radius):
            return True
        if not self.reaches(item, radius):
            return False
        self.tally.reaching += 1
        return True

    def blockers(self, mesh):
        """The material slots of a mesh that are Ekur's blocker materials: what the game does not draw."""
        return [index for index, slot in enumerate(mesh.material_slots) if slot.material and blocker_name(slot.material.name, self.blender.blockers)]

    def blocker(self, mesh):
        """A mesh of blocker materials only; one with other materials too is placed, its blocker part unseen."""
        return len(self.blockers(mesh)) == sum(1 for slot in mesh.material_slots if slot.material) > 0

    def place(self, item, rep, meshes):
        """One object of the map: an instance of each of its meshes, where the map puts it. How many were placed."""
        quat = self.blender.quaternion(basis(item.rotation_forward, item.rotation_up))
        count = 0
        for mesh in parts(meshes, item.variant):
            if mesh.data is None or self.blocker(mesh):
                continue
            paints = self.materials.paints_of(mesh, rep, item) if self.materials else []
            if paints is None:
                continue
            unseen = self.blockers(mesh)
            paints = [None if slot in unseen else paint for slot, paint in enumerate(paints)]
            if unseen and paints and not any(paints):
                continue
            instance = self.blender.new_object(str(rep["name"]), mesh.data)  # the mesh is shared: one copy a model in the file
            instance.location = self.blender.moved(item.position, mesh.location, item.scale, quat)
            instance.rotation_mode = "QUATERNION"
            instance.rotation_quaternion = quat
            instance.scale = item.scale
            # How far from the court it stands, for the size of its pictures (Materials.bake)
            instance["distance"] = ENGINE_UNIT_METERS * ground_distance(
                self.blender.moved(item.position, corner, item.scale, quat) for corner in corners(self.blender.box(mesh)))
            if paints:
                self.materials.dress(instance, mesh, paints, item.scale)
            self.blender.court.objects.link(instance)
            count += 1
        return count

    def add(self, objects, radius):
        """Every object of the map within the radius, by its origin or by what it shows reaching within it; the tally
        says what became of them."""
        for item in objects:
            if not self.takes(item, radius):
                continue
            self.tally.objects += 1
            rep = self.shown(item)
            if rep is None:
                continue
            if str(rep["model"]) in self.unseen:
                self.tally.unseen += 1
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
