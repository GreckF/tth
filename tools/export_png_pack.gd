extends SceneTree
## Exports the Mir-style example's baked .res files as an engine-agnostic
## sprite pack: PNG sheets + JSON, for Unity / GameMaker / RPG Maker / Phaser...
##
##   python examples/mir_style/blender/make_mir_assets.py --only hero_shadows
##   godot --headless --path . --script res://tools/export_png_pack.gd -- --out=/abs/dir
##
## The first step (needs bpy, not committed) renders one shadow per paperdoll
## part, so that an unarmed character does not cast a sword's shadow.
##
## Characters: one sheet per layer and action, rows = 8 directions, columns =
## frames. Every sheet of a character has the same cell size and anchor, so
## layers stack by drawing them at the same position.

const A := "res://examples/mir_style/assets/"
const DIR_NAMES := ["E", "SE", "S", "SW", "W", "NW", "N", "NE"]
const CHARACTERS := ["hero", "ghoul"]
const SCENERY := ["house_se", "house_sw", "shop_se", "shop_sw", "tree_a", "tree_b", "pine",
		"well", "lamp", "rocks", "gold", "fence"]
const TERRAIN := ["grass", "dirt", "cobble"]
## Ready-made combinations, flattened to one sheet per action.
const SHADOW_PARTS := "res://examples/mir_style/renders/hero_shadows/%s/_shadow/%s/d%02d_f%03d.png"
const LOOKS := {
	"warrior": ["armor", "hair", "sword"],
	"mage": ["robe", "hair", "staff"],
	"villager": ["tunic", "hair"],
}

var _out := ""
var _failed := false


func _init() -> void:
	for a in OS.get_cmdline_user_args():
		if a.begins_with("--out="):
			_out = a.trim_prefix("--out=")
	if _out == "":
		printerr("usage: -- --out=/absolute/directory")
		quit(1)
		return
	for c in CHARACTERS:
		_character(c)
	for s in SCENERY:
		_scenery(s)
	_terrain()
	_palette()
	quit(1 if _failed else 0)


func _pages(s: IsoSpriteSet) -> Array[Image]:
	var r: Array[Image] = []
	for p in s.pages:
		var img := p.get_image()
		if img.is_compressed():
			img.decompress()
		img.convert(Image.FORMAT_RGBA8)
		r.append(img)
	return r


## Smallest rect of the untrimmed frame that contains every frame of the set.
func _bounds(s: IsoSpriteSet) -> Rect2i:
	var b := Rect2i()
	for key in s.frames:
		var d: PackedInt32Array = s.frames[key]
		for i in range(0, d.size(), IsoSpriteSet.INTS_PER_FRAME):
			if d[i] >= 0 and d[i + 3] > 0:
				var r := Rect2i(d[i + 5], d[i + 6], d[i + 3], d[i + 4])
				b = r if b.size == Vector2i.ZERO else b.merge(r)
	return b


func _sheet(s: IsoSpriteSet, pages: Array[Image], layers: Array, action: String, b: Rect2i) -> Image:
	var n := s.get_frame_count(action)
	var img := Image.create(b.size.x * n, b.size.y * s.directions, false, Image.FORMAT_RGBA8)
	for layer in layers:
		var d: PackedInt32Array = s.frames.get("%s|%s" % [layer, action], PackedInt32Array())
		for i in d.size() / IsoSpriteSet.INTS_PER_FRAME:
			var o := i * IsoSpriteSet.INTS_PER_FRAME
			if d[o] < 0 or d[o + 3] <= 0:
				continue
			var cell := Vector2i(i % n, i / n) * b.size
			img.blend_rect(pages[d[o]], Rect2i(d[o + 1], d[o + 2], d[o + 3], d[o + 4]),
					cell + Vector2i(d[o + 5], d[o + 6]) - b.position)
	return img


func _save(img: Image, path: String) -> void:
	var full := _out.path_join(path)
	DirAccess.make_dir_recursive_absolute(full.get_base_dir())
	if img.save_png(full) != OK:
		printerr("cannot write ", full)
		_failed = true


func _json(data: Dictionary, path: String) -> void:
	var f := FileAccess.open(_out.path_join(path), FileAccess.WRITE)
	f.store_string(JSON.stringify(data, "  ", false))


func _anchor(s: IsoSpriteSet, b: Rect2i) -> Array:
	return [snappedf(s.anchor.x - b.position.x, 0.01), snappedf(s.anchor.y - b.position.y, 0.01)]


## Vectors -> arrays, so the JSON is readable outside Godot.
func _plain(v: Variant) -> Variant:
	if v is Vector2 or v is Vector2i:
		return [snappedf(v.x, 0.01), snappedf(v.y, 0.01)]
	if v is Vector3:
		return [snappedf(v.x, 0.01), snappedf(v.y, 0.01), snappedf(v.z, 0.01)]
	if v is Dictionary:
		var d := {}
		for k in v:
			d[k] = _plain(v[k])
		return d
	if v is Array or v is PackedVector2Array:
		var a := []
		for x in v:
			a.append(_plain(x))
		return a
	return v


