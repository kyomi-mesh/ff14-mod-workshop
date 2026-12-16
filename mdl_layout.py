"""V6 MDL layout checks and lossless projection of unaffected shape records.

Used by both automatic routes AND the writer; an explicit profile never bypasses
the checks. No package, equipment ID, shape name or author label is a preset.
"""
from __future__ import annotations

from copy import deepcopy
import json
import numpy as np


def describe(m):
    """Numbers only: this can be copied from the GUI without sharing MOD content."""
    stats = {k: len(getattr(m, k)) for k in
             ("shapes", "shape_meshes", "shape_values", "element_ids", "terrain_shadow_meshes",
              "terrain_shadow_submeshes", "neck_morphs", "face_data")}
    stats.update(lod_count=int(m.header.lod_count), model_lod_count=int(m.mesh_header.lod_count),
                 meshes=len(m.meshes), extra_lod_tables=len(m.extra_lods))
    return stats


def stop(m, code, message, **extra):
    info = dict(code=code, **describe(m), **extra)
    raise ValueError(message + "。MDL_JSON=" + json.dumps(info, separators=(",", ":")))


def _check(m, ok, code, reason, **extra):
    if not ok:
        stop(m, code, reason, **extra)


def _layer_payload(m, i):
    """Check both headers and the actual per-LOD table, not just one LOD count."""
    lod = m.lods[i]
    return [int(x) for x in (lod.mesh_count, lod.water_mesh_count, lod.shadow_mesh_count,
            lod.terrain_shadow_mesh_count, lod.vertical_fog_mesh_count, lod.edge_geometry_size,
            lod.neck_morph_count, getattr(lod,"unknown1",0), lod.polygon_count, lod.vertex_buffer_size, lod.idx_buffer_size,
            m.header.vert_buffer_size[i], m.header.idx_buffer_size[i])]


def validate_layout(m):
    """Permit an extra *declared* slot only if it has no payload of any kind."""
    if not all(hasattr(m, name) for name in (
            "header","mesh_header","lods","extra_lods","meshes","vertex_declarations",
            "shape_meshes","shape_values","shapes","element_ids","terrain_shadow_submeshes",
            "terrain_shadow_meshes","neck_morphs","face_data","buffers")):
        raise ValueError("当前 XIV Instant Edit 的 xivpy 缺少模型读取字段，请在配套软件设置中更换完整版本")
    h = m.header
    _check(m, len(m.lods) == 3 and 1 <= h.lod_count <= 3, "lod_count", "文件头的 LOD 数量无效")
    stats = describe(m)
    reasons = []
    # Fresh XIVModel instances can have MeshHeader.lod_count = 0. The file
    # header drives the reader; never treat an independent mismatch as data.
    if m.mesh_header.lod_count not in (0, 1, h.lod_count):
        reasons.append("两个 LOD 声明不一致")
    extra_layers = [i for i in (1, 2) if any(_layer_payload(m, i)) or
                    any(s.mesh_count[i] for s in m.shapes)]
    if extra_layers:
        reasons.append("存在非空 LOD " + ",".join(str(i) for i in extra_layers) + "，未丢弃额外层")
    if any(any(vars(x).values()) for x in m.extra_lods):
        reasons.append("扩展 LOD 表含有效或未知字段")
    for field, label in (("element_ids","元素挂点"), ("terrain_shadow_meshes","地面阴影网格"),
                         ("terrain_shadow_submeshes","地面阴影子网格"), ("neck_morphs","颈部变形"),
                         ("face_data","面部数据")):
        if stats[field]:
            reasons.append(label + "=" + str(stats[field]))
    lod = m.lods[0]
    if lod.mesh_idx != 0 or lod.mesh_count != len(m.meshes):
        reasons.append("首层网格范围不是完整的普通网格表")
    if any((lod.water_mesh_count, lod.shadow_mesh_count, lod.terrain_shadow_mesh_count,
            lod.vertical_fog_mesh_count, lod.edge_geometry_size, lod.neck_morph_count)):
        reasons.append("首层含额外渲染或变形数据")
    if reasons:
        stop(m, "layout", "；".join(reasons), populated_lods=extra_layers)
    _check(m, len(m.vertex_declarations) == len(m.meshes), "declarations", "网格与顶点声明数量不一致")
    _check(m, h.vert_offset[0] == 0 and
           h.vert_buffer_size[0] == lod.vertex_buffer_size and
           h.idx_buffer_size[0] == lod.idx_buffer_size and
           0 < h.vert_buffer_size[0] <= h.idx_offset[0] and
           0 < h.idx_buffer_size[0] <= len(m.buffers) - h.idx_offset[0],
           "buffers", "首层顶点或索引缓冲区范围不一致")


