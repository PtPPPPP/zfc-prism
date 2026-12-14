"""C 1.81 synchronous M-only observer and private JPEG parameter redirection."""
from ..assembly import assemble,constant,invoke,jump
from .photo_observer import _entry,PAGE
from .card_loader import ZfcLoaderConfig

START,JOB,BIND,DONE=0x102163bc,0x10216346,0x102162ce,0x1021611e
SITES=[START,JOB,BIND,DONE,PAGE]
ARENA=279040
SIZE=104448

def install(plan,kernel,symbols,table):
    arena=plan.alloc(bytes(ARENA),name="m8_arena")
    lut=plan.alloc(table,name="m8_lut")
    path=plan.alloc(b"A:\\ZFC\\M8.BIN\0",name="m8_path")
    log=plan.alloc(b"A:\\ZFC\\WL.LOG\0",name="m8_log")
    cpu=plan.alloc(kernel,name="m8_cpu",thumb=True,is_code=True)
    m={k:cpu+symbols[k] for k in ('m8_call','m8_bind','m8_start','m8_done','m8_export','lb2_stamp','nv65_pairs')}
    plan.features['m8']=m
    m.update(slot=arena,lut=lut,wire=arena+69120,text=arena+69120+2*SIZE)
    def hook(name,pc,expected,src):
        a=plan.address
        body=assemble(src,a)
        orig=assemble(expected,pc)
        assert len(orig)==10
        plan.alloc(body,name=name,thumb=True,is_code=True)
        plan.edit(pc,jump(pc,a,length=10),name,expected=orig,is_code=True,thumb=True)
    def call(fn):
        return constant('r0',arena)+invoke(m[fn])
    def go(pc):
        return constant('r12',pc|1)+' bx r12;'
    hook('m8_enqueue',START,'movs r0,#1; strb r0,[r6]; mov r0,r7; bl 0x1021639a;',f"""
        movs r0,#1; strb r0,[r6]; mov r1,r7;
        {call('m8_start')} mov r0,r7;
        {invoke(0x1021639a)} {go(START+10)}
    """)
    hook('m8_job',JOB,'mov r0,r5; bl 0x10216206; cbz r0,done; mov r4,r6; done:',f"""
        mov r2,r1; mov r1,r5; {constant('r3',lut)}
        {call('m8_call')} cbz r0,notify; mov r4,r6;
    notify:
        {go(JOB+10)}
    """)
    hook('m8_config',BIND,'ldr r0,[r4,#4]; add r1,sp,#64; bl 0x1019f274; ldr r0,[pc,#0x188];',f"""
        mov r1,r7; add r2,sp,#64;
        {call('m8_bind')} ldr r0,[r4,#4]; add r1,sp,#64;
        {invoke(0x1019f274)} {constant('r0',0xc1d80308)} {go(BIND+10)}
    """)
    # 10216096 saved its input r0 (message) at sp+20. Keep the original
    # bit-zero branch. Never synthesize a completion on the timeout path.
    hook('m8_event',DONE,'ldr r0,[sp,#4]; lsls r0,r0,#31; beq 0x102161a4; ldr.w r0,[r9,#24];',f"""
        push.w {{r0-r3,r12,lr}}; ldr r1,[sp,#44]; ldr r2,[sp,#28];
        {call('m8_done')} pop.w {{r0-r3,r12,lr}};
        ldr r0,[sp,#4]; lsls r0,r0,#31; bne completed;
        {go(0x102161a4)}
    completed:
        ldr.w r0,[r9,#24]; {go(DONE+10)}
    """)
    _entry(plan,PAGE,"push.w {r4-r11,lr}; sub sp,#0x54; mov.w r11,#0;",f"""
        push.w {{r0-r12,lr}};
        {constant('r1',path)} {constant('r2',log)}
        {call('m8_export')}
        {constant('r1',ZfcLoaderConfig().page0_record+32)} str r0,[r1];
        pop.w {{r0-r12,lr}};
    ""","m8_page")
