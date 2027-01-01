/* The lists' row layouts: one-line and two-line rows, stock's table rows, the settings rows. */
#include "navigation.h"

static int settings_list(widget_t *w) {
    return w && !tk_strcmp(widget_get_type(w), "list_view") && !I(w, ROW_HEIGHT) &&
           I(w, LIST_DEFAULT_ITEM_HEIGHT) == geom_val(V_SET_ROW);
}

/* Only these scroll views use the inset viewport. Tables and the track panel keep their own. */
int glass_menu(widget_t *view) {
    return view && compact_glass() &&
           (settings_list(P(view, W_PARENT)) || coverflow_home_owns(view));
}

/* Cached pages behind Display must take the new inset before their return transition. */
void settings_layout(widget_t *w) {
    if (!w) return;
    if (settings_list(w)) {
        int y = theme()->set_top, h = I(w, W_H);
        if (compact_glass()) y = GLASS_MENU_TOP, h = GLASS_MENU_H;
        if (I(w, W_Y) != y || I(w, W_H) != h) widget_move_resize(w, I(w, W_X), y, I(w, W_W), h);
        return;
    }
    for (unsigned i = 0, n = widget_count_children(w); i < n; ++i)
        settings_layout(widget_get_child(w, i));
}

/* Songs' bind found no artist on the record (SONG_UNKNOWN_CALL, tools/build.py). Stock's "Unknown
 * Artist" shows only where a set keeps stock's row; under a set without text-row artwork the
 * two-line row says only what the record says, so the second line stays empty. */
void ringnav_song_unknown(const char *key, char *text, int size) {
    if (geom(G_TEXT_ART)) getFormatString(key, text, size);
}

/* Under a set without text-row artwork (Classic's), a row no taller than the pitch is one
 * line: its leading children (artwork, the playing gif; stock's choice box stays) and the text's
 * second line hide, and the title, at the set's centred y, takes their width. Stock re-showing one
 * relayouts the row, which hides it again. */
static int one_line(widget_t *row) { return !geom(G_TEXT_ART) && I(row, W_H) <= geom(G_PITCH); }
/* Under such a set, a taller row whose leading image stock gave no width (text_art 0, as Songs') is
 * two lines of text: the same children hide, its second line stays. */
int two_lines(widget_t *row) {
    if (geom(G_TEXT_ART) || I(row, W_H) <= geom(G_PITCH)) return 0;
    for (unsigned i = 0; i < widget_count_children(row); ++i) {
        widget_t *child = widget_get_child(row, i);
        if (!tk_str_start_with(widget_get_prop_str(child, "name", ""), "img_choice"))
            return !I(child, W_W);
    }
    return 0;
}

/* A row's text after its title, however deep stock nests it (view_artist): the meta role. A theme
 * with its own face there also takes it to stock's secondary grey, the theme's muted (a style's
 * white would read as black ink in Light Mode); so does a card theme's stated muted (the style
 * hook's card_theme_muted), at each layout, as no face marks the label. */
void row_meta(widget_t *w) {
    const theme_t *T = theme();
    unsigned grey = SPOT_GREY;
    int own = T->font[ROLE_META] || T->font_px[ROLE_META], muted = card_theme_muted(&grey);
    if (tk_strcmp(widget_get_type(w), "hscroll_label")) {
        for (unsigned i = 0; (own || muted) && i < widget_count_children(w); ++i)
            row_meta(widget_get_child(w, i));
        return;
    }
    int fresh = own && widget_get_prop_int(w, "_font", -1) < 0;
    theme_font(w, ROLE_META, FONT_ROW);
    if (fresh || muted) widget_set_prop_int(w, "style:normal:text_color", (int)SPOT_GREY);
}

/* The title in a row's child: the child itself, or a label one level inside it. */
static widget_t *title_in(widget_t *child) {
    if (!tk_strcmp(widget_get_type(child), "hscroll_label")) return child;
    for (unsigned i = 0; i < widget_count_children(child); ++i) {
        widget_t *label = widget_get_child(child, i);
        if (!tk_strcmp(widget_get_type(label), "hscroll_label")) return label;
    }
    return (void *)0;
}

