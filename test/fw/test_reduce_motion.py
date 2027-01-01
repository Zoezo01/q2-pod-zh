"""Reduce Motion (Appearance, Q2POD REDUCEMOTION; docs/internals.md#reduce-motion): what each motion does with it on, off again,
and turned on or off with the motion running. Classic's flip and the cover's flights are test/coverflow.py's and test/patch.py's,
the startup clip test/build.py's, the backup test_setup.py's."""
import ctypes as C
import json

import pytest

import host
import test_coverflow as CF
import test_nav_display_library as D
import test_nav_lists as L
import test_nav_painters as P
import test_visualizer as V
from conftest import O, high_halves, pod_value
from test_card_theme import card  # noqa: F401 (a fixture)
from test_lock_glance import Bitmaps, Clock as LockClock, Glance, Lcd, fronted, ground, now, poll as lock_poll, run, touch, DOWN, WALLS, AURORA  # noqa: F401
from test_nav_lists import KEY_NEXT, KEY_PREV, Carousel, Page, chosen, key, paint, theme, titles, ui  # noqa: F401 (ui: a fixture)
from test_nav_loop import Clock, stock_bytes  # noqa: F401 (stock_bytes: a fixture)
from test_nav_paint import Canvas, rect, world  # noqa: F401 (world: a fixture)
from test_nav_painters import g
from test_theme_motion import CELL, COLOURS, HUBS, NP_FILES, PAUSED, PLAYING, SELECT_TEXT, TEXT, TWINKLES, X0, Y0, Np, Rows, fade_at, home_rows, px
from test_theme_pictures import cover_page, png, poll  # noqa: F401 (poll: a fixture)

THEMES = [t['index'] for t in host.tools_theme.builtins()]
TILES = {'select.png': png(12, 32, kind=6), 'select2.png': png(12, 32, kind=6)}


def switch(fw, on):
    """Turned on or off with config.ini already read, what is open and running left as it is."""
    fw.fn('pod_settings', None)()
    fw.var('settings__reduce_motion', C.c_int).value = on


# The setting
@pytest.mark.parametrize('stored, on', [(None, 0), (b'0', 0), (b'1', 1), (b'2', 0), (b'x', 0)])
def test_it_is_off_until_turned_on(fw, stored, on):
    L.AllKeysConfig(fw, **({} if stored is None else {'REDUCEMOTION': stored}))
    assert pod_value(fw, 'POD_REDUCE_MOTION') == on


def opened(ui):
    """Windows under the Appearance page, Return's way back: pages that slide, one that doesn't and a dialog."""
    under = {name: ui.add('window', None, (0, 0, 375, 320), name) for name in ('settings_page', 'coverflow_page', 'playing_page', 'wifi_page')}
    under['dialog'] = ui.add('dialog', None, (0, 0, 375, 320), 'confirminfo_dialog')
    for w in under.values():
        w.parent = ui.wm
        ui.wm.children.insert(0, w)
    for name, hint in (('settings_page', b'htranslate(duration=200)'), ('coverflow_page', b'split(duration=200)'), ('playing_page', b'htranslate')):
        under[name].props['anim_hint'] = hint
    return under


@pytest.mark.parametrize('index', THEMES)
def test_turned_on_the_pages_already_open_close_at_once(fw, index):
    """Appearance's row, in every theme: each open window's slide goes, since an empty anim_hint is both hints."""
    ui = D.Ui(fw)
    page = D.appearance(fw, ui, THEME=b'%d' % index)
    under = opened(ui)
    row = D.button_of(page.view(), 'Reduce Motion')
    assert D.readings(page.view())['Reduce Motion'] == 'Off'
    ui.click(row)
    assert D.readings(page.view())['Reduce Motion'] == 'On' and D.writes(fw)[-1] == ('REDUCEMOTION', 1)
    assert [under[n].props['anim_hint'] for n in ('settings_page', 'coverflow_page', 'playing_page')] == [b''] * 3
    assert 'anim_hint' not in under['dialog'].props
    ui.click(row)
    assert D.readings(page.view())['Reduce Motion'] == 'Off' and D.writes(fw)[-1] == ('REDUCEMOTION', 0)
    assert under['settings_page'].props['anim_hint'] == b''  # until it next opens


