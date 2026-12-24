"""The game's shadow meshes: what casts a Forge object's shadow in place of the mesh one sees.

EXACT (the game's render model tags): most models carry, beside each permutation's mesh, a much simpler one that is never
seen ("mesh is custom shadow caster", its level of detail marked as a shadow proxy): the cliff rock's is 840 triangles for
the 8,412 one sees, a tree's a few hundred. Ekur leaves them out of its model files, so a data build reads them from the
model tags the dump tool's probe writes:

    python shadowmeshes.py <probe tags folder> <data folder> [<model names>]

which writes <data folder>/shadows/<model>.json for every model that has any, called as the folder calls the model itself: its
tag's id, or the name the dump tool's list of model names (lines of "<id>:<name>") has for it:
{"<region>_<permutation>": [{"positions", "indices", "min", "max"}]}: base64 of little-endian uint16 (a position's 0..65535
runs from min to max, in the model's own units and axes; three indices a triangle).

court.py puts the ones a court needs into its environment ("shadowMeshes", see the README), and marks the seen meshes they
stand for. Needs numpy only."""
import base64
import json
import struct
import sys
from pathlib import Path

import numpy

import telescope
from dws import TagFile

FOLDER = "shadows"
# The fields of a render model tag (mode), by their offsets, and the sizes of what their blocks hold (Ekur's render_model.rs)
REGIONS, SECTIONS, BOUNDS, RESOURCES = 0x28, 0xC0, 0xE8, 0x144
REGION_SIZE, PERMUTATIONS, PERMUTATION_SIZE = 24, 4, 12
SECTION_SIZE, SECTION_FLAGS, LOD_SIZE = 0x3C, 0x14, 0x94
VERTEX_BUFFERS, INDEX_BUFFER, SHADOW_PROXY = 100, 138, 142
SHADOW_CASTER = 1 << 3
# In the mesh resource: its vertex buffers' and index buffers' blocks, and the sizes of their entries
API_VERTEX, API_INDEX, VERTEX_SIZE, INDEX_SIZE = 0, 20, 80, 72
POSITION, TRIANGLE_STRIP = 0, 5
# From Blender's axes to the GLB's (the exporter's y-up), as forge.to_viewer
Y_UP = numpy.array(((1.0, 0.0, 0.0), (0.0, 0.0, 1.0), (0.0, -1.0, 0.0)))


def _pointers(tag):
    """Which block each block field points at: {(the block the field is in, its offset there): block}."""
    return {(block, offset): target for _, _, target, block, offset in tag.structs if target >= 0}


