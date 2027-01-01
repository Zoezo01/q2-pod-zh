/* A card app as Now Playing's source (docs/internals.md#now-playing-sources): one whose q2app holds
 * source=1 plays its own sound through q2video -s and says what plays in its status file. One
 * source at a time, the last to start playing: while it plays it holds
 * standby, auto power-off and the DAC, and the media keys are its until local music, a station or a
 * game with the sound takes the output (media_yield). Its Now Playing has the app's name on top, or
 * is Classic's (stream_ipod), opened by a nowplaying row. The
 * same page shows a station of an app's list (URL mode, station.c) while it has the keys, with a
 * heart for it. */
#include "navigation.h"

#define SRC_YIELD_MS 1500  /* the output waits at most this long for the source to let it go */
#define SRC_ALIVE_MS 10000 /* while it plays, its socket is checked this often */
#define SRC_ART "/tmp/q2src.jpg" /* the cover at the page's size */
#define SRC_STEP_MS 5000         /* a scrub's wheel tick, as Now Playing's */

/* A source as last read. slot: its app's slot + 1, 0 none; playing: its file says so; local:
 * something else took the output since it started, so it isn't the owner. codec holds a
 * station's error too (station_now). */
typedef struct {
    int slot, sock, playing, paused, local;
    unsigned alive_at, duration, position, cover;
    unsigned long long at;
    char id[16], track[64], title[256], artist[256], album[256], codec[128], bitrate[16];
} src_t;
/* src: the app's; sta: station.c's station as the page last read it */
static src_t src __attribute__((section(".scratch"))), sta __attribute__((section(".scratch")));

static unsigned outs[APPS_MAX] __attribute__((section(".scratch"))); /* each .out's hash | 1 */
/* Each app told to stop or found dead must leave playing before it can take the output again. */
static unsigned char gave[APPS_MAX] __attribute__((section(".scratch")));

/* A source app's Now Playing, built (stream_page) and painted (stream_paint) */
typedef struct {
    widget_t *page, *info, *msg, *art, *bar, *glyph, *title, *artist, *album, *elapsed, *remain,
        *note;
} stream_page_t;

/* The page, while open: slot and name its app's; station: the name station_now gave while it
 * shows the station, else 0; faved: station_session + 1 when the heart was set. */
static struct {
    stream_page_t n; /* the page's widgets (stream_page) */
    widget_t *top, *detail, *heart;
    unsigned timer, leave, shown, length, bar_drawn, playing, art_key, art_left, faved;
    unsigned press, press_at, scrub_at;    /* scrub: Centre's double press (source_key) */
    unsigned scrub_track;                  /* the track_key it began on */
    int slot, ipod, seek, scrub, scrub_ms; /* seek: its q2app's seek=1 */
    char name[32];
    const char *station;
} ui __attribute__((section(".scratch")));

static void path_of(const char *id, const char *ext, char *out, unsigned n) {
    tk_snprintf(out, n, "/tmp/q2-%s%s", id, ext);
}

static void tell(const char *id, const char *c) {
    char path[48];
    path_of(id, ".sock", path, sizeof path);
    dgram_send(&src.sock, path, c, 1); /* MSG_DONTWAIT: nobody reading never blocks */
}

/* The socket at path takes a connection (nothing sent): an app's own, since a crashed app leaves
 * its file saying playing, and its sink's while q2video -s has the device. */
static int answers(const char *path) {
    struct unix_addr to = { 1, { 0 } };
    tk_snprintf(to.path, sizeof to.path, "%s", path);
    int fd = socket(1, 1, 0), ok = fd < 0 || !connect(fd, &to, sizeof to); /* AF_UNIX, SOCK_DGRAM */
    if (fd >= 0) close(fd);
    return ok;
}

static int alive(const char *id) {
    char path[48];
    path_of(id, ".sock", path, sizeof path);
    return answers(path);
}

static void drop(void) {
    int sock = src.sock;
    memset(&src, 0, sizeof src);
    src.sock = sock;
}

/* The output for the app's q2video -s, written aside and renamed when it changes, whether it plays
 * or not: output_device's device and volume, the headphone DAC as plughw:0,0 with an h volume (the
 * DAC applies it). The source's running sink gets v and the volume. */
