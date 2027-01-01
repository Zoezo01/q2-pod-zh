/* Card themes' optional glass material. Draw on the existing canvas, behind the same
 * widgets that take the input. Only the cover and popup caches hold pixels between frames. */
#include "navigation.h"

#define GLASS_GLIDE_MS 110
#define GLASS_RELEASE_MS 140
#define GLASS_PULSE_MS 2800
#define GLASS_STEP_MS 20
#define GLASS_GLOW_MS 80

/* Reuse the row painter's arcs. For a radius between its tabulated sizes
 * (notably the round playback buttons), use Halo's one-pixel coverage ramp. */
static unsigned coverage(int radius, int x, int y) {
    if (x < 0 || y < 0) return 0;
    if (x >= radius || y >= radius) return 255;
    const unsigned char *arc = cover_of(radius);
    if (arc) return arc[y * radius + x];
    int dx = 2 * (radius - x) - 1, dy = 2 * (radius - y) - 1, d = 2 * radius + 1;
    return (unsigned)clamp_step(0, 255, (d * d - dx * dx - dy * dy) * 32 / radius);
}

/* Draw a 40 × 20 capsule and round 16 px thumb in stock's 50 px image box.
 * The selected row supplies both colours. Otherwise sample the mapped track. */
int glass_switch(void *bitmap, unsigned char *data, const unsigned char *o, int on,
                 const unsigned *tint) {
    if (I(bitmap, 0) != 50 || I(bitmap, 4) != 50) return 0;
    unsigned stride = bitmap_get_line_length(bitmap);
    unsigned short *flags = (unsigned short *)((char *)bitmap + 0xc);
    int premul = *flags & BITMAP_PREMULTI;
    unsigned char track[3], thumb[3];
    const unsigned char *sample = data + 25 * stride + 4 * (on ? 12 : 37);
    for (int c = 0; c < 3; ++c) {
        track[c] = tint ? (unsigned char)(tint[0] >> (16 - 8 * c)) : sample[o[c]];
        thumb[c] = tint ? (unsigned char)(tint[1] >> (16 - 8 * c)) : 255;
    }
    for (int y = 0; y < 50; ++y) memset(data + y * stride, 0, 50 * 4);
    for (int y = 0; y < 20; ++y) {
        unsigned char *p = data + (15 + y) * stride + 5 * 4;
        int dy = y < 10 ? y : 19 - y;
        for (int x = 0; x < 40; ++x, p += 4) {
            unsigned a = coverage(10, x < 20 ? x : 39 - x, dy);
            if (!a) continue;
            int u = x - (on ? 22 : 2);
            unsigned k = coverage(8, u < 8 ? u : 15 - u, dy - 2);
            p[o[3]] = (unsigned char)a;
            for (int c = 0; c < 3; ++c) {
                unsigned v = (track[c] * (255 - k) + thumb[c] * k) / 255;
                if (premul) v = v * a / 255;
                p[o[c]] = (unsigned char)v;
            }
        }
    }
    *flags &= ~1u;
    return 1;
}

static void face_row(canvas_t *canvas, const rect_t *r, int radius, int i, unsigned c) {
    if (!radius || cover_of(radius)) {
        round_row(canvas, r, radius, i, c);
        return;
    }
    int y = i < r->h / 2 ? i : r->h - i - 1, x = 0;
    for (; x < radius; ++x) {
        unsigned a = coverage(radius, x, y);
        if (a == 255) break;
        if (!a) continue;
        unsigned ink = a * (c >> 24) / 255 << 24 | (c & 0xffffff);
        scrub_row(canvas, ink, r->x + x, r->y + i, 1);
        scrub_row(canvas, ink, r->x + r->w - x - 1, r->y + i, 1);
    }
    if (r->w > 2 * x) scrub_row(canvas, c, r->x + x, r->y + i, r->w - 2 * x);
}

