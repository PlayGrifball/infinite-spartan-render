import json
import math

import pytest

import gameplay
import playerclips
from test_gameplay import BONES, REST, clip, clip_bytes, moved, parse, running, sample_data, turned
from vecmath import q_axis_angle


def run_main(tmp_path, job, data):
    (tmp_path / "job.json").write_text(json.dumps(job))
    out = tmp_path / "out.glb"
    playerclips.main(["blender", "-b", "--python", "playerclips.py", "--", str(tmp_path / "job.json"), str(out)], data=data)
    return out


def test_a_weapons_file_has_what_gameplay_gives_and_then_the_settling_the_slow_paces_and_the_aims():
    plain, clips = gameplay.clip_names("hammer"), playerclips.clip_names("hammer")
    names = [name for name, _, _ in clips]

    assert clips[:len(plain)] == plain
    assert len(names) == len(set(names)) == len(plain) + 16
    assert ("combat:hammer:idle_reset", "base", False) in clips
    assert ("combat:hammer:locomote_walkslow_backright", "base", True) in clips
    assert ("combat:hammer:aim_locomote_run_left_up", "overlay", False) in clips


def test_the_script_writes_a_weapons_file_and_says_what_was_missing(tmp_path, capsys):
    data = sample_data(tmp_path / "data")
    folder = data / "anims" / "spartan_armor" / "overlay"
    folder.mkdir()
    (folder / f"anim_{gameplay.clip_id('combat:hammer:aim_still_up')}_13262.ekuranim").write_bytes(clip_bytes([aiming(0, 0, 10)], aiming(0, 0, 0), AIMED))

    doc, _ = parse(run_main(tmp_path, {"WeaponClass": "hammer", "Crouch": False}, data).read_bytes())

    found = {animation["name"]: animation["extras"]["layer"] for animation in doc["animations"]}
    assert found == {"combat:hammer:idle": "base", "combat:hammer:locomote_run_front": "base", "combat:hammer:ready": "replacement", "combat:hammer:aim_still_up": "overlay"}
    said = capsys.readouterr().out.splitlines()
    assert json.loads(said[0].removeprefix("ISR_MISSING_CLIPS ")) == doc["scenes"][0]["extras"]["missing"]
    assert said[1].startswith("ISR_PHASE export ")


def test_the_script_makes_the_first_person_file_as_gameplay_does(tmp_path, monkeypatch):
    monkeypatch.setattr(playerclips.firstperson, "build", lambda data, weapon_class: (weapon_class.encode(), ["a"]))

    assert run_main(tmp_path, {"WeaponClass": "ball", "FirstPerson": True}, tmp_path).read_bytes() == b"ball"


def test_the_script_refuses_what_it_does_not_know_and_stops_without_clips(tmp_path):
    with pytest.raises(SystemExit, match="No such weapon class: rifle"):
        run_main(tmp_path, {"WeaponClass": "rifle"}, tmp_path)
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
    found = playerclips.overlay("aim", an_overlay([aiming(-55, 45, 10), aiming(0, 0, 0), aiming(55, -90, -20, 0.02)]))

    assert found.frames == [0, 1, 2]
    assert set(found.tracks) == {("b_spine1", "rotation"), ("b_pelvis", "translation")}
    for key, angle in zip(found.tracks["b_spine1", "rotation"], (10, 0, -20)):
        assert key == pytest.approx(q_axis_angle((1.0, 0.0, 0.0), math.radians(angle)), abs=1e-5)
    assert found.tracks["b_pelvis", "translation"][2] == pytest.approx((0.0, 0.0, 0.02), abs=1e-6)
    assert found.extras["layer"] == "overlay"
    assert found.extras["aims"] == [[-55.0, 45.0], [0.0, 0.0], [55.0, -90.0]]


def test_an_overlays_turns_are_written_the_short_way_round():
    flipped = [tuple([*bone[0:3], *(-x for x in bone[3:7]), bone[7]]) for bone in aiming(0, 0, 10)]

    found = playerclips.overlay("aim", an_overlay([flipped, aiming(0, 0, 20)]))

    assert all(key[0] > 0.9 for key in found.tracks["b_spine1", "rotation"])


def test_an_overlay_without_the_aim_bones_says_no_directions():
    found = playerclips.overlay("lean", clip([[*REST[:2], turned(REST[2], (1.0, 0.0, 0.0), 5), *REST[3:]]], REST))

    assert "aims" not in found.extras


def test_a_death_ends_where_the_ragdoll_takes_over_and_keeps_its_travel():
    found = playerclips.death("death:soft:front:gut", clip(running(9, 0.1)), 4, 2, clip([REST], REST))

    assert found.frames[-1] == 4
    assert found.tracks["b_pedestal", "translation"][-1] == pytest.approx((0.4, 0.0, 0.0), abs=1e-6)
    assert found.extras["travels"] is True
    assert (found.extras["duration"], found.extras["ragdoll"], found.extras["drops"]) == (0.1333, 0.1333, 0.0667)
    assert ("b_pelvis", "rotation") not in found.tracks


def test_a_death_holds_a_bone_that_stays_out_of_its_rest_pose_with_one_key():
    bent = [[*REST[:3], turned(REST[3], (0.0, 1.0, 0.0), 30), REST[4]] for _ in range(6)]

    found = playerclips.death("death:soft:front:gut", clip(bent), 5, 1, clip([REST], REST))

    assert len(found.tracks["b_l_thigh", "rotation"]) == 1


def shared_data(data, deaths=1):
    folder = data / "anims" / "spartan_armor"
    for layer in ("base", "overlay"):
        (folder / layer).mkdir(parents=True)
    for number, *_ in list(playerclips.DEATHS.values())[:deaths]:
        (folder / "base" / f"anim_{number}_13262.ekuranim").write_bytes(clip_bytes(running(80)))
    lean = [[*REST[:2], turned(REST[2], (1.0, 0.0, 0.0), 5), *REST[3:]]]
    (folder / "overlay" / f"anim_{playerclips.LEANS['lean:any']}_13262.ekuranim").write_bytes(clip_bytes(lean, REST))
    (data / playerclips.RAGDOLL).write_text(json.dumps({"bodies": [{"bone": "b_pelvis"}]}))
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
    (data / playerclips.RAGDOLL).unlink()

    built, missing = playerclips.build_shared(data)

    assert missing[-1] == "ragdoll"
    assert "ragdoll" not in parse(built)[0]["scenes"][0]["extras"]


def test_the_shared_file_needs_a_rest_pose_and_is_no_first_person_class(tmp_path):
    with pytest.raises(SystemExit, match="no shared clips"):
        run_main(tmp_path, {"WeaponClass": "shared"}, tmp_path)
    with pytest.raises(SystemExit, match="No such weapon class: shared"):
        run_main(tmp_path, {"WeaponClass": "shared", "FirstPerson": True}, tmp_path)
