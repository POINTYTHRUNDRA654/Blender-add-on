"""Read-only geometry, material and UV inspection for Fallout 4 authoring."""
from dataclasses import dataclass
from enum import Enum
from math import sqrt
from collections import Counter

import numpy as np


class BodyType(str, Enum):
    SOLID_3D = "SOLID_3D"
    SOLID_WITH_CARDS = "SOLID_WITH_CARDS"
    CARDS_ONLY = "CARDS_ONLY"
    THIN_SHELL = "THIN_SHELL"
    MIXED = "MIXED"


@dataclass(frozen=True)
class Patch:
    faces: tuple
    vertices: tuple
    area: float
    thickness_ratio: float
    open_edge_fraction: float
    alpha_tested: bool
    two_sided: bool


@dataclass(frozen=True)
class Geometry:
    body_type: BodyType
    confidence: float
    patches: tuple
    cards: tuple
    card_faces: frozenset
    body_faces: frozenset
    non_card_vertices: frozenset
    bounds: tuple
    root_center: tuple
    root_vertices: tuple
    canopy_vertices: tuple
    height_profile: tuple
    card_area_fraction: float
    body_area_fraction: float
    thin_area_fraction: float


@dataclass(frozen=True)
class Texture:
    material: str
    slot: str
    image: str
    size: tuple
    has_alpha_channel: bool | None
    available: bool


@dataclass(frozen=True)
class UVReport:
    islands: int
    layout: str
    shattered: bool
    flipped_percent: float
    overlap_percent: float | None
    texels_per_unit: float | None


@dataclass(frozen=True)
class MeshInspection:
    geometry: Geometry
    uv: UVReport | None
    textures: tuple
    color_layers: tuple
    wind_group: bool
    alpha_range: tuple | None
    scale: str
    triangles: int
    vertices: int
    exceeds_shape_budget: bool


def _groups(adjacency):
    visited = set()
    for start in range(len(adjacency)):
        if start in visited:
            continue
        visited.add(start)
        stack = [start]
        group = []
        while stack:
            face = stack.pop()
            group.append(face)
            for other in adjacency[face]:
                if other not in visited:
                    visited.add(other)
                    stack.append(other)
        yield group


