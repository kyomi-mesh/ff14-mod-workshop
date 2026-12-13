import json, math, sys
from pathlib import Path
import bpy
import numpy as np

def require(ok, msg):
    if not ok: raise ValueError(msg)

def visual_parts(names, configured_uv):
    deps=bpy.context.evaluated_depsgraph_get()
    vv, ff, uv_all=[],[],[]
    for name in names:
        obj=bpy.context.scene.objects.get(name)
        require(obj and obj.type=="MESH",f"母模没有指定网格：{name}")
        src=obj.evaluated_get(deps)
        me=src.to_mesh(preserve_all_data_layers=True,depsgraph=deps)
        try:
            layer=me.uv_layers.get(configured_uv) if configured_uv else (me.uv_layers[0] if len(me.uv_layers) else None)
            require(layer,f"母模 {name} 缺少指定 UV：{configured_uv}")
            me.calc_loop_triangles()
            start=len(vv)
            vv.extend(tuple(obj.matrix_world @ v.co) for v in me.vertices)
            for tri in me.loop_triangles:
                ff.append(tuple(start+i for i in tri.vertices))
                uv_all.append([tuple(layer.data[i].uv) for i in tri.loops])
        finally:
            src.to_mesh_clear()
    return vv,ff,uv_all

def temp_mesh(name, vertices, faces, face_uv, labels):
    # Duplicate only across region boundaries to make unambiguous face ownership.
    idx={};vv=[];ff=[];ret_uv=[];groups={}
    for face,uv,label in zip(faces,face_uv,labels):
        if len(set(face))!=3: continue
        n=[]
        for i in face:
            token=(label,i)
            if token not in idx:
                idx[token]=len(vv);vv.append(vertices[i])
                if label: groups.setdefault(label,[]).append(idx[token])
            n.append(idx[token])
        ff.append(n);ret_uv.append(uv)
    require(ff,f"{name}: no faces")
    tmp=bpy.data.meshes.new(name)
    tmp.from_pydata(vv,[],ff);tmp.update()
    require(len(tmp.polygons)==len(ret_uv),"cannot preserve UV loop index assignment")
    u=tmp.uv_layers.new(name="TransferUV")
    for poly,coords in zip(tmp.polygons,ret_uv):
        for lid,uv in zip(poly.loop_indices,coords): u.data[lid].uv=uv
        poly.use_smooth=True
    ob=bpy.data.objects.new(name,tmp)
    bpy.context.scene.collection.objects.link(ob)
    for label,ids in groups.items(): ob.vertex_groups.new(name=label).add(ids,1.0,"REPLACE")
    return ob

def labels_for(v,f,policy,side,which,whole):
    centers=np.asarray(v,dtype=float)[np.asarray(f,dtype=int)].mean(axis=1)
    require(np.isfinite(centers).all(),"非有限网格坐标")
    if policy:
        labels=[None]*len(f)
        for region in policy:
            valid=np.ones(len(f),dtype=bool)
            for i,axis in enumerate("xyz"):
                bounds=region.get(which+"_"+axis,region.get(axis))
                if bounds is not None:
                    lo,hi=bounds
                    require(lo<hi,f"分区 {region['name']} 范围不正确")
                    valid&= (centers[:,i]>=lo)&(centers[:,i]<hi)
            spots=np.flatnonzero(valid)
            require(len(spots)>0,f"分区 {region['name']}：{which} 找不到面")
            require(not any(labels[x] is not None for x in spots),f"分区 {region['name']}：{which} 面重复")
            for x in spots:labels[x]=region["name"]
        if which=="target":
            require(all(x is not None for x in labels),"分区未覆盖所有目标网格面")
        return labels
    if side is not None:
        return ["right" if x < float(side) else "left" for x in centers[:,0]]
    if whole:return [None]*len(f)
    raise ValueError("未配置两侧/解剖分区：请选择 side_split_x 或 regions；单面测试可确认 confirm_whole_surface")