int inset_album_px(widget_t *image) {
    int side = card_theme_album_px();
    return side && !tk_strcmp(widget_get_prop_str(image, "name", ""), "img_icon") ? side : 0;
}

/* After stock's layout: an art row's leading image and its text on the theme's columns. Stock's
 * choice box keeps stock's places. */
static void place_art_row(const theme_t *T, widget_t *row, unsigned count, widget_t *text) {
    widget_t *art = 0;
    for (unsigned i = 0; i < count && widget_get_child(row, i) != text; ++i) {
        widget_t *child = widget_get_child(row, i);
        if (!widget_get_visible(child)) continue;
        if (tk_str_start_with(widget_get_prop_str(child, "name", ""), "img_choice")) return;
        art = art ?: child;
        int x = T->art_x - I(row, W_X), side = inset_album_px(child);
        if (side) {
            /* Size the cover and its nested playing shade and GIF from the reusable row. */
            int pad = (I(row, W_H) - side) / 2;
            widget_move_resize(child, x + pad, pad, side, side);
            while (widget_count_children(child)) {
                child = widget_get_child(child, 0);
                widget_resize(child, side, side);
            }
        } else
            widget_move_resize(child, x, I(child, W_Y), I(child, W_W), I(child, W_H));
    }
    if (art)
        widget_move_resize(text, T->art_text_x - 2 - I(row, W_X), I(text, W_Y), I(text, W_W),
                           I(text, W_H));
}

/* Only audited ordinary row constructors install this per-instance layouter. Stock still
 * positions every child, skips hidden controls, and owns clone/destruction and text overflow. */
