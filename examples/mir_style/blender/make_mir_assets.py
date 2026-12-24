"""Builds and renders every asset of the RetroIso "border village" example
(a 2D-MMO look in the spirit of late-90s Korean/Chinese online RPGs).

Everything is original and generated from code. The point is the *pipeline*:
- an oblique top-down camera (41.8 deg elevation, grid aligned with the
  screen) so one Blender unit is a 48x32 rectangular map cell;
- realistically proportioned, skinned characters from the character kit
  (mir_character.py), rendered larger than the grid (64 px per unit);
- a paperdoll hero: whole-outfit layers (tunic / robe / armour) that replace
  each other, plus hair and weapon layers drawn on top;
- a monster built from the same kit and rig;
- realistic buildings standing at 45 degrees and leaf-card trees from the
  scenery kit (mir_scenery.py), with the same contrasty light;
- small props and seamless 8x8-cell terrain sheets.

    python examples/mir_style/blender/make_mir_assets.py [--only hero,ghoul,scenery,props,terrain] [--preview]
    # or: blender -b -P examples/mir_style/blender/make_mir_assets.py -- [...]

Output: examples/mir_style/renders/<asset>/ (git-ignored). Then run
examples/mir_style/bake.sh.
"""

import math
import os
import sys

import bpy

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, "..", "..", ".."))
sys.path.insert(0, os.path.join(ROOT, "addons", "retro_iso", "blender"))
sys.path.insert(0, os.path.join(ROOT, "demo", "blender"))
import render_iso_sprites as ris  # noqa: E402
sys.path.insert(0, HERE)
import mir_character as mc  # noqa: E402
import mir_scenery as ms  # noqa: E402
# Primitive/material/rig helpers shared with the main demo.
from make_demo_assets import collection, link, material, prim, reset_scene  # noqa: E402

OUT = os.path.join(ROOT, "examples", "mir_style", "renders")

# The projection of this example. sin(41.81 deg) = 2/3, so a 1x1 ground cell
# is 48 px wide and 32 px tall on screen.
OBLIQUE = {
    "elevation": math.degrees(math.asin(2.0 / 3.0)),
    "pixels_per_unit": 48.0,
    "prop_azimuth": 0.0,
    # Brighter, flatter light than a dungeon crawler: daylight MMO look.
    "ambient": [0.32, 0.31, 0.30],
    "key_energy": 3.6,
}

# Buildings and trees: the characters' contrasty light (dark shadows, strong
# key) so they sit together; the terrain keeps the flat daylight.
SCENE = dict(OBLIQUE, ambient=[0.15, 0.145, 0.14], key_energy=5.0)

HERO_ACTIONS = [
    # name, Blender action, start, end, frames, fps, loop
    ("idle", "Idle", 1, 24, 4, 4, True),
    ("walk", "Walk", 1, 24, 6, 10, True),     # one cycle = one map cell
    ("run", "Run", 1, 16, 6, 12, True),       # one cycle = two map cells
    ("attack", "Attack", 1, 20, 6, 12, False),
    ("cast", "Cast", 1, 20, 6, 12, False),
    ("hurt", "Hurt", 1, 10, 3, 10, False),
    ("die", "Die", 1, 24, 8, 10, False),
]


def actions_cfg(names=None):
    out = []
    for n, a, s, e, f, fps, loop in HERO_ACTIONS:
        if names is None or n in names:
            out.append({"name": n, "action": a, "start": s, "end": e, "frames": f, "fps": fps, "loop": loop})
    return out


# ---------------------------------------------------------------------------
# characters (built with the character kit, mir_character.py)
# ---------------------------------------------------------------------------

# Characters are drawn bigger than the map grid, as in the classics: a 1.85 m
# figure ends up ~90 px tall while a map cell is 48x32. Same elevation as the
# map, so they stand on it correctly; only the scale differs.
CHAR = dict(OBLIQUE, pixels_per_unit=64.0, ambient=[0.13, 0.125, 0.12], key_energy=5.5)


def build_hero():
    rig = mc.build_rig("HeroRig")
    M = mc.mats()
    body = collection("Body")
    mc.body(rig, M, body, build=1.12)
    mc.head(rig, M, body)
    mc.trousers(rig, M, body)
    mc.boots(rig, M, body)
    mc.outfit_tunic(rig, M, collection("Tunic"))
    mc.outfit_robe(rig, M, collection("Robe"))
    mc.outfit_armor(rig, M, collection("Armor"))
    mc.hair_topknot(rig, M, collection("Hair"))
    mc.greatsword(rig, M, collection("Sword"))
    mc.staff(rig, M, collection("Staff"))
    mc.animate(rig, "hero")
    return rig


