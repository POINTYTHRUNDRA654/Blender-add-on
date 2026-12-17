"""Reproject image textures from a saved, full-detail decimation source."""

from contextlib import ExitStack, contextmanager
from pathlib import Path
import tempfile
import time

import bpy
import numpy as np
from mathutils.bvhtree import BVHTree

from .advanced_mesh_helpers import AdvancedMeshHelpers

SOURCE = "fo4_decimate_source"
_SOURCE_OBJECT = "fo4_decimate_source_object"
_COLLECTION = "FO4_DecimateSources"


def source_for(obj):
    source = obj.get(_SOURCE_OBJECT) or bpy.data.objects.get(obj.get(SOURCE, ""))
    if isinstance(source, bpy.types.Object) and source.type == 'MESH':
        if any(collection.name == _COLLECTION for collection in source.users_collection):
            return source
    return None


def forget_source(obj):
    source = source_for(obj)
    for key in (SOURCE, _SOURCE_OBJECT):
        if key in obj:
            del obj[key]
    if source and not any(source_for(other) == source for other in bpy.data.objects):
        materials = list(source.data.materials)
        _remove_copy(source)
        for material in set(materials) - {None}:
            if not material.users:
                groups = list(dict.fromkeys(group.node_tree for path, _ in _texture_paths(material.node_tree)
                                            for group in path)) if material.use_nodes else []
                bpy.data.materials.remove(material)
                for group in groups:
                    if group.get("fo4_decimate_shader_copy") and not group.users:
                        bpy.data.node_groups.remove(group)


def _remove_copy(obj):
    mesh = obj.data
    bpy.data.objects.remove(obj, do_unlink=True)
    if not mesh.users:
        bpy.data.meshes.remove(mesh)


def _mesh_copy(obj, collection, name):
    copy = obj.copy()
    copy.data = obj.data.copy()
    copy.name = name
    for slot, original in zip(copy.material_slots, obj.material_slots):
        slot.link = 'DATA'
        slot.material = original.material
    collection.objects.link(copy)
    copy.hide_set(False)
    copy.hide_select = copy.hide_viewport = copy.hide_render = False
    return copy


def _snapshot(context, obj):
    collection = bpy.data.collections.get(_COLLECTION)
    if collection is None:
        collection = bpy.data.collections.new(_COLLECTION)
    if collection.name not in context.scene.collection.children:
        context.scene.collection.children.link(collection)
    snapshot = _mesh_copy(obj, context.scene.collection, obj.name + "__DecimateSource")
    _detach(snapshot, obj.matrix_world)
    for index, material in enumerate(snapshot.data.materials):
        if material:
            snapshot.data.materials[index] = _copy_material(material)
    collection.objects.link(snapshot)
    context.scene.collection.objects.unlink(snapshot)
    collection.hide_viewport = collection.hide_render = True
    return snapshot


def _detach(obj, matrix):
    obj.parent = None
    obj.constraints.clear()
    obj.animation_data_clear()
    obj.modifiers.clear()
    obj.matrix_world = matrix


def _triangles(mesh):
    mesh.calc_loop_triangles()
    return len(mesh.loop_triangles)


def _uv_triangles(mesh, layer):
    _triangles(mesh)
    coords = np.empty(len(mesh.loops) * 2, dtype=np.float32)
    indices = np.empty(len(mesh.loop_triangles) * 3, dtype=np.int32)
    if hasattr(layer, "uv"):
        layer.uv.foreach_get("vector", coords)
    else:
        layer.data.foreach_get("uv", coords)
    mesh.loop_triangles.foreach_get("loops", indices)
    return coords.reshape(-1, 2)[indices.reshape(-1, 3)]


def _cross(a, b):
    return a[..., 0] * b[..., 1] - a[..., 1] * b[..., 0]


