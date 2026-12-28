"""
fo4_game_ready.py
Build Game-Ready Mesh (Vanilla Style): turns a dense AI model (Meshy, Hunyuan3D, scans) into a Fallout 4 style
low-poly mesh with baked colour and normal maps, in one click.

How vanilla does it (scan of every vanilla mesh, 2026-11-19: 41,777 NIFs, 136,721 shapes): simple shapes at a
small triangle budget, every fine detail in the textures (normal map + colour), a few large UV islands. The
budgets per kind of object below are the 10th / 50th / 90th percentile of triangles per NIF in that category.

Steps (all on copies; the selected originals are only hidden, so Ctrl+Z or unhiding brings everything back):
  1. join copies of the selected meshes in world space (the bake source)
  2. rebuild a closed, even skin (voxel remesh) - AI models are full of holes and loose scraps, which made
     QuadriFlow give up and the old fallback produce cone-shaped caps and needle triangles (Meshy mushroom test)
  3. reduce the skin to the vanilla budget for the category, raising the budget only while the shape is off by
     more than 0.2% of the model's size on average (or 0.9% at the worst 1%)
  4. unwrap with the UV & Texture Kit (Fewest Islands / Hard Surface), smooth shading
  5. bake colour and a DirectX tangent-space normal map from the original onto the new mesh
  6. save the maps next to the .blend (PNG, and DDS when NVTT/texconv is available), report against vanilla
This is a separate button: the existing Retopologize & Bake is unchanged.

Added case (5.5.8, 2026-12-02) - Kind of object 'Hero organic, close view' + Shape method 'Keep openings', for
Meshy models whose look depends on open cavities, torn rims and strands (the mutated mushroom stem test):
  - no voxel skin: exact duplicate vertices welded (glTF splits them at UV seams), then the original reduced directly
  - bake from the model's own materials: colour (emission, no lighting), the real shading normal (Meshy's own normal
    map detail comes across), roughness -> FO4 _s (R specular, G gloss)
  - optional Height in game: scales the finished mesh (giant fungus ~700 units)
Shape method Auto keeps every earlier category on the closed skin exactly as before.
"""

import os
import time
import bpy
import bmesh
import numpy as np
from mathutils.bvhtree import BVHTree
from bpy.props import BoolProperty, EnumProperty, IntProperty
from .bake_guard import bake as _guarded_bake   # memory check first (2026-12-27)

try:
    from . import texture_helpers
except Exception:  # pragma: no cover
    texture_helpers = None
try:
    from . import nvtt_helpers
except Exception:  # pragma: no cover
    nvtt_helpers = None

# label, p10, p50, p90 triangles per NIF, diffuse size, unwrap style  (FO4_Mesh_Geometry_Catalog, 2026-11-19)
VANILLA = {
    'PLANT':    ("Plant / fungus / bush", 66, 490, 2054, 2048, 'ORGANIC'),
    'TREE':     ("Tree (trunk and solid parts)", 199, 868, 1668, 4096, 'ORGANIC'),
    'ROCK':     ("Rock / cliff / rubble", 199, 1712, 4639, 2048, 'ORGANIC'),
    'CREATURE': ("Creature or statue (static)", 170, 1100, 7200, 2048, 'ORGANIC'),
    'PROP':     ("Clutter / prop", 28, 360, 1988, 2048, 'HARD_SURFACE'),
    'WEAPON':   ("Weapon", 180, 600, 2000, 4096, 'HARD_SURFACE'),
    'ARMOR':    ("Armor / outfit piece", 650, 1500, 4500, 4096, 'HARD_SURFACE'),
    'ARCH':     ("Building / architecture piece", 40, 560, 2800, 2048, 'HARD_SURFACE'),
    # Added case (2026-12-02): NOT a vanilla percentile. Measured on the Meshy-style mutated mushroom stem
    # (2,578,096 tris, 8K colour; Codex + Claude test, H:\Claude Work\2026-12-02 Mutated Mushroom Low Poly Test):
    # 12,000 tris kept the torn crown, cavities and strands (silhouette 99.57-99.65%, p95 0.10% of height);
    # 6,000 went angular; 12K with 2K maps beat 6K with 4K maps in every view. Uses the Keep-openings method.
    'HERO':     ("Hero organic, close view (giant fungus, big growths)", 6000, 12000, 24000, 4096, 'ORGANIC'),
}
# Added case (2026-12-02): the bake reach that worked on the mushroom stem when the low mesh is a direct reduction
# of the original (surfaces almost coincide): cage 0.010 / ray 0.030 on a 1.894-unit model.
DIRECT_CAGE = 0.010 / 1.894
DIRECT_RAY = 0.030 / 1.894
ERR_MEAN_MAX = 0.20   # % of model size
ERR_P99_MAX = 0.90