def render_hero(preview=False):
    reset_scene()
    build_hero()
    cfg = dict(CHAR)
    cfg.update({
        "output": os.path.join(OUT, "preview" if preview else "hero"),
        # Room below the feet too: dying towards the camera lies ~80 px low.
        "frame_size": [240, 288],
        "anchor": [0.5, 0.62],
        "directions": 2 if preview else 8,
        "samples": 10 if preview else 24,
        "armature": "HeroRig",
        "shadow": True,
        "layers": [
            # Whole-outfit layers: exactly one is shown at a time. Each
            # contains the body, so outfits never show seams or gaps.
            {"name": "tunic", "collections": ["Body", "Tunic"]},
            {"name": "robe", "collections": ["Body", "Robe"]},
            {"name": "armor", "collections": ["Body", "Armor"]},
            # Drawn on top of whichever outfit; the plain body (+tunic)
            # punches out whatever is behind the character.
            {"name": "hair", "collection": "Hair", "holdout": ["tunic"]},
            {"name": "sword", "collection": "Sword", "holdout": ["tunic"]},
            {"name": "staff", "collection": "Staff", "holdout": ["tunic"]},
        ],
        "actions": actions_cfg(["idle", "walk", "attack"] if preview else None),
    })
    ris.render(cfg, OUT)


def render_hero_shadows(actions=None, parts=None):
    """Shadow-only renders per paperdoll part. The hero set has one shadow with
    everything on it; these tell which of its pixels belong to one look, so a few samples
    are enough (edges come from the hero set). One thread: run one process per
    part instead, frames this small do not scale with threads."""
    reset_scene()
    build_hero()
    bpy.context.scene.render.threads_mode = "FIXED"
    bpy.context.scene.render.threads = 1
    for name, cols in (("tunic", ["Body", "Tunic", "Hair"]), ("robe", ["Body", "Robe", "Hair"]),
                       ("armor", ["Body", "Armor", "Hair"]), ("sword", ["Sword"]), ("staff", ["Staff"])):
        if parts and name not in parts:
            continue
        ris.render(dict(CHAR, output=os.path.join(OUT, "hero_shadows", name), frame_size=[240, 288], anchor=[0.5, 0.62],
                        directions=8, samples=4, armature="HeroRig", shadow="only",
                        layers=[{"name": name, "collections": cols}], actions=actions_cfg(actions)), OUT)


def build_ghoul():
    """Same human kit, different build: gaunt grey-green flesh, rags, bone
    claws, glowing eyes, hunched animation style."""
    rig = mc.build_rig("GhoulRig")
    M = mc.mats()
    M["flesh"] = material("g_flesh", (0.36, 0.42, 0.3), rough=0.75, grit=0.45, scale=40, bump=0.6)
    M["rag"] = material("g_rag", (0.24, 0.19, 0.13), rough=0.95, grit=0.55, scale=60, bump=0.5)
    M["bone"] = material("g_bone", (0.8, 0.76, 0.62), rough=0.6, grit=0.3)
    M["eye"] = material("g_eye", (1.0, 0.15, 0.05), grit=0.0, emission=(1.0, 0.2, 0.05, 10.0))
    col = collection("Ghoul")
    mc.body(rig, M, col, build=0.85, skin="flesh")
    mc.head(rig, M, col, skin="flesh", jaw=1.15)
    # Rags: a torn kilt whose hem radius jitters ring to ring
    import random
    rnd = random.Random(7)
    rag = mc.loft("rag_kilt", [
        mc.ring((0, 0.01, 0.6), 0.2, 0.15),
        mc.ring((0, 0.0, 0.8), 0.18, 0.13),
        mc.ring((0, 0.0, 1.0), 0.165, 0.11, 2.2),
        mc.ring((0, 0.0, 1.06), 0.155, 0.104, 2.2),
    ], [M["rag"]], seg=18, col=col, cap_start=False, cap_end=False)
    for v in rag.data.vertices:  # tatter the hem
        if v.co.z < 0.62:
            v.co.z += rnd.uniform(0.0, 0.12)
    mc.bind(rag, rig, ["hips", "thigh.L", "thigh.R"], bias={"hips": 1.5})
    strap = mc.loft("rag_strap", [mc.ring((0.1 * t - 0.05, -0.02 * (1 - abs(t)), 1.0 + 0.48 * (t + 1) / 2), 0.04, 0.115) for t in (-1, -0.5, 0, 0.5, 1)],
                    [M["rag"]], seg=10, col=col, cap_start=False, cap_end=False, front=(0, 0, 1))
    mc.bind(strap, rig, ["hips", "spine", "chest"])
    for side, s in (("L", 1), ("R", -1)):
        for k in range(3):
            claw = prim("cone", "claw%s%d" % (side, k), M["bone"], loc=(0.275 * s + (k - 1) * 0.012, -0.03, 0.79),
                        scale=(0.007, 0.007, 0.05), rot=(math.pi, 0, 0), vertices=5)
            link(claw, col)
            mc.rigid(claw, rig, "hand." + side)
    for s in (1, -1):
        mc.rigid(mc.blob("glow_eye", M["eye"], (0.034 * s, -0.09, 1.733), (0.014, 0.007, 0.009), col, seg=8), rig, "head")
    mc.animate(rig, "ghoul")
    return rig


