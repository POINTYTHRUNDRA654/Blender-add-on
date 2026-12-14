"""Round-trip guard (DEVELOPER ONLY, Billy 2026-12-14).

Export a NIF, re-import the same file: the add-on proves the re-imported scene matches what was exported, before
anyone keeps working on it (example bug it exists for: collision came back bigger after a round trip).

- Active only when the marker file  <Blender config>/fo4_dev_mode.enable  exists (Billy's PC). Otherwise nothing is
  wrapped and nothing is written: public users never see it.
- Wraps PyNifly's own export and import operators (every export path of this add-on goes through them).
- Export: fingerprint of the exported objects (and their children, e.g. collision) -> <config>/fo4_roundtrip/<sha1>.json
  keyed by the written file's SHA-1.
- Import: if the imported file has a fingerprint, the new objects are measured and compared. Match = one INFO line.
  Mismatch = WARNING listing the differences + an issue folder for Claude/Codex:
  <issues dir>/<date time> <nif name>/report.md, fingerprint.json, imported.json, the NIF and a copy of the .blend.
  Issues dir = first line of the marker file, else E:\\Tools\\AI-Team\\addon_issues. A line is added to BOARD.md
  next to it if that file exists.
Uniform whole-model scale (import scale setting) is reported separately and divided out before comparing.
"""
import os, json, hashlib, time, shutil, re
import bpy
import numpy as np

MARKER = "fo4_dev_mode.enable"
DEFAULT_ISSUES = r"E:\Tools\AI-Team\addon_issues"
TOL_DIM = 0.02      # 2 % size per axis
TOL_POS = 0.01      # 1 % of model size
TOL_VOL = 0.03      # 3 % volume
_installed = {}


def _config_dir():
    try:
        return bpy.utils.user_resource('CONFIG')
    except Exception:
        return ""


def dev_mode():
    p = os.path.join(_config_dir(), MARKER)
    return os.path.isfile(p)


def _issues_dir():
    try:
        first = open(os.path.join(_config_dir(), MARKER), encoding="utf-8").readline().strip()
        if first:
            return first
    except Exception:
        pass
    return DEFAULT_ISSUES


def _cache_dir():
    d = os.path.join(_config_dir(), "fo4_roundtrip")
    os.makedirs(d, exist_ok=True)
    return d


def _sha1(path):
    h = hashlib.sha1()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _base(name):
    return re.sub(r"\.\d{3}$", "", name)


def _kind(obj):
    n = obj.name.lower()
    if n.startswith(("bhk", "ucx")) or "collision" in n or "physics" in n:
        return "collision"
    return "mesh" if obj.type == 'MESH' else obj.type.lower()


def measure(obj):
    d = {"name": _base(obj.name), "kind": _kind(obj), "type": obj.type}
    mw = obj.matrix_world
    d["location"] = [round(v, 5) for v in mw.translation]
    if obj.type != 'MESH' or not len(obj.data.vertices):
        return d
    me = obj.data
    co = np.empty(len(me.vertices) * 3); me.vertices.foreach_get("co", co); co = co.reshape(-1, 3)
    m = np.array(mw); w = co @ m[:3, :3].T + m[:3, 3]
    lo, hi = w.min(0), w.max(0)
    me.calc_loop_triangles()
    tri = np.empty(len(me.loop_triangles) * 3, dtype=np.int64); me.loop_triangles.foreach_get("vertices", tri)
    tri = tri.reshape(-1, 3)
    a, b, c = w[tri[:, 0]], w[tri[:, 1]], w[tri[:, 2]]
    vol = abs(float(np.einsum("ij,ij->i", a, np.cross(b, c)).sum()) / 6.0)
    # unique positions: PyNifly splits vertices at UV/normal seams on export, which is normal, not a change
    upos = len(np.unique(np.round(co, 4), axis=0))
    d.update({"verts": upos, "tris": int(len(tri)), "dims": [round(float(x), 5) for x in hi - lo],
              "center": [round(float(x), 5) for x in (lo + hi) / 2], "volume": round(vol, 5),
              "materials": [s.material.name for s in obj.material_slots if s.material],
              "uv_layers": len(me.uv_layers), "color_attrs": sorted(a.name for a in me.color_attributes)})
    if me.uv_layers:
        uv = np.empty(len(me.loops) * 2); me.uv_layers.active.data.foreach_get("uv", uv); uv = uv.reshape(-1, 2)
        d["uv_bounds"] = [round(float(x), 4) for x in (*uv.min(0), *uv.max(0))]
    return d


