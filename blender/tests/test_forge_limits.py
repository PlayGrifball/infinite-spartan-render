"""What keeps a court export within bounds: how much one court may be, which objects a radius takes in, and what an
untrusted map file may not put into the file."""
import json
import math
from pathlib import Path
from types import SimpleNamespace

import pytest

import forge
from test_forge import DECAL, STYLELISTS, STYLES, Paints, Thing, court_for, data_with, item, layered, rep, rock, sized


def test_the_job_file_says_how_much_a_court_may_be_and_nothing_said_is_no_limit():
    job = {"Map": "m", "Radius": 30, "MaxObjects": 3000, "MaxPictures": 300, "MaxPixels": 128000000}

    assert forge.read_limits(json.dumps(job)) == forge.Limits(3000, 300, 128000000)
    assert forge.read_limits(json.dumps({"Map": "m", "Radius": 30})) == forge.Limits(0, 0, 0)
    assert forge.read_limits(json.dumps({"MaxObjects": -5, "MaxPictures": None})) == forge.Limits(0, 0, 0)
    assert forge.over(forge.Limits(), objects=10**6, pictures=10**6, pixels=10**12) is None


def test_a_court_of_more_objects_pictures_or_pixels_than_it_may_have_is_refused_with_the_reason():
    limits = forge.Limits(objects=3000, pictures=300, pixels=128_000_000)

    assert forge.over(limits, 3000, 300, 128_000_000) is None, "the limit itself is allowed"
    assert forge.over(limits, objects=4000) == "The map has 4000 objects within the radius, more than the 3000 a court may have: ask for a smaller radius."
    assert forge.over(limits, 700, pictures=301) == "The court needs 301 baked pictures, more than the 300 a court may have: ask for a smaller radius."
    assert forge.over(limits, 700, 40, pixels=300 * 1024 * 1024) == \
        "The court's baked pictures come to 315 megapixels, more than the 128 a court may have: ask for a smaller radius."


def skin(area, glow=False, slots=1, distance=0.0):
    return SimpleNamespace(area=area, instances=[{"distance": distance}], paints={slot: forge.Paint(forge.NEUTRAL, "baked", True, forge.Graph(str(slot), 0, 0, glow and slot == 0)) for slot in range(slots)})


def test_what_a_bake_takes_is_known_before_it_a_picture_a_skin_and_another_for_one_that_may_glow():
    assert forge.bake_plan([]) == (0, 0)
    assert forge.bake_plan([skin(4.0)]) == (1, 64 * 64)
    assert forge.bake_plan([skin(4.0), skin(1e9, slots=3), skin(100.0, glow=True, slots=2)]) == (4, 64 * 64 + 1024 * 1024 + 2 * 512 * 512)
    assert forge.bake_plan([skin(1e5, distance=100.0), skin(100.0, glow=True, distance=400.0)]) == (3, 512 * 512 + 2 * 128 * 128), "by distance"


@pytest.mark.parametrize("distance, size", [(0.0, 512), (30.0, 512), (60.0, 512), (60.5, 256), (150.0, 256), (180.0, 128), (300.0, 128), (1200.0, 64), (1e6, 64)])
def test_a_picture_far_from_the_court_has_as_many_fewer_texels_as_it_is_further_and_never_more_than_its_distances_budget(distance, size):
    assert forge.picture_size(100.0, distance) == size


@pytest.mark.parametrize("distance, area, budget", [
    (0.0, 1e9, 1024), (30.0, 1e9, 1024), (30.1, 1e9, 1024), (60.0, 1e9, 1024), (60.1, 1e9, 512), (150.0, 1e9, 512),
    (150.1, 1e9, 512), (900.0, 1e9, 512), (60.1, 100.0, 256), (150.0, 100.0, 256), (150.1, 100.0, 128), (900.0, 100.0, 128),
    (150.1, 24.9, 64), (150.1, 25.0, 128), (20.0, 1.0, 1024), (100.0, 1.0, 256)])
def test_the_budget_of_a_picture_falls_with_the_distance_of_the_nearest_object_that_shows_it(distance, area, budget):
    assert forge.picture_budget(distance, area) == budget
    assert forge.picture_budget(1000.0) == 128, "a surface of unknown size is not tiny"


def test_a_surface_large_enough_gets_as_large_a_picture_as_its_distance_allows_the_courts_own_the_largest():
    assert forge.picture_size(1e9, 20.0) == 1024, "the court's floor, walls and goals: the most a picture is"
    assert forge.picture_size(1e9, 45.0) == 1024
    assert forge.picture_size(1e9, 87.0) == 512, "a cliff 87 m away was 1024 px: the texels a meter fell too slowly with distance"
    assert forge.picture_size(100.0, 87.0) == 256
    assert forge.picture_size(100.0, 300.0) == 128
    assert forge.picture_size(4.0, 300.0) == 64


