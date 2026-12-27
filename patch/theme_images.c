/* Transform decoded theme icons and artwork before the image manager caches them. */
#include "navigation.h"

/* 1 if name is one of the settings rows' category icons (SETTINGS_ICON_NAMES in stock.h, from
 * ipod.json): their red is a category colour, like the purple and orange ones, not an accent. */
static int settings_icon(const char *name) { return named_in(SETTINGS_ICON_NAMES, name); }

/* Stock steps by a truncated scale, sampling the top left of each pixel. Put a
 * bilinear sample of its centre there once, before caching. When shrinking,
 * each write is behind the next read, so the input buffer doubles as output. */
static void smooth_thumbnail(unsigned char *px, int w, int h, int stride, int side) {
    if (w <= side || h <= side) return;
    int dx = (w << 16) / side, dy = (h << 16) / side;
    for (int y = 0; y < side; ++y) {
        int v = (y * dy + dy / 2 - 32768 + 128) >> 8, fy = v & 255;
        unsigned char *row = px + (y * dy >> 16) * stride;
        for (int x = 0; x < side; ++x) {
            int u = (x * dx + dx / 2 - 32768 + 128) >> 8, fx = u & 255;
            const unsigned char *a = px + (v >> 8) * stride + 4 * (u >> 8), *b = a + stride;
            unsigned char *d = row + 4 * (x * dx >> 16);
            for (int c = 0; c < 4; ++c) {
                int top = a[c] * (256 - fx) + a[c + 4] * fx;
                int bottom = b[c] * (256 - fx) + b[c + 4] * fx;
                d[c] = (unsigned char)((top * (256 - fy) + bottom * fy + 32768) >> 16);
            }
        }
    }
}

/* Clamp straight alpha to the arc coverage. For inset albums, mirror on the displayed
 * square and mark the source pixels stock samples. Scaling skips the last row and column. */
static void round_corners(unsigned char *px, int w, int h, int stride, int alpha, int side) {
    int r = (side ?: (w < h ? w : h)) * NP_ART_RADIUS / NP_ART_RADIUS_AT;
    for (int y = 0; y < r; ++y) {
        int out = arc_out(r, y);
        for (int x = 0; x <= out / 16; ++x) {
            unsigned coverage = x < out / 16 ? 0 : (unsigned)(16 - (out & 15)) * 255 / 16;
            for (int c = 0; c < 4; ++c) {
                int u = c & 2 ? (side ?: w) - 1 - x : x, v = c & 1 ? (side ?: h) - 1 - y : y;
                if (side) u = u * w / side, v = v * h / side;
                unsigned char *a = px + v * stride + u * 4 + alpha;
                if (*a > coverage) *a = (unsigned char)coverage;
            }
        }
    }
}

/* Stock's disc placeholders where the art follows Corners (ipod_square_art): Now Playing's, the
 * full-screen art's, Cover Flow's and a source's (PLACEHOLDER), the album grids' and rows'. Under
 * square art their transparent rounded corners are filled with their own top edge's grey, so
 * they are square as the real covers there; the opaque flag set, as nothing shows through. */
static void square_disc(const char *name, void *bitmap, const unsigned char at[4]) {
    static const char *const discs[] = { "play_defaultcover", "default_bigcover", PLACEHOLDER,
                                         "default_album_big", "default_album_small" };
    unsigned i = 0;
    while (i < sizeof discs / sizeof *discs && tk_strcmp(name, discs[i])) ++i;
    if (i == sizeof discs / sizeof *discs) return;
    int w = I(bitmap, 0), h = I(bitmap, 4), stride = bitmap_get_line_length(bitmap);
    unsigned char *px = cover_rows(w, h, stride) ? bitmap_lock_buffer_for_write(bitmap) : (void *)0;
    if (!px) return;
    const unsigned char *edge = px + 4 * (w / 2);
    if (edge[at[3]] == 255) {
        for (int y = 0; y < h; ++y)
            for (unsigned char *p = px + y * stride, *end = p + 4 * w; p < end; p += 4) {
                unsigned a = p[at[3]];
                if (a == 255) continue; /* the whole interior */
                if (!a) {
                    for (int c = 0; c < 4; ++c) p[c] = edge[c];
                    continue;
                }
                for (int c = 0; c < 3; ++c)
                    p[at[c]] =
                        (unsigned char)((p[at[c]] * a + edge[at[c]] * (255 - a) + 127) / 255);
                p[at[3]] = 255;
            }
        *(unsigned short *)((char *)bitmap + 0xc) |= 1;
    }
    bitmap_unlock_buffer(bitmap);
}

