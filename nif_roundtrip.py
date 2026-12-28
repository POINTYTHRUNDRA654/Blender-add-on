"""
nif_roundtrip.py

Restore original-NIF fields that PyNifly's Blender-scene export can't
reconstruct on its own, so importing a finished FO4 asset, tweaking it in
Blender, and exporting it back doesn't silently strip data the addon has no
UI for (see MEMORY/plan: Creosote01.nif round-trip investigation).

This only patches fields that have a simple, confirmed settable API on
PyNifly's own Python object model (root/shape name, NiShape.has_alpha_property,
node .flags / BSXFlags). Shader BLOCK TYPE (Effect vs Lighting) is NOT
attempted here -- it has no simple setter (shader_block_name is read-only and
fixed at block-creation time) and would need real block construction. That is
reported in ``could_not_restore`` instead of being silently dropped, so callers
can warn the user honestly rather than pretend nothing was lost.

Havok collision reattachment IS handled, but not via round-tripping -- see
``patch_native_collision`` below. PyNifly's own export-side collision
attachment (``CollisionHandler.export_collisions``) creates the
bhkNPCollisionObject/bhkPhysicsSystem blocks correctly in the DLL's live model
when the export target is a NiNode (e.g. an armature/skeleton root), but the
new blocks silently fail to persist through save()/reload when the target is
a leaf mesh shape (BSTriShape/BSSubIndexTriShape) -- confirmed by direct
testing: the block IDs are created, but the shape's own collisionID field
never gets linked at the DLL level, so the collision is orphaned and pruned on
save. Real FO4 static/architecture/furniture files always attach collision at
the NiNode root anyway (confirmed via reference-library reverse-engineering),
so ``patch_native_collision`` builds the collision directly on the exported
file's root node using PyNifly's public NifFile API, sidestepping the
shape-level bug entirely rather than depending on a PyNifly-side fix.

Guarded import: PyNifly (``io_scene_nifly``) is a separate Blender add-on.
If it isn't installed/enabled, every public function here is a no-op that
reports everything as not-restorable.
"""

from __future__ import annotations

import os
import struct

try:
    from io_scene_nifly.pyn import pynifly as _pynifly
except Exception:
    _pynifly = None

try:
    from io_scene_nifly.pyn import bhk_autounpack as _bau
    from io_scene_nifly.pyn import nifconstants as _nc
except Exception:
    _bau = None
    _nc = None

# ── Fallout 4 Havok materials ────────────────────────────────────────────────
# FO4's collision material ID is Bethesda's CRC32 (zero start value, no final
# XOR) of the lowercase material name from the MATT record's MNAM field, e.g.
# "Metal" -> 0x064003D4, "Wood" -> 0x1DD9C611, "Plastic" -> 0x7DFA6E05.
# Verified 2026-11-04 against the real game: all 147 MATT records were read
# from Fallout4.esm, and their IDs matched the material values in vanilla NIF
# collision (16 of 16 checked, e.g. AmmoBox -> MetalHollow, GraveStone -> Stone).
# Only a few names are shared with Skyrim's table (Stone, Wood, Grass, Glass,
# Cloth, Organic, Skin, Dirt); Skyrim names such as HEAVY_STONE or LIGHT_WOOD
# are not FO4 materials at all.
FO4_HAVOK_MATERIAL_NAMES = frozenset({
    'ActorArmored', 'ActorArmoredCrab', 'ActorGeneric', 'ActorGhost', 'ActorGlowing',
    'ActorInsect', 'ActorInsectSmall', 'ActorMetal', 'ActorMetalArmoredPower',
    'ActorMetalLarge', 'ActorMetalSmall', 'ActorSkeleton', 'ActorSkin', 'ActorSkinLarge',
    'ActorSkinSmall', 'ArmorHeavy', 'ArmorLight', 'Arrow', 'Axe1Hand', 'Basket', 'Book',
    'Bottle', 'BottleSmall', 'Brick', 'Carpet', 'CeramicMedium', 'CHAIN', 'Cloth',
    'ClothCushion', 'Coin', 'Concrete', 'ConcreteStairs', 'debug', 'Dirt', 'DirtStairs',
    'Generic', 'Glass', 'GlassStairs', 'Grass', 'GrassStairs', 'Gravel', 'Ice', 'Insect',
    'Insect Wing', 'InsectFloor', 'MaterialActorSynthGen1', 'MaterialBaseball',
    'MaterialBodyBone', 'MaterialCeramicCoffeeMug', 'MaterialClipboard',
    'MaterialGroundDirtLeaves', 'MaterialGroundGrassBush', 'MaterialGroundMetalA',
    'MaterialGroundTileVinyl', 'MaterialGroundTileVinylSanctuaryHills', 'MaterialMetalAuto',
    'MaterialMetalBucket', 'MaterialMetalCanTin', 'MaterialMetalChairFolding',
    'MaterialMetalGasLine', 'MaterialMetalGateVault', 'MaterialMetalLunchbox',
    'MaterialMetalShoppingCart', 'MaterialMetalSign', 'MaterialMetalStairs',
    'MaterialMetalTray', 'MaterialMetalVertibirdChassisLarge',
    'MaterialMetalVertibirdChassisSmall', 'MaterialMetalWeight', 'MaterialOtherBone',
    'MaterialPaperBoxCardboard', 'MaterialPaperBoxSmall', 'MaterialPaperMagazine',
    'MaterialPlasticBin', 'MaterialPlasticBowlingBall', 'MaterialPlasticLarge',
    'MaterialPlasticTrafficCone', 'MaterialRubberBall', 'MaterialRubberTire',
    'MaterialStoneSubwayPillarLarge', 'MaterialSubwayGate', 'MaterialWeaponBlockBladeMedium',
    'MaterialWeaponBlockBladeSmall', 'MaterialWeaponCasing', 'MaterialWeaponCasingMinigun',
    'MaterialWeaponCasingPistol', 'MaterialWeaponCasingRifle', 'MaterialWeaponCasingShotgun',
    'MaterialWeaponMetalBlade1Hand', 'MaterialWeaponMetalBlade1HandSmall',
    'MaterialWeaponMetalGrenade', 'MaterialWeaponMetalMine', 'MaterialWeaponPistol',
    'MaterialWeaponRifle', 'MaterialWeaponRifleLarge', 'MaterialWoodBoard', 'MaterialWoodBroom',
    'MaterialWoodCrate', 'Meat', 'Metal', 'MetalBarrel', 'MetalBarrelTrashCan',
    'MetalBarrelTrashCanOffice', 'MetalHeavy', 'MetalHollow', 'MetalLight', 'MetalSolid',
    'MetalStairs', 'Mud', 'Organic', 'OrganicLarge', 'OtherParent', 'Paper', 'Plastic',
    'PotsPans', 'Sand', 'Sandbag', 'ShieldHeavy', 'ShieldLight', 'Skin', 'Snow', 'SnowStairs',
    'Stone', 'StoneAsStairs', 'StoneBoulderLarge', 'StoneBoulderMedium', 'StoneBoulderSmall',
    'StoneBroken', 'StoneBrokenStairs', 'StoneHeavy', 'StoneStairs', 'WARD', 'Water',
    'WaterPuddle', 'Weapon', 'WeaponBlade2Hand', 'WeaponBlockBlunt', 'WeaponBlunt1Hand',
    'WeaponBlunt2Hand', 'WeaponBowsStaves', 'Web', 'Wood', 'WoodAsStairs', 'WoodBarrel',
    'WoodHeavy', 'WoodLight', 'WoodStairs'
})
_FO4_HAVOK_MATERIAL_BY_LOWER = {n.lower(): n for n in FO4_HAVOK_MATERIAL_NAMES}


def fo4_havok_material_id(name: str):
    """FO4 Havok material ID for a MATT material name (case-insensitive), or
    None when *name* is not a Fallout 4 material."""
    real = _FO4_HAVOK_MATERIAL_BY_LOWER.get(str(name or "").replace("_", "").lower()) \
        or _FO4_HAVOK_MATERIAL_BY_LOWER.get(str(name or "").lower())
    if real is None:
        return None
    import zlib
    return zlib.crc32(real.lower().encode("ascii"), 0xFFFFFFFF) ^ 0xFFFFFFFF


# Shape classes whose hknpShape userData (+0x18, 64-bit, upper half always 0
# in vanilla: 3,246 of 3,246 convex shapes checked) holds the material ID.
# hknpCompressedMeshShape is not listed: its material lives in the
# hknpBSMaterialProperties block instead (+0x34).
_HAVOK_SHAPES_WITH_MATERIAL = frozenset({
    "hknpConvexPolytopeShape", "hknpScaledConvexShape", "hknpDynamicCompoundShape",
    "hknpStaticCompoundShape", "hknpCapsuleShape", "hknpSphereShape",
})


_ALWAYS_UNRESTORABLE = [
    "Havok collision",
    "shader block type (Effect/Lighting)",
]


def available() -> bool:
    """True if PyNifly's low-level Python API (not just the bpy.ops wrapper)
    could be imported."""
    return _pynifly is not None


def _load(path):
    install_vanilla_hull_packer()     # every collision this module packs gets vanilla hulls
    return _pynifly.NifFile(str(path))


def restore_uvs_from_source(obj, min_match: float = 0.9) -> "tuple[bool, str]":
    """Give *obj* (a mesh with no UV map) the UVs of the NIF it came from.

    A piece imported from a NIF can lose its UV map in Blender (it then
    shows black). The export used to give it a Smart UV placeholder, so its
    texture no longer lined up in game. Here every triangle is matched to
    the original shape's triangle with the same corner positions, and each
    corner gets the original UV, so seams come back exactly. Sources tried:
    the mesh's own fo4_source_nif (or its imported root's), then the same
    Meshes\\... path in the unpacked game data. Blender's 1/70 scale and 1:1
    are both tried. Returns (True, note) when at least *min_match* of the
    triangles matched; otherwise (False, reason) and the mesh is untouched.
    """
    if _pynifly is None:
        return False, "PyNifly is not available"
    me = obj.data
    if not me.polygons:
        return False, "no faces"
    cands = []
    p = obj
    while p is not None:
        s = p.get("fo4_source_nif") if hasattr(p, "get") else None
        if s and str(s) not in cands:
            cands.append(str(s))
        p = p.parent
    try:
        from .bgsm_helpers import _game_data_root
        gd = _game_data_root()
    except Exception:
        gd = ""
    if gd:
        # The game's own copy first: the source NIF is often the file the
        # last export overwrote, which may already carry damaged UVs.
        game = []
        for c in list(cands):
            parts = os.path.normpath(c).split(os.sep)
            low = [x.lower() for x in parts]
            if "meshes" in low:
                i = len(low) - 1 - low[::-1].index("meshes")
                g = os.path.join(gd, *parts[i:])
                if os.path.isfile(g) and g not in cands and g not in game:
                    game.append(g)
        cands = game + cands
    cands = [c for c in cands if os.path.isfile(c)]
    if not cands:
        return False, "no source NIF on record and no game copy found"

    from mathutils import Vector as _V
    from mathutils.kdtree import KDTree as _KD
    bco = [v.co.copy() for v in me.vertices]
    polys = [(poly.index, list(poly.vertices), list(poly.loop_indices)) for poly in me.polygons]
    best = None   # (matched, total, path, shape name, loop -> uv)
    for path in cands:
        try:
            nif = _pynifly.NifFile(path)
        except Exception:
            continue
        for sh in nif.shapes:
            uvs = getattr(sh, "uvs", None)
            if not uvs:
                continue
            sv = sh.verts
            tris = sh.tris
            if not sv or not tris:
                continue
            xs = [v[0] for v in sv]; ys = [v[1] for v in sv]; zs = [v[2] for v in sv]
            ext = max(max(xs) - min(xs), max(ys) - min(ys), max(zs) - min(zs)) or 1.0
            tol = ext * 1e-3
            kd = _KD(len(sv))
            for i, v in enumerate(sv):
                kd.insert(_V(v), i)
            kd.balance()
            vert_tris = {}
            for ti, t in enumerate(tris):
                for k in t:
                    vert_tris.setdefault(k, []).append(ti)
            for scale in (1.0, 69.99125):
                loop_uv = {}
                matched = 0
                for _pi, vids, lids in polys:
                    if len(vids) != 3:
                        continue
                    # every original vertex near each corner (a UV seam
                    # puts several vertices on one position)
                    cand = [{i for (_c, i, _d) in kd.find_range(bco[v] * scale, tol)} for v in vids]
                    if not all(cand):
                        continue
                    pick = None
                    for k0 in cand[0]:
                        for ti in vert_tris.get(k0, ()):
                            t = tris[ti]
                            ks = []
                            for cset in cand:
                                hit = [k for k in t if k in cset and k not in ks]
                                if not hit:
                                    break
                                ks.append(hit[0])
                            if len(ks) == 3:
                                pick = ks
                                break
                        if pick:
                            break
                    if not pick:
                        continue
                    for k, li in zip(pick, lids):
                        u, v = uvs[k]
                        loop_uv[li] = (u, 1.0 - v)
                    matched += 1
                total = len(polys)
                if best is None or matched > best[0]:
                    best = (matched, total, path, sh.name, loop_uv)
    if best is None or best[1] == 0:
        return False, "no shape with UVs in the source NIF"
    matched, total, path, sname, loop_uv = best
    if matched < min_match * total:
        return False, (f"only {matched} of {total} faces match '{sname}' in "
                       f"{os.path.basename(path)} (the mesh was changed)")
    layer = me.uv_layers.new(name="UVMap")
    data = layer.data
    for li, uv in loop_uv.items():
        data[li].uv = uv
    me.update()
    return True, (f"UV map restored from the original '{sname}' in "
                  f"{os.path.basename(path)} ({matched} of {total} faces)")


