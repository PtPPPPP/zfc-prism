/* Native Nikon Z fc C 1.81 Extension Menu Framework runtime.
 * Freestanding Thumb-2, zero .rodata/VFP/div/__aeabi (all strings come from m->str_table). */
#include <stddef.h>
#include <stdint.h>

typedef uint32_t U;
#define RD(a) (*(volatile const U *)(uintptr_t)(a))
#define WR(a, v) (*(volatile U *)(uintptr_t)(a) = (v))
#define HALF(a) (*(volatile const uint16_t *)(uintptr_t)(a))
#define WR16(a, v) (*(volatile uint16_t *)(uintptr_t)(a) = (uint16_t)(v))
#define BYTE(a) (*(volatile const uint8_t *)(uintptr_t)(a))
#define PTR(p) ((U)(uintptr_t)(p))

#define CALL1(fn, a) (((U(*)(U))(uintptr_t)((fn) | 1u))(a))
#define CALL2(fn, a, b) (((U(*)(U, U))(uintptr_t)((fn) | 1u))(a, b))
#define CALL3(fn, a, b, c) (((U(*)(U, U, U))(uintptr_t)((fn) | 1u))(a, b, c))
#define MEMCPY_ARM(dst, src, n) (((U(*)(U, U, U))(uintptr_t)0x101989bcu)((dst), (src), (n)))

/* Verified Z fc C 1.81 UI anchors */
#define TAB_BAR_OBJ       0xc1836624u
#define PHOTO_OBJECT      0xc1836cacu
#define PAGE_OPEN_FN      0x10456d90u
#define PAGE_PREV_FN      0x10456daau
#define FOCUS_CTRL_FN     0x10454baau
#define ROW_LABEL_W_FN    0x1044f436u
#define ROW_VALUE_W_FN    0x1044f480u
#define WIDGET_FIND_FN    0x1044c1d4u
#define WIDGET_DIRTY_FN   0x1044c1eau
#define WIDGET_HIDE_FN    0x1044c674u
#define BIND_FN           0x1044c68au
#define REDRAW_CB         0x1044ba87u
#define REDRAW_TRIGGER_FN 0x1044bf70u
#define TEXT_ASCII_FN     0x1044cec2u
#define TEXT_UTF16_FN     0x1044cf1eu
#define STYLE_COPY_BASE   0xc20143a8u
#define UNICODE_STYLE     59u
#define UNICODE_STYLE_SIG 0x02642413u
#define HANS_FONT         2u
#define PROPERTY_GET_FN   0x1045d964u
#define LANGUAGE_KEY      0x1400u
#define LANG_ZH_HANS      26u
#define EVT_PREV          0x3afu

/* Page indices */
#define ROOT_PAGE      955u
#define PHOTO_LUT_PAGE 960u
#define PRESET_PAGE    961u
#define STATUS_PAGE    974u

/* Control IDs */
#define PHOTO_DIRECT_ID 0x23f3u
#define ROOT_ID_BASE    0x23f4u
#define LUT_ID_BASE     0x23f6u
#define STATUS_ID_BASE  0x23f9u
#define PICKER_ID_BASE  0x2400u

/* Text slots (verified free in Z fc C 1.81) */
#define SLOT_ROOT_TITLE   250u
#define SLOT_LUT_TITLE    251u
#define SLOT_PRESET_TITLE 252u
#define SLOT_STATUS_TITLE 253u
#define SLOT_DASH         277u
#define SLOT_EMPTY        278u

/* String table indices (paired ASCII, UTF-16LE pointers) */
#define S_ROOT    0u   /* Extensions / 扩展功能 */
#define S_STATUS  2u   /* Status / 状态 */
#define S_LUT     4u   /* Photo LUT / 照片色彩 */
#define S_PRESET  6u   /* Preset / 色彩预设 */
#define S_LV      8u   /* Liveview / 实时取景 */
#define S_EXPORT  10u  /* Export / 导出数据 */
#define S_ON      12u  /* ON / 开启 */
#define S_OFF     14u  /* OFF / 关闭 */
#define S_DONE    16u  /* Done / 完成 */
#define S_LOADED  18u  /* Loaded / 已加载 */
#define S_VERSION 20u  /* Version / 版本 */
#define S_SAVED   22u  /* Saved / 已保存 */
#define S_UNSAVED 24u  /* Unsaved / 未保存 */
#define S_RECORD  26u  /* Record / 记录 */
#define S_DASH    28u  /* -- */
#define S_EMPTY   29u  /* "" */
#define S_STAR    30u  /* "*" */
#define S_NOMEM   31u  /* "NO MEM" */
#define S_NOLV    32u  /* "NO LV" */

