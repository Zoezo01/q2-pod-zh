
#include <assert.h>
#include <math.h>
#include <stdarg.h>
#include <sys/mman.h>
#include "peq.h"
#include "offsets.inc"
#include <stdint.h>
#undef pthread_mutex_lock /* the stubs below record, then take the real lock */
#undef pthread_mutex_unlock
#undef pthread_join /* the payload's joins say so (shim_join); the tests' own are libc's */
#undef pthread_create
#undef sem_post
#undef memcpy
/* the shipped styles: shipped (CF_SHIPPED), and shipped3[ti] for theme ti (CF_SHIPPED0..2) */
static const cf_style_t shipped = CF_SHIPPED;
static const cf_style_t shipped3[3] = { CF_SHIPPED0, CF_SHIPPED, CF_SHIPPED2 };
int coverflow_home(void *, void *), coverflow_player_cover(const char *, const char *, int, int);
int coverflow_artist(void *albums, void *guests, void *favs, unsigned artist);
const char *track_name(char *, unsigned, void *);

/* Cache boundary: the duration service has its own tests, test/fw/test_durations.py. */
static int dur_sec = -1, dur_scan; /* every song's measured length, and Scan Song Durations */
static void *dur_skip; /* the one song with none */
int duration_seconds(void *song) { return song == dur_skip ? -1 : dur_sec; }
void toolsTimeItoa(char *out, int sec) { sprintf(out, "%d:%02d", sec / 60, sec % 60); }
void durations_scanned(void) {}
void favourites_scanned(void) {}
void favourites_again(void) {}
/* addon.c: an app's covers, none here */
const char *addon_cover_text(unsigned i, int sub) { (void)i; (void)sub; return ""; }
int addon_cover_art(unsigned i, char *url) { (void)i; (void)url; return 0; }
int addon_cover_press(int i) { (void)i; return 0; }
const char *duration_text(char *text, unsigned size, void *song) {
    if (size) text[0] = 0;
    if (dur_scan && duration_seconds(song) > 0) toolsTimeItoa(text, duration_seconds(song));
    return text;
}

/* Widgets: raw memory first, so the payload's field reads (SLIDE_INDEX) land in it. */
typedef struct { char raw[0x100]; int parent, visible, numb, kids[1024], nkids, bg, fg, right; char type[32], text[160], image[600];
                 handler click; void *ctx; } widget;
static widget w[16384]; /* the tests' widgets, never reused; the last two the page's handlers */
static int nw;
static widget *W(void *p) { return (widget *)p; }
static void *make(void *parent, const char *type) {
    widget *x = &w[++nw];
    memset(x, 0, sizeof(*x));
    x->visible = 1;
    snprintf(x->type, sizeof(x->type), "%s", type);
    if (parent) { x->parent = (int)(W(parent) - w); W(parent)->kids[W(parent)->nkids++] = nw; *(void **)(x->raw + W_PARENT) = parent; }
    return x;
}
static void *placed(void *x, int left, int top, int ww, int h) {
    int *r = (int *)W(x)->raw; /* W_X, W_Y, W_W, W_H */
    r[0] = left; r[1] = top; r[2] = ww; r[3] = h;
    return x;
}
static int window_fail; /* no memory for a page */
void *window_create(void *p, int x, int y, int ww, int h) { return window_fail ? 0 : make(0, "window"); }
void *widget_factory(void) { return (void *)1; }
void *widget_factory_create_widget(void *f, const char *t, void *p, int x, int y, int ww, int h) { return placed(make(p, t), x, y, ww, h); }
#define CREATE(name, type) void *name(void *p, int x, int y, int ww, int h) { return placed(make(p, type), x, y, ww, h); }
CREATE(image_create, "image") CREATE(list_view_create, "list_view")
CREATE(hscroll_label_create, "hscroll_label")
CREATE(scroll_view_create, "scroll_view") CREATE(list_item_create, "list_item")
int image_set_draw_type(void *x, int t) { return 0; }
int image_base_set_image(void *x, const char *s) { snprintf(W(x)->image, 600, "%s", s); return 0; }
/* A zero-length "no art" marker does not decode. Every successful load is unloaded again and
   decodes to art_w x art_h (bitmap_t w @0, h @4). */
static int loads, unloads, theme_placeholder, cover_fail, clear_cover;
static unsigned art_w = 160, art_h = 160;
/* Decoded art (bitmap_t w @0, h @4, line length @8, format @0xe, and here the pixels @0x14):
   RGBA8888, a pattern whose colour comes from the file's path, so every album looks different. */
