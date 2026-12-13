"""Derive the validated reference from a locally supplied NeoS engineering .blend."""
import bpy,hashlib,os,sys,tempfile
import numpy as np
from pathlib import Path
EXPECTED="82e9ebf394ead54db782a6522710ae687a2cfee46a34a52671c1851050cda8fa"
def main():
 if "--" not in sys.argv or len(sys.argv[sys.argv.index("--")+1:])!=1:
  raise ValueError("请选择一个新的 Feet_0.0.npz 保存位置。")
 dst=Path(sys.argv[-1]).resolve()
 if dst.suffix.lower()!=".npz" or dst.exists():
  raise ValueError("要选择一个尚不存在的 .npz 文件，不覆盖旧文件。")
 o=bpy.data.objects.get("Feet 0.0")
 if not o or o.type!="MESH" or not o.data.shape_keys:
  raise ValueError("工程文件里没有 Feet 0.0 或没有形态键；不是已支持的 NeoS 工程。")
 keys=o.data.shape_keys.key_blocks
 found=[k for k in keys if "Heels" in k.name]
 if len(found)!=1 or not o.data.uv_layers.active:
  raise ValueError("找不到唯一 Heels 形态或 UV，停止。")
 flat=np.array([list(o.matrix_world@v.co) for v in keys[0].data])
 heel=np.array([list(o.matrix_world@v.co) for v in found[0].data])
 o.data.calc_loop_triangles()
 tris=np.array([list(t.vertices) for t in o.data.loop_triangles])
 uv=np.array([list(o.data.uv_layers.active.data[l].uv) for t in o.data.loop_triangles for l in t.loops])
 with tempfile.TemporaryDirectory(prefix=".ff14_ref_",dir=dst.parent) as name:
  p=Path(name)/"Feet_0.0.npz"
  np.savez(p,flat=flat,heel=heel,triangles=tris,uv=uv)
  with p.open("rb") as f: got=hashlib.file_digest(f,"sha256").hexdigest()
  if got!=EXPECTED:
   raise ValueError("工程版本或坐标与已验证的 NeoS 参照不一致，未生成文件；不能用其他体型替代。")
  os.rename(p,dst)
 print("REF_OK",flush=True)
try:main()
except (ValueError,OSError,KeyError) as e:
 print("REF_ERROR: "+str(e),file=sys.stderr,flush=True);sys.exit(1)
