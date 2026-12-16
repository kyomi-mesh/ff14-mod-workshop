"""FF14 Workshop v2: one selection, one publish directory, at most one final compressed PMP."""
import argparse, copy, hashlib, json, os, shutil, stat, subprocess, sys, tempfile, uuid, zipfile
from contextlib import contextmanager
if sys.version_info < (3, 11):
    print("已停止：该 Blender 附带的 Python 版本过旧，需要 3.11 或更新。请在配套软件设置里选更新的完整 Blender。", file=sys.stderr)
    sys.exit(1)
import flat_engine as manifests
from pathlib import Path

HERE=Path(__file__).resolve().parent
ORDER=("texture","flat","knee","heel")
LABEL={"texture":"母模重做","flat":"追加平足","knee":"修膝窝","heel":"平足袜适配高跟鞋"}
SCRIPT={"texture":"texture_engine.py","flat":"flat_engine.py","knee":"select_mod.py","heel":"reverse_auto_entry.py"}
TT = Path(os.environ.get("FF14_TEXTOOLS", "ConsoleTools.exe"))
BLENDER = Path(os.environ.get("FF14_BLENDER", "blender.exe"))
DONOR=None

def need(ok,msg):
    if not ok:raise ValueError(msg)
def file(p,label):
    need(p is not None and p.is_file(),"缺少"+label+("："+str(p) if p else "，请选择文件"))
    return p.resolve()
def sha(p):
    with p.open("rb") as f:return hashlib.file_digest(f,"sha256").hexdigest()

def bundle(src,dst,base):
    """Temporary archives are stored; compress only at the single public output."""
    with zipfile.ZipFile(src) as z,zipfile.ZipFile(dst,"x",zipfile.ZIP_DEFLATED,compresslevel=4) as out:
        out.comment=z.comment
        for entry in z.infolist():
            info=copy.copy(entry);info.compress_type=zipfile.ZIP_DEFLATED;info._compresslevel=4
            if entry.is_dir():out.writestr(info,b"")
            else:
                with z.open(entry) as a,out.open(info,"w",force_zip64=entry.file_size>=2**31) as b:
                    shutil.copyfileobj(a,b,1024*1024)
    with zipfile.ZipFile(dst) as a,zipfile.ZipFile(src) as b,zipfile.ZipFile(base) as o:
        before=b.infolist(); after=a.infolist()
        need([(e.filename,e.CRC,e.file_size) for e in before]==[(e.filename,e.CRC,e.file_size) for e in after],"成品压缩回读不同")
        need(a.testzip() is None and set(o.namelist())<=set(a.namelist()),"成品包损坏或遗失了原资源")
        ix=manifests.index(a)
        manifests.references(manifests.read_meta(a,ix),ix)

def is_reparse_point(path):
    # is_junction() was only added in Python 3.12. Reject all Windows reparse points
    # using lstat so Blender's Python 3.11 can safely do the same cleanup.
    attrs = getattr(path.lstat(), "st_file_attributes", 0)
    return bool(attrs & stat.FILE_ATTRIBUTE_REPARSE_POINT)

