/* At a Glance (docs/internals.md#lock-screen): the Lock Screen's second layout (Display > Lock
 * Screen > Layout, POD_LOCKLAYOUT), taken as each lock window opens. Stock's lock window and its
 * widgets, laid out again in the theme's own ground, ink, "on" colour and faces, either half: the
 * time top left and the date top right; with a queue, stock's song card across the screen with its
 * cover square and the song's own lines, on Background's ground (the cover's colour, the theme's
 * plain ground, or the cover blurred); without one, the chosen picture, or the time large on the
 * plain ground; and slide to unlock, the one thing a finger moves. With a queue the clock held
 * turns the song's view to the picture's and back. lockscreen.c hands the window over (glance_init)
 * and calls the rest; lockscreen_input hands it the touches (lockscreen_touch). */
#include "navigation.h"
#include "theme.h"

enum { GL_SONG, GL_CLOCK, GL_PICTURE };           /* what the screen shows: gl.mode */
enum { GROUND_COVER, GROUND_PLAIN, GROUND_BLUR }; /* Background: POD_LOCKGROUND */
#define GL_W 375
#define GL_H 320

/* Shared positions on the screen, in px. No Slider grows the card and cover below.
 * The cover and song lines have their y positions relative to the card. */
static const struct {
    short x, right, card_y, card_h, cover_y, cover_px, text_x;
    short track_y, track_h, knob_in, hold_w, hold_h, big_hold_y, big_hold_h;
    short ampm_px, big_ampm_px;
} G = { 36, 339, 76, 150, 8, 124, 174, 234, 48, 4, 220, 80, 44, 126, 17, 24 };

/* The first row is shared by Flat, Classic and No Slider. Glass enlarges the clock,
 * song text and knob. */
static const struct {
    short time_y, time_px, ampm_y, date_y, date_gap, date_px;
    short big_y, big_px, big_ampm_y, big_day_y, big_day_px;
    short title_y, title_px, artist_y, artist_px, album_y, album_px, place_y, place_px;
    short knob_w, knob_h, words_px;
} places[] = {
    { 16, 44, 40, 25, 19, 15, 50, 104, 122, 168, 18, 12, 20, 38, 16, 60, 15, 104, 14, 66, 40, 24 },
    { 14, 64, 53, 23, 23, 19, 42, 122, 126, 166, 22, 11, 23, 40, 19, 64, 19, 106, 16, 72, 42, 21 }
};
#define LOOK places[gl.glass]
#define GL_TRAVEL (G.right - G.x - LOOK.knob_w - 2 * G.knob_in) /* px along the track */
#define GL_TEXT_A 209   /* the album, place and count's ink, of 255 */
#define GL_DAY_A 220    /* ... the large clock's date's */
#define GL_BAND_H 88    /* over a picture, the flat band behind the clock */
#define GL_BAND_A 88    /* ... its alpha in the dark half */
#define GL_BAND_A_L 200 /* ... in the light half, so the dark ink reads */
#define GL_TRACK_A 0x30 /* the slider's track: the ink at this alpha */
#define GL_GRAB 26      /* px round the knob a finger may land */
#define GL_DONE 625     /* per mille of the knob's travel: let go past it, it unlocks */
#define GL_WORDS_A 140  /* slide to unlock's ink, fading over the knob's first GL_WORDS_FADE px */
#define GL_WORDS_FADE 90
#define GL_GLASS_WORDS_A 225 /* ... Glass's */
#define GL_SHADE_H 160       /* ... its soft shade behind the clock over a picture */
#define GL_SHINE_FROM 60     /* the shine: from this far left of the words, GL_SHINE_STEP px each */
#define GL_SHINE_MS 50       /* GL_SHINE_MS, round a run of GL_SHINE_RUN */
#define GL_SHINE_STEP 7
#define GL_SHINE_RUN 420
#define GL_HOLD_MS 1000
#define GL_HOLD_SLOP 14
#define GL_FADE_MS 160     /* each half of the flip */
#define GL_OPEN_MS 16      /* the unlock, after the knob's release */
#define GL_WHEEL_TICKS 3   /* Wheel Unlocks: the ticks forward that take the knob past GL_DONE */
#define GL_WHEEL_REST 1000 /* ... and the knob goes back this long after a tick short of it */
/* No Slider uses the cover this wide, the song's card this far down in the room the slider left.
 * ponytail: starting points; tune on the device. */
#define GL_BARE_COVER 160
#define GL_BARE_CARD_Y 104
/* the shine's bands, outermost first: px wide, and how far each lifts the words' ink to full, of
 * 112 */
static const unsigned char shine_w[] = { 96, 60, 28 }, shine_a[] = { 64, 80, 112 };

static struct {
    widget_t *win, *img; /* the lock window and its picture (img_screensaver), where it paints */
    /* the song's, in stock's card (view_playinfo), the clock's, the battery percent (stock's own
     * hides with view_timeinfo), and a label holding slide to unlock's words in their language */
    widget_t *card, *cover, *title, *artist, *album, *place, *count;
    widget_t *time, *ampm, *day, *date, *battery, *words;
    void *full; /* the built-in picture lockscreen.c rendered, 0 for none */
    int picture, mode, minute, queue, clock, background, shiny, bare, glass;
    unsigned timer;
    /* slide to unlock: its view, the knob's px along the track, the shine's px along its run and
     * the words' width; a finger on the knob (drag, drag_dx its x less the knob's), and unlocking
     * under way (step) */
    widget_t *slider;
    unsigned rtl[64]; /* the short unlock prompt in visual order, empty for left-to-right text */
    int knob, shine, words_x, words_w, drag, drag_dx, step;
    unsigned wheel_at; /* Wheel Unlocks: the last tick that moved the knob, 0 none since */
    unsigned shine_timer;
    /* the clock held with a queue turns the song's view to the picture's and back (flip): hold
     * while a finger rests there since (hold_x, hold_y); then the veil, a view over everything,
     * covers the old view in the plain ground's colour, the view changes under it (turned), and it
     * lifts off the new one, fade its alpha */
    widget_t *veil;
    int flip, hold, hold_x, hold_y, fade, turned;
    unsigned hold_timer, fade_timer, fade_at;
    /* the ground behind the song, 0xRRGGBB, from the cover of np_art_key() art_key (sampled 0:
     * none, the plain ground then), toned for the half paper; with Background: Blurred Cover, the
     * cover blurred, GL_W x GL_H, made only then and freed with the window */
    unsigned ground, art_key;
    int sampled, resample, paper;
    void *blur;
    /* Glass (lock_glass.c): the pill, 1 when it is of the ground now shown, the clock's
     * shade over the picture, 0 not worked out yet, and the page's colour both were made for */
    void *pill;
    int pill_ok, shade;
    unsigned page;
} gl __attribute__((section(".scratch")));

