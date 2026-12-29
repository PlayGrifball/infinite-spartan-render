"""sounds.py: the match's sounds into the file (sound/list.json, each recording as sound/<number>.mp3). What a player makes, and what sounds on the
map, is on a speaker for each way it fades with distance: how loud the speaker is follows from how far the scene's camera is, by the game's own
curve. What comes from nowhere has a speaker of its own, and so has the deciding round's music, and the announcer: as he is heard with nobody watched, and as each player
hears him. Of his only the one of whoever the scene's camera is with is heard, as on the site."""

import os

import aud
import bpy
import numpy

from theater.job import JOB, told

s = bpy.context.scene
HERE = f"{JOB}/sound"
RATE = 48000
# The loudest a track gets, taken off it and given back by the scene's volume: a speaker's own goes no higher than 1
LOUD = 3.0
# As the site has it (Grif's replayHearing.ts): how loud all of it is. The site holds back whatever is too loud where one listens; Blender can
# not, so here a sound is held back where it is loudest, to so much of full on
VOLUME, HELD = 1.6, 0.8
# How long a sound held back takes to be let go of again, in seconds
LETS_GO = 0.25
MS = RATE // 1000
listed = told("sound/list.json")
HEARD = {}
frames = s.frame_end
seconds = (frames - 1) / 30
# The one track every speaker's sounds are put together in, one speaker after another: a whole match of it is some 200 MB. By thousandths of a second
ROOM = numpy.zeros((-(-(int(seconds * RATE) + 1) // MS), MS), numpy.float32)
# A track with sound in less than this part of it is kept as FLAC: silence then takes neither room nor time (the other takes as long for silence as for sound)
SPARSE = 0.07
old = bpy.data.collections.get("Sounds")
if old:
    for o in list(old.objects):
        bpy.data.objects.remove(o)
    bpy.data.collections.remove(old)
home = bpy.data.collections.new("Sounds")
s.collection.children.link(home)
rigs = {int(o["match"].split(":")[1]): o for o in bpy.data.objects if str(o.get("match", "")).startswith("rig:")}


def recording(number):
    """A recording's samples, as whole numbers, which take half the room."""
    if number not in HEARD:
        sound = aud.Sound(f"{HERE}/{number}.mp3")
        rate, channels = sound.specs
        assert rate == RATE
        # (unpacked, the loudest recordings go a little over what whole numbers hold: they would come out on the other side)
        HEARD[number] = (sound.data().reshape(-1, channels)[:, 0].clip(-1, 1) * 32767).astype(numpy.int16)
    return HEARD[number]


def track(rows):
    """The sounds of a speaker, one after another and over each other: [when, which recording, how long, how loud]."""
    out = ROOM.ravel()
    out.fill(0)
    for when, number, length, loud in rows:
        samples, b = recording(number), round(when * RATE)
        n = min(round(length * RATE), len(samples), len(out) - b)
        if b >= 0 and n > 0:
            out[b : b + n] += samples[:n] * numpy.float32(loud / 32767)
    return out


def music(first, last):
    """The deciding round's piece, from its start on and again when it is over."""
    out = ROOM.ravel()
    out.fill(0)
    a, b = round(first * RATE), min(round(last * RATE), len(out))
    piece = aud.Sound(f"{HERE}/music.mp3").data()
    out[a:b] = numpy.resize(piece.reshape(-1, piece.shape[-1]).mean(axis=1), max(b - a, 0))
    return out


def held():
    """What of the track is louder than HELD brought down to it, and let go of slowly. How loud its loudest is then, and how much of it sounds."""
    peaks = numpy.maximum(ROOM.max(axis=1), -ROOM.min(axis=1)) * VOLUME
    if peaks.max() > HELD:
        # The loudest there has been, less by so much for each thousandth since: with logarithms, the most so far of what that comes to
        slope = numpy.arange(len(peaks)) * (0.001 / LETS_GO)
        down = numpy.exp(numpy.maximum.accumulate(numpy.log(numpy.maximum(peaks, 1e-9)) + slope) - slope)
        # (a peak is held back from the thousandth before it on)
        down[:-1] = numpy.maximum(down[:-1], down[1:])
        gains = numpy.minimum(1, HELD / numpy.maximum(down, 1e-6)).astype(numpy.float32)
        numpy.multiply(ROOM, gains[:, None], out=ROOM)
        peaks *= gains
    return float(peaks.max()) / VOLUME, float((peaks > 0).mean())


def fade(o, way):
    """How loud a speaker is by how far the scene's camera is from it, whichever that is, by the points of a curve: a driver without a script."""
    curve = o.data.driver_add("volume")
    driver = curve.driver
    driver.type = "SCRIPTED"
    for i, axis in enumerate("xyz"):
        eye = driver.variables.new()
        eye.name, eye.type = f"c{axis}", "CONTEXT_PROP"
        eye.targets[0].context_property, eye.targets[0].data_path = "ACTIVE_SCENE", f"camera.matrix_world[3][{i}]"
        here = driver.variables.new()
        here.name, here.type = f"o{axis}", "TRANSFORMS"
        here.targets[0].id, here.targets[0].transform_type, here.targets[0].transform_space = o, f"LOC_{axis.upper()}", "WORLD_SPACE"
    # (with the frame in it, or it stays with the camera that was the scene's before: Blender does not look again for another)
    driver.expression = "sqrt((cx-ox)*(cx-ox)+(cy-oy)*(cy-oy)+(cz-oz)*(cz-oz))+0*frame"
    while curve.modifiers:
        curve.modifiers.remove(curve.modifiers[0])
    # (a new driver has a line of its own; two points as far as each other are a step, which Blender takes for one point if they are closer than this)
    curve.keyframe_points.clear()
    last = -1.0
    for meters, left in way:
        last = max(meters, last + 0.02)
        curve.keyframe_points.insert(last, left).interpolation = "LINEAR"


def while_with(o, player):
    """A speaker heard while the scene's camera is with this player (medals.py says which cameras are; -1: with nobody), and silent else: a driver without a script."""
    driver = o.data.driver_add("volume").driver
    # (the frame for the same reason as in fade)
    driver.type, driver.expression = "SCRIPTED", f"who == {player} and frame == frame"
    who = driver.variables.new()
    who.name, who.type = "who", "CONTEXT_PROP"
    target = who.targets[0]
    target.context_property, target.data_path = "ACTIVE_SCENE", 'camera["with"]'
    target.use_fallback_value, target.fallback_value = True, -1


def speaker(key, name, _, way=None):
    """A speaker with what is in the track now."""
    peak, sounding = held()
    numpy.divide(ROOM, LOUD, out=ROOM)
    ending, container, codec = ("flac", aud.CONTAINER_FLAC, aud.CODEC_FLAC) if sounding < SPARSE else ("ogg", aud.CONTAINER_OGG, aud.CODEC_VORBIS)
    path = f"{HERE}/{key.replace(':', '_')}.{ending}"
    aud.Sound.buffer(ROOM.reshape(-1, 1), RATE).write(path, RATE, aud.CHANNELS_MONO, aud.FORMAT_S16, container, codec, 96000)
    data = bpy.data.sounds.load(path)
    data.name = f"Sounds {name}"
    data.pack()
    bpy.ops.object.select_all(action="DESELECT")
    bpy.ops.object.speaker_add()
    o = bpy.context.object
    o.name = o.data.name = f"Sounds {name}"
    for c in list(o.users_collection):
        c.objects.unlink(o)
    home.objects.link(o)
    # (match_play.py takes what is behind the colon for a number)
    o["match"], o["sound of"] = f"speaker:{len(home.objects)}", key
    o.location = o.rotation_euler = (0, 0, 0)
    d = o.data
    # Which side it comes from is Blender's, how loud it is not: that is the driver's
    d.sound, d.volume, d.attenuation, d.distance_max, d.volume_min, d.volume_max = data, 1.0, 0.0, 1000.0, 0.0, 1.0
    if way:
        fade(o, way)
    print("SOUND", key, name, round(sounding * seconds), "s, peak", round(peak, 2), os.path.getsize(path), "bytes", flush=True)
    return o


makers = {}
for maker, way, *row, _ in listed["made"]:
    makers.setdefault((maker, way), []).append(row)
for (maker, way), rows in sorted(makers.items()):
    curve = listed["ways"][way] if way >= 0 else None
    if maker >= 0:
        rig = rigs[maker]
        who = rig.name.replace("Body ", "").replace(" rig", "")
        o = speaker(f"{maker}:{way}", f"{who} {way + 1}", track(rows), curve)
        o.parent, o.parent_type, o.parent_bone = rig, "BONE", "b_spine3"
    elif maker == -1:
        speaker("mode", "of the match", track(rows))
    else:
        x, y, z = listed["places"][-2 - maker]
        speaker(f"place{-2 - maker}:{way}", f"goal {-1 - maker} {way + 1}", track(rows), curve).location = (x, -z, y)
while_with(speaker("announcer", "announcer", track([row[:4] for row in listed["said"]["all"]])), -1)
if listed["music"]:
    speaker("music", "music", music(*listed["music"]))
for player, rows in enumerate(listed["said"]["players"]):
    if rows and player in rigs:
        who = rigs[player].name.replace("Body ", "").replace(" rig", "")
        while_with(speaker(f"announcer{player}", f"announcer for {who}", track([row[:4] for row in rows])), player)
s.audio_distance_model, s.audio_doppler_factor, s.audio_volume, s.sync_mode = "INVERSE_CLAMPED", 0.0, VOLUME * LOUD, "AUDIO_SYNC"
bpy.context.view_layer.update()
