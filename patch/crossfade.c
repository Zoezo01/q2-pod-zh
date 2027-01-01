/* Crossfade (docs/internals.md#crossfade): Playback's row, its page and the fade hciplayer's
 * filter applies (peq_player.c). The page is stock's Boot volume page re-dressed: its slider runs
 * Off (0) and XF_MIN..XF_MAX seconds, so it needs no switch; the switch and Centre still turn it on
 * and off. Controls' Wheel sensitivity row opens the same page (XFADE_WHEEL): 10-200% in tens, no
 * switch, the wheel a ten a tick and Centre back, as on Brightness (setting_edit.c edit_key).
 * Resume & Skip's Resume Songs row opens it too (XFADE_RESUME): Off and RS_MIN..RS_MAX minutes in
 * fives, the same way, the length a music track needs to keep its place (resume.c resume_poll). The
 * Night Shift page's own row (settings.c DISPLAY_NIGHT) opens it as well (XFADE_NIGHT): the switch
 * and Centre cycle Off, On and Auto, as Light Mode's row does, and the slider runs NS_COOL to
 * NS_WARM, warmer to the right, a NS_STEP a tick (nightshift.c). Auto From and Auto Until, beside
 * that row, open it too (XFADE_AUTO and + 1): no switch, the time Auto starts and ends at, shown as
 * the bar's clock shows one (hour_text); the wheel steps NS_TICK minutes and a drag lands on a
 * quarter hour. Light Mode's page (DISPLAY_LIGHT) has the same two rows for Light Mode's Auto
 * (XFADE_AUTO + 2 and + 3). DSE and Channels open the same Stereo Width slider
 * (XFADE_WIDTH), from 50% to 150% in 5% steps or -10 to +10 in Auto.
 * Mono Audio's row lives here too (mono_sync). Crossfade fades only with
 * stock's Gapless on, so turning it on turns Gapless on and, while it is on, Gapless's row stays on
 * (gapless_on, gapless_click, xfade_boot). */
#include "offsets.inc"
#include "peq.h"
#include "playback.h"
#include "stock.h"

#define XF_MIN 1
#define XF_MAX 15
#define XF_DEFAULT 5
_Static_assert(XF_MAX * 1000 <= XF_MS, "the fade length fits below the curve bit");
#define XF_ROW "label_xfade"     /* the Playback row's label, found again by name */
#define WHEEL_ROW "label_wheel"  /* and Controls' Wheel sensitivity row's */
#define RS_ROW "label_resumemin" /* and Playback's Resume Songs row's */
#define NS_ROW "label_night"     /* and Night Shift's own page's row's */
#define ND_ROW "label_nightmenu" /* and Display's Night Shift row's */
#define GAP_SW "img_gapless7"    /* stock's Gapless switch, in its row's button "7" */
#define RS_MIN 20
#define RS_MAX 120
#define RS_DEFAULT 30

/* A level hciplayer's filter maps: what demo last wrote, and its shared int, made on the first
 * change */
typedef struct {
    int last;
    volatile int *flag;
} level_file;
static struct {
    int read, on, seconds, done, key[8], stops, counted;
    int ctx;             /* the setting whose page it is (XFADE_LENGTH and on) */
    int was[2], setting; /* the page's values last saved (xfade_save); refresh's own set */
    int rs_read, rs_min;
    int opt_read[2], opt[2]; /* Mono Audio (0) and Swap L/R (1) */
    volatile int *flag, *opt_flag[2], *press_file, *mute_file;
    widget_t *opt_label[2]; /* their rows', while Playback is open */
    widget_t *page, *sw, *view, *slider, *dec, *add, *label;
    unsigned press, press_at;
} xf __attribute__((section(".scratch")));

/* Q2POD XFADE (0, 1) and XFADESEC (XF_MIN..XF_MAX) in config.ini, read once. */
static void settings(void) {
    if (xf.read) return;
    char v[256] = "";
    xf.on = config_value("Q2POD", "XFADE", 2, 0);
    toolsReadConfig("/mnt/data/config.ini", "Q2POD", "XFADESEC", v, "0");
    int n = atoi(v);
    xf.seconds = n >= XF_MIN && n <= XF_MAX ? n : XF_DEFAULT;
    xf.read = 1;
}

static void row_text(widget_t *label) {
    char t[96];
    tk_snprintf(t, sizeof t, tr("Crossfade: %d s"), xf.seconds);
    widget_set_text_utf8(label, xf.on ? t : tr("Crossfade: Off"));
    show_smooth_crossfade(xf.on);
}

/* Playback's row (settings.c ringnav_audioset makes it): the label, named for refresh(). */
void xfade_row(widget_t *label) {
    settings();
    widget_set_name(label, XF_ROW);
    row_text(label);
}

