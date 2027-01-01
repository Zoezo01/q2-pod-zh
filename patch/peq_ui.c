#include "peq.h"
#include "card_paths.h"
#include "card_sync.h"
#include "offsets.inc"

extern int stock_eq_trampoline(int mode);
int peq_chained __attribute__((
    section(".scratch"))); /* a peq_stock_eq since hciplayer connected: the filter is in */
/* DSP Panel remembers the last switch on this output. Off by itself names neither EQ. */
static int last_eq __attribute__((section(".scratch")));
static int panel_hold __attribute__((section(".scratch")));
/* All calls, including restored playback, instantiate the replacement even in bypass.
 * Afterwards the flag only drives the status-bar EQ icon (systembar_showface @0x545570): on
 * while 3EQ or PEQ is. */
int peq_stock_eq(int mode) {
    peq_chained = 1;
    g_equalizer_flag = 1;
    int result = stock_eq_trampoline(1);
    eq_state s;
    eq_load(&s);
    g_equalizer_flag = s.mode != EQ_OFF;
    if (s.mode) last_eq = s.mode;
    return result;
}

/* Off's comparison preamp belongs to the open page. Tell the player only
 * after the new level has reached the file it reads. */
static int end_comparison(int notify) {
    eq_state s;
    if (!eq_load(&s)) return 0;
    if (!s.hold) return 1;
    s.hold = 0;
    if (!eq_save(&s)) return 0;
    if (notify) peq_stock_eq(1);
    return 1;
}

/* path's state: 1 with what the file holds, -1 with eq_load's defaults when there is none or it
 * holds no record, 0 when it can't be read; one that stays unreadable is set aside at the third try
 * (blob_load). */
static int eq_read(const char *path, eq_state *s, unsigned *fails) {
    char raw[8 + sizeof *s];
    if (eq_load_from(path, s)) return 1;
    if (!blob_load(path, raw, sizeof raw, fails)) return 0;
    return eq_load_from(path, s) ? 1 : -1;
}

/* The saved state, for an edit to change and save whole, over a file that is missing or holds no
 * record too. 0 when it can't be read, so no edit is saved over the bands and gains in it.
 * ponytail: a page opened during such a fault shows the defaults, and an edit made on it once the
 * file reads again saves the ones it shows. */
static int eq_edit(eq_state *s) {
    static unsigned fails __attribute__((section(".scratch")));
    return eq_read(PEQ_ACTIVE, s, &fails);
}

/* Every EQ change goes through here: s saved, the stock switch's config key (boot instantiates
 * the filter only when it is set) written when on/off changes, and the player told. */
static int eq_notify(const eq_state *s) {
    int on = s->mode != EQ_OFF;
    int saved = on == g_equalizer_flag || !write_int_config(on, "PLAYSET", "EQFLAG");
    peq_stock_eq(1);
    return saved;
}
static int eq_commit(eq_state *s) {
    if (!eq_save(s)) return 0;
    eq_notify(s);
    return 1;
}

/* EQ off but its filter in the chain, for the visualizer's tap (visualizer.c): the switch's Off, so
 * a mode saved on while the stock flag is clear stays silent; nothing if that cannot be saved. */
void peq_attach(void) {
    eq_state s;
    eq_load(&s);
    if (s.mode == EQ_OFF || (s.mode = EQ_OFF, s.hold = 0, eq_save(&s))) peq_stock_eq(1);
}

enum {
    HOME,
    BAND,
    PRESETS,
    IMPORTS,
    SAVES,
    CONFIRM,
    DELETES,
    PICK,
    ADJUST,
    STOCKS,
    RENAMES,
    NAMING
};
/* clang-format off */
enum { BACK = 1000, APPLY, RESET, BYPASS, PER_OUTPUT, MENU, IMPORT, SAVE, ENABLE, TYPE, RAISE, LOWER, TYPED, CHANNEL, STEP,
       YES, CANCEL, DELETE, BALANCE, PREAMP, GAIN, STEREO_WIDTH, AUTO_BIAS, /* pickers in picks[] order */
       FREQUENCY, QUALITY, /* and these two the value menu */ KEYBOARD, STOCK, FILE_PREV, FILE_NEXT, RENAME, NAMED, IMPORT_ALL, EXPORT,
       OUTPUT_GAIN, CROSSFEED, SURROUND, UPDATE_PRESET, RETRY_OUTPUT, WIDTH_MODE, DYNAMICS, DSE_PRESET };
/* clang-format on */
#define FILE_PAGE 128
#define GRAPH_W (375 - 2 * PEQ_GRAPH_X)
#define ROW_X page_x()      /* the theme's text column, as coverflow.c's page rows */
#define TONE accent_tone(2) /* the light tone */
/* The page's two tabs: Simple, 3EQ's sliders (e3), and Advanced, the PEQ editor (ui.screen). */
enum { SIMPLE, ADVANCED };
static struct {
    widget_t *page, *view, *edit, *graph,
        *bar; /* bar: the title, which shows the tabs on the top screens */
    unsigned timer, keyboard_timer;
    int screen, band, step, count, previous, rendered, dirty, pick, adjust, tries;
    int capacity, file_page;
    int tab, tabs;   /* tabs: the wheel is on the tab bar, over Advanced's list */
    int channel;     /* the open band's channels as its switch turned it off; 0: none yet, Both */
    int from_simple; /* Simple's Presets adds saved files to STOCKS and plays a pick at once */
    double typed;
    peq_preset draft, candidate, named; /* named: the preset applied under applied's name */
    char (*names)[256];
    char destination[600], status[256]; /* status: a translated sentence and a file's name */
    char name[256],
        applied[256];        /* the draft's preset, and the active one's, when loaded from a file */
    float curve[2][GRAPH_W]; /* the left and right response, in graph rows */
    int drag;                /* the band a finger holds on the graph, + 1 (graph_touch) */
    int from_file, applied_file; /* a built-in and a saved file can have the same name */
    int recall;       /* apply the preset's output choices once, never on later band edits */
    int retry_output; /* Advanced can retry just the failed settings until the next action */
    widget_t *origin; /* Centre + Return's page, possibly the EQ page itself */
    int origin_tab;
} ui __attribute__((section(".scratch")));

static const int steps[] = { 1, 10, 100, 1000 };
/* Row i is first + step * i. Row 0 is Auto for Preamp and Keep current for both width pickers. */
static const struct {
    double first, step;
    int rows;
} picks[] = { { -12, 0.5, 49 },
              { 12.5, -0.5, 74 },
              { 24, -0.5, 97 },
              { 0, 1, WIDTH_STEPS + 1 },
              { 0, 1, BIAS_STEPS + 1 } };
/* Simple, 3EQ (docs/internals.md#3eq): Low, Mid and High, -6 to +6 dB in 0.5 dB steps, on a view
 * that e3_paint draws: the switch, Presets and Reset (R) under the tabs, then a slider per band
 * over a 0 dB line. The wheel moves between the tabs and the six; Centre flips the switch, opens
 * the saved and stock presets, resets, or takes a slider, whose gain the wheel then turns until
 * Centre or Return. A touch on a slider drags it. Edits are saved at most every E3_SAVE_MS, and at
 * once when an adjustment ends; the player hears them only while 3EQ is on, which turns PEQ off.
 * A preset picked from Presets plays as PEQ at once; taking a slider then turns 3EQ back on. */
#define E3_MAX 6
#define E3_BUTTONS 52 /* the switch, Presets and Reset, 40px high */
#define E3_SLIDERS 104
#define E3_SAVE_MS 250
enum { E3_TABS, E3_SWITCH, E3_PRESETS, E3_RESET, E3_LOW, E3_HIGH = E3_LOW + 2 };
/* The three buttons' x and width: Enabled and Presets wide, Reset a small R box. */
static const short e3_button[3][2] = { { 12, 140 }, { 161, 140 }, { 310, 53 } };
static struct {
    widget_t *view;
    unsigned save, press, press_at;
    int focus, adjusting, dragging, dirty, on, h;
    double gain[3];
    const char *status;
    int caption; /* status is eq_output_caption's: the first turn of the wheel clears it too */
} e3 __attribute__((section(".scratch")));

/* EQ per Output: PEQ_ACTIVE stays what plays, and owner names the output it was set on. When
 * another output takes over, the EQ goes to owner's file and the new output's comes back; a new
 * output keeps what plays. An open EQ page follows it (page_load). owner is on disk so an edit just
 * before power-off still goes to the right output. */
static char eq_owner[20] __attribute__((section(".scratch")));
#define OWNER EQ_OUTPUTS "/owner"
#define OWNER_NEXT OWNER ".next"
#define ACTIVE_NEXT PEQ_ACTIVE ".next"
static void eq_slot(char *path, unsigned n, const char *key) {
    snprintf(path, n, EQ_OUTPUTS "/%s", key);
}
/* Stage both records before replacing PEQ_ACTIVE. Its rename is the commit: with ACTIVE_NEXT
 * still there the old owner stands, without it OWNER_NEXT names what plays, even after an edit.
 * Finish or discard the pair before filing another output, including on the first pass at boot. */
static int owner_finish(void) {
    if (access(OWNER_NEXT, 0)) return *__errno_location() == 2;
    if (!access(ACTIVE_NEXT, 0)) {
        if (unlink(OWNER_NEXT)) return 0;
        unlink(ACTIVE_NEXT);
        return 1;
    }
    /* A cut or failed config write after the commit can leave the boot switch on the old
     * output. Restore it before peq_attach can save Off over the incoming curve. */
    eq_state s;
    if (*__errno_location() != 2 || !eq_load(&s)) return 0;
    unsigned char on = s.mode != EQ_OFF;
    g_equalizer_flag = on;
    if (config_value("PLAYSET", "EQFLAG", 2, !on) != on &&
        write_int_config(on, "PLAYSET", "EQFLAG"))
        return 0;
    return !rename(OWNER_NEXT, OWNER);
}
void peq_boot(void) {
    owner_finish();
    end_comparison(peq_chained);
}
static int owner_set(const char *key, const eq_state *change, int notify) {
    char file[sizeof eq_owner] = { 0 };
    snprintf(file, sizeof file, "%s", key);
    mkdir(EQ_OUTPUTS, 0700);
    if (change && !eq_save_to(ACTIVE_NEXT, change)) return 0;
    if (!peq_save_file(change ? OWNER_NEXT : OWNER, "Q2OWNER", file, sizeof file)) {
        if (change) unlink(ACTIVE_NEXT);
        return 0;
    }
    if (change && rename(ACTIVE_NEXT, PEQ_ACTIVE)) {
        if (!owner_finish()) eq_owner[0] = 0;
        return 0;
    }
    if (change && ((notify && !eq_notify(change)) || rename(OWNER_NEXT, OWNER)))
        eq_owner[0] = 0; /* owner_read will retry before using the old name */
    else
        memcpy(eq_owner, file, sizeof file);
    return 1;
}
static int owner_read(void) {
    if (eq_owner[0]) return 1;
    if (!owner_finish()) return 0;
    struct {
        char magic[8], key[sizeof eq_owner];
    } file = { { 0 }, { 0 } };
    void *f = fopen(OWNER, "rb");
    if (!f) return *__errno_location() == 2;
    unsigned n = fread(&file, 1, sizeof file, f);
    int bad = ferror(f);
    if (fclose(f) || bad) return 0;
    if (n == sizeof file && !memcmp(file.magic, "Q2OWNER", 8) && !file.key[sizeof file.key - 1])
        memcpy(eq_owner, file.key, sizeof eq_owner);
    return 1;
}
/* Bluetooth slots kept, a MAC's 17 characters naming them. */
static int eq_devices(void) {
    int n = 0;
    void *dir = opendir(EQ_OUTPUTS);
    if (!dir) return 0;
    struct dirent *entry;
    while ((entry = readdir(dir))) n += strlen(entry->d_name) == 17;
    closedir(dir);
    return n;
}
/* The bar's message as the EQ page opens: which output's EQ this is. */
static const char *eq_output_caption(void) {
    if (!pod_value(POD_EQ_OUTPUT)) return 0;
    owner_read();
    return !eq_owner[0]                 ? 0
           : !strcmp(eq_owner, "3.5mm") ? tr("EQ for 3.5 mm")
           : !strcmp(eq_owner, "4.4mm") ? tr("EQ for 4.4 mm")
           : !strcmp(eq_owner, "usb")   ? tr("EQ for USB")
                                        : tr("EQ for this Bluetooth device");
}
/* What plays, as now, into owner's file, if there is an owner. A PEQ_ACTIVE that exists but can't
 * be read isn't filed over a good slot. 0 if the file can't be saved. */
static int eq_file(eq_state *now) {
    char from[256];
    int readable = eq_load(now) || access(PEQ_ACTIVE, 0);
    now->hold = 0;
    if (!eq_owner[0] || !readable) return 1;
    /* ponytail: past EQ_DEVICES a new headset plays and edits the current EQ, unremembered;
     * a forgotten device's slot stays, so re-pairing brings its EQ back. Eviction would need a
     * last-used date per slot. */
    eq_slot(from, sizeof from, eq_owner);
    if (strlen(eq_owner) == 17 && access(from, 0) && eq_devices() >= EQ_DEVICES) return 1;
    mkdir(EQ_OUTPUTS, 0700);
    return eq_save_to(from, now);
}
/* Turned off: the output keeps its latest EQ, and what plays from here on belongs to none. Simple
 * can't hold unsaved gains here: the row is on Advanced, and tab_to won't leave them behind. */
