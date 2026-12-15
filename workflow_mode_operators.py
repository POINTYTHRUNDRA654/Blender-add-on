"""Shared entry points that keep the original operators and their settings available."""
import bpy
from bpy.props import BoolProperty, EnumProperty, FloatProperty, IntProperty, StringProperty
from bpy.types import Operator


class _ModeOperator:
    def _target(self):
        return self._targets[getattr(self, self._mode_property)]

    def _dispatch(self, call_context, **kwargs):
        operator = getattr(bpy.ops.fo4, self._target())
        if not operator.poll():
            self.report({'ERROR'}, "This option is unavailable in the current context")
            return {'CANCELLED'}
        # An invoked legacy tool owns its file selector or dialog. The selector
        # operator itself has no modal handler to keep running.
        try:
            result = operator(call_context, **kwargs)
        except RuntimeError as error:
            msg = str(error).strip()
            while msg.startswith("Error: "):
                msg = msg[len("Error: "):]
            self.report({'ERROR'}, msg)
            return {'CANCELLED'}
        if 'RUNNING_MODAL' in result:
            return {'FINISHED'}
        return result

    def execute(self, context):
        return self._dispatch('EXEC_DEFAULT')

    def invoke(self, context, event):
        return self._dispatch('INVOKE_DEFAULT')


class FO4_OT_ChooseGameAssetsPath(_ModeOperator, Operator):
    """Choose source and run the corresponding tool."""

    bl_idname = "fo4.choose_game_assets_path"
    bl_label = "Set Game Assets Folder"

    source: EnumProperty(
        name="Source",
        items=[
            ('FO4', 'Fallout 4 Data', 'Set the Data root and detect standard subfolders'),
            ('UNITY', 'Unity', 'Set the Unity assets folder'),
            ('UNREAL', 'Unreal Engine', 'Set the Unreal assets folder'),
        ],
        default='FO4',
    )
    _mode_property = "source"
    _targets = {
        'FO4': 'set_fo4_assets_path',
        'UNITY': 'set_unity_assets_path',
        'UNREAL': 'set_unreal_assets_path',
    }


class FO4_OT_BrowseGameAssetSource(_ModeOperator, Operator):
    """Choose source and run the corresponding tool."""

    bl_idname = "fo4.browse_game_asset_source"
    bl_label = "Check Game Asset Source"

    source: EnumProperty(
        name="Source",
        items=[
            ('FO4', 'Fallout 4', 'Check Fallout 4 asset availability'),
            ('UNITY', 'Unity', 'Check Unity asset availability'),
            ('UNREAL', 'Unreal Engine', 'Check Unreal asset availability'),
        ],
        default='FO4',
    )
    # Settings of the three original Browse buttons (they had no dialog; they were set in Adjust Last Operation),
    # carried through so nothing is hidden behind the front door (Claude 2026-12-15).
    search_query: StringProperty(name="Search", description="Search for assets by name", default="")
    fo4_category: EnumProperty(
        name="Category",
        items=[
            ('ALL', "All Assets", "Show all assets"),
            ('Weapons', "Weapons", "Weapon meshes"),
            ('Armor', "Armor", "Armor and clothing"),
            ('Creatures', "Creatures", "Creature models"),
            ('Furniture', "Furniture", "Furniture and props"),
            ('Architecture', "Architecture", "Building pieces"),
        ],
        default='ALL',
    )
    engine_category: EnumProperty(
        name="Category",
        items=[
            ('ALL', "All Assets", "Show all assets"),
            ('Characters', "Characters", "Character models"),
            ('Weapons', "Weapons", "Weapon models"),
            ('Props', "Props", "Props and items"),
            ('Environment', "Environment", "Environment pieces"),
            ('Vehicles', "Vehicles", "Vehicle models"),
        ],
        default='ALL',
    )
    _mode_property = "source"
    _targets = {
        'FO4': 'browse_fo4_assets',
        'UNITY': 'browse_unity_assets',
        'UNREAL': 'browse_unreal_assets',
    }
    bl_options = {'REGISTER'}

    def draw(self, context):
        layout = self.layout
        layout.prop(self, "source")
        layout.prop(self, "search_query")
        layout.prop(self, "fo4_category" if self.source == 'FO4' else "engine_category")

    def _browse_settings(self):
        return {"search_query": self.search_query,
                "category": self.fo4_category if self.source == 'FO4' else self.engine_category}

    def execute(self, context):
        return self._dispatch('EXEC_DEFAULT', **self._browse_settings())

    def invoke(self, context, event):
        return self._dispatch('INVOKE_DEFAULT', **self._browse_settings())


