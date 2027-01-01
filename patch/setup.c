/* Setup (docs/internals.md#setup): the first-run screens Q2 Pod 2.0 opens over Home once. Welcome,
 * Wi-Fi, Language, Playback, System, Power and Theme, one decision each, then Tips. A screen is the
 * page's rows built again, a settings screen with Continue selected; the rows are Settings' own
 * (settings.c pod_label and pod_click), Auto-shutdown's is the Standby page's (system.c) and the
 * languages are the Language page's (language.c). */
#include "navigation.h"

#define SETUP_CONFIG "/mnt/data/config.ini"

/* The screens, in order. Setup writes its key (SU_WELCOME) when it opens; a key that is missing
 * means Setup has not run. A restart writes the screen Setup opens on at the next start: a
 * language's SU_PLAYBACK, a theme's SU_TIPS. */
enum { SU_WELCOME, SU_WIFI, SU_LANGUAGE, SU_PLAYBACK, SU_SYSTEM, SU_POWER, SU_THEME, SU_TIPS };

static struct {
    widget_t *page;     /* the Setup window, 0 while it is not open */
    widget_t *shutdown; /* Power's Auto-shutdown row's label */
    widget_t *live;     /* the Wi-Fi row's label, or More Languages…', read again each second */
    int screen;         /* the screen on show */
    int lang;           /* the Language screen's row selected as it was built */
    int retry;          /* a failed pack can have left some tables on the card */
    int next;           /* the screen the timer shows next, or -1 to leave Setup */
    int checked;        /* the key has been read this start: Setup opens at most once */
    int alone;          /* Tips opened from System settings: Return closes it */
    int pods[3];        /* each row's Settings row (a POD_* id) on the screen, by index */
    unsigned go;        /* the timer that shows next */
    unsigned tick;      /* the timer that reads live again */
} su __attribute__((section(".scratch")));

/* Stock's and the assets' keys, not literals: tools/langpack.py marks only tr() and N_() literals,
 * and every pack already translates these keys. The assets' keys are their English, so tr() finds
 * them; Wi-Fi, Language, Power and Auto-shutdown are the keys stock's own pages use for those
 * words, which only stock's path translates (tr_key). */
static const char *const titles[] = {
    [SU_WIFI] = "wifiset_wifi", [SU_LANGUAGE] = "system_language",  [SU_PLAYBACK] = "Playback",
    [SU_SYSTEM] = "System",     [SU_POWER] = "system_powermanager", [SU_THEME] = "Theme"
};
static const char *const shutdown_caption = "standbyoff_saver";

/* The Theme rows' detail lines, in the picker's order: each theme's words in the user guide. */
static const char *const lines[THEME_ROWS] = {
    N_("Pill-shaped bars and rounded tiles"),
    N_("Full-width bars in the accent colour"),
    N_("The iPod look: a glossy bar, smaller rows"),
    N_("Classic with flat Quick Settings and prompts"),
};

/* Setup and About share these tips. test/patch.py checks that each English caption and
 * detail fits its row in every theme. */
static const char *const tips[][2] = {
    { N_("Hold Play/Pause"), N_("Options for a song, album or playlist.") },
    { N_("Hold Return"), N_("Opens Now Playing. Hold it again to go back.") },
    { N_("Controls → Shortcut Gesture"), N_("Set a shortcut for Centre + Return.") },
    { N_("Press and release Centre + Return"), N_("Runs your shortcut. Off by default.") },
    { N_("Hold the heart"), N_("On Now Playing: rate the song, 0 to 5 hearts.") },
    { N_("Highlight Library on Home"), N_("Hold Play/Pause to open Update Library.") },
    { N_("Shortcut or Pinned App on Home"), N_("Highlight it and hold Play/Pause to change it.") },
    { N_("Library → Search"), N_("Open with Centre to type with the wheel.") },
    { N_("Swipe down from the top"), N_("Quick Settings. Hold Play/Pause there: volume.") },
    { N_("Push Centre two times"), N_("Screen off. On Now Playing, push one time.") },
    { N_("Controls → Volume Guard"), N_("Turn on: a brush in a pocket keeps the volume.") },
    { N_("Tap the lock in Quick Settings"), N_("Screen off: lock the buttons, volume or both.") },
    { N_("Controls → Wake: Double Press"), N_("A bump in a pocket leaves the screen off.") },
    { N_("Hold Next or Previous"), N_("Screen off: move forward or back in the song.") },
};

static void screen_show(void);
/* A screen change or Setup's end runs from the next UI pass, not in the click that asks for it: the
 * rebuild would free the row being clicked. It waits while another window is over Setup: Centre's
 * click runs from a timer, so a Return in that pass arms this one after it, and the click's
 * question (Auto-shutdown's, Restart to apply?) runs the UI loop with that row in use. */
