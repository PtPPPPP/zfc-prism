"""Package only the tested M8 bytes and review material. No device access."""
from hashlib import sha256
import json
from pathlib import Path
from xml.etree import ElementTree
from zipfile import ZipFile, ZipInfo, ZIP_DEFLATED
from read_m8 import parse,text_only,table_bytes,SIZE
from lut_v3_expected import convert

ROOT=Path(__file__).resolve().parents[1]
OUT=ROOT/'outputs/phase4/m8-v2'
ZIP=OUT/'M8-v2-review.zip'

def digest(b):
    return sha256(b).hexdigest()

def main():
    module=OUT/'M8-v2.wlcp'
    blob=module.read_bytes()
    h=digest(blob)
    assert blob==(OUT/'suite/zfc-prism-main/outputs/phase4/m8-v2/M8-v2.wlcp').read_bytes()
    evidence={k:json.loads((OUT/f'{k}.json').read_text()) for k in ('qemu','mmu','oom','static')}
    assert all(d.get('wlcp_sha256',d.get('sha256'))==h for d in evidence.values())
    assert evidence['static']['bytes']==len(blob)==1385516
    assert evidence['mmu']['log']=='S=01\r\n' and evidence['oom']['log']=='S=0A\r\n'
    assert sorted(evidence['mmu']['stock_cache_predicate'].values())==[0,0,0,0,1]
    boots=evidence['qemu']['boots']
    assert len(boots)==5 and len(set(b['menu_sha256'] for b in boots))>=3
    cases={}
    for b in boots:
        key=b['label'].split('-')[-1]
        raw=(OUT/(key+'.bin')).read_bytes()
        log=(OUT/(key+'.log')).read_bytes()
        assert b['bytes_equal'] and not b['copy_reject'] and not b['unmodeled']
        assert digest(raw)==b['binary_sha256'] and digest(log)==b['log_sha256']
        report=parse(raw,log)
        job=report['job']
        assert len(text_only(log)['rows'])==2
        assert report['version']==2 and len(log)==906 and len(raw)==104448
        first,second=report['rows'][::2]
        assert text_only(log)['rows']==[first,second]
        assert second['kind']==('M' if key in ('normal','error') else 'L') and second['result']==1
        d=second['detail']
        assert d['admission']==(2 if second['kind']=='M' else 4)
        assert d['pointer_check']=='原指针' and d['pool1_us']==604 and d['slowest_probe_stage']=='pool1_us'
        assert not second['flags']
        assert not report['dropped']
        assert b['pool_after']==3 and b['er']==hex(0x4d380004+(job['status']<<12))
        assert job['status']==dict(normal=1,retry=1,low=2,timeout=6,error=8)[key]
        assert job['balanced']==(None if key=='low' else True)
        assert [t[0] for t in b['trace']]==['clean','write','clean','write']
        c,w=b['trace'][:2]
        assert c[1:]==w[1:] and c[1]%512==0 and c[2]==SIZE
        if job['status']==1:
            samples=raw[2048:91136]
            def packed(k):
                return b''.join(samples[i:i+2] for i in range(k,len(samples),8))+b''.join(
                    samples[i+2:i+4] for i in range(k,len(samples),8))
            assert convert(packed(0),table_bytes(module),65)==packed(4)
            assert job['submits']==(1 if key=='normal' else 2)
        if key in ('normal','retry','error'):
            assert job['codec_valid']==1 and job['codec_status']==int(key=='error')
            assert job['completions']==job['submits']
            assert first['detail']['failed_attempts']==int(key!='normal')
        assert b['trace'][2][1:]==[b['trace'][3][1],1024] and b['trace'][3][2]==900
        cases[key]=report
    assert set(cases)=={'normal','retry','low','timeout','error'}
    assert (OUT/'suite.status').read_text().strip()=='0'
    tree=ElementTree.parse(OUT/'suite.xml')
    tests=tree.findall('.//testcase')
    assert not any(tree.findall('.//'+k) for k in ('skipped','failure','error'))
    focused=[t.get('name') for t in tests if t.get('classname','').endswith(('test_m8','test_m8_v2_logs'))]
    assert len(tests)==529 and len(focused)==33
    checks=dict(line.split() for line in (OUT/'old.status').read_text().splitlines())
    assert len(checks)==18 and set(checks.values())=={'0'}
    report=dict(wlcp_sha256=h,passed=len(tests),skipped=0,focused=focused,legacy_qemu_exit=checks,
                suite_sha256=digest((OUT/'suite.xml').read_bytes()),binary_clean_lines=SIZE//64,
                scope='Simulated QEMU input and timing. No camera validation.',samples=cases)
    (OUT/'tests.json').write_text(json.dumps(report,indent=2,ensure_ascii=False)+'\n')
    payload={module.name:blob}
    for key in (*evidence,'tests'):
        payload[f'evidence/{key}.json']=(OUT/f'{key}.json').read_bytes()
    for name,rel in [('compat','compat.json'),('equal-y','lab/bench.json')]:
        payload[f'evidence/{name}.json']=(OUT/rel).read_bytes()
    assert json.loads(payload['evidence/compat.json'])['v1_r2']['match']=='DSC_7919.JPG'
    for name in ('docs/PHASE4-M8-V2-REVIEW.md','docs/PHASE4-M8-EQUAL-Y-EVAL.md','docs/M8-V2-CHECKLIST.md','src/media/m8.c',
                 'src/media/m8_row.S','src/media/probe_ml.c','src/media/dma640_clean.S',
                 'src/zfc_prism/loader/m8.py','tests/test_m8.py','tests/test_m8_v2_logs.py','tools/build_m8.py',
                 'tools/read_m8.py','tools/lut_v3_expected.py','tools/read_probe_ml.py',
                 'tools/verify_m8_qemu.py','tools/verify_m8_nomem.py','tools/verify_m8_mmu.py',
                 'tools/package_m8.py'):
        payload[name]=(ROOT/name).read_bytes()
    assert h.encode() in payload['docs/PHASE4-M8-V2-REVIEW.md']
    for name in payload:
        if name.startswith(('tools/','src/','tests/')) and name!='tools/package_m8.py':
            assert payload[name]==(OUT/'suite/zfc-prism-main'/name).read_bytes()
    assert not any(k.lower().endswith(('.bin','.pat','.bi','.jpg','.elf')) for k in payload)
    payload['SHA256SUMS']=''.join(f'{digest(data)}  {name}\n' for name,data in sorted(payload.items())).encode()
    with ZipFile(ZIP,'w') as f:
        for name,data in sorted(payload.items()):
            item=ZipInfo(name,(2026,12,12,0,0,0))
            item.external_attr=0o100644<<16
            f.writestr(item,data,compress_type=ZIP_DEFLATED)
    with ZipFile(ZIP) as f:
        assert f.testzip() is None and set(f.namelist())==set(payload)
        assert all(f.read(k)==v for k,v in payload.items())
    line=f'{digest(ZIP.read_bytes())}  {ZIP.name}\n'
    ZIP.with_suffix('.zip.sha256').write_text(line)
    print(line,end='')

if __name__=='__main__':
    main()