class FO4_OT_ReimportExternalUVs(_ModeOperator, Operator):
    """Choose source and run the corresponding tool."""

    bl_idname = "fo4.reimport_external_uvs"
    bl_label = "Reimport UVs from External Tool"

    source: EnumProperty(
        name="Source",
        items=[
            ('PACKER_IO', 'Packer-IO', 'Reimport UVs from Packer-IO'),
            ('UNWRAP3D', 'Ultimate Unwrap3D', 'Reimport UVs from Ultimate Unwrap3D'),
        ],
        default='PACKER_IO',
    )
    _mode_property = "source"
    _targets = {
        'PACKER_IO': 'reimport_from_packerio',
        'UNWRAP3D': 'reimport_from_unwrap3d',
    }


class FO4_OT_ConvertExternalAsset(_ModeOperator, Operator):
    """Choose an engine and convert one FBX file or a folder of FBX files."""

    bl_idname = "fo4.convert_external_asset"
    bl_label = "Convert External Assets to FO4"

    source: EnumProperty(
        name="Source",
        items=[
            ('UNREAL', "Unreal Engine", "Convert UE4 or UE5 FBX"),
            ('UNITY', "Unity", "Convert Unity FBX"),
        ],
        default='UNREAL',
    )
    scope: EnumProperty(
        name="Scope",
        items=[
            ('FILE', "Single File", "Convert one FBX file"),
            ('BATCH', "Batch Folder", "Convert the FBX files in a folder"),
        ],
        default='FILE',
    )

    _targets = {
        ('UNREAL', 'FILE'): 'convert_ue5_asset',
        ('UNITY', 'FILE'): 'convert_unity_asset',
        ('UNREAL', 'BATCH'): 'batch_convert_ue5_folder',
        ('UNITY', 'BATCH'): 'batch_convert_unity_folder',
    }

    def _target(self):
        return self._targets[self.source, self.scope]

    def invoke(self, context, event):
        return context.window_manager.invoke_props_dialog(self)

    def execute(self, context):
        return self._dispatch('INVOKE_DEFAULT' if self.options.is_invoke else 'EXEC_DEFAULT')


class FO4_OT_CopyPyNifExportProfile(_ModeOperator, Operator):
    """Copy the export settings for a PyNifly workflow."""

    bl_idname = "fo4.copy_pynif_export_profile"
    bl_label = "Copy PyNifly Export Settings by Type"

    profile: EnumProperty(
        name="Export Type",
        items=[
            ('STATIC', "Static Mesh", "Copy the standard static-mesh export settings"),
            ('RIGGED', "Rigged Armor / Creature", "Copy the rigged-mesh export settings"),
            ('LOD', "LOD + Collision", "Copy the LOD and collision export settings"),
        ],
        default='STATIC',
    )
    _mode_property = "profile"
    _targets = {
        'STATIC': 'copy_pynif_settings',
        'RIGGED': 'copy_pynif_rigged_settings',
        'LOD': 'copy_pynif_lod_settings',
    }


class FO4_OT_SavePyNifExportProfile(_ModeOperator, Operator):
    """Save the selected PyNifly preset for the NIF exporter."""

    bl_idname = "fo4.save_pynif_export_profile"
    bl_label = "Save PyNifly Export Preset by Type"

    profile: EnumProperty(
        name="Export Type",
        items=[
            ('STATIC', "Static Mesh", "Save the standard static-mesh preset"),
            ('ARMOR', "Rigged Armor", "Save the rigged armor and clothing preset"),
            ('CREATURE', "Rigged Creature", "Save the rigged creature preset"),
        ],
        default='STATIC',
    )
    _mode_property = "profile"
    _targets = {
        'STATIC': 'save_pynif_preset',
        'ARMOR': 'save_pynif_rigged_preset',
        'CREATURE': 'save_pynif_creature_preset',
    }


