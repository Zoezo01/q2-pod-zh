"""The optional glass material, exercised on real list, slider and touch paints."""
import ctypes as C
import struct

import pytest

import test_coverflow as cover
from conftest import O, POD, pod_value, rgba
from test_card_theme import DST, INDEX, PAIR, card, parse, start, theme_file  # noqa: F401 (fixture)
from test_card_theme_colors import STOCK_XX
from test_coverflow import Bitmaps, screen_pixels
from test_nav_paint import Canvas, bitmaps, fill, image_add, paint_bg, px, rgb_of, style_color, world  # noqa: F401 (fixtures)
from test_nav_painters import LIST_INTO_WHITE, Mark, g, mix
from test_nav_playing import KEY_NEXT, STOP, Now, State, Ui, clock, press, scrub
from test_reduce_motion import switch
from test_theme_motion import Np, PAUSED, Rows
from test_theme_pictures import picked, png


GLASS = (b'controls raised', b'material glass', b'corners 13 6 1', b'accent #3988FF',
         b'accent #3988FF Blue', b'color bg #090B10', b'color text #F7F9FF')
NO_GLASS = tuple(line for line in GLASS if line != b'material glass')


@pytest.mark.parametrize('motion', [False, True])
@pytest.mark.parametrize('popup', [False, True])
def test_a_card_theme_can_take_the_timings_and_the_panel_independently(fw, card, motion, popup):
    lines = (b'transitions classic' if motion else b'transitions classic extra',
             b'coverflow popup' if popup else b'coverflow popup ')
    picked(fw, card, {}, lines=lines)
    base = fw.fn('theme', C.c_void_p)()
    first = C.addressof(fw.var('themes', C.c_char))
    modern = first + (base - first) // INDEX['compact'] * INDEX['classic-modern']
    assert fw.fn('motion_theme', C.c_void_p)() == (modern if motion else base)
    assert fw.fn('track_panel_theme', C.c_void_p)() == (modern if popup else base)
    assert fw.fn('theme', C.c_void_p)() == base and base != modern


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


def test_home_blur_keeps_page_paper_when_status_bar_paints(fw, card, st, mcl):
    lines = (b'blur on', b'color bg #D5DFE8', b'color bar #C3D0DC')
    picked(fw, card, {}, lines=lines, HOME=0)
    s = cover.HomeSongs(fw, mcl, cover.ALBUM, INDEX['compact'])
    bar = s.ui.make(s.ui.wm, 'system_bar', 0, 0, 375, 26)
    fw.var('fw_ctx_system_bar', C.c_void_p).value = bar
    fw.mock('stock_paint_bg_trampoline', lambda *_: 0)
    canvas = cover.Canvas(fw)
    paint = fw.fn('ringnav_paint_bg', C.c_int, C.c_void_p, C.c_void_p)
    paper = fw.fn('flat_page', C.c_uint)
    s.start(cover.JPEG)
    frame = s.home.blur
    assert frame and s.home.paper & 0xffffff == 0xd5dfe8
    s.bitmaps.loads.clear()
    for w, colour in [(bar, 0xc3d0dc), (s.h.win, 0xd5dfe8)] * 2:
        paint(w, canvas.p)
        assert st('paint_w', C.c_void_p).value == w and paper() == colour
        assert s.home.paper & 0xffffff == 0xd5dfe8 and s.home.blur == frame
        assert not s.bitmaps.loads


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
    canvas = Canvas(fw)
    fw.fn('home_pane_paint', None, C.c_void_p, C.c_int, C.c_int, C.c_int, C.c_int)(canvas.p, 5, 3, cover.HOME_PW, 290)
    (name, box), = canvas.arts
    assert name == 'flat_pane_note'
    paper = rgba(0x090b10)
    assert canvas.fills == [(5, 3, cover.HOME_PW, 290, paper), (*box, 0x60000000 | (paper & 0xffffff))]
    assert canvas.fill == 0xff123456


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


@pytest.mark.parametrize('glass, blurred', [(True, False), (True, True), (False, True)])
def test_only_a_glass_track_panel_keeps_the_shelfs_blur_in_the_gap_and_behind_its_card(fw, card, glass, blurred):
    from test_nav_loop import Flip
    picked(fw, card, {}, lines=(GLASS if glass else NO_GLASS) + (b'coverflow popup',))
    fw.fn('cf_restyle', None)()
    c, fl, fx = cover.cf(fw), fw.var('fl', Flip), fw.var('fx', cover.Fx)
    c.covers, fl.panel, fl.sheet, fl.card = 11, 12, 13, 202
    fx.frame, fx.blur, fx.blurred = 14, 15, blurred
    kept = glass and blurred
    paint = fw.fn('coverflow_render__flip_paint', C.c_int, C.c_void_p, C.c_void_p)
    canvas = cover.Canvas(fw)
    assert paint(c.covers, canvas.p) == 1
    h = canvas.images[0][1][3]
    gap = (cover.CX - 24, 0, 48, h)
    assert canvas.images[:2] == [(fx.frame, (24, 0, 163, h), (0, 0, 163, h)),
                                (fx.frame, (187, 0, 164, h), (211, 0, 164, h))]
    assert canvas.images[2:] == ([(fx.frame, gap, gap)] if kept else [])
    assert (gap in [r[1:] for r in canvas.rects]) == (not kept)
    assert canvas.fills[-1] == 0x12345678
    canvas.images.clear()
    assert paint(fl.sheet, canvas.p) == 0
    y = 320 - fw.fn('client_h', C.c_int)() + 9
    sample = (fx.blur, (40, y, 294, 208 - y), (0, 0, 294, 208 - y))
    assert canvas.images == ([sample] if kept else [])
    assert paint(fl.panel, canvas.p) == 0 and canvas.images == ([sample] if kept else [])


