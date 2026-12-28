"""
Animation helper functions for Fallout 4 mod creation
"""

import bpy
from mathutils import Vector

from . import fo4_bone_names as _bn


def _fo4_bone(name):
    """Real FO4 bone name, in PyNifly's default Blender spelling ("Arm_Hand.L"),
    for a name written in the old Skyrim style. See fo4_bone_names.py."""
    return _bn.pynifly_name(name)

# preview handler stored at module scope
_wind_preview_handler = None

# On addon reload the previous module's handler closure may still be registered.
# Remove any stale handlers we tagged with _mossy_wind_preview before resetting.
try:
    _stale = [h for h in bpy.app.handlers.frame_change_post
              if getattr(h, '_mossy_wind_preview', False)]
    for _h in _stale:
        bpy.app.handlers.frame_change_post.remove(_h)
except Exception:
    pass


# ---------------------------------------------------------------------------
# Blender Action API compatibility shim
# ---------------------------------------------------------------------------
# Blender 4.4 replaced the flat ``action.fcurves`` collection with a layered
# Action system: ``action.layers[n].strips[n].fcurves``.  Blender 5.0 carries
# this further - ``action.fcurves`` no longer exists at all on newly-created
# actions.  The helper below returns the correct fcurves container regardless
# of Blender version and also assigns the action slot when required so the
# animation data resolves correctly in 4.4+.

def _assign_action_to_id(anim_data, action):
    """Assign *action* to *anim_data* and bind the correct slot (Blender ≥ 4.4).

    In Blender < 4.4 simply setting ``anim_data.action = action`` is sufficient.
    From Blender 4.4 onward each action has *slots* (formerly "bindings") that
    map it to a specific ID type.  Without a valid slot assignment the
    animation channels are invisible to the object even though the action is
    technically assigned.
    """
    anim_data.action = action

    # Slot / binding system – introduced in Blender 4.4.
    if not hasattr(anim_data, 'action_slot'):
        return  # Blender < 4.4: nothing more to do

    if not action.slots:
        # Create the first slot with a generic name; the engine will match it
        # to the owner ID automatically.
        try:
            slot = action.slots.new(id_type='OBJECT', name='Slot')
        except Exception:
            try:
                slot = action.slots.new()
            except Exception:
                return
    else:
        slot = action.slots[0]

    try:
        anim_data.action_slot = slot
    except Exception:
        pass


def _get_action_fcurves(action):
    """Return the fcurves container for *action*, creating layers/strips as needed.

    * Blender < 4.4 (legacy action): returns ``action.fcurves`` directly.
    * Blender 4.4–4.x (layered action): ``action.fcurves`` does not exist;
      returns ``strip.fcurves`` after ensuring the default layer/strip exist.
    * Blender 5.0+ (layered action v2): ``strip.fcurves`` was also removed;
      fcurves are now per-slot via ``strip.channels(slot.handle).fcurves``.
    """
    # Legacy path: action still exposes a flat fcurves collection.
    if hasattr(action, 'fcurves'):
        return action.fcurves

    # Layered path (Blender 4.4+ / 5.0).
    if not action.layers:
        layer = action.layers.new(name="Layer")
    else:
        layer = action.layers[0]

    if not layer.strips:
        # 'KEYFRAME' is the standard strip type for traditional keyframe data.
        strip = layer.strips.new(type='KEYFRAME')
    else:
        strip = layer.strips[0]

    # Blender 4.4–4.x: strip still exposes a flat .fcurves collection.
    if hasattr(strip, 'fcurves'):
        return strip.fcurves

    # Blender 5.0+: fcurves are per-slot.  Ensure a slot exists first.
    if not action.slots:
        try:
            slot = action.slots.new(id_type='OBJECT', name='Slot')
        except TypeError:
            slot = action.slots.new()
    else:
        slot = action.slots[0]

    # strip.channels(slot.handle) creates the ChannelBag on demand and returns it.
    if hasattr(strip, 'channels'):
        return strip.channels(slot.handle).fcurves

    # Blender 5.1+: strip.channels was removed; channelbags is the only API.
    # The collection is empty on a fresh strip, so create one if needed.
    # new() expects the ActionSlot object, not slot.handle (an int).
    if hasattr(strip, 'channelbags'):
        if strip.channelbags:
            return strip.channelbags[0].fcurves
        channelbag = strip.channelbags.new(slot)
        return channelbag.fcurves

    raise RuntimeError(
        f"Cannot resolve action fcurves on Blender "
        f"{bpy.app.version[0]}.{bpy.app.version[1]}"
    )


def _read_color_attr_per_vertex(mesh, ca, channel_avg_rgb=False):
    """Read one value per vertex out of color attribute *ca*, handling both
    the POINT domain (indexed directly by vertex) and CORNER/loop domain
    (indexed by loop, requiring a vertex_index lookup) -- mixing these up
    causes an IndexError (POINT-domain data is only len(vertices) long, not
    len(loops)). If channel_avg_rgb, returns the average of R/G/B (PyNifly's
    own convention for its "VERTEX_ALPHA" map); otherwise returns the alpha
    (4th) channel."""
    mesh_verts = len(mesh.vertices)
    values = {}
    if ca.domain == 'POINT':
        for vi in range(mesh_verts):
            c = ca.data[vi].color
            values[vi] = (c[0] + c[1] + c[2]) / 3.0 if channel_avg_rgb else c[3]
    else:
        for poly in mesh.polygons:
            for li in poly.loop_indices:
                vi = mesh.loops[li].vertex_index
                if vi not in values:
                    c = ca.data[li].color
                    values[vi] = (c[0] + c[1] + c[2]) / 3.0 if channel_avg_rgb else c[3]
    return values


def _read_wind_color_alpha_per_vertex(mesh_obj, attr_name="Col"):
    """Read the baked wind alpha per vertex, PyNifly-style: prefer a
    "VERTEX_ALPHA" color attribute (averaging its R/G/B -- that's what
    PyNifly's own exporter actually reads as the alpha channel, see
    apply_wind_vertex_colors's docstring for why), falling back to
    *attr_name*'s own alpha component when "VERTEX_ALPHA" doesn't exist.
    Returns a dict {vertex_index: alpha}, or {} if neither attribute exists.
    """
    mesh = mesh_obj.data
    try:
        va = mesh.color_attributes.get("VERTEX_ALPHA")
        if va is not None:
            return _read_color_attr_per_vertex(mesh, va, channel_avg_rgb=True)
    except Exception:
        pass
    try:
        ca = mesh.color_attributes.get(attr_name)
        if ca is not None:
            return _read_color_attr_per_vertex(mesh, ca, channel_avg_rgb=False)
    except Exception:
        pass
    # Legacy vertex_colors API (Blender 3.x without color_attributes).
    alphas = {}
    try:
        vc = mesh.vertex_colors.get(attr_name)
        if vc is not None:
            for poly in mesh.polygons:
                for li in poly.loop_indices:
                    vi = mesh.loops[li].vertex_index
                    if vi not in alphas:
                        alphas[vi] = vc.data[li].color[3]
    except Exception:
        pass
    return alphas


def _find_unwelded_near_duplicates(mesh_obj, epsilon=0.001):
    """Return the list of (vert_i, vert_j) pairs that sit within *epsilon* of
    each other in world space but aren't connected by a mesh edge -- i.e.
    they only look connected at rest. This is the classic result of
    Object > Join-ing new geometry (e.g. a Solidify-thickened plane) onto an
    existing mesh without a follow-up Merge by Distance: the seam isn't
    actually welded, so any bend (wind, armature) pulls the pieces apart
    proportional to how far that region moves -- worst at high-wind-weight
    tips, invisible near the anchored base."""
    from mathutils import kdtree as _kdtree

    me = mesh_obj.data
    n = len(me.vertices)
    if n == 0:
        return []

    coords = [mesh_obj.matrix_world @ v.co for v in me.vertices]
    kd = _kdtree.KDTree(n)
    for i, co in enumerate(coords):
        kd.insert(co, i)
    kd.balance()

    edge_set = {frozenset(e.vertices) for e in me.edges}

    seen_pairs = set()
    pairs = []
    for i, co in enumerate(coords):
        for _co2, j, _dist in kd.find_range(co, epsilon):
            if j <= i:
                continue
            pair = (i, j)
            if pair in seen_pairs:
                continue
            seen_pairs.add(pair)
            if frozenset((i, j)) not in edge_set:
                pairs.append(pair)
    return pairs


def _count_unwelded_near_duplicates(mesh_obj, epsilon=0.001):
    """Count of _find_unwelded_near_duplicates -- see that function for what
    this actually detects and why."""
    return len(_find_unwelded_near_duplicates(mesh_obj, epsilon))


def _count_stale_wind_colors(mesh_obj, weights, tolerance=0.05):
    """Count vertices whose baked "Col" alpha no longer matches *weights*
    (the current Wind group weight, indexed by vertex index) beyond
    *tolerance*. Returns 0 if there's no "Col" attribute yet (nothing to be
    stale relative to)."""
    alphas = _read_wind_color_alpha_per_vertex(mesh_obj)
    if not alphas:
        return 0
    stale = 0
    for vi, alpha in alphas.items():
        if vi >= len(weights):
            continue
        if abs(alpha - weights[vi]) > tolerance:
            stale += 1
    return stale


