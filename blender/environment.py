"""A court's environment (sky, sun) as the GLB carries it: scene.extras.environment. Pure; court.py reads the map and
the data folder and calls this.

The environment of a level is made once from the game's files (environment_dump.py) and kept in the data folder as
environment/<level tag id>.json and .png; here it is read, completed with what the map itself chooses and written into
the GLB's JSON chunk, so any glTF viewer still loads the file."""
import json
import struct
from pathlib import Path

from hdrsky import data_uri

JSON_CHUNK = 0x4E4F534A
BINARY_CHUNK = 0x004E4942


def read_environment(data, level_id):
    """The environment kept for a level, with its picture as a data URI in sky.equirect.uri, or None when the data
    folder has none (or it cannot be read)."""
    folder = Path(data, "environment")
    try:
        environment = json.loads((folder / f"{level_id}.json").read_text())
        if not isinstance(environment, dict):
            return None
    except (OSError, ValueError):
        return None
    picture = folder / f"{level_id}.png"
    if picture.is_file() and isinstance(environment.get("sky"), dict) and isinstance(environment["sky"].get("equirect"), dict):
        environment["sky"]["equirect"]["uri"] = data_uri(picture.read_bytes())
    return environment


def with_map(environment, time_of_day=None):
    """The environment with what the map itself sets: the time of day in hours (a guess, see the README)."""
    if environment is None:
        return None
    result = dict(environment)
    if isinstance(time_of_day, (int, float)) and not isinstance(time_of_day, bool) and 0 <= time_of_day <= 24:
        result["timeOfDay"] = float(time_of_day)
    return result


def add_scene_extras(glb, extras):
    """The GLB (bytes) with the given dict merged into scenes[0].extras; the binary chunk is untouched."""
    magic, version, _ = struct.unpack_from("<4sII", glb, 0)
    if magic != b"glTF" or version != 2:
        raise ValueError("not a GLB 2")
    length, kind = struct.unpack_from("<II", glb, 12)
    if kind != JSON_CHUNK:
        raise ValueError("the first chunk is not JSON")
    document = json.loads(glb[20:20 + length])
    scene = document["scenes"][document.get("scene", 0)]
    scene.setdefault("extras", {}).update(extras)
    body = json.dumps(document, separators=(",", ":")).encode()
    body += b" " * (-len(body) % 4)
    rest = glb[20 + length:]
    total = 12 + 8 + len(body) + len(rest)
    return struct.pack("<4sII", b"glTF", 2, total) + struct.pack("<II", len(body), JSON_CHUNK) + body + rest