#define M11_OFF_SLOT_MASK   0u
#define M11_OFF_ACTIVE_SLOT 4u
#define M11_OFF_LV_ENABLE   8u
#define M11_OFF_LAST_ER     36u
#define M11_OFF_M9_LUT      132u
#define LV_OFF_LUTSTATUS    0u

#ifdef M14
#include "shutter_sound.h"
#ifdef M15
#include "view_assist.h"
#endif
#endif

struct zfc_menu_box {
    U ready;
    U m11_box;
    U m9_arena;
    U lv_arena;
    U fn_select_slot;
    U fn_toggle_lv;
    U fn_export_logs;
    U fn_get_slot_name;
    U root_tmpl;
    U leaf_tmpl;
    U root_meta_ascii;
    U root_meta_utf16;
    U lut_meta_ascii;
    U lut_meta_utf16;
    U picker_meta_ascii;
    U picker_meta_utf16;
    U status_meta_ascii;
    U status_meta_utf16;
    U photo_ctrls_ascii;
    U photo_ctrls_utf16;
    U photo_meta;
    U picker_count;
    U export_done;
    U last_er;
    U str_table;
    U picker_geom;
    U label_slots[8];
    U value_slots[8];
    U picker_slots[17];
    /* 44-byte native page objects (11 u32 each) */
    _Alignas(16) U root_page[11];
    _Alignas(16) U lut_page[11];
    _Alignas(16) U picker_page[11];
    _Alignas(16) U status_page[11];
    _Alignas(16) char text_buf[64];
    uint8_t lbl_wide_mask;
    uint8_t val_wide_mask;
#ifdef M14
    _Alignas(16) U sound_page[11];
    U sound_meta[2];
    _Alignas(16) struct sound snd;
#ifdef M15
    U view_page[11];
    U view_meta[2];
    _Alignas(16) struct view view;
#endif
#endif
};

_Static_assert(offsetof(struct zfc_menu_box, str_table) == 96u, "str_table");
_Static_assert(offsetof(struct zfc_menu_box, picker_geom) == 100u, "picker_geom");
_Static_assert(offsetof(struct zfc_menu_box, label_slots) == 104u, "label_slots");
_Static_assert(offsetof(struct zfc_menu_box, value_slots) == 136u, "value_slots");
_Static_assert(offsetof(struct zfc_menu_box, picker_slots) == 168u, "picker_slots");
_Static_assert(offsetof(struct zfc_menu_box, root_page) == 240u, "root_page");
_Static_assert(offsetof(struct zfc_menu_box, lut_page) == 288u, "lut_page");
_Static_assert(offsetof(struct zfc_menu_box, picker_page) == 336u, "picker_page");
_Static_assert(offsetof(struct zfc_menu_box, status_page) == 384u, "status_page");
#ifdef M14
_Static_assert(offsetof(struct zfc_menu_box,sound_page)==512, "sound page");
_Static_assert(offsetof(struct zfc_menu_box,sound_meta)==556, "sound metadata");
_Static_assert(offsetof(struct zfc_menu_box,snd)==576, "sound state");
#ifdef M15
_Static_assert(offsetof(struct zfc_menu_box,view_page)==832,"view page");
_Static_assert(offsetof(struct zfc_menu_box,view_meta)==876,"view metadata");
_Static_assert(offsetof(struct zfc_menu_box,view)==896,"view state");
#endif
#else
_Static_assert(sizeof(struct zfc_menu_box) <= 512u, "zfc_menu_box size");
#endif

static inline int is_zh(void) {
    return CALL1(PROPERTY_GET_FN, LANGUAGE_KEY) == LANG_ZH_HANS;
}

static inline void select_hans_font(void) {
    volatile uint8_t *p = (volatile uint8_t *)(uintptr_t)(STYLE_COPY_BASE + UNICODE_STYLE * 16u);
    if (RD(PTR(p)) == UNICODE_STYLE_SIG) *p = HANS_FONT;
}

static inline U str_ptr(const struct zfc_menu_box *m, U idx) {
    return RD(m->str_table + idx * 4u);
}

static void put_ascii_p(U slot, U ptr) {
    CALL3(TEXT_ASCII_FN, ptr, slot, 0u);
}

static void put_u16_p(U slot, U ptr) {
    CALL3(TEXT_UTF16_FN, ptr, slot, UNICODE_STYLE);
    select_hans_font();
}

