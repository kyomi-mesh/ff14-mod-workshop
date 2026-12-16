"""Read-only auto-pairing. A label is for display, never a body or part certificate."""
import hashlib,itertools,json,math,os,re,sys,zipfile
from collections import defaultdict
from pathlib import Path
import numpy as np

HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE))
import reverse_engine as core
import flat_engine as pack
import foot_reference_families as families
M=core.load_lib()
core.m=M
try:
 import neo_auto_flat_geometry as geo
except (ModuleNotFoundError,RuntimeError) as e:
 print("FF14_AUTO_STOP: 请在配套软件设置选择含 xivpy 文件夹的 XIV Instant Edit 脚本目录："+str(e),file=sys.stderr,flush=True)
 sys.exit(1)
REF=Path(os.environ.get("FF14_NEOS_REF",str(HERE/"Feet_0.0.npz")))
SHO=re.compile(r"^chara/equipment/(e\d{4})/model/(c0201\1)_sho\.mdl$")
def need(ok,s):
 if not ok:raise ValueError(s)

def title(obj,kind,i):
 # Keep the GUI's one-line candidate protocol unambiguous even for multiline labels.
 name=" ".join(str(obj.get("Name") or "").split())[:70].replace("GUI_CHOICE_REQUIRED","")
 return f"{name or kind} [{i+1}]"

def gamekeys(opt):
 return {pack.norm(k) for k in pack.files(opt)}

def routes(meta,side):
 """A single variable controller may override an always-on resource or default."""
 owners=defaultdict(set)
 for key in gamekeys(meta["DefaultData"]):
  if pack.SHOE_PATH.fullmatch(key):owners[key].add(None)
 for gi,g in enumerate(meta["Groups"]):
  for o in g.get("Options",[])+g.get("Containers",[]):
   for key in gamekeys(o):
    if pack.SHOE_PATH.fullmatch(key):owners[key].add(gi)
 need(owners,f"{side} 没找到脚槽 _sho.mdl。只支持独立脚槽，不能使用腿槽或仅含贴图的包。")
 blocked=pack.swapped_shoe_paths(meta)
 for game,ids in owners.items():
  try:
   need(SHO.fullmatch(game),f"未支持的种族脚槽：{game}（目前自动配鞋仅支持 c0201）")
   need(game not in blocked,"同一鞋槽还有资源交换，不能唯一确认模型")
   variables=[]; fixed=[]
   for gi in sorted(i for i in ids if i is not None):
    g=meta["Groups"][gi]
    need(g.get("Type")=="Single" or (side=="A" and g.get("Type")=="Multi"),
         "鞋槽由组合或多选组控制，无法安全追加")
    need(not g.get("Condition") and not g.get("Containers") and
         not any(o.get("Condition") for o in g["Options"]),"多个条件控制这个鞋槽，不能单独确认")
    (fixed if g["Type"]=="Single" and len(g["Options"])==1 else variables).append(gi)
   need(len(variables)<=1,"多个可切换选项组同时改变同一鞋槽，未擅自选择")
   gi=variables[0] if variables else fixed[0] if fixed else None
   group=meta["Groups"][gi] if gi is not None else None
   if group and group["Type"]=="Multi":
    need(len(group["Options"])<=32,"多选袜源的选项过多")
    options=[(oi,1<<oi) for oi,o in enumerate(group["Options"]) if game in gamekeys(o)]
    if fixed or None in ids:options.insert(0,(None,0))
   else:
    options=[(oi,oi) for oi in range(len(group["Options"]))] if group else [(None,None)]
   for oi,setting in options:
    selected={gi:setting} if gi is not None else {}
    pairs,files=core.route(meta,selected)
    if game not in files:continue
    if oi is not None:
     opt=group["Options"][oi]
     # A direct assignment must win; an empty option may instead inherit its base.
     if game in gamekeys(opt):
      assigned={pack.norm(k):pack.norm(v) for k,v in pack.files(opt).items()}
      need(assigned[game]==files[game],"目标模型被其他高优先级组覆盖")
     label=title(group,"组",gi)+" / "+title(opt,"选项",oi)
    else:label="默认资源"
    yield game,gi,oi,selected,pairs,files,label,None
  except (ValueError,IndexError,KeyError,TypeError) as e:
   yield game,None,None,None,None,None,None,str(e)