static void wheel_text(widget_t *label) {
    char t[96];
    tk_snprintf(t, sizeof t, tr("Wheel Sensitivity: %d%%"), wheel_pct());
    widget_set_text_utf8(label, t);
}

/* Controls' row (settings.c ringnav_display makes it): the label, named for refresh(). */
void wheel_row(widget_t *label) {
    widget_set_name(label, WHEEL_ROW);
    wheel_text(label);
}

/* Q2POD RESUMEMIN in config.ini, read once: 0 (Off) or RS_MIN..RS_MAX in fives, else RS_DEFAULT. */
int resume_min(void) {
    if (!xf.rs_read) {
        char v[256] = "";
        toolsReadConfig("/mnt/data/config.ini", "Q2POD", "RESUMEMIN", v, "30");
        int n = atoi(v);
        xf.rs_min = v[0] == '0' && !v[1]                     ? 0
                    : n >= RS_MIN && n <= RS_MAX && !(n % 5) ? n
                                                             : RS_DEFAULT;
        xf.rs_read = 1;
    }
    return xf.rs_min;
}

static void rs_text(widget_t *label) {
    char t[96];
    tk_snprintf(t, sizeof t, tr("Resume Songs: %d min"), resume_min());
    widget_set_text_utf8(label, resume_min() ? t : tr("Resume Songs: Off"));
}

/* Playback's row (settings.c ringnav_audioset makes it): the label, named for refresh(). */
void resume_row(widget_t *label) {
    widget_set_name(label, RS_ROW);
    rs_text(label);
}

static void night_text(widget_t *label) {
    char t[96];
    tk_snprintf(t, sizeof t, tr("Night Shift: %dK"), night_kelvin());
    widget_set_text_utf8(label, night_on() == 2 ? tr("Night Shift: Auto")
                                : night_on()    ? t
                                                : tr("Night Shift: Off"));
}

/* Night Shift's page's row (settings.c ringnav_display makes it), which opens the slider page, and
 * Display's, which opens that page: the label, named for refresh(). */
void night_row(widget_t *label) {
    widget_set_name(label, NS_ROW);
    night_text(label);
}
void night_menu_row(widget_t *label) {
    widget_set_name(label, ND_ROW);
    night_text(label);
}

/* A minute of the day as the bar's clock shows it (clock.c clock_show), in its words. */
static void hour_text(char *t, unsigned size, int minute) {
    int hour = minute / 60, h12 = (hour + 11) % 12 + 1;
    if (g_time24h_flag)
        tk_snprintf(t, size, "%02d:%02d", hour, minute % 60);
    else
        tk_snprintf(t, size, hour < 12 ? tr("%d:%02d AM") : tr("%d:%02d PM"), h12, minute % 60);
}
/* The Autos' times (auto_time's i), xf.ctx XFADE_AUTO on: their pages' titles and their rows'
 * labels' names. */
static const char *const at_title[] = { N_("Auto From"), N_("Auto Until") }, *const at_row[] = {
    "label_nightfrom", "label_nighttill", "label_lightfrom", "label_lighttill"
};
static void hours_text(widget_t *label, int i) {
    char h[32], t[96];
    hour_text(h, sizeof h, auto_time(i));
    tk_snprintf(t, sizeof t, "%s: %s", tr(at_title[i & 1]), h);
    widget_set_text_utf8(label, t);
}
/* The rows below Night Shift's on its page and below Light Mode's on its own: the time the Auto
 * starts at and the time it ends at. */
void auto_row(widget_t *label, int i) {
    widget_set_name(label, at_row[i]);
    hours_text(label, i);
}

/* Words shared with hciplayer's filter (and q2video): made whole under tmp and renamed, as the
 * visualizer's tap is, then mapped; 0 if it cannot be made yet, so the caller tries next pass.
 * Written, not ftruncate'd: that allocates no page, so a full tmpfs would SIGBUS the first store.
 */
static volatile int *shared_words(const char *tmp, const char *path, unsigned words) {
    void *p = (void *)-1;
    int zero[FEED_WORDS] = { 0 };
    int fd = open(tmp, 0x302, 0644); /* O_RDWR | O_CREAT | O_TRUNC (MIPS) */
    unsigned bytes = words * sizeof(int);
    if (fd < 0) return 0;
    if (write(fd, zero, bytes) == (int)bytes) {
        p = mmap(0, bytes, 3, 1, fd, 0); /* PROT_READ | PROT_WRITE, MAP_SHARED */
        if (p != (void *)-1 && rename(tmp, path)) {
            munmap(p, bytes);
            p = (void *)-1;
        }
    }
    close(fd);
    return p != (void *)-1 ? p : 0;
}
static volatile int *shared_int(const char *tmp, const char *path) {
    return shared_words(tmp, path, 1);
}

