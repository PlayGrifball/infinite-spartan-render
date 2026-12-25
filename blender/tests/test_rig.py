import json
import struct
from types import SimpleNamespace

import pytest

import rig


class Recorder:
    def __init__(self):
        self.calls = []

    def __getattr__(self, name):
        return lambda *a, **k: self.calls.append((name, a, k))


def fake_armature(bone_count=2):
    tracks = []

    def new_track():
        track = SimpleNamespace(name=None, strips=Recorder())
        tracks.append(track)
        return track

    animation = SimpleNamespace(action="x", nla_tracks=SimpleNamespace(new=new_track))
    bones = [SimpleNamespace(location=(1, 2, 3), rotation_quaternion=(0, 1, 0, 0), scale=(2, 2, 2)) for _ in range(bone_count)]
    armature = SimpleNamespace(animation_data_create=lambda: animation, pose=SimpleNamespace(bones=bones))
    return armature, animation, tracks, bones


def test_each_pose_becomes_a_named_track_and_the_rig_is_left_at_rest():
    armature, animation, tracks, bones = fake_armature()
    loaded = []

    def load(path, name):
        loaded.append((path, name))
        return f"action-{name}"

    rig.add_pose_clips(armature, [("neutral", "n.anim"), ("stance", "s.anim")], load)

    assert loaded == [("n.anim", "neutral"), ("s.anim", "stance")]
    assert [t.name for t in tracks] == ["neutral", "stance"]
    assert [t.strips.calls for t in tracks] == [[("new", ("neutral", 1, "action-neutral"), {})], [("new", ("stance", 1, "action-stance"), {})]]
    assert animation.action is None
    assert all(b.location == (0, 0, 0) and b.rotation_quaternion == (1, 0, 0, 0) and b.scale == (1, 1, 1) for b in bones)


@pytest.mark.parametrize("still, frames", [(False, ["a", "b", "c"]), (True, ["a"])])
def test_read_clip_keeps_every_frame_for_a_model_and_the_first_for_a_picture(tmp_path, still, frames):
    path = tmp_path / "pose.ekuranim"
    path.write_bytes(b"data")
    seen = {}

    class Clip:
        def read(self, fh):
            seen["bytes"] = fh.read()
            self.frames, self.total_frames = ["a", "b", "c"], 3

    imported = []
    anim_data = SimpleNamespace(AnimationData=Clip)
    anim_import = SimpleNamespace(import_animation=lambda armature, clip, name: imported.append((armature, clip.frames, clip.total_frames, name)) or "action")

    assert rig.read_clip(anim_data, anim_import, "arm", str(path), "stance", still=still) == "action"
    assert seen["bytes"] == b"data"
    assert imported == [("arm", frames, len(frames), "stance")]


def test_the_clips_play_at_the_games_frame_rate():
    scene = SimpleNamespace(render=SimpleNamespace(fps=24, fps_base=1.001))

    rig.set_frame_rate(scene)

    assert scene.render.fps / scene.render.fps_base == 30


def test_only_armature_modifiers_are_shown():
    armature_modifier = SimpleNamespace(type="ARMATURE", show_viewport=False)
    other = SimpleNamespace(type="SUBSURF", show_viewport=False)

    rig.show_armature_modifiers([SimpleNamespace(modifiers=[armature_modifier, other])])

    assert armature_modifier.show_viewport is True
    assert other.show_viewport is False


def test_export_selects_everything_and_writes_a_rigged_glb_with_nla_clips():
    exported = []
    selected = []
    obj = SimpleNamespace(select_set=lambda v: selected.append(("obj", v)))
    armature = SimpleNamespace(select_set=lambda v: selected.append(("armature", v)))

    rig.export_glb(lambda **k: exported.append(k), "out.glb", [obj], armature)
    (options,) = exported

    assert selected == [("obj", True), ("armature", True)]
    assert options["filepath"] == "out.glb"
    assert options["export_skins"] is True
    assert options["export_animations"] is True
    assert options["export_animation_mode"] == "NLA_TRACKS"
    assert options["export_anim_slide_to_zero"] is True, "keys start at frame 1: a looping clip would hold its first pose a frame longer"
    assert options["export_optimize_disable_viewport"] is True, "sampling a clip's bones need not deform the meshes on every frame"
    assert options["export_optimize_animation_keep_anim_object"] is True, "a weapon's one-key visibility clips are constant, and dropped otherwise"
    # Close up, a normal map's JPEG blocks shade as lumps: high quality, and the tangents its bake used
    assert options["export_jpeg_quality"] >= 95
    assert options["export_tangents"] is True


def test_the_model_is_exported_with_no_more_options_and_the_light_model_with_its_own():
    exported = []
    obj = SimpleNamespace(select_set=lambda v: None)

    rig.export_glb(lambda **k: exported.append(k), "out.glb", [obj], obj)
    rig.export_glb(lambda **k: exported.append(k), "lite.glb", [obj], obj, export_frame_step=2)
    model, light = exported

    assert "export_frame_step" not in model
    assert light == {**model, "filepath": "lite.glb", "export_frame_step": 2}


def test_only_what_is_exported_stays_in_the_scene():
    mesh, armature, marker, camera = (SimpleNamespace(name=n) for n in ("mesh", "armature", "marker", "camera"))
    scene = [mesh, marker, armature, camera]

    batches = []

    def batch_remove(xs):
        batches.append(xs)
        for x in xs:
            scene.remove(x)

    rig.remove_all_but(scene, [mesh, armature], batch_remove)

    assert scene == [mesh, armature]
    assert batches == [[marker, camera]], "one batch: removed one by one they took 15 s"


def test_find_stance_returns_the_first_matching_file_and_none_when_there_is_none(tmp_path):
    stances = tmp_path / "stances"
    stances.mkdir()
    (stances / "anim_7_b.ekuranim").write_bytes(b"")
    (stances / "anim_7_a.ekuranim").write_bytes(b"")

    assert rig.find_stance(tmp_path, 7) == stances / "anim_7_a.ekuranim"
    assert rig.find_stance(tmp_path, 8) is None


def test_the_rest_pose_also_clears_euler_and_axis_angle_rotation():
    armature, _, _, bones = fake_armature(1)
    bones[0].rotation_euler = (1, 2, 3)
    bones[0].rotation_axis_angle = (1, 0, 0, 1)

    rig.add_pose_clips(armature, [], lambda path, name: None)

    assert bones[0].rotation_euler == (0, 0, 0)
    assert bones[0].rotation_axis_angle == (0, 0, 1, 0)


def test_glb_textures_are_small_enough_for_a_phone_unless_full():
    assert rig.texture_size(False) == 512
    assert rig.texture_size(True) == 2048


def test_an_emission_map_with_no_light_in_it_is_skipped():
    black = [0.0, 0.0, 0.0, 1.0] * 4
    glowing = [0.0, 0.0, 0.0, 1.0] * 3 + [0.0, 0.2, 0.0, 1.0]
    assert not rig.has_light(black)
    assert rig.has_light(glowing)


def fake_object(name, scale=(0.3, 0.3, 0.3)):
    tracks = []

    def new_track():
        track = SimpleNamespace(name=None, strips=Recorder())
        tracks.append(track)
        return track

    keys = []
    animation = SimpleNamespace(action=None, nla_tracks=SimpleNamespace(new=new_track))
    obj = SimpleNamespace(name=name, scale=scale, animation_data_create=lambda: animation)
    obj.keyframe_insert = lambda data_path, frame: keys.append((animation.action, data_path, frame, tuple(obj.scale)))
    return obj, animation, tracks, keys


def test_a_weapon_is_keyed_into_each_clip_and_scaled_to_nothing_where_it_is_not_held():
    gun, animation, tracks, keys = fake_object("gun")

    rig.key_clip(gun, "neutral", False, lambda name: f"action-{name}")
    rig.key_clip(gun, "stance", True, lambda name: f"action-{name}")

    assert [t.name for t in tracks] == ["neutral", "stance"]
    assert [t.strips.calls for t in tracks] == [[("new", ("neutral", 1, "action-gun-neutral"), {})], [("new", ("stance", 1, "action-gun-stance"), {})]]
    assert [(a, p, s) for a, p, _, s in keys if p == "scale"] == [("action-gun-neutral", "scale", (0, 0, 0)), ("action-gun-stance", "scale", (0.3, 0.3, 0.3))]
    assert {p for _, p, _, _ in keys} == {"location", "rotation_quaternion", "scale"}, "where it is in that pose, not only whether"
    assert animation.action is None
    assert tuple(gun.scale) == (0.3, 0.3, 0.3)


def test_a_baked_objects_clips_are_muted_and_unmuted():
    tracks = [SimpleNamespace(mute=False), SimpleNamespace(mute=False)]
    gun = SimpleNamespace(animation_data=SimpleNamespace(nla_tracks=tracks))

    rig.mute_clips([gun, SimpleNamespace(animation_data=None)], True)
    muted = [t.mute for t in tracks]
    rig.mute_clips([gun], False)

    assert muted == [True, True] and [t.mute for t in tracks] == [False, False]


def test_the_all_poses_clips_name_each_pose_and_its_weapon():
    poses = [{"pose": "Noble Command", "stance": 1, "weaponTag": -40348340}, {"pose": "Wave", "stance": 2, "weaponTag": None}, {"pose": "Odd", "stance": 3, "weaponTag": 9}]
    weapons = [{"name": "VK78 Commando Rifle", "tags": [-40348340]}]

    assert rig.pose_clips(poses, weapons) == [("Noble Command", 1, "VK78 Commando Rifle"), ("Wave", 2, None), ("Odd", 3, None)]


def test_each_pose_is_announced_while_it_is_the_rigs_action():
    armature, animation, tracks, _ = fake_armature()
    seen = []

    def load(path, name):
        animation.action = f"action-{name}"
        return animation.action

    rig.add_pose_clips(armature, [("neutral", "n"), ("stance", "s")], load, lambda name: seen.append((name, animation.action)))

    assert seen == [("neutral", "action-neutral"), ("stance", "action-stance")]


def test_a_weapon_is_held_on_the_right_hand_grip():
    assert rig.WEAPON_BONE == "b_r_grip"


def test_the_spartans_weapon_marker_is_a_unit_quaternion_in_halo_order():
    x, y, z, w = rig.SPARTAN_WEAPON_MARKER[1]
    assert abs(w * w + x * x + y * y + z * z - 1) < 0.01


def test_a_weapon_whose_hand_marker_matches_the_spartans_sits_on_the_grip():
    position, rotation = rig.SPARTAN_WEAPON_MARKER
    same = {"right_hand_spartan": (tuple(v * rig.UNIT for v in position), rotation)}

    t, q = rig.hand_offset(same)

    assert close(t, (0, 0, 0)) and close(q, (1, 0, 0, 0))