static unsigned char pixels[16][160 * 160 * 4];
static int next_pixels, reads;
static void pattern(unsigned char *px, unsigned seed) {
    static const unsigned char hue[8][3] = { { 214, 68, 58 }, { 58, 140, 214 }, { 236, 180, 50 }, { 90, 176, 96 },
                                             { 150, 90, 200 }, { 230, 120, 170 }, { 60, 190, 190 }, { 200, 200, 200 } };
    const unsigned char *c = hue[seed % 8];
    for (int y = 0; y < 160; ++y)
        for (int x = 0; x < 160; ++x) {
            int dx = x - 80, dy = y - 80, ring = dx * dx + dy * dy, k = 120 + (x + y) * 135 / 318;
            if (ring < 30 * 30 && ring > 22 * 22) k = 40; /* a ring, off-centre text-like bars */
            if (y > 118 && y < 128 && x > 20 && x < 20 + (int)(seed * 37 % 100)) k = 255;
            if (x < 4 || y < 4 || x > 155 || y > 155) k = 255 - k / 2;
            for (int i = 0; i < 3; ++i) px[4 * (y * 160 + x) + i] = c[i] * k / 255;
            px[4 * (y * 160 + x) + 3] = 255;
        }
}
static unsigned clock_ms; /* the fake clock, time_now_ms's */
static int decode_ms; /* a cache file's decode, on that clock */
static int note_loads, note_drawn[4], note_fail; /* the pane image: a theme image, translucent */
static char pane_image[32];
/* Now Playing keeps its own cover loaded. */
static unsigned player_art[4 * NP_IPOD_ART * NP_IPOD_ART], player_side, player_reads;
int widget_load_image(void *x, const char *url, void *b) {
    struct stat s;
    if (!strcmp(url, "player.jpg")) {
        ++player_reads;
        unsigned *bm = b;
        bm[0] = bm[1] = player_side, bm[2] = player_side * 4;
        ((unsigned short *)b)[7] = 1;
        *(void **)((char *)b + 0x14) = player_art;
        return 0;
    }
    if (!strncmp(url, "classic_light_", 14)) {
        snprintf(pane_image, sizeof pane_image, "%s", url);
        memset(b, 0, 0x18);
        int note = strstr(url, "note") != 0; /* the pane icons are 96 x 96 */
        ((unsigned *)b)[0] = note ? 100 : 96, ((unsigned *)b)[1] = note ? 115 : 96, note_loads += !note_fail;
        return note_fail;
    }
    int themed = theme_placeholder && strncmp(url, "file://", 7);
    int failed = cover_fail || (!themed && (strncmp(url, "file://", 7) || stat(url + 7, &s) || !s.st_size));
    loads += !failed && !themed;
    if (!failed && !themed) clock_ms += decode_ms;
    if (!failed) {
        unsigned *bm = b, seed = 0;
        for (const char *c = strrchr(url, '/') ? strrchr(url, '/') : url; *c; ++c) seed = seed * 31 + (unsigned char)*c; /* the key, not the scratch path */
        unsigned char *px = pixels[next_pixels++ % 16];
        pattern(px, seed % 1000);
        if (themed || clear_cover) memset(px, 0, sizeof pixels[0]); /* transparent theme placeholder */
        bm[0] = art_w, bm[1] = art_h, bm[2] = art_w * 4;
        ((unsigned short *)b)[7] = 1; /* RGBA8888 */
        *(unsigned char **)((char *)b + 0x14) = px;
    }
    return failed;
}
const unsigned char *bitmap_lock_buffer_for_read(void *b) { ++reads; return *(unsigned char **)((char *)b + 0x14); }
int widget_unload_image(void *x, void *b) { ++unloads; return 0; }
static char dropped[600]; /* the last cached bitmap dropped by name */
void *image_manager(void) { return (void *)8; }
int image_manager_unload_bitmap_by_name(void *m, const char *name) { snprintf(dropped, sizeof dropped, "%s", name); return 0; }
static int drops; /* image_manager_unload_all calls */
int image_manager_unload_all(void *m) { ++drops; return 0; }
void set_hscroll_label_attribute(void *x) { assert(!strcmp(W(x)->type, "hscroll_label")); }
int slide_menu_set_value(void *x, int value) { *(int *)(W(x)->raw + SLIDE_INDEX) = value; return 0; }
int widget_set_name(void *x, const char *s) { snprintf(W(x)->type, 32, "%s", s); return 0; }
void page_empty(void *body, const char *name) { (void)body; (void)name; } /* navigation.c: page_list_or only */
void toast(const char *text) { assert(!"unexpected toast"); } /* failed sort saves: test/fw/test_coverflow.py */
const char *tr(const char *en) { return en; } /* language.c: English */
unsigned wide_text(unsigned *to, unsigned room, const char *s) { /* lyrics.c's, for ASCII */
    unsigned n = 0;
    for (; s[n] && n + 1 < room; ++n) to[n] = (unsigned char)s[n];
    to[n] = 0;
    return n;
}
int widget_use_style(void *x, const char *s) { return 0; }
int widget_set_text_utf8(void *x, const char *s) { if (s) snprintf(W(x)->text, 160, "%s", s); return 0; } /* stock: NULL keeps the text */
int widget_restack(void *x, unsigned i) { return 0; }
void *widget_animator_prop_create(void *x, unsigned d, unsigned l, int e, const char *p) { return 0; }
int widget_animator_prop_set_params(void *a, double f, double t) { return 0; }
int widget_animator_start(void *a) { return 0; }
int widget_set_visible(void *x, int v, int r) { W(x)->visible = v; return 0; }
int widget_get_prop_int(void *x, const char *k, int d) { return d; }
int widget_set_prop_int(void *x, const char *k, int v) {
    if (!strcmp(k, "style:normal:bg_color")) W(x)->bg = v;
    if (!strcmp(k, "style:normal:text_color")) W(x)->fg = v;
    return 0;
}
/* widget_set_name writes the type's place, so a window's name reads back from there */
const char *widget_get_prop_str(void *x, const char *k, const char *d) {
    return !strcmp(k, "image") ? W(x)->image : !strcmp(k, "name") ? W(x)->type : d;
}
static handler touch_fn, changed_fn; /* the covers' touch and the slide_menu's change */
static handler foreground_fn; /* the page's, as a window over it closes */
static void *np_win, *np_art, *np_gone_ctx; /* the Now Playing window the shim opened, its art, its destroy's */
static handler np_gone, np_close; /* and its close's (back_close) */
static void *np_close_ctx;
unsigned widget_on(void *x, unsigned type, handler f, void *ctx) {
    if (!x) return 0;
    if (type == EVT_DESTROY && x == np_win) {
        np_gone = f, np_gone_ctx = ctx;
        return 1;
    }
    if (type == EVT_WINDOW_CLOSE && x == np_win) np_close = f, np_close_ctx = ctx;
    if (type >= EVT_POINTER_DOWN && type <= EVT_POINTER_ABORT) touch_fn = f;
    if (type == EVT_VALUE_CHANGED) changed_fn = f;
    if (type == EVT_WINDOW_FOREGROUND) foreground_fn = f;
    if (type == EVT_CLICK || type == EVT_KEY_UP || type == EVT_DESTROY) {
        widget *h = type == EVT_CLICK ? W(x) : &w[0] + (type == EVT_KEY_UP ? 16382 : 16383); /* page handlers */
        h->click = f; h->ctx = ctx;
    }
    return 1;
}
int widget_destroy_children(void *x) { W(x)->nkids = 0; return 0; }
static int wm_repaints; /* whole-screen invalidations, from outside a paint */
void *window_manager(void) { return &wm_repaints; }
char system_bar[sizeof(void *)];  /* 0, no bar: the window manager's first child is whatever the test put there */
static void *top_window;
static int animating;
void *window_manager_get_top_window(void *wm) { return top_window; }
int window_manager_is_animating(void *wm) { return animating; }
static unsigned clock_ms, pressed = 1, paused;
unsigned time_now_ms(void) { return clock_ms; }
int sleep_ms(unsigned ms) { return usleep(ms * 1000); } /* ff_reap's, on the real clock */
int window_manager_get_pointer_pressed(void *wm) { return pressed; }
int widget_animator_pause(void *a) { ++paused; return 0; }
static int animators_gone;
int widget_animator_destroy(void *a) { ++animators_gone; return 0; }
int widget_to_local(void *x, void *p) { int *r = (int *)W(x)->raw, *q = p; q[0] -= r[0], q[1] -= r[1]; return 0; }
/* navigation.c's: the glide asked for, the animator standing in as running until glide_end. */
static int glides, glide_goal, glide_ms, glide_easing;
void motion_open(void *p, const char *n) {}
int carousel_glide(void *x, int goal, unsigned ms, int easing) {
    if (!ms) { /* the immediate move, as carousel.c's: the index moves, the offset is 0 */
        int n = W(x)->nkids, stride = slide_menu_item_width(x) + *(int *)(W(x)->raw + SLIDE_SPACER);
        int id = (*(int *)(W(x)->raw + SLIDE_INDEX) - goal / stride) % n;
        *(void **)(W(x)->raw + SLIDE_ANIMATOR) = 0;
        *(int *)(W(x)->raw + SLIDE_OFFSET) = 0;
        slide_menu_set_value(x, id < 0 ? id + n : id);
        return 0;
    }
    *(void **)(W(x)->raw + SLIDE_ANIMATOR) = (void *)1;
    ++glides, glide_goal = goal, glide_ms = (int)ms, glide_easing = easing;
    return 1;
}
/* navigation.c's big letter: the last one shown, and how many */
static unsigned letter_shown;
static int letters, letter_held; /* held: the thumb's, with no LETTER_MS, until a coverflow_letter */
void coverflow_letter(void *x, unsigned letter, unsigned now) { letter_shown = letter, letter_held = 0, letters += letter != 0; }
void coverflow_letter_hold(void *x, unsigned letter) { letter_shown = letter, letter_held = 1, ++letters; }
static void *invalidated; /* the last widget invalidated */
static int invalid_rect[4], invalid_whole; /* the last invalidation's rect, or the whole widget */
static widget *page;
static int page_repaints, bar_repaints;    /* invalidations of Cover Flow's page, and of the status bar */
int widget_invalidate_force(void *x, void *y) {
    wm_repaints += x == &wm_repaints;
    invalidated = x, invalid_whole = !y;
    page_repaints += x == page, bar_repaints += x && x == *(void **)system_bar;
    if (y) memcpy(invalid_rect, y, sizeof invalid_rect);
    return 0;
}
static void *wm_stack[4]; /* the window manager's windows, bottom first: none unless a test stacks them */
static int wm_n;
unsigned widget_count_children(void *x) { return x == &wm_repaints ? (unsigned)wm_n : (unsigned)W(x)->nkids; }
void *widget_get_child(void *x, unsigned i) { return x == &wm_repaints ? wm_stack[i] : &w[W(x)->kids[i]]; }
void *widget_lookup_by_type(void *x, const char *t, int r) { /* direct children only: r 0 */
    for (int i = 0; x && i < W(x)->nkids; ++i)
        if (!strcmp(W(&w[W(x)->kids[i]])->type, t)) return &w[W(x)->kids[i]];
    return 0;
}
static void *home_art, *home_list; /* iPod Home's art and list; none in the carousel tests */
void *widget_lookup(void *x, const char *n, int r) {
    return !x ? 0 : !strcmp(n, "img_cover_flow") ? x : !strcmp(n, "img_homeart") ? home_art :
           !strcmp(n, "img_cover") ? (x == np_win ? np_art : 0) :
           !strcmp(n, "list_view_home") ? home_list : 0;
}
static int home_mode, classic, light; /* home_mode: HOME, 0 Split, 1 Full, 2 Carousel */
int ipod_home(void) { return home_mode; }
int home_lib_on(void) { return 1; }
int row_preview_on(void) { return 1; }
int show_q2pod(void) { return 1; }
void library_rows(void *list) {}
int addon_apps_sync(void *win, void *event) { return 0; }
void home_app_rows(void *list, int target, int previous) {}
int tk_str_start_with(const char *s, const char *p) { return !strncmp(s, p, strlen(p)); }
const unsigned *widget_get_text(void *w) { return 0; }
int canvas_set_font(void *c, const char *f, unsigned px) { return 0; }
float canvas_measure_text(void *c, const unsigned *s, unsigned n) { return 0; }
const char *theme_face(const unsigned *s, int n, int *px) { return 0; }
int script_face(int face, const unsigned *s, int n, int *px) { return face; }
void face_states(void *w, const char *f, int px) {
    static const char *const names[] = { "style:normal:font_name", "style:focused:font_name", "style:disable:font_name" },
                             *const sizes[] = { "style:normal:font_size", "style:focused:font_size", "style:disable:font_size" };
    for (unsigned i = 0; i < 3; ++i) {
        widget_set_prop_str(w, names[i], f);
        if (px) widget_set_prop_int(w, sizes[i], px);
    }
}
void font_weight_mark(void *w, int bold) {}
void home_pane_read(int *services, int *games, int *free_tenths) { *services = 5; *games = 4; *free_tenths = 412; }
extern volatile unsigned library_gen;
unsigned library_failed;
static int count_calls, count_answer = 704;
static pthread_t count_thread_seen;
int library_count(const char *sql) {
    ++count_calls, count_thread_seen = pthread_self();
    return strstr(sql, "sum(e=0)") ? count_answer == 704 ? 312 : count_answer : count_answer;
}
int on_home_music_onclick(void *ctx, void *e) { return 0; }
int on_home_stream_onclick(void *ctx, void *e) { return 0; }
static void *laid_out;
int widget_layout(void *w) { laid_out = w; return 0; }
void list_row_show(void *row, int on) {}
int widget_paint(void *w, void *c) { return 0; }
int widget_set_prop_str(void *x, const char *k, const char *v) {
    if (!strcmp(k, "style:normal:text_align_h")) W(x)->right = !strcmp(v, "right");
    return 0;
}
int widget_destroy(void *w) { return 0; }
int canvas_translate(void *c, int x, int y) { return 0; }
/* Stock's off-screen canvas, when offline_ok: the screen's size and BGRA8888 format, its pixels offline[] */
static int offline_ok, offline_asks;
static unsigned offline[320 * 375];
static char offline_lcd[0x200], offline_canvas[0x100];
void *canvas_offline_create(unsigned ww, unsigned h, unsigned f) {
    ++offline_asks;
    if (!offline_ok) return 0;
    assert(ww == 375 && h == 320 && f == LCD_BGRA8888);
    *(void **)(offline_canvas + CANVAS_LCD) = offline_lcd;
    *(int *)(offline_lcd + LCD_W) = 375, *(int *)(offline_lcd + LCD_H) = 320;
    *(int *)(offline_lcd + LCD_LINE_LENGTH) = 375 * 4, *(int *)(offline_lcd + LCD_FORMAT) = LCD_BGRA8888;
    *(void **)(offline_lcd + LCD_OFFLINE_FB) = offline;
    return offline_canvas;
}
int canvas_offline_begin_draw(void *c) { return 0; }
int canvas_offline_end_draw(void *c) { return 0; }
int canvas_offline_destroy(void *c) { return 0; }
unsigned unflip(unsigned v) { return v; }
unsigned mix(unsigned a, unsigned b, int j, int n) { return a; }
void bar_title_sync(void *win) {}
void bar_title_name(void *win) {}
/* now_playing.c's: Now Playing's art this song's (np_art_ready), its layout (np_layout), a row lit */
static int np_ready, layout_centred, lit_row = -1;
static void *lit_list;
int np_art_ready(void) { return np_ready; }
int np_layout(void) { return layout_centred; }
static unsigned np_ground_is; /* np_centred.c's, a color_t */
static int card_centred;      /* card_theme.c's: a card theme that lays out Centred */
unsigned np_ground(void) { return np_ground_is; }
int card_playing_layout(void) { return !layout_centred || card_centred; }
void ringnav_light(void *list, int index) { lit_list = list, lit_row = index; }
static int held_drops;
void drop_held(void) { ++held_drops; }
int bar_title_fits(void *label) { return 1; }
void list_value(void *l, const char *t, const char *v) { (void)l, (void)t, (void)v; }
/* CF_STYLE0: main() passes Minimal's .cf from tools/theme.py ROLE_MACROS, thumb off: the tick cases' (Modern inherits it);
 * CF_STYLE1: Classic's, resolved; a theme's stops none (shim_none) but Classic's pane */
