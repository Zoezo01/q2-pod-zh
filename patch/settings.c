/* The settings pages: their rows, Key Lock, Q2 Pod's own settings, Streaming's Configuration,
 * Display, themes, System and About. */
#include "navigation.h"
extern void xfade_row(widget_t *label), wheel_row(widget_t *label), resume_row(widget_t *label),
    mono_row(widget_t *label), swap_row(widget_t *label), night_row(widget_t *label),
    night_menu_row(widget_t *label), auto_row(widget_t *label, int i),
    xfade_gapless_row(widget_t *view);
extern int mono_click(void *ctx, event_t *event), swap_click(void *ctx, event_t *event);
extern int ringnav_reboot(void);

static struct {
    widget_t *sc_check[SVC_MAX]; /* the Configuration page's switch labels, by service */
    widget_t *pod_label[POD_COUNT];
    widget_t *root_label; /* Playback settings' Folder Root row */
    widget_t *listening;
    airpods_t airpods;
} sg __attribute__((section(".scratch")));

/***************************************************************************************************
 * Settings rows and key lock
 **************************************************************************************************/

/* A s_listitem_black list_item in view with a 335x70 s_btn_listitem button; returns the button. */
static widget_t *list_button(widget_t *view) {
    widget_t *item = list_item_create(view, 0, 0, 0, 0);
    widget_use_style(item, "s_listitem_black");
    widget_t *button = button_create(item, 20, 0, 335, 70);
    widget_use_style(button, "s_btn_listitem");
    return button;
}

/* A stock settings-style row (0x4c6c94): a list_button with a 52px icon and a 24px label at x 72
 * (no icon: at x 10, as the Bluetooth page's rows), into adding stock's list_into trailing image
 * with the label narrowed clear of it, as the stock Local Music categories place it. Returns the
 * label. */
widget_t *list_row_core(widget_t *view, const char *icon, int (*click)(void *, event_t *),
                        void *ctx, int w, int into) {
    /* The Library constructor's live words (tools/ipod.py, theme_boot): lib_body and lib_inset. */
    int compact = !tk_strcmp(widget_get_prop_str(view, "name", ""), "scroll_view_localmusic");
    int h = compact ? *(const volatile unsigned short *)LIBRARY_ROW_BODY : 70;
    widget_t *button = list_button(view);
    if (compact) widget_resize(button, 335, h);
    if (click) widget_on(button, EVT_CLICK, click, ctx);
    if (icon) { /* centred, as stock's rows (0x5391cc) */
        widget_t *image = image_create(
            button, compact ? *(const volatile unsigned short *)LIBRARY_ROW_ICON_X : 10, 0,
            SET_STOCK_ICON, h);
        image_base_set_image(image, icon);
        image_set_draw_type(image, IMAGE_DRAW_CENTER);
    }
    widget_t *label = hscroll_label_create(button, icon ? 72 : 10, 0, w, h);
    widget_use_style(label, "s_scrlabel_white24l");
    set_hscroll_label_attribute(label);
    if (into) image_base_set_image(image_create(button, 282, 0, 50, h), "list_into");
    return label;
}

widget_t *list_row(widget_t *view, const char *icon, int (*click)(void *, event_t *), void *ctx) {
    return list_row_core(view, icon, click, ctx, 260, 0);
}

/* A pick page's row: ticked when on, its click given ctx. */
void pick_row(widget_t *view, int on, const char *name, int (*fn)(void *, event_t *), int ctx) {
    widget_set_text_utf8(list_row(view, on ? "select" : "unselect", fn, (void *)(long)ctx), name);
}

/* A settings row that opens a page, its label clear of the chevron. */
static widget_t *list_row_into(widget_t *view, const char *icon, int (*click)(void *, event_t *),
                               void *ctx) {
    return list_row_core(view, icon, click, ctx, 220, 1); /* laid out, to 10 px before its ink */
}

static void value_row(widget_t *label, const char *title, const char *value, int w);
/* Classic's On or Off at 27 px, laid out 42 wide: a switch's title takes the rest */
#define TOGGLE_VALUE_W 48
/* Use the same trailing switch images and hit target as Shanling's settings rows: at screen x 302
 * whether the label sits in a settings button (x 20) or a full-width page row (page_row_detail,
 * peq_ui.c's). */
static void list_switch(widget_t *label, const char *title, int on) {
    widget_t *button = P(label, W_PARENT);
    widget_t *image = widget_lookup(button, "_setting_switch", 0);
    if (!image) {
        int x = 302 - I(button, W_X);
        image = image_create(button, x, 0, 50, I(button, W_H));
        widget_set_name(image, "_setting_switch");
        image_set_draw_type(image, IMAGE_DRAW_CENTER);
        widget_move_resize(label, I(label, W_X), 0, x - I(label, W_X) - 8, I(button, W_H));
    }
    widget_set_text_utf8(label, title);
    image_base_set_image(image, on ? "switch_on" : "switch_off");
}

void list_toggle(widget_t *label, const char *title, int on) {
    if (theme()->set_text)
        value_row(label, title, on ? tr("On") : tr("Off"), TOGGLE_VALUE_W);
    else
        list_switch(label, title, on);
}

/* Classic's settings rows (set_text): the title left and the value right-aligned in the
 * trailing column, w wide to screen x 356, the title's box ending where it starts. set_row moves
 * both 5 px right and stops the value at 355, so a value has 136 px, a switch's 42. Switches read
 * On or Off as values. */
static void value_row(widget_t *label, const char *title, const char *value, int w) {
    widget_t *button = P(label, W_PARENT);
    widget_t *text = widget_lookup(button, "_setting_value", 0);
    if (!text) {
        int x = 356 - I(button, W_X) - w;
        text = hscroll_label_create(button, x, 0, w, I(button, W_H));
        widget_set_name(text, "_setting_value");
        widget_use_style(text, "s_scrlabel_white20r");
        hscroll_label_set_only_focus(text, 1);
        hscroll_label_set_ellipses(text, 1);
        widget_move_resize(label, I(label, W_X), 0, x - I(label, W_X), I(button, W_H));
    }
    widget_set_text_utf8(label, title);
    widget_set_text_utf8(text, value);
    theme_font(text, ROLE_TITLE, FONT_ROW);
    /* 中文版：右列的值用普通文字色（主题墨色），不要跟着原厂的红色样式走成强调色 */
    text_ink(text, 0xff000000u | scheme()->ink, 1);
}
void list_value(widget_t *label, const char *title, const char *value) {
    value_row(label, title, value, 142);
}

/* Under a set without stock's toolbars (toolbar 0) a page's switch is a row: stock's img_switch
 * stays, hidden with its toolbar, for stock's callbacks to find by name, and the row's click is
 * its click. A click rebuilds Lock Screen's list, this row with it, so it waits for the next loop
 * pass. Under Lock Screen the row is first in the list; the Sleep Timer's list-less page has it
 * over its fields, tools/ipod.py moving them down. The row reads what the image shows. */
#define SWITCH_ROW "_switch_row"
static void switch_text(widget_t *win, widget_t *label) {
    widget_t *sw = widget_lookup(win, "img_switch", 1);
    list_toggle(label, widget_lookup(win, "view_sleep", 1) ? tr("Sleep Timer") : tr("Lock Screen"),
                sw && !tk_strcmp(widget_get_prop_str(sw, "image", ""), "switch_on"));
}
static int switch_due(const void *info) {
    widget_t *win = window_manager_get_top_window(window_manager());
    widget_t *sw = win ? widget_lookup(win, "img_switch", 1) : (void *)0;
    char click[0x30];
    if (!sw) return 0;
    stock_dispatch_trampoline(sw, pointer_event_init(click, EVT_CLICK, sw, 0, 0));
    widget_t *label = widget_lookup(win, SWITCH_ROW, 1); /* Lock Screen's is new, and right */
    if (label) switch_text(win, label);
    return 0;
}
int switch_click(void *ctx, event_t *event) {
    timer_add(switch_due, (void *)0, 0);
    return 0;
}
void switch_row(widget_t *win, widget_t *view) {
    if (geom_val(V_TOOLBAR)) return;
    widget_t *label = list_row(view, (const char *)0, switch_click, (void *)0);
    widget_set_name(label, SWITCH_ROW);
    switch_text(win, label);
    widget_restack(P(P(label, W_PARENT), W_PARENT), 0);
}
extern int stock_sleeptimer_trampoline(widget_t *win, void *ctx);
int ringnav_sleeptimer(widget_t *win, void *ctx) {
    int result = stock_sleeptimer_trampoline(win, ctx);
    if (win && !geom_val(V_TOOLBAR)) {
        int h = geom_val(V_SET_ROW);
        widget_t *button = button_create(win, 0, 0, 375, h);
        widget_use_style(button, "s_btn_listitem");
        widget_on(button, EVT_CLICK, switch_click, (void *)0);
        widget_t *label = hscroll_label_create(button, geom_val(V_TEXT_X), 0, 200, h);
        widget_use_style(label, "s_scrlabel_white24l");
        set_hscroll_label_attribute(label);
        widget_set_name(label, SWITCH_ROW);
        switch_text(win, label);
        theme_font(label, ROLE_TITLE, FONT_ROW);
    }
    return result;
}

/* A settings row's "Title: value" text; a set_text theme shows it as list_value, its bare text
 * (Accent's name) under Accent. */
void row_label(widget_t *label, const char *text) {
    if (!theme()->set_text) {
        widget_set_text_utf8(label, text);
        return;
    }
    const char *value = text, *sep = 0;
    for (const char *p = text; *p; ++p) {
        if (p[0] == ':') {
            sep = p, value = p + 1;
            if (*value == ' ') value++;
            break;
        }
        if ((unsigned char)p[0] == 0xEF && (unsigned char)p[1] == 0xBC &&
            (unsigned char)p[2] == 0x9A) { /* 全角冒号 ： */
            sep = p, value = p + 3;
            if (*value == ' ') value++;
            break;
        }
    }
    char head[128];
    const char *title = tr("Accent");
    if (sep) { /* 标题是冒号之前的那一段（中英文冒号都支持） */
        unsigned n = (unsigned)(sep - text);
        if (n >= sizeof head) n = sizeof head - 1;
        memcpy(head, text, n);
        head[n] = 0;
        title = head;
    }
    list_value(label, title, value);
}

/* item's place in list, comma separated, or 0; an empty item is never in it. */
char *csv_find(char *list, const char *item) {
    unsigned n = strlen(item);
    for (char *p = list, *e; n && *p; p = e + !!*e) {
        for (e = p; *e && *e != ','; ++e) {}
        if ((unsigned)(e - p) == n && !memcmp(p, item, n)) return p;
    }
    return 0;
}

/* item taken out of list, or added within size bytes: 1 added, 0 taken out (or empty, left
 * out), -1 no room. */
int csv_toggle(char *list, unsigned size, const char *item) {
    char *p = csv_find(list, item), *from;
    unsigned n = strlen(item), k = strlen(list);
    if (!n) return 0;
    if (p) {
        from = p + n + (p[n] == ',');
        if (!p[n] && p != list) --p; /* the last: its comma goes with it */
        while ((*p++ = *from++)) {}
        return 0;
    }
    if (k + !!k + n >= size) return -1;
    if (k) list[k++] = ',';
    memcpy(list + k, item, n + 1);
    return 1;
}

/* w's text isn't s. AWTK keeps a widget's text as UTF-32, which widget_get_prop_str(w, "text")
 * never returns, so a compare through it always differs and every set repaints. */
int text_differs(widget_t *w, const char *s) {
    char cur[512] = ""; /* stock writes nothing when it doesn't fit */
    return widget_get_text_utf8(w, cur, sizeof cur) || strcmp(cur, s);
}