/* What waits for the DAC (docs/internals.md#wired-start) is opt in: a site missed keeps the old
 * cut, a stamp on a change nobody pressed for would lengthen its gap. Only a local queue's: DLNA
 * and online queues (0xf1, 0xf2) start tracks by themselves through the same calls. One int write
 * per press. */
int press_natural __attribute__((section(".scratch")));
static int press_word(void) {
    unsigned type = *(volatile unsigned *)MCL_TYPE;
    if (!local_class(type)) return 0;
    if (!xf.press_file) xf.press_file = shared_int(PRESS_FILE ".tmp", PRESS_FILE);
    return xf.press_file != 0;
}
void press_stamp(void) {
    if (!press_natural && press_word()) *xf.press_file = (int)now_ms() | 1; /* odd: never 0 */
}
/* mclStartPlayer's wired mute and sleep on a start from the idle player (0x5c33f8, 0x5c3410). A
 * natural start skips both, so the old track is heard to its end, and leaves an even mark for
 * ao_init, whose reopen mutes after the drain, or which keeps the PCM open. Only ringnav_next(1)
 * sets press_natural to 2: anything else, or no word to leave the mark in, keeps stock's. */
static int start_quiet __attribute__((section(".scratch")));
int start_mute(int value) {
    start_quiet = press_natural == 2 && press_word();
    if (!start_quiet) {
        if (xf.press_file && !(*xf.press_file & 1))
            *xf.press_file = 0; /* muted: an unspent mark isn't for this start */
        return mclSetMute(value);
    }
    int at = (int)now_ms() & ~1; /* even, and never 0 */
    *xf.press_file = at ? at : 2;
    return 0;
}
int start_sleep(unsigned us) {
    if (start_quiet) return start_quiet = 0;
    return usleep(us);
}
void mute_stamp(void) {
    if (!xf.mute_file) xf.mute_file = shared_int(MUTE_FILE ".tmp", MUTE_FILE);
    if (xf.mute_file) *xf.mute_file = (int)now_ms() | 1; /* odd: never 0 */
}
void press_forget(void) {
    if (xf.press_file) *xf.press_file = 0;
}

/* The PEQ filter into the chain, in bypass, for the visualizer's tap, a fade or Mono Audio: boot
 * leaves it out with the EQ off, and any peq_stock_eq since (the EQ switched) has put it in. Only
 * while something plays (1 stopped), so a call while stopped is simply made again later.
 * ponytail: whether an attach while stopped would stick is unknown; waiting for play covers both.
 */
void peq_chain(void) {
    if (!peq_chained && !g_equalizer_flag && mclGetPlayStatus() != 1) peq_attach();
}

/* Mono Audio (k 0, Q2POD MONO) and Swap L/R (k 1, SWAPLR), read once each. MONO_FILE holds Mono
 * Audio for hciplayer's filter and q2video, which map it (peq_player.c, video.c), so a change is
 * heard at once. The filter mixes after the EQ. */
static const char *const opt_key[2] = { "MONO", "SWAPLR" };
static const char *const mono_modes[] = { N_("Off"), N_("Both"), N_("Left"), N_("Right") };
static const int opt_count[] = { 4, 2 };
int opt_on(int k) {
    if (!xf.opt_read[k]) {
        xf.opt[k] = config_value("Q2POD", opt_key[k], opt_count[k], 0);
        xf.opt_read[k] = 1;
    }
    return xf.opt[k];
}
void mono_sync(void) {
    int swap = opt_on(1);
    if (!xf.opt_flag[1] && swap) xf.opt_flag[1] = shared_int(SWAP_FILE ".tmp", SWAP_FILE);
    if (xf.opt_flag[1]) *xf.opt_flag[1] = swap;
    if (swap) peq_chain();
    int mono = opt_on(0);
    if (!xf.opt_flag[0] && mono) xf.opt_flag[0] = shared_int(MONO_FILE ".tmp", MONO_FILE);
    if (xf.opt_flag[0]) {
        *xf.opt_flag[0] = mono;
        if (mono) peq_chain();
    }
}

static level_file feed;
int room_unavailable(void) { return feed.flag && feed.flag[FEED_UNAVAILABLE]; }

/* A level for hciplayer's filter, put in the chain while it is on, as Mono Audio's. The file is
 * written only when the level changes, and not made until one is on; one a demo before this left in
 * /tmp is written over. */
static void level_sync(level_file *f, int level, const char *tmp, const char *path) {
    if (level) peq_chain();
    if (level == f->last && (f->flag || access(path, 0) != 0)) return;
    if (!f->flag && !(f->flag = shared_words(tmp, path, f == &feed ? FEED_WORDS : 1)))
        return; /* nothing made yet: tried again at the next poll */
    *f->flag = f->last = level;
}

