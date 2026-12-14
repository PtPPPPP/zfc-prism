"""One-shot C 1.81 review experiment. The UI only exports a finished record."""
import struct

from .card_loader import ZfcLoaderConfig
from .photo_observer import PAGE

SITE = 0x1021625C
N = 640*424
from .dma640_v2 import install_hooks
P = 640*4
CAPACITY = 2*P+2*N


def install(plan, kernel, symbols, table):
    assert len(table)==1099012
    cfg=ZfcLoaderConfig()
    slot=plan.alloc(struct.pack("<II",0,CAPACITY)+bytes(140),name="stripe_slot")
    rec=slot+16
    line=plan.alloc(bytes(292),name="stripe_summary")
    path=plan.alloc(b"A:\\ZFC\\DMA640.BIN\0",name="stripe_path")
    log=plan.alloc(b"A:\\ZFC\\WL.LOG\0",name="stripe_log")
    code=plan.alloc(kernel,is_code=True,thumb=True,name="stripe_cpu")
    plan.alloc(bytes(-plan.address % 64),name="stripe_align")
    lut=plan.alloc(table,name="stripe_lut")
    plan.alloc(bytes(-plan.address % 64),name="stripe_gap")
    raw=plan.alloc(bytes(CAPACITY),name="stripe_arena")
    worker=code+symbols["dma_stripes"]
    plan.features["dma"]=dict(slot=slot,record=rec,lut=lut,raw=raw,worker=worker,
                               stamp=code+symbols["lb2_stamp"],line=line)
    plan.features["routines"]={name:code+symbols[name] for name in
        ("nv65_run","copy_byte","copy_word","copy_double","copy_multi")}
    install_hooks(plan, cfg, slot, line, path, log, code, lut, raw, worker,
                  code+symbols["stripe_line"], 0x64030000)