/* The picture widget goes: nothing here may match a later widget at its address. */
static int forget(void *ctx, event_t *event) {
    (void)event;
    if (ctx != gl.img) return 0;
    gl.win = gl.img = gl.card = gl.cover = gl.title = gl.artist = gl.album = gl.place = 0;
    gl.count = gl.time = gl.ampm = gl.day = gl.date = gl.battery = gl.words = 0;
    gl.slider = gl.veil = 0;
    gl.full = 0;
    gl.wheel_at = 0, gl.knob = gl.drag = gl.step = gl.hold = gl.fade = gl.sampled = 0;
    if (gl.blur) bitmap_destroy(gl.blur);
    gl.blur = 0;
    if (gl.pill) bitmap_destroy(gl.pill);
    gl.pill = 0;
    stop_timer(&gl.timer);
    stop_timer(&gl.shine_timer);
    stop_timer(&gl.hold_timer);
    stop_timer(&gl.fade_timer);
    return 0;
}

/* A face's name for script_face's FONT_*, 0 the system font */
static const char *face_name(int f) {
    return f == FONT_CLASSIC_LIGHT ? "classic-light" : f == FONT_BOLD ? "bold" : (const char *)0;
}
/* A role's face. In Glass only the title and the time keep a theme's bold. */
static int role_face(int role) {
    int f = theme()->font[role];
    return gl.glass && role == ROLE_INFO && f == FONT_BOLD ? FONT_DEFAULT : f;
}
/* A label's face: the theme's for its role (ROLE_NP, ROLE_INFO) at px, else bold, else the system
 * font, for its text in any script (script_face); its "_glance" holds role << 8 | px. */
static void face(widget_t *w) {
    if (!w) return;
    int v = widget_get_prop_int(w, "_glance", 0), px = v & 255;
    int f = script_face(role_face(v >> 8), widget_get_text(w), -1, &px);
    lock_face(w, face_name(f), px);
}
/* A label: its box, role's face at px, side, and the dark half's white at alpha a, which Light
 * Mode turns to the theme's own ink as on its pages (page_label: plain white, not text_ink's final
 * one, which is white in either half). */
static void put(widget_t *w, int x, int y, int ww, int h, int px, int role, const char *align,
                unsigned a) {
    if (!w) return;
    page_label(w, x, y, ww, h, px, "default", 0xffffffu);
    widget_set_prop_str(w, "style:normal:text_align_h", align);
    if (a != 0xff) widget_set_prop_int(w, "style:normal:text_color", (int)(a << 24 | 0xffffffu));
    widget_set_prop_int(w, "_glance", role << 8 | px);
    widget_set_prop_int(w, "_ringnav_box", 0);
    face(w);
}
static widget_t *new_label(widget_t *parent) {
    return label(parent, 0, 0, 10, 10, "s_label_white20c", 20, 0xffffffffu);
}
/* A box filled in a final 0xAARRGGBB (the paint runs with ui_ink_raw on, glance_paint). */
static void box(canvas_t *canvas, int x, int y, int w, int h, unsigned color, unsigned radius) {
    rect_t r = { x, y, w, h };
    fill_box(canvas, &r, (RGBA(color & 0xffffffu) & 0xffffffu) | (color & 0xff000000u), radius);
}

/* The ground behind the song from the playing cover (the lock window's own img_playcover image, as
 * stock loaded it): an 8 x 8 lattice of its pixels, each over the half's paper, averaged and
 * tone()'d; and with Blurred Cover the blur. Once per cover key and half (sync): a cover that
 * can't be read leaves the plain ground until either moves. The decoded cover is let go after. */
static void sample(void) {
    static const unsigned char at[4][4] = BITMAP_RGBA_AT;
    const char *name = gl.cover ? widget_get_prop_str(gl.cover, "image", "") : "";
    gl.sampled = 0;
    if (gl.background == GROUND_PLAIN || !name || !*name) return;
    unsigned bitmap[64]; /* bitmap_t: width @0, height @4, format @14 */
    memset(bitmap, 0, sizeof bitmap);
    /* the player writes every song's cover to the same file: the cached bitmap is the last one's */
    image_manager_unload_bitmap_by_name(image_manager(), name);
    if (widget_load_image(gl.cover, name, bitmap)) return;
    unsigned w = bitmap[0], h = bitmap[1], format = ((unsigned short *)bitmap)[7] - 1u;
    unsigned stride = bitmap_get_line_length(bitmap);
    const unsigned char *data =
        format < 4 && cover_rows(w, h, stride) ? bitmap_lock_buffer_for_read(bitmap) : 0;
    if (data) {
        const unsigned char *o = at[format];
        unsigned paper = flat_page(), sum[3] = { 0 };
        for (unsigned j = 0; j < 8; ++j)
            for (unsigned i = 0; i < 8; ++i) {
                const unsigned char *p =
                    data + h * (2 * j + 1) / 16 * stride + w * (2 * i + 1) / 16 * 4;
                unsigned a = p[o[3]];
                for (int c = 0; c < 3; ++c)
                    sum[c] += (p[o[c]] * a + (paper >> (16 - 8 * c) & 255) * (255 - a)) / 255;
            }
        gl.ground = cover_tone(sum[0] / 64 << 16 | sum[1] / 64 << 8 | sum[2] / 64);
        gl.sampled =
            gl.background != GROUND_BLUR || cover_blur(&gl.blur, data, o, w, h, stride, BLUR_LOCK);
        bitmap_unlock_buffer(bitmap);
    }
    widget_unload_image(gl.cover, bitmap);
}

