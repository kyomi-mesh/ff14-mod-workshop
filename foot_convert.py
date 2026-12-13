"""Transfer a paired NeoS foot-shape displacement onto a garment duplicate.

Run inside Blender, with the source blend already open:
  blender -b source.blend --python-exit-code 1 --python foot_convert.py -- \
    --config foot.json --out new_output_folder
"""
import argparse
import hashlib
import json
import math
from pathlib import Path
import sys

import bpy
from mathutils import Vector
from mathutils.bvhtree import BVHTree
from mathutils.geometry import barycentric_transform


DIRECTIONS = {"flat_to_heel": 1, "heel_to_flat": -1}


def fail(message):
    raise ValueError(message)


def integer(v, label):
    if type(v) is not int:
        fail(f"{label}: expected integer index")
    return v


def number(v, label):
    if type(v) not in (int, float) or not math.isfinite(v):
        fail(f"{label}: expected finite number")
    return float(v)


def strict_fields(data, required, optional, label):
    if not isinstance(data, dict):
        fail(f"{label}: expected JSON object")
    missing = set(required) - data.keys()
    unknown = data.keys() - (set(required) | set(optional))
    if missing or unknown:
        fail(f"{label}: missing={sorted(missing)}, unknown={sorted(unknown)}")


def read_json(path):
    def no_duplicates(pairs):
        out = {}
        for key, value in pairs:
            if key in out:
                fail(f"Duplicate JSON key: {key}")
            out[key] = value
        return out

    return json.loads(path.read_text(encoding="utf-8-sig"), object_pairs_hook=no_duplicates)


def get_mesh(name):
    if not isinstance(name, str) or not name:
        fail("Mesh object name must be a non-empty string")
    obj = bpy.context.scene.objects.get(name)
    if not obj or obj.type != "MESH":
        fail(f"No mesh object named {name!r} in active scene")
    if not obj.data.vertices or not obj.data.polygons:
        fail(f"{name!r} has no mesh surface")
    return obj


def coordinates(obj, key_name=None):
    """Read stored object data, never evaluated deformation/modifiers."""
    if key_name is None:
        return [v.co.copy() for v in obj.data.vertices]
    keys = obj.data.shape_keys
    key = keys.key_blocks.get(key_name) if keys and isinstance(key_name, str) else None
    if not key or len(key.data) != len(obj.data.vertices):
        fail(f"Invalid stored shape key {key_name!r} on {obj.name!r}")
    return [v.co.copy() for v in key.data]


def get_ref(spec):
    if isinstance(spec, str):
        obj = get_mesh(spec)
        return obj, coordinates(obj)
    strict_fields(spec, ("object", "key"), (), "reference")
    obj = get_mesh(spec["object"])
    return obj, coordinates(obj, spec["key"])


def topology(mesh):
    # Exact indexed edge and oriented face connectivity. The configuration
    # must still establish semantic identity for symmetric/duplicated pieces.
    return (
        len(mesh.vertices),
        tuple(sorted(tuple(sorted(e.vertices)) for e in mesh.edges)),
        tuple(tuple(p.vertices) for p in mesh.polygons),
    )


def finite_vec(v, label):
    if not all(math.isfinite(a) for a in v):
        fail(f"{label}: non-finite coordinate")
    return v


def active_mask(obj, name):
    if not isinstance(name, str) or not name:
        fail("mask_group must be a non-empty group name")
    g = obj.vertex_groups.get(name)
    if g is None:
        fail(f"Missing garment vertex group {name!r}; no edits made")
    out = {}
    for vertex in obj.data.vertices:
        for membership in vertex.groups:
            if membership.group == g.index and membership.weight > 0:
                out[vertex.index] = min(1.0, membership.weight)
                break
    if not out:
        fail(f"Mask group {name!r} has no positive weights")
    return out


