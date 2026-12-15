"""Workflow layout: the Fallout 4 sidebar in PROCESS ORDER (Billy, 2026-12-14).

    1. Get a Mesh  ->  2. Inspect  ->  3. Clean & Reduce  ->  4. UV & Textures  ->  5. Materials & Effects
    -> 6. Collision  ->  7. Wind, Rig & Animation  ->  8. LOD  ->  9. Export & Package
    -> 10. Game Data (plugin, NPC, quest, world)  ->  Setup, Tools & Help

How it works (Simplify phase, stage 0 = layout only; see H:\\Claude Work\\2026-12-14 Add-on pro upgrade\\PLAN.md):
- New numbered STAGE panels are registered first (top level in the 'Fallout 4' tab, bl_order 1..11).
- Every existing panel is MOVED, unchanged, under the stage it belongs to: only bl_parent_id / bl_order (and
  DEFAULT_CLOSED) are set on the class before its module registers it. Its draw code, buttons and options are
  exactly as before. Nothing is deleted; a panel not listed below simply stays where it was.
- Each stage panel shows the stage's main button(s) (existing operators, drawn only if registered).
- Safety: if anything here fails, apply() is skipped and the old layout loads as before.
"""
import bpy

CATEGORY = "Fallout 4"

# (stage idname, label, bl_order, closed, main buttons [(operator idname, text, icon)], hint)
STAGES = [
    ("FO4_PT_stage_1_get_mesh", "1. Get a Mesh (Import / Generate)", 1, True,
     [("fo4.import_fo4_asset_file", "Import Mesh / NIF / Texture", 'IMPORT'),
      ("fo4.batch_import_nifs", "Batch Import NIFs...", 'DOCUMENTS'),
      ("fo4.generate_mesh_from_image_ai", "Generate 3D Mesh (AI / Image)", 'MESH_ICOSPHERE'),
      ("fo4.image_to_plane_fo4", "Image → FO4 Plane / Leaf Card", 'MESH_PLANE'),
      ("fo4.add_reference_object", "Add Scale Reference", 'EMPTY_AXIS')],
     "One front door for NIF/FBX/OBJ/GLB/SMD/Unity/Unreal import & AI mesh generation."),
    ("FO4_PT_stage_2_inspect", "2. Inspect & Check", 2, False,
     [("fo4.inspect_mesh", "Inspect & Check Mesh (All Validators)", 'VIEWZOOM'),
      ("fo4.run_scene_diagnostics", "Run Scene Diagnostics (0-100)", 'CHECKMARK'),
      ("fo4.mossy_mesh_check", "Check Mesh Rules (N-gons / Scale / UV)", 'CHECKBOX_HLT'),
      ("fo4.export_case_report", "Save Case Report", 'FILE_TICK')],
     "One front door for Mesh Inspector, Scene Diagnostics & all FO4 validators."),
    ("FO4_PT_stage_3_clean", "3. Clean, Shape & Reduce", 3, True,
     [("fo4.auto_repair_mesh", "Clean / Repair Mesh", 'TOOL_SETTINGS'),
      ("fo4.smart_decimate", "Reduce / Decimate (Smart)", 'MOD_DECIM')], "Repair, reshape and reduce the mesh."),
    ("FO4_PT_stage_4_uv_textures", "4. UV & Textures", 4, True,
     [("fo4.setup_textures", "Setup FO4 Textures", 'TEXTURE'),
      ("fo4.enhance_texture_1k", "AI Upscale / Enhance Texture", 'RENDER_RESULT')],
     "Unwrap, bake, upscale, load textures, convert to DDS."),
    ("FO4_PT_stage_5_materials", "5. Materials & Effects", 5, True,
     [("fo4.smart_material_setup", "Smart Material Setup (Std / HD / Veg / Folder)", 'MATERIAL')],
     "BGSM materials, glow, foliage alpha, game-look preview."),
    ("FO4_PT_stage_6_collision", "6. Collision", 6, True,
     [("fo4.generate_collision_mesh", "Generate Collision", 'MOD_PHYSICS'),
      ("fo4.set_collision_type", "Set Collision Type", 'PHYSICS'),
      ("fo4.validate_physics", "Validate Physics Settings", 'CHECKMARK')],
     "One front door for Convex, Exact Mesh, Multi-Piece, Compound, From LOD & Batch."),
    ("FO4_PT_stage_7_wind_anim", "7. Wind, Rig & Animation", 7, True,
     [("fo4.smart_prepare_wind_mesh", "Prepare Wind (Inspector Auto / All Modes)", 'FORCE_WIND'),
      ("fo4.auto_weight_paint", "Auto Weight Paint (Active / Batch)", 'WPAINT_HLT'),
      ("fo4.transfer_armor_weights", "Transfer FO4 Skin Weights", 'MOD_DATA_TRANSFER'),
      ("fo4.export_animation_havok2fbx", "Export Animation (FBX → HKX)", 'EXPORT')],
     "One front door for Inspector Wind (SOLID_3D / Cards), Rigging/Weights & HKX."),
    ("FO4_PT_stage_8_lod", "8. LOD", 8, True,
     [("fo4.generate_lods", "Generate FO4 LOD Meshes", 'MOD_DECIM')], "Distance meshes for the game."),
    ("FO4_PT_stage_9_export", "9. Export & Package", 9, False,
     [("fo4.validate_export", "Check Before Export", 'CHECKMARK'),
      ("fo4.export_mesh", "Export to Fallout 4 (NIF)", 'EXPORT')], "Write the NIF, batch export, package the mod."),
    ("FO4_PT_stage_10_game_data", "10. Game Data (Plugin, NPC, Quest, World)", 10, True,
     [("fo4.generate_esp", "Generate ESP / Game Data", 'FILE_SCRIPT'),
      ("fo4.generate_navmesh", "NavMesh (Generate / Validate / Decimate)", 'MOD_REMESH'),
      ("fo4.create_quest_template", "Create Quest Template", 'BOOKMARKS'),
      ("fo4.generate_papyrus_script", "Generate Papyrus Script", 'SCRIPT'),
      ("fo4.run_compatibility_check", "Run Mod Compatibility Check", 'CHECKMARK')],
     "One front door for ESP/xEdit, NavMesh, Quests, Papyrus, Cells & Settlements."),
    ("FO4_PT_stage_11_setup", "Setup, Tools & Help", 11, True,
     [], "Installers, external tools, integrations, logs, automation."),
]

