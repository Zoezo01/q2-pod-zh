/* Card themes (docs/internals.md, Themes: Card themes): /.q2/theme.txt, a Q2 Theme Studio file,
 * checked whole and copied to /mnt/data at a card mount (card_theme_sync, the boot logo's thread),
 * read from there once at the start, before the first frame: its accent, page colour, the colours
 * of level 2 and capitals, widget rules and Home's pictures (card_rules.c), under a theme that
 * takes a card theme's colours, and its battery style. An installed theme picked in Appearance →
 * Theme (theme_pick.c) has its own copy, read first and kept only under its base. A pair switches
 * colours and pictures with Light Mode, keeping the picked layout and fonts. */
#include "card_paths.h"
#include "navigation.h"

#define CT_BAD CT_DST ".bad"   /* a copy that took two starts down: the card's bytes stay out */
#define CT_SEEN CT_DST ".seen" /* the card file last refused: size, mtime (told_once) */
#define CT_TRY_MS 15000
#define CT_ACCENT_NAME 16 /* an accent's name with its NUL */
/* accent, bg (the page colour; its half is st.card_page) and col (level 2's, C_*): 1 << 24 | its
 * 0xRRGGBB, 0 none, then load's final colours; caps: CAPS_* bits; battery: 1 + st.battery's value,
 * 0 none; try_at: the start's time while CT_TRY counts it; note: a toast, load's or the worker's
 * (power_poll shows load's on its first pass, before logo_poll starts the worker); row: the live
 * scheme row (base) with tones, the accent's, and paper and ink, the page's; bar: row with the
 * bar's paper and ink, the flip's while the status bar paints; sep: line's separators, n 0 none;
 * store: the start runs the pick's copy, name its name line's words; list and names: the theme's
 * own accents (listed of them), which Appearance's Accent picks among; sel_text: the stated
 * select-text, for a pick's refit; round: a corners line's R, X and Y, R 0 none. */
enum { C_TEXT, C_MUTED, C_SELECT, C_SEL_TEXT, C_BAR, C_BAR_TEXT, C_LINE, C_N };
static struct card_theme {
    unsigned accent, bg, try_at, tones[5], col[C_N], icon_tint, home_mark_color, sel_text,
        panel_col[QS_COL_N];
    unsigned list[CT_ACCENTS];
    int battery, store, caps, home_mark, listed, raw;
    char name[CT_NAME], names[CT_ACCENTS][CT_ACCENT_NAME];
    unsigned char round[3], stock_switch, no_arrows, album_px, menu_backdrop, keep_icons,
        slide_icons, bar_lock, state_lock, glass, raised, album_header, transitions, popup,
        blur_dim;
    int panel_style; /* 1 + PAGES_*, 0 follows the base */
    int playing;     /* 1 + NP_* for a fixed layout, 0 follows Appearance */
    const char *note;
    const scheme_t *base;
    stops_t sep[2];
    scheme_t bar, row;
} ct __attribute__((section(".scratch"))), alt __attribute__((section(".scratch")));
static int alt_page; /* 0 unpaired, 1 the partner is dark, 2 light */
static struct card_theme *palette(void) {
    return alt_page && st.card_page == alt_page ? &alt : &ct;
}
/* IPOD THEME_ACCENT: the pick among a theme's own accents */
static int accent_at;

/* text past a UTF-8 BOM when its n bytes (a NUL after them, as read_all's) are a whole card theme:
 * no NUL (read_all keeps it to CT_MAX), the first line "q2theme 1", the last "end" with only empty
 * lines after it (as the Studio's reader has it), so a file cut short by a pulled card is refused
 * whole; else 0. */
static char *whole(char *text, unsigned n) {
    static const char head[] = "q2theme 1";
    unsigned at = sizeof head - 1;
    if (n >= 3 && !memcmp(text, "\xef\xbb\xbf", 3)) text += 3, n -= 3;
    if (strlen(text) != n || n < at || memcmp(text, head, at)) return 0;
    at += text[at] == '\r';
    if (text[at] != '\n') return 0;
    /* empty lines after end: LFs, and CRs each before an LF or the end */
    while (n && (text[n - 1] == '\n' || (text[n - 1] == '\r' && text[n] != '\r'))) --n;
    return n >= 4 && !memcmp(text + n - 4, "\nend", 4) ? text : 0;
}

static int eol(const char *c) { return c[*c == '\r'] == '\n'; } /* an LF, or a CR and its LF */
static int line(const char *q, const char *s) {
    unsigned k = strlen(s);
    return !strncmp(q, s, k) && eol(q + k);
}
/* 1 << 24 | the colour when the line at q is verb and six hex digits, either case, ending the line;
 * else 0 */
unsigned card_colour(const char *q, const char *verb) {
    unsigned rgb = 0, k = strlen(verb), at = k;
    if (strncmp(q, verb, k)) return 0;
    for (int d; (d = hex(q[k])) >= 0; ++k) rgb = rgb << 4 | (unsigned)d;
    return k == at + 6 && eol(q + k) ? 1u << 24 | rgb : 0;
}
/* "accent #rrggbb NAME", one of the theme's own accents, into ct's list: the colour, then one space
 * and the name's words as card_words takes them, under CT_ACCENT_NAME bytes. A line out of shape,
 * or past CT_ACCENTS, is skipped.
 * ponytail: 16 accents with names of 15 bytes, shown as written (a theme's words have no
 * translation); a longer list or name needs more of ct's scratch, twice over for a pair. */
static unsigned named_accent(const char *q, char *name) {
    unsigned rgb = 0, k = 8;
    if (strncmp(q, "accent #", k)) return 0;
    for (int d; (d = hex(q[k])) >= 0; ++k) rgb = rgb << 4 | (unsigned)d;
    if (k != 14 || q[k] != ' ') return 0;
    const char *w = q + k + 1, *e = w;
    while (*e && *e != '\n') ++e;
    unsigned n = (unsigned)(e - w) - (e > w && e[-1] == '\r');
    return *e && n < CT_ACCENT_NAME && card_words(name, w, n) ? 1u << 24 | rgb : 0;
}
static void listed(const char *q) {
    if (ct.listed == CT_ACCENTS) return;
    unsigned c = named_accent(q, ct.names[ct.listed]);
    if (c) ct.list[ct.listed++] = c;
}
/* "R X Y" at s, to the line's end or the text's: a corners line's whole numbers, the selected
 * row's corner radius (2 to 32) and how far its bar sits in from the row's sides (0 to 32) and
 * from its top and bottom (0 to 8), into v; 0, and v as it was, when out of shape or bounds. */
