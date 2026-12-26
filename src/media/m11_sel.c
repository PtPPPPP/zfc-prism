/* M11: Multi-slot (00 OFF + 01..16) LUT selector with liveview toggle,
 * Firmware Version LCD live refresh, and persistent A:\ZFC\LUTCFG.BIN.
 * Freestanding Thumb-2, zero VFP/div/__aeabi. */
#include <stddef.h>
#include <stdint.h>

typedef uint32_t U;
#define RD(a) (*(volatile const U *)(uintptr_t)(a))
#define HALF(a) (*(volatile const uint16_t *)(uintptr_t)(a))
#define WR(a, v) (*(volatile U *)(uintptr_t)(a) = (v))
#define BYTE(a) (*(volatile const uint8_t *)(uintptr_t)(a))
#define PTR(p) ((U)(uintptr_t)(p))
#define FN2(address) ((U(*)(U,U))(uintptr_t)((address)|1u))
#define FN3(address) ((U(*)(U,U,U))(uintptr_t)((address)|1u))
#define FN4(address) ((U(*)(U,U,U,U))(uintptr_t)((address)|1u))
#define CALL0(fn) (((U(*)(void))(uintptr_t)((fn)|1u))())
#define CALL(fn,a) (((U(*)(U))(uintptr_t)((fn)|1u))(a))

#define OK 0x04370080u
#define UNKNOWN 0xffffffffu
#define LUTCFG_MAGIC 0x3146434cu /* 'LCF1' */
#define LUTCFG_BYTES 64u
#define LUTNAM_BYTES 512u
#define MAX_SLOTS 16u

#define M11K_MAGIC 0x4b31314du /* 'M11K' */
#define M11K_BYTES 1024u
#define M11K_CAP   60u

#define KEY_UP        0x253u
#define KEY_DOWN      0x254u
#define KEY_LEFT      0x255u
#define KEY_RIGHT     0x256u
#define KEY_OK_CENTER 0x25bu
#define DIAL_UP       0x26du
#define DIAL_DOWN     0x26eu
#define KEY_BACK      0x270u
#define KEY_OK        0x27eu
#define KEY_MENU      0x24fu
#define KEY_PLAY      0x250u
#define KEY_DISP_BACK 0x2d4u

#define EV_ACT_SLOT_SWITCH 1u
#define EV_ACT_LV_TOGGLE   2u
#define EV_ACT_PASS_OTHER  3u
#define EV_ACT_EXIT_KEY    4u
#define EV_ACT_PAGE_LEFT   5u
#define EV_ACT_LOCKED_BUSY 6u
#define EV_ACT_PAGE_OPEN   7u
#define EV_ACT_WIDGET_REG  8u

#define EV_RSN_NONE      0u
#define EV_RSN_EXIT_KEY  1u
#define EV_RSN_PAGE_LEFT 2u

#define SD_MOUNT_FLAG 0xc180ffe4u
#define ER_SLOT_ADDR  (0xc18365f8u + 32u)

#define M9_ARENA_SIZE    81408u
#define M9_OFF_LUTSTATUS 176u
#define M9_OFF_WRITER    224u
#define LV_OFF_LUTSTATUS 0u
#define LV_OFF_WRITER    48u

#define SET_TEXT_FN     0x1044cec2u
#define SET_WIDE_FN     0x1044cf1eu
/* C 1.81 wide setter copies the style into RAM. Use a different style
   from the version numbers and only select the CJK face in that copy. */
#define LT_STYLE 59u
#define LT_STYLE_COPY (0xc20143a8u + LT_STYLE*16u)
#define BIND_FN         0x1044c68au
#define SHOW_FN         0x1044c674u
#define UI_FILL_RECT_FN 0x1044d7eeu
#define UI_DRAW_PAGE_FN 0x1044f270u
#define UI_FLUSH_FN     0x1044bf70u
#define UI_FLUSH_CB     0x1044ba87u
#define GET_TOP_PAGE_FN 0x104584d2u

extern void dma_clean(U, U);
static inline void barrier(void) { __asm__ volatile("dmb ish":::"memory"); }
static inline void dsb(void) { __asm__ volatile("dsb sy":::"memory"); }

static int try_enter(volatile U *p) {
    U value, rc;
    __asm__ volatile("ldrex %0,[%2]\n movs %1,#1\n cmp %0,#0\n bne 1f\n"
                     "strex %1,%3,[%2]\n1: clrex\n dmb ish"
                     : "=&r"(value), "=&r"(rc) : "r"(p), "r"(1) : "cc", "memory");
    return !rc;
}

static int wait_enter(volatile U *p) {
    for (U i = 0; i < 400000u; i++) {
        if (try_enter(p)) return 1;
    }
    return 0;
}