class FO4_OT_ExportNifPipeline(_ModeOperator, Operator):
    """Prepare a mesh and export it through the corresponding full NIF pipeline."""

    bl_idname = "fo4.export_nif_pipeline"
    bl_label = "Export NIF (Full Pipeline)"

    asset_type: EnumProperty(
        name="Asset Type",
        items=[
            ('STATIC', "Static Mesh", "Prepare a static mesh with optional collision and BGSM"),
            ('FLORA', "Flora / Vegetation", "Prepare vegetation, including its wind weights"),
            ('WEAPON', "Weapon Mesh", "Prepare and export a weapon mesh and material"),
        ],
        default='STATIC',
    )
    _mode_property = "asset_type"
    _targets = {
        'STATIC': 'pipeline_static_mesh',
        'FLORA': 'pipeline_flora',
        'WEAPON': 'pipeline_weapon',
    }


class FO4_OT_CreateMeshFromGameAssets(_ModeOperator, Operator):
    """Choose a starting mesh or item from Fallout 4 game files."""

    bl_idname = "fo4.create_mesh_from_game_assets"
    bl_label = "Create Mesh from FO4 Assets"

    asset_type: EnumProperty(
        name="Asset Type",
        items=[
            ('WEAPON_PRESET', "Weapon Preset", "Import a weapon base mesh and auto-apply its textures"),
            ('ARMOR_PRESET', "Armor Preset", "Import an armor base mesh and auto-apply its textures"),
            ('PROP_PRESET', "Prop Preset", "Import a prop base mesh and auto-apply its textures"),
            ('VEGETATION', "Vegetation Preset", "Import a tree, shrub or grass base mesh and its textures"),
            ('WEAPON_ITEM', "Weapon Item", "Import a mesh from the weapon item list"),
            ('ARMOR_ITEM', "Armor Item", "Import a mesh from the armor item list"),
            ('MISC_ITEM', "Misc Item", "Import a mesh from the misc item list"),
            ('CLUTTER', "Clutter", "Import a clutter or decoration mesh"),
            ('WORKSHOP', "Workshop Object", "Import a workshop object such as a bed or workbench"),
        ],
        default='WEAPON_PRESET',
    )
    _mode_property = "asset_type"
    _targets = {
        'WEAPON_PRESET': 'create_weapon_preset',
        'ARMOR_PRESET': 'create_armor_preset',
        'PROP_PRESET': 'create_prop_preset',
        'VEGETATION': 'create_vegetation_preset',
        'WEAPON_ITEM': 'create_weapon_item',
        'ARMOR_ITEM': 'create_armor_item',
        'MISC_ITEM': 'create_misc_item',
        'CLUTTER': 'create_clutter_object',
        'WORKSHOP': 'create_workshop_object',
    }


class FO4_OT_CreateProceduralSkeleton(_ModeOperator, Operator):
    """Build a procedural armature with the settings for its skeleton type."""

    bl_idname = "fo4.create_procedural_skeleton"
    bl_label = "Create Procedural Skeleton"
    bl_options = {'REGISTER', 'UNDO'}

    skeleton_type: EnumProperty(
        name="Skeleton Type",
        items=[
            ('CARNIVOROUS', "Carnivorous Plant", "Build a creature rig with jaws, leaves, and optional tendrils"),
            ('TENTACLE', "Tentacle", "Build an articulated tentacle"),
            ('QUADRUPED', "Quadruped", "Build a four-legged creature skeleton"),
            ('FLORA', "Flora (Preview Only)", "Build a preview armature for ordinary foliage"),
        ],
        default='CARNIVOROUS',
    )
    name: StringProperty(name="Skeleton Name", description="Leave blank to use the chosen type's default name")
    stem_height: FloatProperty(name="Stem Height (FO4 units)", default=60.0, min=10.0, max=300.0)
    leaf_count: IntProperty(name="Leaf Bones per Side", default=3, min=1, max=6)
    include_tendrils: BoolProperty(name="Include Ground Tendrils", default=True)
    segments: IntProperty(name="Segments", default=8, min=3, max=20)
    seg_length: FloatProperty(name="Segment Length (FO4 units)", default=8.0, min=2.0)
    body_length: FloatProperty(name="Body Length (FO4 units)", default=80.0, min=20.0)
    leg_height: FloatProperty(name="Leg Height (FO4 units)", default=40.0, min=10.0)
    height: FloatProperty(name="Height (FO4 units)", default=40.0, min=5.0, max=200.0)
    branch_count: IntProperty(name="Branch Count", default=3, min=1, max=8)

    _mode_property = "skeleton_type"
    _targets = {
        'CARNIVOROUS': 'build_carnivorous_plant_rig',
        'TENTACLE': 'build_tentacle_rig',
        'QUADRUPED': 'build_quadruped_rig',
        'FLORA': 'build_flora_rig',
    }
    _settings = {
        'CARNIVOROUS': ("stem_height", "leaf_count", "include_tendrils"),
        'TENTACLE': ("segments", "seg_length"),
        'QUADRUPED': ("body_length", "leg_height"),
        'FLORA': ("height", "branch_count"),
    }

    def draw(self, context):
        layout = self.layout
        layout.prop(self, "skeleton_type")
        layout.prop(self, "name")
        for setting in self._settings[self.skeleton_type]:
            layout.prop(self, setting)
        if self.skeleton_type == 'FLORA':
            layout.label(text="Remove the preview armature before exporting the vegetation NIF.", icon='INFO')

    def invoke(self, context, event):
        return context.window_manager.invoke_props_dialog(self)

    def execute(self, context):
        settings = {key: getattr(self, key) for key in self._settings[self.skeleton_type]}
        if self.name:
            settings["name"] = self.name
        return self._dispatch('EXEC_DEFAULT', **settings)


