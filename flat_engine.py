"""Append calibrated flat-foot alternatives for structurally recognized PMP inputs.

Usage: python flat_engine.py SOURCE.pmp OUTPUT.pmp
Optional: --profile CALIBRATION.json for an explicitly verified alternative profile.
"""
import argparse
import copy
from contextlib import closing
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import uuid
from zipfile import BadZipFile, ZIP_DEFLATED, ZIP_STORED, ZipFile

GAME = "chara/equipment/e0244/model/c0201e0244_sho.mdl"
ROOT = Path(__file__).resolve().parent
YOI_WORK = Path(os.environ.get("FF14_FLAT_CALIBRATION", str(ROOT / "calibration")))
YOI = {
    "label": "Yoi / e0244 / NeoM + URS",
    "group": "\u4f53\u578b",
    "pipeline": "yoi_live",
    "variants": [
        {
            "option": "neom belly",
            "calibration": "neo",
            "game": GAME,
            "fallback_group": "New Group",
            "inherited_option_asset": {"game": "chara/equipment/e0244/model/c0201e0244_top.mdl", "sha256": "6beee6d9e5906d4af19b57c7ff1ea63cf33edeef1bca0cdd4c0707a90da0db5d"},
            "source_sha256": "f8402db444f8dc02c82b50a94259aea657f4609887bb1cbf0b39e66c1ffe947e",
            "flat_mdl": str(YOI_WORK / "neo_flat.mdl"),
            "flat_sha256": "c07fa0b9e782fdb79836100d3204cde701e75a508ffff3e42a265bdb92270363",
        },
        {
            "option": "urs",
            "calibration": "urs",
            "game": GAME,
            "source_sha256": "3cc0b039d7e1b8bc67c7580e20dac518436bda3a042f89a927308833d7dc31b0",
            "flat_mdl": str(YOI_WORK / "urs_flat.mdl"),
            "flat_sha256": "ec700a2c44028234e97408c5672d3106a52af8f98d3dbfd6356dd6fe74ab03e3",
        },
    ],
}
SUFFIX = " \u00b7 \u5e73\u8db3\uff08\u65e0\u978b\uff09"
TITLE_SUFFIX = "\uff5c\u5e73\u8db3\u8ffd\u52a0"
DESC = "\u4ec5\u66ff\u6362\u4e3a\u5df2\u6821\u51c6\u7684\u5e73\u8db3\u811a\u548c\u889c\u4f53\uff0c\u4fdd\u7559\u539f\u4f53\u578b\u4e0e\u8d34\u56fe\u9009\u9879\u3002"
MAX_META = 4 * 1024 * 1024
MAX_MODEL = 100 * 1024 * 1024


class InputError(ValueError):
    pass


def require(actual, why):
    if not actual:
        raise InputError(why)


def json_bytes(data):
    def pairs(seq):
        result = {}
        for key, value in seq:
            require(key not in result, f"Duplicate JSON key: {key!r}")
            result[key] = value
        return result
    return json.loads(data, object_pairs_hook=pairs)


