import math

import pytest

import floss

ENDS = range(len(floss.ENDS))


def test_the_arms_swing_from_side_to_side_and_the_loop_closes():
    starts = [floss.across_at(i * floss.SWING) for i in ENDS]

    assert starts == pytest.approx([side for side, _ in floss.ENDS]), "each swing ends where the next one starts"
    assert starts == pytest.approx([1, -1, 1, -1, 1, -1]), "from side to side"
    assert floss.across_at(floss.FRAMES) == pytest.approx(floss.across_at(0)), "the last frame is the first"
    assert floss.across_at(floss.SWING / 2) == pytest.approx(0, abs=1e-9), "through the middle at the centre"


def test_the_arms_snap_through_the_middle_and_stay_out_at_the_ends():
    # Against a plain cosine: further out a quarter of a swing in, and across the middle in a bigger step
    quarter = floss.SWING / 4
    assert floss.across_at(quarter) > math.cos(math.pi / 4)
    assert floss.across_at(quarter) - floss.across_at(3 * quarter) > 2 * math.cos(math.pi / 4)


def test_the_hips_pass_between_the_arms_on_every_third_swing_one_side_then_the_other():
    assert [behind for _, behind in floss.ENDS] == [None, "l", None, None, "r", None]


def test_the_arm_behind_is_the_one_from_the_far_side_sweeping_across_the_back():
    for side, arm in floss.ENDS:
        assert arm is None or side == (-1 if arm == "l" else 1)


def test_at_each_end_only_the_arm_the_end_names_is_behind():
    for end, (_, arm) in enumerate(floss.ENDS):
        right, left = floss.depths_at(end * floss.SWING)
        assert right == pytest.approx(-1.0 if arm == "r" else 1.0), f"end {end}"
        assert left == pytest.approx(-1.0 if arm == "l" else 1.0), f"end {end}"


def test_the_arms_are_never_both_behind_and_the_depths_loop():
    assert all(max(floss.depths_at(frame)) == pytest.approx(1.0) for frame in range(floss.FRAMES))
    assert floss.depths_at(floss.FRAMES) == pytest.approx(floss.depths_at(0))


def test_an_arm_goes_behind_round_its_own_hip_and_is_behind_all_the_way_across_the_back():
    assert floss.depth_of(1.0) == 1 and floss.depth_of(floss.SWITCH) == 1, "out on its own side: in front"
    assert floss.depth_of(0.0) == -1 and floss.depth_of(-1.0) == -1, "level with its hip, and across the body: behind"
    assert floss.depth_of(floss.SWITCH / 2) == pytest.approx(0), "half way round, beside its hip"
    # Into the end that has the left arm behind, and out of it again, the same way
    into = [floss.depths_at(frame)[1] for frame in range(floss.SWING + 1)]
    out = [floss.depths_at(frame)[1] for frame in range(floss.SWING, 2 * floss.SWING + 1)]
    assert into == sorted(into, reverse=True) and out == sorted(out)
    assert into[0] == 1 and into[-1] == pytest.approx(-1) and out[-1] == 1


def test_in_front_both_arms_point_to_the_side_of_the_swing_the_one_across_the_body_further_over_and_forward():
    for side in (1, -1):
        own, cross = ("l", "r") if side == 1 else ("r", "l")
        near, far = floss.arm_direction(own, side, 1.0), floss.arm_direction(cross, side, 1.0)
        assert near[1] * side > 0.4 and far[1] * side > 0.5, "both to that side"
        assert far[1] * side > near[1] * side, "the far shoulder's arm tilts further, to end beside the other"
        assert far[0] > near[0] > 0.1, "both forward of the body, the one across it more, to clear the chest"
        assert near[2] < -0.5 and far[2] < -0.4, "down, not held out level"


def test_the_arms_pass_the_middle_hanging_apart_each_out_on_its_own_side():
    left, right = floss.arm_direction("l", 0.0, 1.0), floss.arm_direction("r", 0.0, 1.0)
    assert left[1] > 0.15 and right[1] < -0.15
    assert left[1] == pytest.approx(-right[1]) and left[0] == pytest.approx(right[0])


