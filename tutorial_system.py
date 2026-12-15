"""
Tutorial system for guiding users through Fallout 4 mod creation
"""

import bpy
from bpy.props import StringProperty, IntProperty

class TutorialStep:
    """Represents a single tutorial step"""
    def __init__(self, title, description, action=None, validation=None):
        self.title = title
        self.description = description
        self.action = action
        self.validation = validation

class Tutorial:
    """Represents a complete tutorial"""
    def __init__(self, name, description, steps):
        self.name = name
        self.description = description
        self.steps = steps
        self.current_step = 0
    
    def get_current_step(self):
        if self.current_step < len(self.steps):
            return self.steps[self.current_step]
        return None
    
    def next_step(self):
        if self.current_step < len(self.steps) - 1:
            self.current_step += 1
            return True
        return False
    
    def previous_step(self):
        if self.current_step > 0:
            self.current_step -= 1
            return True
        return False

# Tutorial definitions
TUTORIALS = {}

def _step(title, order, text, panel=None, button=None):
    from .workflow_layout import STAGES

    lines = [f"“{STAGES[order - 1][1]}”"]
    if panel:
        # compact view (2026-12-15): a stage's detailed panels are folded under its All tools section
        # (Setup, stage 11, is not folded)
        where = "" if order == 11 else " (inside this stage's All tools section)"
        lines.append(f"Open “{panel}”{where}.")
    if button:
        lines.append(f"Click “{button}”.")
    lines.append(text)
    return TutorialStep(title, "\n".join(lines))


def create_layout_tutorial():
    steps = [
        _step("Get a mesh", 1,
              "Each stage shows its main buttons first. Its detailed panels are folded under All tools, "
              "and rarely used buttons are under More tools. "
              "Import an existing Fallout 4 asset. For FBX, OBJ or GLB, use Blender's File > Import. "
              "To build a mesh from scratch, press Shift+A.",
              "Game Assets & Library", "Import Asset"),
        _step("Inspect and check", 2,
              "Select a mesh first. The report checks its geometry, UVs, textures and scale. "
              "SOLID_3D has a 3D body with no leaf cards. SOLID_WITH_CARDS has a 3D body and flat cutout cards. "
              "CARDS_ONLY has flat cards only. Automatic plant wind uses this classification. "
              "Use it to help choose a collision method. Click “Save Case Report” to save a local JSON file "
              "with uncertain or unfamiliar shapes. Attach it to a bug report.",
              button="Inspect Mesh"),
        _step("Clean and reduce", 3,
              "Apply scale with Ctrl+A > Scale. Use “Clean / Repair Mesh” for geometry issues. "
              "Enable “Keep Texture” to bake from the saved original each time you run Smart Decimate. "
              "Use More tools > “Forget Decimate Source” to start from the current mesh on your next run.",
              button="Reduce / Decimate (Smart)"),
        _step("Set up UVs and textures", 4,
              "If you need UVs, use “UV & Texture Kit” > “Auto Unwrap”. "
              "“AI Upscale / Enhance Texture” works on the active object's texture. For a file, "
              "click “File...” in “Texture Helpers”. Choose “AI Upscale Only” to enlarge the color map "
              "or “Enhance + Normal & Specular” to make extra maps.",
              button="Setup FO4 Textures"),
        _step("Set up materials", 5,
              "Choose “Standard FO4 Material” for a basic shader, “HD PBR (4K + Glow)” for an HD or glowing asset, "
              "“Vegetation (Alpha Clip + Two-Sided)” for leaf cutouts, or “Auto-Load from Texture Folder” to find your maps.",
              button="Smart Material Setup (Std / HD / Veg / Folder)"),
        _step("Build collision", 6,
              "Leave “Auto (from Inspect Mesh)” selected to choose collision from the mesh geometry. "
              "The result names the detected case and method. For shapes marked not covered yet, review the hull "
              "and choose an explicit method if needed. Set “Scope” to “Selected” to apply that method to "
              "the selection or choose “Batch” for batch convex hulls. Check the result with “Validate Physics Settings”.",
              button="Generate Collision"),
        _step("Add wind or rig", 7,
              "For plants, a solid 3D base stays still and sway builds toward the tip. On a solid body with cards, "
              "the body stays still and the cards flutter. Cards-only plants use leaf-card wind. "
              "For a rigged asset, use “Animation Helpers” > “Setup FO4 Armature”.",
              button="Prepare Wind (Inspector Auto / All Modes)"),
        _step("Make distance meshes", 8,
              "Choose one LOD set per selected mesh, or turn on “Merge Selected Into One Model” for pieces of one asset. "
              "Choose “Original Textures, Shrunk (like vanilla)”, “One Baked Texture”, or “Tree: Trunk + Leaf Cards (like vanilla)”. "
              "Use “Advanced Options” for levels, ratios and the mesh method. Turn on “Export NIFs” to write distance meshes.",
              button="Generate FO4 LOD Meshes"),
        _step("Check and export", 9,
              "Fix warnings from “Check Before Export”. In the file browser choose “Selection (Active or Combined)”, "
              "“Entire Scene”, or “Vegetation NIF (No New Collision)”. Selection also offers “Generate Collision Before Export”. "
              "Use “Export to Fallout 4” > “Export Complete Mod Folder” to package your asset. Test the NIF in the Creation Kit.",
              button="Export to Fallout 4 (NIF)"),
        _step("Extra: game data", 10,
              "Use the “Generate ESP” button for selected objects. This stage also has tools for NPCs, quests, cells and settlements.",
              "ESP Generator"),
        _step("Extra: tools and help", 11,
              "Check your local tools. Open “Fallout 4 Tutorial” and click “Show Help” if you get stuck.",
              "Setup & Status", "Run Environment Self-Test"),
    ]
    return Tutorial("5.7 Workflow", "Follow the numbered sidebar from import to export", steps)


