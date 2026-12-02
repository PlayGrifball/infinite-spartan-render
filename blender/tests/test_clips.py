import math

import pytest

import clips
import floss
from fake_skeleton import FakeSkeleton
from vecmath import length, q_angle, q_axis_angle, q_rotate, sub


@pytest.fixture(scope="module")
def keyed():
    made = {}
    for name in clips.CLIPS:
        skeleton = FakeSkeleton()
        clips.keyer(name)(skeleton)
        made[name] = skeleton
    return made


def at(keyed, name, frame, bone):
    return keyed[name].keys[frame][1][bone]


def hand_from_shoulder(keyed, name, frame, arm):
    return sub(at(keyed, name, frame, f"b_{arm}_hand")[1], at(keyed, name, frame, f"b_{arm}_upperarm")[1])


def test_every_pose_says_where_everything_is_and_every_clip_starts_at_frame_0_and_loops():
    for name, keys in clips.CLIPS.items():
        frames = [frame for frame, _ in keys]
        assert frames[0] == 0 and frames == sorted(set(frames)), name
        assert all(set(pose) == set(clips.REST) for _, pose in keys), name
        assert keys[0][1] == keys[-1][1], f"{name} ends as it starts"


def test_a_pose_between_two_keys_is_eased_from_one_to_the_other():
    keys = [(0, clips.REST), (10, clips.pose(hips=(0.2, 0.0)))]

    assert clips.pose_at(keys, 0) == clips.REST
    assert clips.pose_at(keys, 10)["hips"] == (0.2, 0.0)
    assert clips.pose_at(keys, 5)["hips"][0] == pytest.approx(0.1)
    assert clips.pose_at(keys, 2)["hips"][0] < 0.04, "slow out of a key, not a straight line"
    assert clips.pose_at(keys, 5)["r"] == clips.REST["r"], "what neither key changes stays"


def test_every_clip_keys_each_of_its_frames_for_every_bone_and_ends_where_it_starts(keyed):
    for name, skeleton in keyed.items():
        last = clips.CLIPS[name][-1][0]
        assert [frame for frame, _ in skeleton.keys] == list(range(1, last + 2)), name
        for bone in skeleton.pose:
            assert at(keyed, name, 0, bone)[1] == pytest.approx(at(keyed, name, last, bone)[1], abs=1e-9), f"{name} {bone}"


def test_in_every_clip_the_ankles_stay_put_and_the_limbs_keep_their_lengths(keyed):
    for name, skeleton in keyed.items():
        for frame in range(len(skeleton.keys)):
            for s in "lr":
                assert at(keyed, name, frame, f"b_{s}_foot")[1] == pytest.approx(at(keyed, name, 0, f"b_{s}_foot")[1], abs=1e-6)
                shoulder, elbow, hand = (at(keyed, name, frame, f"b_{s}_{bone}")[1] for bone in ("upperarm", "forearm", "hand"))
                assert length(sub(elbow, shoulder)) == pytest.approx(0.3, abs=1e-6), f"{name} frame {frame}"
                assert length(sub(hand, elbow)) == pytest.approx(0.25, abs=1e-6), f"{name} frame {frame}"


def test_at_rest_the_arms_hang_and_the_body_is_upright(keyed):
    for s, side in (("l", 1), ("r", -1)):
        reach = hand_from_shoulder(keyed, "Salute", 0, s)
        assert reach[2] < -0.4 and reach[1] * side > 0
    assert q_angle(at(keyed, "Salute", 0, "b_spine1")[0]) == 0
    standing = FakeSkeleton().world("b_pelvis")[1]
    assert at(keyed, "Salute", 0, "b_pelvis")[1] == pytest.approx((standing[0], standing[1], standing[2] - clips.REST["hips"][1]))


def test_a_hand_goes_where_its_pose_puts_it_from_the_middle_of_the_shoulders(keyed):
    chest = (0.0, 0.0, 1.5 - clips.REST["hips"][1])  # the stand-in's shoulders: y -0.22 and 0.22, z 1.5, less the dip
    target = tuple(c + o for c, o in zip(chest, clips.SALUTE_POSE["r"]))
    assert at(keyed, "Salute", 30, "b_r_hand")[1] == pytest.approx(target, abs=1e-6)


def test_the_elbow_bends_the_way_the_pose_says(keyed):
    shoulder, elbow, hand = (at(keyed, "Salute", 30, f"b_r_{bone}")[1] for bone in ("upperarm", "forearm", "hand"))
    middle = tuple((a + b) / 2 for a, b in zip(shoulder, hand))
    assert elbow[1] < middle[1] - 0.05, "out to the right"


def test_the_salute_brings_the_right_hand_up_by_the_head_holds_it_and_puts_it_back(keyed):
    assert hand_from_shoulder(keyed, "Salute", 6, "r")[2] < -0.4, "still at rest"
    for frame in (12, 30, 60):
        reach = hand_from_shoulder(keyed, "Salute", frame, "r")
        assert reach[2] > 0.25 and reach[0] > 0.1, f"frame {frame}"
        assert hand_from_shoulder(keyed, "Salute", frame, "l")[2] < -0.4, "the left arm stays down"
    assert hand_from_shoulder(keyed, "Salute", 68, "r")[2] < -0.4


