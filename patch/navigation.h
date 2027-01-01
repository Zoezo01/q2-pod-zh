#ifndef Q2_NAVIGATION_H
#define Q2_NAVIGATION_H
/* navigation.c's shared state, types and macros, and the functions each file of tools/build.py's
 * NAVIGATION calls in another. */
#include "chapters.h"
#include "offsets.inc"
#include "peq.h" /* libc/libcstl imports (deque_*, send) and the shared helpers */
#include "playback.h"
#include "stock.h"
#include "themes.h" /* tools/theme.py: the themes' enums and macros; theme_engine.c has the tables */
#include "xiph.h"
#undef select /* navigation.c's UI selection helper; headset.c uses libc select */

#define STOP 11
#define MAX_ENTRIES 512
#define POS_MEM 64
#define B(p, o) (*(unsigned char *)((char *)(p) + (o)))

typedef struct {
    int ctx, id; /* logical row + 1; 0 = unused */
    unsigned scope, hash, hash2;
    unsigned song; /* path and CUE start in a local table */
    int rows, y;
} position_t;

/* AWTK's glyph_t (16 bytes, glyph_clone's copy): the ink's box from the pen, y its top from the
 * baseline (up is negative); canvas_draw_text moves the pen by advance. */
typedef struct {
    short x, y;
    unsigned short w, h, advance;
    unsigned char format, pitch;
    const void *data;
} glyph_t;

/* Writable state lives in the zero-filled page the builder maps past the payload text.
 * center_timer defers confirmation; wheel_* scale repeated fast detents; pos_* remember
 * the selected row per audited context across page recreation; reveal_* pin the recall glide so
 * an interruption cannot silently rewrite that memory. */
