import json
import math
from pathlib import Path
from types import SimpleNamespace

import numpy
import pytest

import forge


def rep(name, name_int=0, rtgo=False):
    return {"name": name, "name_int": name_int, "model": name, "style": 0, "is_rtgo": rtgo}


def test_the_job_file_names_the_map_the_radius_and_whether_to_compress():
    assert forge.read_job(json.dumps({"Map": "maps/a.mvar", "Radius": 30})) == ("maps/a.mvar", 30.0, False)
    assert forge.read_job(json.dumps({"Map": "m", "Radius": 20.5, "Draco": True})) == ("m", 20.5, True)


def test_a_job_without_a_radius_is_the_whole_map():
    assert forge.read_job(json.dumps({"Map": "m"})) == ("m", math.inf, False)
    assert forge.read_job(json.dumps({"Map": "m", "Radius": None, "Draco": True})) == ("m", math.inf, True)
    assert forge.near((1e5, -1e5, 0.0), math.inf)


def test_the_light_probes_file_is_read_from_the_job_when_it_has_one():
    assert forge.read_light_probes(json.dumps({"Map": "m", "LightProbes": "maps/a.mvar.lightprobes"})) == "maps/a.mvar.lightprobes"
    assert forge.read_light_probes(json.dumps({"Map": "m", "LightProbes": None})) is None
    assert forge.read_light_probes(json.dumps({"Map": "m"})) is None


def test_a_job_says_whether_it_is_for_a_blender_file():
    assert forge.read_blend(json.dumps({"Map": "m", "Blend": True}))
    assert not forge.read_blend(json.dumps({"Map": "m", "Blend": False})) and not forge.read_blend(json.dumps({"Map": "m"}))


def test_a_place_in_the_file_is_taken_back_to_engine_units():
    place = forge.to_viewer((12.5, -30.0, 50.0))
    assert [sum(a * b for a, b in zip(row, place)) for row in forge.from_viewer()] == pytest.approx([12.5, -30.0, 50.0])


@pytest.mark.parametrize("job", [{"Radius": 30}, {"Map": "", "Radius": 30}, {"Map": "m", "Radius": 0}, {"Map": "m", "Radius": -1}])
def test_a_job_without_a_map_or_with_a_radius_not_above_zero_is_refused(job):
    with pytest.raises(ValueError):
        forge.read_job(json.dumps(job))


def test_the_glb_is_in_meters_with_x_the_films_x_y_up_and_z_the_films_y_negated():
    # A film position is in feet: film x = -10 engine y, film y = 10 engine x, film z = 10 engine z
    engine = (1.5, -2.0, 0.25)
    film = (-10 * engine[1], 10 * engine[0], 10 * engine[2])

    x, y, z = forge.to_viewer(engine)

    assert (x, y, z) == pytest.approx((film[0] * 0.3048, film[2] * 0.3048, -film[1] * 0.3048))


def test_the_root_is_a_quarter_turn_about_z_and_engine_units_to_meters():
    assert forge.ROOT == ((0.0, -3.048, 0.0), (3.048, 0.0, 0.0), (0.0, 0.0, 3.048))
    assert forge.to_viewer((0, 0, 0)) == (0, 0, 0)


def test_near_measures_on_the_ground_and_takes_the_radius_itself():
    assert forge.near((3.0, 4.0, 900.0), 5)
    assert not forge.near((3.0, 4.1, 0.0), 5)
    assert forge.near((0.0, 0.0, 0.0), 1)


def test_an_object_with_one_model_shows_it_whatever_its_variant():
    only = rep("wall", 7)

    assert forge.representation({"representations": [only, rep("rt", 9, rtgo=True)]}, 12345, False) is only


def test_variant_zero_shows_the_first_model():
    first, second = rep("a", 1), rep("b", 2)

    assert forge.representation({"representations": [first, second]}, 0, False) is first


def test_a_variant_shows_the_model_named_after_it():
    first, second, third = rep("a", 1), rep("b", 2), rep("c", 3)

    assert forge.representation({"representations": [first, second, third]}, 3, False) is third


def test_a_variant_no_model_is_named_after_shows_the_second_model_or_the_first_for_ekurs_incorrect_ones():
    first, second = rep("a", 1), rep("b", 2)
    definition = {"representations": [first, second]}

    assert forge.representation(definition, 99, False) is second
    assert forge.representation(definition, 99, True) is first


def test_an_object_with_runtime_geometry_only_shows_the_first_of_it():
    first = rep("rt1", 1, rtgo=True)

    assert forge.representation({"representations": [first, rep("rt2", 2, rtgo=True)]}, 2, False) is first


def test_a_variant_that_names_none_of_several_models_names_runtime_geometry_to_measure_them_by():
    small, large, geometry = rep("small", 1), rep("large", 2), rep("geometry", 50, rtgo=True)
    definition = {"representations": [small, large, geometry, rep("other", 51, rtgo=True)]}

    assert forge.named_geometry(definition, 50) == (geometry, [small, large])


@pytest.mark.parametrize("variant", [0, 1, 99])
def test_a_variant_that_is_zero_or_names_a_model_or_nothing_settles_the_model_itself(variant):
    definition = {"representations": [rep("small", 1), rep("large", 2), rep("geometry", 50, rtgo=True)]}

    assert forge.named_geometry(definition, variant) is None


def test_one_model_needs_no_measuring():
    assert forge.named_geometry({"representations": [rep("only", 1), rep("geometry", 50, rtgo=True)]}, 50) is None
    assert forge.named_geometry(None, 50) is None


def test_the_closest_size_is_the_one_that_differs_least_along_the_three_axes():
    sizes = [(2.0, 2.0, 1.5), None, (9.0, 9.0, 6.0)]

    assert forge.closest(sizes, (8.0, 9.5, 6.0)) == 2
    assert forge.closest(sizes, (1.0, 1.0, 1.0)) == 0
    assert forge.closest(sizes, None) is None
    assert forge.closest([None, None], (1.0, 1.0, 1.0)) is None


@pytest.mark.parametrize("definition", [None, {}, {"representations": None}, {"representations": []}])
def test_an_object_forge_has_no_model_for_shows_nothing(definition):
    assert forge.representation(definition, 5, False) is None


def test_a_model_is_read_from_models_before_runtime_geo_and_is_none_when_the_data_lacks_it(tmp_path):
    (tmp_path / "models").mkdir()
    (tmp_path / "runtime_geo").mkdir()
    (tmp_path / "models" / "fo_wall.ekur").write_bytes(b"m")
    (tmp_path / "runtime_geo" / "fo_wall.ekur").write_bytes(b"r")
    (tmp_path / "runtime_geo" / "-12.ekur").write_bytes(b"r")

    assert forge.model_file(tmp_path, "fo_wall") == tmp_path / "models" / "fo_wall.ekur"
    assert forge.model_file(tmp_path, "-12") == tmp_path / "runtime_geo" / "-12.ekur"
    assert forge.model_file(tmp_path, "fo_gone") is None


def test_an_object_shows_its_variants_permutation_else_its_region_else_every_mesh():
    a = {"permutation_name": 1, "region_name": 10}
    b = {"permutation_name": 2, "region_name": 10}
    c = {"permutation_name": 3, "region_name": 20}

    assert forge.parts([a, b, c], 2) == [b]
    assert forge.parts([a, b, c], 10) == [a, b]
    assert forge.parts([a, b, c], 77) == [a, b, c]
    assert forge.parts([{}, a], 1) == [a]


def test_an_object_shows_what_its_models_variant_shows():
    lamp = [{"permutation_name": name, "region_name": 5} for name in (1, 528041935, 9)]
    foot, other = {"permutation_name": 1, "region_name": 6}, {"permutation_name": 9, "region_name": 7}
    versions = {"0": 1, "528041935": [[5, 528041935], [6, 1]], "4": 9}

    assert forge.parts([*lamp, foot, other], 77, 0, versions) == [lamp[0], foot], "the default variant: a region without its permutation shows nothing"
    assert forge.parts([*lamp, foot, other], 77, 528041935, versions) == [lamp[1], foot], "a region each"
    assert forge.parts([*lamp, foot, other], 9, 4, versions) == [lamp[2], other]
    assert forge.parts([*lamp, foot, other], 9, 5, versions) == [lamp[0], foot], "a variant the table leaves out shows what the default does"
    assert [forge.model_variant(rep) for rep in ({"variant": 4}, {"variant": None}, {}, None)] == [4, 0, 0, 0]


def test_the_table_of_versions_has_each_models_default_and_whole_numbers_alone():
    table = forge.read_versions()

    assert len(table) > 1000 and all("0" in row for row in table.values())
    assert all(isinstance(shown, int) or all(len(pair) == 2 for pair in shown) for row in table.values() for shown in row.values())
    assert table["1385883902"] == {"0": forge.DEFAULT_VARIANT, "847271535": -871730929}, "a ball's stand in its two dresses"
    assert table["-1727516241"]["528041935"] == 528041935, "a scoreboard's lamp: Forge's own"
    assert forge.read_versions("/nowhere/versions.json") == {}


def test_a_placed_object_shows_its_models_version_and_is_as_big_as_that(tmp_path):
    small, large = Thing("small", data="small mesh"), Thing("large", data="large mesh")
    small["permutation_name"], large["permutation_name"] = 1, 2
    definitions = {"1": {"representations": [{**rep("fo_wall"), "variant": 7}]}}
    court, _, _ = court_for(tmp_path, {"fo_wall": [small, large]}, definitions)
    court.versions = {"fo_wall": {"0": 1, "7": 2}}

    court.add([item(1)], 30)

    assert [placed.data for placed in court.blender.court.objects.items] == ["large mesh"]


def test_the_rotation_has_forward_left_and_up_as_its_columns():
    rows = forge.basis((0.0, 2.0, 0.0), (0.0, 0.0, 5.0))

    columns = list(zip(*rows))
    assert columns[0] == pytest.approx((0, 1, 0))
    assert columns[1] == pytest.approx((-1, 0, 0))
    assert columns[2] == pytest.approx((0, 0, 1))


def test_an_object_facing_along_x_with_z_up_is_not_turned():
    rows = forge.basis((1, 0, 0), (0, 0, 1))

    assert [c for row in rows for c in row] == pytest.approx([c for row in forge.IDENTITY for c in row])


@pytest.mark.parametrize("forward, up", [((0, 0, 0), (0, 0, 1)), ((1, 0, 0), (0, 0, 0)), ((0, 0, 2), (0, 0, 1))])
def test_an_object_without_a_usable_rotation_is_not_turned(forward, up):
    assert forge.basis(forward, up) is forge.IDENTITY


def test_a_rotation_keeps_lengths():
    rows = forge.basis((1.0, 1.0, 0.0), (0.0, 0.0, 1.0))

    assert all(math.isclose(sum(c * c for c in row), 1.0) for row in rows)


def tally(objects=0, placed=0, skipped=0, models=(), instances=0):
    t = forge.Tally()
    t.objects, t.placed, t.skipped, t.instances = objects, placed, skipped, instances
    t.models.update(models)
    return t


def test_the_summary_line_counts_the_objects_the_placed_the_skipped_the_models_and_the_instances():
    assert tally(215, 111, 17, ("a", "b"), 169).summary() == "ISR_COURT objects 215 placed 111 skipped 17 models 2 instances 169"


def test_a_court_with_some_models_missing_is_kept():
    assert tally(10, 4, 6, ("a",), 4).problem() is None


def test_a_court_with_nothing_of_the_map_in_it_is_refused():
    assert "within the radius" in tally().problem().reason
    assert tally(objects=10).problem() == forge.Problem("None of the map's objects within the radius has anything to show."), \
        "markers and blockers only: no model is missing from the data folder"
    assert "data folder" in tally(objects=10, skipped=10).problem().reason
    assert "mesh" in tally(objects=10, models=("a",)).problem().reason


def test_only_a_reason_that_is_the_maps_own_is_a_refusal_the_service_remembers():
    assert tally().problem().line() == "ISR_COURT_REFUSED The map has no objects within the radius."
    assert tally(objects=10, models=("a",)).problem().lasting
    missing = tally(objects=10, skipped=10).problem()
    assert not missing.lasting, "the data folder may hold the models the next time"
    assert missing.line() == "ISR_COURT_FAILED None of the models of the map's objects are in the data folder."


def test_a_whole_map_is_not_told_of_a_radius_it_did_not_ask_for():
    def whole(*args, **kwargs):
        t = tally(*args, **kwargs)
        t.whole = True
        return t

    assert whole().problem().reason == "The map has no objects."
    assert whole(objects=10).problem().reason == "None of the map's objects has anything to show."
    assert whole(objects=10, models=("a",)).problem().reason == "None of the map's objects has a mesh."
    limits = forge.Limits(objects=3000, pictures=300, pixels=128_000_000)
    for reason in (forge.over(limits, objects=4000, whole=True), forge.over(limits, 700, pictures=301, whole=True),
                   forge.over(limits, 700, 40, pixels=300 * 1024 * 1024, whole=True)):
        assert "radius." not in reason.replace("(a radius).", "") and reason.endswith("ask for a part of the map (a radius).")
    assert forge.over(limits, objects=4000, whole=True).startswith("The map has 4000 objects, more than the 3000")


class Links:
    def __init__(self):
        self.items = []

    def link(self, item):
        self.items.append(item)

    def unlink(self, item):
        self.items.remove(item)

    def __iter__(self):
        return iter(list(self.items))


class Collection:
    def __init__(self):
        self.objects = Links()


class Thing(dict):
    """A Blender object as the court needs it: custom properties (the dict), a mesh, a place and material slots."""

    def __init__(self, name, data="mesh", location=(0.0, 0.0, 0.0), materials=(), **props):
        super().__init__(props)
        self.name, self.data, self.location = name, data, location
        self.material_slots = [SimpleNamespace(material=SimpleNamespace(name=m) if m else None) for m in materials]
        self.users_collection = []
        self.parent = None

    def __eq__(self, other):
        return self is other

    __hash__ = object.__hash__