/* Final AARRGGBB. One rectangle for all the rows between the corners. */
static void tint(canvas_t *canvas, const rect_t *r, int radius, unsigned colour) {
    for (int i = 0; i < radius; ++i) {
        face_row(canvas, r, radius, i, colour);
        face_row(canvas, r, radius, r->h - 1 - i, colour);
    }
    if (r->h > 2 * radius)
        bar_rect(canvas, (RGBA(colour & 0xffffff) & 0xffffff) | (colour & 0xff000000u), r->x,
                 r->y + radius, r->w, r->h - 2 * radius);
}

static unsigned opacity(unsigned c, unsigned alpha) {
    return (c & 0xffffff) | (((c >> 24) * alpha / 255) << 24);
}
/* A one-pixel edge inside the face. Use the same arc coverage as the face, including
 * the round playback controls. Reverse the two edges on contact. */
static void bevel(canvas_t *canvas, const rect_t *r, int radius, unsigned top, unsigned side,
                  unsigned bottom) {
    for (int i = 0; i < radius; ++i)
        for (int x = 0; x < radius; ++x) {
            int n = (int)coverage(radius, x, i) - (int)coverage(radius - 1, x - 1, i - 1);
            if (n <= 0) continue;
            int l = r->x + x, h = r->x + r->w - 1 - x, t = r->y + i, b = r->y + r->h - 1 - i;
            unsigned upper = opacity(x >= i ? top : side, (unsigned)n);
            unsigned lower = opacity(x >= i ? bottom : side, (unsigned)n);
            scrub_row(canvas, upper, l, t, 1);
            scrub_row(canvas, upper, h, t, 1);
            scrub_row(canvas, lower, l, b, 1);
            scrub_row(canvas, lower, h, b, 1);
        }
    int w = r->w - 2 * radius, h = r->h - 2 * radius;
    if (w > 0) {
        scrub_row(canvas, top, r->x + radius, r->y, w);
        scrub_row(canvas, bottom, r->x + radius, r->y + r->h - 1, w);
    }
    if (h > 0) {
        unsigned edge = (side & 0xff000000) | (RGBA(side & 0xffffff) & 0xffffff);
        bar_rect(canvas, edge, r->x, r->y + radius, 1, h);
        bar_rect(canvas, edge, r->x + r->w - 1, r->y + radius, 1, h);
    }
}

enum { RIM_BUTTON, RIM_TILE, RIM_MARK };

/* Only the face compresses. With Reduce Motion the fill and bevel respond immediately
 * and the face stays full size. Labels, glyphs and hit boxes keep their bounds. */
