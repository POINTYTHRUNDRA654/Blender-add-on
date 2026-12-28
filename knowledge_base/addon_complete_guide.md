# Mossy Industries Blender Add-on — Complete Reference for Mossy AI

## 5.7 layout

Press **N** in the 3D Viewport and open the **Fallout 4** tab. Work through
stages 1–9 in order and skip the stages your asset does not need. Use
**10. Game Data (Plugin, NPC, Quest, World)** for plugin work and
**Setup, Tools & Help** for installers and support.

Each stage opens with its main buttons. Below them, **All tools** holds that stage's detailed panels (in the order the work is done), and **More tools** holds rarely used buttons. Setup, Tools & Help keeps its panels directly under it. Where this guide says *Panel > Button*, the panel is inside the stage's All tools section. Buttons that did the same job are now one button with a choice (a dropdown or a mode option); the old button names still work in F3 search and scripts.

| Stage | Main buttons |
|---|---|
| 1. Get a Mesh (Import / Generate) | Game Assets & Library > Import Asset. Use Blender's File > Import for other mesh formats. |
| 2. Inspect & Check | **Inspect Mesh**, **Save Case Report** |
| 3. Clean, Shape & Reduce | **Clean / Repair Mesh**, **Reduce / Decimate (Smart)** |
| 4. UV & Textures | **Setup FO4 Textures**, **AI Upscale / Enhance Texture** |
| 5. Materials & Effects | **Smart Material Setup (Std / HD / Veg / Folder)** |
| 6. Collision | **Generate Collision**, **Set Collision Type**, **Validate Physics Settings** |
| 7. Wind, Rig & Animation | **Prepare Wind (Inspector Auto / All Modes)** |
| 8. LOD | **Generate FO4 LOD Meshes** |
| 9. Export & Package | **Check Before Export**, **Export to Fallout 4 (NIF)** |
| 10. Game Data (Plugin, NPC, Quest, World) | ESP Generator > Generate ESP. Open the other panels for NPCs, quests, cells and settlements. |
| Setup, Tools & Help | Setup & Status > Run Environment Self-Test and Install PyNifly (NIF import/export). |

### What the main tools do

- **Inspect Mesh** checks the selected mesh's shape, UVs, textures and scale.
  **SOLID_3D** is a 3D body without cards. **SOLID_WITH_CARDS** is a 3D body
  with flat cutout cards. **CARDS_ONLY** is made of flat cards. Automatic
  plant wind uses that classification. Use the result to pick collision.
  **Save Case Report** saves a local JSON file with flagged cases. Review it
  before attaching it to a bug report.
- **Reduce / Decimate (Smart)** opens Smart Decimate. **Keep Texture** saves
  a detailed source and bakes from it on each run. Use **F3 > Forget Decimate
  Source** when the current mesh should become the source for the next run.
- **AI Upscale / Enhance Texture** works on the active object's texture.
  For a DDS or PNG on disk, use **4. UV & Textures > Texture Helpers > File...**.
  **AI Upscale Only** enlarges the color map. **Enhance + Normal & Specular**
  can also make normal and specular maps. Real-ESRGAN is optional. The
  upscaler can fall back to Lanczos resizing.
- **Smart Material Setup (Std / HD / Veg / Folder)** offers **Standard FO4
  Material**, **HD PBR (4K + Glow)**, **Vegetation (Alpha Clip + Two-Sided)**
  and **Auto-Load from Texture Folder**.
- **Generate Collision** defaults to **Auto (from Inspect Mesh)**. It
  measures the mesh, chooses a method and reports the detected case. You
  can choose a specific method from the same dialog. Set **Scope** to
  **Active** for one mesh or **Selected** to run that method on the
  selection. Use **Batch** for the existing batch convex hull workflow,
  with each object's collision type or a common type for the selection.
- **Prepare Wind (Inspector Auto / All Modes)** keeps a solid 3D plant's base still and increases
  sway toward its tip. On a solid body with cards, the body stays still
  and the cards flutter. Cards-only plants use leaf-card wind.
- In **NPCs & Creatures**, **Create Procedural Skeleton** offers Carnivorous
  Plant, Tentacle, Quadruped and Flora (Preview Only).
- In **Mesh Helpers**, **Create Mesh from FO4 Assets** offers weapon,
  armor, prop and vegetation presets along with the original item,
  clutter and workshop object lists.
- **Generate FO4 LOD Meshes** makes distance meshes. Use **Merge Selected
  Into One Model** for pieces of a single asset, or leave it off to get
  one set per mesh. Texture choices are **Original Textures, Shrunk
  (like vanilla)**, **One Baked Texture** and **Tree: Trunk + Leaf Cards
  (like vanilla)**. In **Advanced Options**, pick levels and ratios.
  When using one baked texture, mesh methods include **Solid Shell +
  Baked Texture**, **Decimate** and **QuadriFlow Remesh + Smart UV**.
  Turn on **Export NIFs** to write the distance meshes.
- **Export to Fallout 4 (NIF)** offers **Selection (Active or Combined)**,
  **Entire Scene** and **Vegetation NIF (No New Collision)**. Selection
  also offers **Generate Collision Before Export**. Use **Check Before
  Export** to review warnings. Under **Export & Package > All tools >
  More tools**, **Export NIF (Full Pipeline)** offers Static Mesh, Flora /
  Vegetation and Weapon Mesh. The PyNifly copy and save menus in the same
  panel let you select the export type.

Open **Fallout 4 Tutorial**, click **Start Tutorial** and choose
**5.7 Workflow**. **Show Detailed Setup Guide** also walks through the
stages. Mossy is optional.

---

## 1. MAIN PANEL — "Fallout 4 Tutorial"

Open the **Fallout 4 Tutorial** panel for **Start Tutorial**, **Show Help**,
**Show Detailed Setup Guide** and recent notifications.

Use **1. Get a Mesh (Import / Generate) > Game Assets & Library** for
**Convert to Fallout 4 (Full Pipeline)**, which prepares geometry, materials,
textures and optional collision, and for **Prepare External Mesh for FO4**. Use **9. Export & Package** for
the NIF export and validation buttons.

---

## 2. SETUP & STATUS

**Find it under** Setup, Tools & Help > Setup & Status.

**Purpose:** First-run setup and ongoing dependency management.

**Buttons:**
- **Install Core Python Dependencies** — installs pip packages (trimesh, pypdf, etc.)
  into Blender's Python. Run once after first install.
- **Install PyNifly (NIF import/export)** — downloads and installs the PyNifly NIF
  exporter. Required for NIF export on Blender 4.x/5.x.
- **Run Environment Self-Test** — verifies all tools and reports status.
  Green ✓ = ready. Red ✗ = needs action.
- **Restart Blender** — restarts Blender so an installed add-on update takes
  effect (relaunches the same .blend file). This quits Blender, it does
  not hot-reload in place — a confirmation dialog appears first.

**Status shown:**
- PyNifly: installed version
- NVTT / TexConv: path status
- PyTorch: local install status
- Each Python package: [OK] or [MISSING]

**Optional AI panels**
- **1. Get a Mesh > AI: Hunyuan3D-2/2.1** — text/image to 3D mesh. Needs Hunyuan3D model downloaded.
- **1. Get a Mesh > AI: Web Interface (Gradio)** — launches Gradio web UI for AI tools.
- **7. Wind, Rig & Animation > AI: Motion Generation (HY-Motion)** — AI motion/animation from description.

For game assets, set the Fallout 4 Data path in **1. Get a Mesh > Game Assets & Library**.

---

## 3. MESH HELPERS

**Find it under** 3. Clean, Shape & Reduce > Mesh Helpers.

**Purpose:** Fix, optimize, and validate meshes for FO4 compatibility.

**Sections:**

### Prepare & Validate
- **Prepare External Mesh for FO4** (in **1. Get a Mesh > Game Assets & Library**) — the most-used button. Applies transforms,
  renames UV map, sets material, merges doubles, fixes non-manifold edges.
  *Always run this on any imported mesh before export.*
- **Validate Mesh** — checks FO4 limits (65535 verts, UV map present, no
  non-manifold, material exists). Shows warnings with exact counts.
