/* The theme engine: Light Mode's flip, the themes table, the settings it reads, accent(), theme(),
 * scheme() and the accent's tones. */
#include "navigation.h"

/* A setting under section in the stock config.ini, a decimal 0 to n - 1 (write_int_config writes
 * them so), else def (a missing key too): toolsReadConfig(path, section, key, out, default) copies
 * the value, or the default. */
int config_value(const char *section, const char *key, int n, int def) {
    char s[256] = "", d[12];
    tk_snprintf(d, sizeof d, "%d", def);
    toolsReadConfig("/mnt/data/config.ini", section, key, s, d);
    int v = 0, i = 0;
    for (; i < 3 && s[i] >= '0' && s[i] <= '9'; ++i) v = v * 10 + s[i] - '0';
    return i && !s[i] && v < n ? v : def;
}

#define ROCKBOX_BIN "/mnt/mmc/.rockbox/rockbox"
/* 1 for a regular file at path. */
static int bin_available(const char *path) { return file_mode(path) == 0100000; }
int rockbox_available(void) { return bin_available(ROCKBOX_BIN); }
/* Shortcut's card app (SHORTCUT_APP): its id, as settings_read found it or the picker set it. */
static char shortcut_id[16] __attribute__((section(".scratch")));

/* Light Mode (docs/ipod.md#light-mode): a neutral colour, its channels within LIGHT_SPREAD, flipped
 * per channel from black to the light half's paper and white to its ink (LIGHT_PAPER and LIGHT_INK
 * unless the scheme sets them), each channel to the paper's and the ink's own (a card theme's text
 * is a coloured ink); any other hue, and the alpha byte, as they are. flip takes a color_t,
 * flip_rgb a 0xRRGGBB. */
int neutral(unsigned c) {
    unsigned hi = 0, lo = 255;
    for (int s = 0; s < 24; s += 8) {
        unsigned v = c >> s & 255;
        hi = v > hi ? v : hi;
        lo = v < lo ? v : lo;
    }
    return hi - lo <= LIGHT_SPREAD;
}
/* v from paper (0) to ink (255), either lighter: Q2 Theme Studio's flip, truncated as it is */
unsigned flip_v(unsigned v, unsigned paper, unsigned ink) {
    return (unsigned)((int)paper + (int)v * ((int)ink - (int)paper) / 255);
}
static const scheme_t *light_row(void);
/* c's channels each against the paper's own: rgb, c is a 0xRRGGBB, else a color_t (red low).
 * Inlined into both: -Oz would call it, and ui_ink flips every colour a light page draws. */
static inline __attribute__((always_inline)) unsigned flip_in(unsigned c, int rgb) {
    if (!neutral(c)) return c;
    const scheme_t *S = light_row();
    unsigned out = c & 0xff000000u;
    for (int s = 0; s < 24; s += 8) {
        int o = rgb ? s : 16 - s;
        out |= flip_v(c >> s & 255, S->paper >> o & 255, S->ink >> o & 255) << s;
    }
    return out;
}
unsigned flip(unsigned c) { return flip_in(c, 0); }
unsigned flip_rgb(unsigned c) { return flip_in(c, 1); }
unsigned flip_if(int on, unsigned c) { return on ? flip_rgb(c) : c; }
/* The grey whose flip is v, by the paper's and the ink's mean channels; v itself unflipped, and
 * where the two means are one (a coloured ink on a page as bright, by the mean). */
static int mean(unsigned c) { return (int)((c >> 16) + (c >> 8 & 255) + (c & 255)) / 3; }
unsigned unflip(unsigned v) {
    if (!ipod_paper()) return v;
    const scheme_t *S = light_row();
    int p = mean(S->paper), d = mean(S->ink) - p, u = d ? ((int)v - p) * 255 / d : (int)v;
    return (unsigned)(u < 0 ? 0 : u > 255 ? 255 : u);
}

/* Every colour the payload draws passes here (peq.h wraps the canvas setters), as stock's pass
 * the style and image hooks: flipped in Light Mode. A clear colour stays 0: stock tests for it
 * (Now Playing's slider draws no dragger under a #00000000 border). */