def test_an_arm_behind_points_back_and_across_to_the_far_side_and_beside_its_hip_neither_way():
    behind = floss.arm_direction("l", -1.0, -1.0)
    assert behind[0] < -0.3 and behind[1] < -0.4 and behind[2] < -0.4, "back, across to the right, down"
    hanging = floss.arm_direction("l", 0.0, -1.0)
    assert behind[0] / -behind[2] < hanging[0] / -hanging[2] < 0, "angled further back across the back than beside its own hip"
    beside = floss.arm_direction("l", floss.SWITCH / 2, 0.0)
    assert abs(beside[0]) < 0.1 and beside[1] > 0.2, "level with the body only while out to its own side"
    assert all(math.sqrt(sum(c * c for c in d)) == pytest.approx(1) for d in (behind, beside))


# The motion against a stand-in skeleton: where the bones are in each keyed frame
from fake_skeleton import FakeSkeleton  # noqa: E402
from vecmath import dot, length, q_angle, q_axis_angle, q_conj, q_mul, q_rotate, sub, unit  # noqa: E402


@pytest.fixture(scope="module")
def keyed():
    skeleton = FakeSkeleton()
    floss.key_floss(skeleton)
    return skeleton


def at(keyed, frame, bone):
    # The pose of a bone in a frame, counting from 0
    return keyed.keys[frame][1][bone]


def test_every_frame_of_the_loop_is_keyed_for_every_bone_and_the_last_is_the_first(keyed):
    frames = [frame for frame, _ in keyed.keys]

    assert frames == list(range(1, floss.FRAMES + 2))
    assert all(len(pose) == len(keyed.pose) for _, pose in keyed.keys)
    for bone in keyed.pose:
        assert at(keyed, 0, bone)[1] == pytest.approx(at(keyed, floss.FRAMES, bone)[1], abs=1e-9)
        assert q_angle(q_mul(at(keyed, 0, bone)[0], q_conj(at(keyed, floss.FRAMES, bone)[0]))) == pytest.approx(0, abs=1e-6)


def test_the_neutral_pose_is_kept_for_the_arms_and_hands_only(keyed):
    kept = keyed.resets[0]

    assert "b_l_upperarm" in kept and "b_r_index2" in kept and "b_l_upperarm_fixup" in kept
    assert "b_pelvis" not in kept and "b_l_thigh" not in kept and "b_l_foot" not in kept


def test_the_feet_stay_where_they_were_put_and_flat(keyed):
    start = FakeSkeleton()
    for s, side in (("l", 1), ("r", -1)):
        wanted = start.world(f"b_{s}_foot")[1]
        wanted = (wanted[0], wanted[1] + side * floss.STANCE, wanted[2])
        for frame in range(floss.FRAMES + 1):
            q, position = at(keyed, frame, f"b_{s}_foot")
            assert position == pytest.approx(wanted, abs=1e-6), f"foot {s} in frame {frame}"
            assert q_angle(q) == pytest.approx(0, abs=1e-6), "flat, as the rig's rest pose has them"


def test_the_legs_keep_their_lengths(keyed):
    for frame in range(floss.FRAMES + 1):
        for s in "lr":
            hip, knee, ankle = (at(keyed, frame, f"b_{s}_{bone}")[1] for bone in ("thigh", "calf", "foot"))
            assert length(sub(knee, hip)) == pytest.approx(0.5, abs=1e-6)
            assert length(sub(ankle, knee)) == pytest.approx(0.5, abs=1e-6)


def test_the_arms_are_straight_and_keep_their_lengths(keyed):
    for frame in range(floss.FRAMES + 1):
        for s in "lr":
            shoulder, elbow, hand = (at(keyed, frame, f"b_{s}_{bone}")[1] for bone in ("upperarm", "forearm", "hand"))
            assert dot(unit(sub(elbow, shoulder)), unit(sub(hand, elbow))) == pytest.approx(1, abs=1e-6)
            assert length(sub(elbow, shoulder)) == pytest.approx(0.3, abs=1e-6)
            assert length(sub(hand, elbow)) == pytest.approx(0.25, abs=1e-6)

def test_the_hips_go_the_other_way_to_the_arms_at_the_end_of_a_swing(keyed):
    for end, (side, _) in enumerate(floss.ENDS):
        hips = at(keyed, end * floss.SWING, "b_pelvis")[1][1]
        assert hips * side < -0.1, f"at end {end}"


def test_the_hips_sit_lower_than_standing(keyed):
    assert all(at(keyed, frame, "b_pelvis")[1][2] < 1.2 - floss.DIP + 1e-9 for frame in range(floss.FRAMES + 1))


