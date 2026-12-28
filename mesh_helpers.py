"""
Mesh helper functions for Fallout 4 mod creation
"""

import bpy
import bmesh
import math
from mathutils import Vector
from . import preferences


def recalc_normals_closed_parts(bm):
    """Recalculate outside normals only on CLOSED connected parts of a bmesh.

    Added 2026-12-17 (Billy, GS fungus tree went see-through after Auto-Fix):
    'Recalculate Outside' only works on closed solids. On plants (open bark
    shells, leaf/fungus cards, one-sided flaps) it guessed wrong and turned
    944 of 11,745 faces of GSFungusTree02 inside out. A part whose every edge
    joins exactly two faces is closed and is recalculated as before; open
    parts keep the normals the artist made. On a fully closed mesh the result
    is the same as recalculating everything. Returns (closed, open) counts."""
    bm.faces.ensure_lookup_table()
    seen = set()
    closed = open_ = 0
    for f0 in bm.faces:
        if f0.index in seen:
            continue
        island = []
        stack = [f0]
        seen.add(f0.index)
        while stack:
            f = stack.pop()
            island.append(f)
            for e in f.edges:
                for g in e.link_faces:
                    if g.index not in seen:
                        seen.add(g.index)
                        stack.append(g)
        if all(len(e.link_faces) == 2 for f in island for e in f.edges):
            bmesh.ops.recalc_face_normals(bm, faces=island)
            closed += 1
        else:
            open_ += 1
    return closed, open_