static int step(const void *ctx) {
    if (window_manager_get_top_window(window_manager()) != su.page) return 8; /* RET_REPEAT */
    if (su.next < 0) {
        window_close(su.page);
    } else {
        su.screen = su.next;
        screen_show();
    }
    return 0;
}
/* Wi-Fi is passed over, either way, while the Q2 is connected. */
static void later(int next) {
    if (next == SU_WIFI && get_wifisignal() > 0) next += next - su.screen;
    su.next = next;
    rearm(&su.go, step, 0);
}

static int setup_closed(void *ctx, event_t *event) {
    stop_timer(&su.go);
    stop_timer(&su.tick);
    su.page = su.shutdown = su.live = 0;
    su.alone = 0;
    return 0;
}

/* The live row as it is now: Wi-Fi's (Connected, the user's Off, a join under way, else On; never
 * smart_wifi_wait, which can switch the radio on), or More Languages… with the pack's install
 * stage while it runs. Read each second, and as Setup comes back to the front: a join finishes
 * after stock's Wi-Fi page is left. */
static void live(void) {
    char s[96]; /* shelf_languages' */
    const char *t = s;
    if (!su.live) return;
    if (su.screen == SU_WIFI)
        tk_snprintf(s, sizeof s, "%s: %s", tr_key(titles[SU_WIFI]),
                    get_wifisignal() > 0               ? tr("Connected")
                    : !g_wififlag && !smart_wifi_off() ? tr("Off")
                    : wifi_connectstatus == 1          ? tr("Connecting…")
                                                       : tr("On"));
    else if (!(t = shelf_languages(0, s)))
        t = tr("More Languages…");
    widget_set_text_utf8(su.live, t);
}
static int live_tick(const void *ctx) {
    live();
    return 8; /* RET_REPEAT */
}
static int setup_front(void *ctx, event_t *event) {
    live();
    return 0;
}
/* Return goes back a screen, and leaves Setup on the first one, as any page does. Tips opened from
 * System settings closes instead: the screen before it is Theme, which is not on show. */
static int setup_keyup(void *ctx, event_t *event) {
    if (I(event, EVENT_KEY) != KEY_RETURN) return 0;
    later(su.alone ? -1 : su.screen - 1);
    return STOP;
}

static int next_click(void *ctx, event_t *event) {
    later(su.screen + 1);
    return 0;
}
static int leave_click(void *ctx, event_t *event) {
    later(-1);
    return 0;
}
static int theme_click(void *ctx, event_t *event) {
    if (theme_setup(theme_rows[(int)(long)ctx])) later(su.screen + 1);
    return 0;
}
static int pod_row_click(void *ctx, event_t *event) {
    return pod_click((void *)(long)su.pods[(int)(long)ctx], event);
}
/* Stock's Wi-Fi page, as Quick Settings' held Wi-Fi tile opens it; its Return comes back here. */
static int wifi_click(void *ctx, event_t *event) {
    navigator_to("systemset/wifi_page");
    return 0;
}
/* A language, its row's index less one (-1 English): another restarts into it, Setup coming back
 * at Playback, written once the language's copy is made (language_pick); the row selected as the
 * screen was built goes on: the one in use, or English when the language in use has no row (its
 * table is not on the card), which it keeps. */
static int lang_click(void *ctx, event_t *event) {
    int r = (int)(long)ctx == su.lang ? 0 : language_pick((int)(long)ctx - 1, 0);
    if (!r) later(su.screen + 1);
    if (r > 0) ringnav_reboot();
    return 0;
}
/* With no link the pack cannot download: the Wi-Fi screen comes up instead, to join one. The pack's
 * job still running (the link lost under it) says to wait, as with a link. ponytail: Smart Wi-Fi's
 * radio off is no link too, which stock's Wi-Fi page wakes; smart_hold would download at once. */
static int more_click(void *ctx, event_t *event) {
    char s[96]; /* shelf_languages' */
    if (get_wifisignal() <= 0 && !shelf_languages(0, s)) {
        later(SU_WIFI);
        return 0;
    }
    shelf_languages(1, s);
    live();
    return 0;
}

/* Auto-shutdown's row: Off, 10min, 30min, 1h, then Off, writing the Standby page's own mode and
 * reloading its countdown. A time that is not one of these is shown as it is, and goes to Off. */