class AnimationHelpers:
    """Helper functions for animation setup and validation"""
    
    @staticmethod
    def setup_fo4_armature():
        """Create a Fallout 4 compatible biped armature.

        Bone names are the real FO4 character bones from the vanilla
        Meshes/Actors/Character/CharacterAssets/skeleton.nif (Root, COM,
        Pelvis, SPINE1, SPINE2, Chest, Neck, HEAD, LArm_Collarbone,
        LArm_UpperArm, LArm_ForeArm1, LArm_Hand, LLeg_Thigh, LLeg_Calf,
        LLeg_Foot, LLeg_Toe1 and the right-side equivalents), created in
        PyNifly's default Blender spelling (Arm_Hand.L / Leg_Thigh.R) so they
        match the vertex groups of a vanilla body imported with default
        settings. PyNifly writes the real NIF names on export.
        """
        # Create armature
        bpy.ops.object.armature_add(location=(0, 0, 0))
        armature_obj = bpy.context.active_object
        if armature_obj is None:
            raise RuntimeError("armature_add() did not produce an active object — check context mode")
        armature_obj.name = "FO4_Armature"
        armature = armature_obj.data
        armature.name = "FO4_Armature"

        # Enter edit mode to add bones
        bpy.ops.object.mode_set(mode='EDIT')

        edit_bones = armature.edit_bones
        # Rename the default bone that armature_add creates. The names below
        # are written in the old Skyrim style ("NPC Root [Root]"), which no FO4
        # skeleton uses; _fo4_bone() turns each into the real FO4 bone (checked
        # against the vanilla skeleton.nif on 2026-10-27).
        root_bone = edit_bones[0]
        root_bone.name = _fo4_bone("NPC Root [Root]")
        root_bone.head = Vector((0, 0, 0))
        root_bone.tail = Vector((0, 0, 0.1))

        # ── Centre of Mass ──────────────────────────────────────────────
        com = edit_bones.new(_fo4_bone("NPC COM [COM ]"))
        com.head = Vector((0, 0, 0.9))
        com.tail = Vector((0, 0, 1.0))
        com.parent = root_bone

        # ── Pelvis ──────────────────────────────────────────────────────
        pelvis = edit_bones.new(_fo4_bone("NPC Pelvis [Pelv]"))
        pelvis.head = Vector((0, 0, 1.0))
        pelvis.tail = Vector((0, 0, 1.1))
        pelvis.parent = com

        # ── Spine chain ─────────────────────────────────────────────────
        spine = edit_bones.new(_fo4_bone("NPC Spine [Spn0]"))
        spine.head = Vector((0, 0, 1.1))
        spine.tail = Vector((0, 0, 1.2))
        spine.parent = pelvis

        spine1 = edit_bones.new(_fo4_bone("NPC Spine1 [Spn1]"))
        spine1.head = Vector((0, 0, 1.2))
        spine1.tail = Vector((0, 0, 1.35))
        spine1.parent = spine

        spine2 = edit_bones.new(_fo4_bone("NPC Spine2 [Spn2]"))
        spine2.head = Vector((0, 0, 1.35))
        spine2.tail = Vector((0, 0, 1.5))
        spine2.parent = spine1

        # ── Neck / Head ─────────────────────────────────────────────────
        neck = edit_bones.new(_fo4_bone("NPC Neck [Neck]"))
        neck.head = Vector((0, 0, 1.5))
        neck.tail = Vector((0, 0, 1.6))
        neck.parent = spine2

        head = edit_bones.new(_fo4_bone("NPC Head [Head]"))
        head.head = Vector((0, 0, 1.6))
        head.tail = Vector((0, 0, 1.8))
        head.parent = neck

        # ── Left arm ────────────────────────────────────────────────────
        l_clav = edit_bones.new(_fo4_bone("NPC L Clavicle [LClv]"))
        l_clav.head = Vector((0.1, 0, 1.48))
        l_clav.tail = Vector((0.3, 0, 1.46))
        l_clav.parent = spine2

        l_upper_arm = edit_bones.new(_fo4_bone("NPC L UpperArm [LUar]"))
        l_upper_arm.head = Vector((0.3, 0, 1.46))
        l_upper_arm.tail = Vector((0.6, 0, 1.4))
        l_upper_arm.parent = l_clav

        l_forearm = edit_bones.new(_fo4_bone("NPC L Forearm [LLar]"))
        l_forearm.head = Vector((0.6, 0, 1.4))
        l_forearm.tail = Vector((0.9, 0, 1.35))
        l_forearm.parent = l_upper_arm

        l_hand = edit_bones.new(_fo4_bone("NPC L Hand [LHnd]"))
        l_hand.head = Vector((0.9, 0, 1.35))
        l_hand.tail = Vector((1.05, 0, 1.32))
        l_hand.parent = l_forearm

        # ── Right arm ───────────────────────────────────────────────────
        r_clav = edit_bones.new(_fo4_bone("NPC R Clavicle [RClv]"))
        r_clav.head = Vector((-0.1, 0, 1.48))
        r_clav.tail = Vector((-0.3, 0, 1.46))
        r_clav.parent = spine2

        r_upper_arm = edit_bones.new(_fo4_bone("NPC R UpperArm [RUar]"))
        r_upper_arm.head = Vector((-0.3, 0, 1.46))
        r_upper_arm.tail = Vector((-0.6, 0, 1.4))
        r_upper_arm.parent = r_clav

        r_forearm = edit_bones.new(_fo4_bone("NPC R Forearm [RLar]"))
        r_forearm.head = Vector((-0.6, 0, 1.4))
        r_forearm.tail = Vector((-0.9, 0, 1.35))
        r_forearm.parent = r_upper_arm

        r_hand = edit_bones.new(_fo4_bone("NPC R Hand [RHnd]"))
        r_hand.head = Vector((-0.9, 0, 1.35))
        r_hand.tail = Vector((-1.05, 0, 1.32))
        r_hand.parent = r_forearm

        # ── Left leg ────────────────────────────────────────────────────
        l_thigh = edit_bones.new(_fo4_bone("NPC L Thigh [LThg]"))
        l_thigh.head = Vector((0.18, 0, 1.0))
        l_thigh.tail = Vector((0.2, 0, 0.55))
        l_thigh.parent = pelvis

        l_calf = edit_bones.new(_fo4_bone("NPC L Calf [LClf]"))
        l_calf.head = Vector((0.2, 0, 0.55))
        l_calf.tail = Vector((0.2, 0, 0.15))
        l_calf.parent = l_thigh

        l_foot = edit_bones.new(_fo4_bone("NPC L Foot [Lft ]"))
        l_foot.head = Vector((0.2, 0, 0.15))
        l_foot.tail = Vector((0.2, 0.12, 0.05))
        l_foot.parent = l_calf

        l_toe = edit_bones.new(_fo4_bone("NPC L Toe0 [LToe]"))
        l_toe.head = Vector((0.2, 0.12, 0.05))
        l_toe.tail = Vector((0.2, 0.2, 0.02))
        l_toe.parent = l_foot

        # ── Right leg ───────────────────────────────────────────────────
        r_thigh = edit_bones.new(_fo4_bone("NPC R Thigh [RThg]"))
        r_thigh.head = Vector((-0.18, 0, 1.0))
        r_thigh.tail = Vector((-0.2, 0, 0.55))
        r_thigh.parent = pelvis

        r_calf = edit_bones.new(_fo4_bone("NPC R Calf [RClf]"))
        r_calf.head = Vector((-0.2, 0, 0.55))
        r_calf.tail = Vector((-0.2, 0, 0.15))
        r_calf.parent = r_thigh

        r_foot = edit_bones.new(_fo4_bone("NPC R Foot [Rft ]"))
        r_foot.head = Vector((-0.2, 0, 0.15))
        r_foot.tail = Vector((-0.2, 0.12, 0.05))
        r_foot.parent = r_calf

        r_toe = edit_bones.new(_fo4_bone("NPC R Toe0 [RToe]"))
        r_toe.head = Vector((-0.2, 0.12, 0.05))
        r_toe.tail = Vector((-0.2, 0.2, 0.02))
        r_toe.parent = r_foot

        bpy.ops.object.mode_set(mode='OBJECT')

        return armature_obj
    
    @staticmethod
    def auto_weight_paint(mesh_obj, armature_obj):
        """Automatically weight paint mesh to armature.

        If the Python package ``libigl`` is installed it will be used to compute
        bounded biharmonic weights (BBW) for higher quality skinning.  In that
        case bones are treated as handles and BBW results replace the vertex
        groups produced by the default Blender auto weights.  If ``libigl`` is
        missing the method falls back to ``ARMATURE_AUTO``.

        The function will attempt to install ``libigl`` via pip if an import
        failure occurs; this requires a working internet connection and write
        access to the current Python environment.  Installation problems are
        reported in the returned message but do not prevent the Blender
        fallback from running.
        """
        if mesh_obj.type != 'MESH':
            return False, "Object is not a mesh"

        if armature_obj.type != 'ARMATURE':
            return False, "Target is not an armature"

        # try libigl first
        igl = None
        try:
            import igl
        except ImportError:
            # try local wheel first
            try:
                from pathlib import Path, PurePath
                import subprocess, sys
                wheel_dir = Path(__file__).resolve().parent / "tools"
                candidates = list(wheel_dir.glob("libigl*.whl"))
                if candidates:
                    subprocess.check_call([sys.executable, "-m", "pip", "install",
                                           "--no-warn-script-location", str(candidates[0])])
                    import igl
                else:
                    subprocess.check_call([sys.executable, "-m", "pip", "install",
                                           "--no-warn-script-location", "libigl"])
                    import igl
            except Exception:
                igl = None
        if igl:
            try:
                import numpy as np
                mesh = mesh_obj.data
                # world-space vertex coordinates
                V = np.array([mesh_obj.matrix_world @ v.co for v in mesh.vertices])
                # face indices
                F = np.array([p.vertices for p in mesh.polygons], dtype=int)
                # handles: one per bone at bone head position
                bones = [b for b in armature_obj.data.bones]
                H = np.array([armature_obj.matrix_world @ b.head_local for b in bones])
                # compute bbw weights (vertices x handles)
                print("[auto_weight_paint] computing BBW weights via libigl...")
                # give user some feedback
                try:
                    bpy.context.window_manager.progress_begin(0, 100)
                except Exception:
                    pass
                W = igl.bbw(V, F, H)
                try:
                    bpy.context.window_manager.progress_end()
                except Exception:
                    pass
                # clear existing groups and add new weights
                mesh_obj.vertex_groups.clear()
                for vi, wrow in enumerate(W):
                    for bi, wval in enumerate(wrow):
                        if wval <= 0.0:
                            continue
                        name = bones[bi].name
                        vg = mesh_obj.vertex_groups.get(name) or mesh_obj.vertex_groups.new(name=name)
                        vg.add([vi], float(wval), 'REPLACE')
                return True, "BBW weights applied via libigl"
            except Exception:
                # fall back to blender method below
                pass

        # Select mesh and armature for blender auto weights
        bpy.ops.object.select_all(action='DESELECT')
        mesh_obj.select_set(True)
        armature_obj.select_set(True)
        bpy.context.view_layer.objects.active = armature_obj

        # Parent with automatic weights. Wrapped in an explicit context
        # override (the pattern already established elsewhere in this addon
        # for transform_apply, e.g. _apply_fo4_import_scale) since a bare
        # call can silently no-op/cancel depending on the calling context —
        # confirmed directly: on a real multi-piece armor rig processed
        # object-by-object in a script, this succeeded for one piece and
        # silently did nothing for two others (no vertex groups, no
        # modifier, parent unchanged) while this function still returned
        # True unconditionally, since it never checked the operator's own
        # result.
        try:
            with bpy.context.temp_override(
                active_object=armature_obj,
                selected_objects=[mesh_obj, armature_obj],
                selected_editable_objects=[mesh_obj, armature_obj],
            ):
                result = bpy.ops.object.parent_set(type='ARMATURE_AUTO')
        except Exception as exc:
            return False, f"parent_set(ARMATURE_AUTO) raised: {exc}"

        if 'FINISHED' not in result:
            return False, (
                f"parent_set(ARMATURE_AUTO) returned {result}, not FINISHED — "
                "Blender's automatic bone-heat weighting could not find a "
                "solution for this mesh (often means it's positioned too far "
                "from the armature's bones, or has disconnected geometry). "
                "Reposition the mesh over the skeleton and retry, or weight "
                "paint manually."
            )
        if mesh_obj.parent is not armature_obj or not mesh_obj.vertex_groups:
            return False, (
                "parent_set(ARMATURE_AUTO) reported FINISHED but produced no "
                "usable result (parent/vertex groups unchanged) — treat as a "
                "failed auto-weight and weight paint manually."
            )
        return True, "Automatic weights applied successfully"
    @staticmethod
    def validate_animation(armature_obj):
        """Validate armature and animation for Fallout 4"""
        issues = []
        
        if armature_obj.type != 'ARMATURE':
            issues.append("Object is not an armature")
            return False, issues
        
        armature = armature_obj.data
        
        # Check bone count. NOTE: this used to also reject armatures with
        # more than 80 total bones, citing "FO4 limit: 256" in the message
        # (itself inconsistent with the 80 it actually checked). That
        # comparison was a category error, not just a wrong threshold:
        # FO4_MAX_DEFORM_BONES_PER_MESH (fo4_bone_names.py) is a PER-SHAPE
        # deform-bone limit (how many unique bones influence one exported
        # BSTriShape's vertices), not a total-skeleton limit -- a real full
        # FO4 skeleton (with fingers/facial bones) routinely has well over
        # 80 bones total and is perfectly valid. Checking the per-shape
        # limit correctly would require knowing which mesh is being
        # skinned to this armature, which this function isn't given.
        if len(armature.bones) == 0:
            issues.append("Armature has no bones")

        # Check for root bone
        root_bones = [b for b in armature.bones if b.parent is None]
        if len(root_bones) == 0:
            issues.append("No root bone found")
        elif len(root_bones) > 1:
            issues.append(f"Multiple root bones found: {len(root_bones)}")
        
        # Check for animation data
        if armature_obj.animation_data:
            if armature_obj.animation_data.action:
                action = armature_obj.animation_data.action
                
                # Check frame range
                frame_start = int(action.frame_range[0])
                frame_end = int(action.frame_range[1])
                
                if frame_end - frame_start > 3600:
                    issues.append(f"Animation too long: {frame_end - frame_start} frames")
        else:
            # No animation data is acceptable for static (non-animated) objects.
            pass
        
        # Check bone naming conventions.
        # NOTE: names with spaces are legal (PyNifly's segment groups such as
        # "FO4 Seg 000" have them), so spaces are not flagged.
        # We instead warn only about names that are completely empty.
        for bone in armature.bones:
            if not bone.name.strip():
                issues.append(f"Bone has an empty name (index in armature: unnamed)")
        
        if not issues:
            return True, ["Armature is valid for Fallout 4"]
        
        return False, issues
    
    @staticmethod
    def create_idle_animation(armature_obj, duration=60):
        """Create a simple idle animation"""
        if armature_obj.type != 'ARMATURE':
            return False, "Object is not an armature"
        
        # Create new action
        action = bpy.data.actions.new(name=f"{armature_obj.name}_Idle")
        
        if not armature_obj.animation_data:
            armature_obj.animation_data_create()
        
        armature_obj.animation_data.action = action
        
        # Set frame range
        bpy.context.scene.frame_start = 0
        bpy.context.scene.frame_end = duration
        
        # Add keyframes for subtle movement
        bpy.context.scene.frame_set(0)
        armature_obj.keyframe_insert(data_path="location", frame=0)
        
        bpy.context.scene.frame_set(duration)
        armature_obj.keyframe_insert(data_path="location", frame=duration)
        
        return True, "Idle animation created"

    @staticmethod
    def scan_wind_readiness(mesh_obj):
        """Pre-flight check that *mesh_obj* is safe for wind setup.

        The armature-driven wind bends the mesh by rotating a bone that the
        Wind vertex group follows.  If the object still carries an **unapplied
        scale** (especially a non-uniform one) or **unapplied rotation**, that
        transform sandwiches the bone rotation and turns part of it into a
        shear/scale every cycle — the plant appears to "breathe" (inflate and
        deflate) instead of swaying.  A pivot that sits at the mesh centre
        rather than the base makes the whole plant swing about its middle.

        This scan looks for those mesh-specific problems *before* any bone is
        built.  It changes nothing — it only reports.  Use
        :func:`ensure_wind_ready` to auto-fix.

        **Returns:** ``(ready: bool, issues: list[str], info: dict)``
        where ``issues`` is empty when the mesh is safe and ``info`` carries the
        raw measurements (scale, rotation, origin offset, gradient state).
        """
        issues = []
        info = {}
        if mesh_obj is None or mesh_obj.type != 'MESH':
            return False, ["Object is not a mesh"], info

        # --- scale applied & uniform -----------------------------------
        sx, sy, sz = mesh_obj.scale
        info['scale'] = (sx, sy, sz)
        scale_off = max(abs(sx - 1.0), abs(sy - 1.0), abs(sz - 1.0))
        non_uniform = max(abs(sx - sy), abs(sy - sz), abs(sx - sz)) > 1e-4
        if scale_off > 1e-3:
            if non_uniform:
                issues.append(
                    f"Scale is not applied and is NON-UNIFORM "
                    f"({sx:.3f}, {sy:.3f}, {sz:.3f}) — this is the usual cause "
                    f"of the 'breathing'/inflating wind bug"
                )
            else:
                issues.append(
                    f"Scale is not applied ({sx:.3f}, {sy:.3f}, {sz:.3f})"
                )

        # --- rotation applied ------------------------------------------
        rx, ry, rz = (mesh_obj.rotation_euler
                      if mesh_obj.rotation_mode not in {'QUATERNION', 'AXIS_ANGLE'}
                      else mesh_obj.rotation_euler)
        info['rotation'] = (rx, ry, rz)
        if max(abs(rx), abs(ry), abs(rz)) > 1e-3:
            issues.append(
                f"Rotation is not applied "
                f"({rx:.3f}, {ry:.3f}, {rz:.3f} rad) — the wind gradient axis "
                f"will not line up with the mesh"
            )

        # --- origin at the base (min-Z), not the centre ----------------
        me = mesh_obj.data
        if me.vertices:
            world_z = [(mesh_obj.matrix_world @ v.co).z for v in me.vertices]
            min_z, max_z = min(world_z), max(world_z)
            height = max_z - min_z
            origin_z = mesh_obj.matrix_world.translation.z
            info['height'] = height
            info['origin_above_base'] = origin_z - min_z
            if height > 1e-4 and (origin_z - min_z) > 0.15 * height:
                pct = (origin_z - min_z) / height * 100.0
                issues.append(
                    f"Origin sits {pct:.0f}% up the mesh, not at the base — "
                    f"the plant will swing about its middle"
                )

        # --- unwelded seams: near-duplicate vertices with no connecting edge ---
        # Joining new geometry (e.g. a Solidify-thickened plane) onto an
        # existing mesh via Object > Join does NOT weld touching vertices at
        # the seam -- the pieces only look connected at rest. Any bend then
        # pulls them apart proportional to how far that region actually
        # moves, which is why this shows up worst at the tip (highest wind
        # weight) and is invisible near the anchored base -- the "top
        # separates, bottom is fine" symptom. Skipped on very large meshes
        # (KD-tree cost).
        if me.vertices and len(me.vertices) <= 50000:
            unwelded = _count_unwelded_near_duplicates(mesh_obj)
            if unwelded:
                info['unwelded_seam_pairs'] = unwelded
                issues.append(
                    f"{unwelded} pair(s) of near-duplicate vertices are not "
                    "welded together (touching but not connected by an edge) "
                    "— likely a seam from joining new geometry without "
                    "merging it. These will visibly separate under wind "
                    "bending, worse the more they sway. Run Merge by Distance "
                    "(Edit Mode > Mesh > Merge > By Distance) before "
                    "re-exporting."
                )

        # --- armature modifiers ----------------------------------------
        arm_mods = [m for m in mesh_obj.modifiers if m.type == 'ARMATURE' and m.object]
        info['armature_mod_count'] = len(arm_mods)
        non_wind = [m for m in arm_mods
                    if not (m.object.type == 'ARMATURE'
                            and 'Wind' in m.object.data.bones)]
        if len(arm_mods) > 1:
            issues.append(
                f"{len(arm_mods)} armature modifiers present — stacked "
                f"deformers will fight the wind bone"
            )
        if non_wind:
            issues.append(
                "A non-Wind armature modifier is bound to this mesh"
            )

        # --- Wind vertex group gradient --------------------------------
        vg = mesh_obj.vertex_groups.get("Wind")
        uncovered = 0
        if vg is not None and me.vertices:
            weights = []
            for v in me.vertices:
                w = None
                for g in v.groups:
                    if g.group == vg.index:
                        w = g.weight
                        break
                if w is None:
                    uncovered += 1
                    w = 0.0
                weights.append(w)
            if weights:
                spread = max(weights) - min(weights)
                info['wind_weight_spread'] = spread
                if spread < 0.05:
                    issues.append(
                        "Existing 'Wind' group is uniform (no anchor→tip "
                        "gradient) — every vertex will sway equally"
                    )

            # --- Group coverage: vertices with NO Wind membership at all --
            # A uniform-spread check alone can't catch this: vertices that
            # were never added to the group (e.g. new geometry joined onto
            # an already wind-rigged mesh) are silently treated as weight 0
            # above, which still looks like a valid anchored region even
            # though it was simply never processed. This is the exact cause
            # of pieces visually separating from the rest of the mesh under
            # wind sway in-game.
            info['wind_uncovered_verts'] = uncovered
            if uncovered:
                issues.append(
                    f"{uncovered} vertex(es) have no 'Wind' group membership at "
                    "all — likely new geometry added after the initial wind "
                    "setup; re-run wind generation on the whole mesh"
                )

            # --- Vertex-color staleness: alpha vs. current group weight ---
            # apply_wind_vertex_colors() bakes the Wind group weight into the
            # "Col" attribute's alpha channel at the time it's run. If the
            # mesh changed afterward (more geometry, re-weighted verts) and
            # the colors were never regenerated, the baked alpha the engine
            # actually reads no longer matches the current gradient.
            stale = _count_stale_wind_colors(mesh_obj, weights)
            if stale:
                info['wind_stale_color_verts'] = stale
                issues.append(
                    f"{stale} vertex(es) have vertex-color alpha that doesn't "
                    "match the current Wind group weight — vertex colors are "
                    "stale, re-run 'Apply Vegetation Wind'"
                )

            # --- Weight discontinuity across a connected edge --------------
            # None of the checks above catch this: two vertices can each be
            # a valid Wind-group member with a non-stale vertex color, yet
            # still have a sharply different weight from their neighbour
            # across an already-welded, perfectly continuous edge -- e.g. a
            # duplicated/joined piece of vegetation that carried its OWN
            # separately-generated gradient before being joined onto the main
            # mesh. The mesh is topologically fine (nothing for "Weld Wind
            # Seams" to weld) and passes every check above, yet
            # test_wind_deformation's physical bend simulation still flags a
            # visible tear right at that seam, because the armature deform
            # pulls the two connected vertices by very different amounts.
            # Confirmed as the real cause of "Scan Wind Readiness passes but
            # Test Wind Deformation still fails" even after running Weld Wind
            # Seams + a manual Merge by Distance -- welding position can't
            # fix a weight mismatch that was never a position mismatch.
            # Flag it here too so the static scan agrees with the simulation
            # instead of silently missing it.
            jump_threshold = 0.4
            jumps = 0
            if me.edges:
                for e in me.edges:
                    v1, v2 = e.vertices
                    w1, w2 = weights[v1], weights[v2]
                    if abs(w1 - w2) > jump_threshold:
                        jumps += 1
            if jumps:
                info['wind_weight_discontinuous_edges'] = jumps
                issues.append(
                    f"{jumps} edge(s) connect vertices with a sharply "
                    "different Wind weight (jump > "
                    f"{jump_threshold:.2f}) — these are already welded "
                    "positionally but will still visibly tear under wind "
                    "bending because of the weight mismatch. Re-run 'Apply "
                    "Vegetation Wind' on the whole mesh (not just the new "
                    "piece) so the gradient is recomputed continuously "
                    "across all of it."
                )

        return (len(issues) == 0), issues, info

    @staticmethod
    def ensure_wind_ready(mesh_obj, auto_fix=True):
        """Verify — and optionally repair — a mesh so wind behaves correctly.

        Runs :func:`scan_wind_readiness`.  When ``auto_fix`` is True it applies
        the non-destructive geometric fixes that eliminate the breathing bug:

        1. Applies rotation and scale (never location, so the mesh stays put).
        2. Moves the object origin to the bottom-centre (base) of the mesh so
           the wind bone pivots at the roots.

        Armature-modifier conflicts and a uniform Wind group are *reported* but
        never auto-deleted — those may be intentional, so they are left for the
        user to resolve.

        **Returns:** ``(ok: bool, actions: list[str], remaining: list[str])``
        where ``actions`` is what was fixed and ``remaining`` is what still
        needs manual attention.
        """
        ready, issues, info = AnimationHelpers.scan_wind_readiness(mesh_obj)
        if ready:
            return True, [], []
        if not auto_fix:
            return False, [], issues

        actions = []

        # --- apply rotation & scale ------------------------------------
        scale_off = max(abs(s - 1.0) for s in mesh_obj.scale)
        rot_off = max(abs(a) for a in mesh_obj.rotation_euler)
        if scale_off > 1e-3 or rot_off > 1e-3:
            prev_active = bpy.context.view_layer.objects.active
            prev_selected = [o for o in bpy.context.selected_objects]
            try:
                for o in prev_selected:
                    o.select_set(False)
                mesh_obj.select_set(True)
                bpy.context.view_layer.objects.active = mesh_obj
                bpy.ops.object.transform_apply(
                    location=False, rotation=True, scale=True
                )
                actions.append("Applied rotation & scale")
            except Exception as exc:
                return False, actions, [f"Could not apply transforms: {exc}"]
            finally:
                try:
                    mesh_obj.select_set(False)
                    for o in prev_selected:
                        if o:
                            o.select_set(True)
                    bpy.context.view_layer.objects.active = prev_active
                except Exception:
                    pass

        # --- move origin to base (bottom-centre) -----------------------
        me = mesh_obj.data
        if me.vertices:
            xs = [v.co.x for v in me.vertices]
            ys = [v.co.y for v in me.vertices]
            zs = [v.co.z for v in me.vertices]
            # Bottom-centre in local space (after transforms are applied).
            target = Vector((
                (min(xs) + max(xs)) * 0.5,
                (min(ys) + max(ys)) * 0.5,
                min(zs),
            ))
            if target.length > 1e-5:
                for v in me.vertices:
                    v.co -= target
                me.update()
                mesh_obj.location += mesh_obj.matrix_world.to_3x3() @ target
                actions.append("Moved origin to base of mesh")

        ready2, remaining, _ = AnimationHelpers.scan_wind_readiness(mesh_obj)
        return ready2, actions, remaining

    # Vanilla wind by plant type, from a scan of every wind mesh in the game
    # (2026-11-10: 1,256 Tree_Anim shapes in 479 NIFs, 72,955 pieces):
    # (highest weight, anchor pieces that stay in the bottom half).
    # Max = vanilla median of the highest wind per moving piece: trees 255,
    # shrubs ~185, plants ~130, grass ~155, water plants ~127 (kelp gets the
    # half via alpha_scale). Pieces staying in the bottom half are mostly
    # anchored at 0 in shrubs (76%), plants (59%) and trees (35%), but almost
    # never in grass (~1%) or water plants.
    WIND_PLANT_TYPES = {
        'TREE':  (1.00, True),
        'SHRUB': (0.73, True),
        'PLANT': (0.51, True),
        'GRASS': (0.61, False),
        'WATER': (0.50, False),   # vanilla water plants top out ~127 (KelpAnim01 153)
    }

    # Cloth and signs (same scan): the wind grows with distance from where
    # the cloth is fastened ("pinned") -- banners 36/36 pieces, tablecloths
    # 17/24, tents 10/16, nets 34/61, sails 26/52 -- or downward from the top
    # for hanging signs (6/6). Highest wind (median): signs 255, tents 255,
    # tablecloths 255, nets 200, banners 161, sails 50. Windmills: all 0 (the
    # blades turn by their own animation, not wind).
    # (highest weight, how it is pinned)
    WIND_CLOTH_TYPES = {
        'SIGN':   (1.00, 'top'),
        'BANNER': (0.63, 'pins'),
        'CLOTH':  (1.00, 'pins'),
        'NET':    (0.78, 'pins'),
        'SAIL':   (0.20, 'pins'),
    }
    WIND_PIN_GROUP = "WindPin"

    @staticmethod
    def detect_wind_plant_type(mesh_obj) -> str:
        """Wind type from object/mesh/material names, with the same keywords
        used to group the vanilla wind scan (plants, cloth, signs)."""
        # The object's own name decides first (DLC04_Sign_KingColasCourt01 has
        # a banner material but is a sign); materials only when it says nothing.
        own = " ".join(n.lower() for n in (mesh_obj.name, getattr(mesh_obj.data, "name", "")) if n)
        mats = []
        for s in getattr(mesh_obj, "material_slots", []):
            if s.material:
                mats += [s.material.name, str(s.material.get("BSLSP_Shader_Name") or "")]
        for t in (own, " ".join(n.lower() for n in mats if n)):
            hit = AnimationHelpers._wind_type_from_text(t, mesh_obj)
            if hit:
                return hit
        return 'PLANT'

    @staticmethod
    def _wind_type_from_text(t: str, mesh_obj=None):
        if not t:
            return None
        # Cloth words before "sign": vanilla street-lamp banners keep their material
        # under a "Signage" folder, so "sign" alone would mislabel them.
        if "banner" in t or "flag" in t:
            return 'BANNER'
        if "sail" in t:
            return 'SAIL'
        if "campnet" in t or "_net" in t or " net" in t or t.startswith("net"):
            return 'NET'
        if any(k in t for k in ("cloth", "tent", "tarp", "curtain", "drape", "awning", "canvas")):
            return 'CLOTH'
        if "sign" in t:
            return 'SIGN'
        if (mesh_obj is not None and mesh_obj.get("fo4_underwater")) or any(
                k in t for k in ("kelp", "seaweed", "coral", "algae", "cattail", "reed", "lily")):
            return 'WATER'
        if "grass" in t:
            return 'GRASS'
        if "tree" in t:
            return 'TREE'
        if any(k in t for k in ("shrub", "bush", "briar", "hedge", "holly")):
            return 'SHRUB'
        if any(k in t for k in ("plant", "flower", "fung", "shroom", "spore", "bramble", "crop", "vine", "ivy")):
            return 'PLANT'
        return None

    @staticmethod
    def _wind_weights_cloth(coords, edges, pinned, mode='pins', max_weight=1.0):
        """Cloth/sign wind: per connected piece, the weight grows with the
        distance from where it is fastened, 0 at the pinned vertices up to
        *max_weight* at the point furthest from them (vanilla banners, tents,
        nets, tablecloths, sails). mode 'top', or a piece without any pinned
        vertex, pins the piece along its top edge, so it hangs and swings
        from there (vanilla signs)."""
        import numpy as _np
        n = len(coords)
        par = list(range(n))

        def find(a):
            while par[a] != a:
                par[a] = par[par[a]]
                a = par[a]
            return a
        for a, b in edges:
            ra, rb = find(a), find(b)
            if ra != rb:
                par[ra] = rb
        islands = {}
        for i in range(n):
            islands.setdefault(find(i), []).append(i)
        P = _np.asarray(coords, dtype=float)
        PIN = _np.asarray(pinned, dtype=bool) if pinned is not None else _np.zeros(n, bool)
        out = _np.zeros(n)
        for ids in islands.values():
            ids = _np.asarray(ids)
            pts = P[ids]
            pin = PIN[ids] if mode == 'pins' else _np.zeros(len(ids), bool)
            if not pin.any():
                z = pts[:, 2]
                pin = z >= z.max() - 0.05 * ((z.max() - z.min()) or 1.0)
            anchors = pts[pin]
            dist = _np.full(len(ids), _np.inf)
            for k in range(0, len(anchors), 256):
                chunk = anchors[k:k + 256]
                dist = _np.minimum(dist, _np.linalg.norm(pts[:, None, :] - chunk[None, :, :], axis=2).min(axis=1))
            m = dist.max()
            out[ids] = (dist / m if m > 0 else 0.0) * max_weight
        return out.tolist()

    # Which painting each type gets, picked by comparing with Bethesda's own
    # wind meshes (2026-11-10, 7 vanilla meshes re-painted in Blender and
    # compared vertex by vertex): grass keeps vanilla's height pattern best
    # when the height is evened out per slice of each blade (pattern match
    # 0.86 vs vanilla's own height 0.92, no breathing); for trees, shrubs,
    # plants and water plants the ramp along each piece is closest to the
    # vanilla values (e.g. Creosote01 avg diff 21 vs 37) and keeps the most
    # vanilla-anchored parts still (57-76%). All of these keep the wind the
    # same across each piece (spread 0-2 of 255; the old height painting 7-35).
    WIND_PROFILE = {'GRASS': 'slice'}

    # How the wind rises along each piece, measured on every vanilla wind
    # mesh (2026-11-10, 1,256 Tree_Anim shapes, alpha / piece max in 10 steps
    # from the attached end): trees rise early (~t^0.7), plants steadily
    # (~t), shrubs mostly at the tip (~t^2.5: the lower 40% of a vine barely
    # moves), water plants very late (~t^3). A curve that is too strong in
    # the middle of a thick vine still reads as 'breathing' in game
    # (GS_BushM01 with the old smoothstep, 2026-11-10).
    WIND_CURVE = {'TREE': 0.7, 'PLANT': 1.0, 'SHRUB': 2.5, 'WATER': 3.0}

    @staticmethod
    def _wind_weights_per_piece(coords, edges, height_w, axis_idx=2, invert=False,
                                max_weight=1.0, anchor_low=False, raw_height=None,
                                profile='ramp', curve=1.0):
        """Wind weight per vertex, painted ALONG each connected piece.

        A whole-object height gradient gives the top and bottom of a thick,
        sideways vine different weights, so FO4's tree shader moves them by
        different amounts and the vine swells and shrinks ("breathing";
        Billy's GS_BushM01, 2026-11-09). Bethesda's DLC04 Briar_BushM01.nif
        (the same 426-vertex vine mesh) paints each piece from 0 at its
        attached end up along its length (max ~170 of 255) and leaves its five
        biggest stems at 0; its flat leaf cards carry one value per card (255).
        So: weight = ramp along the piece's main axis (root = the end lower
        down the plant), scaled by how high the piece reaches; every slice
        across a vine gets the same value, so it bends instead of breathing.
        Truly flat cards get one uniform value.
        """
        import numpy as _np
        n = len(coords)
        par = list(range(n))

        def find(a):
            while par[a] != a:
                par[a] = par[par[a]]
                a = par[a]
            return a
        adj = {}
        edges = list(edges)
        if AnimationHelpers.WIND_WELD_SEAMS and n:
            # A NIF mesh is cut at every UV seam: vertices on the same spot are
            # one surface, so a leaf cut by a seam stays one piece.
            _P = _np.asarray(coords, dtype=float)
            _tol = max(float(_np.ptp(_P, axis=0).max()) * 1e-5, 1e-7)
            _key = _np.round(_P / _tol).astype(_np.int64)
            _, _inv = _np.unique(_key, axis=0, return_inverse=True)
            _first = {}
            for i, g in enumerate(_inv.ravel()):
                j = _first.setdefault(int(g), i)
                if j != i:
                    edges.append((j, i))
        for a, b in edges:
            ra, rb = find(a), find(b)
            if ra != rb:
                par[ra] = rb
            adj.setdefault(int(a), []).append(int(b))
            adj.setdefault(int(b), []).append(int(a))
        islands = {}
        for i in range(n):
            islands.setdefault(find(i), []).append(i)
        P = _np.asarray(coords, dtype=float)
        H = _np.asarray(height_w, dtype=float)
        RH = _np.asarray(raw_height if raw_height is not None else height_w, dtype=float)
        out = _np.zeros(n)
        isl = [_np.asarray(ids) for ids in islands.values()]
        # Pieces resting on other pieces (vanilla scan 2026-11-13, 207 tree and
        # plant NIFs): a piece touching a lower piece starts at that piece's
        # wind where they meet (88% within 25 of 255; only 5% restart at 0),
        # and a compact piece on top -- a flower head, fruit, bulb -- moves as
        # one value, the support's (77% one value, 88% equal to the support).
        # Restarting every piece at 0 made GSBush07's stalk sections, cone and
        # bulb shear apart and the bulb stretch (0..186 inside it).
        supports = AnimationHelpers._piece_supports(P, RH, isl) if profile != 'slice' else {}
        compact = []
        for ids in isl:
            if len(ids) < 4:
                compact.append(False)
                continue
            ev = _np.sqrt(_np.maximum(_np.linalg.eigvalsh(_np.cov((P[ids] - P[ids].mean(axis=0)).T)), 0.0))
            compact.append(bool(ev[-1] > 0 and ev[0] / ev[-1] > 0.35))
        order = sorted(range(len(isl)), key=lambda k: float(RH[isl[k]].mean()))
        for k in order:
            ids = isl[k]
            pts = P[ids]
            s0, contact = 0.0, None
            if supports.get(k):
                best = AnimationHelpers._pick_support(supports[k], out, compact)
                s0, contact = float(out[best[1]].mean()), best[2]
            if anchor_low and float(RH[ids].max()) < 0.5 and s0 < 0.02:
                out[ids] = 0.0                     # stays in the bottom half: anchored
                continue
            if len(ids) < 3:
                out[ids] = max(H[ids].mean() * max_weight, s0)
                continue
            c = pts.mean(axis=0)
            cov = _np.cov((pts - c).T)
            vals, vecs = _np.linalg.eigh(cov)
            main = vecs[:, -1]
            ext = _np.sqrt(_np.maximum(vals, 0.0))
            flatness = ext[0] / ext[-1] if ext[-1] > 0 else 0.0
            if contact is not None and not AnimationHelpers.STACK_CHAIN_LONG and not (
                    flatness > 0.35 and AnimationHelpers.STACK_COMPACT_RIGID):
                s0, contact = 0.0, None             # long piece: painted as before
                if anchor_low and float(RH[ids].max()) < 0.5:
                    out[ids] = 0.0
                    continue
            reach = float(H[ids].max())            # how far up the plant it goes
            reach = max(reach * max_weight, s0)
            s = (pts - c) @ main
            if flatness < 0.05 and profile != 'slice':   # flat card: one value
                out[ids] = reach
                continue
            if profile == 'slice':
                # Height wind evened out per slice: the plant's own height
                # pattern, fitted along the piece so every slice across it
                # carries one value.
                A = _np.vstack([s, _np.ones_like(s)]).T
                coef, *_ = _np.linalg.lstsq(A, H[ids], rcond=None)
                out[ids] = _np.clip(A @ coef, 0.0, 1.0) * max_weight
                continue
            if contact is not None and flatness > 0.35 and AnimationHelpers.STACK_COMPACT_RIGID:
                # Compact piece on another (head, fruit, bulb, a cone holding
                # a bulb): rides as one, or its rim and what sits on it part.
                out[ids] = s0
                continue
            lo, hi = s.min(), s.max()
            if hi - lo < 1e-9:
                out[ids] = reach
                continue
            t = (s - lo) / (hi - lo)
            if contact is not None:
                # Root = the end where it rests on the piece below.
                sc = float(((P[contact] - c) @ main).mean())
                if abs(sc - lo) > abs(sc - hi):
                    t = 1.0 - t
            else:
                # Root = the end that sits lower on the plant.
                lo_end = H[ids][s <= lo + 0.2 * (hi - lo)].mean()
                hi_end = H[ids][s >= hi - 0.2 * (hi - lo)].mean()
                if lo_end > hi_end:
                    t = 1.0 - t
            # A curved piece (an antenna, a hooked stalk) measured along a
            # straight axis gets different values on its inner and outer side,
            # so it swells as it sways (GSBush02's antennas, 2026-11-15: 0.09-
            # 0.18 across the stalk). Measure along the piece itself instead:
            # distance over its surface from the root end.
            # Only for pieces that really curve (path over the surface at least
            # CURVED_RATIO x their straight length): on all pieces it moved the
            # painting further from Bethesda's own on 13 of 23 vanilla shapes,
            # mostly straight pine branches (2026-11-15).
            if AnimationHelpers.WIND_ALONG_SURFACE and len(ids) >= 8:
                root = ids[t <= 0.05] if (t <= 0.05).any() else ids[[int(_np.argmin(t))]]
                g = AnimationHelpers._surface_distance(P, adj, ids, root)
                if g is not None and float(g.max()) > AnimationHelpers.CURVED_RATIO * float(hi - lo):
                    t = g / float(g.max())
            t = _np.clip(t, 0.0, 1.0) ** float(curve)
            out[ids] = s0 + t * (reach - s0)
        # Small pieces cannot bend: a 9-unit stalk under a pollen stud painted
        # 0 -> 0.51 inside itself stretches and squashes every gust, and the
        # stud on it seems to grow and shrink (GSBush04, 2026-11-15); an
        # antenna ball with its own 0 -> 0.49 ramp swells (GSBush02). Every
        # piece under SMALL_PIECE of the plant's size rides as ONE value: the
        # wind of the nearest bigger piece where it is attached (vanilla:
        # compact pieces on a support carry one value, 77%, equal to the
        # support's, 88%).
        if AnimationHelpers.SMALL_PIECE_RIGID and len(isl) > 1:
            plant = float(_np.ptp(P, axis=0).max()) or 1.0
            ext_all = [float(_np.ptp(P[ids], axis=0).max()) for ids in isl]
            small = [e < AnimationHelpers.SMALL_PIECE * plant for e in ext_all]
            big_ids = _np.concatenate([isl[k] for k in range(len(isl)) if not small[k]]) \
                if not all(small) else None
            if big_ids is not None and len(big_ids):
                BP = P[big_ids]
                for k, ids in enumerate(isl):
                    if not small[k]:
                        continue
                    d = _np.linalg.norm(BP[None, :, :] - P[ids][:, None, :], axis=2) if len(ids) * len(BP) < 4e6 \
                        else None
                    if d is None:
                        c = P[ids].mean(axis=0)
                        j = int(_np.argmin(_np.linalg.norm(BP - c, axis=1)))
                    else:
                        j = int(_np.unravel_index(_np.argmin(d), d.shape)[1])
                    out[ids] = out[big_ids[j]]
        return out.tolist()

    # Wind on small pieces and along curved pieces (2026-11-15; see the end of
    # _wind_weights_per_piece).
    SMALL_PIECE = 0.06
    SMALL_PIECE_RIGID = True
    WIND_ALONG_SURFACE = True
    WIND_WELD_SEAMS = True
    CURVED_RATIO = 1.3

    @staticmethod
    def _surface_distance(P, adj, ids, root):
        """Distance over the mesh (edge lengths) from the *root* vertices to every vertex of the piece *ids*."""
        import heapq
        import numpy as _np
        pos = {int(v): i for i, v in enumerate(ids)}
        dist = _np.full(len(ids), _np.inf)
        heap = []
        for r in root:
            dist[pos[int(r)]] = 0.0
            heap.append((0.0, int(r)))
        heapq.heapify(heap)
        while heap:
            d, v = heapq.heappop(heap)
            if d > dist[pos[v]]:
                continue
            for w in adj.get(v, ()):
                if w not in pos:
                    continue
                nd = d + float(_np.linalg.norm(P[v] - P[w]))
                if nd < dist[pos[w]]:
                    dist[pos[w]] = nd
                    heapq.heappush(heap, (nd, w))
        if not _np.isfinite(dist).all():
            return None
        return dist

    # How close a piece's base must be to another piece to count as resting
    # on it, as a share of the plant's height (vanilla stacked pieces: gap 0
    # to 2%; GSBush07's stalk sections, cone and bulb 0.7-1.6%).
    SUPPORT_GAP = 0.025
    SUPPORT_PICK = 'contact'
    STACK_COMPACT_RIGID = True
    # Starting long pieces (leaves, branches) at their support's value instead
    # of 0 moved the add-on's painting FURTHER from Bethesda's own values on
    # 17 of 23 vanilla wind shapes (mean 67.5 -> 72.2 of 255, 2026-11-13), so
    # only compact pieces follow their support; long pieces start at 0 as before.
    STACK_CHAIN_LONG = False

    @staticmethod
    def _pick_support(cands, out, compact=None):
        """Which of the pieces it touches a piece follows: a compact one first
        (a bulb sits in its cup, not on the leaf beside it -- GSBush07's bulb
        followed a ribbon leaf and parted from its cone by 60/255), then the
        one it touches most ('contact', like the vanilla scan's nearest piece)
        or the stillest ('still')."""
        first = (lambda c: bool(compact[c[0]])) if compact is not None else (lambda c: False)
        if AnimationHelpers.SUPPORT_PICK == 'still':
            return max(cands, key=lambda c: (first(c), -float(out[c[1]].mean())))
        return max(cands, key=lambda c: (first(c), len(c[2]), -float(out[c[1]].mean())))

    @staticmethod
    def _piece_supports(P, RH, islands, gap_frac=None):
        """{piece: [(lower piece, its vertices at the contact, this piece's
        vertices at the contact), ...]} for every piece whose base (lowest 10%
        of its height) touches a piece whose middle sits lower. Pieces on the
        ground (base in the bottom 5% of the plant) rest on nothing."""
        import numpy as _np
        if len(islands) < 2:
            return {}
        gap_frac = AnimationHelpers.SUPPORT_GAP if gap_frac is None else gap_frac
        size = float(_np.ptp(P, axis=0).max()) or 1.0
        hspan = float(_np.ptp(RH)) or 1.0
        gap = gap_frac * size * hspan if hspan <= 1.0 else gap_frac * size
        owner = _np.empty(len(P), dtype=int)
        mid = _np.empty(len(islands))
        for k, ids in enumerate(islands):
            owner[ids] = k
            mid[k] = RH[ids].mean()
        try:
            from mathutils.kdtree import KDTree
            kd = KDTree(len(P))
            for i, co in enumerate(P):
                kd.insert(tuple(co), i)
            kd.balance()

            def near(co):
                return [(d, i) for (_c, i, d) in kd.find_range(tuple(co), gap)]
        except ImportError:                         # outside Blender (tests)
            def near(co):
                d = _np.linalg.norm(P - co, axis=1)
                hit = _np.nonzero(d <= gap)[0]
                return [(float(d[i]), int(i)) for i in hit]
        out = {}
        for k, ids in enumerate(islands):
            rh = RH[ids]
            if float(rh.min()) < 0.05:
                continue                            # on the ground
            base = ids[rh <= rh.min() + 0.1 * (float(_np.ptp(rh)) or 1.0)]
            found = {}
            for v in base:
                best = None
                for d, i in near(P[v]):
                    j = int(owner[i])
                    if j == k or mid[j] >= mid[k]:
                        continue
                    if best is None or d < best[0]:
                        best = (d, i, j)
                if best is not None:
                    _d, i, j = best
                    f = found.setdefault(j, ([], []))
                    f[0].append(i)
                    f[1].append(int(v))
            if found:
                out[k] = [(j, _np.asarray(sorted(set(a))), _np.asarray(sorted(set(b))))
                          for j, (a, b) in found.items()]
        return out

    @staticmethod
    def _fused_tree_wind(mesh_obj, coords, edges):
        """Wind weights for a tree whose trunk and leaves are ONE connected piece
        (AI-made and baked trees), or None for any other tree.

        The per-piece ramp runs along the whole piece, so on a fused tree the
        trunk moved as much as the leaves (Billy's tree, 2026-11-12: trunk 0.28
        at the base -> 0.91 at the top). Bethesda's one-piece trees keep the
        trunk almost still (0.03-0.06) and move the canopy by its distance from
        the trunk; tree_structure.tree_wind_weights reproduces that (29/255 from
        vanilla's own values against 43/255 for the ramp)."""
        try:
            from . import tree_structure as _ts
        except ImportError:
            import tree_structure as _ts
        try:
            mesh = mesh_obj.data
            verts = [tuple(c) for c in coords]
            faces = [tuple(p.vertices) for p in mesh.polygons]
            if len(faces) < 8:
                return None
            zs = [c[2] for c in verts]
            H = (max(zs) - min(zs)) or 1.0
            core = _ts.core_vertices(verts, faces, _ts.core_faces(verts, faces, H))
            if not _ts.is_fused_tree(verts, edges, core):
                return None
            mx = AnimationHelpers.WIND_PLANT_TYPES.get('TREE', (1.0, True))[0]
            w = _ts.tree_wind_weights(verts, faces, max_weight=mx, core_mask=core, edges=edges)
            if w is not None:
                mesh_obj["fo4_wind_tree_fused"] = True
            return w
        except Exception as exc:
            print(f"[AnimationHelpers] one-piece tree wind skipped: {exc}")
            return None

    # Split tree (2026-12-04, Billy's GSFungusTree11): trunk and canopy are SEPARATE meshes of one tree.
    # Each object used to get its own height ramp, so the trunk swayed up to 1.0 and the canopy started
    # from 0 where it sits on the trunk. Values from the rule wind written by hand for GSFungusTree11.
    SPLIT_TREE_TRUNK_TOP = 0.15      # trunk alpha at its top (0 at the ground)
    SPLIT_TREE_TRUNK_STILL = 0.13    # bottom fraction of the tree height that stays fully still
    SPLIT_TREE_CANOPY_MAX = 0.55     # canopy alpha at its farthest point from the trunk
    SPLIT_TREE_REACH = 0.30          # distance from the trunk (fraction of tree height) that reaches the max
    SPLIT_TREE_TOUCH = 0.03          # canopy must come this close to the trunk (fraction of tree height)

    @staticmethod
    def _split_tree_parts(mesh_obj):
        """``(trunk_obj, [canopy objs], ground_z, height)`` when mesh_obj is one part of a tree made of
        separate meshes, else None. Parts = the other mesh objects with the same parent (a NIF import puts
        every shape under the root), no UCX_ collision. Clear check, so single-mesh trees never take it:
        exactly one part reaches the ground, every other part starts well above the ground and touches it."""
        par = mesh_obj.parent
        if par is None:
            return None
        parts = [o for o in par.children if o.type == 'MESH' and len(o.data.vertices) > 0
                 and not o.name.upper().startswith(('UCX_', 'BHK'))]       # no collision objects
        if len(parts) < 2 or mesh_obj not in parts:
            return None
        pts = {o.name: [o.matrix_world @ v.co for v in o.data.vertices] for o in parts}
        zmin = {n: min(p[2] for p in P) for n, P in pts.items()}
        ground = min(zmin.values())
        top = max(max(p[2] for p in P) for P in pts.values())
        H = top - ground
        if H <= 1e-6:
            return None
        trunks = [o for o in parts if zmin[o.name] <= ground + 0.02 * H]
        if len(trunks) != 1:
            return None
        trunk = trunks[0]
        canopies = [o for o in parts if o is not trunk]
        try:
            from mathutils.kdtree import KDTree
        except ImportError:
            return None
        kd = KDTree(len(pts[trunk.name]))
        for i, p in enumerate(pts[trunk.name]):
            kd.insert(p, i)
        kd.balance()
        for o in canopies:
            if zmin[o.name] < ground + 0.20 * H:
                return None
            # solid 3D canopies only: leaf cards (many tiny loose quads) keep their own leaf-card wind
            if o.get("fo4_leaf_card") or o.get("fo4_leaf_cards"):
                return None
            if AnimationHelpers._mean_piece_size(o) < 50:
                return None
            if min(kd.find(p)[2] for p in pts[o.name]) > AnimationHelpers.SPLIT_TREE_TOUCH * H:
                return None
        return trunk, canopies, ground, H, kd, pts

    @staticmethod
    def _mean_piece_size(obj):
        """Average vertex count of the connected pieces of a mesh (leaf cards: ~4-8, solid parts: hundreds)."""
        n = len(obj.data.vertices)
        par = list(range(n))

        def f(x):
            while par[x] != x:
                par[x] = par[par[x]]
                x = par[x]
            return x
        for e in obj.data.edges:
            a, b = f(e.vertices[0]), f(e.vertices[1])
            if a != b:
                par[a] = b
        return n / max(1, len({f(i) for i in range(n)}))

    @staticmethod
    def _split_tree_trunk_weight(z, ground, H):
        AH = AnimationHelpers
        t = (z - ground - AH.SPLIT_TREE_TRUNK_STILL * H) / max(H * (1.0 - AH.SPLIT_TREE_TRUNK_STILL), 1e-6)
        t = min(max(t, 0.0), 1.0)
        return AH.SPLIT_TREE_TRUNK_TOP * t * t

    @staticmethod
    def _split_tree_wind(mesh_obj):
        """Wind for one part of a split tree (see _split_tree_parts), or None.
        Trunk: still at the ground, rising to SPLIT_TREE_TRUNK_TOP at its top. Canopy: starts at the
        trunk's own value at the nearest trunk point (so it stays attached) and rises with the distance
        from the trunk to SPLIT_TREE_CANOPY_MAX. Same numbers as the hand rule for GSFungusTree11."""
        AH = AnimationHelpers
        try:
            got = AH._split_tree_parts(mesh_obj)
        except Exception as exc:
            print(f"[AnimationHelpers] split-tree check skipped: {exc}")
            return None
        if got is None:
            return None
        trunk, canopies, ground, H, kd, pts = got
        P = pts[mesh_obj.name]
        if mesh_obj is trunk:
            w = [AH._split_tree_trunk_weight(p[2], ground, H) for p in P]
        else:
            w = []
            for p in P:
                _co, j, d = kd.find(p)
                base = AH._split_tree_trunk_weight(pts[trunk.name][j][2], ground, H)
                t = min(max(d / (AH.SPLIT_TREE_REACH * H), 0.0), 1.0) ** 1.2
                w.append(base + (AH.SPLIT_TREE_CANOPY_MAX - base) * t)
        mesh_obj["fo4_wind_split_tree"] = "trunk" if mesh_obj is trunk else "canopy"
        return w

    @staticmethod
    def generate_wind_weights(mesh_obj, group_name="Wind", axis='Z', invert=False,
                              base_anchor=0.15, per_piece=True, plant_type='AUTO',
                              reference_nif=None, use_mesh_inspector=False):
        """Generate a wind‑weight vertex group with an anchored (solid) base.

        The algorithm computes a falloff along the specified local axis
        (default Z, bottom-to-top).  The bottom ``base_anchor`` fraction of the
        plant's height is held fully anchored (near-zero weight) so the base
        stays planted in the ground and does not sway.  Above that anchor zone
        the weight ramps from 0 at the anchor line to 1.0 at the tip using a
        smoothstep ease-in, so the bend builds gradually up the plant instead of
        the whole mesh thrashing uniformly.  The result is stored in a vertex
        group named ``group_name`` (created or replaced).  The ``invert`` flag
        swaps the falloff direction (tip becomes the anchored end).

        This is intended for FO4 vegetation assets where the game uses a single
        weight channel to drive procedural wind/bending (often referred to as
        "vortex weight" in the community).  Plants can then be animated with a
        simple modifier or bone that deforms according to the weight.

        **Parameters:**
        - ``mesh_obj`` (bpy.types.Object): mesh to tag
        - ``group_name`` (str): name of the vertex group to create/update
        - ``axis`` (str): local axis to use for falloff ('X','Y','Z')
        - ``invert`` (bool): if True, highest coordinate becomes the anchored end
        - ``base_anchor`` (float): fraction (0.0-1.0) of the plant height, measured
          from the base, that stays solid/unmoving.  Default 0.15 keeps the
          bottom 15% planted.  Set to 0.0 for the old pure-gradient behaviour.

        **Returns:** ``(success: bool, message: str)``
        """
        if mesh_obj.type != 'MESH':
            return False, "Object is not a mesh"

        # VertexGroup.add() raises RuntimeError if the object is in Edit Mode
        # (e.g. the user just ran Merge by Distance and re-ran wind generation
        # without leaving Edit Mode first) -- bail out to Object Mode first.
        if bpy.context.object == mesh_obj and bpy.context.mode == 'EDIT_MESH':
            bpy.ops.object.mode_set(mode='OBJECT')

        mesh = mesh_obj.data
        detected = None
        case_note = ""
        if use_mesh_inspector:
            from .plant_wind import (BY_PART_NOTE, by_part_weights, classify_wind, geometry_weights,
                                     wants_by_part)

            by_part = wants_by_part(mesh_obj, plant_type)      # new case 2026-12-27
            if plant_type == 'PARTS':
                plant_type = 'AUTO'
            detected = classify_wind(mesh_obj, plant_type, axis, invert, reference_nif)
        mesh_obj.pop("fo4_wind_geometry_case", None)

        # ensure vertex group exists
        vg = mesh_obj.vertex_groups.get(group_name)
        if vg is None:
            vg = mesh_obj.vertex_groups.new(name=group_name)

        # figure out axis index
        idx = {'X': 0, 'Y': 1, 'Z': 2}.get(axis.upper(), 2)

        # clamp the anchor fraction into a sane range
        base_anchor = min(max(base_anchor, 0.0), 0.95)

        # gather coordinates in object space
        coords = [(mesh_obj.matrix_world @ v.co) for v in mesh.vertices]
        values = [c[idx] for c in coords]
        minv = min(values) if values else 0.0
        maxv = max(values) if values else 0.0
        diff = maxv - minv

        if detected is not None:
            current_type = plant_type if plant_type and plant_type != 'AUTO' else \
                AnimationHelpers.detect_wind_plant_type(mesh_obj)
            # Keep the established cloth and separate trunk/canopy wind cases.
            split_tree = per_piece and current_type == 'TREE' and AnimationHelpers._split_tree_parts(mesh_obj)
            part_weights = by_part_weights(detected, coords, base_anchor) if by_part else None
            if part_weights is not None or (current_type not in AnimationHelpers.WIND_CLOTH_TYPES and not split_tree):
                new_weights, case_note = ((part_weights, BY_PART_NOTE) if part_weights is not None
                                          else geometry_weights(detected, coords, base_anchor))
                if new_weights is not None:
                    mesh_obj["fo4_wind_geometry_case"] = detected.body_type.value
                    mesh_obj["fo4_wind_type"] = current_type
                    mesh_obj["fo4_wind_reference_note"] = ""
                    for i, weight in enumerate(new_weights):
                        vg.add([i], float(weight), 'REPLACE')
                    return True, case_note
            if not case_note:
                case_note = f"Detected: {detected.body_type.value} — existing wind profile"

        if abs(diff) < 1e-6:
            # degenerate case: all verts together, give them full weight
            for i in range(len(mesh.vertices)):
                vg.add([i], 1.0, 'REPLACE')
        else:
            # Height (0..1) of the anchor line above the base.  Below this the
            # plant is solid; above it, weight ramps 0 -> 1 up to the tip.
            span = 1.0 - base_anchor  # normalized height of the moving region
            weights = []
            raw_heights = []
            wtype = plant_type if plant_type and plant_type != 'AUTO' else \
                AnimationHelpers.detect_wind_plant_type(mesh_obj)
            mesh_obj["fo4_wind_type"] = wtype
            for i, val in enumerate(values):
                # normalized position along the axis, 0 = base, 1 = tip
                pos = (val - minv) / diff
                if invert:
                    pos = 1.0 - pos

                if pos <= base_anchor or span < 1e-6:
                    # inside the solid base zone -> anchored
                    w = 0.0
                else:
                    # remap the moving region to 0..1, then smoothstep ease-in
                    t = (pos - base_anchor) / span
                    w = t * t * (3.0 - 2.0 * t)
                weights.append(w)
                raw_heights.append(pos)

            _edges = [tuple(e.vertices) for e in mesh.edges]
            _tree_w = None
            if per_piece and wtype == 'TREE' and wtype not in AnimationHelpers.WIND_CLOTH_TYPES:
                _tree_w = AnimationHelpers._fused_tree_wind(mesh_obj, coords, _edges)
                if _tree_w is None:
                    # new case 2026-12-04: trunk and canopy are separate meshes (GSFungusTree11)
                    _tree_w = AnimationHelpers._split_tree_wind(mesh_obj)
            if wtype in AnimationHelpers.WIND_CLOTH_TYPES:
                _mx, _mode = AnimationHelpers.WIND_CLOTH_TYPES[wtype]
                _pg = mesh_obj.vertex_groups.get(AnimationHelpers.WIND_PIN_GROUP)
                _pinned = [False] * len(mesh.vertices)
                if _pg is not None:
                    for v in mesh.vertices:
                        for g in v.groups:
                            if g.group == _pg.index and g.weight > 0.5:
                                _pinned[v.index] = True
                weights = AnimationHelpers._wind_weights_cloth(
                    coords, _edges, _pinned, mode=_mode, max_weight=_mx)
            elif _tree_w is not None:
                # Trunk and leaves are one piece: painted by distance from the
                # trunk like Bethesda's one-piece trees (see tree_structure).
                weights = _tree_w
            elif per_piece:
                _mx, _anchor_low = AnimationHelpers.WIND_PLANT_TYPES.get(wtype, (1.0, False))
                try:
                    weights = AnimationHelpers._wind_weights_per_piece(
                        coords, _edges, weights, axis_idx=idx, invert=invert,
                        max_weight=_mx, anchor_low=_anchor_low, raw_height=raw_heights,
                        profile=AnimationHelpers.WIND_PROFILE.get(wtype, 'ramp'),
                        curve=AnimationHelpers.WIND_CURVE.get(wtype, 1.0))
                except Exception as _pp_exc:
                    print(f"[AnimationHelpers] per-piece wind weights failed, "
                          f"using the height gradient: {_pp_exc}")

            # Keep Bethesda's own wind on every vertex that is still the
            # original mesh's (retextures, added leaf cards, trimmed copies).
            ref_note = ""
            if reference_nif:
                kept, ref_note = AnimationHelpers._reference_wind_alpha(
                    coords, reference_nif)
                if kept:
                    weights = list(weights)
                    for i, a in kept.items():
                        weights[i] = a
                    mesh_obj["fo4_wind_reference"] = str(reference_nif)
            mesh_obj["fo4_wind_reference_note"] = ref_note

            for i, w in enumerate(weights):
                # Floor at 0.001: pure 0.0 weight is treated as "unweighted"
                # by PyNifly's exporter and causes a hard error.  0.001 is
                # imperceptibly small and won't cause visible root-sway.
                vg.add([i], max(0.001, w), 'REPLACE')

        note = mesh_obj.get("fo4_wind_reference_note", "")
        return True, (
            f"Wind weights ('{group_name}') generated "
            f"(base {int(base_anchor * 100)}% anchored)" + (f"; {note}" if note else "")
            + (f" | {case_note}" if case_note else "")
        )

    @staticmethod
    def _reference_wind_alpha(coords, ref_path, tol_frac=0.002):
        """Vertex alpha from the original NIF for every vertex that is still
        where the original had one: ``({vertex index: alpha 0..1}, note)``.

        Why: FO4's wind shader times each vertex's sway with
        ``(1 + k * alpha) * (a number from the object's world position)``
        (Shaders011.fxp, disassembled 2026-11-10), so even small alpha
        differences along a thick vine make its parts swing out of step and
        it stretches and squashes. Bethesda's hand painting avoids that on
        its own meshes (Briar_BushM01: the lower half or more of each thick
        vine exactly 0); rules only get close (GS_BushM01, 2026-11-10). So a
        mesh built from a vanilla one keeps the vanilla values; only new
        geometry is painted by the rules.

        The reference is matched in position after trying a few alignments
        (as is, bounding-box corner, bounding-box centre; scale 1, the
        reference's own size, and Blender-metre sizes), keeping the one that
        matches the most vertices.
        """
        import os
        import numpy as _np
        if not ref_path or not os.path.isfile(ref_path):
            return {}, f"reference NIF not found: {ref_path}"
        try:
            from io_scene_nifly.pyn import pynifly as _pyn
            nif = _pyn.NifFile(str(ref_path))
        except Exception as exc:
            return {}, f"could not read the reference NIF ({exc})"
        RP, RA = [], []
        for sh in nif.shapes:
            try:
                cols = sh.colors
                if not cols:
                    continue
                v = _np.asarray(sh.verts, dtype=float)
                t = sh.transform
                rot = _np.asarray([list(r) for r in t.rotation], dtype=float) \
                    if hasattr(t, "rotation") else _np.eye(3)
                v = (v * float(getattr(t, "scale", 1.0))) @ rot.T + \
                    _np.asarray(list(t.translation), dtype=float)
                RP.append(v)
                RA.append(_np.asarray([c[3] for c in cols], dtype=float))
            except Exception as exc:
                print(f"[AnimationHelpers] reference shape skipped: {exc}")
        if not RP:
            return {}, "the reference NIF has no shapes with vertex colours (no wind to copy)"
        RP = _np.vstack(RP); RA = _np.concatenate(RA)
        P = _np.asarray([tuple(c) for c in coords], dtype=float)
        if len(P) == 0:
            return {}, ""
        rmin, rmax = RP.min(0), RP.max(0)
        pmin, pmax = P.min(0), P.max(0)
        tol = tol_frac * float(_np.linalg.norm(rmax - rmin) or 1.0)
        try:
            from scipy.spatial import cKDTree as _KD
            tree = _KD(RP)

            def nearest(Q):
                return tree.query(Q)
        except Exception:
            def nearest(Q):
                d = _np.empty(len(Q)); ix = _np.empty(len(Q), dtype=int)
                for k in range(0, len(Q), 256):
                    dd = _np.linalg.norm(Q[k:k + 256, None, :] - RP[None, :, :], axis=2)
                    ix[k:k + 256] = dd.argmin(1); d[k:k + 256] = dd.min(1)
                return d, ix
        ext_r = float(_np.max(rmax - rmin) or 1.0)
        ext_p = float(_np.max(pmax - pmin) or 1.0)
        best = (0, None, None)
        for s in {1.0, ext_r / ext_p, 100.0, 70.0, 10.0}:
            Q0 = P * s
            qmin, qmax = Q0.min(0), Q0.max(0)
            for off in (_np.zeros(3), rmin - qmin, (rmin + rmax) / 2 - (qmin + qmax) / 2):
                d, ix = nearest(Q0 + off)
                hit = int((d < tol).sum())
                if hit > best[0]:
                    best = (hit, d, ix)
        hit, d, ix = best
        if hit < max(4, 0.2 * min(len(P), len(RP))):
            return {}, ("no match with the reference NIF (fewer than 20% of the vertices "
                        "line up), painted by the rules instead")
        kept = {int(i): float(RA[ix[i]]) for i in _np.nonzero(d < tol)[0]}
        return kept, (f"kept the original wind on {len(kept)} of {len(P)} vertices from "
                      f"{os.path.basename(ref_path)}, painted the other {len(P) - len(kept)}")

    @staticmethod
    def wind_enabled(obj) -> bool:
        """True only when wind was actually applied to *obj*: a "Wind" vertex
        group AND a material whose BGSM tree flag is on, and not marked
        "no wind". The tree flag is what makes FO4 run the wind shader;
        a Wind group alone used to turn every exported plant into a
        BSLeafAnimNode wind mesh with no tree shader to match."""
        if obj is None or getattr(obj, "type", "") != 'MESH':
            return False
        if obj.get("fo4_no_wind"):
            return False
        if not obj.vertex_groups.get("Wind"):
            return False
        return any(s.material is not None and bool(s.material.get("fo4_bgsm_tree"))
                   for s in getattr(obj, "material_slots", []))

    @staticmethod
    def set_static_wind_weight(mesh_obj, group_name="Wind"):
        """Vertex colors without wind: keep the mesh's RGB vertex colors (the
        tint they add to the texture), make vertex alpha fully solid, and
        remove everything that makes FO4 treat the mesh as wind foliage.

        Without the tree flag FO4 does not read vertex alpha as sway: it is
        transparency, the way vanilla uses it to fade lichen and decal edges.
        This used to write a near-zero "anchored" alpha (0.001, saved as 0)
        and leave the Wind group in place, so a "static" plant exported with
        alpha 0 on every vertex under a BSLeafAnimNode wind root.

        Result on export: NiNode root, Vertex Colors flag on, alpha 1.0,
        BGSM tree flag off.

        **Returns:** ``(success: bool, message: str)``
        """
        if mesh_obj.type != 'MESH':
            return False, "Object is not a mesh"

        if bpy.context.object == mesh_obj and bpy.context.mode == 'EDIT_MESH':
            bpy.ops.object.mode_set(mode='OBJECT')

        mesh = mesh_obj.data
        vg = mesh_obj.vertex_groups.get(group_name)
        if vg is not None:
            mesh_obj.vertex_groups.remove(vg)
        for key in ("fo4_wind_amplitude", "fo4_wind_period", "fo4_wind_alpha_scale"):
            if key in mesh_obj:
                del mesh_obj[key]
        mesh_obj["fo4_no_wind"] = True

        try:
            from . import bgsm_helpers as _bh_nw
        except Exception:
            _bh_nw = None
        for _slot in getattr(mesh_obj, "material_slots", []):
            if _slot.material is not None:
                _slot.material["fo4_bgsm_tree"] = False
                if _bh_nw is not None:
                    # Back to the shared material the plant used before wind.
                    _bh_nw.restore_material_after_wind(_slot.material)

        # PyNifly exports VERTEX_ALPHA's grey value as the vertex alpha when the
        # attribute exists (see apply_wind_vertex_colors), so make it solid white.
        va = mesh.color_attributes.get("VERTEX_ALPHA")
        if va is not None:
            for item in va.data:
                item.color = (1.0, 1.0, 1.0, 1.0)

        # Keep existing RGB tint; only make alpha solid. A mesh with no color
        # data gets plain white so the flag has something neutral to multiply.
        ca = mesh.color_attributes.get("Col")
        created = ca is None
        if ca is None:
            ca = mesh.color_attributes.new(name="Col", type='FLOAT_COLOR', domain='POINT')
        for item in ca.data:
            r, g, b, _a = item.color
            item.color = (1.0, 1.0, 1.0, 1.0) if created else (r, g, b, 1.0)
        mesh.update()
        # No wind: vertex alpha is transparency again, so put the preview
        # link back that applying wind took out.
        AnimationHelpers.set_vertex_alpha_preview(mesh_obj, as_transparency=True)
        what = "white vertex colors added" if created else "vertex colors kept"
        return True, f"'{mesh_obj.name}': {what}, alpha solid, no wind (exports with a normal NiNode root)"

    @staticmethod
    def apply_wind_vertex_colors(mesh_obj, group_name="Wind", attr_name="Col", alpha_scale=None):
        """Write the Wind vertex-group gradient into vertex color data.

        FO4's BSLeafAnimNode reads a per-vertex alpha value to decide how much
        each vertex sways (0 = anchored base/trunk, 1 = full sway/tips).
        Without this gradient the whole mesh sways uniformly ("breathing").

        PyNifly does **not** read this from ``attr_name``'s own alpha
        component -- confirmed in its own ``export_nif.py``
        (``ALPHA_MAP_NAME = "VERTEX_ALPHA"``, ``find_colormaps``/
        ``extract_colors``): if a color attribute named ``"VERTEX_ALPHA"``
        exists, PyNifly averages *its* R/G/B (greyscale) and uses that as the
        exported alpha, completely ignoring ``attr_name``'s alpha -- which is
        exactly what PyNifly's own NIF importer creates on import (see
        ``import_nif.py``: ``ALPHA_MAP_NAME = "VERTEX_ALPHA"``,
        ``COLOR_MAP_NAME = "Col"``, both created at ``domain='POINT'``). So
        this writes the Wind weight as greyscale RGB into ``"VERTEX_ALPHA"``
        (POINT domain, matching PyNifly's own convention exactly) -- this is
        the value that actually reaches the exported NIF for any mesh that
        already has that attribute (i.e. anything imported from an existing
        FO4 NIF). ``attr_name`` ("Col") is also written as a plain white tint
        for Blender-side preview and as the fallback PyNifly uses when
        ``"VERTEX_ALPHA"`` doesn't exist at all (freshly-authored meshes).

        If no Wind group exists the function returns False so the caller can
        run generate_wind_weights first.

        Returns ``(success, message)``.
        """
        if mesh_obj.type != 'MESH':
            return False, "Object is not a mesh"

        # Writing color_attributes data while the object is in Edit Mode
        # doesn't reliably propagate (and vertex-group reads below assume
        # Object Mode too) -- same fragility as generate_wind_weights.
        if bpy.context.object == mesh_obj and bpy.context.mode == 'EDIT_MESH':
            bpy.ops.object.mode_set(mode='OBJECT')

        vg = mesh_obj.vertex_groups.get(group_name)
        if vg is None:
            return False, f"No '{group_name}' vertex group — run Apply Vegetation Wind first"

        mesh = mesh_obj.data

        # alpha_scale caps how far the in-game sway goes. FO4's wind speed and
        # timing are global (engine-side), so the only per-mesh control over
        # sway strength is this vertex alpha. Underwater presets (kelp, soft
        # coral) use < 1.0 so they drift gently instead of gusting like land
        # plants. Remembered on the object so re-baking keeps the same strength.
        if alpha_scale is None:
            alpha_scale = float(mesh_obj.get("fo4_wind_alpha_scale", 1.0))
        alpha_scale = max(0.0, min(1.0, float(alpha_scale)))
        mesh_obj["fo4_wind_alpha_scale"] = alpha_scale

        # Build a per-vertex weight lookup from the Wind group.
        weights = {}
        for v in mesh.vertices:
            for ge in v.groups:
                if ge.group == vg.index:
                    weights[v.index] = ge.weight * alpha_scale
                    break

        wrote_alpha_map = False
        try:
            va = mesh.color_attributes.get("VERTEX_ALPHA")
            if va is None:
                va = mesh.color_attributes.new(
                    name="VERTEX_ALPHA", type='FLOAT_COLOR', domain='POINT'
                )
            if mesh_obj.get("fo4_wind_geometry_case") and va.domain == 'CORNER':
                for loop in mesh.loops:
                    w = weights.get(loop.vertex_index, 0.0)
                    va.data[loop.index].color = (w, w, w, 1.0)
            else:
                for vi in range(len(mesh.vertices)):
                    w = weights.get(vi, 0.0)
                    va.data[vi].color = (w, w, w, 1.0)
            wrote_alpha_map = True
        except Exception as exc:
            print(f"[AnimationHelpers] Could not write 'VERTEX_ALPHA': {exc}")

        # Update attr_name ("Col")'s alpha = wind weight, kept for Blender-side
        # preview and as PyNifly's fallback when VERTEX_ALPHA is absent
        # entirely.
        #
        # IMPORTANT: "Col" is not always a blank wind-authoring channel -- on
        # a mesh that already carries real per-vertex diffuse tinting (e.g. a
        # stock/imported FO4 asset whose pink/green/etc. coloring comes from
        # baked vertex colors, not the diffuse texture alone), "Col" already
        # holds that RGB data. Earlier this function unconditionally stamped
        # (1.0, 1.0, 1.0) into every vertex's RGB here, silently erasing any
        # pre-existing tint and turning such a mesh solid white the moment
        # Static/No-Wind was applied. Only write a fresh white RGB when the
        # attribute is being created for the first time (a genuinely blank,
        # freshly-authored mesh with no color data at all); otherwise leave
        # each vertex's existing RGB untouched and only overwrite alpha.
        try:
            ca = mesh.color_attributes.get(attr_name)
            is_new_attr = ca is None
            if ca is None:
                ca = mesh.color_attributes.new(
                    name=attr_name, type='FLOAT_COLOR', domain='POINT'
                )
            if ca.domain == 'POINT':
                for vi in range(len(mesh.vertices)):
                    w = weights.get(vi, 0.0)
                    if is_new_attr:
                        ca.data[vi].color = (1.0, 1.0, 1.0, w)
                    else:
                        r, g, b, _old_a = ca.data[vi].color
                        ca.data[vi].color = (r, g, b, w)
            else:
                for poly in mesh.polygons:
                    for li in poly.loop_indices:
                        vi = mesh.loops[li].vertex_index
                        w = weights.get(vi, 0.0)
                        if is_new_attr:
                            ca.data[li].color = (1.0, 1.0, 1.0, w)
                        else:
                            r, g, b, _old_a = ca.data[li].color
                            ca.data[li].color = (r, g, b, w)
        except Exception as exc:
            if not wrote_alpha_map:
                return False, f"Could not write vertex colors: {exc}"

        mesh.update()
        # The sway values now sit in vertex alpha. Blender's material preview
        # (PyNifly's AlphaProperty node) still reads them as transparency, so
        # every part swaying less than the alpha cutoff vanished from the
        # viewport the moment Wind was applied (a fungus plant, 2026-11-11).
        AnimationHelpers.set_vertex_alpha_preview(mesh_obj, as_transparency=False)
        if wrote_alpha_map:
            return True, "Wind vertex colors written to 'VERTEX_ALPHA' (PyNifly's alpha channel) + 'Col'"
        return True, f"Wind vertex colors written to '{attr_name}' (alpha = Wind weight)"

    _VA_UNLINK_KEY = "fo4_wind_vertex_alpha_unlinked"

    @staticmethod
    def set_vertex_alpha_preview(mesh_obj, as_transparency: bool) -> int:
        """Wire vertex alpha into the Blender material preview as transparency
        (no wind) or take it out (wind: vertex alpha is sway).

        PyNifly does the same on import for tree materials ("it must NOT be
        wired into the shader as alpha -- that would make the trunk
        invisible", nif/shader_io.py). Only the preview changes: PyNifly's
        export takes vertex alpha from the mesh's VERTEX_ALPHA attribute, not
        from this link. Returns the number of links changed.
        """
        import json as _json
        changed = 0
        for slot in getattr(mesh_obj, "material_slots", []):
            mat = slot.material
            if mat is None or not getattr(mat, "use_nodes", False) or mat.node_tree is None:
                continue
            nt = mat.node_tree
            try:
                if not as_transparency:
                    saved = _json.loads(mat.get(AnimationHelpers._VA_UNLINK_KEY, "[]") or "[]")
                    for node in nt.nodes:
                        sock = node.inputs.get("Vertex Alpha") if hasattr(node, "inputs") else None
                        if sock is None or not sock.is_linked:
                            continue
                        for link in list(sock.links):
                            saved.append([link.from_node.name, link.from_socket.name, node.name])
                            nt.links.remove(link)
                            changed += 1
                    if saved:
                        mat[AnimationHelpers._VA_UNLINK_KEY] = _json.dumps(saved)
                else:
                    saved = _json.loads(mat.get(AnimationHelpers._VA_UNLINK_KEY, "[]") or "[]")
                    for from_name, from_sock, to_name in saved:
                        fn, tn = nt.nodes.get(from_name), nt.nodes.get(to_name)
                        if fn is None or tn is None or from_sock not in fn.outputs:
                            continue
                        to_sock = tn.inputs.get("Vertex Alpha")
                        if to_sock is not None and not to_sock.is_linked:
                            nt.links.new(fn.outputs[from_sock], to_sock)
                            changed += 1
                    if AnimationHelpers._VA_UNLINK_KEY in mat:
                        del mat[AnimationHelpers._VA_UNLINK_KEY]
            except Exception as exc:
                print(f"[AnimationHelpers] vertex alpha preview not changed on '{mat.name}': {exc}")
        return changed

    @staticmethod
    def apply_vegetation_wind(mesh_obj, amplitude: float = 0.2, period: float = 60.0,
                              alpha_scale: float = 1.0, plant_type: str = 'AUTO',
                              reference_nif=None):
        """Set up FO4 vegetation wind using vertex groups and vertex color alpha.

        FO4 vegetation wind is procedural in-engine.  The BSLeafAnimNode reads
        the vertex color alpha channel per-vertex (0=anchored, 1=full sway).
        This method generates both the Wind vertex group (for Blender preview)
        and the vertex color alpha gradient (for the in-game engine).

        Steps:
        1. Apply transforms / fix origin so the mesh can't "breathe" on export.
        2. Generate a Z-axis gradient on the ``Wind`` vertex group.
        3. Mirror that gradient into vertex color alpha (white RGB, alpha=weight).
        4. Tag the object as VEGETATION for export.

        Returns ``(success, message)``.
        """
        if mesh_obj.type != 'MESH':
            return False, "Object is not a mesh"

        # Pre-flight: apply transforms / fix origin so the mesh can't "breathe".
        ready, fixes, remaining = AnimationHelpers.ensure_wind_ready(mesh_obj, auto_fix=True)
        fix_note = f" [prep: {', '.join(fixes)}]" if fixes else ""

        ok, msg = AnimationHelpers.generate_wind_weights(mesh_obj, group_name="Wind",
                                                         plant_type=plant_type,
                                                         reference_nif=reference_nif, use_mesh_inspector=True)
        if not ok:
            return False, msg

        # Mirror the wind weights into vertex color alpha so FO4's BSLeafAnimNode
        # can read the per-vertex sway amount in-engine.
        vc_ok, vc_msg = AnimationHelpers.apply_wind_vertex_colors(mesh_obj, alpha_scale=alpha_scale)
        if not vc_ok and mesh_obj.get("fo4_wind_geometry_case"):
            return False, vc_msg
        vc_note = f" | {vc_msg}" if not vc_ok else ""

        mesh_obj["fo4_object_type"]    = "VEGETATION"
        if "fo4_no_wind" in mesh_obj:
            del mesh_obj["fo4_no_wind"]
        mesh_obj["fo4_wind_amplitude"] = amplitude
        mesh_obj["fo4_wind_period"]    = period

        # FO4 only runs the wind vertex shader when the material's BGSM has the
        # Tree flag set -- vertex alpha + BSLeafAnimNode alone don't sway.
        # Vanilla animated foliage confirms it: KelpAnim01.nif / Seaweed01_Tree.nif
        # use kelp.BGSM / Seaweed01_Tree.BGSM with tree=True (27 of the 74 vanilla
        # Landscape\Plants materials are tree=True, all of them swaying plants).
        # blender_mat_to_bgsm reads this custom property into BGSMData.tree.
        for _slot in getattr(mesh_obj, "material_slots", []):
            if _slot.material is not None:
                _slot.material["fo4_bgsm_tree"] = True

        return True, (
            f"Vegetation wind applied to '{mesh_obj.name}' "
            f"(vertex group + vertex color alpha gradient){fix_note}{vc_note}"
            + (f" | {msg}" if "Detected:" in msg else "")
            + (f" -- {mesh_obj.get('fo4_wind_reference_note')}"
               if mesh_obj.get("fo4_wind_reference_note") else "")
        )

    @staticmethod
    def apply_wind_animation(mesh_obj, amplitude: float = 0.2, period: float = 60.0, axis: str = 'X'):
        """Create a minimal armature and add a wind‑bone animation.

        - generates wind weights if missing
        - parents mesh to a new (or existing) armature with a "Wind" bone
        - creates an action with a noise‑modulated rotation on that bone
        - adjusts scene frame range to match ``period``

        ``amplitude`` controls the rotation strength (radians), ``period`` the
        length of the animation loop, and ``axis`` selects rotation axis.
        """
        if mesh_obj.type != 'MESH':
            return False, "Object is not a mesh"

        # Pre-flight: apply transforms / fix origin BEFORE building the wind
        # bone.  Skipping this on a mesh with unapplied (non-uniform) scale is
        # what makes the plant "breathe"/inflate instead of sway.
        AnimationHelpers.ensure_wind_ready(mesh_obj, auto_fix=True)

        # ensure weight channel exists
        ok, weights_msg = AnimationHelpers.generate_wind_weights(mesh_obj, use_mesh_inspector=True)
        if not ok:
            return False, weights_msg
        geometry_case = mesh_obj.get("fo4_wind_geometry_case")
        solid = geometry_case == "SOLID_3D"
        mesh_world = mesh_obj.matrix_world.copy() if geometry_case else None

        arm_obj = None
        # look for existing armature modifier with Wind bone
        for mod in mesh_obj.modifiers:
            if mod.type == 'ARMATURE' and mod.object and mod.object.type == 'ARMATURE':
                if "Wind" in mod.object.data.bones:
                    arm_obj = mod.object
                    break
        if arm_obj is None and mesh_obj.parent and mesh_obj.parent.type == 'ARMATURE':
            if "Wind" in mesh_obj.parent.data.bones:
                arm_obj = mesh_obj.parent

        # create new armature if needed
        if arm_obj is None:
            arm = bpy.data.armatures.new(mesh_obj.name + "_WindArm")
            arm_obj = bpy.data.objects.new(mesh_obj.name + "_WindArmObj", arm)
            bpy.context.collection.objects.link(arm_obj)
            bpy.context.view_layer.objects.active = arm_obj
            bpy.ops.object.mode_set(mode='EDIT')
            bone = arm.edit_bones.new("Wind")
            pivot = mesh_world.translation if mesh_world is not None else mesh_obj.location
            bone.head = pivot
            bone.tail = pivot + Vector((0.0, 0.0, 0.1))
            bpy.ops.object.mode_set(mode='OBJECT')
            mesh_obj.parent = arm_obj
            wm = mesh_obj.modifiers.new(name="WindArmature", type='ARMATURE')
            wm.object = arm_obj
        else:
            mesh_obj.parent = arm_obj
            if not any(m.type == 'ARMATURE' and m.object == arm_obj for m in mesh_obj.modifiers):
                wm = mesh_obj.modifiers.new(name="WindArmature", type='ARMATURE')
                wm.object = arm_obj
            if "Wind" not in arm_obj.data.bones:
                return False, "Existing armature lacks a 'Wind' bone"

        if mesh_world is not None:
            mesh_obj.matrix_world = mesh_world
        if geometry_case or arm_obj.get("fo4_wind_case_preview"):
            # Blender normalizes a single bone's nonzero deform weights.
            # The modifier mask restores their amplitude as an actual
            # per-vertex influence in the geometry-based preview.
            for modifier in mesh_obj.modifiers:
                if modifier.type == 'ARMATURE' and modifier.object == arm_obj:
                    modifier.vertex_group = "Wind" if geometry_case else ""

        # create/assign action
        if not arm_obj.animation_data:
            arm_obj.animation_data_create()
        action = bpy.data.actions.new(name=mesh_obj.name + "_WindAnim")
        # Use the compat helper so Blender 4.4+ slot assignment is handled
        # and Blender 5.0's layered action system is used correctly.
        _assign_action_to_id(arm_obj.animation_data, action)
        idx = {'X':0,'Y':1,'Z':2}.get(axis.upper(),0)
        data_path = 'pose.bones["Wind"].rotation_euler'
        if solid:
            # A horizontal translation at each height keeps each section's
            # diameter fixed. Blending a rotation with rest pose shrinks it.
            bone = arm_obj.pose.bones["Wind"]
            bone.rotation_euler = (0, 0, 0)
            idx = 2 if axis.upper() == 'Y' else 0
            points_z = [(mesh_obj.matrix_world @ v.co).z for v in mesh_obj.data.vertices]
            amplitude *= .20 * (max(points_z) - min(points_z))
            data_path = 'pose.bones["Wind"].location'
        elif arm_obj.get("fo4_wind_translation_preview"):
            arm_obj.pose.bones["Wind"].location = (0, 0, 0)
        if geometry_case == "SOLID_WITH_CARDS":
            arm_obj.pose.bones["Wind"].rotation_mode = 'XYZ'
            amplitude = max(-.045, min(.045, amplitude))
        arm_obj["fo4_wind_translation_preview"] = solid
        arm_obj["fo4_wind_case_preview"] = bool(geometry_case)
        # _get_action_fcurves() returns the right container on all Blender
        # versions: flat action.fcurves (< 4.4) or the layered-strip fcurves
        # (≥ 4.4 / 5.0) where action.fcurves no longer exists.
        fcurves = _get_action_fcurves(action)

        # PyNifly _parse_transform_curves requires all three euler axes to exist
        # (eu[0/1/2]).  It also requires BEZIER keyframes with non-degenerate
        # handles: LINEAR → NotImplementedError; flat BEZIER with auto-handles
        # → ZeroDivisionError in _key_blender_to_nif when handle.x == co.x.
        #
        # Primary axis: sine-wave keyframes (no NOISE modifier — PyNifly reads
        # raw keyframe data and ignores fcurve modifiers entirely).
        # Filler axes: flat BEZIER with explicit FREE handles that are offset
        # from the keyframe X so _key_blender_to_nif never divides by zero.
        for axis_idx in range(3):
            fc = fcurves.new(data_path=data_path, index=axis_idx)
            if axis_idx == idx:
                # Sine-wave: 5 points per 60-frame cycle (0, +A, 0, -A, 0)
                n_cyc = max(1, round(period / 60))
                cyc_len = period / n_cyc
                kf_data = []
                for c in range(n_cyc):
                    base = c * cyc_len
                    kf_data += [(base, 0.0), (base + cyc_len / 4, amplitude),
                                (base + cyc_len / 2, 0.0),
                                (base + 3 * cyc_len / 4, -amplitude)]
                kf_data.append((period, 0.0))

                fc.keyframe_points.add(count=len(kf_data))
                for i, (t, v) in enumerate(kf_data):
                    kp = fc.keyframe_points[i]
                    kp.co = (t, v)
                    kp.interpolation = 'BEZIER'
                fc.update()
                # VECTOR handles on end keyframes: Blender computes them toward
                # the neighbour so handle.x ≠ co.x → no ZeroDivisionError.
                fc.keyframe_points[0].handle_left_type   = 'VECTOR'
                fc.keyframe_points[-1].handle_right_type = 'VECTOR'
                fc.update()
                fcurve = fc
            else:
                # Filler axes: BEZIER with FREE handles explicitly offset so
                # handle.x ≠ co.x on both keyframes.
                fc.keyframe_points.add(count=2)
                kp0, kp1 = fc.keyframe_points[0], fc.keyframe_points[1]
                kp0.co = (0.0, 0.0)
                kp1.co = (period, 0.0)
                kp0.interpolation = kp1.interpolation = 'BEZIER'
                third = period / 3
                kp0.handle_left_type  = kp0.handle_right_type = 'FREE'
                kp0.handle_left   = (-third, 0.0)
                kp0.handle_right  = ( third, 0.0)
                kp1.handle_left_type  = kp1.handle_right_type = 'FREE'
                kp1.handle_left   = (period - third, 0.0)
                kp1.handle_right  = (period + third, 0.0)
        scene = bpy.context.scene
        scene.frame_start = 0
        scene.frame_end = int(period)
        # Tag the mesh as VEGETATION so detect_fo4_object_class() in
        # export_helpers does not mis-classify it as CREATURE because of the
        # Wind armature.  The armature itself is for authoring / preview only
        # and will NOT be exported — the NIF exporter reads the Wind vertex
        # group weights directly.
        mesh_obj["fo4_object_type"] = "VEGETATION"
        return True, "Wind animation armature created" + (f" | {weights_msg}" if "Detected:" in weights_msg else "")

    @staticmethod
    def start_wind_preview(speed: float = 0.05, axis: str = 'X'):
        """Begin a simple live rotation of any Wind bones on frame change.

        This gives instant feedback without playing the timeline. Call
        ``stop_wind_preview()`` to remove the handler.
        """
        global _wind_preview_handler
        if _wind_preview_handler is not None:
            return False, "Preview already running"
        def _handler(scene):
            import math
            for obj in scene.objects:
                if (obj.type == 'ARMATURE' and 'Wind' in obj.pose.bones
                        and not obj.get("fo4_wind_case_preview")):
                    bone = obj.pose.bones['Wind']
                    idx = {'X':0,'Y':1,'Z':2}.get(axis.upper(),0)
                    # Bounded oscillation.  The old code did '+= speed' every
                    # frame, so the rotation accumulated without limit and wound
                    # the weighted mesh into shards.  Set an absolute, small sway
                    # derived from the current frame instead (never accumulates).
                    bone.rotation_euler[idx] = math.sin(scene.frame_current * speed) * 0.12
        _handler._mossy_wind_preview = True
        bpy.app.handlers.frame_change_post.append(_handler)
        _wind_preview_handler = _handler
        return True, "Wind preview started"

    @staticmethod
    def stop_wind_preview():
        """Stop the live wind preview handler."""
        global _wind_preview_handler
        if _wind_preview_handler and _wind_preview_handler in bpy.app.handlers.frame_change_post:
            bpy.app.handlers.frame_change_post.remove(_wind_preview_handler)
            _wind_preview_handler = None
            return True, "Wind preview stopped"
        return False, "No wind preview running"

    @staticmethod
    def weld_wind_seams(mesh_obj, epsilon=0.001):
        """Weld only the specific unwelded near-duplicate vertex pairs
        `_find_unwelded_near_duplicates` finds -- NOT a blanket "select all,
        Merge by Distance" over the whole mesh.

        A whole-mesh merge is risky on dense foliage: it can weld unrelated
        close-together vertices that were never meant to be joined (e.g.
        opposite sides of a thin leaf blade thinner than the merge
        threshold), collapsing them into degenerate slivers -- confirmed
        live: this produced worse smeared/stretched texture artifacts, not a
        fix. Restricting the merge to just the flagged vertex indices (via
        `bmesh.ops.remove_doubles(..., verts=[...])`) can't touch anything
        outside that set.

        Returns ``(welded_pair_count: int, message: str)``.
        """
        import bmesh as _bmesh

        if mesh_obj.type != 'MESH':
            return 0, "Object is not a mesh"
        if bpy.context.object == mesh_obj and bpy.context.mode == 'EDIT_MESH':
            bpy.ops.object.mode_set(mode='OBJECT')

        pairs = _find_unwelded_near_duplicates(mesh_obj, epsilon)
        if not pairs:
            return 0, "No unwelded near-duplicate vertices found"

        flagged_indices = sorted({i for pair in pairs for i in pair})

        me = mesh_obj.data
        bm = _bmesh.new()
        bm.from_mesh(me)
        bm.verts.ensure_lookup_table()
        target_verts = [bm.verts[i] for i in flagged_indices]
        before_count = len(bm.verts)
        _bmesh.ops.remove_doubles(bm, verts=target_verts, dist=epsilon)
        merged = before_count - len(bm.verts)
        bm.to_mesh(me)
        bm.free()
        me.update()

        return merged, f"Welded {merged} vertex(es) at {len(pairs)} flagged seam pair(s)"

    @staticmethod
    def test_wind_deformation(mesh_obj, test_angle_deg: float = 15.0, stretch_threshold: float = 0.3):
        """Physically test that *mesh_obj*'s wind setup won't visibly tear.

        Poses the mesh's Wind bone (creating a temporary one if none exists),
        evaluates the deformed mesh, and flags any edge whose length changes
        by more than *stretch_threshold* (30% by default) under the bend --
        the direct symptom of a piece visually separating from the rest of
        the mesh in-game because part of it has stale/missing wind weights
        relative to its neighbours (e.g. new geometry joined on after the
        original wind setup, see scan_wind_readiness's coverage/staleness
        checks for the same root cause detected without a simulation).

        Non-destructive: any temporary armature/modifier created for the
        test is removed afterward, and the Wind bone's pose is restored.

        Returns ``(passed: bool, issues: list[str], flagged_vertex_indices: set[int])``.
        On failure, the flagged vertices are also written into a
        "WindTestFailures" vertex group so they can be selected/inspected in
        Weight Paint mode.
        """
        import math

        if mesh_obj.type != 'MESH':
            return False, ["Object is not a mesh"], set()

        _ready, issues, _info = AnimationHelpers.scan_wind_readiness(mesh_obj)
        issues = list(issues)

        me = mesh_obj.data
        if not me.vertices or not me.edges:
            return (len(issues) == 0), issues, set()

        original_positions = [mesh_obj.matrix_world @ v.co for v in me.vertices]

        # Find the armature already deforming this mesh via a "Wind" bone.
        arm_obj = None
        for mod in mesh_obj.modifiers:
            if mod.type == 'ARMATURE' and mod.object and mod.object.type == 'ARMATURE':
                if "Wind" in mod.object.data.bones:
                    arm_obj = mod.object
                    break
        if arm_obj is None and mesh_obj.parent and mesh_obj.parent.type == 'ARMATURE':
            if "Wind" in mesh_obj.parent.data.bones:
                arm_obj = mesh_obj.parent

        created_temp_rig = False
        prev_parent = mesh_obj.parent
        temp_mod_name = None

        if arm_obj is None:
            # No wind rig yet -- build a temporary one purely for this test
            # (same construction as apply_wind_animation's bone creation).
            arm = bpy.data.armatures.new("_WindTest_Arm")
            arm_obj = bpy.data.objects.new("_WindTest_ArmObj", arm)
            bpy.context.collection.objects.link(arm_obj)
            bpy.context.view_layer.objects.active = arm_obj
            bpy.ops.object.mode_set(mode='EDIT')
            bone = arm.edit_bones.new("Wind")
            # 2026-12-14: this copy referenced 'mesh_world', which only exists in apply_wind (NameError found by the
            # every-button test). World location of the mesh, as apply_wind uses.
            pivot = mesh_obj.matrix_world.translation.copy()
            bone.head = pivot
            bone.tail = pivot + Vector((0.0, 0.0, 0.1))
            bpy.ops.object.mode_set(mode='OBJECT')
            mesh_obj.parent = arm_obj
            wm = mesh_obj.modifiers.new(name="_WindTestArmature", type='ARMATURE')
            wm.object = arm_obj
            temp_mod_name = wm.name
            created_temp_rig = True

        pose_bone = arm_obj.pose.bones.get("Wind") if arm_obj.pose else None
        if pose_bone is None:
            issues.append("Wind armature has no 'Wind' pose bone")
            if created_temp_rig:
                mesh_obj.modifiers.remove(mesh_obj.modifiers[temp_mod_name])
                mesh_obj.parent = prev_parent
                bpy.data.objects.remove(arm_obj, do_unlink=True)
            return False, issues, set()

        prev_rotation = pose_bone.rotation_euler.copy()
        pose_bone.rotation_euler = (math.radians(test_angle_deg), 0.0, 0.0)

        depsgraph = bpy.context.evaluated_depsgraph_get()
        eval_obj = mesh_obj.evaluated_get(depsgraph)
        eval_mesh = eval_obj.to_mesh()
        deformed_positions = [eval_obj.matrix_world @ v.co for v in eval_mesh.vertices]
        eval_obj.to_mesh_clear()

        flagged = set()
        if len(deformed_positions) == len(original_positions):
            for e in me.edges:
                v1, v2 = e.vertices
                orig_len = (original_positions[v1] - original_positions[v2]).length
                new_len = (deformed_positions[v1] - deformed_positions[v2]).length
                if orig_len < 1e-6:
                    continue
                change = abs(new_len - orig_len) / orig_len
                if change > stretch_threshold:
                    flagged.add(v1)
                    flagged.add(v2)
        else:
            issues.append(
                "Evaluated mesh vertex count changed under deformation -- "
                "cannot compare edges"
            )

        # Restore pose, then tear down the temporary rig if one was created.
        pose_bone.rotation_euler = prev_rotation
        if created_temp_rig:
            mod = mesh_obj.modifiers.get(temp_mod_name)
            if mod:
                mesh_obj.modifiers.remove(mod)
            mesh_obj.parent = prev_parent
            bpy.data.objects.remove(arm_obj, do_unlink=True)

        if flagged:
            issues.append(
                f"{len(flagged)} vertex(es) stretch by more than "
                f"{int(stretch_threshold * 100)}% under a {test_angle_deg:.0f}° "
                "wind bend -- likely a seam between old and newly-added "
                "geometry with inconsistent wind weights"
            )
            vg = mesh_obj.vertex_groups.get("WindTestFailures")
            if vg is not None:
                mesh_obj.vertex_groups.remove(vg)
            vg = mesh_obj.vertex_groups.new(name="WindTestFailures")
            vg.add(list(flagged), 1.0, 'REPLACE')

        return (len(issues) == 0), issues, flagged

    @staticmethod
    def apply_emittance_pulse(
        obj,
        min_strength: float = 0.5,
        max_strength: float = 3.0,
        period: float = 60.0,
        noise_scale: float = 0.5,
    ):
        """Animate the Emission Strength of *obj*'s active material to create a
        realistic organic pulse (simulating the FO4 NifSkope
        ``BSLightingShaderProperty Float Controller / NiFloatInterpolator``).

        The animation uses a NOISE fcurve modifier so the brightness varies
        smoothly and irregularly – far more convincing than a sine wave.

        The Blender ``emission_strength`` value is mapped between
        ``min_strength`` (dark phase) and ``max_strength`` (bright phase).
        Keyframes are placed at frames 0 and ``period``; after export the NIF
        must have a ``BSLightingShaderPropertyFloatController`` added in
        NifSkope that targets ``EMISSIVE_MULTIPLE`` using keyframe data
        exported from this action.

        Parameters
        ----------
        obj          – mesh object whose active material will be animated
        min_strength – emission strength at the darkest pulse point (≥ 0)
        max_strength – emission strength at the brightest pulse point
        period       – animation loop length in frames (scene end is set to this)
        noise_scale  – controls how fast the noise changes; 0.3–0.8 feels organic

        Returns (success: bool, message: str)
        """
        if obj is None or obj.type != 'MESH':
            return False, "Object is not a mesh"

        # Ensure the active material exists and has nodes.
        mat = None
        if obj.data.materials:
            mat = obj.data.materials[obj.active_material_index]
        if mat is None:
            return False, "No material on the active slot"

        mat.use_nodes = True
        pbsdf = next(
            (n for n in mat.node_tree.nodes if n.type == 'BSDF_PRINCIPLED'),
            None,
        )
        if pbsdf is None:
            return False, "Material has no Principled BSDF node"

        # Ensure the material has animation data.
        if mat.animation_data is None:
            mat.animation_data_create()

        action_name = f"{mat.name}_GlowPulse"
        # Remove any existing pulse action so re-running is idempotent.
        if action_name in bpy.data.actions:
            bpy.data.actions.remove(bpy.data.actions[action_name])

        action = bpy.data.actions.new(name=action_name)
        # Use the compat helper so Blender 4.4+ slot binding works for
        # material animation data (same as armature animation data above).
        _assign_action_to_id(mat.animation_data, action)

        # Mid-point between min and max; the NOISE modifier will oscillate around it.
        mid = (min_strength + max_strength) / 2.0
        amplitude = (max_strength - min_strength) / 2.0

        # data_path for Emission Strength on the Principled BSDF node.
        node_path = f'nodes["{pbsdf.name}"].inputs["Emission Strength"].default_value'
        fcurves = _get_action_fcurves(action)
        fcurve = fcurves.new(data_path=node_path, index=0)
        fcurve.keyframe_points.add(count=2)
        fcurve.keyframe_points[0].co = (0.0, mid)
        fcurve.keyframe_points[1].co = (period, mid)
        for kp in fcurve.keyframe_points:
            kp.interpolation = 'LINEAR'

        noise_mod = fcurve.modifiers.new(type='NOISE')
        # FModifierNoise.blend_type defaults to 'REPLACE', not 'ADD' -- under
        # REPLACE the modifier discards the base 2-keyframe curve entirely
        # (both keyframes sit at `mid`) and the curve's evaluated value
        # becomes just the raw noise output scaled by `strength`, centered
        # near 0 rather than oscillating between min_strength/max_strength
        # as intended. 'ADD' makes the noise modulate on top of the base
        # curve instead.
        noise_mod.blend_type = 'ADD'
        noise_mod.strength = amplitude
        noise_mod.scale = period * noise_scale
        noise_mod.phase = 0.0
        noise_mod.depth = 2

        # Set scene frame range.
        bpy.context.scene.frame_start = 0
        bpy.context.scene.frame_end = int(period)

        # Tag the material so export scripts know this uses a pulse controller.
        mat["fo4_emittance_pulse"] = True
        mat["fo4_emittance_pulse_min"] = min_strength
        mat["fo4_emittance_pulse_max"] = max_strength
        mat["fo4_emittance_pulse_period"] = period

        return True, (
            f"Emittance pulse applied to '{mat.name}' "
            f"(min={min_strength:.1f}, max={max_strength:.1f}, period={int(period)} frames). "
            "Add a BSLightingShaderPropertyFloatController in NifSkope targeting "
            "EMISSIVE_MULTIPLE to reproduce this in-game."
        )

    @staticmethod
    def remove_emittance_pulse(obj):
        """Remove the pulsing emittance animation from *obj*'s active material.

        Clears the ``_GlowPulse`` action and resets the Emission Strength
        socket to its non-animated default value.

        Returns (success: bool, message: str)
        """
        if obj is None or obj.type != 'MESH':
            return False, "Object is not a mesh"

        mat = None
        if obj.data.materials:
            mat = obj.data.materials[obj.active_material_index]
        if mat is None:
            return False, "No material on the active slot"

        removed = False
        action_name = f"{mat.name}_GlowPulse"
        if action_name in bpy.data.actions:
            bpy.data.actions.remove(bpy.data.actions[action_name])
            removed = True

        if mat.animation_data and mat.animation_data.action is None:
            # If the removed action was the only one, clear animation data.
            pass

        # Reset Emission Strength to the stored min (non-animated state).
        pbsdf = next(
            (n for n in mat.node_tree.nodes if n.type == 'BSDF_PRINCIPLED'),
            None,
        ) if mat.use_nodes else None
        default_strength = mat.get("fo4_emittance_pulse_min", 1.0)
        if pbsdf and pbsdf.inputs.get("Emission Strength"):
            pbsdf.inputs["Emission Strength"].default_value = default_strength

        for key in ("fo4_emittance_pulse", "fo4_emittance_pulse_min",
                    "fo4_emittance_pulse_max", "fo4_emittance_pulse_period"):
            mat.pop(key, None)

        if removed:
            return True, f"Emittance pulse removed from '{mat.name}'"
        return False, f"No GlowPulse action found for '{mat.name}'"


def register():
    pass


def unregister():
    pass


def _fo4_post_process(obj, target_polys: int = 1000):
    """Placeholder — reserved for post-processing steps (decimation, cleanup).
    Not yet implemented; retained to avoid import errors from callers."""
    pass