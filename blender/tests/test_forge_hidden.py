"""Which of a map's objects a court shows: the machines the game draws that the data folder's list gives no model for,
the objects a mode's own script owns, and the names the objects a script may move or remove are placed under."""
import json

import forge
from test_forge import Thing, court_for, item, rep

PLATE, STAND = "-508752201", "848694842"
MINIGAME_OBJECT_1, USER_CHARLIE = -1734121946, -975844529


def placed(global_id, index, mode=forge.DYNAMIC, position=(0.0, 0.0, 0.0)):
    thing = item(global_id, position, mode=mode)
    thing.index = index
    return thing


def stored(mode, labels=()):
    """An object as the map's file has it, as plain data: its labels under its base properties, its mode under the
    properties every Forge object has."""
    return {2: {0: 1}, 8: {0: [{1: 3, 9: [{0: label} for label in labels]}], 24: [{0: mode, 1: {0: 7}, 2: 2}]}}


def test_the_file_of_machines_gives_each_a_model_the_data_folder_has_a_name_for():
    machines = forge.read_machines()

    assert machines[PLATE] == {"name": "Flag Delivery Plate", "name_int": -547051997, "model": "-259472276"}
    assert machines[STAND] == {"name": "Ball Stand", "name_int": 1761873587, "model": "1385883902"}
    assert all(set(machine) == {"name", "name_int", "model"} and isinstance(machine["model"], str) for machine in machines.values())
    assert forge.read_machines("/nowhere/machines.json") == {}


def test_a_machine_the_list_gives_no_representation_takes_its_own_and_a_listed_object_keeps_its_own():
    listed = {"1": {"representations": [rep("fo_wall")]}, PLATE: {"id": -508752201, "representations": []}, "7": {"representations": []}}

    definitions = forge.with_machines(listed, {PLATE: {"name": "Flag Delivery Plate", "name_int": 5, "model": "-259472276"},
                                               "1": {"name": "never", "name_int": 1, "model": "other"},
                                               STAND: {"name": "Ball Stand", "name_int": 6, "model": "1385883902"}})

    assert definitions["1"] == listed["1"], "what the list has a model for is not replaced"
    assert definitions[PLATE]["representations"] == [
        {"name": "Flag Delivery Plate", "name_int": 5, "model": "-259472276", "variant": 0, "style": 0, "is_rtgo": False}]
    assert definitions[PLATE]["id"] == -508752201
    assert definitions[STAND]["representations"][0]["model"] == "1385883902", "a machine the list leaves out altogether"
    assert definitions["7"] == {"representations": []}
    assert listed[PLATE]["representations"] == [], "the list itself is not changed"


def test_a_machine_is_placed_like_any_object_once_it_has_its_representation(tmp_path):
    definitions = forge.with_machines({PLATE: {"representations": []}}, {PLATE: {"name": "Flag Delivery Plate", "name_int": 5, "model": "plate"}})
    court, _, _ = court_for(tmp_path, {"plate": [Thing("plate", data="plate mesh")]}, definitions)

    tally = court.add([placed(-508752201, 0, position=(0.0, 14.0, 49.98))], 30)

    assert [(p.data, p.location) for p in court.blender.court.objects.items] == [("plate mesh", (0.0, 14.0, 49.98))]
    assert (tally.placed, tally.skipped) == (1, 0)


def test_the_objects_a_modes_script_owns_are_the_dynamic_ones_under_one_of_its_object_labels():
    items = [stored(forge.DYNAMIC, [MINIGAME_OBJECT_1]), stored(forge.DYNAMIC, [USER_CHARLIE]), stored(2, [MINIGAME_OBJECT_1]),
             stored(forge.DYNAMIC, [USER_CHARLIE, MINIGAME_OBJECT_1]), stored(forge.DYNAMIC), {2: {0: 1}}, None, {8: {0: "x", 24: [7]}}]

    assert forge.mode_scripted(items, lambda value: value) == {0, 3}
    assert forge.mode_scripted(None, lambda value: value) == set()
    assert MINIGAME_OBJECT_1 in forge.MODE_OBJECT_LABELS and len(forge.MODE_OBJECT_LABELS) == 5
    assert USER_CHARLIE not in forge.MODE_OBJECT_LABELS and 248451123 not in forge.MODE_OBJECT_LABELS, "a user's label and Minigame Include are not"


def test_an_object_a_modes_script_owns_is_not_placed_and_the_tally_counts_it(tmp_path):
    court, _, _ = court_for(tmp_path, {"cap": [Thing("cap", data="cap mesh", location=(-2.0, 0.0, 0.0))]}, {"1": {"representations": [rep("cap")]}})
    court.scripted = {131}

    tally = court.add([placed(1, 130), placed(1, 131), placed(1, 131, position=(500.0, 0.0, 0.0))], 30)

    assert len(court.blender.court.objects.items) == 1
    assert (tally.objects, tally.placed, tally.scripted) == (2, 1, 1)
    assert "owned by the mode's script: 1" in tally.notes()[0]
    assert court.reaches(placed(1, 130, position=(30.5, 0.0, 0.0)), 30)
    assert not court.reaches(placed(1, 131, position=(30.5, 0.0, 0.0)), 30), "nor does it reach within the radius"


def test_a_court_without_scripted_objects_places_them_all_and_an_object_without_an_index_is_placed(tmp_path):
    court, _, _ = court_for(tmp_path, {"cap": [Thing("cap", data="cap mesh")]}, {"1": {"representations": [rep("cap")]}})

    tally = court.add([placed(1, 131), item(1)], 30)

    assert (tally.placed, tally.scripted) == (2, 0)


def test_a_dynamic_object_is_placed_under_its_name_and_its_place_in_the_map_and_a_static_one_under_its_name(tmp_path):
    court, _, _ = court_for(tmp_path, {"lamp": [Thing("tube", data="tube"), Thing("case", data="case")]},
                            {"1": {"representations": [dict(rep("lamp"), name="Fluorescent Exposed Small w/o Light")]}})

    court.add([placed(1, 2009), placed(1, 12, mode=2), placed(1, 13, mode=forge.TELESCOPING), item(1, mode=forge.DYNAMIC)], 30)

    names = [p.name for p in court.blender.court.objects.items]
    assert names[:2] == ["Fluorescent Exposed Small w/o Light @2009"] * 2, "each mesh of the object"
    assert names[2:] == ["Fluorescent Exposed Small w/o Light"] * 6
    assert forge.node_name("Team Banner", placed(1, 2006)) == "Team Banner @2006"
    assert len(forge.node_name("x" * 80, placed(1, 2006))) <= forge.NAME_LENGTH and forge.node_name("x" * 80, placed(1, 2006)).endswith(" @2006")


def test_the_machines_file_is_plain_json_of_ids():
    text = forge.MACHINES_FILE.read_text()

    assert all(key.lstrip("-").isdigit() for key in json.loads(text))
