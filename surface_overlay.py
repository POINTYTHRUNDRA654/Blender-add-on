"""Surface Overlay (Claude 2026-12-17, Billy: "an overlay process ... take a flat plane, add your material, normal
and specular maps, wrap it to whatever you are applying it to ... like the tree bark ... organic (moss), wet,
rusty metal, chipped/cracked paint ... it has to be smart, tell where it would form, not plop it anywhere").

What it does: builds a NEW mesh object, a thin shell that follows the selected mesh's surface, carrying its own
tiling textures (diffuse / normal / specular). The selected mesh and its textures are never changed; the overlay is
an extra shape on top, the way the tree-bark moss layer works (E:\\Tools\\TreeLayers).

Where the layer forms is decided per vertex from the real shape, not painted at random:
    facing      up / sideways / underneath (+ north side for moss)          from the vertex normals
    crevices    concave vs convex (sharp exposed edges)                     curvature over the edges, two scales
    shelter     how much open sky a point sees                               rays cast over the upper hemisphere
    height      low parts stay damp                                          height inside the object
    run-off     water/rust runs DOWN the surface from where it starts       flow along descending edges
    patches     nothing in nature is uniform                                 3D noise, two sizes
Each type combines those the way the material forms in nature (see _score). The area that gets the layer is the
chosen coverage; its edge is soft (vertex alpha, PyNifly's VERTEX_ALPHA layer) and is broken up by the texture's
own detail (moss clumps survive at the edge, gaps go first), so it reads as grown, not stamped.

FO4: the overlay's material is built from PyNifly's own "Fallout 4 MTS" + "AlphaProperty" shader nodes, so the NIF
export writes its textures, vertex colours/alpha and NiAlphaProperty (alpha test for moss/paint, alpha blend for
wet/rust). It sits in the same parent as the selected mesh and carries its game-unit scale tag.
"""
from __future__ import annotations

import math
import os
import sys
import tempfile
from pathlib import Path

import bpy
import bmesh
import numpy as np
from bpy.props import EnumProperty, FloatProperty, IntProperty, StringProperty, FloatVectorProperty
from bpy.types import Operator
from mathutils import Vector, noise
from mathutils.bvhtree import BVHTree

# type: label, coverage, repeat (game units per texture repeat), lift (game units; 0.15+ so it never z-fights), thickness, alpha mode
TYPES = {
    "MOSS":          ("Moss (organic)",  0.45, 74.0, 0.20, 2.5, "TEST"),   # 2.5 units ~ 3.5 cm cushion
    "WET":           ("Wet",             0.40, 120.0, 0.15, 0.0, "BLEND"),
    "RUST":          ("Rust (metal)",    0.38, 100.0, 0.15, 0.0, "BLEND"),
    "CHIPPED_PAINT": ("Chipped / cracked paint", 0.78, 90.0, 0.20, 0.0, "TEST"),
}


# ---------------------------------------------------------------- helpers

def _unit(obj):
    """Game units per Blender unit for this object (1/70 import shrink tag, else game units)."""
    try:
        return float(obj.get("fo4_unit_scale", 1.0)) or 1.0
    except Exception:
        return 1.0


def _smoothstep(a, b, x):
    t = np.clip((x - a) / max(b - a, 1e-9), 0.0, 1.0)
    return t * t * (3 - 2 * t)


def _norm01(x, lo_pct=2, hi_pct=98):
    lo, hi = np.percentile(x, lo_pct), np.percentile(x, hi_pct)
    return np.clip((x - lo) / max(hi - lo, 1e-9), 0.0, 1.0)


def _pynifly_shaders_blend():
    for name, m in list(sys.modules.items()):
        if name.endswith("io_scene_nifly.blender_defs") and hasattr(m, "asset_path"):
            for fn in ("shaders.blend", "Shaders.blend"):
                p = os.path.join(m.asset_path, fn)
                if os.path.isfile(p):
                    return p
    try:
        import addon_utils
        for mod in addon_utils.modules():
            if mod.__name__.endswith("io_scene_nifly"):
                d = os.path.join(os.path.dirname(mod.__file__), "blender_assets")
                for fn in ("shaders.blend", "Shaders.blend"):
                    if os.path.isfile(os.path.join(d, fn)):
                        return os.path.join(d, fn)
    except Exception:
        pass
    return None


def _group(name, asset):
    g = bpy.data.node_groups.get(name)
    if g is None and asset:
        with bpy.data.libraries.load(asset) as (src, dst):
            if name in src.node_groups:
                dst.node_groups = [name]
        g = bpy.data.node_groups.get(name)
    return g


# ---------------------------------------------------------------- periodic noise for starter textures

def _pnoise(size, cells, rng):
    """Seamless (wrapping) smooth value noise, size x size, `cells` lattice cells per side."""
    g = rng.random((cells, cells)).astype(np.float32)
    t = np.arange(size, dtype=np.float32) * cells / size
    i0 = t.astype(int) % cells; i1 = (i0 + 1) % cells; f = t - np.floor(t); f = f * f * (3 - 2 * f)
    a = g[i0][:, i0]; b = g[i0][:, i1]; c = g[i1][:, i0]; d = g[i1][:, i1]
    fx = f[None, :]; fy = f[:, None]
    return (a * (1 - fx) + b * fx) * (1 - fy) + (c * (1 - fx) + d * fx) * fy