- **Auto-Fix Non-Manifold Edges** — fills holes and merges overlapping vertices.

### Optimize
- **Decimate Mesh** — reduces polygon count. Sets a target face count.
  *Use to stay under the 65535 vert limit.*
- **Smart Decimate / Decimate to FO4 Target** — leave **Keep Texture** on
  to transfer image maps from the original mesh. Each reduction reuses the
  saved full-detail source. It retains usable UVs, including layouts shared by
  different material slots, and bakes each material from its own source faces.
  A layout that needs repair gets a separate **Decimate Bake** UV map. Tiling
  UVs keep their original images. The tool saves the baked PNGs
  in `decimate_bakes` beside the blend, or in the temporary folder for an
  unsaved blend. Use **F3 → Forget Decimate Source** to start from the current
  mesh on the next reduction. Turn off **Keep Texture** for a geometry-only
  reduction.
- **Merge by Distance** — welds overlapping vertices. Use after boolean ops.
- **Smooth Normals (FO4)** — applies Auto Smooth at 60° (FO4 standard).

### Collision tools in stage 6

- **Collision type: Small Mushroom vs Large Mushroom** — *Small Mushroom (no
  collision)* is for little mushrooms the player walks through; nothing is
  built. *Large Mushroom (collision)* is for person- to tree-sized mushrooms:
  Generate Collision gives one hull for the stem and one for the cap, so the
  player can walk under the cap. This works for one-piece mushrooms and for
  hand-built ones made of a separate stem and cap. A mesh named "mushroom"
  that is 64 units or taller is set to Large Mushroom automatically.

- **Generate Collision > Auto (from Inspect Mesh)** — solid meshes get
  the proven Convex Hull rules (one hull per separate clump, mushroom
  stem and cap, the stalk-and-blades case with open leaf ends, tree woody
  core). When none of those apply and the mesh is 2 to 8 separate closed,
  chunky solid pieces (for example three bowls in one mesh), Auto gives
  each piece its own hull, even where one piece sits partly inside
  another's box. The report names the rule that was used.
  A solid body with leaf cards gets the same rules on the body only: the
  cards are left out of the collision. Cards-only meshes get no new
  collision, like vanilla card plants. The explicit methods (Convex Hull,
  Exact Mesh, Multi-Piece Convex, Compound Hulls, From Lowest LOD) are
  still in the same dialog.
  Thin shells, mixed shapes and low-confidence results use the legacy
  convex method and report “not covered yet”. Review the result before
  exporting, especially when an opening needs to stay passable.
- **Generate Collision > Convex Hull (Auto)** — creates a UCX_meshname convex-hull collision
  shape. *Required for static props to be solid in-game.* A convex hull
  seals every concavity shut, so it's wrong for anything with a real
  opening (a cave mouth, a doorway, a tunnel).
- **Generate Collision > Exact Mesh (Openings / Caves)** — creates a UCX_meshname collision shape
  that's an exact triangulated copy of the source mesh, exported triangle for
  triangle as real mesh collision. Openings stay open. Use it instead of
  **Convex Hull (Auto)** whenever the mesh has an opening that must stay
  passable. There is no 255 limit: that is the size of one *section*, and a
  collision holds as many sections as it needs (vanilla goes up to 389).
  It costs more in game than a hull, so the button warns above 10,000
  triangles; reduce the UCX_ mesh if you see that. On a plant the leaves are
  solid too: use **Auto** if only the trunk should be. Needs PyNifly 28.1 or
  newer; with an older one the shape is reduced or hulled as before, and the
  button says so. Collision made before this change must be made again.
- Collision type dropdown: STATIC (immovable), DYNAMIC (can be picked up)
- All collision objects (both buttons above) render as a see-through
  wireframe overlay in the viewport, never as a solid/textured mesh —
  matches every other collision object in the addon, and matters most on
  a Custom Collision mesh, since that one shares its exact geometry (and
  can otherwise look identical to the real visible mesh at a glance).

### LOD and vegetation

Use **8. LOD > Generate FO4 LOD Meshes** for distance meshes.
Use **7. Wind, Rig & Animation > Animation Helpers > Thicken Selected Plane**
for cross cards and other ways to thicken flat planes.

---

## 4. TEXTURE HELPERS

**Find it under** 4. UV & Textures > Texture Helpers.

**Purpose:** Assign, convert, and manage textures for FO4 materials.

**Buttons:**
- Use **Setup FO4 Textures** to create material slots. In **Texture Helpers**,
  install each map and run **Validate Textures**.
- For automatic matching by filename, open **5. Materials & Effects >
  Smart Material Setup (Std / HD / Veg / Folder)** and choose
  **Auto-Load from Texture Folder**.
- For DDS conversion, open **Texture Conversion (NVTT)** under **Texture Helpers**.

**FO4 texture slots:**
- `_d.dds` = Diffuse / Albedo (colour)
- `_n.dds` = Normal map (tangent space, DirectX)
- `_s.dds` = Specular / Smoothness
- `_g.dds` = Glow / Emissive (optional)
- `_e.dds` = Environment map (optional)

**Required settings:** NVTT or TexConv path must be set in External Tools panel.

---

- **Open Up Foliage...** (Realism Lab, plants) — turns a solid mat of ivy or
  bush leaves into bunches you can see through: gaps, vines that run to every
  leaf, and whole leaves from your own cut-out leaf picture (transparent
  background, stem at the bottom). Writes new `_open_d/_n/_s.png` files and
  shows them on a copy of the material; the source files are not changed.
- **UV reversed from the texture? > Check / Flip UV to Match Texture** (UV &
  Texture Kit) — tells you when the UV is mirrored or upside down against the
  painted texture and flips it. Export only warns; it never changes your UV.
- Big bakes ask Windows for free memory first and stop with a message instead
  of closing Blender. If you see it, bake at a smaller size or close programs.

## 5. IMAGE TO MESH

**Find it under** 1. Get a Mesh (Import / Generate) > Image to Mesh.

**Purpose:** Generate a 3D mesh from a 2D image using depth estimation (ZoeDepth).

**Buttons:**
- **Generate Mesh from Image** — loads selected image, runs ZoeDepth to estimate
  depth, creates a displaced mesh. Good for terrain or bas-relief generation.
- **Load Image** — file browser to pick source image.

**Required for depth estimation:** Install ZoeDepth from **Setup, Tools & Help > Setup & Status > Install Tools**.
PyTorch required. Set PyTorch path in Settings if not auto-detected.

---

## 6. ANIMATION HELPERS

**Find it under** 7. Wind, Rig & Animation > Animation Helpers.

**Purpose:** Wind animation for vegetation, skeleton animation helpers.

**Wind setup**

- Use **7. Wind, Rig & Animation > Prepare Wind (Inspector Auto / All Modes)** for plant wind.
- In **Animation Helpers**, **Smart Wind Setup (Auto-Detect)** chooses a
  wind setup for the active object. **Vegetation Wind (Vertex Groups)**
  applies plant wind without an armature. The adjacent weight-paint icon
  runs **Generate Wind Weights**. Zero weight anchors a vertex.
- For an armature action, use **Prepare Wind (Inspector Auto / All Modes) > Wind Bone Animation (Preview / Creature)**.

**Skeleton:**
- **Import FO4 Skeleton** — loads fo4_skeleton.nif into the scene for NPC rigging.
- **Auto Weight Paint** — assigns bone weights based on bone proximity.
- **Enforce Bone Limit** — clamps bone influences to 4 per vertex (FO4 maximum).
- **Normalize Weights** — ensures all vertex weight groups sum to 1.0.

**Settings:**
- Wind strength slider (0.1–2.0, default 0.5)
- Wind direction (usually +Y in FO4 world space)

---

## 7. AUTO-RIGGING (RIGNET)

**Find it under** 7. Wind, Rig & Animation > Animation Helpers > Auto-Rigging (RigNet).

**Purpose:** AI-powered automatic skeleton generation from mesh shape.

**Buttons:**
- **Auto-Rig Mesh** — sends mesh to RigNet, returns a generated skeleton with
  weights. Best for organic shapes (creatures, NPCs).