def get_transfer(config, cfg_dir, mask, garment_mesh, ref_mesh):
    """Return weighted reference indices per affected garment vertex."""
    strict_fields(config, ("mode",), ("confirmed_identity", "file", "vertices"), "mapping")
    if config["mode"] == "indexed":
        if set(config) != {"mode", "confirmed_identity"} or config["confirmed_identity"] is not True:
            fail("Indexed mapping needs confirmed_identity=true from a known paired export")
        if topology(garment_mesh) != topology(ref_mesh):
            fail("Garment and reference indexed topology differ; use a verified barycentric map")
        return {i: ((i, 1.0),) for i in mask}

    if config["mode"] != "barycentric" or "confirmed_identity" in config:
        fail("mapping.mode must be indexed or barycentric")
    if ("file" in config) == ("vertices" in config):
        fail("Barycentric mapping needs exactly one of file or vertices")
    raw = read_json(cfg_dir / config["file"]) if "file" in config else config["vertices"]
    if not isinstance(raw, dict):
        fail("Barycentric vertex map must be a JSON object keyed by decimal garment index")

    ref_mesh.calc_loop_triangles()
    faces = {tuple(sorted(t.vertices)) for t in ref_mesh.loop_triangles}
    out = {}
    for i in mask:
        entry = raw.get(str(i))
        if entry is None:
            fail(f"Barycentric correspondence missing for masked garment vertex {i}")
        strict_fields(entry, ("indices", "weights"), (), f"Mapping entry {i}")
        ix, w = entry["indices"], entry["weights"]
        if not isinstance(ix, list) or not isinstance(w, list) or len(ix) != 3 or len(w) != 3:
            fail(f"Mapping entry {i}: expected three reference indices and three weights")
        ix = [integer(j, f"Mapping entry {i}") for j in ix]
        w = [number(a, f"Mapping entry {i}") for a in w]
        if tuple(sorted(ix)) not in faces:
            fail(f"Mapping entry {i}: indices not a triangle in the reference mesh")
        if any(a < 0 or a > 1 for a in w) or not math.isclose(sum(w), 1.0, abs_tol=1e-6):
            fail(f"Mapping entry {i}: weights must be in [0,1] and add to 1")
        out[i] = tuple((j, a / sum(w)) for j, a in zip(ix, w))
    return out


