"""Geometry-confirmed top-edge trimming for frozen mother preview meshes.
Z is up (meters), X splits legs. Never edits the saved mother.
"""
from collections import Counter,defaultdict
import math
from pathlib import Path
import numpy as np

def need(ok,msg):
    if not ok: raise ValueError("袜口裁剪："+msg)

def ring_find(v,f):
    keys={}; w=[]; ix=[]
    for p in v:
        key=tuple(round(float(x)/.00002) for x in p)
        j=keys.get(key)
        if j is None:
            j=len(w); keys[key]=j; w.append(np.asarray(p,dtype=float))
        ix.append(j)
    edge=Counter()
    lookup={}
    for fi,tri in enumerate(f):
        a=[ix[i] for i in tri]
        if len(set(a))<3: continue
        for u,t in ((0,1),(1,2),(2,0)):
            pair=tuple(sorted((a[u],a[t])))
            edge[pair]+=1;lookup[pair]=(fi,u,t)
    adj=defaultdict(list)
    for (a,b),n in edge.items():
        if n==1: adj[a].append(b);adj[b].append(a)
    seen=set(); rings=[]; branches=[]
    for entry in adj:
        if entry in seen:continue
        todo=[entry]; group={entry}
        for a in todo:
            for b in adj[a]:
                if b not in group:group.add(b);todo.append(b)
        seen.update(group)
        if len(group)<8:continue
        pts=np.asarray([w[k] for k in group])
        if any(len(adj[k])!=2 for k in group):
            branches.append(pts);continue
        trail=[entry]; prev=None
        while True:
            a=trail[-1];b=next(x for x in adj[a] if x!=prev)
            if b==entry:break
            need(b not in trail,"原边界无法排成单一闭环")
            trail.append(b);prev=a
        sample=[lookup[tuple(sorted((a,b)))] for a,b in zip(trail,trail[1:]+trail[:1])]
        rings.append((np.asarray([w[k] for k in trail]),sample))
    return rings,branches

def top_openings(v,f):
    raw,branches=ring_find(v,f)
    top=float(np.max(np.asarray(v)[:,2])); out=[]
    for p,s in raw:
        xy=np.ptp(p[:,:2],axis=0); z=np.ptp(p[:,2]); mean=float(p[:,2].mean())
        if top-mean<=.12 and mean>=.40 and min(xy)>=.028 and z<=.15:
            out.append((p,s))
    need(not any(float(q[:,2].max())>top-.09 and min(np.ptp(q[:,:2],axis=0))>.024 for q in branches),
         "原袜上口有分叉或重叠边，不能确定唯一轮廓")
    need(out, "没有可确认的顶部网格闭环；可能袜口来自透明贴图，或选错网格")
    if len(out)==1:
        p=out[0][0]
        need(p[:,0].min()<-.038 and p[:,0].max()>.038 and p[:,2].mean()>.64,
             "只找到单腿开口或非腰口边界；不会把两腿／装饰裁成同一高度")
        kind="waist"; selected={0:out[0]}
    elif len(out)==2:
        def side(pair):
            p=pair[0]; s=1 if p[:,0].mean()>0 else -1
            need(min(s*p[:,0])>-.008 and abs(p[:,0].mean())>.028,"两个上口不能明确分为左右腿")
            return s
        selected={side(x):x for x in out}
        need(set(selected)=={-1,1},"同一腿有多重上口，需先指定真正的袜口")
        kind="thigh"
    else:
        raise ValueError("袜口裁剪：顶部存在多个候选开口，停止以免误裁")
    return kind,selected