int card_theme_corners(const char *s, unsigned char v[3]) {
    static const unsigned char least[] = { 2, 0, 0 }, most[] = { 32, 32, 8 };
    unsigned char got[3];
    for (int i = 0; i < 3; ++i) {
        unsigned a = 0, digits = 0;
        for (; *s >= '0' && *s <= '9' && digits < 3; ++digits) a = a * 10 + (unsigned)(*s++ - '0');
        if (!digits || a < least[i] || a > most[i] || (i < 2 ? *s++ != ' ' : *s && !eol(s)))
            return 0;
        got[i] = (unsigned char)a;
    }
    memcpy(v, got, 3);
    return 1;
}
static int page_half(unsigned c) {
    if (!c) return 0;
    c &= 0xffffff;
    return 1 + ((c >> 16) * 299 + (c >> 8 & 255) * 587 + (c & 255) * 114 >= 125000);
}
static int background(const char *text) {
    unsigned bg = 0;
    for (const char *q = text; *q;) {
        unsigned c = card_colour(q, "color bg #");
        if (c) bg = c;
        while (*q && *q++ != '\n') {}
    }
    return page_half(bg);
}
/* A whole installed theme's partner id (16 bytes) and its own half, or 0. Only an id can
 * select a sibling folder. The page follows the reader's last well-formed colour line. */
int card_theme_pair(const char *text, char *id) {
    if (!card_theme_words(text, "pair ", id, 16) || !valid_id(id)) return 0;
    return background(text);
}

static const char *const cols[C_N] = { "color text #",        "color muted #", "color select #",
                                       "color select-text #", "color bar #",   "color bar-text #",
                                       "color line #" };
static const char *const panels[QS_COL_N] = { "panel bg #", "panel tile #", "panel tile-on #",
                                              "panel text #", "panel accent #" };

/* A mode fragment is a palette. Layout, type, motion and variant declarations are shared.
 * Check it without touching the running theme, also on the store thread. */
int card_theme_palette(const char *text, int half) {
    int page = 0;
    for (const char *q = text; *q;) {
        unsigned c = card_colour(q, "color bg #");
        char name[CT_ACCENT_NAME];
        if (c) {
            if (page || page_half(c) != half) return 0;
            page = 1;
        } else if (!eol(q) && !card_colour(q, "accent #") && !named_accent(q, name) &&
                   !card_colour(q, "home mark dot #") && !card_colour(q, "home mark chevron #") &&
                   !card_colour(q, "icon #")) {
            for (int i = 0; !c && i < C_N; ++i) c = card_colour(q, cols[i]);
            for (int i = 0; !c && i < QS_COL_N; ++i) c = card_colour(q, panels[i]);
            if (!c) return 0;
        }
        while (*q && *q++ != '\n') {}
    }
    return page;
}
static int next_accent(const char **p, char *name) {
    while (**p) {
        const char *q = *p;
        while (**p && *(*p)++ != '\n') {}
        if (named_accent(q, name)) return 1;
    }
    return 0;
}
/* Both merged files must still belong to one pick, even after a failed flash write.
 * Its single THEME_ACCENT index has to mean the same thing in either mode. */
int card_theme_modes(const char *dark, const char *light) {
    static const char *const keys[] = { "bundle ", "name ", "version ", "variant-id " };
    char a[CT_NAME], b[CT_NAME];
    for (unsigned i = 0; i < sizeof keys / sizeof *keys; ++i) {
        card_theme_words(dark, keys[i], a, sizeof a);
        card_theme_words(light, keys[i], b, sizeof b);
        if (strcmp(a, b)) return 0;
    }
    if (background(dark) != 1 || background(light) != 2) return 0;
    for (int n = 0; next_accent(&dark, a); ++n)
        if (n == CT_ACCENTS || !next_accent(&light, b) || strcmp(a, b)) return 0;
    return !next_accent(&light, b);
}
static void drop(int all);
/* text (n bytes) into ct when whole: the lines as Q2 Theme Studio writes them, "accent #rrggbb",
 * "color bg #rrggbb" (hex in either case) and "battery icon|percent|both|inside", level 2's
 * "color text|muted|select|select-text|bar|bar-text|line #rrggbb" and "caps bar", "caps home",
 * each ending the line (CRLF too), the last of each, and the widget rules' (card_rule_line); any
 * other line (name, a newer verb, one with a tab, another space or a CR that isn't before its LF)
 * is skipped, as the Studio's reader skips it. And Q2 Pod's own: "accent #rrggbb NAME", each of
 * them (listed), "corners R X Y" (card_theme_corners), and the color raw, switch, list mark,
 * backdrop, icon, home mark, panel and playing lines below. The rules' and playing's are read only
 * under a theme that takes a card theme's colours. 0 when refused. */
