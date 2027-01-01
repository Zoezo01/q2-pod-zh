/* Languages (docs/internals.md#languages). Q2 Pod is English. A card app whose q2app says lang=1
 * carries translations, lang/<code>.tsv: a first line "# " and the language's own name, then a line
 * per text, three fields tab apart: its key, the English it was written for and the translation
 * (\n, \t and \\ escaped). System settings' Language row shows while such an app is on the card;
 * its page (stock's, its rows replaced) lists English and each table, and a pick copies the table
 * to /mnt/data, names it in config.ini and restarts. Every start reads the copy, so the card can
 * go. Stock's keys, and the
 * assets' tr_text, reach it through locale_info_tr (ringnav_locale_tr); Q2 Pod's own English
 * through tr(), its key the English itself. A line counts only for the English it was written
 * for, with the same printf conversions and a text: a relabelled row, a changed sentence or a key
 * the pack hasn't caught up with shows English. */
#include "card_paths.h"
#include "navigation.h"

#define LANG_DATA PEQ_ROOT "/mnt/data"     /* the copy, q2-lang-<code>.tsv */
#define LANG_BYTES (1u << 20)              /* a table's most */
#define LANG_FONT LANG_DATA "/q2-font.ttf" /* script.c's GLYPH_FONT, a pack's lang/font.ttf */
#define LANG_FONT_BYTES (4u << 20)
#define FONT_ROOM_MB                                                                               \
    2 /* as playback.c's queue leaves: stock empties config.ini before writing it */
#define LANG_CJK LANG_DATA "/q2-cjk.ttf" /* script.c's CJK_FONT, a pack's lang/cjk.ttf */
#define CJK_BUF (64u << 10)              /* the copy's piece: the file is never whole in RAM */
#define CJK_HEAD                                                                                   \
    (12 + 16 * 64) /* the sfnt header and up to 64 table records, the identity check's */
#define CJK_ROOM_MB                                                                                \
    16 /* free on /mnt/data after the copy: database.db and config.ini grow there (MIN_FREE_MB's   \
          for the card's cache) */
#define LANG_PICKS 48 /* the page's tables */

extern const char *stock_locale_tr_trampoline(void *, const char *);
extern int stock_language_trampoline(widget_t *, void *);
static int active(char *code, char *copy, unsigned n);

typedef struct {
    const char *key, *en, *text;
} lang_line_t;
static struct {
    int loaded;
    unsigned n;
    char *raw;
    lang_line_t *line;
    int picks;
    /* the page's tables: code, own name, the card file */
    char code[LANG_PICKS][12], name[LANG_PICKS][48], file[LANG_PICKS][96];
    int zh, ja; /* the language in use is Chinese: its code starts "zh"; ja: Japanese, "ja" */
    /* stock's locale, as locale_info_tr was last given one (tr_key) */
    void *locale;
} lg;

/* s's \n, \t and \\ undone in place; any other backslash stays. */
static void unescape(char *s) {
    char *o = s;
    for (; *s; ++s)
        if (*s == '\\' && (s[1] == 'n' || s[1] == 't' || s[1] == '\\'))
            ++s, *o++ = *s == 'n' ? '\n' : *s == 't' ? '\t' : '\\';
        else
            *o++ = *s;
    *o = 0;
}

/* NUL is in no set: strrchr would find the terminator */
static int in(const char *set, char c) { return c && strrchr(set, c) != 0; }
static const char *num(const char *e) {
    while (*e >= '0' && *e <= '9') ++e;
    return e;
}
/* Past a positional "n$" (n above 0) at e, else e. */
static const char *pos(const char *e) {
    const char *z = e, *p;
    while (*z == '0') ++z;
    p = num(z);
    return *p == '$' && p > z ? p + 1 : e;
}

/* The next printf conversion in s, as tools/langpack.py's conversions(): the spec glibc reads, "%",
 * a positional "n$", flags, width, precision, length, then a conversion's letter. "%%" (and "%5%")
 * and a spec with an unknown letter are none, unless a '*' or "n$" in it takes an argument. A spec
 * the string's end cuts short (glibc fails the whole call) is one conversion, *n 0, equal to any
 * other such end. Where it starts, its length in *n; 0 past the last. */
