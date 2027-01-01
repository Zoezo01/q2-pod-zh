/* Ratings: a song's, album's or artist's hearts, Now Playing's heart and its picker, the Library's
 * Ratings lists, and the card's copy of the ratings. */
#include "card_paths.h"
#include "navigation.h"
#include "card_sync.h"

/* A table's kept word and its slot, sorted by the word without its hearts, then slot (rate_index).
 */
typedef struct {
    unsigned key, slot;
} rate_ix_t;
/* Ratings: the songs' 1-4 and albums' and artists' 1-5 heart tables (calloc'd on first use); Now
 * Playing's heart and the heart's stock click context, the 1-4 fill, the hearts picked, the heart's
 * hold timer (rate_held once it fired), and the album or artist rated (its table and key, 0 for the
 * playing track); the Ratings menu, and Artists' page with its names. navigation.h's st has the
 * windows and the list page. */
static struct {
    unsigned *rates, *album_rates;
    widget_t *rate_fav;
    void *rate_ctx;
    widget_t *rate_fill;
    int rate_shown;                     /* the fill's hearts plus 1, 0 for a new fill */
    int rate_pick, rate_was, rate_held; /* the hearts picked, those the picker opened on */
    int rate_armed;                     /* a press came down on the picker: its release is a tap */
    unsigned rate_at;                   /* when a hold opened the picker (never 0), else 0 */
    unsigned rate_hold, rate_tick, rate_album;
    unsigned rate_fails[3]; /* the songs', albums' and artists' saves' failed reads (blob_load) */
    unsigned mine_fails;    /* RC_MINE's in a row */
    widget_t *rt_menu;
    int rt_held; /* the list a Play/Pause hold on the menu shuffles */
    unsigned *artist_rates;
    int rate_table; /* rate_album's table: RATE_ALBUMS or RATE_ARTISTS */
    widget_t *ar_page;
    char **ar_names; /* Ratings → Artists' rows, each name after its hearts' digit */
    unsigned ar_n;
    rate_ix_t *ix[3]; /* each table's index, 0 until a lookup builds it (rate_index) */
    unsigned ixn[3];
} ra __attribute__((section(".scratch")));

/* Ratings (docs/internals.md#ratings): 0 to 5 hearts a song. 5 is stock's My Fav, so Now Playing's
 * heart, the queue menu's Favourites rows and Loved stay one; 1 to 4 are kept here by listen_key,
 * its low three bits holding the hearts, read once into a table calloc'd on first use. */
#define RATINGS_FILE "/mnt/data/ringnav-ratings"
/* Albums keep 1 to 5 hearts apart from their songs, by coverflow_albums.c's album_id: 5 is the
 * album's favourite, there being no stock one, and puts its songs in My Fav (rate_album_favs). */
#define ALBUM_RATINGS_FILE "/mnt/data/ringnav-album-ratings"
/* Artists keep 1 to 5 hearts by artist_id, the name an Artists row shows: 5 is the artist's
 * favourite and leaves its songs as they are. */
#define ARTIST_RATINGS_FILE "/mnt/data/ringnav-artist-ratings"
static const char *const rate_files[][2] = {
    { RATINGS_FILE, RATINGS_FILE ".tmp" },
    { ALBUM_RATINGS_FILE, ALBUM_RATINGS_FILE ".tmp" },
    { ARTIST_RATINGS_FILE, ARTIST_RATINGS_FILE ".tmp" },
};
/* Now Playing's heart click (playing_page_init binds it to img_fav with the window): stock's My
 * Fav toggled for the playing track (manage_myfav), and the heart's image with it. */
#define FAV_CLICK ((int (*)(void *, event_t *))0x540488)
/* The heart's rows in its image, which the fill cuts: 21 from row 3 in play_fav's 28 px (its foot
 * clear, NP_ICON_PAD; test/build.py measures it) and from row 6 in the flat look's 32 px
 * (tools/art.py np_heart). */
#define FAV_HEART_TOP 3
#define FAV_HEART_ROWS 21
#define FLAT_HEART_TOP 6

/* Table k's words: RATE_SONGS', RATE_ALBUMS' or RATE_ARTISTS'. */
static unsigned **rate_table(int k) {
    return k == RATE_ARTISTS ? &ra.artist_rates : k ? &ra.album_rates : &ra.rates;
}
/* Table k written. */
static int rate_io(int k) {
    return blob_io(rate_files[k][0], rate_files[k][1], *rate_table(k),
                   RATE_SLOTS * sizeof *ra.rates, 1);
}
/* The table read in (blob_load), NULL while it can't be (or no memory); fails counts a save's
 * failed reads.
 * ponytail: while the file can't be read every lookup reads again (calloc, open, free): a sort by
 * hearts over thousands of albums costs a fraction of a second on the UI thread; a retry at most
 * once a second would lift it. */
static unsigned *rates_load(int k, unsigned *fails) {
    unsigned **t = rate_table(k);
    if (!*t && (*t = calloc(RATE_SLOTS, sizeof **t)) &&
        !blob_load(rate_files[k][0], *t, RATE_SLOTS * sizeof **t, fails))
        free(*t), *t = 0;
    return *t;
}
static unsigned *rates(int k) { return rates_load(k, 0); }

static int rate_ix_cmp(const void *a, const void *b) {
    const rate_ix_t *x = a, *y = b;
    int c = key_cmp(&x->key, &y->key);
    return c ? c : key_cmp(&x->slot, &y->slot);
}
/* Table k's index, built when it has none: each kept word's key and slot, sorted. 0 when memory
 * runs out, and rate_slot scans then. rate_keep drops it after each change. The card's import
 * can add many ratings in one pass, so rc_rate grows it a block at a time. */
#define RATE_BLOCK 64u
static rate_ix_t *rate_index(int k) {
    unsigned *t = *rate_table(k), n = 0;
    if (!ra.ix[k]) {
        for (unsigned i = 0; i < RATE_SLOTS; i++) n += t[i] != 0;
        unsigned blocks = n ? (n + RATE_BLOCK - 1) / RATE_BLOCK : 1;
        rate_ix_t *v = calloc(blocks * RATE_BLOCK, sizeof *v);
        for (unsigned i = 0, j = 0; v && i < RATE_SLOTS; i++)
            if (t[i]) v[j].key = t[i] & ~7u, v[j++].slot = i;
        if (v) qsort(v, n, sizeof *v, rate_ix_cmp);
        ra.ix[k] = v, ra.ixn[k] = n;
    }
    return ra.ix[k];
}
/* The first entry with this key (the slot a scan finds first), or its insertion point. */
static unsigned rate_lower(const rate_ix_t *v, unsigned n, unsigned key) {
    unsigned want = key & ~7u, lo = 0, hi = n;
    while (lo < hi) {
        unsigned mid = (lo + hi) / 2;
        if (v[mid].key < want)
            lo = mid + 1;
        else
            hi = mid;
    }
    return lo;
}
/* key's slot: the first whose word matches key above its hearts; with free, the first free one when
 * none does; -1 when neither. */
static int rate_slot(int k, unsigned key, int free) {
    unsigned *t = rates(k);
    rate_ix_t *v = t ? rate_index(k) : 0;
    if (v) {
        unsigned i = rate_lower(v, ra.ixn[k], key);
        if (i < ra.ixn[k] && v[i].key == (key & ~7u)) return (int)v[i].slot;
        if (!free) return -1;
    }
    int empty = -1;
    for (int i = 0; t && i < RATE_SLOTS; i++) {
        if (!v && t[i] && (t[i] ^ key) < 8) return i; /* no index: the scan's own match */
        if (!t[i] && empty < 0) {
            if (v) return i; /* the index already ruled out a match further on */
            empty = i;
        }
    }
    return free ? empty : -1;
}

/* The hearts kept in table k for key, 1 to 4 for a song or 5 for an album or artist, else 0 (a
 * malformed slot too). */
int rate_kept(int k, unsigned key) {
    int i = rate_slot(k, key, 0), n = i < 0 ? 0 : (int)(rates(k)[i] & 7);
    return n <= 4 + (k != RATE_SONGS) ? n : 0;
}

/* Keeps n hearts for key: a song's 1 to 4, none for 0 and 5 (My Fav's); an album's or artist's 1
 * to 5. 1 when saved, 0 when the table is full, -1 when the file was not written (the slot then as
 * it was). */
int rate_keep(int k, unsigned key, int n) {
    if (!rates_load(k, &ra.rate_fails[k])) return -1; /* never written over a table not read */
    int some = n > 0 && n < 5 + (k != RATE_SONGS), i = rate_slot(k, key, some);
    if (i < 0) return !some;
    unsigned *t = rates(k), old = t[i];
    t[i] = some ? (key & ~7u) | (unsigned)n : 0;
    free(ra.ix[k]), ra.ix[k] = 0; /* the next lookup rebuilds it */
    if (rate_io(k)) {
        ratings_copy_due();
        return 1;
    }
    t[i] = old;
    return -1;
}

/* Report only failures from rate_keep. */
int rate_saved(int k) {
    if (k <= 0) toast(k ? tr("Rating not saved") : tr("Ratings are full"));
    return k > 0;
}

/* r's My Fav changed to on: the card app whose favdir holds it is told (addon_fav_path), as for
 * Now Playing's heart and the queue menu's Favourites rows. 0 when it wasn't, said in a toast. */
int fav_told(void *r, int on) {
    addon_player_heart_changed();
    if (!r || addon_fav_path(P(r, REC_PATH), on)) return 1;
    toast(tr("Favourite not sent to the app"));
    return 0;
}

/* Five hearts is a favourite, so an album's are its songs' too: the queue menu's album's tracks
 * into My Fav through batch-select's Add (0xf00a skips those already in it), or out.
 * ponytail: taking an album out takes every song; nothing records which were favourites first. */