static int card_theme_parse(char *text, unsigned n) {
    static const char *const styles[] = { "battery icon", "battery percent", "battery both",
                                          "battery inside" };
    const char *q = text ? whole(text, n) : 0;
    drop(0), ct.battery = st.card_page = 0;
    if (!q) return 0;
    for (const char *next = q; *next;) {
        q = next;
        while (*next && *next++ != '\n') {}
        if (*q == 'b')
            for (int m = 0; m < 4; ++m)
                if (line(q, styles[m])) ct.battery = m + 1;
        if (*q == 'm' && line(q, "material glass")) ct.glass = ct.raised = 1;
        /* Classic keeps its own painters. Skip the colours and widget rules. */
        if (!themes[st.theme].card_colors) continue;
        unsigned a = card_colour(q, "accent #"), b = card_colour(q, "color bg #");
        if (a) ct.accent = a;
        if (b) ct.bg = b;
        listed(q);
        if (!strncmp(q, "corners ", 8)) card_theme_corners(q + 8, ct.round);
        if (!strncmp(q, "color ", 6)) { /* a color line alone pays for level 2's verbs */
            if (line(q, "color raw")) ct.raw = 1;
            for (int k = 0; k < C_N; ++k)
                if ((a = card_colour(q, cols[k]))) ct.col[k] = a;
        }
        ct.caps |= line(q, "caps bar") * CAPS_BAR | line(q, "caps home") * CAPS_HOME;
        if (line(q, "switch stock")) ct.stock_switch = 1;
        if (line(q, "list mark none")) ct.no_arrows = 1;
        /* nothing to inset without art columns, so nothing for load to count */
        if (themes[st.theme].art_x && line(q, "album art inset")) ct.album_px = 44;
        if (themes[st.theme].art_x && line(q, "album header")) ct.album_header = 1;
        if (line(q, "backdrop menus")) ct.menu_backdrop = 1;
        if (line(q, "icon color"))
            ct.icon_tint = 1;
        else if (line(q, "icon mono"))
            ct.icon_tint = 2;
        else if ((a = card_colour(q, "icon #")))
            ct.icon_tint = a;
        if (line(q, "home mark dot"))
            ct.home_mark = HOME_MARK_DOT, ct.home_mark_color = 0;
        else if ((a = card_colour(q, "home mark dot #")))
            ct.home_mark = HOME_MARK_DOT, ct.home_mark_color = a;
        else if (line(q, "home mark chevron"))
            ct.home_mark = HOME_MARK_CHEVRON, ct.home_mark_color = 0;
        else if ((a = card_colour(q, "home mark chevron #")))
            ct.home_mark = HOME_MARK_CHEVRON, ct.home_mark_color = a;
        else if (line(q, "home mark prompt"))
            ct.home_mark = HOME_MARK_PROMPT, ct.home_mark_color = 0;
        else if (line(q, "home mark none"))
            ct.home_mark = HOME_MARK_NONE, ct.home_mark_color = 0;
        if (line(q, "controls raised")) ct.raised = 1;
        if (line(q, "transitions classic")) ct.transitions = 1;
        if (line(q, "coverflow popup")) ct.popup = 1;
        if (!strncmp(q, "blur dim ", 9)) {
            const char *s = q + 9;
            unsigned len = (unsigned)(next - s) - 1 - (next[-2] == '\r');
            int dim;
            if (len <= 3 && *s != '-' && card_whole(s, len, &dim) && dim <= 90)
                ct.blur_dim = (unsigned char)(1 + dim);
        }
        if (!strncmp(q, "panel ", 6)) {
            if (line(q, "panel minimal"))
                ct.panel_style = 1 + PAGES_STOCK;
            else if (line(q, "panel modern"))
                ct.panel_style = 1 + PAGES_FLAT;
            else
                for (int k = 0; k < QS_COL_N; ++k)
                    if ((a = card_colour(q, panels[k]))) ct.panel_col[k] = a;
        }
        /* Only playing lines need the layout and icon choices. Send playing slide and
         * the other widget rules through the usual reader. */
        if (strncmp(q, "playing ", 8)) {
            card_rule_line(q);
            continue;
        }
        const char *option = q + 8;
        if (line(option, "lock left"))
            ct.playing = 1 + NP_IPOD;
        else if (line(option, "lock centred"))
            ct.playing = 1 + NP_CENTRED;
        else if (line(option, "icons keep"))
            ct.keep_icons = 1;
        else if (line(option, "icons slide"))
            ct.slide_icons = 1;
        else if (line(option, "bar off"))
            ct.bar_lock = NP_LEFT_FULL;
        else if (line(option, "bar on"))
            ct.bar_lock = NP_CENTRED_BAR;
        else if (line(option, "state off"))
            ct.state_lock = 1;
        else if (line(option, "state on"))
            ct.state_lock = 2;
        else
            card_rule_line(q);
    }
    return 1;
}
/* What of the file doesn't apply: its colours, capitals and rules (a theme without the flag; the
 * battery style stays), or all of it (all, a start the guard runs without it). */
static void drop(int all) {
    ct.accent = ct.bg = ct.caps = ct.icon_tint = ct.home_mark_color = ct.sel_text = ct.raw = 0;
    ct.base = 0; /* rebuild the cached row even when the base scheme stays the same */
    ct.home_mark = ct.listed = ct.stock_switch = ct.no_arrows = ct.album_px = ct.menu_backdrop = 0;
    ct.panel_style = ct.playing = ct.keep_icons = ct.slide_icons = ct.bar_lock = ct.state_lock =
        ct.blur_dim = 0;
    memset(ct.round, 0, sizeof ct.round);
    memset(ct.col, 0, sizeof ct.col);
    memset(ct.panel_col, 0, sizeof ct.panel_col);
    ct.glass = ct.raised = ct.album_header = ct.transitions = ct.popup = 0;
    if (all) {
        ct.battery = ct.store = alt_page = 0;
        theme_blur_load(0, "");
    }
    card_rules_clear();
    theme_motion_clear();
    theme_pictures_clear();
    theme_fonts(0);
}

/* c's luminance in 1/10000 of 255^2: WCAG's relative luminance, each channel's sRGB curve taken as
 * 0.8 x^2 + 0.2 x^3, within 0.013. */
static unsigned lum(unsigned c) {
    unsigned l = 0;
    for (int k = 0; k < 3; ++k) {
        unsigned v = c >> (16 - 8 * k) & 255;
        l += (const unsigned short[]){ 2126, 7152, 722 }[k] * (v * v * (1020 + v) / 1275);
    }
    return l;
}
/* c mixed 1/16 a step toward to (black or white) until its luminance is at most limit (toward
 * black) or at least it (toward white), in 1/10000. */
static unsigned readable(unsigned c, unsigned to, unsigned limit) {
    while (to ? lum(c) < limit * 255 * 255 : lum(c) > limit * 255 * 255) c = mix(c, to, 1, 16);
    return c;
}
/* Custom's controls use the same curve with room for its error. A switch needs its
 * white knob to stand out as well as its track. Progress also lies on Classic's
 * #585758 and #cecece tracks. These are final colours in each half. */
unsigned custom_mark(unsigned rgb, int light, int progress) {
    if (light) return readable(rgb, 0, progress ? 1600 : 1900);
    return progress ? readable(rgb, 0xffffff, 4100)
                    : readable(readable(rgb, 0xffffff, 2000), 0, 2850);
}
/* Text c (its 0xRRGGBB) on on: mixed 1/16 a step toward white on a dark on (luminance under 0.179,
 * where white and black read as well), else toward black, until the two read 3.3:1 by lum (3:1 by
 * WCAG's curve: lum's error is widest on dark colours). Either way it ends: black reads 4.5:1 on
 * anything at 0.179 or more, and the grey a mix toward white stops at, 240 a channel, 4:1 on
 * anything under it. */