def digest(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def norm(path):
    require(isinstance(path, str) and bool(path), "Empty or invalid archive path.")
    clean = path.replace("\\", "/")
    require(all(s not in ("", ".", "..") and ":" not in s and "\0" not in s
                for s in clean.split("/")), f"Unsafe archive path: {path!r}")
    return clean.casefold()


def index(z):
    result = {}
    for entry in z.infolist():
        key = norm(entry.filename.rstrip("/"))
        require(key not in result, f"Duplicate ZIP entry: {entry.filename}")
        require(not entry.flag_bits & 1, f"Encrypted ZIP entry: {entry.filename}")
        result[key] = entry
    return result


def manifest_files(z, ix, *, side=None):
    """Normalize empty optional PMP fields in memory, never guess a resource.

    Penumbra v4 omits empty DefaultData and Groups independently. v3 migrates
    numbered group files even if its default_mod.json does not exist. An
    explicit wrong type or conflicting layouts are not an empty collection.
    """
    # Penumbra migrates root group_*.json files, including blank author
    # labels (group_001_.json). Never silently drop a non-numbered group.
    group_files=[k for k in ix if "/" not in k and k.startswith("group_") and k.endswith(".json")]
    names=[]
    for k in group_files:
        m=re.fullmatch(r"group_([0-9]+)(?:_[^/]*)?\.json",k)
        if m:names.append((m[1],k))
    separate="default_mod.json" in ix
    header={}

    def check(ok,code,why):
        if ok:return
        # Fixed labels/types only. Never copy a path, author, option or JSON value.
        def kind(field):
            if field not in header:return "missing"
            val=header[field]
            if val is None:return "null"
            return {list:"array",dict:"object",str:"string",bool:"boolean"}.get(type(val),"number")
        version=header.get("FileVersion")
        label=side if side in ("A","B","output") else "input"
        report=dict(side=label,code=code,v=version if type(version) is int and version in (3,4) else None,
                    Groups=kind("Groups"),DefaultData=kind("DefaultData"),
                    split_groups=len(group_files),split_default=separate)
        prefix={"A":"A 袜源包","B":"B 高跟包","output":"成品","input":"输入包"}[label]
        raise InputError(prefix+"："+why+"。PMP_JSON="+json.dumps(report,separators=(",",":")))

    def read(name):
        ent=ix.get(name)
        check(ent is not None and not ent.is_dir() and 0<ent.file_size<=MAX_META,
              "meta_size","缺少选项清单、文件为空或超过 4 MiB")
        try:
            obj=json_bytes(z.read(ent))
        except (ValueError,RecursionError,BadZipFile):
            check(False,"meta_decode","选项清单读取失败，请检查 JSON 格式、重复键及压缩包")
        check(isinstance(obj,dict),"meta_type","选项清单不是 JSON 对象")
        return obj

    header=read("meta.json")
    version=header.get("FileVersion")
    check(type(version) is int and version in (3,4),"version","暂不支持这个 PMP 版本")
    check(not any(k.casefold() in ("groups","defaultdata") and k not in ("Groups","DefaultData")
                  for k in header),"field_case","选项清单字段大小写异常，不能推断资源")
    embedded="Groups" in header or "DefaultData" in header
    if embedded or version==4:
        check(not (group_files or separate),"mixed_layout","内嵌格式与分文件清单冲突，不能确定生效资源")
        groups=header.get("Groups")
        default=header.get("DefaultData")
        check(isinstance(groups,list) or (version==4 and groups is None),
              "groups_type","Groups 应是选项组数组")
        check(isinstance(default,dict) or (version==4 and default is None),
              "default_type","DefaultData 应是默认资源对象")
        meta=dict(header,Groups=[] if groups is None else groups,
                  DefaultData={} if default is None else default)
        keys=[]
    else:
        check(len(names)==len(group_files),"group_number","无法按编号确定分文件选项组的顺序")
        check(names or separate,"split_missing","没有找到分文件选项或默认资源")
        check(all(len(s)<=10 for s,_ in names),"group_number","选项组编号过长")
        names=sorted((int(s),k) for s,k in names)
        check(len({n for n,_ in names})==len(names),"group_number","有重复的分文件选项组编号")
        keys=[k for _,k in names]
        meta=dict(header,DefaultData=read("default_mod.json") if separate else {},
                  Groups=[read(k) for k in keys])

    check(all(isinstance(g,dict) and isinstance(g.get("Options",[]),list)
              and isinstance(g.get("Containers",[]),list) for g in meta["Groups"]),
          "group_structure","选项组、Options 或 Containers 的结构不正确")
    for c in containers(meta):
        check(isinstance(c,dict),"container_type","选项或资源容器不是对象")
        for field in ("Files","FileSwaps"):
            if field in c and c[field] is None:c[field]={}
            check(isinstance(c.get(field,{}),dict),"mapping_type",field+" 不是资源映射表")
    return meta,keys


def read_meta(z, ix):
    return manifest_files(z,ix)[0]


def embedded_header(z,ix,after):
    """Preserve omitted and explicit-null empty fields in the generated header."""
    raw=json_bytes(z.read(ix["meta.json"]))
    saved=dict(after)
    for key in ("Groups","DefaultData"):
        if not after[key] and raw.get(key) is None:
            if key in raw:saved[key]=None
            else:saved.pop(key,None)
    return saved


def manifest_updates(z, ix, before, after):
    _,keys=manifest_files(z,ix)
    if not keys:
        require("default_mod.json" not in ix,"分文件包中没有可修改的现有选项组")
        return {"meta.json":embedded_header(z,ix,after)}
    require(before["DefaultData"]==after["DefaultData"] and len(keys)==len(after["Groups"]),
            "分文件格式仅允许修改现有选项组")
    header={k:v for k,v in after.items() if k not in ("Groups","DefaultData")}
    updates={"meta.json":header}
    for i,k in enumerate(keys):
        if before["Groups"][i]!=after["Groups"][i]:updates[k]=after["Groups"][i]
    return updates


def containers(meta):
    yield meta["DefaultData"]
    for g in meta["Groups"]:
        yield from g.get("Options",[])
        yield from g.get("Containers",[])



def files(o):
    require(isinstance(o, dict), "Invalid option record.")
    r = o.get("Files", {})
    require(isinstance(r, dict), "Invalid Files mapping.")
    return r


def references(meta, ix):
    for opt in containers(meta):
        for path in files(opt).values():
            key = norm(path)
            require(key in ix and not ix[key].is_dir(), f"Missing mapped archive file: {path}")


def named(records, name, label):
    require(isinstance(name, str) and bool(name), f"{label} has no name.")
    matches = [r for r in records if isinstance(r, dict) and r.get("Name") == name]
    require(len(matches) == 1, f"{label} not uniquely recognized: {name!r}.")
    return matches[0]


def lookup_file(o, game):
    matches = [v for k, v in files(o).items() if norm(k) == norm(game)]
    require(len(matches) <= 1, f"Conflicting entries for {game}.")
    return matches[0] if matches else None


def replace_file(o, game, path):
    target = o.setdefault("Files", {})
    for k in list(target):
        if norm(k) == norm(game):
            del target[k]
    target[game] = path.replace("/", "\\")


def validate_model(data, expected, label):
    require(isinstance(expected, str) and re.fullmatch(r"[0-9a-f]{64}", expected) is not None,
            f"{label}: missing certified SHA-256.")
    require(100 < len(data) <= MAX_MODEL, f"{label}: invalid model size.")
    actual = hashlib.sha256(data).hexdigest()
    require(actual == expected, f"{label}: model does not match the calibration; no output written.")


BLENDER = Path(os.environ.get("FF14_BLENDER", "blender.exe"))
TEXTOOLS = Path(os.environ.get("FF14_TEXTOOLS", "ConsoleTools.exe"))
DEVKIT = Path(os.environ.get("FF14_NEOS_REF", str(ROOT / "Feet_0.0.npz")))
ASSET_SHA = {
    "neo_coords.npy": "f758024b473ea7e203191e9274d307365159ab91ab4994313db83eefa993495d",
    "urs_coords.npy": "6c5bfaee932ba0b34f38836d5061e55dd90407a59896262302e295b2d278224e",
    "urs_final_coords.npy": "6506916603074adfb43a30a2f64ac913cea9cf10e224bcfeffd8b7c52aa2703d",
}
BASE_SHO = "chara/equipment/e0001/model/c0201e0001_sho.mdl"
MAX_FOOT_Y = 0.151066


def assets(path, key=None):
    require(path.is_file() and digest(path) == ASSET_SHA[key or path.name],
            f"Verified calibration asset missing or changed: {path}")
    return path


def exec_tool(exe, *args):
    require(exe.is_file(), f"Required local tool not found: {exe}")
    args = [str(exe), *(str(s) for s in args)]
    result = subprocess.run(args, cwd=exe.parent, capture_output=True, timeout=180,
                            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    if result.returncode:
        excerpt = (result.stdout + result.stderr).decode("utf-8", errors="replace").strip()
        raise InputError(f"{exe.name} failed ({result.returncode}): {excerpt[-2200:]}")


def sql_readonly(db):
    return sqlite3.connect(db.resolve(strict=True).as_uri() + "?mode=ro", uri=True)


def mesh_rows(c, m):
    rows = c.execute("select vertex_id, position_x, position_y, position_z from vertices where mesh=? order by vertex_id", (m,)).fetchall()
    require(rows and all(r[0] == i for i, r in enumerate(rows)), f"Unexpected vertex indices in mesh {m}.")
    f = [r[0] for r in c.execute("select vertex_id from indices where mesh=? order by index_id", (m,))]
    require(f and len(f) % 3 == 0 and min(f) >= 0 and max(f) < len(rows), f"Invalid triangle indices in mesh {m}.")
    return [r[1:] for r in rows], [tuple(f[i:i+3]) for i in range(0, len(f), 3)]


def blender_stage(db, work):
    import bpy
    import numpy as np
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import foot_convert
    bpy.ops.wm.read_factory_settings(use_empty=True)
    def make_obj(name, verts, faces):
        m = bpy.data.meshes.new(name)
        m.from_pydata(verts, [], faces)
        m.update()
        o = bpy.data.objects.new(name, m)
        bpy.context.scene.collection.objects.link(o)
        return o
    from foot_reference_families import read
    p, h, tri = [a.tolist() for a in read(DEVKIT, "NeoS")]
    make_obj("NeoS_Flat", p, tri)
    make_obj("NeoS_Heel", h, tri)
    with closing(sql_readonly(db)) as c:
        a, fa = mesh_rows(c, 0)
        b, fb = mesh_rows(c, 1)
    g = make_obj("Skin_and_Stocking", a+b, fa+[tuple(i+len(a) for i in t) for t in fb])
    mask = g.vertex_groups.new(name="FootTransfer")
    mask.add([i for i, v in enumerate(a+b) if v[1] <= MAX_FOOT_Y], 1, "REPLACE")
    cfg = {
        "garment":g.name, "flat":"NeoS_Flat", "heel":"NeoS_Heel",
        "direction":"heel_to_flat", "mask_group":mask.name,
        "mapping":{"mode":"nearest_surface"}, "heel_amount":0.5,
        "max_ref_gap":0.008, "max_output_move":0.095,
    }
    config = work/"settings.json"
    config.write_text(json.dumps(cfg), encoding="utf-8")
    bpy.ops.wm.save_as_mainfile(filepath=str(work/"input.blend"))
    foot_convert.run(config, work/"preview")
    o = bpy.data.objects.get("Skin_and_Stocking__heel_to_flat")
    require(o and len(o.data.vertices) == len(a)+len(b), "Live conversion returned wrong garment size.")
    np.save(work/"live_coords.npy", np.array([tuple(v.co) for v in o.data.vertices]), allow_pickle=False)


def produce_live(input_mesh, calibration, game, work):
    import numpy as np
    require(calibration in ("neo", "urs"), "Unexpected Yoi calibration.")
    work.mkdir()
    original, db, mdl, roundtrip = (work/f for f in ("original.mdl","source.db","flat.mdl","roundtrip.db"))
    original.write_bytes(input_mesh)
    print(f"Converting {calibration}: TexTools /unwrap -> NeoS Blender -> TexTools /wrap", flush=True)
    exec_tool(TEXTOOLS, "/unwrap", original, db, game)
    exec_tool(BLENDER, "-b", "--factory-startup", "--python-exit-code", "1", "--python",
              Path(__file__).resolve(), "--", "--blender-stage", db, work)
    live = np.load(work/"live_coords.npy", allow_pickle=False)
    calibrated = np.load(assets(YOI_WORK/(calibration+"_coords.npy")), allow_pickle=False)
    require(live.shape == calibrated.shape and np.allclose(live, calibrated, atol=2e-7, rtol=0),
            "Live flat geometry differs from certified Yoi operation. No package written.")
    if calibration == "urs":
        final = np.load(assets(YOI_WORK/"urs_final_coords.npy"), allow_pickle=False)
        require(final.shape == live.shape and np.max(np.linalg.norm(final-calibrated, axis=1)) < .000551,
                "Unexpected URS toe correction magnitudes.")
        live = (live + (final-calibrated)).astype(np.float32)
    with closing(sqlite3.connect(db)) as c, c:
        require(c.execute("select mesh,part from parts order by mesh,part").fetchall() == [(m,0) for m in range(5)],
                "Yoi skin, stocking, shoe part structure does not match.")
        require(c.execute("select count(*) from shape_vertices").fetchone() == (0,),
                "Unexpected original shape data; not removing it.")
        counts = []
        offset = 0
        for m in (0,1):
            old, tris = mesh_rows(c, m)
            p = np.asarray(old)
            q = live[offset:offset+len(p)]
            offset += len(p)
            counts.append(len(p))
            mask = p[:,1] <= MAX_FOOT_Y
            require(p.shape == q.shape and np.isfinite(q).all()
                    and np.array_equal(p[~mask].astype(np.float32), q[~mask].astype(np.float32)),
                    "Coordinates changed outside foot or are non-finite.")
            def degenerate(a):
                t = a[tris]
                return np.linalg.norm(np.cross(t[:,1]-t[:,0],t[:,2]-t[:,0]),axis=1) < 1e-12
            require(not np.any(degenerate(q) & ~degenerate(p)), "New degenerate triangle in flat foot model.")
            weights = c.execute("select coalesce(bone_1_weight,0)+coalesce(bone_2_weight,0)+coalesce(bone_3_weight,0)+coalesce(bone_4_weight,0) from vertices where mesh=?", (m,))
            require(max(abs(row[0]-1) for row in weights) < .004, "Unexpected existing bone-weight normalization.")
            c.executemany("update vertices set position_x=?,position_y=?,position_z=? where mesh=? and part=0 and vertex_id=?",
                          [(float(q[i,0]),float(q[i,1]),float(q[i,2]),m,int(i)) for i in np.nonzero(mask)[0]])
        require(offset == len(live), "Flat mesh coordinate count mismatch.")
        for t in ("vertices","indices","shape_vertices","parts","meshes","bones"):
            # Approved Yoi profile only: these exact asset hashes identify 2–4 as shoes.
            c.execute(f"delete from {t} where mesh>=2")
        c.execute("delete from materials where material_id>=2")
        c.execute("update parts set attributes='' where mesh=0")
        for i, n in c.execute("select material_id,name from materials").fetchall():
            c.execute("update materials set name=? where material_id=?", ("/"+n.lstrip("/").removesuffix(".mtrl")+".mtrl",i))
    exec_tool(TEXTOOLS, "/wrap", db, mdl, BASE_SHO, "/tangents", "/autoscale", "/mats", "/attributes", "/heels")
    require(mdl.is_file() and 10000 < mdl.stat().st_size <= MAX_MODEL, "Missing or invalid wrapped model.")
    exec_tool(TEXTOOLS, "/unwrap", mdl, roundtrip, game)
    with closing(sql_readonly(roundtrip)) as c, closing(sql_readonly(db)) as wanted:
        require(c.execute("select mesh,attributes from parts order by mesh").fetchall() == [(0,''),(1,'atr_sv_a')]
                and c.execute("select count(*) from shape_vertices").fetchone() == (0,),
                "Flat model shoe components/shape/attributes mismatch.")
        offset = 0
        for m, n in enumerate(counts):
            p, t = mesh_rows(c,m)
            require(t == mesh_rows(wanted,m)[1] and np.allclose(p,live[offset:offset+n],atol=1e-7,rtol=0),
                    "Flat MDL round-trip vertex or index mismatch.")
            fields = ("normal_x,normal_y,normal_z,binormal_x,binormal_y,binormal_z,tangent_x,tangent_y,tangent_z,"
                      "uv_1_u,uv_1_v,bone_1_id,bone_1_weight,bone_2_id,bone_2_weight,bone_3_id,bone_3_weight,bone_4_id,bone_4_weight")
            sql = f"select {fields} from vertices where mesh=? order by vertex_id"
            require(c.execute(sql,(m,)).fetchall() == wanted.execute(sql,(m,)).fetchall(),
                    "Unexpected UV, weights or rendering vertex attributes changed during export.")
            offset += n
        require(c.execute("select name from materials order by material_id").fetchall()
                == [('mt_c0201b0001_bibo',),('mt_c0201e0244_sho_a',)], "Unexpected read-back materials.")
    return mdl.read_bytes()

SHOE_PATH = re.compile(r"chara/equipment/e(\d{4})/model/c\d{4}e\1_sho\.mdl", re.ASCII)

def inspect_shoe_routes(z, meta, ix):
    """Read only: game resource path, archive binding, and content hash. Names are display only."""
    cache = {}
    def asset(member):
        nn = norm(member)
        if nn not in cache:
            e = ix.get(nn)
            require(e is not None and 100 < e.file_size <= MAX_MODEL,
                    "鞋槽模型缺失或大小异常：" + member)
            with z.open(e) as f:
                cache[nn] = hashlib.file_digest(f, "sha256").hexdigest()
        return cache[nn]
    routes = []
    def scan(container, gi, oi, kind):
        for target, member in files(container).items():
            game = norm(target)
            if SHOE_PATH.fullmatch(game):
                routes.append(dict(group_index=gi, option_index=oi, kind=kind,
                    game=game, member=member, sha256=asset(member)))
    scan(meta["DefaultData"],None,None,"default")
    for gi,g in enumerate(meta["Groups"]):
        for oi,o in enumerate(g.get("Options",[])):
            scan(o,gi,oi,"option")
        for ci,c in enumerate(g.get("Containers",[])):
            scan(c,gi,ci,"container")
    return routes, asset

def swapped_shoe_paths(meta):
    blocked=set()
    for opt in containers(meta):
        swaps=opt.get("FileSwaps",{})
        require(isinstance(swaps,dict),"资源交换清单格式异常")
        for game in swaps:
            game=norm(game)
            if SHOE_PATH.fullmatch(game):blocked.add(game)
    return blocked

def effective_shoes(meta,routes):
    """Follow an unconditional base plus one independent single-choice overlay; never infer from labels."""
    bygame={}
    for r in routes:bygame.setdefault(r["game"],[]).append(r)
    out=[]
    swapped=swapped_shoe_paths(meta)
    for game,rr in bygame.items():
        if game in swapped:
            for r in rr:
                if r["kind"]=="option":out.append(dict(r,route_error="有资源交换也控制同一鞋槽，暂不自动追加"))
            continue
        bases=[]; choices={}; bad=False
        for r in rr:
            gi,oi=r["group_index"],r["option_index"]
            if r["kind"]=="default":
                bases.append(r);continue
            if r["kind"]!="option":
                bad=True;break
            g=meta["Groups"][gi]; o=g["Options"][oi]
            if g.get("Type")!="Single" or g.get("Condition") or o.get("Condition") or g.get("Containers"):
                bad=True;break
            if len(g["Options"])==1:bases.append(r)
            else:choices.setdefault(gi,{})[oi]=r
        if bad or len(choices)>1 or len(bases)>1:
            for r in rr:
                if r["kind"]=="option":out.append(dict(r,route_error="多个组或条件同时控制这个鞋槽，先跳过"))
            continue
        if not choices:
            out.extend(r for r in bases if r["kind"]=="option")
            continue
        gi,opts=next(iter(choices.items()))
        group=meta["Groups"][gi]
        for oi,o in enumerate(group["Options"]):
            if o.get("Condition"):continue
            if oi in opts:out.append(opts[oi])
            elif bases:
                out.append(dict(bases[0],group_index=gi,option_index=oi,kind="inherited"))
    return out


def summarize_shoes(meta, routes):
    rows=[]
    for r in routes:
        gi,oi = r["group_index"],r["option_index"]
        g = meta["Groups"][gi] if gi is not None else None
        o=(g.get("Options" if r["kind"]=="option" else "Containers",[])[oi] if g is not None else None)
        rows.append(dict(r, group=g.get("Name","") if g else "默认资源",
                         option=o.get("Name","") if o else ""))
    return rows

class UnmatchedCalibration(InputError):
    pass


def automatic_neo(z, meta, ix, source, work, scan=False):
    root=Path(os.environ.get("FF14_XIVPY_ROOT", ""))
    require((root/"xivpy"/"model").is_dir(),
            "自动追加平足需要 XIV Instant Edit 脚本。请在「配套软件设置」选择 xivpy 或它的上一层。")
    require(DEVKIT.is_file() or Path(os.environ.get("FF14_RUE_REF", "")).is_file(),
            "自动追加平足需要脚型参照。请先在主窗口选择与你的 MOD 匹配的 NeoS 或 Rue 工程素体。")
    work.mkdir()
    exe=Path(__file__).resolve().parent/"neo_auto_flat_geometry.py"
    require(exe.is_file(),"缺少 NEO 自动转平足脚本")
    args=["-b","--factory-startup","--python-exit-code","1","--python",exe,
          "--",source,work]
    if scan:args.append("--scan")
    exec_tool(BLENDER,*args)
    report=json_bytes((work/"neo-auto-report.json").read_bytes())
    rows=report["candidates"]
    for family,why in report.get("unavailable",{}).items():print(f"{family}：跳过，{why}。",flush=True)
    for r in report.get("rejected",[]):
        print("自动匹配：跳过 "+r["label"]+" — "+r["reason"],flush=True)
    if scan:return report
    require(rows,"没有能安全转换的 NeoS／Rue 模型；可能缺少匹配参照，或鞋袜无法分开。未生成新包。")
    groups={r["group_index"] for r in rows}
    require(len(groups)==1,"不能唯一决定追加平足选项的组")
    gi=next(iter(groups)); g=meta["Groups"][gi]
    require(g["Type"]=="Single","只支持在单选组追加平足")
    raw_routes,_=inspect_shoe_routes(z,meta,ix)
    matched={(t["group_index"],t["option_index"],t["game"]):t for t in effective_shoes(meta,raw_routes) if not t.get("route_error")}
    seen=set();names={o["Name"] for o in g["Options"]};models={};options=[]
    for i,r in enumerate(rows,1):
        oi=r["option_index"]; game=norm(r["game"]); old=g["Options"][oi]
        routed=matched.get((gi,oi,game))
        chosen=routed.get("member") if routed else None
        require(oi not in seen and SHOE_PATH.fullmatch(game) and chosen and norm(chosen)==norm(r["member"]),
                "NEO 自动回报的选项与来源不一致")
        seen.add(oi)
        e=ix.get(norm(chosen))
        require(e is not None and hashlib.sha256(z.read(e)).hexdigest()==r["sha256"],
                "导出前发现模型内容不一致")
        name=old["Name"]+SUFFIX
        require(name not in names,"这个选项已追加过平足，未重复追加")
        names.add(name)
        require(r["flat_file"]==f"neo_flat_{i}.mdl","生成文件编号异常")
        b=(work/r["flat_file"]).read_bytes()
        validate_model(b,r["flat_sha256"],name)
        entry=f"flatfoot_neo_auto/{i:02d}/{game}"
        require(norm(entry) not in ix and norm(entry) not in models,"新模型路径已被使用")
        o=copy.deepcopy(old);o.update(Name=name,Description=DESC)
        if "Id" in o:o["Id"]=str(uuid.uuid4())
        if "Identifier" in o:o["Identifier"]=str(uuid.uuid4())
        replace_file(o,game,entry);options.append(o);models[norm(entry)]=(entry,b)
        print(f"{r['family']} 自动：{old['Name']}，脚型拟合 P90 {r['skin_p90_mm']:.2f} mm；鞋与袜独立",flush=True)
    return g,options,models



def resolve_calibrated(z, meta, ix, profile):
    routes, asset = inspect_shoe_routes(z,meta,ix)
    require(routes,"没有在包内映射中找到鞋槽模型（_sho.mdl）")
    selected_groups=set()
    work=[]
    used=set()
    variants=profile.get("variants")
    require(isinstance(variants,list) and variants,"平足校准没有模型条目")
    for v in variants:
        require(isinstance(v,dict),"平足校准条目无效")
        game = norm(v["game"])
        needhash=v.get("source_sha256")
        require(SHOE_PATH.fullmatch(game) and isinstance(needhash,str) and re.fullmatch(r"[0-9a-f]{64}",needhash),
                "平足校准必须声明实际鞋槽路径及模型 SHA-256")
        require(game not in swapped_shoe_paths(meta),"有资源交换也控制这个鞋槽，不能安全追加平足")
        proof=v.get("inherited_option_asset")
        hits=[]
        if proof is None:
            for r in routes:
                if r["kind"]!="option" or r["game"]!=game or r["sha256"]!=needhash:continue
                gi,oi=r["group_index"],r["option_index"]
                if meta["Groups"][gi].get("Type")=="Single":hits.append((gi,oi,r["member"]))
        else:
            require(isinstance(proof,dict) and isinstance(proof.get("game"),str)
                    and re.fullmatch(r"[0-9a-f]{64}",str(proof.get("sha256",""))),
                    "继承默认鞋的体型必须提供另一份模型的路径和 SHA-256")
            for gi,g in enumerate(meta["Groups"]):
                if g.get("Type")!="Single":continue
                for oi,o in enumerate(g.get("Options",[])):
                    if lookup_file(o,game):continue
                    p=lookup_file(o,proof["game"])
                    if not p or norm(p) not in ix or asset(p)!=proof["sha256"]:continue
                    others=[r for r in routes if r["game"]==game and r["group_index"]!=gi]
                    if len(others)!=1:continue
                    r=others[0]
                    always = r["kind"]=="default"
                    if r["kind"]=="option":
                        base=meta["Groups"][r["group_index"]]
                        always=(base.get("Type")=="Single" and len(base["Options"])==1
                                and not any(k in base for k in ("Conditions","Condition"))
                                and not any(k in base["Options"][0] for k in ("Conditions","Condition")))
                    if always and r["sha256"]==needhash:
                        hits.append((gi,oi,r["member"]))
        if not hits:
            summary=summarize_shoes(meta,routes)
            choices="；".join(f"{r['group']} → {r['option']}" for r in summary[:12])
            raise UnmatchedCalibration(f"已按实际鞋槽模型识别 {len(routes)} 个候选：{choices}。"
                             "现有平足校准与包里的模型不匹配，未改包。需要对应的脚型和网格校准，不能靠改选项名解决。")
        require(len({h[0] for h in hits})==1,"同一校准在多个选项组命中，不能确定应追加到哪个组")
        for gi,oi,member in hits:
            require((gi,oi) not in used,"同一包选项命中多个平足校准，已停止")
            used.add((gi,oi));selected_groups.add(gi);work.append((v,gi,oi,member))
    require(len(selected_groups)==1,"候选分散在多个互相独立的组，不能安全追加")
    return meta["Groups"][next(iter(selected_groups))],work



def calibrated_variants(z, meta, ix, profile, profile_dir, scratch):
    require(isinstance(profile, dict) and isinstance(profile.get("variants"), list) and profile["variants"],
            "Invalid calibration profile.")
    if profile is YOI and not (TEXTOOLS.is_file() and DEVKIT.is_file() and
                               all((YOI_WORK / name).is_file() for name in ASSET_SHA)):
        # Public ZIPs omit private calibration assets. Never start a legacy
        # conversion which cannot finish; keep the ordinary geometry guards.
        raise UnmatchedCalibration("没有完整旧校准。")
    g, swaps = resolve_calibrated(z, meta, ix, profile)
    names = [o.get("Name") for o in g["Options"] if isinstance(o, dict)]
    payload = {}
    new_options = []
    for v,gi,oi,chosen in swaps:
        old = meta["Groups"][gi]["Options"][oi]
        game = norm(v["game"])
        source_info = ix[norm(chosen)]
        require(100 < source_info.file_size <= MAX_MODEL, "Unexpected source model size.")
        input_mesh = z.read(source_info)
        validate_model(input_mesh, v.get("source_sha256"), f"{old['Name']} source")
        if profile.get("pipeline") == "yoi_live":
            require(profile is YOI, "Only the built-in Yoi profile supports this live pipeline.")
            mesh = produce_live(input_mesh, v["calibration"], game, scratch / v["calibration"])
        else:
            mdl_path = (profile_dir / v["flat_mdl"]).resolve(strict=True)
            if not (mdl_path.is_file() and mdl_path.suffix.lower() == ".mdl" and 100 < mdl_path.stat().st_size <= MAX_MODEL):
                raise InputError(f"Missing or invalid local verified flat mesh: {mdl_path}")
            mesh = mdl_path.read_bytes()
            validate_model(mesh, v.get("flat_sha256"), f"{old['Name']} local flat mesh")
        new_name = old["Name"] + SUFFIX
        require(new_name not in names, f"Already present: {new_name!r}. Refusing a duplicate.")
        names.append(new_name)
        dst = f"flatfoot_gui/{len(new_options)+1:02d}/{game}"
        require(norm(dst) not in ix and norm(dst) not in payload, f"Output payload collides: {dst}.")
        o = copy.deepcopy(old)
        o.update(Name=new_name, Description=DESC)
        replace_file(o, game, dst)
        new_options.append(o)
        payload[norm(dst)] = (dst, mesh)
    return g, new_options, payload


def make(source, out, profile, profile_dir):
    source = source.resolve(strict=True)
    out = out.absolute()
    require(source.is_file() and source.suffix.lower() == ".pmp", "Input must be an existing .pmp file.")
    require(out.suffix.lower() == ".pmp", "Output filename must end in .pmp.")
    require(out.parent.is_dir(), "Output directory must already exist.")
    require(not os.path.lexists(out), f"Output already exists: {out}")
    require(out.resolve() != source, "Refusing to overwrite the source package.")
    conversion_label = profile.get("label")
    source_sha = digest(source)
    pending = None
    try:
        with ZipFile(source) as zin:
            ix = index(zin)
            original_meta = read_meta(zin, ix)
            references(original_meta, ix)
            meta = copy.deepcopy(original_meta)
            with tempfile.TemporaryDirectory(prefix="flat_build_", dir=out.parent) as work:
                try:
                    g, options, models = calibrated_variants(zin, meta, ix, profile, profile_dir, Path(work))
                except UnmatchedCalibration:
                    if profile is not YOI: raise
                    print("正在使用 NeoS／Rue 自动几何匹配。",flush=True)
                    g, options, models = automatic_neo(zin, meta, ix, source, Path(work)/"neo-auto")
                    conversion_label = "NeoS/Rue auto geometry"
            g["Options"].extend(options)
            meta["Name"] = str(meta.get("Name") or source.stem) + TITLE_SUFFIX
            if not manifest_files(zin,ix)[1] or "Identifier" in original_meta:meta["Identifier"] = str(uuid.uuid4())
            updates=manifest_updates(zin,ix,original_meta,meta)
            fd, p = tempfile.mkstemp(prefix=f".{out.stem}.", suffix=".pending", dir=out.parent)
            os.close(fd)
            pending = Path(p)
            stored = os.environ.get("FF14_BATCH_STAGE") == "1"
            def target_ent(ent):
                cp=copy.copy(ent)
                if stored: cp.compress_type=ZIP_STORED
                return cp
            with ZipFile(pending, "w", compression=ZIP_STORED if stored else ZIP_DEFLATED, compresslevel=4) as z:
                for ent in zin.infolist():
                    if norm(ent.filename.rstrip("/")) in updates:
                        continue
                    if ent.is_dir():
                        z.writestr(target_ent(ent), b"")
                    else:
                        with zin.open(ent) as fin, z.open(target_ent(ent), "w", force_zip64=ent.file_size >= 2**31) as fout:
                            shutil.copyfileobj(fin, fout, 1024*1024)
                for key,data in updates.items():
                    z.writestr(ix[key].filename,json.dumps(data,ensure_ascii=False,indent=2).encode("utf-8"))
                for name, data in models.values():
                    z.writestr(name, data)
            with ZipFile(pending) as z:
                out_ix = index(z)
                check = read_meta(z, out_ix)
                references(check, out_ix)
                require(check == meta, "Detailed manifest readback mismatch.")
                require(z.testzip() is None, "Output ZIP CRC verification failed.")
                for key, entry in ix.items():
                    if key not in updates:
                        other = out_ix.get(key)
                        require(other and other.CRC == entry.CRC and other.file_size == entry.file_size,
                                f"Existing asset changed: {entry.filename}.")
        require(source_sha == digest(source), "Source package changed during operation.")
        if os.name == "nt":
            os.rename(pending, out)  # Windows rename is exclusive, unlike POSIX rename.
        else:
            os.link(pending, out)  # Exclusive creation on POSIX.
            pending.unlink()
        pending = None
        print(json.dumps({
            "status": "ok", "profile": conversion_label, "source": str(source),
            "output": str(out), "source_sha256": source_sha, "output_sha256": digest(out),
            "new_options": [o["Name"] for o in options], "default_options_preserved": True,
            "game_fit_verified": False,
        }, ensure_ascii=False, indent=2), flush=True)
    finally:
        if pending is not None:
            pending.unlink(missing_ok=True)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("source", type=Path)
    p.add_argument("output", type=Path, nargs="?")
    p.add_argument("--profile", type=Path)
    p.add_argument("--recognize-only", action="store_true")
    p.add_argument("--recognize-auto", action="store_true")
    a = p.parse_args()
    try:
        # Explicit opt-in profiles are data only and never execute commands.
        profile = json_bytes(a.profile.read_bytes()) if a.profile else YOI
        if a.recognize_auto:
            with tempfile.TemporaryDirectory(prefix="neo-recognize-") as w, ZipFile(a.source) as z:
                ix=index(z); meta=read_meta(z,ix)
                print(json.dumps(automatic_neo(z,meta,ix,a.source,Path(w)/"neo-scan",scan=True),
                                 ensure_ascii=False,indent=2),flush=True)
            return 0
        if a.recognize_only:
            with ZipFile(a.source) as z:
                ix = index(z)
                meta = read_meta(z, ix)
                routes,_ = inspect_shoe_routes(z,meta,ix)
                status = {"routes": summarize_shoes(meta,routes)}
                try:
                    g, work = resolve_calibrated(z,meta,ix,profile)
                    status["calibrated_options"] = [meta["Groups"][gi]["Options"][oi].get("Name","") for _,gi,oi,_ in work]
                except InputError as e:
                    status["calibration_blocker"] = str(e)
                print(json.dumps(status,ensure_ascii=False,indent=2),flush=True)
            return 0
        require(a.output is not None,"需要指定输出文件；只识别可用 --recognize-only")
        make(a.source, a.output, profile, a.profile.resolve().parent if a.profile else ROOT)
    except (InputError, OSError, KeyError, TypeError, ValueError, BadZipFile, subprocess.SubprocessError, sqlite3.Error) as e:
        print(f"FLAT INPUT NOT SUPPORTED / STOPPED: {e}", file=sys.stderr, flush=True)
        return 2
    return 0


if __name__ == "__main__":
    if "--" in sys.argv and sys.argv[sys.argv.index("--") + 1:][:1] == ["--blender-stage"]:
        blender_stage(*map(Path, sys.argv[sys.argv.index("--") + 2:]))
    else:
        sys.exit(main())