# ---- Part A merges (Claude 2026-12-15; plan from Antigravity's classification) ----
# Same pattern as above: the original operators are untouched and keep their own dialogs/settings;
# the front door only picks which one runs. Targets here have no settings or open their own dialog.

class FO4_OT_UnwrapOrPackUVs(_ModeOperator, Operator):
    """Re-unwrap the UVs or pack the existing islands (both use the same UV optimiser; each opens its own settings)."""

    bl_idname = "fo4.unwrap_or_pack_uvs"
    bl_label = "Re-Unwrap / Pack UVs"

    action: EnumProperty(
        name="Action",
        items=[
            ('RE_UNWRAP', "Re-Unwrap UV", "Unwrap the mesh again (2% island margin)"),
            ('PACK', "Pack Islands", "Keep the seams, pack the islands tighter (1% margin)"),
        ],
        default='RE_UNWRAP',
    )
    _mode_property = "action"
    _targets = {'RE_UNWRAP': 're_unwrap_uv', 'PACK': 'optimize_uvs'}


class FO4_OT_OpenExternalUVTool(_ModeOperator, Operator):
    """Export the mesh and open it in an external UV tool (pair: Reimport UVs from External Tool)."""

    bl_idname = "fo4.open_external_uv_tool"
    bl_label = "Open in External UV Tool"

    tool: EnumProperty(
        name="Tool",
        items=[
            ('UNWRAP3D', "Ultimate Unwrap3D", "Export FBX and open it in Ultimate Unwrap3D"),
            ('PACKERIO', "Packer-IO", "Export FBX and open it in Packer-IO"),
        ],
        default='UNWRAP3D',
    )
    _mode_property = "tool"
    _targets = {'UNWRAP3D': 'open_in_unwrap3d', 'PACKERIO': 'open_in_packerio'}


class FO4_OT_CheckTripoSRVariant(_ModeOperator, Operator):
    """Check whether a TripoSR variant is installed (result in the status bar and System Console)."""

    bl_idname = "fo4.check_triposr_variant"
    bl_label = "Check TripoSR Variant"

    variant: EnumProperty(
        name="Variant",
        items=[
            ('LIGHT', "TripoSR Light", "Check TripoSR Light"),
            ('BAKE', "TripoSR-Bake", "Check TripoSR-Bake"),
            ('TEXTURE_GEN', "TripoSR Texture Gen", "Check TripoSR texture generation"),
            ('PYTHONIC', "Pythonic TripoSR", "Check Pythonic TripoSR"),
            ('STARXSKY', "StarxSky TripoSR", "Check StarxSky TripoSR"),
            ('STEREO', "Stereo TripoSR", "Check Stereo TripoSR"),
        ],
        default='LIGHT',
    )
    _mode_property = "variant"
    _targets = {
        'LIGHT': 'check_triposr_light', 'BAKE': 'check_triposr_bake',
        'TEXTURE_GEN': 'check_triposr_texture_gen', 'PYTHONIC': 'check_pythonic_triposr',
        'STARXSKY': 'check_starxsky_triposr', 'STEREO': 'check_stereo_triposr',
    }