void rate_album_favs(void *album, int on) {
    ringnav_wdt_long(); /* a write a song: the Unknown Album card holds every untagged one */
    void *t = qm_collect(album);
    unsigned n = deque_size(t);
    if (on && n) {
        batch_init_selectrecord((int)n);
        for (unsigned i = 0; i < n; i++) batch_set_selectitem((int)i);
        batch_add_file(0xf001, 0xf00a, t, P(p_vector_select_record, 0), 0);
    }
    /* Off tells the app only of songs that were in My Fav: a song liked on its server, never
     * hearted here, is not the Q2's to unlike. The notices stop at the first the card refuses. */
    int told = 1;
    for (unsigned i = 0; i < n; i++) {
        void *r = deque_at(t, i);
        int was = on || checkFavExist(r) != 0;
        if (!on) deleteMusicFromFav(r);
        if (was && told) told = fav_told(r, on);
    }
    deque_destroy(t);
    ratings_copy_due();
}

/* The playing local track (the queue menu's types), or 0. */
static void *rate_track(void) {
    unsigned at, n, type = (unsigned)MCL(MCL_TYPE);
    if (!local_class(type)) return (void *)0;
    return queue_now(&at, &n);
}

/* "♥♥♥♡♡" for n hearts, in s (16 bytes). */
const char *hearts_text(char *s, int n) {
    char *p = s;
    for (int i = 0; i < 5; i++) p += tk_snprintf(p, 4, i < n ? "\xe2\x99\xa5" : "\xe2\x99\xa1");
    return s;
}

/* A theme's glyph on w (tools/art.py): the half's image, set only on a change. */
static void np_image(widget_t *w, const char *glyph) {
    char name[40];
    tk_snprintf(name, sizeof name, "classic_light_%s_%s", glyph, ipod_light() ? "l" : "d");
    if (w && tk_strcmp(widget_get_prop_str(w, "image", ""), name)) {
        image_base_set_image(w, name);
        widget_invalidate_force(w, (void *)0);
    }
}
/* The fill on an empty heart: the playing track's 1-4 hearts, hidden for none and on a full heart
 * (My Fav, whatever was kept before). */
static void rate_fill_sync(void) {
    if (!ra.rate_fill) return;
    void *r = rate_track();
    int n = r ? rate_kept(0, listen_key(r)) : 0;
    if (n && !tk_strcmp(widget_get_prop_str(ra.rate_fav, "image", ""), "play_fav")) n = 0;
    /* this runs every 500 ms: only a change repaints the fill */
    if (ra.rate_shown == n + 1) return;
    ra.rate_shown = n + 1;
    widget_invalidate_force(ra.rate_fill, (void *)0);
    widget_set_visible(ra.rate_fill, n != 0, 0);
}

/* The fill (rate_bind's overlay, the heart's size and place) is the bottom n/5 of the
 * heart's area, drawn from the image a full heart shows and centred as the heart is: play_fav, or
 * the flat look's np_heart_on as np_marks.c picks it. */
static void fill_at(canvas_t *canvas, int x, int y0) {
    widget_t *w = ra.rate_fill;
    int n = ra.rate_shown - 1;
    if (!w || n < 1 || !P(canvas, CANVAS_LCD)) return;
    const char *image = "play_fav";
    char name[40];
    int top = FAV_HEART_TOP;
    if (flat_pages()) {
        tk_snprintf(name, sizeof name, FLAT_ART "np_heart_on_%s", ipod_light() ? "l" : "d");
        image = name, top = FLAT_HEART_TOP;
    }
    unsigned bitmap[64]; /* bitmap_t: width @0, height @4 */
    if (widget_load_image(w, image, bitmap)) return;
    int bw = (int)bitmap[0], bh = (int)bitmap[1];
    /* rows of the heart's 21 per rating, set by eye on the Q2: 1 a sliver over the outline at the
     * tip, then even steps, 4 leaving a gap the eye sees at the top */
    static const unsigned char cut[4] = { 6, 9, 12, 16 };
    int k = cut[n - 1], y = top + FAV_HEART_ROWS - k;
    int src[4] = { 0, y, bw, k },
        dst[4] = { x + (I(w, W_W) - bw) / 2, y0 + (I(w, W_H) - bh) / 2 + y, bw, k };
    canvas_draw_image(canvas, bitmap, src, dst);
}
/* A moving heart is drawn on the window. Its sibling's own clip cannot reach the shifted glyph. */
void rate_fill_mark(widget_t *m, canvas_t *canvas, int shift) {
    if (m == ra.rate_fav) fill_at(canvas, I(m, W_X) + shift, I(m, W_Y));
}
void rate_fill_paint(widget_t *w, canvas_t *canvas) {
    if (w && w == ra.rate_fill && !np_mark_slides(ra.rate_fav)) fill_at(canvas, 0, 0);
}

static int rate_tick(const void *unused) {
    if (g_backlight_status) rate_fill_sync();
    return 8; /* RET_REPEAT */
}

static int rate_tap(void *ctx, event_t *event);
static int rate_out(void *ctx, event_t *event);
static int rate_press(void *ctx, event_t *event);
/* The picker goes down with its page or panel (Coverflow's load destroys the page's children). */
static int rate_panel_gone(void *win, event_t *event) {
    if (win == st.rate_on) st.rate_on = (void *)0;
    st.rate_box = (void *)0; /* rate_panel names it again */
    return 0;
}
/* The picker on win, made on first use: a dark rounded panel, its caption, then five of the
 * heart's own images. */
static widget_t *rate_panel(widget_t *win) {
    widget_t *panel = widget_lookup(win, "rate_panel", 0);
    /* Classic's panel paints itself (ringnav_paint_bg) */
    int gloss = classic_pages();
    if (panel) {
        if (gloss) st.rate_box = panel;
        return panel;
    }
    int h = 110, w = 5 * 56 + 24;
    /* Classic's widget also holds the panel's ring and soft shadow, so they repaint with it
     */
    int mx = gloss ? PANEL_PAD : 0, my = gloss ? PANEL_PAD - PANEL_DROP : 0;
    if (gloss) { /* under the panel, over the page: a tap outside leaves it as Return does */
        widget_t *out = image_create(win, 0, 0, I(win, W_W), I(win, W_H));
        widget_set_name(out, "rate_out");
        widget_set_prop_str(out, "clickable", "true");
        widget_on(out, EVT_CLICK, rate_out, (void *)0);
        widget_on(out, EVT_POINTER_DOWN, rate_press, (void *)0);
    }
    panel =
        text(win, (I(win, W_W) - w) / 2 - mx, (I(win, W_H) - h) / 2 - my, w + 2 * mx, h + 2 * mx);
    widget_set_name(panel, "rate_panel");
    if (gloss) {
        st.rate_box = panel;
        widget_set_prop_int(panel, "style:normal:bg_color", 0);
    } else {
        widget_set_prop_int(panel, "style:normal:bg_color",
                            (int)(0xff000000u | FILL_RGB)); /* opaque */
        widget_set_prop_int(panel, "style:normal:round_radius", LETTER_RADIUS);
    }
    widget_t *caption = text(panel, mx, my + 8, w, 28);
    if (gloss) { /* the ink, which Light Mode's style hook flips back */
        widget_set_prop_int(caption, "style:normal:text_color",
                            (int)RGBA(flip_if(ipod_light(), scheme()->ink)));
        widget_set_prop_str(caption, "style:normal:font_name", "classic-light");
        widget_set_prop_int(caption, "style:normal:font_size", 22);
    }
    for (int i = 0; i < 5; i++) {
        /* centred in it, Classic's 32 x 30 heart starts 58 down the panel */
        widget_t *heart = image_create(panel, mx + 12 + i * 56, my + 44 + gloss, 56, 56);
        image_set_draw_type(heart, IMAGE_DRAW_CENTER);
        widget_set_prop_str(heart, "clickable", "true");
        widget_on(heart, EVT_CLICK, rate_tap, (void *)(long)(i + 1));
        widget_on(heart, EVT_POINTER_DOWN, rate_press, (void *)0);
    }
    widget_on(panel, EVT_DESTROY, rate_panel_gone, win);
    widget_on(win, EVT_DESTROY, rate_panel_gone, win);
    return panel;
}

/* The picker's hearts and caption for rate_pick. */
static void rate_paint(void) {
    widget_t *panel = rate_panel(st.rate_on);
    char t[64] = "";
    int gloss = classic_pages();
    for (int i = 0; i < 5; i++) {
        widget_t *heart = widget_get_child(panel, (unsigned)i + 1);
        if (gloss)
            np_image(heart, i < ra.rate_pick ? "heart_on" : "heart_off");
        else
            image_base_set_image(heart, i < ra.rate_pick ? "play_fav" : "play_unfav");
    }
    const char *caption = t;
    if (!ra.rate_pick)
        caption = tr("Unrated");
    else if (gloss && ra.rate_pick == 1)
        caption = tr("1 Heart");
    else
        tk_snprintf(t, sizeof t, gloss ? tr("%d Hearts") : tr("%d of 5"), ra.rate_pick);
    widget_set_text_utf8(widget_get_child(panel, 0), caption);
}

/* The picker shown and touchable, or not; and what's under it takes a touch again, or doesn't. */
static void rate_vis(widget_t *win, int on) {
    widget_t *panel = rate_panel(win);
    widget_set_visible(panel, on, 0);
    /* stock's hit test skips only the insensitive, hidden or not */
    widget_set_sensitive(panel, on);
    widget_t *out = widget_lookup(win, "rate_out", 0);
    if (!out) return;
    widget_set_visible(out, on, 0);
    widget_set_sensitive(out, on);
}