static void output(int slot, const char *id) {
    char vol[5], out[24], path[48], tmp[52], v[2] = { 'v', (char)headset_gain() };
    const char *dev = output_device(vol);
    tk_snprintf(out, sizeof out, "%s %s%s\n", dev ? dev : "plughw:0,0", dev ? "" : "h", vol);
    unsigned h = fnv(FNV_SEED, (const unsigned char *)out) | 1;
    if (h == outs[slot]) return;
    path_of(id, ".out", path, sizeof path);
    path_of(id, ".out.tmp", tmp, sizeof tmp);
    if (!blob_io(path, tmp, out, (unsigned)strlen(out), 1)) return; /* /tmp full: the next poll's */
    outs[slot] = h;
    if (src.slot == slot + 1 && source_status()) dgram_send(&src.sock, SINK_SOCK, v, 2);
}

/* A status file's state and track into s. */
static void parse(src_t *s, const char *raw) {
    char state[12];
    field(raw, "state", state, sizeof state);
    s->playing = !strcmp(state, "playing"), s->paused = !strcmp(state, "paused");
    field(raw, "track", s->track, sizeof s->track);
    field(raw, "title", s->title, sizeof s->title);
    field(raw, "artist", s->artist, sizeof s->artist);
    field(raw, "album", s->album, sizeof s->album);
    field(raw, "codec", s->codec, sizeof s->codec);
    field(raw, "bitrate", s->bitrate, sizeof s->bitrate);
    s->duration = (unsigned)number(raw, "duration");
    s->position = (unsigned)number(raw, "position");
    s->at = number(raw, "at");
    if (!s->at) s->at = now_ms(); /* none: position is as of this read */
    s->cover = (unsigned)number(raw, "cover");
}

static int quiet(const char *state) {
    return !strcmp(state, "paused") || !strcmp(state, "stopped") || !strcmp(state, "none");
}

/* poll_one, every ADDON_POLL_MS, for each app with source=1: raw its status file as poll_one read
 * it, 0 while it isn't running (no pid file). One that starts playing, its socket answering, is
 * the source: the one before is told to stop, and the output is taken (dac_take). While
 * the source plays as the owner, standby, auto power-off and the DAC-off timer are held; the
 * screen's runs. ponytail: an app that never was the source, whose file says playing and whose
 * socket refuses (crashed, its loop still up), is probed every poll; once per SRC_ALIVE_MS would
 * need a mark per slot. */
void source_poll(int slot, const char *id, const char *raw) {
    int mine = src.slot == slot + 1;
    if (!raw) {
        outs[slot] = gave[slot] = 0;
        if (mine) drop();
        return;
    }
    output(slot, id);
    char state[12];
    field(raw, "state", state, sizeof state);
    int playing = !strcmp(state, "playing"), start = playing && (!mine || !src.playing);
    if (gave[slot] && !quiet(state)) return;
    gave[slot] = 0;
    if (!mine && !start) return;
    unsigned now = time_now_ms();
    if (playing && (start || now - src.alive_at >= SRC_ALIVE_MS)) {
        if (!alive(id)) { /* its last word before a crash: no hold, no keys */
            if (mine) drop(), gave[slot] = 1;
            return;
        }
        if (mine) src.alive_at = now;
    }
    if (!mine) {
        if (src.playing && !gave[src.slot - 1]) tell(src.id, "s"), gave[src.slot - 1] = 1;
        drop();
        src.slot = slot + 1, src.alive_at = now;
        tk_snprintf(src.id, sizeof src.id, "%s", id);
    }
    parse(&src, raw);
    if (start) {
        src.local = 0;
        headset_manual();
        station_stop(); /* q2video -r holds the PCM */
        player_off();   /* hciplayer holds it paused, and stopped */
        dac_take();
    }
    if (playing && !src.local) {
        reset_poweroptions_timer(1, 1, 0); /* standby, auto power-off; not the screen's */
        if (I(g_dacoff_time, 0) > 0) I(g_dacoff_time, 0) = 0;
    } else if (!playing && mclGetPlayStatus() == 2)
        src.local = 1; /* local music plays: the keys are its again */
}

/* Between polls, 1 playing, 0 quiet, -1 no complete state yet. A file being rewritten in place
 * can be empty or end partway through the state. */