static U checksum(const U *p, U n) {
    U h = 0;
    while (n--) h = h * 33u ^ *p++;
    return h;
}

static U open_file(U path, U mode, U *fd) {
    FN2(0x1019890c)(PTR(fd), 64);
    FN2(0x103370ae)(PTR(fd), path);
    return FN3(0x103370b2)(PTR(fd), mode, 0) == OK ? fd[2] : UNKNOWN;
}

static int close_file(U fd) { return CALL(0x102c63fe, fd) == 0; }

static U read_exact(U path, U dst, U n) {
    U obj[16], fd = open_file(path, 0, obj);
    if (fd == UNKNOWN) return 0;
    ((void(*)(U, U))0x1002c20c)(dst, n);
    U got = 0;
    U rc = FN4(0x10337224)(PTR(obj), dst, n, PTR(&got));
    close_file(fd);
    ((void(*)(U, U))0x1002c20c)(dst, n);
    dsb();
    return rc == OK && got == n;
}

static int write_cfg_file(U path, U data, U n) {
    U obj[16], fd = open_file(path, 0x301, obj);
    if (fd == UNKNOWN) return 0;
    U done = 0;
    dma_clean(data, n);
    U rc = FN4(0x102c647a)(fd, data, n, PTR(&done));
    int closed = close_file(fd);
    return closed && !rc && done == n;
}

static int file_exists(U path) {
    U obj[16], fd = open_file(path, 0, obj);
    if (fd == UNKNOWN) return 0;
    close_file(fd);
    return 1;
}

static void fmt_2d(char *dst, U v) {
    U tens = 0;
    while (v >= 10u) {
        v -= 10u;
        tens++;
    }
    dst[0] = (char)('0' + tens);
    dst[1] = (char)('0' + v);
}

static void set_zfc_file(char *dst, char a, char b, char c, char d, char e) {
    dst[0] = 'A'; dst[1] = ':'; dst[2] = '\\';
    dst[3] = 'Z'; dst[4] = 'F'; dst[5] = 'C'; dst[6] = '\\';
    dst[7] = a; dst[8] = b; dst[9] = c; dst[10] = d; dst[11] = e;
    dst[12] = '.'; dst[13] = 'B'; dst[14] = 'I'; dst[15] = 'N';
    dst[16] = 0;
}

static void set_zfc_cfg(char *dst) {
    dst[0] = 'A'; dst[1] = ':'; dst[2] = '\\';
    dst[3] = 'Z'; dst[4] = 'F'; dst[5] = 'C'; dst[6] = '\\';
    dst[7] = 'L'; dst[8] = 'U'; dst[9] = 'T'; dst[10] = 'C'; dst[11] = 'F'; dst[12] = 'G';
    dst[13] = '.'; dst[14] = 'B'; dst[15] = 'I'; dst[16] = 'N';
    dst[17] = 0;
}

static void set_zfc_nam(char *dst) {
    dst[0] = 'A'; dst[1] = ':'; dst[2] = '\\';
    dst[3] = 'Z'; dst[4] = 'F'; dst[5] = 'C'; dst[6] = '\\';
    dst[7] = 'L'; dst[8] = 'U'; dst[9] = 'T'; dst[10] = 'N'; dst[11] = 'A'; dst[12] = 'M';
    dst[13] = '.'; dst[14] = 'B'; dst[15] = 'I'; dst[16] = 'N';
    dst[17] = 0;
}

static void set_zfc_klog(char *dst) {
    dst[0] = 'A'; dst[1] = ':'; dst[2] = '\\';
    dst[3] = 'Z'; dst[4] = 'F'; dst[5] = 'C'; dst[6] = '\\';
    dst[7] = 'M'; dst[8] = '1'; dst[9] = '1'; dst[10] = 'K';
    dst[11] = '.'; dst[12] = 'B'; dst[13] = 'I'; dst[14] = 'N';
    dst[15] = 0;
}

static void set_default_slot_name(char *dst, U slot) {
    dst[0] = 'S'; dst[1] = 'L'; dst[2] = 'O'; dst[3] = 'T'; dst[4] = ' ';
    fmt_2d(dst + 5, slot);
    dst[7] = 0;
}

static void set_off_display(char *dst) {
    dst[0] = '0'; dst[1] = '0'; dst[2] = ' ';
    dst[3] = 'O'; dst[4] = 'F'; dst[5] = 'F'; dst[6] = ' ';
    dst[7] = '('; dst[8] = 'S'; dst[9] = 'T'; dst[10] = 'O';
    dst[11] = 'C'; dst[12] = 'K'; dst[13] = ')'; dst[14] = 0;
}

