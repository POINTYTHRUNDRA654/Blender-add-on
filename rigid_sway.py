"""
rigid_sway.py
=============
Added 2026-12-01 (Billy: "we keep rebuilding the wind animation a lot" -- GSFungus06, GSBush04, GSFungusTree12
leaves, GSFungus04 all needed hand fixes of their wind paint).

Rigid Sway (vanilla Idle loop): instead of shader wind (vertex alpha + Tree material), every moving part of a plant
becomes a solid piece under its own NiNode, swung by a self-playing 'Idle' animation on the root's
NiControllerManager -- the way vanilla animates banners, prop-wash trees and radar dishes (6.67-41 s 'Idle' LOOP on a
plain STAT). Pieces cannot stretch, so nothing 'breathes' and leaves cannot come away from what they hang on.
Confirmed in game on GS_Bush01 (2026-11-19, Billy: "works better than the wind animation").

Works on an exported NIF (after the normal export), per shape that carries wind:
  - a shape is processed when its material (BGSM) has Tree ON and its vertex alpha has some wind in it;
    a shape whose BGSM cannot be found is skipped and reported (its alpha meaning is unknown).
  - pieces = triangle-connected parts, UV-seam copies joined by position.
  - mode STALKS (base + stalks + leaves; GSFungus06): the lowest piece stays still; tall pieces (> 30% of the shape
    height) are stalks: each stalk + every piece chained to it by touching + every upper floating part nearest to it
    swings from the stalk's foot; low pieces reaching out (> 40% of the radius) are leaves dipping from their inner end.
  - mode CORE (still core + hanging leaves; GSBush04): the biggest piece stays still; every piece that had wind
    swings from where it touches the core (or from its foot when it is rooted in the lowest 30%).
  - AUTO picks CORE when the biggest piece is also the lowest and spans > 60% of the shape height, else STALKS.
  - vertex alpha -> 0 on the new pieces (Tree ON material: 0 = no shader wind).
  - one NiControllerManager on the root (stored BEFORE its sequence: the reverse crashed the Creation Kit on
    GS_Bush01, 2026-11-19), sequence 'Idle', LOOP, 0-6 s, linear rotation keys every 0.2 s, +-A degrees about a
    horizontal axis + 0.4x cross sway at double speed, each piece its own phase.
  - BSXFlags get the Animated bit (bsx_from_contents).
Refuses (file untouched) when the root already has an animation, or a shape has its own rotation/scale.
The rest pose is checked after writing: every vertex must be where it was.

WHEN TO USE IT, AND WHEN NOT (added 2026-12-02, after GSFungusGroup02 / GSDrainageFlowEnd01 in game):
  - USE for one plant or bush placed on its own that stays OUT of precombines (GS_Bush01, GSBush04, GSFungus06).
  - DO NOT USE on anything that will be scattered and precombined: an animated NIF cannot be inside a precombine
    (6,000 vanilla precombined NIFs surveyed: none has NiControllerManager/Sequence; vertex wind does survive).
    Use vertex wind (Tree material + vertex alpha) there.
  - DO NOT let it touch dead trees, stumps, logs or rocks: it splits every shape whose BGSM has Tree ON and whose
    vertex alpha varies, so a dead tree that carries a Tree material gets cut into a still trunk + loose branch
    pieces that swing apart (vanilla TreeCluster01 gives wind only to its grass). Name such materials in
    keep_still, or turn their Tree flag / wind paint off first.
  These messages go into rep["notes"] (not lines/warnings), so earlier regression results stay as they were.
"""
import os
import math
import struct
import numpy as np

try:
    from .nif_blocks import Nif, NODE_TYPES, SHAPE_TYPES
except ImportError:
    from nif_blocks import Nif, NODE_TYPES, SHAPE_TYPES

LOOP_S = 6.0
KEY_STEP = 0.2


# ---------------------------------------------------------------- animation block writers (FO4 20.2.0.7 / BS 130)
def _tc_base(nxt, flags, target):
    # NiTimeController: next, flags(u16), frequency, phase, start, stop, target  (start/stop = +-FLT_MAX as vanilla)
    return struct.pack('<iHffffi', nxt, flags, 1.0, 0.0, 3.4028234663852886e+38, -3.4028234663852886e+38, target)