def _match_shapes(orig_shapes, exp_shapes):
    """Pair up original <-> exported shapes by name, falling back to
    positional order when names don't line up (e.g. PyNifly de-duplicated
    a name on export)."""
    pairs = []
    exp_by_name = {getattr(s, "name", None): s for s in exp_shapes}
    used = set()
    for o in orig_shapes:
        name = getattr(o, "name", None)
        e = exp_by_name.get(name)
        if e is not None:
            pairs.append((o, e))
            used.add(id(e))
    if not pairs and len(orig_shapes) == len(exp_shapes):
        pairs = list(zip(orig_shapes, exp_shapes))
    return pairs


def patch_exported_nif(exported_path, original_path, obj) -> dict:
    """Restore what we can from *original_path* onto the just-written
    *exported_path*, using *obj* (the Blender mesh object) to decide whether
    the user intentionally renamed it.

    Returns ``{"restored": [...], "could_not_restore": [...]}`` -- always
    include the un-restorable items so callers can surface an honest warning.
    """
    report = {"restored": [], "could_not_restore": list(_ALWAYS_UNRESTORABLE)}

    if not available():
        report["could_not_restore"].insert(0, "name/alpha/flags (PyNifly Python API not available)")
        return report

    if not original_path or not os.path.isfile(original_path):
        return report
    if not exported_path or not os.path.isfile(exported_path):
        return report

    try:
        orig = _load(original_path)
        exp = _load(exported_path)
    except Exception as exc:
        report["could_not_restore"].append(f"(failed to open NIFs for patching: {exc})")
        return report

    # With both files open, name only what the original really had and the
    # export lost, instead of the blanket _ALWAYS_UNRESTORABLE list (which
    # told users a vanilla body "could not restore Havok collision" although
    # it never had any).
    report["could_not_restore"] = []
    try:
        if orig.root.collision_object is not None and exp.root.collision_object is None:
            report["could_not_restore"].append(
                "Havok collision (the original NIF had collision; add a UCX_ collision object to export it)")
    except Exception:
        report["could_not_restore"].append("Havok collision (could not compare)")

    dirty = False

    # ---- root name -------------------------------------------------------
    try:
        stored_original_name = obj.get("fo4_original_name") if obj is not None else None
        current_name = obj.name if obj is not None else None
        user_renamed = bool(
            stored_original_name and current_name and current_name != stored_original_name
        )
        target_name = current_name if user_renamed else (stored_original_name or orig.rootName)
        if target_name and exp.root.name != target_name:
            exp.root.name = target_name
            dirty = True
            report["restored"].append("name")
    except Exception as exc:
        report["could_not_restore"].append(f"name ({exc})")

    # ---- per-shape alpha property ----------------------------------------
    try:
        pairs = _match_shapes(orig.shapes, exp.shapes)
    except Exception as exc:
        pairs = []
        report["could_not_restore"].append(f"shape matching ({exc})")

    for o_shape, e_shape in pairs:
        try:
            o_sh = o_shape.shader.blockname if o_shape.shader else None
            e_sh = e_shape.shader.blockname if e_shape.shader else None
            if o_sh and e_sh and o_sh != e_sh:
                report["could_not_restore"].append(
                    f"shader block type on {e_shape.name} ({o_sh} in the original, {e_sh} exported)")
        except Exception:
            pass

    alpha_restored = False
    for o_shape, e_shape in pairs:
        try:
            if getattr(o_shape, "has_alpha_property", False) and not getattr(
                e_shape, "has_alpha_property", False
            ):
                e_shape.has_alpha_property = True
                # has_alpha_property's setter only creates the in-memory
                # wrapper -- the block is only actually written to the file
                # by save_alpha_property() (NifFile.save() does not call it
                # for us).
                e_shape.save_alpha_property()
                dirty = True
                alpha_restored = True
        except Exception:
            pass

    if alpha_restored:
        report["restored"].append("alpha property")

    # ---- BSXFlags (root-level NiExtraData block, not a shape property) ---
    try:
        o_bsx = orig.root.get_extra_data(blockname="BSXFlags")
        if o_bsx is not None:
            e_bsx = exp.root.get_extra_data(blockname="BSXFlags")
            if e_bsx is not None:
                if e_bsx.flags != o_bsx.flags:
                    e_bsx.flags = o_bsx.flags
                    dirty = True
                    report["restored"].append("BSXFlags")
            else:
                _pynifly.BSXFlags.New(
                    file=exp, name="BSX", flags=int(o_bsx.flags), parent=exp.root
                )
                dirty = True
                report["restored"].append("BSXFlags")
    except Exception as exc:
        report["could_not_restore"].append(f"BSXFlags ({exc})")

    if dirty:
        try:
            exp.save()
        except Exception as exc:
            report["could_not_restore"].append(f"(failed to save patched NIF: {exc})")

    return report


# Real BSXFlags values verified against real vanilla NIFs via PyNifly this
# session (not the values previously documented/coded in this addon, which
# were wrong): furniture uses Havok(2)+Articulated(128)=130, confirmed
# against ModernDomesticLoungeChair01.nif/WorkshopMilitaryCot01.nif. Vegetation
# uses the same 130, confirmed against BlastedForestBurntTreeUpright01.nif.
# STATIC/ARCHITECTURE also use 130, confirmed against CrateDeathclaw01.nif and
# NCA2x1Wall01.nif/DecoBaseA1x1Wall01.nif respectively. DEBRIS uses 194
# (Havok+Dynamic+Articulated), confirmed against ModCrate.nif. FLORA uses a
# distinct value, 170, confirmed against FloraMutFruit01.nif -- NOT the same
# as VEGETATION's 130, despite both being plant-adjacent categories.
# ANIMATED is deliberately NOT included: real animated-prop files disagree
# with each other (139 on DLC04WW_WindMill01Anim.nif/IndustrialFan01.nif, 11
# on CeilingFan01.nif), so it isn't a flat per-type constant like the others
# and needs real design work (likely tied to the specific animation/controller
# setup) rather than a table entry.
FRESH_BSXFLAGS_BY_MESH_TYPE = {
    "FURNITURE": 130,
    "VEGETATION": 130,
    "STATIC": 130,
    "ARCHITECTURE": 130,
    "DEBRIS": 194,
    "FLORA": 170,
}


# Collision decides BSXFlags for plain statics, as in vanilla: of 543 vanilla
# Landscape/Architecture/SetDressing NIFs (surveyed 2026-11-04), 270 of the
# 324 with collision carry 130 (Havok + Articulated), and 183 of the 219
# without collision carry no BSXFlags at all (TreeSMarshRoots01: collision,
# 130; ForestRoots01 / VineCreeperLarge01: neither).
BSXFLAGS_WITH_COLLISION_DEFAULT = 130
_NO_BSX_WITHOUT_COLLISION = {"STATIC", "ARCHITECTURE", "VEGETATION"}


def patch_fresh_bsxflags(exported_path, mesh_type: str, has_collision=None) -> dict:
    """Write the correct BSXFlags value for *mesh_type* onto a freshly
    exported NIF that has no original reference file to round-trip from
    (see :func:`patch_exported_nif` for that case).

    With *has_collision* given, collision decides it for plain statics: a
    mesh with collision gets its type's value, or 130 when the type has none
    (DEFAULT/AUTO); Static/Architecture/Vegetation without collision get
    none. Flora/Debris/Furniture keep their values either way.

    Never overwrites a BSXFlags block the export already carries (e.g. from
    a prior round-trip patch).
    """
    report = {"restored": [], "could_not_restore": []}
    mt = (mesh_type or "").upper()
    flags = FRESH_BSXFLAGS_BY_MESH_TYPE.get(mt)
    if has_collision is True and flags is None:
        flags = BSXFLAGS_WITH_COLLISION_DEFAULT
    elif has_collision is False and mt in _NO_BSX_WITHOUT_COLLISION:
        flags = None
    if flags is None or _pynifly is None:
        return report

    try:
        exp = _load(exported_path)
        existing = exp.root.get_extra_data(blockname="BSXFlags")
        if existing is not None:
            return report  # don't clobber a value already restored/present
        _pynifly.BSXFlags.New(file=exp, name="BSX", flags=int(flags), parent=exp.root)
        exp.save()
        report["restored"].append(f"BSXFlags={flags}")
    except Exception as exc:
        report["could_not_restore"].append(f"BSXFlags ({exc})")

    return report


# Real, fixed root-node names verified against the vanilla reference
# library, keyed by fo4_mesh_type. Unlike BSXFlags (a per-category
# constant), most mesh types don't have a single "correct" root name -- real
# static props (e.g. CrateDeathclaw01.nif) name their root after the asset
# itself, which isn't something we can derive with confidence (varies per
# file, unclear whether it's functionally load-bearing or purely
# cosmetic/organizational) -- so only WEAPON is included here, since every
# real weapon file checked (10mmPistol, CombatShotgun, GaussRifle,
# Cryolator, Flamer, AssaultRifleProto) uses the exact same literal root
# name "WEAPON" regardless of the specific weapon, a genuine fixed
# convention rather than an asset-specific one.
FRESH_ROOT_NAME_BY_MESH_TYPE = {
    "WEAPON": "WEAPON",
}


def patch_root_name(exported_path, mesh_type: str) -> dict:
    """Rename a freshly exported NIF's root node to the real convention for
    *mesh_type*, when one is known (see :data:`FRESH_ROOT_NAME_BY_MESH_TYPE`).

    PyNifly's own export-time root-naming mechanism (a Blender object tagged
    with a ``pynRoot`` custom property) triggered a hard, low-level DLL
    crash (EXCEPTION_ACCESS_VIOLATION) when exercised directly -- renaming
    the root node AFTER export, via the public NifFile API only (the same
    "open the just-exported file, patch a value, resave" approach already
    used by :func:`patch_fresh_bsxflags`), avoids that code path entirely
    and was verified safe end-to-end.
    """
    report = {"restored": [], "could_not_restore": []}
    real_name = FRESH_ROOT_NAME_BY_MESH_TYPE.get((mesh_type or "").upper())
    if real_name is None or _pynifly is None:
        return report

    try:
        exp = _load(exported_path)
        if exp.root.name == real_name:
            return report  # already correct, nothing to do
        exp.root.name = real_name
        exp.save()
        report["restored"].append(f"root name={real_name}")
    except Exception as exc:
        report["could_not_restore"].append(f"root name ({exc})")

    return report


