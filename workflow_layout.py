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

Compact view (finish-line step 3, Claude 2026-12-15):
- Each stage shows its hint + main buttons first. Its old panels are folded under ONE closed sub-panel
  "All tools" (FO4_PT_stage_N_..._all), instead of a long list of panel headers. Draw code is still unchanged;
  only the parent changes. If the "All tools" panel failed to register, the panels go straight under the stage.
- Buttons that had no place in the sidebar (search-only, most never had a button) get one in a closed
  "More tools" sub-panel at the end of the stage (MORE_TOOLS). Same operator, same defaults as F3 search.
- NOT_DRAWN records, with the reason, every registered button that deliberately has no button of its own
  (a mode of a stage front door, drawn in Preferences, an internal helper, or an older duplicate that was
  taken off the sidebar on purpose). E:\\Tools\\AddonInventory\\coverage_check.py fails if a button is
  in none of: a panel draw, a stage's main buttons, MORE_TOOLS, NOT_DRAWN.
"""
import bpy

CATEGORY = "Fallout 4"

# (stage idname, label, bl_order, closed, main buttons [(operator idname, text, icon)], hint)
STAGES = [
    ("FO4_PT_stage_1_get_mesh", "1. Get a Mesh (Import / Generate)", 1, False,   # open: first step (Billy 12-16 could not find Import)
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
MOVE = [   # inside each stage: the order the work is done (Billy 2026-12-15: "moving down = the next process")
    # 1 Get a Mesh: bring in a game/own mesh, check its scale, else generate one
    ("FO4_PT_game_assets_library_panel", "FO4_PT_stage_1_get_mesh"),
    ("FO4_PT_reference_objects_panel", "FO4_PT_stage_1_get_mesh"),
    ("FO4_PT_image_to_mesh_panel", "FO4_PT_stage_1_get_mesh"),
    ("FO4_PT_setup_ai_hunyuan3d", "FO4_PT_stage_1_get_mesh"),
    ("FO4_PT_setup_ai_shap_e", "FO4_PT_stage_1_get_mesh"),
    ("FO4_PT_setup_ai_point_e", "FO4_PT_stage_1_get_mesh"),
    ("FO4_PT_setup_ai_gradio", "FO4_PT_stage_1_get_mesh"),
    # 2 Inspect: quick rules -> full health -> whole scene -> advice
    ("FO4_PT_mossy_mesh_check", "FO4_PT_stage_2_inspect"),
    ("FO4_PT_diagnostics_panel", "FO4_PT_stage_2_inspect"),
    ("FO4_PT_scene_diagnostics_panel", "FO4_PT_stage_2_inspect"),
    ("FO4_PT_advisor_panel", "FO4_PT_stage_2_inspect"),
    # 3 Clean, Shape & Reduce: repair -> remesh -> shape -> detail
    ("FO4_PT_mesh_panel", "FO4_PT_stage_3_clean"),
    ("FO4_PT_meshlab_panel", "FO4_PT_stage_3_clean"),
    ("FO4_PT_mesh_shaper_panel", "FO4_PT_stage_3_clean"),
    ("FO4_PT_skin_builder_panel", "FO4_PT_stage_3_clean"),
    ("FO4_PT_advanced_realism_panel", "FO4_PT_stage_3_clean"),
    # 4 UV & Textures: unwrap -> make textures -> load / convert to DDS
    ("FO4_PT_uv_kit_panel", "FO4_PT_stage_4_uv_textures"),
    ("FO4_PT_texture_generator_panel", "FO4_PT_stage_4_uv_textures"),
    ("FO4_PT_setup_ai_diffusers", "FO4_PT_stage_4_uv_textures"),
    ("FO4_PT_texture_panel", "FO4_PT_stage_4_uv_textures"),
    # 5 Materials & Effects: material -> glow -> game-look preview
    ("FO4_PT_material_browser_panel", "FO4_PT_stage_5_materials"),
    ("FO4_PT_glow_effects_panel", "FO4_PT_stage_5_materials"),
    ("FO4_PT_post_processing_panel", "FO4_PT_stage_5_materials"),
    # 7 Wind, Rig & Animation: plant wind -> rig/weights by asset type -> animate -> HKX
    ("FO4_PT_vegetation_panel", "FO4_PT_stage_7_wind_anim"),
    ("FO4_PT_armor_clothing_panel", "FO4_PT_stage_7_wind_anim"),
    ("FO4_PT_rigged_armor_pipeline", "FO4_PT_stage_7_wind_anim"),
    ("FO4_PT_weapon_panel", "FO4_PT_stage_7_wind_anim"),
    ("FO4_PT_npc_anim_panel", "FO4_PT_stage_7_wind_anim"),
    ("FO4_PT_creature_pipeline", "FO4_PT_stage_7_wind_anim"),
    ("FO4_PT_animation_panel", "FO4_PT_stage_7_wind_anim"),
    ("FO4_PT_setup_ai_hymotion", "FO4_PT_stage_7_wind_anim"),
    # 8 LOD
    ("FO4_PT_lod_collision_pipeline", "FO4_PT_stage_8_lod"),
    # 9 Export & Package: export one -> export many -> presets -> package the mod
    ("FO4_PT_export_panel", "FO4_PT_stage_9_export"),
    ("FO4_PT_batch_tools_panel", "FO4_PT_stage_9_export"),
    ("FO4_PT_batch_processing_panel", "FO4_PT_stage_9_export"),
    ("FO4_PT_preset_library_panel", "FO4_PT_stage_9_export"),
    ("FO4_PT_mod_packaging_panel", "FO4_PT_stage_9_export"),
    # 10 Game Data: plugin -> items -> world/cells -> navmesh -> settlements -> NPCs -> story -> scripts -> final check
    ("FO4_PT_esp_generator_panel", "FO4_PT_stage_10_game_data"),
    ("FO4_PT_item_creation_panel", "FO4_PT_stage_10_game_data"),
    ("FO4_PT_world_building_panel", "FO4_PT_stage_10_game_data"),
    ("FO4_PT_ck_cell_panel", "FO4_PT_stage_10_game_data"),
    ("FO4_PT_weather_panel", "FO4_PT_stage_10_game_data"),
    ("FO4_PT_navmesh_gen_panel", "FO4_PT_stage_10_game_data"),
    ("FO4_PT_workshop_panel", "FO4_PT_stage_10_game_data"),
    ("FO4_PT_ss2_plot_builder_panel", "FO4_PT_stage_10_game_data"),
    ("FO4_PT_npc_panel", "FO4_PT_stage_10_game_data"),
    ("FO4_PT_dialogue_panel", "FO4_PT_stage_10_game_data"),
    ("FO4_PT_quest_panel", "FO4_PT_stage_10_game_data"),
    ("FO4_PT_papyrus_panel", "FO4_PT_stage_10_game_data"),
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


# ---- Compact view: homes for buttons that were reachable only through F3 search (2026-12-15) ----
# stage idname -> operator idnames drawn in that stage's closed "More tools" panel (label = the operator's own).
MORE_TOOLS = {
    "FO4_PT_stage_1_get_mesh": [
        "fo4.convert_external_asset",
        "fo4.check_all_imageto3d", "fo4.suggest_imageto3d_method", "fo4.show_imageto3d_comparison",
        "fo4.import_get3d_mesh", "fo4.optimize_get3d_mesh", "fo4.check_get3d_installation",
        "fo4.learn_from_edits", "fo4.apply_learned_adjustments", "fo4.show_evolution_stats",
],
    "FO4_PT_stage_2_inspect": ["fo4.mossy_analyze_mesh"],
    "FO4_PT_stage_3_clean": [
        "fo4.forget_decimate_source", "fo4.separate_and_thicken_vegetation",
        "fo4.open_cathedral_assets_optimizer"],
    "FO4_PT_stage_4_uv_textures": [
        "fo4.align_uv_to_texture", "fo4.detect_flipped_uvs", "fo4.fix_flipped_uv_islands",
        "fo4.normalize_uv_bounds", "fo4.setup_normal_bake", "fo4.setup_ao_bake",
        "fo4.pipeline_textures", "fo4.mossy_analyze_textures",
        "fo4.copy_krea_preset", "fo4.generate_texture_stylegan2", "fo4.import_stylegan2_texture",
        "fo4.check_stylegan2_installation", "fo4.show_stylegan2_info"],
    "FO4_PT_stage_5_materials": [
        "fo4.create_fo4_material_nodes", "fo4.save_bgsm_template",
        "fo4.setup_carnivorous_plant_materials"],
    "FO4_PT_stage_6_collision": ["fo4.apply_physics_preset"],
    "FO4_PT_stage_7_wind_anim": [
        "fo4.align_mesh_to_skeleton", "fo4.show_hymotion_info"],
    "FO4_PT_stage_9_export": [
        "fo4.pipeline_full_mod", "fo4.pack_ba2", "fo4.prep_precombine", "fo4.analyze_assets",
        "fo4.auto_process_all"],
    "FO4_PT_stage_10_game_data": ["fo4.full_ck_roundtrip", "fo4.pipeline_navmesh"],
    "FO4_PT_stage_11_setup": [
        "fo4.ask_mossy_setup_help", "fo4.install_collective_modding_toolkit",
        "fo4.open_collective_modding_toolkit", "fo4.build_instantngp", "fo4.pull_original_to_desktop"],
}
# Enum pickers drawn as a dropdown in "More tools": stage -> [(operator, enum property, text)]
MORE_TOOLS_MENUS = {
    "FO4_PT_stage_1_get_mesh": [("fo4.copy_ai_prompt", "prompt_id", "Copy FO4 AI Prompt"),
                                ("fo4.show_ai_mesh_tool_info", "tool", "About an AI Mesh Tool")],
    "FO4_PT_stage_9_export": [
        ("fo4.export_nif_pipeline", "asset_type", "Export NIF (Full Pipeline)"),
        ("fo4.copy_pynif_export_profile", "profile", "Copy PyNifly Export Settings by Type"),
        ("fo4.save_pynif_export_profile", "profile", "Save PyNifly Export Preset by Type"),
    ],
}

_FRONT = "a mode of its stage front door (parity-checked in the 12-14 stage merges)"
# Registered buttons that deliberately have no button of their own, with the reason (2026-12-15).
NOT_DRAWN = {
    **{op: "a mode of Create Mesh from FO4 Assets" for op in (
        "fo4.create_weapon_preset", "fo4.create_armor_preset", "fo4.create_prop_preset",
        "fo4.create_vegetation_preset", "fo4.create_weapon_item", "fo4.create_armor_item",
        "fo4.create_misc_item", "fo4.create_clutter_object", "fo4.create_workshop_object")},
    **{op: "a mode of Create Procedural Skeleton" for op in (
        "fo4.build_carnivorous_plant_rig", "fo4.build_tentacle_rig",
        "fo4.build_quadruped_rig", "fo4.build_flora_rig")},
    **{op: "a mode of Copy PyNifly Export Settings by Type" for op in (
        "fo4.copy_pynif_settings", "fo4.copy_pynif_rigged_settings", "fo4.copy_pynif_lod_settings")},
    **{op: "a mode of Save PyNifly Export Preset by Type" for op in (
        "fo4.save_pynif_preset", "fo4.save_pynif_rigged_preset", "fo4.save_pynif_creature_preset")},
    **{op: "a mode of Export NIF (Full Pipeline)" for op in (
        "fo4.pipeline_static_mesh", "fo4.pipeline_flora", "fo4.pipeline_weapon")},
    "fo4.pipeline_tri_morphs": "a mode of Export .tri Morphs",
    "fo4.export_vegetation_as_nif": "a mode of Export to Fallout 4 (NIF)",
    "fo4.batch_generate_collision": "a mode of Generate Collision",
    **{op: "a mode of Set Game Assets Folder" for op in (
        "fo4.set_fo4_assets_path", "fo4.set_unity_assets_path", "fo4.set_unreal_assets_path")},
    **{op: "a mode of Check Game Asset Source" for op in (
        "fo4.browse_fo4_assets", "fo4.browse_unity_assets", "fo4.browse_unreal_assets")},
    "fo4.reimport_from_packerio": "a mode of Reimport UVs from External Tool",
    "fo4.reimport_from_unwrap3d": "a mode of Reimport UVs from External Tool",
    **{op: "a mode of Convert External Assets to FO4" for op in (
        "fo4.convert_ue5_asset", "fo4.convert_unity_asset",
        "fo4.batch_convert_ue5_folder", "fo4.batch_convert_unity_folder")},
    # modes of the stage front doors
    **{k: _FRONT + ": Prepare Wind (Inspector Auto / All Modes)" for k in (
        "fo4.apply_wind_animation", "fo4.batch_apply_wind_animation", "fo4.batch_auto_weight_paint",
        "fo4.batch_fix_wind_vertex_colors", "fo4.batch_generate_wind_weights", "fo4.batch_set_static_no_wind",
        "fo4.fix_wind_vertex_colors", "fo4.generate_wind_weights", "fo4.set_static_no_wind",
        "fo4.smart_wind_setup", "fo4.test_wind_deformation", "fo4.toggle_wind_preview",
        "fo4.vegetation_wind_setup", "fo4.weld_wind_seams", "fo4.scan_wind_readiness")},
    **{k: _FRONT + ": Inspect & Check Mesh" for k in (
        "fo4.analyze_mesh_quality", "fo4.validate_mesh", "fo4.validate_uv_for_export",
        "fo4.validate_skeleton_weights")},
    **{k: _FRONT + ": Generate Collision" for k in (
        "fo4.add_custom_collision", "fo4.add_compound_collision", "fo4.collision_from_lowest_lod")},
    **{k: _FRONT + ": Clean / Reduce" for k in ("fo4.optimize_mesh", "fo4.decimate_to_fo4")},
    **{k: _FRONT + ": Export" for k in ("fo4.export_mesh_with_collision", "fo4.export_scene_as_nif")},
    **{k: _FRONT + ": Setup FO4 Textures / AI Upscale" for k in (
        "fo4.check_realesrgan_installation", "fo4.setup_hd_material", "fo4.upscale_krea_legacy",
        "fo4.upscale_texture")},
    "fo4.setup_vegetation_material": _FRONT + ": Smart Material Setup",
    "fo4.setup_glowing_plant_bgem": "a mode of Setup Glowing Plant (BGSM / BGEM)",
    "fo4.apply_advanced_material": "a mode of Apply Material Preset",
    "fo4.apply_glow_from_description": "a mode of Apply Glow Effect",
    **{k: _FRONT + ": Generate 3D Mesh / Image to Plane" for k in ("fo4.image_to_mesh_fo4",)},
    "fo4.create_navmesh": _FRONT + ": NavMesh (Generate / Validate / Decimate)",
    # part A merges 2026-12-15 (one front door, original operator untouched)
    **{k: "a mode of Re-Unwrap / Pack UVs (fo4.unwrap_or_pack_uvs)" for k in ("fo4.re_unwrap_uv", "fo4.optimize_uvs")},
    **{k: "a mode of Open in External UV Tool (fo4.open_external_uv_tool)" for k in (
        "fo4.open_in_unwrap3d", "fo4.open_in_packerio")},
    **{k: "a mode of Check TripoSR Variant (fo4.check_triposr_variant)" for k in (
        "fo4.check_triposr_light", "fo4.check_triposr_bake", "fo4.check_triposr_texture_gen",
        "fo4.check_pythonic_triposr", "fo4.check_starxsky_triposr", "fo4.check_stereo_triposr")},
    **{k: "a mode of TripoSR Guides (fo4.show_triposr_guide)" for k in (
        "fo4.show_triposr_workflow", "fo4.show_triposr_baking_workflow", "fo4.show_triposr_comparison",
        "fo4.show_all_triposr_variants", "fo4.use_pythonic_triposr")},
    **{k: "a mode of About an AI Mesh Tool (fo4.show_ai_mesh_tool_info)" for k in (
        "fo4.show_hunyuan3d_info", "fo4.show_get3d_info", "fo4.show_gradio_info", "fo4.show_shap_e_info",
        "fo4.show_point_e_info")},
    **{k: "a mode of Generate Texture Set (fo4.generate_texture_set, Apply to active mesh tick box)" for k in (
        "fo4.generate_texture", "fo4.generate_and_apply_texture")},
    # drawn outside the Fallout 4 tab panels
    "fo4.check_for_update": "drawn in the add-on Preferences (updater box)",
    "fo4.detect_gpus": "drawn by gpu_manager's GPU box",
    "torch.recheck_status": "drawn in the PyTorch box (only when PyTorch needs attention)",
    "torch.install_custom_path": "drawn in the PyTorch box (only when PyTorch needs attention)",
    # same code as a drawn button (2026-12-15 duplicate audit)
    "fo4.transfer_armor_weights_basic": "duplicate: same backend (transfer_skin_weights_shared) as 7. Transfer FO4 Skin Weights",
    # internal helpers, called by other code with arguments
    "fo4.show_message": "internal: message popup used by the notification system",
    "fo4.set_esp_preset": "internal: preset filler (takes a preset name)",
    "fo4.set_anim_preset": "internal: preset filler (takes a preset name)",
    # older duplicates taken off the sidebar on purpose (content_panels.py note): wrong NIF names / no export
    "fo4.generate_lod": "older LOD duplicate; use 8. LOD > Generate FO4 LOD Meshes",
    "fo4.batch_generate_lod": "older LOD duplicate; use 8. LOD > Generate FO4 LOD Meshes",
    "fo4.generate_lods_simple": "older LOD duplicate; use 8. LOD > Generate FO4 LOD Meshes",
    "fo4.create_vegetation_lod_chain": "older LOD duplicate (used by automation presets); use 8. LOD",
    "fo4.generate_lod_and_collision": "taken off on purpose: does not export NIFs despite its name",
    "fo4.export_lod_chain_as_nif": "taken off on purpose: wrong LOD file-naming convention",
}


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

ALL_SUFFIX, MORE_SUFFIX = "_all", "_more"
_STAGE_LABEL = {s[0]: s[1] for s in STAGES}


def _make_all_tools(stage):
    n = sum(1 for _, st in MOVE if st == stage)
    def draw(self, context):
        pass   # the stage's old panels are its sub-panels
    return type(stage + ALL_SUFFIX, (bpy.types.Panel,), {
        "bl_idname": stage + ALL_SUFFIX, "bl_label": f"All tools ({n} panels)", "bl_space_type": 'VIEW_3D',
        "bl_region_type": 'UI', "bl_category": CATEGORY, "bl_parent_id": stage, "bl_order": 500,
        "bl_options": {'DEFAULT_CLOSED'}, "draw": draw})


def _make_more_tools(stage, parent):
    ops = MORE_TOOLS.get(stage, [])
    menus = MORE_TOOLS_MENUS.get(stage, [])
    def draw(self, context):
        col = self.layout.column(align=True)
        col.label(text="Less-used tools (were only in F3 search)", icon='INFO')
        for op, prop, text in menus:
            if _op_ok(op):
                col.operator_menu_enum(op, prop, text=text)
        for op in ops:
            if _op_ok(op):
                col.operator(op)
    return type(stage + MORE_SUFFIX, (bpy.types.Panel,), {
        "bl_idname": stage + MORE_SUFFIX, "bl_label": "More tools", "bl_space_type": 'VIEW_3D',
        "bl_region_type": 'UI', "bl_category": CATEGORY, "bl_parent_id": parent, "bl_order": 900,
        "bl_options": {'DEFAULT_CLOSED'}, "draw": draw})


# Setup (stage 11) has no main buttons: its panels stay directly under it, no "All tools" fold.
_NO_FOLD = {"FO4_PT_stage_11_setup"}
_FOLD_STAGES = [s[0] for s in STAGES if s[0] not in _NO_FOLD and any(st == s[0] for _, st in MOVE)]
ALL_TOOLS_CLASSES = [_make_all_tools(st) for st in _FOLD_STAGES]
MORE_TOOLS_CLASSES = [_make_more_tools(st, st + ALL_SUFFIX if st in _FOLD_STAGES else st)
                      for st in [s[0] for s in STAGES] if MORE_TOOLS.get(st) or MORE_TOOLS_MENUS.get(st)]
_registered = set()   # idnames of layout panels that registered (a fold is used only if its panel exists)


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
        fold = stage + ALL_SUFFIX
        cls.bl_parent_id = fold if fold in _registered else stage
        cls.bl_order = order
        cls.bl_options = set(getattr(cls, "bl_options", set())) | {'DEFAULT_CLOSED'}
        _moved.append((cls, old))
        found.add(pid)
    missing = [p for p, _ in MOVE if p not in found]
    return len(found), missing


def register():
    _registered.clear()
    for cls in STAGE_CLASSES + ALL_TOOLS_CLASSES + MORE_TOOLS_CLASSES:
        parent = getattr(cls, "bl_parent_id", "")
        if parent and parent not in _registered:
            continue   # parent missing: skip the fold/extra panel, the stage still works
        try:
            bpy.utils.register_class(cls)
            _registered.add(cls.bl_idname)
        except Exception as e:
            print(f"⚠ workflow_layout: could not register {cls.__name__}: {e}")


def unregister():
    for cls in reversed(STAGE_CLASSES + ALL_TOOLS_CLASSES + MORE_TOOLS_CLASSES):
        try:
            bpy.utils.unregister_class(cls)
        except Exception:
            pass
    _registered.clear()
