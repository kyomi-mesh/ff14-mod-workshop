"""Explicit-profile geometry stage for verified one-family hosiery / shoe pair."""
import hashlib
import importlib.util
import json
import re
import sys
from pathlib import Path

import bpy
import numpy as np

W = Path(sys.argv[-1]).resolve(strict=True)
R = Path(__file__).resolve().parent
sys.path.insert(0,str(Path(__file__).resolve().parent))
import foot_convert
import mdl_layout as layout
p=importlib.util.spec_from_file_location("existing_mdl",R/"mdl_helpers.py")
old=importlib.util.module_from_spec(p); p.loader.exec_module(old)

def need(x,msg):
 if not x:raise ValueError(msg)
def source(p,expected):
 raw=p.read_bytes()
 need(hashlib.sha256(raw).hexdigest()==expected,f"{p.name}: geometry fingerprint mismatch")
 return old.XIVModel.from_bytes(raw)
C=json.loads((W/"route.json").read_text(encoding="utf-8"))
D,T,V=C["donor"],C["target"],C["reference"]
S=source(W/"donor.mdl",D["sha256"]); H=source(W/"target.mdl",T["sha256"])
S_records=layout.inspect(S); H_records=layout.inspect(H)
need(re.fullmatch(r"heels_offset=-?\d+(?:\.\d+)?",T["heels_attr"]) and T["heels_attr"] in H.attributes,
     "Expected Simple Heels attribute absent from selected target MDL.")
attrs=[i for i,a in enumerate(H.attributes) if a.startswith("heels_offset=")]
need(len(attrs)==1,"Ambiguous Simple Heels attribute on target.")
raw_ref=Path(V["file"])
need(hashlib.sha256(raw_ref.read_bytes()).hexdigest()==V["sha256"],"Foot pairing reference hash changed.")
from foot_reference_families import geom_hash, NEO_GEOMETRY_SHA
with np.load(raw_ref,allow_pickle=False) as ar:
 F,HH,TR=[ar[k] for k in ("flat","heel","triangles")]
 declared=str(ar["family"].item()) if "family" in ar else None
need(F.shape==HH.shape and F.ndim==2 and F.shape[1]==3 and TR.ndim==2 and TR.shape[1]==3
     and np.isfinite(F).all() and np.isfinite(HH).all() and TR.dtype.kind in "iu" and TR.size>0
     and np.min(TR)>=0 and np.max(TR)<len(F),"Invalid calibrated paired foot reference geometry.")
# Explicit, user-calibrated profiles still pin the exact file SHA above. Reject
# conflicting family metadata and disguised copies of a known NeoS reference.
need(declared is None or declared == {"neo":"NeoS","rue":"Rue"}[V["body"]],
     "手动校准与脚型参照体型不一致，禁止混用 NeoS／Rue。")
need(V["body"] != "rue" or geom_hash(F,HH,TR) != NEO_GEOMETRY_SHA,
     "不能把 NeoS 脚型当作 Rue 使用。")
def raw(m,i):
 # Share the validated, declaration-aware stream reader with the flat converter.
 from neo_auto_flat_geometry import streams
 first,second,pos,parts=streams(m,i)
 return first,second.tobytes(),pos,[idx for _,idx in parts]
def indices(seq,count,role):
 need(isinstance(seq,list) and all(type(a) is int and 0<=a<count for a in seq)
      and len(seq)==len(set(seq)),f"Invalid or duplicate indices in {role}.")
 return seq
def obj(n,v,arr):
 mesh=bpy.data.meshes.new(n)
 mesh.from_pydata(list(map(tuple,v)),[],list(map(tuple,np.asarray(arr).reshape(-1,3))))
 mesh.update(); o=bpy.data.objects.new(n,mesh);bpy.context.scene.collection.objects.link(o);return o
def skin_indices(role,data,model):
 i=data["skin"]
 indices([i],len(model.meshes),role)
 need(model.materials[model.meshes[i].material_idx]=="/mt_c0201b0001_bibo.mtrl",
      f"{role}: supported skin must retain Bibo game material.")
 return i
