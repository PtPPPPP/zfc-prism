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
#ifdef M16
#define FX_DECLS_ONLY
#ifdef CAPTURE_OPTIONS
#include "capture_options.h"
#endif
#include "photo_fx.h"
#ifdef FN_RECIPE
#include "fn_recipe_abi.h"
#define RECIPE(m) ((struct recipe *)(uintptr_t)RD((m)->m11_box+144))
static void recipe_action(struct recipe *r,U kind,U value) {
    ((U(*)(struct recipe *,U,U))(uintptr_t)(r->menu|1u))(r,kind,value);
}
static int fx_begin(struct recipe *r) {
    U empty=0;
    if(!__atomic_compare_exchange_n(&r->gate,&empty,1,1,__ATOMIC_ACQUIRE,__ATOMIC_RELAXED)) return 0;
    int ok=r->status!=1 && !r->writing;
    if(ok) r->writing=1;
    __atomic_store_n(&r->gate,0,__ATOMIC_RELEASE);
    return ok;
}
#endif
#define FX_PAGE        964u
#define NP3_PAGE       965u
#define FX_TITLE       271u
#define NP3_TITLE      272u
#define ROOT_FX_ID     0x2429u
#define LUT_STRENGTH_ID 0x242Au
#define LUT_NP3_ID     0x242Bu
#define FX_ID_BASE     0x242Cu
#define FX_TITLE_ID    0x2433u
#define NP3_ID_BASE    0x2434u
#define NP3_TITLE_ID   0x2445u

#define S_FX_MENU      87u
#define S_FX_STR       89u
#define S_FX_NP3       91u
#define S_FX_SOFT      93u
#define S_FX_SFTL      95u
#define S_FX_WMIST     97u
#define S_FX_BMIST     99u
#define S_FX_LOW       101u
#define S_FX_MID       103u
#define S_FX_HIGH      105u
#define S_FX_GRAIN     107u
#define S_FX_GRNL      109u
#define S_FX_GRNN      111u
#define S_FX_STAMP     113u
#define S_FX_STMPST    115u
#define S_FX_ORG       117u
#define S_FX_RED       119u
#define S_FX_YEL       121u
#define S_FX_WHT       123u
#define S_FX_ORGG      125u
#define S_FX_REDG      127u
#define S_FX_YELG      129u
#define S_FX_WHTG      131u
#define NP3_OFF_ENTRIES 1912u
#define NP3_ENTRY_BYTES 884u
#define NP3_OFF_SLOT    8u
#endif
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
#ifdef LIVE_PHOTO
    uint8_t lp_unsaved;  /* uses padding before sound_page */
#endif
#ifdef M14
    _Alignas(16) U sound_page[11];
    U sound_meta[2];
    _Alignas(16) struct sound snd;
#ifdef M15
    U view_page[11];
    U view_meta[2];
    _Alignas(16) struct view view;
#ifdef M16
    _Alignas(16) U fx_page[11];
    U fx_meta[2];
    _Alignas(16) U np3_page[11];
    U np3_meta[2];
    U fx_state_ptr;
    U np3_box_ptr;
    U fn_np3_scan;
    U fn_np3_select;
    U np3_picker_geom;
    U np3_picker_count;
    U np3_picker_slots[17];
#ifdef CAPTURE_OPTIONS
    U cap_page[11], cap_meta[2];
    struct capture cap;
#endif
#endif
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
#ifdef M16
_Static_assert(offsetof(struct zfc_menu_box,fx_page)==1216,"fx page");
_Static_assert(offsetof(struct zfc_menu_box,fx_meta)==1260,"fx metadata");
_Static_assert(offsetof(struct zfc_menu_box,np3_page)==1280,"np3 page");
_Static_assert(offsetof(struct zfc_menu_box,np3_meta)==1324,"np3 metadata");
_Static_assert(offsetof(struct zfc_menu_box,fx_state_ptr)==1332,"fx_state_ptr");
_Static_assert(sizeof(struct zfc_menu_box)<=1536,"menu box m16");
#ifdef CAPTURE_OPTIONS
_Static_assert(offsetof(struct zfc_menu_box,cap_page)==1424,"capture page");
_Static_assert(offsetof(struct zfc_menu_box,cap)==1476,"capture state");
#endif
#endif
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
#ifdef FN_RECIPE
    else put_ascii_auto(text_slot, m->text_buf, zh);
#else
    else put_ascii_p(text_slot, PTR(m->text_buf));
#endif
    return wide;
}

#ifdef BATCH3
#define AF_PAGE 967u
#define AF_OBJ(m) ((U *)str_ptr(m,274))
#define B3(m) str_ptr(m,272)
#ifdef CAPTURE_OPTIONS
#define AF_ROW 7u
#else
#define AF_ROW 1u
#endif
static void skin_row(struct zfc_menu_box *m,U i,int zh) {
    U level=RD(B3(m));
    put_pair(m,m->label_slots[i],277,zh);
    put_pair(m,m->value_slots[i],level?277+level*2:S_OFF,zh);
}
#endif