/* Stock modes, only with the screen off: 1 locks wheel volume, 2 the buttons, 3 both.
 * KEY_LOCKOUT is the separate, temporary debounce after a button press. */
const char *const lock_names[] = { N_("Off"), N_("Everything"), N_("Buttons only"),
                                   N_("Volume only") };
int lock_choice(void) {
    if (g_keylock_flag && (g_keylock_mode < 1 || g_keylock_mode > 3)) {
        g_keylock_mode = 3; /* an unknown mode locks Everything */
        write_int_config(3, "SYSSET", "LOCKMODE");
    }
    return g_keylock_flag ? 4 - g_keylock_mode : 0;
}
void lock_set(int choice) {
    g_keylock_mode = (unsigned char)(choice ? 4 - choice : 3);
    g_keylock_flag = choice != 0;
    write_int_config(g_keylock_mode, "SYSSET", "LOCKMODE");
    write_int_config(g_keylock_flag, "SYSSET", "LOCKFLAG");
}
static void check_pick(widget_t *view, int choice) {
    for (unsigned i = 0; view && i < widget_count_children(view); ++i) {
        widget_t *button = widget_get_child(widget_get_child(view, i), 0);
        image_base_set_image(widget_get_child(button, 0), (int)i == choice ? "select" : "unselect");
    }
}
static int lock_pick(void *ctx, event_t *event) {
    lock_set((int)(long)ctx);
    widget_t *win = window_manager_get_top_window(window_manager());
    check_pick(widget_lookup(win, "scroll_view_keylock", 1), lock_choice());
    return 0;
}
int ringnav_keylock_rows(widget_t *win) {
    widget_t *view = win ? widget_lookup(win, "scroll_view_keylock", 1) : 0;
    if (!view) return 0;
    widget_destroy_children(view);
    int choice = lock_choice();
    for (int i = 0; i < 4; ++i) pick_row(view, i == choice, tr(lock_names[i]), lock_pick, i);
    return 0;
}

/***************************************************************************************************
 * Q2 Pod settings and settings pages
 **************************************************************************************************/

/* Power's Charge limit and Wake (docs/internals.md#charge-limit, #wake), Q2POD CHARGELIMIT and
 * WAKEDOUBLE in config.ini, Display's Artist albums
 * (ARTISTCF), Playback's Year order (YEAROLD, coverflow_albums.c's year ranks) and Artists, which
 * is stock's own PLAYSET ARTISTTYPE (artist_type, the artist page's switch;
 * docs/internals.md#album-artists), and Bluetooth's Resume on connect (RESUME, so a missing key
 * holds playback; docs/internals.md#resume-on-connect), and the Lock screen's Clock (LOCKCLOCK,
 * lockscreen.c; docs/internals.md#lock-screen), and Playback's Artist album order (ARTISTAZ), and
 * Power's Volume guard (VOLGUARD, playback.c's wheel_guard; docs/internals.md#volume-guard), and
 * Display's Hold Return (HOLDRETURN, compact_now_playing; docs/ipod.md#hold-return), and Power's
 * Standby limit (STANDBYLIMIT, ringnav_standby; docs/internals.md#standby-limit), and Bluetooth's
 * Control Device Volume (BTVOLLINK, bt_audio_ready; docs/internals.md#headset-controls-and-volume),
 * and Power's Smart Wi-Fi (SMARTWIFI, smart_poll; docs/internals.md#smart-wi-fi), and Display's
 * Fast Navigation (BIGLIBRARY, Cover Flow's letters; docs/internals.md#coverflow-thumb) and
 * Playlist View (PLAYLISTCF).
 */
/* Bluetooth's Control Device Volume on: the Q2's volume is the device's own (bt_audio_ready). */
static int bt_vol_link __attribute__((section(".scratch")));
/* Bluetooth's Receive Audio (BTRECEIVE), on unless the key is 0: headset.c headset_bt_service. */
static int bt_receive __attribute__((section(".scratch")));
/* Bluetooth's Auto Reconnect (BTAUTO), on unless the key is 0: headset.c headset_bt_autolink. */
static int bt_auto __attribute__((section(".scratch")));
/* Appearance's Hide Apps, Hide Games, Hide App Store and Hide Hi-Res (HIDEAPPS, HIDEGAMES,
 * HIDESTORE, HIDEHIRES), then Hide Genres to Hide Upload Scrobbles: Library's rows, gone at its
 * next open (home.c ringnav_localmusic). */
static int hide_lib[14] __attribute__((section(".scratch")));
/* Display's Log Failed Artwork (CFARTLOG): coverflow_art.c build_art. */
static int cf_art_log __attribute__((section(".scratch")));
/* Display's Hide Duplicate Albums and Hide Duplicate Songs (CFDUPALBUMS, CFDUPSONGS):
 * coverflow_albums.c music_albums and coverflow_cover_tracks. */
static int cf_dups[2] __attribute__((section(".scratch")));
/* Library & Folders' Split Artists and Split Genres (SPLITARTISTS, SPLITGENRES): tag_split.c. */
static int split_on[2] __attribute__((section(".scratch")));
static int added_albums __attribute__((section(".scratch")));
static int np_anim __attribute__((section(".scratch")));
static int tidal_title __attribute__((section(".scratch")));
static int album_strip __attribute__((section(".scratch"))); /* 中文版：忽略专辑格式后缀 */
/* Library & Folders' Disc Headings (DISCHEADINGS), on unless the key is 0: discs.c disc_head. */
static int disc_heads __attribute__((section(".scratch")));
/* The Lock Screen's Layout, Background, Slider, Return Unlocks and Wheel Unlocks
 * (LOCKLAYOUT, LOCKGROUND, LOCKSLIDER, LOCKRETURN, LOCKWHEEL): lockscreen.c and lock_glance.c read
 * them as each lock window opens, Return Unlocks at each Return and Wheel Unlocks at each tick. */
static int lock_rows[5] __attribute__((section(".scratch")));
static const struct {
    int *value;
    const char *key;
} pods[] = { { &st.charge_limit, "CHARGELIMIT" },
             { &st.wake_double, "WAKEDOUBLE" },
             { &st.artist_cf, "ARTISTCF" },
             { &st.year_old, "YEAROLD" },
             { 0, 0 },
             { &st.resume, "RESUME" },
             { &st.lock_clock, "LOCKCLOCK" },
             { &st.artist_az, "ARTISTAZ" },
             { &wheel_guard, "VOLGUARD" },
             { &st.hold_home, "HOLDRETURN" },
             { &st.standby_limit, "STANDBYLIMIT" },
             { &bt_vol_link, "BTVOLLINK" },
             { 0, 0 },
             { 0, 0 },
             { &st.eq_output, "EQOUTPUT" },
             { 0, 0 },
             { 0, 0 },
             { &st.smart_wifi, "SMARTWIFI" },
             { 0, 0 },
             { 0, 0 },
             { &st.big_library, "BIGLIBRARY" },
             { &st.playlist_cf, "PLAYLISTCF" },
             { &st.scan_durations, "SCANDURATIONS" },
             { &st.cf_position, "CFPOSITION" },
             { &st.hide_stream, "HIDESTREAM" },
             { &st.hide_folder, "HIDEFOLDER" },
             { &st.remind_daily, "REMINDDAILY" },
             { 0, 0 },
             { &hide_lib[0], "HIDEAPPS" },
             { &hide_lib[1], "HIDEGAMES" },
             { &hide_lib[2], "HIDESTORE" },
             { &hide_lib[3], "HIDEHIRES" },
             { &bt_receive, "BTRECEIVE" },
             { &cf_art_log, "CFARTLOG" },
             { &cf_dups[0], "CFDUPALBUMS" },
             { &cf_dups[1], "CFDUPSONGS" },
             { &lock_rows[0], "LOCKLAYOUT" },
             { &lock_rows[1], "LOCKGROUND" },
             { &lock_rows[2], "LOCKSLIDER" },
             { &lock_rows[3], "LOCKRETURN" },
             { &lock_rows[4], "LOCKWHEEL" },
             { &sr_setting, "SAMPLERATE" },
             { &st.crossfeed, "CROSSFEED" },
             { &split_on[0], "SPLITARTISTS" },
             { &split_on[1], "SPLITGENRES" },
             { &st.album_skip, "ALBUMSKIP" },
             { &disc_heads, "DISCHEADINGS" },
             { 0, 0 },
             { &bt_auto, "BTAUTO" },
             { &hide_lib[4], "HIDEGENRES" },
             { &hide_lib[5], "HIDEERA" },
             { &hide_lib[6], "HIDERATINGS" },
             { &hide_lib[7], "HIDEADDED" },
             { &hide_lib[8], "HIDERECENT" },
             { &hide_lib[9], "HIDEPLAYED" },
             { &hide_lib[10], "HIDELONG" },
             { &hide_lib[11], "HIDEPODCASTS" },
             { &hide_lib[12], "HIDEAUDIOBOOKS" },
             { &hide_lib[13], "HIDESCROBBLES" },
             { &added_albums, "ADDEDALBUMS" },
             { &tidal_title, "TIDALTITLE" },
             { &np_anim, "NPANIM" },
             { &album_strip, "ALBUMSTRIP" },
             { 0, 0 } }; /* POD_LIBRARY_FILL: 中文分支自有 action，无值无 key */
_Static_assert(sizeof pods / sizeof *pods == POD_COUNT, "a pods row per row");
/* STANDBYLIMIT 3 stays 24 h. Cycle through 12 h (4) between 8 h and 24 h. */
static const unsigned char standby_next[] = { 1, 2, 4, 0, 3 };
const unsigned standby_hours[] = { 0, STANDBY_LIMIT_1, STANDBY_LIMIT_2, STANDBY_LIMIT_3,
                                   STANDBY_LIMIT_4 };
_Static_assert(sizeof standby_hours / sizeof *standby_hours == sizeof standby_next,
               "hours for each Standby Limit choice");
const char *pod_key(unsigned i) { return pods[i].key; }
int pod_choices(unsigned i) {
    if (i == POD_STANDBY) return sizeof standby_next;
    if (i == POD_CROSSFEED) return 4;
    return i == POD_ARTIST_CF || i == POD_LOCKGROUND || i == POD_LOCKSLIDER ? 3 : 2;
}
void pod_settings(void) {
    if (st.pod_read) return;
    for (unsigned i = 0; i < sizeof pods / sizeof *pods; ++i)
        if (pods[i].key) /* Artist albums and Playlist View default to Coverflow, Update
                            Notifications, Receive Audio, Return Unlocks, Disc Headings, Auto
                            Reconnect, Scan Song Durations, Hide Duplicate Albums and Songs,
                            and Animate Now Playing to On */
            *pods[i].value =
                config_value("Q2POD", pods[i].key, pod_choices(i),
                             i == POD_ARTIST_CF || i == POD_REMIND_DAILY || i == POD_BT_RECEIVE ||
                                 i == POD_LOCKRETURN || i == POD_DISC_HEADS || i == POD_BT_AUTO ||
                                 i == POD_PL_CF || i == POD_SCAN_DURATIONS || i == POD_NP_ANIM ||
                                 i == POD_CF_DUP_ALBUMS || i == POD_CF_DUP_SONGS);
    st.pod_read = 1;
}
/* A pod_rows row's value (POD_*, one with a pods entry), read once from config.ini. */
int pod_value(int i) {
    pod_settings();
    return *pods[i].value;
}
/* Advanced EQ's row. Turned off, what plays stays. */
void ringnav_eq_output_toggle(void) {
    pod_settings();
    st.eq_output = !st.eq_output;
    write_int_config(st.eq_output, "Q2POD", "EQOUTPUT");
    if (!st.eq_output) eq_output_forget();
}
/* read_artistype_value (a Library list's or artist page's init) and boot (playback.c
 * ringnav_bootmode): Artists as stock reads it, PLAYSET ARTISTTYPE, but Album Artist when no choice
 * is saved; stock writes the key only when Artists or the artist page's switch toggles. */