void eq_output_forget(void) {
    eq_state now;
    if (owner_read()) eq_file(&now);
    unlink(OWNER_NEXT);
    unlink(OWNER);
    eq_owner[0] = 0;
}
static void e3_done(void);
static void page_load(void);
static int render(const void *unused);
/* A keyboard's up (ui.edit): a render would close it, and those screens edit only the draft, so
 * nothing can be filed wrongly while the swap waits. ponytail: left up under another page, the old
 * output's EQ plays until it closes; the rebuild would have to keep the typing to do better. */
void eq_output(const char *key) {
    if (ui.edit) return;
    if (!owner_read() || !strcmp(key, eq_owner)) return;
    eq_state now, next;
    char to[256];
    static unsigned fails __attribute__((section(".scratch"))); /* a slot's reads, in a row */
    e3_done();
    if (e3.dirty) return; /* kept for the next pass: nothing is lost */
    /* A slot that can't be read waits too: taken for none, the next swap would file over it. */
    eq_slot(to, sizeof to, key);
    int slot = eq_read(to, &next, &fails);
    if (!slot) return;
    fails = 0;
    if (ui.page) end_comparison(1); /* the page's own: Off to Off below tells the player nothing */
    if (!sound_eq_close() || !eq_file(&now)) return;
    if (slot < 0) next = now;
    /* Off to Off is silent, so the filter stays out of the chain (peq_chain may still want it). */
    /* NOLINTNEXTLINE(bugprone-suspicious-memory-comparison): no padding; any changed bit saves */
    int changed = memcmp(&next, &now, sizeof next);
    if (!owner_set(key, changed ? &next : 0, now.mode != EQ_OFF || next.mode != EQ_OFF)) return;
    last_eq = next.mode;
    if (ui.page) {
        page_load();
        if (!ui.timer) ui.timer = timer_add(render, 0, 1);
    }
}

static int action(void *ctx, event_t *event);

/* A row: the caption on the left, white or, for display-only rows and off bands (DIM), grey, and
 * the value, if any, in grey against the right edge, or left of stock's list_into chevron on a row
 * that opens a screen or picker (INTO: coverflow.c's row_into). Returns the last label, the
 * value's if any. Rows start under the graph where it heads the list. */
enum { DIM = 1, INTO = 2, SMALL = 4, LONG = 8, NAME = 16 };
/* The curve's height in the list: whole rows of the theme's, so whole rows fill it at either
 * end. */
static int graph_head(void) {
    int rh = page_h(48);
    return (PEQ_GRAPH_H + rh - 1) / rh * rh;
}
/* A label with too long a text for the theme's row font: the row style's 20 px. Returns it. */
static widget_t *fit(widget_t *label) {
    widget_set_prop_int(label, "style:normal:font_size", 20);
    return label;
}
/* LONG: a value of any length (a file's name), in stock's right-aligned ellipsis label
 * (settings.c's list_value), grey beside the chevron. It stops short of the caption at x 130,
 * past "Presets" in the widest row font, Classic's 27 px (ends at x 118). Stock's label keeps 2 px
 * each side; none on the right ends a name that fits where the row's other values do. Stock draws a
 * cut one from the label's left, so it can end up to a letter short of them, and scrolls it while
 * the row is selected (only_focus: the marquee's). ponytail: a fixed column, not the caption's
 * measured width, so a theme with a wider row font has to move it. */
static widget_t *long_value(widget_t *item, const char *value, int rh, int x, int end) {
    widget_t *label = hscroll_label_create(item, x, 0, end - x, rh);
    widget_use_style(label, "s_scrlabel_white20r");
    widget_set_prop_int(label, "style:normal:text_color", (int)CF_GREY);
    widget_set_prop_int(label, "style:normal:margin_right", 0);
    hscroll_label_set_only_focus(label, 1);
    hscroll_label_set_ellipses(label, 1);
    widget_set_text_utf8(label, value);
    theme_font(label, ROLE_TITLE, FONT_ROW);
    return fit(label);
}
static widget_t *row_dim(widget_t *view, int index, const char *text, const char *value, int id,
                         int flags) {
    int rh = page_h(48);
    widget_t *item = list_item_create(view, 0, (ui.graph ? graph_head() : 0) + index * rh, 375, rh),
             *label = 0;
    widget_use_style(item, "s_listitem_black");
    /* Both columns can be long in translation. Let each scroll within its half on focus. */
    int option = ui.screen == SAVES && value && !(flags & LONG);
    if (option) flags |= NAME | LONG;
    for (int i = 0; i < 1 + (value && !(flags & LONG)); ++i) {
        if (flags & NAME) {
            /* a caption of any length (a file's name), in stock's ellipsis label as long_value's:
             * its 2 px each side put its text in the plain label's box */
            label = hscroll_label_create(item, ROW_X - 2, 0, 375 - 2 * ROW_X + 4, rh);
            widget_use_style(label, "s_scrlabel_white20l");
            hscroll_label_set_only_focus(label, 1);
            hscroll_label_set_ellipses(label, 1);
        } else {
            label = label_create(item, ROW_X, 0, 375 - 2 * ROW_X, rh);
            widget_use_style(label, "s_label_white20l");
        }
        if (i || flags & DIM || id < 0)
            widget_set_prop_int(label, "style:normal:text_color", (int)CF_GREY);
        if (i) widget_set_prop_str(label, "style:normal:text_align_h", "right");
        widget_set_text_utf8(label, i ? value : text);
        theme_font(label, ROLE_TITLE, FONT_ROW); /* by its text */
        if (!i && flags & SMALL) widget_set_prop_int(label, "style:normal:font_size", 16);
    }
    if (value && flags & LONG && !option) label = long_value(item, value, rh, 130, 316);
    if (flags & INTO) row_into(item, rh);
    if (option) {
        widget_resize(fit(label), 191 - ROW_X, rh);
        label = long_value(item, value, rh, 192, flags & INTO ? 316 : 375 - ROW_X);
    }
    widget_on(item, EVT_CLICK, action, (void *)(long)id);
    return label;
}
#define row(view, index, text, id) row_dim(view, index, text, 0, id, 0)

static float graph_y(double db) {
    if (db > PEQ_GRAPH_DB) db = PEQ_GRAPH_DB;
    if (db < -PEQ_GRAPH_DB) db = -PEQ_GRAPH_DB;
    return (float)((PEQ_PLOT_TOP + PEQ_PLOT_BOTTOM) / 2.0 -
                   db * (PEQ_PLOT_BOTTOM - PEQ_PLOT_TOP) / (2.0 * PEQ_GRAPH_DB));
}
static float graph_x(double f) {
    return (float)(PEQ_GRAPH_X + (GRAPH_W - 1) * log(f / 20) / log(1000));
}

/* The draft's response, one point a column, for peq_paint. */
static void curve(void) {
    peq_engine e;
    int ok = peq_compile(&ui.draft, 48000, &e);
    for (int x = 0; x < GRAPH_W; ++x) {
        double l = 1, r = 1;
        if (ok) peq_response(&e, 48000, 20 * pow(1000, x / (GRAPH_W - 1.0)), &l, &r);
        ui.curve[0][x] = graph_y(decibels(l));
        ui.curve[1][x] = graph_y(decibels(r));
    }
}

/* 3EQ's preamp is a saved number (its player keeps it), so it covers the standard PCM rates' Auto
 * instead of the current track's. shortcut: no bound for nonstandard rates. */
static double headroom(const peq_preset *p) {
    static const int rates[] = { 8000,  11025, 12000, 16000, 22050,  24000,  32000,  44100,
                                 48000, 64000, 88200, 96000, 176400, 192000, 352800, 384000 };
    static peq_preset cached;
    static int have_cache;
    static double gain;
    if (!peq_valid(p)) return p->preamp;
    /* NOLINTNEXTLINE(bugprone-suspicious-memory-comparison): no padding; a cache key by its bits */
    if (have_cache && !memcmp(p, &cached, sizeof(*p))) return gain;
    gain = 0;
    for (unsigned i = 0; i < sizeof(rates) / sizeof(*rates); ++i) {
        double g = peq_auto(p, rates[i]);
        if (g < gain) gain = g;
    }
    cached = *p;
    have_cache = 1;
    return gain;
}

/* PEQ's Auto at 44.1 and 48 kHz, for the Preamp row and its picker: the player's cut at those rates
 * (any other rate plays its own). Kept until a band changes, as preamp, balance and the switch move
 * none. */
static const double *autos(void) {
    static peq_preset key;
    static double cut[2];
    static int have;
    peq_preset p = ui.draft;
    p.preamp = p.balance = 0, p.bypass = p.automatic = 0;
    /* NOLINTNEXTLINE(bugprone-suspicious-memory-comparison): no padding; a cache key by its bits */
    if (!have || memcmp(&p, &key, sizeof(p))) {
        cut[0] = peq_auto(&p, 44100), cut[1] = peq_auto(&p, 48000);
        key = p, have = 1;
    }
    return cut;
}

static double *picked(void) {
    return (double *[]){ &ui.draft.balance, &ui.draft.preamp,
                         &ui.draft.bands[ui.band].gain }[ui.pick - BALANCE];
}

static int width_row(int pick) {
    int choice = pick == AUTO_BIAS ? preset_bias(&ui.candidate) : ui.candidate.width;
    if (!choice) return 0;
    return 1 + (pick == AUTO_BIAS ? BIAS_MAX + bias_points(choice - 1) : width_step(choice - 1));
}

/* Studio and Spatial still select Auto when Smart Width cycles back to Keep current. */
static void set_preset_width(int smart, int bias) {
    ui.candidate.width_mode = (unsigned char)smart;
    if (preset_auto(&ui.candidate)) ui.candidate.width_mode |= bias << PRESET_BIAS_SHIFT;
}

static void width_choice(char *text, unsigned size, int pick, int row) {
    if (!row)
        snprintf(text, size, "%s", tr("Keep current"));
    else if (pick == STEREO_WIDTH)
        snprintf(text, size, "%d%%", width_percent(width_id(row - 1)));
    else {
        int points = row - 1 - BIAS_MAX;
        snprintf(text, size, points > 0 ? "+%d" : "%d", points);
    }
}

/* The value menu's edit closed with new text: apply it if it is a number (clamped like
 * Raise/Lower), else restore it. */
static int typed(void *ctx, event_t *event) {
    if (!ui.edit) return 0;
    char s[16];
    if (widget_get_text_utf8(ui.edit, s, sizeof s)) s[0] = 0;
    if (peq_number(s, &ui.typed))
        action((void *)(long)TYPED, 0);
    else if (!ui.timer)
        ui.timer = timer_add(render, 0, 1); /* show the value again */
    return 0;
}

/* The rename edit's Done (EVT_IM_ACTION, and EVT_VALUE_CHANGED, which stock sends only for a
 * changed text) renames, once: Done sends both. */
static int named(void *ctx, event_t *event) {
    if (ui.edit && ui.screen == NAMING) action((void *)(long)NAMED, 0);
    return 0;
}

/* Open T9's "123" page and select the old value so the first key replaces it.
 * The keyboard may open after focus; look for it every 16 ms, up to 20 times. It is the input
 * method's own, for this edit: a lookup by name could find the last one while it still closes. */
static int numbers(const void *unused) {
    input_method_t *im = input_method();
    widget_t *kb = im && ui.edit && P(im, IM_WIDGET) == ui.edit ? P(im, IM_KEYBOARD) : 0;
    char s[16];
    if (kb) pages_set_active_by_name(widget_lookup(kb, "panel", 1), "symnum");
    if (kb && ui.edit && !widget_get_text_utf8(ui.edit, s, sizeof s))
        edit_set_select(ui.edit, 0, strlen(s));
    if (kb || ++ui.tries >= 20) {
        ui.keyboard_timer = 0;
        return 7;
    }
    return 8; /* RET_REPEAT */
}

static int focused(void *ctx, event_t *event) {
    stop_timer(&ui.keyboard_timer);
    ui.tries = 0;
    ui.keyboard_timer = timer_add(numbers, 0, 16);
    return 0;
}

/* Auto unless the preamp was picked (2): imports and presets or states from before 1.3.6 take it.
 */
static int on_auto(void) { return ui.draft.automatic != 2; }

/* A draft on Auto saves its 48 kHz cut, a fallback: the player works out its own for each rate. */
static void follow_auto(void) {
    if (on_auto()) ui.draft.automatic = 1, ui.draft.preamp = autos()[1];
}

/* The Preamp row's and the picker's Auto. */
static void auto_text(char *s, unsigned n) {
    snprintf(s, n, tr("Auto (44.1: %.1f / 48: %.1f)"), autos()[0], autos()[1]);
}

/* A Preamp pick sticks to the saved preset it was loaded from (its copy in PEQ_SAVED, never the
 * card's .txt); its bands and output choices stay as saved until Save. */
static void remember_preamp(void) {
    char path[600];
    peq_preset p;
    snprintf(path, sizeof(path), PEQ_SAVED "/%s.peq", ui.name);
    if (!ui.from_file || !peq_load(path, &p)) return;
    p.automatic = ui.draft.automatic, p.preamp = ui.draft.preamp;
    peq_save(path, &p, 1);
}

static int compare_names(const void *a, const void *b) { return strcmp(a, b); }

static int has_file_rows(void) {
    return ui.screen == PRESETS || ui.screen == IMPORTS || ui.screen == DELETES ||
           ui.screen == RENAMES || ui.from_simple;
}

