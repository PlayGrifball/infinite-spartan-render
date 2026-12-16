# The light model (blender/spartan.py): the same Spartan for a viewer that shows several at once. Its parts are welded
# and decimated, joined into one skinned mesh whose textures are one atlas a map, and it carries the stance clip only.
# Blender (bpy, bmesh) and numpy are handed in, so the decisions here test without them.

# About how many triangles the Spartan keeps, and the weapon it holds: a rifle has more triangles than a suit of armor
# and is a tenth of its size, so each has its own budget
TRIANGLES = 19000
WEAPON_TRIANGLES = 3000
# A part keeps at least this many (or all it has): below it a glove or a buckle falls apart
PART_FLOOR = 150
WEAPON_PART_FLOOR = 60
# The atlas a map's side, and the largest and smallest square a part's texture gets in it
ATLAS = 1024
TILE = 256
SMALLEST_TILE = 32
# The one clip the light model carries
CLIP = "stance"
# What its export adds to the model's (rig.export_glb): every second frame of the clip is keyed, 15 a second, which a
# viewer blends between. A stance is slow, and its keys are a third of the file otherwise.
EXPORT = {"export_frame_step": 2}
# Vertices of a part closer than this (in its own units) are one: the game's meshes are split nearly face by face,
# and a split mesh cannot be decimated
WELD = 1e-5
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


def tile_sizes(extents, limits, atlas=ATLAS, largest=TILE, smallest=SMALLEST_TILE):
    """The side of each part's square in the atlas (powers of two): `largest`, or the part's own texture size (limits)
    when that is smaller; then, while they do not fit the atlas, the part whose texture is the finest for its size
    (extents) gets half, never below `smallest`."""
    sizes = [min(largest, limit) for limit in limits]
    while sum(size * size for size in sizes) > atlas * atlas:
        shrinkable = [i for i, size in enumerate(sizes) if size > smallest]
        if not shrinkable:
            break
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


def shrink(np, pixels, tile):
    """A square texture (flat RGBA floats) as a tile x tile x 4 array: each pixel the mean of the block it stands for.
    A texture no larger than the tile is returned whole."""
    side = int(round((len(pixels) // 4) ** 0.5))
    image = np.asarray(pixels, dtype=np.float32).reshape(side, side, 4)
    block = side // tile
    if block <= 1:
        return image
    return image[:tile * block, :tile * block].reshape(tile, block, tile, block, 4).mean(axis=(1, 3))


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


def simplify(bpy, bmesh, obj, ratio):
    """Welds a part's split vertices and, for a ratio under 1, collapses its edges until that share of its faces is
    left. The skin weights and UVs are carried over; the Armature modifier stays."""
    mesh = obj.data
    welded = bmesh.new()
    welded.from_mesh(mesh)
    bmesh.ops.remove_doubles(welded, verts=welded.verts, dist=WELD)
    welded.to_mesh(mesh)
    welded.free()
    if ratio >= 1:
        return
    decimate = obj.modifiers.new("lite", "DECIMATE")
    decimate.decimate_type = "COLLAPSE"
    decimate.ratio = ratio
    decimate.use_collapse_triangulate = True
    # Only the decimation is taken into the mesh: the armature keeps deforming it in the model
    others = [(m, m.show_viewport) for m in obj.modifiers if m.name != decimate.name]
    for modifier, _ in others:
        modifier.show_viewport = False
    try:
        mesh.update()
        obj.update_tag()
        depsgraph = bpy.context.evaluated_depsgraph_get()
        obj.data = bpy.data.meshes.new_from_object(obj.evaluated_get(depsgraph), preserve_all_data_layers=True, depsgraph=depsgraph)
    finally:
        for modifier, shown in others:
            modifier.show_viewport = shown
        obj.modifiers.remove(decimate)
    bpy.data.meshes.remove(mesh)


def _pixels(np, image):
    pixels = np.empty(image.size[0] * image.size[1] * 4, dtype=np.float32)
    image.pixels.foreach_get(pixels)
    return pixels


def build_atlas(bpy, np, parts, images, extent_of, body_height):
    """One atlas a map for all the parts, and each part's UVs moved into its square of it: {map: image}. The emit atlas
    only when a part glows."""
    limits = [min(images[x]["color"].size) for x in parts]
    sizes = tile_sizes([extent_of(x) / body_height if body_height else 1.0 for x in parts], limits)
    side, places = pack_tiles(sizes)
    maps = [m for m in MAPS if m != "emit" or any("emit" in images[x] for x in parts)]
    atlases = {m: np.empty((side, side, 4), dtype=np.float32) for m in maps}
    for m in maps:
        atlases[m][:] = EMPTY[m]
    for obj, size, place in zip(parts, sizes, places):
        own = images[obj]
        tiles = {key: shrink(np, _pixels(np, image), size) for key, image in own.items()}
        paste(atlases["color"], tiles["color"], place)
        paste(atlases["normal"], tiles["normal"], place)
        paste(atlases["orm"], orm(np, tiles["rough"], tiles["metal"]), place)
        if "emit" in tiles:
            paste(atlases["emit"], tiles["emit"], place)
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
        with bpy.context.temp_override(active_object=first, object=first, selected_objects=objects, selected_editable_objects=objects):
            bpy.ops.object.join()
    first.name = name
    first.data.materials.clear()
    first.data.materials.append(material)
    first.data.polygons.foreach_set("material_index", [0] * len(first.data.polygons))
    return first


def make(bpy, bmesh, np, body, held, armature, extent_of, weapon_name="weapon"):
    """Turns the baked scene of a model into the light model and returns the objects to export with the armature.
    body: the Spartan's baked parts; held: the parts of the weapon the stance holds (an energy sword's blade among
    them stays as it is: its look is the viewer's shader). Every other clip goes; the scene is not usable for the
    full model after this."""
    only_clip([armature, *body, *held])
    bpy.context.view_layer.update()
    images = {x: baked_images(x.material_slots[0].material if x.material_slots else None) for x in [*body, *held]}
    plain = [x for x in held if images[x] is None]
    parts = [x for x in [*body, *held] if images[x] is not None]
    body_height = extent_of([x for x in body if images[x] is not None])
    for group, total, floor in (([x for x in parts if x in body], TRIANGLES, PART_FLOOR), ([x for x in parts if x in held], WEAPON_TRIANGLES, WEAPON_PART_FLOOR)):
        for obj, ratio in zip(group, keep_ratios([triangles(x.data.polygons) for x in group], total, floor)):
            simplify(bpy, bmesh, obj, ratio)
    layer = parts[0].data.uv_layers.active.name
    material = atlas_material(bpy, build_atlas(bpy, np, parts, images, lambda x: extent_of([x]), body_height), layer)
    made = [join(bpy, [x for x in body if images[x] is not None], "Spartan", material)]
    weapon = [x for x in held if images[x] is not None]
    if weapon:
        made.append(join(bpy, weapon, weapon_name, material))
    return made + plain
