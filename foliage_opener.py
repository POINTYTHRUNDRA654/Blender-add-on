"""Open Up Foliage (Claude 2026-12-27, Billy on GSIvy: "I need a lot more openings so that you can actually see
through it ... you can see the vines going up through to leaves so we don't have leaves that look like they're just
hanging in the air ... just like Fallout 4 has their ivy", and "most of the leaves they don't look like leaves").

A foliage sheet whose bunches are one solid mat of leaves becomes: gaps you can see through, vines that run from where
the bunch is attached out to every leaf, and WHOLE leaves (never pieces cut out of an overlapping mat: that was the
look Billy rejected). The leaves come from the user's own cut-out leaf picture(s); by default they take their colours
from the sheet, so the plant keeps its look. Thin parts (tendrils, moss strings, single leaves) and parts with a
colour of their own (flowers, pods) stay exactly as painted. Bunches with no thick part are not touched.

The first half is plain numpy (no Blender), so it can be tested alone. The source files are never overwritten: results
are written as new <name>_open_d/_n/_s.png and shown on a COPY of the material.
Leaf pictures: transparent background, stem at the BOTTOM, tip at the top; one leaf or several apart from each other.
"""
from __future__ import annotations

import heapq
import os
from concurrent.futures import ThreadPoolExecutor

import numpy as np

GRID = 256                    # coarse map used to find bunches and route vines


# ---------------------------------------------------------------- small image helpers (numpy only)

def _box(a, r, axis):
    if r < 1:
        return a
    pad = [(0, 0)] * a.ndim
    pad[axis] = (r + 1, r)
    c = np.cumsum(np.pad(a, pad, mode="edge"), axis=axis, dtype=np.float64)
    n = a.shape[axis]
    hi = np.take(c, np.arange(2 * r + 1, 2 * r + 1 + n), axis=axis)
    return ((hi - np.take(c, np.arange(n), axis=axis)) / (2 * r + 1)).astype(np.float32)


def blur(a, s):
    """Gaussian look-alike: three box passes per axis; sharp small kernel under 1.5 px."""
    a = np.asarray(a, np.float32)
    if s < 0.3:
        return a
    if s < 1.5:
        n = 5
        k = np.exp(-0.5 * (np.arange(-n, n + 1) / s) ** 2)
        k /= k.sum()
        for ax in (0, 1):
            p = np.pad(a, [(n, n) if i == ax else (0, 0) for i in range(a.ndim)], mode="edge")
            a = sum(k[j] * np.take(p, np.arange(j, j + a.shape[ax]), axis=ax) for j in range(2 * n + 1))
        return a.astype(np.float32)
    r = max(1, int(round((np.sqrt(4 * s * s + 1) - 1) / 2)))
    for ax in (0, 1):
        for _ in range(3):
            a = _box(a, r, ax)
    return a


def _grow(m, n=1):
    for i in range(n):
        p = np.pad(m, 1)
        o = p[1:-1, 1:-1] | p[:-2, 1:-1] | p[2:, 1:-1] | p[1:-1, :-2] | p[1:-1, 2:]
        if i % 2:
            o |= p[:-2, :-2] | p[2:, 2:] | p[:-2, 2:] | p[2:, :-2]
        m = o
    return m


def _depth(m, limit=64):
    """How many cells deep inside the mask each cell is."""
    d = np.zeros(m.shape, np.int32)
    for _ in range(limit):
        if not m.any():
            break
        d += m
        m = ~_grow(~m) & np.pad(np.ones((m.shape[0] - 2, m.shape[1] - 2), bool), 1)
    return d


def label(m):
    """Connected pieces (8 neighbours). Returns labels 1..n (0 = empty) and n."""
    h, w = m.shape
    idx = np.arange(h * w).reshape(h, w)
    A, B = [], []
    for dy, dx in ((0, 1), (1, 0), (1, 1), (1, -1)):
        a = np.s_[0:h - dy, max(0, -dx):w - max(0, dx)]
        b = np.s_[dy:h, max(0, dx):w + min(0, dx)]
        e = m[a] & m[b]
        A.append(idx[a][e]); B.append(idx[b][e])
    A, B = np.concatenate(A), np.concatenate(B)
    p = np.arange(h * w)
    while len(A):
        ra, rb = p[A], p[B]
        ne = ra != rb
        if not ne.any():
            break
        A, B, ra, rb = A[ne], B[ne], ra[ne], rb[ne]
        np.minimum.at(p, np.maximum(ra, rb), np.minimum(ra, rb))
        while True:
            q = p[p]
            if (q == p).all():
                break
            p = q
    r = np.where(m.ravel(), p, -1)
    u, inv = np.unique(r, return_inverse=True)
    inv = inv.reshape(h, w)
    if u[0] == -1:
        return inv, len(u) - 1
    return inv + 1, len(u)


def _fit(c, H, W, q):
    """Coarse map -> full size, smooth."""
    h, w = c.shape
    y = np.clip((np.arange(H) + 0.5) / q - 0.5, 0, h - 1); x = np.clip((np.arange(W) + 0.5) / q - 0.5, 0, w - 1)
    y0 = np.floor(y).astype(int); x0 = np.floor(x).astype(int)
    y1 = np.minimum(y0 + 1, h - 1); x1 = np.minimum(x0 + 1, w - 1)
    fy = (y - y0)[:, None]; fx = (x - x0)[None]
    c = c.astype(np.float32)
    return ((c[y0][:, x0] * (1 - fx) + c[y0][:, x1] * fx) * (1 - fy) + (c[y1][:, x0] * (1 - fx) + c[y1][:, x1] * fx) * fy).astype(np.float32)