def _manager(mt, seq, pal):
    return _tc_base(mt, 76, 0) + bytes([0]) + struct.pack('<Ii', 1, seq) + struct.pack('<i', pal)


def _multitarget(nodes):
    return _tc_base(-1, 108, 0) + struct.pack(f'<H{len(nodes)}i', len(nodes), *nodes)


def _sequence(name, blocks, textkeys, manager, accum):
    b = struct.pack('<iII', name, len(blocks), 1)
    for ip, ct, nn, cty in blocks:
        b += struct.pack('<iiB5i', ip, ct, 0, nn, -1, cty, -1, -1)
    b += struct.pack('<fiIfffii', 1.0, textkeys, 0, 1.0, 0.0, LOOP_S, manager, accum)
    return b + struct.pack('<H', 0)


def _interp(data):
    # translation/rotation/scale left 'unset' (FLT_MAX markers, as vanilla interpolators that take keys)
    return bytes.fromhex('ffff7fff' * 8) + struct.pack('<i', data)


def _textkeys(start, end):
    return struct.pack('<iI', -1, 2) + struct.pack('<fi', 0.0, start) + struct.pack('<fi', LOOP_S, end)


def _palette(objs):
    return struct.pack('<iI', 0, len(objs)) + b''.join(struct.pack('<I', len(n)) + n + struct.pack('<i', o) for n, o in objs)


def _qaxis(ax, an):
    s = math.sin(an / 2)
    return np.array([math.cos(an / 2), ax[0] * s, ax[1] * s, ax[2] * s])


def _qmul(a, b):
    w1, x1, y1, z1 = a; w2, x2, y2, z2 = b
    return np.array([w1 * w2 - x1 * x2 - y1 * y2 - z1 * z2, w1 * x2 + x1 * w2 + y1 * z2 - z1 * y2,
                     w1 * y2 - x1 * z2 + y1 * w2 + z1 * x2, w1 * z2 + x1 * y2 - y1 * x2 + z1 * w2])


def _keys(ax1, ax2, amp, ph1, ph2):
    times = [round(KEY_STEP * i, 4) for i in range(int(round(LOOP_S / KEY_STEP)) + 1)]
    kb = b''
    for t in times:
        q = _qmul(_qaxis(ax1, amp * math.sin(2 * math.pi * t / LOOP_S + ph1)),
                  _qaxis(ax2, 0.4 * amp * math.sin(2 * math.pi * 2 * t / LOOP_S + ph2)))
        kb += struct.pack('<5f', t, *q)
    # NiTransformData: n rotation keys, LINEAR (1), keys, 0 translation keys, 0 scale keys
    return struct.pack('<II', len(times), 1) + kb + struct.pack('<II', 0, 0)


# ---------------------------------------------------------------- material (Tree flag) lookup
def _data_root(nif_path):
    p = os.path.abspath(nif_path)
    low = p.lower().replace('/', '\\')
    k = low.rfind('\\meshes\\')
    return p[:k] if k >= 0 else None


def _bgsm_tree(nif_path, bgsm_rel, extra_roots=()):
    """True/False from the BGSM's Tree flag, None when the file cannot be found or read."""
    if not bgsm_rel:
        return None
    _bm = None
    for modname in ("io_scene_nifly.pyn.bgsmaterial", "io_scene_nifly.bgsmaterial", "bgsmaterial"):
        try:
            import importlib
            _bm = importlib.import_module(modname); break
        except Exception:
            continue
    if _bm is None:
        return None
    rel = bgsm_rel.replace('/', '\\').lstrip('\\')
    if not rel.lower().startswith('materials\\'):
        rel = 'Materials\\' + rel
    roots = [r for r in [_data_root(nif_path)] + list(extra_roots) if r]
    for r in roots:
        cur = r
        for part in rel.split('\\'):
            try:
                m = [x for x in os.listdir(cur) if x.lower() == part.lower()]
            except OSError:
                m = []
            if not m:
                cur = None
                break
            cur = os.path.join(cur, m[0])
        if cur and os.path.isfile(cur):
            b = _bm.BGSMaterial()
            b.read(cur)
            return bool(b.tree)
    return None


