"""Realism Lab on FO4 / PyNifly materials (Claude 2026-12-16, Billy: "Apply Surface Breakup ... nothing changed",
same for Contact Pass).

New case, chosen by a clear check: the material has NO Principled BSDF but has a PyNifly FO4 shader node with a
'Diffuse' input fed by an image texture (that is how every NIF import looks). The Principled code paths in
advanced_realism_helpers.py stay exactly as they were.

Why a bake: Fallout 4 never sees Blender shader nodes. Only the texture files reach the game, so the effect is
baked (Cycles, EMIT) into a COPY of the diffuse texture:
    <folder of the .blend>/FO4 Realism Bakes/textures/<same sub-folders>/<name>_<effect>.png   (+ .dds, BC7, if texconv
    is set in the add-on preferences)
(no saved .blend: the system temp folder). The original texture file is never written. The material's image node is
pointed at the copy, so the NIF export writes textures\\...\\<name>_<effect>.dds. A shape that uses a BGSM gets its
textures from the BGSM: point the BGSM diffuse at the new DDS (the report says so).
Pressing the same effect again re-bakes it from the texture it was first applied to (it does not stack on itself).
"""
from __future__ import annotations

import os
import tempfile
from pathlib import Path

import bpy

PROP_SRC = "fo4_realism_src_image"   # on the image node: image the last effect was baked from
PROP_TAG = "fo4_realism_last_tag"


def _upstream_image(socket, depth=0):
    """First image texture node feeding `socket` (walks back through any nodes)."""
    if depth > 12 or not socket.is_linked:
        return None
    node = socket.links[0].from_node
    if node.type == 'TEX_IMAGE' and getattr(node, "image", None):
        if node.label == 'Palette Vector':   # PyNifly greyscale palette: the diffuse sits behind it
            return _upstream_image(node.inputs['Vector'], depth + 1)
        return node
    for inp in node.inputs:
        found = _upstream_image(inp, depth + 1)
        if found:
            return found
    return None


def fo4_diffuse_node(material):
    """(shader node, diffuse image node) for a PyNifly/FO4 material, else None."""
    if not material or not material.use_nodes or not material.node_tree:
        return None
    for node in material.node_tree.nodes:
        if node.type == 'BSDF_PRINCIPLED':
            return None          # Principled materials keep their own code path
    for node in material.node_tree.nodes:
        sock = node.inputs.get("Diffuse") if hasattr(node, "inputs") else None
        if sock is not None and sock.is_linked:
            img = _upstream_image(sock)
            if img:
                return node, img
    return None


def _out_dir(image):
    root = (bpy.path.abspath("//FO4 Realism Bakes") if bpy.data.filepath
            else os.path.join(tempfile.gettempdir(), "FO4 Realism Bakes"))
    src = Path(bpy.path.abspath(image.filepath or "")) if image.filepath else None
    rel = Path("textures", "realism")
    if src:
        parts = [p.lower() for p in src.parts]
        if "textures" in parts:
            i = parts.index("textures")
            rel = Path(*src.parts[i:-1]) if len(src.parts) - 1 > i else Path("textures")
    out = Path(root, rel)
    out.mkdir(parents=True, exist_ok=True)
    return out