def item(global_id, position=(0.0, 0.0, 0.0), variant=0, scale=(1.0, 1.0, 1.0), mode=2):
    return SimpleNamespace(global_id=global_id, position=position, variant=variant, scale=scale, mode=mode,
                           rotation_forward=(1.0, 0.0, 0.0), rotation_up=(0.0, 0.0, 1.0))


def court_for(tmp_path, models, definitions, incorrect=(), materials=None, unseen=(), measures=None, marks=None, telescoping=None):
    """A court over a data folder holding `models` (name to the meshes its import gives), and what was imported."""
    (tmp_path / "models").mkdir(exist_ok=True, parents=True)
    for name in models:
        (tmp_path / "models" / f"{name}.ekur").write_bytes(b"m")
    imports = []
    scene = Collection()

    def import_model(path):
        imports.append(path)
        meshes = models[Path(path).stem]
        for mesh in meshes:
            scene.objects.link(mesh)
            mesh.users_collection = [scene]
        return meshes

    blender = SimpleNamespace(
        import_model=import_model, new_object=lambda name, data: Thing(name, data), masters=Collection(), court=Collection(),
        blockers=["-878406789"], incorrect=list(incorrect), quaternion=lambda rows: ("quat", rows), measures=measures,
        moved=lambda position, location, scale, quat, shift=(0.0, 0.0, 0.0): tuple(p + o * s + d for p, o, s, d in zip(position, location, scale, shift)),
        box=lambda mesh: (tuple(mesh.location), tuple(at + side for at, side in zip(mesh.location, mesh.get("size", (1.0, 1.0, 1.0))))))
    return forge.Court(tmp_path, definitions, blender, materials, unseen, marks or (), telescoping), imports, scene


def test_a_model_is_imported_once_and_its_meshes_are_shared_by_every_object_that_shows_it(tmp_path):
    wall = Thing("wall", data="wall mesh")
    court, imports, scene = court_for(tmp_path, {"fo_wall": [wall]}, {"1": {"representations": [rep("fo_wall")]}})

    tally = court.add([item(1, (1.0, 2.0, 3.0)), item(1, (-4.0, 0.0, 3.0), scale=(2.0, 2.0, 2.0))], 30)

    placed = court.blender.court.objects.items
    assert len(imports) == 1
    assert [p.data for p in placed] == ["wall mesh", "wall mesh"]
    assert [p.location for p in placed] == [(1.0, 2.0, 3.0), (-4.0, 0.0, 3.0)]
    assert placed[1].scale == (2.0, 2.0, 2.0) and placed[0].rotation_mode == "QUATERNION"
    assert placed[0].rotation_quaternion == ("quat", forge.IDENTITY)
    assert court.blender.masters.objects.items == [wall] and scene.objects.items == [], "the imported model is kept out of the export"
    assert (tally.objects, tally.placed, tally.skipped, tally.instances, tally.models) == (2, 2, 0, 2, {"fo_wall"})


def test_a_placed_object_says_which_shadow_mesh_is_its_own_and_one_mesh_of_a_part_casts_it(tmp_path):
    halves = [Thing("a", region_name=5, permutation_name=-7), Thing("b", region_name=5, permutation_name=-7), Thing("c", region_name=6, permutation_name=-7)]
    court, _, _ = court_for(tmp_path, {"12": halves}, {"1": {"representations": [rep("12")]}})

    court.add([item(1), item(1, (3.0, 0.0, 0.0))], 30)

    said = [(p[forge.SHADOW_MODEL], p[forge.SHADOW_PART], p[forge.CASTS]) for p in court.blender.court.objects.items]
    assert said == [("12", "5_-7", True), ("12", "5_-7", False), ("12", "6_-7", True)] * 2


def test_a_mesh_keeps_its_own_offset_in_the_model_scaled_with_the_object(tmp_path):
    court, _, _ = court_for(tmp_path, {"m": [Thing("a", location=(1.0, 0.0, 0.5))]}, {"1": {"representations": [rep("m")]}})

    court.add([item(1, (10.0, 0.0, 0.0), scale=(2.0, 1.0, 4.0))], 30)

    assert court.blender.court.objects.items[0].location == (12.0, 0.0, 2.0)


# The sides of the block under a court's walls, as the game's telescoping tag has them: a box 0.2 x 0.8 x 0.8 whose
# model stands on its pivot (z 0 to 0.8) and is 0.2 wide about it (x -0.1 to 0.1)
BLOCK_SIDES = [[0.02336, -0.11675], [0.00004, -0.4], [0.36196, -0.36196]]
BLOCK_LOW = (-0.1, -0.4, 0.0)


def test_a_telescoping_objects_box_grows_about_its_own_point_and_not_about_the_pivot():
    along = forge.telescoped(BLOCK_SIDES, (1.0, 28.125, 3.5248), BLOCK_LOW)

    # Its low side is at 0.36196 - 0.36196 x 3.5248 = -0.914, where the model scaled about its pivot has it at 0
    assert along == pytest.approx((0.00661, 0.00004, -0.91388), abs=1e-5)
    assert forge.telescoped(BLOCK_SIDES, (1.0, 1.0, 1.0), BLOCK_LOW) == pytest.approx((0.00661, 0.00004, 0.0), abs=1e-5), "unscaled, it stands on its pivot"


def test_an_axis_the_table_has_no_side_for_is_left_as_the_model_scaled_about_its_pivot():
    assert forge.telescoped([None, [0.0, -0.2], None], (3.0, 2.0, 5.0), (-0.1, -0.2, 0.0)) == pytest.approx((0.0, 0.0, 0.0))
    assert forge.telescoped([None, [0.0, -0.2], None], (3.0, 2.0, 5.0), (-0.1, -0.3, 0.0)) == pytest.approx((0.0, 0.2, 0.0))


def test_a_telescoping_object_is_placed_where_the_game_builds_it(tmp_path):
    court, _, _ = court_for(tmp_path, {"m": [Thing("block")]}, {"7": {"representations": [rep("m")]}}, telescoping={"7": BLOCK_SIDES},
                            measures={"m": [forge.measure((BLOCK_LOW, (0.1, 0.4, 0.8)), 0, 0)]})

    court.add([item(7, (0.0, 15.0, 48.71), scale=(1.0, 28.125, 3.5248), mode=forge.TELESCOPING)], 30)

    placed = court.blender.court.objects.items[0]
    assert placed.location == pytest.approx((0.00661, 15.00004, 47.79612), abs=1e-5), "its top is 0.8 x 3.5248 above: 50.616"
    assert placed.scale == (1.0, 28.125, 3.5248), "as large as before"


@pytest.mark.parametrize("mode, known", [(2, True), (1, True), (forge.TELESCOPING, False)])
def test_an_object_the_map_does_not_store_as_telescoping_or_the_table_does_not_list_is_placed_about_its_pivot(tmp_path, mode, known):
    court, _, _ = court_for(tmp_path, {"m": [Thing("block")]}, {"7": {"representations": [rep("m")]}},
                            telescoping={"7" if known else "8": BLOCK_SIDES})

    court.add([item(7, (0.0, 15.0, 48.71), scale=(1.0, 28.125, 3.5248), mode=mode)], 30)

    assert court.blender.court.objects.items[0].location == (0.0, 15.0, 48.71)


def test_a_map_object_without_a_mode_is_placed_about_its_pivot(tmp_path):
    court, _, _ = court_for(tmp_path, {"m": [Thing("block")]}, {"7": {"representations": [rep("m")]}}, telescoping={"7": BLOCK_SIDES})
    plain = item(7, (1.0, 2.0, 3.0), scale=(2.0, 2.0, 2.0))
    del plain.mode

    court.add([plain], 30)

    assert court.blender.court.objects.items[0].location == (1.0, 2.0, 3.0)


def test_a_telescoping_object_reaches_within_the_radius_by_where_the_game_builds_it(tmp_path):
    # A beam 1 long on its pivot, scaled to 10: about its pivot it would reach from 35 to 45, but the game grows it
    # about its far end (its low side at 1 - s), so it reaches from 26 to 36
    sides = {"7": [[1.0, -1.0], None, None]}
    court, _, _ = court_for(tmp_path, {"m": [Thing("beam")]}, {"7": {"representations": [rep("m")]}}, telescoping=sides)
    about_pivot, _, _ = court_for(tmp_path, {"m": [Thing("beam")]}, {"7": {"representations": [rep("m")]}}, telescoping={})
    beam = item(7, (35.0, 0.0, 0.0), scale=(10.0, 1.0, 1.0), mode=forge.TELESCOPING)

    assert court.add([beam], 30).placed == 1 and court.blender.court.objects.items[0].location == (26.0, 0.0, 0.0)
    assert about_pivot.add([beam], 30).placed == 0


def test_a_placed_telescoping_object_with_a_band_carries_how_it_is_built_and_others_do_not(tmp_path):
    banded = {"7": [[0.02336, -0.11675, 0.06106, 0.0198], [0.00004, -0.4, 0.00004, 0.0399], [0.36196, -0.36196, 0.27632, 0.0399]], "8": BLOCK_SIDES}
    measures = {"m": [forge.measure((BLOCK_LOW, (0.1, 0.4, 0.8)), 0, 0)]}
    definitions = {"7": {"representations": [rep("m")]}, "8": {"representations": [rep("m")]}}
    court, _, _ = court_for(tmp_path, {"m": [Thing("block")]}, definitions, telescoping=banded, measures=measures)

    court.add([item(7, scale=(1.0, 28.125, 3.5248), mode=forge.TELESCOPING), item(8, scale=(1.0, 28.125, 3.5248), mode=forge.TELESCOPING),
               item(7, scale=(1.0, 28.125, 3.5248))], 30)

    built, sided, plain = court.blender.court.objects.items
    assert built[forge.PIECES] == pytest.approx([v for axis in forge.pieces(banded["7"], (1.0, 28.125, 3.5248), BLOCK_LOW, (0.1, 0.4, 0.8)) for v in axis])
    assert len(built[forge.PIECES]) == 12 and built.scale == (1.0, 28.125, 3.5248), "court.py builds it, after the bakes"
    assert forge.PIECES not in sided and forge.PIECES not in plain


def test_the_table_of_telescoping_objects_has_three_axes_each_with_a_side_or_none():
    table = forge.read_telescoping()

    assert len(table) > 50
    assert all(len(sides) == 3 and all(side is None or len(side) in (2, 4) for side in sides) for sides in table.values())
    assert all(side[3] > 0 for sides in table.values() for side in sides if side is not None and len(side) == 4), "a band has a width"
    assert all(any(side is not None for side in sides) for sides in table.values()), "an object without any side is not listed"
    assert [side[:2] for side in table["-720374419"]] == BLOCK_SIDES


def test_a_table_that_cannot_be_read_lists_nothing(tmp_path):
    assert forge.read_telescoping(tmp_path / "none.json") == {}


def test_objects_beyond_the_radius_are_left_out_and_not_counted(tmp_path):
    court, _, _ = court_for(tmp_path, {"m": [Thing("a")]}, {"1": {"representations": [rep("m")]}})

    tally = court.add([item(1, (31.0, 0.0, 0.0)), item(1, (0.0, 29.0, 500.0))], 30)

    assert (tally.objects, tally.placed) == (1, 1)


def test_an_object_whose_model_file_is_missing_is_skipped_and_named_and_the_rest_are_placed(tmp_path):
    definitions = {"1": {"representations": [rep("here")]}, "2": {"representations": [rep("gone")]}}
    court, _, _ = court_for(tmp_path, {"here": [Thing("a")]}, definitions)

    tally = court.add([item(1), item(2), item(2)], 30)

    assert (tally.objects, tally.placed, tally.skipped) == (3, 1, 2)
    assert (tally.models, tally.missing) == ({"here"}, {"gone"})
    assert tally.problem() is None


def test_an_object_forge_has_no_model_for_is_counted_but_neither_placed_nor_skipped(tmp_path):
    court, _, _ = court_for(tmp_path, {}, {})

    tally = court.add([item(404)], 30)

    assert (tally.objects, tally.placed, tally.skipped) == (1, 0, 0)


def test_blockers_and_objects_without_a_mesh_are_not_placed(tmp_path):
    meshes = [Thing("blocker", materials=[None, "-878406789"]), Thing("empty", data=None), Thing("seen", materials=["paint"])]
    court, _, _ = court_for(tmp_path, {"m": meshes, "b": [Thing("only blocker", materials=["-878406789"])]},
                            {"1": {"representations": [rep("m")]}, "2": {"representations": [rep("b")]}})

    tally = court.add([item(1), item(2)], 30)

    assert [p.name for p in court.blender.court.objects.items] == ["m"]
    assert (tally.placed, tally.instances, tally.models) == (1, 1, {"m", "b"})


def test_an_object_shows_only_the_meshes_of_its_variant(tmp_path):
    meshes = [Thing("red", data="red", permutation_name=5), Thing("blue", data="blue", permutation_name=6)]
    court, _, _ = court_for(tmp_path, {"m": meshes}, {"1": {"representations": [rep("m")]}})

    court.add([item(1, variant=6)], 30)

    assert [p.data for p in court.blender.court.objects.items] == ["blue"]


def test_ekurs_incorrect_objects_show_their_first_model(tmp_path):
    definitions = {"7": {"representations": [rep("first", 1), rep("second", 2)]}}
    court, _, _ = court_for(tmp_path, {"first": [Thing("a")], "second": [Thing("b")]}, definitions, incorrect=[7])

    tally = court.add([item(7, variant=99)], 30)

    assert tally.models == {"first"}