typedef struct {
    unsigned last_center; /* release time of the pending selection press */
    unsigned center_timer, center_token, center_scope, center_hash, center_hash2;
    int center_id, center_ctx, center_rows;
    unsigned cf_letter, cf_letter_at, cf_letter_timer;
    int cf_letter_held; /* the thumb's letters: shown until it lifts */
    widget_t *cf_letter_surface;
    widget_t *home_surface;   /* non-null also marks a step accepted at time zero */
    widget_t *center_top;     /* top window of that press */
    widget_t *center_surface; /* navigation surface of that press */
    widget_t *play_all;       /* focused action bar, compared only */
    unsigned last_wheel;      /* time of the previous wheel detent */
    int wheel_dir;            /* direction of that detent */
    unsigned wheel_run;       /* continuous same-direction spin ms + 1; capped at full speed */
    unsigned char wheel_gap, wheel_prior; /* last two gaps in a row run, at most 140 ms */
    int touch_mode; /* session-wide drawing preference, independent of selection */
    widget_t *wheel_top, *wheel_surface;
    unsigned wheel_scope;
    int wheel_ctx;
    /* iPod: a Return by button ends touch mode once stock has handled it */
    unsigned untouch_timer;
    int relight; /* this touch landed with the selection shown: its lift shows it again */
    /* iPod: the row pressed_pill last drew grey, and the repaint once it is released */
    widget_t *press_row;
    unsigned press_timer;
    /* wheel ticks held while a page slides or loads (hold_wheel), replayed into it */
    int held;
    unsigned held_at, held_timer;
    void *held_ctx;
    unsigned held_event[12];
    position_t pos[POS_MEM];  /* most recently selected first; keyed by context and scope */
    widget_t *reveal_surface; /* surface of the interrupted recall glide, 0 when none */
    int reveal_id;            /* logical row that glide was bringing into view */
    /* Bump repaint and wrap arm; the widget token rejects recycled surfaces. */
    widget_t *fx_surface;
    int fx_token, bump_dir, edge_dir, edge_id;
    unsigned fx_timer, edge_time;
    /* Resume: the saved places, file seconds by path hash, most recent first; the track polled
     * (rs_key, listen_key's, 0 none) and whether it is long, its last seconds, the seconds last
     * saved and how many polls they stood still; rs_pending is the place to restore once it plays,
     * rs_settle a track change one poll old. rs_file is its path's hash, rs_cue and rs_end its CUE
     * start and end, rs_total its seconds. A Resume row at rs_go_at asked for rs_go seconds into
     * the chapter identified by rs_go_key and rs_go_end. */
    struct {
        unsigned key;
        int sec;
    } spots[RESUME_SLOTS];
    unsigned spots_read, spots_fails, rs_at, rs_key, rs_file, rs_go_key, rs_go_at;
    int rs_long, rs_settle, rs_sec, rs_saved, rs_still, rs_pending, rs_cue, rs_end, rs_total, rs_go,
        rs_go_end, rs_stopped;
    int rs_spoken; /* under Podcasts or Audiobooks: resumed at any length, never counted */
    /* Play counts by path hash (plays_read once loaded); the playing track's last second, the
     * seconds of it heard, whether this play has counted and been scrobbled, and .scrobble.ini's
     * PERCENT (1-100, else 0) as it read when the play began. */
    struct {
        unsigned key, n;
    } plays[PLAYS_SLOTS];
    unsigned plays_read, plays_fails, ls_key;
    int ls_sec, ls_heard, ls_done, ls_sent, ls_pct;
    /* Most Played's page and its tracks: the last ranking plus the songs counted since, kept across
     * opens while the library is at library_lists.c's mp_gen; the hold menu reads them too
     * (page_tracks). */
    widget_t *mp_page;
    void *mp_list;
    widget_t *ch_page;
    chapters *ch;
    unsigned ch_timer, ch_track, ch_key;
    int ch_cue, ch_end;         /* the Chapters track's CUE start and end, file seconds */
    widget_t *sc_page, *sc_row; /* Streaming's Configuration page and its cache row */
/* Streaming's services (svc): three fixed, and at most APPS_MAX card apps. */
#define SVC_FIXED 3
#define SVC_MAX (SVC_FIXED + APPS_MAX)
#define SVC_HIDE 260 /* STREAMHIDE, "key,key" */
#define SVC_PROP "ringnav_svc"
    int svc_n; /* the card apps Streaming listed at its last build */
    /* Ratings (ratings.c keeps the rest): Now Playing's window and the window the picker is up on
     * (0 when down); the page a Ratings list or Long Songs opened, with its tracks (page_tracks).
     */
    widget_t *rate_win, *rate_on;
    widget_t *rt_page;
    void *rt_list;
    int dark; /* 1: the backlight was off at the last UI loop pass; 2: a centre press woke it */
    /* Battery & Charging's Charge Limit (read once from config.ini's Q2POD), the value labels of
     * that row and Artists, and the poll: charging is held off at the limit; last_input times the
     * screen-on idle. year_old: Year order, oldest first. resume: Bluetooth's Resume on connect on.
     * hold_home: Hold Return goes Home. standby_limit: Standby limit's choice. smart_wifi: Power's
     * Smart Wi-Fi on (smart_poll). big_library: Cover Flow's Fast Navigation on. playlist_cf:
     * Playlists open as Cover Flow. */
    int pod_read, charge_limit, wake_double, wake_pass, wake_eat,
        wake_down, /* 1: the held Centre press passes; 2: it is dropped */
        charge_held, artist_cf, year_old, resume, lock_clock, artist_az, hold_home, standby_limit,
        eq_output, smart_wifi, big_library, playlist_cf, scan_durations, cf_position, hide_stream,
        hide_folder, remind_daily, album_skip,
        crossfeed,       /* crossfeed: Playback's level, 0 Off .. 3 High */
        night_listening; /* 0 Off, 1 Low, 2 High */
    unsigned wake_at; /* Wake: Double press, the screen-off centre press a second one must follow */
    unsigned woke_at; /* the centre press that woke the screen, then its first lit loop pass */
    unsigned return_at;          /* chord_gate: Return's press while held, else 0 */
    int chord_eat;               /* 1: the held Centre press is dropped; -1: it passes */
    unsigned chord_at;           /* the last Centre event chord_gate saw */
    unsigned return_up;          /* chord_gate: a hold's release, else 0 */
    unsigned edge_held, edge_at; /* chord_gate: edge buttons held (bits), the last one's press */
    unsigned edge_seen;          /* chord_gate: an edge button's last press or repeat */
    unsigned centre_at, centre_hold; /* a passing Centre press, and its hold timer */
    int centre_rim;                  /* 1: an edge press came within CHORD_MS of it: no click */
    int return_eat;                  /* 1: a ghost Return press is dropped */
    unsigned return_eat_at;
    widget_t *np_origin; /* the page Hold Return opened Now Playing over */
    widget_t *dc_top;    /* the page of the last centre press no list click took, and its time */
    unsigned dc_at;
    unsigned charge_at, last_input;
    unsigned touch_at; /* the last pointer event's time, type and place (stale_heal, stale_note) */
    int touch_type, touch_x, touch_y, stale_notes;
    int toasts; /* toast()'s dialogs open, nested ones too, for the stall record (stall_write) */
    widget_t *pull_page, *pull_surface;
    int pull_x, pull_y, pull_claimed;
    unsigned pull_scope;
    widget_t *sel_w; /* the surface whose selection was last drawn */
    int sel_row, sel_y;
    widget_t *paint_w,
        *sel_widget; /* paint-local color mapping, never stored on recycled widgets */
    int sel_home;
    unsigned clock_key;   /* minute + 1 and format bits; 0 before the first, ~0 for --:-- */
    unsigned clock_timer; /* clock_due, at the next minute; 0 until the bar first paints */
    int clock_full;       /* g_time24h_flag as clock_show last read it */
    /* The status bar's Bluetooth, Wi-Fi and battery widgets, looked up once (the bar is never
     * destroyed); the codec badge shown (index + 1 in BT_CODECS, 0 none), its fade step (0 showing,
     * CODEC_STEPS the glyph fading in, 2 * CODEC_STEPS done) and timer; the battery slot's last
     * level, charge and low state. Classic's bar also has a title (bar_title_sync), from the
     * top window title_win and, when a label holds it, title_lbl (both found once per window). */
    widget_t *bar_bt, *bar_wifi, *bar_pct, *bar_slot, *bar_icon, *bar_idle, *bar_state, *bar_eq,
        *bar_title, *title_win, *title_lbl,
        *action_view, /* Songs' action bar on title_win, under a set with action_row */
        *play_word;   /* 中文版：状态栏的 正在播放/播放暂停 标签 */
    int word_key, word, bar_own, bar_named;
    /* The confirm on show that confirm_over opened: its second cell's verb, whether it is the
     * tray, and its window */
    const char *confirm_verb;
    int confirm_tray;
    widget_t *confirm_win;
    int codec, codec_step, batt_mode;
    unsigned codec_timer, batt_key, bar_timer;
    int pct_digit, pct_sign; /* BATT_PX advances of '0' and '%', measured on the first paint */
    unsigned letter_timer;   /* the fast-scroll letter shows while this runs */
    /* Now Playing's window and payload-filled widgets, and the sources they last showed. */
    widget_t *np_win, *np_pos, *np_album, *np_slider, *np_remain, *np_elapsed, *np_cover, *np_title;
    int np_bold;                 /* the title's font: theme_font's face | px << 2, -1 not set yet */
    widget_t *np_slide, *np_lrc; /* the art/lyrics/info pages and the lyric lines' scroll_view */
    int np_open_layout;          /* NP_* on this page. Appearance changes the next one. */
    int np_full; /* Now Playing's full-screen lyrics (np_lyrics.c np_full): 2 the iPod page's */
    unsigned *np_spin; /* theme_pictures.c's cropped source, only while a cover can turn */
    /* The full-screen art's song name, its shade and its window, the fade's step and timer
     * (ringnav_bigcover) */
    widget_t *bc[3];
    int bc_step;
    unsigned bc_timer, bc_track, bc_repaint;
    /* Classic (classic_pages): the rating panel, the slider page and its slider; the volume in the
     * time row's place. */
    widget_t *rate_box, *slider_win, *slider_w, *slider_sw;
    const __WCHAR_TYPE__ *slider_hint; /* its caption */
    widget_t *t9_page, *t9_back;       /* t9_box's page and chevron, while its box lives */
    /* Classic's message screens (msg_open; classic_pages.c keeps the rest): USB's page and the
     * scan's dialog. usb_lun: USB Storage's card has read open (usb_poll). */
    widget_t *usb_win, *msg_win;
    int usb_lun;
    /* Classic's keyboard and search windows. All themes use search_tabs for navigation. */
    widget_t *kb_win, *search_win, *search_tabs, *pl_box;
    const char *number_face; /* the slider page's value's, as slider_number last set it */
    unsigned char slider_kind;
    unsigned np_hash; /* of the album text, position and queue length shown, 0 to refresh */
    unsigned np_seen; /* the track and tags the page's update last drew (np_update_poll), 0 forces
                         the next one */
    unsigned char np_stale; /* a dark tick skipped the update (ringnav_np_tick) */
    int np_left;
    /* Minimal's album marquee: np_off px scrolled of the np_over px the album overflows its label.
     */
    int np_off, np_over;
    unsigned np_marquee;
    unsigned np_remain_timer; /* remain_due */
    unsigned np_fit_timer;    /* np_fit_due */
    /* Classic's source Now Playing (stream_ipod): its slanted art's widget */
    widget_t *stream_art;
    /* Time in Title off (bar_title). */
    int time_title, bar_titled;
    /* Scrub: a centre press at np_press_at waits DOUBLE_CLICK_MS in np_press for a second one;
     * scrub_to is the target second, scrub_moved set once the wheel changed it. */
    unsigned np_press, np_press_at, scrub_timer, scrub_track, settle_timer;
    int scrub, scrub_to, scrub_moved, settle_played;
    /* The lyrics (np_lyrics.c keeps the rest), of the song lyric_song, their rows built for
     * lyric_rows_song: lyric_held once the wheel or a drag moved them (2 after a paused seek until
     * Play); lyric_glide while the glide moves them. */
    int lyric_held, lyric_glide;
    unsigned lyric_song, lyric_rows_song;
    /* The Display settings, read from config.ini on first use, and the display page's value labels.
     */
    int settings_read, accent, minimal_accent, home, battery, home_app, home_pin,
        theme,                               /* home_app, home_pin: the rows as last laid out */
        shortcut, rounded, light, light_day, /* light_day: Auto's answer for now (LIGHT=2) */
        keep_lit,                            /* Smart Awake (#57, keep_lit_poll) */
        np_centred,                          /* Now Playing layout and switches (np_options) */
        keytone_hp,                          /* Click With Headphones (ringnav_buzzer) */
        scrub_single,                        /* Single Press Scrub (np_key) */
        theme_booted,                        /* theme_boot ran (ringnav_ui_load) */
        raw_ink,                             /* a final colour's draw: ui_ink leaves it alone */
        geom;             /* the geometry set theme_boot wrote; 0, SET0, until then */
    int own[THEME_KEYS];  /* the themes' own keys' values (theme_keys[], tools/theme.py), read after
                             the payload's */
    int card_page;        /* a card theme's page (card_theme_load): 0 none, 1 dark, 2 light */
    int card_rules;       /* the pages a card theme's rules reach (card_rules_used): 1 << CARD_* */
    widget_t *sel_accent; /* the row on a coloured selection, for Light Mode's ink */
    int sel_raised;       /* this row actually received the hold menu's raised fill */
    int style_depth;      /* nested style hooks (a mutable style's fallback) map nothing */
    widget_t *setting_label[12 + THEME_KEYS]; /* SETTING_OWN + THEME_KEYS */
    unsigned tone_key;  /* the wheel key whose press ringnav_keydown silenced, 0 when none */
    unsigned tick_drop; /* tick_gate: the wheel keys whose press it dropped, bits */
    unsigned tick_at;   /* tick_gate: the last tick it passed (ringnav_sleep's dark turn) */
    int greeted;        /* the first reachable list got its boot repaint */
    /* Queue menu (queue_menu.c keeps the rest): the hold's AWTK press time marks its release; the
     * target row's place in its list, checked by count; qm_forced is a shuffle Play next; the
     * dialog, and the playlist page Add to Playlist opened. */
    unsigned long long qm_press;
    unsigned qs_hold; /* Return's hold closed Quick Settings then, 0 once acted on (quick_poll) */
    unsigned qm_idx, qm_rows, qm_forced, qm_forced_hash;
    widget_t *qm_dialog, *qm_playlist;
    /* Podcasts/Audiobooks: folder_page opens at media_root once media_open is set (else at the
     * card, /mnt/mmc, with a card and no drive; otherwise the storage selector stays); while the
     * page is there, Back at that root leaves it. */
    int media_open;
    char media_root[32];
    /* Go to Folder: once set, folder_page opens at go_folder at g_folder_layer go_layer. */
    int go_layer;
    char go_folder[1024]; /* g_folder_path's size */
    char **art_keys;      /* an artist's albums tab's art keys by row, 0 for a name's own
                             (ringnav_artist_list) */
    unsigned *art_ids;    /* and its rows' album_id, 0 for an album not found */
    unsigned art_n;
    int charge_once;
    unsigned charge_unplugs; /* USB disconnect count when Full Charge Once was chosen */
    int private_session;     /* Skip play counts and scrobbles until switched off or restarted. */
} scratch_t;

typedef struct {
    widget_t *w, *at[MAX_ENTRIES];
    int id[MAX_ENTRIES], n, kind, rows, row, height, ctx;
    int cols; /* a table row's entries: ALBUM_GRID in the album grid, else 1 */
    unsigned scope;
} menu_t;

extern scratch_t st;
extern menu_t g_menu; /* the one row list load() fills */