@pytest.mark.parametrize('index', THEMES)
def test_the_lock_screen_goes_at_once(fw, ui, index):
    """It slides away by a close hint of its own, stock's, and has no other."""
    slide = b'slide_left(duration=200,easing=cubic_out)'
    theme(fw, index, REDUCEMOTION=1)
    for on, left in ((1, b''), (0, slide)):
        switch(fw, on)
        w = ui.widget('window', ui.wm, name='saverscreen_page')
        w.props[b'close_anim_hint'] = slide
        fw.fn('navigation__motion_load', None, C.c_void_p, C.c_int)(w.at, 0)
        assert w.props == {**w.props, b'close_anim_hint': left} and b'anim_hint' not in w.props


# Windows
def test_split_retries_until_the_factory_accepts_it_then_registers_only_once(fw):
    register = fw.fn('window_split_register', None)
    factory, results = iter((0, 42, 42)), iter((-1, 0))
    fw.mock('window_animator_factory', lambda *_: next(factory))
    fw.mock('window_animator_factory_register', lambda *_: next(results))
    for attempts in (0, 1, 2, 2):
        register()
        assert len(fw.calls('window_animator_factory_register')) == attempts
    assert len(fw.calls('window_animator_factory')) == 3
    for _, (owner, name, create, *_) in fw.calls('window_animator_factory_register'):
        assert owner == 42 and C.string_at(name) == b'split' and create == CF.address(fw, 'window_split__split_create')
    fw.mock('window_animator_create', lambda *_: 123)
    make = fw.fn('window_split__split_create', C.c_void_p, C.c_int, C.c_void_p)
    for opening in (0, 1):
        assert make(opening, None) == 123
        assert fw.calls('window_animator_create')[-1][1][:2] == (opening, CF.address(fw, 'window_split__split_vt'))


@pytest.mark.parametrize('width, percent, sides, middle', [
    (375, 0, [(0, 187, 0), (187, 188, 187)], None),
    (375, .5, [(94, 93, 0), (187, 94, 281)], (93, 188)),
    (375, 1, [], (0, 375)),
    (101, .5, [(51, 50, 0)], (50, 51))])
def test_split_slides_the_two_sides_and_reveals_just_the_gap(fw, width, percent, sides, middle):
    """Only the snapshot's source coordinates scale with the LCD ratio. Each window keeps its own rows."""
    wa, canvas, draws = C.create_string_buffer(O['WA_SIZE']), Canvas(fw), []
    C.c_void_p.from_buffer(wa, O['WA_CANVAS']).value = canvas.p
    C.c_float.from_buffer(wa, O['WA_PERCENT']).value = percent
    C.c_float.from_buffer(wa, O['WA_RATIO']).value = 1.5

    def draw(lcd, image, src, dst, *_):
        draws.append((lcd, image - C.addressof(wa), tuple((C.c_float * 4).from_address(src)),
                      tuple((C.c_float * 4).from_address(dst))))
    fw.mock('lcd_draw_image', draw)
    # The two window pointers are four bytes apart. The previous one's high word is the current one's low word.
    a, b = high_halves(2)
    prev, curr = a << 32, b << 32 | a
    with P.mapped((prev, 0x1000), (curr & ~0xfff, 0x2000)):
        (C.c_int * 4).from_address(prev)[:] = [0, 30, width, 290]
        (C.c_int * 4).from_address(curr)[:] = [0, 26, width, 294]
        C.c_void_p.from_buffer(wa, O['WA_PREV_WIN']).value = prev
        C.c_void_p.from_buffer(wa, O['WA_CURR_WIN']).value = curr
        for name in ('split_halves', 'split_between'):
            assert fw.fn('window_split__' + name, C.c_int, C.c_void_p)(wa) == 0
    lcd = C.addressof(canvas.lcd)
    expected = [(lcd, O['WA_PREV_IMG'], (x * 1.5, 45, w * 1.5, 435), (dest, 30, w, 290)) for x, w, dest in sides]
    if middle:
        x, w = middle
        expected.append((lcd, O['WA_CURR_IMG'], (x * 1.5, 39, w * 1.5, 441), (x, 26, w, 294)))
    assert draws == expected