/* Measure in the face that will draw the line. Glass leaves room for AM/PM and
 * the knob even with a wide card font or a long translation. */
static int measure(canvas_t *canvas, int role, const unsigned *s, unsigned n, int *px, int room) {
    const char *name = face_name(script_face(role_face(role), s, (int)n, px));
    canvas_set_font(canvas, name, (unsigned)*px);
    int w = n ? (int)(canvas_measure_text(canvas, s, n) + 0.5f) : 0;
    if (gl.glass && room > 2 && w > room) {
        *px = *px * (room - 2) / w;
        if (*px < 8) *px = 8;
        canvas_set_font(canvas, name, (unsigned)*px);
        w = (int)(canvas_measure_text(canvas, s, n) + 0.5f);
        if (w > room) w = room;
    }
    return w;
}

/* The time and the date where the mode has them: top left and right, or, with no song and no
 * picture, large in the middle with the date under it; none with Time show off. A digit is about
 * 0.56 of the size wide in stock's face, the colon half that; AM or PM follows the time. The
 * battery percent, when the Battery setting shows one, sits over the weekday, or under the large
 * clock's date. */
static void clock_place(void) {
    static const char *const days[] = { N_("Sunday"),    N_("Monday"),   N_("Tuesday"),
                                        N_("Wednesday"), N_("Thursday"), N_("Friday"),
                                        N_("Saturday") };
    int buf[11];
    const int *now = clock_now(buf), *tm = gl.clock ? now : 0;
    int hour = now ? now[2] : 0, min = now ? now[1] : 0, h12 = !g_time24h_flag;
    char s[64];
    tk_snprintf(s, sizeof s, now ? "%d:%02d" : "--:--", h12 ? (hour + 11) % 12 + 1 : hour, min);
    if (gl.time) widget_set_text_utf8(gl.time, gl.clock ? s : "");
    if (gl.ampm) widget_set_text_utf8(gl.ampm, !tm || !h12 ? "" : hour < 12 ? tr("AM") : tr("PM"));
    int big = gl.mode == GL_CLOCK, px = big ? LOOK.big_px : LOOK.time_px;
    int apx = big ? G.big_ampm_px : G.ampm_px, digits = (int)strlen(s) - 1;
    int tw = now ? digits * px * 56 / 100 + px * 28 / 100 : px * 2;
    int pm = h12 ? (apx * 10 + 40) / 7 : 0; /* AM or PM's room */
    canvas_t *canvas = gl.glass && gl.time && gl.clock ? widget_get_canvas(gl.time) : (void *)0;
    if (canvas) {
        const unsigned *time = widget_get_text(gl.time);
        int room = (big ? GL_W - 8 : G.right - G.x - 110) - (pm ? pm + 6 : 0);
        int own = measure(canvas, ROLE_NP, time, wide_len(time), &px, room - 2);
        if (own) tw = own + 2;
    }
    const char *month = tm ? tr(time_months[tm[4] % 12]) : "";
    /* the date's order: a language puts its day first by translating "MD" as "DM" */
    int dm = *tr("MD") == 'D';
    if (big) {
        int x = (GL_W - tw - (pm ? pm + 6 : 0)) / 2;
        put(gl.time, x - 4, LOOK.big_y, tw + 8, px + 8, px, ROLE_NP, "center", 0xff);
        put(gl.ampm, x + tw + 6, LOOK.big_ampm_y, pm + 4, apx + 4, apx, ROLE_INFO, "left", 0xff);
        if (tm && dm)
            tk_snprintf(s, sizeof s, "%s, %d %s", tr(days[tm[6] % 7]), tm[3], month);
        else if (tm)
            tk_snprintf(s, sizeof s, "%s, %s %d", tr(days[tm[6] % 7]), month, tm[3]);
        if (gl.day) widget_set_text_utf8(gl.day, tm ? s : "");
        if (gl.date) widget_set_text_utf8(gl.date, "");
        put(gl.day, 0, LOOK.big_day_y, GL_W, LOOK.big_day_px + 8, LOOK.big_day_px, ROLE_INFO,
            "center", GL_DAY_A);
        put(gl.date, 0, 0, 1, 1, LOOK.date_px, ROLE_INFO, "right", 0xff);
        put(gl.battery, 0, LOOK.big_day_y + LOOK.big_day_px + 10, GL_W, LOOK.date_px + 5,
            LOOK.date_px, ROLE_INFO, "center", GL_DAY_A);
    } else {
        put(gl.time, G.x, LOOK.time_y, tw + 8, px + 8, px, ROLE_NP, "left", 0xff);
        put(gl.ampm, G.x + tw + 6, LOOK.ampm_y, pm + 4, apx + 5, apx, ROLE_INFO, "left", 0xff);
        if (gl.day) widget_set_text_utf8(gl.day, tm ? tr(days[tm[6] % 7]) : "");
        if (tm && dm)
            tk_snprintf(s, sizeof s, "%d %s", tm[3], month);
        else if (tm)
            tk_snprintf(s, sizeof s, "%s %d", month, tm[3]);
        if (gl.date) widget_set_text_utf8(gl.date, tm ? s : "");
        int left = G.right - 170, end = G.x + tw + (pm ? pm + 6 : 0) + 8;
        if (gl.glass && end > left) left = end;
        put(gl.day, left, LOOK.date_y, G.right - left, LOOK.date_px + 5, LOOK.date_px, ROLE_INFO,
            "right", 0xff);
        put(gl.date, left, LOOK.date_y + LOOK.date_gap, G.right - left, LOOK.date_px + 5,
            LOOK.date_px, ROLE_INFO, "right", 0xff);
        put(gl.battery, G.right - 170, LOOK.date_y - LOOK.date_gap, 170, LOOK.date_px + 5,
            LOOK.date_px, ROLE_INFO, "right", GL_TEXT_A);
    }
    if (gl.battery) { /* put wrote it white: sync's lock_battery_ink looks again */
        widget_set_visible(gl.battery, ipod_battery() != 0, 0);
        widget_set_prop_int(gl.battery, "_charging", 0);
    }
    gl.minute = now ? hour * 60 + min : -1;
}

