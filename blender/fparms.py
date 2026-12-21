# The first-person arms (a set's fp-arms item, a model of size fp; blender/spartan.py): the game's first-person model
# (spartan_fp) cut down to the player's own arm pieces, in their coating, on the rig the first-person clips
# (blender/firstperson.py) animate, holding their Gravity Hammer and Energy Sword (hidden) on the weapon's root. Blender
# (bpy, bmesh) and numpy are handed in, so the decisions here test without them.

import firstperson
import lite
import rig

# A model of this size is the first-person arms (the service's Loadout.FirstPerson)
SIZE = "fp"
# The first-person model in the data folder's models/
MODEL = "spartan_fp"
# The bone the weapon's root hangs from, and the root itself (firstperson.WEAPON_ROOT: the clips move it)
HAND = "b_r_hand"
WEAPON_ROOT = firstperson.WEAPON_ROOT
# Grifball's weapons, which the arms carry (the service's Loadout.FirstPersonWeapons)
WEAPONS = ("Gravity Hammer", "Energy Sword")
# The shoulder pads' regions (by the game's region id) and their armor keys: a third-person pad is an attachment named
# after its piece ("l_shoulder_pad_<name>", placeholder ids), a first-person one has the permutation ids the game's
# customization names (regions_and_permutations.json)
PADS = {7291560: "l_shoulder_pad", -1236654186: "r_shoulder_pad"}
# The ids Ekur gives a piece the data names no permutation for
PLACEHOLDER = 1120495519
# Close to the camera, the arms keep every triangle up to this many, and each weapon this many: a hammer's head fills
# half the view, and at 12,000 its facets showed (the light model's 3,000 would show them a hand's length from the eye)
ARMS_TRIANGLES = 60000
WEAPON_TRIANGLES = 40000
WEAPON_PART_FLOOR = 200
# The textures, the largest square a part gets: a weapon's part 1024 (it is nearest the eye and fills half the view),
# an arm piece 512 (at the light model's 256 both were a blur on a desktop), in the atlas the arms had (2048 a side:
# a 4096 one was ~340 MB of a viewer's graphics memory a player, and three times the file). When the squares overflow
# it, the arm pieces give way first: a weapon's part halves only once every arm piece is at the smallest.
WEAPON_TILE = 1024
ARMS_TILE = 512
ATLAS = 2048


def bake_size(weapon):
    """The side a first-person part is baked at: the largest tile it keeps in the atlas (baked smaller, its tile is only
    enlarged)."""
    return WEAPON_TILE if weapon else ARMS_TILE


def tile_rule(weapon):
    """A part's (largest square, kept first) in the arms' atlas (lite.tile_sizes): a weapon's part or an arm piece."""
    return (WEAPON_TILE, True) if weapon else (ARMS_TILE, False)
# The joined arms' mesh
ARMS = "Arms"


def wanted_pieces(pieces, pads, names):
    """What the first-person model should show, {region id: {permutation ids}}: every (region, permutation) the
    third-person loadout wears (pieces, placeholders left out: a core's own pads have ids, as a Mark V [B]'s), and each
    shoulder pad that is an attachment (placeholder ids; pads: {region id: the pad's name or None}) as the first-person
    region's permutation of that name (names: {(region, permutation): name}, the game's customization names)."""
    wanted = {}
    for region, permutation in pieces:
        if PLACEHOLDER not in (region, permutation):
            wanted.setdefault(region, set()).add(permutation)
    for region, name in pads.items():
        permutation = pad_permutation(region, name, names)
        if permutation is not None:
            wanted.setdefault(region, set()).add(permutation)
    return wanted


def pad_permutation(region, name, names):
    """The permutation of a pad region that has this name (the lowest id when several do), or None."""
    found = sorted(p for (r, p), title in names.items() if r == region and name and title == name)
    return found[0] if found else None


def pad_name(object_name, region):
    """The pad's name in a third-person pad object's name ("l_shoulder_pad_Alpha Augmentor"), or None."""
    return rig.named_after_region(object_name, PADS[region])


def choose(available, wanted, fallbacks):
    """The first-person pieces to keep, {(region, permutation)}, and what could not be kept as asked: [(region, the
    permutations asked for, what took their place or None)]. A region shows the permutations asked for that the
    first-person model has; when it has none of them, the core's default for the region (fallbacks: {region:
    permutation}, the piece a loadout that names none gets); when it lacks that too, nothing. A region of the
    first-person model the loadout does not wear (a prosthetic's joint on a whole arm) shows nothing."""
    regions = {region for region, _ in available}
    kept, notes = set(), []
    for region in sorted(regions & set(wanted)):
        found = {(region, p) for p in wanted[region] if (region, p) in available}
        if not found:
            standby = fallbacks.get(region)
            found = {(region, standby)} if (region, standby) in available else set()
            notes.append((region, sorted(wanted[region]), standby if found else None))
        kept |= found
    return kept, notes


