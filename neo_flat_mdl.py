"""Local MDL serializer for the NeoS auto-flat stage (shared with verified flat/heel worker)."""
import copy,os,sys
from pathlib import Path
import numpy as np
EXT=Path(os.environ.get("FF14_XIVPY_ROOT") or "")
if not (EXT/"xivpy").is_dir():
    raise RuntimeError("请在配套软件设置指定直接包含 xivpy 的 XIV Instant Edit 脚本目录")
sys.path.insert(0,str(EXT))
from xivpy.model import XIVModel
from xivpy.model.file import BoneTable
from xivpy.model.mesh import Submesh
from xivpy.model.bbox import BoundingBox

def pad16(data: bytes) -> bytes:
    rem = len(data) % 16
    return data if rem == 0 else data + b"\x00" * (16 - rem)


def read_mesh_streams(model: XIVModel, mesh_idx: int):
    mesh = model.meshes[mesh_idx]
    s0_len = mesh.vertex_count * mesh.vertex_buffer_stride[0]
    s1_len = mesh.vertex_count * mesh.vertex_buffer_stride[1]
    s0_off = mesh.vertex_buffer_offset[0]
    s1_off = mesh.vertex_buffer_offset[1]
    s0 = model.buffers[s0_off : s0_off + s0_len]
    s1 = model.buffers[s1_off : s1_off + s1_len]
    return bytes(s0), bytes(s1)


def read_submesh_indices(model: XIVModel, submesh_idx: int) -> np.ndarray:
    ib_off = model.header.idx_offset[0]
    ib = np.frombuffer(model.buffers[ib_off : ib_off + model.header.idx_buffer_size[0]], dtype=np.uint16)
    sm = model.submeshes[submesh_idx]
    return ib[sm.idx_offset : sm.idx_offset + sm.idx_count].copy()


def compact_submesh(model: XIVModel, mesh_idx: int, submesh_idx: int):
    """Copy referenced vertices (verbatim S0 & S1 bytes in original vertex order) and remap indices."""
    mesh = model.meshes[mesh_idx]
    s0_raw, s1_raw = read_mesh_streams(model, mesh_idx)
    stride0 = mesh.vertex_buffer_stride[0]
    stride1 = mesh.vertex_buffer_stride[1]
    s0_arr = np.frombuffer(s0_raw, dtype=np.uint8).reshape(mesh.vertex_count, stride0)
    s1_arr = np.frombuffer(s1_raw, dtype=np.uint8).reshape(mesh.vertex_count, stride1)

    orig_idx = read_submesh_indices(model, submesh_idx)
    uniq_v, inv = np.unique(orig_idx, return_inverse=True)
    new_s0 = s0_arr[uniq_v].tobytes()
    new_s1 = s1_arr[uniq_v].tobytes()
    new_idx = inv.astype(np.uint16)
    pos_f32 = s0_arr[uniq_v, :12].view(np.float32).reshape(-1, 3).copy()
    return {
        "vertex_count": int(len(uniq_v)),
        "s0": new_s0,
        "s1": new_s1,
        "stride0": int(stride0),
        "stride1": int(stride1),
        "idx": new_idx,
        "pos": pos_f32,
        "vdecl": copy.deepcopy(model.vertex_declarations[mesh_idx]),
        "src_mesh": copy.deepcopy(mesh),
        "orig_vertex_ids": uniq_v,
    }


def make_bonetable(bone_indices: list[int]) -> BoneTable:
    return BoneTable(bone_idx=list(bone_indices), bone_count=len(bone_indices))


