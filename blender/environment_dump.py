"""Writes a level's environment (what court.py puts in the GLB's scene extras) into the data folder, from the raw bytes
the dumper's research mode writes for the level's light-probe cube map (see the README, "Sky, fog and sun"):

    python environment_dump.py <cube bitmap tag .bin> <level tag id> <data folder> [--picture]

writes <data folder>/environment/<level id>.json, and <level id>.png with --picture (the cube's sides do not join: see the README). Needs numpy only."""
import json
import sys
from pathlib import Path

import numpy

import bc6h
import hdrsky

SIZE = 512  # the probe's faces; mip 0 of each, the six faces one after the other


def read_cube(raw, size=SIZE):
    """The six faces (6, size, size, 3) of a cube bitmap tag: its data is the last 8 * size * size bytes (six faces of
    size * size one byte pixels and their mips, a third more)."""
    start = len(raw) - 8 * size * size
    face_bytes = size * size
    faces = [bc6h.decode(raw[start + k * face_bytes:start + (k + 1) * face_bytes], size, size)[0] for k in range(6)]
    return numpy.stack(faces)


def main(argv):
    raw = Path(argv[1]).read_bytes()  # NOSONAR
    level = argv[2]
    out = Path(argv[3], "environment")
    out.mkdir(parents=True, exist_ok=True)  # NOSONAR
    png, environment = hdrsky.describe(numpy.nan_to_num(read_cube(raw), nan=0.0, posinf=1e4), picture="--picture" in argv)
    if png:
        (out / f"{level}.png").write_bytes(png)  # NOSONAR
    (out / f"{level}.json").write_text(json.dumps(environment, indent=1))  # NOSONAR
    print(json.dumps(environment))


if __name__ == "__main__":
    main(sys.argv)
