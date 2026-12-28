"""What every step of a match's Blender file works from (match.py runs them): the job's folder, the match, and how a script that plays it comes into the file."""

import json
import os
import sys

import bpy

CODE = os.path.dirname(os.path.abspath(__file__))
# A unit of the game's map files, in meters
UNIT = 3.048
# What the steps call their own things: a player named so gets another name
OURS = ("Ball", "Spartans", "Cameras", "Effects", "Marks", "Sounds", "Arms", "Spots", "Match movement", "Hammer blasts", "Goal explosions")


def named_apart(players, taken):
    """Two players of one name, or one named as something in the map is, get a name of their own (a name in Blender holds 63 bytes)."""
    taken = set(taken)
    for player in players:
        first, n = player["name"].encode()[:40].decode(errors="ignore") or f"Player {player['k'] + 1}", 2
        player["name"] = first
        while player["name"] in taken:
            player["name"], n = f"{first} ({n})", n + 1
        taken.add(player["name"])
    return players


# The match's folder, which it runs in, and what stands after Blender's own arguments: the control rig's file and the file to make
JOB = os.getcwd()
RIG, OUT = sys.argv[sys.argv.index("--") + 1 :][:2]


def told(name):
    """What a file of the job says."""
    with open(f"{JOB}/{name}") as file:
        return json.load(file)


MATCH = told("match.json")
FLOOR = MATCH["floor"]
named_apart(MATCH["players"], {o.name for o in bpy.data.objects} | {c.name for c in bpy.data.collections} | set(OURS))


def has(name):
    """Whether the job has a file: what the map or the match has none of is left out."""
    return os.path.exists(f"{JOB}/{name}")


def plays(name):
    """One of the scripts that play the match, into the file and at work."""
    text = bpy.data.texts.get(name) or bpy.data.texts.new(name)
    text.clear()
    with open(f"{CODE}/{name}") as script:
        text.write(script.read())
    text.use_module = True
    return text.as_module()