/* Outside NAVIGATION: stock's trampolines (tools/build.py) and the other payload files'. */
extern void *staged(int (*query)(void *), void *arg, int *count);
extern int games_open(void *ctx, event_t *event);
extern int stock_keyup_trampoline(void *, event_t *), stock_touch_trampoline(void *, event_t *),
    stock_output_trampoline(int), stock_write_config_trampoline(int, const char *, const char *),
    stock_paint_trampoline(widget_t *, canvas_t *),
    stock_dispatch_trampoline(widget_t *, event_t *), stock_keylong_trampoline(void *, event_t *),
    stock_paint_bg_trampoline(widget_t *, canvas_t *), stock_showface_trampoline(widget_t *),
    stock_playing_trampoline(widget_t *, void *), stock_display_trampoline(widget_t *, void *),
    stock_bigcover_trampoline(widget_t *, void *), stock_localmusic_trampoline(widget_t *, void *),
    stock_keydown_trampoline(void *, event_t *), stock_btvol_trampoline(int, int),
    stock_sleep_trampoline(void *), stock_color_trampoline(void *, void *, const char *, unsigned),
    stock_image_trampoline(void *, const char *, void *),
    stock_about_trampoline(widget_t *, void *), stock_folder_trampoline(widget_t *, void *),
    stock_folder_back_trampoline(void *, void *), stock_folder_top_trampoline(void),
    stock_folder_click_trampoline(void *, event_t *), stock_input_trampoline(widget_t *, event_t *),
    stock_buzzer_trampoline(int), stock_localclass_trampoline(int),
    stock_detail_trampoline(int, void *), stock_artist_trampoline(int),
    stock_power_trampoline(widget_t *, void *), stock_systemset_trampoline(widget_t *, void *),
    stock_netservice_trampoline(void *, void *), stock_audioset_trampoline(widget_t *, void *),
    stock_btrows_trampoline(widget_t *, void *), stock_playlist_trampoline(widget_t *),
    stock_stream_trampoline(widget_t *, void *), stock_start_player_trampoline(void),
    stock_standby_trampoline(void), stock_cardmount_trampoline(void),
    stock_mountdev_trampoline(char *), stock_reset_trampoline(widget_t *, void *),
    stock_config_write_trampoline(const char *, const char *, const char *, const char *),
    stock_usbmode_trampoline(void *, void *, void *, void *),
    stock_hscroll_start_trampoline(widget_t *), stock_wifi_page_trampoline(widget_t *, void *),
    stock_stream_row_trampoline(widget_t *, event_t *),
    stock_standby_row_trampoline(widget_t *, event_t *),
    stock_netservice_row_trampoline(widget_t *, event_t *), stock_online_match_trampoline(void *),
    stock_dbquery_trampoline(const char *, const char *, void *, int);
extern int scrobble_ready(int *linkable), scrobble_start(void), scrobble_poll(int *sent),
    scrobble_flag(const char *key), scrobble_value(const char *key);
extern int scrobble_ask(const char **name), scrobble_strip(void), scrobble_missing(void),
    scrobble_auto_set(int on);
int scrobble_auth(const char *key, const char *secret, const char *token, char *json, unsigned cap);
void scrobble_pair(char *key, char *secret);
int lastfm_link(void *ctx, event_t *event);
extern void *coverflow_tracks(widget_t *page);
extern void *coverflow_album(widget_t *page);
extern int coverflow_random_album(int pick);
extern const unsigned char *coverflow_sorts(unsigned *n, int *now);
extern void coverflow_sort_pick(int sort, void *r);
extern const char *sort_text(int sort);
extern int coverflow_goto_album(void *r), coverflow_shows_album(void *r);
extern void up_next(void);

/* navigation.c */
int ramp(widget_t *top, widget_t *surface, unsigned scope, int ctx, int dir, unsigned now,
         int first, int more);
extern const char *const font_faces[];
#define WHEEL_RAMP_MS 100 /* scrub and the pixel fallback: one step for this long, then */
#define WHEEL_MAX_STEP 8  /* one more per this much spin, up to this many */
#define MARQUEE_MS 50
#define MARQUEE_PX 2
extern void coverflow_slant(widget_t *w, canvas_t *canvas, void *blur), coverflow_slant_close(void);
extern void visualizer_paint(widget_t *w, canvas_t *canvas), visualizer_attach(widget_t *win);
extern widget_t *theme_view;
int geom_with(const theme_t *T, int setting, int v, int chosen);
int usb_prompt(void);          /* USB mode over a computer's cable in front */
int untouch(const void *info); /* a timer: touch mode ends, the selection shown again */
/* The Display sub-page the next display_page is to be (DISPLAY_*), 0 for Display itself. */
enum {
    DISPLAY_APPEARANCE = 1,
    DISPLAY_COVERFLOW,
    DISPLAY_CONTROLS,
    DISPLAY_THEMES,
    DISPLAY_SHOW_LIBRARY,
    DISPLAY_SHORTCUT,
    DISPLAY_STARTUP,
    DISPLAY_ACCENT,
    DISPLAY_CENTRE_RETURN,
    DISPLAY_NIGHT,
    DISPLAY_LIGHT,
    DISPLAY_LISTENING,
    DISPLAY_CUSTOM,
    DISPLAY_PINNED,
    DISPLAY_VARIANT,
    DISPLAY_BT_OPTIONS,
    DISPLAY_HOME,
    DISPLAY_STATUS,
    DISPLAY_PLAYING,
    DISPLAY_CHARGING,
    DISPLAY_TAGS,
    DISPLAY_KEYBOARD,
    DISPLAY_KB_LAYOUT
};
extern int library_music, library_first;
int ringnav_row_number(const char *s);
/* Most songs have two zero CUE times. A missing time also means zero. */
static inline int library_number(const char *s) {
    return !s || (*s == '0' && !s[1]) ? 0 : ringnav_row_number(s);
}

extern void coverflow_paint(widget_t *w, canvas_t *canvas);
int drill(widget_t *w);
int into_mark(widget_t *w);
int tile_in(widget_t *b, widget_t *row);
extern int xfade_open(void *ctx, event_t *event), xfade_key(widget_t *top, unsigned key),
    resume_min(void);
extern const char *const ink_state[];
#define COUNT "_ringnav_count"
#define SEL "_ringnav_index"
/* A page_list with one clickable child per row, in order, all the same height.
 * Give the wheel its actual row pitch when the whole list won't fit in menu_t. */
#define PAGE_PITCH "_ringnav_pitch"
static inline widget_t *long_list(widget_t *page, const char *title, int n, int h) {
    widget_t *view = page_list(page, page, 0, title, n, h);
    if (n > MAX_ENTRIES) widget_set_prop_int(view, PAGE_PITCH, page_h(h));
    return view;
}
/* library_query's rewrite of albumsonger: an Artists row's name under Album Artist */
#define ALBUM_ARTIST_OR_ARTIST "ifnull(nullif(albumsonger,''),songer)"
enum { SLIDER_LIGHT, SLIDER_MAX, SLIDER_BALANCE, SLIDER_BOOT }; /* st.slider_kind */
#define ROUND_RIGHT 2
#define ROUND_LEFT 1
#define STYLE_KEY 48
#define CONFIRM_CELL_PX 23
#define CONFIRM_FLAT_PX 21 /* the flat look's: a cell's words and its height */
#define CONFIRM_FLAT_H 36
/* a confirm's form: none, the page, confirm_over's tray */
enum { FORM_NONE, FORM_PAGE, FORM_TRAY };
/* the toast's box, and the flat look's tray: the same in both halves */
#define TOAST_RGBA 0xee2b2b2bu
#define MCL(a) (*(volatile int *)(a))
int clamp_step(int offset, int maximum, int delta);
unsigned put_num(unsigned *s, unsigned v);
void paint_panel(widget_t *w, canvas_t *canvas, const rect_t *r, const char *shadow, int flat);
#define PANEL_PAD 8
#define PANEL_DROP 2
unsigned stops_row(const stops_t *s, int j, int h) __attribute__((pure));
/* samplerate.c: Show Sample Rate's setting (pod_value); the tick's read of the rate, 1 when the
 * bar's text changed; bar_sync's px the right-hand group's ink reaches from the battery's right
 * edge; the bar's paint, which draws the text the tick read */
extern int sr_setting;
int bar_rate_stale(void);
void bar_rate_room(int used);
int bar_clock_end(int split);
void bar_rate_paint(widget_t *bar, canvas_t *canvas);
void clock_text(widget_t *label, int negative, int t);
widget_t *list_row(widget_t *view, const char *icon, int (*click)(void *, event_t *), void *ctx);
void pick_row(widget_t *view, int on, const char *name, int (*fn)(void *, event_t *), int ctx);
int language_offered(void); /* language.c */
int language_zh(void);      /* language.c: the language pack in use is Chinese */
int language_ja(void);      /* language.c: the language pack in use is Japanese */
const char *keyboard_name(void);
int keyboard_count(void);
int keyboard_available(int i);
int keyboard_fonts(void *ctx, event_t *event);
const char *keyboard_label(int i);
void keyboard_rows(widget_t *view, int (*pick)(void *, event_t *));
/* language.c: the Language page's rows and pick, shared with Setup's Language screen */
int language_rows(widget_t *view, void (*row)(widget_t *, int, const char *, int));
int language_pick(int i, int ask);
widget_t *list_row_core(widget_t *view, const char *icon, int (*click)(void *, event_t *),
                        void *ctx, int w, int into);