# ---------------------------------------------------------------- grouping
def _pieces(V, TRI):
    nv = len(V)
    par = list(range(nv))

    def f(x):
        while par[x] != x:
            par[x] = par[par[x]]; x = par[x]
        return x
    for t in TRI:
        for v in t[1:]:
            par[f(int(v))] = f(int(t[0]))
    pos = {}
    for i in range(nv):
        k = tuple(np.round(V[i], 2))
        if k in pos:
            par[f(i)] = f(pos[k])
        else:
            pos[k] = i
    out = {}
    for i in range(nv):
        out.setdefault(f(i), []).append(i)
    return [np.array(g) for g in out.values()]


def _min_gap(V, a, b):
    best = np.inf
    for s in range(0, len(a), 256):
        d = np.linalg.norm(V[a[s:s + 256]][:, None, :] - V[b][None, :, :], axis=2).min()
        best = min(best, d)
    return best


def group_shape(V, TRI, VA, mode='AUTO', touch=3.0):
    """Returns (mode used, groups) with groups = list of dict(kind 'still'|'stalk'|'leaf', idx, pivot)."""
    P = _pieces(V, TRI)
    z0 = V[:, 2].min(); H = max(float(np.ptp(V[:, 2])), 1e-6); cxy = V[:, :2].mean(0)
    RAD = max(float(np.linalg.norm(V[:, :2] - cxy, axis=1).max()), 1e-6)
    zlo = [V[g, 2].min() - z0 for g in P]; zhi = [V[g, 2].max() - z0 for g in P]
    reach = [np.linalg.norm(V[g, :2] - cxy, axis=1) for g in P]
    biggest = max(range(len(P)), key=lambda k: len(P[k]))
    lowest = min(range(len(P)), key=lambda k: (round(zlo[k], 1), -len(P[k])))
    if mode == 'AUTO':
        mode = 'CORE' if (biggest == lowest and zhi[biggest] - zlo[biggest] > 0.60 * H) else 'STALKS'
    owner = {}
    if mode == 'CORE':
        base = biggest
        stalks = []
        leaves = [k for k in range(len(P)) if k != base and VA[P[k]].max() > 0.01]
    else:
        base = lowest
        stalks = [k for k in range(len(P)) if k != base and zhi[k] - zlo[k] > 0.30 * H]
        leaves = [k for k in range(len(P)) if k != base and k not in stalks and zlo[k] < 0.40 * H
                  and reach[k].max() > 0.40 * RAD]
    owner[base] = 'still'
    if stalks:
        mn = [V[g].min(0) for g in P]; mx = [V[g].max(0) for g in P]
        nbr = {k: set() for k in range(len(P))}
        for i in range(len(P)):
            for j in range(i + 1, len(P)):
                if np.any(mn[i] - touch > mx[j]) or np.any(mn[j] - touch > mx[i]):
                    continue
                if _min_gap(V, P[i], P[j]) < touch:
                    nbr[i].add(j); nbr[j].add(i)
        blocked = {base} | set(leaves)
        for s in stalks:
            if s in owner:
                continue
            owner[s] = ('stalk', s); todo = [s]
            while todo:
                k = todo.pop()
                for j in nbr[k]:
                    if j in owner or j in blocked:
                        continue
                    owner[j] = ('stalk', s); todo.append(j)
        # upper parts no chain reached (GSFungus06: ~90 floating pollen/blade parts 3-22 units off their stalk)
        sv = [(i, owner[k]) for k in owner if isinstance(owner[k], tuple) for i in P[k]]
        if sv:
            svi = np.array([i for i, _ in sv])
            for k in range(len(P)):
                if k in owner or k in leaves or zlo[k] <= 0.30 * H:
                    continue
                d = np.linalg.norm(V[P[k]][:, None, :] - V[svi][None, :, :], axis=2).min(0)
                owner[k] = sv[int(np.argmin(d))][1]
    for l in leaves:
        owner.setdefault(l, ('leaf', l))
    for k in range(len(P)):
        owner.setdefault(k, 'still')
    groups = {}
    for k, o in owner.items():
        groups.setdefault(o, []).extend(P[k].tolist())
    out = []
    for o, g in groups.items():
        idx = np.array(sorted(g))
        if o == 'still':
            pv = V[idx].mean(0); pv[2] = V[idx, 2].min()
            out.append(dict(kind='still', idx=idx, pivot=pv)); continue
        src = P[o[1]]
        if o[0] == 'stalk':
            sz = V[src, 2]; pv = V[src][sz <= sz.min() + 1.0].mean(0)
            out.append(dict(kind='stalk', idx=idx, pivot=pv)); continue
        if mode == 'CORE' and V[src, 2].min() - z0 < 0.30 * H:
            lz = V[src, 2]; pv = V[src][lz <= lz.min() + 1.0].mean(0)
        elif mode == 'CORE':
            dc = np.array([_min_gap(V, np.array([i]), P[base]) for i in src])
            pv = V[src][dc <= dc.min() + 2.0].mean(0)
        else:
            r = np.linalg.norm(V[src, :2] - cxy, axis=1); pv = V[src][r <= r.min() + 2.0].mean(0)
        out.append(dict(kind='leaf', idx=idx, pivot=pv))
    return mode, out