def test_the_hand_offset_turns_by_the_spartans_marker_and_back_by_the_weapons(monkeypatch):
    quarter_z = (0, 0, 2 ** -0.5, 2 ** -0.5)
    monkeypatch.setattr(rig, "SPARTAN_WEAPON_MARKER", ((0, 0, 0), quarter_z))
    weapon = {"right_hand": ((1.0, 0, 0), (0, 0, 0, 1)), "other": ((9, 9, 9), (0, 0, 0, 1))}

    t, q = rig.hand_offset(weapon)

    assert close(q, (2 ** -0.5, 0, 0, 2 ** -0.5))
    assert close(t, (0, -1.0, 0)), "the weapon's hand marker, turned a quarter, is brought back onto the grip"
    assert close(rig.hand_offset({})[1], (2 ** -0.5, 0, 0, 2 ** -0.5)), "no hand marker: the Spartan's marker alone"


class FakeMaterials:
    def __init__(self, fail=()):
        self.removed, self.ran, self.fail = [], [], fail

    def remove_nodes(self, tree):
        self.removed.append(tree)

    def run_material(self, material, tree):
        if material in self.fail:
            raise ValueError("bad")
        self.ran.append((material, tree))


def slot(name, tree="tree"):
    return SimpleNamespace(name=name, material=SimpleNamespace(node_tree=tree) if tree else None)


def test_materials_are_applied_once_each_and_every_problem_is_named(tmp_path):
    (tmp_path / "materials").mkdir()
    for name in ("11", "12", "13"):
        (tmp_path / "materials" / f"{name}.json").write_text("{}")
    mo = FakeMaterials(fail=("m13",))
    done, missing, problems = set(), set(), []
    reads = {"11": "m11", "12": None, "13": "m13"}

    rig.apply_materials(
        [slot("11"), slot("11.001"), slot("12"), slot("13"), slot("99"), slot("Material"), slot("14", tree=None)],
        tmp_path, mo, lambda p: reads[p.stem], done, missing, problems)

    assert mo.ran == [("m11", "tree")]
    assert done == {"11", "12", "13"}
    assert missing == {"99", "Material"}
    assert problems == ["material 12: unreadable JSON", "material 13: ValueError('bad')", "material 99: no JSON in the data folder"]


def test_a_weapon_is_found_by_name_only_when_its_model_is_in_the_data(tmp_path):
    weapons = tmp_path / "weapons.json"
    weapons.write_text('[{"name": "VK78 Commando Rifle", "model": "commando"}, {"name": "Energy Sword", "model": "energy_sword"}]')
    (tmp_path / "models").mkdir()
    (tmp_path / "models" / "commando.ekur").write_bytes(b"x")

    assert rig.weapon_model(weapons, tmp_path, "VK78 Commando Rifle") == tmp_path / "models" / "commando.ekur"
    assert rig.weapon_model(weapons, tmp_path, "Energy Sword") is None
    assert rig.weapon_model(weapons, tmp_path, "Nope") is None


def mesh(name, permutation, linked=True):
    return SimpleNamespace(name=name, permutation=permutation, users_collection=["c"] if linked else [])


def test_the_default_build_is_kept_and_linked_and_the_other_builds_removed():
    default, other, loose = mesh("a", rig.DEFAULT_PERMUTATION), mesh("b", 5), mesh("c", rig.DEFAULT_PERMUTATION, linked=False)
    removed, linked = [], []

    kept = rig.keep_default_build([default, other, loose], lambda x: x.permutation, removed.append, linked.append)

    assert kept == [default, loose]
    assert removed == [other]
    assert linked == [loose]


def test_a_model_without_a_default_build_keeps_every_mesh():
    meshes = [mesh("a", 5), mesh("b", 6)]

    assert rig.keep_default_build(meshes, lambda x: x.permutation, lambda x: None, lambda x: None) == meshes


def test_select_only_selects_just_the_chosen():
    seen = {}
    objects = [SimpleNamespace(name=n, select_set=lambda v, n=n: seen.__setitem__(n, v)) for n in "abc"]

    rig.select_only(objects, objects[1:2])

    assert seen == {"a": False, "b": True, "c": False}


class M:
    # A stand-in for mathutils.Matrix: composes names, so the test reads the order of the products.
    def __init__(self, name):
        self.name = name

    def __matmul__(self, other):
        return M(f"{self.name}*{other.name}")

    def decompose(self):
        return (f"loc({self.name})", f"rot({self.name})", "scale")

    @staticmethod
    def LocRotScale(location, rotation, scale):
        return M(f"[{location},{rotation},{scale}]")


def test_a_held_weapon_goes_on_the_grip_bone_where_the_pose_puts_it_moved_by_its_offset():
    armature = SimpleNamespace(matrix_world=M("arm"), pose=SimpleNamespace(bones={rig.WEAPON_BONE: SimpleNamespace(matrix=M("grip"))}))

    hand = rig.hand_matrix(armature, M, M("marker"))

    assert hand.name == "[loc(arm*grip),rot(arm*grip),(1, 1, 1)]*marker", "unscaled grip, then the weapon's offset from it"


class Material:
    def __init__(self, name):
        self.name = name

    def copy(self):
        return Material(self.name + ".001")


def test_a_weapon_gets_its_own_copy_of_a_material_the_armor_also_uses():
    shared, own = Material("7"), Material("8")
    armor = SimpleNamespace(material_slots=[SimpleNamespace(material=shared)])
    gun = SimpleNamespace(material_slots=[SimpleNamespace(material=shared), SimpleNamespace(material=own), SimpleNamespace(material=None)])

    rig.own_materials([gun], [armor])

    assert [s.material.name if s.material else None for s in gun.material_slots] == ["7.001", "8", None]
    assert armor.material_slots[0].material is shared


def test_a_bake_key_changes_with_the_script_files_and_with_what_is_baked(tmp_path):
    script, helpers = tmp_path / "spartan.py", tmp_path / "rig.py"
    script.write_text("a")
    helpers.write_text("b")
    key = rig.bake_key(tmp_path / "bakes", [script, helpers], "armor", ["Mark VII"])

    helpers.write_text("c")
    changed_helpers = rig.bake_key(tmp_path / "bakes", [script, helpers], "armor", ["Mark VII"])
    other_parts = rig.bake_key(tmp_path / "bakes", [script, helpers], "armor", ["Yoroi"])
    weapon = rig.bake_key(tmp_path / "bakes", [script, helpers], "weapon", ["Mark VII"])

    assert key.parent == tmp_path / "bakes"
    assert len({key, changed_helpers, other_parts, weapon}) == 4


def test_a_weapons_entry_is_found_by_name(tmp_path):
    weapons = tmp_path / "weapons.json"
    weapons.write_text('[{"name": "A", "model": "a"}]')

    assert rig.weapon_entry(weapons, "A") == {"name": "A", "model": "a"}
    assert rig.weapon_entry(weapons, "B") is None


def apply(rows, v):
    return tuple(sum(r * x for r, x in zip(row, v)) for row in rows)


def close(a, b):
    return all(abs(x - y) < 1e-6 for x, y in zip(a, b))


def test_aim_rotation_turns_one_direction_onto_another():
    quarter = rig.aim_rotation((1, 0, 0), (0, 2, 0))
    assert close(apply(quarter, (1, 0, 0)), (0, 1, 0))
    assert close(apply(quarter, (0, 0, 1)), (0, 0, 1)), "about their common perpendicular, so nothing else turns"
    assert close(apply(rig.aim_rotation((0, 0, 3), (0, 0, 1)), (5, 6, 7)), (5, 6, 7))
    assert close(apply(rig.aim_rotation((1, 0, 0), (-1, 0, 0)), (1, 0, 0)), (-1, 0, 0))


def test_a_two_handed_hold_turns_the_gun_so_its_foregrip_points_at_the_off_hand():
    turn = rig.off_hand_turn(grip=(0, 0, 0), foregrip=(0.3, 0, 0), off_grip=(0.25, 0.1, 0.05))

    aimed = apply(turn, (0.3, 0, 0))
    length = (0.25 ** 2 + 0.1 ** 2 + 0.05 ** 2) ** 0.5
    assert close(aimed, (0.3 * 0.25 / length, 0.3 * 0.1 / length, 0.3 * 0.05 / length))


def test_a_one_handed_hold_leaves_the_gun_alone():
    assert rig.off_hand_turn(grip=(0, 0, 0), foregrip=(0.3, 0, 0), off_grip=(-0.5, 0.4, -0.6)) is None


def test_a_models_markers_are_read_in_metres_from_their_first_instance():
    def instance(p, r):
        return SimpleNamespace(position=SimpleNamespace(vector=p), rotation=SimpleNamespace(vector=r))
    model = SimpleNamespace(markers=[
        SimpleNamespace(name="left_hand_spartan", instances=[instance((0.1, 0, 0), (0, 0, 0, 1)), instance((5, 5, 5), (0, 0, 0, 1))]),
        SimpleNamespace(name="empty", instances=[]),
    ])

    markers = rig.markers_of(model)

    assert list(markers) == ["left_hand_spartan"]
    assert close(markers["left_hand_spartan"][0], (0.1 * rig.UNIT, 0, 0))


def test_a_material_whose_shader_was_not_extracted_is_reported_so_it_can_be_drawn_some_other_way(tmp_path):
    (tmp_path / "materials").mkdir()
    for name in ("21", "22"):
        (tmp_path / "materials" / f"{name}.json").write_text("{}")
    reads = {"21": {"shader_type": "Unknown"}, "22": {"shader_type": "Layered"}}
    unknown = set()

    rig.apply_materials([slot("21"), slot("22")], tmp_path, FakeMaterials(), lambda p: reads[p.stem], set(), set(), [], unknown)

    assert unknown == {"21"}


def test_no_turn_for_a_foregrip_at_the_grip_or_a_turn_too_large_to_be_a_hold():
    assert rig.off_hand_turn(grip=(0, 0, 0), foregrip=(0.02, 0, 0), off_grip=(0.03, 0.01, 0)) is None, "cupped pistol hands"
    assert rig.off_hand_turn(grip=(0, 0, 0), foregrip=(0.3, 0, 0), off_grip=(0, 0, 0)) is None, "off hand at the grip"
    assert rig.off_hand_turn(grip=(0, 0, 0), foregrip=(0.2, 0, 0), off_grip=(0.05, 0.2, 0), reach=1) is None, "a 76 degree swing"


def test_an_empty_marker_rotation_is_no_turn():
    t, q = rig.hand_offset({"right_hand_spartan": ((0, 0, 0), (0, 0, 0, 0))})

    assert close(q, rig._wxyz(rig.SPARTAN_WEAPON_MARKER[1]))


def test_a_marker_is_placed_through_its_node():
    instance = SimpleNamespace(node_index=4, position=SimpleNamespace(vector=(0.1, 0, 0)), rotation=SimpleNamespace(vector=(0, 0, 0, 1)))
    model = SimpleNamespace(markers=[SimpleNamespace(name="left_hand_spartan", instances=[instance])])
    seen = []

    def place(node, position, rotation):
        seen.append(node)
        return (position[0] + 0.2, position[1], position[2]), rotation

    markers = rig.markers_of(model, place)

    assert seen == [4]
    assert close(markers["left_hand_spartan"][0], (0.3 * rig.UNIT, 0, 0))


class Vec(tuple):
    def __neg__(self):
        return Vec(-x for x in self)


