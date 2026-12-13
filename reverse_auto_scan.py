"""Read-only candidate recognition: two real NeoS builds → explicit verified route."""
import hashlib,json,math,os,re,sys,zipfile
from collections import defaultdict
from pathlib import Path
import numpy as np
from mathutils import Vector
from mathutils.bvhtree import BVHTree
HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE))
import reverse_engine as core
M=core.load_lib()
core.m=M
ROOT=HERE
sys.path.insert(0,os.environ.get("FF14_XIVPY_ROOT",""))

try:
 from xivpy.model import XIVModel
except ModuleNotFoundError:
 print("FF14_AUTO_STOP: 请在配套软件设置选择含 xivpy 文件夹的 XIV Instant Edit 脚本目录。",file=sys.stderr,flush=True)
 sys.exit(1)
REF=Path(os.environ.get("FF14_NEOS_REF",str(ROOT/"Feet_0.0.npz")))
SHO=re.compile(r"^chara/equipment/(e\d{4})/model/(c0201\1)_sho\.mdl$")
NEO=re.compile(r"(?<![a-z0-9])neo(?:s|m)?(?![a-z0-9])",re.I)
OTHER=re.compile(r"rue|(?:^|\W)urs(?:\W|$)|neol[iy]the|yab|bibo",re.I)
BARE=re.compile(r"平足|无鞋|裸足|flat|bare",re.I)
SOCK=re.compile(r"丝袜|長襪|长袜|裤袜|連褲|连裤|タイツ|stocking|hosiery|pantyhose|tights",re.I)
SHOE=re.compile(r"鞋子|高跟|靴|(^|[\s_])(?:shoe|heels?|boots?)",re.I)
HIDE=re.compile(r"隐藏|隱藏|关闭|關閉|^无|^無|^不穿|without|^no[\s_-]",re.I)
BIBO="/mt_c0201b0001_bibo.mtrl"
def need(ok,s):
 if not ok:raise ValueError(s)
def rawpos(m,i):
 q=m.meshes[i]
 need(q.vertex_buffer_stride==[20,44,0] and q.vertex_count>0,"网格顶点布局未支持")
 b=m.buffers[q.vertex_buffer_offset[0]:q.vertex_buffer_offset[0]+20*q.vertex_count]
 return np.frombuffer(b,dtype=np.uint8).reshape(q.vertex_count,20)[:,:12].view(np.float32).reshape(-1,3).copy()
def partindices(m,i,p):
 q=m.meshes[i];sm=m.submeshes[q.submesh_index+p]
 b=m.header.idx_offset[0]
 return np.frombuffer(m.buffers[b:b+m.header.idx_buffer_size[0]],dtype=np.uint16)[sm.idx_offset:sm.idx_offset+sm.idx_count]
def attributes(m,i,p):
 q=m.meshes[i]; n=m.submeshes[q.submesh_index+p].attribute_idx_mask
 return {v for j,v in enumerate(m.attributes) if n & (1 << j)}
def groups_of(z):
 j=json.loads(z.read("meta.json"))
 gs=j.get("Groups") or core.read_groups(z)
 need(j.get("FileVersion") in (3,4) and gs,"找不到可解析的包内选项")
 j["Groups"]=gs
 if "default_mod.json" in z.namelist():
  extra=json.loads(z.read("default_mod.json"))
  j["DefaultData"]=extra
 need(len({g["Name"] for g in gs})==len(gs),"包内有重名组选项")
 return j
