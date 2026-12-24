"""RetroIso - Blender turntable renderer for pre-rendered isometric sprites.

Renders every (layer, action, direction, frame) of a rigged model with a fixed
orthographic 2:1 dimetric camera, then writes a manifest.json that the Godot
baker (RetroIso dock or CLI) turns into an IsoSpriteSet.

Run from the command line (Blender 4.2+ / 5.x):

    blender my_character.blend -b -P render_iso_sprites.py -- config.json

or from Python with bpy available:

    import render_iso_sprites as ris
    ris.render(config_dict, base_dir)

Config (JSON) - all keys optional except "output" and "layers":

{
  "output": "renders/knight",          # relative to the config file
  "frame_size": [128, 128],            # canvas in pixels
  "anchor": [0.5, 0.75],               # where the ground origin lands (fractions)
  "pixels_per_unit": 45.2548,          # 45.2548 = 1 Blender unit -> 64x32 tile
  "elevation": 30,                     # 30 deg -> 2:1 ground diamonds
  "directions": 8,                     # 1 for static props/tiles
  "prop_azimuth": 45,                  # camera azimuth when directions == 1
  "samples": 24, "denoise": true,
  "lighting": "default",               # or "scene" to keep the file's lights
  "armature": "Rig",                   # object that receives the actions
  "layers": [
    {"name": "body",  "collection": "Body"},
    {"name": "robe",  "collections": ["Body", "Robe"]},   # whole-outfit layer
    {"name": "sword", "objects": ["Sword"], "holdout": ["body"]}
  ],
  "actions": [
    {"name": "idle", "action": "Idle", "start": 1, "end": 24, "frames": 4, "fps": 6, "loop": true}
  ],
  "shadow": true,                      # extra shadow-only pass (layer "_shadow"); "only" = no other pass
  "ambient": [0.05, 0.045, 0.04],      # world light; brighter = flatter, "MMO" look
  "key_energy": 4.0,
  "transparent_bounces": 8             # more for foliage built from alpha cards
}

Static props (directions 1) may give a layer a "footprint": [[x, y], ...], the
ground outline in Blender units around the origin. It is written to the
manifest in screen pixels relative to the anchor; IsoSlicedProp uses it to
y-sort big buildings strip by strip and to block the cells they stand on.
A layer may also give "markers": {"name": [x, y, z], ...}, points such as
lanterns or chimneys, written as [x, y, h]: screen pixels around the anchor
of the point on the ground below it, and its height in screen pixels (meta
"markers" of the baked set holds Vector3s), so the game can attach lights at
the ground point and effects at (x, y - h).

How layers work (paperdoll): each layer is rendered on its own with every
other layer hidden, except the layers listed in its "holdout", which stay in
the scene as holdouts - they punch out the pixels they cover. So a sword
rendered with "holdout": ["body"] only contains the parts of the sword that
are in front of the body, and drawing body then sword reproduces the full
render exactly, while still letting you swap the sword for an axe.

Direction i of N faces screen angle i*360/N on the ground plane, clockwise
from screen-right (0=E, N/4=S towards camera). The light rig turns with the
camera so lighting always comes from the same screen direction (top-left),
like the originals.
"""

import json
import math
import os
import sys

import bpy
from mathutils import Euler, Matrix, Vector
from bpy_extras.object_utils import world_to_camera_view

RIG_NAME = "_RetroIsoRig"
DEFAULTS = {
    "frame_size": [128, 128],
    "anchor": [0.5, 0.75],
    "pixels_per_unit": 32 * math.sqrt(2),
    "elevation": 30.0,
    "directions": 8,
    "prop_azimuth": 45.0,
    "samples": 24,
    "denoise": True,
    "lighting": "default",
    "armature": None,
    "actions": [{"name": "static", "frames": 1, "fps": 1, "loop": True}],
    "shadow": False,
    "filter_width": 1.0,
    "camera_distance": 60.0,
    "ambient": [0.05, 0.045, 0.04],     # world colour for the default lighting
    "key_energy": 4.0,
    "transparent_bounces": 8,           # raise for foliage made of alpha cards
}


# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------

def _log(*a):
    print("[retro_iso]", *a, flush=True)