static const char *conversion(const char *s, unsigned *n) {
    for (; *s; ++s) {
        if (*s != '%') continue;
        const char *e = pos(s + 1), *p;
        while (*e && in("-+ #0'I", *e)) ++e;
        e = *e == '*' ? pos(e + 1) : num(e);
        if (*e == '.') ++e, e = *e == '*' ? pos(e + 1) : num(e);
        if ((*e == 'h' || *e == 'l') && e[1] == *e)
            e += 2;
        else if (*e && in("hlLqjzZt", *e))
            ++e;
        if (!*e) { /* cut short: glibc fails the whole call; one conversion of its own kind */
            *n = 0;
            return s;
        }
        for (p = s; p < e && *p != '*' && *p != '$'; ++p) {}
        /* a '*' or an "n$" takes its argument whatever follows; the letter, none to take, only when
         * known */
        if (p < e || (*e != '%' && in("diouxXeEfFgGaAcspnCSm", *e))) {
            *n = (unsigned)(e + 1 - s);
            return s;
        }
        s = e;
    }
    return 0;
}

/* Whether a and b hold the same conversions in the same order: a %s where a %d was crashes. */
static int same_conversions(const char *a, const char *b) {
    unsigned m = 0, n = 0;
    for (;;) {
        a = conversion(a, &m), b = conversion(b, &n);
        if (!a || !b) return a == b;
        if (m != n || memcmp(a, b, m)) return 0;
        if (!m) return 1; /* the ends, the last of each */
        a += m, b += n;
    }
}

static int by_key(const lang_line_t *a, const lang_line_t *b) {
    int c = strcmp(a->key, b->key);
    return c ? c : strcmp(a->en, b->en);
}
static int by_key_sort(const void *a, const void *b) { return by_key(a, b); }

/* The translation of key written for en, or 0. */
static const char *find(const char *key, const char *en) {
    lang_line_t want = { key, en, 0 };
    unsigned lo = 0, hi = lg.n;
    while (lo < hi) {
        unsigned mid = lo + (hi - lo) / 2;
        int c = by_key(&lg.line[mid], &want);
        if (!c) return lg.line[mid].text;
        if (c < 0)
            lo = mid + 1;
        else
            hi = mid;
    }
    return 0;
}

/* The copy read once, on the first text asked for (the UI thread's, as stock builds Home). A line
 * without three fields, a key or a text, or with other conversions than its English, is skipped.
 * ponytail: the whole file stays in RAM, LANG_BYTES at most. */
static void lang_load(void) {
    unsigned n = 0, lines = 1, m = 0;
    char code[256], copy[96];
    lg.loaded = 1;
    char *raw = active(code, copy, sizeof copy) ? read_all(copy, LANG_BYTES, &n) : 0;
    if (!raw) return;
    for (unsigned i = 0; i < n; ++i) lines += raw[i] == '\n';
    lang_line_t *line = calloc(lines, sizeof *line);
    for (char *p = raw, *end = raw + n; line && p < end;) {
        char *e = p, *f[3] = { p, 0, 0 };
        while (e < end && *e != '\n') ++e;
        *e = 0;
        if (e > p && e[-1] == '\r') e[-1] = 0;
        int k = 1;
        for (char *c = p; *c; ++c)
            if (*c == '\t') {
                *c = 0;
                if (k == 3) break;
                f[k++] = c + 1;
            }
        if (k == 3 && *p != '#') {
            for (int i = 0; i < 3; ++i) unescape(f[i]);
            if (*f[0] && *f[2] && same_conversions(f[1], f[2]))
                line[m++] = (lang_line_t){ f[0], f[1], f[2] };
        }
        p = e + 1;
    }
    if (!m) {
        free(line), free(raw);
        return;
    }
    qsort(line, m, sizeof *line, by_key_sort);
    lg.raw = raw, lg.line = line, lg.n = m;
    lg.zh = code[0] == 'z' && code[1] == 'h';
    lg.ja = code[0] == 'j' && code[1] == 'a';
}

/* Whether the language in use is Chinese, as lang_load last read it: a flag alone, safe off the UI
 * thread, 0 before the first text is asked for. */
int language_zh(void) { return lg.zh; }

