import json
import math
import struct

import pytest

import firstperson
import gameplay
from vecmath import q_axis_angle, q_mul, q_rotate

# A first-person rig as the clips have it: the arms under b_base, the camera bone, and the weapon's chain under the
# right hand (its root by the hash of its name, then the weapon's own bones, which the arms' clips never move)
BONES = [("b_pedestal", -1), ("b_base", 0), ("b_camera_control", 1), ("b_r_upperarm", 1), ("b_r_hand", 3),
         ("439055045", 4), ("b_c_cog", 5), ("1817731460", 6), ("b_r_index1", 4)]
NAMES = [name for name, _ in BONES]
HAMMER = firstperson.GRAPHS["hammer"]
REST = [
    (0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 1.0),
    (-0.0094, 0.0, 0.0, *q_axis_angle((1.0, 0.0, 0.0), math.pi / 2), 1.0),
    (0.0, 0.0, 0.0, *q_axis_angle((1.0, 0.0, 0.0), -math.pi / 2), 1.0),
    (0.0, 0.0, 0.0705, *q_axis_angle((0.0, 0.0, 1.0), 0.4), 1.0),
    (0.0, 0.1167, 0.0, 1.0, 0.0, 0.0, 0.0, 1.0),
    (0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 1.0),
    (0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 1.0),
    (0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 1.0),
    (0.0, 0.0348, 0.017, 1.0, 0.0, 0.0, 0.0, 1.0),
]


def turned(pose, axis, degrees):
    return (*pose[0:3], *q_mul(pose[3:7], q_axis_angle(axis, math.radians(degrees))), pose[7])


def clip_bytes(frames, rest=None, bones=BONES):
    children = {i: [j for j, (_, parent) in enumerate(bones) if parent == i] for i in range(len(bones))}
    out = struct.pack("<IIB", len(frames), len(bones), 1 if rest else 0)
    for i, (name, parent) in enumerate(bones):
        siblings = children[parent] if parent >= 0 else [i]
        after = siblings[siblings.index(i) + 1] if siblings.index(i) + 1 < len(siblings) else -1
        out += struct.pack("<I", len(name)) + name.encode() + struct.pack("<hh", children[i][0] if children[i] else -1, after)
    for pose in ([rest] if rest else []) + frames:
        out += b"".join(struct.pack("<8f", *bone) for bone in pose)
    return out


def write_clip(data, layer, action, frames, rest=None, graph=HAMMER):
    folder = data / "anims" / "spartan_fp" / layer
    folder.mkdir(parents=True, exist_ok=True)
    (folder / f"anim_{firstperson.clip_id(action)}_{graph}.ekuranim").write_bytes(clip_bytes(frames, rest))


def swing(degrees):
    """A pose of the strike: the arm and the weapon's root turned, the weapon's own bones at the clip's identity."""
    pose = list(REST)
    pose[3] = turned(REST[3], (0.0, 1.0, 0.0), degrees)
    pose[5] = turned(REST[5], (1.0, 0.0, 0.0), 2 * degrees)
    return pose


def sample_data(data):
    """The hammer's idle (the arm sways), a strike that swings the weapon, and the moving overlay with its rest pose."""
    idle = [[*REST[:3], turned(REST[3], (1.0, 0.0, 0.0), 2 * f), *REST[4:]] for f in range(4)]
    write_clip(data, "base", "idle", [*idle, idle[-1]])
    strike = [swing(a) for a in (0, 20, 50, 80)]
    write_clip(data, "base", "melee_strike_1", [*strike, strike[-1]])
    bob = [[*REST[:4], turned(REST[4], (0.0, 0.0, 1.0), a), *REST[5:]] for a in (0, 4, 8, 4)]
    write_clip(data, "overlay", "moving", bob, rest=REST)
    return data


