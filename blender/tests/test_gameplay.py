import json
import math
import struct

import pytest

import gameplay
from vecmath import q_axis_angle, q_mul, q_rotate

BONES = [("b_pedestal", -1), ("b_pelvis", 0), ("b_spine1", 1), ("b_l_thigh", 1), ("b_r_upperarm", 2)]
NAMES = [name for name, _ in BONES]
PARENTS = [parent for _, parent in BONES]
QUARTER = q_axis_angle((0.0, 0.0, 1.0), math.pi / 2)
REST = [
    (0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 1.0),
    (0.0, 0.0, 0.4, 1.0, 0.0, 0.0, 0.0, 1.0),
    (0.0, 0.03, 0.0, *q_axis_angle((1.0, 0.0, 0.0), 0.5), 1.0),
    (0.0, -0.01, -0.04, 1.0, 0.0, 0.0, 0.0, 1.0),
    (0.05, 0.0, 0.02, *QUARTER, 1.0),
]


def turned(pose, axis, degrees):
    return (*pose[0:3], *q_mul(pose[3:7], q_axis_angle(axis, math.radians(degrees))), pose[7])


def moved(pose, by):
    return (pose[0] + by[0], pose[1] + by[1], pose[2] + by[2], *pose[3:])


def clip_bytes(frames, rest=None, bones=BONES):
    """A clip file as the game data has them."""
    children = {i: [j for j, (_, parent) in enumerate(bones) if parent == i] for i in range(len(bones))}
    out = struct.pack("<IIB", len(frames), len(bones), 1 if rest else 0)
    for i, (name, parent) in enumerate(bones):
        siblings = children[parent] if parent >= 0 else [i]
        after = siblings[siblings.index(i) + 1] if siblings.index(i) + 1 < len(siblings) else -1
        out += struct.pack("<I", len(name)) + name.encode() + struct.pack("<hh", children[i][0] if children[i] else -1, after)
    for pose in ([rest] if rest else []) + frames:
        out += b"".join(struct.pack("<8f", *bone) for bone in pose)
    return out


def clip(frames, rest=None):
    return gameplay.read_clip(clip_bytes(frames, rest))


def floats(pose):
    """A pose as it reads back from a file: 32-bit floats."""
    return [struct.unpack("<8f", struct.pack("<8f", *bone)) for bone in pose]


def running(count=5, stride=0.1):
    """A run: the root goes forward a stride a frame, the thigh swings and comes back, the last frame repeats."""
    frames = []
    for f in range(count - 1):
        pose = list(REST)
        pose[0] = moved(REST[0], (stride * f, 0.0, 0.0))
        pose[3] = turned(REST[3], (0.0, 1.0, 0.0), 40 * math.sin(2 * math.pi * f / (count - 1)))
        frames.append(pose)
    last = list(frames[-1])
    last[0] = moved(REST[0], (stride * (count - 1), 0.0, 0.0))
    return [*frames, last]


@pytest.mark.parametrize("name,expected", [
    ("combat:hammer:idle", 2013849975),
    ("combat:hammer:locomote_run_front", 252718625),
    ("combat:hammer:locomote_run_back", -1357316768),
    ("combat:hammer:turn_left", -499037794),
    ("combat:hammer:melee_lunge", 1706926809),
    ("sprint:hammer:move_front_fast", -815345505),
    ("combat:sword:idle", -607587017),
    ("combat:ball:idle", 287496753),
])
def test_a_clips_id_is_the_hash_of_its_game_name(name, expected):
    assert gameplay.clip_id(name) == expected


def test_the_hash_of_nothing_is_the_seed_mixed():
    assert gameplay.murmur3(b"") == 0
    assert gameplay.murmur3(b"", seed=1) == 0x514E28B7


def test_the_hammer_file_has_the_base_set_and_the_melee_replacements():
    clips = gameplay.clip_names("hammer")
    names = [name for name, _, _ in clips]

    assert len(names) == len(set(names)) == 52
    assert names[0] == "combat:hammer:idle"
    assert ("combat:hammer:locomote_run_backleft", "base", True) in clips
    assert ("combat:hammer:locomote_walk_front", "base", True) in clips
    assert ("sprint:hammer:move_front_fast", "base", True) in clips
    assert ("combat:hammer:airborne_arc", "base", False) in clips
    assert ("crouch:hammer:slide", "base", False) in clips
    assert ("combat:hammer:dodge_right", "base", False) in clips
    assert ("combat:any:landing_dead", "base", False) in clips
    assert ("combat:hammer:melee_lunge_unaimed", "replacement", False) in clips
    assert ("combat:hammer:put_away", "replacement", False) in clips
    assert ("combat:hammer:idle_reset", "base", False) in clips
    assert ("combat:hammer:locomote_walkslow_backright", "base", True) in clips
    assert ("combat:hammer:aim_locomote_run_left_up", "overlay", False) in clips
    assert not any(name.startswith("crouch:hammer:idle") for name in names)