static int compact_row_layout(void *layout, widget_t *row) {
    widget_t *text = (void *)0, *title = (void *)0, *into = (void *)0; /* stock's chevron, last */
    /* Classic's playlist rows hold their children in their own places: stock's layout has none */
    if (widget_get_prop_int(P(row, W_PARENT), PL_ROW, 0)) {
        pl_fit(row);
        return 0;
    }
    unsigned count = widget_count_children(row);
    const theme_t *T = theme();
    int tall = T->art_x && I(row, W_H) > geom(G_PITCH), plain = two_lines(row), choice = 0,
        fixed = 0; /* the text's box ends at a theme's column */
    /* Names differ (view_info, viewinfo_N, ...); all seven constructors put the title
     * first, either directly in the row or one level inside its text container. */
    for (unsigned i = 0; i < count && !text; ++i) {
        widget_t *child = widget_get_child(row, i);
        if ((title = title_in(child))) text = child;
    }
    int numbered = 0;
    if (text && (plain || one_line(row))) {
        for (unsigned i = 0; i < count; ++i) {
            widget_t *child = widget_get_child(row, i);
            if (child == text) break;
            if (!tk_str_start_with(widget_get_prop_str(child, "name", ""), "img_choice"))
                widget_set_visible(child, 0, 0);
            else if (widget_get_visible(child))
                choice = 1;
        }
        for (unsigned j = 0; !plain && text != title && j < widget_count_children(text); ++j) {
            widget_t *label = widget_get_child(text, j);
            if (label == title) continue;
            if (card_theme_album_header() &&
                !tk_strcmp(widget_get_prop_str(label, "name", ""), "album_number"))
                numbered = 1;
            else
                widget_set_visible(label, 0, 0);
        }
    }
    if (text && widget_get_visible(text)) {
        int width = I(row, W_W) - 2 * B(layout, DEFAULT_LAYOUT_X_MARGIN);
        if (drill(row)) /* as if a stock img_into were the last child */
            width -=
                CHEVRON_W - B(layout, DEFAULT_LAYOUT_X_MARGIN) + B(layout, DEFAULT_LAYOUT_SPACING);
        for (unsigned i = 0; i < count; ++i) {
            widget_t *child = widget_get_child(row, i);
            if (child != text && widget_get_visible(child))
                width -= I(child, W_W) + B(layout, DEFAULT_LAYOUT_SPACING);
        }
        /* A theme's art row: its text's box on the theme's columns, hscroll_label's margin each
         * side (the move's below, after stock's layout); a two-line row's from the set's text
         * inset, unless stock's choice box shows. */
        if (tall && !plain) width = T->art_text_end - T->art_text_x + 4;
        /* stock's chevron last, as Search's Artists and Library's one-line Artists, Composers and
         * Genres: the text ends where an art row's does, not before stock's 50 px img_into */
        widget_t *last = widget_get_child(row, count - 1);
        if (last != text && widget_get_visible(last) &&
            !tk_strcmp(widget_get_prop_str(last, "image", ""), "list_into"))
            into = last;
        fixed = !choice && (plain || (into && one_line(row)));
        if (fixed) width = (into ? T->art_text_end : T->row_text_end) - geom_val(V_TEXT_X) + 2;
        if (width < 0) width = 0;
        widget_resize(text, width, I(text, W_H));
        /* Stock's rows scroll a long title once as the page opens, every row at a time, its
         * glyphs smeared over the moving clip; focus-only (no row takes AWTK focus) keeps the
         * ellipsis, as the selected row shows it. */
        hscroll_label_set_only_focus(title, 1);
        if (numbered)
            font_as(title, FONT_BOLD, 20, ROLE_TITLE, FONT_ROW);
        else
            theme_font(title, tall ? ROLE_TALL : ROLE_TITLE, FONT_ROW);
        if (title != text) {
            int available = width - I(title, W_X);
            widget_resize(title, available > 0 ? available : 0, I(title, W_H));
            for (unsigned j = 0, after = 0; j < widget_count_children(text); ++j) {
                widget_t *label = widget_get_child(text, j);
                if (label == title)
                    after = 1;
                else if (after) {
                    row_meta(label);
                    if (tall) { /* stock's second line is 151 px: it takes the box, as the title */
                        widget_resize(label, available > 0 ? available : 0, I(label, W_H));
                        for (unsigned k = 0; k < widget_count_children(label); ++k)
                            widget_resize(widget_get_child(label, k), available > 0 ? available : 0,
                                          I(widget_get_child(label, k), W_H));
                    }
                }
            }
        }
    }
    int ret =
        ((int (*)(void *, widget_t *))((const unsigned *)DEFAULT_LAYOUT_VTABLE)[2])(layout, row);
    if (tall && text && widget_get_visible(text)) place_art_row(T, row, count, text);
    /* Stock flows its chevron after the text's box, which a theme's column ends: a theme that shows
     * stock's at its own chevron_x (Compact's) puts it there, as Local Music's sits */
    if (into && T->chevron_x && !T->chevron_sel)
        widget_move_resize(into, T->chevron_x - I(row, W_X), I(into, W_Y), I(into, W_W),
                           I(into, W_H));
    /* The set's text inset (Classic's text_x, on screen, clear of the glass; the row may sit
     * in from it): text leading the row moves there, its right edge kept. Text after art or stock's
     * choice box keeps its place. */
    int tx = geom_val(V_TEXT_X);
    if (tx && text && I(text, W_X) <= B(layout, DEFAULT_LAYOUT_X_MARGIN)) {
        tx = tx > I(row, W_X) ? tx - I(row, W_X) : 0;
        widget_move_resize(text, tx, I(text, W_Y),
                           fixed ? I(text, W_W) : I(text, W_W) - (tx - I(text, W_X)), I(text, W_H));
    }
    return ret;
}

