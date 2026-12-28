"""
Export helper functions for Fallout 4 mod creation
"""

from .op_utils import op_exists as _op_exists
import bpy
import os
import json
import re
import sys
import traceback

from . import fo4_bone_names as _bn

# FO4 game units per metre (Havok scale).  Must match operators._FO4_UNIT_SCALE_INV.
_FO4_UNIT_SCALE_INV = 69.99125


class ExportHelpers:
    """Helper functions for exporting to Fallout 4"""

    # Notes from _prepare_mesh_for_nif about meshes that had no UV map
    # (restored from the original NIF, or given a placeholder), shown in the
    # export message instead of only the console.
    _uv_notes = []
    _scale_notes = []   # 2026-12-10: unit-scale decisions for untagged models (see _infer_fo4_scale_for_untagged)

    @staticmethod
    def _take_uv_notes() -> str:
        notes = list(dict.fromkeys(ExportHelpers._uv_notes))
        ExportHelpers._uv_notes.clear()
        snotes = list(dict.fromkeys(ExportHelpers._scale_notes))
        ExportHelpers._scale_notes.clear()
        return ((("  [UV: " + "; ".join(notes) + "]") if notes else "")
                + (("  [Scale: " + "; ".join(snotes) + "]") if snotes else ""))

    # Vertex group names used exclusively for FO4 procedural wind on vegetation.
    # Meshes whose groups are all in this set don't need an armature to export.
    _WIND_GROUP_NAMES = frozenset({
        'Wind', 'wind', 'WIND',
        'WindWeight', 'windweight', 'WINDWEIGHT',
        'WindStiff', 'windstiff',
    })

    # FO4 LOD vertex groups — used by the renderer to select faces per LOD
    # distance level.  No armature is needed; blocking export on these is wrong.
    _LOD_GROUP_NAMES = frozenset({
        'LOD0', 'LOD1', 'LOD2', 'LOD3', 'LOD4',
        'lod0', 'lod1', 'lod2', 'lod3', 'lod4',
    })

    # All vertex group names that are valid without an armature
    _ARMATURE_FREE_GROUP_NAMES = _WIND_GROUP_NAMES | _LOD_GROUP_NAMES

    @staticmethod
    def _is_partition_group(name):
        """True for FO4 dismemberment/segment partition groups (e.g.
        'FO4 Seg 000', or the legacy 'SBP_32' naming from older scenes).

        These mark every vertex of a shape/body-part with weight 1.0 for pyNIF
        to convert into a BSSubIndexTriShape/FO4Segment partition — they are
        not a skinning weight and must not count toward the 4-bone-influence
        limit.
        """
        upper = name.upper()
        return upper.startswith("FO4 SEG") or upper.startswith("SBP_")

    @staticmethod
    def _is_vegetation_object(obj):
        """Return True if *obj* is a vegetation/plant asset.

        Vegetation in FO4 uses procedural in-engine wind driven by the Wind
        vertex group — no armature skeleton is needed or wanted.  The check
        looks for four signals in priority order:
        1. ``fo4_mesh_type == 'VEGETATION'`` — the real, user-facing "Mesh
           Type" dropdown (a proper RNA EnumProperty; read via getattr, not
           .get(), since it isn't a custom ID property).
        2. ``fo4_object_type == 'VEGETATION'`` custom property on the object.
        3. ``fo4_shader_type == 'vegetation'`` or ``fo4_core_profile == 'foliage'``
           on any of the object's materials.
        4. All vertex groups are recognised wind-weight group names.

        NOTE: a ``VERTEX_ALPHA`` colour attribute's mere *presence* was tried
        as a 5th signal (the theory being that FO4's BSLeafAnimNode reads
        this channel as per-vertex wind-sway weight, so an already-wind-
        enabled NIF import would carry it). Checked directly against a real
        mod's assets and reverted: a static Red Rocket building shape ALSO
        had a VERTEX_ALPHA attribute, uniformly 1.0 with zero correlation to
        vertex height — indistinguishable from the vegetation samples, which
        were *also* uniformly 1.0 (one didn't even have the attribute at
        all). This channel's presence (even a non-uniform one) is not a
        reliable vegetation signal in real-world NIFs; do not reintroduce it
        without a much stronger, verified-on-real-assets distinguishing test.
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
        if obj.vertex_groups:
            if all(vg.name in ExportHelpers._WIND_GROUP_NAMES
                   for vg in obj.vertex_groups):
                return True
        return False

    @staticmethod
    def detect_fo4_object_class(obj):
        """Detect the FO4 object class for *obj*.

        Returns one of:
        - ``'VEGETATION'``  – trees, plants, shrubs (vertex-group wind, no armature)
        - ``'CHARACTER'``   – player / NPC (armature with the FO4 character bones: COM, Pelvis, SPINE1, LArm_Hand...)
        - ``'CREATURE'``    – creature / animal (armature, non-NPC bone names)
        - ``'STATIC'``      – static prop / architecture (no armature)
        - ``'WEAPON'``      – weapon (explicit override or naming convention)

        An explicit ``fo4_object_type`` custom property on the object always
        wins over auto-detection.
        """
        forced = obj.get("fo4_object_type", "")
        if forced:
            return forced.upper()

        # fo4_weapon_animation.build_weapon_rig() parents a weapon mesh to a
        # Blender-only animation-authoring armature (for previewing
        # fire/reload poses before FBX->HKX export) and tags both the mesh
        # and the armature with fo4_weapon_type. Without this check, the
        # generic "parented to an armature with non-NPC bone names" rule
        # below would misclassify that weapon as CREATURE.
        if obj.get("fo4_weapon_type") or getattr(obj, "fo4_mesh_type", "") == "WEAPON":
            return 'WEAPON'

        # Power Armor and other rigid, unskinned armor pieces (tagged by
        # FO4_OT_CreatePowerArmorPiece) attach to their own frame bone rather
        # than deforming with the human skeleton -- classify like a static
        # prop, not skinned clothing.
        if obj.get("fo4_rigid_armor"):
            return 'STATIC'

        if ExportHelpers._is_vegetation_object(obj):
            return 'VEGETATION'

        # Locate armature (parent or modifier)
        arm = None
        if obj.parent and obj.parent.type == 'ARMATURE':
            arm = obj.parent
        else:
            for mod in getattr(obj, 'modifiers', []):
                if mod.type == 'ARMATURE' and getattr(mod, 'object', None):
                    arm = mod.object
                    break

        if arm:
            bone_names = [b.name for b in arm.data.bones]
            if _bn.is_character_skeleton(bone_names):
                return 'CHARACTER'
            return 'CREATURE'

        return 'STATIC'

    @staticmethod
    def _is_collision_mesh(obj):
        """Return True if *obj* is a collision or occlusion mesh.

        Collision/occlusion meshes are invisible in-game and do not need
        textures or a closed (manifold) surface.  They are identified by:
        - The ``fo4_collision`` custom property set by :func:`add_collision_mesh`
        - The ``UCX_`` prefix (Fallout 4 / FBX naming convention)
        - The ``_COLLISION`` suffix (legacy add-on naming convention)
        """
        if obj.get("fo4_collision"):
            return True
        name_upper = obj.name.upper()
        return name_upper.startswith("UCX_") or name_upper.endswith("_COLLISION")

    @staticmethod
    def is_inside_out(obj):
        """True if ``obj`` is a closed mesh whose faces point inward.

        Uses the signed volume of the mesh, corrected for a mirrored (negative
        scale) transform because applying that scale flips the winding on export.
        Open meshes (sheets, fronds, cups) have no meaningful volume and return
        False, so this never guesses about them.
        """
        try:
            import bmesh
            if obj.type != 'MESH' or not obj.data.polygons:
                return False
            bm = bmesh.new()
            try:
                bm.from_mesh(obj.data)
                if any(len(e.link_faces) != 2 for e in bm.edges):
                    return False  # not closed -> volume is meaningless
                vol = bm.calc_volume(signed=True)
            finally:
                bm.free()
            if abs(vol) < 1e-12:
                return False
            if obj.matrix_world.determinant() < 0.0:
                vol = -vol
            return vol < 0.0
        except Exception:
            return False

    @staticmethod
    def validate_before_export(obj):
        """Validate object before export.

        Returns (success, blocking_issues).  Texture warnings are printed to
        the console but never block the export — a mesh can be exported without
        textures and textured in the CK or Outfit Studio afterwards.
        """
        from . import mesh_helpers, texture_helpers, notification_system

        blocking = []   # hard errors — stop the export
        warnings = []   # soft issues — logged but export continues

        if obj.type == 'MESH':
            is_collision = ExportHelpers._is_collision_mesh(obj)

            # The UV & Texture Kit's checker swaps the materials for a grid;
            # exporting then would write the grid instead of the real ones.
            if any(s.material and s.material.name == "FO4_UVChecker" for s in obj.material_slots):
                blocking.append(f"'{obj.name}' still shows the UV checker: turn it off "
                                "(UV & Texture Kit > Toggle UV Checker) before exporting.")

            # Geometry validation — non-manifold edges, missing UVs, and
            # poly-count violations are hard blockers for all visible meshes.
            success, mesh_issues = mesh_helpers.MeshHelpers.validate_mesh(
                obj, is_collision=is_collision
            )
            if not success:
                blocking.extend(mesh_issues)

            # Texture validation is advisory only — missing or unloaded textures
            # warn the user but must not prevent geometry from being exported.
            # Collision and occlusion meshes are intentionally untextured.
            if not is_collision and any(s.material for s in obj.material_slots):
                tex_ok, texture_issues = texture_helpers.TextureHelpers.validate_textures(obj)
                if not tex_ok:
                    warnings.extend(texture_issues)
            elif not is_collision:
                # Without a material PyNifly writes the shape with no shader
                # block at all (no textures, no BGSM). Every shape in vanilla
                # has one: 13,024 of 13,024 vanilla SetDressing/Landscape/
                # Architecture/Props/Furniture NIFs checked, 2026-11-04.
                warnings.append(
                    f"'{obj.name}' has no material, so it exports with no shader "
                    "(no textures or BGSM in game). Add a material first, for "
                    "example with the BGSM or texture tools.")

            # Wind data staleness — advisory only, matching the texture-warning
            # treatment above. Vegetation whose "Wind" group/vertex-colors no
            # longer match the current geometry (e.g. new geometry joined on
            # after the original wind setup) won't fail export, but the pieces
            # will visibly separate from each other under in-game wind sway —
            # see animation_helpers.scan_wind_readiness's coverage/staleness
            # checks for the root cause this catches.
            if obj.vertex_groups.get("Wind"):
                from . import animation_helpers as _anim_helpers
                _wind_ready, _wind_issues, _ = _anim_helpers.AnimationHelpers.scan_wind_readiness(obj)
                if not _wind_ready:
                    warnings.extend(_wind_issues)

            # Inside-out check — advisory. A closed mesh whose triangle winding
            # (and therefore normals) point inward exports fine but renders
            # invisible/see-through from outside in NifSkope and in game, because
            # FO4 culls back faces; "Double Sided" only hides it. Seen on the
            # Glowing Sea sponge set (2026-09).
            if not is_collision and ExportHelpers.is_inside_out(obj):
                warnings.append(
                    f"'{obj.name}' looks inside-out (its faces point inward). "
                    "It will look transparent from outside in-game. Fix: Edit Mode, "
                    "select all, Mesh > Normals > Recalculate Outside (Shift+N)."
                )

            # Bone weight limit (FO4 supports max 4 influences per vertex) — hard block.
            # Dismemberment partition groups (SBP_*) tag every vertex with weight
            # 1.0 for pyNIF's BSDismemberSkinInstance conversion — they are not a
            # skinning weight and must be excluded from this count.
            if obj.vertex_groups and obj.parent and obj.parent.type == 'ARMATURE':
                _bone_group_idx = {
                    vg.index for vg in obj.vertex_groups
                    if not ExportHelpers._is_partition_group(vg.name)
                }
                for v in obj.data.vertices:
                    influences = [
                        g for g in v.groups
                        if g.weight > 0.001 and g.group in _bone_group_idx
                    ]
                    if len(influences) > 4:
                        blocking.append(
                            f"Vertex {v.index} has {len(influences)} bone influences "
                            "(max 4 for FO4). Run 'Enforce Bone Limit' before export."
                        )
                        break

        elif obj.type == 'ARMATURE':
            from . import animation_helpers
            success, anim_issues = animation_helpers.AnimationHelpers.validate_animation(obj)
            if not success:
                blocking.extend(anim_issues)

        if warnings:
            print(f"[FO4 Export] Warnings (export will proceed): {'; '.join(warnings)}")

        return len(blocking) == 0, blocking

    @staticmethod
    def nif_exporter_available():
        """Check if the Niftools v0.1.1 exporter operator is registered."""
        blender_version = bpy.app.version
        version_str = f"{blender_version[0]}.{blender_version[1]}"
        export_scene = getattr(bpy.ops, "export_scene", None)
        if not export_scene:
            return False, f"bpy.ops.export_scene missing (Blender {version_str})"

        if not _op_exists("export_scene.nif"):
            if blender_version >= (4, 0, 0):
                return False, "Niftools exporter not registered; official v0.1.1 targets Blender ≤3.6. Install a 4.x-compatible fork or use 3.6 for export."
            return False, "Niftools exporter not registered"

        if blender_version >= (4, 0, 0):
            return True, "Niftools exporter detected on Blender 4.x (ensure compatibility; experimental)"

        return True, "Niftools exporter available"

    @staticmethod
    def pynifly_exporter_available():
        """Check if the PyNifly exporter operator (BadDogSkyrim/PyNifly) is registered.

        PyNifly is the recommended NIF exporter for Blender 4.x and 5.x.  It
        registers ``bpy.ops.export_scene.pynifly`` when installed.

        Returns
        -------
        tuple[bool, str]
            ``(True, message)`` when PyNifly is ready, ``(False, reason)`` otherwise.
        """
        export_scene = getattr(bpy.ops, "export_scene", None)
        if not export_scene:
            return False, "bpy.ops.export_scene not available"
        if _op_exists("export_scene.pynifly"):
            return True, "PyNifly exporter available (BadDog / BadDogSkyrim)"
        return False, (
            "PyNifly not installed - click 'Auto-Install PyNifly' in the Setup & Status panel "
            "to auto-download and install it"
        )

    @staticmethod
    def get_nif_exporter_info():
        """Return which NIF exporter is active and whether it is available.

        Priority order (highest to lowest):
          1. **PyNifly** (BadDogSkyrim) - preferred for Blender 4.x / 5.x
          2. **Niftools v0.1.1**        - legacy, Blender 3.6 LTS only

        Returns
        -------
        tuple[str, bool, str]
            ``(exporter_name, available, message)`` where *exporter_name* is
            one of ``"pynifly"``, ``"niftools"``, or ``"none"``.
        """
        pynifly_ok, pynifly_msg = ExportHelpers.pynifly_exporter_available()
        if pynifly_ok:
            return "pynifly", True, pynifly_msg

        nif_ok, nif_msg = ExportHelpers.nif_exporter_available()
        if nif_ok:
            return "niftools", True, nif_msg

        return "none", False, (
            f"No NIF exporter installed.  "
            f"PyNifly: {pynifly_msg}.  "
            f"Niftools v0.1.1: {nif_msg}."
        )

    @staticmethod
    def _safe_enum(props, key, preferred, fallbacks=None):
        """Return *preferred* if it is a valid choice for the enum property *key*
        in *props*, otherwise try each item in *fallbacks* in order.

        Falls back to *preferred* unchanged when the property does not expose
        enum_items (so callers never pass an empty string to the operator).
        Returns ``None`` only when fallbacks are exhausted and enum_items are
        verifiably available.
        """
        try:
            enum_items = props[key].enum_items
            valid = {item.identifier for item in enum_items}
            if preferred in valid:
                return preferred
            for val in (fallbacks or []):
                if val in valid:
                    return val
            # preferred is not in this build's enum; skip the kwarg
            return None
        except Exception:
            # Property doesn't expose enum_items – assume preferred is valid
            return preferred

    @staticmethod
    def _build_nif_export_kwargs(filepath):
        """Assemble kwargs for the NIF exporter (Niftools v0.1.1) for Fallout 4.

        Fallout 4 NIF format requirements enforced by these settings:
          - NIF version 20.2.0.7 / user version 12 / user_version_2 130
            (automatically selected by game="FALLOUT_4")
          - BSTriShape geometry nodes – selected by the FALLOUT_4 game profile;
            do NOT use NiTriShape for FO4 or meshes will be invisible in-game.
          - BSLightingShaderProperty for materials (game profile handles this).
          - Tangent-space normal maps: use_tangent_space must be True so the
            exporter emits the tangent/bitangent vectors FO4 shaders expect.
          - Scale: 1 Blender unit = 1 NIF unit (scale_correction=1.0).
          - Geometry must be triangulated; apply_modifiers=True applies the
            temporary Triangulate modifier added by _prepare_mesh_for_nif.
        """
        kwargs = {
            "filepath": filepath,
            "use_selection": True,
        }

        try:
            props = bpy.ops.export_scene.nif.get_rna_type().properties
            prop_keys = props.keys()

            # ----------------------------------------------------------------
            # Game profile – FALLOUT_4 sets NIF 20.2.0.7 with user version 12
            # and user_version_2 130, and forces BSTriShape geometry nodes
            # which are required by Fallout 4's renderer.
            # Niftools v0.1.1 valid identifier: 'FALLOUT_4'.
            # ----------------------------------------------------------------
            if "game" in prop_keys:
                game_val = ExportHelpers._safe_enum(props, "game", "FALLOUT_4")
                if game_val:
                    kwargs["game"] = game_val

            # Export as a NIF geometry file, not a KF animation file.
            if "export_type" in prop_keys:
                et_val = ExportHelpers._safe_enum(
                    props, "export_type", "nif", fallbacks=["NIF", "nif_and_kf"]
                )
                if et_val:
                    kwargs["export_type"] = et_val

            # ----------------------------------------------------------------
            # Tangent space – FO4 BSLightingShaderProperty normal maps require
            # tangent vectors in the NIF.  Without this the mesh appears
            # flat-lit in-game regardless of the normal map texture.
            # Niftools v0.1.1 may expose this as 'use_tangent_space'.
            # ----------------------------------------------------------------
            for tkey in ("use_tangent_space", "tangent_space"):
                if tkey in prop_keys:
                    kwargs[tkey] = True
                    break

            # Keep smoothing consistent; only set when the property exists and
            # the value is a recognised enum item.
            if "smoothing" in prop_keys:
                smooth_val = ExportHelpers._safe_enum(props, "smoothing", "SMOOTH")
                if smooth_val:
                    kwargs["smoothing"] = smooth_val

            # 1 Blender unit = 1 NIF unit for FO4 (do not rescale geometry).
            if "scale_correction" in prop_keys:
                kwargs["scale_correction"] = 1.0

            # Apply modifiers so the temporary Triangulate modifier added by
            # _prepare_mesh_for_nif is baked into the exported geometry.
            if "apply_modifiers" in prop_keys:
                kwargs["apply_modifiers"] = True

            # Static (non-skinned) meshes do not carry skin data; flatten_skin
            # would corrupt weights on rigged actors so leave it False.
            if "flatten_skin" in prop_keys:
                kwargs["flatten_skin"] = False

        except Exception:
            # If anything goes wrong introspecting the operator, fall back to
            # the minimal set of kwargs so the export can still be attempted.
            pass

        return kwargs

    @staticmethod
    def _build_pynifly_export_kwargs(filepath):
        """Assemble kwargs for PyNifly (by BadDog) for Fallout 4 NIF export.

        Tested version: PyNifly V30.2.0 (the option notes below were written against V27.0.0; V30.2.0 only adds export_all_bones).
        Installed automatically from bundled/ on first addon load (BadDog's permission).

        V27.0.0 ExportSettings defaults and our overrides:
          - ``target_game = "FO4"``       → Fallout 4 BSTriShape/BSSubIndexTriShape format
                                            (V27 operator property; ExportSettings uses "game")
          - ``export_modifiers = True``   → apply modifiers before export
                                            (V27 defaults False — critical override)
          - ``export_colors = True``      → write vertex colours (LOD & alpha blending in CK)
                                            (V27 defaults True — explicit for safety)
          - ``blender_xf = False``        → NIF-native coordinates, no 90° rotation
                                            (V27 defaults False — explicit for safety)
          - ``rename_bones = True``       → convert Blender .L/.R names back to NIF names
                                            (V27 defaults True — explicit for safety)
          - ``export_animations = False`` → skip animation data for static/LOD props
                                            (V27 defaults True — critical override)
          - ``write_bodytri = False``     → no BODYTRI extra data for non-character meshes
                                            (V27 defaults True — critical override)
          - ``export_pose = False``       → export at rest/bind pose, not current pose
                                            (V27 default False — explicit to block intuit_defaults)

        V27 properties left at their defaults (correct for FO4):
          - ``rotate_bones_pretty = False``    → don't reorient bones cosmetically
          - ``rename_bones_niftools = False``  → use BadDog naming, not NifTools
          - ``preserve_hierarchy = False``     → flat BSSubIndexTriShape style

        NOTE: ``export_collision`` does not exist in PyNifly V27.  Collision is
        exported automatically when UCX_-named objects with a PASSIVE rigid body
        are present in the selection.  The caller adds UCX_ children before invoking.

        Runtime RNA introspection (get_rna_type().properties) keeps this code
        resilient to property additions/renames in future PyNifly releases.

        Credit: PyNifly by BadDog (BadDogSkyrim) - https://github.com/BadDogSkyrim/PyNifly
        """
        kwargs: dict = {
            "filepath": filepath,
        }
        try:
            props = bpy.ops.export_scene.pynifly.get_rna_type().properties
            prop_keys = props.keys()

            # ── Selection-only export ─────────────────────────────────────────
            # use_selection restricts export to the currently-selected objects.
            # The caller deselects everything then selects only the target mesh
            # (+ its UCX_ collision child) before invoking, so this is critical.
            if "use_selection" in prop_keys:
                kwargs["use_selection"] = True

            # ── Target game ──────────────────────────────────────────────────
            # V27 operator uses "target_game"; ExportSettings class uses "game".
            # "FO4" selects Fallout 4 BSTriShape / BSSubIndexTriShape format.
            # Always pass a game value — if _safe_enum returns None the property
            # exists but FO4 wasn't found in its enum; fall through and try raw
            # string assignment so PyNifly still gets "FO4" rather than
            # defaulting silently to Skyrim/SSE.
            for game_key in ("target_game", "game"):
                if game_key in prop_keys:
                    game_val = ExportHelpers._safe_enum(
                        props, game_key, "FO4",
                        fallbacks=["FALLOUT4", "Fallout4", "FALLOUT_4"],
                    )
                    kwargs[game_key] = game_val if game_val else "FO4"
                    break

            # ── Disable PyNifly's own game auto-detection ────────────────────
            # ExportNIF.intuit_defaults defaults to True and is only forced
            # False inside the operator's invoke() (UI path). We call execute()
            # directly via bpy.ops (no invoke()), so without this override
            # ExportNIF.execute() silently re-derives target_game from the
            # selection via _discover_game() and OVERWRITES the value set
            # above. For objects with no armature (or an armature lacking the
            # internal PYN_GAME_PROP marker) _discover_game() falls through to
            # a hard-coded "SKYRIM" default, regardless of what we pass in --
            # this was silently downgrading every unskinned export (static
            # props, architecture, furniture, weapons) to Skyrim's legacy
            # NiTriShape format and is why FO4-only blocks like
            # bhkNPCollisionObject/bhkPhysicsSystem never made it into those
            # files. Must explicitly opt out so our target_game sticks.
            if "intuit_defaults" in prop_keys:
                kwargs["intuit_defaults"] = False

            # ── Apply modifiers ───────────────────────────────────────────────
            # V27 defaults to False — must override to True so decimation,
            # triangulate, and other pre-export modifiers are baked in.
            for mod_key in ("export_modifiers", "apply_modifiers"):
                if mod_key in prop_keys:
                    kwargs[mod_key] = True
                    break

            # ── Vertex colours ────────────────────────────────────────────────
            # V27 defaults True; explicit so CK gets vertex colour for LOD and
            # alpha blending.
            if "export_colors" in prop_keys:
                kwargs["export_colors"] = True

            # ── Coordinate system ─────────────────────────────────────────────
            # blender_xf=False: export raw Blender coordinates as-is to the NIF.
            # FO4 NIFs are imported by PyNifly at 1:1 scale (no transform applied),
            # so no inverse transform is needed on export either.
            if "blender_xf" in prop_keys:
                kwargs["blender_xf"] = False

            # ── Bone naming ───────────────────────────────────────────────────
            # rename_bones converts Blender .L/.R suffixes back to NIF L/R
            # prefix convention.  Must match the setting used on import.
            if "rename_bones" in prop_keys:
                kwargs["rename_bones"] = True

            # ── Animations ───────────────────────────────────────────────────
            # V27 defaults True — override to False so no empty animation data
            # is embedded in static prop / LOD NIFs.
            if "export_animations" in prop_keys:
                kwargs["export_animations"] = False

            # ── BODYTRI extra data ────────────────────────────────────────────
            # V27 defaults True — override to False for static prop / LOD
            # exports.  Only character meshes with BodySlide morphs need it.
            if "write_bodytri" in prop_keys:
                kwargs["write_bodytri"] = False

            # ── Pose position ─────────────────────────────────────────────────
            # New in V27.  False = export at bind/rest pose (correct for FO4
            # armor and clothing — the CK binds at rest).  Explicitly set to
            # block V27's intuit_defaults logic from overriding this on armature
            # exports.
            if "export_pose" in prop_keys:
                kwargs["export_pose"] = False

            # ── Scale (legacy property, dropped in V27) ───────────────────────
            for scale_key in ("scale_factor", "scale_correction"):
                if scale_key in prop_keys:
                    kwargs[scale_key] = 1.0
                    break

        except Exception:
            pass  # fall back to minimal kwargs on any introspection error

        return kwargs

    @staticmethod
    def _snapshot_and_fix_emissive_for_export(objects):
        """Work around PyNifly exporting Emissive Color/Multiple as flat white.

        PyNifly's exporter (io_scene_nifly/nif/shader_io.py) reads a shape's
        Emissive Color/Multiple straight from whichever node is linked into
        the material's Material Output socket::

            shape.shader.properties.Emissive_Mult = self.shader_node.inputs['Emission Strength'].default_value
            shape.shader.properties.Emissive_Color[i] = self.shader_node.inputs[em].default_value[i]

        For our materials that node is the outer Principled BSDF, not the
        "Fallout 4 MTS" node group PyNifly itself builds on import. Our BSDF's
        "Emission Color" input is wired to the Glow Map texture (a deliberate
        repurposing for an in-Blender glow preview) and its "Emission
        Strength" sits at Blender's plain default of 1.0 — neither carries the
        mesh's real baked tint. That tint is still sitting untouched on the
        "Fallout 4 MTS" group node's own unconnected "Emission Color"/
        "Emission Strength" inputs (that's what PyNifly used to populate them
        on import), but PyNifly's export never looks there.

        This snapshots each exported material's current wiring, temporarily
        unlinks/overwrites the outer node's Emission Color/Strength with the
        group's true values so PyNifly's export reads the right numbers, and
        returns a list of restore-info dicts. Always pair this with a
        ``_restore_emissive_after_export`` call in a ``finally`` block so the
        artist's actual node graph (Glow Map link included) is put back
        exactly as it was, regardless of whether the export succeeded.
        """
        restore = []
        seen_materials = set()
        for obj in objects or []:
            mat = getattr(obj, 'active_material', None)
            if mat is None or not getattr(mat, 'use_nodes', False) or mat.node_tree is None:
                continue
            if mat.name in seen_materials:
                continue
            seen_materials.add(mat.name)
            nt = mat.node_tree
            try:
                mo = next((n for n in nt.nodes if n.type == 'OUTPUT_MATERIAL'), None)
                if mo is None or not mo.inputs[0].is_linked:
                    continue
                shader_node = mo.inputs[0].links[0].from_node

                # The "Fallout 4 MTS" (or "... - Face") group node holding the
                # real, never-overwritten tint values.
                grp = next(
                    (n for n in nt.nodes
                     if n.type == 'GROUP' and n.node_tree
                     and 'Fallout 4 MTS' in n.node_tree.name),
                    None)
                if grp is None or grp is shader_node:
                    continue  # nothing to copy from, or already the source of truth

                if 'Emission Color' in shader_node.inputs:
                    em_key = 'Emission Color'
                elif 'Emission' in shader_node.inputs:
                    em_key = 'Emission'
                else:
                    continue
                if 'Emission Strength' not in shader_node.inputs:
                    continue
                if 'Emission Color' not in grp.inputs or 'Emission Strength' not in grp.inputs:
                    continue

                color_in = shader_node.inputs[em_key]
                strength_in = shader_node.inputs['Emission Strength']

                entry = {
                    'material': mat,
                    'color_input_name': em_key,
                    'color_was_linked': color_in.is_linked,
                    'color_link_from': None,
                    'color_default': tuple(color_in.default_value[:]),
                    'strength_was_linked': strength_in.is_linked,
                    'strength_link_from': None,
                    'strength_default': strength_in.default_value,
                }
                if color_in.is_linked:
                    link = color_in.links[0]
                    entry['color_link_from'] = (link.from_node.name, link.from_socket.name)
                    nt.links.remove(link)
                if strength_in.is_linked:
                    link = strength_in.links[0]
                    entry['strength_link_from'] = (link.from_node.name, link.from_socket.name)
                    nt.links.remove(link)

                # A shape that uses a BGSM gets its glow from the BGSM. PyNifly
                # fills the MTS group's Emission Color from the BGSM's
                # emittance on import, so copying it wrote the BGSM colour
                # into the NIF, where the game's own files had black: plants
                # exported that way stopped showing in game and came back
                # when the NIF Emissive Color was set to 0,0,0 (tested in game
                # 2026-11-11, GSFungs01 / GSFungusSpore7). Black with a BGSM is
                # also a vanilla layout (596 vanilla glow-map shapes). Shapes
                # without a BGSM keep the tint: there the NIF is the material.
                _bgsm = str(mat.get("BSLSP_Shader_Name") or mat.get("fo4_bgsm_path") or "")
                if _bgsm.lower().endswith((".bgsm", ".bgem")):
                    color_in.default_value = (0.0, 0.0, 0.0, 1.0)[:len(color_in.default_value)]
                    strength_in.default_value = 1.0
                else:
                    color_in.default_value = tuple(grp.inputs['Emission Color'].default_value[:])
                    strength_in.default_value = grp.inputs['Emission Strength'].default_value

                restore.append(entry)
            except Exception as _e:
                print(f"[FO4Export] Emissive pre-export fix skipped for "
                      f"'{mat.name if mat else '?'}': {_e}")
        return restore

    @staticmethod
    def _restore_emissive_after_export(restore):
        """Undo ``_snapshot_and_fix_emissive_for_export``'s temporary rewiring."""
        for entry in restore or []:
            try:
                mat = entry['material']
                nt = mat.node_tree
                mo = next((n for n in nt.nodes if n.type == 'OUTPUT_MATERIAL'), None)
                if mo is None or not mo.inputs[0].is_linked:
                    continue
                shader_node = mo.inputs[0].links[0].from_node
                em_key = entry['color_input_name']
                if em_key not in shader_node.inputs or 'Emission Strength' not in shader_node.inputs:
                    continue
                color_in = shader_node.inputs[em_key]
                strength_in = shader_node.inputs['Emission Strength']

                color_in.default_value = entry['color_default']
                strength_in.default_value = entry['strength_default']

                if entry['color_was_linked'] and entry['color_link_from']:
                    from_node_name, from_socket_name = entry['color_link_from']
                    from_node = nt.nodes.get(from_node_name)
                    if from_node is not None and from_socket_name in from_node.outputs:
                        nt.links.new(from_node.outputs[from_socket_name], color_in)
                if entry['strength_was_linked'] and entry['strength_link_from']:
                    from_node_name, from_socket_name = entry['strength_link_from']
                    from_node = nt.nodes.get(from_node_name)
                    if from_node is not None and from_socket_name in from_node.outputs:
                        nt.links.new(from_node.outputs[from_socket_name], strength_in)
            except Exception as _e:
                print(f"[FO4Export] Emissive post-export restore failed: {_e}")

    @staticmethod
    def _prepare_mesh_for_nif(obj):
        """Prepare a mesh object so it meets Fallout 4 / PyNifly / Niftools v0.1.1 requirements.

        Performs (in order):
          1. Apply pending scale and rotation transforms – unapplied transforms
             are the single most common cause of distorted geometry in-game.
             This step is ALWAYS performed regardless of the "Apply Transforms"
             setting in the Export panel; leaving scale unapplied previously
             caused exports to silently land at the wrong (÷70) in-game size
             (see the note below), so the checkbox there is display-only for
             this path and export always applies transforms for safety.
          1.5. Remove doubles at the "Remove Doubles Threshold" set in the
             Export panel (mirrors ``mesh_helpers.optimize_mesh``'s own
             remove-doubles step so the two don't drift apart). Skipped when
             the threshold is 0. Honors "Preserve UVs" by only merging verts
             whose UVs also match, so texture seams are never collapsed.
          2. Ensure at least one UV map exists – both exporters require UV
             coordinates on every exported mesh.
          3. Add a temporary ``_FO4_Triangulate`` modifier when the mesh
             contains quads or n-gons, because FO4 BSTriShape only stores
             triangles.  PyNifly can handle quads internally, but the
             modifier guarantees a clean result for both exporters.
          4. Enable Auto Smooth for consistent tangent/normal export (skipped
             silently on Blender 4.x where the attribute was removed).

        Returns a list of modifier names that were added.  The caller MUST
        remove them after export so the user's mesh is not permanently altered.
        """
        added_modifiers = []

        if bpy.context.mode != 'OBJECT':
            bpy.ops.object.mode_set(mode='OBJECT')

        bpy.context.view_layer.objects.active = obj
        obj.select_set(True)

        # Force single-user mesh data BEFORE any of the mutating steps below
        # (unweighted-vertex fix, Remove Doubles, UV creation, etc.) -- not
        # just before the scale/rotation apply, which used to be the only
        # place this was checked (and only conditionally, inside `if
        # needs_scale or needs_rot:`). Confirmed as a real, reproducible bug:
        # when an object arrives here with scale/rotation already at
        # identity (e.g. a mesh laid out via linked/Alt-D duplicates for
        # variation, which deliberately share one mesh datablock across
        # several objects), that scale/rotation branch never ran its own
        # single-user copy, so the Remove Doubles step below rewrote the
        # SHARED datablock in place via bmesh -- silently mutating every
        # other object still pointing at that same data, not just this one.
        # This reproduced independent of Blender version (it's not an
        # engine bug, just a missing guard in our own code) and explains a
        # real user report: a duplicated/rearranged mesh plus its
        # separately-generated collision object ending up with corrupted/
        # mismatched geometry after export, even though the collision
        # generator's own code was already careful about single-user data.
        try:
            if obj.data and obj.data.users > 1:
                obj.data = obj.data.copy()
        except Exception:
            pass

        # 0. Fix unweighted vertices ------------------------------------------
        #    Vertices with zero total bone weight cause NIF exporters to produce
        #    corrupted or missing geometry.  For skinned meshes: assign to nearest
        #    bone.  For vegetation (no armature): generate a Wind weight gradient.
        from . import mesh_helpers as _mh_prep
        _mh_prep.MeshHelpers.fix_unweighted_vertices(obj)

        # 1. Apply scale and rotation -----------------------------------------
        #    Unapplied scale causes geometry to arrive at the wrong size in FO4;
        #    unapplied rotation causes normals to point in the wrong direction.
        try:
            needs_scale = obj.scale[:] != (1.0, 1.0, 1.0)
            needs_rot = obj.rotation_euler[:] != (0.0, 0.0, 0.0)
        except Exception:
            needs_scale = needs_rot = True

        # A mirrored placement -- an odd number of negative scale axes, the
        # standard way modders flip a linked-duplicate instance (Alt-D) left/
        # right for variety without re-unwrapping it -- has a negative
        # transform determinant. Applying that scale below correctly bakes
        # the mirrored geometry and flips the triangle winding to match (so
        # the mesh keeps looking right in Blender's own viewport), but it
        # does NOT touch the UV data -- UVs are plain 2D coordinates with no
        # concept of the 3D mirror. The result is a mesh whose 3D winding is
        # now mirrored but whose UVs still assume the original, unmirrored
        # orientation. That mismatch is invisible in Blender (which derives
        # backface/shading from the transform at render time) but corrupts
        # the tangent basis PyNifly bakes into the NIF, which is read out as
        # a flipped/wrong texture in Creation Kit and in-game. Confirmed as a
        # real, reproducible cause of "the UV came out wrong on export" for
        # objects placed via Alt-D + negative scale even when the source
        # mesh and its UVs were never directly touched.
        try:
            is_mirrored = (obj.scale.x * obj.scale.y * obj.scale.z) < 0.0
        except Exception:
            is_mirrored = False

        if needs_scale or needs_rot:
            # transform_apply raises "Cannot apply to a multi-user data" when the
            # mesh datablock is shared (a common result of Alt-D / imported dupes).
            # That failure was silently swallowed, leaving scale unapplied so
            # validate_before_export blocked the whole export ("scale not
            # applied") — forcing the user onto PyNifly's raw export, which then
            # writes the mesh at its downsized ÷70 size.  Make the data single-
            # user first so the apply actually succeeds.
            try:
                if obj.data and obj.data.users > 1:
                    obj.data = obj.data.copy()
            except Exception:
                pass
            # Isolate `obj` before transform_apply -- it operates on EVERY
            # currently selected object, not just the one passed in here.
            # export_scene_as_single_nif calls _prepare_mesh_for_nif() once
            # per mesh in a loop that deliberately leaves each earlier
            # mesh selected afterward (see that loop's own comment: clearing
            # the selection there used to make "Export Entire Scene as NIF"
            # silently drop all but one shape). Without isolating here too,
            # this transform_apply call used to also re-apply to every one
            # of those still-selected earlier meshes. When several of them
            # were still sharing mesh data with each other (Alt-D linked
            # duplicates -- the normal way to tile repeated building
            # pieces), Blender bakes each selected object's own transform
            # into that SAME shared datablock in sequence, collapsing every
            # instance onto one blended position -- reproducing exactly
            # "everything I add ends up in the middle" on export. Save and
            # restore the prior selection instead of a plain
            # select_all(DESELECT), so this doesn't reintroduce the
            # single-shape-dropped bug that comment already fixed once.
            _prev_selected = [so for so in bpy.context.selected_objects if so is not obj]
            try:
                bpy.ops.object.select_all(action='DESELECT')
                obj.select_set(True)
                bpy.context.view_layer.objects.active = obj
                try:
                    bpy.ops.object.transform_apply(location=False, rotation=True, scale=True)
                except Exception:
                    # Last resort: fold rotation+scale into the mesh via matrix math
                    # when the operator context rejects the call.  Location is kept on
                    # the object (matching transform_apply(location=False)).
                    try:
                        import mathutils
                        loc, rot, scale = obj.matrix_basis.decompose()
                        rs = rot.to_matrix().to_4x4() @ mathutils.Matrix.Diagonal(scale.to_4d())
                        obj.data.transform(rs)
                        obj.matrix_basis = mathutils.Matrix.Translation(loc)
                    except Exception:
                        pass  # continue; validation will surface any remaining issue
            finally:
                for so in _prev_selected:
                    try:
                        so.select_set(True)
                    except Exception:
                        pass

            if is_mirrored:
                # Compensate for the mirror bake above by flipping every UV's
                # U coordinate, so the exported UV winding stays correctly
                # paired with the now-mirrored 3D winding instead of silently
                # exporting a mismatched tangent basis for this instance.
                try:
                    _uv_layer_mirror = obj.data.uv_layers.active
                    if _uv_layer_mirror is not None:
                        for _loop_mirror in _uv_layer_mirror.data:
                            _loop_mirror.uv.x = 1.0 - _loop_mirror.uv.x
                        print(
                            f"[FO4 Add-on] '{obj.name}' had a mirrored (negative "
                            "scale) transform — flipped its UVs to compensate "
                            "before export."
                        )
                except Exception:
                    pass

        # 1.5. Remove doubles ----------------------------------------------------
        #    The Export panel's "Remove Doubles Threshold" slider previously had
        #    no effect on the actual export -- it only ever fed the separate
        #    "Optimize for FO4" operator family (mesh_helpers.optimize_mesh).
        #    Read the same addon preferences that operator uses so the two
        #    stay in sync, and actually run it here.
        try:
            from . import preferences as _prefs_mod
            _prefs = _prefs_mod.get_preferences()
            _threshold = getattr(_prefs, "optimize_remove_doubles_threshold", 0.0001) if _prefs else 0.0001
            _preserve_uvs = getattr(_prefs, "optimize_preserve_uvs", True) if _prefs else True
        except Exception:
            _threshold, _preserve_uvs = 0.0001, True

        if _threshold and _threshold > 0.0:
            try:
                # Pre-check for near-duplicate vertices with a lightweight
                # KD-tree BEFORE touching the mesh at all. Remove Doubles used
                # to run its full bmesh from_mesh/to_mesh round-trip
                # unconditionally on EVERY export, even a freshly-imported,
                # completely unedited mesh that already has clean topology
                # (Billy's own repro: import a stock FO4 NIF, change nothing,
                # export -- UV comes out wrong via our export, but not via
                # PyNifly's raw export, which never touches the mesh at all).
                # That made this bmesh surgery the one remaining structural
                # difference between our export and PyNifly's raw export on
                # an otherwise byte-identical mesh. Skip it entirely when
                # there is nothing to merge, so an already-clean mesh reaches
                # the exporter completely untouched, exactly like PyNifly's
                # own path.
                import mathutils as _mu_dd
                _verts = obj.data.vertices
                _kd = _mu_dd.kdtree.KDTree(len(_verts))
                for _i, _v in enumerate(_verts):
                    _kd.insert(_v.co, _i)
                _kd.balance()
                _has_dupes = False
                for _i, _v in enumerate(_verts):
                    for (_co, _idx, _dist) in _kd.find_range(_v.co, _threshold):
                        if _idx != _i:
                            _has_dupes = True
                            break
                    if _has_dupes:
                        break

                if _has_dupes:
                    import bmesh as _bmesh_dd
                    # Vanilla NIFs duplicate vertices on purpose at hard edges
                    # (one normal per NIF vertex), so merging them rounded off
                    # every hard edge of a re-exported vanilla mesh (ammo box
                    # lid: 293 of 422 normals lost, 2026-11-04). Record each
                    # face corner's normal first and put it back afterwards as
                    # a custom normal: the mesh looks the same, and
                    # _split_hard_edges_for_nif re-splits it for the NIF.
                    _me_dd = obj.data
                    _cn_dd = ([c.vector.copy() for c in _me_dd.corner_normals]
                              if hasattr(_me_dd, "corner_normals") else None)
                    _kd_cn, _cn_list = None, []
                    if _cn_dd is not None:
                        _eps = (max(obj.dimensions) or 1.0) * 1e-3
                        _kd_cn = _mu_dd.kdtree.KDTree(len(_me_dd.loops))
                        for _p in _me_dd.polygons:
                            for _li in _p.loop_indices:
                                _kd_cn.insert(_me_dd.vertices[_me_dd.loops[_li].vertex_index].co
                                              + _p.normal * _eps, len(_cn_list))
                                _cn_list.append(_cn_dd[_li])
                        _kd_cn.balance()
                    _bm = _bmesh_dd.new()
                    _bm.from_mesh(obj.data)
                    _uv_layer = _bm.loops.layers.uv.active
                    _kwargs = {'verts': _bm.verts, 'dist': _threshold}
                    if _preserve_uvs and _uv_layer is not None and "use_uvs=" in (getattr(_bmesh_dd.ops.remove_doubles, "__doc__", "") or ""):
                        _kwargs['use_uvs'] = True
                    _bmesh_dd.ops.remove_doubles(_bm, **_kwargs)
                    _bm.normal_update()
                    _bm.to_mesh(obj.data)
                    _bm.free()
                    obj.data.update()
                    if _kd_cn is not None:
                        _new_cn = []
                        for _p in _me_dd.polygons:
                            for _li in _p.loop_indices:
                                _q = (_me_dd.vertices[_me_dd.loops[_li].vertex_index].co
                                      + _p.normal * _eps)
                                _new_cn.append(tuple(_cn_list[_kd_cn.find(_q)[1]]))
                        for _p in _me_dd.polygons:
                            _p.use_smooth = True
                        _me_dd.normals_split_custom_set(_new_cn)
                        _me_dd.update()
                    # Force a full dependency-graph refresh. Without this, the
                    # exporter (which reads the evaluated mesh) could still
                    # see stale pre-merge topology/UV state on some Blender
                    # builds -- surfacing as garbled UVs even though the
                    # merge itself succeeded.
                    try:
                        bpy.context.view_layer.update()
                        bpy.context.evaluated_depsgraph_get().update()
                    except Exception:
                        pass
            except Exception as _dd_err:
                print(f"[FO4 Add-on] Remove Doubles skipped for '{obj.name}': {_dd_err}")

        # 2. Ensure UV map -------------------------------------------------------
        #    Both Niftools v0.1.1 and PyNifly require at least one UV map.
        #
        #    If the mesh already has a UV map (e.g. imported from an existing NIF
        #    with textures assigned), we keep it and repair it instead of
        #    overwriting it with a smart-project that won't align to the texture.
        #
        #    If there truly is no UV map, create one via smart_project as a
        #    placeholder so the exporter doesn't crash; the user should unwrap
        #    properly before final export.
        _uv_restored = False
        if not obj.data.uv_layers:
            # A piece imported from a NIF (or a game mesh) that lost its UV
            # map gets the original UVs back, triangle by triangle, before
            # any placeholder unwrap is considered.
            try:
                from . import nif_roundtrip as _nrt_uv
                _uv_restored, _uv_note = _nrt_uv.restore_uvs_from_source(obj)
            except Exception as _uve:
                _uv_restored, _uv_note = False, f"UV restore failed: {_uve}"
            if _uv_restored:
                ExportHelpers._uv_notes.append(f"'{obj.name}' had no UV map: {_uv_note}")
            else:
                ExportHelpers._uv_notes.append(
                    f"WARNING: '{obj.name}' had no UV map and it could not be restored "
                    f"({_uv_note}); a placeholder unwrap was made, so its texture will "
                    f"not line up in game -- give it its UV map back before exporting")
        if not obj.data.uv_layers:
            obj.data.uv_layers.new(name="UVMap")
            try:
                # Only THIS object may be in Edit Mode: with the rest of the
                # export selected, Blender's multi-object Edit Mode made
                # Smart UV Project re-unwrap every selected mesh, so one
                # UV-less piece squeezed the UVs of 8 of 12 shapes of a cliff
                # (tree, bushes, cliff body) into 0-1 in the exported NIF
                # while the Blender scene looked fine (2026-11-11).
                from .mesh_helpers import MeshHelpers as _MHuv
                _MHuv.smart_project_only(obj, angle_limit=66.0)
                print(
                    f"[FO4 Add-on] '{obj.name}' had no UV map — created one via "
                    "smart_project. For textured meshes, unwrap manually and align "
                    "UVs to the existing texture before exporting."
                )
            except Exception:
                try:
                    bpy.ops.object.mode_set(mode='OBJECT')
                except Exception:
                    pass
        else:
            # Mesh already has UVs — silently repair any flipped islands.
            # Flipped UV islands (CW winding in Blender space) become CCW after
            # the NIF V-flip, inverting the tangent basis and making those faces
            # appear black or invisible in the Creation Kit preview / in-game.
            try:
                from . import fo4_uv_tools as _uv
                uv_warnings = _uv.auto_fix_uv_before_export(obj)
                for w in uv_warnings:
                    print(f"[FO4 UV] {obj.name}: {w}")
                from . import uv_texture_fit as _uvfit     # 2026-12-27: says so when the UV is reversed; never flips here
                ExportHelpers._uv_notes.extend(_uvfit.export_warnings(obj))
            except Exception as _uv_err:
                print(f"[FO4 UV] UV auto-fix skipped for '{obj.name}': {_uv_err}")

        # 3. Triangulate ---------------------------------------------------------
        #    FO4 BSTriShape / BSSubIndexTriShape nodes only store triangles.
        #    Add a temporary Triangulate modifier (removed after export) to
        #    guarantee a clean tri-only mesh reaches the exporter.
        has_non_tris = any(len(p.vertices) > 3 for p in obj.data.polygons)
        if has_non_tris:
            mod = obj.modifiers.new(name="_FO4_Triangulate", type='TRIANGULATE')
            mod.quad_method = 'BEAUTY'
            mod.ngon_method = 'BEAUTY'
            try:
                mod.keep_custom_normals = True
            except AttributeError:
                pass  # older Blender builds lack this flag
            added_modifiers.append(mod.name)

        # 4. Auto Smooth ---------------------------------------------------------
        #    Ensures exported tangent vectors are coherent with mesh normals.
        #    The attribute was removed in Blender 4.x; skip cleanly.
        if hasattr(obj.data, "use_auto_smooth"):
            obj.data.use_auto_smooth = True
            if hasattr(obj.data, "auto_smooth_angle"):
                obj.data.auto_smooth_angle = 3.14159265358979  # 180° – smooth all

        return added_modifiers
    
    @staticmethod
    def _infer_fo4_scale_for_untagged(obj):
        """Best-effort ×70 scale factor for a mesh that never got the
        ``fo4_unit_scale`` tag -- i.e. it never went through this addon's own
        import pipeline (a BlenderKit asset, hand-modeled content, anything
        added via Blender's native File > Append/Link, etc.).

        Without this, such an object silently skips the ×70 restoration
        entirely and gets written to the NIF at its native Blender-metre
        scale directly -- confirmed on a real case: an untagged BlenderKit
        bush exported at its native ~0.56-unit height with zero restoration,
        ending up ~70x too small in-game/NifSkope (exactly the same class of
        bug as the FBX-import-side version of this issue, just showing up on
        export instead of import for content that bypassed our import
        tagging altogether).

        Blender's own native convention is metres; assume the standard ×70
        conversion applies unless the object is already suspiciously large
        (i.e. plausibly already at Havok scale for some other reason --
        genuine FO4-scale content runs into the hundreds of units for a full
        character, vs. single digits to a few tens for typical props/
        vegetation modeled at real-world metre scale).

        Returns the scale factor to use, or None if the object looks like it
        might already be at Havok scale (left untouched, matching the
        pre-existing behaviour for tagged objects with no scale needed).
        """
        try:
            dims = obj.dimensions
            if max(dims.x, dims.y, dims.z) < 20.0:
                return _FO4_UNIT_SCALE_INV
        except Exception:
            pass
        # Case added 2026-12-10 (Billy's freeway roots): models built in Blender
        # metres that are 20 m or longer (a 32.6 m Meshy root) fell through to
        # "already game units" and exported 70x too small (32.6 units = 0.46 m).
        # Size alone cannot tell a 32 m metre model from a 32-unit game-unit
        # one, so this case is chosen by an explicit preference ("My models are
        # built in metres"), and never for a raw PyNifly NIF import (those carry
        # pyn* markers and really are in game units). Without the preference
        # the old result (None) stays, but the export message now says so.
        try:
            big = max(obj.dimensions)
            from_nif = any(str(k).lower().startswith("pyn") for k in obj.keys())
            prefs = None
            try:
                from . import preferences as _pr
                prefs = _pr.get_preferences()
            except Exception:
                prefs = None
            # per-file switch too (scene property), for one .blend or when prefs are unavailable
            try:
                scene_flag = bool(bpy.context.scene.get("fo4_untagged_models_in_metres", False))
            except Exception:
                scene_flag = False
            if (not from_nif and (scene_flag or (prefs is not None
                    and getattr(prefs, "untagged_models_in_metres", False)))):
                ExportHelpers._scale_notes.append(
                    f"'{obj.name}' ({big:.1f} m) treated as metres (preference on): x70 to "
                    f"{big * _FO4_UNIT_SCALE_INV:.0f} game units")
                return _FO4_UNIT_SCALE_INV
            if not from_nif:
                ExportHelpers._scale_notes.append(
                    f"WARNING: '{obj.name}' is {big:.1f} Blender units with no unit tag; exported "
                    f"as GAME units ({big:.1f} units = {big / _FO4_UNIT_SCALE_INV:.2f} m in game). If you "
                    f"built it in metres, turn on 'My models are built in metres' (Settings) and export again")
        except Exception:
            pass
        return None

    @staticmethod
    def _find_collision_mesh(obj):
        """Return a collision object associated with *obj*, if any.

        Checks (in order):
        1. Direct children of *obj* that carry the ``fo4_collision`` flag AND
           whose name matches ``UCX_{obj.name}`` (most specific / fastest).
        2. Any direct child with the ``fo4_collision`` flag (less specific).
        3. Scene siblings whose name matches ``UCX_{name}`` (Fallout 4 / FBX
           convention) or the legacy ``{name}_COLLISION`` suffix.
        4. A single unclaimed native-collision object (``pynRigidBody`` set --
           PyNifly's own import-time marker for a ``bhkPhysicsSystem`` shape,
           the same property our own authoring tools set) sharing *obj*'s
           ``fo4_source_nif``. Real FO4 assets imported with pre-existing
           native Havok collision arrive this way -- unparented, no
           ``fo4_collision`` flag, no UCX_ name -- so none of checks 1-3 ever
           matched them, and a plain reimport-then-reexport of such an asset
           silently dropped its collision entirely (confirmed on
           gsfungusbarnacletrap01.nif). Only fires when exactly one such
           object exists for this source NIF -- with more than one, we can't
           tell which real mesh each collision shape belongs to (no parent/
           spatial data survives import), and guessing wrong would attach
           the wrong collision rather than none at all.
        """
        ucx_name = f"UCX_{obj.name}".upper()
        legacy_name = f"{obj.name}_COLLISION".upper()

        # Fastest path: parented children – prefer exact name match
        for child in obj.children:
            if child.get("fo4_collision") and child.name.upper() == ucx_name:
                return child
        for child in obj.children:
            if child.get("fo4_collision"):
                return child

        for scene in getattr(obj, 'users_scene', []):
            for o in scene.objects:
                if o is obj:
                    continue
                oname = o.name.upper()
                if oname == ucx_name or oname == legacy_name:
                    return o

        source_nif = obj.get("fo4_source_nif")
        if source_nif:
            for scene in getattr(obj, 'users_scene', []):
                candidates = [
                    o for o in scene.objects
                    if o is not obj and o.get("pynRigidBody")
                    and o.get("fo4_source_nif") == source_nif
                ]
                if len(candidates) == 1:
                    return candidates[0]
        return None

    @staticmethod
    def _ck_crash_texture_note(meshes):
        """' -- WARNING: ...' naming every DDS the meshes' materials use that
        the Creation Kit can't load (nvtt_helpers.dds_block_size_problem), or
        ''. The NIF itself is fine, so this warns instead of blocking; it used
        to be only a console line from validate_textures' power-of-2 check."""
        try:
            from .nvtt_helpers import dds_block_size_problem, read_dds_dimensions
        except Exception:
            return ""
        problems, seen = [], set()
        for m in meshes:
            for slot in getattr(m, "material_slots", []):
                mat = slot.material
                if not mat or not mat.use_nodes:
                    continue
                for node in mat.node_tree.nodes:
                    img = getattr(node, "image", None) if node.type == 'TEX_IMAGE' else None
                    if not img or not img.filepath:
                        continue
                    path = os.path.normpath(bpy.path.abspath(img.filepath, library=img.library))
                    if path in seen or not path.lower().endswith('.dds'):
                        continue
                    seen.add(path)
                    if dds_block_size_problem(path):
                        w, h = read_dds_dimensions(path)
                        problems.append(f"{os.path.basename(path)} ({w}x{h})")
        if not problems:
            return ""
        return (" -- WARNING: the Creation Kit crashes loading " + ", ".join(problems)
                + ": compressed DDS sizes must be multiples of 4. Resize them "
                  "(e.g. to 4096x4096) before using this mesh in the CK.")

    @staticmethod
    def _split_hard_edges_for_nif(meshes):
        """Give each mesh a temporary copy split at its hard edges, for the
        export only; returns what _restore_split_meshes() needs.

        A NIF vertex holds exactly one normal, so wherever the shading breaks
        (flat-shaded faces, sharp edges, custom normals) vanilla meshes carry
        separate vertices (WoodCrate01: 165 positions with 2+ normals).
        PyNifly only splits at UV seams and writes one normal per vertex, so a
        flat-shaded cube came out with 14 vertices and smeared, rounded
        shading (checked 2026-11-04). The copy is split at every edge whose
        two sides shade differently and keeps the original corner normals as
        custom normals, so PyNifly writes the right normal on each side. The
        user's mesh is put back unchanged afterwards.
        """
        import bmesh
        import math as _m
        done = []
        cos_tol = _m.cos(_m.radians(1.0))
        for obj in meshes:
            if obj.type != 'MESH' or not obj.data.polygons:
                continue
            me = obj.data
            if hasattr(me, "corner_normals"):
                cn = [c.vector.copy() for c in me.corner_normals]
            else:
                me.calc_normals_split()
                cn = [l.normal.copy() for l in me.loops]
            bm = bmesh.new()
            bm.from_mesh(me)
            bm.faces.ensure_lookup_table()
            # corner normal per (face index, vertex) of the original mesh
            fv_norm = {}
            for p in me.polygons:
                for li in p.loop_indices:
                    fv_norm[(p.index, me.loops[li].vertex_index)] = cn[li]
            hard = []
            for e in bm.edges:
                if len(e.link_faces) != 2:
                    continue
                f1, f2 = e.link_faces
                for v in e.verts:
                    n1 = fv_norm.get((f1.index, v.index))
                    n2 = fv_norm.get((f2.index, v.index))
                    if n1 is not None and n2 is not None and n1.dot(n2) < cos_tol:
                        hard.append(e)
                        break
            if not hard:
                bm.free()
                continue
            # remember each corner's normal by face index and corner position
            corner_ns = [[fv_norm[(f.index, l.vert.index)] for l in f.loops] for f in bm.faces]
            bmesh.ops.split_edges(bm, edges=hard)
            tmp = me.copy()
            bm.to_mesh(tmp)
            bm.free()
            new_ns = [None] * len(tmp.loops)
            for p in tmp.polygons:
                for k, li in enumerate(p.loop_indices):
                    new_ns[li] = tuple(corner_ns[p.index][k])
            for p in tmp.polygons:
                p.use_smooth = True
            tmp.normals_split_custom_set(new_ns)
            tmp.update()
            obj.data = tmp
            done.append((obj, me, tmp, len(hard)))
            print(f"[FO4Export] {obj.name}: split {len(hard)} hard edge(s) for the NIF "
                  f"({len(me.vertices)} -> {len(tmp.vertices)} vertices)")
        return done

    @staticmethod
    def _restore_split_meshes(done):
        for obj, orig, tmp, _n in done:
            try:
                obj.data = orig
                if tmp.users == 0:
                    bpy.data.meshes.remove(tmp)
            except Exception as exc:
                print(f"[FO4Export] could not restore {obj.name}'s mesh: {exc}")

    @staticmethod
    def _absolute_segment_file_note(filepath):
        """' -- WARNING: ...' when the exported NIF's skinned shapes point at
        their segment (.ssf) file by an absolute path, or ''.

        PyNifly writes the reference relative ("Meshes\\...\\x.ssf") only when
        the NIF is saved somewhere under a "Meshes" folder; anywhere else
        (Downloads, Desktop) it embeds the full disk path, which will not
        exist on players' PCs. Vanilla uses relative paths: 1,667 of the 1,667
        armor/clothes/body BSSubIndexTriShapes with a segment file (the other
        609 have none), checked 2026-11-04."""
        try:
            from io_scene_nifly.pyn import pynifly as _pyn
            nif = _pyn.NifFile(str(filepath))
            bad = sorted({s.segment_file for s in nif.shapes
                          if getattr(s, "blockname", "") == "BSSubIndexTriShape"
                          and re.match(r"^([A-Za-z]:[\\/]|[\\/])", s.segment_file or "")})
        except Exception:
            return ""
        if not bad:
            return ""
        return (" -- WARNING: the segment file is referenced by a full disk path ("
                + bad[0] + "), which will not exist on players' PCs; vanilla always "
                "uses a path relative to Data. Export the NIF into a "
                "folder under Meshes (for example Downloads\\MyMod\\Meshes\\Armor\\MyArmor\\) "
                "so the reference is written as Meshes\\...\\name.ssf, and ship the .ssf with it.")

    @staticmethod
    def _hide_siblings_from_pynifly(obj, keep):
        """Hide everything else visible under *obj*'s top-level parent and
        return what was hidden (see _unhide_objects).

        PyNifly 30.1+ exports a selected shape's whole nif: the root and
        everything visible under it. Single-object export means just *obj*,
        and the siblings were not in the game-unit session either, so they
        came out at Blender-metre size (AmmoBoxNotSkinned's lid at 0.25
        instead of 17.73, 2026-11-03). PyNifly skips hidden objects.
        """
        top = obj
        while top.parent is not None:
            top = top.parent
        if top is obj:
            return []
        keep = set(keep)
        p = obj
        while p is not None:
            keep.add(p)
            p = p.parent
        hidden = []
        for o in top.children_recursive:
            if o in keep:
                continue
            try:
                if o.hide_get():
                    continue
                o.hide_set(True)
                hidden.append(o)
            except RuntimeError:
                pass  # not in this view layer
        return hidden

    @staticmethod
    def _unhide_objects(objs):
        for o in objs:
            try:
                o.hide_set(False)
            except (ReferenceError, RuntimeError):
                pass

    @staticmethod
    def _hide_collision_from_pynifly(meshes):
        """Remove ``pynCollisionTarget`` from *meshes* for the PyNifly call.

        PyNifly finds collision through that property (nif/collision.py,
        export_collisions) and packs it itself. Its compressed-mesh packer
        asserts at 255 triangles, so a collision over that killed the whole
        export: "pack_compressed_mesh: max 255 quads per section (got 335)",
        a Meshy GLB with a hull-fallback custom collision, 2026-11-03. The
        collision is attached after export by patch_native_collision_multi
        (as a convex hull the Creation Kit can load), so PyNifly does not
        need to see it. Only targets that patch will write are hidden.
        Returns (mesh, target) pairs for _restore_collision_for_pynifly.
        """
        hidden = []
        for m in meshes:
            target = m.get("pynCollisionTarget")
            if not target:
                continue
            if any(c.name == target for c in ExportHelpers._find_collision_meshes(m)):
                del m["pynCollisionTarget"]
                hidden.append((m, target))
        return hidden

    @staticmethod
    def _restore_collision_for_pynifly(hidden):
        for m, target in hidden:
            try:
                m["pynCollisionTarget"] = target
            except ReferenceError:
                pass

    @staticmethod
    def _find_collision_meshes(obj):
        """Return ALL collision objects associated with *obj*, as a list.

        ``fo4.generate_multi_convex_collision`` ("Multi-Piece Convex
        Collision" / the custom-collision generator) creates several
        ``UCX_<name>_00``, ``UCX_<name>_01``, ... children, each tagged
        ``fo4_collision`` -- but :meth:`_find_collision_mesh` (singular)
        only ever returns the FIRST parented child it finds. Every export
        call site that built its export selection from that single result
        (NIF export, scale round-trip, batch export) silently dropped every
        piece but one, so a multi-piece collision generated in Blender
        shipped in-game with just one convex hull instead of the whole set
        -- confirmed as a real bug matching a user report of custom
        collision "not working correctly". This returns every parented
        ``fo4_collision`` child, falling back to :meth:`_find_collision_mesh`
        (single-piece / legacy / native-import cases) when there are none.
        """
        pieces = [c for c in obj.children if c.get("fo4_collision")]
        # Hand-modelled pieces: UCX_<name> plus UCX_<name>_<anything>, as
        # children or scene siblings (the usual way collision blocks around
        # a doorway or cave mouth are authored).
        prefix = f"UCX_{obj.name}".upper()
        seen = {id(p) for p in pieces}
        for scene in getattr(obj, 'users_scene', []):
            for o in scene.objects:
                n = o.name.upper()
                if (o is not obj and o.type == 'MESH' and id(o) not in seen
                        and (n == prefix or n.startswith(prefix + "_"))):
                    pieces.append(o)
                    seen.add(id(o))
        if pieces:
            return sorted(pieces, key=lambda o: o.name)
        single = ExportHelpers._find_collision_mesh(obj)
        return [single] if single is not None else []

    @staticmethod
    def _find_connect_points(obj):
        """Return all connect-point child objects (parent and child kinds)
        anywhere under *obj*, so they survive being included in the export
        selection.

        PyNifly identifies connect points purely by Blender object name --
        ``BSConnectPointParents::P-<name>`` (an attachment point FOR other
        things, e.g. a scope/magazine attaching to this weapon) or
        ``BSConnectPointChildren::C-<name>`` (how this object attaches to
        something else, e.g. a weapon attaching to a hand bone) -- gathered
        from whatever is in ``bpy.context.selected_objects`` at export time
        (see ``nif/connectpoint.py``'s ``is_parent``/``is_child``). Without
        this, connect points a user hand-built under the weapon object were
        silently excluded every export, since export_mesh_to_nif explicitly
        deselects everything and selects only ``[obj, collision]``.
        """
        found = []
        stack = list(obj.children)
        while stack:
            child = stack.pop()
            name = child.name
            if name.startswith("BSConnectPointParents") or name.startswith("BSConnectPointChildren"):
                found.append(child)
            stack.extend(child.children)
        return found

    @staticmethod
    def _find_skinned_armature(obj):
        """Return the armature *obj* is skinned to (via an Armature modifier,
        falling back to a direct ARMATURE-type parent), or None."""
        for m in obj.modifiers:
            if m.type == 'ARMATURE' and m.object is not None:
                return m.object
        if obj.parent is not None and obj.parent.type == 'ARMATURE':
            return obj.parent
        return None

    @staticmethod
    def _scale_armature_bones(armature_obj, factor):
        """Multiply every edit-bone head/tail by *factor*, in place — used to
        move a skinned armature's bind-pose bones in lockstep with a mesh's
        own ×70 export-scale restoration.

        Deliberately does NOT touch the armature object's own ``.scale`` /
        ``transform_apply`` — a skinned mesh is normally parented to its
        armature (standard Blender "Parent > Armature Deform"), and scaling
        the parent object's own transform double-applies through that
        parent-child relationship (confirmed empirically: Blender's
        ``transform_apply`` does not reliably compensate the child's world
        transform when the operation is isolated to just the armature via a
        context override). Editing edit-bone coordinates directly never
        touches the object-level transform, so it can't leak into children.
        """
        prev_active = bpy.context.view_layer.objects.active
        _was_hidden = armature_obj.hide_get()
        if _was_hidden:
            armature_obj.hide_set(False)
        bpy.context.view_layer.objects.active = armature_obj
        bpy.ops.object.mode_set(mode='EDIT')
        for eb in armature_obj.data.edit_bones:
            eb.head = eb.head * factor
            eb.tail = eb.tail * factor
        bpy.ops.object.mode_set(mode='OBJECT')
        if _was_hidden:
            armature_obj.hide_set(True)
        if prev_active is not None:
            bpy.context.view_layer.objects.active = prev_active

    @staticmethod
    def _write_kit_credits(obj, filepath):
        """If ``obj`` (or, for a merged multi-object export, any of the
        objects that fed into it) has kit/creator/license metadata set via
        the fo4_kit_name / fo4_kit_creator / fo4_kit_license custom
        properties, append a de-duplicated credit line to a CREDITS.txt file
        next to the exported NIF. This is the one thing every export call
        site funnels through, so it is the single place to hook this without
        touching a dozen separate operators.

        Nothing is written when no kit metadata is set on the object -- an
        original, non-kit mesh produces no CREDITS.txt at all.
        """
        kit_name = str(getattr(obj, "fo4_kit_name", "") or "").strip()
        kit_creator = str(getattr(obj, "fo4_kit_creator", "") or "").strip()
        kit_license = str(getattr(obj, "fo4_kit_license", "") or "").strip()
        if not (kit_name or kit_creator or kit_license):
            return

        out_dir = os.path.dirname(str(filepath)) or "."
        credits_path = os.path.join(out_dir, "CREDITS.txt")

        parts = []
        parts.append(kit_name if kit_name else "(unnamed kit)")
        if kit_creator:
            parts.append(f"by {kit_creator}")
        if kit_license:
            parts.append(f"— license: {kit_license}")
        line = "Asset kit: " + "  ".join(parts)

        existing = ""
        if os.path.exists(credits_path):
            try:
                with open(credits_path, "r", encoding="utf-8") as f:
                    existing = f.read()
            except Exception:
                existing = ""

        # Same kit credited more than once (multiple meshes from one pack) —
        # only need the line in the file once.
        if line.strip() in [l.strip() for l in existing.splitlines()]:
            return

        header = (
            "Asset credits for this mod\n"
            "Generated by Mossy's Blender addon from per-object kit metadata.\n"
            "Include this information in your mod page / readme as required by each kit's license.\n"
            + ("-" * 70) + "\n"
        )
        try:
            with open(credits_path, "a", encoding="utf-8") as f:
                if not existing.strip():
                    f.write(header)
                f.write(line + "\n")
        except Exception as e:
            print(f"[FO4Export] Could not write {credits_path}: {e}")

    @staticmethod
    def _vertex_alpha_varies(obj, tol=0.01):
        """True when the mesh's wind alpha really changes across it (PyNifly's VERTEX_ALPHA layer, else the alpha
        of every colour layer). Flat alpha (all 1.0) is no wind. Unreadable -> False (nothing changes)."""
        try:
            import numpy as _np_a
            cas = obj.data.color_attributes
            va = cas.get("VERTEX_ALPHA")
            layers = [(va, 0)] if va is not None else [(c, 3) for c in cas]
            for c, ch in layers:
                n = len(c.data)
                if not n:
                    continue
                arr = _np_a.empty(n * 4, _np_a.float32)
                c.data.foreach_get("color", arr)
                v = arr.reshape(-1, 4)[:, ch]
                if float(v.max() - v.min()) > tol:
                    return True
            return False
        except Exception:
            return False

    @staticmethod
    def _prepare_wind_materials(objs, filepath):
        """Before the NIF is written: a wind plant whose material file has
        Tree off gets its own <name>_Wind.bgsm (see
        bgsm_helpers.ensure_wind_material). Returns the notes for the report."""
        notes = []
        # Added 2026-11-17 (GSFungusTree10 came out all black in game): a mesh that had no vertex colours and
        # was given wind only through a VERTEX_ALPHA attribute is written by PyNifly with vertex-colour RGB
        # 0,0,0 -- and the game multiplies the texture by it. Such a mesh gets a white "Col" layer first.
        # Meshes that already have any other colour layer are not touched.
        for o in objs:
            try:
                if getattr(o, "type", "") != 'MESH':
                    continue
                cas = o.data.color_attributes
                if cas.get("VERTEX_ALPHA") is not None and all(c.name == "VERTEX_ALPHA" for c in cas):
                    col = cas.new("Col", 'FLOAT_COLOR', 'POINT')
                    for d in col.data:
                        d.color = (1.0, 1.0, 1.0, 1.0)
                    n = f"{o.name}: wind only, no vertex colours -> white colour layer added (else black in game)"
                    notes.append(n)
                    print(f"[FO4Export] {n}")
            except Exception as exc:
                print(f"[FO4Export] could not check vertex colours of {getattr(o, 'name', o)}: {exc}")
        try:
            from . import bgsm_helpers as _bh_w
        except Exception:
            return notes
        # Added 2026-12-04 (Billy's GSFungusTree05: half of the new leaf card missing next to the branch and no
        # sway). The mesh came from a NIF whose shader already has Tree_Anim, and the card brought painted wind
        # alpha, but nothing had marked its material for wind, so the .bgsm stayed Tree off: the game then reads
        # the alpha as transparency and the alpha test cuts the low (branch-side) half. Case: shader flags carry
        # TREE_ANIM + the vertex alpha really varies + the material is not marked yet -> mark it, so the step below
        # gives a Tree-off .bgsm its own <name>_Wind.bgsm. Meshes already marked, without Tree_Anim, or with flat
        # alpha are left exactly as before.
        for o in objs:
            try:
                if getattr(o, "type", "") != 'MESH' or o.get("fo4_lod_level") or o.get("fo4_no_wind"):
                    continue
                if not ExportHelpers._vertex_alpha_varies(o):
                    continue
                for s in getattr(o, "material_slots", []):
                    m = s.material
                    if m is None or m.get("fo4_bgsm_tree"):
                        continue
                    f2 = m.get("Shader_Flags_2")
                    if not isinstance(f2, str):
                        f2 = getattr(getattr(m, "pyn_shader", None), "Shader_Flags_2", "")
                    if isinstance(f2, str) and "TREE_ANIM" in f2.upper():
                        m["fo4_bgsm_tree"] = True
                        n = (f"{o.name}: wind painted and Tree_Anim on, but its material was not marked for wind "
                             f"-> marked (else the wind paint is read as transparency)")
                        notes.append(n)
                        print(f"[FO4Export] {n}")
            except Exception as exc:
                print(f"[FO4Export] could not check the wind flags of {getattr(o, 'name', o)}: {exc}")
        for o in objs:
            if getattr(o, "type", "") != 'MESH' or o.get("fo4_lod_level"):
                continue
            for s in getattr(o, "material_slots", []):
                try:
                    n = _bh_w.ensure_wind_material(s.material, filepath)
                except Exception as exc:
                    n = f"could not check the wind material of {o.name}: {exc}"
                if n and n not in notes:
                    notes.append(n)
                    print(f"[FO4Export] wind material: {n}")
        return notes

    @staticmethod
    def export_mesh_to_nif(obj, filepath):
        """Export mesh to NIF format, preferring PyNifly then Niftools v0.1.1,
        falling back to FBX when neither is installed.

        Exporter priority:
          1. **PyNifly** (BadDogSkyrim) - preferred for Blender 4.x / 5.x
          2. **Niftools v0.1.1**        - legacy, Blender 3.6 LTS only
          3. **FBX fallback**           - when no NIF exporter is available

        Pre-export preparation (applied automatically, reversed after export):
          - Scale and rotation transforms are applied so geometry arrives at the
            correct size and orientation in Fallout 4.
          - A UV map is created (smart-unwrapped) if the mesh has none.
          - A temporary Triangulate modifier is added when the mesh has quads /
            n-gons because FO4 BSTriShape nodes require triangles only.

        The NIF/FBX exporters are notoriously sensitive to stray vertex groups.
        If a mesh contains weights but isn't skinned to an armature the export
        can produce collapsed or otherwise corrupted geometry.  We fail early in
        that case so the user can clean up the mesh.
        """
        ExportHelpers._uv_notes.clear()
        ExportHelpers._scale_notes.clear()

        if not filepath or not str(filepath).strip():
            return False, "Export filepath is empty — choose a destination file first"

        filepath = str(filepath).strip()

        # PyNifly-imported NIFs name multiple NiTriShapes that share a base
        # name with a ":<index>" suffix (e.g. "GSFungusTreeCluster01:39",
        # confirmed directly from a real PYNIFLY IMPORT NIF log). When a LOD/
        # export tool builds a filename straight from such an obj.name (e.g.
        # "GSFungusTreeCluster01:39_LOD_0.nif"), the colon lands INSIDE the
        # filename, not just after a drive letter. NTFS treats "name:rest" as
        # an Alternate Data Stream reference -- Windows silently creates an
        # empty 0-byte file named only the part before the first colon
        # ("GSFungusTreeCluster01") with no extension, while the actual NIF
        # bytes get written into an invisible, useless ADS. Confirmed
        # directly against a user's mod folder: PyNifly's own export log
        # showed "to file: ...\GSFungusTreeCluster01:39_LOD_0.nif" and
        # "completed SUCCESSFULLY", yet the file on disk was an empty,
        # extensionless "GSFungusTreeCluster01" -- the export silently
        # "succeeded" into a stream nothing can read.  Sanitize only the
        # final path component (never the drive letter's own colon, e.g.
        # "E:\...") by replacing every Windows-reserved character.
        import re as _re
        _dirname, _basename = os.path.split(filepath)
        _sanitized_basename = _re.sub(r'[<>:"/\\|?*]', '_', _basename)
        if _sanitized_basename != _basename:
            filepath = os.path.join(_dirname, _sanitized_basename)

        # PyNifly writes to exactly the path given, so a filename typed without
        # an extension (e.g. "test") produces an extensionless file that Windows
        # and NifSkope don't recognise as a NIF.  Force a .nif extension.
        _root, _ext = os.path.splitext(filepath)
        if _ext.lower() == ".fbx":
            pass  # explicit FBX request — leave as-is for the FBX fallback
        elif _ext.lower() != ".nif":
            filepath = filepath + ".nif" if not _ext else _root + ".nif"

        if obj.type != 'MESH':
            return False, "Object is not a mesh"
        _gd_err = _game_data_overwrite_error(filepath)
        if _gd_err:
            return False, _gd_err

        # A mesh imported from a multi-shape NIF shares its imported root with
        # the other shapes of that model. Exporting just the selected one
        # wrote a NIF with only that shape: a plant's original stock mesh
        # vanished from GSFungusStock02.nif when only the custom mesh next to
        # it was selected (2026-11-11). Export the whole model instead; hidden
        # pieces stay out (hiding one can be deliberate) and are named.
        _root = obj.parent
        if (_root is not None and _root.get("pynRoot")
                and not obj.get("fo4_lod_merged_tmp")):
            _sibs, _hidden = [], []
            for _c in _root.children:
                if (_c is obj or _c.type != 'MESH' or ExportHelpers._is_collision_mesh(_c)
                        or _c.get("fo4_reference") or _c.get("fo4_lod_merged_tmp")):
                    continue
                try:
                    _vis = not _c.hide_get() and not _c.hide_viewport
                except Exception:
                    _vis = not _c.hide_viewport
                (_sibs if _vis else _hidden).append(_c)
            if _sibs:
                _ok, _msg = ExportHelpers.export_scene_as_single_nif(
                    bpy.context.scene, filepath, objects=[obj] + _sibs)
                _note = (f"  [whole model exported: '{obj.name}' plus "
                         f"{', '.join(repr(s.name) for s in _sibs)} from the same NIF")
                if _hidden:
                    _note += (f"; hidden, left out: {', '.join(repr(s.name) for s in _hidden)}")
                return _ok, _msg + _note + "]"

        try:
            _diag_coll = ExportHelpers._find_collision_mesh(obj)
            print(f"[FO4Export][ScaleDiag] ENTRY obj={obj.name} obj.scale={tuple(obj.scale)} "
                  f"collision={_diag_coll.name if _diag_coll else None} "
                  f"collision.scale={tuple(_diag_coll.scale) if _diag_coll else None}")
        except Exception as _diag_exc:
            print(f"[FO4Export][ScaleDiag] ENTRY diag failed: {_diag_exc}")

        # Do not export collision meshes created by the addon
        if obj.get("fo4_collision") or obj.name.upper().endswith("_COLLISION") or obj.name.upper().startswith("UCX_"):
            return False, "Collision meshes are not intended for export; select the source mesh instead"
        # ...existing code...

        # Reject meshes with orphaned skin weights that would corrupt the export,
        # but allow FO4-native non-armature vertex groups:
        #   - Wind/WindWeight/WindStiff  — procedural vegetation wind (no armature needed)
        #   - LOD0/LOD1/LOD2/LOD3/LOD4  — renderer LOD face culling (no armature needed)
        #   - FO4 Seg NNN / SBP_NNN     — dismemberment partition groups (no armature needed)
        if obj.vertex_groups and not ExportHelpers._has_armature(obj):
            # A vertex group with literally zero weighted vertices is inert --
            # it has no effect on the exported mesh either way. Confirmed as a
            # real cause of this check blocking a perfectly good vegetation
            # export over a stray empty "Group" (Blender's own default name
            # for a vertex group created with nothing assigned to it -- an
            # accidental "+" click, a modifier's placeholder, or an import
            # leftover) that carried no actual weight data. Purge those
            # before judging, so only groups that would ACTUALLY corrupt the
            # export -- real skin weight data with nowhere to bind -- still
            # block it.
            _group_has_weight = {vg.index: False for vg in obj.vertex_groups}
            for _v in obj.data.vertices:
                for _ve in _v.groups:
                    if _ve.weight > 1e-6:
                        _group_has_weight[_ve.group] = True

            unknown = [
                vg.name for vg in obj.vertex_groups
                if vg.name not in ExportHelpers._ARMATURE_FREE_GROUP_NAMES
                and not ExportHelpers._is_partition_group(vg.name)
                and _group_has_weight.get(vg.index, False)
            ]
            if unknown:
                return False, (
                    f"Mesh has vertex group(s) {unknown[:3]} but no armature "
                    "– remove weights or parent to an armature before exporting"
                )

        exporter, nif_available, nif_message = ExportHelpers.get_nif_exporter_info()
        from . import mesh_helpers as _mh

        # Try native NIF export first when available
        if nif_available:
            added_mods = []
            _alias_restore = []
            _scale_session = None    # fo4_scale.GameUnitSession -- restored in finally
            wind_token = None        # author-only wind rig detached during export
            weapon_token = None      # author-only weapon animation rig detached during export

            try:
                # ── Strip author-only procedural-wind rig ──────────────────────
                # apply_wind_animation() parents vegetation to a preview-only
                # "Wind" armature.  Left attached, PyNifly skins the mesh to a
                # bogus bone and corrupts it.  Detach now, restore in finally.
                wind_token = ExportHelpers._detach_wind_authoring_rig(obj)

                # ── Strip author-only weapon animation rig ──────────────────────
                # build_weapon_rig() parents a weapon mesh to a preview-only
                # animation-authoring armature. Real weapons are never skinned
                # (has_skin_instance=0) -- detach now, restore in finally.
                weapon_token = ExportHelpers._detach_weapon_authoring_rig(obj)

                # ── FO4 unit scale round-trip ──────────────────────────────────
                # Grow the mesh, its collision, connect points, parents and
                # skinned armature to game units (×70) as ONE arrangement in
                # world space, then put the scene back exactly in finally. The
                # old per-object .scale + transform_apply version never scaled
                # positions (a parented collision hull ended up offset from its
                # mesh) and depended on processing order. See fo4_scale.
                from . import fo4_scale as _fs
                fo4_scale = _fs.export_factor(
                    [obj], infer=ExportHelpers._infer_fo4_scale_for_untagged)
                if fo4_scale:
                    _scale_session = _fs.GameUnitSession(
                        bpy.context,
                        [obj] + ExportHelpers._find_collision_meshes(obj)
                        + ExportHelpers._find_connect_points(obj),
                        fo4_scale)
                    _scale_session.apply()

                # Auto-prepare FIRST (applies transforms, creates UV map, triangulates).
                # Validation runs afterwards so it sees the corrected state and does not
                # block on issues that the prep step has already resolved.
                added_mods = ExportHelpers._prepare_mesh_for_nif(obj)

                # Validate after prep – only hard errors (poly limit, non-manifold,
                # missing materials) will stop the export at this point.
                success, issues = ExportHelpers.validate_before_export(obj)
                if not success:
                    return False, f"Validation failed: {', '.join(issues)}"

                # gather objects to export. Collision pieces are NOT handed to
                # PyNifly: its own attachment does not persist, and the pieces
                # are attached after export by patch_native_collision_multi.
                # Passing them in made hand-modelled UCX_ blocks (which lack
                # PyNifly's collision markers) export as visible shapes.
                selection = [obj]
                # include any weapon-mod/attachment connect points the user
                # has built under this object -- PyNifly only finds these by
                # scanning the export-time selection, so they'd be silently
                # dropped otherwise.
                selection.extend(ExportHelpers._find_connect_points(obj))

                bpy.ops.object.select_all(action='DESELECT')
                for o in selection:
                    o.select_set(True)
                bpy.context.view_layer.objects.active = obj

                # Dispatch to the appropriate exporter.
                import time as _time_mod
                _export_start = _time_mod.time()
                # PyNifly reads each shape's Emissive Color/Multiple straight from
                # whichever node feeds Material Output (usually the outer Principled
                # BSDF), not from the "Fallout 4 MTS" group's own inputs -- see
                # _snapshot_and_fix_emissive_for_export for the full explanation.
                _emissive_restore = (
                    ExportHelpers._snapshot_and_fix_emissive_for_export(selection)
                    if exporter == "pynifly" else [])
                _staged, _stage_notes = _stage_new_textures([obj], filepath, _alias_restore)
                for _sn in _stage_notes:
                    print(f"[FO4Export] new texture: {_sn}")
                _wind_mat_notes = ExportHelpers._prepare_wind_materials([obj], filepath)
                _hidden_coll = []
                _hidden_siblings = []
                _split_done = []
                try:
                    if exporter == "pynifly":
                        _hidden_coll = ExportHelpers._hide_collision_from_pynifly([obj])
                        _hidden_siblings = ExportHelpers._hide_siblings_from_pynifly(obj, selection)
                        _split_done = ExportHelpers._split_hard_edges_for_nif([obj])
                        kwargs = ExportHelpers._build_pynifly_export_kwargs(filepath)
                        result = ExportHelpers._call_nif_export(
                            bpy.ops.export_scene.pynifly, kwargs,
                            active_object=obj, selected_objects=selection,
                        )
                        exporter_label = "PyNifly"
                    else:
                        kwargs = ExportHelpers._build_nif_export_kwargs(filepath)
                        result = ExportHelpers._call_nif_export(
                            bpy.ops.export_scene.nif, kwargs,
                            active_object=obj, selected_objects=selection,
                        )
                        exporter_label = "Niftools v0.1.1"
                finally:
                    ExportHelpers._restore_split_meshes(_split_done)
                    ExportHelpers._restore_collision_for_pynifly(_hidden_coll)
                    ExportHelpers._unhide_objects(_hidden_siblings)
                    _unstage_new_textures(_staged)
                    ExportHelpers._restore_emissive_after_export(_emissive_restore)

                # PyNifly returns an empty set() on SUCCESS — it never adds
                # 'FINISHED' (see ExportNIF.execute:
                # `return res.intersection({'CANCELLED','FINISHED'})`, where res
                # only ever gains 'CANCELLED', on failure). But a non-CANCELLED
                # result is not proof the file was actually written — confirmed
                # directly on a real multi-piece armor rig, calling this in a
                # headless (-b) session via the active_object/selected_objects
                # context-override fallback (no real window/area available):
                # the operator returned a non-CANCELLED result and this code
                # reported success, yet no .nif ever appeared on disk. Always
                # verify the file actually landed rather than trusting a
                # merely-non-CANCELLED result. after_time=_export_start makes
                # this exact — otherwise a PREVIOUS piece's .nif written
                # moments earlier in the same output folder (e.g. exporting
                # a multi-piece armor set one after another) can be mistaken
                # for this call's own output purely for being "recent".
                _out_ok = ExportHelpers._export_output_written(filepath, after_time=_export_start)

                if _out_ok:
                    ctype = getattr(obj, 'fo4_collision_type', 'DEFAULT')
                    sound = obj.get("fo4_collision_sound")
                    weight = obj.get("fo4_collision_weight")
                    extras = []
                    if ctype:
                        extras.append(f"type={ctype}")
                    if sound:
                        extras.append(f"sound={sound}")
                    if weight:
                        extras.append(f"weight={weight}")
                    note = " (" + ", ".join(extras) + ")" if extras else ""
                    # Send event to desktop tutorial server
                    try:
                        from . import desktop_tutorial_client
                        event_data = {
                            'mesh_name': obj.name,
                            'filepath': filepath,
                            'extras': extras,
                            'exporter': exporter_label,
                        }
                        desktop_tutorial_client.DesktopTutorialClient.send_event('mesh_exported', event_data)
                    except Exception as e:
                        print(f"[DesktopTutorialClient] Failed to send mesh export event: {e}")

                    # ── Auto-export BGSM alongside the NIF ───────────────────
                    # The NIF references texture paths but FO4 also needs the
                    # .bgsm material file to correctly apply alpha, smoothness,
                    # and specular settings.  Derive the Materials folder from
                    # the NIF path: if the path contains a 'Meshes' segment
                    # replace it with 'Materials'; otherwise use a 'Materials'
                    # subfolder next to the NIF.
                    _bgsm_note = ""
                    try:
                        from . import bgsm_helpers as _bh_exp
                        if _bh_exp and obj.data.materials:
                            import pathlib as _pl
                            _nif_p = _pl.Path(filepath).resolve()
                            _parts = _nif_p.parts
                            _mesh_idx = next(
                                (i for i, p in enumerate(_parts)
                                 if p.lower() == 'meshes'),
                                None
                            )
                            # NOTE: LOD NIFs are exported by fo4_lod_generator.py
                            # to a literal ".../Meshes/LOD/<sub>/..." path (see
                            # its own comment on nif_path), so this plain
                            # Meshes->Materials mirror naturally carries that
                            # "LOD" segment through to
                            # ".../Materials/LOD/<sub>/..." with no special
                            # casing needed here -- mirroring the same
                            # Textures\LOD\... convention used for LOD
                            # textures (see _lod_texture_output_dir in
                            # fo4_lod_generator.py). Do NOT add an extra "LOD"
                            # segment here or LOD assets end up double-nested
                            # (Materials\LOD\LOD\...).
                            if _mesh_idx is not None:
                                # Mirror: Meshes\sub\path → Materials\sub\path
                                _mat_dir = _pl.Path(*_parts[:_mesh_idx]) / "Materials" / _pl.Path(*_parts[_mesh_idx + 1:-1])
                            else:
                                _mat_dir = _nif_p.parent / "Materials"
                            # fo4_lod_generator.py tags every LOD/billboard
                            # copy it creates with fo4_lod_level (LOD1/2/3 or
                            # BILLBOARD) -- reuse that same signal here so
                            # the exported BGSM gets the real LOD-specific
                            # overrides (see blender_mat_to_bgsm's is_lod
                            # docstring) instead of blindly carrying over
                            # the full-detail source material's fields.
                            _is_lod_export = bool(obj.get("fo4_lod_level"))
                            # Prefer the real materials\\...\\X.bgsm path baked
                            # into the NIF's own shader over guessing a name from
                            # the Blender material -- see bgsm_targets_from_
                            # exported_nif's docstring for why the guess can be
                            # wrong even when the folder mirroring is right.
                            _real_targets = _bh_exp.bgsm_targets_from_exported_nif(filepath, [obj])
                            if _real_targets:
                                _wm0, _bgsm_path0, _ = _real_targets[0]
                                if _bgsm_path0 is None:
                                    # Textures are embedded in the NIF's own
                                    # shader; there is no .bgsm to write.
                                    _bgsm_ok, _bgsm_fail = [], []
                                else:
                                    _ok0, _msg0 = _bh_exp.export_bgsm_to_path(
                                        _wm0, str(_bgsm_path0), is_lod=_is_lod_export)
                                    _bgsm_ok = [_msg0] if _ok0 else []
                                    _bgsm_fail = [] if _ok0 else [_msg0]
                                    if _bgsm_ok:
                                        _bgsm_note = f" + BGSM: {_msg0}"
                            else:
                                _bgsm_results = _bh_exp.export_bgsm_for_object(
                                    obj, str(_mat_dir), all_slots=False,
                                    is_lod=_is_lod_export,
                                )
                                _bgsm_ok = [m for ok, m in _bgsm_results if ok]
                                _bgsm_fail = [m for ok, m in _bgsm_results if not ok]
                                if _bgsm_ok:
                                    _bgsm_note = f" + BGSM → {_mat_dir.name}/"
                            if _bgsm_fail:
                                for _fm in _bgsm_fail:
                                    print(f"[FO4Export] BGSM warning: {_fm}")
                    except Exception as _be:
                        print(f"[FO4Export] BGSM auto-export skipped: {_be}")

                    # ── Auto-export textures alongside the NIF ───────────────
                    # A material can reference a texture that's still sitting
                    # wherever it was originally loaded from (a Downloads
                    # folder, source-art path, etc.) if it never went through
                    # install_texture's Data-folder copy. Ship the actual
                    # texture files with the export too, mirroring the same
                    # Meshes -> Textures folder convention already used for
                    # BGSM above, so exporting an asset produces everything
                    # FO4 needs in one step.
                    _tex_note = ""
                    try:
                        from . import bgsm_helpers as _bh_tex
                        if _bh_tex and obj.data.materials:
                            import pathlib as _pl
                            # Prefer the same NIF-derived target the BGSM
                            # block above just used, so textures always land
                            # next to the BGSM that references them instead
                            # of being computed independently from a
                            # possibly-intermediate `filepath` value (which
                            # can produce a doubled/incorrect subpath -- see
                            # bgsm_targets_from_exported_nif's docstring).
                            _real_targets_tex = _bh_tex.bgsm_targets_from_exported_nif(filepath, [obj])
                            if _real_targets_tex:
                                _tex_dir = _real_targets_tex[0][2]
                            else:
                                _nif_p2 = _pl.Path(filepath).resolve()
                                _parts2 = _nif_p2.parts
                                _mesh_idx2 = next(
                                    (i for i, p in enumerate(_parts2)
                                     if p.lower() == 'meshes'),
                                    None
                                )
                                if _mesh_idx2 is not None:
                                    _tex_dir = _pl.Path(*_parts2[:_mesh_idx2]) / "Textures" / _pl.Path(*_parts2[_mesh_idx2 + 1:-1])
                                else:
                                    _tex_dir = _nif_p2.parent / "Textures"
                            _tex_results = _bh_tex.export_textures_for_object(
                                obj, str(_tex_dir), all_slots=False
                            )
                            _tex_ok = [m for ok, m in _tex_results if ok and m.startswith(("Copied", "Converted"))]
                            _tex_kept = [m for ok, m in _tex_results if ok and not m.startswith(("Copied", "Converted"))]
                            _tex_fail = [m for ok, m in _tex_results if not ok]
                            if _tex_ok:
                                _tex_note = f" + {len(_tex_ok)} new texture(s) → {_tex_dir.name}/"
                            if _tex_kept:
                                _tex_note += f"; {len(_tex_kept)} texture(s) already existed or are game files, left untouched"
                            if _tex_fail:
                                for _tm in _tex_fail:
                                    print(f"[FO4Export] Texture warning: {_tm}")
                    except Exception as _te:
                        print(f"[FO4Export] Texture auto-export skipped: {_te}")

                    # ── Restore original-NIF fields the Blender scene has no
                    # representation for (name, alpha property, BSXFlags) ──
                    _roundtrip_note = ""
                    try:
                        _source_nif = obj.get("fo4_source_nif")
                        if _source_nif and os.path.isfile(_source_nif):
                            from . import nif_roundtrip as _nrt
                            _rt_report = _nrt.patch_exported_nif(filepath, _source_nif, obj)
                            _rt_summary = _nrt.summarize(_rt_report)
                            if _rt_summary:
                                _roundtrip_note = f"  [{_rt_summary}]"
                            # Wind-foliage root wrapper (BSLeafAnimNode) --
                            # PyNifly's export API can't create/relabel this
                            # block type itself (see nif_roundtrip.
                            # patch_wind_root_node's docstring), so restore
                            # it post-export when the original had one or
                            # the object went through the Wind pipeline.
                            _leaf_report = _nrt.patch_wind_root_node(
                                filepath, obj, _source_nif
                            )
                            _leaf_summary = _nrt.summarize(_leaf_report)
                            if _leaf_summary:
                                _roundtrip_note += f"  [{_leaf_summary}]"
                        else:
                            # No original NIF to round-trip from (a freshly
                            # authored asset, not a reimport) -- still write
                            # the correct BSXFlags for mesh types where we
                            # have a verified real value (e.g. Furniture).
                            from . import nif_roundtrip as _nrt
                            # fo4_mesh_type is a real RNA EnumProperty
                            # (bpy.types.Object.fo4_mesh_type = EnumProperty(...)),
                            # set via attribute assignment (obj.fo4_mesh_type = ...)
                            # everywhere it's actually used (Create Vegetation,
                            # generate_lod_chain, etc.) -- NOT a custom ID
                            # property, so obj.get(...) here always silently
                            # returned "" regardless of the real value. This
                            # meant patch_fresh_bsxflags never actually fired for
                            # any real object, only for test scripts that
                            # coincidentally set it as a raw custom property.
                            _fresh_report = _nrt.patch_fresh_bsxflags(
                                filepath, getattr(obj, "fo4_mesh_type", ""),
                                has_collision=bool(ExportHelpers._find_collision_meshes(obj)),
                            )
                            _fresh_summary = _nrt.summarize(_fresh_report)
                            if _fresh_summary:
                                _roundtrip_note = f"  [{_fresh_summary}]"
                            # Real weapon root-node naming (every vanilla
                            # weapon file uses the literal name "WEAPON",
                            # confirmed across 10mmPistol/CombatShotgun/
                            # GaussRifle/Cryolator/Flamer/AssaultRifleProto).
                            _root_report = _nrt.patch_root_name(
                                filepath, getattr(obj, "fo4_mesh_type", "")
                            )
                            _root_summary = _nrt.summarize(_root_report)
                            if _root_summary:
                                _roundtrip_note += f"  [{_root_summary}]"
                            # Wind-foliage root wrapper -- no source NIF here
                            # (fresh/no-reimport export), so this only fires
                            # off the object's own "Wind" vertex group.
                            _leaf_report = _nrt.patch_wind_root_node(filepath, obj, None)
                            _leaf_summary = _nrt.summarize(_leaf_report)
                            if _leaf_summary:
                                _roundtrip_note += f"  [{_leaf_summary}]"
                    except Exception as _rte:
                        print(f"[FO4Export] NIF round-trip patch skipped: {_rte}")

                    # ── Attach real Havok collision (PyNifly's own export-side
                    # attachment silently fails to persist when the target is
                    # a leaf mesh shape rather than a NiNode -- see
                    # nif_roundtrip.patch_native_collision for the full story)
                    try:
                        # Every collision piece, not just the first (multi-piece
                        # collision used to export one piece and drop the rest).
                        _colls_for_patch = ExportHelpers._find_collision_meshes(obj)
                        if _colls_for_patch:
                            from . import nif_roundtrip as _nrt
                            _coll_report = _nrt.patch_native_collision_multi(filepath, _colls_for_patch)
                            _coll_summary = _nrt.summarize(_coll_report)
                            if _coll_summary:
                                _roundtrip_note += f"  [{_coll_summary}]"
                    except Exception as _ce:
                        print(f"[FO4Export] Native collision patch skipped: {_ce}")

                    try:
                        from . import nif_roundtrip as _nrt
                        _em_summary = _nrt.summarize(_nrt.patch_bgsm_emissive_black(filepath))
                        if _em_summary:
                            _roundtrip_note += f"  [{_em_summary}]"
                        _tp_summary = _nrt.summarize(_nrt.patch_texture_set_paths(filepath))
                        if _tp_summary:
                            _roundtrip_note += f"  [{_tp_summary}]"
                        _tc_summary = _nrt.summarize(_nrt.patch_texture_path_capitals(filepath))   # 2026-12-24
                        if _tc_summary:
                            _roundtrip_note += f"  [{_tc_summary}]"
                        _sf_summary = _nrt.summarize(_nrt.patch_zero_shape_flags(filepath))
                        if _sf_summary:
                            _roundtrip_note += f"  [{_sf_summary}]"
                        _hp_summary = _nrt.summarize(_nrt.patch_convex_hull_planes(filepath))
                        if _hp_summary:
                            _roundtrip_note += f"  [{_hp_summary}]"
                        _sc_summary = _nrt.summarize(_nrt.patch_scaled_collision_nodes(filepath))
                        if _sc_summary:
                            _roundtrip_note += f"  [{_sc_summary}]"
                        _sw_summary = _nrt.summarize(_nrt.patch_empty_switch_nodes(filepath))   # 2026-12-11
                        if _sw_summary:
                            _roundtrip_note += f"  [{_sw_summary}]"
                        # shared collision of the original (a building's walls +
                        # NavCut bodies in one system) goes back exactly
                        _rs_src = obj.get("fo4_source_nif")
                        if _rs_src and os.path.isfile(str(_rs_src)):
                            _rs_summary = _nrt.summarize(_nrt.patch_restore_shared_collision(filepath, str(_rs_src)))
                            if _rs_summary:
                                _roundtrip_note += f"  [{_rs_summary}]"
                    except Exception as _eme:
                        print(f"[FO4Export] Emissive colour / texture path patch skipped: {_eme}")

                    # 2026-11-23 (Billy's muck pools): runs LAST, after the round-trip restore that kept an
                    # old BSXFlags 0. Collision without the Havok bit -> 130; BSXFlags / wind nodes left on
                    # inner nodes by merging -> moved to the root. No-op for every other file.
                    try:
                        from .merged_structure_fix import fix_merged_structure as _fms
                        _ms_report = _fms(filepath)
                        if _ms_report["changed"]:
                            _roundtrip_note += "  [structure: " + "; ".join(_ms_report["changed"][:3]) + \
                                ("; ..." if len(_ms_report["changed"]) > 3 else "") + "]"
                        for _msw in _ms_report["warnings"]:
                            _roundtrip_note += f"  [{_msw}]"
                    except Exception as _mse:
                        print(f"[FO4Export] Merged-structure fix skipped: {_mse}")

                    # 2026-11-23: shader animations of the source NIF back on (see the combined export).
                    try:
                        from .shader_controller_restore import restore_shader_controllers as _rsc
                        _sc_src = obj.get("fo4_source_nif")
                        if _sc_src and os.path.isfile(str(_sc_src)) and \
                                os.path.normcase(os.path.abspath(str(_sc_src))) != \
                                os.path.normcase(os.path.abspath(filepath)):
                            _sc_rep = _rsc(filepath, str(_sc_src))
                            if _sc_rep["changed"]:
                                _roundtrip_note += "  [shader animation: " + "; ".join(_sc_rep["changed"][:3]) + "]"
                    except Exception as _sce:
                        print(f"[FO4Export] Shader animation restore skipped: {_sce}")

                    # 2026-12-01 (Billy, GSFungus06): BSXFlags get every bit the file's own contents call for
                    # (collision -> Havok, EditorMarker node -> 32, NiControllerManager -> Animated). Only adds bits;
                    # a file that needs nothing is not rewritten (bsx_from_contents).
                    try:
                        from .bsx_from_contents import fix_bsx_from_contents as _fbx
                        _bx_rep = _fbx(filepath)
                        if _bx_rep["changed"]:
                            _roundtrip_note += "  [" + "; ".join(_bx_rep["changed"]) + "]"
                    except Exception as _bxe2:
                        print(f"[FO4Export] BSX contents check skipped: {_bxe2}")

                    try:
                        ExportHelpers._write_kit_credits(obj, filepath)
                    except Exception as _cre:
                        print(f"[FO4Export] Kit-credit write skipped: {_cre}")

                    if _stage_notes:
                        _tex_note += "  [new textures: " + "; ".join(_stage_notes) + "]"
                    if _wind_mat_notes:
                        _bgsm_note += " | Wind: " + "; ".join(_wind_mat_notes)

                    # A full drive leaves a 0-byte NIF while the exporter still
                    # reports success (GS_BushM01, 2026-11-10: E: had 0 bytes
                    # free). Never call that a successful export.
                    try:
                        if os.path.isfile(filepath) and os.path.getsize(filepath) == 0:
                            import shutil as _sh
                            _free = _sh.disk_usage(os.path.dirname(os.path.abspath(filepath))).free
                            return False, (f"The exported NIF is EMPTY (0 bytes): {filepath}. Nothing was "
                                           f"written; the drive has {_free / 1024**3:.2f} GB free. Free up space "
                                           "(or close programs that have the file open) and export again.")
                    except Exception:
                        pass

                    try:
                        obj["fo4_last_export_nif"] = str(filepath)
                    except Exception:
                        pass

                    # Compare the result with how the real game does it
                    # (fo4_game_rules: vanilla shader catalog).
                    _game_note = ""
                    try:
                        from . import fo4_game_rules as _gr
                        from . import bgsm_helpers as _bh_gr
                        _findings = _gr.check_nif(filepath, read_bgsm=_bh_gr.read_bgsm)
                        for _gs_sev, _gs_msg in _findings:
                            print(f"[FO4 Game Check] {_gs_sev}: {_gs_msg}")
                        _gsum = _gr.summarize(_findings)
                        if _gsum:
                            _game_note = "  [" + _gsum + "]"
                    except Exception as _ge:
                        print(f"[FO4Export] game check skipped: {_ge}")

                    return True, (f"Exported NIF via {exporter_label}: {filepath}{note}{_bgsm_note}{_tex_note}{_roundtrip_note}{_game_note}"
                                  f"{ExportHelpers._take_uv_notes()}"
                                  f"{ExportHelpers._ck_crash_texture_note([obj])}"
                                  f"{ExportHelpers._absolute_segment_file_note(filepath)}")

                # Operator returned without FINISHED — treat as failure
                return False, f"NIF export did not complete (result={result}). Check the Blender console for details."
            except Exception as e:
                print(f"[FO4 Add-on] NIF export error for '{obj.name}':", file=sys.stderr)
                traceback.print_exc(file=sys.stderr)
                return False, f"NIF export failed: {e}"
            finally:
                _restore_bgsm_aliases(_alias_restore)
                for mod_name in added_mods:
                    mod = obj.modifiers.get(mod_name)
                    if mod:
                        obj.modifiers.remove(mod)
                # Put the scene back exactly as it was before the ×70.
                if _scale_session is not None:
                    try:
                        _scale_session.restore()
                    except Exception as _rs_exc:
                        print(f"[FO4Export] scale restore failed: {_rs_exc}")
                # Restore the author-only wind rig removed before export.
                ExportHelpers._reattach_wind_authoring_rig(obj, wind_token)
                # Restore the author-only weapon animation rig removed before export.
                ExportHelpers._reattach_weapon_authoring_rig(obj, weapon_token)
        else:
            return False, f"PyNifly not found. {nif_message} — install PyNifly to export NIF files."
    
    @staticmethod
    def _has_armature(obj):
        """Return True if *obj* is skinned to an armature (parent or modifier).
        """
        if obj.parent and obj.parent.type == 'ARMATURE':
            return True
        for mod in getattr(obj, 'modifiers', []):
            if mod.type == 'ARMATURE':
                return True
        return False

    @staticmethod
    def _is_wind_authoring_armature(arm_obj):
        """Return True when *arm_obj* is the author-only procedural-wind rig
        created by ``AnimationHelpers.apply_wind_animation`` (a single "Wind"
        bone), NOT a real FO4 skeleton.

        FO4 vegetation wind is procedural in-engine and driven by the mesh's
        "Wind" vertex group — the rig exists only for in-Blender preview.  If it
        is left attached at export, PyNifly skins the mesh to the bogus "Wind"
        bone, which corrupts the geometry (edges-only on re-import, magenta /
        missing texture in-game).  A genuine skeleton has many bones and must
        never be treated this way.
        """
        if not arm_obj or getattr(arm_obj, 'type', None) != 'ARMATURE':
            return False
        try:
            bone_names = {b.name for b in arm_obj.data.bones}
        except Exception:
            return False
        if 'Wind' not in bone_names:
            return False
        # Authoring rig = just the Wind bone (optionally a root).  Real FO4
        # skeletons have dozens of bones; never strip those.
        return len(bone_names) <= 2

    @staticmethod
    def _is_weapon_authoring_armature(arm_obj):
        """Return True when *arm_obj* is the author-only animation rig built
        by ``fo4_weapon_animation.build_weapon_rig`` for previewing/authoring
        fire/reload/melee poses in Blender before conversion to HKX, NOT a
        real skeleton.

        Real FO4 weapons are never skinned (``has_skin_instance=0`` on every
        shape, verified against real 10mmPistol.nif/CombatShotgun.nif) --
        moving parts are separate rigid nodes animated by their own keyframed
        transforms, not vertex weights. If this rig is left attached at NIF
        export, PyNifly would skin the mesh to it, producing an
        incorrectly-skinned weapon NIF that doesn't match how FO4 actually
        loads weapons.
        """
        if not arm_obj or getattr(arm_obj, 'type', None) != 'ARMATURE':
            return False
        return bool(arm_obj.get("fo4_weapon_type"))

    @staticmethod
    def _detach_weapon_authoring_rig(obj):
        """Temporarily remove the author-only weapon animation rig (modifier
        and/or parent) so the mesh exports as the rigid, unskinned geometry
        real weapon NIFs actually use.

        Returns a restore token for :func:`_reattach_weapon_authoring_rig`,
        or ``None`` when nothing was detached.
        """
        token = {'mods': [], 'parent': None, 'matrix': None}
        detached = False

        for mod in list(getattr(obj, 'modifiers', [])):
            if mod.type == 'ARMATURE' and ExportHelpers._is_weapon_authoring_armature(
                    getattr(mod, 'object', None)):
                token['mods'].append({
                    'name': mod.name,
                    'object': mod.object,
                    'use_vertex_groups': getattr(mod, 'use_vertex_groups', True),
                    'use_bone_envelopes': getattr(mod, 'use_bone_envelopes', False),
                })
                try:
                    obj.modifiers.remove(mod)
                    detached = True
                except Exception:
                    pass

        if obj.parent and ExportHelpers._is_weapon_authoring_armature(obj.parent):
            token['parent'] = obj.parent
            try:
                token['matrix'] = obj.matrix_world.copy()
                obj.parent = None
                obj.matrix_world = token['matrix']
                detached = True
            except Exception:
                token['parent'] = None

        return token if detached else None

    @staticmethod
    def _reattach_weapon_authoring_rig(obj, token):
        """Restore the author-only weapon rig removed by
        :func:`_detach_weapon_authoring_rig` so the user's scene is unchanged
        after export.
        """
        if not token:
            return
        parent = token.get('parent')
        if parent is not None:
            try:
                obj.parent = parent
                if token.get('matrix') is not None:
                    obj.matrix_world = token['matrix']
            except Exception:
                pass
        for info in token.get('mods', []):
            try:
                if info['name'] in obj.modifiers:
                    continue
                m = obj.modifiers.new(name=info['name'], type='ARMATURE')
                m.object = info['object']
                m.use_vertex_groups = info.get('use_vertex_groups', True)
                m.use_bone_envelopes = info.get('use_bone_envelopes', False)
            except Exception:
                pass

    @staticmethod
    def _detach_wind_authoring_rig(obj):
        """Temporarily remove the author-only wind armature (modifier and/or
        parent) so the mesh exports as a static vegetation mesh carrying only
        its Wind vertex group.

        Returns a restore token for :func:`_reattach_wind_authoring_rig`, or
        ``None`` when nothing was detached.
        """
        token = {'mods': [], 'parent': None, 'matrix': None}
        detached = False

        # 1. Remove ARMATURE modifiers that point at an authoring wind rig.
        for mod in list(getattr(obj, 'modifiers', [])):
            if mod.type == 'ARMATURE' and ExportHelpers._is_wind_authoring_armature(
                    getattr(mod, 'object', None)):
                token['mods'].append({
                    'name': mod.name,
                    'object': mod.object,
                    'use_vertex_groups': getattr(mod, 'use_vertex_groups', True),
                    'use_bone_envelopes': getattr(mod, 'use_bone_envelopes', False),
                })
                try:
                    obj.modifiers.remove(mod)
                    detached = True
                except Exception:
                    pass

        # 2. Clear an authoring-wind parent, preserving world transform.
        if obj.parent and ExportHelpers._is_wind_authoring_armature(obj.parent):
            token['parent'] = obj.parent
            try:
                token['matrix'] = obj.matrix_world.copy()
                obj.parent = None
                obj.matrix_world = token['matrix']
                detached = True
            except Exception:
                token['parent'] = None

        return token if detached else None

    @staticmethod
    def _reattach_wind_authoring_rig(obj, token):
        """Restore the author-only wind armature removed by
        :func:`_detach_wind_authoring_rig` so the user's scene is unchanged
        after export.
        """
        if not token:
            return
        parent = token.get('parent')
        if parent is not None:
            try:
                obj.parent = parent
                if token.get('matrix') is not None:
                    obj.matrix_world = token['matrix']
            except Exception:
                pass
        for info in token.get('mods', []):
            try:
                if info['name'] in obj.modifiers:
                    continue
                m = obj.modifiers.new(name=info['name'], type='ARMATURE')
                m.object = info['object']
                m.use_vertex_groups = info.get('use_vertex_groups', True)
                m.use_bone_envelopes = info.get('use_bone_envelopes', False)
            except Exception:
                pass

    @staticmethod
    def safe_export_filename(name: str) -> str:
        """Sanitize an object name for use as a filesystem filename.

        PyNifly's own shape-naming convention embeds a literal colon (e.g.
        "BaseMaleBody_Fitted:0", "Body:0") -- a real, common case on
        ordinary vanilla FO4 NIFs, not an edge case. On NTFS a colon in a
        path is the Alternate Data Stream separator, so an unsanitized
        f"{name}.nif" silently writes into a hidden ADS on a 0-byte visible
        file instead of a real, discoverable .nif. Confirmed directly on a
        real export: PyNifly reported "successfully exported" and the
        calling code reported "Exported N meshes" while every affected
        file was an empty 0-byte placeholder with the real NIF data hidden
        in an invisible alternate stream -- a fabricated-success shape
        indistinguishable from success unless someone checks with
        Get-Item -Stream. Replaces every character illegal in a Windows
        filename with '_'.
        """
        illegal = '<>:"/\\|?*'
        cleaned = "".join('_' if c in illegal else c for c in name).strip()
        return cleaned or "unnamed"

    @staticmethod
    def _export_output_written(filepath, since_seconds: float = 300.0, after_time: float = None,
                               retry_window: float = 2.0, retry_interval: float = 0.2):
        """Return True when a NIF that looks like this export was written to disk
        within *since_seconds* (or, if *after_time* is given, strictly after
        that timestamp — see below).

        PyNifly V27 frequently prints "Export successful" yet returns an empty
        ``set()`` from ``bpy.ops`` instead of ``{'FINISHED'}`` — so the operator
        return code cannot be trusted.  The file on disk is the real arbiter.

        Checks (path/extension tolerant):
          1. the exact filepath and the filepath with a ``.nif`` extension,
          2. any ``*.nif`` in the target directory sharing the filepath's stem,
          3. as a last resort, the most-recently modified ``*.nif`` in that
             directory.

        *after_time* should be a timestamp captured immediately before the
        export operator was invoked (e.g. ``time.time()``). Without it, check
        3 only requires a file to be "fresh" relative to *since_seconds*
        (a fixed 300 s window) — confirmed directly to false-positive when
        exporting several pieces to the same output folder in a short span
        (e.g. an armor set with multiple pieces): the second piece's failed
        export was reported as successful purely because the FIRST piece's
        .nif, written moments earlier, was still within that window and
        happened to be the most recently modified .nif in the directory.
        Passing *after_time* makes check 3 exact — a file from an earlier,
        unrelated export call can never be mistaken for this one's output,
        regardless of how "fresh" it superficially looks.

        *retry_window*/*retry_interval*: on a real multi-piece scene export
        (e.g. an architecture asset with a NiSwitchNode LOD hierarchy),
        PyNifly's actual disk write can land a beat after the ``bpy.ops``
        call returns -- confirmed directly: an identical export re-run
        immediately afterward succeeded on the first try, meaning the
        original attempt's file genuinely wasn't on disk yet at check time,
        not that the export itself had failed. A same-process retry loop
        would have caught it. Without this, that timing gap silently
        degrades a real NIF export into an FBX fallback. Polls up to
        *retry_window* seconds (default 2s) before giving up -- negligible
        cost on the common instant-success path (returns on the first
        check), bounded cost on a genuine failure.
        """
        import time as _t

        def _check_once(floor_time) -> bool:
            def _fresh(p):
                try:
                    return os.path.exists(p) and os.path.getmtime(p) > floor_time
                except Exception:
                    return False

            base, ext = os.path.splitext(filepath)
            candidates = [filepath]
            if ext.lower() != ".nif":
                candidates.append(filepath + ".nif")
                candidates.append(base + ".nif")
            for c in candidates:
                if _fresh(c):
                    return True

            try:
                target_dir = os.path.dirname(filepath) or "."
                stem = os.path.splitext(os.path.basename(filepath))[0].lower()
                newest = None
                for name in os.listdir(target_dir):
                    if not name.lower().endswith(".nif"):
                        continue
                    full = os.path.join(target_dir, name)
                    if not _fresh(full):
                        continue
                    if os.path.splitext(name)[0].lower() == stem:
                        return True
                    try:
                        mt = os.path.getmtime(full)
                    except Exception:
                        continue
                    if newest is None or mt > newest[1]:
                        newest = (full, mt)
                if newest is not None:
                    return True
            except Exception:
                pass
            return False

        now = _t.time()
        floor_time = after_time if after_time is not None else (now - since_seconds)

        deadline = now + max(retry_window, 0.0)
        while True:
            if _check_once(floor_time):
                return True
            if _t.time() >= deadline:
                return False
            _t.sleep(retry_interval)

    @staticmethod
    def _leave_edit_modes():
        """Put every object back in Object Mode (2026-12-27, GSBldgShellBrick03: the export stopped with
        "Must be in Object Mode to export"). Exporting from Edit Mode, or a first PyNifly attempt that stopped
        halfway, left a mesh in Edit Mode and every later attempt was refused. Does nothing when all objects are
        in Object Mode already."""
        vl = bpy.context.view_layer
        # the list can hold an empty entry while objects are being replaced (LOD building): skip it
        stuck = [o for o in vl.objects if o is not None and o.mode != 'OBJECT']
        if not stuck:
            return []
        prev = vl.objects.active
        for o in stuck:
            if o.mode == 'OBJECT':      # left together with an earlier one
                continue
            try:
                vl.objects.active = o
                bpy.ops.object.mode_set(mode='OBJECT')
            except Exception as e:
                print(f"[FO4Export] could not leave {o.mode} on '{o.name}': {e}")
        try:
            vl.objects.active = prev
        except Exception:
            pass
        return [o.name for o in stuck]

    @staticmethod
    def _local_view_left_out(objs):
        """Names of *objs* the open Local View does not show. PyNifly exports only what can be selected in the 3D
        view, so these would be missing from the NIF while the message counted them (2026-12-27)."""
        try:
            for w in bpy.context.window_manager.windows:
                for a in w.screen.areas:
                    if a.type == 'VIEW_3D':     # the same first viewport _call_nif_export uses
                        sp = a.spaces.active
                        if not sp.local_view:
                            return []
                        return [o.name for o in objs if not o.local_view_get(sp)]
        except Exception as e:
            print(f"[FO4Export] Local View check skipped: {e}")
        return []

    @staticmethod
    def _parents_first():
        """PyNifly writes the empty holder nodes (NiNode/NiSwitchNode empties) in random order and gives a node
        whose parent is not written yet no parent at all. After joining meshes many such holders are left behind;
        some orders then crash its library ("access violation" in addBlock), others put nodes in the wrong place
        (GSBldgShellBrick03, 2026-12-27). While the add-on exports, a holder's parent is written before it.
        Returns a function that takes the change out again."""
        import sys as _s
        cls = next((getattr(m, 'NifExporter') for n, m in list(_s.modules.items())
                    if m is not None and n.endswith('io_scene_nifly.nif.export_nif') and hasattr(m, 'NifExporter')), None)
        if cls is None or not hasattr(cls, 'export_node'):
            return lambda: None
        real = cls.export_node

        def export_node(self, obj, parent=None):
            up = obj.parent
            if (parent is None and up is not None and 'pynRoot' not in up
                    and up in getattr(self, 'grouping_nodes', ())):
                parent = self.objs_written.find_blend(up)
                if not parent:
                    grand = self.objs_written.find_blend(up.parent) if up.parent else None
                    parent = self.export_node(up, grand)
            return real(self, obj, parent)

        cls.export_node = export_node

        def undo():
            cls.export_node = real
        return undo

    @staticmethod
    def _call_nif_export(op_callable, kwargs, active_object=None, selected_objects=None):
        """:meth:`_call_nif_export_once` with PyNifly's holder nodes written parents first."""
        undo = ExportHelpers._parents_first()
        try:
            return ExportHelpers._call_nif_export_once(op_callable, kwargs, active_object, selected_objects)
        finally:
            undo()

    @staticmethod
    def _call_nif_export_once(op_callable, kwargs, active_object=None, selected_objects=None):
        """Invoke a NIF export operator (``bpy.ops.export_scene.pynifly`` /
        ``.nif``) in a context equivalent to a normal ``File > Export``.

        Our export operators use ``fileselect_add()``, so their ``execute()``
        runs inside a FILE_BROWSER modal context.  Calling PyNifly from there
        makes PyNifly's own ``execute()`` reference an incompatible context
        (``space_data`` / ``area``), which raises *inside* the operator —
        Blender swallows the exception, prints the traceback to the system
        console, and ``bpy.ops`` returns an empty ``set()`` with no file
        written.  That is the "Export successful … result=set()" symptom.

        Overriding to the main window's 3D viewport reproduces the working
        manual-export context.  When no viewport is available at all (e.g. a
        headless ``-b`` session, which never has any window/screen/area),
        falls back to overriding just ``active_object``/``selected_objects``
        instead of a completely bare call — confirmed directly that a bare
        call can fail with "Operator ... .poll() failed, context is
        incorrect" in that scenario even though the object/selection state
        set up by the caller is otherwise entirely correct.
        """
        win = area = region = None
        try:
            for w in bpy.context.window_manager.windows:
                scr = getattr(w, 'screen', None)
                if not scr:
                    continue
                for a in scr.areas:
                    if a.type == 'VIEW_3D':
                        win, area = w, a
                        region = next((r for r in a.regions if r.type == 'WINDOW'), None)
                        break
                if area:
                    break
        except Exception:
            pass

        if win and area:
            try:
                with bpy.context.temp_override(window=win, area=area, region=region):
                    return op_callable(**kwargs)
            except Exception:
                # temp_override unsupported (very old Blender) or rejected —
                # fall through to a direct call so export is still attempted.
                traceback.print_exc(file=sys.stderr)   # the first error is the real one; it used to be lost
                ExportHelpers._leave_edit_modes()

        if active_object is not None:
            try:
                override = {"active_object": active_object}
                if selected_objects is not None:
                    override["selected_objects"] = override["selected_editable_objects"] = selected_objects
                with bpy.context.temp_override(**override):
                    return op_callable(**kwargs)
            except Exception:
                traceback.print_exc(file=sys.stderr)
                ExportHelpers._leave_edit_modes()
        return op_callable(**kwargs)

    @staticmethod
    def export_mesh_with_collision(obj, filepath, simplify_ratio: float = 0.25):
        """Helper to generate a collision mesh and then export the pair to NIF.

        This mirrors the behaviour of the ``fo4.export_mesh_with_collision`` operator
        by creating a new collision mesh (or replacing an existing one) then calling
        :func:`export_mesh_to_nif` on the original object.

        Parameters
        ----------
        obj : bpy.types.Object
            Source mesh object
        filepath : str
            Destination NIF file path
        simplify_ratio : float, optional
            Simplification ratio for the collision mesh, by default 0.25
        """
        from . import mesh_helpers

        # ensure source object is ok
        if obj.type != 'MESH':
            return False, "Object is not a mesh"

        # generate or update collision mesh
        collision = mesh_helpers.MeshHelpers.add_collision_mesh(obj, simplify_ratio=simplify_ratio)
        if not collision:
            return False, "Failed to create collision mesh"

        # now export both
        return ExportHelpers.export_mesh_to_nif(obj, filepath)

    @staticmethod
    def export_scene_as_single_nif(scene, filepath, objects=None):
        """Export scene meshes and their collision meshes as one NIF file.

        This implements the intended workflow: import a NIF, add collision to the
        meshes that need it, then export them back out as a single NIF that is
        ready to go straight into the game.

        Each mesh object (that is not itself a collision proxy) is included
        in the export.  For each mesh, any associated collision mesh (identified by
        the UCX_ prefix, the fo4_collision flag on a parented child, or the
        legacy _COLLISION suffix) is also selected so that it travels along in the
        same NIF node hierarchy.

        Exporter priority: PyNifly > Niftools v0.1.1 > FBX fallback.

        Parameters
        ----------
        scene : bpy.types.Scene
            The Blender scene to export.
        filepath : str
            Destination ``.nif`` file path (or ``.fbx`` for the FBX fallback).
        objects : list[bpy.types.Object] or None
            If given, combine exactly these objects (plus each one's own
            collision mesh) instead of every mesh in the scene. Pass the
            current selection so a user can pick a specific subset (e.g. the
            handful of shapes that originally came from one multi-shape NIF)
            without unrelated scene content — other LOD copies, unrelated
            props — getting pulled into the same file. Falls back to every
            mesh in the scene when None or empty, matching the prior
            behaviour.

        Returns
        -------
        tuple[bool, str]
            ``(True, message)`` on success, ``(False, error_message)`` on failure.
        """
        ExportHelpers._uv_notes.clear()
        ExportHelpers._scale_notes.clear()
        # Collect all exportable (non-collision) mesh objects, from the
        # explicit *objects* subset when given, else the whole scene.
        source_objs = objects if objects else scene.objects
        meshes = [
            obj for obj in source_objs
            if obj.type == 'MESH' and not ExportHelpers._is_collision_mesh(obj)
            and not obj.get("fo4_reference")
        ]
        # Added 2026-11-17 (GSFungusTree04: 2 collision bodies came back as 4, one of them altered). Collision
        # PyNifly imported from the NIF carries only PyNifly's own marker (pynRigidBody), so it fell through to
        # the visible meshes above: it was "prepared" like one (transforms, placeholder UVs, triangulation) and
        # each such object then looked for "its" collision -- with exactly two in a file, each found the other,
        # and both were attached again next to the copies PyNifly writes itself. They now stay selected and
        # scaled (PyNifly still writes them), but are not prepared and not attached a second time.
        native_coll = [obj for obj in meshes if obj.get("pynRigidBody") is not None]
        if native_coll:
            meshes = [obj for obj in meshes if obj not in native_coll]

        if not meshes:
            return False, "No exportable meshes found in the scene" if not objects else (
                "None of the selected objects are exportable meshes "
                "(collision proxies are excluded automatically — select their source mesh instead)"
            )

        multi_obj_note = ""
        _left_out = ExportHelpers._local_view_left_out(meshes)
        if _left_out:
            return False, ("Nothing was exported: the 3D view is in Local View and would leave out "
                           f"{len(_left_out)} of {len(meshes)} piece(s) ({', '.join(_left_out[:4])}"
                           f"{', ...' if len(_left_out) > 4 else ''}). Press numpad / to leave Local View, then export again.")
        ExportHelpers._leave_edit_modes()
        _hidden = [o.name for o in meshes if not o.visible_get()]
        if _hidden:
            multi_obj_note = (f"  [WARNING: {len(_hidden)} hidden piece(s) are NOT in the NIF: {', '.join(_hidden[:4])}"
                              f"{', ...' if len(_hidden) > 4 else ''}. Alt+H shows them]")

        # Force a .nif extension so a name typed without one (e.g. "test") does
        # not produce an extensionless file that isn't recognised as a NIF.
        if filepath and str(filepath).strip():
            filepath = str(filepath).strip()
            _root, _ext = os.path.splitext(filepath)
            if _ext.lower() not in (".nif", ".fbx"):
                filepath = filepath + ".nif" if not _ext else _root + ".nif"

        _gd_err = _game_data_overwrite_error(filepath)
        if _gd_err:
            return False, _gd_err

        exporter, nif_available, nif_message = ExportHelpers.get_nif_exporter_info()

        # Track temporary modifiers added during preparation so we can remove
        # them when we're done, regardless of whether export succeeds or fails.
        added_mods_per_obj = {}
        _alias_restore = []
        wind_tokens_per_obj = {}  # author-only wind rigs detached during export
        weapon_tokens_per_obj = {}  # author-only weapon animation rigs detached during export
        _scale_session = None    # fo4_scale.GameUnitSession -- restored in finally
        try:
            bpy.ops.object.select_all(action='DESELECT')

            # Detach author-only rigs first (they change parenting), then grow
            # every mesh + its collision/connect points + parents + skeleton to
            # game units as ONE arrangement in world space. The old version
            # scaled each mesh around its own origin and never scaled
            # positions, so the gaps between the pieces of a multi-mesh NIF
            # stayed in metres while the pieces themselves grew ×70.
            for obj in meshes:
                wt = ExportHelpers._detach_wind_authoring_rig(obj)
                if wt:
                    wind_tokens_per_obj[obj.name] = wt
                weap_t = ExportHelpers._detach_weapon_authoring_rig(obj)
                if weap_t:
                    weapon_tokens_per_obj[obj.name] = weap_t

            from . import fo4_scale as _fs
            fo4_scale = _fs.export_factor(
                meshes, infer=ExportHelpers._infer_fo4_scale_for_untagged)
            if fo4_scale:
                _scale_objs = list(meshes)
                for obj in meshes:
                    _scale_objs.extend(ExportHelpers._find_collision_meshes(obj))
                    _scale_objs.extend(ExportHelpers._find_connect_points(obj))
                _scale_objs.extend(c for c in native_coll if c not in _scale_objs)
                _scale_session = _fs.GameUnitSession(bpy.context, _scale_objs, fo4_scale)
                _scale_session.apply()

            for obj in meshes:
                # Prepare each mesh (apply transforms, UV, triangulate).
                added_mods = ExportHelpers._prepare_mesh_for_nif(obj)
                added_mods_per_obj[obj.name] = added_mods
                obj.select_set(True)

                # Collision meshes are NOT selected: they are attached after
                # export by patch_native_collision_multi (see
                # _hide_collision_from_pynifly), and a selected UCX_ that
                # PyNifly does not claim as collision exports as a visible shape.
                # Include any weapon-mod/attachment connect points built
                # under this object -- see _find_connect_points for why.
                for cp in ExportHelpers._find_connect_points(obj):
                    cp.select_set(True)

            # Final defensive re-selection: several per-object helpers called
            # above (fix_unweighted_vertices, transform_apply fallbacks, etc.)
            # call select_all(DESELECT) internally for their own isolation
            # needs.  Rather than audit every nested helper for selection side
            # effects, guarantee correctness here with one authoritative pass
            # right before the exporter reads bpy.context.selected_objects.
            bpy.ops.object.select_all(action='DESELECT')
            for obj in meshes:
                obj.select_set(True)
                for cp in ExportHelpers._find_connect_points(obj):
                    cp.select_set(True)
            for c in native_coll:          # PyNifly writes imported collision itself (see native_coll above)
                c.select_set(True)

            # Set the first mesh as the active object so the exporter has a
            # valid context even when no object was explicitly activated.
            bpy.context.view_layer.objects.active = meshes[0]

            _wind_mat_notes = ExportHelpers._prepare_wind_materials(meshes, filepath)
            if nif_available:
                # Dispatch to the appropriate exporter.
                if exporter == "pynifly":
                    kwargs = ExportHelpers._build_pynifly_export_kwargs(filepath)
                    exporter_label = "PyNifly"
                    call = bpy.ops.export_scene.pynifly
                else:
                    kwargs = ExportHelpers._build_nif_export_kwargs(filepath)
                    exporter_label = "Niftools v0.1.1"
                    call = bpy.ops.export_scene.nif
                # See _snapshot_and_fix_emissive_for_export: PyNifly reads
                # Emissive Color/Multiple from whichever node feeds Material
                # Output, not from the "Fallout 4 MTS" group's own inputs.
                _emissive_restore = (
                    ExportHelpers._snapshot_and_fix_emissive_for_export(meshes)
                    if exporter == "pynifly" else [])
                _staged, _stage_notes = _stage_new_textures(meshes, filepath, _alias_restore)
                for _sn in _stage_notes:
                    print(f"[FO4Export] new texture: {_sn}")
                try:
                    import time as _time_mod2
                    _export_start2 = _time_mod2.time()
                    _hidden_coll = (ExportHelpers._hide_collision_from_pynifly(meshes)
                                    if exporter == "pynifly" else [])
                    _split_done2 = (ExportHelpers._split_hard_edges_for_nif(meshes)
                                    if exporter == "pynifly" else [])
                    try:
                        result = ExportHelpers._call_nif_export(
                            call, kwargs,
                            active_object=meshes[0], selected_objects=list(bpy.context.selected_objects),
                        )
                    finally:
                        ExportHelpers._restore_split_meshes(_split_done2)
                        ExportHelpers._restore_collision_for_pynifly(_hidden_coll)
                    # PyNifly returns empty set() on success; only {'CANCELLED'}
                    # signals failure. But that's not proof the file was
                    # actually written (see export_mesh_to_nif's identical
                    # note) — always verify on disk rather than trusting a
                    # merely-non-CANCELLED result. after_time makes the check
                    # exact so an earlier export's .nif in the same folder
                    # can't be mistaken for this one's output.
                    _ok = ExportHelpers._export_output_written(filepath, after_time=_export_start2)
                    if _ok:
                        mesh_count = len(meshes) - len(_hidden)
                        _coll_note = ""
                        try:
                            # Attach real Havok collision the same way
                            # export_mesh_to_nif does (PyNifly's own
                            # export-side attachment doesn't persist when
                            # targeting a leaf shape -- see
                            # nif_roundtrip.patch_native_collision). Every
                            # collision piece of every combined mesh becomes
                            # one convex body (patch_native_collision_multi).
                            _colls = {
                                id(c): c for m in meshes
                                for c in ExportHelpers._find_collision_meshes(m)
                                if c not in native_coll   # already written by PyNifly (selected above)
                            }
                            if _colls:
                                from . import nif_roundtrip as _nrt
                                _coll_report = _nrt.patch_native_collision_multi(
                                    filepath, list(_colls.values()))
                                _coll_summary = _nrt.summarize(_coll_report)
                                if _coll_summary:
                                    _coll_note = f"  [{_coll_summary}]"
                        except Exception as _ce:
                            print(f"[FO4Export] Native collision patch skipped: {_ce}")
                        # BSXFlags, as the single-object export does: this path
                        # never wrote any, so a combined NIF with collision had
                        # none (vanilla statics with collision carry 130).
                        try:
                            from . import nif_roundtrip as _nrt
                            _types = [getattr(m, "fo4_mesh_type", "") or "" for m in meshes]
                            _main_type = max(set(_types), key=_types.count) if _types else ""
                            _bsx_summary = _nrt.summarize(
                                _nrt.patch_fresh_bsxflags(filepath, _main_type, has_collision=bool(_colls)))
                            if _bsx_summary:
                                _coll_note += f"  [{_bsx_summary}]"
                        except Exception as _bxe:
                            print(f"[FO4Export] BSXFlags patch skipped: {_bxe}")
                        # 2026-11-23: same last-step structure fix as the single-object export.
                        try:
                            from .merged_structure_fix import fix_merged_structure as _fms
                            _ms_report = _fms(filepath)
                            if _ms_report["changed"]:
                                _coll_note += "  [structure: " + "; ".join(_ms_report["changed"][:3]) + "]"
                        except Exception as _mse:
                            print(f"[FO4Export] Merged-structure fix skipped: {_mse}")
                        # 2026-11-23 (GSMuckPool_S01 lost its water animation): shader controllers of the
                        # imported NIF(s) go back onto the shapes of the same name (shader_controller_restore).
                        # Runs after BSXFlags so the Animated bit it sets stays. No-op without a source NIF
                        # or without shader animation in it.
                        try:
                            from .shader_controller_restore import restore_shader_controllers as _rsc
                            _srcs = []
                            for _m in meshes:
                                _sp = _m.get("fo4_source_nif")
                                if _sp and os.path.isfile(str(_sp)) and str(_sp) not in _srcs \
                                        and os.path.normcase(os.path.abspath(str(_sp))) != \
                                        os.path.normcase(os.path.abspath(filepath)):
                                    _srcs.append(str(_sp))
                            for _sp in _srcs:
                                _sc_rep = _rsc(filepath, _sp)
                                if _sc_rep["changed"]:
                                    _coll_note += "  [shader animation: " + "; ".join(_sc_rep["changed"][:3]) + "]"
                                for _scw in _sc_rep["warnings"][:3]:
                                    _coll_note += f"  [{_scw}]"
                        except Exception as _sce:
                            print(f"[FO4Export] Shader animation restore skipped: {_sce}")
                        # 2026-12-01: same last-step BSX contents check as the single-object export.
                        try:
                            from .bsx_from_contents import fix_bsx_from_contents as _fbx
                            _bx_rep = _fbx(filepath)
                            if _bx_rep["changed"]:
                                _coll_note += "  [" + "; ".join(_bx_rep["changed"]) + "]"
                        except Exception as _bxe2:
                            print(f"[FO4Export] BSX contents check skipped: {_bxe2}")
                        _bgsm_note = ""
                        try:
                            # export_scene_as_single_nif (this combine path) used to
                            # skip BGSM/texture export entirely -- only the single-
                            # object export path below (~line 1615) had it. Real-world
                            # symptom: every object routed through the recombine/batch
                            # path (i.e. everything fo4.batch_export touches) shipped
                            # with NO .bgsm file at all, so FO4/Creation Kit couldn't
                            # resolve the shape's material -- and CK doesn't just show
                            # a purple/missing-texture shape for that, it can flat-out
                            # crash (access violation) the moment you try to view the
                            # affected NIF. Mirror the same per-object BGSM + texture
                            # export used by the single-object path, once per mesh in
                            # this combined NIF.
                            from . import bgsm_helpers as _bh_exp2
                            import pathlib as _pl2
                            _nif_p3 = _pl2.Path(filepath).resolve()
                            _parts3 = _nif_p3.parts
                            _mesh_idx3 = next(
                                (i for i, p in enumerate(_parts3)
                                 if p.lower() == 'meshes'),
                                None
                            )
                            if _mesh_idx3 is not None:
                                _mat_dir3 = _pl2.Path(*_parts3[:_mesh_idx3]) / "Materials" / _pl2.Path(*_parts3[_mesh_idx3 + 1:-1])
                                _tex_dir3 = _pl2.Path(*_parts3[:_mesh_idx3]) / "Textures" / _pl2.Path(*_parts3[_mesh_idx3 + 1:-1])
                            else:
                                _mat_dir3 = _nif_p3.parent / "Materials"
                                _tex_dir3 = _nif_p3.parent / "Textures"
                            _bgsm_ok_any = False
                            _tex_ok_any = False
                            _new_files = 0     # materials/textures actually written
                            _kept_files = 0    # already there / game files, left alone
                            # Prefer the real materials\\...\\X.bgsm path(s)
                            # baked into the combined NIF's own shader
                            # properties -- see bgsm_targets_from_exported_nif's
                            # docstring: the old mat.name-based guess put files
                            # in the wrong folder AND under the wrong filename
                            # (e.g. "Flower01_0.Mat.bgsm" in a flat "Materials/"
                            # folder instead of "materials\\landscape\\plants\\
                            # flower01.bgsm", which is what the shader and CK
                            # actually look for).
                            _real_targets3 = _bh_exp2.bgsm_targets_from_exported_nif(filepath, meshes)
                            if _real_targets3:
                                for _wm2, _bgsm_path2, _tex_dir2 in _real_targets3:
                                    _is_lod_export2 = bool(_wm2.get("fo4_lod_level"))
                                    if _bgsm_path2 is not None:
                                        _ok2, _m2 = _bh_exp2.export_bgsm_to_path(
                                            _wm2, str(_bgsm_path2), is_lod=_is_lod_export2)
                                        print(f"[FO4Export] {_wm2.name}: BGSM {_m2}")
                                        if _ok2 and _m2.startswith("Exported"):
                                            _bgsm_ok_any = True
                                            _new_files += 1
                                        elif _ok2:
                                            _kept_files += 1
                                    # Every material slot of every mesh -- a mesh can
                                    # carry more than one material in a combined NIF.
                                    for _ok2b, _m2b in _bh_exp2.export_textures_for_object(
                                        _wm2, str(_tex_dir2), all_slots=True
                                    ):
                                        print(f"[FO4Export] {_wm2.name}: texture {_m2b}")
                                        if _ok2b and _m2b.startswith(("Copied", "Converted")):
                                            _tex_ok_any = True
                                            _new_files += 1
                                        elif _ok2b:
                                            _kept_files += 1
                            else:
                                for _wm2 in meshes:
                                    if not _wm2.data.materials:
                                        continue
                                    _is_lod_export2 = bool(_wm2.get("fo4_lod_level"))
                                    for _ok2, _m2 in _bh_exp2.export_bgsm_for_object(
                                        _wm2, str(_mat_dir3), all_slots=False,
                                        is_lod=_is_lod_export2,
                                    ):
                                        if _ok2:
                                            _bgsm_ok_any = True
                                        else:
                                            print(f"[FO4Export] BGSM warning: {_m2}")
                                    for _ok2, _m2 in _bh_exp2.export_textures_for_object(
                                        _wm2, str(_tex_dir3), all_slots=False
                                    ):
                                        if _ok2:
                                            _tex_ok_any = True
                                        else:
                                            print(f"[FO4Export] Texture warning: {_m2}")
                            if _new_files:
                                _bgsm_note += f" + {_new_files} new material/texture file(s)"
                            if _kept_files:
                                _bgsm_note += (f"; {_kept_files} material/texture file(s) already existed "
                                               "or are game files, left untouched")
                        except Exception as _be2:
                            print(f"[FO4Export] BGSM/texture auto-export skipped: {_be2}")
                        _leaf_note = ""
                        try:
                            from . import nif_roundtrip as _nrt
                            from .animation_helpers import AnimationHelpers as _AHw
                            # Tree_Anim only on the materials of the meshes that
                            # really have wind (a custom wind mesh next to the
                            # original game stock must not make the stock sway).
                            _wind_names = set()
                            for _wm in meshes:
                                try:
                                    if _AHw.wind_enabled(_wm):
                                        for _s in _wm.material_slots:
                                            if _s.material is not None and _s.material.get("BSLSP_Shader_Name"):
                                                _wind_names.add(str(_s.material["BSLSP_Shader_Name"]))
                                except Exception:
                                    pass
                            for _wm in meshes:
                                _wm_source = _wm.get("fo4_source_nif")
                                _leaf_report = _nrt.patch_wind_root_node(
                                    filepath, _wm,
                                    _wm_source if _wm_source and os.path.isfile(_wm_source) else None,
                                    wind_shader_names=_wind_names or None,
                                )
                                _leaf_summary = _nrt.summarize(_leaf_report)
                                if _leaf_summary:
                                    _leaf_note = f"  [{_leaf_summary}]"
                                    break  # root is patched once for the whole file
                        except Exception as _le:
                            print(f"[FO4Export] Wind root patch skipped: {_le}")
                        try:
                            from . import nif_roundtrip as _nrt
                            _em_summary = _nrt.summarize(_nrt.patch_bgsm_emissive_black(filepath))
                            if _em_summary:
                                _leaf_note += f"  [{_em_summary}]"
                            _tp_summary = _nrt.summarize(_nrt.patch_texture_set_paths(filepath))
                            if _tp_summary:
                                _leaf_note += f"  [{_tp_summary}]"
                            _tc_summary = _nrt.summarize(_nrt.patch_texture_path_capitals(filepath))   # 2026-12-24
                            if _tc_summary:
                                _leaf_note += f"  [{_tc_summary}]"
                            _sf_summary = _nrt.summarize(_nrt.patch_zero_shape_flags(filepath))
                            if _sf_summary:
                                _leaf_note += f"  [{_sf_summary}]"
                            _hp_summary = _nrt.summarize(_nrt.patch_convex_hull_planes(filepath))
                            if _hp_summary:
                                _leaf_note += f"  [{_hp_summary}]"
                            _sc_summary = _nrt.summarize(_nrt.patch_scaled_collision_nodes(filepath))
                            if _sc_summary:
                                _leaf_note += f"  [{_sc_summary}]"
                            _sw_summary = _nrt.summarize(_nrt.patch_empty_switch_nodes(filepath))   # 2026-12-11
                            if _sw_summary:
                                _leaf_note += f"  [{_sw_summary}]"
                            # shared collision of the original NIF(s) these objects came from
                            for _rs_src in sorted({str(o.get("fo4_source_nif")) for o in (objects or meshes)
                                                   if o.get("fo4_source_nif")}):
                                if os.path.isfile(_rs_src):
                                    _rs_summary = _nrt.summarize(_nrt.patch_restore_shared_collision(filepath, _rs_src))
                                    if _rs_summary:
                                        _leaf_note += f"  [{_rs_summary}]"
                        except Exception as _eme:
                            print(f"[FO4Export] Emissive colour / texture path patch skipped: {_eme}")
                        _staged_note =("  [new textures: " + "; ".join(_stage_notes) + "]") if _stage_notes else ""
                        if _wind_mat_notes:
                            _staged_note += "  [Wind: " + "; ".join(_wind_mat_notes) + "]"
                        return True, (f"Exported {mesh_count} mesh(es) as single NIF via "
                                      f"{exporter_label}: {filepath}{multi_obj_note}{_coll_note}{_leaf_note}{_bgsm_note}{_staged_note}"
                                      f"{ExportHelpers._take_uv_notes()}"
                                      f"{ExportHelpers._ck_crash_texture_note(meshes)}"
                                      f"{ExportHelpers._absolute_segment_file_note(filepath)}")
                    fallback_msg = f"NIF export did not finish ({result}); falling back to FBX."
                except Exception as e:
                    print(
                        f"[FO4 Add-on] Scene NIF export error: {e}",
                        file=sys.stderr,
                    )
                    traceback.print_exc(file=sys.stderr)
                    fallback_msg = f"NIF export failed ({e}); falling back to FBX."
                finally:
                    _unstage_new_textures(_staged)
                    ExportHelpers._restore_emissive_after_export(_emissive_restore)
            else:
                fallback_msg = f"{nif_message}; exporting FBX."

            _restore_bgsm_aliases(_alias_restore)
            _alias_restore.clear()
            # FBX fallback – keeps the UCX_ collision meshes in the selection so
            # they are embedded in the FBX and paired with visual meshes by the
            # NIF-conversion step.
            base_path = os.path.splitext(filepath)[0]
            fbx_path = base_path + ".fbx"
            # bpy.ops calls don't raise when an operator declines to run --
            # a failed poll(), no valid selection, bad filepath, etc. all
            # come back as {'CANCELLED'}, never an exception. This call's
            # return value used to be discarded entirely, so a declined FBX
            # export here (the *fallback* path, reached only after NIF
            # export already failed) still returned True with an "Exported
            # ... as FBX" message even though nothing was written -- the
            # same silent-success trap _call_nif_export() above was already
            # hardened against, just missed on this branch. Check it and
            # confirm the file actually landed on disk, same as the
            # documented PyNifly result-code caveat.
            fbx_result = bpy.ops.export_scene.fbx(
                filepath=fbx_path,
                use_selection=True,
                apply_scale_options='FBX_SCALE_ALL',
                mesh_smooth_type='FACE',
                use_mesh_modifiers=True,
            )
            fbx_result_set = set(fbx_result) if fbx_result else set()
            if 'CANCELLED' in fbx_result_set or not os.path.isfile(fbx_path):
                return False, (
                    f"{fallback_msg} FBX export also did not complete "
                    f"(result={fbx_result!r}); nothing was written to {fbx_path}."
                )
            mesh_count = len(meshes)
            return True, f"{fallback_msg} Exported {mesh_count} mesh(es) as FBX: {fbx_path}{multi_obj_note}"

        except Exception as e:
            return False, f"Scene export failed: {str(e)}"
        finally:
            _restore_bgsm_aliases(_alias_restore)
            # Always restore the mesh objects to their original state by removing
            # any temporary modifiers that were added during preparation.
            for obj_name, mods in added_mods_per_obj.items():
                obj = scene.objects.get(obj_name)
                if obj:
                    for mod_name in mods:
                        mod = obj.modifiers.get(mod_name)
                        if mod:
                            obj.modifiers.remove(mod)
            # Put the scene back exactly as it was before the ×70.
            if _scale_session is not None:
                try:
                    _scale_session.restore()
                except Exception as _rs_exc:
                    print(f"[FO4Export] scale restore failed: {_rs_exc}")
            # Restore any author-only wind rigs detached before export.
            for obj_name, wt in wind_tokens_per_obj.items():
                obj = scene.objects.get(obj_name)
                if obj:
                    ExportHelpers._reattach_wind_authoring_rig(obj, wt)
            # Restore any author-only weapon animation rigs detached before export.
            for obj_name, weap_t in weapon_tokens_per_obj.items():
                obj = scene.objects.get(obj_name)
                if obj:
                    ExportHelpers._reattach_weapon_authoring_rig(obj, weap_t)

    @staticmethod
    def export_complete_mod(scene, output_dir):
        """Export complete mod with all assets"""
        if not os.path.exists(output_dir):
            os.makedirs(output_dir)
        
        results = {
            'meshes': [],
            'textures': [],
            'animations': [],
            'errors': [],
            'skipped': []  # collision or otherwise excluded meshes
        }
        
        # Create directory structure
        mesh_dir = os.path.join(output_dir, "meshes")
        texture_dir = os.path.join(output_dir, "textures")
        
        os.makedirs(mesh_dir, exist_ok=True)
        os.makedirs(texture_dir, exist_ok=True)
        
        # Export all mesh objects
        for obj in scene.objects:
            if obj.type == 'MESH':
                # skip collision meshes generated by the add-on
                if obj.get("fo4_collision") or obj.name.upper().endswith("_COLLISION") or obj.name.upper().startswith("UCX_"):
                    results['skipped'].append(obj.name)
                    continue

                mesh_path = os.path.join(mesh_dir, f"{ExportHelpers.safe_export_filename(obj.name)}.nif")
                success, message = ExportHelpers.export_mesh_to_nif(obj, mesh_path)

                if success:
                    results['meshes'].append(obj.name)
                else:
                    results['errors'].append(f"{obj.name}: {message}")
            
            elif obj.type == 'ARMATURE':
                # Export armature animation
                if obj.animation_data and obj.animation_data.action:
                    anim_name = obj.animation_data.action.name
                    results['animations'].append(anim_name)
        
        # Create manifest file
        manifest_path = os.path.join(output_dir, "manifest.json")
        with open(manifest_path, 'w') as f:
            json.dump(results, f, indent=2)
        
        # Send event to desktop tutorial server after mod export
        try:
            from . import desktop_tutorial_client
            event_data = {
                'output_dir': output_dir,
                'results': results
            }
            desktop_tutorial_client.DesktopTutorialClient.send_event('mod_exported', event_data)
        except Exception as e:
            print(f"[DesktopTutorialClient] Failed to send mod export event: {e}")
        return True, results
    
    @staticmethod
    def create_mod_structure(mod_name, output_dir):
        """Create basic Fallout 4 mod directory structure"""
        if not mod_name:
            return False, "Mod name cannot be empty"
        
        mod_dir = os.path.join(output_dir, mod_name)
        
        # Create directory structure
        directories = [
            mod_dir,
            os.path.join(mod_dir, "meshes"),
            os.path.join(mod_dir, "textures"),
            os.path.join(mod_dir, "materials"),
            os.path.join(mod_dir, "animations"),
        ]
        
        for directory in directories:
            os.makedirs(directory, exist_ok=True)
        
        # Create README
        readme_path = os.path.join(mod_dir, "README.txt")
        with open(readme_path, 'w') as f:
            f.write(f"Fallout 4 Mod: {mod_name}\n")
            f.write("=" * 50 + "\n\n")
            f.write("Created with Blender Fallout 4 Tutorial Add-on\n\n")
            f.write("Directory Structure:\n")
            f.write("- meshes/: 3D mesh files (.nif)\n")
            f.write("- textures/: Texture files (.dds)\n")
            f.write("- materials/: Material files (.bgsm, .bgem)\n")
            f.write("- animations/: Animation files (.hkx)\n")
        
        return True, f"Mod structure created at: {mod_dir}"


# ---------------------------------------------------------------------------
# Mossy AI export delegation
# ---------------------------------------------------------------------------


def _mod_texture_dir(filepath):
    """<mod>\\Textures\\<same sub-folders as the NIF under Meshes\\>."""
    import pathlib as _pl
    nif_p = _pl.Path(filepath).resolve()
    parts = nif_p.parts
    mi = next((i for i, p in enumerate(parts) if p.lower() == 'meshes'), None)
    if mi is not None:
        return _pl.Path(*parts[:mi]) / "Textures" / _pl.Path(*parts[mi + 1:-1])
    return nif_p.parent / "Textures"


def _stage_new_textures(objects, filepath, alias_restore):
    """Put every NEW texture (one not already inside a Textures\\ folder, e.g.
    sitting in an art or Downloads folder) into the mod's own Textures folder
    BEFORE the NIF is written, and point the material at that copy for the
    export -- PyNifly writes a texture outside any Textures\\ folder into the
    NIF as a full path on this PC (verified: "c:\\users\\...\\x_d.dds"),
    which the game can never load.

    Only adds files: an existing file at the destination is reused, never
    replaced. Returns (restore list, notes); pass the list to
    _unstage_new_textures after the export so the Blender scene keeps
    pointing at the user's original files.
    """
    import shutil as _sh
    from .bgsm_helpers import bind_assigned_bgsm, stage_numbered_bgsm_aliases
    restore, notes = [], []
    checked = set()
    tex_dir = None
    seen = {}
    for o in objects:
        if getattr(o, 'type', None) != 'MESH':
            continue
        for slot in o.material_slots:
            mat = slot.material
            if mat is None or not mat.use_nodes or not mat.node_tree:
                continue
            bind_assigned_bgsm(mat)
            if mat not in checked:
                checked.add(mat)
                note = stage_numbered_bgsm_aliases(mat, filepath, alias_restore)
                if note:
                    notes.append(note)
            for n in mat.node_tree.nodes:
                img = getattr(n, 'image', None) if n.type == 'TEX_IMAGE' else None
                if img is None or img.packed_file is not None or not img.filepath:
                    continue
                src = bpy.path.abspath(img.filepath)
                if not os.path.isfile(src):
                    continue
                if 'textures' in [p.lower() for p in os.path.normpath(src).split(os.sep)[:-1]]:
                    continue   # already in a Textures\\ tree: the NIF gets a proper relative path
                if tex_dir is None:
                    tex_dir = _mod_texture_dir(filepath)
                    os.makedirs(tex_dir, exist_ok=True)
                key = os.path.normcase(src)
                if key not in seen:
                    base = os.path.splitext(os.path.basename(src))[0]
                    ext = os.path.splitext(src)[1].lower()
                    dest = os.path.join(str(tex_dir), base + '.dds')
                    if os.path.exists(dest):
                        notes.append(f"{os.path.basename(dest)} already in the mod (kept)")
                    elif ext == '.dds':
                        _sh.copy2(src, dest)
                        notes.append(f"added {os.path.basename(dest)}")
                    else:
                        try:
                            from . import nvtt_helpers as _nv
                            ok, msg = _nv.NVTTHelpers.convert_to_dds(src, dest, slot=n.name)
                        except Exception as exc:
                            ok, msg = False, str(exc)
                        if not ok:
                            notes.append(f"{os.path.basename(src)} could not be converted to DDS ({msg}); "
                                         "FO4 cannot load PNG/TGA -- convert it and export again")
                            seen[key] = None
                            continue
                        notes.append(f"added {os.path.basename(dest)} (converted from {ext})")
                    seen[key] = dest
                dest = seen.get(key)
                if dest:
                    restore.append((img, img.filepath))
                    img.filepath = dest
    return restore, notes


def _restore_bgsm_aliases(restore):
    for node, image in reversed(restore):
        node.image = image


def _unstage_new_textures(restore):
    for img, old in restore:
        try:
            img.filepath = old
        except Exception:
            pass


def _game_data_overwrite_error(filepath):
    """Message refusing to overwrite a file inside the extracted game Data
    folder, or '' when the target is fine.

    Re-export defaults to the folder the NIF was imported from, so exporting
    a tweaked vanilla asset would otherwise quietly replace the reference copy
    in the game Data folder. Exports only ever add files; write into a mod
    folder instead.
    """
    try:
        from . import bgsm_helpers as _bh
        gdata = _bh._game_data_root()
    except Exception:
        gdata = ""
    if not gdata or not filepath or not os.path.exists(filepath):
        return ""
    try:
        a = os.path.normcase(os.path.abspath(filepath))
        g = os.path.normcase(os.path.abspath(gdata))
    except Exception:
        return ""
    if a.startswith(g + os.sep):
        return (f"Not exported: {os.path.basename(filepath)} already exists in your game Data "
                f"folder ({gdata}) and exports never replace game files. Export into your "
                "mod's own Meshes folder instead.")
    return ""


def _delegate_to_mossy(operator_id: str, params: dict = None) -> tuple:
    """Delegate a heavy export operation to Mossy via the bridge operator call.

    Mossy can run ck-cmd, Havok tools, NVTT and other external processes
    without requiring them on the local PATH.  Returns (success, message).
    """
    try:
        from . import mossy_link
        ok, msg = mossy_link.check_bridge()
        if not ok:
            return False, f"Mossy bridge offline: {msg}"
        result = mossy_link.install_package_via_mossy(
            package=operator_id,
            github_url=None,
            timeout=120,
        )
        return result
    except Exception as exc:
        return False, f"Mossy delegation error: {exc}"


def register():
    pass


def unregister():
    pass


def _safe_subprocess(cmd: list, timeout: int = 120, cwd: str = None) -> tuple:
    """Run a subprocess with proper timeout and error handling.

    Returns (success, stdout+stderr combined, returncode).
    """
    import subprocess
    try:
        result = subprocess.run(
            cmd, capture_output=True, text=True,
            timeout=timeout, cwd=cwd,
        )
        output = (result.stdout or "") + (result.stderr or "")
        return result.returncode == 0, output, result.returncode
    except subprocess.TimeoutExpired:
        return False, f"Process timed out after {timeout}s", -1
    except FileNotFoundError:
        return False, f"Executable not found: {cmd[0]}", -1
    except Exception as exc:
        return False, str(exc), -1
