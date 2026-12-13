"""FF14 袜面膝窝整片后拉：TexTools 解包、仅补丁坐标、回读、另存 PMP。Python 3.10+。"""
import argparse, copy, hashlib, json, math, os, sqlite3, struct, subprocess, tempfile, uuid, zipfile
from collections import defaultdict
from contextlib import closing
import flat_engine as manifests
from pathlib import Path

DEFAULT_MM = 1.0

def require(ok, msg):
    if not ok:
        raise ValueError(msg)

def sha(p):
    h=hashlib.sha256()
    with p.open('rb') as f:
        for chunk in iter(lambda:f.read(1048576),b''):
            h.update(chunk)
    return h.hexdigest()

def smooth(t):
    t=max(0.,min(1.,t))
    return t*t*(3.-2.*t)

def open_db(p):
    return sqlite3.connect(p.resolve().as_uri()+'?mode=ro',uri=True)

def unwrap(tool, mdl, db, game):
    r=subprocess.run([str(tool),'/unwrap',str(mdl),str(db),game],
                     cwd=tool.parent,stdout=subprocess.PIPE,stderr=subprocess.STDOUT)
    require(r.returncode==0 and db.is_file() and db.stat().st_size,
            'TexTools /unwrap 失败：'+r.stdout.decode('utf-8',errors='replace')[-3000:])

def morph(con, mesh, mm, cfg):
    names=dict(con.execute('select bone_id,name from bones where mesh=?',(mesh,)))
    knee=cfg.get('knee_bones',{'l':'j_asi_b_l','r':'j_asi_b_r'})
    require(set(knee)=={'l','r'} and set(knee.values())<=set(names.values()),'找不到左右膝骨，停止')
    sql='select part,vertex_id,position_x,position_y,position_z,'+','.join(
        f'bone_{i}_id,bone_{i}_weight' for i in range(1,9))+' from vertices where mesh=? order by part,vertex_id'
    rows=con.execute(sql,(mesh,)).fetchall()
    require(rows and all(math.isfinite(v) for row in rows for v in row[2:5]),'网格为空或位置无效')
    half=float(cfg.get('half_height_m',.057)); full=float(cfg.get('plateau_half_m',.017))
    require(0.<full<half<=.085,'膝窝过渡范围无效')
    front_sign=int(cfg.get('forward_z',1))
    require(front_sign in (-1,1),'必须明确前向：+Z 或 -Z')
    loc={}
    # 顶点位置与骨权重只用来定位，不给不同权重的接缝施加不同位移。
    for side,sign in (('l',1),('r',-1)):
        affected={}
        for row in rows:
            x,y,z=row[2:5]
            w=sum(weight or 0. for i,weight in zip(row[5::2],row[6::2]) if names.get(i)==knee[side])
            if w>.25 and x*sign>.02:
                affected[(x,y,z)]=max(w,affected.get((x,y,z),0.))
        require(len(affected)>=15,'膝骨影响顶点不足或左右约定不匹配：'+side)
        pool=[(p[1],w*w) for p,w in affected.items() if w>=max(affected.values())*.63]
        center=float(cfg.get('center_y_m',{}).get(side,sum(y*w for y,w in pool)/sum(w for y,w in pool)))
        require(.25<center<.70 and min(p[1] for p in affected)-.015<=center<=max(p[1] for p in affected)+.015,
                '中心与膝骨影响区域不符：'+side)
        # 分层求每个高度的前后中线；模型粗细变化时也不误选膝盖正面。
        spans=[]
        for j in range(13):
            level=center-half+2*half*j/12
            zz=[r[4]*front_sign for r in rows if r[2]*sign>.02 and abs(r[3]-level)<=.014]
            require(len(zz)>=8,'膝部网格覆盖不足：'+side)
            lo,hi=min(zz),max(zz)
            require(.03<hi-lo<.25,'膝部尺度或坐标轴和预设不符')
            spans.append(((lo+hi)/2.,(hi-lo)/2.))
        loc[sign]=(center,spans)
    selected={}; stats={'l':0,'r':0}; cache={}; MAX=0.
    for row in rows:
        p,vid,x,y,z=row[:5];sign=1 if x>0 else -1
        if abs(x)<=.02:continue
        center,spans=loc[sign]; dy=abs(y-center)
        if dy>=half:continue
        f=(y-center+half)/(2*half)*12; j=max(0,min(11,int(f))); t=f-j
        mid,radius=(spans[j][k]*(1-t)+spans[j+1][k]*t for k in (0,1))
        posterior=(mid-z*front_sign)/radius
        weight=smooth((half-dy)/(half-full))*smooth(posterior/.68)
        dz=-front_sign*(mm/1000.)*weight
        if abs(dz)<.00000005:continue
        old=struct.pack('<3f',x,y,z); new=struct.pack('<3f',x,y,z+dz)
        if old==new:continue
        require(old not in cache or cache[old]==new,'接缝位置不一致')
        cache[old]=new; selected[(mesh,p,vid)]=(old,new)
        MAX=max(MAX,abs(struct.unpack_from('<f',new,8)[0]-z)*1000.)
        stats['l' if sign>0 else 'r']+=1
    require(min(stats.values())>=8 and sum(stats.values())<len(rows)*.3,'选区过小或过大')
    return selected,{'centers_y_m':{'l':loc[1][0],'r':loc[-1][0]},'changed':stats,'max_mm':MAX}

