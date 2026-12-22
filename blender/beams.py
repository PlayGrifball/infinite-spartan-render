"""The beams the Forge "Forerunner Beacon Flare Large" shoots into the sky, for the theater to draw: where each one
stands on a map (the court's extras) and how its beam looks (the level's environment). Pure.

The chain, read from the tags (TheHaloArchive/TagStructs layouts): Forge object -374294945 -> bloc 1063257294, whose
attachment is effect -465505411 at the flare model's marker (0, 0, 0.2 model units, its forward turned straight up);
the effect's first event draws tracer -1175966207 ("tracer"): exact, from that tag, the TRACER values below and its
bitmap -1520873208 (512 x 64, BC3, the streak in its alpha); its generator efge 977843245 draws camera-facing glows
with bitmap 1764148829 (64 x 64, r16 grey) at the marker.

INFERRED (no tag gives them; matched to the game's pictures, see Grif's tower beam): the beam's length (the tracer's
profiles live 1.5 s and accelerate at 25 units/s^2 from rest: 0.5 * 25 * 1.5^2 = 28 units at the tip), its colour
(every colour in the effect is white; the Forge object's default colours are named, not given), and that it rises
straight up from the marker."""
import base64
import math

import bitmap

BEACON = -374294945
# The flare model's marker, model units above its origin along the object's up
MARKER_UP = 0.2
TRACER = {
    "sides": 4, "profileSize": 0.08, "profileLifespan": 1.5, "acceleration": 25.0, "intensity": 50.0, "alpha": 1.0,
    "uvTiling": [0.05, 1.0], "uvScrolling": [-0.15, 0.0], "blend": "addSrcTimesSrcAlpha",
}
GLOW = {"size": 7.5, "intensity": 150.0}
# INFERRED: the tip's rise from rest over the profile's life (see the top)
LENGTH = 0.5 * TRACER["acceleration"] * TRACER["profileLifespan"] ** 2


def beacons(objects, to_viewer, usable):
    """Where each Large Beacon's beam starts: [{"position": [x, y, z]}] in the file's axes and meters (the marker,
    MARKER_UP along the object's own up)."""
    out = []
    for item in objects:
        if getattr(item, "global_id", None) != BEACON or not usable(item):
            continue
        up = [float(v) for v in item.rotation_up]
        norm = math.sqrt(sum(v * v for v in up)) or 1.0
        scale = float(item.scale[2]) if len(item.scale) > 2 else 1.0
        engine = [float(p) + u / norm * MARKER_UP * scale for p, u in zip(item.position, up)]
        out.append({"position": [round(v, 4) for v in to_viewer(engine)]})
    return out


def describe(tracer_tag, glow_tag, meters):
    """The environment's "beam" entry: the tracer's numbers (TRACER, in the file's meters where they are lengths),
    the inferred length, and its two pictures as PNG data URIs."""
    picture = bitmap.encode_png(bitmap.decode(tracer_tag))
    glow = bitmap.encode_png(bitmap.decode(glow_tag))
    return {
        **TRACER,
        "profileSize": TRACER["profileSize"] * meters,
        "length": LENGTH * meters,
        "uvTiling": [TRACER["uvTiling"][0] / meters, TRACER["uvTiling"][1]],
        "glow": {"size": GLOW["size"] * meters, "intensity": GLOW["intensity"]},
        "texture": "data:image/png;base64," + base64.b64encode(picture).decode(),
        "glowTexture": "data:image/png;base64," + base64.b64encode(glow).decode(),
        "source": "trac -1175966207 (bitm -1520873208), efge 977843245 (bitm 1764148829) of effe -465505411",
    }
