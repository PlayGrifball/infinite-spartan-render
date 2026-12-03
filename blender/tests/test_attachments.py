from types import SimpleNamespace

import pytest

import rig


def mesh(name, bone):
    return SimpleNamespace(name=name, bone=bone)


def bone(obj):
    return obj.bone


def test_a_shoulder_pad_linked_into_its_region_is_named_after_the_region():
    assert rig.named_after_region("l_shoulder_pad_Karmawall Augmentor", "l_shoulder_pad") == "Karmawall Augmentor"
    assert rig.named_after_region("l_shoulder_pad_Karmawall Augmentor.001", "l_shoulder_pad") == "Karmawall Augmentor"
    assert rig.named_after_region("l_shoulder_pad_008-001-fwl-ae9a6cbf", "l_shoulder_pad") is None, "an item id is no title"
    assert rig.named_after_region("1035284876_1704860283_7291560", "l_shoulder_pad") is None


@pytest.mark.parametrize("on, slot", [("b_helmet", "helmet_attachment"), ("b_torso", "chest_attachment"), ("b_r_forearm", "wrist_attachment"),
                                      ("b_pelvis", "hip_attachment"), ("b_l_upperleg_jiggle", "hip_attachment"), ("b_l_hand", None)])
def test_an_attachments_slot_is_read_from_the_bone_it_rides(on, slot):
    assert rig.attachment_slot(on) == slot


def test_a_pieces_id_is_a_stable_signed_32_bit_number():
    assert rig.piece_id("Savior Protocol") == rig.piece_id("Savior Protocol") != rig.piece_id("TAG Plugin")
    assert all(-(1 << 31) <= rig.piece_id(name) < 1 << 31 for name in ("a", "b", "c", "d", "e", "f"))


def test_the_catalog_lists_titled_attachments_under_their_slots():
    objects = [mesh("Savior Protocol", "b_torso"), mesh("TAG Plugin", "b_r_forearm"), mesh("004-001-fwl-5f3d10f1", "b_helmet"),
               mesh("Odd One", "b_l_hand"), mesh("Unbound", None)]
    rows = rig.attachment_rows(objects, bone)
    assert [(r["kind"], r["key"], r["display"]) for r in rows] == [("REGION", "chest_attachment", "Savior Protocol"), ("REGION", "wrist_attachment", "TAG Plugin")]
    assert rows[0]["permutation"] == rig.piece_id("Savior Protocol")


def test_the_attachments_asked_for_are_kept_with_all_their_meshes_and_a_missing_one_is_reported():
    first, second = mesh("Savior Protocol", "b_torso"), mesh("Savior Protocol.001", "b_torso")
    other, wrong_slot = mesh("TAG Plugin", "b_r_forearm"), mesh("Savior Protocol.002", "b_pelvis")
    objects = [first, other, second, wrong_slot]
    kept, missing = rig.chosen_attachments({"chest_attachment": "Savior Protocol", "helmet": "Hermes"}, objects, bone)
    assert (kept, missing) == ([first, second], [])
    kept, missing = rig.chosen_attachments({"wrist_attachment": "Nothing"}, objects, bone)
    assert (kept, missing) == ([], [("wrist_attachment", "Nothing")])
    assert rig.is_attachment_key("hip_attachment") and not rig.is_attachment_key("helmet")


def test_a_helmet_this_core_lacks_is_found_on_the_core_that_has_it():
    theme = lambda name, *perms: {"name": name, "regions": [{"name": "visor", "permutation_regions": [1], "permutations": [{"name": 9}]},
                                                            {"name": "helmet", "permutation_regions": [5], "permutations": [{"name": p} for p in perms]}]}
    customization = {"themes": [theme("Chimera", 1), theme("Yoroi", 3), theme("Mark VII", 1, 2)]}
    names = {"5": {"permutations": {"1": {"name": "CHIMERA"}, "2": {"name": "Hermes"}}}}
    assert rig.donor_core(customization, names, "Chimera", "helmet", "Hermes") == "Mark VII"
    assert rig.donor_core(customization, names, "Chimera", "helmet", "CHIMERA") == "Mark VII", "never the core asking"
    assert rig.donor_core(customization, names, "Mark VII", "helmet", "Hermes") is None
    assert rig.donor_core(customization, names, "Chimera", "visor", "Hermes") is None
    assert rig.donor_core({"themes": [theme("Yoroi", 3)]}, {}, "Chimera", "helmet", "Hermes") is None