def chosen_route(meta,label,index):
 # Same order as final pack route. The recipe stores low-to-high overrides and locks exact payload hashes.
 gs=sorted(reversed(meta["Groups"]),key=lambda g:g.get("Priority",0),reverse=True)
 picks=[]
 for g in gs:
  setting=index if g["Name"]==label else g.get("DefaultSettings",0)
  if g["Type"]=="Single":
   need(0<=setting<len(g.get("Options",[])),"原包单选组默认值超出范围")
   aa=[g["Options"][setting]]
  elif g["Type"] in ("Multi","Imc"):
   aa=[o for i,o in enumerate(g.get("Options",[])) if setting&(1<<i)]
  else:
   need(not any(o.get("Files") for o in g.get("Options",[])) and not g.get("Containers"),"不支持该包的复杂选项布局")
   aa=[]
  picks.append((g,aa))
 ids={o.get("Id") for _,opts in picks for o in opts if o.get("Id")}
 order=[(g["Name"],o) for g,opts in picks if core.eq(g.get("Condition"),ids) for o in opts if core.eq(o.get("Condition"),ids) and o.get("Files")]
 mapping={k.casefold():M.normalized(v) for k,v in meta.get("DefaultData",{}).get("Files",{}).items()}
 for _,o in reversed(order):mapping.update({k.casefold():M.normalized(v) for k,v in o["Files"].items()})
 return [[g,o["Name"]] for g,o in reversed(order)], mapping
def stylebits(meta,eid,regex):
 attrs=set()
 for g in meta["Groups"]:
  ident=g.get("Identifier",{})
  if g.get("Type")!="Imc" or not isinstance(ident,dict) or ident.get("EquipSlot")!="Feet" or ident.get("PrimaryId")!=eid:continue
  for o in g.get("Options",[]):
   s=o["Name"]; n=o.get("AttributeMask",0)
   if re.search(regex,s) and not HIDE.search(s) and type(n) is int:
    for i in range(10):
     if n==1<<i:attrs.add("atr_sv_"+chr(97+i))
 return attrs
