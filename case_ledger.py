"""Case ledger (add-on rebuild Phase 5, Claude 2026-12-14): the add-on remembers what it met and how sure it was.

Every Mesh Inspector run adds one line to <Blender config>/fo4_addon/case_ledger.jsonl (local only, nothing is sent
anywhere): time, object, source file, which button asked, body type, confidence, card/body/thin shares, triangles.
A result is FLAGGED "not covered yet" when the inspector is unsure (confidence < 0.60) or the shape is one of the rare
kinds the tools have no dedicated case for yet (MIXED, THIN_SHELL). Flagged cases are what the next upgrade should
cover; "Save Case Report" (fo4.export_case_report) writes them to a file the user can attach to a bug report.
Works the same with or without Mossy. The file is capped at ~2 MB (older half dropped).
"""
import json, os, time
import bpy
from bpy.props import StringProperty
from bpy.types import Operator

LOW_CONFIDENCE = 0.60
UNCOVERED = {"MIXED", "THIN_SHELL"}
MAX_BYTES = 2_000_000


def _path():
    d = os.path.join(bpy.utils.user_resource('CONFIG'), "fo4_addon")
    os.makedirs(d, exist_ok=True)
    return os.path.join(d, "case_ledger.jsonl")


def is_flagged(body_type, confidence):
    return confidence < LOW_CONFIDENCE or body_type in UNCOVERED


def record(obj, geometry, source="inspector", triangles=None, outcome=""):
    """Add one entry. Never raises (the ledger must not break a button)."""
    try:
        bt = getattr(geometry.body_type, "value", str(geometry.body_type))
        entry = {
            "time": time.strftime("%Y-%m-%d %H:%M:%S"), "object": obj.name,
            "file": obj.get("fo4_source_nif") or bpy.data.filepath or "", "source": source,
            "body_type": bt, "confidence": round(float(geometry.confidence), 3),
            "card": round(float(geometry.card_area_fraction), 3), "body": round(float(geometry.body_area_fraction), 3),
            "thin": round(float(geometry.thin_area_fraction), 3), "triangles": triangles, "outcome": outcome,
            "flagged": is_flagged(bt, float(geometry.confidence)),
        }
        p = _path()
        if os.path.isfile(p) and os.path.getsize(p) > MAX_BYTES:
            lines = open(p, encoding="utf-8").read().splitlines()
            open(p, "w", encoding="utf-8").write("\n".join(lines[len(lines) // 2:]) + "\n")
        with open(p, "a", encoding="utf-8") as f:
            f.write(json.dumps(entry) + "\n")
        return entry
    except Exception as e:  # pragma: no cover
        print(f"[case_ledger] not recorded: {e}")
        return None


def read_all():
    p = _path()
    if not os.path.isfile(p):
        return []
    out = []
    for line in open(p, encoding="utf-8"):
        try:
            out.append(json.loads(line))
        except Exception:
            pass
    return out


class FO4_OT_ExportCaseReport(Operator):
    """Save the shapes the add-on was unsure about (not covered yet) to a report file for a bug report"""
    bl_idname = "fo4.export_case_report"
    bl_label = "Save Case Report"
    bl_options = {'REGISTER'}

    filepath: StringProperty(subtype='FILE_PATH', default="")

    def execute(self, context):
        entries = read_all()
        flagged = [e for e in entries if e.get("flagged")]
        path = bpy.path.abspath(self.filepath) if self.filepath else os.path.join(
            os.path.expanduser("~"), "Desktop", f"fo4_addon_case_report_{time.strftime('%Y%m%d_%H%M')}.json")
        try:
            os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
            json.dump({"blender": bpy.app.version_string, "entries": len(entries), "flagged": flagged},
                      open(path, "w", encoding="utf-8"), indent=1)
        except OSError as e:
            self.report({'ERROR'}, f"Could not write the report: {e}")
            return {'CANCELLED'}
        self.report({'INFO'}, f"Case report: {len(flagged)} shape(s) not covered yet out of {len(entries)} -> {path}")
        return {'FINISHED'}

    def invoke(self, context, event):
        return self.execute(context)


classes = (FO4_OT_ExportCaseReport,)


def register():
    for c in classes:
        try:
            bpy.utils.register_class(c)
        except Exception as e:
            print(f"[case_ledger] {c.__name__}: {e}")


def unregister():
    for c in reversed(classes):
        try:
            bpy.utils.unregister_class(c)
        except Exception:
            pass