static unsigned fit(unsigned c, unsigned on) {
    unsigned b = lum(on) / 65025 + 500, to = b < 2290 ? 0xffffff : 0;
    for (c &= 0xffffff;; c = mix(c, to, 1, 16)) {
        unsigned a = lum(c) / 65025 + 500;
        if (10 * (a > b ? a : b) >= 33 * (a > b ? b : a)) return c;
    }
}
/* "color raw" preserves the file's text colours. Defaults still need contrast. */
static unsigned text_on(const struct card_theme *p, unsigned stated, unsigned fallback,
                        unsigned on) {
    if (p->raw && stated) return stated & 0xffffff;
    return fit(stated ? stated : fallback, on);
}
/* Level 2 fits text to its page, selection or bar unless the file supplies it raw.
 * By default the text is the ink (Q2 Theme Studio's, #161616 or white), the selected row's text
 * near-black on a pale selection and white on another, and the bar's text the ink. A stated text
 * and muted are the flat pages' ink and quiet line too (flat_ink, flat_quiet, the page's half's),
 * fitted again to the control at rest they also lie on (flat_rest: further from the page, so they
 * still read on it); with bar or bar-text the bar gets its own paper and ink (card_theme_row); with
 * line the separators are a line in the page's colour.
 * ponytail: flat_ink[1], the ink over a bright lit fill that isn't the stated select (that takes
 * select-text: flat_over), is a light page's text, fitted on the page and flat_rest, not on it. */
/* A raw accent can be too pale for white. Fit the default selection text to it even without a
 * page. A normal list of accents already reads under white (drawn). Its selected row takes white
 * marks too (SCHEME_SEL), so the picker's checked dot isn't the accent on itself. */
static void selected(struct card_theme *p) {
    unsigned *k = p->col;
    if (k[C_SELECT]) p->tones[0] = p->tones[1] = p->tones[4] = k[C_SELECT] & 0xffffff;
    unsigned on = p->tones[0], text = bright_tone(on) ? 0x171717 : 0xffffff;
    k[C_SEL_TEXT] = 0;
    if (p->accent && (k[C_SELECT] || p->sel_text || p->raw))
        k[C_SEL_TEXT] = 1u << 24 | text_on(p, p->sel_text, text, on);
    else if (p->accent && p->listed)
        k[C_SEL_TEXT] = 1u << 24 | 0xffffff;
}
static void level2(struct card_theme *p, unsigned page, int light) {
    unsigned *k = p->col, ink = light ? LIGHT_INK * 0x010101u : 0xffffff;
    if (k[C_TEXT] || p->raw) {
        ink = text_on(p, k[C_TEXT], ink, page);
        flat_ink[light] = p->raw && k[C_TEXT] ? ink : fit(ink, flat_rest[light]);
    }
    k[C_TEXT] = 1u << 24 | ink;
    if (k[C_MUTED] || p->raw) {
        unsigned quiet = text_on(p, k[C_MUTED], flat_quiet[light], page);
        flat_quiet[light] = p->raw && k[C_MUTED] ? quiet : fit(quiet, flat_rest[light]);
        k[C_MUTED] = 1u << 24 | quiet;
    }
    p->sel_text = k[C_SEL_TEXT];
    selected(p);
    if (k[C_BAR] | k[C_BAR_TEXT]) {
        if (!k[C_BAR]) k[C_BAR] = 1u << 24 | page;
        k[C_BAR_TEXT] = 1u << 24 | text_on(p, k[C_BAR_TEXT], ink, k[C_BAR]);
    }
    for (int h = 0; k[C_LINE] && h < 2; ++h) /* its last pixel row */
        p->sep[h] = (stops_t){ 2, { 0, 100 }, { page, k[C_LINE] & 0xffffff } };
}
/* The accent as drawn: unless raw, darkened until white text on it reads 3:1. */
static unsigned drawn(const struct card_theme *p, unsigned c) {
    c &= 0xffffff;
    return p->raw ? c : readable(c, 0, 2900);
}
/* A lit glass control's face: more contrast behind its small white glyphs and text than the
 * accent has elsewhere. A bright one takes dark ink, and a raw theme's stays as written. */
unsigned card_theme_lit(unsigned c) {
    return palette()->raw || bright_tone(c) ? c : readable(c, 0, 1650);
}
static void accent_tones(struct card_theme *p) {
    if (!p->accent) return;
    unsigned c = drawn(p, p->accent);
    p->tones[0] = p->tones[1] = c;
    p->tones[2] = p->tones[4] = mix(c, 0xffffff, 12, 100);
    p->tones[3] = neutral(p->tones[2]) ? 0xd8d8d8 : p->tones[2]; /* Graphite's silver */
    if (p->raw && !p->bg) selected(p); /* an unadjusted accent still needs readable default ink */
}
static void colours(struct card_theme *p) {
    accent_tones(p);
    if (p->bg) {
        unsigned c = p->bg & 0xffffff;
        int light = page_half(p->bg) - 1;
        if (!p->raw) c = light ? readable(c, 0xffffff, 5830) : readable(c, 0, 700);
        p->bg = 1u << 24 | c;
        level2(p, c, light);
    }
}

/* p's place in its own list: the pick, or the first where the list is shorter. */
static int listed_at(const struct card_theme *p) { return accent_at < p->listed ? accent_at : 0; }
/* A list's pick is p's accent, over a plain accent line (which firmware without lists reads). */
static void listed_accent(struct card_theme *p) {
    if (p->listed) p->accent = p->list[listed_at(p)];
}
/* The theme's own accents (accent_pick.c), the shown half's: how many (0: none, and Accent is
 * the theme's or the base's as before), the pick, i's name and its swatch, as drawn. */
int card_theme_accents(void) { return palette()->listed; }
int card_theme_accent(void) { return listed_at(palette()); }
const char *card_theme_accent_name(int i) { return palette()->names[i]; }
unsigned card_theme_accent_rgb(int i) {
    const struct card_theme *p = palette();
    return drawn(p, p->list[i]);
}
/* A pick's saved palette row, or the first on a new pick. listed_at also checks
 * against the actual palette when the copy loads. */
