import argparse, hashlib, json, os, re, shutil, sqlite3, struct, subprocess, sys, tempfile, zipfile, zlib
from pathlib import Path
from contextlib import ExitStack, closing

HERE=Path(__file__).resolve().parent
TT = Path(os.environ.get("FF14_TEXTOOLS", "ConsoleTools.exe"))
BLENDER = Path(os.environ.get("FF14_BLENDER", "blender.exe"))
SLOT=re.compile(r"^chara/(?:equipment|accessory)/[^/]+/model/c0201[^/]+_(?:sho|dwn|ear|top)\.mdl$",re.I)
CAP=96*1024*1024

def require(ok, why):
    if not ok: raise ValueError(why)

def digest(path):
    with path.open("rb") as f: return hashlib.file_digest(f,"sha256").hexdigest()

def normalized(path):
    return path.replace("\\","/").lstrip("/").casefold()

def run(argv, *, cwd=None, stage):
    p=subprocess.run([str(a) for a in argv], cwd=cwd, capture_output=True, timeout=900,
                     creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0))
    out=(p.stdout+p.stderr).decode("utf-8",errors="replace")
    if p.returncode!=0:
        direct=[x.split("ValueError: ",1)[1] for x in out.splitlines() if x.startswith("ValueError: 袜口裁剪：")]
        raise ValueError(direct[-1] if direct else f"{stage}失败：\n{out[-5000:]}")
    return out

def useful_rows(z, opted):
    entries={}
    for entry in z.infolist():
        if entry.is_dir(): continue
        key=normalized(entry.filename)
        require(key not in entries, f"PMP 内同名条目冲突：{entry.filename}")
        entries[key]=entry
    require("meta.json" in entries,"不是支持的 PMP：缺少 meta.json")
    meta=json.loads(z.read(entries["meta.json"]).decode("utf-8-sig"))
    require(meta.get("FileVersion")==4 and isinstance(meta.get("Groups"),list),
            "仅支持经过验证的 PMP v4（Groups 在 meta.json 内）")
    scopes=[("默认",meta.get("DefaultData",{}))]
    all_options={}
    for group in meta["Groups"]:
        for opt in group.get("Options",[]):
            label=f"{group.get('Name','')} / {opt.get('Name','')}"
            require(label not in all_options,f"包内选项同名，无法确认：{label}")
            all_options[label]=opt
    for name in opted: require(name in all_options,f"未找到包内选项：{name}")
    scopes+=list(all_options.items())
    rows={}
    for label,opt in scopes:
        for logical,stored in opt.get("Files",{}).items():
            logical=normalized(logical)
            if logical.endswith((".mdl",".mtrl",".tex")):
                rows.setdefault(logical,{}).setdefault(normalized(stored),set()).add(label)
    return {"zip":z,"meta":meta,"rows":rows,"entries":entries,"options":set(opted)}

def candidates(pkg, logical):
    members=pkg["rows"].get(logical,{})
    explicit={k for k,labels in members.items() if labels & pkg["options"]}
    if explicit: return explicit
    default={k for k,labels in members.items() if "默认" in labels}
    return default or set(members)

def choose(pkg, logical, member=None):
    options=candidates(pkg,logical)
    if member:
        key=normalized(member)
        require(key in pkg["rows"].get(logical,{}),f"指定条目与游戏路径不匹配：{member} -> {logical}")
        return key
    require(options,f"PMP 未提供：{logical}")
    require(len(options)==1,f"游戏路径有多份资源，请指定选项或条目：{logical}；"+", ".join(sorted(options)))
    return next(iter(options))

def blob(pkg,key):
    entry=pkg["entries"].get(key)
    require(entry is not None,f"PMP 声明的文件实际缺失：{key}")
    require(0<entry.file_size<=CAP,f"PMP 条目大小不支持：{key} ({entry.file_size})")
    return pkg["zip"].read(entry)

def mtrl_textures(raw):
    require(len(raw)>=16,"材质头不完整")
    _,length,_,strings,shader,t,u,c,_=struct.unpack_from("<IHHHHBBBB",raw)
    start=16+(t+u+c)*4
    require(length==len(raw) and start+strings<=len(raw),"材质头尺寸不匹配")
    table=raw[start:start+strings]
    def read(off):
        end=table.find(b"\0",off)
        require(0<=off<end,"材质字符串表越界")
        return table[off:end].decode("utf-8")
    return read(shader),list(dict.fromkeys(normalized(read(struct.unpack_from("<H",raw,16+4*i)[0])) for i in range(t)))

