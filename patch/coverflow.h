#ifndef Q2_COVERFLOW_H
#define Q2_COVERFLOW_H
/* What the coverflow*.c files and playlist_art.c share:
 * the page's state, the depth renderer's and the flip's, which the thumb reads,
 * the thumb's follower, which the renderer reads, the poses and columns the letters draw with, the
 * texture pool the loader fills, and the flip's geometry, buffers and pixels the landing turns. */
#include "offsets.inc"
#include "peq.h"
#ifndef PEQ_HOST
#include "stock.h"
#endif
#include "chapters.h"
#include "library_scope.h"
#include "playback.h"
#include "xiph.h"

enum { ARTIST_ALBUMS = 1, RATED_ALBUMS, ALBUM_TRACKS, PLAYLISTS, APP_COVERS }; /* cf.scoped */
/* an artist's covers, its own, with albums it appears on: the Also Appears On… card, first */
#define ALSO_CARD (cf.also && !cf.appearing)
#define FAVS_CARD (cf.favs && !cf.appearing) /* the artist's Favourites card */
/* after the albums: an artist's Also Appears On… and All Albums (two or more), the rated albums'
 * Sort; none after the library's, whose Sort and Refresh are Cover Flow settings' Sort and Refresh
 * Cover Flow (coverflow_sort_step, coverflow_refresh_art), nor after the playlists or an app's, nor
 * anywhere with Show Action Covers off */
#define CARDS                                                                                      \
    (!pod_value(POD_CF_CARDS) ? 0                                                                  \
     : cf.scoped == ARTIST_ALBUMS                                                                  \
         ? ALSO_CARD + FAVS_CARD + (deque_size(cf.albums) > 1)                                     \
         : cf.scoped && cf.scoped != PLAYLISTS && cf.scoped != APP_COVERS)
#define ABS(x) ((x) < 0 ? -(x) : (x))

typedef struct {
    char *track; /* the album's first track, copied so the thread never reads stock deques */
    unsigned key;
    int shared; /* another album has a track in this folder, so its cover.jpg may be theirs */
} job_t;
typedef struct {
    widget_t *page, *body, *covers, *slide, *name, *artist, *title;
    void *albums, *tracks; /* our copies of the stock query results; albums in the Sort's order */
    void *stock;           /* the albums in stock order, which albums is, or is sorted from */
    int sort, sort_read;   /* the Sort card's order (SORT_*), from SORT_FILE once */
    int year_old, artists; /* the Year order and Artists settings albums was sorted in */
    int on_sort;           /* the next load centres the Sort card */
    int resort;  /* Display settings changed the library's order: the next load reads it */
    int held_id; /* the next load centres the album of this id (coverflow_sort_pick), 0 none */
    job_t *jobs;
    unsigned long thread;
    unsigned timer, title_timer; /* title_timer: the captions follow the centre cover mid-move */
    int titled;                  /* the album the captions name, + 1 */
    unsigned saved_album, albums_gen; /* albums_gen: library_gen when albums was queried */
    int screen, album, running, text_albums;
    volatile int done, total, cancel;
    /* Scoped (ARTIST_ALBUMS, RATED_ALBUMS, ALBUM_TRACKS, PLAYLISTS or APP_COVERS, else 0): an
     * artist's albums (coverflow_artist), albums holding them, the rated ones (coverflow_rated),
     * stock holding them in the library's order and sort their own order, one album's tracks alone
     * (coverflow_goto_album), the playlists, albums holding their containers
     * (coverflow_playlists), or a card app's covers, albums an empty record for each
     * (coverflow_app); all_albums, all_stock and all_sort the library's, back on close.
     * saved_album belongs to the library alone. */
    int scoped, all_sort;
    void *all_albums, *all_stock;
    /* An artist's covers: the albums it appears on, or (appearing) its own, while albums is the
     * other (appears); 0 when it appears on none. */
    void *also;
    int appearing;
    /* An artist's songs in My Fav (favourites_of), its Favourites card's, 0 for none; faving: the
     * tracks shown are those. */
    void *favs;
    int faving;
} cf_page_t;
enum { PREPARING, COVERS, TRACKS };
extern cf_page_t cf;

/* On the card, beside stock's own cover cache (/mnt/mmc/.sldp); playlist_art.c's files too. */
#define ART_DIR PEQ_ROOT "/mnt/mmc/.coverflow"
#define PL_BUILDING ART_DIR "/pl-building" /* playlist_art.c's art_note */
#define BUILDING ART_DIR "/building"       /* the key and track of the album the worker is on */
#define ART_SIZE 160                       /* a texture's side, texels */
/* A texture is held by columns, texel x, y at x * ART_SIZE + y: column() walks down one, and reads
 * adjacent words. */