static void button(canvas_t *canvas, const rect_t *box, int radius, unsigned rgb, int state,
                   int pressure, int alpha, int rim) {
    int old[4], clip[4];
    if (!clip_within(canvas, old, clip, I(canvas, CANVAS_X) + box->x, I(canvas, CANVAS_Y) + box->y,
                     box->w, box->h))
        return;
    int light = ipod_light(), active = state > 0, disabled = state < 0;
    if (disabled) pressure = 0;
    rect_t r = *box;
    int shrink = pressure && !pod_value(POD_REDUCE_MOTION) ? pressure : 0;
    int x = (shrink * 2 + 128) >> 8, y = shrink > 64;
    if (r.w == r.h) x = y;
    if (r.w <= 2 * x || r.h <= 2 * y) return;
    r.x += x, r.w -= 2 * x, r.y += y, r.h -= 2 * y;
    if (radius > r.h / 2) radius = r.h / 2;
    if (radius > r.w / 2) radius = r.w / 2;
    unsigned face = active ? card_theme_lit(rgb) : mix(rgb, light ? 0xffffff : 0x8196bd, 1, 5);
    unsigned depth = disabled ? 148 : active ? 252 : 221;
    unsigned shade = light && !active ? 0x586d91 : 0;
    face = mix(face, shade, pressure, active ? 1280 : 768);
    depth += (255 - depth) * (unsigned)pressure / 256;
    tint(canvas, &r, radius, (depth * (unsigned)alpha >> 8) << 24 | face);

    int down = pressure > 64;
    unsigned a = (unsigned)alpha * (disabled ? 95 : 255) >> 8;
    /* Soften the rims of Quick Settings' tiles and the DSP Panel's without fading
     * the faces. The edge firms up under the finger. */
    if (rim == RIM_TILE) a = a * (down ? 3 : 2) / 4;
    unsigned top = light ? 0xa44e617f : 0x9bc4d4ed;
    unsigned side = light ? 0xae647490 : 0x669eadc5;
    unsigned bottom = light ? 0xe150607c : 0xac60718d;
    if (active) top = 0x79ffffff, side = 0x4daac7ef, bottom = 0xa0101a33;
    if (down) top = 0xb70c172c, bottom = light ? 0xb4ffffff : 0x8babbedb;
    /* On Now Playing the two straight inner rows flatten the circles and leave a
     * stripe under More. Carry a softer side edge all the way around instead. */
    if (rim == RIM_MARK) {
        unsigned edge = opacity(side, a / 2);
        bevel(canvas, &r, radius, edge, edge, edge);
        return;
    }
    bevel(canvas, &r, radius, opacity(top, a), opacity(side, a), opacity(bottom, a));
    if (r.h >= 12 && r.w >= 4) {
        rect_t inner = { r.x + 1, r.y + 1, r.w - 2, r.h - 2 };
        int rad = radius ? radius - 1 : 0;
        unsigned highlight = light && !active ? 0xd8ffffff : 0x31ffffff;
        unsigned shadow = light && !active ? 0x90637799 : 0xac041022;
        if (rim == RIM_TILE) a /= 2;
        face_row(canvas, &inner, rad, 0, opacity(down ? shadow : highlight, a));
        face_row(canvas, &inner, rad, inner.h - 1, opacity(down ? highlight : shadow, a));
    }
}
void glass_button(canvas_t *canvas, const rect_t *box, int radius, unsigned rgb, int state,
                  int pressure) {
    button(canvas, box, radius, rgb, state, pressure, 256, RIM_BUTTON);
}
void glass_tile(canvas_t *canvas, const rect_t *box, unsigned rgb, int state, int pressure) {
    button(canvas, box, 13, rgb, state, pressure, 256, RIM_TILE);
}
void glass_np_button(canvas_t *canvas, const rect_t *box, unsigned rgb, int state, int pressure) {
    button(canvas, box, box->h / 2, rgb, state, pressure, 256, RIM_MARK);
}
int glass_state(widget_t *w, int active) {
    return w && (!widget_get_prop_bool(w, "enable", 1) ||
                 !tk_strcmp(widget_get_prop_str(w, "state_for_style", ""), "disable"))
               ? -1
               : active;
}
/* An empty clickable image takes the tap for a cell painted by its page. Follow
 * that image's contact, including a release outside it, without changing the click. */
static int hit_contact(void *hit, event_t *event) {
    int down = I(event, EVENT_TYPE) == EVT_POINTER_DOWN;
    if (widget_get_prop_int(hit, "_glass_down", 0) != down) {
        widget_set_prop_int(hit, "_glass_down", down);
        widget_invalidate_force(hit, (void *)0);
    }
    return 0;
}
void glass_hit(widget_t *win, widget_t *hit) {
    if (!hit || !card_theme_glass()) return;
    widget_on(hit, EVT_POINTER_DOWN, hit_contact, hit);
    widget_on(hit, EVT_POINTER_ABORT, hit_contact, hit);
    widget_on(win, EVT_POINTER_UP_BEFORE, hit_contact, hit);
}
int glass_down(widget_t *w) {
    if (!w) return 0;
    int down = widget_get_prop_int(w, "_glass_down", -1);
    return down < 0 ? !tk_strcmp(widget_get_prop_str(w, "state_for_style", ""), "pressed") : down;
}
void glass_mute(canvas_t *canvas, const rect_t *r, int radius) {
    unsigned saved = (unsigned)I(P(canvas, CANVAS_LCD), LCD_FILL_COLOR);
    tint(canvas, r, radius, 0x58000000 | flat_rest[ipod_light()]);
    stock_canvas_set_fill_color(canvas, saved);
}

static void frame(canvas_t *canvas, const rect_t *r, int radius) {
    if (ipod_light())
        bevel(canvas, r, radius, 0x91667a97, 0x91576888, 0xb1475671);
    else
        bevel(canvas, r, radius, 0x67e5efff, 0x538f9eb7, 0x52546279);
}

