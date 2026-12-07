import json
import os
import subprocess
from pathlib import Path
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


def test_another_cores_import_is_made_by_its_own_blender_only_when_none_is_saved(tmp_path):
    saved, runs = tmp_path / "mark-vii.blend", []

    def run(command, env, **options):
        runs.append(command)
        request = json.loads(Path(command[-2]).read_text())
        assert (request, env["ISR_IMPORT_CACHE"]) == ({"Core": "Mark VII", "Output": "warm"}, str(tmp_path))
        saved.write_text("blend")
        return subprocess.CompletedProcess(command, 0, stdout="ISR_PHASE import 99.0\n")

    assert rig.saved_import(saved, "Mark VII", tmp_path, ["blender", "-b"], run) == saved
    os.utime(saved, (0, 0))
    assert rig.saved_import(saved, "Mark VII", tmp_path, ["blender", "-b"], run) == saved
    assert len(runs) == 1 and runs[0][:3] == ["blender", "-b", "--"]
    assert saved.stat().st_mtime > 0, "touched, so the sweep keeps it"


class Objects(list):
    def remove(self, obj, do_unlink=False):
        assert do_unlink
        list.remove(self, obj)


def blender_data(names, appended, materials):
    ours = SimpleNamespace(type="ARMATURE", name="ours")
    objects = Objects([ours])

    class Load:
        def __init__(self, path, link):
            self.here = SimpleNamespace(objects=[])

        def __enter__(self):
            return SimpleNamespace(objects=names), self.here

        def __exit__(self, *failure):
            if self.here.objects:
                self.here.objects = [appended]
                objects.append(SimpleNamespace(type="ARMATURE", name="theirs"))

    return SimpleNamespace(objects=objects, materials=materials, libraries=SimpleNamespace(load=Load)), ours


@pytest.mark.parametrize("parent", [None, "donor rig"])
def test_a_borrowed_mesh_hangs_on_our_rig_in_our_materials_and_the_donors_rig_goes(parent):
    modifiers = [SimpleNamespace(type="ARMATURE", object="theirs"), SimpleNamespace(type="BEVEL", object="kept")]
    slots = [SimpleNamespace(material=SimpleNamespace(name="skin.001")), SimpleNamespace(material=SimpleNamespace(name="only theirs")),
             SimpleNamespace(material=None)]
    helmet = SimpleNamespace(type="MESH", parent=parent, modifiers=modifiers, material_slots=slots)
    data, ours = blender_data(["other", "helmet_Hermes.001"], helmet, {"skin": "our skin"})
    linked = []
    collection = SimpleNamespace(objects=SimpleNamespace(link=linked.append))

    assert rig.borrow_object(data, "x.blend", "helmet_Hermes", collection) is helmet
    assert linked == [helmet] and helmet.parent is (ours if parent else None)
    assert [m.object for m in modifiers] == [ours, "kept"]
    assert (slots[0].material, slots[1].material.name, slots[2].material) == ("our skin", "only theirs", None)
    assert [x.name for x in data.objects] == ["ours"]


def test_a_mesh_the_saved_import_lacks_is_not_borrowed():
    data, _ = blender_data(["other"], None, {})
    assert rig.borrow_object(data, "x.blend", "helmet_Hermes", None) is None


def test_a_shoulder_pad_is_listed_by_its_object_name_and_other_pieces_by_their_own():
    pad = "l_shoulder_pad_Karmawall Augmentor"
    assert rig.catalog_piece("REGION", "l_shoulder_pad", pad, 11, None) == (rig.piece_id("Karmawall Augmentor"), "Karmawall Augmentor")
    assert rig.catalog_piece("REGION", "l_shoulder_pad", pad, 11, "Given") == (11, "Given")
    assert rig.catalog_piece("KIT", "l_shoulder_pad", pad, 11, None) == (11, None)
    assert rig.catalog_piece("REGION", "helmet", "123_456_789", 11, None) == (11, None)


def test_the_attachments_are_the_meshes_of_the_attachment_collections_each_on_its_bone():
    on_torso = SimpleNamespace(type="MESH", vertex_groups=[SimpleNamespace(name="b_torso")])
    marker, helmet = SimpleNamespace(type="EMPTY"), SimpleNamespace(type="MESH")
    collections = [SimpleNamespace(name="[ATTACHMENTS] Chimera", objects=[on_torso, marker]), SimpleNamespace(name="[REGION] Chimera_helmet", objects=[helmet])]
    assert rig.attachment_objects(collections) == [on_torso]
    assert rig.bone_of(on_torso) == "b_torso" and rig.bone_of(SimpleNamespace(vertex_groups=[])) is None