static void list_files(const char *folder, const char *extension) {
    ui.count = 0;
    void *dir = opendir(folder);
    if (!dir) {
        snprintf(ui.status, sizeof(ui.status), "%s", tr("Folder missing or unavailable"));
        return;
    }
    struct dirent *entry;
    while ((entry = readdir(dir))) {
        const char *name = entry->d_name;
        unsigned n = strlen(name), e = strlen(extension);
        if (entry->d_type != 8 && entry->d_type != 0) continue;
        if (n <= e || n >= 256 || strcasecmp(name + n - e, extension)) continue;
        if (name[0] == '.' && name[1] == '_')
            continue; /* macOS's ._ copy beside each file: not a preset */
        if (ui.count == ui.capacity) {
            int capacity = ui.capacity ? ui.capacity * 2 : FILE_PAGE;
            void *names = calloc(capacity, 256);
            if (!names) {
                ui.count = 0;
                snprintf(ui.status, sizeof(ui.status), "%s",
                         tr("Out of memory; cannot list presets"));
                break;
            }
            if (ui.count) memcpy(names, ui.names, ui.count * 256);
            free(ui.names);
            ui.names = names;
            ui.capacity = capacity;
        }
        memcpy(ui.names[ui.count++], name, n + 1);
    }
    closedir(dir);
    if (ui.count) qsort(ui.names, ui.count, 256, compare_names);
    if (!ui.count && !ui.status[0] && !ui.from_simple)
        snprintf(ui.status, sizeof(ui.status), "%s", tr("No presets found"));
}

/* The import list's page, one file at a time as a single click does, but a name already saved is
 * skipped (peq_save without replace, never the confirm) and every file that cannot be read or
 * written is counted. It stops with the card's room: /mnt/data is also stock's library database.
 * First built by Travis Cole (kelp/q2-pod fe5b3210).
 * ponytail: the loop holds the UI thread for the page's writes, at most FILE_PAGE (128) files, each
 * a ~1 kB temp file, fsync and rename on the synchronous UBIFS mount, so the wheel is dead for the
 * page; ringnav_wdt_long gives it WDT_LONG_MS (15 min), where the plain WDT_MS (60 s) would
 * reboot at about 470 ms a file. A worker with a progress row would lift it. */
static void import_all(void) {
    ringnav_wdt_long();
    unsigned made = 0, kept = 0, bad = 0, start = ui.file_page * FILE_PAGE;
    int full = 0;
    mkdir(PEQ_SAVED, 0700);
    for (int i = 0; i < FILE_PAGE && start + i < (unsigned)ui.count; ++i) {
        char path[600];
        peq_error error;
        const char *name = ui.names[start + i];
        if (!card_room(PEQ_SAVED, 1, 0)) {
            full = 1;
            break;
        }
        snprintf(path, sizeof(path), PEQ_IMPORT "/%s", name);
        snprintf(ui.destination, sizeof(ui.destination), PEQ_SAVED "/%.*s.peq",
                 (int)strlen(name) - 4, name);
        int saved = peq_import_file(path, &ui.candidate, &error)
                        ? peq_save(ui.destination, &ui.candidate, 0)
                        : 0;
        if (saved == 1)
            ++made;
        else if (saved == 2)
            ++kept;
        else
            ++bad;
    }
    snprintf(ui.status, sizeof(ui.status), tr("Imported %u; %u already saved; %u failed%s"), made,
             kept, bad, full ? tr("; storage full") : "");
}

/* Every saved preset to the card's /EQ as the text Import reads back (peq_parse): the preamp, the
 * balance as a side's Preamp, and every band, an off one as OFF, under a Channel line where its
 * side changes. A name already on the card (FAT matches it case aside) is kept and counted; a
 * file is written under .tmp, renamed and synced under its name, so a failed write leaves none and
 * the card can come out once the page counts it. Numbers go to 15
 * significant digits (%.15g), so one that needs 16 or 17 comes back to 15 digits.
 * ponytail: Import makes every preamp Auto, so a picked one comes back as Auto with its value; the
 * loop holds the UI thread for every saved preset, a card write, fsync and rename each, with no
 * page limit as import_all's has: past WDT_LONG_MS (15 min) the watchdog reboots the Q2, the files
 * written kept. A worker would lift it. */
static void export_all(void) {
    ringnav_wdt_long();
    unsigned made = 0, kept = 0, bad = 0;
    list_files(PEQ_SAVED, ".peq");
    if (!ui.count) return; /* list_files said why */
    if (!card_mounted()) {
        snprintf(ui.status, sizeof(ui.status), "%s", tr("Folder missing or unavailable"));
        return;
    }
    mkdir(PEQ_IMPORT, 0777);
    for (int i = 0; i < ui.count; ++i) {
        char path[600], tmp[610], text[4096];
        const char *name = ui.names[i];
        peq_preset *p = &ui.candidate;
        snprintf(path, sizeof(path), PEQ_IMPORT "/%.*s.txt", (int)strlen(name) - 4, name);
        snprintf(tmp, sizeof(tmp), "%s.tmp", path);
        snprintf(ui.destination, sizeof(ui.destination), PEQ_SAVED "/%s", name);
        if (!access(path, 0)) {
            ++kept;
            continue;
        }
        if (*__errno_location() != 2 /* ENOENT */ || !peq_load(ui.destination, p)) {
            ++bad;
            continue;
        }
        int n = snprintf(text, sizeof(text), "Preamp: %.15g dB\n", p->preamp), side = 1;
        if (p->balance) { /* balance turns one side down: that side's own Preamp */
            side = p->balance > 0 ? 2 : 3;
            n += snprintf(text + n, sizeof(text) - n, "Channel: %s\nPreamp: %.15g dB\n",
                          side == 2 ? "L" : "R", -__builtin_fabs(p->balance));
        }
        for (int k = 0; k < p->count; ++k) {
            peq_band *b = &p->bands[k];
            if (b->enabled && b->enabled != side)
                n += snprintf(text + n, sizeof(text) - n, "Channel: %s\n",
                              (const char *[]){ 0, "all", "L", "R" }[side = b->enabled]);
            n += snprintf(
                text + n, sizeof(text) - n, "Filter: %s %s Fc %.15g Hz Gain %.15g dB Q %.15g\n",
                b->enabled ? "ON" : "OFF", (const char *[]){ "PK", "LSC", "HSC" }[b->type],
                b->frequency, b->gain, b->q);
        }
        if (blob_io(path, tmp, text, n, 1) && sync_file(path))
            ++made;
        else
            unlink(path), ++bad; /* never left half there: the next export keeps it */
    }
    if (made) sync_file(PEQ_IMPORT); /* its own entry in the card's root, when mkdir made it */
    snprintf(ui.status, sizeof(ui.status), tr("Exported %u; %u already there; %u failed"), made,
             kept, bad);
}

/* File name in ui.destination: sizeof skips PEQ_SAVED and its "/". */
static const char *destination_file(void) { return ui.destination + sizeof(PEQ_SAVED); }

/* On a case-insensitive volume the new spelling can already name the source. On internal
 * storage two such names can be separate presets. An unreadable identity proves nothing. */
static int same_preset(const char *from, const char *to) {
#ifdef PEQ_HOST
    struct stat a, b;
    return !stat(from, &a) && !stat(to, &b) && a.st_dev == b.st_dev && a.st_ino == b.st_ino;
#else
    unsigned a[40], b[40]; /* MIPS o32 stat: st_dev at 0, st_ino at 16 */
    return !__xstat(3, from, a) && !__xstat(3, to, b) && a[0] == b[0] && a[4] == b[4];
#endif
}

/* ui.destination (a saved preset's path) renamed to the edit's text, kept if that starts with a
 * dot, holds a character the card's FAT cannot, names another preset or is too long to read back
 * (stock's conversion leaves it empty, 0x72e130); an empty one, as Return's cancel leaves it
 * (search_key), goes back to the list. The editor's and the active preset's names follow it. */
static void rename_preset(void) {
    char text[256], to[600], old[256]; /* a whole name: list_files takes up to 255 bytes */
    const char *from = destination_file();
    const unsigned *wide = ui.edit ? widget_get_text(ui.edit) : 0;
    if (!ui.edit || widget_get_text_utf8(ui.edit, text, sizeof text)) text[0] = 0;
    int typed = wide && *wide;
    unsigned n = strlen(text);
    while (n && (text[n - 1] == ' ' || text[n - 1] == '.')) text[--n] = 0; /* FAT drops these */
    const char *t = text, *c;
    while (*t == ' ') ++t;
    for (c = t; *c; ++c) /* stops on a character FAT refuses */
        for (const char *bad = "/\\:*?\"<>|"; *bad; ++bad)
            if (*c == *bad) goto checked;
checked:
    snprintf(old, sizeof old, "%.*s", (int)strlen(from) - 4, from);
    ui.screen = PRESETS;
    if (!typed)
        ui.screen = RENAMES;
    else if (!*t || *t == '.' || *c)
        snprintf(ui.status, sizeof(ui.status), "%s", tr("Name not allowed; preset kept"));
    else if (!strcmp(t, old))
        return;
    else if (snprintf(to, sizeof to, PEQ_SAVED "/%s.peq", t),
             !card_absent(to) && (strcasecmp(t, old) || !same_preset(ui.destination, to)))
        snprintf(ui.status, sizeof(ui.status), "%s", tr("Name taken; preset kept"));
    else if (rename(ui.destination, to))
        snprintf(ui.status, sizeof(ui.status), "%s", tr("Rename failed; preset kept"));
    else {
        if (ui.from_file && !strcmp(ui.name, old)) snprintf(ui.name, sizeof(ui.name), "%s", t);
        if (ui.applied_file && !strcmp(ui.applied, old))
            snprintf(ui.applied, sizeof(ui.applied), "%s", t);
        snprintf(ui.status, sizeof(ui.status), tr("Renamed to %.100s"), t);
    }
}

/* Stock's genre presets, built in: reset_user_eq's table (modes 4-11), in dB over the ten default
 * bands. As with a saved preset, Advanced loads a draft and Simple plays it. Only the stock rows
 * translate the names: the editor keeps them English, as ui.name is a saved file's name too. */
static const char stock_names[][10] = { N_("Pop"),   N_("Rock"),  N_("Dance"),     N_("Blues"),
                                        N_("Metal"), N_("Vocal"), N_("Classical"), N_("Jazz") };
static const signed char stock_gains[][10] = {
    { 3, 1, 0, -2, -4, -4, -2, 0, 1, 2 }, { -2, 0, 2, 4, -2, -2, 0, 0, 4, 4 },
    { -2, 3, 4, 1, -2, -2, 0, 0, 4, 4 },  { -2, 0, 2, 1, 0, 0, 0, 0, -2, -4 },
    { -6, 0, 0, 0, 0, 0, 2, 0, 2, 0 },    { -4, 0, 2, 1, 0, 0, 0, 0, -4, -6 },
    { 0, 3, 3, 2, 0, 0, 0, 0, 1, 1 },     { 0, 0, 0, 2, 2, 2, 0, 1, 2, 2 },
};
#define STOCK_N (int)(sizeof(stock_names) / sizeof(*stock_names))

/* Simple shows files first, but keeps ids 0..STOCK_N-1 for the built-ins on every page. */
static int first_file_id(void) { return ui.from_simple ? STOCK_N : 0; }

/* A file name includes .peq, a stock name is already the caption. */
static void draft_source(const char *name, int file) {
    ui.from_file = file;
    ui.dirty = ui.recall = 1;
    snprintf(ui.name, sizeof(ui.name), "%.*s", (int)strlen(name) - (file ? 4 : 0), name);
}

/* Into the editor, not active: Apply is the activation step. */
static void load_draft(peq_preset *p, const char *name, int file) {
    p->bypass = ui.draft.bypass; /* ON/OFF is live state, not part of the edit */
    ui.draft = *p;
    follow_auto();
    draft_source(name, file);
    ui.screen = HOME;
    snprintf(ui.status, sizeof(ui.status), "%s",
             p->output_gain == 2 ? tr("Apply will select High gain")
                                 : tr("Preset loaded; choose Apply to activate"));
}

/* Search fits above T9's screen y=60 (page y=30), so opening the keyboard won't shift the page. */
widget_t *edit_create(widget_t *item) {
    widget_t *edit = widget_factory_create_widget(widget_factory(), "edit", item, 12, 2, 351, 26);
    static const char *const props[][2] = { { "keyboard", "kb_default_t9" },
                                            { "input_type", "text" },
                                            { "action_text", "done" },
                                            { "bg_color", "#2B2B2B" },
                                            { "border_color", "#2B2B2B00" },
                                            { "text_color", "#FFFFFF" },
                                            { "round_radius", "13" },
                                            { "margin_left", "12" },
                                            { "font_size", "22" } };
    static const char *const states[] = { "normal",  "focused", "empty", "empty_focus",
                                          "changed", "error",   "over",  "empty_over" };
    char name[48];
    for (unsigned i = 0; i < sizeof(props) / sizeof(props[0]); ++i) {
        if (i < 3) {
            widget_set_prop_str(edit, props[i][0], props[i][1]);
            continue;
        }
        for (unsigned j = 0; j < sizeof(states) / sizeof(states[0]); ++j) {
            snprintf(name, sizeof(name), "style:%s:%s", states[j], props[i][0]);
            widget_set_prop_str(edit, name, props[i][1]);
        }
    }
    widget_set_name(edit, EDIT_NAME);
    return edit;
}

