"""A map's team banners: the Forge object "Team Banner" (368654796; its bloc -1604369446), whose coloured panel and team
emblem are no part of its model. The model has a frame, a black see-through film and thin edge lights; the game plays an
effect over the film (effe 1079702081, its attachment at marker -367885247): two flat sprites that never move, the
team's colour over the panel and, over it, the team's emblem. Pure: court.py gives the map's banners (`placed`),
environment_dump.py the level environment's "teamBanner" (`describe`): how one is drawn, with its pictures.

EXACT (tags, the object's script hsc* 1694602278 and the particles' pixel shaders' bytecode): every number of FILM, PANEL and EMBLEM
but the ones named below; that a team's place in the emblem picture (a 2D array of nine) is set by the team; which team
a banner is of (the map's own property).
INFERRED: that a team's emblem is the picture's layer of the team's number, the ninth for none (the script reads a table
kept elsewhere; the game's pictures agree for teams 0 and 1: the eagle and the cobra); that the output modifier "plus" adds the camera
distance (0 to 1 over the system's range) to the intensity; the palette's rate; the two teams' colours (the game's own default friendly and
enemy "fx color", dcgd -1469615854; a player may have chosen others); that the brightness, which the map leaves unset, is
the script's own 0.5.
NOT CARRIED: the glitch the script plays when a banner changes team, and the emblem's small jitter (its picture's
coordinates are moved by up to 0.03 of a distortion picture)."""
import base64
import math

import bitmap

# The Forge object, and where its effect stands: its model's marker, this far up the object's up (units)
BANNER = 368654796
MARKER_UP = 0.504485
# The teams a map can give an object (0 to 7), and the emblem of none
NEUTRAL = 8

# The pictures: bitm id, and the side each is carried at. The emblems are nine layers of one array, laid in a grid
EMBLEMS, EMBLEM_CELL, EMBLEM_COLUMNS = 313587452, 256, 3
PICTURES = {"panel": (221719615, 256), "stripes": (922637927, 128), "palette": (1791769601, 56)}

# The effect's "global size scale", and the script's brightness where the map sets none
SIZE_SCALE, BRIGHTNESS = 1.03, 0.5
# The model's film (shdv 283201637): black, as solid as the panel picture's red
FILM = {"color": [0.0, 0.0, 0.0], "picture": "panel"}
# The sprites. `size`: half width and half height in units (the particle's scale x its x and y scales; the sprite's
# corners are -1 to 1). `intensity`: from its least to its most by the brightness, and `whitePoint` by the camera's
# distance (units, `cameraRange`), which the intensity also gains 0 to 1 by. The shader: the picture's red picks a
# colour along the palette's row; the colour's brightness goes through the black, mid and white points when the material
# says so (`levels`); its alpha is the stripes' red, at `stripes` repeats; the light is colour x tint x intensity, added
# to the scene by that alpha (blend 9). `paletteRate`: how many times a second the colour's row runs down the palette
# (INFERRED: the property's wave type 6 read as a sawtooth, four over the ten seconds of the effect's event).
PANEL = {"prt3": -1529191262, "size": [0.41 * 0.56, 0.41], "tint": "team", "picture": "panel", "stripes": [15.0, 25.0],
         "levels": {"black": 0.0, "mid": 0.65, "white": 1.0}, "intensity": [1.0, 9.0], "whitePoint": [0.3, 0.9], "cameraRange": [0.6, 2.0],
         "paletteRate": 0.4}
EMBLEM = {"prt3": 1196230522, "size": [0.5 * 0.4, 0.5 * 0.45], "tint": "white", "picture": "emblems", "stripes": [17.0, 13.0],
          "levels": None, "intensity": [2.0, 9.0], "whitePoint": [0.05, 1.0], "cameraRange": [0.3, 1.5],
          "paletteRate": 0.0}
# Linear RGB: the default friendly and enemy "fx color"
TEAM_COLORS = {"0": [0.066626, 0.47932, 0.991102], "1": [0.991102, 0.14996, 0.14996]}


def bitmaps():
    """The ids of the bitmaps `describe` needs."""
    return [EMBLEMS] + [tag_id for tag_id, _ in PICTURES.values()]


def _uri(picture):
    return "data:image/png;base64," + base64.b64encode(bitmap.encode_png(picture)).decode()


def _small(picture, side):
    return bitmap.shrink(picture, picture.shape[0] // side) if picture.shape[0] > side else picture


def describe(tags, meters):
    """The environment's "teamBanner" from `tags` {bitmap id: (tag bytes, [resource chunk bytes])}: the film, the two
    sprites and their pictures as PNG data URIs. The pictures are sRGB ones (their tags' curve): a viewer samples them as such."""
    emblems = bitmap.decode_layers(tags[EMBLEMS][0])
    pictures = {name: {"uri": _uri(_small(bitmap.decode(*tags[tag_id]), side))} for name, (tag_id, side) in PICTURES.items()}
    pictures["emblems"] = {"uri": _uri(bitmap.atlas(emblems, EMBLEM_CELL, EMBLEM_COLUMNS)), "columns": EMBLEM_COLUMNS,
                           "rows": -(-len(emblems) // EMBLEM_COLUMNS), "neutral": NEUTRAL}
    return {"unitMeters": meters, "sizeScale": SIZE_SCALE, "brightness": BRIGHTNESS, "film": FILM, "panel": PANEL, "emblem": EMBLEM,
            "teamColors": TEAM_COLORS, "pictures": pictures,
            "source": "effe 1079702081 (Forge object 368654796); see the render README, \"Team banners\""}


def teams_of(elements, plain):
    """{index: the team} for the map file's objects (its #3 elements) that are given one: #8/#0 is a list of one struct,
    and its field 8 the team's number."""
    found = {}
    for index, element in enumerate(elements):
        try:
            block = element.get_by_id(8).get_by_id(0)
        except AttributeError:
            continue
        fields = plain(block) if block is not None else None
        if isinstance(fields, list) and len(fields) == 1:
            fields = fields[0]
        team = fields.get(8) if isinstance(fields, dict) else None
        if isinstance(team, int) and not isinstance(team, bool) and 0 <= team < NEUTRAL:
            found[index] = team
    return found


def _direction(vector, to_viewer):
    origin = to_viewer((0.0, 0.0, 0.0))
    axis = [a - b for a, b in zip(to_viewer([float(v) for v in vector]), origin)]
    length = math.sqrt(sum(v * v for v in axis))
    return [round(v / length, 6) for v in axis] if length > 0 else None


def placed(objects, teams, to_viewer, usable):
    """The map's banners: [{"place" (its place in the map's list, as its nodes are named), "team" (None for none),
    "position" (its effect's marker, in the file's axes and meters), "up", "forward" (the way it faces)}]."""
    out = []
    for item in objects:
        if getattr(item, "global_id", None) != BANNER or not usable(item):
            continue
        up = [float(v) for v in item.rotation_up]
        length = math.sqrt(sum(v * v for v in up)) or 1.0
        marker = [float(p) + u / length * MARKER_UP for p, u in zip(item.position, up)]
        out.append({"place": item.index, "team": teams.get(item.index), "position": [round(v, 4) for v in to_viewer(marker)],
                    "up": _direction(up, to_viewer), "forward": _direction(item.rotation_forward, to_viewer)})
    return out