static void build_slot_path(char *dst, int is_lv, U slot) {
    char d0 = '0', d1;
    while (slot >= 10u) {
        slot -= 10u;
        d0++;
    }
    d1 = (char)('0' + slot);
    set_zfc_file(dst, 'L', is_lv ? 'V' : 'U', is_lv ? 'L' : 'T', d0, d1);
}

struct m11_key_ev {
    U seq_code;
    U cur_page;
    U meta;
    U page_ids;
};

struct m11_klog {
    U magic;
    U version;
    U bytes;
    U active_slot;
    U lv_enable;
    U slot_mask;
    U page_open;
    U page_obj;
    U page_id;
    U switches;
    U total_events;
    U ring_count;
    U ring_head;
    U last_er;
    U reserved;
    U hash;
    struct m11_key_ev ev[M11K_CAP];
};

struct m11_box {
    U slot_mask;
    U active_slot;
    U lv_enable;
    U legacy_mode;
    U page_open;
    U val_widget;
    U val_slot;
    U page_obj;
    U switches;
    U last_er;
    U locked;
    U ml_cb;
    U fn_m9_init;
    U fn_m9_export;
    U fn_lv_init;
    U fn_lv_export;
    U m9_path;
    U m9_log;
    U ref_path;
    U page_id;
    char display_text[32];
    char path_buf[20];
    U m9_lut;
    U m9_arena_ptr;
    U lv_arena_ptr;
#ifdef FN_RECIPE
    struct recipe *recipe;
#endif
    _Alignas(64) char names[MAX_SLOTS][32];
    _Alignas(64) U cfg_wire[16];
    _Alignas(64) U cfg_readback[16];
    _Alignas(512) struct m11_klog klog;
};

_Static_assert(sizeof(struct m11_klog) == M11K_BYTES, "m11_klog size");
_Static_assert(sizeof(struct m11_box) == 2048u, "m11_box size");
_Static_assert(offsetof(struct m11_box, page_open) == 16u, "page_open offset");
_Static_assert(offsetof(struct m11_box, page_id) == 76u, "page_id offset");
_Static_assert(offsetof(struct m11_box, display_text) == 80u, "display_text offset");
_Static_assert(offsetof(struct m11_box, klog) == 1024u, "klog offset");

static U read_page_id(U page_obj) {
    return (page_obj >= 0xc0000000u) ? (U)HALF(page_obj + 2u) : 0u;
}

static int is_fw_page_active(const struct m11_box *s, U cur_page, U *cur_page_id) {
    U cid = read_page_id(cur_page);
    *cur_page_id = cid;
    if (!s->page_open) return 0;
    if (s->page_obj == 0u) return 1;
    if (cur_page == 0u) return 0;
    return (cur_page == s->page_obj) || (s->page_id != 0u && cid == s->page_id);
}

static void klog_record(
    struct m11_box *s,
    U code,
    U cur_page,
    U cur_page_id,
    U action,
    U flags,
    U reason,
    U before_slot,
    U before_lv,
    U after_slot,
    U after_lv
) {
    struct m11_klog *k = &s->klog;
    U seq = k->total_events;
    k->total_events = seq + 1u;
    U head = k->ring_head;
    if (head >= M11K_CAP) head = 0u;
    U b_pack = ((before_lv & 1u) << 5) | (before_slot & 0x1fu);
    U a_pack = ((after_lv & 1u) << 5) | (after_slot & 0x1fu);
    k->ev[head].seq_code = ((seq & 0xffffu) << 16) | (code & 0xffffu);
    k->ev[head].cur_page = cur_page;
    k->ev[head].meta = (action & 0xffu) | ((flags & 0xfu) << 8) | ((reason & 0xfu) << 12) |
                       (b_pack << 16) | (a_pack << 24);
    k->ev[head].page_ids = (s->page_id & 0xffffu) | ((cur_page_id & 0xffffu) << 16);
    head++;
    if (head >= M11K_CAP) head = 0u;
    k->ring_head = head;
    if (k->ring_count < M11K_CAP) k->ring_count++;
}

static void save_klog(struct m11_box *s) {
    if (!BYTE(SD_MOUNT_FLAG)) return;
    struct m11_klog *k = &s->klog;
    k->magic = M11K_MAGIC;
    k->version = 1u;
    k->bytes = M11K_BYTES;
    k->active_slot = s->active_slot;
    k->lv_enable = s->lv_enable;
    k->slot_mask = s->slot_mask;
    k->page_open = s->page_open;
    k->page_obj = s->page_obj;
    k->page_id = s->page_id;
    k->switches = s->switches;
    k->last_er = s->last_er;
    k->reserved = 0u;
    const U *w = (const U *)k;
    k->hash = checksum(w, 15u) ^ checksum(w + 16u, (M11K_BYTES / 4u) - 16u);
    set_zfc_klog(s->path_buf);
    write_cfg_file(PTR(s->path_buf), PTR(k), M11K_BYTES);
}