def bake_effect(context, objs, tag, build):
    """Bake `build(nt, color_socket, x, y) -> color_socket` into a copy of each FO4 diffuse.
    Returns (number of materials baked, list of output files, message)."""
    jobs = {}   # material -> objects using it
    for obj in objs:
        if not obj.data.uv_layers:
            continue
        for slot in obj.material_slots:
            m = slot.material
            if m and fo4_diffuse_node(m):
                jobs.setdefault(m, []).append(obj)
    if not jobs:
        return 0, [], "no FO4 (PyNifly) diffuse texture found"

    scene = context.scene
    keep = dict(engine=scene.render.engine)
    keep_sel = [o for o in context.view_layer.objects if o.select_get()]
    keep_active = context.view_layer.objects.active
    scene.render.engine = 'CYCLES'
    keep_samples = scene.cycles.samples
    scene.cycles.samples = 16
    keep_margin = scene.render.bake.margin
    scene.render.bake.margin = 0   # image starts as the source, so no margin is needed (a margin overwrote unused atlas parts)
    files, done, errors = [], 0, []
    try:
        if context.object and context.object.mode != 'OBJECT':
            bpy.ops.object.mode_set(mode='OBJECT')
        for mat, users in jobs.items():
            _, img_node = fo4_diffuse_node(mat)
            src = img_node.image
            if img_node.get(PROP_TAG) == tag and img_node.get(PROP_SRC) in bpy.data.images:
                src = bpy.data.images[img_node[PROP_SRC]]     # same effect again: re-bake, don't stack
            w, h = (src.size[0] or 2048), (src.size[1] or 2048)
            tmp = mat.copy()
            nt = tmp.node_tree
            t_img = next(n for n in nt.nodes if n.name == img_node.name)
            t_img.image = src
            t_img.interpolation = 'Closest'   # read the exact texel: an untouched pixel comes back unchanged
            x, y = t_img.location.x + 300, t_img.location.y - 600
            color = build(nt, t_img.outputs["Color"], x, y)
            emis = nt.nodes.new("ShaderNodeEmission"); emis.location = (x + 900, y)
            out = nt.nodes.new("ShaderNodeOutputMaterial"); out.location = (x + 1100, y)
            nt.links.new(color, emis.inputs["Color"]); nt.links.new(emis.outputs[0], out.inputs["Surface"])
            for n in nt.nodes:
                if n.type == 'OUTPUT_MATERIAL':
                    n.is_active_output = (n == out)
            stem = Path(bpy.path.abspath(src.filepath)).stem if src.filepath else src.name.rsplit(".", 1)[0]
            target = bpy.data.images.new(f"{stem}_{tag}", w, h, alpha=True)
            target.colorspace_settings.name = src.colorspace_settings.name or 'sRGB'
            if tuple(src.size) == (w, h):   # start from the source: pixels outside the UV islands stay exactly as they were
                import numpy as np
                _px = np.empty(w * h * 4, np.float32); src.pixels.foreach_get(_px); target.pixels.foreach_set(_px)
            bake_node = nt.nodes.new("ShaderNodeTexImage"); bake_node.image = target
            bake_node.location = (x + 1100, y - 300)
            nt.nodes.active = bake_node
            swapped = []
            for obj in users:
                for slot in obj.material_slots:
                    if slot.material == mat:
                        swapped.append((slot, mat)); slot.material = tmp
            try:
                for o in context.view_layer.objects:
                    o.select_set(o in users)
                context.view_layer.objects.active = users[0]
                bpy.ops.object.bake(type='EMIT', use_clear=False, margin=int(scene.render.bake.margin))
            except Exception as e:
                errors.append(f"{mat.name}: bake failed: {e}")
                bpy.data.images.remove(target)
                continue
            finally:
                for slot, m in swapped:
                    slot.material = m
                bpy.data.materials.remove(tmp)
            # keep the source alpha exactly (cut-out leaves / glow masks live there; a bake writes alpha 1)
            if tuple(src.size) == tuple(target.size):
                import numpy as np
                a = np.empty(w * h * 4, np.float32); src.pixels.foreach_get(a)
                b = np.empty(w * h * 4, np.float32); target.pixels.foreach_get(b)
                b[3::4] = a[3::4]; target.pixels.foreach_set(b); target.update()
            folder = _out_dir(src)
            png = folder / f"{stem}_{tag}.png"
            target.filepath_raw = str(png); target.file_format = 'PNG'
            target.alpha_mode = 'STRAIGHT'; target.save()
            files.append(str(png))
            try:
                from . import texture_enhance_helpers as teh
                ok, res = teh._convert_png_to_dds(str(png), str(folder), fmt="BC7_UNORM", color=True)
                files.append(res if ok else f"(no DDS: {res})")
            except Exception as e:
                files.append(f"(no DDS: {e})")
            if img_node.get(PROP_TAG) != tag or PROP_SRC not in img_node:
                img_node[PROP_SRC] = img_node.image.name
            img_node[PROP_TAG] = tag
            img_node.image = target
            mat[f"fo4_realism_{tag}"] = str(png)
            done += 1
    finally:
        scene.render.engine = keep["engine"]
        scene.cycles.samples = keep_samples
        scene.render.bake.margin = keep_margin
        for o in context.view_layer.objects:
            o.select_set(o in keep_sel)
        context.view_layer.objects.active = keep_active
    msg = (f"baked into {done} new diffuse texture(s) (FO4/PyNifly material; original files untouched): "
           + "; ".join(files))
    if done:
        msg += " | NIF export uses the new path; if the shape uses a BGSM, point its diffuse at the new .dds"
    if errors:
        msg += " | " + "; ".join(errors)
    return done, files, msg


# ---- the four effects, as colour operations on the diffuse (same idea as the Principled versions) ----

