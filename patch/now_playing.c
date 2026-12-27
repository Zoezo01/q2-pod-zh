/* Now Playing: its scrub, keys, page and art, the full-screen art, info page and Smart Awake. */
#include "navigation.h"
extern unsigned char now_cover(void *r, const char **file);
extern unsigned now_cover_written(const char *file);

struct info_scroll {
    widget_t *label;
    unsigned timer;
};

static struct {
    unsigned bc_key, bc_box, bc_shape,
        bc_url;       /* the track, cover and image bc_fit sized for, the box
                       * it left, the image's w << 16 | h and its track */
    unsigned np_art;  /* the track and player cover img_cover last took (np_art_poll) */
    unsigned np_hold; /* since when the last song's cover stands in (np_update), 0 not */
    struct info_scroll album, genre, location;
    int held_sec; /* a paused seek to scrub_to on scrub_track: the player's second then, +1; 0 none
                   */
    unsigned keep_lit_at;
} ng __attribute__((section(".scratch")));

/* Use the same queue entry for the track key and its cover. */
static unsigned track_key(void *r, unsigned at) {
    return r ? fnv(hash_bytes(FNV_SEED, (const unsigned char *)&at, sizeof at), P(r, REC_PATH)) : 0;
}
unsigned np_track(void) {
    unsigned at, n;
    void *r = queue_now(&at, &n);
    return track_key(r, at);
}

/***************************************************************************************************
 * Now Playing: scrub and Smart Awake
 **************************************************************************************************/

/* Scrub (docs/internals.md#scrub-ipod) follows stock's own key seek (0x541b20): the page's 250 ms
 * timer stops, the slider and label_playtime preview the target, player_seek_time commits it once
 * on exit in track seconds (it adds a CUE track's start), and the timer restarts. */

/* Paused, the seek waits for Play (scrub_end) and the player's second stands still until then,
 * and the page's timer would put the bar back on it. The bar keeps the
 * target until the player reports it, the track changes or stops, or SETTLE_PLAY_MS of playing
 * pass without it; then the page's timer comes back. */
#define SETTLE_MS 250
#define SETTLE_PLAY_MS 2000
static int settle_poll(const void *info) {
    int sec = -1, total, status = mclGetPlayStatus();
    player_playtime_and_length(&sec, &total);
    if (status == 2) { /* Play took the seek: nothing left to show again (held_show) */
        st.settle_played += SETTLE_MS;
        ng.held_sec = 0;
    }
    /* still on the second a paused seek was sent from: not taken yet, however near its target */
    int unsent = ng.held_sec && ng.held_sec == sec + 1;
    if (st.np_win && np_track() == st.scrub_track &&
        (unsent || sec < st.scrub_to - 1 || sec > st.scrub_to + 1) &&
        (status == 3 || (status == 2 && st.settle_played < SETTLE_PLAY_MS)))
        return 8; /* RET_REPEAT: paused, or not there yet */
    st.settle_timer = 0;
    if (st.np_win) playing_timer_start(st.np_win);
    return 0;
}

/* Commits a target the wheel moved, unless the playing track changed since the scrub began; the
 * fill comes back, and the page's timer once the player is there (settle_poll), unless the page is
 * gone. */
void scrub_end(void) {
    if (!st.scrub) return;
    st.scrub = 0;
    stop_timer(&st.scrub_timer);
    int seek = st.scrub_moved && np_track() == st.scrub_track;
    if (seek) ng.held_sec = seek_position(st.scrub_to);
    st.scrub_moved = 0;
    if (!st.np_win) return;
    np_fill(0);
    st.settle_played = 0;
    if (seek)
        rearm(&st.settle_timer, settle_poll, SETTLE_MS);
    else
        playing_timer_start(st.np_win);
}

/* A chapter or lyric picks a second outright. Commit it as a scrub so a paused song stays
 * paused and the bar holds the target until the player catches up. */
void np_seek(unsigned track, int to) {
    st.scrub_track = track;
    st.scrub_to = to;
    st.scrub = st.scrub_moved = 1;
    if (st.np_win) playing_timer_clear(st.np_win);
    if (st.np_slider) widget_set_prop_int(st.np_slider, "value", to);
    if (st.np_elapsed) clock_text(st.np_elapsed, 0, to);
    scrub_end();
}

static int scrub_expire(const void *info) {
    st.scrub_timer = 0;
    scrub_end();
    return 0;
}

/* A paused seek still waiting for Play, the player's second unmoved: the bar shows its target
 * again, held as scrub_end holds it (settle_poll). Resumed or another track drops it.
 * ponytail: a wait ended before Play (np_cancel) never polls, so held_sec lasts until the next
 * call here; paused again on that very second, the old target would show. Clear it where the
 * player resumes if that is ever seen. */
static void held_show(widget_t *win) {
    int sec = -1, total;
    player_playtime_and_length(&sec, &total);
    if (!ng.held_sec || ng.held_sec != sec + 1 || np_track() != st.scrub_track ||
        mclGetPlayStatus() != 3 || !st.np_slider) {
        ng.held_sec = 0;
        return;
    }
    playing_timer_clear(win);
    widget_set_prop_int(st.np_slider, "value", st.scrub_to);
    clock_text(st.np_elapsed, 0, st.scrub_to);
    st.settle_played = 0;
    rearm(&st.settle_timer, settle_poll, SETTLE_MS);
}

/* Smart Awake (#57): Now Playing lit in front, a song playing, on its lyrics, info or
 * visualizer page, or its full-screen art in front, holds the screen on as the lyrics wheel does;
 * paused, it times out as usual. */
void keep_lit_poll(void) {
    if (!st.np_slide) return;
    unsigned now = (unsigned)time_now_ms();
    if (now - ng.keep_lit_at < 1000) return;
    ng.keep_lit_at = now;
    accent(); /* reads the settings */
    if (!st.keep_lit || !g_backlight_status || mclGetPlayStatus() != 2) return;
    widget_t *top = window_manager_get_top_window(window_manager());
    if ((top == st.np_win && widget_get_prop_int(st.np_slide, "value", 0)) ||
        (top && top == st.bc[2]))
        reset_poweroptions_timer(1, 1, 1);
}

