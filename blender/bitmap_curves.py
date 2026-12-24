"""How the game reads the pictures of its layered materials: the list blender/bitmap_curves.json, and what makes it.

A bitmap's tag says whether its values are numbers (a linear curve) or sRGB-encoded, which the game's sampler turns linear
before it blends them. The dump keeps a picture as it is stored and does not say which it is, so the list gives the curve of
every picture that a layered material of the dump (its masks, wear and normal pictures) or a swatch (its pattern and its
bumps) names, each read from the bitmap's own tag:

    python bitmap_curves.py <data folder> <folder with the bitmaps' tags> bitmap_curves.json

The tags are the files as the game's modules hold them, header included, named bitm_<id>.bin (the dump tool's research
mode writes a shader's; any module reader the rest). A picture without a tag stops it, but for those no module holds
(ABSENT): the list is whole or it is not made.

A picture that the list lacks (a newer dump's) is read as it is stored, as every one was before there was a list, and is
named in the export's log (ISR_COURT_CURVE_UNKNOWN): make the list again then."""
import json
import re
import sys
from pathlib import Path

LIST = Path(__file__).with_name("bitmap_curves.json")
SRGB = "srgb"
# What a material without a picture names
NONE = (-1, 0)
# A swatch's picture (Palm Tree Fronds A) that no module of the game holds
ABSENT = (319980711,)


def _swatches(value):
    """Every pattern's and bumps' id in a style or in Forge's swatches, wherever they lie."""
    if isinstance(value, dict):
        for key, inner in value.items():
            if key in ("gradient_bitmap", "normal_bitmap") and isinstance(inner, int):
                yield inner
            else:
                yield from _swatches(inner)
    elif isinstance(value, list):
        for inner in value:
            yield from _swatches(inner)


def named(data):
    """The ids of the pictures that the layered materials and the swatches of a data folder name."""
    found = set()
    # NOSONAR below, and in main: a developer's own folders, given by hand to make the list; no request reaches this
    for path in Path(data, "materials").glob("*.json"):
        material = json.loads(path.read_text())
        if material.get("shader_type") == "Layered":
            found.update((material.get("textures") or {}).values())
    for path in [Path(data, "forge_materials.json"), *Path(data, "styles").glob("*.json")]:
        if path.is_file():
            found.update(_swatches(json.loads(path.read_text())))  # NOSONAR
    return found - set(NONE)


def curves(ids, tag):
    """The list for these pictures: {curve: ids}. `tag(id)` gives a bitmap's tag, None without one. ValueError when one has none."""
    import bitmap
    found, lacking = {}, []
    for picture in sorted(set(ids) - set(ABSENT)):
        data = tag(picture)
        if data is None:
            lacking.append(picture)
        else:
            found.setdefault(str(bitmap.curve(data)), []).append(picture)
    if lacking:
        raise ValueError(f"no tag for {len(lacking)} pictures: {lacking[:10]}")
    return found


def read(path=LIST):
    """{id: curve} of the list; empty when the file cannot be read."""
    try:
        listed = json.loads(Path(path).read_text())
    except (OSError, ValueError):
        return {}
    return {picture: curve for curve, ids in listed.items() for picture in ids}


class Curves:
    """The list, asked by the names Ekur gives its pictures (their bitmaps' ids, which Blender may have numbered)."""

    def __init__(self, listed=None):
        self.listed = read() if listed is None else listed
        self.unknown = set()

    def srgb(self, name):
        """Whether the game's sampler turns a picture linear. One the list lacks is not, and is kept in `unknown`."""
        found = re.match(r"-?\d+", str(name))
        if found is None or int(found.group()) in (*NONE, *ABSENT):
            return False
        picture = int(found.group())
        if picture not in self.listed:
            self.unknown.add(picture)
        return self.listed.get(picture) == SRGB


def main(data, tags, out):
    def tag(picture):
        path = Path(tags, f"bitm_{picture}.bin")
        return path.read_bytes() if path.is_file() else None

    Path(out).write_text(json.dumps(curves(named(data), tag), separators=(",", ":")) + "\n")  # NOSONAR


if __name__ == "__main__":
    main(*sys.argv[1:4])
