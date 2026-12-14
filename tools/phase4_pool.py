"""Capacity experiment on stock EG in QEMU only. No module, JPEG task, or SD."""
from pathlib import Path
from hashlib import sha256
import tempfile
import json
from verify_photo_mmu_qemu import QEMU, COPY, INIT_SLEEP_PC, pool_capacity, display_session

def run():
    fw=QEMU/'.local/firmware/eg1985_018100.bi'
    assert sha256(fw.read_bytes()).hexdigest()=='cd47efc126ce5e4ce98fe95bcfe30089a07e86d7f256a4eb0df2f6bc6e9233e3'
    out=Path(__file__).resolve().parents[1]/'outputs/phase4'
    out.mkdir(parents=True,exist_ok=True)
    d=Path(tempfile.mkdtemp(prefix='phase4-pool-',dir=QEMU/'.local'))
    s=display_session.Session(d.name+'/stock',firmware_image=fw,fresh=True)
    try:
        s.run_to(INIT_SLEEP_PC,seconds=60)
        memory=s.remote.memory(COPY,16384)
        results={f'{w}x{h}':pool_capacity(s,memory,w,h)
                 for w,h in ((4224,2816),(4176,2784),(4224,2784),(5568,3712))}
    finally:
        s.close()
    dev=(s.out/'devices.log').read_text(errors='replace')
    report=dict(scope='Idle stock EG in QEMU, separate requests released before the next',
                pools=results,alerts={k:dev.count(k) for k in ('Z30_LAB_UNMODELED','Z30_COPY_REJECT')})
    (out/'pool.json').write_text(json.dumps(report,indent=2)+'\n')
    print(report)

if __name__=='__main__':
    run()