@pytest.mark.parametrize("area, distance, size", [
    (4.0e6, 600.0, 512), (2.0e4, 250.0, 512), (2500.0, 200.0, 256), (900.0, 200.0, 128), (400.0, 250.0, 128), (2.0e4, 1500.0, 128), (2.0e4, 700.0, 128), (2.0e4, 400.0, 256)])
def test_a_huge_surface_far_off_still_fills_a_view_so_it_has_the_texels_that_takes_up_to_512(area, distance, size):
    assert forge.picture_size(area, distance) == size


def test_a_surface_is_baked_larger_than_it_is_kept_so_that_no_texel_is_left_unpainted():
    assert forge.bake_side(100.0, 300.0) == 128 * 4, "its natural 512 px, scaled to the budget's 128"
    assert forge.bake_side(100.0, 0.0) == 512, "nothing to scale"
    assert forge.bake_side(1e9, 300.0) == 1024, "at most four times what is kept, and no more than the natural side"
    assert forge.bake_side(4.0, 300.0) == 64


def test_a_picture_that_near_and_far_objects_share_has_the_budget_of_the_nearest_of_them():
    shared = skin(1e9)
    shared.instances = [{"distance": 400.0}, {"distance": 52.0}, {"distance": 900.0}]

    assert forge.nearest(shared.instances) == pytest.approx(52.0)
    assert forge.bake_plan([shared]) == (1, 1024 * 1024)
    shared.instances = [{"distance": 400.0}, {"distance": 90.0}]
    assert forge.bake_plan([shared]) == (1, 512 * 512), "a huge one far off is the exception, up to 512"


@pytest.mark.parametrize("side, distance, size", [(512, 10.0, 512), (1024, 10.0, 1024), (1024, 50.0, 1024), (512, 100.0, 256), (1024, 400.0, 128), (64, 400.0, 64)])
def test_a_tiled_picture_is_no_larger_than_the_budget_of_the_nearest_object_that_repeats_it(side, distance, size):
    assert forge.tile_side(side, distance) == size


def test_the_pictures_of_a_court_are_counted_by_side_for_the_log():
    assert forge.picture_counts([128, 64, 128, 1024, 64, 64]) == {64: 3, 128: 2, 1024: 1}
    assert forge.picture_counts([]) == {}


def test_the_courts_centre_is_found_on_the_files_ground_and_the_optimisation_is_asked_around_it():
    x, z = forge.ground_of((100.0, 50.0))
    assert (x, z) == pytest.approx((-50 * 3.048, -100 * 3.048)), "film x = -y, z = -film y = -x, in meters"
    command = forge.optimize_command("node", "/app/blender/optimize/optimize.mjs", "a.glb", "b.glb", (x, z))
    assert command == ["node", "/app/blender/optimize/optimize.mjs", "a.glb", "b.glb", "--centre", "-152.4000", "-304.8000", "--far", "150"]


def test_a_failed_optimisation_is_one_line_in_the_log_with_its_reason():
    assert forge.optimize_failed("exit 1:\n  Error: no\n  at x") == "ISR_COURT_OPTIMIZE_FAILED exit 1: Error: no at x"
    assert len(forge.optimize_failed("x" * 1000)) < 340


def test_a_skin_is_as_far_as_the_nearest_object_that_wears_it_and_objects_say_how_far_they_stand(tmp_path):
    court, _, _ = court_for(tmp_path, {"m": [Thing("slab", size=(10.0, 10.0, 1.0), location=(-5.0, -5.0, 0.0))]}, {"1": {"representations": [rep("m")]}})

    court.add([item(1, (0.0, 3.0, 50.0)), item(1, (105.0, 0.0, 0.0)), item(1, (0.0, -105.0, 0.0), scale=(2.0, 2.0, 2.0))], 1000)

    placed = court.blender.court.objects.items
    assert [p["distance"] for p in placed] == pytest.approx([0.0, 100 * 3.048, 95 * 3.048]), "to the nearest of what it shows, on the ground; over the origin is 0"
    assert forge.nearest(placed[1:]) == pytest.approx(95 * 3.048) and forge.nearest(placed) == 0 and forge.nearest([]) == 0
    assert forge.bake_plan([skin(100.0, distance=300.0)]) == (1, 128 * 128)


def test_a_court_as_large_as_the_largest_radius_can_make_it_is_refused_before_it_is_baked():
    whole_map = [skin(1e4, glow=True) for _ in range(2000)]

    pictures, pixels = forge.bake_plan(whole_map)

    assert "4000 baked pictures" in forge.over(forge.Limits(3000, 300, 128_000_000), 2500, pictures, pixels)