def sha256(path):
    h = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def run(config_path, out):
    if not bpy.data.filepath:
        fail("Open a saved source .blend before running")
    source = Path(bpy.data.filepath).resolve(strict=True)
    cfg = read_json(config_path)
    strict_fields(
        cfg, ("garment", "flat", "heel", "direction", "mask_group", "mapping"),
        ("max_ref_gap", "max_output_move", "heel_amount"), "profile"
    )
    direction = cfg["direction"]
    if not isinstance(direction, str) or direction not in DIRECTIONS:
        fail(f"direction must be one of {', '.join(DIRECTIONS)}")

    garment = get_mesh(cfg["garment"])
    if garment.mode != "OBJECT":
        fail("Garment must be in Object Mode")
    garment_keys = garment.data.shape_keys
    if garment_keys and len(garment_keys.key_blocks) > 1:
        fail("Garment has non-basis shape keys; this tool refuses to change them")
    flat, flat_co = get_ref(cfg["flat"])
    heel, heel_co = get_ref(cfg["heel"])
    if topology(flat.data) != topology(heel.data):
        fail("NeoS reference meshes must have identical indexed topology; use the actual paired references")
    bpy.context.view_layer.update()
    gw = garment.matrix_world.copy()
    try:
        inv_linear = gw.to_3x3().inverted()
    except ValueError:
        fail("Garment world transform is not invertible")

    flat_world = [finite_vec(flat.matrix_world @ co, "flat reference") for co in flat_co]
    heel_key_world = [finite_vec(heel.matrix_world @ co, "heel reference") for co in heel_co]
    heel_amount = number(cfg.get("heel_amount", 1.0), "heel_amount")
    if not 0.0 < heel_amount <= 1.0:
        fail("heel_amount must be in (0,1]; use the target shoe's verified setting")
    world_delta = [(h - f) * heel_amount for h, f in zip(heel_key_world, flat_world)]
    heel_world = [f + d for f, d in zip(flat_world, world_delta)]
    mask = active_mask(garment, cfg["mask_group"])
    reference_gap = 0.0
    local_delta = {}
    src_coords, dst_coords = (flat_world, heel_world) if direction == "flat_to_heel" else (heel_world, flat_world)
    if isinstance(cfg["mapping"], dict) and cfg["mapping"].get("mode") == "nearest_surface":
        strict_fields(cfg["mapping"], ("mode",), (), "nearest_surface mapping")
        if "max_ref_gap" not in cfg or "max_output_move" not in cfg:
            fail("nearest_surface requires max_ref_gap and max_output_move in world units")
        gap = number(cfg["max_ref_gap"], "max_ref_gap")
        if gap <= 0:
            fail("max_ref_gap must be positive")
        flat.data.calc_loop_triangles()
        tris = [tuple(t.vertices) for t in flat.data.loop_triangles]
        tree = BVHTree.FromPolygons(src_coords, tris, all_triangles=True)
        for i, mask_weight in mask.items():
            point = finite_vec(gw @ garment.data.vertices[i].co, f"garment vertex {i}")
            near, _, fi, distance = tree.find_nearest(point, gap)
            if near is None:
                fail(f"No reference surface within max_ref_gap for garment vertex {i}")
            reference_gap = max(reference_gap, distance)
            ids = tris[fi]
            a, b, c = [src_coords[j] for j in ids]
            A, B, C = [dst_coords[j] for j in ids]
            ns = (b-a).cross(c-a)
            nd = (B-A).cross(C-A)
            if min(ns.length, nd.length) < 1e-12:
                fail(f"Degenerate corresponding triangle at garment vertex {i}")
            rotation = ns.normalized().rotation_difference(nd.normalized())
            warped = barycentric_transform(near, a, b, c, A, B, C) + rotation @ (point - near)
            local_delta[i] = finite_vec(inv_linear @ ((warped - point) * mask_weight), f"garment vertex {i}")
    else:
        mapping = get_transfer(cfg["mapping"], config_path.parent, mask, garment.data, flat.data)
        for i, mask_weight in mask.items():
            row = mapping[i]
            source_point = sum((src_coords[j] * w for j, w in row), Vector((0, 0, 0)))
            reference_gap = max(reference_gap, ((gw @ garment.data.vertices[i].co) - source_point).length)
            displacement = sum((world_delta[j] * w for j, w in row), Vector((0, 0, 0)))
            local_delta[i] = finite_vec(inv_linear @ (displacement * (DIRECTIONS[direction] * mask_weight)),
                                        f"garment vertex {i}")
    max_move = max((gw.to_3x3() @ v).length for v in local_delta.values())
    if max_move <= 1e-10:
        fail("Reference pair yields no meaningful movement for this mask")
    for k, actual in (("max_ref_gap", reference_gap), ("max_output_move", max_move)):
        if k in cfg:
            threshold = number(cfg[k], k)
            if threshold <= 0 or actual > threshold:
                fail(f"{k}: {actual:.6g} exceeds positive limit {threshold:.6g}; no output saved")

    # Reject existing folders and dangling symlinks. Input assets are never saved in place.
    out.mkdir(parents=False, exist_ok=False)
    variant = garment.copy()
    variant.data = garment.data.copy()
    variant.name = f"{garment.name}__{direction}"
    bpy.context.scene.collection.objects.link(variant)
    if variant.data == garment.data or (
        garment_keys and variant.data.shape_keys == garment_keys
    ):
        fail("Expected independent garment data copy")
    touched = 0
    basis = variant.data.shape_keys.reference_key if variant.data.shape_keys else None
    for i, move in local_delta.items():
        if move.length_squared == 0:
            continue
        new = variant.data.vertices[i].co + move
        variant.data.vertices[i].co = new
        if basis:
            basis.data[i].co += move
        touched += 1
    variant.data.update()
    for obj in bpy.context.view_layer.objects:
        if obj.select_get():
            obj.select_set(False)
    variant.select_set(True)
    bpy.context.view_layer.objects.active = variant

    suffix = out / "foot_preview.blend"
    result = bpy.ops.wm.save_as_mainfile(filepath=str(suffix), relative_remap=True)
    if "FINISHED" not in result or not suffix.is_file():
        fail("Blender did not save the preview blend")
    report = {
        "direction": direction,
        "heel_amount": heel_amount,
        "source_blend": str(source),
        "profile_sha256": sha256(config_path),
        "reference_objects": {"flat": flat.name, "heel": heel.name},
        "garment_input": garment.name,
        "garment_variant": variant.name,
        "mapping_mode": cfg["mapping"]["mode"],
        "mask": cfg["mask_group"],
        "masked_vertices": len(mask),
        "moved_vertices": touched,
        "max_source_surface_gap_world_units": reference_gap,
        "max_movement_world_units": max_move,
        "note": "Not a fit verdict. Compare shoe opening, toes and ankle in Blender and in game.",
    }
    (out / "foot_report.json").write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"Saved {suffix} ({touched} moved vertices)")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", required=True, type=Path)
    parser.add_argument("--out", required=True, type=Path)
    args = parser.parse_args(sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else [])
    run(args.config.resolve(strict=True), args.out.absolute())


if __name__ == "__main__":
    main()