static void format_display(struct m11_box *s, U lv_arena) {
    char *p = s->display_text;
    if (s->active_slot == 0) {
        set_off_display(p);
        return;
    }
    fmt_2d(p, s->active_slot);
    p[2] = ' ';
    U idx = 3;
    const char *nm = s->names[s->active_slot - 1u];
    if (HALF(PTR(nm)) == 0xfeffu) {
        uint16_t *line = (uint16_t *)(void *)p;
        U first = (U)p[0], second = (U)p[1];
        line[0] = first; line[1] = second; line[2] = ' ';
        for (U k = 1; k <= 5; k++) {
            U c = HALF(PTR(nm) + 2*k);
            if (c < 0x4e00 || c > 0x9fff) break;
            line[idx++] = c;
        }
        line[idx++] = ' '; line[idx++] = '[';
        U ready = RD(lv_arena + LV_OFF_LUTSTATUS) == 1u;
        line[idx++] = !s->lv_enable ? '-' : (ready ? 'L' : 'N');
        line[idx++] = !s->lv_enable ? '-' : (ready ? 'V' : 'L');
        line[idx++] = ']'; line[idx] = 0;
        return;
    }
    for (U i = 0; i < 11u && nm[i]; i++) {
        char c = nm[i];
        p[idx++] = (c >= 0x20 && c <= 0x7e) ? c : ' ';
    }
    while (idx > 3u && p[idx - 1u] == ' ') idx--;
    p[idx++] = ' ';
    p[idx++] = '[';
    U lv_ready = (RD(PTR(lv_arena) + LV_OFF_LUTSTATUS) == 1u);
    if (!s->lv_enable) {
        p[idx++] = '-';
        p[idx++] = '-';
    } else if (lv_ready) {
        p[idx++] = 'L';
        p[idx++] = 'V';
    } else {
        p[idx++] = 'N';
        p[idx++] = 'L';
    }
    p[idx++] = ']';
    p[idx] = 0;
}

static U compute_er(struct m11_box *s, U m9_arena, U lv_arena, U io_err, U quarantined, U published) {
    U slot_nib = s->active_slot >= 15u ? 15u : s->active_slot;
    U flags = 0;
    if (RD(m9_arena + M9_OFF_LUTSTATUS) == 1u) flags |= 1u;
    if (RD(lv_arena + LV_OFF_LUTSTATUS) == 1u) flags |= 2u;
    if (io_err) flags |= 4u;
    if (quarantined) flags |= 8u;
    return 0x434c0000u | (slot_nib << 12) | (flags << 8) | (published & 0xffu);
}

static void save_cfg(struct m11_box *s) {
    if (!BYTE(SD_MOUNT_FLAG)) return;
    U *w = s->cfg_wire;
    for (U i = 0; i < 16u; i++) w[i] = 0;
    w[0] = LUTCFG_MAGIC;
    w[1] = 1u;
    w[2] = s->active_slot;
    w[3] = s->lv_enable;
    w[15] = checksum(w, 15u);
    set_zfc_cfg(s->path_buf);
    write_cfg_file(PTR(s->path_buf), PTR(w), LUTCFG_BYTES);
}

static void apply_slot(struct m11_box *s, U m9_arena, U m9_lut, U lv_arena) {
    typedef void (*m9_init_fn)(U, U, U, U);
    typedef void (*lv_init_fn)(U, U);
    m9_init_fn m9i = (m9_init_fn)(uintptr_t)(s->fn_m9_init | 1u);
    lv_init_fn lvi = (lv_init_fn)(uintptr_t)(s->fn_lv_init | 1u);

    volatile U *m9w = (volatile U *)(uintptr_t)(m9_arena + M9_OFF_WRITER);
    if (m9_lut && wait_enter(m9w)) {
        if (s->active_slot == 0) {
            m9i(m9_arena, m9_lut, 0, s->ml_cb);
        } else {
            if (s->legacy_mode) set_zfc_file(s->path_buf, 'L', 'U', 'T', '6', '5');
            else build_slot_path(s->path_buf, 0, s->active_slot);
            m9i(m9_arena, m9_lut, PTR(s->path_buf), s->ml_cb);
        }
        barrier();
        *m9w = 0;
    }

    volatile U *lvw = (volatile U *)(uintptr_t)(lv_arena + LV_OFF_WRITER);
    if (wait_enter(lvw)) {
        if (s->active_slot == 0 || !s->lv_enable) {
            lvi(lv_arena, 0);
        } else {
            build_slot_path(s->path_buf, 1, s->active_slot);
            if (!file_exists(PTR(s->path_buf))) {
                set_zfc_file(s->path_buf, 'L', 'V', 'L', 'U', 'T');
                if (s->active_slot != 1u || !file_exists(PTR(s->path_buf))) {
                    lvi(lv_arena, 0);
                    barrier();
                    *lvw = 0;
                    goto fmt;
                }
            }
            lvi(lv_arena, PTR(s->path_buf));
        }
        barrier();
        *lvw = 0;
    }
fmt:
    format_display(s, lv_arena);
}