static void save_candidate(int replace) {
    mkdir(PEQ_SAVED, 0700);
    int result = peq_save(ui.destination, &ui.candidate, replace);
    if (result == 2) {
        ui.previous = ui.screen;
        ui.screen = CONFIRM;
        return;
    }
    if (result && ui.screen == SAVES) {
        /* Return or a failed save leaves the draft alone. Apply can use a successful save now. */
        ui.draft.output_gain = ui.candidate.output_gain;
        ui.draft.crossfeed = ui.candidate.crossfeed;
        ui.draft.surround = ui.candidate.surround;
        ui.draft.room = ui.candidate.room;
        ui.draft.width = ui.candidate.width;
        ui.draft.width_mode = ui.candidate.width_mode;
        ui.draft.dynamics = ui.candidate.dynamics;
        draft_source(destination_file(), 1);
        ui.rendered = -1; /* show Update at the top after moving a Manual slot there */
    }
    snprintf(ui.status, sizeof(ui.status), "%s",
             result ? tr("Preset saved; active EQ unchanged")
                    : tr("Save failed; settings unchanged"));
}

/* The draft into the saved state under its name, playing if it shows On or on is set (Simple's
 * Presets; 3EQ goes off). The error to show, if any. */
static const char *apply(int on) {
    eq_state s;
    if (!eq_edit(&s)) return tr("Apply failed; active EQ unchanged");
    s.peq = ui.draft;
    /* Only named presets need these choices. Older readers of the active
     * and per-output EQ include these bytes in the Auto preamp word. */
    s.peq.room = s.peq.width_mode = s.peq.dynamics = 0;
    if (on) s.peq.bypass = s.hold = 0;
    if (!s.peq.bypass) s.mode = EQ_PEQ; /* the draft shows On only while PEQ plays */
    if (!eq_commit(&s)) return tr("Apply failed; active EQ unchanged");
    ui.draft.bypass = s.peq.bypass;
    memcpy(ui.applied, ui.name, sizeof(ui.name));
    ui.applied_file = ui.from_file;
    ui.named = ui.draft;
    const char *error = ui.recall ? eq_preset_output(&ui.draft) : 0;
    ui.dirty = ui.recall = 0;
    return error;
}

/* The panel and card apps both leave the editor open on its current tab. */
static int switch_eq(eq_state *s, int preset) {
    if (!eq_commit(s)) return 0;
    if (ui.page) {
        if (preset) ui.dirty = ui.channel = 0; /* another preset: none of the open band's */
        page_load();
        if (!ui.timer) ui.timer = timer_add(render, 0, 1);
    }
    return 1;
}

/* A card app's EQ (addon_eq.c): p, if not 0, into the PEQ and playing, as Apply from Simple's
 * Presets (3EQ goes off); else mode, EQ_PEQ or EQ_OFF, as Advanced's switch. An open EQ page
 * follows (page_load): p replaces the draft and its unapplied edits, which are the page's alone
 * (leaving it drops them too); the switch keeps them. Simple's gains are saved first, as a tab
 * change saves them. Nothing changes under a value's or a name's edit (ui.edit), as eq_output
 * waits for it: a render would close its keyboard, and its Done would edit the new draft. What
 * stopped it, else 0. */
const char *eq_set(const peq_preset *p, int mode) {
    eq_state s;
    if (ui.edit) return "The EQ page on the Q2 is editing a value";
    e3_done();
    if (e3.dirty) return "Couldn't save the EQ";
    if (!eq_edit(&s)) return "Couldn't save the EQ";
    if (p) s.peq = *p, s.peq.bypass = 0, mode = EQ_PEQ;
    s.mode = mode;
    s.hold = 0;
    return switch_eq(&s, p != 0) ? 0 : "Couldn't save the EQ";
}

static void load(eq_state *s);
static void e3_show(void);

/* Return on a screen under the main one: the screen it was opened from. 0 on the main one. */
static int step_back(void) {
    if (ui.screen == HOME) return 0;
    if (ui.screen == CONFIRM)
        ui.screen = ui.previous;
    else if (ui.screen == PICK)
        ui.screen = ui.pick == GAIN ? BAND : ui.pick >= STEREO_WIDTH ? SAVES : HOME;
    else if (ui.screen == ADJUST)
        ui.screen = BAND;
    else if (ui.screen == NAMING)
        ui.screen = RENAMES;
    else
        ui.screen = ui.from_simple || ui.screen == BAND || ui.screen == PRESETS ? HOME : PRESETS;
    return 1;
}

/* YES on a Confirm screen: the reset, the delete or the save it asked about. */
static void confirmed(void) {
    if (ui.previous == HOME) {
        /* The draft returns to peq_default; On/Off is live state, not part of the edit. */
        int bypass = ui.draft.bypass;
        peq_default(&ui.draft);
        ui.draft.bypass = bypass;
        follow_auto();
        ui.name[0] = 0;
        ui.from_file = ui.recall = 0;
        ui.dirty = 1;
        snprintf(ui.status, sizeof(ui.status), "%s", tr("Reset; choose Apply to activate"));
        ui.screen = HOME;
        return;
    }
    ui.screen = ui.previous;
    if (ui.screen != DELETES) save_candidate(1);
    /* Saved presets are copies; the active EQ and the editor draft are untouched. */
    else if (unlink(ui.destination))
        snprintf(ui.status, sizeof(ui.status), "%s", tr("Delete failed; preset kept"));
    else {
        char old[256];
        const char *file = destination_file();
        snprintf(old, sizeof old, "%.*s", (int)strlen(file) - 4, file);
        if (!strcmp(ui.name, old)) ui.from_file = 0;
        if (!strcmp(ui.applied, old)) ui.applied_file = 0;
        snprintf(ui.status, sizeof(ui.status), tr("Deleted %.100s; active EQ unchanged"), file);
    }
}

/* A list row (ids under 256), by the screen it is on: a band, a picked value, a stock preset, a
 * slot or a file. b: the open band. */
static void row_chosen(int id, peq_band *b) {
    int file = ui.file_page * FILE_PAGE + id - first_file_id();
    if (ui.screen == HOME && id < PEQ_BANDS) {
        ui.band = id;
        ui.channel = 0;
        ui.screen = BAND;
    } else if (ui.screen == PICK && id < picks[ui.pick - BALANCE].rows) {
        if (ui.pick >= STEREO_WIDTH) {
            if (ui.pick == AUTO_BIAS) {
                int bias = id ? bias_id(id - 1 - BIAS_MAX) + 1 : 0;
                set_preset_width(preset_smart(&ui.candidate), bias);
            } else
                ui.candidate.width = id ? (unsigned char)(width_id(id - 1) + 1) : 0;
            ui.screen = SAVES;
            return;
        }
        /* Preamp's Auto row: the band-edit cut, which later band edits then keep up to date. */
        *picked() = ui.pick == PREAMP && !id
                        ? autos()[1]
                        : picks[ui.pick - BALANCE].first + picks[ui.pick - BALANCE].step * id;
        if (ui.pick == PREAMP) ui.draft.automatic = id ? 2 : 1, remember_preamp();
        if (ui.pick == GAIN && !b->enabled)
            b->enabled = ui.channel ? ui.channel : 1; /* picking a gain is using the band */
        ui.dirty = 1;
        ui.screen = ui.pick == GAIN ? BAND : HOME;
    } else if (ui.screen == STOCKS && id < STOCK_N) {
        peq_preset p;
        peq_default(&p);
        for (int k = 0; k < 10; ++k)
            p.bands[k].enabled = (p.bands[k].gain = stock_gains[id][k]) != 0;
        p.automatic = 1; /* load_draft sets the preamp */
        load_draft(&p, stock_names[id], 0);
    } else if (ui.screen == SAVES && id < 10) {
        snprintf(ui.destination, sizeof(ui.destination), PEQ_SAVED "/Manual %02d.peq", id + 1);
        save_candidate(0);
    } else if (file < ui.count && ui.screen == IMPORTS) {
        char path[600];
        peq_error error;
        snprintf(path, sizeof(path), PEQ_IMPORT "/%s", ui.names[file]);
        if (!peq_import_file(path, &ui.candidate, &error))
            snprintf(ui.status, sizeof(ui.status), tr("Line %u: %s"), error.line,
                     tr(error.reason)); /* peq.c's reasons, marked N_ */
        else {
            unsigned n = strlen(ui.names[file]) - 4;
            snprintf(ui.destination, sizeof(ui.destination), PEQ_SAVED "/%.*s.peq", (int)n,
                     ui.names[file]);
            save_candidate(0);
        }
    } else if (file < ui.count && ui.screen == RENAMES) {
        snprintf(ui.destination, sizeof(ui.destination), PEQ_SAVED "/%s", ui.names[file]);
        ui.screen = NAMING;
    } else if (file < ui.count && ui.screen == DELETES) {
        snprintf(ui.destination, sizeof(ui.destination), PEQ_SAVED "/%s", ui.names[file]);
        ui.previous = DELETES;
        ui.screen = CONFIRM;
    } else if ((ui.screen == PRESETS || ui.from_simple) && file >= 0 && file < ui.count) {
        char path[600];
        snprintf(path, sizeof(path), PEQ_SAVED "/%s", ui.names[file]);
        peq_preset p;
        if (peq_load(path, &p))
            load_draft(&p, ui.names[file], 1);
        else
            snprintf(ui.status, sizeof(ui.status), "%s",
                     tr("Cannot read preset; settings unchanged"));
    }
}

static void preset_notice(widget_t *page) {
    char text[320];
    snprintf(text, sizeof text, "%s: %s%s", tr("EQ"), ui.applied_file ? ui.applied : tr(ui.applied),
             ui.applied_file ? ".peq" : "");
    shortcut_notice(page, text);
}

/* On the EQ page itself, render replaces all the children, so add the notice afterwards. */
static int preset_return(const void *unused) {
    render(0);
    preset_notice(ui.page);
    return 7;
}

