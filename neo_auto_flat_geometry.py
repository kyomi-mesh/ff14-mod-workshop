"""Generic NeoS heel-to-flat stage: distinguish supported geometry without author labels."""
import argparse, hashlib, json, math, os, re, sys
from pathlib import Path
from zipfile import BadZipFile,ZipFile
import numpy as np
from mathutils import Vector
from mathutils.bvhtree import BVHTree
from mathutils.geometry import barycentric_transform

HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE))
import flat_engine as pack
import foot_reference_families as families
from neo_flat_mdl import XIVModel, assemble_mdl, read_mesh_streams, read_submesh_indices

SKIN="/mt_c0201b0001_bibo.mtrl"
NEO_Y_END=.151066
TAPER_WIDTH=.016066
EPS=1e-10
REF_SHA="82e9ebf394ead54db782a6522710ae687a2cfee46a34a52671c1851050cda8fa"

def req(b,s):
    if not b: raise ValueError(s)

def tree(p,tr):return BVHTree.FromPolygons(p.tolist(),tr.tolist(),all_triangles=True)
def gaps(t,p):return np.asarray([t.find_nearest(Vector(q))[3] for q in p])
def qdist(d,q):return float(np.quantile(d,q))

def streams(m,i):
    md=m.meshes[i]; sx,sy,sz=md.vertex_buffer_stride
    req(md.vertex_stream_count==2 and sx>=12 and sy>0 and sz==0 and 0<md.vertex_count<=65535,"不支持的 MDL 顶点布局")
    ds=[e for e in m.vertex_declarations[i].vertex_elements if e.usage.name=="POSITION"]
    req(len(ds)==1 and (ds[0].stream,ds[0].offset,ds[0].type.name)==(0,0,"SINGLE3"),"脚部坐标格式未支持")
    a,b=read_mesh_streams(m,i)
    a=np.frombuffer(a,np.uint8).reshape(md.vertex_count,sx).copy()
    b=np.frombuffer(b,np.uint8).reshape(md.vertex_count,sy).copy()
    p=a[:,:12].view("<f4").reshape(-1,3)
    req(np.isfinite(p).all(),"网格坐标无效")
    parts=[]
    for j in range(md.submesh_index,md.submesh_index+md.submesh_count):
        s=m.submeshes[j]
        f=read_submesh_indices(m,j)
        req(len(f)>0 and len(f)%3==0 and int(f.max())<len(p),"部件索引无效")
        parts.append((s.attribute_idx_mask,f))
    req(parts,"模型没有可识别部件")
    return a,b,p,parts