unsigned ui_ink(unsigned c) { return !st.raw_ink && ipod_paper() && c >> 24 ? flip(c) : c; }
/* Sets whether ui_ink leaves colours alone (final colours follow); the last setting, to restore. */
unsigned ui_ink_raw(unsigned raw) {
    unsigned old = st.raw_ink;
    st.raw_ink = raw;
    return old;
}

/* The 0xRRGGBB j/n of the way from one color to another, per channel. Shared with visualizer.c. */
unsigned mix(unsigned from, unsigned to, int j, int n) {
    unsigned c = 0;
    for (int s = 0; s < 24; s += 8)
        c |= (unsigned)(((int)(from >> s & 255) * (n - j) + (int)(to >> s & 255) * j) / n) << s;
    return c;
}

/* The Accent, Home, Battery and Theme settings; each theme keeps its own accent
 * (docs/ipod.md#display-settings). */
static const unsigned accents[][5] = { ACCENTS };
_Static_assert(sizeof accents / sizeof *accents == ACCENT_N, "one accent per ACCENTS row");
const char *const accent_names[] = {
    N_("Accent: Graphite"), N_("Accent: Crimson"),
    N_("Accent: Tidal"),    N_("Accent: Champagne"),
    N_("Accent: Cobalt"),   N_("Accent: Tangerine"),
    N_("Accent: Plum"),     N_("Accent: Ivory"),
    N_("Accent: Green"),    "", /* Classic Blue: its scheme's label */
    N_("Accent: Pink"),     N_("Accent: Red")
};
_Static_assert(sizeof accent_names / sizeof *accent_names == ACCENT_N, "one name per ACCENTS row");
_Static_assert(sizeof st.setting_label / sizeof *st.setting_label == SETTING_OWN + THEME_KEYS,
               "one label per Display row");
#include "themes.inc" /* tools/theme.py, from assets/themes/<id>/theme.xml */
_Static_assert(DRIFT_TEXELS >= 4 * (375 - HOME_SPLIT_W) * CLIENT_H_MAX,
               "Home drift frame fits every set");
#if __SIZEOF_POINTER__ == 4 /* the Q2's layout; test/fw's 64-bit build has its own */
_Static_assert(__builtin_offsetof(theme_t, geom) == THEME_GEOM_OFF, "test/patch.py's set_geom");
_Static_assert(__builtin_offsetof(theme_t, motion) == THEME_MOTION_OFF && sizeof(motion_t) == 8 &&
                   __builtin_offsetof(theme_t, recall_ms) == THEME_MOTION_OFF + MOTION_N * 8 &&
                   __builtin_offsetof(theme_t, bump_px) == THEME_MOTION_OFF + MOTION_N * 8 + 2,
               "test/patch.py's set_motion, set_recall and set_bump");
_Static_assert(__builtin_offsetof(scheme_t, mode) == SCHEME_MODE_OFF, "test/patch.py patches it");
#endif
/* A value of the set theme_boot wrote (st.geom), never the live theme's: V_BAR, ... */
int geom_val(int v) { return geom_vals[st.geom][v]; }
int client_h(void) { return 320 - geom_val(V_BAR); }
/* The Display rows' settings, by ringnav_display's index: 0 Accent, 1 Home (0 Split, 1 Full,
 * 2 Carousel), 2 Battery, 3 Theme, 4 Shortcut, 5 Corners, 6 Light Mode, 7 Smart Awake, 8 Centred
 * Now Playing, 9 Click With Headphones (Controls, under Key Tone), 10 Single Press Scrub, 11 Time
 * in Title; 12 on: a theme's own options, SETTING_OWN + k for theme_keys[k]. */
static const char *const setting_keys[] = { "ACCENT",    "HOME",      "BATTERY",     "THEME",
                                            "SHORTCUT",  "ROUNDED",   "LIGHT",       "KEEPLIT",
                                            "NPCENTRED", "KEYTONEHP", "SCRUBSINGLE", "TIMETITLE" };