/* Closes the picker, and with save rates rate_pick: an album or artist (rate_album) if still the
 * queue menu's row or Coverflow's centre card, else the playing track, My Fav in or out through the
 * heart's own click and the rest kept here. */
static void rate_close(int save) {
    widget_t *win = st.rate_on;
    if (!win) return;
    st.rate_on = (void *)0;
    rate_vis(win, 0);
    int n = ra.rate_pick;
    if (save && ra.rate_album) { /* the menu's album or artist, still on its page */
        void *a = window_manager_get_top_window(window_manager()) == win ? qm_record() : (void *)0;
        int artist = ra.rate_table == RATE_ARTISTS;
        if (!a || (artist ? qm_artist_id(a) : qm_album_id(a)) != ra.rate_album) {
            toast(artist ? tr("Artist changed") : tr("Album changed"));
            return;
        }
        if (rate_saved(rate_keep(ra.rate_table, ra.rate_album, n)) && !artist &&
            (n == 5 || ra.rate_was == 5))
            rate_album_favs(a, n == 5);
        return;
    }
    void *r = save ? rate_track() : (void *)0;
    if (!r) return;
    int fav = checkFavExist(r) != 0;
    if (!rate_saved(rate_keep(0, listen_key(r), n))) return;
    if ((n == 5) != fav) FAV_CLICK(ra.rate_ctx, (void *)0), ratings_copy_due(), fav_told(r, n == 5);
    rate_fill_sync();
}

/* A tap on the picker is a press that came down on it. The hold that opened it is still down
 * where the picker now is, the last heart on the stock page and the first on the centred one, and
 * its release chose that heart (#303): it never came down here, so it chooses nothing, and neither
 * does a press within RATE_SETTLE_MS of the opening, the same finger settling. ponytail: why
 * stock clicks a heart that saw no press is not traced (the abort in rate_long was meant to stop
 * it); a finger that lifts and comes down again later than that is a tap. */
#define RATE_SETTLE_MS 400
static int rate_press(void *ctx, event_t *event) {
    ra.rate_armed = !ra.rate_at || (unsigned)time_now_ms() - ra.rate_at >= RATE_SETTLE_MS;
    return 0;
}
static int rate_tapped(void) {
    int armed = ra.rate_armed;
    ra.rate_armed = 0;
    return armed;
}
/* The heart the picker opened on, tapped again, takes the rating away. */
static int rate_tap(void *ctx, event_t *event) {
    if (!rate_tapped()) return STOP;
    int n = (int)(long)ctx;
    ra.rate_pick = n == ra.rate_was ? 0 : n;
    rate_close(1);
    return STOP;
}
static int rate_out(void *ctx, event_t *event) {
    if (rate_tapped()) rate_close(0);
    return STOP;
}

/* The picker over win on pick hearts, for the queue menu's album or artist key in table k or, with
 * key 0, the playing track: the wheel moves the rating, Centre saves it and Return leaves it as it
 * was; a tap on a heart saves that many, or none on the one it opened on. */
int rate_show(widget_t *win, int pick, int k, unsigned key) {
    if (!win || st.rate_on) return 0;
    st.rate_on = win;
    ra.rate_pick = ra.rate_was = pick;
    ra.rate_table = k, ra.rate_album = key;
    ra.rate_armed = 0, ra.rate_at = 0;
    rate_paint();
    rate_vis(win, 1);
    return 1;
}
/* Now Playing's, on the playing track's rating. */
int rate_open(void) {
    void *r = rate_track();
    return r && rate_show(st.rate_win, checkFavExist(r) ? 5 : rate_kept(0, listen_key(r)), 0, 0);
}

/* The wheel, Centre and Return while the picker is up. */
int rate_key(widget_t *top, unsigned key) {
    if (!st.rate_on || top != st.rate_on) return 0;
    if (key == KEY_NEXT || key == KEY_PREV) {
        ra.rate_pick = clamp_step(ra.rate_pick, 5, key == KEY_NEXT ? 1 : -1);
        rate_paint();
    } else if (key == KEY_CENTER || key == KEY_RETURN)
        rate_close(key == KEY_CENTER);
    else
        return 0;
    drop_input();
    return 1;
}

/* Holding the heart RATE_HOLD_MS opens the picker; a tap is stock's, a full heart then keeping
 * nothing here, so taking it away leaves the song unrated. The picker aborts the press, so the
 * slide_view under the heart lets go of its grab and the picker takes the next touch. */
static int rate_long(const void *unused) {
    ra.rate_hold = 0;
    if (!pointer_down() || !(ra.rate_held = rate_open())) return 0;
    ra.rate_at = (unsigned)time_now_ms() | 1;
    unsigned abort_event[12];
    pointer_event_init(abort_event, EVT_POINTER_ABORT, st.rate_win, 0, 0);
    widget_dispatch_event_to_target_recursive(st.rate_win, (event_t *)abort_event);
    return 0;
}
static int rate_down(void *ctx, event_t *event) {
    ra.rate_held = 0;
    rearm(&ra.rate_hold, rate_long, RATE_HOLD_MS);
    return 0;
}
/* Returns 0 as stock's does: a STOP skips the slide_view's own release, and it keeps its grab.
 * A card app's streamed song with an item has the app's heart instead (tidal.c app_fav), flipped
 * at once in stock's Tidal images, as stock's own click draws a 0xf1 track's. */
static int rate_fav_click(void *ctx, event_t *event) {
    stop_timer(&ra.rate_hold);
    if (ra.rate_held || st.rate_on) {
        ra.rate_held = 0;
        return 0;
    }
    int app = app_fav();
    if (app >= 0) image_base_set_image(ra.rate_fav, app ? "tidal_fav_add" : "tidal_fav_rm");
    if (app == -2) toast(tr("Favourite not saved"));
    if (app == -3)
        toast(tr("This app has no favourites")); /* an app's song without an item: not Tidal's */
    if (app != -1) return 0;
    FAV_CLICK(ctx, event);
    ratings_copy_due();
    void *r = rate_track();
    if (r) rate_keep(0, listen_key(r), 0), fav_told(r, checkFavExist(r) != 0);
    rate_fill_sync();
    return 0;
}

static int rate_gone(void *win, event_t *event) {
    if (win != st.rate_win) return 0;
    stop_timer(&ra.rate_hold);
    stop_timer(&ra.rate_tick);
    st.rate_win = ra.rate_fav = ra.rate_ctx = ra.rate_fill = (void *)0;
    ra.rate_held = 0;
    return 0;
}

/* Swap stock's click for one that tells a hold from a tap. On a return to this page,
 * the replacement still has stock's context and the fill is already over the heart. */
void rate_bind(widget_t *win) {
    widget_t *fav = widget_lookup(win, "img_fav", 1);
    if (st.rate_win) rate_gone(st.rate_win, (void *)0);
    void *item = click_bound(fav, (void *)FAV_CLICK);
    int opening = item != 0;
    if (!item) item = click_bound(fav, (void *)rate_fav_click);
    ra.rate_ctx = item ? P(item, 0) : (void *)0;
    if (!ra.rate_ctx) return;
    st.rate_win = win;
    ra.rate_fav = fav;
    if (opening) {
        widget_off_by_func(fav, EVT_CLICK, (void *)FAV_CLICK, ra.rate_ctx);
        widget_on(fav, EVT_CLICK, rate_fav_click, ra.rate_ctx);
        widget_on(fav, EVT_POINTER_DOWN, rate_down, (void *)0);
        ra.rate_fill =
            image_create(P(fav, W_PARENT), I(fav, W_X), I(fav, W_Y), I(fav, W_W), I(fav, W_H));
        widget_set_name(ra.rate_fill, "rate_fill");
        widget_set_sensitive(ra.rate_fill, 0); /* the heart takes the taps under it */
        widget_on(win, EVT_DESTROY, rate_gone, win);
    } else
        ra.rate_fill = widget_lookup(P(fav, W_PARENT), "rate_fill", 0);
    ra.rate_shown = 0;
    ra.rate_tick = timer_add(rate_tick, (void *)0, 500);
    rate_fill_sync();
}

/* The Library's Ratings row: its menu, then a page of one list's songs, as Most Played's. */
static int fav_songs(void *unused) {
    return getAllFav(); /* select * from myfav, stock's song rows */
}

int rt_play(void *ctx, event_t *event) {
    play_folder(st.rt_list, (int)(long)ctx, 0xf001);
    return 0;
}
/* A list's page closed (this one's or Long Songs', library_lists.c): its songs go. */
int rt_closed(void *ctx, event_t *event) {
    st.rt_page = 0;
    if (st.rt_list) deque_destroy(st.rt_list);
    st.rt_list = 0;
    return 0;
}
static int rt_menu_closed(void *ctx, event_t *event) {
    ra.rt_menu = 0;
    return 0;
}

/* Each of songs' hearts into h: 5 for My Fav's, else the kept 1-4. My Fav's keys and the kept are
 * sorted apart, so a song looks itself up in each, not in every rated one; the low three bits,
 * where the kept hold their hearts, are left out of the match, as rate_slot leaves them. */
static void rate_all(void *songs, unsigned char *h) {
    int nf;
    void *favs = staged(fav_songs, 0, &nf);
    unsigned nfav = deque_size(favs), n = deque_size(songs), *t = rates(0), kept = 0;
    unsigned *keys = calloc(nfav + RATE_SLOTS + 1, sizeof *keys);
    for (unsigned i = 0; keys && i < nfav; i++) keys[i] = listen_key(deque_at(favs, i)) | 7;
    for (int i = 0; keys && t && i < RATE_SLOTS; i++)
        if (t[i]) keys[nfav + kept++] = t[i];
    if (keys)
        qsort(keys, nfav, sizeof *keys, key_cmp), qsort(keys + nfav, kept, sizeof *keys, key_cmp);
    for (unsigned i = 0; keys && i < n; i++) {
        unsigned key = listen_key(deque_at(songs, i)) | 7, *rated = keys + nfav,
                 j = key_at(rated, kept, key & ~7u); /* its kept word, if there is one */
        h[i] = has_key(keys, nfav, key)            ? 5
               : j < kept && (rated[j] | 7) == key ? (unsigned char)(rated[j] & 7)
                                                   : 0;
    }
    free(keys);
    deque_destroy(favs);
}

