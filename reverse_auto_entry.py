"""GUI reverse route: known preset or read-only calibrated auto-recognition."""
import argparse,hashlib,json,os,subprocess,sys,tempfile,zipfile
from pathlib import Path
import reverse_engine as core
HERE=Path(__file__).resolve().parent
def main():
 p=argparse.ArgumentParser()
 p.add_argument("source",type=Path);p.add_argument("output",type=Path)
 p.add_argument("--donor",type=Path,required=True);p.add_argument("--body",choices=("neo","rue"),default="neo")
 p.add_argument("--profile",type=Path);p.add_argument("--recognize-only",action="store_true")
 a=p.parse_args()
 b=a.source.resolve(strict=True);d=a.donor.resolve(strict=True);o=a.output.resolve()
 core.check(b!=d and b.suffix.lower()==d.suffix.lower()==".pmp","请分别选择 A 袜源包和 B 高跟包")
 def worker(cfg):
  cmd=[sys.executable,str(HERE/"reverse_engine.py"),str(b),str(o),"--donor",str(d),"--body",a.body]
  if cfg:cmd.extend(("--profile",str(cfg)))
  return subprocess.run(cmd,cwd=HERE).returncode
 if not a.recognize_only:
  with zipfile.ZipFile(b) as target:
   meta=json.loads(target.read("meta.json"))
   core.check(isinstance(meta,dict) and isinstance(meta.get("Groups"),list),
              "目标高跟包 B 的选项为分离格式或缺少分组选项；此功能目前需要内嵌 Groups 格式。不是配套软件设置问题。")
 if a.profile and not a.recognize_only:return worker(a.profile)
 core.check(a.body=="neo","Rue 未实测；当前没有可自动核对的 Rue 工程脚型。不会改用 NeoS。")
 with tempfile.TemporaryDirectory(prefix="ff14_auto_pair_") as tmp:
  tmp=Path(tmp);path=tmp/"choices.json"
  print("正在读取 A 的脚槽袜子、B 的鞋体和 NeoS 工程脚型……",flush=True)
  chk=subprocess.run([str(core.BLENDER),"-b","--factory-startup","--disable-autoexec","--python-exit-code","1","--python",str(HERE/"reverse_auto_scan.py"),"--",str(d),str(b),str(path)],
          cwd=core.BLENDER.parent,capture_output=True,timeout=180,creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0))
  logs=(chk.stdout+chk.stderr).decode("utf-8",errors="replace")
  reason=[l.split("FF14_AUTO_STOP: ",1)[1] for l in logs.splitlines() if "FF14_AUTO_STOP: " in l]
  core.check(chk.returncode==0 and path.is_file(),reason[-1] if reason else "识别未完成："+logs[-1800:])
  choices=json.loads(path.read_text(encoding="utf-8"))["choices"]
  if a.recognize_only:
   for opt in choices:print(opt["description"])
   print(f"已识别 {len(choices)} 种配对，未写任何成品。");return 0
  if len(choices)==1:i=0
  else:
   print("确认到多种可用搭配：",flush=True)
   for k,choice in enumerate(choices,1):print(str(k)+". "+choice["description"],flush=True)
   print("GUI_CHOICE_REQUIRED：请选择上面一个编号。空白提交取消。",flush=True)
   try:s=input().strip()
   except EOFError:s=""
   if not s:print("已取消，不生成新包。");return 2
   core.check(s.isdecimal() and 1<=int(s)<=len(choices),"候选编号无效，不生成新包")
   i=int(s)-1
  p=choices[i]
  print("已确认："+p["description"],flush=True)
  generated=tmp/"auto_profile.json"
  generated.write_text(json.dumps(p["profile"],ensure_ascii=False),encoding="utf-8")
  return worker(generated)

if __name__=="__main__":
 try:sys.exit(main())
 except (ValueError,KeyError,OSError,zipfile.BadZipFile,subprocess.SubprocessError) as e:
  print("已停止："+str(e),file=sys.stderr,flush=True);sys.exit(1)