/* Whether the language in use is Japanese, the table read first if nothing has asked yet (0 with
 * no pack): the load hook (ringnav_ui_load) opens build.py's kb_kana, kb_default_t9 with the kana
 * pages, in kb_default_t9's place for it. */
int language_ja(void) {
    if (!lg.loaded) lang_load();
    return lg.ja;
}

/* KBLAYOUT is an index, including in settings backups. Append here and in tools/keyboards.py.
 * Off preserves the original pack's choice. The first switch (KBRUSSIAN=1) seeds Russian. */
static const struct {
    const char *code, *label;
} layouts[] = {
    { "", N_("Off") },
    { "ru", N_("Russian") },
    { "ar", N_("Arabic") },
    { "be", N_("Belarusian") },
    { "bs", N_("Bosnian / Croatian") },
    { "bg", N_("Bulgarian") },
    { "ca", N_("Catalan") },
    { "zh", N_("Chinese (Pinyin)") },
    { "cm", N_("Colemak") },
    { "cs", N_("Czech") },
    { "da", N_("Danish") },
    { "nl", N_("Dutch") },
    { "dv", N_("Dvorak") },
    { "fi", N_("Finnish") },
    { "fr", N_("French (AZERTY)") },
    { "de", N_("German (QWERTZ)") },
    { "el", N_("Greek") },
    { "hu", N_("Hungarian") },
    { "is", N_("Icelandic") },
    { "it", N_("Italian") },
    { "ja", N_("Japanese (Kana)") },
    { "ko", N_("Korean (2-set)") },
    { "lt", N_("Lithuanian") },
    { "no", N_("Norwegian") },
    { "fa", N_("Persian") },
    { "pl", N_("Polish") },
    { "pt", N_("Portuguese") },
    { "ro", N_("Romanian") },
    { "sk", N_("Slovak") },
    { "sl", N_("Slovenian") },
    { "es", N_("Spanish") },
    { "sv", N_("Swedish") },
    { "th", N_("Thai") },
    { "tr", N_("Turkish") },
    { "uk", N_("Ukrainian") },
    { "vi", N_("Vietnamese") },
};
enum { LAYOUT_COUNT = sizeof layouts / sizeof *layouts };
int keyboard_count(void) { return LAYOUT_COUNT; }

const char *keyboard_label(int i) { return tr(layouts[i].label); }

/* These two alphabets have no letters in the built-in font. A saved layout works
 * again as soon as a pack supplies the font, even with English menus. */
int keyboard_available(int i) {
    const char *code = layouts[i].code;
    return (strcmp(code, "ar") && strcmp(code, "fa")) || !access(LANG_FONT, 0);
}

int keyboard_fonts(void *ctx, event_t *event) {
    toast(!access(LANG_FONT, 0) && !access(LANG_CJK, 0)
              ? tr("Language fonts installed")
              : tr("Install Languages from the App Store"));
    return 0;
}

static int keyboard_layout(void) {
    int choice = pod_value(POD_KB_LAYOUT);
    return keyboard_available(choice) ? choice : 0;
}

static int by_label(const void *a, const void *b) {
    return strcmp(keyboard_label(*(const int *)a), keyboard_label(*(const int *)b));
}

void keyboard_rows(widget_t *view, int (*pick)(void *, event_t *)) {
    int order[LAYOUT_COUNT], current = pod_value(POD_KB_LAYOUT);
    for (int i = 0; i < LAYOUT_COUNT; ++i) order[i] = i;
    qsort(order + 1, LAYOUT_COUNT - 1, sizeof *order, by_label);
    for (int i = 0; i < LAYOUT_COUNT; ++i)
        pick_row(view, order[i] == current, keyboard_label(order[i]), pick, order[i]);
}

/* Each asset has the same root name, kb_default_t9. Only the selected pair is loaded. */
const char *keyboard_name(void) {
    int full = pod_value(POD_KB_FULL), i = keyboard_layout();
    if (!i) {
        if (language_ja()) return full ? "kb_full_kana" : "kb_kana";
        return full ? "kb_full" : "kb_default_t9";
    }
    static char name[24];
    tk_snprintf(name, sizeof name, "kb_%s%s", layouts[i].code, full ? "_full" : "");
    return name;
}