def check_reuse(sv,sf,suv,tv,tf,tuv):
    """See if corresponding texture coordinates actually land on the same nearby point."""
    from mathutils import Vector
    from mathutils.bvhtree import BVHTree
    from mathutils.geometry import barycentric_transform
    sflat=[(float(uv[0]),float(uv[1]),0) for row in suv for uv in row]
    fs=[(i,i+1,i+2) for i in range(0,len(sflat),3)]
    bvh=BVHTree.FromPolygons(sflat,fs,all_triangles=True)
    errors=[]; locerrs=[]
    for j in range(0,len(tf),max(1,len(tf)//1200)):
        uv=Vector(((tuv[j][0][0]+tuv[j][1][0]+tuv[j][2][0])/3,
                   (tuv[j][0][1]+tuv[j][1][1]+tuv[j][2][1])/3,0))
        loc,_,i,error=bvh.find_nearest(uv)
        require(loc is not None and error is not None and i>=0,"复用校验找不到对应源 UV")
        p=barycentric_transform(loc, *(Vector(sflat[k]) for k in fs[i]), *(Vector(sv[k]) for k in sf[i]))
        q=sum((Vector(tv[k]) for k in tf[j]),Vector())/3
        errors.append(error);locerrs.append((p-q).length)
    q95=float(np.percentile(locerrs,95));mx=max(locerrs);uve=float(np.percentile(errors,95))
    print(f"UV_REUSE: spatial p95={q95:.6f} max={mx:.6f}; UV p95={uve:.6f}",flush=True)
    require(q95<=0.006 and mx<=0.020 and uve<=0.003,
            "直接复用 UV 的近邻校验失败；请选择分区重烘或核对源、母模。")

def main():
    dp,out=map(Path,sys.argv[sys.argv.index("--")+1:])
    cfg=json.loads(dp.read_text(encoding="utf-8-sig"))
    target=cfg.get("target")
    if not target:
        canon=[f"Tights 1.{i}" for i in range(5)]
        candidates=[x.name for x in bpy.context.scene.objects if x.type=="MESH"]
        if all(x in candidates for x in canon):target=canon
        else:
            require(len(candidates)==1,"有多个母模网格，请指定 target；候选："+", ".join(candidates[:25]))
            target=candidates
    if isinstance(target,str):target=[target]
    require(isinstance(target,list) and target and len(set(target))==len(target),"target 应是唯一网格名或网格名列表")
    sv,sf,suv=(cfg["source_geometry"][k] for k in ("vertices","faces","uvs"))
    suv=[[suv[i] for i in f] for f in sf]
    tv,tf,tuv=visual_parts(target,cfg.get("target_uv"))
    require(sf and tf,"缺少可用于转移的原袜或母模面")
    sys.path.insert(0,str(Path(__file__).resolve().parent))
    from tex_trim import crop
    tv,tf,tuv,trim_report=crop(tv,tf,tuv,sv,sf,suv,cfg["transfer_maps"],cfg.get("trim",{}))
    print("袜口预检："+json.dumps(trim_report,ensure_ascii=False),flush=True)
    sb=np.asarray(sv);tb=np.asarray(tv)
    require(np.isfinite(sb).all() and np.isfinite(tb).all(),"非法网格坐标")
    if cfg["mode"]=="reuse":
        require(cfg.get("confirm_uv_compatible") is True,"复用原图需要确认新旧 UV 对应")
        check_reuse(sv,sf,suv,tv,tf,tuv)
        rl=[];sl=[None]*len(sf);tl=[None]*len(tf)
    else:
        policy=cfg.get("regions")
        split=cfg.get("side_split_x")
        whole=cfg.get("confirm_whole_surface") is True
        sl=labels_for(sv,sf,policy,split,"source",whole)
        tl=labels_for(tv,tf,policy,split,"target",whole)
        if policy:
            source_ok=[i for i,x in enumerate(sl) if x is not None]
            sf=[sf[i] for i in source_ok];suv=[suv[i] for i in source_ok];sl=[sl[i] for i in source_ok]
        require(set(tl)<=set(sl),"源袜缺少母模分区")
        rl=[{"name":n,"source_groups":[n],"target_groups":[n]} for n in sorted(set(tl)-{None})]
    source=temp_mesh("FF14 source / comparison",sv,sf,suv,sl)
    target_preview=temp_mesh("FF14 mother / frozen preview",tv,tf,tuv,tl)
    target_out=dict(source=source.name,target=target_preview.name,source_uv="TransferUV",target_uv="TransferUV",
      mode=cfg["mode"],maps=cfg["transfer_maps"],regions=rl)
    for field in ("confirm_uv_compatible","confirm_target_uv_nonoverlap","confirm_whole_surface","size","ray_distance",
                  "extrusion","padding","max_missing_fraction"):
        if field in cfg:target_out[field]=cfg[field]
    f=dp.with_name("transfer_profile.json");f.write_text(json.dumps(target_out,ensure_ascii=False),encoding="utf-8")
    wd=str(Path(__file__).resolve().parent)
    sys.path.insert(0,wd)
    import texture_transfer
    previous=sys.argv
    try:
        sys.argv=["blender","--","--config",str(f),"--out",str(out)]
        texture_transfer.main()
        (out/"trim_report.json").write_text(json.dumps(trim_report,ensure_ascii=False,indent=2),encoding="utf-8")
    finally:
        sys.argv=previous

if __name__=="__main__":main()