def test_the_ball_has_its_own_melee_and_throw():
    names = [name for name, _, _ in gameplay.clip_names("ball")]

    assert "combat:ball:melee_strike_1" in names
    assert "combat:ball:throw_ball" in names
    assert "combat:sword:throw_ball" not in [name for name, _, _ in gameplay.clip_names("sword")]


def test_the_crouch_set_is_added_only_when_asked_for():
    plain = gameplay.clip_names("sword")
    crouched = gameplay.clip_names("sword", crouch=True)

    assert crouched[:len(plain)] == plain
    added = crouched[len(plain):]
    assert ("crouch:sword:idle", "base", True) in added
    assert ("crouch:sword:locomote_run_left", "base", True) in added
    assert ("crouch:sword:melee_strike_1", "replacement", False) in added
    assert len(added) == 21


def test_a_clip_file_reads_back_its_bones_rest_pose_and_frames():
    read = gameplay.read_clip(clip_bytes([REST, REST], rest=REST))

    assert read.names == NAMES
    assert read.parents == PARENTS
    assert read.rest == floats(REST)
    assert len(read.frames) == 2
    assert read.frames[1][4] == pytest.approx(REST[4])


def test_a_base_clip_file_has_no_rest_pose():
    read = clip([REST])

    assert read.rest is None
    assert len(read.frames) == 1


def test_parents_come_from_first_children_and_next_siblings():
    assert gameplay.parents_of([1, 2, -1, -1], [-1, 3, -1, -1]) == [-1, 0, 1, 0]


def test_a_sibling_chain_that_loops_ends():
    assert gameplay.parents_of([1, -1, -1], [-1, 2, 1]) == [-1, 0, 0]


def test_the_clip_file_is_found_by_the_hash_of_its_name(tmp_path):
    folder = tmp_path / "anims" / "spartan_armor" / "base"
    folder.mkdir(parents=True)
    (folder / "anim_2013849975_13262.ekuranim").write_bytes(b"")

    assert gameplay.find_clip(tmp_path, "base", "combat:hammer:idle") == folder / "anim_2013849975_13262.ekuranim"
    assert gameplay.find_clip(tmp_path, "base", "combat:hammer:land_hard") is None
    assert gameplay.find_clip(tmp_path, "replacement", "combat:hammer:idle") is None


def test_the_repeated_last_frame_is_dropped_and_a_loop_ends_on_its_first_frame():
    run = clip(running(5))

    frames = gameplay.keyed_frames(run, loops=True)

    assert len(frames) == 5
    assert frames[4] == frames[0]
    assert frames[3][3] == run.frames[3][3]


def test_a_clip_played_once_ends_on_its_last_new_frame():
    run = clip(running(5))

    assert len(gameplay.keyed_frames(run, loops=False)) == 4


def test_a_last_frame_that_is_new_is_kept():
    frames = running(5)
    frames[-1][3] = turned(REST[3], (0.0, 1.0, 0.0), 12)

    assert len(gameplay.keyed_frames(clip(frames), loops=False)) == 5
    assert not gameplay.repeats_last(clip([REST]).frames, 0)


def test_the_root_stays_in_place_but_keeps_its_height():
    frames = running(5)
    frames[2][0] = moved(frames[2][0], (0.0, 0.3, 0.25))

    keyed = gameplay.keyed_frames(clip(frames), loops=False)

    assert [frame[0][0:2] for frame in keyed] == [(0.0, 0.0)] * 4
    assert keyed[2][0][2] == pytest.approx(0.25)


def test_a_root_that_only_turns_is_keyed_without_its_turn():
    frames = [[turned(REST[0], (0.0, 0.0, 1.0), 30 * f), *REST[1:]] for f in range(4)]

    keyed = gameplay.keyed_frames(clip(frames), loops=False)

    assert all(frame[0][3:7] == (1.0, 0.0, 0.0, 0.0) for frame in keyed)