static void put_pair(const struct zfc_menu_box *m, U slot, U pair_idx, int zh) {
    if (zh) put_u16_p(slot, str_ptr(m, pair_idx + 1u));
    else put_ascii_p(slot, str_ptr(m, pair_idx));
}

static void put_ascii_auto(U slot, const char *s, int zh) {
    if (!zh) {
        put_ascii_p(slot, PTR(s));
        return;
    }
    uint16_t w[32];
    U i = 0u;
    while (s[i] && i < 31u) {
        w[i] = (uint16_t)(uint8_t)s[i];
        i++;
    }
    w[i] = 0u;
    put_u16_p(slot, PTR(w));
}

static void fmt_hex8(char *out, U v) {
    out[0] = '0'; out[1] = 'x';
    for (int i = 0; i < 8; i++) {
        U nib = (v >> ((7 - i) * 4)) & 0xfu;
        out[2 + i] = (char)(nib < 10u ? '0' + nib : 'A' + nib - 10u);
    }
    out[10] = 0;
}

static void fmt_u32(char *out, U v) {
    char tmp[12];
    int n = 0;
    if (v == 0u) { out[0] = '0'; out[1] = 0; return; }
    while (v > 0u && n < 10) {
        U q = 0u;
        while (v >= 10u) { v -= 10u; q++; }
        tmp[n++] = (char)('0' + v);
        v = q;
    }
    for (int i = 0; i < n; i++) out[i] = tmp[n - 1 - i];
    out[n] = 0;
}

static void fmt_ver_row(char *out, U active, U mask_cnt) {
    out[0] = 'M'; out[1] = '1'; out[2] = '3'; out[3] = ' ';
    int p = 4;
    fmt_u32(out + p, mask_cnt);
    while (out[p]) p++;
    out[p++] = ' '; out[p++] = 'S';
    fmt_u32(out + p, active);
    while (out[p]) p++;
    out[p] = 0;
}

static U count_bits(U mask) {
    U n = 0u;
    for (U k = 1u; k <= 16u; k++) if (mask & (1u << k)) n++;
    return n;
}

static U put_slot_label(struct zfc_menu_box *m, U slot, U text_slot, int zh) {
    typedef U (*get_name_fn)(U, U, char *, U);
    U wide = ((get_name_fn)(uintptr_t)(m->fn_get_slot_name | 1u))(m->m11_box, slot, m->text_buf, (U)zh);
    if (wide) put_u16_p(text_slot, PTR(m->text_buf));
    else put_ascii_p(text_slot, PTR(m->text_buf));
    return wide;
}

static void sync_page_metas(struct zfc_menu_box *m, int zh) {
#ifdef M14
    m->sound_page[10]=m->sound_meta[zh];
#ifdef M15
    m->view_page[10]=m->view_meta[zh];
#endif
#endif
    m->root_page[10]   = zh ? m->root_meta_utf16   : m->root_meta_ascii;
    m->lut_page[10]    = zh ? m->lut_meta_utf16    : m->lut_meta_ascii;
    m->picker_page[10] = zh ? m->picker_meta_utf16 : m->picker_meta_ascii;
    m->status_page[10] = zh ? m->status_meta_utf16 : m->status_meta_ascii;
}

static void bind_row_widgets(U page_obj, U row, U lbl_slot, U val_slot, int lbl_wide, int val_wide) {
    U pw = RD(page_obj + 0x24u);
    if (!pw) return;
    U lw = CALL3(ROW_LABEL_W_FN, pw, 1u, row);
    if (lw) {
        if (lw >= 0xc0000000u) WR(lw + 12u, lbl_wide ? 3u : 2u);
        CALL2(BIND_FN, lw, lbl_slot);
    }
    U vw = CALL3(ROW_VALUE_W_FN, pw, row, 0u);
    if (vw) {
        if (vw >= 0xc0000000u) WR(vw + 12u, val_wide ? 3u : 2u);
        CALL2(BIND_FN, vw, val_slot);
    }
}

