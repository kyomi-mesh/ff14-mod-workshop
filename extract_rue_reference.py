"""Extract a matched Rue engineering feet pair from the user's own Blender file."""
import os,sys,tempfile,re
from pathlib import Path
import bpy
import numpy as np
sys.path.insert(0,str(Path(__file__).resolve().parent))
from foot_reference_families import checked,geom_hash,NEO_GEOMETRY_SHA,read,need

def main():
    args=sys.argv[sys.argv.index("--")+1:] if "--" in sys.argv else []
    need(len(args)==1,"请选择一个新的 Rue .npz 保存位置。")
    dst=Path(args[0]).resolve()
    need(dst.suffix.lower()==".npz" and dst.parent.is_dir() and not dst.exists(),"要选择尚不存在的 .npz 文件，不覆盖原文件")
    found=[]
    for o in bpy.data.objects:
        if o.type!="MESH" or not o.data.shape_keys:continue
        keys=o.data.shape_keys.key_blocks
        heels=[k for k in keys[1:] if re.search(r"(?:^|[\s._-])(?:heels?|high\s*heels?)(?:$|[\s._-])",k.name,re.I)]
        if len(heels)!=1 or heels[0].relative_key!=keys[0]:continue
        if not (300<=len(keys[0].data)<=80000):continue
        flat=np.array([list(o.matrix_world@v.co) for v in keys[0].data])
        heel=np.array([list(o.matrix_world@v.co) for v in heels[0].data])
        o.data.calc_loop_triangles()
        tris=np.array([list(t.vertices) for t in o.data.loop_triangles],dtype=np.int64)
        # A display transform must not let a verified NeoS mesh pass for Rue.
        local = [np.asarray([tuple(v.co) for v in k.data], dtype="<f8")
                 for k in (keys[0], heels[0])]
        if geom_hash(*local, tris) == NEO_GEOMETRY_SHA:
            continue
        try:
            pair=checked(flat,heel,tris)
            sha=geom_hash(*pair)
            if sha!=NEO_GEOMETRY_SHA:found.append((o.name,pair,sha))
        except ValueError:continue
    need(len(found)==1,"没找到唯一的 Rue 双脚 Basis + Heels 形态："
         +("、".join(x[0] for x in found[:8]) if found else "确认选的是 Rue 工程、且它带可辨认的高跟形态键"))
    _,(flat,heel,tris),sha=found[0]
    with tempfile.TemporaryDirectory(prefix=".ff14_rue_ref_",dir=dst.parent) as w:
        tmp=Path(w)/"Rue_Feet.npz"
        np.savez(tmp,flat=flat,heel=heel,triangles=tris,family="Rue",schema=1,geometry_sha256=sha)
        read(tmp,"Rue")
        need(not dst.exists(),"保存路径已被占用")
        if os.name=="nt":os.rename(tmp,dst)
        else:os.link(tmp,dst);tmp.unlink()
    print("REF_OK",flush=True)
try:main()
except (ValueError,OSError,KeyError,RuntimeError) as e:
    print("REF_ERROR: "+str(e),file=sys.stderr,flush=True);sys.exit(1)