/* A label's text, written only when it changed (each second while a song plays), so a marquee
 * keeps its rests at either end. */
static void retext(widget_t *w, const char *want) {
    if (w && text_differs(w, want)) widget_set_text_utf8(w, want);
}
/* The song's own lines: the album, how far in, and its place in the queue. */
static void song_lines(void) {
    char s[64];
    unsigned pos = 0, n = 0;
    void *r = queue_now(&pos, &n);
    const char *album = r ? now_tag(r, REC_ALBUM) : 0;
    retext(gl.album, album && strcmp(album, "(null)") ? album : "");
    int sec = 0, total = 0;
    player_playtime_and_length(&sec, &total); /* Now Playing's: a CUE track's own, not its file's */
    if (sec < 0) sec = 0;
    if (total < 0) total = 0;
    tk_snprintf(s, sizeof s, "%d:%02d / %d:%02d", sec / 60, sec % 60, total / 60, total % 60);
    retext(gl.place, s);
    if (n)
        tk_snprintf(s, sizeof s, tr("%u of %u"), playback_place(pos) + 1, n);
    else
        *s = 0;
    retext(gl.count, s);
}

/* What the screen shows now: the song with a queue (stock shows its card then) unless flipped,
 * else the chosen picture, else the clock large. The picture's view shows only the picture (or
 * the clock) and the slider. A change lays the clock out again and repaints. */
static void sync(int force) {
    if (!gl.img) return;
    unsigned pos = 0, n = 0;
    queue_now(&pos, &n);
    int queue = gl.card && n > 0, song = queue && !gl.flip;
    if (!queue) gl.flip = 0; /* nothing to flip from */
    if (gl.card && widget_get_visible(gl.card) != song) widget_set_visible(gl.card, song, 0);
    if (queue != gl.queue) gl.queue = queue, force = 1;
    int mode = song ? GL_SONG : gl.picture ? GL_PICTURE : GL_CLOCK;
    int buf[11];
    const int *tm = clock_now(buf);
    int minute = tm ? tm[2] * 60 + tm[1] : -1, changed = force || mode != gl.mode;
    gl.mode = mode;
    if (changed || minute != gl.minute) clock_place();
    /* stock's battery percent, which it still writes in its hidden view_timeinfo, in the bar's
     * charging colour while it charges, at clock_place's alpha */
    widget_t *stock_battery = gl.win ? widget_lookup(gl.win, "label_battery", 1) : 0;
    char pct[16];
    if (stock_battery && !widget_get_text_utf8(stock_battery, pct, sizeof pct))
        retext(gl.battery, pct);
    lock_battery_ink(gl.battery, mode == GL_CLOCK ? GL_DAY_A : GL_TEXT_A);
    if (song) {
        /* another song, or its cover file written since (np_art_key holds the file's size and
         * time): every song's cover shares one file name, so the ground is sampled again; and
         * when the half turned under the window (Light Mode's Auto): the ground is toned for its
         * half, and a label's ink turns with the half as it paints. A key of 0 (the player still
         * parsing the new song's cover, its file deleted) keeps the last ground, as the window
         * keeps the last cover; stock's new cover then sets resample */
        unsigned key = np_art_key();
        int paper = ipod_light(); /* a card theme has a page in either half */
        if (gl.resample || (key && key != gl.art_key) || paper != gl.paper) {
            gl.art_key = key, gl.paper = paper, gl.resample = 0, changed = 1;
            sample();
        }
        song_lines();
    }
    if (changed) gl.pill_ok = gl.shade = 0, widget_invalidate_force(gl.win, 0);
}

/* The shine that crosses slide to unlock (Classic and Glass): a step of GL_SHINE_STEP px
 * each GL_SHINE_MS while the screen is lit, only the words under a band, or just left by one,
 * repainted. It stops with the screen, and glance_poll starts it again. */
static int shine_lit(int at) {
    int mid = at - GL_SHINE_FROM, half = shine_w[0] / 2;
    return mid + half > 0 && mid - half < gl.words_w;
}
static int shine(const void *info) {
    (void)info;
    if (!g_backlight_status || !gl.slider) {
        gl.shine_timer = 0;
        return 0; /* RET_OK: a timer's end */
    }
    int was = gl.shine;
    gl.shine = (gl.shine + GL_SHINE_STEP) % GL_SHINE_RUN;
    int half = shine_w[0] / 2, l = was - GL_SHINE_FROM - half, r = gl.shine - GL_SHINE_FROM + half;
    if (l < 0) l = 0;
    if (r > gl.words_w || gl.shine < was) r = gl.words_w;
    rect_t part = { gl.words_x + l, 0, r - l, G.track_h };
    if (gl.glass && !gl.pill_ok)
        widget_invalidate_force(gl.slider, 0); /* the glass waits for a paint of all of it */
    else if (r > l && (shine_lit(was) || shine_lit(gl.shine)))
        widget_invalidate_force(gl.slider, &part);
    return 8; /* RET_REPEAT */
}

