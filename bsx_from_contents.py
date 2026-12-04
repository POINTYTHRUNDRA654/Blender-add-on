"""
bsx_from_contents.py
====================
Added 2026-12-01 (Billy, after GSFungus06: "make sure the add-on adds the BSX flags automatically if they are not
there or don't have everything they're supposed to have").

Last export step: makes the root BSXFlags carry every bit that the file's OWN CONTENTS call for, the way vanilla does.
Only bits that vanilla ties to something inside the NIF are derived (catalog of 224,214 vanilla NIFs scanned
2026-12-01 with the bsx_catalog.py survey; kept outside the add-on):

  bit 1  Havok (2)        collision present: set in 100% of 85,834 vanilla files with collision.
                          A file with collision but no BSXFlags at all gets 130 (Havok + Articulated), the vanilla
                          value for authored statics with collision (13,737 files; 2 is only precombined meshes).
  bit 5  EditorMarker (32) a node or shape named ...EditorMarker...: set in 100% of 3,909 vanilla files with one,
                          0% of the 84,055 without. (65 vanilla wind plants carry 32 because of exactly that.)
  bit 0  Animated (1)     a NiControllerManager (the block that plays animation sequences): set in 96.1% of the
                          1,623 vanilla files with one. Looser triggers were measured and NOT used: any controller
                          or particles would wrongly add the bit to 1,073 vanilla files (68.5%), particles alone to
                          182 (75.5%) -- mostly actor face bones / skeletons / creature parts.
                          Not applied under Meshes\\Actors: with this rule, 63 of the 65 vanilla files it would still
                          change are actor parts (Bloatfly 512, robot parts 74/202 have a manager but no Animated bit).
  Whole-vanilla dry run of the final rules (E:\\Tools\\AddonRegression\\bsx_vanilla_dryrun.py): 6 of 224,222
  vanilla NIFs would change (4 first-person effect files with a manager but no BSXFlags, 2 markers whose node is
  named ...EditorMarker but carry none); every other vanilla file passes untouched.

Rules (a NEW case; patch_fresh_bsxflags, the round-trip restore and merged_structure_fix are not changed):
  * bits are only ADDED, never removed: a value someone chose (Dynamic, Complex, ExternalEmit ...) stays.
  * no BSXFlags and nothing in the file calls for one -> left without, as vanilla: 86 of 152 vanilla wind plants
    without collision and 131,522 statics without collision have none (e.g. GSFungus06, 2026-12-01).
  * a file whose root is not a node, or that cannot be read, is left alone (report says why).
  * a file that needs nothing is not rewritten at all (byte for byte).
"""
import struct

try:
    from .nif_blocks import Nif, NODE_TYPES
except ImportError:  # standalone use (tests, scripts)
    from nif_blocks import Nif, NODE_TYPES

ANIMATED, HAVOK, EDITOR_MARKER = 1, 2, 32
COLLISION_BSX = 130
COLLISION_TYPES = {"bhkNPCollisionObject", "bhkCollisionObject"}
BIT_NAMES = {ANIMATED: "Animated", HAVOK: "Havok", EDITOR_MARKER: "EditorMarker", 128: "Articulated"}


def _bit_text(v):
    return " + ".join(f"{BIT_NAMES.get(1 << i, 'bit' + str(i))}" for i in range(32) if v >> i & 1) or "none"


def _is_actor_path(path):
    p = (path or "").replace("/", "\\").lower()
    return "\\meshes\\actors\\" in p or p.startswith("actors\\")


def required_bits(nif, path=""):
    """(bits the contents call for, list of reasons) for a parsed Nif."""
    types = [t for t, _ in nif.blocks]
    need, why = 0, []
    if any(t in COLLISION_TYPES for t in types):
        need |= HAVOK; why.append("collision")
    if "NiControllerManager" in types and not _is_actor_path(path):
        need |= ANIMATED; why.append("animation (NiControllerManager)")
    strings = nif.strings()
    for t, d in nif.blocks:
        if t in NODE_TYPES or t in ("BSTriShape", "BSMeshLODTriShape", "BSSubIndexTriShape", "BSDynamicTriShape"):
            k = struct.unpack_from("<i", d, 0)[0]
            if 0 <= k < len(strings) and "editormarker" in strings[k].lower():
                need |= EDITOR_MARKER; why.append(f"editor marker '{strings[k]}'"); break
    return need, why


def fix_bsx_from_contents(path: str, dry_run: bool = False) -> dict:
    """Give the root BSXFlags every bit the file's contents call for (see module doc). In place unless dry_run."""
    report = {"changed": [], "warnings": []}
    try:
        nif = Nif(open(path, "rb").read())
    except Exception as exc:
        report["warnings"].append(f"BSX check: could not read the file ({exc})")
        return report
    if not nif.roots or nif.blocks[nif.roots[0]][0] not in NODE_TYPES:
        return report
    root = nif.roots[0]
    need, why = required_bits(nif, path)
    rf = nif.node(root)
    bsx = [e for e in rf["extras"] if 0 <= e < len(nif.blocks) and nif.blocks[e][0] == "BSXFlags"]
    if bsx:
        old = struct.unpack_from("<I", nif.blocks[bsx[0]][1], 4)[0]
        new = old | need
        if need & HAVOK and not old & HAVOK:
            new |= COLLISION_BSX
        if new == old:
            return report
        struct.pack_into("<I", nif.blocks[bsx[0]][1], 4, new)
        report["changed"].append(f"BSXFlags {old} -> {new} ({_bit_text(new & ~old)} added: {', '.join(why)})")
    else:
        if not need:
            return report
        new = need | (COLLISION_BSX if need & HAVOK else 0)
        name = nif.add_string("BSX")
        nif.blocks.append(["BSXFlags", bytearray(struct.pack("<iI", name, new))])
        if "BSXFlags" not in nif.types:
            nif.types.append("BSXFlags")
        rf = nif.node(root)
        rf["extras"] = rf["extras"] + [len(nif.blocks) - 1]
        nif.set_node(root, rf)
        report["changed"].append(f"BSXFlags added = {new} ({_bit_text(new)}; {', '.join(why)})")
    if not dry_run:
        open(path, "wb").write(nif.to_bytes())
    return report