void prop(widget_t *w, const char *name, int value);
void fx_cancel(void);
void bar_rect(canvas_t *canvas, unsigned color, int x, int y, int w, int h);
void dark_bar_rows(canvas_t *canvas, int y, int h);
void inset_top(canvas_t *canvas, const rect_t *r, int R, unsigned a);
void lit_rows(canvas_t *canvas, const rect_t *c, int ends);
int painting_in(widget_t *row);
void paint_round_rows(canvas_t *canvas, const rect_t *r, const stops_t *s, int R);
void round_fill(canvas_t *canvas, const rect_t *r, unsigned rgb, int R);
/* The corner's row r's row i falls in, -1 between the corners. */
static inline int corner_row(const rect_t *r, int R, int i) {
    return i < R ? i : i >= r->h - R ? r->h - 1 - i : -1;
}
const unsigned char *cover_of(int R);
int round_inset(int R, int i, int h);
void round_ring(canvas_t *canvas, const rect_t *r, int R, unsigned c);
void round_row(canvas_t *canvas, const rect_t *r, int R, int i, unsigned c);
void row_below(canvas_t *canvas, const rect_t *r, int R, unsigned c);
const char *style_key(char *key, const char *state, const char *name);
unsigned wide_len(const unsigned *s);
widget_t *window_of(widget_t *w);
extern const stops_t confirm_dark, confirm_tray, confirm_well;
int search_key(unsigned key);
int geom(int group);
int load_rows(menu_t *m, widget_t *w);
void reveal(menu_t *m, int id, int immediate);
void wheel_offset(menu_t *m, int top);
int sel_height(menu_t *m);
int usable(void);
int all_songs(void *music);
void text_inks(widget_t *w);
int songs_unsorted(void *music);
void drop_input(void);
int pointer_down(void);
unsigned np_track(void);
int seek_position(int to); /* to, the track's seconds: the playing song there, a paused one kept */
void view_still(widget_t *w);
int named_in(const char *names, const char *name);
int bright_tone(unsigned tone);
unsigned sel_text(const scheme_t *S);
int ringnav(void *ctx, event_t *event); /* the wheel's and buttons' release */
int ringnav_dispatch(widget_t *target, event_t *event);
int compact_now_playing(void);
/* A swipe between the date and time pages moves the field to that page's first. */
static inline int field_on_page(int f, int time) { return time != (f >= 3) ? (time ? 3 : 0) : f; }
/* Audited top windows (contexts.inc): each its content-identity class and its flags. */
enum { CTX_DYNAMIC, CTX_FIXED, CTX_FOLDER, CTX_LOCAL };
typedef struct {
    const char *name;
    unsigned char kind, flags;
} context_t;
extern const context_t contexts[];
int context_id(const char *name);
int allowed_top(widget_t *top);
void marq_select(widget_t *row, int id); /* marquee.c */
widget_t *surface(widget_t *target, widget_t **other);
widget_t *surface_under(widget_t *top, widget_t *target, widget_t **other, int wheel);
unsigned local_hash(unsigned h);
int load(menu_t *m, widget_t *w, int recall);
int moving(menu_t *m);
int reconcile(menu_t *m, int settle);
widget_t *more_image(widget_t *w);
#define BAR_ROWS geom_val(V_BAR)
/* Classic's dialogs: the toast, small dialogs' cleared dim, a game's panel, the hold menu; and the
 * prompts, where flat_dialogs doesn't take them */
static inline int classic_dialogs(void) {
    return theme()->painter[PAINT_CONFIRM] & CONFIRM_CLASSIC_LIGHT;
}
/* play_all.c */
widget_t *play_all_step(widget_t *top, int id, int delta);
widget_t *play_all_target(widget_t *top, widget_t *list);
int play_all_select(widget_t *top, widget_t *list, widget_t *button, int stop);
widget_t *play_all_paint(widget_t *top, widget_t *view);
/* dialogs.c */
void dialog_prepare(widget_t *w, canvas_t *canvas);
int confirm_background(widget_t *w, canvas_t *canvas);
int confirm_form(widget_t *win);
void paint_tick(canvas_t *canvas, int x, int y);
void pale_lit(canvas_t *canvas, const rect_t *c, int more);
void confirm_labels(widget_t *w, canvas_t *canvas);
void hold_paint(widget_t *w, canvas_t *canvas, int over);
/* The flat look's prompts: the confirm control's painters alone */
static inline int flat_dialogs(void) { return !!(theme()->painter[PAINT_CONFIRM] & CONFIRM_FLAT); }
char *play_key(void);
unsigned rec_hash(void *r);
unsigned queue_hash(void *q);
extern const unsigned char qm_by[3];
int class_query(unsigned cls, void *r);
/* The album and group tables, also used to choose a row's hold menu. */
static inline int album_list_class(unsigned cls) {
    return cls == CLASS_ALBUMS || (cls >= CLASS_ARTIST_ALBUMS && cls <= 0xff03);
}
static inline int group_list_class(unsigned cls) { return cls >= 0xf004 && cls <= 0xf006; }
/* tag_split.c: Split Artists and Split Genres (Tags & Sorting; the switches and the test are in
 * peq.h). The Artists or Genres list, split in place; a query's SQL with its like terms widened
 * (0: unchanged). */
int tag_split_list(int cls, void *list);
void tag_split_rows(void *list, unsigned field, const char *name, int artists);
char *tag_split_sql(const char *sql);
widget_t *np_more(void);
/* chapters_page.c */
int chapter_file(void *r);
void chapters_open(void *r);
int page_closed(void *ctx, event_t *event);

/* headset.c */
void headset_pair_window(widget_t *win);

/* output_volume.c: the UI loop's polls */
void volume_save_poll(void), bt_volume_poll(void);

/* ui_loop.c */
extern int tone_dark;

/* input_gates.c */
void stale_heal(void);
void dim_poll(void);
int rim_centre(unsigned key);
void vol_step(unsigned key);

/* np_lyrics.c */
void lyric_init(void);
void lyric_poll(void);
void np_full(int on);
int np_lyrics(unsigned key);
int np_lyric_touch(void *ctx, event_t *event);

/* quick_settings.c */
int quick_hold(widget_t *wm, widget_t *top);
int quick_dispatch(widget_t *target, event_t *event);
void quick_fill(widget_t *w);
void quick_page(widget_t *win, canvas_t *canvas);
void quick_scrub(widget_t *w, canvas_t *canvas);
extern const rect_t qs_bar_card;
void quick_vol_flat(widget_t *w, canvas_t *canvas, int dy, int level, int max);
void quick_poll(void);
extern const unsigned qs_card[2], qs_rest[2];
void quick_pull(void);
int quick_volume(void);
const char *quick_wheel_toggle(widget_t *top);

/* glass.c */
void glass_button(canvas_t *canvas, const rect_t *box, int radius, unsigned rgb, int state,
                  int pressure);
void glass_tile(canvas_t *canvas, const rect_t *box, unsigned rgb, int state, int pressure);
void glass_np_button(canvas_t *canvas, const rect_t *box, unsigned rgb, int state, int pressure);
int glass_state(widget_t *w, int active); /* -1 disabled, 0 resting, 1 active */
void glass_hit(widget_t *win, widget_t *hit);
int glass_down(widget_t *w);
void glass_mute(canvas_t *canvas, const rect_t *r, int radius);
void glass_selection(widget_t *list, canvas_t *canvas, rect_t *box, int radius, int pressed);
void glass_chevron(canvas_t *canvas, int x, int y, int selected, unsigned custom);
void glass_panel(widget_t *win, canvas_t *canvas, const rect_t *r, int radius);
void glass_frame(canvas_t *canvas, const rect_t *r, int over, int blurred);
int glass_pressure(widget_t *w, canvas_t *canvas, const rect_t *r, int down);
int glass_contact(widget_t *w);
int glass_touch(widget_t *w, canvas_t *canvas, const rect_t *r, int radius, int down);
void glass_track(canvas_t *canvas, const rect_t *r, int part, unsigned on);
void glass_thumb(canvas_t *canvas, const rect_t *track, int part, unsigned on);
int glass_switch(void *bitmap, unsigned char *data, const unsigned char *o, int on,
                 const unsigned *tint);
void glass_progress(widget_t *w, canvas_t *canvas, int part);
unsigned glass_tick(widget_t *top, unsigned now);

/* At a Glance's Style. LOCKSLIDER 2 has always hidden the slider. */
enum { GLANCE_FLAT, GLANCE_CLASSIC, GLANCE_NO_SLIDER, GLANCE_GLASS };

/* lock_glass.c */
int lock_glass(void **kept, canvas_t *canvas, int w, int h, int again, int soft, int pale);
void lock_glass_knob(canvas_t *canvas, int x, int y, int w, int h);
void lock_shade(canvas_t *canvas, int *cached, int pale, int h);

/* flat.c */
/* final, [0] dark, [1] light; flat_ink, and flat_quiet (theme.h), are flat_ink0 and flat_quiet0 as
 * card_theme_load leaves them (a card theme's text and muted) */
