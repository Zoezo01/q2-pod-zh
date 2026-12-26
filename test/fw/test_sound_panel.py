"""Centre + Return's DSP Panel, with the real page handlers and EQ files."""
import ctypes as C

import pytest

from conftest import Config, O, key_event, pod_value, rgba
from test_nav_display_library import Hold, stand_in  # noqa: F401 a fixture, by name
from test_nav_painters import CLASSIC, MINIMAL, MODERN, Canvas, Ui, g, mix
from test_peq_page import ACTIVE, EQ_3, EQ_OFF, EQ_PEQ, Card, owner, saved, state

HOLDS = [(0, b'playset/equalizer_page'), (1, b'playset/bootvol_page')]  # EQ and Smart Width


class Panel(Ui):
    def __init__(self, fw, mode=EQ_OFF, **settings):
        super().__init__(fw)
        self.caller = self.window('playing_page')
        self.routes = []
        self.now = 2000
        g(fw, 'g_backlight_status', 1)
        fw.mock('time_now_ms', lambda *_: self.now)
        Config(fw, CENTRERETURN=22, **settings)
        self.card = Card(fw, {ACTIVE: saved(state(fw, mode, gains=(3, -2, 0)))})
        g(fw, 'g_equalizer_flag', int(mode != EQ_OFF))
        fw.mock('widget_factory_create_widget', lambda f, kind, parent, x, y, w, *_:
                self.add(C.string_at(kind).decode(), self.nodes[parent], (x, y, w, 0)).addr)
        fw.mock('stock_locale_tr_trampoline', lambda loc, key, *_: self.c({'gain_low': 'Low', 'gain_high': 'High'}[C.string_at(key).decode()]))
        fw.mock('navigator_to', self.open)
        fw.mock('navigator_to_with_context', self.open)
        fw.mock('timer_add', lambda *_: 1)
        fw.fn('centre_return_open', None, C.c_void_p, C.c_int)(self.caller.addr, 22)
        self.dialog = self.top
        self.shade, self.view = self.dialog.children[-2:]
        self.buttons = [c for c in self.view.children if c.kind == 'button']

    def open(self, path, *_):
        path = C.string_at(path)
        self.routes.append(path)
        if path == b'dialog/sortselect_dialog':
            self.add('view', self.window('sortselect_dialog', kind='dialog'), name='stock')

    def click(self, i):
        self.fire(self.buttons[i], O['EVT_CLICK'])

    def touch(self, i):
        self.pressed = 1
        self.fire(self.buttons[i], O['EVT_POINTER_DOWN'], key_event(0, O['EVT_POINTER_DOWN']))

    def key(self, name):
        return self.fw.fn('sound_panel_key', C.c_int, C.c_void_p, C.c_uint)(self.top.addr, O['KEY_' + name])

    def labels(self, i):
        return [self.text(c) for c in self.buttons[i].children if c.visible and c.text]

    def paint(self):
        canvas = Canvas(self.fw)
        self.fw.fn('sound_panel_paint', None, C.c_void_p)(canvas.addr)
        return canvas

    def poll(self, ms):
        self.now += ms
        self.fw.fn('sound_panel_poll', None)()


def test_panel_keeps_the_caller_and_visits_four_buttons_clockwise(fw):
    p = Panel(fw, EQ_PEQ, STEREOWIDTH=6, WIDTHMODE=1, DYNAMICS=1, SURROUND=1)
    assert not p.dialog.child('stock').visible and p.caller.visible
    assert [p.labels(i) for i in range(4)] == [['EQ', 'On', 'Hold for presets'], ['Smart Width', 'On', 'Hold · 110%'],
                                              ['Dynamics', 'Low'], ['Surround', 'On']]
    x, y = p.view.box[:2]
    tiles = [(x + bx, y + by, w, h) for bx, by, w, h in (b.box for b in p.buttons[:4])]
    assert [b.box for b in p.buttons[:4]] == [(104, 12, 135, 76), (196, 96, 135, 76),
                                              (104, 180, 135, 76), (12, 96, 135, 76)]
    accent = rgba(fw.fn('flat_on', C.c_uint)())
    for i in (0, 1, 2, 3, 0):
        boxes = p.paint().boxes
        assert [box for box, _, radius in boxes if radius == 16] == tiles
        assert [box for box, ink, radius in boxes if radius == 16 and ink == accent] == [tiles[i]]
        assert sum(radius == 2 for _, _, radius in boxes) == 4
        assert p.key('NEXT')
    assert p.key('PREV') and p.key('PREV')
    assert p.key('CENTER') and p.labels(3) == ['Surround', 'Off']
    assert not p.key('PLAY') and not p.key('BACK_BTN') and not p.key('FWD_BTN')
    p.pressed = 1
    assert p.key('CENTER') and p.labels(3) == ['Surround', 'Off']
    p.pressed = 0
    p.window('equalizer_page')
    p.click(1)
    assert not p.key('NEXT') and pod_value(fw, 'POD_WIDTH_MODE') == 1


