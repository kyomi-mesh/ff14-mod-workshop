"""通用双击入口。识别有明确证据的 FF14 鞋槽袜网格，调用正式膝窝脚本。"""
from collections import defaultdict
from contextlib import closing
from pathlib import Path
import argparse, json, os, re, subprocess, sys, tempfile, zipfile
import knee_relief as k
import flat_engine as manifests

HERE=Path(__file__).resolve().parent
TT = Path(os.environ.get("FF14_TEXTOOLS", "ConsoleTools.exe"))
SHOE=re.compile(r'^chara/equipment/e(\d{4})/model/c0201e\1_sho\.mdl$',re.I)
SOCK=re.compile(r'连裤袜|裤袜|丝袜|长袜|袜子|絲襪|長襪|襪子|stockings?|pantyhose|hosiery|tights|knee[ -]?high|タイツ|ストッキング|ニーソ',re.I)
NOT=re.compile(r'^(?:无|無|不穿|none|no[ _-]|without)|连衣裙|靴|boot',re.I)
DONE='膝窝1.0mm'
PWSH=Path(os.environ.get('SystemRoot',r'C:\Windows'))/'System32/WindowsPowerShell/v1.0/powershell.exe'
DIALOG=r"""
$ErrorActionPreference='Stop'
[Console]::OutputEncoding=[Text.UTF8Encoding]::new($false)
Add-Type -AssemblyName System.Windows.Forms
$f=New-Object System.Windows.Forms.OpenFileDialog
$f.Title='Select an unpatched FF14 .pmp'
$f.Filter='Penumbra Mod Package (*.pmp)|*.pmp'
$f.CheckFileExists=$true
$f.Multiselect=$false
if($f.ShowDialog() -eq [System.Windows.Forms.DialogResult]::OK){[Console]::WriteLine($f.FileName)}
"""
def choose_pmp():
    r=subprocess.run([str(PWSH),'-NoProfile','-STA','-Command',DIALOG],capture_output=True,check=True)
    name=r.stdout.decode('utf-8-sig').strip()
    return Path(name) if name else None

def collect(meta):
    ids=defaultdict(set)
    for g in meta['Groups']:
        v=g.get('Identifier')
        if g.get('Type')!='Imc' or not isinstance(v,dict) or v.get('EquipSlot')!='Feet' or v.get('ObjectType')!='Equipment':
            continue
        for opt in g.get('Options',[]):
            s=opt.get('Name',''); mask=opt.get('AttributeMask',0)
            if SOCK.search(s) and not NOT.search(s) and type(mask)==int and mask>0:
                for i in range(10):
                    if mask==1<<i: ids[int(v.get('PrimaryId',-1))].add('atr_sv_'+chr(97+i))
    mapped=defaultdict(set)
    scopes=[('默认',meta.get('DefaultData',{}))]
    for g in meta['Groups']:
        scopes.extend((f"{g.get('Name','')} → {o.get('Name','')}",o) for o in g.get('Options',[]))
    for label,o in scopes:
        for game,ent in o.get('Files',{}).items():
            game=game.lower().replace('\\','/')
            m=SHOE.fullmatch(game)
            if m: mapped[(game,ent.replace('\\','/'),int(m.group(1)))].add(label)
    return mapped,ids

def identify(z,meta,digest,temp):
    # 宵人形已有已核验的显式对应；其他 MOD 走实际材质、蒙皮和选项识别。
    p={}
    if p.get('source_sha256')==digest:
        return [(t,'宵人形已核验配置',True,'') for t in p['targets']],set()
    mapped,masks=collect(meta)
    if os.environ.get("FF14_KNEE_IGNORE_NEW_HOSIERY")=="1":
        mapped={k:v for k,v in mapped.items() if not k[1].casefold().startswith("hosiery_profile_addon/")}
    k.require(mapped,'没找到支持的 c0201 鞋槽模型。本工具没有尝试改其他槽位。')
    k.require(len(mapped)<=32,'鞋槽变体过多，请先为这个包准备专用配置。')
    candidates=[]; missing=set(); names=manifests.index(z); cache={}
    for index,((game,entry,ident),labels) in enumerate(sorted(mapped.items())):
        key=manifests.norm(entry)
        if key not in names or names[key].is_dir():
            raise ValueError(f'原包引用缺失：{entry}')
        info=names[key]
        entry=info.filename
        k.require(info.file_size<=40*1024*1024,'独立鞋槽模型过大，无法安全自动检查')
        mdl=temp/f'scan_{index}.mdl'; db=mdl.with_suffix('.db'); mdl.write_bytes(z.read(entry))
        print(f'检查鞋槽 {index+1}/{len(mapped)}：{", ".join(sorted(labels))}',flush=True)
        examples=[]
        k.unwrap(TT,mdl,db,game)
        cache[entry]={"db":db.name,"mdl_sha256":k.sha(mdl),"db_sha256":k.sha(db),"game_path":game}
        with closing(k.open_db(db)) as c:
            for mesh,name in c.execute('select m.mesh,a.name from meshes m join materials a using(material_id)'):
                name=name.lstrip('/').removesuffix('.mtrl')
                # 排除素体材质；只支持鞋槽原生装备材质，避免把其它绑定当袜子。
                if not re.search(r'(?:^|/)mt_[^/]*_sho_[a-z0-9]+$',name,re.I):continue
                attrs=set(re.findall(r'atr_sv_[a-j]\b',' '.join(x[0] or '' for x in c.execute('select attributes from parts where mesh=?',(mesh,)))))
                if c.execute('select 1 from shape_vertices where mesh=? limit 1',(mesh,)).fetchone():continue
                t={'entry':entry,'game_path':game,'mesh':mesh,'material':name,'forward_z':1}
                try:
                    _,stat=k.morph(c,mesh,k.DEFAULT_MM,t)
                except (ValueError,ZeroDivisionError):
                    continue
                strong=bool(attrs and attrs<=masks.get(ident,set()))
                info=f"网格 {mesh} / {name} / {stat['changed']['l']+stat['changed']['r']} 个膝后顶点"
                examples.append((t,', '.join(sorted(labels)),strong,info))
        if not examples:missing.add(entry)
        candidates.extend(examples)
    return candidates,missing,cache