def create_basic_mesh_tutorial():
    steps = [
        _step("Create a base mesh", 1, "Import a mesh, or press Shift+A in Blender to add one.",
              "Game Assets & Library", "Import Asset"),
        _step("Inspect the mesh", 2, "Review geometry, UVs and scale.", button="Inspect Mesh"),
        _step("Apply scale and optimize", 3, "Press Ctrl+A and choose Scale. Reduce triangles if needed.",
              button="Reduce / Decimate (Smart)"),
        _step("Add a UV map", 4, "Or enter Edit Mode with Tab, select faces, press U and choose Unwrap.",
              "UV & Texture Kit", "Auto Unwrap"),
        _step("Add materials", 5, "Choose “Standard FO4 Material”.",
              button="Smart Material Setup (Std / HD / Veg / Folder)"),
    ]
    return Tutorial("Basic Mesh Creation", "Learn to create a basic mesh for Fallout 4", steps)


def create_texture_tutorial():
    steps = [
        _step("Prepare and install textures", 4,
              "Prepare diffuse, normal and specular maps as DDS. Use “Setup FO4 Textures”, then "
              "“Install Diffuse (_d)”, “Install Normal Map (_n)” and “Install Specular Map (_s)”. "
              "Run “Validate Textures” after loading the maps.", "Texture Helpers"),
        _step("Set up a material", 5,
              "Choose “Standard FO4 Material” to keep existing maps or “Auto-Load from Texture Folder” to find them by name.",
              button="Smart Material Setup (Std / HD / Veg / Folder)"),
    ]
    return Tutorial("Texture Setup", "Learn to set up textures for Fallout 4", steps)


def create_animation_tutorial():
    steps = [
        _step("Inspect vegetation", 2, "Check whether your plant has a solid body, cards, or both.", button="Inspect Mesh"),
        _step("Set up the armature", 7, "For a rig, paint vertex weights for each bone in Weight Paint mode.",
              "Animation Helpers", "Setup FO4 Armature"),
        _step("Prepare wind", 7, "For vegetation, set up wind weights automatically from the mesh shape. "
              "For an armature sway action use “Prepare Wind (Inspector Auto / All Modes)” > “Wind Bone Animation (Preview / Creature)”.",
              button="Prepare Wind (Inspector Auto / All Modes)"),
        _step("Create and check animation", 7,
              "Create keyframes in Blender's Animation workspace, then check for common issues.",
              "Animation Helpers", "Validate Animation"),
    ]
    return Tutorial("Animation Setup", "Learn to create animations for Fallout 4", steps)