/* Smart Awake's setting (accent's, kept current by its switch): addon.c holds a card game open
 * and lit under it */
int ringnav_smart_awake(void) {
    accent();
    return st.keep_lit;
}

void np_cancel(void) {
    unsigned settle = st.settle_timer; /* an earlier scrub's wait; the one scrub_end arms stays */
    stop_timer(&st.np_press);
    scrub_end();
    if (!settle) return;
    stop_timer(&st.settle_timer);
    if (st.np_win) playing_timer_start(st.np_win);
}

/***************************************************************************************************
 * Now Playing: keys, page and art
 **************************************************************************************************/

/* A centre release replayed to stock on_wm_keyup_fun, which turns the screen off (it reads only the
 * event's key). */
void screen_off(void) {
    static const unsigned release[EVENT_KEY / 4 + 1] = { [EVENT_KEY / 4] = KEY_CENTER };
    if (g_backlight_status) on_wm_keyup_fun((void *)0, (void *)release);
}

/* A single centre press, DOUBLE_CLICK_MS on, never while scrubbing (with Single Press Scrub, a
 * double press). */
static int np_single(const void *info) {
    st.np_press = 0;
    screen_off();
    return 0;
}

/* The top window if it is stock's volume dialog (vol_paint), else 0. */
widget_t *vol_top(void) {
    widget_t *top = window_manager_get_top_window(window_manager());
    if (!top || tk_strcmp(widget_get_prop_str(top, "name", ""), "volume_dialog")) return (void *)0;
    return top;
}
/* An open volume dialog's bar to v (AirPlay's speaker, Bluetooth's volume poll). */
void vol_set(int v) {
    widget_t *top = vol_top(), *slider = top ? widget_lookup(top, "slider_vol", 1) : (void *)0;
    if (slider) widget_set_prop_int(slider, "value", v);
}

/* The volume dialog on top with Now Playing directly under it (where vol_paint draws its band,
 * given the slider and times), else 0. */
widget_t *vol_band(widget_t *wm) {
    widget_t *vol = st.np_win ? vol_top() : (void *)0;
    unsigned n = vol ? widget_count_children(wm) : 0;
    return n > 1 && widget_get_child(wm, n - 2) == st.np_win ? vol : (void *)0;
}

/* Scrub starts from the bar's second; the wheel moves the target until scrub_end. A volume
 * band over the page closes first, as a tap beside its bar does, so the wheel reaches the scrub
 * and the bar shows. The close runs the page's foreground handler, which sets the bar to the
 * player's second and restarts stock's timer: the target is read, and the timer cleared, after
 * it. */
static void scrub_start(void) {
    if (st.scrub || !st.np_slider) return;
    widget_t *vol = vol_band(window_manager());
    if (vol) window_close(vol);
    st.scrub = 1;
    st.scrub_moved = 0;
    st.scrub_to = widget_get_prop_int(st.np_slider, "value", 0);
    st.scrub_track = np_track();
    stop_timer(&st.settle_timer);
    playing_timer_clear(st.np_win);
    np_fill(1);
    rearm(&st.scrub_timer, scrub_expire, SCRUB_MS);
}

/* Single Press Scrub (IPOD SCRUBSINGLE)'s single press, DOUBLE_CLICK_MS on: scrub starts. */
static int np_scrub(const void *info) {
    st.np_press = 0;
    if (g_backlight_status) scrub_start();
    return 0;
}

/* Centre and, while scrubbing, the wheel on the top Now Playing page. A centre press waits
 * DOUBLE_CLICK_MS: a second one starts scrub, else it turns the screen off as anywhere else; with
 * Single Press Scrub the two swap, so a double press turns the screen off as on the lists. While
 * scrubbing one press ends it at once (center_press). The wheel moves the target SCRUB_STEP
 * seconds times the WHEEL_RAMP_MS ramp, within the track, and only previews it: the seek waits
 * for the scrub to end. Neither the volume nor its dialog sees the wheel. */
int np_key(widget_t *top, unsigned key) {
    unsigned now = (unsigned)time_now_ms();
    if (key == KEY_CENTER) {
        int one = (accent(), st.scrub_single);
        int press =
            center_press(&st.np_press, &st.np_press_at, one ? np_scrub : np_single, st.scrub);
        if (one && !press) /* an overdue single press just started a scrub: this one ends it */
            press = 2, st.np_press_at = now;
        if (press != 2) return press ? STOP : 0;
        if (st.scrub) /* one press ends a scrub */
            scrub_end();
        else if (one)
            np_single((void *)0);
        else
            scrub_start();
        return STOP;
    }
    if (np_track() != st.scrub_track) { /* a new track: scrub_end drops the last one's target */
        scrub_end();
        return STOP;
    }
    int dir = key == KEY_NEXT ? 1 : -1;
    /* the step grows while the wheel spins: every tick counts, on the ramp lists had before */
    int step = SCRUB_STEP * ramp(top, st.np_slider, 0, -1, dir, now, WHEEL_RAMP_MS, WHEEL_RAMP_MS);
    int to = clamp_step(st.scrub_to, widget_get_prop_int(st.np_slider, "max", 0), dir * step);
    if (to != st.scrub_to) st.scrub_moved = 1;
    st.scrub_to = to;
    widget_set_prop_int(st.np_slider, "value", to);
    clock_text(st.np_elapsed, 0, to);
    np_sync(top);
    rearm(&st.scrub_timer, scrub_expire, SCRUB_MS);
    return STOP;
}

static void info_stop(void) {
    stop_timer(&ng.album.timer);
    stop_timer(&ng.genre.timer);
    stop_timer(&ng.location.timer);
    ng.album.label = ng.genre.label = ng.location.label = (void *)0;
}