#ifdef M14
static void sound_label(struct zfc_menu_box *m,U slot,int zh) {
    U n=m->snd.slot;
    if(n<3) put_pair(m,slot,n==0?S_OFF:n==1?S_STOCK:S_WAV,zh);
    else {
        char num[2];
        num[0]=(char)('0'+n-2); num[1]=0;
        put_ascii_auto(slot,num,zh);
    }
}
static void sound_rows(struct zfc_menu_box *m,int zh) {
    struct sound *s=&m->snd;
    put_pair(m,SOUND_TITLE,S_SOUND,zh);
    for(U i=0;i<4;i++) put_pair(m,m->label_slots[i],S_FILE+2*i,zh);
    sound_label(m,m->value_slots[0],zh);
    fmt_u32(m->text_buf,s->gain*25);
    U n=s->gain<4?2:3;
    m->text_buf[n]='%'; m->text_buf[n+1]=0;
    put_ascii_auto(m->value_slots[1],m->text_buf,zh);
    U test=s->last_row==2?s->result:0;
    U state=!s->saved?S_UNSAVED:s->slot>=2 && !s->length?S_STOCK:
            s->last_row==3?s->result:s->length?S_LOADED:0;
    if(s->result==S_BUSY) test=S_BUSY;
    for(U i=2;i<4;i++) {
        U v=i==2?test:state;
        if(v) put_pair(m,m->value_slots[i],v,zh);
        else put_ascii_auto(m->value_slots[i],(const char *)(uintptr_t)str_ptr(m,S_DASH),zh);
    }
}
#endif

#ifdef M15
static void view_rows(struct zfc_menu_box *m,int zh) {
    struct view *v=&m->view;
    put_pair(m,VIEW_TITLE,S_VIEW,zh);
    for(U i=0;i<4;i++) put_pair(m,m->label_slots[i],S_VIEW+2+2*i,zh);
    put_pair(m,m->label_slots[4],S_SCOPE,zh);
    put_pair(m,m->label_slots[5],S_MASK,zh);
    put_pair(m,m->value_slots[0],v->focal==2?S_ALL:v->focal?S_ON:S_OFF,zh);
    if(v->pattern) {
        fmt_u32(m->text_buf,v->pattern);
        put_ascii_auto(m->value_slots[1],m->text_buf,zh);
    } else put_pair(m,m->value_slots[1],S_OFF,zh);
    U level=v->level==0?255:v->level==1?248:235-11*(v->level-2);
    fmt_u32(m->text_buf,level);
    put_ascii_auto(m->value_slots[2],m->text_buf,zh);
    U mode=v->hist==0?S_NATIVE:v->hist==1?S_NATIVE+2:v->hist==2?S_ALL:S_OFF;
    put_pair(m,m->value_slots[3],mode,zh);
    U scope_s=v->scope==0?S_NATIVE:v->scope==1?S_RGB:v->scope==2?S_WAVE:v->scope==3?S_PARADE:S_FCOLOR;
    put_pair(m,m->value_slots[4],scope_s,zh);
    U mask_s=v->mask==0?S_OFF:v->mask==1?S_XPAN:v->mask==2?S_CINE:v->mask==3?S_WIDE:S_SQUARE;
    put_pair(m,m->value_slots[5],mask_s,zh);
}
#endif