#define CF_TEXELS (ART_SIZE * ART_SIZE)
#define CF_ONE 65536
#define CF_REACH 3 /* ring slots either side of the centre that can show (fading in) or preload */
#define CF_EYE16 (16 * cfs.eye) /* the eye's distance, 1/16 px */
#define CF_HALF16 (16 * ART_SIZE / 2)
#ifndef ART_FFMPEG
#define ART_FFMPEG "/usr/bin/ffmpeg"
#endif
#define CF_WIDE_REACH 7 /* CF_REACH under a thumb theme, for the row at speed */
#define CF_WIDE (2 * CF_WIDE_REACH + 1)
#define TAIL_GLIDE 4 /* albums coverflow_tail and the scrub glide; farther, at once */
/* textures going by letters: the covers on the screen and the ones ahead of the row, the letter's
 * and the letters' either side of it (fx_window); 100 KB each */
#define FX_POOL 64
#define LD_SLOTS 32       /* the half copies the loader holds at most; 25.6 KB each */
#define CF_ENTER_SPEED 12 /* the entry into letters' least speed, albums a second */
#define CF_FOLD_MS 450    /* the fold out of letters onto the letter's first album, ms */
#define CF_MISS 99
extern cf_style_t cfs; /* the active theme's Cover Flow values, copied at page open (cf_restyle) */
/* A right-hand cover t (16.16, >= 0) from the visual position: centre xc and depth zc (1/16 px),
 * rotation c, s (16.16), brightness (of 256) and the eye it is seen from (1/16 px). Left covers
 * mirror it. */
typedef struct {
    int xc, zc, c, s, bright, eye;
} pose_t;

/* The centre cover on its way back from Now Playing. hz is the horizon in 1/256 percent.
 * Mix the player's picture (already slanted for Left, lean) into the shelf's by weight of
 * 256. lift_line sets the column's rows and how far it extends above and below the face
 * in 1/256 px. */
typedef struct {
    int y, hz, size, lean, rows, above, below;
    const unsigned *art;
    unsigned weight;
} lift_t;

/* The frame being drawn, nearest cover first: each pixel's alpha byte holds the coverage so far
 * (255 opaque), and a layer only fills what is left, which composites as drawing back to front
 * would. Per column, rows solid_top to solid_bottom are known opaque and skipped outright, so the
 * hidden parts of side covers cost nothing. A negative solid_top marks an untouched column. */
typedef struct {
    unsigned *d;
    int pitch;
    lift_t *lift;
    short solid_top[CF_VIEW_W], solid_bottom[CF_VIEW_W];
} shelf_t;

/* fx.mode: the shelf, letters' held row (leaning right or left), the fold, the entry */
enum { FX_SHELF, FX_HELD, FX_FOLD, FX_HELD_LEFT, FX_ENTRY };
/* The depth renderer's state: the frame, the textures of the covers around the visual position
 * and the placeholder's. No frame: the flat fallback (stock images on the slide_menu). */
typedef struct {
    void *frame;                     /* bitmap_t *, CF_VIEW_W x cfs.view_h BGRA8888 */
    unsigned *tex;                   /* fx_base()'s slots, then the placeholder */
    int album[FX_POOL];              /* each slot's album + 1; 0 is empty */
    const unsigned *art[FX_POOL];    /* its texture: the slot's own, or the placeholder */
    unsigned char half[FX_POOL];     /* it holds the album's half copy (half_read) */
    int c, frac, drawn, style, lead; /* the position, Light Mode and blur in the drawn frame */
    int arch;                        /* and how far its arch had formed (16.16) */
    int todo;                        /* a cover wanted still waits for its load (FX_BUDGET_MS) */
    int mode;                        /* what the frame holds (FX_SHELF ...) */
    int letters_at, next, prev; /* the album + 1 the letters' windows are of, and those letters */
    int halves;                 /* coverflow_halves' next album */
    unsigned half_at;           /* and when it last made a copy, ms (HALF_GAP_MS) */
    int half_ms, full_ms;       /* the last load's ms, a half copy wanted or not */
    /* The loader: a thread that reads the half copies fx_window asks for into stage, ld[s]'s
     * at stage + s * HALF_TEXELS. state (LD_*) hands each request over, atomically; key and album
     * are the UI thread's while it is LD_FREE, ok the loader's while LD_READ. rank the UI thread
     * moves in any state while the loader compares it, so both sides use atomics. */
    struct {
        unsigned key;
        int album, rank, state, ok;
    } ld[LD_SLOTS];
    unsigned *stage;
    unsigned gate[8];     /* a zeroed sem_t, posted when there are requests */
    unsigned long loader; /* the thread */
    int ld_on, ld_stop;   /* ld_on: 1 running, 0 not asked yet, -1 could not start (the UI thread
                           * then reads the half copies) */
    unsigned paint_at;    /* fx_window's last frame, ms */
    unsigned *more; /* going by letters, FX_POOL's slots past the shelf's; freed as they end */
    int no_more;    /* refused (MemAvailable short) or their calloc failed: not asked again until
                       letters end */
    void *blur;
    int blurred; /* last settled album + 1, 0 for plain paper */
} cf_depth_t;
extern cf_depth_t fx;