*Not yet built:* a "Refine Rig" step to adjust RigNet's output and clean up
joints automatically. For now, fix up the generated skeleton by hand in
Edit Mode, or use Animation Helpers → Enforce Bone Limit / Normalize
Weights afterward.

**Required:** RigNet must be installed (auto-fix attempts this). PyTorch required.

**Workflow:**
1. Select mesh in Object Mode
2. Click "Auto-Rig Mesh"
3. Wait 10–60 seconds for AI processing
4. Review skeleton, adjust if needed
5. Use "Enforce Bone Limit" to stay within FO4's 4-bone limit

---

## 8. TEXTURE CONVERSION (NVTT)

**Find it under** 4. UV & Textures > Texture Helpers > Texture Conversion (NVTT).

**Purpose:** Convert textures to DDS format using NVIDIA Texture Tools.

**Buttons:**
- **Convert Selected Image to DDS** — converts active image to DDS BC7 format.
- **Batch Convert Folder** — converts all PNG/TGA in a folder to DDS.
- **BC1 (no alpha)** / **BC3 (with alpha)** / **BC7 (high quality)** — format selector.

**Required settings:** Set NVTT path in External Tools panel:
`D:\blender_tools\nvtt\nvidia-texture-tools-2.1.2-win\bin\nvcompress.exe`

**Note:** TexConv (Microsoft) also works and supports BC7. Both are optional but
at least one is needed for DDS conversion.

---

## 9. ADVISOR (Mossy AI Chat)

**Find it under** 2. Inspect & Check > Advisor.

**Purpose:** Ask Mossy anything about your mesh, mod, or FO4 workflow. All AI
analysis in this addon goes through Mossy — there is no separate remote-LLM
backend.

**How to use:**
1. Enable "Use Mossy as AI Advisor" (Mossy panel) and ensure the Mossy
   desktop app is running
2. Select your mesh in Blender
3. Open the Advisor panel → "Ask Mossy Anything" box
4. Type your question in the text field and click "Ask Mossy"
5. Mossy's answer appears below the field once it responds (runs in the
   background so Blender stays responsive)

There's also **"Ask Mossy for Advice"**, which sends Mossy your scene's
export-readiness report instead of a free-text question — use that for a
general review, the text box for a specific question.

**What Mossy can do:**
- Diagnose why a mesh won't export correctly
- Walk you through any workflow step-by-step
- Explain FO4 NIF structure and limits
- Suggest fixes for specific error messages
- Answer general FO4 modding questions

**Requires:** Mossy desktop app running, "Use Mossy as AI Advisor" enabled.

---

## 10. EXTERNAL TOOLS

**Find it under** Setup, Tools & Help > External Tools.

**Purpose:** Configure paths to external tools used by the addon.

**Tool paths to configure:**
- **FFmpeg** — video/audio conversion. Default: `D:\blender_tools\ffmpeg\...\ffmpeg.exe`
- **NVTT** — NVIDIA Texture Tools for DDS. `D:\blender_tools\nvtt\...\nvcompress.exe`
- **TexConv** — Microsoft texture converter. `D:\blender_tools\texconv\texconv.exe`
- **Havok2FBX / ck-cmd** — animation export. `D:\blender_tools\ck-cmd\`
- **RealESRGAN** — AI image upscaler. `D:\blender_tools\realesrgan\realesrgan-ncnn-vulkan.exe`
- **Instant-NGP** — NeRF/3DGS renderer. `D:\blender_tools\instant-ngp\`
- **UModel** — UE4/UE5 asset extractor (optional)
- **Tools Root** — parent folder for all tools. `D:\blender_tools\`

**Download links:**
- NVTT: github.com/castano/nvidia-texture-tools
- TexConv: github.com/microsoft/DirectXTex (texconv.exe release)
- ck-cmd: github.com/aerisarn/ck-cmd/releases
- RealESRGAN: github.com/xinntao/Real-ESRGAN/releases (ncnn-vulkan)
- FFmpeg: ffmpeg.org/download.html

---

## 11. GAME ASSETS & LIBRARY

**Find it under** 1. Get a Mesh (Import / Generate) > Game Assets & Library.

**Purpose:** Browse and import FO4 game assets and your own mod files.

**Settings to configure first:**
- **FO4 Data Folder** — path to your Fallout 4 Data directory. Example:
  `E:\Steam\steamapps\common\Fallout 4\Data`
- **Mod Output Folder** — where your finished mod files go (the mod root folder)
- **Mesh Library Path** / **Texture Library Path** / **Material Library Path** —
  optional paths for browsing your own asset libraries

**Buttons:**
- **Import Asset** — opens a file browser for NIF, FBX, OBJ, GLB/glTF and images.
- **Scan / Refresh** — indexes assets in your library folders.
- **Check Game Asset Source → Fallout 4** — reports whether the Fallout 4 asset source is available.

**Mod output folder structure (auto-created):**
```
YourMod/
  Data/Meshes/       ← NIF files
  Data/Materials/    ← BGSM files
  Data/Textures/     ← DDS files
  Data/Scripts/      ← Papyrus .pex files