void card_theme_accent_restore(int value) {
    if (config_value("IPOD", "THEME_ACCENT", CT_ACCENTS, 0) != value)
        write_int_config(value, "IPOD", "THEME_ACCENT");
}
/* accent_pick: accent i of the list, saved, and both halves' tones and selected row's text fitted
 * to it, their rows made again (card_theme_row). 0 when the save is refused, nothing changed.
 * ponytail: one THEME_ACCENT for both halves of a pair, whose lists load cuts to the shorter;
 * tools/check.py in q2-pod-themes holds them to the same names in the same order, and a half's
 * own names show in the picker only once it is opened again. A key each would let them differ.
 * With no page colour only a raw accent gets its own fitted selection text. */
int card_theme_accent_pick(int i) {
    if (write_int_config(i, "IPOD", "THEME_ACCENT")) return 0;
    accent_at = i;
    for (struct card_theme *p = &ct; p; p = p == &ct && alt_page ? &alt : 0) {
        listed_accent(p);
        accent_tones(p);
        if (p->bg) selected(p); /* level 2's, which rides the page */
        p->base = 0;
    }
    return 1;
}

/* Both palettes are fitted at startup, each in its own half of flat_ink and flat_quiet.
 * Changing the active half needs no file access or widget layout. */
void card_theme_light(void) {
    if (alt_page) {
        st.card_page = 1 + (st.light == 2 ? st.light_day : st.light);
        theme_pictures_pair(st.card_page == alt_page);
    }
    if (ct.glass && st.settings_read) {
        np_centred_inks();
        coverflow_inks();
    }
}

/* Read the partner before the pick. The pick's parse clears all the widget, motion and slide
 * rules, so the partner contributes only its colours. Never follow its link a second time. */
static void load_pair(const char *text, const char *id) {
    char other[16], back[16], name[CT_NAME];
    int bundle = theme_bundle(text, id) == 1;
    int half = bundle ? 1 : card_theme_pair(text, other);
    if (!half || (!bundle && !strcmp(other, id))) return;
    unsigned n = 0;
    char *b = read_all(CT_PAIR, CT_MAX, &n);
    if (b && card_theme_head(b, n, name) == st.theme &&
        (bundle ? card_theme_modes(text, b)
                : card_theme_pair(b, back) == 3 - half && !strcmp(id, back))) {
        card_theme_parse(b, n);
        alt = ct;
        alt_page = 3 - half;
    }
    free(b);
}

static int panel_used(void) {
    if (ct.panel_style || ct.raised || ct.album_header || ct.transitions || ct.popup) return 1;
    for (int k = 0; k < QS_COL_N; ++k)
        if (ct.panel_col[k]) return 1;
    return 0;
}
/* The file's own colours, capitals, marks and layout, for load's count and card_theme_on's tick.
 * ponytail: a lone fade line shows and isn't seen here; it needs a test in theme_motion.c. */
static int look_used(void) {
    return (ct.accent | ct.bg | ct.caps | ct.icon_tint | ct.home_mark | ct.playing | ct.bar_lock |
            ct.state_lock | ct.no_arrows | ct.album_px | ct.round[0] | ct.blur_dim |
            panel_used()) != 0;
}
/* settings_read, once, before the first frame: the /mnt/data copy (the card may mount later), the
 * pick's while THEME_ID names one and its base is the theme (else it goes: a Reset, a cut pick,
 * another Theme since), else the Studio's; a pick's set aside is deleted, its theme left on the
 * card. Level 2's colours ride the page (the flip carries the text): with no page colour they are
 * skipped. A select line with no accent line is the accent too, and a select-text line with neither
 * is none. A theme's own accents (listed) give the accent: THEME_ACCENT's, the first when it names
 * none of them.
 * CT_TRY counts the starts that never got through the copy's first seconds; at two the copy is set
 * aside and this start runs without it. A start that can't keep count runs without it too. Then a
 * pick's fonts (theme_fonts.c) and pictures (theme_pictures.c), and the accent, darkened until
 * white text on it reaches 3:1 (luminance at most 0.3, 0.29 for the margin), and its tones by Q2
 * Theme Studio's rule; and the page: light at the Studio's luma of 125, and deepened (a dark page)
 * or paled (a light one) until the half's quiet line (flat_quiet) reads 3:1 on it (luminance at
 * most 0.0719 or at least 0.5711; 0.07 and 0.583 for the margin), then level 2's colours on it
 * (level2). */
void card_theme_load(void) {
    unsigned n = 0;
    alt_page = 0; /* only a matching partner on this load can supply the other palette */
    memcpy(flat_ink, flat_ink0, sizeof flat_ink); /* level2 writes a stated text's and muted's */
    memcpy(flat_quiet, flat_quiet0, sizeof flat_quiet);
    char *b = read_all(CT_PICK, CT_MAX, &n), id[256];
    if (b && (card_theme_head(b, n, ct.name) != st.theme || !theme_boot_id(id, b)))
        free(b), b = 0, theme_unpick();
    ct.store = b != 0;
    if (b) load_pair(b, id);
    if (!b) b = read_all(CT_DST, CT_MAX, &n);
    int accepted = card_theme_parse(b, n); /* a missing copy clears the previous palette too */
    /* A glass file offered as a Studio theme must not turn on any of
     * Classic's blurs. Keep its saved switches and older files' defaults. */
    if (ct.glass && !themes[st.theme].card_colors) accepted = 0;
    theme_blur_load(ct.store ? id : 0, accepted ? b : "");
    free(b);
    if (!themes[st.theme].card_colors) drop(0); /* Classic: only a battery style */
    if (!ct.bg) memset(ct.col, 0, sizeof ct.col);
    /* One pick is both halves' of a pair: their lists are as long as the shorter, so Accent's
     * rows, built in one half, are the other's too when Light Mode's Auto changes it under them */
    if (alt_page) ct.listed = alt.listed = ct.listed < alt.listed ? ct.listed : alt.listed;
    if (ct.listed) accent_at = config_value("IPOD", "THEME_ACCENT", CT_ACCENTS, 0);
    listed_accent(&ct);
    if (alt_page) listed_accent(&alt);
    if (!ct.accent) ct.accent = ct.col[C_SELECT];
    if (alt_page && !alt.accent) alt.accent = alt.col[C_SELECT];
    if (!(ct.store | ct.battery | look_used() | card_rules_used())) return;
    char raw[4];
    char starts = state_read(CT_TRY, raw, sizeof raw) ? raw[1] : '0';
    if (starts >= '2') {
        unlink(CT_TRY);
        if (ct.store)
            theme_unpick();
        else
            rename(CT_DST, CT_BAD);
        ct.note = N_("Theme turned off after a failed start");
        drop(1);
        return;
    }
    ++starts;
    if (!blob_io(CT_TRY, CT_TRY ".tmp", &starts, 1, 1)) {
        drop(1);
        return;
    }
    ct.try_at = time_now_ms() | 1;
    theme_fonts(ct.store);
    theme_pictures_on(ct.store);
    st.card_page = page_half(ct.bg);
    colours(&ct);
    if (alt_page) {
        colours(&alt);
        card_theme_light();
    }
    if (ct.caps & CAPS_HOME) card_home |= CARD_HOME_ROWS; /* card_rules_home writes them */
    if (ct.battery) st.battery = ct.battery - 1;
}