class MeshHelpers:
    """Helper functions for mesh creation and optimization"""

    # collision categories used throughout the add-on
    COLLISION_TYPES = [
        ('NONE', 'None', 'No collision will be generated or exported'),
        ('DEFAULT', 'Default', 'Standard collision mesh'),
        ('ROCK', 'Rock', 'Rough rock-style collision'),
        ('TREE', 'Tree', 'Hollow/branching tree collision'),
        ('BUILDING', 'Building', 'Large static structure collision'),
        ('VEGETATION', 'Vegetation', 'Custom collision for trees/bushes that need a collision footprint (simplified convex hull)'),
        # 12-15 (Billy picked Mushroom expecting a collision): the labels now say NO collision up front.
        ('GRASS', 'Grass (no collision)', 'No collision (thin ground-cover vegetation)'),
        ('MUSHROOM', 'Small Mushroom (no collision)',
         'No collision: small decorative mushroom the player walks through. For a mushroom the player should '
         'bump into, choose Large Mushroom instead, then Generate Collision'),
        ('CREATURE', 'Creature', 'Use Havok tools (capsule/convex)'),
        # 12-15 (Billy: "our mushrooms are at least as tall as a person or a tree"). Vanilla agrees: the Blasted
        # Forest fungal trees (1,197-1,832 units) carry collision (survey of F:\FO4 WORKING FLODER, mushroom_collision_survey.py).
        # Added at the END so the stored index of every older type stays the same.
        ('MUSHROOM_LARGE', 'Large Mushroom (collision)',
         'Person-sized to tree-sized mushroom the player bumps into: collision is built (one hull per stem and cap)'),
    ]
    # default simplification per type (used if caller passes None)
    _TYPE_DEFAULT_RATIOS = {
        'DEFAULT': 0.25,
        'ROCK': 0.5,
        'TREE': 0.2,
        'BUILDING': 0.15,  # less aggressive simplification for structures
        'VEGETATION': 0.1, # very aggressive for organic shapes - produces a simple hull footprint
        'GRASS': 1.0,      # no simplification needed since we skip
        'MUSHROOM': 1.0,
        'MUSHROOM_LARGE': 0.25,
        'CREATURE': 1.0,   # creatures typically use external physics shapes
        'NONE': 1.0
    }

    # automatic sound/weight presets by collision type
    _SOUND_PRESETS = {
        'DEFAULT': 'default_collision',
        'ROCK': 'stone_hit',
        'TREE': 'wood_hit',
        'BUILDING': 'stone_hit',
        'VEGETATION': 'wood_hit',
        'GRASS': 'grass_step',
        'MUSHROOM': 'grass_step',
        'MUSHROOM_LARGE': 'grass_step',
        'CREATURE': 'flesh_hit',
        'NONE': None
    }
    _WEIGHT_PRESETS = {
        'DEFAULT': 'medium',
        'ROCK': 'heavy',
        'TREE': 'medium',
        'BUILDING': 'heavy',
        'VEGETATION': 'light',
        'GRASS': 'light',
        'MUSHROOM': 'light',
        'MUSHROOM_LARGE': 'medium',
        'CREATURE': 'variable',
        'NONE': None
    }

    # Per-type Blender rigid-body physics values that Niftools reads to
    # populate bhkRigidBody.friction and bhkRigidBody.restitution.
    # mass is always 0.0 for FO4 static (PASSIVE) bodies; a non-zero mass on
    # a PASSIVE body confuses Niftools and produces wrong motionSystem flags.
    _TYPE_PHYSICS_PRESETS = {
        'DEFAULT':    {'friction': 0.8, 'restitution': 0.1},
        'ROCK':       {'friction': 0.9, 'restitution': 0.05},
        'TREE':       {'friction': 0.7, 'restitution': 0.2},
        'BUILDING':   {'friction': 0.9, 'restitution': 0.05},
        # VEGETATION: matches FO4 bush/shrub collision feel - low friction so
        # the player slides past naturally, small bounce for organic give.
        'VEGETATION': {'friction': 0.6, 'restitution': 0.15},
        'GRASS':      {'friction': 0.5, 'restitution': 0.05},
        'MUSHROOM':   {'friction': 0.5, 'restitution': 0.1},
        'MUSHROOM_LARGE': {'friction': 0.6, 'restitution': 0.15},
        'CREATURE':   {'friction': 0.5, 'restitution': 0.2},
        'NONE':       {'friction': 0.5, 'restitution': 0.1},
    }

    # Fallout 4 Havok material written into the exported collision, per
    # collision type. These are FO4 MATT material names (Fallout4.esm), not
    # Skyrim's: the earlier map used HEAVY_STONE / HEAVY_WOOD / LIGHT_WOOD,
    # which do not exist in Fallout 4. Each choice follows what vanilla uses
    # most for that kind of mesh (survey of F:\FO4 WORKING FLODER, 2026-11-04):
    # Landscape/Rocks -> Stone (41 of 66), Landscape/Trees -> Wood (106 of 138),
    # Landscape/Plants -> Grass (167 of 203), actors -> Actor* materials.
    # nif_roundtrip._patch_havok_material() writes the ID after export.
    _HAVOK_MATERIAL_BY_TYPE = {
        'DEFAULT':    'Stone',
        'ROCK':       'Stone',
        'TREE':       'Wood',
        'BUILDING':   'Stone',
        'VEGETATION': 'Grass',
        'GRASS':      'Grass',
        'MUSHROOM':   'Organic',
        'MUSHROOM_LARGE': 'Organic',
        'CREATURE':   'ActorSkin',
        'NONE':       'Stone',
    }

    @staticmethod
    def _set_havok_material(collision_obj, collision_type: str) -> None:
        """Record the FO4 Havok material for *collision_obj* (custom property
        ``fo4_havok_material``, read by the exporter). Also sets PyNifly's own
        ``pyn_collshape.bhkMaterial`` when its enum has the same material, so
        PyNifly's native export path agrees."""
        material_name = MeshHelpers._HAVOK_MATERIAL_BY_TYPE.get(collision_type, 'Stone')
        try:
            collision_obj["fo4_havok_material"] = material_name
        except Exception:
            pass
        # PyNifly looks bhkMaterial up in its Skyrim table (KeyError on other
        # names), so pass only the materials both games share with the same ID.
        if material_name.upper() not in MeshHelpers._SHARED_SKYRIM_FO4_MATERIALS:
            return
        if not hasattr(collision_obj, 'pyn_collshape'):
            return
        try:
            collision_obj.pyn_collshape.bhkMaterial = material_name.upper()
        except Exception:
            pass

    _SHARED_SKYRIM_FO4_MATERIALS = frozenset({
        'STONE', 'WOOD', 'GRASS', 'GLASS', 'CLOTH', 'ORGANIC', 'SKIN', 'DIRT'})

    @staticmethod
    def _decimate_ratio_for_limits(collision_obj, limit: int, target: int) -> float:
        """Return a Decimate ratio that pushes BOTH vertex and triangle
        count toward *target*, driven by whichever is further over
        *limit*.

        Confirmed by reading PyNifly's own bhk_autopack.py source directly
        (_build_cm_data_section): FO4's compressed_mesh Havok shape
        hard-asserts BOTH ``nv <= 255`` (vertex count) AND ``nt <= 255``
        (triangle count) independently -- two separate constraints, not
        one. A first fix attempt that only drove vertex count down still
        crashed a real export with "max 255 quads per section (got 464)":
        a well-connected manifold mesh naturally has roughly 2x as many
        triangles as vertices, so landing comfortably under the vertex
        limit does not remotely guarantee landing under the triangle one.
        """
        current_v = len(collision_obj.data.vertices)
        current_t = len(collision_obj.data.polygons)
        ratio_v = target / current_v if current_v > limit else 1.0
        ratio_t = target / current_t if current_t > limit else 1.0
        return max(0.01, min(0.95, min(ratio_v, ratio_t)))

    @staticmethod
    def _enforce_vert_limit(collision_obj, limit: int = 255) -> bool:
        """Decimate *collision_obj* in place until BOTH its vertex count
        and its triangle count are at or below *limit*, verifying after
        each pass rather than trusting a single ratio-based Decimate to
        land under a hard limit.

        A mesh-shape bhkConvexVerticesShape's own real vertex limit is
        256; 255 is used uniformly here as the always-safe value for both
        that and compressed_mesh's own real 255/255 limits (see
        _decimate_ratio_for_limits).

        Blender's Decimate modifier targets an approximate face-reduction
        *ratio*, not an exact vertex/triangle count, and can overshoot the
        target by a handful on a single pass (confirmed empirically: a
        single pass aimed at exactly 255 verts landed at 256) -- so this
        aims comfortably under the limit and loops a bounded number of
        times, verifying the real counts each time, rather than assuming
        one pass was enough.

        Returns True if the mesh still exceeded *limit* after every
        decimation attempt and had to fall back to a sealed convex hull
        (see the "Final safety net" below) -- False if the exact-copy
        shape (openings intact) was kept throughout. Callers that promise
        "no convex hull" (add_custom_collision's whole reason to exist)
        need this to know their promise was silently broken for a given
        mesh, rather than reporting success while quietly handing back a
        sealed hull with every doorway/window closed.
        """
        margin = max(1, limit // 25)  # ~4% headroom absorbs decimate overshoot
        target = max(4, limit - margin)
        _VG_NAME = "_FO4_CollisionBoundaryProtect"
        max_attempts = 6
        # Whether boundary-vertex protection is still worth attempting this
        # call. Starts True; gets permanently switched off the moment it
        # demonstrably isn't working (see the reactive bailout below) --
        # this is NOT the same as "only skip on the last attempt" (an
        # earlier version of this fix did that and had a real regression: a
        # dense organic mesh where 90.6% of vertices are boundary-adjacent
        # left almost nothing decimatable while "protected", so 5 of 6
        # attempts made near-zero progress and the mesh never reached the
        # hard 255 limit at all -- reproducing the exact
        # "pack_compressed_mesh: max 255 verts" export crash this whole
        # function exists to prevent). The hard limit must always win.
        protection_active = True
        for attempt in range(max_attempts):
            v_before = len(collision_obj.data.vertices)
            p_before = len(collision_obj.data.polygons)
            if v_before <= limit and p_before <= limit:
                break
            ratio = MeshHelpers._decimate_ratio_for_limits(collision_obj, limit, target)

            # Protect open-boundary vertices (real openings: doorways,
            # windows, trim cutouts -- any edge with 0 or 1 linked faces)
            # from collapse wherever possible. Plain ratio-based Decimate
            # has no concept of "this edge loop matters" and empirically
            # strips thin boundary detail first -- confirmed directly on a
            # real FO4 window-wall mesh: 79 distinct boundary loops
            # collapsed to 8 with no protection. Direction confirmed
            # empirically too (Blender's vertex-group decimate weighting is
            # not obviously documented which way protects): weight 0.0 +
            # vertex_group_factor=1000 + invert_vertex_group=False fully
            # protected boundary verts in a controlled test (56/56 survived
            # a 0.15-ratio pass vs 18/56 unprotected).
            vg_name = None
            if protection_active and attempt < max_attempts - 1:
                _bm = bmesh.new()
                _bm.from_mesh(collision_obj.data)
                _bm.edges.ensure_lookup_table()
                boundary = {
                    vi for e in _bm.edges if len(e.link_faces) <= 1
                    for vi in (e.verts[0].index, e.verts[1].index)
                }
                _bm.free()
                # If boundary vertices dominate the mesh (dense organic
                # geometry -- bark, foliage -- rather than a few clean
                # openings in mostly-solid architecture), protecting them
                # leaves almost nothing left to decimate. Skip protection
                # up front rather than wasting an attempt discovering that.
                if boundary and len(boundary) < v_before and (len(boundary) / v_before) <= 0.6:
                    vg = (collision_obj.vertex_groups.get(_VG_NAME)
                          or collision_obj.vertex_groups.new(name=_VG_NAME))
                    vg.add(list(boundary), 0.0, 'REPLACE')
                    others = [i for i in range(v_before) if i not in boundary]
                    vg.add(others, 1.0, 'REPLACE')
                    vg_name = _VG_NAME

            trim_mod = collision_obj.modifiers.new(name="Decimate_Limit", type='DECIMATE')
            trim_mod.ratio = ratio
            if vg_name:
                trim_mod.vertex_group = vg_name
                trim_mod.vertex_group_factor = 1000.0
                trim_mod.invert_vertex_group = False
            bpy.ops.object.select_all(action='DESELECT')
            collision_obj.select_set(True)
            bpy.context.view_layer.objects.active = collision_obj
            bpy.ops.object.modifier_apply(modifier="Decimate_Limit")
            bm = bmesh.new()
            bm.from_mesh(collision_obj.data)
            bmesh.ops.remove_doubles(bm, verts=bm.verts, dist=0.001)
            bmesh.ops.triangulate(bm, faces=bm.faces[:])
            bm.to_mesh(collision_obj.data)
            bm.free()
            collision_obj.data.update()

            # Reactive bailout: a protected pass that barely reduced the
            # count while still over the limit means protection is starving
            # this mesh of convergence. Disable it for every remaining
            # attempt (not just this one) so there's still real headroom
            # left to actually reach the hard limit.
            if vg_name and (len(collision_obj.data.vertices) > limit
                             or len(collision_obj.data.polygons) > limit):
                reduction = 1.0 - (len(collision_obj.data.vertices) / v_before if v_before else 1.0)
                if reduction < 0.15:
                    protection_active = False

        # Collision meshes carry no vertex groups -- purely physics (see the
        # matching cleanup in add_custom_collision).
        if _VG_NAME in collision_obj.vertex_groups:
            collision_obj.vertex_groups.remove(collision_obj.vertex_groups[_VG_NAME])

        # Final safety net: some meshes -- deeply fragmented ones especially,
        # e.g. foliage built from thousands of disconnected leaf-card/bark
        # islands -- can never reach the hard limit via ratio-based Decimate
        # at all, protected or not. Collapse can simplify within a connected
        # island but can't delete a whole island outright, so the real floor
        # is set by how many separate islands exist, not by triangle
        # density. Confirmed on a real 18785-vert asset: decimation reduced
        # triangles to 88 (well under the limit) but stalled at 4651 verts
        # across every further attempt with zero progress -- this is
        # unrelated to (and predates) the boundary-protection logic above,
        # reproduced identically with protection fully disabled. Rather than
        # leave a mesh that guarantees a crash at export
        # (pack_compressed_mesh's hard assert), fall back to a convex hull
        # of whatever geometry remains -- loses exact-shape fidelity for
        # this pathological case specifically, but an exported hull beats
        # an exact copy that can't export at all.
        if len(collision_obj.data.vertices) > limit or len(collision_obj.data.polygons) > limit:
            MeshHelpers._enforce_vert_limit_hull(collision_obj, limit=limit)
            return True
        return False

    @staticmethod
    def _enforce_vert_limit_hull(collision_obj, limit: int = 255) -> None:
        """Same verified-iterative approach as _enforce_vert_limit, but for
        the convex-hull collision path (add_collision_mesh /
        collision_from_lod_mesh) -- decimating a hull's points and then
        NOT rebuilding the hull can leave a non-convex/non-manifold shape,
        so each pass rebuilds the hull from the decimated point set rather
        than just triangulating in place."""
        margin = max(1, limit // 25)
        target = max(4, limit - margin)
        for _ in range(5):
            current = len(collision_obj.data.vertices)
            if current <= limit:
                return
            ratio = max(0.01, min(0.95, target / current))
            trim_mod = collision_obj.modifiers.new(name="Decimate_Limit", type='DECIMATE')
            trim_mod.ratio = ratio
            bpy.ops.object.select_all(action='DESELECT')
            collision_obj.select_set(True)
            bpy.context.view_layer.objects.active = collision_obj
            bpy.ops.object.modifier_apply(modifier="Decimate_Limit")
            bm = bmesh.new()
            bm.from_mesh(collision_obj.data)
            bmesh.ops.remove_doubles(bm, verts=bm.verts, dist=0.001)
            bm.verts.ensure_lookup_table()
            hull = bmesh.ops.convex_hull(bm, input=bm.verts)
            # geom_interior and geom_unused are not guaranteed disjoint --
            # confirmed via a real crash report ("geom: found the same
            # (BMVert/BMEdge/BMFace) used multiple times") once an element
            # showed up in both. dict.fromkeys() de-dupes while preserving
            # order (BMesh elements are hashable by identity) before the
            # BMVert filter, so bmesh.ops.delete never sees a repeat.
            to_del = list(dict.fromkeys(
                hull.get('geom_interior', []) + hull.get('geom_unused', [])))
            v_del = [g for g in to_del if isinstance(g, bmesh.types.BMVert)]
            if v_del:
                bmesh.ops.delete(bm, geom=v_del, context='VERTS')
            bmesh.ops.triangulate(bm, faces=bm.faces[:])
            bmesh.ops.recalc_face_normals(bm, faces=bm.faces[:])
            bm.normal_update()
            bm.to_mesh(collision_obj.data)
            bm.free()
            collision_obj.data.update()

    @staticmethod
    def infer_collision_type(obj):
        """Guess an appropriate collision type based on the object name.

        This simple heuristic is used to prefill dialogs so that rocks get rock
        collision, trees get tree collision, and small plant meshes skip it.
        """
        if not obj or obj.type != 'MESH':
            return 'DEFAULT'
        name = obj.name.lower()
        if any(w in name for w in ['rock', 'stone', 'boulder']):
            return 'ROCK'
        if any(w in name for w in ['tree', 'trunk', 'branch']):
            return 'TREE'
        if any(w in name for w in ['house', 'building', 'wall', 'door']):
            return 'BUILDING'
        if any(w in name for w in ['bush', 'shrub', 'foliage', 'plant', 'vegeta']):
            return 'VEGETATION'
        if any(w in name for w in ['grass', 'blade', 'fern']):
            return 'GRASS'
        if 'mushroom' in name:
            # 12-15: a mushroom at least waist-high (64 units) is one the player bumps into -> collision.
            try:
                if max(obj.dimensions) >= 64.0:
                    return 'MUSHROOM_LARGE'
            except Exception:
                pass
            return 'MUSHROOM'
        if any(w in name for w in ['npc', 'creature', 'beast', 'character']):
            return 'CREATURE'
        return 'DEFAULT'

    @staticmethod
    def resolve_collision_type(value, fallback='DEFAULT'):
        """Return a valid COLLISION_TYPES string identifier for *value*.

        Blender can return integer indices instead of string identifiers when
        reading custom properties via ``obj.get()``.  This helper converts an
        integer index to the corresponding identifier and validates string
        values against the known identifiers.  If the value cannot be mapped,
        *fallback* is returned.
        """
        valid_ids = {t[0] for t in MeshHelpers.COLLISION_TYPES}
        if isinstance(value, int):
            types = MeshHelpers.COLLISION_TYPES
            if 0 <= value < len(types):
                return types[value][0]
            return fallback
        if isinstance(value, str) and value in valid_ids:
            return value
        return fallback

    @staticmethod
    def create_base_mesh(mesh_type='CUBE'):
        """Create a base mesh optimized for Fallout 4"""
        bpy.ops.mesh.primitive_cube_add(size=2, location=(0, 0, 0))
        obj = bpy.context.active_object
        obj.name = "FO4_Mesh"
        
        # Apply scale
        bpy.ops.object.transform_apply(location=False, rotation=False, scale=True)
        
        # Add UV map
        if not obj.data.uv_layers:
            obj.data.uv_layers.new(name="UVMap")
        
        return obj
    
    @staticmethod
    def solidify_flat_faces(obj, thickness=0.02, fill_rim=True,
                             use_even_offset=True, flatness_threshold=0.7):
        """Detect flat card/plane islands in a mixed mesh and solidify only those.

        Uses area-weighted face-normal vector sum per connected island:
        - Magnitude near 1.0 → all normals agree → flat card → solidify
        - Magnitude near 0.0 → normals cancel  → 3D volume  → skip

        Separation/modifier/rejoin is used so rim UV mapping and even-thickness
        work correctly (bmesh.ops.solidify lacks those features).

        Returns (flat_island_count, flat_face_count).
        """
        from mathutils import Vector

        # ── Step 1: classify connected islands ────────────────────────────────
        bm = bmesh.new()
        bm.from_mesh(obj.data)
        bm.normal_update()
        bm.faces.ensure_lookup_table()

        visited = set()
        flat_indices = set()
        flat_island_count = 0

        for seed in bm.faces:
            if seed.index in visited:
                continue
            # BFS flood-fill by edge adjacency
            island, island_idx = [], set()
            queue = [seed]
            while queue:
                f = queue.pop()
                if f.index in island_idx:
                    continue
                island_idx.add(f.index)
                island.append(f)
                for e in f.edges:
                    for lf in e.link_faces:
                        if lf.index not in island_idx:
                            queue.append(lf)
            visited.update(island_idx)

            # Area-weighted normal vector sum magnitude
            total_area = 0.0
            wsum = Vector()
            for f in island:
                a = f.calc_area()
                total_area += a
                wsum += f.normal * a

            if total_area > 1e-8 and (wsum.length / total_area) >= flatness_threshold:
                flat_indices.update(island_idx)
                flat_island_count += 1

        bm.free()

        if not flat_indices:
            return 0, 0

        flat_face_count = len(flat_indices)

        # ── Step 2: select flat faces and separate into temp object ───────────
        ctx_obj = bpy.context.view_layer.objects.active
        bpy.context.view_layer.objects.active = obj

        bpy.ops.object.mode_set(mode='EDIT')
        bpy.ops.mesh.select_all(action='DESELECT')

        bm_edit = bmesh.from_edit_mesh(obj.data)
        bm_edit.faces.ensure_lookup_table()
        for f in bm_edit.faces:
            f.select = (f.index in flat_indices)
        bmesh.update_edit_mesh(obj.data)

        bpy.ops.mesh.separate(type='SELECTED')
        bpy.ops.object.mode_set(mode='OBJECT')

        # After separate: obj is active (remaining geometry), new obj is selected
        flat_obj = next(
            (o for o in bpy.context.selected_objects if o is not obj), None
        )
        if flat_obj is None:
            return 0, 0

        # ── Step 3: apply Solidify modifier on the flat-faces object ─────────
        bpy.ops.object.select_all(action='DESELECT')
        flat_obj.select_set(True)
        bpy.context.view_layer.objects.active = flat_obj

        if flat_obj.data.users > 1:
            flat_obj.data = flat_obj.data.copy()

        mod = flat_obj.modifiers.new(name="FO4_Solidify", type='SOLIDIFY')
        mod.thickness = thickness
        mod.offset = 0.0          # grow from centre both ways
        mod.use_even_offset = use_even_offset
        mod.use_rim = fill_rim
        mod.use_rim_only = False
        mod.use_flip_normals = False
        if fill_rim:
            # Tag rim faces as material slot 1 so we can find and fix their UVs
            mod.material_offset_rim = 1

        try:
            bpy.ops.object.modifier_apply(modifier=mod.name)
        except Exception as e:
            try:
                flat_obj.modifiers.remove(mod)
            except Exception:
                pass
            # Rejoin without solidify so we don't lose geometry
            obj.select_set(True)
            bpy.context.view_layer.objects.active = obj
            bpy.ops.object.join()
            raise RuntimeError(f"Solidify modifier failed: {e}")

        # ── Fix rim face UVs ──────────────────────────────────────────────────
        # Rim faces inherit UVs that stretch from the front boundary edge to the
        # back boundary edge, producing striped texture artifacts. Collapse each
        # rim face's UV to its own centroid so it samples one consistent colour
        # from the texture at the leaf boundary instead.
        if fill_rim:
            from mathutils import Vector as _Vec
            bm_rim = bmesh.new()
            bm_rim.from_mesh(flat_obj.data)
            bm_rim.faces.ensure_lookup_table()
            uv_layer = bm_rim.loops.layers.uv.active
            if uv_layer:
                for f in bm_rim.faces:
                    if f.material_index == 1:       # rim face tagged by modifier
                        uvs = [loop[uv_layer].uv.copy() for loop in f.loops]
                        centroid = sum(uvs, _Vec((0.0, 0.0))) / len(uvs)
                        for loop in f.loops:
                            loop[uv_layer].uv = centroid.copy()
                        f.material_index = 0        # reset so slot unification works
            bm_rim.to_mesh(flat_obj.data)
            flat_obj.data.update()
            bm_rim.free()

        # Recalculate normals on the solidified piece
        bpy.ops.object.mode_set(mode='EDIT')
        bpy.ops.mesh.normals_make_consistent(inside=False)
        bpy.ops.object.mode_set(mode='OBJECT')

        # ── Step 4: rejoin back into original object ──────────────────────────
        obj.select_set(True)
        flat_obj.select_set(True)
        bpy.context.view_layer.objects.active = obj
        bpy.ops.object.join()

        # Restore previous active object context
        if ctx_obj:
            try:
                bpy.context.view_layer.objects.active = ctx_obj
            except Exception:
                pass

        return flat_island_count, flat_face_count

    @staticmethod
    def unify_material_slots(obj):
        """Merge the material slots a join left behind that add nothing.

        After joining meshes, faces from an empty slot, from a material with no
        texture, or from a material showing exactly the same texture files as
        the best-textured slot are moved onto that slot, and those slots are
        removed.  A slot whose material has textures of its own (a leaf card
        joined to a trunk, say) keeps its faces and its material.  This used to
        put every face on one material and delete all the others, which took
        those textures off the mesh.

        Returns the number of slots removed.
        """
        if not obj or obj.type != 'MESH' or len(obj.material_slots) <= 1:
            return 0  # nothing to do

        def _texture_files(mat):
            if not (mat and mat.use_nodes and mat.node_tree):
                return frozenset()
            return frozenset(
                bpy.path.abspath(n.image.filepath or n.image.name).lower()
                for n in mat.node_tree.nodes
                if n.type == 'TEX_IMAGE' and n.image is not None
            )

        files = [_texture_files(s.material) for s in obj.material_slots]
        best_idx = max(range(len(files)), key=lambda i: len(files[i]))
        best_mat = obj.material_slots[best_idx].material
        merge = {
            i for i, slot in enumerate(obj.material_slots)
            if i != best_idx and (slot.material is None or slot.material == best_mat
                                  or not files[i] or files[i] == files[best_idx])
        }
        if not merge:
            return 0

        was_edit = (obj.mode == 'EDIT')
        if was_edit:
            bpy.ops.object.mode_set(mode='OBJECT')
        for poly in obj.data.polygons:
            if poly.material_index in merge:
                poly.material_index = best_idx

        # Highest index first, so the indices still to remove stay valid.
        removed = 0
        for i in sorted(merge, reverse=True):
            obj.active_material_index = i
            bpy.ops.object.material_slot_remove()
            removed += 1
        if was_edit:
            bpy.ops.object.mode_set(mode='EDIT')

        return removed

    @staticmethod
    def optimize_mesh(obj, limited_dissolve=False, dissolve_angle_deg=1.0,
                       target_faces=0):
        """Optimize mesh for Fallout 4.

        Parameters
        ----------
        limited_dissolve : bool
            Remove edges between near-coplanar faces without moving vertices.
        dissolve_angle_deg : float
            Angle threshold for Limited Dissolve (degrees).
        target_faces : int
            If > 0, apply a Decimate modifier after dissolving to hit this
            approximate face count.  UV seams are locked as boundaries first
            so the texture layout doesn't distort.  0 = no target, skip.
        """
        if obj.type != 'MESH':
            return False, "Object is not a mesh"

        prefs = preferences.get_preferences()
        apply_trans = prefs.optimize_apply_transforms if prefs else True
        threshold = prefs.optimize_remove_doubles_threshold if prefs else 0.0001
        preserve_uvs = prefs.optimize_preserve_uvs if prefs else True

        if bpy.context.mode != 'OBJECT':
            bpy.ops.object.mode_set(mode='OBJECT')
        bpy.context.view_layer.objects.active = obj
        obj.select_set(True)
        if apply_trans:
            bpy.ops.object.transform_apply(location=False, rotation=True, scale=True)

        import math
        me = obj.data
        bm = bmesh.new()
        bm.from_mesh(me)

        before_faces = len(bm.faces)

        # Merge nearby vertices (UV-aware to avoid seam collapse on Blender versions that support use_uvs)
        uv_layer = bm.loops.layers.uv.active
        remove_kwargs = {'verts': bm.verts, 'dist': threshold}
        if preserve_uvs and uv_layer is not None and "use_uvs=" in (getattr(bmesh.ops.remove_doubles, "__doc__", "") or ""):
            remove_kwargs['use_uvs'] = True
        bmesh.ops.remove_doubles(bm, **remove_kwargs)

        # Limited Dissolve — collapses coplanar interior edges with zero vertex
        # movement.  Silhouette and UV boundaries are untouched.
        dissolved = 0
        if limited_dissolve:
            angle_rad = math.radians(max(0.01, dissolve_angle_deg))
            bmesh.ops.dissolve_limit(
                bm,
                angle_limit=angle_rad,
                verts=bm.verts[:],
                edges=bm.edges[:],
            )
            dissolved = before_faces - len(bm.faces)

        bm.normal_update()
        bm.to_mesh(me)
        bm.free()
        me.update()

        after_dissolve = len(me.polygons)

        # ── Smart Reduce to target face count ────────────────────────────────
        # Uses Blender's Decimate modifier (quadric edge collapse) which scores
        # each edge collapse by visual error and collapses the cheapest first.
        # UV seam edges are marked as sharp boundaries before decimation so the
        # texture mapping is preserved — the silhouette and UV layout survive,
        # only interior polygon detail is removed.
        decimated_to = after_dissolve
        if target_faces > 0 and after_dissolve > target_faces:
            ratio = max(0.01, min(0.999, target_faces / after_dissolve))

            # Mark UV seam edges as sharp so the decimator treats them as
            # hard boundaries and won't collapse across them.
            bpy.ops.object.mode_set(mode='EDIT')
            bpy.ops.mesh.select_all(action='SELECT')
            bpy.ops.uv.seams_from_islands()   # auto-detect UV island borders
            bpy.ops.object.mode_set(mode='OBJECT')

            # Use seam edges as UV split boundaries for the decimate modifier
            # by temporarily marking them as sharp.
            seam_edges_were_sharp = {}
            for edge in me.edges:
                seam_edges_were_sharp[edge.index] = edge.use_edge_sharp
                if edge.use_seam:
                    edge.use_edge_sharp = True

            dec = obj.modifiers.new(name="_fo4_decimate", type='DECIMATE')
            dec.decimate_type = 'COLLAPSE'
            dec.ratio = ratio
            dec.use_collapse_triangulate = True
            dec.use_symmetry = False

            try:
                bpy.ops.object.modifier_apply(modifier=dec.name)
                decimated_to = len(obj.data.polygons)
            except Exception as exc:
                print(f"[FO4Optimize] Decimate apply failed: {exc}")
                try:
                    obj.modifiers.remove(dec)
                except Exception:
                    pass

            # Restore sharp-edge state
            for edge in obj.data.edges:
                if edge.index in seam_edges_were_sharp:
                    edge.use_edge_sharp = seam_edges_were_sharp[edge.index]

        # Final triangulate (FO4 BSTriShape requires all-tris).
        # BEAUTY ngon method avoids the spiky fan-triangulation that the default
        # produces after Limited Dissolve creates large n-gons.
        bm2 = bmesh.new()
        bm2.from_mesh(obj.data)
        bmesh.ops.triangulate(
            bm2,
            faces=bm2.faces[:],
            quad_method='BEAUTY',
            ngon_method='BEAUTY',
        )
        bm2.to_mesh(obj.data)
        bm2.free()

        after_faces = len(obj.data.polygons)

        parts = [f"Optimized: {before_faces:,} → {after_faces:,} tris"]
        if limited_dissolve and dissolved:
            parts.append(f"dissolved {dissolved:,} coplanar")
        if target_faces > 0 and decimated_to != after_dissolve:
            parts.append(f"decimated to ~{decimated_to:,}")
        return True, "  |  ".join(parts)

    @staticmethod
    def shell_remesh(obj, target_tris, detail=400, skin=1.35):
        """Rebuild *obj* in place as one closed surface: a thin skin grown
        around every face (signed-distance grid, so holes, open tubes and
        loose scraps don't matter), then reduced to ~*target_tris*
        triangles (0 = keep full detail). *detail* = grid cells across the longest side; *skin* =
        skin thickness in cells. Returns False if this Blender lacks the
        grid nodes (added in Blender 5.0) or the result is empty."""
        needed = ('GeometryNodeMeshToSDFGrid', 'GeometryNodeSDFGridOffset', 'GeometryNodeGridToMesh')
        if not all(hasattr(bpy.types, n) for n in needed):
            return False
        size = max(obj.dimensions) / max(1e-9, max(abs(s) for s in obj.scale))
        voxel = max(1e-5, size / float(detail))
        ng = bpy.data.node_groups.new("FO4_ShellRemesh", 'GeometryNodeTree')
        try:
            ng.interface.new_socket("Geometry", in_out='INPUT', socket_type='NodeSocketGeometry')
            ng.interface.new_socket("Geometry", in_out='OUTPUT', socket_type='NodeSocketGeometry')
            gi = ng.nodes.new('NodeGroupInput')
            go = ng.nodes.new('NodeGroupOutput')
            sdf = ng.nodes.new('GeometryNodeMeshToSDFGrid')
            off = ng.nodes.new('GeometryNodeSDFGridOffset')
            g2m = ng.nodes.new('GeometryNodeGridToMesh')
            sdf.inputs['Voxel Size'].default_value = voxel
            sdf.inputs['Band Width'].default_value = 6
            off.inputs['Distance'].default_value = voxel * skin
            g2m.inputs['Threshold'].default_value = 0.0
            ng.links.new(gi.outputs[0], sdf.inputs['Mesh'])
            ng.links.new(sdf.outputs[0], off.inputs['Grid'])
            ng.links.new(off.outputs[0], g2m.inputs['Grid'])
            ng.links.new(g2m.outputs[0], go.inputs[0])
            mod = obj.modifiers.new("FO4_ShellRemesh", 'NODES')
            mod.node_group = ng
            with bpy.context.temp_override(object=obj, active_object=obj, selected_editable_objects=[obj]):
                bpy.ops.object.modifier_apply(modifier=mod.name)
        except Exception as exc:
            print(f"[FO4 Retopo] shell remesh failed: {exc}")
            return False
        finally:
            bpy.data.node_groups.remove(ng)
        faces = len(obj.data.polygons)
        if not faces:
            return False
        tris = sum(len(p.vertices) - 2 for p in obj.data.polygons)
        if target_tris and tris > target_tris:
            dec = obj.modifiers.new("FO4_ShellDecimate", 'DECIMATE')
            # Decimate's ratio applies to the grid mesh's quads (2 triangles each)
            dec.ratio = max(0.0001, target_tris / float(2 * len(obj.data.polygons)))
            with bpy.context.temp_override(object=obj, active_object=obj, selected_editable_objects=[obj]):
                bpy.ops.object.modifier_apply(modifier=dec.name)
        return len(obj.data.polygons) > 0

    @staticmethod
    def quadriflow_retopo(obj, target_faces, preserve_boundary=True, use_curvature=True):
        """Retopologize *obj* in place to ~target_faces quads via QuadriFlow.

        Falls back to a Voxel Remesh modifier, then Decimate, if QuadriFlow
        fails (common on non-manifold/self-intersecting AI-generated meshes).
        Does NOT touch UVs — the caller must re-unwrap afterwards, since
        remesh invalidates any existing UV layout.

        Precondition: ``bpy.context.view_layer.objects.active is obj``
        (required by ``bpy.ops.object.quadriflow_remesh``).
        """
        target_faces = max(10, int(target_faces))
        remesh_ok = False
        _from_skin = False
        original_face_count = len(obj.data.polygons)
        # Backup the pristine input so a catastrophically bad attempt (see
        # below) can be rolled back and retried with the next fallback
        # method, instead of leaving the object stuck with broken topology.
        original_data = obj.data.copy()

        def _restore_original():
            obj.data = original_data.copy()

        # A result is only "accepted" if it's in the right ballpark -- both
        # QuadriFlow and Voxel Remesh have been observed to badly MISS
        # target_faces in either direction: overshooting 10x-100x on small
        # simple meshes (handled by the clamp below), but also -- on
        # extremely dense/non-manifold "triangle soup" input, e.g. a 1.4M-tri
        # AI-generated (Meshy) mesh -- catastrophically UNDERSHOOTING down to
        # a few dozen degenerate faces instead of the requested thousands.
        # That's not a "slightly off" budget, it's a broken retopo; don't
        # accept it silently, roll back and fall through to the next method.
        def _acceptable(actual):
            return actual >= target_faces * 0.25

        # Open or broken surfaces (AI meshes, scans: holes, loose scraps) are
        # rebuilt as one closed skin first. QuadriFlow and a plain voxel
        # remesh both need a real inside: on the GSRoots mesh (425 pieces,
        # 3,327 open edges) the voxel remesh melted the roots into blobs or
        # dropped them, while the skin kept every root (2026-11-05).
        import bmesh as _bm_chk
        _b = _bm_chk.new()
        _b.from_mesh(obj.data)
        _nonman = sum(1 for e in _b.edges if not e.is_manifold)
        _n_edges = len(_b.edges)
        _b.free()
        if _n_edges and _nonman / _n_edges > 0.02:
            # Keep the skin at full detail and let QuadriFlow lay an even quad
            # grid over it (it can, now that the surface is closed); simply
            # decimating the skin left long sliver triangles that no unwrap
            # can flatten well. If QuadriFlow still fails, the fallbacks
            # below start from the skin, not from the broken original.
            # detail 800 (cells ~2.4 mm on a 1.9 m plant): at 400 the skin
            # glued petals that sit closer than ~5 mm together
            if MeshHelpers.shell_remesh(obj, 0, detail=800):
                print(f"[FO4 Retopo] '{obj.name}': open/broken surface ({_nonman} of {_n_edges} edges), "
                      f"rebuilt as a closed skin ({len(obj.data.polygons)} faces)")
                original_data = obj.data.copy()
                _from_skin = True
            else:
                _restore_original()

        # Try QuadriFlow (best quality, needs near-manifold geometry)
        if not remesh_ok:
            # QuadriFlow has no curvature option (its settings: preserve
            # sharp / boundary / attributes, symmetry, smooth normals, mode,
            # target ratio / edge length / faces, mesh area, seed). Passing
            # use_mesh_curvature raised TypeError on every call, so this step
            # never ran and every retopo silently fell through to the coarse
            # voxel remesh below, which fuses thin parts such as petals
            # (found 2026-11-05). use_curvature is kept in the signature for
            # callers but has nothing to map to.
            try:
                # QuadriFlow refuses ("needs to be manifold and have face
                # normals that point in a consistent direction") a closed
                # mesh whose normals are mixed, e.g. a fresh skin remesh.
                import bmesh as _bm_qf
                _bq = _bm_qf.new()
                _bq.from_mesh(obj.data)
                # A single scrap of two back-to-back triangles (no volume)
                # makes QuadriFlow refuse the whole mesh; a skin remesh of an
                # AI flower left 44 of them among 223 pieces (2026-11-05).
                # They are invisible, so drop scraps under 12 faces or with
                # next to no volume before remeshing.
                _seen, _scraps = set(), []
                for _f in _bq.faces:
                    if _f in _seen:
                        continue
                    _comp, _st = [], [_f]
                    _seen.add(_f)
                    while _st:
                        _g = _st.pop()
                        _comp.append(_g)
                        for _e in _g.edges:
                            for _h in _e.link_faces:
                                if _h not in _seen:
                                    _seen.add(_h)
                                    _st.append(_h)
                    _area = sum(_g.calc_area() for _g in _comp)
                    _vol = abs(sum(_g.calc_center_median().dot(_g.normal) * _g.calc_area() for _g in _comp) / 3.0)
                    if len(_comp) < 12 or _vol < (_area ** 1.5) * 1e-4:
                        _scraps.extend(_comp)
                if _scraps:
                    _bm_qf.ops.delete(_bq, geom=_scraps, context='FACES')
                    _bm_qf.ops.delete(_bq, geom=[v for v in _bq.verts if not v.link_faces], context='VERTS')
                    print(f"[FO4 Retopo] '{obj.name}': removed {len(_scraps)} faces of tiny / flat scraps before QuadriFlow")
                _bm_qf.ops.recalc_face_normals(_bq, faces=_bq.faces[:])
                _bq.to_mesh(obj.data)
                _bq.free()
                obj.data.update()
                _before = len(obj.data.polygons)
                _qf_res = bpy.ops.object.quadriflow_remesh(
                    target_faces=target_faces,
                    use_preserve_boundary=preserve_boundary,
                    use_preserve_sharp=True,
                    mode='FACES',
                )
                if 'FINISHED' not in _qf_res:
                    # a refusal returns CANCELLED without raising and leaves
                    # the mesh as it was, which the size check alone accepted
                    print(f"[FO4 Retopo] '{obj.name}': QuadriFlow returned {_qf_res} ({_before} faces unchanged); trying the next method")
                    _restore_original()
                elif _acceptable(len(obj.data.polygons)) and len(obj.data.polygons) <= target_faces * 4:
                    remesh_ok = True
                    print(f"[FO4 Retopo] '{obj.name}': QuadriFlow -> {len(obj.data.polygons)} faces")
                else:
                    print(f"[FO4 Retopo] '{obj.name}': QuadriFlow result too far off target "
                          f"({len(obj.data.polygons)} faces for {target_faces}); trying the next method")
                    _restore_original()
            except Exception as _qf_err:
                print(f"[FO4 Retopo] '{obj.name}': QuadriFlow failed ({_qf_err}); trying the next method")
                _restore_original()

        # Fallback for a skin: reduce it. Unlike a coarse voxel remesh, a
        # reduction keeps faces where the shape needs them: on an AI flower
        # the voxel remesh turned small blooms into blobs at 14k and 28k
        # triangles while reducing the same skin to 16k kept separate,
        # pointed petals (2026-11-05). The unwrap of a reduced mesh is
        # rougher (long thin triangles), which the UV tools report.
        if not remesh_ok and _from_skin:
            try:
                _tris = sum(len(p.vertices) - 2 for p in obj.data.polygons)
                _dec = obj.modifiers.new("FO4_SkinReduce", 'DECIMATE')
                _dec.ratio = max(0.0001, min(1.0, (target_faces * 2) / float(max(1, _tris))))
                with bpy.context.temp_override(object=obj, active_object=obj, selected_editable_objects=[obj]):
                    bpy.ops.object.modifier_apply(modifier=_dec.name)
                remesh_ok = True
                print(f"[FO4 Retopo] '{obj.name}': skin reduced -> {len(obj.data.polygons)} faces")
            except Exception as _red_err:
                print(f"[FO4 Retopo] '{obj.name}': skin reduction failed ({_red_err})")
                _restore_original()

        # Fallback: Voxel remesh modifier. The right voxel_size for a given
        # target_faces depends entirely on the source's actual geometric
        # complexity, not just its bounding box -- a smooth blob and a
        # highly branching/thorny organic mesh (e.g. AI-generated creatures)
        # need wildly different voxel sizes to hit the same face count. A
        # single fixed formula either comes out far too coarse for a
        # thin/branching source -- which doesn't produce a smooth simplified
        # envelope, it produces a chaotic mess of jagged, partially-resolved
        # spike shards, because each thin protrusion sits right at the edge
        # of what that resolution can represent -- or wildly overshoots on a
        # simple one. Bisect toward target_faces instead of trusting one
        # guess: each retry restores the untouched original geometry first
        # (compounding remesh attempts on an already-coarsened result would
        # only destroy more source detail, not refine toward the target).
        if not remesh_ok:
            try:
                dim = max(obj.dimensions) or 1.0
                voxel_size = dim / max(1.0, math.sqrt(target_faces))
                best_mesh, best_diff = None, None
                active_before = bpy.context.view_layer.objects.active
                # Each attempt runs on a disposable throwaway object (rather
                # than repeatedly swapping obj.data in place on the live
                # object) -- doing that in-place swap under a tight loop
                # triggered a hard EXCEPTION_ACCESS_VIOLATION crash in
                # Blender's own RNA layer, almost certainly from stale
                # mesh/modifier state left over between iterations.
                for _attempt in range(4):
                    trial_data = original_data.copy()
                    trial_obj = bpy.data.objects.new("_QF_VoxelTrial", trial_data)
                    bpy.context.collection.objects.link(trial_obj)
                    bpy.context.view_layer.objects.active = trial_obj
                    trial_obj.select_set(True)
                    mod = trial_obj.modifiers.new(name="Remesh", type='REMESH')
                    mod.mode = 'VOXEL'
                    mod.voxel_size = max(0.0001, voxel_size)
                    bpy.ops.object.modifier_apply(modifier=mod.name)
                    actual = len(trial_data.polygons)
                    diff = abs(actual - target_faces) / target_faces
                    bpy.data.objects.remove(trial_obj)
                    if best_diff is None or diff < best_diff:
                        if best_mesh is not None and best_mesh.users == 0:
                            bpy.data.meshes.remove(best_mesh)
                        best_diff = diff
                        best_mesh = trial_data
                    elif trial_data.users == 0:
                        bpy.data.meshes.remove(trial_data)
                    if _acceptable(actual) and actual <= target_faces * 1.5:
                        break
                    voxel_size *= math.sqrt(actual / target_faces) if actual > 0 else 0.5
                bpy.context.view_layer.objects.active = active_before
                if best_mesh is not None:
                    obj.data = best_mesh
                if _acceptable(len(obj.data.polygons)):
                    remesh_ok = True
                else:
                    _restore_original()
            except Exception:
                _restore_original()

        # Last resort: fall back to Decimate so we always produce something
        if not remesh_ok:
            try:
                ratio = max(0.01, min(0.999, target_faces / max(1, original_face_count)))
                mod = obj.modifiers.new(name="Decimate", type='DECIMATE')
                mod.ratio = ratio
                mod.delimit = {'UV', 'SEAM'}
                bpy.ops.object.modifier_apply(modifier=mod.name)
                remesh_ok = True
            except Exception:
                pass

        # Clean up the backup copy now that we're done retrying.
        if original_data.users == 0:
            bpy.data.meshes.remove(original_data)

        # Safety net: QuadriFlow (and the Voxel fallback) do not reliably hit
        # target_faces -- verified overshooting by 10x-100x on both large and
        # (especially) very small/simple input meshes, regardless of which
        # path above actually ran. Rather than trust either to be accurate,
        # clamp the result back down with a final Decimate pass whenever it
        # overshot by more than 50%, so target_faces is a real, honored
        # budget instead of just a hint.
        if remesh_ok:
            actual = len(obj.data.polygons)
            if actual > target_faces * 1.5:
                try:
                    ratio = max(0.01, min(0.999, target_faces / actual))
                    mod = obj.modifiers.new(name="Decimate_ClampTarget", type='DECIMATE')
                    mod.ratio = ratio
                    mod.delimit = {'UV', 'SEAM'}
                    bpy.ops.object.modifier_apply(modifier=mod.name)
                except Exception:
                    pass

        # Voxel Remesh on a source with disconnected fragments (common in
        # AI-generated "triangle soup" -- stray specks that were never part
        # of the main connected surface) can carry those fragments straight
        # through as tiny separate floating islands in the output. Drop
        # anything far smaller than the main body; keep any island that's a
        # real, substantial piece (e.g. a genuinely separate limb/prop from
        # a multi-piece join) rather than assuming a single-island result.
        if remesh_ok:
            try:
                bm = bmesh.new()
                bm.from_mesh(obj.data)
                bm.faces.ensure_lookup_table()
                visited = set()
                islands = []
                for f in bm.faces:
                    if f.index in visited:
                        continue
                    stack = [f]
                    comp = []
                    while stack:
                        cur = stack.pop()
                        if cur.index in visited:
                            continue
                        visited.add(cur.index)
                        comp.append(cur)
                        for e in cur.edges:
                            for lf in e.link_faces:
                                if lf.index not in visited:
                                    stack.append(lf)
                    islands.append(comp)
                if len(islands) > 1:
                    islands.sort(key=len, reverse=True)
                    threshold = max(4, len(islands[0]) * 0.02)
                    to_remove = [f for isl in islands[1:] if len(isl) < threshold for f in isl]
                    if to_remove:
                        bmesh.ops.delete(bm, geom=to_remove, context='FACES')
                        bm.to_mesh(obj.data)
                        obj.data.update()
                bm.free()
            except Exception:
                pass

        return remesh_ok

    @staticmethod
    def validate_mesh(obj, is_collision=False):
        """Validate mesh for Fallout 4 compatibility.

        Checks geometry integrity, UV requirements, scale, poly budget, and
        common issues that cause the Niftools NIF exporter to fail silently
        (non-manifold edges, inconsistent face normals).

        Parameters
        ----------
        obj : bpy.types.Object
            The mesh object to validate.
        is_collision : bool, optional
            Set to ``True`` for collision or occlusion meshes.  These are
            invisible in-game so the UV-map requirement and non-manifold edge
            check are skipped – collision shapes are allowed to be open shells
            or convex hulls that are not fully closed surfaces.
        """
        if obj.type != 'MESH':
            return False, ["Object is not a mesh"]
        
        issues = []
        mesh = obj.data
        
        # Check vertex count
        if len(mesh.vertices) == 0:
            issues.append("Mesh has no vertices")
        
        # Check poly count.  FO4's BSTriShape stores triangles using a 16-bit
        # index buffer, so the hard limit is 65,535 *triangles* after the mesh
        # has been triangulated.  A mesh made of quads will produce roughly
        # twice as many triangles as it has polygons, and n-gons produce even
        # more.  Counting raw polygon objects instead of estimated triangles
        # would silently let over-limit meshes through – we estimate here so
        # the warning fires before a silent corruption at export time.
        #
        # Separately, BSTriShape's vertex index buffer is also 16-bit, so the
        # mesh can have at most 65,535 *unique vertices* too.  Both limits are
        # enforced: the triangle estimate catches quad/n-gon meshes and the
        # vertex count catches dense point clouds or high-res sculpts.
        poly_count = len(mesh.polygons)
        if poly_count == 0:
            issues.append("Mesh has no polygons")
        else:
            # Estimate triangulated face count: quad → 2 tris, n-gon → n-2 tris.
            tri_estimate = sum(max(1, len(p.vertices) - 2) for p in mesh.polygons)
            if tri_estimate > 65535:
                issues.append(
                    f"Estimated triangle count too high: {tri_estimate:,} "
                    f"(FO4 BSTriShape limit is 65,535 triangles – split the mesh "
                    f"with 'Split at Poly Limit' before export)"
                )

        # Vertex count limit – BSTriShape uses a 16-bit vertex index (uint16).
        # After triangulation Blender may split vertices along UV seams /
        # sharp edges, so the exported vertex count can be higher than the
        # raw mesh count.  Warn early so the user can split or decimate.
        if len(mesh.vertices) > 65535:
            issues.append(
                f"Vertex count too high: {len(mesh.vertices):,} "
                f"(FO4 BSTriShape limit is 65,535 unique vertices – split the mesh)"
            )

        # Check for UV map – required by Niftools v0.1.1 and by FO4 shaders.
        # Collision/occlusion meshes are invisible and do not need UV maps.
        if not is_collision and not mesh.uv_layers:
            issues.append("Mesh has no UV map (required for FO4 NIF export)")
        
        # Use bmesh for detailed geometry checks
        bm = bmesh.new()
        bm.from_mesh(mesh)
        bm.verts.ensure_lookup_table()
        bm.edges.ensure_lookup_table()
        bm.faces.ensure_lookup_table()

        # Loose vertices and non-manifold edges — PyNifly exports these without
        # crashing, so they are warnings only (in-game may show minor visual
        # artefacts but the NIF will load).  Print to console so the user knows.
        loose_verts = [v for v in bm.verts if not v.link_edges]
        if loose_verts:
            print(f"[FO4 Validate] Warning: {len(loose_verts)} loose vertex/vertices "
                  f"(ignored by PyNifly but can cause UV seam artefacts)")

        if not is_collision:
            non_manifold = [e for e in bm.edges if not e.is_manifold]
            if non_manifold:
                print(f"[FO4 Validate] Warning: {len(non_manifold)} non-manifold edge(s) "
                      f"– mesh may have minor in-game artefacts. "
                      f"Fix with Mesh > Clean Up > Fill Holes if needed.")

        bm.free()
        
        # Check scale – unapplied scale distorts geometry in FO4;
        # _prepare_mesh_for_nif auto-applies this but we keep the warning
        # so the "Validate Before Export" button gives accurate feedback.
        # Use a small tolerance to avoid false positives from floating-point noise.
        if any(abs(s - 1.0) > 1e-5 for s in obj.scale):
            issues.append("Object scale not applied – use Ctrl+A > Apply Scale before export")
        
        if not issues:
            return True, ["Mesh is valid for Fallout 4"]
        
        return False, issues
    
    @staticmethod
    def enforce_bone_limit(obj, max_influences: int = 4) -> str:
        """Cap bone influences per vertex to max_influences and normalize weights.

        Parameters
        ----------
        obj : bpy.types.Object
            A skinned mesh object with vertex groups.
        max_influences : int, optional
            Maximum number of bone influences per vertex (default 4, FO4 limit).

        Returns
        -------
        str
            Human-readable status message.
        """
        prev_active = bpy.context.view_layer.objects.active
        prev_mode = bpy.context.mode
        bpy.context.view_layer.objects.active = obj
        obj.select_set(True)
        if bpy.context.mode != 'OBJECT':
            bpy.ops.object.mode_set(mode='OBJECT')
        bpy.ops.object.vertex_group_limit_total(
            group_select_mode='ALL', limit=max_influences
        )
        bpy.ops.object.vertex_group_normalize_all(
            group_select_mode='ALL', lock_active=False
        )
        bpy.context.view_layer.objects.active = prev_active
        return f"Bone influences capped at {max_influences} per vertex and normalized"

    @staticmethod
    def _looks_like_vegetation(obj) -> bool:
        """Return True if *obj* is actually vegetation/foliage, mirroring
        the same signals ``export_helpers.ExportHelpers._is_vegetation_object``
        checks (kept as a separate, lightweight copy here to avoid a circular
        import between mesh_helpers.py and export_helpers.py):

        1. ``fo4_mesh_type == 'VEGETATION'`` -- the real RNA EnumProperty
           dropdown (read via getattr, not .get(), since it isn't a custom
           ID property).
        2. ``fo4_object_type == 'VEGETATION'`` custom property.
        3. ``fo4_shader_type == 'vegetation'`` or ``fo4_core_profile ==
           'foliage'`` on any of the object's materials.

        Deliberately does NOT check "existing vertex groups are all
        wind-named" the way the export_helpers version does -- at the point
        this is called the object may have zero vertex groups (that's
        exactly the case this function exists to handle for a fresh
        vegetation asset), so that signal wouldn't fire yet anyway.
        """
        if getattr(obj, "fo4_mesh_type", "") == "VEGETATION":
            return True
        if obj.get("fo4_object_type", "").upper() == "VEGETATION":
            return True
        for slot in getattr(obj, 'material_slots', []):
            mat = slot.material
            if not mat:
                continue
            if (mat.get("fo4_shader_type") == "vegetation"
                    or mat.get("fo4_core_profile") == "foliage"):
                return True
        return False

    @staticmethod
    def fix_unweighted_vertices(obj) -> str:
        """Automatically fix unweighted vertices before export.

        Unweighted vertices (zero total vertex-group weight) cause FO4 NIF
        exporters to produce corrupted or missing geometry.  Behaviour depends
        on whether the mesh is skinned to an armature:

        **Skinned mesh (armature parent):** each unweighted vertex is assigned
        to the nearest bone with weight 1.0.

        **Vegetation / foliage (no armature):** FO4 wind animation is driven by
        a single per-vertex weight channel – 0.0 (blue) at the base where there
        is no movement and 1.0 (red) at the tips where movement is greatest.
        The full Wind vertex group is regenerated as a bottom-to-top Z gradient
        so every vertex gets a physically correct weight.

        Parameters
        ----------
        obj : bpy.types.Object
            A mesh object, optionally parented to an armature.

        Returns
        -------
        str
            Human-readable status message describing what was fixed.
        """
        if obj.type != 'MESH':
            return "Object is not a mesh – skipped"

        mesh = obj.data

        # Collect unweighted vertices: no group assignment OR all weights == 0.
        unweighted = []
        for v in mesh.vertices:
            total = sum(g.weight for g in v.groups)
            if total < 1e-6:
                unweighted.append(v)

        if not unweighted:
            return "No unweighted vertices found"

        # Resolve armature and build {group_name: bone_head_world} map.
        armature_obj = None
        if obj.parent and obj.parent.type == 'ARMATURE':
            armature_obj = obj.parent

        if armature_obj:
            # Pre-compute world-space bone head positions.
            arm_data = armature_obj.data
            arm_mat = armature_obj.matrix_world
            bone_positions = {}
            for bone in arm_data.bones:
                world_head = arm_mat @ bone.head_local
                bone_positions[bone.name] = world_head

            # Ensure a vertex group exists for every bone referenced.
            for bone_name in bone_positions:
                if bone_name not in obj.vertex_groups:
                    obj.vertex_groups.new(name=bone_name)

            obj_mat = obj.matrix_world

            for v in unweighted:
                v_world = obj_mat @ v.co
                # Find the nearest bone.
                nearest_bone = min(
                    bone_positions.keys(),
                    key=lambda b: (bone_positions[b] - v_world).length
                )
                vg = obj.vertex_groups[nearest_bone]
                vg.add([v.index], 1.0, 'REPLACE')

            msg = (
                f"Fixed {len(unweighted)} unweighted vertex/vertices – "
                f"assigned each to nearest bone"
            )
        elif MeshHelpers._looks_like_vegetation(obj) and obj.vertex_groups.get("Wind") is not None \
                and not obj.get("fo4_no_wind"):
            # Geometry-classified wind (SOLID_3D / SOLID_WITH_CARDS, see
            # plant_wind.py) intentionally anchors the base/body at weight 0.0.
            # Do not treat those anchored vertices as "unweighted" and clobber
            # the 0.08 3D sway with a legacy full-strength gradient on export.
            if obj.get("fo4_wind_geometry_case"):
                msg = (
                    f"Kept geometry-classified wind weights ({obj.get('fo4_wind_geometry_case')}; "
                    f"{len(unweighted)} anchored base/body vertex/vertices at 0.0)"
                )
            else:
                # Only re-grade a Wind group that already exists (wind was applied
                # and some vertices lost their weight). Creating one here for any
                # plant used to turn every exported plant into a wind mesh.
                # No armature, and this object is actually vegetation/foliage --
                # FO4 wind animation is driven by a single per-vertex weight channel:
                #   0.0 (blue)  = base / roots – no movement
                #   1.0 (red)   = tips / top   – full wind movement
                # Regenerate the full gradient (with the Mesh Inspector enabled so
                # 3D meshes keep gentle 3D sway instead of leaf-card breathing).
                from . import animation_helpers as _ah
                success, wind_msg = _ah.AnimationHelpers.generate_wind_weights(
                    obj, group_name="Wind", axis='Z', invert=False,
                    use_mesh_inspector=True,
                )
                if success:
                    msg = (
                        f"Fixed {len(unweighted)} unweighted vertex/vertices – "
                        f"regenerated Wind weight gradient (blue=root, red=tip)"
                    )
                else:
                    msg = f"Could not fix unweighted vertices: {wind_msg}"
        else:
            # No armature, and nothing suggests this is vegetation -- a plain
            # unrigged static/weapon/furniture/architecture mesh legitimately
            # has zero vertex groups and needs none; every vertex being
            # "unweighted" in that sense is the normal, correct state, not an
            # error. Previously this branch was unconditional (any no-armature
            # mesh got treated as vegetation needing a wind gradient), which
            # force-added a real "Wind" vertex group to ordinary static props
            # on every export -- and since vegetation detection elsewhere in
            # this addon partly keys off "has a wind-named vertex group", that
            # one export call would permanently misclassify the object as
            # VEGETATION on every subsequent scan (skipping LOD/collision,
            # routing it into wind processing instead). Doing nothing here is
            # correct: there is nothing to fix.
            return "No unweighted vertices found (unrigged static mesh -- no vertex groups needed)"

        print(f"[MeshHelpers] fix_unweighted_vertices: {msg}")
        return msg

    @staticmethod
    def smart_project_only(obj, **kwargs):
        """Smart UV Project on *obj* alone.

        bpy.ops.object.mode_set(mode='EDIT') puts EVERY selected mesh into
        Edit Mode, and uv.smart_project then re-unwraps all of them. Here
        only *obj* is selected and active while it runs; the previous
        selection, active object and mode are put back afterwards.
        """
        ctx = bpy.context
        vl = ctx.view_layer
        prev_sel = [o for o in ctx.selected_objects]
        prev_act = vl.objects.active
        prev_mode = ctx.mode
        try:
            if prev_mode != 'OBJECT':
                bpy.ops.object.mode_set(mode='OBJECT')
            for o in prev_sel:
                o.select_set(False)
            obj.select_set(True)
            vl.objects.active = obj
            bpy.ops.object.mode_set(mode='EDIT')
            bpy.ops.mesh.select_all(action='SELECT')
            bpy.ops.uv.smart_project(**kwargs)
            bpy.ops.object.mode_set(mode='OBJECT')
        finally:
            try:
                if ctx.mode != 'OBJECT':
                    bpy.ops.object.mode_set(mode='OBJECT')
                obj.select_set(False)
                for o in prev_sel:
                    try:
                        o.select_set(True)
                    except ReferenceError:
                        pass
                if prev_act is not None:
                    vl.objects.active = prev_act
            except Exception:
                pass

    @staticmethod
    def _world_matrix(o):
        """World matrix from the parent chain (parent world @ parent inverse
        @ basis), so it is right even before the depsgraph updates."""
        if o.parent is None:
            return o.matrix_basis.copy()
        return MeshHelpers._world_matrix(o.parent) @ o.matrix_parent_inverse @ o.matrix_basis

    @staticmethod
    def _parent_keep_world(child, parent):
        """Parent *child* to *parent* without moving it.

        The collision generators used to set only the parent inverse, which
        drops every transform above the mesh: a tree under a moved and
        rotated NIF node (GSFungusTree01:5, turned 63 degrees) got collision
        about 600 units off to the side (2026-11-11). Plants directly under
        the root were fine because that chain is identity.
        """
        world = MeshHelpers._world_matrix(child)
        child.parent = parent
        child.matrix_parent_inverse = MeshHelpers._world_matrix(parent).inverted()
        child.matrix_basis = world

    @staticmethod
    def _parent_in_object_space(child, parent):
        """Parent *child* whose mesh data is in *parent*'s local space (built
        from parent.data directly), so it sits exactly on *parent*."""
        from mathutils import Matrix as _M
        child.parent = parent
        child.matrix_parent_inverse = _M.Identity(4)
        child.matrix_basis = _M.Identity(4)

    class CollisionNotAdded(RuntimeError):
        """Add Collision deliberately made nothing; the message says why."""

    @staticmethod
    def _existing_collision_inside(obj) -> list:
        """Names of another model's collision that *obj* covers, [] when there is
        none. Only the 'new skin over a building' case counts: inside *obj*'s
        bounds (80%) there must be BOTH compound or mesh collision (a building:
        many convex parts under a bhkCompound, or a _cm mesh shape) AND another
        visible model. A plant's own earlier hulls are single convex pieces with
        nothing else visible inside, so re-making a plant's collision is not
        blocked (regression set, 2026-11-16: the first version of this check
        stopped the bush, spore, mushroom and tree cases)."""
        import numpy as np

        def box(o):
            pts = np.array([tuple(o.matrix_world @ __import__('mathutils').Vector(c)) for c in o.bound_box])
            return pts.min(axis=0), pts.max(axis=0)
        try:
            olo, ohi = box(obj)
        except Exception:
            return []
        pad = 0.02 * (ohi - olo)
        olo, ohi = olo - pad, ohi + pad

        def inside(o):
            lo, hi = box(o)
            vol = float(np.prod(np.maximum(hi - lo, 1e-9)))
            ilo, ihi = np.maximum(lo, olo), np.minimum(hi, ohi)
            return vol > 0 and float(np.prod(np.maximum(ihi - ilo, 0.0))) / vol >= 0.8

        def is_coll(o):
            n = o.name.lower()
            return n.startswith(('bhk', 'ucx_')) or bool(o.get("fo4_collision"))

        def compound_or_mesh(o):
            n = o.name.lower()
            p = o.parent.name.lower() if o.parent is not None else ""
            return p.startswith('bhkcompound') or n.endswith('_cm') or '_cm.' in n

        scene = list(bpy.context.scene.objects)
        coll = [o.name for o in scene if o is not obj and o.type == 'MESH' and is_coll(o)
                and compound_or_mesh(o) and inside(o)]
        if not coll:
            return []
        other = [o for o in scene if o is not obj and o.type == 'MESH' and not is_coll(o)
                 and o.parent is not obj and inside(o)]
        return coll if other else []

    @staticmethod
    def _skin_over_building_pieces(obj, building_coll_names):
        """Collision pieces for a new skin over a building that keeps its own
        collision. Returns (list of world-space point lists, report, old
        shells to remove). An empty list means: add nothing (report says why).

        Measured and confirmed in game on GSShackMetalPrefabCompleteLg01
        (2026-11-16): doorways come from the building's own solid collision
        (gaps in its outline open at knee, waist and head height); the skin
        gets hulls of about 110 game units only outside the building's
        outline and never in a clear zone in front of a doorway; afterwards,
        from just outside every doorway a person-sized path must lead away at
        all three heights, or nothing is added. 149 hulls, within 3.5 units of
        the skin (median); bigger pieces (160) left twice as many invisible
        bumps over 20 units."""
        import math
        import numpy as np
        from collections import deque
        scene = list(bpy.context.scene.objects)
        bset = set(building_coll_names)
        bobjs = [o for o in scene if o.name in bset]
        # the building's whole collision: every compound/mesh part, and its other single parts inside the skin
        def tris(o):
            V = np.array([tuple(o.matrix_world @ v.co) for v in o.data.vertices])
            T = [(p.vertices[0], p.vertices[k], p.vertices[k + 1]) for p in o.data.polygons
                 for k in range(1, len(p.vertices) - 1)]
            return V, np.array(T, dtype=int).reshape(-1, 3)
        parts = [tris(o) for o in bobjs]
        SV = np.vstack([p[0] for p in parts])
        ST = np.vstack([p[1] + sum(len(q[0]) for q in parts[:k]) for k, p in enumerate(parts)])
        KV = np.array([tuple(obj.matrix_world @ v.co) for v in obj.data.vertices])
        height = float(np.ptp(SV[:, 2])) or 1.0
        u = 1.0 if height >= 20.0 else 1.0 / 69.99      # game units, or a metre-scale import
        CELL, CAPSULE, CLOSE, APRON, CHUNK, MIN_PIECE = 4 * u, 18 * u, 72 * u, 140 * u, 110 * u, 35 * u
        HEIGHTS = (40 * u, 90 * u, 150 * u)
        lo = np.minimum(SV.min(0), KV.min(0)) - 200 * u
        hi = np.maximum(SV.max(0), KV.max(0)) + 200 * u
        floor = float(SV[:, 2].min())
        nx, ny = int((hi[0] - lo[0]) / CELL) + 1, int((hi[1] - lo[1]) / CELL) + 1
        if nx * ny > 4_000_000:
            return [], "The building is too large for the doorway check (grid over 4 million cells).", []

        def section(V, T, z):
            g = np.zeros((nx, ny), bool)
            for t in T:
                p = V[t]
                pts = []
                for i in range(3):
                    a_, b_ = p[i], p[(i + 1) % 3]
                    if (a_[2] - z) * (b_[2] - z) < 0:
                        s = (z - a_[2]) / (b_[2] - a_[2])
                        pts.append(a_[:2] + (b_[:2] - a_[:2]) * s)
                if len(pts) == 2:
                    n = int(np.linalg.norm(pts[1] - pts[0]) / (CELL * 0.5)) + 1
                    for s in np.linspace(0, 1, n):
                        q = pts[0] + (pts[1] - pts[0]) * s
                        i, j = int((q[0] - lo[0]) / CELL), int((q[1] - lo[1]) / CELL)
                        if 0 <= i < nx and 0 <= j < ny:
                            g[i, j] = True
            return g

        def dilate(g, r):
            k = int(math.ceil(r / CELL))
            out = g.copy()
            ii, jj = np.nonzero(g)
            for di in range(-k, k + 1):
                for dj in range(-k, k + 1):
                    if di * di + dj * dj <= k * k:
                        out[np.clip(ii + di, 0, nx - 1), np.clip(jj + dj, 0, ny - 1)] = True
            return out

        def flood(free, seeds):
            seen = np.zeros_like(free)
            dq = deque()
            for s in seeds:
                if free[s] and not seen[s]:
                    seen[s] = True
                    dq.append(s)
            while dq:
                i, j = dq.popleft()
                for a_, b_ in ((i + 1, j), (i - 1, j), (i, j + 1), (i, j - 1)):
                    if 0 <= a_ < nx and 0 <= b_ < ny and free[a_, b_] and not seen[a_, b_]:
                        seen[a_, b_] = True
                        dq.append((a_, b_))
            return seen

        border = ([(i, 0) for i in range(nx)] + [(i, ny - 1) for i in range(nx)] +
                  [(0, j) for j in range(ny)] + [(nx - 1, j) for j in range(ny)])
        walls = [section(SV, ST, floor + h) for h in HEIGHTS]
        outside_closed = flood(~dilate(walls[1] | walls[0], CLOSE), border)
        foot = ~outside_closed
        band = foot & dilate(outside_closed, CLOSE + 12 * u) & ~dilate(outside_closed, CLOSE - 12 * u)
        free_all = np.ones((nx, ny), bool)
        for w in walls:
            free_all &= ~dilate(w, CAPSULE)
        door_cells = band & free_all
        doors, taken = [], np.zeros((nx, ny), bool)
        for s in zip(*np.nonzero(door_cells)):
            if taken[s]:
                continue
            comp = flood(door_cells & ~taken, [s])
            taken |= comp
            idx = np.argwhere(comp)
            if len(idx) * CELL * CELL >= (20 * u) ** 2:
                doors.append(idx)
        centre = np.argwhere(foot).mean(axis=0)
        real_doors = []
        for idx in doors:
            c = idx.mean(axis=0)
            od = c - centre
            od = od / (np.linalg.norm(od) or 1.0)
            inside_pt = tuple(np.clip((c - od * (60 * u / CELL)).astype(int), 0, [nx - 1, ny - 1]))
            if all(any(flood(~dilate(w, CAPSULE), [inside_pt])[b] for b in border) for w in walls):
                real_doors.append((idx, c, od))
        if not real_doors:
            return [], ("No doorway could be found in the building's collision (no gap in its outline open at "
                        "knee, waist and head height)."), []
        apron = np.zeros((nx, ny), bool)
        for idx, _c, _od in real_doors:
            g = np.zeros((nx, ny), bool)
            g[idx[:, 0], idx[:, 1]] = True
            apron |= dilate(g, APRON) & ~foot
        keepout = dilate(foot, 8 * u)
        ci = np.clip(((KV[:, 0] - lo[0]) / CELL).astype(int), 0, nx - 1)
        cj = np.clip(((KV[:, 1] - lo[1]) / CELL).astype(int), 0, ny - 1)
        need = ~keepout[ci, cj] & ~(apron[ci, cj] & (KV[:, 2] < floor + 260 * u))
        pts = KV[need]
        if not len(pts):
            return [], "No part of the skin lies outside the building's walls; the building's collision covers it.", []
        key = np.floor((pts - lo) / CHUNK).astype(int)
        _, inv = np.unique(key, axis=0, return_inverse=True)
        inv = inv.ravel()
        cw = lo[:2] + centre * CELL
        pieces = []
        for g in range(inv.max() + 1):
            P = pts[inv == g]
            if len(P) < 8 or float(np.ptp(P, axis=0).max()) < MIN_PIECE:
                continue
            d = np.c_[cw[0] - P[:, 0], cw[1] - P[:, 1], np.zeros(len(P))]
            d /= np.maximum(np.linalg.norm(d, axis=1, keepdims=True), 1e-9)
            pieces.append(np.vstack([P, P + 12 * u * d]))   # a little thickness so a flat patch still blocks
        # Added 2026-11-16 (Thornmaw skin on the same shack): a piece built only from points outside a door's apron
        # can still reach into it when the points form an L round a corner (its convex outline cuts across).
        # Only such pieces are split, at half then a quarter of the size; a bit that still reaches in is dropped.
        # Pieces that stay out of every apron are untouched, so earlier skins get exactly the pieces they got before.
        def _piece_cells(P):
            from mathutils.geometry import convex_hull_2d
            cells = []
            for h in HEIGHTS:
                z = floor + h
                if not (P[:, 2].min() <= z <= P[:, 2].max()):
                    continue
                band_pts = P[np.abs(P[:, 2] - z) < 0.5 * CHUNK]
                if len(band_pts) < 3:
                    continue
                ring = band_pts[convex_hull_2d([tuple(q[:2]) for q in band_pts])][:, :2]
                i0, j0 = ((ring.min(0) - lo[:2]) / CELL).astype(int)
                i1, j1 = ((ring.max(0) - lo[:2]) / CELL).astype(int) + 1
                for i in range(max(i0, 0), min(i1, nx)):
                    for j in range(max(j0, 0), min(j1, ny)):
                        q = lo[:2] + (np.array([i, j]) + 0.5) * CELL
                        if all((ring[(m + 1) % len(ring)][0] - ring[m][0]) * (q[1] - ring[m][1]) -
                               (ring[(m + 1) % len(ring)][1] - ring[m][1]) * (q[0] - ring[m][0]) >= 0
                               for m in range(len(ring))):
                            cells.append((i, j))
            return cells

        def _reaches_apron(P):
            return any(apron[i, j] for i, j in _piece_cells(P))

        split_pieces, dropped_bits = 0, 0
        if any(_reaches_apron(P) for P in pieces):
            fixed = []
            for P in pieces:
                if not _reaches_apron(P):
                    fixed.append(P)
                    continue
                split_pieces += 1
                core = P[:len(P) // 2]                      # the skin points (the second half is the thickness)
                todo = [(core, CHUNK / 2)]
                while todo:
                    Q, size = todo.pop()
                    k2 = np.floor((Q - lo) / size).astype(int)
                    _, inv2 = np.unique(k2, axis=0, return_inverse=True)
                    inv2 = inv2.ravel()
                    for g2 in range(inv2.max() + 1):
                        R = Q[inv2 == g2]
                        if len(R) < 4:
                            continue
                        d2 = np.c_[cw[0] - R[:, 0], cw[1] - R[:, 1], np.zeros(len(R))]
                        d2 /= np.maximum(np.linalg.norm(d2, axis=1, keepdims=True), 1e-9)
                        piece = np.vstack([R, R + 12 * u * d2])
                        if not _reaches_apron(piece):
                            fixed.append(piece)
                        elif size > CHUNK / 4 + 1e-9:
                            todo.append((R, size / 2))
                        else:
                            dropped_bits += 1
            pieces = fixed
        # check: from just outside each doorway a person gets away at every height, and no piece reaches its apron
        hull_sections = [np.zeros((nx, ny), bool) for _ in HEIGHTS]
        for P in pieces:
            lo2, hi2 = P.min(0), P.max(0)
            for k, h in enumerate(HEIGHTS):
                z = floor + h
                if lo2[2] <= z <= hi2[2]:
                    band_pts = P[np.abs(P[:, 2] - z) < 0.5 * CHUNK]
                    if len(band_pts) >= 3:
                        # convex outline of the piece at this height, filled
                        from mathutils.geometry import convex_hull_2d
                        ring = band_pts[convex_hull_2d([tuple(q[:2]) for q in band_pts])][:, :2]
                        i0, j0 = ((ring.min(0) - lo[:2]) / CELL).astype(int)
                        i1, j1 = ((ring.max(0) - lo[:2]) / CELL).astype(int) + 1
                        for i in range(max(i0, 0), min(i1, nx)):
                            for j in range(max(j0, 0), min(j1, ny)):
                                q = lo[:2] + (np.array([i, j]) + 0.5) * CELL
                                inside = True
                                for m in range(len(ring)):
                                    a_, b_ = ring[m], ring[(m + 1) % len(ring)]
                                    if (b_[0] - a_[0]) * (q[1] - a_[1]) - (b_[1] - a_[1]) * (q[0] - a_[0]) < 0:
                                        inside = False
                                        break
                                if inside:
                                    hull_sections[k][i, j] = True
        for n_, (idx, c, od) in enumerate(real_doors):
            out_pt = tuple(np.clip((c + od * (60 * u / CELL)).astype(int), 0, [nx - 1, ny - 1]))
            g = np.zeros((nx, ny), bool)
            g[idx[:, 0], idx[:, 1]] = True
            my_apron = dilate(g, APRON) & ~foot
            for k in range(len(HEIGHTS)):
                blocked = walls[k] | hull_sections[k]
                if not any(flood(~dilate(blocked, CAPSULE), [out_pt])[b] for b in border) or \
                        (my_apron & hull_sections[k]).any():
                    return [], (f"Doorway {n_ + 1} of {len(real_doors)} would be blocked by the skin's collision, "
                                 "so nothing was added. Send the building to Claude to look at."), []
        # earlier skin collision is replaced, not doubled: an old single hull round the whole skin (it sealed the
        # doors) and old skin hulls outside the building's outline (an earlier run of this case). The building's
        # own parts and its NavCut boxes sit inside the outline and are kept.
        sv_lo, sv_hi = SV.min(0), SV.max(0)
        old = []
        for o in scene:
            if o is obj or o.type != 'MESH' or o.name in bset:
                continue
            n = o.name.lower()
            if not (n.startswith('bhk') or n.startswith('ucx_') or o.get("fo4_collision")):
                continue
            P = np.array([tuple(o.matrix_world @ c) for c in [__import__('mathutils').Vector(v) for v in o.bound_box]])
            whole = (P.min(0) <= sv_lo + 0.05 * (sv_hi - sv_lo)).all() and (P.max(0) >= sv_hi - 0.05 * (sv_hi - sv_lo)).all()
            cx, cy = P[:, :2].mean(axis=0)
            i_, j_ = int((cx - lo[0]) / CELL), int((cy - lo[1]) / CELL)
            outside = 0 <= i_ < nx and 0 <= j_ < ny and not foot[i_, j_]
            if whole or outside:
                old.append(o)
        report = (f"Skin over a building: {len(pieces)} hulls on the skin outside the walls, the building's "
                  f"own collision kept, {len(real_doors)} doorway(s) found and checked clear"
                  + (f", {len(old)} earlier skin hull(s) replaced" if old else "")
                  + (f", {split_pieces} hull(s) next to a doorway split smaller to keep it clear"
                     + (f" ({dropped_bits} small bit(s) right at the doorway left without collision)" if dropped_bits else "")
                     if split_pieces else "") + ".")
        return [P.tolist() for P in pieces], report, old

    @staticmethod
    def _is_mushroom_like(obj) -> bool:
        """A fungus/mushroom mesh, from its name, data name, source NIF or materials."""
        words = ("fung", "mushroom", "shroom", "toadstool", "spore")
        texts = [obj.name, getattr(obj.data, "name", "") or "", str(obj.get("fo4_source_nif") or "")]
        for s in getattr(obj, "material_slots", []):
            if s.material:
                texts += [s.material.name, str(s.material.get("BSLSP_Shader_Name") or "")]
        t = " ".join(texts).lower()
        return any(w in t for w in words)

    @staticmethod
    def _loose_solid_count(obj, max_pieces=8, min_chunk=0.5):
        """Auto collision, separate solid pieces (Claude 2026-12-14, Billy's GSFungusbowl03 3-hull collision): number of
        loose pieces when the mesh is 2..max_pieces pieces that are ALL closed solids (no open edges) and chunky
        (shortest box side >= min_chunk x longest, world space); else 0. Measured on the proven cases: bowl03 3 pieces,
        closed, 0.87-0.89 -> yes; Spore06 side shoots (45, thin 0.11-0.29), Spore7 (54), GSFungs01 mushrooms (12),
        Bush04 (open), spore11 (open), one-piece stalks and trees -> no."""
        bm = bmesh.new()
        bm.from_mesh(obj.data)
        bm.transform(obj.matrix_world)
        size = max(obj.dimensions) if obj.dimensions else 1.0
        bmesh.ops.remove_doubles(bm, verts=bm.verts, dist=max(size * 1e-4, 1e-6))
        bm.verts.ensure_lookup_table()
        seen, count = set(), 0
        try:
            for v in bm.verts:
                if v.index in seen or not v.link_edges:
                    continue
                stack, comp, closed = [v], [], True
                seen.add(v.index)
                while stack:
                    x = stack.pop()
                    comp.append(x.co.copy())
                    for e in x.link_edges:
                        if e.is_boundary or e.is_wire:
                            closed = False
                        nxt = e.other_vert(x)
                        if nxt.index not in seen:
                            seen.add(nxt.index)
                            stack.append(nxt)
                if len(comp) < 4:
                    continue
                ext = [max(c[i] for c in comp) - min(c[i] for c in comp) for i in range(3)]
                if not closed or max(ext) <= 0 or min(ext) < min_chunk * max(ext):
                    return 0
                count += 1
                if count > max_pieces:
                    return 0
        finally:
            bm.free()
        return count if count >= 2 else 0

    @staticmethod
    def _raw_islands(cobj, face_ids=None):
        """Vertex positions of each separate (welded) piece of *cobj*'s mesh, pieces under 4 vertices dropped."""
        bm = bmesh.new()
        bm.from_mesh(cobj.data)
        if face_ids is not None:
            bmesh.ops.delete(bm, geom=[f for f in bm.faces if f.index not in face_ids], context='FACES')
        size = max(cobj.dimensions) if cobj.dimensions else 1.0
        bmesh.ops.remove_doubles(bm, verts=bm.verts, dist=max(size * 1e-4, 1e-6))
        bm.verts.ensure_lookup_table()
        seen, out = set(), []
        for v in bm.verts:
            if v.index in seen or not v.link_edges:
                continue
            stack, comp = [v], []
            seen.add(v.index)
            while stack:
                x = stack.pop()
                comp.append(tuple(x.co))
                for e in x.link_edges:
                    o = e.other_vert(x)
                    if o.index not in seen:
                        seen.add(o.index)
                        stack.append(o)
            if len(comp) >= 4:
                out.append(comp)
        bm.free()
        return out

    @staticmethod
    def _group_overlapping(pieces, pad=0.02):
        """Join pieces whose bounding boxes overlap (a stem with its own cap) into one point list per group.
        Added 2026-12-15 for the Large Mushroom type only."""
        import numpy as np
        P = [np.asarray(p, dtype=float) for p in pieces]
        boxes = [(p.min(axis=0), p.max(axis=0)) for p in P]
        parent = list(range(len(P)))

        def find(i):
            while parent[i] != i:
                parent[i] = parent[parent[i]]
                i = parent[i]
            return i
        for i in range(len(P)):
            for j in range(i + 1, len(P)):
                (a0, a1), (b0, b1) = boxes[i], boxes[j]
                tol = pad * max(float((a1 - a0).max()), float((b1 - b0).max()), 1e-6)
                if np.all(a0 <= b1 + tol) and np.all(b0 <= a1 + tol):
                    parent[find(i)] = find(j)
        groups = {}
        for i in range(len(P)):
            groups.setdefault(find(i), []).append(P[i])
        return [np.vstack(g).tolist() for g in groups.values()]

    @staticmethod
    def _mushroom_split(pieces):
        """Split each mushroom-shaped clump into a stem hull and a cap hull.

        A clump is mushroom-shaped when, slicing it by height, the top is at
        least 2.2x wider than the stem below it and the stem takes at least
        a fifth of the height. The stem stops at 85% of the way to the cap:
        the cap's underside dips below the cut and would flare the stem hull
        into a cone that blocks the space under the cap again.
        Returns (pieces, number of mushrooms split)."""
        import numpy as np
        out, n_split = [], 0
        for pts in pieces:
            P = np.asarray(pts, dtype=float)
            if len(P) < 16:
                out.append(pts)
                continue
            z0, z1 = P[:, 2].min(), P[:, 2].max()
            h = z1 - z0
            if h <= 0:
                out.append(pts)
                continue
            nb = 20
            ext = []
            for k in range(nb):
                m = (P[:, 2] >= z0 + h * k / nb) & (P[:, 2] <= z0 + h * (k + 1) / nb)
                ext.append(float(np.ptp(P[m, :2], axis=0).max()) if m.sum() > 2 else 0.0)
            ext = np.array(ext)
            big = ext.max()
            k = nb - 1
            while k > 0 and ext[k] >= 0.4 * big:
                k -= 1
            stem_ext = ext[:k + 1][ext[:k + 1] > 0]
            stem_w = float(stem_ext.max()) if len(stem_ext) else big
            cut = z0 + h * (k + 1) / nb
            stem = P[P[:, 2] <= z0 + 0.85 * (cut - z0)]
            cap = P[P[:, 2] >= cut - 0.02 * h]
            if k >= 3 and big >= 2.2 * stem_w and len(stem) >= 8 and len(cap) >= 8:
                out += [stem.tolist(), cap.tolist()]
                n_split += 1
            else:
                out.append(pts)
        return out, n_split

    @staticmethod
    def _collision_piece_points(cobj, max_pieces: int = 32):
        """Split *cobj*'s mesh into separate plant/prop clumps for collision.

        Returns a list of vertex-coordinate lists (one per clump), or None when
        the mesh is one clump. A single convex hull around several separate
        pieces (a merged mesh of six plants across a cliff, 2026-11-11) fills
        the empty space between them with an invisible wall. A loose part
        mostly inside another's bounding box joins it; the clumps are merged
        further, cheapest bounding-box growth first, until at most
        *max_pieces* remain.
        """
        import numpy as np
        bm = bmesh.new()
        bm.from_mesh(cobj.data)
        bmesh.ops.remove_doubles(bm, verts=bm.verts, dist=0.001)
        bm.verts.ensure_lookup_table()
        seen = set()
        islands = []
        for v in bm.verts:
            if v.index in seen or not v.link_edges:
                continue
            stack = [v]
            seen.add(v.index)
            comp = []
            while stack:
                x = stack.pop()
                comp.append(tuple(x.co))
                for e in x.link_edges:
                    o = e.other_vert(x)
                    if o.index not in seen:
                        seen.add(o.index)
                        stack.append(o)
            if len(comp) >= 4:
                islands.append(comp)
        bm.free()
        if len(islands) <= 1:
            return None
        groups = [np.array(c, dtype=float) for c in islands]
        lo = np.array([g.min(0) for g in groups])
        hi = np.array([g.max(0) for g in groups])
        # 1) a piece joins a bigger piece when at least half of its own
        #    bounding box lies inside that piece's box (a cap or leaf tucked
        #    into a plant).  Boxes are the ORIGINAL loose parts' boxes, never
        #    grown ones, so stalks between two plants cannot chain the plants
        #    into one hull.  Neighbouring plants keep their own hulls.
        def _vol(a, b):
            return np.prod(np.maximum(b - a, 1e-6), axis=-1)

        vols = _vol(lo, hi)
        host = list(range(len(groups)))
        for i in range(len(groups)):
            ilo = np.maximum(lo, lo[i])
            ihi = np.minimum(hi, hi[i])
            inter = np.where(np.all(ihi > ilo, axis=1), _vol(ilo, ihi), 0.0)
            frac = inter / vols[i]
            frac[(vols <= vols[i])] = 0.0      # only a bigger piece can host
            j = int(np.argmax(frac))
            if frac[j] >= 0.5:
                host[i] = j

        def _root(k):
            while host[k] != k:
                k = host[k]
            return k

        members = {}
        for i in range(len(groups)):
            members.setdefault(_root(i), []).append(i)
        groups = [np.vstack([groups[k] for k in idx]) for idx in members.values()]
        lo = np.array([g.min(0) for g in groups])
        hi = np.array([g.max(0) for g in groups])
        # 1b) one hull per PLANT, not per leaf cluster. GSBush04 (2026-11-15):
        #     a woody core plus 31 floating leaf clusters became 32 hulls, some
        #     under 10 units. Vanilla (195 Landscape\Plants NIFs measured): no
        #     plant has more than 4 collision bodies, almost all have 1, never on
        #     the leaves; bushes get one simple hull round the core, smaller than
        #     the foliage (deadshrubGS01: a 170-unit box in a 400-unit bush).
        #       - foliage: a piece whose bottom is up in the crown of a taller
        #         piece close by (higher than a quarter of that piece's height,
        #         within half its height sideways) gets no hull;
        #       - a side shoot (a grounded piece at most half as tall as a plant
        #         whose footprint it overlaps) joins that plant's hull;
        #       - every other grounded piece is its own plant, unless it is too
        #         small to block anyone (under 48 units, or under a fifth of the
        #         tallest plant): then no hull, like grass.
        #     Separate stalks of similar height keep separate hulls, so a dense
        #     cluster never becomes one wall again.
        kept = MeshHelpers._plants_only(groups, cobj)
        if kept is not None:
            groups = kept
            lo = np.array([g.min(0) for g in groups])
            hi = np.array([g.max(0) for g in groups])
            if len(groups) == 1:
                return [groups[0].tolist()]
        # 2) cap the count: join the pair whose shared box grows the least
        while len(groups) > max_pieces:
            vol = np.prod(np.maximum(hi - lo, 1e-6), axis=1)
            ulo = np.minimum(lo[:, None, :], lo[None, :, :])
            uhi = np.maximum(hi[:, None, :], hi[None, :, :])
            cost = np.prod(np.maximum(uhi - ulo, 1e-6), axis=2) - vol[:, None] - vol[None, :]
            np.fill_diagonal(cost, np.inf)
            a, b = np.unravel_index(np.argmin(cost), cost.shape)
            a, b = min(a, b), max(a, b)
            groups[a] = np.vstack([groups[a], groups[b]])
            lo[a] = groups[a].min(0)
            hi[a] = groups[a].max(0)
            del groups[b]
            lo = np.delete(lo, b, axis=0)
            hi = np.delete(hi, b, axis=0)
        if len(groups) <= 1:
            return None
        groups.sort(key=lambda g: -float(np.prod(np.maximum(g.max(0) - g.min(0), 1e-6))))
        return [g.tolist() for g in groups]

    @staticmethod
    def _hull_volume(points):
        """Volume of the convex hull of *points* (0 when degenerate)."""
        bm = bmesh.new()
        try:
            for p in points:
                bm.verts.new(p)
            if len(bm.verts) < 4:
                return 0.0
            bmesh.ops.convex_hull(bm, input=bm.verts[:])
            return abs(bm.calc_volume())
        except Exception:
            return 0.0
        finally:
            bm.free()

    @staticmethod
    def _split_arched_pieces(piece_points, max_total: int = 64):
        """Added 2026-11-17 (GSMuckPool_L01 fungus trees: roots that lie on the ground and curl up at the end
        got one hull each, a tall slanted wedge from the trunk out to the raised tip that blocks walking over
        the root). A piece that lies mostly flat (long axis less than 60 degrees from level) and is long
        (at least 3x its thickness) is cut in two across its long axis when the two halves' hulls together
        are under 80% of the whole hull -- the sign of a curl or arch. Repeated on each half (at most three
        times, so up to 8 parts per piece). Straight roots, upright stalks and compact pieces keep their one
        hull. Returns (new point lists, number of pieces split)."""
        import numpy as np
        out, n_split = [], 0

        def _split(P, depth):
            nonlocal n_split
            P = np.asarray(P, dtype=float)
            if depth >= 3 or len(P) < 16:
                return [P]
            C = P - P.mean(0)
            try:
                _u, sv, vt = np.linalg.svd(C, full_matrices=False)
            except Exception:
                return [P]
            ax = vt[0]
            t = C @ ax
            length = float(np.ptp(t))
            thick = float(max(np.ptp(C @ vt[1]), 1e-9))
            if depth == 0 and (abs(ax[2]) > 0.866 or length < 3.0 * thick):
                return [P]
            # deeper cuts: stop when the part is no longer than twice its thinnest extent (the tube itself)
            if depth > 0 and length < 2.0 * float(np.ptp(C @ vt[2])):
                return [P]
            mid = float(np.median(t))
            ov = 0.02 * length                      # halves overlap a little: no gap between hulls
            A, B = P[t <= mid + ov], P[t >= mid - ov]
            if len(A) < 8 or len(B) < 8:
                return [P]
            whole = MeshHelpers._hull_volume(P)
            if whole <= 0 or (MeshHelpers._hull_volume(A) + MeshHelpers._hull_volume(B)) >= 0.8 * whole:
                return [P]
            if depth == 0:
                n_split += 1
            return _split(A, depth + 1) + _split(B, depth + 1)

        for pts in piece_points:
            parts = _split(pts, 0)
            out.extend(p.tolist() if hasattr(p, 'tolist') else p for p in parts)
        if len(out) > max_total:
            return piece_points, 0
        return out, n_split

    @staticmethod
    def _plants_only(groups, cobj=None):
        """Point arrays of the pieces that should get a hull, or None when nothing is dropped or merged.
        See the 1b) comment in _collision_piece_points."""
        import numpy as np
        groups = [np.asarray(g, dtype=float) for g in groups]
        if len(groups) <= 1:
            return None
        lo = np.array([g.min(0) for g in groups])
        hi = np.array([g.max(0) for g in groups])
        ht = hi[:, 2] - lo[:, 2]

        def _xy_gap(a, b):
            d = np.maximum(0.0, np.maximum(lo[a, :2] - hi[b, :2], lo[b, :2] - hi[a, :2]))
            return float(np.hypot(*d))

        floating = set()
        for i in range(len(groups)):
            for j in range(len(groups)):
                if i != j and ht[j] > ht[i] and lo[i, 2] > lo[j, 2] + 0.25 * ht[j] \
                        and _xy_gap(i, j) <= 0.5 * ht[j]:
                    floating.add(i)
                    break
        grounded = sorted((i for i in range(len(groups)) if i not in floating), key=lambda i: -ht[i])
        if not grounded:
            return None
        # 48 game units; a model imported in metres (whole model under 20
        # units tall) is ~70x smaller (1 m = 69.99 game units)
        unit = 1.0 if float(hi[:, 2].max() - lo[:, 2].min()) >= 20.0 else 1.0 / 69.99
        floor = max(48.0 * unit, 0.2 * float(ht[grounded[0]]))
        plants, members = [], {}
        for i in grounded:
            host = None
            for p in plants:
                overlap = np.all(lo[i, :2] <= hi[p, :2]) and np.all(hi[i, :2] >= lo[p, :2])
                if overlap and ht[i] <= 0.5 * ht[p]:
                    host = p
                    break
            if host is not None:
                members[host].append(i)
            elif ht[i] >= floor:
                plants.append(i)
                members[i] = [i]
        if not plants or (len(plants) == len(groups)):
            return None
        if cobj is not None:
            cobj["fo4_collision_foliage_dropped"] = len(groups) - sum(len(m) for m in members.values())
        return [np.vstack([groups[k] for k in members[p]]) for p in plants]

    @staticmethod
    def _is_tree_like(obj, collision_type=None):
        """A tree or tree-sized plant (by collision type, wind type or name)."""
        if str(collision_type or "").upper() == 'TREE':
            return True
        if str(obj.get("fo4_wind_type", "")).upper() == 'TREE':
            return True
        if str(getattr(obj, "fo4_collision_type", "")).upper() == 'TREE':
            return True
        return "tree" in obj.name.lower()

    @staticmethod
    def _stalk_leaf_points(cobj):
        """Stalk + leaf blades plant (GSFungusSpore11, 2026-12-10): hull pieces for the stalk (in height
        bands) and for the root end of each blade only, so blade ends stay open. Returns None unless ALL hold:
        - one separate piece (the stalk) starts at the ground, spans >= 35% of the plant's height and is
          slender (its widest side <= 35% of its height);
        - >= 6 other pieces are blades (thinnest PCA axis < 30% of the longest: curved blades measure 0.14-0.27, caps/blobs ~0.35+) holding >= 70% of the
          non-stalk vertices;
        - every blade starts within 8% of the plant height of the stalk."""
        import numpy as np
        islands = MeshHelpers._raw_islands(cobj)
        if not islands or len(islands) < 7:
            return None
        isl = [np.asarray(p, dtype=float) for p in islands if len(p) >= 20]
        if len(isl) < 7:
            return None
        allp = np.vstack(isl)
        zmin, zmax = allp[:, 2].min(), allp[:, 2].max()
        H = zmax - zmin
        if H <= 0:
            return None
        ground = [p for p in isl if p[:, 2].min() <= zmin + 0.05 * H]
        if not ground:
            return None
        stalk = max(ground, key=lambda p: np.ptp(p[:, 2]))
        sh = np.ptp(stalk[:, 2])
        if sh < 0.35 * H or max(np.ptp(stalk[:, 0]), np.ptp(stalk[:, 1])) > 0.35 * sh:
            return None
        others = [p for p in isl if p is not stalk]
        blades = []
        for p in others:
            c = p - p.mean(0)
            s = np.linalg.svd(c, compute_uv=False)
            if s[0] > 0 and s[-1] / s[0] < 0.30:
                blades.append(p)
        if len(blades) < 6 or sum(len(b) for b in blades) < 0.7 * sum(len(p) for p in others):
            return None
        pieces = []
        # stalk in height bands (a bent stalk stays tight), bands overlap slightly so there is no gap
        nb = max(1, int(np.ceil(sh / (0.25 * H))))
        z0 = stalk[:, 2].min(); step = sh / nb
        for k in range(nb):
            lo, hi = z0 + k * step - 0.02 * H, z0 + (k + 1) * step + 0.02 * H
            band = stalk[(stalk[:, 2] >= lo) & (stalk[:, 2] <= hi)]
            if len(band) >= 4:
                pieces.append([tuple(v) for v in band])
        for b in blades:
            d = np.linalg.norm(b[:, None, :] - stalk[None, ::max(1, len(stalk) // 400), :], axis=2).min(1)
            if d.min() > 0.08 * H:
                return None
            base = b[d.argmin()]
            reach = 0.25 * np.linalg.norm(np.ptp(b, 0))
            keep = b[np.linalg.norm(b - base, axis=1) <= reach]
            if len(keep) >= 4:
                pieces.append([tuple(v) for v in keep])
        return pieces or None

    @staticmethod
    def _tree_core_points(cobj, max_pieces: int = 12):
        """Point lists for compact hulls around a tree's woody core (trunk,
        thick limbs, root flare), or None when no core is found. See
        tree_structure for how the core is found and what vanilla does."""
        try:
            from . import tree_structure as _ts
        except ImportError:
            import tree_structure as _ts
        me = cobj.data
        verts = [tuple(v.co) for v in me.vertices]
        faces = [tuple(p.vertices) for p in me.polygons]
        if len(faces) < 8:
            return None
        pieces = _ts.core_collision_pieces(verts, faces, max_pieces=max_pieces)
        if not pieces:
            return None
        cobj["fo4_collision_tree_core"] = True
        return pieces

    @staticmethod
    def _auto_collision_points(obj, collision_obj, geometry, compound_parts):
        """Pick hull inputs on the collision copy after rotation and scale are baked."""
        import numpy as np

        from .export_helpers import ExportHelpers
        from .mesh_inspector import BodyType

        # The modeled blades in the 5.6.1 stalk case read as SOLID_3D.
        # Keep its fitted stalk and blade roots ahead of the loose-piece rule.
        if geometry.body_type == BodyType.SOLID_3D:
            stalk = MeshHelpers._stalk_leaf_points(collision_obj)
            if stalk:
                return stalk, "Stalk and blade-root hulls (leaf ends open)"

        body_only = geometry.body_type == BodyType.SOLID_WITH_CARDS
        islands = MeshHelpers._raw_islands(
            collision_obj, face_ids=geometry.body_faces if body_only else None)
        if body_only or len(islands) > 1:
            pieces = [p for p in islands if np.linalg.matrix_rank(np.asarray(p) - p[0]) == 3]
            if not pieces:
                raise ValueError("The inspected body has no volumetric piece to hull")
            method = "Body-only convex hulls (cards excluded)" if body_only else "One convex hull per loose piece"
            return pieces, method

        # At 512 game units in bounding diameter, the sampled collidable
        # vanilla plants start favoring concave meshes over single hulls.
        # Approximate those shapes with overlapping FO4 convex parts.
        scale = obj.get("fo4_unit_scale")
        if not scale:
            scale = (1.0 if obj.get("fo4_source_nif")
                     else ExportHelpers._infer_fo4_scale_for_untagged(obj) or 1.0)
        low, high = map(Vector, geometry.bounds)
        center = (low + high) * 0.5
        diameter = 2 * max(((obj.matrix_world @ v.co) - center).length
                           for v in obj.data.vertices) * scale
        if diameter >= 512 and compound_parts > 1:
            coords = [v.co.copy() for v in collision_obj.data.vertices]
            ranges = [(min(v[i] for v in coords), max(v[i] for v in coords)) for i in range(3)]
            axis = max(range(3), key=lambda i: ranges[i][1] - ranges[i][0])
            edges = [(coords[a], coords[b]) for a, b in (e.vertices for e in collision_obj.data.edges)]
            start, end = ranges[axis]
            step = (end - start) / compound_parts
            pieces = []
            for i in range(compound_parts):
                lower, upper = start + (i - 0.02) * step, start + (i + 1.02) * step
                points = [v for v in coords if lower <= v[axis] <= upper]
                # Include crossings so even coarse geometry reaches each boundary.
                for a, b in edges:
                    for cut in (lower, upper):
                        if min(a[axis], b[axis]) < cut < max(a[axis], b[axis]):
                            points.append(a.lerp(b, (cut - a[axis]) / (b[axis] - a[axis])))
                if points and np.linalg.matrix_rank(np.asarray(points) - tuple(points[0])) == 3:
                    pieces.append(points)
            if len(pieces) > 1:
                return pieces, "Compound convex hulls"
        return None, "Convex Hull"

    @staticmethod
    def add_collision_mesh(obj, simplify_ratio: float = None, collision_type: str = 'DEFAULT',
                           *, auto_geometry=None, auto_compound_parts=4, auto_loose_solids=False):
        """Add a collision mesh for *obj* and return the new object.

        ``collision_type`` is one of ``MeshHelpers.COLLISION_TYPES``; meshes marked
        ``NONE``, ``GRASS`` or ``MUSHROOM`` are skipped.  If ``simplify_ratio`` is
        ``None`` the helper chooses a reasonable default based on the collision
        type.

        The generated collision object is:
        - Named ``UCX_{obj.name}`` (Fallout 4 / FBX collision naming convention)
        - Built as a convex hull so it is always a closed, manifold surface
        - Parented to *obj* so they travel together on export
        - Stripped of all materials and vertex groups (collision must be invisible)
        - Triangulated ready for FO4 NIF BSTriShape geometry
        - Configured as a static Rigid Body so the NIF exporter emits Havok nodes
        """
        if obj.type != 'MESH':
            return None

        # record presets on source object
        obj.fo4_collision_type = collision_type
        sound = MeshHelpers._SOUND_PRESETS.get(collision_type)
        weight = MeshHelpers._WEIGHT_PRESETS.get(collision_type)
        if sound is not None:
            obj["fo4_collision_sound"] = sound
        if weight is not None:
            obj["fo4_collision_weight"] = weight

        # skip types that shouldn't have collision
        if collision_type in ('NONE', 'GRASS', 'MUSHROOM'):
            return None

        # A new skin dropped over a model that already has its own collision
        # (a vanilla building: walls, door openings, NavCut boxes). One closed
        # hull round the skin sealed every door of GSShackMetalPrefabCompleteLg01
        # (2026-11-16). Leave the existing collision alone instead.
        _inside = MeshHelpers._existing_collision_inside(obj)
        _skin_pieces = None
        if _inside:
            # Skin over a building (own case, 2026-11-16, confirmed in game on
            # GSShackMetalPrefabCompleteLg01): the building keeps its collision;
            # the skin gets small hulls outside the walls, doorways kept clear.
            _skin_pieces, _skin_report, _old_shells = MeshHelpers._skin_over_building_pieces(obj, _inside)
            obj["fo4_collision_skin_report"] = _skin_report
            if not _skin_pieces:
                obj["fo4_collision_skipped"] = _skin_report
                raise MeshHelpers.CollisionNotAdded(
                    f"'{obj.name}' covers a building that has its own collision. {_skin_report} "
                    "No collision was added, so no door can be sealed; the building's collision is kept "
                    "(it is put back exactly on export).")
            for _sh in _old_shells:                 # an old single hull round the whole skin seals the doors
                bpy.data.objects.remove(_sh, do_unlink=True)

        # pick a default simplification if not specified
        if simplify_ratio is None:
            simplify_ratio = MeshHelpers._TYPE_DEFAULT_RATIOS.get(collision_type, 0.25)

        # remove any previously generated collision mesh for this object so we
        # don't accumulate duplicates on repeated calls.
        # Check both parented children (new style) and scene siblings (old style).
        ucx_name = f"UCX_{obj.name}"
        legacy_name = f"{obj.name}_COLLISION"
        for o in list(obj.children):
            if o.get("fo4_collision") or o.name in (ucx_name, legacy_name):
                bpy.data.objects.remove(o, do_unlink=True)
        for scene in getattr(obj, 'users_scene', []):
            for o in list(scene.objects):
                if o is obj:
                    continue
                if o.name in (ucx_name, legacy_name):
                    bpy.data.objects.remove(o, do_unlink=True)

        # make sure we're operating on a clean selection
        bpy.ops.object.select_all(action='DESELECT')
        obj.select_set(True)
        bpy.context.view_layer.objects.active = obj
        bpy.ops.object.duplicate()

        collision_obj = bpy.context.active_object

        # See the matching comment in advanced_mesh_helpers.generate_lod_chain --
        # bpy.ops.object.duplicate() only copies mesh data independently if the
        # user's own "Duplicate Data > Mesh" preference is enabled; force it
        # regardless so the decimation/bmesh rebuild below can never mutate
        # the source object's mesh data.
        if collision_obj.data.users > 1:
            collision_obj.data = collision_obj.data.copy()

        # Fallout 4 collision naming convention: UCX_ prefix (recognised by the
        # NIF exporter and standard FBX-to-NIF pipelines)
        collision_obj.name = ucx_name

        # mark so exporters can identify and skip it as a visual mesh
        collision_obj["fo4_collision"] = True
        collision_obj.fo4_collision_type = collision_type
        obj.fo4_collision_type = collision_type

        # Match collision_from_lod_mesh's PYN_GAME tagging for consistency
        # (a direct PyNifly export of either object should always target FO4).
        collision_obj["PYN_GAME"] = "FO4"
        obj["PYN_GAME"] = "FO4"

        # copy sound / weight presets
        if sound is not None:
            collision_obj["fo4_collision_sound"] = sound
            obj["fo4_collision_sound"] = sound
        if weight is not None:
            collision_obj["fo4_collision_weight"] = weight
            obj["fo4_collision_weight"] = weight

        # collision meshes must have NO materials or textures – they are purely
        # for physics and should be invisible in-game
        collision_obj.data.materials.clear()

        # vertex groups are not meaningful on a collision mesh and can confuse
        # some exporters; strip them
        collision_obj.vertex_groups.clear()

        # Make the collision object active so operators below work on it.
        bpy.ops.object.select_all(action='DESELECT')
        collision_obj.select_set(True)
        bpy.context.view_layer.objects.active = collision_obj

        # Apply scale and rotation so the convex hull reflects the true world-
        # space shape of the source mesh.  Location is left as-is so the
        # collision object stays co-located with the source.
        bpy.ops.object.transform_apply(location=False, rotation=True, scale=True)

        # Auto collision, body with leaf cards (Claude 2026-12-14 review of Codex's draft): drop the CARD faces from the
        # collision copy, then run every proven shape rule below on the body that is left (mushroom clumps, loose
        # pieces, stalk + blades, tree core...). Codex's per-island draft gave 371 hulls on GSFungusStock02; the old
        # Convex Hull path wrapped the leaves in one hull.
        _auto_tag = None
        if auto_geometry is not None:
            from .mesh_inspector import BodyType as _BT
            if auto_geometry.body_type == _BT.SOLID_WITH_CARDS and auto_geometry.card_faces:
                _bm = bmesh.new()
                _bm.from_mesh(collision_obj.data)
                _bm.faces.ensure_lookup_table()
                _cards = [_bm.faces[i] for i in auto_geometry.card_faces if i < len(_bm.faces)]
                bmesh.ops.delete(_bm, geom=_cards, context='FACES')
                _loose = [v for v in _bm.verts if not v.link_faces]
                bmesh.ops.delete(_bm, geom=_loose, context='VERTS')
                _bm.to_mesh(collision_obj.data)
                _bm.free()
                collision_obj.data.update()
                _auto_tag = "Body-only convex hulls (cards excluded) + existing shape rules"
            # from here on: the proven path, on the body-only copy. Exception (Claude 2026-12-14): the Auto
            # loose-solid-pieces case (_loose_solid_count, chosen by the operator) keeps one hull per piece.
            if not (auto_loose_solids and auto_geometry.body_type == _BT.SOLID_3D):
                auto_geometry = None

        # A mesh made of separate pieces (several plants merged into one
        # object) gets one hull per clump, not one hull around all of them.
        # Each extra piece is its own UCX_<name>_NN child; the exporter gives
        # every piece its own collision node + physics system.
        if _skin_pieces:
            # points are world space; the collision copy keeps only its location
            _loc = collision_obj.matrix_world.translation
            piece_points = [[(p[0] - _loc.x, p[1] - _loc.y, p[2] - _loc.z) for p in pc] for pc in _skin_pieces]
            obj["fo4_collision_pieces"] = len(piece_points)
        elif auto_geometry is not None:
            try:
                piece_points, auto_method = MeshHelpers._auto_collision_points(
                    obj, collision_obj, auto_geometry, auto_compound_parts)
                _auto_tag = _auto_tag or auto_method
            except Exception:
                failed_mesh = collision_obj.data
                bpy.data.objects.remove(collision_obj, do_unlink=True)
                if failed_mesh.users == 0:
                    bpy.data.meshes.remove(failed_mesh)
                bpy.context.view_layer.objects.active = obj
                obj.select_set(True)
                raise
        else:
            try:
                piece_points = MeshHelpers._collision_piece_points(collision_obj)
            except Exception as exc:
                print(f"[FO4 Add-on] collision piece split skipped: {exc}")
                piece_points = None
        # Added 2026-12-10 (GSFungusSpore11 in GSDrainageFlowSTR03): a thin stalk with big separate leaf
        # blades fanning out from it. One hull per blade (and before that, one hull round the whole plant)
        # walled off ~1,600 units around a plant whose leaf ends should let the player walk by. Chosen only
        # by the strict stalk + blades shape check in _stalk_leaf_points; every other mesh keeps the
        # result it had before.
        _stalk_leaves = False
        if auto_geometry is None and not _skin_pieces:
            try:
                _sl = MeshHelpers._stalk_leaf_points(collision_obj)
                if _sl:
                    piece_points = _sl
                    _stalk_leaves = True
                    obj["fo4_collision_stalk_leaves"] = len(_sl)
            except Exception as exc:
                print(f"[FO4 Add-on] stalk + leaf blade collision skipped: {exc}")
        # Mushrooms: a hull per clump still fills the space under each cap, so
        # a big mushroom gets one hull for its stem and one for its cap
        # (GSFungs01, 2026-11-14: 12 mushrooms in one hull -> 24 hulls; the
        # player walks between them and under the caps). Vanilla's big fungal
        # trees use mesh collision for the same reason, which PyNifly cannot
        # write safely (empty search tree crashes the Creation Kit).
        # (skipped for the stalk + blades case above: "Spore" names count as mushroom-like, 2026-12-10)
        if (auto_geometry is None and not _skin_pieces and not _stalk_leaves
                and MeshHelpers._is_mushroom_like(obj)):
            try:
                # every separate piece on its own: the clump merge above joins mushrooms
                # whose boxes overlap, and a merged group of stems cannot be split
                base = MeshHelpers._raw_islands(collision_obj) or [[tuple(v.co) for v in collision_obj.data.vertices]]
                # same plant rule as above: no hulls on caps' loose bits, foliage or tiny stalks
                plants = MeshHelpers._plants_only(base, collision_obj)
                if plants is not None:
                    base = [p.tolist() for p in plants]
                split, n_split = MeshHelpers._mushroom_split(base)
                # Added 2026-12-15 (Billy: our mushrooms are person- to tree-sized), Large Mushroom type ONLY: a
                # hand-built mushroom is often a separate stem + cap whose pieces overlap. Neither piece alone is
                # mushroom-shaped, so the split above finds nothing and one hull fills the space under the cap.
                # The plant rule also drops a flat separate cap as a "loose bit", so the stem got a hull and the
                # cap none (measured on a stem + cap test mushroom: 892 + 844 points -> only the 892-point stem).
                # Retry on the raw pieces grouped by overlapping boxes (each stem with its own cap), all kept.
                # Every other type keeps its earlier result.
                if not n_split and collision_type == 'MUSHROOM_LARGE':
                    raw = MeshHelpers._raw_islands(collision_obj)
                    if len(raw) >= 2:
                        split2, n_split2 = MeshHelpers._mushroom_split(MeshHelpers._group_overlapping(raw))
                        if n_split2:
                            split, n_split = split2, n_split2
                if n_split:
                    piece_points = split
                    obj["fo4_collision_mushrooms"] = n_split
            except Exception as exc:
                print(f"[FO4 Add-on] mushroom stem/cap split skipped: {exc}")
        # A tree that is one piece (trunk and leaves fused, typical of AI-made
        # trees) would get one hull over the whole canopy: an invisible wall
        # around the leaves. Vanilla trees collide with the woody parts only
        # (fungal trees ~9 hulls along trunk, roots and crown; burnt tree one
        # tight trunk hull), so hull the woody core in compact parts instead.
        if auto_geometry is None and not piece_points and MeshHelpers._is_tree_like(obj, collision_type):
            try:
                piece_points = MeshHelpers._tree_core_points(collision_obj)
                if piece_points:
                    obj["fo4_collision_tree_core"] = len(piece_points)
            except Exception as exc:
                print(f"[FO4 Add-on] tree core collision skipped: {exc}")
                piece_points = None
        # arching roots / curled pieces lying on the ground: shorter hulls along them (2026-11-17)
        if auto_geometry is None and piece_points and not _skin_pieces:
            try:
                _pp, _n_arch = MeshHelpers._split_arched_pieces(piece_points)
                if _n_arch:
                    piece_points = _pp
                    obj["fo4_collision_arched_split"] = _n_arch
            except Exception as exc:
                print(f"[FO4 Add-on] arched piece split skipped: {exc}")
        hull_objs = [collision_obj]
        if piece_points:
            for k in range(1, 100):
                stale = bpy.data.objects.get(f"{ucx_name}_{k:02d}")
                if stale is None:
                    break
                bpy.data.objects.remove(stale, do_unlink=True)
            for i, pts in enumerate(piece_points):
                if i == 0:
                    pobj = collision_obj
                else:
                    pobj = collision_obj.copy()
                    pobj.data = collision_obj.data.copy()
                    for coll in collision_obj.users_collection:
                        coll.objects.link(pobj)
                    pobj.name = f"{ucx_name}_{i:02d}"
                    hull_objs.append(pobj)
                pbm = bmesh.new()
                for p in pts:
                    pbm.verts.new(p)
                pbm.to_mesh(pobj.data)
                pbm.free()
            obj["fo4_collision_pieces"] = len(hull_objs)
        elif "fo4_collision_pieces" in obj:
            del obj["fo4_collision_pieces"]

        for collision_obj in hull_objs:
            MeshHelpers._finish_collision_hull(
                obj, collision_obj, collision_type, simplify_ratio,
                decimate=not piece_points)

        collision_obj = hull_objs[0]
        if _auto_tag:
            collision_obj["fo4_collision_auto_method"] = "Building skin hulls" if _skin_pieces else _auto_tag
        # PyNifly's REAL collision-discovery mechanism (nif/collision.py,
        # export_collisions()) does NOT look at parenting or the UCX_ name
        # prefix at all -- it only checks for a COPY_TRANSFORMS constraint
        # targeting the collision object, or this exact custom property.
        # Without it, PyNifly silently exports with no collision at all (no
        # error, no warning) despite the collision object being correctly
        # selected and named -- confirmed by reading PyNifly's own exporter
        # source directly after a parented-only UCX_ object produced no
        # collision in the exported file.  (Extra pieces are found by
        # ExportHelpers._find_collision_meshes and attached after export.)
        obj["pynCollisionTarget"] = collision_obj.name

        # restore original object as active/selected
        bpy.ops.object.select_all(action='DESELECT')
        bpy.context.view_layer.objects.active = obj
        obj.select_set(True)

        return collision_obj

    @staticmethod
    def _finish_collision_hull(obj, collision_obj, collision_type, simplify_ratio,
                               decimate=True):
        """Turn *collision_obj*'s geometry into a parented FO4 convex hull."""
        bpy.ops.object.select_all(action='DESELECT')
        collision_obj.select_set(True)
        bpy.context.view_layer.objects.active = collision_obj

        # Optional pre-pass: reduce vertex count with Decimate so very high-poly
        # sources produce a simpler convex hull.  Skip when simplify_ratio is 1.0
        # (no simplification requested) to avoid an unnecessary modifier apply.
        if decimate and simplify_ratio < 1.0:
            modifier = collision_obj.modifiers.new(name="Decimate", type='DECIMATE')
            modifier.ratio = simplify_ratio
            bpy.ops.object.modifier_apply(modifier="Decimate")

        # Build a clean convex hull with bmesh.  A convex hull is always a
        # closed, watertight, manifold surface – exactly what Havok physics
        # (bhkConvexVerticesShape / bhkMoppBvTreeShape) requires for FO4.
        # Unlike raw Decimate output, it can never have non-manifold edges.
        bm = bmesh.new()
        bm.from_mesh(collision_obj.data)

        # Merge vertices that are nearly coincident to heal seams from the
        # original mesh before building the hull.  0.001 BU ≈ 0.07 mm at FO4
        # scale (1 BU = 1 game unit ≈ 7 cm) – tight enough to catch floating-
        # point seams without merging intentionally distinct vertices.
        bmesh.ops.remove_doubles(bm, verts=bm.verts, dist=0.001)
        bm.verts.ensure_lookup_table()

        # Build the convex hull; keep only the outer hull surface geometry.
        result = bmesh.ops.convex_hull(bm, input=bm.verts)
        # geom_interior  – geometry that ended up inside the hull
        # geom_unused    – geometry that wasn't part of the hull at all
        # bmesh.ops.delete with context='VERTS' only processes BMVert objects
        # and silently ignores BMEdge/BMFace entries, so filter explicitly to
        # avoid leaving orphaned interior faces that would corrupt the shape.
        # The two lists are not guaranteed disjoint -- confirmed via a real
        # crash ("geom: found the same (BMVert/BMEdge/BMFace) used multiple
        # times") once an element appeared in both -- so de-dupe with
        # dict.fromkeys() (order-preserving, BMesh elements hash by
        # identity) before filtering to BMVert.
        geom_to_delete = list(dict.fromkeys(
            result.get('geom_interior', []) + result.get('geom_unused', [])))
        verts_to_del = [g for g in geom_to_delete if isinstance(g, bmesh.types.BMVert)]
        if verts_to_del:
            bmesh.ops.delete(bm, geom=verts_to_del, context='VERTS')

        # Triangulate – FO4 BSTriShape / NIF geometry requires triangles only.
        bmesh.ops.triangulate(bm, faces=bm.faces[:])

        # Recalculate face normals consistently outward.  recalc_face_normals
        # re-orients winding for a closed surface so all normals face out –
        # bhkConvexVerticesShape in FO4 NIFs requires outward-facing normals to
        # correctly compute the supporting half-spaces.  normal_update() then
        # refreshes the cached per-vertex normals.
        bmesh.ops.recalc_face_normals(bm, faces=bm.faces[:])
        bm.normal_update()

        bm.to_mesh(collision_obj.data)
        bm.free()
        collision_obj.data.update()

        # Fallout 4's bhkConvexVerticesShape supports at most 256 vertices,
        # but this shape can also be exported as a compressed_mesh (when
        # collision_type == 'BUILDING'), whose real hard limit is 255 --
        # confirmed via a real PyNifly export crash: "pack_compressed_mesh:
        # max 255 verts per section". _enforce_vert_limit_hull verifies and
        # iterates rather than trusting a single decimate pass to land
        # under the limit (Blender's Decimate ratio is approximate and can
        # overshoot by a few verts).
        MeshHelpers._enforce_vert_limit_hull(collision_obj, limit=255)

        # parent collision mesh to the source object so they are exported as a
        # unit.  Clear parent inverse so the collision sits at the same world
        # position as the original.
        MeshHelpers._parent_keep_world(collision_obj, obj)

        # Configure as a static Rigid Body so the Niftools NIF exporter can
        # emit the correct bhkCollisionObject / bhkRigidBody nodes for FO4.
        # The operation may not be available in every context; wrap in try/except.
        try:
            bpy.ops.object.select_all(action='DESELECT')
            collision_obj.select_set(True)
            bpy.context.view_layer.objects.active = collision_obj
            bpy.ops.rigidbody.object_add()
            collision_obj.rigid_body.type = 'PASSIVE'
            # FINAL uses the evaluated mesh.  All mesh processing (Decimate +
            # convex hull) has already been baked into the object data, so FINAL
            # and BASE are equivalent here, but FINAL is the safer default.
            collision_obj.rigid_body.mesh_source = 'FINAL'
            # Real static architecture (verified against real
            # NCA2x1Wall01.nif/DecoBaseA1x1Wall01.nif/MetalIntFloor1x1Mid01.nif
            # via PyNifly) uses a concave-capable mesh-based Havok shape, not a
            # convex hull -- a convex hull would wrongly seal openings like a
            # wall corner or a window/door cutout. Only the genuinely dynamic/
            # movable test case (ModCrate.nif) used a convex hull.
            collision_obj.rigid_body.collision_shape = (
                'MESH' if collision_type == 'BUILDING' else 'CONVEX_HULL'
            )
            # PyNifly's real native-physics export path (nif/collision.py,
            # export_collision_object) branches on these two custom
            # properties, NOT on rigid_body.collision_shape above (that
            # Blender-native setting only affects Blender's own physics
            # preview) -- confirmed by reading PyNifly's exporter source
            # directly. Without pynRigidBody='bhkPhysicsSystem', PyNifly
            # falls back to an older collision path that doesn't reliably
            # attach as a real bhkNPCollisionObject at all. This is what
            # actually produces the correct concave/convex Havok shape.
            collision_obj['pynRigidBody'] = 'bhkPhysicsSystem'
            collision_obj['pynCollisionShapeType'] = (
                'compressed_mesh' if collision_type == 'BUILDING' else 'polytope'
            )
            MeshHelpers._set_havok_material(collision_obj, collision_type)
            # FO4 static collision: mass must be 0 so Niftools emits the
            # correct PASSIVE / FIXED motion-system flags.  Friction and
            # restitution are set per collision type so the in-game surface
            # feel matches the material (stone = high friction, low bounce;
            # wood = medium friction, some bounce; etc.).
            phys = MeshHelpers._TYPE_PHYSICS_PRESETS.get(
                collision_type,
                MeshHelpers._TYPE_PHYSICS_PRESETS['DEFAULT'],
            )
            collision_obj.rigid_body.mass        = 0.0
            collision_obj.rigid_body.friction    = phys['friction']
            collision_obj.rigid_body.restitution = phys['restitution']
        except Exception:
            # Physics operators unavailable in this context; skip silently.
            # The UCX_ naming and parent relationship still enable export.
            pass

        # Collision must render as wireframe-only, never as a solid mesh --
        # matches add_compound_collision's _apply_ucx_props and every other
        # collision object in the addon. Previously missing here, so a hull
        # generated by this specific function rendered as an opaque solid
        # shape instead of the usual see-through wire overlay.
        collision_obj.display_type = 'WIRE'
        collision_obj.hide_render = True

    @staticmethod
    def exact_collision_supported() -> bool:
        """True when the installed PyNifly can write a full mesh collision
        (search tree + many sections, PyNifly 28.1 and newer)."""
        try:
            from . import nif_roundtrip as _nrt
            return bool(_nrt.exact_collision_supported())
        except Exception:
            return False

    @staticmethod
    def add_custom_collision(obj, collision_type: str = 'BUILDING', keep_exact: bool = False):
        """Create a collision mesh that is an EXACT copy of *obj*'s geometry
        (only triangulated, never hulled or decimated).

        add_collision_mesh() always builds a convex hull, which is correct
        for simple solid props but wrong for anything with an opening --
        a cave mouth, a doorway, a tunnel -- since a hull seals every
        concavity shut. add_compound_collision() approximates concave shapes
        via convex decomposition, which needs the optional `vhacdx` package
        and otherwise falls back to a crude bounding-box split that has no
        idea where your openings actually are.

        This is the reliable alternative for exactly that case: the source
        mesh's own triangles become the collision shape, so any opening in
        the original mesh is an opening in the collision too, by
        construction -- no hull, no decomposition, no guessing. The
        trade-off is cost: mesh-shape Havok collision is heavier at runtime
        than a convex hull, so keep the source mesh's poly count reasonable
        before using this on anything large or highly detailed.

        Always exported as a native mesh (compressed_mesh) Havok shape,
        regardless of *collision_type* -- that flag only affects the
        friction/restitution/sound preset applied, not the shape.

        *keep_exact* (2026-12-22, the Exact Mesh button): keep every triangle
        and export them as a real mesh collision. 255 is the limit of one
        SECTION of a Havok mesh, not of the mesh: vanilla goes up to 389
        sections / 30,795 quads (InsReactorCore01.nif). Without it, or with a
        PyNifly older than 28.1, the earlier reduce-to-255 path runs.
        """
        if obj is None or obj.type != 'MESH':
            return None

        obj.fo4_collision_type = collision_type
        sound  = MeshHelpers._SOUND_PRESETS.get(collision_type)
        weight = MeshHelpers._WEIGHT_PRESETS.get(collision_type)
        if sound is not None:
            obj["fo4_collision_sound"] = sound
        if weight is not None:
            obj["fo4_collision_weight"] = weight

        # Remove any previously generated collision mesh for this object,
        # matching add_collision_mesh()'s de-dupe behaviour.
        ucx_name = f"UCX_{obj.name}"
        legacy_name = f"{obj.name}_COLLISION"
        for o in list(obj.children):
            if o.get("fo4_collision") or o.name in (ucx_name, legacy_name):
                bpy.data.objects.remove(o, do_unlink=True)
        for scene in getattr(obj, 'users_scene', []):
            for o in list(scene.objects):
                if o is obj:
                    continue
                if o.name in (ucx_name, legacy_name):
                    bpy.data.objects.remove(o, do_unlink=True)

        bpy.ops.object.select_all(action='DESELECT')
        obj.select_set(True)
        bpy.context.view_layer.objects.active = obj
        bpy.ops.object.duplicate()

        collision_obj = bpy.context.active_object

        # Force an independent mesh copy regardless of the user's "Duplicate
        # Data > Mesh" preference -- see the matching comment in
        # add_collision_mesh() above; without this, triangulating below could
        # mutate the source object's own geometry when that preference is off.
        if collision_obj.data.users > 1:
            collision_obj.data = collision_obj.data.copy()

        collision_obj.name = ucx_name
        collision_obj["fo4_collision"] = True
        collision_obj.fo4_collision_type = collision_type
        collision_obj["PYN_GAME"] = "FO4"
        obj["PYN_GAME"] = "FO4"
        if sound is not None:
            collision_obj["fo4_collision_sound"] = sound
        if weight is not None:
            collision_obj["fo4_collision_weight"] = weight

        # Collision meshes carry no materials/vertex groups -- purely physics.
        collision_obj.data.materials.clear()
        collision_obj.vertex_groups.clear()

        bpy.ops.object.select_all(action='DESELECT')
        collision_obj.select_set(True)
        bpy.context.view_layer.objects.active = collision_obj

        # Bake scale/rotation into the geometry so the collision shape
        # matches the source's true world-space silhouette. Location is left
        # as-is so the collision object stays co-located with the source.
        bpy.ops.object.transform_apply(location=False, rotation=True, scale=True)

        # Triangulate only -- Havok mesh shapes need triangles, but this
        # never changes the silhouette or closes any opening, unlike
        # Decimate or convex_hull. A very tight weld heals floating-point
        # seams from the source mesh without merging anything meaningful.
        bm = bmesh.new()
        bm.from_mesh(collision_obj.data)
        bmesh.ops.remove_doubles(bm, verts=bm.verts, dist=0.001)
        bmesh.ops.triangulate(bm, faces=bm.faces[:])
        bm.to_mesh(collision_obj.data)
        bm.free()
        collision_obj.data.update()

        # PyNifly's bhk_autopack.pack_compressed_mesh (the Havok shape type
        # this function always exports as) hard-asserts a maximum of 255
        # verts -- confirmed via a real crash on export: "pack_compressed_
        # mesh: max 255 verts per section (got 570)". Unlike
        # add_collision_mesh's convex-hull vert limit, this is NOT the
        # NIF/engine's own OBND-style soft limit -- it's a hard assertion
        # in the exporter that otherwise crashes the whole export outright
        # with no NIF written at all. Decimate down (verified/iterative,
        # not a single ratio pass -- see _enforce_vert_limit) if the
        # exact-copy geometry exceeds it; still far better at preserving
        # real openings (cave mouths, doorways -- the whole reason to use
        # this function over add_collision_mesh) than falling back to a
        # sealed convex hull would be, and this only engages for meshes
        # detailed enough to actually need it. IMPORTANT: for anything as
        # detailed as a real building (multiple doors/windows/trim pieces),
        # "detailed enough to actually need it" is the common case, not an
        # edge case -- 255 verts is a very low ceiling. When decimation
        # can't converge under it in time, this silently falls back to a
        # sealed convex hull (see _enforce_vert_limit_hull), which defeats
        # the entire point of this function (exact shape, openings kept
        # open) with nothing telling the caller it happened. Recorded here
        # so FO4_OT_AddCustomCollision can warn the user instead of
        # reporting a plain success for what is now just a hull.
        if keep_exact and MeshHelpers.exact_collision_supported():
            used_hull_fallback = False
            collision_obj["fo4_collision_exact"] = True      # read by nif_roundtrip at export
        else:
            used_hull_fallback = MeshHelpers._enforce_vert_limit(collision_obj, limit=255)
        collision_obj["fo4_collision_used_hull_fallback"] = used_hull_fallback

        MeshHelpers._parent_keep_world(collision_obj, obj)
        obj["pynCollisionTarget"] = collision_obj.name

        try:
            bpy.ops.object.select_all(action='DESELECT')
            collision_obj.select_set(True)
            bpy.context.view_layer.objects.active = collision_obj
            bpy.ops.rigidbody.object_add()
            collision_obj.rigid_body.type = 'PASSIVE'
            collision_obj.rigid_body.mesh_source = 'FINAL'
            # Always MESH -- an exact-geometry copy is the whole point of
            # this button, so it's never appropriate to hull it.
            collision_obj.rigid_body.collision_shape = 'MESH'
            collision_obj['pynRigidBody'] = 'bhkPhysicsSystem'
            collision_obj['pynCollisionShapeType'] = 'compressed_mesh'
            MeshHelpers._set_havok_material(collision_obj, collision_type)
            phys = MeshHelpers._TYPE_PHYSICS_PRESETS.get(
                collision_type, MeshHelpers._TYPE_PHYSICS_PRESETS['DEFAULT'])
            collision_obj.rigid_body.mass        = 0.0
            collision_obj.rigid_body.friction    = phys['friction']
            collision_obj.rigid_body.restitution = phys['restitution']
        except Exception:
            pass

        # Wireframe-only display, matching every other collision object in
        # the addon -- was missing here, so this specific button's output
        # rendered as a solid shape instead of a see-through wire overlay
        # (most visible on a cave/opening mesh, since this exact-geometry
        # collision is the one meant for those cases).
        collision_obj.display_type = 'WIRE'
        collision_obj.hide_render = True

        bpy.context.view_layer.objects.active = obj
        obj.select_set(True)
        collision_obj.select_set(False)

        return collision_obj

    @staticmethod
    def collision_from_lod_mesh(lod_obj, source_obj, collision_type: str = 'DEFAULT'):
        """Convert an already-simplified LOD mesh into a Fallout 4 collision mesh.

        This is the preferred way to create a collision mesh when a LOD chain
        already exists.  Because the lowest LOD is already decimated to ~10 %
        of the original polygon count, no further reduction is needed – only a
        convex hull is built from the LOD geometry.  This produces a tighter,
        more accurate collision shape than re-decimating the full-detail mesh.

        The resulting collision object is:
        - Named ``UCX_{source_obj.name}`` (FO4 / FBX collision naming convention)
        - A convex hull built from *lod_obj*'s evaluated geometry
        - Parented to *source_obj* so they travel together on export
        - Stripped of materials and vertex groups (collision must be invisible)
        - Configured as a static PASSIVE Rigid Body for Havok/NIF export
        - Capped at 256 vertices (FO4 bhkConvexVerticesShape engine limit)

        Parameters
        ----------
        lod_obj : bpy.types.Object
            The lowest LOD mesh object to use as the collision source geometry.
        source_obj : bpy.types.Object
            The full-detail (LOD0) mesh that the collision will be paired with.
        collision_type : str
            Collision category from ``MeshHelpers.COLLISION_TYPES`` (default 'DEFAULT').

        Returns
        -------
        bpy.types.Object or None
            The new collision object, or ``None`` on failure.
        """
        if lod_obj is None or lod_obj.type != 'MESH':
            return None
        if source_obj is None or source_obj.type != 'MESH':
            return None

        # record presets on source object
        source_obj.fo4_collision_type = collision_type
        sound = MeshHelpers._SOUND_PRESETS.get(collision_type)
        weight = MeshHelpers._WEIGHT_PRESETS.get(collision_type)
        if sound is not None:
            source_obj["fo4_collision_sound"] = sound
        if weight is not None:
            source_obj["fo4_collision_weight"] = weight

        # skip types that shouldn't have collision
        if collision_type in ('NONE', 'GRASS', 'MUSHROOM'):
            return None

        ucx_name = f"UCX_{source_obj.name}"
        legacy_name = f"{source_obj.name}_COLLISION"

        # remove any previously generated collision mesh for this object
        for o in list(source_obj.children):
            if o.get("fo4_collision") or o.name in (ucx_name, legacy_name):
                bpy.data.objects.remove(o, do_unlink=True)
        for scene in getattr(source_obj, 'users_scene', []):
            for o in list(scene.objects):
                if o is source_obj:
                    continue
                if o.name in (ucx_name, legacy_name):
                    bpy.data.objects.remove(o, do_unlink=True)

        # Duplicate the LOD mesh so we leave the original untouched.
        bpy.ops.object.select_all(action='DESELECT')
        lod_obj.select_set(True)
        bpy.context.view_layer.objects.active = lod_obj
        bpy.ops.object.duplicate()

        collision_obj = bpy.context.active_object
        collision_obj.name = ucx_name
        # See the matching comment in advanced_mesh_helpers.generate_lod_chain --
        # bpy.ops.object.duplicate() only copies mesh data independently if the
        # user's own "Duplicate Data > Mesh" preference is enabled; force it
        # regardless so the upcoming bmesh convex-hull rebuild (which writes
        # directly into collision_obj.data) can never mutate lod_obj's mesh.
        if collision_obj.data.users > 1:
            collision_obj.data = collision_obj.data.copy()

        # Mark so exporters can identify it as a collision/physics mesh.
        collision_obj["fo4_collision"] = True
        collision_obj.fo4_collision_type = collision_type

        # Stamp game target for PyNifly V25.14+.  PyNifly reads PYN_GAME to
        # select the output format; without it it defaults to SKYRIM, which
        # produces invalid NIF data for Fallout 4.
        collision_obj["PYN_GAME"] = "FO4"
        source_obj["PYN_GAME"] = "FO4"

        # copy sound / weight presets
        if sound is not None:
            collision_obj["fo4_collision_sound"] = sound
        if weight is not None:
            collision_obj["fo4_collision_weight"] = weight

        # Strip materials and vertex groups – collision must be invisible.
        collision_obj.data.materials.clear()
        collision_obj.vertex_groups.clear()

        # Apply scale and rotation so the convex hull reflects true world-space shape.
        bpy.ops.object.transform_apply(location=False, rotation=True, scale=True)

        # Build a clean convex hull with bmesh.  The LOD geometry is already
        # low-poly so no pre-decimation is required; just build the hull directly.
        bm = bmesh.new()
        bm.from_mesh(collision_obj.data)

        # Strip any loose vertices (not attached to a face) inherited from the
        # LOD source before hulling -- a decimated LOD can carry stray points
        # left behind by collapsed-away faces (see generate_lod_chain /
        # generate_lod_mesh), and feeding those into convex_hull alongside
        # real surface verts can leave the "hull" indistinguishable from the
        # raw input instead of a genuinely reduced closed shape.
        _loose = [v for v in bm.verts if not v.link_faces]
        if _loose:
            bmesh.ops.delete(bm, geom=_loose, context='VERTS')

        # Merge nearly-coincident vertices to heal seams.
        bmesh.ops.remove_doubles(bm, verts=bm.verts, dist=0.001)
        bm.verts.ensure_lookup_table()

        # Build convex hull – always produces a closed, manifold surface.
        result = bmesh.ops.convex_hull(bm, input=bm.verts)
        # Not guaranteed disjoint -- de-dupe before the BMVert filter (see
        # the matching fix/comment above) to avoid a real crash:
        # "geom: found the same (BMVert/BMEdge/BMFace) used multiple times".
        geom_to_delete = list(dict.fromkeys(
            result.get('geom_interior', []) + result.get('geom_unused', [])))
        verts_to_del = [g for g in geom_to_delete if isinstance(g, bmesh.types.BMVert)]
        if verts_to_del:
            bmesh.ops.delete(bm, geom=verts_to_del, context='VERTS')

        # Triangulate – FO4 BSTriShape / NIF geometry requires triangles only.
        bmesh.ops.triangulate(bm, faces=bm.faces[:])

        # Recalculate face normals consistently outward.
        bmesh.ops.recalc_face_normals(bm, faces=bm.faces[:])
        bm.normal_update()

        bm.to_mesh(collision_obj.data)
        bm.free()
        collision_obj.data.update()

        # Cap at 255 vertices -- safe for both bhkConvexVerticesShape (256
        # limit) and compressed_mesh (255 limit, confirmed via a real
        # PyNifly export crash; used when collision_type == 'BUILDING').
        # See the matching comment in add_collision_mesh above.
        MeshHelpers._enforce_vert_limit_hull(collision_obj, limit=255)

        # Parent to source mesh so they are exported as a unit.
        MeshHelpers._parent_keep_world(collision_obj, source_obj)

        # See add_collision_mesh's matching comment: this is PyNifly's real
        # collision-discovery key, not parenting/naming.
        source_obj["pynCollisionTarget"] = collision_obj.name

        # Configure as a static Rigid Body for NIF export.
        try:
            bpy.ops.object.select_all(action='DESELECT')
            collision_obj.select_set(True)
            bpy.context.view_layer.objects.active = collision_obj
            bpy.ops.rigidbody.object_add()
            collision_obj.rigid_body.type = 'PASSIVE'
            collision_obj.rigid_body.mesh_source = 'FINAL'
            # See add_collision_mesh's matching comment: real static
            # architecture uses a concave-capable mesh shape, not a convex
            # hull, verified against real vanilla wall/floor NIFs.
            collision_obj.rigid_body.collision_shape = (
                'MESH' if collision_type == 'BUILDING' else 'CONVEX_HULL'
            )
            # See add_collision_mesh's matching comment: these are what
            # PyNifly's real exporter actually branches on.
            collision_obj['pynRigidBody'] = 'bhkPhysicsSystem'
            collision_obj['pynCollisionShapeType'] = (
                'compressed_mesh' if collision_type == 'BUILDING' else 'polytope'
            )
            MeshHelpers._set_havok_material(collision_obj, collision_type)
            phys = MeshHelpers._TYPE_PHYSICS_PRESETS.get(
                collision_type,
                MeshHelpers._TYPE_PHYSICS_PRESETS['DEFAULT'],
            )
            collision_obj.rigid_body.mass        = 0.0
            collision_obj.rigid_body.friction    = phys['friction']
            collision_obj.rigid_body.restitution = phys['restitution']
        except Exception:
            pass

        # Wireframe-only display, matching every other collision object in
        # the addon -- was missing here too.
        collision_obj.display_type = 'WIRE'
        collision_obj.hide_render = True

        # Restore original object as active/selected.
        bpy.context.view_layer.objects.active = source_obj
        source_obj.select_set(True)
        collision_obj.select_set(False)

        return collision_obj

    @staticmethod
    def split_mesh_at_poly_limit(obj, tri_limit: int = 65535):
        """Split *obj* into sub-meshes each under *tri_limit* triangulated faces.

        Fallout 4's BSTriShape / BSSubIndexTriShape nodes can store at most
        65,535 triangles per node.  This helper separates the mesh into as many
        island-based parts as needed so each part stays within the limit, then
        tries to further split by material if any island is still over-limit.

        The source object is left untouched; all splits produce new objects.
        Returns a list of the resulting objects.  If the mesh is already within
        the limit a list containing only the original object is returned.

        Example usage:
            parts = MeshHelpers.split_mesh_at_poly_limit(active_obj)
            for part in parts:
                ExportHelpers.export_mesh_to_nif(part, filepath)
        """
        if obj.type != 'MESH':
            return [obj]

        # Fast path: estimate triangulated count first.
        tri_estimate = sum(max(1, len(p.vertices) - 2) for p in obj.data.polygons)
        if tri_estimate <= tri_limit:
            return [obj]

        bpy.ops.object.select_all(action='DESELECT')
        obj.select_set(True)
        bpy.context.view_layer.objects.active = obj

        # Apply transforms so child objects inherit correct world geometry.
        try:
            bpy.ops.object.transform_apply(location=False, rotation=True, scale=True)
        except Exception:
            pass

        # Separate by loose parts (disconnected islands).
        bpy.ops.object.mode_set(mode='EDIT')
        bpy.ops.mesh.select_all(action='SELECT')
        bpy.ops.mesh.separate(type='LOOSE')
        bpy.ops.object.mode_set(mode='OBJECT')

        parts = [o for o in bpy.context.selected_objects if o.type == 'MESH']

        final_parts = []
        for part in parts:
            tri_est = sum(max(1, len(p.vertices) - 2) for p in part.data.polygons)
            if tri_est <= tri_limit:
                final_parts.append(part)
                continue

            # Island is still over-limit: try splitting by material.
            bpy.ops.object.select_all(action='DESELECT')
            part.select_set(True)
            bpy.context.view_layer.objects.active = part
            bpy.ops.object.mode_set(mode='EDIT')
            bpy.ops.mesh.select_all(action='SELECT')
            bpy.ops.mesh.separate(type='MATERIAL')
            bpy.ops.object.mode_set(mode='OBJECT')
            mat_parts = [o for o in bpy.context.selected_objects if o.type == 'MESH']
            final_parts.extend(mat_parts)

        # Rename parts sequentially so they are easy to identify.
        base_name = obj.name
        for i, part in enumerate(final_parts):
            part.name = f"{base_name}_Part{i + 1:02d}"
            if part.data:
                part.data.name = part.name

        return final_parts

    # ------------------------------------------------------------------
    # UV + Texture workflow
    # ------------------------------------------------------------------

    @staticmethod
    def setup_uv_with_texture(obj, texture_path, texture_type='DIFFUSE',
                               unwrap_method='MIN_STRETCH', island_margin=0.02):
        """Complete UV + texture binding pipeline for Fallout 4 NIF export.

        Performs all steps in one call so the mesh is immediately preview-ready
        and export-ready without any manual node wiring:

          1. Ensures a UV map named ``"UVMap"`` exists (creates one if absent).
          2. Unwraps the mesh with *unwrap_method* (skipped when ``'EXISTING'``
             is passed and a UV map already has data).
          3. Packs UV islands with *island_margin* spacing (required so adjacent
             UV islands do not bleed into each other in DDS mip-maps).
          4. Sets up the FO4 PBR material node tree if no suitable material is
             present (calls :meth:`texture_helpers.TextureHelpers.setup_fo4_material`).
          5. Loads *texture_path* and binds it to the correct material slot
             (calls :meth:`texture_helpers.TextureHelpers.install_texture`).
          6. Switches the active viewport shading to Material Preview so the
             texture is immediately visible.

        Parameters
        ----------
        obj : bpy.types.Object
            Target mesh object.
        texture_path : str
            Absolute path to the texture file (PNG, TGA, DDS, …).
        texture_type : str
            ``'DIFFUSE'``, ``'NORMAL'``, ``'SPECULAR'``, or ``'GLOW'``.
        unwrap_method : str
            ``'MIN_STRETCH'`` **(default)** - Minimum Stretch: Smart UV
            Project initial island layout, relaxed in place with
            ``uv.minimize_stretch`` run to convergence (100 iterations).
            Produces the lowest UV distortion of any available method.
            ``'SMART'``      - Smart UV Project (fast, good general purpose).
            ``'ANGLE'``      - Smart UV Project initial layout with a
                               lighter (10-iteration) minimize_stretch
                               refinement pass.
            ``'CUBE'``       - Cube/box projection.
            ``'EXISTING'``   - Keep current UV map; only bind the texture.
        island_margin : float
            Spacing between UV islands (0.0 - 0.1). Default 0.02 (2 %) gives
            enough room to prevent mip-map bleed on 1024 x 1024 DDS textures.

        Returns
        -------
        (bool success, str message)
        """
        import os
        from . import texture_helpers

        if obj.type != 'MESH':
            return False, "Object is not a mesh"

        if texture_path and not os.path.exists(texture_path):
            return False, f"Texture file not found: {texture_path}"

        # ------------------------------------------------------------------
        # 1 & 2. UV map + unwrap
        # ------------------------------------------------------------------
        mesh = obj.data
        uv_already_exists = bool(mesh.uv_layers)

        if not uv_already_exists:
            mesh.uv_layers.new(name="UVMap")

        # Make the object active and enter Edit Mode to unwrap.
        # Use try/finally to guarantee we restore the previous active object
        # and return to Object Mode even if an exception occurs mid-unwrap.
        prev_active = bpy.context.view_layer.objects.active
        bpy.context.view_layer.objects.active = obj
        # Initialised here so it's always bound even if an exception fires
        # before the assignment inside the try block.
        skip_unwrap = (unwrap_method == 'EXISTING' and uv_already_exists)
        try:
            bpy.ops.object.mode_set(mode='EDIT')
            bpy.ops.mesh.select_all(action='SELECT')

            # BUG FIX: every non-CUBE/SMART branch here used to run
            # `bpy.ops.uv.smart_project(...)` and then IMMEDIATELY call
            # `bpy.ops.uv.unwrap(method=...)` on the same selection before
            # doing any relaxation. Smart UV Project computes its island cuts
            # internally -- it does not write them to the mesh's real
            # edge.use_seam data. `uv.unwrap()`, on the other hand, only
            # respects *real* seam edges; with none present (the normal case
            # for a mesh that's never been manually seamed) it re-unwraps the
            # whole selection as one/few islands from scratch, silently
            # throwing away everything Smart UV Project just produced. The
            # comments here claimed Smart UV Project was "seeding" the
            # CONFORMAL/ANGLE_BASED pass -- it wasn't; that pass was
            # discarding it. The result was the opposite of what MIN_STRETCH
            # promises ("lowest UV distortion of any available method"),
            # especially for organic/closed meshes where an unseamed
            # single-island LSCM unwrap distorts badly.
            # Fix: let Smart UV Project produce the actual island layout, and
            # run minimize_stretch directly on THAT layout to relax it --
            # minimize_stretch refines whatever UV coordinates already exist,
            # it does not need or use seam data, so nothing gets discarded.
            skip_unwrap = (unwrap_method == 'EXISTING' and uv_already_exists)
            if not skip_unwrap:
                if unwrap_method == 'MIN_STRETCH':
                    # Best-quality pipeline: Smart UV Project for the initial
                    # island layout + minimize_stretch convergence pass
                    # (100 iterations) to relax it in place.
                    bpy.ops.uv.smart_project(
                        angle_limit=66.0, island_margin=island_margin
                    )
                    bpy.ops.mesh.select_all(action='SELECT')
                    try:
                        bpy.ops.uv.minimize_stretch(fill_holes=True, iterations=100)
                    except Exception:
                        pass  # unavailable on older Blender builds
                elif unwrap_method == 'SMART':
                    bpy.ops.uv.smart_project(
                        angle_limit=66.0, island_margin=island_margin
                    )
                elif unwrap_method == 'ANGLE':
                    # Smart UV Project initial layout + a lighter
                    # minimize_stretch refinement pass (10 iterations) --
                    # faster / less aggressive relaxation than MIN_STRETCH,
                    # good for organic shapes that don't need full
                    # convergence.
                    bpy.ops.uv.smart_project(
                        angle_limit=66.0, island_margin=island_margin
                    )
                    bpy.ops.mesh.select_all(action='SELECT')
                    try:
                        bpy.ops.uv.minimize_stretch(fill_holes=True, iterations=10)
                    except Exception:
                        pass  # unavailable on older Blender builds
                elif unwrap_method == 'CUBE':
                    bpy.ops.uv.cube_project(cube_size=1.0)
                else:
                    # Default to Minimum Stretch for any unknown method
                    bpy.ops.uv.smart_project(
                        angle_limit=66.0, island_margin=island_margin
                    )
                    bpy.ops.mesh.select_all(action='SELECT')
                    try:
                        bpy.ops.uv.minimize_stretch(fill_holes=True, iterations=100)
                    except Exception:
                        pass

            # Pack islands so UVs fill the 0-1 tile without overlap.
            # rotate=True lets the packer spin islands for a tighter fit
            # (typically 5-15 % more usable texture space).
            try:
                bpy.ops.uv.pack_islands(rotate=True, margin=island_margin)
            except TypeError:
                bpy.ops.uv.pack_islands(margin=island_margin)
        finally:
            try:
                bpy.ops.object.mode_set(mode='OBJECT')
            except Exception:
                pass
            bpy.context.view_layer.objects.active = prev_active

        # ------------------------------------------------------------------
        # 4. Ensure the object has a FO4-compatible material
        # ------------------------------------------------------------------
        def _has_fo4_compatible_material(o):
            mats = [m for m in o.data.materials if m is not None]
            if not mats:
                return False
            for m in mats:
                if not m.use_nodes:
                    continue
                nodes = m.node_tree.nodes
                # Named-node format ("Diffuse" / "Base")
                if nodes.get("Diffuse") or nodes.get("Base"):
                    return True
                # PyNifly import format: Image Texture → Principled BSDF Base Color
                for node in nodes:
                    if node.type == 'BSDF_PRINCIPLED':
                        sock = node.inputs.get('Base Color')
                        if sock and sock.links and sock.links[0].from_node.type == 'TEX_IMAGE':
                            return True
            return False

        if not _has_fo4_compatible_material(obj):
            texture_helpers.TextureHelpers.setup_fo4_material(obj)

        # ------------------------------------------------------------------
        # 5. Bind the texture into the correct material slot
        # ------------------------------------------------------------------
        if texture_path:
            ok, msg = texture_helpers.TextureHelpers.install_texture(
                obj, texture_path, texture_type
            )
            if not ok:
                return False, f"UV unwrap succeeded but texture binding failed: {msg}"

        # ------------------------------------------------------------------
        # 6. Switch active viewport shading to Material Preview so the user
        #    can immediately see the texture on the mesh.
        # ------------------------------------------------------------------
        for area in bpy.context.screen.areas:
            if area.type == 'VIEW_3D':
                for space in area.spaces:
                    if space.type == 'VIEW_3D':
                        space.shading.type = 'MATERIAL'
                break

        uv_note = "(kept existing UVs)" if skip_unwrap else f"(unwrapped: {unwrap_method})"
        tex_note = (
            f", {texture_type} texture bound: {os.path.basename(texture_path)}"
            if texture_path else ""
        )
        return True, (
            f"UV map ready {uv_note}{tex_note}. "
            "Viewport switched to Material Preview. "
            "Use 'Edit UV Map' to adjust islands if needed, "
            "then export with 'Export Mesh (.nif)'."
        )

    @staticmethod
    def add_compound_collision(obj, num_parts: int = 4) -> tuple:
        """Create compound (multi-part) convex collision hulls for *obj*.

        Attempts convex decomposition via trimesh/VHACD when available; falls
        back to bounding-box splitting along the longest axis otherwise.

        Each part is named ``UCX_{obj.name}_{i:02d}`` and given the same
        Havok rigid-body settings that :meth:`add_collision_mesh` applies.

        Parameters
        ----------
        obj : bpy.types.Object
            Source mesh object.
        num_parts : int
            Maximum number of convex hull parts to generate (default 4).

        Returns
        -------
        ``(success: bool, message: str, ucx_objects: list)``
        """
        if obj is None or obj.type != 'MESH':
            return False, "Object must be a mesh", []

        try:
            import trimesh
            import trimesh.decomposition
            has_trimesh = True
        except ImportError:
            has_trimesh = False

        ucx_objects = []
        collision_type = 'DEFAULT'
        phys = MeshHelpers._TYPE_PHYSICS_PRESETS.get(collision_type,
                                                      MeshHelpers._TYPE_PHYSICS_PRESETS['DEFAULT'])

        def _apply_ucx_props(ucx_obj):
            """Apply standard FO4 Havok / rigid-body properties to a UCX_ object."""
            ucx_obj["fo4_collision"] = True
            ucx_obj.fo4_collision_type = collision_type
            sound = MeshHelpers._SOUND_PRESETS.get(collision_type)
            weight = MeshHelpers._WEIGHT_PRESETS.get(collision_type)
            if sound is not None:
                ucx_obj["fo4_collision_sound"] = sound
            if weight is not None:
                ucx_obj["fo4_collision_weight"] = weight
            ucx_obj.data.materials.clear()
            ucx_obj.vertex_groups.clear()
            ucx_obj.display_type = 'WIRE'
            ucx_obj.hide_render = True
            # Hull data comes from obj.data (obj's local space).
            MeshHelpers._parent_in_object_space(ucx_obj, obj)
            try:
                bpy.ops.object.select_all(action='DESELECT')
                ucx_obj.select_set(True)
                bpy.context.view_layer.objects.active = ucx_obj
                bpy.ops.rigidbody.object_add()
                ucx_obj.rigid_body.type = 'PASSIVE'
                ucx_obj.rigid_body.mesh_source = 'FINAL'
                ucx_obj.rigid_body.collision_shape = 'CONVEX_HULL'
                # Without these two, PyNifly doesn't reliably recognise this
                # as real native collision at all -- see the matching
                # comment in add_collision_mesh() above.
                ucx_obj['pynRigidBody'] = 'bhkPhysicsSystem'
                ucx_obj['pynCollisionShapeType'] = 'polytope'
                MeshHelpers._set_havok_material(ucx_obj, collision_type)
                ucx_obj.rigid_body.mass = 0.0
                ucx_obj.rigid_body.friction = phys['friction']
                ucx_obj.rigid_body.restitution = phys['restitution']
            except Exception:
                pass

        if has_trimesh:
            # ── trimesh VHACD path ────────────────────────────────────────────
            try:
                import numpy as np

                mesh = obj.data
                vertices = np.array([v.co for v in mesh.vertices], dtype=np.float64)
                faces = np.array(
                    [[l for l in p.vertices] for p in mesh.polygons
                     if len(p.vertices) == 3],
                    dtype=np.int32,
                )
                if len(faces) == 0:
                    # Triangulate first using bmesh
                    bm = bmesh.new()
                    bm.from_mesh(mesh)
                    bmesh.ops.triangulate(bm, faces=bm.faces[:])
                    faces = np.array(
                        [[v.index for v in f.verts] for f in bm.faces],
                        dtype=np.int32,
                    )
                    bm.free()

                tm = trimesh.Trimesh(vertices=vertices, faces=faces, process=False)
                hulls = trimesh.decomposition.convex_decomposition(
                    tm, maxhulls=num_parts
                )
                if not isinstance(hulls, list):
                    hulls = [hulls]

                for i, hull in enumerate(hulls):
                    ucx_name = f"UCX_{obj.name}_{i:02d}"
                    existing = bpy.data.objects.get(ucx_name)
                    if existing:
                        bpy.data.objects.remove(existing, do_unlink=True)

                    hull_verts = hull.vertices.tolist()
                    hull_faces = hull.faces.tolist()

                    ucx_mesh = bpy.data.meshes.new(ucx_name)
                    ucx_mesh.from_pydata(hull_verts, [], hull_faces)
                    ucx_mesh.update()

                    ucx_obj = bpy.data.objects.new(ucx_name, ucx_mesh)
                    ucx_obj.location = obj.location.copy()
                    bpy.context.collection.objects.link(ucx_obj)

                    _apply_ucx_props(ucx_obj)
                    ucx_objects.append(ucx_obj)

                # Restore selection
                bpy.ops.object.select_all(action='DESELECT')
                bpy.context.view_layer.objects.active = obj
                obj.select_set(True)

                n = len(ucx_objects)
                return True, f"Created {n} convex hull part(s) via trimesh VHACD", ucx_objects

            except Exception as exc:
                # Fall through to bbox fallback if trimesh decomposition fails
                has_trimesh = False
                print(f"[FO4 Add-on] trimesh VHACD failed ({exc}), falling back to bbox split")

        # ── Bounding-box fallback ─────────────────────────────────────────────
        # Split the object's bounding box along the longest axis into num_parts
        # rough sections and call add_collision_mesh() on each slice.
        bbox = [Vector(c) for c in obj.bound_box]
        min_co = Vector((
            min(v.x for v in bbox),
            min(v.y for v in bbox),
            min(v.z for v in bbox),
        ))
        max_co = Vector((
            max(v.x for v in bbox),
            max(v.y for v in bbox),
            max(v.z for v in bbox),
        ))
        extents = max_co - min_co
        axis = extents.to_tuple().index(max(extents))  # 0=X 1=Y 2=Z
        axis_name = ['x', 'y', 'z'][axis]

        axis_min = getattr(min_co, axis_name)
        axis_max = getattr(max_co, axis_name)
        step = (axis_max - axis_min) / max(num_parts, 1)

        prev_active = bpy.context.view_layer.objects.active
        mesh_data = obj.data
        all_verts = [v.co.copy() for v in mesh_data.vertices]
        all_faces = [list(p.vertices) for p in mesh_data.polygons]

        for i in range(num_parts):
            slice_min = axis_min + i * step
            slice_max = axis_min + (i + 1) * step + 1e-6

            # Collect vertices within this slice
            slice_vert_indices = {
                j for j, co in enumerate(all_verts)
                if slice_min <= getattr(co, axis_name) <= slice_max
            }
            if not slice_vert_indices:
                continue

            slice_faces = [
                f for f in all_faces
                if all(vi in slice_vert_indices for vi in f)
            ]
            if not slice_faces:
                continue

            # Build a temporary mesh for this slice
            tmp_name = f"_fo4_slice_{i:02d}_TEMP"
            tmp_mesh = bpy.data.meshes.new(tmp_name)
            idx_map = {old: new for new, old in enumerate(sorted(slice_vert_indices))}
            new_verts = [all_verts[j] for j in sorted(slice_vert_indices)]
            new_faces = [[idx_map[vi] for vi in f] for f in slice_faces]
            tmp_mesh.from_pydata(new_verts, [], new_faces)
            tmp_mesh.update()

            tmp_obj = bpy.data.objects.new(tmp_name, tmp_mesh)
            tmp_obj.location = obj.location.copy()
            bpy.context.collection.objects.link(tmp_obj)

            # Build a convex hull for this slice
            bm = bmesh.new()
            bm.from_mesh(tmp_mesh)
            bmesh.ops.remove_doubles(bm, verts=bm.verts, dist=0.001)
            bm.verts.ensure_lookup_table()
            result = bmesh.ops.convex_hull(bm, input=bm.verts)
            # Not guaranteed disjoint -- de-dupe before the BMVert filter,
            # same fix as the other convex-hull collision paths in this
            # file (real crash: "geom: found the same (BMVert/BMEdge/
            # BMFace) used multiple times").
            del_geom = list(dict.fromkeys(
                result.get('geom_interior', []) + result.get('geom_unused', [])))
            del_verts = [g for g in del_geom if isinstance(g, bmesh.types.BMVert)]
            if del_verts:
                bmesh.ops.delete(bm, geom=del_verts, context='VERTS')
            bmesh.ops.triangulate(bm, faces=bm.faces[:])
            bmesh.ops.recalc_face_normals(bm, faces=bm.faces[:])
            bm.normal_update()
            bm.to_mesh(tmp_mesh)
            bm.free()
            tmp_mesh.update()

            if len(tmp_mesh.vertices) == 0:
                bpy.data.objects.remove(tmp_obj, do_unlink=True)
                continue

            ucx_name = f"UCX_{obj.name}_{i:02d}"
            existing = bpy.data.objects.get(ucx_name)
            if existing:
                bpy.data.objects.remove(existing, do_unlink=True)

            tmp_obj.name = ucx_name
            tmp_mesh.name = ucx_name

            _apply_ucx_props(tmp_obj)
            ucx_objects.append(tmp_obj)

        # Restore selection
        bpy.ops.object.select_all(action='DESELECT')
        bpy.context.view_layer.objects.active = obj
        obj.select_set(True)

        n = len(ucx_objects)
        if n == 0:
            return False, "No convex hull parts could be generated", []
        return (
            True,
            f"Created {n} convex hull part(s) via bounding-box split (trimesh not available)",
            ucx_objects,
        )


class SmartPresets:
    """Game-asset catalog and NIF import helpers for Smart Presets.

    Moved here from operators.py so the catalog data and helper logic live
    alongside the other mesh utilities.  The Blender operator classes that
    invoke these methods remain in operators.py.
    """

    # Shown in an ERROR report when FO4 game files are not found.
    # No generic or placeholder mesh is created - the operator cancels.
    FALLBACK_MSG = (
        "Set your FO4 Data folder in any Fallout 4 panel, "
        "then click this button again to import the real game mesh."
    )

    # Stem keywords used when picking the 'best' NIF in a folder.
    NIF_PRIORITY_KEYWORDS: tuple = (
        'receiver', 'body', 'torso', 'male', 'female', 'base',
    )

    # Maps a preset-type key → (folder_relative_to_FO4_Data, [candidate_filenames])
    # The first candidate file that exists as a loose NIF is imported. Every
    # entry is a real vanilla file, checked against an unpacked Fallout 4 Data
    # folder (2026-11-04): 73 of the 76 earlier names did not exist in the game
    # (e.g. 10mmpistol_receiver.nif, meshes/clutter/junk/, treepine01.nif).
    # If no matching NIF is found the operator cancels with an error - no
    # generic geometry is created.
    NIF_CATALOG: dict = {
        # ── Weapons ───────────────────────────────────────────────────────────────
        '10MM':            ('meshes/weapons/10mmpistol/', ['10MMPistol.nif']),
        '44':              ('meshes/weapons/44/', ['44.nif']),
        'DELIVERER':       ('meshes/weapons/covertsidearm/', ['CovertSidearm.nif']),
        'PIPE':            ('meshes/weapons/handmade/recievers/', ['PipeRifle.nif']),
        'ASSAULT':         ('meshes/weapons/machinegun/', ['MachineGun01.nif']),
        'COMBAT_RIFLE':    ('meshes/weapons/combatshotgun/', ['CombatRifle.nif']),
        'SHOTGUN':         ('meshes/weapons/combatshotgun/', ['CombatShotgun.nif']),
        'HUNTING':         ('meshes/weapons/huntingrifle/', ['HuntingRifleReceiver.nif']),
        'LASER':           ('meshes/weapons/laserweapons/', ['LaserReceiver.nif']),
        'PLASMA':          ('meshes/weapons/plasma/', ['PlasmaReceiver.nif']),
        'SMG':             ('meshes/weapons/combatshotgun/', ['SubmachinegunLoad.nif']),
        'MINIGUN':         ('meshes/weapons/minigun/', ['Minigun.nif']),
        'FATMAN':          ('meshes/weapons/fatman/', ['FatMan.nif']),
        'FLAMER':          ('meshes/weapons/flamer/', ['Flamer.nif']),
        'MISSILE':         ('meshes/weapons/missilelauncher/', ['MissileLauncher.nif']),
        'GAUSS':           ('meshes/weapons/gaussrifle/', ['GaussRifle.nif']),
        'RAILWAY':         ('meshes/weapons/railwayrifle/', ['RailwayRifle.nif']),
        # ── Armor ─────────────────────────────────────────────────────────────────
        'ARMOR_LEATHER':   ('meshes/armor/leather/', ['M_Torso_Mid.nif']),
        'ARMOR_COMBAT':    ('meshes/armor/combatarmor/', ['M_Torso_Mid.nif']),
        'ARMOR_METAL':     ('meshes/armor/metal/', ['GO_Torso.nif']),
        'ARMOR_RAIDER':    ('meshes/armor/raider01/', ['Raider01Body.nif']),
        'ARMOR_SYNTH':     ('meshes/armor/synth/', ['SynthMedTorso.nif']),
        'POWER_T60':       ('meshes/actors/powerarmor/characterassets/mods/', ['PA_T60_Body.nif']),
        'POWER_T45':       ('meshes/actors/powerarmor/characterassets/mods/', ['PA_T45_Body.nif']),
        'VAULT_SUIT':      ('meshes/clothes/vault111suit/', ['Vault111Suit.nif']),
        'PA_TORSO_T60':    ('meshes/actors/powerarmor/characterassets/mods/', ['PA_T60_Body.nif']),
        'PA_HELMET_T60':   ('meshes/actors/powerarmor/characterassets/mods/', ['PA_T60_Helmet.nif']),
        'PA_LARM_T60':     ('meshes/actors/powerarmor/characterassets/mods/', ['PA_T60_LArm.nif']),
        'PA_RARM_T60':     ('meshes/actors/powerarmor/characterassets/mods/', ['PA_T60_RArm.nif']),
        'PA_LLEG_T60':     ('meshes/actors/powerarmor/characterassets/mods/', ['PA_T60_LLeg.nif']),
        'PA_RLEG_T60':     ('meshes/actors/powerarmor/characterassets/mods/', ['PA_T60_RLeg.nif']),
        # ── Props ─────────────────────────────────────────────────────────────────
        'PROP_CRATE':      ('meshes/setdressing/concmuseum/', ['WoodCrate01.nif']),
        'PROP_METALCRATE': ('meshes/setdressing/ammo/', ['AmmoBoxNotSkinned.nif']),
        'PROP_BARREL':     ('meshes/setdressing/barrelflammable/', ['BarrelFlammable.nif']),
        'PROP_DESK':       ('meshes/furniture/school/', ['SchoolDesk01.nif']),
        'PROP_CHAIR':      ('meshes/setdressing/patiofurniture/', ['ChairPatio01.nif']),
        'PROP_SHELF':      ('meshes/setdressing/metalfurniture/', ['MetalShelf01.nif']),
        'PROP_TABLE':      ('meshes/setdressing/kitchen/', ['CafeTable01.nif']),
        # ── Vegetation ────────────────────────────────────────────────────────────
        'VEG_PINE':        ('meshes/dlc03/landscape/trees/', ['TreeBeachPine01.nif']),
        'VEG_DEAD_TREE':   ('meshes/landscape/trees/', ['TreeBlasted01.nif']),
        'VEG_BUSH':        ('meshes/landscape/plants/', ['DeadShrub01.nif']),
        'VEG_GRASS':       ('meshes/landscape/grass/', ['NF_Grass01.nif']),
        'VEG_FERN':        ('meshes/landscape/plants/', ['Fern01.nif']),
        'VEG_ROCK':        ('meshes/landscape/rocks/', ['RockM01.nif']),
        'VEG_MUTFRUIT':    ('meshes/landscape/plants/', ['FloraMutFruit01.nif']),
        # ── NPCs ──────────────────────────────────────────────────────────────────
        'NPC_HUMAN':       ('meshes/actors/character/characterassets/', ['MaleBody.nif']),
        'NPC_GHOUL':       ('meshes/actors/feralghoul/characterassets/', ['FeralGhoulBase.nif']),
        'NPC_SUPERMUTANT': ('meshes/actors/supermutant/characterassets/', ['SupermutantBody.nif']),
        'NPC_PROTECTRON':  ('meshes/actors/protectron/', ['Protectron.nif']),
        'NPC_SYNTH':       ('meshes/actors/synths/', ['SynthGen1Body.nif']),
        # ── Creatures ─────────────────────────────────────────────────────────────
        'CR_RADROACH':     ('meshes/actors/radroach/characterassets/', ['RadRoach.nif']),
        'CR_MOLERAT':      ('meshes/actors/molerat/characterassets/', ['Molerat.nif']),
        'CR_DEATHCLAW':    ('meshes/actors/deathclaw/', ['Deathclaw.nif']),
        'CR_MIRELURK':     ('meshes/actors/mirelurk/characterassets/', ['Mirelurk.nif']),
        'CR_RADSCORPION':  ('meshes/actors/radscorpion/characterassets/', ['Radscorpion.nif']),
        'CR_BRAHMIN':      ('meshes/actors/brahmin/characterassets/', ['Brahmin.nif']),
        # ── World building ────────────────────────────────────────────────────────
        'WB_VAULT_WALL':   ('meshes/interiors/vault/rooms/', ['VltRWall01.nif']),
        'WB_VAULT_FLOOR':  ('meshes/interiors/vault/floors/', ['VltFloor01.nif']),
        'WB_COMM_WALL':    ('meshes/architecture/buildings/neoclassical/', ['NCA1x1Wall01.nif']),
        'WB_DOOR':         ('meshes/architecture/buildings/doors/', ['ResDoor01.nif']),
        'WB_BED':          ('meshes/setdressing/building/', ['BedMetal01.nif']),
        'WB_WORKBENCH':    ('meshes/furniture/workstations/workbenchweapons/', ['WorkbenchWeaponsA.nif']),
        'WB_CHAIR':        ('meshes/furniture/institute/', ['InstituteChair01.nif']),
        'WB_GENERATOR':    ('meshes/setdressing/generators/', ['GeneratorSmall01.nif']),
        # ── Items ─────────────────────────────────────────────────────────────────
        'ITEM_STIMPAK':    ('meshes/animobjects/', ['StimpakAnimObject.nif']),
        'ITEM_NUKACOLA':   ('meshes/props/', ['NukaColaBottleFull.nif']),
        'ITEM_FOOD':       ('meshes/setdressing/foodandfoodware/', ['InstaMash.nif']),
        'ITEM_CHEM':       ('meshes/props/', ['Mentats.nif']),
        'ITEM_HOLOTAPE':   ('meshes/props/', ['Holotape_Prop.nif']),
        'ITEM_KEY':        ('meshes/props/', ['Key01.nif']),
        'ITEM_TOOL':       ('meshes/props/garage/', ['WrenchGarage01.nif']),
        'ITEM_COMPONENT':  ('meshes/props/garage/', ['ScrewDriverGarage01.nif']),
        'ITEM_JUNK':       ('meshes/setdressing/rubble/', ['TinCan01.nif']),
        'ITEM_BOTTLE':     ('meshes/props/milkbottle/', ['MilkBottle.nif']),
        'ITEM_CAN':        ('meshes/setdressing/rubble/', ['TinCan02.nif']),
        'ITEM_BOX':        ('meshes/setdressing/office/', ['Cardboard_Box_Empty01.nif']),
    }

    @staticmethod
    def resolve_game_nif(key: str):
        """Return the absolute path of the first loose FO4 NIF that matches *key*.

        Looks up *key* in :attr:`NIF_CATALOG` → (folder, candidates), then
        searches the FO4 Data directory.  If no candidate name matches, returns
        the first ``.nif`` found in the folder (skipping ``_lod`` variants).
        Returns ``None`` when FO4 is not detected or the folder contains no
        NIFs, and prints a console message explaining why.
        """
        import importlib
        import sys
        from pathlib import Path as _P

        entry = SmartPresets.NIF_CATALOG.get(key)
        if not entry:
            return None
        folder_rel, candidates = entry

        try:
            fo4_game_assets = importlib.import_module(
                ".fo4_game_assets", package=__package__
            )
        except Exception:
            fo4_game_assets = None

        if not fo4_game_assets:
            print(
                "[FO4 Add-on] Smart Preset: fo4_game_assets module unavailable.\n"
                "  → Restart Blender and try again."
            )
            return None

        data_dir = fo4_game_assets.FO4GameAssets.get_data_dir()
        if not data_dir:
            print(
                "[FO4 Add-on] Smart Preset: FO4 data directory not found.\n"
                "  → Open the 'Game Asset Import' panel and set the 'Meshes' path\n"
                "    to your extracted FO4 Data folder (e.g. D:/FO4/Data).\n"
                "  → If you set the path, click the preset button again."
            )
            return None

        root = _P(data_dir)
        # Tolerate an extra 'Data' wrapper folder (some extractions nest under Data\).
        if not (root / 'meshes').exists() and (root / 'Data' / 'meshes').exists():
            root = root / 'Data'

        folder = root / folder_rel
        if not folder.exists():
            # The catalog's exact sub-path may not match this extraction's layout,
            # so search the meshes/ tree for the mesh instead of giving up.
            meshes_base = root / 'meshes'
            search_base = meshes_base if meshes_base.exists() else root
            # a) exact candidate filenames anywhere under meshes/
            for _name in candidates:
                try:
                    _hit = next(iter(search_base.rglob(_name)), None)
                except Exception:
                    _hit = None
                if _hit:
                    print(f"[FO4 Add-on] Smart Preset: located '{_name}' at {_hit}")
                    return str(_hit)
            # b) keyword fallback: first non-LOD nif whose name matches the type
            _leaf = folder_rel.rstrip('/').split('/')[-1]
            _kws = {_leaf.rstrip('s')} | {c.split('.')[0].rstrip('0123456789') for c in candidates}
            _kws = {k.lower() for k in _kws if len(k) >= 3}
            _scanned = 0
            try:
                for _nif in search_base.rglob('*.nif'):
                    _scanned += 1
                    if _scanned > 40000:
                        break
                    _low = _nif.stem.lower()
                    if '_lod' in _low:
                        continue
                    if any(k in _low for k in _kws):
                        print(f"[FO4 Add-on] Smart Preset: keyword-matched {_nif}")
                        return str(_nif)
            except Exception:
                pass
            print(
                f"[FO4 Add-on] Smart Preset: could not locate a '{folder_rel}' mesh.\n"
                f"  Data dir: {data_dir}\n"
                f"  Searched {search_base} for {candidates} and type keywords — none found.\n"
                "  → If your extraction nests under a 'Data' folder, point the Meshes path there.\n"
                "  → To load your OWN asset, use 'Import Asset' instead of a preset."
            )
            return None

        for name in candidates:
            p = folder / name
            if p.exists():
                return str(p)

        # Fall back: first NIF in folder that isn't a LOD variant
        nifs = sorted(
            p for p in folder.glob('*.nif')
            if '_lod' not in p.stem.lower()
        )
        if nifs:
            for nif in nifs:
                if any(kw in nif.stem.lower() for kw in SmartPresets.NIF_PRIORITY_KEYWORDS):
                    return str(nif)
            return str(nifs[0])

        print(
            f"[FO4 Add-on] Smart Preset: no NIFs found in {folder}\n"
            "  → BA2 archives may still be packed. Extract them with\n"
            "    Archive2.exe (Creation Kit) or BAE (Bethesda Archive Extractor)."
        )
        return None

    @staticmethod
    def import_game_nif(filepath: str):
        """Import a NIF file using PyNifly (import_scene.pynifly).

        Uses default PyNifly settings (blender_xf=False) which is correct for FO4.
        Geometry is stored at FO4 game units (1 unit ≈ 1.43 cm); callers that need
        Blender-metre scale should apply the ÷70 normalisation themselves.

        Returns ``(success, message)``.  On success, the newly-imported objects
        are selected and the active object is set by Blender's import operator.
        """
        from . import nif_import as _ni
        ok, _new, msg = _ni.import_nif(
            bpy.context, filepath, shrink=False, repair_textures=False)
        if ok:
            # Leave the imported mesh active: callers rename
            # context.active_object right after this.
            _mesh = next((o for o in _new if o.type == 'MESH'), _new[0])
            _mesh.select_set(True)
            bpy.context.view_layer.objects.active = _mesh
        return ok, msg

    @staticmethod
    def auto_apply_textures_from_game_asset(nif_path: str):
        """Ensure the imported asset shows the materials/textures it references.

        The importer (PyNifly for NIF, Blender's FBX/OBJ/GLTF importers for other
        formats) already builds a textured material whenever it can resolve the
        texture files.  Older code unconditionally called setup_fo4_material()
        here, which CLEARED that material and left the mesh grey.  This version:

          1. Leaves the imported material untouched if it already has a loaded
             diffuse texture.
          2. Otherwise resolves any referenced-but-unloaded texture nodes by
             searching next to the source file (works for mod assets, not just
             the FO4 Data folder), a sibling/parent ``textures`` folder, and any
             configured FO4 textures root.  Whatever image format is present is
             used (dds/png/tga/...), so non-DDS sources work too.
          3. As a last resort, name-globs those folders for ``<stem>*.dds``.

        Works for NIF/FBX/OBJ/GLB because it only inspects the active object's
        material, not the NIF format.
        """
        from pathlib import Path as _P
        from . import texture_helpers

        obj = bpy.context.active_object
        if not obj or obj.type != 'MESH':
            return

        def _diffuse_loaded(m):
            if not (m and m.use_nodes):
                return False
            for node in m.node_tree.nodes:
                if node.type == 'BSDF_PRINCIPLED':
                    sock = node.inputs.get('Base Color')
                    if (sock and sock.links
                            and sock.links[0].from_node.type == 'TEX_IMAGE'
                            and sock.links[0].from_node.image is not None
                            and sock.links[0].from_node.image.has_data):
                        return True
            return False

        # 1. Importer already textured it — do not clobber PyNifly / FBX / GLTF.
        if any(_diffuse_loaded(s.material) for s in obj.material_slots if s.material):
            print("[FO4] Import: kept importer-supplied textures/materials")
            return

        src = _P(nif_path)
        _IMG_EXTS = ['.dds', '.png', '.tga', '.jpg', '.jpeg', '.tif', '.tiff', '.bmp']

        # Candidate texture folders: the asset's own folder (mod layout) and any
        # sibling/parent 'textures' folder, plus a configured FO4 textures root.
        search_dirs = []
        def _add(d):
            try:
                d = _P(d)
                if d.exists() and d.is_dir() and d not in search_dirs:
                    search_dirs.append(d)
            except Exception:
                pass
        _add(src.parent)
        _add(src.parent / "textures")
        for up in list(src.parents)[:5]:
            _add(up / "textures")
        for _attr in ("fo4_textures_folder", "fo4_data_folder"):
            try:
                val = getattr(bpy.context.scene, _attr, "") or ""
                if val:
                    root = _P(bpy.path.abspath(val))
                    _add(root); _add(root / "textures")
            except Exception:
                pass

        def _find_texture_by_name(name):
            name = _P(name).name
            stem = _P(name).stem.lower()
            for d in search_dirs:
                exact = d / name
                if exact.exists():
                    return exact
                for e in _IMG_EXTS:
                    cand = d / (stem + e)
                    if cand.exists():
                        return cand
                for e in _IMG_EXTS:
                    hits = list(d.rglob(stem + e))
                    if hits:
                        return hits[0]
            return None

        # 2. Fill referenced-but-missing image nodes by their filename.
        installed = False
        for slot in obj.material_slots:
            mat = slot.material
            if not (mat and mat.use_nodes):
                continue
            for node in mat.node_tree.nodes:
                if node.type != 'TEX_IMAGE' or (node.image is not None and node.image.has_data):
                    continue
                want = None
                if node.image is not None:
                    want = _P(bpy.path.abspath(node.image.filepath)).name or node.image.name
                if not want:
                    continue
                hit = _find_texture_by_name(want)
                if hit:
                    try:
                        img = bpy.data.images.load(str(hit), check_existing=True)
                        node.image = img
                        lbl = (node.name + (node.label or '')).lower()
                        if 'normal' in lbl or lbl.endswith('_n') or '_n' in lbl:
                            node.image.colorspace_settings.name = 'Non-Color'
                        installed = True
                    except Exception:
                        pass
        if installed:
            print("[FO4] Import: resolved textures from the asset's folder")
            return

        # 3. Last resort — name-glob the search folders for <stem>*.dds.
        stem = src.stem.split("_lod")[0].lower()
        for d in search_dirs:
            candidates = list(d.rglob(f"{stem}*.dds"))
            if candidates:
                mat = texture_helpers.TextureHelpers.setup_fo4_material(obj)
                for tex in candidates:
                    tex_type = texture_helpers.TextureHelpers.detect_fo4_texture_type(str(tex))
                    texture_helpers.TextureHelpers.install_texture(obj, str(tex), tex_type, replace=False)
                return mat
        print("[FO4] Import: no textures found near the asset — mesh imported untextured")

    @staticmethod
    def apply_nif_v25_settings(context, preset_key: str):
        """Apply the correct NIF wire-format export settings to all mesh
        objects that were just imported by a Smart Preset operator.

        Called immediately after a successful NIF import so that the user can
        customize the mesh and re-export without having to manually configure
        any settings.  The following are applied:

        Per-object (bpy.types.Object custom properties):
          - ``fo4_mesh_type``      → correct type for the preset category so
                                     PyNifly chooses the right root node
                                     class, BSXFlags, shader flags, and
                                     skinning path on export.
          - ``fo4_collision_type`` → sensible default for the preset category
                                     (NONE for wearables/items, DEFAULT for
                                     props/architecture/weapons).

        Per-scene:
          - ``fo4_game_version``   → left at whatever the user chose; defaulted
                                     to 'FO4' if not yet set.

        NIF wire-format settings (NIF 20.2.0.7 / user ver 12 / bsver 130 /
        target_game=FO4) are fixed at export time by
        ``ExportHelpers._build_pynifly_export_kwargs()`` and do not need to be
        stored per-object.
        """
        # ── Preset key → fo4_mesh_type ────────────────────────────────────────
        _MESH_TYPE: dict = {
            # Weapons
            '10MM': 'WEAPON', '44': 'WEAPON', 'DELIVERER': 'WEAPON',
            'PIPE': 'WEAPON', 'ASSAULT': 'WEAPON', 'COMBAT_RIFLE': 'WEAPON',
            'SHOTGUN': 'WEAPON', 'HUNTING': 'WEAPON', 'LASER': 'WEAPON',
            'PLASMA': 'WEAPON', 'SMG': 'WEAPON', 'MINIGUN': 'WEAPON',
            'FATMAN': 'WEAPON', 'FLAMER': 'WEAPON', 'MISSILE': 'WEAPON',
            'GAUSS': 'WEAPON', 'RAILWAY': 'WEAPON',
            # Armor / wearables
            'ARMOR_LEATHER': 'ARMOR', 'ARMOR_COMBAT': 'ARMOR',
            'ARMOR_METAL': 'ARMOR', 'ARMOR_RAIDER': 'ARMOR',
            'ARMOR_SYNTH': 'ARMOR', 'POWER_T60': 'ARMOR',
            'POWER_T45': 'ARMOR', 'VAULT_SUIT': 'SKINNED',
            # Power-armor pieces (each is a separate wearable)
            'PA_TORSO_T60': 'ARMOR', 'PA_HELMET_T60': 'ARMOR',
            'PA_LARM_T60': 'ARMOR', 'PA_RARM_T60': 'ARMOR',
            'PA_LLEG_T60': 'ARMOR', 'PA_RLEG_T60': 'ARMOR',
            # Props / set-dressing
            'PROP_CRATE': 'STATIC', 'PROP_METALCRATE': 'STATIC',
            'PROP_BARREL': 'STATIC', 'PROP_DESK': 'STATIC',
            'PROP_CHAIR': 'STATIC', 'PROP_SHELF': 'STATIC',
            'PROP_TABLE': 'STATIC',
            # Vegetation / landscape
            'VEG_PINE': 'VEGETATION', 'VEG_DEAD_TREE': 'VEGETATION',
            'VEG_BUSH': 'VEGETATION', 'VEG_GRASS': 'VEGETATION',
            'VEG_FERN': 'VEGETATION', 'VEG_ROCK': 'STATIC',
            'VEG_MUTFRUIT': 'FLORA',
            # NPCs / actors
            'NPC_HUMAN': 'SKINNED', 'NPC_GHOUL': 'SKINNED',
            'NPC_SUPERMUTANT': 'SKINNED', 'NPC_PROTECTRON': 'SKINNED',
            'NPC_SYNTH': 'SKINNED',
            # Creatures
            'CR_RADROACH': 'SKINNED', 'CR_MOLERAT': 'SKINNED',
            'CR_DEATHCLAW': 'SKINNED', 'CR_MIRELURK': 'SKINNED',
            'CR_RADSCORPION': 'SKINNED', 'CR_BRAHMIN': 'SKINNED',
            # Architecture
            'WB_VAULT_WALL': 'ARCHITECTURE', 'WB_VAULT_FLOOR': 'ARCHITECTURE',
            'WB_COMM_WALL': 'ARCHITECTURE', 'WB_DOOR': 'ARCHITECTURE',
            # Workshop / furniture
            'WB_BED': 'FURNITURE', 'WB_WORKBENCH': 'FURNITURE',
            'WB_CHAIR': 'FURNITURE', 'WB_GENERATOR': 'FURNITURE',
            # Consumables / misc / clutter items
            'ITEM_STIMPAK': 'STATIC', 'ITEM_NUKACOLA': 'STATIC',
            'ITEM_FOOD': 'STATIC', 'ITEM_CHEM': 'STATIC',
            'ITEM_HOLOTAPE': 'STATIC', 'ITEM_KEY': 'STATIC',
            'ITEM_TOOL': 'STATIC', 'ITEM_COMPONENT': 'STATIC',
            'ITEM_JUNK': 'STATIC', 'ITEM_BOTTLE': 'STATIC',
            'ITEM_CAN': 'STATIC', 'ITEM_BOX': 'STATIC',
        }

        # ── Preset key → fo4_collision_type ──────────────────────────────────
        # Wearables and characters have no collision mesh of their own;
        # weapons, props, architecture, and furniture use DEFAULT collision.
        _COLL_TYPE: dict = {
            'ARMOR_LEATHER': 'NONE', 'ARMOR_COMBAT': 'NONE',
            'ARMOR_METAL': 'NONE', 'ARMOR_RAIDER': 'NONE',
            'ARMOR_SYNTH': 'NONE', 'POWER_T60': 'NONE',
            'POWER_T45': 'NONE', 'VAULT_SUIT': 'NONE',
            'PA_TORSO_T60': 'NONE', 'PA_HELMET_T60': 'NONE',
            'PA_LARM_T60': 'NONE', 'PA_RARM_T60': 'NONE',
            'PA_LLEG_T60': 'NONE', 'PA_RLEG_T60': 'NONE',
            'NPC_HUMAN': 'NONE', 'NPC_GHOUL': 'NONE',
            'NPC_SUPERMUTANT': 'NONE', 'NPC_PROTECTRON': 'NONE',
            'NPC_SYNTH': 'NONE',
            'CR_RADROACH': 'NONE', 'CR_MOLERAT': 'NONE',
            'CR_DEATHCLAW': 'NONE', 'CR_MIRELURK': 'NONE',
            'CR_RADSCORPION': 'NONE', 'CR_BRAHMIN': 'NONE',
            'VEG_GRASS': 'GRASS',
            'VEG_MUTFRUIT': 'VEGETATION',
            'VEG_PINE': 'VEGETATION', 'VEG_DEAD_TREE': 'VEGETATION',
            'VEG_BUSH': 'VEGETATION', 'VEG_FERN': 'VEGETATION',
            'ITEM_STIMPAK': 'DEFAULT', 'ITEM_NUKACOLA': 'DEFAULT',
            'ITEM_FOOD': 'DEFAULT', 'ITEM_CHEM': 'DEFAULT',
            'ITEM_HOLOTAPE': 'DEFAULT', 'ITEM_KEY': 'DEFAULT',
            'ITEM_TOOL': 'DEFAULT', 'ITEM_COMPONENT': 'DEFAULT',
            'ITEM_JUNK': 'DEFAULT', 'ITEM_BOTTLE': 'DEFAULT',
            'ITEM_CAN': 'DEFAULT', 'ITEM_BOX': 'DEFAULT',
        }

        mesh_type = _MESH_TYPE.get(preset_key, 'AUTO')
        coll_type = _COLL_TYPE.get(preset_key, 'DEFAULT')

        # Tag every mesh object that was selected by the import operator.
        # PyNifly's import selects all newly-created objects and sets the
        # root as the active object; iterating selected objects catches
        # multi-mesh NIFs (e.g. separate body parts).
        try:
            selected = list(context.selected_objects) if context.selected_objects else []
        except Exception:
            selected = []

        # Fall back to active object when nothing is selected
        try:
            if not selected and context.active_object:
                selected = [context.active_object]
                selected += [
                    c for c in context.active_object.children_recursive
                    if c.type == 'MESH'
                ]
        except Exception:
            pass

        for obj in selected:
            if obj.type != 'MESH':
                continue
            try:
                obj.fo4_mesh_type = mesh_type
            except Exception:
                pass
            try:
                obj.fo4_collision_type = coll_type
            except Exception:
                pass
            obj['nif_version'] = '20.2.0.7'
            obj['nif_user_version'] = 12
            obj['nif_bs_version'] = 130
            obj['nif_target_game'] = 'FO4'
            obj['nif_export_modifiers'] = True
            obj['nif_export_collision'] = True
            obj['nif_rename_bones'] = True
            obj['nif_blender_xf'] = False

        # Default scene game version to FO4 if not yet set
        try:
            if not getattr(context.scene, 'fo4_game_version', None):
                context.scene.fo4_game_version = 'FO4'
        except Exception:
            pass

    @staticmethod
    def apply_textures_to_active(texture_paths: list, root):
        """Apply provided texture paths (relative to root) to the active mesh."""
        import os
        from . import texture_helpers

        obj = bpy.context.active_object
        if not obj or obj.type != 'MESH' or not texture_paths:
            return

        abs_paths = []
        for t in texture_paths:
            p = os.path.join(root, t) if root else t
            if os.path.exists(p):
                abs_paths.append(p)
        if not abs_paths:
            return

        mat = texture_helpers.TextureHelpers.setup_fo4_material(obj)
        for tex in abs_paths:
            tex_type = texture_helpers.TextureHelpers.detect_fo4_texture_type(tex)
            texture_helpers.TextureHelpers.install_texture(obj, tex, tex_type, replace=False)


class FO4_OT_AddCompoundCollision(bpy.types.Operator):
    """Add compound (multi-part) convex collision hulls to the active mesh."""
    bl_idname = "fo4.add_compound_collision"
    bl_label = "Add Compound Collision"
    bl_description = (
        "Generate multiple convex collision hull parts (UCX_) for the active "
        "mesh using trimesh VHACD (if installed) or bounding-box splitting."
    )
    bl_options = {'REGISTER', 'UNDO'}

    num_parts: bpy.props.IntProperty(
        name="Number of Parts",
        description="Maximum number of convex hull parts to generate",
        default=4,
        min=1,
        max=16,
    )

    def execute(self, context):
        obj = context.active_object
        if not obj or obj.type != 'MESH':
            self.report({'ERROR'}, "Select a mesh object first")
            return {'CANCELLED'}
        ok, msg, ucx_objs = MeshHelpers.add_compound_collision(obj, self.num_parts)
        if ok:
            self.report({'INFO'}, msg)
            return {'FINISHED'}
        self.report({'ERROR'}, msg)
        return {'CANCELLED'}

    def invoke(self, context, event):
        return context.window_manager.invoke_props_dialog(self)


_CLASSES = [
    FO4_OT_AddCompoundCollision,
]


def register():
    """Register mesh helper functions"""
    for cls in _CLASSES:
        try:
            bpy.utils.register_class(cls)
        except Exception as e:
            print(f"[Mesh Helpers] Could not register {cls.__name__}: {e}")


def unregister():
    """Unregister mesh helper functions"""
    for cls in reversed(_CLASSES):
        try:
            bpy.utils.unregister_class(cls)
        except Exception:
            pass
