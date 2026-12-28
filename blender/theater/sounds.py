"""sounds.py: the match's sounds into the file: a speaker on each player, with every sound that player makes, and one for what is as loud from
anywhere (sound/list.json, the recordings in sound/all.mp3)."""

import os

import aud
import bpy
import numpy

from theater.job import JOB, told

s = bpy.context.scene
HERE = f"{JOB}/sound"
RATE = 48000
# The loudest any player gets, taken off their tracks and given back by the scene's volume: a speaker's own goes no higher than 1
LOUD = 3.0
# Who makes the sounds that are as loud from anywhere: nobody (record/data.ts)
EVERYWHERE = -1
listed = told("sound/list.json")
all_ = aud.Sound(f"{HERE}/all.mp3")
own = all_.specs
samples = all_.data().reshape(-1, own[1])[:, 0]
print("SOUND recordings", own, len(samples) / own[0], flush=True)
assert own[0] == RATE
frames = s.frame_end
seconds = (frames - 1) / 30
old = bpy.data.collections.get("Sounds")
if old:
    for o in list(old.objects):
        bpy.data.objects.remove(o)
    bpy.data.collections.remove(old)
home = bpy.data.collections.new("Sounds")
s.collection.children.link(home)
rigs = {int(o["match"].split(":")[1]): o for o in bpy.data.objects if str(o.get("match", "")).startswith("rig:")}
for player, rig in [*sorted(rigs.items()), (EVERYWHERE, None)]:
    track = numpy.zeros(int(seconds * RATE) + 1, numpy.float32)
    count = 0
    for who, when, at, length, *_ in listed:
        if who != player:
            continue
        a, b, n = round(at * RATE), round(when * RATE), round(length * RATE)
        n = min(n, len(samples) - a, len(track) - b)
        if b < 0 or n <= 0:
            continue
        track[b : b + n] += samples[a : a + n]
        count += 1
    peak = float(numpy.abs(track).max())
    track /= LOUD
    name = rig.name.replace("Body ", "").replace(" rig", "") if rig else "of the match"
    path = f"{JOB}/sound/{player}.ogg"
    aud.Sound.buffer(track[:, None], RATE).write(path, RATE, aud.CHANNELS_MONO, aud.FORMAT_S16, aud.CONTAINER_OGG, aud.CODEC_VORBIS, 96000)
    sound = bpy.data.sounds.load(path)
    sound.name = f"Sounds {name}"
    sound.pack()
    bpy.ops.object.select_all(action="DESELECT")
    bpy.ops.object.speaker_add()
    o = bpy.context.object
    o.name = o.data.name = f"Sounds {name}"
    for c in list(o.users_collection):
        c.objects.unlink(o)
    home.objects.link(o)
    o["match"] = f"speaker:{player}"
    if rig:
        o.parent, o.parent_type, o.parent_bone = rig, "BONE", "b_spine3"
    o.location = o.rotation_euler = (0, 0, 0)
    d = o.data
    d.sound, d.volume, d.attenuation, d.distance_reference, d.distance_max, d.volume_min, d.volume_max = sound, 1.0, 1.1 if rig else 0.0, 4.0, 1000.0, 0.0, 1.0
    for t in (o.animation_data or d.animation_data).nla_tracks:
        for strip in t.strips:
            print("SOUND strip", player, strip.type, strip.frame_start, strip.frame_end, flush=True)
    print("SOUND player", player, name, count, "peak", round(peak, 2), os.path.getsize(path), "bytes", flush=True)
s.audio_distance_model, s.audio_doppler_factor, s.audio_volume, s.sync_mode = "INVERSE_CLAMPED", 0.0, 0.55 * LOUD, "AUDIO_SYNC"
bpy.context.view_layer.update()