def _base_indices(m, i):
    mesh = m.meshes[i]
    _check(m, mesh.idx_count > 0 and mesh.start_idx >= 0 and
           (mesh.start_idx + mesh.idx_count) * 2 <= m.header.idx_buffer_size[0],
           "index_bounds", "形态所引用的索引范围无效", mesh=i)
    return np.frombuffer(m.buffers, dtype="<u2", offset=m.header.idx_offset[0] + 2*mesh.start_idx,
                         count=mesh.idx_count)


def inspect(m):
    """Resolve each shape to source mesh indices, rejecting orphan/ambiguous rows."""
    validate_layout(m)
    out = {}
    starts = {}
    for i, mesh in enumerate(m.meshes):
        if mesh.idx_count:
            starts.setdefault(mesh.start_idx, []).append(i)
    owned_rows = np.zeros(len(m.shape_meshes), dtype=bool)
    owned_vals = np.zeros(len(m.shape_values), dtype=bool)
    for shape in m.shapes:
        _check(m, bool(shape.name) and shape.name not in out and "\0" not in shape.name,
               "shape_name", "形态名称为空或重复")
        entries = out[shape.name] = {}
        a, n = shape.mesh_start_idx[0], shape.mesh_count[0]
        if not n:
            continue  # Name-only shape: preserve its declaration when this source is used.
        _check(m, 0 <= a and a+n <= len(owned_rows) and not owned_rows[a:a+n].any(),
               "shape_range", "形态网格表越界或重复")
        owned_rows[a:a+n] = True
        for r in m.shape_meshes[a:a+n]:
            match = starts.get(r.mesh_idx_offset, ())
            _check(m, len(match) == 1 and match[0] not in entries, "shape_mesh",
                   "形态记录无法唯一对应网格")
            i = match[0]
            p, count = r.shape_value_offset, r.shape_value_count
            _check(m, 0 <= p and p+count <= len(owned_vals) and not owned_vals[p:p+count].any(),
                   "shape_value_range", "形态替换值范围越界或重复", mesh=i)
            owned_vals[p:p+count] = True
            vals = m.shape_values[p:p+count]
            entries[i] = (r, vals)
            if not count:
                continue
            base = vals["base_indices_idx"]
            repl = vals["replace_vert_idx"]
            mesh = m.meshes[i]
            _check(m, int(base.max()) < mesh.idx_count and int(repl.max()) < mesh.vertex_count and
                   len(np.unique(base)) == len(base) and int(_base_indices(m, i)[base].max()) < mesh.vertex_count,
                   "shape_index", "形态引用越界或同一个索引被重复指定", mesh=i)
    _check(m, owned_rows.all() and owned_vals.all(), "shape_orphan",
           "发现没有所属形态的网格记录或替换值，不能直接删除")
    return out


def shape_vertices(m, records, i):
    """Output vertices that must survive compaction, including alternate positions."""
    used = []
    for entries in records.values():
        if i in entries:
            _, vals = entries[i]
            if len(vals):
                used.extend((_base_indices(m, i)[vals["base_indices_idx"]], vals["replace_vert_idx"]))
    if not used:
        return np.empty(0, dtype=np.int64)
    return np.unique(np.concatenate(used)).astype(np.int64)


def check_deformation(m, records, i, moving, positions, cutoff):
    """Do not leave an original shape attached to a converted foot."""
    if records:
        protected = shape_vertices(m, records, i)
        low = protected[positions[protected,1] <= cutoff]
        hit = np.union1d(low, np.intersect1d(protected, np.asarray(moving, dtype=np.int64)))
        if len(hit):
            stop(m, "shape_deformed", f"网格 {i} 的形态涉及要变形的足区，未强行删除或套用",
                 mesh=i, affected_vertices=int(len(hit)))