class Mat:
    # A 4x4 stand-in for mathutils.Matrix, enough for both_hands
    def __init__(self, rows):
        self.rows = [list(r) for r in rows]

    def to_4x4(self):
        return Mat([r + [0] for r in self.rows] + [[0, 0, 0, 1]])

    @classmethod
    def Translation(cls, v):
        return cls([[1, 0, 0, v[0]], [0, 1, 0, v[1]], [0, 0, 1, v[2]], [0, 0, 0, 1]])

    def __matmul__(self, other):
        if isinstance(other, Mat):
            return Mat([[sum(self.rows[i][k] * other.rows[k][j] for k in range(4)) for j in range(4)] for i in range(4)])
        return Vec(sum(self.rows[i][k] * (list(other) + [1])[k] for k in range(4)) for i in range(3))


def test_both_hands_turns_the_gun_about_its_grip_point_onto_the_off_hand():
    hand = Mat.Translation((1, 0, 0))
    pivot = Vec((1, 0, 0))

    turned = rig.both_hands(hand, pivot, off_grip=(1.25, 0.1, 0), foregrip=(0.3, 0, 0), matrix=Mat)

    assert close(turned @ (0, 0, 0), (1, 0, 0)), "the grip stays put"
    aimed = turned @ (0.3, 0, 0)
    length = (0.25 ** 2 + 0.1 ** 2) ** 0.5
    assert close(aimed, (1 + 0.3 * 0.25 / length, 0.3 * 0.1 / length, 0))
    assert rig.both_hands(hand, pivot, (1.25, 0.1, 0), None, Mat) is hand


def test_a_hidden_weapon_gets_back_its_full_size_whatever_a_previous_clip_left_on_it():
    gun, _, _, keys = fake_object("gun", scale=(0, 0, 0))

    rig.key_clip(gun, "Wristshot", False, lambda name: name, full=(1, 1, 1))

    assert [s for _, p, _, s in keys if p == "scale"] == [(0, 0, 0)]
    assert tuple(gun.scale) == (1, 1, 1), "baked at its own size, not the scale a clip keyed"


def test_a_tag_listed_for_two_weapons_means_the_first():
    weapons = [{"name": "A", "tags": [5]}, {"name": "B", "tags": [5]}]

    assert rig.pose_clips([{"pose": "P", "stance": 1, "weaponTag": 5}], weapons) == [("P", 1, "A")]


def test_a_weapons_rest_is_its_own_transform_not_a_world_matrix_blender_has_not_updated():
    # Ekur gives each imported mesh its 3.048 scale on the object; its world matrix stays identity until the
    # view layer updates, so a rest read from it would hold the weapon at a third of its size
    class Matrix:
        def __init__(self, scale):
            self.scale = scale

        def copy(self):
            return Matrix(self.scale)

    class Part:
        # Hashable like a Blender object, which the rests are keyed by
        matrix_basis = Matrix(3.048)
        matrix_world = Matrix(1.0)

    part = Part()

    rests = rig.weapon_rests([part])

    assert rests[part].scale == pytest.approx(3.048)
    assert rests[part] is not part.matrix_basis


def piece(name):
    # A hashed region piece: <model>_<permutation>_<region>
    _, permutation, region = name.split("_")
    return SimpleNamespace(name=name, permutation=permutation, region=region)


def test_hashed_defaults_take_the_permutation_that_covers_most_regions_not_the_first_by_name():
    # Mark V [B]'s 2030886328 collection: a kit permutation sorts first but has only one of the three regions;
    # taking it would drop the neck pieces
    kit = piece("1035284876_-347764400_1250001557")
    chest, neck, collar = (piece(f"1035284876_649265451_{r}") for r in ("1250001557", "702769714", "1798246436"))
    other = piece("1035284876_1246348706_1250001557")

    chosen = rig.hashed_defaults([kit, other, chest, neck, collar], lambda x: x.permutation, lambda x: x.region)

    assert chosen == [chest, neck, collar]


def test_hashed_defaults_give_a_region_the_chosen_permutation_lacks_its_own_first_piece():
    a1, b1 = piece("1_10_1"), piece("1_10_2")
    c2, c3 = piece("1_30_3"), piece("1_20_3")

    chosen = rig.hashed_defaults([a1, b1, c2, c3], lambda x: x.permutation, lambda x: x.region)

    assert chosen == [a1, b1, c3]


def test_regions_without_a_mesh_are_the_ones_nothing_kept_covers():
    kept = [piece("1_10_1"), piece("1_10_2")]

    assert rig.regions_without_mesh({"1", "2", "3", "4"}, kept, lambda x: x.region) == ["3", "4"]
    assert rig.regions_without_mesh({"1"}, kept, lambda x: x.region) == []


def test_missing_pieces_name_empty_slots_and_uncovered_body_regions():
    def col(name, *meshes):
        return SimpleNamespace(name=name, objects=list(meshes))

    def mesh(name, region):
        return SimpleNamespace(name=name, type="MESH", region=region)

    helmet, other_helmet = mesh("helmet_A", 1), mesh("helmet_B", 1)
    pad, kit_pad = mesh("l_pad_A", 2), mesh("1_9_2", 2)
    chest, neck = mesh("1_5_10", 10), mesh("1_5_11", 11)
    hashed = lambda n: n.count("_") == 2 and n.replace("_", "").lstrip("-").isdigit()
    collections = [
        col("[REGION] C_helmet", helmet, other_helmet),
        col("[REGION] C_l_pad", pad),
        col("[REGION] C_body", chest, neck),
        col("[KIT] C_l_pad_9", kit_pad),
        col("[REGION] C_empty"),
    ]

    def missing(keep):
        return rig.missing_pieces(collections, keep, hashed, lambda x: x.region, lambda c: c.name.split("_", 1)[1])

    assert missing([helmet, kit_pad, chest, neck]) == [], "a kit part from a [KIT] collection fills its slot"
    assert missing([chest]) == ["body/11", "helmet", "l_pad"]


def glb(doc, binary=b""):
    # A GLB container: JSON chunk, then BIN chunk, each 4-byte aligned


    body = json.dumps(doc).encode()
    body += b" " * (-len(body) % 4)
    binary += b"\0" * (-len(binary) % 4)
    chunks = struct.pack("<I4s", len(body), b"JSON") + body
    if binary:
        chunks += struct.pack("<I4s", len(binary), b"BIN\0") + binary
    return struct.pack("<4sII", b"glTF", 2, 12 + len(chunks)) + chunks


def read_glb(data):


    _, _, total = struct.unpack_from("<4sII", data, 0)
    assert total == len(data)
    length, kind = struct.unpack_from("<I4s", data, 12)
    doc = json.loads(data[20:20 + length])
    rest = 20 + length
    binary = b""
    if rest < total:
        blen, bkind = struct.unpack_from("<I4s", data, rest)
        assert bkind == b"BIN\0"
        binary = data[rest + 8:rest + 8 + blen]
    return doc, binary


def test_energy_sword_materials_are_the_ones_whose_json_says_so():
    found = rig.energy_sword_materials(
        ["-516629453", "armor", "-281267878"],
        {"-516629453": {"shader_type": "EnergySword", "energy_sword": {"emissive_strength": 30.0}, "textures": {"Palette": 7}},
         "armor": {"shader_type": "Layered"},
         "-281267878": {"shader_type": "EnergySword", "energy_sword": None}}.get,
    )

    assert list(found) == ["-516629453"], "a blade with no values is left to the fallback"
    assert found["-516629453"]["textures"] == {"Palette": 7}


def test_the_blade_extension_adds_its_textures_once_and_names_them_per_material():
    doc = {"asset": {"version": "2.0"}, "buffers": [{"byteLength": 4}], "bufferViews": [{"buffer": 0, "byteOffset": 0, "byteLength": 4}],
           "materials": [{"name": "armor"}, {"name": "-516629453"}, {"name": "-281267878.001"}]}
    blades = {
        "-516629453": {"textures": {"Palette": 7, "AlphaMap": 8}, "energy_sword": {"emissive_strength": 30.0}},
        "-281267878": {"textures": {"Palette": 7, "AlphaMap": 8}, "energy_sword": {"emissive_strength": 30.0, "flip_alpha_v": True}},
    }
    images = {7: b"PALETTE", 8: b"ALPHA!"}

    out, binary = read_glb(rig.add_energy_sword(glb(doc, b"geom"), blades, images.get))

    ext = out["materials"][1]["extensions"][rig.ENERGY_SWORD_EXTENSION]
    other = out["materials"][2]["extensions"][rig.ENERGY_SWORD_EXTENSION]
    assert "extensions" not in out["materials"][0]
    assert out["extensionsUsed"] == [rig.ENERGY_SWORD_EXTENSION]
    assert len(out["images"]) == 2, "shared textures are embedded once"
    assert ext["textures"] == other["textures"]
    assert other["values"]["flip_alpha_v"] is True
    palette = out["textures"][ext["textures"]["Palette"]]
    view = out["bufferViews"][out["images"][palette["source"]]["bufferView"]]
    assert binary[view["byteOffset"]:view["byteOffset"] + view["byteLength"]] == b"PALETTE"
    assert out["samplers"][palette["sampler"]]["wrapS"] == 33071, "the palette clamps"
    alpha = out["textures"][ext["textures"]["AlphaMap"]]
    assert out["samplers"][alpha["sampler"]]["wrapS"] == 10497, "the masks repeat"
    assert binary[:4] == b"geom" and view["byteOffset"] % 4 == 0
    assert out["buffers"][0]["byteLength"] == len(binary)


def test_a_glb_without_blades_is_unchanged():
    data = glb({"asset": {"version": "2.0"}, "materials": [{"name": "armor"}]})

    assert rig.add_energy_sword(data, {}, lambda _: b"") == data


class FakeTree:
    # A material node tree: nodes by type, links as (from, to) pairs
    def __init__(self):
        self.made, self.linked = [], []
        self.nodes = SimpleNamespace(clear=self.made.clear, new=self._new)
        self.links = SimpleNamespace(new=lambda a, b: self.linked.append((a, b)))

    def _new(self, kind):
        node = SimpleNamespace(type=kind, inputs={k: SimpleNamespace(default_value=None) for k in ("Base Color", "Emission Color", "Emission Strength", "Alpha", "Surface")},
                               outputs={"BSDF": f"{kind}.BSDF"})
        self.made.append(node)
        return node


def test_a_blade_material_becomes_a_see_through_glow_for_viewers_without_the_extension():
    tree = FakeTree()
    tree.made.append("an old node")
    material = SimpleNamespace(name="-516629453", node_tree=tree, surface_render_method="DITHERED")

    rig.plain_blade_material(material)

    bsdf = next(n for n in tree.made if n.type == "ShaderNodeBsdfPrincipled")
    assert "an old node" not in tree.made
    assert 0 < bsdf.inputs["Alpha"].default_value < 1
    assert bsdf.inputs["Emission Strength"].default_value > 0
    assert material.surface_render_method == "BLENDED"
    assert material.name == "-516629453", "the extension finds it by name"