def rock(tmp_path, models, incorrect=()):
    """A court whose object 7 has a small, a medium and a large model and runtime geometry named by variant 50."""
    representations = [rep("small", 1), rep("medium", 2), rep("large", 3), rep("geometry", 50, rtgo=True)]
    return court_for(tmp_path, models, {"7": {"representations": representations}}, incorrect)


def sized(name, size):
    return [Thing(name, size=size)]


def test_a_variant_that_names_runtime_geometry_shows_the_model_of_its_size(tmp_path):
    models = {"small": sized("s", (2.0, 2.0, 1.5)), "medium": sized("m", (9.0, 9.0, 6.0)), "large": sized("l", (18.0, 18.0, 12.0)),
              "geometry": sized("g", (2.1, 2.0, 1.5))}
    court, imports, _ = rock(tmp_path, models, incorrect=[7])

    tally = court.add([item(7, variant=50), item(7, variant=50)], 30)

    assert tally.models == {"small"}, "not Ekur's second model, nor its first for the ids it lists: the one that was measured"
    assert [p.name for p in court.blender.court.objects.items] == ["small", "small"]
    assert [Path(path).stem for path in imports] == ["geometry", "small"], "measured once, and no further than the model that fits"


def test_a_model_is_measured_by_the_meshes_the_variant_shows(tmp_path):
    medium = [Thing("m", size=(9.0, 9.0, 6.0), permutation_name=50), Thing("other biome", size=(2.0, 2.0, 1.5), permutation_name=51)]
    models = {"small": sized("s", (2.0, 2.0, 1.5)), "medium": medium, "large": sized("l", (18.0, 18.0, 12.0)),
              "geometry": sized("g", (9.0, 9.1, 6.0))}
    court, _, _ = rock(tmp_path, models)

    assert court.add([item(7, variant=50)], 30).models == {"medium"}


def test_without_the_runtime_geometry_to_measure_ekurs_choice_stands(tmp_path):
    models = {"small": sized("s", (2.0, 2.0, 1.5)), "medium": sized("m", (9.0, 9.0, 6.0)), "large": sized("l", (18.0, 18.0, 12.0))}
    court, _, _ = rock(tmp_path, models)

    assert court.add([item(7, variant=50)], 30).models == {"medium"}


def test_a_model_the_data_lacks_is_not_one_to_choose(tmp_path):
    court, _, _ = rock(tmp_path, {"medium": sized("m", (9.0, 9.0, 6.0)), "geometry": sized("g", (2.0, 2.0, 1.5))})

    assert court.add([item(7, variant=50)], 30).models == {"medium"}


def test_objects_the_game_never_draws_are_counted_and_not_placed(tmp_path):
    definitions = {"1": {"representations": [rep("wall")]}, "2": {"representations": [rep("blocker")]}}
    court, imports, _ = court_for(tmp_path, {"wall": [Thing("a")], "blocker": [Thing("b")]}, definitions, unseen={"blocker"})

    tally = court.add([item(1), item(2)], 30)

    assert (tally.objects, tally.placed, tally.skipped, tally.models) == (2, 1, 0, {"wall"})
    assert [Path(path).stem for path in imports] == ["wall"]


def test_everything_placed_hangs_under_the_root(tmp_path):
    court, _, _ = court_for(tmp_path, {"m": [Thing("a")]}, {"1": {"representations": [rep("m")]}})
    court.add([item(1), item(1)], 30)
    root = Thing("court", data=None)

    court.root_all(root)

    placed = court.blender.court.objects.items
    assert root in placed and root.parent is None
    assert [p.parent for p in placed if p is not root] == [root, root]


def layer(color=(0.2, 0.4, 0.6), **more):
    return {"index": 0, "disabled": False, "mid_color": list(color), "roughness_white": 0.2, "roughness_black": 0.6,
            "metallic": 0.0, "emissive_amount": 0.0, **more}


def choice(swatch=0, color=255, intensity=1.0, roughness=1.0, override=False, metallic=False, spread=0.0):
    """A layer of a map's own material, as Ekur reads it (its force_metallic is the game's m_overrideMetallic, its
    force_off_metallic the game's m_metallic)."""
    return SimpleNamespace(swatch=swatch, color=color, color_intensity=intensity, color_spread=spread, roughness=roughness,
                           force_metallic=override, force_off_metallic=metallic)


def test_a_look_is_named_after_what_it_looks_like():
    assert forge.Look((1.0, 0.5, 0.0), roughness=0.25, metallic=1.0).name() == "court-ff8000-r25-m100"
    assert forge.Look((0.0, 0.0, 0.0), emissive=(0.0, 1.0, 1.0)).name() == "court-000000-r80-m00-e00ffff"
    assert forge.Look((1.0, 1.0, 1.0), alpha=0.25).name() == "court-ffffff-r80-m00-a25"
    assert forge.Look((0.2, 0.2, 0.2)).name() == forge.Look((0.2, 0.2, 0.2)).name() != forge.Look((0.2, 0.2, 0.3)).name()


def test_a_stored_colour_becomes_linear():
    assert forge.linear(0.0) == pytest.approx(0.0) and forge.linear(1.0) == pytest.approx(1.0)
    assert forge.linear(0.5) == pytest.approx(0.2140, abs=1e-4)
    assert forge.linear(0.04) == pytest.approx(0.04 / 12.92)
    assert forge.linear(7.0) == pytest.approx(1.0) and forge.linear(-1.0) == pytest.approx(0.0)


def test_a_file_the_data_lacks_or_that_is_not_json_reads_as_none(tmp_path):
    (tmp_path / "good.json").write_text('{"a": 1}')
    (tmp_path / "bad.json").write_text("{")

    assert forge.read_json(tmp_path / "good.json") == {"a": 1}
    assert forge.read_json(tmp_path / "bad.json") is None
    assert forge.read_json(tmp_path / "gone.json") is None


def test_a_bitmaps_picture_is_the_plain_one_before_the_one_with_alpha_and_none_when_the_data_lacks_it(tmp_path):
    (tmp_path / "bitmaps").mkdir()
    (tmp_path / "bitmaps" / "5_0_t.png").write_bytes(b"p")
    (tmp_path / "bitmaps" / "6_0.png").write_bytes(b"p")
    (tmp_path / "bitmaps" / "6_0_t.png").write_bytes(b"p")

    assert forge.bitmap_file(tmp_path, 5) == tmp_path / "bitmaps" / "5_0_t.png"
    assert forge.bitmap_file(tmp_path, 6) == tmp_path / "bitmaps" / "6_0.png"
    assert forge.bitmap_file(tmp_path, 7) is None


def test_the_models_of_a_category_are_found_at_any_depth_and_under_its_own_sub_categories():
    def entry(*models):
        return {"id": 1, "representations": [{"model": m} for m in models]}

    categories = [
        {"name": "Biomes", "sub_categories": [
            {"name": "Water", "objects": [entry("plane", -7)], "sub_categories": [{"name": "Deep", "objects": [entry("sea")]}]},
            {"name": "Rocks", "objects": [entry("rock")]}]},
        {"name": "Props", "objects": [entry("crate")], "sub_categories": None}]

    assert forge.category_models(categories, "Water") == {"plane", "-7", "sea"}
    assert forge.category_models(categories, "Lava") == set()
    assert forge.category_models(None, "Water") == set()


def test_a_material_takes_the_style_its_object_names_else_the_lists_default():
    stylelist = {"default_style": {"reference": "plain"}, "styles": {"7": {"reference": "seven"}}}

    assert forge.style_reference(stylelist, 7) == "seven"
    assert forge.style_reference(stylelist, 8) == "plain"
    assert forge.style_reference(None, 7) is None and forge.style_reference({}, 7) is None


def test_an_intention_is_looked_for_in_the_region_then_the_common_region_then_the_globals():
    region = {"layers": {"1": layer((1, 0, 0))}}
    common = {"layers": {"1": layer((0, 1, 0)), "2": layer((0, 0, 1))}}
    entries = {"3": {"fallback": 0, "layer": layer((1, 1, 1))}, "4": {"fallback": 2, "layer": layer((0, 0, 0))}}

    assert forge.intention_layer(1, region, common, entries)["mid_color"] == [1, 0, 0]
    assert forge.intention_layer(2, region, common, entries)["mid_color"] == [0, 0, 1]
    assert forge.intention_layer(3, region, common, entries)["mid_color"] == [1, 1, 1]
    assert forge.intention_layer(4, region, common, entries)["mid_color"] == [0, 0, 1], "through the fallback"
    assert forge.intention_layer(5, region, common, entries) is None
    assert forge.intention_layer(1, None, None, None) is None


def test_fallbacks_that_go_round_end_without_a_layer():
    entries = {"1": {"fallback": 2, "layer": layer()}, "2": {"fallback": 1, "layer": layer()}}

    assert forge.intention_layer(1, None, None, entries) is None


def test_an_old_style_takes_its_regions_layer_of_that_index_instead_of_a_fallback():
    region = {"layers": {"9": layer((1, 0, 0), index=0), "8": layer((0, 1, 0), index=1)}}
    entries = {"4": {"fallback": 2, "layer": layer((0, 0, 0))}}

    assert forge.intention_layer(4, region, None, entries, old=True, index=1)["mid_color"] == [0, 1, 0]
    assert forge.intention_layer(4, region, None, entries, old=True, index=5)["mid_color"] == [0, 0, 0], "else the globals' own"


def info(layers=4, region=10):
    return {"region_name": region, "supported_layers": layers, "stylelist": 1, "base_intention": 100, "mask0_red_intention": 101,
            "mask0_green_intention": 102, "mask0_blue_intention": 103, "mask1_red_intention": 104,
            "mask1_green_intention": 105, "mask1_blue_intention": 106}


def test_a_materials_layers_are_its_base_then_mask_0s_red_green_and_blue():
    coating = {"regions": {"10": {"layers": {"100": layer((1, 0, 0)), "102": layer((0, 1, 0))}},
                           "any": {"layers": {"101": layer((0, 0, 1)), "104": layer((1, 1, 1))}}}}

    layers = forge.style_layers(info(), coating, {}, "any")

    assert [found and found["mid_color"] for found in layers] == [[1, 0, 0], [0, 0, 1], [0, 1, 0], None]
    assert len(forge.style_layers(info(layers=7), coating, {}, "any")) == 7
    assert forge.style_layers(info(), None, {}, "any") == [None] * 4


def test_an_old_style_with_more_layers_in_the_region_than_the_material_supports_gives_them_all():
    coating = {"regions": {"10": {"layers": {str(100 + i): layer(index=i) for i in range(6)}}}}

    assert len(forge.style_layers(info(layers=4), coating, {}, "any", old=True)) == 6
    assert len(forge.style_layers(info(layers=4), coating, {}, "any")) == 4


PALETTE = [(1.0, 1.0, 1.0), (0.0, 0.0, 1.0)]
SWATCHES = {55: layer((1.0, 0.0, 0.0), metallic=0.5), 56: layer((0.0, 1.0, 0.0), emissive_amount=30.0)}
RAMPED = {55: layer((0.5, 0.0, 0.0), top_color=[1.0, 0.0, 0.0], bot_color=[0.0, 0.0, 0.0])}


def test_a_maps_layer_replaces_the_models_with_its_swatch():
    result = forge.forge_layer(layer((0.5, 0.5, 0.5), disabled=True), choice(55), SWATCHES, PALETTE)

    assert result["mid_color"] == [1.0, 0.0, 0.0] and result["metallic"] == pytest.approx(0.5)
    assert result["disabled"] is False, "a layer the map chose is shown"
    assert SWATCHES[55]["mid_color"] == [1.0, 0.0, 0.0], "the swatch itself is not changed"


def test_a_maps_layer_without_a_swatch_keeps_the_models():
    kept = layer((0.5, 0.5, 0.5), disabled=True)

    assert forge.forge_layer(kept, choice(0, color=1), SWATCHES, PALETTE) == kept
    assert forge.forge_layer(kept, choice(999, color=1), SWATCHES, PALETTE) == kept, "a swatch the data does not know"
    assert forge.forge_layer(None, choice(0), SWATCHES, PALETTE) is None


def test_a_maps_colour_replaces_the_swatchs_as_far_as_its_intensity_says():
    assert forge.forge_layer(None, choice(55, color=1), SWATCHES, PALETTE)["mid_color"] == pytest.approx((0.0, 0.0, 1.0))
    assert forge.forge_layer(None, choice(55, color=1, intensity=0.5), SWATCHES, PALETTE)["mid_color"] == pytest.approx((0.5, 0.0, 0.5))
    assert forge.forge_layer(None, choice(55, color=1, intensity=0.0), SWATCHES, PALETTE)["mid_color"] == pytest.approx((1.0, 0.0, 0.0))


@pytest.mark.parametrize("color", [254, 255, 2, -1])
def test_a_colour_that_is_not_one_of_the_palettes_keeps_the_swatchs_own(color):
    assert forge.forge_layer(None, choice(55, color=color), SWATCHES, PALETTE)["mid_color"] == [1.0, 0.0, 0.0]


def test_a_layers_stored_colour_paints_it_whatever_its_index():
    custom = SimpleNamespace(**vars(choice(55, color=255)), rgb=(0.0, 0.5, 1.0))
    assert forge.forge_layer(None, custom, SWATCHES, PALETTE)["mid_color"] == pytest.approx((0.0, 0.5, 1.0)), "a custom colour"
    half = SimpleNamespace(**vars(choice(55, color=255, intensity=0.5)), rgb=(0.0, 0.5, 1.0))
    assert forge.forge_layer(None, half, SWATCHES, PALETTE)["mid_color"] == pytest.approx((0.5, 0.25, 0.5))
    none = SimpleNamespace(**vars(choice(55, color=254)), rgb=None)
    assert forge.forge_layer(None, none, SWATCHES, PALETTE)["mid_color"] == [1.0, 0.0, 0.0], "index 254 stores no colour"
    unpainted = SimpleNamespace(**vars(choice(55, color=1)), rgb=None)
    assert forge.forge_layer(None, unpainted, SWATCHES, PALETTE)["mid_color"] == [1.0, 0.0, 0.0], "the file read and paints nothing: never the palette's"