def write_png(path,w,h,rgba):
    def chunk(k,d):
        return struct.pack(">I",len(d))+k+d+struct.pack(">I",zlib.crc32(k+d))
    stride=w*4
    body=b"".join(b"\0"+rgba[i:i+stride] for i in range(0,len(rgba),stride))
    path.write_bytes(b"\x89PNG\r\n\x1a\n"+chunk(b"IHDR",struct.pack(">IIBBBBB",w,h,8,6,0,0,0))
                     +chunk(b"IDAT",zlib.compress(body,5))+chunk(b"IEND",b""))

def decode_tex(raw,dest,texconv):
    require(len(raw)>=80,"TEX 头不完整")
    attr,fmt,w,h,depth,_=struct.unpack_from("<IIHHHH",raw)
    off=struct.unpack_from("<I",raw,28)[0]
    require(0<w<=8192 and 0<h<=8192 and w*h<=16777216 and depth==1 and 80<=off<len(raw),
            f"只支持独立 2D TEX (format={fmt:#x}, size={w}x{h}x{depth})")
    require(attr & 0x03c00000 == 0x00800000,f"不支持数组、Cube 或非 2D TEX: {attr:#x}")
    if fmt==0x1450:
        end=off+w*h*4
        require(end<=len(raw),"BGRA TEX mip0 不完整")
        rgba=bytearray(raw[off:end])
        rgba[0::4],rgba[2::4]=rgba[2::4],rgba[0::4]
        write_png(dest,w,h,rgba)
    else:
        supported={0x3420:(71,8),0x3430:(74,16),0x3431:(77,16),0x6432:(98,16)}
        require(fmt in supported,f"不支持 TEX 编码 {fmt:#x}")
        require(texconv.is_file(),f"找不到 texconv 解码器：{texconv}")
        dxgi,block=supported[fmt]
        count=((w+3)//4)*((h+3)//4)*block
        require(off+count<=len(raw),"压缩 TEX mip0 不完整")
        dds=dest.with_suffix(".dds")
        hdr=bytearray(148)
        struct.pack_into("<4s7I",hdr,0,b"DDS ",124,0x81007,h,w,count,0,1)
        struct.pack_into("<II4s5I",hdr,76,32,4,b"DX10",0,0,0,0,0)
        struct.pack_into("<5I",hdr,108,0x1000,0,0,0,0)
        struct.pack_into("<5I",hdr,128,dxgi,3,0,1,0)
        dds.write_bytes(hdr+raw[off:off+count])
        run([texconv,"-nologo","-m","1","-f","R8G8B8A8_UNORM","-ft","png","-o",dest.parent,dds],
            cwd=texconv.parent,stage="解码压缩贴图")
        require(dest.is_file(),"贴图解码没有生成 PNG")
    return {"format":hex(fmt),"width":w,"height":h}

def label_map(logical, mode):
    key=Path(logical).stem.casefold()
    m=re.search(r"_(diffuse|diff|d|basecolor|normal|norm|n|mask|m|id|index|s|o|e)(?:_\d+)?$",key)
    suffix=m.group(1) if m else ""
    if suffix in {"diffuse","diff","d","basecolor"}:
        return {"kind":"color","rgba":True,"role":"base_color"}
    if suffix in {"normal","norm","n"}:
        if mode=="reuse": return {"kind":"tangent_normal","role":"normal"}
        # Transport the packed non-normal channels only through an explicit profile.
        raise ValueError(f"改 UV 时不能盲转切线法线：{logical}。如原包把透明度放在这里，配置中显式指定 A 通道；原始 TEX 仍会保留。")
    return {"kind":"data","rgba":True}

def geometry(db, wanted, material, flip_v=False, confirm_basis=False):
    with closing(sqlite3.connect(db.as_uri()+"?mode=ro",uri=True)) as c:
        rows=c.execute("select m.mesh,a.name from meshes m join materials a using(material_id) order by m.mesh").fetchall()
        if wanted is not None:
            require(isinstance(wanted,list) and wanted and all(type(x) is int and x>=0 for x in wanted),"mesh_ids 必须是整数列表")
            picked=[(i,n) for i,n in rows if i in wanted]
            require(len(picked)==len(set(wanted)),f"找不到指定网格，包内候选：{rows}")
        else:
            picked=[(i,n) for i,n in rows if re.search(r"_(?:sho|dwn|ear|top)_[a-z0-9]+$",Path(n).stem,re.I)]
            if material:
                picked=[(i,n) for i,n in rows if Path(n).stem.casefold()==Path(material).stem.casefold()]
            require(len(picked)==1,f"无法唯一确认袜网格，请在配置指定 mesh_ids；模型候选：{rows}")
        mats={Path(n).stem.casefold() for _,n in picked}
        require(len(mats)==1,f"目前同一次转移只支持一个材质：{picked}")
        verts,faces,uvs=[],[],[]
        for i,n in picked:
            require(confirm_basis or not c.execute("select 1 from shape_vertices where mesh=? limit 1",(i,)).fetchone(),
                    f"源网格 {i} 有活动状态/变形选项数据，需先明确取哪个版本")
            parts=c.execute("select distinct part from vertices where mesh=? order by part",(i,)).fetchall()
            for (part,) in parts:
                v=c.execute("select vertex_id,position_x,-position_z,position_y,uv_1_u,uv_1_v from vertices where mesh=? and part=? order by vertex_id",(i,part)).fetchall()
                ind=[q[0] for q in c.execute("select vertex_id from indices where mesh=? and part=? order by index_id",(i,part))]
                require(v and ind and len(ind)%3==0 and len({q[0] for q in v})==len(v),"源模型顶点/面索引不完整")
                mapping={row[0]:len(verts)+j for j,row in enumerate(v)}
                require(all(idx in mapping for idx in ind),"源模型面引用无效")
                verts.extend(row[1:4] for row in v)
                # The installed TexTools unwrap convention already matched Blender in the Ero reference project.
                uvs.extend((row[4],1-row[5] if flip_v else row[5]) for row in v)
                faces.extend(tuple(mapping[x] for x in ind[j:j+3]) for j in range(0,len(ind),3))
        require(verts and faces,"源袜网格为空")
        return {"vertices":verts,"faces":faces,"uvs":uvs},mats.pop(),[i for i,_ in picked]

def main():
    p=argparse.ArgumentParser()
    p.add_argument("source",type=Path); p.add_argument("out",type=Path)
    p.add_argument("--mother",type=Path,required=True); p.add_argument("--profile",type=Path)
    p.add_argument("--blender",type=Path,default=BLENDER); p.add_argument("--textools",type=Path,default=TT)
    a=p.parse_args()
    src=a.source.resolve(strict=True); mother=a.mother.resolve(strict=True); out=a.out.resolve()
    require(src.suffix.lower()==".pmp" and mother.suffix.lower()==".blend","请选择原始 PMP 与母模 .blend")
    require(not out.exists() and out.parent.is_dir(),"请选择位于现有文件夹下的新输出目录")
    profile=a.profile.resolve(strict=True) if a.profile else None
    cfg=json.loads(profile.read_text(encoding="utf-8-sig")) if profile else {}
    allowed={"options","model","model_member","mesh_ids","material","material_member","dependencies","maps",
             "mode","confirm_uv_compatible","confirm_target_uv_nonoverlap","target","target_uv","size","ray_distance",
             "extrusion","padding","max_missing_fraction","regions","side_split_x","confirm_whole_surface","source_v_flip","confirm_source_basis","trim"}
    require(set(cfg)<=allowed,"未知配置字段："+", ".join(sorted(set(cfg)-allowed)))
    require(a.blender.is_file() and a.textools.is_file(),"找不到本机 Blender 或 TexTools 路径")
    mode=cfg.get("mode","bake")
    require(mode in {"bake","reuse"},"mode 只支持 bake / reuse")
    sha_inputs={"source":digest(src),"mother":digest(mother)}
    with tempfile.TemporaryDirectory(prefix=".tex_work_",dir=out.parent) as temp, ExitStack() as st:
        w=Path(temp); pkgs=[]
        for path,opted in [(src,cfg.get("options",[]))]+[
           ((profile.parent / d["file"]).resolve(strict=True),d.get("options",[])) for d in cfg.get("dependencies",[])]:
            require(path.suffix.lower()==".pmp","前置包必须是 .pmp")
            if path != src: sha_inputs[str(path)] = digest(path)
            z=st.enter_context(zipfile.ZipFile(path))
            pkgs.append(useful_rows(z,opted))
        pkg=pkgs[0]
        models=[k for k in pkg["rows"] if SLOT.fullmatch(k)]
        logical=normalized(cfg["model"]) if "model" in cfg else None
        if not logical:
            require(len(models)==1,"不能自动唯一确认 c0201 原袜模型，请设 model。候选："+", ".join(models[:16]))
            logical=models[0]
        require(SLOT.fullmatch(logical),"当前只处理已知 c0201 的鞋/腿/耳/上身槽模型")
        model=choose(pkg,logical,cfg.get("model_member"))
        (w/"src.mdl").write_bytes(blob(pkg,model))
        print(f"读取原袜模型：{logical}",flush=True)
        db=w/"src.db"
        run([a.textools,"/unwrap",w/"src.mdl",db,logical],cwd=a.textools.parent,stage="拆读原袜模型")
        require(db.is_file() and db.stat().st_size,"TexTools 没有生成原袜数据")
        geo,mat_basename,mesh_ids=geometry(db,cfg.get("mesh_ids"),cfg.get("material"),cfg.get("source_v_flip") is True,cfg.get("confirm_source_basis") is True)
        if cfg.get("material"):
            mats=[normalized(cfg["material"])]
            require(Path(mats[0]).stem==mat_basename,"配置材质与原袜网格关联不符")
        else:
            root=logical.split("/model/",1)[0]+"/material/"
            mats=sorted({x for pk in pkgs for x in pk["rows"] if x.startswith(root) and x.endswith("/"+mat_basename+".mtrl")})
            require(len(mats)==1,"袜子材质缺失或有多版本，请加前置包或指定 material："+", ".join(mats))
        def resolve(log, override=None):
            for k,pk in enumerate(pkgs):
                if log in pk["rows"]:
                    ent=choose(pk,log,override)
                    return blob(pk,ent),{"package_index":k,"member":ent}
            raise ValueError(f"缺少实际材质/贴图（可能由前置包或游戏本体提供）：{log}")
        mr,mref=resolve(mats[0],cfg.get("material_member"))
        shader,paths=mtrl_textures(mr)
        require(paths,"袜子材质未列出贴图，需专用处理")
        maps=cfg.get("maps")
        if maps is None:
            maps=[dict(label_map(log,mode),name=f"map_{i+1}",texture=log) for i,log in enumerate(paths)]
        require(isinstance(maps,list) and maps,"maps 不得为空")
        raw=w/"source_assets"; raw.mkdir()
        (raw/"original.mtrl").write_bytes(mr)
        info=[]; loaded={}
        for i,log in enumerate(paths):
            tex,ref=resolve(log)
            stem=f"source_{i+1}"
            (raw/(stem+".tex")).write_bytes(tex)
            loaded[log]=(tex,stem)
            info.append(dict(ref,game_path=log,original_tex=stem+".tex"))
        img=[];decoded={}
        texconv=a.textools.parent/"converters"/"texconv.exe"
        for m in maps:
            require(isinstance(m,dict) and set(m)<={"texture","name","kind","channel","rgba","role","preview_channel","source_colorspace"},"map 字段错误")
            log=normalized(m["texture"])
            require(log in loaded,f"指定贴图不属于实际原袜材质：{log}")
            if log not in decoded:
                tex,stem=loaded[log]
                image=raw/(stem+".png")
                dims=decode_tex(tex,image,texconv)
                next(x for x in info if x["game_path"]==log).update(dims)
                decoded[log]=image
            img.append({**{k:v for k,v in m.items() if k!="texture"},"file":str(decoded[log])})
        prep=dict(cfg,mode=mode,source_geometry=geo,transfer_maps=img)
        stage=w/"prepared.json"; stage.write_text(json.dumps(prep,ensure_ascii=False),encoding="utf-8")
        dest=w/"result"
        print("运行 Blender，生成母模贴图适配预览……",flush=True)
        log=run([a.blender,"--background","--factory-startup","--disable-autoexec",mother,
                 "--python-exit-code","1","--python",HERE/"tex_prepare.py","--",stage,dest],stage="Blender 母模适配")
        require((dest/"texture_preview.blend").is_file(),"没有生成预览工程")
        require(sha_inputs["source"]==digest(src) and sha_inputs["mother"]==digest(mother),"运行期间源包或母模内容发生变化，结果不交付")
        require(all(digest(Path(f))==h for f,h in sha_inputs.items() if f not in {"source","mother"}),"前置包内容发生变化")
        shutil.copytree(raw,dest/"source_material_reference")
        (dest/"run_report.json").write_text(json.dumps(dict(status="preview_only",source=src.name,mother=mother.name,
            hashes=sha_inputs,source_model=logical,model_member=model,mesh_ids=mesh_ids,material=mats[0],
            material_source=mref,shader=shader,textures=info,mode=mode, trim=json.loads((dest/"trim_report.json").read_text(encoding="utf-8")),
            limitations=["暂不生成可装游戏的 PMP","只处理指定的原袜网格和母模，不修改源文件",
                         "source_material_reference 为未经修改的原材质与贴图，供后续制作参考"]),
            ensure_ascii=False,indent=2),encoding="utf-8")
        (dest/"blender.log").write_text(log,encoding="utf-8")
        os.rename(dest,out)
    print(f"已输出 Blender 预览和贴图；未生成 PMP：{out}",flush=True)

if __name__=="__main__":
    try: main()
    except (ValueError,KeyError,OSError,RuntimeError,sqlite3.Error,zipfile.BadZipFile,subprocess.SubprocessError,struct.error) as e:
        print(f"已停止：{e}",file=sys.stderr,flush=True)
        sys.exit(1)
