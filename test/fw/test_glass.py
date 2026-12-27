"""The optional glass material, exercised on real list, slider and touch paints."""
import ctypes as C
import struct

import pytest

import test_coverflow as cover
from conftest import O, POD, pod_value, rgba
from test_card_theme import DST, INDEX, PAIR, card, parse, start, theme_file  # noqa: F401 (fixture)
from test_card_theme_colors import STOCK_XX
from test_coverflow import Bitmaps, screen_pixels
from test_nav_paint import Canvas, bitmaps, fill, image_add, paint_bg, px, style_color, world  # noqa: F401 (fixtures)
from test_nav_painters import LIST_INTO_WHITE, Mark, g, mix
from test_nav_playing import KEY_NEXT, STOP, Now, State, Ui, clock, press, scrub
from test_reduce_motion import switch
from test_theme_motion import Np, PAUSED, Rows
from test_theme_pictures import picked


GLASS = (b'controls raised', b'material glass', b'corners 13 6 1', b'accent #3988FF',
         b'accent #3988FF Blue', b'color bg #090B10', b'color text #F7F9FF')


@pytest.mark.parametrize('nl', [b'\n', b'\r\n'])
def test_material_is_a_whole_line_and_reset_with_the_file(fw, nl):
    raised = fw.fn('card_theme_raised', C.c_int)
    glass = fw.fn('card_theme_glass', C.c_int)
    for line in [b'controls raised', b'material glass extra', b'material Glass', b'material  glass', b'material glass ']:
        assert parse(fw, theme_file(b'material glass', nl=nl))
        assert glass() and raised()
        assert parse(fw, theme_file(line, nl=nl))
        assert not glass() and raised() == (line == b'controls raised')


@pytest.mark.parametrize('theme', ['classic-light', 'classic-modern'])
@pytest.mark.parametrize('lines, saved, expected', [
    (GLASS, None, (0, 0, 0)), (GLASS, 5, (1, 0, 1)), ((b'controls raised',), None, (1, 1, 1))])
def test_classic_discards_the_material(fw, card, theme, lines, saved, expected):
    card.files[DST] = theme_file(*lines, b'blur on', b'popup blur on', b'coverflow blur on')
    config = {} if saved is None else {f'BLUR_{INDEX[theme]}_': saved}
    start(fw, THEME=INDEX[theme], **config)
    assert not fw.fn('card_theme_glass', C.c_int)()
    assert not fw.fn('card_theme_raised', C.c_int)()
    assert tuple(pod_value(fw, k) for k in ('POD_BLUR', 'POD_CF_BLUR', 'POD_POPUP_BLUR')) == expected


@pytest.mark.parametrize('nl', [b'\n', b'\r\n'])
@pytest.mark.parametrize('saved, expected', [(None, (1, 0, 1)), (0, (0, 0, 0)), (2, (0, 1, 0))])
def test_blur_defaults_keep_the_last_line_unless_saved(fw, card, nl, saved, expected):
    card.files[DST] = theme_file(*GLASS, b'blur off', b'coverflow blur on', b'popup blur on',
                                 b'blur on', b'coverflow blur on extra', nl=nl)
    start(fw, **({} if saved is None else {'BLUR_0_': saved}))
    assert tuple(pod_value(fw, k) for k in ('POD_BLUR', 'POD_CF_BLUR', 'POD_POPUP_BLUR')) == expected