def weapon_node(name):
    """The node a weapon hangs in, under the weapon's root (rig.WEAPON_NODE + its name, as in the light model)."""
    return rig.WEAPON_NODE + name


def coatings(weapon_coatings):
    """Each weapon the arms carry, with the coating the loadout names for it ("" for its default)."""
    return [(name, (weapon_coatings or {}).get(name) or "") for name in WEAPONS]


def add_weapon_root(bpy, armature):
    """The weapon's root as a bone of the arms: under the right hand, where the hand is (its rest pose in the clips)."""
    bpy.context.view_layer.objects.active = armature
    bpy.ops.object.mode_set(mode="EDIT")
    try:
        bones = armature.data.edit_bones
        hand = bones[HAND]
        root = bones.new(WEAPON_ROOT)
        # The hand's own head, tail and roll: its frame exactly (a new bone has no length, and setting the matrix of
        # one loses the frame)
        root.head, root.tail, root.roll = hand.head.copy(), hand.tail.copy(), hand.roll
        root.parent = hand
        root.use_deform = False
    finally:
        bpy.ops.object.mode_set(mode="OBJECT")


def hang_weapon(bpy, armature, name, parts, rests, rigid):
    """A weapon's node on the weapon's root bone, at the root and at the armature's scale (so in the file its own scale
    is 1, what a viewer sets to show it; the exporter works its parts' transforms out from it, which it cannot at scale
    0), holding the weapon's parts where the weapon model has them about its origin, in metres (rests: each part's
    transform as imported, rig.weapon_rests). `rigid(matrix)` is the matrix without its scale."""
    frame = armature.matrix_world @ armature.data.bones[WEAPON_ROOT].matrix_local
    group = bpy.data.objects.new(weapon_node(name), None)
    bpy.context.scene.collection.objects.link(group)
    group.parent = armature
    group.parent_type = "BONE"
    group.parent_bone = WEAPON_ROOT
    bpy.context.view_layer.update()
    group.matrix_world = frame
    for part in parts:
        part.parent = group
        part.parent_type = "OBJECT"
        bpy.context.view_layer.update()
        part.matrix_world = rigid(frame) @ rests[part]
    bpy.context.view_layer.update()
    return group


def make(bpy, bmesh, np, arms, weapons, extent_of):
    """The baked arms and weapons as the file carries them: the arms one skinned mesh (ARMS), each weapon's parts one
    mesh in its node (an energy sword's blade a mesh of its own), all wearing one atlas. weapons: {name: (node, parts)}.
    Returns the objects to export with the armature."""
    images = {x: lite.baked_images(x.material_slots[0].material if x.material_slots else None) for x in [*arms, *(p for _, parts in weapons.values() for p in parts)]}
    body = [x for x in arms if images[x] is not None]
    groups = [(body, ARMS_TRIANGLES, lite.PART_FLOOR)]
    groups += [([x for x in parts if images[x] is not None], WEAPON_TRIANGLES, WEAPON_PART_FLOOR) for _, parts in weapons.values()]
    for group, total, floor in groups:
        for obj, ratio in zip(group, lite.keep_ratios([lite.triangles(x.data.polygons) for x in group], total, floor)):
            lite.simplify(bpy, bmesh, obj, ratio)
    plain = {name: [x for x in parts if images[x] is None] for name, (_, parts) in weapons.items()}
    for obj in (x for alone in plain.values() for x in alone):
        lite.simplify(bpy, bmesh, obj, lite.BLADE_RATIO)
    parts = [x for group, _, _ in groups for x in group]
    layer = parts[0].data.uv_layers.active.name
    weapon_parts = {x for group, _, _ in groups[1:] for x in group}
    atlases = lite.build_atlas(bpy, np, parts, images, lambda x: extent_of([x]), extent_of(body), atlas=ATLAS,
                               rule_of=lambda x: tile_rule(x in weapon_parts))
    material = lite.atlas_material(bpy, atlases, layer)
    made = [lite.join(bpy, body, ARMS, material)]
    for (name, (node, _)), (baked, _, _) in zip(weapons.items(), groups[1:]):
        members = ([lite.join(bpy, baked, name, material)] if baked else []) + plain[name]
        made += [node, *members]
    return made