static U first_slot(U mask) {
    for (U k = 1u; k <= MAX_SLOTS; k++) {
        if (mask & (1u << k)) return k;
    }
    return 0;
}

static U next_slot(U mask, U cur, int dir) {
    if (!mask) return 0;
    for (U step = 1u; step <= MAX_SLOTS + 1u; step++) {
        int cand = (int)cur + dir * (int)step;
        while (cand < 0) cand += (int)(MAX_SLOTS + 1u);
        while (cand > (int)MAX_SLOTS) cand -= (int)(MAX_SLOTS + 1u);
        if (cand == 0 || (mask & (1u << (U)cand))) return (U)cand;
    }
    return 0;
}

static void select_cjk_font(void) {
    if (RD(LT_STYLE_COPY) == 0x02642413u)
        *(volatile uint8_t *)(uintptr_t)LT_STYLE_COPY = 2u;
}

static void refresh_widget(struct m11_box *s) {
    if (!s->val_widget) return;
    /* Hidden text does not erase pixels. Read the runtime widget bounds
       written by 0x104D0548 (+0x10..+0x16) so 4-row (no lens) and 5-row
       (with lens LF row) clear the exact LT value row without clipping neighbors. */
    FN2(SHOW_FN)(s->val_widget, 0);
    U x0 = 320u, y0 = 144u, x1 = 720u, y1 = 192u;
    if (s->val_widget >= 0xc0000000u) {
        U wx0 = (U)HALF(s->val_widget + 0x10u);
        U wy0 = (U)HALF(s->val_widget + 0x12u);
        U wx1 = (U)HALF(s->val_widget + 0x14u);
        U wy1 = (U)HALF(s->val_widget + 0x16u);
        if (wx1 > wx0 && wy1 > wy0 && wy1 <= 960u) {
            x0 = (wx0 >= 4u) ? (wx0 - 4u) : 0u;
            y0 = (wy0 >= 2u) ? (wy0 - 2u) : 0u;
            x1 = wx1;
            if (x1 < wx0 + 396u) x1 = wx0 + 396u;
            if (wx0 < 720u && x1 > 720u) x1 = 720u;
            y1 = wy1 + 4u;
        }
    }
    volatile U rect[2];
    rect[0] = (x0 & 0xffffu) | ((y0 & 0xffffu) << 16);
    rect[1] = (x1 & 0xffffu) | ((y1 & 0xffffu) << 16);
    FN3(UI_FILL_RECT_FN)(0u, PTR(rect), 0xffu);
    U wide = s->display_text[1] == 0;
    FN3(wide ? SET_WIDE_FN : SET_TEXT_FN)(PTR(s->display_text), s->val_slot, wide ? LT_STYLE : 0u);
    if (wide) select_cjk_font();
    if (s->val_widget >= 0xc0000000u) WR(s->val_widget + 12u, wide ? 3u : 2u);
    FN2(BIND_FN)(s->val_widget, s->val_slot);
    FN2(SHOW_FN)(s->val_widget, 1);
    for (U p = s->val_widget, d = 0; p >= 0xc0000000u && d < 8u; d++, p = RD(p + 0x48u)) {
        WR(p + 0x44u, 1u);
    }
    if (s->page_obj) CALL(UI_DRAW_PAGE_FN, s->page_obj);
    FN3(UI_FLUSH_FN)(0u, 1u, 7u);
    FN3(UI_FLUSH_FN)(0u, 3u, 7u);
}

#ifdef FN_RECIPE
U m11_get_slot_name(const struct m11_box *,U,char *,U);
#include "fn_recipe.h"
#endif