static int np_gone(void *win, event_t *event) {
    if (win == st.np_win) {
        st.np_win = (void *)0;
        st.np_hash = 0;
        st.np_pos = st.np_album = st.np_remain = st.np_slider = st.np_elapsed = st.np_cover =
            st.np_slide = st.np_lrc = st.np_title = (void *)0;
        st.scrub_moved = 0; /* the page is going: no seek */
        st.np_off = st.np_full = st.lyric_held = st.np_stale = 0;
        stop_timer(&st.np_marquee);
        stop_timer(&st.np_remain_timer);
        stop_timer(&st.np_fit_timer);
        info_stop();
        np_cancel();
        coverflow_slant_close();
        theme_cover_clear();
        np_blur_clear();
        lyrics_gone(); /* the next page's rows may take its rows' place */
    }
    return 0;
}

/* Now Playing's art (either page) follows the player's cover. Stock reloads img_cover only on
 * one-shot flags its 250 ms timer finds set: a song change, a forced refresh, the cover thread's
 * finish. Enlarged Art's timer clears all three while it is open (0x531580), so a change it took
 * left the page on the last track's art. Each lit pass, the playing track and the player's file it
 * can use (once g_lastcover_url is this track's: 1 embedded, 2 folder image, 4 downloaded, 3 none:
 * stock's placeholder) are compared with the last, with that file's size and time
 * (now_cover_written: a card app's URL queue's songs share both); a change reloads the art as stock
 * does, the cached bitmap dropped first (the player writes every track's cover to the same file).
 * The page's opening loads it too (ringnav_playing), whatever stock's init showed: its image could
 * be none or another song's, and with the key already this song's nothing loaded it until the
 * next song. Anything else (parsing, Tidal) keeps stock's image.
 * ponytail: one more decode per track change while the page is up, beside stock's own reload. */
static unsigned np_art(const char **file) {
    unsigned at, n;
    void *r = queue_now(&at, &n);
    unsigned char type = now_cover(r, file);
    unsigned written = now_cover_written(*file);
    if (type == 3) *file = "play_defaultcover"; /* none: stock's placeholder */
    return *file ? fnv(hash_bytes(FNV_SEED, &type, 1), (const unsigned char *)P(r, REC_PATH)) ^
                       written
                 : 0;
}
/* np_art's key alone: the playing track and its cover file, 0 while the player has none. At a
 * Glance's ground is sampled again when it moves (lock_glance.c). */
unsigned np_art_key(void) {
    const char *file;
    return np_art(&file);
}
/* The art np_art_load last loaded is this song's (coverflow_land.c's landing hands over to it). */
int np_art_ready(void) {
    const char *file;
    return ng.np_art && ng.np_art == np_art(&file);
}
/* img_cover takes the player's file of np_art's key, if it has one. */
static void np_art_load(unsigned key, const char *file) {
    theme_cover_clear();
    ng.np_art = key;
    if (!file || !st.np_cover) {
        np_blur_clear();
        return;
    }
    image_manager_unload_bitmap_by_name(image_manager(), file);
    image_base_set_image(st.np_cover, file);
    coverflow_slant_close(); /* the same file, another cover: Classic's art drawn again */
    widget_invalidate_force(st.np_cover, (void *)0);
    np_centred_cover();
}
/* Stock's update, run through here. Stock asks for a new song's cover and waits up to 250 ms for it
 * (player_get_id3info, 0x522e64); a slower one (a big or PNG picture) met the update with no cover
 * yet (g_playcover_type 0), which showed the placeholder until it came. Outside Classic the last
 * cover stays until this song's own (np_art's key) or NP_HOLD_MS. On a local queue only (type 1, or
 * 0xf000 and up), whose cover's thread names the song in g_lastcover_url and always ends with a
 * type; for DLNA (2, 3), Tidal and Baidu it blanks the name, so their covers have no key.
 * ponytail: the last song's cover is under the new title meanwhile, from AWTK's bitmap cache (the
 * player has deleted its file), so one no longer cached leaves the box empty. */
#define NP_HOLD_MS 1000
static int np_update(widget_t *win, int force) {
    char was[64] = "";
    unsigned type = (unsigned)mclGetPlayType();
    if (!local_class(type))
        ng.np_hold = 0;
    else if (!classic_pages() && st.np_cover)
        tk_snprintf(was, sizeof was, "%s", widget_get_prop_str(st.np_cover, "image", ""));
    int ret = ((int (*)(widget_t *, int))0x540a28)(win, force);
    if (*was && !g_playcover_type && tk_strcmp(was, "play_defaultcover") &&
        !tk_strcmp(widget_get_prop_str(st.np_cover, "image", ""), "play_defaultcover")) {
        image_base_set_image(st.np_cover, was);
        unsigned t = time_now_ms();
        if (!ng.np_hold) ng.np_hold = t | !t;
    }
    return ret;
}
void np_art_poll(void) {
    const char *file;
    if (!st.np_cover || !g_backlight_status) return;
    unsigned key = np_art(&file);
    if (ng.np_hold && (key || (unsigned)time_now_ms() - ng.np_hold > NP_HOLD_MS)) {
        ng.np_hold = 0;
        if (!key) {
            image_base_set_image(st.np_cover, "play_defaultcover");
            np_centred_cover();
        }
    }
    if (key != ng.np_art) np_art_load(key, file);
}

/* Now Playing and the lock window draw only the text through the first NUL. Include it to
 * distinguish "ab", "c" from "a", "bc", and stay inside stock's field even without one.
 * Inlining gives clang both sizes, so it checks the bound only once per four bytes. */
static inline __attribute__((always_inline)) unsigned title_hash(unsigned h, const unsigned char *s,
                                                                 unsigned cap) {
#pragma GCC unroll 4
    for (unsigned i = 0; i < cap; ++i) {
        unsigned c = s[i];
        h = (h ^ c) * 16777619u;
        if (!c) break;
    }
    return h;
}
unsigned np_titles_key(void) {
    return title_hash(title_hash(FNV_SEED, g_song_name, 512), g_song_artist, 256);
}

