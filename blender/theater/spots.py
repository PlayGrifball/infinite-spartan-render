"""spots.py: cameras round the court and named places on it, and the map's own scoreboard told which piece is which."""

import math
import re

import bpy
from mathutils import Vector

from theater.job import FLOOR, UNIT, has, told

scene = bpy.context.scene


def ours(x, y, z=None):
    """A place of the map file's (10 ft a unit) here: the map is turned a quarter, to fit the match's recording, and in meters."""
    return (-y * UNIT, x * UNIT) + ((z * UNIT,) if z is not None else ())


HIGH = FLOOR / UNIT
COURT = {
    "Center, front": ((0, 4, 0.92), (0, -0.97, -0.23)),
    "Center, front, low": ((0, 2.68, 0.27), (0, -0.99, -0.11)),
    "Center, back": ((0, -4, 0.92), (0, 0.97, -0.23)),
    "Center, back, low": ((0, -2.68, 0.27), (0, 0.99, -0.11)),
    "East sideline": ((10.08, 0, 1.12), (-0.99, 0, -0.11)),
    "West sideline": ((-10.12, 0, 1.12), (0.99, 0, -0.11)),
    "North goal, low": ((0, 9, 0.25), (0, 1, -0.09)),
    "South goal, low": ((0, -9, 0.25), (0, -1, -0.09)),
}
for spot, ((x, y, up), way) in COURT.items():
    made = bpy.data.objects.new(spot, bpy.data.cameras.new(spot))
    bpy.data.collections["Cameras"].objects.link(made)
    made.data.angle, made.data.clip_start, made.data.clip_end, made.rotation_mode = math.radians(78), 0.1, 50000, "QUATERNION"
    made.location, made.rotation_quaternion = ours(x, y, HIGH + up), Vector((-way[1], way[0], way[2])).to_track_quat("-Z", "Y")
SPOTS = {"Center court": (0, 0)}
for side, s in (("North", 1), ("South", -1)):
    # "Left" and "right" as seen from the middle, looking at the goal
    SPOTS.update(
        {
            f"{side} goal line": (0, 12 * s),
            f"{side} goal line, left": (-2 * s, 12 * s),
            f"{side} goal line, right": (2 * s, 12 * s),
            f"{side} goal, way in": (0, 10 * s),
            f"{side} behind the goal": (0, 13.5 * s),
            f"{side} back wall": (0, 15.1 * s),
            f"{side} back wall, east": (9.3, 14.3 * s),
            f"{side} back wall, west": (-9.3, 14.3 * s),
            f"{side}-east corner": (11.3, 15.1 * s),
            f"{side}-west corner": (-11.3, 15.1 * s),
        }
    )
for side, s in (("East", 1), ("West", -1)):
    SPOTS[f"{side} sideline"] = (11.3 * s, 0)
    for end, e in (("north", 11.1), ("midcourt", 0), ("south", -11.1)):
        SPOTS[f"{side} lane, {end}"] = (10.1 * s, e)
        if e:
            SPOTS[f"{side} cyan line, inside, {end}"], SPOTS[f"{side} cyan line, outside, {end}"] = (8.4 * s, e), (9.15 * s, e)
places = {spot: (*ours(*at), FLOOR) for spot, at in SPOTS.items()}
places.update({"North goal plate": (-42.7, 0, FLOOR), "South goal plate": (42.7, 0, FLOOR), "Ball stand": (0, 0, FLOOR + 0.2)})
for side, x in (("North", -42.7), ("South", 42.7)):
    for i, y in enumerate((-15.2, -6.1, 6.1, 15.2)):
        places[f"Spawn, {side.lower()} {i + 1}"] = (x, y, FLOOR)
if has("fx/fx.json"):
    falls = [p["position"] for p in told("fx/fx.json")["placed"] if p["effect"] == "steamFalling"]
    if falls:
        x, y, z = max(falls, key=lambda p: p[1])
        places["Waterfall"] = (x, -z, y)
spots = bpy.data.collections.new("Spots")
scene.collection.children.link(spots)
for spot, place in places.items():
    made = bpy.data.objects.new(spot, None)
    spots.objects.link(made)
    made.location, made.show_name, made.empty_display_type, made.empty_display_size = (
        place,
        True,
        "SINGLE_ARROW" if spot.startswith("Spawn") else "PLAIN_AXES",
        1.0,
    )
spots.hide_viewport = True
wanted, tagged = {p for t in told("board.json")["board"] for p in t["segments"]}, 0
for o in bpy.data.objects:
    found = re.search(r" @(\d+)(?:\.\d+)?$", o.name)
    if o.type == "MESH" and found and int(found.group(1)) in wanted:
        o["match"], tagged = f"segment:{found.group(1)}", tagged + 1
print("SPOTS built", len(places), "scoreboard pieces", tagged, "of", len(wanted), flush=True)