/* Q2 Pod's own English, translated: the same pointer when the language has no line for it. */
const char *tr(const char *en) {
    if (!lg.loaded) lang_load();
    const char *t = en && lg.n ? find(en, en) : 0;
    return t ? t : en;
}

/* locale_info_tr: stock's text for key (its en_US table's, or key itself when the table has
 * none, as an asset's English tr_text), then the copy's line for that key and that English. */
const char *ringnav_locale_tr(void *info, const char *key) {
    if (info) lg.locale = info;
    const char *en = stock_locale_tr_trampoline(info, key);
    if (!lg.loaded) lang_load();
    const char *t = key && en && lg.n ? find(key, en) : 0;
    return t ? t : en;
}

/* T9's candidate strip, which build.py's t9_layout hides and lays the rows over, back for
 * pinyin's candidates: stock's panel under it (y 40, 221 high) and every page's rows back at
 * stock's y 4, 58, 112 and 166, 50 px high, each keeping its x and width. */
static void t9_strip(widget_t *kb, widget_t *panel) {
    widget_t *strip = widget_lookup(kb, "candidates", 1);
    if (strip) widget_set_visible(strip, 1, 0);
    widget_set_self_layout_params(panel, "0", "40", "100%", "221");
    widget_move_resize(panel, I(panel, W_X), 40, I(panel, W_W), 221);
    for (unsigned p = 0, pages = widget_count_children(panel); p < pages; ++p) {
        widget_t *page = widget_get_child(panel, p);
        for (unsigned r = 0, rows = widget_count_children(page); r < rows; ++r) {
            widget_t *row = widget_get_child(page, r);
            widget_move_resize(row, I(row, W_X), 4 + 54 * (int)r, I(row, W_W), 50);
        }
    }
}

/* A tr_text key's text, as a label with that tr_text shows it: stock's key (Settings' words, which
 * tr() does not know) or Q2 Pod's English, translated. Stock's locale is the one its pages' tr_text
 * last used; before any, stock answers the key itself. */
const char *tr_key(const char *key) { return ringnav_locale_tr(lg.locale, key); }

/* Stock's T9 keyboard as it loads (ringnav_ui_load), built afresh at each open. With a Chinese
 * pack it starts on stock's pinyin page, by the two calls stock's own key to it makes (0x5f49e8,
 * 0x5f4a78: the page, then its lang), and the capitals' case key leads there, so one key takes
 * lower, upper and pinyin in turn; the pinyin page's own key goes back to lower. The key is the
 * capitals' arrow (build.py's t9_layout leaves no other case key), so its picture goes and 中 is
 * drawn as a label, and pinyin's candidate strip comes back (t9_strip). With a Japanese pack
 * (its code starts "ja") the keyboard is kb_kana (language_ja), and the arrow reads かな and
 * leads to its kana pages, which the keyboard starts on at 'kana', the あ row: no strip and no
 * engine language, as each kana key types its own kana. A search or
 * free text starts there: a text box (input_type 0, as stock reads it at 0x6a372c). A sign-in
 * keeps the letters: a password box (kbwifipass_dialog and searchbox_dialog name kb_default_t9
 * for theirs), Wi-Fi's editwifi_dialog, whose one text box takes a network's name or its
 * password, and a card app's field (addon.c marks it _ringnav_letters).
 * ponytail: stock's engine has Simplified pinyin alone (0x6b5010: zh_cn or en_us), so a
 * Traditional pack gets Simplified candidates. Japanese has kana and no kanji. Korean is an
 * explicit layout with its own composer. A box is a sign-in only by those marks: q2app has
 * no password field, so a card app's field rows all keep the letters, a Chinese user name too. */