static int playing_now(const char *id) {
    char path[48], raw[QR_RAW], state[12];
    path_of(id, ".state", path, sizeof path);
    state_read(path, raw, sizeof raw);
    field(raw, "state", state, sizeof state);
    return !strcmp(state, "playing") ? 1 : quiet(state) ? 0 : -1;
}

/* media_yield: something else takes the output, and the keys with it, paused or playing. A playing
 * source is told to stop and given up to SRC_YIELD_MS to say so and for its sink to let the device
 * go (a paused one's sink too), once: a second take before the next poll doesn't wait. An app with
 * its own player has no such socket: it closes the device before it says paused. May run on the
 * player's thread: no widgets. */
void source_yield(void) {
    int slot = src.slot, owner = source_status(), waiting = 0;
    if (owner) src.local = 1;
    /* A start since the last poll must give way too. Read just the running sources here:
     * source_poll would stop the new player and take the DAC on the player's own thread. */
    unsigned char pending[APPS_MAX] = { 0 };
    for (int i = 0; i < APPS_MAX; ++i) {
        if (gave[i]) continue;
        const char *id;
        if (i + 1 == slot && src.playing) {
            if (!owner) continue;
            id = src.id; /* tell the known owner even if its pid file just went away */
        } else {
            id = addon_source(i);
            if (!id || playing_now(id) != 1 || !alive(id)) continue;
        }
        pending[i] = gave[i] = 1;
        ++waiting;
        tell(id, "s");
    }
    if (!waiting && (!owner || !answers(SINK_SOCK))) return;
    unsigned start = time_now_ms();
    while (time_now_ms() - start < SRC_YIELD_MS) {
        sleep_ms(20);
        if (src.slot != slot) return; /* a poll made another app the source: its start stands */
        for (int i = 0; waiting && i < APPS_MAX; ++i) {
            if (!pending[i]) continue;
            const char *id = addon_source(i);
            if (gave[i] && id && playing_now(id)) continue;
            if (i + 1 == slot && gave[i]) src.playing = 0;
            pending[i] = gave[i] = 0;
            --waiting;
        }
        /* an app may say paused before its sink closes the device: hciplayer's open would fail */
        if (!waiting && !answers(SINK_SOCK)) break;
    }
}

/* 2 playing, 3 paused, while the source owns the media keys; else 0. */
int source_status(void) {
    return src.slot && !src.local && (src.playing || src.paused) ? 3 - src.playing : 0;
}
unsigned source_session(void) { return fnv((unsigned)src.slot, (const unsigned char *)src.track); }
void source_set_playing(int playing) {
    if (source_status() && playing != src.playing) tell(src.id, playing ? "P" : "s");
}

/* media_key: Play/Pause and the side buttons, to the source while it owns them, or on its own page
 * whoever owns them but a station (station_media). */
int source_media(unsigned key, int focused) {
    const char *c = key == KEY_PLAY       ? "p"
                    : key == KEY_FWD_BTN  ? "n"
                    : key == KEY_BACK_BTN ? "b"
                                          : 0;
    if (!c) return 0;
    const char *id = focused ? addon_source(ui.slot - 1) : 0;
    if (!id || !alive(id)) {
        if (!source_status()) return 0;
        id = src.id;
    }
    tell(id, c);
    return 1;
}

const char *source_name(void) { return ui.station ? ui.station : ui.name; }
widget_t *source_art(void) { return ui.n.art; }

/* What the page shows: the station while station_now gave one, else the app's. */
static const src_t *shown(void) { return ui.station ? &sta : &src; }

/* The position now: moved on since at while playing, held to the duration when there is one. */
static unsigned position(const src_t *s) {
    unsigned long long now = now_ms();
    unsigned p = s->position + (s->playing && now > s->at ? (unsigned)(now - s->at) : 0);
    return !s->duration || p < s->duration ? p : s->duration;
}

/* Without a track id, distinguish songs of the same title by their artist and album. */
static unsigned track_key(const src_t *s) {
    unsigned h = fnv((unsigned)s->slot, (const unsigned char *)s->track);
    h = fnv(h, (const unsigned char *)s->title);
    if (s->track[0]) return h;
    return fnv(fnv(h, (const unsigned char *)s->artist), (const unsigned char *)s->album);
}