/* Stock's update (0x540a28, from the page's 250 ms timer) writes the title, artist, heart and
 * lyric rows only when forced or while a one-shot flag it clears (g_autochange_flag on a change,
 * g_forcerefresh_flag) is set; the art and "3 of 12" follow the queue each pass. After a skip, or
 * a change while dark, the page could keep the last song's title and heart until a tap; a forced
 * update heals it (the page's return to the front runs one, 0x541510). Before each lit paint
 * (ringnav_wm_paint), with the page in front, the playing track and the title and artist the
 * update draws (np_titles_key) are compared with the last. A change forces the update, so the
 * first lit frame after a dark change and the frame after a skip's tags land show the new song.
 * A scrub or paused seek holds off the update, which sets the bar to the player's second. The
 * album and "3 of 12" are synced first, so their writes land before the paint, where an
 * invalidate can be dropped. ponytail: inferred; which stock path misses the change is not
 * traced. A skip can force it twice (the queue moves before the title is written). The rating
 * badge follows within its 500 ms tick (ratings.c rate_tick). */
static unsigned np_shown(void) { return np_track() ^ np_titles_key(); }
void np_update_poll(void) {
    if (!st.np_win || !g_backlight_status || st.scrub || st.settle_timer ||
        window_manager_get_top_window(window_manager()) != st.np_win)
        return;
    np_sync(st.np_win);
    unsigned key = np_shown();
    if (key == st.np_seen && !st.np_stale) return;
    int force = key != st.np_seen;
    st.np_seen = key;
    np_update(st.np_win, force);
    st.np_stale = 0; /* after: the lyric follow inside it scrolls at once (ringnav_lyric_follow) */
}

/* The page's 250 ms timer (0x541330) runs the update through here (NP_TICK in tools/build.py),
 * lit or dark, as long as the page is open. With the screen off it is skipped unless it is forced
 * or a flag it consumes is set (g_autochange_flag, g_forcerefresh_flag, g_playcover_finishflag),
 * so what they drive (the flags' clearing, the heart and its SyncLink notice, the art) happens on
 * the tick it did. What is skipped only draws: the times, the bar, the play state, the lyric line
 * and the info page. A stream (play types 0xf1, 0xf2) is never skipped: its change shows the
 * buffering spinner and starts its animation, which only a later tick stops. The timer's Enlarged
 * Album Art countdown, after this call, runs as before. A skip leaves the page owed an update,
 * which the first lit frame with it in front runs (np_update_poll). */
int ringnav_np_tick(widget_t *win, int force) {
    if (!g_backlight_status && !force && !g_autochange_flag && !g_forcerefresh_flag &&
        !g_playcover_finishflag && (unsigned)mclGetPlayType() - 0xf1u > 1)
        return st.np_stale = 1, 0; /* stock's update answers 0 */
    int ret = np_update(win, force);
    st.np_stale = 0; /* after, as np_update_poll: the timer can run the owed update first */
    return ret;
}

/* Classic's source Now Playing closing: its art's slanted frame goes with it.
 * Only the latest page's art: an old page destroyed after a new one set its own leaves that be. */
static int stream_gone(void *ctx, event_t *event) {
    if (ctx != st.stream_art) return 0;
    st.stream_art = (void *)0;
    coverflow_slant_close();
    return 0;
}
/* Classic's sources' Now Playing (source.c) take the local page's
 * places (NP_IPOD_*): the art, its box taller than wide, so paint_cover slants the image it shows
 * over its reflection (coverflow_slant, whose one frame is keyed by the image's url and pixels, so
 * the local page and this one never show each other's); the title's, artist's, album's and "3 of
 * 12"'s rows (text, any 0 left out); the times in "-9:59"'s boxes beside the bar, in Classic's
 * face, until the page fits them to its track (ipod_times); the bar, which the page paints with
 * ipod_bar; the heart. 0 under the other themes, whose pages keep their own layout. */
int stream_ipod(widget_t *art, widget_t *const text[4], widget_t *elapsed, widget_t *remain,
                widget_t *bar, widget_t *heart) {
    static const unsigned char dy[] = { 0, 34, 62, 90 }, h[] = { 28, 22, 22, 20 };
    if (theme()->np_track[0].n < 2) return 0;
    int reflect = (NP_IPOD_ART * SLANT_REFLECT_PCT + 99) / 100, bw = 375 - 2 * NP_IPOD_BAR_X;
    widget_move_resize(art, SPOT_ART_X, NP_IPOD_ART_Y, NP_IPOD_ART, NP_IPOD_ART + reflect);
    st.stream_art = art;
    widget_on(art, EVT_DESTROY, stream_gone, art);
    for (unsigned i = 0; i < 4; ++i)
        if (text[i])
            widget_move_resize(text[i], NP_IPOD_TEXT_X, NP_IPOD_TEXT_Y + dy[i],
                               375 - SPOT_ART_X - NP_IPOD_TEXT_X, h[i]);
    if (text[3]) widget_set_prop_int(text[3], "style:normal:font_size", 16); /* "3 of 12"'s */
    widget_t *times[] = { elapsed, remain };
    for (unsigned i = 0; i < 2; ++i) {
        if (!times[i]) continue;
        widget_move_resize(times[i],
                           i ? NP_IPOD_BAR_X + bw + NP_IPOD_TIME_GAP
                             : NP_IPOD_BAR_X - NP_IPOD_TIME_GAP - NP_IPOD_TIME_W1,
                           NP_IPOD_BAR_Y - (NP_IPOD_TIME_H - NP_BAR_IPOD + 1) / 2, NP_IPOD_TIME_W1,
                           NP_IPOD_TIME_H);
        widget_use_style(times[i], i ? "s_scrlabel_white20l" : "s_scrlabel_white20r");
        widget_set_prop_str(times[i], "style:normal:font_name", font_faces[FONT_CLASSIC_LIGHT]);
        widget_set_prop_int(times[i], "style:normal:font_size", NP_IPOD_TIME_PX);
        widget_set_prop_int(times[i], "style:normal:text_color", (int)0xffffffffu);
    }
    widget_move_resize(bar, NP_IPOD_BAR_X, NP_IPOD_BAR_Y, bw, NP_BAR_IPOD + SCRUB_REFLECT_ROWS);
    if (heart) widget_move_resize(heart, NP_IPOD_FAV_X, NP_IPOD_FAV_Y, 50, 50); /* local NP's */
    return 1;
}