def test_a_colours_spread_turns_the_ramps_top_and_bottom_apart_in_hue():
    # The game's: the top is the colour turned by the spread in degrees, the bottom turned back by it, the middle the colour
    spread = SimpleNamespace(**vars(choice(55, spread=30.0)), rgb=(0.133, 0.325, 1.0))
    result = forge.forge_layer(None, spread, RAMPED, PALETTE)
    assert result["top_color"] == pytest.approx((0.3745, 0.133, 1.0), abs=1e-3)
    assert result["mid_color"] == pytest.approx((0.133, 0.325, 1.0))
    assert result["bot_color"] == pytest.approx((0.133, 0.7585, 1.0), abs=1e-3)
    half = SimpleNamespace(**vars(choice(55, spread=30.0, intensity=0.5)), rgb=(0.133, 0.325, 1.0))
    assert forge.forge_layer(None, half, RAMPED, PALETTE)["top_color"] == pytest.approx((0.6872, 0.0665, 0.5), abs=1e-3), "over the swatch's own top"
    gray = SimpleNamespace(**vars(choice(55, spread=30.0)), rgb=(0.2, 0.2, 0.2))
    assert forge.forge_layer(None, gray, RAMPED, PALETTE)["top_color"] == pytest.approx((0.2, 0.2, 0.2)), "a gray has no hue to turn"


def test_a_layer_whose_index_says_no_colour_keeps_its_swatchs_own_though_its_file_stores_one():
    # Sigma Stadium's shore (a grass swatch): index 254 beside a stored dark brown, which painted the shore dark
    shore = SimpleNamespace(name=7, layers=[choice(55, color=254)])
    record = {1: {0: 7}, 3: {1: {0: 55}, 2: {0: 0.108, 1: 0.07, 2: 0.015}, 3: 1.0, 10: 254}}
    forge.colour_layers([shore], forge.stored_colours([record], lambda fields: fields))
    assert forge.layer_colour(shore.layers[0], PALETTE) is None
    assert forge.forge_layer(None, shore.layers[0], SWATCHES, PALETTE)["mid_color"] == [1.0, 0.0, 0.0]


def test_the_maps_file_gives_each_layer_of_its_materials_its_stored_colour():
    # The map file's #8 elements as plain data: the id in #1/#0, the layers in #3..#6, a layer's colour in #2 (a zero left out)
    records = [
        {1: {0: -17}, 3: {1: {0: 55}, 2: {0: 0.25, 1: 0.5, 2: 0.75}, 10: 255}, 4: {1: {0: 56}, 2: {1: 0.5, 2: 1.0}, 10: 61},
         5: {1: {0: 56}, 2: {0: 0.1}, 10: 254}, 6: {1: [], 2: [], 10: 255}},
        {1: {0: 9}, 4: {2: {0: 1.0, 1: 1.0, 2: 1.0}}},
        {1: []}, "not a material",
    ]

    colours = forge.stored_colours(records, lambda record: record)

    assert colours == {-17: [(0.25, 0.5, 0.75), (0.0, 0.5, 1.0), None, None], 9: [(1.0, 1.0, 1.0)]}
    materials = [SimpleNamespace(name=-17, layers=[choice(55), choice(56), choice(56), choice(0)]), SimpleNamespace(name=3, layers=[choice(55)])]
    forge.colour_layers(materials, colours)
    assert [layer.rgb for layer in materials[0].layers] == [(0.25, 0.5, 0.75), (0.0, 0.5, 1.0), None, None]
    assert not hasattr(materials[1].layers[0], "rgb"), "a material the file does not describe keeps Ekur's reading"
    assert forge.stored_colours(None, lambda record: record) == {}


@pytest.mark.parametrize("fields, painted", [
    ({2: {0: 0.5}, 9: 1, 10: 254}, None),  # index 254: no colour, whatever is stored
    ({3: 1.0}, None),  # no palette, no index and nothing stored: the swatch's own, not palette colour 0
    ({9: 1, 10: 3}, (0.0, 0.0, 0.0)),  # a palette's index with nothing stored: black (the file leaves zeros out)
    ({2: {0: 1.0, 1: 1.0, 2: 1.0}, 9: 1}, (1.0, 1.0, 1.0)),  # palette colour 0: white
    ({9: 1, 10: 255}, None),  # a palette without an index
    ({2: {1: 0.5}, 10: 255}, (0.0, 0.5, 0.0)),  # a custom colour
])
def test_a_layer_is_painted_with_its_stored_colour_where_the_game_paints_it(fields, painted):
    assert forge.stored_colours([{1: {0: 9}, 3: {1: {0: 55}, **fields}}], lambda record: record) == {9: [painted]}


def test_a_maps_swatch_glows_by_its_intensity_alone():
    # Ekur's dump adds the palette entry's emissive intensity (12, 50) and amount (1): the game's shader reads the first
    glowing = {55: layer(emissive_amount=51.0), 56: layer(emissive_amount=13.0), 57: layer(emissive_amount=30.0)}
    assert [forge.forge_layer(None, choice(k), glowing, PALETTE)["emissive_amount"] for k in (55, 56, 57)] == pytest.approx([50.0, 12.0, 30.0])
    assert forge.forge_layer(layer(emissive_amount=51.0), choice(0), glowing, PALETTE)["emissive_amount"] == pytest.approx(51.0), "the model's own layer"


def test_a_maps_layers_roughness_runs_no_lower_than_the_games_floor_before_it_is_scaled():
    smooth = {55: layer(roughness_black=0.0, roughness_white=1.4)}
    result = forge.forge_layer(None, choice(55, roughness=0.5), smooth, PALETTE)
    assert (result["roughness_black"], result["roughness_white"]) == pytest.approx((0.025, 0.5))


def test_a_maps_layer_scales_the_roughness_and_can_force_metal_on_or_off():
    rough = forge.forge_layer(None, choice(55, roughness=0.5), SWATCHES, PALETTE)

    assert (rough["roughness_white"], rough["roughness_black"]) == pytest.approx((0.1, 0.3))
    assert forge.forge_layer(None, choice(55, roughness=9.0), SWATCHES, PALETTE)["roughness_black"] == pytest.approx(1.0)
    metallic = [forge.forge_layer(None, choice(55, override=o, metallic=m), SWATCHES, PALETTE)["metallic"] for o, m in ((True, True), (True, False), (False, True), (False, False))]
    assert metallic == pytest.approx([1.0, 0.0, 0.5, 0.5]), "overridden: metal or not; not overridden: the swatch's own, whatever the metal says"


def test_a_layer_is_its_middle_colour_the_middle_of_its_roughness_and_its_metal():
    look = forge.layer_look(layer((0.2, 0.4, 0.6), metallic=0.7))

    assert look == forge.Look((0.2, 0.4, 0.6), roughness=0.4, metallic=0.7)
    assert forge.layer_look(layer((2.0, -1.0, 0.5), metallic=3.0)) == forge.Look((1.0, 0.0, 0.5), roughness=0.4, metallic=1.0)


def test_an_emissive_layer_glows_with_its_own_colour_however_strong_the_game_makes_it():
    assert forge.layer_look(layer((0.2, 0.4, 0.6), emissive_amount=51.0)).emissive == (0.2, 0.4, 0.6)
    assert forge.layer_look(layer((0.2, 0.4, 0.6), emissive_amount=0.5)).emissive == pytest.approx((0.1, 0.2, 0.3))
    assert forge.layer_look(layer((0.2, 0.4, 0.6))).emissive == (0.0, 0.0, 0.0)


def test_a_layer_shows_where_its_mask_is_and_no_later_layers_is():
    assert forge.layer_shares([0.5, 0.5], 3) == pytest.approx([0.25, 0.25, 0.5])
    assert forge.layer_shares([0.25], 4) == pytest.approx([0.75, 0.25, 0.0, 0.0]), "a missing mask covers nothing"
    assert forge.layer_shares([0.3, 0.3, 1.0, 0.9], 3) == pytest.approx([0.49, 0.21, 0.3]), "channels beyond the layers do not count"
    assert forge.layer_shares([], 1) == [1.0] and forge.layer_shares([], 0) == []
    assert sum(forge.layer_shares([0.2, 0.7, 0.4, 0.1, 0.9, 0.3], 7)) == pytest.approx(1.0)


def test_a_layered_material_is_painted_with_the_look_that_shows_on_most_of_it():
    floor, lines, trim = layer((0.5, 0.5, 0.5)), layer((0.0, 1.0, 1.0)), layer((1.0, 0.0, 0.0))

    assert forge.main_look([floor, lines, trim], [0.1, 0.2]) == forge.layer_look(floor)
    assert forge.main_look([floor, lines, trim], [0.9, 0.2]) == forge.layer_look(lines)
    assert forge.main_look([floor, lines, trim], [0.9, 0.6]) == forge.layer_look(trim)


def test_a_missing_or_disabled_layer_shows_nowhere_and_hides_nothing_whatever_its_mask_holds():
    floor, off = layer((0.5, 0.5, 0.5)), layer((1.0, 0.0, 0.0), disabled=True)

    assert forge.main_look([floor, layer((0, 1, 1)), None, off], [0.2, 1.0, 1.0]) == forge.layer_look(floor)
    assert forge.main_look([off, None], [1.0]) is None
    assert forge.main_look([], []) is None


def test_layers_that_look_the_same_count_together():
    glow, metal = layer((0.0, 1.0, 1.0)), layer((0.1, 0.1, 0.1))

    # glow shows on 0.36 and 0.24 of it, metal on 0.4
    assert forge.main_look([glow, dict(glow), metal], [0.4, 0.4]) == forge.layer_look(glow)


class Paints:
    """What court.py gives Materials of Blender, with the mean of each picture by its bitmap and the surface of each
    slot of a mesh (1 m2 a slot unless told)."""

    any_region = "any"

    def __init__(self, means=None, surface=None):
        self.means = means or {}
        self.surface = surface or {}
        self.read, self.made, self.painted, self.baked, self.tiled = [], [], [], [], []

    def image_mean(self, path):
        self.read.append(Path(path).name)
        return self.means.get(Path(path).name)

    def new_tiled(self, name, look, tiles, distance=0.0):
        self.made.append(name)
        return SimpleNamespace(name=name, look=look, tiles=tiles, distance=distance)

    def tile(self, instance, tiles, scale):
        self.tiled.append((instance, tiles, scale))

    def new_material(self, name, look, pictures=None, glow=1.0):
        self.made.append(name)
        return SimpleNamespace(name=name, look=look, pictures=pictures, glow=glow)

    def paint(self, instance, slot, material):
        self.painted.append((instance, slot, material))

    def areas(self, mesh, scale):
        return [area * scale[0] for area in self.surface.get(mesh.name, [1.0] * max(len(mesh.material_slots), 1))]

    def bake(self, mesh, graphs, size, glow, work=None):
        self.baked.append((mesh.name, graphs, size, glow))
        return f"pictures {len(self.baked)}"


def data_with(tmp_path, materials=None, bitmaps=(), forge_materials=None, stylelists=None, styles=None, entries=None):
    for folder in ("materials", "bitmaps", "stylelists", "styles"):
        (tmp_path / folder).mkdir(exist_ok=True)
    for name, material in (materials or {}).items():
        (tmp_path / "materials" / f"{name}.json").write_text(json.dumps(material))
    for name in bitmaps:
        (tmp_path / "bitmaps" / name).write_bytes(b"p")
    for name, stylelist in (stylelists or {}).items():
        (tmp_path / "stylelists" / f"{name}.json").write_text(json.dumps(stylelist))
    for name, style in (styles or {}).items():
        (tmp_path / "styles" / f"{name}.json").write_text(json.dumps(style))
    (tmp_path / "forge_materials.json").write_text(json.dumps(forge_materials or {}))
    (tmp_path / "globals.json").write_text(json.dumps({"entries": entries or {}}))
    return tmp_path


def layered(textures=None, layers=4):
    return {"shader_type": "Layered", "alpha_blend_mode": "Opaque", "textures": textures or {}, "style_info": info(layers)}


STYLES = {"plain": {"regions": {"10": {"layers": {"100": layer((0.5, 0.5, 0.5)), "101": layer((0.0, 1.0, 1.0), metallic=1.0), "102": layer((1.0, 0.0, 0.0))}}}},
          "seven": {"regions": {"10": {"layers": {"100": layer((0.1, 0.1, 0.1), roughness_white=1.0, roughness_black=1.0)}}}}}
STYLELISTS = {"1": {"default_style": {"reference": "plain"}, "styles": {"7": {"reference": "seven"}}}}


def test_a_layered_material_is_baked_from_its_graph_with_the_roughness_and_metal_of_the_layer_that_shows_most(tmp_path):
    data = data_with(tmp_path, {"5": layered({"Mask0": 20})}, ["20_0.png"], stylelists=STYLELISTS, styles=STYLES)
    materials = forge.Materials(data, None, None, Paints({"20_0.png": (0.9, 0.1, 1.0, 1.0)}))

    paint = materials.paint_of("5", 0, 0)

    assert paint.graph == forge.Graph("5", 0, 0, False, uneven=True) and paint.real, "its second layer is metal, its first is not"
    assert paint.look == forge.Look((1.0, 1.0, 1.0), roughness=0.4, metallic=1.0), "white under the picture; mask 0's red covers most"
    assert materials.paint_of("5", 7, 0).graph == forge.Graph("5", 7, 0, False), "in the style the object names"
    assert materials.paint_of("5", 7, 0).look.roughness == pytest.approx(1.0)


