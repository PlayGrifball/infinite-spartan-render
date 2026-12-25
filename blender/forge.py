"""What a court export decides without Blender: which Forge objects are near the court, which model stands for each,
how each is turned, the space the GLB is in, and how each material is shown: baked from the graph Ekur builds for it,
made from the constants and pictures of a shader Ekur does not describe,
or a flat stand-in when the data does not describe it. court.py does the Blender part."""
import colorsys
import json
import math
import numpy
import struct
from pathlib import Path
from types import SimpleNamespace
from typing import NamedTuple

import coating as infinite_coating
import post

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


def read_light_probes(text):
    """Where the job file says the map's light probes are; None for a court without them."""
    path = json.loads(text).get("LightProbes")
    return str(path) if path else None


def read_blend(text):
    """Whether the job asks for a Blender file and not a GLB."""
    return json.loads(text).get("Blend") is True


# What is made alone, without a map (GET /objects/...), by the node it is in its own file: the ball of a ball game, and the
# armor ability on a Spartan's lower back that Grifball gives its players
BALL_NODE, THRUSTER_NODE = "ball", "thruster"
# The game's Thruster as its ability stands on a pad or hangs on a body (eqip 1124981320, hlmt -1718272584): its render
# model, and the id its entry has among the objects here, which no map's object has
THRUSTER_MODEL = 1896936491
# Its two lights are no part of its material: an effect at its `fx_glow` markers draws them, along the edge of the plate each
# marker stands on. Here the material glows there. The plates are blue in the material's mask picture (columns and rows
# from..to, of 512), each in two halves whose cut (a column) is no edge. MEASURED on one picture of the game (a Spartan from
# behind, by the light of day): where the light is, and its colour; FITTED to it: how strong it is
THRUSTER_MASK = -133897343
THRUSTER_PLATES = (((0, 27), (126, 164), 0), ((373, 405), (254, 294), 405))
THRUSTER_LIGHT, THRUSTER_GLOW, THRUSTER_EDGE = (0.12, 0.82, 1.0), 4.0, 3
# The side of such an object's picture: the light model's tile (lite.TILE), as the ball is carried a hand's length from a
# first-person view
OBJECT_PICTURE = 512


def read_object(text):
    """The node of the one object the job asks for (BALL_NODE, THRUSTER_NODE) instead of a map's court, or None.
    ValueError for one not known here."""
    name = json.loads(text).get("Object")
    if name not in (None, BALL_NODE, THRUSTER_NODE):
        raise ValueError(f"no object {name!r} is made alone")
    return name


def lit_edges(plates, cut_plates=THRUSTER_PLATES, width=THRUSTER_EDGE):
    """Where the Thruster glows, True or False for each pixel of its mask picture: `plates` is True where that is not black
    (rows from the top), the edge `width` pixels wide, inside the plate."""
    lit = numpy.zeros_like(plates)
    for (left, right), (top, bottom), cut in cut_plates:
        inside = numpy.pad(plates[top:bottom + 1, left:right + 1], width)
        # Past the cut the plate goes on, in its other half
        if cut == left:
            inside[:, :width] = inside[:, width:width + 1]
        else:
            inside[:, -width:] = inside[:, -width - 1:-width]
        core = inside.copy()
        for axis in (0, 1):
            for step in range(-width, width + 1):
                core &= numpy.roll(inside, step, axis)
        lit[top:bottom + 1, left:right + 1] |= (inside & ~core)[width:-width, width:-width]
    return lit


def at_origin(key, variant=0):
    """An object as a map places it, standing at the origin, upright at its own size."""
    return SimpleNamespace(global_id=int(key), variant=variant, position=(0.0, 0.0, 0.0), scale=(1.0, 1.0, 1.0),
                           rotation_forward=(1.0, 0.0, 0.0), rotation_up=(0.0, 0.0, 1.0))


def alone(name, categories, definitions):
    """The object the job asks for as a map object, None when the data folder has none; the Thruster, no object of
    Forge's, is put among the `definitions`."""
    if name == BALL_NODE:
        return ball_item(categories, definitions)
    definitions[str(THRUSTER_MODEL)] = {"representations": [{"name": THRUSTER_NODE, "name_int": 0, "is_rtgo": False, "model": THRUSTER_MODEL, "style": 0}]}
    return at_origin(THRUSTER_MODEL)


def ball_item(categories, definitions, name=None):
    """The ball as a map object standing at the origin, upright at its own size: of the objects a map can place
    (forge_objects.json's `definitions`, by the id a map names them by) the first, by id, whose model is one of the
    objects Forge lists under the ball's name (BALL), at its default variant. None when there is none."""
    models = named_models(categories, name or BALL)
    for key in sorted(definitions or {}, key=int):
        entry = definitions[key]
        if any(not rep.get("is_rtgo") and str(rep.get("model")) in models for rep in entry.get("representations") or []):
            return at_origin(key, entry.get("default_variant", 0))
    return None


def to_viewer(engine):
    """Where an engine position is in the GLB: the root, then the exporter's y-up."""
    x, y, z = (sum(row[i] * engine[i] for i in range(3)) for row in ROOT)
    return (x, z, -y)


def from_viewer():
    """to_viewer's way back, as the rows of a 3 x 3 matrix: a direction or a place in the GLB in engine units."""
    # ROOT turns and scales: its columns are square to each other, so the way back is each over its length squared
    columns = [to_viewer([1 if i == k else 0 for i in range(3)]) for k in range(3)]
    return [[v / sum(w * w for w in column) for v in column] for column in columns]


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


def parts(sources, variant, own=0, versions=None):
    """The meshes of a model that a map object shows. `own` is the model's variant the object's representation names (its
    "variant", 0 for none: the model's default) and `versions` what each of the model's variants shows (read_versions): of
    each region the permutation the variant names, and nothing of a region that has none of that name (a rock's shape for
    another biome). For a model the table does not have, the map object's variant's permutation, else its region, else
    all of them."""
    if versions:
        shown = versions.get(str(own), versions["0"])
        if isinstance(shown, int):
            return [s for s in sources if s.get("permutation_name") == shown]
        shown = {tuple(pair) for pair in shown}
        return [s for s in sources if (s.get("region_name"), s.get("permutation_name")) in shown]
    for key in ("permutation_name", "region_name"):
        chosen = [s for s in sources if s.get(key) == variant]
        if chosen:
            return chosen
    return list(sources)


def model_variant(rep):
    """The variant of its model a representation of the data folder's list shows (its "variant"), 0 for the default."""
    return (rep or {}).get("variant") or 0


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
        # `scripted` are the ones a mode's own script owns (mode_scripted): not placed.
        self.scripted = 0
        # `whole` says no radius was asked for; `beyond` are the usable objects a radius left out, `extent` how far
        # (engine units, on the ground) the furthest usable object is placed, and `crowded` that the count stopped
        # at more objects than a court may have.
        self.whole = False
        self.beyond = 0
        self.extent = 0.0
        self.crowded = False

    def where(self):
        return "" if self.whole else " within the radius"

    def summary(self):
        return f"ISR_COURT objects {self.objects} placed {self.placed} skipped {self.skipped} models {len(self.models)} instances {self.instances}"

    def problem(self):
        """Why this is no court to keep (a Problem), or None: a result with nothing of the map in it is never
        cached. Only a reason that is the map's own lasts; one that is the data folder's may be gone the next time."""
        if self.objects == 0:
            return Problem(f"The map has no objects{self.where()}.")
        if not self.models and not self.skipped:
            return Problem(f"None of the map's objects{self.where()} has anything to show.")
        if not self.models:
            return Problem("None of the models of the map's objects are in the data folder.", lasting=False)
        if self.placed == 0:
            return Problem(f"None of the map's objects{self.where()} has a mesh.")
        return None

    def everything(self):
        """The line that says none of the map's objects was left out, and how far (engine units) the furthest is
        placed: such a court is the whole map's whatever radius was asked for, and the service keeps it as that, and
        answers with it for any radius that reaches as far. None for a court that is a part of its map."""
        return None if self.beyond or self.crowded else f"{WHOLE} {math.ceil(self.extent)}"

    def notes(self):
        """What the summary line does not say, for the export's log."""
        return [f"Objects beyond the radius that reach within it: {self.reaching}; left out beyond it: {self.beyond}; "
                f"never drawn (blockers): {self.unseen}; owned by the mode's script: {self.scripted}; "
                f"with an unusable position, scale or rotation: {self.unreadable}"]


# What court.py prints for the service: a refusal is the map's own (asking again would give the same, so the service
# remembers it), a failure is not (the data folder's, or a run that hung): both reasons are shown to the caller.
REFUSED, FAILED, WHOLE = "ISR_COURT_REFUSED", "ISR_COURT_FAILED", "ISR_COURT_WHOLE"


class Problem(NamedTuple):
    """Why a court was not made, and whether the same request would always end so (`lasting`)."""
    reason: str
    lasting: bool = True

    def line(self):
        return f"{REFUSED if self.lasting else FAILED} {self.reason}"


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


def over(limits, objects=0, pictures=0, pixels=0, whole=False, counted=True):
    """Why a court of that many objects, pictures and pixels is more than one court may be (a reason the caller is
    told: asking again would not help, a smaller part of the map would), or None. `whole` says no radius was asked
    for, and `counted` that `objects` is all of them (the count stops once it is over)."""
    where, less = ("", "ask for a part of the map (a radius).") if whole else (" within the radius", "ask for a smaller radius.")
    if limits.objects and objects > limits.objects:
        many = str(objects) if counted else f"more than {limits.objects}"
        return f"The map has {many} objects{where}, more than the {limits.objects} a court may have: {less}"
    if limits.pictures and pictures > limits.pictures:
        return f"The court needs {pictures} baked pictures, more than the {limits.pictures} a court may have: {less}"
    if limits.pixels and pixels > limits.pixels:
        return (f"The court's baked pictures come to {round(pixels / 1e6)} megapixels, more than the {round(limits.pixels / 1e6)} "
                f"a court may have: {less}")
    return None


def bake_plan(skins):
    """What baking the skins takes, before any of it is done: how many pictures (a skin that may glow has one more, its
    emission, and one whose layers are not all metal, or not all none, another: its roughness and metal) and how many
    pixels they have together."""
    pictures = pixels = 0
    skins = list(skins)
    for skin in baked_skins(skins):
        passes = 1 + any(paint.graph.glow for paint in skin.paints.values()) + any(paint.graph.uneven for paint in skin.paints.values())
        pictures += passes
        pixels += passes * picture_size(skin.area, nearest(skin.instances)) ** 2
    return pictures, pixels


# A picture with fewer texels than this along a meter of its surface, at the largest a picture may be, is no picture
# of that surface (a backdrop kilometres across comes to a texel every 80 m): such a surface repeats its material's
# own pictures instead, where the material has them to repeat. A mountain a kilometre or two across is still better
# baked (a texel every meter or two, with all its layers) than repeated (one layer).
TILED_BELOW = 0.5


def thin(skin):
    """Whether a skin's largest picture would be too thin on its surface to show it."""
    return skin.area > 0 and LARGEST_PICTURE / math.sqrt(skin.area) < TILED_BELOW


def repeated(skin):
    """Whether a skin can repeat its materials' pictures instead of being baked: each of its paints has tiles, read
    the same way (a mesh has one set of texture coordinates in the file)."""
    frames = {paint.tiles.frame() if paint.tiles is not None else None for paint in skin.paints.values()}
    return len(frames) == 1 and None not in frames


def tiled_skins(skins):
    """The skins that repeat pictures instead of being baked: those of a mesh one of whose skins is too thin to
    bake (all of that mesh's, since its coordinates are either the bake's or the tiles'), where they can."""
    skins = list(skins)
    meshes = {skin.mesh.name for skin in skins if thin(skin) and repeated(skin)}
    return [skin for skin in skins if meshes and skin.mesh.name in meshes and repeated(skin)]


def baked_skins(skins):
    skins = list(skins)
    tiled = {id(skin) for skin in tiled_skins(skins)}
    return [skin for skin in skins if id(skin) not in tiled]


def coarsest(skins, count=5):
    """The baked pictures that are thinnest on their surface, for the export's log: the mesh, its surface (m2), the
    picture's side and how many texels that leaves along a meter."""
    rows = []
    for skin in baked_skins(skins):
        side = picture_size(skin.area, nearest(skin.instances))
        rows.append((side / math.sqrt(skin.area) if skin.area > 0 else math.inf, skin, side))
    rows.sort(key=lambda row: row[0])
    return [f"Coarse picture: {skin.mesh.name} {skin.area:.0f} m2 in {side} px, {texels:.2f} texels a meter" for texels, skin, side in rows[:count]]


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


def centre(positions):
    """The middle of positions on the ground, or the map's origin without any."""
    positions = list(positions)
    if not positions:
        return (0.0, 0.0)
    return tuple(sum(float(position[i]) for position in positions) / len(positions) for i in (0, 1))


def ground_distance(points, origin=(0.0, 0.0)):
    """How far the map's origin (or another place on the ground) is, on the ground, from what the points span (their
    convex outline; height does not count): 0 when it stands over it."""
    outline = _hull([(float(point[0]) - origin[0], float(point[1]) - origin[1]) for point in points])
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


def _box(kept):
    """A kept box when it is one: two corners of three finite numbers each."""
    return len(kept) == 2 and all(
        len(corner) == 3 and all(type(value) in (int, float) and math.isfinite(value) for value in corner) for corner in kept)


def read_measures(text):
    """The models measured by an earlier export ({model: its meshes' measures}); nothing from a file that is not
    one, and no model whose boxes are not numbers, so a damaged file only costs the time to measure again."""
    try:
        kept = json.loads(text)
        return {str(model): [measure(m["box"], m.get("permutation_name"), m.get("region_name")) for m in meshes]
                for model, meshes in kept.items() if all(_box(m["box"]) for m in meshes)}
    except (ValueError, TypeError, KeyError, AttributeError):
        return {}


def write_measures(measured):
    """The measures file: every model that was measured and is in the data folder."""
    return json.dumps({model: meshes for model, meshes in measured.items() if meshes is not None})


MEASURES = "measures.json"


def measures_file(folder):
    """Where the models' measures are kept between exports: in the courts' own cache folder, which is emptied when
    the court scripts, Ekur or the data change. None without a folder (nothing is kept)."""
    return Path(folder, MEASURES) if folder else None


def load_measures(path):
    """The measures an earlier export kept at that path; none when there is no file, or it cannot be read."""
    try:
        return read_measures(Path(path).read_text()) if path else {}
    except (OSError, ValueError):
        return {}


def save_measures(path, measured, run):
    """Keeps the measures: written whole beside the file under a name of this run's own (`run`: its process id, so
    two exports never write the same one) and moved into place. Why it could not be kept, or None: that only costs
    the next export time."""
    if not path:
        return None
    partial = Path(f"{path}.{run}.partial")
    try:
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        partial.write_text(write_measures(measured))
        partial.replace(path)
        return None
    except (OSError, TypeError, ValueError) as e:
        try:
            partial.unlink(missing_ok=True)
        except OSError:
            pass
        return f"The models' measures were not kept: {e}"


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
    """A material as the GLB carries it: one colour (linear), no textures. `alpha` below 1 is see-through,
    `emissive` is the colour it glows with (black for none), and `one_sided` shows only the faces toward the viewer
    (a see-through closed box is then one layer, not its near and its far side)."""
    color: tuple
    roughness: float = 0.8
    metallic: float = 0.0
    emissive: tuple = (0.0, 0.0, 0.0)
    alpha: float = 1.0
    one_sided: bool = False

    def name(self):
        """Named after what it looks like, so two materials that look the same are one in the file."""
        text = "court-" + _hex(self.color) + f"-r{round(self.roughness * 100):02d}-m{round(self.metallic * 100):02d}"
        if any(self.emissive):
            text += "-e" + _hex(self.emissive)
        if self.alpha < 1:
            text += f"-a{round(self.alpha * 100):02d}"
        return text + "-1s" if self.one_sided else text