extern const unsigned flat_rest[2], flat_ink0[2], flat_quiet0[2];
extern unsigned flat_ink[2];
unsigned flat_on(void);
unsigned flat_over(unsigned on);
const char *flat_face(void);
enum { BAR_PLAIN, BAR_SUNS, BAR_SPEAKERS }; /* flat_bar's marks */
void flat_bar_on(widget_t *w, canvas_t *canvas, const rect_t *r, int part, unsigned rest, int marks,
                 unsigned on, int custom_rest);
void flat_bar(widget_t *w, canvas_t *canvas, const rect_t *r, int part, unsigned rest, int marks);
void flat_box(canvas_t *canvas, rect_t *r, unsigned rgba, unsigned radius);
void raised_button(canvas_t *canvas, const rect_t *r, unsigned rgb, int radius);
int raised_hold(widget_t *view);
void popup_capture(widget_t *w, canvas_t *canvas, const rect_t *r);
int popup_blur(widget_t *w, canvas_t *canvas, const rect_t *r, int radius);
void page_label(widget_t *w, int x, int y, int ww, int h, int px, const char *face, unsigned rgb);
void confirm_track_flat(widget_t *w, canvas_t *canvas, int form);
void confirm_lit(canvas_t *canvas, const rect_t *c);
void confirm_labels_flat(widget_t *w, canvas_t *canvas, int form);

/* np_marks.c */
void np_marks_page(widget_t *win);
void np_marks_slide(widget_t *win);
int np_mark_slides(widget_t *m);
void np_marks(widget_t *w, canvas_t *canvas);

/* np_centred.c */
unsigned np_ground(void);
void ground_fill(canvas_t *canvas, unsigned g, unsigned a);
void np_centred_cover(void);
void np_blur_clear(void);

void np_centred_paint(widget_t *w, canvas_t *canvas);
void np_centred_open(widget_t *win);

int to_page(void *ctx, event_t *event); /* settings.c: a row that opens the page ctx names */
int hold_taken(const void *key); /* navigation.c: a Play/Pause hold taken: latch and swallow */
/* queue_menu.c */
const char *after_colon(const char *s); /* a "Title: value" text's value, or all of it */
int qm_hold(void);
void *qm_record(void);
void *qm_collect(void *r);
void *qm_songs(void), qm_songs_free(void); /* queue_menu.c: Add to Playlist's own songs */
unsigned qm_album_id(void *r), qm_artist_id(void *r);
void artist_page(unsigned cls, void *r);
void qm_insert(void *queue, void *add, int next); /* Play Next (next) or Add to Queue's insert */

/* clock.c */
long clock_back(long long wall);
int clock_due(const void *info);
void clock_show(void);
extern const char time_months[12][4]; /* clock.c: the English month names */
int time_click(widget_t *target, event_t *event);
int time_form(widget_t *top);
void time_open(widget_t *win);
void time_paint(widget_t *w, canvas_t *canvas);
void time_wheel(widget_t *top, int f, int dir);

void coverflow_tail(void); /* coverflow.c: the covers follow the queue's album */

/* np_bar.c */
int np_beside(void);
int remain_due(const void *info);
int np_fit_due(const void *info);
int np_sync(widget_t *top);
int bar_left_end(widget_t *bar);
void bar_title(widget_t *bar, widget_t *top);
/* home.c */
int home_hold_row(widget_t *row);
int home_menu(widget_t *top); /* Home's page in front (navigation.c) */
int coverflow_home_main(void);
void coverflow_home_art(widget_t *top);
int coverflow_home_apps(int target);
int coverflow_home_settings(widget_t *win);
int coverflow_home_owns(widget_t *w);
const char *coverflow_home_title(void); /* Home's title (coverflow_home.c) */
void slider_fill(widget_t *slider, unsigned color);
void slider_clear(widget_t *slider);
void slider_knobless(widget_t *slider);
void np_theme(void);
void np_centred_inks(void);
void paint_scrubber(widget_t *w, canvas_t *canvas);
/* One row of final colour, its alpha the row's. Inline: the round boxes' edges call it a pixel at a
 * time, and an exported call passes w on the stack. */
static inline void scrub_row(canvas_t *canvas, unsigned c, int x, int y, int w) {
    stock_canvas_set_fill_color(canvas, (RGBA(c & 0xffffffu) & 0xffffffu) | (c & 0xff000000u));
    canvas_fill_rect(canvas, x, y, w, 1);
}
void np_fill(int scrub);

/* theme_engine.c */
#define ACCENT_N SETTING_N_ACCENT /* the ACCENTS rows: theme_engine.c's accents[] has as many */
#define CLASSIC_NP_KEY "CLASSIC_NP"
enum {
    SETTING_ACCENT,
    SETTING_HOME,
    SETTING_BATTERY,
    SETTING_THEME,
    SETTING_SHORTCUT,
    SETTING_ROUNDED,
    SETTING_LIGHT,
    SETTING_KEEPLIT,
    SETTING_NPCENTRED,
    SETTING_KEYTONEHP,
    SETTING_SCRUBSINGLE,
    SETTING_TIMETITLE,
    SETTING_OWN
};
#define INK_LABEL 1
#define INK_EDIT 15
#define INK_TAB 10
#define INK_BUTTON 5 /* normal to focused: a button's, and a label stock keeps disabled */
enum { PODCASTS = 1, AUDIOBOOKS };
enum { TIME_OFF, TIME_ON, TIME_HOME };
enum { TONE_LIGHT = 2, TONE_RED = 3 }; /* columns of ACCENTS */
int show_q2pod(void);
int eq_hidden(void);
int geom_val(int v) __attribute__((pure));
extern const char *const MEDIA[];
unsigned flip_if(int on, unsigned c) __attribute__((pure));
int accent(void);
int accent_choice(int v);
unsigned accent_input(const theme_t *T);
unsigned custom_fill(unsigned rgb, unsigned *ink);
void custom_cache(const theme_t *T, unsigned rgb);
const stops_t *progress_band(void);
unsigned custom_mark(unsigned rgb, int light, int progress);
void theme_fallback(void);
unsigned accent_map(unsigned c, int preset, int tone);
const int *clock_now(int *buf);
unsigned flip(unsigned c) __attribute__((pure));
unsigned flip_rgb(unsigned c) __attribute__((pure));
/* Whether the flip is on: the light half, or a card theme's page in either. Inline: ui_ink asks
 * for every colour drawn. */
static inline __attribute__((always_inline)) int ipod_paper(void) {
    return st.card_page || ipod_light();
}
unsigned flip_v(unsigned v, unsigned paper, unsigned ink);
int ipod_home(void);
const char *ipod_home_shortcut(void);
void light_apply(const int *tm);
int light_day(const int *tm);
int neutral(unsigned c);
#define NP_LEFT_PAD 20 /* Left's controls move down this far without a status bar. */
int np_saved(void);
int np_options(void);
int np_layout(void);
const char *np_page(void);
const char *option_key(const theme_t *T, int setting);
const option_t *option_of(const theme_t *T, int setting);
int *option_slot(const theme_t *T, int setting);
unsigned red_map(unsigned c, unsigned tone, unsigned glyph, int light);
int setting(int i);
int shortcut(void);
const char *shortcut_app(void);
const char *pinned_app(void);
int pinned_set(int target, const char *id);
extern const char *const shortcut_names[];
int shortcut_set(int v, const char *id);
int shortcut_open(int s, const char *id, void *ctx, event_t *event);
int shortcut_app_there(const char *id);
unsigned tone_of(const unsigned *a, int tone);
extern const char *const accent_names[];
extern const char *const setting_keys[];
extern const int setting_counts[];
extern int *const setting_values[];
/* theme_memory.c */
typedef struct {
    int value[SETTING_OWN + THEME_KEYS]; /* -1 for options outside the saved layout */
    unsigned rgb;
    int palette;
} theme_look;
void theme_remember(void);
void theme_blur_load(const char *id, const char *text);
int theme_recall(const theme_t *T, const char *id, theme_look *look);

/* card_theme.c */
#define CT_ACCENTS 16 /* a theme's own accents at most */
#define CT_DST "/mnt/data/q2pod-theme"
#define CT_PICK CT_DST ".pick"  /* the picked installed theme's copy (theme_pick.c) */
#define CT_PAIR CT_PICK ".pair" /* the other palette and its pictures */
#define CT_TRY CT_DST ".try"    /* the starts that never got CT_TRY_MS into the copy, one digit */
#define CT_MAX 16384            /* theme.txt, including any merged palette and variant */
/* The pick's copies of its theme's fonts and pictures, CT_FILE_MAX bytes at most (CT_SMALL_MAX for
 * motion.png, select2.png and marks.png): each there only while that theme has the file, and
 * the pick's only while CT_PICK is there (theme_pick.c) */