/* A look each second with the screen lit. With it dark the timer stops, for the battery, and
 * glance_poll starts it again at the first loop pass lit. */
static int tick(const void *info) {
    (void)info;
    if (gl.wheel_at && !gl.step && !gl.drag &&
        (!g_backlight_status || time_now_ms() - gl.wheel_at >= GL_WHEEL_REST)) {
        gl.wheel_at = 0, gl.knob = 0; /* the wheel stopped short: a pocket's nudges never add up */
        if (gl.slider) widget_invalidate_force(gl.slider, 0);
    }
    if (!g_backlight_status || !gl.img) {
        gl.timer = 0;
        return 0; /* RET_OK: a timer's end */
    }
    sync(0);
    return 8; /* RET_REPEAT */
}
/* info_poll's, each loop pass: each timer looked at on its own, as a lock window opens with the
 * screen still dark, and the shine's first step can end it while the slower tick lives on. */
void glance_poll(void) {
    if (!gl.img || !g_backlight_status) return;
    if (gl.shiny && !gl.shine_timer && !pod_value(POD_REDUCE_MOTION))
        rearm(&gl.shine_timer, shine, GL_SHINE_MS);
    if (gl.timer) return;
    sync(0);
    rearm(&gl.timer, tick, 1000);
}

/* lockscreen_init under At a Glance, after stock built the window: img its picture, picture 1 for
 * the user's own or a built-in but Black, full the built-in's rendering. Stock's clocks, battery,
 * shade and slide hint hide (a label of its own shows stock's percent); its song card (stock shows
 * it only with a queue) takes the screen's width under the time; the time, date, the song's other
 * lines, the slider and the flip's veil are added. Time show off (stock's init hid view_timeinfo)
 * leaves the clock out. The flip stays for the next lock. No Slider, with Return or the wheel
 * to unlock, hides the slider and no finger moves its knob; the song's card grows into its room,
 * the cover GL_BARE_COVER square. With neither, the flat slider shows. */
void glance_init(widget_t *win, widget_t *img, int picture, void *full) {
    static const char *const hidden[] = { "view_timeinfo", "clock_time",  "clock_date",
                                          "label_battery", "img_battery", "pgbar_battery",
                                          "view_shade",    "img_slide" };
    widget_t *info = widget_lookup(win, "view_timeinfo", 1);
    gl.clock = !info || widget_get_visible(info);
    for (unsigned i = 0; i < sizeof hidden / sizeof *hidden; ++i) {
        widget_t *w = widget_lookup(win, hidden[i], 1);
        if (w) widget_set_visible(w, 0, 0);
    }
    gl.win = win, gl.img = img, gl.picture = picture, gl.full = full;
    int style = pod_value(POD_LOCKSLIDER);
    gl.background = pod_value(POD_LOCKGROUND), gl.glass = style == GLANCE_GLASS;
    gl.shiny = style == GLANCE_CLASSIC || gl.glass;
    gl.bare = style == GLANCE_NO_SLIDER && (pod_value(POD_LOCKRETURN) || pod_value(POD_LOCKWHEEL));
    int grow = gl.bare ? GL_BARE_COVER - G.cover_px : 0;
    widget_on(img, EVT_DESTROY, forget, img);
    widget_t *top = P(img, W_PARENT), *card = widget_lookup(win, "view_playinfo", 1);
    gl.card = card;
    gl.cover = widget_lookup(win, "img_playcover", 1);
    gl.title = widget_lookup(win, "scrlabel_title", 1);
    gl.artist = widget_lookup(win, "scrlabel_artist", 1);
    gl.album = gl.place = gl.count = 0;
    if (card) {
        widget_move_resize(card, 0, gl.bare ? GL_BARE_CARD_Y : G.card_y, GL_W, G.card_h + grow);
        widget_set_prop_int(card, "style:normal:bg_color", 0);
        widget_set_prop_int(card, "style:normal:round_radius", 0);
        gl.album = new_label(card), gl.place = new_label(card), gl.count = new_label(card);
    }
    if (gl.cover) { /* square: stock rounds this one */
        widget_move_resize(gl.cover, G.x, G.cover_y, G.cover_px + grow, G.cover_px + grow);
        widget_set_prop_int(gl.cover, "style:normal:round_radius", 0);
        widget_set_prop_int(gl.cover, "style:pressed:round_radius", 0);
        widget_set_prop_int(gl.cover, "style:selected:round_radius", 0);
    }
    int tx = G.text_x + grow, tw = G.right - tx, py = LOOK.place_y + grow;
    /* Keep each box at least as tall as its font. Place and count sit at opposite ends. */
    put(gl.title, tx, LOOK.title_y, tw, LOOK.title_px + 6, LOOK.title_px, ROLE_NP, "left", 0xff);
    put(gl.artist, tx, LOOK.artist_y, tw, LOOK.artist_px + 6, LOOK.artist_px,
        gl.glass ? ROLE_INFO : ROLE_NP, "left", 0xff);
    put(gl.album, tx, LOOK.album_y, tw, gl.glass ? 25 : 22, LOOK.album_px, ROLE_INFO, "left",
        GL_TEXT_A);
    int width = gl.glass ? (tw - 3) / 2 : 90;
    put(gl.place, tx, py, width, 22, LOOK.place_px, ROLE_INFO, "left", GL_TEXT_A);
    put(gl.count, G.right - width, py, width, 22, LOOK.place_px, ROLE_INFO, "right", GL_TEXT_A);
    gl.time = new_label(top), gl.ampm = new_label(top), gl.day = new_label(top);
    gl.date = new_label(top), gl.battery = new_label(top);
    gl.slider = widget_factory_create_widget(widget_factory(), "view", top, G.x, G.track_y,
                                             G.right - G.x, G.track_h);
    if (gl.slider && gl.bare) widget_set_visible(gl.slider, 0, 0);
    gl.words = gl.slider ? new_label(gl.slider) : 0; /* the words' text alone: the slider draws */
    gl.rtl[0] = 0;
    if (gl.words) {
        widget_set_text_utf8(gl.words, tr("slide to unlock"));
        widget_set_visible(gl.words, 0, 0);
        /* Shape once on opening. The track and every band of shine draw the same text. */
        const unsigned *s = widget_get_text(gl.words);
        unsigned n = wide_len(s);
        if (n < sizeof gl.rtl / sizeof *gl.rtl && bidi_visual(s, n, gl.rtl)) gl.rtl[n] = 0;
    }
    /* the flip's veil, over everything, last: it takes no touch */
    gl.veil = widget_factory_create_widget(widget_factory(), "view", top, 0, 0, GL_W, GL_H);
    if (gl.veil) widget_set_sensitive(gl.veil, 0);
    /* gl.flip stays: the view the clock's hold left is the next lock's, until demo restarts */
    gl.wheel_at = 0, gl.knob = gl.shine = gl.words_w = gl.drag = gl.step = gl.hold = gl.fade = 0;
    gl.mode = -1, gl.queue = -1, gl.resample = 1;
    if (gl.shiny && !pod_value(POD_REDUCE_MOTION)) rearm(&gl.shine_timer, shine, GL_SHINE_MS);
    sync(1);
    rearm(&gl.timer, tick, 1000);
}