def _uv_pixels(uv, width, height, shift):
    """Yield covered texels, triangle indices and barycentric weights in batches."""
    grid = uv * (width, height) - shift
    lower = np.maximum(0, np.ceil(grid.min(axis=1)).astype(np.int32))
    upper = np.minimum((width - 1, height - 1), np.floor(grid.max(axis=1)).astype(np.int32))
    widths, heights = np.maximum(0, upper - lower + 1).T
    sizes = widths * heights
    ends = np.cumsum(sizes, dtype=np.int64)
    signed = _cross(grid[:, 1] - grid[:, 0], grid[:, 2] - grid[:, 0])
    for start in range(0, int(ends[-1]), 250_000):
        entries = np.arange(start, min(start + 250_000, ends[-1]))
        tri = np.searchsorted(ends, entries, side='right')
        offset = entries - (ends[tri] - sizes[tri])
        x = lower[tri, 0] + offset % widths[tri]
        y = lower[tri, 1] + offset // widths[tri]
        point = np.column_stack((x, y))
        a, b, c = grid[tri].transpose(1, 0, 2)
        w = np.stack((_cross(b - point, c - point), _cross(c - point, a - point),
                      _cross(a - point, b - point)), axis=1)
        inside = np.all(w * np.sign(signed[tri, None]) > 0, axis=1)
        yield x[inside], y[inside], tri[inside], w[inside] / signed[tri[inside], None]


def _uv_damage(mesh, resolution=384):
    """Estimate UV area lost to folds/overlap on a subpixel-offset grid."""
    layer = mesh.uv_layers.active
    if layer is None:
        return 1.0, 1.0
    uv = _uv_triangles(mesh, layer)
    if not np.isfinite(uv).all() or uv.min() < -0.0001 or uv.max() > 1.0001:
        return 1.0, 1.0
    a, b, c = uv.transpose(1, 0, 2)
    signed = _cross(b - a, c - a)
    positive = signed[signed > 0].sum()
    negative = -signed[signed < 0].sum()
    area = positive + negative
    if area < 1e-10:
        return 1.0, 1.0
    counts = np.zeros((resolution, resolution), dtype=np.int32)
    for x, y, _, _ in _uv_pixels(uv, resolution, resolution, (0.381, 0.619)):
        np.add.at(counts, (y, x), 1)
    overlap = np.maximum(0, counts - 1).sum() / max(1, counts.sum())
    return float(overlap), float(min(positive, negative) / area)


def _prepare_uvs(target):
    if max(_uv_damage(target.data)) <= 0.02:
        return "retained"
    methods = bpy.ops.uv.unwrap.get_rna_type().properties['method'].enum_items.keys()
    for method, label in (('ANGLE_BASED', 'angle-based'), ('MINIMUM_STRETCH', 'minimum stretch')):
        if method not in methods:
            continue
        bpy.ops.object.mode_set(mode='EDIT')
        try:
            bpy.ops.mesh.select_all(action='SELECT')
            bpy.ops.uv.unwrap(method=method, margin=0.01)
        finally:
            bpy.ops.object.mode_set(mode='OBJECT')
        if max(_uv_damage(target.data)) <= 0.02:
            return label
    bpy.ops.object.mode_set(mode='EDIT')
    try:
        bpy.ops.uv.smart_project(island_margin=0.01)
    finally:
        bpy.ops.object.mode_set(mode='OBJECT')
    if max(_uv_damage(target.data)) > 0.02:
        raise RuntimeError("Could not find a bakeable UV layout")
    return "Smart UV"


def _texture_paths(tree, groups=()):
    for node in tree.nodes:
        if node.type == 'TEX_IMAGE' and node.image:
            yield groups, node
        elif node.type == 'GROUP' and node.node_tree:
            yield from _texture_paths(node.node_tree, (*groups, node))


def _image_nodes(material):
    if not material or not material.use_nodes:
        return []
    return [node for _, node in _texture_paths(material.node_tree)]