static void shutdown_text(void) {
    /* modes run 0 to 10: the unsigned read is the same value */
    int m = (unsigned char)g_savepower_mode;
    char s[96];
    tk_snprintf(s, sizeof s, "%s: %s", tr_key(shutdown_caption),
                (unsigned)m - 1 < SHUTDOWN_TIMES ? tr_key(shutdown_names[m - 1]) : tr("Off"));
    widget_set_text_utf8(su.shutdown, s);
}
static int shutdown_click(void *ctx, event_t *event) {
    /* modes run 0 to 10: the unsigned read is the same value */
    int m = (unsigned char)g_savepower_mode;
    int next = m == 0 ? 4 : m == 4 ? 8 : m == 8 ? 10 : 0;
    /* Off to on asks while Charge Limit is on, as the Standby page does; the question's loop ran
     * under this click, so the mode must still be Off. */
    if (!m && st.charge_limit && (!shutdown_asked() || (signed char)g_savepower_mode)) return 0;
    if (write_int_config(next, "SYSSET", "SAVEPOWERMODE")) {
        toast(tr("Could not save setting"));
        return 0;
    }
    g_savepower_mode = (unsigned char)next;
    reset_poweroptions_timer(1, 1, 0);
    shutdown_text();
    return 0;
}

/* A Settings row for pod id pod, at index: its label and click are Settings' own. */
static void pod_row(widget_t *view, int index, int pod) {
    su.pods[index] = pod;
    pod_label(widget_get_child(page_row_detail(view, index, "", 0, pod_row_click), 0), pod);
}
static void continue_row(widget_t *view, int index) {
    page_row_detail(view, index, tr("Continue"), 0, next_click);
    ringnav_select(view, index, index + 1);
}

/* Grey lines above a screen's rows, as Shuffle's note, the list moved down under them. */
static void notes(widget_t *view, const char *const *said, int n) {
    widget_t *list = P(view, W_PARENT);
    int y = I(list, W_Y);
    for (int i = 0; i < n; ++i) {
        widget_t *note = text(su.page, 20, y + 24 * i, 335, 24);
        widget_set_prop_int(note, "style:normal:text_color", (int)0xffaaaaaau);
        widget_set_text_utf8(note, said[i]);
        theme_font(note, ROLE_INFO, FONT_ROW);
        widget_set_prop_int(note, "style:normal:font_size", 16);
    }
    widget_move_resize(list, 0, y + 24 * n, 375, I(list, W_H) - 24 * n);
}

static void screen_welcome(void) {
    widget_t *view = page_list(su.page, su.page, 0, tr("Welcome to Q2 Pod"), 2, 48);
    page_row_detail(view, 0, tr("Get Started"), 0, next_click);
    page_row_detail(view, 1, tr("Skip"), 0, leave_click);
    ringnav_select(view, 0, 2);
}
static void screen_wifi(void) {
    widget_t *view = page_list(su.page, su.page, 0, tr_key(titles[SU_WIFI]), 2, 48);
    su.live = widget_get_child(page_row_detail(view, 0, "", 0, wifi_click), 0);
    live();
    continue_row(view, 1);
    const char *said[] = { tr("Wi-Fi is needed to download more languages"),
                           tr("Select Wi-Fi, join a network, then push Return") };
    notes(view, said, 2);
}
static void lang_row(widget_t *view, int i, const char *name, int on) {
    page_row_detail(view, i + 1, name, 0, lang_click);
}
/* English and the card's languages, the one in use selected; More Languages… with a card and no
 * language on the card yet, link or not: with no link, its press leads to the Wi-Fi screen. */
static void screen_language(void) {
    int n = language_offered() + 1, more = (n == 1 || su.retry) && card_mounted();
    widget_t *view = page_list(su.page, su.page, 0, tr_key(titles[SU_LANGUAGE]), n + more, 48);
    su.lang = language_rows(view, lang_row);
    if (more) su.live = widget_get_child(page_row_detail(view, n, "", 0, more_click), 0), live();
    ringnav_select(view, su.lang, n + more);
}
static void screen_playback(void) {
    widget_t *view = page_list(su.page, su.page, 0, tr(titles[SU_PLAYBACK]), 4, 48);
    pod_row(view, 0, POD_ALBUM_GRID);
    pod_row(view, 1, POD_ARTISTS);
    pod_row(view, 2, POD_COVERMODE);
    continue_row(view, 3);
}
static void screen_system(void) {
    widget_t *view = page_list(su.page, su.page, 0, tr(titles[SU_SYSTEM]), 3, 48);
    pod_row(view, 0, POD_TIME24H);
    pod_row(view, 1, POD_KEYTONE);
    continue_row(view, 2);
}
static void screen_power(void) {
    widget_t *view = page_list(su.page, su.page, 0, tr_key(titles[SU_POWER]), 4, 48);
    su.shutdown = widget_get_child(page_row_detail(view, 0, "", 0, shutdown_click), 0);
    shutdown_text();
    pod_row(view, 1, POD_CHARGE);
    pod_row(view, 2, POD_SMART_WIFI);
    continue_row(view, 3);
}
static void screen_theme(void) {
    widget_t *view = page_list(su.page, su.page, 0, tr(titles[SU_THEME]), THEME_ROWS, 64);
    int running = 0;
    for (int i = 0; i < THEME_ROWS; ++i) {
        if (theme_rows[i] == st.theme) running = i;
        page_row_detail(view, i, tr(themes[theme_rows[i]].name), tr(lines[i]), theme_click);
    }
    ringnav_select(view, running, THEME_ROWS);
}
/* Every row's Centre ends Setup. In Setup, a line above them says where they are kept. */
static void screen_tips(void) {
    int n = sizeof tips / sizeof *tips;
    widget_t *view = page_list(su.page, su.page, 0, tr("Tips"), n, 64);
    for (int i = 0; i < n; ++i)
        page_row_detail(view, i, tr(tips[i][0]), tr(tips[i][1]), leave_click);
    const char *line = tr("Tips are also in System settings → About");
    if (!su.alone) notes(view, &line, 1);
    ringnav_select(view, 0, n);
}
static void (*const screens[])(void) = { screen_welcome,  screen_wifi,   screen_language,
                                         screen_playback, screen_system, screen_power,
                                         screen_theme,    screen_tips };