void language_keyboard(widget_t *kb) {
    if (tk_strcmp(widget_get_prop_str(kb, "name", ""), "kb_default_t9")) return;
    /* The explicit layout always starts with English, including card app fields.
     * The user can open pinyin with ZH. The candidate strip is separate from the keys. */
    int layout = keyboard_layout();
    if (layout) {
        if (!strcmp(layouts[layout].code, "zh")) {
            widget_t *panel = widget_lookup(kb, "panel", 1);
            if (panel) t9_strip(kb, panel);
        }
        return;
    }
    input_method_t *im = input_method();
    widget_t *box = im ? P(im, IM_WIDGET) : (void *)0; /* set before it loads (0x6a36e4) */
    if (!box || widget_get_prop_int(box, "input_type", -1) ||
        widget_get_prop_int(box, "_ringnav_letters", 0) ||
        !tk_strcmp(widget_get_prop_str(window_of(box), "name", ""), "editwifi_dialog"))
        return;
    if (!lg.loaded) lang_load();
    widget_t *panel = lg.zh || lg.ja ? widget_lookup(kb, "panel", 1) : 0,
             *upper = panel ? widget_lookup(kb, "upper", 1) : 0,
             *key = upper ? widget_lookup(upper, "page:lower", 1) : 0; /* the arrow */
    if (!key) return;
    char style[STYLE_KEY];
    for (unsigned i = 0; i < INK_BUTTON; ++i)
        widget_set_prop_str(key, style_key(style, ink_state[i], "bg_image"), "");
    int zh = lg.zh;
    const char *page = zh ? "page:chinese" : "page:kana";
    widget_set_name(key, page);
    widget_set_text_utf8(key, zh ? "中" : "かな");
    if (zh) t9_strip(kb, panel);
    pages_set_active_by_name(panel, page + 5);
    if (zh) input_method_set_lang(im, "zh_cn");
}

/* How many of s's first characters make a code: letters and '_', 2 to 11 of them; 0 for fewer
 * or more. */
static unsigned code_len(const char *s) {
    unsigned k = 0;
    while ((s[k] >= 'a' && s[k] <= 'z') || (s[k] >= 'A' && s[k] <= 'Z') || s[k] == '_') ++k;
    return k >= 2 && k <= 11 ? k : 0;
}

/* A table name's code, a code and ".tsv". */
static int table_code(const char *name, char *code) {
    unsigned k = code_len(name);
    if (!k || strcmp(name + k, ".tsv")) return 0;
    memcpy(code, name, k), code[k] = 0;
    return 1;
}

/* The language in use: LANG under Q2POD names it (code holds 256, stock's config line) and its
 * copy, /mnt/data/q2-lang-<code>.tsv, into copy, is there. A config.ini replaced (Reset) or
 * emptied, or a copy gone (Remove), is English: 0, code "". */
static int active(char *code, char *copy, unsigned n) {
    *code = 0; /* stock leaves it alone when the key is missing */
    toolsReadConfig("/mnt/data/config.ini", "Q2POD", "LANG", code, "");
    code[255] = 0;
    if (*code && code_len(code) == strlen(code)) {
        tk_snprintf(copy, n, LANG_DATA "/q2-lang-%s.tsv", code);
        if (!access(copy, 0)) return 1;
    }
    *code = 0;
    return 0;
}

/* Each card app whose q2app says lang=1: fn(its lang folder, ctx), until fn says stop (nonzero).
 * 中文版：我们的语言包 .pod-zh 排在最前。同一种语言代码装了两个包（比如卡上还留着原版
 * Languages）时 picks_add 只取先到的那份表，而 readdir 的顺序靠不住，所以固定让我们的先。 */
static void lang_apps(int (*fn)(const char *dir, void *ctx), void *ctx) {
    char path[APP_DIR_SIZE + 16], raw[512], dir[APP_DIR_SIZE];
    card_app_dir(dir, "pod-zh");
    tk_snprintf(path, sizeof path, "%s/q2app", dir);
    if (state_read(path, raw, sizeof raw) && number(raw, "lang") == 1) {
        tk_snprintf(path, sizeof path, "%s/lang", dir);
        if (fn(path, ctx)) return;
    }
    card_apps it = { 0 };
    while (card_app_next(&it)) {
        if (!strcmp(it.id, "pod-zh")) continue; /* already tried first above */
        if (number(it.raw, "lang") != 1) continue;
        tk_snprintf(path, sizeof path, "%s/lang", it.dir);
        if (fn(path, ctx)) {
            closedir(it.folder);
            break;
        }
    }
}

/* A lang folder's tables into lg's picks (the UI thread's: the page's rows), a code once, the
 * first app's; the name its first line's, after "# ", else the code. */
