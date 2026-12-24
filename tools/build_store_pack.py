#!/usr/bin/env python3
"""Turn the output of export_png_pack.gd into store-ready zips (needs Pillow).

  python tools/build_store_pack.py EXPORT_DIR dist

Writes dist/<pack>.zip (full), dist/<pack>_free_sample.zip, and dist/media/
(cover, GIFs, contact sheets) for the store page. Checks the export first.
"""
import json
import shutil
import sys
from pathlib import Path

from PIL import Image, ImageDraw

NAME = "retro_iso_wuxia_village"
HERE = Path(__file__).resolve().parent
LOOKS = {"warrior": ["armor", "hair", "sword"], "mage": ["robe", "hair", "staff"], "villager": ["tunic", "hair"]}
SAMPLE = ["characters/hero/hero.json", "characters/hero/looks/villager/idle.png",
          "characters/hero/looks/villager/walk.png", "characters/hero/looks/villager/idle_shadow.png",
          "characters/hero/looks/villager/walk_shadow.png", "scenery/tree_b.png", "scenery/tree_b_shadow.png",
          "scenery/tree_b.json", "terrain/grass.png"]
SHADOW = 0.42

README = """RETRO ISO WUXIA VILLAGE
{edition}

CHARACTER SHEETS
  8 rows = directions, top to bottom: E, SE, S, SW, W, NW, N, NE
  Columns = animation frames. Cell size, anchor, fps and loop flags are in the JSON.
  hero cell 240x284, ghoul cell 208x201. The figure itself is about 90 px tall;
  the cell is large so that weapon swings and the death fall never get cut off.
  Put the anchor pixel of the cell at the character's position on the ground.
{layers}
SHADOWS
  Separate sheets, solid black. Draw them under the sprite at about 42% opacity.
  Hero: looks/<look>/<action>_shadow.png. Ghoul: shadow/<action>.png.

TERRAIN
  Seamless 384x256 sheets = 8x8 tiles of 48x32 px. Straight (not diamond) grid.

SCENERY
  The JSON has the anchor and, for buildings, the footprint outline and lantern
  positions in px relative to the anchor. A lantern is [x, y, height]:
  draw it at (x, y - height).

IMPORT SETTINGS
  Use nearest-neighbour / point filtering and no texture compression.
  All pixels are fully opaque or fully transparent.

preview.html: open in a browser to play the animations.

HOW IT WAS MADE
  3D models, rigs and animations were built and rendered in Blender by Python
  scripts, and those scripts were written with an AI assistant (Claude).
  No image-generation model and no third-party art was used.
  The Godot 4 source project is open source: https://github.com/greckf/tth

LICENSE
  MIT, see LICENSE.txt. Commercial use is allowed.
"""
LAYERS = """
PAPERDOLL LAYERS (characters/hero/layers)
  Every layer has the same cell and anchor. Draw at the same position, in order:
  one outfit (tunic / robe / armor), then hair, then sword or staff.
  Outfits already include the body. characters/hero/looks has three
  combinations flattened for you: warrior, mage, villager.
  characters/hero/shadow has one shadow per outfit and weapon. To combine two,
  merge them first and then apply the opacity, or the overlap gets too dark.
"""


def rgba(p):
    return Image.open(p).convert("RGBA")