static const stops_t shim_none[2], shim_pane[2] = { { 2, { 0, 100 }, { 0x1c1c1c, 0x1c1c1c } }, { 2, { 0, 100 }, { 0x63717b, 0x63717b } } };
static theme_t shim_themes[3] = {
    { .page_row = 48, .page_detail = 64, .page_title_h = 48, .page_x = 36, .page_cap_y = 4, .page_cap_h = 32, .page_det_y = 36, .page_det_h = 24, .home_top = HOME_TOP, .home_full_row = HOME_FULL_ROW, .home_text_x = HOME_DOT_X + HOME_DOT + HOME_DOT_GAP,
      .home_label_end = { HOME_SPLIT_LABEL_END, HOME_LABEL_END }, .sep = shim_none, .home_pane = shim_none, .cf = CF_STYLE0 },
    { .page_row = 32, .page_detail = 52, .page_title_h = 0, .page_x = 20, .page_cap_y = -1, .page_cap_h = 28, .page_det_y = 28, .page_det_h = 18, .home_label_end = { 20, 33 }, .home_text_x = 20, .home_full_row = 375,
      .sep = shim_none, .home_pane = shim_pane, .pane_shadow = 0,
      .pane_shadow_w = 0,
      .pane_shadow_a = { 116, 100, 93, 86, 79, 73, 68, 62, 56, 50, 44, 39, 34, 28, 24, 19, 16, 13, 10, 8, 6, 4, 3, 2, 1 }, .pane_light_a = 0, .pane_note_x = 40, .pane_note_y = 57, .pane_count_y = 185, .pane_count_w = 182,
      .pane_count_px = 27, .cf = CF_STYLE1 },
    { .page_row = 48, .page_detail = 64, .page_title_h = 48, .page_x = 36, .page_cap_y = 4, .page_cap_h = 32, .page_det_y = 36, .page_det_h = 24, .home_full_row = HOME_MODERN_ROW, .home_text_x = HOME_MODERN_TEXT_X,
      .home_label_end = { HOME_MODERN_LABEL_END, HOME_MODERN_LABEL_END }, .sep = shim_none, .home_pane = shim_none, .cf = CF_STYLE0 } };