def fit(p,F,H,tri):
    p=np.unique(p,axis=0)
    # Strong geometric anchor: skin on both feet, not the cloth, and not the ankle seam.
    p=p[(p[:,1]<.105)&(np.abs(p[:,0])>.021)]
    req(len(p)>=300 and min(np.count_nonzero(p[:,0]<0),np.count_nonzero(p[:,0]>0))>=100,
        "缺少足够的双脚脚皮参照点")
    sample=np.vstack([v[::max(1,len(v)//630)] for v in (p[p[:,0]<0],p[p[:,0]>0])])
    flat_d=gaps(tree(F,tri),sample)
    d=H-F
    def evaluate(k):
        t=tree(F+k*d,tri); z=gaps(t,sample)
        return (float(np.mean(np.minimum(z,.012)**2)),k,t,qdist(z,.5),
                max(qdist(z[sample[:,0]<0],.9),qdist(z[sample[:,0]>0],.9)))
    coarse=min((evaluate(float(k)) for k in np.linspace(.10,1.,19)),key=lambda r:r[0])
    fine=min((evaluate(float(k)) for k in np.linspace(max(.08,coarse[1]-.045),min(1.,coarse[1]+.045),19)),key=lambda r:r[0])
    score,k,t,med,p90=fine
    req(med<=.0014 and p90<=.00325 and p90<qdist(flat_d,.9)*.36 and qdist(flat_d,.5)>.0035,
        f"不像已支持的 NeoS 高跟脚（拟合中位 {med*1000:.2f} mm，双侧 P90 {p90*1000:.2f} mm），未猜测")
    return t,F+k*d,dict(heel_amount=round(k,5),skin_median_mm=round(med*1000,3),skin_p90_mm=round(p90*1000,3))

def empty_placeholder(m,i):
    x=m.meshes[i]
    if x.vertex_count!=0:return False
    req(x.idx_count==0 and all(m.submeshes[x.submesh_index+j].idx_count==0 for j in range(x.submesh_count)),
        "空网格仍引用三角面，不能安全处理")
    return True

def classify(m,style,F,H,tri):
    req(m.header.lod_count==1 and not any(len(getattr(m,k)) for k in
        ("shapes","shape_meshes","element_ids","terrain_shadow_meshes","terrain_shadow_submeshes","neck_morphs","face_data")),
        "只支持单 LOD、无形态或特殊几何的鞋槽模型")
    lod=m.lods[0]
    req(lod.mesh_idx==0 and lod.mesh_count==len(m.meshes) and not any(getattr(lod,k) for k in
        ("water_mesh_count","shadow_mesh_count","terrain_shadow_mesh_count","vertical_fog_mesh_count","edge_geometry_size")),
        "含额外 LOD 或渲染网格，未自动重组")
    req(0<len(m.attributes)<=32 and len(set(m.attributes))==len(m.attributes),"模型部件属性不明确")
    heels=[i for i,n in enumerate(m.attributes) if re.fullmatch(r"heels_offset=-?\d+(\.\d+)?",n)]
    req(len(heels)==1 and abs(float(m.attributes[heels[0]].split("=")[1]))>1e-6,
        "缺少明确的原高跟偏移；先不自动去鞋")
    heelbit=1<<heels[0]
    skin=[i for i,x in enumerate(m.meshes) if m.materials[x.material_idx]==SKIN]
    req(len(skin)==1,"不能唯一分辨脚皮")
    skin=skin[0]
    _,_,p,skin_parts=streams(m,skin)
    req(any(mask&heelbit for mask,_ in skin_parts),"脚皮未绑定高跟偏移")
    t,S,stat=fit(p,F,H,tri)
    parts=[]
    for i in range(len(m.meshes)):
        if i==skin or empty_placeholder(m,i): continue
        _,_,p,rows=streams(m,i)
        for j,(mask,faces) in enumerate(rows):
            ids=np.unique(faces); pts=p[ids]
            lo=pts[(pts[:,1]<.135)&(np.abs(pts[:,0])>.021)]
            low=len(lo)
            near=None
            if low>=24:
                near=np.quantile(gaps(t,lo[::max(1,low//600)]),[.5,.9,.99])
            parts.append(dict(mesh=i,part=j,mask=mask,low=low,near=near,
                              miny=float(pts[:,1].min()),maxy=float(pts[:,1].max()),
                              both=bool(np.any(pts[:,0]<0) and np.any(pts[:,0]>0))))
    styles={1<<i for i,n in enumerate(m.attributes)
            if re.fullmatch(r"atr_sv_[a-j]",n) and style&(1<<(ord(n[-1])-97))}
    req(len(styles)>=2,"鞋槽没有足够独立的开关位，不能凭外观猜哪部分是鞋")
    def onebit(part,bit):return part["mask"]&~heelbit==bit
    sockbits={b for b in styles for x in parts if onebit(x,b) and x["near"] is not None and x["both"]
             and x["maxy"]>.18 and x["near"][0]<.004 and x["near"][1]<.007 and x["near"][2]<.011}
    shoebits={b for b in styles for x in parts if onebit(x,b) and x["near"] is not None and x["both"]
             and x["miny"]<.055 and x["maxy"]<.30 and x["near"][1]>.011 and x["near"][2]>.023}
    req(sockbits and len(shoebits)==1 and not sockbits&shoebits,"袜身与鞋未形成可唯一分开的几何/开关组合")
    style_union=sum(sockbits); bb=next(iter(shoebits)); known=sockbits|{bb}
    req(not any((x["mask"]&(style_union|bb)) and x["mask"]&~heelbit not in known for x in parts),
        "同一部件共用多个开关，保守停下")
    req(not any((mask&(style_union|bb)) for mask,_ in skin_parts),"脚皮与鞋或袜共用开关，保守停下")
    req(not any(x["low"]>=32 and x["mask"]&~heelbit not in known for x in parts),
        "足区存在未分清的其他附件")
    socks={(x["mesh"],x["part"]) for x in parts if any(onebit(x,b) for b in sockbits)}
    shoes={(x["mesh"],x["part"]) for x in parts if onebit(x,bb)}
    req(socks and shoes,"未确认独立鞋和袜")
    stat.update(skin=skin,sock_parts=sorted(socks),shoe_parts=sorted(shoes))
    return t,S,stat,socks,shoes,heelbit

def frame(v1,v2,v3):
    u=(v2-v1).normalized()
    n=u.cross(v3-v1)
    if n.length<1e-8:return None
    n.normalize()
    y=n.cross(u)
    return np.asarray([tuple(u),tuple(y),tuple(n)]).T

def move(src, ids, F,S,tri,t,end):
    old=np.asarray(src,dtype=np.float32); dst=old.copy()
    taper=end-TAPER_WIDTH; ids=np.asarray(ids,dtype=np.int64); ids=ids[old[ids,1]<end]
    rotations={}; changes=[]
    for i in ids:
        p=Vector(old[i]); point,_,j,gap=t.find_nearest(p)
        blend=max(0.,min(1.,(end-p.y)/(end-taper)))
        blend=blend*blend*(3-2*blend)
        if gap>.0105 and p.y>=taper:continue
        req(gap<=.0105,"足部偏离参考曲面超过安全距离")
        if j not in rotations:
            u=[Vector(S[k]) for k in tri[j]]
            v=[Vector(F[k]) for k in tri[j]]
            A,B=frame(*u),frame(*v)
            req(A is not None and B is not None,"脚型参照存在退化三角形")
            rotations[j]=(u,v,B@A.T)
        u,v,R=rotations[j]
        mapped=barycentric_transform(point,*u,*v)
        q=mapped+Vector(R@np.asarray(p-point))
        req(math.isfinite(q.length) and (q-p).length<.095,"足部形变量超出上限")
        dst[i]=tuple(p.lerp(q,blend));changes.append((i,j,blend))
    return dst,changes,rotations

def check_faces(old,new,idx):
    faces=idx.reshape(-1,3)
    q=old[faces];r=new[faces]
    s=np.linalg.norm(np.cross(q[:,1]-q[:,0],q[:,2]-q[:,0]),axis=1)
    v=np.linalg.norm(np.cross(r[:,1]-r[:,0],r[:,2]-r[:,0]),axis=1)
    req(not np.any((s>EPS)&(v<np.maximum(EPS*.2,s*.020))),"形变造成新增退化/严重压扁面")

def apply_normals(a,b,changes,rotations,decl):
    normals=[x for x in decl.vertex_elements if x.usage.name=="NORMAL"]
    tangent=[x for x in decl.vertex_elements if x.usage.name=="TANGENT"]
    req(len(normals)==len(tangent)==1 and normals[0].type.name=="SINGLE3"
        and tangent[0].type.name=="NBYTE4","法线或切线格式未支持")
    def field(e,size):
        ar=(a,b)[e.stream];req(int(e.offset)+size<=ar.shape[1],"渲染顶点声明越界")
        return ar[:,e.offset:e.offset+size]
    n=field(normals[0],12).view("<f4")
    tv=field(tangent[0],4)
    for i,j,w in changes:
        _,_,R=rotations[j]
        for v,isnormal in ((n[i],True),(tv[i,:3],False)):
            x=(np.asarray(v,dtype=float) if isnormal else (np.asarray(v,dtype=float)*2./255.-1.))
            q=(1-w)*x+w*(R@x)
            L=np.linalg.norm(q)
            if not np.isfinite(L) or L<.0001:continue
            q=q/L
            if isnormal:v[:]=q
            else:v[:]=np.clip(np.rint((q+1)*127.5),0,255).astype(np.uint8)

def rebuild(m,result,F,tri):
    t,S,stat,socks,shoes,heelbit=result
    end=NEO_Y_END if stat.get("family","NeoS")=="NeoS" else float(F[:,1].max())+.000002
    specs=[]
    attr=[("heels_offset=0.0000" if (1<<i)==heelbit else a) for i,a in enumerate(m.attributes)]
    for i,md in enumerate(m.meshes):
        if empty_placeholder(m,i):continue
        a,b,p,parts=streams(m,i)
        keep=[(j,f,mask&~heelbit) for j,(mask,f) in enumerate(parts) if (i,j) not in shoes]
        if not keep:continue
        change=[f for j,f,_ in keep if i==stat["skin"] or (i,j) in socks]
        if change:
            initial=p.copy()
            ids=np.unique(np.concatenate(change))
            affected=np.unique(np.concatenate([f for j,f,_ in keep if i!=stat["skin"] and (i,j) not in socks])) \
                if any(i!=stat["skin"] and (i,j) not in socks for j,_,_ in keep) else np.array([],dtype=int)
            req(not np.intersect1d(affected,ids[p[ids,1]<end]).size,"袜体与非袜部件共用足区顶点")
            final,changes,rot=move(initial,ids,F,S,tri,t,end)
            req(len(changes)>0 or not len(ids[initial[ids,1]<end]),"没有可变形的足区顶点")
            for _,f,_ in keep:check_faces(initial,final,f)
            req(np.array_equal(initial[initial[:,1]>=end],final[initial[:,1]>=end]),"变形越过脚踝边界")
            p[:]=final
            if changes:apply_normals(a,b,changes,rot,m.vertex_declarations[i])
        used,remap=np.unique(np.concatenate([f for _,f,_ in keep]),return_inverse=True)
        cursor=0;parts_new=[]
        for _,f,bit in keep:
            parts_new.append(dict(idx=remap[cursor:cursor+len(f)].astype(np.uint16),attr_mask=bit))
            cursor+=len(f)
        used_table=m.bone_tables[md.bone_table_idx]
        # Assembler carries the same bone table and raw weights, preserving local palette indices.
        bt=list(used_table.bone_idx)[:used_table.bone_count]
        req(len(bt)>0 and all(0<=int(k)<len(m.bones) for k in bt),"骨索引表无效")
        specs.append(dict(vdecl=m.vertex_declarations[i],base_mesh=md,vertex_count=len(used),
                          s0=a[used].tobytes(),s1=b[used].tobytes(),stride0=a.shape[1],stride1=b.shape[1],
                          pos=p[used],bone_table=bt,material_idx=md.material_idx,submeshes=parts_new))
    req(specs and len(shoes)>0,"无有效平足输出")
    data=assemble_mdl(m,attr,m.materials,m.bones,m.bone_bounding_boxes,specs)
    out=XIVModel.from_bytes(data)
    req(out.attributes==attr and out.materials==m.materials and out.bones==m.bones and len(out.meshes)==len(specs),
        "回读模型材质、属性或骨骼不一致")
    for i, spec in enumerate(specs):
        a,b,p,pa=streams(out,i)
        z=out.meshes[i]
        bt=out.bone_tables[z.bone_table_idx]
        req(a.tobytes()==spec["s0"] and b.tobytes()==spec["s1"]
            and z.material_idx==spec["material_idx"] and
            list(bt.bone_idx)[:bt.bone_count]==spec["bone_table"] and
            len(pa)==len(spec["submeshes"]),"回读顶点、权重、UV 或材质不一致")
        for (mask,idx), want in zip(pa,spec["submeshes"]):
            req(mask==want["attr_mask"] and np.array_equal(idx,want["idx"]),"回读部件索引不一致")
    return data

def imc_mask(meta,game):
    eid=int(pack.SHOE_PATH.fullmatch(game)[1])
    bits=0
    for g in meta["Groups"]:
        id=g.get("Identifier")
        if g.get("Type")!="Imc" or not isinstance(id,dict) or id.get("PrimaryId")!=eid or id.get("EquipSlot")!="Feet":continue
        for o in g["Options"]:
            bit=o.get("AttributeMask")
            if type(bit) is int and 0<bit<1024 and bit&(bit-1)==0:bits|=bit
    return bits

def invoke(a):
    available={}; missing={}
    refs={"NeoS":pack.DEVKIT,"Rue":Path(os.environ.get("FF14_RUE_REF") or HERE/"Rue_Feet.npz")}
    for family,p in refs.items():
        try:available[family]=families.read(p,family)
        except (OSError,ValueError,KeyError,TypeError,IndexError,EOFError,BadZipFile) as e:missing[family]=str(e)
    for family,why in missing.items():
        print(f"{family}：参照不可用，跳过该体型（{why}）。",flush=True)
    if not available:
        (a.work/"neo-auto-report.json").write_text(json.dumps(
            dict(candidates=[],rejected=[],unavailable=missing),ensure_ascii=False,indent=2),encoding="utf-8")
        return
    with ZipFile(a.source) as z:
        ix=pack.index(z);meta=pack.read_meta(z,ix);routes,_=pack.inspect_shoe_routes(z,meta,ix)
        candidates=[]; rejects=[]
        eye={}
        effective=pack.effective_shoes(meta,routes)
        for r in effective:
            g=r["group_index"];o=r["option_index"]
            if meta["Groups"][g].get("Type")!="Single":continue
            group=meta["Groups"][g];opt=group["Options"][o]
            label=f"{group.get('Name','')} → {opt.get('Name','')}"
            try:
                req(not group.get("Condition") and not opt.get("Condition") and not group.get("Containers"),
                    "条件选项暂不自动追加")
                req(not r.get("route_error"),
                    r.get("route_error","多个组同时覆盖同一鞋槽"))
                req(sum(1 for row in effective if row["group_index"]==g and row["option_index"]==o
                        and row["kind"] in ("option","inherited"))==1,"单个选项覆盖多个鞋槽模型，暂不自动追加")
                data=z.read(ix[pack.norm(r["member"])])
                model=XIVModel.from_bytes(data)
                hits=[];causes=[]
                for family,(F,H,tri) in available.items():
                    try:
                        trial=classify(model,imc_mask(meta,r["game"]),F,H,tri)
                        if family=="NeoS" and "Rue" not in available:
                            req(trial[2]["skin_p90_mm"]<=2.4,"只配了 NeoS 且贴合度不足，不能排除其他体型")
                        trial[2]["family"]=family
                        hits.append((family,trial))
                    except (ValueError,AttributeError,KeyError,IndexError,AssertionError,RuntimeError,TypeError,OverflowError) as e:
                        causes.append(f"{family}：{e}")
                req(hits,"；".join(causes))
                family,res=families.prefer(hits)
                found=dict(r,**res[2])
                candidates.append(found)
                if not a.scan:
                    eye[len(candidates)-1]=(model,res,available[family])
                print("识别成功："+label+f"；{family} 拟合 P90 {res[2]['skin_p90_mm']:.2f} mm",flush=True)
            except (ValueError,AttributeError,KeyError,IndexError,AssertionError,RuntimeError,TypeError,OverflowError) as e:
                rejects.append(dict(label=label,reason=str(e)))
                print("不处理："+label+"；"+str(e),flush=True)
        if candidates:
            req(len({x["group_index"] for x in candidates})==1,"多个可转换组选项，暂不自动选")
        if not a.scan:
            converted=[]
            for i,x in enumerate(candidates):
                m,res,(F,H,tri)=eye[i]
                try:data=rebuild(m,res,F,tri)
                except (ValueError,RuntimeError,AssertionError,TypeError,OverflowError,IndexError,KeyError) as e:
                    label=meta["Groups"][x["group_index"]]["Options"][x["option_index"]]["Name"]
                    rejected="形变或模型回读未通过："+str(e)
                    rejects.append(dict(label=label,reason=rejected))
                    print("不处理："+label+"；"+rejected,flush=True)
                    continue
                x["flat_file"]=f"neo_flat_{len(converted)+1}.mdl"
                if not a.check:(a.work/x["flat_file"]).write_bytes(data)
                x["flat_sha256"]=hashlib.sha256(data).hexdigest()
                converted.append(x)
            candidates=converted
        (a.work/"neo-auto-report.json").write_text(json.dumps(dict(candidates=candidates,rejected=rejects,unavailable=missing),
               ensure_ascii=False,indent=2),encoding="utf-8")

def main():
    argv=sys.argv[sys.argv.index("--")+1:] if "--" in sys.argv else sys.argv[1:]
    p=argparse.ArgumentParser();p.add_argument("source",type=Path);p.add_argument("work",type=Path);p.add_argument("--scan",action="store_true");p.add_argument("--check",action="store_true")
    invoke(p.parse_args(argv))

if __name__=="__main__":main()