@pytest.mark.parametrize('np_anim', [0, 1])
@pytest.mark.parametrize('index', THEMES)
def test_windows_open_and_close_at_once(fw, ui, index, np_anim):
    """A page's slide (stock's own under Minimal, whose theme has no page hint), Now Playing's whatever Animate Now Playing
    says, and Cover Flow's split: no hint, or an empty one, is none in either direction. Off again, the next window has its motion."""
    theme(fw, index, NPANIM=np_anim, REDUCEMOTION=1)
    load = fw.fn('navigation__motion_load', None, C.c_void_p, C.c_int)
    cf_open = fw.fn('motion_open', None, C.c_void_p, C.c_char_p)
    fields = dict(host.tools_theme.motion_fields(host.tools_theme.builtins()[index]))
    hint = lambda kind: json.loads(fields[f'motion[MOTION_{kind}].hint'] or 'null')

    def window(name, **props):
        w = ui.widget('window', ui.wm, name=name)
        w.props.update({k.encode(): v for k, v in props.items()})
        return w

    def open_all():
        sliding, still = window('allmusic_page', anim_hint=b'htranslate'), window('wifi_page')
        playing, flow = window('playing_page'), window('coverflow_page')
        load(sliding.at, 0), load(still.at, 0), load(playing.at, 1), cf_open(flow.at, b'coverflow_page')
        return [w.props.get(b'anim_hint') for w in (sliding, still, playing, flow)]

    assert open_all() == [b'', None, None, None]
    switch(fw, 0)
    was = open_all()
    assert was[0] == (hint('PAGE') or 'htranslate').encode() and was[1] is None
    assert was[2] == (hint('PLAYING').encode() if np_anim and hint('PLAYING') else None)
    assert was[3] == (hint('COVERFLOW').encode() if hint('COVERFLOW') else None)


# Lists
@pytest.mark.parametrize('index', THEMES)
@pytest.mark.parametrize('way', [1, -1])
def test_a_level_and_homes_lists_jump_into_place(fw, index, way):
    """page_push (a folder, an artist's or card app's levels), one still sliding when the switch turned on at its rest."""
    CF.themed(fw, index, REDUCEMOTION=1)
    ui = CF.Ui(fw)
    lv = ui.make(0, 'list_view', 180, 48, 375, 200)
    view = ui.make(lv, 'scroll_view')
    push = fw.fn('page_push', C.c_int, C.c_void_p, C.c_int)
    assert push(view, way) == 0 and not ui.animators
    moves = CF.themed(fw, index)['motion.inplace.ms']
    assert ui.at(lv)[0] == (0 if moves else 180)
    switch(fw, 0)
    assert push(view, way) == bool(moves) and len(ui.animators) == bool(moves)


def test_homes_settings_list_shows_in_place(fw):
    _, ui, h, home = CF.home_open(fw, REDUCEMOTION=1)
    click, ctx = ui.handlers(h.rows['img_settings'])[0]
    rest = ui.at(h.sets)
    ui.animators.clear()
    C.CFUNCTYPE(C.c_int, C.c_void_p, C.c_void_p)(click)(ctx, 0)
    assert ui[h.sets].visible and not ui.animators and ui.at(h.sets)[0] == 0 and ui.at(h.sets)[1:] == rest[1:]


def test_a_list_comes_back_at_its_place_without_a_glide(fw, ui):
    theme(fw, 0, REDUCEMOTION=1)
    chosen(fw, ui, Page(ui, titles(40)), 25)
    ui.glides.clear()
    again = Page(ui, titles(40))
    paint(fw, again)
    assert again.selected == 25 and again.shows(25) and not ui.glides and again.offset
    switch(fw, 0)
    last = Page(ui, titles(40))
    paint(fw, last)
    assert len(ui.glides) == 1 and last.shows(25)


@pytest.mark.parametrize('on', [0, 1])
def test_the_selection_does_not_bump_at_a_lists_end(fw, ui, on):
    theme(fw, 0, REDUCEMOTION=on)
    page = Page(ui, titles(30))
    L.to_end(fw, ui, page)
    canvas = L.Canvas(fw)

    def selection():
        canvas.fills.clear(), canvas.rounds.clear()
        paint(fw, page, canvas.at)
        return canvas.fills.copy(), canvas.rounds.copy()
    before = selection()
    assert any(before)
    key(fw, ui, KEY_NEXT, ui.now + L.SLOW)
    assert page.selected == 29 and (selection() == before) == on