def _copy_material(material, groups=None):
    copy = material.copy()
    if not copy.use_nodes:
        return copy

    def copy_groups(tree):
        for group in tree.nodes:
            if group.type != 'GROUP' or not group.node_tree or not any(_texture_paths(group.node_tree)):
                continue
            group.node_tree = group.node_tree.copy()
            group.node_tree.use_fake_user = False
            group.node_tree["fo4_decimate_shader_copy"] = True
            if groups is not None:
                groups.append(group.node_tree)
            copy_groups(group.node_tree)

    copy_groups(copy.node_tree)
    return copy


@contextmanager
def _texture_socket(node, groups, channel):
    """Temporarily expose a nested image output through its group instances."""
    socket = node.outputs[channel]
    with ExitStack() as restore:
        for group in reversed(groups):
            tree = group.node_tree
            output = next((n for n in tree.nodes if n.type == 'GROUP_OUTPUT' and n.is_active_output), None)
            if output is None:
                output = tree.nodes.new('NodeGroupOutput')
                restore.callback(tree.nodes.remove, output)
            if hasattr(tree, "interface"):
                port = tree.interface.new_socket("Decimate bake", in_out='OUTPUT', socket_type='NodeSocketColor')
                restore.callback(tree.interface.remove, port)
            else:
                port = tree.outputs.new('NodeSocketColor', "Decimate bake")
                restore.callback(tree.outputs.remove, port)
            tree.links.new(socket, next(inp for inp in output.inputs if inp.identifier == port.identifier))
            socket = next(out for out in group.outputs if out.identifier == port.identifier)
        yield socket


def _normal_node(node):
    stem = Path(node.image.filepath or node.image.name).stem.lower()
    return (node.name == 'Normal_Texture' or stem.endswith(('_n', '_normal')) or
            any(link.to_node.type == 'NORMAL_MAP' for link in node.outputs['Color'].links))


@contextmanager
def _emission(material, socket):
    tree = material.node_tree
    output = tree.get_output_node('CYCLES')
    created_output = output is None
    if created_output:
        output = tree.nodes.new('ShaderNodeOutputMaterial')
    surface = output.inputs['Surface']
    old_links = [link.from_socket for link in surface.links]
    emission = tree.nodes.new('ShaderNodeEmission')
    try:
        if socket is not None:
            tree.links.new(socket, emission.inputs['Color'])
        else:
            emission.inputs['Color'].default_value = (0, 0, 0, 1)
        tree.links.new(emission.outputs[0], surface)
        yield
    finally:
        tree.nodes.remove(emission)
        if created_output:
            tree.nodes.remove(output)
        else:
            for link in old_links:
                tree.links.new(link, surface)


@contextmanager
def _image_emission(materials, material, node, groups, channel):
    with ExitStack() as stack:
        output = stack.enter_context(_texture_socket(node, groups, channel))
        for other in materials:
            if other and other.use_nodes:
                stack.enter_context(_emission(other, output if other == material else None))
        yield


def _green_flip(tree, image_node, uv_name):
    """Let an OpenGL shader preview a DirectX image."""
    color = image_node.outputs['Color']
    consumers = [link.to_socket for link in color.links]
    if not consumers:
        return
    separate = tree.nodes.new('ShaderNodeSeparateColor')
    invert = tree.nodes.new('ShaderNodeMath')
    combine = tree.nodes.new('ShaderNodeCombineColor')
    invert.operation = 'SUBTRACT'
    invert.inputs[0].default_value = 1
    tree.links.new(color, separate.inputs[0])
    tree.links.new(separate.outputs[1], invert.inputs[1])
    tree.links.new(separate.outputs[0], combine.inputs[0])
    tree.links.new(invert.outputs[0], combine.inputs[1])
    tree.links.new(separate.outputs[2], combine.inputs[2])
    for socket in consumers:
        tree.links.new(combine.outputs[0], socket)
        if socket.node.type == 'NORMAL_MAP':
            socket.node.uv_map = uv_name
            strength = socket.node.inputs['Strength']
            for link in list(strength.links):
                tree.links.remove(link)
            strength.default_value = 1.0