void m11_init(struct m11_box *s, U m9_arena, U m9_lut, U lv_arena) {
    s->slot_mask = 0;
    s->active_slot = 0;
    s->lv_enable = 1u;
    s->legacy_mode = 0;
    s->page_open = 0;
    s->val_widget = 0;
    s->val_slot = 0;
    s->page_obj = 0;
    s->page_id = 0;
    s->m9_lut = m9_lut;
    s->m9_arena_ptr = m9_arena;
    s->lv_arena_ptr = lv_arena;
    s->switches = 0;
    U *kw = (U *)&s->klog;
    for (U i = 0; i < (M11K_BYTES / 4u); i++) kw[i] = 0;

    /* Ensure M10 helper callback slot is populated before any m9_init call. */
    WR(m9_arena + M9_ARENA_SIZE, s->ml_cb);

    for (U k = 1u; k <= MAX_SLOTS; k++) {
        build_slot_path(s->path_buf, 0, k);
        if (file_exists(PTR(s->path_buf))) s->slot_mask |= (1u << k);
    }
    if (!s->slot_mask) {
        set_zfc_file(s->path_buf, 'L', 'U', 'T', '6', '5');
        if (file_exists(PTR(s->path_buf))) {
            s->legacy_mode = 1u;
            s->slot_mask = (1u << 1);
        }
    }

    for (U k = 0; k < MAX_SLOTS; k++) {
        if (s->legacy_mode && k == 0) {
            s->names[k][0] = 'L'; s->names[k][1] = 'U'; s->names[k][2] = 'T';
            s->names[k][3] = '6'; s->names[k][4] = '5'; s->names[k][5] = 0;
        } else {
            set_default_slot_name(s->names[k], k + 1u);
        }
    }

    set_zfc_nam(s->path_buf);
    if (read_exact(PTR(s->path_buf), PTR(s->names), LUTNAM_BYTES)) {
        for (U k = 0; k < MAX_SLOTS; k++) {
            s->names[k][31] = 0;
            if (HALF(PTR(s->names[k])) == 0xfeffu) {
                U c = HALF(PTR(s->names[k])+2u);
                if (c >= 0x4e00 && c <= 0x9fff) continue;
                set_default_slot_name(s->names[k], k+1u);
                continue;
            }
            for (U i = 0; i < 31u && s->names[k][i]; i++) {
                char c = s->names[k][i];
                if (c < 0x20 || c > 0x7e) s->names[k][i] = ' ';
            }
            if (!s->names[k][0]) {
                set_default_slot_name(s->names[k], k + 1u);
            }
        }
    }

    U cfg_ok = 0;
    set_zfc_cfg(s->path_buf);
    if (read_exact(PTR(s->path_buf), PTR(s->cfg_readback), LUTCFG_BYTES)) {
        const U *w = s->cfg_readback;
        if (w[0] == LUTCFG_MAGIC && w[1] == 1u && w[15] == checksum(w, 15u) &&
            w[2] <= MAX_SLOTS && w[3] <= 1u &&
#ifdef FN_RECIPE
            1) {
#else
            (w[2] == 0 || (s->slot_mask & (1u << w[2])))) {
#endif
            s->active_slot = w[2];
            s->lv_enable = w[3];
            cfg_ok = 1u;
        }
    }
    if (!cfg_ok) {
        s->active_slot = first_slot(s->slot_mask);
        s->lv_enable = 1u;
    }

#ifdef FN_RECIPE
    fn_restore(s);
#endif
    apply_slot(s, m9_arena, m9_lut, lv_arena);
#ifdef FN_RECIPE
    if(s->active_slot && (!m9_lut || RD(m9_arena+M9_OFF_LUTSTATUS)!=1)) {
        s->active_slot=0; s->recipe->status=2;
        FN2(s->fn_lv_init)(lv_arena,0);
        format_display(s,lv_arena);
    }
#endif
    U er = compute_er(s, m9_arena, lv_arena, 0, 0, 0);
    s->last_er = er;
    WR(ER_SLOT_ADDR, er);
}

void m11_register_widget(struct m11_box *s, U val_widget, U val_slot) {
    if (s->display_text[1] == 0) select_cjk_font();
    U open_before = s->page_open ? 1u : 0u;
    s->val_widget = val_widget;
    s->val_slot = val_slot;
    s->page_open = 1u;
    klog_record(s, val_slot, s->page_obj, s->page_id, EV_ACT_WIDGET_REG,
                open_before | 2u | 4u, EV_RSN_NONE,
                s->active_slot, s->lv_enable, s->active_slot, s->lv_enable);
    barrier();
}

