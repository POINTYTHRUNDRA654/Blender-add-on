"""Check tutorial references and navigation in a registered Blender add-on.

Run with:
    blender -b --factory-startup --python-exit-code 1 --python test_tutorial_references.py
"""

import ast
import importlib.util
from pathlib import Path
import re
import sys
from types import SimpleNamespace

import bpy


ROOT = Path(__file__).resolve().parent
REFERENCE = re.compile(r"“([^”]+)”")
OP_ID = re.compile(r"\b(?:fo4|import_scene|export_scene)\.[a-z_][a-z_0-9]*\b")


def load_addon():
    spec = importlib.util.spec_from_file_location(
        "fo4addon", ROOT / "__init__.py", submodule_search_locations=[str(ROOT)]
    )
    addon = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = addon
    spec.loader.exec_module(addon)
    addon.register()
    # Background mode does not run the three-second registration timer.
    for handler in list(bpy.app.handlers.depsgraph_update_post):
        if handler.__module__ == addon.__name__ and handler.__name__ == "_phase2_depsgraph_fallback":
            handler(bpy.context.scene, bpy.context.evaluated_depsgraph_get())
    return addon


def string_value(node):
    return node.value if isinstance(node, ast.Constant) and isinstance(node.value, str) else None


def operator_exists(idname):
    category, operator = idname.split(".")
    try:
        getattr(getattr(bpy.ops, category), operator).get_rna_type()
        return True
    except (AttributeError, KeyError, RuntimeError):
        return False


def subclasses(base):
    for cls in base.__subclasses__():
        yield cls
        yield from subclasses(cls)


def source_button_labels():
    """Read aliases used by panel draws, including buttons with a dynamic count."""
    labels = {}

    def add(label, idname):
        if label and idname and OP_ID.fullmatch(idname):
            labels.setdefault(label, set()).add(idname)

    for path in ROOT.glob("*.py"):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8-sig"))):
            if not isinstance(node, ast.Call):
                continue
            method = getattr(node.func, "attr", None) or getattr(node.func, "id", None)
            indexes = {"operator": 0, "_op_props": 1, "_activation_op": 2}
            if method not in indexes or len(node.args) <= indexes[method]:
                continue
            index = indexes[method]
            text = next((kw.value for kw in node.keywords if kw.arg == "text"), None)
            if text is None and method == "_activation_op" and len(node.args) > index + 1:
                text = node.args[index + 1]
            label = string_value(text)
            if isinstance(text, ast.JoinedStr) and text.values:
                prefix = string_value(text.values[0])
                if prefix and prefix.endswith(" ("):
                    label = prefix[:-2]
            add(label, string_value(node.args[index]))
    return labels


class DrawRecorder:
    """Run the tutorial-only draw code without an open Blender window."""

    def __init__(self):
        self.labels = []
        self.operators = set()

    def label(self, *, text="", **kwargs):
        self.labels.append(text)

    def operator(self, idname, **kwargs):
        self.operators.add(idname)
        return SimpleNamespace()

    def row(self, **kwargs):
        return self

    column = row
    box = row

    def separator(self, **kwargs):
        pass


def watch_runtime(tutorial_system, tutorial_operators):
    """Use the same raise-event approach as the all-buttons smoke test."""
    monitoring = sys.monitoring
    tool = 4
    raised = []

    def on_raise(code, offset, exc):
        if (Path(code.co_filename).is_relative_to(ROOT)
                and not isinstance(exc, (StopIteration, StopAsyncIteration, GeneratorExit, ImportError))
                and not (Path(code.co_filename).name == "mossy_link.py" and isinstance(exc, OSError))):
            raised.append(f"{Path(code.co_filename).name}:{code.co_firstlineno}: {exc!r}")

    monitoring.use_tool_id(tool, "tutorial smoke")
    monitoring.register_callback(tool, monitoring.events.RAISE, on_raise)
    monitoring.set_events(tool, monitoring.events.RAISE)
    try:
        actions, drawn_ids = check_runtime(tutorial_system, tutorial_operators)
    finally:
        monitoring.set_events(tool, 0)
        monitoring.register_callback(tool, monitoring.events.RAISE, None)
        monitoring.free_tool_id(tool)
    return actions, drawn_ids, sorted(set(raised))