def test_an_object_is_a_blade_only_when_all_its_materials_are():
    blades = {"-516629453": {}, "-281267878": {}}
    mat = lambda n: SimpleNamespace(material=SimpleNamespace(name=n))

    assert rig.blade_only([mat("-516629453"), mat("-281267878.001")], blades)
    assert not rig.blade_only([mat("-516629453"), mat("hilt")], blades)
    assert not rig.blade_only([SimpleNamespace(material=None)], blades)


def test_blade_textures_shrink_to_the_model_texture_size_keeping_their_shape():
    assert rig.fit_size(1024, 256, 512) == (512, 128)
    assert rig.fit_size(448, 448, 512) == (448, 448)
    assert rig.fit_size(1, 1, 512) == (1, 1)


def test_a_blade_whose_textures_are_all_missing_gets_no_extension_and_keeps_the_fallback():
    data = glb({"asset": {"version": "2.0"}, "materials": [{"name": "-516629453"}]})
    blades = {"-516629453": {"textures": {"Palette": 7}, "energy_sword": {"emissive_strength": 30.0}}}

    assert rig.add_energy_sword(data, blades, lambda _: None) == data


class Sock:
    # A node socket: equal only to itself, as Blender's are (SimpleNamespace would compare by value)
    def __init__(self, default_value, is_linked=False):
        self.default_value, self.is_linked = default_value, is_linked


class FakeLinks(list):
    def remove(self, link):
        super().remove(link)

    def new(self, a, b):
        self.append(SimpleNamespace(from_socket=a, to_socket=b))


def principled(metallic, linked_from=None):
    socket = Sock(metallic, linked_from is not None)
    return SimpleNamespace(type="BSDF_PRINCIPLED", inputs={"Metallic": socket}), socket


def test_metal_is_off_while_the_colour_bakes_then_back_as_it_was():
    # A metal's diffuse colour is black: the colour pass must see its base colour. Ekur's Principled nodes sit inside
    # node groups, some with a texture driving Metallic.
    plain, plain_socket = principled(1.0)
    driven, driven_socket = principled(0.0, linked_from="mask")
    links = FakeLinks()
    links.new("mask", driven_socket)
    group_tree = SimpleNamespace(nodes=[driven], links=links)
    group = SimpleNamespace(type="GROUP", node_tree=group_tree, inputs={})
    top = SimpleNamespace(nodes=[plain, group], links=FakeLinks())

    restore = rig.metal_off([top])

    assert plain_socket.default_value == pytest.approx(0.0)
    assert driven_socket.default_value == pytest.approx(0.0)
    assert not [l for l in links if l.to_socket is driven_socket]

    restore()

    assert plain_socket.default_value == pytest.approx(1.0)
    assert [l.from_socket for l in links if l.to_socket is driven_socket] == ["mask"]


def test_metal_off_visits_a_shared_node_group_once():
    node, socket = principled(1.0)
    shared = SimpleNamespace(nodes=[node], links=FakeLinks())
    a = SimpleNamespace(nodes=[SimpleNamespace(type="GROUP", node_tree=shared, inputs={})], links=FakeLinks())
    b = SimpleNamespace(nodes=[SimpleNamespace(type="GROUP", node_tree=shared, inputs={})], links=FakeLinks())

    restore = rig.metal_off([a, b])
    restore()

    assert socket.default_value == pytest.approx(1.0), "restored to its own value, not the zero a second visit would have saved"


def emissive_principled(metallic, emission=(0.0, 0.0, 0.0, 1.0), strength=0.0):
    sockets = {
        "Metallic": Sock(metallic),
        "Emission Color": Sock(emission),
        "Emission Strength": Sock(strength),
    }
    return SimpleNamespace(type="BSDF_PRINCIPLED", inputs=sockets), sockets


def test_the_metallic_pass_bakes_metallic_through_emission_then_puts_the_glow_back():
    # Blender bakes no metallic pass: for one EMIT bake, each Principled shows its Metallic as its emission
    plain, plain_in = emissive_principled(1.0, emission=(0.2, 0.4, 1.0, 1.0), strength=5.0)
    driven, driven_in = emissive_principled(0.0)
    links = FakeLinks()
    links.new("metal mask", driven_in["Metallic"])
    links.new("glow mask", driven_in["Emission Color"])
    group = SimpleNamespace(type="GROUP", node_tree=SimpleNamespace(nodes=[driven], links=links), inputs={})
    top = SimpleNamespace(nodes=[plain, group], links=FakeLinks())

    restore = rig.metallic_as_emission([top])

    assert plain_in["Emission Color"].default_value == pytest.approx((1.0, 1.0, 1.0, 1.0))
    assert plain_in["Emission Strength"].default_value == pytest.approx(1.0)
    assert [l.from_socket for l in links if l.to_socket is driven_in["Emission Color"]] == ["metal mask"]

    restore()

    assert plain_in["Emission Color"].default_value == pytest.approx((0.2, 0.4, 1.0, 1.0))
    assert plain_in["Emission Strength"].default_value == pytest.approx(5.0)
    assert [l.from_socket for l in links if l.to_socket is driven_in["Emission Color"]] == ["glow mask"]
    assert [l.from_socket for l in links if l.to_socket is driven_in["Metallic"]] == ["metal mask"]


def test_the_metallic_pass_shows_the_metal_of_what_does_not_glow_and_puts_the_glows_strength_back():
    # Ekur's layered shader feeds the strength with how much each place glows: none, on nearly all of a Spartan
    driven, inputs = emissive_principled(0.0, strength=0.0)
    tree = SimpleNamespace(nodes=[driven], links=FakeLinks())
    tree.links.new("metal mask", inputs["Metallic"])
    tree.links.new("how much it glows", inputs["Emission Strength"])

    restore = rig.metallic_as_emission([tree])

    into = lambda name: [link.from_socket for link in tree.links if link.to_socket is inputs[name]]
    assert into("Emission Color") == ["metal mask"] and into("Emission Strength") == []
    assert inputs["Emission Strength"].default_value == pytest.approx(1.0)

    restore()

    assert into("Emission Color") == [] and into("Emission Strength") == ["how much it glows"]
    assert inputs["Emission Strength"].default_value == pytest.approx(0.0)


class SurfaceTree:
    """A node group as surface_as_emission changes it: its nodes, and what each input is fed by."""

    def __init__(self, nodes):
        self.nodes, self.links = FakeNodes(nodes), FakeLinks()


class FakeNodes(list):
    def new(self, kind):
        names = {"ShaderNodeCombineColor": (["Red", "Green", "Blue"], ["Color"]), "ShaderNodeSeparateColor": (["Color"], ["Red", "Green", "Blue"])}[kind]
        made = SimpleNamespace(type=kind, inputs={n: SimpleNamespace(name=n, default_value=0.0) for n in names[0]},
                               outputs={n: SimpleNamespace(name=n) for n in names[1]})
        self.append(made)
        return made


def fed(tree, socket):
    return [link.from_socket for link in tree.links if link.to_socket is socket]


@pytest.mark.parametrize("worn", [True, False])
def test_a_surfaces_occlusion_roughness_and_metal_bake_as_one_light_whatever_feeds_its_own(worn):
    driven, inputs = emissive_principled(0.0, strength=0.0)
    inputs["Roughness"] = SimpleNamespace(default_value=0.4)
    given = SimpleNamespace(type="GROUP_INPUT", outputs=[SimpleNamespace(name="ASG Texture" if worn else "Mask 0")], inputs={})
    tree = SurfaceTree([driven, given])
    tree.links.new("metal", inputs["Metallic"])
    tree.links.new("glow", inputs["Emission Color"])
    tree.links.new("how much it glows", inputs["Emission Strength"])

    restore = rig.surface_as_emission([tree])

    combined = next(node for node in tree.nodes if node.type == "ShaderNodeCombineColor")
    assert fed(tree, inputs["Emission Color"]) == [combined.outputs["Color"]]
    assert fed(tree, inputs["Emission Strength"]) == [] and inputs["Emission Strength"].default_value == pytest.approx(1.0)
    assert combined.inputs["Green"].default_value == pytest.approx(0.4) and fed(tree, combined.inputs["Blue"]) == ["metal"]
    assert len(fed(tree, combined.inputs["Red"])) == int(worn) and combined.inputs["Red"].default_value == pytest.approx(1.0)

    tree.links[:] = [link for link in tree.links if link.from_socket is not combined.outputs["Color"]]  # as Blender does with a node that goes
    restore()

    assert tree.nodes == [driven, given]
    assert fed(tree, inputs["Emission Color"]) == ["glow"] and fed(tree, inputs["Emission Strength"]) == ["how much it glows"]
    assert inputs["Emission Strength"].default_value == pytest.approx(0.0)


def test_the_colours_are_baked_without_the_wears_occlusion_which_is_put_back():
    amount = SimpleNamespace(default_value=1.0)
    tree = SimpleNamespace(nodes=[SimpleNamespace(type="GROUP", inputs={"AO Amount": amount}), SimpleNamespace(type="GROUP", inputs={})])

    restore = rig.occlusion_off([tree])
    assert amount.default_value == pytest.approx(0.0)
    restore()
    assert amount.default_value == pytest.approx(1.0)


class FakeUvs:
    # A UV layer's data as Blender hands it over: foreach_get and foreach_set on a flat u, v list
    def __init__(self, points):
        self.flat = [float(c) for p in points for c in p]

    def __len__(self):
        return len(self.flat) // 2

    def foreach_get(self, name, out):
        assert name == "uv"
        out[:] = self.flat

    def foreach_set(self, name, values):
        assert name == "uv"
        self.flat = list(values)


def test_a_bake_unwrap_round_trips_through_its_cached_bytes():
    # A cached bake is only valid on the unwrap it was baked into: the cache keeps that unwrap with the textures
    baked = FakeUvs([(0.0, 0.25), (0.5, 1.0), (0.125, 0.75)])
    later = FakeUvs([(9.0, 9.0), (9.0, 9.0), (9.0, 9.0)])

    assert rig.load_uvs(later, rig.uvs_bytes(baked)) is True
    assert later.flat == baked.flat


def test_a_cached_unwrap_of_another_mesh_is_refused():
    cached = rig.uvs_bytes(FakeUvs([(0.0, 0.0), (1.0, 1.0)]))
    bigger = FakeUvs([(0.5, 0.5)] * 3)

    assert rig.load_uvs(bigger, cached) is False
    assert bigger.flat == [0.5] * 6, "left as it was, to be baked again"
    assert rig.load_uvs(bigger, b"") is False


class FakeLayer:
    def __init__(self, name):
        self.name = name
        self.active_render = False