void ringnav_read_artistype(void) {
    I(artist_type, 0) = config_value("PLAYSET", "ARTISTTYPE", 2, 1);
}
/* checkBluetoothStatus' player_save_start(0) once a headset's A2DP comes up (tools/build.py
 * BT_CONNECT_START): player_save_stop stopped the local or Tidal queue, and stock restarts it
 * unpaused, so a paused queue plays, and a stopped one starts over whatever owns playback
 * (mclStartPlayer's hook yields a source app and a station). Resume on connect off (the default):
 * a queue that was playing goes on, a paused one comes back paused, and nothing else starts. A
 * card game with the sound (addon.c) keeps it either way. */
int ringnav_bt_connect_start(int pause) {
    if (addon_game_audio()) return 0;
    if (pod_value(POD_RESUME)) return player_save_start(pause);
    int saved = media_owner() == 1 ? mclGetSavePlayStatus() : 0; /* 2 playing, 3 paused */
    return saved == 2 || saved == 3 ? player_save_start(saved == 3) : 0;
}
/* Appearance's Hide page uses system switches in every theme, Home first, then Library in row
 * order. */
static const unsigned char hides[] = { POD_HIDE_STREAM,   POD_HIDE_FOLDER,   POD_HIDE_GENRES,
                                       POD_HIDE_ERA,      POD_HIDE_RATINGS,  POD_HIDE_ADDED,
                                       POD_HIDE_RECENT,   POD_HIDE_PLAYED,   POD_HIDE_HIRES,
                                       POD_HIDE_LONG,     POD_HIDE_PODCASTS, POD_HIDE_AUDIOBOOKS,
                                       POD_HIDE_APPS,     POD_HIDE_GAMES,    POD_HIDE_STORE,
                                       POD_HIDE_SCROBBLES };

void pod_text(int i) {
    static const char *const names[][4] = {
        { N_("Charge Limit (%u%%)") },
        { N_("Wake: Single Press"), N_("Wake: Double Press") },
        { N_("Artist View: Grid"), N_("Artist View: Cover Flow"), N_("Artist View: List") },
        { N_("Year Order: Newest First"), N_("Year Order: Oldest First") },
        { N_("Artists: Artist"), N_("Artists: Album Artist") },
        { N_("Resume on Connect") },
        { N_("Clock: Standard"), N_("Clock: Large") },
        { N_("Artist Album Order: Year"), N_("Artist Album Order: A–Z") },
        { N_("Volume Guard") },
        { N_("Hold Return: Recent"), N_("Hold Return: Home") },
        { N_("Standby Limit: Off"), N_("Standby Limit: %u h") },
        { N_("Control Device Volume") },
        { 0 }, /* Sort's from coverflow.c */
        { N_("Refresh Cover Flow") },
        { 0 }, /* EQ per Output: a switch */
        { N_("Key Tone") },
        { N_("In-Vehicle Mode") },
        { N_("Smart Wi-Fi") },
        { N_("Enlarged Album Art") },
        { N_("Folder Album Cover") },
        { N_("Fast Navigation") },
        { N_("Playlist View: List"), N_("Playlist View: Cover Flow") },
        { N_("Scan Song Durations") },
        { N_("Position Bar") },
        { N_("Hide Streaming") },
        { N_("Hide Folder") },
        { N_("Update Notifications: Off"), N_("Update Notifications: On") },
        { N_("Album View: List"), N_("Album View: Grid") },
        { N_("Hide Apps") },
        { N_("Hide Games") },
        { N_("Hide App Store") },
        { N_("Hide Hi-Res") },
        { N_("Receive Audio") },
        { N_("Log Failed Artwork") },
        { N_("Hide Duplicate Albums") },
        { N_("Hide Duplicate Songs") },
        { N_("Layout: Default"), N_("Layout: At a Glance") },
        { N_("Background: Cover Colour"), N_("Background: Plain"),
          N_("Background: Blurred Cover") },
        { N_("Slider: Flat"), N_("Slider: Classic"), N_("Slider: Off") },
        { N_("Return Unlocks") },
        { N_("Wheel Unlocks") },
        { N_("Show Sample Rate") },
        { N_("Crossfeed: Off"), N_("Crossfeed: Low"), N_("Crossfeed: Medium"),
          N_("Crossfeed: High") },
        { N_("Split Artists") },
        { N_("Split Genres") },
        { N_("Album Skip") },
        { N_("Disc Headings") },
        { N_("24-Hour") },
        { N_("Auto Reconnect") },
        { N_("Hide Genres") },
        { N_("Hide Era") },
        { N_("Hide Ratings") },
        { N_("Hide Recently Added") },
        { N_("Hide Recently Played") },
        { N_("Hide Most Played") },
        { N_("Hide Long Songs") },
        { N_("Hide Podcasts") },
        { N_("Hide Audiobooks") },
        { N_("Hide Upload Scrobbles") },
        { N_("Recently Added: Songs"), N_("Recently Added: Albums") },
        { N_("Tidal Downloads: Newest"), N_("Tidal Downloads: Title") },
        { N_("Animate Now Playing") },
        { N_("Ignore Album Format Suffix") },
        { N_("Fill Covers & Lyrics") },
    };
    if (!sg.pod_label[i]) return; /* its row has gone (setting_gone) */
    _Static_assert(sizeof names / sizeof *names == POD_COUNT, "a names entry per row");
    if (i == POD_LIBRARY_FILL) { /* 中文版：这一行显示补全进度，不是固定名字 */
        char t[64];
        library_fill_text(t, sizeof t);
        widget_set_text_utf8(sg.pod_label[i], t);
        return;
    }
    if (i == POD_CF_SORT) { /* the Sort card's words, as Cover Flow's page holds the row */
        widget_set_text_utf8(sg.pod_label[i], coverflow_sort_name());
        return;
    }
    int v = i == POD_ARTISTS       ? I(artist_type, 0) == 1
            : i == POD_ALBUM_GRID  ? I(album_modetype, 0) == 1
            : i == POD_KEYTONE     ? g_keytone_flag != 0
            : i == POD_CARMODE     ? g_carmode != 0
            : i == POD_COVERMODE   ? g_bigcovermode == 1
            : i == POD_FOLDERCOVER ? g_foldercover_flag != 0
            : i == POD_TIME24H     ? g_time24h_flag != 0
            : pods[i].value        ? *pods[i].value
                                   : 0;
    const char *toggle = names[i][0] && !names[i][1] && i != POD_CF_REFRESH ? tr(names[i][0]) : 0;
    char room[128];
    const char *text = toggle ? toggle : tr(names[i][i == POD_STANDBY ? !!v : v]);
    if (i == POD_STANDBY && !g_standbyflag) /* only Auto-standby's timer starts a Standby */
        text = tr("Standby Limit: Standby Off");
    else if (i == POD_CHARGE || (i == POD_STANDBY && v))
        tk_snprintf(room, sizeof room, text, i == POD_CHARGE ? CHARGE_STOP : standby_hours[v]),
            text = room;
    for (unsigned k = 0; k < sizeof hides; ++k)
        if (hides[k] == i) {
            list_switch(sg.pod_label[i], text, v);
            return;
        }
    if (toggle)
        list_toggle(sg.pod_label[i], text, v);
    else
        widget_set_text_utf8(sg.pod_label[i], text);
    /* Stock's rows, so stock's translations */
    if (i == POD_KEYTONE) widget_set_tr_text(sg.pod_label[i], "system_keytone");
    if (i == POD_CARMODE) widget_set_tr_text(sg.pod_label[i], "system_carmode");
    if (i == POD_COVERMODE) widget_set_tr_text(sg.pod_label[i], "playset_covermode");
    if (i == POD_FOLDERCOVER) widget_set_tr_text(sg.pod_label[i], "playset_foldercover");
    if (i == POD_TIME24H) widget_set_tr_text(sg.pod_label[i], "timedate_24h");
}
/* Centre or tap toggles and saves. Charge limit takes effect on the next UI loop pass
 * (power_poll), Smart Wi-Fi within SMART_POLL_MS; Artists on the next load of an artist list, as
 * the artist page's switch does; Album View at Albums' next open, or at once on one that is open;
 * Fast Navigation's letters at the next spin, its half copies at Cover Flow's next idle pass;
 * Standby limit at the next Standby; Sort and Refresh Cover Flow at Cover Flow's next open
 * (coverflow.c), Refresh with a toast, as it changes nothing in view. */
int pod_click(void *ctx, event_t *event) {
    int i = (int)(long)ctx;
    /* 中文版：补全行先处理，不再读 40 项配置；它的点击最重要 */
    if (i == POD_LIBRARY_FILL) {
        if (library_fill_running())
            library_fill_cancel(), toast(tr("Stopped filling"));
        else if (library_fill_start() && library_fill_open()) {
            int a = 0, s = 0, d = 0;
            char m[192], base[96];
            library_fill_counts(&a, &s, &d);
            tk_snprintf(base, sizeof base, tr("Fill started: %d albums, %d songs"), a, s);
            tk_snprintf(m, sizeof m, "%s%s%s", base, d & 1 ? tr(" (album query failed)") : "",
                        d & 2 ? tr(" (song query failed)") : "");
            toast(m);
        } else
            toast(tr("No songs on the card to fill"));
        pod_text(i);
        return 0;
    }
    pod_settings();
    if (i == POD_ALBUM_STRIP) { /* 中文版：忽略专辑格式后缀 */
        album_strip = !album_strip;
        write_int_config(album_strip, "Q2POD", "ALBUMSTRIP");
        int ok = album_strip_apply();
        toast(!album_strip ? tr("Album format suffix filter off; rescan to restore names")
                           : ok ? tr("Album format suffix removed; rescan to restore names")
                                : tr("Library is busy; try again later"));
        pod_text(i);
        return 0;
    }
    if (i == POD_STANDBY && !g_standbyflag) { /* the limit kept as it is */
        toast(tr("Turn on Auto-standby first"));
        return 0;
    }
    if (i == POD_CF_SORT)
        coverflow_sort_step();
    else if (i == POD_CF_REFRESH) {
        coverflow_refresh_art();
        toast(tr("Cover Flow rebuilds artwork next time"));
    } else if (i == POD_ARTISTS) {
        int v = I(artist_type, 0) != 1;
        I(artist_type, 0) = v;
        write_int_config(v, "PLAYSET", "ARTISTTYPE");
    } else if (i == POD_ALBUM_GRID) {
        album_view_toggle();
    } else if (i == POD_KEYTONE) {
        g_keytone_flag = !g_keytone_flag;
        write_int_config(g_keytone_flag, "SYSSET", "KEYTONE");
        /* Click With Headphones, built just after this row on Controls, shows while it is on.
         * Setup's Key Tone has no such row: its click must not reach the one Controls left. */
        widget_t *top = window_manager_get_top_window(window_manager());
        if (st.setting_label[9] && top &&
            tk_strcmp(widget_get_prop_str(top, "name", ""), "setup_page")) {
            widget_t *item = P(P(st.setting_label[9], W_PARENT), W_PARENT);
            widget_set_visible(item, g_keytone_flag != 0, 0);
            widget_layout(P(item, W_PARENT));
        }
    } else if (i == POD_CARMODE) {
        g_carmode = !g_carmode;
        write_int_config(g_carmode, "SYSSET", "CARMODE");
        g_carmode_state = 0;         /* as stock's row (0x4d3bd0) */
    } else if (i == POD_COVERMODE) { /* these two as stock's rows (0x4c0884) */
        g_bigcovermode = g_bigcovermode != 1;
        write_int_config(g_bigcovermode, "PLAYSET", "COVERMODE");
    } else if (i == POD_FOLDERCOVER) {
        g_foldercover_flag = !g_foldercover_flag;
        write_int_config(g_foldercover_flag, "PLAYSET", "FOLDERCOVER");
    } else if (i == POD_TIME24H) { /* the status bar's clock_show sees the flag change itself */
        g_time24h_flag = !g_time24h_flag;
        write_int_config(g_time24h_flag, "SYSSET", "TIME24H");
    } else {
        int *value = pods[i].value;
        *value = i == POD_STANDBY ? standby_next[*value] : (*value + 1) % pod_choices(i);
        write_int_config(*value, "Q2POD", pods[i].key);
        if (i == POD_SCAN_DURATIONS && !*value) durations_cancel();
        if (i == POD_CF_POSITION) coverflow_position_reset();
        if (i == POD_HIDE_STREAM || i == POD_HIDE_FOLDER) coverflow_home_layout();
        if (i == POD_SAMPLERATE && bar_rate_stale()) bar_repaint(0); /* the tick's read, now */
        /* Layout: the Lock Screen page's rows again (Clock is Default's); the next lock window
         * takes it */
        if (i == POD_LOCKLAYOUT) lockscreen_layout_turned(window_of(sg.pod_label[i]));
        st.charge_at = 0;
        /* Control Device Volume: off, stock's gain back at once; on, bt_volume_poll's next pass
         * sends the Q2's level to the device. */
        if (i == POD_BT_LINK && mclGetOutputWay() == 1)
            headset_volume_reset(), device_set_volume(g_volume, 0);
        /* Receive Audio: the direction at the next link, bluealsa's sink at Bluetooth's next on */
        if (i == POD_BT_RECEIVE) toast(tr("Turn Bluetooth off and on to apply"));
    }
    pod_text(i);
    return 0;
}
static int setting_gone(void *label, event_t *event);
/* A row pod_rows or Setup (setup.c) builds for pod id i: its label is kept here until the row is
 * destroyed, so pod_text and pod_click write the row it shows. */