static int picks_add(const char *dir, void *unused) {
    void *t = opendir(dir);
    for (struct dirent *f; t && (f = readdir(t)) && lg.picks < LANG_PICKS;) {
        int i = lg.picks, dup = 0;
        /* 中文版：语言列表只要 English 与简体中文；任何语言包里其他语言的表都不收
         * （包括旧版 q2-langs 的 .langs 残留在卡上、或解压覆盖留下的表）。 */
        if (tk_strcmp(f->d_name, "zh_CN.tsv")) continue;
        if (!table_code(f->d_name, lg.code[i])) continue;
        for (int j = 0; j < i; ++j) dup |= !strcmp(lg.code[j], lg.code[i]);
        tk_snprintf(lg.file[i], sizeof lg.file[i], "%s/%s", dir, f->d_name);
        char head[sizeof lg.name[i] + 2] = "";
        void *h = dup ? 0 : fopen(lg.file[i], "rb");
        if (!h) continue;
        head[fread(head, 1, sizeof head - 1, h)] = 0;
        fclose(h);
        for (char *c = head; *c; ++c)
            if (*c == '\n' || *c == '\r') *c = 0;
        tk_snprintf(lg.name[i], sizeof lg.name[i], "%s",
                    !strncmp(head, "# ", 2) && head[2] ? head + 2 : lg.code[i]);
        lg.picks++;
    }
    if (t) closedir(t);
    return 0;
}

/* System settings' Language row (settings.c ringnav_systemset): shown while the card has a
 * table to pick. How many. */
int language_offered(void) {
    lg.picks = 0;
    lang_apps(picks_add, 0);
    return lg.picks;
}

/* b (n bytes) into dst whole, through a .new and a rename, so a cut leaves the old copy or none; an
 * empty b too, which blob_io's one-item write counts as failed. */
static int copy_buf(const char *dst, void *b, unsigned n) {
    char tmp[100];
    tk_snprintf(tmp, sizeof tmp, "%s.new", dst);
    if (blob_io(dst, tmp, b, n, 1) || (!n && !rename(tmp, dst))) return 1;
    unlink(tmp);
    return 0;
}

/* Pick i (-1 English): the new table's copy, then LANG, then the old copy gone, so a cut keeps the
 * old language, or English. 1 once LANG names it (a restart applies it); 0 for the language in use;
 * -1 when the restart is held for an App Store job (shelf_hold_restart), ask's Restart to apply? is
 * refused, the copy fails or LANG can't be saved, which keeps the old copy and frees the new one's
 * flash. Setup's pick asks nothing (setup.c). */
int language_pick(int i, int ask) {
    char was[256], old[96], copy[96];
    int had = active(was, old, sizeof old);
    if (i >= lg.picks || !strcmp(was, i < 0 ? "" : lg.code[i])) return 0;
    if (shelf_hold_restart() || (ask && !restart_asked())) return -1;
    if (i >= 0) {
        tk_snprintf(copy, sizeof copy, LANG_DATA "/q2-lang-%s.tsv", lg.code[i]);
        unsigned n = 0; /* lg.file[i] (LANG_BYTES at most) whole into copy, as copy_buf */
        char *b = read_all(lg.file[i], LANG_BYTES, &n);
        int ok = b && copy_buf(copy, b, n);
        free(b);
        if (!ok) {
            toast(tr("Couldn't copy the language"));
            return -1;
        }
    }
    if (toolsWriteConfig("/mnt/data/config.ini", "Q2POD", "LANG", i < 0 ? "" : lg.code[i])) {
        if (i >= 0) unlink(copy);
        toast(tr("Could not save setting"));
        return -1;
    }
    if (!ask && !setup_restart(1)) {
        /* Keep the old copy until Setup has saved Playback. Undo LANG so the same pick retries. */
        if (!toolsWriteConfig("/mnt/data/config.ini", "Q2POD", "LANG", was) && i >= 0) unlink(copy);
        toast(tr("Could not save setting"));
        return -1;
    }
    if (had) unlink(old);
    return 1;
}

/* The Language page's pick: Restart to apply?, then the restart. */
static int lang_pick(void *ctx, event_t *event) {
    if (language_pick((int)(long)ctx, 1) > 0) ringnav_reboot();
    return 0;
}