const int setting_counts[] = { SETTING_N_ACCENT,
                               SETTING_N_HOME,
                               SETTING_N_BATTERY,
                               THEME_N,
                               SETTING_N_SHORTCUT,
                               SETTING_N_CORNERS,
                               SETTING_N_LIGHT,
                               2,
                               SETTING_N_NP_LAYOUT,
                               2,
                               2,
                               SETTING_N_TIME_TITLE };
int *const setting_values[] = { &st.accent,     &st.home,       &st.battery,      &st.theme,
                                &st.shortcut,   &st.rounded,    &st.light,        &st.keep_lit,
                                &st.np_centred, &st.keytone_hp, &st.scrub_single, &st.time_title };
/* An option's value and config key: the accent's are the theme's own, an own option's st.own[] and
 * theme_keys[], the rest setting_values'. */
int *option_slot(const theme_t *T, int setting) {
    return setting == SETTING_ACCENT ? T->accent_slot
           : setting >= SETTING_OWN  ? &st.own[setting - SETTING_OWN]
                                     : setting_values[setting];
}
const char *option_key(const theme_t *T, int setting) {
    return setting == SETTING_ACCENT ? T->accent_key
           : setting >= SETTING_OWN  ? theme_keys[setting - SETTING_OWN].key
                                     : setting_keys[setting];
}
/* The option bound to setting, or NULL. */
const option_t *option_of(const theme_t *T, int setting) {
    for (int k = 0; k < T->n_opts; ++k)
        if (T->opts[k].setting == setting) return &T->opts[k];
    return (void *)0;
}
/* The local time now into buf (struct tm: tm_sec @0, tm_min @4, tm_hour @8), or 0 when the clock
 * cannot be read. */
const int *clock_now(int *buf) {
    long long wall = wall_time();
    long now = clock_back(wall);
    return wall == -1 ? (void *)0 : localtime_r(&now, buf);
}
/* Light Mode's Auto (LIGHT=2) is light in its hours by the clock (nightshift.c auto_within: 7:00
 * to 19:00 unless Light Mode's page sets them, settings.c DISPLAY_LIGHT). clock_show applies it
 * each minute: when Auto crosses either time it drops the cached images (ringnav_image_add bakes
 * the mode into them) and repaints, as setting_click does. */
int light_day(const int *tm) { return tm && auto_within(1, tm[2] * 60 + tm[1]); }
/* Night Shift's Auto (nightshift.c) is on in its own hours (19:00 to 7:00 unless set), and off
 * while the clock cannot be read. */
int clock_night(void) {
    int buf[11];
    const int *tm = clock_now(buf);
    return tm && auto_within(0, tm[2] * 60 + tm[1]);
}
void light_apply(const int *tm) {
    if (st.light != 2 || card_theme_sets(SETTING_LIGHT) || light_day(tm) == st.light_day) return;
    st.light_day = !st.light_day;
    card_theme_light();
    np_fill(0);
    text_inks(window_manager());
    image_manager_unload_all(image_manager());
    widget_invalidate_force(window_manager(), (void *)0);
}
void light_now(void) {
    int buf[11];
    light_apply(clock_now(buf));
}
/* The two shared settings whose reading changes when theme_boot falls back to Minimal.
 * Keep the battery style from before Classic's filter, including a card theme's choice.
 * Only a missing or invalid ROUNDED takes Minimal's default. */
static int boot_battery;
void theme_fallback(void) {
    st.theme = 0;
    st.battery = boot_battery;
    st.rounded = config_value("IPOD", setting_keys[SETTING_ROUNDED], SETTING_N_CORNERS, 1);
}
/* accent()'s first call: the [IPOD] keys. Its own function, so accent()'s every later call (each
 * colour Light Mode flips asks twice: ipod_light(), scheme()) skips this frame. */
