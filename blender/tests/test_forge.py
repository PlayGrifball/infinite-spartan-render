import json
import math

import pytest

import forge


def rep(name, name_int=0, rtgo=False):
    return {"name": name, "name_int": name_int, "model": name, "style": 0, "is_rtgo": rtgo}


def test_the_job_file_names_the_map_the_radius_and_whether_to_compress():
    assert forge.read_job(json.dumps({"Map": "maps/a.mvar", "Radius": 30})) == ("maps/a.mvar", 30.0, False)
    assert forge.read_job(json.dumps({"Map": "m", "Radius": 20.5, "Draco": True})) == ("m", 20.5, True)


@pytest.mark.parametrize("job", [{"Radius": 30}, {"Map": "", "Radius": 30}, {"Map": "m"}, {"Map": "m", "Radius": 0}, {"Map": "m", "Radius": -1}])
def test_a_job_without_a_map_or_a_radius_above_zero_is_refused(job):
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
    assert "within the radius" in tally().problem()
    assert "data folder" in tally(objects=10, skipped=10).problem()
    assert "mesh" in tally(objects=10, models=("a",)).problem()
