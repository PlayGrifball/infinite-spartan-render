import json
import math
from pathlib import Path
from types import SimpleNamespace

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


def item(global_id, position=(0.0, 0.0, 0.0), variant=0, scale=(1.0, 1.0, 1.0)):
    return SimpleNamespace(global_id=global_id, position=position, variant=variant, scale=scale,
                           rotation_forward=(1.0, 0.0, 0.0), rotation_up=(0.0, 0.0, 1.0))


def court_for(tmp_path, models, definitions, incorrect=()):
    """A court over a data folder holding `models` (name to the meshes its import gives), and what was imported."""
    (tmp_path / "models").mkdir(exist_ok=True)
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
        blockers=["-878406789"], incorrect=list(incorrect), quaternion=lambda rows: ("quat", rows),
        moved=lambda position, location, scale, quat: tuple(p + o * s for p, o, s in zip(position, location, scale)))
    return forge.Court(tmp_path, definitions, blender), imports, scene


def test_the_exporter_writes_one_glb_of_the_selected_geometry_without_materials_and_compresses_only_when_asked():
    options = forge.export_options("out.glb", False)

    assert (options["filepath"], options["export_format"], options["use_selection"]) == ("out.glb", "GLB", True)
    assert (options["export_materials"], options["export_texcoords"], options["export_vertex_color"]) == ("NONE", False, "NONE")
    assert options["export_draco_mesh_compression_enable"] is False
    assert forge.export_options("out.glb", True)["export_draco_mesh_compression_enable"] is True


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


def test_a_mesh_keeps_its_own_offset_in_the_model_scaled_with_the_object(tmp_path):
    court, _, _ = court_for(tmp_path, {"m": [Thing("a", location=(1.0, 0.0, 0.5))]}, {"1": {"representations": [rep("m")]}})

    court.add([item(1, (10.0, 0.0, 0.0), scale=(2.0, 1.0, 4.0))], 30)

    assert court.blender.court.objects.items[0].location == (12.0, 0.0, 2.0)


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


def test_everything_placed_hangs_under_the_root(tmp_path):
    court, _, _ = court_for(tmp_path, {"m": [Thing("a")]}, {"1": {"representations": [rep("m")]}})
    court.add([item(1), item(1)], 30)
    root = Thing("court", data=None)

    court.root_all(root)

    placed = court.blender.court.objects.items
    assert root in placed and root.parent is None
    assert [p.parent for p in placed if p is not root] == [root, root]