/* The lock window's cover changed (lockscreen_cover, stock's same file name): the ground is the
 * old cover's, sampled again from this one. */
void glance_cover(widget_t *cover) {
    if (!gl.img || cover != gl.cover) return;
    gl.resample = 1;
    sync(1);
}

/* The picture: behind the song, Background's ground (the plain ground while the cover can't be
 * read); without one the built-in or the user's own picture (stock drew that) with a flat band
 * behind the clock in the plain ground's colour, or the plain ground. Each label's face first, for
 * the text it has now. */
static void paint_picture(canvas_t *canvas) {
    widget_t *const labels[] = { gl.title, gl.artist, gl.album, gl.place, gl.count,
                                 gl.time,  gl.ampm,   gl.day,   gl.date,  gl.battery };
    int r[4] = { 0, 0, GL_W, GL_H };
    unsigned plain = flat_page();
    if (gl.page != plain) gl.page = plain, gl.pill_ok = gl.shade = 0; /* the half turned */
    /* stock shows its card again at each song it loads: off before it paints over another view,
     * not at the next look */
    if (gl.card && gl.mode != GL_SONG && widget_get_visible(gl.card))
        widget_set_visible(gl.card, 0, 0);
    for (unsigned i = 0; i < sizeof labels / sizeof *labels; ++i) face(labels[i]);
    if (gl.mode == GL_SONG && gl.sampled && gl.background == GROUND_BLUR && gl.blur)
        canvas_draw_image(canvas, gl.blur, r, r);
    else if (gl.mode == GL_PICTURE && gl.full)
        canvas_draw_image(canvas, gl.full, r, r);
    else if (gl.mode != GL_PICTURE)
        box(canvas, 0, 0, GL_W, GL_H,
            0xff000000u | (gl.mode == GL_SONG && gl.sampled ? gl.ground : plain), 0);
    if (gl.mode == GL_PICTURE) {
        /* Show Time off: only the battery percent's line stays, with as much room under it as
         * above (put()'s box in clock_place), or no band when the percent isn't shown */
        int h = GL_BAND_H;
        if (!gl.clock)
            h = gl.battery && widget_get_visible(gl.battery)
                    ? 2 * (LOOK.date_y - LOOK.date_gap) + LOOK.date_px + 5
                    : 0;
        if (h && gl.glass)
            lock_shade(canvas, &gl.shade, ipod_light(), h * GL_SHADE_H / GL_BAND_H);
        else if (h)
            box(canvas, 0, 0, GL_W, h,
                (unsigned)(ipod_paper() ? GL_BAND_A_L : GL_BAND_A) << 24 | plain, 0);
    }
}

/* The slider. Flat: its track the labels' ink at GL_TRACK_A, the knob where
 * the finger has it in the theme's "on" colour with a plain arrow, the words right of the knob's
 * rest in the ink, fading as the knob leaves. Classic, alike in every theme and either
 * half: a white rim round a see-through
 * black track, a grey two-tone knob with a grey arrow, the words white, and the shine: the same
 * words brighter inside its bands, the innermost brightest, on the words alone. Glass, the larger
 * layout: lock_glass.c's pill, its own knob, and Classic's shine on the ink. */
