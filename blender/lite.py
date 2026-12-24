# The light model (blender/spartan.py): the same Spartan for a viewer that shows several at once. Its parts are welded
# and decimated, joined into one skinned mesh whose textures are one atlas a map, and it carries the neutral pose only
# and Grifball's weapons (the hammer and the sword): the game's Grifball clips move a theater's Spartan.
# Blender (bpy, bmesh) and numpy are handed in, so the decisions here test without them.

import coating
import rig

# About how many triangles the Spartan keeps, and the weapon it holds: a rifle has more triangles than a suit of armor
# and is a tenth of its size, so each has its own budget. At 19,000 and 3,000 the armor was jagged and crumpled seen
# close up on a desktop; a phone draws the same model (owner: one better model for everyone)
TRIANGLES = 50000
WEAPON_TRIANGLES = 8000
# A part keeps at least this many (or all it has): below it a glove or a buckle falls apart
PART_FLOOR = 150
WEAPON_PART_FLOOR = 60
# An energy sword's blade is outside that budget: it is two thin sheets a viewer's shader draws, which lose their shape
# sooner than armor does. The share of its triangles it keeps.
BLADE_RATIO = 0.5
# The atlas a map's side, and the largest and smallest square a part's texture gets in it: 512 a piece (the size the
# model's parts are baked at) where 256 was blotchy close up; a phone shrinks the atlas at load
ATLAS = 2048
TILE = 512
SMALLEST_TILE = 32
# The one clip the light model carries: the neutral pose. A theater shows it only until the game's own Grifball clips
# move the Spartan (the film says what is in their hands), so not the player's stance, nor the weapon it holds
CLIP = "neutral"
# What its export adds to the model's (rig.export_glb): every second frame of the clip is keyed, 15 a second, which a
# viewer blends between. The pose is slow, and its keys are a third of the file otherwise.
EXPORT = {"export_frame_step": 2}
# Vertices of a part closer than this (in its own units) are one: the game's meshes are split nearly face by face,
# and a split mesh cannot be decimated
WELD = 1e-5
# The vertex group of a part's vertices inside its UV islands while it is decimated, and how far over its budget the
# part may stay before its islands' borders are decimated too
INSIDE = "lite inside"
SLACK = 1.1
MAPS = ("color", "orm", "normal", "emit")
# What an atlas shows where no part's texture is: black, a flat normal
EMPTY = {"color": (0.0, 0.0, 0.0, 1.0), "orm": (1.0, 1.0, 0.0, 1.0), "normal": (0.5, 0.5, 1.0, 1.0), "emit": (0.0, 0.0, 0.0, 1.0)}


def keep_ratios(counts, total=TRIANGLES, floor=PART_FLOOR):
    """The share of its triangles each part keeps so that together they keep about `total`: the same share for every
    part, except that none goes below `floor` triangles (or what it has). All of them when the model is light already."""
    if sum(counts) <= total:
        return [1.0] * len(counts)

    def kept(share):
        return [min(count, max(count * share, floor)) for count in counts]

    low, high = 0.0, 1.0
    for _ in range(40):
        middle = (low + high) / 2
        if sum(kept(middle)) > total:
            high = middle
        else:
            low = middle
    return [keep / count if count else 1.0 for keep, count in zip(kept(low), counts)]


def tile_sizes(extents, limits, atlas=ATLAS, largest=TILE, smallest=SMALLEST_TILE, kept_first=None):
    """The side of each part's square in the atlas (powers of two): `largest` (one for all, or a list, one a part), or
    the part's own texture size (limits) when that is smaller; then, while they do not fit the atlas, the part whose
    texture is the finest for its size (extents) gets half, never below `smallest`. Parts `kept_first` (a list, one a
    part) halve only once every other part is at the smallest."""
    largests = largest if isinstance(largest, list) else [largest] * len(limits)
    first = kept_first if kept_first is not None else [False] * len(limits)
    if len(largests) != len(limits) or len(first) != len(limits):
        raise ValueError(f"{len(limits)} parts, but {len(largests)} largest squares and {len(first)} kept_first")
    sizes = [min(most, limit) for most, limit in zip(largests, limits)]
    while sum(size * size for size in sizes) > atlas * atlas:
        shrinkable = [i for i, size in enumerate(sizes) if size > smallest]
        if not shrinkable:
            break
        shrinkable = [i for i in shrinkable if not first[i]] or shrinkable
        finest = max(shrinkable, key=lambda i: (sizes[i] / max(extents[i], 1e-9), -i))
        sizes[finest] //= 2
    return sizes