@pytest.mark.parametrize('selected', [False, True])
@pytest.mark.parametrize('on', [False, True])
@pytest.mark.parametrize('fmt', [1, 2, 3, 4])
@pytest.mark.parametrize('flags', [0, O['BITMAP_PREMULTI']])
def test_compact_switch_has_a_round_thumb_in_the_same_image_box(fw, card, bitmaps, selected, on, fmt, flags):
    picked(fw, card, {}, lines=GLASS + (b'color select #161513', b'color select-text #f3efe6'))
    name = b'switch_on' if on else b'switch_off'
    track = px(0xFF1448 if on else 0x777777)
    if selected:
        name = STOCK_XX.encode() + name + b'.png'
        thumb = 0x161513
        mapped = px(0xf3efe6 if on else mix(0xf3efe6, thumb, 1, 2))
    else:
        swatch = bitmaps(fw, [[track]], fmt=fmt, flags=flags)
        image_add(fw, name, swatch)  # the accent mapping alone, outside the 50 px box
        mapped, thumb = swatch.get(0, 0), 0xffffff
    bm = bitmaps(fw, fill(50, 50, track), fmt=fmt, flags=flags | 1)
    image_add(fw, name, bm)
    assert bm.flags == flags and bm.padding() == {b'\x5a' * 8}
    rows = bm.rows()
    assert rows == rows[::-1] and rows[25][12 if on else 37] == mapped
    assert sum(bool(p[3]) for p in rows[25]) == 40
    assert sum(bool(row[25][3]) for row in rows) == 20
    cx = 35 if on else 15
    assert rows[24][cx] == px(thumb)
    assert rows[24][cx - 8:cx + 8] == [row[cx] for row in rows[17:33]]
    if flags:
        assert all(max(p[:3]) <= p[3] for row in rows for p in row)


@pytest.mark.parametrize('lines', [(b'blur on',), GLASS + (b'blur on',), GLASS])
def test_full_cover_fills_split_home_and_switches_back_on_the_same_song(fw, card, mcl, lines):
    picked(fw, card, {}, lines=lines + (b'full cover off',), HOME=0)
    s = cover.HomeSongs(fw, mcl, cover.ALBUM, INDEX['compact'])
    s.play(0)
    s.write(cover.JPEG)
    s.paint()
    toggle = fw.fn('pod_click', C.c_int, C.c_void_p, C.c_void_p)
    toggle(POD['POD_FULL_COVER'], None)
    assert s.paint() == ['coverpic.jpg'] and not s.home.blur
    assert cover.rect(s.h.art) == cover.pane_rect(fw, s.h)[1]
    canvas = cover.Canvas(fw)
    fw.fn('coverflow_home_clip', None, C.c_void_p, C.c_void_p, C.c_int)(s.h.art, canvas.p, 0)
    pane = (0, 0, cover.HOME_PW, fw.fn('client_h', C.c_int)())
    assert canvas.images == [(s.home.frame, pane, pane)] and not canvas.texts
    toggle(POD['POD_FULL_COVER'], None)
    held = []  # the pan's memory goes back before the square's decode
    s.on_load = lambda: held.append((s.home.frame, s.home.tex))
    assert s.paint() == ['coverpic.jpg'] and not any(held[0])
    s.on_load = None
    assert not s.home.frame and not s.home.tex
    assert bool(s.home.blur) == (b'blur on' in lines)
    if not s.home.blur:
        assert cover.rect(s.h.art)[2:] == (128, 128)


def test_the_blur_switch_changes_home_on_the_same_song(fw, card, mcl):
    picked(fw, card, {}, lines=GLASS + (b'blur on',), HOME=0)
    s = cover.HomeSongs(fw, mcl, cover.ALBUM, INDEX['compact'])
    s.play(0)
    s.write(cover.JPEG)
    s.paint()
    toggle = fw.fn('pod_click', C.c_int, C.c_void_p, C.c_void_p)
    for on in (0, 1, 0):
        assert bool(s.home.blur) != on and not s.paint()  # nothing to do for the same song
        toggle(POD['POD_BLUR'], None)
        assert s.paint() == ['coverpic.jpg'] and bool(s.home.blur) == on