def test_a_root_that_tips_over_keeps_its_rotation():
    frames = [[turned(REST[0], (0.0, 1.0, 0.0), 30 * f), *REST[1:]] for f in range(4)]

    keyed = gameplay.keyed_frames(clip(frames), loops=False)

    assert keyed[2][0][3:7] == pytest.approx(q_axis_angle((0.0, 1.0, 0.0), math.radians(60)), abs=1e-6)
    assert gameplay.root_motion([frame[0] for frame in frames])[2] == pytest.approx(0.0)


def test_a_clip_without_the_root_bone_is_keyed_as_it_is():
    bones = BONES[1:2]
    read = gameplay.read_clip(clip_bytes([[REST[1]], [moved(REST[1], (0.1, 0.0, 0.0))]], bones=[("b_pelvis", -1)]))

    assert bones and gameplay.keyed_frames(read, loops=False)[1][0][0] == pytest.approx(0.1)


def test_root_motion_is_the_speed_and_direction_over_the_whole_file():
    # 23 frames, 22 steps: 1.533 Halo units forward in 22/30 s is 6.37 m/s
    forward = [(1.533 * f / 22, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 1.0) for f in range(23)]
    left = [(0.0, 0.1 * f, 0.0, 1.0, 0.0, 0.0, 0.0, 1.0) for f in range(4)]
    back_right = [(-0.1 * f, -0.1 * f, 0.0, 1.0, 0.0, 0.0, 0.0, 1.0) for f in range(4)]

    assert gameplay.root_motion(forward) == (pytest.approx(6.371, abs=0.001), 0.0, 0.0)
    assert gameplay.root_motion(left)[1] == pytest.approx(90.0)
    assert gameplay.root_motion(back_right)[1] == pytest.approx(-135.0)


def test_a_root_that_stays_has_no_speed_or_direction():
    assert gameplay.root_motion([REST[0]] * 5) == (0.0, None, 0.0)
    assert gameplay.root_motion([REST[0]]) == (0.0, None, 0.0)


def test_root_motion_says_how_far_the_root_turns_to_the_left():
    left = [turned(REST[0], (0.0, 0.0, 1.0), 49 * f) for f in range(3)]
    right = [turned(REST[0], (0.0, 0.0, 1.0), -100 * f) for f in range(3)]

    assert gameplay.root_motion(left)[2] == pytest.approx(98.0, abs=0.1)
    # 200 degrees to the right is read as the shorter way round
    assert gameplay.root_motion(right)[2] == pytest.approx(160.0, abs=0.1)


def test_a_base_clip_poses_every_bone_and_a_replacement_only_those_that_leave_its_rest_pose():
    swing = [list(REST), [*REST[:4], turned(REST[4], (1.0, 0.0, 0.0), 30)]]

    assert gameplay.moved_bones(clip(swing)) == [0, 1, 2, 3, 4]
    assert gameplay.moved_bones(clip(swing, rest=REST)) == [4]


def test_the_lower_body_is_the_root_the_pelvis_and_the_legs():
    lower = [bone for bone in ("b_pedestal", "b_pelvis", "b_l_thigh", "b_r_thigh_helper", "b_l_knee_fixup", "b_r_calf_jiggle",
                               "b_l_upperleg_jiggle", "b_r_foot", "b_l_toe", "b_spine1", "b_l_upperarm", "b_head", "b_r_grip")
             if gameplay.is_lower(bone)]

    assert lower == ["b_pedestal", "b_pelvis", "b_l_thigh", "b_r_thigh_helper", "b_l_knee_fixup", "b_r_calf_jiggle",
                     "b_l_upperleg_jiggle", "b_r_foot", "b_l_toe"]


def skeleton():
    return clip([REST], rest=REST)


# A draw that slows down: no frame of it is where the frames either side would put it
DRAW = (0, 30, 40, 45)


def test_an_upper_body_replacement_has_tracks_for_its_own_bones_only():
    frames = [[*REST[:4], turned(REST[4], (1.0, 0.0, 0.0), angle)] for angle in DRAW]

    found = gameplay.animation("combat:hammer:ready", "replacement", False, clip(frames, rest=REST), skeleton())

    # Both tracks of the bone it poses, though it never moves it from its place: the base clip under it might
    assert list(found.tracks) == [("b_r_upperarm", "translation"), ("b_r_upperarm", "rotation")]
    assert found.tracks["b_r_upperarm", "translation"] == [pytest.approx(REST[4][0:3])]
    assert found.extras == {"layer": "replacement", "loop": False, "upperBodyOnly": True, "duration": 0.1, "speed": 0.0}
    assert found.frames == [0, 1, 2, 3]