def from_hips(keyed, frame, bone):
    return sub(at(keyed, frame, bone)[1], at(keyed, frame, "b_pelvis")[1])


def from_shoulder(keyed, frame, arm):
    return sub(at(keyed, frame, f"b_{arm}_hand")[1], at(keyed, frame, f"b_{arm}_upperarm")[1])


def test_at_each_end_both_arms_point_to_the_side_of_the_swing_as_a_pair(keyed):
    # Seen from the front or from behind: both straight arms out to the same side
    for end, (side, _) in enumerate(floss.ENDS):
        for arm in "rl":
            assert from_shoulder(keyed, end * floss.SWING, arm)[1] * side > 0.2, f"end {end}, arm {arm}"


def test_at_each_end_an_arm_is_behind_its_shoulder_only_where_the_end_says(keyed):
    # Seen from the side: the hips are between the arms on the ends that name an arm, and behind both on the others
    for end, (_, behind) in enumerate(floss.ENDS):
        for arm in "rl":
            forward = from_shoulder(keyed, end * floss.SWING, arm)[0]
            assert (forward < -0.1) if arm == behind else (forward > 0.1), f"end {end}, arm {arm}"


def test_an_arm_is_level_with_its_shoulder_front_to_back_only_while_out_on_its_own_side(keyed):
    # Never through the body: it goes behind, and comes back, round its own hip
    for frame in range(floss.FRAMES + 1):
        for arm, side in (("l", 1), ("r", -1)):
            reach = from_shoulder(keyed, frame, arm)
            assert abs(reach[0]) > 0.05 or reach[1] * side > 0.05, f"frame {frame}, arm {arm}"


def test_the_arms_pass_the_middle_of_a_swing_each_on_its_own_side(keyed):
    for swing in ENDS:
        frame = swing * floss.SWING + floss.SWING // 2
        assert from_shoulder(keyed, frame, "l")[1] > 0.05 and from_shoulder(keyed, frame, "r")[1] < -0.05


def test_the_fists_stay_about_level_with_the_hips(keyed):
    # Arms hanging down and across, not held out at the chest
    for frame in range(floss.FRAMES + 1):
        for arm in "rl":
            hand, shoulder = (from_hips(keyed, frame, f"b_{arm}_{bone}") for bone in ("hand", "upperarm"))
            assert hand[2] < shoulder[2] - 0.2, f"frame {frame}, arm {arm}"


def test_the_fingers_are_curled_into_fists(keyed):
    for bone in ("b_l_index2", "b_r_middle3", "b_l_pinky1", "b_r_thumb2"):
        assert q_angle(at(keyed, 5, bone)[0]) > 0.1, bone


def test_the_shoulder_armour_goes_with_its_arm_and_is_rolled_about_it_only_across_the_back(keyed):
    def apart(frame, arm):
        return q_mul(at(keyed, frame, f"b_{arm}_upperarm_fixup")[0], q_conj(at(keyed, frame, f"b_{arm}_upperarm")[0]))

    assert q_angle(apart(0, "l")) == pytest.approx(0, abs=1e-6) and q_angle(apart(0, "r")) == pytest.approx(0, abs=1e-6), "both in front"
    # The left arm is across the back at the end of the first swing: its armour is rolled about the arm's own length
    rolled = apart(floss.SWING, "l")
    assert q_angle(rolled) == pytest.approx(math.radians(floss.PAD_ROLL_BEHIND), abs=1e-6)
    arm = unit(sub(at(keyed, floss.SWING, "b_l_hand")[1], at(keyed, floss.SWING, "b_l_upperarm")[1]))
    assert abs(dot(unit(rolled[1:]), arm)) == pytest.approx(1, abs=1e-6)
    assert q_angle(apart(floss.SWING, "r")) == pytest.approx(0, abs=1e-6)
    # Mirrored for the right arm, the other way round
    mirrored = apart(4 * floss.SWING, "r")
    assert q_angle(mirrored) == pytest.approx(math.radians(floss.PAD_ROLL_BEHIND), abs=1e-6)