void zfc_menu_fill_page(struct zfc_menu_box *m, U page_idx, U top_row) {
    if (!m || !m->ready) return;
    int zh = is_zh();
    sync_page_metas(m, zh);
    m->lbl_wide_mask = zh ? 0xffu : 0u;
    m->val_wide_mask = zh ? 0xffu : 0u;
    put_ascii_auto(SLOT_DASH, (const char *)(uintptr_t)str_ptr(m, S_DASH), zh);
    put_ascii_auto(SLOT_EMPTY, (const char *)(uintptr_t)str_ptr(m, S_EMPTY), zh);
    put_pair(m, SLOT_LUT_TITLE, S_LUT, zh);

    U active = RD(m->m11_box + M11_OFF_ACTIVE_SLOT);
    U lv_en  = RD(m->m11_box + M11_OFF_LV_ENABLE);
    U mask   = RD(m->m11_box + M11_OFF_SLOT_MASK);

    if (page_idx == ROOT_PAGE) {
        put_pair(m, SLOT_ROOT_TITLE, S_ROOT, zh);
        put_pair(m, m->label_slots[0], S_STATUS, zh);
        put_pair(m, m->value_slots[0], S_LOADED, zh);
        put_pair(m, m->label_slots[1], S_LUT, zh);
        if (put_slot_label(m, active, m->value_slots[1], zh)) m->val_wide_mask |= (uint8_t)(1u << 1);
#ifdef M14
        put_pair(m,m->label_slots[2],S_SOUND,zh);
        sound_label(m,m->value_slots[2],zh);
#ifdef M15
        put_pair(m,m->label_slots[3],S_VIEW,zh);
        if(!m->view.saved) put_pair(m,m->value_slots[3],S_UNSAVED,zh);
        else put_ascii_auto(m->value_slots[3],(const char *)(uintptr_t)str_ptr(m,S_DASH),zh);
    } else if(page_idx==VIEW_PAGE) {
        view_rows(m,zh);
#endif
    } else if(page_idx==SOUND_PAGE) {
        sound_rows(m,zh);
#endif
    } else if (page_idx == PHOTO_LUT_PAGE) {
        put_pair(m, SLOT_LUT_TITLE, S_LUT, zh);
        put_pair(m, m->label_slots[0], S_PRESET, zh);
        if (put_slot_label(m, active, m->value_slots[0], zh)) m->val_wide_mask |= (uint8_t)(1u << 0);
        put_pair(m, m->label_slots[1], S_LV, zh);
        put_pair(m, m->value_slots[1], lv_en ? S_ON : S_OFF, zh);
        put_pair(m, m->label_slots[2], S_EXPORT, zh);
        if (m->export_done) put_pair(m, m->value_slots[2], S_DONE, zh);
        else put_ascii_auto(m->value_slots[2], (const char *)(uintptr_t)str_ptr(m, S_DASH), zh);
    } else if (page_idx == PRESET_PAGE) {
        put_pair(m, SLOT_PRESET_TITLE, S_PRESET, zh);
        for (U r = 0u; r < 8u; r++) {
            U idx = top_row + r;
            if (idx >= m->picker_count) {
                put_ascii_auto(m->label_slots[r], (const char *)(uintptr_t)str_ptr(m, S_EMPTY), zh);
                put_ascii_auto(m->value_slots[r], (const char *)(uintptr_t)str_ptr(m, S_EMPTY), zh);
                continue;
            }
            U slot = m->picker_slots[idx];
            if (put_slot_label(m, slot, m->label_slots[r], zh)) m->lbl_wide_mask |= (uint8_t)(1u << r);
            put_ascii_auto(m->value_slots[r], (const char *)(uintptr_t)str_ptr(m, (slot == active) ? S_STAR : S_EMPTY), zh);
        }
    } else if (page_idx == STATUS_PAGE) {
        put_pair(m, SLOT_STATUS_TITLE, S_STATUS, zh);
        put_pair(m, m->label_slots[0], S_STATUS, zh);
        if (RD(m->m11_box + M11_OFF_M9_LUT)) put_pair(m, m->value_slots[0], S_LOADED, zh);
        else put_ascii_auto(m->value_slots[0], (const char *)(uintptr_t)str_ptr(m, S_NOMEM), zh);
        put_pair(m, m->label_slots[1], S_VERSION, zh);
        fmt_ver_row(m->text_buf, active, count_bits(mask));
#ifdef M15
        m->text_buf[2]='5';
#elif defined(M14)
        m->text_buf[2]='4';
#endif
        put_ascii_auto(m->value_slots[1], m->text_buf, zh);
        put_pair(m, m->label_slots[2], S_LV, zh);
        U lv_ok = RD(m->lv_arena + LV_OFF_LUTSTATUS) == 1u;
        if (!lv_en) put_pair(m, m->value_slots[2], S_OFF, zh);
        else if (lv_ok) put_pair(m, m->value_slots[2], S_ON, zh);
        else put_ascii_auto(m->value_slots[2], (const char *)(uintptr_t)str_ptr(m, S_NOLV), zh);
        put_pair(m, m->label_slots[3], S_RECORD, zh);
        fmt_hex8(m->text_buf, m->last_er ? m->last_er : RD(m->m11_box + M11_OFF_LAST_ER));
        put_ascii_auto(m->value_slots[3], m->text_buf, zh);
        put_pair(m, m->label_slots[4], S_EXPORT, zh);
        if (m->export_done) put_pair(m, m->value_slots[4], S_DONE, zh);
        else if (BYTE(0xc180ffe4u)) put_pair(m, m->value_slots[4], S_SAVED, zh);
        else put_pair(m, m->value_slots[4], S_UNSAVED, zh);
    }
}