/* Width and Dynamics follow every stereo output. The headphone effects share a selector, so a
 * preset or the 500 ms output poll can never ask hciplayer to run both at once. */
void crossfeed_sync(void) {
    int level = pod_value(POD_CROSSFEED), mode = pod_value(POD_SURROUND);
    int width = pod_value(POD_WIDTH);
    if (surround_active(level, mode)) level = FEED_SURROUND;
    if (level && !headset_headphones()) level = 0;
    if (level == FEED_SURROUND) {
        level |= pod_value(POD_ROOM) << ROOM_SHIFT;
        level |= pod_value(POD_CONTRAST) << CONTRAST_SHIFT;
    }
    int smart = pod_value(POD_WIDTH_MODE);
    if (smart == SMART_AUTO)
        level |= (WIDTH_AUTO << WIDTH_SHIFT) | WIDTH_SMART | (width_bias() << BIAS_SHIFT);
    else {
        if (width != WIDTH_NORMAL) level |= (width + 1) << WIDTH_SHIFT;
        if (width_percent(width) > 100 && smart) level |= WIDTH_SMART;
    }
    level |= pod_value(POD_DYNAMICS) << DYNAMICS_SHIFT;
    level_sync(&feed, level, CROSSFEED_FILE ".tmp", CROSSFEED_FILE);
}
/* Night Listening (night_listening.c): Playback's setting (POD_NIGHT_LISTENING) on every output, at
 * the same poll. */
void night_listening_sync(void) {
    static level_file night;
    level_sync(&night, pod_value(POD_NIGHT_LISTENING), NIGHT_LISTENING_FILE ".tmp",
               NIGHT_LISTENING_FILE);
}

static void opt_text(int k) {
    if (!xf.opt_label[k]) return;
    if (k)
        list_toggle(xf.opt_label[k], tr("Swap L/R"), opt_on(k));
    else
        list_value(xf.opt_label[k], tr("Mono Audio"), tr(mono_modes[opt_on(k)]));
}

/* Playback's rows (settings.c ringnav_audioset makes them): the label, kept for opt_click and let
 * go as it is destroyed, as settings.c's setting_gone does. */
static int opt_gone(void *label, event_t *event) {
    for (int k = 0; k < 2; ++k)
        if (xf.opt_label[k] == label) xf.opt_label[k] = (void *)0;
    return 0;
}
static void opt_row(widget_t *label, int k) {
    widget_on(label, EVT_DESTROY, opt_gone, label);
    xf.opt_label[k] = label;
    opt_text(k);
}
static int opt_set(int k, int next) {
    if (write_int_config(next, "Q2POD", opt_key[k])) return 0;
    xf.opt[k] = next;
    mono_sync();
    opt_text(k);
    return 1;
}
int mono_off(void) { return !opt_on(0) || opt_set(0, 0); }
static int opt_click(int k) {
    if (!opt_set(k, (opt_on(k) + 1) % opt_count[k])) toast(tr("Could not save setting"));
    return 0;
}
void mono_row(widget_t *label) { opt_row(label, 0); }
void swap_row(widget_t *label) { opt_row(label, 1); }
int mono_click(void *ctx, event_t *event) { return opt_click(0); }
int swap_click(void *ctx, event_t *event) { return opt_click(1); }

/* Crossfade on: stock's Gapless on, as its row's click turns it on (0x4bd2c8): saved, set, and its
 * switch on the Playback page below shown on. */
static void gapless_on(void) {
    if (!xf.on || *(volatile unsigned char *)MCL_GAPLESS) return;
    write_int_config(1, "PLAYSET", "GAPLESS");
    mclSetGaplessMode(1);
    widget_t *sw = widget_lookup(window_manager(), GAP_SW, 1);
    if (sw) image_base_set_image(sw, "switch_on");
}
/* Gapless's row, ahead of stock's click (AWTK runs the newest handler first): with Crossfade on,
 * a press leaves it on and says why. */
static int gapless_click(void *ctx, event_t *event) {
    settings();
    if (!xf.on || !*(volatile unsigned char *)MCL_GAPLESS) return 0;
    toast(tr("Crossfade needs Gapless"));
    return 11; /* RET_STOP */
}
/* Playback's view (settings.c ringnav_audioset): stock's Gapless row's button, the switch's. */
void xfade_gapless_row(widget_t *view) {
    widget_t *sw = widget_lookup(view, GAP_SW, 1);
    if (sw) widget_on(P(sw, W_PARENT), EVT_CLICK, gapless_click, 0);
}
/* config_init, before it loads stock's Gapless (playback.c ringnav_bootmode): Crossfade saved on,
 * so is Gapless, which stock then loads and sets. A fade an earlier demo left in /tmp goes first (a
 * takeover app ran since), along with the other settings the player maps
 * for the duration of a track. */