def _fbm(size, rng, base=4, octaves=5):
    out = np.zeros((size, size), np.float32); amp = 1.0; tot = 0.0
    for o in range(octaves):
        out += amp * _pnoise(size, base * 2 ** o, rng); tot += amp; amp *= 0.5
    return out / tot


def _cracks(size, rng, cells=10):
    """Seamless crack network: F2 - F1 Voronoi distance (small = crack), each pixel checks its 3x3 cells."""
    jit = rng.random((cells, cells, 2)).astype(np.float32)
    yy, xx = np.mgrid[0:size, 0:size].astype(np.float32) * cells / size
    cy, cx = np.floor(yy).astype(int), np.floor(xx).astype(int)
    f1 = np.full((size, size), 9.0, np.float32); f2 = np.full((size, size), 9.0, np.float32)
    for oy in (-1, 0, 1):
        for ox in (-1, 0, 1):
            ny, nx = cy + oy, cx + ox
            j = jit[ny % cells, nx % cells]
            d = np.hypot(yy - (ny + j[..., 0]), xx - (nx + j[..., 1]))
            m = d < f1
            f2 = np.where(m, f1, np.minimum(f2, d)); f1 = np.where(m, d, f1)
    return f2 - f1


def _normal_from_height(hgt, strength):
    """DirectX (FO4) tangent-space normal map from a height field, wrapping at the borders."""
    dx = (np.roll(hgt, -1, 1) - np.roll(hgt, 1, 1)) * strength
    dy = (np.roll(hgt, -1, 0) - np.roll(hgt, 1, 0)) * strength
    n = np.stack([-dx, dy, np.ones_like(hgt)], -1)     # DirectX: green points down
    n /= np.linalg.norm(n, axis=-1, keepdims=True)
    return n * 0.5 + 0.5


def _save_png(name, rgba, folder, colorspace):
    h, w = rgba.shape[:2]
    img = bpy.data.images.get(name) or bpy.data.images.new(name, w, h, alpha=True)
    if tuple(img.size) != (w, h):
        img.scale(w, h)
    img.colorspace_settings.name = colorspace
    img.pixels.foreach_set(np.ascontiguousarray(rgba[::-1], np.float32).ravel())   # Blender rows are bottom-up
    p = Path(folder) / f"{name}.png"
    img.filepath_raw = str(p); img.file_format = 'PNG'; img.alpha_mode = 'STRAIGHT'
    img.save()
    return img


def starter_textures(kind, folder, size=1024, seed=11, paint_color=(0.30, 0.45, 0.42)):
    """Built-in starter maps (seamless, procedural). Real photo maps look better: pick your own in the dialog."""
    rng = np.random.default_rng(seed)
    big = _fbm(size, rng, 3, 5); fine = _fbm(size, rng, 24, 3)
    if kind == "MOSS":
        clump = np.clip((fine - 0.35) * 2.2 + (big - 0.5) * 0.6, 0, 1)
        base = np.array([0.16, 0.30, 0.06]); tip = np.array([0.42, 0.55, 0.12]); dry = np.array([0.30, 0.28, 0.10])
        rgb = base + (tip - base) * clump[..., None]
        rgb = rgb * (1 - 0.35 * big[..., None]) + dry * 0.35 * big[..., None]
        a = np.clip(0.25 + clump * 1.2, 0, 1)
        hgt = clump * 0.8 + fine * 0.2; ns, spec = 6.0, (0.10, 0.25)
    elif kind == "WET":
        rgb = np.zeros((size, size, 3)) + np.array([0.020, 0.018, 0.015])
        a = np.clip(0.45 + (big - 0.5) * 0.5, 0, 1)
        hgt = fine * 0.3; ns, spec = 1.5, (0.85, 0.92)
    elif kind == "RUST":
        pit = np.clip((0.42 - fine) * 4, 0, 1)
        c1 = np.array([0.32, 0.12, 0.04]); c2 = np.array([0.55, 0.26, 0.08]); c3 = np.array([0.12, 0.06, 0.03])
        rgb = c1 + (c2 - c1) * big[..., None]; rgb = rgb * (1 - pit[..., None]) + c3 * pit[..., None]
        a = np.clip(0.55 + (big - 0.5) * 0.9 + pit * 0.3, 0, 1)
        hgt = big * 0.4 + fine * 0.4 - pit * 0.6; ns, spec = 4.0, (0.15, 0.20)
    else:  # CHIPPED_PAINT
        cr = _cracks(size, rng, 9)
        crack = 1 - _smoothstep(0.02, 0.07, cr)
        col = np.array(paint_color[:3], np.float64)
        rgb = col * (0.85 + 0.25 * big[..., None]) * (1 - 0.15 * fine[..., None])
        a = np.clip(1 - crack * 1.2, 0, 1)
        hgt = (1 - crack) * 0.6 + fine * 0.05; ns, spec = 5.0, (0.30, 0.45)
    os.makedirs(folder, exist_ok=True)
    d = np.concatenate([np.clip(rgb, 0, 1), a[..., None]], -1).astype(np.float32)
    n = np.concatenate([_normal_from_height(hgt.astype(np.float32), ns), np.ones((size, size, 1))], -1).astype(np.float32)
    s = np.zeros((size, size, 4), np.float32); s[..., 0] = spec[0]; s[..., 1] = spec[1]; s[..., 3] = 1
    tag = kind.lower()
    return (_save_png(f"overlay_{tag}_d", d, folder, 'sRGB'),
            _save_png(f"overlay_{tag}_n", n, folder, 'Non-Color'),
            _save_png(f"overlay_{tag}_s", s, folder, 'Non-Color'))