static int action(void *ctx, event_t *event) {
    int id = (int)(long)ctx;
    if (id < 0) return 0; /* display-only rows */
    int screen = ui.screen;
    /* The centre button on the value row; no render, which would destroy the edit and close the
     * keyboard. */
    if (id == KEYBOARD) {
        widget_set_focused(ui.edit, 1);
        /* Done can close T9 while the edit stays focused; focus alone won't reopen it, nor send
         * EVT_FOCUS, so the number page and selection are asked for here too. */
        input_method_request(input_method(), ui.edit);
        focused(0, 0);
        return 0;
    }
    if (id == NAMED && ui.screen != NAMING)
        return 0; /* the row's click after the edit's blur renamed */
    if (id == RETRY_OUTPUT && !ui.retry_output) return 0; /* the output or draft changed */
    peq_band *b = &ui.draft.bands[ui.band];
    ui.status[0] = 0;
    ui.retry_output = 0;
    ui.tabs = 0;
    /* Band edits keep the preamp on Auto (just enough cut for the boosts) only if it was there. */
    int edit = (id >= ENABLE && id < STEP) || (id < 256 && ui.screen == PICK && ui.pick == GAIN);
    if (id == BACK) {
        if (!step_back()) {
            navigator_back();
            return 0;
        }
    } else if (id == MENU)
        ui.screen = PRESETS;
    else if (id == IMPORT)
        ui.screen = IMPORTS;
    else if (id == FILE_PREV || id == FILE_NEXT) {
        ui.file_page += id == FILE_NEXT ? 1 : -1;
        ui.rendered = -1;
    } else if (id == STOCK)
        ui.screen = STOCKS;
    else if (id == DELETE)
        ui.screen = DELETES;
    else if (id == RENAME)
        ui.screen = RENAMES;
    else if (id == NAMED)
        rename_preset();
    else if (id >= BALANCE && id <= AUTO_BIAS) {
        ui.pick = id;
        ui.screen = PICK;
    } else if (id == FREQUENCY || id == QUALITY) {
        ui.adjust = id;
        ui.screen = ADJUST;
    } else if (id == SAVE) {
        ui.candidate = ui.draft;
        ui.screen = SAVES;
    } else if (id == OUTPUT_GAIN)
        ui.candidate.output_gain = (ui.candidate.output_gain + 1) % 3;
    else if (id == CROSSFEED) {
        peq_preset *p = &ui.candidate;
        if (p->crossfeed < 2 || p->surround != SURROUND_ON + 1)
            p->crossfeed = (p->crossfeed + 1) % 5;
        if (p->surround > 1) p->surround = p->crossfeed > 1 ? SURROUND_PAUSED + 1 : SURROUND_ON + 1;
    } else if (id == SURROUND)
        ui.candidate.surround = ui.candidate.surround == SURROUND_PAUSED + 1
                                    ? SURROUND_ON + 1
                                    : (ui.candidate.surround + 1) % 3;
    else if (id == DSE_PRESET) {
        int room = ui.candidate.room - 1;
        ui.candidate.room = room == ROOM_DIRECT    ? ROOM_STUDIO + 1
                            : room == ROOM_STUDIO  ? ROOM_SPATIAL + 1
                            : room == ROOM_SPATIAL ? 0
                                                   : ROOM_DIRECT + 1;
        set_preset_width(preset_smart(&ui.candidate), preset_bias(&ui.candidate));
    } else if (id == WIDTH_MODE)
        set_preset_width((preset_smart(&ui.candidate) + 1) % (SMART_MODES + 1),
                         preset_bias(&ui.candidate));
    else if (id == DYNAMICS)
        ui.candidate.dynamics = (unsigned char)(next_dynamics(ui.candidate.dynamics - 1, 1) + 1);
    else if (id == UPDATE_PRESET) {
        snprintf(ui.destination, sizeof(ui.destination), PEQ_SAVED "/%s.peq", ui.name);
        save_candidate(0);
    } else if (id == BYPASS) {
        /* Takes effect at once and keeps unapplied band edits out of the active preset. On turns
         * 3EQ off. */
        eq_state s;
        int read = eq_edit(&s);
        s.mode = ui.draft.bypass ? EQ_PEQ : EQ_OFF;
        s.hold = 0;
        if (read && eq_commit(&s))
            ui.draft.bypass = s.mode != EQ_PEQ;
        else
            snprintf(ui.status, sizeof(ui.status), "%s", tr("Switch failed; EQ unchanged"));
    } else if (id == PER_OUTPUT) {
        if (!ringnav_eq_output_toggle())
            snprintf(ui.status, sizeof(ui.status), "%s", tr("Could not save setting"));
    } else if (id == ENABLE) {
        /* Off, then on again on the channels it had. ponytail: an off band's enabled holds no
         * channel, so leaving its screen or saving forgets them; a field of its own in peq_band
         * if that matters. */
        if (b->enabled) ui.channel = b->enabled;
        b->enabled = b->enabled ? 0 : ui.channel ? ui.channel : 1;
    } else if (id == TYPE)
        b->type = (b->type + 1) % 3;
    else if (id == CHANNEL && b->enabled)
        b->enabled = b->enabled % 3 + 1; /* both, left, right */
    else if (id == STEP)
        ui.step = (ui.step + 1) % 4;
    else if (id == RAISE || id == LOWER || id == TYPED) {
        int k = ui.adjust == QUALITY;
        double *value = k ? &b->q : &b->frequency, step = k ? 0.05 : steps[ui.step];
        *value = id == TYPED ? ui.typed : *value + (id == RAISE ? step : -step);
        if (*value < (k ? 0.1 : 20)) *value = k ? 0.1 : 20;
        if (*value > (k ? 10 : 20000)) *value = k ? 10 : 20000;
    } else if (id == APPLY || id == RETRY_OUTPUT) {
        const char *error = id == APPLY ? apply(0) : eq_preset_output(&ui.draft);
        ui.retry_output = error && !ui.dirty; /* the EQ itself was saved */
        snprintf(ui.status, sizeof(ui.status), "%s", error ? error : tr("Applied"));
    } else if (id == RESET) {
        ui.previous = HOME; /* asks first: the unsaved band edits cannot be got back */
        ui.screen = CONFIRM;
    } else if (id == YES)
        confirmed();
    else if (id == CANCEL)
        ui.screen = ui.previous;
    else if (id == IMPORT_ALL)
        import_all();
    else if (id == EXPORT)
        export_all();
    else if (id < 256)
        row_chosen(id, b);
    if (edit) { /* ENABLE, TYPE, RAISE, LOWER, TYPED, CHANNEL and a picked gain */
        ui.dirty = 1;
        follow_auto();
    }
    /* Simple's Presets: Back to Advanced's main screen returns to Simple, and so does a pick
     * (load_draft), which plays at once. */
    if (ui.from_simple && ui.screen == HOME) {
        const char *error = id == BACK ? 0 : apply(1);
        if (ui.origin && error) {
            ui.dirty = 0;
            ui.screen = STOCKS;
            page_load();
            snprintf(ui.status, sizeof ui.status, "%s", error);
            if (!ui.timer) ui.timer = timer_add(render, 0, 1);
            return 0;
        }
        eq_state s;
        load(&s);
        ui.from_simple = 0;
        ui.tab = ui.origin ? ui.origin_tab : SIMPLE;
        ui.status[0] = 0;
        e3.status = error;
        if (ui.origin) {
            widget_t *origin = ui.origin;
            ui.origin = 0;
            if (origin != ui.page) {
                if (id != BACK) preset_notice(origin);
                navigator_back();
                return 0;
            }
            if (id != BACK) rearm(&ui.timer, preset_return, 1);
        } else
            e3.focus = E3_PRESETS;
    }
    if (screen != ui.screen) ui.file_page = 0;
    if (!ui.timer) ui.timer = timer_add(render, 0, 1);
    return 0;
}

static widget_t *bar(widget_t *page, int x, int w);
static int e3_touch(void *ctx, event_t *event);

/* The open screen's rows into view, rh high each: how many. fresh: the screen just opened; *offset:
 * 0 when the page of files it was on has gone. */
static int screen_rows(widget_t *view, int rh, int fresh, int *offset) {
    char text[sizeof ui.status], value[96]; /* value holds a translated Auto */
    int n = 0;
    static const char *const types[] = { N_("Peaking"), N_("Low shelf"), N_("High shelf") };
    /* No Back row: Return steps back on every screen (keyup). */
    if (ui.screen == HOME) {
        if (ui.retry_output)
            row(view, n++, tr("Retry preset settings"), RETRY_OUTPUT);
        else
            row(view, n++, ui.dirty ? tr("Apply changes") : tr("Nothing to apply"),
                ui.dirty ? APPLY : -1);
        row(view, n++, tr("Reset to defaults"), RESET);
        list_toggle(row(view, n++, "", BYPASS), tr("Enabled"), !ui.draft.bypass);
        list_toggle(row(view, n++, "", PER_OUTPUT), tr("EQ per Output"), pod_value(POD_EQ_OUTPUT));
        /* Balance turns one side down: R 1.0 dB is the left 1 dB quieter. */
        if (__builtin_fabs(ui.draft.balance) >= 0.05)
            snprintf(value, sizeof(value), "%s %.1f dB", ui.draft.balance > 0 ? "R" : "L",
                     __builtin_fabs(ui.draft.balance));
        else
            snprintf(value, sizeof(value), "%s", tr("Centre"));
        row_dim(view, n++, tr("Balance"), value, BALANCE, INTO);
        if (on_auto())
            auto_text(value, sizeof(value));
        else
            snprintf(value, sizeof(value), "%.1f dB", ui.draft.preamp);
        widget_t *shown = row_dim(view, n++, tr("Preamp"), value, PREAMP, INTO);
        /* At 20px two double-digit cuts overrun the iPod's 280px column beside the caption and
         * chevron; at 16 the longest, -60.0 at both, leaves 6px (the stock font's widths), and a
         * theme's row font, its caption wider, 4 at 15. */
        if (on_auto()) widget_set_prop_int(shown, "style:normal:font_size", rh == 48 ? 16 : 15);
        /* the draft's preset */
        row_dim(view, n++, tr("Presets"), ui.name[0] ? ui.name : 0, MENU, INTO | LONG);
        /* 16px band captions leave room for the gain and chevron, even at 20000 Hz on one channel.
         */
        for (int i = 0; i < PEQ_BANDS && (i < 10 || i <= ui.draft.count); ++i) {
            peq_band *b = &ui.draft.bands[i];
            snprintf(text, sizeof(text), "%d  %s %.0f Hz%s", i + 1, tr(types[b->type]),
                     b->frequency, (const char *[]){ "", "", " L", " R" }[b->enabled]);
            if (b->enabled)
                snprintf(value, sizeof(value), "%+.1f dB", b->gain);
            else
                snprintf(value, sizeof(value), "%s", tr("Off"));
            fit(row_dim(view, n++, text, value, i, (b->enabled ? 0 : DIM) | INTO | SMALL));
        }
    } else if (ui.screen == BAND) {
        peq_band *b = &ui.draft.bands[ui.band];
        /* Imported missing bands already have valid defaults from peq_default. */
        if (ui.draft.count <= ui.band) ui.draft.count = ui.band + 1;
        list_toggle(row(view, n++, "", ENABLE), tr("Band"), b->enabled);
        if (b->enabled)
            row_dim(view, n++, tr("Channels"),
                    (const char *[]){ 0, tr("Both"), tr("Left"), tr("Right") }[b->enabled], CHANNEL,
                    0);
        row_dim(view, n++, tr("Type"), tr(types[b->type]), TYPE, 0);
        snprintf(value, sizeof(value), "%.0f Hz", b->frequency);
        row_dim(view, n++, tr("Frequency"), value, FREQUENCY, INTO);
        snprintf(value, sizeof(value), "%+.1f dB", b->gain);
        row_dim(view, n++, tr("Gain"), value, GAIN, INTO);
        snprintf(value, sizeof(value), "%.2f", b->q);
        row_dim(view, n++, "Q", value, QUALITY, INTO);
    } else if (ui.screen == ADJUST) {
        /* Row 0 names the value; it and the centre button open the keyboard on the edit over the
         * title (below). */
        snprintf(text, sizeof(text),
                 ui.adjust == QUALITY ? tr("Band %d Q") : tr("Band %d Frequency (Hz)"),
                 ui.band + 1);
        row(view, n++, text, KEYBOARD);
        if (ui.adjust == QUALITY)
            snprintf(value, sizeof(value), "0.05");
        else
            snprintf(value, sizeof(value), "%d Hz", steps[ui.step]);
        row_dim(view, n++, tr("Raise"), value, RAISE, 0);
        row_dim(view, n++, tr("Lower"), value, LOWER, 0);
        if (ui.adjust != QUALITY) row_dim(view, n++, tr("Step"), value, STEP, 0);
    } else if (ui.screen == PICK) {
        for (int i = 0; i < picks[ui.pick - BALANCE].rows; ++i) {
            double v = picks[ui.pick - BALANCE].first + picks[ui.pick - BALANCE].step * i;
            if (ui.pick >= STEREO_WIDTH)
                width_choice(text, sizeof(text), ui.pick, i);
            else if (ui.pick == BALANCE && i == 24)
                snprintf(text, sizeof(text), "%s", tr("Centre"));
            else if (ui.pick == BALANCE) /* L 12.0 dB to R 12.0 dB */
                snprintf(text, sizeof(text), "%s %.1f dB", v < 0 ? "L" : "R", __builtin_fabs(v));
            else if (ui.pick == PREAMP && !i)
                auto_text(text, sizeof(text));
            else
                snprintf(text, sizeof(text), "%+.1f dB", v);
            widget_t *shown = row(view, n++, text, i);
            if (ui.pick == PREAMP && !i) fit(shown);
        }
    } else if (ui.screen ==
               NAMING) { /* the name in the edit over the title (below); the row is Done */
        row(view, n++, tr("Rename"), NAMED);
    } else if (ui.screen == CONFIRM && ui.previous == DELETES) {
        snprintf(text, sizeof(text), tr("Delete %.100s? Confirm"), destination_file());
        fit(row(view, n++, text, YES));
        row(view, n++, tr("Cancel"), CANCEL);
    } else if (ui.screen == CONFIRM && ui.previous == HOME) {
        fit(row(view, n++, tr("Reset all bands? Confirm"), YES));
        row(view, n++, tr("Cancel"), CANCEL);
    } else if (ui.screen == CONFIRM) {
        fit(row(view, n++, tr("Replace existing preset? Confirm"), YES));
        row(view, n++, tr("Cancel replacement"), CANCEL);
    } else if (ui.screen == SAVES) {
        /* Not tr("Low") and tr("High"), Simple's sliders: a translation says bass and treble.
         * Gain's words are stock's, Crossfeed's the ends of its Playback row's. */
        static const char *const levels[] = { N_("Crossfeed: Off"), N_("Crossfeed: Low"),
                                              N_("Crossfeed: Medium"), N_("Crossfeed: High") };
        unsigned gain = ui.candidate.output_gain, feed = ui.candidate.crossfeed;
        unsigned dse = ui.candidate.surround, room = ui.candidate.room;
        const char *level = feed > 1 && dse == SURROUND_ON + 1 ? tr("Paused")
                            : feed                             ? tr(levels[feed - 1])
                                                               : tr("Keep current");
        const char *end = feed ? strstr(level, ": ") : 0;
        row_dim(view, n++, tr("Output gain"),
                gain ? tr_key(gain == 1 ? "gain_low" : "gain_high") : tr("Keep current"),
                OUTPUT_GAIN, 0);
        row_dim(view, n++, tr("Crossfeed"), end ? end + 2 : level, CROSSFEED, 0);
        row_dim(view, n++, tr("DSE"),
                !dse                     ? tr("Keep current")
                : dse == 1               ? tr("Off")
                : dse == SURROUND_ON + 1 ? tr("On")
                                         : tr("Paused"),
                SURROUND, 0);
        row_dim(view, n++, tr("Presets"), room ? dse_preset_name(room - 1) : tr("Keep current"),
                DSE_PRESET, 0);
        width_choice(value, sizeof(value), STEREO_WIDTH, width_row(STEREO_WIDTH));
        row_dim(view, n++, tr("Stereo Width"), value, STEREO_WIDTH, INTO);
        unsigned mode = preset_smart(&ui.candidate), dynamics = ui.candidate.dynamics;
        row_dim(view, n++, tr("Smart Width"),
                mode ? smart_width_name(mode - 1) : tr("Keep current"), WIDTH_MODE, 0);
        if (preset_auto(&ui.candidate)) {
            width_choice(value, sizeof(value), AUTO_BIAS, width_row(AUTO_BIAS));
            row_dim(view, n++, tr("Auto Width Bias"), value, AUTO_BIAS, INTO);
        }
        row_dim(view, n++, tr("Dynamics"),
                dynamics ? dynamics_name(dynamics - 1) : tr("Keep current"), DYNAMICS, 0);
        if (ui.from_file) row_dim(view, n++, tr("Update"), ui.name, UPDATE_PRESET, LONG);
        for (int i = 0; i < 10; ++i) {
            snprintf(value, sizeof(value), "Manual %02d", i + 1);
            if (ui.from_file && !strcmp(value, ui.name)) continue; /* already offered as Update */
            snprintf(text, sizeof(text), tr("Save as Manual %02d"), i + 1);
            row(view, n++, text, i);
        }
    } else if (has_file_rows()) {
        if (ui.screen == PRESETS) {
            row_dim(view, n++, tr("Stock presets"), 0, STOCK, INTO);
            row_dim(view, n++, tr("Import from SD /EQ"), 0, IMPORT, INTO);
            row(view, n++, tr("Export to SD /EQ"), EXPORT);
            row_dim(view, n++, tr("Save editor preset"), 0, SAVE, INTO);
            row_dim(view, n++, tr("Rename a preset"), 0, RENAME, INTO);
            row_dim(view, n++, tr("Delete a preset"), 0, DELETE, INTO);
        }
        if (ui.screen != IMPORTS) mkdir(PEQ_SAVED, 0700); /* none saved yet: No presets found */
        list_files(ui.screen == IMPORTS ? PEQ_IMPORT : PEQ_SAVED,
                   ui.screen == IMPORTS ? ".txt" : ".peq");
        int last = ui.count ? (ui.count - 1) / FILE_PAGE : 0;
        if (ui.file_page < 0) ui.file_page = 0;
        if (ui.file_page > last) { /* the card lost the page's files: its last page, from the top */
            ui.file_page = last, *offset = 0;
            widget_set_prop_int(view, "_ringnav_index", 0); /* set above, from the page that went */
        }
        /* Import all is one tick up from the first file, so a stray Centre imports one file */
        if (fresh && ui.screen == IMPORTS && ui.count)
            widget_set_prop_int(view, "_ringnav_index", 1);
        if (ui.screen == IMPORTS && ui.count)
            row(view, n++, last ? tr("Import this page") : tr("Import all"), IMPORT_ALL);
        if (ui.file_page) row(view, n++, tr("Previous page"), FILE_PREV);
        if (ui.file_page < last) row(view, n++, tr("Next page"), FILE_NEXT);
        for (int i = 0, start = ui.file_page * FILE_PAGE; i < FILE_PAGE && start + i < ui.count;
             ++i)
            row_dim(view, n++, ui.names[start + i], 0, first_file_id() + i, NAME);
    }
    if (ui.screen == STOCKS)
        for (int i = 0; i < STOCK_N; ++i) row(view, n++, tr(stock_names[i]), i);
    return n;
}