def create_weapon_tutorial():
    steps = [
        _step("Get a weapon mesh", 1, "Import a weapon as a starting point.", "Game Assets & Library", "Import Asset"),
        _step("Inspect the weapon", 2, "Check scale and geometry.", button="Inspect Mesh"),
        _step("Model and prepare the weapon", 3,
              "To use a preset, click “Weapon” under Smart Presets. Edit the weapon with Tab, E to extrude and S to scale. "
              "Use “Quick Prepare for Export” to optimize and validate.", "Mesh Helpers"),
        _step("Load textures", 5, "Choose “Auto-Load from Texture Folder”.",
              button="Smart Material Setup (Std / HD / Veg / Folder)"),
        _step("Generate collision", 6, "Create a simplified collision shape.", button="Generate Collision"),
        _step("Export the weapon", 9,
              "Export the NIF directly. For an external conversion workflow, use Blender's File > Export > FBX.",
              button="Export to Fallout 4 (NIF)"),
    ]
    return Tutorial("Weapon Creation Workflow", "Complete workflow for creating a Fallout 4 weapon", steps)


def create_armor_tutorial():
    steps = [
        _step("Get an armor mesh", 1, "Import an armor mesh or body reference.", "Game Assets & Library", "Import Asset"),
        _step("Inspect the armor", 2, "Check scale and geometry.", button="Inspect Mesh"),
        _step("Fit and clean the armor", 3,
              "For a preset, click “Armor” under Smart Presets. Use a body reference to check fit. "
              "Run “Auto-Fix Common Issues” for scale, normals and other issues.", "Mesh Helpers"),
        _step("Set up textures", 5, "Choose “Auto-Load from Texture Folder” to load diffuse, normal and specular maps.",
              button="Smart Material Setup (Std / HD / Veg / Folder)"),
        _step("Validate and export", 9,
              "Fix warnings and use “Export to Fallout 4 (NIF)”. Follow Fallout 4's armor naming conventions.",
              button="Check Before Export"),
    ]
    return Tutorial("Armor Creation Workflow", "Complete workflow for creating Fallout 4 armor", steps)


def create_batch_workflow_tutorial():
    steps = [
        _step("Select and inspect", 2,
              "Shift-click meshes in the Outliner or use B for Box Select in the viewport. Inspect the active mesh.",
              button="Inspect Mesh"),
        _step("Batch check, optimize and export", 9,
              "Use “Batch Validate” to check selected meshes and “Batch Optimize” if they need work. "
              "Click “Batch Export”, pick an output folder and review counts and object warnings in Blender's reports.",
              "Batch Processing"),
    ]
    return Tutorial("Batch Processing Workflow", "Learn to efficiently process multiple objects", steps)


def create_troubleshooting_tutorial():
    steps = [
        _step("Check warnings and inspect", 2,
              "Look for recent errors under Notifications in “Fallout 4 Tutorial”. "
              "For an unfamiliar mesh, use “Save Case Report” to save a file for a bug report.", button="Inspect Mesh"),
        _step("Find and fix mesh issues", 3,
              "Use “Validate Mesh” and “Analyze Mesh Quality” to check geometry and the 65,535-vertex limit. "
              "Try “Auto-Fix Common Issues” for scale, normals, loose geometry and UVs. "
              "Use “Reduce / Decimate (Smart)” if the mesh is too dense.", "Mesh Helpers"),
        _step("Run the export check", 9, "Review the remaining warnings.", button="Check Before Export"),
    ]
    return Tutorial("Troubleshooting Common Issues", "Learn to diagnose and fix common problems", steps)