static short stub_bar_h = 30;
const theme_t *theme(void) { return &shim_themes[classic]; }
const theme_t *motion_theme(void) { return theme(); }
const theme_t *track_panel_theme(void) { return theme(); }
static unsigned card_page; /* a coloured paper (a card theme's page), 0 the theme's grey */
const scheme_t *scheme(void) { /* light is only asked of it in its light half */
    static scheme_t s;
    s.paper = card_page ? card_page : classic == 1 ? 0xffffffu : LIGHT_PAPER * 0x010101u;
    return &s;
}
int client_h(void) { return 320 - stub_bar_h; }
int theme_font(void *w, int role, int was) { return was; } /* the font only: no geometry */
int font_as(void *w, int face, int px, int role, int was) { return was; }
/* The Split pane's painters: the stops asked for, each fill in the colour last set, the count's text. */
#define SHADOW_A(i) ((int[]){ 116, 100, 93, 86, 79, 73, 68, 62, 56, 50, 44, 39, 34, 28, 24, 19, 16, 13, 10, 8, 6, 4, 3, 2, 1 }[i])
static int stops_calls, stops_rect[4], fills;
static const stops_t *stops_arg;
static struct { int x, y, w, h; unsigned color; } fill[1024];
static unsigned fill_color, centred_color;
static char centred_text[32];
static int centred_box[4];
static unsigned centred_px;
void paint_stops(void *c, int x, int y, int ww, int h, const stops_t *s) {
    ++stops_calls; stops_rect[0] = x; stops_rect[1] = y; stops_rect[2] = ww; stops_rect[3] = h; stops_arg = s;
}
int stock_canvas_set_fill_color(void *c, unsigned x) { fill_color = x; return 0; }
/* The screen composed (BGRA8888), when screen_at says where the canvas's origin is: a full-screen Now Playing, the
   status bar and Cover Flow's page each paint their part of it. */
static unsigned screen[320 * 375];
static int screen_on, screen_at[2];
static void screen_put(int x, int y, unsigned p) { /* p in straight alpha */
    x += screen_at[0], y += screen_at[1];
    if (x < 0 || y < 0 || x >= 375 || y >= 320) return;
    unsigned a = p >> 24, *o = &screen[y * 375 + x], out = 0xff000000u;
    for (int i = 0; i < 24; i += 8) out |= ((p >> i & 255) * a + (*o >> i & 255) * (255 - a) + 127) / 255 << i;
    *o = out;
}
int canvas_fill_rect(void *c, int x, int y, int ww, int h) {
    for (int i = 0; screen_on && i < ww * h; ++i)
        screen_put(x + i % ww, y + i / ww, (fill_color & 0xff00ff00u) | (fill_color & 255) << 16 | (fill_color >> 16 & 255));
    assert(fills < 1024);
    fill[fills].x = x; fill[fills].y = y; fill[fills].w = ww; fill[fills].h = h; fill[fills++].color = fill_color;
    return 0;
}
void draw_centred(void *c, const unsigned *s, unsigned n, const void *r, unsigned px, unsigned color) {
    unsigned i = 0;
    for (; i < n && i + 1 < sizeof centred_text; ++i) centred_text[i] = (char)s[i];
    centred_text[i] = 0, centred_color = color;
    memcpy(centred_box, r, sizeof centred_box), centred_px = px;
}
unsigned flat_quiet[2]; /* the flat look's pane (flat_pages): no theme here takes it */
unsigned flat_ink[2];
void final_text(void *c, const char *face, const unsigned *s, const void *r, unsigned px, unsigned color) {}
int ipod_light(void) { return light; }
unsigned flat_page(void) { return light ? scheme()->paper : 0; }
unsigned flat_page_ink(void) { return light ? scheme()->ink : 0xffffff; }
void *playing_blur(void) { return 0; }
widget_t *bar_page(widget_t *top) { return top; }
void bar_background_changed(void) { ++bar_repaints; }
int cover_blur(void **out, const unsigned char *data, const unsigned char *o, unsigned w,
               unsigned h, unsigned stride, int kind) { return 0; }
void blur_draw(canvas_t *c, void *image, int x, int y, int w, int h) {}
void hold_card_flat(canvas_t *c, const rect_t *r, int head, int over, int blurred) {} /* flat.c's: no theme here takes it */
static int square_art;
int ipod_square_art(void) { return square_art; }
int ipod_home_shown(void) { return 0; }
int pinned_shown(void) { return 0; }
const char *pinned_app(void) { return ""; }
int pinned_target(void) { return PIN_NONE; }
const char *pinned_name(int target) { return ""; }
const char *addon_name_of(const char *id) { return id; }
int home_pinned_open(void *x, void *e) { return 0; }
void view_still(void *view) {}
int scroll_view_set_offset(void *view, int x, int y) { return 0; }
int shortcut_is_app(void) { return 1; }
const char *shortcut_app(void) { return "rockbox"; } /* no pane.png on this card */
int card_app_dir(char *dir, const char *id) { sprintf(dir, PEQ_ROOT "/mnt/mmc/.%s", id); return 0; }
int card_home; /* card_rules.c's: no card theme here */
int card_theme_home_mark(void) { return 0; }
int card_theme_menu_backdrop(void) { return 0; }
int card_theme_glass(void) { return 0; }
void text_ink(widget_t *w, unsigned color, int n) { assert(0); }
void glass_art(canvas_t *c, void *image, const rect_t *r, int home) { assert(0); }
void card_rules_home(void *list) {}
unsigned card_rules_art(const char **cover, unsigned key) { return key; }
const char *ipod_home_shortcut(void) { return "Rockbox"; }
int home_shortcut_open(void *x, void *e) { return 0; }
int widget_move_resize(void *x, int left, int top, int ww, int h) {
    int *r = (int *)W(x)->raw; /* W_X, W_Y, W_W, W_H */
    r[0] = left; r[1] = top; r[2] = ww; r[3] = h;
    return 0;
}
int widget_resize(void *x, int ww, int h) { return widget_move_resize(x, ((int *)W(x)->raw)[0], ((int *)W(x)->raw)[1], ww, h); }
void *widget_get_canvas(void *x) { return 0; } /* no canvas: the panel keeps its reserve */
static int insensitive; /* the widget last made insensitive */
int widget_set_sensitive(void *x, int v) { W(x)->numb = !v; if (!v) insensitive = W(x) - w; return 0; }
static int clip_rect[4] = { 0, 0, 375, 320 }; /* the canvas clip, screen x, y, w, h */
int canvas_get_clip_rect(void *c, void *r) { memcpy(r, clip_rect, sizeof clip_rect); return 0; }
int canvas_set_clip_rect(void *c, const void *r) { memcpy(clip_rect, r, sizeof clip_rect); return 0; }
const char *widget_get_type(void *x) { return W(x)->type; }
int widget_get_visible(void *x) { return W(x)->visible; }
int tk_strcmp(const char *a, const char *b) { return strcmp(a ? a : "", b ? b : ""); }
int navigator_back_to_home(void) { return 0; }
static int backs, force_closes, played_cls = -1, played_idx = -1;
unsigned playback_loads; /* playback.c's: ringnav_load's count of queue loads */
static void *force_closed; /* the last window closed unanimated */
int navigator_back(void) { return ++backs, 0; }
static int usb_page; /* USB Storage's page open */
int navigator_window_is_exist(const char *name) { return usb_page && !strcmp(name, "usbmode_page"); }
int window_manager_close_window_force(void *m, void *x) { force_closed = x; return ++force_closes, 0; }
/* play_folder's: the page, its context and the queue as it stood */
static char nav_to[32];
static struct { void *dq; int idx, cls, mode; } nav_ctx;
static void *nav_queue[64];
static unsigned nav_n, navs;
/* np_opens: playing_page opens a window (1, its img_cover at np_art_box; 2 without one; 3 a toast's), the queue
   its context's at MCL_POS (mapped by the test); nav_ms: the open's time on the clock */