def test_the_dab_throws_the_left_arm_up_and_out_and_bows_the_head_into_the_right_arm(keyed):
    left, right = (hand_from_shoulder(keyed, "Dab", 30, s) for s in "lr")
    assert left[1] > 0.3 and left[2] > 0.2, "left arm up and out to the left"
    assert at(keyed, "Dab", 30, "b_r_hand")[1][1] > 0, "the right hand is across the body, on the left"
    assert right[2] > 0.2
    assert q_rotate(at(keyed, "Dab", 30, "b_head")[0], (1.0, 0.0, 0.0))[2] < -0.3, "the head is bowed"
    assert q_angle(at(keyed, "Dab", 30, "b_l_index2")[0]) > q_angle(at(keyed, "Dab", 0, "b_l_index2")[0]) + 0.2, "fists"
    assert at(keyed, "Dab", 30, "b_pelvis")[1][1] < 0 and at(keyed, "Dab", 30, "b_pelvis")[1][2] < 1.2, "hips away and down"


def test_the_wave_holds_the_right_hand_up_and_swings_it_from_side_to_side(keyed):
    sides = [at(keyed, "Wave", frame, "b_r_hand")[1][1] for frame in range(49)]
    assert all(hand_from_shoulder(keyed, "Wave", frame, "r")[2] > 0.3 for frame in range(49))
    assert max(sides) - min(sides) > 0.2
    assert sides[0] == pytest.approx(sides[12]) and sides[6] == pytest.approx(sides[18]), "to and fro"
    assert sides[6] > sides[0], "in towards the head, then out again"


def test_the_flex_holds_both_fists_up_beside_the_head_and_leans_to_each_side_in_turn(keyed):
    for frame in (0, 12, 40, 72):
        for s, side in (("l", 1), ("r", -1)):
            reach = hand_from_shoulder(keyed, "Flex", frame, s)
            assert reach[2] > 0.15 and reach[1] * side > 0, f"frame {frame}, arm {s}"
    assert q_rotate(at(keyed, "Flex", 40, "b_spine1")[0], (0.0, 0.0, 1.0))[1] > 0.1, "leaning left"
    assert q_rotate(at(keyed, "Flex", 72, "b_spine1")[0], (0.0, 0.0, 1.0))[1] < -0.1, "then right"
    assert q_angle(at(keyed, "Flex", 0, "b_spine1")[0]) == 0


def test_the_nod_bows_the_head_twice_and_leaves_the_arms_hanging(keyed):
    forward = [q_rotate(at(keyed, "Nod", frame, "b_head")[0], (1.0, 0.0, 0.0))[2] for frame in range(31)]
    assert forward[0] == pytest.approx(0) and forward[15] == pytest.approx(0)
    assert forward[7] < -0.25 and forward[22] < -0.25
    assert all(hand_from_shoulder(keyed, "Nod", frame, "r")[2] < -0.4 for frame in range(31))


def test_the_clap_brings_the_hands_together_in_front_of_the_chest_and_apart_again(keyed):
    def gap(frame):
        return length(sub(at(keyed, "Clap", frame, "b_l_hand")[1], at(keyed, "Clap", frame, "b_r_hand")[1]))

    assert gap(5) < 0.12 and gap(15) < 0.12
    assert gap(0) > 0.3 and gap(10) > 0.3
    assert all(at(keyed, "Clap", frame, f"b_{s}_hand")[1][0] > 0.3 for frame in range(21) for s in "lr"), "in front"


def test_impatient_crosses_the_arms_and_taps_the_right_foot_only(keyed):
    for frame in (0, 5, 20):
        left, right = at(keyed, "Impatient", frame, "b_l_hand")[1], at(keyed, "Impatient", frame, "b_r_hand")[1]
        assert left[1] < 0 < right[1], "each hand on the other side of the body"
        assert left[0] > 0.2 and right[0] > 0.2, "in front of the chest"
    toes = [q_rotate(at(keyed, "Impatient", frame, "b_r_foot")[0], (1.0, 0.0, 0.0))[2] for frame in range(41)]
    assert [toes[frame] > 0.2 for frame in (5, 15, 25, 35)] == [True] * 4, "toes up"
    assert [toes[frame] == pytest.approx(0, abs=1e-9) for frame in (0, 10, 20, 30, 40)] == [True] * 5, "and down"
    assert all(q_angle(at(keyed, "Impatient", frame, "b_l_foot")[0]) == pytest.approx(0, abs=1e-6) for frame in range(41))


