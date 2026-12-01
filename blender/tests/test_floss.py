import math

import pytest

import floss


def test_the_arms_swing_from_side_to_side_and_the_loop_closes():
    starts = [floss.across_at(i * floss.SWING) for i in range(4)]

    assert starts == pytest.approx([1, -1, 1, -1]), "each swing ends where the next one starts"
    assert floss.across_at(floss.FRAMES) == pytest.approx(floss.across_at(0)), "the last frame is the first"
    assert floss.across_at(floss.SWING // 2) == pytest.approx(0, abs=1e-9), "through the middle at the centre"


def test_the_arms_snap_through_the_middle_and_stay_out_at_the_ends():
    # Against a plain cosine: further out two frames in, and across the middle (frames 4 to 6) in a bigger step
    assert floss.across_at(2) > math.cos(math.pi * 0.2)
    assert floss.across_at(4) - floss.across_at(6) > math.cos(math.pi * 0.4) - math.cos(math.pi * 0.6)


def test_each_arm_is_in_its_own_swings_plane_at_the_middle_of_it():
    for swing, planes in enumerate(floss.PLANES):
        assert floss.depths_at(swing * floss.SWING + floss.SWING / 2) == pytest.approx(planes)


def test_an_arm_only_changes_plane_on_its_own_side():
    # At the end between two swings the arms are to one side; only the arm on that side may be going from in front to behind
    for swing in range(4):
        end = (swing + 1) * floss.SWING
        side = floss.across_at(end - 1)  # +1 the Spartan's left, -1 its right
        own_arm = 1 if side > 0 else 0  # depths are (right, left)
        crossing_arm = 1 - own_arm
        now, then = floss.PLANES[swing], floss.PLANES[(swing + 1) % 4]
        assert now[crossing_arm] == then[crossing_arm], f"the arm across the body keeps its plane through swing {swing}'s end"


def test_the_switch_happens_only_close_to_the_end_of_a_swing():
    # With SWITCH at 0.5 the arm that changes sits in one plane until a quarter of a swing before the end, and in the
    # next from a quarter after it
    swing = 0  # the right arm changes at its end
    before = floss.depths_at(swing * floss.SWING + floss.SWING * 0.7)
    after = floss.depths_at((swing + 1) * floss.SWING + floss.SWING * 0.3)
    assert before[0] == pytest.approx(floss.PLANES[0][0])
    assert after[0] == pytest.approx(floss.PLANES[1][0])


def test_the_depths_loop_like_the_swings():
    assert floss.depths_at(floss.FRAMES) == pytest.approx(floss.depths_at(0))


# The motion against a stand-in skeleton: where the bones are in each keyed frame
from fake_skeleton import FakeSkeleton  # noqa: E402
from vecmath import dot, length, q_angle, q_conj, q_mul, sub, unit  # noqa: E402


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
    for frame in (0, 10, 20, 30):
        arms = at(keyed, frame, "b_l_hand")[1][1] + at(keyed, frame, "b_r_hand")[1][1]
        hips = at(keyed, frame, "b_pelvis")[1][1]
        assert arms * hips < 0, f"in frame {frame}"
    assert at(keyed, 0, "b_pelvis")[1][1] < -0.1, "hips to the right as the arms go left"


def test_the_hips_sit_lower_than_standing(keyed):
    assert all(at(keyed, frame, "b_pelvis")[1][2] < 1.2 - floss.DIP + 1e-9 for frame in range(floss.FRAMES + 1))


def test_an_arm_is_in_front_of_the_body_or_behind_it_as_its_swing_says(keyed):
    # At the middle of each swing (frames 5, 15, 25, 35 from 0)
    for swing, planes in enumerate(floss.PLANES):
        for arm, plane in zip("rl", planes):
            shoulder, hand = (at(keyed, swing * floss.SWING + 5, f"b_{arm}_{bone}")[1] for bone in ("upperarm", "hand"))
            assert (hand[0] - shoulder[0]) * plane > 0.1, f"swing {swing}, arm {arm}"


def test_the_arms_end_on_the_side_they_swing_to(keyed):
    for frame, side in ((0, 1), (10, -1), (20, 1), (30, -1)):
        assert at(keyed, frame, "b_l_hand")[1][1] * side > 0.1 or at(keyed, frame, "b_r_hand")[1][1] * side > 0.1
        assert at(keyed, frame, "b_l_hand")[1][1] * side > at(keyed, frame, "b_l_upperarm")[1][1] * side - 0.1


def test_the_fingers_are_curled_into_fists(keyed):
    for bone in ("b_l_index2", "b_r_middle3", "b_l_pinky1", "b_r_thumb2"):
        assert q_angle(at(keyed, 5, bone)[0]) > 0.1, bone


def test_the_shoulder_armour_follows_only_part_of_the_arm_swing(keyed):
    for frame in (0, 5, 12, 25):
        arm = q_angle(at(keyed, frame, "b_l_upperarm")[0])
        armour = q_angle(at(keyed, frame, "b_l_upperarm_fixup")[0])
        # The chest and hips turn it a little too, so a share and not an exact one
        assert 0 < armour < arm * 0.5, f"frame {frame}"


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