def _down(a, q):
    H, W = a.shape[0] // q * q, a.shape[1] // q * q
    return a[:H, :W].reshape(H // q, q, W // q, q).mean((1, 3))


def _sample(im, Y, X):
    """Bilinear, 0 outside. im HxWxC."""
    h, w = im.shape[:2]
    y0 = np.floor(Y).astype(int); x0 = np.floor(X).astype(int)
    fy = (Y - y0)[..., None]; fx = (X - x0)[..., None]
    out = 0.0
    for dy, wy in ((0, 1 - fy), (1, fy)):
        for dx, wx in ((0, 1 - fx), (1, fx)):
            yy, xx = y0 + dy, x0 + dx
            ok = (yy >= 0) & (xx >= 0) & (yy < h) & (xx < w)
            out = out + im[yy.clip(0, h - 1), xx.clip(0, w - 1)] * (wy * wx * ok[..., None])
    return out


def bleed(rgb, solid):
    """See-through pixels take the colour of the nearest leaf or vine, so mip maps get no dark or pale rims."""
    lv = [(rgb * solid[..., None], solid.astype(np.float32))]
    while min(lv[-1][1].shape) > 1:
        c, w = lv[-1]
        c = np.pad(c, ((0, c.shape[0] % 2), (0, c.shape[1] % 2), (0, 0))); w = np.pad(w, ((0, w.shape[0] % 2), (0, w.shape[1] % 2)))
        f = lambda a: a[::2, ::2] + a[1::2, ::2] + a[::2, 1::2] + a[1::2, 1::2]
        c, w = f(c), f(w); k = np.maximum(w, 1.0)
        lv.append((c / k[..., None], w / k))
    out = lv[-1][0] / np.maximum(lv[-1][1], 1e-6)[..., None]
    for c, w in lv[-2::-1]:
        up = np.repeat(np.repeat(out, 2, 0), 2, 1)[:c.shape[0], :c.shape[1]]
        out = c + up * (1 - np.clip(w, 0, 1))[..., None]
    return np.where(solid[..., None], rgb, out).astype(np.float32)


# ---------------------------------------------------------------- leaves

def split_leaves(rgba):
    """Whole leaves out of a cut-out picture (0-255 RGBA): every separate piece is one leaf, stem at the bottom."""
    a = rgba[..., 3] >= 128
    if a.mean() > 0.97:
        raise ValueError("the leaf picture has no transparent background")
    q = max(1, max(a.shape) // 512)
    lb, n = label(_down(a.astype(np.float32), q) > 0.3)
    out = []
    for i in range(1, n + 1):
        ys, xs = np.nonzero(lb == i)
        if len(ys) * q * q < max(a.sum() * 0.02, 300):
            continue
        y0, y1, x0, x1 = max(ys.min() - 1, 0) * q, (ys.max() + 2) * q, max(xs.min() - 1, 0) * q, (xs.max() + 2) * q
        c = rgba[y0:y1, x0:x1].astype(np.float32)
        k = np.repeat(np.repeat(_grow(lb == i, 1), q, 0), q, 1)[y0:y1, x0:x1]
        c = c[:k.shape[0], :k.shape[1]].copy(); c[..., 3] *= k
        yy, xx = np.nonzero(c[..., 3] >= 128)
        if len(yy) < 200:
            continue
        L = float(yy.max() - yy.min() + 1)
        low = yy > yy.max() - max(2, L * 0.04); top = yy < yy.min() + max(2, L * 0.04)
        lum = c[..., :3].mean(2); lo, hi = np.percentile(lum[c[..., 3] > 200] if (c[..., 3] > 200).any() else lum, [3, 98])
        c[..., :3] = bleed(c[..., :3], c[..., 3] >= 200)
        out.append(dict(im=c, base=np.array([xx[low].mean(), yy.max()], float), tip=np.array([xx[top].mean(), yy.min()], float),
                        lo=float(lo), hi=float(max(hi, lo + 8)), fill=len(yy) / L ** 2))
    return out


def _ramp(px):
    """Eight colours, dark to light, of the given pixels."""
    px = px[np.argsort(px.sum(1))]
    e = np.linspace(0, len(px), 9).astype(int)
    return np.array([px[a:max(b, a + 1)].mean(0) for a, b in zip(e[:-1], e[1:])])


# ---------------------------------------------------------------- the work

def find_bunches(alpha, threshold=128, thick=0.030, smallest=0.0135):
    """Solid mats of leaves. Returns q, [(box in cells, bunch cells, core cells)] and what was left alone and why.
    Measured 2026-12-27 (thick part / whole bunch): GSIvy mats 0.71-0.92; vanilla RoseBush01, Vines01, NFMossVines01,
    which have their gaps already, 0.06-0.40; vanilla hedges and maple are thick but only 0.79-0.83 filled (mats 0.94+). A single leaf or flower is thick too, but small (under 0.0135 of the sheet).
    """
    N = max(alpha.shape); q = max(1, N // GRID)
    full = _down((alpha >= threshold).astype(np.float32), q); occ = full > 0.35
    lb, n = label(occ)
    need = max(2, int(round(thick * GRID / 2)))
    d = _depth(np.pad(occ, 1))[1:-1, 1:-1]
    seed = d > need
    core = _grow(seed, need) & occ
    others = np.zeros(occ.shape, bool); out, left = [], dict(thin=0, open=0, small=0, solid=0)
    for i in range(1, n + 1):
        m = lb == i
        if m.sum() < 12:
            continue                              # a crumb: goes with the bunch it lies next to
        others |= m
        c = core & m
        ys, xs = np.nonzero(m); box = (np.ptp(ys) + 1) * (np.ptp(xs) + 1)
        why = ("thin" if c.sum() < 60 else "solid" if m.sum() > 0.97 * box and m.sum() > 0.05 * m.size else   # bark, a tiling part
               "open" if c.sum() < 0.55 * m.sum() or full[c].mean() < 0.88 else "small" if c.sum() < smallest * m.size else "")
        if why:
            left[why] += 1
            continue
        s = np.s_[max(ys.min() - 5, 0):ys.max() + 6, max(xs.min() - 5, 0):xs.max() + 6]
        out.append((s, m[s], c[s]))
    left["cells"] = others
    return q, out, left


def _routes(cells, roots, cost):
    h, w = cells.shape
    dist = np.full(h * w, np.inf); prev = np.full(h * w, -1); C = cost.ravel(); ok = cells.ravel(); pq = []
    for r in roots:
        dist[r] = 0; pq.append((0.0, r))
    heapq.heapify(pq)
    nb = [(dy, dx, float(np.hypot(dy, dx))) for dy in (-1, 0, 1) for dx in (-1, 0, 1) if dy or dx]
    while pq:
        d, g = heapq.heappop(pq)
        if d > dist[g]:
            continue
        y, x = divmod(g, w)
        for dy, dx, l in nb:
            yy, xx = y + dy, x + dx
            if 0 <= yy < h and 0 <= xx < w:
                k = yy * w + xx
                if ok[k] and d + (C[g] + C[k]) / 2 * l < dist[k]:
                    dist[k] = d + (C[g] + C[k]) / 2 * l; prev[k] = g; heapq.heappush(pq, (dist[k], k))
    return dist, prev


def _noise(shape, s, rng):
    n = blur(rng.normal(size=shape).astype(np.float32), s)
    return n / (n.std() + 1e-6)


def _open_bunch(rgb, al, cells, core, q, leaves, opening, up, leaf_len, sheet_colors, keep_odd, must, rng):
    """One bunch. rgb/al = crop at full size. up = unit vector (x,y) in the picture that points to where it is attached."""
    H, W = al.shape; h, w = cells.shape
    wob = _noise((H, W), max(2.0, q * 0.6), rng) * 0.10
    coref = (_fit(blur(core, 0.8), H, W, q) + wob > 0.5) & al
    # ---- what stays: thin parts, and parts with a colour of their own (flowers, pods)
    keep = al & ~coref
    mx, mn = rgb.max(2), rgb.min(2); sat = (mx - mn) / np.maximum(mx, 1)
    lit = coref & (mx > 45) & (sat > 0.18)
    if lit.sum() < 400:
        lit = coref & (mx > np.percentile(mx[coref], 40))
    ch = rgb / np.maximum(rgb.sum(2, keepdims=True), 1)
    med = np.median(ch[lit], 0)
    odd = np.zeros_like(al)
    if keep_odd:
        far = np.abs(ch - med).sum(2)
        o = blur((coref & (far > max(0.20, np.percentile(far[lit], 50) * 3)) & (mx > 90) & (sat > 0.5)).astype(np.float32), q * 0.25) > 0.55
        if 0 < o.sum() < 0.25 * coref.sum():
            f = 4; lb, n = label(_down(o.astype(np.float32), f) > 0.5)
            if n:
                sz = np.bincount(lb.ravel()); sz[0] = 0
                g = (sz >= (0.012 * GRID * q / f) ** 2)[lb]
                g = np.repeat(np.repeat(g, f, 0), f, 1); g = np.pad(g, ((0, H - g.shape[0]), (0, W - g.shape[1])))
                odd = o & g
    keep |= odd
    px = rgb[lit & ~odd]
    if len(px) < 64:
        px = rgb[coref]
    px = px[rng.integers(0, len(px), 60000)] if len(px) > 60000 else px
    lum = px.sum(1); px = px[lum >= np.percentile(lum, 30)]    # the old mat's deep shadows are not a leaf colour
    ramp = _ramp(px); warmth = px[:, 0] - px[:, 1]
    ramps = [ramp, _ramp(px[warmth >= np.median(warmth)]), _ramp(px[warmth <= np.median(warmth)])]
    # ---- where it is attached, and the cheapest wandering way from there to everywhere in the bunch
    ys, xs = np.nonzero(core); pr = xs * up[0] + ys * up[1]
    along = -xs * up[1] + ys * up[0]; edge = pr >= pr.max() - max(3, 0.10 * np.ptp(pr))
    e_i = np.nonzero(edge)[0]; span = np.ptp(along[e_i]); nr = int(np.clip(round(span / 24), 1, 4))
    roots = []
    for t in (np.arange(nr) + 0.5) / nr:
        j = e_i[np.argmin(np.abs(along[e_i] - (along[e_i].min() + span * t)))]
        r = int(ys[j] * w + xs[j])
        if r not in roots:
            roots.append(r)
    dep = _depth(np.pad(cells, 1))[1:-1, 1:-1]
    cost = np.exp(_noise((h, w), 2.2, rng) * 0.75) * (1 + 3 / (dep + 0.6))
    dist, prev = _routes(cells, roots, cost)
    pos = lambda g: np.array([(g % w + 0.5) * q, (g // w + 0.5) * q], float) + np.random.default_rng(int(g)).uniform(-0.37, 0.37, 2) * q
    cell = lambda p: int(np.clip(p[1] // q, 0, h - 1)) * w + int(np.clip(p[0] // q, 0, w - 1))
    ends = []                                     # (cell, end point, end width, weight)
    # tendrils that hang on the part being opened get a vine of their own
    f = max(1, q // 4); kt = _down(keep.astype(np.float32), f) > 0.4; ct = _grow(_down(coref.astype(np.float32), f) > 0.4, 3)
    lk, nk = label(kt & ~(_down(odd.astype(np.float32), f) > 0.4)); far_c = _depth(np.pad(~ct, 1, constant_values=True), 400)[1:-1, 1:-1]
    drop = np.zeros(nk + 1, bool)
    for i in range(1, nk + 1):
        yy, xx = np.nonzero(lk == i); t = ct[yy, xx]
        if t.any() and far_c[yy, xx].max() * f < 0.55 * leaf_len:
            drop[i] = True; continue              # only the cut-off tips of old leaves: broken pieces, not a tendril
        lt, nt = label((lk == i) & ct)            # one vine for every place where it leaves the mat, as thick as it is there
        for j in range(1, nt + 1):
            ty, tx = np.nonzero(lt == j)
            if len(ty) < 3:
                continue
            c = np.array([tx.mean(), ty.mean()]); near = np.hypot(xx - c[0], yy - c[1]) < 0.35 * leaf_len / f + 3
            inn = np.array([xx[near].mean(), yy[near].mean()]); g = cell((c + 0.5) * f)
            wide = min(np.hypot(np.ptp(ty), np.ptp(tx)) * f * 0.75, leaf_len * 0.30)
            if np.isfinite(dist[g]):
                ends.append((g, (inn + 0.5) * f, max(wide, q * 0.35), len(yy) * f * f / nt))
    gone = np.repeat(np.repeat(drop[lk], f, 0), f, 1); gone = np.pad(gone, ((0, H - gone.shape[0]), (0, W - gone.shape[1])))
    keep &= ~_grow(gone, f + 1) | odd
    for p in must:                                # loose cards in the mesh: something must be there to see
        g = cell(p)
        if np.isfinite(dist[g]):
            ends.append((g, np.asarray(p, float), q * 0.35, leaf_len ** 2 * 0.4))
    # ---- whole leaves at the ends of the vines
    lay = np.zeros((H, W, 3), np.float32); la = np.zeros((H, W), np.float32)
    nx = np.zeros((H, W), np.float32); ny = np.zeros((H, W), np.float32)
    fixed = blur(odd, 1) > 0.3
    area = float(coref.sum()); target = (1 - opening) * area * 0.90; got = float(odd.sum()); placed = 0
    ok_cells = np.nonzero((core & np.isfinite(dist).reshape(h, w)).ravel())[0]
    room = _fit(blur(_grow(core, 1), 0.7), H, W, q) > 0.35
    dens = np.zeros((h, w), np.float32); order = rng.permutation(np.repeat(ok_cells, 4)); wt = np.array([1.0] * len(leaves)); wt /= wt.sum()
    down = -np.asarray(up, float); tries = 0
    rad = max(1, int(leaf_len / q * 0.9))
    for g in order:
        if got >= target or tries > 6000:
            break
        y, x = divmod(int(g), w)
        nb = np.s_[max(0, y - rad):y + rad + 1, max(0, x - rad):x + rad + 1]
        if dens[nb].sum() / max(core[nb].sum(), 1) > (1 - opening) * 1.05:
            continue                              # leafy enough here: leave the gap
        tries += 1
        P = int(prev[g]); PP = int(prev[P]) if P >= 0 else -1
        a0 = pos(g); d0 = a0 - pos(PP if PP >= 0 else P) if P >= 0 else down
        d0 = d0 / (np.hypot(*d0) + 1e-6) + down * 0.6 + rng.normal(0, 0.45, 2); d0 /= np.hypot(*d0) + 1e-6
        lf = leaves[rng.choice(len(leaves), p=wt)]; ln = leaf_len * rng.uniform(0.62, 1.15)
        nn = np.array([-d0[1], d0[0]]); wd = rng.uniform(0.75, 1.0) * rng.choice([-1, 1]); bend = rng.normal(0, 0.13); R = int(ln * 0.95) + 4
        c = a0 + d0 * ln * 0.5; X0, Y0 = int(c[0]) - R, int(c[1]) - R
        if X0 < 0 or Y0 < 0 or X0 + 2 * R >= W or Y0 + 2 * R >= H:
            continue
        e1 = lf["tip"] - lf["base"]; Ls = np.hypot(*e1); e1 = e1 / Ls; e2 = np.array([-e1[1], e1[0]])
        s = np.s_[Y0:Y0 + 2 * R, X0:X0 + 2 * R]
        key = round(np.log2(max(Ls / ln, 1)) * 2)
        if key not in lf:
            k = 2 ** (key / 2); lf[key] = blur(lf["im"], 0.42 * k if k > 1.05 else 0)

        def leaf_at(step, ch):
            gy, gx = np.mgrid[Y0:Y0 + 2 * R:step, X0:X0 + 2 * R:step].astype(np.float32)
            u = ((gx - a0[0]) * d0[0] + (gy - a0[1]) * d0[1]) / ln; v = (((gx - a0[0]) * nn[0] + (gy - a0[1]) * nn[1]) / ln - bend * u * u) / wd
            return u, v, _sample(lf[key][..., ch], lf["base"][1] + (u * e1[1] + v * e2[1]) * Ls, lf["base"][0] + (u * e1[0] + v * e2[0]) * Ls)
        st_ = max(1, int(ln / 24)); m = leaf_at(st_, slice(3, 4))[2][..., 0] > 127      # quick look first: does it fit here?
        if m.sum() < 8 or (m & ~room[s][::st_, ::st_]).sum() > 0.03 * m.sum() or \
                (m & ((la[s][::st_, ::st_] > 0.5) | fixed[s][::st_, ::st_])).sum() > 0.17 * m.sum():
            continue
        u, v, S = leaf_at(1, slice(0, 4))
        qa = S[..., 3] / 255.0; m = qa > 0.5; n = m.sum()
        if n < 60:
            continue
        if (m & ~room[s]).sum() > 0.01 * n or (m & ((la[s] > 0.5) | fixed[s])).sum() > 0.14 * n:
            continue
        T = ((S[..., :3].mean(2) - lf["lo"]) / (lf["hi"] - lf["lo"])).clip(0, 1)
        if sheet_colors:
            R1 = ramps[rng.integers(0, 3)]; z = T * 7; i0 = z.astype(int).clip(0, 6); fr = (z - i0)[..., None]
            col = R1[i0] * (1 - fr) + R1[i0 + 1] * fr
        else:
            col = S[..., :3]
        lit_ = 1 + 0.30 * (v * np.sign(wd) * nn[1] * -1 + (0.45 - u) * -d0[1])
        edge_ = blur(m, max(1.0, ln * 0.03)); dry = np.clip(1 - (edge_ - 0.5) * 2, 0, 1)[..., None] * m[..., None] * 0.35
        col = col * (lit_ * rng.uniform(0.88, 1.12))[..., None]
        if sheet_colors:
            col = col * (1 - dry) + col * np.array([0.85, 0.62, 0.45]) * dry
        aa = np.clip((qa - 0.25) * 2, 0, 1)
        sh = blur(np.roll(qa, (max(1, int(ln * 0.03)), max(1, int(ln * 0.02))), (0, 1)), ln * 0.03) * 0.45
        lay[s] = (lay[s] * (1 - sh * (la[s] > 0.5))[..., None]) * (1 - aa[..., None]) + col * aa[..., None]
        gyT, gxT = np.gradient(blur(T, 0.8))
        hx = (v * np.sign(wd) * nn[0] + (u - 0.5) * d0[0]) * 0.55 - gxT * 2.2; hy = (v * np.sign(wd) * nn[1] + (u - 0.5) * d0[1]) * 0.55 - gyT * 2.2
        nx[s] = np.where(m, hx, nx[s]); ny[s] = np.where(m, hy, ny[s])
        new = m & (la[s] <= 0.5); got += float(new.sum()); la[s] = np.maximum(la[s], aa); placed += 1
        yy, xx = np.nonzero(new[::4, ::4]); np.add.at(dens, (((yy * 4 + Y0) // q).clip(0, h - 1), ((xx * 4 + X0) // q).clip(0, w - 1)), 16.0 / (q * q))
        ends.append((int(g), a0 + d0 * ln * 0.30, max(2.0, ln * 0.03), float(n)))
    # ---- vines: thickness follows how much foliage hangs on them
    load = {}
    for g, _, _, a in ends:
        while g >= 0:
            load[g] = load.get(g, 0.0) + a / (0.55 * leaf_len) ** 2; g = int(prev[g])
    kids = {}
    for g in load:
        if prev[g] >= 0:
            kids.setdefault(int(prev[g]), []).append(g)
    wf = lambda x: float(np.clip((0.40 + 0.40 * x ** 0.42) * leaf_len / 11.0, max(2.0, leaf_len * 0.045), leaf_len * 0.19))
    paths = []; stack = [(r, k) for r in roots for k in kids.get(r, [])]
    while stack:
        a, b = stack.pop(); chn = [a, b]
        while kids.get(chn[-1]):
            ks = sorted(kids[chn[-1]], key=lambda g: -load[g]); stack += [(chn[-1], k) for k in ks[1:]]; chn.append(ks[0])
        paths.append((load[chn[1]], np.array([pos(g) for g in chn]), [wf(load[chn[1]])] + [wf(load[g]) for g in chn[1:]]))
    for g, p, wd, a in ends:
        P = int(prev[g]); pts = ([pos(P)] if P >= 0 else []) + [pos(g), p]
        w0 = max(min(wf(load[g]), leaf_len * 0.08), wd * 0.8); paths.append((0.0, np.array(pts), list(np.linspace(w0, wd, len(pts)))))
    vc = np.zeros((H, W, 3), np.float32); vm = np.zeros((H, W), bool); vx = np.zeros((H, W), np.float32); vy = np.zeros((H, W), np.float32)
    lo, hi = ramp[1], ramp[6]; grey = lambda c, k: c * (1 - k) + c.mean() * k * np.array([1.12, 1.0, 0.82])
    c0, c1 = grey(lo, .55), grey(hi, .45)

    def draw(p, wn):
        L = np.r_[0, np.cumsum(np.hypot(*np.diff(p, axis=0).T))]
        if L[-1] < 2:
            return
        t = np.arange(0, L[-1], 0.6); n = len(t); sm = lambda a, s: blur(np.asarray(a, np.float32)[:, None], min(s, n / 6))[:, 0]
        X, Y = np.interp(t, L, p[:, 0]), np.interp(t, L, p[:, 1]); e = q * 1.7
        f0 = np.clip(t / e, 0, 1); f1 = np.clip((L[-1] - t) / e, 0, 1)
        X, Y = [p[0, k] * (1 - f0) + sm(c_, q * 0.9) * f0 for k, c_ in enumerate((X, Y))]
        X, Y = [p[-1, k] * (1 - f1) + c_ * f1 for k, c_ in enumerate((X, Y))]
        dx, dy = np.gradient(X), np.gradient(Y); l = np.hypot(dx, dy) + 1e-6; dx /= l; dy /= l
        ww = sm(np.interp(t, L, wn), q * 2.5) * (1 + 0.10 * np.clip(_noise((n, 1), min(q * 2.0, n / 6 + 0.3), rng)[:, 0], -2, 2))
        k = max(5, int(ww.max() * 1.7)); sv = np.linspace(-1, 1, k)
        XX = X[:, None] - dy[:, None] * sv * ww[:, None] / 2; YY = Y[:, None] + dx[:, None] * sv * ww[:, None] / 2
        ix, iy = np.round(XX).astype(int), np.round(YY).astype(int); ok = (ix >= 0) & (iy >= 0) & (ix < W) & (iy < H)
        gn = lambda a, b: _an(n, k, a, b, rng)
        T = np.clip(0.45 + 0.20 * gn(q * 0.6, 0.7) + 0.13 * gn(1.5, 1.0) + 0.14 * gn(q * 2.4, 3.0), 0, 1)[..., None]
        cc = (c0 * (1 - T) + c1 * T) * (0.42 + 0.62 * np.sqrt(np.clip(1 - sv ** 2, 0, 1)))[None, :, None]
        a = (iy[ok], ix[ok]); vc[a] = cc[ok]; vm[a] = True
        vx[a] = np.broadcast_to(-dy[:, None] * sv * 0.8, XX.shape)[ok]; vy[a] = np.broadcast_to(dx[:, None] * sv * 0.8, XX.shape)[ok]
    for _, p, wn in sorted(paths, key=lambda d: d[0]):
        draw(p, wn)
    # ---- put it together: vines behind, leaves over them, untouched parts on top
    leaf = la > 0.5; top = leaf | keep; f = max(1, q // 8)
    for again in (True, False):
        solid = top | vm
        c = _down(np.pad(solid, ((0, -H % f), (0, -W % f))).astype(np.float32), f) >= (0.5 if f > 1 else 0.01)
        lb, n = label(c); sz = np.bincount(lb.ravel()); sz[0] = 0; big = sz >= max(20, (leaf_len * 0.45 / f) ** 2)
        if not again or big.sum() < 2:
            break
        k0 = int(sz.argmax()); my, mx_ = np.nonzero(lb == k0); st_ = max(1, len(my) // 6000); my, mx_ = my[::st_], mx_[::st_]
        for i in np.nonzero(big)[0]:              # a stray piece: a short vine ties it to the rest
            if i == k0:
                continue
            yy, xx = np.nonzero(lb == i); t_ = max(1, len(yy) // 300); yy, xx = yy[::t_], xx[::t_]
            D = np.hypot(yy[:, None] - my, xx[:, None] - mx_); a_, b_ = np.unravel_index(D.argmin(), D.shape)
            if D[a_, b_] * f < 1.5 * leaf_len:
                e1 = np.array([xx[a_], yy[a_]]) + 0.5; e0 = np.array([mx_[b_], my[b_]]) + 0.5; cen = np.array([xx.mean(), yy.mean()]) + 0.5
                l_ = np.hypot(*(cen - e1)) + 1e-6; inn = e1 + (cen - e1) / l_ * min(l_, 0.25 * leaf_len / f); out_ = e0 + (e0 - e1) / (D[a_, b_] + 1e-6) * 0.1 * leaf_len / f
                draw(np.array([out_, (e0 + e1) / 2, inn]) * f, [leaf_len * 0.09, leaf_len * 0.08, leaf_len * 0.06])
    g = np.repeat(np.repeat(_grow(big[lb], 1), f, 0), f, 1)[:H, :W]; solid &= g      # crumbs that hang on nothing go
    vc *= (1 - 0.55 * blur(np.roll(top, (max(1, q // 2), max(1, q // 3)), (0, 1)), q * 0.55))[..., None]
    pieces = int(big.sum()); vine = vm & ~top & solid
    out = rgb.copy(); out[vine] = vc[vine]; nl = leaf & ~keep; out[nl] = lay[nl]
    a = np.clip(blur(solid, 0.9) * 1.3 - 0.15, 0, 1) * 255
    nx = np.where(vine, vx, nx); ny = np.where(vine, vy, ny)
    st = dict(leaves=placed, before=1 - float(al[_fit(core, H, W, q) > .5].mean()), after=1 - float(solid[coref].mean()), pieces=pieces,
              vine=float(vine.sum() / max(solid.sum(), 1)), odd=float(odd.sum() / area))
    return out.clip(0, 255), a, vine | (nl & solid), nx, ny, st


def _wide_end(xs, ys, u):
    """+1 when the bunch is wider at the end u points to, -1 when it is wider at the other end."""
    p = xs * u[0] + ys * u[1]; a = -xs * u[1] + ys * u[0]; t = (p - p.min()) / max(np.ptp(p), 1)
    w = lambda m: np.ptp(a[m]) if m.any() else 0
    return 1 if w(t > 0.66) >= w(t < 0.34) else -1


def _an(n, k, a, b, rng):
    r = rng.normal(size=(n, k)).astype(np.float32)
    r = _box(_box(r, max(1, int(min(a, n / 4))), 0), max(0, int(b)), 1)
    return r / (r.std() + 1e-6)


def open_foliage(rgba, leaves, opening=0.5, up=None, leaf_size=0.0, sheet_colors=True, keep_odd=True, threshold=128,
                 normal=None, specular=None, must=(), seed=1, smallest=0.0135):
    """rgba 0-255 HxWx4, row 0 = top of the picture. leaves = split_leaves(...) results. up = picture direction (x right,
    y down) towards where bunches are attached, None = work it out from the shape (a bunch is widest where it is
    attached), or a function(x0, y0, x1, y1) that returns (direction, sure) for the bunch in that box. must = picture points that
    have to stay covered. Returns dict(rgba, normal, specular, bunches=[stats], left={why: bunches not touched})."""
    rgba = np.asarray(rgba, np.float32); A = rgba[..., 3]; N = max(A.shape)
    q, bunches, left = find_bunches(A, threshold, smallest=smallest)
    others = left.pop("cells"); out, al = rgba[..., :3].copy(), A.copy(); nrm = None if normal is None else np.asarray(normal, np.float32).copy()
    spc = None if specular is None else np.asarray(specular, np.float32).copy(); stats = []
    owner = np.zeros((A.shape[0] // q, A.shape[1] // q), np.int32)
    for i, (s, cells, _) in enumerate(bunches):
        owner[s][cells] = i + 1

    def one(i):
        s, cells, core = bunches[i]
        rng = np.random.default_rng(seed * 1000 + i); y0, x0 = s[0].start * q, s[1].start * q; h, w = cells.shape
        fs = np.s_[y0:min(y0 + h * q, A.shape[0]), x0:min(x0 + w * q, A.shape[1])]
        h, w = -(-(fs[0].stop - y0) // q), -(-(fs[1].stop - x0) // q); cells, core = cells[:h, :w], core[:h, :w]
        near = _grow(owner == i + 1, 5) & (~others | (owner == i + 1))
        mine = np.repeat(np.repeat(near[s], q, 0), q, 1)[:fs[0].stop - y0, :fs[1].stop - x0]
        mine = np.pad(mine, ((0, fs[0].stop - y0 - mine.shape[0]), (0, fs[1].stop - x0 - mine.shape[1])))
        m = mine & (A[fs] >= threshold); depth = _depth(np.pad(core, 1)).max()
        ln = leaf_size * N if leaf_size > 0 else float(np.clip(depth * q * 0.62, 0.018 * N, 0.045 * N))
        ys, xs = np.nonzero(core); cen = (x0 + xs.mean() * q, y0 + ys.mean() * q)
        u, sure = up(x0, y0, fs[1].stop, fs[0].stop) if callable(up) else (up, up is not None)
        u = np.asarray((0.0, -1.0) if u is None else u, float); u = u / (np.hypot(*u) + 1e-9)
        if not sure and _wide_end(xs, ys, u) < 0:
            u = -u
        pts = [(p[0] - x0, p[1] - y0) for p in must if x0 <= p[0] < fs[1].stop and y0 <= p[1] < fs[0].stop]
        st0 = dict(up=tuple(round(float(v), 2) for v in u), center=cen, leaf_px=ln)
        return fs, m, mine, st0, _open_bunch(rgba[fs][..., :3], m, cells, core, q, leaves, opening, u, ln, sheet_colors, keep_odd, pts, rng)

    if len(bunches) > 1:
        with ThreadPoolExecutor(min(4, os.cpu_count() or 1)) as pool:
            done = list(pool.map(one, range(len(bunches))))
    else:
        done = [one(i) for i in range(len(bunches))]
    for fs, m, zone, st0, (c, a, new, nx, ny, st) in done:
        out[fs] = np.where((zone & new)[..., None], c, out[fs]); al[fs] = np.where(zone, a, al[fs])
        new = new & zone
        if nrm is not None:
            lum = blur(c.max(2), 1.0); gy, gx = np.gradient(lum); X = np.clip(nx - gx / 75, -.9, .9); Y = np.clip(ny - gy / 75, -.9, .9)
            nn = 128 + 127 * np.stack([X, Y, np.sqrt(np.clip(1 - X * X - Y * Y, .05, 1))], 2)      # FO4 = DirectX: green points down
            nrm[fs] = np.where(new[..., None], nn, nrm[fs])
        if spc is not None:
            ref = spc[fs][..., :3]; src = ref[m]
            g = c.max(2); t = ((g - 30) / 170).clip(0, 1)[..., None]; lo, hi = np.percentile(src, 25, axis=0), np.percentile(src, 80, axis=0)
            v = lo * (1 - t) + hi * t; spc[fs] = np.where(new[..., None], v, spc[fs][..., :3])
        st.update(st0); stats.append(st)
    solid = al >= threshold
    out = bleed(out, solid)
    return dict(rgba=np.dstack([out, al]).clip(0, 255), normal=nrm, specular=spc, bunches=stats, left=left)


# ---------------------------------------------------------------- Blender side

try:
    import bpy
    from bpy.props import BoolProperty, EnumProperty, FloatProperty, IntProperty, StringProperty
    from bpy.types import Operator
except ImportError:            # plain Python: the functions above still work
    bpy = None
    Operator = object


def _pixels(img):
    """0-255 RGBA, row 0 = top of the picture."""
    w, h = img.size
    if not w or not h:
        raise ValueError(f"'{img.name}' has no picture data (file missing?)")
    b = np.empty(w * h * img.channels, np.float32); img.pixels.foreach_get(b); b = b.reshape(h, w, img.channels)[::-1] * 255.0
    if img.channels == 4:
        return b
    out = np.full((h, w, 4), 255, np.float32); out[..., :min(3, img.channels)] = b[..., :3]
    return out


def _slots(mat):
    """{'d','n','s': (image node, image)} of a material, by node name / what it feeds / file name."""
    out = {}
    if not mat or not mat.node_tree:
        return out
    for n in mat.node_tree.nodes:
        if n.type != 'TEX_IMAGE' or n.image is None:
            continue
        to = {l.to_socket.name.lower() for o in n.outputs for l in o.links}
        nm = f"{n.name} {n.label}".lower(); stem = os.path.splitext(os.path.basename(n.image.filepath or n.image.name))[0].lower()
        k = ("n" if "normal" in nm or "normal" in to or stem.endswith("_n") else "s" if "spec" in nm or stem.endswith("_s") else
             "d" if "diffuse" in nm or to & {"diffuse", "base color"} or stem.endswith("_d") else None)
        if k and k not in out:
            out[k] = (n, n.image)
    return out


def _mesh_info(obj, W, H):
    """From the plant itself: which way is up in each part of the picture, and the spots behind loose little cards."""
    me = obj.data; me.calc_loop_triangles(); uvl = me.uv_layers.active; n = len(me.loop_triangles)
    if uvl is None or not n:
        return None, []
    tl = np.empty(n * 3, np.int32); me.loop_triangles.foreach_get("loops", tl); tv = np.empty(n * 3, np.int32); me.loop_triangles.foreach_get("vertices", tv)
    uv = np.empty(len(me.loops) * 2, np.float32); uvl.data.foreach_get("uv", uv); co = np.empty(len(me.vertices) * 3, np.float32); me.vertices.foreach_get("co", co)
    M = np.array(obj.matrix_world)[:3, :3]; z = (co.reshape(-1, 3) @ M.T)[:, 2][tv].reshape(n, 3)
    T = uv.reshape(-1, 2)[tl].reshape(n, 3, 2).copy(); T -= np.floor(T.mean(1))[:, None]          # tiles repeat: bring them into 0..1
    P = np.stack([T[..., 0] * W, (1 - T[..., 1]) * H], 2); a, b = P[:, 1] - P[:, 0], P[:, 2] - P[:, 0]
    det = a[:, 0] * b[:, 1] - a[:, 1] * b[:, 0]; ok = np.abs(det) > 1e-3; dz1, dz2 = z[:, 1] - z[:, 0], z[:, 2] - z[:, 0]
    dd = np.where(ok, det, 1); g = np.stack([(dz1 * b[:, 1] - dz2 * a[:, 1]) / dd, (dz2 * a[:, 0] - dz1 * b[:, 0]) / dd], 1) * ok[:, None]
    ar = np.abs(det) / 2; mid = P.mean(1)

    def vertical(x0, y0, x1, y1):
        m = (mid[:, 0] >= x0) & (mid[:, 0] < x1) & (mid[:, 1] >= y0) & (mid[:, 1] < y1)
        d = (g[m] * ar[m, None]).sum(0); s = (np.hypot(*g[m].T) * ar[m]).sum()
        return (tuple(d / np.hypot(*d)) if s > 0 and np.hypot(*d) > 0.35 * s else (0.0, -1.0)), False
    # loose little cards (a single leaf, a flower) hang in front of the big ones: once the mat has gaps they would float,
    # so the spot on the big card right behind each of them has to keep a vine or a leaf
    X = (co.reshape(-1, 3) @ M.T); tri = tv.reshape(n, 3)
    _, same = np.unique(np.round(X / max(np.ptp(X, 0).max(), 1e-9) * 2e4), axis=0, return_inverse=True); tw = same.reshape(-1)[tri]
    p = np.arange(tw.max() + 1); e = np.concatenate([tw[:, [0, 1]], tw[:, [1, 2]]])
    while True:
        r = p[e]; lo = r.min(1)
        if (r[:, 0] == r[:, 1]).all():
            break
        np.minimum.at(p, r[:, 0], lo); np.minimum.at(p, r[:, 1], lo)
        while (p[p] != p).any():
            p = p[p]
    part = p[tw[:, 0]]; ids, part = np.unique(part, return_inverse=True)
    if len(ids) < 2 or len(ids) > 3000:
        return vertical, []
    V = X[tri]; size = np.array([np.ptp(V[part == i].reshape(-1, 3), 0).max() for i in range(len(ids))])
    big = size > 0.35 * size.max(); bt = np.nonzero(big[part])[0]; must = []
    if big.all():
        return vertical, []
    from mathutils.bvhtree import BVHTree
    from mathutils import Vector
    from mathutils.geometry import barycentric_transform
    tree = BVHTree.FromPolygons([tuple(x) for x in V[bt].reshape(-1, 3)], [(3 * i, 3 * i + 1, 3 * i + 2) for i in range(len(bt))])
    for i in np.nonzero(~big)[0]:
        c = Vector(V[part == i].reshape(-1, 3).mean(0)); at, _, k, d = tree.find_nearest(c)
        if at is None or d > size[i]:
            continue
        t = bt[k]; w = barycentric_transform(at, *[Vector(x) for x in V[t]], *[Vector((x[0], x[1], 0)) for x in P[t]])
        q = (min(max(w.x, 0), W - 1), min(max(w.y, 0), H - 1))
        if all(np.hypot(q[0] - o[0], q[1] - o[1]) > 0.004 * max(W, H) for o in must):
            must.append(q)
    return vertical, must[:150]


def load_leaves(path):
    p = bpy.path.abspath(path); files = []
    if os.path.isdir(p):
        files = [os.path.join(p, f) for f in sorted(os.listdir(p)) if f.lower().endswith((".png", ".tga", ".tif", ".tiff", ".dds", ".webp"))]
    elif os.path.isfile(p):
        files = [p]
    out, bad = [], []
    for f in files[:60]:
        img = bpy.data.images.load(f, check_existing=False)
        try:
            out += split_leaves(_pixels(img))
        except ValueError as e:
            bad.append(f"{os.path.basename(f)}: {e}")
        finally:
            bpy.data.images.remove(img)
    return out, bad


def _save(name, rgba, folder, like):
    """New picture file next to the others; never on top of an existing one."""
    path = os.path.join(folder, name + ".png"); i = 2
    while os.path.exists(path):
        path = os.path.join(folder, f"{name}{i}.png"); i += 1
    h, w = rgba.shape[:2]
    img = bpy.data.images.new(os.path.basename(path), w, h, alpha=True); img.colorspace_settings.name = like.colorspace_settings.name
    img.alpha_mode = 'CHANNEL_PACKED'                 # keep the colour in see-through parts (mip maps need it)
    img.pixels.foreach_set((rgba[::-1].astype(np.float32) / 255.0).ravel()); img.filepath_raw = path; img.file_format = 'PNG'; img.save(); img.reload()
    return img


class FO4_OT_OpenUpFoliage(Operator):
    """Turn a solid mat of leaves on the selected plant's texture into real foliage: gaps you can see through, vines that run to every leaf, whole leaves.
Flowers, tendrils and plants that already have their gaps are left alone. Your texture files are not changed: the result is new files on a copy of the material"""
    bl_idname = "fo4.open_up_foliage"
    bl_label = "Open Up Foliage"
    bl_options = {'REGISTER', 'UNDO'}

    if bpy is not None:
        leaves_path: StringProperty(name="Leaves", subtype='FILE_PATH', description="Picture of whole cut-out leaves (see-through background, stem at the bottom), or a folder of them. "
                                    "Mossy's Background Remover can cut them out of a photo")
        opening: FloatProperty(name="Openness", default=0.5, min=0.2, max=0.8, subtype='FACTOR', description="How much of the solid mat becomes see-through")
        attached: EnumProperty(name="Grows From", default='AUTO', description="Where the bunches hold on; the vines start there", items=[
            ('AUTO', "Work it out", "From the shape of each bunch and the way it sits on the mesh"), ('TOP', "Top (hangs)", "All bunches hang down from their top"),
            ('BOTTOM', "Bottom (climbs)", "All bunches grow up from their bottom")])
        leaf_size: FloatProperty(name="Leaf Size", default=0.0, min=0.0, max=0.15, precision=3, description="Leaf length as part of the picture width; 0 = fits the bunches")
        sheet_colors: BoolProperty(name="Colour Leaves Like This Plant", default=True, description="Off: the leaves keep their own colours")
        keep_odd: BoolProperty(name="Keep Flowers and Pods", default=True, description="Strongly coloured parts that are not leaf-coloured stay as painted")
        smallest: FloatProperty(name="Smallest Bunch", default=0.0135, min=0.001, max=0.5, precision=4, description="Smaller solid shapes (a single leaf, a flower) are left alone; part of the whole picture")
        seed: IntProperty(name="Arrangement", default=1, min=0, description="Another number places the vines and leaves differently")
        output_dir: StringProperty(name="Save In", subtype='DIR_PATH', description="Empty = a folder 'Open Foliage' in the add-on's temp folder")

    @classmethod
    def poll(cls, context):
        o = context.active_object
        return o is not None and o.type == 'MESH' and context.mode == 'OBJECT'

    def invoke(self, context, event):
        if not self.leaves_path:
            self.leaves_path = context.scene.get("fo4_foliage_leaves", "")
        return context.window_manager.invoke_props_dialog(self, width=460)

    def _fail(self, context, msg):
        context.scene["fo4_foliage_status"] = msg; self.report({'WARNING'}, msg)
        return {'CANCELLED'}

    def execute(self, context):
        import tempfile
        obj = context.active_object; mat = obj.active_material; sl = _slots(mat)
        if "d" not in sl:
            return self._fail(context, "No colour texture found on this mesh's material: import or assign the plant's texture first")
        if not self.leaves_path.strip():
            return self._fail(context, "Pick a picture (or folder) of whole cut-out leaves first")
        leaves, bad = load_leaves(self.leaves_path)
        if not leaves:
            return self._fail(context, "No whole leaves found: " + ("; ".join(bad[:2]) if bad else "no pictures at that place"))
        context.scene["fo4_foliage_leaves"] = self.leaves_path; context.window.cursor_set('WAIT') if context.window else None
        try:
            D = _pixels(sl["d"][1]); H, W = D.shape[:2]; maps = {}; notes = []
            for k in "ns":
                if k in sl:
                    m = _pixels(sl[k][1])
                    if m.shape == D.shape:
                        maps[k] = m
                    else:
                        notes.append(f"{'normal' if k == 'n' else 'specular'} map not changed (different size)")
            vertical, must = _mesh_info(obj, W, H); v = vertical or (lambda *b: ((0.0, -1.0), False))
            sign = {'TOP': 1, 'BOTTOM': -1}.get(self.attached)
            up = v if sign is None else (lambda *b: (tuple(np.array(v(*b)[0]) * sign), True))
            R = open_foliage(D, leaves, self.opening, up, self.leaf_size, self.sheet_colors, self.keep_odd, 128,
                             maps["n"][..., :3] if "n" in maps else None, maps["s"][..., :3] if "s" in maps else None, must, self.seed, self.smallest)
        except (ValueError, MemoryError) as e:
            return self._fail(context, f"Open Up Foliage stopped: {e}")
        finally:
            if context.window:
                context.window.cursor_set('DEFAULT')
        left = R["left"]; why = [t for k, t in (("open", "{} already have their gaps"), ("small", "{} single leaves or flowers"), ("thin", "{} thin pieces"), ("solid", "{} solid (bark) parts")) if left[k]
                                 for t in [t.format(left[k])]]
        if not R["bunches"]:
            return self._fail(context, "Nothing to open on this texture: " + (", ".join(why) or "it has no see-through background"))
        folder = bpy.path.abspath(self.output_dir) if self.output_dir.strip() else os.path.join(tempfile.gettempdir(), "FO4 Open Foliage")
        os.makedirs(folder, exist_ok=True)
        new = mat.copy(); new.name = mat.name + " Open"; ns = _slots(new); obj.material_slots[obj.active_material_index].material = new
        for k, key in (("d", "rgba"), ("n", "normal"), ("s", "specular")):
            if k != "d" and k not in maps:
                continue
            a = R[key] if k == "d" else np.dstack([R[key], maps[k][..., 3]]); old = sl[k][1]
            stem = os.path.splitext(os.path.basename(old.filepath or old.name))[0]
            stem = (stem[:-2] if stem.lower().endswith("_" + k) else stem) + "_Open_" + k
            ns[k][0].image = _save(stem, a, folder, old)
        gap = np.mean([b["after"] for b in R["bunches"]]); loose = sum(b["pieces"] > 1 for b in R["bunches"])
        msg = f"{len(R['bunches'])} bunches opened: {gap:.0%} see-through, {sum(b['leaves'] for b in R['bunches'])} whole leaves on vines"
        msg += (f"; left alone: {', '.join(why)}" if why else "") + (f"; {loose} bunch(es) in more than one piece, look at them" if loose else "")
        msg += "".join("; " + n for n in notes + bad[:2]) + f". Saved in {folder}"
        context.scene["fo4_foliage_status"] = msg; self.report({'INFO'}, msg); print("Open Up Foliage:", msg)
        return {'FINISHED'}


classes = (FO4_OT_OpenUpFoliage,) if bpy is not None else ()
