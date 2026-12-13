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
 original=json.loads(bz.read("meta.json")); src=json.loads(sz.read("meta.json"))
 groups=original["Groups"]
 need(len(groups)==len({g["Name"] for g in groups}),"Target group names are not unique.")
 need(not any(g["Name"] in {label,shoe,style,gusset} or g["Name"].startswith(label+"内部：") for g in groups)
      and not any(n.startswith(m.PACKAGE_PREFIX+"/") for n in bm),"This prepared addition is already present.")
 target=m.option_named({"Name":"target","Options":groups},T["group"])
 bodyopt=m.option_named(target,T["option"])
 need(target["Type"]=="Single","Target family selector must be single choice.")
 selected=target["Options"].index(bodyopt)
 origresolve=core.resolve(original,{T["group"]:selected})
 need(origresolve.get(game)==safe(T["entry"]),"Selected target body route doesn't point to certified high-heel MDL.")
 donor_game=safe(D["game"])
 srcgroups=src.get("Groups",[]) or core.read_groups(sz)
 srcdefault=src.get("DefaultData",{}).get("Files",{}).copy()
 if "default_mod.json" in sm:
  srcdefault.update(json.loads(sz.read(sm["default_mod.json"])).get("Files",{}))
 def donor_files(select):
  result=srcdefault.copy()
  for pair in select:
   need(isinstance(pair,list) and len(pair)==2,"A donor route selector needs [group, option].")
   g,n=pair
   x=m.option_named({"Name":"donor","Options":srcgroups},g)
   result.update(m.option_named(x,n).get("Files",{}))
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
   mp=donor_files(D["route"]+which.get("route",[]))
   upstream=safe(which["source_game"])
   source_texture_member=sm[safe(mp[upstream])]
   refs={m.tex_request(r,flags) for _,r,flags in m.material_textures(sz.read(source_texture_member))}
   absent={r for r in refs if r not in mp}
   permitted={safe(r) for r in which.get("native_textures",[])}
   need(absent<=permitted,"Missing donor texture route (not an explicitly confirmed game-native texture): "
        +", ".join(sorted(absent-permitted)))
   need(not permitted&existing,"Target overrides a required game-native texture; this profile cannot preserve it.")
   m.Assets.add_material(mat,sz,sm,mp,upstream,safe(rec["target_game"]),
                         f"mode{sidx}_{n}",values)
  stock.append(m.make_option(token,style,labelx,values))
 meta=copy.deepcopy(original)
 neo=meta["Groups"][groups.index(target)]["Options"][selected]
 neo.setdefault("Id",str(uuid.uuid5(token,"verified-body")))
 need(bool(neo.get("Id")) and sum(o.get("Id")==neo["Id"] for g in meta["Groups"] for o in g["Options"])==1,
      "Ambiguous existing target-body choice ID.")
 meta["Identifier"]=str(token);meta["Name"]=str(meta.get("Name","MOD"))+"｜"+label
 meta["LastWrite"]=datetime.now(UTC).isoformat().replace("+00:00","Z")
 if "Layout" not in meta.setdefault("RequiredFeatures",[]):meta["RequiredFeatures"].append("Layout")
 def both(*ops):return {"Type":"And","Conditions":[m.setting(o) for o in ops]}
 main=m.make_option(token,label,label)
 flat=m.make_option(token,shoe,"不穿鞋",{game:m.model_asset("flat")})
 heel=m.make_option(token,shoe,"穿鞋",{game:m.model_asset("heel")})
 hide=m.make_option(token,gusset,"隐藏")
 P=max(g.get("Priority",0) for g in groups)+1
 meta["Groups"].extend([
  m.make_group(token,label,"Multi",P,[main],Condition=m.setting(neo)),
  m.make_group(token,shoe,"Single",P+1,[flat,heel],0,Condition=both(neo,main)),
  m.make_group(token,style,"Single",P+2,stock,0,Condition=both(neo,main)),
 ])
 variants=["flat","heel"]
 has_hide=any(x.get("hide_parts") for x in D["stockings"])
 if has_hide:
  meta["Groups"].append(m.make_group(token,gusset,"Multi",P+3,[hide],Condition=both(neo,main)))
  for opt,t in ((flat,"flat"),(heel,"heel")):
   key=label+"内部："+t
   variant=t+"_hidden"; variants.append(variant)
   child=m.make_option(token,key,"生效",{game:m.model_asset(variant)})
   meta["Groups"].append(m.make_group(token,key,"Single",P+4,[child],Layout=["Hide"],Condition=both(neo,main,opt,hide)))
 for i,sh,hs,st in itertools.product(range(len(target["Options"])),range(2),range(2 if has_hide else 1),range(len(styles))):
  choices={T["group"]:i}
  base=core.resolve(original,choices)
  need(base==core.resolve(meta,choices|{label:0,shoe:sh,style:st,gusset:hs}),"Base option route changed.")
  actual=core.resolve(meta,choices|{label:1,shoe:sh,style:st,gusset:hs})
  if i!=selected:
   need(actual==base,"Profile unexpectedly modifies a different body option.")
   continue
  expected=("heel" if sh else "flat")+("_hidden" if hs else "")
  need(actual.get(game)==m.model_asset(expected) and all(actual.get(k)==v for k,v in base.items() if k!=game),
       "Addition route or original non-shoe mapping changed.")
  for key in seen:
   need(actual.get(key) in mat.materials,"Relocated hosiery material missing.")
   for _,p,f in m.material_textures(mat.materials[actual[key]]):
    tex=m.tex_request(p,f); need(tex in mat.native or actual.get(tex) in mat.textures,"Relocated TEX missing.")
 models={m.model_asset(n):work/(n+".mdl") for n in variants}
 adds=set(mat.materials)|set(mat.textures)|set(models)
 need(not adds&bm.keys() and all(safe(v) in bm.keys()|adds for mp in m.base_maps(meta) for v in mp.values()),
      "Profile output collides or refers to absent ZIP asset.")
 (work/"route.json").write_text(json.dumps(C,ensure_ascii=False),encoding="utf-8")
 worker=core.TOOLS/"reverse_profile_geometry.py"
 args=[str(core.BLENDER),"-b","--factory-startup","--python-exit-code","1","--python",str(worker),"--",str(work)]
 z=subprocess.run(args,cwd=core.BLENDER.parent,capture_output=True,timeout=180,
                  creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0))
 logs=(z.stdout+z.stderr).decode("utf-8",errors="replace")
 need(z.returncode==0,"Explicit profile geometry stopped:\n"+logs[-3200:]); print(logs,flush=True)
 need(all(p.is_file() and p.stat().st_size>10000 for p in models.values()),"Profile geometry output missing.")
 return meta,models,mat