def inspect_geometry(points, faces, material_indices, material_flags, face_cutout=None):
    """Classify polygon surfaces. Face/vertex IDs refer to the caller's mesh.

    face_cutout (optional, 2026-12-14 case): per face, the share of texture samples under the face whose diffuse
    alpha is < 0.5 (-1 = unknown). A real leaf card maps onto see-through texture; a thin MODELLED part of an
    alpha-tested mesh maps onto opaque texture. When known, cards need visible cut-out (see _card_cutout_ok).

    Weld positions for connectivity only, so NIF UV and hard-normal seams
    don't look like openings. Thickness is RMS distance from the fitted plane
    divided by RMS in-plane width (the narrower in-plane axis).
    """
    points = np.asarray(points, dtype=float).reshape(-1, 3)
    low, high = (points.min(axis=0), points.max(axis=0)) if len(points) else (np.zeros(3), np.zeros(3))
    extent = float(np.linalg.norm(high - low))
    height = high[2] - low[2]
    relative_z = (points[:, 2] - low[2]) / max(height, 1e-12)
    root = np.flatnonzero(relative_z <= .15)
    canopy = np.flatnonzero(relative_z >= .60)
    root_center = points[root].mean(axis=0) if len(root) else low
    profile = tuple(int(n) for n in np.histogram(relative_z, bins=10, range=(0, 1))[0])

    # Quantize around the mesh, independent of scene origin and unit scale.
    _, welded = np.unique(np.rint((points - low) / max(extent * 1e-6, 1e-12)),
                          axis=0, return_inverse=True)
    welded = welded.ravel()
    flags = [material_flags.get(i, (False, False)) for i in material_indices]
    edges = {}
    face_keys = []
    areas = []
    normals = []
    for fi, face in enumerate(faces):
        ring = list(welded[list(face)])
        face_keys.append(tuple(sorted(ring)))
        for a, b in zip(ring, ring[1:] + ring[:1]):
            if a != b:
                edges.setdefault((min(a, b), max(a, b)), set()).add(fi)
        p = points[list(face)]
        cross = np.cross(p[1:-1] - p[0], p[2:] - p[0])
        areas.append(float(np.linalg.norm(cross, axis=1).sum()) * .5)
        normal = cross.sum(axis=0)
        normals.append(normal / max(float(np.linalg.norm(normal)), 1e-24))

    repeated = Counter(face_keys)
    areas = [area / repeated[key] for key, area in zip(face_keys, areas)]
    adjacent = [[] for _ in faces]
    planar = [[] for _ in faces]
    edge_lists = [[] for _ in faces]
    for owners in edges.values():
        for fi in owners:
            edge_lists[fi].append(owners)
            # More than two incident faces can be intersecting cards or
            # non-manifold geometry. Don't join every sheet at an intersection.
            if len(owners) == 2:
                other = next(i for i in owners if i != fi)
                adjacent[fi].append(other)
            for other in owners:
                if other > fi and flags[fi] == flags[other] and abs(normals[fi] @ normals[other]) >= .88:
                    planar[fi].append(other)
                    planar[other].append(fi)

    def measure(group):
        group_set = set(group)
        vertex_ids = sorted({v for f in group for v in faces[f]})
        p = points[vertex_ids]
        # Ignore coincident copies when fitting a plane across a UV seam.
        _, unique = np.unique(welded[vertex_ids], return_index=True)
        p = p[unique]
        centered = p - p.mean(axis=0)
        eig = np.linalg.eigvalsh(centered.T @ centered)
        thickness = sqrt(max(0.0, eig[0]) / max(float(eig[1]), 1e-30))
        edge_uses = [len({face_keys[i] for i in owners if i in group_set})
                     for f in group for owners in edge_lists[f]]
        open_fraction = edge_uses.count(1) / max(1, len(edge_uses))
        alpha = all(flags[f][0] for f in group)
        two_sided = all(flags[f][1] for f in group)
        return Patch(tuple(sorted(group)), tuple(vertex_ids), sum(areas[f] for f in group),
                     thickness, open_fraction, alpha, two_sided)

    def is_sheet(patch):
        return (patch.area > extent * extent * 1e-12 and patch.open_edge_fraction >= .045
                and patch.thickness_ratio <= .16)

    cut = None if face_cutout is None else np.asarray(face_cutout, dtype=float)

    def _card_cutout_ok(patch):
        # Case 2026-12-14 (GSFungus05, GSBush04 read as cards): only when the texture was sampled. Unknown -> old rule.
        if cut is None or len(cut) != len(faces):
            return True
        if len(patch.faces) < 12:      # v2: a small alpha quad/strip is a card by definition (vanilla corn, 2 faces)
            return True
        known = [cut[f] for f in patch.faces if cut[f] >= 0]
        if len(known) < max(1, len(patch.faces) // 2):
            return True
        return float(np.mean(known)) >= .06

    def is_card(patch):
        # Folded vanilla cards are commonly built with 2–25 triangles and
        # retain a substantial exposed rim even when one plane fits poorly.
        # v3 2026-12-14: up to 25 faces, or up to 40 when fairly flat (vanilla Maple canopy sheets: 38 faces, thickness
        # ~0.18). Rounder 36-39 face pieces (GSFungus05 shells, thickness 0.24-0.50) are modelled body, not cards.
        folded = (patch.two_sided and (len(patch.faces) <= 25 or (len(patch.faces) <= 40 and patch.thickness_ratio <= .22))
                  and patch.open_edge_fraction >= .105 and patch.thickness_ratio <= .53)
        # v2 (Hubflower01 bloom: 8 folded faces, 81% see-through texture): small two-sided pieces that are mostly
        # cut-out in their texture are foliage cards even when not flat.
        see_through = (cut is not None and len(cut) == len(faces) and patch.two_sided and len(patch.faces) <= 40
                       and patch.open_edge_fraction >= .25          # open foliage, not a closed fungus bump
                       and float(np.mean([max(cut[f], 0) for f in patch.faces])) >= .5)
        return patch.alpha_tested and ((is_sheet(patch) or folded) and _card_cutout_ok(patch) or see_through)

    components = tuple(measure(group) for group in _groups(adjacent))
    cards = [p for p in components if is_card(p)]
    card_ids = {f for p in cards for f in p.faces}
    # Recover angled/crossed card pieces from an open alpha surface. Require
    # a genuinely exposed edge, as closed alpha-tested bodies also contain
    # neighbouring planar strips.
    open_alpha = {f for p in components if p.open_edge_fraction >= .10 and p.thickness_ratio <= .53
                  for f in p.faces if flags[f][0] and f not in card_ids}
    for group in _groups(planar):
        if not all(f in open_alpha for f in group):
            continue
        p = measure(group)
        exposed = sum(len(owners) == 1 for f in group for owners in edge_lists[f])
        if is_sheet(p) and exposed >= max(2, .18 * sum(len(faces[f]) for f in group)):
            cards.append(p)
            card_ids.update(group)

    thin_ids = {f for p in components if is_sheet(p) for f in p.faces} - card_ids
    body_ids = {f for p in components if not is_sheet(p) and
                (p.open_edge_fraction < .10 or p.thickness_ratio >= .32)
                for f in p.faces} - card_ids
    # Case 2026-12-14 (FungusBrain, WastelandFungusStalk read as MIXED): open curved OPAQUE surfaces (mushroom caps
    # without a bottom, modelled lobes) are 3D body, not leftovers. Alpha-tested leftovers count only when their
    # texture under them is known to be opaque.
    leftover = {f for p in components if not is_sheet(p) for f in p.faces} - card_ids - body_ids
    def _opaque(f):
        if not flags[f][0]:
            return True
        return cut is not None and len(cut) == len(faces) and 0 <= cut[f] < .02
    body_ids = body_ids | {f for f in leftover if _opaque(f)}
    total = max(sum(areas), 1e-30)
    card_share = sum(areas[f] for f in card_ids) / total
    thin_share = sum(areas[f] for f in thin_ids) / total
    body_share = sum(areas[f] for f in body_ids) / total
    substantial_body = sum(p.area for p in components if p.open_edge_fraction < .055
                           and p.thickness_ratio > .32 and len(p.faces) >= 32) / total
    # Case 2026-12-14 (TreeMapleInstitute01Green read as CARDS_ONLY): a trunk is small in AREA but stands tall, so a
    # body spanning >= 30% of the height counts as a real body even below 9% of the area.
    # v2: only closed, rounded, many-faced pieces count as a trunk (a few tall stalk faces on a card plant do not).
    def _span(group):
        z = [points[v][2] for f in group for v in faces[f]]
        return (max(z) - min(z)) / max(height, 1e-12) if z else 0.0
    tall_body = body_share >= .015 and any(
        len(p.faces) >= 24 and p.open_edge_fraction < .10 and p.thickness_ratio > .25 and _span(p.faces) >= .30
        and not set(p.faces) & card_ids for p in components)
    if card_share >= .015 and (body_share >= .09 or substantial_body >= .025 or tall_body) and card_share + body_share >= .80:
        kind, confidence = BodyType.SOLID_WITH_CARDS, min(.98, card_share + body_share)
    elif card_share >= .90 and body_share < .09:
        kind, confidence = BodyType.CARDS_ONLY, card_share
    elif card_share < .015 and body_share >= .82:
        kind, confidence = BodyType.SOLID_3D, body_share
    elif card_share < .015 and thin_share < .90 and body_share >= .30 and body_share + thin_share >= .90 and not any(
            flags[f][0] for f in thin_ids):
        # Case 2026-12-14 (FungusBrain, WastelandFungusStalk): opaque thin lobes/caps around a modelled body.
        kind, confidence = BodyType.SOLID_3D, min(.9, body_share + thin_share)
    elif not card_ids and thin_share >= .90:
        kind, confidence = BodyType.THIN_SHELL, thin_share
    else:
        kind, confidence = BodyType.MIXED, min(.75, max(card_share, body_share, thin_share, .25))
    non_card_vertices = frozenset(v for i, face in enumerate(faces) if i not in card_ids for v in face)
    return Geometry(kind, confidence, components, tuple(cards), frozenset(card_ids),
                    frozenset(body_ids), non_card_vertices, (tuple(low), tuple(high)), tuple(root_center),
                    tuple(root), tuple(canopy), profile, card_share, body_share, thin_share)


def _material_info(obj, details):
    from .bgsm_helpers import _pynifly_alpha_settings, read_bgsm
    from pathlib import Path
    import bpy

    flags = {}
    textures = []
    for i, slot in enumerate(obj.material_slots):
        mat = slot.material
        if mat is None:
            continue
        nif_alpha = _pynifly_alpha_settings(mat)
        blend = getattr(mat, "blend_method", "")
        # Blender 4.2+ reports HASHED for default Dithered materials,
        # including fully opaque ones. Check the actual shader in that case.
        alpha_mode = blend in {"CLIP", "BLEND"} or (
            blend == "HASHED" and not hasattr(mat, "surface_render_method"))
        alpha = bool(nif_alpha and (nif_alpha[0] or nif_alpha[2])) or alpha_mode
        two_sided = not mat.use_backface_culling
        # Imported material files can carry flags even when texture loading
        # failed or the shader graph was edited by an artist.
        for key in ("fo4_bgsm_path", "BSLSP_Shader_Name"):
            filename = mat.get(key)
            if not isinstance(filename, str):
                continue
            path = Path(bpy.path.abspath(filename))
            if path.suffix.lower() != ".bgsm" or not path.is_file():
                continue
            try:
                bgsm = read_bgsm(path.read_bytes())
            except (ValueError, OSError):
                continue
            alpha |= bgsm.alpha_test or bgsm.alpha_blend_enabled
            two_sided |= bgsm.two_sided
            break
        nodes = mat.node_tree.nodes if mat.use_nodes and mat.node_tree else ()
        for node in nodes:
            if node.type == "BSDF_PRINCIPLED":
                socket = node.inputs["Alpha"]
                alpha |= socket.is_linked or socket.default_value < .999
            if details and node.type == "TEX_IMAGE" and node.image:
                img = node.image
                size = tuple(img.size)
                available = (all(size) or bool(img.packed_file)
                             or bool(img.filepath and Path(bpy.path.abspath(img.filepath)).is_file()))
                has_alpha = (img.channels == 4 and img.alpha_mode != "NONE") if all(size) else None
                textures.append((i, Texture(mat.name, node.label or node.name, img.name,
                                             size, has_alpha, bool(available))))
        flags[i] = (alpha, two_sided)
    return flags, textures


def _inspect_uv(obj, texture_info, unit_factor):
    import bmesh
    from .fo4_uv_kit import uv_islands, _raster_overlap

    mesh = obj.data
    layer = mesh.uv_layers.active
    if layer is None or not len(mesh.polygons):
        return None
    bm = bmesh.new()
    try:
        bm.from_mesh(mesh)
        uv = bm.loops.layers.uv.get(layer.name)
        islands = uv_islands(bm, bm.faces, uv)
        tiny = sum(len(island) <= 3 for island in islands)
    finally:
        bm.free()
    mesh.calc_loop_triangles()
    scaled_area = uv_area = flip_area = world_area = 0.0
    uv_by_material = {}
    image_pixels = {}
    for slot, image in texture_info:
        if all(image.size):
            role = (image.slot + " " + image.image).lower()
            diffuse = any(hint in role for hint in ("diffuse", "base color", "albedo", "_d."))
            if diffuse or slot not in image_pixels:
                image_pixels[slot] = image.size[0] * image.size[1]
    for tri in mesh.loop_triangles:
        mat = mesh.polygons[tri.polygon_index].material_index
        a, b, c = (layer.data[i].uv for i in tri.loops)
        signed = ((b.x - a.x) * (c.y - a.y) - (b.y - a.y) * (c.x - a.x)) * .5
        uv_area += abs(signed)
        if signed < 0:
            flip_area -= signed
        uv_by_material.setdefault(mat, []).append((a, b, c))
        if mat in image_pixels:
            x, y, z = (obj.matrix_world @ mesh.vertices[i].co for i in tri.vertices)
            world_area += (y - x).cross(z - x).length * .5
            scaled_area += abs(signed) * image_pixels[mat]
    tiling = any(uv < -.005 or uv > 1.005 for loop in layer.data for uv in loop.uv)
    # Raster coverage is per material/tile. Intentional tiling has no single
    # atlas overlap percentage, so that measurement is omitted for it.
    overlap = None
    if not tiling:
        counts = sum(len(t) for t in uv_by_material.values())
        overlap = 100 * sum(len(t) * _raster_overlap(t, res=128)
                            for t in uv_by_material.values()) / max(1, counts)
    shattered = len(islands) >= 30 and tiny >= .60 * len(islands) and len(islands) >= .15 * len(mesh.polygons)
    density = sqrt(scaled_area / world_area) / unit_factor if world_area and unit_factor else None
    return UVReport(len(islands), "Tiling" if tiling else "0–1 atlas", shattered,
                    100 * flip_area / max(uv_area, 1e-30), overlap, density)


def _face_cutout(obj, flags):
    """Per polygon: share of 5 diffuse-alpha samples (UV centroid + corners pulled 25% in) below 0.5, for
    alpha-tested materials only; -1 = unknown. Images are sampled from a 512 px copy. Case 2026-12-14."""
    import bpy
    try:
        mesh = obj.data
        layer = mesh.uv_layers.active
        if layer is None or not any(a for a, _ in flags.values()):
            return None
        small = {}
        for i, slot in enumerate(obj.material_slots):
            mat = slot.material
            if mat is None or not flags.get(i, (False, False))[0] or not (mat.use_nodes and mat.node_tree):
                continue
            imgs = [n.image for n in mat.node_tree.nodes if n.type == "TEX_IMAGE" and n.image and all(n.image.size)]
            pick = next((im for im in imgs if any(h in (im.name + " " + im.filepath).lower()
                                                  for h in ("_d.", "_d ", "diffuse", "albedo", "base"))), imgs[0] if imgs else None)
            if pick is None or pick.channels < 4:
                continue
            tmp = pick.copy()
            try:
                w, h = tmp.size
                if max(w, h) > 512:
                    tmp.scale(512, max(1, 512 * h // w))
                w, h = tmp.size
                px = np.empty(w * h * 4, dtype=np.float32)
                tmp.pixels.foreach_get(px)
                small[i] = px.reshape(h, w, 4)[..., 3]
            finally:
                bpy.data.images.remove(tmp)
        if not small:
            return None
        uv = np.empty(len(layer.data) * 2, dtype=np.float32)
        layer.data.foreach_get("uv", uv)
        uv = uv.reshape(-1, 2)
        out = []
        for poly in mesh.polygons:
            a = small.get(poly.material_index)
            if a is None:
                out.append(-1.0)
                continue
            pts = uv[poly.loop_start:poly.loop_start + poly.loop_total]
            c = pts.mean(axis=0)
            samp = np.vstack([c, pts[:4] * .75 + c * .25])
            h, w = a.shape
            x = np.clip((np.mod(samp[:, 0], 1.0) * w).astype(int), 0, w - 1)
            y = np.clip((np.mod(samp[:, 1], 1.0) * h).astype(int), 0, h - 1)
            out.append(float((a[y, x] < .5).mean()))
        return out
    except Exception as exc:          # never block the inspector; fall back to the geometry-only rule
        print(f"[mesh_inspector] texture cut-out sampling skipped: {exc}")
        return None


def _ledger(obj, geometry, source, triangles=None):
    try:
        from . import case_ledger
        case_ledger.record(obj, geometry, source=source, triangles=triangles)
    except Exception:
        pass


def inspect_mesh(obj, *, details=True, source="inspector"):
    """Inspect an object-mode mesh in world space. Wind only needs geometry.
    Every run is written to the local case ledger (case_ledger.py, 2026-12-14)."""
    mesh = obj.data
    flags, texture_info = _material_info(obj, details)
    geometry = inspect_geometry([obj.matrix_world @ v.co for v in mesh.vertices],
                                [tuple(p.vertices) for p in mesh.polygons],
                                [p.material_index for p in mesh.polygons], flags,
                                face_cutout=_face_cutout(obj, flags))
    if not details:
        _ledger(obj, geometry, source)
        return geometry
    from .fo4_scale import FO4_UNIT_SCALE_INV
    from .fo4 import FO4_MAX_TRIS_PER_MESH, FO4_MAX_VERTS_PER_MESH

    # Use tagged units for numeric comparison. Raw Blender coordinates alone
    # cannot distinguish a large metre model from a game-unit model.
    metres = bool(obj.get("fo4_scale_applied"))
    raw_nif = bool(obj.get("fo4_source_nif")) and not metres
    scale = "Metres (import tag)" if metres else "Unconfirmed scene units"
    if raw_nif:
        scale = "Unconfirmed NIF scale (no metre tag)"
    mp = FO4_UNIT_SCALE_INV if metres else None
    uv = _inspect_uv(obj, texture_info, mp)
    attributes = tuple(f"{a.name} ({a.domain})" for a in mesh.color_attributes)
    va = mesh.color_attributes.get("VERTEX_ALPHA") or mesh.color_attributes.get("Col")
    alpha_range = None
    if va is not None and len(va.data):
        channel = 0 if va.name == "VERTEX_ALPHA" else 3
        alphas = [entry.color[channel] for entry in va.data]
        alpha_range = min(alphas), max(alphas)
    tris = sum(max(0, p.loop_total - 2) for p in mesh.polygons)
    _ledger(obj, geometry, source, tris)
    return MeshInspection(geometry, uv, tuple(t for _, t in texture_info), attributes,
                          obj.vertex_groups.get("Wind") is not None, alpha_range, scale,
                          tris, len(mesh.vertices),
                          tris > FO4_MAX_TRIS_PER_MESH or len(mesh.vertices) > FO4_MAX_VERTS_PER_MESH)
