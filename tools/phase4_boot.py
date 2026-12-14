"""Read-only, stock EG in assisted QEMU. No SD, no calls injected into the guest."""
from pathlib import Path
import hashlib
import tempfile
import xml.etree.ElementTree as ET
import json
from verify_photo_mmu_qemu import xml, QEMU, display_session, INIT_SLEEP_PC

OUT=Path(__file__).resolve().parents[1]/'outputs/phase4'


def run():
    OUT.mkdir(exist_ok=True,parents=True)
    fw=QEMU/'.local/firmware/eg1985_018100.bi'
    digest=hashlib.sha256(fw.read_bytes()).hexdigest()
    assert digest=='cd47efc126ce5e4ce98fe95bcfe30089a07e86d7f256a4eb0df2f6bc6e9233e3'
    temp=Path(tempfile.mkdtemp(prefix="phase4-boot-",dir=QEMU/'.local'))
    s=display_session.Session(temp.name+'/stock',firmware_image=fw,fresh=True)
    samples=[]
    def sample(remote,regs):
        thread=remote.command('qC')
        vals={}
        for name,num in sysregs.items():
            reply=remote.command(f'p{num:x}')
            vals[name]=hex(int.from_bytes(bytes.fromhex(reply),'little')) if reply and not reply.startswith('E') else reply
        samples.append(dict(pc=regs['r15'],thread=thread,r0=regs['r0'],cp=vals))
        return {}
    try:
        target=xml(s.remote,'target.xml')
        sysregs={reg.get('name'):int(reg.get('regnum'),0)
                 for reg in ET.fromstring(xml(s.remote,'system-registers.xml')).iter('reg')
                 if reg.get('name').upper().startswith(('CPACR','NSACR','FPEXC','MIDR','MVFR','MPIDR'))}
        # Account for implicit register numbering and the gap before CPSR.
        num=0
        for name in ("arm-core.xml","arm-neon.xml","arm-vfp-sysregs.xml"):
            assert name in target
            for reg in ET.fromstring(xml(s.remote,name)).iter('reg'):
                num=int(reg.get('regnum',str(num)),0)
                key=reg.get('name').upper()
                if key in ('FPEXC','FPSID','FPSCR'):
                    sysregs[key]=num
                num+=1
        s.run_to(INIT_SLEEP_PC,seconds=70,observe=[0x100200a4,0x10035728,0x10035738],capture=sample)
        sample(s.remote,s.remote.registers())
        print(sysregs,[(x['pc'],x['r0'],x['cp'].get('FPEXC'),x['cp'].get('CPACR_EL1_S')) for x in samples])
    finally:
        s.close()
    dev=(s.out/'devices.log').read_text(errors='replace')
    data=dict(scope="stock EG assisted QEMU only, not camera",eg=digest,samples=samples,
              alerts={k:dev.count(k) for k in ('Z30_LAB_UNMODELED','Z30_COPY_REJECT')})
    (OUT/'boot.json').write_text(json.dumps(data,indent=2)+'\n')


if __name__=='__main__':
    run()