def test_opacity(maps,suv,rings):
    if not any(m.get('role') in {'alpha','base_color'} for m in maps): return []
    import bpy
    checked=[]
    for m in maps:
        is_alpha=m.get("role")=="alpha"
        # A known base color alpha of a cutout can also define the border.
        if not is_alpha and m.get("role")!="base_color":continue
        chan="RGBA".index(m.get("channel","A").upper()) if is_alpha else 3
        img=bpy.data.images.load(str(Path(m["file"]).resolve(strict=True)),check_existing=False)
        try:
            w,h=img.size
            need(w>0 and h>0 and w*h<=16777216,"透明度贴图超出自动检查范围")
            rgba=np.empty(w*h*4,dtype=np.float32);img.pixels.foreach_get(rgba)
            rgba=rgba.reshape(h,w,4)
            for side,(_,edges) in rings.items():
                empty=0;count=0
                for fi,a,b in edges:
                    uv1,uv2=np.asarray(suv[fi][a]),np.asarray(suv[fi][b])
                    uv3=np.asarray(suv[fi][3-a-b])
                    for x in (.20,.5,.80):
                        uv=((1-x)*uv1+x*uv2)*.97+.03*uv3
                        k,l=int((uv[0]%1)*w),int((uv[1]%1)*h)
                        empty += rgba[l,k,chan]<=.035;count+=1
                frac=float(empty/max(1,count))
                need(frac<=.12,f"原袜网格边一带有 {frac:.0%} 接近全透明；可能是贴图决定袜口，停止")
                checked.append({"map":m.get("name"),"side":side,"clear_fraction":frac})
        finally:bpy.data.images.remove(img)
    return checked

def contour(p):
    c=p[:,:2].mean(axis=0);xy=p[:,:2]-c
    roll=np.roll(xy,-1,axis=0);diff=roll-xy
    def lookup(theta):
        ray=np.array([math.cos(theta),math.sin(theta)])
        cross=lambda a,b: a[...,0]*b[...,1]-a[...,1]*b[...,0]
        good=[]
        for i,(a,d) in enumerate(zip(xy,diff)):
            den=float(cross(d,ray))
            if abs(den)<1e-10:continue
            t=-float(cross(a,ray))/den
            if -1e-7<=t<=1+1e-7:
                rad=float((a+t*d)@ray)
                if rad>1e-6:good.append((rad,float((1-t)*p[i,2]+t*p[(i+1)%len(p),2])))
        good.sort()
        clean=[q for i,q in enumerate(good) if not i or abs(q[0]-good[i-1][0])>.0001]
        need(len(clean)==1,"原边界相对腿／腰中心有折返或缺口，无法安全转移")
        return clean[0]
    vals=np.asarray([lookup(2*math.pi*j/96) for j in range(96)])
    need(vals[:,0].min()>.009,"上口轮廓过窄，可能选到装饰或开孔")
    def at(point):
        d=point[:2]-c
        step=(math.atan2(d[1],d[0])%(2*math.pi))*96/(2*math.pi)
        i=int(step)%96;t=step-int(step)
        radius,z=(1-t)*vals[i]+t*vals[(i+1)%96]
        return float(z),float(radius),float(np.linalg.norm(d))
    return at