def test_the_export_carries_only_the_bake_unwrap_and_renders_with_it():
    # The game's own UVs would export as TEXCOORD_0 and the baked textures would be read through them
    class Layer:
        # Blender hands out a layer by its place in the list: after a removal an older one names another layer
        def __init__(self, layers, index):
            self.layers, self.index = layers, index

        name = property(lambda self: self.layers.names[self.index])
        active_render = property(lambda self: self.layers.render == self.name, lambda self, on: setattr(self.layers, "render", self.name))

    class Layers:
        def __init__(self, names):
            self.names, self.render = names, names[0]

        def __iter__(self):
            return iter([Layer(self, i) for i in range(len(self.names))])

        def get(self, name):
            return next((layer for layer in self if layer.name == name), None)

        def remove(self, layer):
            # Blender lists its edit-mode UV selection (.uv_select_vert, ...) among the layers, and cannot remove it
            assert not layer.name.startswith(".")
            del self.names[layer.index]

    layers = Layers(["UV0", ".uv_select_vert", "UV1", "bake"])

    rig.keep_only_uv(layers, "bake")

    assert layers.names == [".uv_select_vert", "bake"]
    assert layers.render == "bake"

    # The game's UV0 is kept beside it when asked: the coating's pictures are read through it
    layers = Layers(["UV0", ".uv_select_vert", "UV1", "bake"])
    rig.keep_only_uv(layers, "bake", also="UV0")
    assert layers.names == ["UV0", ".uv_select_vert", "bake"]
    assert layers.render == "bake"

    # A coated Forge object keeps UV0 and UV1, in their order
    layers = Layers(["UV0", ".uv_select_vert", "UV1", "UV2", "bake"])
    rig.keep_only_uv(layers, "bake", also=("UV0", "UV1"))
    assert layers.names == ["UV0", ".uv_select_vert", "UV1", "bake"]
    assert layers.render == "bake"


def test_a_big_weapon_keeps_the_full_texture_size():
    # The gravity hammer is big on screen: at half size its baked texture is a blur
    assert rig.part_texture_size(512, weapon=True, extent=1.4, body_height=2.1) == 512
    assert rig.part_texture_size(512, weapon=True, extent=0.6, body_height=2.1) == 256, "a pistol stays light"
    assert rig.part_texture_size(512, weapon=False, extent=0.3, body_height=2.1) == 512, "armor is always full size"
    assert rig.part_texture_size(512, weapon=True, extent=1.4, body_height=0) == 256


class FakeUvLayers(list):
    # A mesh's uv_layers: get by name, new, and the active layer
    active = None

    def get(self, name):
        return next((layer for layer in self if layer.name == name), None)

    def new(self, name):
        layer = FakeLayer(name)
        self.append(layer)
        return layer


def test_a_part_bakes_into_its_own_layer_once_while_its_materials_render_with_the_games():
    game = FakeLayer("UVMap")
    game.active_render = True
    layers = FakeUvLayers([game])

    layer = rig.bake_layer(layers, "bake")
    again = rig.bake_layer(layers, "bake")

    assert again is layer and layers.active is layer
    assert [x.name for x in layers] == ["UVMap", "bake"]
    assert game.active_render is True and layer.active_render is False


def test_the_extent_is_the_longest_side_of_the_bounding_box():
    assert rig.extent([(0, 0, 0), (0.2, 1.5, 0.1), (-0.1, 0.4, 2.0)]) == pytest.approx(2.0)
    assert rig.extent([]) == pytest.approx(0.0)


def test_an_unwrap_is_cached_beside_its_textures_and_read_back(tmp_path):
    color = tmp_path / "helmet_color.png"
    path = rig.unwrap_file(color)
    baked = FakeUvs([(0.25, 0.5), (0.75, 1.0)])
    later = FakeUvs([(0.0, 0.0), (0.0, 0.0)])

    assert path == tmp_path / "helmet_uv.bin"
    assert rig.read_unwrap(path, later) is False, "nothing cached yet"
    rig.write_unwrap(path, baked)
    assert rig.read_unwrap(path, later) is True
    assert later.flat == baked.flat
    assert list(tmp_path.iterdir()) == [path], "no partial file left"


def test_the_unwrap_covers_the_whole_part_and_leaves_edit_mode():
    calls = []

    class Group:
        def __init__(self, group):
            self.group = group

        def __getattr__(self, op):
            return lambda **k: calls.append((self.group, op, k))

    rig.smart_unwrap(SimpleNamespace(object=Group("object"), mesh=Group("mesh"), uv=Group("uv")))

    assert [(g, o) for g, o, _ in calls] == [("object", "mode_set"), ("mesh", "select_all"), ("uv", "smart_project"), ("uv", "pack_islands"), ("object", "mode_set")]
    assert calls[0][2] == {"mode": "EDIT"} and calls[-1][2] == {"mode": "OBJECT"}
    assert calls[1][2] == {"action": "SELECT"}
    # Thousands of small islands (a dense weapon): a margin per island would eat the texture, so one fixed margin
    assert calls[2][2]["island_margin"] == 0
    assert calls[3][2]["margin_method"] == "FRACTION" and 0 < calls[3][2]["margin"] < 0.01


def test_a_welded_copy_unwraps_for_the_part_only_when_its_corners_line_up():
    # Welding merges vertices but keeps every face and corner in order; a copy that lost a face cannot hand its UVs back
    part = [(0, 0, 0), (1, 0, 0), (0, 1, 0), (1, 0, 0), (1, 1, 0), (0, 1, 0)]
    welded = [(0, 0, 0), (1, 0, 0), (0, 1, 0), (1, 0, 0.000001), (1, 1, 0), (0, 1, 0)]

    assert rig.same_corners(part, welded) is True
    assert rig.same_corners(part, welded[:3]) is False
    assert rig.same_corners(part, [*welded[:4], (5, 5, 5), welded[5]]) is False


def test_welding_shares_vertices_by_position_and_keeps_every_face_in_order():
    # Two triangles split apart, as the game's meshes are, and a sliver that would collapse if welded
    points = [(0, 0, 0), (1, 0, 0), (0, 1, 0), (1, 0, 0), (1, 1, 0), (0, 1, 0), (0, 0, 0), (0, 0, 0.000001), (2, 2, 2)]
    faces = [(0, 1, 2), (3, 4, 5), (6, 7, 8)]

    verts, welded = rig.weld(points, faces)

    assert welded[0] == (0, 1, 2) and welded[1] == (1, 3, 2), "the two triangles now share an edge"
    assert len(set(welded[2])) == 3, "a face that would collapse keeps its own vertices"
    assert [c for f in welded[:2] for i in f for c in verts[i]] == pytest.approx([c for f in faces[:2] for i in f for c in points[i]])


class Flat:
    # A Blender collection read with foreach_get: a flat list
    def __init__(self, values, width):
        self.values, self.width = list(values), width

    def __len__(self):
        return len(self.values) // self.width

    def foreach_get(self, name, out):
        out[:] = self.values


class FakeMesh:
    def __init__(self, points=(), faces=(), drop_last_face=False):
        self.uv_layers = FakeUvLayers()
        self.drop_last_face = drop_last_face
        self.from_pydata(points, [], faces)

    def from_pydata(self, points, edges, faces):
        # Blender can drop a face it finds degenerate; the copy then no longer lines up
        faces = faces[:-1] if self.drop_last_face else faces
        self.vertices = Flat([c for p in points for c in p], 3)
        self.polygons = [SimpleNamespace(vertices=tuple(f)) for f in faces]
        self.loops = Flat([i for f in faces for i in f], 1)


class FakeUvLayer(FakeLayer):
    def __init__(self, name, count):
        super().__init__(name)
        self.data = FakeUvs([(0.0, 0.0)] * count)


def unwrap_setup(mesh_dropping=False):
    split = [(0, 0, 0), (1, 0, 0), (0, 1, 0), (1, 0, 0), (1, 1, 0), (0, 1, 0)]
    part = SimpleNamespace(name="hammer", data=FakeMesh(split, [(0, 1, 2), (3, 4, 5)]))
    part.data.uv_layers.append(FakeUvLayer("bake", 6))
    part.data.uv_layers.active = part.data.uv_layers[0]
    made, removed, selected = [], [], []

    def new_mesh(name):
        mesh = FakeMesh(drop_last_face=mesh_dropping)
        mesh.uv_layers.new = lambda name: mesh.uv_layers.append(FakeUvLayer(name, len(mesh.loops))) or mesh.uv_layers[-1]
        made.append(mesh)
        return mesh

    data = SimpleNamespace(
        meshes=SimpleNamespace(new=new_mesh, remove=removed.append),
        objects=SimpleNamespace(new=lambda name, mesh: SimpleNamespace(name=name, data=mesh), remove=removed.append))

    def smart_project(**_):
        # The unwrap fills the selected object's active layer: corner n at (n / 10, 0.5)
        layer = selected[-1].data.uv_layers.active
        layer.data.foreach_set("uv", [c for n in range(len(layer.data)) for c in (n / 10, 0.5)])

    noop = lambda **_: None
    ops = SimpleNamespace(object=SimpleNamespace(mode_set=noop), mesh=SimpleNamespace(select_all=noop),
                          uv=SimpleNamespace(smart_project=smart_project, pack_islands=noop))
    welded = rig.unwrap_part(part, "bake", data, lambda obj: None, selected.append, ops)
    return part, made, removed, selected, welded


def test_a_split_part_is_unwrapped_through_a_welded_copy_and_left_selected():
    part, made, removed, selected, welded = unwrap_setup()

    assert welded is True
    assert len(made[0].vertices) == 4, "the two split triangles share their edge in the copy"
    assert part.data.uv_layers.get("bake").data.flat == pytest.approx([c for n in range(6) for c in (n / 10, 0.5)])
    assert len(removed) == 2, "the copy and its mesh are gone"
    assert selected[-1] is part


def test_a_copy_that_lost_a_face_leaves_the_part_to_be_unwrapped_as_it_is():
    part, _, removed, selected, welded = unwrap_setup(mesh_dropping=True)

    assert welded is False
    assert len(removed) == 2
    assert selected[-1] is part
    assert part.data.uv_layers.get("bake").data.flat == pytest.approx([c for n in range(6) for c in (n / 10, 0.5)])


def test_a_failed_unwrap_still_leaves_edit_mode():
    # Removing the welded copy while Blender still edits it is a known way to crash Blender
    calls = []

    def fail(**_):
        raise RuntimeError("pack failed")

    ops = SimpleNamespace(object=SimpleNamespace(mode_set=lambda **k: calls.append(k["mode"])),
                          mesh=SimpleNamespace(select_all=lambda **_: None),
                          uv=SimpleNamespace(smart_project=lambda **_: None, pack_islands=fail))

    with pytest.raises(RuntimeError):
        rig.smart_unwrap(ops)

    assert calls == ["EDIT", "OBJECT"]


def test_an_energy_sword_palette_read_as_data_is_a_material_problem():
    # Read as Non-Color, the palette's sRGB values come out lighter and greyer than in game: fail loudly, not pale
    def image(space):
        return SimpleNamespace(colorspace_settings=SimpleNamespace(name=space))

    images = {"-1961547419": image("Non-Color"), "-151766846": image("sRGB")}
    blades = {"-516629453": {"textures": {"Palette": -1961547419}}, "-689489181": {"textures": {"Palette": -151766846}},
              "-281267878": {"textures": {}}, "-1": {"textures": {"Palette": 404}}}

    problems = rig.blade_palette_problems(blades, images.get)

    assert problems == ["energy sword palette 404 (material -1) was not loaded: the blade material was not built",
                        "energy sword palette -1961547419 (material -516629453) is read as Non-Color, not sRGB"]