static void np_bind(widget_t *win);

/* playing_page_init: stock builds the page and starts its 250 ms timer, then the iPod labels bind.
 * Require Output with none to play to: stock toasts, closes the window it was given and
 * returns STOP before it builds anything (0x541fd4), so nothing binds. With no song loaded
 * (queue_loaded) an open that only looks (no context, or class 0xff: Home's row and card, the
 * Return hold, Quick Settings, the lock screen, a card app's "now") closes the window the same way,
 * as an iPod has no Now Playing then; a play (another class) opens as before. ponytail: the window
 * is made before its init, as for stock's refusal; an opener that checked first would skip making
 * it. */
int ringnav_playing(widget_t *win, void *ctx) {
    if (win && !queue_loaded() && (!ctx || I(ctx, 8) == 0xff)) {
        window_close(win);
        return STOP;
    }
    if (st.np_full)
        np_full(0); /* another Now Playing: the last one's lyrics back in their column */
    /* and their place: np_gone leaves a page this one replaces alone */
    st.lyric_held = 0;
    int result = stock_playing_trampoline(win, ctx);
    if (!win || result == STOP) return result;
    st.np_open_layout = np_layout();
    st.np_slide = widget_lookup(win, "slide_view", 1);
    card_rules_apply(win, CARD_PLAYING); /* before rate_bind: a moved heart takes its badge */
    if (st.np_open_layout == NP_IPOD && (np_options() & NP_LEFT_FULL)) {
        /* Centre Left's 281 px of controls in the full window, clear of the rounded glass.
         * Move the top-level children together so the theme's own placements stay aligned. */
        widget_set_prop_int(win, "fullscreen", 1);
        for (unsigned i = 0, n = widget_count_children(win); i < n; ++i) {
            widget_t *w = widget_get_child(win, i);
            widget_move_resize(w, I(w, W_X), I(w, W_Y) + NP_LEFT_PAD, I(w, W_W), I(w, W_H));
        }
    }
    widget_t *lyric = widget_lookup(win, "view_lyric", 1);
    static const unsigned touch[] = { EVT_POINTER_DOWN, EVT_POINTER_UP_BEFORE, EVT_POINTER_ABORT };
    for (unsigned i = 0; lyric && i < sizeof touch / sizeof *touch; ++i)
        widget_on(lyric, touch[i], np_lyric_touch, (void *)0);
    widget_on(win, EVT_DESTROY, np_gone, win);
    np_bind(win);
    return result;
}

/* A song picked through Go to Folder or Go to Artist opens a second Now Playing. Whichever
 * comes to the front owns the widgets the painters, input and polls use. Stock has just
 * refreshed that page, but its album, queue position, time left and cover can all be stale. */
static void np_bind(widget_t *win) {
    rate_bind(win);
    info_stop(); /* np_gone ignores the page this one replaces */
    theme_cover_clear();
    st.np_win = win;
    st.np_pos = widget_lookup(win, "label_ipod_pos", 1);
    /* Between Return and the heart, Classic's count goes with the controls. Private takes
     * its place on every theme. */
    if (!st.np_pos && (st.private_session || classic_pages())) {
        widget_t *buttons = widget_lookup(win, "view_buttons", 1);
        if (buttons) {
            int bar = np_options() & NP_CENTRED_BAR;
            st.np_pos = hscroll_label_create(buttons, bar ? 13 : 6, bar ? 90 : 105, 70, 22);
            widget_set_name(st.np_pos, "label_ipod_pos");
            widget_use_style(st.np_pos, "s_scrlabel_white16c");
        }
    }
    st.np_album = widget_lookup(win, "label_ipod_album", 1);
    st.np_slider = widget_lookup(win, "slider_play", 1);
    st.np_remain = widget_lookup(win, "label_ipod_remain", 1);
    st.np_elapsed = widget_lookup(win, "label_playtime", 1);
    st.np_cover = widget_lookup(win, "img_cover", 1);
    st.np_title = widget_lookup(win, "scrlabel_title", 1);
    st.np_bold = -1;
    st.np_lrc = widget_lookup(win, "scroll_lrc", 1);
    np_centred_open(win);
    st.lyric_song = st.lyric_rows_song = np_track(); /* no song change at the start */
    lyric_init();                                    /* the rows stock's init built */
    st.np_hash = ng.np_hold = 0;
    st.np_seen = np_shown(); /* stock's init drew it */
    const char *file;
    unsigned art = np_art(&file);
    np_art_load(art, file); /* not left to stock's init, which can show none or another song's */
    st.np_left = -1;
    np_fill(0);
    np_theme();
    int sec = -1, total = 0;
    player_playtime_and_length(&sec, &total);
    /* Stock's first update sets the value before the max, so the asset's max clamps it and the
     * bar sits short until the next tick: set them again, max first. */
    if (st.np_slider && total > 0) {
        widget_set_prop_int(st.np_slider, "max", total);
        widget_set_prop_int(st.np_slider, "value", sec);
    }
    held_show(win); /* a paused seek still waiting for Play */
    /* The page opens fitted when the length is known; a track just picked reports 0 until stock's
     * status poll (mclSyncPlayerStatus) has it, so it opens on the build's widest bar and np_sync
     * narrows it for a long track.
     * ponytail: inferred; a 10:00+ track picked from a list still narrows
     * once after the open. Fit from the file's own length at open if that shows. */
    np_fit_due((void *)0);
    np_sync(win);
    visualizer_attach(win);
}