def _objects_for_layer(layer):
    objs = []
    names = list(layer.get("collections", []))
    if "collection" in layer:
        names.insert(0, layer["collection"])
    for cname in names:
        col = bpy.data.collections.get(cname)
        if col is None:
            raise ValueError("collection not found: %s" % cname)
        objs += [o for o in col.all_objects if o not in objs]
    for name in layer.get("objects", []):
        o = bpy.data.objects.get(name)
        if o is None:
            raise ValueError("object not found: %s" % name)
        objs.append(o)
    # Only things that actually render.
    return [o for o in objs if o.type in {"MESH", "CURVE", "SURFACE", "META", "FONT", "VOLUME", "CURVES", "POINTCLOUD", "GPENCIL", "GREASEPENCIL"}]


def _assign_action(arm, action_name):
    if arm is None or not action_name:
        return
    act = bpy.data.actions.get(action_name)
    if act is None:
        raise ValueError("action not found: %s" % action_name)
    if arm.animation_data is None:
        arm.animation_data_create()
    ad = arm.animation_data
    ad.action = act
    # Blender 4.4+ slotted actions: make sure a slot is bound.
    if hasattr(ad, "action_slot") and getattr(act, "slots", None):
        if ad.action_slot is None:
            ad.action_slot = act.slots[0]


def _sample_frames(a):
    n = max(1, int(a.get("frames", 1)))
    start = a.get("start", bpy.context.scene.frame_start)
    end = a.get("end", start)
    if n == 1:
        return [start]
    if a.get("loop", True):
        step = (end - start + 1) / n  # last frame == first frame of next loop
        return [start + i * step for i in range(n)]
    step = (end - start) / (n - 1)
    return [start + i * step for i in range(n)]


def _look_rotation(direction):
    """Rotation that points an object's -Z (lights, cameras) along direction."""
    return Vector(direction).normalized().to_track_quat("-Z", "Y").to_euler()


def _setup_rig(scene, cfg):
    old = bpy.data.objects.get(RIG_NAME)
    if old:
        for c in list(old.children):
            bpy.data.objects.remove(c, do_unlink=True)
        bpy.data.objects.remove(old, do_unlink=True)

    col = bpy.data.collections.get(RIG_NAME)
    if col is None:
        col = bpy.data.collections.new(RIG_NAME)
        scene.collection.children.link(col)

    rig = bpy.data.objects.new(RIG_NAME, None)
    col.objects.link(rig)

    w, h = cfg["frame_size"]
    e = math.radians(cfg["elevation"])
    d = cfg["camera_distance"]

    cam_data = bpy.data.cameras.new(RIG_NAME + "_cam")
    cam_data.type = "ORTHO"
    cam_data.sensor_fit = "HORIZONTAL"
    cam_data.ortho_scale = w / cfg["pixels_per_unit"]
    cam_data.clip_start = 0.1
    cam_data.clip_end = d * 3
    # Shift so the ground origin lands on the requested anchor pixel.
    ax, ay = cfg["anchor"]
    cam_data.shift_x = -(ax - 0.5)
    cam_data.shift_y = (ay - 0.5) * h / w
    cam = bpy.data.objects.new(RIG_NAME + "_cam", cam_data)
    col.objects.link(cam)
    cam.parent = rig
    cam.location = (0.0, -d * math.cos(e), d * math.sin(e))
    cam.rotation_euler = Euler((math.pi / 2 - e, 0.0, 0.0))
    scene.camera = cam

    lights = []
    if cfg["lighting"] == "default":
        # (name, direction the light comes FROM in rig space, energy, colour)
        # Rig space: camera looks along +Y, screen-right is +X.
        spec = [
            ("key", (-1.0, -0.7, 2.2), cfg["key_energy"], (1.0, 0.86, 0.70)),
            ("fill", (1.2, -0.4, 0.4), 0.7, (0.55, 0.62, 0.85)),
            ("rim", (0.3, 1.0, 0.6), 2.5, (1.0, 0.75, 0.55)),
        ]
        for name, frm, energy, color in spec:
            ld = bpy.data.lights.new(RIG_NAME + "_" + name, "SUN")
            ld.energy = energy
            ld.color = color
            ld.angle = math.radians(3.0)
            # Only the key light casts shadows: one clean shadow per sprite.
            ld.use_shadow = name == "key"
            lo = bpy.data.objects.new(RIG_NAME + "_" + name, ld)
            col.objects.link(lo)
            lo.parent = rig
            lo.rotation_euler = _look_rotation(-Vector(frm))
            lights.append(lo)
        # Dim, warm ambient so shadows are dark but not pure black.
        world = bpy.data.worlds.get(RIG_NAME + "_world") or bpy.data.worlds.new(RIG_NAME + "_world")
        world.use_nodes = True
        bg = world.node_tree.nodes.get("Background")
        if bg:
            bg.inputs[0].default_value = (*cfg["ambient"][:3], 1.0)
            bg.inputs[1].default_value = 1.0
        scene.world = world

    # Shadow catcher plane for the shadow pass.
    me = bpy.data.meshes.new(RIG_NAME + "_ground")
    s = 50.0
    me.from_pydata([(-s, -s, 0), (s, -s, 0), (s, s, 0), (-s, s, 0)], [], [(0, 1, 2, 3)])
    ground = bpy.data.objects.new(RIG_NAME + "_ground", me)
    col.objects.link(ground)
    ground.is_shadow_catcher = True
    ground.hide_render = True
    return rig, cam, ground, lights