/* The snapshot belongs to the existing popup cache, with the same lifetime
 * and memory guard. Use solid paper when the snapshot is unavailable. */
void glass_panel(widget_t *win, canvas_t *canvas, const rect_t *r, int radius) {
    if (!popup_blur(win, canvas, r, radius)) {
        unsigned paper = panel_color(QS_COL_BG, ipod_light() ? 0xf0f1f4 : 0x191f29);
        tint(canvas, r, radius, 0xff000000 | paper);
    }
    frame(canvas, r, radius);
}

/* A second pass after the hold menu's children keeps the rim unobscured. */
void glass_frame(canvas_t *canvas, const rect_t *r, int over, int blurred) {
    if (over)
        frame(canvas, r, 13);
    else if (!blurred)
        round_fill(canvas, r, panel_color(QS_COL_BG, ipod_light() ? 0xf0f1f4 : 0x191f29), 13);
}

/* A window-relative damage rectangle. A timer only compares saved widgets with
 * the live top window. It never follows a pointer into a list that might be gone. */
static rect_t in_window(widget_t *win, canvas_t *canvas, rect_t r) {
    r.x += I(canvas, CANVAS_X) - I(win, W_X);
    r.y += I(canvas, CANVAS_Y) - I(win, W_Y);
    return r;
}

static struct {
    widget_t *list, *win, *pressed, *owner, *playing;
    rect_t from, to, path, contact, head;
    unsigned moved, released, pulse;
    int sliding, lifting;
} motion __attribute__((section(".scratch")));

/* Ease out in fixed point. Unsigned elapsed time also covers clock wrap. */
static int left(unsigned ms, unsigned duration) {
    if (ms >= duration) return 0;
    unsigned f = 256 - ms * 256 / duration;
    return (int)(f * f >> 8);
}
static rect_t position(unsigned now) {
    int f = motion.sliding ? left(now - motion.moved, GLASS_GLIDE_MS) : 0;
    rect_t a = motion.from, b = motion.to;
    b.x += (a.x - b.x) * f / 256;
    b.y += (a.y - b.y) * f / 256;
    return b;
}

static int still(void) {
    return !g_backlight_status || g_lockscreen_pageflag || pod_value(POD_REDUCE_MOTION) ||
           window_manager_is_animating(window_manager());
}

/* One stroke weight across Home and the longer drill lists. */
void glass_chevron(canvas_t *canvas, int x, int y, int selected, unsigned custom) {
    if (!P(canvas, CANVAS_LCD)) return;
    unsigned fill = (unsigned)I(P(canvas, CANVAS_LCD), LCD_FILL_COLOR);
    unsigned ink = custom     ? (custom & 0xffffff)
                   : selected ? (sel_text(scheme()) ?: 0xffffff)
                              : flat_quiet[ipod_light()];
    unsigned a = selected ? 255 : 177;
    for (int i = -6; i <= 6; ++i) {
        int d = i < 0 ? -i : i;
        int start = x + 2 - d;
        unsigned v = d < 6 ? a : a / 2;
        scrub_row(canvas, v << 24 | ink, start, y + i, 2);
        if (d < 6) {
            scrub_row(canvas, (a / 4) << 24 | ink, start - 1, y + i, 1);
            scrub_row(canvas, (a / 4) << 24 | ink, start + 2, y + i, 1);
        }
    }
    stock_canvas_set_fill_color(canvas, fill);
}

/* The wheel and a press use the same inset. Split Home only meets the left edge of the
 * screen. A square corner needs another two pixels at the foot of the eighth row. */
static void row_box(widget_t *view, rect_t *r, int radius) {
    if (glass_menu(view)) {
        int inset = GLASS_MENU_INSET + (radius < 4 ? 2 : 0);
        if (r->x < inset) {
            r->w -= (inset - r->x) * (I(view, W_W) == HOME_SPLIT_W ? 1 : 2);
            r->x = inset;
        }
    } else if (radius && r->w > 300 && r->h >= 48)
        r->w -= 6; /* Album rows keep room for the fading scroll indicator. */
}