func _character(name: String) -> void:
	var s: IsoSpriteSet = load(A + name + ".res")
	var pages := _pages(s)
	var b := _bounds(s)
	var actions := {}
	for a in s.actions:
		actions[a] = {"frames": s.get_frame_count(a), "fps": s.get_fps(a), "loop": s.is_looping(a)}
	var layers := Array(s.layers)
	var root := "characters/%s/" % name
	for a in actions:
		for l in layers:
			_save(_sheet(s, pages, [l], a, b), root + "layers/%s/%s.png" % [l, a] if layers.size() > 1 else root + a + ".png")
		var shadow := _sheet(s, pages, [IsoSpriteSet.SHADOW_LAYER], a, b)
		if name != "hero":
			_save(shadow, root + "shadow/%s.png" % a)
			continue
		for part in ["tunic", "robe", "armor", "sword", "staff"]:
			_save(_part_shadow(shadow, [part], a, s, b), root + "shadow/%s/%s.png" % [part, a])
		for look in LOOKS:
			_save(_sheet(s, pages, LOOKS[look], a, b), root + "looks/%s/%s.png" % [look, a])
			_save(_part_shadow(shadow, LOOKS[look], a, s, b), root + "looks/%s/%s_shadow.png" % [look, a])
	_json({"cell": [b.size.x, b.size.y], "anchor": _anchor(s, b), "rows": DIR_NAMES,
			"actions": actions, "layers": layers, "shadow_opacity": 0.42}, root + name + ".json")
	print(name, " cell ", b.size, " layers ", layers, " actions ", actions.keys())


## Pixels of the full shadow that belong to [param parts]. The part renders are
## noisy at the edges, so they are grown by a pixel and only select from it.
func _part_shadow(full: Image, parts: Array, action: String, s: IsoSpriteSet, b: Rect2i) -> Image:
	var out := Image.create(full.get_width(), full.get_height(), false, Image.FORMAT_RGBA8)
	var n := s.get_frame_count(action)
	for part in parts:
		if part == "hair":  # rendered together with every outfit
			continue
		for d in s.directions:
			for f in n:
				var path := ProjectSettings.globalize_path(SHADOW_PARTS % [part, action, d, f])
				var img := Image.load_from_file(path)
				if img == null:
					_failed = true
					return out
				var mask := BitMap.new()
				mask.create_from_image_alpha(img, 0.25)
				mask.grow_mask(1, Rect2i(Vector2i.ZERO, img.get_size()))
				var sel := mask.convert_to_image()  # L8: white = selected
				var cell := Vector2i(f, d) * b.size
				for y in b.size.y:
					for x in b.size.x:
						var p := cell + Vector2i(x, y)
						if full.get_pixelv(p).a > 0.5 and sel.get_pixel(x + b.position.x, y + b.position.y).r > 0.5:
							out.set_pixelv(p, Color.BLACK)
	return out


func _scenery(name: String) -> void:
	var s: IsoSpriteSet = load(A + name + ".res")
	var pages := _pages(s)
	var b := _bounds(s)
	for l in s.layers:
		_save(_sheet(s, pages, [l], "static", b), "scenery/%s.png" % l if s.layers.size() > 1 else "scenery/%s.png" % name)
	var info := {"size": [b.size.x, b.size.y], "anchor": _anchor(s, b), "has_shadow": false}
	if s.frames.has(IsoSpriteSet.SHADOW_LAYER + "|static"):
		_save(_sheet(s, pages, [IsoSpriteSet.SHADOW_LAYER], "static", b), "scenery/%s_shadow.png" % name)
		info["has_shadow"] = true
	# Both are per layer in the .res; every prop that has them has one layer.
	for k in ["footprints", "markers"]:
		var per_layer: Dictionary = s.meta.get(k, {})
		if per_layer.has(name):
			info[k.trim_suffix("s") if k == "footprints" else k] = _plain(per_layer[name])
	_json(info, "scenery/%s.json" % name)
	print(name, " ", b.size, " meta ", s.meta.keys())


func _terrain() -> void:
	var ts: TileSet = load(A + "terrain.res")
	var img: Image = (ts.get_source(ts.get_source_id(0)) as TileSetAtlasSource).texture.get_image()
	if img.is_compressed():
		img.decompress()
	img.convert(Image.FORMAT_RGBA8)
	var h := img.get_height() / TERRAIN.size()
	for i in TERRAIN.size():
		_save(img.get_region(Rect2i(0, i * h, img.get_width(), h)), "terrain/%s.png" % TERRAIN[i])
	print("terrain ", img.get_size())


func _palette() -> void:
	var p: RetroPalette = load(A + "mir_auto.res")
	var gpl := "GIMP Palette\nName: village256\nColumns: 16\n#\n"
	var img := Image.create(16, ceili(p.colors.size() / 16.0), false, Image.FORMAT_RGBA8)
	for i in p.colors.size():
		var c: Color = p.colors[i]
		img.set_pixel(i % 16, i / 16, c)
		gpl += "%d %d %d c%d\n" % [c.r8, c.g8, c.b8, i]
	_save(img, "palette/village256.png")
	FileAccess.open(_out.path_join("palette/village256.gpl"), FileAccess.WRITE).store_string(gpl)