/* coverflow.c's artist Favourites card: songs' My Fav ones, in songs' order, as a new list; 0 for
 * none. */
void *favourites_of(void *songs) {
    unsigned n = deque_size(songs);
    unsigned char *h = calloc(n + 1, 1);
    void *out = 0;
    if (h) rate_all(songs, h);
    for (unsigned i = 0; h && i < n; i++)
        if (h[i] == 5) {
            if (!out) out = song_list();
            _deque_push_back(out, deque_at(songs, i));
        }
    free(h);
    return out;
}

/* Top Rated (4-5 hearts), Loved (5), All Rated (1-5) and Disliked (1): most hearts first, then
 * the library's title order, each row's hearts under its title. */
static const char *const rt_names[] = { N_("Top Rated"), N_("Loved"), N_("All Rated"),
                                        N_("Disliked") };
#define RT_ALBUMS 2  /* the Ratings menu's Albums row, after Loved */
#define RT_ARTISTS 3 /* and its Artists row, after Albums */
#define RT_ROWS 6
/* The Ratings menu's row's song list, rt_names' index; the Albums and Artists rows aside. */
static int rt_list_of(int row) { return row - (row > RT_ALBUMS) - (row > RT_ARTISTS); }
/* List k's songs, each one's hearts in *of (calloc'd, the caller's to free). */
static void *rated_songs(int k, unsigned char **of) {
    static const unsigned char lo[] = { 4, 5, 1, 1 }, hi[] = { 5, 5, 5, 1 };
    int n;
    /* ponytail: each open still reads the whole library (getAllMusic(0)), now most of its time; the
     * tables hold only hashes, so reading only the rated songs needs a pass keying the library's
     * rows as listen_key does, as Most Played's counted_query does (library_lists.c). */
    void *songs = staged(all_songs, 0, &n), *list = _create_deque("stSongInfo");
    unsigned size = deque_size(songs);
    unsigned char *h = calloc(size + 1, 1);
    *of = calloc(size + 1, 1);
    deque_init(list);
    if (h && *of) {
        rate_all(songs, h);
        for (int v = hi[k]; v >= lo[k]; v--)
            for (unsigned i = 0; i < size; i++)
                if (h[i] == v)
                    (*of)[deque_size(list)] = (unsigned char)v,
                    _deque_push_back(list, deque_at(songs, i));
    }
    deque_destroy(songs);
    free(h);
    return list;
}
static int rated_open(void *ctx, event_t *event) {
    int k = rt_list_of((int)(long)ctx);
    if (st.rt_page || !(st.rt_page = page_open("rated_page", rt_closed, page_keyup))) return 0;
    unsigned char *of;
    void *list = st.rt_list = rated_songs(k, &of);
    int count = (int)deque_size(list);
    widget_t *view = long_list(st.rt_page, tr(rt_names[k]), count ? count : 1, 64);
    char name[512], detail[300], hs[16];
    for (int i = 0; i < count; i++) {
        void *t = deque_at(list, (unsigned)i);
        const char *artist = P(t, REC_ARTIST);
        tk_snprintf(detail, sizeof detail, artist && *artist ? "%s · %s" : "%s%s",
                    /* NOLINTNEXTLINE(clang-analyzer-core.NullDereference): rows only with of */
                    hearts_text(hs, of[i]), artist && *artist ? artist : "");
        page_row_detail(view, i, track_name(name, sizeof name, t), detail, rt_play);
    }
    if (!count)
        page_row_detail(view, 0, tr("No songs yet"), tr("Hold the heart on Now Playing to rate"),
                        0);
    free(of);
    return 0;
}

/* ringnav_keylong: Play/Pause held on one of the Ratings menu's song lists (Albums and Artists
 * aside), the row a centre press would open (qm_hold's), plays its songs shuffled, as Shuffle Songs
 * does the library's, out of the hold's dispatch as Up Next's hold; 1 when taken. A hold on a
 * list's own song is that song's queue menu. */
static int rt_shuffle(const void *unused) {
    unsigned char *of;
    if (!ra.rt_menu) return 0; /* the menu closed */
    void *list = rated_songs(ra.rt_held, &of);
    free(of);
    if (!shuffle_play(list)) toast(tr("No songs yet"));
    deque_destroy(list);
    return 0;
}
int rated_hold(widget_t *top) {
    widget_t *wm = window_manager(), *w = (void *)0;
    if (top && top == ra.rt_menu && usable() && !window_manager_is_animating(wm) && !pointer_down())
        w = surface_under(top, (void *)0, (void *)0, 0);
    int cur = w && load(&g_menu, w, 1) ? reconcile(&g_menu, !moving(&g_menu)) : -1;
    int row = cur >= 0 ? g_menu.id[cur] : -1;
    if (row < 0 || row >= RT_ROWS || row == RT_ALBUMS || row == RT_ARTISTS ||
        !timer_add(rt_shuffle, (void *)0, 0))
        return 0;
    ra.rt_held = rt_list_of(row);
    return 1;
}

/* Albums: the rated albums as Coverflow (coverflow_rated), by most hearts unless sorted. */
extern int coverflow_rated(void);
int rated_albums(void *ctx, event_t *event) {
    if (!coverflow_rated()) toast(tr("No rated albums yet"));
    return 0;
}

/* Artists: the Artists list's names (artist_type, music only) with hearts, each after its hearts'
 * digit, most hearts first, then by name; a row opens that artist's page, as Artist info does. A
 * name finds its word in the table's rated ones, sorted (ctx: their count, then the words), as
 * rate_all finds a song's. */
static int ar_row(void *ctx, int n, char **v, char **c) {
    unsigned *rated = (unsigned *)ctx + 1, kept = *(unsigned *)ctx, key, j, at = ra.ar_n;
    if (n != 1 || !v[0] || !(key = artist_id(v[0]))) return 0;
    j = key_at(rated, kept, key & ~7u);
    int h = j < kept && (rated[j] | 7) == (key | 7) ? (int)(rated[j] & 7) : 0;
    if (!h || h > 5) return 0;
    if (!(at & 63)) {
        char **names = realloc(ra.ar_names, (at + 64) * sizeof *names);
        if (!names) return 1;
        ra.ar_names = names;
    }
    unsigned size = strlen(v[0]) + 2;
    if (!(ra.ar_names[at] = calloc(size, 1))) return 1;
    tk_snprintf(ra.ar_names[at], size, "%d%s", h, v[0]);
    ra.ar_n++;
    return 0;
}
static int ar_cmp(const void *a, const void *b) {
    const char *x = *(char *const *)a, *y = *(char *const *)b;
    return *y - *x ? *y - *x : strcasecmp(x + 1, y + 1);
}
static int ar_closed(void *ctx, event_t *event) {
    for (unsigned i = 0; i < ra.ar_n; i++) free(ra.ar_names[i]);
    free(ra.ar_names);
    ra.ar_names = 0, ra.ar_n = 0, ra.ar_page = 0;
    return 0;
}
static int ar_open(void *ctx, event_t *event) {
    unsigned i = (unsigned)(long)ctx;
    int r[REC_CUE_END / 4 + 1] = { 0 };
    /* one artist page at a time: a second's close frees the first's record (MORE_ARTIST_CLOSE) */
    if (i >= ra.ar_n || navigator_window_is_exist("artistinfo_page")) return 0;
    P(r, REC_ARTIST) = P(r, REC_ALBUM_ARTIST) = ra.ar_names[i] + 1;
    artist_page(0xf004, r); /* as the Artists list's row */
    return 0;
}
/* The Artists list's names under Artist and under Album Artist, ASCII case aside as artist_id. */
#define AR_SQL(name)                                                                               \
    "select " name " a from songtable where " MUSIC_WHERE " and ifnull(" name ",'')<>'' "          \
    "group by a collate nocase"
int rated_artists(void *ctx, event_t *event) {
    static const char *const by[2] = { AR_SQL("songer"), AR_SQL(ALBUM_ARTIST_OR_ARTIST) };
    unsigned *t = rates(RATE_ARTISTS), *words = calloc(RATE_SLOTS + 1, sizeof *words);
    if (ra.ar_page || !words) {
        free(words);
        return 0;
    }
    for (int i = 0; t && i < RATE_SLOTS; i++)
        if (t[i]) words[1 + words[0]++] = t[i];
    qsort(words + 1, words[0], sizeof *words, key_cmp);
    int read = words[0] && era_sql(by[I(artist_type, 0) == 1], ar_row, words);
    free(words);
    if (!read || !ra.ar_n) {
        ar_closed(0, 0);
        toast(tr("No rated artists yet"));
        return 0;
    }
    qsort(ra.ar_names, ra.ar_n, sizeof *ra.ar_names, ar_cmp);
    if (!(ra.ar_page = page_open("rated_page", ar_closed, page_keyup))) {
        ar_closed(0, 0);
        return 0;
    }
    widget_t *view = long_list(ra.ar_page, tr("Artists"), (int)ra.ar_n, 64);
    char hs[16];
    for (unsigned i = 0; i < ra.ar_n; i++)
        page_row_detail(view, (int)i, ra.ar_names[i] + 1, hearts_text(hs, ra.ar_names[i][0] - '0'),
                        ar_open);
    return 0;
}