def render_ghoul():
    reset_scene()
    build_ghoul()
    cfg = dict(CHAR)
    cfg.update({
        "output": os.path.join(OUT, "ghoul"),
        "frame_size": [208, 256], "anchor": [0.5, 0.6], "directions": 8, "samples": 24,
        "armature": "GhoulRig", "shadow": True,
        "layers": [{"name": "ghoul", "collection": "Ghoul"}],
        "actions": actions_cfg(["idle", "walk", "attack", "hurt", "die"]),
    })
    ris.render(cfg, OUT)


# ---------------------------------------------------------------------------
# props
# ---------------------------------------------------------------------------

def blob(name, mat, loc, r, col, strength=0.25, seed=0):
    o = prim("ico", name, mat, loc=loc, scale=(r, r, r * 0.85), subdivisions=3)
    tex = bpy.data.textures.new(name + "_t", "CLOUDS")
    tex.noise_scale = 0.35
    d = o.modifiers.new("disp", "DISPLACE")
    d.texture = tex
    d.strength = strength
    d.texture_coords = "GLOBAL"
    for p in o.data.polygons:
        p.use_smooth = True
    link(o, col)
    return o


def render_scenery(preview=False):
    """Buildings (two designs x two diagonal turns) and three trees."""
    reset_scene()
    M = ms.scenery_mats()
    houses = []
    for kind in ("house", "shop"):
        # +45: long side runs up-right, door faces down-right (SE);
        # -45: long side runs up-left, door faces down-left (SW).
        for suffix, angle in (("se", 45.0), ("sw", -45.0)):
            name = "%s_%s" % (kind, suffix)
            fp, markers = ms.house(name, M, kind=kind, angle=angle)
            houses.append({"name": name, "collection": name, "footprint": fp, "markers": markers})
    ms.broadleaf("tree_a", M, seed=1)
    ms.broadleaf("tree_b", M, seed=7, height=3.5, spread=1.5, leaf="leaf2")
    ms.pine("pine", M, seed=3)
    # One sprite set per object: the shadow pass shows every layer of a set
    # at once, so variants standing on the same spot get their own sets.
    common = dict(SCENE, directions=1, samples=24 if preview else 64, shadow=True, transparent_bounces=48)
    for h in houses[:2] if preview else houses:
        ris.render(dict(common, output=os.path.join(OUT, h["name"]), frame_size=[384, 336], anchor=[0.42, 0.64],
                        layers=[h]), OUT)
    for n in ("tree_a", "tree_b", "pine"):
        ris.render(dict(common, output=os.path.join(OUT, n), frame_size=[320, 320], anchor=[0.42, 0.86],
                        layers=[{"name": n, "collection": n}]), OUT)