# A material nothing is known of (its shader is not one Ekur reads) is a plain grey, never a made-up colour; one that
# blends is that grey, see-through (that it blends is in the data, how much is not).
NEUTRAL = Look((0.5, 0.5, 0.5))
SEE_THROUGH = Look((0.5, 0.5, 0.5), alpha=0.25)
# Forge's water objects have no material in the data at all.
WATER_CATEGORY = "Water"
# The ball of a ball game lies on the map as an object: the viewer draws the ball itself, where the film has it.
BALL = "Generic Ball"
# Where players start and come back: with no ball on the map, the court is where they are.
SPAWN_CATEGORY = "Player Spawning"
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


def _colour(values):
    return tuple(_clamp(value) for value in values)


def _field(probed, offset, default):
    """Two floats of a probed material's buffer, or the default where its shader has no such field."""
    return default if offset is None else probed.at(offset, 2) or default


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


def named_models(categories, name):
    """The models of the objects Forge lists under that name, in any category."""
    found = set()
    for category in categories or []:
        found |= {str(rep["model"]) for entry in category.get("objects") or [] if entry.get("name") == name
                  for rep in entry.get("representations") or []}
        found |= named_models(category.get("sub_categories"), name)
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


# A map's own material in its file (the map's #8 elements): its id (#1/#0) and its layers (#3..#6). A layer stores its
# colour (#2: red, green and blue, a zero left out) beside its palette (#9, none left out) and its index there (#10, 0
# left out; 255 is the player's own, 254 none). The game paints with the stored colour and never looks the index up:
# Ekur reads the index alone.
MATERIAL_ID, MATERIAL_LAYERS, LAYER_COLOUR, LAYER_PALETTE, LAYER_INDEX = 1, (3, 4, 5, 6), 2, 9, 10
# The index of a layer that paints nothing: its swatch keeps its own colours
NO_COLOUR = 254
# The index of a layer that is not one of its palette's
NOT_INDEXED = 255


def _stored_colour(layer):
    """The colour the game paints a layer of the map's file with, None where its swatch keeps its own: a layer whose
    index says no colour (its file may still store one: Sigma Stadium's shore, a grass swatch with index 254 beside a
    dark brown), and one that names no palette's colour and stores none."""
    stored = layer.get(LAYER_COLOUR) if isinstance(layer, dict) else None
    colour = tuple(float(stored.get(channel) or 0.0) for channel in range(3)) if isinstance(stored, dict) else (0.0, 0.0, 0.0)
    index = (layer.get(LAYER_INDEX) or 0) if isinstance(layer, dict) else NO_COLOUR
    if index == NO_COLOUR:
        return None
    return colour if any(colour) or (layer.get(LAYER_PALETTE) and index != NOT_INDEXED) else None


def stored_colours(materials, plain):
    """{material id: the colours the game paints its layers with, None for a layer it does not paint}, the layers
    in Ekur's order (those the file has, #3 first). `materials` are the map file's #8 elements, `plain` what makes
    plain data of one (environment.plain)."""
    found = {}
    for material in materials or []:
        fields = plain(material)
        name = fields.get(MATERIAL_ID) if isinstance(fields, dict) else None
        name = name.get(0) if isinstance(name, dict) else None
        if isinstance(name, int):
            found[name] = [_stored_colour(fields[key]) for key in MATERIAL_LAYERS if fields.get(key)]
    return found


def colour_layers(custom, colours):
    """Gives each layer of the map's own materials (Ekur's ForgeMat) the colour the game paints it with (stored_colours),
    or None, as `rgb`: what forge_layer paints it with."""
    for material in custom or []:
        for layer, colour in zip(material.layers, colours.get(material.name) or ()):
            layer.rgb = colour


def layer_colour(choice, palette):
    """The colour a map's layer paints its swatch with, None for one that keeps its own: what the map's file says
    (colour_layers), or, for a file that could not be read, the palette's when its index is one of the palette's."""
    if hasattr(choice, "rgb"):
        return choice.rgb
    return palette[choice.color] if 0 <= choice.color < len(palette) else None


def layer_ramp(colour, spread):
    """The top, middle and bottom colours a layer paints with: its colour, turned in hue by its colour spread (degrees)
    for the top and back by it for the bottom, as the game makes them."""
    hue, saturation, value = colorsys.rgb_to_hsv(*colour)
    turned = [colorsys.hsv_to_rgb((hue + sign * spread / 360) % 1.0, saturation, value) for sign in (1, -1)]
    return dict(zip(GRADIENT, (turned[0], tuple(colour), turned[1])))


# What the game's shader glows with for the four emissive swatches of Forge's palette (their emissive intensity), by what
# Ekur's dump writes for them (it adds their emissive amount, which this shader does not read)
FORGE_GLOWS = {13.0: 12.0, 15.5: 15.0, 51.0: 50.0}
# The least a swatch's roughness is, before a layer scales it
LEAST_ROUGH = 0.05


def forge_layer(layer, choice, swatches, palette):
    """A layer as a map's own material changes it, as the game fills its shader's registers. `choice` is the map's
    layer (Ekur's ForgeLayer): its swatch replaces the layer (none chosen keeps the model's), its colours (layer_ramp)
    replace the swatch's as far as its intensity says, its roughness scales the swatch's, and its two metal fields
    (Ekur's force_metallic is the game's m_overrideMetallic, its force_off_metallic the game's m_metallic) say
    whether the swatch's metal is overridden and what it is then."""
    chosen = swatches.get(choice.swatch) if choice.swatch else None
    if chosen is None and layer is None:
        return None
    result = dict(chosen or layer)
    if chosen is None:
        return result
    colour = layer_colour(choice, palette)
    for key, painted in layer_ramp(colour, getattr(choice, "color_spread", 0.0)).items() if colour is not None else ():
        if key in result:
            result[key] = _mix(result[key], painted, _clamp(choice.color_intensity))
    for key in ("roughness_white", "roughness_black"):
        result[key] = _clamp(_clamp(result.get(key, 0.8), LEAST_ROUGH) * choice.roughness)
    if choice.force_metallic:
        result["metallic"] = 1.0 if choice.force_off_metallic else 0.0
    if "emissive_amount" in result:
        result["emissive_amount"] = FORGE_GLOWS.get(result["emissive_amount"], result["emissive_amount"])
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
    `glow` says it may give off light, so its emission is baked as well, and `strength` how many times its own colour
    its brightest layer glows (glow_strength): the picture holds the glow over that, and the material multiplies it back.
    `uneven` says some of what it shows is metal and some is not (uneven_metal), so its roughness and metal are baked too."""
    name: str
    style: int
    custom: int
    glow: bool = False
    strength: float = 1.0
    uneven: bool = False


class Paint(NamedTuple):
    """How one material of an object is shown. `look` is the flat part, and all of it without a `graph` or `tiles`;
    with a graph the colour is the picture baked from it, and the look gives the roughness and metal; with tiles (a
    Tiles) the look is what the pictures repeated over the surface come to, for where they cannot be shown. With
    both it is baked, unless its surface is too large for a picture (tiled_skins): then the tiles show. `real`
    says whether that is the game's own look, and `why` what it was made from, or what the data lacks. `name` is the
    material it was decided from when that is not the mesh's own (an object's own material: OWN)."""
    look: Look
    why: str
    real: bool = True
    graph: Graph = None
    tiles: tuple = None
    name: str = None
    # A light bridge's hard light as its shader draws it (a HardLight), for a viewer that draws it per pixel
    hard_light: tuple = None
    # A rock's whole material (a Rock), for a mesh that can be baked through its second coordinates
    rock: tuple = None
    # A water surface as its shader draws it (a Water), for a viewer that draws it per pixel
    water: tuple = None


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


# Within this many meters of the court's centre (the court and what stands at it) a picture has all its texels; further
# out as many fewer as it is further: at twice as far half along a meter, which is what a viewer at the court sees of it.
CLOSE_METERS = 150.0

# A picture's size budget by how far from the court's centre the nearest object that shows it stands (ground meters,
# to the object's nearest corner): the court itself (what stands within COURT_METERS: floor, walls, goals, lines) has
# up to COURT_PICTURE; what is looked at closely, within NEAR_METERS, has at most NEAR_PICTURE (both 1024: a desktop
# viewer close to the floor and walls showed 512 as a blur; a phone viewer shrinks every picture at load); up to
# CLOSE_METERS at most MIDDLE_PICTURE; beyond, at most FAR_PICTURE, and FAR_TINY_PICTURE for a surface under TINY_AREA
# m2. A picture that several objects share has the budget of the nearest of them.
# One exception, for what is huge: a mountain kilometres across, a long way off, still fills a viewer's view, and
# 128 px over it is a smear. Beyond NEAR_METERS a surface may have the texels it takes to fill a view
# (APPARENT_TEXELS across) at that distance, rounded down to a power of two, though never more than FILL_PICTURE.
COURT_METERS, NEAR_METERS = 30.0, 60.0
COURT_PICTURE, NEAR_PICTURE, MIDDLE_PICTURE, FAR_PICTURE, FAR_TINY_PICTURE = 1024, 1024, 256, 128, 64
FILL_PICTURE = 512
TINY_AREA = 25.0
APPARENT_TEXELS = 1024


def picture_budget(distance, area=None):
    """The largest side (px) a picture may have, for the nearest object that shows it `distance` meters from the
    court's centre; `area` (m2) is the surface it shows, where known."""
    if distance <= COURT_METERS:
        return COURT_PICTURE
    if distance <= NEAR_METERS:
        return NEAR_PICTURE
    by_distance = MIDDLE_PICTURE if distance <= CLOSE_METERS else FAR_TINY_PICTURE if area is not None and area < TINY_AREA else FAR_PICTURE
    if area is None or area <= 0:
        return by_distance
    filling = 2 ** int(math.log2(max(1.0, APPARENT_TEXELS * math.sqrt(area) / distance)))
    return max(by_distance, min(FILL_PICTURE, filling))


def _natural(area, distance):
    texels = TEXELS_A_METER * min(1.0, CLOSE_METERS / distance) if distance > 0 else TEXELS_A_METER
    size = SMALLEST_PICTURE
    while size < LARGEST_PICTURE and size < math.sqrt(max(area, 0.0)) * texels:
        size *= 2
    return size


def picture_size(area, distance=0.0):
    """The side of the picture a surface of that many m2 is baked into, for the nearest object that shows it
    `distance` meters from the court's centre on the ground: a power of two, never above the largest or the budget of
    that distance (picture_budget), so a court's pictures stay a few MB however large its objects are."""
    return min(_natural(area, distance), picture_budget(distance, area))


def bake_side(area, distance):
    """The side a picture is baked at, before it is scaled down to picture_size: a surface baked small gets texels no
    island covers (black specks), so it is baked at up to four times the side it keeps, at most the natural one."""
    final = picture_size(area, distance)
    natural = _natural(area, 0.0)
    return min(max(final, natural), final * 4)


# A baked surface whose nearest object stands within this many meters of the court's centre (what is looked at closely,
# as NEAR_METERS) carries its coating besides its bake (coating.py): a viewer draws the game's layered material per
# pixel, its swatches repeated over the surface as the game repeats them. A baked picture spreads a few texels over each
# meter of a floor 94 m long, and the floor's tiles, a swatch the game repeats about once a meter, come out as one flat
# grey; further out the bake is what a viewer sees of it anyway, but for what is huge: a tower 117 m tall, 113 m off,
# fills a viewer's view (picture_budget's exception), and its bake holds neither the panels engraved in it (a swatch's
# normal map, repeated), nor its ASG picture's shading, nor the roughness of its layers. A surface that fills a view
# carries its coating too.
COATED_METERS = NEAR_METERS


def fills_view(area, distance):
    """Whether a surface of `area` m2, `distance` meters off, is large enough there to earn the largest picture a far
    surface may have (picture_budget: FILL_PICTURE)."""
    return bool(area) and area > 0 and distance > 0 and APPARENT_TEXELS * math.sqrt(area) / distance >= FILL_PICTURE


def coated(distance, area=None):
    """Whether a baked surface whose nearest object stands `distance` meters from the court's centre carries its
    coating: what is looked at closely, and what fills a view from the court (`area`, the m2 it shows, where known)."""
    return distance <= COATED_METERS or fills_view(area, distance)


def tile_side(side, distance):
    """The side of a tiled picture whose usual side is `side`, for the nearest object that repeats it: at most the
    budget of that distance."""
    return min(side, picture_budget(distance))


def picture_counts(sides):
    """How many pictures there are of each side, for the export's log."""
    counts = {}
    for side in sides:
        counts[side] = counts.get(side, 0) + 1
    return dict(sorted(counts.items()))


# The post-export step (optimize/optimize.mjs, run by Node in the same image; post.py): what it may take, and the
# objects it may draw as instances are those further than CLOSE_METERS from the court's centre.
OPTIMIZE_SECONDS = post.SECONDS


def optimize_command(node, script, source, target, centre, phone=None):
    """The command that optimises the GLB `source` into `target` around `centre` (x, z of the GLB's ground), and
    writes its phone copy to `phone` when given."""
    command = [str(node), str(script), str(source), str(target), "--centre", f"{centre[0]:.4f}", f"{centre[1]:.4f}", "--far", f"{CLOSE_METERS:g}"]
    return command + ["--phone", str(phone)] if phone else command


def optimize_failed(reason):
    """The line the export's log gets when the optimisation failed and the plain GLB is kept."""
    return post.failed("ISR_COURT", reason)


def optimize_court(run, command, target, files, skip=None, phone=None):
    """Runs the optimisation and puts its output `target` in the plain GLB's place; it never fails the court
    (post.run_step). Returns the lines for the export's log."""
    return post.run_step(run, command, target, files, "ISR_COURT", skip=skip, phone=phone)


def ground_of(engine):
    """Where an engine position (x, y) is on the GLB's ground: its x and z, in meters."""
    x, _, z = to_viewer((engine[0], engine[1], 0.0))
    return (x, z)


def nearest(instances):
    """How far from the court's centre the nearest of the objects is (meters, on the ground; an object that does
    not say is at it)."""
    return min((float(instance.get("distance", 0.0)) for instance in instances), default=0.0)


def glow_strength(layers):
    """How many times its own colour the brightest of a material's layers glows, 1 at least: the game's emissive
    amounts go far above 1 (12 and 50 for Forge's emissive swatches), and the game adds a layer's colour times its amount
    to the light the surface gives off. A layer that is missing or disabled does not count."""
    return max([1.0] + [float(layer.get("emissive_amount") or 0.0) for layer in layers if layer and not layer.get("disabled")])


def picture_glow(layer, strength=None):
    """A layer whose glow fits a picture: a baked picture can only show an amount above 1 as white, so the layer
    glows with its amount over `strength` (its material's glow_strength, which the file's material multiplies back:
    layers of unlike amounts keep their ratio), and with its own colour at most. Without a strength, at its own
    colour: the amount itself is then lost."""
    amount = (layer or {}).get("emissive_amount") or 0.0
    if not layer or amount <= 0.0:
        return layer
    shown = min(amount / max(strength or 1.0, 1.0), 1.0)
    return layer if shown >= amount else dict(layer, emissive_amount=shown)


def restyle(style, custom, swatches):
    """A style as a map's own material changes it beyond the layers: its grime swatch (none chosen keeps the
    style's) and how much grime and scratching shows."""
    if custom is None:
        return style
    return dict(style, grime_swatch=swatches.get(custom.grime) or style.get("grime_swatch"),
                grime_amount=custom.grime_amount, scratch_amount=custom.scratch_amount)