/* A level 2 colour for a role whose 0 is none (theme.h): black a step off it. */
static unsigned role(unsigned c) { return c & 0xffffff ? c & 0xffffff : 1; }
/* s, a row of the live theme, or, while the card theme sets the accent or the page (load keeps them
 * only under a theme that takes a card theme's colours, and a Theme pick across that restarts,
 * which the build checks), a copy of it: with an accent, its tones and no flags (not Ivory's card,
 * not Crimson's reds) but SCHEME_SEL with a selected row's text of its own; with a page, its
 * colour as the paper and level 2's: the text as its ink, and muted and the selected row's text
 * where stated; made again when s changes (a Theme pick between Minimal and Modern, another
 * accent). While the status bar paints (painting_in it, which the paint hooks keep to the widget
 * being painted, and the bar's parent after it) with a bar or bar-text line, the copy with the
 * bar's colour as its paper and the bar's text as its ink: the flip turns stock's black bar, white
 * text and white glyphs to them, the icons as they load there.
 * ponytail: one copy and its bar twin, made together, which holds because a theme with the flag has
 * one array of rows for both halves; the build refuses the flag on a theme with two. An image used
 * in and out of the bar keeps the colours of the place it first loaded in. Glyph images take the
 * text's colour on every row. On the selected row (SCHEME_SEL) paint_chevrons draws the drill
 * row's > as stock's image by path in its own text, in place of the plain one; paint_into and
 * paint_radio draw stock's image by path (the >, the radio's ring or ring and dot, the delete
 * mark, More's: the dots under Minimal and Modern, unselect's ring under Compact, as pl_row sets
 * it, and a switch, its white knob the select's, softly, and Off's track quieter: card_theme_knob)
 * over the plain one, coloured as it loads (navigation.c pale_chevron), so their soft edges keep a
 * trace of the plain image's colour: the text's, or the accent's for the checked dot; a switch's
 * edge goes opaque over the select instead. */
const scheme_t *card_theme_row(const scheme_t *s) {
    struct card_theme *p = palette();
    if (!(p->accent | p->bg)) return s;
    if (p->accent && (s->flags & SCHEME_CUSTOM)) s = &theme()->schemes[CUSTOM_ACCENT];
    if (p->base != s || ((s->flags & SCHEME_CUSTOM) && p->row.sel_text != s->sel_text)) {
        p->row = *s;
        if (p->accent) p->row.tones = p->tones, p->row.flags = p->col[C_SEL_TEXT] ? SCHEME_SEL : 0;
        if (p->listed) p->row.label = p->names[listed_at(p)]; /* setting_text: "Accent: NAME" */
        if (p->bg) {
            p->row.paper = p->bg & 0xffffff, p->row.ink = p->col[C_TEXT] & 0xffffff;
            if (p->col[C_MUTED]) p->row.muted = role(p->col[C_MUTED]);
        }
        if (p->col[C_SEL_TEXT]) p->row.sel_text = role(p->col[C_SEL_TEXT]);
        p->bar = p->row;
        p->bar.paper = p->col[C_BAR] & 0xffffff, p->bar.ink = p->col[C_BAR_TEXT] & 0xffffff;
        p->base = s;
    }
    return p->col[C_BAR_TEXT] && painting_in(*(widget_t *const *)system_bar) &&
                   bar_theme()->painter[PAINT_BAR] != BAR_GLOSS
               ? &p->bar
               : &p->row;
}
/* Leave the row's own switch in place instead of painting a tinted copy over it. */
int card_theme_stock_switch(void) { return palette()->stock_switch; }
/* ringnav_image_add's two colours for an image it colours (pale_chevron's mark in both): on a
 * switch's stock image by path (paint_radio's, on the selected row), [1], a white pixel's, S's
 * tone, the row's own, so its knob shows on the track, and on switch_off [0], the track's, half way
 * to it, so Off reads quieter than On. paint_radio names the path by the widget's image, switch_on
 * or switch_off, so its ninth letter tells them apart. 1 on a switch. */
int card_theme_knob(const scheme_t *S, const char *name, unsigned tint[2]) {
    if (strncmp(name, LIST_INTO_WHITE, STOCK_XX) || !tk_str_start_with(name + STOCK_XX, "switch_"))
        return 0;
    tint[1] = S->tones[0];
    if (name[STOCK_XX + 8] == 'f') tint[0] = mix(tint[0], tint[1], 1, 2);
    return 1;
}
/* paint_separators' rows, [0] dark, [1] light: line's while stated, else the theme's own. */
const stops_t *card_theme_sep(const stops_t *own) {
    return palette()->sep[0].n ? palette()->sep : own;
}
/* ringnav_style_color, for stock's quieter text (0xaaaaaa) on a row not selected: 1 and *color the
 * stated muted, final (the flip would map it again), else 0. */
int card_theme_muted(unsigned *color) {
    if (!palette()->col[C_MUTED] || (*color & 0xffffff) != 0xaaaaaa) return 0;
    *color = (*color & 0xff000000u) | (RGBA(palette()->col[C_MUTED] & 0xffffff) & 0xffffff);
    return 1;
}
/* The stated muted as fitted: 1 << 24 | 0xRRGGBB, final (the flip would map it again); 0 none. */
unsigned card_theme_quiet(void) { return palette()->col[C_MUTED]; }
/* 1 when monochrome icons apply (icon mono / icon #rrggbb), 0 when icon color, else def. */
int card_theme_icons_mono(int def) {
    return palette()->icon_tint == 1 ? 0 : palette()->icon_tint >= 2 ? 1 : def;
}
/* 1 << 24 | 0xRRGGBB when icon #rrggbb tints monochrome icons; else 0 (default grey). */
unsigned card_theme_icon_tint(void) {
    return palette()->icon_tint >> 24 ? palette()->icon_tint : 0;
}
/* A list disc blends towards its white glyph as its saturation falls. A dark tint goes on
 * the disc itself. A glyph without a disc still takes the stated tint. */