/* The title bar's words: a message until the next action, else the screen's name, "" on the main
 * one. */
static void title_text(char *text, unsigned size) {
    text[0] = 0;
    if (ui.status[0])
        snprintf(text, size, "%s", ui.status);
    else if (ui.screen == CONFIRM && ui.previous == HOME)
        snprintf(text, size, "%s", tr("Reset to defaults"));
    else if (ui.screen == SAVES)
        snprintf(text, size, "%s", tr("Save editor preset"));
    else if (ui.screen == BAND)
        snprintf(text, size, tr("Band %d"), ui.band + 1);
    else if (ui.screen == PICK && ui.pick == GAIN)
        snprintf(text, size, tr("Band %d Gain"), ui.band + 1);
    else if (ui.screen == PICK && ui.pick == STEREO_WIDTH)
        snprintf(text, size, "%s", tr("Stereo Width"));
    else if (ui.screen == PICK && ui.pick == AUTO_BIAS)
        snprintf(text, size, "%s", tr("Auto Width Bias"));
    else if (ui.screen == PICK)
        snprintf(text, size, "%s", ui.pick == PREAMP ? tr("Preamp") : tr("Balance"));
    else if (has_file_rows() && ui.count > FILE_PAGE)
        snprintf(text, size, tr("Presets %d/%d"), ui.file_page + 1, (ui.count - 1) / FILE_PAGE + 1);
    else if (ui.screen != HOME && ui.screen != ADJUST && ui.screen != NAMING)
        snprintf(text, size, "%s", tr("Presets"));
}

/* The value or name in an edit over the title, after it so a tap reaches the edit, as the
 * search fields': its bottom (page y 28) clears T9's top (page y 30), so the keyboard neither
 * covers it nor moves the page. Under T9, as row 0, it showed nothing the user typed and lost
 * the keys. Action text "done": stock edit_on_event acts on the keyboard's OK only for "done"
 * (close the keyboard, then EVT_VALUE_CHANGED) or "next". Text input: typed() validates on
 * Done, as stock's numeric edit rewrites unfinished decimals. */
static void edit_open(void) {
    peq_band *b = &ui.draft.bands[ui.band];
    char s[256]; /* a whole name, as rename_preset reads it */
    ui.edit = edit_create(ui.page);
    if (ui.screen == NAMING)
        snprintf(s, sizeof s, "%.*s", (int)strlen(destination_file()) - 4, destination_file());
    else
        snprintf(s, sizeof s, ui.adjust == QUALITY ? "%.2f" : "%.0f",
                 ui.adjust == QUALITY ? b->q : b->frequency);
    widget_set_text_utf8(ui.edit, s);
    widget_on(ui.edit, EVT_VALUE_CHANGED, ui.screen == NAMING ? named : typed, 0);
    if (ui.screen == ADJUST)
        widget_on(ui.edit, EVT_FOCUS, focused, 0);
    else {
        /* The name opens with the keyboard up and the cursor where stock's text setter leaves
         * it, at the end (0x62afd8). Stock's focus otherwise selects it all (an idle,
         * 0x6263a0), so a key replaced the name. Done confirms an unchanged name too. */
        widget_set_prop_int(ui.edit, "select_none_when_focused", 1);
        widget_on(ui.edit, EVT_IM_ACTION, named, 0);
        widget_set_focused(ui.edit, 1);
    }
}

static int render(const void *unused) {
    ui.timer = 0;
    if (!ui.page) return 7;
    stop_timer(&ui.keyboard_timer);
    /* Release T9 before replacing its editing target, as the search fields do. */
    if (ui.edit) {
        ui.edit = 0; /* Ignore blur callbacks from the field being replaced. */
        input_method_request(input_method(), 0);
    }
    if (ui.tab == SIMPLE) { /* the sliders' view, under the tabs */
        ui.view = ui.graph = ui.edit = 0;
        ui.rendered = -1;
        widget_destroy_children(ui.page);
        e3.view = widget_factory_create_widget(widget_factory(), "view", ui.page, 0, 0, 375, e3.h);
        widget_on(e3.view, EVT_POINTER_DOWN, e3_touch, 0);
        ui.bar = bar(ui.page, 0, 375);
        e3_show();
        return 7;
    }
    e3.view = 0;
    int selection = 0, offset = 0;
    int height = widget_get_prop_int(ui.page, "h", 320),
        graph = ui.screen == HOME || ui.screen == BAND;
    int head = graph * graph_head(), rh = page_h(48);
    /* Whole rows only, so the last row is never clipped. */
    int rows = (height - 48) / rh * rh;
    int fresh = !(ui.view && ui.rendered == ui.screen),
        reset_back = ui.screen == HOME && ui.rendered == CONFIRM && ui.previous == HOME;
    if (!fresh) {
        selection = widget_get_prop_int(ui.view, "_ringnav_index", 0);
        offset = widget_get_prop_int(ui.view, "yoffset", 0);
    } else if (ui.screen ==
               PICK) { /* opens on the nearest row to the current value (Auto if on it), centred */
        int last = picks[ui.pick - BALANCE].rows - 1;
        double v = ui.pick >= STEREO_WIDTH ? width_row(ui.pick) : *picked();
        double r = (v - picks[ui.pick - BALANCE].first) / picks[ui.pick - BALANCE].step + 0.5;
        selection = r < 0 ? 0 : r > last ? last : (int)r;
        if (ui.pick == PREAMP && on_auto())
            selection = 0;
        else if (ui.pick == PREAMP && !selection)
            selection = 1;
        offset = selection * rh - (rows - rh) / 2;
        /* clang-format off */
        offset = offset < 0 ? 0 : offset > (last + 1) * rh - rows ? (last + 1) * rh - rows : offset;
        /* clang-format on */
    } else if (ui.screen == SAVES && ui.rendered == PICK) {
        selection = ui.pick == AUTO_BIAS ? 6 : 4;
        if ((selection + 1) * rh > rows) offset = (selection + 1) * rh - rows;
    } else if (ui.screen == CONFIRM) {
        /* Cancel, as every confirm opens: a second Centre deletes or replaces nothing */
        selection = 1;
    }
    if (reset_back) selection = 1; /* the Reset to defaults row, where the user was */
    ui.rendered = ui.screen;
    ui.edit = 0;
    widget_destroy_children(ui.page);
    /* No item_height: stock's layout (0x601434) would give the graph a row's height; the rows are
     * the theme's high themselves. */
    widget_t *list = list_view_create(ui.page, 0, 48, 375, rows);
    /* The theme's default list_view is a light card; stock pages paint theirs black inline. */
    widget_set_prop_int(list, "style:normal:bg_color", (int)0xff000000u);
    widget_set_prop_int(list, "style:normal:border_color", 0);
    widget_t *view = scroll_view_create(list, 0, 0, 375, rows);
    ui.view = view;
    widget_set_prop_int(view, "yslidable", 1);
    widget_set_prop_int(view, "xslidable", 0);
    widget_set_prop_int(view, "_ringnav_index", ui.tabs && ui.screen == HOME ? -1 : selection);
    /* The graph heads the list and scrolls off with it. It takes no click, so ringnav's rows, row 0
     * first, are the ones under it; peq_paint draws it from its own paint, inside the list's clip.
     * A press on a band's ring drags its gain (graph_touch).
     */
    ui.drag = 0; /* a new view, which scrolls */
    ui.graph =
        graph ? widget_factory_create_widget(widget_factory(), "view", view, 0, 0, 375, head) : 0;
    if (graph) {
        curve();
        widget_on(ui.graph, EVT_POINTER_DOWN, e3_touch, 0);
        widget_on(ui.graph, EVT_POINTER_ABORT, e3_touch, 0);
    }
    int n = screen_rows(view, rh, fresh, &offset);
    widget_set_prop_int(view, "virtual_h", head + n * rh);
    /* ringnav keeps the selection above on a view whose row count it already knows. */
    if (ui.screen == PICK || ui.screen == CONFIRM || (ui.screen == SAVES && selection) ||
        reset_back)
        widget_set_prop_int(view, "_ringnav_count", n);
    if (head + n * rh <
        rows) { /* short lists: shrink so the list's white background never shows below the rows */
        widget_resize(list, 375, head + n * rh);
        widget_resize(view, 375, head + n * rh);
    }
    scroll_view_set_offset(view, 0, offset);
    /* A message takes the title bar until the next action, so it never shrinks the list; on the
     * main screen the bar otherwise shows the tabs (peq_paint). */
    widget_t *title = ui.screen == HOME ? bar(ui.page, 0, 375) : bar(ui.page, 8, 359);
    ui.bar = ui.screen == HOME ? title : 0;
    char text[sizeof ui.status];
    title_text(text, sizeof text);
    widget_set_text_utf8(title, text);
    if (ui.screen == ADJUST || ui.screen == NAMING) edit_open();
    widget_invalidate_force(ui.page, 0);
    return 7; /* RET_REMOVE */
}

/* 0xRRGGBB and an alpha to a color_t, whose bytes are r, g, b, a. */
unsigned rgba(unsigned c, unsigned a) { return a << 24 | (c & 255) << 16 | (c & 0xff00) | c >> 16; }

/* UTF-8 s centred in x, y, w, h (draw_centred); a stray continuation byte is drawn as itself. */
void caption(canvas_t *canvas, const char *s, int x, int y, int w, int h, unsigned px,
             unsigned color) {
    unsigned wide[32], n = 0;
    for (const unsigned char *p = (const unsigned char *)s; *p && n < 32; ++n) {
        unsigned c = *p++;
        if (c >= 0xc0) {
            int k = c >= 0xf0 ? 3 : c >= 0xe0 ? 2 : 1;
            for (c &= 0x3f >> k; k-- && (*p & 0xc0) == 0x80;) c = c << 6 | (*p++ & 63);
        }
        wide[n] = c;
    }
    int r[4] = { x, y, w, h };
    draw_centred(canvas, wide, n, r, px, color);
}

static void path(vgcanvas_t *vg, const float *y) {
    vgcanvas_begin_path(vg);
    vgcanvas_move_to(vg, PEQ_GRAPH_X, y[0]);
    for (int x = 1; x < GRAPH_W; ++x) vgcanvas_line_to(vg, PEQ_GRAPH_X + x, y[x]);
}

static void e3_box(canvas_t *canvas, int x, int y, int w, int h, unsigned rgb) {
    canvas_set_fill_color(canvas, rgba(rgb, 255));
    canvas_fill_rect(canvas, x, y, w, h);
}

/* The graph view (ringnav_paint, after stock): a faint grid at 0, +-6 and +-12 dB and 100 Hz, 1 kHz
 * and 10 kHz, labelled in grey; the response as a 2px line in the accent's light tone,
 * fading to clear toward 0 dB, the other channel's dimmer when the two differ; a ring on each
 * band in use, the edited band's larger and filled. Off: the line alone, grey. */