def uneven_metal(layers, covers, style):
    """Whether a layered material is metal in some places and not in others: among the layers that show, and the grime and
    the scratches `style` lays over them. One metal for all of it then says neither: the ice on a metal beam, which the
    light falls on, would be the beam's metal, which shows only what it mirrors."""
    metals = {_clamp(layer.get("metallic") or 0.0) for layer, share in zip(layers, [1.0, *covers]) if layer and not layer.get("disabled") and share > 0}
    grime = style.get("grime_swatch") or {}
    if (style.get("grime_amount") or 0.0) > 0 and not grime.get("disabled") and grime:
        metals.add(_clamp(grime.get("metallic") or 0.0))
    if (style.get("scratch_amount") or 0.0) > 0:
        metals.update(_clamp(layer.get("scratch_metallic") or 0.0) for layer in layers if layer and not layer.get("disabled"))
    return len(metals) > 1


# Shaders Ekur's dump does not describe (water, rock, glass, hard light). The dumper's research mode (--probe-shader)
# writes, for every material of a shader, the constant buffer its pixel shader reads (rows of four floats) and its
# textures by the byte offset of their index in that buffer, into <data>/probe. The offsets below are the fields of
# each shader's own buffer ($Globals in its bytecode), under the names the shader gives them.
PROBE = "probe"
WATER_SHADER, ROCK_SHADER, GLASS_SHADER, BRIDGE_SHADER, BEAM_SHADER = -1926097993, -1266602220, 1266253794, 1814234000, 1924643363
SNOW_SHADER, ICE_SHADER = 2066876511, 2123813020
FOLIAGE_SHADER, TERRAIN_SHADER, ICICLE_SHADER = -584670765, -1575736814, -1837796922
# nnrt_map_texture and grayscale_map_texture (their indices), top_color, mid_color, bottom_color,
# roughness_remap_white and _black, ac_threshold, surface_color_tint
FOLIAGE_AT = SimpleNamespace(normal=8, control=36, top=64, mid=80, bottom=96, white=108, black=112, cut=156, tint=196)
# fog_color_btm, water_roughness, waterLayer1_normal_texture (its index and its transform), water_normalIntensity,
# fog_cloudiness, surface_energy_loss
WATER_AT = SimpleNamespace(deep=560, roughness=332, normal=40, transform=48, strength=96, cloudiness=600, loss=336)
# The water shader halves its fog colour before lighting it
WATER_FOG_SHARE = 0.5
# The water shader's whole pixel pass as it reads its buffer ($Globals in its bytecode: the field, its byte offset and
# how many floats), for a viewer that draws the water per pixel (Grif's gameWater.ts is a port of it): what lies under
# the water refracted and tinted by its depth, the waves' two scrolling layers, the caustics, the far "vista" look.
WATER_FIELDS = (
    ("flow_blend_period", 16, 1), ("waterLayer1_scrolling", 20, 2), ("waterLayer2_scrolling", 32, 2),
    ("waterLayer1_normal_texture_transform", 48, 4), ("waterLayer2_normal_texture_transform", 80, 4),
    ("water_normalIntensity", 96, 1), ("water_normal_scrolling_speed", 100, 1), ("specular_normal_intensity_multiplier", 104, 1),
    ("normalWarpIntensity", 108, 1), ("normalIntensityNear", 112, 1), ("normalIntensityFar", 116, 1),
    ("normalIntensityStart", 120, 1), ("normalIntensityEnd", 124, 1), ("packed_noise_texture_transform", 144, 4),
    ("packed_noise_speed", 160, 2), ("foamAmount", 304, 1), ("water_roughness", 332, 1), ("surface_energy_loss", 336, 1),
    ("vista_fade_distance", 352, 2), ("vista_fallback_color", 368, 3), ("vistaWaterDepth", 380, 1),
    ("water_fade_edge_reflection", 420, 1), ("reflection_edge_fade_strength", 424, 1), ("waterEdgeFadeNormal", 428, 1),
    ("waterEdgeFadeSpec", 432, 1), ("water_refraction_scale", 436, 1), ("offscreen_refraction_correction_scale", 440, 1),
    ("refraction_screen_edge_falloff", 444, 1), ("refraction_center_falloff", 448, 1), ("refraction_disocclude_distance", 452, 1),
    ("surface_porosity", 464, 1), ("caustics_texture_transform", 480, 4), ("caustics_color", 496, 3), ("caustics_opacity", 508, 1),
    ("caustics_speed", 512, 2), ("caustics_noise_offset_multiplier", 520, 1), ("caustics_depth_falloff", 524, 1),
    ("fog_color_top", 544, 3), ("fog_color_btm", 560, 3), ("fog_blend_scale", 592, 1), ("fog_blend_bias", 596, 1),
    ("fog_cloudiness", 600, 1), ("fog_opacity", 604, 1), ("fog_opacity_blend", 608, 1), ("fog_top_down_modifier", 612, 1),
)
# Its pictures a viewer samples, by the byte offset of their index in the buffer: the waves' two layers, the noise
# that warps them and the caustics
WATER_TEXTURES = (("normal1", 40), ("normal2", 64), ("noise", 128), ("caustics", 468))
# Its pictures that are one value all over on a Forge water plane, carried as their mean: the occlusion and opacity
# mask (red and green) and the global water depth (red)
WATER_MEANS = (("occlusion_opacity_mask", 528, 2), ("globalWaterDepth", 384, 1))
# The third of a rock's three layers, which its mask shows all over: layer3_bottom_color, _mid_color, _top_color,
# _control_map and _normal_map (their indices), the control map's transform, _uv_scale, _uv_offset, _use_uv2,
# _roughness_black, _roughness_white, _normal_intensity
ROCK_AT = SimpleNamespace(bottom=368, mid=352, top=336, control=380, normal=72, transform=400, scale=200, offset=192, second=220,
                          black=320, white=316, strength=208, what="its rock shader's top layer")
# The first layer of snow and of ice, the one under the others: the same fields of layer1 (it has no scale, offset or
# second coordinates of its own)
SNOW_AT = SimpleNamespace(bottom=128, mid=112, top=100, control=64, normal=32, transform=80, scale=None, offset=None, second=None,
                          black=148, white=144, strength=140, what="its snow shader's first layer")
ICE_AT = SimpleNamespace(bottom=96, mid=80, top=64, control=32, normal=0, transform=48, scale=None, offset=None, second=None,
                         black=116, white=112, strength=108, what="its ice shader's first layer")
# A Forge terrain piece: the third of its three layers, the one over the others at full opacity (the same fields as a
# rock's third layer)
TERRAIN_AT = SimpleNamespace(bottom=320, mid=304, top=288, control=332, normal=24, transform=352, scale=152, offset=144, second=172,
                             black=272, white=268, strength=160, what="its terrain shader's top layer")
# An icicle (a glacier's hanging rock): a rock's shader with a fourth layer; its mask shows the third all over, and the
# fourth (snow) only on faces that look up
ICICLE_AT = SimpleNamespace(bottom=576, mid=560, top=544, control=588, normal=256, transform=608, scale=392, offset=384, second=412,
                            black=528, white=524, strength=400, what="its icicle shader's third layer")
# layer1_bottom_color, _mid_color, _top_color, _control_map, _roughness_black, _roughness_white, _metallic; alpha_map
GLASS_AT = SimpleNamespace(bottom=112, mid=96, top=80, control=160, black=64, white=60, metallic=76, alpha=192)
# Color_Emissive, Emissive_Mult, Density_Add, Global_Opacity
BRIDGE_AT = SimpleNamespace(glow=48, strength=60, least=112, opacity=456)
# The light bridge's hard light shader (1814234000) as its pixel shader reads its buffer ($Globals in its bytecode: the
# field, its byte offset and how many floats): every field its colour and opacity are made of. A viewer draws it per
# pixel from these (Grif's hardLight.ts is a port of the shader's forward pass).
HARD_LIGHT_FIELDS = (
    ("Edge_Lerp_Mult", 0, 1), ("Density_Mult", 4, 1), ("Reveal_Pattern_Lead", 8, 1), ("Pattern_Tex_Mult", 12, 1),
    ("Pattern_transform", 32, 4), ("Color_Emissive", 48, 3), ("Emissive_Mult", 60, 1),
    ("Circuits_Tex_Mult", 64, 1), ("Circuits_Tile", 68, 2), ("Circuits_transform", 96, 4),
    ("Density_Add", 112, 1), ("Energy_1_Scroll", 116, 2), ("Energy_1_Tile", 128, 2), ("Energy_transform", 160, 4),
    ("UVD_Tile", 176, 2), ("Energy_2_Scroll", 184, 2), ("Energy_2_Tile", 192, 2), ("UVD_transform", 224, 4),
    ("Energy_UVD_Mult", 240, 1), ("Energy_Mult", 244, 1), ("UVD_Scroll", 248, 2), ("Pulse_UVD_Mult", 256, 1),
    ("Reveal_TValue", 260, 1), ("Pulse_Time_Mult", 264, 1), ("Reveal_Softness", 268, 1), ("Pulse_Tile_Mult", 272, 1),
    ("Pulse_Pow", 276, 1), ("Pulse_Mult", 280, 1), ("LongEdge_Steepness", 284, 1), ("LongEdge_Offset", 288, 1),
    ("ShortEdge_Steepness", 292, 1), ("ShortEdge_Offset", 296, 1), ("Color_Pulse", 304, 3), ("Reveal_Edge_Pow", 316, 1),
    ("Reveal_Edge_Mult", 320, 1), ("Reveal_UVD_Mult", 324, 1), ("Circuit_Parallax", 328, 1), ("Pattern_Tile", 336, 2),
    ("Energy_Parallax", 344, 1), ("EdgeNoise_transform", 368, 4), ("EdgeNoise_Scroll", 384, 2), ("EdgeNoise_Tile", 392, 2),
    ("EdgeNoise_Pow", 400, 1), ("EdgeNoise_Mult", 404, 1), ("LongEdge_Offset_02", 408, 1), ("Border_transform", 432, 4),
    ("Border_Tex_Pow", 448, 1), ("Border_Tex_Mult", 452, 1), ("Global_Opacity", 456, 1),
)
# Its pictures, by the byte offset of their index in the buffer
HARD_LIGHT_TEXTURES = (("pattern", 16), ("circuits", 76), ("energy", 136), ("uvd", 200), ("edgeNoise", 348), ("border", 412))
# The light beam shader (1924643363) the game adds over a light bridge's panel, read the same way: two tinted pictures
# blended by a mask, an alpha picture, all scrolled and warped by a distortion picture, and a fresnel. A count of 0
# marks a whole number (a flag) the buffer holds as its bits.
LIGHT_BEAM_FIELDS = (
    ("diffuse_texture1_transform", 32, 4), ("diffuse_texture1_tint", 48, 3), ("diffuse_texture1_intensity", 60, 1),
    ("diffuse_texture2_transform", 80, 4), ("diffuse_texture2_tint", 96, 3), ("diffuse_texture2_intensity", 108, 1),
    ("mask_texture_transform", 128, 4), ("mask_texture_bias", 144, 1), ("alpha_map_transform", 160, 4),
    ("use_alpha_map_red", 176, 0), ("keep_diffuse_textures_alphas", 180, 0), ("alpha_multiplier", 188, 1),
    ("fresnel_intensity", 192, 1), ("fresnel_power", 196, 1), ("fresnel_inv", 200, 1),
    ("map_slide_u", 208, 1), ("map_slide_v", 212, 1), ("map_scale_u", 216, 1), ("map_scale_v", 220, 1),
    ("map_random_offset", 232, 0), ("map_random_seed", 236, 1), ("uv_distortion_map_transform", 256, 4),
    ("uv_distortion_map_slide_u", 272, 1), ("uv_distortion_map_slide_v", 276, 1), ("basemap_uv_distortion_strength", 280, 1),
    ("alpha_map_uv_distortion_strength", 284, 1), ("mask_texture_uv_distortion_strength", 288, 1), ("time_multiplier", 292, 1),
)
LIGHT_BEAM_TEXTURES = (("diffuse1", 12), ("diffuse2", 68), ("mask", 116), ("alpha", 148), ("uvd", 240))
# diffuse_texture1_tint, alpha_map, alpha_multiplier, mask_texture, mask_texture_bias
BEAM_AT = SimpleNamespace(tint=48, alpha=148, strength=188, mask=116, bias=144)
SHADERS = {WATER_SHADER: ("water_look", WATER_AT), ROCK_SHADER: ("layer_look", ROCK_AT), SNOW_SHADER: ("layer_look", SNOW_AT),
           ICE_SHADER: ("layer_look", ICE_AT), GLASS_SHADER: ("glass_look", GLASS_AT), BRIDGE_SHADER: ("bridge_look", BRIDGE_AT),
           BEAM_SHADER: ("beam_look", BEAM_AT), FOLIAGE_SHADER: ("foliage_look", FOLIAGE_AT), TERRAIN_SHADER: ("layer_look", TERRAIN_AT),
           ICICLE_SHADER: ("layer_look", ICICLE_AT)}
# The channels of a control picture ("rohg"): roughness, occlusion, height and where along its gradient the colour is.
ROUGH_CHANNEL, OCCLUSION_CHANNEL, HEIGHT_CHANNEL, GRADIENT_CHANNEL = 0, 1, 2, 3
RED, GREEN, BLUE = 0, 1, 2
# A swatch's gradient picture: where along its gradient the colour is in red, its roughness in blue. A swatch's
# roughness is scaled by a quarter of its roughness amount (4 leaves it as it is).
SWATCH_GRADIENT, SWATCH_ROUGH, SWATCH_ROUGHNESS = RED, BLUE, 4.0
# Foliage: a "got" picture (gradient, occlusion, transparency) and an "nnrt" one (normal x and y, roughness, translucency)
FOLIAGE_GRADIENT, FOLIAGE_CUT, FOLIAGE_ROUGH = RED, BLUE, BLUE
# The coordinates a tiled picture is read through: the mesh's first or second set, or the surface's own x and y.
FIRST, SECOND, FLAT = "UV0", "UV1", "flat"