def test_a_layered_material_whose_style_the_data_lacks_is_neutral_and_not_real(tmp_path):
    data = data_with(tmp_path, {"5": layered()}, stylelists={"1": {}}, styles=STYLES)

    paint = forge.Materials(data, None, None, Paints()).paint_of("5", 0, 0)

    assert (paint.look, paint.real, paint.graph) == (forge.NEUTRAL, False, None)
    assert "style" in paint.why


def test_a_maps_own_material_repaints_the_layers_blender_puts_in_the_graph(tmp_path):
    swatches = {"Glow": {"name": 56, "layer": layer((0.0, 1.0, 0.0), emissive_amount=30.0)}, "Grime": {"name": 77, "layer": layer((0.1, 0.1, 0.1))}}
    data = data_with(tmp_path, {"5": layered()}, forge_materials={"layers": swatches, "colors": [[1, 1, 1], [0, 0, 1]]},
                     stylelists=STYLELISTS, styles=STYLES)
    custom = [SimpleNamespace(name=900, layers=[choice(56, color=1), choice(0)], grime=77, grime_amount=0.5, scratch_amount=0.25)]
    materials = forge.Materials(data, None, custom, Paints())

    assert materials.paint_of("5", 0, 900).graph == forge.Graph("5", 0, 900, True, 30.0), "the swatch glows, 30 times its colour"
    assert materials.paint_of("5", 0, 0).graph == forge.Graph("5", 0, 0, False), "an object with no material of the map's"
    assert materials.paint_of("5", 0, 12345) is materials.paint_of("5", 0, 0), "nor one the map does not hold"
    repainted = materials.repaint(900, 0, layer((0.5, 0.5, 0.5)))
    assert repainted["mid_color"] == (0.0, 0.0, 1.0) and repainted["emissive_amount"] == pytest.approx(1.0), "glows with its colour at most"
    assert materials.repaint(900, 1, layer((0.5, 0.5, 0.5)))["mid_color"] == [0.5, 0.5, 0.5], "no swatch chosen"
    assert materials.repaint(900, 5, None) is None and materials.repaint(0, 0, None) is None
    assert materials.repaint(0, 0, layer((0.5, 0.5, 0.5), emissive_amount=13.0))["emissive_amount"] == pytest.approx(1.0)
    assert materials.repainted(900, 0, layer((0.5, 0.5, 0.5)))["emissive_amount"] == pytest.approx(30.0), "the game's own amount"
    assert materials.repaint(900, 0, layer((0.5, 0.5, 0.5)), 30.0)["emissive_amount"] == pytest.approx(1.0), "over its material's strength"
    assert materials.repaint(900, 0, layer((0.5, 0.5, 0.5)), 60.0)["emissive_amount"] == pytest.approx(0.5), "beside a layer twice as bright"
    style = {"grime_swatch": layer((0.9, 0.9, 0.9)), "grime_amount": 1.0, "scratch_amount": 1.0, "regions": {}}
    assert materials.restyle(0, style) is style
    assert materials.restyle(900, style) == {"grime_swatch": layer((0.1, 0.1, 0.1)), "grime_amount": 0.5, "scratch_amount": 0.25, "regions": {}}


def test_a_map_material_without_a_grime_swatch_keeps_the_styles():
    style = {"grime_swatch": layer((0.9, 0.9, 0.9)), "grime_amount": 1.0, "scratch_amount": 1.0}
    custom = SimpleNamespace(grime=0, grime_amount=0.0, scratch_amount=0.5)

    assert forge.restyle(style, custom, {}) == {"grime_swatch": layer((0.9, 0.9, 0.9)), "grime_amount": 0.0, "scratch_amount": 0.5}


def test_a_maps_colour_replaces_all_three_colours_of_the_swatchs_gradient():
    swatch = layer((0.2, 0.2, 0.2), top_color=(1.0, 1.0, 1.0), bot_color=(0.0, 0.0, 0.0))

    repainted = forge.forge_layer(None, choice(5, color=0, intensity=0.5), {5: swatch}, [(0.0, 0.0, 1.0)])

    assert repainted["top_color"] == (0.5, 0.5, 1.0) and repainted["bot_color"] == (0.0, 0.0, 0.5)
    assert repainted["mid_color"] == pytest.approx((0.1, 0.1, 0.6))


def test_a_materials_glow_strength_is_its_brightest_shown_layers_amount_and_a_picture_holds_the_glow_over_it():
    dim, bright, off = layer(emissive_amount=13.0), layer(emissive_amount=51.0), layer(emissive_amount=80.0, disabled=True)
    assert forge.glow_strength([dim, None, bright, off]) == pytest.approx(51.0), "a disabled or missing layer does not count"
    assert forge.glow_strength([layer(), layer(emissive_amount=0.5)]) == pytest.approx(1.0), "never under 1: a faint glow is the picture's"
    assert forge.glow_strength([]) == pytest.approx(1.0)
    assert forge.picture_glow(dim, 51.0)["emissive_amount"] == pytest.approx(13.0 / 51.0), "unlike amounts keep their ratio"
    assert forge.picture_glow(bright, 51.0)["emissive_amount"] == pytest.approx(1.0)
    assert forge.picture_glow(bright, 13.0)["emissive_amount"] == pytest.approx(1.0), "its own colour at most"
    assert forge.picture_glow(bright)["emissive_amount"] == pytest.approx(1.0), "without a strength the amount is lost"
    faint = layer(emissive_amount=0.5)
    assert forge.picture_glow(faint) is faint and forge.picture_glow(faint, 1.0) is faint and forge.picture_glow(None, 5.0) is None
    assert forge.picture_glow(layer(), 51.0)["emissive_amount"] == pytest.approx(0.0)


def test_a_material_of_one_colour_picture_is_baked_and_may_glow(tmp_path):
    diffuse = {"shader_type": "Diffuse", "alpha_blend_mode": "Opaque", "textures": {"Color": 30, "Emissive": 32},
               "diffuse_info": {"roughness_white": 0.2, "roughness_black": 0.6, "metallic_white": 1.0, "metallic_black": 0.0}}
    data = data_with(tmp_path, {"5": diffuse, "6": {**diffuse, "textures": {"Color": 31}}, "7": {**diffuse, "textures": {}},
                                "8": {**diffuse, "textures": {"Color": 30}, "diffuse_info": None}}, ["30_0_t.png"])
    materials = forge.Materials(data, None, None, Paints())

    assert materials.paint_of("5", 9, 0) == forge.Paint(forge.Look((1.0, 1.0, 1.0), roughness=0.4, metallic=0.5), "baked from its colour picture", True,
                                                        forge.Graph("5", 0, 0, True))
    assert materials.paint_of("8", 0, 0).graph == forge.Graph("8", 0, 0, False)
    for lacking in ("6", "7"):
        assert (materials.paint_of(lacking, 0, 0).look, materials.paint_of(lacking, 0, 0).real) == (forge.NEUTRAL, False)


def test_a_balls_stand_wears_the_one_layer_its_masks_show_and_its_lamps_are_out(tmp_path):
    lamp = {"shader_type": "Diffuse", "alpha_blend_mode": "Opaque", "textures": {"Color": 30, "Emissive": 32}}
    unknown = {"shader_type": "Unknown", "alpha_blend_mode": "Opaque", "textures": {}}
    data = data_with(tmp_path, {"-568993295": lamp, "-981992482": unknown, "-1303051040": unknown}, ["30_0_t.png"])
    materials = forge.Materials(data, None, None, Paints())

    assert materials.paint_of("-568993295", 0, 0).graph == forge.Graph("-568993295", 0, 0, False)
    middle, rim = (materials.paint_of(name, 0, 0) for name in ("-981992482.001", "-1303051040"))
    assert middle.look == forge.Look((0.0648, 0.0648, 0.0648), 0.45) and rim.look == forge.Look((0.0953, 0.0887, 0.0561), 0.31)
    assert middle.real and rim.real and middle.graph is None


def test_a_flags_plate_wears_its_metals_and_not_the_neutral_grey(tmp_path):
    names = ("2028492292", "524624993", "1674640730", "2024776256")
    data = data_with(tmp_path, {name: {"shader_type": "Unknown", "alpha_blend_mode": "Opaque", "textures": {}} for name in names}, [])
    materials = forge.Materials(data, None, None, Paints())

    dark, trim, detail, olive = (materials.paint_of(name, 0, 0) for name in names)
    assert dark.look == forge.Look((0.0648, 0.0648, 0.0648), 0.48)
    assert trim.look == detail.look == forge.Look((0.1812, 0.1946, 0.1946), 0.43)
    assert olive.look == forge.Look((0.0953, 0.0887, 0.0561), 0.31)
    assert all(paint.real for paint in (dark, trim, detail, olive))


def test_a_layered_level_material_is_baked(tmp_path):
    data = data_with(tmp_path, {"5": {"shader_type": "LayeredLevel", "alpha_blend_mode": "Opaque", "textures": {}}})

    assert forge.Materials(data, None, None, Paints()).paint_of("5", 3, 0).graph == forge.Graph("5", 3, 0, False)


def test_a_self_illuminated_material_glows_with_its_colour(tmp_path):
    glow = {"shader_type": "SelfIllum", "alpha_blend_mode": "Additive", "textures": {}, "illum_info": {"color": [0.0, 0.5, 1.0], "intensity": 0.5, "opacity": 1.0}}
    data = data_with(tmp_path, {"5": glow})

    paint = forge.Materials(data, None, None, Paints()).paint_of("5", 0, 0)

    assert paint.look == forge.Look((0.0, 0.5, 1.0), emissive=(0.0, 0.25, 0.5)) and paint.real and paint.graph is None


@pytest.mark.parametrize("kind", ["Decal", "ColorDecal", "ColorTintDecal"])
def test_a_decal_is_not_shown(tmp_path, kind):
    data = data_with(tmp_path, {"5": {"shader_type": kind, "alpha_blend_mode": "DecalAlphaBlend", "textures": {}}})

    assert forge.Materials(data, None, None, Paints()).paint_of("5", 0, 0) is None


def test_a_material_the_data_does_not_describe_is_a_neutral_grey_and_never_real(tmp_path):
    data = data_with(tmp_path, {"5": {"shader_type": "Unknown", "alpha_blend_mode": "Opaque", "textures": {}},
                                "6": {"shader_type": "Unknown", "alpha_blend_mode": "AlphaBlend", "textures": {}},
                                "8": {"shader_type": "Layered", "alpha_blend_mode": "Opaque", "textures": {}, "style_info": None},
                                forge.STAND_INS[0]: {"shader_type": "Diffuse", "alpha_blend_mode": "Opaque", "textures": {"Color": 30}}}, ["30_0.png"])
    materials = forge.Materials(data, None, None, Paints())

    assert materials.paint_of("5", 0, 0) == forge.Paint(forge.NEUTRAL, "its shader is not in the data (Unknown, Opaque)", False)
    assert materials.paint_of("6", 0, 0).look == forge.SEE_THROUGH and not materials.paint_of("6", 0, 0).real
    assert forge.SEE_THROUGH.color == forge.NEUTRAL.color and forge.SEE_THROUGH.alpha < 1, "see-through, and no colour of its own"
    assert materials.paint_of("7", 0, 0) == forge.Paint(forge.NEUTRAL, "not in the data", False)
    assert (materials.paint_of("8", 0, 0).look, materials.paint_of("8", 0, 0).real) == (forge.NEUTRAL, False)
    stand_in = materials.paint_of(forge.STAND_INS[0], 0, 0)
    assert (stand_in.look, stand_in.real, stand_in.graph) == (forge.NEUTRAL, False, None), "the game's missing-material picture is not a look"
    assert "stand-in" in stand_in.why


def test_a_paint_is_decided_once_for_a_material_whatever_number_blender_gave_its_copy(tmp_path):
    data = data_with(tmp_path, {"5": layered({"Mask0": 20})}, ["20_0.png"], stylelists=STYLELISTS, styles=STYLES)
    paints = Paints({"20_0.png": (0.9, 0.1, 1.0, 1.0)})
    materials = forge.Materials(data, None, None, paints)

    assert materials.paint_of("5", 0, 0) is materials.paint_of("5.001", 0, 0)
    assert paints.read == ["20_0.png"], "the mask is read once"
    assert len(materials.paints) == 1


def test_everything_that_looks_the_same_shares_one_material_and_a_baked_one_is_its_skins():
    materials = forge.Materials("nowhere", None, None, Paints())

    first = materials.material(forge.Look((0.2, 0.2, 0.2)))
    again = materials.material(forge.Look((0.2, 0.2, 0.2)))
    other = materials.material(forge.Look((0.2, 0.2, 0.2), metallic=1.0))
    baked = materials.material(forge.Look((1.0, 1.0, 1.0)), "pictures", 3)

    assert first is again and other is not first
    assert materials.blender.made == ["court-333333-r80-m00", "court-333333-r80-m100", "court-ffffff-r80-m00-t3"]
    assert first.look == forge.Look((0.2, 0.2, 0.2)) and first.pictures is None and baked.pictures == "pictures"
    assert materials.material(forge.Look((1.0, 1.0, 1.0)), "pictures", 3) is baked


WATER = [{"name": "Biomes", "sub_categories": [{"name": "Water", "objects": [{"id": 1, "representations": [{"model": "sea"}]}]}]}]


def test_a_water_object_and_a_mesh_without_a_material_are_neutral_and_not_real(tmp_path):
    materials = forge.Materials(data_with(tmp_path), WATER, None, Paints())

    assert materials.paints_of(Thing("plane"), {"model": "sea"}, item(1)) == [forge.WATER]
    assert materials.paints_of(Thing("plane", materials=["a", "b"]), {"model": "sea"}, item(1)) == [forge.WATER, forge.WATER]
    assert materials.paints_of(Thing("crate"), {"model": "crate"}, item(1)) == [forge.NO_MATERIAL]
    assert [paint.why for paint in materials.paints_of(Thing("crate", materials=[None, "gone"]), {"model": "crate"}, item(1))] == ["the mesh has no material", "not in the data"]
    assert forge.WATER.look == forge.NO_MATERIAL.look == forge.NEUTRAL and not forge.WATER.real and not forge.NO_MATERIAL.real