int compact_set_row_layout(widget_t *row, const char *params) {
    static unsigned vtable[8] __attribute__((section(".scratch")));
    int ret = widget_set_children_layout(row, params);
    if (ret || !row) return ret;
    void *layout = P(row, W_CHILDREN_LAYOUT);
    if (layout) {
        if (!vtable[0]) {
            memcpy(vtable, (const void *)DEFAULT_LAYOUT_VTABLE, sizeof(vtable));
            vtable[2] = (unsigned)compact_row_layout;
        }
        P(layout, CHILDREN_LAYOUT_VTABLE) = vtable;
    }
    return ret;
}

/* Stock's own table rows (ipod.json stock_row_layout_calls), under a set that re-pitches them. */
int stock_set_row_layout(widget_t *row, const char *params) {
    return geom_val(V_STOCK_ROW) < SET_STOCK_ROW ? compact_set_row_layout(row, params)
                                                 : widget_set_children_layout(row, params);
}

/* ... whose titles are bound with no relayout (stock_row_text_calls), so the face that has the
 * text's characters is found here. Queue's label, alone in its button at x 10, goes to the set's
 * text inset. */
int stock_row_text(widget_t *label, const char *text) {
    int ret = widget_set_text_utf8(label, text);
    if (geom_val(V_STOCK_ROW) < SET_STOCK_ROW) {
        theme_font(label, ROLE_TITLE, FONT_ROW);
        if (I(label, W_X) == 10) {
            int x = geom_val(V_TEXT_X) - SET_STOCK_X;
            widget_move_resize(label, x, 0, I(label, W_W) + 10 - x, I(label, W_H));
        }
    }
    return ret;
}

/* Queue's title, which stock prints with "%s" (stock_row_title_calls) outside a folder play: a
 * song queued from Folders into another queue (folder_tracks) has a record with none, and glibc
 * prints a NULL as "(null)". Empty, it takes stock's own way for an untagged file, the row named
 * by its file name. */
int stock_row_title(char *buf, unsigned size, const char *fmt, const char *title) {
    return tk_snprintf(buf, size, "%s", title ? title : "");
}

/* ... whose style stock then picks, after the title on each bind: the playing row's red, which the
 * build turns white for every theme (ipod.json), so a play mark goes before its title: every face
 * a row takes has one (the build draws Classic's: tools/build.py play_mark), so the title keeps the
 * face stock_row_text gave it. It keeps its colour under a set that re-pitches the rows; the style
 * hook takes it from there, as any stock red. Inline, as the row's font is, and written on each
 * bind, as the rows are reused. */
int stock_row_style(widget_t *label, const char *style) {
    int ret = widget_use_style(label, style), playing = !tk_strcmp(style, "s_scrlabel_red24l");
    if (playing) {
        char text[512] = "\xe2\x96\xb6 "; /* U+25B6; stock binds at most this much title */
        widget_get_text_utf8(label, text + 4, sizeof text - 4);
        widget_set_text_utf8(label, text);
    }
    if (geom_val(V_STOCK_ROW) < SET_STOCK_ROW)
        widget_set_prop_int(label, "style:normal:text_color",
                            (int)RGBA(playing ? STOCK_RED : 0xffffff));
    return ret;
}

/* More's speed row: its four 42 x 61 buttons can't take the pitch, so it stays stock's height,
 * over the set's rows. Its icon goes and its labels take the row's fonts, each box holding its
 * font and ending before the first button. */
void stock_more_speed(widget_t *win) {
    widget_t *first =
        geom_val(V_STOCK_ROW) < SET_STOCK_ROW ? widget_lookup(win, "img_forward_0", 1) : (void *)0;
    if (!first) return;
    widget_t *button = P(first, W_PARENT), *row = P(button, W_PARENT);
    int x = geom_val(V_TEXT_X) - I(button, W_X), labels = 0;
    widget_resize(row, I(row, W_W), SET_STOCK_ROW);
    for (unsigned i = 0, n = widget_count_children(button); i < n; ++i) {
        widget_t *c = widget_get_child(button, i);
        if (I(c, W_W) == SET_STOCK_ICON) widget_set_visible(c, 0, 0);
        if (tk_strcmp(widget_get_type(c), "hscroll_label")) continue;
        if (!labels++)
            widget_move_resize(c, x, 8, I(first, W_X) - x - 2, 28);
        else
            widget_move_resize(c, x, 43, I(c, W_W), 18);
        theme_font(c, ROLE_META, FONT_ROW); /* the row's 27 px wouldn't fit before the buttons */
    }
}
/* More's rows that open a screen, under a selected-only chevron: page_into's mark on the list item.
 * Their kind is read here, once, so no paint compares a string. */