/* The damage of a glide: every place between its ends. One that sets off between two rows has the
 * nearer one lit, so half a row more each way. */
static rect_t glide_path(rect_t a, rect_t b, int moving) {
    int more = moving ? b.h / 2 + 2 : 0;
    int x = a.x < b.x ? a.x : b.x, y = a.y < b.y ? a.y : b.y;
    return (rect_t){ x, y - more, a.x + b.x - 2 * x + b.w, a.y + b.y - 2 * y + b.h + 2 * more };
}

/* The selection of the row at box, drawn where its glide has got to: box is moved there. */
void glass_selection(widget_t *list, canvas_t *canvas, rect_t *box, int radius, int pressed) {
    widget_t *win = window_of(list);
    rect_t r = *box;
    row_box(list, &r, radius);
    if (win && motion_theme() == theme() && !still() && !st.touch_mode &&
        win == window_manager_get_top_window(window_manager())) {
        unsigned now = time_now_ms();
        rect_t to = in_window(win, canvas, r);
        if (list != motion.list || win != motion.win || to.w != motion.to.w ||
            to.h != motion.to.h) {
            motion.sliding = 0;
        } else if (to.x != motion.to.x || to.y != motion.to.y) {
            motion.from = position(now);
            motion.path = glide_path(motion.from, to, motion.sliding);
            motion.moved = now;
            motion.sliding = theme_motion_arm(GLASS_STEP_MS);
        }
        motion.list = list, motion.win = win, motion.to = to;
        rect_t p = position(now);
        box->x += p.x - to.x, box->y += p.y - to.y;
        r.x += p.x - to.x, r.y = box->y;
    } else {
        motion.list = 0;
        motion.sliding = 0;
    }
    if (r.h > 40 && radius > 12) radius = 12;
    glass_button(canvas, &r, radius, scheme()->tones[0], 1,
                 glass_pressure(list, canvas, &r, pressed));
}

int glass_contact(widget_t *w) { return motion.pressed == w && card_theme_glass(); }

/* A single finger can press only one surface. Stock's own pressed state starts
 * the highlight. A release in place hands its last rectangle to the shared timer. */
int glass_pressure(widget_t *w, canvas_t *canvas, const rect_t *r, int down) {
    if (!w || (!down && w != motion.pressed)) return 0;
    if (pod_value(POD_REDUCE_MOTION)) {
        motion.pressed = 0;
        motion.lifting = 0;
        return down ? 256 : 0;
    }
    widget_t *owner = window_of(w);
    if (!owner || still() || owner != window_manager_get_top_window(window_manager())) {
        motion.pressed = 0;
        motion.lifting = 0;
        return 0;
    }
    rect_t contact = in_window(owner, canvas, *r);
    if (down) {
        motion.owner = owner;
        motion.pressed = w;
        motion.contact = contact;
        motion.lifting = 0;
        return 256;
    }
    if (owner != motion.owner || contact.x != motion.contact.x || contact.y != motion.contact.y) {
        motion.pressed = 0;
        motion.lifting = 0;
        return 0;
    }
    unsigned now = time_now_ms();
    if (!motion.lifting) {
        motion.released = now;
        motion.lifting = theme_motion_arm(GLASS_STEP_MS);
        if (!motion.lifting) motion.pressed = 0;
    }
    return motion.lifting ? left(now - motion.released, GLASS_RELEASE_MS) : 0;
}

/* The touch highlight leaves with the finger, even on an aborted drag.
 * A press that opens a different window never animates behind it. */
int glass_touch(widget_t *w, canvas_t *canvas, const rect_t *r, int radius, int down) {
    if ((!down && w != motion.pressed) || !P(canvas, CANVAS_LCD)) return 0;
    if (down) motion.list = 0, motion.sliding = 0;
    rect_t box = *r;
    row_box(P(w, W_PARENT), &box, radius);
    int pressure = glass_pressure(w, canvas, &box, down);
    if (!down && !pressure) return 0;
    unsigned fill = (unsigned)I(P(canvas, CANVAS_LCD), LCD_FILL_COLOR);
    button(canvas, &box, radius, flat_rest[ipod_light()], 0, pressure, down ? 256 : pressure,
           RIM_BUTTON);
    stock_canvas_set_fill_color(canvas, fill);
    return 1;
}