# existing panel idname -> stage idname, in the order they should appear inside the stage
MOVE = [
    # 1 Get a Mesh
    ("FO4_PT_image_to_mesh_panel", "FO4_PT_stage_1_get_mesh"),
    ("FO4_PT_setup_ai_hunyuan3d", "FO4_PT_stage_1_get_mesh"),
    ("FO4_PT_setup_ai_shap_e", "FO4_PT_stage_1_get_mesh"),
    ("FO4_PT_setup_ai_point_e", "FO4_PT_stage_1_get_mesh"),
    ("FO4_PT_setup_ai_gradio", "FO4_PT_stage_1_get_mesh"),
    ("FO4_PT_game_assets_library_panel", "FO4_PT_stage_1_get_mesh"),
    ("FO4_PT_reference_objects_panel", "FO4_PT_stage_1_get_mesh"),
    # 2 Inspect
    ("FO4_PT_mossy_mesh_check", "FO4_PT_stage_2_inspect"),
    ("FO4_PT_diagnostics_panel", "FO4_PT_stage_2_inspect"),
    ("FO4_PT_scene_diagnostics_panel", "FO4_PT_stage_2_inspect"),
    ("FO4_PT_advisor_panel", "FO4_PT_stage_2_inspect"),
    # 3 Clean, Shape & Reduce
    ("FO4_PT_mesh_panel", "FO4_PT_stage_3_clean"),
    ("FO4_PT_meshlab_panel", "FO4_PT_stage_3_clean"),
    ("FO4_PT_mesh_shaper_panel", "FO4_PT_stage_3_clean"),
    ("FO4_PT_skin_builder_panel", "FO4_PT_stage_3_clean"),
    ("FO4_PT_advanced_realism_panel", "FO4_PT_stage_3_clean"),
    # 4 UV & Textures
    ("FO4_PT_uv_kit_panel", "FO4_PT_stage_4_uv_textures"),
    ("FO4_PT_texture_panel", "FO4_PT_stage_4_uv_textures"),
    ("FO4_PT_texture_generator_panel", "FO4_PT_stage_4_uv_textures"),
    ("FO4_PT_setup_ai_diffusers", "FO4_PT_stage_4_uv_textures"),
    # 5 Materials & Effects
    ("FO4_PT_material_browser_panel", "FO4_PT_stage_5_materials"),
    ("FO4_PT_glow_effects_panel", "FO4_PT_stage_5_materials"),
    ("FO4_PT_post_processing_panel", "FO4_PT_stage_5_materials"),
    # 7 Wind, Rig & Animation
    ("FO4_PT_vegetation_panel", "FO4_PT_stage_7_wind_anim"),
    ("FO4_PT_animation_panel", "FO4_PT_stage_7_wind_anim"),
    ("FO4_PT_npc_anim_panel", "FO4_PT_stage_7_wind_anim"),
    ("FO4_PT_weapon_panel", "FO4_PT_stage_7_wind_anim"),
    ("FO4_PT_armor_clothing_panel", "FO4_PT_stage_7_wind_anim"),
    ("FO4_PT_rigged_armor_pipeline", "FO4_PT_stage_7_wind_anim"),
    ("FO4_PT_creature_pipeline", "FO4_PT_stage_7_wind_anim"),
    ("FO4_PT_setup_ai_hymotion", "FO4_PT_stage_7_wind_anim"),
    # 8 LOD
    ("FO4_PT_lod_collision_pipeline", "FO4_PT_stage_8_lod"),
    # 9 Export & Package
    ("FO4_PT_export_panel", "FO4_PT_stage_9_export"),
    ("FO4_PT_batch_tools_panel", "FO4_PT_stage_9_export"),
    ("FO4_PT_batch_processing_panel", "FO4_PT_stage_9_export"),
    ("FO4_PT_mod_packaging_panel", "FO4_PT_stage_9_export"),
    ("FO4_PT_preset_library_panel", "FO4_PT_stage_9_export"),
    # 10 Game Data
    ("FO4_PT_esp_generator_panel", "FO4_PT_stage_10_game_data"),
    ("FO4_PT_quest_panel", "FO4_PT_stage_10_game_data"),
    ("FO4_PT_npc_panel", "FO4_PT_stage_10_game_data"),
    ("FO4_PT_dialogue_panel", "FO4_PT_stage_10_game_data"),
    ("FO4_PT_papyrus_panel", "FO4_PT_stage_10_game_data"),
    ("FO4_PT_world_building_panel", "FO4_PT_stage_10_game_data"),
    ("FO4_PT_item_creation_panel", "FO4_PT_stage_10_game_data"),
    ("FO4_PT_ck_cell_panel", "FO4_PT_stage_10_game_data"),
    ("FO4_PT_workshop_panel", "FO4_PT_stage_10_game_data"),
    ("FO4_PT_ss2_plot_builder_panel", "FO4_PT_stage_10_game_data"),
    ("FO4_PT_weather_panel", "FO4_PT_stage_10_game_data"),
    ("FO4_PT_navmesh_gen_panel", "FO4_PT_stage_10_game_data"),
    ("FO4_PT_compat_panel", "FO4_PT_stage_10_game_data"),
    # Setup, Tools & Help
    ("FO4_PT_setup_panel", "FO4_PT_stage_11_setup"),
    ("FO4_PT_tools_links", "FO4_PT_stage_11_setup"),
    ("FO4_PT_addon_integration_panel", "FO4_PT_stage_11_setup"),
    ("FO4_PT_automation_quick_panel", "FO4_PT_stage_11_setup"),
    ("FO4_PT_automation_macros_panel", "FO4_PT_stage_11_setup"),
    ("FO4_PT_desktop_tutorial_panel", "FO4_PT_stage_11_setup"),
    ("FO4_PT_operation_log_panel", "FO4_PT_stage_11_setup"),
]