def check(src):
    """Sheet sizes match the JSON, and stacked layers equal the flattened looks."""
    frames = 0
    for name in ("hero", "ghoul"):
        root = src / "characters" / name
        info = json.loads((root / f"{name}.json").read_text())
        w, h = info["cell"]
        for sheet in root.rglob("*.png"):
            n = info["actions"][sheet.stem.removesuffix("_shadow")]["frames"]
            assert Image.open(sheet).size == (w * n, h * 8), sheet
            im = rgba(sheet)
            assert set(im.getchannel("A").tobytes()) <= {0, 255}, f"soft alpha in {sheet}"
            is_shadow = "shadow" in str(sheet.relative_to(root))
            for d in range(0 if is_shadow else 8):  # a sword lying flat casts no visible shadow
                for f in range(n):
                    assert im.crop((f * w, d * h, (f + 1) * w, (d + 1) * h)).getbbox(), f"empty frame {sheet} {d},{f}"
            frames += n * 8
    root = src / "characters/hero"
    for look, layers in LOOKS.items():
        for sheet in (root / "looks" / look).glob("*.png"):
            if sheet.stem.endswith("_shadow"):
                continue
            stack = Image.new("RGBA", Image.open(sheet).size)
            for l in layers:
                stack.alpha_composite(rgba(root / "layers" / l / sheet.name))
            assert stack.tobytes() == rgba(sheet).tobytes(), sheet
    for f in ("grass", "dirt", "cobble"):  # no visible line at the wrap or in the middle
        im = Image.open(src / f"terrain/{f}.png").convert("L")
        for im in (im, im.transpose(Image.Transpose.TRANSPOSE)):
            w, h = im.size
            px = im.load()
            step = [sum(abs(px[x, y] - px[x - 1, y]) for y in range(h)) / h for x in range(w)]
            usual = sorted(step)[int(w * 0.98)]
            assert max(step[0], step[w // 2]) <= usual * 1.15, f"seam in {f}"
    return frames


def preview_html(folder):
    """A viewer that works from file://, so the metadata is inlined."""
    sets = {}
    for name in ("hero", "ghoul"):
        info_file = folder / "characters" / name / f"{name}.json"
        if not info_file.exists():
            continue
        info = json.loads(info_file.read_text())
        base = f"characters/{name}/"
        ext = "_shadow.png" if name == "hero" else ".png"
        dirs = {look: f"{base}looks/{look}/" for look in LOOKS} if name == "hero" else {name: base}
        for label, d in dirs.items():
            acts = {a: v for a, v in info["actions"].items() if (folder / d / f"{a}.png").exists()}
            if acts:
                sets[label] = {"path": d, "shadow": d if name == "hero" else base + "shadow/", "ext": ext, "cell": info["cell"], "actions": acts}
    html = (HERE / "store_preview.html").read_text()
    (folder / "preview.html").write_text(html.replace("/*DATA*/null", json.dumps(sets)))


def pack(src, out, name, files, edition, layers):
    folder = out / name
    shutil.rmtree(folder, ignore_errors=True)
    for f in files:
        (folder / f).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(src / f, folder / f)
    (folder / "README.txt").write_text(README.format(edition=edition, layers=layers))
    shutil.copy(HERE.parent / "LICENSE", folder / "LICENSE.txt")
    preview_html(folder)
    shutil.make_archive(str(out / name), "zip", out, name)


# --- store images ----------------------------------------------------------

class Scene:
    def __init__(self, src, size, ground="cobble"):
        self.src = src
        tile = rgba(src / f"terrain/{ground}.png")
        self.im = Image.new("RGBA", size)
        for x in range(0, size[0], tile.width):
            for y in range(0, size[1], tile.height):
                self.im.paste(tile, (x, y))

    def _put(self, sprite, shadow, anchor, pos):
        at = (round(pos[0] - anchor[0]), round(pos[1] - anchor[1]))
        for im, op in ((shadow, SHADOW), (sprite, 1)):
            if im:
                im = im.copy()
                im.putalpha(im.getchannel("A").point(lambda a: int(a * op)))
                layer = Image.new("RGBA", self.im.size)
                layer.paste(im, at)
                self.im.alpha_composite(layer)

    def char(self, look, action, d, f, pos):
        name = "ghoul" if look == "ghoul" else "hero"
        root = self.src / "characters" / name
        info = json.loads((root / f"{name}.json").read_text())
        w, h = info["cell"]
        f %= info["actions"][action]["frames"]
        box = (f * w, d * h, (f + 1) * w, (d + 1) * h)
        if name == "ghoul":
            sheet, shadow = root / f"{action}.png", root / "shadow" / f"{action}.png"
        else:
            sheet, shadow = (root / "looks" / look / f"{action}{e}.png" for e in ("", "_shadow"))
        self._put(rgba(sheet).crop(box), rgba(shadow).crop(box), info["anchor"], pos)

    def prop(self, name, pos):
        root = self.src / "scenery"
        info = json.loads((root / f"{name}.json").read_text())
        sh = root / f"{name}_shadow.png"
        self._put(rgba(root / f"{name}.png"), rgba(sh) if sh.exists() else None, info["anchor"], pos)


def gif(frames, path, ms):
    # One shared palette keeps the still background from flickering.
    pal = frames[0].convert("RGB").quantize(255)
    fs = [f.convert("RGB").quantize(palette=pal, dither=Image.Dither.NONE) for f in frames]
    fs[0].save(path, save_all=True, append_images=fs[1:], duration=ms, loop=0)


def media(src, out):
    out.mkdir(parents=True, exist_ok=True)
    s = Scene(src, (315, 250), "grass")
    s.prop("house_se", (120, 120))
    s.prop("lamp", (292, 150))
    s.char("ghoul", "attack", 4, 2, (252, 212))
    s.char("warrior", "attack", 0, 2, (165, 214))
    s.im.convert("RGB").resize((630, 500), Image.NEAREST).save(out / "cover_630x500.png")

    frames = []
    for f in range(24):  # 24 = common multiple of the 6-frame cycles, two frames per direction step
        s = Scene(src, (480, 150))
        for i, (look, act) in enumerate((("warrior", "run"), ("mage", "walk"), ("villager", "run"), ("ghoul", "walk"))):
            s.char(look, act, (f // 6 * 2 + 1) % 8, f, (60 + i * 118, 118))
        frames.append(s.im.resize((960, 300), Image.NEAREST))
    gif(frames, out / "characters.gif", 90)

    frames = []
    for f in range(6):
        s = Scene(src, (480, 170))
        for i, (look, act) in enumerate((("warrior", "attack"), ("mage", "cast"), ("ghoul", "attack"))):
            s.char(look, act, 1, f, (80 + i * 155, 118))
        frames.append(s.im.resize((960, 340), Image.NEAREST))
    gif(frames, out / "attacks.gif", 100)

    s = Scene(src, (1200, 560), "grass")
    for name, pos in (("house_se", (150, 200)), ("house_sw", (460, 200)), ("shop_se", (750, 200)), ("shop_sw", (1060, 200)),
                      ("tree_a", (130, 500)), ("tree_b", (380, 500)), ("pine", (610, 500)), ("well", (790, 500)),
                      ("lamp", (900, 500)), ("rocks", (980, 500)), ("gold", (1060, 500))):
        s.prop(name, pos)
    s.im.convert("RGB").save(out / "scenery.png")


def main():
    src, out = Path(sys.argv[1]), Path(sys.argv[2])
    out.mkdir(parents=True, exist_ok=True)
    print("character frames checked:", check(src))
    files = sorted(str(p.relative_to(src)) for p in src.rglob("*") if p.is_file())
    pack(src, out, NAME, files, "Full pack", LAYERS)
    pack(src, out, NAME + "_free_sample", SAMPLE, "Free sample: villager idle + walk, one tree, grass", "")
    media(src, out / "media")
    for z in sorted(out.glob("*.zip")):
        print(z, round(z.stat().st_size / 1e6, 2), "MB")


if __name__ == "__main__":
    main()