def _patch_havok_material(filepath, material_name: str, skip_blobs=None) -> tuple:
    """Write the Fallout 4 Havok material for *material_name* into every
    collision shape in *filepath*.

    PyNifly's Havok packer (bhk_autopack.py) has no material parameter: a
    freshly built shape always carries the material from its fixed byte
    template (Plastic, 0x7DFA6E05, whatever was asked for). This raw post-save
    patch puts the real value in two places, matching vanilla:

    * hknpBSMaterialProperties +0x34 (compressed-mesh collision), and
    * the shape's userData at +0x18 for convex, scaled-convex, compound,
      capsule and sphere shapes. This is where vanilla keeps it for the
      convex hulls this add-on writes; before 2026-11-04 only the first
      place was patched, so every convex export stayed Plastic.

    *material_name* may be an FO4 MATT name ("Stone", "MetalHollow") or a
    Skyrim enum name that is also an FO4 material ("STONE", "WOOD"). Names
    that are not FO4 materials are refused rather than written.

    *skip_blobs* (added 2026-12-11): blocks whose raw bytes are in this set are
    left alone -- collision the file already had before the multi-piece export
    added new hulls next to it keeps its own material.

    Returns (patched_count, message).
    """
    if _bau is None:
        return 0, "material patch skipped (PyNifly internals unavailable)"
    material_value = fo4_havok_material_id(material_name)
    if material_value is None:
        return 0, f"material patch skipped ({material_name!r} is not a Fallout 4 material)"

    data = bytearray(open(filepath, "rb").read())
    blocks, _num = _bau._parse_nif_blocks(bytes(data))
    patched = 0
    for b in blocks:
        if "bhk" not in b["type"] and "hkn" not in b["type"].lower():
            continue
        raw_blob = b["blob"]
        if skip_blobs and bytes(raw_blob) in skip_blobs:
            continue
        magic_pos = raw_blob.find(_bau.HAVOK_MAGIC)
        if magic_pos < 0:
            continue
        blob = raw_blob[magic_pos:]
        try:
            hdrs = _bau.parse_section_headers(blob)
        except Exception:
            continue
        if "__classnames__" not in hdrs or "__data__" not in hdrs:
            continue
        cn_start = hdrs["__classnames__"].abs_start
        data_hdr = hdrs["__data__"]
        try:
            objs = _bau.parse_virtual_fixups(blob, data_hdr, cn_start)
        except Exception:
            continue
        for rel_off, cls in objs:
            if cls == "hknpBSMaterialProperties":
                field = 0x34
            elif cls in _HAVOK_SHAPES_WITH_MATERIAL:
                field = 0x18
            else:
                continue
            # b["offset"] = this NIF block's absolute start in the file;
            # magic_pos = packfile start within the block's blob;
            # data_hdr.abs_start + rel_off = the instance's start within
            # the packfile's __data__ section; + field = the material.
            abs_file_off = b["offset"] + magic_pos + data_hdr.abs_start + rel_off + field
            if abs_file_off + 4 > len(data):
                continue
            data[abs_file_off:abs_file_off + 4] = material_value.to_bytes(4, "little")
            patched += 1

    if patched:
        with open(filepath, "wb") as fh:
            fh.write(data)
        real = _FO4_HAVOK_MATERIAL_BY_LOWER.get(str(material_name).replace("_", "").lower()) or material_name
        return patched, f"Havok material set to {real} ({patched} shape(s))"
    return 0, "material patch found no collision shape to patch"


_HULL_MAX_VERTS = 128


def _convex_hull_for_havok(collision_obj, sf):
    """World-space convex hull of *collision_obj* in Havok units, as
    (verts, triangle faces). Capped at _HULL_MAX_VERTS by decimating the
    source first, so the shape stays in the size range vanilla uses."""
    import bmesh
    import bpy

    def hull_of(mesh_data):
        bm = bmesh.new()
        bm.from_mesh(mesh_data)
        bm.transform(collision_obj.matrix_world)
        res = bmesh.ops.convex_hull(bm, input=bm.verts[:])
        # 2026-11-23 (greenhouse dome, 259 hand-made hull pieces): an input that is already a convex
        # hull can list the same element in both geom_interior and geom_unused, and the delete then
        # failed ("found the same (BMVert/BMEdge/BMFace) used multiple times") -- no collision at
        # all. Each element once; with no duplicates the list is unchanged.
        _gone = list(dict.fromkeys(list(res.get("geom_interior", [])) + list(res.get("geom_unused", []))))
        bmesh.ops.delete(bm, geom=_gone, context='VERTS')
        bmesh.ops.triangulate(bm, faces=bm.faces[:])
        bm.verts.index_update()
        out = ([tuple(v.co / sf) for v in bm.verts], [[v.index for v in f.verts] for f in bm.faces])
        bm.free()
        return out

    verts, faces = hull_of(collision_obj.data)
    if len(verts) <= _HULL_MAX_VERTS:
        return verts, faces
    tmp = collision_obj.copy()
    tmp.data = collision_obj.data.copy()
    bpy.context.scene.collection.objects.link(tmp)
    try:
        ratio = 1.0
        for _ in range(6):
            ratio = max(0.005, ratio * _HULL_MAX_VERTS / len(verts) * 0.9)
            mod = tmp.modifiers.new("hull_cap", 'DECIMATE')
            mod.ratio = ratio
            mesh = tmp.evaluated_get(bpy.context.evaluated_depsgraph_get()).to_mesh()
            verts, faces = hull_of(mesh)
            tmp.evaluated_get(bpy.context.evaluated_depsgraph_get()).to_mesh_clear()
            tmp.modifiers.remove(mod)
            if len(verts) <= _HULL_MAX_VERTS:
                break
    finally:
        me = tmp.data
        bpy.data.objects.remove(tmp, do_unlink=True)
        bpy.data.meshes.remove(me)
    return verts, faces


def exact_collision_supported() -> bool:
    """True when PyNifly's packer writes mesh collision with its search tree
    and as many sections as needed (PyNifly 28.1+, 2026-08-16). Older ones
    wrote an empty tree, which crashes Creation Kit."""
    try:
        from io_scene_nifly.pyn import bhk_autopack as _bap
    except Exception:
        return False
    return all(hasattr(_bap, n) for n in ("_split_cm_sections", "_emit_axis4_tree", "_emit_axis5_tree"))


def _wants_exact(collision_obj) -> bool:
    """Made by the Exact Mesh button (fo4_collision_exact) and writable."""
    return bool(collision_obj.get("fo4_collision_exact")) and exact_collision_supported()


def _exact_mesh_for_havok(collision_obj, sf):
    """World-space triangles of *collision_obj* in Havok units, as
    (verts, faces): every triangle kept, only zero-area ones and unused
    points left out. Winding is kept facing outward on mirrored objects."""
    me = collision_obj.data
    mw = collision_obj.matrix_world
    me.calc_loop_triangles()
    co = [mw @ v.co for v in me.vertices]
    flip = mw.determinant() < 0
    remap, verts, faces = {}, [], []
    for t in me.loop_triangles:
        a, b, c = t.vertices
        if (co[b] - co[a]).cross(co[c] - co[a]).length_squared == 0.0:
            continue
        tri = (a, c, b) if flip else (a, b, c)
        for i in tri:
            if i not in remap:
                remap[i] = len(verts)
                verts.append(tuple(co[i] / sf))
        faces.append([remap[i] for i in tri])
    return verts, faces


def _block_layout(data: bytes):
    """(types per block, data offset per block, size per block) of a FO4 NIF."""
    o = data.index(b'\n') + 1
    _ver, _endian, _user, nblocks = struct.unpack_from('<IBII', data, o)
    o += 13
    bsver = struct.unpack_from('<I', data, o)[0]
    o += 4
    for _ in range(4 if bsver >= 103 else 3):
        o += 1 + data[o]
    ntypes = struct.unpack_from('<H', data, o)[0]
    o += 2
    names = []
    for _ in range(ntypes):
        n = struct.unpack_from('<I', data, o)[0]
        names.append(data[o + 4:o + 4 + n].decode('latin1'))
        o += 4 + n
    type_idx = struct.unpack_from(f'<{nblocks}H', data, o)
    o += 2 * nblocks
    sizes = struct.unpack_from(f'<{nblocks}I', data, o)
    o += 4 * nblocks
    nstrings = struct.unpack_from('<I', data, o)[0]
    o += 8
    for _ in range(nstrings):
        o += 4 + struct.unpack_from('<I', data, o)[0]
    o += 4 + 4 * struct.unpack_from('<I', data, o)[0]
    offsets = []
    for s in sizes:
        offsets.append(o)
        o += s
    return [names[i] for i in type_idx], offsets, list(sizes)


def patch_bgsm_emissive_black(exported_path) -> dict:
    """Set Emissive Color to black on every BSLightingShaderProperty that
    names a BGSM/BGEM material (the glow comes from the material file).

    Exports used to copy the BGSM's emittance colour into the NIF, where the
    game's own files had black, and those plants did not show in game until
    the NIF Emissive Color was set back to 0,0,0 (Billy, in game,
    2026-11-11). Black with a BGSM is also a vanilla layout (596 vanilla
    glow-map shapes). Shapes without a material file keep their colour.
    Writes in place, same size; Emissive Multiple is left alone.
    """
    report = {"restored": [], "could_not_restore": []}
    try:
        data = bytearray(open(exported_path, "rb").read())
        types, offsets, _sizes = _block_layout(bytes(data))
        strings = _header_strings(bytes(data))
    except Exception as e:
        report["could_not_restore"].append(f"emissive colour check ({e})")
        return report
    fixed = 0
    for i, t in enumerate(types):
        if t != "BSLightingShaderProperty":
            continue
        so = offsets[i]
        # FO4 BSLightingShaderProperty: u32 shader type, then NiObjectNET
        # (name, extra data list, controller), Shader Flags 1/2, UV offset,
        # UV scale, texture set ref, Emissive Color (3 floats).
        name_idx = struct.unpack_from("<i", data, so + 4)[0]
        name = strings[name_idx] if 0 <= name_idx < len(strings) else ""
        if not name.lower().endswith((".bgsm", ".bgem")):
            continue
        n_extra = struct.unpack_from("<I", data, so + 8)[0]
        eo = so + 12 + 4 * n_extra + 4 + 8 + 8 + 8 + 4
        if struct.unpack_from("<3f", data, eo) != (0.0, 0.0, 0.0):
            struct.pack_into("<3f", data, eo, 0.0, 0.0, 0.0)
            fixed += 1
    if fixed:
        open(exported_path, "wb").write(bytes(data))
        report["restored"].append(
            f"NIF Emissive Color set to black on {fixed} shape(s) that use a material file (the glow comes from the BGSM)")
    return report


def _nif_texture_path(p: str) -> str:
    """A texture path the way vanilla NIF texture sets write it:
    'Textures\\' + backslashes. (BGSMs write 'Landscape/Plants/x_d.dds'.)
    Raw scan of all 1,709 vanilla landscape NIFs: 7,284 paths start with
    'Textures\\', none use forward slashes; 91 have no prefix and are left as
    they are when they already use backslashes (e.g. 'shinybright_e.dds')."""
    if not p:
        return p
    if "/" not in p:
        # Added case 2026-11-25 (Billy: glow slots kept coming out 'Landscape\Plants\X_g.dds'): a BACKSLASH path
        # with a folder but no Textures\ prefix, or with a leading backslash. Full vanilla scan (3,386,658 paths):
        # hand-made meshes write 'textures\...'; folder paths without it occur only in CK-generated PreCombined /
        # SCOL / FaceGen files; a leading backslash occurs 0 times. Bare file names stay untouched as before.
        if "\\" in p:
            q = p.lstrip("\\")
            if q.lower().endswith(".dds") and not q.lower().startswith(("textures\\", "data\\")):
                q = "Textures\\" + q
            return q
        return p
    q = p.replace("/", "\\").lstrip("\\")
    if q.lower().endswith(".dds") and not q.lower().startswith("textures\\"):
        q = "Textures\\" + q
    return q


VANILLA_SHAPE_FLAGS = 14   # SELECTIVE_UPDATE | _TRANSFORMS | _CONTROLLER


def patch_zero_shape_flags(exported_path) -> dict:
    """Give shapes exported with NiAVObject flags 0 the vanilla value 14.

    PyNifly writes a shape's flags only when the Blender object carries
    ``pynNodeFlags`` (an imported mesh); a mesh made in Blender gets 0
    (checked 2026-11-13 with createShapeFromData). Billy found 0 on a new
    tree in NifSkope. No vanilla tree or plant shape has 0: of 817, 511 use
    14 and 304 use 4110 (0x100E). Same flags field offset as the shape
    parser in _patch_wind_shader_flags_bytes; FO4 (BS stream 130) only."""
    report = {"restored": [], "could_not_restore": []}
    try:
        with open(exported_path, "rb") as fh:
            data = fh.read()
        o = data.index(b'\n') + 1
        if struct.unpack_from('<I', data, o + 13)[0] != 130:
            return report
        types, offsets, _sizes = _block_layout(data)
        buf = bytearray(data)
        n = 0
        for t, off in zip(types, offsets):
            if t not in ("BSTriShape", "BSMeshLODTriShape", "BSSubIndexTriShape", "BSDynamicTriShape"):
                continue
            q = off + 8 + 4 * struct.unpack_from('<I', buf, off + 4)[0] + 4
            if struct.unpack_from('<I', buf, q)[0] == 0:
                struct.pack_into('<I', buf, q, VANILLA_SHAPE_FLAGS)
                n += 1
        if n:
            with open(exported_path, "wb") as fh:
                fh.write(bytes(buf))
            report["restored"].append(f"shape flags 0 -> {VANILLA_SHAPE_FLAGS} ({n} shape(s), as vanilla)")
    except Exception as exc:
        report["could_not_restore"].append(f"shape flags ({exc})")
    return report


def _havok_material_fields(blob: bytes):
    """[(class, offset in blob, value)] of every Havok material field (see
    _patch_havok_material for where vanilla keeps it)."""
    mp = blob.find(_bau.HAVOK_MAGIC)
    b = blob[mp:]
    hdrs = _bau.parse_section_headers(b)
    dh = hdrs["__data__"]
    out = []
    for rel, cls in _bau.parse_virtual_fixups(b, dh, hdrs["__classnames__"].abs_start):
        field = 0x34 if cls == "hknpBSMaterialProperties" else 0x18 if cls in _HAVOK_SHAPES_WITH_MATERIAL else None
        if field is not None:
            p = mp + dh.abs_start + rel + field
            out.append((cls, p, struct.unpack_from('<I', blob, p)[0]))
    return out