void stock_more_into(widget_t *win) {
    widget_t *view = theme()->chevron_sel ? widget_lookup(win, "scroll_view_more", 1) : (void *)0;
    if (!view || widget_count_children(view) != PLAYMORE_COUNT) return;
    for (unsigned i = 0; i < PLAYMORE_COUNT; ++i) {
        int kind = ((const int *)PLAYMORE_ROWS)[i];
        if (kind >= PLAYMORE_INTO_FIRST && kind <= PLAYMORE_INTO_LAST)
            widget_set_visible(image_create(widget_get_child(view, i), 302, 0, 50, 0), 0, 0);
    }
}

/* Settings rows (docs/ipod.md#settings). One stock child in row coordinates: full-height children
 * fill the row and shorter ones keep their centre; the icon shrinks to the set's icon size, or
 * hides at 0; text starts at the corner-safe column; children from SET_RIGHT_SIDE, and wide ones'
 * right edges, move with the trailing image by `shift`, never past the text margin. */
static void set_child(widget_t *c, int row_w, int row_h, int shift) {
    int x = I(c, W_X), y = I(c, W_Y), w = I(c, W_W), h = I(c, W_H), right = x + w;
    /* Streaming's rows, taller than the set's, have an icon in a set with none */
    int stream = row_h == geom_val(V_STREAM_ROW) && row_h != geom_val(V_SET_ROW),
        icon = stream ? SET_ICON : geom_val(V_SET_ICON),
        art_x = stream ? theme()->art_x : 0; /* the theme's art columns are Streaming's alone */
    const theme_t *T = theme();
    /* A set without settings icons: any image leading the row goes, whatever its width (a paired
     * device's 50 px one), and text after one starts at the text column. A payload picker's mark
     * (Theme, Key Lock) stays, in the column of stock's own marks. */
    if (!icon && x < SET_RIGHT_SIDE && !tk_strcmp(widget_get_type(c), "image")) {
        const char *image = widget_get_prop_str(c, "image", "");
        if (!tk_strcmp(image, "select") || !tk_strcmp(image, "unselect"))
            widget_move_resize(c, row_w - SET_EDGE - 50, 0, 50, row_h);
        else
            widget_set_visible(c, 0, 0);
        return;
    }
    if (h >= SET_STOCK_BODY) {
        y = 0;
        h = row_h;
    } else
        y -= (SET_STOCK_BODY - row_h) / 2;
    if (w == SET_STOCK_ICON && !tk_strcmp(widget_get_type(c), "image")) {
        if (!icon) {
            widget_set_visible(c, 0, 0);
            return;
        }
        /* the build pre-sizes the audited icons to SET_ICON, so they draw 1:1; any other one scales
         * down */
        image_set_draw_type(c, IMAGE_DRAW_SCALE_DOWN);
        /* a theme's art rows' columns: its cover's, and its text's less hscroll_label's margin */
        widget_move_resize(c, art_x ? art_x : SET_ICON_X, (row_h - icon) / 2, icon, icon);
        return;
    }
    int label = !tk_strcmp(widget_get_type(c), "hscroll_label");
    int text = label && !icon && compact_glass() ? GLASS_MENU_TEXT : SET_TEXT_X;
    int left = x >= SET_RIGHT_SIDE ? SET_STOCK_X + x + shift
               : x > SET_STOCK_ICON / 2 + 10 /* after a stock icon at x 10 */
                   ? (!icon   ? text
                      : art_x ? T->art_text_x - 2
                              : SET_ICON_X + icon + SET_GAP) +
                         x - (SET_STOCK_ICON + 20)
                   : text + x - 10;
    if (!icon && left < text) left = text;
    right = right >= SET_RIGHT_SIDE ? SET_STOCK_X + right + shift : right + left - x;
    if (right > row_w - text) right = row_w - text;
    widget_move_resize(c, left, y, right > left ? right - left : 0, h);
    if (label) theme_font(c, ROLE_TITLE, FONT_ROW);
}