def test_the_chest_turns_towards_the_arms_in_front_and_stays_turned_that_way_while_one_goes_across_the_back():
    # Left for the three swings that start with the arms to the left, then right for the mirrored three
    assert [floss.end_twist(end) for end in ENDS] == [1, 1, 1, -1, -1, -1]
    assert floss.end_twist(len(floss.ENDS)) == floss.end_twist(0), "round the loop"
    assert [floss.twist_at(end * floss.SWING) for end in ENDS] == pytest.approx([1, 1, 1, -1, -1, -1])
    assert floss.twist_at(floss.SWING / 2) == pytest.approx(1), "held between two ends turned the same way"
    assert floss.twist_at(2.5 * floss.SWING) == pytest.approx(0), "half way as it turns over"
    assert floss.twist_at(floss.FRAMES) == pytest.approx(floss.twist_at(0))


def test_the_chest_leans_the_arms_way_and_turns_as_the_end_says_and_the_head_stays_out_of_most_of_it(keyed):
    for end, (side, _) in enumerate(floss.ENDS):
        frame = end * floss.SWING
        chest, head_ = at(keyed, frame, "b_spine1")[0], at(keyed, frame, "b_head")[0]
        assert (at(keyed, frame, "b_head")[1][1] - at(keyed, frame, "b_spine1")[1][1]) * side > 0, "leaning the arms' way"
        assert q_rotate(chest, (1.0, 0.0, 0.0))[1] * floss.end_twist(end) > 0.3, "turned as the end says"
        assert q_angle(chest) > 0.2 and q_angle(head_) < q_angle(chest) * 0.4


def test_the_shoulders_twist_bones_take_back_out_the_upper_arms_turn_about_its_own_length():
    skeleton = FakeSkeleton()
    skeleton.turn("b_l_upperarm", q_axis_angle((0.0, 1.0, 0.0), math.radians(40)))

    floss.untwist_shoulder(skeleton, "l")

    assert q_angle(skeleton.world("b_l_shoulder_helper1")[0]) == pytest.approx(0, abs=1e-6), "all of it at the shoulder"
    assert q_angle(skeleton.world("b_l_shoulder_helper4")[0]) == pytest.approx(math.radians(30)), "a quarter towards the elbow"
    assert q_angle(skeleton.world("b_r_shoulder_helper1")[0]) == 0, "the other arm's are left alone"


def test_a_swing_with_no_twist_carries_the_twist_bones_along_and_a_missing_collar_bone_leaves_them():
    swing = q_axis_angle((1.0, 0.0, 0.0), math.radians(30))
    skeleton = FakeSkeleton()
    skeleton.turn("b_l_upperarm", swing)
    floss.untwist_shoulder(skeleton, "l")
    assert skeleton.world("b_l_shoulder_helper4")[0] == pytest.approx(swing)
    assert floss.twist_of(skeleton, "b_l_upperarm", "b_l_clav") == pytest.approx(0, abs=1e-9)

    bare = FakeSkeleton()
    del bare.pose["b_l_clav"]
    bare.pose["b_l_shoulder_helper1"] = (swing, bare.pose["b_l_shoulder_helper1"][1])
    floss.untwist_shoulder(bare, "l")
    assert bare.world("b_l_shoulder_helper1")[0] == swing


def test_a_skeleton_with_no_head_is_keyed_all_the_same():
    skeleton = FakeSkeleton()
    del skeleton.rest["b_head"], skeleton.pose["b_head"], skeleton.parent["b_head"]

    floss.key_floss(skeleton)

    assert len(skeleton.keys) == floss.FRAMES + 1 and not skeleton.has("b_head")


def test_a_bone_the_skeleton_lacks_is_left_alone():
    skeleton = FakeSkeleton()
    del skeleton.pose["b_l_upperarm_fixup"], skeleton.parent["b_l_upperarm_fixup"]
    floss.swing_arm(skeleton, "l", 1.0, 1.0)
    assert not skeleton.has("b_l_upperarm_fixup")


def test_the_end_of_the_leg_is_taken_as_far_as_it_reaches_when_the_ankle_is_out_of_reach():
    knee = floss.knee_for((0.0, 0.0, 1.0), (0.0, 0.0, -1.0), 0.5, 0.5)
    assert knee[2] == pytest.approx(0.5, abs=0.01), "the leg is straightened towards it, the knee half way"
    assert knee[0] >= 0, "and the knee still bends forward"


def test_a_finger_joint_with_no_neighbours_is_left_alone():
    skeleton = FakeSkeleton()
    for name in ("b_l_index2", "b_l_index3"):
        del skeleton.pose[name], skeleton.parent[name]

    floss.curl_joint(skeleton, "b_l_index1", "b_l_index2", "b_l_index0", (0.0, -1.0, 0.0), 45)

    assert skeleton.world("b_l_index1") == FakeSkeleton().world("b_l_index1")