def checkskin(m):
 a=[i for i,q in enumerate(m.meshes) if m.materials[q.material_idx]==BIBO]
 need(len(a)==1,"未唯一确认工程脚皮（Bibo 脚皮网格）")
 p=np.unique(rawpos(m,a[0]),axis=0)
 p=p[(p[:,1]<.105)&(np.abs(p[:,0])>.021)]
 need(len(p)>=150,"脚皮范围不完整")
 sample=p[::max(1,len(p)//800)]
 need(np.any(sample[:,0]<0) and np.any(sample[:,0]>0),"工程脚皮不是双脚")
 return a[0],sample
def distance(tree,p):
 d=np.array([tree.find_nearest(Vector(x))[3] for x in p],dtype=float)
 return float(np.median(d)),float(np.quantile(d,.90))
def model_candidates(z,side):
 meta=groups_of(z); members=M.lookup_members(z)
 selectors=[(g,i,o) for g in meta["Groups"] if g.get("Type")=="Single" for i,o in enumerate(g.get("Options",[]))
            if NEO.search(o.get("Name","")) and not OTHER.search(o.get("Name",""))]
 need(selectors,f"{side} 找不到明确的 NeoS 体型选项，不能确认工程素体")
 found=[]; failures=[]; seen=set(); saw_shoe=False
 for g,i,o in selectors[:16]:
  if side=="B" and BARE.search(o["Name"]):continue
  try:route,files=chosen_route(meta,g["Name"],i)
  except ValueError as e:failures.append(str(e));continue
  for game,entry in files.items():
   q=SHO.fullmatch(game)
   if not q or entry not in members:continue
   saw_shoe=True
   # Multiple body selectors may be materially distinct; retain those, dedupe identical A sources.
   key=(entry,g["Name"],o["Name"]) if side=="B" else entry
   if key in seen:continue
   seen.add(key)
   try:
    contents=core.checked_member(z,members[entry].filename)
    model=XIVModel.from_bytes(contents)
    need(not model.shapes and not model.shape_meshes,"模型带形态数据，需明确取哪个状态")
    idx,pts=checkskin(model);eid=int(q[1][1:])
    common=dict(body="neo",entry=entry,game=game,sha256=hashlib.sha256(contents).hexdigest(),skin=idx)
    if side=="A":
     mid,p90=distance(flat_tree,pts)
     need(mid<.00012 and p90<.0009,f"已选袜源脚型不吻合 NeoS 平足（中位 {mid*1000:.2f} mm）")
     bits=stylebits(meta,eid,SOCK)
     pieces=[]
     for j,v in enumerate(model.meshes):
      if j==idx or not re.search(r"_sho_[a-z0-9]+\.mtrl$",model.materials[v.material_idx],re.I):continue
      matched=[p for p in range(v.submesh_count) if attributes(model,j,p)&bits]
      if matched:pieces.append((j,matched))
     need(pieces,"A 没有可独立确认的脚槽袜网格；丝袜可能在腿槽、已和鞋合并，或缺袜子开关")
     mats=[];sock=[];gap=0.
     for j,parts in pieces:
      pos=rawpos(model,j); foot=[];hide=[]
      for k in parts:
       idxs=np.unique(partindices(model,j,k));p=pos[idxs]
       lows=p[(p[:,1]<=.151066)&(np.abs(p[:,0])>.023)]
       if len(lows)>=24 and p[:,1].min()<.11:
        foot.append(k)
        scores=[flat_tree.find_nearest(Vector(v))[3] for v in lows[::max(1,len(lows)//180)]]
        need(np.median(scores)<.0045 and max(scores)<=.012,"袜体不贴合 NeoS 工程脚型，或识别到成鞋")
        gap=max(gap,max(scores))
       else:
        # A named crotch mask is optional. Never invent this for ordinary long socks.
        attrs=attributes(model,j,k)
        hbits=stylebits(meta,eid,re.compile(r"裆|襠|gusset",re.I))
        if attrs&hbits:hide.append(k)
      name=model.materials[model.meshes[j].material_idx].lstrip("/")
      matches=[k for k in files if k.startswith(game.split("/model/")[0]+"/material/") and k.endswith("/"+name.lower())]
      need(len(matches)==1,"原袜材质缺失或多版本，不能确定："+name)
      if matches[0] not in mats:mats.append(matches[0])
      sock.append(dict(mesh=j,parts=parts,foot_parts=foot,hide_parts=hide,material=mats.index(matches[0])))
     need(any(x["foot_parts"] for x in sock),"识别到袜身但缺少平足脚部")
     # Carry actual original texture options from material-only groups.
     styles={}
     for material in mats:
      variants={}
      for g2 in meta["Groups"]:
       if g2.get("Type")!="Single" or not SOCK.search(g2["Name"]) or not re.search("材质|material|texture|光泽",g2["Name"],re.I):continue
       opts=g2["Options"]
       if any(material in x.get("Files",{}) for x in opts):
        need(not variants,"多个袜子材质组同时改变同一材质，无法安全合并")
        for opt in opts:variants[opt["Name"]]={"source_game":material,"route":[[g2["Name"],opt["Name"]]]}
        # Remove selected default override so a style with no replacement falls back to the base.
        route=[pair for pair in route if pair[0]!=g2["Name"]]
      styles[material]=variants or {"原材质":{"source_game":material,"route":[]}}
     found.append(dict(payload=common|{"route":route,"stockings":sock},styles=styles,
                        label=f'{g["Name"]} / {o["Name"]}：{game}，袜子网格 '+",".join(str(j) for j,_ in pieces)))
    else:
     heel=[x for x in model.attributes if x.startswith("heels_offset")]
     need(len(heel)==1 and re.fullmatch(r"heels_offset=([0-9]+\.[0-9]+|[0-9]+)",heel[0]) and float(heel[0].split("=")[1])>0,
          "没有唯一可读取的 Simple Heels 高跟值")
     need(any(heel[0] in attributes(model,idx,k) for k in range(model.meshes[idx].submesh_count)),"抬高值不在目标脚皮上")
     bits=stylebits(meta,eid,SHOE)
     need(bits,"没有能确认来源的鞋子开关（鞋体未被当作袜子猜）")
     shoes=[j for j,v in enumerate(model.meshes) if j!=idx and v.submesh_count and
            all(attributes(model,j,p)&bits for p in range(v.submesh_count))]
     need(shoes,"目标鞋组无法和袜体分开")
     bnames=[model.materials[model.meshes[j].material_idx].lstrip("/").lower() for j in shoes]
     mats=[{k.split("/")[-2] for k in files if k.startswith(game.split("/model/")[0]+"/material/") and k.endswith("/"+name)} for name in bnames]
     need(mats and all(len(x)==1 for x in mats) and len(set.union(*mats))==1,"目标鞋材质的游戏版本不能唯一确认")
     # Match the actual elevated skin, not a coefficient chosen from the name or display height.
     mid0,_=distance(flat_tree,pts)
     need(mid0>.0015,"目标模型仍是平足")
     first=[]
     def score(k):
      tree=BVHTree.FromPolygons((F+(H-F)*k).tolist(),TR.tolist(),all_triangles=True)
      return (*distance(tree,pts),k)
     for n in range(5,51):first.append(score(n/50.))
     coarse=min(first)[2]
     mid,p90,k=min(score(round(coarse+dx,3)) for dx in (-.015,-.01,-.005,0,.005,.01,.015) if .1<=coarse+dx<=1)
     need(mid<.00016 and p90<.0012,f"找不到相符的 NeoS 高跟脚型参照（中位 {mid*1000:.2f} mm）")
     claimed={k for v in M.base_maps(meta) for k in v}|set(files)
     found.append(dict(payload=common|{"group":g["Name"],"option":o["Name"],"heels_attr":heel[0],"shoes":shoes},
                 k=k,variant=next(iter(mats[0])),stem=q[2],equip=q[1],claimed=sorted(claimed),
                 label=f'{g["Name"]} / {o["Name"]}：{game}，抬高 {heel[0].split("=")[1]}'))
   except (ValueError,KeyError,IndexError,TypeError) as e:
    failures.append(f"{o['Name']} / {Path(game).name}：{e}")
 need(saw_shoe,side+" 未找到独立脚槽模型：丝袜可能在腿槽，或包内没有脚槽资源。")
 need(found,side+" 没有可确认的候选："+ "；".join(failures[:5]))
 need(len(found)<=12,side+" 候选过多，请先缩小可识别的体型选项")
 return found
def plans(A,B):
 out=[]
 for a in A:
  for b in B:
   d=dict(a["payload"]);t=b["payload"];materials=[]
   allnames={tuple(st) for st in a["styles"].values()}
   if len(allnames)!=1:continue
   for styles in a["styles"].values():
    for letter in "xyzuvwtsrqponmlk":
     name=f'mt_{b["stem"]}_sho_{letter}.mtrl'
     path=f'chara/equipment/{b["equip"]}/material/{b["variant"]}/{name}'
     if path not in b["claimed"] and all(x["target_game"]!=path for x in materials):break
    else:raise ValueError("没有可安全分配的目标袜材质路径")
    materials.append(dict(mdl_name="/"+name,target_game=path,variant=b["variant"],styles=styles))
   d["materials"]=materials
   out.append(dict(description="A "+a["label"]+" | B "+b["label"],profile=dict(version=1,label="追加平足袜",
    reference=dict(body="neo",file=str(REF),sha256=core.digest(REF),heel_amount=b["k"],foot_y_max=.151066,max_ref_gap=.012,max_output_move=.12),
    target=t,donor=d)))
 need(out,"袜片材质的多选路线无法合并")
 need(len(out)<=16,"有效组合过多，请先缩小输入包范围")
 return out
try:
 a,b,o=map(Path,sys.argv[sys.argv.index("--")+1:])
 need(REF.is_file() and core.digest(REF)=="82e9ebf394ead54db782a6522710ae687a2cfee46a34a52671c1851050cda8fa","缺少与已验证 NeoS 工程版本匹配的 Feet_0.0.npz；不会把其他体型当作 NeoS。")
 with np.load(REF,allow_pickle=False) as x:F,H,TR=[x[k] for k in ("flat","heel","triangles")]
 flat_tree=BVHTree.FromPolygons(F.tolist(),TR.tolist(),all_triangles=True)
 with zipfile.ZipFile(a) as A,zipfile.ZipFile(b) as B:
  AA=model_candidates(A,"A");BB=model_candidates(B,"B")
 o.write_text(json.dumps({"choices":plans(AA,BB)},ensure_ascii=False),encoding="utf-8")
except Exception as e:
 print("FF14_AUTO_STOP: "+str(e),file=sys.stderr,flush=True)
 sys.exit(1)
