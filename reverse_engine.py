"""Yoi NeoM : append accepted Hailey016 flat/heel tights while retaining existing routes.

CLI: reverse_engine.py SOURCE.pmp OUTPUT.pmp [--donor ACCEPTED_DONOR.pmp]
"""
import argparse
import copy
import hashlib
import itertools
import json
import os
import subprocess
import sys
import tempfile
import uuid
from datetime import UTC,datetime
from pathlib import Path
from zipfile import ZIP_DEFLATED,ZIP_STORED,ZipFile
import importlib.util
import flat_engine as pack

R=Path(__file__).resolve().parent
TOOLS=Path(__file__).resolve().parent
DEFAULT_DONOR=None
BLENDER = Path(os.environ.get("FF14_BLENDER", "blender.exe"))
TARGET_MEMBER="new group/chara/equipment/e0244/model/c0201e0244_sho.mdl"
DONOR_MEMBER="new group/chara/equipment/e0708/model/c0201e0708_sho.mdl"
DONOR_SHA="ba7d15caa0f4b00d90e7b87ec1afa6f13810223280378b4b43785b23eb0e9607"
def check(a,b):
 if not a:raise ValueError(b)
def digest(p):
 with p.open("rb") as f:return hashlib.file_digest(f,"sha256").hexdigest()
def checked_member(z, p):
 q=z.getinfo(p)
 check(10000<q.file_size<100*1024*1024, "Unexpected geometry data size.")
 return z.read(q)
def load_lib():
 p=importlib.util.spec_from_file_location("pack_helpers",R/"pack_helpers.py")
 m=importlib.util.module_from_spec(p)
 sys.modules[p.name]=m
 p.loader.exec_module(m)
 m.EQUIPMENT="chara/equipment/e0244"
 m.PACKAGE_PREFIX="yoi_neos_tights"
 m.shoe_material=lambda variant, letter: f"{m.EQUIPMENT}/material/{variant}/mt_c0201e0244_sho_{letter}.mtrl"
 return m
m=None
def build_geometry(work):
 check(BLENDER.is_file(),"Cannot find the local Blender used in the accepted workflow.")
 loc=TOOLS/"reverse_geometry.py"
 check(loc.is_file(),"Missing reverse_geometry.py.")
 p=subprocess.run([str(BLENDER),"-b","--factory-startup","--python-exit-code","1","--python",str(loc),"--",str(work)],
                  cwd=str(BLENDER.parent),capture_output=True,timeout=180,creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0))
 logs=(p.stdout+p.stderr).decode("utf-8",errors="replace")
 check(p.returncode==0,"Blender reverse stage rejected this input:\n"+logs[-3600:])
 print(logs,flush=True)
model="chara/equipment/e0244/model/c0201e0244_sho.mdl"
stockmat="chara/equipment/e0708/material/v0002/mt_c0201e0708_sho_b.mtrl"
xmat="chara/equipment/e0244/material/v0001/mt_c0201e0244_sho_x.mtrl"
name="连裤袜"; shoe="连裤袜鞋子"; gusset="隐藏连裤袜裆部"; style="连裤袜材质"
Z=ZipFile
def read_groups(z):return [json.loads(z.read(n)) for n in z.namelist() if n.startswith("group_") and n.endswith(".json")]
def opt(g,n):return next(a for a in g["Options"] if a["Name"]==n)
def eq(cond,sel):
 if cond is None:return True
 if cond["Type"]=="And":return all(eq(c,sel) for c in cond["Conditions"])
 check(cond["Type"]=="Setting","原包用了暂不支持的条件类型："+str(cond.get("Type")))
 return cond["Setting"] in sel

def package(z):
 """Unify the two layouts in memory only. Never write v4 conditions to v3."""
 ix=pack.index(z)
 meta,split_keys=pack.manifest_files(z,ix)
 split="Groups" not in pack.json_bytes(z.read(ix["meta.json"]))
 check(not (not split and "default_mod.json" in ix),"同一包同时含有内嵌及分离选项，无法判定以哪一份为准")
 check(all(isinstance(g,dict) and isinstance(g.get("Options",[]),list)
           and isinstance(g.get("Containers",[]),list) for g in meta["Groups"]),"选项清单结构不完整")
 for c in pack.containers(meta):
  paths=[pack.norm(k) for k in pack.files(c)]
  check(len(paths)==len(set(paths)),"同一选项存在重复资源映射（大小写或斜杠不同）")
 return meta,split,split_keys