@pytest.mark.parametrize('code, lands', [(KEY_NEXT, 3), (KEY_PREV, 1)])
def test_a_carousels_tick_lands_at_once(fw, ui, code, lands):
    """carousel_glide: Home's carousel, and Cover Flow's steps, taps and the glide a lifted finger leaves."""
    theme(fw, 1, REDUCEMOTION=1)
    home = Carousel(fw, ui)
    key(fw, ui, code)
    assert fw.calls('slide_menu_set_value')[-1][1][:2] == (home.menu.at, lands)
    assert not home.started and not home.blocks and home.menu.int(O['SLIDE_OFFSET']) == 0


@pytest.mark.parametrize('reduced', [0, 1])
def test_a_swipe_commits_the_stock_animators_target_only_with_motion_off(fw, ui, reduced):
    theme(fw, 1, REDUCEMOTION=reduced)
    home = Carousel(fw, ui, index=4)
    home.live(-30)
    animator = home.create()
    home.menu.ptr(O['SLIDE_ANIMATOR'], animator)
    C.c_void_p.from_address(animator + O['ANIM_WIDGET']).value = home.menu.at
    C.c_int.from_address(animator + O['ANIM_X_TO']).value = -home.stride
    assert fw.fn('ringnav_slide_start', C.c_int, C.c_void_p)(animator) == 0
    if reduced:
        assert home.destroyed == [animator] and not home.started
        assert home.menu.int(O['SLIDE_OFFSET']) == 0 and not home.menu.ptr(O['SLIDE_ANIMATOR'])
        assert fw.calls('slide_menu_set_value')[-1][1][:2] == (home.menu.at, 0)
    else:
        assert home.started == [(-home.stride, 0)] and not home.destroyed
        assert home.menu.int(O['SLIDE_OFFSET']) == -30 and not fw.calls('slide_menu_set_value')


def test_a_finger_let_go_short_of_the_next_card_puts_this_one_back_and_repaints(fw, ui):
    """The index stays, so stock's setter repaints nothing."""
    theme(fw, 1, REDUCEMOTION=1)
    home = Carousel(fw, ui)
    home.live(-30)
    before = len(fw.calls('widget_invalidate_force'))
    assert fw.fn('carousel_glide', C.c_int, C.c_void_p, C.c_int, C.c_uint, C.c_int)(home.menu.at, 0, 250, 0) == 0
    assert home.menu.int(O['SLIDE_OFFSET']) == 0 and home.menu.int(O['SLIDE_INDEX']) == 2
    assert [a[0] for _, a in fw.calls('widget_invalidate_force')[before:]] == [home.menu.at]