@pytest.mark.parametrize("wanted, found", [("Hermes", True), ("Nobody's", False)])
def test_a_helmet_is_borrowed_from_the_saved_import_of_a_core_that_has_it(tmp_path, monkeypatch, wanted, found):
    monkeypatch.delenv("ISR_IMPORT_CACHE", raising=False)
    customization, names = tmp_path / "globals.json", tmp_path / "names.json"
    customization.write_text(json.dumps({"themes": [{"name": "Mark VII", "regions": [{"name": "helmet", "permutation_regions": [5], "permutations": [{"name": 2}]}]}]}))
    names.write_text(json.dumps({"5": {"permutations": {"2": {"name": "Hermes"}}}}))
    saved = tmp_path / "mark-vii.blend"
    saved.write_text("blend")
    helmet = SimpleNamespace(type="MESH", parent=None, modifiers=[], material_slots=[])
    data, _ = blender_data(["helmet_Hermes"], helmet, {})
    collection = SimpleNamespace(objects=SimpleNamespace(link=lambda x: None))

    def cached_import(core, cache):
        assert core == "Mark VII" and Path(cache).is_dir()
        return saved

    got = rig.borrow_helmet(data, collection, wanted, "Chimera", customization, names, cached_import, ["blender"], None)
    assert got is (helmet if found else None)


def test_a_helmet_whose_mesh_the_saved_import_lacks_is_not_borrowed(tmp_path, monkeypatch):
    monkeypatch.setenv("ISR_IMPORT_CACHE", str(tmp_path))
    customization, names = tmp_path / "globals.json", tmp_path / "names.json"
    customization.write_text(json.dumps({"themes": [{"name": "Mark VII", "regions": [{"name": "helmet", "permutation_regions": [5], "permutations": [{"name": 2}]}]}]}))
    names.write_text(json.dumps({"5": {"permutations": {"2": {"name": "Hermes"}}}}))
    saved = tmp_path / "mark-vii.blend"
    saved.write_text("blend")
    data, _ = blender_data([], None, {})
    assert rig.borrow_helmet(data, None, "Hermes", "Chimera", customization, names, lambda core, cache: saved, ["blender"], None) is None


def test_an_attachment_the_games_names_do_not_title_is_not_listed():
    # Ekur leaves such a mesh named by its ids
    rows = rig.attachment_rows([mesh("-1409122979_1120495519_1120495519", "b_r_forearm"), mesh("1035284876_1704860283_-592012529.001", "b_torso")], bone)
    assert rows == []


def test_another_cores_import_does_not_report_its_phases_as_this_renders(tmp_path, capsys):
    saved = tmp_path / "mark-vii.blend"

    def run(command, env, **options):
        assert options == {"stdout": subprocess.PIPE, "stderr": subprocess.STDOUT, "text": True}
        saved.write_text("blend")
        return subprocess.CompletedProcess(command, 0, stdout="ISR_PHASE import 99.0\nIMPORT saved mark-vii.blend\n")

    rig.saved_import(saved, "Mark VII", tmp_path, ["blender"], run)
    assert capsys.readouterr().out.splitlines() == ["DONOR PHASE import 99.0", "DONOR IMPORT saved mark-vii.blend"]


def test_another_cores_import_that_fails_shows_its_output_and_fails_this_render(tmp_path, capsys):
    def run(command, env, **options):
        return subprocess.CompletedProcess(command, 3, stdout="Error: no data\n")

    with pytest.raises(subprocess.CalledProcessError):
        rig.saved_import(tmp_path / "missing.blend", "Mark VII", tmp_path, ["blender"], run)
    assert "DONOR Error: no data" in capsys.readouterr().out


def test_a_dotted_titles_copies_add_no_entry_of_their_own_and_are_kept_with_it():
    # Blender names the copies of "Series 110.2" "Series 110.001", ...: no "Series 110" in the catalog from them.
    first, copy = mesh("Series 110.2", "b_torso"), mesh("Series 110.001", "b_torso")
    rows = rig.attachment_rows([first, copy], bone)
    assert [r["display"] for r in rows] == ["Series 110.2"]
    kept, missing = rig.chosen_attachments({"chest_attachment": "Series 110.2"}, [first, copy], bone)
    assert kept == [first, copy] and missing == []