#define CT_REGULAR CT_PICK ".regular.ttf"
#define CT_BOLD CT_PICK ".bold.ttf"
#define CT_BAR CT_PICK ".bar.png"
#define CT_SELECT CT_PICK ".select.png"
#define CT_PLAYING CT_PICK ".playing.png"
#define CT_BACKDROP CT_PICK ".backdrop.png"
#define CT_OVERLAY CT_PICK ".overlay.png"
#define CT_MASK CT_PICK ".mask.png"
#define CT_MOTION CT_PICK ".motion.png"
#define CT_SELECT2 CT_PICK ".select2.png"
#define CT_MARKS CT_PICK ".marks.png"
#define CT_FILE_MAX 131072
#define CT_SMALL_MAX 65536
#define CT_NAME 28 /* a name line's words: 24 characters, 27 bytes, and the NUL */
void card_theme_load(void);
unsigned card_colour(const char *q, const char *verb);
int card_theme_pair(const char *text, char *id);
int card_theme_palette(const char *text, int half);
int card_theme_modes(const char *dark, const char *light);
int theme_bundle(const char *text, const char *id);
int theme_boot_id(char *id, const char *text);
int theme_picked_bundle(const char *id);
unsigned card_theme_lit(unsigned c);
void card_theme_light(void);
const scheme_t *card_theme_row(const scheme_t *s);
int card_theme_playing(int saved);
int card_playing_layout(void);
int card_theme_keep_icons(void);
int card_theme_slide_icons(void);
int card_theme_bar_locked(void);
int card_theme_state_op(int base);
int card_theme_blur_dim(void); /* top row's tint in percent, -1 for the default */
int card_theme_sets(int i);
void card_theme_ran(void);
void card_theme_poll(void);
void card_theme_sync(void);
int card_theme_head(char *text, unsigned n, char *name);
int card_theme_on(void);
const char *card_theme_name(void);
enum { CAPS_BAR = 1, CAPS_HOME = 2 }; /* a card theme's caps lines: the bar's title, Home's rows */
int card_theme_caps(unsigned *to, unsigned room, const unsigned *s, int what);
const stops_t *card_theme_sep(const stops_t *own);
#define STOCK_XX (sizeof LIST_INTO_WHITE - sizeof "list_into.png") /* its folder's length */
int card_theme_stock_switch(void);
int card_theme_no_arrows(void);
int card_theme_album_px(void);
#define ALBUM_HEADER_H 94
int card_theme_album_header(void);
int one_album(void);
int album_header(widget_t *win, widget_t *action);
void album_number(widget_t *button, void *r, unsigned i);
int ringnav_art_header(char *buf, unsigned size, const char *fmt, const char *album);
int inset_album_px(widget_t *image);
int card_theme_knob(const scheme_t *S, const char *name, unsigned tint[2]);
int card_theme_muted(unsigned *color);
unsigned card_theme_quiet(void);
int card_theme_icons_mono(int def);
unsigned card_theme_icon_tint(void);
void card_theme_disc(void *bitmap, unsigned char *px, const unsigned char *o, int icon,
                     unsigned chevron, int fill);
/* Stock's grey discs have white lines. Keep the disc and use the grey above it as the line's
 * coverage, so its soft edge blends from the original grey to the stated tint. */
static inline unsigned disc_tint(int grey, int base, unsigned tint) {
    return grey <= base ? (unsigned)grey * 0x010101
                        : mix((unsigned)base * 0x010101, tint, grey - base, 255 - base);
}
/* A built-in or app icon pixel, red low. Quick Settings' grey discs are #444444.
 * Other icons scale the tint by brightness in each channel. */
static inline __attribute__((always_inline)) unsigned mono_icon(unsigned r, unsigned g, unsigned b,
                                                                unsigned tint, int control) {
    unsigned grey = r == g && g == b ? r : (r * 299 + g * 587 + b * 114) / 1000;
    if (!tint) return grey * 0x010101;
    if (control && r == g && g == b) return RGBA(disc_tint((int)grey, 0x44, tint));
    return (grey * (tint >> 16 & 255) / 255) | (grey * (tint >> 8 & 255) / 255) << 8 |
           (grey * (tint & 255) / 255) << 16;
}
unsigned card_theme_home_mark_color(void);
/* A card theme's own accents, which Appearance's Accent picks among (accent_pick.c) */
int card_theme_accents(void);
int card_theme_accent(void);
const char *card_theme_accent_name(int i);
unsigned card_theme_accent_rgb(int i);
int card_theme_accent_pick(int i);
void card_theme_accent_restore(int value);
/* A card theme's corners line: the selected row's radius and insets under Rounded Corners */
int card_theme_corners(const char *s, unsigned char v[3]);
int card_theme_round(int *x, int *y);
enum { QS_COL_BG, QS_COL_TILE, QS_COL_TILE_ON, QS_COL_TEXT, QS_COL_ACCENT, QS_COL_N };
int quick_style(void);
unsigned panel_color(int role, unsigned fallback);
static inline int qs_own(void) { return quick_style() != PAGES_STOCK; }
static inline int qs_flat(void) { return !!(quick_style() & PAGES_FLAT); }
/* theme_pick.c: Appearance → Theme's installed themes and the Studio file, after the built-ins
 * (settings.c ringnav_display), the pick's copies gone, and IPOD THEME_ID read */
void theme_pick_rows(widget_t *view);
const char *theme_variant_name(void);
void theme_variant_rows(widget_t *view);
void theme_unpick(void);
int theme_id(char *id);
int restart_confirm(int setting, int value); /* settings.c */
/* settings.c: restart_confirm's writes, no reboot. Palette index, -1 for none, -2 on failure. */
int restart_into(int setting, int value, const char *id);
/* card_rules.c (card_rules_apply: peq.h) */
int card_words(char *to, const char *s, unsigned n);
int card_whole(const char *w, unsigned n, int *v);
void card_rule_line(const char *q);
void card_rules_clear(void);
int card_rules_used(void);
int card_dots_moved(void);
int card_dots_hidden(void);
int card_volume_px(void);
int card_volume_beside(void);
unsigned card_volume_ink(void);
void card_rules_lyrics(void);
int card_rule_px(widget_t *w, int def);
void card_rules_grow(widget_t *row, int add);
int card_rules_art_hidden(void);
int card_rules_bar_moved(void);
int card_bar_limit(widget_t *w);
int card_rules_vol(rect_t *bar, int dy);
/* theme_fonts.c: a picked theme's regular.ttf and bold.ttf, and the face script.c's glyph hook
 * draws a character in; face_file: script.c */
void theme_fonts(int on);
font_t *picked_face(const font_t *asked, unsigned chr);
font_t *face_file(const char *path, const char *name, unsigned max);
/* theme_pictures.c: a picked theme's pictures */
int theme_pictures_words(const char *const *w, const unsigned *n, unsigned k);
void theme_pictures_clear(void);
int theme_pictures_slides(int x, int y);
int theme_pictures_shift(canvas_t *canvas);
void theme_pictures_on(int on);
void theme_pictures_pair(int other);
void theme_pictures_bar(widget_t *bar, canvas_t *canvas);
int theme_pictures_has_select(widget_t *w);
int theme_pictures_select(widget_t *w, canvas_t *canvas, const rect_t *r);
void theme_pictures_paint(widget_t *w, canvas_t *canvas);
int theme_pictures_has_marks(void);
unsigned *theme_pictures_marks(void);
void theme_cover_clear(void);
int theme_cover_square(void);
void theme_cover_overlay(widget_t *w, canvas_t *canvas);
void theme_pictures_poll(void);
void theme_pictures_volume(widget_t *top, canvas_t *canvas, const rect_t *area);
int theme_pictures_ground(void);
/* theme_motion.c: a picked theme's motion lines; theme_fade_at a fade's start, 0 none */
extern unsigned theme_fade_at;
int theme_motion_arm(unsigned ms);
int theme_motion_words(const char *const *w, const unsigned *n, unsigned k);
void theme_motion_clear(void);
void theme_motion_pictures(unsigned *motion, unsigned *playing, int select2);
void theme_motion_paint(widget_t *w, canvas_t *canvas, int page, int shift);
void theme_motion_row(widget_t *w, canvas_t *canvas, const rect_t *r);
int theme_motion_ink(unsigned *c, unsigned ink);
int theme_motion_off(void);

static inline const unsigned *tones_of(int v) {
    const theme_t *T = theme();
    return (v == CUSTOM_ACCENT ? scheme() : card_theme_row(&T->schemes[v]))->tones;
}
static inline const unsigned *tones(void) { return tones_of(accent()); }

/* scrobble_ui.c */
void scrobble_listened(void);
void scrobble_auto(void);
int upload_scrobbles(void *ctx, event_t *event);

/* volume.c */
void vol_paint(widget_t *top, canvas_t *canvas);
void vol_mark(canvas_t *canvas, unsigned color, int x, int y);
void limit_mark(canvas_t *canvas, unsigned color, int x, int w, int y, int max);

/* netservice.c: System → Network Services card app rows */
int ringnav_netservice(void *win, void *ctx);

/* addon_bar.c: a card app's status bar icon, shown while room (bar_sync) */
void bar_addon_sync(int room);

/* bt_volume.c: Bluetooth's level for each device; the key a save goes under ("" the shared
 * one), the connected device taken as the one that plays, and the look for another */