@pytest.mark.parametrize('theme', [CLASSIC, MINIMAL, MODERN])
@pytest.mark.parametrize('light', [0, 1])
def test_panel_uses_quick_settings_colours(fw, theme, light):
    p = Panel(fw, THEME=theme, LIGHT=light, ACCENT=4)
    canvas = p.paint()
    half = fw.fn('ipod_light', C.c_int)()
    x, y = p.view.box[:2]
    paper = 0xffffff if half else 0x1c1c1e
    edge = 0x6e6e73 if half else 0x98989d
    accent = fw.fn('flat_on', C.c_uint)()
    assert canvas.boxes[0] == ((x, y, 343, 268), rgba(edge), 24)
    assert canvas.boxes[1] == ((x + 2, y + 2, 339, 264), rgba(paper), 22)
    assert canvas.boxes[2][1] == rgba(accent)
    assert canvas.boxes[3] == ((x + 106, y + 14, 131, 72), rgba(mix(paper, accent, 1 if half else 2, 10)), 14)
    assert [ink for _, ink, radius in canvas.boxes[4:] if radius == 16] == [rgba(mix(paper, edge, 1, 10))] * 3
    bx, by, w, h = p.buttons[4].box
    assert (w, h) == (48, 48)
    assert canvas.boxes[-1][0] == (x + bx + 9, y + by + 9, 30, 30)
    assert canvas.fill == canvas.start[0]


def test_panel_taps_keep_width_and_offer_the_slider_only_when_needed(fw):
    p = Panel(fw, CROSSFEED=2)
    p.click(1)
    assert p.routes[-1] == b'playset/bootvol_page' and p.labels(1) == ['Smart Width', 'On', 'Hold · 100%']
    fw.fn('width_preview', None, C.c_int)(6)
    p.fire(p.dialog, O['EVT_WINDOW_FOREGROUND'])
    assert p.labels(1) == ['Smart Width', 'On', 'Hold · 110%']
    p.click(1)
    assert p.labels(1) == ['Smart Width', 'Off', 'Hold · 110%']
    p.click(1)
    assert len(p.routes) == 2
    for level in ('Low', 'High', 'Off'):
        p.click(2)
        assert p.labels(2) == ['Dynamics', level]
    p.click(3)
    assert p.labels(3) == ['Surround', 'On'] and pod_value(fw, 'POD_CROSSFEED') == 2
    fw.mock('write_int_config', lambda *_: -1)
    p.click(2)
    assert p.labels(2) == ['Dynamics', 'Off'] and p.text(p.dialog.children[-1]) == 'Could not save setting'


def test_smart_explains_the_threshold_when_a_slider_is_already_open(fw):
    from test_misc import xf
    p = Panel(fw)
    xf(fw).page = p.caller.addr
    p.click(1)
    assert p.routes == [b'dialog/sortselect_dialog'] and xf(fw).page == p.caller.addr
    assert p.labels(1) == ['Smart Width', 'On', 'Hold · 100%']
    assert p.text(p.dialog.children[-1]) == 'Set Stereo Width above 100%'


@pytest.mark.parametrize('mode', [EQ_3, EQ_PEQ])
def test_short_press_restores_eq_without_recalling_output_settings(fw, mode):
    p = Panel(fw, mode, WIDTHMODE=1)
    before = p.card.files[ACTIVE]
    assert p.key('CENTER') and p.card.state().mode == EQ_OFF
    assert p.card.state().hold == (mode == EQ_3)
    p.click(0)
    assert p.card.files[ACTIVE] == before and pod_value(fw, 'POD_WIDTH_MODE') == 1
    p.card.fail_writes = True
    p.click(0)
    assert p.card.state().mode == mode and p.text(p.dialog.children[-1]) == 'Switch failed; EQ unchanged'


def test_first_short_press_switches_on_the_saved_advanced_curve(fw):
    p = Panel(fw)
    p.click(0)
    assert p.card.state().mode == EQ_PEQ and p.labels(0)[1] == 'On'
    assert p.routes == [b'dialog/sortselect_dialog']


def centre_hold(fw):
    return fw.fn('ringnav_keylong', C.c_int, C.c_void_p, C.c_void_p)(None, key_event(O['KEY_CENTER'], O['EVT_KEY_LONG']))