def _submesh_map(m, i, selected):
    mesh = m.meshes[i]
    _check(m, mesh.submesh_index + mesh.submesh_count <= len(m.submeshes)
           and len(set(selected)) == len(selected), "shape_parts", "形态子部件范围不完整", mesh=i)
    indices = _base_indices(m, i)
    remap = np.full(mesh.idx_count, -1, dtype=np.int64)
    offset = 0
    for j in selected:
        _check(m, 0 <= j < mesh.submesh_count, "shape_part_index", "形态子部件编号越界", mesh=i)
        part = m.submeshes[mesh.submesh_index + j]
        a = part.idx_offset - mesh.start_idx
        b = a + part.idx_count
        _check(m, 0 <= a <= b <= len(indices) and np.all(remap[a:b] < 0),
               "shape_overlap", "形态所关联子部件的索引重叠或越界", mesh=i)
        remap[a:b] = np.arange(offset, offset+b-a, dtype=np.int64)
        offset += b-a
    return remap


def check_parts(m, records, i, selected):
    if not any(i in entries for entries in records.values()):
        return
    remap = _submesh_map(m, i, selected)
    for entries in records.values():
        if i not in entries:
            continue
        _, values = entries[i]
        at = remap[values["base_indices_idx"]]
        _check(m, not len(at) or int(at.min()) >= 0 and int(at.max()) <= 65535,
               "shape_part_removed", "某个开关会移除形态引用的部件，未强行折叠", mesh=i)


def preflight(model, side, chosen, streams, cutoff):
    records = inspect(model)
    if not records or side != "A":
        return
    for row in chosen:
        i = row["mesh"]
        if not any(i in entries for entries in records.values()):
            continue
        _, _, pos, parts = streams(model, i)
        kept = [k for k in row["parts"] if k not in row.get("hide_parts", [])]
        check_parts(model, records, i, kept)
        check_deformation(model, records, i, (), pos, cutoff)

def _unchanged_vertices(source, i, old_ids, new_ids, spec):
    """Verify complete vertex records, not just the positions used by Blender."""
    mesh = source.meshes[i]
    _check(source, mesh.vertex_stream_count == 2, "shape_streams", "形态顶点流数量不支持", mesh=i)
    for stream in (0,1):
        stride = mesh.vertex_buffer_stride[stream]
        start = mesh.vertex_buffer_offset[stream]
        _check(source, 0 < stride == spec["stride"+str(stream)]
               and start >= 0 and start+stride*mesh.vertex_count <= source.header.vert_buffer_size[0],
               "shape_stream_bounds", "原形态顶点流越界", mesh=i)
        original = np.frombuffer(source.buffers, dtype=np.uint8, offset=start,
                                 count=stride*mesh.vertex_count).reshape(-1,stride)
        written = np.frombuffer(spec["s"+str(stream)], dtype=np.uint8).reshape(-1,stride)
        _check(source, np.array_equal(original[old_ids], written[new_ids]),
               "shape_stream_changed", "形态关联的顶点数据发生了变化", mesh=i)


def _project(source, i, records, spec):
    """Rebase shape index positions; preserve both original and alternate vertices."""
    mesh = source.meshes[i]
    new_parts = spec["parts_origin"]
    check_parts(source, records, i, new_parts)
    pmap = _submesh_map(source, i, new_parts)
    old_ids = shape_vertices(source, records, i)
    keep = spec.get("vertex_origin")
    if keep is None:
        keep = np.arange(mesh.vertex_count, dtype=np.int64)
    keep = np.asarray(keep, dtype=np.int64)
    _check(source, len(keep) == spec["vertex_count"] and keep.ndim == 1 and
           np.all((0 <= keep) & (keep < mesh.vertex_count)) and len(np.unique(keep)) == len(keep),
           "vertex_map", "形态顶点映射不唯一", mesh=i)
    vmap = np.full(mesh.vertex_count, -1, dtype=np.int64)
    vmap[keep] = np.arange(len(keep), dtype=np.int64)
    _check(source, np.all((vmap[old_ids]>=0)&(vmap[old_ids]<=65535)),
           "shape_vertex_removed", "形态顶点丢失或编号超限", mesh=i)
    _unchanged_vertices(source, i, old_ids, vmap[old_ids], spec)
    before = _base_indices(source, i)
    after = np.concatenate([z["idx"] for z in spec["submeshes"]])
    return vmap, pmap, before, after