void xfade_boot(void) {
    unlink(XFADE_FILE);
    unlink(MONO_FILE);
    unlink(SWAP_FILE);
    unlink(CROSSFEED_FILE);
    unlink(NIGHT_LISTENING_FILE);
    settings();
    if (xf.on && config_value("PLAYSET", "GAPLESS", 2, 0) != 1)
        write_int_config(1, "PLAYSET", "GAPLESS");
}

/* The slider's value: the sensitivity; Resume's minutes, RS_MIN - 5 for Off; Night Shift's steps
 * below NS_COOL, on or off; an Auto's time; or 0 for Off, else the length. */
static int value(void) {
    if (xf.ctx == XFADE_WIDTH)
        return pod_value(POD_WIDTH_MODE) == SMART_AUTO ? BIAS_MAX + bias_points(width_bias())
                                                       : width_step(pod_value(POD_WIDTH));
    if (xf.ctx >= XFADE_AUTO) return auto_time(xf.ctx - XFADE_AUTO);
    if (xf.ctx == XFADE_NIGHT) return (NS_COOL - night_kelvin()) / NS_STEP;
    if (xf.ctx == XFADE_RESUME) return resume_min() ? resume_min() : RS_MIN - 5;
    return xf.ctx != XFADE_LENGTH ? wheel_pct() : xf.on ? xf.seconds : 0;
}
_Static_assert(BIAS_STEPS == WIDTH_STEPS, "both width sliders share the same range");
static void preview_width(int step) {
    width_preview(pod_value(POD_WIDTH_MODE) == SMART_AUTO ? bias_id(step - BIAS_MAX)
                                                          : width_id(step));
}
/* a tick or +/-, by xf.ctx */
static const int steps[] = { 1, 10, 5, 1, NS_TICK, NS_TICK, NS_TICK, NS_TICK, 1 };

/* Whether the page has its switch: Crossfade's and Night Shift's. */
static int switched(void) { return xf.ctx == XFADE_LENGTH || xf.ctx == XFADE_NIGHT; }

/* The page's keys by xf.ctx and their values now; Night Shift's are nightshift.c's (night_save). */
static const char *const page_key[3][2] = { { "XFADE", "XFADESEC" },
                                            { "WHEELSENSITIVITY" },
                                            { "RESUMEMIN" } };
static void page_values(int *v) {
    if (xf.ctx == XFADE_WIDTH) {
        v[0] = value();
        return;
    }
    v[0] = xf.ctx == XFADE_RESUME ? resume_min() : xf.ctx != XFADE_LENGTH ? wheel_pct() : xf.on;
    v[1] = xf.seconds;
}
/* The page's choice into config.ini: each tick applies at once (the fade, the wheel, the tint) but
 * a save is a whole rewrite of config.ini and a sync shell (docs/internals.md#settings-writer), so
 * the keys whose value changed are written once, as the page closes (gone) and at an end with it
 * still open (ringnav_clean_end, ringnav_standby). ponytail: an end that isn't clean (a crash, the
 * watchdog) with the page open loses its change; a save once the value has been still a few
 * seconds, from xfade_poll's pass, would lift it. */
void xfade_save(void) {
    /* no config.ini: Reset Settings Only removed it before its reboot, and stock's writer would
     * make a file of this one key (as volume_save_flush) */
    if (!xf.page || access("/mnt/data/config.ini", 0)) return;
    if (xf.ctx == XFADE_WIDTH) {
        if (value() != xf.was[0]) {
            if (!width_save()) {
                preview_width(xf.was[0]);
                toast(tr("Could not save setting"));
            } else
                xf.was[0] = value();
        }
        return;
    }
    if (xf.ctx >= XFADE_NIGHT) {
        night_save();
        return;
    }
    int v[2];
    page_values(v);
    for (int i = 0; i < 2; ++i)
        if (page_key[xf.ctx][i] && v[i] != xf.was[i] &&
            !write_int_config(v[i], "Q2POD", page_key[xf.ctx][i]))
            xf.was[i] = v[i];
}