static void e3_paint(canvas_t *canvas), tabs_paint(canvas_t *canvas);
void peq_paint(widget_t *w, canvas_t *canvas) {
    if (w && w == e3.view && P(canvas, CANVAS_LCD)) e3_paint(canvas);
    if (w && w == ui.bar && P(canvas, CANVAS_LCD)) tabs_paint(canvas);
    if (!w || w != ui.graph || !P(canvas, CANVAS_LCD)) return;
    static const int lines[] = { 0, 6, -6, 12, -12 }, ticks[] = { 100, 1000, 10000 };
    static const char *const labels[] = { "100", "1k", "10k" };
    unsigned fill = (unsigned)I(P(canvas, CANVAS_LCD), LCD_FILL_COLOR);
    unsigned tone = ui.draft.bypass ? 0x666666 : TONE;
    float zero = graph_y(0);
    for (int i = 0; i < 5; ++i)
        e3_box(canvas, PEQ_GRAPH_X, (int)graph_y(lines[i]), GRAPH_W, 1, i ? 0x262626 : 0x4a4a4a);
    for (int i = 0; i < 3; ++i) {
        int x = (int)graph_x(ticks[i]);
        e3_box(canvas, x, PEQ_PLOT_TOP, 1, PEQ_PLOT_BOTTOM - PEQ_PLOT_TOP, 0x262626);
        caption(canvas, labels[i], x - 16, PEQ_PLOT_BOTTOM + 2, 32,
                PEQ_GRAPH_H - PEQ_PLOT_BOTTOM - 2, 12, CF_GREY);
    }
    stock_canvas_set_fill_color(canvas, fill);
    vgcanvas_t *vg = canvas_get_vgcanvas(canvas);
    if (!vg) return;
    int split = 0;
    for (int x = 0; x < GRAPH_W; ++x)
        split |= __builtin_fabsf(ui.curve[0][x] - ui.curve[1][x]) > 0.25f;
    vgcanvas_save(vg);
    vgcanvas_translate(vg, (float)I(canvas, CANVAS_X), (float)I(canvas, CANVAS_Y));
    if (!ui.draft.bypass) /* one path, two fills: each gradient is clear beyond 0 dB on its side */
        for (int side = 0; side < 2; ++side) {
            path(vg, ui.curve[0]);
            vgcanvas_line_to(vg, PEQ_GRAPH_X + GRAPH_W - 1, zero);
            vgcanvas_line_to(vg, PEQ_GRAPH_X, zero);
            vgcanvas_close_path(vg);
            vgcanvas_set_fill_linear_gradient(vg, 0, side ? PEQ_PLOT_BOTTOM : PEQ_PLOT_TOP, 0, zero,
                                              rgba(tone, 0x90), rgba(tone, 0));
            vgcanvas_fill(vg);
        }
    vgcanvas_set_line_width(vg, 2);
    for (int ch = split; ch >= 0; --ch) {
        path(vg, ui.curve[ch]);
        vgcanvas_set_stroke_color(vg, rgba(tone, ch ? 0x80 : 0xff));
        vgcanvas_stroke(vg);
    }
    for (int i = 0; i < ui.draft.count; ++i) {
        const peq_band *b = &ui.draft.bands[i];
        int edited = ui.screen == BAND && i == ui.band;
        if (!b->enabled && !edited) continue;
        vgcanvas_begin_path(vg);
        vgcanvas_arc(vg, graph_x(b->frequency), graph_y(b->gain), edited ? 5 : 3.5f, 0, 6.2831853f,
                     0);
        vgcanvas_set_fill_color(vg, rgba(edited ? tone : 0, 255));
        vgcanvas_fill(vg);
        vgcanvas_set_stroke_color(vg, rgba(edited ? 0xffffff : tone, 255));
        vgcanvas_stroke(vg);
    }
    vgcanvas_restore(vg);
}

/* Replaces the stock page's on_common_keyup: Return steps back one screen; on Simple it ends an
 * adjustment, else leaves. */
static int keyup(void *ctx, event_t *event) {
    if (I(event, EVENT_KEY) != KEY_RETURN) return 0;
    if (ui.tab == ADVANCED)
        action((void *)(long)BACK, ctx);
    else if (e3.adjusting) {
        e3_done();
        e3_show();
    } else
        navigator_back();
    return 11; /* RET_STOP */
}

static int e3_flush(void);
/* Leaving saves what Simple has unsaved and lets go of its Off comparison's held preamp; ctx is the
 * page. Another page's destroy (one peq_page_replace let go, coming after its successor's init)
 * leaves the open page's state alone. */
static int closed(void *ctx, event_t *event) {
    if (ctx != ui.page) return 0;
    stop_timer(&e3.press);
    e3_flush();
    end_comparison(1);
    memset(&e3, 0, sizeof e3);
    if (ui.from_simple) ui.tab = ui.origin ? ui.origin_tab : SIMPLE;
    ui.from_simple = 0;
    ui.origin = 0;
    ui.bar = 0;
    stop_timer(&ui.timer);
    stop_timer(&ui.keyboard_timer);
    ui.page = 0;
    if (ui.edit) {
        ui.edit = 0;
        input_method_request(input_method(), 0);
    }
    ui.view = 0;
    ui.graph = 0;
    ui.drag = 0;
    free(ui.names);
    ui.names = 0;
    ui.capacity = ui.file_page = 0;
    return 0;
}

/* What plays, for both tabs: Simple's gains and switch, Advanced's switch. Boot instantiates the
 * filter only when the switch left PLAYSET/EQFLAG set; the flag then follows the mode
 * (peq_stock_eq), so a mode saved on with the flag clear is not playing. */
static void load(eq_state *s) {
    eq_load(s);
    e3.on = g_equalizer_flag && s->mode == EQ_3;
    for (int i = 0; i < 3; ++i) e3.gain[i] = s->eq3.bands[i].gain;
    ui.draft.bypass = !g_equalizer_flag || s->mode != EQ_PEQ;
}

/* The tab bar's tap, or Centre on it: the other tab, the wheel kept on the bar. Neither changes
 * what plays. */
static void tab_to(int tab) {
    if (tab == ui.tab) return;
    if (ui.tab == SIMPLE) {
        e3_done();
        if (e3.dirty) {
            e3_show();
            return;
        } /* keep unsaved gains if saving failed */
    }
    eq_state s;
    load(&s);
    ui.tab = tab;
    ui.tabs = 1;
    ui.screen = HOME;
    ui.retry_output = 0;
    ui.status[0] = 0;
    e3.focus = E3_TABS;
    e3.status = 0;
    if (!ui.timer) ui.timer = timer_add(render, 0, 1); /* not inside the press's own widget */
}

static int tab_touch(void *ctx, event_t *event) {
    int xy[2] = { I(event, EVENT_X), I(event, EVENT_Y) };
    widget_to_local(ui.page, xy);
    tab_to(xy[0] < 188 ? SIMPLE : ADVANCED);
    return 0;
}

/* The title label; the tabs' bar when the bar takes their taps. */
static widget_t *bar(widget_t *page, int x, int w) {
    widget_t *title = label_create(page, x, 0, w, 48);
    widget_use_style(title, "s_label_white20c");
    widget_set_prop_int(title, "line_wrap", 1);
    if (w == 375) widget_on(title, EVT_POINTER_DOWN, tab_touch, 0);
    return title;
}

/* The page from what plays, as it opens and when another output takes over, under the caption
 * saying whose EQ it is. Unapplied Advanced edits stay in the draft: Apply puts them on the output
 * then playing. */
static void page_load(void) {
    eq_state s;
    peq_preset edits = ui.draft;
    ui.retry_output = 0;
    const char *output = eq_output_caption();
    eq_load(&s);
    ui.draft = s.peq;
    /* Auto's saved number may be older (another version's); the player never plays it, so nothing
     * to apply. */
    follow_auto();
    load(&s);
    if (ui.applied[0]) {
        /* Keep the preset's choices for Update while its curve still matches. */
        ui.draft.room = ui.named.room;
        ui.draft.width_mode = ui.named.width_mode;
        ui.draft.dynamics = ui.named.dynamics;
        ui.named.bypass = ui.draft.bypass;
        /* NOLINTNEXTLINE(bugprone-suspicious-memory-comparison): no padding in peq_preset */
        if (memcmp(&ui.draft, &ui.named, sizeof(ui.named))) {
            ui.applied[0] = 0;
            ui.draft.room = s.peq.room;
            ui.draft.width_mode = s.peq.width_mode;
            ui.draft.dynamics = s.peq.dynamics;
        }
    }
    if (ui.dirty) {
        edits.bypass = ui.draft.bypass; /* live state, as load_draft */
        ui.draft = edits;
    } else {
        memcpy(ui.name, ui.applied, sizeof(ui.name));
        ui.from_file = ui.name[0] && ui.applied_file;
        ui.recall = 0;
        /* A replacement awaiting confirmation belongs to the previous draft. */
        if (ui.screen == CONFIRM && ui.previous == SAVES) ui.screen = SAVES;
        if (ui.screen == PICK && ui.pick >= STEREO_WIDTH) ui.screen = SAVES;
        if (ui.screen == SAVES) ui.candidate = ui.draft;
    }
    if (output) {
        e3.caption = 1;
        e3.status = output;
        snprintf(ui.status, sizeof(ui.status), "%s", output);
    }
}

static void preset_list(void) {
    ui.tab = ADVANCED;
    ui.screen = STOCKS;
    ui.from_simple = 1;
    ui.tabs = ui.file_page = 0;
    ui.status[0] = 0;
}

/* Playback's EQ row: opens on the tab it was last on (ui.tab, zeroed to Simple at boot).
 * Opening changes nothing. ponytail: kept in RAM, so a reboot goes back to Simple; saving it in
 * eq_state would keep it, add when asked. */
int peq_page_init(widget_t *page, void *context) {
    if (!page) return 16;
    ui.page = page;
    ui.view = 0;
    ui.screen = HOME;
    ui.status[0] = 0;
    ui.tabs = 0;
    ui.dirty = 0;
    page_load();
    if (context == &ui)
        preset_list();
    else
        ui.origin = 0;
    e3.focus = E3_LOW;
    e3.h = widget_get_prop_int(page, "h", client_h());
    widget_on(page, EVT_DESTROY, closed, page);
    widget_on(page, EVT_KEY_UP, keyup, 0);
    widget_on(page, EVT_POINTER_MOVE_BEFORE, e3_touch, 0); /* a slider's drag */
    widget_on(page, EVT_POINTER_UP_BEFORE, e3_touch, 0);
    render(0);
    return 0;
}

/* The open EQ page closed so another opens in its place (quick_settings.c quick_long, over a page
 * that Return's hold opened above it, #397): its state let go now, as its Return would, since its
 * window's destroy may come after the new page's init, and a second page would share this one
 * state. */
void peq_page_replace(widget_t *old) {
    closed(old, 0);
    window_manager_close_window_force(window_manager(), old);
}

static int shortcut_ready(widget_t *top) {
    if (!ui.page) return 1;
    e3_done();
    /* The save page can hold output choices without a band edit, even under Now Playing. */
    if (!ui.edit && !ui.dirty && !e3.dirty && ui.screen == HOME) return 1;
    shortcut_notice(top, e3.dirty ? e3.status : tr("Finish editing EQ first"));
    return 0;
}

/* A short press restores the last mode on this output. An Off file has no
 * mode to restore after a restart, so use its saved Advanced curve. Only an
 * explicit preset pick recalls output settings. */
void sound_eq_toggle(widget_t *top) {
    if (!shortcut_ready(top)) return;
    eq_state s;
    if (eq_edit(&s)) {
        int mode = g_equalizer_flag ? s.mode : EQ_OFF;
        s.mode = mode ? EQ_OFF : last_eq ? last_eq : EQ_PEQ;
        s.hold = mode == EQ_3;
        if (switch_eq(&s, 0)) {
            if (mode) last_eq = mode;
            panel_hold = s.hold;
            return;
        }
    }
    shortcut_notice(top, tr("Switch failed; EQ unchanged"));
}

int sound_eq_close(void) {
    /* A failed write waits for the next close or output change. */
    if (panel_hold && end_comparison(peq_chained)) panel_hold = 0;
    return !panel_hold;
}

void peq_presets(widget_t *top) {
    if (ui.page == top && ui.from_simple) {
        action((void *)(long)BACK, 0);
        return;
    }
    if (!shortcut_ready(top)) return;
    if (ui.page && ui.page != top) peq_page_replace(ui.page);
    ui.origin = top;
    ui.origin_tab = ui.tab;
    if (ui.page) {
        stop_timer(&e3.press);
        preset_list();
        rearm(&ui.timer, render, 1);
    } else
        navigator_to_with_context("playset/equalizer_page", &ui);
}

/* The sliders' travel, under their names and over their values, which stay clear of the iPod
 * glass's lower corners. */
static int e3_top(void) { return E3_SLIDERS + 34; }
static int e3_bottom(void) { return e3.h - 60; }
static int e3_y(double gain) {
    return (e3_top() + e3_bottom()) / 2 - (int)(gain * (e3_bottom() - e3_top()) / (2 * E3_MAX));
}

static void e3_preset(peq_preset *p) {
    eq3_bands(p, e3.gain);
    p->preamp = headroom(p);
}

static void e3_show(void) {
    if (ui.bar && ui.tab == SIMPLE) widget_set_text_utf8(ui.bar, e3.status ? e3.status : "");
    if (ui.page) widget_invalidate_force(ui.page, 0);
}

/* The gains into the saved state, the mode as it is; the player told while it hears them. */
static int e3_flush(void) {
    stop_timer(&e3.save);
    if (!e3.dirty) return 1;
    eq_state s;
    int read = eq_edit(&s);
    e3_preset(&s.eq3);
    if (!read || !eq_save(&s)) {
        e3.status = tr("Save failed; EQ unchanged"); /* kept dirty: the next edit tries again */
        return 0;
    }
    e3.dirty = 0;
    if (s.mode == EQ_3 || s.hold) peq_stock_eq(1);
    return 1;
}