void pod_label(widget_t *label, int i) {
    pod_settings();
    widget_on(label, EVT_DESTROY, setting_gone, label);
    sg.pod_label[i] = label;
    pod_text(i);
}
/* ---- 中文版：补全封面与歌词，跑的时候独占一屏，Return 就是停止 ---- */
static widget_t *fill_win, *fill_head, *fill_note;

static int fill_page_keyup(void *ctx, event_t *event) {
    if (I(event, EVENT_KEY) != KEY_RETURN) return 0;
    library_fill_cancel();
    return 11; /* RET_STOP: the page closes itself */
}

static int fill_page_closed(void *ctx, event_t *event) {
    fill_win = 0, fill_head = 0, fill_note = 0;
    return 0;
}

/* The fill's own screen: nothing else runs beside it, and Return is the one way out. */
int library_fill_open(void) {
    if (fill_win) return 1;
    if (!(fill_win = page_open("fill_page", fill_page_closed, fill_page_keyup))) return 0;
    fill_head = text(fill_win, 24, 132, 327, 34);
    widget_set_text_utf8(fill_head, tr("Fill Covers & Lyrics"));
    theme_font(fill_head, ROLE_TITLE, FONT_ROW);
    fill_note = text(fill_win, 24, 180, 327, 96);
    widget_set_text_utf8(fill_note, tr("Preparing…"));
    theme_font(fill_note, ROLE_TITLE, FONT_ROW);
    return 1;
}

int library_fill_page_text(void) {
    if (!fill_win || !fill_note) return 0;
    char t[96];
    library_fill_text(t, sizeof t);
    widget_set_text_utf8(fill_note, t);
    return 1;
}

/* Done or stopped: the screen goes (onlinematch.c lf_finish). */
void library_fill_close(void) {
    widget_t *w = fill_win;
    if (!w) return;
    fill_win = 0, fill_head = 0, fill_note = 0;
    window_manager_close_window_force(window_manager(), w);
}

/* The fill's row while it runs (ringnav_sleep): at most once a second; the page owns progress. */
void library_fill_row_text(void) {
    static unsigned last;
    unsigned at = (unsigned)time_now_ms();
    if (at - last < 1000) return;
    last = at;
    if (library_fill_page_text()) return;
}

void pod_rows(widget_t *win, const char *view_name, int first, int n, const char *const *icons) {
    widget_t *view = win ? widget_lookup(win, view_name, 1) : (void *)0;
    pod_settings();
    for (int i = 0; view && i < n; ++i)
        pod_label(list_row(view, icons[i], pod_click, (void *)(long)(first + i)), first + i);
}

/* systemset_powermanager_page_init and playset_playset_page_init: stock builds its rows, then
 * these follow in the same widgets and styles (list_row), with the value in the label. */
static void boot_row(widget_t *view);
int ringnav_powermanager(widget_t *win, void *ctx) {
    static const char *const icons[] = { "usb_chargeswitch", "system_powermanager",
                                         "system_carmode", "wifiset_wifi" };
    int result = stock_power_trampoline(win, ctx);
    pod_rows(win, "scroll_view_powermanager", POD_STANDBY, 1,
             icons + 1); /* beside stock's Standby */
    pod_rows(win, "scroll_view_powermanager", POD_CHARGE, 1, icons);
    widget_t *view = win ? widget_lookup(win, "scroll_view_powermanager", 1) : (void *)0;
    usb_charge_row(win, view);
    sleep_row(win); /* stock's Sleep Timer row, its time left */
    pod_rows(win, "scroll_view_powermanager", POD_SMART_WIFI, 1, icons + 3);
    pod_rows(win, "scroll_view_powermanager", POD_CARMODE, 1, icons + 2);
    if (view) /* battery.c's page */
        widget_set_text_utf8(list_row_into(view, "system_powermanager", battery_history, 0),
                             tr("Battery History"));
    boot_row(view);
    return result;
}
static const char *const listening_modes[] = { N_("Off"), N_("Noise Cancellation"),
                                               N_("Transparency"), N_("Adaptive") };
static int listening_pick(void *ctx, event_t *event) {
    if (sg.airpods.mode) headset_listen((int)(long)ctx);
    navigator_back();
    return 0;
}
/* Reports can arrive after stock builds the list. Insert each row only on its first report,
 * keeping the wheel on the same device when a row comes or goes above it. */
static void airpods_rows(widget_t *view) {
    const unsigned char *level = sg.airpods.level;
    for (int battery = 0; battery <= 1; ++battery) {
        const char *name = battery ? "_pods_battery" : "_pods_mode";
        int show = battery ? level[0] || level[1] || level[2] : sg.airpods.mode != 0;
        widget_t *label = widget_lookup(view, name, 1);
        if (!label && !show) continue;
        if (!label) {
            label = list_row_core(view, 0, battery ? 0 : display_open, (void *)DISPLAY_LISTENING,
                                  battery ? 320 : 270, !battery);
            widget_set_name(label, name);
            widget_t *item = P(P(label, W_PARENT), W_PARENT);
            widget_resize(item, I(item, W_W), 78);
            widget_restack(item, 8 + (battery && sg.airpods.mode));
            widget_set_visible(item, 0, 0);
        }
        list_row_show(P(P(label, W_PARENT), W_PARENT), show);
        if (!show) continue;
        char text[128];
        if (battery) {
            char pct[3][6];
            for (int i = 0; i < 3; ++i)
                tk_snprintf(pct[i], sizeof pct[i], level[i] ? "%d%%" : "-", level[i] - 1);
            tk_snprintf(text, sizeof text, tr("L %s  R %s  Case %s"), pct[0], pct[1], pct[2]);
        } else
            tk_snprintf(text, sizeof text, "AirPods · %s",
                        tr(listening_modes[sg.airpods.mode - 1]));
        widget_set_text_utf8(label, text);
    }
}
void airpods_update(airpods_t report) {
    if (report.word == sg.airpods.word) return;
    sg.airpods = report;
    widget_t *label = sg.pod_label[POD_BT_AUTO];
    if (label) airpods_rows(P(P(P(label, W_PARENT), W_PARENT), W_PARENT));
    if (sg.listening) {
        check_pick(sg.listening, report.mode - 1);
        if (!report.mode &&
            window_of(sg.listening) == window_manager_get_top_window(window_manager()))
            navigator_back();
    }
}
/* The Bluetooth page's list (stock's local builder, btmenu_rows), rebuilt whole on every search and
 * link change: its rows, five with Bluetooth on (one, the switch, off), then the device lists.
 * With Bluetooth on, Resume on connect, Control Device Volume, Receive Audio and Auto Reconnect
 * follow the fourth, Bluetooth Headset Volume Control (bt_adjvol), each time, iconless and 78 high
 * as stock's rows. */
int ringnav_btrows(widget_t *win, void *ctx) {
    static const char *const icons[] = { 0 };
    int result = stock_btrows_trampoline(win, ctx);
    if (!g_bluetoothflag) return result;
    pod_rows(win, "scroll_view_bluetooth", POD_RESUME, 1, icons);
    pod_rows(win, "scroll_view_bluetooth", POD_BT_LINK, 1, icons);
    pod_rows(win, "scroll_view_bluetooth", POD_BT_RECEIVE, 1, icons);
    pod_rows(win, "scroll_view_bluetooth", POD_BT_AUTO, 1, icons);
    widget_t *view = win ? widget_lookup(win, "scroll_view_bluetooth", 1) : (void *)0;
    unsigned n = view ? widget_count_children(view) : 0;
    if (n < 4) return result;
    for (unsigned k = 0; k < 4; ++k) {
        widget_t *row = widget_get_child(view, n - 4 + k);
        widget_resize(row, I(row, W_W), 78);
        widget_restack(row, 4 + k);
    }
    if (bt_linkstatus && !bt__recv_pageflag && sg.airpods.word) airpods_rows(view);
    return result;
}
/* A settings list's rows, stock's (in its table's order, each button named by its place there,
 * which its click looks up, so order is free) and then ours, restacked into order; any other count
 * is left as built. */
static void reorder(widget_t *view, const unsigned char *order, unsigned n) {
    widget_t *rows[32];
    if (!view || n > sizeof rows / sizeof *rows || widget_count_children(view) != n) return;
    for (unsigned i = 0; i < n; i++) rows[i] = widget_get_child(view, i);
    for (unsigned i = 0; i < n; i++) widget_restack(rows[order[i]], i);
}

/* Everyday listening, what plays next, level, channels, then specialist output controls; the ring
 * puts Library & Folders one detent from the top. Stock's rows 0-10 (ringnav_audioset drops its
 * Volume and Album Display and Folder skip), then ours as built. */
static const unsigned char playset_order[] = {
    3 /* Play Mode */,      2 /* EQ */,
    7 /* Gapless */,        11 /* Crossfade */,
    6 /* Memory play */,    12 /* Resume Songs */,
    8 /* Require Output */, 0 /* Gain */,
    9 /* ReplayGain */,     16 /* Max Volume */,
    17 /* Default Vol */,   10 /* Balance */,
    13 /* Mono Audio */,    19 /* Crossfeed */,
    14 /* Swap L/R */,      18 /* Enlarged art */,
    1 /* Filters */,        4 /* DSD Output */,
    5 /* USB Audio */,      15 /* Library & Folders */,
    20 /* 补全封面与歌词 */,
};
/* Library & Folders: stock's Folder skip (0), then ours as built. */
static const unsigned char library_order[] = {
    2 /* Artists */,     3 /* Split Artists */,   4 /* Split Genres */,
    8 /* Album View */,  11 /* Recently Added */, 5 /* Artist album order */,
    1 /* Year order */,  10 /* Disc Headings */,  12 /* 忽略专辑格式后缀 */,
    6 /* Folder Root */, 0 /* Folder skip */,     9 /* Album Skip */,
    7 /* Folder art */,
};
/* Connections, personalisation and daily controls, then device maintenance and About, then
 * stock's Certification (its tenth row, the FCC ID page).
 * Stock's Wheel Function, In-Vehicle, General and System stay hidden, its page left whole: the
 * wheel is Q2 Pod's (tools/build.py WHEEL_MODE), Power and Controls have In-Vehicle's, Key tone's
 * and Buttons lock's rows (pod_click, and the keylock page row), and the rows stock moved to System
 * are here, as they were (ringnav_systemset). */