def breakup_alpha_copy(img, folder, strength=1.0):
    """A copy of a diffuse that has no usable alpha, with alpha from its own detail: bright, raised clumps keep
    alpha 1, the darker gaps between them fade first. Times the vertex alpha this gives a ragged natural edge.
    The original file is never written."""
    w, h = img.size
    px = np.empty(w * h * 4, np.float32); img.pixels.foreach_get(px); px = px.reshape(h, w, 4)
    lum = px[..., :3] @ np.array([0.2126, 0.7152, 0.0722], np.float32)
    k = max(3, w // 64)
    c = np.cumsum(np.cumsum(np.pad(lum, ((k, k), (k, k)), mode='wrap'), 0), 1)
    blur = (c[2 * k:, 2 * k:] - c[:-2 * k, 2 * k:] - c[2 * k:, :-2 * k] + c[:-2 * k, :-2 * k]) / (2 * k) ** 2
    blur = blur[:h, :w]
    hp = lum - blur
    a = np.clip(0.62 + hp / max(float(hp.std()) * 2.2, 1e-4) * strength, 0, 1)
    out = px.copy(); out[..., 3] = a
    stem = Path(bpy.path.abspath(img.filepath)).stem if img.filepath else img.name.rsplit(".", 1)[0]
    os.makedirs(folder, exist_ok=True)
    return _save_png(f"{stem}_overlay", out[::-1], folder, img.colorspace_settings.name or 'sRGB')


# ---------------------------------------------------------------- where the layer forms

def _fields(me, M, unit, bvh, seed, north=(0, 1, 0)):
    nv = len(me.vertices)
    co = np.empty(nv * 3, np.float32); me.vertices.foreach_get("co", co); co = co.reshape(-1, 3)
    nrm = np.empty(nv * 3, np.float32)
    try:
        me.vertex_normals.foreach_get("vector", nrm)
    except AttributeError:                                # Blender < 4.1
        me.vertices.foreach_get("normal", nrm)
    nrm = nrm.reshape(-1, 3)
    Mw = np.array(M, np.float64); R = np.array(M.to_3x3().inverted().transposed(), np.float64)
    P = co @ Mw[:3, :3].T + Mw[:3, 3]
    N = nrm @ R.T; N /= np.maximum(np.linalg.norm(N, axis=1, keepdims=True), 1e-9)
    Pg = P * unit                                         # game units
    ed = np.empty(len(me.edges) * 2, np.int64); me.edges.foreach_get("vertices", ed); ed = ed.reshape(-1, 2)
    i, j = ed[:, 0], ed[:, 1]
    d = Pg[j] - Pg[i]; L = np.maximum(np.linalg.norm(d, axis=1), 1e-6)
    # crevice (+) / exposed edge (-): neighbours above the tangent plane = concave
    cav = np.zeros(nv); cnt = np.zeros(nv)
    np.add.at(cav, i, np.einsum('ij,ij->i', N[i], d) / L); np.add.at(cav, j, np.einsum('ij,ij->i', N[j], -d) / L)
    np.add.at(cnt, i, 1); np.add.at(cnt, j, 1)
    cav = cav / np.maximum(cnt, 1)

    def smooth(x, it):
        for _ in range(it):
            s = np.zeros_like(x); np.add.at(s, i, x[j]); np.add.at(s, j, x[i])
            x = 0.5 * x + 0.5 * s / np.maximum(cnt, 1)
        return x
    cav = 0.5 * smooth(cav, 3) + 0.5 * smooth(cav, 14)
    cav = np.clip(cav / max(np.percentile(np.abs(cav), 90), 1e-6), -1, 1)
    z = Pg[:, 2]; hgt = (z - z.min()) / max(z.max() - z.min(), 1e-6)
    size_g = float(np.linalg.norm(Pg.max(0) - Pg.min(0)))
    # open sky: fraction of upper-hemisphere rays that escape (Fibonacci directions)
    dirs = []
    for k in range(10):
        zz = 0.15 + 0.85 * (k + 0.5) / 10; r = math.sqrt(1 - zz * zz); a = k * 2.399963
        dirs.append(Vector((r * math.cos(a), r * math.sin(a), zz)))
    sky = np.full(nv, np.nan)
    step = max(1, nv // 20000)
    eps = 0.5 / unit; far = size_g / unit
    for v in range(0, nv, step):
        o = Vector(P[v]) + Vector(N[v]) * eps
        free = 0
        for dv in dirs:
            if dv.dot(Vector(N[v])) < -0.2:
                continue
            hit = bvh.ray_cast(o, dv, far)
            free += hit[0] is None
        sky[v] = free / len(dirs)
    for _ in range(40):                                 # fill the vertices that were not sampled
        miss = np.isnan(sky)
        if not miss.any():
            break
        s = np.zeros(nv); c = np.zeros(nv); ok = ~np.isnan(sky); sv = np.where(ok, sky, 0)
        np.add.at(s, i, sv[j]); np.add.at(c, i, ok[j]); np.add.at(s, j, sv[i]); np.add.at(c, j, ok[i])
        sky = np.where(miss & (c > 0), s / np.maximum(c, 1), sky)
    sky = np.nan_to_num(sky, nan=0.5)
    off = Vector((seed * 17.31, seed * 5.13, seed * 9.71))
    feat = max(size_g * 0.22, 20.0)
    nl = np.array([noise.noise(Vector(p) / feat + off) for p in Pg]) * 0.5 + 0.5
    nf = np.array([noise.noise(Vector(p) / (feat * 0.22) + off * 2) for p in Pg]) * 0.5 + 0.5
    return dict(P=P, Pg=Pg, N=N, cav=cav, hgt=hgt, sky=sky, nl=_norm01(nl), nf=_norm01(nf),
                edges=ed, L=L, cnt=cnt, north=np.array(north, np.float64), size=size_g)


def _flow(F, src, run=0.35):
    """Run-off: a source value travels DOWN the surface along descending edges, fading with distance and
    faster on steep parts (streaks below rust spots, wet runs below exposed tops)."""
    z = F["Pg"][:, 2]; ed = F["edges"]; L = F["L"]; runlen = max(F["size"] * run, 10.0)
    nbr = [[] for _ in range(len(z))]
    for (a, b), l in zip(ed, L):
        if z[a] > z[b]:
            nbr[a].append((b, l, (z[a] - z[b]) / l))
        elif z[b] > z[a]:
            nbr[b].append((a, l, (z[b] - z[a]) / l))
    f = src.astype(np.float64).copy()
    for v in np.argsort(-z):
        fv = f[v]
        if fv < 0.02:
            continue
        for u, l, steep in nbr[v]:
            val = fv * math.exp(-l / runlen) * (0.55 + 0.45 * min(1.0, steep))
            if val > f[u]:
                f[u] = val
    return f


def _score(kind, F):
    up = np.clip(F["N"][:, 2], 0, 1); down = np.clip(-F["N"][:, 2], 0, 1); side = 1 - np.abs(F["N"][:, 2])
    north = np.clip(F["N"] @ F["north"], 0, 1)
    conc = np.clip(F["cav"], 0, 1); conv = np.clip(-F["cav"], 0, 1)
    low = 1 - F["hgt"]; sky = F["sky"]; shelter = 1 - sky; nl, nf = F["nl"], F["nf"]
    if kind == "MOSS":     # damp, shaded, up/north facing, crevices first; not on undersides or sharp exposed edges
        return (1.0 * up ** 0.7 + 0.35 * side * (0.5 + 0.5 * north) + 0.6 * conc + 0.3 * low
                + 0.25 * shelter * (1 - down) - 1.3 * down - 0.45 * conv + 0.9 * nl + 0.3 * nf)
    if kind == "WET":      # water collects low and in crevices, runs down from rain-exposed tops
        runs = _flow(F, up * sky * (0.6 + 0.4 * nl), run=0.45)
        return 0.8 * low ** 1.5 + 0.9 * conc + 0.7 * runs + 0.25 * up * sky - 0.35 * conv + 0.35 * nl + 0.15 * nf
    if kind == "RUST":     # starts at worn edges and water traps, streaks downward
        src = np.clip(0.8 * conv + 0.7 * conc + 0.5 * (nl - 0.5) + 0.2 * low, 0, None)
        src = src / max(np.percentile(src, 98), 1e-6)
        return np.maximum(src, 0.85 * _flow(F, src, run=0.30)) + 0.3 * nf
    # CHIPPED_PAINT: paint is everywhere except chips at exposed edges/corners and scuffs low down
    chip = 1.1 * conv + 0.35 * nf + 0.2 * nl + 0.15 * low * side
    return -chip


def _alpha_from_score(score, area, coverage, softness=0.18):
    order = np.argsort(-score); acc = np.cumsum(area[order]) / max(area.sum(), 1e-12)
    k = int(np.searchsorted(acc, coverage)); k = min(max(k, 0), len(score) - 1)
    t = score[order[k]]
    band = softness * max(float(np.std(score)), 1e-6)
    return _smoothstep(t - band, t + band, score)


# ---------------------------------------------------------------- the operator

class FO4_OT_AddSurfaceOverlay(Operator):
    """Add a natural surface layer ON TOP of the selected mesh (moss, wet, rust or chipped paint): a thin shell that
    follows the surface, with its own tiling diffuse/normal/specular, placed where the material forms in nature.
    The selected mesh and its textures are not changed"""

    bl_idname = "fo4.add_surface_overlay"
    bl_label = "Add Surface Overlay"
    bl_options = {"REGISTER", "UNDO"}

    overlay_type: EnumProperty(name="Overlay", items=[(k, v[0], "") for k, v in TYPES.items()], default="MOSS")
    diffuse_path: StringProperty(name="Diffuse (_d)", subtype='FILE_PATH',
                                 description="Your tiling colour texture. Empty = built-in starter texture")
    normal_path: StringProperty(name="Normal (_n)", subtype='FILE_PATH', description="Optional")
    specular_path: StringProperty(name="Specular (_s)", subtype='FILE_PATH', description="Optional")
    coverage: FloatProperty(name="Coverage", min=0.02, max=0.98, default=-1.0,
                            description="Share of the surface that gets the layer (-1 = the type's default)")
    repeat_size: FloatProperty(name="Texture Repeat (game units)", min=5.0, max=2000.0, default=-1.0,
                               description="Real-world size of one texture repeat (-1 = the type's default)")
    thickness: FloatProperty(name="Thickness (game units)", min=0.0, max=30.0, default=-1.0,
                             description="Moss: cushion depth at the middle of a patch, thinning to the edge (-1 = 2.5 units, about 3.5 cm)")
    edge_breakup: FloatProperty(name="Edge Breakup", min=0.0, max=2.0, default=1.0,
                                description="How ragged the patch edge is (from the texture's own detail)")
    paint_color: FloatVectorProperty(name="Paint Colour (starter paint)", subtype='COLOR', size=3, min=0, max=1,
                                     default=(0.30, 0.45, 0.42))
    layers: IntProperty(name="Moss Depth Layers", default=5, min=1, max=8,
                        description="Moss: stacked layers that give the cushion real depth and tufts (1 = flat)")
    seed: IntProperty(name="Variation", default=1, min=0, max=999)

    def invoke(self, context, event):
        return context.window_manager.invoke_props_dialog(self, width=460)

    def draw(self, context):
        lay = self.layout
        lay.prop(self, "overlay_type")
        box = lay.box(); box.label(text="Your material maps (empty = starter textures)")
        box.prop(self, "diffuse_path"); box.prop(self, "normal_path"); box.prop(self, "specular_path")
        lay.prop(self, "coverage"); lay.prop(self, "repeat_size")
        if self.overlay_type == "MOSS":
            lay.prop(self, "thickness"); lay.prop(self, "layers")
        if self.overlay_type == "CHIPPED_PAINT" and not self.diffuse_path:
            lay.prop(self, "paint_color")
        lay.prop(self, "edge_breakup"); lay.prop(self, "seed")

    # -- build
    def execute(self, context):
        target = context.active_object
        if not target or target.type != 'MESH':
            self.report({'ERROR'}, "Select the mesh to put the overlay on")
            return {'CANCELLED'}
        label, d_cov, d_rep, lift, d_thick, alpha_mode = TYPES[self.overlay_type]
        cov = self.coverage if self.coverage > 0 else d_cov
        rep = self.repeat_size if self.repeat_size > 0 else d_rep
        thick = self.thickness if self.thickness >= 0 else d_thick
        unit = _unit(target)
        if context.object and context.object.mode != 'OBJECT':
            bpy.ops.object.mode_set(mode='OBJECT')
        dg = context.evaluated_depsgraph_get()
        src_me = bpy.data.meshes.new_from_object(target.evaluated_get(dg))
        if not src_me.polygons:
            bpy.data.meshes.remove(src_me)
            self.report({'ERROR'}, "The selected mesh has no faces")
            return {'CANCELLED'}
        M = target.matrix_world.copy()
        # sky rays hit the ORIGINAL surface (world space)
        Pw = [M @ v.co for v in src_me.vertices]
        bvh = BVHTree.FromPolygons(Pw, [tuple(p.vertices) for p in src_me.polygons])
        # 1) shell geometry, fine enough for a natural edge (~ repeat/6 between vertices)
        bm = bmesh.new(); bm.from_mesh(src_me)
        for dl in list(bm.verts.layers.deform.values()):   # the target's vertex-group weights: the overlay has no groups
            bm.verts.layers.deform.remove(dl)               # (PyNifly export: "references invalid group")
        bmesh.ops.triangulate(bm, faces=bm.faces[:])
        mean_edge = float(np.mean([e.calc_length() for e in bm.edges])) * unit * M.to_scale()[0]
        size_g = max(target.dimensions) * unit
        want = min(rep / 10.0, max(size_g / 40.0, 1.0))      # fine enough for a natural, non-triangular edge
        cuts = int(max(0, min(6, math.ceil(mean_edge / max(want, 1e-6)) - 1)))
        while cuts and len(bm.faces) * (cuts + 1) ** 2 > 250000:
            cuts -= 1
        if cuts:
            bmesh.ops.subdivide_edges(bm, edges=bm.edges[:], cuts=cuts, use_grid_fill=True)
            bmesh.ops.triangulate(bm, faces=bm.faces[:])
        me = bpy.data.meshes.new(f"{target.name}_Overlay_{self.overlay_type.title()}")
        bm.to_mesh(me); bm.free()
        bpy.data.meshes.remove(src_me)
        # 2) where it forms
        F = _fields(me, M, unit, bvh, self.seed)
        score = _score(self.overlay_type, F)
        area = np.zeros(len(me.vertices))
        for p in me.polygons:
            for v in p.vertices:
                area[v] += p.area / len(p.vertices)
        alpha = _alpha_from_score(score, area, cov)
        # 3) keep only faces that show, lift off the surface (moss: thicker inside a patch, lumpy)
        keep = set(p.index for p in me.polygons if max(alpha[v] for v in p.vertices) > 0.03)
        bm = bmesh.new(); bm.from_mesh(me)
        idx = bm.verts.layers.int.new("ov_src")
        for v in bm.verts:
            v[idx] = v.index
        bm.faces.ensure_lookup_table()
        bmesh.ops.delete(bm, geom=[f for f in bm.faces if f.index not in keep], context='FACES')
        Minv3 = M.inverted().to_3x3()
        layers = max(1, int(self.layers)) if self.overlay_type == "MOSS" else 1
        lump = 0.65 + 0.7 * F["nf"]                                   # uneven cushion height
        for v in bm.verts:
            oi = v[idx]; a = float(alpha[oi])
            # one layer: lift + thickness (thickest inside a patch); stacked moss: the base sits at the lift
            lift_g = lift + (thick * a * lump[oi] if layers == 1 else 0.0)
            v.co = v.co + Minv3 @ (Vector(F["N"][oi]) * (lift_g / unit))
        if not bm.faces:
            bm.free(); bpy.data.meshes.remove(me)
            self.report({'WARNING'}, f"{label}: nothing to add at this coverage")
            return {'CANCELLED'}
        bm.verts.index_update()
        src_i = np.array([v[idx] for v in bm.verts], int)
        bm.to_mesh(me)
        bm.free()
        ov = bpy.data.objects.new(me.name, me)
        for c in target.users_collection:
            c.objects.link(ov)
        ov.parent = target.parent; ov.matrix_world = M
        for k in ("fo4_unit_scale", "fo4_scale_applied"):
            if k in target:
                ov[k] = target[k]
        ov["fo4_overlay_of"] = target.name; ov["fo4_overlay_type"] = self.overlay_type
        # 4) world-size tiling UVs (before the moss layers are stacked: every layer keeps the SAME UVs, so the
        #    texture's clumps line up through the stack and form tufts)
        self._uvs(context, ov, unit, rep)
        h = np.zeros(len(src_i))
        if layers > 1:
            src_i, h = self._stack(ov, src_i, alpha, F, Minv3, unit, thick, lump, layers)
        ov["fo4_overlay_layers"] = layers
        # vertex colours: VERTEX_ALPHA = where it shows; Col = tint (darker in crevices and, in stacked moss,
        # darker deep inside the cushion: light does not reach the bottom of real moss)
        a_v = alpha[src_i]
        va = np.clip(a_v * (1.0 - 0.38 * h) * (1.12 - 0.12 * h), 0, 1) if layers > 1 else a_v
        tint = 1.0 - 0.22 * np.clip(F["cav"][src_i], 0, 1) - 0.08 * (1 - F["sky"][src_i])
        if layers > 1:
            tint = tint * (0.55 + 0.45 * h)
        me = ov.data
        col = me.color_attributes.new("Col", 'FLOAT_COLOR', 'POINT')
        vam = me.color_attributes.new("VERTEX_ALPHA", 'FLOAT_COLOR', 'POINT')
        cbuf = np.repeat(tint[:, None], 4, 1); cbuf[:, 3] = 1.0
        vbuf = np.repeat(va[:, None], 4, 1); vbuf[:, 3] = 1.0
        col.data.foreach_set("color", cbuf.astype(np.float32).ravel())
        vam.data.foreach_set("color", vbuf.astype(np.float32).ravel())
        me.color_attributes.active_color = col
        # 5) textures + FO4 material
        folder = self._out_folder()
        d_img, n_img, s_img, notes = self._maps(folder)
        mat, mnote = self._material(ov, d_img, n_img, s_img, alpha_mode)
        ov.data.materials.append(mat)
        for o in context.view_layer.objects:
            o.select_set(o == ov)
        context.view_layer.objects.active = ov
        shown = float((va > 0.5).mean())
        msg = (f"{label} overlay '{ov.name}': {len(me.polygons):,} tris on {shown:.0%} of its vertices, coverage "
               f"{cov:.0%}, texture repeat {rep:g} units; {', '.join(notes)}; {mnote}. "
               f"'{target.name}' and its textures are unchanged")
        context.scene.fo4_surface_overlay_status = msg
        self.report({'INFO'}, msg)
        return {'FINISHED'}

    def _stack(self, ov, src_i, alpha, F, Minv3, unit, thick, lump, layers):
        """Moss depth: copies of the base shell stacked along the surface normal (same UVs). Height of layer k =
        k/(layers-1) of the local cushion thickness (thickness x patch strength x lumps), so the cushion thins out
        to the patch edge. Returns (source index, height 0..1) per vertex of the stacked mesh."""
        me = ov.data
        bm = bmesh.new(); bm.from_mesh(me)
        srcl = bm.verts.layers.int.new("ov_src2"); hl = bm.verts.layers.float.new("ov_h")
        bm.verts.ensure_lookup_table()
        for v in bm.verts:
            v[srcl] = int(src_i[v.index]); v[hl] = 0.0
        base = list(bm.verts) + list(bm.edges) + list(bm.faces)
        for k in range(1, layers):
            hk = k / (layers - 1)
            dup = bmesh.ops.duplicate(bm, geom=base)
            for v in (g for g in dup["geom"] if isinstance(g, bmesh.types.BMVert)):
                oi = v[srcl]
                up = thick * float(alpha[oi]) * float(lump[oi]) * hk
                v.co = v.co + Minv3 @ (Vector(F["N"][oi]) * (up / unit))
                v[hl] = hk
        bm.verts.index_update()
        s2 = np.array([v[srcl] for v in bm.verts], int); h2 = np.array([v[hl] for v in bm.verts], float)
        bm.to_mesh(me); bm.free()
        return s2, h2

    def _uvs(self, context, ov, unit, rep):
        for o in context.view_layer.objects:
            o.select_set(o == ov)
        context.view_layer.objects.active = ov
        bpy.ops.object.mode_set(mode='EDIT'); bpy.ops.mesh.select_all(action='SELECT')
        bpy.ops.uv.smart_project(angle_limit=math.radians(66), island_margin=0.0, area_weight=0.0,
                                 correct_aspect=True, scale_to_bounds=False)
        bpy.ops.object.mode_set(mode='OBJECT')
        me = ov.data; uvl = me.uv_layers.active
        uv = np.empty(len(me.loops) * 2, np.float32); uvl.data.foreach_get("uv", uv); uv = uv.reshape(-1, 2)
        a3 = 0.0; a2 = 0.0; s = ov.matrix_world.to_scale()[0] * unit
        for p in me.polygons:
            a3 += p.area * s * s
            ls = list(p.loop_indices)
            q = uv[ls]
            a2 += 0.5 * abs(np.dot(q[:, 0], np.roll(q[:, 1], 1)) - np.dot(q[:, 1], np.roll(q[:, 0], 1)))
        k = math.sqrt(a3 / max(a2, 1e-12)) / rep
        uv = uv * k
        uv -= np.floor(uv.min(0))                       # near the origin (UVs within +-32)
        uvl.data.foreach_set("uv", uv.ravel())

    def _out_folder(self):
        root = (bpy.path.abspath("//FO4 Overlay Textures") if bpy.data.filepath
                else os.path.join(tempfile.gettempdir(), "FO4 Overlay Textures"))
        return os.path.join(root, "textures", "overlay")

    def _maps(self, folder):
        notes = []
        if self.diffuse_path and os.path.isfile(bpy.path.abspath(self.diffuse_path)):
            d = bpy.data.images.load(bpy.path.abspath(self.diffuse_path), check_existing=True)
            n = (bpy.data.images.load(bpy.path.abspath(self.normal_path), check_existing=True)
                 if self.normal_path and os.path.isfile(bpy.path.abspath(self.normal_path)) else None)
            s = (bpy.data.images.load(bpy.path.abspath(self.specular_path), check_existing=True)
                 if self.specular_path and os.path.isfile(bpy.path.abspath(self.specular_path)) else None)
            for im in (n, s):
                if im is not None:
                    im.colorspace_settings.name = 'Non-Color'
            notes.append(f"your maps ({os.path.basename(self.diffuse_path)}"
                         f"{' + normal' if n else ''}{' + specular' if s else ''})")
        else:
            d, n, s = starter_textures(self.overlay_type, folder, seed=self.seed + 10,
                                       paint_color=tuple(self.paint_color))
            notes.append("built-in starter textures (pick your own photo maps for a photo-real look)")
        # a diffuse without real alpha gets a copy whose alpha comes from its own detail (ragged natural edge)
        px = np.empty(d.size[0] * d.size[1] * 4, np.float32)
        try:
            d.pixels.foreach_get(px); flat = float(px[3::4].min()) > 0.98
        except Exception:
            flat = False
        if flat and self.edge_breakup > 0:
            from . import realism_fo4_bake as _rfb
            d = breakup_alpha_copy(d, _rfb._out_dir(d) if d.filepath else folder, self.edge_breakup)
            notes.append(f"edge breakup alpha added to a copy ({d.name})")
        files = self._dds([im for im in (d, n, s) if im is not None])
        if files:
            notes.append(files)
        return d, n, s, notes

    def _dds(self, imgs):
        try:
            from . import texture_enhance_helpers as teh
        except Exception:
            return ""
        made = 0; why = ""
        for im in imgs:
            p = bpy.path.abspath(im.filepath_raw or im.filepath or "")
            if not p.lower().endswith(".png") or not os.path.isfile(p):
                continue
            is_n = im.name.endswith("_n") or "_n." in os.path.basename(p)
            is_s = im.name.endswith("_s") or "_s." in os.path.basename(p)
            fmt = "BC5_UNORM" if (is_n or is_s) else "BC7_UNORM"
            ok, res = teh._convert_png_to_dds(p, os.path.dirname(p), fmt=fmt, color=not (is_n or is_s))
            made += bool(ok); why = why or ("" if ok else str(res))
        return f"{made} DDS written" if made else (f"no DDS ({why})" if why else "")

    def _material(self, ov, d, n, s, alpha_mode):
        asset = _pynifly_shaders_blend()
        mat = bpy.data.materials.new(f"{ov.name}_Mat")
        mat.use_nodes = True
        nt = mat.node_tree; nodes = nt.nodes; links = nt.links
        nodes.clear()
        out = nodes.new("ShaderNodeOutputMaterial"); out.location = (900, 0)
        shader_g = _group("Fallout 4 MTS", asset)
        alpha_g = _group("AlphaProperty", asset)
        dn = nodes.new("ShaderNodeTexImage"); dn.name = dn.label = "Diffuse_Texture"; dn.image = d; dn.location = (-500, 300)
        nn = sn = None
        if n is not None:
            nn = nodes.new("ShaderNodeTexImage"); nn.name = nn.label = "Normal_Texture"; nn.image = n; nn.location = (-500, 0)
        if s is not None:
            sn = nodes.new("ShaderNodeTexImage"); sn.name = sn.label = "Specular_Texture"; sn.image = s; sn.location = (-500, -300)
        vc = nodes.new("ShaderNodeAttribute"); vc.name = vc.label = "Vertex Color"; vc.attribute_type = 'GEOMETRY'
        vc.attribute_name = "Col"; vc.location = (-500, 550)
        va = nodes.new("ShaderNodeAttribute"); va.name = va.label = "Vertex Alpha"; va.attribute_type = 'GEOMETRY'
        va.attribute_name = "VERTEX_ALPHA"; va.location = (-500, -600)
        if hasattr(mat, "surface_render_method"):
            mat.surface_render_method = 'BLENDED' if alpha_mode == "BLEND" else 'DITHERED'
        if hasattr(mat, "blend_method"):
            try:
                mat.blend_method = 'BLEND' if alpha_mode == "BLEND" else 'HASHED'
            except Exception:
                pass
        if shader_g is not None and alpha_g is not None:
            sh = nodes.new("ShaderNodeGroup"); sh.node_tree = shader_g; sh.name = sh.label = "Fallout 4 MTS"; sh.location = (300, 0)
            links.new(dn.outputs["Color"], sh.inputs["Diffuse"])
            if nn is not None and "Normal" in sh.inputs:
                links.new(nn.outputs["Color"], sh.inputs["Normal"])
            if sn is not None:
                for nm in ("Smooth Spec", "Specular"):
                    if nm in sh.inputs:
                        links.new(sn.outputs["Color"], sh.inputs[nm]); break
            if "Vertex Color" in sh.inputs:
                links.new(vc.outputs["Color"], sh.inputs["Vertex Color"])
            ap = nodes.new("ShaderNodeGroup"); ap.node_tree = alpha_g; ap.name = "AlphaProperty"; ap.label = "Alpha Property"
            ap.location = (0, -450)
            links.new(dn.outputs["Alpha"], ap.inputs["Alpha"])
            links.new(va.outputs["Color"], ap.inputs["Vertex Alpha"])
            ap.inputs["Alpha Test"].default_value = alpha_mode == "TEST"
            if alpha_mode == "TEST":
                ap.inputs["Alpha Threshold"].default_value = 128
            ap.inputs["Alpha Blend"].default_value = alpha_mode == "BLEND"
            if alpha_mode == "BLEND":
                ap.inputs["Source Blend Mode"].default_value = 6        # SRC_ALPHA
                ap.inputs["Destination Blend Mode"].default_value = 7   # INV_SRC_ALPHA
            links.new(ap.outputs[0], sh.inputs["Alpha Property"])
            links.new(sh.outputs[0], out.inputs["Surface"])
            if hasattr(mat, "alpha_threshold"):
                mat.alpha_threshold = 1.0   # PyNifly: the Alpha Property node owns the threshold
            return mat, ("FO4 shader (PyNifly): exports with alpha " + ("test" if alpha_mode == "TEST" else "blend")
                         + " and vertex alpha")
        # PyNifly's shader assets not found: Principled preview, export needs the FO4 shader
        bsdf = nodes.new("ShaderNodeBsdfPrincipled"); bsdf.location = (300, 0)
        mul = nodes.new("ShaderNodeMath"); mul.operation = 'MULTIPLY'; mul.location = (0, -400)
        links.new(dn.outputs["Color"], bsdf.inputs["Base Color"])
        links.new(dn.outputs["Alpha"], mul.inputs[0]); links.new(va.outputs["Fac"], mul.inputs[1])
        links.new(mul.outputs[0], bsdf.inputs["Alpha"])
        if nn is not None:
            nm = nodes.new("ShaderNodeNormalMap"); nm.location = (0, 0)
            links.new(nn.outputs["Color"], nm.inputs["Color"]); links.new(nm.outputs["Normal"], bsdf.inputs["Normal"])
        links.new(bsdf.outputs[0], out.inputs["Surface"])
        return mat, "PyNifly shader assets not found: Blender preview material only (export alpha not set)"


classes = (FO4_OT_AddSurfaceOverlay,)