@pytest.mark.parametrize('i, page', HOLDS)
def test_hold_centre_takes_only_eq_and_smart_width_and_consumes_its_release(fw, i, page):
    p = Panel(fw)
    for _ in range(2):  # Surround, Dynamics: stock's hold
        p.key('PREV')
        centre_hold(fw)
    assert len(p.routes) == 1 and len(fw.calls('stock_keylong_trampoline')) == 2
    for _ in range(2 + i):  # round to EQ, Smart Width
        p.key('NEXT')
    assert centre_hold(fw) == 11
    assert p.routes[-1] == page and p.card.state().mode == EQ_OFF and pod_value(fw, 'POD_WIDTH_MODE') == 0
    assert len(fw.calls('stock_keylong_trampoline')) == 2
    rim = fw.fn('rim_centre', C.c_int, C.c_uint)
    assert rim(O['KEY_CENTER']) and not rim(O['KEY_CENTER'])


@pytest.mark.parametrize('i, page', HOLDS)
def test_touch_and_hold_opens_its_page_once_without_toggling(fw, i, page):
    p = Panel(fw)
    p.touch(i)
    p.poll(O['RATE_HOLD_MS'] - 1)
    assert len(p.routes) == 1
    p.poll(1)
    p.poll(1000)
    assert p.routes == [b'dialog/sortselect_dialog', page]
    assert fw.calls('widget_dispatch_event_to_target_recursive')
    assert p.card.state().mode == EQ_OFF and pod_value(fw, 'POD_WIDTH_MODE') == 0


@pytest.mark.parametrize('how', ['centre', 'touch'])
def test_holding_smart_width_sets_the_width_and_the_panel_shows_it_on_return(fw, how):
    from test_misc import xf
    p = Panel(fw, STEREOWIDTH=6, WIDTHMODE=1)

    def slider(path, *_):
        p.open(path)
        page = p.window('bootvol_page')
        p.add('label', p.add('view', page, name='view_navbar'))
        for name in ('img_bootswitch', 'view_bootvol', 'slider_bootvol', 'img_dec', 'img_add', 'label_vol'):
            p.add('view', page, name=name)

    fw.mock('navigator_to', slider)
    if how == 'centre':
        p.key('NEXT')
        assert centre_hold(fw) == 11
    else:
        p.touch(1)
        p.poll(O['RATE_HOLD_MS'])
        p.pressed = 0
    page = p.top
    assert page.name == 'bootvol_page' and xf(fw).page == page.addr and p.text(page.child('label_vol')) == '110%'
    assert fw.fn('xfade_key', C.c_int, C.c_void_p, C.c_uint)(page.addr, O['KEY_NEXT'])
    p.card.files['/mnt/data/config.ini'] = b''
    p.fire(page, O['EVT_DESTROY'])
    assert [(C.string_at(a[2]), a[0]) for _, a in fw.calls('write_int_config')] == [(b'STEREOWIDTH', 17)]  # 115%
    p.top = p.dialog
    p.fire(p.dialog, O['EVT_WINDOW_FOREGROUND'])
    assert p.labels(1) == ['Smart Width', 'On', 'Hold · 115%'] and len(p.dialog.children) == 3  # no notice


def test_holding_smart_width_says_so_when_a_slider_is_already_open(fw):
    from test_misc import xf
    p = Panel(fw, STEREOWIDTH=6)
    xf(fw).page = p.caller.addr
    p.key('NEXT')
    assert centre_hold(fw) == 11
    assert p.routes == [b'dialog/sortselect_dialog'] and p.labels(1) == ['Smart Width', 'Off', 'Hold · 110%']
    assert p.text(p.dialog.children[-1]) == 'Close the open slider first'


def test_dragging_away_cancels_the_touch_hold(fw, st):
    p = Panel(fw)
    p.touch(0)
    st('touch_x').value = 11
    p.poll(O['RATE_HOLD_MS'])
    assert p.routes == [b'dialog/sortselect_dialog'] and p.card.state().mode == EQ_OFF


def test_idle_close_waits_for_the_finger_and_a_full_five_seconds_after_return(fw):
    p = Panel(fw)
    p.poll(4999)
    p.key('NEXT')
    p.poll(4999)
    p.click(2)
    p.poll(4999)
    p.pressed = 1
    p.poll(5000)
    p.pressed = 0
    p.window('bootvol_page')
    p.poll(20000)
    p.top = p.dialog
    p.fire(p.dialog, O['EVT_WINDOW_FOREGROUND'])
    p.poll(4999)
    assert not fw.calls('window_close')
    p.poll(1)
    assert [args[0] for _, args in fw.calls('window_close')] == [p.dialog.addr]


