"""match.py -- <purp.blend> <out.blend>: a whole match as a Blender file (POST /matches). Run in the match's folder, on the map's own .blend (court.py), after record/record.ts (what the match is
made of) and pack.py (its movement): `blender -b --enable-autoexec court.blend --python match.py -- ...`. Each step is a module beside this one, which does its work as it is imported."""

import gc
import importlib
import os
import sys
import time

import bpy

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
    importlib.import_module(f"theater.{name}")
    gc.collect()
    phase(name)


def lake_bed():
    """The lake's bed is a picture of the map without all that is ours: everything as it was once it is taken."""
    r, eevee, view = s.render, s.eevee, s.view_layers[0]
    hidden = [(o, o.hide_render) for o in bpy.data.objects]
    handlers = [(h, list(h)) for h in (bpy.app.handlers.frame_change_pre, bpy.app.handlers.frame_change_post)]
    own = bpy.data.node_groups["distance haze"].nodes["own light"].outputs[0]
    kept = [(r, k, getattr(r, k)) for k in ("resolution_x", "resolution_y", "resolution_percentage", "filepath", "use_compositing")]
    kept += [(s, k, getattr(s, k)) for k in ("camera", "world", "compositing_node_group")]
    kept += [
        (eevee, "taa_render_samples", eevee.taa_render_samples),
        (own, "default_value", own.default_value),
        (view, "material_override", view.material_override),
    ]
    kept += [(r.image_settings, k, getattr(r.image_settings, k)) for k in ("media_type", "file_format", "color_depth")]
    step("lake_bed")
    for o, was in hidden:
        o.hide_render = was
    for h, those in handlers:
        h[:] = those
    for what, name, was in kept:
        setattr(what, name, was)
    bpy.data.objects.remove(bpy.data.objects["bed"])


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
step("sounds", "sound/list.json")
step("floor")
step("sky", "sky/nums.json", DISPLAY)
if has("water/water.json"):
    lake_bed()
    for name in ("lake", "rocks_in_the_lake", "lake_mirror"):
        step(name)
step("ripple", "blast/blast.json", DISPLAY)
step("marks", "sound/marks.json")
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
phase("tidy")
bpy.ops.wm.save_as_mainfile(filepath=OUT, compress=True)
phase("save")
print(f"ISR_MATCH {os.path.getsize(OUT)} bytes in {time.time() - began:.0f} s", flush=True)
