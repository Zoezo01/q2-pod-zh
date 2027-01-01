/* A picked theme's fonts (docs/internals.md, Themes: Installed themes): the pick's copies of its
 * regular.ttf and bold.ttf (theme_pick.c), each mapped and checked as the CJK font is (face_file:
 * CT_FILE_MAX bytes at most, sfnt_whole), read once at the start after the failed-start guard
 * passes, and only while the pick's copy runs (card_theme_load's ct.store), never because a copy
 * is there. script.c's glyph hook draws a character in them where the face has it: regular's for
 * text asked in stock's default face, bold's for bold and classic-light, regular's there too when
 * the theme has no bold.ttf. A character the face lacks goes the way it went (CJK, a pack's
 * scripts). The faces are named neither default, bold nor classic-light, so script.c's tests on
 * those names never take them. The keyboard and the box typed into keep the asked face (typing),
 * so capitals show as capitals in a face that draws them as its small letters.
 * ponytail: the line's height and baseline stay the asked face's
 * (stb's vertical metrics), so FORMAT.md holds a face's ascent near stock's; a glyph that makes
 * stb fault past the guard's first seconds is not counted (the themes repo draws every glyph). */
#include "navigation.h"

static font_t *faces[2]; /* regular's, bold's (regular's without bold.ttf) */

/* card_theme_load: on, the pick's faces, after the guard passes; 0, none (drop) */
void theme_fonts(int on) {
    faces[0] = on ? face_file(CT_REGULAR, "q2-theme", CT_FILE_MAX) : 0;
    faces[1] = on ? face_file(CT_BOLD, "q2-theme", CT_FILE_MAX) : 0;
    if (!faces[1]) faces[1] = faces[0];
}

/* The text being drawn or measured is the keyboard's or an edit's: while a widget paints
 * (st.paint_w, from its background hook to its border hook), it is an edit or under a keyboard
 * window; between paints, a keyboard is in front, as stock lays an edit out again with each letter
 * typed, so its caret ends where the asked face's letters do. ponytail: text an edit is given while
 * no keyboard is in front is laid out in the theme's face until the next letter typed. */
static int typing(void) {
    widget_t *w = st.paint_w, *wm = window_manager();
    if (!w || w == wm) {
        widget_t *top = window_manager_get_top_window(wm);
        return top && !tk_strcmp(widget_get_type(top), "keyboard");
    }
    if (!tk_strcmp(widget_get_type(w), "edit")) return 1;
    while ((w = P(w, W_PARENT)))
        if (!tk_strcmp(widget_get_type(w), "keyboard")) return 1;
    return 0;
}

/* The theme's face to draw chr in for a face asked by name (font_t's name heads it) when it has
 * a glyph for chr (stock's stbtt_FindGlyphIndex on the face's stbtt_fontinfo) and the text isn't
 * the keyboard's or an edit's (typing), else 0. */
font_t *picked_face(const font_t *asked, unsigned chr) {
    const char *name = (const char *)asked;
    font_t *f = !faces[1] || !asked                                       ? 0
                : !strcmp(name, "default")                                ? faces[0]
                : !strcmp(name, "bold") || !strcmp(name, "classic-light") ? faces[1]
                                                                          : 0;
    return f && stbtt_FindGlyphIndex((const char *)f + STB_INFO, (int)chr) && !typing() ? f : 0;
}

/* A label's face in every state the labels style: the face, and px when it is not 0. */
void face_states(widget_t *w, const char *face, int px) {
    static const char *const names[] = { "style:normal:font_name", "style:focused:font_name",
                                         "style:disable:font_name" },
                             *const sizes[] = { "style:normal:font_size", "style:focused:font_size",
                                                "style:disable:font_size" };
    for (unsigned i = 0; i < sizeof names / sizeof *names; ++i) {
        widget_set_prop_str(w, names[i], face);
        if (px) widget_set_prop_int(w, sizes[i], px);
    }
}
/* The theme's font for role on w: its face (bold.ttf, classic-light.ttf: tools/build.py) when that
 * face has every character of w's text (BOLD_RANGES, CLASSIC_LIGHT_RANGES), else the next bold one
 * that does (classic-light, then bold), else stock's, which has CJK, either at FACE_FALLBACK_PCT
 * of classic-light's px; and its px, if the theme sets one. Written in every state the labels
 * style, only when the answer (face | px << 2) differs from was; returns it. A code-built row
 * passes FONT_ROW: the answer lives in its own "_font" prop with the role above it (row_faces reads
 * it), and a role the theme leaves to the style writes nothing. */
