"""A map's Forge Reflection Volumes, carried in a court's environment (`reflectionVolumes`) for a viewer to mirror.

The game mirrors, on what stands inside such a volume, a cubemap of the map made at the volume's place. The map's
file gives each one its place and, in its boundary (the shape every Forge zone has: a box's Width and Length, and how
far it reaches up, Top, and down, Bottom, from its place), its box: 16.16 fixed-point numbers in game units. Sigma
Stadium's is 125 by 125 wide and 1 up, 1 down: a slab over the whole court, its top 1.75 units over the floor.

Read: the numbers (the map's file). Inferred: which of them is the width, the length, the top and the bottom (their
order in the boundary, and Forge's own names for a zone's box), and that the width lies across the object's forward."""
import math

# Forge's "Reflection Volume"
REFLECTION_VOLUME = 43333489
# A boundary's numbers are 16.16 fixed point
FIXED = 65536.0
# The boundary's fields: its shape, then a box's width, length, top and bottom
SHAPE, WIDTH, LENGTH, TOP, BOTTOM = 0, 5, 6, 7, 8
BOX = 3


def boundaries(elements, plain):
    """{index: plain #8/#0/#0/#0/#0} for the map file's objects (its #3 elements) that have a boundary."""
    found = {}
    for index, element in enumerate(elements):
        try:
            block = element.get_by_id(8).get_by_id(0).get_by_id(0).get_by_id(0).get_by_id(0)
        except AttributeError:
            continue
        if block is not None:
            found[index] = plain(block)
    return found


def _number(fields, key):
    """A boundary's number in game units, or None: the file holds it as a struct of one fixed-point integer."""
    value = fields.get(key)
    value = value.get(0) if isinstance(value, dict) else value
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        return None
    return value / FIXED


def box(fields):
    """A boundary's box (width, length, top, bottom) in game units; None when it is no box or lacks one of them."""
    if not isinstance(fields, dict) or fields.get(SHAPE) != BOX:
        return None
    sizes = tuple(_number(fields, key) for key in (WIDTH, LENGTH, TOP, BOTTOM))
    return None if any(size is None or size < 0 for size in sizes) or sizes[0] <= 0 or sizes[1] <= 0 else sizes


def _unit(v):
    length = math.sqrt(sum(c * c for c in v))
    return tuple(c / length for c in v) if length > 1e-9 else None


def _axes(item):
    """The object's forward, left and up (the map's axes); the map's own when it stores none that can be used."""
    forward, up = _unit(getattr(item, "rotation_forward", None) or (1.0, 0.0, 0.0)), _unit(getattr(item, "rotation_up", None) or (0.0, 0.0, 1.0))
    if forward is None or up is None:
        return (1.0, 0.0, 0.0), (0.0, 1.0, 0.0), (0.0, 0.0, 1.0)
    left = _unit((up[1] * forward[2] - up[2] * forward[1], up[2] * forward[0] - up[0] * forward[2], up[0] * forward[1] - up[1] * forward[0]))
    return (forward, left, up) if left is not None else ((1.0, 0.0, 0.0), (0.0, 1.0, 0.0), (0.0, 0.0, 1.0))


def reflection_volumes(objects, shapes, to_viewer, usable):
    """The map's Reflection Volumes: [{"position", "min", "max"}] in the file's axes and meters: where each one's
    cubemap is made (the object's place) and the box round its boundary's corners (the box itself when the object
    stands square to the file's axes). `objects` are Ekur's (with .index, the object's place in the file); `shapes`
    {index: its boundary} (boundaries). One without a box is left out."""
    out = []
    for item in objects:
        if getattr(item, "global_id", None) != REFLECTION_VOLUME or not usable(item):
            continue
        sizes = box(shapes.get(getattr(item, "index", None)))
        if sizes is None:
            continue
        width, length, top, bottom = sizes
        place = [float(p) for p in item.position]
        forward, left, up = _axes(item)
        corners = [to_viewer([place[i] + along * forward[i] + across * left[i] + rise * up[i] for i in range(3)])
                   for along in (-length / 2, length / 2) for across in (-width / 2, width / 2) for rise in (-bottom, top)]
        out.append({"position": [round(v, 4) for v in to_viewer(place)],
                    "min": [round(min(c[i] for c in corners), 4) for i in range(3)],
                    "max": [round(max(c[i] for c in corners), 4) for i in range(3)]})
    return out