/* Stock's foreground handler (playing_page_resume_timer, 0x541510) refreshes the page and
 * restarts its timer. After a dialog only a paused seek needs restoring. After another Now
 * Playing, take back the original layout even if Appearance has changed since it opened. */
int stock_np_front_trampoline(widget_t *win, event_t *event);
int ringnav_np_front(widget_t *win, event_t *event) {
    int result = stock_np_front_trampoline(win, event);
    if (win == st.np_win)
        held_show(win);
    else if (win && win == window_manager_get_top_window(window_manager())) {
        if (st.np_win) np_gone(st.np_win, (void *)0);
        st.np_open_layout = widget_get_prop_int(win, "_np_centred", 0) & NP_CENTRED;
        st.np_slide = widget_lookup(win, "slide_view", 1);
        np_bind(win);
    }
    return result;
}

/* The song name and its shade fade out together, BC_STEPS steps BC_STEP_MS apart. */
static int bc_fade(const void *info) {
    int n = ++st.bc_step;
    if (n == 1) st.bc_timer = timer_add(bc_fade, (void *)0, BC_STEP_MS); /* this one ends */
    for (int i = 0; i < 2; ++i)
        if (st.bc[i]) widget_set_opacity(st.bc[i], 255u * (unsigned)(BC_STEPS - n) / BC_STEPS);
    if (n < BC_STEPS) return n == 1 ? 0 : 8; /* RET_REPEAT */
    st.bc_timer = 0;
    return 0;
}

static int bc_gone(void *win, event_t *event) {
    stop_timer(&st.bc_timer);
    stop_timer(&st.bc_repaint);
    st.bc[0] = st.bc[1] = st.bc[2] = (void *)0;
    return 0;
}

/* Shows the song name and its shade again for BC_MS, then fades them out. */
void bc_show(void) {
    stop_timer(&st.bc_timer);
    for (int i = 0; i < 2; ++i)
        if (st.bc[i]) widget_set_opacity(st.bc[i], 255);
    st.bc_step = 0;
    st.bc_track = np_track();
    st.bc_timer = timer_add(bc_fade, (void *)0, BC_MS);
}

static int bc_repaint(const void *info) {
    st.bc_repaint = 0;
    if (st.bc[2]) widget_invalidate_force(st.bc[2], (void *)0);
    return 0; /* RET_REMOVE */
}

/* The full-screen art takes its cover's shape: the largest w:h box centred on the window whose
 * corners clear the glass by GLASS_SLACK, as tools/ipod.py sizes the square BC_ART, with the shade
 * and song name on its foot. Checked as the window paints; the image is decoded for its shape only
 * when the track, stock's cover of it or the image changes, and the box is sized again when that
 * shape or the box (a layout back to the square) changes. Stock names the player's one file per
 * kind by g_playcover_type (0x5312e8), so one counts only once it is the type's and g_lastcover_url
 * is this track's, as Home's art; until then the art keeps the shape of g_lastcover_url's cover, or
 * the square once that changes. The file is decoded past the image manager's cached copy, which may
 * be the last track's; the file's size and time count too (np_art). Stock's
 * default_bigcover placeholder is the square. */
void bc_fit(widget_t *win) {
    widget_t *img = widget_lookup(win, "img_bigcover", 1), *shade = st.bc[1], *title = st.bc[0];
    if (!img || !shade || !title) return;
    const char *name = widget_get_prop_str(img, "image", "");
    if (!name || !*name) name = "default_bigcover";
    unsigned at, n;
    void *r = queue_now(&at, &n);
    const char *cover;
    unsigned type = now_cover(r, &cover);
    unsigned box = (unsigned)I(img, W_W) << 16 | (unsigned)I(img, W_H);
    unsigned key =
        fnv(track_key(r, at) ^ type, (const unsigned char *)name) ^ now_cover_written(cover);
    if (key == ng.bc_key && box == ng.bc_box) return;
    int player = tk_str_end_with(name, "/tmp/coverpic.jpg") ||
                 tk_str_end_with(name, "/tmp/externpic.jpg") ||
                 tk_str_end_with(name, "/tmp/album_tidal.jpg");
    const char *own = type == 1                ? "/tmp/coverpic.jpg"
                      : type == 2 || type == 4 ? "/tmp/externpic.jpg"
                                               : "";
    unsigned bitmap[64], url = fnv(0, (const unsigned char *)g_lastcover_url);
    if (key != ng.bc_key && player && !(*own && tk_str_end_with(name, own))) {
        if (url != ng.bc_url) ng.bc_shape = 1 << 16 | 1;
    } else if (key != ng.bc_key) {
        ng.bc_shape = 1 << 16 | 1,
        ng.bc_url = url; /* the square when it won't load or is past 4:1 */
        if (tk_strcmp(name, "default_bigcover")) {
            image_manager_unload_bitmap_by_name(image_manager(), name);
            if (!widget_load_image(img, name, bitmap)) {
                if (bitmap[0] && bitmap[1] && bitmap[0] < 1 << 16 && bitmap[1] < 1 << 16 &&
                    bitmap[0] <= 4 * bitmap[1] && bitmap[1] <= 4 * bitmap[0])
                    ng.bc_shape = bitmap[0] << 16 | bitmap[1];
                widget_unload_image(img, bitmap);
            }
        }
    }
    ng.bc_key = key, ng.bc_box = box;
    unsigned w = ng.bc_shape >> 16, h = ng.bc_shape & 0xffff;
    for (int s = 374; s > 2; s -= 2) {
        int bw = w >= h ? s : (int)(s * w / h), bh = w >= h ? (int)(s * h / w) : s;
        int x = (375 - bw) / 2, y = (320 - bh) / 2, dx = GLASS_R + GLASS_SLACK - x,
            dy = GLASS_R - y;
        if (bh > 320 || (dx > 0 && dy > 0 && dx * dx + dy * dy > GLASS_R * GLASS_R)) continue;
        if (I(img, W_X) == x && I(img, W_Y) == y && I(img, W_W) == bw && I(img, W_H) == bh) return;
        int sh = I(shade, W_H), foot = y + bh - sh;
        widget_move_resize(title, x + BC_TITLE_PAD, foot + I(title, W_Y) - I(shade, W_Y),
                           bw - 2 * BC_TITLE_PAD, I(title, W_H));
        widget_move_resize(shade, x, foot, bw, sh);
        widget_move_resize(img, x, y, bw, bh);
        ng.bc_box = (unsigned)(bw << 16 | bh);
        rearm(&st.bc_repaint, bc_repaint, 0); /* AWTK drops what a paint invalidates */
        return;
    }
}