static int e3_tick(const void *unused) {
    e3.save = 0;
    e3_flush();
    e3_show();
    return 7; /* RET_REMOVE */
}

static void e3_set(int band, double gain) {
    gain = gain > E3_MAX ? E3_MAX : gain < -E3_MAX ? -E3_MAX : gain;
    if (gain == e3.gain[band]) return;
    e3.gain[band] = gain;
    e3.dirty = 1;
    if (!e3.save) e3.save = timer_add(e3_tick, 0, E3_SAVE_MS);
}

static void e3_done(void) {
    e3.adjusting = e3.dragging = 0;
    e3_flush();
}

/* On selects 3EQ (PEQ goes off). Turning 3EQ off holds its preamp while the page is open, so
 * comparing against bypass is not suddenly louder; turning a playing PEQ off holds nothing. */
static void e3_switch(int on) {
    eq_state s;
    int read = eq_edit(&s);
    e3_preset(&s.eq3);
    s.mode = on ? EQ_3 : EQ_OFF;
    s.hold = !on && e3.on;
    if (!read || !eq_commit(&s)) {
        e3.status = tr("Switch failed; EQ unchanged");
        return;
    }
    e3.on = on;
    e3.dirty = 0;
    ui.draft.bypass = 1; /* PEQ is off either way */
}

/* A slider taken, by Centre or touch; over a playing PEQ preset 3EQ takes over first. */
static void e3_take(void) {
    if (!ui.draft.bypass) e3_switch(1);
    if (ui.draft.bypass) e3.adjusting = 1; /* not over a PEQ the switch failed to stop */
}

/* The stock list with saved presets above it. Unsaved gains keep Simple (as tab_to). */
static void e3_presets(void) {
    e3_done();
    if (e3.dirty) return;
    preset_list();
    if (!ui.timer) ui.timer = timer_add(render, 0, 1); /* not inside the press's own widget */
}

static void e3_activate(void) {
    e3.status = 0;
    if (e3.focus == E3_TABS)
        tab_to(ADVANCED);
    else if (e3.focus == E3_SWITCH)
        e3_switch(!e3.on && ui.draft.bypass); /* a playing PEQ shows on */
    else if (e3.focus == E3_PRESETS)
        e3_presets();
    else if (e3.focus == E3_RESET) {
        for (int i = 0; i < 3; ++i) e3_set(i, 0);
        e3_flush();
    } else
        e3_take();
    e3_show();
}

static int e3_single(const void *unused) {
    e3.press = 0;
    if (ui.tab == ADVANCED)
        tab_to(SIMPLE);
    else
        e3_activate();
    return 7;
}

/* ringnav(), the page on top: Simple's wheel and Centre, and Advanced's tab bar, which the wheel
 * reaches past the list's first row. */
int eq_key(widget_t *top, unsigned key) {
    if (!ui.page || top != ui.page) return 0;
    if (e3.caption && (key == KEY_NEXT || key == KEY_PREV)) {
        e3.caption = 0;
        e3.status = 0;
        ui.status[0] = 0;
        if (ui.bar) widget_set_text_utf8(ui.bar, "");
    }
    if (ui.tab == ADVANCED) {
        if (ui.screen != HOME || !ui.view ||
            (!ui.tabs &&
             (key != KEY_PREV || widget_get_prop_int(ui.view, "_ringnav_index", -1) > 0)))
            return 0; /* the list's */
        if (key == KEY_NEXT || key == KEY_PREV) {
            ui.tabs = key == KEY_PREV;
            widget_set_prop_int(ui.view, "_ringnav_index", ui.tabs ? -1 : 0);
            e3_show();
            return 1;
        }
    }
    if (key == KEY_CENTER && e3.adjusting) {
        e3_done();
        e3_show();
        return 1;
    }
    if (key == KEY_CENTER) {
        int press = center_press(&e3.press, &e3.press_at, e3_single, 0);
        if (press == 2) screen_off();
        return press;
    }
    if (key != KEY_NEXT && key != KEY_PREV) return 0;
    int dir = key == KEY_NEXT ? 1 : -1;
    if (e3.adjusting)
        e3_set(e3.focus - E3_LOW, e3.gain[e3.focus - E3_LOW] + 0.5 * dir);
    else
        e3.focus = e3.focus + dir < E3_TABS   ? E3_TABS
                   : e3.focus + dir > E3_HIGH ? E3_HIGH
                                              : e3.focus + dir;
    e3_show();
    return 1;
}

/* Advanced's graph: a press within DRAG_PX of an on band's ring holds that band, and the list stops
 * scrolling (stock's scroll view reads yslidable at every move, 0x607778); an off band takes none.
 * Its gain follows the finger in GRAPH_STEP dB steps, within the graph's +-PEQ_GRAPH_DB, and the
 * band becomes the edited one. Only the draft changes, as with every Advanced edit: Apply plays it.
 * A tap changes nothing. ponytail: DRAG_PX and GRAPH_STEP are guesses for a finger on the 72 px
 * plot. */
#define DRAG_PX 20
#define GRAPH_STEP 0.5
static int graph_touch(int type, int x, int y) {
    if (!ui.graph || (type != EVT_POINTER_DOWN && !ui.drag)) return 0;
    int xy[2] = { x, y };
    widget_to_local(ui.page, xy);
    double gy = xy[1] - 48 + widget_get_prop_int(ui.view, "yoffset", 0); /* the list's top */
    if (type == EVT_POINTER_DOWN) {
        double best = DRAG_PX * DRAG_PX;
        ui.drag = 0;
        for (int i = 0; i < ui.draft.count; ++i) {
            if (!ui.draft.bands[i].enabled) continue;
            double dx = graph_x(ui.draft.bands[i].frequency) - xy[0],
                   dy = graph_y(ui.draft.bands[i].gain) - gy;
            if (dx * dx + dy * dy < best) best = dx * dx + dy * dy, ui.drag = i + 1;
        }
        if (ui.drag) widget_set_prop_int(ui.view, "yslidable", 0);
        return 0;
    }
    /* The lift, or an abort: the list stays held through stock's release, which would otherwise
     * fling it (0x6072c4 counts 10 px of the finger's travel as its drag); the render, a pass
     * later, makes a new list that scrolls. */
    if (type != EVT_POINTER_MOVE_BEFORE) {
        ui.drag = 0;
        follow_auto(); /* two sweeps: once, not at each move (the curve has no preamp) */
        if (!ui.timer) ui.timer = timer_add(render, 0, 1); /* the rows' values */
        return 0;
    }
    peq_band *b = &ui.draft.bands[ui.drag - 1];
    double g = ((PEQ_PLOT_TOP + PEQ_PLOT_BOTTOM) / 2.0 - gy) * 2 * PEQ_GRAPH_DB /
               (PEQ_PLOT_BOTTOM - PEQ_PLOT_TOP) / GRAPH_STEP;
    g = (int)(g + (g < 0 ? -0.5 : 0.5)) * GRAPH_STEP;
    g = g > PEQ_GRAPH_DB ? PEQ_GRAPH_DB : g < -PEQ_GRAPH_DB ? -PEQ_GRAPH_DB : g;
    if (g == b->gain) return 0;
    b->gain = g;
    ui.band = ui.drag - 1;
    ui.dirty = 1;
    ui.retry_output = 0;
    ui.status[0] = 0;
    curve();
    widget_invalidate_force(ui.graph, 0);
    return 0;
}

/* A touch: a button on the press; a slider's gain follows the finger, in 0.5 dB steps,
 * until it lifts. Advanced's go to its graph. */
static int e3_touch(void *ctx, event_t *event) {
    int type = I(event, EVENT_TYPE), xy[2] = { I(event, EVENT_X), I(event, EVENT_Y) };
    if (ui.tab == ADVANCED) return graph_touch(type, xy[0], xy[1]);
    if (!e3.view || (type != EVT_POINTER_DOWN && !e3.dragging)) return 0;
    widget_to_local(e3.view, xy);
    if (type == EVT_POINTER_DOWN) {
        if (xy[1] < E3_BUTTONS) return 0;
        e3.status = 0;
        if (xy[1] < E3_SLIDERS) {
            e3.focus = xy[0] < e3_button[1][0] - 4   ? E3_SWITCH
                       : xy[0] < e3_button[2][0] - 4 ? E3_PRESETS
                                                     : E3_RESET;
            e3_activate();
            return 0;
        }
        e3.focus = E3_LOW + (xy[0] < 125 ? 0 : xy[0] < 250 ? 1 : 2);
        e3_take();
        e3.dragging = ui.draft.bypass; /* as adjusting: not over a PEQ the switch failed to stop */
    }
    if (type == EVT_POINTER_UP_BEFORE)
        e3_done();
    else if (e3.dragging) {
        double half = (e3_bottom() - e3_top()) / 2.0,
               g = ((int)((e3_top() + e3_bottom()) / 2) - xy[1]) * E3_MAX / half;
        e3_set(e3.focus - E3_LOW, (int)(g * 2 + (g < 0 ? -0.5 : 0.5)) / 2.0);
    }
    e3_show();
    return 0;
}

/* The switch's bar and the gains' bars in the accent's light tone (white in Minimal), grey
 * while 3EQ is off; the selected control on a lighter card; the slider being adjusted with a white
 * handle and value, the others grey. While PEQ plays the switch shows it on, under the applied
 * preset's name (Advanced unnamed), and the sliders are dimmed: one takes over as 3EQ. */
static void e3_paint(canvas_t *canvas) {
    int peq = !ui.draft.bypass, zero = e3_y(0);
    unsigned fill = (unsigned)I(P(canvas, CANVAS_LCD), LCD_FILL_COLOR), tone = e3.on ? TONE
                                                                               : peq ? 0x444444
                                                                                     : 0x666666;
    char text[16];
    /* The switch names the preset playing: 12 bytes at most, cut on a UTF-8 boundary, at 16px past
     * 9 */
    char preset[16];
    int n = snprintf(preset, sizeof preset, "%s", ui.applied);
    if (n > 12) {
        n = 12;
        while (n && (preset[n] & 0xc0) == 0x80) --n; /* preset[12] continues a character: drop it */
        preset[n] = 0;
    }
    const char *const names[] = { peq && n ? preset
                                  : peq    ? tr("Advanced")
                                  : e3.on  ? tr("Enabled: On")
                                           : tr("Enabled: Off"),
                                  tr("Presets"), "R" };
    for (int i = 0; i < 3; ++i) {
        int x = e3_button[i][0], w = e3_button[i][1];
        e3_box(canvas, x, E3_BUTTONS, w, 40, e3.focus == E3_SWITCH + i ? 0x333333 : 0x1a1a1a);
        if (!i) e3_box(canvas, x, E3_BUTTONS + 36, w, 4, e3.on || peq ? TONE : 0x666666);
        caption(canvas, names[i], x, E3_BUTTONS, w, 40, !i && peq && n > 9 ? 16 : 20, 0xffffffffu);
    }
    for (int i = 0; i < 3; ++i) {
        static const char *const bands[] = { N_("Low"), N_("Mid"), N_("High") };
        int x = 62 + 125 * i, y = e3_y(e3.gain[i]), focus = e3.focus == E3_LOW + i;
        if (focus) e3_box(canvas, x - 56, E3_SLIDERS, 112, e3_bottom() + 36 - E3_SLIDERS, 0x1a1a1a);
        caption(canvas, tr(bands[i]), x - 56, E3_SLIDERS, 112, 28, 20, peq ? CF_GREY : 0xffffffffu);
        e3_box(canvas, x - 2, e3_top(), 4, e3_bottom() - e3_top(), 0x333333);
        e3_box(canvas, x - 3, y < zero ? y : zero, 6, y < zero ? zero - y : y - zero + 1, tone);
        e3_box(canvas, x - 20, y - 5, 40, 10,
               focus && e3.adjusting ? 0xffffff
               : peq                 ? 0x555555
                                     : 0x8a8a8a);
        snprintf(text, sizeof text, e3.gain[i] ? "%+.1f dB" : "0 dB", e3.gain[i]);
        caption(canvas, text, x - 56, e3_bottom() + 8, 112, 24, 18,
                focus && e3.adjusting ? 0xffffffffu : CF_GREY);
    }
    e3_box(canvas, 12, zero, 351, 1, 0x8a8a8a); /* 0 dB */
    stock_canvas_set_fill_color(canvas, fill);
}

/* The tab bar, unless a message has it: the open tab white over an accent line, the other grey,
 * and while the wheel is on the bar, the other on the lighter card Centre would open. */
static void tabs_paint(canvas_t *canvas) {
    int simple = ui.tab == SIMPLE, focus = simple ? e3.focus == E3_TABS : ui.tabs;
    if (simple ? e3.status != 0 : ui.status[0] != 0) return;
    unsigned fill = (unsigned)I(P(canvas, CANVAS_LCD), LCD_FILL_COLOR);
    for (int i = 0; i < 2; ++i) {
        int x = i ? 191 : 8, shown = i == !simple;
        if (focus && !shown) e3_box(canvas, x, 4, 176, 40, 0x333333);
        caption(canvas, i ? tr("Advanced") : tr("Simple"), x, 4, 176, 40, 20,
                shown ? 0xffffffffu : CF_GREY);
        if (shown) e3_box(canvas, x + 40, 42, 96, 3, TONE);
    }
    stock_canvas_set_fill_color(canvas, fill);
}