static int np_win_box[4] = { 0, 0, 375, 294 };
static int np_opens, nav_ms, np_art_box[4] = { SPOT_ART_X, NP_IPOD_ART_Y, NP_IPOD_ART, NP_IPOD_ART + 40 };
int navigator_to_with_context(const char *n, const void *c) {
    snprintf(nav_to, sizeof nav_to, "%s", n);
    memcpy(&nav_ctx, c, sizeof nav_ctx);
    clock_ms += nav_ms;
    if (np_opens && !strcmp(n, "playing_page")) {
        top_window = np_win = placed(make(0, np_opens == 3 ? "msginfo_dialog" : "playing_page"), np_win_box[0], np_win_box[1], np_win_box[2], np_win_box[3]);
        void *body = placed(make(np_win, "view"), 0, 0, np_win_box[2], np_win_box[3]);
        np_art = np_opens == 1 ? placed(make(body, "image"), np_art_box[0], np_art_box[1], np_art_box[2], np_art_box[3]) : 0;
        shim_queue = nav_ctx.dq, *(volatile int *)MCL_POS = nav_ctx.idx;
    }
    if (!strcmp(n, "playing_page")) played_idx = nav_ctx.idx, played_cls = nav_ctx.cls, ++playback_loads; /* stock's load */
    nav_n = *(const unsigned *)nav_ctx.dq; /* the queue's deque, as below */
    memcpy(nav_queue, (const char *)nav_ctx.dq + sizeof(unsigned), sizeof nav_queue);
    return ++navs, 0;
}
/* slide_menu: square items as high as the menu, plus the spacer. */
int slide_menu_item_width(void *x) { return *(int *)(W(x)->raw + W_H); }
int slide_menu_set_spacer(void *x, int v) { *(int *)(W(x)->raw + SLIDE_SPACER) = v; return 0; }
/* A BGRA8888 pixel, the screen's, in the textures' order (RGBA8888, red low), and back. */
static unsigned texel(unsigned p) { return (p & 0xff00ff00u) | (p & 255u) << 16 | (p >> 16 & 255u); }
/* The frame bitmap (bitmap_t as above) and the canvas: canvas_draw_image keeps what it drew, in the
   textures' order. */
static unsigned drawn_format; /* the last frame drawn's: 3, the screen's BGRA8888, is copied */
static int alpha_ok, drawn_opaque; /* a frame of straight alpha may be drawn (the landing's); the last was opaque */
static int frames, frame_fail, frame_asks, tex_fail, locks, draws, drawn[4];
static unsigned shown[CF_VIEW_H * CF_VIEW_W];
#undef calloc /* the payload's calloc is this shim; the tests' own is libc's */
void *calloc(size_t, size_t);
static int calloc_fail, more_fail, more_asks; /* no memory at all; none for fx.more's slots alone */
static int tex_slots; /* fx_open's last textures: fx_base's and the placeholder */
static unsigned mem_kb = ~0u, mem_asks; /* /proc/meminfo's MemAvailable (chapters.c's), and its reads */
unsigned mem_available_kb(void) { return ++mem_asks, mem_kb; }
#undef free /* the payload's free is this shim too, keeping land_tex and land_back */
void free(void *);
static void *player_tex;
static void *land_tex, *land_back; /* the last art-sized (CF_TEXELS, 4) and back-sized calloc, until freed */
void shim_free(void *p) {
    if (p && p == player_tex) player_tex = 0;
    if (p && p == land_tex) land_tex = 0;
    if (p && p == land_back) land_back = 0;
    (free)(p);
}
void *shim_calloc(size_t n, size_t size) {
    int more = size == 160 * 160 * 4 && n == 64 - 15; /* fx_window's: FX_POOL past a thumb theme's fx_base */
    more_asks += more;
    if (size == 160 * 160 * 4 && !more) tex_slots = (int)n;
    void *p = calloc_fail || (tex_fail && size == 160 * 160 * 4) || (more_fail && more) ? 0 : calloc(n, size);
    if (size == 4 && player_side && (n == NP_IPOD_ART * NP_IPOD_ART || n == player_side * player_side)) player_tex = p;
    if (size == 4 && n == 160 * 160) land_tex = p;
    if (size == 4 && n == BACK_W * 285) land_back = p;
    return p;
}
static int half_ms; /* a half copy's read, on the fake clock */
static int card_us; /* a half copy's read, slept by the loader on a real thread (card()) */
static void card(int us) { __atomic_store_n(&card_us, us, __ATOMIC_SEQ_CST); }
void shim_read(size_t bytes) {
    int us = __atomic_load_n(&card_us, __ATOMIC_SEQ_CST);
    if (bytes != 80 * 80 * 4) return;
    if (us) usleep(us);
    else clock_ms += half_ms;
}
/* The payload's o32 syscalls (cf_syscall), logged: gettid answers 4242; idle_fails refuses the idle
   I/O class. sys_main: one came from the tests' own thread. */
static int sys_log[16][4], sys_n, sys_main, idle_fails;
static pthread_t main_thread;
int cf_syscall(int nr, int a, int b, int c) {
    int *l = sys_log[sys_n++ & 15];
    sys_main |= pthread_equal(pthread_self(), main_thread);
    l[0] = nr, l[1] = a, l[2] = b, l[3] = c;
    return nr == 4222 ? 4242 : nr == 4314 && c == 3 << 13 && idle_fails ? -1 : 0;
}
#define SYS_IS(i, nr, a, b, c) (sys_log[i][0] == (nr) && sys_log[i][1] == (a) && sys_log[i][2] == (b) && sys_log[i][3] == (c))
/* The loader: by default each wake-up reads every copy asked for, its reads off the UI thread's
   clock, as on a thread of its own on a card at once; ld_hold leaves them asked for (cf_ld_step
   reads one); ld_threads runs it on a real thread, card_us each read. */