def _op_ok(idname):
    try:
        mod, name = idname.split(".", 1)
        getattr(getattr(bpy.ops, mod), name).get_rna_type()
        return True
    except Exception:
        return False


def _make_stage(idname, label, order, closed, buttons, hint):
    def draw(self, context):
        col = self.layout.column(align=True)
        col.label(text=hint, icon='INFO')
        for op, text, icon in buttons:
            if _op_ok(op):
                col.operator(op, text=text, icon=icon)
    attrs = {"bl_idname": idname, "bl_label": label, "bl_space_type": 'VIEW_3D', "bl_region_type": 'UI',
             "bl_category": CATEGORY, "bl_order": order, "draw": draw}
    if closed:
        attrs["bl_options"] = {'DEFAULT_CLOSED'}
    return type(idname, (bpy.types.Panel,), attrs)


STAGE_CLASSES = [_make_stage(*s) for s in STAGES]
_moved = []   # (cls, old attrs) for a clean unregister/restore


def _iter_panel_classes(modules):
    for m in modules:
        if m is None:
            continue
        for v in list(vars(m).values()):
            if isinstance(v, type) and issubclass(v, bpy.types.Panel) and getattr(v, "bl_category", "") == CATEGORY:
                yield v


def apply(modules):
    """Set the new parent/order on existing panel classes BEFORE their modules register them.
    Returns (moved, missing) for the log."""
    want = {}
    order_in_stage = {}
    for pid, stage in MOVE:
        order_in_stage[stage] = order_in_stage.get(stage, 0) + 1
        want[pid] = (stage, order_in_stage[stage])
    found = set()
    for cls in _iter_panel_classes(modules):
        pid = getattr(cls, "bl_idname", cls.__name__)
        if pid not in want or cls in [c for c, _ in _moved]:
            continue
        stage, order = want[pid]
        old = {k: cls.__dict__.get(k, None) for k in ("bl_parent_id", "bl_order", "bl_options")}
        cls.bl_parent_id = stage
        cls.bl_order = order
        cls.bl_options = set(getattr(cls, "bl_options", set())) | {'DEFAULT_CLOSED'}
        _moved.append((cls, old))
        found.add(pid)
    missing = [p for p, _ in MOVE if p not in found]
    return len(found), missing


def register():
    for cls in STAGE_CLASSES:
        try:
            bpy.utils.register_class(cls)
        except Exception as e:
            print(f"⚠ workflow_layout: could not register {cls.__name__}: {e}")


def unregister():
    for cls in reversed(STAGE_CLASSES):
        try:
            bpy.utils.unregister_class(cls)
        except Exception:
            pass
