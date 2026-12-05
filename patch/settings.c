/* The settings pages: their rows, Key Lock, Q2 Pod's own settings, Streaming's Configuration,
 * Display, themes, System and About. */
#include "navigation.h"
extern void xfade_row(widget_t *label), wheel_row(widget_t *label), resume_row(widget_t *label),
    mono_row(widget_t *label), swap_row(widget_t *label), night_row(widget_t *label),
    xfade_gapless_row(widget_t *view);
extern int mono_click(void *ctx, event_t *event), swap_click(void *ctx, event_t *event);
extern int ringnav_reboot(void);

static struct {
    widget_t *sc_check[SVC_MAX]; /* the Configuration page's switch labels, by service */
    widget_t *pod_label[POD_COUNT];
    widget_t *root_label; /* Playback settings' Folder Root row */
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

/* A stock settings-style row (0x4c6b94): a list_button with a 52px icon and a 24px label at x 72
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
    if (icon) { /* centred, as stock's rows (0x5356ac) */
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
void list_toggle(widget_t *label, const char *title, int on) {
    if (theme()->set_text) {
        value_row(label, title, on ? "开" : "关", TOGGLE_VALUE_W);
        return;
    }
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
    list_toggle(label, widget_lookup(win, "view_sleep", 1) ? "睡眠定时" : "锁屏",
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
    const char *value = after_colon(text);
    char head[128];
    const char *title = "强调色";
    if (value != text) { /* a separator was found: the title is the text before it */
        /* colon_sep's bytes end right before value: ": ", "：" or "： " */
        const char *sep = value - (value[-2] == ':' ? 2 : value[-1] == ' ' ? 4 : 3);
        unsigned n = (unsigned)(sep - text);
        if (n >= sizeof head) n = sizeof head - 1;
        memcpy(head, text, n);
        head[n] = 0;
        title = head;
    }
    list_value(label, title, value);
}

/* item's place in list, comma separated, or 0; an empty item is never in it. Shared with
 * spotify.c. */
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

/* Stock modes, only with the screen off: 1 locks wheel volume, 2 the buttons, 3 both.
 * KEY_LOCKOUT is the separate, temporary debounce after a button press. */
const char *const lock_names[] = { "关", "全部锁定", "仅按键",
                                   "仅音量" };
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
static int lock_pick(void *ctx, event_t *event) {
    lock_set((int)(long)ctx);
    widget_t *win = window_manager_get_top_window(window_manager());
    widget_t *view = widget_lookup(win, "scroll_view_keylock", 1);
    int choice = lock_choice();
    for (unsigned i = 0; view && i < widget_count_children(view); ++i) {
        widget_t *button = widget_get_child(widget_get_child(view, i), 0);
        image_base_set_image(widget_get_child(button, 0), (int)i == choice ? "select" : "unselect");
    }
    return 0;
}
int ringnav_keylock_rows(widget_t *win) {
    widget_t *view = win ? widget_lookup(win, "scroll_view_keylock", 1) : 0;
    if (!view) return 0;
    widget_destroy_children(view);
    int choice = lock_choice();
    for (int i = 0; i < 4; ++i) {
        widget_t *label =
            list_row(view, i == choice ? "select" : "unselect", lock_pick, (void *)(long)i);
        widget_set_text_utf8(label, tr(lock_names[i]));
    }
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
/* Appearance's Hide Apps, Hide Games, Hide App Store and Hide Hi-Res (HIDEAPPS, HIDEGAMES,
 * HIDESTORE, HIDEHIRES): Library's rows, gone at its next open (home.c ringnav_localmusic). */
static int hide_lib[4] __attribute__((section(".scratch")));
/* Display's Log Failed Artwork (CFARTLOG): coverflow_art.c build_art. */
static int cf_art_log __attribute__((section(".scratch")));
/* Display's Hide Duplicate Albums and Hide Duplicate Songs (CFDUPALBUMS, CFDUPSONGS):
 * coverflow_albums.c music_albums and coverflow_cover_tracks. */
static int cf_dups[2] __attribute__((section(".scratch")));
/* Library & Folders' Split Artists and Split Genres (SPLITARTISTS, SPLITGENRES): tag_split.c. */
static int split_on[2] __attribute__((section(".scratch")));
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
             { &st.album_strip, "ALBUMSTRIP" },
             { 0, 0 } }; /* POD_LIBRARY_FILL: 中文分支自有 action，无值无 key */
_Static_assert(sizeof pods / sizeof *pods == POD_COUNT, "a pods row per row");
/* a row's choices: Artist albums and the lock screen's Background and Slider three, Standby limit
 * and Crossfeed four, every other row two */
static int pod_choices(unsigned i) {
    if (i == POD_STANDBY || i == POD_CROSSFEED) return 4;
    return i == POD_ARTIST_CF || i == POD_LOCKGROUND || i == POD_LOCKSLIDER ? 3 : 2;
}
void pod_settings(void) {
    if (st.pod_read) return;
    for (unsigned i = 0; i < sizeof pods / sizeof *pods; ++i)
        if (pods[i].key) /* Artist albums defaults to Coverflow, Update Notifications, Receive
                            Audio, Return Unlocks and Disc Headings to On */
            *pods[i].value =
                config_value("Q2POD", pods[i].key, pod_choices(i),
                             i == POD_ARTIST_CF || i == POD_REMIND_DAILY || i == POD_BT_RECEIVE ||
                                 i == POD_LOCKRETURN || i == POD_DISC_HEADS);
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
 * (mclStartPlayer's hook yields Spotify and Internet Radio). Resume on connect off (the default):
 * a queue that was playing goes on, a paused one comes back paused, and nothing else starts. A
 * card game with the sound (addon.c) keeps it either way. */
int ringnav_bt_connect_start(int pause) {
    if (addon_game_audio()) return 0;
    if (pod_value(POD_RESUME)) return player_save_start(pause);
    int saved = media_owner() == 1 ? mclGetSavePlayStatus() : 0; /* 2 playing, 3 paused */
    return saved == 2 || saved == 3 ? player_save_start(saved == 3) : 0;
}
/* Standby limit's hours per choice: pod_text's row and ringnav_standby (system.c) sleep by it. */
const unsigned standby_hours[] = { 0, STANDBY_LIMIT_1, STANDBY_LIMIT_2, STANDBY_LIMIT_3 };
static void pod_text(int i) {
    if (i == POD_LIBRARY_FILL) { /* its row says how far the fill has got, not a fixed name */
        char t[64];
        library_fill_text(t, sizeof t);
        if (sg.pod_label[i]) widget_set_text_utf8(sg.pod_label[i], t);
        return;
    }
    static const char *const names[][4] = {
        { "充电上限 (%u%%)" },
        { "唤醒：单击", "唤醒：双击" },
        { "表演者视图：网格", "表演者视图：Cover Flow", "表演者视图：列表" },
        { "年份顺序：从新到旧", "年份顺序：从旧到新" },
        { "表演者分类：曲目表演者", "表演者分类：专辑表演者" },
        { "连接后续播" },
        { "时钟：标准", "时钟：大字" },
        { "表演者专辑排序：年份", "表演者专辑排序：名称" },
        { "音量防误触" },
        { "长按返回：最近页面", "长按返回：主菜单" },
        { "待机时限：关", "待机时限：%u 小时", "待机时限：%u 小时",
          "待机时限：%u 小时" },
        { "联动设备音量" },
        { 0 }, /* Sort's from coverflow.c */
        { "刷新 Cover Flow" },
        { 0 }, /* EQ per Output: a switch */
        { "按键音" },
        { "车载模式" },
        { N_("Smart Wi-Fi") },
        { "放大专辑封面" },
        { "文件夹专辑封面" },
        { "快速导航" },
        { "播放列表视图：列表", "播放列表视图：Cover Flow" },
        { "检测歌曲时长" },
        { "位置条" },
        { "主页隐藏流媒体" },
        { "主页隐藏文件夹" },
        { "更新通知：关闭", "更新通知：打开" },
        { "专辑视图：列表", "专辑视图：网格" },
        { "隐藏应用" },
        { "隐藏游戏" },
        { "隐藏应用商店" },
        { "隐藏 Hi-Res" },
        { "接收音频" },
        { "记录失败封面" },
        { "隐藏重复专辑" },
        { "隐藏重复歌曲" },
        { "锁屏布局：默认", "锁屏布局：一览" },
        { "锁屏背景：封面主色", "锁屏背景：纯色",
          "锁屏背景：模糊封面" },
        { "滑块：平直", "滑块：经典", "滑块：关闭" },
        { "返回键解锁" },
        { "转轮解锁" },
        { "显示采样率" },
        { "交叉馈送：关", "交叉馈送：低", "交叉馈送：中",
          "交叉馈送：高" },
        { "拆分表演者" },
        { "拆分流派" },
        { "专辑跳转" },
        { "分碟标题" },
        { "忽略专辑格式后缀" },
        { "补全封面与歌词" }, /* 中文分支自有 action：行上会显示补全过程 */
    };
    _Static_assert(sizeof names / sizeof *names == POD_COUNT, "a names entry per row");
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
            : pods[i].value        ? *pods[i].value
                                   : 0;
    const char *toggle = names[i][0] && !names[i][1] && i != POD_CF_REFRESH &&
                          i != POD_LIBRARY_FILL ? tr(names[i][0]) : 0;
    char room[128];
    const char *text = toggle ? toggle : tr(names[i][v]);
    if (i == POD_CHARGE || (i == POD_STANDBY && v))
        tk_snprintf(room, sizeof room, text, i == POD_CHARGE ? CHARGE_STOP : standby_hours[v]),
            text = room;
    if (toggle)
        list_toggle(sg.pod_label[i], text, v);
    else
        widget_set_text_utf8(sg.pod_label[i], text);
    /* Stock's rows, so stock's translations */
    if (i == POD_KEYTONE) widget_set_tr_text(sg.pod_label[i], "system_keytone");
    if (i == POD_CARMODE) widget_set_tr_text(sg.pod_label[i], "system_carmode");
    if (i == POD_COVERMODE) widget_set_tr_text(sg.pod_label[i], "playset_covermode");
    if (i == POD_FOLDERCOVER) widget_set_tr_text(sg.pod_label[i], "playset_foldercover");
}
/* Centre or tap toggles and saves. Charge limit takes effect on the next UI loop pass
 * (power_poll), Smart Wi-Fi within SMART_POLL_MS; Artists on the next load of an artist list, as
 * the artist page's switch does; Album View at Albums' next open, or at once on one that is open;
 * Fast Navigation's letters at the next spin, its half copies at Cover Flow's next idle pass;
 * Standby limit at the next Standby; Sort and Refresh Cover Flow at Cover Flow's next open
 * (coverflow.c), Refresh with a toast, as it changes nothing in view. */
static int pod_click(void *ctx, event_t *event) {
    int i = (int)(long)ctx;
    /* The fill's row first, before pod_settings' 40 reads: its press is the one that matters most
     * while the job runs. */
    if (i == POD_LIBRARY_FILL) { /* an action: start it, or stop the one running */
        if (library_fill_running())
            library_fill_cancel(), toast("已停止补全");
        else if (library_fill_start() && library_fill_open()) {
            int a = 0, s = 0, d = 0;
            char m[96];
            library_fill_counts(&a, &s, &d);
            tk_snprintf(m, sizeof m, "开始补全：专辑 %d 张，单曲 %d 首%s%s", a, s,
                        d & 1 ? "（专辑查询失败）" : "", d & 2 ? "（单曲查询失败）" : "");
            toast(m);
        }
        else
            toast("卡上没有可补全的歌曲");
        pod_text(i);
        return 0;
    }
    pod_settings();
    if (i == POD_ALBUM_STRIP) { /* swap it, then merge the names at once */
        st.album_strip = !st.album_strip;
        write_int_config(st.album_strip, "Q2POD", "ALBUMSTRIP");
        int ok = album_strip_apply();
        toast(!st.album_strip ? "已关闭；重扫曲库可恢复原名"
                              : ok ? "已去掉格式后缀并合并，重扫可恢复原名"
                                   : "曲库忙，稍后重试");
        pod_text(i);
        return 0;
    }
    if (i == POD_CF_SORT)
        coverflow_sort_step();
    else if (i == POD_CF_REFRESH) {
        coverflow_refresh_art();
        toast("Cover Flow 下次会重建封面");
    } else if (i == POD_ARTISTS) {
        int v = I(artist_type, 0) != 1;
        I(artist_type, 0) = v;
        write_int_config(v, "PLAYSET", "ARTISTTYPE");
    } else if (i == POD_ALBUM_GRID) {
        album_view_toggle();
    } else if (i == POD_KEYTONE) {
        g_keytone_flag = !g_keytone_flag;
        write_int_config(g_keytone_flag, "SYSSET", "KEYTONE");
        /* Click With Headphones, built just after this row on Controls, shows while it is on. */
        widget_t *item = P(P(st.setting_label[9], W_PARENT), W_PARENT);
        widget_set_visible(item, g_keytone_flag != 0, 0);
        widget_layout(P(item, W_PARENT));
    } else if (i == POD_CARMODE) {
        g_carmode = !g_carmode;
        write_int_config(g_carmode, "SYSSET", "CARMODE");
        g_carmode_state = 0;         /* as stock's row (0x4d3530) */
    } else if (i == POD_COVERMODE) { /* these two as stock's rows (0x4c0714) */
        g_bigcovermode = g_bigcovermode != 1;
        write_int_config(g_bigcovermode, "PLAYSET", "COVERMODE");
    } else if (i == POD_FOLDERCOVER) {
        g_foldercover_flag = !g_foldercover_flag;
        write_int_config(g_foldercover_flag, "PLAYSET", "FOLDERCOVER");
    } else {
        int *value = pods[i].value;
        *value = (*value + 1) % pod_choices(i);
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
        if (i == POD_BT_RECEIVE) toast("关闭再打开蓝牙以生效");
    }
    pod_text(i);
    return 0;
}

/* ---- 补全封面与歌词：跑的时候独占一屏，Return 就是停止 ---- */
static widget_t *fill_win, *fill_head, *fill_note;

static int fill_page_keyup(void *ctx, event_t *event) {
    if (I(event, EVENT_KEY) != KEY_RETURN) return 0;
    library_fill_cancel();
    return 11; /* RET_STOP: the page closes itself, as photos' does */
}

static int fill_page_closed(void *ctx, event_t *event) {
    fill_win = 0, fill_head = 0, fill_note = 0;
    return 0;
}

/* The fill's own screen: nothing else runs beside it, so no list shares its records and Return is
 * the one way out (and stops it). 0 when the page could not be made. */
int library_fill_open(void) {
    if (fill_win) return 1;
    if (!(fill_win = page_open("fill_page", fill_page_closed, fill_page_keyup))) return 0;
    fill_head = text(fill_win, 24, 132, 327, 34);
    widget_set_text_utf8(fill_head, "补全封面与歌词");
    theme_font(fill_head, ROLE_TITLE, FONT_ROW);
    fill_note = text(fill_win, 24, 180, 327, 96);
    widget_set_text_utf8(fill_note, "正在准备…");
    theme_font(fill_note, ROLE_TITLE, FONT_ROW);
    return 1;
}

/* Rewrites the screen's progress; 0 when there is no page. */
int library_fill_page_text(void) {
    char t[96];
    if (!fill_win || !fill_note) return 0;
    library_fill_text(t, sizeof t);
    widget_set_text_utf8(fill_note, t);
    return 1;
}

/* Done or stopped: the screen goes (lf_finish, onlinematch.c). */
void library_fill_close(void) {
    widget_t *w = fill_win;
    if (!w) return;
    fill_win = 0, fill_head = 0, fill_note = 0;
    window_manager_close_window_force(window_manager(), w);
}

/* The fill's row while it runs (ringnav_sleep, ui_loop.c): its text and the spinner turn there. */
void library_fill_row_text(void) {
    static unsigned last;
    unsigned at = (unsigned)time_now_ms();
    /* At most once a second. The fill's own screen takes the progress while it is up; the row
     * keeps its name then. */
    if (at - last < 1000) return;
    last = at;
    if (library_fill_page_text()) return;
}
void pod_rows(widget_t *win, const char *view_name, int first, int n, const char *const *icons) {
    widget_t *view = win ? widget_lookup(win, view_name, 1) : (void *)0;
    pod_settings();
    for (int i = 0; view && i < n; ++i) {
        sg.pod_label[first + i] = list_row(view, icons[i], pod_click, (void *)(long)(first + i));
        pod_text(first + i);
    }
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
                             "电池历史");
    boot_row(view);
    return result;
}
/* The Bluetooth page's list (stock's local builder, btmenu_rows), rebuilt whole on every search and
 * link change: its rows, five with Bluetooth on (one, the switch, off), then the device lists.
 * With Bluetooth on, Resume on connect, Control Device Volume and Receive Audio follow the fourth,
 * Bluetooth Headset Volume Control (bt_adjvol), each time, iconless and 78 high as stock's rows. */
int ringnav_btrows(widget_t *win, void *ctx) {
    static const char *const icons[] = { 0 };
    int result = stock_btrows_trampoline(win, ctx);
    if (!g_bluetoothflag) return result;
    pod_rows(win, "scroll_view_bluetooth", POD_RESUME, 1, icons);
    pod_rows(win, "scroll_view_bluetooth", POD_BT_LINK, 1, icons);
    pod_rows(win, "scroll_view_bluetooth", POD_BT_RECEIVE, 1, icons);
    widget_t *view = win ? widget_lookup(win, "scroll_view_bluetooth", 1) : (void *)0;
    unsigned n = view ? widget_count_children(view) : 0;
    if (n < 3) return result;
    for (unsigned k = 0; k < 3; ++k) {
        widget_t *row = widget_get_child(view, n - 3 + k);
        widget_resize(row, I(row, W_W), 78);
        widget_restack(row, 4 + k);
    }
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
};
/* Library & Folders: stock's Folder skip (0), then ours as built. */
static const unsigned char library_order[] = {
    2 /* Artists */,        3 /* Split Artists */,      4 /* Split Genres */,
    8 /* Album View */,     5 /* Artist album order */, 1 /* Year order */,
    10 /* Disc Headings */, 11 /* 忽略专辑格式后缀 */, 6 /* Folder Root */, 0 /* Folder skip */,
    9 /* Album Skip */,     7 /* Folder art */,
};
/* Connections, personalisation and daily controls, then device maintenance; About stays last.
 * Stock's Wheel Function, In-Vehicle, General and System stay hidden, its page left whole: the
 * wheel is Q2 Pod's (tools/build.py WHEEL_MODE), Power and Controls have In-Vehicle's, Key tone's
 * and Buttons lock's rows (pod_click, and the keylock page row), and the rows stock moved to System
 * are here, as they were (ringnav_systemset). */
static const unsigned char sysset_order[] = {
    1 /* Wireless */,
    2 /* Network */,
    3 /* Display */,
    9 /* Controls */,
    4 /* Power */,
    10 /* Date and time */,
    0 /* Language, with a language pack */,
    11 /* Update */,
    12 /* Reset */,
    5 /* Wheel Function, hidden */,
    6 /* In-Vehicle, hidden */,
    7 /* General, hidden */,
    8 /* System, hidden */,
    13 /* About */,
};

/* Folder Root (Q2POD FOLDERROOT): the card's top-level folder Home's Folder opens in, "" the card
 * itself; name holds 256. toolsReadConfig leaves name alone for a missing key and empty default.
 * ponytail: names over ROOT_MAX bytes or with an edge space are not offered: stock's config.ini
 * line (toolsWriteConfig's 257-byte sprintf, toolsReadConfig's 255-byte fgets, then trimmed) can't
 * keep them. */
#define ROOT_MAX 200
static void root_read(char *name) {
    name[0] = 0;
    toolsReadConfig("/mnt/data/config.ini", "Q2POD", "FOLDERROOT", name, "");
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
    unsigned info[36];
    root_read(name);
    tk_snprintf(path, 265, "/mnt/mmc/%s", name);
    return name[0] && name[0] != '.' && !strrchr(name, '/') && !__xstat(3, path, info) &&
           (info[5] & 0170000) == 0040000;
}
static void root_text(const char *name) {
    char t[320];
    if (name[0]) tk_snprintf(t, sizeof t, "文件夹起点：%s", name);
    widget_set_text_utf8(sg.root_label, name[0] ? t : "文件夹起点：存储卡");
}
/* Centre or tap: the next root, saved; Folder opens there from its next visit. */
static int root_click(void *ctx, event_t *event) {
    char name[256];
    root_read(name);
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
 * its own rows, so a row's kept label is its page's. */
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
        if (title) widget_set_text_utf8(title, "资料库与文件夹");
        pod_rows(win, "scroll_view_playset", POD_YEAR_OLD, 2, icons);
        pod_rows(win, "scroll_view_playset", POD_SPLIT_ARTISTS, 2, split_icons); /* under Artists */
        pod_rows(win, "scroll_view_playset", POD_ARTIST_AZ, 1, icons);
        char name[256];
        root_read(name);
        sg.root_label = list_row(view, "playset_folderjump", root_click, 0);
        root_text(name);
        pod_rows(win, "scroll_view_playset", POD_FOLDERCOVER, 1, cover_icons + 1);
        pod_rows(win, "scroll_view_playset", POD_ALBUM_GRID, 1, icons);     /* under Artists */
        pod_rows(win, "scroll_view_playset", POD_ALBUM_SKIP, 1, icons + 1); /* after Folder Skip */
        pod_rows(win, "scroll_view_playset", POD_DISC_HEADS, 1, icons);     /* after Year Order */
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
                         "资料库与文件夹");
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

void setting_text(int i) {
    static const char *const home[] = { "主菜单：分栏", "主菜单：全屏", "主菜单：轮播" },
                             *const battery[] = { "电池显示：图标", "电池显示：百分比",
                                                  "电池显示：图标与百分比",
                                                  "电池显示：图标内百分比" },
                             *const light[] = { "浅色模式：关", "浅色模式：开",
                                                "浅色模式：自动" };
    int a = accent();
    const scheme_t *S = scheme();
    /* the card theme's rows (card_theme_sets) name it, not a stored value */
    const char *const names[] = {
        card_theme_sets(SETTING_ACCENT) ? "强调色：卡主题"
        : S->label                      ? (const char *)0
                                        : accent_names[a],
        home[st.home],
        card_theme_sets(SETTING_BATTERY) ? "电池：卡主题" : battery[st.battery],
        (const char *)0,
        (const char *)0,
        (const char *)0,
        card_theme_sets(SETTING_LIGHT) ? "浅色模式：卡主题" : light[st.light],
        (const char *)0,
        (const char *)0
    };
    char text[192];
    if (i == 0 && S->label) {
        tk_snprintf(text, sizeof text, "强调色：%s", tr(S->label));
        row_label(st.setting_label[0], text);
        return;
    }
    if (i == 3 || i == 4 || i >= SETTING_OWN) {
        if (i == 3)
            tk_snprintf(text, sizeof text, "主题：%s", theme()->name);
        else if (i == 4 && shortcut() == SHORTCUT_NONE)
            tk_snprintf(text, sizeof text, "%s", "快捷入口：无");
        else if (i == 4)
            tk_snprintf(text, sizeof text, "快捷入口：%s", tr(ipod_home_shortcut()));
        else {
            const theme_key_t *K = &theme_keys[i - SETTING_OWN];
            const char *value = tr(K->names[st.own[i - SETTING_OWN]]);
            if (theme()->set_text) { /* the label and the value's name, unsplit */
                list_value(st.setting_label[i], tr(K->label), value);
                return;
            }
            tk_snprintf(text, sizeof text, "%s: %s", tr(K->label), value);
        }
        row_label(st.setting_label[i], text);
        return;
    }
    static const char *const toggles[] = { "圆角",       0,
                                           "智能常亮",           "居中正在播放",
                                           "戴耳机时按键音", "单按拖动",
                                           "标题栏显示时间" };
    if (i == 5 || i >= 7) {
        list_toggle(st.setting_label[i], tr(toggles[i - 5]), *setting_values[i]);
        return;
    }
    row_label(st.setting_label[i], tr(names[i]));
}

/* Centre or tap cycles the row's value and saves it. A new accent or theme reaches the payload's
 * drawing on the next paint, and the theme's colors and images once every cached image is dropped
 * and the screen repaints; Home takes its new layout and Streaming label at once (never
 * recreated), and an open Now Playing its progress bar. */
/* A Theme's preset (its theme.xml's), applied as it is chosen: Classic light, Classic Blue, Time
 * in Title and its own switches on; Modern light, Cobalt, square, Time in Title off; Minimal dark,
 * Graphite, rounded, Time in Title on; all Split. Light Mode's Auto, the battery and Centred Now
 * Playing are kept. Only a change is saved. */
static void setting_put(int *value, int v, const char *key) {
    if (*value != v) write_int_config(*value = v, "IPOD", key);
}
/* A theme whose settings are another's (its accent key the same: Classic Modern's are Classic's)
 * keeps them on a switch between the two: no preset. */
static int themes_share(const char *accent_key, const theme_t *T) {
    return !tk_strcmp(accent_key, T->accent_key);
}
/* live 0 saves the preset alone (restart_confirm: the running state keeps the booted theme). */
static void theme_preset(const theme_t *T, int live) {
    int buf[11];
    if (live) st.light_day = light_day(clock_now(buf));
    for (int k = 0; k < T->n_opts; ++k) {
        const option_t *o = &T->opts[k];
        int *v = option_slot(T, o->setting), was = *v;
        if (o->preset >= 0 && *v != o->keep)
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

void restart_confirm(int setting, int value);
static int setting_click(void *ctx, event_t *event) {
    int i = (int)(long)ctx;
    if (card_theme_sets(i)) { /* nothing to cycle or save while the card theme sets it */
        toast("由卡主题设定");
        return 0;
    }
    const theme_t *T = theme();
    int *value = option_slot(T, i), was = *value;
    const char *key = option_key(T, i);
    /* Graphite, ..., Plum, Green, Pink, Classic Blue, Ivory (masks skip the last two where they are
     * another theme's) */
    static const int accent_next[] = { 1, 2, 3, 4, 5, 6, 8, 0, 10, MINIMAL_ACCENT, 9 };
    _Static_assert(sizeof accent_next / sizeof *accent_next == ACCENT_N, "one per ACCENTS row");
    if (i == 4) return display_open((void *)DISPLAY_SHORTCUT, event); /* its picker */
    if (i) {
        const option_t *o = option_of(T, i);
        unsigned mask = o && o->values ? o->values : ~0u;
        do
            *value = (*value + 1) %
                     (i >= SETTING_OWN ? theme_keys[i - SETTING_OWN].n : setting_counts[i]);
        while (!(mask >> *value & 1));
    } else { /* Graphite, ..., Pink, then the theme's own (Classic Blue, Ivory) */
        const option_t *o = option_of(T, SETTING_ACCENT);
        unsigned mask = o && o->values ? o->values : (1u << ACCENT_N) - 1;
        do {
            int v = *value >= ACCENT_N ? *value + 1 : accent_next[*value];
            if (!v && T->n_schemes > ACCENT_N && *value < ACCENT_N) v = ACCENT_N;
            *value = v < T->n_schemes ? v : 0;
        } while (!(mask >> *value & 1));
    }
    if (i >= SETTING_OWN && geom_with(T, i, *value, 0) != st.geom) {
        int v = *value; /* an own option's value that boots another set */
        *value = was;
        restart_confirm(i, v);
        return 0;
    }
    write_int_config(*value, "IPOD", key);
    if (i == 6) { /* Auto applies from this click */
        int buf[11];
        st.light_day = light_day(clock_now(buf));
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
 * relaid, the Appearance rows (Theme and t's options) redrawn, the per-theme caches dropped and
 * everything repainted. */
void theme_select(int t) {
    const char *was = theme()->accent_key;
    setting_put(&st.theme, t, "THEME");
    if (!themes_share(was, theme())) theme_preset(theme(), 1);
    coverflow_home_layout();
    settings_layout(window_manager());
    np_theme();
    st.pct_digit = st.pct_sign = 0; /* the battery's digits, measured again in t's font */
    const theme_t *T = theme();
    setting_text(SETTING_THEME);
    for (int k = 0; k < T->n_opts; ++k) setting_text(T->opts[k].setting);
    np_fill(0);
    image_manager_unload_all(image_manager());
    widget_invalidate_force(window_manager(), (void *)0);
}
int theme_restart(int t) { return geom_with(&themes[t], -1, 0, 1) != st.geom; }
/* The Restart to apply? confirm: 1 when the user says yes. */
int restart_asked(void) { return confirm_over("重启以应用？", "重启", 0) == 10; }
/* A choice that needs another geometry set: confirmed, the config takes value (a theme its presets
 * too, its own options' among them) and the Q2 restarts into it, ringnav_reboot saving the queue
 * first; the running state stays the booted set's theme until then, as theme_boot requires.
 * Cancelled, nothing is written and nothing changes. */
void restart_confirm(int setting, int value) {
    if (!restart_asked()) return;
    const theme_t *T = theme();
    int was = *option_slot(T, setting);
    setting_put(&was, value, option_key(T, setting));
    if (setting == SETTING_THEME && !themes_share(T->accent_key, &themes[value]))
        theme_preset(&themes[value], 0);
    ringnav_reboot();
}
static int theme_pick(void *ctx, event_t *event) {
    int t = (int)(long)ctx;
    accent();
    if (t == st.theme) return 0;
    if (theme_restart(t)) {
        restart_confirm(SETTING_THEME, t);
        return 0;
    }
    theme_select(t);
    widget_t *win = window_manager_get_top_window(window_manager());
    widget_t *view = win ? widget_lookup(win, "scroll_view_display", 1) : (void *)0;
    for (unsigned i = 0;
         view && view == theme_view && i < THEME_N && i < widget_count_children(view); ++i)
        image_base_set_image(widget_get_child(widget_get_child(widget_get_child(view, i), 0), 0),
                             theme_rows[i] == t ? "select" : "unselect");
    return 0;
}

static void setting_row(widget_t *view, int i) {
    static const char *const icons[] = {
        "system_display",    "playset_covermode", "system_powermanager", "system_display",
        "playset_covermode", "system_display",    "system_display",      "system_display",
        "playset_covermode", "system_keytone",    "playset_covermode",   "system_display"
    };
    const char *icon = i < SETTING_OWN ? icons[i] : "system_display";
    st.setting_label[i] = list_row(view, icon, i == SETTING_THEME ? display_open : setting_click,
                                   (void *)(long)(i == SETTING_THEME ? DISPLAY_THEMES : i));
    setting_text(i);
}

/* systemset_display_page_init: stock builds its four rows (0x4c6b94: a s_listitem_black list_item
 * holding a 335x70 s_btn_listitem button with a 52px icon, a 24px label at x 72 and list_into).
 * Its fourth, Show Navigation Bar, goes: the themes own the bar and each list's box, so stock's
 * switch is held on (tools/build.py NAV_SHOWN). Smart Awake and Night Shift (the brightness icon,
 * opening its slider page, crossfade.c) join them, then Appearance and Coverflow, each opening
 * stock's page again (display_open) with its stock rows dropped and its own instead: Theme, Light
 * Mode, Accent, Corners, Home, Shortcut, Battery, Time in Title, Centred Now Playing; Artist View,
 * Sort and Refresh Cover Flow. Controls is System settings' row (ringnav_systemset) on the
 * same page: the wheel, the buttons and what the buttons do. The value rows show it in the label
 * and have no chevron, since they change in place. ponytail: stock's page opened over itself; its
 * own rows' state is never touched on a sub-page. */
int ringnav_display(widget_t *win, void *ctx) {
    static const char *const
        titles[] = { 0,           "外观", N_("Cover Flow"), "控制",
                     "主题", "隐藏",       "快捷入口" },
        *const sub_icons[] = { 0, "system_display", "playset_covermode", "playset_folderjump" };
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
        night_row(list_row_into(view, "display_backlight", xfade_open, (void *)3));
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
    if (sub == DISPLAY_THEMES) { /* the built-ins */
        accent();
        for (int i = 0; i < THEME_N; ++i) {
            int t = theme_rows[i];
            widget_set_text_utf8(
                list_row(view, t == st.theme ? "select" : "unselect", theme_pick, (void *)(long)t),
                themes[t].name);
        }
        theme_view = view;
        return result;
    }
    if (sub == DISPLAY_SHORTCUT) { /* shortcut_pick.c's rows, opened on the chosen one */
        shortcut_rows(view);
        theme_view = view;
        return result;
    }
    if (sub == DISPLAY_COVERFLOW) {
        pod_rows(win, "scroll_view_display", POD_ARTIST_CF, 1, cf_icons);
        pod_rows(win, "scroll_view_display", POD_PL_CF, 1, cf_icons);
        pod_rows(win, "scroll_view_display", POD_CF_SORT, 2, cf_icons + 1);
        pod_rows(win, "scroll_view_display", POD_BIG_LIB, 1, cf_icons + 3);
        pod_rows(win, "scroll_view_display", POD_SCAN_DURATIONS, 1, cf_icons + 3);
        pod_rows(win, "scroll_view_display", POD_CF_POSITION, 1, cf_icons + 3);
        pod_rows(win, "scroll_view_display", POD_CF_DUP_ALBUMS, 1, cf_icons + 3);
        pod_rows(win, "scroll_view_display", POD_CF_DUP_SONGS, 1, cf_icons + 3);
        pod_rows(win, "scroll_view_display", POD_CF_ART_LOG, 1, cf_icons + 3);
        return result;
    }
    if (sub == DISPLAY_APPEARANCE) {
        /* Theme, then the active theme's options in order, Show Sample Rate after the bar's rows
         * (Show Wordmark ends them; at the end for a theme without it), and Hide last */
        const theme_t *T = theme();
        int rate = 0;
        setting_row(view, SETTING_THEME);
        for (int k = 0; k < T->n_opts; ++k) {
            setting_row(view, T->opts[k].setting);
            if (T->opts[k].setting == SETTING_OWN + OWN_SHOWQ2POD && !rate++)
                pod_rows(win, "scroll_view_display", POD_SAMPLERATE, 1, home_icons);
        }
        if (!rate) pod_rows(win, "scroll_view_display", POD_SAMPLERATE, 1, home_icons);
        widget_set_text_utf8(
            list_row_into(view, "system_display", display_open, (void *)DISPLAY_HIDE), "隐藏");
        return result;
    }
    if (sub == DISPLAY_HIDE) { /* Appearance's Hide page: Home's and the Library's hides */
        pod_rows(win, "scroll_view_display", POD_HIDE_STREAM, 2, home_icons);
        pod_rows(win, "scroll_view_display", POD_HIDE_APPS, 2, home_icons);
        pod_rows(win, "scroll_view_display", POD_HIDE_STORE, 2, home_icons);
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
    if (name) tk_snprintf(text, sizeof text, "默认启动：%s", name);
    widget_set_text_utf8(label, name ? text : "默认启动：Q2 Pod");
}
/* The next app by name, Q2 Pod after the last, the card read again; none there, nothing saved */
static int boot_click(void *label, event_t *event) {
    if (!addon_takeovers()) return boot_text(label), 0;
    int k = boot_place() + 1;
    const char *id = addon_takeover_id(k), *value = id ? id : "q2pod";
    if (!blob_io(BOOT_TARGET, BOOT_TARGET ".tmp", (void *)value, strlen(value), 1)) {
        unlink(BOOT_TARGET ".tmp");
        toast("无法保存启动选项");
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
int ringnav_systemset(widget_t *win, void *ctx) {
    int result = stock_systemset_trampoline(win, ctx);
    widget_t *view = win ? widget_lookup(win, "scroll_view_sysset", 1) : (void *)0;
    if (view) {
        /* Stock's System page's rows and Date & Time, which V1.34 took off this list */
        static const char *const moved[][2] = { { "system_time", "systemset/datetime_page" },
                                                { "system_update", "systemset/fwupdate_page" },
                                                { "system_reset", "systemset/reset_page" },
                                                { "system_about", "systemset/about_page" } };
        widget_set_text_utf8(
            list_row_into(view, "playset_folderjump", display_open, (void *)DISPLAY_CONTROLS),
            "控制");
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

/* Streaming's Configuration (docs/internals.md#streaming-configuration): Tidal's and Spotify's
 * cache caps, 512 MB to 8 GB, each kept in its folder's .cache-size as "<MB>M", librespot's
 * --cache-size-limit form, which the card's Spotify launcher reads when it starts librespot. Files,
 * not config.ini: tidal.c's trim reads Tidal's on its download thread, and blob_io renames it into
 * place, so a half-written one is never read. And a row that stops every stream and add-on. */
static const char *const sc_dirs[] = { TIDAL_DIR, SPOT_DIR };

/* The choice i, the cap being 512 << i MB: 2 (2 GB) when the file is missing or holds another. */
int stream_cache(int spotify) {
    char path[48], s[12];
    tk_snprintf(path, sizeof path, "%s/.cache-size", sc_dirs[spotify]);
    state_read(path, s, sizeof s);
    unsigned mb = (unsigned)atoi(s + 1);
    for (int i = 0; i < 5; ++i)
        if (mb == 512u << i) return i;
    return 2;
}

/* Row i's caption: a cache row's size, or Erase Spotify Data's state. */
static void sc_text(int i) {
    static const char *const sizes[] = { "512 MB", "1 GB", "2 GB", "4 GB", "8 GB" };
    char s[96];
    if (i < 2)
        tk_snprintf(s, sizeof s, i ? "Spotify 缓存：%s" : "Tidal 缓存：%s",
                    sizes[stream_cache(i)]);
    /* NOLINTNEXTLINE(clang-analyzer-security.ArrayBound): i < 3: the cache rows and Erase's */
    widget_set_text_utf8(widget_get_child(st.sc_row[i], 0),
                         i < 2            ? s
                         : shelf_erase(0) ? "正在清除…"
                         : st.sc_armed    ? "再按一次以清除登录信息与缓存"
                                          : "清除 Spotify 数据");
}

/* netupdate.c's erase ended: .cache-size went with it, so Spotify's row reads 2 GB again. */
void stream_erased(void) {
    if (st.sc_page) sc_text(1), sc_text(2);
}

/* The services Streaming lists, each shown or hidden by a check row on its Configuration page:
 * 0 stock's Tidal, 1 Spotify, the card apps (addon.c's order), then Tidal Downloads, Internet
 * Radio and AirPlay. Q2POD STREAMHIDE in config.ini holds the hidden ones' keys, comma separated:
 * a fixed row's upper case one, a card app's id (lower case, so never one of those), so a hidden
 * app stays hidden whatever its place. Missing, every row shows. Configuration is never hidden. */
static const char *const svc_fixed[][2] = { { "TIDAL", "TIDAL" },
                                            { "SPOTIFY", "Spotify" },
                                            { "DOWNLOADS", "Tidal 下载" },
                                            { "RADIO", "网络电台" },
                                            { "AIRPLAY", "AirPlay" } };
/* Service i's key (label 0) or row label (1), as Streaming last listed them. */
static const char *svc(int i, int label) {
    if (i >= 2 && i < 2 + st.svc_n) return label ? addon_name(i - 2) : addon_id(i - 2);
    const char *s = svc_fixed[i < 2 ? i : i - st.svc_n][label];
    return label ? tr(s) : s;
}
void svc_hidden(char *s) {
    s[0] = 0; /* as root_read: a missing key leaves s alone */
    toolsReadConfig("/mnt/data/config.ini", "Q2POD", "STREAMHIDE", s, "");
}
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
        toast("无法保存设置");
        return 0;
    }
    toolsWriteConfig("/mnt/data/config.ini", "Q2POD", "STREAMHIDE", hide);
    list_toggle(sg.sc_check[i], svc(i, 1), !hidden);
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

/* A cache row steps to the next size and saves it: Tidal's applies at the next download's trim,
 * Spotify's when librespot next starts. Erase Spotify Data wants a second press in a row, as the
 * App Store's Remove: any other row's press or leaving the page drops the first. Stop Streaming
 * Services ends librespot and its restart loop, a radio station, the card apps (addon.c) and a
 * stock stream (Tidal's) queue, so the keys and the output are local music's again; local music
 * already stopped is left as it is. */
static int sc_click(void *ctx, event_t *event) {
    int i = (int)(long)ctx;
    st.sc_armed = i == 2 && !st.sc_armed && !shelf_erase(0); /* erasing: says to wait */
    if (i == 2 && !st.sc_armed) shelf_erase(1);
    sc_text(2);
    if (i > 4) return svc_toggle(i - 5);
    if (i == 2) return 0;
    if (i == 3) {
        unsigned type = (unsigned)MCL(MCL_TYPE);
        spot_stop();
        radio_stop();
        addon_stop();
        tidal_all_stop();
        if (type != 1 && (type & 0xf000) != 0xf000 && mclGetPlayStatus() != 1) player_stop();
        toast("已停止流媒体服务");
        return 0;
    }
    if (i == 1 && shelf_erase(0))
        return toast("请等待当前任务完成"), 0; /* it rm -rfs */
    char path[48], tmp[52], s[8];
    int n = tk_snprintf(s, sizeof s, "%uM", 512u << (stream_cache(i) + 1) % 5);
    tk_snprintf(path, sizeof path, "%s/.cache-size", sc_dirs[i]);
    tk_snprintf(tmp, sizeof tmp, "%s.tmp", path);
    mkdir(sc_dirs[i], 0755);
    if (!blob_io(path, tmp, s, (unsigned)n, 1)) toast("无法保存设置");
    sc_text(i);
    return 0;
}

int stream_config(void *ctx, event_t *event) {
    if (st.sc_page || !(st.sc_page = page_open("streamconf_page", page_closed, page_keyup)))
        return 0;
    int n = SVC_FIXED + st.svc_n;
    widget_t *view = page_list(st.sc_page, st.sc_page, 0, "流媒体设置", 5 + n, 48);
    for (int i = 0; i < 3; ++i)
        st.sc_row[i] = page_row_detail(view, i, "", 0, sc_click), sc_text(i);
    page_row_detail(view, 3, "停止流媒体服务", 0, sc_click);
    /* a gap before the toggles, clear as the rows (the theme's default list_item fills) */
    int rh = page_h(48);
    widget_use_style(list_item_create(view, 0, 4 * rh, 375, rh), "s_listitem_black");
    char hide[SVC_HIDE];
    svc_hidden(hide);
    for (int i = 0; i < n; ++i) {
        sg.sc_check[i] = widget_get_child(page_row_detail(view, 5 + i, "", 0, sc_click), 0);
        list_toggle(sg.sc_check[i], svc(i, 1), !svc_find(hide, i));
    }
    return 0;
}

/* systemset_about_page_init: stock's seven rows (0x4c0de4) and its thanks (about_more, a 100 px
 * list_item of wrapped text, the eighth child, dropped here: stock builds it and never reads it
 * again), each row a s_listitem_black list_item holding a 335x70 s_btn_listitem button, a 166px
 * s_scrlabel_white24l title at x 10 and a 149px s_scrlabel_white20r value at x 176, both focus-only
 * scrolling with ellipses. FW. Version (row 1) reads demo's version literal, which carries the
 * updater tag (tools/build.py TAG), so it shows the stock firmware's again; a CFW. Version row in
 * the same widgets follows it. Its button has no name, so stock's row click (atoi of the name,
 * 0x4c12f8) ignores it. */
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
        about_label(button, 10, 166, "s_scrlabel_white24l", "自制固件版本");
        about_label(button, 176, 149, "s_scrlabel_white20r", Q2POD_VERSION);
        widget_restack(P(button, W_PARENT), 2);
    }
    return result;
}
