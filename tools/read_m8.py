"""Strict M8 v1/v2 log validator and independent sparse JPEG/LUT check."""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import struct

from read_probe_ml import checksum,FIELDS,FLAGS
W,H=4176,2784
GAP=20668416
V1_SIZE=91136
SIZE=104448
JOBS=('status index ownership before after pre_return returned base stmia_write_us copy_us '
      'lut_us write_us rows elapsed_us queue_us orig_encode_us submits completions rc '
      'bench_bytes borrow_us return_us commit_us codec_ok error return_attempts callback '
      'descriptor reserved0 reserved1 timeout event_bits').split()
STATUS=['未触发','已发布','池 8 余量不足','池锁或元数据异常','时钟或排队超限','微基准超限',
        '处理超时回退','提交参数变化或未提交','编码结果异常','未确认 DMA 完成','非同步入口','布局不匹配']
OWNERSHIP=['未借','在用','已还','待还','隔离']
TABLE_HASH='4da7652da5c021674cbc0f7b305db3b2acb73c65eba2995811ab5173440645dc'


def require(ok,what):
    if not ok:
        raise ValueError(what)


def row(v):
    require(checksum(v[:27])==v[27] and v[1] in (0x42181801,0x42181803),'行校验或消息错误')
    r=dict(zip(FIELDS,v))
    f=v[14]
    require(not f&~127 and bool(f&64)==(v[24]>=1000) and (f&32 or v[23]),'行标志或时钟异常')
    if not f&1:
        _,_,mode,w,h,sy,sc,y,uv,gap,span,active=v[:12]
        require(mode==1 and 0<w<=min(sy,sc) and max(sy,sc)<=16384 and 0<h<=8192
                and y and gap==uv-y>=sy*h and span==gap+sc*h and y+span<2**32
                and active==(sy+sc)*h,'行跨度或平面偏移不符')
    if f&6:
        r['pool1_free']=r['pool1_max']=None
    else:
        require(v[13]<=v[12]<=26214400,'池 1 计数异常')
    for pool,k,bit in ((8,16,8),(9,19,16)):
        p=f'pool{pool}_'
        if f&bit:
            for field in ('total','free','used','reclaim'):
                r[p+field]=None
        else:
            require(v[k]==3 and v[k+1]+v[k+2]<=3,'固定池计数异常')
            r[p+'used']=3-v[k+1]
    r['issues']=[s for bit,s in FLAGS.items() if bit&f]
    r['kind']={(W,H):'M',(5568,3712):'L'}.get((v[3],v[4]),'preview')
    return r


V2_JOBS=[{'codec_ok':'codec_status','reserved0':'codec_valid','reserved1':'codec_bytes'}.get(k,k) for k in JOBS]
DETAIL=('admission configs final_y final_uv redirected setup_us pool8_us pool9_us pool1_us tail_us '
        'queued_lo queued_hi hook_lo hook_hi bind_lo bind_hi msg_ptr desc_ptr done codec_valid '
        'codec_status codec_bytes event_bits failed_attempts first_failure heap_nodes paired detail_hash').split()
REASONS=['预览','首个 M，见主审计','首次资格已消费','提前调用','L 只读','消息类型不符']