def test_a_replacement_that_moves_the_legs_is_full_body():
    frames = [[*REST[:3], turned(REST[3], (0.0, 1.0, 0.0), 20 * f), REST[4]] for f in range(3)]

    found = gameplay.animation("combat:hammer:melee_lunge", "replacement", False, clip(frames, rest=REST), skeleton())

    assert found.extras["upperBodyOnly"] is False


def test_a_base_clip_is_never_upper_body_only_and_drops_what_stays_at_rest():
    frames = [[*REST[:4], turned(REST[4], (1.0, 0.0, 0.0), 20 * f)] for f in range(3)]

    found = gameplay.animation("combat:hammer:idle", "base", True, clip(frames), skeleton())

    assert list(found.tracks) == [("b_r_upperarm", "rotation")]
    assert found.extras["upperBodyOnly"] is False
    assert found.extras["loop"] is True


def test_a_track_that_never_changes_has_one_key():
    held = [*REST[:4], turned(REST[4], (1.0, 0.0, 0.0), 35)]
    frames = [[*held[:1], moved(REST[1], (0.0, 0.0, 0.01 * f)), *held[2:]] for f in range(3)]

    found = gameplay.animation("combat:hammer:idle", "base", False, clip(frames), skeleton())

    assert len(found.tracks["b_r_upperarm", "rotation"]) == 1
    assert len(found.tracks["b_pelvis", "translation"]) == 2  # the last frame of three repeats the one before
    assert ("b_pelvis", "rotation") not in found.tracks


def test_a_run_loop_says_its_speed_and_direction_and_has_no_root_track():
    found = gameplay.animation("combat:hammer:locomote_run_front", "base", True, clip(running(5, stride=0.1)), skeleton())

    assert found.extras == {"layer": "base", "loop": True, "upperBodyOnly": False, "duration": round(4 / 30, 4),
                            "speed": round(0.4 * 3.048 / (4 / 30), 3), "direction": 0.0}
    assert not any(bone == "b_pedestal" for bone, _ in found.tracks)
    assert found.tracks["b_l_thigh", "rotation"][0] == pytest.approx(found.tracks["b_l_thigh", "rotation"][-1])


def test_a_turn_says_how_far_it_turns():
    frames = [[turned(REST[0], (0.0, 0.0, 1.0), 30 * f), *REST[1:3], turned(REST[3], (0.0, 1.0, 0.0), 10 * f), REST[4]] for f in range(4)]

    found = gameplay.animation("combat:hammer:turn_left", "base", False, clip(frames), skeleton())

    assert found.extras["turn"] == pytest.approx(90.0, abs=0.1)
    assert "direction" not in found.extras


def test_bones_the_skeleton_lacks_are_left_out():
    bones = [*BONES, ("b_extra", 0)]
    frames = [[*REST, turned(REST[0], (1.0, 0.0, 0.0), 10 * f)] for f in range(3)]
    read = gameplay.read_clip(clip_bytes(frames, bones=bones))

    assert gameplay.animation("x", "base", False, read, skeleton()).tracks == {}


def test_a_slow_steady_move_is_keyed_further_apart_and_a_quick_one_on_every_frame():
    slow = [[*REST[:4], turned(REST[4], (1.0, 0.0, 0.0), 0.5 * f)] for f in range(15)]
    quick = [[*REST[:4], turned(REST[4], (1.0, 0.0, 0.0), 40 * math.sin(f))] for f in range(15)]
    slide = [[REST[0], moved(REST[1], (0.0, 0.0, 0.01 * f * f)), *REST[2:]] for f in range(15)]

    assert gameplay.animation("slow", "base", False, clip(slow), skeleton()).frames == [0, 6, 12, 14]
    assert gameplay.animation("quick", "base", False, clip(quick), skeleton()).frames == list(range(15))
    assert gameplay.animation("slide", "base", False, clip(slide), skeleton()).frames == list(range(15))


def test_keys_at_a_step_always_include_the_last_frame():
    assert gameplay.kept(7, 3) == [0, 3, 6]
    assert gameplay.kept(8, 3) == [0, 3, 6, 7]
    assert gameplay.kept(1, 6) == [0]


