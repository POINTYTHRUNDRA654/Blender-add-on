"""Shared entry points that keep the original operators and their settings available."""
import bpy
from bpy.props import EnumProperty
from bpy.types import Operator


class _ModeOperator:
    def _target(self):
        return self._targets[getattr(self, self._mode_property)]

    def _dispatch(self, call_context):
        operator = getattr(bpy.ops.fo4, self._target())
        if not operator.poll():
            self.report({'ERROR'}, "This option is unavailable in the current context")
            return {'CANCELLED'}
        # An invoked legacy tool owns its file selector or dialog. The selector
        # operator itself has no modal handler to keep running.
        try:
            result = operator(call_context)
        except RuntimeError as error:
            self.report({'ERROR'}, str(error).strip())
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
    _mode_property = "source"
    _targets = {
        'FO4': 'browse_fo4_assets',
        'UNITY': 'browse_unity_assets',
        'UNREAL': 'browse_unreal_assets',
    }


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


_CLASSES = (
    FO4_OT_ChooseGameAssetsPath,
    FO4_OT_BrowseGameAssetSource,
    FO4_OT_ReimportExternalUVs,
    FO4_OT_ConvertExternalAsset,
)


def register():
    for cls in _CLASSES:
        bpy.utils.register_class(cls)


def unregister():
    for cls in reversed(_CLASSES):
        bpy.utils.unregister_class(cls)