static int ld_threads, ld_hold, ld_live, ld_started;
void *(*cf_loader(void))(void *);
int cf_ld_step(void), cf_ld(int a);
static void *(*ld_body)(void *);
static void *idle_body(void *x) { return x; }
static void *loader_body(void *x) { __atomic_fetch_add(&ld_live, 1, __ATOMIC_SEQ_CST); ld_body(x); __atomic_fetch_sub(&ld_live, 1, __ATOMIC_SEQ_CST); return 0; }
int shim_thread(pthread_t *t, void *(*f)(void *), void *x) {
    if (f == cf_loader()) ++ld_started, ld_body = f, f = ld_threads ? loader_body : idle_body;
    return pthread_create(t, 0, f, x);
}
int shim_wake(sem_t *s) {
    if (ld_threads) return sem_post(s);
    unsigned c = clock_ms;
    while (!ld_hold && cf_ld_step()) {
    }
    clock_ms = c;
    return 0;
}
void shim_install(void) { clock_ms += half_ms; }
void *bitmap_create_ex(unsigned ww, unsigned h, unsigned line, unsigned format) {
    ++frame_asks;
    if (frame_fail) return 0;
    unsigned *b = calloc(1, 0x48);
    b[0] = ww, b[1] = h, b[2] = line, ((unsigned short *)b)[7] = format;
    *(unsigned char **)((char *)b + 0x14) = calloc(h, line);
    ++frames;
    return b;
}
int bitmap_destroy(void *b) { free(*(void **)((char *)b + 0x14)); free(b); --frames; return 0; }
unsigned char *bitmap_lock_buffer_for_write(void *b) { ++locks; return *(unsigned char **)((char *)b + 0x14); }
int bitmap_unlock_buffer(void *b) { return 0; }
unsigned bitmap_get_line_length(void *b) { return ((unsigned *)b)[2]; }
static int moves_ok, moves, moved[2][2][4]; /* moves_ok: a draw elsewhere than its source, src and dst kept */
int canvas_draw_image(void *c, void *b, const void *src, const void *dst) {
    const int *r = dst, *q = src;
    if (screen_on) {
        const unsigned *px = *(const unsigned **)((char *)b + 0x14), line = ((unsigned *)b)[2] / 4;
        unsigned solid = ((unsigned short *)b)[6] & 1 ? 0xff000000u : 0;
        assert(q[0] >= 0 && q[1] >= 0 && q[0] + q[2] <= ((int *)b)[0] && q[1] + q[3] <= ((int *)b)[1]);
        for (int y = 0; y < q[3]; ++y) for (int x = 0; x < q[2]; ++x)
            screen_put(r[0] + x, r[1] + y, px[(q[1] + y) * (int)line + q[0] + x] | solid);
        ++draws;
        return 0;
    }
    if (!(((unsigned short *)b)[6] & 1) && (((unsigned *)b)[0] == 100 || ((unsigned *)b)[0] == 96)) {
        assert(!memcmp(q, (int[]){ 0, 0, ((unsigned *)b)[0], ((unsigned *)b)[1] }, 16));
        memcpy(note_drawn, r, sizeof note_drawn);
        return 0;
    }
    if (moves_ok && memcmp(r, q, 16)) {
        assert(moves < 2 && ((unsigned short *)b)[6] & 1);
        memcpy(moved[moves][0], q, 16), memcpy(moved[moves++][1], r, 16);
        return 0;
    }
    ++draws;
    drawn_opaque = ((unsigned short *)b)[6] & 1;
    assert(!memcmp(r, q, 16) && (drawn_opaque || alpha_ok)); /* 1:1, and marked opaque unless a test allows alpha */
    memcpy(drawn, r, sizeof drawn);
    unsigned fw = ((unsigned *)b)[0] < CF_VIEW_W ? ((unsigned *)b)[0] : CF_VIEW_W, fh = ((unsigned *)b)[1] < CF_VIEW_H ? ((unsigned *)b)[1] : CF_VIEW_H;
    for (unsigned y = 0; y < fh; ++y) memcpy(shown + y * CF_VIEW_W, *(unsigned char **)((char *)b + 0x14) + y * ((unsigned *)b)[2], fw * 4);
    if ((drawn_format = ((unsigned short *)b)[7]) == 3)
        for (unsigned i = 0; i < fh * CF_VIEW_W; ++i) shown[i] = texel(shown[i]);
    return 0;
}
int stock_home_trampoline(void *win, void *ctx) { return 0; }
/* The songtable writers' stock bodies; during_write runs inside one, as an open mid-scan would. */
static void (*during_write)(void);
static int stock_write(void) { if (during_write) during_write(); return 0; }
int library_update(void *a, void *b) { return stock_write(); } /* library_scan.c: test/fw/test_library_scan.py */
int exportPlayList(int all, void *lists, void *songs) { return -2; }
int stock_scan_folder_trampoline(void *a, void *b) { return stock_write(); }
int stock_delete_song_trampoline(void *a, void *b) { return stock_write(); }
void library_scope_scan(void) {} /* the marker walk: test/library_scope.py */
int library_scope_hidden(const char *path) { (void)path; return 0; } /* no markers here */
int coverflow_scan_all(void *, void *);
static void rescan(void) { coverflow_scan_all(0, 0); } /* the library changed, as only a scan changes it */

static int (*timer_fn)(const void *);
static unsigned timer_ms; /* the last timer's period */
static int timer_fail; /* no timer to be had */
unsigned timer_add(int (*f)(const void *), void *ctx, unsigned ms) {
    if (timer_fail) return 0;
    timer_fn = f, timer_ms = ms;
    return 1;
}
int timer_remove(unsigned id) { timer_fn = 0; return 0; }
void stop_timer(unsigned *t) { if (*t) timer_remove(*t); *t = 0; } /* navigation.c's */
void rearm(unsigned *t, int (*f)(const void *), unsigned ms) { stop_timer(t); *t = timer_add(f, 0, ms); }
static void run(void) { while (timer_fn) { int (*f)(const void *) = timer_fn; timer_fn = 0; usleep(1000); f(0); } }

/* libcstl: a deque of record pointers; the query stubs fill the staging deque. */
typedef struct { unsigned n; void *at[1024]; } deque; /* a playlist of 600 songs fits */
void *shim_dir;
void *_create_deque(const char *t) { return calloc(1, sizeof(deque)); }
void deque_init_copy(void *d, const void *s) { *(deque *)d = *(const deque *)s; }
void deque_assign(void *d, const void *s) { *(deque *)d = *(const deque *)s; }
void deque_clear(void *d) { ((deque *)d)->n = 0; }
void deque_init(void *d) { ((deque *)d)->n = 0; }
void _deque_push_back(void *d, ...) {
    va_list a;
    va_start(a, d);
    ((deque *)d)->at[((deque *)d)->n++] = va_arg(a, void *);
    va_end(a);
}
void deque_destroy(void *d) {
    if (shim_queue == d) shim_queue = 0; /* np_opens borrows the panel's deque */
    free(d);
}
void deque_pop_back(void *d) { --((deque *)d)->n; }
unsigned deque_size(const void *d) { return ((const deque *)d)->n; }
void *deque_at(const void *d, unsigned i) { return i < ((const deque *)d)->n ? ((const deque *)d)->at[i] : 0; }

static char records[1024][0x60], names[1024][64], paths[1024][600];
static int albums, queries, groupings;
static void album(const char *name, const char *art) {
    char *r = records[albums], dir[500];
    snprintf(names[albums], 64, "%s", name);
    snprintf(dir, sizeof(dir), PEQ_ROOT "/music/%s", name);
    mkdir(dir, 0755);
    snprintf(paths[albums], 600, "%s/01.flac", dir);
    FILE *f = fopen(paths[albums], "w"); fclose(f);
    if (art) { snprintf(dir + strlen(dir), 100, "/%s", art); f = fopen(dir, "w"); fclose(f); }
    memset(r, 0, 0x60);
    *(int *)(r + REC_ID) = albums + 1;
    *(char **)(r + REC_ALBUM) = names[albums];
    *(char **)(r + REC_ARTIST) = "Artist";
    *(char **)(r + REC_PATH) = paths[albums++];
}
/* Stock groups albums by name alone, and appends an "Unknown Album" row (id -1) whenever any album
   exists; unknown_songs is what its press, getMusicByAlbum(NULL), finds. */