def test_turns_are_written_on_the_side_of_the_one_before():
    half = q_axis_angle((0.0, 0.0, 1.0), 3.0)
    flipped = tuple(-x for x in q_axis_angle((0.0, 0.0, 1.0), 3.1))

    out = gameplay.continuous([half, flipped])

    assert out[1] == pytest.approx(q_axis_angle((0.0, 0.0, 1.0), 3.1))
    assert gameplay.same_turn(flipped, q_axis_angle((0.0, 0.0, 1.0), 3.1))
    assert not gameplay.same_turn(half, flipped)


def parse(data):
    magic, version, total = struct.unpack_from("<4sII", data, 0)
    assert (magic, version, total) == (b"glTF", 2, len(data))
    size, kind = struct.unpack_from("<I4s", data, 12)
    assert kind == b"JSON"
    doc = json.loads(data[20:20 + size])
    bsize, bkind = struct.unpack_from("<I4s", data, 20 + size)
    assert bkind == b"BIN\0" and (20 + size) % 4 == 0
    return doc, data[28 + size:28 + size + bsize]


def values(doc, binary, accessor):
    a = doc["accessors"][accessor]
    view = doc["bufferViews"][a["bufferView"]]
    width = {"SCALAR": 1, "VEC3": 3, "VEC4": 4}[a["type"]]
    code = {5126: "f", 5122: "h"}[a["componentType"]]
    flat = struct.unpack_from(f"<{a['count'] * width}{code}", binary, view["byteOffset"] + a["byteOffset"])
    if a.get("normalized"):
        flat = [x / 32767 for x in flat]
    return [tuple(flat[i:i + width]) for i in range(0, len(flat), width)]


def write_clip(data, layer, name, frames, rest=None):
    folder = data / "anims" / "spartan_armor" / layer
    folder.mkdir(parents=True, exist_ok=True)
    (folder / f"anim_{gameplay.clip_id(name)}_13262.ekuranim").write_bytes(clip_bytes(frames, rest))


def sample_data(data):
    """A data folder with three of the hammer's clips: the idle, the run forward and an upper-body draw."""
    idle = [[*REST[:2], turned(REST[2], (1.0, 0.0, 0.0), 3 * f), *REST[3:]] for f in range(3)]
    write_clip(data, "base", "combat:hammer:idle", [*idle, idle[-1]])
    write_clip(data, "base", "combat:hammer:locomote_run_front", running(5))
    draw = [[*REST[:4], turned(REST[4], (1.0, 0.0, 0.0), angle)] for angle in DRAW]
    write_clip(data, "replacement", "combat:hammer:ready", draw, rest=REST)
    return data


def test_the_file_holds_the_skeleton_at_rest_under_the_armature_and_no_mesh(tmp_path):
    built, _ = gameplay.build(sample_data(tmp_path), "hammer")

    doc, _ = parse(built)
    nodes = doc["nodes"]
    assert "meshes" not in doc and "skins" not in doc
    assert doc["scenes"][0]["nodes"] == [0]
    assert nodes[0] == {"name": "spartan_armor_Armature", "scale": [3.048, 3.048, 3.048], "children": [1]}
    assert [node["name"] for node in nodes[1:]] == NAMES
    assert nodes[1]["children"] == [2]
    assert nodes[2]["children"] == [3, 4]
    assert "children" not in nodes[5]
    # A child bone as the game has it, its rotation as x, y, z, w
    assert nodes[5]["translation"] == pytest.approx([0.05, 0.0, 0.02])
    assert nodes[5]["rotation"] == pytest.approx([0.0, 0.0, math.sqrt(0.5), math.sqrt(0.5)])
    assert nodes[2]["translation"] == pytest.approx([0.0, 0.0, 0.4])


def test_the_root_bone_stands_the_skeleton_up_y_up_facing_x(tmp_path):
    built, _ = gameplay.build(sample_data(tmp_path), "hammer")

    doc, _ = parse(built)
    x, y, z, w = doc["nodes"][1]["rotation"]
    root = (w, x, y, z)
    # The game's forward stays +X, its up (Z) becomes +Y and its left (Y) becomes -Z
    assert q_rotate(root, (1.0, 0.0, 0.0)) == pytest.approx((1.0, 0.0, 0.0), abs=1e-6)
    assert q_rotate(root, (0.0, 0.0, 1.0)) == pytest.approx((0.0, 1.0, 0.0), abs=1e-6)
    assert q_rotate(root, (0.0, 1.0, 0.0)) == pytest.approx((0.0, 0.0, -1.0), abs=1e-6)