def parse(glb):
    magic, version, length = struct.unpack_from("<4sII", glb, 0)
    assert (magic, version, length) == (b"glTF", 2, len(glb))
    size, kind = struct.unpack_from("<I4s", glb, 12)
    assert kind == b"JSON"
    doc = json.loads(glb[20:20 + size])
    binary = glb[20 + size + 8:]
    return doc, binary


def values(doc, binary, index):
    accessor = doc["accessors"][index]
    view = doc["bufferViews"][accessor["bufferView"]]
    width = {"SCALAR": 1, "VEC3": 3, "VEC4": 4}[accessor["type"]]
    kind = "h" if accessor["componentType"] == 5122 else "f"
    flat = struct.unpack_from(f"<{accessor['count'] * width}{kind}", binary, view["byteOffset"] + accessor.get("byteOffset", 0))
    if kind == "h":
        flat = [x / 32767 for x in flat]
    return [tuple(flat[i:i + width]) for i in range(0, len(flat), width)]


def clip_named(doc, name):
    return next(a for a in doc["animations"] if a["name"] == name)


def channels_of(doc, animation):
    """{(bone, path): sampler} of a clip."""
    names = [node["name"] for node in doc["nodes"]]
    return {(names[c["target"]["node"]], c["target"]["path"]): animation["samplers"][c["sampler"]] for c in animation["channels"]}


@pytest.mark.parametrize("action,expected", [
    ("idle", -40240895),
    ("melee_strike_1", 622589879),
    ("melee_lunge", 519210064),
    ("sprint_loop", 653198770),
    ("moving", -1047976965),
])
def test_a_clips_id_is_the_hash_of_first_person_and_its_action(action, expected):
    assert firstperson.clip_id(action) == expected


def test_the_weapon_root_is_b_c_root_by_its_hash():
    # The files name the node only by the hash of its name
    assert gameplay.murmur3(b"b_c_root") == 439055045
    assert firstperson.WEAPON_ROOT_HASH == "439055045"


def test_each_weapon_class_has_its_first_person_graph():
    assert firstperson.GRAPHS == {"hammer": -1925568172, "sword": -308155202, "ball": -2077786621}


def test_the_actions_are_grifballs_and_name_each_layer_and_loop():
    actions = {action: (layer, loops) for action, layer, loops in firstperson.ACTIONS}
    assert actions["idle"] == ("base", True)
    assert actions["moving"] == ("overlay", True)
    assert actions["crouch"] == ("overlay", True)
    assert actions["sprint_loop"] == ("base", True)
    assert actions["slide_loop"] == ("base", True)
    assert actions["land_hard"] == ("overlay", False)
    assert actions["melee_strike_1"] == ("base", False)
    for wanted in ("sprint_enter", "sprint_exit", "slide_enter", "slide_exit", "evade_front", "evade_back", "evade_left", "evade_right",
                   "clamber", "land_soft", "melee_strike_2", "melee_lunge", "melee_lunge_airborne", "melee_lunge_unaimed",
                   "melee_lunge_unaimed_airborne", "melee_dash", "melee_dash_airborne", "melee_clang", "ready", "ready_initial",
                   "put_away", "throw_weapon"):
        assert wanted in actions
    # Grifball has no grenades, and the look overlay is the aim (the viewer turns the camera)
    for unused in ("throw_grenade", "look", "weapon_empty"):
        assert unused not in actions


def test_the_clip_file_is_found_by_its_action_and_the_weapons_graph(tmp_path):
    write_clip(tmp_path, "base", "idle", [REST, REST])
    write_clip(tmp_path, "base", "idle", [REST, REST], graph=firstperson.GRAPHS["sword"])

    found = firstperson.find_clip(tmp_path, "base", "idle", HAMMER)

    assert found.name == f"anim_-40240895_{HAMMER}.ekuranim"
    assert firstperson.find_clip(tmp_path, "overlay", "idle", HAMMER) is None