@contextmanager
def staging_directory(parent):
    parent=parent.resolve(strict=True)
    if os.name!="nt":
        with tempfile.TemporaryDirectory(prefix=".ff14_staging_",dir=parent) as temp:
            yield Path(temp)
        return
    # Python 3.13's TemporaryDirectory uses 0700, which sets a protected Windows DACL.
    # The selected parent is already the requested publication scope. Let normal
    # Windows inheritance apply so a renamed result retains the same access.
    child=parent/(".ff14_staging_"+uuid.uuid4().hex)
    os.mkdir(child,mode=0o777)
    try:
        yield child
    finally:
        if child.exists():
            if child.resolve()!=child or child.parent!=parent or child.is_symlink() or is_reparse_point(child):
                raise OSError("临时目录已被替换，未自动清理。")
            shutil.rmtree(child)


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("source",type=Path);p.add_argument("output",type=Path)
    p.add_argument("--steps",required=True)
    p.add_argument("--donor-body",choices=("neo","rue"))
    p.add_argument("--target-body",choices=("neo","rue"))
    p.add_argument("--reverse-profile",type=Path)
    for label in ("mother","texture-profile","flat-profile","donor"):
        p.add_argument("--"+label,type=Path)
    a=p.parse_args()
    src=file(a.source,"源包");dest=a.output.resolve()
    need(src.suffix.lower()==".pmp","输入必须是 PMP")
    need(dest.parent.is_dir() and not dest.exists(),"输出必须是未存在的子目录")
    steps=a.steps.split(",")
    need(steps and all(s in ORDER for s in steps) and len(steps)==len(set(steps)),"操作选择无效")
    calibrated_reorder=bool(a.reverse_profile and "heel" in steps and "knee" in steps)
    chosen=[s for s in (("texture","flat","heel","knee") if calibrated_reorder else ORDER) if s in steps]
    for s in chosen:file(HERE/SCRIPT[s],LABEL[s]+"脚本")
    if any(s in chosen for s in ("knee","texture")):file(TT,"TexTools（修膝窝／母模重做）")
    if any(s in chosen for s in ("texture","flat","heel")):file(BLENDER,"Blender")
    if "texture" in chosen:file(a.mother,"母模")
    if "heel" in chosen:
        need(a.donor_body and a.target_body,"须分别确认 MOD A、MOD B 所用的工程素体")
        need(a.donor_body==a.target_body,"禁止混换工程素体：NeoS 只能配 NeoS，Rue 只能配 Rue")
        file(a.donor,"MOD A：平足袜源包")
        need(a.donor.resolve()!=src,"MOD A 和 MOD B 必须分别选择确切的两个源包")
        if a.reverse_profile is not None:file(a.reverse_profile,"平足转高跟校准配置")
    for s,pth in (("flat",a.flat_profile),("texture",a.texture_profile)):
        if s in chosen and pth is not None:file(pth,LABEL[s]+"配置")
    with zipfile.ZipFile(src) as z:
        need("meta.json" in z.namelist(),"源包缺少 meta.json")
    initial=sha(src)
    env=dict(os.environ,PYTHONUTF8="1",PYTHONUNBUFFERED="1",PYTHONDONTWRITEBYTECODE="1",FF14_BATCH_STAGE="1")
    reports=[]
    with staging_directory(dest.parent) as temp:
        temp=Path(temp); pub=temp/"result";pub.mkdir()
        last=src
        for n,s in enumerate(chosen,1):
            print(f"[{n}/{len(chosen)}] {LABEL[s]}：开始",flush=True)
            cmd=[sys.executable,str(HERE/SCRIPT[s])]
            if s=="texture":
                nextfile=pub/"母模重做预览"
                cmd.extend((str(src),str(nextfile),"--mother",str(a.mother)))
                if a.texture_profile:cmd.extend(("--profile",str(a.texture_profile)))
                expected=lambda:(nextfile/"texture_preview.blend").is_file()
            else:
                nextfile=temp/f"stage_{n}_{s}.pmp"
                cmd.append(str(last))
                if s=="knee":cmd.extend(("--output",str(nextfile)))
                else:cmd.append(str(nextfile))
                if s=="flat" and a.flat_profile:cmd.extend(("--profile",str(a.flat_profile)))
                if s=="heel":
                    cmd.extend(("--body",a.donor_body,"--donor",str(a.donor)))
                    if a.reverse_profile:cmd.extend(("--profile",str(a.reverse_profile)))
                expected=nextfile.is_file
            child_env=env.copy()
            child_env.pop("FF14_KNEE_IGNORE_NEW_HOSIERY",None)
            if calibrated_reorder and s=="knee":
                child_env["FF14_KNEE_IGNORE_NEW_HOSIERY"]="1"
            r=subprocess.run(cmd,cwd=HERE,env=child_env)
            need(r.returncode==0 and expected(),LABEL[s]+"未完成或已取消。本次不发布部分成品。")
            if s!="texture":
                last=nextfile
                for suffix in (".report.json",".blend"):
                    item=nextfile.with_suffix(suffix)
                    if item.is_file():shutil.copyfile(item,pub/(LABEL[s]+suffix))
            reports.append(dict(operation=s,label=LABEL[s],status="verified_output"))
        artifact=None
        if last!=src:
            artifact=src.stem+"_加工版.pmp"
            print("将已验证结果一次压缩写入成品 PMP……",flush=True)
            bundle(last,pub/artifact,src)
        need(sha(src)==initial,"运行时原包变化；不交付")
        (pub/"任务报告.json").write_text(json.dumps({"source":str(src),"source_sha256":initial,"steps":reports,
            "pmp":artifact,"母模说明":"仅 Blender 预览和贴图，不并入游戏 PMP" if "texture" in chosen else None},
            ensure_ascii=False,indent=2),encoding="utf-8")
        need(not dest.exists(),"输出名已被占用；不覆盖")
        # Same filesystem on Windows: one rename exposes the validated output folder.
        os.rename(pub,dest)
    print("完成："+str(dest),flush=True)

if __name__=="__main__":
    try:main()
    except (ValueError,KeyError,OSError,zipfile.BadZipFile,subprocess.SubprocessError) as e:
        print("已停止："+str(e),file=sys.stderr,flush=True)
        sys.exit(1)