void card_theme_disc(void *bitmap, unsigned char *px, const unsigned char *o, int icon,
                     unsigned chevron, int fill) {
    unsigned tint = card_theme_icon_tint(), stride = bitmap_get_line_length(bitmap);
    unsigned rgb = tint ? tint : (chevron & 255) * 0x010101;
    int disc = 0, ch[3] = { (int)(rgb >> 16 & 255), (int)(rgb >> 8 & 255), (int)(rgb & 255) };
    int base = MINIMAL_CHEVRON & 255, low = 255;
    for (int pass = !icon; pass < 2; ++pass) {
        if (pass && icon && !disc && !tint) return; /* already grey */
        /* Settings' pastel discs and Streaming's near-grey Configuration have a stronger
         * rim than centre. Bring both to the full dark tint on either page colour. */
        if (pass && fill && disc > 1) disc = disc * 55 / 100;
        for (int y = 0; y < I(bitmap, 4); ++y)
            for (unsigned char *p = px + y * stride, *end = p + 4 * I(bitmap, 0); p < end; p += 4) {
                if (!icon) {
                    p[o[0]] = p[o[1]] = p[o[2]] = (unsigned char)(MINIMAL_CHEVRON & 255);
                    continue;
                }
                if (pass && !disc) { /* TIDAL's disc is black, System's #666, the others base. */
                    int grey = p[o[0]];
                    unsigned c =
                        fill && low <= base
                            ? (grey <= low ? tint : mix(tint, 0xffffff, grey - low, 255 - low))
                            : disc_tint(grey, base, tint);
                    for (int k = 0; k < 3; ++k) p[o[k]] = (unsigned char)(c >> (16 - 8 * k));
                    continue;
                }
                int r = p[o[0]], g = p[o[1]], b = p[o[2]];
                int sat = (r > g ? (r > b ? r : b) : (g > b ? g : b)) -
                          (r < g ? (r < b ? r : b) : (g < b ? g : b));
                if (!pass) {
                    if (sat > disc) disc = sat;
                    if (fill && r < low && p[o[3]] == 255) low = r;
                    continue;
                }
                if (sat > disc) sat = disc;
                /* Without a tint the three channels are identical. */
                for (int k = 0; k < (tint ? 3 : 1); ++k) {
                    int ink = (255 - ch[k]) * sat / disc;
                    p[o[k]] = (unsigned char)(255 - ink);
                }
                if (!tint) p[o[1]] = p[o[2]] = p[o[0]];
            }
    }
}
/* paint_selection and pressed_pill, under Rounded Corners: the pick's corners line, its radius,
 * with *x and *y how far the selected row's bar sits in from the row's sides and from its top and
 * bottom; 0, and both as they were, with no such line. The layout is the pick's in both halves of
 * a pair. */
int card_theme_round(int *x, int *y) {
    if (ct.round[0]) *x = ct.round[1], *y = ct.round[2];
    return ct.round[0];
}
/* Layout stays with the pick when Light Mode switches palettes. */
int card_theme_no_arrows(void) { return ct.no_arrows; }
int card_theme_album_px(void) { return ct.album_px; }
int card_theme_album_header(void) { return ct.album_header; }
int card_theme_menu_backdrop(void) { return ct.menu_backdrop; }
/* Home's selection mark (HOME_MARK_*). */
int card_theme_home_mark(void) {
    int mark = palette()->home_mark;
    return mark == HOME_MARK_PROMPT && !coverflow_home_main() ? 0 : mark;
}
/* 1 << 24 | 0xRRGGBB when home mark dot|chevron #rrggbb colours Home's mark; else 0. */
unsigned card_theme_home_mark_color(void) { return palette()->home_mark_color; }
/* A pair shares the picked layout, including the stock widgets hidden when the
 * panel opens. Auto Light Mode can change the colours while it is open. */
int quick_style(void) {
    const theme_t *T = theme();
    return ct.panel_style ? ct.panel_style - 1 : T->painter[PAINT_PAGES];
}
int card_theme_raised(void) { return ct.raised; }
int card_theme_glass(void) { return ct.glass; }
/* Only borrow Classic Modern's timings, and its track panel with the panel's row spacing
 * and title face. The base still owns everything else. */
const theme_t *motion_theme(void) {
    const theme_t *base = theme();
    return ct.transitions ? &themes[theme_rows[3]] : base;
}
const theme_t *track_panel_theme(void) {
    const theme_t *base = theme();
    return ct.popup ? &themes[theme_rows[3]] : base;
}
unsigned panel_color(int role, unsigned fallback) {
    unsigned c = palette()->panel_col[role];
    return c ? c & 0xffffff : fallback;
}
/* 1 while the card theme says caps for what (CAPS_*), and s's letters as capitals (script_upper)
 * into to, room characters with its NUL (0: none written; to may be s); else 0. */
int card_theme_caps(unsigned *to, unsigned room, const unsigned *s, int what) {
    if (!(ct.caps & what)) return 0;
    for (; room > 1 && s && *s; --room) *to++ = script_upper(*s++);
    if (room) *to = 0;
    return 1;
}

/* Apply the two locks to the displayed options only. Left saves a hidden bar and Centred a
 * visible one, so setting just one bit forces the same choice on both layouts. */
int card_theme_playing(int saved) {
    if (ct.playing) saved = (saved & ~NP_CENTRED) | (ct.playing - 1);
    if (ct.bar_lock) saved = (saved & ~(NP_LEFT_FULL | NP_CENTRED_BAR)) | ct.bar_lock;
    return saved;
}
/* A theme made for Left must not rearrange Centred when the listener switches layouts. */
int card_playing_layout(void) {
    return st.np_open_layout == NP_IPOD || ct.playing == 1 + NP_CENTRED || ct.keep_icons;
}
int card_theme_keep_icons(void) { return ct.keep_icons; }
int card_theme_slide_icons(void) { return ct.slide_icons && st.np_open_layout == NP_CENTRED; }
int card_theme_bar_locked(void) { return ct.bar_lock != 0; }
int card_theme_state_op(int base) {
    return ct.state_lock == 1 ? 0 : ct.state_lock == 2 ? 255 : base;
}
int card_theme_blur_dim(void) { return ct.blur_dim - 1; }