BODIES = [{
    "core": "C",
    "bodyTypes": {"Small": [[1, 11], [2, 11]], "Large": [[1, 12], [2, 12]]},
    "leftArm": {"Extremity": [[5, 50]], "Full": [[2, 50], [3, 50], [4, 0]]},
    "rightArm": {},
    "leftLeg": {"Full": [[6, 50]]},
    "rightLeg": {},
}]


def test_the_default_body_and_no_prosthetics_change_nothing():
    assert rig.body_overrides(BODIES, "C", None, {}) == {}
    assert rig.body_overrides(BODIES, "C", "Medium", {"leftArm": "None", "leftLeg": ""}) == {}
    assert rig.body_overrides(BODIES, "Other core", "Small", {"leftArm": "Full"}) == {}


def test_a_body_type_puts_its_pieces_in_place_of_the_base_body():
    assert rig.body_overrides(BODIES, "C", "Large", {}) == {1: 12, 2: 12}


def test_a_prosthetic_wins_a_region_the_body_type_also_names_and_can_empty_a_region():
    overrides = rig.body_overrides(BODIES, "C", "Small", {"leftArm": "Full", "leftLeg": "Full"})

    assert overrides == {1: 11, 2: 50, 3: 50, 4: 0, 6: 50}


def test_an_option_the_core_does_not_have_changes_nothing():
    assert rig.body_overrides(BODIES, "C", "Small", {"rightArm": "Full", "leftArm": "Half"}) == {1: 11, 2: 11}


def test_body_pieces_are_the_named_meshes_and_a_missing_one_leaves_the_base_piece():
    def mesh(region, permutation):
        return SimpleNamespace(name=f"1_{permutation}_{region}", region=region, permutation=permutation)

    base, small_1, small_2, other = mesh(1, 7), mesh(1, 11), mesh(2, 11), mesh(3, 11)

    pieces, replaced, missing = rig.body_pieces([base, small_1, small_2, other, small_1], {1: 11, 2: 11, 4: 0, 5: 50},
                                               lambda x: x.region, lambda x: x.permutation)

    assert pieces == [small_1, small_2]
    assert replaced == {1, 2, 4}, "found pieces and emptied regions replace the base; a missing one does not"
    assert missing == {5: 50}


def test_a_region_the_body_empties_is_not_a_missing_piece():
    def col(name, *meshes):
        return SimpleNamespace(name=name, objects=list(meshes))

    def mesh(name, region):
        return SimpleNamespace(name=name, type="MESH", region=region)

    chest, forearm = mesh("1_5_10", 10), mesh("1_5_11", 11)
    collections = [col("[REGION] C_body", chest, forearm)]
    hashed = lambda n: n.count("_") == 2

    assert rig.missing_pieces(collections, [chest], hashed, lambda x: x.region, lambda c: c.name, replaced={11}) == []
    assert rig.missing_pieces(collections, [chest], hashed, lambda x: x.region, lambda c: c.name) == ["[REGION] C_body/11"]


def test_an_armor_pick_a_body_region_took_is_lost_to_the_body_and_any_other_pick_is_not():
    def mesh(name, region):
        return SimpleNamespace(name=name, region=region)

    glove, other = mesh("l_hand_Grip", 5), mesh("l_hand_Other", 6)

    assert rig.lost_to_body([glove, other], "Grip", {5}, lambda x: x.region)
    assert not rig.lost_to_body([glove, other], "Other", {5}, lambda x: x.region)
    assert not rig.lost_to_body([glove, other], "Missing", {5}, lambda x: x.region)



def test_a_pieces_name_keeps_its_own_dots_and_loses_only_blenders_copy_suffix():
    assert rig.base_name("-2012771059_Series 110.2") == "-2012771059_Series 110.2"
    assert rig.base_name("helmet_Rectifier.003") == "helmet_Rectifier"
    assert rig.base_name("helmet_Rectifier") == "helmet_Rectifier"
    assert rig.base_name("-1155203913.1234") == "-1155203913"
    assert rig.base_name("Mk. VII.12") == "Mk. VII.12"


# The names Blender 5.0.1 gave three objects made with one name each (checked 2026-12-07): it reads a name's own
# trailing ".<digits>" as its counter.
BLENDER_COPIES = {
    "x_Series 110.2": ["x_Series 110.2", "x_Series 110.001", "x_Series 110.003"],
    "x_Foo.100": ["x_Foo.100", "x_Foo.001", "x_Foo.002"],
    "x_Rectifier": ["x_Rectifier", "x_Rectifier.001", "x_Rectifier.002"],
}


@pytest.mark.parametrize("original", BLENDER_COPIES)
def test_a_piece_and_every_copy_blender_makes_of_it_are_that_piece(original):
    wanted = original[2:]
    for name in BLENDER_COPIES[original]:
        assert rig.ends_with_piece(name, wanted), name
        assert rig.is_piece(name[2:], wanted), name


def test_another_piece_is_not_the_piece():
    assert not rig.is_piece("Series 110.2", "Series 110.3")
    assert not rig.is_piece("Series 99", "Series 110.2")
    assert not rig.ends_with_piece("x_Rectifier Mk2", "Rectifier")
    assert not rig.ends_with_piece("x_Series 110", "Series 110.2"), "the original of another piece"


def test_the_meshes_of_a_dotted_piece_are_its_own_and_its_copies():
    def mesh(name):
        return SimpleNamespace(name=name)

    dotted, copy = mesh("Series 110.2"), mesh("Series 110.001")
    assert rig.named_meshes([dotted, copy, mesh("Other")], "Series 110.2") == [dotted, copy]


def test_when_the_undotted_piece_is_there_too_only_the_exact_dotted_name_counts():
    def mesh(name):
        return SimpleNamespace(name=name)

    dotted, undotted, copy = mesh("Series 110.2"), mesh("Series 110"), mesh("Series 110.001")
    assert rig.named_meshes([dotted, undotted, copy], "Series 110.2") == [dotted]
    assert rig.named_meshes([dotted, undotted, copy], "Series 110") == [undotted, copy]


def test_a_pick_with_a_dot_in_its_name_is_found_and_can_be_lost_to_the_body():
    def mesh(name, region):
        return SimpleNamespace(name=name, region=region)

    dotted, copy = mesh("l_hand_Series 110.2", 5), mesh("l_hand_Series 110.001", 5)

    assert rig.lost_to_body([dotted], "Series 110.2", {5}, lambda x: x.region)
    assert rig.lost_to_body([copy], "Series 110.2", {5}, lambda x: x.region)
    assert not rig.lost_to_body([dotted], "Series 99", {5}, lambda x: x.region)


def test_a_pieces_bake_key_follows_the_piece_and_what_colours_it_not_the_rest_of_the_loadout(tmp_path):
    script = tmp_path / "spartan.py"
    script.write_text("x")
    cache = tmp_path / "bakes"
    base = dict(version="v", core="Mark VII", piece=["chest_Hermes", "-1", "2"], coating="c", visor="v1", disable_damage=False, size=1024)
    key = rig.piece_bake_key(cache, [script], **base)

    assert rig.piece_bake_key(cache, [script], **base) == key, "the same piece, coated the same, is the same bake"
    for change in (dict(piece=["helmet_Rectifier", "-3", "4"]), dict(coating="other"), dict(visor="v2"), dict(disable_damage=True),
                   dict(size=512), dict(core="Yoroi"), dict(version="w")):
        assert rig.piece_bake_key(cache, [script], **{**base, **change}) != key, change
    assert key.parent == cache


def test_a_piece_sharing_its_mesh_gets_its_own_and_an_unshared_one_keeps_it():
    copies = []

    def mesh(users):
        m = SimpleNamespace(users=users)
        m.copy = lambda: copies.append(m) or SimpleNamespace(users=1)
        return m

    shared, alone = SimpleNamespace(data=mesh(2)), SimpleNamespace(data=mesh(1))
    before = alone.data
    rig.own_mesh(shared)
    rig.own_mesh(alone)
    assert shared.data.users == 1 and len(copies) == 1
    assert alone.data is before


def test_a_reused_bake_touches_its_textures_and_its_unwrap():
    touched = []
    rig.touch_reused(["a_color.png", "a_rough.png"], "a_uv.bin", touched.append)
    assert touched == ["a_color.png", "a_rough.png", "a_uv.bin"]


def test_a_piece_bakes_alone_with_every_other_mesh_hidden_from_render_and_shown_again_after():
    def thing(kind, hidden=False):
        return SimpleNamespace(type=kind, hide_render=hidden)

    piece, other, already_hidden, armature = thing("MESH"), thing("MESH"), thing("MESH", True), thing("ARMATURE")
    everything = [piece, other, already_hidden, armature]
    seen = []
    rig.bake_alone(everything, piece, lambda: seen.append([x.hide_render for x in everything]))
    assert rig.bake_alone(everything, piece, lambda: "its picture") == "its picture"
    assert seen == [[False, True, True, False]]
    assert [x.hide_render for x in everything] == [False, False, True, False]

    def failing():
        raise RuntimeError("bake failed")

    with pytest.raises(RuntimeError):
        rig.bake_alone(everything, piece, failing)
    assert [x.hide_render for x in everything] == [False, False, True, False]


def test_a_box_holds_its_points_with_a_margin_and_a_point_outside_every_box_is_uncovered():
    pad = rig.box([(0.09, -0.30, 0.58), (0.19, -0.11, 0.77)])
    assert rig.inside_any((0.10, -0.20, 0.60), [pad])
    assert rig.inside_any((0.075, -0.20, 0.60), [pad]), "within the 1.5 cm margin"
    assert not rig.inside_any((-0.09, -0.20, 0.60), [pad]), "behind the pad"


def test_the_uncovered_share_is_what_lies_outside_every_box():
    # Chimera's right knee: the kit mesh wraps the joint (x -0.09..0.13), every knee pad is front-only (x 0.09..0.19)
    pads = [rig.box([(0.09, -0.30, 0.58), (0.19, -0.11, 0.77)])]
    kit = [(-0.09, -0.2, 0.6), (-0.05, -0.2, 0.7), (0.0, -0.2, 0.7), (0.12, -0.2, 0.7)]
    assert rig.uncovered_share(kit, pads) == pytest.approx(0.75)
    assert rig.uncovered_share([(0.12, -0.2, 0.7)], pads) == pytest.approx(0)
    assert rig.uncovered_share([], pads) == pytest.approx(0)



def test_a_kit_holding_body_no_piece_covers_is_kept_and_one_the_pieces_cover_is_not():
    # Chimera: the right knee kit wraps the joint, the left one is a front-only plate; both knee pads are front-only
    shape = {
        "pad": [(0.09, -0.30, 0.58), (0.19, -0.11, 0.77)],
        "right kit": [(-0.09, -0.30, 0.56), (0.13, -0.11, 0.78), (-0.05, -0.2, 0.7)],
        "left kit": [(0.10, -0.25, 0.60), (0.16, -0.15, 0.70)],
    }
    assert rig.kits_to_keep(["pad"], ["right kit", "left kit"], shape.get, shape.get) == ["right kit"]
    assert rig.kits_to_keep([], ["right kit"], shape.get, shape.get) == [], "no piece to compare with"


