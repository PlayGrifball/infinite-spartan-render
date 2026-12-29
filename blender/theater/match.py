"""match.py -- <purp.blend> <out.blend>: a whole match as a Blender file (POST /matches). Run in the match's folder, on the map's own .blend (court.py), after record/record.ts (what the match is
made of), pack.py (its movement) and, for a map with water, lake_bed.py: `blender -b --enable-autoexec court.blend --python match.py -- ...`. Each step is a module beside this one, which does its work as it is imported."""

import gc
import importlib
import os
import sys
import time

import bpy
import numpy

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import telemetry  # noqa: E402
from theater.job import CODE, MATCH, OUT, has, plays, told  # noqa: E402

s, began = bpy.context.scene, time.time()
# How the game shows light: what the steps of the look need of the map
DISPLAY = "display.json"
# Tells each step's time and memory
phase = telemetry.Phases(lambda: bpy.data.images)


def step(name, *needs):
    if not all(has(f) for f in needs):
        print(f"ISR_MATCH {name}: left out", flush=True)
        return
    module = importlib.import_module(f"theater.{name}")
    # A module keeps what it worked with for as long as the run lasts: hundreds of MB of numbers nobody asks for again
    for kept in [k for k, value in vars(module).items() if isinstance(value, numpy.ndarray)]:
        delattr(module, kept)
    gc.collect()
    phase(name)


step("spartans")
step("own_light")
step("spots")
step("blade", "blade/blade.json")
if has("fx/fx.json"):
    step("effects")
    if "beam" in told("fx/fx.json"):
        step("beams")
plays("match_play.py")
step("look", DISPLAY)
step("brightness", DISPLAY)
step("arms", "arms/facts.json", "blade/blade.json")
step("blast", "blast/blast.json")
step("goal", "goal/goal.json")
step("sounds", "sound/list.json")
step("floor")
step("sky", "sky/nums.json", DISPLAY)
if has("water/water.json"):
    for name in ("lake", "rocks_in_the_lake", "lake_mirror"):
        step(name)
step("ripple", "blast/blast.json", DISPLAY)
step("goal_look", "goal/goal.json", DISPLAY)
step("marks", "sound/marks.json")
step("medals", "medals/medals.json", "sound/marks.json")
note = bpy.data.texts.get("Credits and license") or bpy.data.texts.new("Credits and license")
note.clear()
with open(f"{CODE}/note.txt") as words:
    note.write(words.read())
for action in [a for a in bpy.data.actions if not a.users]:
    bpy.data.actions.remove(action)
bpy.data.orphans_purge(do_recursive=True)
# The match at its own speed: a computer that cannot draw every frame leaves some out
s.sync_mode, s["auto brightness"] = "AUDIO_SYNC" if has("sound/list.json") else "FRAME_DROP", True
s.camera = bpy.data.objects[f"Follow {MATCH['players'][0]['name']}"]
s.frame_set(1)
bpy.ops.wm.save_as_mainfile(filepath=OUT, compress=True)
phase("save")
print(f"ISR_MATCH {os.path.getsize(OUT)} bytes in {time.time() - began:.0f} s", flush=True)