#define HOT static inline __attribute__((always_inline)) /* -Oz would call these per pixel */
/* p scaled by b (of 256), per 8-bit channel; alpha is left 0. */
HOT unsigned shade(unsigned p, unsigned b) {
    return ((p & 0xff00ffu) * b >> 8 & 0xff00ffu) | ((p & 0xff00u) * b >> 8 & 0xff00u);
}
/* A colour red low (RGBA8888: a half copy on the card) as the screen's BGRA8888, as a texel is,
 * opaque; both ways, but for the alpha. */
HOT unsigned bgra(unsigned p) { /* R and B from p turned half way round (one rotr) */
    return 0xff000000u | (p & 0xff00u) | ((p >> 16 | p << 16) & 0xff00ffu);
}
/* A decoded cover pixel over the page (RGBA), in the screen's BGRA. */
HOT unsigned cover_pixel(const unsigned char *px, const unsigned char *o, unsigned paper) {
    unsigned a = px[o[3]], r = px[o[0]], g = px[o[1]], b = px[o[2]], k = 255 - a;
    if (a < 255)
        r = (r * a + (paper & 255) * k) / 255, g = (g * a + (paper >> 8 & 255) * k) / 255,
        b = (b * a + (paper >> 16 & 255) * k) / 255;
    return 0xff000000u | r << 16 | g << 8 | b;
}
HOT unsigned tilt_mix(unsigned a, unsigned b, unsigned w) { /* a to b, w of 256 */
    return shade(a, 256 - w) + shade(b, w);
}
/* a to b by w of 256, both opaque; where either is clear (a cover's bars), the nearer as it is */
HOT unsigned texel_mix(unsigned a, unsigned b, unsigned w) {
    if (!(a >> 24 && b >> 24)) return w < 128 ? a : b;
    unsigned rb = (a & 0xff00ffu) * (256 - w) + (b & 0xff00ffu) * w;
    unsigned rgb = a * (256 - w) + b * w;
    return 0xff000000u | ((rb >> 8) & 0xff00ffu) | (((rgb - rb) >> 8) & 0xff00u);
}
/* Down texel_line's column at v (16.16 texels). Left's slant has already been
 * filtered at display size. On its way to and from the shelf, blend only over
 * the middle half between pixel centres, holding fine strokes near either end. */
static inline unsigned texel_down(const unsigned *line, int size, int v, int filtered) {
    int y = v - 0x8000;
    if ((unsigned)y >= (unsigned)(size - 1) << 16) return line[y < 0 ? 0 : size - 1];
    unsigned w = (unsigned)y >> 8 & 255;
    line += y >> 16;
    if (filtered) {
        if (w < 64 || w >= 192) return line[w >> 7];
        w = 2 * w - 128;
    }
    return texel_mix(line[0], line[1], w);
}

/* The texel row, of ah, at y (1/256 px) in a column from top down, step (12 bits) a px. */
HOT int texel_row(int y, int top, int step, int ah) {
    int v = ((y + 128 - top) >> 4) * step >> 20;
    return v < 0 ? 0 : v < ah ? v : ah - 1;
}

/* Classic's flip to the tracks panel (flip_open): its frame, the panel as painted and the turn. */
static inline int flip_enabled(void) {
    return track_panel_theme()->painter[PAINT_PAGES] & PAGES_CLASSIC_LIGHT;
}
/* The canvas takes RGBA. A card palette can supply coloured paper in either mode. */
static inline unsigned flip_paper(void) {
    if (track_panel_theme() != theme()) return RGBA(flat_page());
    return 0xff000000u | (ipod_light() ? scheme()->paper : 0);
}
#define FLIP_TICK_MS 16
#define FLIP_H 294   /* the frame's rows, the client area's */
#define FLIP_EYE 700 /* px; the shelf's eye can be nearer than the panel's half width */
#define FLIP_PART 24 /* px each way */
#define BACK_H 285
#define FLIP_MS 270
#define PANEL_Y 9
#define PANEL_HEAD 57
#define PANEL_MUTED 0xffaaaaaau /* stock's second line: the theme's muted, white when selected */
#define PANEL_TWO 45 /* a playlist's rows, title over artist: five show, an album's seven */
/* Under the flat look (flat_pages) the panel wears the hold menu's card (hold_card_flat) a pixel
 * in, so the turn carries its ring: whole rows in CARD_ROWS, HOLD_FOOT of paper under them, the
 * ring no lower than QM_FOOT; below it the shelf's ground. */