@pytest.mark.parametrize("field, value", [("position", (math.nan, 0.0, 0.0)), ("position", (0.0, math.inf, 0.0)), ("scale", (1.0, -math.inf, 1.0)),
                                           ("scale", (math.nan, 1.0, 1.0)), ("rotation_forward", (math.nan, 0.0, 0.0)), ("rotation_up", (0.0, 0.0, math.inf)),
                                           ("scale", (1e30, 1.0, 1.0)), ("position", (0.0, 0.0, -1e12)), ("scale", ("wide", 1.0, 1.0)), ("rotation_up", None)])
def test_an_object_with_a_number_no_model_can_be_placed_by_is_not_usable(field, value):
    broken = item(1)
    setattr(broken, field, value)

    assert forge.usable(item(1, (3.0, -4.0, 900.0), scale=(0.0, 2.5, 40.0)))
    assert not forge.usable(broken)


def test_objects_with_unusable_numbers_are_left_out_and_counted_and_never_reach_a_node(tmp_path):
    court, _, _ = court_for(tmp_path, {"m": [Thing("a")]}, {"1": {"representations": [rep("m")]}})
    endless, turned, far = item(1, scale=(math.inf, 1.0, 1.0)), item(1), item(1, (math.nan, 0.0, 0.0))
    turned.rotation_forward = (math.nan, 0.0, 0.0)

    tally = court.add([item(1), endless, turned, far], 30)

    placed = court.blender.court.objects.items
    assert (tally.objects, tally.placed, tally.unreadable) == (1, 1, 3)
    assert [value for p in placed for value in (*p.location, *p.scale) if not math.isfinite(value)] == []
    assert "unusable position, scale or rotation: 3" in tally.notes()[0]


def test_a_blocker_material_is_one_whatever_number_blender_gave_its_copy():
    assert forge.blocker_name("-878406789", ["-878406789"])
    assert forge.blocker_name("-878406789.001", ["-878406789"])
    assert not forge.blocker_name("-8784067890", ["-878406789"])
    assert not forge.blocker_name("paint.001", ["-878406789"])


def test_a_mesh_of_numbered_blocker_materials_only_is_not_placed(tmp_path):
    meshes = [Thing("blocker", data="blocker", materials=["-878406789.001", None, "-878406789.014"]), Thing("seen", data="seen", materials=["paint"])]
    court, _, _ = court_for(tmp_path, {"m": meshes}, {"1": {"representations": [rep("m")]}})

    tally = court.add([item(1)], 30)

    assert [p.data for p in court.blender.court.objects.items] == ["seen"]
    assert (tally.placed, tally.instances) == (1, 1)


def test_a_mesh_of_a_blocker_material_and_others_is_placed_with_its_blocker_part_unseen(tmp_path):
    data = data_with(tmp_path, {"5": layered(), "9": DECAL}, stylelists=STYLELISTS, styles=STYLES)
    paints = Paints()
    meshes = [Thing("frame", data="frame", materials=["5", "-878406789.002"]), Thing("sticker on a blocker", data="sticker", materials=["9", "-878406789"])]
    court, _, _ = court_for(tmp_path, {"m": meshes}, {"1": {"representations": [rep("m")]}}, materials=forge.Materials(data, None, None, paints))

    tally = court.add([item(1)], 30)

    assert [p.data for p in court.blender.court.objects.items] == ["frame"], "the frame is not lost to its blocker; a decal and a blocker show nothing"
    assert [(slot, material.name) for _, slot, material in paints.painted] == [(1, forge.HIDDEN.name())], "the blocker part is there, and not seen"
    assert court.materials.bake() == 1 and paints.baked[0][1] == {0: forge.Graph("5", 0, 0, False)}
    assert (tally.placed, tally.instances) == (1, 1)


def test_without_materials_a_mesh_with_a_blocker_part_is_still_placed(tmp_path):
    court, _, _ = court_for(tmp_path, {"m": [Thing("frame", materials=["5", "-878406789"])]}, {"1": {"representations": [rep("m")]}})

    assert court.add([item(1)], 30).placed == 1


def test_objects_the_game_never_draws_are_counted_as_such(tmp_path):
    definitions = {"1": {"representations": [rep("wall")]}, "2": {"representations": [rep("blocker")]}}
    court, _, _ = court_for(tmp_path, {"wall": [Thing("a")], "blocker": [Thing("b")]}, definitions, unseen={"blocker"})

    tally = court.add([item(1), item(2), item(2), item(404)], 30)

    assert (tally.objects, tally.placed, tally.unseen) == (4, 1, 2), "an object Forge has no model for is not one of them"
    assert "never drawn (blockers): 2" in tally.notes()[0]