/* The row's stock settings button (SET_STOCK_X, SET_STOCK_W), or none: a row already mapped, or one
 * another builder made, which keeps its own height and geometry. */
static widget_t *set_button(widget_t *item) {
    if (tk_strcmp(widget_get_type(item), "list_item")) return (void *)0;
    for (unsigned i = 0; i < widget_count_children(item); ++i) {
        widget_t *b = widget_get_child(item, i);
        if (I(b, W_X) == SET_STOCK_X && I(b, W_W) == SET_STOCK_W &&
            !tk_strcmp(widget_get_type(b), "button"))
            return widget_lookup(b, "img_forward_0", 0) ? (void *)0 : b; /* stock_more_speed */
    }
    return (void *)0;
}

/* The stock button spans the row; its children follow. Once mapped it no longer matches, so a later
 * layout leaves it alone; the builders give its children no self_layout, so nothing lays them out
 * again. */
static void set_row(widget_t *item) {
    int row_w = I(item, W_W), row_h = I(item, W_H);
    widget_t *b = set_button(item);
    if (b) {
        int trail = SET_STOCK_TRAIL; /* the rightmost trailing image sets the right column */
        unsigned n = widget_count_children(b);
        for (unsigned j = 0; j < n; ++j) {
            widget_t *c = widget_get_child(b, j);
            if (I(c, W_W) == 50 && I(c, W_X) >= SET_RIGHT_SIDE && I(c, W_X) > trail &&
                !tk_strcmp(widget_get_type(c), "image"))
                trail = I(c, W_X);
        }
        widget_move_resize(b, 0, 0, row_w, row_h);
        int chevron_x = theme()->chevron_x;
        /* a theme that shows stock's > puts it in its lists' column, a pixel right of the trailing
         * column: its chevron_x (Compact's), else Local Music's 302 (Minimal's and Modern's) */
        int into_x = theme()->chevron_sel ? 0 : chevron_x ? chevron_x : 302;
        for (unsigned j = 0; j < n; ++j) {
            widget_t *c = widget_get_child(b, j);
            set_child(c, row_w, row_h, row_w - SET_EDGE - 50 - SET_STOCK_X - trail);
            if (into_x && !tk_strcmp(widget_get_prop_str(c, "image", ""), "list_into"))
                widget_move_resize(c, into_x - I(item, W_X), I(c, W_Y), I(c, W_W), I(c, W_H));
        }
        /* a marked row's text ends before the chevron's box, as row_into's; stock's box has no x */
        if (chevron_x && into_mark(item))
            for (unsigned j = 0; j < n; ++j) {
                widget_t *c = widget_get_child(b, j);
                if (!tk_strcmp(widget_get_type(c), "hscroll_label"))
                    widget_resize(c, chevron_x - 1 - I(c, W_X), I(c, W_H));
            }
    }
}

/* A settings row's height: h, or two of them where it is too short for a stock row with a detail
 * line under its title (Bluetooth's Quality), which would run into the next row. */
static int set_row_h(widget_t *button, int h) {
    if (2 * h > SET_STOCK_BODY) return h;
    for (unsigned i = 0, n = widget_count_children(button); i < n; ++i) {
        widget_t *c = widget_get_child(button, i);
        if (I(c, W_Y) >= SET_STOCK_BODY / 2 && !tk_strcmp(widget_get_type(c), "hscroll_label"))
            return 2 * h;
    }
    return h;
}