def choose_targets(candidates,missing):
    k.require(candidates,'没有找到受双膝骨影响、可安全处理的鞋槽袜网格。没写任何文件。')
    if not missing and all(yes for _,_,yes,_ in candidates):
        print(f'已确认 {len(candidates)} 个独立袜网格，将按模型合并修复，不需要手输编号。',flush=True)
        return [t for t,_,_,_ in candidates]
    if missing:
        print(f'有 {len(missing)} 个鞋槽变体未找到支持的袜网格，不会修改它们。')
    print('有未确认的袜网格，只选择确定的项目。')
    for i,(t,label,confirmed,detail) in enumerate(candidates,1):
        print(f'{i}. {label} | {detail}'+(' | 袜子开关已对应' if confirmed else ' | 需人工确认'))
    for _ in range(3):
        print('请输入袜网格编号（例如 1,2,3 或 1-3；空白取消）。',flush=True)
        try:ans=input().strip()
        except EOFError:ans=""
        if not ans:return []
        try:
            ix=parse_numbers(ans,len(candidates))
        except ValueError as e:
            print("输入无效："+str(e)+"。请重输。",flush=True)
            continue
        return [candidates[i-1][0] for i in ix]
    k.require(False,'编号输入多次无效；未修改任何文件。')


def parse_numbers(text,count):
    items=re.split(r"[\s,，、;；]+",re.sub(r"\s*[-–—－]\s*","-",text.strip()))
    out=set()
    for item in items:
        x=re.fullmatch(r"([0-9]+)(?:-([0-9]+))?",item)
        if not x:raise ValueError("只填清单编号或范围，不带其他文字")
        a=int(x[1]);b=int(x[2] or x[1])
        if not 1<=a<=b<=count:raise ValueError("编号超出清单范围")
        out.update(range(a,b+1))
    return sorted(out)



def output_for(src):
    for i in range(1,1000):
        suffix='' if i==1 else f'_{i:02d}'
        p=src.with_name(src.stem+'_'+DONE+suffix+'.pmp')
        if not p.exists() and not p.with_suffix('.report.json').exists():return p
    raise ValueError('输出序号用尽')

def main():
    p=argparse.ArgumentParser()
    p.add_argument('source',type=Path,nargs='?')
    p.add_argument('--inspect-only',action='store_true')
    p.add_argument('--output','--test-output',dest='test_output',type=Path,help='输出新 PMP')
    a=p.parse_args()
    src=a.source if a.source else choose_pmp()
    if src is None:return 0
    src=src.resolve(strict=True)
    k.require(TT.is_file(),'找不到本机 ConsoleTools.exe，请更新入口的 TexTools 路径。')
    k.require(src.suffix.lower()=='.pmp' and not re.search(r'膝窝\s*1\.0\s*mm',src.stem,re.I),'请选择未修膝窝的 .pmp，不能在已经加工的版本上叠加。')
    digest=k.sha(src)
    with tempfile.TemporaryDirectory(prefix='knee_selector_') as td:
        temp=Path(td)
        with zipfile.ZipFile(src) as z:
            meta=manifests.read_meta(z,manifests.index(z))

            k.require(not re.search(r'膝窝\s*1\.0\s*mm',meta.get('Name',''),re.I),'源包已标记为 1.0 mm 修复版，停止叠加。')
            candidates,missing,db_cache=identify(z,meta,digest,temp)
        if a.inspect_only:
            for t,label,strong,detail in candidates:print('明确' if strong else '待确认',label,t['entry'],detail)
            print('未识别变体',len(missing),'候选',len(candidates))
            return 0
        targets=choose_targets(candidates,missing)
        if not targets:return 0
        dst=a.test_output or output_for(src)
        cfg={'axes':'X-left/Y-up/Z-forward; meters','test_name':meta.get('Name',src.stem)+'｜膝窝 1.0 mm',
             'source_sha256':digest,'targets':targets,'verified_preflight_db':db_cache}
        profile=temp/'auto_profile.json';profile.write_text(json.dumps(cfg,ensure_ascii=False),encoding='utf-8')
        print(f'将处理 {len(targets)} 个已选袜网格，默认 1.0 mm。输出：{dst}',flush=True)
        r=subprocess.run([sys.executable,str(HERE/'knee_relief.py'),str(src),str(dst),
                          '--profile',str(profile),'--textools',str(TT)])
        if r.returncode:raise ValueError('打包校验没通过，不要导入本次输出。')
    print('膝窝已完成，继续处理本批任务。' if os.environ.get('FF14_BATCH_STAGE')=='1' else f'\n完成，请导入：{dst}',flush=True)
    return 0

if __name__=='__main__':
    try:sys.exit(main())
    except (ValueError, OSError, KeyError, zipfile.BadZipFile, subprocess.CalledProcessError) as e:
        print(f'\n已停止：{e}',file=sys.stderr)
        sys.exit(1)