def check_runtime(tutorial_system, tutorial_operators):
    scene = bpy.context.scene
    choices = set(bpy.ops.fo4.start_tutorial.get_rna_type().properties["tutorial_type"].enum_items.keys())
    assert choices == set(tutorial_system.TUTORIALS), (choices, set(tutorial_system.TUTORIALS))
    actions = 0
    for key, tutorial in tutorial_system.TUTORIALS.items():
        assert bpy.ops.fo4.start_tutorial(tutorial_type=key) == {"FINISHED"}
        actions += 1
        for index in range(1, len(tutorial.steps)):
            assert bpy.ops.fo4.next_tutorial_step() == {"FINISHED"}
            assert scene.fo4_tutorial_step == index
            actions += 1
        for index in range(len(tutorial.steps) - 2, -1, -1):
            assert bpy.ops.fo4.previous_tutorial_step() == {"FINISHED"}
            assert scene.fo4_tutorial_step == index
            actions += 1

    for idname in ("show_detailed_setup", "show_help", "show_credits"):
        assert getattr(bpy.ops.fo4, idname)() == {"FINISHED"}
        actions += 1

    drawn_ids = set()
    setup = tutorial_operators.FO4_OT_ShowDetailedSetup
    for page, (_, heading, _) in enumerate(tutorial_operators._setup_steps()):
        layout = DrawRecorder()
        setup.draw(SimpleNamespace(page=page, layout=layout), bpy.context)
        assert heading in layout.labels
        drawn_ids.update(layout.operators)
    return actions, drawn_ids


def main():
    addon = load_addon()
    tutorial = addon.tutorial_system
    helpers = importlib.import_module(".tutorial_operators", addon.__name__)
    layout = importlib.import_module(".workflow_layout", addon.__name__)

    panel_labels = {cls.bl_label for cls in subclasses(bpy.types.Panel)
                    if cls.is_registered and getattr(cls, "bl_category", "") == "Fallout 4"}
    button_labels = source_button_labels()
    operator_ids = set()
    options = set()
    for name in dir(bpy.ops.fo4):
        op = getattr(bpy.ops.fo4, name)
        if not operator_exists(f"fo4.{name}"):
            continue
        rna = op.get_rna_type()
        button_labels.setdefault(rna.name, set()).add(f"fo4.{name}")
        for prop in rna.properties:
            options.add(prop.name)
            if prop.type == "ENUM":
                options.update(item.name for item in prop.enum_items)
    for _, _, _, _, buttons, _ in layout.STAGES:
        for idname, label, _ in buttons:
            button_labels.setdefault(label, set()).add(idname)
            operator_ids.add(idname)

    walkthrough = tutorial.TUTORIALS["layout_570"]
    assert [step.description.splitlines()[0] for step in walkthrough.steps] == [
        f"“{stage[1]}”" for stage in layout.STAGES
    ]
    descriptions = [step.description for guide in tutorial.TUTORIALS.values() for step in guide.steps]
    descriptions.extend(line for _, _, lines in helpers._setup_steps() for line in lines)
    descriptions.append(Path(helpers.__file__).read_text(encoding="utf-8").split("class FO4_OT_ShowHelp")[1].split("_CREDITS_SECTIONS")[0])
    labels = {label for description in descriptions for label in REFERENCE.findall(description)}
    operator_ids.update(idname for description in descriptions for idname in OP_ID.findall(description))
    missing_labels = sorted(
        label for label in labels if label not in panel_labels and label not in options
        and not any(operator_exists(idname) for idname in button_labels.get(label, ()))
    )
    actions, drawn_ids, raised = watch_runtime(tutorial, helpers)
    operator_ids.update(drawn_ids)
    missing_operators = sorted(idname for idname in operator_ids if not operator_exists(idname))
    print(f"TUTORIAL CHECK {len(tutorial.TUTORIALS)} guides, {len(walkthrough.steps)} stages, "
          f"{len(helpers._setup_steps())} setup pages, {actions} operator executions")
    print(f"TUTORIAL CHECK {len(labels)} labels, {len(operator_ids)} explicit operator IDs")
    print(f"TUTORIAL CHECK missing labels: {missing_labels}; missing operators: {missing_operators}")
    print(f'TUTORIAL CHECK n_swallowed={len(raised)} {raised}')
    if missing_labels or missing_operators or raised:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