def test_the_box_around_boxes_spans_them_all():
    assert forge.union([]) is None
    assert forge.union([((0.0, 0.0, 0.0), (1.0, 2.0, 3.0)), ((-4.0, 1.0, 1.0), (0.5, 1.5, 9.0))]) == ((-4.0, 0.0, 0.0), (1.0, 2.0, 9.0))
    assert sorted(forge.corners(((0, 0, 0), (1, 2, 3)))) == [(0, 0, 0), (0, 0, 3), (0, 2, 0), (0, 2, 3), (1, 0, 0), (1, 0, 3), (1, 2, 0), (1, 2, 3)]


def test_a_model_of_two_meshes_side_by_side_is_as_big_as_both_together(tmp_path):
    halves = [Thing("left", size=(2.0, 3.0, 1.0)), Thing("right", size=(2.0, 3.0, 1.0), location=(2.0, 0.0, 0.0)), Thing("no mesh", data=None, location=(90.0, 0.0, 0.0))]
    court, _, _ = court_for(tmp_path, {"m": halves, "one": [Thing("a", size=(2.0, 3.0, 1.0), location=(50.0, 0.0, 0.0))], "none": [Thing("e", data=None)]}, {})

    assert court.size("m", 0) == (4.0, 3.0, 1.0), "not the largest single mesh's (2, 3, 1)"
    assert court.size("one", 0) == (2.0, 3.0, 1.0), "where a lone mesh is in its model does not make it bigger"
    assert court.size("none", 0) is None and court.size("gone", 0) is None


def test_a_model_of_several_meshes_is_chosen_by_the_size_of_them_together(tmp_path):
    # The geometry the variant names is 4 wide. The medium model is two halves of 2: as big as the geometry together,
    # and each half alone as big as the small model.
    medium = [Thing("left", size=(2.0, 2.0, 2.0)), Thing("right", size=(2.0, 2.0, 2.0), location=(2.0, 0.0, 0.0))]
    models = {"small": sized("s", (2.0, 2.0, 2.0)), "medium": medium, "large": sized("l", (18.0, 18.0, 12.0)), "geometry": sized("g", (4.0, 2.0, 2.0))}
    court, _, _ = rock(tmp_path, models, incorrect=[7])

    assert court.add([item(7, variant=50)], 30).models == {"medium"}


def test_how_far_the_origin_is_from_what_points_span_on_the_ground():
    square = [(10.0, -1.0, 5.0), (12.0, -1.0, 5.0), (12.0, 1.0, -7.0), (10.0, 1.0, 900.0)]

    assert forge.ground_distance(square) == pytest.approx(10.0), "to its nearest side; height does not count"
    assert forge.ground_distance([(3.0, 4.0, 0.0)]) == pytest.approx(5.0)
    assert forge.ground_distance([(3.0, -4.0, 0.0), (3.0, 4.0, 0.0)]) == pytest.approx(3.0)
    assert forge.ground_distance([(1.0, 1.0), (4.0, 1.0), (1.0, 4.0)]) == pytest.approx(math.sqrt(2)), "to its nearest corner"
    assert forge.ground_distance([(-5.0, -5.0), (5.0, -5.0), (5.0, 5.0), (-5.0, 5.0), (0.0, 0.0), (1.0, 1.0)]) == 0, "it stands over the origin"
    assert forge.ground_distance([(2.0, 0.0), (2.0, 0.0), (2.0, 0.0)]) == pytest.approx(2.0)
    assert forge.ground_distance([]) == math.inf


def test_a_large_piece_placed_by_a_point_beyond_the_radius_that_reaches_within_it_is_placed_and_counted(tmp_path):
    # A floor 40 long from its origin, which is 5 beyond the radius: most of it lies within
    floor = [Thing("floor", data="floor", size=(40.0, 4.0, 1.0), location=(-40.0, -2.0, 0.0))]
    court, _, _ = court_for(tmp_path, {"floor": floor, "post": [Thing("post", data="post")]},
                            {"1": {"representations": [rep("floor")]}, "2": {"representations": [rep("post")]}})

    tally = court.add([item(1, (35.0, 0.0, 0.0)), item(2, (35.0, 0.0, 0.0)), item(1, (80.0, 0.0, 0.0)), item(1, (35.0, 0.0, 0.0), scale=(0.1, 1.0, 1.0))], 30)

    assert [p.data for p in court.blender.court.objects.items] == ["floor"], "the post there, the floor too far and the short floor stay out"
    assert (tally.objects, tally.placed, tally.reaching, tally.models) == (1, 1, 1, {"floor"})
    assert "reach within it: 1" in tally.notes()[0]