def _category_items(self, context):
    return [(k, v[0], f"Vanilla {v[0].lower()}: typical {v[2]} triangles (10-90% range {v[1]}-{v[3]}), "
                      f"{v[4]} px textures") for k, v in VANILLA.items()]


def _world_join_copy(context, objs):
    """Copies of objs merged into one new object in world space (originals untouched)."""
    me = bpy.data.meshes.new("FO4GR_source")
    bm = bmesh.new()
    mats = []
    for o in objs:
        tmp = bmesh.new()
        tmp.from_mesh(o.data)
        tmp.transform(o.matrix_world)
        offset = len(mats)
        for m in o.data.materials:
            mats.append(m)
        for f in tmp.faces:
            f.material_index += offset
        tm = bpy.data.meshes.new("FO4GR_tmp")
        tmp.to_mesh(tm)
        tmp.free()
        bm.from_mesh(tm)
        bpy.data.meshes.remove(tm)
    bm.to_mesh(me)
    bm.free()
    for m in mats:
        me.materials.append(m)
    ob = bpy.data.objects.new("FO4GR_source", me)
    context.scene.collection.objects.link(ob)
    return ob


def _evaluated_copy(context, ob, name, modifier_setup):
    """Apply one modifier to a copy via the depsgraph (no operator context needed)."""
    src = ob.copy()
    src.data = ob.data
    context.scene.collection.objects.link(src)
    mod = modifier_setup(src)
    dg = context.evaluated_depsgraph_get()
    dg.update()
    me = bpy.data.meshes.new_from_object(src.evaluated_get(dg))
    src.modifiers.remove(mod)
    bpy.data.objects.remove(src, do_unlink=True)
    out = bpy.data.objects.new(name, me)
    context.scene.collection.objects.link(out)
    return out


def _tri_count(me):
    return sum(len(p.vertices) - 2 for p in me.polygons)


def _tri_quality(me):
    me.calc_loop_triangles()
    V = np.empty(len(me.vertices) * 3)
    me.vertices.foreach_get('co', V)
    V = V.reshape(-1, 3)
    T = np.empty(len(me.loop_triangles) * 3, dtype=np.int64)
    me.loop_triangles.foreach_get('vertices', T)
    T = T.reshape(-1, 3)
    a, b, c = V[T[:, 0]], V[T[:, 1]], V[T[:, 2]]
    area = 0.5 * np.linalg.norm(np.cross(b - a, c - a), axis=1)
    E = np.stack([np.linalg.norm(b - a, axis=1), np.linalg.norm(c - b, axis=1), np.linalg.norm(a - c, axis=1)], 1)
    lmax = E.max(1)
    h = 2 * area / np.maximum(lmax, 1e-12)
    nz = area[area > 1e-12]
    spread = float(np.percentile(nz, 95) / max(np.percentile(nz, 5), 1e-12)) if len(nz) > 10 else 0.0
    sliver = 100.0 * float(((lmax / np.maximum(h, 1e-12)) > 10).mean()) if len(T) else 0.0
    return spread, sliver


def _bvh(me):
    bm = bmesh.new()
    bm.from_mesh(me)
    t = BVHTree.FromBMesh(bm)
    bm.free()
    return t


def _shape_error(samples, size, me):
    """Mean and 99th-percentile distance from the original's surface points to the new mesh, as % of size."""
    t = _bvh(me)
    d = np.array([(t.find_nearest(p)[3] or 0.0) for p in samples])
    return 100.0 * float(d.mean()) / size, 100.0 * float(np.percentile(d, 99)) / size


def _reduce_to(context, skin, tris):
    skin_tris = max(1, _tri_count(skin.data))
    ratio = min(1.0, tris / skin_tris)

    def setup(o, r=ratio):
        m = o.modifiers.new("FO4GR_dec", 'DECIMATE')
        m.ratio = r
        return m
    lo = _evaluated_copy(context, skin, "FO4GR_low", setup)
    got = _tri_count(lo.data)
    if got and abs(got - tris) > 0.15 * tris and ratio < 1.0:      # one correction pass
        r2 = min(1.0, ratio * tris / got)
        bpy.data.objects.remove(lo, do_unlink=True)
        lo = _evaluated_copy(context, skin, "FO4GR_low", lambda o: _set_dec(o, r2))
    return lo


def _set_dec(o, r):
    m = o.modifiers.new("FO4GR_dec", 'DECIMATE')
    m.ratio = r
    return m