static void paint_slider(canvas_t *canvas) {
    const unsigned *words = gl.rtl[0] ? gl.rtl : gl.words ? widget_get_text(gl.words) : 0;
    int pale = ipod_light();
    unsigned n = wide_len(words), ink = flip_if(pale, 0xffffffu), on = flat_on();
    int tw = G.right - G.x, th = G.track_h, kw = LOOK.knob_w, kh = LOOK.knob_h;
    int x = G.knob_in + gl.knob, y = (th - kh) / 2;
    if (gl.glass) {
        gl.pill_ok = lock_glass(&gl.pill, canvas, tw, th, !gl.pill_ok, gl.mode == GL_PICTURE, pale);
    } else if (gl.shiny) {
        box(canvas, 0, 0, tw, th, 51u << 24 | 0xffffffu, 11); /* its rim */
        box(canvas, 1, 1, tw - 2, th - 2, 48u << 24, 10);
        box(canvas, x, y, kw, kh, 0xff8a8a8au, 8);
        box(canvas, x + 1, y + 1, kw - 2, kh - 2, 0xfff4f4f4u, 7);
        box(canvas, x + 2, y + kh / 2, kw - 4, kh / 2 - 2, 0xffd6d6d6u, 6);
        box(canvas, x + 2, y + kh / 2, kw - 4, 6, 0xffd6d6d6u, 0);
        ink = 0xffffffu;
    } else {
        box(canvas, 0, 0, tw, th, GL_TRACK_A << 24 | ink, (unsigned)th / 2);
        box(canvas, x, y, kw, kh, 0xff000000u | on, (unsigned)kh / 2);
    }
    int fade = gl.knob >= GL_WORDS_FADE ? 0 : 255 - gl.knob * 255 / GL_WORDS_FADE;
    unsigned color = (unsigned)I(P(canvas, CANVAS_LCD), LCD_TEXT_COLOR), c = RGBA(ink) & 0xffffffu;
    int px = LOOK.words_px;
    int room = G.knob_in + kw + 2;
    int text = measure(canvas, ROLE_INFO, words, n, &px, tw - room - G.knob_in);
    int tx = room + (tw - room - G.knob_in - text) / 2, ty = (th - px) / 2;
    gl.words_x = tx, gl.words_w = text;
    if (fade && n) {
        canvas_set_text_color(
            canvas, (unsigned)((gl.glass ? GL_GLASS_WORDS_A : GL_WORDS_A) * fade / 255) << 24 | c);
        canvas_draw_text(canvas, words, n, tx, ty);
        int at = tx - GL_SHINE_FROM + gl.shine; /* the shine's middle; past the words it rests */
        for (unsigned b = 0; gl.shiny && b < sizeof shine_w; ++b) {
            int bw = shine_w[b], bx = at - bw / 2, old[4], clip[4];
            if (bx < tx) bw -= tx - bx, bx = tx;
            if (bx + bw > tx + text) bw = tx + text - bx;
            if (bw <= 0 || !clip_within(canvas, old, clip, I(canvas, CANVAS_X) + bx,
                                        I(canvas, CANVAS_Y), bw, th))
                continue;
            canvas_set_clip_rect(canvas, clip);
            canvas_set_text_color(canvas, (shine_a[b] * (unsigned)fade / 255) << 24 | c);
            canvas_draw_text(canvas, words, n, tx, ty);
            canvas_set_clip_rect(canvas, old);
        }
    }
    stock_canvas_set_text_color(canvas, color);
    int cx = x + kw / 2, cy = y + kh / 2;
    if (gl.glass) {
        lock_glass_knob(canvas, x, y, kw, kh);
        return;
    }
    if (gl.shiny) { /* a shaft and a head */
        box(canvas, cx - 14, cy - 3, 16, 6, 0xff6b6b6bu, 0);
        for (int i = 0; i < 10; ++i)
            box(canvas, cx + 2 + i, cy - 9 + i, 1, 19 - 2 * i, 0xff6b6b6bu, 0);
        return;
    }
    unsigned arrow = 0xff000000u | flat_over(on);
    box(canvas, cx - 12, cy - 2, 14, 4, arrow, 0);
    for (int i = 0; i < 8; ++i) box(canvas, cx + 2 + i, cy - 7 + i, 1, 15 - 2 * i, arrow, 0);
}

/* lockscreen_paint, for every widget: 1 when w is one of At a Glance's and painted here. The veil
 * is the flip's cover, the plain ground at its alpha, over the whole window. */
int glance_paint(widget_t *w, canvas_t *canvas) {
    if (!w || !gl.img || (w != gl.img && w != gl.slider && w != gl.veil)) return 0;
    void *lcd = canvas ? P(canvas, CANVAS_LCD) : 0;
    if (!lcd) return 1;
    unsigned fill = (unsigned)I(lcd, LCD_FILL_COLOR);
    unsigned raw = ui_ink_raw(1); /* every colour here is final */
    if (w == gl.img)
        paint_picture(canvas);
    else if (w == gl.slider)
        paint_slider(canvas);
    else if (gl.fade > 0) { /* stock's setter: Light Mode's ink held off */
        unsigned a = (unsigned)(gl.fade > 255 ? 255 : gl.fade) << 24;
        bar_rect(canvas, (RGBA(flat_page()) & 0xffffffu) | a, 0, 0, GL_W, GL_H);
    }
    ui_ink_raw(raw);
    stock_canvas_set_fill_color(canvas, fill);
    return 1;
}

/* The flip, a step each 16 ms: the veil covers the old view over GL_FADE_MS, the view turns once
 * when it is whole, and the veil lifts off the new one over GL_FADE_MS. Never the window's own
 * opacity, which let the page under the lock window show through. */
static int fade_step(const void *info) {
    unsigned t = time_now_ms() - gl.fade_at;
    (void)info;
    if (!gl.img || !gl.veil) {
        gl.fade_timer = 0, gl.fade = 0;
        return 0; /* RET_OK: a timer's end */
    }
    if (t >= GL_FADE_MS && !gl.turned) { /* the turn, once, when whole, however late the step */
        gl.turned = 1;
        gl.flip = !gl.flip;
        sync(1);
    }
    if (t < GL_FADE_MS)
        gl.fade = (int)(t * 255 / GL_FADE_MS);
    else if (t < 2 * GL_FADE_MS)
        gl.fade = 255 - (int)((t - GL_FADE_MS) * 255 / GL_FADE_MS);
    else {
        gl.fade = 0;
        gl.fade_timer = 0;
        widget_invalidate_force(gl.win, 0);
        return 0;
    }
    widget_invalidate_force(gl.win, 0);
    return 8; /* RET_REPEAT */
}
/* The clock held GL_HOLD_MS with a queue: the other view, through the veil. */
static int turn(const void *info) {
    (void)info;
    gl.hold_timer = 0;
    if (!gl.hold || !gl.img || gl.queue != 1) return 0;
    gl.hold = 0;
    if (!gl.veil || pod_value(POD_REDUCE_MOTION)) { /* no veil: the turn alone */
        gl.flip = !gl.flip;
        sync(1);
        return 0;
    }
    gl.fade_at = time_now_ms();
    gl.turned = 0;
    gl.fade = 1;
    rearm(&gl.fade_timer, fade_step, 16);
    return 0;
}
/* Unlock: stock's own handler for its lock window's slide (saver_unlock: it ends the window's timer
 * and closes it, and the window's close clears g_lockscreen_pageflag), called a moment after the
 * touch, outside its dispatch. */