/* Zeroes every pixel of a decoded 32-bit bitmap (bitmap_t w @0, h @4), alpha included, row padding
 * kept, and clears its opaque flag (@0xc bit 0) as round_corners' callers do: it draws nothing. */
static void clear_bitmap(void *bitmap) {
    unsigned char *px = bitmap_lock_buffer_for_write(bitmap);
    if (!px) return;
    unsigned stride = bitmap_get_line_length(bitmap);
    for (int y = 0; y < I(bitmap, 4); ++y) memset(px + y * stride, 0, 4 * (unsigned)I(bitmap, 0));
    *(unsigned short *)((char *)bitmap + 0xc) &= ~1u;
    bitmap_unlock_buffer(bitmap);
}

/* Scales a decoded 32-bit bitmap (at most 64 px square; alpha at byte a of each pixel) into a to x
 * to square at its middle, each pixel the alpha-weighted mean of the pixels it covers (a straight
 * or a premultiplied colour alike), the rest cleared, and clears its opaque flag. */
static void shrink_centred(void *bitmap, int to, int a) {
    static unsigned char src[64 * 64 * 4]; /* the UI thread's */
    int w = I(bitmap, 0), h = I(bitmap, 4), stride = bitmap_get_line_length(bitmap);
    int premul = *(unsigned short *)((char *)bitmap + 0xc) & BITMAP_PREMULTI;
    unsigned char *px = w <= 64 && h <= 64 && 0 < to && to < w && to < h
                            ? bitmap_lock_buffer_for_write(bitmap)
                            : (void *)0;
    if (!px) return;
    for (int y = 0; y < h; ++y) memcpy(src + 4 * w * y, px + stride * y, 4u * (unsigned)w);
    for (int y = 0; y < h; ++y)
        for (int x = 0; x < w; ++x) {
            unsigned sum[4] = { 0 }, n = 0;
            int sx = x - (w - to) / 2, sy = y - (h - to) / 2;
            if (sx >= 0 && sy >= 0 && sx < to && sy < to)
                for (int v = sy * h / to; v < (sy + 1) * h / to; ++v)
                    for (int u = sx * w / to; u < (sx + 1) * w / to; ++u, ++n)
                        for (int c = 0; c < 4; ++c) {
                            const unsigned char *p = src + 4 * (w * v + u);
                            sum[c] += c == a || premul ? p[c] : p[c] * p[a];
                        }
            unsigned char *d = px + stride * y + 4 * x;
            for (int c = 0; c < 4; ++c)
                d[c] = (unsigned char)(!n                 ? 0
                                       : c == a || premul ? sum[c] / n
                                       : sum[a]           ? sum[c] / sum[a]
                                                          : 0);
        }
    *(unsigned short *)((char *)bitmap + 0xc) &= ~1u;
    bitmap_unlock_buffer(bitmap);
}

/* An art_final theme's own image: Classic's classic_light_, the flat look's FLAT_ART, either with
 * both */
static int final_art(const theme_t *t, const char *name) {
    unsigned p = t->painter[PAINT_PAGES];
    if (!t->art_final && qs_flat() && tk_str_start_with(name, FLAT_ART)) return 1;
    return t->art_final &&
           ((p & PAGES_CLASSIC_LIGHT && tk_str_start_with(name, "classic_light_")) ||
            (p & PAGES_FLAT && tk_str_start_with(name, FLAT_ART)));
}
/* The colour a selected row's own glyph takes, its text's: Classic's chevron on a pale accent's
 * band, dark as its text, and on a card theme's selection (SCHEME_SEL) a stock image by path, in
 * LIST_INTO_WHITE's folder (paint_chevrons', paint_into's and paint_radio's, drawn on that row
 * alone); -1: its own. */