def _z_point(index):
    # The index-th cell of a Z curve (Morton order): its bits alternate between x and y
    x = y = bit = 0
    while index >> (2 * bit):
        x |= (index >> (2 * bit) & 1) << bit
        y |= (index >> (2 * bit + 1) & 1) << bit
        bit += 1
    return x, y


def pack_tiles(sizes):
    """Where each square goes in a square atlas, as (the atlas side, [(x, y)] in pixels from the lower left): the
    largest first along a Z curve, which packs squares whose sides are powers of two without a gap. The atlas is the
    smallest power of two that holds them."""
    area = sum(size * size for size in sizes)
    side = max(sizes, default=1)
    while side * side < area:
        side *= 2
    places, used = [None] * len(sizes), 0
    for i in sorted(range(len(sizes)), key=lambda i: (-sizes[i], i)):
        x, y = _z_point(used // (sizes[i] * sizes[i]))
        places[i] = (x * sizes[i], y * sizes[i])
        used += sizes[i] * sizes[i]
    return side, places


def tile_uvs(uvs, place, size, side):
    """A part's UVs (flat u, v, u, v ..., over its own texture) moved into its square of the atlas."""
    return [(place[i % 2] + c * size) / side for i, c in enumerate(uvs)]


def shrink(np, image, tile):
    """A square texture (side x side x 4) as a tile x tile x 4 array: each pixel the mean of the block it stands for.
    A texture no larger than the tile is returned whole."""
    block = image.shape[0] // tile
    if block <= 1:
        return image
    return image[:tile * block, :tile * block].reshape(tile, block, tile, block, 4).mean(axis=(1, 3))


def fill_empty(np, image, filled):
    """A square texture (its side a power of two) with every pixel that is not `filled` (side x side booleans) given
    the mean of the filled pixels nearest it: the 2x2 block it is in that has any, else the 4x4 one, and so on. A
    bake leaves black between a part's UV islands, and a decimated face reaches a little past its island's border."""
    side = image.shape[0]
    if image.shape[1] != side or side & (side - 1) or not filled.any():
        return image
    weight = filled.astype(np.float32)
    levels = [(image * weight[..., None], weight)]
    while levels[-1][1].shape[0] > 1:
        colour, weight = levels[-1]
        half = weight.shape[0] // 2
        levels.append((colour.reshape(half, 2, half, 2, 4).sum(axis=(1, 3)), weight.reshape(half, 2, half, 2).sum(axis=(1, 3))))
    colour, weight = levels.pop()
    result = colour / weight[..., None]
    for colour, weight in reversed(levels):
        spread = result.repeat(2, axis=0).repeat(2, axis=1)
        result = np.where(weight[..., None] > 0, colour / np.maximum(weight, 1e-9)[..., None], spread)
    return result


def orm(np, rough, metal):
    """glTF's one texture for both: roughness in green (the baked roughness map's green), metal in blue (the baked
    metal map's red), no occlusion (red 1)."""
    packed = np.ones_like(rough)
    packed[..., 1] = rough[..., 1]
    packed[..., 2] = metal[..., 0]
    return packed


def paste(atlas, tile, place):
    """A tile into the atlas (rows from the bottom, as Blender stores pixels) at its place."""
    x, y = place
    atlas[y:y + tile.shape[0], x:x + tile.shape[1]] = tile


def triangles(polygons):
    return sum(len(polygon.vertices) - 2 for polygon in polygons)


def only_clip(objects, name=CLIP):
    """Drops every clip but `name` (each object's NLA tracks): the light model carries one."""
    for obj in objects:
        animation = obj.animation_data
        for track in [t for t in animation.nla_tracks if t.name != name] if animation else ():
            animation.nla_tracks.remove(track)


def _image_behind(socket):
    # The image texture a shader input reads, through the Separate Color or Normal Map node between them
    node = socket.links[0].from_node if socket.links else None
    while node is not None and node.bl_idname != "ShaderNodeTexImage":
        linked = [i for i in node.inputs if i.links]
        node = linked[0].links[0].from_node if linked else None
    return node.image if node is not None else None


def baked_images(material):
    """The textures a baked part's plain material reads (spartan.py bake_to_plain_materials): {color, rough, metal,
    normal, emit}, emit only when it glows; None for a material that was not baked (an energy sword's blade)."""
    shader = next((n for n in material.node_tree.nodes if n.bl_idname == "ShaderNodeBsdfPrincipled"), None) if material and material.node_tree else None
    if shader is None:
        return None
    inputs = {"color": "Base Color", "rough": "Roughness", "metal": "Metallic", "normal": "Normal", "emit": "Emission Color"}
    images = {key: _image_behind(shader.inputs[name]) for key, name in inputs.items()}
    if any(images[key] is None for key in ("color", "rough", "metal", "normal")):
        return None
    return {key: image for key, image in images.items() if image is not None}


def border_vertices(corner_vertices, uvs, digits=5):
    """The vertices on a border between UV islands: those whose face corners (the vertex of each corner; u, v, u, v ...
    by corner) do not all have the same UV."""
    seen, border = {}, set()
    for corner, vertex in enumerate(corner_vertices):
        uv = (round(uvs[2 * corner], digits), round(uvs[2 * corner + 1], digits))
        if seen.setdefault(vertex, uv) != uv:
            border.add(vertex)
    return border


def second_ratio(wanted, left):
    """What a part decimated inside its islands to `left` triangles still has to keep to come down to the `wanted`
    ones: all of it (1) when it is there or within SLACK of it."""
    return 1.0 if left <= wanted * SLACK else wanted / left


def weld(bmesh, mesh):
    """A part's split vertices as one where they meet: the game's meshes are split nearly face by face, and a split mesh
    cannot be decimated."""
    welded = bmesh.new()
    welded.from_mesh(mesh)
    bmesh.ops.remove_doubles(welded, verts=welded.verts, dist=WELD)
    welded.to_mesh(mesh)
    welded.free()
    mesh.update()


def collapse(bpy, obj, ratio, group=None):
    """Collapses the edges of a part's mesh until `ratio` of its faces is left (Blender's Decimate, taken into the mesh;
    the skin weights and UVs are carried over, the Armature modifier stays). With a vertex group only edges with a vertex
    in it are collapsed, so fewer faces may go."""
    mesh = obj.data
    decimate = obj.modifiers.new("lite", "DECIMATE")
    decimate.decimate_type = "COLLAPSE"
    decimate.ratio = ratio
    decimate.use_collapse_triangulate = True
    if group:
        decimate.vertex_group = group
    take_into_mesh(bpy, obj, decimate)


def take_into_mesh(bpy, obj, modifier):
    """Takes one modifier into a part's mesh and removes it. Only it: the others (the Armature) stay, and keep deforming
    the mesh in the model."""
    mesh = obj.data
    others = [(m, m.show_viewport) for m in obj.modifiers if m.name != modifier.name]
    for other, _ in others:
        other.show_viewport = False
    try:
        obj.update_tag()
        depsgraph = bpy.context.evaluated_depsgraph_get()
        obj.data = bpy.data.meshes.new_from_object(obj.evaluated_get(depsgraph), preserve_all_data_layers=True, depsgraph=depsgraph)
    finally:
        for other, shown in others:
            other.show_viewport = shown
        obj.modifiers.remove(modifier)
    bpy.data.meshes.remove(mesh)


def simplify(bpy, bmesh, obj, ratio):
    """For a ratio under 1, welds a part and decimates it to that share of its triangles: first without touching the
    borders of its UV islands (a face collapsed across a border shows the texture of neither island), then, when that
    leaves too many triangles, anywhere; then gives it back the normals it had (keep_normals). A part that keeps all its
    triangles is left as it is: welding joins the vertices the game splits along its hard edges, and one normal for both
    faces of an edge rounds it (a hammer's head looked like modelling clay)."""
    if ratio >= 1:
        return
    original = obj.data.copy()
    try:
        _decimate(bpy, bmesh, obj, ratio)
        keep_normals(bpy, obj, original)
    finally:
        bpy.data.meshes.remove(original)


def _decimate(bpy, bmesh, obj, ratio):
    """Welds a part and decimates it to `ratio` of its triangles (simplify)."""
    weld(bmesh, obj.data)
    wanted = triangles(obj.data.polygons) * ratio
    layer = obj.data.uv_layers.active
    if layer is not None:
        corners, uvs = [0] * len(obj.data.loops), [0.0] * (len(obj.data.loops) * 2)
        obj.data.loops.foreach_get("vertex_index", corners)
        layer.data.foreach_get("uv", uvs)
        border = border_vertices(corners, uvs)
        inside = obj.vertex_groups.new(name=INSIDE)
        inside.add([v for v in range(len(obj.data.vertices)) if v not in border], 1.0, "REPLACE")
        try:
            collapse(bpy, obj, ratio, INSIDE)
        finally:
            obj.vertex_groups.remove(obj.vertex_groups[INSIDE])
    ratio = second_ratio(wanted, triangles(obj.data.polygons))
    if ratio < 1:
        collapse(bpy, obj, ratio)


def keep_normals(bpy, obj, original):
    """Gives a welded, decimated part the normals of the part as it was (`original`, its mesh before): each corner takes
    the nearest corner's of the original face that faces the same way (Data Transfer, custom normals), so the edges the
    game made hard stay hard."""
    source = bpy.data.objects.new(f"{obj.name} as it was", original)
    bpy.context.scene.collection.objects.link(source)
    source.matrix_world = obj.matrix_world.copy()
    transfer = obj.modifiers.new("lite normals", "DATA_TRANSFER")
    transfer.object = source
    transfer.use_loop_data = True
    transfer.data_types_loops = {"CUSTOM_NORMAL"}
    transfer.loop_mapping = "NEAREST_POLYNOR"
    try:
        take_into_mesh(bpy, obj, transfer)
    finally:
        bpy.data.objects.remove(source)


def _pixels(np, image):
    pixels = np.empty(image.size[0] * image.size[1] * 4, dtype=np.float32)
    image.pixels.foreach_get(pixels)
    return pixels.reshape(image.size[1], image.size[0], 4)


def part_tiles(np, textures, size):
    """A part's baked textures ({color, rough, metal, normal, emit?}: side x side x 4 each) as its tiles in the atlases
    ({color, orm, normal, emit?}). Where the bake drew nothing (colour exactly black) the colour, roughness and metal
    take their surroundings' (fill_empty); the normal map is flat there already, and no light is no light."""
    drawn = textures["color"][..., :3].any(axis=2)
    filled = {key: fill_empty(np, textures[key], drawn) if key in ("color", "rough", "metal") else textures[key] for key in textures}
    small = {key: shrink(np, image, size) for key, image in filled.items()}
    tiles = {"color": small["color"], "orm": orm(np, small["rough"], small["metal"]), "normal": small["normal"]}
    if "emit" in small:
        tiles["emit"] = small["emit"]
    return tiles


def build_atlas(bpy, np, parts, images, extent_of, body_height, atlas=ATLAS, rule_of=None):
    """One atlas a map for all the parts, and each part's UVs moved into its square of it: {map: image}. The emit atlas
    only when a part glows. `atlas`: the most the atlas's side may be before the parts' squares are made smaller.
    `rule_of`: a part's (largest square, kept first) (tile_sizes); without it every part has TILE and none comes first."""
    limits = [min(images[x]["color"].size) for x in parts]
    rules = [rule_of(x) for x in parts] if rule_of else [(TILE, False)] * len(parts)
    sizes = tile_sizes([extent_of(x) / body_height if body_height else 1.0 for x in parts], limits, atlas,
                       [r[0] for r in rules], kept_first=[r[1] for r in rules])
    side, places = pack_tiles(sizes)
    maps = [m for m in MAPS if m != "emit" or any("emit" in images[x] for x in parts)]
    atlases = {m: np.empty((side, side, 4), dtype=np.float32) for m in maps}
    for m in maps:
        atlases[m][:] = EMPTY[m]
    for obj, size, place in zip(parts, sizes, places):
        tiles = part_tiles(np, {key: _pixels(np, image) for key, image in images[obj].items()}, size)
        for m, tile in tiles.items():
            paste(atlases[m], tile, place)
        layer = obj.data.uv_layers.active
        uvs = [0.0] * (len(layer.data) * 2)
        layer.data.foreach_get("uv", uvs)
        layer.data.foreach_set("uv", tile_uvs(uvs, place, tiles["color"].shape[0], side))
    made = {}
    for m, pixels in atlases.items():
        image = bpy.data.images.new(f"lite_{m}", side, side, alpha=False)
        image.colorspace_settings.name = "sRGB" if m in ("color", "emit") else "Non-Color"
        image.pixels.foreach_set(pixels.ravel())
        image.pack()
        made[m] = image
    return made


def atlas_material(bpy, atlases, uv_layer):
    """The one material of the light model: a Principled shader reading the atlases."""
    material = bpy.data.materials.new("lite")
    material.use_nodes = True
    tree = material.node_tree
    tree.nodes.clear()
    output = tree.nodes.new("ShaderNodeOutputMaterial")
    shader = tree.nodes.new("ShaderNodeBsdfPrincipled")
    tree.links.new(shader.outputs["BSDF"], output.inputs["Surface"])
    textures = {}
    for m, image in atlases.items():
        textures[m] = tree.nodes.new("ShaderNodeTexImage")
        textures[m].image = image
        rig.read_through(tree, textures[m], uv_layer)
    tree.links.new(textures["color"].outputs["Color"], shader.inputs["Base Color"])
    split = tree.nodes.new("ShaderNodeSeparateColor")
    tree.links.new(textures["orm"].outputs["Color"], split.inputs["Color"])
    tree.links.new(split.outputs["Green"], shader.inputs["Roughness"])
    tree.links.new(split.outputs["Blue"], shader.inputs["Metallic"])
    bump = tree.nodes.new("ShaderNodeNormalMap")
    bump.uv_map = uv_layer
    tree.links.new(textures["normal"].outputs["Color"], bump.inputs["Color"])
    tree.links.new(bump.outputs["Normal"], shader.inputs["Normal"])
    if "emit" in textures:
        tree.links.new(textures["emit"].outputs["Color"], shader.inputs["Emission Color"])
        shader.inputs["Emission Strength"].default_value = 1.0
    return material


def join(bpy, objects, name, material):
    """The objects as one, named `name`, wearing `material` alone: the first takes the others in, so its parent, its
    Armature modifier and its clip are the joined object's."""
    first = objects[0]
    if len(objects) > 1:
        baked = first.data.uv_layers.active.name
        with bpy.context.temp_override(active_object=first, object=first, selected_objects=objects, selected_editable_objects=objects):
            bpy.ops.object.join()
        # Blender's join makes the first layer active, a part's UV0 where it keeps one for its coating, and the exporter
        # works the tangents out in the active one: they are the normal picture's, read through the bake's
        first.data.uv_layers.active = first.data.uv_layers.get(baked)
    first.name = name
    first.data.materials.clear()
    first.data.materials.append(material)
    first.data.polygons.foreach_set("material_index", [0] * len(first.data.polygons))
    # The faces keep their coatings (coating.ATTRIBUTE): a copy of the material for each
    coating.split(bpy, first.data, material)
    return first


def weapon_node(name):
    """The name of a weapon's node in the light model (rig.WEAPON_NODE + the weapon's name)."""
    return rig.WEAPON_NODE + name


def frame_of(placed, rigid):
    """The group transform, on the grip bone, of a weapon one of whose parts is placed at `placed` (its transform on the
    bone): that placement's translation and rotation alone (`rigid(location, rotation)` builds the matrix), so the group is
    at scale 1 whatever scale the hand and the model's units give the part."""
    location, rotation, _ = placed.decompose()
    return rigid(location, rotation)


def local_of(frame, placed):
    """A part's transform inside its weapon's group: where it is placed (on the bone), seen from the group's frame."""
    return frame.inverted() @ placed


def strip_clips(objects):
    """Every clip of these objects gone: a weapon's parts stand still inside its group."""
    for obj in objects:
        if obj.animation_data:
            obj.animation_data_clear()


def group_weapon(bpy, armature, name, members, grip, rests, bone):
    """A weapon's node: an empty on the grip bone at `grip` (at scale 1: the exporter works out its parts' own transforms
    from it, which it cannot at scale 0; rig.add_weapon_extras hides the node in the file) holding the weapon's parts at their
    own transforms (`rests`)."""
    group = bpy.data.objects.new(weapon_node(name), None)
    bpy.context.scene.collection.objects.link(group)
    group.parent = armature
    group.parent_type = "BONE"
    group.parent_bone = bone
    group.rotation_mode = "QUATERNION"
    group.matrix_basis = grip
    for member in members:
        member.parent = group
        member.parent_type = "OBJECT"
        member.parent_bone = ""
        member.matrix_basis = rests[member]
    return group


def places(clip):
    """Whether a clip's hold places a weapon for the light model: any but the stance's. The light model made alone has no
    stance clip, so a weapon the stance holds is placed by its own pose in both runs: one file whichever run makes it."""
    return clip != "stance"


def carried(held, wanted, placed):
    """The weapons the light model carries: of those the scene holds (`held`), the ones a theater shows (`wanted`,
    Grifball's: fparms.WEAPONS) that a clip placed in the hand (`placed`), in `wanted`'s order."""
    return [name for name in wanted if name in held and name in placed]


def make(bpy, bmesh, np, body, weapons, armature, extent_of, bone):
    """Turns the baked scene of a model into the light model and returns (the objects to export with the armature, the
    groups {weapon name: the weapon's node}). body: the Spartan's baked parts; weapons: [(name, parts, grip, rests)],
    each weapon's baked parts (an energy sword's blade among them stays a mesh of its own with its own material: its
    look is the viewer's shader), the group's transform on the bone, and each part's own transform. Every clip of the
    Spartan but the stance goes, and every clip of a weapon; the scene is not usable for the full model after this."""
    only_clip([armature, *body])
    strip_clips([x for _, parts, _, _ in weapons for x in parts])
    bpy.context.view_layer.update()
    held = [x for _, parts, _, _ in weapons for x in parts]
    images = {x: baked_images(x.material_slots[0].material if x.material_slots else None) for x in [*body, *held]}
    parts = [x for x in [*body, *held] if images[x] is not None]
    body_height = extent_of([x for x in body if images[x] is not None])
    groups = [([x for x in body if images[x] is not None], TRIANGLES, PART_FLOOR)]
    groups += [([x for x in weapon_parts if images[x] is not None], WEAPON_TRIANGLES, WEAPON_PART_FLOOR) for _, weapon_parts, _, _ in weapons]
    for group, total, floor in groups:
        for obj, ratio in zip(group, keep_ratios([triangles(x.data.polygons) for x in group], total, floor)):
            simplify(bpy, bmesh, obj, ratio)
    for obj in [x for x in held if images[x] is None]:
        simplify(bpy, bmesh, obj, BLADE_RATIO)
    layer = parts[0].data.uv_layers.active.name
    material = atlas_material(bpy, build_atlas(bpy, np, parts, images, lambda x: extent_of([x]), body_height), layer)
    # What stays a mesh of its own is listed before the joins: a part joined into another is gone
    plain = [[x for x in weapon_parts if images[x] is None] for _, weapon_parts, _, _ in weapons]
    made = [join(bpy, groups[0][0], "Spartan", material)]
    nodes = {}
    for (name, _, grip, rests), (baked, _, _), alone in zip(weapons, groups[1:], plain):
        members = ([join(bpy, baked, name, material)] if baked else []) + alone
        nodes[name] = group_weapon(bpy, armature, name, members, grip, rests, bone)
        made += [nodes[name], *members]
    return made, nodes