#define CARD_ROWS (QM_FOOT - (320 - FLIP_H) - PANEL_Y - PANEL_HEAD - HOLD_FOOT)
typedef struct {
    void *frame;    /* bitmap_t *, CF_VIEW_W x FLIP_H */
    unsigned *back; /* BACK_W x BACK_H, the panel as painted */
    const unsigned *front;
    widget_t *panel, *sheet, *title, *artist;
    unsigned timer, t0;
    int dir;   /* 1 turning to the panel, -1 back, 0 at rest */
    int drawn; /* the e the frame holds */
    int light;
    int card; /* the flat look's card's height (flip_open), 0 for Classic's panel */
} cf_flip_t;
extern cf_flip_t fl;

/* The covers held by the thumb (docs/internals.md#coverflow-thumb): one follower per UI pass, in
 * albums from SLIDE_INDEX, its speeds a ms. on: it owns the offset, until it commits. */
typedef struct {
    float pos, vel, goal, lead, lead_v, rate, tau, ticks, seen, seen_lead, stretch;
    unsigned at, tick_at, edge_at, letter_at;
    int raw, on, finger, held, dir, dead, early, clicked, bounced, capped, jump;
    /* Fast Navigation off: 1.7.6's letters (th_beat), each named on the moving row from the last
     * one named (jump_to), jump_pace apart (letter_at) */
    int beat, jump_to;
    int lean, fold;   /* the way the row leans (1: as right-hand covers; against th.dir as letters
                         began), kept through the entry, the letters and the fold, 0 from the
                         landing; folding back out from it */
    unsigned fold_at; /* the fold's start */
    float enter;      /* the entry's travel left to letters, in albums; 0 once in */
    float fold_off, fold_vel; /* where the row was, albums from the letter's first, and its
                                 speed, albums a ms, as the fold began */
    float hold_lead, hold_run, hold_xrun, hold_xs; /* going by letters, the row held as the entry
                              left it (coverflow_hold): its facing point's lead and run (albums),
                              the shelf's shift and a cover's xc an album as a pose (1/16 px) */
    int hold_k; /* and the album at the screen's middle, from the row's frac centre (16.16) */
    float arch, seen_arch; /* how far the arch has formed, 0 to 1 (th_arch) */
} cf_thumb_t;
extern cf_thumb_t th;

/* coverflow.c */
void coverflow_play(int row);
int flip_alloc(void);
int flip_capture(void);
unsigned album_key(void *r);
unsigned tags_key(const char *artist, const char *album);
int coverflow_bounded(widget_t *w);
int covers_live(void);
float ff_decay(float s);
void coverflow_wheel_land(void); /* coverflow_thumb.c */
int stride_of(widget_t *s);
void titles(unsigned c);
int push_x(widget_t *w, int dx, const motion_t *m);
int coverflow_count(unsigned gen);
int coverflow_open(void *ctx, event_t *event);
int touched(void);
int retitle(const void *unused);

/* coverflow_home.c */
unsigned *cf_player_art(widget_t *art, int size, int flat);
void slant_render(unsigned *d, int pitch, int side, int rows, const unsigned *tex, int t,
                  unsigned paper);
void home_show(widget_t *w, int on);

/* coverflow_art.c */
int album_art(const char *track, const char *dst, int shared, unsigned *left);
void art_note(const char *note, unsigned key, const char *track);
void art_strike(const char *note);
int ff_wait(int pid, const char *tmp, const char *dst, int *exited, unsigned *left);
int ff_thumb(const char *src, const char *dst, int w, int h, unsigned *left);
char *art_path(char *out, unsigned key, const char *suffix);
unsigned *art_keys(unsigned *n);
unsigned char *folders_shared(void *albums, unsigned count);
void build_art(const job_t *j);