static int pale_chevron(const scheme_t *S, const char *name, unsigned format) {
    return format < 4 && name &&
                   ((S->flags & SCHEME_SEL && !strncmp(name, LIST_INTO_WHITE, STOCK_XX)) ||
                    ((S->flags & SCHEME_CUSTOM || bright_tone(S->tones[0])) &&
                     !tk_strcmp(name, "classic_light_chevron")))
               ? (int)sel_text(S)
               : -1;
}
/* ringnav_image_add's colouring of an image in mark (pale_chevron's, or a codec badge's ink): one
 * its locked pixels, o their channels' offsets. A switch's (card_theme_knob) white pixels take
 * tint[1], the select's, the rest tint[0], and each pixel mixes the two by its whiteness, from its
 * track's (lo: the least channel of its darkest opaque pixel, a first pass) to white, so the knob's
 * edge stays soft; its soft rim goes opaque over the row's colour (the select), so stock's plain
 * image under it doesn't show. ponytail: a select.png that isn't the select's colour behind the
 * switch gets that rim in the select's; read the row's pixels if a theme needs it. */
static void mark_image(const scheme_t *sc, const char *name, unsigned mark, void *bitmap,
                       unsigned char *one, const unsigned char *o) {
    int premul = *(unsigned short *)((char *)bitmap + 0xc) & BITMAP_PREMULTI;
    unsigned tint[2] = { mark, mark }, lo = 255, stride = bitmap_get_line_length(bitmap);
    int knob = card_theme_knob(sc, name, tint);
    if (knob && card_theme_glass() &&
        named_in("switch_on.png\0switch_off.png\0", name + STOCK_XX) &&
        glass_switch(bitmap, one, o, !tk_strcmp(name + STOCK_XX, "switch_on.png"), tint))
        return;
    for (int pass = !knob; pass < 2; ++pass)
        for (int y = 0; y < I(bitmap, 4); ++y)
            for (unsigned char *p = one + y * stride, *end = p + 4 * I(bitmap, 0); p < end;
                 p += 4) {
                unsigned a = p[o[3]], c = tint[0];
                if (knob) {
                    unsigned m = p[o[0]] < p[o[1]] ? p[o[0]] : p[o[1]];
                    if (p[o[2]] < m) m = p[o[2]]; /* the least channel */
                    if (!pass) {
                        if (a == 255 && m < lo) lo = m;
                        continue;
                    }
                    if (premul && a) m = m * 255 / a; /* straight: m is at most a */
                    c = mix(c, tint[1], m > lo ? (int)((m - lo) * 255 / (255 - lo)) : 0, 255);
                    if (a) c = mix(tint[1], c, (int)a, 255), p[o[3]] = 255, a = 255;
                }
                for (int k = 0; k < 3; ++k) {
                    unsigned v = c >> (16 - 8 * k) & 255;
                    p[o[k]] = (unsigned char)(premul ? v * a / 255 : v);
                }
            }
}
/* Does the image hold a pixel the accent changes? A control or button needs only that
 * answer (*white starts true). Other images also need to know about an opaque white glyph. */
static int image_has_red(void *bitmap, unsigned char *data, unsigned stride, const unsigned char *o,
                         unsigned tone, int *white) {
    int red = 0;
    for (int y = 0; y < I(bitmap, 4); ++y)
        for (unsigned char *p = data + y * stride, *end = p + 4 * I(bitmap, 0); p < end; p += 4) {
            unsigned c = p[o[0]] | p[o[1]] << 8 | p[o[2]] << 16;
            if ((c == 0xffffff || c == 0x7f7f7f) && p[o[3]] == 255) /* or a pressed disc's */
                *white = 1;
            else if (!red && red_map(c, tone, 0xffffff, 0) != c)
                red = 1;
            if (red && *white) return 1;
        }
    return red;
}
/* The plain names that monochrome icons grey in the accent's pass; the discs (icon) are
 * card_theme_disc's. */
