"""Optional Rue foot reference format and cross-family routing guards."""
import hashlib
from pathlib import Path
from zipfile import ZipFile
import numpy as np

NEO_FILE_SHA="82e9ebf394ead54db782a6522710ae687a2cfee46a34a52671c1851050cda8fa"
NEO_GEOMETRY_SHA="d52c36f79afa75ca001833ff09ad656f98a5dfefd1dda5f8e24e29a87103e5e4"

def need(condition,message):
    if not condition:raise ValueError(message)

def geom_hash(flat,heel,tri):
    h=hashlib.sha256()
    for k,arr,fmt in (("flat",flat,"<f8"),("heel",heel,"<f8"),("triangles",tri,"<i8")):
        a=np.ascontiguousarray(arr,dtype=fmt)
        h.update(k.encode("ascii")+np.array(a.shape,dtype="<i8").tobytes()+a.tobytes())
    return h.hexdigest()

def checked(flat,heel,tri):
    need(flat.ndim==2 and flat.shape==heel.shape and flat.shape[1]==3 and
         300<=len(flat)<=80000 and flat.dtype.kind in "f" and heel.dtype.kind in "f",
         "平足/高跟顶点不匹配")
    need(tri.ndim==2 and tri.shape[1]==3 and 100<=len(tri)<=160000 and tri.dtype.kind in "iu"
         and int(tri.min())>=0 and int(tri.max())<len(flat),"工程脚型三角面无效")
    need(np.isfinite(flat).all() and np.isfinite(heel).all(),"脚型坐标无效")
    need(all(np.max(np.abs(a))<.4 and np.ptp(a[:,0])>.10 and np.ptp(a[:,2])>.08 for a in (flat,heel)),
         "参照不像游戏坐标下的双脚工程网格")
    need(min(np.count_nonzero(flat[:,0]<-.02),np.count_nonzero(flat[:,0]>.02))>=100 and
         .11<float(flat[:,1].max())<.22,"脚型单位、双脚或脚踝范围不匹配")
    spread=np.linalg.norm(heel-flat,axis=1)
    need(.012<float(np.quantile(spread,.8)) and float(spread.max())<.24,
         "未找到有效的高跟形变（或形变幅度异常）")
    return flat,heel,tri

def read(path,family):
    p=Path(path)
    need(p.is_file(),"没有配置工程脚型参照")
    need(p.suffix.lower()==".npz" and p.stat().st_size<32*1024*1024,"脚型参照类型或大小不支持")
    with ZipFile(p) as z:
        need(sum(e.file_size for e in z.infolist())<32*1024*1024,"脚型参照解压尺寸异常")
    if family=="NeoS":
        with p.open("rb") as f:need(hashlib.file_digest(f,"sha256").hexdigest()==NEO_FILE_SHA,"不是匹配的 NeoS 工程参照")
    with np.load(p,allow_pickle=False) as f:
        a=checked(*(f[k] for k in ("flat","heel","triangles")))
        if family=="Rue":
            need(str(f["family"].item())=="Rue" and int(f["schema"].item())==1,
                 "不是由本工具生成的 Rue 工程参照")
            sha=geom_hash(*a)
            need(sha!=NEO_GEOMETRY_SHA and str(f["geometry_sha256"].item())==sha,
                 "Rue 参照几何校验失败，或实际是 NeoS 脚型")
    return a

def prefer(hits):
    ranked=sorted(hits,key=lambda item:item[1][2]["skin_p90_mm"])
    need(ranked,"没有匹配的工程脚型")
    if len(ranked)>1:
        x,y=ranked[0][1][2]["skin_p90_mm"],ranked[1][1][2]["skin_p90_mm"]
        need(y-x>=.75 and y>=1.4*x,"同时贴合 NeoS 和 Rue，无法可靠区分，本选项不加工")
    return ranked[0]