/* The list_view layouter's vtable slot. A list whose asset default_item_height is the set's
 * settings row (only the iPod settings pages) gets settings rows: items stock made SET_STOCK_ROW
 * high take it before the stock layout stacks them and sizes the scroll view, then each row is
 * mapped. Settings code never moves, resizes or scrolls its rows afterwards
 * (docs/ipod.md#settings). A set whose pitch is its settings row (Classic) gives every re-pitched
 * list an item_height (tools/ipod.py), which stock forces on each row: a grid's rows (the artist
 * page's albums, 160 px list_items of 110 px tiles) keep their own height, or each would be one
 * pitch high, and stock's list painter, which culls a row by its own box, would skip the tiles'
 * covers and names wherever a repaint misses that box, under the selection card it paints. */
int ipod_list_layout(void *layout, widget_t *view) {
    widget_t *list = view ? P(view, W_PARENT) : (void *)0;
    int settings = settings_list(list);
    /* Streaming's list: settings rows at the set's stream_row (52 under the classic-light set),
     * matched by name, at layout time only. Its list on Home's window matches too, but its buttons
     * are Home's by then (coverflow_home.c home_fill), so set_button leaves them alone. */
    int row = view && !tk_strcmp(widget_get_prop_str(view, "name", ""), "scroll_view_streamsset")
                  ? geom_val(V_STREAM_ROW)
              : settings ? geom_val(V_SET_ROW)
                         : 0;
    if (settings) {
        settings_layout(list);
        if (compact_glass() && I(view, W_H) != I(list, W_H))
            widget_resize(view, I(view, W_W), I(list, W_H));
    }
    unsigned n = row ? widget_count_children(view) : 0;
    for (unsigned i = 0; i < n; ++i) {
        widget_t *item = widget_get_child(view, i);
        widget_t *button = I(item, W_H) == SET_STOCK_ROW ? set_button(item) : (void *)0;
        if (button) I(item, W_H) = set_row_h(button, row);
    }
    int forced = list ? I(list, ROW_HEIGHT) : 0, grid = 0; /* list_view's item_height */
    for (unsigned i = 0, k = forced ? widget_count_children(view) : 0; i < k && !grid; ++i) {
        widget_t *item = widget_get_child(view, i),
                 *b = widget_count_children(item) ? widget_get_child(item, 0) : (void *)0;
        grid = b && !tk_strcmp(widget_get_type(b), "button") && tile_in(b, list);
    }
    if (grid) I(list, ROW_HEIGHT) = 0; /* this layout only: settings_list reads it */
    int ret = ((int (*)(void *, widget_t *))LIST_VIEW_LAYOUT)(layout, view);
    if (grid) I(list, ROW_HEIGHT) = forced;
    /* Stock neither places nor sizes a hidden row (no keep_invisible): mapped at 0x0 its button
     * would stay empty once shown (Display's Accent), so it is mapped after its first layout. */
    for (unsigned i = 0; i < n; ++i) {
        widget_t *item = widget_get_child(view, i);
        if (widget_get_visible(item)) set_row(item);
    }
    /* A set at stock's pitch (Minimal, Modern) keeps stock's lists of its 78 px rows (More, Update
     * Library, Lock Screen): each row's button, at the top of the row, is centred in the row the
     * selection fills. */
    for (unsigned i = 0, k = list && !row && geom_val(V_STOCK_ROW) == SET_STOCK_ROW &&
                                     I(list, LIST_DEFAULT_ITEM_HEIGHT) == SET_STOCK_ROW
                                 ? widget_count_children(view)
                                 : 0;
         i < k; ++i) {
        widget_t *item = widget_get_child(view, i),
                 *b = I(item, W_H) == SET_STOCK_ROW ? set_button(item) : (void *)0;
        if (b && !I(b, W_Y))
            widget_move_resize(b, I(b, W_X), (SET_STOCK_ROW - I(b, W_H)) / 2, I(b, W_W), I(b, W_H));
    }
    return ret;
}