skinS=skin_indices("donor",D,S); skinH=skin_indices("target",T,H)
shoes=indices(T["shoes"],len(H.meshes),"target shoes")
need(shoes and skinH not in shoes,"Need at least one explicitly selected target shoe, not the skin mesh.")
bit=1 << attrs[0]
primary=H.meshes[skinH]
need(any(H.submeshes[primary.submesh_index+k].attribute_idx_mask & bit for k in range(primary.submesh_count)),
     "Selected target skin does not carry the calibrated Simple Heels offset.")
rows=D["stockings"]
need(isinstance(rows,list) and rows,"No explicitly selected hosiery pieces.")
meshids=indices([row["mesh"] for row in rows],len(S.meshes),"donor hosiery")
need(skinS not in meshids,"Hosiery must not be routed to the skin mesh.")
bpy.ops.wm.read_factory_settings(use_empty=True)
f=obj("Paired flat foot",F,TR); h=obj("Paired heel foot",HH,TR)
coords=[];faces=[];changed=[]; offsets={}
for row in rows:
 i=row["mesh"]
 _,_,pos,parts=raw(S,i)
 indices(row["parts"],len(parts),"hosiery selected parts")
 indices(row["foot_parts"],len(parts),"hosiery foot parts")
 hide=indices(row.get("hide_parts",[]),len(parts),"optional hide parts")
 need(row["parts"] and set(row["foot_parts"]+hide)<=set(row["parts"]),"Foot/hide must be selected hosiery parts.")
 need(not set(row["foot_parts"]) & set(hide),"Foot and hide parts must be distinct.")
 keep=set(row["parts"])-set(hide)
 need(keep,"Each selected hosiery mesh must retain at least one visible part.")
 layout.check_parts(S,S_records,i,list(keep))
 layout.check_deformation(S,S_records,i,(),pos,V["foot_y_max"])
 off=len(coords); offsets[i]=off
 coords.extend(pos); faces.extend(np.concatenate([parts[j] for j in row["parts"]]).reshape(-1,3)+off)
 for j in row["foot_parts"]:
  moving=[int(k) for k in np.unique(parts[j]) if pos[k,1]<=V["foot_y_max"]]
  layout.check_deformation(S,S_records,i,moving,pos,V["foot_y_max"])
  changed.extend(off+k for k in moving)
need(changed,"No foot vertices found in the declared parts and cutoff.")
o=obj("Profile hosiery",coords,faces)
mask=o.vertex_groups.new(name="Foot only");mask.add(sorted(set(changed)),1,"REPLACE")
config=W/"foot_job.json"
data=dict(garment=o.name,flat=f.name,heel=h.name,direction="flat_to_heel",mask_group=mask.name,
          mapping={"mode":"nearest_surface"},heel_amount=V["heel_amount"],max_ref_gap=V["max_ref_gap"],
          max_output_move=V["max_output_move"])
config.write_text(json.dumps(data),encoding="utf-8")
bpy.ops.wm.save_as_mainfile(filepath=str(W/"inputs.blend"))
foot_convert.run(config,W/"conversion")
after=np.array([tuple(v.co) for v in bpy.data.objects[o.name+"__flat_to_heel"].data.vertices],dtype=np.float32)
before=np.asarray(coords)
untouched=np.ones(len(before),dtype=bool);untouched[np.asarray(changed)]=False
need(np.array_equal(before[untouched],after[untouched]),"Coordinates changed outside explicit selected foot region.")
need(all(len(m.bones)==len(set(m.bones))==len(m.bone_bounding_boxes) for m in (S,H)),
     "骨骼名称重复或骨骼边界数据不完整，无法安全合并")