static int mono_name(const char *name) {
    return (tk_str_start_with(name, "navbar_") || tk_str_start_with(name, "home_") ||
            tk_str_start_with(name, "img_") || tk_str_start_with(name, "drop_") ||
            tk_str_start_with(name, "play_") || tk_str_start_with(name, "playlist_") ||
            tk_str_start_with(name, "stream_") || tk_str_start_with(name, "tidal_") ||
            tk_str_start_with(name, "btn_") || tk_str_start_with(name, "bt_") ||
            tk_str_start_with(name, "singer_") || tk_str_start_with(name, "song_") ||
            tk_str_start_with(name, "album_") || tk_str_start_with(name, "search") ||
            named_in("airplay\0dlna\0wifitransport\0", name)) &&
           !named_in("play_defaultcover\0playlist_default\0tidal_user\0", name) &&
           !tk_str_start_with(name, "tidal_shan");
}
/* Minimal: a card app's Streaming icon (addon.c, a file:// image) greys as Streaming's own stream_
 * icons do (mono_name), so its row matches theirs; Classic keeps its colours. */
static void grey_app_icon(void *bitmap, const unsigned char *o, unsigned tint) {
    int w = I(bitmap, 0), h = I(bitmap, 4), stride = bitmap_get_line_length(bitmap);
    unsigned char *px = cover_rows(w, h, stride) ? bitmap_lock_buffer_for_write(bitmap) : (void *)0;
    if (!px) return;
    for (int y = 0; y < h; ++y)
        for (unsigned char *p = px + y * stride, *end = p + 4 * w; p < end; p += 4) {
            unsigned c = mono_icon(p[o[0]], p[o[1]], p[o[2]], tint, 0);
            p[o[0]] = (unsigned char)c;
            p[o[1]] = (unsigned char)(c >> 8);
            p[o[2]] = (unsigned char)(c >> 16);
        }
    bitmap_unlock_buffer(bitmap);
}
/* Light Mode: a theme image without colour that is mostly glyph (marks, chevrons, spinners) flips
 * as the colours do. One with a grey or dark disc or plate (LIGHT_SURFACE) keeps its white glyph
 * (on a card theme's dark page it flips too: its black takes the page, its white stays). Quick
 * Settings' inactive discs (control) flip whole: a light disc under a dark glyph, as the active
 * ones stand out in the accent. Premultiplied pixels (bitmap_t flags @0xc) flip their straight
 * colour. */
static void paper_flip(void *bitmap, const scheme_t *sc, const unsigned char *o, int control) {
    unsigned char *ink = bitmap_lock_buffer_for_write(bitmap);
    if (!ink) return;
    unsigned fp = sc->paper, fi = sc->ink; /* o[c]: r, g, b, so their bytes high first */
    int w = I(bitmap, 0), h = I(bitmap, 4), stride = bitmap_get_line_length(bitmap);
    int premul = *(unsigned short *)((char *)bitmap + 0xc) & BITMAP_PREMULTI, solid = 0, hue = 0;
    for (int y = 0; !hue && y < h; ++y)
        for (unsigned char *p = ink + y * stride, *end = p + 4 * w; p < end; p += 4) {
            int a = p[o[3]], r = p[o[0]], g = p[o[1]], b = p[o[2]];
            if (a < 128) continue;
            int hi = r > g ? (r > b ? r : b) : (g > b ? g : b),
                lo = r < g ? (r < b ? r : b) : (g < b ? g : b);
            if (premul) hi = hi * 255 / a, lo = lo * 255 / a;
            hue |= hi - lo > LIGHT_CHROMA;
            solid += (premul ? (r * 299 + g * 587 + b * 114) / a * 255 / 1000
                             : (r * 299 + g * 587 + b * 114) / 1000) < LIGHT_GLYPH;
        }
    /* a dark card page (st.card_page 1) flips the plated ones too */
    for (int y = 0;
         !hue && (control || st.card_page == 1 || solid * LIGHT_SURFACE < w * h) && y < h; ++y)
        for (unsigned char *p = ink + y * stride, *end = p + 4 * w; p < end; p += 4)
            for (int c = 0, a = p[o[3]]; c < 3 && a; ++c) {
                unsigned pc = fp >> (16 - 8 * c) & 255, ic = fi >> (16 - 8 * c) & 255;
                p[o[c]] = (unsigned char)(premul ? flip_v(p[o[c]] * 255u / a, pc, ic) * a / 255
                                                 : flip_v(p[o[c]], pc, ic));
            }
    bitmap_unlock_buffer(bitmap);
}
/* Decoded theme images are mapped once, before the image manager caches them. Only a plain asset
 * name is the theme's: covers by path or URL (a '/' or ':') never are. Minimal also greys built-in
 * navigation/control icons; category discs keep white glyphs, warning batteries keep their colours.
 * The confirm pop-up's discs (CONFIRM_IMAGE*) take the dark CONFIRM_SURFACE under every accent,
 * Crimson included, so their white glyphs stay legible. The quick settings' active controls
 * (DROPDOWN_IMAGE*, not the brightness suns) take the accent's red tone like everything else red,
 * but their white glyph turns CONFIRM_SURFACE on a tone brighter than GLYPH_LIGHT_MAX (Graphite's
 * silver), so an active disc stands apart from the grey inactive ones and its glyph stays legible.
 * Any other red under white (a switch's knob, a disc's glyph, a BUTTON_IMAGE*'s label) is a surface
 * and takes the light tone, which keeps the white legible; red marks on their own keep the red
 * tone. bitmap_t: w @0, h @4, format @0xe; the 32-bit formats 1-4 hold r, g, b at these byte
 * offsets. */