/* coverflow_albums.c */
int coverflow_jump(widget_t *w, int from, int dir, unsigned *letter);
int coverflow_letter_first(int i, unsigned *letter);
unsigned coverflow_group(int i);
int coverflow_letter_next(widget_t *w, int from, int dir, int n, unsigned *letter);
int lettered(widget_t *w);
void drop_albums(void);
void *staged(int (*query)(void *), void *arg, int *count);
int albums(void *album);
const char *album_name(void *r);
void *album_copies(void *list);
void *music_albums(void *list, int artist);
void *cover_albums(void *stock);
void *sorted(void);
void *appearances(void *guests, void *own);

/* coverflow_render.c */
#define CF_CLEAR ~0u /* cf_decode's bar: none */
int cf_pixels(unsigned *bitmap, unsigned *out, unsigned size, unsigned bar, int lean);
int cf_decode(const char *url, unsigned *out, int unload, unsigned bar);
void cf_transpose(unsigned *t, int n);
/* the texture pool (fx_window): the shelf's slots, then the placeholder */
int fx_base(void);
#define FX_PLACEHOLDER (fx.tex + fx_base() * CF_TEXELS)
unsigned *fx_buf(int i);
int fx_slot(int album);
void fx_fill(int i, int a, int half);
void fx_unletter(int c);
/* the depth renderer, which the letters draw with (coverflow_letters.c) */
extern const int cf_cos90[17];
void cf_restyle(void);
void turn(int a, int other, pose_t *p);
void pose(int t, pose_t *p);
int project(const pose_t *p, int u);
int unproject(const pose_t *p, int dx, int *u, int *h);
void draw_posed(shelf_t *f, const pose_t *p, int side, const unsigned *tex, int spread);
void texel_line(unsigned *line, const unsigned *tex, int size, int rows, int x, int filtered);
int slant_column(float p, int left, int right, int *height);
void draw_quad(shelf_t *f, int xl, int xr, int hl, int hr, const unsigned *tex, int bright,
               unsigned bar);
int cf_floor(float x);
int cf_round(float x);
float cf_smooth(float x);
int coverflow_hit(int frac, int x, int y);
int fx_slots(void);
void fx_close(void);
int fx_open(void);
int art_url(char *url, unsigned a);
void flip_sides(void);
void panel_ink(void);

extern int stock_home_trampoline(widget_t *win, void *ctx),
    stock_scan_folder_trampoline(void *, void *), stock_delete_song_trampoline(void *, void *),
    stock_file_created_trampoline(const char *),
    stock_album_cover_trampoline(const char *, const char *, int, int),
    stock_png_thumb_trampoline(const char *, const char *, int, int),
    stock_jpeg_thumb_trampoline(const char *, const char *, int, int),
    stock_picture_info_trampoline(const char *, int *, int *, int *, int *, int *),
    stock_picture_probe_trampoline(const char *, int *, int *, int *, int *);

/* coverflow_letters.c */
float coverflow_enter_v(void);
float coverflow_hold(void);
int coverflow_window(int frac);
void draw_row(shelf_t *f, int frac, const unsigned *const *ring);
void arch_pose(int t, pose_t *p);
int fold_t16(void);
void draw_fold(shelf_t *f, const unsigned *const *ring, int t16, int lean, int off16);

/* coverflow_loader.c: half copies, and the loader that reads them (its requests' LD_* states) */
enum { LD_FREE, LD_WANT, LD_READ, LD_READY };
int half_read(unsigned key, unsigned *tex);
int ld_state(int s);
int ld_find(int album);
void ld_ask(const int *want, int k);
void ld_take(int s, int i, int a);
void ld_quit(void);
void coverflow_halves(void);

/* coverflow_land.c: Classic's landing */
int coverflow_landing(void);
int land_turning(void);
int land_start(void *t, int row, unsigned t0);
void land_paint(widget_t *w, canvas_t *canvas);
void land_art(widget_t *w, canvas_t *canvas);
void land_drop(void);
/* coverflow_land.c: the way back from Now Playing to the shelf */
void back_arm(void);
int back_frame(void);
unsigned back_paper(unsigned paper);
int back_pose(shelf_t *f, int t, pose_t *p, const unsigned *tex);
extern unsigned short cf_inset[ART_SIZE];
void flip_done(void); /* coverflow.c: the panel's turn over; at rest, the panel shut */
extern const char *cf_guests_where; /* coverflow_albums.c: an artist's guests' where term, or 0 */
extern unsigned long cf_guests_thread; /* and the thread reading with it */

/* Optional browsing position, and its scrub by touch. */
void coverflow_position_paint(widget_t *w, canvas_t *canvas);
int coverflow_position_press(int x, int y);
int coverflow_position_touch(int type, int x, int y);
void coverflow_position_lift(void);
int coverflow_position_held(void);
#endif