def test_scenery_that_reaches_within_the_radius_is_placed_however_far_out_and_however_large(tmp_path):
    ring = [Thing("ring", data="ring", size=(2.0, 2.0, 2.0), location=(-1.0, -1.0, -1.0))]
    hill = [Thing("hill", data="hill", size=(100.0, 10.0, 5.0), location=(-100.0, -5.0, 0.0))]
    court, _, _ = court_for(tmp_path, {"ring": ring, "hill": hill}, {"1": {"representations": [rep("ring")]}, "2": {"representations": [rep("hill")]}})

    tally = court.add([item(1, (300.0, 0.0, 0.0), scale=(1600.0, 1600.0, 1600.0)), item(2, (120.0, 0.0, 0.0)), item(2, (140.0, 0.0, 0.0))], 30)

    assert [p.data for p in court.blender.court.objects.items] == ["ring", "hill"], "a backdrop over the whole map and a hill that ends in the court; not the hill that ends short of it"
    assert (tally.objects, tally.placed, tally.reaching) == (2, 2, 2)


def test_a_model_measured_by_an_earlier_export_is_not_read_again_unless_it_is_placed(tmp_path):
    models = {"hill": [Thing("hill", data="hill", size=(100.0, 10.0, 5.0), location=(-100.0, -5.0, 0.0), permutation_name=5)], "post": [Thing("post", data="post")]}
    definitions = {"1": {"representations": [rep("hill")]}, "2": {"representations": [rep("post")]}}
    first, imports, _ = court_for(tmp_path, models, definitions)
    first.add([item(1, (120.0, 0.0, 0.0), variant=5), item(2, (500.0, 0.0, 0.0))], 30)
    assert sorted(Path(path).stem for path in imports) == ["hill", "post"], "the first export reads every model to measure it"
    kept = forge.read_measures(forge.write_measures(first.measured))

    again, imports, _ = court_for(tmp_path, models, definitions, measures=kept)
    tally = again.add([item(1, (120.0, 0.0, 0.0), variant=5), item(2, (500.0, 0.0, 0.0))], 30)

    assert kept == {"hill": [forge.measure(((-100.0, -5.0, 0.0), (0.0, 5.0, 5.0)), 5, None)], "post": [forge.measure(((0.0, 0.0, 0.0), (1.0, 1.0, 1.0)), None, None)]}
    assert [Path(path).stem for path in imports] == ["hill"], "the post far away is known not to reach"
    assert (tally.objects, tally.placed, tally.reaching) == (1, 1, 1)


def test_a_whole_map_export_measures_every_model_it_places_so_the_next_export_reads_none_again(tmp_path):
    # A whole map needs no model's size to know what is within it, but the measures it keeps are what a later export by
    # radius reads instead of the models: every model placed is measured
    models = {"post": [Thing("post", data="post")], "rock": [Thing("rock", data="rock", size=(2.0, 2.0, 2.0))]}
    court, _, _ = court_for(tmp_path, models, {"1": {"representations": [rep("post")]}, "2": {"representations": [rep("rock")]}})

    tally = court.add([item(1, (0.0, 0.0, 0.0)), item(2, (900.0, 0.0, 0.0))], math.inf)

    assert tally.models == {"post", "rock"}
    assert set(court.measured) >= tally.models


def test_a_model_the_data_lacks_is_not_kept_as_measured_and_a_damaged_measures_file_is_no_measures():
    assert json.loads(forge.write_measures({"gone": None, "here": [forge.measure(((0, 0, 0), (1, 1, 1)), None, 7)]})) == \
        {"here": [{"box": [[0, 0, 0], [1, 1, 1]], "permutation_name": None, "region_name": 7}]}
    for damaged in ("", "not json", "[1, 2]", '{"m": [{"box": [[0, 0, 0]]}]}', '{"m": [{"nothing": 1}]}', '{"m": 5}'):
        assert forge.read_measures(damaged) == {}


def test_an_object_beyond_the_radius_is_measured_by_the_meshes_its_variant_shows(tmp_path):
    meshes = [Thing("long", data="long", size=(40.0, 1.0, 1.0), location=(-40.0, 0.0, 0.0), permutation_name=5), Thing("short", data="short", permutation_name=6)]
    court, _, _ = court_for(tmp_path, {"m": meshes}, {"1": {"representations": [rep("m")]}})

    tally = court.add([item(1, (35.0, 0.0, 0.0), variant=6), item(1, (35.0, 0.0, 0.0), variant=5)], 30)

    assert [p.data for p in court.blender.court.objects.items] == ["long"]
    assert tally.objects == 1