def route(meta,choices):
 """Return low-to-high *indices*, never labels: labels can be duplicated or empty."""
 selected=[]
 for gi,g in sorted(enumerate(meta["Groups"]),key=lambda item:(item[1].get("Priority",0),item[0]),reverse=True):
  opts=g.get("Options",[])
  value=choices.get(gi,choices.get(g.get("Name"),g.get("DefaultSettings",0)))
  check(type(value) is int and value>=0,"选项值无效")
  if g.get("Type")=="Single":
   check(value<len(opts),"原包单选组的默认编号超出范围")
   hits=[value]
  elif g.get("Type") in ("Multi","Imc"):
   hits=[i for i in range(len(opts)) if value & (1<<i)]
   if g.get("Type")=="Multi":
    hits.sort(key=lambda i:opts[i].get("Priority",0),reverse=True)
  else:
   check(not any(pack.files(o) for o in opts+g.get("Containers",[])),"暂不支持该组合式资源布局")
   hits=[]
  selected.extend((gi,i) for i in hits)
 ids={meta["Groups"][gi]["Options"][i].get("Id") for gi,i in selected}-{None,""}
 pairs=[]; out={pack.norm(k):pack.norm(v) for k,v in pack.files(meta.get("DefaultData",{})).items()}
 for gi,i in reversed(selected):
  g=meta["Groups"][gi];o=g["Options"][i]
  if eq(g.get("Condition"),ids) and eq(o.get("Condition"),ids) and pack.files(o):
   pairs.append([gi,i])
   out.update({pack.norm(k):pack.norm(v) for k,v in pack.files(o).items()})
 return pairs,out

def resolve(meta,choices):
 return route(meta,choices)[1]

def updates(z,original,meta):
 before,split,keys=package(z)
 check(before==original,"生成前 B 清单发生变化")
 if not split:return {"meta.json":meta}
 check(meta["DefaultData"]==before["DefaultData"] and len(meta["Groups"]) in (len(keys),len(keys)+1),
       "无法以原分文件布局保存本次配对")
 out={"meta.json":{k:v for k,v in meta.items() if k not in ("Groups","DefaultData")}}
 for gi,key in enumerate(keys):
  if before["Groups"][gi]!=meta["Groups"][gi]:out[key]=meta["Groups"][gi]
 if len(meta["Groups"])>len(keys):
  n=max([int(k.split("_")[1].split(".")[0]) for k in keys]+[0])+1
  new=f"group_{n:03d}_hosiery.json"
  check(new not in pack.index(z),"新增选项清单与原包冲突")
  out[new]=meta["Groups"][-1]
 return out