/* The page and the rows from xf. */
static void refresh(void) {
    if (xf.ctx == XFADE_LENGTH) gapless_on(); /* at once, a drag too: a drag plays its value */
    widget_t *row = widget_lookup(window_manager(), XF_ROW, 1);
    if (row) row_text(row);
    if ((row = widget_lookup(window_manager(), WHEEL_ROW, 1))) wheel_text(row);
    if ((row = widget_lookup(window_manager(), RS_ROW, 1))) rs_text(row);
    if (xf.ctx == XFADE_NIGHT) {
        if ((row = widget_lookup(window_manager(), NS_ROW, 1))) night_text(row);
        if ((row = widget_lookup(window_manager(), ND_ROW, 1))) night_text(row);
    } else if (xf.ctx >= XFADE_AUTO && xf.ctx < XFADE_WIDTH) {
        int i = xf.ctx - XFADE_AUTO;
        if ((row = widget_lookup(window_manager(), at_row[i], 1))) hours_text(row, i);
    }
    if (!xf.page) return;
    char t[32];
    const char *shown = t; /* a number, or a word translated */
    if (xf.ctx == XFADE_WIDTH)
        width_text(t, sizeof t);
    else if (xf.ctx >= XFADE_AUTO)
        hour_text(t, sizeof t, value());
    else if (xf.ctx == XFADE_WHEEL)
        tk_snprintf(t, sizeof t, "%d%%", wheel_pct());
    else if (xf.ctx == XFADE_RESUME) {
        tk_snprintf(t, sizeof t, "%d min", xf.rs_min);
        if (!xf.rs_min) shown = tr("Off");
    } else if (xf.ctx == XFADE_NIGHT) {
        tk_snprintf(t, sizeof t, "%dK", night_kelvin());
        shown = night_on() == 2 ? tr("Auto") : night_on() ? t : tr("Off");
        image_base_set_image(xf.sw, night_on() ? "switch_on" : "switch_off");
    } else {
        tk_snprintf(t, sizeof t, "%d s", xf.seconds);
        if (!xf.on) shown = tr("Off");
        image_base_set_image(xf.sw, xf.on ? "switch_on" : "switch_off");
    }
    widget_set_text_utf8(xf.label, shown);
    if (switched()) slider_tray_dirty(xf.page);
    if (widget_get_prop_int(xf.slider, "value", 0) != value()) {
        xf.setting = 1; /* its value-changed is no release */
        slider_set_value(xf.slider, value());
        xf.setting = 0;
    }
}

static void take(int n) {
    if (xf.ctx == XFADE_WIDTH) {
        n = n < 0 ? 0 : n >= WIDTH_STEPS ? WIDTH_STEPS - 1 : n;
        if (n == value()) return;
        preview_width(n);
    } else if (xf.ctx >= XFADE_AUTO) { /* shown at once in Auto, saved as the rest (xfade_save) */
        int top = value() > NS_DAY - NS_TICK ? value() : NS_DAY - NS_TICK; /* a later one, kept */
        n = n < 0 ? 0 : n > top ? top : n;
        if (n == value()) return;
        auto_set(xf.ctx - XFADE_AUTO, n);
    } else if (xf.ctx == XFADE_NIGHT) { /* a move turns it on, Auto kept */
        int top = (NS_COOL - NS_WARM) / NS_STEP;
        n = n < 0 ? 0 : n > top ? top : n;
        if (n == value() && night_on()) return;
        /* shown at once, saved as the rest (xfade_save) */
        night_set(night_on() ? night_on() : 1, NS_COOL - n * NS_STEP);
    } else if (xf.ctx == XFADE_RESUME) {
        n = n < RS_MIN ? 0 : n > RS_MAX ? RS_MAX : (n + 2) / 5 * 5; /* the nearest five */
        if (n == resume_min()) return;
        xf.rs_min = n;
    } else if (xf.ctx != XFADE_LENGTH) {
        wheel_set_pct(n); /* rounds and clamps; refresh snaps the slider to the ten */
    } else {
        n = n < 0 ? 0 : n > XF_MAX ? XF_MAX : n;
        if (n == value()) return;
        xf.on = n > 0;
        if (n) xf.seconds = n < XF_MIN ? XF_MIN : n;
    }
    refresh();
}

static int toggle(void *ctx, event_t *event) {
    if (!switched()) return 0;
    if (xf.ctx == XFADE_NIGHT)
        night_set((night_on() + 1) % 3, night_kelvin()); /* Off, On, Auto */
    else
        xf.on = !xf.on;
    refresh();
    return 0;
}
static int step(void *ctx, event_t *event) {
    take(value() + (int)(long)ctx * steps[xf.ctx]);
    return 0;
}
/* A drag's values and its release show and play at once, as every change does. */
static int slid(void *ctx, event_t *event) {
    if (xf.setting) return 0;
    int n = widget_get_prop_int(xf.slider, "value", value());
    if (xf.ctx >= XFADE_AUTO && xf.ctx < XFADE_WIDTH)
        n = (n + 7) / 15 * 15, n = n > NS_DAY - 15 ? NS_DAY - 15 : n; /* a quarter */
    take(n);
    return 0;
}
static int gone(void *ctx, event_t *event) {
    if (xf.page != ctx) return 0;
    xfade_save();
    stop_timer(&xf.press); /* a single press still waiting for its double: it was this page's */
    xf.page = 0, xf.ctx = 0;
    return 0;
}

