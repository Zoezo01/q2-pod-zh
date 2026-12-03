/* Ratings: a song's, album's or artist's hearts, Now Playing's heart and its picker, the Library's
 * Ratings lists, and the card's copy of the ratings. */
#include "navigation.h"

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
#define FAV_CLICK ((int (*)(void *, event_t *))0x53c968)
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
 * runs out, and rate_slot scans then. rate_keep drops it after each change. */
static rate_ix_t *rate_index(int k) {
    unsigned *t = *rate_table(k), n = 0;
    if (!ra.ix[k]) {
        for (unsigned i = 0; i < RATE_SLOTS; i++) n += t[i] != 0;
        rate_ix_t *v = calloc(n + 1, sizeof *v);
        for (unsigned i = 0, j = 0; v && i < RATE_SLOTS; i++)
            if (t[i]) v[j].key = t[i] & ~7u, v[j++].slot = i;
        if (v) qsort(v, n, sizeof *v, rate_ix_cmp);
        ra.ix[k] = v, ra.ixn[k] = n;
    }
    return ra.ix[k];
}
/* The first slot of v (n words) whose key is key's, -1 for none: the match a scan finds first. */
static int rate_find(const rate_ix_t *v, unsigned n, unsigned key) {
    unsigned want = key & ~7u, lo = 0, hi = n;
    while (lo < hi) {
        unsigned mid = (lo + hi) / 2;
        if (v[mid].key < want)
            lo = mid + 1;
        else
            hi = mid;
    }
    return lo < n && v[lo].key == want ? (int)v[lo].slot : -1;
}
/* key's slot: the first whose word matches key above its hearts; with free, the first free one when
 * none does; -1 when neither. */