# ── Convex hulls laid out like Bethesda's ────────────────────────────────────
# PyNifly's packer (bhk_autopack._build_convex_polytope_shape, still so in
# PyNifly 30.2.0) writes the plane array's size as the VERTEX count, while it
# writes one plane per face. A hull from Blender is all triangles, so it has
# about twice as many faces as vertices: GSFungusStock04's trunk hull had 126
# faces and 65 planes, and Havok only knew half of its sides. In game Billy
# was stopped from the front and walked through the tree from the sides and
# back (2026-11-13). All 1,195 vanilla convex hulls (Landscape, Rubble,
# Buildings) follow one layout: vertex count a multiple of 4 (the last vertex
# repeated), plane count = face count rounded up to 4, planes right after the
# vertices, faces right after the planes and stored to that rounded count,
# shape flags 0x0143. _vanilla_convex_polytope_shape writes exactly that and
# replaces PyNifly's builder while this add-on is loaded.
_HULL_FLAGS = 0x0143


def _vanilla_convex_polytope_shape(verts, faces):
    import math
    from io_scene_nifly.pyn import bhk_autopack as _bap
    nv0, nf = len(verts), len(faces)
    assert 0 < nv0 <= 255 and nf > 0, "convex hull: 1-255 vertices"
    pad_v = (-nv0) % 4
    V = list(verts) + [verts[-1]] * pad_v
    w_idx = list(range(nv0)) + [nv0 - 1] * pad_v
    planes = [_bap._face_plane(verts, f) for f in faces]
    npl = (nf + 3) // 4 * 4
    planes += [planes[-1]] * (npl - nf)                  # repeat a real plane: never a false contact
    # per face: smallest half angle to a neighbouring face (byte, pi/2 = 255;
    # matches vanilla exactly on 55% of 1,946 faces, PyNifly writes 0)
    edge_faces = {}
    for k, f in enumerate(faces):
        for j in range(len(f)):
            edge_faces.setdefault(tuple(sorted((f[j], f[(j + 1) % len(f)]))), []).append(k)
    half = []
    for k, f in enumerate(faces):
        best = math.pi / 2
        for j in range(len(f)):
            for o in edge_faces[tuple(sorted((f[j], f[(j + 1) % len(f)])))]:
                if o != k:
                    c = sum(planes[k][i] * planes[o][i] for i in range(3))
                    best = min(best, math.acos(max(-1.0, min(1.0, c))) / 2)
        half.append(int(round(min(255.0, best * 255.0 / (math.pi / 2)))))
    fvi, entries = [], []
    for k, f in enumerate(faces):
        entries.append(struct.pack('<HBB', len(fvi), len(f), half[k]))
        fvi.extend(f)
    entries += [bytes(4)] * (npl - nf)
    nvp = len(V)
    planes_abs = 0x50 + 16 * nvp
    faces_abs = planes_abs + 16 * npl
    fvi_abs = faces_abs + 4 * npl
    hdr = bytearray(_bap._CONVEX_HDR)
    struct.pack_into('<H', hdr, 0x10, _HULL_FLAGS)
    out = bytearray(hdr)
    out += struct.pack('<HH', nvp, 0x20) + bytes(12)
    out += struct.pack('<HHHHHH', npl, planes_abs - 0x40, nf, faces_abs - 0x44, len(fvi), fvi_abs - 0x48) + bytes(4)
    for (x, y, z), wi in zip(V, w_idx):
        out += struct.pack('<fffI', x, y, z, 0x3F000000 | wi)
    for p in planes:
        out += struct.pack('<4f', *p)
    out += b''.join(entries) + bytes(fvi)
    if len(out) % 8:
        out += bytes(8 - len(out) % 8)
    return bytes(out)


_vanilla_convex_polytope_shape._fo4_vanilla = True


def install_vanilla_hull_packer() -> bool:
    """Make PyNifly's Havok packer write convex hulls the vanilla way."""
    try:
        from io_scene_nifly.pyn import bhk_autopack as _bap
    except Exception:
        return False
    if hasattr(_bap, "_build_capsule_shape"):
        # PyNifly 30.4+ writes vanilla-style hulls itself and passes extra arguments, which our builder does not
        # take (every hull went missing from the NIF). An add-on 5.7.2 or older loaded earlier in this Blender
        # session may have put its builder there: give PyNifly its own back (2026-12-22).
        if getattr(_bap._build_convex_polytope_shape, "_fo4_vanilla", False):
            import importlib
            importlib.reload(_bap)
        return True
    if not getattr(_bap._build_convex_polytope_shape, "_fo4_vanilla", False):
        _bap._build_convex_polytope_shape = _vanilla_convex_polytope_shape
    return True


def _hull_counts_bad(blob: bytes) -> bool:
    """True when a packfile holds a convex hull whose plane count is not the
    face count rounded up to 4 (the PyNifly packer fault)."""
    mp = blob.find(_bau.HAVOK_MAGIC)
    b = blob[mp:]
    hdrs = _bau.parse_section_headers(b)
    ds = hdrs["__data__"].abs_start
    for rel, cls in _bau.parse_virtual_fixups(b, hdrs["__data__"], hdrs["__classnames__"].abs_start):
        if cls != "hknpConvexPolytopeShape":
            continue
        s = ds + rel
        nv = struct.unpack_from('<H', b, s + 0x30)[0]
        npl = struct.unpack_from('<H', b, s + 0x40)[0]
        nf = struct.unpack_from('<H', b, s + 0x44)[0]
        if npl != (nf + 3) // 4 * 4 or nv % 4:
            return True
    return False


def patch_empty_switch_nodes(exported_path) -> dict:
    """Remove NiSwitchNodes that have no children (case added 2026-12-11).

    GSFungusVines01.nif carried an empty NiSwitchNode (no children, active
    index 0) from an older export; every re-export kept it. Creation Kit's
    model loader asks a switch node for its active child, reads entry 0 of the
    empty list and crashes (EXCEPTION_ACCESS_VIOLATION reading 0x0 with the
    NiSwitchNode in RDI; CKPE dump 2026-12-11). None of 224,214 vanilla NIFs
    has an empty switch node. It holds nothing, so removing it changes nothing
    in game. Files without one are not touched at all.
    """
    report = {"restored": [], "could_not_restore": []}
    try:
        from . import nif_blocks as _nb
    except Exception:
        try:
            import nif_blocks as _nb
        except Exception as exc:
            report["could_not_restore"].append(f"empty switch node check ({exc})")
            return report
    try:
        data = open(exported_path, "rb").read()
        if b"NiSwitchNode" not in data:
            return report
        n = _nb.Nif(data)
        kill = [i for i, (t, _d) in enumerate(n.blocks) if t == "NiSwitchNode" and not n.node(i)["kids"]]
        if not kill:
            return report
        n.delete(kill)
        with open(exported_path, "wb") as fh:
            fh.write(n.to_bytes())
        report["restored"].append(f"removed {len(kill)} empty switch node(s) (Creation Kit crashes on them)")
    except Exception as exc:
        report["could_not_restore"].append(f"empty switch node check ({exc})")
    return report


def patch_convex_hull_planes(exported_path) -> dict:
    """Rebuild every convex-hull collision that PyNifly's packer wrote with too
    few planes (see _vanilla_convex_polytope_shape). Same points, faces,
    convex radius, body position and Havok material; vanilla hulls are left
    alone. FO4 (BS stream 130), single convex hulls only."""
    report = {"restored": [], "could_not_restore": []}
    if _bau is None or not install_vanilla_hull_packer():
        return report
    try:
        with open(exported_path, "rb") as fh:
            data = fh.read()
        o = data.index(b'\n') + 1
        if struct.unpack_from('<I', data, o + 13)[0] != 130:
            return report
        from io_scene_nifly.pyn.bhk_autopack import pack_shapes
        types, offsets, sizes = _block_layout(data)
        replace = {}
        for i, t in enumerate(types):
            if t != 'bhkPhysicsSystem':
                continue
            pb = data[offsets[i]:offsets[i] + sizes[i]]
            blob = pb[4:4 + struct.unpack_from('<I', pb, 0)[0]]
            try:
                if not _hull_counts_bad(blob):
                    continue
                shapes = _bau.parse_bytes(blob)
            except Exception:
                continue
            if not shapes or any(s.shape_type != 'polytope' for s in shapes):
                report["could_not_restore"].append("convex hull with too few planes inside a compound (left as is)")
                continue
            nb = bytearray(pack_shapes(shapes))
            old_m, new_m = _havok_material_fields(blob), _havok_material_fields(bytes(nb))
            if [c for c, _p, _v in old_m] == [c for c, _p, _v in new_m]:
                for (_c, _p, v), (_c2, pn, _v2) in zip(old_m, new_m):
                    struct.pack_into('<I', nb, pn, v)
            if _hull_counts_bad(bytes(nb)):
                report["could_not_restore"].append("convex hull planes (rebuilt hull still wrong; left as is)")
                continue
            replace[i] = struct.pack('<I', len(nb)) + bytes(nb)
        if not replace:
            return report
        tt = _nif_block_type_table(data)
        size_tab = tt["block_type_index_end"]
        out = bytearray(data[:offsets[0]])
        for i in range(len(types)):
            blk = replace.get(i, data[offsets[i]:offsets[i] + sizes[i]])
            struct.pack_into('<I', out, size_tab + 4 * i, len(blk))
            out += blk
        out += data[offsets[-1] + sizes[-1]:]
        with open(exported_path, "wb") as fh:
            fh.write(bytes(out))
        report["restored"].append(f"collision hull planes rebuilt like vanilla ({len(replace)} hull(s); "
                                  "PyNifly's packer wrote half of them missing)")
    except Exception as exc:
        report["could_not_restore"].append(f"convex hull planes ({exc})")
    return report


def patch_scaled_collision_nodes(exported_path) -> dict:
    """Bake a child node's scale into the convex hull of the collision it
    carries and set the node's scale to 1.

    Billy's GSFungusStock04 (2026-11-13) had its four hulls on nodes scaled
    7.4: right in Blender, but in game he walked through the tree from the
    sides and back. Of 14,604 vanilla collision nodes only one has a scale
    other than 1, and it is a root (TreeElmFreePreWar01Green, 1.2): Bethesda
    never relies on a child node's scale for collision. Baking it gives the
    same shape whether or not the engine would have applied the scale. Convex
    radius and Havok material are kept. FO4 (BS stream 130), convex hulls only."""
    report = {"restored": [], "could_not_restore": []}
    if _bau is None:
        return report
    try:
        with open(exported_path, "rb") as fh:
            data = fh.read()
        o = data.index(b'\n') + 1
        if struct.unpack_from('<I', data, o + 13)[0] != 130:
            return report
        install_vanilla_hull_packer()
        from io_scene_nifly.pyn.bhk_autopack import pack_shapes
        import dataclasses
        types, offsets, sizes = _block_layout(data)
        buf = bytearray(data)
        replace, done = {}, []
        for i, (t, off) in enumerate(zip(types, offsets)):
            if i == 0 or t not in ("NiNode", "BSFadeNode", "BSLeafAnimNode", "BSOrderedNode", "BSMultiBoundNode"):
                continue
            q = off + 8 + 4 * struct.unpack_from('<I', buf, off + 4)[0] + 4 + 4
            sc_pos = q + 12 + 36
            sc = struct.unpack_from('<f', buf, sc_pos)[0]
            coll = struct.unpack_from('<i', buf, sc_pos + 4)[0]
            if abs(sc - 1.0) < 1e-4 or not (0 <= coll < len(types)) or types[coll] != 'bhkNPCollisionObject':
                continue
            phys = struct.unpack_from('<i', buf, offsets[coll] + 6)[0]
            if not (0 <= phys < len(types)) or types[phys] != 'bhkPhysicsSystem':
                continue
            pb = bytes(buf[offsets[phys]:offsets[phys] + sizes[phys]])
            blob = pb[4:4 + struct.unpack_from('<I', pb, 0)[0]]
            shapes = _bau.parse_bytes(blob)
            if not shapes or any(s.shape_type != 'polytope' for s in shapes):
                report["could_not_restore"].append(
                    f"collision on a node scaled {sc:.3f} (not a convex hull; scale left on the node)")
                continue
            # node scale multiplies the body's position as well as its points
            new = [dataclasses.replace(
                s, verts=[tuple(c * sc for c in v) for v in s.verts],
                transform=(dataclasses.replace(s.transform, position=tuple(c * sc for c in s.transform.position))
                           if s.transform is not None else None)) for s in shapes]
            nb = bytearray(pack_shapes(new))
            old_m, new_m = _havok_material_fields(blob), _havok_material_fields(bytes(nb))
            if [c for c, _p, _v in old_m] == [c for c, _p, _v in new_m]:
                for (_c, _p, v), (_c2, pn, _v2) in zip(old_m, new_m):
                    struct.pack_into('<I', nb, pn, v)
            replace[phys] = struct.pack('<I', len(nb)) + bytes(nb)
            struct.pack_into('<f', buf, sc_pos, 1.0)
            done.append(sc)
        if not replace:
            return report
        tt = _nif_block_type_table(bytes(buf))
        size_tab = tt["block_type_index_end"]
        out = bytearray(buf[:offsets[0]])
        for i in range(len(types)):
            blk = replace.get(i, bytes(buf[offsets[i]:offsets[i] + sizes[i]]))
            struct.pack_into('<I', out, size_tab + 4 * i, len(blk))
            out += blk
        out += buf[offsets[-1] + sizes[-1]:]
        with open(exported_path, "wb") as fh:
            fh.write(bytes(out))
        report["restored"].append(
            f"collision node scale baked into the hull ({len(done)} piece(s), scale "
            f"{', '.join(f'{s:.3f}' for s in sorted(set(round(x, 3) for x in done)))} -> 1, as vanilla)")
    except Exception as exc:
        report["could_not_restore"].append(f"scaled collision nodes ({exc})")
    return report


