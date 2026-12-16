"""Extract a verified game-coordinate reference from a local Neolithe DevKit."""
import os, sys, tempfile
from pathlib import Path

import bpy
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
from foot_reference_families import NEO_GEOMETRY_SHA, checked, geom_hash, need, read


def verified_pair(obj):
    need(obj and obj.type == "MESH" and obj.data.shape_keys,
         "未找到带形态键的 Feet 0.0。请选择原版 Neolithe Blender DevKit 1.0.0.blend，不是游戏 MOD 或丝袜母模。")
    keys = obj.data.shape_keys.key_blocks
    heels = [k for k in keys[1:] if "heels" in k.name.casefold()]
    need(len(heels) == 1 and heels[0].relative_key == keys[0],
         "Feet 0.0 缺少唯一、相对 Basis 的 Heels 形态。请改选未修改的 Neolithe Blender DevKit 1.0.0。")
    need(300 <= len(keys[0].data) == len(heels[0].data) <= 80000,
         "脚型顶点数不匹配。请使用未修改的 Neolithe Blender DevKit 1.0.0。")
    obj.data.calc_loop_triangles()
    tri = np.asarray([tuple(t.vertices) for t in obj.data.loop_triangles], dtype="<i8")
    # The stock DevKit stores game coordinates in the keys. matrix_world also
    # rotates the mesh for Blender display; it is not the in-game transform.
    # Keep the old world-space route only if it matches the very same digest.
    for space in ("local", "world"):
        def coords(key):
            return np.asarray([tuple(v.co if space == "local" else obj.matrix_world @ v.co)
                               for v in key.data], dtype="<f8")
        pair = (coords(keys[0]), coords(heels[0]), tri)
        if geom_hash(*pair) == NEO_GEOMETRY_SHA:
            return checked(*pair)
    raise ValueError("平足、高跟或三角面与已验证的 NeoS 几何不一致。请选择未修改的 Neolithe Blender DevKit 1.0.0.blend。"
                     f"（顶点 {len(keys[0].data)}，三角面 {len(tri)}，Blender {bpy.app.version_string}）")


def main():
    args = sys.argv[sys.argv.index("--")+1:] if "--" in sys.argv else []
    need(len(args) == 1, "请选择一个新的 NeoS .npz 保存位置。")
    dst = Path(args[0]).resolve()
    need(dst.suffix.lower() == ".npz" and dst.parent.is_dir() and not dst.exists(),
         "请使用尚不存在的 .npz 保存路径，不覆盖已有文件。")
    flat, heel, tri = verified_pair(bpy.data.objects.get("Feet 0.0"))
    with tempfile.TemporaryDirectory(prefix=".ff14_ref_", dir=dst.parent) as folder:
        tmp = Path(folder)/"Feet_0.0.npz"
        np.savez(tmp, flat=flat, heel=heel, triangles=tri, family="NeoS", schema=1,
                 geometry_sha256=NEO_GEOMETRY_SHA)
        # Validate with the same loader used by both conversion directions.
        read(tmp, "NeoS")
        if os.name == "nt":
            os.rename(tmp, dst)
        else:
            os.link(tmp, dst)
            tmp.unlink()
    print("REF_OK", flush=True)


if __name__ == "__main__":
    try:
        main()
    except (ValueError, OSError, KeyError, RuntimeError) as exc:
        print("REF_ERROR: "+str(exc), file=sys.stderr, flush=True)
        sys.exit(1)