def crop(v,f,uvs,s_v,s_f,s_uv,maps,policy):
    need(isinstance(policy,dict) and set(policy)<= {"mode","confirm_geometry_boundary","reason","kind"},"trim 配置字段无效")
    mode=policy.get("mode","auto")
    if mode=="off":
        need(policy.get("reason"),"跳过裁剪须注明是局部测试或已确认同高度")
        return v,f,uvs,{"status":"skipped","reason":policy["reason"]}
    need(mode=="auto","trim.mode 应为 auto 或 off")
    kind,rings=top_openings(s_v,s_f)
    need(policy.get("kind",kind)==kind,"原袜口识别类型与预期不一致")
    alpha=test_opacity(maps,s_uv,rings)
    need(alpha or policy.get("confirm_geometry_boundary") is True,
         "未能确认材质的透明边界。请配置透明通道，或确认袜口确由网格决定")
    fun={side:contour(p) for side,(p,_) in rings.items()}
    arr=np.asarray(v,dtype=float)
    src_top=max(float(p[:,2].max()) for p,_ in rings.values())
    need(float(arr[:,2].max())>=src_top-.005,
         "母模比原袜口矮，裁剪不能补高；请更换更高的母模")
    new=list(v); faces=[]; newuv=[]; new_edges={}; intersections=defaultdict(list)
    def sidefor(p): return 0 if kind=="waist" else (1 if p[0]>=0 else -1)
    def delta(p,side):return float(p[2]-fun[side](p)[0])
    signed=[delta(p,sidefor(p)) for p in arr]
    touched=0
    for tri,uv in zip(f,uvs):
        dd=[signed[j] for j in tri]
        if max(dd)<=1.e-7: faces.append(tri);newuv.append(uv);continue
        touched+=1
        if min(dd)>1.e-7:continue
        need(kind=="waist" or len({sidefor(arr[i]) for i in tri})==1,
             "原袜口进入母模裆部跨腿网格，不能安全拆分")
        cut_side=sidefor(arr[tri[0]])
        poly=[]
        for i in range(3):
            j=(i+1)%3; a,b=tri[i],tri[j]; da,db=dd[i],dd[j]
            if da<=1.e-7:poly.append((a,uv[i]))
            if (da<=1.e-7)==(db<=1.e-7):continue
            if abs(da)<=1.e-7:poly.append((a,uv[i]));continue
            if abs(db)<=1.e-7:poly.append((b,uv[j]));continue
            key=tuple(sorted((a,b))); side=cut_side
            lo,hi=0.,1.
            for _ in range(20):
                t=(lo+hi)*.5
                d=delta((1-t)*arr[a]+t*arr[b],side)
                if (d<=0)==(da<=0):lo=t
                else:hi=t
            t=(lo+hi)*.5;p=(1-t)*arr[a]+t*arr[b]
            height,r,actual=fun[side](p)
            need(abs(r-actual)<max(.038,r*.43),"原袜与母模在袜口相距过远；请先核对体型对齐")
            if key not in new_edges:
                new_edges[key]=len(new);new.append(tuple(p));intersections[side].append(tuple(p))
            mix=tuple((1-t)*uv[i][k]+t*uv[j][k] for k in range(2))
            poly.append((new_edges[key],mix))
        uniq=[];ids=set()
        for x in poly:
            if x[0] not in ids:ids.add(x[0]);uniq.append(x)
        for j in range(1,len(uniq)-1):
            row=[uniq[0],uniq[j],uniq[j+1]]
            faces.append(tuple(x[0] for x in row));newuv.append([x[1] for x in row])
    need(faces,"裁剪删除了全部目标面，请确认目标和原袜高度")
    if touched:
        if not new_edges:
            # A preexisting open edge or a disconnected piece can appear removed with no transition.
            need(np.max(arr[:,2])<=src_top+.001,"未得到有效的裁剪交线")
        else:
            need(set(intersections)==set(rings) and all(len(q)>=8 for q in intersections.values()),
                 "裁剪后没有形成完整的预期左右边界")
            # Check the generated top edges themselves form closed cycles after welding UV seams.
            loops,broken=ring_find(new,faces)
            for side,(p,_) in rings.items():
                def belongs(a):
                    return (side==0 or int(np.sign(a[:,0].mean()))==side) and all(
                        abs(fun[side](x)[0]-x[2])<.0012 for x in a)
                need(sum(belongs(a) for a,_ in loops)==1 and not any(belongs(a) for a in broken),
                     "裁出的袜口断开或出现多重轮廓，停止交付")
    else:
        # Same maximum height does not prove the same opening around the whole circumference.
        tkind,tr=top_openings(v,f)
        need(tkind==kind and set(tr)==set(rings),"母模现有开口与原袜类别不符")
        for side,(pp,_) in tr.items():
            need(max(abs(delta(q,side)) for q in pp)<=.002,"母模在部分角度比原袜口低，不能靠裁剪恢复高度")
    used=sorted({j for face in faces for j in face})
    index={j:i for i,j in enumerate(used)}
    report={"status":"trimmed" if touched else "already_at_border","kind":kind,"opacity_checks":alpha,
            "source_border_mm":{str(k):[float(p[:,2].min()*1000),float(p[:,2].max()*1000)] for k,(p,_) in rings.items()},
            "intersections":{str(k):len(x) for k,x in intersections.items()},
            "faces_before":len(f),"faces_after":len(faces)}
    return [new[j] for j in used],[tuple(index[j] for j in face) for face in faces],newuv,report