/* The songs' best first, then the albums and artists, then the songs' lists to tidy. */
int ratings_menu(void *ctx, event_t *event) {
    if (ra.rt_menu || !(ra.rt_menu = page_open("ratings_page", rt_menu_closed, page_keyup)))
        return 0;
    widget_t *view = page_list(ra.rt_menu, ra.rt_menu, 0, tr("Ratings"), RT_ROWS, 48);
    for (int i = 0; i < RT_ROWS; i++)
        page_row_into(view, i,
                      i == RT_ALBUMS    ? tr("Albums")
                      : i == RT_ARTISTS ? tr("Artists")
                                        : tr(rt_names[rt_list_of(i)]),
                      i == RT_ALBUMS    ? rated_albums
                      : i == RT_ARTISTS ? rated_artists
                                        : rated_open);
    return 0;
}

/* The card's copy of the ratings (docs/internals.md#ratings): the tables hold only hashes, so a
 * pass reads the paths and tags back from the library, a page of rows each quiet poll on this
 * thread (stock's shared connection waits only 500 ms for a reader, so a worker's longer read lock
 * could still make stock's own My Fav writes fail), and writes the card once at the end, only if
 * the file would change; the longest copy so far is kept as .1, the one way back from a lost table.
 * A copy this Q2 didn't leave (RC_MINE) is read first and adds, or wins (rc_lines).
 * A rating whose song, album or artist has left the library is written by key (rc_key). */
/* Four words, zeros with none: the hash and length of the copy this Q2 last left on the card, or
 * took in from it (rc_unfav); the hash of the last copy it read to its end that wasn't that one;
 * and 1 when the first two are a copy of its own that ends with RC_MARK. */
#define RC_MINE "/mnt/data/ringnav-ratings-card"
#define RC_HEADER                                                                                  \
    "#song\thearts\tpath\tcue_start\n#album\thearts\tname\talbum_artist\tfolder\n"                 \
    "#artist\thearts\tname\n"
/* A copy's last line when it names every rating its Q2 has, then the hash of the last copy that
 * Q2 read to its end (8 hex digits, RC_MINE's third word), so it can win on the Q2 that left that
 * one: a copy cut short lacks it. A rating it can't name (its song, album or artist not in the
 * library, or a name with a tab or a line break) is a key line: its table and key (8 hex digits),
 * which firmware before it passes over as a kind it doesn't know. */
#define RC_MARK "#end"
#define RC_FAVS 65000 /* the card's 5 lines noted at most: the library's songs */
#define RC_PAGE 64
#define RC_WAIT_MS 5000    /* after a change, so a run of them writes once; between checks */
#define RC_TRIES 3         /* passes RC_WAIT_MS apart on a card that takes no copy, */
#define RC_RETRY_MS 600000 /* then this far apart until a change, scan, mount or success */
#define RC_LINE 3200       /* the fields' limits below, and room */
#define RC_GROW 0x10000
#define RC_QUIET_MS 1000 /* no pages this soon after input: a long walk stays off the wheel */
#define RC_READ 16       /* the card's lines that name something, read a poll, or up to a listing */
#define RC_MAX 0x800000  /* a copy's bytes read at most */
#define RC_BRAKE 10      /* My Fav's rows from which a copy keeping under half of them only adds */
typedef struct {
    unsigned *words, *bits, n; /* the ratings still to find, their hearts in the low bits */
} rc_table;
/* rc.table, the pass's step: My Fav's keys, the card's lines (twice for a copy that wins), My Fav's
 * rows that copy lacks taken out; then this Q2's copy, from My Fav's rows and songtable's. */
enum { RC_UNFAV = -3, RC_KEYS, RC_CARD, RC_MYFAV, RC_SONGS };
static struct {
    void *db;
    rc_table rated[3]; /* songs, albums, artists */
    unsigned len, cap, at;
    char *out;
    int table, last, rows, oom;
    unsigned gen;
    unsigned *fav;      /* My Fav's listen_keys | 7, sorted, while the card's lines are read */
    unsigned favs, pos; /* and the read's place in the card's file */
    unsigned mine[4], file[2]; /* RC_MINE's words, and the card file's hash and length (rc_read) */
    int dirty, behind, skip;   /* tables changed, unsaved; a favourite's add failed; a long line */
    unsigned *got[4], gots[4]; /* the card's lines as words (rc_note) */
    int mark, over, apply; /* the last line read wins (rc_lines); got over its bound; reads done */
    int changed;           /* a rating given, or My Fav changed, since the pass began */
    int pending;           /* rc.mine names an installed copy still to sync or record */
    unsigned read_hash;    /* bytes consumed by this pass of rc_lines */
} rc __attribute__((section(".scratch")));
static int rc_due __attribute__((section(".scratch")));
static int rc_tries __attribute__((section(".scratch"))); /* passes since one ended well */

void ratings_copy_due(void) {
    rc_due = rc.changed = 1;
    rc_tries = 0;
    rc.at = time_now_ms();
}

/* Most library rows have no rating. A table's optional 4 KB bitmap rules out misses.
 * Keys can share a bit, so leave it set after a hit and check the full key on a maybe. */
#define RC_BITS (1u << 15)
static unsigned rc_bit(unsigned key) { return (key >> 3) & (RC_BITS - 1); }

/* Take key's hearts once. Swap with the last word as before, so the unmatched keys at
 * the end of the card copy keep their order (and an unchanged copy keeps its hash). */
static int rc_take(int k, unsigned key) {
    rc_table *t = &rc.rated[k];
    unsigned bit = rc_bit(key);
    if (t->bits && !(t->bits[bit / 32] & (1u << (bit % 32)))) return 0;
    for (unsigned i = 0; i < t->n; i++)
        if ((t->words[i] ^ key) < 8) {
            int hearts = (int)(t->words[i] & 7);
            t->words[i] = t->words[--t->n];
            return hearts;
        }
    return 0;
}

/* A line's start, its kind and hearts written, with room for RC_LINE more; 0 when there's no
 * memory. */
static char *rc_line(const char *kind, int hearts) {
    if (rc.cap - rc.len < RC_LINE) {
        char *out = realloc(rc.out, rc.cap + RC_GROW);
        if (!out) {
            rc_due = rc.oom = 1; /* retry the whole export, including any unmatched keys */
            return (char *)0;
        }
        rc.out = out, rc.cap += RC_GROW;
    }
    char *o = rc.out + rc.len;
    return o + tk_snprintf(o, 16, "%s\t%d\t", kind, hearts);
}
static void rc_song(const char *path, int hearts, int cue) {
    char *o = rc_line("song", hearts);
    if (!o) return;
    o = scrobble_tag(o, o + 1100, path);
    if (cue) o += tk_snprintf(o, 16, "%d", cue);
    *o++ = '\n';
    rc.len = (unsigned)(o - rc.out);
}
static void rc_album(const char *name, const char *artist, const char *path, int hearts) {
    char *o = rc_line("album", hearts);
    if (!o) return;
    o = scrobble_tag(o, o + 600, name);
    o = scrobble_tag(o, o + 300, artist);
    unsigned dir = name && *name && artist && *artist ? 0 : path ? album_dir(path, 1) : 0;
    o = scrobble_tag(o, o + (dir < 1100 ? dir : 1100) + 1, path);
    o[-1] = '\n';
    rc.len = (unsigned)(o - rc.out);
}
/* A rating named by its table k and key alone: "key\t<hearts>\t<k>\t<8 hex digits>". */
static void rc_key(int k, unsigned key, int hearts) {
    char *o = rc_line("key", hearts);
    if (o)
        rc.len = (unsigned)(o - rc.out) + (unsigned)tk_snprintf(o, 16, "%d\t%08x\n", k, key & ~7u);
}
/* Whether s reads back as written: scrobble_tag writes a tab or a line break as a space. */
static int rc_plain(const char *s) {
    for (; s && *s; s++)
        if (*s == '\t' || *s == '\r' || *s == '\n') return 0;
    return 1;
}
/* An artist rated under name, a song's artist or album artist (either Artists setting's), once. */
static void rc_artist(const char *name) {
    unsigned key = rc.rated[RATE_ARTISTS].n ? artist_id(name) : 0;
    int hearts = key ? rc_take(RATE_ARTISTS, key) : 0;
    if (hearts && !rc_plain(name)) return rc_key(RATE_ARTISTS, key, hearts);
    char *o = hearts ? rc_line("artist", hearts) : (char *)0;
    if (!o) return;
    o = scrobble_tag(o, o + 600, name);
    o[-1] = '\n';
    rc.len = (unsigned)(o - rc.out);
}

/* My Fav and the card's lines grow a block at a time. */
static int rc_append(unsigned **words, unsigned *n, unsigned word) {
    if (!(*n & 1023)) {
        unsigned *more = realloc(*words, (*n + 1024) * sizeof *more);
        if (!more) return 0;
        *words = more;
    }
    (*words)[(*n)++] = word;
    return 1;
}

static int rc_row(void *ctx, int n, char **v, char **c) {
    rc.last = library_number(v[0]), rc.rows++;
    if (!v[1]) return 0;
    int cue = library_number(v[2]), hearts;
    if (rc.table == RC_KEYS) /* My Fav's keys, for the card's lines */
        return !rc_append(&rc.fav, &rc.favs, listen_path(v[1], cue) | 7);
    if (rc.table == RC_MYFAV) { /* My Fav's: 5, whatever is kept for it */
        rc_take(RATE_SONGS, listen_path(v[1], cue));
        rc_song(v[1], 5, cue);
        return rc.oom;
    }
    unsigned key;
    if (rc.rated[RATE_SONGS].n && (hearts = rc_take(RATE_SONGS, key = listen_path(v[1], cue))))
        rc_plain(v[1]) ? rc_song(v[1], hearts, cue) : rc_key(RATE_SONGS, key, hearts);
    if (rc.rated[RATE_ALBUMS].n) {
        int rec[REC_CUE_END / 4 + 1] = { 0 };
        P(rec, REC_PATH) = v[1], P(rec, REC_ALBUM) = v[3], P(rec, REC_ALBUM_ARTIST) = v[4];
        if ((hearts = rc_take(RATE_ALBUMS, key = album_id(rec))))
            rc_plain(v[1]) && rc_plain(v[3]) && rc_plain(v[4]) ? rc_album(v[3], v[4], v[1], hearts)
                                                               : rc_key(RATE_ALBUMS, key, hearts);
    }
    rc_artist(v[5]), rc_artist(v[4]);
    return rc.oom;
}