def assemble_mdl(
    template: XIVModel,
    attributes: list[str],
    materials: list[str],
    bones: list[str],
    bone_bboxes: list[BoundingBox],
    mesh_specs: list[dict],
) -> bytes:
    """Assemble a clean Dawntrail MDL from exact stream/index specs and return serialized bytes."""
    m = copy.deepcopy(template)
    m.attributes = list(attributes)
    m.materials = list(materials)
    m.bones = list(bones)
    m.bone_bounding_boxes = copy.deepcopy(bone_bboxes)
    m.shapes = []
    m.shape_meshes = []
    m.shape_values = np.array([], dtype=np.uint8)
    m.element_ids = []
    m.terrain_shadow_meshes = []
    m.terrain_shadow_submeshes = []
    m.neck_morphs = []
    m.face_data = np.array([], dtype=np.uint8)

    vdecls = []
    meshes = []
    submeshes = []
    bone_tables = []
    submesh_bonemaps = []
    vbuf_parts = []
    ibuf_parts = []
    all_active_pos = []

    v_cursor = 0
    i_cursor = 0

    for spec in mesh_specs:
        vdecls.append(copy.deepcopy(spec["vdecl"]))

        s0 = spec["s0"]
        s1 = spec["s1"]
        stride0 = spec["stride0"]
        stride1 = spec["stride1"]
        vcnt = spec["vertex_count"]
        assert len(s0) == vcnt * stride0
        assert len(s1) == vcnt * stride1

        mesh_s0_off = v_cursor
        mesh_s1_off = v_cursor + len(s0)
        vbuf_parts.append(s0)
        vbuf_parts.append(s1)
        v_cursor += len(s0) + len(s1)
        # Keep each mesh's vertex block 16-byte aligned
        if v_cursor % 16 != 0:
            pad_len = 16 - (v_cursor % 16)
            vbuf_parts.append(b"\x00" * pad_len)
            v_cursor += pad_len

        bt_idx = len(bone_tables)
        bt_list = list(spec["bone_table"])
        bone_tables.append(make_bonetable(bt_list))

        bm_start = len(submesh_bonemaps)
        bm_cnt = len(bt_list)
        submesh_bonemaps.extend(range(bm_cnt))

        mesh_start_idx = i_cursor
        mesh_idx_total = 0
        sm_start = len(submeshes)

        pos_arr = spec["pos"]
        for sm_spec in spec["submeshes"]:
            arr = np.asarray(sm_spec["idx"], dtype=np.uint16)
            assert arr.size % 3 == 0
            assert int(arr.max()) < vcnt
            all_active_pos.append(pos_arr[np.unique(arr)])

            submeshes.append(
                Submesh(
                    idx_offset=i_cursor,
                    idx_count=int(arr.size),
                    attribute_idx_mask=int(sm_spec["attr_mask"]),
                    bone_start_idx=bm_start,
                    bone_count=bm_cnt,
                )
            )
            ibuf_parts.append(arr.tobytes())
            i_cursor += int(arr.size)
            mesh_idx_total += int(arr.size)

        mesh_obj = copy.deepcopy(spec["base_mesh"])
        mesh_obj.vertex_count = vcnt
        mesh_obj.idx_count = mesh_idx_total
        mesh_obj.material_idx = int(spec["material_idx"])
        mesh_obj.submesh_index = sm_start
        mesh_obj.submesh_count = len(spec["submeshes"])
        mesh_obj.bone_table_idx = bt_idx
        mesh_obj.start_idx = mesh_start_idx
        mesh_obj.vertex_buffer_offset = [mesh_s0_off, mesh_s1_off, 0]
        mesh_obj.vertex_buffer_stride = [stride0, stride1, 0]
        mesh_obj.vertex_stream_count = 2
        meshes.append(mesh_obj)

    vbuf = b"".join(vbuf_parts)
    assert len(vbuf) == v_cursor and len(vbuf) % 16 == 0
    ibuf_raw = b"".join(ibuf_parts)
    ibuf = pad16(ibuf_raw)

    m.vertex_declarations = vdecls
    m.meshes = meshes
    m.submeshes = submeshes
    m.bone_tables = bone_tables
    m.submesh_bonemaps = submesh_bonemaps
    m.buffers = vbuf + ibuf

    m.header.lod_count = 1
    m.header.enable_idx_buffer_stream = True
    m.header.enable_edge_geometry = False
    m.header.vert_offset = [0, 0, 0]
    m.header.idx_offset = [len(vbuf), 0, 0]
    m.header.vert_buffer_size = [len(vbuf), 0, 0]
    m.header.idx_buffer_size = [len(ibuf), 0, 0]

    # Sync LOD 0
    lod0 = copy.deepcopy(template.lods[0])
    lod0.mesh_idx = 0
    lod0.mesh_count = len(meshes)
    lod0.water_mesh_idx = len(meshes)
    lod0.water_mesh_count = 0
    lod0.shadow_mesh_idx = len(meshes)
    lod0.shadow_mesh_count = 0
    lod0.terrain_shadow_mesh_idx = 0
    lod0.terrain_shadow_mesh_count = 0
    lod0.vertical_fog_mesh_idx = len(meshes)
    lod0.vertical_fog_mesh_count = 0
    lod0.edge_geometry_size = 0
    lod0.edge_geometry_data_offset = len(vbuf)
    lod0.vertex_buffer_size = len(vbuf)
    lod0.idx_buffer_size = len(ibuf)
    lod0.vertex_data_offset = 0
    lod0.idx_data_offset = len(vbuf)
    m.lods[0] = lod0

    pts = np.vstack(all_active_pos)
    bmin = [float(x) for x in pts.min(axis=0)] + [1.0]
    bmax = [float(x) for x in pts.max(axis=0)] + [1.0]
    m.bounding_box = BoundingBox(min=list(bmin), max=list(bmax))
    m.mdl_bounding_box = BoundingBox(min=list(bmin), max=list(bmax))
    m.mesh_header.radius = float(np.linalg.norm(pts, axis=1).max())

    # Guard against double to_bytes() mutation by serializing once and returning bytes
    return m.to_bytes()