def _mesh(name, region, points, material=True):
    return SimpleNamespace(name=name, region=region, points=points, data=SimpleNamespace(vertices=points),
                           material_slots=[SimpleNamespace(material="m" if material else None)])


_HASHED = lambda n: n.count("_") == 2 and n.split("_")[0].lstrip("-").isdigit()
_PLACEHOLDER = lambda n: "fwl" in n
_WRAP = [(-0.09, -0.2, 0.6)] * 20 + [(0.12, -0.2, 0.7)] * 10
_PAD = [(0.09, -0.30, 0.58), (0.19, -0.11, 0.77)]


def _kits(objs):
    return rig.uncovered_kits(objs, _HASHED, _PLACEHOLDER, lambda x: x.region, lambda x: x.points, lambda x: x.points)


def test_a_regions_kits_are_its_hashed_meshes_not_its_named_pieces_nor_placeholder_boxes():
    pad = _mesh("-2012771059_Series 110.2", 1, _PAD)
    kit = _mesh("1035284876_1704860283_-2012771059", 1, _WRAP)
    box = _mesh("1035284876_1_-2012771059", 1, [(-0.09, -0.2, 0.6)] * 24, material=False)
    assert _kits([pad, kit, box]) == [kit]


def test_a_kit_is_judged_only_against_its_own_regions_pieces():
    # Another region in the same collection, with a piece around the joint, does not hide this region's uncovered kit
    pad = _mesh("1_Series 110.2", 1, _PAD)
    kit = _mesh("10_20_1", 1, _WRAP)
    elsewhere = _mesh("2_Wide", 2, [(-0.2, -0.4, 0.5), (0.2, 0.0, 0.8)])
    assert _kits([pad, kit, elsewhere]) == [kit]


def test_a_named_placeholder_covers_nothing_and_a_slot_without_material_makes_no_kit():
    pad = _mesh("1_Series 110.2", 1, _PAD)
    stand_in = _mesh("1_008-001-fwl-ae9a6cbf", 1, [(-0.2, -0.4, 0.5), (0.2, 0.0, 0.8)])
    kit = _mesh("10_20_1", 1, _WRAP)
    bare = _mesh("10_21_1", 1, _WRAP, material=False)
    assert _kits([pad, stand_in, kit, bare]) == [kit]


def test_a_region_without_a_kit_reads_no_points():
    def never(_):
        raise AssertionError("read")
    assert rig.uncovered_kits([_mesh("1_Series 110.2", 1, _PAD)], _HASHED, _PLACEHOLDER, lambda x: x.region, never, never) == []


@pytest.mark.parametrize(("cpu_max", "cpus"), [
    ("400000 100000\n", 4),
    ("800000 100000", 8),
    ("50000 100000", 1),
    ("150000 100000", 2),
    ("390000 100000", 4),
    ("max 100000", None),
    ("", None),
    (None, None),
    ("400000 0", None),
])
def test_the_cpus_a_container_may_use_come_from_its_cgroup_cpu_max(cpu_max, cpus):
    assert rig.cpu_limit(cpu_max) == cpus


def test_cycles_threads_are_fixed_to_the_cpus_and_left_automatic_without_a_limit():
    limited, unlimited = SimpleNamespace(threads_mode="AUTO", threads=16), SimpleNamespace(threads_mode="AUTO", threads=16)
    rig.limit_threads(limited, 4)
    rig.limit_threads(unlimited, None)
    assert (limited.threads_mode, limited.threads) == ("FIXED", 4)
    assert (unlimited.threads_mode, unlimited.threads) == ("AUTO", 16)


def test_an_unreadable_cpu_max_leaves_the_threads_automatic(tmp_path):
    assert rig.read_cpu_limit(tmp_path / "missing") is None
    assert rig.read_cpu_limit(tmp_path) is None, "a folder: reading it fails"
    limit = tmp_path / "cpu.max"
    limit.write_text("400000 100000\n")
    assert rig.read_cpu_limit(limit) == 4


def test_a_picture_drops_only_the_startup_camera_and_lamp():
    def thing(name, kind):
        return SimpleNamespace(name=name, type=kind)

    camera, lamp, piece = thing("Camera", "CAMERA"), thing("Light", "LIGHT"), thing("Light", "MESH")
    imported_lamp, imported_camera = thing("weapon glow", "LIGHT"), thing("Camera.001", "CAMERA")
    removed = []
    rig.remove_startup_camera_and_lights([camera, lamp, piece, imported_lamp, imported_camera], removed.extend)
    assert removed == [camera, lamp], "a light or camera an import brings stays"


def test_the_fill_lamp_is_blenders_startup_lamp_spelled_out():
    obj = SimpleNamespace(data=SimpleNamespace(cycles=SimpleNamespace()))
    rig.set_fill_lamp(obj)
    assert obj.location == rig.FILL_LAMP["location"]
    assert obj.visible_camera is False
    assert (obj.data.energy, obj.data.shadow_soft_size, obj.data.color) == (1000.0, rig.FILL_LAMP["radius"], (1.0, 1.0, 1.0))
    assert obj.data.use_shadow and obj.data.use_soft_falloff
    assert (obj.data.specular_factor, obj.data.diffuse_factor, obj.data.volume_factor) == (1.0, 1.0, 1.0)
    assert (obj.data.exposure, obj.data.use_temperature, obj.data.normalize) == (0.0, False, True)
    cycles = obj.data.cycles
    assert (cycles.max_bounces, cycles.use_multiple_importance_sampling, cycles.is_caustics_light) == (1024, True, False)
    assert (obj.visible_diffuse, obj.visible_glossy, obj.visible_shadow, obj.visible_transmission, obj.visible_volume_scatter) == (True,) * 5


def test_a_body_picture_also_draws_the_head_and_a_head_picture_the_body():
    assert rig.other_framing("body") == "head"
    assert rig.other_framing("head") == "body"


def test_more_pictures_come_as_name_equals_path_and_unknown_names_are_left_out():
    more = rig.parse_more_pictures(["head=/c/h.png", "neutral-body=/c/n=b.png", "neutral-head=", "glb=/c/m.glb", "loose"])
    assert more == {"head": "/c/h.png", "neutral-body": "/c/n=b.png"}


def test_an_armed_body_draws_its_head_then_the_neutral_body_and_head():
    more = {"neutral-head": "/nh", "head": "/h", "neutral-body": "/nb"}
    assert rig.more_pictures(more, "body", armed=True) == [("head", "/h", "same"), ("body", "/nb", "neutral"), ("head", "/nh", "neutral")]
    assert rig.more_pictures({"body": "/b"}, "head", armed=True) == [("body", "/b", "same")]


def test_an_unarmed_picture_draws_no_neutral_pose_its_own_is_neutral():
    assert rig.more_pictures({"head": "/h", "neutral-body": "/nb"}, "body", armed=False) == [("head", "/h", "same")]


def test_the_rest_pose_puts_every_bone_back():
    bone = SimpleNamespace(location=(1, 2, 3), rotation_quaternion=(0, 1, 0, 0), rotation_euler=(1, 0, 0), rotation_axis_angle=(1, 1, 0, 0), scale=(2, 2, 2))
    rig.rest_pose([bone])
    assert (bone.location, bone.rotation_quaternion, bone.rotation_euler, bone.rotation_axis_angle, bone.scale) == ((0, 0, 0), (1, 0, 0, 0), (0, 0, 0), (0, 0, 1, 0), (1, 1, 1))


def _bone(name, parent=None, local=((1, 0), (0, 1)), **flags):
    flags = {"use_inherit_rotation": True, "inherit_scale": "FULL", "use_local_location": True, "use_connect": False, **flags}
    return SimpleNamespace(name=name, parent=parent, matrix_local=[list(r) for r in local], **flags)


def test_an_own_clip_is_kept_by_its_name_the_skeleton_and_the_neutral_pose(tmp_path):
    script = tmp_path / "floss.py"
    script.write_text("v1")
    root = _bone("root")
    arm = _bone("arm", root, ((1, 0), (0.5, 1)))
    armature = SimpleNamespace(name="Armature", matrix_world=[[1, 0], [0, 1]], pose=SimpleNamespace(bones=[SimpleNamespace(name="arm", constraints=[])]))
    base = {"arm": [[0, 1], [1, 0]]}
    state = rig.skeleton_state(armature, [root, arm], base)
    assert state["armature"] == ["Armature", [[1.0, 0.0], [0.0, 1.0]]]
    assert state["bones"][1] == ["arm", "root", [[1.0, 0.0], [0.5, 1.0]], [True, "FULL", True, False], []]
    assert state["base"] == {"arm": [[0.0, 1.0], [1.0, 0.0]]}

    def key(st, name="Floss", version="blender 5.0.1"):
        return rig.own_clip_file(tmp_path, [script], name, st, version)

    path = key(state)
    assert path.parent == tmp_path / "clips" and path.suffix == ".blend"
    assert key(state) == path
    assert key(state, name="Dab") != path
    assert key(state, version="blender 5.1") != path, "a clip saved by another Blender is not loaded"
    assert key(rig.skeleton_state(armature, [root, _bone("arm", root, ((1, 0), (0.6, 1)))], base)) != path, "another skeleton keys its own"
    assert key(rig.skeleton_state(armature, [root, _bone("arm", root, ((1, 0), (0.5, 1)), inherit_scale="NONE")], base)) != path, "so does another bone flag"
    renamed = SimpleNamespace(name="Armature.001", matrix_world=armature.matrix_world, pose=armature.pose)
    assert key(rig.skeleton_state(renamed, [root, arm], base)) != path, "a clip's slot is named after the armature it keyed"
    constrained = SimpleNamespace(name="Armature", matrix_world=armature.matrix_world, pose=SimpleNamespace(bones=[SimpleNamespace(name="arm", constraints=[SimpleNamespace(type="COPY_ROTATION")])]))
    assert key(rig.skeleton_state(constrained, [root, arm], base)) != path, "so does a constraint"
    script.write_text("v2")
    assert key(state) != path, "a changed script keys it again"


def test_a_cached_own_clip_that_cannot_be_loaded_is_keyed_again(tmp_path):
    path = tmp_path / "clip.blend"
    path.write_bytes(b"not a blend")
    keyed, written = [], []

    def load(p):
        raise RuntimeError("cannot read")

    action = rig.cached_or_keyed(path, load, lambda: keyed.append(1) or "keyed", written.append)
    assert (action, keyed, written) == ("keyed", [1], ["keyed"])
    assert rig.cached_or_keyed(None, load, lambda: "keyed", written.append) == "keyed", "no cache: keyed, not written"
    assert written == ["keyed"]


def test_a_cached_own_clip_is_loaded_and_not_keyed(tmp_path):
    path = tmp_path / "clip.blend"
    path.write_bytes(b"blend")
    action = rig.cached_or_keyed(path, lambda p: "loaded", lambda: pytest.fail("keyed"), lambda a: pytest.fail("written"))
    assert action == "loaded"