static int unlock(const void *info) {
    (void)info; /* a timer hands its own record, not the context */
    if (gl.win) saver_unlock(gl.win, (void *)0);
    return 0; /* RET_OK: this timer's end */
}

/* lockscreen_input, for a wheel tick with Wheel Unlocks on: 1 when At a Glance's lock window is in
 * front with the screen lit, and stock never sees the tick, so it opens no volume panel; 0 for
 * Default's window, a prompt over it, or the screen dark (the wheel is the volume there, as ever).
 * Each tick's key-down moves the knob a step, forward on Next and back on Prev, sized so the
 * GL_WHEEL_TICKS-th forward tick passes GL_DONE and unlocks as a slide let go there does. Short of
 * it, the one-second tick puts the knob back GL_WHEEL_REST after the last tick (up to a second
 * later). Every tick taken holds the screen on, as stock's own keys do. */
int glance_wheel(widget_t *wm, unsigned type, unsigned key) {
    if (!gl.img || !gl.slider || !g_backlight_status || window_manager_get_top_window(wm) != gl.win)
        return 0;
    reset_poweroptions_timer(1, 1, 1);
    if (type != EVT_KEY_DOWN || gl.step || gl.drag) return 1;
    int travel = GL_TRAVEL, done = travel * GL_DONE / 1000;
    int at = gl.knob + (key == KEY_NEXT ? 1 : -1) * (done / GL_WHEEL_TICKS + 1);
    gl.knob = at < 0 ? 0 : at > travel ? travel : at;
    unsigned t = (unsigned)time_now_ms();
    gl.wheel_at = t ? t : 1; /* 0 is none */
    if (gl.knob >= done) gl.knob = travel, gl.step = 1, timer_add(unlock, (void *)0, GL_OPEN_MS);
    widget_invalidate_force(gl.slider, 0);
    return 1;
}

#define GL_POINTER_MOVE 0x101 /* the window manager's move; EVT_POINTER_FIRST is its down */
/* lockscreen_input, for a pointer event with the lock screen up: 1 when At a Glance's lock window,
 * or the volume panel over it (lockscreen_input closed it on the down), is in front, and stock
 * never sees it; 0 for anything else, a prompt over the lock screen (Shut Down?) or Default's
 * window. Every touch taken holds the screen on, as stock's own touches do. Only the knob takes a
 * finger, within GL_GRAB px of it: it follows the finger along the track, springs back when let go
 * short of GL_DONE per mille of its travel, and past it unlocks. The clock held GL_HOLD_MS with a
 * queue flips the view; a finger moving GL_HOLD_SLOP px lets it go. The slider repaints only when
 * the knob, the drag or the hold changed. */
int lockscreen_touch(widget_t *wm, event_t *e, unsigned type) {
    if (!gl.img || !gl.slider || !e) return 0;
    widget_t *front = window_manager_get_top_window(wm);
    if (front != gl.win &&
        (!front || tk_strcmp(widget_get_prop_str(front, "name", ""), "volume_dialog")))
        return 0;
    reset_poweroptions_timer(1, 1, 1);
    if (gl.step) return 1; /* unlocking */
    /* an input event's place is the panel's, a quarter turn from the screen's: x up the screen
     * from its bottom edge, y across it */
    int x = I(e, EVENT_Y), y = GL_H - 1 - I(e, EVENT_X);
    int travel = GL_TRAVEL;
    int was = gl.knob, drag = gl.drag, hold = gl.hold;
    if (type == EVT_POINTER_FIRST) {
        int kx = G.x + G.knob_in + gl.knob, ky = G.track_y + (G.track_h - LOOK.knob_h) / 2;
        gl.drag = !gl.bare && x >= kx - GL_GRAB && x < kx + LOOK.knob_w + GL_GRAB &&
                  y >= ky - GL_GRAB && y < ky + LOOK.knob_h + GL_GRAB;
        gl.drag_dx = x - kx;
        /* the clock, top left, or large in the middle with no picture */
        gl.hold = !gl.drag && gl.queue == 1 &&
                  (gl.mode == GL_CLOCK ? y >= G.big_hold_y && y < G.big_hold_y + G.big_hold_h
                                       : x < G.hold_w && y < G.hold_h);
        gl.hold_x = x, gl.hold_y = y;
        stop_timer(&gl.hold_timer);
        if (gl.hold) gl.hold_timer = timer_add(turn, (void *)0, GL_HOLD_MS);
    } else if (type == GL_POINTER_MOVE && gl.hold) {
        int dx = x - gl.hold_x, dy = y - gl.hold_y;
        if (dx > GL_HOLD_SLOP || -dx > GL_HOLD_SLOP || dy > GL_HOLD_SLOP || -dy > GL_HOLD_SLOP)
            gl.hold = 0;
    } else if (type == GL_POINTER_MOVE && gl.drag) {
        int at = x - gl.drag_dx - G.x - G.knob_in;
        gl.knob = at < 0 ? 0 : at > travel ? travel : at;
    } else if (type != GL_POINTER_MOVE) {
        /* up, or the touch was lost: either way a knob past done is a slide meant */
        int done = gl.drag && gl.knob >= travel * GL_DONE / 1000;
        gl.hold = 0;
        stop_timer(&gl.hold_timer);
        gl.drag = 0;
        gl.knob = done ? travel : 0;
        if (done) gl.step = 1, timer_add(unlock, (void *)0, GL_OPEN_MS);
    }
    if (gl.knob != was || gl.drag != drag || gl.hold != hold) widget_invalidate_force(gl.slider, 0);
    return 1;
}
