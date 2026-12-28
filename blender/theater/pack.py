"""pack.py -- <purp.blend>: a whole match's movement (movement.bin, record/movement.ts) turned to what the control rig's own game bones are to have with every handle at rest, and packed small
(movement.npz): whole numbers, each less the one before, in blocks of ten seconds. It works in the match's folder."""

import json
import lzma
import struct
import sys
import time
import zlib
from pathlib import Path

import bpy
import numpy
from mathutils import Matrix

purp, BLOCK = sys.argv[sys.argv.index("--") + 1], 300
match = json.loads(Path("match.json").read_text())
FLOOR, P = match["floor"], len(match["players"])
GROUND = FLOOR - 0.06
TURN = numpy.array([[1, 0, 0], [0, 0, -1], [0, 1, 0]], float)


def bind_places(path):
    """{bone: where it stands at rest, 4 x 4, in the GLB's axes}."""
    glb = path.read_bytes()
    n = struct.unpack("<I", glb[12:16])[0]
    doc, start = json.loads(glb[20 : 20 + n]), 28 + n
    skin = max(doc["skins"], key=lambda s: len(s["joints"]))
    accessor = doc["accessors"][skin["inverseBindMatrices"]]
    at = start + doc["bufferViews"][accessor["bufferView"]].get("byteOffset", 0) + accessor.get("byteOffset", 0)
    inverse = numpy.frombuffer(glb, numpy.float32, accessor["count"] * 16, at).reshape(-1, 4, 4).transpose(0, 2, 1).astype(float)
    return {doc["nodes"][j]["name"]: numpy.linalg.inv(m) for j, m in zip(skin["joints"], inverse)}


# (every Spartan's skeleton is the same)
rests = bind_places(next(Path().glob("full-*.glb")))
raw = Path("movement.bin").read_bytes()
n = struct.unpack("<I", raw[:4])[0]
head = json.loads(raw[4 : 4 + n])
total, names, parents, moving, rows = (head[k] for k in ("count", "names", "parents", "moving", "frames"))
at, N, M = 4 + n + (4 - (4 + n) % 4) % 4, len(names), len(moving)
assert len(raw) == at + head["bytes"]
places = numpy.frombuffer(raw, numpy.float32, total * P * M * 3, at).reshape(total, P, M, 3)
at += places.nbytes
ball = numpy.frombuffer(raw, numpy.float32, total * 7, at).reshape(total, 7)
turns = numpy.frombuffer(raw, numpy.int16, total * P * N * 4, at + ball.nbytes).reshape(total, P, N, 4)
there = numpy.array([[p[0] for p in f[1]] for f in rows], bool)
print("FRAMES", total, "players there", there.mean(axis=0).round(2).tolist(), flush=True)


def times(a, b):
    """Quaternions one after another, (..., 4) with x first."""
    ax, ay, az, aw = numpy.moveaxis(a, -1, 0)
    bx, by, bz, bw = numpy.moveaxis(b, -1, 0)
    return numpy.stack(
        [
            aw * bx + ax * bw + ay * bz - az * by,
            aw * by - ax * bz + ay * bw + az * bx,
            aw * bz + ax * by - ay * bx + az * bw,
            aw * bw - ax * bx - ay * by - az * bz,
        ],
        axis=-1,
    )


def back(q):
    return q * (-1, -1, -1, 1)


def turn(q, v):
    u, w = q[..., :3], q[..., 3:]
    t = 2 * numpy.cross(u, v)
    return v + w * t + numpy.cross(u, t)


def quat(m):
    q = Matrix(numpy.asarray(m)[:3, :3].tolist()).to_quaternion()
    return numpy.array([q.x, q.y, q.z, q.w])


# The rig at rest: where each bone stands with every handle at rest, arms and legs turned joint by joint
with bpy.data.libraries.load(purp) as (inside, here):
    here.objects = list(inside.objects)
rig = next(o for o in here.objects if o and o.type == "ARMATURE")
bpy.context.scene.collection.objects.link(rig)
for limb in ("Arm.L", "Arm.R", "Leg.L", "Leg.R"):
    rig.pose.bones["Root"][f"{limb} FK/IK"], rig.pose.bones["Root"][f"{limb} Prosthetic"] = 0.0, True
# Played, the rig's helpers are off (match_play.py): some hold bones a little stretched even at rest
for bone in rig.pose.bones:
    for constraint in bone.constraints:
        constraint.mute = True
rig.update_tag()
bpy.context.view_layer.update()


def rigid(m):
    return Matrix.LocRotScale(m.to_translation(), m.to_quaternion(), (1, 1, 1))


rest = {b.name: numpy.array(rigid(b.matrix_local)) for b in rig.data.bones}
posed = {p.name: numpy.array(rigid(p.matrix)) for p in rig.pose.bones}
SIZE = numpy.linalg.norm(rests[names[0]][:3, 0])
unit = {b: numpy.block([[rests[b][:3, :3] / SIZE, rests[b][:3, 3:]], [numpy.zeros((1, 3)), numpy.ones((1, 1))]]) for b in names}
toblender = numpy.eye(4)
toblender[:3, :3] = TURN  # the floor's height comes last, not in what the bones turn about
T = quat(TURN)


# Where the bones that keep their place from their parent have it, for each player
OWN = numpy.array([[v or (0, 0, 0) for v in own] for own in head["still"]], float)