def append_options(bz,sz,work):
 bm=m.lookup_members(bz); sm=m.lookup_members(sz)
 original=json.loads(bz.read("meta.json"))
 check(isinstance(original.get("Groups"),list),"Target is not the supported Yoi layout.")
 groups=original["Groups"]
 check(len({g.get("Name") for g in groups})==len(groups),"Ambiguous target group names.")
 check(not any(g.get("Name") in {name,shoe,gusset,style} or str(g.get("Name","")).startswith("连裤袜内部：")
               for g in groups), "Already added: this package has the tights option.")
 check(not any(k.startswith("yoi_neos_tights/") for k in bm),"Already added: existing tights payload.")
 body0=m.option_named({"Name":"target","Options":groups},"体型")
 neo_i=next((i for i,o in enumerate(body0["Options"]) if o.get("Name")=="neom belly"),None)
 check(body0.get("Type")=="Single" and neo_i is not None and
       len([o for o in body0["Options"] if o.get("Name")=="neom belly"])==1,
       "Cannot identify the Yoi NeoM-only route.")
 feet=m.option_named({"Name":"target","Options":groups},"脚部")
 check(feet.get("Type")=="Imc" and [o.get("Name") for o in feet["Options"]]==["长袜","鞋子"],
       "Target original shoe control is not the accepted Yoi layout.")
 for foot in range(4):
  check(resolve(original,{"体型":neo_i,"脚部":foot}).get(model)==TARGET_MEMBER,
        "NeoM shoe route does not refer to the accepted model.")
 existing={k for mp in m.base_maps(original) for k in mp}
 check(xmat not in existing,"The target already overrides the private stocking material route.")
 check(all(m.normalized(v) in bm for mp in m.base_maps(original) for v in mp.values()),
       "Target already contains a missing model/material/texture mapping.")
 src_groups={g["Name"]:g for g in read_groups(sz)}
 src_base=opt(src_groups["New Group"],"New Option")["Files"]
 src_matte=opt(src_groups["丝袜材质"],"默认")["Files"]
 check(stockmat in src_base and stockmat in src_matte and "Files" not in opt(src_groups["丝袜材质"],"油光"),
       "Donor does not have the accepted Hailey material options.")
 source_model="chara/equipment/e0708/model/c0201e0708_sho.mdl"
 check(m.normalized(src_base.get(source_model,""))==DONOR_MEMBER,"Unexpected donor model route.")
 check("rue" not in str(original.get("Name","")).lower(),"Rue conversion is not enabled.")
 donor_raw=checked_member(sz,DONOR_MEMBER)
 check(hashlib.sha256(donor_raw).hexdigest()==DONOR_SHA,"Donor model is not the accepted Hailey016 flat source.")
 assets=m.Assets(existing)
 stockoptions=[]
 token=uuid.uuid4()
 for n,mp,family in (("默认",src_base|src_matte,"matte"),("油光",src_base,"gloss")):
  files={}
  assets.add_material(sz,sm,mp,stockmat,xmat,family,files)
  stockoptions.append(m.make_option(token,style,n,files))
 meta=copy.deepcopy(original)
 neo=meta["Groups"][groups.index(body0)]["Options"][neo_i]
 neo.setdefault("Id",str(uuid.uuid5(token,"neo-only")))
 check(bool(neo.get("Id")) and sum(o.get("Id")==neo["Id"] for g in meta["Groups"] for o in g["Options"])==1,
       "Ambiguous existing NeoM setting ID.")
 meta["Identifier"]=str(token)
 meta["Name"]=str(meta.get("Name","宵人形")).removesuffix("｜连裤袜追加")+"｜连裤袜追加"
 meta["LastWrite"]=datetime.now(UTC).isoformat().replace("+00:00","Z")
 if "Layout" not in meta.setdefault("RequiredFeatures",[]):meta["RequiredFeatures"].append("Layout")
 def both(*options):return {"Type":"And","Conditions":[m.setting(o) for o in options]}
 main=m.make_option(token,name,"连裤袜")
 flat=m.make_option(token,shoe,"不穿鞋",{model:m.model_asset("flat")})
 heel=m.make_option(token,shoe,"穿鞋",{model:m.model_asset("heel")})
 hide=m.make_option(token,gusset,"隐藏")
 P=max(g.get("Priority",0) for g in meta["Groups"])+1
 meta["Groups"].extend([
  m.make_group(token,name,"Multi",P,[main],Condition=m.setting(neo)),
  m.make_group(token,shoe,"Single",P+1,[flat,heel],0,Condition=both(neo,main)),
  m.make_group(token,gusset,"Multi",P+2,[hide],Condition=both(neo,main)),
  m.make_group(token,style,"Single",P+3,stockoptions,1,Condition=both(neo,main)),
 ])
 for ch,t in ((flat,"flat"),(heel,"heel")):
  n="连裤袜内部："+t
  o=m.make_option(token,n,"生效",{model:m.model_asset(t+"_hidden")})
  meta["Groups"].append(m.make_group(token,n,"Single",P+4,[o],Layout=["Hide"],Condition=both(neo,main,ch,hide)))
 for i,foot,sh,h,st in itertools.product(range(len(body0["Options"])),range(4),range(2),range(2),range(2)):
  baseopts={"体型":i,"脚部":foot}
  orig=resolve(original,baseopts)
  check(orig==resolve(meta,baseopts|{name:0,shoe:sh,gusset:h,style:st}),"Existing option mapping would change.")
  enabled=resolve(meta,baseopts|{name:1,shoe:sh,gusset:h,style:st})
  if i!=neo_i:
   check(orig==enabled,"Tights would alter a non-NeoM option.")
  else:
   expected=m.model_asset(("heel" if sh else "flat")+("_hidden" if h else ""))
   check(enabled.get(model)==expected,"New shoe/gusset route does not resolve.")
   check(all(enabled.get(k)==v for k,v in orig.items() if k!=model),"New option would overwrite original non-model route.")
   check(("/gloss/" if st else "/matte/") in enabled[xmat],"New material selector route is invalid.")
   for _,p,flags in m.material_textures(assets.materials[enabled[xmat]]):
    req=m.tex_request(p,flags)
    check(req in assets.native or enabled.get(req) in assets.textures,"New material texture route missing.")
 models={m.model_asset(n):work/(n+".mdl") for n in ("flat","flat_hidden","heel","heel_hidden")}
 adds=set(assets.materials)|set(assets.textures)|set(models)
 check(not adds&bm.keys(),"New asset would replace an original file.")
 check(all(m.normalized(v) in bm.keys()|adds for mp in m.base_maps(meta) for v in mp.values()),
       "Output manifest includes a missing asset.")
 (work/"target.mdl").write_bytes(checked_member(bz,TARGET_MEMBER))
 (work/"donor.mdl").write_bytes(donor_raw)
 build_geometry(work)
 check(all(f.is_file() and f.stat().st_size>10000 for f in models.values()),"Missing geometry stage outputs.")
 return meta,models,assets