int ringnav_image_add(void *manager, const char *name, void *bitmap) {
    static const unsigned char at[4][4] = BITMAP_RGBA_AT;
    unsigned format = bitmap ? *(unsigned short *)((char *)bitmap + 0xe) - 1u : 4,
             preset = accent();
    const theme_t *T = theme();
    const scheme_t *sc = scheme(); /* scheme preset (accent()) in the half Light Mode picks */
    unsigned char *data = (void *)0;
    /* Before the manager copies bitmap_t: cached flags must agree with the new alpha. These
     * paths are stock's album/artist thumbnails, Folder view's (.downpic/fd*, its cover
     * thread's) and a playlist's row art (playlist_art.c, pl_ and plc_, the _s.jpg ones: Cover
     * Flow insets its covers' own corners); playing covers are rounded after scaling. */
    int valid = format < 4 && name, square_art = valid && ipod_square_art();
    int album = valid && tk_str_start_with(name, "file:///mnt/mmc/.sldp/");
    int side = valid ? card_theme_album_px() : 0;
    int disc = side && !tk_strcmp(name, "default_album_small");
    int thumb = side && (disc || (album && tk_str_end_with(name, "0.jpg")));
    if (square_art || disc) square_disc(name, bitmap, at[format]);
    if (valid && (thumb || !square_art) &&
        (disc || album || tk_str_start_with(name, "file:///mnt/mmc/.downpic/fd") ||
         (tk_str_start_with(name, "file:///mnt/mmc/.coverflow/pl") &&
          tk_str_end_with(name, "_s.jpg")))) {
        int w = I(bitmap, 0), h = I(bitmap, 4), stride = bitmap_get_line_length(bitmap);
        if (cover_rows(w, h, stride)) {
            unsigned char *px = bitmap_lock_buffer_for_write(bitmap);
            if (px) {
                if (thumb) smooth_thumbnail(px, w, h, stride, side);
                if (!square_art) {
                    round_corners(px, w, h, stride, at[format][3], thumb ? side : 0);
                    *(unsigned short *)((char *)bitmap + 0xc) &= ~1u;
                }
                bitmap_unlock_buffer(bitmap);
            }
        }
    }
    const char *s = name;
    int dark = s && tk_str_start_with(s, CONFIRM_IMAGE);
    int control = s && tk_str_start_with(s, DROPDOWN_IMAGE) && !tk_str_start_with(s, DROPDOWN_SUN);
    int paper = ipod_paper(); /* Light Mode, a card page: tone_of's tones, flipped as drawn */
    int custom = sc->flags & SCHEME_CUSTOM;
    unsigned tone = dark     ? CONFIRM_SURFACE
                    : custom ? sc->tones[TONE_RED]
                             : flip_if(paper, tone_of(tones_of(preset), TONE_RED)),
             glyph = 0xffffff,
             light = custom ? tone : flip_if(paper, tone_of(tones_of(preset), TONE_LIGHT));
    if (control && bright_tone(tone)) glyph = CONFIRM_SURFACE;
    while (s && *s && *s != '/' && *s != ':') ++s;
    /* Home: Carousel's cards keep stock's colours in every Theme, accent and Light Mode; its white
     * arrows (menu_left, menu_right) still flip in Light Mode, or they vanish on the paper */
    if (s && !*s && tk_str_start_with(name, "menu_") && !named_in("menu_left\0menu_right\0", name))
        s = (void *)0;
    /* art_final, Classic Light's and the flat look's (tools/theme.py refuses it for another theme),
     * and so on its Status Bar under any theme: its own images (tools/art.py) are final, but for
     * Sort's bars and the volume's speakers: marks on the paper, in the half's ink */
    if (s && !*s && (final_art(T, name) || final_art(bar_theme(), name)) &&
        tk_strcmp(name, "classic_light_sort_bars") &&
        !tk_str_start_with(name, "classic_light_vol_"))
        s = (void *)0;
    /* Minimal: the codec badges (img_flac, img_mp3, ...: red with the name cut out) take the
     * secondary text's grey, legible on the black list and on the selected row's off-white card. */
    if (s && !*s && tk_str_start_with(name, "img_") &&
        !named_in("img_delete\0img_edit\0img_morefolder\0img_path\0", name) && !dark &&
        T->icons_badge_muted)
        tone = sc->muted;
    /* Minimal: the settings icons' coloured discs all turn MINIMAL_CHEVRON, like list_into's ink
     * and stock's grey list discs. The Bluetooth rows' white marks (device, refresh) and
     * list_delete (paint_radio's) take list_into's ink too under Minimal's own accent, or they
     * vanish on the selected row's off-white card, and in any theme under a pale accent
     * (Pink); another accent's card keeps them white. A
     * pixel's saturation (max - min) against the disc's (the icon's most saturated) says how far it
     * blends towards the white glyph, so edges stay smooth; alpha kept. */
    int pale = bright_tone(sc->tones[0]);
    int into = s && !*s && (pale || sc->flags & SCHEME_CARD) &&
               named_in("list_into\0bt_lefticon\0bt_refresh\0list_delete\0", name);
    int icon = s && !*s &&
               (settings_icon(name) || tk_str_start_with(name, "local_") ||
                (tk_str_start_with(name, "list_") && !into) || tk_str_start_with(name, "small_") ||
                tk_str_start_with(name, "player_"));
    int icons_mono = card_theme_icons_mono(T->icons_mono),
        addon_mono = card_theme_icons_mono(T->icons_addon_mono);
    unsigned tint = card_theme_icon_tint();
    int mono = s && !*s && icons_mono && mono_name(name);
    int fill = tint && s && !*s &&
               (tint >> 16 & 255) * 299 + (tint >> 8 & 255) * 587 + (tint & 255) * 114 < 128000;
    /* A dark tint would black out the symbols on Streaming's rows and TIDAL's OK and Cancel. */
    if (fill && (named_in("stream_tidal\0stream_config\0stream_airplay\0stream_app\0", name) ||
                 tk_str_start_with(name, "tidal_confirm_")))
        icon = 1;
    unsigned char *px = ((icon && icons_mono) || into) && format < 4
                            ? bitmap_lock_buffer_for_write(bitmap)
                            : (void *)0;
    if (px) {
        card_theme_disc(bitmap, px, at[format], icon, sc->chevron, fill);
        bitmap_unlock_buffer(bitmap);
    }
    int mapped = px && icon && tint; /* an explicit tint or an accent-mapped image is final */
    if ((!(sc->flags & SCHEME_RAW_RED) || dark || paper || mono) && format < 4 && s && !*s &&
        !settings_icon(name) && (!icons_mono || (!icon && !into)))
        data = bitmap_lock_buffer_for_write(bitmap);
    if (data) {
        if (mono && tint) mapped = 1;
        const unsigned char *o = at[format];
        unsigned stride = bitmap_get_line_length(bitmap);
        /* Only an active control holds red; an inactive one keeps its white glyph. */
        int white = control || tk_str_start_with(name, BUTTON_IMAGE);
        int scan = control ? glyph != 0xffffff : !dark && light != tone;
        int red = scan && image_has_red(bitmap, data, stride, o, tone, &white);
        if (!red)
            glyph = 0xffffff;
        else if (!control && white)
            tone = light;
        /* A scan that found no red already proved this pass a no-op, unless greying. */
        for (int y = 0; (!scan || red || mono) && y < I(bitmap, 4); ++y)
            for (unsigned char *p = data + y * stride, *end = p + 4 * I(bitmap, 0); p < end;
                 p += 4) {
                unsigned c0 = p[o[0]] | p[o[1]] << 8 | p[o[2]] << 16,
                         c = red_map(c0, tone, glyph, 0);
                mapped |= c != c0;
                if (mono) c = mono_icon(c & 255, c >> 8 & 255, c >> 16, tint, control && c == c0);
                p[o[0]] = (unsigned char)c;
                p[o[1]] = (unsigned char)(c >> 8);
                p[o[2]] = (unsigned char)(c >> 16);
            }
        bitmap_unlock_buffer(bitmap);
    }
    if (format < 4 && addon_mono && addon_is_icon(name)) grey_app_icon(bitmap, at[format], tint);
    /* An icons_badge_ink theme's codec badges (Classic's monochrome marks) in the half's ink:
     * every pixel that colour, alpha kept, final. */
    int mark = pale_chevron(sc, name, format);
    if (format < 4 && name && card_theme_glass() && !tk_strcmp(name, "list_into"))
        mark = (int)mix(sc->paper, flat_quiet[ipod_light()], 7, 10);
    if (format < 4 && s && !*s && T->icons_badge_ink)
        if (codec_badge(name)) mark = (int)sc->ink;
    unsigned char *one = mark >= 0 ? bitmap_lock_buffer_for_write(bitmap) : (void *)0;
    if (one) {
        mark_image(sc, name, (unsigned)mark, bitmap, one, at[format]);
        bitmap_unlock_buffer(bitmap);
        mapped = 1;
    }
    /* A chevron_sel theme (Classic): stock's grey `>` on every row is emptied; paint_into
     * draws the selected row's, white. */
    if (s && !*s && !tk_strcmp(name, "list_into") && format < 4 &&
        (T->chevron_sel || card_theme_no_arrows())) {
        clear_bitmap(bitmap);
        mapped = 1;
    }
    /* A set_text theme (Classic): stock's radio rings are emptied; paint_radio draws the
     * tick. */
    if (T->set_text && s && !*s && named_in("select\0unselect\0", name) && format < 4) {
        clear_bitmap(bitmap);
        mapped = 1;
    }
    /* An image the accent mapped is final, and switch_off keeps its white knob as switch_on does.
     * The lock screen's hint lies on a picture or a dark page in a theme's own light half, so it
     * keeps its white there; so does Gain's switch, whose thumb stays white as the other switches'
     * do. A card app's status bar icon (a file:// name, addon_is_bar_icon) flips as the bar's own
     * glyphs do. */
    if (paper && !mapped && format < 4 && ((s && !*s) || addon_is_bar_icon(name)) &&
        tk_strcmp(name, "switch_off") &&
        (T->light == T->schemes || !named_in("scrsaver_slide\0gain_low\0gain_high\0", name)))
        paper_flip(bitmap, sc, at[format], control);
    /* A theme's art placeholder size (Classic's 38): stock's grey tiles, as tall as the row (Folder
     * view's folders and songs; list_song is Album info's row image too), drawn at that size in
     * its middle, so they have room above and below; a real cover (a file path) keeps the row's
     * size. */
    if (T->art_placeholder && s && !*s && format < 4 && named_in("list_folder\0list_song\0", name))
        shrink_centred(bitmap, T->art_placeholder, at[format][3]);
    if (card_theme_glass() && s && !*s && format < 4 && named_in("switch_on\0switch_off\0", name)) {
        data = bitmap_lock_buffer_for_write(bitmap);
        if (data) {
            glass_switch(bitmap, data, at[format], !tk_strcmp(name, "switch_on"), 0);
            bitmap_unlock_buffer(bitmap);
        }
    }
    return stock_image_trampoline(manager, name, bitmap);
}