static int scrub_target(const src_t *s) {
    return (s->playing || s->paused) && s->duration && track_key(s) == ui.scrub_track;
}

/* A Now Playing field's text, set only when it differs; title (the local page's first row) takes
 * ROLE_NP's font. */
static void stream_field(widget_t *w, const char *s, int title) {
    if (!text_differs(w, s)) return;
    widget_set_text_utf8(w, s);
    widget_set_prop_int(w, "xoffset", 0);
    if (title) theme_font(w, ROLE_NP, FONT_ROW);
}

/* The page from the station while it has the keys, else from src while its app is the source;
 * labels written only when they change.
 * ponytail: the cover is sized on the UI thread, one decode a change. */
static void refresh(void) {
    char raw[QR_RAW];
    unsigned long long at;
    if ((ui.station = station_now(raw, sizeof raw, &at))) parse(&sta, raw), sta.at = at;
    /* its track is over: a press meant to end it is no single one (center_press) */
    if (ui.scrub && (ui.station || !scrub_target(&src))) ui.scrub = 0, ui.press_at = time_now_ms();
    const src_t *s = shown();
    int on = ui.station || (src.slot == ui.slot && (src.playing || src.paused));
    if (text_differs(ui.top, source_name())) widget_set_text_utf8(ui.top, source_name());
    widget_set_visible(ui.n.info, on, 0);
    widget_set_visible(ui.n.msg, !on, 0);
    widget_set_visible(ui.heart, ui.station != 0, 0);
    if (!on) return;
    if (ui.station && ui.faved != station_session() + 1) { /* a new station, or its heart tapped */
        ui.faved = station_session() + 1;
        image_base_set_image(ui.heart, station_faved() ? "play_fav" : "play_unfav");
    }
    char detail[160] = "";
    if (s->codec[0] || s->bitrate[0])
        tk_snprintf(detail, sizeof detail, "%s%s%s%s", s->codec,
                    s->codec[0] && s->bitrate[0] ? " " : "", s->bitrate,
                    s->bitrate[0] ? " kbps" : "");
    widget_t *fields[] = { ui.n.title, ui.n.artist, ui.n.album, ui.detail };
    const char *values[] = { s->title, s->artist, s->album, detail };
    for (unsigned i = 0; i < 4; ++i) stream_field(fields[i], values[i], ui.ipod && !i);
    /* a new track, title or cover= is a new picture, read once; a station, its icon unscaled */
    unsigned key = ui.station  ? 2
                   : src.cover ? fnv(fnv(src.cover, (const unsigned char *)src.track),
                                     (const unsigned char *)src.title) |
                                     1
                               : 0;
    if (key != ui.art_key) {
        char cover[48];
        int px = I(ui.n.art, W_W); /* Classic's slanted art is wider */
        ui.art_key = key, ui.art_left = UI_FF_WAIT_MS;
        path_of(src.id, ".state.jpg", cover, sizeof cover);
        int icon = ui.station && !ui.ipod; /* Classic's slanted box keeps the placeholder */
        image_set_draw_type(ui.n.art, icon ? IMAGE_DRAW_SCALE_DOWN : 4); /* 4: Cover Flow's */
        if (icon)
            image_base_set_image(ui.n.art, station_art());
        else if (ui.station || !key || !thumb_within(cover, SRC_ART, px, px, &ui.art_left) ||
                 !image_show(ui.n.art, "file://" SRC_ART, 0))
            image_base_set_image(ui.n.art, PLACEHOLDER);
    }
    unsigned ms = ui.scrub ? (unsigned)ui.scrub_ms : position(s),
             timed = s->duration || s->playing; /* live: while it plays */
    /* Classic's boxes fit the track, or a live stream's "-59:59" until the hour, then the hours' */
    unsigned fit = s->duration ? s->duration / 1000 : ms < 3600000 ? 600 : ms / 1000;
    if (ui.ipod) ipod_times(ui.n.elapsed, ui.n.remain, ui.n.bar, (int)fit);
    if ((timed ? ms / 1000 + 2 : 1) != ui.shown || s->duration != ui.length) { /* a new end */
        char t[24] = "";
        ui.shown = timed ? ms / 1000 + 2 : 1, ui.length = s->duration;
        if (timed) toolsTimeItoa(t, (int)(ms / 1000));
        widget_set_text_utf8(ui.n.elapsed, t);
        t[0] = 0; /* a live stream has no end */
        if (s->duration) t[0] = '-', toolsTimeItoa(t + 1, (int)(s->duration / 1000 - ms / 1000));
        widget_set_text_utf8(ui.n.remain, t);
    }
    unsigned bar =
        s->duration
            ? (unsigned)((ms >> 4) * (unsigned)I(ui.n.bar, W_W) / ((s->duration >> 4) | 1)) << 1 |
                  (ui.scrub != 0) /* white while it scrubs */
            : 0;
    if (bar + 1 != ui.bar_drawn) ui.bar_drawn = bar + 1, widget_invalidate_force(ui.n.bar, 0);
    if (ui.playing != (unsigned)s->playing + 1) {
        ui.playing = (unsigned)s->playing + 1;
        widget_invalidate_force(ui.n.glyph, 0);
    }
}