__attribute__((noinline)) static void settings_read(void) {
    /* Shortcut has no key, its default is none (see shortcut()); Rounded's is Round under Minimal;
     * Light's is dark, 2 Auto; Time in Title's is Only on Home; the rest are off unless chosen. */
    for (int i = 0; i < SETTING_OWN; ++i)
        *setting_values[i] = config_value("IPOD", setting_keys[i], setting_counts[i],
                                          i == SETTING_SHORTCUT    ? SETTING_N_SHORTCUT
                                          : i == SETTING_ROUNDED   ? !st.theme
                                          : i == SETTING_TIMETITLE ? TIME_HOME
                                                                   : 0);
    st.minimal_accent =
        config_value("IPOD", "MINIMAL_ACCENT", ACCENT_N, 0); /* Graphite, its preset */
    /* Shortcut's card app, SHORTCUT_APP's id: an older build's 0 (no key) was Rockbox and its 10
     * Groovebox, both read as that app */
    char id[256] = "groovebox";
    if (st.shortcut == 10)
        st.shortcut = SHORTCUT_APP;
    else
        toolsReadConfig("/mnt/data/config.ini", "IPOD", "SHORTCUT_APP", id, "rockbox");
    tk_snprintf(shortcut_id, sizeof shortcut_id, "%s", valid_id(id) ? id : "rockbox");
    /* the themes' own keys, after the thirteen, in table order */
    for (int k = 0; k < THEME_KEYS; ++k)
        st.own[k] = config_value("IPOD", theme_keys[k].key, theme_keys[k].n, theme_keys[k].def);
    int buf[11]; /* Auto alone asks its times (nightshift.c's keys); a click to Auto asks then */
    st.light_day = st.light == 2 && light_day(clock_now(buf));
    card_theme_load(); /* its battery style a value as stored ones are, BATTERY untouched */
    boot_battery = st.battery;
    /* A stored value outside an option's values reads as its default (Classic's Ivory: Classic
     * Blue), the key untouched. A payload key is every theme's: only the live theme's reading
     * counts. */
    for (int t = 0; t < THEME_N; ++t)
        for (int k = 0; k < themes[t].n_opts; ++k) {
            const option_t *o = &themes[t].opts[k];
            if (!o->values || o->def < 0 || (t != st.theme && o->setting != SETTING_ACCENT))
                continue;
            int *v = option_slot(&themes[t], o->setting);
            if (!(o->values >> *v & 1))
                /* NOLINTNEXTLINE(bugprone-signed-char-misuse): def >= 0 is tested */
                *v = o->def;
        }
    st.settings_read = 1;
}
int accent(void) {
    if (!st.settings_read) settings_read();
    return *themes[st.theme].accent_slot;
}
const theme_t *theme(void) { return accent(), &themes[st.theme]; }
/* 1 for scheme v's light half: its mode, else a card theme's page (its half, Light Mode aside),
 * else Light Mode (Auto: light_day), which reads 0 where the theme does not declare it (setting()'s
 * rule). The dark row's mode: both carry it. */
static int light_on(const theme_t *T, int v) {
    int m = T->schemes[v].mode;
    return m == SCHEME_LIGHT || (m == SCHEME_DERIVE && !(T->undeclared >> SETTING_LIGHT & 1) &&
                                 (st.card_page    ? st.card_page > 1
                                  : st.light == 2 ? st.light_day
                                                  : st.light));
}
/* The half Light Mode picks; Minimal's and Modern's two halves are one row. */
const scheme_t *scheme(void) {
    int v = accent();
    const theme_t *T = &themes[st.theme];
    return card_theme_row(&(light_on(T, v) ? T->light : T->schemes)[v]);
}
/* scheme() for code that runs only where the flip is on (flip, red_map's light term), so after
 * ipod_light()'s accent(): the light row, or the card theme's copy of it while it sets a page
 * (card_theme_row), without a second accent() and light_on() on these per-colour paths (a Classic
 * folder paint sets ~470 colours). */
static const scheme_t *light_row(void) {
    const theme_t *T = &themes[st.theme];
    const scheme_t *s = &T->light[*T->accent_slot];
    return st.card_page ? card_theme_row(s) : s;
}
/* An option the theme does not declare reads 0, its stored key untouched (ponytail: 0 is every
 * hidden option's value today; a theme hiding Home or Battery needs a value per bit). */