def _with_children(objs):
    out, seen = [], set()
    def add(o):
        if o.name in seen:
            return
        seen.add(o.name); out.append(o)
        for ch in o.children:
            add(ch)
    for o in objs:
        add(o)
    return out


def compare(fp, imported):
    """Return (scale_note, differences list)."""
    diffs = []
    exp = {}
    for d in fp["objects"]:
        exp.setdefault((d["kind"], d["name"]), []).append(d)
    got = {}
    for d in imported:
        got.setdefault((d["kind"], d["name"]), []).append(d)
    # whole-model scale from regular meshes
    ratios = []
    for k, lst in exp.items():
        if k[0] == "mesh" and k in got and lst[0].get("dims") and got[k][0].get("dims"):
            for e_, g_ in zip(sorted(lst[0]["dims"]), sorted(got[k][0]["dims"])):
                if e_ > 1e-6:
                    ratios.append(g_ / e_)
    s = float(np.median(ratios)) if ratios else 1.0
    scale_note = "" if abs(s - 1) <= TOL_DIM else f"whole model came back x{s:.4f} (import scale setting?) - divided out below"
    size = max([max(d.get("dims", [0])) for d in fp["objects"]] + [1e-6])
    for k in sorted(set(exp) | set(got)):
        e_list, g_list = exp.get(k, []), got.get(k, [])
        if len(e_list) != len(g_list):
            diffs.append(f"{k[0]} '{k[1]}': exported {len(e_list)}, re-imported {len(g_list)}")
        for e_, g_ in zip(sorted(e_list, key=lambda d: d.get("center", [0])), sorted(g_list, key=lambda d: d.get("center", [0]))):
            tag = f"{k[0]} '{k[1]}'"
            if e_.get("dims") and g_.get("dims"):
                for ax, ev, gv in zip("XYZ", e_["dims"], g_["dims"]):
                    gv = gv / s
                    if ev > size * 1e-4 and abs(gv / ev - 1) > TOL_DIM:
                        diffs.append(f"{tag}: size {ax} {ev:.4g} -> {gv:.4g} ({100 * (gv / ev - 1):+.1f}%)")
                sh = float(np.linalg.norm(np.array(g_["center"]) / s - np.array(e_["center"])))
                if sh > TOL_POS * size:
                    diffs.append(f"{tag}: moved {sh:.4g} ({100 * sh / size:.1f}% of model size)")
                if e_.get("volume", 0) > 1e-9:
                    vr = g_.get("volume", 0) / (s ** 3) / e_["volume"]
                    if abs(vr - 1) > TOL_VOL:
                        diffs.append(f"{tag}: volume {100 * (vr - 1):+.1f}%")
                for key in ("verts", "tris"):
                    if e_.get(key) != g_.get(key):
                        diffs.append(f"{tag}: {key} {e_.get(key)} -> {g_.get(key)}")
                if k[0] == "mesh":
                    # material NAMES are not compared: PyNifly renames them on import (e.g. 'Cube.Mat')
                    if len(e_.get("materials", [])) != len(g_.get("materials", [])):
                        diffs.append(f"{tag}: material count {len(e_.get('materials', []))} -> {len(g_.get('materials', []))}")
                    if e_.get("uv_bounds") and g_.get("uv_bounds") and max(abs(x - y) for x, y in zip(e_["uv_bounds"], g_["uv_bounds"])) > 0.002:
                        diffs.append(f"{tag}: UV range {e_['uv_bounds']} -> {g_['uv_bounds']}")
    return scale_note, diffs