#ifdef LIVE_PHOTO
#define LP_STATE(m)     str_ptr(m, 304u)
#define LP_SELECT_FN(m) str_ptr(m, 305u)
#define LP_STATUS_FN(m) str_ptr(m, 306u)
#define LP_EXPORT_FN(m) str_ptr(m, 317u)
#define LP_LOG_PATH(m)  str_ptr(m, 318u)
#define LP_MODE_OFF     132u
#define LP_ROW_ID       0x245au
#define LP_PRE_ACTIVE   319u
#define LP_LIVE_ACTIVE  321u
#define LP_BUSY         323u
#define LP_PROBE_OK     325u
#define LP_ERROR_FIRST  327u

static void lp_value(struct zfc_menu_box *m, U row, U pair, int zh) {
    if (zh && pair >= LP_PRE_ACTIVE && !str_ptr(m, pair + 1u)) {
        m->val_wide_mask &= (uint8_t)~(1u << row);
        zh = 0;
    }
    put_pair(m, m->value_slots[row], pair, zh);
}

static U lp_summary(struct zfc_menu_box *m) {
    U state = LP_STATE(m), mode = RD(state + LP_MODE_OFF);
    U status = ((U(*)(U))(uintptr_t)LP_STATUS_FN(m))(state);
    if (status == 3u) return 315u;
    if (status == 2u) return LP_BUSY;
#ifdef M17
    if (!mode && RD(str_ptr(m, 256))) return LP_PRE_ACTIVE;
#endif
    if (m->lp_unsaved) return S_UNSAVED;
    if (mode == 1u && status == 5u) return LP_PROBE_OK;
    if (mode && status >= 6u && status <= 14u)
        return LP_ERROR_FIRST + 2u * (status - 6u);
    return 309u + 2u * (mode <= 2u ? mode : 0u);
}
#endif