int setting(int i) {
    accent();
    return themes[st.theme].undeclared >> i & 1 ? 0 : *setting_values[i];
}
/* A theme's own choice (OWN_*): its stored value while the theme offers it, else 0. */
static int theme_own(int k) { return option_of(theme(), SETTING_OWN + k) ? st.own[k] : 0; }
/* Classic's Home in Split (coverflow_home.c): Library on Home and Row Preview */
int home_lib_on(void) { return theme_own(OWN_HOMELIB); }
int row_preview_on(void) { return theme_own(OWN_ROWPREVIEW); }
/* Show Wordmark: Home's title in Classic's bar, on unless chosen (coverflow_home_title) */
int show_q2pod(void) { return theme_own(OWN_SHOWQ2POD) && st.time_title != TIME_HOME; }
const char *const np_pages[] = { "playing_page", "playing_page_stock", "playing_page_original" };
_Static_assert(sizeof np_pages / sizeof *np_pages == NP_N, "one page per NP_* layout");
_Static_assert(SETTING_N_NP_LAYOUT == NP_N, "one Appearance choice per layout");
/* NPCENTRED keeps its old 0 (theme) and 1 (full screen). 2 is the centred page from 1.x. */
int np_layout(void) {
    int layout = setting(SETTING_NPCENTRED);
    return layout ? layout : theme()->np_layout;
}
/* Shortcut with no key (or a value this build does not know, such as an old build's reading of a
 * newer one) is Playlists. SHORTCUT_NONE is read as it is: the picker and Home's row ask for it
 * (ipod_home_shown); the carousel's card, which cannot leave, takes the default
 * (shortcut_target). SHORTCUT_APP is the card app shortcut_app names. */
int shortcut(void) {
    accent();
    return st.shortcut < SETTING_N_SHORTCUT && st.shortcut != 10 ? st.shortcut : 7;
}
const char *shortcut_app(void) { return accent(), shortcut_id; }
/* The picker's choice: v, and for SHORTCUT_APP the app's id, saved. */
void shortcut_set(int v, const char *id) {
    accent();
    if (v == SHORTCUT_APP) {
        tk_snprintf(shortcut_id, sizeof shortcut_id, "%s", id);
        toolsWriteConfig("/mnt/data/config.ini", "IPOD", "SHORTCUT_APP", shortcut_id);
    }
    write_int_config(st.shortcut = v, "IPOD", "SHORTCUT");
}
/* What the Shortcut opens and names: None's card, in Carousel, is the default's.
 * ponytail: Carousel keeps the card (home_card clones in stock's slide_menu, which lays out hidden
 * cards too); a card left out would need re-adding with the setting. */
static int shortcut_target(void) {
    int s = shortcut();
    return s == SHORTCUT_NONE ? 7 : s;
}
/* Whether the Shortcut opens a card app (coverflow_home.c's pane: its pane.png, else the Games
 * icon). */
int shortcut_is_app(void) { return shortcut_target() == SHORTCUT_APP; }
/* Whether the Shortcut's card app's binary is on the card, a stat (bar_sync asks it). */
int shortcut_app_there(void) {
    char bin[64];
    tk_snprintf(bin, sizeof bin, "/mnt/mmc/.%s/q2-%s", shortcut_app(), shortcut_app());
    return bin_available(bin);
}
int ipod_home(void) { return accent(), st.home; }
int ipod_light(void) {
    int v = accent();
    return light_on(&themes[st.theme], v);
}
/* The Theme picker's rows, by stored THEME: Minimal, Modern, Classic, Classic Modern. Status Bar's
 * values are its first three. */
const unsigned char theme_rows[] = { 0, 2, 1, 3 };
_Static_assert(THEME_ROWS <= THEME_N, "a row per offered theme");
/* Status Bar's look: the theme whose fill, battery, play state and icon rows (bar.icons) the bar
 * paints, Status Bar's value in the picker's order, 0 the theme's own. The row is still the booted
 * set's, so a change needs no restart.
 * ponytail: its height, its widgets' places and its title stay the theme's; a look that moves those
 * needs a geometry set per bar and a restart. */