def test_beyond_the_radius_an_object_with_nothing_to_show_or_never_drawn_or_missing_is_not_counted(tmp_path):
    definitions = {"1": {"representations": [rep("blocker")]}, "2": {"representations": [rep("gone")]}, "3": {"representations": [rep("empty")]}}
    wide = Thing("b", size=(40.0, 1.0, 1.0), location=(-40.0, 0.0, 0.0))
    court, imports, _ = court_for(tmp_path, {"blocker": [wide], "empty": [Thing("e", data=None)]}, definitions, unseen={"blocker"})

    tally = court.add([item(1, (35.0, 0.0, 0.0)), item(2, (35.0, 0.0, 0.0)), item(3, (35.0, 0.0, 0.0)), item(404, (35.0, 0.0, 0.0))], 30)

    assert (tally.objects, tally.placed, tally.skipped, tally.unseen, tally.reaching) == (0, 0, 0, 0, 0)
    assert [Path(path).stem for path in imports] == ["empty"], "a blocker is not even read"


DIFFUSE = {"shader_type": "Diffuse", "textures": {"Color": 30}, "diffuse_info": {"roughness_white": 0.2, "roughness_black": 0.6}}


@pytest.mark.parametrize("blend", ["AlphaBlend", "DecalAlphaBlend", "Additive", "AddSrcTimesSrcAlpha"])
def test_a_baked_material_that_blends_keeps_its_colours_and_is_see_through_not_opaque(tmp_path, blend):
    data = data_with(tmp_path, {"5": {**DIFFUSE, "alpha_blend_mode": blend}, "6": {**layered(), "alpha_blend_mode": blend}},
                     ["30_0.png"], stylelists=STYLELISTS, styles=STYLES)
    materials = forge.Materials(data, None, None, Paints())

    for name, why in (("5", "baked from its colour picture"), ("6", "baked from its layers")):
        paint = materials.paint_of(name, 0, 0)
        assert paint.graph == forge.Graph(name, 0, 0, False), "its colours are still baked"
        assert (paint.look.color, paint.look.alpha, paint.real) == ((1.0, 1.0, 1.0), forge.SEE_THROUGH.alpha, False)
        assert paint.why == f"{why}, see-through: it blends ({blend})"
        assert paint.look.name().endswith("-a25")


@pytest.mark.parametrize("blend", ["Opaque", "DecalOpaque", None])
def test_a_baked_material_that_does_not_blend_is_opaque(tmp_path, blend):
    data = data_with(tmp_path, {"5": {**DIFFUSE, "alpha_blend_mode": blend}, "6": {**layered(), "alpha_blend_mode": blend}},
                     ["30_0.png"], stylelists=STYLELISTS, styles=STYLES)
    materials = forge.Materials(data, None, None, Paints())

    assert [(materials.paint_of(name, 0, 0).look.alpha, materials.paint_of(name, 0, 0).real) for name in ("5", "6")] == [(1.0, True), (1.0, True)]


def test_measures_that_are_not_numbers_are_no_measures_so_a_damaged_file_is_measured_again():
    good = {"box": [[0, 0, 0], [1, 1, 1]], "permutation_name": None, "region_name": None}
    for corner in ('"a"', "null", "[1]", "true", "NaN", "Infinity"):
        damaged = '{"bad": [{"box": [[0, 0, 0], [1, 1, %s]]}], "good": [%s]}' % (corner, json.dumps(good))
        assert forge.read_measures(damaged) == {"good": [good]}, corner


def test_the_measures_are_kept_in_the_courts_own_cache_folder_and_read_back(tmp_path):
    path = forge.measures_file(tmp_path / "courts")
    measured = {"hill": [forge.measure(((0.0, 0.0, 0.0), (1.0, 2.0, 3.0)), 5, None)], "gone": None}

    assert path == tmp_path / "courts" / "measures.json" and forge.measures_file(None) is None and forge.measures_file("") is None
    assert forge.load_measures(path) == {} and forge.load_measures(None) == {}, "nothing kept yet, or nowhere to keep it"
    assert forge.save_measures(path, measured, 41) is None
    assert forge.load_measures(path) == {"hill": measured["hill"]}
    assert [f.name for f in path.parent.iterdir()] == ["measures.json"], "the file it was written as is moved into place"
    assert forge.save_measures(None, measured, 41) is None


def test_two_exports_write_their_measures_under_names_of_their_own(tmp_path):
    path = forge.measures_file(tmp_path)
    # The other export's half-written file is in the way of neither
    (tmp_path / "measures.json.7.partial").write_text("{half")

    assert forge.save_measures(path, {"a": []}, 8) is None

    assert forge.load_measures(path) == {"a": []}
    assert (tmp_path / "measures.json.7.partial").read_text() == "{half"