def test_the_weapon_root_is_named_and_the_weapons_own_bones_are_left_out():
    clip = gameplay.read_clip(clip_bytes([swing(10)], rest=REST))

    trimmed = firstperson.trimmed(clip)

    assert trimmed.names == ["b_pedestal", "b_base", "b_camera_control", "b_r_upperarm", "b_r_hand", "b_c_root", "b_r_index1"]
    assert trimmed.parents == [-1, 0, 1, 1, 3, 4, 4]
    assert [list(pose) for pose in trimmed.rest] == [pytest.approx(REST[i]) for i in (0, 1, 2, 3, 4, 5, 8)]
    assert trimmed.frames[0][5] == pytest.approx(swing(10)[5])
    assert trimmed.frames[0][6] == pytest.approx(REST[8])


def test_a_clip_without_the_weapon_root_is_kept_whole():
    bones = BONES[:5]
    clip = gameplay.read_clip(clip_bytes([REST[:5]], rest=REST[:5], bones=bones))

    trimmed = firstperson.trimmed(clip)

    assert trimmed.names == NAMES[:5]
    assert trimmed.parents == [-1, 0, 1, 1, 3]


def test_the_file_holds_the_arms_skeleton_at_rest_and_no_mesh(tmp_path):
    built, _ = firstperson.build(sample_data(tmp_path), "hammer")

    doc, _ = parse(built)
    nodes = doc["nodes"]
    assert "meshes" not in doc and "skins" not in doc
    assert nodes[0] == {"name": "spartan_fp_Armature", "scale": [3.048, 3.048, 3.048], "children": [1]}
    assert [node["name"] for node in nodes[1:]] == ["b_pedestal", "b_base", "b_camera_control", "b_r_upperarm", "b_r_hand", "b_c_root", "b_r_index1"]
    # The weapon's root under the right hand, at the hand at rest
    assert nodes[5]["children"] == [6, 7]
    assert nodes[6]["translation"] == pytest.approx([0.0, 0.0, 0.0])
    assert nodes[6]["rotation"] == pytest.approx([0.0, 0.0, 0.0, 1.0])
    # The root stands up as in the third-person file: forward +X, up +Y
    x, y, z, w = nodes[1]["rotation"]
    assert q_rotate((w, x, y, z), (0.0, 0.0, 1.0)) == pytest.approx((0.0, 1.0, 0.0), abs=1e-6)


def test_each_clip_is_named_by_its_action_and_says_what_it_is(tmp_path):
    built, missing = firstperson.build(sample_data(tmp_path), "hammer")

    doc, _ = parse(built)
    assert [a["name"] for a in doc["animations"]] == ["rest", "idle", "moving", "melee_strike_1"]
    assert clip_named(doc, "idle")["extras"] == {"layer": "base", "loop": True, "duration": pytest.approx(4 / 30, abs=1e-4)}
    assert clip_named(doc, "melee_strike_1")["extras"] == {"layer": "base", "loop": False, "duration": pytest.approx(0.1)}
    # Four frames of its own and its first again
    assert clip_named(doc, "moving")["extras"] == {"layer": "overlay", "loop": True, "duration": pytest.approx(4 / 30, abs=1e-4)}
    assert clip_named(doc, "rest")["extras"] == {"layer": "rest", "loop": False, "duration": 0.0}
    scene = doc["scenes"][0]["extras"]
    assert scene == {"weaponClass": "hammer", "firstPerson": True, "graph": HAMMER, "frameRate": 30, "camera": "b_camera_control",
                     "weaponRoot": "b_c_root", "missing": missing}
    assert "melee_lunge" in missing and "idle" not in missing
    assert len(missing) == len(firstperson.ACTIONS) - 3