def annotate(r,d):
    require(len(d)==28 and checksum(d[:27])==d[27],'扩展记录校验失败')
    x=dict(zip(DETAIL,d))
    require(d[0]<len(REASONS) and d[4] in (0,1) and d[19] in (0,1) and d[26] in (0,1)
            and d[18]<=d[1] and d[23]<=d[18],'配置或完成计数异常')
    require((d[0] in (1,2,3,5))==(r['kind']=='M') and (d[0]==4)==(r['kind']=='L'),'准入原因不符')
    require(not d[4] or d[0]==1,'非首张发生地址替换')
    if d[1] and not d[4]:
        require((d[2],d[3])==(r['src_y'],r['src_uv']),'透传指针不一致')
    if d[19]:
        require(d[1]==d[18]>0 and d[22]&1,'缺失完成事件')
    x['reason']=REASONS[d[0]]
    for k in ('hook','bind','queued'):
        x[k+'_us']=x[k+'_lo']+(x[k+'_hi']<<32)
    x['queue_us']=x['hook_us']-x['queued_us'] if d[26] else None
    x['unattributed_us']=r['probe_us']-sum(d[5:10])
    require(x['unattributed_us']>=0 or r['flags']&32,'探针分项超过总量')
    x['slowest_probe_stage']=max(('setup_us','pool8_us','pool9_us','pool1_us','tail_us','unattributed_us'),key=x.get)
    x['pointer_check']='无配置证据' if not d[1] else ('已替换' if d[4] else '原指针')
    r['detail']=x
    return r


def text_fields(log,version):
    prefix=b'S=01\r\nM82 ' if version==2 else b'S=01\r\nM8 '
    require(log.startswith(prefix) and log.endswith(b'\r\n'),'WL.LOG 版本或行尾异常')
    if version==2:
        chars=b'ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-_'
        data=log[len(prefix):-2]
        require(len(data) in (222,558,894) and all(c in chars for c in data),'M82 文本长度或字符异常')
        words=[sum(chars.index(c)<<(30-i*6) for i,c in enumerate(data[k:k+6])) for k in range(0,len(data),6)]
        require(max(words)<2**32,'M82 整数越界')
        return words
    fields=log[len(prefix):-2].split(b' ')
    step=28
    require(len(fields) in (37,37+step,37+2*step) and all(len(x)==8 and all(c in b'0123456789ABCDEF' for c in x)
                                              for x in fields),'WL.LOG 字段格式异常')
    return [int(x,16) for x in fields]


def text_only(log):
    version=2 if log.startswith(b'S=01\r\nM82 ') else 1
    v=text_fields(log,version)
    rows=[]
    for k in range(37,len(v),56 if version==2 else 28):
        r=row(v[k:k+28])
        rows.append(annotate(r,v[k+28:k+56]) if version==2 else r)
    return dict(version=version,warning='仅文本备份，无法核对全包及抽样像素，不作发布或借还验收',
                unverified_job=dict(zip(V2_JOBS if version==2 else JOBS,v[5:37])),rows=rows)