def test_a_carousel_gliding_as_it_turns_on_lands_at_the_next_step_and_glides_again_off(fw, ui):
    home = Carousel(fw, ui)
    key(fw, ui, KEY_NEXT)
    running = home.menu.ptr(O['SLIDE_ANIMATOR'])
    home.live(-home.stride * 2 // 5)
    switch(fw, 1)
    glide = fw.fn('carousel_glide', C.c_int, C.c_void_p, C.c_int, C.c_uint, C.c_int)
    assert glide(home.menu.at, -2 * home.stride, 250, O['EASE_FOLLOW']) == 0
    assert home.destroyed == [running] and home.menu.ptr(O['SLIDE_ANIMATOR']) == 0 and home.menu.int(O['SLIDE_OFFSET']) == 0
    assert fw.calls('slide_menu_set_value')[-1][1][:2] == (home.menu.at, 4)
    switch(fw, 0)
    started = len(home.started)
    assert glide(home.menu.at, -home.stride, 250, 0) == 1 and len(home.started) == started + 1


# A card theme's Now Playing
def test_a_spinning_cover_stays_upright_and_stands_up_if_it_had_turned(fw, card, st, world, poll):
    clock = Clock(fw)
    fw.mock('mclGetPlayStatus', lambda *_: PLAYING)
    g(fw, 'g_backlight_status', 1)
    _, pics, _, _, paint = cover_page(fw, card, st, world, {'mask.png': png(8, 8, 6)}, lines=(b'cover spin',))
    shown = []
    fw.mock('widget_invalidate_force', lambda w, r, *_: shown.append(rect(r)) or 0)

    def turn(steps):
        for _ in range(steps):
            clock.now += 33
            poll()
            paint()
        return pics.picture(len(pics.made) - 1)[4]
    paint()
    upright = pics.picture(len(pics.made) - 1)[4]
    assert turn(45) != upright and len(shown) == 45
    switch(fw, 1)
    paint()  # Now Playing back on top
    shown.clear()
    assert turn(5) == upright and not shown
    switch(fw, 0)
    assert turn(45) != upright and len(shown) == 45


@pytest.mark.parametrize('lines', [HUBS, TWINKLES])
def test_moving_pictures_rest_on_their_first_frame_without_a_timer(fw, card, st, world, lines):
    np = Np(fw, card, st, world, lines, REDUCEMOTION=1)
    first = np.frames()
    assert set(first.values()) == {0} and not np.timers()
    world.window('volume_dialog', 'dialog')
    world.invalid.clear()
    for _ in range(3):
        assert np.frames() == first and not np.timers()
    assert not world.invalid


@pytest.mark.parametrize('lines, ms', [(HUBS, 240), (TWINKLES, 120)])
def test_moving_pictures_mid_run_go_to_their_first_frame_and_run_again_off(fw, card, st, world, lines, ms):
    np = Np(fw, card, st, world, lines)
    for _ in range(ms // 40):
        np.fire()
    assert any(np.frames().values())
    switch(fw, 1)
    world.invalid.clear()
    assert np.fire() == 7 and world.invalid  # the tick that was running puts the cells back
    assert not any(np.frames().values())
    switch(fw, 0)
    np.paint()
    seen = [np.fire() and any(np.frames().values()) for _ in range(80)]
    assert any(seen)


def test_a_two_frame_row_turned_still_while_paused_is_never_drawn_past_its_frames(fw, card, st, world):
    np = Np(fw, card, st, world, (b'motion cell 22', b'motion 0 loop 2 0 0'))
    np.fire(), np.fire()
    np.player.status = PAUSED
    np.fire()
    assert np.frames() == {0: 1}
    switch(fw, 1)
    assert np.frames() == {0: 0}
    switch(fw, 0)
    assert np.frames() == {0: 0}


def test_a_play_pause_picture_still_follows_playback(fw, card, st, world):
    """state rows tell what is playing, so they and their timer stay, beside a loop row that rests."""
    np = Np(fw, card, st, world, (*HUBS, b'motion 1 state 2 0 0'), REDUCEMOTION=1)
    assert np.frames() == {0: 0, 1: 1}
    assert all(np.fire() == 8 for _ in range(10)) and np.frames() == {0: 0, 1: 1}
    np.player.status = PAUSED
    world.invalid.clear()
    assert np.fire() == 7 and world.invalid == [(np.win, (X0, Y0, CELL, CELL))]
    assert np.frames() == {0: 0, 1: 0}


# A card theme's lists
def test_the_selections_text_does_not_fade_in(fw, card, st):
    rows = Rows(fw, card, st, (*COLOURS, b'fade 120'), REDUCEMOTION=1)
    rows.paint(2)
    assert not rows.ours() and not fade_at(fw).value
    assert rows.ink(rows.rows[2]) == SELECT_TEXT and rows.ink(rows.rows[1]) == TEXT


def test_homes_selected_row_is_its_full_size_at_once(fw, card, st):
    rows, labels = home_rows(fw, card, st, (b'fade 120', b'grow 3'))
    switch(fw, 1)
    rows.clock.now += 1000
    while rows.ours() and rows.fire() == 8:
        pass
    rows.paint(2)
    assert px(labels) == [28, 28, 31, None] and not fade_at(fw).value  # full size at once, the row left at its own


def test_a_fade_running_as_it_turns_on_still_ends(fw, card, st):
    rows = Rows(fw, card, st, (*COLOURS, b'fade 120'))
    rows.paint(2)
    assert fade_at(fw).value
    switch(fw, 1)
    assert [rows.fire() for _ in range(3)] == [8, 8, 7] and not fade_at(fw).value
    assert rows.ink(rows.rows[2]) == SELECT_TEXT and rows.ink(rows.rows[1]) == TEXT
    switch(fw, 0)
    rows.paint(1)
    assert fade_at(fw).value


def test_the_selection_does_not_blink(fw, card, st):
    rows = Rows(fw, card, st, (b'blink 530',), TILES, REDUCEMOTION=1)
    start = rows.clock.now
    assert not rows.ours()
    for at in (0, 530, 1590, 15000):
        rows.clock.now = start + at
        assert rows.paint()[0] == 0  # select.png
    switch(fw, 0)
    rows.clock.now = start + 530
    assert rows.paint()[0] == 1 and len(rows.ours()) == 1


def test_a_blink_on_its_other_half_as_it_turns_on_goes_steady(fw, card, st):
    rows = Rows(fw, card, st, (b'blink 530',), TILES)
    rows.fire(530)
    assert rows.paint()[0] == 1
    switch(fw, 1)
    rows.invalid.clear()
    answer = rows.fire()
    assert rows.invalid and answer == 7 and rows.paint()[0] == 0


# At a Glance's lock screen
@pytest.mark.parametrize('style', ['1', '3'])
def test_the_shine_never_starts(fw, mcl, now, style):
    def look(glance):
        lcd = Lcd(fw)
        lcd.paint(fw, glance['slider'])
        return lcd.boxes, lcd.texts
    still = Glance(fw, mcl, queue=1, LOCKSLIDER=style, REDUCEMOTION='1')
    for lit in (0, 1):  # the screen dark, then lit again
        fw.var('g_backlight_status', C.c_ubyte).value = lit
        lock_poll(fw)
    assert not still.timers.of(fw, 'shine')
    resting = look(still)
    switch(fw, 0)
    assert look(Glance(fw, mcl, queue=1, LOCKSLIDER=style)) == resting


def test_the_clock_held_turns_the_view_at_once(fw, mcl, now):
    LockClock(fw, 5000)
    Bitmaps(fw)
    glance = Glance(fw, mcl, picture=WALLS[AURORA], queue=1, REDUCEMOTION='1')
    fronted(fw)
    touch(fw, DOWN, 100, 40)
    assert run(fw, glance, 'turn') == 0 and not glance.timers.of(fw, 'fade_step')
    seen, _ = ground(fw, glance)
    assert len(seen) == 1 and glance.boxes()['time'][:2] == (36, 16)  # the picture, the large clock


# Home's album art
def test_homes_art_stops_where_it_is_and_drifts_on_from_there(fw, mcl):
    _, ui, h, _ = CF.home_open(fw)
    home = CF.drifting(fw)
    fw.mock('time_now_ms', lambda *_: 4321)
    art = fw.fn('coverflow_home_art', None, C.c_void_p)
    drift = fw.fn('coverflow_home__home_drift', C.c_int, C.c_void_p)
    art(h.win)
    home.tw, home.pane, home.drift_ms = 300, 0, 5000  # a paint with no cover to load takes them
    assert home.drift
    switch(fw, 1)
    ui.dirty.clear()
    assert drift(None) == 0 and not home.drift and not ui.dirty and home.drift_ms == 5000
    home.tw, home.pane = 300, 0
    art(h.win)
    assert not home.drift
    switch(fw, 0)
    home.tw, home.pane = 300, 0
    art(h.win)
    assert home.drift and home.drift_ms == 5000


# What it leaves moving: each motion's own test again, with the switch on (the Centred controls' and song name's: test_np_centred.py)
def test_an_album_title_on_now_playing_still_scrolls(fw, ui, st):
    switch(fw, 1)
    L.test_the_album_marquee_holds_scrolls_holds_and_comes_back(fw, ui, st)
    assert pod_value(fw, 'POD_REDUCE_MOTION')


def test_a_selected_rows_long_title_still_scrolls(fw, ui, st):
    switch(fw, 1)
    L.test_the_selected_rows_long_title_scrolls(fw, ui, st)
    assert pod_value(fw, 'POD_REDUCE_MOTION')


@pytest.mark.parametrize('test', [V.test_painting_the_window_on_the_page_starts_its_timer_once, CF.test_a_drag_moves_the_covers_after_the_slop])
def test_the_visualizer_and_covers_under_a_finger_still_move(fw, test):
    switch(fw, 1)
    test(fw)
    assert pod_value(fw, 'POD_REDUCE_MOTION')


@pytest.mark.parametrize('test', [P.test_on_the_lyrics_page_the_follow_glides, P.test_a_codec_badge_fades_out_into_the_glyph_and_the_glyph_fades_in])
def test_lyrics_still_scroll_and_the_codec_badge_still_fades(fw, st, test):
    switch(fw, 1)
    test(fw, st)
    assert pod_value(fw, 'POD_REDUCE_MOTION')