@pytest.mark.parametrize('blur', [b'blur off', b'blur on'])
def test_full_cover_fits_a_cover_too_wide_to_pan_to_the_pane(fw, card, mcl, blur):
    picked(fw, card, {}, lines=GLASS + (blur, b'full cover on'), HOME=0)
    s = cover.HomeSongs(fw, mcl, cover.ALBUM, INDEX['compact'])
    s.bitmaps.images['file:///tmp/coverpic.jpg'] = (800, 300, cover.rgba(800, 300, lambda x, y: (50, 50, 50, 255)))
    s.play(0)
    s.write(cover.JPEG)
    s.paint()
    height = fw.fn('client_h', C.c_int)()
    assert not s.home.tw and cover.rect(s.h.art)[2:] == (-(-800 * height // 300), height)


@pytest.mark.parametrize('full', [b'full cover on', b'full cover off'])
def test_a_song_with_no_cover_has_the_note_over_the_whole_pane(fw, card, mcl, full):
    picked(fw, card, {}, lines=GLASS + (b'blur on', full), HOME=0)
    s = cover.HomeSongs(fw, mcl, [(b'Art', b'Alb'), (b'Other', b'Else')], INDEX['compact'])
    s.play(0)
    s.write(cover.JPEG)
    s.paint()
    s.bitmaps.images.clear()
    s.play(1)
    s.write(None, 0)
    s.paint()
    assert s.home.pane and not s.home.blur and not s.home.tw
    assert cover.rect(s.h.art) == cover.pane_rect(fw, s.h)[1]


@pytest.mark.parametrize('blur', [b'blur off', b'blur on'])
def test_the_square_shows_the_albums_picture_when_the_players_file_does_not_load(fw, card, mcl, blur):
    picked(fw, card, {}, lines=GLASS + (blur,), HOME=0)
    s = cover.HomeSongs(fw, mcl, cover.ALBUM, INDEX['compact'])
    s.play(0)
    picture = s.bitmaps.images.pop('file:///tmp/coverpic.jpg')
    s.write(cover.JPEG)
    player, album = s.paint()[:2]
    assert player == 'coverpic.jpg' and s.home.pane  # neither loads
    s.bitmaps.images[s.bitmaps.loads[1]] = picture
    s.write(cover.JPEG)
    assert s.paint() == [player, album] and not s.home.pane
    assert bool(s.home.blur) == (blur == b'blur on')


@pytest.mark.parametrize('w,h', [(360, 240), (240, 360), (240, 240)])
@pytest.mark.parametrize('blur', [b'blur off', b'blur on'])
def test_split_native_cover_keeps_its_proportions_and_clips_before_the_captions(fw, card, mcl, w, h, blur):
    picked(fw, card, {}, lines=GLASS + (blur,), HOME=0)
    s = cover.HomeSongs(fw, mcl, cover.ALBUM, INDEX['compact'])
    fw.mock('bitmap_create_ex', lambda *_: 0)  # Blur on but no frame available
    s.bitmaps.images['file:///tmp/coverpic.jpg'] = (w, h, cover.rgba(w, h, lambda x, y: (50, 50, 50, 255)))
    s.play(0)
    info = fw.var('fw_ctx_g_play_id3_info', C.c_char * 2716)
    C.memmove(C.addressof(info) + O['ID3_TITLE'], b'Song\0', 5)
    s.write(cover.JPEG)
    s.paint()
    x, y, width, height = cover.rect(s.h.art)
    assert bool(fw.calls('bitmap_create_ex')) == (blur == b'blur on')
    assert not s.home.blur and min(width, height) == 128 and width * h == height * w
    y += 320 - fw.fn('client_h', C.c_int)()
    assert (x + width // 2, y + height // 2) == (281, 130)
    canvas = cover.Canvas(fw)
    struct.pack_into('<ii', canvas.raw, 0, x, y)
    old = (C.c_int * 4)(0, 0, 375, 320)
    clips = []
    fw.mock('canvas_get_clip_rect', lambda c, out, *_: C.memmove(out, old, 16) and 0)
    fw.mock('canvas_set_clip_rect', lambda c, r, *_: clips.append(cover.rect(r)))
    clip = fw.fn('coverflow_home_clip', None, C.c_void_p, C.c_void_p, C.c_int)
    clip(s.h.art, canvas.p, 1)
    assert clips[-1] == (217, 66, 128, 128)
    clip(s.h.art, canvas.p, 0)
    assert clips[-1] == tuple(old)
    assert [(x + r[0], y + r[1]) for _, r, _ in canvas.texts] == [(217, 206), (217, 229)]


@pytest.mark.parametrize('retry', [False, True])
def test_split_native_cover_repaints_cue_captions_without_reloading_the_same_image(fw, card, mcl, retry):
    picked(fw, card, {}, lines=(b'material glass', b'blur off'), HOME=0, LIGHT=0)
    s = cover.HomeSongs(fw, mcl, cover.ALBUM, INDEX['compact'])
    s.play(0)
    s.write(cover.JPEG)
    s.paint()
    s.ui.fire(s.home.repaint)
    s.ui.dirty.clear()
    # The second CUE track shares the file, album, artist and cover stamp.
    C.memmove(s.recs[1].p + O['REC_PATH'], s.recs[0].p + O['REC_PATH'], C.sizeof(C.c_void_p))
    mcl.pos = 1
    info = fw.var('fw_ctx_g_play_id3_info', C.c_char * 2716)
    C.memmove(C.addressof(info) + O['ID3_TITLE'], b'Second\0', 7)
    if retry:
        fw.mock('timer_add', lambda *_: 0)
        assert s.paint() == [] and not s.home.pane_timer
        fw.mock('timer_add', s.ui.add_timer)
    assert s.paint() == [] and s.home.pane_timer
    s.ui.fire(s.home.pane_timer)
    assert s.ui.dirty == [cover.pane_rect(fw, s.h)]
    assert s.paint() == [] and not s.home.pane_timer
    canvas = cover.Canvas(fw)
    inks = []
    fw.mock('canvas_set_text_color', lambda c, ink, *_: inks.append(ink & 0xffffffff))
    fw.fn('coverflow_home__home_paint', None, C.c_void_p)(canvas.p)
    assert [text for text, _, _ in canvas.texts] == ['Second', 'Art']
    assert inks == [rgba(0xffffff), 0, rgba(0x98989d), 0]  # restore the canvas after each line


@pytest.mark.parametrize('paired', [False, True])
def test_cover_flow_keeps_the_theme_inks_through_the_style_hook(fw, card, st, paired):
    card.files[PAIR] = theme_file(b'name Day', b'base compact', b'pair pictures', b'color bg #ffffff',
                                 b'color text #112233', b'color muted #45331c')
    lines = GLASS + (b'color muted #B4BBCB', b'pair day') if paired else (b'material glass',)
    picked(fw, card, {}, lines=lines, LIGHT=2)
    _, ui, c, _ = cover.captions(fw, INDEX['compact'])
    c.page = ui.make(ui.wm, 'window')
    c.body = ui.make(c.page, 'view')
    fw.fn('coverflow__covers', None, C.c_int)(0)
    night = (0xf7f9ff, 0xb4bbcb) if paired else (0xffffff, 0x98989d)
    day = (0x112233, 0x45331c) if paired else (0x161616, 0x6e6e73)
    for hour, (title, artist) in [(19, night), (7, day)]:
        fw.fn('light_apply', None, C.c_void_p)((C.c_int * 11)(0, 0, hour))
        for label, ink in [(c.name, title), (c.artist, artist)]:
            st('paint_w', C.c_void_p).value = label
            stored = ui[label].props['style:normal:text_color']
            assert style_color(fw, stored, b'text_color') == rgba(ink)
            assert ui[label].props['_final_n'] == 1


def bounds(canvas):
    """Outside bounds of the visible paint calls, independent of the corner implementation."""
    rects = [(x, y, x + w, y + h) for x, y, w, h, c in canvas.fills if c >> 24]
    return tuple(f(col) for f, col in zip((min, min, max, max), zip(*rects)))


def highlight(rows, at):
    rows.canvas.fills.clear()
    rows.paint(at)
    return bounds(rows.canvas)


def test_selected_chevron_leaves_the_glass_visible_in_light_mode(fw, card, st):
    card.files[DST] = theme_file(b'material glass', b'accent #163867')
    mark = Mark(fw, st, INDEX['modern'], 'list_into', LIGHT=b'1')
    fw.mock('stock_paint_trampoline', lambda *_: 0)
    mark.canvas.art[LIST_INTO_WHITE] = (50, 50)
    canvas = mark.paint()
    assert fw.fn('card_theme_glass', C.c_int)()
    assert canvas.icons == [((50, 50), 25, 24)] and not canvas.boxes


def test_wheel_retargets_the_visible_pill_without_queuing_or_moving_rows(fw, card, st):
    rows = Rows(fw, card, st, GLASS, ROUNDED=1)
    assert not rows.ours()
    assert highlight(rows, 2) == (6, 49, 369, 95)
    assert rows.fire(55) == 8
    assert rows.invalid[-1] == (rows.win.addr, (6, 49 + 26, 363, 94))
    assert highlight(rows, 2) == (6, 85, 369, 131)
    assert highlight(rows, 0) == (6, 85, 369, 131)
    assert rows.fire(55) == 8 and highlight(rows, 0) == (6, 22, 369, 68)
    assert rows.fire(55) == 7 and highlight(rows, 0) == (6, 1, 369, 47)
    assert len(rows.ours()) == 1


def test_the_ink_and_the_arrow_go_with_the_gliding_selection(fw, card, st):
    rows = Rows(fw, card, st, GLASS, ROUNDED=1)
    highlight(rows, 1)

    def lit(at):  # the row whose ink is the selection's, with the arrow's place (paint_into's on Home) in its middle
        _, top, _, foot = highlight(rows, at)
        assert st('sel_y').value == (top + foot) // 2
        assert st('sel_accent', C.c_void_p).value == rows.rows[st('sel_row').value].addr
        return st('sel_row').value
    assert lit(1) == 1 and lit(3) == 1  # the step itself: still where it was
    assert [(rows.fire(20), lit(3))[1] for _ in range(6)] == [2, 2, 3, 3, 3, 3]
    assert lit(1) == 3 and rows.fire(30) == 8
    y = highlight(rows, 1)[1]
    assert lit(3) == 2 and rows.fire(20) == 8  # sent back from between two rows: the lit one is all repainted
    _, top, _, h = rows.invalid[-1][1]
    assert y > 96 and top <= 26 + 96 and top + h >= 26 + 192


@pytest.mark.parametrize('case', ['dark', 'hidden', 'touch', 'reduce'])
def test_decorative_motion_stops_and_next_paint_lands(fw, card, st, case):
    rows = Rows(fw, card, st, GLASS, ROUNDED=1)
    highlight(rows, 3)
    rows.invalid.clear()
    if case == 'dark':
        g(fw, 'g_backlight_status', 0)
    elif case == 'hidden':
        rows.page('another')
    elif case == 'touch':
        st('touch_mode').value = 1
    else:
        switch(fw, 1)
    assert rows.fire(20) == 7
    if case == 'reduce':
        assert rows.invalid == [(rows.win.addr, (6, 75, 363, 142))]
    else:
        assert not rows.invalid
    if case == 'dark':
        assert not highlight(rows, 3)
        g(fw, 'g_backlight_status', 1)
    if case == 'touch':
        st('touch_mode').value = 0
    if case != 'hidden':
        assert highlight(rows, 3) == (6, 145, 369, 191)


@pytest.mark.parametrize('rounded', [0, 1])
def test_reduce_motion_selects_immediately(fw, card, st, rounded):
    rows = Rows(fw, card, st, GLASS, ROUNDED=rounded, REDUCEMOTION=1)
    assert highlight(rows, 3) == ((6, 145, 369, 191) if rounded else (0, 144, 375, 192))
    assert not rows.ours()


@pytest.mark.parametrize('reduced, failures', [(0, 0), (1, 0), (0, 1), (0, 2)])
def test_press_compresses_the_surface_and_clears_the_whole_row_on_release(fw, card, st, reduced, failures):
    rows = Rows(fw, card, st, GLASS, ROUNDED=1, REDUCEMOTION=reduced)
    paint = fw.fn('navigation__pressed_pill', C.c_int, C.c_void_p, C.c_void_p)
    button = rows.rows[1]
    row = button.parent

    def press(state):
        rows.canvas.fills.clear()
        button.props.update(style='s_btn_listitem', state_for_style=state)
        paint(row.addr, rows.canvas.p)
        return bounds(rows.canvas)

    assert press('pressed') == ((6, 1, 369, 47) if reduced else (8, 2, 367, 46))
    if failures:
        def add(fn, ctx, ms, *_):
            nonlocal failures
            if failures:
                failures -= 1
                return 0
            rows.timers.append((fn, ctx, ms))
            return len(rows.timers)

        fw.mock('timer_add', add)
    if reduced or failures:
        if failures == 2:  # the cleanup timer also fails, retry on the next paint
            assert not press('normal') and not st('press_timer', C.c_uint).value
        assert not press('normal') and not rows.ours()
        timer = st('press_timer', C.c_uint).value
        assert timer and not fw.fn('glass_contact', C.c_int, C.c_void_p)(row.addr)
        rows.invalid.clear()
        assert C.CFUNCTYPE(C.c_int, C.c_void_p)(rows.timers[timer - 1][0])(0) == 0
        assert rows.invalid == [(rows.win.addr, None)]
        return
    assert press('normal') == (8, 2, 367, 46)
    assert not st('press_timer', C.c_uint).value
    peak = max(c >> 24 for *_, c in rows.canvas.fills)
    assert rows.fire(70) == 8 and press('normal') == (7, 1, 368, 47)
    assert 0 < max(c >> 24 for *_, c in rows.canvas.fills) < peak
    assert rows.fire(70) == 7 and not press('normal')
    assert len(rows.ours()) == 1


@pytest.mark.parametrize('name, label, icon', [
    ('key:backspace', None, 'keyboard_del'), ('space', None, 'keyboard_space'),
    ('action', 'Done', 'keyboard_enter'), ('page:lower_full', None, 'keyboard_upper'),
    ('page:upper', None, 'keyboard_lower'), ('page:lower', 'abc', None), ('opt:abc', 'abc', None)])
def test_wheel_key_keeps_the_glyph_over_the_tint(fw, card, world, name, label, icon):
    picked(fw, card, {}, lines=GLASS)
    win = world.window('keyboard')
    key = world.add(win, name, 'button', box=(0, 0, 87, 60), text=label)
    fw.var('kb_focus', C.c_void_p).value = key
    canvas = Canvas(fw)
    assert paint_bg(fw, key, canvas, stock=5) == 5
    assert canvas.fill == 0xff123456 and bounds(canvas) == (0, 0, 87, 60)
    assert canvas.arts == ([(icon, (18, 5, 20, 10))] if icon else [])


def test_one_timer_speeds_up_for_release_then_returns_to_the_pulse(fw, card, st, world):
    np = Np(fw, card, st, world, GLASS, files={}, first=False)
    slider = world.add(np.win, 'slider_play', 'slider', box=(18, 240, 338, 30), value=50)
    st('np_slider', C.c_void_p).value = slider
    fw.fn('paint_scrubber', None, C.c_void_p, C.c_void_p)(slider, np.canvas.p)
    first, = np.timers()
    button = world.add(np.win, 'play', 'button')
    pressure = fw.fn('glass_pressure', C.c_int, C.c_void_p, C.c_void_p, C.c_void_p, C.c_int)
    box = (C.c_int * 4)(12, 15, 50, 50)
    assert pressure(button, np.canvas.p, box, 1) == 256
    assert pressure(button, np.canvas.p, box, 0) == 256
    assert world.removed == [first]
    assert np.fire(120) == 8
    assert np.fire(20) == 7
    assert [world.timers[t - 1][2] for t in np.timers()] == [80, 20, 80]
    assert np.fire(80) == 8


@pytest.mark.parametrize('centred', [0, 1])
def test_playing_pulses_only_the_head_and_pause_stops_it(fw, card, st, world, centred):
    np = Np(fw, card, st, world, GLASS, files={}, first=False, NPCENTRED=centred)
    slider = world.add(np.win, 'slider_play', 'slider', box=(18, 240, 338, 30), value=50, max=100)
    st('np_slider', C.c_void_p).value = slider
    paint = fw.fn('paint_scrubber', None, C.c_void_p, C.c_void_p)
    struct.pack_into('<ii', np.canvas.raw, 0, 18, 266)
    np.clock.now = 28000

    def frame():
        np.canvas.fills.clear()
        paint(slider, np.canvas.p)
        assert np.canvas.fill == 0xff123456
        return list(np.canvas.fills)

    dark = frame()
    assert len(np.timers()) == 1
    assert world.timers[np.timers()[0] - 1][2] == 80
    world.invalid.clear()
    assert np.fire(80) == 8 and world.invalid == [(np.win, (177, 245, 20, 20))]
    np.clock.now += 1320
    bright = frame()
    assert dark != bright and len(np.timers()) == 1
    assert all(159 <= x and x + w <= 179 and 5 <= y and y + h <= 25
               for x, y, w, h, _ in set(bright) ^ set(dark))
    np.clock.now += 1400
    assert frame() == dark
    np.player.status = PAUSED
    assert np.fire(80) == 7 and frame() == dark and len(np.timers()) == 1


@pytest.mark.parametrize('case', ['dark', 'covered', 'hidden', 'lyrics', 'reduce', 'gone'])
def test_no_playback_timer_under_another_page_or_while_hidden(fw, card, st, world, case):
    np = Np(fw, card, st, world, GLASS, files={}, first=False)
    slider = world.add(np.win, 'slider_play', 'slider', box=(18, 240, 338, 30), value=50)
    st('np_slider', C.c_void_p).value = slider
    paint = fw.fn('paint_scrubber', None, C.c_void_p, C.c_void_p)
    paint(slider, np.canvas.p)
    assert np.timers()
    if case == 'dark':
        g(fw, 'g_backlight_status', 0)
    elif case == 'covered':
        world.window('volume_dialog')
    elif case == 'hidden':
        world[slider].visible = 0
    elif case == 'lyrics':
        st('np_full').value = 1
    elif case == 'reduce':
        switch(fw, 1)
    else:
        st('np_win', C.c_void_p).value = None
        st('np_slider', C.c_void_p).value = None
    world.invalid.clear()
    assert np.fire(80) == 7
    assert len(world.invalid) == (case == 'reduce')


@pytest.mark.parametrize('scrubbing', [0, 1])
@pytest.mark.parametrize('size', [(1, 1), (4, 9), (20, 19), (20, 20), (339, 22)])
def test_track_and_glow_stay_in_the_seek_box_at_both_ends(fw, card, st, world, size, scrubbing):
    np = Np(fw, card, st, world, GLASS, files={}, first=False, REDUCEMOTION=1)
    width, height = size
    slider = world.add(np.win, 'slider_play', 'slider', box=(18, 240, width, height), max=100)
    st('np_slider', C.c_void_p).value = slider
    st('scrub').value = scrubbing
    paint = fw.fn('paint_scrubber', None, C.c_void_p, C.c_void_p)
    for value in (-1, 50, 101):
        world[slider].props['value'] = value
        np.canvas.fills.clear()
        paint(slider, np.canvas.p)
        assert np.canvas.fills and not np.timers()
        assert all(0 <= x < x + w <= width and 0 <= y < y + h <= height
                   for x, y, w, h, _ in np.canvas.fills)


@pytest.mark.parametrize('centred', [0, 1])
@pytest.mark.parametrize('status', [2, PAUSED])
def test_glass_keeps_the_wheel_seek_and_the_native_slider(fw, card, mcl, scratch, centred, status):
    state, ui = State(fw, scratch), Ui(fw)
    picked(fw, card, {}, lines=GLASS, NPCENTRED=centred)
    now = Now(fw, ui, mcl, state, sec=51, total=4220, status=status, layout='beside' if centred else 'below')
    assert fw.fn('np_centred', C.c_int)() == centred
    if centred:
        assert ui.box(now.slider) == (103, 245, 169, 20)
        assert ui.box(now.remain)[2] == ui.box(now.elapsed)[2] == 54
        assert ui.prop(now.remain, b'style:normal:font_size') == 16
    assert now.fill() == 0
    scrub(now)
    ui.now += 300
    assert now.key(KEY_NEXT) == STOP
    target = now.sec + O['SCRUB_STEP']
    assert now.value() == target and ui.text(now.elapsed) == clock(target)
    assert ui.text(now.remain) == '-' + clock(now.total - target)
    assert not now.seeks() and now.fill() == 0
    press(now, ui.now + 1000)
    assert now.seeks() == ([target] if status == 2 else [('paused', target)])
    assert not state.scrub and now.fill() == 0


@pytest.mark.parametrize('case', ['cached', 'no blur', 'no popup', 'low memory', 'allocation failed'])
def test_glass_panel_caches_only_its_own_area_or_uses_opaque_paper(fw, card, case):
    lines = GLASS + (b'panel bg #141923',)
    if case != 'no blur':
        lines += (b'blur on',)
    if case != 'no popup':
        lines += (b'popup blur on',)
    picked(fw, card, {}, lines=lines)
    card.files['/proc/meminfo'] = b'MemAvailable: ' + (b'12000' if case == 'low memory' else b'64000') + b' kB\n'
    bitmaps, canvas = Bitmaps(fw, create=case != 'allocation failed'), Canvas(fw)
    fb = screen_pixels(canvas)
    fw.mock('widget_on', lambda *_: 1)
    panel = fw.fn('glass_panel', None, C.c_void_p, C.c_void_p, C.c_void_p, C.c_int)
    box = (C.c_int * 4)(9, 16, 357, 288)
    for _ in range(2):
        panel(1, canvas.p, box, 21)
    assert not any(fb)
    paper = (9, 37, 357, 246, rgba(0x141923))
    if case == 'cached':
        assert paper not in canvas.fills and canvas.arts
        assert len(bitmaps.made) == 1 and tuple(bitmaps.made[0][0][:3]) == (357, 288, 357 * 4)
        fw.fn('cover_blur__panel_gone', C.c_int, C.c_void_p, C.c_void_p)(1, None)
        assert len(fw.calls('bitmap_destroy')) == 1
    else:
        assert not bitmaps.made and not canvas.arts
        assert canvas.fills.count(paper) == 2
        assert len(fw.calls('bitmap_create_ex')) == (case == 'allocation failed')


PAGE, HOME, SHELF, POPUP = 1, 2, 3, 4  # cover_blur's kinds


@pytest.mark.parametrize('kind', [PAGE, HOME, SHELF, POPUP])
def test_a_grey_cover_fades_with_no_stripes_or_tint_on_the_16_bit_panel(fw, card, kind):
    """The panel keeps 5 bits of red and blue and 6 of green. Seen from a distance (8 px squares), a black and white
    cover's ground stays grey, and few squares are as bright as the one above: a stripe is several that are."""
    grey = tuple(line for line in GLASS if not line.startswith(b'color')) + (b'color bg #0B0B0B', b'color text #F7F7F7')
    picked(fw, card, {}, lines=grey + (b'blur on',), HOME=0)
    b, out = Bitmaps(fw), C.c_void_p()
    w, h = (200, 160) if kind == POPUP else (240, 240)
    data = cover.rgba(w, h, lambda x, y: (240 - 200 * y // h,) * 3 + (255,))
    args = C.byref(out), data, (C.c_ubyte * 3)(0, 1, 2), w, h, 4 * w, kind
    assert fw.fn('cover_blur', C.c_int, C.c_void_p, C.c_void_p, C.c_void_p, *[C.c_uint] * 3, C.c_int)(*args)
    line = b.data[out.value][1]
    pixels = bytes(b.data[out.value][0])
    width, height = line // 4, len(pixels) // line
    assert width == (200 if kind == POPUP else 375)

    def seen(x, y):  # a square's mean of what the panel keeps of each channel, of 255
        at = [(y + j) * line + 4 * (x + i) for j in range(8) for i in range(8)]
        return [sum(pixels[p + c] >> drop for p in at) / 64 * 255 / (255 >> drop) for c, drop in ((2, 3), (1, 2), (0, 3))]
    columns = [[seen(x, y) for y in range(0, height - 8, 8)] for x in range(0, width - 8, 61)]
    tint = max(max(rgb) - min(rgb) for column in columns for rgb in column)
    flat = sum(a[0] == b[0] for column in columns for a, b in zip(column, column[1:])) / sum(map(len, columns))
    assert tint < 1 and flat < .2


def test_home_draws_its_ground_once_with_the_menus_side(fw, card, mcl):
    picked(fw, card, {}, lines=GLASS + (b'blur on',), HOME=0)
    s = cover.HomeSongs(fw, mcl, cover.ALBUM, INDEX['compact'])
    s.play(0)
    s.write(cover.JPEG)
    s.paint()
    canvas, h = cover.Canvas(fw), fw.fn('client_h', C.c_int)()
    clip = fw.fn('coverflow_home_clip', None, C.c_void_p, C.c_void_p, C.c_int)
    clip(s.h.win, canvas.p, 1)
    clip(s.h.art, canvas.p, 0)
    assert canvas.images == [(s.home.blur, (0, 320 - h, 375, h), (0, 0, 375, h))]