def _write_issue(nif_path, fp, imported, scale_note, diffs):
    root = _issues_dir()
    stamp = time.strftime("%Y-%m-%d %H%M")
    folder = os.path.join(root, f"{stamp} {os.path.splitext(os.path.basename(nif_path))[0]}")
    os.makedirs(folder, exist_ok=True)
    try:
        ver = ".".join(map(str, next((m.bl_info.get("version", ()) for m in __import__("addon_utils").modules()
                                      if m.__name__ == __package__), ())))
    except Exception:
        ver = "?"
    lines = [f"# Round-trip mismatch: {os.path.basename(nif_path)}", "",
             f"- NIF: `{nif_path}`", f"- Exported: {fp.get('time')}  re-imported: {time.strftime('%Y-%m-%d %H:%M:%S')}",
             f"- Blender {bpy.app.version_string}, add-on {ver}", f"- Blend: `{bpy.data.filepath or '(unsaved)'}`", ""]
    if scale_note:
        lines += [f"Note: {scale_note}", ""]
    lines += ["## Differences", ""] + [f"- {d}" for d in diffs]
    open(os.path.join(folder, "report.md"), "w", encoding="utf-8").write("\n".join(lines) + "\n")
    json.dump(fp, open(os.path.join(folder, "fingerprint.json"), "w"), indent=1)
    json.dump(imported, open(os.path.join(folder, "imported.json"), "w"), indent=1)
    try:
        shutil.copy2(nif_path, folder)
    except Exception:
        pass
    try:
        bpy.ops.wm.save_as_mainfile(filepath=os.path.join(folder, "scene_after_reimport.blend"), copy=True)
    except Exception as e:
        print(f"[roundtrip] could not save .blend copy: {e}")
    board = os.path.join(os.path.dirname(root), "BOARD.md")
    if os.path.isfile(board):
        try:
            s = open(board, encoding="utf-8").read()
            line = f"- ADDON ISSUE {stamp}: round-trip mismatch {os.path.basename(nif_path)} ({len(diffs)} differences) -> {folder}\n"
            s = s.replace("## Working right now\n", "## Working right now\n" + line, 1).replace(
                "## Working right now\r\n", "## Working right now\r\n" + line, 1)
            open(board, "w", encoding="utf-8").write(s)
        except Exception:
            pass
    return folder


def _wrap_export(cls):
    orig = cls.execute

    def execute(self, context):
        objs = _with_children(list(context.selected_objects) or ([context.active_object] if context.active_object else []))
        snap = [measure(o) for o in objs if o.type not in ('CAMERA', 'LIGHT')]   # never written to a NIF
        result = orig(self, context)
        try:
            path = bpy.path.abspath(getattr(self, "filepath", ""))
            # PyNifly's export returns an EMPTY set on success (only 'CANCELLED' on failure)
            if 'CANCELLED' not in result and path and os.path.isfile(path) and snap:
                fp = {"path": path, "time": time.strftime("%Y-%m-%d %H:%M:%S"), "objects": snap}
                json.dump(fp, open(os.path.join(_cache_dir(), _sha1(path) + ".json"), "w"), indent=1)
                print(f"[roundtrip] fingerprint saved for {os.path.basename(path)} ({len(snap)} objects)")
        except Exception as e:
            print(f"[roundtrip] fingerprint not saved: {e}")
        return result
    execute._fo4_roundtrip = True
    cls.execute = execute


def _wrap_import(cls):
    orig = cls.execute

    def execute(self, context):
        before = set(bpy.data.objects.keys())
        result = orig(self, context)
        try:
            path = bpy.path.abspath(getattr(self, "filepath", ""))
            if 'CANCELLED' in result or not os.path.isfile(path):
                return result
            fpf = os.path.join(_cache_dir(), _sha1(path) + ".json")
            if not os.path.isfile(fpf):
                return result
            fp = json.load(open(fpf))
            new = [bpy.data.objects[n] for n in bpy.data.objects.keys() if n not in before]
            imported = [measure(o) for o in new if o.type not in ('CAMERA', 'LIGHT')]
            scale_note, diffs = compare(fp, imported)
            if not diffs:
                self.report({'INFO'}, "Round-trip OK: matches what was exported" + (f" ({scale_note})" if scale_note else ""))
            else:
                folder = _write_issue(path, fp, imported, scale_note, diffs)
                self.report({'WARNING'}, f"Round-trip MISMATCH ({len(diffs)}): {diffs[0]}"
                            + (f" (+{len(diffs) - 1} more)" if len(diffs) > 1 else "") + f" - report: {folder}")
            print("[roundtrip]", "OK" if not diffs else "\n  ".join(["MISMATCH"] + diffs))
        except Exception as e:
            print(f"[roundtrip] check skipped: {e}")
        return result
    execute._fo4_roundtrip = True
    cls.execute = execute


def install():
    """Wrap PyNifly's operators once. Safe to call repeatedly; does nothing outside dev mode."""
    if not dev_mode():
        return False
    for idname, wrap in (("EXPORT_SCENE_OT_pynifly", _wrap_export), ("IMPORT_SCENE_OT_pynifly", _wrap_import)):
        cls = bpy.types.Operator.bl_rna_get_subclass_py(idname)
        if cls is None or getattr(cls.execute, "_fo4_roundtrip", False):
            continue
        # Blender binds an operator's execute() when the class is registered, so re-register after wrapping.
        try:
            bpy.utils.unregister_class(cls)
        except Exception:
            pass
        wrap(cls)
        bpy.utils.register_class(cls)
        _installed[idname] = True
    return bool(_installed)