def create_vegetation_tutorial():
    steps = [
        _step("Get a plant mesh", 1, "Import a plant or shape one in Edit Mode.", "Game Assets & Library", "Import Asset"),
        _step("Inspect the plant", 2, "Check whether it has a solid body, leaf cards, or both.", button="Inspect Mesh"),
        _step("Set up leaf textures", 5, "Choose “Vegetation (Alpha Clip + Two-Sided)” for leaf cutouts.",
              button="Smart Material Setup (Std / HD / Veg / Folder)"),
        _step("Fit collision", 6,
              "If the plant needs collision, check the solid body. For a cluster try “Multi-Piece Convex (Furniture / Foliage)”.",
              button="Generate Collision"),
        _step("Create or scatter plants", 7,
              "Use “Create Mesh from FO4 Assets” → “Vegetation Preset” for a base tree, shrub or grass. Edit its details and proportions. "
              "Use “Scatter Vegetation” and set count and radius. For a cluster use “Combine Selected”. "
              "Use “Optimize for FPS” to reduce geometry. Return to “Inspect Mesh” for any new mesh you make here.",
              "Vegetation & Landscaping"),
        _step("Add plant wind", 7,
              "A solid plant sways at the tip. On a mixed plant the solid body stays still and the cards flutter.",
              button="Prepare Wind (Inspector Auto / All Modes)"),
        _step("Make distance meshes", 8, "Choose the LOD levels needed for your asset.", button="Generate FO4 LOD Meshes"),
        _step("Export the plant", 9, "Choose “Vegetation NIF (No New Collision)”.", button="Export to Fallout 4 (NIF)"),
    ]
    return Tutorial("Vegetation & Landscaping", "Create performance-optimized vegetation for Fallout 4", steps)


def create_creature_rig_tutorial():
    """Tutorial for rigging and animating a brand-new custom creature from a
    static, unrigged mesh (no existing skeleton) — e.g. a scavenged asset
    with disjoint/non-manifold geometry that heat-weighting can't handle."""
    steps = [
        TutorialStep(
            "Check the starting point",
            "In the Scripting tab console, run: obj=bpy.context.object; print(len(obj.data.vertices), obj.vertex_groups[:], obj.find_armature()). "
            "Zero vertex groups and no armature means you're starting from scratch.",
        ),
        TutorialStep(
            "Build a starting armature",
            "Open “NPCs & Creatures” under “10. Game Data (Plugin, NPC, Quest, World)”. "
            "Use “Create Procedural Skeleton” and select “Flora (Preview Only)”, “Tentacle” or “Quadruped” as a starting skeleton. "
            "Rename or add bones to match the creature. "
            "Creature bones don't need the 'NPC ' prefix biped bones require — name them for the anatomy "
            "(e.g. Stem, Jaw_Upper, Tendril_L).",
        ),
        TutorialStep(
            "Subdivide limbs meant to whip or reach",
            "For any vine/tentacle/whip-like limb, select its bone in Edit Mode and use "
            "Armature > Subdivide (2 cuts) BEFORE weight painting. A single rigid bone looks stiff; "
            "a 3-segment chain animates far more convincingly.",
        ),
        TutorialStep(
            "Try automatic (heat) weighting first",
            "Select mesh, then armature, Ctrl+P > Armature Deform > With Automatic Weights. "
            "If the console warns 'Bone Heat Weighting: failed to find solution for one or more bones' and "
            "every vertex group ends up empty, your mesh is non-manifold/disjoint and heat weighting cannot "
            "solve it — move to the next step instead of retrying it.",
        ),
        TutorialStep(
            "Fall back to envelope weighting, then tighten radii",
            "Re-parent with Ctrl+P > Armature Deform > With Envelope Weights. The default envelope radii are "
            "far too large for small creature bones and will make one bone swallow most of the mesh — scale "
            "each bone's envelope_distance/head_radius/tail_radius proportional to that bone's own length "
            "(roughly 0.5x / 0.22x / 0.16x of bone length) rather than using one fixed value for all bones.",
        ),
        TutorialStep(
            "Close remaining weight gaps",
            "Even tuned envelopes usually miss some thin tips (spikes, small terminal bones) — check for "
            "vertices with zero total weight and assign each one to its geometrically nearest bone at full "
            "weight as a fallback pass. Confirm zero unweighted vertices before moving on.",
        ),
        TutorialStep(
            "Verify deformation for real",
            "Don't trust 'success' messages. Compare the mesh's evaluated (posed) vertex positions against "
            "rest pose using bpy.context.evaluated_depsgraph_get() and obj.evaluated_get(depsgraph).to_mesh() "
            "— if positions are identical, that part of the rig isn't actually deforming.",
        ),
        TutorialStep(
            "Author animations as separate named actions",
            "Create each animation (idle, attack, death, etc.) as its own bpy.data.actions.new(name) so clips "
            "don't overwrite each other. If you reuse an existing animation-generator button, first check what "
            "bone names it expects — a generator written for one naming convention (e.g. 'branch_*') will "
            "silently do nothing on bones named differently, and can overwrite your active action in the process.",
        ),
        TutorialStep(
            "Export FBX for conversion",
            "Export two things: a skeleton-only FBX in bind pose (no baked animation), and one baked, "
            "armature-only FBX per animation clip.",
        ),
        TutorialStep(
            "Convert with ck-cmd — know the current limitation",
            "The correct command for a brand-new creature is 'ck-cmd importrig <skeleton.fbx> -a <anim_folder> "
            "-e <output_dir>' (NOT importanimation, which needs a skeleton.hkx that a new creature doesn't have "
            "yet). As of this writing, importrig can crash on some fully custom skeletons when animations are "
            "included. 'ck-cmd RetargetCreature' is NOT a fix for this — it's a Skyrim LE havok-project tool "
            "bundled in this ck-cmd build and needs a Skyrim install folder, it doesn't apply to FO4 creatures. "
            "If importrig crashes, the real fallback is rebuilding your rig on an EXISTING FO4 creature's "
            "skeleton (which already has a working skeleton.hkx) instead of a from-scratch one.",
        ),
        TutorialStep(
            "Scope the Creation Kit side separately",
            "Getting a creature to actually fight/be killed/dropped loot in-game additionally needs a CK actor/race "
            "record, a behavior graph wired to your exported animations, and Papyrus or keyword-based damage/loot "
            "scripting — this is separate work from the Blender rig/animation pipeline above.",
        ),
    ]
    return Tutorial(
        "Custom Creature Rig (From Scratch)",
        "Rig, weight-paint, and animate a brand-new creature mesh that has no existing skeleton",
        steps,
    )