/* bigcover_page_init: stock's full-screen art (a tap on Now Playing's opens it, any tap closes it)
 * shows the song name BC_MS, then bc_fade fades it out. Stock's own timer writes the next song's
 * name; ringnav_sleep shows it again when the track changes. Enlarged Album Art's countdown opens
 * it too; off the art page (lyrics, info, visualizer) there is no art to enlarge, so ringnav_sleep
 * holds the countdown full there (#57). Closing it after the open flashed it every 10 s (#153). */
int ringnav_bigcover(widget_t *win, void *ctx) {
    int result = stock_bigcover_trampoline(win, ctx);
    if (!win) return result;
    st.bc[0] = widget_lookup(win, "scrlabel_title", 1);
    st.bc[1] = widget_lookup(win, "view_shade", 1);
    st.bc[2] = win;
    ng.bc_key = 0, ng.bc_shape = 1 << 16 | 1;
    bc_show();
    widget_on(win, EVT_DESTROY, bc_gone, win);
    return result;
}

/* Stock rewrites Album, Genre and Location every 250 ms. In the single column keep its labels
 * hidden as sources. Classic's rows already have separate scrolling labels for their values.
 * Each line holds at its own ends, in front and lit only. Stock measures text_w on the first
 * paint, so a later fill starts the timer, as it does after a return to the page.
 * ponytail: not in np_animating, so once idle its 50 ms step waits for the loop's slower passes and
 * it runs a little slower than the album's; add it there if that looks bad, at the cost of the
 * loop's fast pace while it moves. */
static int info_over(widget_t *s) {
    if (!s || !g_backlight_status || !st.np_slide ||
        window_manager_get_top_window(window_manager()) != st.np_win ||
        widget_get_prop_int(st.np_slide, "value", 0) != 2) /* view_info */
        return 0;
    return I(s, HSCROLL_TEXT_W) + 4 - I(s, W_W); /* stock's two 2 px margins, as marq_moved */
}
static int info_step(const void *info) {
    struct info_scroll *line = P(info, TIMER_CTX);
    line->timer = 0;
    int over = info_over(line->label);
    if (over <= 0) return 0;
    int off = I(line->label, HSCROLL_XOFFSET);
    off = off >= over ? 0 : off + MARQUEE_PX;
    if (off > over) off = over;
    hscroll_label_set_xoffset(line->label, off);
    line->timer = timer_add(info_step, line, !off || off == over ? MARQUEE_HOLD_MS : MARQUEE_MS);
    return 0;
}
static void info_fill(widget_t *win, widget_t *label, const char *text, struct info_scroll *line,
                      const char *name) {
    widget_t *s = name ? widget_lookup(win, name, 1) : label;
    if (!s) {
        /* A scroller centres vertically. Use one row even in Location's taller box. */
        widget_t *parent = P(label, W_PARENT), *first = widget_get_child(parent, 0);
        if (!first) return;
        s = hscroll_label_create(parent, I(label, W_X), I(label, W_Y), I(label, W_W),
                                 I(first, W_H));
        if (!s) return;
        widget_set_name(s, name);
        widget_use_style(s, "s_scrlabel_white16c");
        /* The first value can arrive after the page's rules ran. */
        if (st.card_rules && widget_get_prop_int(label, "_final_n", 0))
            text_ink(s, (unsigned)widget_get_prop_int(label, "_final", 0), INK_BUTTON);
        hscroll_label_set_only_focus(s, 1); /* no stock timer: info_step moves it */
        widget_set_visible(label, 0, 0);
    }
    char old[1024 + 64 + 8]; /* ringnav_np_info's out */
    old[0] = 0;
    int same = !widget_get_text_utf8(s, old, sizeof old) && !strcmp(old, text);
    if (!same) {
        widget_set_text_utf8(s, text);
        hscroll_label_set_xoffset(s, 0);
    }
    if (win != st.np_win) return;
    line->label = s;
    if (!same) stop_timer(&line->timer); /* the new text holds at its start */
    if (!line->timer && info_over(s) > 0) line->timer = timer_add(info_step, line, MARQUEE_HOLD_MS);
}

/* An info row's value in the info role's face and the theme's grey, written when it changes. */
static void info_value_look(widget_t *value) {
    theme_font(value, ROLE_INFO, FONT_ROW);
    int ink = (int)ui_ink(RGBA(theme()->np_info_value[ipod_light()]));
    if (widget_get_prop_int(value, "_ink", 0) != ink) {
        widget_set_prop_int(value, "_ink", ink);
        widget_set_prop_int(value, "style:normal:text_color", ink);
    }
}

/* Now Playing's info page: stock (0x53f798, from its one call, NP_INFO_CALL in tools/build.py)
 * writes "Label:value" lines and the folder alone. Each line gets ": ", a number its unit's space
 * ("35.92 MB", "16-bit", "950 kbps", "44.1 kHz"), the folder its Location label, and an unknown
 * value, en_US's first player_unknown ("Unknown Artist"), reads "Unknown". Classic's page has
 * rows (tools/ipod.py np_ipod, #204's): stock's label keeps the name and its <name>_value the
 * value, in the info role's face, the value in the theme's grey (written through the flip, its own
 * inverse on the half's paper and ink). Only the value moves if it's too wide.
 * While Now Playing has a card theme's rules (st.card_rules), the quality line a rule places
 * (card_widgets.inc label_ipod_quality) too, filled before card_rules_apply shows it: the Format,
 * the Bit Depth of a lossless PCM codec or else the Bitrate, and the Sample Rate, as their lines
 * show them, " · " between and an unknown one left out: "FLAC · 24-bit · 96 kHz". The Format's
 * unknown is stock's player_unknown or hciplayer's UNK. */
