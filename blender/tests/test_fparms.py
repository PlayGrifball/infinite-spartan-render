import fparms
import rig

L_HAND, R_HAND, L_LOWER, L_SHOULDER = 1644532521, 2088789481, 1066512234, -1547743034
L_PAD, R_PAD = 7291560, -1236654186
L_ELBOW_JOINT = -1423584766
NAMES = {(L_PAD, 773285827): "Alpha Augmentor", (L_PAD, 1433986145): "BRACEPAD", (R_PAD, 55): "BRACEPAD", (L_HAND, 332549919): "Capaxx"}


def test_the_pieces_worn_are_wanted_by_their_ids_and_placeholders_are_not():
    pieces = [(L_HAND, 332549919), (L_LOWER, 1704860283), (L_LOWER, 9), (1120495519, 1120495519), (-592012529, 1120495519)]

    wanted = fparms.wanted_pieces(pieces, {}, NAMES)

    assert wanted == {L_HAND: {332549919}, L_LOWER: {1704860283, 9}}


def test_a_shoulder_pad_is_wanted_by_its_name():
    wanted = fparms.wanted_pieces([], {L_PAD: "BRACEPAD", R_PAD: "BRACEPAD"}, NAMES)

    assert wanted == {L_PAD: {1433986145}, R_PAD: {55}}


def test_a_pad_the_first_person_names_do_not_have_or_none_is_not_wanted():
    assert fparms.wanted_pieces([], {L_PAD: "Not A Pad", R_PAD: None}, NAMES) == {}


def test_a_cores_own_pad_is_wanted_by_its_ids():
    # A pad that is a piece of the core (Mark V [B]'s) has its ids; an attachment pad has placeholders and its name
    assert fparms.wanted_pieces([(L_PAD, -1659471237)], {}, NAMES) == {L_PAD: {-1659471237}}


def test_a_pads_name_is_the_tail_of_its_objects_name():
    assert fparms.pad_name("l_shoulder_pad_Alpha Augmentor", L_PAD) == "Alpha Augmentor"
    assert fparms.pad_name("r_shoulder_pad_UA/Agathius.001", R_PAD) == "UA/Agathius"
    assert fparms.pad_name("1035284876_1_7291560", L_PAD) is None


def test_each_region_keeps_the_permutation_asked_for():
    available = {(L_HAND, 1), (L_HAND, 2), (L_LOWER, 5), (L_SHOULDER, 7)}

    kept, notes = fparms.choose(available, {L_HAND: {2}, L_LOWER: {5}, L_SHOULDER: {7}}, {})

    assert kept == {(L_HAND, 2), (L_LOWER, 5), (L_SHOULDER, 7)}
    assert notes == []


def test_a_region_the_first_person_model_lacks_the_piece_of_takes_the_cores_default():
    available = {(L_PAD, 1), (L_PAD, 2)}

    kept, notes = fparms.choose(available, {L_PAD: {99}}, {L_PAD: 2})

    assert kept == {(L_PAD, 2)}
    assert notes == [(L_PAD, [99], 2)]


def test_without_the_default_either_the_region_shows_nothing():
    kept, notes = fparms.choose({(L_PAD, 1)}, {L_PAD: {99}}, {L_PAD: 98})

    assert kept == set()
    assert notes == [(L_PAD, [99], None)]


def test_regions_the_loadout_does_not_wear_show_nothing_and_others_are_ignored():
    # A prosthetic's elbow joint is in the first-person model; a helmet is not
    available = {(L_HAND, 1), (L_ELBOW_JOINT, 4)}

    kept, notes = fparms.choose(available, {L_HAND: {1}, -592012529: {3}, 12345: {6}}, {})

    assert kept == {(L_HAND, 1)}
    assert notes == []


def test_two_pieces_worn_in_one_region_are_both_kept():
    # A kit's body under the piece shown (rig.uncovered_kits)
    kept, _ = fparms.choose({(L_HAND, 1), (L_HAND, 2)}, {L_HAND: {1, 2}}, {})

    assert kept == {(L_HAND, 1), (L_HAND, 2)}


def test_the_weapons_are_the_hammer_and_the_sword_in_the_loadouts_coatings():
    assert fparms.coatings({"Energy Sword": "9", "VK78 Commando Rifle": "5"}) == [("Gravity Hammer", ""), ("Energy Sword", "9")]
    assert fparms.coatings(None) == [("Gravity Hammer", ""), ("Energy Sword", "")]


def test_a_weapons_node_is_named_as_in_the_light_model():
    assert fparms.weapon_node("Gravity Hammer") == "weapon:Gravity Hammer"
    assert fparms.weapon_node("Energy Sword").startswith(rig.WEAPON_NODE)


def test_the_weapon_root_is_the_clips():
    assert fparms.WEAPON_ROOT == "b_c_root"
    assert fparms.HAND == "b_r_hand"


def test_the_arms_atlas_keeps_a_weapons_parts_largest_and_its_arm_pieces_give_way_first():
    import lite

    assert fparms.ATLAS == 2048, "the atlas the arms had: the same graphics memory and file size"
    weapon, arm = fparms.tile_rule(True), fparms.tile_rule(False)
    assert weapon == (fparms.WEAPON_TILE, True) and arm == (fparms.ARMS_TILE, False)
    # A hammer of three parts and eight arm pieces: the hammer keeps 1024 a part, the arms make the room
    rules = [weapon] * 3 + [arm] * 8
    sizes = lite.tile_sizes([0.2] * 3 + [0.1] * 8, [2048] * 11, atlas=fparms.ATLAS, largest=[r[0] for r in rules], kept_first=[r[1] for r in rules])

    assert sizes[:3] == [1024] * 3 and any(s < fparms.ARMS_TILE for s in sizes[3:])
    assert sum(s * s for s in sizes) <= fparms.ATLAS * fparms.ATLAS


def test_the_arms_bake_sizes_are_their_largest_tiles():
    import rig

    # Baked at 512, a weapon's 1024 px tile in the arms' atlas was 512 px enlarged: a part is baked at its tile's size
    assert fparms.bake_size(weapon=True) == fparms.WEAPON_TILE
    assert fparms.bake_size(weapon=False) == fparms.ARMS_TILE