/* A scrub's place sent to the app as S and the ms (q2app seek=1, docs/librespot.md), unless its
 * track is over: the app's file is read again, as the last poll can be ADDON_POLL_MS old. */
static void scrub_commit(void) {
    char c[16], path[48], raw[QR_RAW];
    int n = tk_snprintf(c, sizeof c, "S%d", ui.scrub_ms);
    src_t now;
    ui.scrub = 0;
    if (station_status()) return; /* a station may have started since the page's last tick */
    path_of(src.id, ".state", path, sizeof path);
    state_read(path, raw, sizeof raw);
    now.slot = src.slot, parse(&now, raw);
    if (!scrub_target(&now)) return;
    path_of(src.id, ".sock", path, sizeof path);
    dgram_send(&src.sock, path, c, (unsigned)n);
}

static int tick(const void *unused) {
    if (ui.scrub && time_now_ms() - ui.scrub_at >= SCRUB_MS) scrub_commit();
    if (g_backlight_status) refresh();
    return 8; /* RET_REPEAT */
}

/* A single centre press, DOUBLE_CLICK_MS on, never while scrubbing: the screen off, as on Now
 * Playing (np_single). */
static int single(const void *info) {
    ui.press = 0;
    screen_off();
    return 0;
}

/* ringnav(), the page on top, for an app whose q2app says seek=1 and its track with a length, as
 * Now Playing: a centre press waits DOUBLE_CLICK_MS (center_press); a second one starts a scrub,
 * else it turns the screen off. While scrubbing one press seeks at once, the wheel moves it
 * SRC_STEP_MS a tick, and SCRUB_MS without a tick seeks there (tick). Otherwise the wheel stays
 * stock's volume. */
int source_key(widget_t *top, unsigned key) {
    if (!ui.n.page || top != ui.n.page || !ui.seek || ui.station || src.slot != ui.slot ||
        !(src.playing || src.paused) || !src.duration)
        return 0;
    if (key == KEY_CENTER) {
        int press = center_press(&ui.press, &ui.press_at, single, ui.scrub);
        if (press != 2) return press;
        if (ui.scrub)
            scrub_commit();
        else
            ui.scrub = 1, ui.scrub_ms = (int)position(&src), ui.scrub_track = track_key(&src);
    } else if (ui.scrub && (key == KEY_NEXT || key == KEY_PREV)) {
        int ms = ui.scrub_ms + (key == KEY_NEXT ? SRC_STEP_MS : -SRC_STEP_MS);
        ui.scrub_ms = ms<0 ? 0 : ms>(int) src.duration ? (int)src.duration : ms;
    } else
        return 0;
    ui.scrub_at = time_now_ms();
    refresh();
    return 1;
}

/* A source's bar, ms of len along (none without a len): Classic's (ipod_bar), or Now
 * Playing's capsule in the accent's light tone, white while it scrubs; and the play state in the
 * top row, a triangle playing, two bars otherwise. */