/* English, then each table language_offered found: row(view, i, its name, whether it is in use),
 * i -1 English. The Language page's rows and Setup's (setup.c); the one in use's i + 1, 0 when none
 * is. */
int language_rows(widget_t *view, void (*row)(widget_t *, int, const char *, int)) {
    char was[256], copy[96];
    int at = 0;
    active(was, copy, sizeof copy);
    for (int i = -1; i < lg.picks; ++i) {
        int on = !strcmp(was, i < 0 ? "" : lg.code[i]);
        if (on) at = i + 1;
        row(view, i, i < 0 ? "English" : lg.name[i], on);
    }
    return at;
}

static void page_row(widget_t *view, int i, const char *name, int on) {
    pick_row(view, on, name, lang_pick, i);
}

/* systemset_language_page_init: stock's list of its own tables gives way to English and the
 * card's, the one in use ticked, as Theme's rows are. */
int ringnav_language(widget_t *win, void *ctx) {
    int result = stock_language_trampoline(win, ctx);
    widget_t *view = win ? widget_lookup(win, "scroll_view_language", 1) : (void *)0;
    if (!view) return result;
    language_offered();
    widget_destroy_children(view);
    language_rows(view, page_row);
    return result;
}

typedef struct {
    char name[24], file[96];
} lang_find_t;
static int file_in(const char *dir, void *ctx) {
    lang_find_t *f = ctx;
    tk_snprintf(f->file, sizeof f->file, "%s/%s", dir, f->name);
    if (!access(f->file, 0)) return 1;
    *f->file = 0;
    return 0;
}

/* The first lang folder's name (the table or the font) copied to dst when it differs; none on the
 * card changes nothing: the copy is the Q2's. A font is up to LANG_FONT_BYTES, so one that would
 * leave less than FONT_ROOM_MB of /mnt/data for the settings and the library isn't copied. */
static void refresh(lang_find_t *f, const char *dst, unsigned max) {
    unsigned a = 0;
    lang_apps(file_in, f);
    char *card = *f->file ? read_all(f->file, max, &a) : 0;
    int font = !strcmp(dst, LANG_FONT);
    if (card && !(font && !sfnt_whole((unsigned char *)card, a)) &&
        !file_holds(dst, card, a, max) &&
        (!font || card_room(LANG_DATA, ((a + (1 << 20) - 1) >> 20) + FONT_ROOM_MB, 0)))
        copy_buf(dst, card, a);
    free(card);
}

/* path's size, or -1 when it can't be read, and its sfnt header and table directory (12 bytes, then
 * 16 a table) into head, *n its length; a directory past 64 tables reads as -1. */
static long cjk_head(const char *path, unsigned char *head, unsigned *n) {
    long size = file_size(path);
    void *f = size >= 12 ? fopen(path, "rb") : 0;
    *n = 0;
    if (f && fread(head, 1, 12, f) == 12) {
        *n = 12 + 16 * (head[4] << 8 | head[5]);
        if (*n > CJK_HEAD || fread(head + 12, 1, *n - 12, f) != *n - 12) *n = 0;
    }
    if (f) fclose(f);
    return *n ? size : -1;
}

/* The first lang folder's lang/cjk.ttf (script.c's CJK_FONT, for the characters the default face
 * lacks), copied to LANG_CJK. Nothing is written when the card has none (the copy is the Q2's), its
 * file is past CJK_FONT_BYTES or its header is no TrueType font's with every table inside the file
 * (sfnt_head), when the copy has the card's size and sfnt header and table directory (a directory
 * holds each table's checksum), or when the copy would leave less than CJK_ROOM_MB free on
 * /mnt/data. Otherwise the card's file is streamed in CJK_BUF pieces to a .tmp, synced, checked
 * with sfnt_file, and renamed over the copy (cjk_gen one up): never in place, as a mapped copy
 * keeps its old pages. The card's file is read, never mapped, as a card can unmount under a map.
 * ponytail: a directory past 64 tables is not copied. */