class FO4_OT_ShowTripoSRGuide(_ModeOperator, Operator):
    """Print a TripoSR guide to the System Console."""

    bl_idname = "fo4.show_triposr_guide"
    bl_label = "TripoSR Guide"

    guide: EnumProperty(
        name="Guide",
        items=[
            ('WORKFLOW', "Workflow Guide", "Complete TripoSR + texture workflow"),
            ('BAKING', "Baking Workflow", "TripoSR-Bake normal / AO / curvature / height workflow"),
            ('COMPARE', "Compare Variants", "Which TripoSR variant to use"),
            ('ALL', "All 14 Variants", "List every tool in the TripoSR family"),
            ('PYTHONIC', "Use Pythonic TripoSR (API guide)", "Status + Python integration guide for Pythonic TripoSR"),
        ],
        default='WORKFLOW',
    )
    _mode_property = "guide"
    _targets = {
        'WORKFLOW': 'show_triposr_workflow', 'BAKING': 'show_triposr_baking_workflow',
        'COMPARE': 'show_triposr_comparison', 'ALL': 'show_all_triposr_variants',
        'PYTHONIC': 'use_pythonic_triposr',
    }


class FO4_OT_ShowAIMeshToolInfo(_ModeOperator, Operator):
    """Show install / usage information for an AI mesh generator."""

    bl_idname = "fo4.show_ai_mesh_tool_info"
    bl_label = "About an AI Mesh Tool"

    tool: EnumProperty(
        name="Tool",
        items=[
            ('HUNYUAN3D', "Hunyuan3D-2", "About Hunyuan3D-2"),
            ('ZOEDEPTH', "ZoeDepth", "About ZoeDepth"),
            ('GET3D', "NVIDIA GET3D", "About GET3D"),
            ('GRADIO', "Gradio Web UI", "About the Gradio web interface"),
            ('SHAP_E', "Shap-E", "About Shap-E"),
            ('POINT_E', "Point-E", "About Point-E"),
        ],
        default='HUNYUAN3D',
    )
    _mode_property = "tool"
    _targets = {
        'HUNYUAN3D': 'show_hunyuan3d_info', 'ZOEDEPTH': 'show_zoedepth_info', 'GET3D': 'show_get3d_info',
        'GRADIO': 'show_gradio_info', 'SHAP_E': 'show_shap_e_info', 'POINT_E': 'show_point_e_info',
    }


class FO4_OT_GenerateTextureSet(_ModeOperator, Operator):
    """Generate a diffuse + normal + specular set from the description; optionally put it on the active mesh."""

    bl_idname = "fo4.generate_texture_set"
    bl_label = "Generate Texture Set"

    apply_to_active: BoolProperty(
        name="Apply to Active Mesh",
        description="Also install the generated maps on the active mesh's material",
        default=False,
    )

    def _target(self):
        return 'generate_and_apply_texture' if self.apply_to_active else 'generate_texture'

    def invoke(self, context, event):
        return self._dispatch('INVOKE_DEFAULT')


_CLASSES = (
    FO4_OT_ChooseGameAssetsPath,
    FO4_OT_BrowseGameAssetSource,
    FO4_OT_ReimportExternalUVs,
    FO4_OT_ConvertExternalAsset,
    FO4_OT_CopyPyNifExportProfile,
    FO4_OT_SavePyNifExportProfile,
    FO4_OT_ExportNifPipeline,
    FO4_OT_CreateMeshFromGameAssets,
    FO4_OT_CreateProceduralSkeleton,
    FO4_OT_UnwrapOrPackUVs,
    FO4_OT_OpenExternalUVTool,
    FO4_OT_CheckTripoSRVariant,
    FO4_OT_ShowTripoSRGuide,
    FO4_OT_ShowAIMeshToolInfo,
    FO4_OT_GenerateTextureSet,
)


def register():
    for cls in _CLASSES:
        bpy.utils.register_class(cls)
    # tick box for Generate Texture Set (2026-12-15); default off = the old Generate Texture behaviour
    bpy.types.Scene.fo4_tex_apply_to_active = BoolProperty(
        name="Apply to active mesh",
        description="After generating, install the maps on the active mesh's material",
        default=False,
    )


def unregister():
    try:
        del bpy.types.Scene.fo4_tex_apply_to_active
    except Exception:
        pass
    for cls in reversed(_CLASSES):
        bpy.utils.unregister_class(cls)