def patch_restore_shared_collision(exported_path, original_path) -> dict:
    """Put back collision that several nodes share in the original NIF, exactly.

    A vanilla building keeps its walls AND its navmesh-cut boxes in ONE physics
    system: the building node uses body 0, each c_NavCut* node body 1, 2, ...
    (ShackMetalPrefabCompleteLg01: 6 bodies, one system). Re-exporting through
    PyNifly splits every NavCut body out into a physics system of its own
    (measured 2026-11-16: 1 system -> 6, on a building that was only imported
    and exported again), and a skin dropped over a building came back with its
    doors blocked. When the original's shared system and the exported one for
    the same node are the same size (the collision was not edited), the
    original bytes go back, every node points at its original body again and
    the split-out copies are removed. Anything that does not match exactly, or
    a block type the editor does not know, leaves the file as it was and says
    why. Only shared systems are touched; ordinary one-node collision is not."""
    report = {"restored": [], "could_not_restore": []}
    try:
        try:
            from . import nif_blocks as _nb
        except ImportError:
            import nif_blocks as _nb
        with open(original_path, "rb") as fh:
            src = _nb.Nif(fh.read())
        with open(exported_path, "rb") as fh:
            dst = _nb.Nif(fh.read())
        if src.bsver != 130 or dst.bsver != 130:
            return report

        def colls(n):
            """node name -> (collision object, physics system, body index)"""
            out = {}
            for i, (t, d) in enumerate(n.blocks):
                if t not in _nb.NODE_TYPES:
                    continue
                c = n.node(i)['coll']
                if c < 0 or n.blocks[c][0] != 'bhkNPCollisionObject':
                    continue
                cd = n.blocks[c][1]
                p = struct.unpack_from('<i', cd, 6)[0]
                if 0 <= p < len(n.blocks) and n.blocks[p][0] == 'bhkPhysicsSystem':
                    out.setdefault(n.name(i), (c, p, struct.unpack_from('<I', cd, 10)[0]))
            return out
        sc, dc = colls(src), colls(dst)
        users = {}
        for name, (_c, p, body) in sc.items():
            users.setdefault(p, []).append((name, body))
        shared = {p: u for p, u in users.items() if len(u) > 1}
        if not shared:
            return report
        kill, restored = set(), []
        for p, u in shared.items():
            names = [nm for nm, _b in u]
            if any(nm not in dc for nm in names):
                report["could_not_restore"].append(
                    "shared collision: a node of the original is missing in the export (" +
                    ", ".join(nm for nm in names if nm not in dc) + "); left as exported")
                continue
            main = [nm for nm, b in u if b == 0]
            if len(main) != 1:
                continue
            m_c, m_p, _ = dc[main[0]]
            if len(dst.blocks[m_p][1]) != len(src.blocks[p][1]):
                report["could_not_restore"].append(
                    f"shared collision of '{main[0]}' was edited (size changed); left as exported")
                continue
            dst.blocks[m_p][1] = bytearray(src.blocks[p][1])
            for nm, body in u:
                c, cp, _b = dc[nm]
                if cp != m_p:
                    kill.add(cp)
                struct.pack_into('<i', dst.blocks[c][1], 6, m_p)
                struct.pack_into('<I', dst.blocks[c][1], 10, body)
            restored.append(f"'{main[0]}' + {len(u) - 1} body(ies)")
        if not restored:
            return report
        # Added 2026-11-16 (ShackMetalPrefabCompleteSm02): two NavCut nodes share one name (both 'c_NavCut01',
        # bodies 1 and 2), and only one survives import/export, so body 2 of the restored system had no node.
        # Each body of a restored system that no node points at gets its original node (and collision object)
        # copied back under the same parent. When every body has its node, as in every earlier case, nothing here
        # runs.
        readded = []
        for p, u in shared.items():
            main = [nm for nm, b in u if b == 0]
            if len(main) != 1 or main[0] not in dc:
                continue
            m_p = dc[main[0]][1]
            if dst.blocks[m_p][1] != src.blocks[p][1]:
                continue
            # every original node on this system: (node, collision object, name, transform, body)
            src_users = []
            for i, (t, d) in enumerate(src.blocks):
                if t not in _nb.NODE_TYPES:
                    continue
                c = src.node(i)['coll']
                if c < 0 or src.blocks[c][0] != 'bhkNPCollisionObject':
                    continue
                cd = src.blocks[c][1]
                if struct.unpack_from('<i', cd, 6)[0] == p:
                    src_users.append((i, c, src.name(i), src.node(i)['xf'], struct.unpack_from('<I', cd, 10)[0]))
            src_names = [s[2] for s in src_users]
            if len(set(src_names)) == len(src_names):
                continue                         # names all different: the restore above wired them already
            # Same name twice: the restore above matched by name only, so a surviving node may hold the other
            # one's body. Match by name AND position, and re-wire each surviving node to its own body.
            used = set()
            for j, (t, d) in enumerate(dst.blocks):
                if t not in _nb.NODE_TYPES:
                    continue
                c = dst.node(j)['coll']
                if c < 0 or dst.blocks[c][0] != 'bhkNPCollisionObject':
                    continue
                if struct.unpack_from('<i', dst.blocks[c][1], 6)[0] != m_p:
                    continue
                hit = [s for s in src_users if s[2] == dst.name(j) and s[3] == dst.node(j)['xf'] and s[4] not in used]
                if hit:
                    struct.pack_into('<I', dst.blocks[c][1], 10, hit[0][4])
                    used.add(hit[0][4])
                else:
                    used.add(struct.unpack_from('<I', dst.blocks[c][1], 10)[0])
            for i, c, _nm, _xf, body in src_users:
                if body in used:
                    continue
                if src.node(i)['kids']:
                    continue                     # only childless nodes (NavCut boxes) are copied
                par = [j for j, (tt, dd) in enumerate(src.blocks) if tt in _nb.NODE_TYPES and i in src.node(j)['kids']]
                if len(par) != 1:
                    continue
                pname = src.name(par[0])
                dpar = [j for j, (tt, dd) in enumerate(dst.blocks) if tt in _nb.NODE_TYPES and dst.name(j) == pname]
                if not dpar and par[0] in src.roots:
                    dpar = [r for r in dst.roots if dst.blocks[r][0] in _nb.NODE_TYPES]
                if len(dpar) != 1:
                    continue
                mp = dst.append_from(src, [i, c])
                ni, ci = mp[i], mp[c]
                f = dst.node(ni); f['coll'] = ci; f['extras'] = []; dst.set_node(ni, f)
                struct.pack_into('<i', dst.blocks[ci][1], 0, ni)
                struct.pack_into('<i', dst.blocks[ci][1], 6, m_p)
                struct.pack_into('<I', dst.blocks[ci][1], 10, body)
                g = dst.node(dpar[0]); g['kids'] = g['kids'] + [ni]; dst.set_node(dpar[0], g)
                used.add(body)
                readded.append(f"'{src.name(i)}' (body {body})")
        if readded:
            restored.append("missing node(s) put back: " + ", ".join(readded))
        # a split-out copy may only go when nothing else uses it
        still = set()
        for i, (t, d) in enumerate(dst.blocks):
            if t == 'bhkNPCollisionObject':
                still.add(struct.unpack_from('<i', d, 6)[0])
        kill = [k for k in kill if k not in still]
        dst.delete(kill)
        with open(exported_path, "wb") as fh:
            fh.write(dst.to_bytes())
        report["restored"].append(
            "original shared collision put back exactly (" + "; ".join(restored) +
            f"; {len(kill)} split-out physics system(s) removed, as in the original)")
    except ValueError as exc:
        report["could_not_restore"].append(f"shared collision not restored, file left as exported ({exc})")
    except Exception as exc:
        report["could_not_restore"].append(f"shared collision not restored ({exc})")
    return report


def patch_texture_set_paths(exported_path) -> dict:
    """Rewrite BGSM-style texture paths in BSShaderTextureSet blocks
    ('Landscape/Plants/X_g.dds') to the NIF form ('Textures\\Landscape\\
    Plants\\X_g.dds'). A plant's glow slot came out BGSM-style next to three
    NIF-style slots (GSFungusStock02A, 2026-11-11). Rebuilds the changed
    blocks and the header's block-size table."""
    report = {"restored": [], "could_not_restore": []}
    try:
        data = open(exported_path, "rb").read()
        types, offsets, sizes = _block_layout(data)
    except Exception as e:
        report["could_not_restore"].append(f"texture path check ({e})")
        return report
    new_blocks = {}
    fixed = 0
    for i, t in enumerate(types):
        if t != "BSShaderTextureSet":
            continue
        q = offsets[i]
        n = struct.unpack_from("<I", data, q)[0]
        q += 4
        out = [struct.pack("<I", n)]
        changed = False
        for _ in range(n):
            ln = struct.unpack_from("<I", data, q)[0]
            s = data[q + 4:q + 4 + ln].decode("latin1")
            q += 4 + ln
            ns = _nif_texture_path(s)
            if ns != s:
                changed = True
                fixed += 1
            b = ns.encode("latin1")
            out.append(struct.pack("<I", len(b)) + b)
        rest = data[q:offsets[i] + sizes[i]]
        if changed:
            new_blocks[i] = b"".join(out) + rest
    if not new_blocks:
        return report
    # header block-size table position (same walk as _block_layout)
    o = data.index(b'\n') + 1
    _ver, _endian, _user, nblocks = struct.unpack_from('<IBII', data, o)
    o += 13
    bsver = struct.unpack_from('<I', data, o)[0]
    o += 4
    for _ in range(4 if bsver >= 103 else 3):
        o += 1 + data[o]
    ntypes = struct.unpack_from('<H', data, o)[0]
    o += 2
    for _ in range(ntypes):
        o += 4 + struct.unpack_from('<I', data, o)[0]
    o += 2 * nblocks
    sizes_pos = o
    head = bytearray(data[:offsets[0]])
    body = []
    for i in range(len(types)):
        blk = new_blocks.get(i, data[offsets[i]:offsets[i] + sizes[i]])
        struct.pack_into('<I', head, sizes_pos + 4 * i, len(blk))
        body.append(blk)
    tail = data[offsets[-1] + sizes[-1]:]
    try:
        open(exported_path, "wb").write(bytes(head) + b"".join(body) + tail)
    except Exception as e:
        report["could_not_restore"].append(f"texture paths (could not write: {e})")
        return report
    report["restored"].append(f"{fixed} texture path(s) written the NIF way (Textures\\..., backslashes)")
    return report


def _texture_roots(exported_path) -> list:
    """Data folders whose real file names can tell the capitals: the export's own, then the open images'."""
    paths = [str(exported_path or "")]
    try:
        import bpy
        paths += [bpy.path.abspath(im.filepath) for im in bpy.data.images if im.filepath]
    except Exception:
        pass
    roots = []
    for p in paths:
        low = p.replace("/", "\\").lower()
        for part in ("\\meshes\\", "\\textures\\"):
            k = low.rfind(part)
            if k > 0 and p[:k] not in roots:
                roots.append(p[:k])
    return roots