U m11_page_open(struct m11_box *s, U m9_arena, U lv_arena, U page_obj) {
    typedef U (*m9_exp_fn)(U, U, U);
    typedef U (*lv_exp_fn)(U, U, U);
    U open_before = s->page_open ? 1u : 0u;
    s->page_obj = page_obj;
    s->page_id = read_page_id(page_obj);
    klog_record(s, s->page_id, page_obj, s->page_id, EV_ACT_PAGE_OPEN,
                open_before | (s->page_open ? 2u : 0u) | 4u, EV_RSN_NONE,
                s->active_slot, s->lv_enable, s->active_slot, s->lv_enable);
    U m9_er = ((m9_exp_fn)(uintptr_t)(s->fn_m9_export | 1u))(m9_arena, s->m9_path, s->m9_log);
    U lv_er = ((lv_exp_fn)(uintptr_t)(s->fn_lv_export | 1u))(lv_arena, s->ref_path, 0);
    U io_err = (((m9_er | lv_er) & 0x700u) != 0);
    U quarantined = ((m9_er & 0x800u) != 0);
    U er = compute_er(s, m9_arena, lv_arena, io_err, quarantined, m9_er & 0xffu);
    s->last_er = er;
    WR(ER_SLOT_ADDR, er);
    if (BYTE(SD_MOUNT_FLAG) && try_enter(&s->locked)) {
        save_klog(s);
        barrier();
        s->locked = 0;
    }
    return er;
}

U m11_on_key(struct m11_box *s, U m9_arena, U m9_lut, U lv_arena, U key_code) {
    if (!s->page_open) return 0;
    U cur_page = CALL0(GET_TOP_PAGE_FN);
    U cur_page_id = 0u;
    int match = is_fw_page_active(s, cur_page, &cur_page_id);
    if (!match) {
        s->page_open = 0u;
        barrier();
        klog_record(s, key_code, cur_page, cur_page_id, EV_ACT_PAGE_LEFT,
                    1u, EV_RSN_PAGE_LEFT,
                    s->active_slot, s->lv_enable, s->active_slot, s->lv_enable);
        return 0;
    }
    if (key_code == KEY_UP || key_code == KEY_DOWN || key_code == DIAL_UP || key_code == DIAL_DOWN) {
        U b_slot = s->active_slot, b_lv = s->lv_enable;
        if (!try_enter(&s->locked)) {
            klog_record(s, key_code, cur_page, cur_page_id, EV_ACT_LOCKED_BUSY,
                        1u | 2u | 4u | 8u, EV_RSN_NONE, b_slot, b_lv, b_slot, b_lv);
            return 1u;
        }
        int dir = (key_code == KEY_DOWN || key_code == DIAL_DOWN) ? 1 : -1;
        s->active_slot = next_slot(s->slot_mask, s->active_slot, dir);
        s->switches++;
        apply_slot(s, m9_arena, m9_lut, lv_arena);
        save_cfg(s);
        U er = compute_er(s, m9_arena, lv_arena, (s->last_er & 0x400u) != 0, (s->last_er & 0x800u) != 0, s->last_er & 0xffu);
        s->last_er = er;
        WR(ER_SLOT_ADDR, er);
        refresh_widget(s);
        klog_record(s, key_code, cur_page, cur_page_id, EV_ACT_SLOT_SWITCH,
                    1u | 2u | 4u, EV_RSN_NONE, b_slot, b_lv, s->active_slot, s->lv_enable);
        barrier();
        s->locked = 0;
        return 1u;
    }
    if (key_code == KEY_RIGHT || key_code == KEY_OK_CENTER || key_code == KEY_OK) {
        U b_slot = s->active_slot, b_lv = s->lv_enable;
        if (!try_enter(&s->locked)) {
            klog_record(s, key_code, cur_page, cur_page_id, EV_ACT_LOCKED_BUSY,
                        1u | 2u | 4u | 8u, EV_RSN_NONE, b_slot, b_lv, b_slot, b_lv);
            return 1u;
        }
        s->lv_enable ^= 1u;
        s->switches++;
        apply_slot(s, m9_arena, m9_lut, lv_arena);
        save_cfg(s);
        U er = compute_er(s, m9_arena, lv_arena, (s->last_er & 0x400u) != 0, (s->last_er & 0x800u) != 0, s->last_er & 0xffu);
        s->last_er = er;
        WR(ER_SLOT_ADDR, er);
        refresh_widget(s);
        klog_record(s, key_code, cur_page, cur_page_id, EV_ACT_LV_TOGGLE,
                    1u | 2u | 4u, EV_RSN_NONE, b_slot, b_lv, s->active_slot, s->lv_enable);
        barrier();
        s->locked = 0;
        return 1u;
    }
    if (key_code == KEY_LEFT || key_code == KEY_BACK || key_code == KEY_MENU ||
        key_code == KEY_PLAY || key_code == KEY_DISP_BACK) {
        s->page_open = 0u;
        barrier();
        klog_record(s, key_code, cur_page, cur_page_id, EV_ACT_EXIT_KEY,
                    1u | 4u, EV_RSN_EXIT_KEY,
                    s->active_slot, s->lv_enable, s->active_slot, s->lv_enable);
        return 0;
    }
    /* Unknown / release / repeat / redraw / background events: pass through while keeping page_open = 1. */
    klog_record(s, key_code, cur_page, cur_page_id, EV_ACT_PASS_OTHER,
                1u | 2u | 4u, EV_RSN_NONE,
                s->active_slot, s->lv_enable, s->active_slot, s->lv_enable);
    return 0;
}