const char *bt_volume_key(void);
void bt_volume_device(void);
void bt_device_poll(void);

/* smart_wifi.c */
void smart_wake(void); /* Smart Wi-Fi's radio back now, if it had it off */
int smart_config(const char *section, const char *key);
void smart_poll(void);
/* the automatic scrobble upload's smart_wifi_wait, and its try over */
int smart_wifi_auto(void);
void smart_wifi_release(void);

/* Library sorting ignores a leading "The ", "A " or "An " (Apple's rule) when a name follows it:
 * the length to skip, else 0. */
static inline __attribute__((always_inline)) unsigned article(const char *s) {
    unsigned n;
    if ((s[0] | 32) == 'a')
        n = (s[1] | 32) == 'n' ? 2 : 1;
    else if ((s[0] | 32) == 't' && (s[1] | 32) == 'h' && (s[2] | 32) == 'e')
        n = 3;
    else
        return 0;
    return s[n] == ' ' && (unsigned char)s[n + 1] > ' ' ? n + 1 : 0;
}

/* albumskip.c: Album Skip (Playback → Resume & Skip). browsed: ringnav_album_detail's row of
 * list (cls its class) and Cover Flow's (0xff10); loaded: ringnav_load's queue and type, after
 * stock's load; next: playback.c's natural list end, 1 when the next album's tracks replace the
 * queue and the caller starts them */
void albumskip_browsed(int cls, void *list, void *r), albumskip_loaded(void *q, int type);
int albumskip_next(void);

/* battery.c */
void battery_tick(int level, int cable);
unsigned battery_log(char *out, unsigned size);
int battery_history(void *ctx, event_t *event);
void battery_paint(widget_t *w, canvas_t *canvas);

/* centre_return.c */
int centre_return_target(void);
void centre_return_open(widget_t *top, int target);
int centre_return_rows(widget_t *view, int (*press)(void *, event_t *), const char **app);
int centre_return_set(int target, const char *id);

/* sound_panel.c */
void sound_panel_open(widget_t *top);
int sound_panel_close(widget_t *wm);
int sound_panel_key(widget_t *top, unsigned key);
int sound_panel_page(widget_t *top);
int sound_panel_hold(void);
void sound_panel_poll(void);
void sound_panel_changed(void);
void sound_panel_paint(widget_t *w, canvas_t *canvas);

/* shortcut_pick.c: Shortcut, Pinned App and Centre + Return, their labels in settings.c */
void shortcut_rows(widget_t *view, int sub);
void pinned_text(void);
void setting_text(int i);

/* accent_pick.c */
void accent_rows(widget_t *view);
extern widget_t *accent_editor;
void accent_edit(widget_t *win, widget_t *view);
void accent_turn(widget_t *win, int dir);
void accent_preview(canvas_t *canvas);
void custom_selection(canvas_t *canvas, const scheme_t *s, rect_t *r, int radius, int pressed);
void accent_paint(widget_t *row, canvas_t *canvas);

/* startup_pick.c: Appearance's Startup Screen picker (settings.c ringnav_display) */
void startup_rows(widget_t *view);
int startup_offered(void);    /* a picture or clip on the card */
void startup_card_away(void); /* navigation.c ringnav_usbmode ends its job */

/* system.c */
unsigned jpeg_size(const unsigned char *b, unsigned n); /* a JPEG stock display_logo can draw */
typedef struct {
    void *f;
    unsigned at, end;
    int strict; /* refuse a NUL line instead of dropping it */
    char buf[256], line[256];
} config_reader;

extern int config_mutex[6];
int config_line(config_reader *r);
void sync_directory(const char *path);
void power_poll(void);
int told_once(const char *src, const char *seen, const char *tmp);
int shutdown_asked(void);
extern const char *const shutdown_names[SHUTDOWN_TIMES];

/* settings_backup.c: Backup & Reset's card backup */
int settings_transfer(void *ctx, event_t *event);
int saved_rgb(const theme_t *T);
int save_accent(const theme_t *T, int value, unsigned rgb);

/* setup.c: the first-run Setup over Home (docs/internals.md#setup), polled from power_poll */
void setup_poll(void);
int setup_again(void *ctx, event_t *event);
/* Save Setup's next screen before a language or theme restart. */
int setup_restart(int language);
void setup_tips(void); /* settings.c's System settings row: the Tips screen alone */

/* side_seek.c: a dark hold of Previous or Next (ple_key's phases) */
int side_seek(unsigned key, int phase);

/* window_split.c: a theme's anim="split", given to stock's window animator factory (motion_hint) */
void window_split_register(void);

/* usb_charge.c: wrappers for charging, configuration loading and USB gadget dispatch. */
int ringnav_usb_charge(int on), usb_charge_held(void), usb_charge_wanted(void);
unsigned usb_unplugs(void);
void usb_charge_row(widget_t *win, widget_t *view); /* Battery & Charging's USB DAC Charging */
void sleep_row(widget_t *win); /* sleep_row.c: Power's Sleep Timer row, its time left */
void row_label(widget_t *label, const char *text); /* settings.c: a settings row's "Title: value" */
int ringnav_usb_config(void), ringnav_usb_detect(void), ringnav_usb_status(void);
int stock_usb_config_trampoline(void), stock_usb_detect_trampoline(void);
int stock_usb_status_trampoline(void);
void btmeta_key(char *key), btmeta_row(widget_t *view, const char *key); /* Hide Track Info */

/* album_sort.c: Library -> Albums' order (SORT_*), the hold menu's orders and a pick of one, and an
 * Albums list put in it */
int added_albums_open(void *ctx, event_t *event);
extern int albums_by_date; /* Recently Added has the Albums page */
int album_order(void), album_order_state(void);
const unsigned char *album_orders(unsigned *n, int *now);
void album_order_pick(int sort, void *r), album_sort(void *list, int n);
extern int coverflow_sort(void *list, int sort); /* coverflow_albums.c */
void *coverflow_artist_albums(void *all, void *songs);

/* hires.c */
extern int hires_active;
int hires_view(void), hires_open(void *ctx, event_t *event);
void hires_bind(widget_t *row), hires_pick(int view);

/* library_lists.c */
int count_row(void *ctx, int n, char **v, char **c); /* a one-number row into *ctx */
int album_view_toggle(void);
/* Albums or Genres kept for a load of cls (its size, else 0), at the generation it was read from.
 */
int albums_again(int cls);
void albums_made(int cls, int whole, unsigned gen);
int era_menu(void *ctx, event_t *event);
int era_sql(const char *sql, int (*row)(void *, int, char **, char **), void *ctx);
int long_songs(void *ctx, event_t *event);
void *songs_by_path(const char *const *paths, unsigned n);
int path_query(void *sql);
/* library_scan.c: Update Library's walk, a song's answer and its row's UPDATE (tags.c
 * tags_refresh); the page's Full scan row */
void scan_untagged(void);
int scan_known(void *row), scan_write(const char *sql), tags_refresh(void *row, unsigned id),
    ringnav_updatemusic(void *win, void *ctx);
extern int stock_updatemusic_trampoline(void *, void *);
/* durations.c: UI-thread API (duration_seconds and duration_text in peq.h); the worker alone
 * probes files, the UI publishes after join. */
int durations_start(void *songs), durations_busy(int *done, int *total);
void durations_cancel(void), durations_poll(void), durations_shutdown(int bounded);
int duration_stat(const char *path, unsigned *stamp); /* size, mtime, its ns; any thread's */
/* FNV-1a 64's start */
#define FNV64_SEED 0xcbf29ce484222325ull
void mp_counted(void *r, unsigned key, unsigned evicted);
int most_played(void *ctx, event_t *event);
int shuffle_menu(void *ctx, event_t *event);
int shuffle_play(void *all);
int tidal_downloads(void *ctx, event_t *event);
void tidal_refresh(void);

/* list_position.c */
void song_remember(menu_t *m, position_t *p);
int song_restore(menu_t *m, position_t *p);
int song_find(void *list, unsigned key, int first, int end);
void new_above(widget_t *w, int count, int y);
void paint_new_above(widget_t *w, canvas_t *canvas);

/* tags.c */
int scan_quote(char *sql, unsigned cap, unsigned *n, const char *s);

/* folder_delete.c */
unsigned sh_quoted(char *cmd, unsigned n, const char *fmt, const char *path);

/* ratings.c */
enum { RATE_SONGS, RATE_ALBUMS, RATE_ARTISTS }; /* the tables rate_keep and rate_kept take */
const char *hearts_text(char *s, int n);
int rate_keep(int k, unsigned key, int n);
int rate_key(widget_t *top, unsigned key);
int rate_open(void);
int rate_saved(int k);
void rate_album_favs(void *album, int on);
int fav_told(void *r, int on); /* ratings: a My Fav change told to the song's card app */
int rate_show(widget_t *win, int pick, int k, unsigned key);
void rate_bind(widget_t *win); /* ratings: Now Playing's heart */
int rated_albums(void *ctx, event_t *event), rated_artists(void *ctx, event_t *event);
int rt_closed(void *ctx, event_t *event);
int ratings_menu(void *ctx, event_t *event), rated_hold(widget_t *top);
void ratings_copy_due(void);
void ratings_copy_poll(void);
int rt_play(void *ctx, event_t *event);
void rate_fill_paint(widget_t *w, canvas_t *canvas);
void rate_fill_mark(widget_t *m, canvas_t *canvas, int shift);