static void sync_page_metas(struct zfc_menu_box *m, int zh) {
#ifdef BATCH3
    AF_OBJ(m)[10]=AF_OBJ(m)[11+zh];
#endif
#ifdef M14
    m->sound_page[10]=m->sound_meta[zh];
#ifdef M15
    m->view_page[10]=m->view_meta[zh];
#ifdef M16
    m->fx_page[10]=m->fx_meta[zh];
    m->np3_page[10]=m->np3_meta[zh];
#ifdef CAPTURE_OPTIONS
    m->cap_page[10]=m->cap_meta[zh];
#endif
#endif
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
#ifdef M16
static U fx_cfg_sum(const U *w) {
    U h = 0u;
    for (U i = 0u; i < 15u; i++) h = h * 33u ^ w[i];
    return h;
}
static void fx_cfg_load(struct fx_state *fx) {
    if (!fx) return;
    fx->magic = FX_CFG_MAGIC;
    fx->lut_strength = 0u;
    fx->soft_style = 0u;
    fx->soft_level = 1u;
    fx->grain_style = 0u;
    fx->grain_strength = 3u;
    fx->grain_nef = 0u;
    fx->stamp_mode = 0u;
    fx->stamp_style = 0u;
    fx->np3_slot = 0u;
    U buf = (PTR(fx->cfg_wire) + 63u) & ~63u;
    if (fx->cfg_path && sound_io(fx->cfg_path, buf, FX_CFG_BYTES, 0u) == FX_CFG_BYTES) {
        const U *w = (const U *)(uintptr_t)buf;
        if (w[0] == FX_CFG_MAGIC && w[1] == 1u && w[15] == fx_cfg_sum(w) &&
            w[2] <= 3u && w[3] <= 2u && w[4] <= 2u && w[5] <= 2u &&
            w[6] >= 1u && w[6] <= 6u && w[7] <= 1u && w[8] <= 5u &&
            w[9] <= 7u && w[10] <= 16u) {
            fx->lut_strength = w[2];
            fx->soft_style = w[3];
            fx->soft_level = w[4];
            fx->grain_style = w[5];
            fx->grain_strength = w[6];
            fx->grain_nef = w[7];
            fx->stamp_mode = w[8];
            fx->stamp_style = w[9];
            fx->np3_slot = w[10];
        }
    }
    fx->saved = 1u;
}
#ifdef FN_RECIPE
void fn_fx_load(struct recipe *r) {
    fx_cfg_load(r->fx);
    if(r->undo) {
        for(U i=2;i<=10;i++) *(U *)(uintptr_t)(PTR(r->fx)+4*i)=r->previous[i+2];
    }
}
#endif

static void fx_cfg_save(struct fx_state *fx) {
    if (!fx || !fx->cfg_path) return;
    U buf = (PTR(fx->cfg_wire) + 63u) & ~63u;
    U *w = (U *)(uintptr_t)buf;
    for (U i = 0u; i < 16u; i++) w[i] = 0u;
    w[0] = FX_CFG_MAGIC;
    w[1] = 1u;
    w[2] = fx->lut_strength;
    w[3] = fx->soft_style;
    w[4] = fx->soft_level;
    w[5] = fx->grain_style;
    w[6] = fx->grain_strength;
    w[7] = fx->grain_nef;
    w[8] = fx->stamp_mode;
    w[9] = fx->stamp_style;
    w[10] = fx->np3_slot;
    w[15] = fx_cfg_sum(w);
    fx->saved = (sound_io(fx->cfg_path, buf, FX_CFG_BYTES, 1u) == FX_CFG_BYTES) ? 1u : 0u;
}
static void fx_fmt_strength(char *out, U idx) {
    U v = (idx == 0u) ? 100u : (idx == 1u ? 75u : (idx == 2u ? 50u : 25u));
    fmt_u32(out, v);
    U i = 0u;
    while (out[i]) i++;
    out[i++] = '%';
    out[i] = 0;
}
static void fx_fmt_grain_name(char *out, U style) {
    if (style == 1u) {
        out[0]='F'; out[1]='U'; out[2]='J'; out[3]='I'; out[4]='4'; out[5]='0'; out[6]='0'; out[7]=0;
    } else {
        out[0]='H'; out[1]='P'; out[2]='5'; out[3]=0;
    }
}
static void fx_fmt_stamp_mode(char *out, U mode) {
    if (mode == 1u) {
        out[0]='\''; out[1]='Y'; out[2]='Y'; out[3]=' '; out[4]='M'; out[5]='M'; out[6]=' '; out[7]='D'; out[8]='D'; out[9]=0;
    } else if (mode == 2u) {
        out[0]='Y'; out[1]='M'; out[2]='D'; out[3]=' '; out[4]='H'; out[5]='H'; out[6]=':'; out[7]='M'; out[8]='M'; out[9]=0;
    } else if (mode == 3u) {
        out[0]='M'; out[1]='M'; out[2]=' '; out[3]='D'; out[4]='D'; out[5]=' '; out[6]='\''; out[7]='Y'; out[8]='Y'; out[9]=0;
    } else if (mode == 4u) {
        out[0]='D'; out[1]='D'; out[2]=' '; out[3]='M'; out[4]='M'; out[5]=' '; out[6]='\''; out[7]='Y'; out[8]='Y'; out[9]=0;
    } else {
        out[0]='D'; out[1]='D'; out[2]=' '; out[3]='H'; out[4]='H'; out[5]=':'; out[6]='M'; out[7]='M'; out[8]=0;
    }
}
static void fx_fmt_np3_label(struct zfc_menu_box *m, U slot, char *out) {
    if (slot == 0u) {
        out[0]='0'; out[1]='0'; out[2]=' '; out[3]='O'; out[4]='F'; out[5]='F'; out[6]=0;
        return;
    }
    U tens = (slot >= 10u) ? 1u : 0u;
    U ones = slot - tens * 10u;
    out[0]=(char)('0'+tens); out[1]=(char)('0'+ones); out[2]=' ';
    U e_addr = m->np3_box_ptr + NP3_OFF_ENTRIES + (slot - 1u) * NP3_ENTRY_BYTES;
    const char *nm = (const char *)(uintptr_t)(e_addr + 4u);
    U i = 0u;
    if (m->np3_box_ptr && (RD(e_addr) & 2u) && nm[0]) {
        while (i < 14u && nm[i]) { out[3u + i] = nm[i]; i++; }
    } else {
        out[3]='N'; out[4]='P'; out[5]='3'; i=3u;
    }
    out[3u + i] = 0;
}
static void fx_rows(struct zfc_menu_box *m, int zh) {
    struct fx_state *fx = (struct fx_state *)(uintptr_t)m->fx_state_ptr;
#ifdef BATCH3
    skin_row(m,7,zh);
#endif
    put_pair(m, FX_TITLE, S_FX_MENU, zh);
    put_pair(m, m->label_slots[0], S_FX_SOFT, zh);
    put_pair(m, m->label_slots[1], S_FX_SFTL, zh);
    put_pair(m, m->label_slots[2], S_FX_GRAIN, zh);
    put_pair(m, m->label_slots[3], S_FX_GRNL, zh);
    put_pair(m, m->label_slots[4], S_FX_GRNN, zh);
    put_pair(m, m->label_slots[5], S_FX_STAMP, zh);
    put_pair(m, m->label_slots[6], S_FX_STMPST, zh);
    if (!fx) return;
    put_pair(m, m->value_slots[0], fx->soft_style == 1u ? S_FX_WMIST : (fx->soft_style == 2u ? S_FX_BMIST : S_OFF), zh);
    put_pair(m, m->value_slots[1], fx->soft_level == 0u ? S_FX_LOW : (fx->soft_level == 1u ? S_FX_MID : S_FX_HIGH), zh);
    if (fx->grain_style == 0u) put_pair(m, m->value_slots[2], S_OFF, zh);
    else { fx_fmt_grain_name(m->text_buf, fx->grain_style); put_ascii_p(m->value_slots[2], PTR(m->text_buf)); m->val_wide_mask &= (uint8_t)~(1u << 2); }
    fmt_u32(m->text_buf, fx->grain_strength);
    put_ascii_auto(m->value_slots[3], m->text_buf, zh);
    put_pair(m, m->value_slots[4], fx->grain_nef ? S_ON : S_OFF, zh);
    if (fx->stamp_mode == 0u) put_pair(m, m->value_slots[5], S_OFF, zh);
    else { fx_fmt_stamp_mode(m->text_buf, fx->stamp_mode); put_ascii_p(m->value_slots[5], PTR(m->text_buf)); m->val_wide_mask &= (uint8_t)~(1u << 5); }
    put_pair(m, m->value_slots[6], S_FX_ORG + (fx->stamp_style & 7u) * 2u, zh);
}
#endif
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
#ifdef BATCH3
        put_pair(m,m->label_slots[AF_ROW],275,zh);
        put_ascii_auto(m->value_slots[AF_ROW],(const char *)str_ptr(m,S_EMPTY),zh);
#ifndef CAPTURE_OPTIONS
        skin_row(m,0,zh);
        return;
#endif
#endif
#ifdef M17
#ifdef CAPTURE_OPTIONS
#define PRE_ROW 6u
#define PRE_ID 0x2450u
#else
#define PRE_ROW 0u
#define PRE_ID ROOT_ID_BASE
#endif
        put_pair(m,m->label_slots[PRE_ROW],258,zh);
#ifdef LIVE_PHOTO
        if (RD(LP_STATE(m) + LP_MODE_OFF)) lp_value(m, PRE_ROW, LP_LIVE_ACTIVE, zh);
        else
#endif
        put_pair(m,m->value_slots[PRE_ROW],260+2*RD(str_ptr(m,256)),zh);
#ifndef CAPTURE_OPTIONS
        return;
#endif
#endif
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
#ifdef M16
        put_pair(m,m->label_slots[4],S_FX_MENU,zh);
        struct fx_state *fxr = (struct fx_state *)(uintptr_t)m->fx_state_ptr;
        if (fxr && !fxr->saved) put_pair(m,m->value_slots[4],S_UNSAVED,zh);
        else put_ascii_auto(m->value_slots[4],(const char *)(uintptr_t)str_ptr(m,S_DASH),zh);
#ifdef CAPTURE_OPTIONS
        put_pair(m,m->label_slots[5],CAP_LABEL,zh);
        if (!m->cap.saved) put_pair(m,m->value_slots[5],S_UNSAVED,zh);
        else put_ascii_auto(m->value_slots[5],(const char *)(uintptr_t)str_ptr(m,S_DASH),zh);
    } else if (page_idx==CAP_PAGE) {
        put_pair(m,CAP_TITLE,CAP_LABEL,zh);
        for (U i=0;i<7;i++) {
            U v=m->cap.choice[i], label=v ? S_ON : S_OFF;
            if (i==0) label=CAP_LABEL+16+2*v;
            if (i==1) label=CAP_LABEL+22+2*v;
            if (i==3) label=v ? CAP_LABEL+24+2*v : CAP_LABEL+16;
            if (i==4 && v) label=CAP_LABEL+28+2*v;
            put_pair(m,m->label_slots[i],CAP_LABEL+2+2*i,zh);
            put_pair(m,m->value_slots[i],label,zh);
        }
#ifdef LIVE_PHOTO
        put_pair(m, m->label_slots[7], 307u, zh);
        lp_value(m, 7u, lp_summary(m), zh);
#endif
#endif
    } else if(page_idx==FX_PAGE) {
        fx_rows(m,zh);
    } else if(page_idx==NP3_PAGE) {
        put_pair(m,NP3_TITLE,S_FX_NP3,zh);
        U np3_act = m->np3_box_ptr ? RD(m->np3_box_ptr + NP3_OFF_SLOT) : 0u;
        for (U r = 0u; r < 8u; r++) {
            U idx = top_row + r;
            if (idx >= m->np3_picker_count) {
                put_ascii_auto(m->label_slots[r], (const char *)(uintptr_t)str_ptr(m, S_EMPTY), zh);
                put_ascii_auto(m->value_slots[r], (const char *)(uintptr_t)str_ptr(m, S_EMPTY), zh);
                continue;
            }
            U slot = m->np3_picker_slots[idx];
            fx_fmt_np3_label(m, slot, m->text_buf);
            put_ascii_p(m->label_slots[r], PTR(m->text_buf));
            m->lbl_wide_mask &= (uint8_t)~(1u << r);
            put_ascii_auto(m->value_slots[r], (const char *)(uintptr_t)str_ptr(m, (slot == np3_act) ? S_STAR : S_EMPTY), zh);
        }
#endif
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
#ifdef M16
        struct fx_state *fxl = (struct fx_state *)(uintptr_t)m->fx_state_ptr;
        put_pair(m, m->label_slots[1], S_FX_STR, zh);
#ifdef FN_RECIPE
        U status=RECIPE(m)->status;
        if(status) {
            put_pair(m,m->value_slots[0],status==3?S_UNSAVED:status==1?S_BUSY:S_FAIL,zh);
            if(!zh) m->val_wide_mask &= (uint8_t)~1u;
        }
        if(!active) put_ascii_auto(m->value_slots[1],(const char *)(uintptr_t)str_ptr(m,S_DASH),zh);
        else
#endif
        {
            fx_fmt_strength(m->text_buf, fxl ? fxl->lut_strength : 0u);
            put_ascii_auto(m->value_slots[1], m->text_buf, zh);
        }
        put_pair(m, m->label_slots[2], S_LV, zh);
        put_pair(m, m->value_slots[2], lv_en ? S_ON : S_OFF, zh);
        put_pair(m, m->label_slots[3], S_FX_NP3, zh);
        U np3_cur = m->np3_box_ptr ? RD(m->np3_box_ptr + NP3_OFF_SLOT) : 0u;
        if (!np3_cur) put_pair(m, m->value_slots[3], S_OFF, zh);
        else { fx_fmt_np3_label(m, np3_cur, m->text_buf); put_ascii_p(m->value_slots[3], PTR(m->text_buf)); m->val_wide_mask &= (uint8_t)~(1u << 3); }
#ifdef FN_RECIPE
        struct recipe *rec=RECIPE(m);
        put_pair(m,m->label_slots[5],173,zh);
        U assigned=((U(*)(U))(uintptr_t)(rec->assigned|1u))(rec->strip);
        put_pair(m,m->value_slots[5],assigned ? S_ON : S_OFF,zh);
#endif
        put_pair(m, m->label_slots[4], S_EXPORT, zh);
        if (m->export_done) put_pair(m, m->value_slots[4], m->export_done == 1u ? S_DONE : S_UNSAVED, zh);
        else put_ascii_auto(m->value_slots[4], (const char *)(uintptr_t)str_ptr(m, S_DASH), zh);
#else
        put_pair(m, m->label_slots[1], S_LV, zh);
        put_pair(m, m->value_slots[1], lv_en ? S_ON : S_OFF, zh);
        put_pair(m, m->label_slots[2], S_EXPORT, zh);
        if (m->export_done) put_pair(m, m->value_slots[2], m->export_done == 1u ? S_DONE : S_UNSAVED, zh);
        else put_ascii_auto(m->value_slots[2], (const char *)(uintptr_t)str_ptr(m, S_DASH), zh);
#endif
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
#ifdef BATCH3
    } else if (page_idx==AF_PAGE) {
        put_pair(m,SLOT_STATUS_TITLE,275,zh);
        for (U i=0;i<6;i++) {
            put_pair(m,m->label_slots[i],285+2*i,zh);
            if (i>=2 && i<=4 && !RD(B3(m)+68))
                put_pair(m,m->value_slots[i],297,zh);
            else if ((AF_OBJ(m)[13]&255)==i+1 && !(AF_OBJ(m)[13]&256))
                put_pair(m,m->value_slots[i],S_UNSAVED,zh);
            else if (i<2 || i==5)
                put_pair(m,m->value_slots[i],RD(B3(m)+(i==5?12:4+i*4))?S_ON:S_OFF,zh);
            else if ((AF_OBJ(m)[13]&255)==i+1)
                put_pair(m,m->value_slots[i],S_DONE,zh);
            else put_ascii_auto(m->value_slots[i],(const char *)str_ptr(m,S_DASH),zh);
        }
#endif
    } else if (page_idx == STATUS_PAGE) {
        put_pair(m, SLOT_STATUS_TITLE, S_STATUS, zh);
        put_pair(m, m->label_slots[0], S_STATUS, zh);
        if (RD(m->m11_box + M11_OFF_M9_LUT)) put_pair(m, m->value_slots[0], S_LOADED, zh);
        else put_ascii_auto(m->value_slots[0], (const char *)(uintptr_t)str_ptr(m, S_NOMEM), zh);
        put_pair(m, m->label_slots[1], S_VERSION, zh);
        fmt_ver_row(m->text_buf, active, count_bits(mask));
#ifdef M16
        m->text_buf[2]='6';
#elif defined(M15)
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
        if (m->export_done) put_pair(m, m->value_slots[4], m->export_done == 1u ? S_DONE : S_UNSAVED, zh);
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
#ifdef BATCH3
    AF_OBJ(m)[0]=(AF_PAGE<<16)|2;
    AF_OBJ(m)[1]=PTR(m->root_page);
#endif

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
#ifdef M16
    MEMCPY_ARM(PTR(m->fx_page), PTR(m->status_page), 44u);
    m->fx_page[0] = (FX_PAGE << 16) | 2u;
    MEMCPY_ARM(PTR(m->np3_page), PTR(m->lut_page), 44u);
    m->np3_page[0] = (NP3_PAGE << 16) | 2u;
#ifdef CAPTURE_OPTIONS
    MEMCPY_ARM(PTR(m->cap_page), PTR(m->status_page), 44u);
    m->cap_page[0]=(CAP_PAGE<<16)|2u;
    capture_load(&m->cap);
#endif
    struct fx_state *fxi = (struct fx_state *)(uintptr_t)m->fx_state_ptr;
#ifdef FN_RECIPE
    fn_fx_load(RECIPE(m));
#else
    fx_cfg_load(fxi);
#endif
    U ncnt = 0u;
    m->np3_picker_slots[ncnt++] = 0u;
    if (m->np3_box_ptr && m->fn_np3_scan) {
        ((U(*)(U))(uintptr_t)(m->fn_np3_scan | 1u))(m->np3_box_ptr);
        for (U k = 1u; k <= 16u; k++) {
            U ea = m->np3_box_ptr + NP3_OFF_ENTRIES + (k - 1u) * NP3_ENTRY_BYTES;
            if (RD(ea) & 2u) m->np3_picker_slots[ncnt++] = k;
        }
    }
    m->np3_picker_count = ncnt;
    U nvis = (ncnt < 8u) ? ncnt : 8u;
    U nrows_w = (nvis << 16) | ncnt;
    if (m->np3_meta[0]) WR(m->np3_meta[0] + 20u, nrows_w);
    if (m->np3_meta[1]) WR(m->np3_meta[1] + 20u, nrows_w);
    if (m->np3_picker_geom) WR(m->np3_picker_geom, nvis);
    if (fxi && fxi->np3_slot > 0u && m->np3_box_ptr && m->fn_np3_select) {
        if (RD(m->m11_box + M11_OFF_ACTIVE_SLOT) == 0u) {
            if (!((U(*)(U,U,U,U))(uintptr_t)(m->fn_np3_select | 1u))(m->np3_box_ptr, fxi->np3_slot, 0u, 0u)) {
                fxi->np3_slot = 0u;
            }
        } else {
            fxi->np3_slot = 0u;
        }
    }
#endif
#endif
#endif
    m->export_done = 0u;
#ifdef LIVE_PHOTO
    m->lp_unsaved = 0u;
#endif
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
#ifdef M16
    if(idx==FX_PAGE) return PTR(m->fx_page);
    if(idx==NP3_PAGE) return PTR(m->np3_page);
#ifdef CAPTURE_OPTIONS
    if(idx==CAP_PAGE) return PTR(m->cap_page);
#endif
#endif
#endif
#endif
#ifdef BATCH3
    if (idx==AF_PAGE) return PTR(AF_OBJ(m));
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
#ifdef M16
    if(page_obj==PTR(m->fx_page) || page_obj==PTR(m->np3_page)) return 1;
#ifdef CAPTURE_OPTIONS
    if(page_obj==PTR(m->cap_page)) return 1;
#endif
#endif
#endif
#endif
#ifdef BATCH3
    if (page_obj==PTR(AF_OBJ(m))) return 1;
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
#if defined(BATCH3) && !defined(CAPTURE_OPTIONS)
    open_ext_page(m,ROOT_PAGE,m->root_page,0x2452);
#else
    open_ext_page(m, ROOT_PAGE, m->root_page, ROOT_ID_BASE);
#endif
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
#ifdef M16
    if(page_idx==FX_PAGE) { title_id=FX_TITLE_ID; title_slot=FX_TITLE; }
    if(page_idx==NP3_PAGE) { title_id=NP3_TITLE_ID; title_slot=NP3_TITLE; }
#ifdef CAPTURE_OPTIONS
    if(page_idx==CAP_PAGE) { title_id=0x244eu; title_slot=CAP_TITLE; }
#endif
#endif
#endif
#endif
#ifdef BATCH3
    if(page_idx==AF_PAGE) { title_id=0x2459; title_slot=SLOT_STATUS_TITLE; }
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

/* Both entry and explicit retry must refresh the same diagnostic files.
 * Attempt all writers even when one fails so the other logs remain useful. */
static void export_status(struct zfc_menu_box *m) {
    U ok = 1u;
#ifdef M14
    ok &= sound_export(&m->snd);
#ifdef M15
    ok &= view_export(&m->view);
#endif
#endif
#ifdef LIVE_PHOTO
    ok &= ((U(*)(U, U))(uintptr_t)LP_EXPORT_FN(m))(LP_STATE(m), LP_LOG_PATH(m));
#endif
    m->last_er = CALL1(m->fn_export_logs, m->m11_box);
    m->export_done = ok && !(m->last_er & 0x400u) ? 1u : 2u;
}

void zfc_menu_action(struct zfc_menu_box *m, U page_obj, U ev) {
    (void)ev;
    if (!m || !m->ready) return;
    U page_idx = (U)HALF(page_obj + 2u);
    U row = (U)HALF(page_obj + 22u) + (U)HALF(page_obj + 24u);
#ifndef FN_RECIPE
    typedef U (*sel_fn)(U, U);
#endif
    typedef U (*tgl_fn)(U);
#ifdef BATCH3
    U (*action)(U,U)=(U(*)(U,U))str_ptr(m,273);
    if (page_idx==ROOT_PAGE && row==AF_ROW) {
        AF_OBJ(m)[13]=0;
        open_ext_page(m,AF_PAGE,AF_OBJ(m),0x2453);
        return;
    }
    if (page_idx==AF_PAGE && row<6) {
        AF_OBJ(m)[13]=(row+1)|(action(B3(m),row+1)<<8);
        open_ext_page(m,AF_PAGE,AF_OBJ(m),0x2453+row);
        return;
    }
#ifdef CAPTURE_OPTIONS
    if (page_idx==FX_PAGE && row==7) {
#else
    if (page_idx==ROOT_PAGE && row==0) {
#endif
        action(B3(m),0);
        open_ext_page(m,page_idx,(U *)page_obj,0x2452);
        return;
    }
#endif

    if (page_idx == ROOT_PAGE) {
#ifdef M17
        if (row == PRE_ROW) {
#ifdef LIVE_PHOTO
            if (!RD(LP_STATE(m) + LP_MODE_OFF))
#endif
            ((U(*)(U))str_ptr(m,257))(str_ptr(m,256));
            open_ext_page(m,ROOT_PAGE,m->root_page,PRE_ID);
            return;
        }
#ifndef CAPTURE_OPTIONS
        return;
#endif
#endif
        if (row == 0u) {
            export_status(m);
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
#ifdef M16
        } else if(row==4) {
            reset_page_top(m->fx_page);
            open_ext_page(m,FX_PAGE,m->fx_page,FX_ID_BASE);
#ifdef CAPTURE_OPTIONS
        } else if(row==5) {
#ifdef LIVE_PHOTO
            m->lp_unsaved = 0u;
#endif
            reset_page_top(m->cap_page);
            open_ext_page(m,CAP_PAGE,m->cap_page,CAP_FIRST);
#endif
#endif
#endif
        }
    } else if(page_idx==SOUND_PAGE && row<4) {
        sound_action(&m->snd,row);
        open_ext_page(m,SOUND_PAGE,m->sound_page,0x241c+row);
#ifdef M15
    } else if(page_idx==VIEW_PAGE && row<6) {
        view_action(&m->view,row);
        open_ext_page(m,VIEW_PAGE,m->view_page,0x2422+row);
#ifdef CAPTURE_OPTIONS
    } else if(page_idx==CAP_PAGE && row<7) {
        capture_action(&m->cap,row);
        open_ext_page(m,CAP_PAGE,m->cap_page,CAP_FIRST+row);
#ifdef LIVE_PHOTO
    } else if (page_idx == CAP_PAGE && row == 7u) {
        U cur = RD(LP_STATE(m) + LP_MODE_OFF);
        U next = (cur >= 2u) ? 0u : (cur + 1u);
        U status = ((U(*)(U))(uintptr_t)LP_STATUS_FN(m))(LP_STATE(m));
        m->lp_unsaved = 0u;
        if (status != 2u && status != 3u
#ifdef M17
            && (!next || !RD(str_ptr(m, 256)))
#endif
        ) m->lp_unsaved = !((U(*)(U, U))(uintptr_t)LP_SELECT_FN(m))(LP_STATE(m), next);
        open_ext_page(m, CAP_PAGE, m->cap_page, LP_ROW_ID);
#endif
#endif
#ifdef M16
    } else if(page_idx==FX_PAGE && row<7) {
        struct fx_state *fxa = (struct fx_state *)(uintptr_t)m->fx_state_ptr;
#ifdef FN_RECIPE
        if (fxa && fx_begin(RECIPE(m))) {
#else
        if (fxa) {
#endif
            /* All menu profiles are freestanding. Use bounded cycling so
             * changing the inlining budget never pulls in __aeabi_uidivmod. */
            if (row == 0u) fxa->soft_style = fxa->soft_style >= 2 ? 0 : fxa->soft_style+1;
            else if (row == 1u) fxa->soft_level = fxa->soft_level >= 2 ? 0 : fxa->soft_level+1;
            else if (row == 2u) fxa->grain_style = fxa->grain_style >= 2 ? 0 : fxa->grain_style+1;
            else if (row == 3u) fxa->grain_strength = fxa->grain_strength >= 6 ? 1 : fxa->grain_strength+1;
            else if (row == 4u) fxa->grain_nef = fxa->grain_nef ? 0u : 1u;
            else if (row == 5u) fxa->stamp_mode = fxa->stamp_mode >= 5u ? 0u : fxa->stamp_mode + 1u;
            else if (row == 6u) fxa->stamp_style = (fxa->stamp_style + 1u) & 7u;
            fx_cfg_save(fxa);
#ifdef FN_RECIPE
            __atomic_store_n(&RECIPE(m)->writing,0,__ATOMIC_RELEASE);
#endif
        }
        open_ext_page(m,FX_PAGE,m->fx_page,FX_ID_BASE+row);
    } else if(page_idx==NP3_PAGE) {
        if (row < m->np3_picker_count && m->np3_box_ptr && m->fn_np3_select) {
            U slot = m->np3_picker_slots[row];
#ifdef FN_RECIPE
            recipe_action(RECIPE(m),CHANGE_PC,slot);
#else
            U ok = ((U(*)(U,U,U,U))(uintptr_t)(m->fn_np3_select | 1u))(m->np3_box_ptr, slot, m->m11_box, m->fn_select_slot);
            struct fx_state *fxa = (struct fx_state *)(uintptr_t)m->fx_state_ptr;
            if (ok && fxa) {
                fxa->np3_slot = slot;
                fx_cfg_save(fxa);
            }
#endif
        }
        return_to_parent(m, m->np3_page);
#endif
#endif
#else
        }
#endif
    } else if (page_idx == PHOTO_LUT_PAGE) {
#ifdef M16
        if (row == 0u) {
            m->picker_page[1] = PTR(m->lut_page);
            U active = RD(m->m11_box + M11_OFF_ACTIVE_SLOT);
            U focus_id = PICKER_ID_BASE;
            for (U i = 0u; i < m->picker_count; i++) {
                if (m->picker_slots[i] == active) { focus_id = PICKER_ID_BASE + i; break; }
            }
            reset_page_top(m->picker_page);
            open_ext_page(m, PRESET_PAGE, m->picker_page, focus_id);
        } else if (row == 1u) {
#ifdef FN_RECIPE
            recipe_action(RECIPE(m),CHANGE_STRENGTH,0);
#else
            struct fx_state *fxa = (struct fx_state *)(uintptr_t)m->fx_state_ptr;
            if (fxa) { fxa->lut_strength = (fxa->lut_strength + 1u) & 3u; fx_cfg_save(fxa); }
#endif
            open_ext_page(m, PHOTO_LUT_PAGE, m->lut_page, LUT_STRENGTH_ID);
        } else if (row == 2u) {
            ((tgl_fn)(uintptr_t)(m->fn_toggle_lv | 1u))(m->m11_box);
            m->last_er = RD(m->m11_box + M11_OFF_LAST_ER);
            open_ext_page(m, PHOTO_LUT_PAGE, m->lut_page, LUT_ID_BASE + 1u);
        } else if (row == 3u) {
            m->np3_page[1] = PTR(m->lut_page);
            U cur = m->np3_box_ptr ? RD(m->np3_box_ptr + NP3_OFF_SLOT) : 0u;
            U focus_id = NP3_ID_BASE;
            for (U i = 0u; i < m->np3_picker_count; i++) {
                if (m->np3_picker_slots[i] == cur) { focus_id = NP3_ID_BASE + i; break; }
            }
            reset_page_top(m->np3_page);
            open_ext_page(m, NP3_PAGE, m->np3_page, focus_id);
        } else if (row == 4u) {
            export_status(m);
            open_ext_page(m, PHOTO_LUT_PAGE, m->lut_page, LUT_ID_BASE + 2u);
#ifdef FN_RECIPE
        } else if(row==5u) {
            recipe_action(RECIPE(m),CHANGE_ASSIGN,0);
            open_ext_page(m,PHOTO_LUT_PAGE,m->lut_page,0x244f);
#endif
        }
#else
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
            export_status(m);
            open_ext_page(m, PHOTO_LUT_PAGE, m->lut_page, LUT_ID_BASE + 2u);
        }
#endif
    } else if (page_idx == PRESET_PAGE) {
        if (row < m->picker_count) {
            U slot = m->picker_slots[row];
#ifdef FN_RECIPE
            recipe_action(RECIPE(m),CHANGE_SLOT,slot);
#else
#ifdef M16
            if (slot > 0u && m->np3_box_ptr && m->fn_np3_select) {
                ((U(*)(U,U,U,U))(uintptr_t)(m->fn_np3_select | 1u))(m->np3_box_ptr, 0u, 0u, 0u);
                struct fx_state *fxa = (struct fx_state *)(uintptr_t)m->fx_state_ptr;
                if (fxa) { fxa->np3_slot = 0u; fx_cfg_save(fxa); }
            }
#endif
            ((sel_fn)(uintptr_t)(m->fn_select_slot | 1u))(m->m11_box, slot);
#endif
            m->last_er = RD(m->m11_box + M11_OFF_LAST_ER);
        }
        return_to_parent(m, m->picker_page);
    } else if (page_idx == STATUS_PAGE) {
        if (row == 4u) {
            export_status(m);
            open_ext_page(m, STATUS_PAGE, m->status_page, STATUS_ID_BASE + 4u);
        } else {
            return_to_parent(m, m->status_page);
        }
    }
}