static const unsigned char sysset_order[] = {
    1 /* Wireless */,
    2 /* Network */,
    3 /* Display */,
    10 /* Controls */,
    4 /* Power */,
    11 /* Date and time */,
    0 /* Language, with a language pack */,
    12 /* Update */,
    13 /* Reset */,
    5 /* Wheel Function, hidden */,
    6 /* In-Vehicle, hidden */,
    7 /* General, hidden */,
    8 /* System, hidden */,
    14 /* About */,
    9 /* Certification */,
};

/* Folder Root (Q2POD FOLDERROOT): the card's top-level folder Home's Folder opens in, "" the card
 * itself; name holds 256. toolsReadConfig leaves name alone for a missing key and empty default.
 * ponytail: names over ROOT_MAX bytes or with an edge space are not offered: stock's config.ini
 * line (toolsWriteConfig's 257-byte sprintf, toolsReadConfig's 255-byte fgets, then trimmed) can't
 * keep them. */
#define ROOT_MAX 200
/* Q2POD's key into s, "" without one (toolsReadConfig leaves s as it was then). */
static void q2pod_read(const char *key, char *s) {
    s[0] = 0;
    toolsReadConfig("/mnt/data/config.ini", "Q2POD", key, s, "");
}
/* The card's next top-level folder after name, in name order (case aside, as FAT and exFAT hold
 * no two names differing only so; no dot-folders): the first after "", "" (the card) after the
 * last. d_type 0: as media_find. */
static void root_next(char *name) {
    char next[256] = "";
    void *dir = opendir("/mnt/mmc");
    for (struct dirent *e; dir && (e = readdir(dir));) {
        const char *d = e->d_name;
        unsigned n = strlen(d);
        if ((e->d_type != 4 && e->d_type) || d[0] == '.' || d[0] == ' ' || d[n - 1] == ' ' ||
            n > ROOT_MAX)
            continue;
        if (strcasecmp(d, name) > 0 && (!next[0] || strcasecmp(d, next) < 0))
            memcpy(next, d, n + 1);
    }
    if (dir) closedir(dir);
    memcpy(name, next, 256);
}
/* The saved root's folder into path (265 bytes), 0 when there is none to open. */
int root_dir(char *path) {
    char name[256];
    q2pod_read("FOLDERROOT", name);
    tk_snprintf(path, 265, "/mnt/mmc/%s", name);
    return name[0] && name[0] != '.' && !strrchr(name, '/') && file_mode(path) == 0040000;
}
static void root_text(const char *name) {
    char t[320];
    if (!sg.root_label) return; /* its row has gone (setting_gone) */
    if (name[0]) tk_snprintf(t, sizeof t, tr("Folder Root: %s"), name);
    widget_set_text_utf8(sg.root_label, name[0] ? t : tr("Folder Root: Card"));
}
/* Centre or tap: the next root, saved; Folder opens there from its next visit. */
static int root_click(void *ctx, event_t *event) {
    char name[256];
    q2pod_read("FOLDERROOT", name);
    root_next(name);
    toolsWriteConfig("/mnt/data/config.ini", "Q2POD", "FOLDERROOT", name);
    root_text(name);
    return 0;
}

/* A row that opens the stock page ctx names, as stock's own rows do. */
int to_page(void *ctx, event_t *event) {
    navigator_to((const char *)ctx);
    return 0;
}
/* Playback's Library & Folders opens stock's page again (as Display's sub-pages do) with only the
 * library rows: stock's Folder skip (12) kept, its others dropped. The main page drops it instead,
 * and stock's Volume and Album Display (11): that page's four rows are here as they were, Max
 * Volume, Default Volume and Enlarged Album Art on Playback and Folder Album Cover on Library &
 * Folders, opening stock's pages and flipping stock's switches (pod_click). Each page builds only
 * its own rows, so a row's kept label is its page's. Setup's rows (setup.c) share these ids; a
 * row's label is let go as the row is destroyed (setting_gone), and each page sets its rows' labels
 * again when it is built, before any click. */
static int playset_sub __attribute__((section(".scratch")));
static int library_open(void *ctx, event_t *event) {
    playset_sub = 1;
    navigator_to("playset/playset_page");
    playset_sub = 0;
    return 0;
}
int ringnav_audioset(widget_t *win, void *ctx) {
    static const char *const icons[] = { "playset_covermode", "playset_folderjump" },
                             *const cover_icons[] = { "playset_covermode", "playset_foldercover" },
                             *const split_icons[] = { "playset_filter", "playset_playmode" };
    int sub = playset_sub, result = stock_audioset_trampoline(win, ctx);
    widget_t *view = win ? widget_lookup(win, "scroll_view_playset", 1) : (void *)0;
    if (!view) return result;
    for (int i = (int)widget_count_children(view); i-- > 0;)
        if (sub ? i != 12 : i >= 11) widget_destroy(widget_get_child(view, (unsigned)i));
    if (sub) {
        widget_t *nav = widget_lookup(win, "view_navbar", 1),
                 *title = nav ? widget_get_child(nav, 0) : (void *)0;
        if (title) widget_set_text_utf8(title, tr("Library & Folders"));
        pod_rows(win, "scroll_view_playset", POD_YEAR_OLD, 2, icons);
        pod_rows(win, "scroll_view_playset", POD_SPLIT_ARTISTS, 2, split_icons); /* under Artists */
        pod_rows(win, "scroll_view_playset", POD_ARTIST_AZ, 1, icons);
        char name[256];
        q2pod_read("FOLDERROOT", name);
        sg.root_label = list_row(view, "playset_folderjump", root_click, 0);
        widget_on(sg.root_label, EVT_DESTROY, setting_gone, sg.root_label);
        root_text(name);
        pod_rows(win, "scroll_view_playset", POD_FOLDERCOVER, 1, cover_icons + 1);
        pod_rows(win, "scroll_view_playset", POD_ALBUM_GRID, 1, icons);     /* under Artists */
        pod_rows(win, "scroll_view_playset", POD_ALBUM_SKIP, 1, icons + 1); /* after Folder Skip */
        pod_rows(win, "scroll_view_playset", POD_DISC_HEADS, 1, icons);     /* after Year Order */
        pod_rows(win, "scroll_view_playset", POD_ADDED_ALBUMS, 1, icons);
        pod_rows(win, "scroll_view_playset", POD_ALBUM_STRIP, 1, icons);    /* 忽略专辑格式后缀 */
        reorder(view, library_order, sizeof library_order);
        return result;
    }
    xfade_row(list_row_into(view, "playset_gapless", xfade_open, (void *)0));  /* crossfade.c */
    xfade_gapless_row(view);                                                   /* crossfade.c */
    resume_row(list_row_into(view, "playset_memplay", xfade_open, (void *)2)); /* crossfade.c */
    mono_row(list_row(view, "playset_balance", mono_click, 0));
    swap_row(list_row(view, "playset_balance", swap_click, 0));
    widget_set_text_utf8(list_row_into(view, "playset_folderjump", library_open, 0),
                         tr("Library & Folders"));
    widget_set_tr_text(
        list_row_into(view, "playset_maxvol", to_page, (void *)"playset/maxvol_page"),
        "playset_maxvol");
    widget_set_tr_text(
        list_row_into(view, "playset_bootvol", to_page, (void *)"playset/bootvol_page"),
        "playset_bootvol");
    pod_rows(win, "scroll_view_playset", POD_COVERMODE, 1, cover_icons);
    /* Crossfeed, last so the ids above stay; the balance icon as Mono Audio's and Swap L/R's */
    static const char *const feed_icons[] = { "playset_balance" };
    pod_rows(win, "scroll_view_playset", POD_CROSSFEED, 1, feed_icons);
    pod_rows(win, "scroll_view_playset", POD_LIBRARY_FILL, 1, cover_icons); /* 补全封面与歌词 */
    reorder(view, playset_order, sizeof playset_order);
    return result;
}

static widget_t *light_row; /* Light Mode's row on its own page (DISPLAY_LIGHT), while it is open */
void setting_text(int i) {
    if (!st.setting_label[i]) return; /* its row has gone (setting_gone) */
    static const char *const home[] = { N_("Home: Split"), N_("Home: Full"), N_("Home: Carousel") },
                             *const battery[] = { N_("Battery: Icon"), N_("Battery: Percent"),
                                                  N_("Battery: Icon + Percent"),
                                                  N_("Battery: Percent Inside") },
                             *const light[] = { N_("Light Mode: Off"), N_("Light Mode: On"),
                                                N_("Light Mode: Auto") };
    int a = accent();
    const scheme_t *S = scheme();
    /* the card theme's rows (card_theme_sets) name it, not a stored value */
    const char *const names[] = {
        card_theme_sets(SETTING_ACCENT) ? N_("Accent: Theme")
        : S->label                      ? (const char *)0
                                        : accent_names[a],
        home[st.home],
        card_theme_sets(SETTING_BATTERY) ? N_("Battery: Theme") : battery[st.battery],
        (const char *)0,
        (const char *)0,
        (const char *)0,
        card_theme_sets(SETTING_LIGHT) ? N_("Light Mode: Theme") : light[st.light]
    };
    char text[192];
    if (i == 0 && S->label) {
        tk_snprintf(text, sizeof text, tr("Accent: %s"), tr(S->label));
        row_label(st.setting_label[0], text);
        return;
    }
    if (i == 3 || i == 4 || i >= SETTING_OWN) {
        if (i == 3)
            tk_snprintf(text, sizeof text, tr("Theme: %s"), card_theme_name());
        else if (i == 4 && shortcut() == SHORTCUT_NONE)
            tk_snprintf(text, sizeof text, "%s", tr("Shortcut: None"));
        else if (i == 4)
            tk_snprintf(text, sizeof text, tr("Shortcut: %s"), tr(ipod_home_shortcut()));
        else {
            const theme_key_t *K = &theme_keys[i - SETTING_OWN];
            int v = i == SETTING_OWN + OWN_SHOWQ2POD ? show_q2pod() : st.own[i - SETTING_OWN];
            const char *value = tr(K->names[v]);
            if (theme()->set_text) { /* the label and the value's name, unsplit */
                list_value(st.setting_label[i], tr(K->label), value);
                return;
            }
            tk_snprintf(text, sizeof text, "%s: %s", tr(K->label), value);
        }
        row_label(st.setting_label[i], text);
        return;
    }
    if (i == SETTING_NPCENTRED) {
        static const char *const layouts[] = { N_("Now Playing: Left"), N_("Now Playing: Centred"),
                                               N_("Now Playing: Centred 1.x") };
        row_label(st.setting_label[i], tr(layouts[st.np_centred]));
        return;
    }
    if (i == SETTING_TIMETITLE) {
        static const char *const modes[] = { N_("Off"), N_("On"), N_("Only on Home") };
        const char *title = tr("Time in Title"), *mode = tr(modes[st.time_title]);
        if (theme()->set_text)
            value_row(st.setting_label[i], title, mode, 172);
        else {
            tk_snprintf(text, sizeof text, "%s: %s", title, mode);
            widget_set_text_utf8(st.setting_label[i], text);
        }
        return;
    }
    static const char *const toggles[] = { N_("Rounded Corners"),       0,
                                           N_("Smart Awake"),           0,
                                           N_("Click With Headphones"), N_("Single Press Scrub") };
    if (i == 5 || i >= 7) {
        list_toggle(st.setting_label[i], tr(toggles[i - 5]), *setting_values[i]);
        return;
    }
    row_label(st.setting_label[i], tr(names[i]));
    if (i == SETTING_LIGHT && light_row) row_label(light_row, tr(names[i])); /* its page's too */
}