def _uv_islands(me):
    """Connected faces sharing UVs (same rule as the vanilla catalog: per-vertex connectivity after a UV split)."""
    if not me.uv_layers:
        return 0
    bm = bmesh.new()
    bm.from_mesh(me)
    uvl = bm.loops.layers.uv.active
    par = list(range(len(bm.faces)))

    def f(x):
        while par[x] != x:
            par[x] = par[par[x]]
            x = par[x]
        return x
    bm.faces.ensure_lookup_table()
    for e in bm.edges:
        if len(e.link_faces) != 2:
            continue
        fa, fb = e.link_faces
        same = True
        for v in e.verts:
            ua = next(l[uvl].uv for l in fa.loops if l.vert == v)
            ub = next(l[uvl].uv for l in fb.loops if l.vert == v)
            if (ua - ub).length > 1e-5:
                same = False
                break
        if same:
            ra, rb = f(fa.index), f(fb.index)
            if ra != rb:
                par[ra] = rb
    n = len({f(i) for i in range(len(bm.faces))})
    bm.free()
    return n


class FO4_OT_BuildGameReady(bpy.types.Operator):
    """Build a Fallout 4 style low-poly copy of the selected AI model with baked colour and normal maps.
    The originals are only hidden: undo (Ctrl+Z) or unhide them to go back"""
    bl_idname = "fo4.build_game_ready"
    bl_label = "Build Game-Ready Mesh (Vanilla Style)"
    bl_options = {'REGISTER', 'UNDO'}

    category: EnumProperty(name="Kind of object", items=_category_items,
                           description="Sets the triangle budget, texture size and unwrap style from vanilla meshes of the same kind")
    detail: EnumProperty(name="Detail", default='AUTO',
                         items=[('AUTO', "Auto (vanilla budget, more only if the shape needs it)", ""),
                                ('VANILLA', "Vanilla typical (fewest triangles)", ""),
                                ('HIGH', "High (vanilla upper range)", ""),
                                ('CUSTOM', "Custom triangle count", "")])
    custom_tris: IntProperty(name="Triangles", default=2000, min=50, max=60000)
    skin_detail: IntProperty(name="Skin resolution", default=220, min=80, max=600,
                             description="How finely the closed skin follows the original (voxels across the model). "
                                         "Raise it for thin parts; it does not change the final triangle count")
    texture_size: EnumProperty(name="Texture size", default='CATEGORY',
                               items=[('CATEGORY', "As vanilla for this kind", ""), ('1024', "1024", ""),
                                      ('2048', "2048", ""), ('4096', "4096", "")])
    unwrap_with: EnumProperty(name="Unwrap with", default='UVREADY',
                              items=[('UVREADY', "UVReady if installed (more texture detail)",
                                      "Uses the UVReady extension when it is installed; otherwise the UV & Texture Kit"),
                                     ('UVKIT', "UV & Texture Kit", "The add-on's own unwrap")])
    convert_to_dds: BoolProperty(name="Convert to DDS", default=True,
                                 description="Also write DDS files when NVTT or texconv is available")
    # Added case (2026-12-02). AUTO keeps every earlier category on the closed-skin method exactly as before;
    # only 'Hero organic' picks Keep openings unless the user chooses otherwise.
    shape_method: EnumProperty(
        name="Shape method", default='AUTO',
        items=[('AUTO', "Auto (Keep openings for Hero organic, closed skin for the rest)", ""),
               ('SKIN', "Closed skin (voxel remesh, then reduce)",
                "Best for messy AI models full of holes and loose scraps; fills cavities and thin gaps"),
               ('DIRECT', "Keep openings (reduce the original directly)",
                "Keeps open cavities, torn rims and thick strands. Bakes Meshy's own colour, normal detail and "
                "roughness (gloss map). Verified on the mutated mushroom stem, 2026-12-02")])
    scale_to_height: IntProperty(name="Height in game (units)", default=0, min=0, max=20000,
                                 description="0 keeps the size. Giant mutated fungus: about 700 (10 m). "
                                             "Scales the finished low-poly mesh only, after the bake")

    def _method(self):
        if self.shape_method == 'AUTO':
            return 'DIRECT' if self.category == 'HERO' else 'SKIN'
        return self.shape_method

    @classmethod
    def poll(cls, context):
        return any(o.type == 'MESH' for o in context.selected_objects)

    def invoke(self, context, event):
        return context.window_manager.invoke_props_dialog(self, width=420)

    def draw(self, context):
        lay = self.layout
        lay.prop(self, "category")
        v = VANILLA[self.category]
        lay.label(text=f"Vanilla {v[0].lower()}: about {v[2]} triangles ({v[1]}-{v[3]}), {v[4]} px", icon='INFO')
        lay.prop(self, "detail")
        if self.detail == 'CUSTOM':
            lay.prop(self, "custom_tris")
        lay.prop(self, "texture_size")
        lay.prop(self, "shape_method")
        if self._method() == 'SKIN':
            lay.prop(self, "skin_detail")
        else:
            lay.label(text="Keeps openings; bakes colour, normal and gloss (_s) from the model", icon='INFO')
        lay.prop(self, "scale_to_height")
        lay.prop(self, "unwrap_with")
        lay.prop(self, "convert_to_dds")
        lay.label(text="Your selected model is kept (hidden). Ctrl+Z undoes everything.", icon='LOOP_BACK')

    # ------------------------------------------------------------------ steps
    def _candidates(self):
        label, p10, p50, p90, _tex, _uw = VANILLA[self.category]
        if self.detail == 'CUSTOM':
            return [self.custom_tris], False
        if self.detail == 'VANILLA':
            return [p50], False
        if self.detail == 'HIGH':
            return [p90], False
        c = [p50, (p50 + p90) // 2, p90, int(p90 * 1.5), int(p90 * 2.5)]
        return sorted(set(max(p10, x) for x in c)), True

    def _unwrap(self, context, lo, style, res=2048, margin_px=8, match_density=False):
        # Added case (2026-11-25): UVReady when installed and chosen; it uses more of the texture (68.7% vs 57.5% on
        # the Game-Ready mushroom). Any refusal leaves the UVs untouched and the UV Kit path below runs as before.
        if self.unwrap_with == 'UVREADY':
            try:
                from . import uvready_bridge
                ok, msg = uvready_bridge.try_unwrap(context, lo, tex_size=res, margin_px=margin_px,
                                                    match_density=match_density,
                                                    hard_surface=(style == 'HARD_SURFACE'))
                if ok:
                    return msg
                print(f"[FO4 Game-Ready] {msg}; using UV & Texture Kit")
            except Exception as e:
                print(f"[FO4 Game-Ready] UVReady not used ({e}); using UV & Texture Kit")
        bpy.ops.object.select_all(action='DESELECT')
        lo.select_set(True)
        context.view_layer.objects.active = lo
        try:
            with context.temp_override(active_object=lo, object=lo, selected_objects=[lo]):
                bpy.ops.fo4.uvkit_auto_unwrap('EXEC_DEFAULT', apply_scale=False, style=style)
            return "UV & Texture Kit"
        except Exception as e:
            print(f"[FO4 Game-Ready] UV Kit unwrap failed, using Smart UV Project: {e}")
            bpy.ops.object.mode_set(mode='EDIT')
            bpy.ops.mesh.select_all(action='SELECT')
            bpy.ops.uv.smart_project(angle_limit=66.0, island_margin=0.02)
            bpy.ops.object.mode_set(mode='OBJECT')
            return "Smart UV Project"

    def _bake(self, context, lo, src, size, res):
        sc = context.scene
        lo.data.materials.clear()          # the reduced skin inherits the AI model's materials; start fresh
        mat = texture_helpers.TextureHelpers.setup_fo4_material(lo) if texture_helpers else None
        if mat is None:
            mat = bpy.data.materials.new(f"{lo.name}_Material")
            mat.use_nodes = True
            lo.data.materials.append(mat)
        nodes = mat.node_tree.nodes
        dn = nodes.get("Diffuse")
        nn = nodes.get("Normal")
        if dn is None or dn.type != 'TEX_IMAGE':
            dn = nodes.new('ShaderNodeTexImage')
            dn.name = "Diffuse"
        if nn is None or nn.type != 'TEX_IMAGE':
            nn = nodes.new('ShaderNodeTexImage')
            nn.name = "Normal"
        imgs = {}
        for key, node, noncolor in (("Diffuse", dn, False), ("Normal", nn, True)):
            nm = f"{lo.name}_{key}"
            if nm in bpy.data.images:
                bpy.data.images.remove(bpy.data.images[nm])
            img = bpy.data.images.new(nm, width=res, height=res, alpha=False)
            if noncolor:
                img.colorspace_settings.name = 'Non-Color'
            node.image = img
            imgs[key] = img
        bk = sc.render.bake
        saved = {k: getattr(bk, k) for k in ("use_selected_to_active", "cage_extrusion", "max_ray_distance",
                                              "use_pass_direct", "use_pass_indirect", "use_pass_color",
                                              "normal_space", "normal_r", "normal_g", "normal_b", "margin")}
        saved_engine = sc.render.engine
        saved_samples = sc.cycles.samples
        stand_ins, slot_saved, src_img = [], [], None
        try:
            from . import fo4_lod_generator as lodg
        except Exception:
            lodg = None
        try:
            sc.render.engine = 'CYCLES'
            sc.cycles.samples = 1
            bk.use_selected_to_active = True
            # same reach as the Skin Builder bake (works on thin AI detail without grabbing the wrong surface)
            bk.cage_extrusion = 0.012 * size
            bk.max_ray_distance = 0.035 * size
            bk.margin = 16
            # plain stand-in source materials (the FO4 node group bakes black), as Retopologize & Bake does
            for slot in src.material_slots:
                slot_saved.append((slot, slot.material))
                img = lodg.base_color_image(slot.material) if (lodg and slot.material) else None
                src_img = src_img or img
                sm = bpy.data.materials.new("FO4GR_BakeSource")
                sm.use_nodes = True
                bs = next(n for n in sm.node_tree.nodes if n.type == 'BSDF_PRINCIPLED')
                if img is not None:
                    tn = sm.node_tree.nodes.new('ShaderNodeTexImage')
                    tn.image = img
                    sm.node_tree.links.new(tn.outputs['Color'], bs.inputs['Base Color'])
                slot.material = sm
                stand_ins.append(sm)
            if src_img is not None and lodg is not None:
                try:
                    fill = lodg._average_color(src_img)
                    imgs["Diffuse"].pixels.foreach_set(list(fill) * (res * res))
                except Exception as e:
                    print(f"[FO4 Game-Ready] diffuse pre-fill skipped: {e}")
            bpy.ops.object.select_all(action='DESELECT')
            src.select_set(True)
            lo.select_set(True)
            context.view_layer.objects.active = lo
            nodes.active = dn
            bk.use_pass_direct = False
            bk.use_pass_indirect = False
            bk.use_pass_color = True
            _guarded_bake(type='DIFFUSE', pass_filter={'COLOR'})
            nodes.active = nn
            bk.normal_space = 'TANGENT'
            bk.normal_r, bk.normal_g, bk.normal_b = 'POS_X', 'NEG_Y', 'POS_Z'   # DirectX, as the rest of the add-on
            _guarded_bake(type='NORMAL')
        finally:
            for slot, m in slot_saved:
                slot.material = m
            for sm in stand_ins:
                bpy.data.materials.remove(sm)
            sc.render.engine = saved_engine
            sc.cycles.samples = saved_samples
            for k, v in saved.items():
                setattr(bk, k, v)
        return imgs

    def _bake_direct(self, context, lo, src, size, res):
        """Added case (2026-12-02), Keep-openings method only. Bakes from the model's OWN materials (temporarily
        re-wired, restored in finally): colour = whatever feeds Base Color (emission bake, no lighting), normal =
        the real shading normal (so Meshy's own normal map detail comes across), roughness -> FO4 _s.
        Returns None when a material has no Principled BSDF, so the caller uses the standard bake instead."""
        sc = context.scene
        mats = []
        for slot in src.material_slots:
            m = slot.material
            if m is None or not m.use_nodes or m in mats:
                continue
            mats.append(m)
        if not mats:
            return None
        wiring = []
        for m in mats:
            nt = m.node_tree
            out = next((n for n in nt.nodes if n.type == 'OUTPUT_MATERIAL' and n.is_active_output), None) \
                or next((n for n in nt.nodes if n.type == 'OUTPUT_MATERIAL'), None)
            bs = next((n for n in nt.nodes if n.type == 'BSDF_PRINCIPLED'), None)
            if out is None or bs is None:
                return None
            surf = out.inputs['Surface']
            orig = surf.links[0].from_socket if surf.is_linked else None
            wiring.append((m, nt, out, bs, orig))

        lo.data.materials.clear()
        mat = bpy.data.materials.new(f"{lo.name}_Material")
        mat.use_nodes = True
        lo.data.materials.append(mat)
        nodes, links = mat.node_tree.nodes, mat.node_tree.links
        lbs = next(n for n in nodes if n.type == 'BSDF_PRINCIPLED')
        imgs = {}
        for key, nm, noncolor in (("Diffuse", "Diffuse", False), ("Normal", "Normal", True),
                                  ("Specular", "Specular_Texture", True)):
            iname = f"{lo.name}_{key}"
            if iname in bpy.data.images:
                bpy.data.images.remove(bpy.data.images[iname])
            img = bpy.data.images.new(iname, width=res, height=res, alpha=False)
            if noncolor:
                img.colorspace_settings.name = 'Non-Color'
            tn = nodes.new('ShaderNodeTexImage')
            tn.name = tn.label = nm
            tn.image = img
            imgs[key] = (img, tn)
        links.new(imgs["Diffuse"][1].outputs['Color'], lbs.inputs['Base Color'])
        nmap = nodes.new('ShaderNodeNormalMap')
        links.new(imgs["Normal"][1].outputs['Color'], nmap.inputs['Color'])
        links.new(nmap.outputs['Normal'], lbs.inputs['Normal'])
        rough_img = bpy.data.images.new(f"{lo.name}_RoughTmp", width=res, height=res, alpha=False)
        rough_img.colorspace_settings.name = 'Non-Color'
        rough_node = nodes.new('ShaderNodeTexImage')
        rough_node.image = rough_img

        bk = sc.render.bake
        saved = {k: getattr(bk, k) for k in ("use_selected_to_active", "use_cage", "cage_extrusion",
                                              "max_ray_distance", "normal_space", "normal_r", "normal_g",
                                              "normal_b", "margin", "margin_type", "use_clear")}
        saved_engine = sc.render.engine
        saved_samples = sc.cycles.samples
        emis = []
        try:
            sc.render.engine = 'CYCLES'
            sc.cycles.samples = 1
            bk.use_selected_to_active = True
            bk.use_cage = False
            bk.use_clear = True
            bk.cage_extrusion = DIRECT_CAGE * size
            bk.max_ray_distance = DIRECT_RAY * size
            bk.margin = 12
            bk.margin_type = 'EXTEND'      # as the verified mushroom bake (Codex review 2026-12-02: was inherited)
            for m, nt, out, bs, orig in wiring:
                e = nt.nodes.new('ShaderNodeEmission')
                emis.append((nt, e))
            bpy.ops.object.select_all(action='DESELECT')
            src.select_set(True)
            lo.select_set(True)
            context.view_layer.objects.active = lo

            def feed(sock_name):
                for (m, nt, out, bs, orig), (_, e) in zip(wiring, emis):
                    for l in list(e.inputs['Color'].links):
                        nt.links.remove(l)
                    inp = bs.inputs[sock_name]
                    if inp.is_linked:
                        nt.links.new(inp.links[0].from_socket, e.inputs['Color'])
                    else:
                        v = inp.default_value
                        e.inputs['Color'].default_value = (tuple(v)[:3] + (1.0,)) if hasattr(v, '__len__') \
                            else (v, v, v, 1.0)
                    nt.links.new(e.outputs['Emission'], out.inputs['Surface'])

            feed('Base Color')
            nodes.active = imgs["Diffuse"][1]
            _guarded_bake(type='EMIT')
            feed('Roughness')
            nodes.active = rough_node
            _guarded_bake(type='EMIT')
            for m, nt, out, bs, orig in wiring:          # real shading back on for the normal bake
                if orig is not None:
                    nt.links.new(orig, out.inputs['Surface'])
            nodes.active = imgs["Normal"][1]
            bk.normal_space = 'TANGENT'
            bk.normal_r, bk.normal_g, bk.normal_b = 'POS_X', 'NEG_Y', 'POS_Z'   # DirectX, as the rest of the add-on
            _guarded_bake(type='NORMAL')
        finally:
            for (m, nt, out, bs, orig), (_, e) in zip(wiring, emis):
                nt.nodes.remove(e)
                if orig is not None:
                    nt.links.new(orig, out.inputs['Surface'])
            sc.render.engine = saved_engine
            sc.cycles.samples = saved_samples
            for k, v in saved.items():
                setattr(bk, k, v)

        # FO4 _s: R = specular, G = gloss. Gloss from the model's roughness: G = 0.08 + (1 - roughness) (mushroom
        # stem: G mean 0.17 vs vanilla BlastedForestFungalTreeAtlas_s 0.14). R = 0.10 + 0.08 * luminance/median,
        # clipped 0.06-0.28 (vanilla fungal atlas R 0.10-0.16; dark pores shine less).
        n = res * res * 4
        col = np.empty(n, np.float32)
        imgs["Diffuse"][0].pixels.foreach_get(col)
        col = col.reshape(-1, 4)
        rg = np.empty(n, np.float32)
        rough_img.pixels.foreach_get(rg)
        rough = rg.reshape(-1, 4)[:, 0]
        lum = col[:, 0] * 0.2126 + col[:, 1] * 0.7152 + col[:, 2] * 0.0722
        inside = col[:, :3].max(1) > 0.02
        med = float(np.median(lum[inside])) if inside.any() else 0.5
        s = np.zeros((res * res, 4), np.float32)
        s[:, 0] = np.clip(0.10 + 0.08 * lum / max(med, 1e-3), 0.06, 0.28)
        s[:, 1] = np.clip(0.08 + (1.0 - rough), 0.0, 1.0)
        # Codex review 2026-12-02: beyond the bake margin the roughness bake is empty (0) -> gloss ~1.0 there, which
        # bled into the small mips (island-edge 64x64 G 0.16 -> 0.30). Empty = colour and roughness both 0: fill
        # with the island means so distant mips keep the real gloss.
        empty = (col[:, :3].max(1) == 0) & (rough == 0)
        if (~empty).any():
            s[empty, 0] = s[~empty, 0].mean()
            s[empty, 1] = s[~empty, 1].mean()
        s[:, 3] = 1.0
        imgs["Specular"][0].pixels.foreach_set(s.ravel())
        imgs["Specular"][0].update()
        self._gloss_stats = (float(s[inside, 0].mean()) if inside.any() else 0.0,
                             float(s[inside, 1].mean()) if inside.any() else 0.0)
        nodes.remove(rough_node)
        bpy.data.images.remove(rough_img)
        return {k: v[0] for k, v in imgs.items()}

    def _save_maps(self, lo, imgs):
        out = []
        blend_dir = os.path.dirname(bpy.data.filepath) if bpy.data.filepath else None
        for key, tex_type in (("Diffuse", 'DIFFUSE'), ("Normal", 'NORMAL'), ("Specular", 'SPECULAR')):
            if key not in imgs:          # Specular only from the Keep-openings bake (added 2026-12-02)
                continue
            img = imgs[key]
            if not blend_dir:
                img.pack()
                out.append(f"{key.lower()} packed into the .blend (save the .blend to get files)")
                continue
            png = os.path.join(blend_dir, f"{_pu_safe(img.name)}.png")
            img.filepath_raw = png
            img.file_format = 'PNG'
            img.save()
            note = f"{key.lower()} -> {os.path.basename(png)}"
            if self.convert_to_dds and nvtt_helpers and (nvtt_helpers.NVTTHelpers.is_nvtt_available()
                                                         or nvtt_helpers.NVTTHelpers.is_texconv_available()):
                dds = os.path.splitext(png)[0] + '.dds'
                ok, msg = nvtt_helpers.NVTTHelpers.convert_to_dds(png, dds, slot=tex_type)
                if ok and texture_helpers:
                    texture_helpers.TextureHelpers.install_texture(lo, dds, texture_type=tex_type)
                    note += " + DDS"
                elif not ok:
                    note += f" (DDS failed: {msg})"
            out.append(note)
        return out

    def execute(self, context):
        t0 = time.time()
        sel = [o for o in context.selected_objects if o.type == 'MESH']
        if not sel:
            self.report({'ERROR'}, "Select the AI model (one or more mesh objects) first")
            return {'CANCELLED'}
        if context.object and context.object.mode != 'OBJECT':
            bpy.ops.object.mode_set(mode='OBJECT')
        label, p10, p50, p90, tex, style = VANILLA[self.category]
        base = sel[0].name.split('.')[0]
        made = []
        try:
            src = _world_join_copy(context, sel)
            made.append(src)
            V = np.empty(len(src.data.vertices) * 3)
            src.data.vertices.foreach_get('co', V)
            V = V.reshape(-1, 3)
            size = float(np.ptp(V, 0).max()) or 1.0
            rng = np.random.default_rng(1)
            samples = V[rng.choice(len(V), min(20000, len(V)), replace=False)]
            src_tris = _tri_count(src.data)
            method = self._method()

            if method == 'DIRECT':
                # Added case (2026-12-02): no voxel skin. Weld exact duplicates (glTF/Meshy imports split vertices
                # at UV seams, and reducing an unwelded mesh tears it open along the seams), then reduce.
                wm = src.data.copy()
                wm.name = "FO4GR_skin"
                wbm = bmesh.new()
                wbm.from_mesh(wm)
                bmesh.ops.remove_doubles(wbm, verts=wbm.verts, dist=size * 1e-6)
                wbm.to_mesh(wm)
                wbm.free()
                skin = bpy.data.objects.new("FO4GR_skin", wm)
                context.scene.collection.objects.link(skin)
            else:
                def vox(o):
                    m = o.modifiers.new("FO4GR_vox", 'REMESH')
                    m.mode = 'VOXEL'
                    m.voxel_size = size / self.skin_detail
                    return m
                skin = _evaluated_copy(context, src, "FO4GR_skin", vox)
            made.append(skin)
            pre_cap = 150000 if method == 'DIRECT' else 120000   # Codex's mushroom trial reduced via ~145k
            if _tri_count(skin.data) > pre_cap:          # keep the budget search quick
                pre = _reduce_to(context, skin, pre_cap)
                bpy.data.objects.remove(skin, do_unlink=True)
                made.remove(skin)
                skin = pre
                made.append(skin)
            cands, auto = self._candidates()
            chosen = None
            tried = []
            for tris in cands:
                lo = _reduce_to(context, skin, tris)
                em, e99 = _shape_error(samples, size, lo.data)
                tried.append((_tri_count(lo.data), em, e99))
                if chosen is not None:
                    bpy.data.objects.remove(chosen[0], do_unlink=True)
                chosen = (lo, em, e99)
                if not auto or (em <= ERR_MEAN_MAX and e99 <= ERR_P99_MAX):
                    break
            lo, em, e99 = chosen
            bpy.data.objects.remove(skin, do_unlink=True)
            made.remove(skin)
            lo.name = f"{base}_GameReady"
            lo.data.name = lo.name
            for p in lo.data.polygons:
                p.use_smooth = True
            res = tex if self.texture_size == 'CATEGORY' else int(self.texture_size)
            self._gloss_stats = None
            if method == 'DIRECT':
                # margin as in the verified mushroom unwrap (14 px at 4096)
                unwrap = self._unwrap(context, lo, style, res, margin_px=max(4, round(14 * res / 4096)),
                                     match_density=True)
                imgs = self._bake_direct(context, lo, src, size, res)
                if imgs is None:
                    print("[FO4 Game-Ready] a material has no Principled BSDF; using the standard bake")
                    imgs = self._bake(context, lo, src, size, res)
            else:
                unwrap = self._unwrap(context, lo, style, res)
                imgs = self._bake(context, lo, src, size, res)
            saved = self._save_maps(lo, imgs)
            scaled = ""
            if self.scale_to_height > 0:
                # Added case (2026-12-02): scale the finished mesh only (UVs and tangent maps are unaffected),
                # about the centre of its base, so it stays standing where it was
                M = lo.matrix_world
                W = [M @ v.co for v in lo.data.vertices]
                zmin = min(p.z for p in W)
                h = (max(p.z for p in W) - zmin) or 1.0
                k = self.scale_to_height / h
                cx = (min(p.x for p in W) + max(p.x for p in W)) / 2
                cy = (min(p.y for p in W) + max(p.y for p in W)) / 2
                from mathutils import Matrix, Vector
                piv = Vector((cx, cy, zmin))
                T = M.inverted() @ Matrix.Translation(piv) @ Matrix.Scale(k, 4) @ Matrix.Translation(-piv) @ M
                lo.data.transform(T)
                lo.data.update()
                scaled = f"; scaled x{k:.1f} to {self.scale_to_height} units tall"
            # done: originals hidden (kept), bake source removed
            bpy.data.objects.remove(src, do_unlink=True)
            made.remove(src)
            for o in sel:
                o.hide_set(True)
            bpy.ops.object.select_all(action='DESELECT')
            lo.select_set(True)
            context.view_layer.objects.active = lo
            tris = _tri_count(lo.data)
            spread, sliver = _tri_quality(lo.data)
            islands = _uv_islands(lo.data)
            for k, v in (("fo4_game_ready_category", self.category), ("fo4_game_ready_tris", tris),
                         ("fo4_game_ready_shape_err_pct", round(em, 3)), ("fo4_game_ready_source_tris", src_tris),
                         ("fo4_game_ready_method", method)):
                lo[k] = v
            if self._gloss_stats:
                lo["fo4_game_ready_spec_mean"] = round(self._gloss_stats[0], 3)
                lo["fo4_game_ready_gloss_mean"] = round(self._gloss_stats[1], 3)
            in_range = "inside" if p10 <= tris <= p90 else ("above" if tris > p90 else "below")
            lines = [f"{lo.name}: {tris:,} triangles from {src_tris:,} ({in_range} the vanilla {label.lower()} range "
                     f"{p10}-{p90}, typical {p50})",
                     f"shape kept within {em:.2f}% of the model's size on average ({e99:.2f}% at the worst 1%)",
                     f"triangle evenness {spread:.0f} (vanilla about 8-18), needle triangles {sliver:.1f}%",
                     f"{islands} UV islands ({unwrap}), {res}px colour + normal maps: " + "; ".join(saved),
                     f"budgets tried: " + ", ".join(f"{t:,} tris {m:.2f}%" for t, m, _ in tried),
                     f"original kept and hidden; {time.time() - t0:.0f} s"]
            if method == 'DIRECT':
                g = (f", gloss map from the model's roughness (specular {self._gloss_stats[0]:.2f}, gloss "
                     f"{self._gloss_stats[1]:.2f})") if self._gloss_stats else ", standard bake (no Principled BSDF)"
                lines.append(f"method: Keep openings (original reduced directly){g}{scaled}")
            elif scaled:
                lines.append(scaled.lstrip("; "))
            for ln in lines:
                print("[FO4 Game-Ready] " + ln)
            if auto and (em > ERR_MEAN_MAX or e99 > ERR_P99_MAX):
                self.report({'WARNING'}, lines[0] + " - the shape still differs more than usual; try Detail: Custom "
                                                    "with more triangles, or a higher Skin resolution for thin parts")
            else:
                self.report({'INFO'}, lines[0] + "; " + lines[1])
            return {'FINISHED'}
        except Exception as e:
            for o in made:
                try:
                    bpy.data.objects.remove(o, do_unlink=True)
                except Exception:
                    pass
            for o in sel:
                o.hide_set(False)
            self.report({'ERROR'}, f"Game-ready build failed: {e}")
            import traceback
            traceback.print_exc()
            return {'CANCELLED'}


classes = (FO4_OT_BuildGameReady,)


def register():
    for cls in classes:
        try:
            bpy.utils.register_class(cls)
        except Exception:
            existing = getattr(bpy.types, cls.__name__, None)
            if existing is not None:
                bpy.utils.unregister_class(existing)
            bpy.utils.register_class(cls)


def unregister():
    for cls in reversed(classes):
        try:
            bpy.utils.unregister_class(cls)
        except Exception:
            pass

try:  # file-name-safe names (2026-12-14: ':' from NIF shape names broke saves/exports on Windows)
    from .path_utils import safe_file_stem as _pu_safe
except Exception:  # pragma: no cover
    def _pu_safe(name, default="Asset"):
        s = "".join("_" if (c in '<>:"/\\|?*' or ord(c) < 32) else c for c in str(name or ""))
        return s.strip().rstrip(". ")[:120] or default