# The Blender end: pose bones through a pose that says where they are, and make()
import sys  # noqa: E402
from types import SimpleNamespace  # noqa: E402

from vecmath import IDENTITY  # noqa: E402


class Quat:
    # A bone's rotation_quaternion
    def __init__(self, values):
        self.values = list(values)

    def copy(self):
        return Quat(self.values)

    def dot(self, other):
        return sum(a * b for a, b in zip(self.values, other.values))

    def negate(self):
        self.values = [-x for x in self.values]


class FakePose:
    # Where each bone is, by name; records what was placed
    def __init__(self, armature=None):
        self.where = {}
        self.placed = []

    def world(self, bone):
        return self.where.get(bone.name, (IDENTITY, (0.0, 0.0, 0.0)))

    def rest_rotation(self, bone):
        return (0.5, 0.5, 0.5, 0.5)

    def place(self, bone, rotation, position):
        self.placed.append((bone.name, rotation, position))
        self.where[bone.name] = (rotation, position)

    def identity(self):
        return "identity"


class FakeBone:
    def __init__(self, name):
        self.name = name
        self.matrix_basis = None
        self.rotation_quaternion = Quat(IDENTITY)
        self.keys = []

    def keyframe_insert(self, path, frame, group):
        self.keys.append((path, frame, group))


def blender_skeleton(names=("B_L_Hand", "B_Pelvis"), base=None):
    updates = []
    bpy = SimpleNamespace(context=SimpleNamespace(view_layer=SimpleNamespace(update=lambda: updates.append(1))))
    animation = SimpleNamespace(action="other")
    armature = SimpleNamespace(pose=SimpleNamespace(bones=[FakeBone(n) for n in names]), animation_data=animation)
    pose = FakePose()
    return floss.BlenderSkeleton(bpy, armature, base or {}, "floss action", pose), pose, updates, animation


def test_bones_are_found_by_lower_case_name_and_asked_of_the_pose():
    skeleton, pose, _, _ = blender_skeleton()
    pose.where["B_L_Hand"] = ((0.0, 1.0, 0.0, 0.0), (1.0, 2.0, 3.0))

    assert skeleton.has("b_l_hand") and not skeleton.has("b_l_foot")
    assert skeleton.world("b_l_hand") == ((0.0, 1.0, 0.0, 0.0), (1.0, 2.0, 3.0))
    assert skeleton.rest_rotation("b_l_hand") == (0.5, 0.5, 0.5, 0.5)


def test_turning_a_bone_turns_it_about_its_own_head_and_updates_the_scene():
    skeleton, pose, updates, _ = blender_skeleton()
    pose.where["B_L_Hand"] = (IDENTITY, (1.0, 2.0, 3.0))
    quarter = (math.sqrt(0.5), 0.0, 0.0, math.sqrt(0.5))

    skeleton.turn("b_l_hand", quarter)

    (name, rotation, position), = pose.placed
    assert name == "B_L_Hand" and position == (1.0, 2.0, 3.0)
    assert rotation == pytest.approx(quarter)
    assert updates


def test_shifting_a_bone_keeps_its_turn():
    skeleton, pose, _, _ = blender_skeleton()
    pose.where["B_Pelvis"] = ((0.0, 0.0, 1.0, 0.0), (0.0, 0.0, 1.0))

    skeleton.shift("b_pelvis", (0.0, 0.5, -0.25))

    assert pose.placed == [("B_Pelvis", (0.0, 0.0, 1.0, 0.0), (0.0, 0.5, 0.75))]


def test_a_reset_puts_back_the_kept_bones_from_the_base_and_the_rest_to_identity():
    skeleton, _, updates, _ = blender_skeleton(base={"B_L_Hand": "the neutral hand", "B_Pelvis": "the neutral pelvis"})

    skeleton.reset(lambda name: "hand" in name)

    assert [b.matrix_basis for b in skeleton.bones.values()] == ["the neutral hand", "identity"]
    assert updates
    skeleton.reset(lambda name: False)
    assert [b.matrix_basis for b in skeleton.bones.values()] == ["identity", "identity"]


def test_a_bone_not_in_the_base_is_reset_to_identity_even_when_kept():
    skeleton, _, _, _ = blender_skeleton(base={})

    skeleton.reset(lambda name: True)

    assert [b.matrix_basis for b in skeleton.bones.values()] == ["identity", "identity"]