def patch_texture_path_capitals(exported_path, roots=None) -> dict:
    """Added case 2026-12-24 (Billy: 'Landscape\\Plants\\DeadShrubGS_d.dds' comes back all lower case). PyNifly
    lower-cases a texture path when it finds the file (find_referenced_file). The game does not care; Billy names
    files the vanilla way. An all-lower-case path takes the spelling of the real file on disk; a path that already
    has capitals, or whose file is not found, is left alone. Same length, so only those bytes change."""
    report = {"restored": [], "could_not_restore": []}
    try:
        data = bytearray(open(exported_path, "rb").read())
        types, offsets, _sizes = _block_layout(bytes(data))
    except Exception as e:
        report["could_not_restore"].append(f"texture path capitals ({e})")
        return report
    if roots is None:
        roots = _texture_roots(exported_path)
    listing = {}

    def names(folder):
        if folder not in listing:
            try:
                listing[folder] = {n.lower(): n for n in os.listdir(folder)}
            except OSError:
                listing[folder] = {}
        return listing[folder]

    def real_spelling(path):
        for root in roots:
            here, out = root, []
            for part in path.split("\\"):
                n = names(here).get(part)
                if n is None:
                    break
                out.append(n)
                here = os.path.join(here, n)
            else:
                got = "\\".join(out)
                if got != path:
                    return got
        return None

    fixed = 0
    for i, t in enumerate(types):
        if t != "BSShaderTextureSet":
            continue
        q = offsets[i]
        n = struct.unpack_from("<I", data, q)[0]
        q += 4
        for _ in range(n):
            ln = struct.unpack_from("<I", data, q)[0]
            s = bytes(data[q + 4:q + 4 + ln]).decode("latin1")
            if s and s == s.lower() and s.startswith("textures\\"):
                got = real_spelling(s)
                try:
                    b = got.encode("latin1") if got else b""
                except UnicodeEncodeError:
                    b = b""
                if len(b) == ln:
                    data[q + 4:q + 4 + ln] = b
                    fixed += 1
            q += 4 + ln
    if not fixed:
        return report
    try:
        open(exported_path, "wb").write(bytes(data))
    except Exception as e:
        report["could_not_restore"].append(f"texture path capitals (could not write: {e})")
        return report
    report["restored"].append(f"capitals kept in {fixed} texture path(s)")
    return report


def _header_strings(data: bytes):
    """The header string table of a FO4 NIF (block names, material paths)."""
    o = data.index(b'\n') + 1
    _ver, _endian, _user, nblocks = struct.unpack_from('<IBII', data, o)
    o += 13
    bsver = struct.unpack_from('<I', data, o)[0]
    o += 4
    for _ in range(4 if bsver >= 103 else 3):
        o += 1 + data[o]
    ntypes = struct.unpack_from('<H', data, o)[0]
    o += 2
    for _ in range(ntypes):
        o += 4 + struct.unpack_from('<I', data, o)[0]
    o += 2 * nblocks + 4 * nblocks
    nstrings = struct.unpack_from('<I', data, o)[0]
    o += 8
    out = []
    for _ in range(nstrings):
        n = struct.unpack_from('<I', data, o)[0]
        out.append(data[o + 4:o + 4 + n].decode('latin1'))
        o += 4 + n
    return out


def _split_loose_collision_parts(objs):
    """Added 2026-12-10 (GSFungusbowl03: one collision object holding three
    separate bowl-shaped pieces, 58/45/25 verts, came out of export as ONE
    convex hull around all three bowls -- an invisible wall that kept the
    player away from the plant). A collision object whose mesh has two or
    more loose parts (each >= 4 verts) is split into temporary objects, one
    per part, so every part becomes its own hull. Objects with one part, and
    sphere collision, pass through untouched (the earlier behaviour).
    Returns (objects to hull, temporary objects to remove afterwards)."""
    import bpy
    out, tmp = [], []
    for o in objs:
        # an exact mesh stays one body: its pieces are not hulled (2026-12-22)
        if o.get('pynCollisionShapeType', 'polytope') == 'sphere' or _wants_exact(o):
            out.append(o)
            continue
        me = o.data
        parent = list(range(len(me.vertices)))

        def find(i):
            while parent[i] != i:
                parent[i] = parent[parent[i]]
                i = parent[i]
            return i
        for e in me.edges:
            a, b = find(e.vertices[0]), find(e.vertices[1])
            if a != b:
                parent[a] = b
        groups = {}
        for i in range(len(me.vertices)):
            groups.setdefault(find(i), []).append(i)
        parts = [g for g in groups.values() if len(g) >= 4]
        if len(parts) < 2:
            out.append(o)
            continue
        for k, part in enumerate(sorted(parts, key=len, reverse=True)):
            idx = {v: n for n, v in enumerate(part)}
            faces = [[idx[v] for v in p.vertices] for p in me.polygons if p.vertices[0] in idx]
            m = bpy.data.meshes.new(f"{o.name}_part{k:02d}")
            m.from_pydata([tuple(me.vertices[v].co) for v in part], [], faces)
            t = bpy.data.objects.new(f"{o.name}_part{k:02d}", m)
            bpy.context.scene.collection.objects.link(t)
            t.matrix_world = o.matrix_world.copy()
            for key in ('pynCollisionShapeType', 'fo4_havok_material'):
                if key in o:
                    t[key] = o[key]
            out.append(t)
            tmp.append(t)
    return out, tmp


def patch_native_collision_multi(exported_path, collision_objs) -> dict:
    """Entry point: splits collision objects that hold several loose pieces
    (see _split_loose_collision_parts), then attaches the pieces. With no
    such object this is exactly the earlier call."""
    objs = [o for o in (collision_objs or []) if o is not None and o.type == 'MESH']
    try:
        parts, tmp = _split_loose_collision_parts(objs)
    except Exception as exc:
        print(f"[FO4Export] loose-part split skipped: {exc}")
        parts, tmp = objs, []
    if not tmp:
        return _patch_native_collision_pieces(exported_path, collision_objs)
    try:
        report = _patch_native_collision_pieces(exported_path, parts, physics_from=objs[0])
        report["restored"].append(
            f"collision object(s) with separate pieces split into {len(parts)} hulls (one per piece)")
        return report
    finally:
        import bpy
        for t in tmp:
            me = t.data
            bpy.data.objects.remove(t, do_unlink=True)
            bpy.data.meshes.remove(me)


def _patch_native_collision_pieces(exported_path, collision_objs, physics_from=None) -> dict:
    """Attach several convex collision pieces, each as its own one-body
    bhkPhysicsSystem on its own bhkNPCollisionObject (piece 0 on the root
    node, piece i on a child NiNode). This is how openings (doorways, cave
    mouths) stay open: each piece is convex, the gaps between pieces are not
    filled.

    One system per piece is the layout vanilla precombined meshes use (up to
    590 one-body systems in one NIF, body_id 0, flags 128 each). A single
    shared N-body system (the HouseKGrndAddonDeckKPostCol02 layout) is NOT
    used: PyNifly's N-body writer (pack_multi_polytope) writes the
    referencedObjects array 16 bytes apart where Havok reads 8, and CK
    asserts "Instance should have already been created"
    (bhknpcollisionobject.cpp line 611) and crashes when such a mesh is
    placed -- seen 2026-11-02 on a 320-piece building. The one-body writer
    is the one CK already loaded on a plant.

    PyNifly writes body_id 0xFFFFFFFF on these collision objects; the binary
    patch below sets body_id 0 and checks each points at its own system.
    """
    objs = [o for o in (collision_objs or []) if o is not None and o.type == 'MESH']
    report = {"restored": [], "could_not_restore": []}
    if not objs:
        return report
    if _pynifly is None:
        report["could_not_restore"].append("Havok collision (PyNifly Python API not available)")
        return report
    # A file whose root already carries collision (a re-exported game mesh
    # keeps its original collision, e.g. GSDirtCliffLarge01: cliff collision
    # on the root + 4 child nodes) used to make both collision patches return
    # without a word, so new pieces made in Blender (the cliff's big plants,
    # 2026-11-11) never reached the file and the player walked through them.
    # New pieces now go on their own child nodes next to the existing ones.
    try:
        _root_has_collision = _load(exported_path).root.collision_object is not None
    except Exception:
        _root_has_collision = False
    if len(objs) <= 1 and not _root_has_collision:
        return patch_native_collision(exported_path, objs[0])
    try:
        from io_scene_nifly.pyn.nifconstants import HAVOC_SCALE_FACTOR, game_collision_sf
        from io_scene_nifly.pyn.nifdefs import PynBufferTypes, TransformBuf
        from io_scene_nifly.pyn.bhk_autounpack import CollisionShape, PhysicsProps
    except Exception as exc:
        report["could_not_restore"].append(f"Havok collision (PyNifly internals unavailable: {exc})")
        return report

    try:
        exp = _load(exported_path)
        keep_root = exp.root.collision_object is not None   # existing collision stays as it is
        _before_bytes = open(exported_path, "rb").read()
        types0, _o0, _s0 = _block_layout(_before_bytes)
        # physics blocks already in the file (kept as they are by the material step below)
        try:
            _existing_phys_blobs = {bytes(b["blob"]) for b in _bau._parse_nif_blocks(_before_bytes)[0]
                                    if b["type"] == 'bhkPhysicsSystem'} if _bau is not None else set()
        except Exception:
            _existing_phys_blobs = set()
        existing_colls = sum(1 for t in types0 if t == 'bhkNPCollisionObject')
        existing_phys = sum(1 for t in types0 if t == 'bhkPhysicsSystem')
        sf = HAVOC_SCALE_FACTOR * game_collision_sf.get(exp.game, 1.0)
        first = physics_from if physics_from is not None else objs[0]
        rb = first.rigid_body
        physics = PhysicsProps(
            is_dynamic=False,
            friction=rb.friction if rb else 0.5,
            restitution=rb.restitution if rb else 0.4,
            linear_damping=rb.linear_damping if rb else 0.1,
            angular_damping=rb.angular_damping if rb else 0.05,
            gravity_factor=first.get('pynPhysGravityFactor', 1.0),
            max_linear_velocity=first.get('pynPhysMaxLinVel', 104.4),
            max_angular_velocity=first.get('pynPhysMaxAngVel', 31.57),
        )
        shapes = []
        n_exact = 0
        for o in objs:
            if _wants_exact(o):
                verts, faces = _exact_mesh_for_havok(o, sf)
                if faces:
                    n_exact += 1
                    shapes.append(CollisionShape(
                        shape_type='compressed_mesh', name=o.name, transform=None, verts=verts,
                        faces=faces, convex_radius=0.0, children=[], physics=physics))
                else:
                    report["could_not_restore"].append(f"collision piece '{o.name}' (no triangles, skipped)")
                continue
            verts, faces = _convex_hull_for_havok(o, sf)
            if len(verts) < 4:
                report["could_not_restore"].append(f"collision piece '{o.name}' (flat or empty, skipped)")
                continue
            shapes.append(CollisionShape(
                shape_type='polytope', name=o.name, transform=None, verts=verts,
                faces=faces, convex_radius=0.0, children=[], physics=physics))
        if not shapes:
            return report
        if len(shapes) == 1 and not keep_root:
            return patch_native_collision(exported_path, objs[0])

        # flags 128: the value on all 1,401 vanilla landscape bhkNPCollisionObjects
        kwargs = {"flags": 128, "collision_type": PynBufferTypes.bhkNPCollisionObjectBufType}
        import inspect
        try:
            has_body_id = "body_id" in inspect.signature(exp.root.add_collision).parameters
        except (TypeError, ValueError):
            has_body_id = False
        coll_kwargs = dict(kwargs, body_id=0) if has_body_id else kwargs
        first_child = 0
        if not keep_root:
            root_coll = exp.root.add_collision(None, **coll_kwargs)
            _pynifly.bhkPhysicsSystem.New(exp, shapes=shapes[:1], parent=root_coll)
            first_child = 1
        existing_names = {n.lower() for n in getattr(exp, "nodes", {})}
        for i in range(first_child, len(shapes)):
            xf = TransformBuf()
            xf.set_identity()
            nm = f"{shapes[i].name}_Collision" if keep_root else f"{exp.root.name}_Collision{i:02d}"
            base, k = nm, 1
            while nm.lower() in existing_names:
                nm = f"{base}{k:02d}"; k += 1
            existing_names.add(nm.lower())
            node = exp.add_node(nm, xf, parent=exp.root)
            coll = node.add_collision(None, **coll_kwargs)
            _pynifly.bhkPhysicsSystem.New(exp, shapes=shapes[i:i + 1], parent=coll)
        exp.save()

        # Each collision object must point at its own one-body system with
        # body_id 0. PyNifly writes the system right after its collision
        # object (as vanilla does); fall back to that if the ref is not set.
        with open(exported_path, "rb") as fh:
            data = bytearray(fh.read())
        types, offsets, _sizes = _block_layout(bytes(data))
        colls = [i for i, t in enumerate(types) if t == 'bhkNPCollisionObject']
        phys = [i for i, t in enumerate(types) if t == 'bhkPhysicsSystem']
        want = (existing_phys + len(shapes)) if keep_root else len(shapes)
        want_c = (existing_colls + len(shapes)) if keep_root else len(shapes)
        if len(phys) != want or len(colls) != want_c:
            report["could_not_restore"].append(
                f"multi-piece collision layout ({len(phys)} physics blocks, {len(colls)} collision objects; "
                f"expected {want} / {want_c})")
            return report
        used = set()
        for ci in colls:
            off = offsets[ci]
            dref = struct.unpack_from('<i', data, off + 6)[0]
            if not (0 <= dref < len(types) and types[dref] == 'bhkPhysicsSystem') and ci + 1 < len(types) \
                    and types[ci + 1] == 'bhkPhysicsSystem':
                dref = ci + 1
            if not (0 <= dref < len(types) and types[dref] == 'bhkPhysicsSystem') or dref in used:
                report["could_not_restore"].append("multi-piece collision (could not link each piece to its own physics system)")
                return report
            used.add(dref)
            struct.pack_into('<H', data, off + 4, 128)     # flags (after target i32)
            struct.pack_into('<i', data, off + 6, dref)    # data ref
            struct.pack_into('<I', data, off + 10, 0)      # body_id
        with open(exported_path, "wb") as fh:
            fh.write(data)
        # Case added 2026-12-11 (GSFungusVines01 / GSFungusbowl03): the one-hull-per-piece path never wrote the
        # Havok material, so every piece kept PyNifly's template value, Plastic (0x7DFA6E05), although the
        # collision was Grass. Same source as the single-hull path (fo4_havok_material, then the PyNifly
        # bhkMaterial), written onto the NEW hulls only; collision the file already had keeps its material.
        material_name = str(first.get("fo4_havok_material", "") or "")
        if not material_name:
            try:
                material_name = first.pyn_collshape.bhkMaterial if hasattr(first, 'pyn_collshape') else ""
            except Exception:
                material_name = ""
        if material_name:
            patched, mat_msg = _patch_havok_material(exported_path, material_name, skip_blobs=_existing_phys_blobs)
            if patched:
                report["restored"].append(f"Havok material ({material_name}) on {patched} new hull(s)")
            else:
                report["could_not_restore"].append(f"Havok material ({mat_msg})")
        report["restored"].append(
            (f"Havok collision ({len(shapes)} convex pieces, one physics system each" if not n_exact else
             f"Havok collision ({n_exact} exact mesh(es), {len(shapes) - n_exact} convex piece(s), one physics system each")
            + (f", added next to the {existing_colls} collision(s) the file already had)" if keep_root else ")"))
    except Exception as exc:
        report["could_not_restore"].append(f"Havok multi-piece collision ({exc})")
    return report