int ringnav_np_info(widget_t *win) {
    enum {
        NI_ALBUM,
        NI_GENRE,
        NI_SIZE,
        NI_YEAR,
        NI_ENCODE,
        NI_BITS,
        NI_KBPS,
        NI_SAMPLE,
        NI_LOCATION
    };
    static const char *const names[] = {
        [NI_ALBUM] = "label_album", [NI_GENRE] = "label_genre",   [NI_SIZE] = "label_size",
        [NI_YEAR] = "label_year",   [NI_ENCODE] = "label_encode", [NI_BITS] = "label_bits",
        [NI_KBPS] = "label_kbps",   [NI_SAMPLE] = "label_sample", [NI_LOCATION] = "label_location"
    };
    static const char *const units[] = { [NI_ALBUM] = "",     [NI_GENRE] = "",
                                         [NI_SIZE] = " MB",   [NI_YEAR] = "",
                                         [NI_ENCODE] = "",    [NI_BITS] = "-bit",
                                         [NI_KBPS] = " kbps", [NI_SAMPLE] = " kHz",
                                         [NI_LOCATION] = "" };
    int result = np_info(win), rows = win && widget_lookup(win, "label_album_value", 1);
    char where[64] = "";
    getFormatString("player_location", where, sizeof where);
    const char *loc =
        *where && *where != '(' ? where : tr("Location"); /* a missing string reads "(key)" */
    widget_t *ql = win && st.card_rules >> CARD_PLAYING & 1
                       ? widget_lookup(win, "label_ipod_quality", 1)
                       : (void *)0;
    char q[96] = "", unknown[64] = "";
    int pcm = 0, depth = 0;
    if (ql) getFormatString("player_unknown", unknown, sizeof unknown);
    for (unsigned i = 0; i < sizeof names / sizeof *names; ++i) {
        widget_t *label = win ? widget_lookup(win, names[i], 1) : (void *)0;
        char s[1024], out[1024 + sizeof where + 8];
        if (!label || widget_get_text_utf8(label, s, sizeof s) || !*s) continue;
        const char *name = s, *v = s, *colon = s;
        while (*colon && *colon != ':') ++colon;
        int n = (int)(colon - s);
        if (i == NI_LOCATION && !tk_str_start_with(s, loc)) /* the bare folder */
            name = loc, n = (int)strlen(loc);
        else if (*colon)
            v = colon + 1;
        else
            continue;
        while (*v == ' ') ++v;
        int known = ql && i == NI_ENCODE && strcmp(v, unknown) && strcmp(v, "UNK");
        if (!strcmp(v, "Unknown Artist")) v = tr("Unknown");
        char date[16];
        unsigned ymd = i == NI_YEAR ? (unsigned)atoi(v) : 0; /* stock's %d: a full date (tags.c) */
        if (ymd - 10000000 < 90000000)
            tk_snprintf(date, sizeof date, "%u-%02u-%02u", ymd / 10000, ymd / 100 % 100, ymd % 100),
                v = date;
        const char *unit = *units[i] ? units[i] + 1 : units[i];
        int len = (int)strlen(v), u = (int)strlen(unit);
        int split = u && len > u && !strcmp(v + len - u, unit) && v[len - u - 1] >= '0' &&
                    v[len - u - 1] <= '9';
        if (known || (ql && split &&
                      (i == NI_SAMPLE || (i == NI_BITS && pcm) || (i == NI_KBPS && !depth)))) {
            unsigned at = (unsigned)strlen(q);
            tk_snprintf(q + at, sizeof q - at, "%s%.*s%s", at ? " \xc2\xb7 " : "",
                        split ? len - u : len, v, split ? units[i] : "");
            depth |= i == NI_BITS;
            if (i == NI_ENCODE) { /* hciplayer's lossless PCM codecs */
                char k[8];
                tk_snprintf(k, sizeof k, " %.5s ", v);
                pcm = strstr(" FLAC ALAC APE WAV AIFF TAK ", k) != (void *)0;
            }
        }
        if (rows) {
            char key[24];
            tk_snprintf(key, sizeof key, "%s_value", names[i]);
            widget_t *value = widget_lookup(win, key, 1);
            tk_snprintf(out, sizeof out, "%.*s", n, name);
            if (strcmp(out, s)) widget_set_text_utf8(label, out);
            theme_font(label, ROLE_INFO, FONT_ROW);
            if (!value) continue;
            tk_snprintf(out, sizeof out, "%.*s%s", split ? len - u : len, v, split ? units[i] : "");
            label = value;
        } else {
            tk_snprintf(out, sizeof out, "%.*s: %.*s%s", n, name, split ? len - u : len, v,
                        split ? units[i] : "");
        }
        if (i == NI_ALBUM)
            info_fill(win, label, out, &ng.album, rows ? 0 : "ringnav_album_scroll");
        else if (i == NI_GENRE)
            info_fill(win, label, out, &ng.genre, rows ? 0 : "ringnav_genre_scroll");
        else if (i == NI_LOCATION)
            info_fill(win, label, out, &ng.location, rows ? 0 : "ringnav_location_scroll");
        else if ((rows && widget_get_text_utf8(label, s, sizeof s)) || strcmp(out, s))
            widget_set_text_utf8(label, out);
        if (rows) info_value_look(label);
    }
    if (ql && text_differs(ql, q)) widget_set_text_utf8(ql, q);
    return result;
}