bones=list(S.bones); boxes=list(S.bone_bounding_boxes)
bmap={b:i for i,b in enumerate(bones)}
for i in [skinH]+shoes:
 for j in H.bone_tables[H.meshes[i].bone_table_idx].bone_idx:
  need(0<=j<len(H.bones),"目标鞋／脚皮的骨骼索引无效")
  if H.bones[j] not in bmap:
   bmap[H.bones[j]]=len(bones);bones.append(H.bones[j]);boxes.append(H.bone_bounding_boxes[j])
def spec(m,i,mat,parts=None,p=None,heel_attr=False):
 s0,s1,pos,allparts=raw(m,i)
 if p is not None:pos[:]=p
 attrs=[]
 kept=list(range(len(allparts)) if parts is None else parts)
 for j in kept:
  attrs.append({"idx":allparts[j],"attr_mask":int(heel_attr and bool(H.submeshes[m.meshes[i].submesh_index+j].attribute_idx_mask & bit))})
 return dict(model_origin=m,mesh_origin=i,parts_origin=kept,
             vdecl=m.vertex_declarations[i],base_mesh=m.meshes[i],vertex_count=len(pos),
             s0=s0.tobytes(),s1=s1,stride0=m.meshes[i].vertex_buffer_stride[0],stride1=m.meshes[i].vertex_buffer_stride[1],pos=pos,
             bone_table=[bmap[m.bones[j]] for j in m.bone_tables[m.meshes[i].bone_table_idx].bone_idx],
             material_idx=mat,submeshes=attrs)

hide_present=any(row.get("hide_parts") for row in rows)
for high in (False,True):
 for hidden in ((False,True) if hide_present else (False,)):
  tag=("heel" if high else "flat")+("_hidden" if hidden else "")
  mats=["/mt_c0201b0001_bibo.mtrl"]+[x["mdl_name"] for x in D["materials"]]
  specs=[spec(H if high else S,skinH if high else skinS,0,heel_attr=high)]
  for row in rows:
   i=row["mesh"]; mi=row["material"]
   need(type(mi) is int and 0<=mi<len(D["materials"]),"Unknown selected hosiery material.")
   wanted=row["parts"] if not hidden else [j for j in row["parts"] if j not in row.get("hide_parts",[])]
   off=offsets[i]
   specs.append(spec(S,i,1+mi,parts=wanted,p=after[off:off+S.meshes[i].vertex_count] if high else None))
  if high:
   for i in shoes:
    name=H.materials[H.meshes[i].material_idx]
    need(name not in mats[:1+len(D["materials"])],"Target shoe material conflicts with relocated hosiery route.")
    if name not in mats:mats.append(name)
    specs.append(spec(H,i,mats.index(name),heel_attr=True))
  attr=[T["heels_attr"]] if high else []
  out=old.assemble_mdl(template=S,attributes=attr,materials=mats,bones=bones if high else S.bones,
                       bone_bboxes=boxes if high else S.bone_bounding_boxes,mesh_specs=specs)
  verify=old.XIVModel.from_bytes(out)
  need(verify.attributes==attr and verify.materials==mats and verify.bones==(bones if high else S.bones) and verify.header.lod_count==verify.mesh_header.lod_count==1,
       "MDL material/shape/heel metadata readback changed.")
  for i,rec in enumerate(specs):
   a,b,v,idx=raw(verify,i)
   need(a.tobytes()==rec["s0"] and b==rec["s1"] and np.array_equal(v,rec["pos"])
        and len(idx)==len(rec["submeshes"]) and
        all(np.array_equal(x,y["idx"]) for x,y in zip(idx,rec["submeshes"])),
        "Final model streams changed during serialization.")
   md=verify.meshes[i]
   need(md.material_idx==rec["material_idx"] and
        list(verify.bone_tables[md.bone_table_idx].bone_idx)==rec["bone_table"],
        "成品材质绑定或骨骼表回读不一致")
   need([verify.submeshes[md.submesh_index+j].attribute_idx_mask for j in range(md.submesh_count)]==
        [x["attr_mask"] for x in rec["submeshes"]],"Model attribute readback mismatch.")
  (W/(tag+".mdl")).write_bytes(out)
  print(tag,len(out),flush=True)