def test_measures_that_cannot_be_kept_or_read_only_cost_time(tmp_path):
    (tmp_path / "file").write_text("x")
    (tmp_path / "measures.json").mkdir()

    assert "were not kept" in forge.save_measures(tmp_path / "file" / "measures.json", {"a": []}, 1)
    assert "were not kept" in forge.save_measures(tmp_path / "measures.json", {"a": []}, 2)
    assert not (tmp_path / "measures.json.2.partial").exists(), "nothing half-written is left behind"
    assert forge.load_measures(tmp_path / "measures.json") == {}
    assert "were not kept" in forge.save_measures(tmp_path / "other.json", {"a": {1, 2}}, 3)


def marked(tmp_path, positions, marks):
    models = {"wall": [Thing("wall", data="wall")], "ball": [Thing("ball", data="ball")], "spawn": [Thing("spawn", data="spawn")]}
    definitions = {"1": {"representations": [rep("wall")]}, "2": {"representations": [rep("ball")]}, "3": {"representations": [rep("spawn")]}}
    court, _, _ = court_for(tmp_path, models, definitions, unseen={"ball"}, marks=marks)
    court.add([item(kind, position) for kind, position in positions], math.inf)
    return court


def test_pictures_are_sharpest_around_the_court_which_is_where_the_ball_is_not_the_maps_origin(tmp_path):
    court = marked(tmp_path, [(2, (130.0, 0.0, 7.0)), (3, (0.0, 90.0, 0.0)), (1, (130.0, 10.0, 0.0)), (1, (0.0, 0.0, 0.0))], [{"ball"}, {"spawn"}])

    walls = [p for p in court.blender.court.objects.items if p.data == "wall"]
    assert court.centre == (130.0, 0.0), "the ball, though the map has spawn points too"
    assert [w["distance"] for w in walls] == pytest.approx([10 * 3.048, 129 * 3.048]), "to the nearest of what each shows, from the court"
    assert forge.picture_size(100.0, walls[0]["distance"]) == 512 and forge.picture_size(100.0, walls[1]["distance"]) == 128


def test_without_a_ball_the_court_is_amid_the_spawn_points_and_without_either_at_the_origin(tmp_path):
    spawns = marked(tmp_path / "a", [(3, (100.0, 40.0, 0.0)), (3, (200.0, 60.0, 5.0)), (1, (0.0, 0.0, 0.0))], [{"ball"}, {"spawn"}])
    bare = marked(tmp_path / "b", [(1, (50.0, 0.0, 0.0))], [{"ball"}, {"spawn"}])
    unmarked = marked(tmp_path / "c", [(2, (130.0, 0.0, 0.0)), (1, (50.0, 0.0, 0.0))], [])
    endless = item(2, (math.inf, 0.0, 0.0))

    assert spawns.centre == pytest.approx((150.0, 50.0))
    assert bare.centre == (0.0, 0.0) and unmarked.centre == (0.0, 0.0)
    assert bare.blender.court.objects.items[0]["distance"] == pytest.approx(50 * 3.048)
    assert bare.middle([endless, item(2, (4.0, 2.0, 0.0))]) == (4.0, 2.0), "a mark with unusable numbers says nothing"
    assert forge.centre([]) == (0.0, 0.0)
    assert forge.ground_distance([(13.0, 4.0, 0.0)], (10.0, 0.0)) == pytest.approx(5.0)


def test_the_object_limit_counts_the_objects_that_reach_in_too_and_stops_before_reading_another_model(tmp_path):
    models = {"hill": [Thing("hill", data="hill", size=(100.0, 10.0, 5.0), location=(-100.0, -5.0, 0.0))], "post": [Thing("post", data="post")],
              "late": [Thing("late", data="late")]}
    definitions = {"1": {"representations": [rep("hill")]}, "2": {"representations": [rep("post")]}, "3": {"representations": [rep("late")]}}
    court, imports, _ = court_for(tmp_path, models, definitions)

    tally = court.add([item(2), item(1, (120.0, 0.0, 0.0)), item(1, (125.0, 0.0, 0.0)), item(3), item(3)], 30, most=2)

    assert tally.crowded and tally.objects == 3, "the post and two hills that reach in from beyond the radius"
    assert sorted(Path(path).stem for path in imports) == ["hill", "post"], "no model is read for what is over the limit"
    assert "hill" in court.measured, "what was measured so far is still there to keep"
    assert forge.over(forge.Limits(objects=2), tally.objects, counted=False) == \
        "The map has more than 2 objects within the radius, more than the 2 a court may have: ask for a smaller radius."
    assert tally.everything() is None, "a count that stopped says nothing of the whole map"
    again, _, _ = court_for(tmp_path, models, definitions)
    assert not again.add([item(2), item(1, (120.0, 0.0, 0.0))], 30, most=2).crowded, "the limit itself is allowed"


