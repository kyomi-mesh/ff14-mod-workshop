"""Explicit calibrated profile for non-default donor/target hosiery matching."""
import copy,hashlib,itertools,json,re,struct,subprocess,uuid
from datetime import UTC,datetime
from pathlib import Path


def need(p,s):
 if not p:raise ValueError(s)
def safe(p):
 need(isinstance(p,str) and all(i not in ("",".","..") and ":" not in i for i in p.replace("\\","/").split("/")),
      "Unsafe or missing profile path.")
 return p.replace("\\","/").lower()
def read_profile(path,body):
 C=json.loads(path.read_text(encoding="utf-8-sig"))
 need(C.get("version")==1,"Unsupported reverse profile version.")
 for label in ("donor","target","reference"):
  h=C[label]
  need(h.get("body")==body,f"Mixed or missing verified family at {label}; expected {body}.")
  need(re.fullmatch(r"[a-f0-9]{64}",h.get("sha256","")),f"Missing calibrated SHA-256 at {label}.")
 V=C["reference"]
 if body=="rue":
  known_neo={"82e9ebf394ead54db782a6522710ae687a2cfee46a34a52671c1851050cda8fa","f8402db444f8dc02c82b50a94259aea657f4609887bb1cbf0b39e66c1ffe947e","9580f42814ebe8a8f8f9b91dcfce4760b3fba35dad0acb6646fe6b89d3a1b417","ba7d15caa0f4b00d90e7b87ec1afa6f13810223280378b4b43785b23eb0e9607","c835cf560752db8cefd22a4d06f77bf669abfe27e534707bbd347dec86e6b5d6"}
  need(all(C[x]["sha256"] not in known_neo for x in ("donor","target","reference")),"Known Neo geometry/reference cannot be relabeled as Rue.")
 V["file"]=str((path.resolve(strict=True).parent/V["file"]).resolve(strict=True))
 need(Path(V["file"]).is_file(),"Missing paired same-family foot reference.")
 return C

