/* Shared by the independently linked selector and menu kernels. */
struct recipe {
    struct m11_box *s;
    struct fx_state *fx;
    U np3, select_np3, cell, load, reusable, publish, callback, backup_path, shadow, menu;
    U ready, generation, status, gate, standby, undo, slot, strength, lv, pc, writing;
    U task[32], config[8];
    U previous[16];
    U strip, strip_init, strip_path, encode, decode, select, clear, assigned, assign_request;
};
_Static_assert(sizeof(struct recipe)<=384, "recipe allocation");
_Static_assert(offsetof(struct recipe,ready)==48, "installer prefix");
_Static_assert(offsetof(struct recipe,strip)==316,"strip pointers");
enum { CHANGE_SLOT, CHANGE_STRENGTH, CHANGE_LV, CHANGE_PC, CHANGE_ASSIGN };