static int rate_slot(int k, unsigned key, int free) {
    unsigned *t = rates(k);
    rate_ix_t *v = t ? rate_index(k) : 0;
    if (v) {
        int i = rate_find(v, ra.ixn[k], key);
        if (i >= 0 || !free) return i;
    }
    int empty = -1;
    for (int i = 0; t && i < RATE_SLOTS; i++) {
        if (!v && t[i] && (t[i] ^ key) < 8) return i; /* no index: the scan's own match */
        if (!t[i] && empty < 0) empty = i;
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
    if (!r || addon_fav_path(P(r, REC_PATH), on)) return 1;
    toast(tr("Favourite not sent to the app"));
    return 0;
}

/* Five hearts is a favourite, so an album's are its songs' too: the queue menu's album's tracks
 * into My Fav through batch-select's Add (0xf00a skips those already in it), or out.
 * ponytail: taking an album out takes every song; nothing records which were favourites first. */
void rate_album_favs(void *album, int on) {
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
    if (type != 1 && (type & 0xf000) != 0xf000) return (void *)0;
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

/* ringnav_paint calls this for every widget after stock painted it, in the widget's own
 * coordinates. The fill (rate_bind's overlay, the heart's size and place) is the bottom n/5 of the
 * heart's area, drawn from the image a full heart shows and centred as the heart is: play_fav, or
 * the flat look's np_heart_on as np_marks.c picks it. */
void rate_fill_paint(widget_t *w, canvas_t *canvas) {
    int n = ra.rate_shown - 1;
    if (!w || w != ra.rate_fill || n < 1 || !P(canvas, CANVAS_LCD)) return;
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
        dst[4] = { (I(w, W_W) - bw) / 2, (I(w, W_H) - bh) / 2 + y, bw, k };
    canvas_draw_image(canvas, bitmap, src, dst);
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

/* What's under the picker takes a touch again, or doesn't. */
static void rate_outside(widget_t *win, int on) {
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
    widget_t *panel = rate_panel(win);
    widget_set_visible(panel, 0, 0);
    widget_set_sensitive(panel, 0); /* stock's hit test skips only the insensitive, hidden or not */
    rate_outside(win, 0);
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
    widget_t *panel = rate_panel(win);
    widget_set_visible(panel, 1, 0);
    widget_set_sensitive(panel, 1);
    rate_outside(win, 1);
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

/* Now Playing's heart (playing_page_init): stock's click is swapped for one that
 * tells a hold from a tap, and the fill goes over the heart (rate_fill_paint). */
void rate_bind(widget_t *win) {
    widget_t *fav = widget_lookup(win, "img_fav", 1);
    stop_timer(&ra.rate_tick);
    stop_timer(&ra.rate_hold);
    void *item = click_bound(fav, (void *)FAV_CLICK);
    ra.rate_ctx = item ? P(item, 0) : (void *)0;
    if (!ra.rate_ctx) return;
    st.rate_win = win;
    ra.rate_fav = fav;
    widget_off_by_func(fav, EVT_CLICK, (void *)FAV_CLICK, ra.rate_ctx);
    widget_on(fav, EVT_CLICK, rate_fav_click, ra.rate_ctx);
    widget_on(fav, EVT_POINTER_DOWN, rate_down, (void *)0);
    ra.rate_fill =
        image_create(P(fav, W_PARENT), I(fav, W_X), I(fav, W_Y), I(fav, W_W), I(fav, W_H));
    widget_set_sensitive(ra.rate_fill, 0); /* the heart takes the taps under it */
    ra.rate_shown = 0;
    widget_on(win, EVT_DESTROY, rate_gone, win);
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
    widget_t *view = page_list(st.rt_page, st.rt_page, 0, tr(rt_names[k]), count ? count : 1, 64);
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
    widget_t *view = page_list(ra.ar_page, ra.ar_page, 0, tr("Artists"), (int)ra.ar_n, 64);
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
 * ponytail: every row against every rated one still to find; a rating whose song, album or artist
 * has left the library has no name to write, and stays out until it is back. */
#define RC_FILE "/mnt/mmc/.ratings.tsv"
#define RC_HEADER                                                                                  \
    "#song\thearts\tpath\tcue_start\n#album\thearts\tname\talbum_artist\tfolder\n"                 \
    "#artist\thearts\tname\n"
#define RC_PAGE 64
#define RC_WAIT_MS 5000 /* after a change, so a run of them writes once; between checks */
#define RC_LINE 3200    /* the fields' limits below, and room */
#define RC_GROW 0x10000
#define RC_QUIET_MS 1000 /* no pages this soon after input: a long walk stays off the wheel */
static struct {
    void *db;
    unsigned *song, *album; /* the rated still to find, their hearts in the low bits */
    unsigned songs, albums, len, cap, at;
    char *out;
    int table, last, rows, oom;
    unsigned gen;
    unsigned *artist, artists;
} rc __attribute__((section(".scratch")));
static int rc_due __attribute__((section(".scratch")));

void ratings_copy_due(void) {
    rc_due = 1;
    rc.at = time_now_ms();
}

/* key's hearts in the first n of t, its entry gone, or 0. */
static int rc_take(unsigned *t, unsigned *n, unsigned key) {
    for (unsigned i = 0; i < *n; i++)
        if ((t[i] ^ key) < 8) {
            int hearts = (int)(t[i] & 7);
            t[i] = t[--*n];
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
            rc.oom = 1; /* ends the pass: a copy with rows missing must not replace the last */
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
/* An artist rated under name, a song's artist or album artist (either Artists setting's), once. */
static void rc_artist(const char *name) {
    unsigned key = rc.artists ? artist_id(name) : 0;
    int hearts = key ? rc_take(rc.artist, &rc.artists, key) : 0;
    char *o = hearts ? rc_line("artist", hearts) : (char *)0;
    if (!o) return;
    o = scrobble_tag(o, o + 600, name);
    o[-1] = '\n';
    rc.len = (unsigned)(o - rc.out);
}

/* A row as a record, for the keys its song and album are rated under. */
static int rc_row(void *ctx, int n, char **v, char **c) {
    int rec[REC_CUE_END / 4 + 1] = { 0 };
    rc.last = atoi(v[0]), rc.rows++;
    if (!v[1]) return 0;
    P(rec, REC_PATH) = v[1], P(rec, REC_ALBUM) = v[3], P(rec, REC_ALBUM_ARTIST) = v[4];
    int cue = I(rec, REC_CUE_START) = v[2] ? atoi(v[2]) : 0, hearts;
    if (!rc.table) { /* My Fav's: 5, whatever is kept for it */
        rc_take(rc.song, &rc.songs, listen_key(rec));
        rc_song(v[1], 5, cue);
        return rc.oom;
    }
    if (rc.songs && (hearts = rc_take(rc.song, &rc.songs, listen_key(rec))))
        rc_song(v[1], hearts, cue);
    if (rc.albums && (hearts = rc_take(rc.album, &rc.albums, album_id(rec))))
        rc_album(v[3], v[4], v[1], hearts);
    rc_artist(v[5]), rc_artist(v[4]);
    return rc.oom;
}

static void rc_end(void) {
    if (rc.db) sqlite3_close(rc.db);
    free(rc.song), free(rc.album), free(rc.artist), free(rc.out);
    rc.db = 0, rc.song = rc.album = rc.artist = 0, rc.out = 0;
    rc.len = rc.cap = rc.oom = 0;
}

/* path's lines, 0 with no file; same, if asked, whether it is this copy. */
static unsigned rc_read(const char *path, int *same) {
    void *f = fopen(path, "rb");
    char b[1024];
    unsigned n, at = 0, lines = 0;
    int eq = f != 0;
    while (f && (n = fread(b, 1, sizeof b, f)) > 0) {
        eq = eq && at + n <= rc.len && !memcmp(b, rc.out + at, n);
        at += n;
        for (unsigned i = 0; i < n; i++) lines += b[i] == '\n';
    }
    if (f) fclose(f);
    if (same) *same = eq && at == rc.len;
    return lines;
}

/* The card's copy replaced, unless it is this one already. Once the new one is safely written, a
 * copy with more lines goes to .1, unless .1 has more still: a rating given and cleared after a
 * lost table must not take the way back. */
static void rc_write(void) {
    int same;
    unsigned lines = rc_read(RC_FILE, &same), now = 0;
    if (same) return;
    if (!blob_io(RC_FILE ".tmp", RC_FILE ".tmp", rc.out, rc.len, 1)) {
        unlink(RC_FILE ".tmp");
        return;
    }
    for (unsigned i = 0; i < rc.len; i++) now += rc.out[i] == '\n';
    if (lines > now && lines >= rc_read(RC_FILE ".1", 0)) rename(RC_FILE, RC_FILE ".1");
    if (rename(RC_FILE ".tmp", RC_FILE)) unlink(RC_FILE ".tmp");
}

/* The rated of table k, valid hearts only, for rc_take. */
static unsigned *rc_rated(int k, unsigned *n) {
    unsigned *t = rates(k), *c = t ? calloc(RATE_SLOTS, sizeof *c) : (unsigned *)0;
    for (unsigned i = 0; c && i < RATE_SLOTS; i++)
        if ((t[i] & 7) && (t[i] & 7) <= 4u + (k != RATE_SONGS)) c[(*n)++] = t[i];
    return c;
}

static void rc_start(void) {
    int unknown[REC_CUE_END / 4 + 1] = { 0 }, hearts;
    rc.songs = rc.albums = rc.artists = 0, rc.table = rc.last = 0;
    rc.song = rc_rated(0, &rc.songs), rc.album = rc_rated(1, &rc.albums);
    rc.artist = rc_rated(RATE_ARTISTS, &rc.artists);
    rc.out = calloc(rc.cap = RC_GROW, 1);
    if (!rc.song || !rc.album || !rc.artist || !rc.out ||
        lib_db_open(&rc.db, "PRAGMA cache_size=64")) {
        rc_end();
        return;
    }
    rc.len = (unsigned)tk_snprintf(rc.out, RC_LINE, RC_HEADER);
    I(unknown, REC_ID) = -1; /* the Unknown Album card, which no row is */
    if ((hearts = rc_take(rc.album, &rc.albums, album_id(unknown))))
        rc_album("Unknown Album", "", (const char *)0, hearts);
}

static int rc_exists(void *ctx, int n, char **v, char **c) {
    rc.rows = 1;
    return 0;
}

/* A page of the pass, then its end. A failed read or write stays as it was, for the next change or
 * boot; a scan rewriting the library ends the pass, and library_gen starts another after it. */
static void rc_page(void) {
    char sql[128];
    if (library_scanning()) {
        rc_end();
        return;
    }
    if (time_now_ms() - st.last_input < RC_QUIET_MS) return;
    tk_snprintf(
        sql, sizeof sql,
        "select id,fileurl,time,album,albumsonger,songer from %s where id>%d order by id limit %d",
        rc.table ? "songtable" : "myfav", rc.last, RC_PAGE);
    rc.rows = 0;
    if (sqlite3_exec(rc.db, sql, rc_row, 0, 0)) {
        rc_end();
        return;
    }
    if (rc.rows == RC_PAGE && (!rc.table || rc.songs || rc.albums || rc.artists)) return;
    if (!rc.table++) {
        rc.last = rc.rows = 0;
        /* no songtable before the first scan: My Fav's alone, still worth a copy */
        if (sqlite3_exec(rc.db, "select 1 from sqlite_master where name='songtable'", rc_exists, 0,
                         0)) {
            rc_end();
            return;
        }
        if (rc.rows) return;
    }
    if (!card_mounted())
        rc_due = 1; /* shared over USB meanwhile */
    else
        rc_write();
    rc_end();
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
    rc.at = now;
    if (rc.gen != library_gen) rc.gen = library_gen, rc_due = 1;
    if (!rc_due || library_scanning() || !card_mounted()) return;
    rc_due = 0;
    rc_start();
}