void zfc_menu_init(struct zfc_menu_box *m) {
    MEMCPY_ARM(PTR(m->root_page),   m->root_tmpl, 44u);
    MEMCPY_ARM(PTR(m->lut_page),    m->leaf_tmpl, 44u);
    MEMCPY_ARM(PTR(m->picker_page), m->leaf_tmpl, 44u);
    MEMCPY_ARM(PTR(m->status_page), m->leaf_tmpl, 44u);

    m->root_page[0]   = (ROOT_PAGE      << 16) | 2u;
    m->lut_page[0]    = (PHOTO_LUT_PAGE << 16) | 2u;
    m->picker_page[0] = (PRESET_PAGE    << 16) | 2u;
    m->status_page[0] = (STATUS_PAGE    << 16) | 2u;

    m->root_page[1]   = TAB_BAR_OBJ;
    m->lut_page[1]    = PTR(m->root_page);
    m->picker_page[1] = PTR(m->lut_page);
    m->status_page[1] = PTR(m->root_page);

    for (U i = 2u; i < 10u; i++) {
        m->root_page[i]   = (i == 4u) ? m->root_page[4]   : 0u;
        m->lut_page[i]    = (i == 4u) ? m->lut_page[4]    : 0u;
        m->picker_page[i] = (i == 4u) ? m->picker_page[4] : 0u;
        m->status_page[i] = (i == 4u) ? m->status_page[4] : 0u;
    }

    U mask = RD(m->m11_box + M11_OFF_SLOT_MASK);
    U cnt = 0u;
    m->picker_slots[cnt++] = 0u;
    for (U k = 1u; k <= 16u; k++) {
        if (mask & (1u << k)) m->picker_slots[cnt++] = k;
    }
    m->picker_count = cnt;
    U vis = (cnt < 8u) ? cnt : 8u;
    U rows_word = (vis << 16) | cnt;
    WR(m->picker_meta_ascii + 20u, rows_word);
    WR(m->picker_meta_utf16 + 20u, rows_word);
    if (m->picker_geom) WR(m->picker_geom, vis);

#ifdef M14
    MEMCPY_ARM(PTR(m->sound_page),PTR(m->status_page),44u);
    m->sound_page[0]=(SOUND_PAGE<<16)|2;
    sound_init(&m->snd);
#ifdef M15
    MEMCPY_ARM(PTR(m->view_page),PTR(m->status_page),44u);
    m->view_page[0]=(VIEW_PAGE<<16)|2;
    view_init(&m->view);
#endif
#endif
    m->export_done = 0u;
    m->last_er = RD(m->m11_box + M11_OFF_LAST_ER);
    m->ready = 1u;
    sync_page_metas(m, is_zh());
}

U zfc_menu_get_page(struct zfc_menu_box *m, U grp, U idx) {
    if (!m || !m->ready || grp != 2u) return 0u;
#ifdef M14
    if(idx==SOUND_PAGE) return PTR(m->sound_page);
#ifdef M15
    if(idx==VIEW_PAGE) return PTR(m->view_page);
#endif
#endif
    if (idx == ROOT_PAGE)      return PTR(m->root_page);
    if (idx == PHOTO_LUT_PAGE) return PTR(m->lut_page);
    if (idx == PRESET_PAGE)    return PTR(m->picker_page);
    if (idx == STATUS_PAGE)    return PTR(m->status_page);
    return 0u;
}

U zfc_menu_is_owned(struct zfc_menu_box *m, U page_obj) {
    if (!m || !m->ready) return 0u;
#ifdef M14
    if(page_obj==PTR(m->sound_page)) return 1;
#ifdef M15
    if(page_obj==PTR(m->view_page)) return 1;
#endif
#endif
    return page_obj == PTR(m->root_page) || page_obj == PTR(m->lut_page) ||
           page_obj == PTR(m->picker_page) || page_obj == PTR(m->status_page);
}

static void reset_page_top(U *page) {
    WR16(PTR(page) + 22u, 0u);
    WR16(PTR(page) + 24u, 0u);
}

static void open_ext_page(struct zfc_menu_box *m, U page_idx, U *page, U focus_id) {
    int zh = is_zh();
    sync_page_metas(m, zh);
    if (focus_id) CALL2(FOCUS_CTRL_FN, PTR(page), focus_id);
    zfc_menu_fill_page(m, page_idx, (U)HALF(PTR(page) + 24u));
    CALL2(PAGE_OPEN_FN, 2u, page_idx);
    CALL3(REDRAW_TRIGGER_FN, REDRAW_CB, 3u, 7u);
}

void zfc_menu_open_root(struct zfc_menu_box *m) {
    if (!m || !m->ready) return;
    m->root_page[1] = TAB_BAR_OBJ;
    reset_page_top(m->root_page);
    open_ext_page(m, ROOT_PAGE, m->root_page, ROOT_ID_BASE);
}

void zfc_menu_open_direct_lut(struct zfc_menu_box *m) {
    if (!m || !m->ready) return;
    m->lut_page[1] = TAB_BAR_OBJ;
    reset_page_top(m->lut_page);
    open_ext_page(m, PHOTO_LUT_PAGE, m->lut_page, LUT_ID_BASE);
}

