"""Z fc C 1.81 notification and PCM dispatch for card-owned shutter audio."""
import struct

from ..assembly import assemble, constant, invoke, jump

SITES = {
    0x100725CA: "6c486946c01c9047a8e7",        # 04190004 notification and b epilogue
    0x1006BE2A: "0eb50f4a02230f498df80030",    # format
    0x1006BDDC: "70b5234c0646234d",            # speaker data
}


def install_audio(plan, state, funcs):
    def stub(name, body, site=None):
        at = plan.address
        plan.alloc(assemble(body, at), name="sound_"+name, thumb=True, is_code=True)
        if site:
            expected = bytes.fromhex(SITES[site])
            plan.edit(site, jump(site, at, len(expected)), "sound_"+name,
                      expected=expected, is_code=True, thumb=True)
        return at

    callback = stub("complete", f"""
        mov r2,r1; mov r1,r0; {constant('r0',state)}
        {constant('r12',funcs['sound_complete'] | 1)} bx r12;
    """)
    paths = ["SNDCFG.BIN", "SHUTTER.WAV", *(f"SHUTTER\\{i}.WAV" for i in range(1,5))]
    plan.put(state+20, struct.pack("<I", callback | 1))
    for i, path in enumerate(paths):
        ptr = plan.alloc(("A:\\ZFC\\" + path).encode("ascii") + bytes(1))
        plan.put(state+32+4*i, struct.pack("<I", ptr))

    diag = plan.alloc(br"A:\ZFC\SNDDIAG.BIN" + bytes(1))
    plan.put(state+64, struct.pack("<I", diag))
    shot = stub("notify", f"""
        {constant('r0',0x04190004)} mov r1,sp; blx r2;
        push {{r0-r3,r12,lr}};
        {constant('r0',state)} {invoke(funcs['sound_trigger'])}
        pop {{r0-r3,r12,lr}};
        {constant('r12',0x10072527)} bx r12;
    """, 0x100725CA)
    for site, data, original in (
        (0x1006BE2A, 0, f"""push {{r1-r3,lr}}; {constant('r2',0xc21c0368)}
            movs r3,#2; {constant('r1',0x115e9bcc)} strb.w r3,[sp];
            {constant('r12',0x1006be37)} bx r12;"""),
        (0x1006BDDC, 1, f"""push {{r4-r6,lr}}; {constant('r4',0xc21c0368)}
            mov r6,r0; {constant('r5',0x115e9bcc)}
            {constant('r12',0x1006bde5)} bx r12;"""),
    ):
        stub("data" if data else "format", f"""
            push {{r0-r4,lr}}; mov r1,r0; movs r2,#{data};
            {constant('r0',state)} {invoke(funcs['sound_route'])}
            cmp r0,#2; beq stock;
            add sp,#4; pop {{r1-r4,pc}};
        stock:
            pop {{r0-r4,lr}}; {original}
        """, site)
    plan.features["sound"] = dict(state=state, notify=shot, callback=callback,
                                  **{k:v for k,v in funcs.items() if k.startswith("sound_")})
