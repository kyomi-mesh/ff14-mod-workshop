"""Offline Blender texture atlas transfer. See texture.example.json."""
import argparse
import hashlib
import json
import math
from pathlib import Path
import struct
import sys
import zlib

import bpy
import bmesh
import numpy as np


def require(test, message):
    if not test:
        raise ValueError(message)


def keys(d, allowed, label):
    require(isinstance(d, dict), f"{label} must be an object")
    unknown = set(d) - set(allowed)
    require(not unknown, f"unknown {label} fields: {sorted(unknown)}")


def obj(name):
    o = bpy.context.scene.objects.get(name)
    require(o and o.type == "MESH", f"mesh not found in active scene: {name!r}")
    require(len(o.data.polygons), f"mesh has no faces: {name}")
    require(abs(o.matrix_world.to_3x3().determinant()) > 1e-10, f"degenerate transform: {name}")
    return o


def uv(o, name):
    require(isinstance(name, str) and o.data.uv_layers.get(name), f"UV {name!r} missing on {o.name}")
    return name


def png(path, pixels):
    """Write row-reversed Blender pixels as a lossless 16-bit grayscale/RGB/RGBA PNG."""
    if pixels.ndim == 2:
        pixels = pixels[:, :, None]
    h, w, n = pixels.shape
    color_type = {1: 0, 3: 2, 4: 6}[n]
    quantized = np.rint(np.clip(pixels[::-1], 0, 1) * 65535).astype(">u2")
    compressed = zlib.compress(b"".join(b"\0" + row.tobytes() for row in quantized), 6)

    def chunk(kind, data):
        item = kind + data
        return struct.pack(">I", len(data)) + item + struct.pack(">I", zlib.crc32(item))

    header = struct.pack(">IIBBBBB", w, h, 16, color_type, 0, 0, 0)
    path.write_bytes(b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", header) + chunk(b"IDAT", compressed) + chunk(b"IEND", b""))


def srgb_encode(linear):
    c = np.clip(linear, 0, 1)
    return np.where(c <= 0.0031308, 12.92 * c, 1.055 * np.power(c, 1 / 2.4) - 0.055)


def face_selection(o, names):
    if names is None:
        return {p.index for p in o.data.polygons}
    require(isinstance(names, list) and names and all(isinstance(x, str) and x for x in names),
            f"project groups on {o.name} must be a nonempty list of vertex-group names")
    slots = []
    for name in names:
        vg = o.vertex_groups.get(name)
        require(vg, f"missing vertex group {name!r} on {o.name}")
        slots.append(vg.index)
    member = {v.index for v in o.data.vertices if any(x.group in slots and x.weight >= 0.5 for x in v.groups)}
    return {p.index for p in o.data.polygons if all(i in member for i in p.vertices)}


def regions_for(cfg, source, target):
    all_src = face_selection(source, None)
    all_dst = face_selection(target, None)
    raw = cfg.get("regions")
    if not raw:
        require(cfg.get("confirm_whole_surface") is True,
                "Bake needs matched regions or explicit confirm_whole_surface for a well-separated test mesh.")
        return [("whole_surface", all_src, all_dst)]
    require(isinstance(raw, list), "regions must be a list")
    seen = set()
    result = []
    names = set()
    for region in raw:
        keys(region, ("name", "source_groups", "target_groups"), "region")
        name = region.get("name")
        require(isinstance(name, str) and name and name not in names, "regions require distinct names")
        names.add(name)
        require("source_groups" in region and "target_groups" in region, f"{name}: both group lists required")
        require(region["source_groups"] is not None and region["target_groups"] is not None,
                f"{name}: explicitly name regional vertex groups")
        ss = face_selection(source, region["source_groups"])
        tt = face_selection(target, region["target_groups"])
        require(ss and tt, f"{name}: no faces completely covered by the named group(s)")
        require(not (seen & tt), f"{name}: target face overlaps another region")
        seen.update(tt)
        result.append((name, ss, tt))
    require(seen == all_dst, f"target regions omit {len(all_dst - seen)} faces; fix groups, do not bake an incomplete sock")
    return result


def image_for(item, directory):
    name, file = item.get("image"), item.get("file")
    require(bool(name) ^ bool(file), f"map {item['name']}: set exactly one of image or file")
    if file:
        p = (directory / file).resolve(strict=True)
        original = bpy.data.images.load(str(p), check_existing=False)
        im = original
    else:
        original = bpy.data.images.get(name)
        require(original, f"image datablock not found: {name!r}")
        im = original.copy()
    require(im.source == "FILE", f"{item['name']}: source must be a single standard file-backed image, not UDIM/sequence")
    # Color goes through linear space internally. Data/packed maps bypass color conversion.
    try:
        im.colorspace_settings.name = item.get("source_colorspace", "sRGB" if item["kind"] == "color" else "Non-Color")
        im.alpha_mode = "CHANNEL_PACKED"
    except RuntimeError as exc:
        raise ValueError(f"Blender OCIO does not support the requested color space on {item['name']}") from exc
    require(im.size[0] and im.size[1], f"image unavailable: {name or file}")
    return im


def via_uv(tree, im, uv_name, channel):
    tex = tree.nodes.new("ShaderNodeTexImage")
    tex.image = im
    tex.extension = "CLIP"
    tex.interpolation = "Linear"
    n = tree.nodes.new("ShaderNodeUVMap")
    n.uv_map = uv_name
    tree.links.new(n.outputs["UV"], tex.inputs["Vector"])
    if channel == "RGB":
        return tex.outputs["Color"]
    if channel == "A":
        return tex.outputs["Alpha"]
    sep = tree.nodes.new("ShaderNodeSeparateColor")
    tree.links.new(tex.outputs["Color"], sep.inputs[0])
    return sep.outputs[{"R": "Red", "G": "Green", "B": "Blue"}[channel]]


def emission(im=None, uv_name=None, channel="RGB"):
    mat = bpy.data.materials.new("TEMP / source sample")
    mat.use_nodes = True
    tree = mat.node_tree
    tree.nodes.clear()
    n = tree.nodes.new("ShaderNodeEmission")
    n.inputs["Color"].default_value = (1, 1, 1, 1)
    if im is not None:
        tree.links.new(via_uv(tree, im, uv_name, channel), n.inputs["Color"])
    out = tree.nodes.new("ShaderNodeOutputMaterial")
    tree.links.new(n.outputs[0], out.inputs["Surface"])
    return mat


def region_mesh(o, faces, collection):
    data = o.data.copy()
    # Object-level modifiers/rigs are intentionally excluded: input is the prepared base pose.
    require(not data.shape_keys, f"{o.name}: prepare frozen bake geometry as a separate mesh (shape keys present)")
    if len(faces) != len(data.polygons):
        bm = bmesh.new()
        try:
            bm.from_mesh(data)
            bm.faces.ensure_lookup_table()
            delete = [f for f in bm.faces if f.index not in faces]
            bmesh.ops.delete(bm, geom=delete, context="FACES")
            bm.to_mesh(data)
        finally:
            bm.free()
    ret = bpy.data.objects.new("TEMP / " + o.name, data)
    collection.objects.link(ret)
    ret.matrix_world = o.matrix_world.copy()
    return ret


def set_mat(o, mat):
    o.data.materials.clear()
    o.data.materials.append(mat)
    for p in o.data.polygons:
        p.material_index = 0


def bake(target, source, source_mat, target_uv, size, distance, extrusion):
    image = bpy.data.images.new("TEMP / bake", alpha=True, width=size[0], height=size[1], float_buffer=True)
    # Float intermediary keeps linear radiance and packed-data values unquantized.
    image.colorspace_settings.name = "Non-Color"
    target_mat = emission()
    node = target_mat.node_tree.nodes.new("ShaderNodeTexImage")
    node.image = image
    target_mat.node_tree.nodes.active = node
    set_mat(target, target_mat)
    if source:
        set_mat(source, source_mat)
    for o in bpy.context.selected_objects:
        o.select_set(False)
    target.select_set(True)
    if source:
        source.select_set(True)
    bpy.context.view_layer.objects.active = target
    target.data.uv_layers.active = target.data.uv_layers[target_uv]
    try:
        op = bpy.ops.object.bake(type="EMIT", use_selected_to_active=source is not None,
                                 max_ray_distance=distance, cage_extrusion=extrusion, margin=0,
                                 use_clear=True, uv_layer=target_uv)
        require("FINISHED" in op, "Cycles bake did not finish")
        data = np.empty(size[0] * size[1] * 4, dtype=np.float32)
        image.pixels.foreach_get(data)
        data = data.reshape((size[1], size[0], 4))
        require(np.isfinite(data).all(), "non-finite samples in bake output")
        return data[:, :, :3].copy()
    finally:
        bpy.data.materials.remove(target_mat, do_unlink=True)
        bpy.data.images.remove(image, do_unlink=True)


def padding(atlases, mask, steps):
    """Grow exact edge texels without overwriting an existing atlas interior."""
    for _ in range(steps):
        if mask.all():
            break
        prev = mask.copy()
        for d, s in [
            ((slice(1, None), slice(None)), (slice(None, -1), slice(None))),
            ((slice(None, -1), slice(None)), (slice(1, None), slice(None))),
            ((slice(None), slice(1, None)), (slice(None), slice(None, -1))),
            ((slice(None), slice(None, -1)), (slice(None), slice(1, None))),
        ]:
            grow = ~mask[d] & prev[s]
            if np.any(grow):
                for atlas in atlases.values():
                    atlas[d][grow] = atlas[s][grow]
                mask[d][grow] = True


def preview_material(title, images, uv_name, items):
    mat = bpy.data.materials.new(title)
    mat.use_nodes = True
    tree = mat.node_tree
    shader = next(n for n in tree.nodes if n.type == "BSDF_PRINCIPLED")
    role_socket = {"base_color": "Base Color", "alpha": "Alpha", "roughness": "Roughness",
                   "metallic": "Metallic", "normal": "Normal"}
    for m in items:
        role = m.get("role")
        if role not in role_socket:
            continue
        link = via_uv(tree, images[m["name"]], uv_name, m.get("preview_channel", m.get("channel", "RGB")))
        if role == "normal":
            node = tree.nodes.new("ShaderNodeNormalMap")
            node.uv_map = uv_name
            tree.links.new(link, node.inputs["Color"])
            link = node.outputs["Normal"]
        tree.links.new(link, shader.inputs[role_socket[role]])
        if role == "base_color" and m.get("rgba") and not any(x.get("role") == "alpha" for x in items):
            tree.links.new(link.node.outputs["Alpha"], shader.inputs["Alpha"])
    # A neutral preview only; game shader/material options are not converted.
    return mat


def output_copy(original, name, collection, mat):
    o = original.copy()
    o.data = original.data.copy()
    collection.objects.link(o)
    o.name = name
    o.hide_render = False
    o.hide_set(False)
    set_mat(o, mat)
    return o


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--config", type=Path, required=True)
    p.add_argument("--out", type=Path, required=True)
    args = p.parse_args(sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else [])
    cfg_path = args.config.resolve(strict=True)
    cfg = json.loads(cfg_path.read_text(encoding="utf-8-sig"))
    keys(cfg, ("source", "target", "source_uv", "target_uv", "mode", "confirm_uv_compatible",
               "confirm_target_uv_nonoverlap", "confirm_whole_surface", "regions", "ray_distance",
               "extrusion", "size", "padding", "max_missing_fraction", "maps"), "config")
    require(bpy.data.filepath and bpy.context.mode == "OBJECT", "Load a prepared .blend in Object Mode.")
    source, target = obj(cfg.get("source")), obj(cfg.get("target"))
    require(source is not target, "source and target must be distinct objects")
    su, tu = uv(source, cfg.get("source_uv")), uv(target, cfg.get("target_uv"))
    mode = cfg.get("mode")
    require(mode in {"reuse", "bake"}, "mode must be reuse or bake")
    items = cfg.get("maps")
    require(isinstance(items, list) and 0 < len(items) <= 12, "configure 1–12 maps")
    names, roles = set(), set()
    for m in items:
        keys(m, ("name", "image", "file", "kind", "channel", "rgba", "role", "preview_channel", "source_colorspace"), "map")
        name, kind = m.get("name"), m.get("kind")
        require(isinstance(name, str) and 0 < len(name) < 55 and
                all(c in "abcdefghijklmnopqrstuvwxyz0123456789_-" for c in name) and name not in names,
                "map names must be distinct lowercase ASCII filename components")
        names.add(name)
        require(kind in {"color", "data", "scalar", "tangent_normal"}, f"{name}: unknown kind")
        channel = m.get("channel", "RGB")
        require(channel in {"RGB", "R", "G", "B", "A"} and ((kind == "scalar") == (channel != "RGB")),
                f"{name}: scalar requires a single R/G/B/A; other kinds require RGB")
        require(not m.get("rgba") or kind in {"color", "data"}, f"{name}: rgba only valid on color/data")
        role = m.get("role")
        require(role in {None, "base_color", "alpha", "roughness", "metallic", "normal"}, f"{name}: unknown preview role")
        require(role is None or role not in roles, f"{name}: duplicate preview role {role!r}")
        roles.add(role)
        require(m.get("preview_channel", channel) in {"RGB", "R", "G", "B", "A"}, f"{name}: invalid preview_channel")
        require(mode != "bake" or kind != "tangent_normal",
                f"{name}: tangent-space normals need basis conversion for new UVs; not supported in bake mode")
    if mode == "reuse":
        require(cfg.get("confirm_uv_compatible") is True,
                "Reuse requires confirmation that corresponding features have compatible UVs and normal orientation.")
    else:
        require(cfg.get("confirm_target_uv_nonoverlap") is True,
                "Confirm that the target has a non-overlapping 0–1 UV atlas before baking.")
        require(not source.data.shape_keys and not target.data.shape_keys,
                "Bake requires frozen meshes; put matching pose copies without shape keys in the prepared scene.")
        require(not any(m.show_render for o in (source, target) for m in o.modifiers),
                "Bake requires frozen meshes; apply or disable render modifiers on the prepared copies.")
        target_uv = target.data.uv_layers[tu]
        require(all(-1e-6 <= component <= 1 + 1e-6
                    for loop in target_uv.data for component in loop.uv),
                "Target UVs must fit in 0–1")
        require(all(-1e-6 <= component <= 1 + 1e-6
                    for loop in source.data.uv_layers[su].data for component in loop.uv),
                "Source UVs must fit in 0–1; tiling/UDIM not supported")
        size = cfg.get("size", [1024, 1024])
        require(isinstance(size, list) and len(size) == 2 and
                all(type(v) is int and 32 <= v <= 4096 for v in size) and size[0] * size[1] <= 4194304,
                "size is [width, height], 32–4096 per axis, at most 4,194,304 pixels")
        distance, extrusion = float(cfg.get("ray_distance", 0)), float(cfg.get("extrusion", 0))
        require(math.isfinite(distance) and distance > 0 and math.isfinite(extrusion) and 0 <= extrusion < distance,
                "bake requires positive finite ray_distance, with 0 <= extrusion < ray_distance (Blender scene units)")
        steps = cfg.get("padding", 4)
        require(type(steps) is int and 0 <= steps <= 32, "padding must be integer 0–32")
        max_missing = float(cfg.get("max_missing_fraction", 0.005))
        require(0 <= max_missing <= 0.05, "max_missing_fraction must be 0–0.05")
        regions = regions_for(cfg, source, target)

    source_images = {m["name"]: image_for(m, cfg_path.parent) for m in items}
    outputs = {m["name"]: dict(m) for m in items}
    out = args.out.resolve()
    require(not out.exists(), f"output path exists; choose a new directory: {out}")
    out.mkdir(parents=True, exist_ok=False)
    overlap = []
    counts = []
    new_images = {}
    if mode == "bake":
        collection = bpy.data.collections.new("TEMP / transfer")
        bpy.context.scene.collection.children.link(collection)
        scene = bpy.context.scene
        scene.render.engine = "CYCLES"
        scene.cycles.samples = 1
        scene.cycles.device = "CPU"
        scene.render.threads_mode = "FIXED"
        scene.render.threads = 4
        occupied = np.zeros((size[1], size[0]), dtype=bool)
        all_hits = occupied.copy()
        atlases = {m["name"]: np.zeros((size[1], size[0], 1 if m["kind"] == "scalar"
                                       else 4 if m.get("rgba") else 3), dtype=np.float32) for m in items}
        white = emission()
        for label, sfaces, tfaces in regions:
            s = region_mesh(source, sfaces, collection)
            t = region_mesh(target, tfaces, collection)
            expected = bake(t, None, None, tu, size, distance, extrusion)[:, :, 0] > 0.5
            hit = expected & (bake(t, s, white, tu, size, distance, extrusion)[:, :, 0] > 0.5)
            coverage = int(expected.sum())
            missed = int((expected & ~hit).sum())
            require(coverage > 0, f"{label}: target UV region has no visible texels at configured resolution")
            duplicate = int((expected & occupied).sum())
            if duplicate:
                overlap.append({"region": label, "overlapping_texels": duplicate})
            require(duplicate <= 4, f"{label}: target UV regions overlap by {duplicate} texels; inspect atlas")
            counts.append({"region": label, "target_texels": coverage, "projection_misses": missed})
            (out / "projection_report.json").write_text(json.dumps({"regions": counts, "uv_overlap": overlap}, indent=2),
                                                         encoding="utf-8")
            require(missed / coverage <= max_missing,
                    f"{label}: {missed}/{coverage} UV texels found no source, exceeds allowed fraction")
            for m in items:
                name = m["name"]
                im = source_images[name]
                sample_mat = emission(im, su, m.get("channel", "RGB"))
                values = bake(t, s, sample_mat, tu, size, distance, extrusion)
                bpy.data.materials.remove(sample_mat, do_unlink=True)
                atlas = atlases[name]
                if m["kind"] == "scalar":
                    atlas[hit, 0] = values[hit, 0]
                else:
                    atlas[hit, :3] = values[hit]
                if m.get("rgba"):
                    sample_mat = emission(im, su, "A")
                    values = bake(t, s, sample_mat, tu, size, distance, extrusion)
                    bpy.data.materials.remove(sample_mat, do_unlink=True)
                    atlas[hit, 3] = values[hit, 0]
            occupied |= expected
            all_hits |= hit
            for o in (s, t):
                mesh = o.data
                bpy.data.objects.remove(o, do_unlink=True)
                bpy.data.meshes.remove(mesh, do_unlink=True)
        bpy.data.materials.remove(white, do_unlink=True)
        bpy.data.collections.remove(collection)
        # A visible diagnostic PNG: white = projected, red = missed, black = outside the atlas.
        diagnostic = np.zeros((*occupied.shape, 3), dtype=np.float32)
        diagnostic[all_hits] = 1
        diagnostic[occupied & ~all_hits, 0] = 1
        png(out / "projection_coverage.png", diagnostic)
        padding(atlases, all_hits.copy(), steps)
        for m in items:
            name = m["name"]
            values = atlases[name]
            if m["kind"] == "color":
                values[:, :, :3] = srgb_encode(values[:, :, :3])
            path = out / f"{name}.png"
            png(path, values)
            im = bpy.data.images.load(str(path), check_existing=False)
            im.colorspace_settings.name = "sRGB" if m["kind"] == "color" else "Non-Color"
            im.alpha_mode = "CHANNEL_PACKED"
            im.pack()
            new_images[name] = im
            if m["kind"] == "scalar":
                outputs[name].update(channel="R", preview_channel="R")
    else:
        for m in items:
            im = source_images[m["name"]]
            if not im.packed_file:
                im.pack()
            new_images[m["name"]] = im

    for im in source_images.values():
        if not im.packed_file:
            im.pack()
    collection = bpy.data.collections.new("纹理适配 / source and result")
    bpy.context.scene.collection.children.link(collection)
    before = output_copy(source, "SOURCE / compare only", collection,
                         preview_material("SOURCE / material preview", source_images, su, items))
    after = output_copy(target, "RESULT / mother geometry preserved", collection,
                        preview_material("RESULT / material preview", new_images, tu, list(outputs.values())))
    min_x = min((source.matrix_world @ v.co).x for v in source.data.vertices)
    max_x = max((source.matrix_world @ v.co).x for v in source.data.vertices)
    result_min = min((target.matrix_world @ v.co).x for v in target.data.vertices)
    wm = before.matrix_world.copy()
    wm.translation.x += result_min - max_x - max((max_x - min_x) * 0.25, 0.001)
    before.matrix_world = wm
    # Hide originals in the saved preview view layer only; no original mesh/data edits.
    for o in bpy.context.selected_objects:
        o.select_set(False)
    source.hide_set(True)
    target.hide_set(True)
    after.select_set(True)
    bpy.context.view_layer.objects.active = after
    for screen in bpy.data.screens:
        for area in screen.areas:
            if area.type == "VIEW_3D":
                area.spaces.active.shading.type = "MATERIAL"
    dest = out / "texture_preview.blend"
    require("FINISHED" in bpy.ops.wm.save_as_mainfile(filepath=str(dest), check_existing=False),
            "Could not save preview")
    report = {"mode": mode, "source": source.name, "target": target.name, "target_uv": tu,
              "maps": list(outputs.values()), "regions": counts,
              "preview": dest.name, "config_sha256": hashlib.sha256(cfg_path.read_bytes()).hexdigest(),
              "limitations": ["Prepared .blend only; no game material/PMP export.",
                              "Source and result use a neutral Blender preview material.",
                              "Coverage measures projection hits, not correct feature placement."]}
    (out / "texture_report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"OK: {dest}", flush=True)


if __name__ == "__main__":
    main()