/* The card theme sets Accent while it supplies one, but a list of its own, which Accent picks
 * among, and Light Mode for a single fixed page.
 * Battery applies in every theme. Its value is
 * settings_read's: st.battery holds the style, BATTERY untouched. */
int card_theme_sets(int i) {
    if (i == SETTING_NPCENTRED) return ct.playing != 0;
    return i == SETTING_ACCENT  ? palette()->accent && !palette()->listed
           : i == SETTING_LIGHT ? ct.bg && !alt_page
                                : i == SETTING_BATTERY && ct.battery;
}

/* The count off: the copy has run CT_TRY_MS, or the run ends cleanly (ringnav_clean_end:
 * power-off, Restart, a firmware update, a takeover), so those are no failed start. */
void card_theme_ran(void) {
    if (ct.try_at) unlink(CT_TRY), ct.try_at = 0, theme_pictures_on(0);
}
/* power_poll: the count off once due, and a note. */
void card_theme_poll(void) {
    if (ct.try_at && time_now_ms() - ct.try_at >= CT_TRY_MS) card_theme_ran();
    const char *said = ct.note;
    if (said) ct.note = 0, toast(tr(said)); /* first: a toast's dialog polls here again */
}

/* 1 when path holds these n bytes, read at most max. */
int file_holds(const char *path, const void *b, unsigned n, unsigned max) {
    unsigned m = 0;
    char *old = read_all(path, max, &m);
    int is = old && m == n && !memcmp(old, b, n);
    free(old);
    return is;
}
int studio_valid(const char *path) {
    unsigned n;
    char *b = read_all(path, CT_MAX, &n);
    int ok = b && whole(b, n);
    free(b);
    return ok;
}
const char *studio_file(void) {
    const char *pod = SD_POD "/theme.txt", *old = SD_OLD "/theme.txt";
    if (card_absent(pod)) return old;
    return !access(old, 0) && !studio_valid(pod) && studio_valid(old) ? old : pod;
}

/* logo_sync's thread at a card mount: the card's file copied whole to CT_DST, unless the copy or
 * the set-aside one holds the same bytes, a copy ending a pick (the last action wins); no file, and
 * the copy and its marks go, the count kept while a pick's copy is there (it counts the pick's
 * starts). A refused file keeps the copy there was and is told once (CT_SEEN). Never a write to the
 * card. */
void card_theme_sync(void) {
    const char *note = 0;
    const char *src = studio_file();
    if (access(src, 0)) {
        /* ENOENT on a mounted card only: another error, or a card gone since the mount, keeps it */
        if (*__errno_location() != 2 || !card_mounted()) return;
        /* told only with no pick's copy: the pick runs on, the restart changes nothing */
        if ((!access(CT_DST, 0) || !access(CT_BAD, 0)) && access(CT_PICK, 0))
            note = N_("Theme removed. Restart to finish");
        unlink(CT_DST), unlink(CT_BAD), unlink(CT_SEEN);
        if (access(CT_PICK, 0)) unlink(CT_TRY);
    } else {
        unsigned n = 0;
        char *b = read_all(src, CT_MAX, &n);
        if (!b || !whole(b, n)) {
            note = told_once(src, CT_SEEN, CT_SEEN ".tmp") ? 0 : N_("Theme file can't be used");
        } else {
            unlink(CT_SEEN);
            /* the same bytes are not written again each mount */
            if (!file_holds(CT_DST, b, n, CT_MAX) && !file_holds(CT_BAD, b, n, CT_MAX)) {
                if (blob_io(CT_DST, CT_DST ".tmp", b, n, 1))
                    unlink(CT_BAD), unlink(CT_TRY), theme_unpick(),
                        note = N_("Theme saved. Restart to apply");
                else
                    note = N_("Could not save theme");
            }
        }
        free(b);
    }
    if (note) ct.note = note;
}

/* The words of text's last "key WORDS" line (key with its space) that ends in an LF, or a CR and
 * its LF, into to: 1 when they are as card_words takes them and fewer than max bytes, else 0 and
 * to "" (no such line, or the last one is out of shape). A text cut short keeps only its whole
 * lines. */
int card_theme_words(const char *text, const char *key, char *to, unsigned max) {
    unsigned k = strlen(key);
    int ok = 0;
    *to = 0;
    for (const char *q = text, *e; *q; q = e + 1) {
        for (e = q; *e != '\n'; ++e)
            if (!*e) return ok;
        if (strncmp(q, key, k)) continue;
        /* Layout rules can follow the first-pick preset. */
        if (!strcmp(key, "playing ") &&
            (!strncmp(q + k, "lock ", 5) || !strncmp(q + k, "icons ", 6) ||
             !strncmp(q + k, "bar ", 4) || !strncmp(q + k, "slide ", 6) ||
             !strncmp(q + k, "state ", 6) || line(q + k, "state")))
            continue;
        if (!strcmp(key, "home ") && !strncmp(q + k, "mark ", 5)) continue;
        if (!strcmp(key, "blur ") && (!strncmp(q + k, "dim ", 4) || line(q + k, "dim"))) continue;
        unsigned n = (unsigned)(e - q) - k - (e[-1] == '\r');
        ok = n < max && card_words(to, q + k, n);
        if (!ok) *to = 0;
    }
    return ok;
}
/* text (n bytes, read_all's) as an installed theme (theme_pick.c, and load's pick): whole, with a
 * name line (its words into name, CT_NAME bytes) and a base line naming a built-in theme that takes
 * a card theme's colours, in any case: that theme; else -1. */
int card_theme_head(char *text, unsigned n, char *name) {
    char base[CT_NAME];
    if (!whole(text, n) || !card_theme_words(text, "name ", name, CT_NAME)) return -1;
    if (card_theme_words(text, "base ", base, sizeof base))
        for (int t = 0; t < THEME_N; ++t)
            if (themes[t].card_colors && !strcasecmp(base, themes[t].name)) return t;
    return -1;
}
/* What Appearance → Theme ticks for this start: 2 the pick, 1 the Studio's copy (its look or
 * rules kept, as load left them), 0 the built-in. */
int card_theme_on(void) { return ct.store ? 2 : (look_used() | st.card_rules | card_home) != 0; }
/* The Theme row's: the pick's name, else the theme's. */
const char *card_theme_name(void) { return ct.store ? ct.name : tr(theme()->name); }