static void stream_paint(const stream_page_t *n, widget_t *w, canvas_t *canvas, int ipod,
                         unsigned ms, unsigned len, int playing, int scrub) {
    if (!P(canvas, CANVAS_LCD)) return;
    unsigned fill = (unsigned)I(P(canvas, CANVAS_LCD), LCD_FILL_COLOR);
    if (w == n->bar) {
        int bw = ipod ? I(w, W_W) : SPOT_BAR_W, /* Classic's fitted to the track (ipod_times) */
            x = len ? (int)((ms >> 4) * (unsigned)bw / ((len >> 4) | 1)) : 0; /* 32-bit to 57 h */
        if (ipod) {
            ipod_bar(canvas, 0, 0, bw, x, scrub, 0);
        } else { /* Minimal's 4 px line, Modern's 8 px capsule: the view's height at most */
            int h = theme()->np_bar < SPOT_BAR_H ? theme()->np_bar : SPOT_BAR_H;
            fill_box(canvas, &(rect_t){ 0, 0, SPOT_BAR_W, h }, rgba(TRACK_COLOR, 255), h / 2);
            if (x)
                fill_box(canvas, &(rect_t){ 0, 0, x < h ? h : x, h },
                         scrub ? 0xffffffffu : rgba(accent_tone(2), 255), h / 2);
        }
    } else {
        canvas_set_fill_color(canvas, 0xffffffffu);
        if (playing)
            for (int i = 0; i < 7; ++i) canvas_fill_rect(canvas, 2 * i, i, 2, 14 - 2 * i);
        else
            canvas_fill_rect(canvas, 0, 0, 4, 14), canvas_fill_rect(canvas, 8, 0, 4, 14);
    }
    stock_canvas_set_fill_color(canvas, fill);
}

widget_t *label(widget_t *parent, int x, int y, int w, int h, const char *style, int px,
                unsigned color) {
    widget_t *l = text(parent, x, y, w, h);
    widget_use_style(l, style);
    widget_set_prop_int(l, "style:normal:font_size", px);
    widget_set_prop_int(l, "style:normal:text_color", (int)color);
    return l;
}

/* A source's Now Playing: the track (info) and the note
 * when there is none (msg), the page's name top left (returned; 0: none opened), the play state's
 * glyph top right, the art, the title's, artist's and album's rows, the codec row (detail),
 * the bar and the times. Classic's places come after, from the caller (stream_ipod).
 */
static widget_t *stream_page(stream_page_t *n, const char *name, int (*closed)(void *, event_t *),
                             int (*keyup)(void *, event_t *), widget_t **detail) {
    if (n->page || !(n->page = page_open(name, closed, keyup))) return 0;
    widget_factory_t *f = widget_factory();
    int h = widget_get_prop_int(n->page, "h", client_h());
    n->info = widget_factory_create_widget(f, "view", n->page, 0, 0, 375, h);
    n->msg = widget_factory_create_widget(f, "view", n->page, 0, 0, 375, h);
    widget_t *top = label(n->info, 16, 12, 200, 16, "s_scrlabel_white20l", 16, SPOT_GREY);
    n->glyph = widget_factory_create_widget(f, "view", n->info, 337, 13, 14, 14); /* NP's top row */
    n->art = image_create(n->info, SPOT_ART_X, SPOT_ART_Y, SPOT_ART_PX, SPOT_ART_PX);
    image_set_draw_type(n->art, 4); /* as Coverflow's covers */
    image_base_set_image(n->art, PLACEHOLDER);
    n->title = label(n->info, SPOT_TEXT_X, SPOT_ART_Y + 41, SPOT_TEXT_W, 28, "s_scrlabel_white20l",
                     NP_TITLE_PX, 0xffffffffu);
    n->artist = label(n->info, SPOT_TEXT_X, SPOT_ART_Y + 75, SPOT_TEXT_W, 22, "s_scrlabel_white20l",
                      NP_META_PX, 0xff000000u | NP_ARTIST_RGB);
    n->album = label(n->info, SPOT_TEXT_X, SPOT_ART_Y + 103, SPOT_TEXT_W, 22, "s_scrlabel_white20l",
                     NP_META_PX, 0xff000000u | NP_ALBUM_RGB);
    /* the codec and bitrate, short of a station's heart */
    *detail = label(n->info, SPOT_TEXT_X, SPOT_ART_Y + 129, 303 - SPOT_TEXT_X, 20,
                    "s_scrlabel_white20l", 14, SPOT_GREY);
    widget_t *rows[] = { n->title, n->artist, n->album, *detail };
    for (unsigned i = 0; i < 4; ++i) {
        hscroll_label_set_only_focus(rows[i], 0);
        hscroll_label_set_ellipses(rows[i], 0);
    }
    n->bar = widget_factory_create_widget(f, "view", n->info, SPOT_BAR_X, SPOT_BAR_Y, SPOT_BAR_W,
                                          SPOT_BAR_H);
    n->elapsed =
        label(n->info, SPOT_TIME_X, SPOT_TIMES_Y, 80, 16, "s_scrlabel_white20l", 14, SPOT_GREY);
    n->remain = label(n->info, 375 - SPOT_TIME_X - 80, SPOT_TIMES_Y, 80, 16, "s_scrlabel_white20r",
                      14, SPOT_GREY);
    n->note =
        label(n->msg, CF_EDGE, 100, 375 - 2 * CF_EDGE, 30, "s_scrlabel_white20c", 20, 0xffffffffu);
    return top;
}