/* The tables the card's lines changed, written once: 1 when none is left to save. */
static int rc_saved(void) {
    for (int k = 0; k < 3; k++)
        if (rc.dirty >> k & 1 && rate_io(k)) rc.dirty &= ~(1 << k);
    return !rc.dirty;
}

static void rc_end(void) {
    if (rc.db) sqlite3_close(rc.db);
    for (int k = 0; k < 3; k++) {
        free(rc.rated[k].words), free(rc.rated[k].bits);
        rc.rated[k] = (rc_table){ 0 };
    }
    free(rc.out), free(rc.fav);
    rc.db = 0, rc.out = 0, rc.fav = 0;
    for (int k = 0; k < 4; k++) free(rc.got[k]), rc.got[k] = 0, rc.gots[k] = 0;
    rc.len = rc.cap = rc.oom = rc.favs = 0;
    rc_saved();
}

/* path's lines, 0 with no file, -1 on a read error. Only a successful read (up to RC_MAX bytes)
 * gives the hash and length in rc.file and, if asked, whether this is the same copy. */
static int rc_read(const char *path, int *same) {
    void *f = fopen(path, "rb");
    char b[1024];
    unsigned n, at = 0, h = FNV_SEED;
    int lines = 0, eq = f != 0;
    if (!f && *__errno_location() != 2) return -1; /* ENOENT alone means no copy */
    while (f && at < RC_MAX && (n = fread(b, 1, sizeof b, f)) > 0) {
        eq = eq && at + n <= rc.len && !memcmp(b, rc.out + at, n);
        h = hash_bytes(h, (const unsigned char *)b, n);
        at += n;
        for (unsigned i = 0; i < n; i++) lines += b[i] == '\n';
    }
    if (f) {
        int bad = ferror(f);
        if (fclose(f) || bad) return -1;
    }
    rc.file[0] = h, rc.file[1] = at;
    if (same) *same = eq && at == rc.len;
    return lines;
}

/* A pass spans many polls. Check before removing favourites, committing tables
 * and replacing the card's copy. ponytail: only the first RC_MAX bytes count.
 * Matching pairs and writes after a check go unseen without excluding writers. */
static int rc_recheck(const char *path, int *same) {
    unsigned before[2] = { rc.file[0], rc.file[1] };
    int lines = rc_read(path, same);
    if (lines >= 0 && !memcmp(before, rc.file, sizeof before)) return lines;
    rc_due = 1;
    return -1;
}

/* Record an installed copy only after FAT has synced its final name. */
static int rc_record(const char *file) {
    return sync_file(file) && blob_io(RC_MINE, RC_MINE ".tmp", rc.mine, sizeof rc.mine, 1);
}

/* The card's copy replaced, unless it is this one already. Once the new one is safely written, a
 * copy with more lines goes to .1, unless .1 has more still: a rating given and cleared after a
 * lost table must not take the way back. The copy on the card then is this Q2's (RC_MINE), whole
 * when it ends with RC_MARK. */
static void rc_write(void) {
    const card_files *paths = card_ratings();
    int same, lines = rc_recheck(paths->file, &same), now = 0, backup = 0;
    if (lines < 0) return;
    if (!same) {
        for (unsigned i = 0; i < rc.len; i++) now += rc.out[i] == '\n';
        /* A power cut can strand the only backup across the two directories. Don't rotate
         * a second one into existence before a mount can reunite the pair. */
        if (lines > now && card_absent(paths->backup) &&
            (!access(SD_DATA "/ratings.tsv.1", 0) || !access(SD_ROOT "/.ratings.tsv.1", 0))) {
            rc_due = 1;
            return;
        }
        int saved = lines > now ? rc_read(paths->backup, 0) : 0;
        if (saved < 0) {
            rc_due = 1;
            return;
        }
        backup = lines > now && lines >= saved;
        /* A refused restore can leave just .1, even across a restart. Retry its sync too. */
        int stranded = !lines && card_absent(paths->file) && !card_absent(paths->backup);
        data_parent(paths);
        if (!blob_io(paths->tmp, paths->tmp, rc.out, rc.len, 1) ||
            (backup && rename(paths->file, paths->backup)))
            goto failed;
        /* FAT can dirty the old copy's entry again when it takes its backup name. */
        if (((backup || stranded) && !sync_file(paths->backup)) ||
            rename(paths->tmp, paths->file)) {
            /* Restore only the copy just moved. If that fails too, it stays in .1. */
            if (backup) rename(paths->backup, paths->file);
            goto failed;
        }
    }
    unsigned mine[4] = { hash_bytes(FNV_SEED, (const unsigned char *)rc.out, rc.len), rc.len,
                         rc.mine[2], 1 };
    if (!same || memcmp(mine, rc.mine, sizeof mine)) {
        memcpy(rc.mine, mine, sizeof mine);
        if (!rc_record(paths->file)) {
            /* If this copy stays installed, never read it back over a later local edit. */
            rc.pending = !backup || rename(paths->backup, paths->file);
            goto failed;
        }
    }
    rc_tries = 0;
    return;
failed:
    unlink(paths->tmp);
    rc_due = 1;
}

/* Snapshot just the valid ratings, in slot order. Empty tables need no copy or bitmap. */
static int rc_rated(int k) {
    unsigned *words = rates(k), n = 0, max = 4u + (k != RATE_SONGS);
    if (!words) return 0;
    for (unsigned i = 0; i < RATE_SLOTS; i++)
        if ((words[i] & 7) && (words[i] & 7) <= max) ++n;
    if (!n) return 1;
    rc_table *t = &rc.rated[k];
    if (!(t->words = calloc(n, sizeof *t->words))) return 0;
    t->bits = calloc(RC_BITS / 32, sizeof *t->bits);
    for (unsigned i = 0; i < RATE_SLOTS; i++) {
        unsigned h = words[i] & 7, bit = rc_bit(words[i]);
        if (!h || h > max) continue;
        t->words[t->n++] = words[i];
        if (t->bits) t->bits[bit / 32] |= 1u << (bit % 32);
        if (t->n == n) break; /* The remaining slots are empty or invalid. */
    }
    return 1;
}

/* This Q2's copy begun: the rated to find, the header and the Unknown Album card. */
static void rc_begin(void) {
    int unknown[REC_CUE_END / 4 + 1] = { 0 }, hearts;
    rc.table = RC_MYFAV, rc.last = 0;
    rc.out = calloc(rc.cap = RC_GROW, 1);
    if (!rc.out || !rc_rated(RATE_SONGS) || !rc_rated(RATE_ALBUMS) || !rc_rated(RATE_ARTISTS)) {
        rc_due = 1;
        rc_end();
        return;
    }
    rc.len = (unsigned)tk_snprintf(rc.out, RC_LINE, RC_HEADER);
    I(unknown, REC_ID) = -1; /* the Unknown Album card, which no row is */
    if ((hearts = rc_take(RATE_ALBUMS, album_id(unknown))))
        rc_album("Unknown Album", "", (const char *)0, hearts);
}

/* A copy on the card that isn't the one this Q2 last left (another Q2's, a computer's, or one from
 * before this Q2 kept RC_MINE) is read before this Q2's replaces it; else this Q2's begins.
 * ponytail: a heart cleared on one Q2 comes back from another that still has it when the copy
 * only adds; .1 is never read; the first pass after the update reads this Q2's own copy once; a
 * line that meets a full table isn't kept, and a hand-made file can fill one (a song's 1-4 is kept
 * for any path). */
static void rc_start(void) {
    rc.last = rc.behind = rc.skip = rc.mark = rc.over = rc.apply = rc.changed = 0, rc.pos = 0;
    if (lib_db_open(&rc.db, "PRAGMA cache_size=64")) {
        rc_end();
        return;
    }
    const char *file = card_ratings()->file;
    if (rc_read(file, 0) < 0) goto retry;
    if (rc.pending && memcmp(rc.file, rc.mine, sizeof rc.file)) rc.pending = 0;
    /* Without this record an older copy can bring back hearts cleared since. */
    if (rc.pending) {
        if (!rc_record(file)) goto retry;
        rc.pending = 0;
    } else if (!blob_load(RC_MINE, rc.mine, sizeof rc.mine, &ra.mine_fails))
        goto retry;
    ra.mine_fails = 0;
    if (rc.file[1] && memcmp(rc.file, rc.mine, sizeof rc.file))
        rc.table = RC_KEYS; /* My Fav's keys first, then the card's lines */
    else
        rc_begin();
    return;
retry:
    rc_due = 1;
    rc_end();
}

/* hearts kept for key in table k, in memory: the read saves each table changed once (rc_saved).
 * None when the table is full. */