def prepare_output(model, specs, source_template):
    """Set both headers; no stale LOD pointers. Rebuild shape rows from provenance.

    Only parts explicitly carried into this variant can own shape records.
    An excluded mesh (e.g. B's original hosiery) is not copied to the new shoe,
    and the original model bytes remain in the unmodified branch of B.
    """
    from xivpy.model.lod import Lod
    md = model
    md.header.lod_count = 1
    md.mesh_header.lod_count = 1
    md.lods[1:] = [Lod(), Lod()]
    by_source = {}
    index_maps = {}
    for new_idx, spec in enumerate(specs):
        source = spec.get("model_origin")
        if source is None:
            _check(source_template, not any(len(getattr(source_template,k)) for k in
                   ("shapes","shape_meshes","shape_values")), "shape_origin",
                   "来源模型有形态数据，但缺少部件映射")
            if source_template.meshes:
                validate_layout(source_template)
            continue
        i = spec["mesh_origin"]
        bucket = by_source.setdefault(id(source), (source, {}))[1]
        _check(source, i not in bucket, "shape_duplicate_mesh", "同一原网格被重复使用", mesh=i)
        bucket[i] = new_idx
    md.shapes = []
    md.shape_meshes = []
    md.shape_values = source_template.shape_values[:0].copy()
    arrays = []
    total = 0
    names = set()
    extra_pos = []
    for sid, (source, mapping) in by_source.items():
        records = inspect(source)
        for shape in source.shapes:
            entries = records[shape.name]
            if entries and not entries.keys() & mapping.keys():
                continue
            _check(source, shape.name not in names, "shape_name_collision",
                   "两份模型有同名形态，无法证明它们应当联动")
            names.add(shape.name)
            copy = deepcopy(shape)
            first = len(md.shape_meshes)
            copy.mesh_start_idx = [first,0,0]
            for i, (r, values) in entries.items():
                if i not in mapping:
                    continue
                new_index = mapping[i]
                spec = specs[new_index]
                if (sid,i) not in index_maps:
                    index_maps[sid,i] = _project(source, i, records, spec)
                    new_ids = index_maps[sid,i][0][shape_vertices(source, records, i)]
                    if len(new_ids):
                        extra_pos.append(spec['pos'][new_ids])
                vmap,pmap,before,after = index_maps[sid,i]
                old = values["base_indices_idx"]
                new = pmap[old]
                _check(source, np.array_equal(after[new], vmap[before[old]]),
                       "shape_reindex", "重排索引后，形态指向了不同的顶点", mesh=i)
                out = values.copy()
                out["base_indices_idx"] = new
                out["replace_vert_idx"] = vmap[values["replace_vert_idx"]]
                row = deepcopy(r)
                row.mesh_idx_offset = md.meshes[new_index].start_idx
                row.shape_value_offset = total
                md.shape_meshes.append(row)
                arrays.append(out)
                total += len(out)
            copy.mesh_count = [len(md.shape_meshes)-first, 0, 0]
            md.shapes.append(copy)
            _check(source, max(total,len(md.shapes),len(md.shape_meshes))<=65535,
                   "shape_limit", "形态数据超过模型上限")
    if arrays:
        md.shape_values = np.concatenate(arrays)
    return extra_pos


def signature(m):
    """Round-trip identity for names, LOD associations, offsets and replacement rows."""
    return ([(s.name,tuple(s.mesh_start_idx),tuple(s.mesh_count)) for s in m.shapes],
            [(r.mesh_idx_offset,r.shape_value_count,r.shape_value_offset) for r in m.shape_meshes],
            m.shape_values.tobytes())


def checked_serialize(m):
    expected = signature(m)
    data = m.to_bytes()
    actual = type(m).from_bytes(data)
    inspect(actual)
    _check(actual, actual.header.lod_count == actual.mesh_header.lod_count == 1 and
           signature(actual) == expected, "shape_readback", "回读形态键、替换顶点或 LOD 不一致")
    return data

