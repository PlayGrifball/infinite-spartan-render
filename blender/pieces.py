"""The baked pictures of a map's pieces, and the coordinates they are baked through, kept between exports. Forge's maps
are built of the same pieces: one baked in the same materials at the same size on an earlier map is not baked again.
They lie in the courts' own cache folder, which is emptied when the court scripts, Ekur or the game's data change."""
import hashlib
import json
import os
from pathlib import Path

FOLDER = "pieces"


def mesh_key(numpy, data, layers):
    """What a mesh's bakes depend on of it: its shape, its faces' materials and the coordinates (`layers`, by name) its
    materials are read through."""
    digest = hashlib.sha256()

    def take(collection, attribute, size, kind):
        values = numpy.empty(len(collection) * size, dtype=kind)
        collection.foreach_get(attribute, values)
        digest.update(f"{attribute} {len(values)} ".encode())
        digest.update(values.tobytes())

    take(data.vertices, "co", 3, numpy.float32)
    take(data.loops, "vertex_index", 1, numpy.int32)
    take(data.polygons, "loop_start", 1, numpy.int32)
    take(data.polygons, "material_index", 1, numpy.int32)
    for name in sorted(layers):
        if name in data.uv_layers:
            digest.update(name.encode())
            take(data.uv_layers[name].data, "uv", 2, numpy.float32)
    return digest.hexdigest()


def key_of(*parts):
    """One name for these parts (told by their repr); None when one of them has none of its own: its address would be told."""
    told = repr(parts)
    return None if " at 0x" in told else hashlib.sha256(told.encode()).hexdigest()[:40]


class Pieces:
    """The kept pieces of a cache folder (None: nothing is kept)."""

    def __init__(self, cache):
        self.folder = Path(cache, FOLDER) if cache else None
        self.reused = self.made = 0

    def _file(self, key, end):
        return None if self.folder is None or key is None else self.folder / f"{key}{end}"

    def coordinates(self, key):
        """The bytes of a mesh's bake coordinates, or None."""
        file = self._file(key, ".uv")
        if file is None or not file.is_file():
            return None
        os.utime(file)
        return file.read_bytes()

    def keep_coordinates(self, key, made):
        file = self._file(key, ".uv")
        if file is not None:
            self._write(file, lambda part: part.write_bytes(made))

    def pictures(self, key):
        """The pictures kept under a key, {what: (file, colour space)}; None when they are not all there."""
        file = self._file(key, ".json")
        try:
            told = {} if file is None else json.loads(file.read_text())
        except (OSError, ValueError):
            told = {}
        found = {what: (self.folder / name, space) for what, (name, space) in told.items()}
        if not found or not all(path.is_file() for path, _ in found.values()):
            self.made += 1
            return None
        for path in (file, *(path for path, _ in found.values())):
            # The sweep of old files goes by the day each was last used
            os.utime(path)
        self.reused += 1
        return found

    def keep_pictures(self, key, pictures):
        """Keeps pictures, {what: (write, colour space)}: `write` puts one in the file it is given. The list of them goes last,
        so one half written is not found. Gives where each lies; None when they could not be kept."""
        file = self._file(key, ".json")
        if file is None:
            return None
        names = {what: (f"{key}-{number}.png", space) for number, (what, (_, space)) in enumerate(pictures.items())}
        kept = all(self._write(self.folder / names[what][0], write) for what, (write, _) in pictures.items())
        if not kept or not self._write(file, lambda part: part.write_text(json.dumps(names))):
            return None
        return {what: self.folder / name for what, (name, _) in names.items()}

    def _write(self, file, write):
        part = file.with_name(f"{file.name}.{os.getpid()}.part")
        try:
            self.folder.mkdir(parents=True, exist_ok=True)
            write(part)
            os.replace(part, file)
            return True
        except (OSError, RuntimeError) as e:
            print("ISR_PIECE_NOT_KEPT", e, flush=True)
            return False