def patch_native_collision(exported_path, collision_obj) -> dict:
    """Attach a real FO4 native-physics Havok collision
    (bhkNPCollisionObject -> bhkPhysicsSystem) to a freshly exported NIF's
    root node, built directly from *collision_obj*'s Blender mesh data.

    Always targets the file's root node rather than the individual visual
    shape -- see the collision-reattachment note in this module's docstring
    for why: attaching to a leaf shape silently fails to persist, while
    attaching to the (NiNode) root works and matches real FO4 file layout.

    Skips (no-op) if the export already carries a root-level collision (e.g.
    a round-tripped original already restored one) so this never clobbers an
    existing block. Uses ``collision_obj['pynCollisionShapeType']``
    ('polytope' / 'compressed_mesh' / 'sphere', set by
    MeshHelpers.add_collision_mesh / collision_from_lod_mesh) to choose the
    Havok shape kind; defaults to 'polytope' (convex hull) if unset.
    """
    report = {"restored": [], "could_not_restore": []}
    if _pynifly is None or collision_obj is None:
        return report

    try:
        from io_scene_nifly.pyn.nifconstants import HAVOC_SCALE_FACTOR, game_collision_sf
        from io_scene_nifly.pyn.nifdefs import PynBufferTypes
        from io_scene_nifly.pyn.bhk_autounpack import CollisionShape, PhysicsProps
    except Exception as exc:
        report["could_not_restore"].append(f"Havok collision (PyNifly internals unavailable: {exc})")
        return report

    try:
        exp = _load(exported_path)
        if exp.root.collision_object is not None:
            return report  # already has one -- don't clobber

        sf = HAVOC_SCALE_FACTOR * game_collision_sf.get(exp.game, 1.0)
        shape_type = collision_obj.get('pynCollisionShapeType', 'polytope')
        if shape_type not in ('polytope', 'compressed_mesh', 'sphere'):
            shape_type = 'polytope'

        rb = collision_obj.rigid_body
        physics = PhysicsProps(
            is_dynamic=False,
            friction=rb.friction if rb else 0.5,
            restitution=rb.restitution if rb else 0.4,
            linear_damping=rb.linear_damping if rb else 0.1,
            angular_damping=rb.angular_damping if rb else 0.05,
            gravity_factor=collision_obj.get('pynPhysGravityFactor', 1.0),
            max_linear_velocity=collision_obj.get('pynPhysMaxLinVel', 104.4),
            max_angular_velocity=collision_obj.get('pynPhysMaxAngVel', 31.57),
        )

        world_mat = collision_obj.matrix_world
        if shape_type == 'sphere':
            import mathutils
            radius = max(collision_obj.dimensions) / 2.0 / sf
            verts_ws = [world_mat @ v.co for v in collision_obj.data.vertices]
            centroid = sum(verts_ws, mathutils.Vector()) / max(len(verts_ws), 1) / sf
            from io_scene_nifly.pyn.bhk_autounpack import BodyTransform
            shape = CollisionShape(
                shape_type='sphere', name=collision_obj.name,
                transform=BodyTransform(position=tuple(centroid),
                                         rotation=((1, 0, 0), (0, 1, 0), (0, 0, 1))),
                verts=[], faces=[], convex_radius=0.0, children=[],
                sphere_radius=radius, physics=physics,
            )
        else:
            if shape_type == 'compressed_mesh' and _wants_exact(collision_obj):
                verts, faces = _exact_mesh_for_havok(collision_obj, sf)
                if not faces:
                    report["could_not_restore"].append("Havok collision (exact mesh has no triangles)")
                    return report
                report["restored"].append(f"exact-mesh collision, {len(faces)} triangles")
            elif shape_type == 'compressed_mesh':
                # PyNifly (v27 and v28 alike) writes hknpCompressedMeshShape
                # with an empty search tree: 0 tree nodes and an empty
                # triangle bitfield. All 167,285 vanilla compressed-mesh
                # collisions have both filled, and Creation Kit crashes in
                # the Havok loader on the empty ones (write to address 0x18
                # in hknpPhysicsSystemData loading; GSFungusSpore11.nif,
                # 2026-11-02). Write a real convex hull instead -- the shape
                # most vanilla plants use (hknpConvexPolytopeShape).
                verts, faces = _convex_hull_for_havok(collision_obj, sf)
                shape_type = 'polytope'
                report["restored"].append(
                    "exact-mesh collision written as a convex hull "
                    "(made without the Exact Mesh button, or PyNifly older than 28.1)")
            else:
                verts = [tuple(world_mat @ v.co / sf) for v in collision_obj.data.vertices]
                faces = [list(p.vertices) for p in collision_obj.data.polygons]
            radius = 0.0
            if rb and rb.use_margin:
                radius = rb.collision_margin / sf
            else:
                radius = collision_obj.get('pynCollisionRadius', 0.0) / sf
            shape = CollisionShape(
                shape_type=shape_type, name=collision_obj.name,
                transform=None, verts=verts, faces=faces,
                convex_radius=radius, children=[], physics=physics,
            )

        # PyNifly v28 added a required `body_id` param for
        # bhkNPCollisionObjectBufType: it indexes the body's position within
        # the bhkPhysicsSystem's packed body array (built just below from
        # `shapes=[shape]`, a single-body list, so index 0 is always
        # correct here). Leaving it unset defaults to a sentinel that the
        # game engine dereferences as a bad index in
        # bhkNPCollisionObject::CreateInstance and CRASHES on load -- this
        # is not just a PyNifly-side issue, it produces a broken NIF.
        # inspect the live signature rather than hard-coding a version
        # check so this keeps working whether the installed PyNifly is the
        # older (no body_id) or newer (requires it) build.
        import inspect
        # flags 128: the value on all 1,401 vanilla landscape bhkNPCollisionObjects
        add_collision_kwargs = {"flags": 128, "collision_type": PynBufferTypes.bhkNPCollisionObjectBufType}
        has_body_id = False
        try:
            if "body_id" in inspect.signature(exp.root.add_collision).parameters:
                add_collision_kwargs["body_id"] = 0
                has_body_id = True
        except (TypeError, ValueError):
            pass
        coll_node = exp.root.add_collision(None, **add_collision_kwargs)
        _pynifly.bhkPhysicsSystem.New(exp, shapes=[shape], parent=coll_node)
        exp.save()
        if not has_body_id:
            # Older PyNifly (27, shipped with Blender 5.2 here) has no body_id
            # parameter and leaves 0xFFFFFFFF in the collision object. The game
            # crashed on exactly that (hknpWorld::forceBodyPairCollisions, an
            # ash-pile NIF, 2026-11-27). One body per system -> index 0, as on
            # every vanilla single-body collision. Same byte patch as the
            # multi-piece path; only touches 0xFFFFFFFF, never a real index.
            with open(exported_path, "rb") as fh:
                data = bytearray(fh.read())
            types, offsets, _sizes = _block_layout(bytes(data))
            fixed = 0
            for ci, t in enumerate(types):
                if t == 'bhkNPCollisionObject' and struct.unpack_from('<I', data, offsets[ci] + 10)[0] == 0xFFFFFFFF:
                    struct.pack_into('<I', data, offsets[ci] + 10, 0)
                    fixed += 1
            if fixed:
                with open(exported_path, "wb") as fh:
                    fh.write(data)
        report["restored"].append(f"Havok collision ({shape_type})")

        # bhkPhysicsSystem.New() above has no material parameter at all (see
        # _patch_havok_material's docstring) -- every freshly-built shape
        # gets the same fixed template regardless of collision type. Patch
        # the real value in afterward, sourced from the same
        # pyn_collshape.bhkMaterial property MeshHelpers.add_*collision*()
        # already sets on collision_obj for PyNifly's own native-export path.
        material_name = str(collision_obj.get("fo4_havok_material", "") or "")
        if not material_name:
            try:
                material_name = collision_obj.pyn_collshape.bhkMaterial if hasattr(
                    collision_obj, 'pyn_collshape') else ""
            except Exception:
                material_name = ""
        if material_name:
            patched, mat_msg = _patch_havok_material(exported_path, material_name)
            if patched:
                report["restored"].append(f"Havok material ({material_name})")
            else:
                report["could_not_restore"].append(f"Havok material ({mat_msg})")
    except Exception as exc:
        report["could_not_restore"].append(f"Havok collision ({exc})")

    return report



def _nif_block_type_table(data: bytes):
    """Parse just enough of the BSStreamHeader to locate the block-type
    string table and the per-block type-index array, without needing
    PyNifly at all -- a raw binary read, same spirit as
    _patch_havok_material's direct byte patching.

    Layout (empirically verified against FO4 NIF version 20.2.0.7 /
    BSVersion 130 exports, the only version this addon produces): header
    string line -> version(4) + endian(1) + user version(4) -> num_blocks
    (4) -> bsversion(4) -> four 1-byte-length-prefixed strings (Author /
    ProcessScript / ExportScript / a 4th empty field) -> num_block_types
    (2) -> block_types[] (each a 4-byte-length-prefixed ASCII string) ->
    block_type_index[] (num_blocks * 2 bytes, one u16 per block).

    Returns a dict with everything patch_root_to_leafanim_bytes() and
    _root_block_type() need: numblocks, block_types (list[bytes]),
    block_type_index (list[int]), and the byte offsets bracketing the
    block-types table and the block-type-index array so a patch can splice
    in a replacement without touching anything else in the file.
    """
    nl = data.index(b'\n')
    off = nl + 1 + 4 + 1 + 4  # version, endian, user version
    numblocks = struct.unpack_from('<I', data, off)[0]
    off += 4

    off2 = off + 4  # skip bsversion
    for _ in range(4):
        ln = data[off2]
        off2 += 1 + ln
    num_block_types_pos = off2
    num_block_types = struct.unpack_from('<H', data, off2)[0]
    off2 += 2
    block_types_start = off2
    block_types = []
    for _ in range(num_block_types):
        ln = struct.unpack_from('<I', data, off2)[0]
        off2 += 4
        s = data[off2:off2 + ln]
        off2 += ln
        block_types.append(s)
    block_types_end = off2

    block_type_index = list(struct.unpack_from('<%dH' % numblocks, data, off2))
    block_type_index_start = off2
    block_type_index_end = off2 + 2 * numblocks

    return {
        "numblocks": numblocks,
        "num_block_types": num_block_types,
        "num_block_types_pos": num_block_types_pos,
        "block_types": block_types,
        "block_types_start": block_types_start,
        "block_types_end": block_types_end,
        "block_type_index": block_type_index,
        "block_type_index_start": block_type_index_start,
        "block_type_index_end": block_type_index_end,
    }