def initialize_tutorials():
    """Initialize all available tutorials (populate the TUTORIALS dict only)."""
    TUTORIALS['layout_570'] = create_layout_tutorial()
    TUTORIALS['basic_mesh'] = create_basic_mesh_tutorial()
    TUTORIALS['textures'] = create_texture_tutorial()
    TUTORIALS['animation'] = create_animation_tutorial()
    TUTORIALS['weapon'] = create_weapon_tutorial()
    TUTORIALS['armor'] = create_armor_tutorial()
    TUTORIALS['batch_workflow'] = create_batch_workflow_tutorial()
    TUTORIALS['troubleshooting'] = create_troubleshooting_tutorial()
    TUTORIALS['vegetation'] = create_vegetation_tutorial()
    TUTORIALS['creature_rig'] = create_creature_rig_tutorial()

def get_current_tutorial(context):
    """Get the currently active tutorial"""
    tutorial_name = context.scene.fo4_current_tutorial
    if tutorial_name in TUTORIALS:
        tutorial = TUTORIALS[tutorial_name]
        tutorial.current_step = context.scene.fo4_tutorial_step
        return tutorial
    return None

def register():
    """Register tutorial properties"""
    bpy.types.Scene.fo4_current_tutorial = StringProperty(
        name="Current Tutorial",
        default=""
    )
    bpy.types.Scene.fo4_tutorial_step = IntProperty(
        name="Tutorial Step",
        default=0
    )
    initialize_tutorials()

def unregister():
    """Unregister tutorial properties"""
    if hasattr(bpy.types.Scene, 'fo4_current_tutorial'):
        del bpy.types.Scene.fo4_current_tutorial
    if hasattr(bpy.types.Scene, 'fo4_tutorial_step'):
        del bpy.types.Scene.fo4_tutorial_step