def patch(raw, edits):
    # Loose MDL v5/v6 的 LOD0 顶点范围；匹配计数与实际 mesh/part/vertex 之后还须回读确认。
    require(len(raw)>68 and raw[:2] in (b'\x05\x00',b'\x06\x00'),'不支持的 MDL 文件头')
    start=struct.unpack_from('<I',raw,16)[0]; end=start+struct.unpack_from('<I',raw,40)[0]
    require(68<start<end<=len(raw),'MDL LOD0 顶点范围不合法')
    patterns=defaultdict(list)
    for old,new in edits.values():patterns[old].append(new)
    updates={}
    for old, news in patterns.items():
        require(all(n==news[0] for n in news),'同坐标记录位移冲突')
        pos=start; found=[]
        while True:
            pos=raw.find(old,pos,end)
            if pos<0:break
            found.append(pos);pos+=1
        require(len(found)==len(news),'位置记录不唯一，拒绝猜测或跨部件写入')
        for at in found:
            require(at not in updates,'重复位置记录')
            updates[at]=news[0]
    out=bytearray(raw); stop=start
    for at,new in sorted(updates.items()):
        require(at>=stop,'位置记录重叠')
        out[at+8:at+12]=new[8:12];stop=at+12
    return bytes(out)

def verify(a,b,edits):
    sql='select * from vertices order by mesh,part,vertex_id'
    names=[d[0] for d in a.execute(sql).description]
    k=[names.index(v) for v in ('mesh','part','vertex_id')]
    q=[names.index('position_'+x) for x in 'xyz']
    other=[i for i in range(len(names)) if i not in q]
    seen=set()
    for x,y in zip(a.execute(sql),b.execute(sql),strict=True):
        ident=tuple(x[i] for i in k)
        require(all(x[i]==y[i] for i in other),'非位置字段有变化')
        p=struct.pack('<3f',*(x[i] for i in q))
        dest=struct.pack('<3f',*(y[i] for i in q))
        if ident in edits:
            require(edits[ident]==(p,dest),'修改的顶点或幅度与计划不符');seen.add(ident)
        else:require(p==dest,'非目标顶点发生移动')
    require(seen==set(edits),'部分计划顶点未写入')
    for t in ('indices','parts','shapes','shape_vertices','bones','meshes'):
        if a.execute("select 1 from sqlite_master where name=?",(t,)).fetchone():
            require(a.execute(f'select * from {t}').fetchall()==b.execute(f'select * from {t}').fetchall(),
                    t+' 回读不一致')

def group_targets(targets):
    require(isinstance(targets,list) and targets,'没有要修复的袜网格')
    grouped={}
    slots=set()
    for t in targets:
        entry=manifests.norm(t['entry']); mesh=int(t['mesh'])
        game=manifests.norm(t['game_path'])
        require(mesh>=0 and (entry,mesh) not in slots,'目标网格重复或无效')
        slots.add((entry,mesh))
        bundle=grouped.setdefault(entry,{"game":game,"targets":[]})
        require(game==bundle["game"],"同一个模型被不同的游戏鞋槽共用，不能安全合并")
        bundle["targets"].append(t)
    return grouped