/* Centre or tap cycles the row's value and saves it. A new accent or theme reaches the payload's
 * drawing on the next paint, and the theme's colors and images once every cached image is dropped
 * and the screen repaints; Home takes its new layout and Streaming label at once (never
 * recreated), and an open Now Playing its progress bar. */
/* A Theme's preset (its theme.xml's), applied as it is chosen: Classic light, Classic Blue, Time
 * in Title and its own switches on; Modern light, Cobalt, square, Time in Title off; Minimal dark,
 * Graphite, rounded, Time in Title on; all Split; Modern Centred Now Playing on, Minimal off.
 * Light Mode's Auto and the battery are kept. Only a change is saved. */
static void setting_put(int *value, int v, const char *key) {
    if (*value != v) write_int_config(*value = v, "IPOD", key);
}
/* live 0 saves the preset alone (restart_confirm: the running state keeps the booted theme). from
 * is the theme being left. A theme whose settings are another's (its accent key the same: Classic
 * Modern's are Classic's) keeps matching presets, except that both start with square corners. */
static void theme_preset(const theme_t *T, const theme_t *from, int live) {
    int buf[11];
    if (live) st.light_day = light_day(clock_now(buf));
    for (int k = 0; k < T->n_opts; ++k) {
        const option_t *o = &T->opts[k];
        int *v = option_slot(T, o->setting), was = *v;
        const option_t *p =
            !tk_strcmp(from->accent_key, T->accent_key) ? option_of(from, o->setting) : 0;
        if (o->preset >= 0 && *v != o->keep &&
            (o->setting == SETTING_ROUNDED || !p || p->preset != o->preset))
            setting_put(live ? v : &was, o->preset, option_key(T, o->setting));
    }
}

static int display_sub __attribute__((section(".scratch")));
int display_open(void *ctx, event_t *event) {
    display_sub = (int)(long)ctx;
    navigator_to("systemset/display_page");
    display_sub = 0;
    return 0;
}

static int setting_click(void *ctx, event_t *event) {
    int i = (int)(long)ctx;
    if (card_theme_sets(i)) { /* nothing to cycle or save while the card theme sets it */
        toast(tr("Set by theme"));
        return 0;
    }
    const theme_t *T = theme();
    int *value = option_slot(T, i), was = *value;
    const char *key = option_key(T, i);
    if (i == SETTING_ACCENT) return display_open((void *)DISPLAY_ACCENT, event);
    if (i == SETTING_SHORTCUT) return display_open((void *)DISPLAY_SHORTCUT, event);
    if (i == SETTING_OWN + OWN_SHOWQ2POD) *value = show_q2pod();
    const option_t *o = option_of(T, i);
    unsigned mask = o && o->values ? o->values : ~0u;
    do
        *value =
            (*value + 1) % (i >= SETTING_OWN ? theme_keys[i - SETTING_OWN].n : setting_counts[i]);
    while (!(mask >> *value & 1));
    if (i == SETTING_TIMETITLE) {
        if (*value == TIME_HOME)
            setting_put(&st.own[OWN_SHOWQ2POD], 0, theme_keys[OWN_SHOWQ2POD].key);
        setting_text(SETTING_OWN + OWN_SHOWQ2POD);
    } else if (i == SETTING_OWN + OWN_SHOWQ2POD && *value && st.time_title == TIME_HOME) {
        setting_put(&st.time_title, TIME_OFF, option_key(T, SETTING_TIMETITLE));
        setting_text(SETTING_TIMETITLE);
    }
    if (i >= SETTING_OWN && geom_with(T, i, *value, 0) != st.geom) {
        int v = *value; /* an own option's value that boots another set */
        *value = was;
        restart_confirm(i, v);
        return 0;
    }
    if (write_int_config(*value, "IPOD", key)) {
        *value = was; /* keep the row and the next page opened on the saved choice */
        toast(tr("Could not save setting"));
        return 0;
    }
    if (i == SETTING_LIGHT) { /* Auto applies from this click */
        int buf[11];
        st.light_day = light_day(clock_now(buf));
        card_theme_light();
    }
    if (i == SETTING_OWN + OWN_STATUSBAR)
        st.pct_digit = st.pct_sign = 0; /* the battery's digits, measured again at its size */
    if (i == 2 || i == SETTING_OWN + OWN_STATUSBAR)
        widget_invalidate_force(*(void *const *)system_bar, (void *)0); /* bar_sync applies it */
    else if (i == 1 || i == 4)
        coverflow_home_layout();
    else if (i == 5) {
        if (theme()->art_square)
            image_manager_unload_all(image_manager()); /* its thumbnails' corners */
        widget_invalidate_force(window_manager(), (void *)0);
    } else if (i < 7) { /* the switches from Smart Awake on only need their toggle drawn, Centred
                         * Now Playing the next open (ringnav_ui_load) */
        np_fill(0);
        image_manager_unload_all(image_manager());
        widget_invalidate_force(window_manager(), (void *)0);
    }
    setting_text(i);
    return 0;
}

/* A switch to theme t that keeps the set: THEME, then t's preset, Home and the settings inset
 * relaid, the Appearance rows (Theme and t's options) redrawn if labels is set (Setup's pick
 * has none to write), the per-theme caches dropped and everything repainted. */
static void theme_switch(int t, int labels) {
    const theme_t *was = theme();
    setting_put(&st.theme, t, "THEME");
    theme_preset(theme(), was, 1);
    coverflow_home_layout();
    settings_layout(window_manager());
    np_theme();
    st.pct_digit = st.pct_sign = 0; /* the battery's digits, measured again in t's font */
    if (labels) {
        const theme_t *T = theme();
        setting_text(SETTING_THEME);
        for (int k = 0; k < T->n_opts; ++k) setting_text(T->opts[k].setting);
    }
    np_fill(0);
    image_manager_unload_all(image_manager());
    widget_invalidate_force(window_manager(), (void *)0);
}
int theme_restart(int t) { return geom_with(&themes[t], -1, 0, 1) != st.geom; }
/* Setup's Theme pick (setup.c): 1 when Setup goes on to Tips, the running theme (nothing written)
 * or a live switch; a restart asked for is restart_confirm's answer, 1 when it went ahead. */
int theme_setup(int t) {
    accent();
    if (t == st.theme) return 1;
    if (theme_restart(t)) return restart_confirm(SETTING_THEME, t);
    theme_switch(t, 0);
    return 1;
}
/* The Restart to apply? confirm: 1 when the user says yes. */
int restart_asked(void) { return confirm_over(tr("Restart to apply?"), tr("Restart"), 0) == 10; }
/* A choice that needs another geometry set: confirmed, the config takes value (a theme its presets
 * too, its own options' among them) and the Q2 restarts into it, ringnav_reboot saving the queue
 * first and Setup, on its Theme screen, coming back on Tips (setup_restart); the running state
 * stays the booted set's theme until then, as theme_boot requires. Cancelled, or held for an App
 * Store job (shelf_hold_restart: asked nothing), nothing is written and nothing changes. 1 when the
 * restart went ahead, else 0. */
int restart_confirm(int setting, int value) {
    if (shelf_hold_restart() || !restart_asked()) return 0;
    if (setting == SETTING_THEME) theme_unpick(); /* a built-in ends a pick */
    restart_into(setting, value);
    ringnav_reboot();
    return 1;
}
/* What the restart goes into: value as setting's, a theme with its preset, and Setup's screen
 * (setup_restart); the caller reboots. */
void restart_into(int setting, int value) {
    const theme_t *T = theme();
    int was = *option_slot(T, setting);
    setting_put(&was, value, option_key(T, setting));
    if (setting == SETTING_THEME) theme_preset(&themes[value], T, 0);
    setup_restart();
}
/* A built-in theme; a restart whenever a pick runs (theme_pick.c: its copy goes). */
static int theme_pick(void *ctx, event_t *event) {
    int t = (int)(long)ctx;
    accent();
    int store = card_theme_on() == 2;
    if (t == st.theme && !store) return 0;
    if (store || theme_restart(t)) {
        restart_confirm(SETTING_THEME, t);
        return 0;
    }
    theme_switch(t, 1);
    widget_t *win = window_manager_get_top_window(window_manager());
    widget_t *view = win ? widget_lookup(win, "scroll_view_display", 1) : (void *)0;
    for (unsigned i = 0;
         view && view == theme_view && i < THEME_ROWS && i < widget_count_children(view); ++i)
        image_base_set_image(widget_get_child(widget_get_child(widget_get_child(view, i), 0), 0),
                             theme_rows[i] == t && !card_theme_on() ? "select" : "unselect");
    return 0;
}

/* A row's label is let go as the row is destroyed, so setting_text and pod_text never write a freed
 * one: a click on a page whose labels a later page had replaced, that page since closed, read a
 * freed label's parent. ponytail: that row then keeps its old text; the click's value is saved and
 * applied all the same. */
static int setting_gone(void *label, event_t *event) {
    for (unsigned i = 0; i < sizeof st.setting_label / sizeof *st.setting_label; ++i)
        if (st.setting_label[i] == label) st.setting_label[i] = (void *)0;
    if (light_row == label) light_row = (void *)0;
    for (unsigned i = 0; i < POD_COUNT; ++i)
        if (sg.pod_label[i] == label) sg.pod_label[i] = (void *)0;
    for (unsigned i = 0; i < SVC_MAX; ++i)
        if (sg.sc_check[i] == label) sg.sc_check[i] = (void *)0;
    if (sg.root_label == label) sg.root_label = (void *)0;
    if (sg.listening == label) sg.listening = (void *)0;
    return 0;
}

static void setting_row(widget_t *view, int i) {
    static const char *const icons[] = {
        "system_display",    "playset_covermode", "system_powermanager", "system_display",
        "playset_covermode", "system_display",    "system_display",      "system_display",
        "playset_covermode", "system_keytone",    "playset_covermode",   "system_display"
    };
    const char *icon = i < SETTING_OWN ? icons[i] : "system_display";
    /* Theme's row opens its page, and Light Mode's its own unless the card theme sets it */
    int page = i == SETTING_THEME                          ? DISPLAY_THEMES
               : i == SETTING_LIGHT && !card_theme_sets(i) ? DISPLAY_LIGHT
                                                           : 0;
    widget_t *label =
        list_row(view, icon, page ? display_open : setting_click, (void *)(long)(page ? page : i));
    widget_on(label, EVT_DESTROY, setting_gone, label);
    st.setting_label[i] = label;
    setting_text(i);
}

/* systemset_display_page_init: stock builds its four rows (0x4c6c94: a s_listitem_black list_item
 * holding a 335x70 s_btn_listitem button with a 52px icon, a 24px label at x 72 and list_into).
 * Its fourth, Show Navigation Bar, goes: the themes own the bar and each list's box, so stock's
 * switch is held on (tools/build.py NAV_SHOWN). Smart Awake and Night Shift (the brightness icon,
 * opening a page of its slider page's row and its Auto's two hours', crossfade.c) join them, then
 * Appearance and Coverflow, each opening
 * stock's page again (display_open) with its stock rows dropped and its own instead: Theme, Light
 * Mode, Accent, Corners, Home, Shortcut, Battery, Time in Title, Centred Now Playing; Artist View,
 * Sort and Refresh Cover Flow. Controls is System settings' row (ringnav_systemset) on the
 * same page: the wheel, the buttons and what the buttons do. The value rows show it in the label
 * and have no chevron, since they change in place. ponytail: stock's page opened over itself; its
 * own rows' state is never touched on a sub-page. */