/* Builds su.screen's rows in the page. */
static void screen_show(void) {
    su.live = 0;
    screens[su.screen]();
}

/* netupdate.c: the language pack's install ended. The Language screen is built again from the next
 * pass, language_offered reading the card again. */
void setup_languages(int failed) {
    su.retry = failed;
    if (su.page && su.screen == SU_LANGUAGE) later(SU_LANGUAGE);
}

/* A language pick continues at Playback, a theme pick (including Appearance's over Theme)
 * at Tips. A refused checkpoint leaves the pick on screen for another try. */
int setup_restart(int language) {
    if (!su.page || su.screen != (language ? SU_LANGUAGE : SU_THEME)) return 1;
    return !write_int_config(language ? SU_PLAYBACK : SU_TIPS, "Q2POD", "SETUP");
}

/* Setup's window on screen: the page, its foreground and live timer, and the screen's rows. */
static void page_open_at(int screen, int startup) {
    su.page = page_open("setup_page", setup_closed, setup_keyup);
    if (!su.page) {
        su.alone = 0;
        return;
    }
    /* Consume the saved screen only once its window exists, before building its rows.
     * Run Setup Again and Tips leave the startup and power settings alone. */
    if (startup) {
        if (write_int_config(SU_WELCOME, "Q2POD", "SETUP")) {
            window_close(su.page);
            toast(tr("Could not save setting"));
            return;
        }
        if (screen == SU_WELCOME) {
            if (write_int_config(0, "SYSSET", "STANDBYMODE"))
                toast(tr("Could not save setting"));
            else
                g_standbyflag = 0;
        }
    }
    widget_on(su.page, EVT_WINDOW_FOREGROUND, setup_front, 0);
    rearm(&su.tick, live_tick, 1000);
    su.screen = screen;
    screen_show();
}

/* Run Setup Again in Backup & Reset starts the same walkthrough without changing any preferences.
 */
int setup_again(void *ctx, event_t *event) {
    if (!su.page) page_open_at(SU_WELCOME, 0);
    return 0;
}

/* About's Tips row (settings.c): the Tips screen over it, alone. Nothing is written and
 * Auto-standby stays as it is; Return or a tip's Centre closes it. Does nothing while Setup is
 * open. */
void setup_tips(void) {
    if (su.page) return;
    su.alone = 1;
    page_open_at(SU_TIPS, 0);
}

/* power_poll, each UI pass: Setup opens on the first pass with Home on top and the screen lit, when
 * config.ini is there and has no key, or a screen past Welcome (a language's restart). The key is
 * read once per start (checked): one read decides, and Setup's own write is what keeps it from
 * opening again. */
void setup_poll(void) {
    if (su.checked || su.page || !g_backlight_status) return;
    widget_t *top = window_manager_get_top_window(window_manager());
    if (!top || tk_strcmp(widget_get_prop_str(top, "name", ""), "home_page")) return;
    if (access(SETUP_CONFIG, 0)) return;
    /* toolsReadConfig's line: 255 bytes at most, and "" leaves it alone when missing */
    char v[256] = "";
    toolsReadConfig(SETUP_CONFIG, "Q2POD", "SETUP", v, "");
    su.checked = 1;
    unsigned at = (unsigned)atoi(v);
    if (!*v || at - 1 < SU_TIPS) page_open_at((int)at, 1);
}