def _cage_distance(high, low):
    high_coords = [high.matrix_world @ v.co for v in high.data.vertices]
    tree = BVHTree.FromPolygons(high_coords, [tuple(p.vertices) for p in high.data.polygons])
    corners = np.asarray([low.matrix_world @ v.co for v in low.data.vertices
                          if v.index % max(1, len(low.data.vertices) // 4096) == 0])
    scale = np.linalg.norm(np.ptp(corners, axis=0))
    distances = [tree.find_nearest(co)[3] for co in corners]
    return max(float(np.percentile(distances, 98)) * 1.5, float(scale) * 0.002, 1e-6)


def _select(context, active, *others):
    for obj in context.selected_objects:
        obj.select_set(False)
    for obj in (active, *others):
        obj.select_set(True)
    context.view_layer.objects.active = active


def _bake_image(scene, kind, cage, bake_node, image, uv_name, read_pixels=False):
    bake_node.image = image
    bake = scene.render.bake
    bake.cage_extrusion = cage
    bake.max_ray_distance = cage * 2.5
    bake.margin = max(2, min(16, min(image.size) // 128))
    try:
        result = bpy.ops.object.bake(type=kind, uv_layer=uv_name)
    except RuntimeError:
        if scene.cycles.device != 'GPU':
            raise
        print("[FO4 Decimate] GPU bake failed; retrying with Cycles CPU", flush=True)
        scene.cycles.device = 'CPU'
        result = bpy.ops.object.bake(type=kind, uv_layer=uv_name)
    if 'FINISHED' not in result:
        raise RuntimeError(f"Cycles {kind} bake did not finish")
    if read_pixels:
        values = np.empty(image.size[0] * image.size[1] * 4, dtype=np.float32)
        image.pixels.foreach_get(values)
        return values.reshape(-1, 4)


def _plain_uv_layer(mesh, node):
    """Find explicit or implicit UV input for a plain image lookup."""
    if node.projection != 'FLAT' or node.extension not in {'REPEAT', 'EXTEND'}:
        return None
    links = node.inputs['Vector'].links
    default = next((layer for layer in mesh.uv_layers if layer.active_render), mesh.uv_layers.active)
    if not links:
        return default
    link = links[0]
    if link.from_node.type == 'UVMAP':
        return mesh.uv_layers.get(link.from_node.uv_map) or default
    if link.from_node.type == 'TEX_COORD' and link.from_socket.identifier == 'UV':
        return default
    return None


def _surface_transfer(donor, target, material, material_indices, layer, width, height):
    """Find the closest donor UV for each covered target texel.

    A ray can hit the opposite side of a thin leaf or miss it after a strong
    reduction. Closest-surface projection is used for plain UV image lookups
    after re-unwrap. Cycles still handles arbitrary shader coordinates and normals.
    """
    high, low = donor.data, target.data
    _triangles(high)
    _triangles(low)
    high_uv = _uv_triangles(high, layer)
    low_uv = _uv_triangles(low, low.uv_layers.active)
    source_faces = [tri for tri in high.loop_triangles if tri.material_index == material]
    target_faces = [tri for tri in low.loop_triangles if material_indices[tri.polygon_index] == material]
    world_high = [donor.matrix_world @ v.co for v in high.vertices]
    world_low = np.asarray([target.matrix_world @ v.co for v in low.vertices])
    high_idx = [tuple(tri.vertices) for tri in source_faces]
    tree = BVHTree.FromPolygons(world_high, high_idx, all_triangles=True)
    donor_indices = np.array([tri.index for tri in source_faces])
    donor_tri = np.asarray(world_high)[high_idx, :]
    low_tri = world_low[[tuple(tri.vertices) for tri in target_faces], :]
    low_uv = low_uv[[tri.index for tri in target_faces]]
    pixels = np.full((height, width, 2), np.nan, dtype=np.float32)
    for x, y, tri, weights in _uv_pixels(low_uv, width, height, (0.50001, 0.50002)):
        points = np.einsum("ni,nij->nj", weights, low_tri[tri])
        nearest = [tree.find_nearest(point) for point in points]
        face = np.array([hit[2] for hit in nearest], dtype=np.int32)
        q = np.asarray([hit[0] for hit in nearest], dtype=np.float64)
        a, b, c = donor_tri[face].transpose(1, 0, 2).astype(np.float64)
        ab, ac, aq = b - a, c - a, q - a
        # Barycentrics in the donor triangle's plane.
        n = np.cross(ab, ac)
        denom = (n * n).sum(axis=1)
        denom[denom < 1e-30] = 1.0
        v = (np.cross(aq, ac) * n).sum(axis=1) / denom
        w = (np.cross(ab, aq) * n).sum(axis=1) / denom
        uv = high_uv[donor_indices[face]]
        pixels[y, x] = uv[:, 0] * (1 - v - w)[:, None] + uv[:, 1] * v[:, None] + uv[:, 2] * w[:, None]
    return pixels


def _repair_image(node, image, uv, alpha):
    """Update covered texels and the immediate gutter, keeping the Cycles bake elsewhere."""
    valid = np.isfinite(uv[:, :, 0])
    if not valid.any():
        return
    width, height = node.image.size
    source = np.empty((height, width, 4), dtype=np.float32)
    node.image.pixels.foreach_get(source.ravel())
    rgba = np.empty_like(source)
    image.pixels.foreach_get(rgba.ravel())
    points = uv[valid] * (width, height) - 0.5
    index = np.floor(points).astype(np.int32)
    fraction = (points - index).astype(np.float32)

    def address(values, size):
        return values % size if node.extension == 'REPEAT' else np.clip(values, 0, size - 1)

    x, y = index.T
    if node.interpolation == 'Closest':
        sample = source[address(np.floor(y + fraction[:, 1] + 0.5).astype(int), height),
                        address(np.floor(x + fraction[:, 0] + 0.5).astype(int), width)]
    else:
        u, v = fraction.T[:, :, None]
        x0, x1 = address(x, width), address(x + 1, width)
        y0, y1 = address(y, height), address(y + 1, height)
        sample = ((1 - v) * ((1 - u) * source[y0, x0] + u * source[y0, x1]) +
                  v * ((1 - u) * source[y1, x0] + u * source[y1, x1]))
    channels = 4 if alpha else 3
    rgba[valid, :channels] = sample[:, :channels]
    for _ in range(2):
        expanded = valid.copy()
        for dy, dx in ((0, 1), (0, -1), (1, 0), (-1, 0)):
            to = np.s_[max(0, dy):height + min(0, dy), max(0, dx):width + min(0, dx)]
            at = np.s_[max(0, -dy):height - max(0, dy), max(0, -dx):width - max(0, dx)]
            grow = valid[at] & ~expanded[to]
            rgba[to][grow, :channels] = rgba[at][grow, :channels]
            expanded[to] |= grow
        valid = expanded
    image.pixels.foreach_set(rgba.ravel())


def _bake_maps(context, donor, target, materials, material_indices, repair, scratch, images, folder):
    scene = context.scene
    target.data.materials.clear()
    target.data.materials.append(scratch)
    uv_name = target.data.uv_layers.active.name
    bake_node = scratch.node_tree.nodes.new('ShaderNodeTexImage')
    scratch.node_tree.nodes.active = bake_node
    cage = _cage_distance(donor, target)
    _select(context, target, donor)
    bake = scene.render.bake
    settings = dict(use_selected_to_active=True, target='IMAGE_TEXTURES', use_clear=True,
                    use_cage=False, cage_object=None, margin_type='EXTEND', normal_space='TANGENT',
                    normal_r='POS_X', normal_g='NEG_Y', normal_b='POS_Z')
    old_bake = {key: getattr(bake, key) for key in (*settings, 'cage_extrusion', 'max_ray_distance', 'margin')}
    old_engine, old_device, old_samples = scene.render.engine, scene.cycles.device, scene.cycles.samples
    try:
        scene.render.engine = 'CYCLES'
        scene.cycles.samples = 1
        prefs = context.preferences.addons.get("cycles")
        scene.cycles.device = ('GPU' if prefs and prefs.preferences.has_active_device() else 'CPU')
        print(f"[FO4 Decimate] Cycles {scene.cycles.device} bake", flush=True)
        for key, value in settings.items():
            setattr(bake, key, value)
        for index, material in enumerate(materials):
            if not material or not np.any(material_indices == index):
                continue
            source_material = donor.data.materials[index]
            if not source_material.use_nodes:
                continue
            source_nodes = list(_texture_paths(source_material.node_tree))
            transfer_key, transfer = None, None
            for ordinal, (groups, source_node) in enumerate(source_nodes, 1):
                started = time.perf_counter()
                original = source_node.image
                name = Path(original.filepath or original.name).stem
                width, height = original.size
                normal = _normal_node(source_node)
                alpha = not normal and original.channels == 4 and original.alpha_mode != 'NONE'
                image = bpy.data.images.new(f"{name}_decimated", width, height, alpha=alpha)
                images.append(image)
                image.colorspace_settings.name = original.colorspace_settings.name
                if normal:
                    _bake_image(scene, 'NORMAL', cage, bake_node, image, uv_name)
                else:
                    with _image_emission(donor.data.materials, source_material, source_node, groups, 'Color'):
                        _bake_image(scene, 'EMIT', cage, bake_node, image, uv_name)
                if alpha:
                    alpha_image = bpy.data.images.new("Decimate alpha", width, height, alpha=False)
                    alpha_image.colorspace_settings.name = 'Non-Color'
                    try:
                        with _image_emission(donor.data.materials, source_material, source_node, groups, 'Alpha'):
                            values = _bake_image(scene, 'EMIT', cage, bake_node, alpha_image, uv_name, read_pixels=True)
                        rgba = np.empty(width * height * 4, dtype=np.float32)
                        image.pixels.foreach_get(rgba)
                        rgba[3::4] = values[:, 0]
                        image.pixels.foreach_set(rgba)
                    finally:
                        bpy.data.images.remove(alpha_image)
                layer = _plain_uv_layer(donor.data, source_node) if repair and not normal else None
                if layer:
                    key = (layer.name, width, height)
                    if transfer_key != key:
                        transfer = _surface_transfer(donor, target, index, material_indices, layer, width, height)
                        transfer_key = key
                    _repair_image(source_node, image, transfer, alpha)
                stem = bpy.path.clean_name(name) or "texture"
                node_name = bpy.path.clean_name(source_node.name)
                out = folder / f"{index + 1}_{ordinal}_{node_name}_{stem}.png"
                image.filepath_raw = str(out)
                image.file_format = 'PNG'
                image.save()
                if not out.is_file() or not out.stat().st_size:
                    raise RuntimeError(f"Cycles did not write {out.name}")
                if bpy.data.filepath:
                    image.filepath_raw = bpy.path.relpath(str(out))
                tree = material.node_tree
                for group in groups:
                    tree = tree.nodes[group.name].node_tree
                node = tree.nodes[source_node.name]
                node.image = image
                vector = node.inputs['Vector']
                for link in list(vector.links):
                    tree.links.remove(link)
                uv_node = tree.nodes.new('ShaderNodeUVMap')
                uv_node.uv_map = uv_name
                tree.links.new(uv_node.outputs['UV'], vector)
                if normal and source_node.name != 'Normal_Texture':
                    _green_flip(tree, node, uv_name)
                print(f"[FO4 Decimate] {out.name} ({width}x{height}), {time.perf_counter() - started:.2f} s", flush=True)
    finally:
        for key, value in old_bake.items():
            setattr(bake, key, value)
        scene.cycles.device, scene.cycles.samples = old_device, old_samples
        scene.render.engine = old_engine


def _uv_tiles(mesh):
    """True when the active UV map goes outside 0-1: a tiling texture (2026-12-16)."""
    layer = mesh.uv_layers.active
    if layer is None or not mesh.loops:
        return False
    uv = np.empty(len(mesh.loops) * 2, dtype=np.float32)
    layer.data.foreach_get("uv", uv)
    return bool(np.isfinite(uv).all() and (uv.min() < -0.001 or uv.max() > 1.001))


def _uv_fold(mesh):
    """Share of UV area wound the 'wrong' way (folds), valid for any UV range (tiling too)."""
    layer = mesh.uv_layers.active
    if layer is None:
        return 0.0
    uv = _uv_triangles(mesh, layer)
    a, b, c = uv.transpose(1, 0, 2)
    signed = _cross(b - a, c - a)
    pos, neg = signed[signed > 0].sum(), -signed[signed < 0].sum()
    return float(min(pos, neg) / max(pos + neg, 1e-12))


def _decimate_tiled(context, obj, source, original, selected, **options):
    """New case (Claude 2026-12-16, Billy: a reduced GS spore pod came out blurry and washed out).
    The original UVs TILE (outside 0-1). The bake path below treated that as 'damaged UVs', unwrapped the whole mesh
    into one 0-1 square and re-baked: a texture meant to repeat ~10x was stretched once over the mesh (HWGlowingSea03:72:
    UVs 0.67..2.98 x -2.05..1.99 -> 0..1 x 0..0.72). A tiling texture needs no re-bake: decimate a copy of the original,
    keep its tiling UVs (decimation interpolates them) and its own textures."""
    start = time.perf_counter()
    base = _triangles(original.data)
    target = None
    try:
        target = _mesh_copy(original, context.scene.collection, obj.name + "__DecimateWork")
        _select(context, target)
        ok, message, stats = AdvancedMeshHelpers.smart_decimate(target, **options)
        if not ok or not target.data.polygons:
            return False, message if not ok else "Decimation removed every face", {}
        after = _triangles(target.data)
        fold_before, fold_after = _uv_fold(original.data), _uv_fold(target.data)
        if source is None:
            source = _snapshot(context, obj)
        materials = list(target.data.materials)
        obj.data = target.data
        for slot, material in zip(obj.material_slots, materials):
            if slot.link == 'OBJECT':
                slot.material = material
        obj[SOURCE] = source.name
        obj[_SOURCE_OBJECT] = source
        stats['texture_bake'] = False
        stats['uv'] = 'tiling kept'
        msg = (f"Decimated {base:,} → {after:,} tris; tiling UVs and the original textures kept "
               f"(a tiling texture needs no re-bake) in {time.perf_counter() - start:.1f} s")
        if fold_after > fold_before + 0.02:
            msg += (f". Note: UV folds went from {fold_before:.1%} to {fold_after:.1%} of the area - "
                    "check the texture where the mesh was reduced most")
        print(f"[FO4 Decimate] UVs tiling kept; fold {fold_before:.3f} -> {fold_after:.3f}", flush=True)
        return True, msg, stats
    finally:
        if target:
            _remove_copy(target)          # obj now owns the mesh data, so only the work object goes
        _select(context, obj, *(other for other in selected if other != obj))


def decimate(context, obj, **options):
    """Use the original decimator on a staged mesh and commit only on success."""
    if obj.type != 'MESH' or obj.mode != 'OBJECT' or not obj.data.polygons:
        return False, "Keep Texture needs a mesh with faces in Object Mode", {}
    source = source_for(obj)
    if source is None and SOURCE in obj:
        return False, "Decimate source is missing. Use Forget Decimate Source to start fresh.", {}
    original = source or obj
    if not source and not any(_image_nodes(slot.material) for slot in original.material_slots):
        return AdvancedMeshHelpers.smart_decimate(obj, **options)
    if not original.data.uv_layers:
        return False, "Keep Texture needs a source UV map", {}
    if any(node.image.source not in {'FILE', 'GENERATED'} or not all(node.image.size)
           for slot in original.material_slots for node in _image_nodes(slot.material)):
        return False, "Keep Texture needs loaded, single-tile images", {}
    if source and not any(_image_nodes(slot.material) for slot in source.material_slots):
        return False, "Decimate source textures are missing. Use Forget Decimate Source to start fresh.", {}

    if _uv_tiles(original.data):   # 2026-12-16 new case: tiling UVs keep their textures, no unwrap/re-bake
        return _decimate_tiled(context, obj, source, original, list(context.selected_objects), **options)

    start = time.perf_counter()
    selected = list(context.selected_objects)
    collection = context.scene.collection
    matrix = obj.matrix_world.copy()
    before = _triangles(obj.data)
    target = donor = scratch = None
    materials, donor_materials, images, group_copies = [], [], [], []
    folder = None
    committed = False
    try:
        target = _mesh_copy(obj, collection, obj.name + "__DecimateWork")
        _select(context, target)
        ok, message, stats = AdvancedMeshHelpers.smart_decimate(target, **options)
        if not ok or not target.data.polygons:
            return False, message if not ok else "Decimation removed every face", {}
        after = _triangles(target.data)
        if after == before:
            return True, message, stats
        _detach(target, matrix)
        donor = _mesh_copy(original, collection, original.name + "__DecimateBake")
        _detach(donor, matrix)
        donor_materials = [_copy_material(mat, group_copies) if mat else None for mat in donor.data.materials]
        for index, mat in enumerate(donor_materials):
            donor.data.materials[index] = mat
        materials = [_copy_material(mat, group_copies) if _image_nodes(mat) else mat for mat in donor_materials]
        # Keep each surviving face's material index while Cycles uses one bake target.
        material_indices = np.empty(len(target.data.polygons), dtype=np.int32)
        target.data.polygons.foreach_get('material_index', material_indices)
        if material_indices.max() >= len(materials):
            raise RuntimeError("Material slots changed; use Forget Decimate Source to start fresh")
        uv_method = _prepare_uvs(target)
        context.view_layer.update()
        scratch = bpy.data.materials.new("Decimate bake target")
        scratch.use_nodes = True
        root = (Path(bpy.data.filepath).parent if bpy.data.filepath else Path(tempfile.gettempdir()))
        root = root / "decimate_bakes" / (bpy.path.clean_name(obj.name) or "mesh")
        root.mkdir(parents=True, exist_ok=True)
        folder = Path(tempfile.mkdtemp(prefix="bake_", dir=root))
        _bake_maps(context, donor, target, materials, material_indices, uv_method != "retained",
                   scratch, images, folder)
        target.data.materials.clear()
        for material in materials:
            target.data.materials.append(material)
        target.data.polygons.foreach_set('material_index', material_indices)
        if source is None:
            source = _snapshot(context, obj)
        obj.data = target.data
        for slot, material in zip(obj.material_slots, materials):
            if slot.link == 'OBJECT':
                slot.material = material
        obj[SOURCE] = source.name
        obj[_SOURCE_OBJECT] = source
        committed = True
        stats['texture_bake'] = True
        seconds = time.perf_counter() - start
        print(f"[FO4 Decimate] UVs {uv_method}; PNGs in {folder}", flush=True)
        return True, (f"Decimated {before:,} → {after:,} tris; textures re-baked from the original "
                      f"({len(images)} maps) in {seconds:.1f} s. PNGs: {folder}"), stats
    except (RuntimeError, ValueError, OSError) as error:
        return False, f"Keep Texture failed: {error}", {}
    finally:
        for working in (donor, target):
            if working:
                _remove_copy(working)
        for material in set([*donor_materials, *materials, scratch]) - {None}:
            if not material.users:
                bpy.data.materials.remove(material)
        for group in group_copies:
            if not group.users:
                bpy.data.node_groups.remove(group)
        if not committed:
            for image in images:
                bpy.data.images.remove(image)
            if folder is not None:
                try:
                    for png in folder.glob("*.png"):
                        png.unlink(missing_ok=True)
                    folder.rmdir()
                except OSError as error:
                    print(f"[FO4 Decimate] Could not clear incomplete bake folder {folder}: {error}")
        _select(context, obj, *(other for other in selected if other != obj))
