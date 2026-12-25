"""What is made of the game's own pictures (scaled, or read for their mean), kept between runs: the game's files never
change, and every map and Spartan reads many of the same ones."""
import hashlib
import json
import os
from pathlib import Path

# Raise it when what is made of a picture changes
VERSION = 1


def folder():
    """Where they are kept: with the baked textures, whose cache the service keeps and clears; None without one."""
    cache = os.environ.get("ISR_BAKE_CACHE")
    return Path(cache, "pictures") if cache else None


def of(path, how, make, where=None):
    """The bytes `make` gives of the game's file at `path`, or those kept of an earlier run for the same file and the same
    `how` (whatever they depend on, as JSON). None is not kept."""
    where = where or folder()
    try:
        stat = Path(path).stat()
    except OSError:
        return make()
    if where is None:
        return make()
    key = json.dumps([VERSION, str(path), stat.st_size, stat.st_mtime_ns, how], sort_keys=True)
    file = where / hashlib.sha256(key.encode()).hexdigest()[:40]
    try:
        made = file.read_bytes()
        os.utime(file)
        return made
    except OSError:
        pass
    made = make()
    if made is not None:
        _keep(file, made)
    return made


def _keep(file, made):
    part = file.with_name(f"{file.name}.{os.getpid()}.part")
    try:
        file.parent.mkdir(parents=True, exist_ok=True)
        part.write_bytes(made)
        os.replace(part, file)
    except OSError as e:
        # Made again the next time
        print("ISR_NOT_KEPT", e, flush=True)