def all_frames(v):
    """One number, turn or place for every frame."""
    return numpy.broadcast_to(v, (total, len(v)))


def in_the_scene(k, there_now):
    """Every bone's turn and place in the recording's scene: each from its parent's, which comes before it."""
    q = turns[:, k].astype(float) / 32767
    q[~there_now] = (0, 0, 0, 1)
    q /= numpy.linalg.norm(q, axis=-1, keepdims=True)
    W, X = numpy.zeros((total, N, 4)), numpy.zeros((total, N, 3))
    for i, p in enumerate(parents):
        step = places[:, k, moving.index(i)].astype(float) if i in moving else all_frames(OWN[k, i])
        if p < 0:
            W[:, i], X[:, i] = q[:, i], step
        else:
            W[:, i], X[:, i] = times(W[:, p], q[:, i]), X[:, p] + turn(W[:, p], step * SIZE)
    return W, X


def player(k):
    """(frames, bones, 4) turns and (frames, bones, 3) places from each bone's rest on the rig, the ring's place, and where the bones stand."""
    W, X = in_the_scene(k, there[:, k])
    # Moved since rest, in Blender's axes, then where the rig's bone is to stand
    want_q, want_x = numpy.zeros_like(W), numpy.zeros_like(X)
    for i, bone in enumerate(names):
        carry = numpy.linalg.inv(unit[bone]) @ numpy.linalg.inv(toblender) @ rest[bone]
        want_q[:, i] = times(all_frames(T), times(W[:, i], all_frames(quat(carry))))
        want_x[:, i] = (X[:, i] + turn(W[:, i], carry[:3, 3])) @ TURN.T + (0, 0, FLOOR)
    hips = want_x[:, names.index("b_pelvis")]
    ring = numpy.stack([hips[:, 0], hips[:, 1], numpy.full(total, GROUND)], axis=1)
    own_q, own_x = numpy.zeros_like(W), numpy.zeros_like(X)
    for i, bone in enumerate(names):
        up = rig.data.bones[bone].parent
        between = numpy.linalg.inv(rest[up.name]) @ rest[bone] if up else rest[bone]
        if up and up.name in names:
            j = names.index(up.name)
            base_q, base_x = want_q[:, j], want_x[:, j]
        else:
            # What has no parent does not go with the ring
            base = posed[up.name] if up else numpy.eye(4)
            base_q, base_x = all_frames(quat(base)), base[:3, 3] + (ring if up else 0)
        stand_q, stand_x = times(base_q, all_frames(quat(between))), base_x + turn(base_q, all_frames(between[:3, 3]))
        own_q[:, i], own_x[:, i] = times(back(stand_q), want_q[:, i]), turn(back(stand_q), want_x[:, i] - stand_x)
    lone = ~there[:, k]
    own_q[lone], own_x[lone], ring[lone] = (0, 0, 0, 1), 0, (0, 0, GROUND)
    return own_q, own_x, ring, want_x


def packed(numbers):
    """A block's whole numbers, (frames, ...): each less the one before, its low and high bytes apart."""
    steps = numpy.diff(numbers.reshape(len(numbers), -1), axis=0, prepend=numpy.zeros((1, numbers[0].size), numbers.dtype)).T.ravel()
    return steps.astype(numbers.dtype).view(numpy.uint8).reshape(-1, numbers.dtype.itemsize).T.tobytes()


saved = {}
sizes = {"zlib": 0, "lzma": 0}
for k in range(P):
    began = time.time()
    q, x, ring, want = player(k)
    # One way round from frame to frame
    flips = numpy.cumprod(numpy.where((q[1:] * q[:-1]).sum(-1) < 0, -1, 1), axis=0)
    q[1:] *= flips[..., None]
    base = x[there[:, k]].mean(axis=0)
    x[~there[:, k]] = base
    far = numpy.abs(x - base).max(axis=(0, 2))
    kept = [i for i in range(len(names)) if far[i] > 5e-4]
    Q, L, R = numpy.round(q * 8192).astype(numpy.int16), numpy.round(x[:, kept] * 5000).astype(numpy.int32), numpy.round(ring[:, :2] * 5000).astype(numpy.int32)
    for b in range(0, total, BLOCK):
        body = b"".join(packed(v[b : b + BLOCK]) for v in (Q, L, R))
        small = lzma.compress(body, preset=6)
        sizes["zlib"] += len(zlib.compress(body, 9)) if k == 0 else 0
        sizes["lzma"] += len(small)
        saved[f"{k}/{b // BLOCK}"] = numpy.frombuffer(small, numpy.uint8)
    saved[f"{k}/kept"], saved[f"{k}/base"] = numpy.array(kept), base.astype(numpy.float32).ravel()
    saved[f"{k}/hips"] = want[:, names.index("b_pelvis")].astype(numpy.float32)
    print("PLAYER", k, "places kept", len(kept), "bytes so far", sizes, "took", round(time.time() - began), "s", flush=True)
rowsjson = json.dumps({"names": names, "from": head["from"], "by": head["by"], "total": total, "block": BLOCK, "held": head["held"], "rows": rows})
numpy.savez(
    "movement.npz", facts=numpy.frombuffer(lzma.compress(rowsjson.encode()), numpy.uint8), ball=ball, **{key.replace("/", "_"): v for key, v in saved.items()}
)
print("PACKED", sizes, "facts", len(lzma.compress(rowsjson.encode())), flush=True)