int xfade_page(widget_t *top) { return xf.page && top == xf.page; }
int width_editing(void) { return xf.page && xf.ctx == XFADE_WIDTH; }

/* The row's click: stock's Boot volume page, its handlers swapped for these; ctx the setting
 * (XFADE_LENGTH and on). */
int xfade_open(void *ctx, event_t *event) {
    int mode = (int)(long)ctx, wheel = mode == XFADE_WHEEL;
    settings();
    if (xf.page) return 0;
    widget_t *wm = window_manager(), *below = window_manager_get_top_window(wm);
    navigator_to("playset/bootvol_page");
    widget_t *page = window_manager_get_top_window(wm);
    if (page == below) return 0;
    widget_t *nav = widget_lookup(page, "view_navbar", 1),
             *title = nav ? widget_get_child(nav, 0) : 0;
    xf.sw = widget_lookup(page, "img_bootswitch", 1);
    xf.view = widget_lookup(page, "view_bootvol", 1);
    xf.slider = widget_lookup(page, "slider_bootvol", 1);
    xf.dec = widget_lookup(page, "img_dec", 1);
    xf.add = widget_lookup(page, "img_add", 1);
    xf.label = widget_lookup(page, "label_vol", 1);
    if (tk_strcmp(widget_get_prop_str(page, "name", ""), "bootvol_page") || !title || !xf.sw ||
        !xf.view || !xf.slider || !xf.dec || !xf.add || !xf.label) {
        window_close(page);
        return 0;
    }
    widget_off_by_func(xf.sw, EVT_CLICK, (void *)BOOTVOL_SWITCH, page);
    widget_off_by_func(xf.dec, EVT_CLICK, (void *)BOOTVOL_DEC, page);
    widget_off_by_func(xf.add, EVT_CLICK, (void *)BOOTVOL_ADD, page);
    widget_off_by_func(xf.slider, EVT_VALUE_CHANGING, (void *)BOOTVOL_CHANGING, page);
    widget_off_by_func(xf.slider, EVT_VALUE_CHANGED, (void *)BOOTVOL_CHANGED, page);
    widget_on(xf.sw, EVT_CLICK, toggle, 0);
    widget_on(xf.dec, EVT_CLICK, step, (void *)-1L);
    widget_on(xf.add, EVT_CLICK, step, (void *)1L);
    widget_on(xf.slider, EVT_VALUE_CHANGING, slid, 0);
    widget_on(xf.slider, EVT_VALUE_CHANGED, slid, 0);
    widget_on(page, EVT_DESTROY, gone, page);
    widget_set_text_utf8(title, mode == XFADE_WIDTH    ? width_title()
                                : mode >= XFADE_AUTO   ? tr(at_title[(mode - XFADE_AUTO) & 1])
                                : mode == XFADE_NIGHT  ? tr("Night Shift")
                                : mode == XFADE_RESUME ? tr("Resume Songs")
                                : wheel                ? tr("Wheel Sensitivity")
                                                       : tr("Crossfade"));
    /* Stock shows and enables it only while Boot volume's switch is on: disabled, touch misses the
     * slider and +/- (#140). */
    widget_set_visible(xf.view, 1, 0);
    widget_set_enable(xf.view, 1);
    slider_number(xf.label);
    xf.ctx = mode;
    page_values(xf.was);
    if (!switched()) widget_set_visible(xf.sw, 0, 0);
    slider_set_min(xf.slider, mode == XFADE_RESUME ? RS_MIN - 5 : wheel ? WHEEL_PCT_MIN : 0);
    slider_set_max(xf.slider, mode == XFADE_WIDTH    ? WIDTH_STEPS - 1
                              : mode >= XFADE_AUTO   ? NS_DAY - NS_TICK
                              : mode == XFADE_NIGHT  ? (NS_COOL - NS_WARM) / NS_STEP
                              : mode == XFADE_RESUME ? RS_MAX
                              : wheel                ? 200
                                                     : XF_MAX);
    slider_set_step(xf.slider, steps[mode]);
    xf.page = page;
    if (switched()) slider_centre_hint(page, mode == XFADE_NIGHT);
    refresh();
    return 0;
}

/* A single centre press, DOUBLE_CLICK_MS on: the switch. */
static int single(const void *info) {
    xf.press = 0;
    toggle(0, 0);
    return 0;
}