static int rc_rate(int k, unsigned key, int hearts) {
    int i = rate_slot(k, key, 1);
    if (i < 0) return 1;
    unsigned *t = rates(k);
    key &= ~7u;
    /* A new slot must be visible to the very next line. An existing slot's key stays put. */
    rate_ix_t *v = ra.ix[k];
    if (!t[i] && v) {
        unsigned n = ra.ixn[k];
        if (n && n % RATE_BLOCK == 0) {
            v = realloc(ra.ix[k], (n + RATE_BLOCK) * sizeof *v);
            if (!v) free(ra.ix[k]); /* rebuild or scan next time */
            ra.ix[k] = v;
        }
        if (v) {
            unsigned at = rate_lower(v, n, key);
            memmove(v + at + 1, v + at, (n - at) * sizeof *v);
            v[at] = (rate_ix_t){ key, (unsigned)i };
            ++ra.ixn[k];
        }
    }
    t[i] = key | (unsigned)hearts;
    rc.dirty |= 1 << k;
    return 1;
}

/* A line's word kept in list k while this Q2's last copy was whole (RC_MINE), for a read that wins
 * (rc_unfav): the songs' 1-4, the albums', the artists', My Fav's 5s (key | 7). A list past its
 * bound (a table's slots, RC_FAVS) or no memory leaves the read only adding. */
static void rc_note(int k, unsigned word) {
    if (rc.over || !rc.mine[3]) return;
    if (rc.gots[k] >= (k == 3 ? RC_FAVS : RATE_SLOTS) || !rc_append(&rc.got[k], &rc.gots[k], word))
        rc.over = 1;
}

/* s's length with each ' doubled, as stock's quoted copies (toolsReplceQuote) take it. */
static unsigned rc_quoted(const char *s) {
    unsigned n = 0;
    for (; *s; s++) n += 1 + (*s == '\'');
    return n;
}

/* A favourite from the card's copy into My Fav: the song with its path and CUE start in its
 * folder's listing (toolsLoadDirectory, as Folder view lists it: a CUE track with the sheet's
 * title, tags and end), added as Folder view's batch Add does (pl_add_one class 1 into 0xf00a, a
 * selection of its own: a file's tags read into the fields left NULL, then checkFavExist and
 * addMyFav). An add that leaves no My Fav row (its table locked, no memory) leaves the read
 * unfinished (rc.behind). Passed over: a path off the card, a file not on it (no listing: stock's
 * leaks its sheet-name list on a folder it can't open), one with no such song in its folder, and a
 * path or name stock's quoted copies (0x41a bytes, the name 0x218) would overrun. 2 once the folder
 * is listed, which ends the page (a listing a poll), 3 when the song is then in My Fav.
 * ponytail: a listing per favourite, so a folder of thousands of files takes a while, a sheet in
 * UTF-16 or GB18030 runs the parser's iconv shell, and a 5 line repeated is listed each time; the
 * listing swaps tools_pdeq_directory (staged) under stock's touch multi-select threads (the Grid's
 * add, 0x4b48c0; the album page's Delete and Add to My Fav, 0x4aa878, 0x4aa8ec), if one runs. */
static int rc_fav(char *path, int cue) {
    if (!card_path(path) || rc_quoted(path) >= 0x400 || access(path, 0)) return 1;
    char *slash = strrchr(path, '/');
    int n;
    *slash = 0;
    void *t = staged(directory, path, &n), *r = 0;
    *slash = '/';
    for (unsigned i = 0, size = deque_size(t); !r && i < size; i++) {
        void *x = deque_at(t, i);
        const char *name = P(x, REC_NAME), *p = P(x, REC_PATH);
        if (I(x, REC_TYPE) == 8 && name && p && !strcmp(p, path) && I(x, REC_CUE_START) == cue &&
            rc_quoted(name) < 0x218)
            r = x;
    }
    int in = r && pl_add_one(1, r, 0xf00a, 0) && checkFavExist(r);
    rc.behind |= n < 0 || (r && !in); /* a folder that didn't open says nothing of the song */
    deque_destroy(t);
    return 2 + in;
}

/* One line of the card's copy (s, len bytes, no NUL in them): its hearts given to the song, album
 * or artist if this Q2 has none for it, as the writer keys them (rc_row, rc_album, rc_artist); a
 * song in My Fav here has 5. Each is noted (rc_note) for a read that wins. On the read again of
 * one that wins (rc.apply), only a 5 for a song with 1-4 here: it joins My Fav, and the 1-4 is
 * noted to stay if it can't. 0 for a line passed over: no known kind, its fields not the kind's,
 * hearts other than one digit 1 to 5, a CUE start not digits, a field over 1100 bytes. 2 or 3 for
 * a folder listing (rc_fav), else 1. */
static int rc_given(char *s, unsigned len) {
    char *v[6], dir[1104];
    int rec[REC_CUE_END / 4 + 1] = { 0 }, hearts;
    int song = !strncmp(s, "song\t", 5), album = !strncmp(s, "album\t", 6),
        keyed = !strncmp(s, "key\t", 4);
    unsigned n = 0, key, fields = song || keyed ? 4 : album ? 5 : 3;
    if (len && s[len - 1] == '\r') s[len - 1] = 0; /* a computer's line end */
    for (char *t = s; t && n < 6; n++)
        if ((t = strstr(v[n] = t, "\t"))) *t++ = 0;
    if (n != fields || (!song && !album && !keyed && strcmp(s, "artist")) ||
        (hearts = v[1][0] - '0') < 1 || hearts > 5 || v[1][1])
        return 0;
    for (unsigned i = 2; i < n; i++)
        if (strlen(v[i]) > 1100) return 0;
    if (song) {
        const char *c = v[3];
        while (*c >= '0' && *c <= '9') c++;
        if (*c || c - v[3] > 9) return 0;
        P(rec, REC_PATH) = v[2], I(rec, REC_CUE_START) = atoi(v[3]);
        key = listen_key(rec) & ~7u;
        int kept = rate_kept(RATE_SONGS, key), fav = has_key(rc.fav, rc.favs, key | 7);
        if (rc.apply) {
            if (hearts < 5 || fav || !kept) return 0;
            int r = rc_fav(v[2], I(rec, REC_CUE_START));
            if (r < 3) rc_note(0, key | (unsigned)kept);
            return r;
        }
        rc_note(hearts < 5 ? 0 : 3, key | (unsigned)(hearts < 5 ? hearts : 7));
        if (fav || kept) return 1;
        return hearts == 5 ? rc_fav(v[2], I(rec, REC_CUE_START)) : rc_rate(0, key, hearts);
    }
    if (rc.apply) return 0;
    if (keyed) { /* a table 0 to 2, 1-4 hearts for a song's, and 8 hex digits */
        int k = v[2][0] - '0', d = 0;
        key = 0;
        for (unsigned i = 0; i < 8 && d >= 0; i++) key = key << 4 | (unsigned)(d = hex(v[3][i]));
        if (v[2][1] || k < RATE_SONGS || k > RATE_ARTISTS || (!k && hearts > 4) || d < 0 ||
            v[3][8] || !(key & ~7u))
            return 0;
        rc_note(k, (key & ~7u) | (unsigned)hearts);
        return rate_kept(k, key) ? 1 : rc_rate(k, key, hearts);
    }
    if (album) { /* the folder as a path in it, for album_dir */
        tk_snprintf(dir, sizeof dir, "%s/", v[4]);
        P(rec, REC_ALBUM) = v[2], P(rec, REC_ALBUM_ARTIST) = v[3], P(rec, REC_PATH) = dir;
        if (!strcmp(v[2], "Unknown Album") && !*v[3] && !*v[4]) I(rec, REC_ID) = -1;
    }
    int k = album ? RATE_ALBUMS : RATE_ARTISTS;
    if (!(key = album ? album_id(rec) : artist_id(v[2]))) return 1;
    rc_note(k, (key & ~7u) | (unsigned)hearts);
    return rate_kept(k, key) ? 1 : rc_rate(k, key, hearts);
}

/* A read that only added: its tables saved, then this Q2's copy begins, naming the copy read. */
static void rc_added(void) {
    free(rc.fav), rc.fav = 0, rc.favs = 0;
    if (!rc_saved() || rc.behind) {
        rc_end();
        return;
    }
    rc.mine[2] = rc.file[0]; /* read to its end: this Q2's next copy says so */
    rc_begin();
}

/* A page of the card's copy from rc.pos, read through a file opened for it alone: its lines in
 * turn, RC_READ of them that name something or up to a folder listing. At its end the tables
 * changed are saved, then this Q2's copy begins, its mark naming this one; a copy that wins goes on
 * to rc_unfav instead, its tables saved there. A read not finished (no card, a read error, a table
 * not saved, a favourite's add failed) ends the pass unwritten, for the next one, having removed
 * nothing.
 * A copy wins, this Q2's ratings becoming its lines, only when its last line is RC_MARK with the
 * hash of the copy this Q2 last left, and that one was whole (RC_MINE's fourth word): its writer
 * read every rating this Q2 had named before it wrote. So the first copy from another Q2, one from
 * a Q2 that never read this Q2's, this Q2's own from another card, a backup or a write cut before
 * RC_MINE was kept, an older firmware's and one cut short all only add.
 * ponytail: a third Q2 in the round only adds, as does a Q2 with a rating its library can't name
 * (it never leaves a whole copy) or with two cards in turn; a rating given here after this Q2's
 * last copy and before the other Q2 read it is the copy's after a win. */