def test_the_file_names_each_clip_as_the_game_does_and_says_what_it_is(tmp_path):
    built, missing = gameplay.build(sample_data(tmp_path), "hammer")

    doc, _ = parse(built)
    assert [a["name"] for a in doc["animations"]] == ["combat:hammer:idle", "combat:hammer:locomote_run_front", "combat:hammer:ready"]
    assert doc["animations"][1]["extras"]["speed"] == pytest.approx(9.144)
    assert doc["animations"][2]["extras"] == {"layer": "replacement", "loop": False, "upperBodyOnly": True, "duration": 0.1, "speed": 0.0}
    scene = doc["scenes"][0]["extras"]
    assert scene["weaponClass"] == "hammer"
    assert scene["crouch"] is False
    assert scene["frameRate"] == 30
    assert scene["lowerBodyBones"] == ["b_pedestal", "b_pelvis", "b_l_thigh"]
    assert "combat:hammer:melee_lunge" in scene["missing"]
    assert scene["missing"] == missing
    assert len(missing) == 33


def test_a_clips_keys_are_seconds_and_the_bones_own_rotations(tmp_path):
    built, _ = gameplay.build(sample_data(tmp_path), "hammer")

    doc, binary = parse(built)
    ready = doc["animations"][2]
    assert ready["channels"] == [{"sampler": 0, "target": {"node": 5, "path": "translation"}}, {"sampler": 1, "target": {"node": 5, "path": "rotation"}}]
    assert values(doc, binary, ready["samplers"][0]["output"]) == [pytest.approx(REST[4][0:3])]
    ready["samplers"] = ready["samplers"][1:]
    times = values(doc, binary, ready["samplers"][0]["input"])
    assert [t for (t,) in times] == pytest.approx([0.0, 1 / 30, 2 / 30, 0.1])
    assert doc["accessors"][ready["samplers"][0]["input"]]["min"] == [0.0]
    assert doc["accessors"][ready["samplers"][0]["input"]]["max"] == pytest.approx([0.1])
    x, y, z, w = values(doc, binary, ready["samplers"][0]["output"])[2]
    assert (w, x, y, z) == pytest.approx(turned(REST[4], (1.0, 0.0, 0.0), 40)[3:7], abs=1e-4)
    assert doc["accessors"][ready["samplers"][0]["output"]]["normalized"] is True


def test_the_same_values_are_stored_once(tmp_path):
    built, _ = gameplay.build(sample_data(tmp_path), "hammer")

    doc, _ = parse(built)
    inputs = [s["input"] for a in doc["animations"] for s in a["samplers"]]
    # The idle (3 keys), the draw (4 keys), the run (5 keys) and the tracks of one key: four time lines for all the tracks
    assert len(set(inputs)) == 4
    assert all(view["byteOffset"] % 4 == 0 for view in doc["bufferViews"])
    assert doc["buffers"][0]["byteLength"] == sum(view["byteLength"] + -view["byteLength"] % 4 for view in doc["bufferViews"])


def test_a_root_bones_own_tracks_are_stood_up_too(tmp_path):
    hop = [[moved(REST[0], (0.0, 0.0, 0.1 * f)), *REST[1:]] for f in range(3)]
    # The spine bends in each frame as well: a last frame in which only the root moved would be dropped as a repeat
    tip = [[turned(REST[0], (0.0, 1.0, 0.0), 30 * f), REST[1], turned(REST[2], (1.0, 0.0, 0.0), 9 * f * f), *REST[3:]] for f in range(3)]
    write_clip(tmp_path, "base", "combat:hammer:idle", [*hop, tip[1], tip[2]])
    write_clip(tmp_path, "replacement", "combat:hammer:ready", [REST], rest=REST)

    doc, binary = parse(gameplay.build(tmp_path, "hammer")[0])

    idle = doc["animations"][0]
    by_path = {c["target"]["path"]: idle["samplers"][c["sampler"]] for c in idle["channels"] if c["target"]["node"] == 1}
    # Up in the game (Z) is up in the file (Y)
    assert values(doc, binary, by_path["translation"]["output"])[2] == pytest.approx((0.0, 0.2, 0.0), abs=1e-6)
    x, y, z, w = values(doc, binary, by_path["rotation"]["output"])[4]
    assert q_rotate((w, x, y, z), (1.0, 0.0, 0.0)) == pytest.approx((0.5, -math.sqrt(0.75), 0.0), abs=1e-3)