/* ringnav(), the page on top: Centre toggles, a double press turns the screen off as on every
 * page, and the wheel sets the length, down to Off. Wheel sensitivity: the wheel a ten a tick
 * (not through +/-, which stock may have disabled), Centre to edit_key, which goes back. */
int xfade_key(widget_t *top, unsigned key) {
    if (!xf.page || top != xf.page) return 0;
    if (key == KEY_CENTER) {
        if (!switched()) return 0;
        int press = center_press(&xf.press, &xf.press_at, single, 0);
        if (press == 2) screen_off();
        return press;
    }
    if (key != KEY_NEXT && key != KEY_PREV) return 0;
    take(value() + (key == KEY_NEXT ? 1 : -1) * steps[xf.ctx]);
    return 1;
}

/* A DSF, DSDIFF or SACD ISO, by its extension. */
int dsd_path(const char *p) {
    const char *e = p ? strrchr(p, '.') : 0;
    return e && (!strcasecmp(e, ".dsf") || !strcasecmp(e, ".dff") || !strcasecmp(e, ".iso"));
}

/* playback_poll, each UI pass: the next change's fade into XFADE_FILE, made whole under another
 * name first as the visualizer's tap is. A fade only when Crossfade and stock's Gapless are on and
 * the next track is another album's (album_cmp), so albums stay gapless; stock Shuffle's next
 * always counts as another album's, and is -2 when not drawn ahead (playback.c shuffle_peek). Its
 * change is a cold start (stock preloads nothing in Shuffle), which the filter's tail waits out
 * (XF_COLD_NS). Each stop moves the count beside the fade, so no tail outlives a stop: status 1 and
 * no file error. An error's status is no stop: stock's dialog timer takes the file away and shows
 * its modal toast, passes running under it, before it plays the next (on_wm_timer_dialog,
 * 0x4f54a0). A stop during a toast isn't counted. */
static int fades_into(void *r) {
    const char *p = P(r, REC_PATH);
    unsigned st[36];
    /* DSD skips the filter; a missing or empty file never plays: nothing would mix the tail */
    if (dsd_path(p)) return 0;
    /* over 2 GB, o32's stat fails: that's a file */
    return !p || p[0] != '/' || (!access(p, 0) && (__xstat(3, p, st) || st[12]));
}
void xfade_poll(int next, int shuffled) {
    void *q = P(mcl_pdeqplaylist, 0);
    unsigned pos = (unsigned)I(MCL_POS, 0), n = q ? deque_size(q) : 0;
    if (!xf.flag && (next == -1 || pos >= n)) return; /* nothing playing on: no config read yet */
    settings();
    if (!xf.on && !xf.flag)
        return; /* an existing word still needs its fade cleared and stops counted */
    if (xf.flag && *xf.flag & XF_MS)
        peq_chain(); /* the fade runs in the filter, once something plays */
    int in = next >= 0 && pos < n && (unsigned)next < n; /* records, not positions: a new queue */
    if (mclGetPlayStatus() != 1)
        xf.counted = 0;
    else if (xf.flag && !xf.counted && access("/tmp/notfile", 0) && access("/tmp/notsupport", 0) &&
             !navigator_window_is_exist("msginfo_dialog"))
        xf.counted = 1, ++xf.stops;
    /* the rows' paths too: Play Next moves rows' bytes, so a row's address can hold another song */
    void *a = in ? deque_at(q, pos) : 0, *b = in ? deque_at(q, (unsigned)next) : 0;
    int key[8] = { xf.on ? xf.seconds * 1000 : 0,
                   *(volatile unsigned char *)MCL_GAPLESS,
                   (int)a,
                   (int)b,
                   shuffled && next != -1 && pos < n,
                   xf.stops,
                   a ? (int)P(a, REC_PATH) : 0,
                   b ? (int)P(b, REC_PATH) : 0 };
    if (key[0] && pod_value(POD_XFADE_SMOOTH)) key[0] |= XF_SMOOTH;
    if (xf.done && !memcmp(key, xf.key, sizeof key)) return;
    memcpy(xf.key, key, sizeof key);
    int fade = key[0] && key[1] && (key[4] || (a != b && album_cmp(a, b))) && (!b || fades_into(b))
                   ? key[0]
                   : 0;
    xf.done = 0; /* until the player is told: a file that cannot be made yet is tried next pass */
    if (!xf.flag && fade && !(xf.flag = shared_int(XFADE_FILE ".tmp", XFADE_FILE))) return;
    if (xf.flag) *xf.flag = fade | (xf.stops & 0x7fff) << XF_STOPS;
    xf.done = 1;
}

/* resume_poll is about to seek the song by itself: a mix under way goes on under the jump. The
 * next change's word clears the mark. */
void xfade_resumed(void) {
    if (xf.flag) *xf.flag |= XF_RESUMED;
}