# ---------------------------------------------------------------- main
def apply_rigid_sway(src, dst, mode='AUTO', stalk_deg=3.0, leaf_deg=4.0, extra_roots=(), seed=6, keep_still=()):
    """Write *dst* = *src* with Rigid Sway. Returns a report dict: changed (bool), lines, warnings, notes.
    keep_still: material-path fragments (case-insensitive, e.g. 'Tree01', 'DeadTree'); shapes whose material contains
    one are left exactly as they were (added 2026-12-02; empty = the earlier behaviour)."""
    rep = {"changed": False, "lines": [], "warnings": [], "notes": []}
    keep_still = [k.strip().lower() for k in keep_still if k and k.strip()]
    swung_mats = []
    try:
        from io_scene_nifly.pyn import pynifly
    except Exception as exc:
        rep["warnings"].append(f"PyNifly is needed to read the vertices ({exc})"); return rep
    nif = Nif(open(src, 'rb').read())
    if not nif.roots or nif.blocks[nif.roots[0]][0] not in NODE_TYPES:
        rep["warnings"].append("the file's root is not a node"); return rep
    root = nif.roots[0]
    if nif.node(root)['ctrl'] != -1:
        rep["warnings"].append("the root already has an animation (it already sways, or has another animation); "
                               "nothing changed"); return rep
    pyn_shapes = {s.name: s for s in pynifly.NifFile(src).shapes}
    par = {}
    for i, (t, _d) in enumerate(nif.blocks):
        if t in NODE_TYPES:
            for k in nif.node(i)['kids']:
                if k >= 0:
                    par[k] = i
    shader_users = {}
    for i, (t, d) in enumerate(nif.blocks):
        if t in SHAPE_TYPES:
            ne = struct.unpack_from('<I', d, 4)[0]; q0 = 8 + 4 * ne
            for r in struct.unpack_from('<ii', d, q0 + 84):
                if r >= 0:
                    shader_users[r] = shader_users.get(r, 0) + 1
    rng = np.random.default_rng(seed)

    def add(t, b):
        if t not in nif.types:
            nif.types.append(t)
        nif.blocks.append([t, bytearray(b)]); return len(nif.blocks) - 1
    anim, kill, named = [], [], []
    n_shapes = 0
    shorts_used = set()
    for bi in [i for i, (t, _d) in enumerate(nif.blocks) if t == 'BSTriShape']:
        d = bytes(nif.blocks[bi][1]); name = nif.name(bi)
        ne = struct.unpack_from('<I', d, 4)[0]; q0 = 8 + 4 * ne
        flags = struct.unpack_from('<I', d, q0 + 4)[0]
        T_s = np.array(struct.unpack_from('<3f', d, q0 + 8))
        R_s = np.array(struct.unpack_from('<9f', d, q0 + 20)).reshape(3, 3); S_s = struct.unpack_from('<f', d, q0 + 56)[0]
        skin, shader, alpha = struct.unpack_from('<iii', d, q0 + 80)
        desc = struct.unpack_from('<Q', d, q0 + 92)[0]
        hasvc = bool((desc >> 44) & 0x20)
        if skin >= 0 or not hasvc or shader < 0 or nif.blocks[shader][0] != 'BSLightingShaderProperty':
            continue
        ntri = struct.unpack_from('<I', d, q0 + 100)[0]; nv = struct.unpack_from('<H', d, q0 + 104)[0]
        dsz = struct.unpack_from('<I', d, q0 + 106)[0]; pvb = q0 + 110
        vs = (desc & 0xF) * 4; co = ((desc >> 24) & 0xF) * 4
        VB = d[pvb:pvb + vs * nv]
        VA = np.array([VB[i * vs + co + 3] / 255 for i in range(nv)])
        if VA.max() - VA.min() < 0.01:
            continue                                  # one value everywhere (0 still, 1.0 = no wind paint): nothing to split
        mat = nif.strings()[struct.unpack_from('<i', nif.blocks[shader][1], 4)[0]]
        tree = _bgsm_tree(src, mat, extra_roots)
        if tree is None:
            rep["warnings"].append(f"'{name}': material {mat or '(none)'} not found, so its Tree flag is unknown; skipped")
            continue
        if not tree:
            continue                                  # Tree off: vertex alpha is not wind there
        if keep_still and any(k in mat.lower() for k in keep_still):
            rep["notes"].append(f"'{name}' kept still as asked ({mat.split(chr(92))[-1]})")
            continue
        if not (np.allclose(R_s, np.eye(3), atol=1e-3) and abs(S_s - 1) < 1e-3):
            rep["warnings"].append(f"'{name}' has its own rotation/scale; skipped (apply them before export)")
            continue
        if name not in pyn_shapes or len(pyn_shapes[name].verts) != nv:
            rep["warnings"].append(f"'{name}': vertices could not be matched; skipped"); continue
        V = np.array(pyn_shapes[name].verts, float)
        TRI = np.array(struct.unpack_from(f'<{3 * ntri}H', d, pvb + vs * nv)).reshape(-1, 3)
        tail = d[pvb + dsz:]
        used, groups = group_shape(V, TRI, VA, mode)
        # Added 2026-12-01 (GSFungusGroup02FungusStalk01: one connected stalk came out "1 still" with
        # nothing swaying, and its wind paint was zeroed -- the plant went fully static). A shape that
        # splits into no moving part keeps its vertex wind untouched.
        if not any(g['kind'] in ('stalk', 'leaf') for g in groups):
            rep["warnings"].append(f"'{name}' is one solid piece with nothing to swing from; "
                                   f"left as it was (keeps its vertex wind)")
            continue
        vown = np.full(nv, -1)
        for gi, g in enumerate(groups):
            vown[g['idx']] = gi
        tri_owner = vown[TRI[:, 0]]
        if not (vown[TRI] == tri_owner[:, None]).all():
            rep["warnings"].append(f"'{name}': a triangle spans two parts; skipped"); continue
        parent = par.get(bi, root); pflags = nif.node(parent)['flags']
        sh = bytearray(nif.blocks[shader][1]); sne = struct.unpack_from('<I', sh, 8)[0]
        struct.pack_into('<i', sh, 12 + 4 * sne, -1)               # copies carry no shader controller
        al = bytes(nif.blocks[alpha][1]) if alpha >= 0 else None
        short = name.split(':')[0].split(' ')[0]
        # Added 2026-12-01 (GSCrackedMudPlate01: 16 grass shapes all named 'GSCrackedMudPlate01:<n>'
        # gave 16 parts called 'GSCrackedMudPlate01_Still1'; the rest-pose check refused the file).
        # Only when the prefix is already used does a shape get its own one, so files that
        # worked before keep their part names.
        if short in shorts_used:
            short = ''.join(c if (c.isalnum() or c == '_') else '_' for c in name.split(' ')[0]).strip('_')
            base_short, k = short, 2
            while short in shorts_used:
                short = f"{base_short}_{k}"; k += 1
        shorts_used.add(short)
        cnt = {'still': 0, 'stalk': 0, 'leaf': 0}
        cxy = V[:, :2].mean(0)
        for gi, g in enumerate(groups):
            idx = g['idx']; pv = g['pivot']
            remap = -np.ones(nv, int); remap[idx] = np.arange(len(idx))
            tk2 = remap[TRI[tri_owner == gi]]
            vb = bytearray()
            for i in idx:
                r = bytearray(VB[i * vs:(i + 1) * vs]); r[co + 3] = 0; vb += r
            tb = struct.pack(f'<{tk2.size}H', *tk2.flatten())
            Q = V[idx]; rad = float(np.linalg.norm(Q - Q.mean(0), axis=1).max())
            cnt[g['kind']] += 1
            nm = f"{short}_{dict(still='Still', stalk='Stalk', leaf='Leaf')[g['kind']]}{cnt[g['kind']]}"
            sh_n = add('BSLightingShaderProperty', bytes(sh))
            al_n = add('NiAlphaProperty', al) if al is not None else -1
            hdr = struct.pack('<iI', nif.add_string(nm + ':0'), 0) + struct.pack('<iI', -1, flags)
            hdr += struct.pack('<3f', *(-pv)) + struct.pack('<9f', *np.eye(3).flatten()) + struct.pack('<f', 1.0)
            hdr += struct.pack('<i', -1) + struct.pack('<3ff', *(Q.mean(0) - pv), rad)
            hdr += struct.pack('<iii', -1, sh_n, al_n) + struct.pack('<Q', desc)
            hdr += struct.pack('<I', len(tk2)) + struct.pack('<H', len(idx)) + struct.pack('<I', len(vb) + len(tb))
            shp = add('BSTriShape', hdr + vb + tb + tail)
            nb = struct.pack('<iI', nif.add_string(nm), 0) + struct.pack('<iI', -1, pflags)
            nb += struct.pack('<3f', *(T_s + pv)) + struct.pack('<9f', *np.eye(3).flatten()) + struct.pack('<f', 1.0)
            nb += struct.pack('<iI', -1, 1) + struct.pack('<i', shp)
            nd = add('NiNode', nb)
            pf = nif.node(parent); pf['kids'] = pf['kids'] + [nd]; nif.set_node(parent, pf)
            named.append([nm, nd, shp, T_s + V[idx]])      # expected world positions, for the rest-pose check
            if g['kind'] == 'stalk':
                ang = float(rng.uniform(0, 2 * math.pi))
                ax1 = (math.cos(ang), math.sin(ang), 0.0); ax2 = (-math.sin(ang), math.cos(ang), 0.0)
                anim.append([nd, nm, ax1, ax2, math.radians(stalk_deg)])
            elif g['kind'] == 'leaf':
                out_ = Q.mean(0)[:2] - pv[:2]
                out_ = out_ / (np.linalg.norm(out_) or 1.0)
                anim.append([nd, nm, (-out_[1], out_[0], 0.0), (0.0, 0.0, 1.0), math.radians(leaf_deg)])
        kill.append(bi)
        for r in (shader, alpha):
            if r >= 0:
                shader_users[r] -= 1
                if shader_users[r] == 0:
                    kill.append(r)
        n_shapes += 1
        m_short = mat.replace('/', chr(92)).split(chr(92))[-1]
        if m_short not in swung_mats:
            swung_mats.append(m_short)
        rep["lines"].append(f"'{name}' ({used.lower()}): " + ", ".join(f"{v} {k}" for k, v in cnt.items() if v))
    if not n_shapes:
        rep["warnings"].append("no shape with Tree-material wind was found; nothing changed"); return rep
    try:
        old = list(range(len(nif.blocks)))
        nif.delete(kill)
    except ValueError as exc:
        rep["warnings"].append(f"the file has a block this tool cannot renumber ({exc}); nothing changed"); return rep
    newi = {o: o - sum(1 for k in kill if k < o) for o in old if o not in kill}
    for x in anim:
        x[0] = newi[x[0]]
    for x in named:
        x[1] = newi[x[1]]; x[2] = newi[x[2]]
    mgr = add('NiControllerManager', b''); mt = add('NiMultiTargetTransformController', b'')
    seq = add('NiControllerSequence', b'')
    ctype = nif.add_string('NiTransformController')
    blocks = []
    for nd, nm, ax1, ax2, amp in anim:
        dn = add('NiTransformData', _keys(ax1, ax2, amp, float(rng.uniform(0, 2 * math.pi)), float(rng.uniform(0, 2 * math.pi))))
        ip = add('NiTransformInterpolator', _interp(dn))
        blocks.append((ip, mt, nif.add_string(nm), ctype))
    tk = add('NiTextKeyExtraData', _textkeys(nif.add_string('start'), nif.add_string('end')))
    root_name = nif.name(root)
    objs = [[root_name.encode('latin1'), root]]
    for nm, nd, shp, _e in named:
        objs += [[nm.encode('latin1'), nd], [(nm + ':0').encode('latin1'), shp]]
    pal = add('NiDefaultAVObjectPalette', _palette(objs))
    nif.blocks[mgr][1] = bytearray(_manager(mt, seq, pal))
    nif.blocks[mt][1] = bytearray(_multitarget([x[0] for x in anim]))
    nif.blocks[seq][1] = bytearray(_sequence(nif.add_string('Idle'), blocks, tk, mgr, nif.add_string(root_name)))
    rf = nif.node(root); rf['ctrl'] = mgr; nif.set_node(root, rf)
    assert mgr < seq, "manager must be stored before its sequence"
    tmp = dst + '.rigidsway_tmp'
    open(tmp, 'wb').write(nif.to_bytes())
    # BSXFlags: Animated (and Havok when there is collision), from the file's own contents
    try:
        from .bsx_from_contents import fix_bsx_from_contents
    except ImportError:
        from bsx_from_contents import fix_bsx_from_contents
    bx = fix_bsx_from_contents(tmp)
    rep["lines"] += bx["changed"]
    # rest pose: every original vertex of the processed shapes must be back where it was
    chk = Nif(open(tmp, 'rb').read())
    after = pynifly.NifFile(tmp)
    by_name = {s.name: s for s in after.shapes}
    worst = 0.0
    chk_names = {chk.name(i): i for i, (t, _d) in enumerate(chk.blocks) if t in NODE_TYPES}
    for nm, _nd, _shp, expect in named:
        s = by_name.get(nm + ':0'); ni = chk_names.get(nm)
        if s is None or ni is None or len(s.verts) != len(expect):
            os.remove(tmp)
            rep["warnings"].append(f"check failed: part '{nm}' is missing or changed after writing; nothing changed")
            return rep
        nt = np.array(struct.unpack_from('<3f', chk.node(ni)['xf'], 0))
        W = np.array(s.verts) + np.array(s.transform.translation) + nt
        worst = max(worst, float(np.linalg.norm(W - expect, axis=1).max()))
    if worst > 0.01:
        os.remove(tmp)
        rep["warnings"].append(f"check failed: parts moved up to {worst:.3f} units at rest; nothing changed")
        return rep
    rep["rest_offset"] = worst
    rep["lines"].append(f"{len(anim)} swaying part(s) on an Idle loop ({LOOP_S:.0f} s); rest pose exact "
                        f"(largest offset {worst:.4f})")
    if os.path.exists(dst):
        os.remove(dst)
    os.replace(tmp, dst)
    rep["changed"] = True
    rep["notes"].append("parts now swinging use: " + ", ".join(swung_mats) +
                        ". If any of these is a dead tree, stump, log or rock, undo (the .before_rigid_sway copy) "
                        "and list it under 'Keep still'")
    rep["notes"].append("this NIF is now animated: it can NOT go into precombines/previs. For plants that are "
                        "scattered and precombined, use vertex wind instead")
    if len(swung_mats) > 1:
        rep["notes"].append(f"{len(swung_mats)} different materials swing: this looks like a cluster/kit. Clusters "
                            "are usually precombined; Rigid Sway is meant for a single plant placed on its own")
    return rep