int ringnav_display(widget_t *win, void *ctx) {
    static const char *const titles[] = { 0,
                                          N_("Appearance"),
                                          N_("Cover Flow"),
                                          N_("Controls"),
                                          N_("Theme"),
                                          N_("Hide"),
                                          N_("Shortcut"),
                                          N_("Startup Screen"),
                                          N_("Accent"),
                                          N_("Night Shift"),
                                          N_("Light Mode"),
                                          N_("Listening Mode") },
                             *const sub_icons[] = { 0, "system_display", "playset_covermode",
                                                    "playset_folderjump" };
    static const char *const cf_icons[] = { "playset_covermode", "playset_covermode",
                                            "system_update", "playset_covermode" };
    static const char *const hold_icon[] = { "playset_folderjump" },
                             *const tone_icon[] = { "system_keytone" },
                             *const lock_icon[] = { "system_keylock" },
                             *const home_icons[] = { "system_display", "system_display" };
    static const unsigned char main_order[] = { 0, 1, 3, 4, 2, 5, 6 };
    int sub = display_sub, result = stock_display_trampoline(win, ctx);
    widget_t *view = win ? widget_lookup(win, "scroll_view_display", 1) : (void *)0;
    if (!view) return result;
    if (!sub) {
        widget_destroy(widget_get_child(view, 3)); /* Show Navigation Bar */
        setting_row(view, 7);
        night_menu_row(
            list_row_into(view, "display_backlight", display_open, (void *)DISPLAY_NIGHT));
        for (int i = DISPLAY_APPEARANCE; i <= DISPLAY_COVERFLOW; ++i)
            widget_set_text_utf8(list_row_into(view, sub_icons[i], display_open, (void *)(long)i),
                                 tr(titles[i]));
        reorder(view, main_order, sizeof main_order);
        return result;
    }
    widget_destroy_children(view);
    widget_t *nav = widget_lookup(win, "view_navbar", 1),
             *title = nav ? widget_get_child(nav, 0) : 0;
    if (title) widget_set_text_utf8(title, tr(titles[sub]));
    if (sub == DISPLAY_THEMES) { /* the built-ins, then theme_pick.c's */
        accent();
        for (int i = 0; i < THEME_ROWS; ++i) {
            int t = theme_rows[i];
            pick_row(view, t == st.theme && !card_theme_on(), tr(themes[t].name), theme_pick, t);
        }
        theme_pick_rows(view);
        theme_view = view;
        return result;
    }
    if (sub == DISPLAY_SHORTCUT || sub == DISPLAY_ACCENT || sub == DISPLAY_LISTENING) {
        if (sub == DISPLAY_LISTENING) {
            sg.listening = view;
            widget_on(view, EVT_DESTROY, setting_gone, view);
            for (int i = 0; i < 4; ++i)
                pick_row(view, i + 1 == sg.airpods.mode, tr(listening_modes[i]), listening_pick,
                         i + 1);
        } else if (sub == DISPLAY_ACCENT)
            accent_rows(view);
        else
            shortcut_rows(view);
        theme_view = view;
        return result;
    }
    if (sub == DISPLAY_STARTUP) { /* startup_pick.c's rows */
        startup_rows(view);
        return result;
    }
    if (sub == DISPLAY_NIGHT) { /* Night Shift's slider page, then its Auto's two hours' */
        night_row(list_row_into(view, "display_backlight", xfade_open, (void *)3));
        auto_row(list_row_into(view, "display_backlight", xfade_open, (void *)4), 0);
        auto_row(list_row_into(view, "display_backlight", xfade_open, (void *)5), 1);
        return result;
    }
    if (sub == DISPLAY_LIGHT) { /* Light Mode's switch and its Auto times */
        light_row = list_row(view, "system_display", setting_click, (void *)SETTING_LIGHT);
        widget_on(light_row, EVT_DESTROY, setting_gone, light_row);
        setting_text(SETTING_LIGHT);
        auto_row(list_row_into(view, "system_display", xfade_open, (void *)6), 2);
        auto_row(list_row_into(view, "system_display", xfade_open, (void *)7), 3);
        return result;
    }
    if (sub == DISPLAY_COVERFLOW) {
        pod_rows(win, "scroll_view_display", POD_ARTIST_CF, 1, cf_icons);
        pod_rows(win, "scroll_view_display", POD_PL_CF, 1, cf_icons);
        pod_rows(win, "scroll_view_display", POD_CF_SORT, 2, cf_icons + 1);
        static const unsigned char more[] = { POD_BIG_LIB,      POD_SCAN_DURATIONS,
                                              POD_CF_POSITION,  POD_CF_DUP_ALBUMS,
                                              POD_CF_DUP_SONGS, POD_CF_ART_LOG };
        for (unsigned i = 0; i < sizeof more; ++i)
            pod_rows(win, "scroll_view_display", more[i], 1, cf_icons + 3);
        return result;
    }
    if (sub == DISPLAY_APPEARANCE) {
        /* Theme, then the active theme's options in order, Show Sample Rate after the bar's rows
         * (Show Wordmark ends them; at the end for a theme without it), then Startup Screen (while
         * there is a GIF to pick or one in use) and Hide last */
        const theme_t *T = theme();
        int rate = 0;
        setting_row(view, SETTING_THEME);
        for (int k = 0; k < T->n_opts; ++k) {
            setting_row(view, T->opts[k].setting);
            if (T->opts[k].setting == SETTING_OWN + OWN_SHOWQ2POD && !rate++)
                pod_rows(win, "scroll_view_display", POD_SAMPLERATE, 1, home_icons);
        }
        if (!rate) pod_rows(win, "scroll_view_display", POD_SAMPLERATE, 1, home_icons);
        pod_rows(win, "scroll_view_display", POD_NP_ANIM, 1, home_icons);
        if (startup_offered())
            widget_set_text_utf8(
                list_row_into(view, "system_display", display_open, (void *)DISPLAY_STARTUP),
                tr("Startup Screen"));
        widget_set_text_utf8(
            list_row_into(view, "system_display", display_open, (void *)DISPLAY_HIDE), tr("Hide"));
        return result;
    }
    if (sub == DISPLAY_HIDE) {
        for (unsigned i = 0; i < sizeof hides; ++i)
            pod_rows(win, "scroll_view_display", hides[i], 1, home_icons);
        return result;
    }
    wheel_row(list_row_into(view, "system_display", xfade_open, (void *)1));
    pod_rows(win, "scroll_view_display", POD_HOLD_HOME, 1, hold_icon);
    setting_row(view, 10);
    pod_rows(win, "scroll_view_display", POD_KEYTONE, 1, tone_icon);
    setting_row(view, 9); /* Click With Headphones shows while Key Tone is on */
    widget_set_visible(P(P(st.setting_label[9], W_PARENT), W_PARENT), g_keytone_flag != 0, 0);
    widget_set_tr_text(
        list_row_into(view, "system_keylock", to_page, (void *)"systemset/keylock_page"),
        "system_keylock");
    pod_rows(win, "scroll_view_display", POD_WAKE, 1, lock_icon);
    pod_rows(win, "scroll_view_display", POD_VOL_GUARD, 1, lock_icon);
    return result;
}

/* Power's Boot to: Q2 Pod or a takeover card app (addon_takeovers), saved as the app's id or q2pod,
 * which S90play reads at power-on (build.py BOOT_HOOK). Its code is here with the row's. */
#define BOOT_TARGET "/mnt/data/boot-target"
static char boot_id[16] __attribute__((section(".scratch"))); /* the app's id, "": Q2 Pod */
/* boot_id's place among the takeover apps as the last addon_takeovers read them, -1: none */
static int boot_place(void) {
    for (int k = 0; addon_takeover_id(k); ++k)
        if (!strcmp(addon_takeover_id(k), boot_id)) return k;
    return -1;
}
static void boot_text(widget_t *label) {
    const char *name = addon_takeover_name(boot_place());
    char text[64];
    if (name) tk_snprintf(text, sizeof text, tr("Boot to: %s"), name);
    widget_set_text_utf8(label, name ? text : tr("Boot to: Q2 Pod"));
}
/* The next app by name, Q2 Pod after the last, the card read again; none there, nothing saved */
static int boot_click(void *label, event_t *event) {
    if (!addon_takeovers()) return boot_text(label), 0;
    int k = boot_place() + 1;
    const char *id = addon_takeover_id(k), *value = id ? id : "q2pod";
    if (!blob_io(BOOT_TARGET, BOOT_TARGET ".tmp", (void *)value, strlen(value), 1)) {
        unlink(BOOT_TARGET ".tmp");
        toast(tr("Could not save boot choice"));
        return 0;
    }
    tk_snprintf(boot_id, sizeof boot_id, "%s", id ? id : "");
    boot_text(label);
    return 0;
}
static void boot_row(widget_t *view) {
    if (!view || !addon_takeovers()) return;
    char value[sizeof boot_id];
    void *f = fopen(BOOT_TARGET, "rb");
    boot_id[0] = 0; /* missing, invalid or not a takeover app's: Q2 Pod, as S90play reads it */
    if (f) {
        unsigned n = fread(value, 1, sizeof value, f), i = 0;
        while (i < n && value[i] && value[i] != '\n') ++i; /* a NUL ends it: not an id */
        /* Shell command substitution strips all trailing newlines: only those may follow */
        int ok = i < sizeof value;
        for (unsigned j = i; j < n; ++j) ok &= value[j] == '\n';
        for (char c; ok && fread(&c, 1, 1, f) == 1;) ok &= c == '\n';
        if (ok && !ferror(f)) {
            value[i] = 0;
            if (valid_id(value) && strcmp(value, "q2pod")) memcpy(boot_id, value, i + 1);
        }
        fclose(f);
    }
    widget_t *label = list_row(view, "system_powermanager", 0, 0);
    widget_t *button = P(label, W_PARENT);
    widget_on(button, EVT_CLICK, boot_click, label);
    boot_text(label);
}
/* Keep stock's three reset actions and their confirmations together below the reversible ones. */
int ringnav_reset(widget_t *win, void *ctx) {
    int result = stock_reset_trampoline(win, ctx);
    widget_t *view = win ? widget_lookup(win, "scroll_view_reset", 1) : (void *)0;
    if (view && widget_count_children(view) == 3) {
        widget_set_text_utf8(list_row_into(view, "system_reset", setup_again, 0),
                             tr("Run Setup Again"));
        widget_set_text_utf8(list_row(view, "system_reset", settings_transfer, 0),
                             tr("Export Settings"));
        widget_set_text_utf8(list_row(view, "system_reset", settings_transfer, (void *)1),
                             tr("Import Settings"));
        static const unsigned char order[] = { 3, 4, 5, 0, 1, 2 };
        reorder(view, order, sizeof order);
    }
    return result;
}