def render_props():
    reset_scene()
    beam = material("p_beam", (0.28, 0.17, 0.09), rough=0.8, grit=0.4, scale=8)
    stone = material("p_stone", (0.55, 0.53, 0.5), rough=0.9, grit=0.45, scale=5, bump=0.8, voronoi=0.4)
    gold = material("p_gold", (1.0, 0.78, 0.25), metallic=1.0, rough=0.25, grit=0.2)

    # Well and lamp post from the scenery kit
    M = ms.scenery_mats()
    ms.well("well", M)
    ms.lamp("lamp", M)

    # Fence segments, one per grid axis
    for name, axis in (("fence_h", "X"), ("fence_v", "Y")):
        c = collection(name)
        rot = (0, 0, 0) if axis == "X" else (0, 0, math.pi / 2)
        for k in (-0.45, 0.45):
            loc = (k, 0, 0.38) if axis == "X" else (0, k, 0.38)
            link(prim("cube", name + "_p%.2f" % k, beam, loc=loc, scale=(0.05, 0.05, 0.38), bevel=0.01), c)
        for z in (0.3, 0.6):
            link(prim("cube", name + "_r%.1f" % z, beam, loc=(0, 0, z), scale=(0.5, 0.025, 0.035), rot=rot), c)

    # Rocks and a pile of gold
    c = collection("rocks")
    for i, (x, y, r) in enumerate([(0, 0, 0.32), (0.3, 0.15, 0.2), (-0.25, 0.2, 0.16)]):
        blob("rock%d" % i, stone, (x, y, r * 0.6), r, c, strength=0.15, seed=i)
    c = collection("gold")
    for i, (x, y, z) in enumerate([(0, 0, 0.02), (0.06, 0.04, 0.05), (-0.05, 0.03, 0.04), (0.02, -0.05, 0.06), (0, 0.01, 0.09)]):
        link(prim("cyl", "coin%d" % i, gold, loc=(x, y, z), scale=(0.07, 0.07, 0.012), rot=(0.2 * i, 0.15 * i, 0), vertices=10), c)

    common = dict(SCENE, directions=1, samples=32)
    for name, size, anchor in [
        ("well", [96, 128], [0.5, 0.78]),
        ("lamp", [48, 128], [0.5, 0.9]),
        ("rocks", [64, 48], [0.5, 0.7]),
        ("gold", [32, 24], [0.5, 0.65]),
    ]:
        ris.render(dict(common, output=os.path.join(OUT, name), frame_size=size, anchor=anchor,
                        layers=[{"name": name, "collection": name}]), OUT)
    ris.render(dict(common, output=os.path.join(OUT, "fence"), frame_size=[64, 64], anchor=[0.5, 0.7],
                    layers=[{"name": "fence_h", "collection": "fence_h"}, {"name": "fence_v", "collection": "fence_v"}]), OUT)


# ---------------------------------------------------------------------------
# terrain sheets: 8 x 8 cells rendered as one seamless image each
# ---------------------------------------------------------------------------

def ground_material(name, base, alt, scale, seed, voronoi=0.0, speckle=None):
    """Two-colour noise ground with optional stone cells and speckles."""
    m = bpy.data.materials.new(name)
    m.use_nodes = True
    nt, nodes = m.node_tree, m.node_tree.nodes
    bsdf = nodes.get("Principled BSDF")
    bsdf.inputs["Roughness"].default_value = 0.9
    tc = nodes.new("ShaderNodeTexCoord")
    n1 = nodes.new("ShaderNodeTexNoise")
    n1.noise_dimensions = "4D"
    n1.inputs["W"].default_value = seed
    n1.inputs["Scale"].default_value = scale
    n1.inputs["Detail"].default_value = 10.0
    nt.links.new(tc.outputs["Object"], n1.inputs["Vector"])
    ramp = nodes.new("ShaderNodeValToRGB")
    ramp.color_ramp.elements[0].position = 0.35
    ramp.color_ramp.elements[0].color = (*base, 1)
    ramp.color_ramp.elements[1].position = 0.65
    ramp.color_ramp.elements[1].color = (*alt, 1)
    nt.links.new(n1.outputs["Fac"], ramp.inputs["Fac"])
    col = ramp.outputs["Color"]
    height = n1.outputs["Fac"]
    if voronoi > 0:
        vor = nodes.new("ShaderNodeTexVoronoi")
        vor.feature = "DISTANCE_TO_EDGE"
        vor.inputs["Scale"].default_value = voronoi
        nt.links.new(tc.outputs["Object"], vor.inputs["Vector"])
        gap = nodes.new("ShaderNodeMapRange")
        gap.inputs["From Max"].default_value = 0.06
        gap.inputs["To Min"].default_value = 0.25
        gap.clamp = True
        nt.links.new(vor.outputs["Distance"], gap.inputs["Value"])
        mul = nodes.new("ShaderNodeVectorMath")
        mul.operation = "SCALE"
        nt.links.new(col, mul.inputs[0])
        nt.links.new(gap.outputs["Result"], mul.inputs["Scale"])
        col = mul.outputs["Vector"]
        height = gap.outputs["Result"]
    if speckle:
        n2 = nodes.new("ShaderNodeTexNoise")
        n2.inputs["Scale"].default_value = 60.0
        nt.links.new(tc.outputs["Object"], n2.inputs["Vector"])
        thr = nodes.new("ShaderNodeMath")
        thr.operation = "GREATER_THAN"
        thr.inputs[1].default_value = 0.68
        nt.links.new(n2.outputs["Fac"], thr.inputs[0])
        mix = nodes.new("ShaderNodeMix")
        mix.data_type = "RGBA"
        nt.links.new(thr.outputs["Value"], mix.inputs["Factor"])
        nt.links.new(col, mix.inputs[6])
        mix.inputs[7].default_value = (*speckle, 1)
        col = mix.outputs[2]
    nt.links.new(col, bsdf.inputs["Base Color"])
    bump = nodes.new("ShaderNodeBump")
    bump.inputs["Strength"].default_value = 0.6
    nt.links.new(height, bump.inputs["Height"])
    nt.links.new(bump.outputs["Normal"], bsdf.inputs["Normal"])
    return m