def identify(model,side):
 need(model.header.lod_count==1 and not any(len(getattr(model,k)) for k in
      ("shapes","shape_meshes","element_ids","terrain_shadow_meshes","terrain_shadow_submeshes","neck_morphs","face_data")),
      "脚槽含多个 LOD、形态键或特殊部件，不能直接拼接")
 lod=model.lods[0]
 need(lod.mesh_idx==0 and lod.mesh_count==len(model.meshes) and not any(getattr(lod,k) for k in
      ("water_mesh_count","shadow_mesh_count","terrain_shadow_mesh_count","vertical_fog_mesh_count","edge_geometry_size")),
      "额外渲染网格不支持自动合并")
 need(len(model.attributes)<=32 and len(set(model.attributes))==len(model.attributes),"脚槽属性重复或超限")
 skins=[i for i,m in enumerate(model.meshes) if not geo.empty_placeholder(model,i) and model.materials[m.material_idx]==geo.SKIN]
 need(len(skins)==1,"未找到唯一的独立 Bibo 脚皮，不能核对工程脚型。请确认不是腿槽、合并网格或缺少脚皮。")
 skin=skins[0]; _,_,p,parts=geo.streams(model,skin)
 p=p[np.unique(np.concatenate([ids for _,ids in parts]))]
 info={"skin":skin}
 offsets=[(i,a) for i,a in enumerate(model.attributes) if a.startswith("heels_offset")]
 need(all(re.fullmatch(r"heels_offset=-?\d+(?:\.\d+)?",a) for _,a in offsets),"Simple Heels 偏移无法读取")
 if side=="A":
  need(not any(float(a.split("=")[1]) for _,a in offsets),"袜源仍绑定了非零高跟偏移，请选平足版")
  sample=np.unique(p[(p[:,1]<.105)&(np.abs(p[:,0])>.021)],axis=0)
  scores=[]
  for foot in (sample[sample[:,0]<0],sample[sample[:,0]>0]):
   need(len(foot)>=100 and np.ptp(foot[:,2])>.08,"脚皮缺少完整的双脚参照，不能只按局部推断")
   scores.append(np.quantile(geo.gaps(flat_tree,foot[::max(1,len(foot)//800)]),[.5,.9]))
  med,p90=np.max(scores,axis=0)
  need(med<.00012 and p90<.0009,f"双脚与 NeoS 平足不匹配（较差侧中位 {med*1000:.2f} mm，P90 {p90*1000:.2f} mm）")
  tree=flat_tree
 else:
  need(len(offsets)==1,"未找到唯一 Simple Heels 高跟偏移")
  j,offset=offsets[0];amount=float(offset.split("=")[1])
  need(0<amount<.4 and any(mask&(1<<j) for mask,_ in parts),"偏移值异常或没有绑定到目标脚皮")
  tree,_,fit=geo.fit(p,F,H,TR)
  need(fit["skin_median_mm"]<.16 and fit["skin_p90_mm"]<1.2,
       f'双脚与 NeoS 高跟不符（中位 {fit["skin_median_mm"]:.2f} mm，P90 {fit["skin_p90_mm"]:.2f} mm）')
  info.update(heels_attr=offset,k=fit["heel_amount"])
 return skin,tree,info

def classify(m,side,skin,tree,meta,game):
 """Derive the role of a mesh from both feet, surface distance and coverage.
 An IMC bit can link extra pieces; its display string cannot establish the role.
 """
 imc=geo.imc_mask(meta,game)
 def bits(mask):
  return frozenset(a for j,a in enumerate(m.attributes) if mask&(1<<j)
                   and re.fullmatch(r"atr_sv_[a-j]",a) and imc&(1<<(ord(a[-1])-97)))
 skinbits=set().union(*(bits(mask) for mask,_ in geo.streams(m,skin)[3]))
 # Only the optional hide switch has language-dependent semantics.
 hidebits=set()
 for g in meta["Groups"]:
  ident=g.get("Identifier")
  if (g.get("Type")=="Imc" and isinstance(ident,dict) and ident.get("PrimaryId")==int(pack.SHOE_PATH.fullmatch(game)[1])
      and ident.get("EquipSlot")=="Feet"):
   for opt in g["Options"]:
    if re.search("裆|襠|gusset",str(opt.get("Name","")),re.I):
     for j in range(10):
      if opt.get("AttributeMask")==1<<j:hidebits.add("atr_sv_"+chr(j+97))
 rows=[]
 for i,md in enumerate(m.meshes):
  if i==skin or geo.empty_placeholder(m,i):continue
  _,_,pos,parts=geo.streams(m,i)
  pts=pos[np.unique(np.concatenate([f for _,f in parts]))]
  lo=pts[(pts[:,1]<=.151066)&(np.abs(pts[:,0])>.021)]
  feet=[];hidden=[];switches=set();types=set()
  for j,(mask,ids) in enumerate(parts):
   keys=bits(mask); switches.update(keys-hidebits)
   q=pos[np.unique(ids)]
   low=q[(q[:,1]<=.151066)&(np.abs(q[:,0])>.021)]
   if len(low):
    feet.append(j)
    if len(low)>=24:
     near=geo.gaps(tree,low[::max(1,len(low)//600)])
     if np.median(near)<.0045 and max(near)<=.012:types.add("sock")
     if np.quantile(near,.9)>.011 and np.quantile(near,.99)>.023:types.add("shoe")
   elif keys&hidebits:hidden.append(j)
  need(not ({"sock","shoe"}<=types),"同一网格混合鞋体与袜子，不能安全拆分")
  need(len(switches)<=1 or len(lo)<24,"同一网格受多个独立开关控制，不能把不同部件合并")
  bit=next(iter(switches)) if len(switches)==1 else None
  mn=float(pts[:,1].min());mx=float(pts[:,1].max())
  role=None
  if len(lo)>=24:
   dist=geo.gaps(tree,lo[::max(1,len(lo)//900)])
   med,p90,p99=np.quantile(dist,[.5,.9,.99])
   if med<.0045 and p90<.007 and max(dist)<=.012 and mn<.11:role="sock"
   elif mn<.055 and mx<.30 and p90>.011 and p99>.023 and p99<.16:role="shoe"
   elif mn<.10:raise ValueError("脚部还有无法区分的网格，可能鞋袜合并或坐标不匹配")
  rows.append(dict(mesh=i,parts=list(range(len(parts))),foot_parts=feet,hide_parts=hidden,role=role,bit=bit,
                   name=m.materials[md.material_idx].lstrip("/").lower(),maxy=mx,lo=lo))
 desired="sock" if side=="A" else "shoe"
 anchors=[r for r in rows if r["role"]==desired]
 need(anchors,"A 未确认可独立分离的贴脚袜体" if side=="A" else "B 未确认可独立分离的高跟鞋体")
 controls={r["bit"] for r in anchors}
 need(len(controls)==1,"同一模型含多个独立鞋／袜开关，无法安全选出一套")
 control=next(iter(controls))
 need(control not in skinbits,"鞋／袜与脚皮共用开关，无法安全分离")
 if control is None:
  need(len(anchors)==1,"多个无独立开关的同类部件，不能任意拼接")
  chosen=anchors
 else:
  chosen=[r for r in rows if r["bit"]==control]
  need(all(r["role"] in (None,desired) for r in chosen),"鞋体与袜体共用一个开关，无法安全分离")
 support=np.vstack([r["lo"] for r in anchors])
 need(min(np.count_nonzero(support[:,0]<0),np.count_nonzero(support[:,0]>0))>=24
      and np.ptp(support[:,2])>.07,"鞋／袜没有足够的双脚覆盖，不能猜测附件用途")
 if side=="A":
  need(max(r["maxy"] for r in chosen)>.18,"缺少可独立确认的袜身，不能把脚皮当作袜子")
  for r in chosen:
   if len(r["lo"]):need(max(geo.gaps(tree,r["lo"]))<=.012,"袜体超出安全贴合范围，疑似合并了鞋体")
 else:
  need(all(r["maxy"]<.30 for r in chosen),"鞋与高筒袜部件无法安全分离")
 return chosen

def source_styles(z,meta,selected,files,mats,game,entry,members):
 # Follow actual material/texture references; do not rely on the author naming the
 # group "丝袜材质". Resolve complete routes so no-replacement styles inherit correctly.
 wanted=set(mats)
 for mp in M.base_maps(meta):
  for path,member in mp.items():
   if pack.norm(path) not in mats:continue
   rec=members.get(pack.norm(member))
   need(rec is not None and rec.file_size<=65535,"缺少 A 的袜子材质，或文件大小无效："+path)
   for _,p,flags in M.material_textures(z.read(rec)):
    wanted.add(pack.norm(M.tex_request(p,flags)))
 for c in pack.containers(meta):
  need(not any(pack.norm(p) in wanted for p in c.get("FileSwaps",{})),"原袜材质或贴图使用了资源交换，无法保证外观")
 styles={}
 for gi,g in enumerate(meta["Groups"]):
  if gi in selected:continue
  if not any(gamekeys(o)&wanted for o in g.get("Options",[])):continue
  need(g.get("Type")=="Single" and not g.get("Condition") and
       not any(o.get("Condition") or game in gamekeys(o) for o in g["Options"]),
       "袜子材质有条件、多选或同时切换模型，无法独立保留全部外观")
  default=g.get("DefaultSettings",0)
  styles[gi]=[default]+[i for i in range(len(g["Options"])) if i!=default]
 need(math.prod(map(len,styles.values()))<=16,"袜子材质／贴图组合超过 16 种，先缩小选择范围")
 result={path:{} for path in mats}
 for combo in itertools.product(*styles.values()):
  changes=dict(zip(styles,combo))
  route,actual=core.route(meta,selected|changes)
  need(actual.get(game)==entry,"原袜外观选项改变了脚槽模型")
  label=" / ".join(title(meta["Groups"][gi]["Options"][oi],"外观",oi) for gi,oi in changes.items()) or "原材质"
  for mat in mats:
   need(mat in actual,"袜子外观缺少该材质："+mat)
   result[mat][label]={"source_game":mat,"full_route":route}
 return result

def model_candidates(z,side):
 meta,split,_=core.package(z);members=M.lookup_members(z)
 found=[]; failures=[]; cache={}
 claimed={pack.norm(k) for v in M.base_maps(meta) for k in v}
 for game,gi,oi,selected,pairs,files,label,error in routes(meta,side):
  if error:
   failures.append(error);continue
  try:
   entry=files[game]
   need(entry in members,"缺少实际脚槽模型："+entry)
   q=SHO.fullmatch(game)
   key=(game,entry)
   if key not in cache:
    contents=core.checked_member(z,members[entry].filename)
    model=geo.XIVModel.from_bytes(contents)
    idx,tree,info=identify(model,side)
    chosen=classify(model,side,idx,tree,meta,game)
    for r in chosen:
     del r["lo"]
    cache[key]=(hashlib.sha256(contents).hexdigest(),info,chosen)
   sha,info,chosen=cache[key]
   common=dict(body="neo",entry=entry,game=game,sha256=sha,skin=info["skin"])
   mats=[]; pieces=[]
   for r in chosen:
    name=r["name"]
    need(re.fullmatch(r"mt_[a-z0-9_]+_sho_[a-z0-9_]+\.mtrl",name),"未识别的脚槽材质："+name)
    matches=[k for k in files if k.startswith(game.split("/model/")[0]+"/material/") and k.endswith("/"+name)]
    need(len(matches)==1,"袜子／鞋材质缺失或有多个版本，不能确定："+name+"。若依赖前置包，请先补齐对应资源。")
    need(files[matches[0]] in members,"缺少引用的材质文件："+matches[0])
    if matches[0] not in mats:mats.append(matches[0])
    pieces.append({k:r[k] for k in ("mesh","parts","foot_parts","hide_parts")}|{"material":mats.index(matches[0])})
   if side=="A":
    styles=source_styles(z,meta,selected,files,mats,game,entry,members)
    found.append(dict(payload=common|{"route":pairs,"stockings":pieces},styles=styles,
                      label=label+"：%s，袜网格 "%q[1]+",".join(str(r["mesh"]) for r in pieces)))
   else:
    variants={p.split("/")[-2] for p in mats}
    need(len(variants)==1,"目标鞋材质的版本不能唯一确认")
    group=meta["Groups"][gi] if gi is not None else None
    found.append(dict(payload=common|{"group":group.get("Name","") if group else "",
                      "option":group["Options"][oi].get("Name","") if group else "默认资源",
                      "group_index":gi,"option_index":oi,"heels_attr":info["heels_attr"],"shoes":[r["mesh"] for r in pieces]},
                      k=info["k"],variant=next(iter(variants)),stem=q[2],equip=q[1],claimed=claimed,
                      label=label+"："+q[1]+"，抬高 "+info["heels_attr"].split("=")[1]))
  except (ValueError,KeyError,IndexError,TypeError) as e:
   failures.append(f"{label} / {Path(game).name}：{e}")
 need(found,side+" 没有可确认的候选："+ "；".join(failures[:5]))
 need(len(found)<=64,side+" 有超过 64 个有效选项，请先缩小输入范围")
 return found

def plans(A,B):
 need(len(A)*len(B)<=512,"有效组合超过 512 种，请先缩小输入范围")
 out=[]; fingerprint=core.digest(REF)
 for a,b in itertools.product(A,B):
  d=dict(a["payload"]);materials=[]
  for styles in a["styles"].values():
   for letter in "xyzuvwtsrqponmlkjihgfedcba":
    name=f'mt_{b["stem"]}_sho_{letter}.mtrl'
    path=f'chara/equipment/{b["equip"]}/material/{b["variant"]}/{name}'
    if path not in b["claimed"] and all(x["target_game"]!=path for x in materials):break
   else:raise ValueError("没有可安全分配的目标袜材质路径")
   materials.append(dict(mdl_name="/"+name,target_game=path,variant=b["variant"],styles=styles))
  d["materials"]=materials
  out.append(dict(description="A "+a["label"]+" | B "+b["label"],profile=dict(version=1,label="追加平足袜",
    reference=dict(body="neo",file=str(REF),sha256=fingerprint,heel_amount=b["k"],foot_y_max=.151066,max_ref_gap=.012,max_output_move=.12),
    target=b["payload"],donor=d)))
 return out
try:
 a,b,o=map(Path,sys.argv[sys.argv.index("--")+1:])
 F,H,TR=families.read(REF,"NeoS")
 flat_tree=geo.tree(F,TR)
 with zipfile.ZipFile(a) as A,zipfile.ZipFile(b) as B:
  AA=model_candidates(A,"A");BB=model_candidates(B,"B")
 o.write_text(json.dumps({"choices":plans(AA,BB)},ensure_ascii=False),encoding="utf-8")
except Exception as e:
 print("FF14_AUTO_STOP: "+str(e),file=sys.stderr,flush=True)
 sys.exit(1)