def _configure_render(scene, cfg):
    r = scene.render
    r.engine = "CYCLES"
    w, h = cfg["frame_size"]
    r.resolution_x = w
    r.resolution_y = h
    r.resolution_percentage = 100
    r.pixel_aspect_x = r.pixel_aspect_y = 1.0
    r.film_transparent = True
    r.use_persistent_data = True
    r.image_settings.file_format = "PNG"
    r.image_settings.color_mode = "RGBA"
    r.image_settings.color_depth = "8"
    scene.cycles.samples = int(cfg["samples"])
    scene.cycles.use_denoising = bool(cfg["denoise"])
    scene.cycles.filter_width = float(cfg["filter_width"])
    scene.cycles.device = "CPU"
    scene.cycles.max_bounces = 4
    scene.cycles.transparent_max_bounces = int(cfg["transparent_bounces"])
    # "Standard" keeps colours punchy and predictable for palette mapping.
    scene.view_settings.view_transform = "Standard"
    scene.view_settings.look = "None"
    scene.view_settings.exposure = 0.0
    scene.view_settings.gamma = 1.0


# ---------------------------------------------------------------------------
# main entry
# ---------------------------------------------------------------------------

def render(config, base_dir="."):
    cfg = dict(DEFAULTS)
    cfg.update(config)
    scene = bpy.context.scene
    out_dir = os.path.abspath(os.path.join(base_dir, cfg["output"]))
    os.makedirs(out_dir, exist_ok=True)
    # Raw renders are bake input, not game assets: keep Godot from importing
    # them when the output folder lives inside the project.
    open(os.path.join(out_dir, ".gdignore"), "a").close()

    layers = cfg["layers"]
    layer_objs = {l["name"]: _objects_for_layer(l) for l in layers}
    all_objs = {o for objs in layer_objs.values() for o in objs}
    arm = bpy.data.objects.get(cfg["armature"]) if cfg.get("armature") else None
    if cfg.get("armature") and arm is None:
        raise ValueError("armature not found: %s" % cfg["armature"])

    rig, cam, ground, rig_lights = _setup_rig(scene, cfg)
    _configure_render(scene, cfg)

    # Remember state we touch so the .blend is left as we found it.
    saved = {o.name: (o.hide_render, o.is_holdout, o.visible_camera) for o in all_objs}
    other_lights = []
    if cfg["lighting"] == "default":
        for o in scene.objects:
            if o.type == "LIGHT" and o not in rig_lights and not o.hide_render:
                other_lights.append(o)
                o.hide_render = True
    # Objects in the scene that are in no layer must not show up.
    stray = [o for o in scene.objects if o not in all_objs and o.type not in {"LIGHT", "CAMERA", "EMPTY", "ARMATURE"}
             and o is not ground and not o.hide_render]
    for o in stray:
        o.hide_render = True

    n_dirs = max(1, int(cfg["directions"]))
    manifest = {
        "format": "retro_iso_manifest",
        "version": 1,
        "frame_size": cfg["frame_size"],
        "directions": n_dirs,
        "elevation": cfg["elevation"],
        "pixels_per_unit": cfg["pixels_per_unit"],
        "prop_azimuth": cfg["prop_azimuth"],
        "layers": [l["name"] for l in layers],
        "actions": [],
        "shadow": bool(cfg["shadow"]),
        "files": {},
    }
    # Ground outlines of static props, in screen pixels around the anchor.
    az = math.radians(cfg["prop_azimuth"]) if n_dirs == 1 else 0.0
    ppu = cfg["pixels_per_unit"]
    sin_e, cos_e = math.sin(math.radians(cfg["elevation"])), math.cos(math.radians(cfg["elevation"]))

    def to_screen(x, y, z=None):
        rx = x * math.cos(-az) - y * math.sin(-az)
        ry = x * math.sin(-az) + y * math.cos(-az)
        p = [round(rx * ppu, 2), round(-ry * ppu * sin_e, 2)]
        return p if z is None else p + [round(z * ppu * cos_e, 2)]

    fps_out, markers_out = {}, {}
    for l in layers:
        if "footprint" in l:
            fps_out[l["name"]] = [to_screen(x, y) for x, y in l["footprint"]]
        if "markers" in l:
            markers_out[l["name"]] = {k: to_screen(*p) for k, p in l["markers"].items()}
    if fps_out:
        manifest["footprints"] = fps_out
    if markers_out:
        manifest["markers"] = markers_out

    def set_pass(active_layer):
        """active_layer None == shadow pass. Priority: hidden < holdout < active,
        so objects shared by several layers (a body in every outfit) work."""
        for objs in layer_objs.values():
            for o in objs:
                if active_layer is None:
                    o.hide_render, o.is_holdout, o.visible_camera = False, False, False
                else:
                    o.hide_render = True
        if active_layer is not None:
            for h in active_layer.get("holdout", []):
                for o in layer_objs[h]:
                    o.hide_render, o.is_holdout, o.visible_camera = False, True, True
            for o in layer_objs[active_layer["name"]]:
                o.hide_render, o.is_holdout, o.visible_camera = False, False, True
        ground.hide_render = active_layer is not None

    passes = ([] if cfg["shadow"] == "only" else list(layers)) + ([None] if cfg["shadow"] else [])
    total = 0
    try:
        for a in cfg["actions"]:
            _assign_action(arm, a.get("action"))
            frames = _sample_frames(a)
            manifest["actions"].append({
                "name": a["name"], "frames": len(frames),
                "fps": a.get("fps", 10), "loop": a.get("loop", True),
            })
            for d in range(n_dirs):
                if n_dirs == 1:
                    rig.rotation_euler = (0, 0, math.radians(cfg["prop_azimuth"]))
                else:
                    phi = 360.0 * d / n_dirs
                    rig.rotation_euler = (0, 0, math.radians(phi - 90.0))
                for fi, f in enumerate(frames):
                    fint = int(math.floor(f))
                    scene.frame_set(fint, subframe=f - fint)
                    for p in passes:
                        lname = "_shadow" if p is None else p["name"]
                        set_pass(p)
                        rel = "%s/%s/d%02d_f%03d.png" % (lname, a["name"], d, fi)
                        path = os.path.join(out_dir, rel)
                        os.makedirs(os.path.dirname(path), exist_ok=True)
                        scene.render.filepath = path
                        bpy.ops.render.render(write_still=True)
                        total += 1
                _log("%s dir %d/%d done" % (a["name"], d + 1, n_dirs))
        # Where the ground origin actually projects (for the anchor).
        bpy.context.view_layer.update()
        co = world_to_camera_view(scene, cam, Vector((0, 0, 0)))
        w, h = cfg["frame_size"]
        manifest["anchor"] = [co.x * w, (1.0 - co.y) * h]
    finally:
        for o in all_objs:
            if o.name in saved:
                o.hide_render, o.is_holdout, o.visible_camera = saved[o.name]
        for o in other_lights + stray:
            o.hide_render = False

    manifest["file_pattern"] = "{layer}/{action}/d{dir:02d}_f{frame:03d}.png"
    with open(os.path.join(out_dir, "manifest.json"), "w") as f:
        json.dump(manifest, f, indent=2)
    _log("rendered %d images -> %s" % (total, out_dir))
    return manifest


def main():
    argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    if not argv:
        print(__doc__)
        sys.exit(1)
    cfg_path = os.path.abspath(argv[0])
    with open(cfg_path) as f:
        cfg = json.load(f)
    render(cfg, os.path.dirname(cfg_path))


if __name__ == "__main__":
    main()