@pytest.mark.parametrize("area, size", [(0.0, 64), (-1.0, 64), (4.0, 64), (4.1, 128), (100.0, 512), (1024.0, 1024), (1e9, 1024)])
def test_a_picture_is_as_large_as_its_surface_needs_within_limits(area, size):
    assert forge.picture_size(area) == size


def test_the_exporter_writes_one_glb_of_the_selected_objects_with_jpeg_pictures_and_compresses_only_when_asked():
    options = forge.export_options("out.glb", False)

    assert (options["filepath"], options["export_format"], options["use_selection"]) == ("out.glb", "GLB", True)
    assert options["export_materials"] == "EXPORT"
    assert (options["export_image_format"], options["export_texcoords"], options["export_vertex_color"]) == ("JPEG", True, "NONE")
    assert 0 < options["export_jpeg_quality"] <= 100
    assert options["export_draco_mesh_compression_enable"] is False
    assert forge.export_options("out.glb", True)["export_draco_mesh_compression_enable"] is True


DECAL = {"shader_type": "Decal", "alpha_blend_mode": "DecalAlphaBlend", "textures": {}}
UNKNOWN = {"shader_type": "Unknown", "alpha_blend_mode": "Opaque", "textures": {}}


def dressed(tmp_path, paints, meshes, objects):
    """A court of object 1 (model m, the meshes) placed as the items say, with two map materials: what was placed."""
    swatches = {"Red": {"name": 55, "layer": layer((1.0, 0.0, 0.0))}, "Green": {"name": 56, "layer": layer((0.0, 1.0, 0.0), emissive_amount=2.0)}}
    data = data_with(tmp_path, {"5": layered(), "6": UNKNOWN, "9": DECAL}, forge_materials={"layers": swatches, "colors": []}, stylelists=STYLELISTS, styles=STYLES)
    custom = [SimpleNamespace(name=900, layers=[choice(55)], grime=0, grime_amount=0.0, scratch_amount=0.0),
              SimpleNamespace(name=901, layers=[choice(56)], grime=0, grime_amount=0.0, scratch_amount=0.0)]
    materials = forge.Materials(data, None, custom, paints)
    court, _, _ = court_for(tmp_path, {"m": meshes}, {"1": {"representations": [rep("m")]}}, materials=materials)
    items = []
    for material_id, scale in objects:
        items.append(item(1, scale=(scale, scale, scale)))
        items[-1].material_id = material_id
    tally = court.add(items, 30)
    return court.blender.court.objects.items, materials, tally


def test_each_instance_is_painted_on_its_own_object_and_a_skin_is_baked_once_for_the_objects_that_wear_it(tmp_path):
    paints = Paints(surface={"wall": [10.0, 1.0, 5.0]})
    wall = Thing("wall", materials=["5", "9", "6"])

    placed, materials, tally = dressed(tmp_path, paints, [wall], [(900, 1.0), (901, 1.0), (0, 1.0), (900, 3.0)])

    assert [p.data for p in placed] == ["mesh"] * 4, "the mesh stays shared"
    flat = [(placed.index(instance), slot, material.name) for instance, slot, material in paints.painted]
    assert flat == [(i, slot, name) for i in range(4) for slot, name in ((1, "court-000000-r80-m00-a00"), (2, "court-808080-r80-m00"))], \
        "the decal beside the paint is there, and not seen; the unknown one is grey; the baked slot waits for its picture"
    assert paints.baked == []

    assert materials.bake() == 3
    assert paints.baked == [("wall", {0: forge.Graph("5", 0, 900, False)}, 256, False), ("wall", {0: forge.Graph("5", 0, 901, True, 2.0)}, 128, True),
                            ("wall", {0: forge.Graph("5", 0, 0, False)}, 128, False)], "as large as the largest object that wears it needs"
    baked = [(placed.index(instance), slot, material.name, material.pictures) for instance, slot, material in paints.painted[8:]]
    assert baked == [(0, 0, "court-ffffff-r40-m00-t0", "pictures 1"), (3, 0, "court-ffffff-r40-m00-t0", "pictures 1"),
                     (1, 0, "court-ffffff-r40-m00-t1", "pictures 2"), (2, 0, "court-ffffff-r40-m00-t2", "pictures 3")]
    assert wall.material_slots[0].material.name == "5", "the model's own materials are left as imported"
    assert tally.instances == 4
    glows = {material.name: material.glow for _, _, material in paints.painted[8:]}
    assert glows == {"court-ffffff-r40-m00-t0": 1.0, "court-ffffff-r40-m00-t1": 2.0, "court-ffffff-r40-m00-t2": 1.0}, \
        "the material multiplies back what its picture holds the glow over"


def test_a_graphs_strength_is_that_of_the_layers_as_the_map_repaints_them(tmp_path):
    swatches = {"Dim": {"name": 55, "layer": layer((1.0, 0.0, 0.0), emissive_amount=13.0)}, "Bright": {"name": 56, "layer": layer((0.0, 1.0, 0.0), emissive_amount=51.0)}}
    data = data_with(tmp_path, {"5": layered(), "7": layered()}, forge_materials={"layers": swatches, "colors": []}, stylelists=STYLELISTS,
                     styles={**STYLES, "seven": {"regions": {"10": {"layers": {"100": layer((0.1, 0.1, 0.1), emissive_amount=51.0)}}}}})
    custom = [SimpleNamespace(name=900, layers=[choice(55)], grime=0, grime_amount=0.0, scratch_amount=0.0)]
    materials = forge.Materials(data, None, custom, Paints())
    assert materials.paint_of("5", 0, 900).graph.strength == pytest.approx(12.0) and materials.paint_of("7", 7, 900).graph.strength == pytest.approx(12.0)
    assert materials.paint_of("7", 7, 0).graph.strength == pytest.approx(51.0), "the style's own layer"


class Coated(Paints):
    """Paints whose Blender reads coatings: graph custom 900's as coating 0, 901's as none (not the layered shader)."""

    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        self.asked = []

    def coating(self, mesh, graph, far):
        self.asked.append((mesh.name, graph.custom))
        self.far = [*getattr(self, "far", []), far]
        return {900: 0, 901: -1}.get(graph.custom, 1)


def test_a_far_surface_that_fills_a_view_is_said_to_be_far_when_its_coating_is_read(tmp_path):
    paints = Coated(surface={"tower": [14000.0]})
    placed, materials, _ = dressed(tmp_path, paints, [Thing("tower", materials=["5"])], [(900, 1.0)])
    placed[0]["distance"] = 113.0

    materials.bake()

    assert (paints.asked, paints.far) == ([("tower", 900)], [True])


def test_a_near_baked_surface_wears_a_material_named_for_its_coating_and_a_far_one_its_bake_alone(tmp_path):
    paints = Coated(surface={"wall": [10.0, 1.0, 5.0]})
    placed, materials, _ = dressed(tmp_path, paints, [Thing("wall", materials=["5", "9", "6"])], [(900, 1.0), (901, 1.0), (0, 1.0)])
    placed[2]["distance"] = forge.COATED_METERS + 1

    materials.bake()

    baked = sorted((placed.index(instance), material.name) for instance, slot, material in paints.painted[6:])
    assert baked == [(0, "court-ffffff-r40-m00-t0|coating:0"), (1, "court-ffffff-r40-m00-t1"), (2, "court-ffffff-r40-m00-t2")], \
        "a coating's material is its skin's, named for the coating; one the graph has none of, or a far one, is the bake's"
    assert paints.asked == [("wall", 900), ("wall", 901)], "a far surface's coating is not read"
    assert paints.far == [False, False]
    assert [forge.coated(d) for d in (0.0, forge.NEAR_METERS, forge.NEAR_METERS + 0.1)] == [True, True, False]


def test_a_far_surface_that_fills_a_view_wears_its_coating_too(tmp_path):
    # A tower's 14,000 m2, 113 m off, is as large there as the largest picture a far surface may have; a block's 400 m2 is not
    assert forge.coated(113.0, 14000.0) and forge.fills_view(14000.0, 113.0)
    assert not forge.coated(113.0, 400.0) and not forge.coated(113.0) and not forge.coated(113.0, 0.0)
    assert forge.fills_view(100.0, 20.0) and not forge.fills_view(100.0, 20.1) and not forge.fills_view(100.0, 0.0)
    paints = Coated(surface={"tower": [14000.0], "block": [400.0]})
    placed, materials, _ = dressed(tmp_path, paints, [Thing("tower", materials=["5"]), Thing("block", materials=["5"])], [(900, 1.0), (900, 1.0)])
    for instance in placed:
        instance["distance"] = 113.0

    materials.bake()

    assert sorted({material.name for _, _, material in paints.painted}) == ["court-ffffff-r40-m00-t0|coating:0", "court-ffffff-r40-m00-t1"], \
        "the tower's material is named for its coating, the block's is its bake's"
    assert paints.asked == [("tower", 900)], "the block's coating is not read"


def test_a_blender_without_coatings_bakes_as_it_did(tmp_path):
    paints = Paints(surface={"wall": [10.0, 1.0, 5.0]})
    placed, materials, _ = dressed(tmp_path, paints, [Thing("wall", materials=["5", "9", "6"])], [(900, 1.0)])

    materials.bake()

    assert [material.name for _, _, material in paints.painted[2:]] == ["court-ffffff-r40-m00-t0"]


def test_the_report_says_how_much_of_the_surface_is_the_games_own_look_material_by_material(tmp_path):
    paints = Paints(surface={"wall": [10.0, 1.0, 5.0], "post": [2.0]})

    _, materials, _ = dressed(tmp_path, paints, [Thing("wall", materials=["5", "9", "6"]), Thing("post")], [(900, 1.0), (0, 2.0)])

    assert materials.report() == ["ISR_COURT_MATERIAL real 30 5 baked from its layers",
                                  "ISR_COURT_MATERIAL fallback 15 6 its shader is not in the data (Unknown, Opaque)",
                                  "ISR_COURT_MATERIAL fallback 6 - the mesh has no material",
                                  "ISR_COURT_SURFACE real 30 fallback 21"]


def test_a_mesh_of_decals_only_is_not_placed(tmp_path):
    data = data_with(tmp_path, {"9": DECAL})
    meshes = [Thing("sticker", data="sticker", materials=["9", "9.001"]), Thing("body", data="body", materials=["gone"])]
    court, _, _ = court_for(tmp_path, {"m": meshes, "d": [Thing("sticker", materials=["9"])]},
                            {"1": {"representations": [rep("m")]}, "2": {"representations": [rep("d")]}},
                            materials=forge.Materials(data, None, None, Paints()))

    tally = court.add([item(1), item(2)], 30)

    assert [p.data for p in court.blender.court.objects.items] == ["body"]
    assert (tally.placed, tally.instances) == (1, 1)


def test_the_models_of_the_objects_of_a_name_are_found_in_any_category():
    categories = [{"name": "Gameplay", "objects": [{"name": "Ball", "representations": [{"model": "b"}, {"model": 7}]}, {"name": "Flag", "representations": [{"model": "f"}]}],
                   "sub_categories": [{"name": "Deep", "objects": [{"name": "Ball", "representations": [{"model": "c"}]}, {"name": "Ball"}]}]}]

    assert forge.named_models(categories, "Ball") == {"b", "7", "c"}
    assert forge.named_models(categories, "Hoop") == set() and forge.named_models(None, "Ball") == set()
    assert forge.BALL == "Generic Ball"