def test_keying_a_frame_keys_location_rotation_and_scale_of_every_bone_into_the_floss_action():
    skeleton, _, _, animation = blender_skeleton()
    seen = []
    for bone in skeleton.bones.values():
        bone.keyframe_insert = lambda path, frame, group, bone=bone: seen.append((animation.action, bone.name, path, frame, group))

    skeleton.key(7)

    assert [(a, n, p, f, g) for a, n, p, f, g in seen if n == "B_L_Hand"] == [("floss action", "B_L_Hand", path, 7, "B_L_Hand") for path in ("location", "rotation_quaternion", "scale")]
    assert len(seen) == 6
    assert animation.action is None, "the action is only the rig's while keying"


def test_a_rotation_that_flipped_sign_between_frames_is_flipped_back_so_it_does_not_spin():
    skeleton, _, _, _ = blender_skeleton(names=("B_L_Hand",))
    bone = skeleton.bones["b_l_hand"]
    skeleton.key(1)
    bone.rotation_quaternion = Quat((-1.0, 0.0, 0.0, 0.0))

    skeleton.key(2)

    assert bone.rotation_quaternion.values == [1.0, 0.0, 0.0, 0.0]


def test_make_keys_with_the_other_clips_muted_and_the_scene_hidden_and_leaves_everything_as_found(monkeypatch):
    hidden = [SimpleNamespace(hide_viewport=False), SimpleNamespace(hide_viewport=True)]
    armature_bones = [FakeBone("B_Pelvis")]
    tracks = [SimpleNamespace(mute=False), SimpleNamespace(mute=True)]
    animation = SimpleNamespace(nla_tracks=tracks, action="the rig's own")
    armature = SimpleNamespace(pose=SimpleNamespace(bones=armature_bones), animation_data_create=lambda: animation)
    made = []
    bpy = SimpleNamespace(
        data=SimpleNamespace(objects=[armature, *hidden], actions=SimpleNamespace(new=lambda name: made.append(name) or f"action {name}")),
        context=SimpleNamespace(view_layer=SimpleNamespace(update=lambda: None)))
    monkeypatch.setitem(sys.modules, "bpy", bpy)
    monkeypatch.setattr(floss, "MathutilsPose", FakePose)
    during = {}

    def key_floss(skeleton):
        during.update(action=animation.action, muted=[t.mute for t in tracks], hidden=[x.hide_viewport for x in hidden], skeleton=skeleton)

    monkeypatch.setattr(floss, "key_floss", key_floss)

    action = floss.make(armature, {"B_Pelvis": "neutral"}, "Dance")

    assert action == "action Dance" and made == ["Dance"]
    assert during["action"] is None and during["muted"] == [True, True] and during["hidden"] == [True, True]
    assert during["skeleton"].base == {"B_Pelvis": "neutral"} and during["skeleton"].action == "action Dance"
    assert animation.action == "the rig's own"
    assert [t.mute for t in tracks] == [False, True]
    assert [x.hide_viewport for x in hidden] == [False, True]
    assert armature_bones[0].matrix_basis == "identity", "the bones are left at rest"
    assert armature_bones[0].rotation_mode == "QUATERNION"


def test_make_puts_everything_back_when_keying_fails(monkeypatch):
    hidden = [SimpleNamespace(hide_viewport=False)]
    tracks = [SimpleNamespace(mute=False)]
    animation = SimpleNamespace(nla_tracks=tracks, action="the rig's own")
    armature = SimpleNamespace(pose=SimpleNamespace(bones=[FakeBone("B_Pelvis")]), animation_data_create=lambda: animation)
    bpy = SimpleNamespace(data=SimpleNamespace(objects=[armature, *hidden], actions=SimpleNamespace(new=lambda name: name)), context=SimpleNamespace(view_layer=SimpleNamespace(update=lambda: None)))
    monkeypatch.setitem(sys.modules, "bpy", bpy)
    monkeypatch.setattr(floss, "MathutilsPose", FakePose)

    def key_floss(skeleton):
        raise RuntimeError("a bone is missing")

    monkeypatch.setattr(floss, "key_floss", key_floss)

    with pytest.raises(RuntimeError):
        floss.make(armature)

    assert animation.action == "the rig's own" and tracks[0].mute is False and hidden[0].hide_viewport is False