class Probed(NamedTuple):
    """A material as the dumper's research mode wrote it: its shader, its constant buffer as floats and its textures
    {byte offset of the texture's index in the buffer: bitmap}."""
    shader: int
    constants: tuple
    textures: dict

    def at(self, offset, count=1):
        """`count` floats at a byte offset of the buffer; None when the buffer ends before them."""
        values = self.constants[offset // 4:offset // 4 + count]
        return tuple(values) if len(values) == count else None

    def one(self, offset):
        value = self.at(offset)
        return None if value is None else value[0]


HARD_LIGHT_SUFFIX = "|hardlight:"


def hard_light_name(base, index):
    """The name of `base`'s material that draws hard light `index`."""
    return f"{base}{HARD_LIGHT_SUFFIX}{index}"


def hard_light_of(name):
    """The hard light a material draws, by its name (hard_light_name); None for one that draws none."""
    head, _, tail = (name or "").rpartition(HARD_LIGHT_SUFFIX)
    return int(tail) if head and tail.isdigit() else None


# A pane of glass among the hard lights (HardLight.shader), and the slot of the one picture it has
GLASS_LAYER, GLASS_OPACITY = "glass", "opacity"


class HardLight(NamedTuple):
    """A light bridge layer's fields ((name, numbers)...) and pictures ((slot, picture path)...), as its shader reads
    them: `shader` is "hardLight" (the panel), "lightBeam" (the glow over it) or GLASS_LAYER (a pane of glass, which is
    no light: it is carried the same way, for the one picture its opacity varies by)."""
    values: tuple
    textures: tuple
    shader: str = "hardLight"


def _buffer_field(probed, offset, count):
    """`count` floats at an offset of the buffer, or for 0 the whole number its four bytes are; None past its end."""
    if count:
        return probed.at(offset, count)
    value = probed.at(offset)
    return None if value is None else (struct.unpack("<i", struct.pack("<f", value[0]))[0],)


def hard_light(probed, picture, shader="hardLight"):
    """A light bridge layer from its probed material (picture(bitmap) -> its file, or None); None when its buffer lacks
    a field or the data folder a picture."""
    fields, slots = (HARD_LIGHT_FIELDS, HARD_LIGHT_TEXTURES) if shader == "hardLight" else (LIGHT_BEAM_FIELDS, LIGHT_BEAM_TEXTURES)
    values = tuple((name, _buffer_field(probed, offset, count)) for name, offset, count in fields)
    textures = tuple((slot, picture(probed.textures.get(offset))) for slot, offset in slots)
    if any(v is None for _, v in values) or any(p is None for _, p in textures):
        return None
    return HardLight(values, tuple((slot, str(path)) for slot, path in textures), shader)


class Water(NamedTuple):
    """A water surface's fields ((name, numbers)...) and pictures ((slot, picture path)...), as its shader reads them."""
    values: tuple
    textures: tuple


def water(probed, picture, mean):
    """A water surface from its probed material (picture(bitmap) -> its file or None; mean(bitmap) -> its picture's
    mean or None); None when its buffer lacks a field or the data folder a picture."""
    values = tuple((name, probed.at(offset, count)) for name, offset, count in WATER_FIELDS)
    means = tuple((name, mean(probed.textures.get(offset))) for name, offset, _ in WATER_MEANS)
    textures = tuple((slot, picture(probed.textures.get(offset))) for slot, offset in WATER_TEXTURES)
    if any(v is None for _, v in (*values, *means)) or any(p is None for _, p in textures):
        return None
    values += tuple((name, tuple(float(c) for c in found[:count])) for (name, found), (_, _, count) in zip(means, WATER_MEANS))
    return Water(values, tuple((slot, str(path)) for slot, path in textures))


def read_probed(found):
    """A probed material from its file's JSON; None when there is none or it holds no constants."""
    stage = next(iter((found or {}).get("post_process") or []), None)
    if not stage or not stage.get("constants"):
        return None
    constants = tuple(float(value) for row in stage["constants"] for value in row)
    return Probed(found.get("shader"), constants, {int(t["parameter_index"]): t["bitmap"] for t in stage.get("textures") or []})


def _positive(value):
    """The value, or 0 below 0: written so that it also takes an array of them."""
    return (abs(value) + value) / 2


def gradient(bottom, mid, top, where):
    """A layer's colour at a place along its gradient (0 the bottom colour, a half the middle one, 1 the top one)."""
    low, high = _positive(1 - 2 * where), _positive(2 * where - 1)
    return tuple(b * low + m * (1 - low - high) + t * high for b, m, t in zip(bottom, mid, top))


def encoded(value):
    """A linear value as the sRGB one a colour picture stores."""
    c = _clamp(value)
    return c * 12.92 if c <= 0.0031308 else 1.055 * c ** (1 / 2.4) - 0.055


STEPS = 256


def gradient_picture(bottom, mid, top):
    """What a gradient channel's 256 levels look like, as stored colours: the table a colour picture is made with."""
    return [tuple(encoded(c) for c in gradient(bottom, mid, top, level / (STEPS - 1))) for level in range(STEPS)]


def normal_texel(red, green, strength):
    """A texel of a glTF normal picture from the game's two-channel one (x in red, y in green, z left out): the
    slope scaled by the material's strength, y turned over (the game's points down the picture, glTF's up it) and z
    put back. Takes numbers or arrays of them."""
    x, y = (red * 2 - 1) * strength, (1 - green * 2) * strength
    z = _positive(1 - x * x - y * y) ** 0.5
    return (x + 1) / 2, (y + 1) / 2, (z + 1) / 2


COLOUR_TILE, NORMAL_TILE, ROUGH_TILE = "colour", "normal", "rough"


def tile_texels(kind, spec, source, numpy):
    """One of a tiled material's pictures as rows of red, green and blue texels, from the rows of stored channels of
    the game's picture it is made from (`source`, a numpy array; numpy is court.py's). `spec` is the Tiles' entry:
    for the colours a picture's gradient channel through the layer's three colours, sRGB-encoded, with a fourth
    value, how solid the texel is, when the entry names the channel that says so (a cut-out); for the
    normals the game's two channels made three; for the roughness (with the material's metal put in the entry after
    its black and white) what glTF reads: roughness in green, metal in blue. The channels are a control picture's
    unless the entry names others (Tiles)."""
    if kind == COLOUR_TILE:
        levels = numpy.rint(source[..., _entry(spec, 4, GRADIENT_CHANNEL)] * (STEPS - 1)).astype(numpy.int32)
        colours = numpy.array(gradient_picture(*spec[1:4]), dtype=numpy.float32)[levels]
        cut = _entry(spec, 5, None)
        return colours if not cut_out(kind, spec) else numpy.concatenate([colours, source[..., cut:cut + 1].astype(numpy.float32)], axis=-1)
    if kind == NORMAL_TILE:
        return numpy.stack(normal_texel(source[..., 0], source[..., 1], spec[1]), axis=-1)
    black, white, metallic = spec[1:4]
    rough = numpy.clip(black + (white - black) * source[..., _entry(spec, 4, ROUGH_CHANNEL)], 0.0, 1.0)
    return numpy.stack([numpy.ones_like(rough), rough, numpy.full_like(rough, metallic)], axis=-1)


def _entry(spec, index, default):
    return spec[index] if len(spec) > index else default


def cut_out(kind, spec):
    """Whether a tiled picture is a cut-out's colours: its entry names the channel that says how solid a texel is."""
    return kind == COLOUR_TILE and (isinstance(spec, Sheet) or _entry(spec, 5, None) is not None)


def rough_entry(rough, metallic):
    """A Tiles' roughness entry with the material's metal in it, as tile_texels reads it (a Sheet's layers have their own)."""
    if isinstance(rough, Sheet):
        return rough
    return (*rough[:3], metallic, *rough[3:])


def tile_coordinates(tiles, size, own, flat):
    """The coordinates a mesh's tiled pictures are read through, corner by corner (numpy arrays): its `own` ones as
    the game repeats the pictures over them, or for a flat surface its corners' x and y (`flat`) on an object `size`
    times its mesh."""
    if tiles.source == FLAT:
        return flat * flat_repeats(tiles.scale, size)
    times, plus = repeats(tiles.scale, tiles.offset)
    return own * times + plus


def repeats(scale, offset):
    """What a mesh's texture coordinates are multiplied by, and what is added to them, for a picture the game repeats
    `scale` times over them from `offset` on: Blender's run up a picture where the game's run down it."""
    return (scale[0], scale[1]), (offset[0], 1 - scale[1] - offset[1])


def flat_repeats(scale, size):
    """How often a flat surface's pictures repeat along one unit of its mesh: `scale` times along an engine unit, and
    the object is `size` times its mesh."""
    return scale[0] * size[0], scale[1] * size[1]


class Tiles(NamedTuple):
    """The pictures a material repeats over a surface, each made from one of the game's own: `colour` (a control
    picture's file, and the bottom, middle and top colours its gradient channel runs through), `normal` (a normal
    picture's file and its strength) and `rough` (a control picture's file, and the roughness its black and white
    stand for). A picture that is no control picture names its channels after those: `colour` the one the gradient
    is in and, for a cut-out, the one that says how solid a texel is; `rough` the one the roughness is in. `source`
    is what they are read through (FIRST, SECOND or FLAT), `scale` how often they repeat along
    it (for FLAT: along an engine unit) and `offset` where they start. `cut` is how solid a texel of a cut-out must
    be to show at all (leaves: the file's alphaCutoff)."""
    colour: tuple = None
    normal: tuple = None
    rough: tuple = None
    source: str = FIRST
    scale: tuple = (1.0, 1.0)
    offset: tuple = (0.0, 0.0)
    cut: float = None

    def frame(self):
        """How the mesh's coordinates are read: what the materials of one mesh share."""
        return self.source, self.scale, self.offset


# The layered shader the firs wear (shdv 911556380, read from its bytecode): the default Forge one (shdv -611533125), its
# colours, roughness, metal, normal and occlusion alike, that also shows no pixel where what its layers cover comes to less
# than ac_threshold (depth pass, shbc -1065817010). The base covers its pattern's green x its layer opacity x the wear
# picture's ALPHA; each further layer covers its pattern's green x its opacity x its mask, over the ones under it. It has
# no light through the leaves, and does not turn a normal round on a face's back. Two materials wear it in all of Forge;
# their ac_threshold (in the tag, not in the dump), by the material: the needles', and 0 for the bark.
# The needles' three meshes hold each card twice, back to back, each with normals of its own: one-sided faces.
# INFERRED from that: the game draws them so.
CUT_SHADER = 911556380
CUT_AT = {"1543728914": 0.3}


class SheetLayer(NamedTuple):
    """A layer of a Sheet: its pattern's file and its bumps', the colours its gradient runs through, the roughness its
    pattern's black and white stand for, and its metal."""
    pattern: str
    bumps: str
    bottom: tuple
    mid: tuple
    top: tuple
    black: float
    white: float
    metallic: float


class Sheet(NamedTuple):
    """One of the three pictures (`kind`) of a layered material whose own pictures and swatches all lie on one sheet, read
    through the same coordinates once: the wear picture's file, the mask's, and its layers (None for one that does not
    show). In a Tiles in the place of a picture made from one file."""
    wear: str
    mask: str
    layers: tuple
    kind: str


def sheet_texels(sheet, read, numpy):
    """A Sheet's picture as rows of texels, as the game's shader lays its layers (CUT_SHADER): the colours, sRGB-encoded,
    with how much is covered as a fourth value; the bumps, the layers' slopes added up; or in one picture the occlusion
    (red: the wear picture's), the roughness (green) and the metal (blue), as glTF reads them. `read(file)` gives a
    picture's stored channels."""
    wear, mask = read(sheet.wear), read(sheet.mask)
    size = wear.shape[:2]
    colour, slope = numpy.zeros((*size, 3)), numpy.zeros((*size, 2))
    cover, rough, metal = (numpy.zeros((*size, 1)) for _ in range(3))
    for index, layer in enumerate(sheet.layers):
        if layer is None:
            continue
        pattern, bumps = (sized(read(path), size, numpy) for path in (layer.pattern, layer.bumps))
        share = pattern[..., GREEN, None] * (sized(mask, size, numpy)[..., index - 1, None] if index else 1.0)
        ramp = sum(numpy.array(c) * part for c, part in zip((layer.bottom, layer.mid, layer.top), _ramp(pattern[..., RED, None])))
        cover = cover + (1 - cover) * share if index else share * wear[..., 3:4]
        colour = colour + (ramp - colour) * share
        rough = rough + (layer.black + (layer.white - layer.black) * pattern[..., BLUE, None] - rough) * share
        metal = metal + (layer.metallic - metal) * share
        slope = slope + (bumps[..., :2] * 2 - 1) * share
    if sheet.kind == COLOUR_TILE:
        made = [numpy.where(colour <= 0.0031308, colour * 12.92, 1.055 * numpy.maximum(colour, 0.0031308) ** (1 / 2.4) - 0.055), cover]
    elif sheet.kind == NORMAL_TILE:
        made = [numpy.stack(normal_texel((slope[..., 0] + 1) / 2, (slope[..., 1] + 1) / 2, 1.0), axis=-1)]
    else:
        made = [wear[..., :1], rough, metal]
    return numpy.clip(numpy.concatenate(made, axis=-1), 0.0, 1.0).astype(numpy.float32)


def _ramp(where):
    """How much of its bottom, middle and top colour a layer shows at a place along its gradient (gradient)."""
    low, high = _positive(1 - 2 * where), _positive(2 * where - 1)
    return low, 1 - low - high, high


def sized(texels, size, numpy):
    """A picture's texels at another picture's size, each the nearest: a mask of one texel covers the whole sheet."""
    rows, columns = ((numpy.arange(to) * have // to) for to, have in zip(size, texels.shape))
    return texels[rows][:, columns]


# A rock as its shader draws it (ROCK_SHADER's pixel shader, read from its bytecode): three layers, each a control
# picture (roughness, occlusion, height and where along its three colours the colour is), a normal picture and how
# often they repeat; a mask picture whose red and green say where the second and the third layer show; and the rock's
# own large normal picture, in the model's axes, which stands for the surface's normal under the layers' bumps. The
# fields of each layer in the shader's buffer (byte offsets; the first layer lies under the others and has no opacity,
# height blend or mask of its own):
ROCK_LAYERS = (
    SimpleNamespace(control=512, normal=228, transform=528, bumps=240, bottom=176, mid=160, top=148, white=416, black=420, scale=8, offset=0,
                    second=212, world=216, strength=144, height=424, opacity=None, previous=None, blend=None, lift=None),
    SimpleNamespace(control=280, normal=112, transform=288, bumps=128, bottom=496, mid=480, top=464, white=268, black=272, scale=96, offset=104,
                    second=628, world=632, strength=68, height=260, opacity=16, previous=256, blend=264, lift=332),
    SimpleNamespace(control=380, normal=72, transform=400, bumps=80, bottom=368, mid=352, top=336, white=316, black=320, scale=200, offset=192,
                    second=220, world=224, strength=208, height=328, opacity=188, previous=324, blend=308, lift=312))
# macro_normal_map (its index, transform and intensity), macro_mask_map (index and transform), macroNormalBlendStart
# and macroNormalDistanceBlendEnd
ROCK_MACRO = SimpleNamespace(normal=28, transform=48, strength=64, mask=428, mask_transform=448, start=24, end=20)
NO_TRANSFORM = (1.0, 1.0, 0.0, 0.0)


class RockLayer(NamedTuple):
    """One layer of a rock: its control and normal pictures' files, its bottom, middle and top colours, the roughness
    its control picture's black and white stand for, how often each picture repeats and from where (`frame` and
    `bumps_frame`: a scale and an offset), whether they are read through the mesh's second coordinates, its normal
    picture's strength, its height's scale, and how it lies over the layers under it: its opacity, how much the
    height under it pushes it back (`previous`), how sharp its edge is (`blend`) and what is added to its mask (`lift`)."""
    control: str
    bumps: str
    colours: tuple
    rough: tuple
    frame: tuple
    bumps_frame: tuple
    second: bool
    strength: float
    height: float
    opacity: float = 1.0
    previous: float = 0.0
    blend: float = 0.0
    lift: float = 0.0


class Rock(NamedTuple):
    """A rock's whole material: its own normal picture's file and strength, its mask picture's file and its three
    layers, the lowest first."""
    macro: str
    mask: str
    strength: float
    layers: tuple


def _framed(scale, offset, transform):
    """How often a picture repeats and from where: a layer's scale and offset, then the picture's own transform."""
    return ((scale[0] * transform[0], scale[1] * transform[1]), (offset[0] * transform[0] + transform[2], offset[1] * transform[1] + transform[3]))


def _transform(probed, offset):
    found = probed.at(offset, 4)
    return found if found and found[0] and found[1] else NO_TRANSFORM


def _rock_layer(probed, at, picture):
    """One layer of a probed rock material; None when the buffer or the data folder lacks something of it, or it is
    laid over the world rather than over the mesh (no rock of the game is)."""
    colours = tuple(probed.at(offset, 3) for offset in (at.bottom, at.mid, at.top))
    control, bumps = picture(probed.textures.get(at.control)), picture(probed.textures.get(at.normal))
    numbers = [probed.one(offset) for offset in (at.black, at.white, at.strength, at.height)]
    scale, offset = probed.at(at.scale, 2), probed.at(at.offset, 2)
    if None in colours or None in numbers or not control or not bumps or not scale or not offset or probed.one(at.world):
        return None
    over = [probed.one(offset) if offset is not None else default for offset, default in ((at.opacity, 1.0), (at.previous, 0.0), (at.blend, 0.0), (at.lift, 0.0))]
    if None in over:
        return None
    return RockLayer(str(control), str(bumps), tuple(tuple(float(v) for v in c) for c in colours), (numbers[0], numbers[1]),
                     _framed(scale, offset, _transform(probed, at.transform)), _framed(scale, offset, _transform(probed, at.bumps)),
                     bool(probed.one(at.second)), numbers[2], numbers[3], *over)


def rock_of(probed, picture):
    """A probed rock material whole (a Rock), `picture` giving a bitmap's file; None when something of it is missing,
    or its own normal picture fades with distance or is read through a transform (none of the game's rocks': such a
    rock keeps its one repeated layer)."""
    at = ROCK_MACRO
    macro, mask = picture(probed.textures.get(at.normal)), picture(probed.textures.get(at.mask))
    strength, start, end = probed.one(at.strength), probed.one(at.start), probed.one(at.end)
    layers = [_rock_layer(probed, layer, picture) for layer in ROCK_LAYERS]
    plain = _transform(probed, at.transform) == NO_TRANSFORM and _transform(probed, at.mask_transform) == NO_TRANSFORM
    if not macro or not mask or None in (strength, start, end) or None in layers or not plain or end > start:
        return None
    return Rock(str(macro), str(mask), strength, tuple(layers))


MASK, MACRO, SURFACE, CONTROL, BUMPS = "mask", "macro", "surface", "control", "bumps"


class Sums:
    """A surface worked out from its pictures, as steps each written once, in the order they are worked out: a step
    is (operation, arguments), an argument an earlier step's number. Blender makes a shader node of each step
    (court.py), and `worked` works them out on numbers. The leaves: ("value", a number), ("picture", which, channel)
    (a texel's channel of one of the surface's pictures), ("surface",) (the surface's own normal), ("macro",) (the
    rock's own normal picture's, in the world, a unit long), ("frame", layer, x, y, z) (a normal in a layer's tangent
    frame, in the world; y up the picture) and ("part", a vector step, an axis)."""

    def __init__(self):
        self.steps = []
        self.known = {}

    def step(self, operation, *arguments):
        key = (operation, *arguments)
        if key not in self.known:
            self.known[key] = len(self.steps)
            self.steps.append(key)
        return self.known[key]

    def of(self, value):
        """A step's number as it is; a number (always written as a float) as its value step."""
        return self.step("value", value) if isinstance(value, float) else value

    def two(self, operation, a, b):
        if isinstance(a, float) and isinstance(b, float):  # two numbers are worked out now
            return WORKED[operation](a, b)
        return self.step(operation, self.of(a), self.of(b))

    def add(self, a, b):
        return self.two("add", a, b)

    def sub(self, a, b):
        return self.two("sub", a, b)

    def mul(self, a, b):
        return self.two("mul", a, b)

    def div(self, a, b):
        return self.two("div", a, b)

    def below(self, a, b):
        """1 where a is under b, else 0."""
        return self.two("below", a, b)

    def sat(self, a):
        return _clamp(a) if isinstance(a, float) else self.step("sat", a)

    def root(self, a):
        return WORKED["root"](a) if isinstance(a, float) else self.step("root", a)

    def mix(self, a, b, t):
        return self.add(a, self.mul(self.sub(b, a), t))

    def picture(self, which, channel):
        return self.step("picture", which, channel)

    def parts(self, vector):
        return tuple(self.step("part", vector, axis) for axis in range(3))

    def dot(self, a, b):
        return self.add(self.add(self.mul(a[0], b[0]), self.mul(a[1], b[1])), self.mul(a[2], b[2]))

    def cross(self, a, b):
        return tuple(self.sub(self.mul(a[i], b[j]), self.mul(a[j], b[i])) for i, j in ((1, 2), (2, 0), (0, 1)))

    def each(self, operation, a, b):
        """An operation on each axis of a vector; `b` a vector or one number for all."""
        return tuple(operation(x, b[axis] if isinstance(b, tuple) else b) for axis, x in enumerate(a))

    def turned(self, start, end, vector):
        """A vector turned as `start` turns onto `end` (the shortest way: the shader's quaternion between two normals)."""
        along = self.add(1.0, self.dot(start, end))
        length = self.root(self.mul(2.0, along))
        axis, w = self.each(self.div, self.cross(start, end), length), self.div(along, length)
        kept = self.each(self.mul, vector, self.sub(self.mul(w, w), self.dot(axis, axis)))
        swung = self.each(self.mul, axis, self.mul(2.0, self.dot(axis, vector)))
        return self.each(self.add, self.each(self.add, swung, self.each(self.mul, self.cross(axis, vector), self.mul(2.0, w))), kept)

    def worked(self, read):
        """Every step's value: `read(step)` gives a leaf's (a picture's channel, a vector's three numbers; for a
        frame it is given the step with its x, y and z worked out)."""
        values = []
        for operation, *arguments in self.steps:
            if operation == "value":
                values.append(arguments[0])
            elif operation in ("picture", SURFACE, MACRO):
                values.append(read((operation, *arguments)))
            elif operation == "frame":
                values.append(read((operation, arguments[0], *(values[i] for i in arguments[1:]))))
            elif operation == "part":
                values.append(values[arguments[0]][arguments[1]])
            else:
                values.append(WORKED[operation](*(values[i] for i in arguments)))
        return values


WORKED = {"add": lambda a, b: a + b, "sub": lambda a, b: a - b, "mul": lambda a, b: a * b, "div": lambda a, b: a / b,
          "below": lambda a, b: 1.0 if a < b else 0.0, "sat": lambda a: _clamp(a), "root": lambda a: math.sqrt(max(a, 0.0))}


def _rock_weight(sums, layer, mask, height, under):
    """How much of a layer shows over those under it: its mask (with its lift) three times over, its own height
    against the height under it, sharpened by its blend range, times its opacity."""
    shown = sums.sat(sums.add(sums.sub(sums.sub(height, 1.0), under), sums.mul(3.0, sums.sat(sums.add(mask, layer.lift)))))
    return sums.mul(sums.sat(sums.sub(sums.mul(10.0 * layer.blend + 1.0, shown), 5.0 * layer.blend)), layer.opacity)


def _rock_layer_steps(sums, number, layer):
    """One layer's colour, roughness, occlusion, height (about its middle) and normal in the world."""
    control = [sums.picture((CONTROL, number), channel) for channel in range(4)]
    where = control[GRADIENT_CHANNEL]
    low, high = sums.sat(sums.sub(1.0, sums.mul(2.0, where))), sums.sat(sums.sub(sums.mul(2.0, where), 1.0))
    mid = sums.sub(sums.sub(1.0, low), high)
    colour = tuple(sums.add(sums.add(sums.mul(b, low), sums.mul(m, mid)), sums.mul(t, high)) for b, m, t in zip(*layer.colours))
    rough = sums.add(sums.mul(control[ROUGH_CHANNEL], layer.rough[1]), layer.rough[0])
    shade = sums.sat(sums.add(sums.mul(_clamp(layer.strength), sums.sub(control[OCCLUSION_CHANNEL], 1.0)), 1.0))
    height = sums.mul(layer.height, sums.sub(control[HEIGHT_CHANNEL], 0.5))
    # The normal picture stores -1..1 as 0..1; its y runs down the picture, a tangent frame's up it
    x, y = (sums.mul(sums.sub(sums.mul(2.0, sums.picture((BUMPS, number), channel)), 1.0), layer.strength) for channel in (RED, GREEN))
    z = sums.root(sums.sat(sums.sub(sums.sub(1.0, sums.mul(x, x)), sums.mul(y, y))))
    normal = sums.parts(sums.step("frame", number, x, sums.sub(0.0, y), z))
    return colour, rough, shade, height, normal


def rock_surface(rock):
    """A rock's surface as its shader works it out (a Sums), and the steps that are its colour (linear red, green and
    blue), its normal in the world (not yet a unit long), its roughness and its occlusion; and, for a viewer that
    lays the layers itself, how much of the second and of the third layer shows (`weights`) and the rock's own normal
    (`own`). The second layer lies over
    the first where the mask's red says, their colours, roughness, occlusion, heights and normals mixed; the third
    lies over both where its green says: its colour is laid over theirs as a hard light (not mixed), their normal is
    turned onto its own. The whole is then turned from the surface's normal onto the rock's own normal picture's.
    Left out: the blend with the terrain a rock stands in (it reads the level's terrain, which a court does not carry)."""
    sums = Sums()
    mask = [sums.picture((MASK,), channel) for channel in (RED, GREEN)]
    first, second, third = (_rock_layer_steps(sums, number, layer) for number, layer in enumerate(rock.layers))
    over = _rock_weight(sums, rock.layers[1], mask[0], second[3], sums.mul(rock.layers[1].previous, first[3]))
    colour = sums.each(lambda a, b: sums.mix(a, b, over), first[0], second[0])
    rough, shade, height = (sums.mix(first[i], second[i], over) for i in (1, 2, 3))
    normal = sums.each(lambda a, b: sums.mix(a, b, over), first[4], second[4])
    top = _rock_weight(sums, rock.layers[2], mask[1], third[3], sums.mul(rock.layers[2].previous, height))
    dark = sums.each(lambda a, b: sums.mul(sums.mul(2.0, a), b), third[0], colour)
    light = sums.each(lambda a, b: sums.sub(1.0, sums.mul(sums.mul(2.0, sums.sub(1.0, a)), sums.sub(1.0, b))), third[0], colour)
    laid = tuple(sums.mix(l, d, sums.below(c, 0.5)) for l, d, c in zip(light, dark, third[0]))
    colour = tuple(sums.mix(c, l, top) for c, l in zip(colour, laid))
    rough, shade = sums.mix(rough, third[1], top), sums.mix(shade, third[2], top)
    surface = sums.parts(sums.step(SURFACE))
    normal = tuple(sums.mix(n, t, top) for n, t in zip(normal, sums.turned(surface, third[4], normal)))
    own = sums.each(sums.mul, sums.parts(sums.step(MACRO)), rock.strength)
    return sums, SimpleNamespace(colour=tuple(sums.of(c) for c in colour), normal=tuple(sums.of(n) for n in sums.turned(surface, own, normal)),
                                 rough=sums.of(rough), shade=sums.of(shade), weights=(sums.of(over), sums.of(top)), own=tuple(sums.of(n) for n in own))


# A rock's pictures (its colours, its normals, and its occlusion, roughness and metal together) are baked through the
# coordinates its own normal picture is read through, one set for a material: within NEAR_METERS at ROCK_PICTURE a side,
# further out with the texels it takes to fill a view at its distance (as picture_budget), never under ROCK_SMALLEST.
ROCK_PICTURE, ROCK_SMALLEST = 1024, 512
# Four pictures a rock: its colours, its own normals, its occlusion and roughness, and how much of each layer shows
ROCK_PICTURES = 4


def rock_side(area, distance):
    """The side of a rock's baked pictures: `area` (m2) is the largest surface an object shows of it, `distance` how
    far from the court's centre the nearest stands."""
    if distance <= NEAR_METERS or area <= 0:
        return ROCK_PICTURE
    filling = 2 ** int(math.log2(max(1.0, APPARENT_TEXELS * math.sqrt(area) / distance)))
    return max(ROCK_SMALLEST, min(ROCK_PICTURE, filling))


def rock_picture_side(side, source, repeats):
    """The side a layer's picture is read at while a rock is baked `side` px a side: it repeats `repeats` times
    over the rock, so more texels than the bake has for one repeat would only be skipped over (a bake reads one
    texel a pixel). A power of two, at most the picture's own."""
    wanted = max(1.0, side / max(repeats, 1.0))
    return max(1, min(source, 2 ** math.ceil(math.log2(wanted))))


class Stone:
    """A rock material whole on a court: the paint it was decided as, and each mesh that wears it with the slot, the
    largest surface (m2) an object shows of it and its objects."""

    def __init__(self, paint):
        self.paint = paint
        self.meshes = {}

    def add(self, mesh, slot, instance, area):
        worn = self.meshes.setdefault((mesh.name, slot), [mesh, slot, 0.0, []])
        worn[2] = max(worn[2], area)
        worn[3].append(instance)

    def baked(self):
        """The mesh the pictures are baked on (the one that shows the largest surface) and its slot: a rock's sizes
        share its pictures, as they share the game's."""
        mesh, slot, _, _ = max(self.meshes.values(), key=lambda worn: worn[2])
        return mesh, slot

    def instances(self):
        return [(instance, slot) for _, slot, _, instances in self.meshes.values() for instance in instances]

    def side(self):
        return rock_side(max(worn[2] for worn in self.meshes.values()), nearest([instance for instance, _ in self.instances()]))


def rock_plan(stones):
    """What baking the rocks takes: how many pictures and how many pixels (as bake_plan)."""
    stones = list(stones)
    return ROCK_PICTURES * len(stones), sum(ROCK_PICTURES * stone.side() ** 2 for stone in stones)


class Materials:
    """Decides how each material of a court looks. `blender` is what court.py gives it: image_mean(path) (the mean
    red, green, blue and alpha of a picture as stored, or None), new_material(name, look, pictures, glow) (pictures: what a
    bake gave, or None for a flat colour), paint(object, slot, material), areas(mesh, scale) (the surface in m2 of each
    material slot of a mesh at an object's scale), bake(mesh, graphs, size, glow, work) (the pictures of a mesh's slots, baked at `work` px and scaled to `size`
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
        self.tiled = {}
        self.frames = {}
        self.repeating = []
        # The rocks baked whole: {Rock: Stone}
        self.stones = {}
        self.bare = {}
        # The light bridges' hard lights, numbered as their materials name them (hard_light_name)
        self.hard_lights = {}
        # The water surfaces a viewer can draw per pixel, by the name of the material that shows each: {name: Water}
        self.waters = {}

    def picture(self, bitmap):
        """A bitmap's picture: the one the dumper's research mode wrote for a shader the dump does not describe, else
        the dump's own; None when the data folder has neither."""
        return None if bitmap is None else bitmap_file(Path(self.data, PROBE), bitmap) or bitmap_file(self.data, bitmap)

    def mean(self, bitmap):
        """The mean of a bitmap's picture, read once; None when the data folder lacks it."""
        if bitmap not in self.means:
            path = self.picture(bitmap)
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

    def repainted(self, custom, index, layer):
        """A layer of a material's style (its `index` counts from the base) as the map's own material `custom` (an id,
        0 for none) shows it, with the game's own emissive amount."""
        choice = next(iter(self.custom[custom].layers[index:index + 1]), None) if custom in self.custom else None
        return layer if choice is None else forge_layer(layer, choice, self.swatches, self.palette)

    def repaint(self, custom, index, layer, strength=None):
        """That layer as Blender puts it in Ekur's graph: its glow over its material's `strength` (picture_glow), so
        the baked picture holds it."""
        return picture_glow(self.repainted(custom, index, layer), strength)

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
        layers = [self.repainted(custom, i, layer) for i, layer in enumerate(layers)]
        textures = material.get("textures") or {}
        covers = self.covers(textures)
        most = main_look(layers, covers) or NEUTRAL
        style_shown = self.restyle(custom, coating)
        if material.get("shader") == CUT_SHADER:
            return self.cut_layers(name, layers, textures, style_shown, most, info)
        glow = any(layer and not layer.get("disabled") and layer.get("emissive_amount") for layer in layers)
        main = next((layer for layer in layers if layer and not layer.get("disabled") and layer_look(layer) == most), None)
        graph = Graph(name, style, custom, glow, glow_strength(layers), uneven_metal(layers, covers, style_shown))
        return blended(material, Paint(Look(WHITE, most.roughness, most.metallic), "baked from its layers", True, graph,
                                       self.swatch_tiles(main, info)))

    def cut_layers(self, name, layers, textures, style, most, info):
        """A material of the layered shader that cuts out (CUT_SHADER), the firs' needles and their bark: never baked. The
        needles' pictures are one sheet of boughs their cards are cut from, read through the mesh's own coordinates; a
        bake of a tree's 6,196 cards has a texel or two for each and nowhere to say where a card ends. The bark, which is
        cut nowhere, repeats the swatch of the layer that shows most."""
        cut, asg = CUT_AT.get(str(name), 0.0), bitmap_file(self.data, textures.get("Asg"))
        sheets = self.sheets(layers, textures, style) if cut and asg else None
        if sheets is not None:
            colour, normal, rough = (Sheet(str(asg), *sheets, kind) for kind in (COLOUR_TILE, NORMAL_TILE, ROUGH_TILE))
            return Paint(Look(most.color, most.roughness, most.metallic, one_sided=True), "its layers over its sheet of boughs, cut out",
                         tiles=Tiles(colour, normal, rough, cut=cut))
        main = next((layer for layer in layers if layer and not layer.get("disabled") and layer_look(layer) == most), None)
        return Paint(most, "the swatch of the layer that shows most", tiles=self.swatch_tiles(main, info))

    def sheets(self, layers, textures, style):
        """The mask picture and the layers of a cut-out layered material whose pictures all lie on one sheet, as Sheet
        holds them; None when they do not (a swatch that repeats), when grime or scratches lie over them, or when the
        data folder lacks a picture."""
        shown = tuple(None if not layer or layer.get("disabled") else self.sheet_layer(layer) for layer in layers[:4])
        mask = bitmap_file(self.data, textures.get("Mask0"))
        if mask is None or not shown or shown[0] is None or False in shown or (style.get("grime_amount") or 0.0) > 0 or (style.get("scratch_amount") or 0.0) > 0:
            return None
        return str(mask), shown

    def sheet_layer(self, layer):
        """A layer as Sheet holds it; False for one that is not on the sheet."""
        gradient, bumps = bitmap_file(self.data, layer.get("gradient_bitmap")), bitmap_file(self.data, layer.get("normal_bitmap"))
        alike = all(tuple(layer.get(key) or (1.0, 1.0)) == (1.0, 1.0) for key in ("gradient_transform", "normal_transform"))
        if gradient is None or bumps is None or not alike or any(key not in layer for key in GRADIENT):
            return False
        amount = (layer.get("roughness") or SWATCH_ROUGHNESS) / SWATCH_ROUGHNESS
        return SheetLayer(str(gradient), str(bumps), *(_colour(layer[key]) for key in ("bot_color", "mid_color", "top_color")),
                          *(_clamp(layer.get(key, 0.8) * amount) for key in ("roughness_black", "roughness_white")), _clamp(layer.get("metallic") or 0.0))

    def swatch_tiles(self, layer, info):
        """A layer's own pictures as the game repeats them over a surface (its swatch's gradient picture through its
        three colours, its roughness and, where they repeat alike, its bumps): what a surface too large for a baked
        picture shows of its material, all over (a layered material's other layers are then not shown). None when
        the data folder lacks the gradient picture."""
        if not layer or any(key not in layer for key in GRADIENT):
            return None
        picture = bitmap_file(self.data, layer.get("gradient_bitmap"))
        density, repeat = info.get("texel_density") or (1.0, 1.0), layer.get("gradient_transform") or (1.0, 1.0)
        scale = (density[0] * repeat[0], density[1] * repeat[1])
        if picture is None or not all(scale):
            return None
        bumps = bitmap_file(self.data, layer.get("normal_bitmap"))
        alike = tuple(layer.get("normal_transform") or (1.0, 1.0)) == tuple(repeat)
        amount = (layer.get("roughness") or SWATCH_ROUGHNESS) / SWATCH_ROUGHNESS
        black, white = (_clamp(layer.get(key, 0.8) * amount) for key in ("roughness_black", "roughness_white"))
        colours = tuple(_colour(layer[key]) for key in ("bot_color", "mid_color", "top_color"))
        return Tiles((str(picture), *colours, SWATCH_GRADIENT), (str(bumps), 1.0) if bumps and alike else None,
                     (str(picture), black, white, SWATCH_ROUGH), FIRST, scale, tuple(info.get("material_offset") or (0.0, 0.0)))

    def diffuse(self, name, material):
        """A material of one colour picture: baked from Ekur's graph (the picture, tinted), its glow with it but for one
        the object's state puts out (UNLIT)."""
        textures = material.get("textures") or {}
        if bitmap_file(self.data, textures.get("Color")) is None:
            return Paint(NEUTRAL, "its colour picture is not in the data", False)
        info = material.get("diffuse_info") or {}
        roughness = (_clamp(info.get("roughness_white", 0.8)) + _clamp(info.get("roughness_black", 0.8))) / 2
        metallic = (_clamp(info.get("metallic_white", 0.0)) + _clamp(info.get("metallic_black", 0.0))) / 2
        return blended(material, Paint(Look(WHITE, round(roughness, 2), round(metallic, 2)), "baked from its colour picture", True,
                                       Graph(name, 0, 0, "Emissive" in textures and name not in UNLIT)))

    def glowing(self, material):
        info = material.get("illum_info") or {}
        color = tuple(_clamp(c) for c in info.get("color") or (1.0, 1.0, 1.0))
        return Paint(Look(color, emissive=tuple(c * _clamp(info.get("intensity", 1.0)) for c in color)), "its own light colour")

    def water_look(self, probed, at):
        """Forge's water: the colour deep water scatters as its shader lights it, its roughness, and its first layer
        of waves repeated over the plane. Where the water is deep the shader's own light is
        0.5 x fog_color_btm x fog_cloudiness x (1 - surface_energy_loss) x the light on it (the rest of what it shows
        is what lies under the water, refracted, and what it reflects)."""
        deep, roughness = probed.at(at.deep, 3), probed.one(at.roughness)
        cloudiness, loss = probed.one(at.cloudiness), probed.one(at.loss)
        if deep is None or roughness is None or cloudiness is None or loss is None:
            return None
        share = WATER_FOG_SHARE * _clamp(cloudiness) * _clamp(1.0 - loss)
        deep = tuple(c * share for c in deep)
        waves, scale, strength = self.picture(probed.textures.get(at.normal)), probed.at(at.transform, 2), probed.one(at.strength)
        tiles = Tiles(normal=(str(waves), strength), source=FLAT, scale=scale) if waves and strength and scale and all(scale) else None
        return Paint(Look(_colour(deep), round(_clamp(roughness), 2)), "its water shader's deep colour as it lights it, roughness and waves", tiles=tiles,
                     water=water(probed, self.picture, self.mean))

    def layer_look(self, probed, at):
        """A rock, snow or ice: the one of its shader's layers that shows all over (`at`), as that layer's control
        picture run through its three colours, its roughness and its bumps, repeated as often as the shader repeats
        them (the layer's own scale and offset, where it has them, and its picture's transform)."""
        colours = [probed.at(offset, 3) for offset in (at.bottom, at.mid, at.top)]
        control, mean = self.picture(probed.textures.get(at.control)), self.mean(probed.textures.get(at.control))
        black, white = probed.one(at.black), probed.one(at.white)
        if None in colours or mean is None or black is None or white is None:
            return None
        bumps, strength = self.picture(probed.textures.get(at.normal)), probed.one(at.strength)
        scale, offset = _field(probed, at.scale, (1.0, 1.0)), _field(probed, at.offset, (0.0, 0.0))
        transform = probed.at(at.transform, 4)
        if not transform or not (transform[0] and transform[1]):  # a picture without a transform of its own repeats once
            transform = (1.0, 1.0, 0.0, 0.0)
        tiles = Tiles((str(control), *colours), (str(bumps), strength) if bumps and strength else None, (str(control), black, white),
                      SECOND if at.second is not None and probed.one(at.second) else FIRST,
                      (scale[0] * transform[0], scale[1] * transform[1]), (offset[0] + transform[2], offset[1] + transform[3]))
        look = Look(_colour(gradient(*colours, mean[GRADIENT_CHANNEL])), round(_clamp(black + (white - black) * mean[ROUGH_CHANNEL]), 2))
        # A rock is more than that layer: whole, it is baked where its mesh can be (dress), else the layer is repeated
        return Paint(look, f"{at.what}: colours, roughness and bumps", tiles=tiles, rock=rock_of(probed, self.picture) if at is ROCK_AT else None)

    def foliage_look(self, probed, at):
        """Leaves on cards (a bush's boughs): the colour is the gradient channel of the leaves' picture through the
        shader's three colours, tinted by its surface tint; a texel shows where the picture's transparency channel
        is above the shader's threshold; bumps and roughness are the second picture's. Read through the mesh's own
        coordinates, once. (The shader's metallic, translucency and time-of-day fields are not carried.)"""
        tint = probed.at(at.tint, 3)
        colours = [probed.at(offset, 3) for offset in (at.bottom, at.mid, at.top)]
        leaves, mean = self.picture(probed.textures.get(at.control)), self.mean(probed.textures.get(at.control))
        black, white, cut = probed.one(at.black), probed.one(at.white), probed.one(at.cut)
        if None in colours or None in (tint, mean, black, white, cut):
            return None
        colours = [_colour(c * t for c, t in zip(colour, tint)) for colour in colours]
        second, rough = self.picture(probed.textures.get(at.normal)), self.mean(probed.textures.get(at.normal))
        tiles = Tiles((str(leaves), *colours, FOLIAGE_GRADIENT, FOLIAGE_CUT), (str(second), 1.0) if second else None,
                      (str(second), black, white, FOLIAGE_ROUGH) if second else None, cut=_clamp(cut))
        roughness = _clamp(black + (white - black) * rough[FOLIAGE_ROUGH]) if rough else 0.8
        return Paint(Look(_colour(gradient(*colours, mean[FOLIAGE_GRADIENT])), round(roughness, 2)),
                     "its foliage shader's colours, cut-out, roughness and bumps", tiles=tiles)

    def glass_look(self, probed, at):
        """Forge's glass: one colour (its control picture's mean along its gradient), roughness and metal, as solid as
        its alpha picture says, one layer. The nine panes' alpha pictures store 0.13 for Glass Transparent 10% up to 0.95
        for 90% (0.83 for 80%); their curve is sRGB (the bitmap tags'), so the shader samples 0.015 to 0.89 (0.66 for
        80%) and writes that to alpha as it is. The pane's material and model say an ordinary alpha blend (`AlphaBlend`;
        the model's pipeline state: alpha_blend, no depth written): the number is how solid the pane is, not how
        see-through."""
        colours = [probed.at(offset, 3) for offset in (at.bottom, at.mid, at.top)]
        mean, solid = self.mean(probed.textures.get(at.control)), self.mean(probed.textures.get(at.alpha))
        black, white, metallic = probed.one(at.black), probed.one(at.white), probed.one(at.metallic)
        if None in colours or None in (mean, solid, black, white, metallic):
            return None
        look = Look(_colour(gradient(*colours, mean[GRADIENT_CHANNEL])), round(_clamp(black + (white - black) * mean[ROUGH_CHANNEL]), 2),
                    round(_clamp(metallic), 2), alpha=round(linear(_clamp(solid[0])), 2), one_sided=True)
        # The picture's five-bit red is two values, a dark and a light one, in blocks: what mottles a pane near by
        pane = HardLight((), ((GLASS_OPACITY, str(self.picture(probed.textures.get(at.alpha)))),), GLASS_LAYER)
        return Paint(look, "its glass shader's colour, roughness and metal, as solid as its alpha picture says", hard_light=pane)

    def bridge_look(self, probed, at):
        """A light bridge's panel: hard light of one colour, which is all it shows, as dense as its shader makes it
        at least (what its moving patterns add to that is left out)."""
        glow, strength = probed.at(at.glow, 3), probed.one(at.strength)
        least, opacity = probed.one(at.least), probed.one(at.opacity)
        if None in (glow, strength, least, opacity):
            return None
        colour = _colour(c * strength for c in glow)
        return Paint(Look(colour, emissive=colour, alpha=round(_clamp(least * opacity), 2)), "its hard light shader's colour and least density",
                     hard_light=hard_light(probed, self.picture))

    def beam_look(self, probed, at):
        """A light bridge's beam, which the game adds to what is behind it: its tint as a glow (at the tint itself at
        most, as a picture's glow), as solid as its soft-edged alpha picture and its mask make it on the whole."""
        tint, strength, bias = probed.at(at.tint, 3), probed.one(at.strength), probed.one(at.bias)
        soft, mask = self.mean(probed.textures.get(at.alpha)), self.mean(probed.textures.get(at.mask))
        if None in (tint, strength, bias, soft, mask):
            return None
        colour = _colour(tint)
        alpha = soft[0] * _clamp(mask[0] + bias) * strength
        return Paint(Look(colour, emissive=colour, alpha=round(_clamp(alpha), 2)), "its light beam shader's tint, alpha picture and mask",
                     hard_light=hard_light(probed, self.picture, "lightBeam"))

    def shaded(self, name):
        """A material of a shader the dump does not describe, from what the dumper's research mode wrote of it; None
        when the data folder has none of that, the shader is not one read here or something it needs is missing. A few are
        known here by what their masks show alone (ONE_LAYER)."""
        if name in ONE_LAYER:
            return Paint(ONE_LAYER[name], "the one layer its mask shows")
        probed = read_probed(read_json(Path(self.data, PROBE, "materials", f"{name}.json")))
        recipe, at = SHADERS.get(probed.shader, (None, None)) if probed else (None, None)
        return getattr(self, recipe)(probed, at) if recipe else None

    def decide(self, name, style, custom):
        """How a material is shown, by the kind of shader the data says it has; None for one that is not (a decal)."""
        material = None if name in STAND_INS else self.definition(name)
        if material is None:
            return (None if name in STAND_INS else self.shaded(name)) or \
                Paint(NEUTRAL, "the game's stand-in for a material it lacks" if name in STAND_INS else "not in the data", False)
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
        return self.shaded(name) or Paint(NEUTRAL if blend == "Opaque" else SEE_THROUGH, f"its shader is not in the data ({kind}, {blend})", False)

    def paint_of(self, name, style, material_id):
        """How a model's material is shown on an object: `name` is the material's (Blender may have numbered it),
        `style` the object's representation's and `material_id` the map's own material for it (0 for none). None for
        a material that is not shown (a decal)."""
        key = (str(name).split(".")[0], style, material_id if material_id in self.custom else 0)
        if key not in self.paints:
            self.paints[key] = self.decide(*key)
        return self.paints[key]

    def material(self, look, pictures=None, skin=None, tiles=None, distance=0.0, coating=-1, hard_light=None, glow=1.0, water=None):
        """The Blender material of a look: one for each look, shared by everything that looks so; a baked one is its
        skin's alone (one for each coating its slots wear, named for it: coating.material_name), and a tiled one is
        shared by everything that repeats the same pictures the same way. A tiled one is made for the first that asks,
        whose `distance` from the court (the nearest it stands) sizes its pictures."""
        name = look.name()
        if tiles is not None:
            name += f"-p{self.tiled.setdefault(tiles, len(self.tiled))}"
        elif skin is not None:
            name += f"-t{skin}"
            if coating >= 0:
                name = infinite_coating.material_name(name, coating)
        elif hard_light is not None:
            # Each hard light's own: its flat look stays for a viewer that does not draw the extension
            name = hard_light_name(name, self.hard_lights.setdefault(hard_light, len(self.hard_lights)))
        if water is not None:
            self.waters[name] = water
        if name not in self.made:
            if tiles is not None:
                self.made[name] = self.blender.new_tiled(name, look, tiles, distance)
            else:
                self.made[name] = self.blender.new_material(name, look, pictures, glow)
        return self.made[name]

    def own_paint(self, own, style, material_id):
        paint = self.paint_of(own, style, material_id)
        return paint and paint._replace(name=own)

    def paints_of(self, mesh, rep, item):
        """The paint of each material slot of a mesh on a map object (a mesh always has one to paint). A slot without
        a material, or with the game's stand-in for one, shows the object's own material where the object has one
        (OWN); else a mesh without a material is neutral, and so is a water object all over. None when none of its
        materials is shown: such a mesh is not worth placing."""
        names = [slot.material.name if slot and slot.material else None for slot in list(mesh.material_slots) or [None]]
        style, material_id = rep.get("style", 0), getattr(item, "material_id", 0)
        thing = (getattr(item, "global_id", None), getattr(item, "variant", None))
        own = OWN.get(thing)
        if own is None and str(rep.get("model")) in self.water:
            return [WATER] * len(names)
        paints = [self.slot_paint(name, own, style, material_id, (*thing, str(rep.get("model")))) for name in names]
        return paints if any(paints) else None

    def slot_paint(self, name, own, style, material_id, thing):
        """The paint of one slot: the object's own material (`own`) where the mesh has none or the game's stand-in,
        else the mesh's. A slot left without either is counted for the log, by its object, variant and model."""
        if name is not None and name.split(".")[0] not in STAND_INS:
            return self.paint_of(name, style, material_id)
        if own is not None:
            return self.own_paint(own, style, material_id)
        self.bare[thing] = self.bare.get(thing, 0) + 1
        return NO_MATERIAL if name is None else self.paint_of(name, style, material_id)

    def unbaked(self, instance, mesh, paint, scale, skinned):
        """The material of a slot that is not baked: its tiled one, with the coordinates that needs, when the mesh
        can carry them, else its flat one."""
        if paint.hard_light is not None:
            return self.material(paint.look, hard_light=paint.hard_light)
        if paint.tiles is None or skinned or self.frames.setdefault(mesh.name, paint.tiles.frame()) != paint.tiles.frame():
            return self.material(paint.look, water=paint.water)
        self.blender.tile(instance, paint.tiles, scale)
        return self.material(paint.look, tiles=paint.tiles, water=paint.water)

    def whole_rock(self, mesh, paints):
        """Whether a mesh's rock is baked whole: every material it shows is a rock read whole, and the mesh has the
        coordinates for it (a Blender that bakes no rocks has none)."""
        ready = getattr(self.blender, "rock_ready", None)
        return ready is not None and all(paint is None or paint.rock is not None for paint in paints) and ready(mesh)

    def dress(self, instance, mesh, paints, scale):
        """Paints an instance of a mesh, slot by slot, on its object: the mesh stays shared by objects of other
        materials. A flat slot is painted now, a baked one once its picture is (bake); a decal beside materials that
        are shown is there, and not seen. A tiled slot gets its pictures when the mesh has no baked slot and no slot
        that repeats pictures another way (a mesh has one set of texture coordinates in the file), else its flat
        look. The surface of each is counted for the report."""
        areas = list(self.blender.areas(mesh, scale))
        skinned = any(paint is not None and paint.graph is not None for paint in paints)
        whole = self.whole_rock(mesh, paints)
        baked = {}
        for slot, paint in enumerate(paints):
            area = areas[slot] if slot < len(areas) else 0.0
            if paint is None:
                self.blender.paint(instance, slot, self.material(HIDDEN))
                continue
            name = mesh.material_slots[slot].material.name.split(".")[0] if slot < len(mesh.material_slots) and mesh.material_slots[slot].material else "-"
            key = (paint.name or name, paint.why, paint.real)
            self.surface[key] = self.surface.get(key, 0.0) + area
            if paint.graph is not None:
                baked[slot] = (paint, area)
            elif whole:
                self.stones.setdefault(paint.rock, Stone(paint)).add(mesh, slot, instance, area)
            else:
                self.blender.paint(instance, slot, self.unbaked(instance, mesh, paint, scale, skinned))
        if baked:
            key = (mesh.name, tuple((slot, paint.graph) for slot, (paint, _) in baked.items()))
            skin = self.skins.setdefault(key, Skin(mesh, {slot: paint for slot, (paint, _) in baked.items()}))
            skin.instances.append(instance)
            skin.area = max(skin.area, sum(area for _, area in baked.values()))

    def bake(self):
        """Bakes each skin's picture, as large as the largest surface an object shows of it needs, and paints the
        objects that wear it. How many pictures were baked."""
        # The nearest first: a material that skins share is made for the first, so its pictures have the nearest one's budget
        for skin in sorted(tiled_skins(self.skins.values()), key=lambda skin: nearest(skin.instances)):
            distance = nearest(skin.instances)
            for instance in skin.instances:
                for slot, paint in skin.paints.items():
                    self.blender.tile(instance, paint.tiles, instance.scale)
                    self.blender.paint(instance, slot, self.material(paint.look, tiles=paint.tiles, distance=distance, water=paint.water))
            self.repeating.append(f"Too large to bake, its material repeated instead: {skin.mesh.name} {skin.area:.0f} m2")
        for number, skin in enumerate(baked_skins(self.skins.values())):
            # One picture holds the glow of all the skin's slots: over the strongest of them, which its materials multiply back
            glow = max(paint.graph.strength for paint in skin.paints.values())
            graphs = {slot: paint.graph._replace(strength=glow) for slot, paint in skin.paints.items()}
            near = nearest(skin.instances)
            pictures = self.blender.bake(skin.mesh, graphs, picture_size(skin.area, near), any(graph.glow for graph in graphs.values()), bake_side(skin.area, near))
            coatings = {slot: self.coating(skin.mesh, graph, near > COATED_METERS) if coated(near, skin.area) else -1 for slot, graph in graphs.items()}
            for instance in skin.instances:
                for slot, paint in skin.paints.items():
                    self.blender.paint(instance, slot, self.material(paint.look, pictures, number, coating=coatings[slot], glow=glow))
        self.bake_rocks()
        return len(baked_skins(self.skins.values()))

    def bake_rocks(self):
        """Bakes each rock's pictures on the mesh that shows most of it, and paints every object that wears it."""
        for number, stone in enumerate(self.stones.values()):
            mesh, slot = stone.baked()
            material = self.material(stone.paint.look, self.blender.bake_rock(mesh, slot, stone.paint.rock, stone.side()), f"r{number}")
            for instance, at in stone.instances():
                self.blender.rock_coordinates(instance)
                self.blender.paint(instance, at, material)

    def coating(self, mesh, graph, far=False):
        """The index of the coating a baked slot of `mesh` wears (Blender's coating(mesh, graph, far): the coating Ekur's
        graph reads as, among the court's), -1 for none: a Blender without coatings has none. `far`: it wears one only
        because it fills a view from there (fills_view)."""
        coating = getattr(self.blender, "coating", None)
        return -1 if coating is None else coating(mesh, graph, far)

    def notes(self):
        """What the report's lines do not say, for the export's log: the surfaces that repeat their material instead
        of being baked, and the objects most often placed whose mesh has no material (or the game's stand-in for
        one) and that name none of their own."""
        bare = sorted(self.bare.items(), key=lambda row: -row[1])[:MOST_BARE]
        rocks = [f"Rock baked whole: {stone.baked()[0].name} in {stone.side()} px, {len(stone.instances())} objects" for stone in self.stones.values()]
        return self.repeating + rocks + [f"No material of its own: object {thing} variant {variant} model {model}, {count} placed"
                                 for (thing, variant, model), count in bare]

    def report(self):
        """What the court's surface is made of, largest first: a line for each material and reason, saying whether it
        is the game's own look (real) or a neutral stand-in (fallback), over how many m2."""
        rows = sorted(self.surface.items(), key=lambda row: -row[1])
        lines = [f"ISR_COURT_MATERIAL {'real' if real else 'fallback'} {area:.0f} {name} {why}" for (name, why, real), area in rows]
        real = sum(area for (_, _, real), area in rows if real)
        return lines + [f"ISR_COURT_SURFACE real {real:.0f} fallback {sum(self.surface.values()) - real:.0f}"]


WHITE = (1.0, 1.0, 1.0)
# How many of the objects whose mesh has no material (or the game's stand-in) and that name none of their own the log lists.
MOST_BARE = 20
# What a decal beside materials that are shown becomes.
HIDDEN = Look((0.0, 0.0, 0.0), alpha=0.0)
# The game's own stand-in for a material it could not load (shaders\missingruntime, a checker picture): some models'
# default materials are it in the data, the alpine rocks' among them.
STAND_INS = ("4349481",)
# Materials of the shader a mode's stands and plates wear (four layers over one another by a mask picture), which the dump
# does not describe. The masks of these are one colour all over, so they show one layer: its middle colour (linear) and the
# middle of its roughness, neither a metal. Read from their tags (exact: colours, roughness, which layer; left out: the
# layer's own faint pattern).
ONE_LAYER = {
    "-981992482": Look((0.0648, 0.0648, 0.0648), 0.45),  # a ball's stand: its middle, a dark grey
    "1939271217": Look((0.0742, 0.0513, 0.0382), 0.35),  # the same in its other dress
    **dict.fromkeys(("-1303051040", "-46098160", "2024776256"), Look((0.0953, 0.0887, 0.0561), 0.31)),  # its rim, and a flag's plate: olive
    "2028492292": Look((0.0648, 0.0648, 0.0648), 0.48),  # that plate's middle: a dark grey
    **dict.fromkeys(("524624993", "1674640730"), Look((0.1812, 0.1946, 0.1946), 0.43)),  # and its trims: grey metal, painted
}
# Materials whose glow is a function of the object's state (their emissive colour goes from red through black to orange by
# an input the game's code sets) and that no in-game picture shows lit: the lamps of a ball's stand (20 pictures, measured)
UNLIT = frozenset({"-568993295"})
NO_MATERIAL = Paint(NEUTRAL, "the mesh has no material", False)
WATER = Paint(NEUTRAL, "Forge water: no material in the data", False)


# How a map stores a primitive the game builds to size (its variant selector's type; Ekur's ForgeObjectMode.Telescoping):
# a "telescoping asset" of corner, edge and face pieces. The game does not scale such an object's mesh about its
# pivot: each piece is placed between where the object's telescoping tag has it at the smallest and at the largest
# scale, per axis (the corners keep their size, the edges and faces stretch between them). The box that makes is as
# large as the model's scaled, but it grows about a point of the object's own, and not always in the model's frame.
TELESCOPING = 3
# {object: for each of its axes [a, b], or None}: the low side of the object's box at a scale s is at a + b * s
# (engine units, in the object's own frame). Read from the game's tags with the dumper's research mode, for the
# axes that have a flat face to read it from; an axis without one (None), and an object not listed, is placed as
# before. Where the tag's faces give it, an axis also has [.., middle, width]: the band between the corner pieces at
# the smallest scale (1), which is all of the object that stretches along that axis.
TELESCOPING_FILE = Path(__file__).with_name("telescoping.json")


def read_telescoping(path=TELESCOPING_FILE):
    """The telescoping objects' sides, by the id a map names an object by; none when the file cannot be read."""
    return read_json(path) or {}


def telescoped(sides, scale, low):
    """How far a telescoping object's box is from where its model's would be, scaled about the pivot, along each of
    the object's own axes (engine units): `sides` are the object's of the table, `low` the low corner of the box
    around what its model shows. Nothing along an axis the table has no side for."""
    return tuple(0.0 if side is None else side[0] + side[1] * s - s * at for side, s, at in zip(sides, scale, low))


# What each variant of a Forge object's model shows: {model: {variant: the permutation shown of every region that has it, or
# [region, permutation] pairs}}, "0" the model's default variant, which the others that show the same are left out for. Read
# from the game's model tags (their variants and regions, and the render models' permutations; exe 6.10026.19225.0) for the
# models of the data folder's list and the machines, but for those that show all they have whatever the variant. EXACT, but
# for what a region shows that has no permutation of the name its variant gives: nothing (INFERRED: a rock of one biome has
# a region for every biome, each with that one's permutation alone).
VERSIONS_FILE = Path(__file__).with_name("versions.json")


def read_versions(path=VERSIONS_FILE):
    """What the variants of the models show (VERSIONS_FILE); none when the file cannot be read."""
    return read_json(path) or {}


# The custom property of a placed telescoping object that court.py builds piece by piece (pieces)
PIECES = "telescoping"


def _piece_axis(side, scale, low, high, location):
    """One axis of pieces: (from, to, where from goes, where to goes)."""
    shift = 0.0 if side is None else side[0] + side[1] * scale - scale * low
    out = scale * location + shift
    whole = (low - location, high - location, scale * low + shift - out, scale * high + shift - out)
    if side is None or len(side) < 4:
        return whole
    apart = (side[0] + side[1]) - low  # the object's frame from the model's, at the smallest scale (1)
    start, end = side[2] - side[3] / 2 - apart, side[2] + side[3] / 2 - apart
    lower, upper = start + apart + (scale - 1) * side[1], end + apart + (scale - 1) * (side[1] + high - low)
    # Scaled down until its corner pieces would pass each other, it is the scaled model
    return whole if upper <= lower else (start - location, end - location, lower - out, upper - out)


def pieces(sides, scale, low, high, location=(0.0, 0.0, 0.0)):
    """How the game builds a telescoping object of these scales out of its model's mesh, for a mesh at `location` in
    the model whose instance is placed and scaled as before (telescoped): for each axis (from, to, where from goes,
    where to goes), in the mesh's own coordinates and then the instance's, were it not scaled. What lies below
    `from` moves with it and what lies above `to` with that, both at the model's size (the corner pieces); what lies
    between stretches (the faces and edges). An axis without a band is the model scaled, as before. None when no
    axis has a band or a scale is not above zero: the object stays the scaled model."""
    if not any(side is not None and len(side) >= 4 for side in sides) or any(s <= 0 for s in scale):
        return None
    return tuple(_piece_axis(side, s, at, to, where) for side, s, at, to, where in zip(sides, scale, low, high, location))


# The custom properties of a placed object that say what casts its shadow in the game (shadowmeshes.py): its model, and
# what of it the mesh shows ("<region>_<permutation>"). CASTS is true on one mesh of those an object shows of the same
SHADOW_MODEL, SHADOW_PART, CASTS = "shadowModel", "shadowPart", "casts"

# How a map stores an object the game spawns as an object of its own (Ekur's ForgeObjectMode.Dynamic), which a script
# may move, remove or spawn again while the game runs; the others are the map's fixed geometry.
DYNAMIC = 1
# The fields of a map object in the map's file: its properties, in them the base properties (a list of one), whose
# labels are a list of ids, and the properties every Forge object has, whose first field is the mode.
OBJECT_PROPERTIES, BASE_PROPERTIES, LABELS, FORGE_PROPERTIES, OBJECT_MODE = 8, 0, 9, 24, 0
# The labels "Minigame Object 1" to "Minigame Object 5" of the game's Forge globals (their ids): what a Minigame mode's
# own script finds its objects by. A dynamic object under one is the mode's to spawn, move and remove, and where it
# is in a game is not in the map. Inferred, not read from a mode: on the one map looked at, the two such objects
# with a model (a pipe cap on each end wall) are in none of the game's pictures of a Grifball Minigame game, and
# nothing in their tags or in the map's own scripts hides them.
MODE_OBJECT_LABELS = frozenset({-1734121946, -1537427652, -1843278509, 139087246, 1065383626})
# The longest name Blender gives an object (bytes).
NAME_LENGTH = 63
# The Forge objects that are machines (a flag's or a ball's stand, a delivery plate, a door, a terminal): the data
# folder's list gives them no representation, since it reads only an object's crate, and the game draws them. Each
# with the name of its representation and its model, read from the game's tags with the dumper's research mode
# (the object's machine or control, its model tag, that one's render model).
MACHINES_FILE = Path(__file__).with_name("machines.json")


def read_machines(path=MACHINES_FILE):
    """The machines' representations, by the id a map names an object by; none when the file cannot be read."""
    return read_json(path) or {}


def with_machines(definitions, machines):
    """The data folder's objects, each machine that the list gives no representation with its own (read_machines);
    the list itself is left as it is."""
    found = dict(definitions or {})
    for key, machine in (machines or {}).items():
        if not (found.get(key) or {}).get("representations"):
            found[key] = {**(found.get(key) or {}), "representations": [{**machine, "variant": 0, "style": 0, "is_rtgo": False}]}
    return found


def _labels(base):
    labels = base.get(LABELS) if isinstance(base, dict) else None
    return {label.get(0) for label in labels if isinstance(label, dict)} if isinstance(labels, list) else set()


def _first(values):
    return values[0] if isinstance(values, list) and values and isinstance(values[0], dict) else {}


def mode_scripted(items, plain):
    """Which of a map's objects (their place in the map's list) a mode's own script owns: the dynamic ones under one
    of its object labels (MODE_OBJECT_LABELS). `items` are the map file's #3 elements, `plain` what makes plain data
    of one (environment.plain)."""
    found = set()
    for index, item in enumerate(items or []):
        fields = plain(item)
        properties = fields.get(OBJECT_PROPERTIES) if isinstance(fields, dict) else None
        if not isinstance(properties, dict):
            continue
        dynamic = _first(properties.get(FORGE_PROPERTIES)).get(OBJECT_MODE) == DYNAMIC
        if dynamic and _labels(_first(properties.get(BASE_PROPERTIES))) & MODE_OBJECT_LABELS:
            found.add(index)
    return found


def node_name(name, item):
    """What a placed object is called in the file: its representation's name, and for a dynamic object (one a script
    may move, remove or spawn again) its place in the map's list after it (" @2009"), so that a viewer can tell such
    objects apart; an object without a place is called by the name alone."""
    index = getattr(item, "index", None)
    if getattr(item, "mode", None) != DYNAMIC or index is None:
        return str(name)
    tail = f" @{index}"
    return str(name)[:NAME_LENGTH - len(tail)] + tail


class Court:
    """Puts a map's objects into Blender. `blender` is what court.py gives it of Blender and Ekur:
    import_model(path) (a model's mesh objects), new_object(name, mesh), the masters and court collections, the
    blockers (material names) and incorrect (object ids) lists of Ekur's constants, quaternion(rows), and
    moved(position, location, scale, quaternion, shift): a position plus a mesh's own offset, scaled, and a shift
    along the object's axes, both turned, and
    box(mesh): its lowest and its highest corner in its model, at the mesh's own offset; and optionally measures:
    the models an earlier export measured (read_measures), which are then not read again just to be measured. `materials` (a Materials) paints what is placed; without it the court is
    bare geometry. `unseen` are the models of objects the game never draws (Forge's blockers): they are not placed.
    `marks` are sets of models that say where the court is, the first that the map has any of counting (the ball of a
    ball game, then the spawn points): pictures are sharpest around the middle of them (centre). `telescoping` are
    the sides of the objects the game builds to size (read_telescoping; the file's own when not given). `scripted` are
    the objects (their place in the map's list) a mode's own script owns (mode_scripted): they are not placed."""

    def __init__(self, data, definitions, blender, materials=None, unseen=(), marks=(), telescoping=None, scripted=(), versions=None):
        self.data = data
        self.marks = [set(models) for models in marks]
        self.centre = (0.0, 0.0)
        self.definitions = definitions
        self.blender = blender
        self.materials = materials
        self.unseen = set(unseen)
        self.scripted = set(scripted)
        self.telescoping = read_telescoping() if telescoping is None else telescoping
        self.versions = read_versions() if versions is None else versions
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

    def size(self, model, variant, own=0):
        """How big what a model shows for a variant is (the extent along x, y and z; `own`: parts); None when the data
        folder lacks the model or it has no mesh."""
        box = self.box(model, variant, own)
        return None if box is None else tuple(high - low for low, high in zip(*box))

    def measures(self, model):
        """The measures of a model's meshes (measure), taken once: from an earlier export's when it has them, else
        by reading the model. None when the data folder lacks its file."""
        if model not in self.measured:
            meshes = self.sources(model)
            self.measured[model] = None if meshes is None else [
                measure(self.blender.box(mesh), mesh.get("permutation_name"), mesh.get("region_name")) for mesh in meshes if mesh.data is not None]
        return self.measured[model]

    def box(self, model, variant, own=0):
        """The box around what a model shows for a variant (`own`: parts): all of its meshes, each where it is in the model (two
        halves side by side are as wide as both, not as one)."""
        return union((tuple(m["box"][0]), tuple(m["box"][1])) for m in parts(self.measures(model) or [], variant, own, self.versions.get(str(model))))

    def reaches(self, item, radius):
        """Whether an object whose origin is beyond the radius still stands within it: a floor, a wall, a hill or a
        backdrop is placed by one point of it and may reach far from there, so how far out that point is does not
        count. Measured on the ground by the box around what it shows, turned and scaled as the object is."""
        rep = self.shown(item)
        if rep is None or str(rep["model"]) in self.unseen or getattr(item, "index", None) in self.scripted:
            return False
        box = self.box(str(rep["model"]), item.variant, model_variant(rep))
        if box is None:
            return False
        quat = self.blender.quaternion(basis(item.rotation_forward, item.rotation_up))
        shift = self.shift(item, rep)
        return ground_distance(self.blender.moved(item.position, corner, item.scale, quat, shift) for corner in corners(box)) <= radius

    def shift(self, item, rep):
        """How far a map object stands from where its model, scaled about its pivot, would put it, along the
        object's own axes: nothing, but for one the map stores as a telescoping asset, which the game builds to size
        about a point of its own (telescoped)."""
        sides = self.telescoping.get(str(item.global_id)) if getattr(item, "mode", None) == TELESCOPING else None
        box = self.box(str(rep["model"]), item.variant, model_variant(rep)) if sides else None
        return telescoped(sides, item.scale, box[0]) if box else (0.0, 0.0, 0.0)

    def pieces(self, item, rep, mesh):
        """How a telescoping map object's mesh is built piece by piece (pieces), or None for any other object."""
        sides = self.telescoping.get(str(item.global_id)) if getattr(item, "mode", None) == TELESCOPING else None
        box = self.box(str(rep["model"]), item.variant, model_variant(rep)) if sides else None
        return pieces(sides, item.scale, box[0], box[1], mesh.location) if box else None

    def mark(self, instance, item, rep, mesh):
        """Says on a placed telescoping object how court.py is to build its mesh (PIECES), after the bakes."""
        built = self.pieces(item, rep, mesh)
        if built:
            instance[PIECES] = [value for axis in built for value in axis]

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
                same = self.same_size(models, self.size(str(geometry["model"]), item.variant, model_variant(geometry)), item.variant)
                rep = rep if same is None else models[same]
            self.chosen[key] = rep
        return self.chosen[key]

    def same_size(self, models, target, variant):
        """Which of the models is as big as the target: the first within a twentieth of it along every axis (the
        rest are then not even read: a rock's model takes seconds), else the closest; None without a target."""
        sizes = []
        for model in models if target is not None else []:
            sizes.append(self.size(str(model["model"]), variant, model_variant(model)))
            if sizes[-1] is not None and all(abs(a - b) <= b / 20 for a, b in zip(sizes[-1], target)):
                break
        return closest(sizes, target)

    def takes(self, item, radius):
        """Whether a map object is the court's: one with usable numbers, placed within the radius or reaching within
        it from beyond. The tally counts the usable ones left out, and how far out the furthest usable one is placed."""
        if not usable(item):
            self.tally.unreadable += 1
            return False
        self.tally.extent = max(self.tally.extent, math.hypot(item.position[0], item.position[1]))
        if near(item.position, radius):
            return True
        if not self.reaches(item, radius):
            self.tally.beyond += 1
            return False
        self.tally.reaching += 1
        return True

    def middle(self, objects):
        """Where the court is on the map: the middle of the first kind of mark the map has (an object any of whose
        models is one of the kind's), else the map's origin, where a court is built."""
        for models in self.marks:
            found = [item.position for item in objects if usable(item) and models & {
                str(rep["model"]) for rep in (self.definitions.get(str(item.global_id)) or {}).get("representations") or []}]
            if found:
                return centre(found)
        return (0.0, 0.0)

    def blockers(self, mesh):
        """The material slots of a mesh that are Ekur's blocker materials: what the game does not draw."""
        return [index for index, slot in enumerate(mesh.material_slots) if slot.material and blocker_name(slot.material.name, self.blender.blockers)]

    def blocker(self, mesh):
        """A mesh of blocker materials only; one with other materials too is placed, its blocker part unseen."""
        return len(self.blockers(mesh)) == sum(1 for slot in mesh.material_slots if slot.material) > 0

    def place(self, item, rep, meshes):
        """One object of the map: an instance of each of its meshes, where the map puts it. How many were placed."""
        quat = self.blender.quaternion(basis(item.rotation_forward, item.rotation_up))
        shift = self.shift(item, rep)
        count, shown = 0, set()
        for mesh in parts(meshes, item.variant, model_variant(rep), self.versions.get(str(rep["model"]))):
            if mesh.data is None or self.blocker(mesh):
                continue
            paints = self.materials.paints_of(mesh, rep, item) if self.materials else []
            if paints is None:
                continue
            unseen = self.blockers(mesh)
            paints = [None if slot in unseen else paint for slot, paint in enumerate(paints)]
            if unseen and paints and not any(paints):
                continue
            instance = self.blender.new_object(node_name(rep["name"], item), mesh.data)  # the mesh is shared: one copy a model in the file
            instance.location = self.blender.moved(item.position, mesh.location, item.scale, quat, shift)
            instance.rotation_mode = "QUATERNION"
            instance.rotation_quaternion = quat
            instance.scale = item.scale
            # How far from the court it stands, for the size of its pictures (Materials.bake)
            instance["distance"] = ENGINE_UNIT_METERS * ground_distance(
                (self.blender.moved(item.position, corner, item.scale, quat, shift) for corner in corners(self.blender.box(mesh))), self.centre)
            self.mark(instance, item, rep, mesh)
            part = f"{mesh.get('region_name')}_{mesh.get('permutation_name')}"
            instance[SHADOW_MODEL], instance[SHADOW_PART], instance[CASTS] = str(rep["model"]), part, part not in shown
            shown.add(part)
            if paints:
                self.materials.dress(instance, mesh, paints, item.scale)
            self.blender.court.objects.link(instance)
            count += 1
        return count

    def left_out(self, item, rep):
        """Whether an object with something to show is still not the court's: one the game never draws, or one a
        mode's own script owns. The tally counts each."""
        if str(rep["model"]) in self.unseen:
            self.tally.unseen += 1
            return True
        if getattr(item, "index", None) in self.scripted:
            self.tally.scripted += 1
            return True
        return False

    def add(self, objects, radius, most=0):
        """Every object of the map within the radius, by its origin or by what it shows reaching within it; the tally
        says what became of them. With `most` (a court's limit; 0 for none) it stops at the first object more than
        that, crowded, before that object's model is read."""
        objects = list(objects)
        self.tally.whole = math.isinf(radius)
        self.centre = self.middle(objects)
        for item in objects:
            if not self.takes(item, radius):
                continue
            self.tally.objects += 1
            if most and self.tally.objects > most:
                self.tally.crowded = True
                break
            rep = self.shown(item)
            if rep is None:
                continue
            if self.left_out(item, rep):
                continue
            model = str(rep["model"])
            meshes = self.sources(model)
            if meshes is None:
                self.tally.skipped += 1
                self.tally.missing.add(model)
                continue
            self.tally.models.add(model)
            # Measured as it is read, so the measures kept for the next export (save_measures) hold every model placed
            self.measures(model)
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

# An object's own material, where its model has none or the game's stand-in for one: {(object, variant): material}.
# The game takes it from the material palette the object's variant names, which the dump does not carry; these are
# the palettes that name a material of a shader read here (the two water planes, a terrain piece, and each rock in the
# variant a map stores by default), read from the game's tags with the dumper's research mode.
DEFAULT_VARIANT = 1120495519
OWN = {(thing, DEFAULT_VARIANT): material for material, things in {
    "-77141691": (-1990751545, -414884733),
    "-1414631166": (-32087135,),
    "-2067344824": (-2038184581, -1418584172, -52133979, -26569928, 587667485, 1020008154, 1237302024),
    "-2013216621": (-2066994573, -370548665, -263669555, 696150591, 1708640340, 1956545209, 2047488532),
    "-1990361653": (-1600190957, -623124596, -608923979, -237488185, 836453594, 906312408, 2068056861),
    "-1962333320": (-1814670706, -1199633408, -531530003, 157773966, 389561087, 892834596, 1981931021),
    "-1727299487": (-1621053953, -1574092891, -1381857670, -294928196, 700857788, 977304953, 2043245326),
    "-1583846407": (-1418057158, -1267055777, -17537832, 1191635031, 1256258313, 1535950428, 1902037207),
    "-1474536479": (-2127492930, -1786323650, -1310595169, -1030104102, 55315362, 1212364087, 1902587622),
    "-1190707879": (-1551314345, -1276771669, -1195911236, -671124120, -658254618, -631162232, 990822374),
    "-913395505": (-1788087682, -1439422134, -737904837, -483618691, -411298947, 970316359, 2031507976),
    "-680706294": (-856427697, -660642893, 463893312, 635231024, 849552049, 1137972971, 1756216113),
    "-643979244": (-1094046084, -755969645, -598928316, -189279896, 992140588, 1941401960, 1952375295),
    "-412233000": (-2120187886, -1575790870, -1243139546, -579761870, -85473346, 267709012, 1209018908),
    "-332941676": (-1376531898, -1019954754, -400292641, 330109517, 524142540, 1047722046, 1143017283),
    "-121293823": (-1886308403, -499246483, -403512679, -74922723, 32433901, 1319039586, 2145126493),
    "79742284": (-360395851, 18911395, 240189424, 877335626, 1098097045, 1354863291, 1788115918),
    "158750494": (-2137189496, -1983915860, -1661170890, -588415057, 80415170, 1048269080, 1539963162),
    "165574963": (-1514901111, -962364181, -956199155, 697241012, 1048266527, 1911987990, 2114351914),
    "467808767": (-802845598, -768127056, -728506015, 765147319, 1529349723, 1627118028, 2036077727),
    "686699752": (-1554213874, 1148559722, 1470161378, 1582217019, 1687711537, 1979171534, 2001436665),
    "810317834": (-2048057069, -453665744, -416461967, -280090707, -223934709, 947954639, 1208611533),
    "846721422": (-1931847197, -1607963715, -1599682496, -1484112608, -973614490, -679471545, 738376018),
    "1102166346": (-1717689578, -935312532, -841557003, 104888214, 523634536, 1504213608, 1535507286),
    "1115441975": (-608096869, 625689052, 704374045, 1398909075, 1554113302, 1594176107, 2014297245),
    "1213713378": (-1536841963, -813309069, -644420137, 304568000, 925775553, 1141287402, 1933259541),
    "1538325400": (-1927885221, -1769603043, -1197297166, 81540265, 1255341472, 1375061790, 2128612671),
    "1700730661": (-2128216670, -1470488868, -847195141, -464008717, 57604546, 825511813, 1017712650),
    "1795772536": (-2049266511, -1699174246, -1653975283, -1241957150, -878477843, -330440355, 230300676),
    "1888613052": (-1767551077, -1709550829, -1658217552, -142862479, 783352080, 793368941, 1188803818),
    "1930007227": (-1136624030, -457598994, -12189487, 506229040, 729513625, 1047520077, 1224198617),
}.items() for thing in things}
