"""Validated game-coordinate foot references; do not identify a body by its filename or Numpy container."""
import hashlib
from pathlib import Path
from zipfile import ZipFile
import numpy as np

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

def read(path, family):
    """UV and NPY/ZIP headers are irrelevant to deformation. Geometry is not."""
    need(family in ("NeoS", "Rue"), "未知脚型类别，不允许混用参照")
    p = Path(path)
    need(p.is_file(), "没有配置工程脚型参照")
    need(p.suffix.lower() == ".npz" and p.stat().st_size < 32*1024*1024, "脚型参照类型或大小不支持")
    with ZipFile(p) as z:
        names = z.namelist()
        need(len(names) == len(set(names)) and all(x.endswith(".npy") for x in names),
             "脚型参照含重名或不支持的条目")
        need(sum(e.file_size for e in z.infolist()) < 32*1024*1024, "脚型参照解压尺寸异常")
    with np.load(p, allow_pickle=False) as f:
        need(all(k in f.files for k in ("flat", "heel", "triangles")), "参照文件缺少平足、高跟或三角面")
        pair = checked(*(f[k] for k in ("flat", "heel", "triangles")))
        sha = geom_hash(*pair)
        # Older verified NeoS files have no family metadata. They still must
        # pass the full, canonical shape + ordered-triangle fingerprint.
        fields = {"family", "schema", "geometry_sha256"}
        if family == "Rue" or fields.intersection(f.files):
            need(fields.issubset(f.files) and str(f["family"].item()) == family and f["schema"].item() == 1,
                 "脚型参照类别或版本不符：请选择对应的 " + family + " 工程素体")
            need(str(f["geometry_sha256"].item()) == sha, "脚型参照已改变，请重新选择原始工程素体")
        if family == "NeoS":
            need(sha == NEO_GEOMETRY_SHA, "脚型不是已验证的 NeoS；请重新选择原版 Neolithe Blender DevKit 1.0.0")
        else:
            need(sha != NEO_GEOMETRY_SHA, "不能把 NeoS 脚型当作 Rue 使用")
        return pair


def prefer(hits):
    ranked=sorted(hits,key=lambda item:item[1][2]["skin_p90_mm"])
    need(ranked,"没有匹配的工程脚型")
    if len(ranked)>1:
        x,y=ranked[0][1][2]["skin_p90_mm"],ranked[1][1][2]["skin_p90_mm"]
        need(y-x>=.75 and y>=1.4*x,"同时贴合 NeoS 和 Rue，无法可靠区分，本选项不加工")
    return ranked[0]