def test_a_track_with_one_key_is_at_time_zero(tmp_path):
    held = [REST[0], REST[1], turned(REST[2], (1.0, 0.0, 0.0), 25), REST[3], REST[4]]
    write_clip(tmp_path, "base", "combat:hammer:idle", [held, held, held])
    write_clip(tmp_path, "replacement", "combat:hammer:ready", [REST], rest=REST)

    doc, binary = parse(gameplay.build(tmp_path, "hammer")[0])

    idle = doc["animations"][0]
    assert len(idle["channels"]) == 1
    assert values(doc, binary, idle["samplers"][0]["input"]) == [(0.0,)]
    assert len(values(doc, binary, idle["samplers"][0]["output"])) == 1
    assert doc["animations"][1]["channels"] == []


def test_the_crouch_flag_is_in_the_file(tmp_path):
    doc, _ = parse(gameplay.build(sample_data(tmp_path), "hammer", crouch=True)[0])

    assert doc["scenes"][0]["extras"]["crouch"] is True
    assert "crouch:hammer:idle" in doc["scenes"][0]["extras"]["missing"]


def test_a_data_folder_without_a_rest_pose_gives_no_file(tmp_path):
    write_clip(tmp_path, "base", "combat:hammer:idle", [REST, REST])

    with pytest.raises(gameplay.NoClips, match="no hammer clips"):
        gameplay.build(tmp_path, "hammer")
    with pytest.raises(gameplay.NoClips):
        gameplay.build(tmp_path / "absent", "sword")


def run_main(tmp_path, job, data):
    (tmp_path / "job.json").write_text(json.dumps(job))
    out = tmp_path / "out.glb"
    gameplay.main(["blender", "-b", "--python", "gameplay.py", "--", str(tmp_path / "job.json"), str(out)], data=data)
    return out


def test_the_script_writes_the_file_and_says_what_was_missing(tmp_path, capsys):
    data = sample_data(tmp_path / "data")

    out = run_main(tmp_path, {"WeaponClass": "hammer", "Crouch": False}, data)

    doc, _ = parse(out.read_bytes())
    assert len(doc["animations"]) == 3
    said = capsys.readouterr().out.splitlines()
    assert json.loads(said[0].removeprefix("ISR_MISSING_CLIPS ")) == doc["scenes"][0]["extras"]["missing"]
    assert said[1].startswith("ISR_PHASE export ")
    assert sorted(p.name for p in tmp_path.iterdir()) == ["data", "job.json", "out.glb"]


def test_the_script_reads_the_data_folder_from_the_environment(tmp_path, monkeypatch):
    monkeypatch.setenv("ISR_DATA", str(sample_data(tmp_path / "data")))

    out = run_main(tmp_path, {"WeaponClass": "hammer", "Crouch": True}, None)

    assert parse(out.read_bytes())[0]["scenes"][0]["extras"]["crouch"] is True


def test_the_script_refuses_a_weapon_class_it_does_not_know(tmp_path):
    with pytest.raises(SystemExit, match="No such weapon class: rifle"):
        run_main(tmp_path, {"WeaponClass": "rifle"}, tmp_path)
    assert not (tmp_path / "out.glb").exists()


def test_the_script_stops_when_the_data_has_no_clips(tmp_path):
    with pytest.raises(SystemExit, match="no ball clips"):
        run_main(tmp_path, {"WeaponClass": "ball"}, tmp_path)
    assert not (tmp_path / "out.glb").exists()


AIMED = [*BONES, ("b_aim_pitch", 0), ("b_aim_yaw", 5)]


def aiming(yaw, pitch, lean, shift=0.0):
    """A pose of an overlay: the way it aims, how far it turns the spine, and how far it moves the pelvis."""
    spine = turned(REST[2], (1.0, 0.0, 0.0), lean)
    aims = [(0.0, 0.0, 0.0, *q_axis_angle(axis, math.radians(angle)), 1.0) for axis, angle in (((0.0, -1.0, 0.0), pitch), ((0.0, 0.0, 1.0), yaw))]
    return [REST[0], moved(REST[1], (0.0, 0.0, shift)), spine, *REST[3:], *aims]


def an_overlay(poses):
    return gameplay.read_clip(clip_bytes(poses, aiming(0, 0, 0), AIMED))