/* M13 Menu Framework entry points (reusing M11 state, config & LUT loading). */
U m11_select_slot(struct m11_box *s, U slot) {
#ifdef FN_RECIPE
    return fn_menu(s->recipe,CHANGE_SLOT,slot);
#else
    if (slot > MAX_SLOTS) return 0u;
    if (slot != 0u && !(s->slot_mask & (1u << slot))) return 0u;
    if (!try_enter(&s->locked)) return 0u;
    U b_slot = s->active_slot, b_lv = s->lv_enable;
    s->active_slot = slot;
    s->switches++;
    apply_slot(s, s->m9_arena_ptr, s->m9_lut, s->lv_arena_ptr);
    save_cfg(s);
    U er = compute_er(s, s->m9_arena_ptr, s->lv_arena_ptr,
                      (s->last_er & 0x400u) != 0, (s->last_er & 0x800u) != 0,
                      s->last_er & 0xffu);
    s->last_er = er;
    WR(ER_SLOT_ADDR, er);
    klog_record(s, slot, s->page_obj, s->page_id, EV_ACT_SLOT_SWITCH,
                1u | 2u | 4u, EV_RSN_NONE, b_slot, b_lv, s->active_slot, s->lv_enable);
    barrier();
    s->locked = 0;
    return 1u;
#endif
}

U m11_toggle_lv(struct m11_box *s) {
#ifdef FN_RECIPE
    return fn_menu(s->recipe,CHANGE_LV,0);
#else
    if (!try_enter(&s->locked)) return 0u;
    U b_slot = s->active_slot, b_lv = s->lv_enable;
    s->lv_enable ^= 1u;
    s->switches++;
    apply_slot(s, s->m9_arena_ptr, s->m9_lut, s->lv_arena_ptr);
    save_cfg(s);
    U er = compute_er(s, s->m9_arena_ptr, s->lv_arena_ptr,
                      (s->last_er & 0x400u) != 0, (s->last_er & 0x800u) != 0,
                      s->last_er & 0xffu);
    s->last_er = er;
    WR(ER_SLOT_ADDR, er);
    klog_record(s, s->lv_enable, s->page_obj, s->page_id, EV_ACT_LV_TOGGLE,
                1u | 2u | 4u, EV_RSN_NONE, b_slot, b_lv, s->active_slot, s->lv_enable);
    barrier();
    s->locked = 0;
    return 1u;
#endif
}

U m11_export_logs(struct m11_box *s) {
    return m11_page_open(s, s->m9_arena_ptr, s->lv_arena_ptr, s->page_obj);
}

/* Format slot label for menu UI. Returns 1 if UTF-16LE (BOM stripped), 0 if ASCII. */
U m11_get_slot_name(const struct m11_box *s, U slot, char *out, U zh) {
    if (slot == 0u) {
        if (zh) {
            /* "00 原片" (厂 0x5382 is missing in Z fc HANS_FONT=2; 原片 uses verified glyphs) */
            uint16_t *w = (uint16_t *)(void *)out;
            w[0] = '0'; w[1] = '0'; w[2] = ' '; w[3] = 0x539fu; w[4] = 0x7247u; w[5] = 0u;
            return 1u;
        }
        out[0] = '0'; out[1] = '0'; out[2] = ' '; out[3] = 'O'; out[4] = 'F'; out[5] = 'F'; out[6] = 0;
        return 0u;
    }
    if (slot > MAX_SLOTS) { out[0] = 0; return 0u; }
    const char *nm = s->names[slot - 1u];
    if (HALF(PTR(nm)) == 0xfeffu) {
        uint16_t *w = (uint16_t *)(void *)out;
        char d[2];
        fmt_2d(d, slot);
        w[0] = (uint16_t)d[0]; w[1] = (uint16_t)d[1]; w[2] = ' ';
        U idx = 3u;
        for (U k = 1u; k <= 8u; k++) {
            U c = HALF(PTR(nm) + 2u * k);
            if (!c) break;
            w[idx++] = (uint16_t)c;
        }
        w[idx] = 0u;
        return 1u;
    }
    fmt_2d(out, slot);
    out[2] = ' ';
    U idx = 3u;
    for (U i = 0u; i < 18u && nm[i]; i++) out[idx++] = nm[i];
    out[idx] = 0;
    return 0u;
}
