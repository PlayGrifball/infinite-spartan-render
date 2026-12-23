"""A map's water as its shader (-1926097993) draws it, carried for a viewer to draw it per pixel as the game does: the
environment's "water" (court.py puts it in the file's scene extras with the rest of the environment). Without it the
water is one flat colour with its first layer of waves (forge.water_look).

The shader's pixel pass, read from its bytecode (see the README's "Water"): it reads what lies under the water at the
pixel (the scene's colour and depth), tints and hides it by the water's depth there (two fog colours, an opacity, a
cloudiness), adds caustics to it, and fades to one flat colour far from the camera; its waves are two normal pictures
that scroll and cross-fade, warped by a noise picture. forge.py decides which materials are water (forge.Water: the
shader's fields and pictures)."""
import base64
import tempfile

# The game's unit, in meters: the fields' distances and speeds are in it
UNIT_METERS = 3.048
# The largest side of each of its pictures in the file (the waves' are 2048 in the game, one repeat every 20 m)
SIZES = {"normal1": 1024, "normal2": 1024, "noise": 256, "caustics": 512}
# How each picture's values are stored (its bitmap tag's curve byte: 3 linear, 5 sRGB), read from the tags of the
# Forge water's own bitmaps (769178725, 155233963, 1727329865, -1246354524): the sampler turns an sRGB one linear
CURVES = {"normal1": "linear", "normal2": "linear", "noise": "srgb", "caustics": "linear"}


def describe(waters, image_bytes):
    """The environment's "water" from the water surfaces by their material's name ({name: forge.Water}): each one's
    fields ({name: [floats]}) and pictures as PNG data URIs (image_bytes(path, slot) -> PNG bytes or None). A surface
    with a picture that cannot be read is left out; None when none is left."""
    surfaces = []
    for name, water in waters.items():
        pictures = {slot: image_bytes(path, slot) for slot, path in water.textures}
        if None in pictures.values():
            print(f"ISR_WATER_PICTURE_MISSING {name}", flush=True)
            continue
        surfaces.append({"material": name, "values": {field: list(values) for field, values in water.values},
                         "pictures": {slot: "data:image/png;base64," + base64.b64encode(png).decode() for slot, png in pictures.items()}})
    if not surfaces:
        return None
    return {"unitMeters": UNIT_METERS, "curves": CURVES, "surfaces": surfaces,
            "source": "shdv -1926097993 (its pixel shader's forward pass); see the render README, \"Water\""}


def add(environment, waters, scaled):
    """Puts the waters in a court's environment as its "water" (describe), when there is one to draw: each picture no
    larger than its size (scaled(path, size, folder) -> PNG bytes or None, the folder one of its own, gone after). How
    many surfaces it carries, which is said for the log."""
    with tempfile.TemporaryDirectory(prefix="isr-water-") as folder:
        described = describe(waters, lambda path, slot: scaled(path, SIZES[slot], folder))
    if described:
        environment["water"] = described
    count = len(described["surfaces"]) if described else 0
    print(f"ISR_COURT_WATER {count}", flush=True)
    return count