```

---

## 12. EXPORT TO FALLOUT 4

**Find it under** 9. Export & Package > Export to Fallout 4.

**Purpose:** Export meshes to FO4-compatible NIF format.

**Export buttons**

- At stage 9, use **Check Before Export** and **Export to Fallout 4 (NIF)**.
- In **Export to Fallout 4**, shortcuts **Export NIF (Mesh / Selection)**,
  **+ Auto Collision** and **Whole Scene NIF** open the same exporter with
  different options already set. **Export Complete Mod Folder** packages
  the asset. **Export .tri Morphs** offers the direct export with optional
  BodySlide XML or the TRI export pipeline with standard morph settings.
- For BGSM files, use the BGSM tools in **4. UV & Textures > Texture Helpers**.
- Install PyNifly from **Setup, Tools & Help > Setup & Status** for Blender
  4.x/5.x. The legacy Niftools installer is for Blender 3.x.
- The export panel's **Game Version** describes your compatibility target.
  Fallout 4 OG, Next-Gen and AE use NIF 20.2.0.7 / BSVersion 130 / BSTriShape.

**FO4 export limits:**
- Max 65,535 verts per BSTriShape
- Max 65,535 tris per BSTriShape
- Max 4 bone influences per vertex
- UV map must be named "UVMap"
- All transforms applied (scale/rotation = identity)

---

## 13. BATCH PROCESSING

**Find it under** 9. Export & Package > Batch Processing.

**Purpose:** Run FO4 prep and export operations on multiple objects at once.

**Buttons:**
- **Batch Prepare Selected** — runs the full "Convert to Fallout 4" pipeline
  (transforms, triangulate, material, optional collision, validate) on every
  selected mesh, one at a time.
- **Batch Optimize** — runs mesh optimization (cleanup/triangulate) only.
- **Batch Validate** — checks all selected objects and reports issues.
- **Batch Export** — exports each selected mesh as its own NIF.
- **Batch Convert Textures** — converts every selected object's material
  textures to DDS, one object at a time.

**Use case:** You have 20 imported prop meshes. Select all → "Batch Prepare
Selected" → "Batch Export" → done. No need to process each one individually.

---

## 14. AUTOMATION & QUICK TOOLS

**Find it under** Setup, Tools & Help > Automation & Quick Tools.

**Purpose:** One-click workflow shortcuts and automation sequences.

**One-Click Preparation:**
- **Quick Prepare for Export** — UV check, material setup, and validation on
  the active mesh (no geometry changes).

**Quick Presets** (chain the same real steps with per-type defaults, active
object only — not batch):
- **Quick Static Prop** — prep + default-type collision.
- **Quick Vegetation** — prep + vegetation-type collision + Smart Wind Setup.
- **Quick NPC Mesh** — prep only (no static collision — rig to an armature
  separately via Animation Helpers).
- **Full Auto-Pipeline** — the full "Convert to Fallout 4" pipeline (see
  Main Panel). Does not import a file for you — run it on an already-imported
  mesh.

**Save/Load Workflow** — save or load the current *panel settings* (paths,
descriptions, resolution, glow settings) as a named preset. Distinct from
the Preset Library panel's "Save Current Objects", which snapshots selected
objects' transforms/materials instead.

**Auto-Fix Common Issues** and the **Collision Mesh** controls below are
unchanged single-object tools — see their own labels in-panel.

---

## 15. ANIMATION EXPORT (HKX)

**Find it under** 7. Wind, Rig & Animation > Animation Helpers > Animation Export (HKX).

**Purpose:** Export animations to FO4's HKX format using ck-cmd.

**Requires:** ck-cmd configured in External Tools panel.

**Buttons:**
- **Export Animation (HKX)** — exports the active armature's current action as
  FBX, then converts to .hkx via ck-cmd (or Havok2FBX) for use in the
  Creation Kit.
- **Batch Export Animations** — runs the above for every selected armature's
  current action, one at a time (not NLA tracks — switch actions and re-run
  per armature for multiple animations on the same rig).
- **Convert HKX → FBX** — the reverse direction: converts an existing game
  .hkx animation file back to FBX via ck-cmd, so you can inspect or edit it.
  This writes an FBX file; import it into Blender separately (File → Import)
  if you want to edit it as an action.

**Required settings:**
- ck-cmd path: `D:\blender_tools\ck-cmd\ck-cmd.exe` (must be compiled)
- FO4 skeleton must be in the scene for HKX export

**Workflow:**
1. Set up ck-cmd path in External Tools
2. Rig your mesh to FO4 skeleton
3. Create animation in Action Editor
4. Open this panel → "Export Animation (HKX)"
5. Choose output .hkx path

---

## 16. ARMOR & CLOTHING

**Find it under** 7. Wind, Rig & Animation > Armor & Clothing.

**Purpose:** FO4-specific armor/clothing mesh setup.

**Buttons:**
- **Quick FBX Armor Setup (One-Click: Clean + Scale + Auto-Weight)** — the
  main hero button: cleans a malformed FBX armature, fixes import scale,
  loads/reuses the FO4 skeleton, and auto-skins the mesh to it.
- **Assign Biped Slot** — pick an armor type from a dropdown (Helmet, Chest,
  Pauldron L/R, Gauntlet L/R, Boot, Full Body, Cape, Robe, Skirt, …); tags
  the selected mesh(es) with that type's real biped slot(s) — see table below.
- **Auto-Weight Armor** — Blender's built-in automatic weights: select the
  mesh(es) plus an armature (armature active), then run this. Recomputes
  any existing vertex group whose name matches a real bone in the target
  armature, so on a mesh that's already correctly skinned (e.g. imported
  already-weighted from Daz/Marvelous Designer/G3) it can degrade real
  weight data. If any selected mesh already has weight data, a confirmation
  dialog names which piece(s) are at risk before proceeding — click through
  it, or select only unweighted meshes to skip the prompt entirely.
- **Mirror Weights** — Blender's built-in vertex group mirror, left/right,
  mirroring every vertex group on the mesh (not just whichever one happens
  to be active).
- **Export All Selected Pieces (.nif each)** — exports every selected armor
  piece to its own correctly-named NIF (vanilla FO4 armor is always separate
  NIFs per piece, not one merged file). Object names are sanitized for
  filesystem-illegal characters before becoming filenames — PyNifly's own
  "ShapeName:Index" naming (e.g. "Body:0", common on ordinary vanilla FO4
  armor) contains a colon, which NTFS reads as an Alternate Data Stream
  separator; unsanitized, the export would silently succeed while writing
  the real NIF into a hidden stream on an empty, invisible file.

**Biped slot reference** (this addon's own `ARMOR_TYPE_CONFIG` mapping,
used by Assign Biped Slot and the ESP Generator's ARMO/ARMA records):
- Helmet = 30 · Chest = 32 · Gauntlet L = 33, 43 · Gauntlet R = 34, 44
- Boots = 38, 39 · Pauldron L = 40, 41 · Pauldron R = 40, 42
- Cape = 40 · Robe = 32 · Skirt = 32, 45, 46
- Full Body = 32, 33, 34, 38, 39, 40, 41, 42, 43, 44, 45, 46

---

## 17. PRESET LIBRARY

**Find it under** 9. Export & Package > Preset Library.

**Purpose:** Save and recall selected objects' transforms/materials as named,
categorized presets (Mesh, Material, Vegetation, Weapon, Armor, NPC, Item,
World, Workflow, Script). Note: this is *object* data, not panel settings or
tool paths — see Automation & Quick Tools → Save/Load Workflow for saving
panel settings instead.

**Buttons:**
- **Save Current Objects** — saves the selected object(s)' transform,
  vertex/polygon counts, and material names as a named preset.
- **Load Preset** (per recent/popular entry) — restores that preset onto
  the scene.
- **Delete Preset** — removes a saved preset.
- **Export Presets** — bundle every saved preset into one portable JSON
  file for backup/sharing between machines.
- **Import Presets** — load presets from a bundle written by Export Presets.

**Use case:** Back up your whole preset library before reinstalling Blender,
or share a set of vegetation/armor presets with someone else.

---

## 18. ADD-ON INTEGRATIONS

**Find it under** Setup, Tools & Help > Add-on Integrations.

**Purpose:** Connect and control other Blender addons and external tools.

**Supported integrations:**
- **PyNifly** — NIF exporter status and version
- **Niftools** — legacy NIF addon status (Blender 3.6 LTS)
- **Daz Importer** — DAZ Bridge/Diffeomorphic status
- **Mesh2Rig** — auto-rigging from mesh
- **UE4/UE5 Importer** — Unreal asset import tools

**Buttons:**
- **Check Integration Status** — verifies each integration is installed and working
- **Open Integration Settings** — opens the settings for a specific integration

---

## 19. DESKTOP TUTORIAL APP

**Find it under** Setup, Tools & Help > Desktop Tutorial App.

**Purpose:** Connects Blender to the Mossy desktop tutorial application.

**Connection settings:**
- **Server Port** — TCP port for Mossy ↔ Blender communication (default: 9999)
- **AI Port** — port for Mossy's local LLM (default: 5000)
- **Token** — authentication token (auto-generated, copy into Mossy desktop settings)

**Buttons:**
- **Quick Connect to Mossy** — tests bridge, AI, and server. Shows status for each.
- **Start Server** — starts the TCP listener so Mossy can send commands to Blender.
- **Stop Server** — stops the TCP listener.
- **Generate New Token** — creates a new auth token for security.
- **Copy Token** — copies token to clipboard for pasting into Mossy desktop app.

**Status indicators:**
- Bridge ✓ = Mossy desktop app is running and reachable
- AI ✓ = Mossy's local LLM is responding (port 5000)
- Server ✓ = Blender is listening for Mossy commands (port 9999)

---

## 20. DIAGNOSTICS & HEALTH

**Find it under** 2. Inspect & Check for Scene Diagnostics, or Setup, Tools & Help > Setup & Status for add-on health.

**Purpose:** System health check and auto-repair.

**Buttons:**
- **Run Diagnostics** — comprehensive check of all modules, operators, tools, and
  paths. Outputs a full report to the System Console (Window → Toggle System Console).
- **Auto-Fix Issues** — attempts to repair common problems automatically:
  - Re-imports failed modules
  - Clears stale tool path cache
  - Retries PyNifly installation
  - Refreshes AI tool status
- **Clear Tool Path Cache** — forces the addon to re-search for tools next startup.

**Reading the diagnostic report:**
- ✓ = healthy
- ✗ = failed / missing (click Auto-Fix to repair)
- ⚠ = warning (works but sub-optimal)
- · = informational (not an error)

**Common fixes from diagnostics:**
- Module failed → Auto-Fix usually resolves it (lazy-loaded AI modules)
- Tool path not found → set correct path in External Tools panel
- PyNifly missing → Setup, Tools & Help > Setup & Status > Install PyNifly (NIF import/export)

---

## 21. OPERATION LOG

**Find it under** Setup, Tools & Help > Operation Log.

**Purpose:** History of all operations run in this session.

Shows a scrollable list of every action taken (imports, exports, installs, etc.)
with timestamps. Useful for debugging "what did I just do?" situations.

**Buttons:**
- **Clear Log** — clears the current session log.
- **Export Log** — saves the log to a text file.

---

## 22. MOSSY (Quick Connect Panel)

**Purpose:** One-click connection to Mossy desktop app and status display.

**Button: Quick Connect to Mossy**
Tests three things simultaneously:
1. Bridge connection (port 21337) — is Mossy desktop running?
2. AI/LLM (port 5000) — is the local AI responding?
3. TCP server (port 9999) — is Blender listening for commands?

Reports pass/fail for each. If all three pass, full AI assistance is active.

**Status fields shown after connecting:**
- Bridge status message (version number)
- LLM status (port/timeout info if failing)
- Server status (running/stopped)
- **Token** — the auth token. Copy this into Mossy desktop app's Blender settings.

**If AI/LLM fails:** The Mossy LLM (Nemotron) uses port 5000. If it shows
"timed out" the LLM service isn't running. Start Mossy desktop app, go to its
AI section, and start the Nemotron service.

---

## 23. NPCs & CREATURES *(v5.2)*

**Find it under** **7. Wind, Rig & Animation > NPCs & Creatures** for animation. Open **10. Game Data (Plugin, NPC, Quest, World) > NPCs & Creatures** for records and skeleton builders.

**Purpose:** AI-assisted NPC and creature animation generation.

**Main field: "Describe what the NPC/creature does"** — type natural language
like "idle breathing guard stance" or "creature charge rush attack".

**Quick Pick presets** (click to fill the description):
- Movement: Idle, Crouch, Slide, Dodge
- Cover: Hide, Lean Left, Lean Right, Peek
- Combat Hand-to-Hand: Jab, Cross, Kick, Combo
- Sneak: Sneak idle, Attack front/back/side
- Reactions: Hit react, Stagger, Death forward, Epic death
- Creature: Charge, Pounce, Bite, Roar
- Social: Wave, Point, Shrug, Surrender
- Power Armor: PA Walk, PA Punch, PA Slam, PA Stomp

**Buttons:**
- **Full Pipeline (Build Skeleton + Animate)** — generates skeleton AND animations
  from description. Best for new NPC meshes.
- **Generate Animations** (requires armature selected) — adds animations to existing
  skeleton. Mesh must have an armature modifier.

**Keywords guide:** idle/stand/crouch, cover/lean/peek, punch/jab/kick/block,
sneak/stealth, hit/stagger/death, creature/charge/pounce/bite, wave/point/shrug

---

## 24. WEAPONS *(v5.2)*

**Find it under** 7. Wind, Rig & Animation > Weapons.

**Purpose:** AI-assisted weapon mesh setup and animation.

**Main field: "Describe your weapon"** — type e.g. "10mm pistol handgun" or
"combat knife blade melee".

**Quick Pick presets:**
- Firearms: 10mm Pistol, Pipe Pistol, Combat Rifle, Hunting Rifle, Shotgun, Launcher
- Melee: Combat Knife, Baseball Bat, Pipe Wrench, Frag Grenade

**Keywords auto-set up the correct rig and animations:**
- pistol/handgun/revolver → Pistol rig + reload + slide action animations
- rifle/assault/sniper → Rifle rig + reload + bolt action
- shotgun/launcher → Heavy weapon animations
- knife/blade/sword/bat → Melee swing + power attack
- grenade/molotov/thrown → Throw release arc animation

**Buttons:**
- **Full Pipeline: Rig + Animate** (needs mesh selected) — attaches FO4 weapon
  skeleton and generates fitting animations in one step.
- **Auto-Rig Only** — just attaches skeleton, no animation generation.
- **Generate Animations** (needs armature) — adds weapon animations only.

---

## 25. GLOW & SPORE EFFECTS *(v5.2)*

**Find it under** 5. Materials & Effects > Glow & Spore Effects.

**Purpose:** Animated glow effects and spore particle systems for vegetation/creatures.

**Settings:**
- **Color** — glow colour picker (RGB)
- **Speed** — animation speed multiplier (0.1–5.0)
- **Strength** — glow intensity (0.1–10.0)
- **Describe the effect** — natural language e.g. "pulsate heartbeat bioluminescent"
- **Output Folder** — where Papyrus scripts and baked textures are saved

**Quick Picks:**
- Light: Pulse, Breathe, Flicker, Aurora
- Spore: Spore Cloud, Toxic Puff, Mushroom, Rainbow

**Buttons:**
- **Apply Glow Effect** (needs mesh) — generates a glow material and keyframe
  animation for every effect type. The Papyrus script is only generated for
  the **Spore** effect type, and only when an Output Folder is set — Pulse/
  Breathe/Flicker/Aurora/Rainbow get the material + animation only.
- **Manual Settings** — opens glow settings without AI description.
- **Bake _g Sequence** — renders the glow animation to a _g.dds texture sequence.

---

## 26. CK CELL EDITOR *(v5.2)*

**Find it under** 10. Game Data > CK Cell Editor.

**Purpose:** Import, edit, and export Creation Kit cell layouts directly in Blender.

**Import section:**
- **Check ESP/ESM Cell File** — validates that a chosen .esp/.esm/.esl file
  exists and has the right extension, then points you at the working import
  path below. It does **not** parse the file's cell/REFR data itself (that
  needs a full Bethesda record parser this addon doesn't bundle yet) — despite
  the button once being labeled "No xEdit needed", xEdit CSV export below is
  currently the only way to actually get cell layout data into Blender.
- **Import from xEdit CSV** — imports a CSV exported from xEdit/FO4Edit. This
  is the real, working import path. Get CSV by: open FO4Edit → find cell →
  right-click → Copy as CSV → save.

**Edit section:**
- **Prepare Cell for Editing** — sets up scene for editing (layers, snapping grid).

**Export section:**
- **Export Cell NIF + ESP** — exports edited cell as NIF meshes + updated .esp plugin.
- **Export Single Object** — exports just the selected object as a NIF for use in CK.

**Workflow:**
1. In FO4Edit: find your cell → right-click → Copy as CSV → save the file
2. Click "Import from xEdit CSV" → select that CSV
3. Edit objects in Blender (move, replace, add)
4. Click "Export Cell NIF + ESP" → select output folder
5. Open Creation Kit → load your .esp to see the changes

---

## 27. ESP GENERATOR *(v5.2)*

**Find it under** 10. Game Data > ESP Generator.

**Purpose:** Auto-generate ESP plugin records for your meshes (no Creation Kit needed).

**Settings:**
- **Plugin Name** — name of the .esp file to create (e.g. "MyMod")
- **Author** — your name (stored in .esp header)
- **Output Folder** — where the .esp file is saved
- **Also write xEdit script (.pas)** — generates a Papyrus AutoScript for FO4Edit

**Supported record types:** STAT (static), FLOR (flora), ACTI (activator),
WEAP (weapon), ARMO (armor), MISC (misc item), LIGH (light)

**Workflow:**
1. Select the mesh objects you want to become game objects (must be MESH type)
2. Set Plugin Name, Author, and Output Folder
3. Click **"Generate ESP"** (button shows count of selected meshes)
4. The .esp + optional .pas script are created in the Output Folder
5. Copy .esp to your FO4 Data folder, enable in mod manager

**Note:** The addon uses the object name as the editor ID. For armor meshes
(ARMO), a companion ARMA (armor addon) record is generated automatically and
linked via a real in-file FormID, so the exported armor has a working model
link rather than pointing at FormID 0.

---

## 28. AI TEXTURE GENERATOR *(v5.2)*

**Find it under** 4. UV & Textures > AI Texture Generator.

**Purpose:** Generate new FO4-ready texture sets from text description using AI.

**Settings:**
- **Base Name** — filename prefix for the generated textures (e.g. "rusted_barrel")
- **Description** — text prompt for the texture (e.g. "rusted iron metal corroded orange")
- **Resolution** — output texture size (512 / 1024 / 2048)
- **Output Folder** — where generated DDS files are saved

**Quick Picks** (click to fill description):
Rusted Iron, Worn Wood, Concrete, Leather, Circuit Board, Vault Wall, Tree Bark, Brick Wall

**Button: Generate Texture Set (diffuse + normal + spec)**
Generates three textures:
- `basename_d.dds` — diffuse/albedo
- `basename_n.dds` — normal map
- `basename_s.dds` — specular

Tick **Apply to active mesh** first to also put the three maps on the active mesh's material (this was the separate "Generate + Apply Texture" button before 5.7).

**How generation actually works:** tries Mossy's AI texture endpoint first
(needs the Mossy desktop app running and reachable); if that's unavailable or
fails, silently falls back to a NumPy/Pillow procedural noise texture colored
from keywords in your description — no PyTorch, Hunyuan3D, or diffusers
involved at all. The success message tells you which one happened ("Mossy
generated texture set..." vs "Procedural texture generated...") — check it if
the result looks too simple, since procedural output is a rough placeholder,
not real AI generation.

---

## 29. BATCH EXPORT & PRESETS *(v5.2)*

**Find it under** 9. Export & Package > Batch Export & Presets.

**Purpose:** Batch export multiple objects and manage workflow presets.

**Batch Export settings:**
- **Output Folder** — where NIF files are saved
- **Apply FO4 Prep** checkbox — run Prepare mesh before each export

**Button: "Export N Objects as NIFs"** (shows count of selected mesh objects)
Exports each selected mesh as its own NIF file. Object name becomes filename.

**LOD section:**
- **Auto LOD1/2/3 for Selected** — generates LOD levels for all selected meshes
  at once. Creates LOD0/1/2/3 NIF files for each.

**Workflow Presets section:**
- **Save Current Settings** — saves all current panel settings as a preset.
- **Load Preset** — applies a previously saved settings preset.

---

## 30. SETTLEMENT WORKSHOP *(v5.2)*

**Find it under** 10. Game Data > Settlement Workshop.

**Purpose:** Turn meshes into FO4 Settlement Workshop buildable items —
including a one-click path from a raw Blender selection all the way to a
ready-to-run xEdit script.

**Snap Points section:**
- **Add Snap Points (Auto-Detect)** — analyzes mesh geometry and places
  SNAP_ORIGIN and SNAP_WALL markers at logical connection points.

**Performance Budget section:**
- **Check Budget** — evaluates mesh against Workshop performance guidelines
  (triangle count, draw calls, texture resolution).

**COBJ / Workshop Menu Stubs section (NIFs already exported by hand):**
- **Plugin** field — your mod's .esp name
- Category buttons: STRUCTURES, FURNITURE, POWER, FOOD, DEFENSE, LIGHTING,
  DECORATIONS, STORES, MISC
- Click any category button with meshes selected to generate an xEdit
  script that creates a linked STAT (the placeable object) + COBJ (the
  free crafting recipe that builds it) for each selected mesh, assuming
  matching NIFs already exist at `Meshes\<object name>.nif`.

**Batch: Selection → Workshop Mod section (recommended — does everything):**
- **Output Folder** — your FO4 Data folder (defaults to the addon's FO4
  Data Folder setting if left blank)
- **Category** — one workshop menu category applied to the whole batch.
  Each category maps to a real, verified pair of Fallout4.esm keywords
  (workbench type + recipe filter) confirmed by parsing Fallout4.esm
  directly and cross-checking a real published workshop mod's records —
  e.g. Decorations uses `WorkshopWorkbenchTypeDecorations` +
  `WorkshopRecipeFilterDecor`, the same pattern vanilla items like the
  basketball hoop and lawn flamingo use. No manual keyword lookup needed.
- **Generate Collision** — adds a convex-hull collision mesh per object
  before export (skipped automatically for grass/mushroom-type meshes)
- **Sub-Category Override** — optional; only needed to pick a more
  specific sub-category than the plain category default (e.g.
  `WorkshopRecipeFilterDecor02Misc` instead of the general
  `WorkshopRecipeFilterDecor`). Leave blank to use the category default.
- **Export N Object(s) as Workshop Objects** — for every selected mesh:
  generates collision (optional), exports the NIF, exports its BGSM +
  textures, then writes one `manifest.json` and one xEdit `.pas` script
  covering the whole batch, all under
  `<Output Folder>\_WorkshopBatch\<plugin name>\`

**Running the generated script:** open your copied template ESP in
FO4Edit so it's loaded in the tree, select that file (or any record in
it), right-click → **Apply Script...** → pick the generated `.pas` file.
The script adds the STAT+COBJ records directly into your selected file —
it does not create a new blank plugin.

**Workflow (batch path):**
1. Select all the meshes for the batch (e.g. every plant in the scene)
2. Set Output Folder and Category (sub-category override is optional)
3. Click "Export N Object(s) as Workshop Objects"
4. Open your template ESP in xEdit, select it, Apply Script → the
   generated `.pas` file
5. Enable the ESP in your mod manager — the objects are now free,
   placeable settlement decorations

---

## 31. COMPATIBILITY CHECKER *(v5.2)*

**Find it under** 10. Game Data > Compatibility Checker.

**Purpose:** Scan your mod for conflicts with popular FO4 overhauls.

**Settings:**
- **FO4 Data Folder** — path to FO4 Data directory (for reading other mods' assets)

**Button: Run Full Compatibility Scan**
Checks selected meshes against known conflicts:
- CBBE body compatibility (armor biped slot conflicts)
- Bone naming issues (must match FO4 skeleton exactly)
- Scale/unit issues
- Naming convention violations
- AWKCR (Armor and Weapon Keywords) slot conflicts

**Results** printed to System Console (Window → Toggle System Console).
Checks: skeleton compat, scale, naming, CBBE, AWKCR, slot conflicts.

**AWKCR check specifics:** only runs when `AWKCR.esp` is found in the scanned
FO4 Data Folder. It compares the biped slots of every selected mesh tagged
with an armor type (via Armor & Clothing → Assign Biped Slot, or set by
other armor tooling) and flags any slot claimed by more than one object.
Meshes with no armor type tagged are skipped, and if AWKCR.esp isn't found
this check silently contributes no results (the rest of the scan still runs).

---

## 32. DIALOGUE TREE EDITOR *(v5.2)*

**Find it under** 10. Game Data > Dialogue Tree Editor.

**Purpose:** Visual node-based NPC dialogue tree editor inside Blender.

**Workflow:**
1. Click **"New Dialogue Tree"** — creates a node group in Blender's Node Editor
2. Open **Node Editor** (top bar → Editor Type → Shader Editor, then switch to
   "FO4 Dialogue Tree" type)
3. Add FO4DialogueNode nodes — connect them to form conversation branches
4. Set topic text, conditions, and player responses on each node
5. Click **"Export JSON + xEdit"** — generates:
   - dialogue.json (for reference)
   - A Papyrus AutoScript .pas file for FO4Edit

**Trees:** The panel shows count of existing dialogue trees in the scene.

---

## 33. WEATHER & INTERIOR *(v5.2)*

**Find it under** 10. Game Data > Weather & Interior.

**Purpose:** Add FO4-style weather particle systems and interior lighting.

**Weather Particle Systems** — click type button to add to scene:
- **Rain** — falling rain particles
- **Snow** — snow flurry particles
- **Ash** — ashfall (wasteland / volcanic areas)
- **Rad Storm** — radioactive storm particles (green-tinted)
- **Fog** — ground fog volume
- **Blizzard** — heavy snow + wind particles

**Interior Cell Helpers** — auto-place lights above floor surfaces:
- **Warm** — warm tungsten interior lighting
- **Cool** — cool fluorescent lighting
- **Vault** — vault-tec fluorescent (blue-white)
- **Neon R / Neon B** — neon sign lighting (red / blue)
- **Candle** — flickering candle point lights
- **Rad** — radioactive ambient glow

**Button: Add Room Snap Grid** — places a snapping grid at floor level for
precise interior object placement.

---

## 34. NAVMESH GENERATOR *(v5.2)*

**Find it under** 10. Game Data > NavMesh Generator.

**Purpose:** Generate and validate FO4-compatible navigation meshes for AI pathing.

**FO4 NavMesh limits:**
- Maximum 32,767 vertices
- Maximum 16,384 triangles
- Must be ALL triangles (no quads)
- Must be manifold (no holes or non-manifold edges)

**Button: Generate NavMesh from Selected**
Creates a NavMesh from selected mesh objects. Auto-triangulates and validates.
Automatically skips collision (UCX_) objects, the SS2 Plot Builder's
boundary-guide reference box/arrow, and hidden objects — none of those are
real walkable geometry, so a selection or "no selection = whole scene"
generation run won't accidentally sweep them in. Follows the true terrain
shape (ramps, stairs, uneven/natural ground) rather than flattening it —
each walkable face keeps its real shape, only nudged up slightly to avoid
z-fighting, so adjacent faces stay exactly welded together into one
continuous surface instead of tearing into disconnected islands with open
edges on non-flat ground.

**Validate button** (requires active mesh):
- Checks triangle count, vertex count, manifold status
- Reports any limit violations

**Decimate button** — reduces NavMesh complexity if over limits.

**Cover Markers section:**
- **Left Cover / Right Cover** — places a cover marker empty at the 3D
  cursor position (move the cursor there first — Shift+Right-Click in the
  viewport — it's not placed on the selected face automatically)
- **Edge Cover** — same, tagged as edge/ledge cover (for lean-out)
- **Clear** — removes cover marker(s): the selected ones if any tagged
  markers are selected, otherwise every cover marker in the scene

**Workflow:**
1. Build or import your level geometry
2. Select floor/ground surfaces
3. Click "Generate NavMesh from Selected"
4. Validate — fix any issues
5. Add cover markers at walls
6. Export via 9. Export & Package > Export to Fallout 4 (NIF) includes NavMesh BSTreeShape

---

## 35. MESH TOOLS (PYMESHLAB)

**Find it under** 3. Clean, Shape & Reduce > Mesh Tools (PyMeshLab).

**Purpose:** High-quality mesh repair, optimization, and splitting via PyMeshLab.

**If PyMeshLab is not installed:**
Open **Setup, Tools & Help > Setup & Status**, then click **Install MeshLab Simplifier (recommended for LODs)**.

**Tools available after install:**

### One-Shot Pipeline
- **Clean & Reduce** — runs repair + decimate in one step. Best for imported meshes
  that need both cleaning and polygon reduction. Settings: target poly count.

### Repair
- **Repair Mesh** — removes duplicate faces, fixes inverted normals, closes small
  holes, removes degenerate triangles. Use on imports with bad geometry.

### Reduce (LOD Quality)
- **Decimate Mesh** — reduces polygon count while preserving shape better than
  Blender's built-in Decimate modifier. Uses quadric error metrics.
  *Use for high-quality LOD generation.*

### Split Into Parts
- **Split by Components** — splits a single mesh object into separate objects
  by connected component. Useful for imported meshes where parts are joined.

**Settings:**
- **Target Poly Count** (for Decimate) — how many faces to reduce to
- **Repair aggressiveness** — how aggressively to fix geometry errors

**Credits:** PyMeshLab by CNR-ISTI VCLab (MIT license).

---

## 36. SS2 PLOT BUILDER *(v5.2)*

**Find it under** 10. Game Data > SS2 Plot Builder.

**Purpose:** Build custom (non-vanilla-asset) Sim Settlements 2 plot
structures — real plot sizes, real construction levels/stages, and
decoration placement — directly in Blender, then export a ready-to-run
hand-off package for the user's existing Creation Kit / xEdit finishing
workflow (specifically the real `SS2_ImportStageData.pas` script from the
official "Add-on Maker's Toolkit for Sim Settlements 2"). This addon does
NOT replace that toolkit or Creation Kit — it produces exactly the files
those tools already expect, so nothing has to be hand-placed or
hand-typed.

**Boundary Guide section:**

- **Front Direction** dropdown (-Y/+Y/-X/+X) — which local axis the guide's
  arrow points along. Default -Y is a best guess, not independently
  confirmed against a real SS2 plot marker — recommend a visual check in
  CK before relying on it for a release.
- Size buttons (**1x1 / 2x2 / 3x3 / Interior**) — adds a wireframe box at
  world origin sized to the real measured footprint for that plot size,
  plus a single-arrow empty marking the front, as a build-only reference
  (never exported). Real dimensions (Blender meters): 1x1 ≈
  3.66×3.00×2.36m, 2x2 ≈ 7.31×6.00×3.66m, 3x3 ≈ 10.97×9.57×5.94m,
  Interior ≈ 3.72×5.49×3.66m — measured from the real SS2 toolkit's own
  Navcut NIFs via PyNifly, not guessed.

**Stage Tagging section:**

- **Level** (1-3) / **Stage** (any positive integer, order matters, gaps
  are fine) / **Final Stage of Level** checkbox
- **Tag Selected as Plot Stage** — tags every selected mesh object with the
  chosen level/stage/final. Select ALL of a stage's pieces at once and tag
  them together with the same Level/Stage/Final — this is the normal case,
  since real SS2 buildings are kit-bashed from many separate pieces (walls,
  floor, roof, etc.); every piece sharing one (Level, Stage) combines into
  a single NIF at export, exactly like Sim Settlements' own SCOL system.
  Exactly one stage per level must be marked Final (the level's last/
  completed model); all others are intermediate construction stages,
  exported first-to-last in stage order.
- A read-only summary below lists every tagged object grouped by level (the
  Final-tagged one marked with `*`) so the whole plan is visible before
  exporting.

**Spawn Markers section (decoration/furniture placement):**

- **Level / Stage Start / Stage End** — Stage Start/End are the raw stage
  numbers from Stage Tagging above (0 = blank = spawns at the level's
  final stage / exists for one stage only, matching the real
  `SS2_ImportStageData.pas` Spawns.csv convention).
- **Add Spawn Marker at Cursor** — adds an Empty at the 3D cursor. Select
  it to edit its fields directly in this panel: **Form EditorID** (the
  target Static/MiscItem EditorID you want spawned — this addon has no
  game-wide EditorID database to resolve against, so type the exact real
  EditorID yourself), plus an **Advanced** box for Type/Vendor
  Type/Vendor Level/Owner #/Spawn Name/Requirements (all optional, matching
  every real column in the Spawns.csv schema).
- A marker with a blank Form EditorID is silently skipped at export time
  (reported in the console), not treated as an error.

**Export Plot section:**

- **Prefix** — short prefix for generated EditorIDs and the
  Meshes/Textures/Materials subfolder (e.g. `MyPrefix`)
- **Plan Name** — this building plan's name (used in EditorIDs and output
  filenames)
- **Build Material** — a custom building-material Static/SCOL EditorID, or
  `default` for none (goes on row 1 of Models.csv)
- **Output Folder** — your FO4 Data-folder root
- **Export Plot** button — for every tagged stage, in level/stage order:
  generates collision (same exact-geometry, Havok-material-correct
  collision as 6. Collision > Generate Collision > Exact Mesh (Openings / Caves), which is also what makes
  CK's own automatic navmesh generation work correctly for a walkable
  roof), exports the NIF + BGSM + textures, then writes:
  - `<PlanName>_Statics.pas` — an xEdit script that creates one Static
    record per exported stage NIF (EditorIDs follow
    `<Prefix>_<PlanName>_L<level>_C<stage>`, `_Final` for each level's
    last stage)
  - `<PlanName>_Models.csv` — the real Models.csv format `SS2_ImportStageData.pas`
    expects (row 1 = build material or `default`; rows 2-4 = Level 1-3
    stage EditorIDs in order)
  - `<PlanName>_Spawns.csv` — the real 16-column Spawns.csv (only written
    if at least one spawn marker has a Form EditorID set)
  - `README_NextSteps.txt` — the exact hand-off steps (below)
- **Safe to click Export Plot again** — re-exporting after already
  generating collision once (e.g. touching up the build and exporting
  again) regenerates each stage's collision fresh and correctly ignores
  the previous run's own `UCX_` collision objects, rather than mistaking
  them for additional plot content.

**Hand-off workflow (after clicking Export Plot):**

1. In FO4Edit, open your plugin, select it, right-click → **Apply
   Script...** → the generated `<PlanName>_Statics.pas`. This creates the
   Static records the next step needs.
2. Still in FO4Edit, run **SS2_ImportStageData.pas** (from your Add-on
   Maker's Toolkit) pointed at the generated Models.csv (and Spawns.csv,
   if written). Pick the real Plot Type/Subtype/Theme keywords in that
   script's own dialog — this addon does not duplicate that picker, since
   the real tool already handles it.
3. Open Creation Kit only to finalize: navmesh (auto-generates correctly
   off the real collision already baked into each exported NIF), plot
   keywords if not already set in step 2, and testing.

**Not included in this pass (by design):** Plot Type/Subtype/Theme keyword
selection (handled by `SS2_ImportStageData.pas`'s own dialog) and Skins /
City Plan-scope tooling (different scope than single-plot Building Plan
authoring).

---

## COMPLETE WORKFLOW GUIDES

### A. Import a Daz Studio asset and export a NIF

1. Export FBX from Daz and open **1. Get a Mesh (Import / Generate) > Game
   Assets & Library > Import Asset**. For a .duf or .dsf file, use the Daz
   importer in Blender's **File > Import** menu if you have one installed.
2. Select the mesh and use **2. Inspect & Check > Inspect Mesh**.
3. If cleanup is needed, use **3. Clean, Shape & Reduce > Clean / Repair Mesh**.
4. Assign textures manually in **4. UV & Textures > Texture Helpers**, or
   choose **Auto-Load from Texture Folder** in stage 5's **Smart Material Setup**.
5. Use **9. Export & Package > Check Before Export**, then
   **Export to Fallout 4 (NIF)** and choose the output path.

### B. Vegetation or tree mod

1. Import or model your trunk and leaf cards. Use **2. Inspect & Check > Inspect Mesh**.
2. If the trunk needs prep, use **Game Assets & Library > Prepare External Mesh for FO4**.
   To thicken leaf planes, use **7. Wind, Rig & Animation > Animation Helpers >
   Thicken Selected Plane**. Choose Cross Card and a count of 2–4.
3. For cutouts, apply a leaf alpha texture. Choose **Vegetation (Alpha Clip +
   Two-Sided)** in stage 5's **Smart Material Setup**.
4. If needed, create collision under **6. Collision > Generate Collision**.
5. Select the plant and use **7. Wind, Rig & Animation > Prepare Wind (Inspector Auto / All Modes)**.
6. Use **8. LOD > Generate FO4 LOD Meshes** for distance meshes.
7. Use **9. Export & Package > Export to Fallout 4 (NIF)** and choose
   **Vegetation NIF (No New Collision)**.

### C. Static prop (sign, barrel, furniture, etc.)

1. Model or import the prop and use **2. Inspect & Check > Inspect Mesh**.
2. Clean the mesh in stage 3 and set up textures and materials in stages 4 and 5.
3. Use **6. Collision > Generate Collision** to create a UCX_ collision shape.
4. Run **9. Export & Package > Check Before Export** and fix the warnings.
   Then use **Export to Fallout 4 (NIF)**.

### D. NPC or creature mesh

1. Import the mesh (FBX from Daz or OBJ). Inspect and prepare the mesh in stages 2 and 3.
2. Open **7. Wind, Rig & Animation > Animation Helpers**. Use **Import FO4
   Skeleton** or the **Auto-Rigging (RigNet)** panel.
3. Paint weights or click **Auto Weight Paint**. Use **Enforce Bone Limit** to
   cap weights at four bone influences per vertex.
4. For shape keys, use **9. Export & Package > Export to Fallout 4 > Export .tri Morphs**.
5. Use **9. Export & Package > Export to Fallout 4 (NIF)**.

### E. Settlement workshop item

1. Model or import the prop. Inspect and clean it, then use **6. Collision >
   Generate Collision**.
2. Export the mesh to your mod folder in **9. Export & Package**.
3. Open **10. Game Data > Settlement Workshop**. Use **Add Snap Points
   (Auto-Detect)** and **Check Budget** as needed.
4. Set **Plugin** and click the item's category to generate Workshop stubs.
   Review the ESP in xEdit.

### F. First mod from scratch

1. Open **Setup, Tools & Help > Setup & Status**. Run **Run Environment Self-Test**
   and install PyNifly if needed. Set any tool paths under **External Tools**.
2. Set your game and output paths in **1. Get a Mesh > Game Assets & Library**.
   Model or import a mesh.
3. Use **Fallout 4 Tutorial > Start Tutorial > 5.7 Workflow** for stages 2–8.
4. Export the NIF in stage 9. Use **Export to Fallout 4 > Export Complete Mod
   Folder** to package a mod folder and check its files.

---

## COMMON PROBLEMS AND FIXES

| Problem | Fix |
|---------|-----|
| Panel not showing | Press N in 3D Viewport → click "Fallout 4" tab |
| NIF export fails, PyNifly error | Setup, Tools & Help > Setup & Status > Install PyNifly (NIF import/export) |
| "65535 vertex limit exceeded" | 3. Clean, Shape & Reduce > Reduce / Decimate (Smart) |
| Non-manifold edge error | 3. Clean, Shape & Reduce > Clean / Repair Mesh |
| DDS conversion fails | External Tools → set NVTT or TexConv path |
| Mossy Bridge not reachable | Open Mossy desktop app first, then Quick Connect |
| Mossy LLM timed out (port 5000) | In Mossy desktop app, start the Nemotron/LLM service |
| Module failed in diagnostics | Setup, Tools & Help > Setup & Status > Auto-Fix Issues |
| Texture not showing in Blender | Enable DDS add-on: Edit → Preferences → Add-ons → "DDS" |
| Wrong scale in-game | Ctrl+A → Apply All Transforms before export |
| Animation won't export (HKX) | Set ck-cmd path in External Tools; ck-cmd must be compiled |
| No UV map error | Edit Mode → select all → U → Smart UV Project |
| Weights wrong after rigging | 7. Wind, Rig & Animation > Animation Helpers > Normalize Weights and Enforce Bone Limit |
| Instant-NGP not building | Start Mossy desktop app and run Auto-Fix (Mossy handles CMake) |
| PyMeshLab not installed | Setup, Tools & Help > Setup & Status > Install MeshLab Simplifier |

---

## TOOL PATH QUICK REFERENCE

| Tool | Default Location |
|------|-----------------|
| NVTT | `D:\blender_tools\nvtt\nvidia-texture-tools-2.1.2-win\bin\nvcompress.exe` |
| TexConv | `D:\blender_tools\texconv\texconv.exe` |
| FFmpeg | `D:\blender_tools\ffmpeg\...\bin\ffmpeg.exe` |
| ck-cmd | `D:\blender_tools\ck-cmd\` (folder) |
| RealESRGAN | `D:\blender_tools\realesrgan\realesrgan-ncnn-vulkan.exe` |
| Instant-NGP | `D:\blender_tools\instant-ngp\` (compiled .exe inside) |
| PyTorch | `D:\PyTorch\` |

---

## FO4 TECHNICAL REFERENCE

**NIF version:** 20.2.0.7, UserVersion 12, BSVersion 130

**Key NIF nodes:**
- BSFadeNode (root), BSTriShape (mesh), BSLightingShaderProperty (material)
- BSShaderTextureSet (texture list), bhkCollisionObject + bhkRigidBody (physics)
- NiControllerSequence (animation)

**Mesh limits:**
- 65,535 verts/tris per BSTriShape
- 4 bone influences per vertex maximum
- UV map named exactly "UVMap"
- All transforms applied before export

**Texture naming:**
- `textures/[path]/name_d.dds` — diffuse
- `textures/[path]/name_n.dds` — normal (DirectX, Y-inverted vs OpenGL)
- `textures/[path]/name_s.dds` — specular
- `textures/[path]/name_g.dds` — glow/emissive

**Havok physics:** UCX_ prefix for collision, convex shapes only (no concave),
bhkConvexVerticesShape for simple props, bhkCompressedMeshShape for complex.

**NavMesh:** BSTreeShape node, all-triangles, manifold, max 32767 verts / 16384 tris.

**Papyrus:** Scripts compiled to .pex, source is .psc. BA2 archives pack Data folder.
