"""uv_texture_fit.py
Does the UV lie on the painted part of the texture, or is it reversed? (Billy 2026-12-27, GSBldgShellBrickFungusStalk01: the texture
was redrawn with stem and cap swapped; the UV then lay mostly on the empty part.)

The UV is tried as it is, flipped left-right, flipped up-down and turned round; each try is scored by how much of the surface lands on
painted (opaque) texture. That needs a texture with see-through gaps: on a fully painted sheet every try scores 100 and nothing is said.
Export only WARNS. It never flips by itself: an older automatic flip on export damaged correct plants (see
fo4_uv_tools.auto_fix_uv_before_export). The flip is a button, one Ctrl+Z away."""
import numpy as np

TRIES = (("as it is", 1, 1), ("flipped left-right", -1, 1), ("flipped up-down", 1, -1), ("turned round", -1, -1))
GOOD = 90.0      # % on painted texture that counts as lined up
GAIN = 15.0      # a flip must win at least this many points
SIZE = 512
_masks = {}


def score(tri_uv, area, mask):
    """% of the surface on painted texture for each of TRIES. tri_uv (n,3,2), V upwards; mask rows bottom first."""
    w = np.random.default_rng(0).dirichlet((1, 1, 1), 24)
    q = np.einsum('sk,tkc->tsc', w, tri_uv); h, wd = mask.shape; out = []
    for _, a, b in TRIES:
        u = (q[..., 0] if a > 0 else 1 - q[..., 0]) % 1.0; v = (q[..., 1] if b > 0 else 1 - q[..., 1]) % 1.0
        hit = mask[(v * h).astype(int).clip(0, h - 1), (u * wd).astype(int).clip(0, wd - 1)].mean(1)
        out.append(100.0 * float(np.average(hit, weights=area)))
    return out


def is_cards(tri_verts, area):
    """Mostly flat cards (loose pieces of a few triangles)? A cut-out plant on a card has empty texture round it on purpose, so the
    painted share says little: GSRockGrass01 is right at 51% and would land on the bark next to it when flipped."""
    t = np.unique(tri_verts, return_inverse=True)[1].reshape(-1, 3); lab = np.arange(t.max() + 1)
    while True:
        new = lab.copy(); np.minimum.at(new, t.ravel(), np.repeat(lab[t].min(1), 3)); new = new[new]
        if np.array_equal(new, lab):
            break
        lab = new
    piece = lab[t[:, 0]]; n = np.bincount(piece, minlength=len(lab))[piece]
    return float(area[n <= 12].sum()) > 0.5 * float(area.sum())


def verdict(s, cards=False):
    """('FITS'|'FLIP'|'PARTLY'|'UNSURE', index of the best try)"""
    k = int(np.argmax(s))
    if cards:       # only a card that is nearly all empty is worth a word, and a flip is never claimed to fix it
        return ('PARTLY', k) if s[0] < 30.0 and s[k] - s[0] >= GAIN else ('FITS' if s[0] >= GOOD else 'UNSURE', 0)
    if s[0] >= GOOD:
        return 'FITS', 0
    if k and s[k] - s[0] >= GAIN:
        return ('FLIP' if s[k] >= GOOD else 'PARTLY'), k
    return 'UNSURE', 0