def test_a_radius_that_leaves_none_of_the_map_out_says_so_and_how_far_the_map_goes(tmp_path):
    models = {"hill": [Thing("hill", data="hill", size=(100.0, 10.0, 5.0), location=(-100.0, -5.0, 0.0))], "post": [Thing("post", data="post")]}
    definitions = {"1": {"representations": [rep("hill")]}, "2": {"representations": [rep("post")]}}
    objects = [item(2, (3.0, 4.0, 90.0)), item(1, (120.5, 0.0, 0.0)), item(404, (0.0, -20.0, 0.0)), item(2, (math.nan, 0.0, 0.0))]

    def tallied(radius, more=()):
        court, _, _ = court_for(tmp_path, models, definitions)
        return court.add(objects + list(more), radius)

    every = tallied(1000)
    assert (every.beyond, every.extent) == (0, 120.5) and every.everything() == "ISR_COURT_WHOLE 121"
    assert tallied(30).everything() == "ISR_COURT_WHOLE 121", "the hill reaches in: nothing is left out, though its origin is beyond"
    part = tallied(30, [item(2, (500.0, 0.0, 0.0))])
    assert part.beyond == 1 and part.everything() is None, "a post was left out"
    assert tallied(math.inf).everything() == "ISR_COURT_WHOLE 121", "the whole map says how far it goes too: a radius that large is then known to be it"
    assert tallied(math.inf).whole and not every.whole
    assert "left out beyond it: 1" in part.notes()[0]


def test_an_object_with_nothing_to_show_beyond_the_radius_is_still_one_the_radius_left_out(tmp_path):
    court, _, _ = court_for(tmp_path, {"post": [Thing("post", data="post")]}, {"2": {"representations": [rep("post")]}})

    tally = court.add([item(2), item(404, (0.0, -60.0, 0.0))], 30)

    assert tally.beyond == 1 and tally.everything() is None, "the whole map would count it among its objects"


def test_the_log_names_the_pictures_that_are_thinnest_on_their_surface():
    def named(name, area, distance=0.0):
        made = skin(area, distance=distance)
        made.mesh = SimpleNamespace(name=name)
        return made

    lines = forge.coarsest([named("post", 4.0), named("ring", 4.0e6), named("hill", 10000.0, 600.0), named("none", 0.0)], count=2)

    assert lines == ["Coarse picture: ring 4000000 m2 in 1024 px, 0.51 texels a meter", "Coarse picture: hill 10000 m2 in 128 px, 1.28 texels a meter"]


class Files:
    def __init__(self, made=True):
        self.made, self.done = made, []

    def exists(self, path):
        return self.made

    def replace(self, path):
        self.done.append(("replace", path))

    def remove(self, path):
        self.done.append(("remove", path))


def process(code, out="", err=""):
    return SimpleNamespace(returncode=code, stdout=out, stderr=err)


def test_an_optimised_file_takes_the_plain_ones_place_and_the_log_says_what_was_done():
    files = Files()
    lines = forge.optimize_court(lambda command: process(0, "noise\nISR_COURT_OPTIMIZED nodes 5->4 draw_calls 5->4 instanced_meshes 1 instances 2\n"), ["node"], "a.glb.optimized", files)

    assert lines == ["ISR_COURT_OPTIMIZED nodes 5->4 draw_calls 5->4 instanced_meshes 1 instances 2"]
    assert files.done == [("replace", "a.glb.optimized")]


@pytest.mark.parametrize("run, made, reason", [
    (lambda command: process(1, "", "Error: bad glb\n  at x"), False, "RuntimeError: exit 1: Error: bad glb at x"),
    (lambda command: process(0, "fine"), False, "RuntimeError: exit 0: fine"),
    (lambda command: (_ for _ in ()).throw(FileNotFoundError("node")), False, "FileNotFoundError: node"),
    (lambda command: (_ for _ in ()).throw(TimeoutError("took 180 s")), False, "TimeoutError: took 180 s"),
])
def test_an_optimisation_that_fails_leaves_the_plain_glb_and_says_so_without_failing_the_court(run, made, reason):
    files = Files(made)

    lines = forge.optimize_court(run, ["node"], "a.glb.optimized", files)

    assert lines == ["ISR_COURT_OPTIMIZE_FAILED " + reason]
    assert files.done == [("remove", "a.glb.optimized")], "never the plain file, and nothing half-written is left"


def test_a_court_that_is_draco_compressed_is_not_optimised_and_says_why():
    ran = []
    lines = forge.optimize_court(ran.append, ["node"], "t", Files(), skip="the meshes are Draco-compressed already")

    assert ran == [] and lines == ["ISR_COURT_OPTIMIZE_FAILED RuntimeError: the meshes are Draco-compressed already"]
