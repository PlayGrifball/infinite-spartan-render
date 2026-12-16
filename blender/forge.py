"""What a court export decides without Blender: which Forge objects are near the court, which model stands for each,
how each is turned, and the space the GLB is in. court.py does the Blender part."""
import json
import math
from pathlib import Path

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
    show (Forge's own markers, such as spawns, and blockers)."""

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
    """What the glTF exporter is asked for: the selected objects as one GLB of geometry only. No materials, so no
    texture coordinates or vertex colours either (a materials step turns them on). Draco makes the file several times
    smaller, but a three.js GLTFLoader reads it only with a DRACOLoader set."""
    return {
        "filepath": path, "export_format": "GLB", "use_selection": True, "export_apply": False, "export_animations": False,
        "export_materials": "NONE", "export_texcoords": False, "export_vertex_color": "NONE", "export_skins": False,
        "export_morph": False, "export_draco_mesh_compression_enable": bool(draco),
    }


class Court:
    """Puts a map's objects into Blender. `blender` is what court.py gives it of Blender and Ekur:
    import_model(path) (a model's mesh objects), new_object(name, mesh), the masters and court collections, the
    blockers (material names) and incorrect (object ids) lists of Ekur's constants, quaternion(rows), and
    moved(position, location, scale, quaternion): a position plus a mesh's own offset, scaled and turned."""

    def __init__(self, data, definitions, blender):
        self.data = data
        self.definitions = definitions
        self.blender = blender
        self.imported = {}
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
            # A materials step goes here: Ekur's import_materials on each mesh, with the representation's style as the
            # coating, before the meshes are shared. Until then the GLB is geometry only (export_options).
            self.imported[model] = meshes
        return self.imported[model]

    def blocker(self, mesh):
        return any(slot.material and slot.material.name in self.blender.blockers for slot in mesh.material_slots)

    def place(self, item, rep, meshes):
        """One object of the map: an instance of each of its meshes, where the map puts it. How many were placed."""
        quat = self.blender.quaternion(basis(item.rotation_forward, item.rotation_up))
        count = 0
        for mesh in parts(meshes, item.variant):
            if mesh.data is None or self.blocker(mesh):
                continue
            instance = self.blender.new_object(str(rep["name"]), mesh.data)  # the mesh is shared: one copy a model in the file
            instance.location = self.blender.moved(item.position, mesh.location, item.scale, quat)
            instance.rotation_mode = "QUATERNION"
            instance.rotation_quaternion = quat
            instance.scale = item.scale
            self.blender.court.objects.link(instance)
            count += 1
        return count

    def add(self, objects, radius):
        """Every object of the map within the radius; the tally says what became of them."""
        for item in objects:
            if not near(item.position, radius):
                continue
            self.tally.objects += 1
            rep = representation(self.definitions.get(str(item.global_id)), item.variant, item.global_id in self.blender.incorrect)
            if rep is None:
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