static void rc_lines(void) {
    char b[RC_LINE + 1], mark[16];
    void *f = rc.pos < RC_MAX ? fopen(card_ratings()->file, "rb") : 0;
    int bad = rc.pos < RC_MAX && (!f || fseek(f, (long)rc.pos, 0));
    unsigned n = f && !bad ? (unsigned)fread(b, 1, RC_LINE, f) : 0, at = 0, named = 0;
    bad = bad || (f && ferror(f));
    if (f && fclose(f)) bad = 1;
    if (bad) {
        rc_due = 1;
        rc_end();
        return;
    }
    if (!rc.pos) rc.read_hash = FNV_SEED;
    b[n] = 0;
    tk_snprintf(mark, sizeof mark, RC_MARK " %08x", rc.mine[0]);
    rc.mark &= !n; /* the mark only as the last line */
    while (at < n && named < RC_READ) {
        char *s = b + at;
        unsigned len = 0;
        while (at + len < n && s[len] != '\n') len++;
        int partial = at + len == n && n == RC_LINE;
        if (partial && at) break; /* read this line at the start of the next page */
        /* Hash just the bytes consumed, including a newline, before rc_given splits them. */
        rc.read_hash = hash_bytes(rc.read_hash, (const unsigned char *)s, len + (at + len < n));
        if (partial) {
            rc.skip = 1, at = n; /* a line longer than a page: passed over to its end */
            break;
        }
        s[len] = 0;
        at += len + 1;
        rc.mark = !rc.skip && !strcmp(s, mark);
        int r = rc.skip || strlen(s) != len ? 0 : rc_given(s, len);
        rc.skip = 0, named += r != 0;
        if (r > 1) break;
    }
    rc.pos += at < n ? at : n;
    if (at < n || (n == RC_LINE && rc.pos < RC_MAX)) return;
    /* Both passes must have seen the same rows, even if the footer stayed the same. */
    if (rc.pos < RC_MAX && (rc.pos != rc.file[1] || rc.read_hash != rc.file[0])) {
        rc_due = 1;
        rc_end();
        return;
    }
    /* a copy keeping under half of a long My Fav only adds (RC_BRAKE): a card from a Q2 whose
     * library was lost or rebuilt must not clear this one's; nor does one read while a rating was
     * given here (rc.changed), which this Q2's copy then carries */
    int brake = rc.favs >= RC_BRAKE && rc.gots[3] * 2 < rc.favs;
    if (!rc.behind && !rc.over && !brake && !rc.changed && rc.pos < RC_MAX && rc.mine[3] &&
        rc.mark) {
        rc.table = rc.apply++ ? RC_UNFAV : RC_CARD, rc.pos = 0, rc.last = 0;
        return;
    }
    rc_added();
}

static int rc_exists(void *ctx, int n, char **v, char **c) {
    rc.rows = 1;
    return 0;
}

/* The step after a copy that wins is read: My Fav's rows a page a poll, as stock reads them (its
 * own query on its shared connection, getAllFav's row callback), and the first the copy doesn't
 * give 5 taken out on this thread, as an album's 5 taken off does (deleteMusicFromFav matches its
 * name, path, start and end; no card app is told). Only a row the copy's writer could have added
 * (rc_fav): one whose file isn't on this card (another card's, a file since gone) stays, as the
 * copy can't speak for it. A row still there after, or a look that fails (stock's delete answers 1
 * whatever happened, and checkFavExist 0 when it can't ask), ends the pass unwritten.
 * Then each table becomes the copy's lines, written once; the copy counts as taken in (RC_MINE's
 * first three words its hash and length, and no copy of this Q2's own), so a write of this Q2's
 * that fails doesn't make the next pass take it in again over newer ratings, and a write cut
 * before RC_MINE is kept can't win as another Q2's; and this Q2's copy begins. RC_MINE not kept
 * ends the pass before that copy is written: the card's wins again at the next.
 * ponytail: a row whose name or path stock's quoted copies would overrun stays; a rating given here
 * while a copy that wins is read or this runs is the copy's after it; staged swaps
 * tools_pdeq_directory under stock's touch multi-select threads, as rc_fav's listing does. */
static void rc_unfav(void) {
    char sql[80];
    int n;
    unsigned i = 0, size;
    if (rc.changed) { /* a rating given since the pass began: no more taken out, the read only added
                       */
        rc_added();
        return;
    }
    int first = !rc.last;
    if (first) { /* a page already read may have changed while later pages were read */
        if (rc_recheck(card_ratings()->file, 0) < 0) return rc_end();
        for (int k = 0; k < 4; k++) qsort(rc.got[k], rc.gots[k], sizeof *rc.got[k], key_cmp);
    }
    tk_snprintf(sql, sizeof sql, "select * from myfav where id>%d order by id limit %d", rc.last,
                RC_PAGE);
    void *rows = staged(path_query, sql, &n);
    for (size = deque_size(rows); i < size; i++) {
        void *r = deque_at(rows, i);
        const char *name = P(r, REC_NAME), *path = P(r, REC_PATH);
        rc.last = I(r, REC_ID);
        if (!has_key(rc.got[3], rc.gots[3], listen_key(r) | 7) && name && path &&
            rc_quoted(name) < 0x218 && rc_quoted(path) < 0x400 && card_path(path) &&
            !access(path, 0)) {
            deleteMusicFromFav(r);
            tk_snprintf(sql, sizeof sql, "select 1 from myfav where id=%d", rc.last);
            rc.rows = 0;
            rc.behind = sqlite3_exec(rc.db, sql, rc_exists, 0, 0) || rc.rows;
            break;
        }
    }
    deque_destroy(rows);
    if (n < 0 || rc.behind) {
        rc_end();
        return;
    }
    if (i < size || size == RC_PAGE) return;
    /* Removals can span polls. Don't mark a stale copy as taken in. */
    if (!first && rc_recheck(card_ratings()->file, 0) < 0) return rc_end();
    for (int k = 0; k < 3; k++) {
        unsigned *t = rates(k), *g = rc.got[k], m = 0;
        memset(t, 0, RATE_SLOTS * sizeof *t);
        for (unsigned j = 0; j < rc.gots[k]; j++)
            if (!m || (g[j] ^ t[m - 1]) > 7) t[m++] = g[j]; /* a key once */
        free(ra.ix[k]), ra.ix[k] = 0;
    }
    rc.dirty = 7;
    rc.mine[0] = rc.mine[2] = rc.file[0], rc.mine[1] = rc.file[1], rc.mine[3] = 0;
    if (!rc_saved() || !blob_io(RC_MINE, RC_MINE ".tmp", rc.mine, sizeof rc.mine, 1)) {
        rc_end();
        return;
    }
    free(rc.fav), rc.fav = 0, rc.favs = 0;
    rc_begin();
}

/* A page of the pass, then its end. A failed card replacement leaves the copy due.
 * A scan rewriting the library ends the pass, and library_gen starts another after it. */
static void rc_page(void) {
    char sql[128];
    if (library_scanning()) {
        rc_end();
        return;
    }
    if (time_now_ms() - st.last_input < RC_QUIET_MS) return;
    if (rc.table == RC_CARD || rc.table == RC_UNFAV) {
        rc.table == RC_UNFAV ? rc_unfav() : rc_lines();
        return;
    }
    tk_snprintf(
        sql, sizeof sql,
        "select id,fileurl,time,album,albumsonger,songer from %s where id>%d order by id limit %d",
        rc.table == RC_SONGS ? "songtable" : "myfav", rc.last, RC_PAGE);
    rc.rows = 0;
    if (sqlite3_exec(rc.db, sql, rc_row, 0, 0)) {
        rc_end();
        return;
    }
    int more = rc.rated[RATE_SONGS].n || rc.rated[RATE_ALBUMS].n || rc.rated[RATE_ARTISTS].n;
    if (rc.rows == RC_PAGE && (rc.table != RC_SONGS || more)) return;
    if (rc.table == RC_KEYS) { /* My Fav's keys read: the card's lines, over the tables read in */
        qsort(rc.fav, rc.favs, sizeof *rc.fav, key_cmp);
        rc.table = RC_CARD;
        for (int k = 0; rc.db && k < 3; k++)
            if (!rates_load(k, &ra.rate_fails[k])) rc_end();
        return;
    }
    if (rc.table == RC_MYFAV && more) {
        rc.table = RC_SONGS;
        rc.last = rc.rows = 0;
        /* no songtable before the first scan: My Fav's alone, still worth a copy */
        if (sqlite3_exec(rc.db, "select 1 from sqlite_master where name='songtable'", rc_exists, 0,
                         0)) {
            rc_end();
            return;
        }
        if (rc.rows) return;
    }
    /* the ratings no row named, by their keys: every rating then named, a copy that can win */
    for (int k = 0; k < 3; k++)
        for (unsigned i = 0; i < rc.rated[k].n; i++) {
            unsigned word = rc.rated[k].words[i];
            rc_key(k, word, (int)(word & 7));
            if (rc.oom) return rc_end();
        }
    rc.len += (unsigned)tk_snprintf(rc.out + rc.len, 16, RC_MARK " %08x\n", rc.mine[2]);
    if (!card_mounted())
        rc_due = 1; /* shared over USB meanwhile */
    else
        rc_write();
    rc_end();
}

/* A partial read belongs to the card that just left, including the decision to replace it. */
void ratings_card_away(void) {
    if (rc.db) rc_end();
    rc_due = 1;
    rc_tries = 0;
}

/* Every RC_WAIT_MS: a change, the boot (stock's own My Fav rows change it unseen) or the library
 * rewritten, once the card is there and no scan is running. */
void ratings_copy_poll(void) {
    if (rc.db) {
        rc_page();
        return;
    }
    unsigned now = time_now_ms();
    if (!rc.at) {
        rc_due = 1, rc.at = now | !now;
        return;
    }
    if (now - rc.at < RC_WAIT_MS) return;
    if (rc.gen != library_gen) rc.gen = library_gen, rc_due = 1, rc_tries = 0;
    if (rc_tries == RC_TRIES) {
        if (now - rc.at < RC_RETRY_MS) return;
        --rc_tries; /* keep this retry available if the player isn't idle yet */
    }
    rc.at = now;
    if (!rc_due || library_scanning() || !card_mounted() || now - st.last_input < RC_QUIET_MS)
        return;
    rc_due = 0;
    ++rc_tries;
    rc_start();
}