def texture_ok(archive,entry):
 with archive.open(entry) as f:h=f.read(80)
 need(len(h)==80,f"Truncated donor TEX: {entry.filename}")
 a,b,w,hgt,d,n,k=struct.unpack_from("<IIHHHBB",h)
 need(a&0x3c00000==0x800000 and d==1 and k==0 and w and hgt and 1<=n<=13,
      "Expected an ordinary 2D donor texture.")
 need(b in (0x1450,0x6432,0x6230),f"Untested donor TEX format {b:#x}; no automatic recoding.")
 offsets=struct.unpack_from("<13I",h,28)
 pos=80
 for i in range(n):
  need(offsets[i]==pos,f"Donor TEX mip offset mismatch: {entry.filename}")
  wi,hi=max(1,w>>i),max(1,hgt>>i)
  pos += 4*wi*hi if b==0x1450 else 16*((wi+3)//4)*((hi+3)//4)
 need(pos==entry.file_size,f"Donor TEX pixel byte count mismatch: {entry.filename}")
 return f"{w}x{hgt}, {n} mip, {b:#x}"
def addon(bz,sz,work,C,core):
 m=core.m; m.validate_tex=texture_ok; D,T= C["donor"],C["target"]
 bm,sm=m.lookup_members(bz),m.lookup_members(sz)
 game=safe(T["game"])
 parsed=re.fullmatch(r"chara/equipment/(e\d{4})/model/(c\d{4}\1)_sho\.mdl",game)
 need(parsed is not None,"Explicit profile expects an equipment shoe-slot game path.")
 equip,stem=parsed.groups()
 m.EQUIPMENT="chara/equipment/"+equip; m.PACKAGE_PREFIX="hosiery_profile_addon"
 label=C.get("label","追加袜子"); need(isinstance(label,str) and 1<=len(label)<=20,"Invalid addition name.")
 shoe=label+"鞋子"; style=label+"材质"; gusset="隐藏"+label+"选定部件"
 original,split,_=core.package(bz,"B"); src,_,_=core.package(sz,"A")
 groups=original["Groups"]
 need(not any(g.get("Name","") in {label,shoe,style,gusset} or g.get("Name","").startswith(label+"内部：") for g in groups)
      and not any(n.startswith(m.PACKAGE_PREFIX+"/") for n in bm),"B 已有同一项追加，请改用未经配鞋的原包。")
 if "group_index" in T:
  gi,selected=T["group_index"],T["option_index"]
  need((gi is None and selected is None) or (type(gi) is int and 0<=gi<len(groups)
       and type(selected) is int and 0<=selected<len(groups[gi]["Options"])),"目标选项编号已失效")
 else:
  # Original hand-written profiles used unique string selectors.
  target=m.option_named({"Name":"target","Options":groups},T["group"])
  gi=groups.index(target)
  selected=target["Options"].index(m.option_named(target,T["option"]))
 target=groups[gi] if gi is not None else None
 need(target is None or target["Type"]=="Single","目标鞋槽必须为独立的单选项或唯一默认模型")
 if target is None:
  need(not any(game in {safe(k) for k in mp} for mp in m.base_maps(original)[1:]),"目标默认鞋槽另有选项覆盖")
 origresolve=core.resolve(original,{} if gi is None else {gi:selected})
 need(origresolve.get(game)==safe(T["entry"]),"B 所选路线与已验证高跟模型不符")
 donor_game=safe(D["game"])
 srcgroups=src["Groups"]
 def mapped(x):return {safe(k):safe(v) for k,v in x.get("Files",{}).items()}
 def donor_files(select):
  result=mapped(src["DefaultData"])
  for pair in select:
   need(isinstance(pair,list) and len(pair)==2,"A 的选项路径格式异常")
   g,n=pair
   if type(g) is int and type(n) is int:
    need(0<=g<len(srcgroups) and 0<=n<len(srcgroups[g]["Options"]),"A 的选项编号已失效")
    opt=srcgroups[g]["Options"][n]
   else:
    x=m.option_named({"Name":"donor","Options":srcgroups},g)
    opt=m.option_named(x,n)
   result.update(mapped(opt))
  return result
 route=donor_files(D["route"])
 need(safe(route[donor_game])==safe(D["entry"]),"Selected donor body route doesn't point to certified hosiery MDL.")
 for z,ix,cfg,name in ((bz,bm,T,"target"),(sz,sm,D,"donor")):
  f=core.checked_member(z,ix[safe(cfg["entry"])].filename)
  need(hashlib.sha256(f).hexdigest()==cfg["sha256"],f"{name}: MDL does not match verified calibration.")
  (work/(name+".mdl")).write_bytes(f)
 existing={safe(k) for mp in m.base_maps(original) for k in mp}
 need(all(safe(v) in bm for mp in m.base_maps(original) for v in mp.values()),"Target already contains missing routes.")
 mat=m.Assets(existing)
 token=uuid.uuid4(); stock=[]
 old_mats=D["materials"]; need(isinstance(old_mats,list) and old_mats,"No hosiery material relocation declared.")
 styles=tuple(old_mats[0]["styles"])
 need(1 <= len(styles) <= 16 and all(isinstance(n,str) and n for n in styles),"Declare one or more named donor material modes.")
 seen=set()
 for rec in old_mats:
  name=rec["mdl_name"]; key=safe(rec["target_game"])
  need(isinstance(name,str) and name.startswith(f"/mt_{stem}_sho_") and
       key==f"{m.EQUIPMENT}/material/{rec['variant']}/{name[1:]}" and name.endswith(".mtrl"),
       "Material must use a declared target equipment/variant and matching MDL slot.")
  need(key not in existing and key not in seen,"Target private material collides with an existing or another plan.")
  seen.add(key)
  need(set(rec["styles"])==set(styles),"All relocated material slots must list the same named material modes.")
 for sidx,labelx in enumerate(styles):
  values={}
  for n,rec in enumerate(old_mats):
   which=rec["styles"][labelx]
   mp=donor_files(which.get("full_route",D["route"]+which.get("route",[])))
   need(mp.get(donor_game)==safe(D["entry"]),"A 的贴图选项同时切换了袜体模型，已停止")
   upstream=safe(which["source_game"])
   need(upstream in mp and safe(mp[upstream]) in sm,"A 缺少袜子材质文件，请检查前置包："+upstream)
   source_texture_member=sm[safe(mp[upstream])]
   need(source_texture_member.file_size<=65535,"袜子材质文件大小异常")
   refs={safe(m.tex_request(r,flags)) for _,r,flags in m.material_textures(sz.read(source_texture_member))}
   absent={r for r in refs if r not in mp}
   permitted={safe(r) for r in which.get("native_textures",[])}
   need(absent<=permitted,"A 缺少袜子贴图，可能需要前置包；不能凭空补全或当作游戏原贴图："
        +", ".join(sorted(absent-permitted)))
   need(not permitted&existing,"Target overrides a required game-native texture; this profile cannot preserve it.")
   m.Assets.add_material(mat,sz,sm,mp,upstream,safe(rec["target_game"]),
                         f"mode{sidx}_{n}",values)
  stock.append(m.make_option(token,style,labelx,values))
 meta=copy.deepcopy(original)
 if not split or "Identifier" in meta:meta["Identifier"]=str(token)
 meta["Name"]=str(meta.get("Name","MOD"))+"｜"+label
 if not split or "LastWrite" in meta:meta["LastWrite"]=datetime.now(UTC).isoformat().replace("+00:00","Z")
 P=max([g.get("Priority",0) for g in groups]+[0])+1
 has_hide=any(x.get("hide_parts") for x in D["stockings"])
 variants=["flat","heel"]+(["flat_hidden","heel_hidden"] if has_hide else [])
 def variant(sh,hs):return ("heel" if sh else "flat")+("_hidden" if hs else "")
 def confirm(actual,base,expected):
  need(actual.get(game)==m.model_asset(expected) and all(actual.get(k)==v for k,v in base.items() if k!=game),
       "新选项改变了鞋槽之外的原资源，未出包")
  for key in seen:
   need(actual.get(key) in mat.materials,"新选项缺失袜子材质")
   for _,p,f in m.material_textures(mat.materials[actual[key]]):
    tex=safe(m.tex_request(p,f)); need(tex in mat.native or actual.get(tex) in mat.textures,"新材质缺失贴图")
 def combinations():return itertools.product(range(2),range(2 if has_hide else 1),range(len(styles)))
 if split or meta.get("FileVersion")==3:
  # Split packages do not support v4 Layout/Setting conditions. Append self-contained
  # alternatives to exactly the chosen Single group. Leave every original option intact.
  if target is None:
   gi=len(groups)
   group={"Name":label,"Type":"Single","Priority":P,"DefaultSettings":0,"Options":[{"Name":"原版","Files":{}}]}
   meta["Groups"].append(group)
   template=group["Options"][0]
  else:
   group=meta["Groups"][gi]
   template=target["Options"][selected]
   need(not group.get("Condition") and not template.get("Condition") and not group.get("Containers"),
        "分文件 B 的鞋槽有条件或组合控制，不能安全追加")
  need(len(group["Options"])+2*(2 if has_hide else 1)*len(styles)<=32,"B 单选组容量不足以安全保留全部材质组合")
  for sh,hs,st in combinations():
   extra=copy.deepcopy(template)
   title=" · ".join(x for x in (template.get("Name","") if target else "",label,"穿鞋" if sh else "不穿鞋",
        styles[st] if len(styles)>1 else "","隐藏裆部" if hs else "") if x)
   need(not any(o.get("Name")==title for o in group["Options"]),"新增选项重名，已停止")
   extra["Name"]=title
   if "Id" in extra:extra["Id"]=str(uuid.uuid5(token,title))
   paths={k:v for k,v in template.get("Files",{}).items() if safe(k)!=game}
   paths.update(stock[st]["Files"]);paths[game]=m.model_asset(variant(sh,hs)).replace("/",chr(92))
   extra["Files"]=paths;group["Options"].append(extra)
   confirm(core.resolve(meta,{gi:len(group["Options"])-1}),origresolve,variant(sh,hs))
  for i in range(len(target["Options"]) if target else 1):
   need(core.resolve(meta,{gi:i})==core.resolve(original,{gi:i}),"B 原选项发生了变化")
 else:
  gates=[]
  if target is not None:
   neo=meta["Groups"][gi]["Options"][selected]
   neo.setdefault("Id",str(uuid.uuid5(token,"verified-body")))
   need(bool(neo.get("Id")) and sum(o.get("Id")==neo["Id"] for g in meta["Groups"] for o in g.get("Options",[]))==1,
        "B 的选项标识重复，无法安全绑定")
   gates.append(neo)
  if "Layout" not in meta.setdefault("RequiredFeatures",[]):meta["RequiredFeatures"].append("Layout")
  def gate(*extra):
   tests=[m.setting(obj) for obj in gates+list(extra)]
   if not tests:return {}
   return {"Condition":tests[0] if len(tests)==1 else {"Type":"And","Conditions":tests}}
  main=m.make_option(token,label,label)
  flat=m.make_option(token,shoe,"不穿鞋",{game:m.model_asset("flat")})
  heel=m.make_option(token,shoe,"穿鞋",{game:m.model_asset("heel")})
  hide=m.make_option(token,gusset,"隐藏")
  meta["Groups"].extend([
   m.make_group(token,label,"Multi",P,[main],**gate()),
   m.make_group(token,shoe,"Single",P+1,[flat,heel],0,**gate(main)),
   m.make_group(token,style,"Single",P+2,stock,0,**gate(main)),
  ])
  if has_hide:
   meta["Groups"].append(m.make_group(token,gusset,"Multi",P+3,[hide],**gate(main)))
   for opt,t in ((flat,"flat"),(heel,"heel")):
    key=label+"内部："+t
    child=m.make_option(token,key,"生效",{game:m.model_asset(t+"_hidden")})
    meta["Groups"].append(m.make_group(token,key,"Single",P+4,[child],Layout=["Hide"],**gate(main,opt,hide)))
  for i in (range(len(target["Options"])) if target else [None]):
   choices={gi:i} if target else {}
   base=core.resolve(original,choices)
   for sh,hs,st in combinations():
    need(base==core.resolve(meta,choices|{label:0,shoe:sh,style:st,gusset:hs}),"B 原选项发生了变化")
    actual=core.resolve(meta,choices|{label:1,shoe:sh,style:st,gusset:hs})
    if i!=selected:need(actual==base,"追加项影响了其他体型")
    else:confirm(actual,base,variant(sh,hs))
 models={m.model_asset(n):work/(n+".mdl") for n in variants}
 adds=set(mat.materials)|set(mat.textures)|set(models)
 need(not adds&bm.keys() and all(safe(v) in bm.keys()|adds for mp in m.base_maps(meta) for v in mp.values()),
      "Profile output collides or refers to absent ZIP asset.")
 (work/"route.json").write_text(json.dumps(C,ensure_ascii=False),encoding="utf-8")
 worker=core.TOOLS/"reverse_profile_geometry.py"
 args=[str(core.BLENDER),"-b","--factory-startup","--disable-autoexec","--python-exit-code","1","--python",str(worker),"--",str(work)]
 z=subprocess.run(args,cwd=core.BLENDER.parent,capture_output=True,timeout=180,
                  creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0))
 logs=(z.stdout+z.stderr).decode("utf-8",errors="replace")
 if z.returncode:
  reasons=[line.split("ValueError: ",1)[1] for line in logs.splitlines()
           if "ValueError: " in line and "MDL_JSON=" in line]
  raise ValueError(reasons[-1] if reasons else "几何处理未完成：\\n"+logs[-3200:])
 print(logs,flush=True)
 need(all(p.is_file() and p.stat().st_size>10000 for p in models.values()),"Profile geometry output missing.")
 return meta,models,mat