/* About's Tips row, under Credits: the Tips screen of Setup, alone (setup.c setup_tips). */
static int tips_click(void *ctx, event_t *event) {
    setup_tips();
    return 0;
}
int ringnav_systemset(widget_t *win, void *ctx) {
    int result = stock_systemset_trampoline(win, ctx);
    widget_t *view = win ? widget_lookup(win, "scroll_view_sysset", 1) : (void *)0;
    if (view) {
        /* Stock's System page's rows and Date & Time, which stock's list leaves out */
        static const char *const moved[][2] = { { "system_time", "systemset/datetime_page" },
                                                { "system_update", "systemset/fwupdate_page" },
                                                { "system_reset", "systemset/reset_page" },
                                                { "system_about", "systemset/about_page" } };
        widget_set_text_utf8(
            list_row_into(view, "playset_folderjump", display_open, (void *)DISPLAY_CONTROLS),
            tr("Controls"));
        for (unsigned i = 0; i < 4; ++i)
            widget_set_tr_text(list_row_into(view, moved[i][0], to_page, (void *)moved[i][1]),
                               moved[i][0]);
        for (unsigned i = 5; i <= 8; ++i) widget_set_visible(widget_get_child(view, i), 0, 0);
        /* Language: only while the card has a language pack's tables, which its page lists
         * (language.c); stock's own tables leave Q2 Pod's pages English. */
        if (!language_offered()) widget_set_visible(widget_get_child(view, 0), 0, 0);
    }
    reorder(view, sysset_order, sizeof sysset_order);
    return result;
}

/* Streaming's Configuration (docs/internals.md#streaming-configuration): Tidal's cache cap, 512 MB
 * to 8 GB, kept in its folder's .cache-size as "<MB>M". A file, not config.ini: tidal.c's trim
 * reads it on its download thread, and blob_io renames it into place, so a half-written one is
 * never read. And a row that stops every stream and add-on. */
#define SC_FILE TIDAL_DIR "/.cache-size"

/* The choice i, the cap being 512 << i MB: 2 (2 GB) when the file is missing or holds another. */
int stream_cache(void) {
    char s[12];
    state_read(SC_FILE, s, sizeof s);
    unsigned mb = (unsigned)atoi(s + 1);
    for (int i = 0; i < 5; ++i)
        if (mb == 512u << i) return i;
    return 2;
}

/* The cache row's caption: its size. */
static void sc_text(void) {
    static const char *const sizes[] = { "512 MB", "1 GB", "2 GB", "4 GB", "8 GB" };
    char s[96];
    tk_snprintf(s, sizeof s, tr("Tidal Cache: %s"), sizes[stream_cache()]);
    widget_set_text_utf8(widget_get_child(st.sc_row, 0), s);
}

/* The services Streaming lists, each shown or hidden by a check row on its Configuration page:
 * 0 stock's Tidal, the card apps (addon.c's order), then Tidal Downloads and AirPlay.
 * Q2POD STREAMHIDE in config.ini holds the hidden ones' keys, comma separated: a fixed row's upper
 * case one, a card app's id (lower case, so never one of those), so a hidden app stays hidden
 * whatever its place. Missing, every row shows. Configuration is never hidden. */
static const char *const svc_fixed[][2] = { { "TIDAL", "TIDAL" },
                                            { "DOWNLOADS", N_("Tidal Downloads") },
                                            { "AIRPLAY", "AirPlay" } };
/* Service i's key (label 0) or row label (1), as Streaming last listed them. */
static const char *svc(int i, int label) {
    if (i >= 1 && i < 1 + st.svc_n) return label ? addon_name(i - 1) : addon_id(i - 1);
    const char *s = svc_fixed[i < 1 ? i : i - st.svc_n][label];
    return label ? tr(s) : s;
}
void svc_hidden(char *s) { q2pod_read("STREAMHIDE", s); }
char *svc_find(char *hide, int i) {
    const char *key = svc(i, 0);
    return key ? csv_find(hide, key) : 0;
}
/* A switch row's Centre: the service hidden, or shown again, and saved; its switch and its row on
 * Streaming (the page under this one) follow at once. ponytail: an uninstalled app's key stays
 * in STREAMHIDE (hidden again if it comes back); a list full of them (ROOT_MAX) refuses more. */
static int svc_toggle(int i) {
    char hide[SVC_HIDE];
    const char *key = svc(i, 0);
    if (!key) return 0;
    svc_hidden(hide);
    /* ROOT_MAX, not sizeof hide: stock's config line (a 257-byte sprintf, a 255-byte fgets) */
    int hidden = csv_toggle(hide, ROOT_MAX, key);
    if (hidden < 0) {
        toast(tr("Could not save setting"));
        return 0;
    }
    toolsWriteConfig("/mnt/data/config.ini", "Q2POD", "STREAMHIDE", hide);
    if (sg.sc_check[i]) list_toggle(sg.sc_check[i], svc(i, 1), !hidden);
    /* The page's rows, and a set with home_lib's list on Home's window, by window: Home's comes
     * first and may be the empty one. */
    widget_t *wm = window_manager();
    for (unsigned k = 0, windows = widget_count_children(wm); k < windows; ++k) {
        widget_t *view = widget_lookup(widget_get_child(wm, k), "scroll_view_streamsset", 1);
        for (unsigned c = 0, rows = view ? widget_count_children(view) : 0; c < rows; ++c)
            if (widget_get_prop_int(widget_get_child(view, c), SVC_PROP, 0) == i + 1)
                widget_set_visible(widget_get_child(view, c), !hidden, 0);
        if (view) widget_layout(view);
    }
    return 0;
}

/* The cache row steps to the next size and saves it, which applies at the next download's trim.
 * Stop Streaming Services ends a station, the card apps (addon.c) and a stock stream (Tidal's)
 * queue, so the keys and the output are local music's again; local music already stopped is left
 * as it is. */
static int sc_click(void *ctx, event_t *event) {
    int i = (int)(long)ctx;
    if (i > 2) return svc_toggle(i - 3);
    if (i == 2) return pod_click((void *)POD_TIDAL_TITLE, event);
    if (i == 1) {
        unsigned type = (unsigned)MCL(MCL_TYPE);
        station_stop();
        addon_stop();
        tidal_all_stop();
        if (type != 1 && (type & 0xf000) != 0xf000 && mclGetPlayStatus() != 1) player_stop();
        toast(tr("Streaming stopped"));
        return 0;
    }
    char s[8];
    int n = tk_snprintf(s, sizeof s, "%uM", 512u << (stream_cache() + 1) % 5);
    mkdir(TIDAL_DIR, 0755);
    if (!blob_io(SC_FILE, SC_FILE ".tmp", s, (unsigned)n, 1)) toast(tr("Could not save setting"));
    sc_text();
    return 0;
}

int stream_config(void *ctx, event_t *event) {
    if (st.sc_page || !(st.sc_page = page_open("streamconf_page", page_closed, page_keyup)))
        return 0;
    int n = SVC_FIXED + st.svc_n;
    widget_t *view = page_list(st.sc_page, st.sc_page, 0, tr("Configuration"), 3 + n, 48);
    st.sc_row = page_row_detail(view, 0, "", 0, sc_click), sc_text();
    page_row_detail(view, 1, tr("Stop Streaming Services"), 0, sc_click);
    pod_label(widget_get_child(page_row_detail(view, 2, "", 0, sc_click), 0), POD_TIDAL_TITLE);
    char hide[SVC_HIDE];
    svc_hidden(hide);
    for (int i = 0; i < n; ++i) {
        sg.sc_check[i] = widget_get_child(page_row_detail(view, 3 + i, "", 0, sc_click), 0);
        widget_on(sg.sc_check[i], EVT_DESTROY, setting_gone, sg.sc_check[i]);
        list_toggle(sg.sc_check[i], svc(i, 1), !svc_find(hide, i));
    }
    return 0;
}

/* systemset_about_page_init: stock's seven rows (0x4c0f54) and its thanks (about_more, a 100 px
 * list_item of wrapped text, the eighth child, dropped here: stock builds it and never reads it
 * again), each row a s_listitem_black list_item holding a 335x70 s_btn_listitem button, a 166px
 * s_scrlabel_white24l title at x 10 and a 149px s_scrlabel_white20r value at x 176, both focus-only
 * scrolling with ellipses. FW. Version (row 1) reads demo's version literal, which carries the
 * updater tag (tools/build.py TAG), so it shows the stock firmware's again; a CFW. Version row in
 * the same widgets follows it. Its button has no name, so stock's row click (atoi of the name,
 * 0x4c1468) ignores it. */
static void about_label(widget_t *button, int x, int w, const char *style, const char *text) {
    widget_t *label = hscroll_label_create(button, x, 0, w, 70);
    widget_use_style(label, style);
    hscroll_label_set_only_focus(label, 1);
    hscroll_label_set_ellipses(label, 1);
    widget_set_text_utf8(label, text);
    theme_font(label, x < 100 ? ROLE_TITLE : ROLE_META, FONT_ROW);
}

/* Wi-Fi MAC (row 4): its 17 characters overrun the value label, which scrolls only with AWTK's
 * focus, never the list's selection, so a tap or Centre toasts it whole, as Serial (row 6) opens
 * its own dialog (#459). */
static int about_mac(void *label, event_t *event) {
    char mac[64];
    widget_get_text_utf8(label, mac, sizeof mac);
    if (*mac) toast(mac);
    return 0;
}

/* About's Credits row, before Tips: a page of thanks, the text in one wrapped label under the bar's
 * title (the names as they are, the rest through tr). Return leaves (page_keyup). */
static widget_t *credits;
static int credits_closed(void *ctx, event_t *event) {
    credits = 0;
    return 0;
}
static int about_credits(void *ctx, event_t *event) {
    if (credits || !(credits = page_open("credits_page", credits_closed, page_keyup))) return 0;
    char t[640];
    tk_snprintf(
        t, sizeof t, "%s\n\n%s\n%s\n\n%s\n%s",
        tr("Thank you to Shanling, Shanling's software team and Frankie, for the Q2 and the "
           "firmware & foundation Q2 Pod is built on."),
        tr("Code"),
        "Diamond, karanthakakr04, tyleree, js-surya, lampson, hadad95, wansimon91, "
        "rafs & jackngzx.",
        tr("Apps and games"), "lampsonlnguyen, Carbon-66, js-surya & tyleree.");
    widget_t *title = page_title(credits, tr("Credits"), 1);
    int x = page_x(), y = I(title, W_Y) + I(title, W_H) + 8;
    widget_t *body = label_create(credits, x, y, 375 - 2 * x, client_h() - y);
    widget_use_style(body, "s_label_white20l");
    widget_set_prop_int(body, "line_wrap", 1);
    widget_set_prop_int(body, "word_wrap", 1);
    widget_set_text_utf8(body, t);
    theme_font(body, ROLE_INFO, FONT_ROW);
    widget_set_prop_int(body, "style:normal:font_size", 16);
    if (!theme()->page_title_h) bar_title_sync(credits);
    return 0;
}

/* Stock's About, its thanks dropped, with a CFW. Version row at 2 and Credits and Tips last. */
int ringnav_about(widget_t *win, void *ctx) {
    int result = stock_about_trampoline(win, ctx);
    widget_t *view = win ? widget_lookup(win, "scroll_view_about", 1) : (void *)0;
    if (view && widget_count_children(view) == 8) {
        widget_t *mac = widget_get_child(widget_get_child(view, 4), 0);
        if (mac) widget_on(mac, EVT_CLICK, about_mac, widget_get_child(mac, 1));
        widget_destroy(widget_get_child(view, 7)); /* stock's thanks */
        widget_set_text_utf8(widget_get_child(widget_get_child(widget_get_child(view, 1), 0), 1),
                             STOCK_VERSION);
        widget_t *button = list_button(view);
        about_label(button, 10, 166, "s_scrlabel_white24l", tr("CFW. Version"));
        about_label(button, 176, 149, "s_scrlabel_white20r", Q2POD_VERSION);
        widget_restack(P(button, W_PARENT), 2);
        button = list_button(view);
        about_label(button, 10, 166, "s_scrlabel_white24l", tr("Credits"));
        widget_on(button, EVT_CLICK, about_credits, 0);
        button = list_button(view);
        about_label(button, 10, 166, "s_scrlabel_white24l", tr("Tips"));
        widget_on(button, EVT_CLICK, tips_click, 0);
    }
    return result;
}