static void cjk_sync(void) {
    lang_find_t f = { "cjk.ttf", "" };
    unsigned char card[CJK_HEAD], copy[CJK_HEAD];
    unsigned na = 0, nb = 0;
    char tmp[sizeof LANG_CJK + 4];
    tk_snprintf(tmp, sizeof tmp, "%s.tmp", LANG_CJK);
    unlink(tmp); /* one a power loss left: before the room check, and with no card file too */
    lang_apps(file_in, &f);
    long size = *f.file ? cjk_head(f.file, card, &na) : -1;
    if (size < 0 || size > CJK_FONT_BYTES || !sfnt_head(card, na, (unsigned)size)) return;
    if (cjk_head(LANG_CJK, copy, &nb) == size && na == nb && !memcmp(card, copy, na)) return;
    if (!card_room(LANG_DATA, (unsigned)((size + (1 << 20) - 1) >> 20) + CJK_ROOM_MB, 0)) return;
    void *in = fopen(f.file, "rb"), *out = in ? fopen(tmp, "wb") : 0;
    char *buf = out ? calloc(1, CJK_BUF) : 0;
    int ok = buf != 0;
    for (unsigned long left = size; ok && left > 0;) {
        unsigned k = left < CJK_BUF ? (unsigned)left : CJK_BUF;
        ok = fread(buf, 1, k, in) == k && fwrite(buf, 1, k, out) == k;
        left -= k;
    }
    if (out) {
        if (fflush(out) || fsync(fileno(out))) ok = 0;
        if (fclose(out)) ok = 0;
    }
    if (in) fclose(in);
    free(buf);
    if (ok && sfnt_file(tmp) && !rename(tmp, LANG_CJK)) {
        cjk_gen++; /* script.c's cjk_font reads it, when it has none */
        return;
    }
    unlink(tmp);
}

/* language_sync's and language_removed's: the logo thread's sync and the App Store worker's can
 * run at once, and they write and delete the same copies and .tmp. Never the UI thread's: a sync
 * holds it through a CJK copy. */
static unsigned sync_lock[16]; /* a zeroed pthread mutex, 24 bytes on MIPS glibc */

/* The card mounted (system.c's logo thread) or an app installed (netupdate.c's worker): the table
 * in use and a pack's font, for right-to-left titles in any language (script.c), copied again when
 * the card's differ, so a pack's update shows from the next start. Its own scan: lg's picks are
 * the UI thread's. */
void language_sync(void) {
    char code[256], copy[96];
    lang_find_t f = { "font.ttf", "" };
    pthread_mutex_lock(sync_lock);
    unlink(LANG_FONT ".new"); /* copy_buf's, left by a power loss: gone with no card font too */
    refresh(&f, LANG_FONT, LANG_FONT_BYTES);
    cjk_sync();
    if (active(code, copy, sizeof copy)) {
        tk_snprintf(f.name, sizeof f.name, "%s.tsv", code);
        refresh(&f, copy, LANG_BYTES);
    }
    pthread_mutex_unlock(sync_lock);
}

/* Read the manifest before removal. Only discard the copies once the remove succeeds. */
int language_pack(const char *dir) {
    char raw[512], path[128], app[APP_DIR_SIZE];
    if (!dir || dir[0] != '.' || !valid_id(dir + 1)) return 0;
    card_app_dir(app, dir + 1);
    tk_snprintf(path, sizeof path, "%s/q2app", app);
    return state_read(path, raw, sizeof raw) && number(raw, "lang") == 1;
}

/* LANG without its copy reads as English. config.ini stays the UI thread's to write. */
void language_removed(void) {
    char path[128];
    pthread_mutex_lock(sync_lock); /* a sync running finishes first, so it can't publish after */
    unlink(LANG_FONT);
    unlink(LANG_CJK), unlink(LANG_CJK ".tmp");
    void *d = opendir(LANG_DATA);
    for (struct dirent *e; d && (e = readdir(d));) {
        unsigned k = strlen(e->d_name);
        if (strncmp(e->d_name, "q2-lang-", 8) || k < 12 || strcmp(e->d_name + k - 4, ".tsv"))
            continue;
        tk_snprintf(path, sizeof path, LANG_DATA "/%s", e->d_name);
        unlink(path);
    }
    if (d) closedir(d);
    pthread_mutex_unlock(sync_lock);
}