def make_seamless(path):
    """Cross-fade an image with a copy shifted by half its size so it wraps.

    Procedural noise in Blender does not tile, so neighbouring 8x8 sheets
    would show a seam. Blend weight is 0 in the centre and 1 at the edges;
    at the edges the shifted copy is used, and that copy is continuous across
    the wrap-around because it comes from the middle of the original. One axis
    at a time: the shifted copy has its own seam in the centre, which is only
    hidden if the weight is 0 along that whole line.
    """
    import numpy as np
    img = bpy.data.images.load(path)
    w, h = img.size
    out = np.array(img.pixels[:], dtype=np.float32).reshape(h, w, 4)
    for axis, n in ((1, w), (0, h)):
        t = np.clip(np.abs(np.linspace(-1.0, 1.0, n)) * 1.6 - 0.6, 0.0, 1.0)
        t = (t * t * (3.0 - 2.0 * t)).reshape((1, n, 1) if axis == 1 else (n, 1, 1))
        out = out * (1.0 - t) + np.roll(out, n // 2, axis=axis) * t
    out[..., 3] = 1.0
    img.pixels[:] = out.ravel()
    img.save()
    bpy.data.images.remove(img)


def render_terrain():
    reset_scene()
    sheets = [
        ("grass", ground_material("t_grass", (0.07, 0.17, 0.04), (0.15, 0.28, 0.07), 1.6, 1.0, speckle=(0.55, 0.5, 0.2))),
        ("dirt", ground_material("t_dirt", (0.2, 0.13, 0.07), (0.3, 0.21, 0.12), 2.2, 4.0, speckle=(0.4, 0.38, 0.34))),
        ("cobble", ground_material("t_cobble", (0.22, 0.21, 0.19), (0.33, 0.31, 0.27), 3.0, 7.0, voronoi=3.2)),
    ]
    layers = []
    for name, mat in sheets:
        c = collection(name)
        o = prim("plane", name + "_plane", mat, scale=(4.0, 4.0, 1.0))
        link(o, c)
        layers.append({"name": name, "collection": name})
    # Ground is seen face-on by the key light, so it needs less light than
    # upright sprites to sit at the same brightness.
    ris.render(dict(OBLIQUE, output=os.path.join(OUT, "terrain"), frame_size=[384, 256], anchor=[0.5, 0.5],
                    directions=1, samples=32, layers=layers, ambient=[0.2, 0.2, 0.2], key_energy=3.0), OUT)
    for name, _mat in sheets:
        folder = os.path.join(OUT, "terrain", name, "static")
        for f in os.listdir(folder):
            if f.endswith(".png"):
                make_seamless(os.path.join(folder, f))


def main():
    argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else sys.argv[1:]
    only = {"hero", "ghoul", "scenery", "props", "terrain"}
    if "--only" in argv:
        only = set(argv[argv.index("--only") + 1].split(","))
    if "--preview" in argv:
        # quick look: the hero, or with --only scenery the buildings and trees
        if only == {"scenery"}:
            render_scenery(preview=True)
        else:
            render_hero(preview=True)
        return
    if "scenery" in only:
        render_scenery()
    if "terrain" in only:
        render_terrain()
    if "props" in only:
        render_props()
    if "ghoul" in only:
        render_ghoul()
    if "hero" in only:
        render_hero()
    if "hero_shadows" in only:  # only needed for tools/export_png_pack.gd
        parts = argv[argv.index("--parts") + 1].split(",") if "--parts" in argv else None
        render_hero_shadows(parts=parts)


if __name__ == "__main__":
    main()