U zfc_menu_prepare_row(struct zfc_menu_box *m, U page_obj, U ctrl_ptr) {
    if (!m || !m->ready) return ctrl_ptr;
    int zh = is_zh();
    if (page_obj == PHOTO_OBJECT) {
        if (HALF(ctrl_ptr + 24u) == PHOTO_DIRECT_ID) {
            U tbl = zh ? m->photo_ctrls_utf16 : m->photo_ctrls_ascii;
            WR(m->photo_meta + 12u, tbl);
            put_pair(m, SLOT_LUT_TITLE, S_LUT, zh);
            put_ascii_auto(SLOT_DASH, (const char *)(uintptr_t)str_ptr(m, S_DASH), zh);
            return tbl + 34u * 28u;
        }
        return ctrl_ptr;
    }
    if (!zfc_menu_is_owned(m, page_obj)) return ctrl_ptr;
    U page_idx = (U)HALF(page_obj + 2u);
    U top = (U)HALF(page_obj + 24u);
    zfc_menu_fill_page(m, page_idx, top);
    U meta = RD(page_obj + 0x28u);
    U tbl = RD(meta + 12u);
    if (!tbl || !ctrl_ptr) return ctrl_ptr;
    U cid = (U)HALF(ctrl_ptr + 24u);
    U cnt = (U)HALF(meta + 20u);
    for (U i = 0u; i < cnt; i++) {
        U desc = tbl + i * 28u;
        if ((U)HALF(desc + 24u) == cid) return desc;
    }
    return ctrl_ptr;
}

void zfc_menu_on_rows_build(struct zfc_menu_box *m, U page_obj) {
    if (!m || !m->ready || !zfc_menu_is_owned(m, page_obj)) return;
    U page_idx = (U)HALF(page_obj + 2u);
    U top = (U)HALF(page_obj + 24u);
    zfc_menu_fill_page(m, page_idx, top);
    U meta = RD(page_obj + 0x28u);
    U vis = (U)HALF(meta + 22u);
    if (vis > 8u) vis = 8u;
    for (U r = 0u; r < vis; r++) {
        bind_row_widgets(page_obj, r, m->label_slots[r], m->value_slots[r],
                         (int)((m->lbl_wide_mask >> r) & 1u),
                         (int)((m->val_wide_mask >> r) & 1u));
    }
}

void zfc_menu_render(struct zfc_menu_box *m, U page_obj) {
    if (!m || !m->ready || !zfc_menu_is_owned(m, page_obj)) return;
    zfc_menu_on_rows_build(m, page_obj);
    int zh = is_zh();
    U page_idx = (U)HALF(page_obj + 2u);
    U root_w = RD(page_obj + 12u);
    if (!root_w) return;
    U title_id = 0x0a15u;
    U title_slot = SLOT_ROOT_TITLE;
    if (page_idx == PHOTO_LUT_PAGE) {
        title_id = 0x2418u;
        title_slot = SLOT_LUT_TITLE;
    } else if (page_idx == PRESET_PAGE) {
        title_id = 0x2419u;
        title_slot = SLOT_PRESET_TITLE;
    } else if (page_idx == STATUS_PAGE) {
        title_id = 0x241au;
        title_slot = SLOT_STATUS_TITLE;
    }
#ifdef M14
    if(page_idx==SOUND_PAGE) { title_id=0x2420; title_slot=SOUND_TITLE; }
#ifdef M15
    if(page_idx==VIEW_PAGE) { title_id=0x2428; title_slot=VIEW_TITLE; }
#endif
#endif
    U tw = CALL2(WIDGET_FIND_FN, title_id, root_w);
    if (tw) {
        if (tw >= 0xc0000000u) WR(tw + 12u, zh ? 3u : 2u);
        CALL2(BIND_FN, tw, title_slot);
        CALL1(WIDGET_DIRTY_FN, tw);
    }
    if (page_idx == ROOT_PAGE) {
        U bw = CALL2(WIDGET_FIND_FN, 0x0a16u, root_w);
        if (bw) {
            if (bw >= 0xc0000000u) WR(bw + 12u, 2u);
            CALL2(BIND_FN, bw, SLOT_EMPTY);
        }
        U back_w = CALL2(WIDGET_FIND_FN, 4u, root_w);
        if (back_w) CALL2(WIDGET_HIDE_FN, back_w, 1u);
    }
}

