"""Bind the Fn photo recipe worker without adding stock firmware hooks."""
import struct

from ..assembly import assemble, constant, invoke

SELECTOR = ("fn_boot", "fn_worker", "fn_menu", "fn_snapshot", "fn_submit", "fn_label")
PHOTO = ("fn_load_table", "fn_publish", "fn_reusable", "fn_take", "fn_preview")


def install(plan, *, arena, cpu, symbols, m9, fx):
    functions = {name: cpu + symbols[name] for name in SELECTOR}
    functions.update({name: m9[name] for name in (*PHOTO, "m9_start", "m9_init", "m9_bind", "m9_done")})
    path = plan.alloc(b"A:\\ZFC\\FNPREV.BIN\0", name="fn_previous_path")
    pad = -plan.address % 64
    if pad:
        plan.alloc(bytes(pad), name="fn_align")
    ctx = plan.alloc(bytes(384), name="fn_recipe_ctx")
    shadow = plan.alloc(bytes(16384), name="fn_lv_candidate")
    callback = plan.address
    asm = f"push {{r4,lr}}; {constant('r0', ctx)} {invoke(functions['fn_worker'])} pop {{r4,pc}};"
    plan.alloc(assemble(asm, callback), name="fn_worker_entry", is_code=True, thumb=True)
    plan.put(ctx, struct.pack("<12I", arena, fx["fx_state"], fx["np3_box"], fx["np3_select_slot"],
                              m9["lut_ptr"], m9["fn_load_table"], m9["fn_reusable"], m9["fn_publish"],
                              callback, path, shadow, functions["fn_menu"]))
    plan.put(arena + 144, struct.pack("<I", ctx))
    plan.features["fn_recipe"] = dict(ctx=ctx, callback=callback, **functions)
    return constant("r0", ctx) + invoke(functions["fn_boot"])