def write_package(src,donor,out,profile=None):
 src,donor=src.resolve(strict=True),donor.resolve(strict=True)
 out=out.absolute()
 check(src.suffix.lower()==donor.suffix.lower()==out.suffix.lower()==".pmp","Select .pmp inputs and .pmp output.")
 check(src!=donor and out.resolve() not in (src,donor),"Target, source and output must be different.")
 check(out.parent.is_dir() and not os.path.lexists(out),"Output directory is missing or output already exists.")
 base_sha,donor_sha=digest(src),digest(donor)
 staged=os.environ.get("FF14_BATCH_STAGE")=="1"
 compression=ZIP_STORED if staged else ZIP_DEFLATED
 with tempfile.TemporaryDirectory(prefix="reverse_job_",dir=out.parent) as tmp:
  work=Path(tmp)
  pending=work/"package.pending"
  with Z(src) as bz,Z(donor) as sz:
   original,_,_=package(bz)
   original_names={g.get("Name","") for g in original["Groups"]}
   if profile:
    import reverse_profile
    meta,models,assets=reverse_profile.addon(bz,sz,work,profile,sys.modules[__name__])
   else:
    meta,models,assets=append_options(bz,sz,work)
   changed=updates(bz,original,meta)
   old_ix=pack.index(bz)
   kw={} if staged else {"compresslevel":4}
   with Z(pending,"x",compression,**kw) as dest:
    for e in bz.infolist():
     if not e.is_dir() and pack.norm(e.filename) in changed:
      dest.writestr(e.filename,json.dumps(changed[pack.norm(e.filename)],ensure_ascii=False,indent=2).encode("utf-8"))
     elif e.is_dir():dest.writestr(e.filename,b"")
     else:m.write_entry(bz,e,dest,e.filename)
    for n in changed.keys()-old_ix.keys():
     dest.writestr(n,json.dumps(changed[n],ensure_ascii=False,indent=2).encode("utf-8"))
    for n,data in assets.materials.items():dest.writestr(n,data)
    for n,asset in assets.textures.items():m.write_entry(asset.archive,asset.entry,dest,n)
    for n,path in models.items():dest.write(path,n)
   with Z(pending) as z:
    check(z.testzip() is None,"Output CRC check failed.")
    check(all(e.CRC==z.getinfo(e.filename).CRC and e.file_size==z.getinfo(e.filename).file_size
              for e in bz.infolist() if e.is_dir() or pack.norm(e.filename) not in changed),"Original asset changed.")
    check(all(z.read(n)==p.read_bytes() for n,p in models.items()),"Output MDL differs from stage asset.")
    check(package(z)[0]==meta,"成品选项清单回读不一致")
    pack.references(meta,pack.index(z))
    check((not staged or all(e.compress_type==ZIP_STORED for e in z.infolist())),
          "Invalid ZIP metadata or intermediate compression.")
  check(base_sha==digest(src) and donor_sha==digest(donor),"An input changed during this run.")
  if os.name=="nt":os.rename(pending,out)
  else:
   os.link(pending,out)
   pending.unlink()
 print(json.dumps({"status":"ok","output":str(out),"sha256":digest(out),"target_sha256":base_sha,"donor_sha256":donor_sha,
                   "options":[g.get("Name","") for g in meta["Groups"] if g.get("Name","") not in original_names and "内部：" not in g["Name"]] or [profile["label"] if profile and "label" in profile else "追加平足袜"],"neom_only":not profile or profile["target"]["option"]=="neom belly","body_family":profile["target"]["body"] if profile else "neo","body_option":profile["target"]["option"] if profile else "neom belly","explicit_profile":bool(profile),"staged_zip_stored":staged,
                   "simple_heels_heel":profile["target"]["heels_attr"] if profile else "heels_offset=0.0482","simple_heels_flat":None,"game_fit_verified":False},ensure_ascii=False),flush=True)

def main():
 global m
 p=argparse.ArgumentParser(description=__doc__)
 p.add_argument("source",type=Path)
 p.add_argument("output",type=Path)
 p.add_argument("--donor",type=Path)
 p.add_argument("--profile",type=Path)
 p.add_argument("--body",choices=("neo","rue"),default="neo")
 a=p.parse_args()
 try:
  profile=None
  if a.profile:
   import reverse_profile
   check(a.donor is not None,"Explicit profile requires the selected donor .pmp via --donor.")
   profile=reverse_profile.read_profile(a.profile,a.body)
  else:
   check(False,"分享版请从界面生成配对，或提供合法的显式校准配置。")
  m=load_lib()
  write_package(a.source,a.donor or DEFAULT_DONOR,a.output,profile)
 except (OSError,ValueError,StopIteration,KeyError,TypeError,IndexError,subprocess.SubprocessError) as exc:
  print(f"REVERSE STOPPED: {exc}",file=sys.stderr,flush=True)
  return 2
 return 0

if __name__=="__main__":
 sys.exit(main())