def _mask(img):
    if not img or not img.size[0] or img.channels != 4:
        return None
    key = (img.name, img.filepath, tuple(img.size))
    if key not in _masks:
        w, h = img.size; a = np.empty(w * h * 4, np.float32); img.pixels.foreach_get(a); a = a[3::4].reshape(h, w)
        _masks[key] = a[::max(1, h // SIZE), ::max(1, w // SIZE)] >= 0.5
    return _masks[key]


def _diffuse(mat):
    if not mat or not mat.node_tree:
        return None
    imgs = [n for n in mat.node_tree.nodes if n.type == 'TEX_IMAGE' and n.image and n.image.size[0]]
    return next((n.image for n in imgs if 'diff' in (n.name + n.label).lower()
                 or n.image.filepath.lower().rsplit('.', 1)[0].endswith('_d')), None)


def check(obj):
    """[(material index, texture name, scores, verdict, best)] for each material whose texture has see-through gaps."""
    me = obj.data; res = []
    if obj.type != 'MESH' or not me.uv_layers.active or not me.polygons:
        return res
    me.calc_loop_triangles(); n = len(me.loop_triangles)
    lt = np.empty(n * 3, np.int32); me.loop_triangles.foreach_get('loops', lt)
    ar = np.empty(n, np.float32); me.loop_triangles.foreach_get('area', ar)
    mi = np.empty(n, np.int32); me.loop_triangles.foreach_get('material_index', mi)
    uv = np.empty(len(me.loops) * 2, np.float32); me.uv_layers.active.data.foreach_get('uv', uv)
    vx = np.empty(n * 3, np.int32); me.loop_triangles.foreach_get('vertices', vx); vx = vx.reshape(-1, 3)
    tri = uv.reshape(-1, 2)[lt].reshape(-1, 3, 2)
    for i, slot in enumerate(obj.material_slots):
        s = (mi == i) & (ar > 0); img = _diffuse(slot.material); m = _mask(img) if img and s.any() else None
        if m is None or not 0.02 < m.mean() < 0.97:
            continue
        sc = score(tri[s], ar[s], m); res.append((i, img.name, sc) + verdict(sc, is_cards(vx[s], ar[s])))
    return res


def message(obj_name, tex, sc, v, k):
    if v == 'FLIP':
        return (f"'{obj_name}': the UV looks reversed. Only {sc[0]:.0f}% lies on the painted part of {tex}; {TRIES[k][0]} it is "
                f"{sc[k]:.0f}%. Press 'Flip UV to Match Texture'")
    if v == 'PARTLY':
        return (f"'{obj_name}': the UV does not line up with {tex} ({sc[0]:.0f}% on the painted part). {TRIES[k][0].capitalize()} it "
                f"is better ({sc[k]:.0f}%) but not right: the layout is different, so it needs refitting")
    return f"'{obj_name}': {sc[0]:.0f}% of the UV lies on the painted part of {tex}" + (", lined up" if v == 'FITS' else ", no flip is clearly better")


def flip(obj, mat_index, k):
    """Mirror the UVs of one material inside the tile."""
    _, a, b = TRIES[k]; me = obj.data; d = me.uv_layers.active.data
    uv = np.empty(len(me.loops) * 2, np.float32); d.foreach_get('uv', uv); uv = uv.reshape(-1, 2)
    ls = np.empty(len(me.polygons), np.int32); me.polygons.foreach_get('loop_start', ls)
    n = np.empty(len(me.polygons), np.int32); me.polygons.foreach_get('loop_total', n)
    mi = np.empty(len(me.polygons), np.int32); me.polygons.foreach_get('material_index', mi)
    # a mesh with no usable index falls back to slot 0, as Blender draws it
    s = np.zeros(len(uv), bool)
    for x, y in zip(ls[mi == mat_index], n[mi == mat_index]):
        s[x:x + y] = True
    if a < 0:
        uv[s, 0] = 1 - uv[s, 0]
    if b < 0:
        uv[s, 1] = 1 - uv[s, 1]
    d.foreach_set('uv', uv.ravel()); me.update()


def export_warnings(obj):
    """For the export message: only clear cases."""
    try:
        return ["WARNING: " + message(obj.name, t, s, v, k) for _, t, s, v, k in check(obj) if v in ('FLIP', 'PARTLY')]
    except Exception as e:
        print(f"[FO4 UV] texture fit check skipped for '{obj.name}': {e}"); return []


try:
    import bpy

    class FO4_OT_UVFitTexture(bpy.types.Operator):
        """Check whether the UV lies on the painted part of the texture and flip it when it is reversed.
Works on textures with see-through gaps. Ctrl+Z undoes it"""
        bl_idname = "fo4.uv_fit_texture"
        bl_label = "Flip UV to Match Texture"
        bl_options = {'REGISTER', 'UNDO'}

        only_check: bpy.props.BoolProperty(name="Only check", default=False, options={'SKIP_SAVE'})

        @classmethod
        def poll(cls, context):
            return context.mode == 'OBJECT' and any(o.type == 'MESH' for o in context.selected_objects)

        def execute(self, context):
            _masks.clear(); seen = done = 0; users = {}
            for o in [o for o in context.selected_objects if o.type == 'MESH']:
                if o.data.name in users:      # linked copies share one UV: flip it once
                    continue
                users[o.data.name] = o
                for i, tex, sc, v, k in check(o):
                    seen += 1
                    if v == 'FLIP' and not self.only_check:
                        flip(o, i, k); done += 1
                        self.report({'INFO'}, f"'{o.name}': UV {TRIES[k][0]}, {sc[0]:.0f}% -> {sc[k]:.0f}% on the painted part of {tex}")
                    else:
                        self.report({'WARNING'} if v in ('FLIP', 'PARTLY') else {'INFO'}, message(o.name, tex, sc, v, k))
            if not seen:
                self.report({'WARNING'}, "Cannot tell: no loaded colour texture with see-through gaps on the selected mesh. "
                                         "On a fully painted texture every direction fits")
            return {'FINISHED'} if done else {'CANCELLED'}

    def register():
        try:
            bpy.utils.register_class(FO4_OT_UVFitTexture)
        except ValueError:      # already there after a reload
            pass

    def unregister():
        try:
            bpy.utils.unregister_class(FO4_OT_UVFitTexture)
        except (ValueError, RuntimeError):
            pass
except ImportError:     # the scoring is also used outside Blender by the regression scan
    pass