def test_the_strike_moves_the_weapon_root(tmp_path):
    doc, binary = parse(firstperson.build(sample_data(tmp_path), "hammer")[0])

    strike = channels_of(doc, clip_named(doc, "melee_strike_1"))

    assert ("b_c_root", "rotation") in strike
    x, y, z, w = values(doc, binary, strike["b_c_root", "rotation"]["output"])[-1]
    assert (w, x, y, z) == pytest.approx(swing(80)[5][3:7], abs=1e-4)
    # Nothing of the weapon's own bones
    assert not any(bone in ("b_c_cog", "1817731460", "439055045") for bone, _ in strike)


def test_an_overlay_has_tracks_only_for_the_bones_it_moves(tmp_path):
    doc, _ = parse(firstperson.build(sample_data(tmp_path), "hammer")[0])

    assert set(channels_of(doc, clip_named(doc, "moving"))) == {("b_r_hand", "translation"), ("b_r_hand", "rotation")}


def test_the_rest_clip_keys_every_bone_at_its_rest_pose_once(tmp_path):
    doc, binary = parse(firstperson.build(sample_data(tmp_path), "hammer")[0])

    rest = channels_of(doc, clip_named(doc, "rest"))

    names = [node["name"] for node in doc["nodes"][1:]]
    assert set(rest) == {(bone, path) for bone in names for path in ("translation", "rotation")}
    assert values(doc, binary, rest["b_r_hand", "translation"]["output"]) == [pytest.approx(REST[4][0:3])]
    assert values(doc, binary, rest["b_r_hand", "rotation"]["input"]) == [(0.0,)]


def test_a_data_folder_without_a_rest_pose_gives_no_file(tmp_path):
    write_clip(tmp_path, "base", "idle", [REST, REST])

    with pytest.raises(gameplay.NoClips, match="no first-person hammer clips"):
        firstperson.build(tmp_path, "hammer")


def run_main(tmp_path, job, data):
    (tmp_path / "job.json").write_text(json.dumps(job))
    out = tmp_path / "out.glb"
    gameplay.main(["blender", "-b", "--python", "gameplay.py", "--", str(tmp_path / "job.json"), str(out)], data=data)
    return out


def test_the_script_makes_the_first_person_file_when_the_job_says_so(tmp_path, capsys):
    out = run_main(tmp_path, {"WeaponClass": "hammer", "FirstPerson": True}, sample_data(tmp_path / "data"))

    doc, _ = parse(out.read_bytes())
    assert doc["scenes"][0]["extras"]["firstPerson"] is True
    said = capsys.readouterr().out.splitlines()
    assert json.loads(said[0].removeprefix("ISR_MISSING_CLIPS ")) == doc["scenes"][0]["extras"]["missing"]


def test_the_script_stops_when_the_data_has_no_first_person_clips(tmp_path):
    with pytest.raises(SystemExit, match="no first-person sword clips"):
        run_main(tmp_path, {"WeaponClass": "sword", "FirstPerson": True}, tmp_path)


def test_hold_is_the_pose_ready_ends_on_one_key_each(tmp_path):
    data = sample_data(tmp_path)
    draw = [swing(a) for a in (60, 30, 10, 10)]
    write_clip(data, "base", "ready", draw)

    doc, binary = parse(firstperson.build(data, "hammer")[0])

    names = [a["name"] for a in doc["animations"]]
    assert names[:3] == ["rest", "idle", "hold"]
    hold = clip_named(doc, "hold")
    assert hold["extras"] == {"layer": "base", "loop": True, "duration": 0.0, "from": "ready"}
    tracks = channels_of(doc, hold)
    x, y, z, w = values(doc, binary, tracks["b_c_root", "rotation"]["output"])[0]
    assert (w, x, y, z) == pytest.approx(swing(10)[5][3:7], abs=1e-4)
    assert all(len(values(doc, binary, sampler["input"])) == 1 for sampler in tracks.values())


def test_without_ready_there_is_no_hold(tmp_path):
    doc, _ = parse(firstperson.build(sample_data(tmp_path), "hammer")[0])

    assert "hold" not in [a["name"] for a in doc["animations"]]
