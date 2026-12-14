"""Observe simulated stock task creation. No card, module, or guest calls."""
from pathlib import Path
from hashlib import sha256
import struct
import tempfile
import json
from verify_photo_mmu_qemu import QEMU, INIT_SLEEP_PC, display_session

def run():
    fw=QEMU/'.local/firmware/eg1985_018100.bi'
    assert sha256(fw.read_bytes()).hexdigest()=='cd47efc126ce5e4ce98fe95bcfe30089a07e86d7f256a4eb0df2f6bc6e9233e3'
    out=Path(__file__).resolve().parents[1]/'outputs/phase4'
    out.mkdir(parents=True,exist_ok=True)
    d=Path(tempfile.mkdtemp(prefix='phase4-task-',dir=QEMU/'.local'))
    s=display_session.Session(d.name+'/stock',firmware_image=fw,fresh=True)
    records=[]
    def capture(r,regs):
        task=int(regs['r4'],16)
        req=int(regs['r5'],16)
        data=r.memory(task,0xd8)
        name=r.memory(req+0x30,8)
        if name==b'IMPJPGCO':
            def word(offset):
                return struct.unpack_from('<I',data,offset)[0]
            records.append(dict(task=hex(task),requested=int.from_bytes(r.memory(req+16,4),'little'),
                                system_default=int.from_bytes(r.memory(0xc18ebb08,4),'little'),
                                total=word(0x20),top=hex(word(0xb8)),sp=hex(word(0xbc)),
                                affinity=word(0xd4),entry=hex(word(0x14))))
        return {}
    try:
        s.run_to(INIT_SLEEP_PC,seconds=80,observe=[0x1003c1bc],capture=capture)
        info=s.audit[-1]
        print(len(info['observations']),records)
        callbacks=[hex(int.from_bytes(s.remote.memory(x,4),'little')) for x in (0xc18ebb98,0xc18ebb94)]
    finally:
        s.close()
    dev=(s.out/'devices.log').read_text(errors='replace')
    report=dict(scope='QEMU stock EG at task creation only, no JPEG capture',tasks=records,
                hooks_at_idle=callbacks,limit_reached=info['observation_limit_reached'],
                alerts={k:dev.count(k) for k in ('Z30_LAB_UNMODELED','Z30_COPY_REJECT')})
    (out/'task.json').write_text(json.dumps(report,indent=2)+'\n')
    print(report)

if __name__=='__main__':
    run()