static void return_to_parent(struct zfc_menu_box *m, U *page) {
    U parent = page[1];
    if (parent == TAB_BAR_OBJ || parent == 0u) {
        U prev = CALL1(PAGE_PREV_FN, EVT_PREV);
        CALL2(PAGE_OPEN_FN, 2u, prev);
    } else {
        U pidx = (U)HALF(parent + 2u);
        zfc_menu_fill_page(m, pidx, (U)HALF(parent + 24u));
        CALL2(PAGE_OPEN_FN, 2u, pidx);
        CALL3(REDRAW_TRIGGER_FN, REDRAW_CB, 3u, 7u);
    }
}

void zfc_menu_action(struct zfc_menu_box *m, U page_obj, U ev) {
    (void)ev;
    if (!m || !m->ready) return;
    U page_idx = (U)HALF(page_obj + 2u);
    U row = (U)HALF(page_obj + 22u) + (U)HALF(page_obj + 24u);
    typedef U (*sel_fn)(U, U);
    typedef U (*tgl_fn)(U);
    typedef U (*exp_fn)(U);

    if (page_idx == ROOT_PAGE) {
        if (row == 0u) {
#ifdef M14
            sound_export(&m->snd);
#ifdef M15
            view_export(&m->view);
#endif
#endif
            m->last_er = ((exp_fn)(uintptr_t)(m->fn_export_logs | 1u))(m->m11_box);
            m->export_done = 1u;
            m->status_page[1] = PTR(m->root_page);
            reset_page_top(m->status_page);
            open_ext_page(m, STATUS_PAGE, m->status_page, STATUS_ID_BASE);
        } else if (row == 1u) {
            m->lut_page[1] = PTR(m->root_page);
            reset_page_top(m->lut_page);
            open_ext_page(m, PHOTO_LUT_PAGE, m->lut_page, LUT_ID_BASE);
#ifdef M14
        } else if(row==2) {
            sound_export(&m->snd);
            reset_page_top(m->sound_page);
            open_ext_page(m,SOUND_PAGE,m->sound_page,0x241c);
#ifdef M15
        } else if(row==3) {
            reset_page_top(m->view_page);
            open_ext_page(m,VIEW_PAGE,m->view_page,0x2422);
#endif
        }
    } else if(page_idx==SOUND_PAGE && row<4) {
        sound_action(&m->snd,row);
        open_ext_page(m,SOUND_PAGE,m->sound_page,0x241c+row);
#ifdef M15
    } else if(page_idx==VIEW_PAGE && row<6) {
        view_action(&m->view,row);
        open_ext_page(m,VIEW_PAGE,m->view_page,0x2422+row);
#endif
#else
        }
#endif
    } else if (page_idx == PHOTO_LUT_PAGE) {
        if (row == 0u) {
            m->picker_page[1] = PTR(m->lut_page);
            U active = RD(m->m11_box + M11_OFF_ACTIVE_SLOT);
            U focus_id = PICKER_ID_BASE;
            for (U i = 0u; i < m->picker_count; i++) {
                if (m->picker_slots[i] == active) {
                    focus_id = PICKER_ID_BASE + i;
                    break;
                }
            }
            reset_page_top(m->picker_page);
            open_ext_page(m, PRESET_PAGE, m->picker_page, focus_id);
        } else if (row == 1u) {
            ((tgl_fn)(uintptr_t)(m->fn_toggle_lv | 1u))(m->m11_box);
            m->last_er = RD(m->m11_box + M11_OFF_LAST_ER);
            open_ext_page(m, PHOTO_LUT_PAGE, m->lut_page, LUT_ID_BASE + 1u);
        } else if (row == 2u) {
            m->last_er = ((exp_fn)(uintptr_t)(m->fn_export_logs | 1u))(m->m11_box);
            m->export_done = 1u;
            open_ext_page(m, PHOTO_LUT_PAGE, m->lut_page, LUT_ID_BASE + 2u);
        }
    } else if (page_idx == PRESET_PAGE) {
        if (row < m->picker_count) {
            U slot = m->picker_slots[row];
            ((sel_fn)(uintptr_t)(m->fn_select_slot | 1u))(m->m11_box, slot);
            m->last_er = RD(m->m11_box + M11_OFF_LAST_ER);
        }
        return_to_parent(m, m->picker_page);
    } else if (page_idx == STATUS_PAGE) {
        if (row == 4u) {
            m->last_er = ((exp_fn)(uintptr_t)(m->fn_export_logs | 1u))(m->m11_box);
            m->export_done = 1u;
            open_ext_page(m, STATUS_PAGE, m->status_page, STATUS_ID_BASE + 4u);
        } else {
            return_to_parent(m, m->status_page);
        }
    }
}