def combined_edits(con,targets,mm):
    edits={};stats=[]
    for t in targets:
        mesh=int(t['mesh'])
        material=con.execute('select a.name from meshes m join materials a using(material_id) where m.mesh=?',(mesh,)).fetchone()
        require(material and material[0].lstrip('/').removesuffix('.mtrl')==t['material'],'目标网格材质不匹配')
        require(not con.execute('select 1 from shape_vertices where mesh=? limit 1',(mesh,)).fetchone(),'目标带形态记录，需另行处理')
        delta,stat=morph(con,mesh,mm,t)
        require(not edits.keys() & delta.keys(),'同一个顶点被多次编辑')
        edits.update(delta)
        stats.append(dict(mesh=mesh,**stat))
    return edits,stats


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('source',type=Path,help='源 PMP，永不覆盖')
    p.add_argument('output',type=Path,help='输出新的 PMP')
    p.add_argument('--profile',required=True,type=Path)
    p.add_argument('--textools',required=True,type=Path,help='ConsoleTools.exe')
    p.add_argument('--mm',default=DEFAULT_MM,type=float)
    p.add_argument('--work',type=Path,help='验证产物目录，须不存在；省略则使用临时目录')
    a=p.parse_args()
    require(math.isfinite(a.mm) and 0<a.mm<=1.5,'允许的整片试跑幅度：>0 至 1.5 mm')
    src=a.source.resolve(strict=True); dst=a.output.resolve(); tool=a.textools.resolve(strict=True)
    report=dst.with_suffix('.report.json')
    require(src.suffix.lower()==dst.suffix.lower()=='.pmp' and dst!=src and not dst.exists() and not report.exists(),'必须指定未存在的新 PMP')
    cfg=json.loads(a.profile.read_text(encoding='utf-8-sig'))
    require(cfg.get('axes')=='X-left/Y-up/Z-forward; meters','必须确认 TexTools 坐标与单位')
    grouped=group_targets(cfg['targets'])
    digest=sha(src)
    require(cfg.get('source_sha256',digest)==digest,'源包与配置核验值不符')
    dst.parent.mkdir(parents=True,exist_ok=True)
    if a.work:
        wp=a.work.resolve();wp.mkdir(parents=True,exist_ok=False)
    with tempfile.TemporaryDirectory(prefix='ff14_knee_',dir=wp if a.work else None) as tmp:
        tmp=Path(tmp)
        notes=[]; replacements={}
        with zipfile.ZipFile(src) as z:
            names=set(z.namelist());require(len(names)==len(z.infolist()),'源 ZIP 有重名')
            header=json.loads(z.read('meta.json'))
            meta=manifests.read_meta(z,manifests.index(z))
            ix=manifests.index(z)
            paths={manifests.norm(v) for o in manifests.containers(meta) for v in o.get('Files',{}).values()}
            manifests.references(meta,ix)
            for i,(key,job) in enumerate(grouped.items()):
                require(key in paths and key.endswith('_sho.mdl'),'未匹配到实际鞋槽选项')
                ent=ix[key].filename; game=job['game']
                before=tmp/f'{i}_before.mdl'; after=tmp/f'{i}_after.mdl'
                bdb=before.with_suffix('.db'); adb=after.with_suffix('.db')
                raw=z.read(ent)
                cached=cfg.get('verified_preflight_db',{}).get(ent)
                if cached:
                    root=a.profile.resolve(strict=True).parent
                    cand=(root/cached["db"]).resolve(strict=True)
                    require(cand.parent==root and cand.suffix==".db" and hashlib.sha256(raw).hexdigest()==cached["mdl_sha256"] and
                         sha(cand)==cached["db_sha256"] and manifests.norm(cached["game_path"])==game,"预检数据库与源模型不匹配")
                    bdb=cand
                    print("复用预检模型："+ent,flush=True)
                else:
                    before.write_bytes(raw); unwrap(tool,before,bdb,game)
                with closing(open_db(bdb)) as c:
                    edits,stats=combined_edits(c,job['targets'],a.mm)
                    after.write_bytes(patch(raw,edits));unwrap(tool,after,adb,game)
                    with closing(open_db(adb)) as v:verify(c,v,edits)
                replacements[ent]=after.read_bytes()
                if a.work:
                    import shutil
                    shutil.copyfile(bdb,wp/f'{i}_before.db');shutil.copyfile(adb,wp/f'{i}_after.db')
                notes.extend({'entry':ent,**stat} for stat in stats)
                print(ent,stats,flush=True)
            if cfg.get('test_name'):
                header['Name']=cfg['test_name']
                if 'Identifier' in header or 'Groups' in header:header['Identifier']=str(uuid.uuid4())
                replacements['meta.json']=json.dumps(header,ensure_ascii=False,indent=2).encode()
            fd,pending=tempfile.mkstemp(prefix='.knee_',suffix='.pending',dir=dst.parent);os.close(fd)
            try:
                with zipfile.ZipFile(pending,'w') as out:
                    out.comment=z.comment
                    for info in z.infolist():
                        payload=replacements[info.filename] if info.filename in replacements else z.read(info)
                        cp=copy.copy(info)
                        if os.environ.get('FF14_BATCH_STAGE')=='1':cp.compress_type=zipfile.ZIP_STORED
                        out.writestr(cp,payload)
                with zipfile.ZipFile(pending) as out:
                    require(out.testzip() is None and names==set(out.namelist()),'输出 ZIP 损坏或条目不全')
                    for info in z.infolist():
                        if info.filename not in replacements:
                            require(out.getinfo(info.filename).CRC==info.CRC,'包内未选资源发生变化')
                require(sha(src)==digest and not dst.exists(),'原包已变化或目标已存在；不提交')
                # 专用于 Windows 本地 TexTools；os.rename 不覆盖已有目标。
                require(os.name=='nt','当前导出流程只在 Windows 上启用')
                os.rename(pending,dst)
            finally:
                if os.path.exists(pending):os.unlink(pending)
    with report.open('x',encoding='utf-8') as f:
        json.dump({'source':str(src),'source_sha256':digest,'output':str(dst),'output_sha256':sha(dst),
                   'base_mm':a.mm,'pose_verified':False,'targets':notes},f,ensure_ascii=False,indent=2)
    print(dst,flush=True)

if __name__=='__main__':
    main()