@pytest.mark.parametrize('how', ['return', 'outside', 'close', 'gesture'])
def test_close_releases_simple_comparison_preamp_and_forgets_the_dialog(fw, how):
    p = Panel(fw, EQ_3)
    p.click(0)
    assert p.card.state().hold
    if how == 'return':
        p.fire(p.dialog, O['EVT_KEY_UP'], key_event(O['KEY_RETURN'], O['EVT_KEY_UP']))
    elif how == 'gesture':
        fw.fn('centre_return_open', None, C.c_void_p, C.c_int)(p.dialog.addr, 22)
    else:
        p.fire(p.shade if how == 'outside' else p.buttons[-1], O['EVT_CLICK'], key_event(0, O['EVT_CLICK']))
    assert fw.calls('window_close')[-1][1][0] == p.dialog.addr
    p.fire(p.dialog, O['EVT_DESTROY'])
    assert not p.card.state().hold and not p.key('CENTER')
    assert not p.caller.children


@pytest.mark.parametrize('retry', ['close', 'output'])
def test_failed_comparison_release_retries_before_changing_output(fw, retry):
    p = Panel(fw, EQ_3)
    output = fw.fn('eq_output', None, C.c_char_p)
    output(b'3.5mm')
    p.click(0)
    p.card.fail_writes = True
    told = []
    fw.mock('stock_eq_trampoline', lambda *_: told.append(p.card.state().hold))
    p.fire(p.dialog, O['EVT_DESTROY'])
    assert p.card.state().hold and not told
    assert p.text(p.caller.children[-1]) == 'EQ off. Level may still be reduced'
    if retry == 'output':
        output(b'usb')
        assert owner(p.card) == '3.5mm' and not told
        p.card.fail_writes = False
        output(b'usb')
        assert owner(p.card) == 'usb'
    else:
        p.card.fail_writes = False
        p.top = p.caller
        fw.fn('centre_return_open', None, C.c_void_p, C.c_int)(p.caller.addr, 22)
        p.fire(p.top, O['EVT_DESTROY'])
    assert p.card.state().mode == EQ_OFF and not p.card.state().hold
    assert told and told[0] == 0


def test_bypassed_channels_explain_why_without_overwriting_the_preset(fw):
    p = Panel(fw, MONO=1, DYNAMICS=1)
    assert p.labels(0)[1] == 'Off' and p.labels(2) == ['Dynamics', 'Bypassed']
    p.click(2)
    assert p.text(p.dialog.children[-1]) == 'Turn off Mono Audio'
    assert pod_value(fw, 'POD_DYNAMICS') == 1


def test_panel_tracks_the_output_and_resumes_surround_without_a_write(fw):
    fw.mock('mclGetPlayStatus', lambda *_: 2)
    fw.mock('mclGetOutputWay', lambda *_: 2)
    p = Panel(fw, SURROUND=1, DYNAMICS=1)
    assert p.labels(3) == ['Surround', 'Bypassed'] and p.labels(2) == ['Dynamics', 'Low']
    p.click(3)
    assert p.text(p.dialog.children[-1]) == 'Connect headphones'
    fw.mock('mclGetOutputWay', lambda *_: 1)
    p.poll(500)
    assert p.labels(3) == ['Surround', 'On'] and not fw.calls('write_int_config')


@pytest.mark.parametrize('result', ['open', 'back', 'home', 'refused', 'empty'])
def test_hold_return_closes_the_panel_and_acts_on_the_page_below(fw, st, stand_in, result):
    """Left open underneath, the panel kept the compared EQ level, so an EQ that read Off stayed turned down."""
    p = Panel(fw, EQ_3)
    home = p.window('home_page', top=False)
    if result in ('back', 'home'):
        album = p.window('album_page', top=False)
        p.wm.children[:] = [home, album, p.caller, p.dialog]
        if result == 'back':
            st('np_origin', C.c_void_p).value = album.addr
    else:
        p.caller.name = 'album_page'
        p.wm.children[:] = [home, p.caller, p.dialog]
    hold = Hold(fw, p, stand_in)
    p.click(0)
    assert p.card.state().hold == 1

    def close(wm, w, *_):
        if result == 'refused':
            return 1
        p.wm.children.remove(p.nodes[w])
        if result == 'empty':
            p.wm.children.clear()
        return 0

    fw.mock('window_manager_close_window_force', close)
    fw.mock('window_manager_get_top_window', lambda *_: p.wm.children[-1].addr if p.wm.children else 0)
    pages = hold()
    if result == 'refused':
        assert pages[-1] == 'sortselect_dialog' and p.card.state().hold == 1 and not hold.opened
        return
    p.fire(p.dialog, O['EVT_DESTROY'])  # stock removes the child, then destroys it on idle
    assert p.card.state().hold == 0
    assert pages == {'open': ['home_page', 'album_page', 'playing_page'], 'back': ['home_page', 'album_page'],
                     'home': ['home_page'], 'empty': []}[result]
    assert bool(hold.opened) == (result == 'open')
    assert bool(fw.calls('navigator_back')) == (result == 'back')
    assert bool(fw.calls('navigator_back_to_home')) == (result == 'home')