const theme_t *bar_theme(void) {
    int v = theme_own(OWN_STATUSBAR);
    return v ? &themes[theme_rows[v - 1]] : theme();
}
/* Its row for its own stored accent, in the half this theme's Light Mode picks. */
const scheme_t *bar_scheme(void) {
    const theme_t *B = bar_theme();
    return &(ipod_light() ? B->light : B->schemes)[*B->accent_slot];
}
int bar_geom_val(int v) {
    const theme_t *B = bar_theme();
    return B == theme() ? geom_val(v) : geom_vals[theme_geom(B)][v];
}
int ipod_battery(void) { return accent(), st.battery; } /* lockscreen.c's Large clock */
/* 1 when Home shows its Shortcut row (coverflow_home_layout): any target but None, and a card app
 * while the card has it. */
int ipod_home_shown(void) {
    int s = shortcut();
    st.home_app = s == SHORTCUT_APP && shortcut_app_there();
    return s == SHORTCUT_NONE ? 0 : s != SHORTCUT_APP || st.home_app;
}
/* The Shortcut's values' names, in English, a card app's (SHORTCUT_APP) its own. */
const char *const shortcut_names[SETTING_N_SHORTCUT] = {
    [1] = N_("Artists"), N_("Albums"),
    N_("Favourites"),    N_("Rated Albums"),
    N_("Shuffle"),       N_("Games"),
    N_("Playlists"),     N_("Podcasts"),
    N_("Audiobooks"),    [SHORTCUT_NONE] = N_("None"),
    N_("Rated Artists"), N_("Sleep Timer")
};
_Static_assert(SHORTCUT_SLEEP + 1 == SETTING_N_SHORTCUT, "Sleep Timer is the last");
/* The Shortcut's name: coverflow_home.c's pane compares it, and tr() shows it. */
const char *ipod_home_shortcut(void) {
    int s = shortcut_target();
    return s == SHORTCUT_APP ? addon_name_of(shortcut_app()) : shortcut_names[s];
}
/* Podcasts and Audiobooks (docs/internals.md#podcasts-and-audiobooks): the card's top-level
 * folders of these names, case aside, browsed in folder_page from there.
 * The Library's rows (home.c) show them translated. */
const char *const MEDIA[] = { N_("Podcasts"), N_("Audiobooks") };
int home_shortcut_open(void *ctx, event_t *event) {
    int s = shortcut_target();
    if (s == SHORTCUT_APP) { /* the app's row pressed, wherever it is */
        char said[96];
        if (addon_open_app(shortcut_app()) < 0)
            tk_snprintf(said, sizeof said, tr("%s is not on the card"), ipod_home_shortcut()),
                toast(said);
        return 0;
    }
    if (s == 4) return rated_albums(ctx, event);
    if (s == SHORTCUT_RATED_ARTISTS) return rated_artists(ctx, event);
    if (s == SHORTCUT_SLEEP) /* stock's Sleep Timer page, Power's first row */
        return navigator_to_with_context("systemset/sleepshutdown_page", (void *)0);
    if (s == 5) return shuffle_menu(ctx, event);
    if (s == 6) return games_open(ctx, event);
    if (s == 8 || s == 9) return media_click((void *)(long)(s == 8 ? PODCASTS : AUDIOBOOKS), event);
    if (s == 7)
        return navigator_to_with_context("localmusic/playlist_page",
                                         (void *)0); /* as stock's Home */
    if (s == 2) {
        struct {
            int cls;
            void *record;
        } album = { 0xf003, 0 };
        return navigator_to_with_context("localmusic/album_page", &album);
    }
    return navigator_to_with_context(s == 1 ? "localmusic/localclass_page"
                                            : "localmusic/allmusic_page",
                                     (void *)(long)(s == 1 ? 0xf004 : 0xf00a));
}
/* Light Mode keeps a coloured accent's tones; a neutral one (Graphite, Ivory) takes its silver red
 * tone for both, which flips dark, and a pale one (Pink) its deeper light tone, which reads on the
 * paper. Before flip. */
unsigned tone_of(const unsigned *a, int tone) {
    return !ipod_light()       ? a[tone]
           : neutral(a[0])     ? a[TONE_RED]
           : bright_tone(a[0]) ? a[TONE_LIGHT]
                               : a[tone];
}
unsigned accent_tone(int tone) {
    const scheme_t *S = scheme();
    if (tone == TONE_LIGHT && S->flags & SCHEME_CARD) return S->fill;
    /* a pale accent's fills, with nothing white on them, are the accent itself */
    return tone_of(S->tones, tone == TONE_LIGHT && bright_tone(S->tones[0]) ? 0 : tone);
}