def probe(data, name, shader, fields, textures=None, rows=45):
    """A material as the dumper's research mode writes it: `fields` {byte offset: floats} in a buffer of zeros,
    `textures` {byte offset: bitmap}, each bitmap with a picture among the probe's own."""
    constants = [0.0] * (rows * 4)
    for offset, values in fields.items():
        constants[offset // 4:offset // 4 + len(values)] = values
    for folder in ("materials", "bitmaps"):
        (data / "probe" / folder).mkdir(parents=True, exist_ok=True)
    for bitmap in (textures or {}).values():
        (data / "probe" / "bitmaps" / f"{bitmap}_0.png").write_bytes(b"p")
    found = {"shader": shader, "post_process": [{"constants": [constants[i:i + 4] for i in range(0, len(constants), 4)],
                                                 "textures": [{"bitmap": bitmap, "parameter_index": offset} for offset, bitmap in (textures or {}).items()]}]}
    (data / "probe" / "materials" / f"{name}.json").write_text(json.dumps(found))
    return data


def test_a_probed_material_is_its_constants_by_byte_offset_and_its_textures_by_theirs():
    probed = forge.read_probed({"shader": 5, "post_process": [{"constants": [[1, 2, 3, 4], [5, 6, 7, 8]], "textures": [{"bitmap": 30, "parameter_index": 40}]}]})

    assert probed == forge.Probed(5, (1.0, 2.0, 3.0, 4.0, 5.0, 6.0, 7.0, 8.0), {40: 30})
    assert probed.at(4, 3) == (2.0, 3.0, 4.0) and probed.at(16) == (5.0,) and probed.one(28) == pytest.approx(8.0)
    assert probed.at(24, 3) is None and probed.one(32) is None, "the buffer ends before them"


@pytest.mark.parametrize("found", [None, {}, {"post_process": []}, {"post_process": [{"constants": []}]}])
def test_a_material_the_probe_holds_no_constants_of_is_not_read(found):
    assert forge.read_probed(found) is None


def test_a_gradient_runs_from_its_bottom_colour_through_the_middle_one_to_the_top_one():
    bottom, mid, top = (0.0, 0.0, 0.0), (0.2, 0.4, 0.6), (1.0, 1.0, 1.0)

    assert forge.gradient(bottom, mid, top, 0.0) == pytest.approx(bottom)
    assert forge.gradient(bottom, mid, top, 0.5) == pytest.approx(mid)
    assert forge.gradient(bottom, mid, top, 1.0) == pytest.approx(top)
    assert forge.gradient(bottom, mid, top, 0.25) == pytest.approx((0.1, 0.2, 0.3))
    assert forge.gradient(bottom, mid, top, 0.75) == pytest.approx((0.6, 0.7, 0.8))


def test_a_colour_picture_stores_its_gradient_srgb_encoded_level_by_level():
    table = forge.gradient_picture((0.0, 0.0, 0.0), (0.5, 0.5, 0.5), (1.0, 1.0, 1.0))

    assert len(table) == forge.STEPS == 256
    assert table[0] == pytest.approx((0.0, 0.0, 0.0)) and table[255] == pytest.approx((1.0, 1.0, 1.0))
    assert all(forge.linear(stored) == pytest.approx(level / 255, abs=1e-6) for level, (stored, _, _) in enumerate(table)), "what is stored reads back as the gradient"
    assert forge.encoded(0.002) == pytest.approx(0.002 * 12.92) and forge.encoded(2.0) == pytest.approx(1.0)


def test_a_normal_texel_gets_its_z_back_its_y_turned_over_and_the_materials_strength():
    assert forge.normal_texel(0.5, 0.5, 1.0) == pytest.approx((0.5, 0.5, 1.0)), "flat"
    x, y, z = forge.normal_texel(0.8, 0.5, 1.0)
    assert (x, y) == pytest.approx((0.8, 0.5)) and (z * 2 - 1) == pytest.approx(math.sqrt(1 - 0.6 ** 2))
    assert forge.normal_texel(0.5, 0.8, 1.0)[1] == pytest.approx(0.2), "the game's y points down the picture"
    assert forge.normal_texel(0.8, 0.5, 0.5)[0] == pytest.approx(0.65), "half as steep"
    assert forge.normal_texel(1.0, 1.0, 2.0)[2] == pytest.approx(0.5), "a slope beyond a unit vector has no z left"


def test_tiled_coordinates_repeat_as_often_as_the_game_does_and_blenders_run_up_the_picture():
    assert forge.repeats((3.0, 2.0), (0.0, 0.0)) == ((3.0, 2.0), (0.0, -1.0))
    times, plus = forge.repeats((2.0, 2.0), (0.5, 0.25))
    game = (0.3 * 2.0 + 0.5, 0.6 * 2.0 + 0.25)  # where the game reads the picture for its coordinates (0.3, 0.6)
    ours = (0.3 * times[0] + plus[0], (1 - 0.6) * times[1] + plus[1])  # Blender holds the same place as (0.3, 1 - 0.6)
    assert ours == pytest.approx((game[0], 1 - game[1]))
    assert forge.flat_repeats((0.15, 0.25), (100.0, 10.0, 1.0)) == (15.0, 2.5)


WAVES = {forge.WATER_AT.deep: [0.2, 0.3, 0.25, 0.0], forge.WATER_AT.roughness: [0.04], forge.WATER_AT.transform: [0.15, 0.15, 0.0, 0.0], forge.WATER_AT.strength: [0.5],
         forge.WATER_AT.cloudiness: [0.4], forge.WATER_AT.loss: [0.25]}


def test_water_is_its_shaders_deep_colour_and_roughness_with_its_waves_repeated_over_the_plane(tmp_path):
    data = probe(data_with(tmp_path), "77", forge.WATER_SHADER, WAVES, {forge.WATER_AT.normal: 40})
    materials = forge.Materials(data, None, None, Paints())

    paint = materials.paint_of("77", 0, 0)

    # Half the fog colour x its cloudiness 0.4 x what the surface does not lose (1 - 0.25): 0.15 of it
    assert paint.look.color == pytest.approx((0.03, 0.045, 0.0375)) and paint.look.roughness == pytest.approx(0.04)
    assert paint.real and "water shader" in paint.why
    assert paint.tiles == forge.Tiles(normal=(str(data / "probe" / "bitmaps" / "40_0.png"), 0.5), source=forge.FLAT, scale=(0.15, 0.15))


def test_water_without_its_wave_picture_is_its_colour_alone_and_without_its_colour_is_not_read(tmp_path):
    data = probe(data_with(tmp_path, {"78": UNKNOWN}), "77", forge.WATER_SHADER, WAVES)
    probe(data, "78", forge.WATER_SHADER, {}, rows=4)
    materials = forge.Materials(data, None, None, Paints())

    assert materials.paint_of("77", 0, 0).tiles is None and materials.paint_of("77", 0, 0).real
    assert materials.paint_of("78", 0, 0) == forge.Paint(forge.NEUTRAL, "its shader is not in the data (Unknown, Opaque)", False)


STONE = {forge.ROCK_AT.bottom: [0.0, 0.0, 0.0], forge.ROCK_AT.mid: [0.2, 0.2, 0.2, 0.0], forge.ROCK_AT.top: [0.4, 0.4, 0.4, 0.0],
         forge.ROCK_AT.black: [0.2], forge.ROCK_AT.white: [1.0], forge.ROCK_AT.strength: [1.0], forge.ROCK_AT.scale: [3.0, 3.0], forge.ROCK_AT.offset: [0.0, 0.5]}


def test_a_rock_repeats_its_top_layers_colours_roughness_and_bumps(tmp_path):
    data = probe(data_with(tmp_path, {"80": UNKNOWN}), "80", forge.ROCK_SHADER, STONE, {forge.ROCK_AT.control: 50, forge.ROCK_AT.normal: 51})
    materials = forge.Materials(data, None, None, Paints({"50_0.png": (0.5, 1.0, 0.3, 0.25)}))

    paint = materials.paint_of("80", 0, 0)

    control, bumps = str(data / "probe" / "bitmaps" / "50_0.png"), str(data / "probe" / "bitmaps" / "51_0.png")
    assert paint.tiles == forge.Tiles((control, (0.0, 0.0, 0.0), (0.2, 0.2, 0.2), (0.4, 0.4, 0.4)), (bumps, 1.0), (control, 0.2, 1.0), forge.FIRST, (3.0, 3.0), (0.0, 0.5))
    assert paint.look.color == pytest.approx((0.1, 0.1, 0.1)) and paint.look.roughness == pytest.approx(0.6), "what the pictures come to on the whole"
    assert paint.real and paint.graph is None


def test_a_rock_reads_the_second_coordinates_when_its_layer_says_so_and_needs_its_control_picture(tmp_path):
    data = probe(data_with(tmp_path), "80", forge.ROCK_SHADER, {**STONE, forge.ROCK_AT.second: [1e-45], forge.ROCK_AT.transform: [2.0, 0.5, 0.25, 0.0]}, {forge.ROCK_AT.control: 50})
    probe(data, "81", forge.ROCK_SHADER, STONE)
    materials = forge.Materials(data, None, None, Paints({"50_0.png": (0.5, 1.0, 0.3, 0.25)}))

    assert materials.paint_of("80", 0, 0).tiles.source == forge.SECOND and materials.paint_of("80", 0, 0).tiles.normal is None
    assert materials.paint_of("81", 0, 0) == forge.Paint(forge.NEUTRAL, "not in the data", False)


def test_glass_is_one_colour_as_solid_as_its_alpha_picture_says_and_one_layer(tmp_path):
    fields = {forge.GLASS_AT.bottom: [0.0, 0.0, 0.0], forge.GLASS_AT.mid: [0.04, 0.06, 0.05, 0.0], forge.GLASS_AT.top: [1.0, 1.0, 1.0, 0.0],
              forge.GLASS_AT.black: [0.2], forge.GLASS_AT.white: [0.6], forge.GLASS_AT.metallic: [1.0]}
    data = probe(data_with(tmp_path), "90", forge.GLASS_SHADER, fields, {forge.GLASS_AT.control: 60, forge.GLASS_AT.alpha: 61})
    probe(data, "91", forge.GLASS_SHADER, fields, {forge.GLASS_AT.control: 60})
    materials = forge.Materials(data, None, None, Paints({"60_0.png": (0.25, 1.0, 0.2, 0.5), "61_0.png": (0.8, 0.8, 0.8, 1.0)}))

    paint = materials.paint_of("90", 0, 0)

    # The picture stores 0.8 in the sRGB curve: the shader samples 0.6
    assert paint.look == forge.Look((0.04, 0.06, 0.05), 0.3, 1.0, alpha=0.6, one_sided=True) and paint.real and paint.tiles is None
    assert paint.look.name() == "court-0a0f0d-r30-m100-a60-1s", "a one-sided look is a material of its own"
    assert "as solid as its alpha picture says" in paint.why
    # The picture itself goes with it: its opacity varies by it
    assert paint.hard_light.shader == forge.GLASS_LAYER and paint.hard_light.values == ()
    assert [(slot, Path(path).name) for slot, path in paint.hard_light.textures] == [(forge.GLASS_OPACITY, "61_0.png")]
    name = materials.material(paint.look, hard_light=paint.hard_light).name
    assert forge.hard_light_of(name) == 0 and name.startswith(paint.look.name())
    assert not materials.paint_of("91", 0, 0).real, "without its alpha picture it is not read"


def test_a_light_bridge_is_hard_light_of_its_own_colour_at_its_least_density(tmp_path):
    fields = {forge.BRIDGE_AT.glow: [0.0, 0.4, 0.8], forge.BRIDGE_AT.strength: [1.0], forge.BRIDGE_AT.least: [0.15], forge.BRIDGE_AT.opacity: [1.0]}
    data = probe(data_with(tmp_path), "95", forge.BRIDGE_SHADER, fields)
    probe(data, "96", forge.BRIDGE_SHADER, fields, rows=8)
    materials = forge.Materials(data, None, None, Paints())

    assert materials.paint_of("95", 0, 0).look == forge.Look((0.0, 0.4, 0.8), emissive=(0.0, 0.4, 0.8), alpha=0.15)
    assert not materials.paint_of("96", 0, 0).real, "a buffer that ends before its fields is not read"


def test_a_light_beam_glows_with_its_tint_as_solid_as_its_alpha_picture_and_mask_make_it(tmp_path):
    fields = {forge.BEAM_AT.tint: [0.1, 0.3, 2.0], forge.BEAM_AT.strength: [1.0], forge.BEAM_AT.bias: [-0.2]}
    data = probe(data_with(tmp_path), "97", forge.BEAM_SHADER, fields, {forge.BEAM_AT.alpha: 70, forge.BEAM_AT.mask: 71})
    probe(data, "98", forge.BEAM_SHADER, fields, {forge.BEAM_AT.alpha: 70})
    materials = forge.Materials(data, None, None, Paints({"70_0.png": (0.7, 0.7, 0.7, 1.0), "71_0.png": (0.5, 0.5, 0.5, 1.0)}))

    assert materials.paint_of("97", 0, 0).look == forge.Look((0.1, 0.3, 1.0), emissive=(0.1, 0.3, 1.0), alpha=0.21)
    assert not materials.paint_of("98", 0, 0).real


def test_a_shader_that_is_not_one_read_here_stays_neutral(tmp_path):
    data = probe(data_with(tmp_path, {"99": UNKNOWN}), "99", 12345, WAVES)

    assert forge.Materials(data, None, None, Paints()).paint_of("99", 0, 0) == forge.Paint(forge.NEUTRAL, "its shader is not in the data (Unknown, Opaque)", False)


def test_a_picture_is_the_probes_own_before_the_dumps(tmp_path):
    data = probe(data_with(tmp_path, bitmaps=["40_0.png", "41_0.png"]), "77", forge.WATER_SHADER, WAVES, {forge.WATER_AT.normal: 40})
    materials = forge.Materials(data, None, None, Paints())

    assert materials.picture(40) == data / "probe" / "bitmaps" / "40_0.png" and materials.picture(41) == data / "bitmaps" / "41_0.png"
    assert materials.picture(42) is None and materials.picture(None) is None


def test_a_slot_without_a_material_or_with_the_stand_in_shows_the_objects_own_material(tmp_path, monkeypatch):
    monkeypatch.setitem(forge.OWN, (1, 0), "77")
    data = probe(data_with(tmp_path, {"5": UNKNOWN}), "77", forge.WATER_SHADER, WAVES)
    materials = forge.Materials(data, WATER, None, Paints())

    plane = materials.paints_of(Thing("plane"), {"model": "sea"}, item(1))
    rock = materials.paints_of(Thing("rock", materials=[forge.STAND_INS[0] + ".001", "5"]), {"model": "rock"}, item(1))

    assert [(paint.name, paint.real) for paint in plane] == [("77", True)]
    assert [(paint.name, paint.real) for paint in rock] == [("77", True), (None, False)], "a material of its own stays"
    assert materials.paints_of(Thing("plane"), {"model": "sea"}, item(2)) == [forge.WATER], "another object has no material of its own"


def tiled(tmp_path, monkeypatch, meshes):
    """Object 1 (model m, the meshes), whose own material is a rock's, placed twice: the Blender side and the materials."""
    monkeypatch.setitem(forge.OWN, (1, 0), "80")
    data = probe(data_with(tmp_path, {"5": layered(), "6": UNKNOWN}, stylelists=STYLELISTS, styles=STYLES), "80", forge.ROCK_SHADER, STONE,
                 {forge.ROCK_AT.control: 50, forge.ROCK_AT.normal: 51})
    probe(data, "6", forge.WATER_SHADER, WAVES, {forge.WATER_AT.normal: 40})
    paints = Paints({"50_0.png": (0.5, 1.0, 0.3, 0.25)})
    materials = forge.Materials(data, None, None, paints)
    court, _, _ = court_for(tmp_path, {"m": meshes}, {"1": {"representations": [rep("m")]}}, materials=materials)
    court.add([item(1), item(1, scale=(2.0, 2.0, 2.0))], 30)
    return paints, materials, court.blender.court.objects.items


def test_a_tiled_slot_gets_its_coordinates_and_one_material_for_everything_that_repeats_the_same_pictures(tmp_path, monkeypatch):
    paints, materials, placed = tiled(tmp_path, monkeypatch, [Thing("rock", materials=[forge.STAND_INS[0]])])

    tiles = materials.paint_of("80", 0, 0).tiles
    assert paints.tiled == [(placed[0], tiles, (1.0, 1.0, 1.0)), (placed[1], tiles, (2.0, 2.0, 2.0))]
    assert [(placed.index(instance), slot, material.name, material.tiles) for instance, slot, material in paints.painted] == \
        [(0, 0, "court-1a1a1a-r60-m00-p0", tiles), (1, 0, "court-1a1a1a-r60-m00-p0", tiles)]
    assert paints.made == ["court-1a1a1a-r60-m00-p0"]
    assert materials.report()[0] == "ISR_COURT_MATERIAL real 3 80 its rock shader's top layer: colours, roughness and bumps"


def test_a_mesh_with_a_baked_slot_or_pictures_that_repeat_another_way_shows_a_tiled_slot_flat(tmp_path, monkeypatch):
    paints, _, _ = tiled(tmp_path, monkeypatch, [Thing("wall", materials=[forge.STAND_INS[0], "5"]), Thing("shore", materials=[forge.STAND_INS[0], "6"])])

    assert [instance.name for instance, _, _ in paints.tiled] == ["m", "m"], "the shore's rock, on both objects; never the wall's"
    names = [(slot, material.name) for _, slot, material in paints.painted]
    assert names[:3] == [(0, "court-1a1a1a-r60-m00"), (0, "court-1a1a1a-r60-m00-p0"), (1, "court-080b0a-r04-m00")], \
        "beside a baked slot the rock is its flat look; the water beside a rock repeats another way, so it is flat too"


def test_a_rocks_pictures_repeat_by_its_layers_scale_and_its_pictures_transform_together(tmp_path):
    data = probe(data_with(tmp_path), "80", forge.ROCK_SHADER, {**STONE, forge.ROCK_AT.transform: [2.0, 0.5, 0.25, 0.0]}, {forge.ROCK_AT.control: 50})

    tiles = forge.Materials(data, None, None, Paints({"50_0.png": (0.5, 1.0, 0.3, 0.25)})).paint_of("80", 0, 0).tiles

    assert (tiles.scale, tiles.offset) == ((6.0, 1.5), (0.25, 0.5))


@pytest.mark.parametrize("shader, at", [(forge.SNOW_SHADER, forge.SNOW_AT), (forge.ICE_SHADER, forge.ICE_AT)])
def test_snow_and_ice_repeat_their_first_layer_over_the_meshs_first_coordinates(tmp_path, shader, at):
    fields = {at.bottom: [0.5, 0.6, 0.7], at.mid: [0.6, 0.7, 0.8], at.top: [0.8, 0.9, 1.0], at.black: [0.6], at.white: [0.4], at.strength: [1.0]}
    data = probe(data_with(tmp_path), "85", shader, fields, {at.control: 52, at.normal: 53})

    paint = forge.Materials(data, None, None, Paints({"52_0.png": (0.5, 1.0, 0.3, 1.0)})).paint_of("85", 0, 0)

    assert paint.real and paint.why == f"{at.what}: colours, roughness and bumps" and "first layer" in at.what
    assert (paint.tiles.source, paint.tiles.scale, paint.tiles.offset) == (forge.FIRST, (1.0, 1.0), (0.0, 0.0)), "a buffer without a transform repeats once"
    assert paint.look == forge.Look((0.8, 0.9, 1.0), 0.5)


def test_a_tiled_materials_pictures_are_made_from_the_games_channels():
    numpy = pytest.importorskip("numpy")
    source = numpy.array([[[0.0, 0.5, 0.3, 0.0], [1.0, 0.5, 0.3, 1.0]]], dtype=numpy.float32)  # one row of two texels

    colour = forge.tile_texels(forge.COLOUR_TILE, ("p", (0.0, 0.0, 0.0), (0.5, 0.5, 0.5), (1.0, 1.0, 1.0)), source, numpy)
    normal = forge.tile_texels(forge.NORMAL_TILE, ("p", 1.0), source, numpy)
    rough = forge.tile_texels(forge.ROUGH_TILE, ("p", 0.2, 0.8, 1.0), source, numpy)

    assert colour.shape == normal.shape == rough.shape == (1, 2, 3)
    assert colour[0] == pytest.approx(numpy.array([[0.0, 0.0, 0.0], [1.0, 1.0, 1.0]])), "the gradient channel (alpha) picks the colour"
    assert normal[0, 1].tolist() == pytest.approx([1.0, 0.5, 0.5]) and normal[0, 0].tolist() == pytest.approx([0.0, 0.5, 0.5])
    assert rough[0] == pytest.approx(numpy.array([[1.0, 0.2, 1.0], [1.0, 0.8, 1.0]])), "roughness in green between its black and white, metal in blue"


def test_tiled_coordinates_are_the_meshs_own_repeated_or_a_flat_surfaces_x_and_y_by_its_size():
    numpy = pytest.importorskip("numpy")
    own, flat = numpy.array([[0.0, 1.0], [0.5, 0.5]]), numpy.array([[-1.0, 1.0], [1.0, -1.0]])

    assert forge.tile_coordinates(forge.Tiles(scale=(3.0, 3.0)), (9.0, 9.0, 9.0), own, flat) == pytest.approx(numpy.array([[0.0, 1.0], [1.5, -0.5]]))
    assert forge.tile_coordinates(forge.Tiles(source=forge.FLAT, scale=(0.5, 0.25)), (10.0, 20.0, 1.0), own, flat) == pytest.approx(numpy.array([[-5.0, 5.0], [5.0, -5.0]]))


BALL_CATEGORIES = [
    {"name": "Weapons", "objects": [{"id": 1, "name": "Radar Ball", "default_variant": 5, "representations": [{"name": "Radar Ball", "model": "9", "is_rtgo": False}]}]},
    {"name": "Gameplay", "sub_categories": [{"name": "Objectives", "objects": [
        {"id": -516993125, "name": "Generic Ball", "default_variant": -710149251, "representations": [
            {"name": "Generic Ball", "name_int": -710149251, "model": "359243980", "is_rtgo": False}, {"name": "Skull", "name_int": 1, "model": "7", "is_rtgo": True}]}]}]},
    {"name": "Other", "objects": [{"id": 3, "name": "Generic Ball", "default_variant": 0, "representations": [{"name": "Generic Ball", "model": "8", "is_rtgo": False}]}]},
]


# What a map can place, by the id a map names it by: not the ids of the category lists
BALL_DEFINITIONS = {
    "7": {"id": 7, "default_variant": 5, "representations": [{"name": "Radar Ball", "model": "9", "is_rtgo": False}]},
    "-2013147197": {"id": -2013147197, "default_variant": -710149251, "representations": [{"name": "Generic Ball", "model": "359243980", "is_rtgo": False}, {"name": "Skull", "model": "7", "is_rtgo": True}]},
    "-721267272": {"id": -721267272, "default_variant": -710149251, "representations": [{"name": "Generic Ball", "model": "852918845", "is_rtgo": False}]},
    "55": {"id": 55, "default_variant": 0, "representations": [{"name": "Skull", "model": "359243980", "is_rtgo": True}]},
}


def test_a_job_asks_for_one_object_alone_or_for_a_map():
    assert forge.read_object(json.dumps({"Object": "ball"})) == forge.BALL_NODE
    assert forge.read_object(json.dumps({"Object": "thruster"})) == forge.THRUSTER_NODE
    assert forge.read_object(json.dumps({"Map": "m", "Radius": 30})) is None
    with pytest.raises(ValueError, match="hammer"):
        forge.read_object(json.dumps({"Object": "hammer"}))


def test_the_thruster_is_put_among_the_objects_at_its_style_lists_default_style():
    definitions = dict(BALL_DEFINITIONS)
    item = forge.alone("thruster", None, definitions)

    assert forge.usable(item) and item.position == (0.0, 0.0, 0.0)
    rep = forge.representation(definitions[str(item.global_id)], item.variant, False)
    assert (rep["model"], rep["style"], rep["name"]) == (forge.THRUSTER_MODEL, 0, "thruster")
    assert str(item.global_id) not in BALL_DEFINITIONS
    assert forge.alone("ball", BALL_CATEGORIES, definitions).global_id == -2013147197


def test_the_thruster_glows_along_the_edge_of_its_plates_but_not_where_a_plate_is_cut_in_two():
    plates = numpy.zeros((12, 20), bool)
    plates[2:10, 0:8] = True  # goes on past column 0
    plates[2:10, 12:20] = True  # and past column 19
    lit = forge.lit_edges(plates, (((0, 7), (2, 9), 0), ((12, 19), (2, 9), 19)), width=1)

    assert not lit[~plates].any()
    assert lit[2, 0:8].all() and lit[9, 0:8].all() and lit[2:10, 7].all(), "three edges of the left half"
    assert not lit[3:9, 0:7].any(), "nor its inside, nor the cut"
    assert lit[2:10, 12].all() and not lit[3:9, 13:20].any()
    assert not forge.lit_edges(numpy.zeros((512, 512), bool)).any()


def test_the_ball_is_the_first_object_a_map_can_place_that_shows_the_model_forge_lists_under_its_name_standing_at_the_origin():
    item = forge.ball_item(BALL_CATEGORIES, BALL_DEFINITIONS)

    assert (item.global_id, item.variant) == (-2013147197, -710149251), "by the id a map names it by, the lowest"
    assert item.position == (0.0, 0.0, 0.0) and item.scale == (1.0, 1.0, 1.0)
    assert (item.rotation_forward, item.rotation_up) == ((1.0, 0.0, 0.0), (0.0, 0.0, 1.0)), "upright"
    assert forge.usable(item)


def test_an_entry_of_the_name_with_no_model_is_not_the_ball_and_no_entry_is_no_ball():
    only_geometry = [{"objects": [{"id": 4, "name": "Generic Ball", "representations": [{"name": "Skull", "model": "7", "is_rtgo": True}]}]}]

    assert forge.ball_item(BALL_CATEGORIES, {"4": only_geometry[0]["objects"][0]}) is None
    assert forge.ball_item([], BALL_DEFINITIONS) is None and forge.ball_item(None, BALL_DEFINITIONS) is None
    assert forge.ball_item(BALL_CATEGORIES, {}) is None and forge.ball_item(BALL_CATEGORIES, None) is None
    assert forge.ball_item(BALL_CATEGORIES, BALL_DEFINITIONS, "Radar Ball").global_id == 7


def test_the_ball_is_baked_as_large_as_a_tile_of_the_light_model():
    import lite

    assert forge.OBJECT_PICTURE == lite.TILE


def test_water_carries_every_field_of_its_shader_and_its_pictures_for_a_viewer_that_draws_it_per_pixel(tmp_path):
    fields = {offset: [float(offset + i) for i in range(count)] for _, offset, count in forge.WATER_FIELDS}
    pictures = {offset: 40 + i for i, (_, offset) in enumerate(forge.WATER_TEXTURES)} | {offset: 50 + i for i, (_, offset, _) in enumerate(forge.WATER_MEANS)}
    data = probe(data_with(tmp_path), "77", forge.WATER_SHADER, fields | WAVES, pictures)
    for bitmap in pictures.values():
        (data / "probe" / "bitmaps" / f"{bitmap}_0.png").write_bytes(b"png")
    materials = forge.Materials(data, None, None, Paints({"50_0.png": (1.0, 0.75, 1.0, 0.3), "51_0.png": (0.5, 1.0, 1.0, 1.0)}))

    water = materials.paint_of("77", 0, 0).water

    values = dict(water.values)
    assert len(values) == len(forge.WATER_FIELDS) + len(forge.WATER_MEANS)
    assert values["fog_color_top"] == pytest.approx((544.0, 545.0, 546.0)), "byte 544, three floats"
    assert values["fog_cloudiness"] == pytest.approx((0.4,)) and values["vista_fade_distance"] == pytest.approx((352.0, 353.0))
    assert values["occlusion_opacity_mask"] == pytest.approx((1.0, 0.75)), "the mask's mean: occlusion in red, opacity in green"
    assert values["globalWaterDepth"] == pytest.approx((0.5,))
    assert dict(water.textures) == {slot: str(data / "probe" / "bitmaps" / f"{40 + i}_0.png") for i, (slot, _) in enumerate(forge.WATER_TEXTURES)}


def test_water_missing_a_picture_of_its_pixel_pass_keeps_its_flat_look_alone(tmp_path):
    data = probe(data_with(tmp_path), "77", forge.WATER_SHADER, WAVES, {forge.WATER_AT.normal: 40})
    paint = forge.Materials(data, None, None, Paints()).paint_of("77", 0, 0)

    assert paint.water is None and paint.tiles is not None


def test_a_water_material_is_listed_by_the_name_the_file_gives_it(tmp_path, monkeypatch):
    _, materials, _ = tiled(tmp_path, monkeypatch, [Thing("lake", materials=["6"])])
    assert materials.waters == {}, "a water without the pictures of its pixel pass is not listed"

    lake = forge.Water((("fog_cloudiness", (0.4,)),), (("normal1", "a.png"),))
    made = materials.material(forge.Look((0.1, 0.1, 0.1), 0.04), tiles=materials.paint_of("6", 0, 0).tiles, water=lake)
    assert materials.waters == {made.name: lake}