/* A small patch around the head is the only damage from playback. A stopped
 * track gets one last repaint without the pulse. */
static int pulsing(widget_t *top) {
    return top && top == st.np_win && st.np_slider && !st.np_full && !st.scrub &&
           widget_get_visible(st.np_slider) && mclGetPlayStatus() == 2;
}

unsigned glass_tick(widget_t *top, unsigned now) {
    int hidden = !top || !g_backlight_status || g_lockscreen_pageflag ||
                 window_manager_is_animating(window_manager());
    int reduce = pod_value(POD_REDUCE_MOTION);
    if (hidden || top != motion.win || st.touch_mode) motion.sliding = 0, motion.list = 0;
    if (hidden || top != motion.owner) motion.lifting = 0, motion.pressed = 0;
    if (motion.sliding) {
        widget_invalidate_force(top, &motion.path);
        if (reduce || now - motion.moved >= GLASS_GLIDE_MS) motion.sliding = 0;
    }
    if (motion.lifting) {
        widget_invalidate_force(top, &motion.contact);
        if (reduce || now - motion.released >= GLASS_RELEASE_MS)
            motion.lifting = 0, motion.pressed = 0;
    }
    if (motion.playing) {
        if (hidden || top != motion.playing || top != st.np_win || !st.np_slider ||
            !widget_get_visible(st.np_slider) || st.np_full) {
            motion.playing = 0;
        } else if (reduce || now - motion.pulse >= GLASS_GLOW_MS) {
            motion.pulse = now;
            if (reduce || !pulsing(top)) motion.playing = 0;
            widget_invalidate_force(top, &motion.head);
        }
    }
    if (motion.sliding || motion.lifting) return GLASS_STEP_MS;
    return motion.playing ? GLASS_GLOW_MS : 0;
}

/* The native slider still owns seeking. Its range, times and A–B markers stay
 * put. The thumb centre follows the fill except at the very ends of the track. */
void glass_track(canvas_t *canvas, const rect_t *r, int part, unsigned on) {
    int h = r->h, radius = h / 2;
    if (h <= 0 || r->w < h) return;
    tint(canvas, r, radius, ipod_light() ? 0x79202b40 : 0x66b9c9e4);
    round_row(canvas, r, radius, 0, 0x48000000);
    round_row(canvas, r, radius, h - 1, 0x35ffffff);
    if (part <= 0) return;
    rect_t fill = *r;
    fill.w = part > r->w ? r->w : part < h ? h : part;
    round_fill(canvas, &fill, on, radius);
    round_row(canvas, &fill, radius, 0, 0x70ffffff);
    if (h > 3) round_row(canvas, &fill, radius, 1, 0x23ffffff);
}

/* The light centre crosses both the lit and unlit portions of the track. */
void glass_thumb(canvas_t *canvas, const rect_t *track, int part, unsigned on) {
    int x = track->x + part, y = track->y + track->h / 2;
    glass_track(canvas, track, part, on);
    rect_t r = { x - 13, y - 13, 26, 26 };
    tint(canvas, &(rect_t){ r.x, r.y + 2, 26, 26 }, 13, 0x5c000000);
    tint(canvas, &r, 13, 0xc5d0dff7);
    tint(canvas, &(rect_t){ x - 12, y - 12, 24, 24 }, 12, 0xedf5f9ff);
    frame(canvas, &r, 13);
}