static int unknown_row, unknown_songs;
static char unknown_record[0x60], untagged_song[0x60], untagged_more[0x60];
static int untagged_two; /* getMusicByAlbum(NULL) finds untagged_more too */
int getAllAlbum(void) {
    deque *d = shim_dir;
    ++queries;
    d->n = 0;
    for (int i = 0, j; i < albums; ++i) {
        for (j = 0; j < i && strcasecmp(names[j], names[i]); ++j) {}
        if (j == i) d->at[d->n++] = records[i];
    }
    if (unknown_row && albums) {
        *(int *)(unknown_record + REC_ID) = -1;
        *(const char **)(unknown_record + REC_ALBUM) = "Unknown Album";
        *(const char **)(unknown_record + REC_ARTIST) = "Unknown Artist";
        d->at[d->n++] = unknown_record;
    }
    return albums;
}
static int music_only;
const char *music_where(void) { return MUSIC_WHERE; }
extern void *staged(int (*query)(void *), void *arg, int *count);
void *staged_music(int (*query)(void *), void *arg, int *count) {
    music_only = 1;
    void *out = staged(query, arg, count);
    music_only = 0;
    return out;
}
/* an artist's groupings (of_names) go straight to stock's query, the scope token expanded
   (library_scope.c's, no markers here); and tags.c's quoting */
int toolsQueryDbTable(const char *db, const char *sql, void *row, int sort);
int stock_dbquery_trampoline(const char *db, const char *sql, void *row, int sort) {
    return toolsQueryDbTable(db, sql, row, sort);
}
char *library_scope_query(const char *sql) { return sql ? strdup(sql) : 0; }
int scan_quote(char *sql, unsigned cap, unsigned *n, const char *s) {
    if (*n + 3 >= cap) return 0;
    sql[(*n)++] = '\'';
    for (; s && *s; ++s) {
        if (*n + 3 >= cap) return 0;
        if (*s == '\'') sql[(*n)++] = '\'';
        sql[(*n)++] = *s;
    }
    sql[(*n)++] = '\'';
    sql[*n] = 0;
    return 1;
}
static int spoken_path(const char *path) {
    return !strncasecmp(path, "/mnt/mmc/audiobooks/", 20) ||
           !strncasecmp(path, "/mnt/mmc/podcasts/", 18) ||
           (strlen(path) >= 4 && !strcasecmp(path + strlen(path) - 4, ".m4b"));
}
int disc_head(void *list, unsigned i) { return 0; } /* discs.c: test/fw/test_discs.py */
void disc_caption(widget_t *item, void *r, int right, int centred) { }
void albumskip_browsed(int cls, void *list, void *r) { } /* albumskip.c: test/fw/test_albumskip.py */
unsigned first_on_card(void *q) { /* albumskip.c, with the songs album() put on disk */
    unsigned n = deque_size(q);
    for (unsigned i = 0; i < n; ++i)
        if (!access(P(deque_at(q, i), REC_PATH), F_OK)) return i;
    return n;
}
int tag_split_artists(void) { return 0; } /* tag_split.c, off: test/fw/test_tag_split.py */
int tag_split_has(const char *tag, const char *name, int artists) { return 0; }
/* library_pages.c's: a playlist's displayed copy, its spoken songs left out */
int music_records(void *list, int discovery) {
    deque *d = list;
    unsigned k = 0;
    for (unsigned i = 0; i < d->n; ++i) {
        const char *path = *(const char **)((char *)d->at[i] + REC_PATH);
        if (discovery || !path || !spoken_path(path)) d->at[k++] = d->at[i];
    }
    return (int)(d->n = k);
}
int spoken(const char *path) { return path && spoken_path(path); } /* library_pages.c's */
static int unknown_queries;
int getMusicByAlbum(const char *a) {
    deque *d = shim_dir;
    d->n = 0;
    if (!a) {
        ++unknown_queries;
        if (unknown_songs) d->at[d->n++] = untagged_song;
        if (untagged_two) d->at[d->n++] = untagged_more;
    } else {
        /* The query owns the tracks it reorders. The cards keep the original records. */
        static char songs[1024][REC_SIZE];
        for (int i = 0; i < albums; ++i)
            if (!strcasecmp(names[i], a) && (!music_only || !spoken_path(paths[i])))
                d->at[d->n++] = memcpy(songs[i], records[i], REC_SIZE);
    }
    return (int)d->n;
}

/* The albums told apart (a record each), and Sort's ranking queries over that grouping in another
   order, here the test's own order by name; a row may differ in case from the stock one, as the
   grouping allows. */
static const char *ranked[16], *rank_sql;
static char rank_rows[16][0x60];
static int rank_year[16]; /* the Year query's year column */
/* settings.c's Year order: newest first (0) or oldest. */
static int year_old;
/* settings.c's Fast Navigation: letters, years and half copies; main turns it on for their tests */
static int big_library;
static int artist_view;
static int cf_position; /* Cover Flow's Position Bar */
static int reduce_motion;
static int cf_cards = 1; /* Show Action Covers, on by default; action_covers_off has it off */
/* settings.c's: those above, the rest (Artist Album Order, Hide ... on Home) off */
int pod_value(int i) {
    return i == POD_YEAR_OLD ? year_old : i == POD_BIG_LIB ? big_library : i == POD_ARTIST_CF ? artist_view
           : i == POD_CF_POSITION ? cf_position : i == POD_REDUCE_MOTION ? reduce_motion
           : i == POD_CF_CARDS ? cf_cards : 0;
}
/* Stock's row maker for a ranking query (split_row's first four columns): the album named by v[1]
   as a row of its own, added to the staged deque. */
static int rank_n;
int album_row(void *a, int n, char **v, char **c) {
    assert(n == 4 && rank_n < 16);
    char *r = rank_rows[rank_n++];
    memset(r, 0, 0x60);
    *(int *)(r + REC_ID) = atoi(v[0]);
    *(const char **)(r + REC_ALBUM) = v[1]; /* ranked[]'s, which outlives the row */
    *(const char **)(r + REC_ARTIST) = v[2];
    *(const char **)(r + REC_PATH) = v[3];
    ((deque *)shim_dir)->at[((deque *)shim_dir)->n++] = r;
    return 0;
}
/* stock's song row maker: an artist's songs' read (coverflow_artist_songs) runs here only in test/fw */
int db_song_row_callback(void *a, int n, char **v, char **c) { return 0; }
int toolsUpdateDbTable(const char *db, const char *sql) { return 1; } /* only a drop-flag scan writes */
int toolsGetUserStop(void) { return 0; }
int card_mounted(void) { return 1; }
int msg_counting(void) { return 0; }
int toolsQueryDbTable(const char *db, const char *sql, void *row, int sort) {
    assert(!strcmp(db, "/mnt/data/database.db") && !sort && strstr(sql, "group by album COLLATE NOCASE,ifnull(albumsonger"));
    deque *d = shim_dir;
    d->n = 0;
    if (!strstr(sql, " order by ")) {
        ++groupings;
        int music = strstr(sql, "fileurl not like") != 0;
        for (int i = 0; i < albums; ++i) {
            const char *path = *(const char **)(records[i] + REC_PATH);
            if (music && spoken_path(path)) continue;
            d->at[d->n++] = records[i];
        }
        if (music && unknown_songs) d->at[d->n++] = unknown_record;
        return (int)d->n;
    }
    assert(strstr(sql, "time_create") || strstr(sql, "year"));
    rank_sql = sql;
    /* each row's columns as text, as SQLite hands them: id, album, songer, the art track,
       albumsonger, and YEAR_SQL's year */
    int cols = strstr(sql, ALBUM_YEAR " from") ? 6 : 5;
    rank_n = 0;
    for (int i = 0; ranked[i]; ++i) {
        char id[12], year[12];
        snprintf(id, sizeof id, "%d", i + 1), snprintf(year, sizeof year, "%d", rank_year[i]);
        char *v[6] = { id, (char *)ranked[i], "Artist", "/music/x/01.flac", 0, year };
        for (int j = 0; j < albums; ++j)
            if (!strcasecmp(names[j], ranked[i])) {
                v[2] = *(char **)(records[j] + REC_ARTIST);
                v[3] = *(char **)(records[j] + REC_PATH);
                v[4] = *(char **)(records[j] + REC_ALBUM_ARTIST);
            }
        ((int (*)(void *, int, char **, char **))row)(0, cols, v, 0);
    }
    ++queries;
    return (int)d->n;
}
/* library_lists.c's and navigation.c's: Most Played's counts, per stock record here, and the
 * library lists' article. */