def stripes(raw,j):
    bands=list(struct.iter_unpack('<4I',raw[93184:104320]))
    out={}
    for i,name in enumerate(('copy_us','lut_us','write_us','sample_us')):
        times=[x[i] for x in bands]
        if i<3:
            require(sum(times)==j[name],'条带累计与审计不一致')
        done=times[:j['rows']//4]
        if done:
            order=sorted(done)
            out[name]=dict(median=order[len(done)//2],p95=order[(95*len(done)-1)//100],
                           peak=max(done),slowest_row=4*done.index(max(done)),
                           quarters=[sum(times[k:k+174]) for k in range(0,696,174)])
    return out


def parse(raw,log):
    require(len(raw) in (SIZE,V1_SIZE),'M8.BIN 长度异常')
    v=struct.unpack(f'<{len(raw)//4}I',raw)
    n=v[3]
    new=len(raw)==SIZE
    version=2 if new else 1
    require(v[:3]==(0x3256384d if new else 0x3156384d,version,len(raw)) and 1<=n<=16 and (n==16 or v[4]==0),'头或条数异常')
    require(checksum(v[:7])^checksum(v[8:])==v[7] and not any(v[40:64]) and
            not any(v[64+28*n:512]),'整包校验或保留区异常')
    if new:
        require(not any(raw[91136+n*112:93184]) and not any(raw[104320:]),'扩展保留区异常')
    j=dict(zip(V2_JOBS if new else JOBS,v[8:40]))
    require(j['status']<len(STATUS) and j['ownership']<len(OWNERSHIP),'状态码异常')
    rows=[]
    flags=0
    seen=set()
    expected=list(v[3:40])
    for i in range(n):
        rec=v[64+i*28:92+i*28]
        r=row(rec)
        require(r['seq']==i+1,'序号不连续')
        flags|=r['flags']
        rows.append(r)
        if new:
            pos=91136//4+28*i
            detail=v[pos:pos+28]
            annotate(r,detail)
            if r['kind'] in ('M','L') and len(expected)<37+112:
                expected.extend(rec+detail)
        elif r['kind'] in ('M','L') and r['kind'] not in seen:
            expected.extend(rec)
            seen.add(r['kind'])
    require(text_fields(log,version)==expected,'WL.LOG 和 M8.BIN 不匹配')
    require(flags==v[5] and max(r['probe_us'] for r in rows)==v[6],'摘要不匹配')
    require(j['rows']<=H and not j['rows']%4 and j['bench_bytes'] in (0,W,2*W),'行数或基准长度异常')
    if j['index']:
        require(j['index']<=n,'M 序号越界')
        m=rows[j['index']-1]
        require(m['kind']=='M' and m['orig_encode_us']==j['orig_encode_us'] and
                m['result']==j['rc'],'M 对应事件错误')
    if new:
        require([x['seq'] for x in rows if x['detail']['admission']==1]==([j['index']] if j['index'] else []),'首张准入错误')
        if j['submits']:
            require(j['index'] and m['detail']['redirected'] and m['detail']['configs']==j['submits']
                    and m['detail']['done']==j['completions'] and m['detail']['final_y']==j['base']
                    and m['detail']['final_uv']==j['base']+GAP,'私有指针或提交记录不符')
    if new:
        require(bool(j['index'])==bool(j['status']),'主审计序号或状态不符')
        require(j['codec_valid'] in (0,1) and j['completions']<=j['submits'],'完成标记错误')
        if j['index']:
            require(m['detail']['redirected']==int(bool(j['submits'])),'重定向状态不符')
            if j['status']==1:
                require(m['detail']['paired'] and m['detail']['queue_us']==j['queue_us']
                        and m['detail']['desc_ptr']==j['descriptor'],'消息与排队记录不一致')
    if j['status']==1:
        if new:
            require(j['index'] and j['codec_valid']==1 and j['codec_status']==0 and j['codec_bytes']>0
                    and j['event_bits']==1 and all(m['detail'][key]==j[key] for key in
                    ('codec_valid','codec_status','codec_bytes','event_bits')),'无有效成功结果')
        else:
            require(j['codec_ok']==1,'旧版状态不符')
        require(j['index'] and m['y_stride']==m['uv_stride']==4224 and m['uv_gap']==GAP and
                m['src_y']==0xf6bae800 and m['config']==2 and m['message']==0x42181801 and
                j['base'] in (0xef56a800,0xf1cd6800,0xf4442800) and j['callback']==0x1021640b
                and j['rc']==1 and j['submits']==j['completions']>0 and
                j['rows']==H and 0<j['commit_us']<3480000 and not j['timeout'] and
                j['bench_bytes']==W*2 and 0<j['stmia_write_us']<2000,'发布证据不完整')
    if j['ownership']:
        balanced=(j['ownership']==2 and j['before']>=2 and j['after']==j['before']-1
                  and j['returned']==j['pre_return']+1==j['before'] and not j['error'])
    else:
        balanced=None
    j.update(reason=STATUS[j['status']],pool_state=OWNERSHIP[j['ownership']],balanced=balanced,
             bench_MB_s=round(j['bench_bytes']/j['stmia_write_us'],3) if j['stmia_write_us'] else None,
             write_MB_s=round(j['rows']*W*2/j['write_us'],3) if j['write_us'] else None)
    warnings=[]
    if not new:
        warnings.append('v1 编码字节极性反向，保留原状态，需独立核对原片与完成记录')
    if new and any(not x['detail']['configs'] for x in rows):
        warnings.append('存在未观察到最终配置的事件')
    if balanced is False: warnings.append('未确认池 8 计数恢复，禁止继续借块')
    if v[4] or flags: warnings.append('存在丢弃或异常标记，核对逐行数据')
    if new:
        for x in rows:
            t=x['detail']
            if t['configs'] and (not t['codec_valid'] or t['codec_status'] or not t['codec_bytes']
                                 or t['event_bits']!=1 or x['result']!=1):
                warnings.append(f"事件 {x['seq']} 未确认编码成功")
    if j['status']!=1: warnings.append('没有可验收的 M 发布')
    if j['elapsed_us']:
        j['lut_share_pct']=round(100*j['lut_us']/j['elapsed_us'],3)
    if j['commit_us']:
        j['cut_margin_us']=3480000-j['commit_us']
    ls=[r for r in rows if r['kind']=='L']
    projection=None
    if not ls:
        if sum(r['kind']=='M' for r in rows)<2: warnings.append('未收到 L 主图事件')
    elif (new and not warnings and j['status']==1 and balanced and not v[4] and not flags and
          j['submits']==1 and len(ls)==1 and ls[0]['result']==1 and
          ls[0]['config']==2 and ls[0]['y_stride']==ls[0]['uv_stride']==5568
          and ls[0]['uv_gap']==GAP):
        ratio=GAP/(W*H)
        scale=(j['copy_us']+j['lut_us']+j['write_us'])*ratio
        # Scale the remainder (sampling, loop and barriers) conservatively too.
        overhead=max(0,j['elapsed_us']-j['queue_us']-j['copy_us']-j['lut_us']-j['write_us'])
        pre=scale+overhead*ratio
        total=pre+ls[0]['orig_encode_us']+j['return_us']
        projection=dict(projected_pre_s=pre/1e6,projected_total_s=total/1e6,
                        margin_to_5s=(5e6-total)/1e6,margin_to_3_5s=(3.5e6-pre)/1e6,
                        note='按活动像素同比放大，含 L 原厂调用，未测 L 排队或未来重试，不授权上 L')
    else:
        warnings.append('M 未正常单次发布、L 布局未确认或样本异常，暂不外推')
    return dict(version=version,stripes=stripes(raw,j) if new else None,count=n,dropped=v[4],peak_us=v[6],job=j,rows=rows,projection=projection,warnings=warnings)


def table_bytes(module=None):
    if module is None:
        paths=[Path(__file__).resolve().parents[1]/p for p in ('M8-v2.wlcp','outputs/phase4/m8-v2/M8-v2.wlcp','M8-v1.wlcp','outputs/phase4/m8-v1/M8-v1.wlcp')]
        module=next((p for p in paths if p.is_file()),None)
    require(module is not None,'请指定审核模块 --module')
    blob=Path(module).read_bytes()
    for offset in (279040,252416):
        tab=blob[32+offset:32+offset+1099012]
        if sha256(tab).hexdigest()==TABLE_HASH: break
    require(sha256(tab).hexdigest()==TABLE_HASH,'65³ 表哈希不符')
    return tab


def quality(raw,jpg,module=None):
    import numpy as np
    from PIL import Image
    from lut_v3_expected import convert
    samples=np.frombuffer(raw,dtype=np.uint8,offset=2048,count=H*32).reshape(H,4,2,4)
    def packed(k):
        return samples[:,:,k,:2].tobytes()+samples[:,:,k,2:].tobytes()
    require(convert(packed(0),table_bytes(module),65)==packed(1),'精确 LUT 抽样误差非零')
    from PIL.JpegImagePlugin import JpegImageFile
    with JpegImageFile(jpg) as im:
        require(im.format in ('JPEG','MPO') and im.size==(W,H),'需要 4176×2784 原始 M JPEG')
        im.draft('YCbCr',im.size)
        pixels=np.asarray(im.convert('YCbCr'),dtype=np.uint8)
    rows=np.arange(H)[:,None]
    q=np.arange(4)[None,:]
    x=q*1044+((rows*37+q*113)&511)*2
    target=samples[:,:,1,:].astype('f')
    source=samples[:,:,0,:].astype('f')
    def at(dy,dx):
        yy=np.clip(rows+dy,0,H-1)
        xx=np.clip(x+dx,0,W-2)
        a=pixels[yy,xx].astype('f')
        b=pixels[yy,xx+1].astype('f')
        return np.concatenate((a[:,:,:1],b[:,:,:1],(a[:,:,1:]+b[:,:,1:])/2),axis=2)
    actual=at(0,0)
    diff=np.abs(actual-target)
    reference=float(diff.mean())
    ungraded=float(np.abs(actual-source).mean())
    bands=diff.reshape(H//4,-1).mean(axis=1)
    shifts={f'{dy},{dx}':float(np.abs(at(dy,dx)-target).mean()) for dy,dx in
            ((-4,0),(4,0),(-1,0),(1,0),(0,-48),(0,48),(0,-2),(0,2))}
    # Flag four-row blocks whose error stands out from both the median and
    # the spread. Flat or low-contrast inputs may hide small shifts.
    limit=max(12.,float(np.median(bands)+8*np.median(np.abs(bands-np.median(bands)))))
    suspicious=np.flatnonzero(bands>limit)*4
    verdict='抽样未见明显错位'
    if len(suspicious) or reference>8 or min(shifts.values())+0.5<reference:
        verdict='需复核异常条带或错位'
    elif ungraded-reference<2 or min(shifts.values())-reference<0.1:
        verdict='辨识度不足，不能排除错位'
    return dict(checked_pairs=H*4,exact_lut_pair_errors=0,jpeg_mae=reference,
                jpeg_p95=float(np.percentile(diff,95)),mae_against_source=ungraded,
                component_mae_Y0_Y1_Cb_Cr=diff.mean(axis=(0,1)).tolist(),
                shifted_mae_dy_dx=shifts,suspect_rows=suspicious.tolist(),verdict=verdict)


def main():
    ap=argparse.ArgumentParser(description=__doc__)
    for key in ('bin','log','m','l','module'):
        ap.add_argument('--'+key,type=Path,required=key=='log')
    ap.add_argument('--photos',nargs='+',type=Path,help='按样本匹配多张原始主图')
    ap.add_argument('--text-only',action='store_true')
    args=ap.parse_args()
    try:
        log=args.log.read_bytes()
        if args.text_only:
            result=text_only(log)
        else:
            require(args.bin is not None,'请提供 --bin')
            raw=args.bin.read_bytes()
            result=parse(raw,log)
            candidates=(args.photos or [])+([args.m] if args.m else [])
            if candidates:
                from PIL import Image
                matches=[]
                for path in candidates:
                    with Image.open(path) as im:
                        info=dict(file=path.name,size=im.size,time=im.getexif().get_ifd(0x8769).get(36867))
                        im.load()
                    if info['size']==(W,H) and result['job']['rows']==H:
                        q=quality(raw,path,args.module)
                        info.update(sample_mae=q['jpeg_mae'],verdict=q['verdict'])
                        matches.append((path.name,q))
                    result.setdefault('photos',[]).append(info)
                good=[(name,q) for name,q in matches if q['verdict']=='抽样未见明显错位']
                if len(good)==1:
                    result['matched_m'],result['diagnostic_quality']=good[0]
                    if result['version']==2 and result['job']['status']==1:
                        result['quality']=good[0][1]
                else:
                    result['warnings'].append('无法用抽样唯一配对 M 主图')
            if args.l:
                from PIL import Image
                with Image.open(args.l) as im:
                    require(im.format in ('JPEG','MPO') and im.size==(5568,3712),'需要 L 原始 JPEG')
                    im.load()
                result['l_jpeg_size']=[5568,3712]
    except (ValueError,OSError) as error:
        ap.error(str(error))
    print(json.dumps(result,indent=2,ensure_ascii=False))


if __name__=='__main__':
    main()