void glass_progress(widget_t *w, canvas_t *canvas, int part) {
    int width = I(w, W_W), height = I(w, W_H);
    if (width < 1 || height < 1) return;
    int d = card_bar_limit(w);
    int h = st.scrub ? 8 : 6;
    if (h > d) h = d;
    unsigned saved = (unsigned)I(P(canvas, CANVAS_LCD), LCD_FILL_COLOR);
    unsigned on = scheme()->tones[0];
    int pad = d >= 20 ? 4 : 0;
    rect_t track = { pad, (height - h) / 2, width - 2 * pad, h };
    glass_track(canvas, &track, part - pad, on);
    int size = st.scrub ? 8 : 6;
    if (size > d / 2) size = d / 2;
    int edge = pad ? 10 : size;
    int x = edge + clamp_step(0, width - 2 * edge, part - edge), y = height / 2;
    rect_t head = { x - size, y - size, 2 * size, 2 * size };
    unsigned brightness = 0;
    widget_t *win = st.np_win;
    if (pad && !still() && win == window_manager_get_top_window(window_manager()) && pulsing(win) &&
        theme_motion_arm(GLASS_GLOW_MS)) {
        unsigned now = time_now_ms(), phase = now % GLASS_PULSE_MS;
        if (!motion.playing) motion.pulse = now;
        motion.playing = win;
        motion.head = in_window(win, canvas, (rect_t){ x - 10, y - 10, 20, 20 });
        /* Two smooth half-periods, with zero slope at both ends. */
        if (phase > GLASS_PULSE_MS / 2) phase = GLASS_PULSE_MS - phase;
        unsigned t = phase * 256 / (GLASS_PULSE_MS / 2);
        brightness = t * t * (768 - 2 * t) >> 18;
    } else {
        motion.playing = 0;
    }
    for (int i = 10 - size; i >= 1 && pad; --i) {
        int rad = size + i;
        tint(canvas, &(rect_t){ x - rad, y - rad, 2 * rad, 2 * rad }, rad,
             ((unsigned)(5 - i) * (6 + brightness / 16)) << 24 | on);
    }
    if (size) {
        round_fill(canvas, &head, mix(on, 0xffffff, 9, 10), size);
        round_ring(canvas, &head, size, ipod_light() ? 0xff000000u | on : 0xc0ffffff);
    }
    stock_canvas_set_fill_color(canvas, saved);
}

/* Paint rounded corners against the actual cached background. Split bakes
 * the foreground into the cache, so use the columns beside it there, in step with the dither. */
void glass_art(canvas_t *canvas, void *image, const rect_t *r, int home) {
    int radius = r->w < 140 ? 10 : 13;
    if (r->w < 2 * radius || r->h < 2 * radius || !P(canvas, CANVAS_LCD)) return;
    unsigned saved = (unsigned)I(P(canvas, CANVAS_LCD), LCD_FILL_COLOR);
    const unsigned *bg = image ? (const unsigned *)bitmap_lock_buffer_for_read(image) : 0;
    int stride = bg ? (int)bitmap_get_line_length(image) / 4 : 0;
    int ox = !home ? I(canvas, CANVAS_X) : bg ? ((int *)image)[0] - (375 - HOME_SPLIT_W) : 0;
    int oy = I(canvas, CANVAS_Y);
    unsigned paper = flat_page(), g = home ? 0 : np_ground();
    if (g && !bg) paper = RGBA(g & 0xffffff) & 0xffffff;
    const unsigned char *arc = cover_of(radius);
    for (int i = 0; i < radius; ++i)
        for (int c = 0; c < 4; ++c) {
            int y = r->y + (c & 1 ? r->h - i - 1 : i);
            int side = r->x + (c & 2 ? r->w - 1 : 0), step = c & 2 ? -1 : 1;
            for (int j = 0; j < radius; ++j) {
                unsigned a = 255 - arc[i * radius + j];
                if (!a) break;
                int x = side + j * step, v = oy + y;
                int u = ox + x - (home ? step * 4 * (j / 4 + 1) : 0);
                unsigned rgb = bg && stride > u && (unsigned)u < ((unsigned *)image)[0] &&
                                       (unsigned)v < ((unsigned *)image)[1]
                                   ? bg[v * stride + u] & 0xffffff
                                   : paper;
                scrub_row(canvas, a << 24 | rgb, x, y, 1);
            }
        }
    if (bg) bitmap_unlock_buffer(image);
    if (home) round_ring(canvas, r, radius, ipod_light() ? 0x754e6078 : 0x44ffffff);
    stock_canvas_set_fill_color(canvas, saved);
}