def build_breakup(hue_variation, value_variation, scale=4.0):
    def build(nt, color, x, y):
        tc = nt.nodes.new("ShaderNodeTexCoord"); tc.location = (x - 400, y - 200)
        nz = nt.nodes.new("ShaderNodeTexNoise"); nz.location = (x - 200, y - 200)
        nz.inputs["Scale"].default_value = scale; nz.inputs["Detail"].default_value = 3.0
        nt.links.new(tc.outputs["Generated"], nz.inputs["Vector"])   # object-space: no seams at UV islands
        sep = nt.nodes.new("ShaderNodeSeparateColor"); sep.location = (x, y - 200)
        nt.links.new(nz.outputs["Color"], sep.inputs[0])
        hue = nt.nodes.new("ShaderNodeMapRange"); hue.location = (x + 200, y - 150)
        hue.inputs["To Min"].default_value = 0.5 - hue_variation; hue.inputs["To Max"].default_value = 0.5 + hue_variation
        val = nt.nodes.new("ShaderNodeMapRange"); val.location = (x + 200, y - 350)
        val.inputs["To Min"].default_value = 1.0 - value_variation; val.inputs["To Max"].default_value = 1.0 + value_variation
        nt.links.new(sep.outputs[0], hue.inputs["Value"]); nt.links.new(sep.outputs[1], val.inputs["Value"])
        hsv = nt.nodes.new("ShaderNodeHueSaturation"); hsv.location = (x + 450, y)
        nt.links.new(hue.outputs[0], hsv.inputs["Hue"]); nt.links.new(val.outputs[0], hsv.inputs["Value"])
        nt.links.new(color, hsv.inputs["Color"])
        return hsv.outputs["Color"]
    return build


def _ramp_mix(nt, color, mask, lo, hi, x, y, fac=None, blend='MULTIPLY', other=None):
    ramp = nt.nodes.new("ShaderNodeValToRGB"); ramp.location = (x + 200, y - 250)
    ramp.color_ramp.elements[0].position = lo; ramp.color_ramp.elements[1].position = hi
    nt.links.new(mask, ramp.inputs[0])
    mix = nt.nodes.new("ShaderNodeMixRGB"); mix.location = (x + 500, y); mix.blend_type = blend
    nt.links.new(color, mix.inputs[1])
    if other is None:
        nt.links.new(ramp.outputs[0], mix.inputs[2]); mix.inputs[0].default_value = fac
    else:
        mix.inputs[2].default_value = other; nt.links.new(ramp.outputs[0], mix.inputs[0])
    return mix.outputs[0]


def build_contact(strength, distance):
    def build(nt, color, x, y):
        ao = nt.nodes.new("ShaderNodeAmbientOcclusion"); ao.location = (x, y - 250)
        ao.samples = 16; ao.inputs["Distance"].default_value = distance
        return _ramp_mix(nt, color, ao.outputs["AO"], max(0.0, 0.45 - strength * 0.35),
                         min(1.0, 0.75 + strength * 0.2), x, y, fac=strength)
    return build


def build_edge(intensity, edge_color):
    def build(nt, color, x, y):
        geo = nt.nodes.new("ShaderNodeNewGeometry"); geo.location = (x, y - 250)
        # Cycles pointiness: flat = 0.5, convex edges above it. Start the ramp just above flat (the Principled
        # version's 0.6 - 0.45*intensity starts at 0.35 and painted whole flat leaves/trunks: seen 12-16 on GSBush04)
        lo = 0.52 + 0.08 * (1.0 - intensity)
        return _ramp_mix(nt, color, geo.outputs["Pointiness"], lo, min(0.95, lo + 0.18),
                         x, y, blend='MIX', other=edge_color)
    return build


def build_decal(image, tint, density):
    def build(nt, color, x, y):
        tex = nt.nodes.new("ShaderNodeTexImage"); tex.image = image; tex.location = (x, y - 250)
        rgb = nt.nodes.new("ShaderNodeRGB"); rgb.outputs[0].default_value = tint; rgb.location = (x, y - 500)
        mul = nt.nodes.new("ShaderNodeMixRGB"); mul.blend_type = 'MULTIPLY'; mul.location = (x + 250, y - 300)
        mul.inputs[0].default_value = density
        nt.links.new(tex.outputs["Color"], mul.inputs[1]); nt.links.new(rgb.outputs[0], mul.inputs[2])
        mix = nt.nodes.new("ShaderNodeMixRGB"); mix.location = (x + 500, y)
        nt.links.new(color, mix.inputs[1]); nt.links.new(mul.outputs[0], mix.inputs[2])
        nt.links.new(tex.outputs["Alpha"], mix.inputs[0])
        return mix.outputs[0]
    return build


def object_size(objs):
    return max([max(o.dimensions) for o in objs] + [1.0])
