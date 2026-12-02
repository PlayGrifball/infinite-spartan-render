from types import SimpleNamespace

import pytest

import clip_review
import clips


def test_the_frames_looked_at_are_spread_over_the_clip_from_its_first_and_never_its_repeat_of_it():
    assert clip_review.sample(61, 6) == [1, 11, 21, 31, 41, 51]
    assert clip_review.sample(21, 6)[0] == 1 and max(clip_review.sample(21, 6)) < 21
    assert clip_review.sample(4, 6) == [1, 2, 3], "a clip shorter than the count: each frame once"


@pytest.mark.parametrize("bone, part", [
    ("b_r_upperarm", "r"), ("b_l_forearm_fixup", "l"), ("B_L_Hand", "l"), ("b_r_index2", "r"), ("b_l_shoulder_helper4", "l"),
    ("b_r_upperarm_fixup", "armour"), ("b_l_upperarm_fixup", "armour"),
    ("b_spine3", None), ("b_l_thigh", None), ("b_l_clav", None), ("b_head", None), ("handle", None)])
def test_a_bones_skin_is_an_arm_the_shoulder_armour_or_neither(bone, part):
    assert clip_review.part_of(bone) == part


def test_a_face_is_the_part_most_of_its_corners_are():
    parts = ["r", "r", None, None, "l"]
    assert clip_review.face_parts(parts, [(0, 1, 2), (2, 3, 4), (4, 4, 0)]) == ["r", None, "l"]


def mesh(groups, vertices, faces):
    # vertices: per vertex [(group index, weight)]
    return SimpleNamespace(
        vertex_groups=[SimpleNamespace(name=name) for name in groups],
        data=SimpleNamespace(
            vertices=[SimpleNamespace(groups=[SimpleNamespace(group=g, weight=w) for g, w in v]) for v in vertices],
            polygons=[SimpleNamespace(vertices=face, material_index=0) for face in faces],
            materials=["its own"]))


def test_painting_gives_arm_and_armour_faces_their_material_and_leaves_the_rest():
    obj = mesh(["b_spine3", "b_r_forearm", "b_r_upperarm_fixup"],
               [[(0, 1.0)], [(1, 0.9), (0, 0.1)], [(1, 1.0)], [(2, 1.0)], []],
               [(0, 0, 4), (1, 2, 0), (3, 3, 3), (2, 1, 1)])

    painted = clip_review.paint(obj, {"r": "red", "l": "blue", "armour": "green"})

    assert painted == 3
    assert obj.data.materials == ["its own", "red", "green"], "one slot a part, only for the parts it has"
    assert [face.material_index for face in obj.data.polygons] == [0, 1, 2, 1]


def test_a_mesh_with_no_arm_in_it_is_left_alone():
    obj = mesh(["b_spine3"], [[(0, 1.0)]] * 3, [(0, 1, 2)])
    assert clip_review.paint(obj, {"r": "red", "l": "blue", "armour": "green"}) == 0
    assert obj.data.materials == ["its own"]


def test_the_arguments_are_the_model_and_the_clips_all_of_ours_when_none_is_named():
    glb, names = clip_review.arguments(["blender", "-b", "--", "m.glb"])
    assert glb == "m.glb"
    assert names == ["Floss", *clips.CLIPS]
    assert clip_review.arguments(["--", "m.glb", "Dab", "Floss"])[1] == ["Dab", "Floss"]
    assert clip_review.OUT.name == "clip-review" and clip_review.OUT.parent == clip_review.HERE.parent


def test_the_neutral_stance_is_read_with_only_its_track_playing_and_then_the_models_clips_are_dropped():
    class Tracks(list):
        pass

    tracks = Tracks(SimpleNamespace(name=name, mute=False) for name in ("neutral", "stance", "Floss"))
    animation = SimpleNamespace(nla_tracks=tracks, action="something")
    bone = SimpleNamespace(name="b_pelvis", matrix_basis=SimpleNamespace(copy=lambda: "the neutral pelvis"))
    armature = SimpleNamespace(animation_data=animation, pose=SimpleNamespace(bones=[bone]))
    seen = []

    base = clip_review.neutral_base(armature, lambda: seen.append(([t.mute for t in tracks], animation.action)))

    assert seen == [([False, True, True], None)], "frame 1 is shown with only neutral playing and no action"
    assert base == {"b_pelvis": "the neutral pelvis"}
    assert list(tracks) == []


@pytest.mark.parametrize("argv", [["--"], ["--", "m.glb", "Moonwalk"]])
def test_a_missing_model_or_a_clip_that_is_not_ours_stops_it(argv):
    with pytest.raises(SystemExit):
        clip_review.arguments(argv)


def test_every_view_looks_at_the_spartan_from_its_own_side():
    assert set(clip_review.VIEWS) == {"front", "back", "left", "right", "top"}
    assert clip_review.VIEWS["front"][0] > 0 > clip_review.VIEWS["back"][0]
    assert clip_review.VIEWS["left"][1] > 0 > clip_review.VIEWS["right"][1], "the Spartan's own left is +Y"
    assert clip_review.VIEWS["top"][2] > 4


def test_our_own_clips_are_the_floss_and_every_table_each_with_what_keys_it():
    own = clips.own_clips()
    assert list(own) == ["Floss", *clips.CLIPS]
    assert own["Floss"] is None and all(callable(own[name]) for name in clips.CLIPS)