/* classic_pages.c */
int kb_key(widget_t *w);
extern widget_t *kb_wheel_win, *kb_focus; /* kb_cursor.c: Library Search or Wheel Typing */
void kb_tap(widget_t *key);
void kb_wheel_key(unsigned key);
void kb_wheel_exit(void);
int search_controls(widget_t *top, unsigned key);
void kb_wheel_paint(widget_t *w, canvas_t *canvas);
widget_t *kb_edit(void);
void kb_move_cursor(widget_t *edit, int at);
void kb_end_composition(void);
void typing_closed(widget_t *kb); /* typing.c */
int kb_hangul_click(widget_t *w);
int hangul_step(int prev, int key, int out[2]);
void kb_open(widget_t *win);
void kb_paint_key(widget_t *w, canvas_t *canvas);
void msg_open(widget_t *win);
void msg_initial(widget_t *win);
void msg_paint(widget_t *w, canvas_t *canvas);
void paint_field(widget_t *w, canvas_t *canvas, int x, int y, int fw);
void paint_ramp(canvas_t *canvas, int top);
void pl_box_open(widget_t *win);
void pl_box_paint(widget_t *w, canvas_t *canvas);
void search_open(widget_t *win);
void search_paint(widget_t *w, canvas_t *canvas);
void search_tabs_paint(widget_t *group, canvas_t *canvas);
void search_x(widget_t *w, canvas_t *canvas);
void slider_paint(widget_t *w, canvas_t *canvas);
int search_del(widget_t *w);
void search_over(widget_t *w, canvas_t *canvas);
void slider_scrub(widget_t *w, canvas_t *canvas);
int restart_asked(void); /* settings.c: the Restart to apply? confirm, yes or no */

/* playlist_range.c */
int range_marked(widget_t *page, void *list, unsigned scope);
void range_mark(widget_t *page, void *list, unsigned scope, int start);
void *range_songs(widget_t *page, void *list, unsigned scope);

/* playlists.c */
void pl_title(widget_t *win, int adding); /* the title Working… while adding, else stock's */
/* Classic's Playlists (pl_dress): a page's add mode (ringnav_playlist), the button of a row that
 * isn't a playlist, its list item's action + 1, a playlist row's item, whether the rows pl_rows
 * last showed were select mode's, and the empty list's label. */
#define PL_MODE "_pl_mode"
#define PL_ACTION "_pl_action"
#define PL_ACT "_pl_act"
#define PL_ROW "_pl_row"
#define PL_MARKING "_pl_marks"
#define PL_NONE "_pl_none"
#define PL_ART "_pl_art"
void *click_bound(widget_t *w, const void *fn); /* w's EVT_CLICK item bound to fn, or any if 0 */
void qm_playlist_bind(widget_t *w, int depth, int (*pick)(void *, event_t *));
void qm_select(void);
int qm_own_songs(void); /* queue_menu.c: the class a row of songs' own add takes them as, else 0 */
int search_rows(widget_t *win, widget_t *view); /* library_lists.c: Search's tab, for a hold */
/* The most songs one Add to Playlist adds (playlists.c pl_add_songs): the editor's PLE_ROWS, and
 * the bound on how long an add runs behind the picker, a slice a pass of the UI's loop. Stock's add
 * has no limit: batch_add_file (0x502d44) runs a copy check, a highest-id read and an insert
 * committed on its own for each song, and reads a folder file's tags first. ponytail: the
 * editor's number, to tune on a Q2. */
#define PL_ADD_MAX 500
void playlist_save_queue(void *queue);
int pl_add_one(int cls, void *r, int into, int dest);
int qm_playlist_gone(void *ctx, event_t *event);
int qm_playlist_pick(void *ctx, event_t *event);
int ple_key(unsigned key, int phase);
int ple_listing(void);
int pl_first(menu_t *m, int cur);
void pl_fit(widget_t *button);

/* playlist_repair.c: Repair Playlist, the playlist hold's row (queue_menu.c): cd_num's songs whose
 * file is gone are pointed at their library twins, over page (its title reads Working… meanwhile)
 * or the covers. */
void repair_playlist(widget_t *page, int cd_num);
void favourites_poll(void);

/* bt_handover.c: best-effort silence before a takeover's existing gain increase and exit. */
int bt_handover_route(void);
void bt_handover_quiet(int routed);

/* resume.c */
/* A play count's key. CUE tracks share a path, so mix in their start. Zero marks a free slot. */
static inline unsigned listen_path(const char *path, int cue) {
    unsigned key = fnv(FNV_SEED, (const unsigned char *)path);
    if (cue) key = hash_bytes(key, (const unsigned char *)&cue, sizeof cue);
    return key | !key;
}
unsigned listen_key(void *r) __attribute__((pure));
void private_listen(void);
int plays_load(unsigned *fails);
char *scrobble_tag(char *o, char *end, const char *s);
int spot_at(unsigned key);
void resume_poll(void);
void resume_checkpoint(void);
void resume_when_playing(unsigned key, int end, int sec);

/* row_layout.c */
void row_meta(widget_t *w);
int two_lines(widget_t *row);
void settings_layout(widget_t *w);
int glass_menu(widget_t *view);

/* setting_edit.c */
const char *number_face(widget_t *label, int *px);
int slider_part(widget_t *s, int w);
void slider_switch(widget_t *w, canvas_t *canvas, widget_t *sw);
int fields(widget_t *top);
widget_t *field_widget(widget_t *top, int f);
void field_set(widget_t *top, int f);
int slider_gone(void *win, event_t *event);
int slider_page(widget_t *top);
void slider_open(widget_t *win);
int field_at(widget_t *top);
int field_key(widget_t *top, unsigned key);
int edit_key(widget_t *top, unsigned key);

/* library_pages.c */
void art_twins(void *list);
int media_find(int kind, char *path);
int media_click(void *ctx, event_t *event);
void cf_veil(widget_t *win, int on);          /* win unseen (1) or seen again under Coverflow */
int music_records(void *list, int discovery); /* list's songs less spoken (0) or hidden (1) ones */
void *rec_find(void *songs, const unsigned *slot, unsigned mask, void *r);
unsigned *rec_index(void *songs, unsigned *mask);
void album_open(void *r);
void *book_place(void *list, void *r, int *at, int *off);
int song_folder(void *r, char *path);

/* settings.c */
int root_dir(char *path);
void pod_settings(void);
int pod_choices(unsigned i);
extern const unsigned standby_hours[];
char *svc_find(char *hide, int i);
void svc_hidden(char *s);
int stream_config(void *ctx, event_t *event);
int pod_click(void *ctx, event_t *event);
void playback_dse_open(void);
int channel_step(int i);
int room_step(int include_direct);
const char *room_name(void);
void channel_shortcut(widget_t *top, int i);
void pod_label(widget_t *label, int i);
void pod_text(int i); /* a pod row's label written again, if it is still there */
int theme_setup(int t);
extern const char *const lock_names[4];
int lock_choice(void);
void lock_set(int choice);
int display_open(void *ctx, event_t *event);

/* status_bar.c; codec_badge: the image's place in BT_CODECS from 1, else 0 */
int codec_badge(const char *image);
int bar_repaint(const void *info);
void bar_place(widget_t *w, int y, int h);
const char *bar_title_of(widget_t *win, widget_t **label);
void bar_sync(widget_t *bar);
void paint_battery(widget_t *w, canvas_t *canvas);

/* now_playing.c */
void scrub_end(void);
void np_seek(unsigned track, int to);
void keep_lit_poll(void);
void np_cancel(void);
widget_t *vol_top(void);
widget_t *vol_band(widget_t *wm);
int np_key(widget_t *top, unsigned key);
void np_art_poll(void);
void np_update_poll(void);
void bc_show(void);
void bc_fit(widget_t *win);

/* carousel.c */
void home_step(widget_t *w, int dir, unsigned now, int jump);

/* source.c: its Now Playing's bar and glyph (ringnav_paint), cover (paint_cover) and name, for
 * Classic's title bar (bar_title_of) */
void source_paint(widget_t *w, canvas_t *canvas);
widget_t *source_art(void);
const char *source_name(void);

/* 中文版：补全封面与歌词（onlinematch.c，settings.c 的行与独立页面） */
int library_fill_start(void), library_fill_active(void), library_fill_running(void);
void library_fill_text(char *out, unsigned n);
void library_fill_row_text(void);
void library_fill_counts(int *albums, int *songs, int *diag);
int library_fill_open(void), library_fill_page_text(void);
void library_fill_close(void);
void library_fill_tick(void);
void library_fill_cancel(void);
/* library_scan.c：忽略专辑格式后缀，返回 1 表示 UPDATE 跑了 */
int album_strip_apply(void);

#endif