const char *const font_faces[] = { "default", "bold", "classic-light" }; /* [FONT_*] */
int theme_font(widget_t *w, int role, int was) {
    const theme_t *T = theme();
    int face = role == ROLE_HOME && card_theme_raised() ? FONT_BOLD : T->font[role];
    return font_as(w, w ? face : FONT_DEFAULT, T->font_px[role], role, was);
}
/* theme_font's answer for a face and px the caller picks (Centred Now Playing's bold title) */
int font_as(widget_t *w, int face, int px, int role, int was) {
    int row = was == FONT_ROW;
    int wanted_bold = face != FONT_DEFAULT;
    if (row) {
        if (!face && !px) {
            font_weight_mark(w, 0);
            return 0;
        }
        was = widget_get_prop_int(w, "_font", -1);
    }
    const unsigned *text = face ? widget_get_text(w) : (void *)0, none[1] = { 0 };
    if (face && !text) text = none; /* no text yet: keeps the face */
    face = script_face(face, text, -1, &px);
    /* 中文版：经典主题顶栏里落到系统字体的汉字（播放状态词/页面名）降一号 15 px，与居中时钟
     * 的 16 px 数字字高一致；简约/现代主题的 16 px 顶栏文字走 face_states 不受影响。 */
    if (face == FONT_DEFAULT && role == ROLE_BAR && px > 15) px = 15;
    /* Keep weight separately from face/size: a cached answer or a reused row can change its
     * bold intent even when its fallback face and size stay the same. */
    font_weight_mark(w, wanted_bold && face == FONT_DEFAULT);
    int answer = face | px << 2, kept = row ? answer | role << 16 : answer;
    if (!w || kept == was) return answer;
    /* NOLINTNEXTLINE(clang-analyzer-security.ArrayBound): face is a FONT_* (theme.py FONTS) */
    face_states(w, font_faces[face], px);
    if (row) widget_set_prop_int(w, "_font", kept);
    return answer;
}

/* 中文版：给经过 theme_font 的标签换文字后，按新文字重算主题字体。空标题建出来、稍后才填中文的
 * 行（设置开关、流媒体配置、Setup、应用商店副标题等）靠它把空串时留下的主题字体换回常规字号与字重；
 * theme_font 认为空串每个字符都在主题字体里，不会自行改回。没被 theme_font 管过的标签不动。 */
void theme_set_text(widget_t *w, const char *s) {
    if (!w) return;
    widget_set_text_utf8(w, s);
    int kept = widget_get_prop_int(w, "_font", -1);
    if (kept >= 0) theme_font(w, kept >> 16, FONT_ROW);
}

/* Each label under w that theme_font gave a face finds it again for its text, in its own role. */
static void row_faces(widget_t *w) {
    int kept = widget_get_prop_int(w, "_font", -1);
    if (kept >= 0) theme_font(w, kept >> 16, FONT_ROW);
    for (unsigned i = 0, n = widget_count_children(w); i < n; ++i)
        row_faces(widget_get_child(w, i));
}

/* A virtual table's bind of a pooled row (table_client's load loop, TABLE_LOAD_CALL): stock's
 * on_load_data writes the row's text with no relayout, so the faces its layout picked would stay
 * with the last text: a CJK name in Classic's face, which has none of it, drew blank (#217). */
int ringnav_table_load(void *ctx, unsigned index, widget_t *row) {
    int ret = ((int (*)(void *, unsigned, widget_t *))P(P(row, W_PARENT), TABLE_LOAD_DATA))(
        ctx, index, row);
    row_faces(row);
    return ret;
}