static unsigned played[1024];
/* playback.c's generator, falling: Random shows the stock order reversed. */
static unsigned dice = 1000;
unsigned rand_below(unsigned n) { return dice-- % n; }
void album_plays(int (*album_of)(void *), unsigned *sum) {
    for (int i = 0; i < albums; ++i) {
        int a = played[i] ? album_of(records[i]) : -1;
        if (a >= 0) sum[a] += played[i];
    }
}
void ringnav_sort_key(char *s) {
    if (!strncasecmp(s, "the ", 4)) memmove(s, s + 4, strlen(s + 4) + 1);
}

/* The stock art calls: each writes its source into dst, and checks the locks it runs under. */
pthread_mutex_t shim_parse = PTHREAD_MUTEX_INITIALIZER, shim_play = PTHREAD_MUTEX_INITIALIZER;
static int held[2], order[64], norder, calls, embedded_fails, block_at = -1, blocked;
static char made[64][600];
int shim_lock(void *m) {
    order[norder++ % 64] = m == &shim_parse ? 1 : 2;
    assert(!held[m == &shim_play]);
    held[m == &shim_play] = 1;
    return pthread_mutex_lock(m);
}
int shim_unlock(void *m) { held[m == &shim_play] = 0; return pthread_mutex_unlock(m); }
static int write_art(const char *dst, const char *what) {
    snprintf(made[calls++ % 64], 600, "%s", what);
    if (calls - 1 == block_at) { blocked = 1; while (blocked) usleep(1000); }
    FILE *f = fopen(dst, "w"); /* none once the card is gone */
    if (f) fputs(what, f);
    return f && !fclose(f);
}
/* Cover Flow's .jpg.tmp; playlist art's .tmp.jpg, its 52 px small one too. */
static int tmp_dst(const char *dst) { return strstr(dst, ".jpg.tmp") || strstr(dst, ".tmp.jpg"); }
int toolsThumbSpecCover(const char *src, const char *dst, int ww, int h) {
    assert((ww == 160 || ww == 52) && h == ww && held[0] && !held[1] && tmp_dst(dst));
    /* a playlist's own picture, any file the user drops in, is decoded by ffmpeg alone, out of demo */
    assert(!strstr(src, "_explaylist_data"));
    if (strstr(src, ".webp") || strstr(src, "Bad")) return 0; /* stock decodes only JPEG and PNG */
    return write_art(dst, strrchr(src, '/') + 1);
}
static int album_asks; /* each toolsGetAlbumCover, found or not */
int toolsGetAlbumCover(const char *src, const char *dst, int ww, int h) {
    assert(ww == 160 && h == 160 && held[0] && held[1] && tmp_dst(dst));
    ++album_asks;
    return embedded_fails ? 0 : write_art(dst, "embedded");
}
static int extern_found;
int toolsGetExternCover(const char *src, const char *dst, int ww, int h) {
    assert(ww == 320 && h == 320 && !held[0] && !held[1]);
    return extern_found ? write_art(dst, "extern") : 0;
}
static unsigned free_blocks = 1 << 20, card_blocks = 1 << 21, statfs_calls; /* 4 GB free of 8 GB */
static unsigned fills_after; /* the look at the space after which the card is full (under 16 MB) */
int shim_statfs(const char *p, void *out) {
    assert(!strcmp(p, PEQ_ROOT "/mnt/mmc/.coverflow"));
    ++statfs_calls;
    unsigned *s = out;
    s[1] = 4096, s[3] = card_blocks, s[7] = free_blocks; /* MIPS o32 statfs: f_bsize, f_blocks, f_bavail */
    if (statfs_calls == fills_after) free_blocks = 4000;
    return 0;
}

void *shim_queue;
unsigned char shim_memory[0x800]; /* g_memory_info, which album_memory fills */
unsigned char shim_covertype;
unsigned char shim_guide; /* g_guideflag, which coverflow_home clears */
char shim_lastcover[1024], shim_id3[2716];
static widget *page;
/* A payload join has begun: worker_stop sets the cancel, then joins the art worker. */
static volatile int joining;
int shim_join(pthread_t t, void **result) { joining = 1; return pthread_join(t, result); }
/* The album in hand finishes once the cancel is set, however late the main thread gets to stop(); the caller clears
   joining before it starts this. */
static void *release(void *unused) { while (!joining) usleep(1000); blocked = 0; return 0; }
static void open_page(void) {
    widget home;
    memset(&home, 0, sizeof(home));
    coverflow_home(&home, 0);
    page = &w[nw + 1];
    home.click(home.ctx, 0);
    run();
}
static void key(int k) { int e[16] = {0}; e[EVENT_KEY / 4] = k; w[16382].click(0, e); run(); }
static void close_page(void) { w[16383].click(w[16383].ctx, 0); }
static void mid_write(void) { open_page(); close_page(); }
static void open_classic(void) { classic = 1, frame_fail = 0, square_art = 1, pressed = 0; open_page(); }
unsigned fnv(unsigned h, const unsigned char *s);
static int last_album(int i) { /* the card holds album i's key as the one to reopen on */
    unsigned key = 0;
    FILE *f = fopen(PEQ_ROOT "/mnt/mmc/.coverflow/album", "rb");
    int ok = f && fread(&key, sizeof(key), 1, f) == 1;
    if (f) fclose(f);
    return ok && key == fnv(fnv(FNV_SEED, (const unsigned char *)"Artist"), (const unsigned char *)names[i]);
}
static widget *slide(void) {
    for (int i = nw; i > page - w; --i) if (!strcmp(w[i].type, "slide_menu")) return &w[i];
    return 0;
}
static const char *title(void) {
    for (int i = nw; i > page - w; --i) if (!strcmp(w[i].type, "hscroll_label") && w[w[i].parent].parent == page - w) return w[i].text;
    return "";
}
/* The cache file of Artist's album_name. */
static char *art_file(char *path, const char *album_name) {
    unsigned h = 2166136261u;
    for (const unsigned char *s = (const unsigned char *)"Artist"; *s; ++s) h = (h ^ *s) * 16777619u;
    h *= 16777619u;
    for (const unsigned char *s = (const unsigned char *)album_name; *s; ++s) h = (h ^ *s) * 16777619u;
    h *= 16777619u;
    snprintf(path, 600, PEQ_ROOT "/mnt/mmc/.coverflow/%08x.jpg", h);
    return path;
}
static long size(const char *album_name) {
    char path[600];
    for (int i = 0; i < albums; ++i) {
        if (strcmp(names[i], album_name)) continue;
        art_file(path, names[i]);
        struct stat s;
        return stat(path, &s) ? -1 : s.st_size;
    }
    return -2;
}
static int tmp_files(void) {
    int n = 0;
    DIR *d = opendir(PEQ_ROOT "/mnt/mmc/.coverflow");
    for (struct dirent *e; d && (e = readdir(d));) n += strstr(e->d_name, ".tmp") != 0;
    if (d) closedir(d);
    return n;
}