def _root_block_type(data: bytes):
    """Return the root (block 0) block-type name as bytes (e.g.
    ``b'NiNode'``, ``b'BSLeafAnimNode'``), or ``None`` if the file is empty
    or malformed."""
    try:
        table = _nif_block_type_table(data)
        if table["numblocks"] < 1:
            return None
        return table["block_types"][table["block_type_index"][0]]
    except Exception:
        return None


def _patch_root_to_leafanim_bytes(data: bytes) -> bytes:
    """Rewrite *data*'s block-type table so the root (block 0) is typed as
    ``BSLeafAnimNode`` instead of ``NiNode``.

    Safe because PyNifly's own Python object model defines
    ``BSLeafAnimNode`` (and ``BSFadeNode``) as pure aliases of ``NiNode`` --
    ``class BSLeafAnimNode(NiNode): pass``, identical NiNodeBufType, no
    extra fields -- so the distinction lives ONLY in this block-type name
    string, never in any field data. Reusing an existing ``BSLeafAnimNode``
    table entry if the file already has one, otherwise appending a new
    table entry, exactly mirrors how NifSkope/the game itself resolve a
    block's type: by index into this table. Every other byte of block data
    is left untouched.

    Raises ValueError if block 0 isn't actually typed NiNode (so callers
    don't silently mis-patch an unexpected file shape).
    """
    table = _nif_block_type_table(data)
    block_types = table["block_types"]
    block_type_index = list(table["block_type_index"])

    if b'NiNode' not in block_types:
        raise ValueError("no NiNode entry in block-type table")
    if block_type_index[0] != block_types.index(b'NiNode'):
        raise ValueError("root (block 0) isn't typed NiNode -- refusing to patch")

    if b'BSLeafAnimNode' in block_types:
        new_index = block_types.index(b'BSLeafAnimNode')
        new_block_types_bytes = data[table["block_types_start"]:table["block_types_end"]]
        new_num_block_types = table["num_block_types"]
    else:
        new_index = table["num_block_types"]
        new_block_types_bytes = (
            data[table["block_types_start"]:table["block_types_end"]]
            + struct.pack('<I', len(b'BSLeafAnimNode'))
            + b'BSLeafAnimNode'
        )
        new_num_block_types = table["num_block_types"] + 1

    block_type_index[0] = new_index

    return (
        data[:table["num_block_types_pos"]]
        + struct.pack('<H', new_num_block_types)
        + new_block_types_bytes
        + struct.pack('<%dH' % table["numblocks"], *block_type_index)
        + data[table["block_type_index_end"]:]
    )


def patch_wind_root_node(exported_path, obj=None, original_path=None,
                         wind_shader_names=None) -> dict:
    """Reconstruct the ``BSLeafAnimNode`` root wrapper on a freshly exported
    wind-foliage NIF, when PyNifly's export dropped it in favor of a plain
    ``NiNode``.

    Root cause: PyNifly's public add_block()/NifFile API has no way to
    create or relabel a block as BSLeafAnimNode distinctly from NiNode --
    confirmed via source inspection (both are defined as pure NiNode
    aliases in pynifly.py) and via the raw NiflyDLL.dll CDLL (no header/
    block-type manipulation function exposed at all). So every PyNifly
    export of a wind-animated mesh writes a plain NiNode root, even though
    every real FO4 wind-foliage file (vanilla and this mod's own originals)
    uses a BSLeafAnimNode root paired with the Vertex_Colors|Tree_Anim
    shader flags. (PyNifly writes those flags only when the imported material
    already had them -- a plant given wind in Blender kept Vertex_Alpha on and
    Tree_Anim off, so this patch now sets them too; see
    _patch_wind_shader_flags_bytes.) Verified via side-by-side
    reference comparison (Cedar01.nif, TreeMaplePreWar02.nif, and the
    original unpatched DeadShrubGS02.nif all use BSLeafAnimNode roots) that
    those flags are legitimate for wind foliage -- the missing root type is
    the actual defect, not the flags. Verified safe end-to-end: the patched
    root loads correctly through PyNifly's own NifFile parser (root class
    reports as BSLeafAnimNode) and through the real Blender import operator.

    This is a raw post-export binary patch (see _patch_root_to_leafanim_bytes)
    because there is no PyNifly API path to it; it does not require PyNifly
    to be installed at all.

    Only applies when there's real evidence this object is wind-animated
    foliage that should get the BSLeafAnimNode treatment, to avoid
    mistyping an unrelated NiNode-rooted asset:
      - the object still carries (or carried, before the pynifly-skinning
        cleanup) a "Wind" vertex group, i.e. AnimationHelpers.apply_wind_
        animation's procedural wind pipeline was used on it, or
      - *original_path* is a real source NIF whose own root is already
        BSLeafAnimNode (a round-trip case -- restore what the original had).

    Returns ``{"restored": [...], "could_not_restore": [...]}``, following
    this module's convention. An object with neither signal returns both
    lists empty (not applicable, not a failure).
    """
    report = {"restored": [], "could_not_restore": []}

    has_wind_group = False
    try:
        has_wind_group = bool(obj is not None and obj.vertex_groups.get("Wind"))
    except Exception:
        has_wind_group = False

    original_is_leafanim = False
    if original_path and os.path.isfile(original_path):
        try:
            with open(original_path, "rb") as fh:
                orig_data = fh.read()
            original_is_leafanim = _root_block_type(orig_data) == b'BSLeafAnimNode'
        except Exception:
            original_is_leafanim = False

    try:
        from .animation_helpers import AnimationHelpers as _AH
        wind_on = _AH.wind_enabled(obj) if obj is not None else False
        no_wind = bool(obj is not None and obj.get("fo4_no_wind"))
    except Exception:
        wind_on, no_wind = has_wind_group, False
    # A Wind group alone is not enough: without a tree material the root would
    # say "wind" while the shader does not. Marked no-wind never gets it.
    if no_wind or not (wind_on or original_is_leafanim):
        return report

    if not exported_path or not os.path.isfile(exported_path):
        return report

    try:
        with open(exported_path, "rb") as fh:
            original = data = fh.read()
    except Exception as exc:
        report["could_not_restore"].append(f"wind foliage ({exc})")
        return report

    # Shader flags first: they matter even when the root is already right.
    try:
        data, n_flags = _patch_wind_shader_flags_bytes(data, wind_shader_names)
        if n_flags:
            report["restored"].append(
                f"shader flags -> Tree_Anim on, Vertex_Alpha off ({n_flags} shader(s))")
    except Exception as exc:
        report["could_not_restore"].append(f"wind shader flags ({exc})")

    try:
        current_root_type = _root_block_type(data)
        if current_root_type == b'NiNode':
            data = _patch_root_to_leafanim_bytes(data)
            report["restored"].append("root node -> BSLeafAnimNode (wind foliage)")
        elif current_root_type != b'BSLeafAnimNode':
            report["could_not_restore"].append(
                f"BSLeafAnimNode root (unexpected root type {current_root_type!r})"
            )
    except Exception as exc:
        report["could_not_restore"].append(f"BSLeafAnimNode root ({exc})")

    if data != original:
        try:
            with open(exported_path, "wb") as fh:
                fh.write(data)
        except Exception as exc:
            report["restored"] = []
            report["could_not_restore"].append(f"wind foliage (could not write: {exc})")

    return report


SLSF1_VERTEX_ALPHA = 1 << 3
SLSF2_TREE_ANIM = 1 << 29


def _norm_mat_name(name: str) -> str:
    """BGSM path for comparing: lower case, backslashes, no Materials\\
    prefix, and X_Wind.bgsm counted as X.bgsm (the wind copy of a material,
    see bgsm_helpers.ensure_wind_material, is the same material)."""
    n = (name or "").replace("/", "\\").lower().strip()
    n = n[len("materials\\"):] if n.startswith("materials\\") else n
    for ext in (".bgsm", ".bgem"):
        if n.endswith("_wind" + ext):
            n = n[:-len("_wind" + ext)] + ext
    return n


def _patch_wind_shader_flags_bytes(data: bytes, wind_shader_names=None):
    """Wind-foliage shader flags the way vanilla writes them: Tree_Anim on
    (vertex alpha = sway) and Vertex_Alpha off (vertex alpha != transparency).

    Measured on the unpacked game, 2026-11-09: of the shaders in the 349
    vanilla NIFs with a BSLeafAnimNode root, 989 are Tree_Anim on +
    Vertex_Alpha off (KelpAnim01, Seaweed01_Tree...), 33 both on, 36
    Vertex_Alpha only, 397 neither. PyNifly writes whatever flags the
    imported material carried, so a plant that had no wind before kept
    Vertex_Alpha on and Tree_Anim off: viewers (NifSkope) then cut away every
    pixel whose sway alpha is under the alpha-test threshold -- the bottom of
    the plant (GSFungusSpore12: 5,940 of 6,513 vertices). Billy confirmed in
    NifSkope that switching Tree on shows the whole plant.

    *wind_shader_names*: when given, only shaders whose material (BGSM path)
    is in it get Tree_Anim; every other shader keeps the flags PyNifly wrote.
    A plant made of a custom wind mesh plus the original game stock
    (GSFungusStock02, 2026-11-11) got Tree_Anim on the stock too, whose
    vertex alpha is 1.0 everywhere and whose BGSM has Tree off; vanilla
    BSLeafAnimNode NIFs leave non-swaying parts without it (397 shaders).

    Returns ``(new_bytes, number_of_shaders_changed)``. FO4 (BS stream 130)
    only; other versions are returned unchanged.
    """
    wanted = None
    if wind_shader_names:
        wanted = {_norm_mat_name(n) for n in wind_shader_names if n}
        strings = _header_strings(data)
    o = data.index(b'\n') + 1
    if struct.unpack_from('<I', data, o + 13)[0] != 130:
        return data, 0
    types, offsets, _sizes = _block_layout(data)
    buf = bytearray(data)
    changed = 0
    # Tree_Anim makes the shader read the wind from the vertex colours. In
    # all 215,073 vanilla NIFs, 114,363 shapes have Tree_Anim and every one
    # has vertex colours; a shape with Tree_Anim but no vertex colours
    # (GS_BushM01.nif re-exported from a wind-rooted original, 2026-11-10)
    # froze the game a few seconds after loading a save near it. So
    # Tree_Anim goes only on shaders whose shapes carry vertex colours, and
    # is cleared on the others.
    no_vc_shaders = set()
    for t, off in zip(types, offsets):
        if t not in ("BSTriShape", "BSMeshLODTriShape", "BSSubIndexTriShape", "BSDynamicTriShape"):
            continue
        try:
            q = off
            n_extra = struct.unpack_from('<I', buf, q + 4)[0]
            q += 8 + 4 * n_extra + 4 + 4 + 52 + 4 + 16     # NiAVObject + bounding sphere
            _skin, shader, _alpha = struct.unpack_from('<iii', buf, q)
            vdesc = struct.unpack_from('<Q', buf, q + 12)[0]
            if not (((vdesc >> 44) & 0xFFF) & 0x20):
                no_vc_shaders.add(shader)
        except struct.error:
            pass
    for idx, (t, off) in enumerate(zip(types, offsets)):
        if t != "BSLightingShaderProperty":
            continue
        if idx in no_vc_shaders:
            q = off + 4
            n_extra = struct.unpack_from('<I', buf, q + 4)[0]
            q += 8 + 4 * n_extra + 4
            f1, f2 = struct.unpack_from('<II', buf, q)
            if f2 & SLSF2_TREE_ANIM:
                struct.pack_into('<II', buf, q, f1, f2 & ~SLSF2_TREE_ANIM)
                changed += 1
            continue
        if wanted is not None:
            _ni = struct.unpack_from('<i', buf, off + 4)[0]
            _nm = strings[_ni] if 0 <= _ni < len(strings) else ""
            if _norm_mat_name(_nm) not in wanted:
                continue
        q = off + 4                                   # shader type
        n_extra = struct.unpack_from('<I', buf, q + 4)[0]
        q += 8 + 4 * n_extra + 4                      # name, extra data, controller
        f1, f2 = struct.unpack_from('<II', buf, q)
        nf1, nf2 = f1 & ~SLSF1_VERTEX_ALPHA, f2 | SLSF2_TREE_ANIM
        if (nf1, nf2) != (f1, f2):
            struct.pack_into('<II', buf, q, nf1, nf2)
            changed += 1
    return bytes(buf), changed


def summarize(report: dict) -> str:
    """One-line human-readable summary for a report dict from
    :func:`patch_exported_nif`, suitable for appending to an export success
    message."""
    parts = []
    if report.get("restored"):
        parts.append("restored: " + ", ".join(report["restored"]))
    if report.get("could_not_restore"):
        parts.append("could not restore: " + ", ".join(report["could_not_restore"]))
    return "; ".join(parts)