/* ringnav_paint: the bar and the play state (stream_paint). */
void source_paint(widget_t *w, canvas_t *canvas) {
    if (!ui.n.page || (w != ui.n.bar && w != ui.n.glyph)) return;
    const src_t *s = shown();
    stream_paint(&ui.n, w, canvas, ui.ipod, ui.scrub ? (unsigned)ui.scrub_ms : position(s),
                 s->duration, s->playing, ui.scrub);
}

static int leave(const void *unused) {
    ui.leave = 0;
    navigator_back();
    return 0;
}

/* Return: a scrub seeks first, as on Now Playing; then back. */
static int keyup(void *ctx, event_t *event) {
    if (ui.scrub && I(event, EVENT_KEY) == KEY_RETURN) return scrub_commit(), 11; /* RET_STOP */
    return return_key(event, &ui.leave, leave);
}

/* The heart, on a station: the tap to its app's fav.log (station_fav), the heart flipped at the
 * next refresh; a press the card didn't take says so, as a URL queue's does. */
static int heart(void *ctx, event_t *event) {
    if (!station_fav()) toast(tr("Favourite not saved"));
    return 0;
}

static int closed(void *ctx, event_t *event) {
    stop_timer(&ui.timer);
    stop_timer(&ui.leave);
    stop_timer(&ui.press);
    if (ui.scrub) scrub_commit();
    memset(&ui, 0, sizeof ui);
    return 0;
}

/* addon.c's nowplaying row: app slot's Now Playing, which shows its track while it is the source
 * and Nothing playing otherwise; while a station has the keys, the station. URL mode's start opens
 * it too. */
void source_open(int slot, const char *name) {
    widget_t *top = stream_page(&ui.n, "sourcenp_page", closed, keyup, &ui.detail);
    if (!top) return;
    ui.top = top, ui.slot = slot + 1, ui.seek = addon_seek(slot);
    tk_snprintf(ui.name, sizeof ui.name, "%s", name);
    widget_t *rows[4] = { ui.n.title, ui.n.artist, ui.n.album, ui.detail };
    /* a station's heart: local Now Playing's (tools/ipod.py img_fav) */
    ui.heart = image_create(ui.n.page, 303, SPOT_ART_Y + SPOT_ART_PX - 50 + NP_ICON_PAD, 50, 50);
    image_set_draw_type(ui.heart, IMAGE_DRAW_CENTER);
    widget_set_prop_str(ui.heart, "clickable", "true");
    widget_on(ui.heart, EVT_CLICK, heart, 0);
    /* Classic: the local page's places, its title bar naming the app (bar_title_of) */
    ui.ipod = stream_ipod(ui.n.art, rows, ui.n.elapsed, ui.n.remain, ui.n.bar, ui.heart);
    np_mark_add(&ui.heart, 1); /* the flat look's heart */
    if (ui.ipod) widget_set_visible(ui.top, 0, 0), widget_set_visible(ui.n.glyph, 0, 0);
    widget_set_text_utf8(ui.n.note, tr("Nothing playing"));
    ui.timer = timer_add(tick, 0, 250);
    refresh();
}