def test_a_forearm_can_be_rolled_about_its_own_length_carrying_the_hand():
    plain, rolled = FakeSkeleton(), FakeSkeleton()
    ankles = floss.plant_feet(plain)
    clips.apply_pose(plain, clips.SALUTE_POSE, ankles)
    clips.apply_pose(rolled, {**clips.SALUTE_POSE, "r_roll": (90.0,)}, ankles)

    assert rolled.world("b_r_hand")[1] == pytest.approx(plain.world("b_r_hand")[1], abs=1e-6), "the hand stays put"
    assert q_angle(q_axis_angle((1.0, 0.0, 0.0), 0.0)) == 0
    turned = floss.q_mul(rolled.world("b_r_hand")[0], floss.q_conj(plain.world("b_r_hand")[0]))
    assert q_angle(turned) == pytest.approx(math.radians(90), abs=1e-6)


def test_a_skeleton_with_no_head_is_posed_all_the_same():
    skeleton = FakeSkeleton()
    del skeleton.pose["b_head"], skeleton.parent["b_head"]

    clips.key_clip(skeleton, clips.CLIPS["Nod"])

    assert len(skeleton.keys) == 31


def test_a_limb_bends_towards_the_side_it_is_told_and_straightens_for_an_end_out_of_reach():
    elbow = floss.bend_for((0.0, 0.0, 1.0), (0.0, 0.0, 0.6), (0.3, 0.3), (0.0, -1.0, 0.0))
    assert elbow[1] < -0.2 and elbow[2] == pytest.approx(0.8)
    straight = floss.bend_for((0.0, 0.0, 1.0), (0.0, 0.0, -1.0), (0.3, 0.3), (0.0, -1.0, 0.0))
    assert straight[2] == pytest.approx(0.7, abs=0.01)


def test_fingers_curl_by_the_amount_asked():
    half, full = FakeSkeleton(), FakeSkeleton()
    floss.make_fists(half, "l", "b_l_hand", 0.5)
    floss.make_fists(full, "l", "b_l_hand")
    assert q_angle(half.world("b_l_index1")[0]) == pytest.approx(q_angle(full.world("b_l_index1")[0]) / 2)


def test_make_keys_with_the_clip_it_is_given(monkeypatch):
    import sys
    from types import SimpleNamespace

    from test_floss import FakeBone, FakePose

    animation = SimpleNamespace(nla_tracks=[], action=None)
    armature = SimpleNamespace(pose=SimpleNamespace(bones=[FakeBone("B_Pelvis")]), animation_data_create=lambda: animation)
    bpy = SimpleNamespace(data=SimpleNamespace(objects=[armature], actions=SimpleNamespace(new=lambda name: name)), context=SimpleNamespace(view_layer=SimpleNamespace(update=lambda: None)))
    monkeypatch.setitem(sys.modules, "bpy", bpy)
    monkeypatch.setattr(floss, "MathutilsPose", FakePose)
    asked = []

    assert floss.make(armature, {}, "Dab", asked.append) == "Dab"
    assert len(asked) == 1 and asked[0].action == "Dab"


def test_the_fingers_start_from_an_open_hand_not_from_the_neutral_stances_fists():
    assert clips.is_held("b_l_upperarm") and clips.is_held("b_r_hand") and clips.is_held("b_l_shoulder_helper2")
    assert not clips.is_held("b_l_index1") and not clips.is_held("b_r_thumb3") and not clips.is_held("b_pelvis")


def test_a_hand_is_open_for_a_salute_a_wave_and_a_clap_relaxed_at_rest_and_a_fist_for_a_dab_and_a_flex(keyed):
    def bent(name, frame, arm="r"):
        # How far a finger joint is turned against its hand
        finger, hand = at(keyed, name, frame, f"b_{arm}_index2")[0], at(keyed, name, frame, f"b_{arm}_hand")[0]
        return q_angle(floss.q_mul(finger, floss.q_conj(hand)))

    for name, frame in (("Salute", 30), ("Wave", 0), ("Clap", 5)):
        assert bent(name, frame) == pytest.approx(0, abs=1e-6), f"{name}: open"
    assert 0.1 < bent("Salute", 0) < bent("Dab", 30), "relaxed at rest, less than a fist"
    assert bent("Flex", 0) == pytest.approx(bent("Dab", 30)) and bent("Flex", 0, "l") > 0.5
    assert bent("Salute", 30, "l") == pytest.approx(bent("Salute", 0, "l")), "the other hand stays relaxed"


def test_the_claps_forearms_are_turned_so_the_palms_face_each_other(keyed):
    for s, way in (("l", 1), ("r", -1)):
        assert clips.CLAP_TOGETHER[f"{s}_roll"] == (90.0 * way,)
    plain = FakeSkeleton()
    clips.apply_pose(plain, {**clips.CLAP_TOGETHER, "l_roll": (0.0,), "r_roll": (0.0,)}, floss.plant_feet(FakeSkeleton()))
    turned = floss.q_mul(at(keyed, "Clap", 5, "b_l_hand")[0], floss.q_conj(plain.world("b_l_hand")[0]))
    assert q_angle(turned) == pytest.approx(math.radians(90), abs=1e-6)