/* A color_t (bytes r, g, b, a) that is stock red blended with a neutral, t * red + k * white per
 * channel within RED_TOLERANCE, becomes the same blend of one of the preset's tones (TONE_RED for
 * text and images, TONE_LIGHT for every other color): flat reds,
 * pressed tints and anti-aliased edges follow the accent, alpha is kept, and greys and other hues
 * are unchanged. t comes from least squares against red with the mean removed, in 1/4096. The white
 * part (k) becomes that share of glyph: white keeps a blend's light part as it is. With another
 * glyph, neutral pixels (the glyph itself) map too, so pass it only for an image that holds red.
 * Crimson is the identity. Light Mode (light) puts the red share over paper instead: a tint over
 * black becomes the same tint of tone over the light half's paper, its grey part flipped. */
unsigned red_map(unsigned c, unsigned tone, unsigned glyph, int light) {
    unsigned out = c & 0xff000000u;
    if ((c | 0xff000000u) == RGBA(STOCK_RED)) return out | (RGBA(tone) & 0xffffff);
    int ch[3] = { c & 255, c >> 8 & 255, c >> 16 & 255 };
    if (!light && glyph == 0xffffff && ch[0] == ch[1] && ch[1] == ch[2]) return c;
    /* The three weights sum to zero, so subtracting the pixel's mean changes nothing.
     * Cancel the common factor of three and let the compiler fold the denominator. */
    static const int red[3] = { STOCK_RED >> 16, STOCK_RED >> 8 & 255, STOCK_RED & 255 };
    const int sum = red[0] + red[1] + red[2];
    const int r = 3 * red[0] - sum, g = 3 * red[1] - sum, b = 3 * red[2] - sum;
    const int dd = red[0] * r + red[1] * g + red[2] * b;
    int d = ch[0] * r + ch[1] * g + ch[2] * b, s = ch[0] + ch[1] + ch[2];
    int t = d * 4096 / dd;
    if (t < 256 && glyph != 0xffffff) t = 0; /* a neutral glyph pixel takes the glyph colour too */
    int k = (s * 4096 - t * sum) / (3 * 4096);
    if ((t && t < 256) || t > 4096 + 256 || k < -RED_TOLERANCE) return c;
    const scheme_t *S = light ? light_row() : 0;
    unsigned paper = S ? S->paper : 0, ink = S ? S->ink : 0;
    for (int i = 0; i < 3; ++i) {
        int miss = ch[i] - (t * red[i] / 4096 + k);
        if (miss > RED_TOLERANCE || miss < -RED_TOLERANCE) return c;
        int p = (int)(paper >> (16 - 8 * i) & 255),
            v = t * (int)(tone >> (16 - 8 * i) & 255) / 4096 +
                (light ? (t < 4096 ? 4096 - t : 0) * p / 4096 -
                             k * (p - (int)(ink >> (16 - 8 * i) & 255)) / 255
                       : k * (int)(glyph >> (16 - 8 * i) & 255) / 255);
        out |= (unsigned)(v < 0 ? 0 : v > 255 ? 255 : v) << 8 * i;
    }
    return out;
}
unsigned accent_map(unsigned c, int preset, int tone) {
    const theme_t *T = theme(); /* once: this runs per colour */
    const scheme_t *S = card_theme_row(&T->schemes[preset]);
    const unsigned *a = S->tones;
    int light = ipod_paper();
    if (light && (!(c >> 24) || neutral(c))) return ui_ink(c);
    unsigned to = light ? flip_rgb(tone_of(a, tone)) : a[tone];
    /* Crimson's reds; a card accent's own tone, itself a blend of stock red, stays */
    if ((!light && S->flags & SCHEME_RAW_RED) ||
        (a != T->schemes[preset].tones && !((c ^ RGBA(to)) & 0xffffff)))
        return c;
    return red_map(c, to, 0xffffff, light);
}