def _triangles(indices, strip):
    """Three corners a triangle, of a triangle list or strip (every other triangle of a strip is wound the other way)."""
    indices = numpy.asarray(indices, dtype=numpy.int64)
    if not strip:
        return indices[:len(indices) // 3 * 3].reshape(-1, 3)
    found = numpy.stack([indices[:-2], indices[1:-1], indices[2:]], axis=1)
    found[1::2] = found[1::2][:, [1, 0, 2]]
    a, b, c = found.T
    return found[(a != b) & (b != c) & (a != c)]


def _mesh(data, chunk, buffers, lod, bounds):
    """A level of detail's positions (as stored: 16 bits an axis over the model's bounds) and triangles."""
    vertex, index = buffers
    held = [i for i in struct.unpack_from("<19h", data, lod + VERTEX_BUFFERS) if i >= 0]
    entry = next((vertex + i * VERTEX_SIZE for i in held if struct.unpack_from("<i", data, vertex + i * VERTEX_SIZE)[0] == POSITION), None)
    if entry is None:
        raise ValueError("a shadow mesh without positions")
    stride = data[entry + 8]
    count, start = struct.unpack_from("<2i", data, entry + 12)
    stored = numpy.frombuffer(chunk, numpy.uint8, count * stride, start).reshape(count, stride)[:, :6].copy().view("<u2")
    entry = index + struct.unpack_from("<h", data, lod + INDEX_BUFFER)[0] * INDEX_SIZE
    size, (count, start) = data[entry + 1], struct.unpack_from("<2i", data, entry + 4)
    corners = _triangles(numpy.frombuffer(chunk, {2: "<u2", 4: "<u4"}[size], count, start), data[entry] == TRIANGLE_STRIP)
    if corners.size and corners.max() >= len(stored):
        raise ValueError("a shadow mesh whose triangles name corners it has not")
    return packed(bounds[0] + stored / 65535.0 * (bounds[1] - bounds[0]), corners)


def packed(positions, triangles):
    """A mesh as the file has it, over its own box: corners that are the same are one, and none is kept that no triangle
    uses. None without a triangle."""
    positions, triangles = numpy.asarray(positions, dtype=numpy.float64), numpy.asarray(triangles, dtype=numpy.int64)
    if not len(triangles):
        return None
    used = positions[triangles.reshape(-1)]
    low, high = used.min(axis=0), used.max(axis=0)
    span = numpy.where(high > low, high - low, 1.0)
    unique, indices = numpy.unique(numpy.rint((used - low) / span * 65535).astype(numpy.int64), axis=0, return_inverse=True)
    if len(unique) > 65536:
        raise ValueError("a shadow mesh of more corners than 16 bits count")
    encode = lambda values: base64.b64encode(numpy.ascontiguousarray(values, "<u2").tobytes()).decode()
    return {"positions": encode(unique), "indices": encode(indices.reshape(-1)),
            "min": [round(float(v), 6) for v in low], "max": [round(float(v), 6) for v in high]}


def unpacked(mesh):
    """A packed mesh's positions and triangles."""
    low, high = numpy.array(mesh["min"]), numpy.array(mesh["max"])
    stored = numpy.frombuffer(base64.b64decode(mesh["positions"]), "<u2").reshape(-1, 3)
    return low + stored / 65535.0 * (high - low), numpy.frombuffer(base64.b64decode(mesh["indices"]), "<u2").reshape(-1, 3)


def read(data, chunks):
    """A model tag's shadow meshes by what they stand for: {"<region>_<permutation>": [mesh, ..]}; empty when it has none.
    `chunks` are its resource's, in their order. ValueError for a tag that is not such a model."""
    tag = TagFile(data)
    points = _pointers(tag)
    main = tag.structs[tag.main()[0]][2]
    regions, sections, bounds, resource = (points.get((main, field)) for field in (REGIONS, SECTIONS, BOUNDS, RESOURCES))
    if None in (regions, sections, bounds, resource):
        raise ValueError("not a render model with meshes")
    at = tag.block(bounds)[0]
    box = numpy.array(struct.unpack_from("<6f", data, at + 4)).reshape(3, 2).T
    # The resource's own struct hangs under the resource's block, wherever its field is
    api = next((target for (block, _), target in points.items()
                if block == resource and (target, API_VERTEX) in points and (target, API_INDEX) in points), None)
    if api is None:
        raise ValueError("the model's buffers are not in the tag")
    buffers = tag.block(points[api, API_VERTEX])[0], tag.block(points[api, API_INDEX])[0]
    chunk = b"".join(chunks)
    found = {}
    for part, held in _permutations(tag, points, regions):
        meshes = [_mesh(data, chunk, buffers, lod, box) for lod in _casters(tag, points, sections, held)]
        if any(meshes):
            found[part] = [mesh for mesh in meshes if mesh]
    return found


def _permutations(tag, points, regions):
    """Each permutation of a model's regions: ("<region>_<permutation>", the numbers of its sections)."""
    start, size = tag.block(regions)
    for at in range(0, size // REGION_SIZE * REGION_SIZE, REGION_SIZE):
        name, = struct.unpack_from("<i", tag.data, start + at)
        held = points.get((regions, at + PERMUTATIONS))
        rows, length = (0, 0) if held is None else tag.block(held)
        for row in range(rows, rows + length // PERMUTATION_SIZE * PERMUTATION_SIZE, PERMUTATION_SIZE):
            permutation, section, count = struct.unpack_from("<ihH", tag.data, row)
            yield f"{name}_{permutation}", range(section, section + count) if section >= 0 else range(0)


def _casters(tag, points, sections, held):
    """Where the levels of detail of the shadow meshes among these sections are in the tag."""
    first, _ = tag.block(sections)
    for number in held:
        lods = points.get((sections, number * SECTION_SIZE))
        flags, = struct.unpack_from("<H", tag.data, first + number * SECTION_SIZE + SECTION_FLAGS)
        if lods is None or not flags & SHADOW_CASTER:
            continue
        lod, _ = tag.block(lods)
        if struct.unpack_from("<H", tag.data, lod + SHADOW_PROXY)[0] == 1:
            yield lod


def load(data_folder, model):
    """A model's shadow meshes from the data folder; none for a model without them, or a folder built before they were read."""
    try:
        return json.loads(Path(data_folder, FOLDER, f"{model}.json").read_text())
    except (OSError, ValueError):
        return {}


class Casters:
    """The shadow meshes of a court's objects, each kind once: `add` one object, `entry` what the environment says."""

    def __init__(self):
        self.meshes, self.places, self._known = [], [], {}

    def add(self, key, meshes, world, axes=None):
        """One placed object: `key` names what it shows, `meshes` its shadow meshes, `world` its matrix (4 x 4 rows, in
        Blender's axes) and `axes` how the game builds it to size (telescope.remapped), its shadow mesh as the seen one."""
        kind = (key, None if axes is None else tuple(tuple(axis) for axis in axes))
        if kind not in self._known:
            made = meshes if axes is None else [
                packed(telescope.remapped(positions, axes), triangles) for positions, triangles in map(unpacked, meshes)]
            self._known[kind] = range(len(self.meshes), len(self.meshes) + len(made))
            self.meshes += made
            self.places += [[] for _ in made]
        matrix = Y_UP @ numpy.asarray(world, dtype=numpy.float64)[:3, :]
        for index in self._known[kind]:
            self.places[index].append(matrix)

    def entry(self):
        """[{.. mesh, "at": base64 of twelve little-endian float32 for each place it stands: a 3 x 4 matrix, row by row,
        from the mesh's own coordinates to the GLB's}]; None without any."""
        return [{**mesh, "at": base64.b64encode(numpy.asarray(places, "<f4").tobytes()).decode()}
                for mesh, places in zip(self.meshes, self.places)] or None

    def triangles(self):
        """How many triangles they cast with, all places together."""
        return sum(len(unpacked(mesh)[1]) * len(places) for mesh, places in zip(self.meshes, self.places))


def gather(objects, meshes_of, fields):
    """The shadow meshes of a court's placed objects, and the names of the seen meshes they stand for. `objects` are
    (Blender object, how the game builds it to size or None) pairs, `meshes_of` gives a model's (load), and `fields` are the
    custom properties that say an object's model, the part of it shown, and whether it is the one that casts for it."""
    model_field, part_field, casts_field = fields
    casters, seen, models = Casters(), set(), {}
    for obj, axes in objects:
        model, part = obj.get(model_field), obj.get(part_field)
        if model is None:
            continue
        if model not in models:
            models[model] = meshes_of(model)
        meshes = models[model].get(part)
        if not meshes:
            continue
        seen.add(obj.data.name)
        if obj.get(casts_field):
            casters.add((model, part), meshes, obj.matrix_world, axes)
    return casters, seen


def mark(document, names):
    """Marks in a GLB's JSON the meshes of these names, those a shadow mesh stands for ({"shadowMesh": true} in their
    extras: three.js's userData). How many were marked."""
    count = 0
    for mesh in document.get("meshes", []):
        if mesh.get("name") in names:
            mesh.setdefault("extras", {})["shadowMesh"] = True
            count += 1
    return count


def main(argv):
    tags, out = Path(argv[1]), Path(argv[2], FOLDER)
    listed = Path(argv[3]).read_text().splitlines() if len(argv) > 3 else []  # NOSONAR
    names = dict(line.strip().split(":", 1) for line in listed if ":" in line)
    # NOSONAR below, as in environment_dump.py: an operator's tool, run by the data build on folders it is given
    out.mkdir(parents=True, exist_ok=True)  # NOSONAR
    models = written = 0
    for path in sorted(tags.glob("mode_*.bin")):  # NOSONAR: the probe's own output folder
        if "_resource_" in path.name:
            continue
        models += 1
        chunks = sorted(tags.glob(f"{path.stem}_resource_*.bin"), key=lambda chunk: int(chunk.stem.rsplit("_", 1)[1]))
        try:
            found = read(path.read_bytes(), [chunk.read_bytes() for chunk in chunks])  # NOSONAR
        except ValueError as e:
            print(f"SHADOWS {path.stem} not read: {e}")
            continue
        if found:
            model = path.stem.removeprefix("mode_")
            (out / f"{names.get(model, model)}.json").write_text(json.dumps(found, sort_keys=True))  # NOSONAR
            written += 1
    print(f"SHADOWS {written} of {models} models have shadow meshes")


if __name__ == "__main__":
    main(sys.argv)