def test_an_overlay_keeps_every_pose_as_a_turn_to_put_after_the_bones_own_and_says_which_way_each_aims():
    found = gameplay.overlay("aim", an_overlay([aiming(-55, 45, 10), aiming(0, 0, 0), aiming(55, -90, -20, 0.02)]))

    assert found.frames == [0, 1, 2]
    assert set(found.tracks) == {("b_spine1", "rotation"), ("b_pelvis", "translation")}
    for key, angle in zip(found.tracks["b_spine1", "rotation"], (10, 0, -20)):
        assert key == pytest.approx(q_axis_angle((1.0, 0.0, 0.0), math.radians(angle)), abs=1e-5)
    assert found.tracks["b_pelvis", "translation"][2] == pytest.approx((0.0, 0.0, 0.02), abs=1e-6)
    assert found.extras["layer"] == "overlay"
    assert found.extras["aims"] == [[-55.0, 45.0], [0.0, 0.0], [55.0, -90.0]]


def test_an_overlays_turns_are_written_the_short_way_round():
    flipped = [tuple([*bone[0:3], *(-x for x in bone[3:7]), bone[7]]) for bone in aiming(0, 0, 10)]

    found = gameplay.overlay("aim", an_overlay([flipped, aiming(0, 0, 20)]))

    assert all(key[0] > 0.9 for key in found.tracks["b_spine1", "rotation"])


def test_an_overlay_without_the_aim_bones_says_no_directions():
    found = gameplay.overlay("lean", clip([[*REST[:2], turned(REST[2], (1.0, 0.0, 0.0), 5), *REST[3:]]], REST))

    assert "aims" not in found.extras


def test_a_death_ends_where_the_ragdoll_takes_over_and_keeps_its_travel():
    found = gameplay.death("death:soft:front:gut", clip(running(9, 0.1)), 4, 2, clip([REST], REST))

    assert found.frames[-1] == 4
    assert found.tracks["b_pedestal", "translation"][-1] == pytest.approx((0.4, 0.0, 0.0), abs=1e-6)
    assert found.extras["travels"] is True
    assert (found.extras["duration"], found.extras["ragdoll"], found.extras["drops"]) == (0.1333, 0.1333, 0.0667)
    assert ("b_pelvis", "rotation") not in found.tracks


def test_a_death_holds_a_bone_that_stays_out_of_its_rest_pose_with_one_key():
    bent = [[*REST[:3], turned(REST[3], (0.0, 1.0, 0.0), 30), REST[4]] for _ in range(6)]

    found = gameplay.death("death:soft:front:gut", clip(bent), 5, 1, clip([REST], REST))

    assert len(found.tracks["b_l_thigh", "rotation"]) == 1


def shared_data(data, deaths=1):
    folder = data / "anims" / "spartan_armor"
    for layer in ("base", "overlay"):
        (folder / layer).mkdir(parents=True)
    for number, *_ in list(gameplay.DEATHS.values())[:deaths]:
        (folder / "base" / f"anim_{number}_13262.ekuranim").write_bytes(clip_bytes(running(80)))
    lean = [[*REST[:2], turned(REST[2], (1.0, 0.0, 0.0), 5), *REST[3:]]]
    (folder / "overlay" / f"anim_{gameplay.LEANS['lean:any']}_13262.ekuranim").write_bytes(clip_bytes(lean, REST))
    (data / gameplay.RAGDOLL).write_text(json.dumps({"bodies": [{"bone": "b_pelvis"}]}))
    return data


def test_the_shared_file_has_the_deaths_the_lean_and_the_ragdoll(tmp_path):
    out = run_main(tmp_path, {"WeaponClass": "shared"}, shared_data(tmp_path / "data"))

    doc, _ = parse(out.read_bytes())
    extras = doc["scenes"][0]["extras"]
    assert [clip["name"] for clip in doc["animations"]] == ["lean:any", "death:soft:front:gut"]
    assert extras["weaponClass"] == "shared"
    assert len(extras["missing"]) == 15
    assert extras["ragdoll"] == {"bodies": [{"bone": "b_pelvis"}]}


def test_a_data_folder_without_the_ragdoll_still_gives_the_shared_file(tmp_path):
    data = shared_data(tmp_path / "data")
    (data / gameplay.RAGDOLL).unlink()

    built, missing = gameplay.build_shared(data)

    assert missing[-1] == "ragdoll"
    assert "ragdoll" not in parse(built)[0]["scenes"][0]["extras"]


def test_the_shared_file_needs_a_rest_pose_and_is_no_first_person_class(tmp_path):
    with pytest.raises(SystemExit, match="no shared clips"):
        run_main(tmp_path, {"WeaponClass": "shared"}, tmp_path)
    with pytest.raises(SystemExit, match="No such weapon class: shared"):
        run_main(tmp_path, {"WeaponClass": "shared", "FirstPerson": True}, tmp_path)