def test_a_loaded_own_clip_leaves_the_rig_as_keying_does():
    bone = SimpleNamespace(rotation_mode="XYZ", matrix_basis="posed")
    rig.keyed_rig_state([bone], "identity")
    assert (bone.rotation_mode, bone.matrix_basis) == ("QUATERNION", "identity")


def test_a_weapons_node_is_found_by_its_extras_not_its_name_and_is_hidden():
    doc = {"asset": {"version": "2.0"}, "nodes": [{"name": "Spartan"}, {"name": "weapon:Gravity Hammer", "scale": [1, 1, 1]}, {"name": "weapon:Energy Sword"}, {"name": "weapon:Gravity Hammer.001"}]}

    out, _ = read_glb(rig.mark_weapons(glb(doc, b"geom"), ["Gravity Hammer", "Energy Sword", "Skewer"]))

    assert out["nodes"][1]["extras"] == {"weapon": "Gravity Hammer"} and out["nodes"][2]["extras"] == {"weapon": "Energy Sword"}
    assert "extras" not in out["nodes"][0] and "extras" not in out["nodes"][3], "only the node of that exact name"
    assert out["nodes"][1]["scale"] == out["nodes"][2]["scale"] == [0, 0, 0], "hidden"
    assert "scale" not in out["nodes"][0] and "scale" not in out["nodes"][3]
    assert read_glb(rig.mark_weapons(glb(doc, b"geom"), ["Gravity Hammer"]))[1] == b"geom"


def test_a_glb_without_weapons_is_unchanged_by_their_extras():
    data = glb({"asset": {"version": "2.0"}, "nodes": [{"name": "Spartan"}]})

    assert rig.mark_weapons(data, []) == data
    assert rig.mark_weapons(data, ["Skewer"]) == data


def test_each_weapon_is_placed_by_the_first_pose_that_holds_it_unless_one_already_does():
    poses = [("Captain's Pride", -1, "Energy Sword"), ("Wave", 2, None), ("Clean Cut", 3, "Energy Sword"), ("War Club", 4, "Gravity Hammer"), ("Rifle", 5, "VK78 Commando Rifle")]

    assert rig.placing_poses(poses, {"VK78 Commando Rifle"}) == [("Captain's Pride", -1, "Energy Sword"), ("War Club", 4, "Gravity Hammer")]
    assert rig.placing_poses(poses, set()) == [poses[0], poses[3], poses[4]]
    assert rig.placing_poses([], {"x"}) == []


def test_a_texture_read_through_a_named_uv_layer_is_fed_by_a_uv_map_node():
    made, links = [], []
    tree = SimpleNamespace(nodes=SimpleNamespace(new=lambda kind: made.append(SimpleNamespace(kind=kind, uv_map=None, outputs={"UV": "uv-out"})) or made[-1]),
                           links=SimpleNamespace(new=lambda a, b: links.append((a, b))))
    texture = SimpleNamespace(inputs={"Vector": "vector-in"})

    uv = rig.read_through(tree, texture, "bake")

    assert (uv.kind, uv.uv_map) == ("ShaderNodeUVMap", "bake")
    assert links == [("uv-out", "vector-in")]


class Output:
    def __init__(self, node, name):
        self.node, self.name, self.default_value = node, name, 0.0


class ShaderNodes(list):
    """Makes the nodes a material's switch is wired of."""
    KINDS = {"ShaderNodeValue": ([], ["Value"]), "ShaderNodeMath": (["A", "B", "C"], ["Value"]), "ShaderNodeVectorMath": (["A", "B", "C", "Scale"], ["Vector", "Value"]),
             "ShaderNodeCombineColor": (["Red", "Green", "Blue"], ["Color"]), "ShaderNodeSeparateColor": (["Color"], ["Red", "Green", "Blue"])}

    def new(self, kind):
        inputs, outputs = self.KINDS[kind]
        made = SimpleNamespace(type=kind, operation=None)
        vector = kind == "ShaderNodeVectorMath"
        made.inputs = Inputs((n, Sock((0.0, 0.0, 0.0) if vector and n != "Scale" else 0.0)) for n in inputs)
        made.outputs = [Output(made, n) for n in outputs]
        self.append(made)
        return made

    def remove(self, node):
        # Blender drops a removed node's links with it
        super().remove(node)
        ends = [*node.inputs, *node.outputs]
        self.links[:] = [link for link in self.links if not any(link.from_socket is x or link.to_socket is x for x in ends)]


class Inputs(dict):
    """Sockets by name or by place, as Blender's are."""

    def __getitem__(self, key):
        return list(self.values())[key] if isinstance(key, int) else super().__getitem__(key)

    def __iter__(self):
        return iter(self.values())


class ShaderTree:
    def __init__(self, *nodes):
        self.nodes, self.links = ShaderNodes(nodes), FakeLinks()
        self.nodes.links = self.links

    def value(self, socket):
        source = next((link.from_socket for link in self.links if link.to_socket is socket), None)
        return socket.default_value if source is None else self.given(source)

    def given(self, out):
        if not isinstance(out, Output) or out.node.type == "ShaderNodeValue":
            return out.default_value
        node, terms = out.node, [self.value(s) for s in out.node.inputs]
        if node.type == "ShaderNodeSeparateColor":
            return terms[0][["Red", "Green", "Blue"].index(out.name)]
        if node.type == "ShaderNodeCombineColor":
            return tuple(terms)
        if node.operation == "SCALE":
            return tuple(x * terms[3] for x in terms[0][:3])
        if node.operation == "ADD":
            return tuple(a + b for a, b in zip(terms[0], terms[1]))
        return terms[0] * terms[1] + (terms[2] if node.operation == "MULTIPLY_ADD" else 0)


def shader(alpha=0.5, wear=None):
    values = {"Base Color": (0.8, 0.4, 0.2, 1.0), "Metallic": 0.25, "Roughness": 0.5, "Emission Color": (0.1, 0.2, 0.3, 1.0), "Emission Strength": 2.0, "Alpha": alpha,
              "Specular IOR Level": 0.5}
    bsdf = SimpleNamespace(type="BSDF_PRINCIPLED", inputs=Inputs((name, Sock(value)) for name, value in values.items()))
    tree = ShaderTree(bsdf)
    for name in ("Base Color", "Emission Strength", "Alpha"):
        tree.links.new(Sock(values[name]), bsdf.inputs[name])
        bsdf.inputs[name].default_value = 0.0
    if wear:
        out = Sock(wear)
        out.name = "ASG Texture"
        tree.nodes.append(SimpleNamespace(type="GROUP_INPUT", outputs=[out]))
    return tree, bsdf


PASSES_SHOWN = {
    "colour": tuple(x * 0.5 * (1 - rig.MIRROR_TAKES * 0.5) for x in (0.8, 0.4, 0.2)),
    "rough": (0.5, 0.5, 0.5),
    "metal": (0.125, 0.125, 0.125),
    "surface": (0.45, 0.25, 0.125),
    "glow": (0.1, 0.2, 0.3),
}


def test_a_material_wired_once_shows_each_of_its_passes_by_numbers_and_is_put_back():
    tree, bsdf = shader(wear=(0.9, 0.0, 0.0))
    before, links = list(tree.nodes), [(l.from_socket, l.to_socket) for l in tree.links]

    shown = rig.Shown([tree], list(PASSES_SHOWN))
    wired = len(tree.nodes), len(tree.links)
    for name, colour in PASSES_SHOWN.items():
        shown.show(name)
        assert tree.value(bsdf.inputs["Emission Color"]) == pytest.approx(colour), name
        assert (tree.value(bsdf.inputs["Emission Strength"]), tree.value(bsdf.inputs["Alpha"])) == (1.0, 1.0), "drawn whole: one sample of what shows through is noise"
    assert (len(tree.nodes), len(tree.links)) == wired, "another pass is no other shader"

    shown.back()
    assert list(tree.nodes) == before
    assert sorted(map(id, sum(((l.from_socket, l.to_socket) for l in tree.links), ()))) == sorted(map(id, sum(links, ())))
    assert tree.value(bsdf.inputs["Alpha"]) == pytest.approx(0.5)


def test_a_material_without_a_wear_picture_is_darkened_nowhere():
    tree, bsdf = shader(alpha=1.0)
    shown = rig.Shown([tree], ["surface"])
    shown.show("surface")
    assert tree.value(bsdf.inputs["Emission Color"]) == pytest.approx((1.0, 0.5, 0.25))


@pytest.mark.parametrize(("kind", "alpha", "through"), [(None, 1.0, False), (None, 0.4, True), ("GROUP_INPUT", 1.0, True), ("TEX_IMAGE", 1.0, True), ("MATH", 1.0, False)])
def test_a_decal_is_told_from_armour_that_works_its_own_alpha_out(kind, alpha, through):
    bsdf = SimpleNamespace(type="BSDF_PRINCIPLED", inputs={"Alpha": Sock(alpha)})
    tree = SimpleNamespace(nodes=[bsdf], links=FakeLinks())
    if kind:
        tree.links.append(SimpleNamespace(from_node=SimpleNamespace(type=kind), from_socket=Sock(1.0), to_socket=bsdf.inputs["Alpha"]))
    assert rig.see_through(tree) is through


class Picture:
    def __init__(self, side, source="FILE", has_data=True, is_dirty=False, packed_file=None, is_float=False):
        self.source, self.has_data, self.is_dirty, self.packed_file, self.is_float = source, has_data, is_dirty, packed_file, is_float
        self.side, self.freed = side, []

    @property
    def size(self):
        assert self.has_data, "asking for the size would read it again"
        return self.side, self.side

    def gl_free(self):
        self.freed.append("card")

    def buffers_free(self):
        self.freed.append("memory")


def test_the_game_s_pictures_are_let_go_of_once_they_take_too_much():
    read, deep = Picture(1024), Picture(1024, is_float=True)
    ours = [Picture(1024, source="GENERATED"), Picture(1024, is_dirty=True), Picture(1024, packed_file="png")]
    unread = Picture(1024, has_data=False)
    pictures = [read, deep, *ours, unread]
    held = 1024 * 1024 * (4 + 16)

    assert rig.release_pictures(pictures, keep=held) == 0
    assert not read.freed

    assert rig.release_pictures(pictures, keep=held - 1) == held
    assert read.freed == deep.freed == ["card", "memory"]
    assert not any(x.freed for x in [*ours, unread]), "what was made here has no file to be read from again"


@pytest.mark.parametrize(("cpus", "threads"), [(8, "8"), (64, "16")])
def test_pictures_are_encoded_on_the_container_s_cpus(cpus, threads):
    given = {"HOME": "/work"}
    assert rig.with_threads(given, cpus) == {"HOME": "/work", "UV_THREADPOOL_SIZE": threads}
    assert given == {"HOME": "/work"}


def test_without_a_limit_the_machine_s_cpus_are_taken(monkeypatch):
    monkeypatch.setattr(rig.os, "cpu_count", lambda: None)
    assert rig.with_threads({}, None) == {"UV_THREADPOOL_SIZE": "4"}