@pytest.mark.parametrize('glass, blurred', [(True, False), (True, True), (False, True)])
def test_the_edge_on_turn_parts_the_covers_and_only_glass_keeps_a_blur_in_the_gap(fw, card, glass, blurred):
    picked(fw, card, {}, lines=GLASS if glass else NO_GLASS)
    fw.fn('cf_restyle', None)()
    fw.var('fx', cover.Fx).blurred = blurred
    width, height, pitch = cover.VIEW_W, cover.FLIP_H, cover.VIEW_W + 1
    row = [0xff100000 | x for x in range(width)]
    shelf = (C.c_uint * (width * height))(*(row * height))
    tex = (C.c_void_p * 3)(C.addressof(shelf), None, None)
    frame = (C.c_uint * (pitch * height))()
    render = fw.fn('coverflow_flip_render', None, C.c_void_p, C.c_int, C.c_int, C.c_void_p)
    render(frame, pitch, cover.ONE // 2, tex)
    paper = frame[(height - 1) * pitch]
    left, right = cover.CX - 12, cover.CX + 12
    gap = row[left:right] if glass and blurred else [paper] * 24
    assert frame[:width] == row[12:cover.CX] + gap + row[cover.CX:-12]
    assert frame[-pitch:-1] == [paper] * width and paper not in row
    assert not any(frame[width::pitch])  # never into the stride's padding


def test_a_glass_track_panel_opened_before_the_shelf_settles_samples_the_cover_it_turns(fw, card):
    from test_nav_loop import Flip
    picked(fw, card, {}, lines=GLASS + (b'coverflow blur on',))
    cover.Shelf(fw, n=1, index=0, scoped=0)
    c = cover.cf(fw)
    c.page, c.albums = 0x7000, 0x5000
    rec = cover.Rec('One', artist='Band')
    cover.deque_of(fw, [rec])
    path = cover.art(fw.fn('album_key', C.c_uint, C.c_void_p)(rec.p))
    card.files.update({path: b'cover', '/proc/meminfo': b'MemAvailable: 64000 kB\n'})
    images = cover.Bitmaps(fw, {'file://' + path: (16, 16, cover.rgba(16, 16, lambda x, y: (0, 64, 230, 255)))})
    fw.fn('cf_restyle', None)()
    assert fw.fn('fx_open', C.c_int)()
    fx = fw.var('fx', cover.Fx)
    fw.var('fl', Flip).panel = 0x6000  # the track panel stands
    assert not fx.blurred
    fw.fn('flip_sides', None)()
    assert fx.blurred == 1  # cf.album (0) + 1
    bar = 320 - fw.fn('client_h', C.c_int)()
    blur, rows = cover.pixels_of(images, fx.blur), cover.pixels_of(images, fx.frame)
    for y in (0, 4, 8):  # above the covers
        assert rows[y] == blur[y + bar] != [0xff090b10] * cover.VIEW_W  # the blur, not the page's paper
    fw.fn('fx_close', None)()


@pytest.mark.parametrize('borrow', [False, True])
@pytest.mark.parametrize('light', [0, 1])
@pytest.mark.parametrize('motion', ['turn', 'reduced', 'no frame'])
@pytest.mark.parametrize('playlist', [False, True])
def test_the_classic_modern_panel_on_its_own_base_and_on_glass(fw, card, borrow, light, motion, playlist):
    from test_nav_library_pages import Songs, Ui as PageUi
    from test_nav_loop import Flip
    ui, song = PageUi(fw), Songs()
    config = dict(LIGHT=light, REDUCEMOTION=int(motion == 'reduced'))
    if borrow:
        lines = GLASS + (b'transitions classic', b'coverflow popup')
        if light:
            lines += (b'color bg #f2f4fa', b'color text #12151c')
        picked(fw, card, {}, lines=lines, **config)
    else:
        cover.themed(fw, INDEX['classic-modern'], **config)
    bitmap, latin = C.create_string_buffer(0x48), C.create_unicode_buffer('Album')
    fw.mock('widget_get_text', lambda *_: C.addressof(latin))
    fw.mock('bitmap_create_ex', lambda *_: 0 if motion == 'no frame' else C.addressof(bitmap))
    now = 0
    fw.mock('time_now_ms', lambda *_: now)
    c, fl = cover.cf(fw), fw.var('fl', Flip)
    page = ui.new('window_create', 0, 0, 0, 0, 0)
    c.page, c.body, c.covers = page, page, ui.new('view', page, 0, 0, 0, 0)
    c.scoped, c.album = (cover.PLAYLISTS if playlist else 0), 0
    fx = fw.var('fx', cover.Fx)
    fx.frame, fx.style = 1, light
    album = song(title=b'Mix', album=b'Album', artist=b'Artist')
    c.albums = ui.deques.new([album])
    c.tracks = ui.deques.new([song(title=b'Song', artist=b'Artist') for _ in range(8)])
    opened = fw.fn('coverflow__flip_open', C.c_int, C.c_void_p, C.c_int)(album, 8)
    if motion == 'no frame' and not borrow:
        assert not opened and not fl.panel and not fl.frame and not fl.timer
        return
    assert opened
    row, rows = (45, 4) if playlist else (32, 6)
    assert fl.card == 56 + rows * row + 10 and cover.rect(fl.panel)[:3] == (40, 9, 294)
    view = ui.view(fl.panel)
    assert cover.rect(ui.parent(view)) == (0, 57, 294, rows * row)
    assert ui.props[view, 'virtual_h'] == 8 * row
    assert ui.props[ui.parent(view), 'style:normal:bg_color'] == (0 if borrow else -16777216)
    assert cover.rect(fl.title) == (12, 1, 270, 33) and cover.rect(fl.artist) == (12, 30, 270, 20)
    item = ui.kids[view][1]
    assert cover.rect(item) == (0, row, 294, row)
    for label, px in [(fl.title, 31), (fl.artist, 18), (ui.kids[item][0], 25)]:
        assert ui.props[label, 'style:normal:font_size'] == px
        assert ui.props[label, 'style:normal:font_name'] == ('classic-light' if px != 18 else 'default')

    def turn(direction):
        nonlocal now
        if motion == 'turn':
            assert fl.dir == direction and fl.panel in ui.hidden
            assert ui.pending('coverflow__flip_tick') == [(fl.timer, 16)]
            now += 269
            assert ui.fire('coverflow__flip_tick') == 8
            now += 1
            ui.fire('coverflow__flip_tick')
        assert not (fl.dir or fl.timer or fl.frame or fl.back)

    turn(1)
    assert fl.panel and fl.panel not in ui.hidden
    fw.fn('coverflow__flip_close', C.c_int, C.c_void_p)(None)
    turn(-1)
    assert not fl.panel
    if motion == 'reduced':
        assert not fw.calls('bitmap_create_ex')


def bounds(canvas):
    """Outside bounds of the visible paint calls, independent of the corner implementation."""
    rects = [(x, y, x + w, y + h) for x, y, w, h, c in canvas.fills if c >> 24]
    return tuple(f(col) for f, col in zip((min, min, max, max), zip(*rects)))


def inside_bezel(rects, top=0):
    """Even the furthest corner of each painted span clears the Q2's 92 px bezel."""
    for x, y, w, h in rects:
        dx = max(0, 92 - x, x + w - (375 - 92))
        dy = max(0, 92 - (top + y), top + y + h - (320 - 92))
        assert dx * dx + dy * dy <= 92 * 92, (x, top + y, w, h)


@pytest.mark.parametrize('full', [0, 1])
def test_compact_glass_home_insets_the_menu_and_keeps_the_art_in_place(fw, card, st, full):
    from test_nav_painters import SETS
    picked(fw, card, {}, lines=GLASS + (b'home mark chevron',), HOME=full, ROUNDED=1)
    st('geom').value = next(i for i, s in enumerate(SETS) if s.name == 'compact')
    ui = cover.Ui(fw)
    h = cover.Homes(ui)
    ui[h.view].name = 'scroll_view_home'
    ui.box(h.main, 0, 0, 375, 256)
    ui.box(h.view, 0, 0, 375, 256)
    for i, row in enumerate(h.rows.values()):
        ui.box(row, 0, 32 * i, 375, 32)
    label = ui.make(h.rows['img_library'], 'hscroll_label', 20, 0, 120, 32)
    h.open(fw)
    width = 375 if full else O['HOME_SPLIT_W']
    assert ui.at(h.main) == (0, 10, width, 256)
    assert ui.at(h.sets)[1] == 10 and ui.at(label)[0] == (36 if full else 34)
    assert ui.at(h.art) == (187, 0, 188, 294)
    canvas = Canvas(fw)
    box = (C.c_int * 4)(6, 1, width - 12, 30)
    fw.fn('glass_selection', None, C.c_void_p, C.c_void_p, C.c_void_p, C.c_int, C.c_int)(
        h.view, canvas.p, box, 13, 0)
    assert bounds(canvas) == (24, 1, 351 if full else 181, 31)
    inside_bezel((r[:4] for r in canvas.fills), top=36)


@pytest.mark.parametrize('mark', [b'', b'home mark chevron', b'home mark none', b'home mark dot', b'home mark prompt'])
def test_split_glass_home_fits_now_playing_before_the_chevron(fw, card, mcl, st, mark):
    from fontTools.ttLib import TTFont
    from conftest import ROOT, Deques
    from test_nav_painters import Canvas as RowCanvas, Ui as Menu
    card.files[PAIR] = theme_file(b'name Day', b'base compact', b'pair pictures', b'color bg #ffffff',
                                 b'home mark chevron')
    picked(fw, card, {}, lines=GLASS + (mark, b'pair day', b'page home_page', b'font btn_playing 23'), HOME=0, LIGHT=0)
    fw.var('fw_ctx_mcl_pdeqplaylist', C.c_void_p).value = Deques(fw).new([1])
    ui = Menu(fw)
    win = ui.window('home_page', (0, 26, 375, 294))
    menu = ui.add('list_view', win, (0, 0, 375, 256), 'list_view_home')
    view = ui.add('scroll_view', menu, (0, 0, 375, 256), 'scroll_view_home')
    view.byte_at(O['VIEW_VERTICAL']).value = 1
    row = ui.add('view', view, (0, 0, 375, 32), 'btn_playing')
    label = ui.add('hscroll_label', row, (39, 0, 303, 32), 'label_playing')
    ui.set_text(label, 'Now Playing')
    tap = ui.add('image', row, row.box, 'img_playing').clickable()
    home = fw.var('coverflow_home__home', cover.Home)
    home.win, home.list, home.view, home.art = win.addr, menu.addr, view.addr, ui.add('image', win).addr
    fw.fn('coverflow_home_layout', None)()
    assert row.visible and tap.box == (0, 0, 187, 32) and ui.text(label) == 'Now Playing'
    assert label.props['style:normal:font_name'] == 'bold' and label.props['style:normal:font_size'] == 23
    # AWTK rounds each glyph advance separately and keeps 2 px on each side of an hscroll_label.
    with TTFont(ROOT/'assets/fonts/LiberationSans-Bold.ttf') as face:
        scale = 23 / (face['hhea'].ascent - face['hhea'].descent)
        cmap = face.getBestCmap()
        advance = sum(int(face['hmtx'][cmap[c]][0] * scale + .5) for c in label.text)
    x, _, width, _ = label.box
    left, right = x + 2, x + width - 2
    assert left == 36 and advance <= right - left
    # A light palette can switch to a chevron without laying out the labels again.
    st('light').value = 1
    fw.fn('card_theme_light', None)()
    canvas = RowCanvas(fw)
    canvas.art['list_into'] = (50, 50)
    st('sel_w', C.c_void_p).value, st('sel_y').value = view.addr, 16
    fw.fn('navigation__paint_chevrons', None, C.c_void_p, C.c_void_p)(view.addr, canvas.addr)
    assert right + 4 <= min(px for px, _ in canvas.px)
    assert max(px for px, _ in canvas.px) < 181  # inside the highlight


@pytest.mark.parametrize('width, height, radius, right', [(301, 48, 13, 295), (300, 48, 13, 300),
                                                       (301, 47, 13, 301), (301, 48, 0, 301)])
def test_rounded_album_rows_keep_the_scroll_indicator_clear(fw, card, world, width, height, radius, right):
    picked(fw, card, {}, lines=GLASS, REDUCEMOTION=1)
    view = world.add(world.window('album_page'), 'scroll_view_album', 'scroll_view')
    canvas = Canvas(fw)
    box = (C.c_int * 4)(0, 0, width, height)
    fw.fn('glass_selection', None, C.c_void_p, C.c_void_p, C.c_void_p, C.c_int, C.c_int)(view, canvas.p, box, radius, 0)
    assert bounds(canvas) == (0, 0, right, height)


def test_quick_settings_keeps_area_outside_the_glass_panel_clear(fw, card, world):
    from test_nav_paint import quick_page
    card.files[DST] = theme_file(*GLASS, b'panel modern')
    _, _, canvas = quick_page(fw, world, {}, number='4')
    panel = [r[:4] for r in canvas.fills]
    assert (75, 16, 225, 1) in panel and (75, 303, 225, 1) in panel
    # Check the outermost pixel centres of every span, including the half-pixel antialiased rim.
    for x, y, w, h in panel:
        assert 9 <= x < x + w <= 366 and 16 <= y < y + h <= 304
        dx = max(0, 75 - x - 0.5, x + w - 0.5 - 300)
        dy = max(0, 82 - y - 0.5, y + h - 0.5 - 238)
        assert dx * dx + dy * dy <= 66.5 ** 2, (x, y, w, h)
    inside_bezel(panel)


@pytest.mark.parametrize('under', ['home_page', 'saverscreen_page'])
def test_both_glass_volume_panels_clear_the_lower_corners(fw, card, world, st, under):
    from test_nav_paint import vol_paint, volume
    picked(fw, card, {}, lines=GLASS)
    dialog, slider, _ = volume(fw, world, st, level=68, under=under)
    canvas = vol_paint(fw, dialog)
    assert world.at(slider) == (28, 256, 319, 48)
    assert bounds(canvas) == (28, 256, 347, 304)
    assert bool(canvas.texts) == (under == 'saverscreen_page')
    panel = [r[:4] for r in canvas.fills]
    assert (52, 303, 271, 1) in panel
    inside_bezel(panel)


@pytest.mark.parametrize('glass', [False, True])
@pytest.mark.parametrize('light', [0, 1])
@pytest.mark.parametrize('marks, pad, origins', [(0, 13, []), (1, 40, [(16, 26), (277, 23)]),
                                                (2, 40, [(22, 31), (276, 31)])])
def test_slider_thumb_reaches_both_ends_while_the_marks_stay_put(fw, card, glass, light, marks, pad, origins):
    lines = GLASS if glass else (b'controls raised',)
    if light:
        lines += (b'color bg #f2f4fa', b'color text #12151c')
    picked(fw, card, {}, lines=lines, LIGHT=light)
    bar = fw.fn('flat_bar_on', None, C.c_void_p, C.c_void_p, C.c_void_p, C.c_int, C.c_uint, C.c_int, C.c_uint, C.c_int)
    box = (C.c_int * 4)(10, 20, 300, 36)
    for part, centre in [(0, 10 + pad), (36, 10 + pad), (168, 160), (300, 310 - pad)]:
        canvas = Canvas(fw)
        bar(None, canvas.p, box, part, 0x333333, marks, 0x0053bc, 0)
        face = 0xf5f9ff if glass else 0xf4f5f7
        spans = [(x, x + w) for x, y, w, h, c in canvas.fills if y <= 38 < y + h and rgb_of(c) == face]
        assert spans and min(x for x, _ in spans) + max(end for _, end in spans) == 2 * centre
        assert any(c == rgba(0x0053bc) for *_, c in canvas.fills) == (part > 36)
        assert [r[:2] for _, r in canvas.arts] == origins
        assert all(name.endswith('_l') == bool(light) for name, _ in canvas.arts)


@pytest.mark.parametrize('light', [0, 1])
@pytest.mark.parametrize('reduced', [0, 1])
@pytest.mark.parametrize('w, h, radius', [(62, 56, 13), (54, 54, 27)])
def test_the_face_and_its_two_edges_respond_to_contact_even_without_motion(fw, card, light, reduced, w, h, radius):
    lines = GLASS + ((b'color bg #f2f4fa', b'color text #12151c') if light else ())
    picked(fw, card, {}, lines=lines, LIGHT=light, REDUCEMOTION=reduced)
    canvas = Canvas(fw)
    draw = fw.fn('glass_button', None, C.c_void_p, C.c_void_p, C.c_int, C.c_uint, C.c_int, C.c_int)
    box = (C.c_int * 4)(10, 20, w, h)
    accent, rest = 0x0053bc, 0xdde3ef if light else 0x3b4457

    def draw_state(state, pressure=0):
        canvas.fills.clear()
        draw(canvas.p, box, radius, accent if state > 0 else rest, state, pressure)
        assert list(box) == [10, 20, w, h]
        x0, y0, x1, y1 = bounds(canvas)
        dx, dy = ((1 if w == h else 2), 1) if pressure and not reduced and state >= 0 else (0, 0)
        assert (x0, y0, x1, y1) == (10 + dx, 20 + dy, 10 + w - dx, 20 + h - dy)

        def at(row):
            return next(c for x, y, a, b, c in reversed(canvas.fills) if x <= 10 + w // 2 < x + a and y <= row < y + b)
        return at(20 + h // 2), at(y0 + 1), at(y1 - 2)

    face, top, lip = draw_state(0)
    pressed, shadow, shine = draw_state(0, 256)
    assert rgb_of(face) != rgb_of(pressed) and pressed >> 24 > face >> 24
    assert rgb_of(top) == rgb_of(shine) == 0xffffff
    assert rgb_of(lip) == rgb_of(shadow) != 0xffffff
    assert rgb_of(draw_state(1)[0]) == accent and rgb_of(draw_state(1, 256)[0]) != accent
    assert draw_state(-1) == draw_state(-1, 256)
    assert 0 < draw_state(-1)[0] >> 24 < face >> 24


@pytest.mark.parametrize('light', [0, 1])
@pytest.mark.parametrize('pressed', [None, 'img_wifiswitch', 'img_btswitch'])
def test_quick_tiles_keep_their_bounds_and_use_the_selected_ink_only_while_on(fw, card, world, light, pressed):
    from test_nav_paint import quick_page
    lines = GLASS + (b'panel modern', b'panel tile #dde3ef' if light else b'panel tile #3b4457')
    if light:
        lines += (b'color bg #f2f4fa', b'color text #12151c')
    card.files[DST] = theme_file(*lines)
    lit = 'drop_btopen'
    names = {'img_wifiswitch': 'drop_wifi', 'img_btswitch': lit, 'img_gain': 'drop_highgaindisable'}
    _, icons, canvas = quick_page(fw, world, names, pressed=pressed, number='4', size=54, light=str(light), REDUCEMOTION=1)
    faces = []
    for i, (name, icon) in enumerate(icons.items()):
        x, y, w, h = world.at(icon)
        assert (x, y, w, h) == (30 + 80 * i, 40, 54, 54)
        suffix = '_l' if light and name != 'img_btswitch' else ''
        assert canvas.art('flat_' + names[name] + suffix) == [(x, y, 20, 10)]
        # The rim stays below half opacity at rest. Contact reverses the inner bevel even with motion off.
        rim, top, lip, foot = [cell_ink(canvas, x + 27, y + dy) for dy in (-1, 0, 53, 54)]
        if name == pressed:
            assert rgb_of(top) != 0xffffff == rgb_of(lip)
            assert rim >> 24 > 128
        else:
            assert rgb_of(lip) != 0xffffff == rgb_of(top)
            assert 0 < (max(top, lip) >> 24) < (max(rim, foot) >> 24) < 128
        faces.append(next(c for l, t, width, height, c in canvas.fills if l == x - 4 and width == 62 and t <= y + 27 < t + height))
    if not pressed:
        rest, on, disabled = faces
        assert rgb_of(on) == fw.fn('card_theme_lit', C.c_uint, C.c_uint)(fw.fn('flat_on', C.c_uint)())
        assert rgb_of(rest) == rgb_of(disabled) != rgb_of(on)
        assert 0 < disabled >> 24 < rest >> 24 < on >> 24


def test_a_glass_quick_press_repaints_the_whole_tile_on_its_parent(fw, st):
    from test_nav_painters import MODERN, Quick
    fw.mock('stock_quicksettings_trampoline', lambda *_: 0)
    fw.mock('stock_dispatch_trampoline', lambda *_: 0)
    quick = Quick(fw, st, MODERN)
    assert parse(fw, theme_file(b'material glass'))
    invalid = []
    fw.mock('widget_invalidate_force', lambda w, r, *_: invalid.append((w, struct.unpack('4i', C.string_at(r, 16)) if r else None)))
    quick.press('img_gain')
    quick.dispatch('img_gain', O['EVT_POINTER_UP_BEFORE'])
    x, y = quick.icons['img_gain'].box[:2]
    assert invalid == [(quick.menu.addr, (x - 4, y - 1, 62, 56))] * 2


def test_a_raised_quick_tile_extends_past_its_icon(fw, card, world):
    from test_nav_paint import quick_page
    card.files[DST] = theme_file(b'controls raised', b'panel modern')
    _, icons, canvas = quick_page(fw, world, {'img_gain': 'drop_highgain'}, number='4', size=54)
    x, y, w, h = world.at(icons['img_gain'])
    assert (w, h) == (54, 54)
    spans = [(l, l + width) for l, t, width, height, c in canvas.fills if t <= y + 27 < t + height and width == 62]
    assert (x - 4, x + 58) in spans


def test_glass_search_keeps_the_short_hint_in_the_field(fw, card, world, st):
    from test_nav_paint import named, search_window, ui_load
    picked(fw, card, {}, lines=GLASS)
    win = search_window(world)
    ui_load(fw, st, b'search_dialog', win)
    fw.mock('stock_search_init_trampoline', lambda *_: 9)
    assert fw.fn('ringnav_search_init', C.c_int, C.c_void_p, C.c_void_p)(win, 77) == 9
    assert world[named(world, win, 'search_edit')].props['tips'] == 'Search'


def cell_ink(canvas, x, y):
    return next(c for l, t, w, h, c in reversed(canvas.fills) if c >> 24 and l <= x < l + w and t <= y < t + h)


@pytest.mark.parametrize('light', [0, 1])
@pytest.mark.parametrize('name, image, height', [
    ('img_more', '', 26), ('img_playmode', 'play_cycle', 42), ('img_fav', 'play_fav', 42)])
def test_now_playing_buttons_have_an_even_edge_and_keep_their_fill(fw, card, st, world, light, name, image, height):
    lines = GLASS + ((b'color bg #f2f4fa', b'color text #12151c') if light else ())
    np = Np(fw, card, st, world, lines, files={}, first=False, LIGHT=light)
    view = world.add(np.win, 'view_album')
    mark = world.add(view, name, 'image', (0, 0, 50, 50), image=image)
    fw.fn('np_marks_page', None, C.c_void_p)(np.win)
    faces = []
    for pressed in (0, 1):
        world[mark].props['state_for_style'] = 'pressed' if pressed else 'normal'
        canvas = Canvas(fw)
        paint_bg(fw, view, canvas)
        dx = 4 + pressed * (2 if height == 26 else 1)
        dy = (50 - height) // 2 + pressed
        assert bounds(canvas) == (dx, dy, 50 - dx, 50 - dy)
        assert canvas.arts[0][1] == (15, 20, 20, 10)
        edge = cell_ink(canvas, 25, dy)
        assert edge == cell_ink(canvas, 25, 49 - dy) and 0 < edge >> 24 < 128
        face = cell_ink(canvas, 25, 25)
        assert cell_ink(canvas, 25, dy + 1) == face == cell_ink(canvas, 25, 48 - dy)
        assert any(0 < c >> 24 < edge >> 24 for _, y, w, _, c in canvas.fills if y == dy and w == 1)
        faces.append(face)
    assert rgb_of(faces[0]) != rgb_of(faces[1])


def test_slider_hint_and_balance_marks_follow_the_live_muted_colour(fw, card, st):
    from test_nav_playing import SliderPage
    card.files[PAIR] = theme_file(b'name Day', b'base compact', b'pair pictures', b'material glass',
                                 b'color bg #F2F4FA', b'color muted #454D5E')
    picked(fw, card, {}, lines=GLASS + (b'color muted #B4BBCB', b'pair day'), LIGHT=2)
    ui = Ui(fw)
    page = SliderPage(fw, ui, 'balance_page')
    marks = [w for w in ui.kids[page.win] if ui.text(w) in ('L', 'R')]
    assert len(marks) == 2
    for hour, muted in [(19, 0xb4bbcb), (7, 0x454d5e), (19, 0xb4bbcb)]:
        fw.fn('light_apply', None, C.c_void_p)((C.c_int * 11)(0, 0, hour))
        for label in [page.caption(ui), *marks]:
            st('paint_w', C.c_void_p).value = label
            stored = ui.prop(label, b'style:normal:text_color')
            assert style_color(fw, stored, b'text_color') == rgba(muted)


@pytest.mark.parametrize('on', [False, True])
@pytest.mark.parametrize('reduced', [0, 1])
def test_volume_press_follows_the_visible_hit_and_keeps_the_hidden_switch_value(fw, card, on, reduced):
    from test_nav_playing import SliderPage
    picked(fw, card, {}, lines=GLASS, REDUCEMOTION=reduced)
    ui = Ui(fw)
    fw.mock('widget_get_prop_bool', lambda w, key, default, *_: ui.ints.get((w, C.string_at(key)), default))
    fw.var('g_backlight_status', C.c_ubyte).value = 1
    page = SliderPage(fw, ui, 'bootvol_page')
    ui.top = page.win
    ui.set_str(page.switch, b'image', b'switch_on' if on else b'switch_off')
    ui.set_str(page.switch, b'state_for_style', b'disable')  # hidden toolbar
    hit = page.hit(ui)
    assert not ui.shown[page.navbar] and ui.box(hit) == (125, 28, 125, 44)

    def face():
        canvas = Canvas(fw)
        fw.fn('slider_paint', None, C.c_void_p, C.c_void_p)(page.win, canvas.p)
        return cell_ink(canvas, 218 if on else 158, 50)

    def send(target, kind):
        event = C.create_string_buffer(0x40)
        struct.pack_into('<i', event, O['EVENT_TYPE'], kind)
        ui.dirty.clear()
        ui.emit(target, kind, C.addressof(event))
        assert hit in ui.invalidated()

    rest = face()
    # Only the lit face is darkened under its white text. The accent stays the theme's.
    assert (rgb_of(rest), fw.fn('flat_on', C.c_uint)()) == (0x2a68c4, 0x3988ff)
    send(hit, O['EVT_POINTER_DOWN'])
    assert face() != rest
    send(page.win, O['EVT_POINTER_UP_BEFORE'])
    released = face()
    if reduced:
        assert released == rest
    ui.now += 160
    assert face() == rest


@pytest.mark.parametrize('reduced', [0, 1])
def test_ampm_press_and_abort_use_the_image_and_leave_the_wheel_selector_alone(fw, card, reduced):
    import test_nav_loop as loop
    import test_setting_edit as setting
    picked(fw, card, {}, lines=GLASS, REDUCEMOTION=reduced)
    ui = loop.Ui(fw)
    top, _ = setting.open_time(fw, ui)
    top.find(b'slide_view').ints[b'value'] = 1
    hit, = [w for w in top.find(b'time').children if w.kind == b'image']
    assert not fw.fn('field_widget', C.c_void_p, C.c_void_p, C.c_int)(top.p, 5)

    def face():
        canvas = Canvas(fw)
        setting.time_paint(fw, top, canvas)
        x, y, w, h = hit.box()
        return cell_ink(canvas, x + w // 2, y + h // 2)

    now = 1000
    fw.mock('time_now_ms', lambda *_: now)
    rest = face()
    ui.emit(hit, O['EVT_POINTER_DOWN'])
    assert face() != rest and hit.p in ui.invalidated
    ui.invalidated.clear()
    hit.strs[b'state_for_style'] = b'pressed'  # the abort can precede the style change
    ui.emit(hit, O['EVT_POINTER_ABORT'])
    released = face()
    if reduced:
        assert released == rest
    now += 160
    assert face() == rest and hit.p in ui.invalidated
    assert setting.index(top, 'tselector_hour') == 21
    ui.emit(hit, loop.EVT_CLICK)
    assert setting.index(top, 'tselector_hour') == 9


def highlight(rows, at):
    rows.canvas.fills.clear()
    rows.paint(at)
    return bounds(rows.canvas)


def test_a_glass_lists_chevron_uses_its_quiet_ink_over_its_paper(fw, card, bitmaps):
    picked(fw, card, {}, lines=GLASS + (b'color muted #B7CAD8',))
    bm = bitmaps(fw, [[px(0xffffff), px(0xffffff, 83)]])
    image_add(fw, b'list_into', bm)
    mark = mix(0x090b10, 0xb7cad8, 7, 10)
    assert bm.rows() == [[px(mark), px(mark, 83)]]


@pytest.mark.parametrize('rounded', [0, 1])
def test_a_pressed_glass_tile_draws_only_inside_the_tile(fw, card, world, rounded):
    from test_nav_paint import press_row
    picked(fw, card, {}, lines=GLASS, ROUNDED=rounded, REDUCEMOTION=1)
    row, tile = press_row(world, tile=True)
    canvas = Canvas(fw)
    paint_bg(fw, row, canvas)
    assert not bounds(canvas)
    assert paint_bg(fw, tile, canvas, stock=5) == 0
    x, y, r, b = bounds(canvas)
    assert 0 < x < 62 < r < 125 and 0 < y < 26 < b < 52
    world.set(tile, 'state_for_style', 'normal')
    canvas.fills.clear()
    assert paint_bg(fw, tile, canvas, stock=5) == 5 and not bounds(canvas)


@pytest.mark.parametrize('rounded', [0, 1])
def test_the_glass_selection_on_a_grid_follows_one_tile(fw, card, st, rounded):
    from test_nav_painters import grid
    rows = Rows(fw, card, st, GLASS, ROUNDED=rounded, REDUCEMOTION=1)
    grid(rows)
    rows.view.props['_ringnav_count'] = 12
    left = highlight(rows, 3)
    assert 0 < left[0] < 62 < left[2] < 125 and 48 <= left[1] < 72 < left[3] <= 96
    assert highlight(rows, 4) == (left[0] + 125, left[1], left[2] + 125, left[3])


def test_a_raised_selection_draws_its_lip_face_and_shadow_in_order(fw, card, st):
    rows = Rows(fw, card, st, (b'controls raised', b'accent #3988ff'), ROUNDED=1)
    assert bounds(rows.canvas) == (6, 48, 369, 97)
    assert [cell_ink(rows.canvas, 180, y) for y in (48, 72, 95, 96)] == [
        0x38ffffff, rgba(0x3988ff), 0x36000000, 0x58000000]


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


def test_classic_transitions_move_the_selection_directly_even_on_glass(fw, card, st):
    rows = Rows(fw, card, st, GLASS + (b'transitions classic',), ROUNDED=1)
    assert highlight(rows, 3) == (6, 145, 369, 191)
    assert highlight(rows, 1) == (6, 49, 369, 95)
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
    ('page:upper', None, 'keyboard_lower'), ('page:lower', 'abc', None), ('opt:abc', 'abc', None), ('unused', None, None)])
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


@pytest.mark.parametrize('scrubbing', [0, 1])
def test_a_thin_glass_track_does_not_grow_into_its_touch_area(fw, card, st, world, scrubbing):
    lines = GLASS + (b'page playing_page', b'move slider_play 33 252', b'size slider_play 309 4')
    np = Np(fw, card, st, world, lines, files={}, first=False)
    slider = world.add(np.win, 'slider_play', 'slider', box=(21, 233, 333, 44), value=50, max=100)
    st('np_slider', C.c_void_p).value = slider
    st('scrub').value = scrubbing
    fw.fn('card_rules_apply', None, C.c_void_p, C.c_int)(np.win, 0)
    assert world.at(slider) == (33, 232, 309, 44)
    fw.fn('paint_scrubber', None, C.c_void_p, C.c_void_p)(slider, np.canvas.p)
    assert bounds(np.canvas) == (0, 20, 309, 24) and not np.timers()


@pytest.mark.parametrize('ends', [0, 1])
def test_glass_previews_only_now_playings_own_stationary_metadata(fw, card, st, ends):
    from test_nav_lists import Ui as ListUi, draw_title
    picked(fw, card, {}, lines=GLASS, TITLEENDS=ends)
    ui = ListUi(fw)
    page = ui.widget('window', ui.wm)
    other = ui.widget('window', ui.wm)
    title = ui.widget('hscroll_label', page)
    album = ui.widget('hscroll_label', page)
    artist = ui.widget('hscroll_label', page, name='scrlabel_artist')
    foreign = ui.widget('hscroll_label', other, name='scrlabel_artist')
    detail = ui.widget('hscroll_label', page, name='scrlabel_detail')
    for key, w in [('np_win', page), ('np_title', title), ('np_album', album)]:
        st(key, C.c_void_p).value = w.at
    text = 'Song from the concert in London Live'
    preview = ('Song…Live', 0, O['ALIGN_H_LEFT']) if ends else (text, 1, 1)
    for label in (title, album, artist, foreign, detail):
        label.int(O['HSCROLL_TEXT_W'], len(text) * 10)
        expected = preview if label in (title, album, artist) else (text, 0, 1)
        assert draw_title(fw, label, text, 90, 0) == expected
        label.int(O['HSCROLL_XOFFSET'], 1)
        assert draw_title(fw, label, text, 90, 0) == (text, 0, 1)
    st('np_win', C.c_void_p).value = None
    artist.int(O['HSCROLL_XOFFSET'], 0)
    assert draw_title(fw, artist, text, 90, 0) == (text, 0, 1)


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
        panel(1, canvas.p, box, 66)
    assert not any(fb)
    paper = (9, 82, 357, 156, rgba(0x141923))
    inside_bezel(r[:4] for r in canvas.fills)
    if case == 'cached':
        assert paper not in canvas.fills and canvas.arts
        assert (None, paper[:4]) in canvas.arts
        inside_bezel(dst for _, dst in canvas.arts)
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


@pytest.mark.parametrize('visible', [True, False])
@pytest.mark.parametrize('width, left, right, top', [(83, 30, 302, 0), (96, 37, 296, 30)])
def test_centred_return_follows_its_glyph_and_disabled_more_is_muted(fw, card, st, world, visible, width, left, right, top):
    np = Np(fw, card, st, world, GLASS + (b'playing lock centred',), files={}, first=False)
    view = world.add(np.win, 'view_buttons')
    back = world.add(view, 'img_return', 'image', (0, 9, width, 60))
    world[back].visible = visible
    more = world.add(view, 'img_more', 'image', (375 - width, 4, width, 60), enable=0)
    fw.fn('np_centred_open', None, C.c_void_p)(np.win)
    fw.fn('np_marks_page', None, C.c_void_p)(np.win)
    for state in ('normal', 'pressed'):
        assert world[back].props[f'style:{state}:x_offset'] == 16
        assert world[back].props[f'style:{state}:y_offset'] == 0
    canvas = Canvas(fw)
    paint_bg(fw, view, canvas)
    assert bounds(canvas) == (left if visible else right, 24, right + 42, 54)
    inside_bezel([r[:4] for r in canvas.fills], top)
    assert canvas.arts[0][1] == (right + 11, 34, 20, 10)
    assert cell_ink(canvas, right + 21, 39) == rgba(0x2c2c2e, 0x58)
    assert canvas.fill == 0xff123456
    assert world.at(back) == (0, 9, width, 60) and world.at(more) == (375 - width, 4, width, 60)
    parse(fw, theme_file(b'playing lock centred'))
    fw.fn('np_marks_page', None, C.c_void_p)(np.win)
    for state in ('normal', 'pressed'):
        assert world[back].props[f'style:{state}:x_offset'] == 0
        assert world[back].props[f'style:{state}:y_offset'] == -5


@pytest.mark.parametrize('width, left, right, top', [(83, 30, 302, 0), (96, 37, 296, 30)])
@pytest.mark.parametrize('first', [0, 1])
def test_centred_top_buttons_stay_in_place_across_custom_marks(fw, card, st, world, width, left, right, top, first):
    card.files[PAIR + '.marks.png'] = png(256, 32, 6)
    np = Np(fw, card, st, world, GLASS + (b'playing lock centred',), files={}, first=False)
    pair = fw.fn('theme_pictures_pair', None, C.c_int)
    pair(first)
    view = world.add(np.win, 'view_buttons')
    back = world.add(view, 'img_return', 'image', (0, 9, width, 60))
    more = world.add(view, 'img_more', 'image', (375 - width, 4, width, 60))
    fw.fn('np_centred_open', None, C.c_void_p)(np.win)
    fw.fn('np_marks_page', None, C.c_void_p)(np.win)
    np.paint()
    for half in (first, 1 - first, first):
        pair(half)
        canvas = Canvas(fw)
        paint_bg(fw, view, canvas)
        assert bounds(canvas) == (left, 24, right + 42, 54)
        inside_bezel([r[:4] for r in canvas.fills], top)
        for state in ('normal', 'pressed'):
            assert world[back].props[f'style:{state}:x_offset'] == 16
            assert world[back].props[f'style:{state}:y_offset'] == 0
        assert canvas.arts[0][1] == ((right + 5, 23, 32, 32) if half else (right + 11, 34, 20, 10))
        assert world.at(back) == (0, 9, width, 60) and world.at(more) == (375 - width, 4, width, 60)
    assert np.pics.loads == ['file://' + PAIR + '.marks.png']


@pytest.mark.parametrize('style, cell', [('normal', 0), ('pressed', 1), ('disable', 0)])
def test_centred_custom_marks_keep_only_the_top_glass_faces(fw, card, st, world, style, cell):
    np = Np(fw, card, st, world, GLASS + (b'playing lock centred',), files={'marks.png': png(256, 32, 6)}, first=False)
    view = world.add(np.win, 'view_buttons')
    world.add(view, 'img_return', 'image', (0, 9, 83, 60))
    world.add(view, 'img_more', 'image', (292, 4, 83, 60), state_for_style=style)
    world.add(view, 'img_playmode', 'image', (292, 165, 83, 60), image='play_order')
    world.add(view, 'img_fav', 'image', (0, 168, 83, 60), image='play_fav')
    fw.fn('np_centred_open', None, C.c_void_p)(np.win)
    fw.fn('np_marks_page', None, C.c_void_p)(np.win)
    paint_bg(fw, view, np.canvas)
    assert np.pics.draws == [(0, (cell * 32, 0, 32, 32), (307, 23, 32, 32)),
                             (0, (128, 0, 32, 32), (317, 179, 32, 32)),
                             (0, (64, 0, 32, 32), (25, 182, 32, 32))]
    assert bounds(np.canvas) == (30, 24, 342 if style == 'pressed' else 344, 54)
    assert cell_ink(np.canvas, 51, 39)
    assert (cell_ink(np.canvas, 323, 39) == rgba(0x2c2c2e, 0x58)) == (style == 'disable')
    assert np.canvas.fill == 0xff123456


@pytest.mark.parametrize('name, image, dy', [('img_playmode', 'play_order', 3), ('img_fav', 'play_unfav', 0)])
def test_pinned_glass_face_glyph_and_mute_slide_together_without_a_picture(fw, card, st, world, name, image, dy):
    lines = GLASS + (b'playing lock centred', b'playing icons keep', b'playing icons slide')
    np = Np(fw, card, st, world, lines, files={}, first=False)
    mark = world.add(np.win, name, 'image', (275, 228, 80, 60), image=image, enable=0)
    fw.fn('np_centred_open', None, C.c_void_p)(np.win)
    fw.fn('np_marks_page', None, C.c_void_p)(np.win)
    for value, offset in [(0, 100), (1, -275)]:
        world[np.slide].props.update(value=value, xoffset=offset)
        canvas = Canvas(fw)
        canvas.clip = (0, 26, 375, 225)
        fw.fn('np_marks', None, C.c_void_p, C.c_void_p)(np.win, canvas.p)
        assert bounds(canvas) == (194, 237 + dy, 236, 279 + dy)
        assert cell_ink(canvas, 215, 258 + dy) == rgba(0x2c2c2e, 0x58)
        assert canvas.arts[0][1] == (205, 253 + dy, 20, 10)
    assert world.at(mark) == (275, 228, 80, 60)
    assert [t[2] for t in world.timers].count(16) == 1
    world.invalid.clear()
    assert world.fire(len(world.timers)) == 8 and world.invalid == [(np.win, None)]
    world[np.slide].props['xoffset'] = 0
    assert world.fire(len(world.timers)) == 7
    canvas = Canvas(fw)
    fw.fn('np_marks', None, C.c_void_p, C.c_void_p)(np.win, canvas.p)
    assert not canvas.fills and not canvas.arts


def test_no_extra_paints_between_pages_without_visible_art(fw, card, st, world):
    lines = GLASS + (b'playing lock centred', b'playing icons keep', b'playing icons slide')
    np = Np(fw, card, st, world, lines, files={}, page=1, first=False)
    world.add(np.win, 'img_playmode', 'image', (288, 228, 83, 60), image='play_order')
    fw.fn('np_centred_open', None, C.c_void_p)(np.win)
    fw.fn('np_marks_page', None, C.c_void_p)(np.win)
    canvas = Canvas(fw)
    paint = fw.fn('np_marks', None, C.c_void_p, C.c_void_p)
    paint(np.win, canvas.p)  # the whole lyrics page
    canvas.clip = (0, 26, 375, 225)
    for page, offset in [(1, 100), (2, -275), (2, 0), (2, 120), (3, -255)]:
        world[np.slide].props.update(value=page, xoffset=offset)
        paint(np.win, canvas.p)
    assert not canvas.loaded and not [t for t in world.timers if t[2] == 16]
    world[np.slide].props.update(value=1, xoffset=-275)
    paint(np.win, canvas.p)
    assert canvas.arts and [t[2] for t in world.timers] == [16]
    world.invalid.clear()
    assert world.fire(1) == 8 and world.invalid == [(np.win, None)]


@pytest.mark.parametrize('change', ['x', 'y', 'page', 'dark', 'lock', 'slide', 'reduce'])
def test_a_press_that_moved_or_lost_its_page_does_not_animate_on_release(fw, card, st, change):
    rows = Rows(fw, card, st, GLASS)
    surface = rows.rows[1].addr
    box = (C.c_int * 4)(0, 48, 375, 48)
    pressure = fw.fn('glass_pressure', C.c_int, C.c_void_p, C.c_void_p, C.c_void_p, C.c_int)
    contact = fw.fn('glass_contact', C.c_int, C.c_void_p)
    assert pressure(surface, rows.canvas.p, box, 1) == 256 and contact(surface)
    if change in ('x', 'y'):
        box[change == 'y'] += 1
    elif change == 'page':
        rows.page('another')
    elif change == 'slide':
        fw.mock('window_manager_is_animating', lambda *_: 1)
    elif change == 'reduce':
        switch(fw, 1)
    else:
        g(fw, 'g_backlight_status' if change == 'dark' else 'g_lockscreen_pageflag', change == 'lock')
    assert pressure(surface, rows.canvas.p, box, 0) == 0
    assert not contact(surface) and not rows.ours()


def test_glass_volume_replaces_only_quick_settings_brightness_card(fw, card, st, world):
    from test_nav_paint import volume, vol_paint
    picked(fw, card, {}, lines=GLASS + (b'panel modern',))
    dialog, vol, label = volume(fw, world, st, 50, under='statusbar_dialog')
    canvas = vol_paint(fw, dialog)
    assert world.at(vol) == (18, 226, 339, 62) and not world[vol].visible and not world[label].visible
    assert bounds(canvas) == (18, 226, 357, 288)
    assert [name for name, _ in canvas.arts][0] == 'flat_spk_quiet'
    assert not canvas.texts and canvas.fill == 0xff123456


@pytest.mark.parametrize('home', [True, False])
def test_glass_chevrons_follow_the_lit_row_and_return_the_canvas(fw, card, st, home):
    import test_nav_lists as lists
    picked(fw, card, {}, lines=GLASS + (b'color select #151719', b'color select-text #f3efe6'), HOME=1)
    page = lists.Page(lists.Ui(fw), lists.titles(3), name='home_page' if home else 'playlist_page')
    st('sel_w', C.c_void_p).value = page.view.at
    st('sel_row').value, st('sel_y').value = 1, 77
    canvas = lists.Canvas(fw)
    assert not lists.chevrons(fw, page, canvas)  # no stock icons
    strokes = [(y, c) for c, _, y, w, _ in canvas.fills if w == 2]
    centres = [77] if home else [lists.ROW_H * i + lists.ROW_H // 2 for i in range(3)]
    assert [y for y, _ in strokes] == [y for mid in centres for y in range(mid - 6, mid + 7)]
    ink = dict(strokes)
    selected = 77 if home else centres[1]
    for mid in centres:
        alpha = 255 if mid == selected else 177
        assert ink[mid] >> 24 == alpha and ink[mid - 6] >> 24 == alpha // 2
    assert ink[selected] == rgba(0xf3efe6)
    assert canvas.fill == lists.LCD_FILL and canvas.clips[-1] == canvas.clip
