"""Centre + Return's DSP Panel, with the real page handlers and EQ files."""
import ctypes as C

import pytest

from conftest import Config, O, key_event, pod_value, rgba
from test_card_theme import DST, INDEX, card, start, theme_file  # noqa: F401 a fixture, by name
from test_coverflow import Bitmaps, screen_pixels
from test_crossfade import Shared
from test_headset import source, speaker_on
from test_nav_display_library import Hold, stand_in  # noqa: F401 a fixture, by name
from test_nav_loop import STOP, Loop, keys, stock_bytes  # noqa: F401 fixtures, by name
from test_nav_painters import CLASSIC, MINIMAL, MODERN, Canvas, Ui, click, g, mix, playset
from test_onlinematch import Queue, records  # noqa: F401 a fixture, by name
from test_peq_page import (ACTIVE, EQ_3, EQ_OFF, EQ_PEQ, OUTPUTS, Card, ask, owner, peak, readable, saved, state,
                           unreadable)

HOLDS = [(0, b'playset/equalizer_page'), (1, b'playset/bootvol_page'), (3, b'playset/playset_page')]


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

    def label_rows(self, i):
        return [c.box[1] for c in self.buttons[i].children if c.visible and c.text]

    def paint(self):
        canvas = Canvas(self.fw)
        self.fw.fn('sound_panel_paint', None, C.c_void_p, C.c_void_p)(self.dialog.addr, canvas.addr)
        return canvas

    def faces(self, canvas):
        """Each tile's colour, on its left clear of the text, then the close disc's, clear of its cross."""
        x, y = self.view.box[:2]
        inset = [(8, 38)] * 4 + [(24, 14)]
        return [canvas.px[x + b.box[0] + dx, y + b.box[1] + dy] for b, (dx, dy) in zip(self.buttons, inset)]

    def poll(self, ms):
        self.now += ms
        self.fw.fn('sound_panel_poll', None)()


@pytest.mark.parametrize('name', ['other_dialog', 'sortselect_dialog'])
def test_an_unexpected_panel_or_one_without_a_destroy_handler_is_closed(fw, name):
    ui = Ui(fw)
    caller = ui.window('playing_page')
    closed = []
    fw.mock('navigator_to', lambda *_: ui.window(name, kind='dialog').addr)
    fw.mock('widget_on', lambda *_: 0)
    fw.mock('window_close', lambda w, *_: closed.append(w))
    fw.fn('sound_panel_open', None, C.c_void_p)(caller.addr)
    assert closed == [ui.top.addr] and ui.top is not caller
    assert not ui.top.children and not ui.top.handlers


def test_panel_keeps_the_caller_and_visits_four_buttons_clockwise(fw):
    p = Panel(fw, EQ_PEQ, STEREOWIDTH=6, WIDTHMODE=1, DSESTDSP=69, SURROUND=1)
    assert not p.dialog.child('stock').visible and p.caller.visible
    assert [p.labels(i) for i in range(4)] == [['EQ', 'On', 'Hold for presets'], ['Smart Width', 'On', 'Hold · 110%'],
                                              ['Dynamics', 'Low'], ['DSE', 'Studio']]
    x, y = p.view.box[:2]
    assert [b.box for b in p.buttons] == [(104, 12, 135, 76), (196, 96, 135, 76), (104, 180, 135, 76),
                                          (12, 96, 135, 76), (294, 1, 48, 48)]
    accent = rgba(fw.fn('flat_on', C.c_uint)())
    faces = p.faces(p.paint())
    assert faces[:4] == [accent] * 4 and faces[4] != accent
    for i in (0, 1, 2, 3, 0):  # a ring round the wheel's tile, and nothing else, moves
        canvas = p.paint()
        bx, by = p.buttons[i].box[:2]
        assert canvas.frames == [((x + bx - 4, y + by - 4, 143, 84), accent, 17), ((x + bx - 3, y + by - 3, 141, 82), accent, 16)]
        assert p.faces(canvas) == faces
        assert p.key('NEXT')
    assert p.key('PREV') and p.key('PREV')
    assert p.key('CENTER') and p.labels(3) == ['DSE', 'Spatial']
    assert p.key('CENTER') and p.labels(3) == ['DSE', 'Studio']
    assert not p.key('PLAY') and not p.key('BACK_BTN') and not p.key('FWD_BTN')
    p.pressed = 1
    assert p.key('CENTER') and p.labels(3) == ['DSE', 'Studio']
    p.pressed = 0
    p.window('equalizer_page')
    p.click(1)
    assert not p.key('NEXT') and pod_value(fw, 'POD_WIDTH_MODE') == 2


@pytest.mark.parametrize('theme', [CLASSIC, MINIMAL, MODERN])
@pytest.mark.parametrize('light', [0, 1])
def test_panel_uses_quick_settings_colours(fw, st, theme, light):
    p = Panel(fw, THEME=theme, LIGHT=light, ACCENT=4, DSESTDSP=47, SURROUND=1)
    raw = []
    canvas = Canvas(fw)
    fw.mock('canvas_stroke_rounded_rect', lambda *_: raw.append(st('raw_ink').value) or 0)
    fw.fn('sound_panel_paint', None, C.c_void_p, C.c_void_p)(p.dialog.addr, canvas.addr)
    half = fw.fn('ipod_light', C.c_int)()
    x, y = p.view.box[:2]
    paper, ink, rest = (0xffffff, 0x1c1c1e, 0xe9e9ec) if half else (0x1c1c1e, 0xffffff, 0x3a3a3c)
    on = fw.fn('flat_on', C.c_uint)()
    assert canvas.px[x + 171, y + 134] == rgba(paper)  # the middle of the panel
    assert canvas.px[x + 171, y] == rgba(mix(paper, ink, 1, 6))  # its hairline
    assert p.faces(canvas) == [rgba(c) for c in (rest, rest, on, on, rest)]
    assert raw == [1, 1] and not st('raw_ink').value  # Light Mode leaves the ring's colour alone
    assert canvas.restored()


def test_repainting_the_dsp_panel_reuses_the_blurred_page_until_close(fw):
    p = Panel(fw, THEME=MODERN, BLUR_2_=5)
    p.card.files['/proc/meminfo'] = b'MemAvailable: 64000 kB\n'
    bitmaps, canvas = Bitmaps(fw), Canvas(fw)
    fb = screen_pixels(canvas)
    paint = fw.fn('sound_panel_paint', None, C.c_void_p, C.c_void_p)
    x, y = p.view.box[:2]
    for _ in range(2):
        canvas.images.clear()
        paint(p.dialog.addr, canvas.addr)
        assert (x, y + 27, 343, 268 - 54) in canvas.images
        assert (x + 171, y + 134) not in canvas.px  # the paper did not cover the blur
    assert not any(fb) and len(bitmaps.made) == 1
    p.fire(p.dialog, O['EVT_DESTROY'])
    assert len(fw.calls('bitmap_destroy')) == 1


@pytest.mark.parametrize('missing', [1, 4], ids=['width', 'close'])
def test_an_incomplete_panel_closes_and_the_next_open_takes_keys(fw, missing):
    p = Panel(fw)
    p.fire(p.dialog, O['EVT_DESTROY'])

    def button(parent, x, y, w, h, *_):
        view = p.nodes[parent]
        return 0 if len(view.children) == missing else p.add('button', view, (x, y, w, h)).addr

    fw.mock('button_create', button)
    show = fw.fn('sound_panel_open', None, C.c_void_p)
    p.top = p.caller
    show(p.caller.addr)
    assert fw.calls('window_close')[-1][1][0] == p.top.addr and not p.key('NEXT')
    p.fire(p.top, O['EVT_DESTROY'])
    missing = -1
    p.top = p.caller
    show(p.caller.addr)
    assert p.key('NEXT') and not fw.calls('write_int_config')


def label_inks(p, i):
    return [c.props['_final'] & 0xffffff for c in p.buttons[i].children]


def test_labels_read_on_a_lit_tile_and_soften_on_one_at_rest(fw):
    p = Panel(fw, DYNAMICS=1)
    ink, rest = 0xffffff, 0x3a3a3c
    over = fw.fn('flat_over', C.c_uint, C.c_uint)(fw.fn('flat_on', C.c_uint)())
    quiet = mix(ink, rest, 1, 4)
    assert label_inks(p, 0) == [quiet, ink, quiet] and label_inks(p, 2) == [over] * 2 and over == 0x1c1c1e  # Graphite's silver is bright
    p.click(0)
    assert label_inks(p, 0) == [over] * 3


def test_auto_light_mode_inks_an_open_panels_labels_for_the_new_half(fw):
    p = Panel(fw, THEME=MINIMAL, LIGHT=2)
    for hour, ink, rest in [(12, 0x1c1c1e, 0xe9e9ec), (22, 0xffffff, 0x3a3a3c)]:
        fw.fn('light_apply', None, C.c_void_p)((C.c_int * 11)(0, 0, hour))
        assert p.faces(p.paint())[0] == rgba(rest)
        assert label_inks(p, 0) == [mix(ink, rest, 1, 4), ink, mix(ink, rest, 1, 4)]


@pytest.mark.parametrize('lines', [(), (b'controls raised',), (b'controls raised', b'material glass')], ids=['flat', 'raised', 'glass'])
def test_a_card_theme_paints_the_panel_in_its_material(fw, card, lines):  # noqa: F811
    colours = b'panel bg #101820', b'panel tile #304050', b'panel tile-on #a02040', b'panel text #f0e0d0', b'panel accent #40c0a0'
    card.files[DST] = theme_file(b'color bg #101214', b'panel modern', *colours, *lines)
    start(fw, THEME=INDEX['compact'])
    p = Panel(fw, THEME=INDEX['compact'], DYNAMICS=1)
    canvas = p.paint()
    glass = b'material glass' in lines
    faces = p.faces(canvas)
    assert (faces[0] == rgba(0x304050), faces[2] == rgba(0xa02040)) == (not glass, not glass)
    assert faces[0] != faces[2]
    assert [f[1] for f in canvas.frames] == [rgba(0x40c0a0)] * 2
    assert label_inks(p, 0) == [mix(0xf0e0d0, 0x304050, 1, 4), 0xf0e0d0, mix(0xf0e0d0, 0x304050, 1, 4)]
    p.buttons[0].props['state_for_style'] = 'pressed'
    pressed = p.faces(p.paint())
    assert pressed[1:] == faces[1:] and (glass or pressed[0] == rgba(mix(0x304050, 0, 1, 6)))
    edge = p.view.box[0] + 104, p.view.box[1] + 50  # glass gives at its edges, its centre as it was
    assert p.paint().px[edge] != canvas.px[edge]
    assert all(b.props['style:pressed:bg_color'] == 0 for b in p.buttons)  # not stock's square


def test_a_glass_tile_has_quick_settings_edges(fw, card, st):  # noqa: F811
    from test_glass import inside_bezel
    from test_nav_painters import SETS
    card.files[DST] = theme_file(b'panel modern', b'panel tile #304050', b'controls raised', b'material glass')
    start(fw, THEME=INDEX['compact'])
    st('geom').value = next(i for i, s in enumerate(SETS) if s.name == 'compact')
    p = Panel(fw, THEME=INDEX['compact'])
    canvas = p.paint()
    assert p.view.box[:3] == (16, 43, 343)
    panel = [r for r, _ in canvas.rects]
    assert (60, 43, 255, 1) in panel and (60, 302, 255, 1) in panel
    inside_bezel(panel)
    drawn, tile = canvas.px, Canvas(fw)
    box = (C.c_int * 4)(p.view.box[0] + 196, p.view.box[1] + 96, 135, 76)
    fw.fn('glass_tile', None, C.c_void_p, C.c_void_p, C.c_uint, C.c_int, C.c_int)(tile.addr, box, 0x304050, 0, 0)
    assert len(tile.px) > 134 * 75 and {at: drawn[at] for at in tile.px} == tile.px


def test_auto_compares_with_off_and_opens_the_bias_slider(fw):
    p = Panel(fw, STEREOWIDTH=4, WIDTHMODE=2)
    assert p.labels(1) == ['Smart Width', 'Auto', 'Hold · Bias 0']
    p.click(1)
    assert p.labels(1) == ['Smart Width', 'Off', 'Hold · 90%']
    p.click(1)
    assert p.labels(1) == ['Smart Width', 'Auto', 'Hold · Bias 0']
    p.touch(1)
    p.poll(O['RATE_HOLD_MS'])
    assert p.routes[-1] == b'playset/bootvol_page' and pod_value(fw, 'POD_WIDTH') == 4


@pytest.mark.parametrize('saved, spatial, studio', [({}, 130, 115), ({'STEREOWIDTH': 6}, 110, 110)])
def test_centre_starts_in_spatial_and_loads_both_presets(fw, saved, spatial, studio):
    p = Panel(fw, **saved)
    assert p.labels(3) == ['DSE', 'Off'] and p.key('PREV')
    for seq, (room, width) in enumerate([('Spatial', spatial), ('Studio', studio), ('Spatial', spatial)]):
        assert p.key('CENTER')
        dynamics = 'Off' if room == 'Studio' else 'Auto'
        assert [p.labels(i)[1] for i in (1, 2, 3)] == ['Auto', dynamics, room]
        assert pod_value(fw, 'POD_CONTRAST') == (room == 'Spatial')
        reply = ask(fw, p.card, f'{seq}\ndsp get'.encode())
        assert reply == f'{seq} ok\ndsp width={width} smart=auto dynamics={dynamics.lower()} crossfeed=off surround=on\n'.encode()


def test_dynamics_off_from_an_app_survives_panel_room_changes_and_resume(fw):
    p = Panel(fw, DYNAMICS=2)
    assert ask(fw, p.card, b'a\ndsp set surround=on dynamics=off') == (
        b'a ok\ndsp width=130 smart=auto dynamics=off crossfeed=off surround=on\n')
    for seq, room in enumerate(('Spatial', 'Studio', 'Spatial')):
        if seq:
            p.click(3)
        assert [p.labels(i)[1] for i in (1, 2, 3)] == ['Auto', 'Off', room]
        reply = ask(fw, p.card, f'{seq}\ndsp set surround=off'.encode())
        assert reply.endswith(b'dynamics=high crossfeed=off surround=off\n')
        assert p.labels(2) == ['Dynamics', 'High']
        p.click(3)
        assert p.labels(3) == ['DSE', room] and p.labels(2) == ['Dynamics', 'Off']


def test_auto_compares_at_the_room_default_until_a_percentage_is_saved(fw):
    p = Panel(fw)
    p.click(3)
    assert [p.labels(i) for i in (1, 2, 3)] == [['Smart Width', 'Auto', 'Hold · Bias 0'], ['Dynamics', 'Auto'], ['DSE', 'Spatial']]
    assert p.label_rows(1) == p.label_rows(0)
    p.click(3)
    assert p.labels(3) == ['DSE', 'Studio'] and p.labels(1) == ['Smart Width', 'Auto', 'Hold · Bias 0']
    assert p.label_rows(1) == p.label_rows(0)
    p.click(1)
    assert p.labels(1) == ['Smart Width', 'Off', 'Hold · 115%']
    assert p.label_rows(1) == p.label_rows(0)
    p.click(3)
    assert p.labels(3) == ['DSE', 'Spatial'] and p.labels(1) == ['Smart Width', 'Auto', 'Hold · Bias 0']
    p.click(1)
    assert p.labels(1) == ['Smart Width', 'Off', 'Hold · 130%']
    p.click(1)
    assert p.labels(1) == ['Smart Width', 'Auto', 'Hold · Bias 0']
    assert p.label_rows(1) == p.label_rows(0)
    p.click(3)
    assert p.labels(3) == ['DSE', 'Studio'] and p.labels(1) == ['Smart Width', 'Auto', 'Hold · Bias 0']
    # Explicitly choosing even the current percentage should pin it across rooms.
    assert ask(fw, p.card, b'a\ndsp set width=115').startswith(b'a ok\ndsp width=115 smart=auto ')
    p.click(3)
    p.click(1)
    assert p.labels(3) == ['DSE', 'Spatial'] and p.labels(1) == ['Smart Width', 'Off', 'Hold · 115%']


def test_choosing_a_manual_width_and_off_together_cancels_auto_recall(fw):
    p = Panel(fw, STEREOWIDTH=17, WIDTHMODE=2)
    assert ask(fw, p.card, b'a\ndsp set width=140 smart=off').startswith(b'a ok\ndsp width=140 smart=off ')
    p.click(1)
    assert p.labels(1) == ['Smart Width', 'On', 'Hold · 140%']


def test_panel_taps_keep_width_and_offer_the_slider_only_when_needed(fw):
    p = Panel(fw, CROSSFEED=2)
    p.click(1)
    assert p.routes[-1] == b'playset/bootvol_page' and p.labels(1) == ['Smart Width', 'On', 'Hold · 100%']
    fw.fn('width_preview', None, C.c_int)(6)
    assert fw.fn('width_save', C.c_int)()
    p.fire(p.dialog, O['EVT_WINDOW_FOREGROUND'])
    assert p.labels(1) == ['Smart Width', 'On', 'Hold · 110%']
    p.click(1)
    assert p.labels(1) == ['Smart Width', 'Off', 'Hold · 110%']
    p.click(1)
    assert len(p.routes) == 2
    for level in ('Auto', 'Low', 'High', 'Off'):
        p.click(2)
        assert p.labels(2) == ['Dynamics', level]
    p.click(3)
    assert p.labels(3) == ['DSE', 'Spatial'] and pod_value(fw, 'POD_CROSSFEED') == 2
    assert p.labels(1) == ['Smart Width', 'On', 'Hold · 110%'] and p.labels(2) == ['Dynamics', 'Auto']
    fw.mock('write_int_config', lambda *_: -1)
    p.click(2)
    assert p.labels(2) == ['Dynamics', 'Auto'] and p.text(p.dialog.children[-1]) == 'Could not save setting'


@pytest.mark.parametrize('theme', [CLASSIC, MINIMAL, MODERN])
def test_smart_width_only_shows_bias_in_auto(fw, theme):
    p = Panel(fw, THEME=theme, WIDTHMODE=2, STEREOWIDTH=6, WIDTHBIAS=20)
    assert p.labels(1)[2] == 'Hold · Bias -10'
    for seq, mode in enumerate(('on', 'off', 'auto')):
        reply = ask(fw, p.card, f'{seq}\ndsp set smart={mode}'.encode())
        assert reply.startswith(f'{seq} ok\ndsp width=110 smart={mode} '.encode())
        assert p.labels(1)[1] == mode.title()
        assert p.labels(1)[2] == ('Hold · Bias -10' if mode == 'auto' else 'Hold · 110%')
        assert p.label_rows(1) == p.label_rows(0) == [9, 27, 49]


def test_panel_follows_a_running_apps_dsp_change(fw):
    p = Panel(fw, EQ_PEQ)
    assert ask(fw, p.card, b'a\ndsp set smart=on dynamics=low surround=on width=125').startswith(b'a ok\n')
    assert [p.labels(i) for i in (1, 2, 3)] == [['Smart Width', 'On', 'Hold · 125%'], ['Dynamics', 'Low'], ['DSE', 'Spatial']]
    fw.mock('write_int_config', lambda v, s, k, *_: -int(C.string_at(k) == b'DSEFDSP'))
    assert ask(fw, p.card, b'b\ndsp set smart=off dynamics=high').startswith(b'b error ')
    assert [p.labels(i)[:2] for i in (1, 2)] == [['Smart Width', 'On'], ['Dynamics', 'Low']]  # one room write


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


@pytest.mark.parametrize('error', [5, None], ids=['EIO', 'a failed read'])
def test_an_eq_that_cant_be_read_stays_as_it_is_and_the_next_press_switches_it(fw, error):
    p = Panel(fw, EQ_3)
    before = dict(p.card.files)
    unreadable(fw, p.card, error)
    p.click(0)
    assert p.text(p.dialog.children[-1]) == 'Switch failed; EQ unchanged' and p.card.files == before
    readable(fw, p.card)
    p.click(0)
    s = p.card.state()
    assert s.mode == EQ_OFF and [b.gain for b in s.eq3.bands[:3]] == [3, -2, 0]


def test_a_press_brings_back_the_eq_an_app_turned_off(fw):
    """docs/internals.md: the switch recalls the last active mode, whoever turned it off."""
    p = Panel(fw, EQ_3)
    fw.fn('peq_stock_eq', C.c_int, C.c_int)(1)  # as boot leaves it
    for id in b'a', b'b':
        assert ask(fw, p.card, id + b'\noff').startswith(id + b' ok')
        p.poll(500)
        assert p.labels(0)[1] == 'Off'
        p.click(0)
        s = p.card.state()
        assert s.mode == EQ_3 and [b.gain for b in s.eq3.bands[:3]] == [3, -2, 0] and p.labels(0)[1] == 'On'


def test_another_output_brings_its_own_eq_to_the_switch(fw):
    """EQ per Output: USB, saved Off with a curve of its own, plays that curve at a press and not the jack's Simple."""
    p = Panel(fw, EQ_3)
    p.card.files[f'{OUTPUTS}/usb'] = saved(state(fw, EQ_OFF, peq=peak(fw, 6)))
    output = fw.fn('eq_output', None, C.c_char_p)
    output(b'3.5mm'), output(b'usb')
    p.poll(500)
    assert p.labels(0)[1] == 'Off'
    p.click(0)
    assert p.card.state().mode == EQ_PEQ and p.card.state().peq.bands[0].gain == 6
    output(b'3.5mm')
    assert p.card.state().mode == EQ_3 and p.card.state().eq3.bands[0].gain == 3


def test_first_short_press_switches_on_the_saved_advanced_curve(fw):
    p = Panel(fw)
    p.click(0)
    assert p.card.state().mode == EQ_PEQ and p.labels(0)[1] == 'On'
    assert p.routes == [b'dialog/sortselect_dialog']


def centre_hold(fw):
    return fw.fn('ringnav_keylong', C.c_int, C.c_void_p, C.c_void_p)(None, key_event(O['KEY_CENTER'], O['EVT_KEY_LONG']))


def test_dynamics_keeps_stocks_centre_hold_and_has_no_touch_hold(fw):
    p = Panel(fw)
    p.key('PREV')
    p.key('PREV')
    centre_hold(fw)
    p.touch(2)
    p.poll(O['RATE_HOLD_MS'])
    assert len(p.routes) == 1 and len(fw.calls('stock_keylong_trampoline')) == 1
    assert not fw.calls('widget_dispatch_event_to_target_recursive')


@pytest.mark.parametrize('i, page', HOLDS)
def test_hold_centre_opens_its_page_and_consumes_its_release(fw, i, page):
    p = Panel(fw)
    for _ in range(i):
        p.key('NEXT')
    assert centre_hold(fw) == 11
    assert p.routes[-1] == page and p.card.state().mode == EQ_OFF and pod_value(fw, 'POD_WIDTH_MODE') == 0
    assert not fw.calls('stock_keylong_trampoline')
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
@pytest.mark.parametrize('settings, before, first, second', [
    (dict(SURROUND=1, DSEXROOM=7), 'On', 'Off', 'On'), ({}, 'Off', 'Spatial', 'Off'),
    (dict(SURROUND=0), 'Off', 'Studio', 'Off'),
    (dict(SURROUND=2, CROSSFEED=2), 'Paused', 'Studio', 'Off'),
    (dict(SURROUND=1, MONO=1), 'Bypassed', 'Bypassed', 'Studio'),
])
def test_holding_dse_opens_its_settings_without_changing_the_effect(fw, keys, how, settings, before, first, second):
    p = Panel(fw, **settings)

    def playback(path, *_):
        p.open(path)
        page = p.window('playset_page')
        p.add('label', p.add('view', page, name='view_navbar'), name='title')
        playset(fw, p, p.add('scroll_view', page, name='scroll_view_playset'))
        return fw.fn('ringnav_audioset', C.c_int, C.c_void_p, C.c_void_p)(page.addr, None)

    fw.mock('navigator_to', playback)
    assert p.labels(3) == ['DSE', before]
    if how == 'centre':
        p.key('PREV')
    for n, label in enumerate((first, second), 1):
        writes = len(fw.calls('write_int_config'))
        if how == 'centre':
            assert centre_hold(fw) == STOP and keys(O['KEY_CENTER']) == STOP
            assert not fw.calls('stock_keylong_trampoline') and not fw.calls('stock_keyup_trampoline')
        else:
            p.touch(3)
            p.poll(O['RATE_HOLD_MS'])
            p.pressed = 0
        assert p.routes == [b'dialog/sortselect_dialog'] + [b'playset/playset_page'] * n
        assert p.text(p.top.child('view_navbar').child('title')) == 'DSE'
        assert len(fw.calls('write_int_config')) == writes
        p.poll(20000)
        assert not fw.calls('window_close')
        click(p, p.top.child('scroll_view_playset').children[0])
        p.fire(p.top, O['EVT_DESTROY'])
        p.top = p.dialog
        p.fire(p.dialog, O['EVT_WINDOW_FOREGROUND'])
        assert p.labels(3) == ['DSE', label]
        p.poll(4999)
        assert not fw.calls('window_close')
    p.poll(1)
    assert [args[0] for _, args in fw.calls('window_close')] == [p.dialog.addr]


@pytest.mark.parametrize('how', ['centre', 'touch'])
def test_refused_dse_open_leaves_the_panel_ready_for_a_press_or_another_hold(fw, keys, how):
    p = Panel(fw)
    p.key('PREV')
    for label in ('Spatial', 'Studio'):
        if how == 'centre':
            assert centre_hold(fw) == STOP and keys(O['KEY_CENTER']) == STOP
        else:
            p.touch(3)
            p.poll(O['RATE_HOLD_MS'])
            p.pressed = 0
        assert p.top == p.dialog and fw.var('settings__playset_sub', C.c_int).value == 0
        assert p.key('CENTER') and p.labels(3) == ['DSE', label]
    assert p.routes == [b'dialog/sortselect_dialog'] + [b'playset/playset_page'] * 2


@pytest.mark.parametrize('how', ['centre', 'touch'])
@pytest.mark.parametrize('mode, start, saved, labels', [
    (1, '110%', (b'STEREOWIDTH', 17), ['Smart Width', 'On', 'Hold · 115%']),
    (2, '0', (b'DSEFBIAS', 1), ['Smart Width', 'Auto', 'Hold · Bias +1']),
])
def test_holding_smart_width_sets_the_width_and_the_panel_shows_it_on_return(fw, how, mode, start, saved, labels):
    from test_misc import xf
    p = Panel(fw, STEREOWIDTH=6, WIDTHMODE=mode, SURROUND=1, DSEXROOM=3)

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
    assert page.name == 'bootvol_page' and xf(fw).page == page.addr and p.text(page.child('label_vol')) == start
    assert fw.fn('xfade_key', C.c_int, C.c_void_p, C.c_uint)(page.addr, O['KEY_NEXT'])
    p.card.files['/mnt/data/config.ini'] = b''
    p.fire(page, O['EVT_DESTROY'])
    assert [(C.string_at(a[2]), a[0]) for _, a in fw.calls('write_int_config')] == [saved]
    p.top = p.dialog
    p.fire(p.dialog, O['EVT_WINDOW_FOREGROUND'])
    assert p.labels(1) == labels and len(p.dialog.children) == 3  # no notice


def test_holding_smart_width_says_so_when_a_slider_is_already_open(fw):
    from test_misc import xf
    p = Panel(fw, STEREOWIDTH=6)
    xf(fw).page = p.caller.addr
    p.key('NEXT')
    assert centre_hold(fw) == 11
    assert p.routes == [b'dialog/sortselect_dialog'] and p.labels(1) == ['Smart Width', 'Off', 'Hold · 110%']
    assert p.text(p.dialog.children[-1]) == 'Close the open slider first'


@pytest.mark.parametrize('i', [0, 1, 3])
@pytest.mark.parametrize('cancel', ['drag', 'EVT_POINTER_UP_BEFORE', 'EVT_POINTER_ABORT'])
def test_cancelling_a_touch_stops_the_hold(fw, st, i, cancel):
    p = Panel(fw)
    p.touch(i)
    p.poll(O['RATE_HOLD_MS'] - 1)
    if cancel == 'drag':
        st('touch_x').value = 11
    else:
        p.fire(p.buttons[i], O[cancel], key_event(0, O[cancel]))
    p.poll(1)
    st('touch_x').value = 0
    p.poll(500)
    assert p.routes == [b'dialog/sortselect_dialog'] and p.card.state().mode == EQ_OFF
    assert not fw.calls('write_int_config')


@pytest.mark.parametrize('dx, dy', [(-10, 10), (10, -10), (-11, 0), (0, -11), (0, 11)])
def test_dse_hold_allows_ten_pixels_each_way_from_the_press(fw, st, dx, dy):
    p = Panel(fw)
    st('touch_x').value, st('touch_y').value = 90, 160
    p.touch(3)
    st('touch_x').value, st('touch_y').value = 90 + dx, 160 + dy
    p.poll(O['RATE_HOLD_MS'] - 1)
    assert len(p.routes) == 1
    # Moving back in bounds cannot revive a cancelled hold.
    st('touch_x').value, st('touch_y').value = 90, 160
    p.poll(1)
    opens = max(abs(dx), abs(dy)) <= 10
    assert p.routes[1:] == ([b'playset/playset_page'] if opens else [])
    assert len(fw.calls('widget_dispatch_event_to_target_recursive')) == int(opens)
    assert not fw.calls('write_int_config')


@pytest.mark.parametrize('gate', ['animation', 'dark', 'screen off', 'locked'])
@pytest.mark.parametrize('start', [True, False])
def test_a_hold_cannot_open_dse_while_input_is_unavailable(fw, st, gate, start):
    p = Panel(fw)
    p.key('PREV')
    if not start:
        p.touch(3)
    fw.mock('window_manager_is_animating', lambda *_: int(gate == 'animation'))
    st('dark').value = int(gate == 'dark')
    g(fw, 'g_backlight_status', int(gate != 'screen off'))
    g(fw, 'g_lockscreen_pageflag', int(gate == 'locked'))
    centre_hold(fw)
    assert len(fw.calls('stock_keylong_trampoline')) == 1
    if start:
        p.touch(3)
    else:
        p.poll(O['RATE_HOLD_MS'])
    gate = ''
    st('dark').value = 0
    g(fw, 'g_backlight_status', 1)
    g(fw, 'g_lockscreen_pageflag', 0)
    p.poll(O['RATE_HOLD_MS'])
    assert len(p.routes) == 1 and not fw.calls('write_int_config')


def test_covering_the_panel_cancels_an_unfinished_dse_hold(fw):
    p = Panel(fw)
    p.key('PREV')
    p.touch(3)
    centre_hold(fw)  # the finger already has the panel
    p.window('volume_dialog')
    p.poll(1000)
    p.top = p.dialog
    p.fire(p.dialog, O['EVT_WINDOW_FOREGROUND'])
    p.poll(1000)
    assert len(p.routes) == 1 and not fw.calls('write_int_config')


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


def test_panel_idle_close_waits_for_recent_input_and_for_the_animation_to_finish(fw, st):
    p = Panel(fw)
    p.poll(4999)
    st('last_input', C.c_uint).value = p.now
    p.poll(4999)
    assert not fw.calls('window_close')
    fw.mock('window_manager_is_animating', lambda *_: 1)
    p.poll(1)
    assert p.key('NEXT') and p.key('CENTER')
    assert p.card.state().mode == EQ_OFF
    assert not fw.calls('window_close') and not fw.calls('write_int_config')
    fw.mock('window_manager_is_animating', lambda *_: 0)
    p.poll(1)
    assert [a[0] for _, a in fw.calls('window_close')] == [p.dialog.addr]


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


@pytest.mark.parametrize('fault', ['write', 'read'])
@pytest.mark.parametrize('retry', ['close', 'output'])
def test_failed_comparison_release_retries_before_changing_output(fw, retry, fault):
    def fail(on):
        if fault == 'write':
            p.card.fail_writes = on
        else:
            unreadable(fw, p.card, 5) if on else readable(fw, p.card)
    p = Panel(fw, EQ_3)
    output = fw.fn('eq_output', None, C.c_char_p)
    output(b'3.5mm')
    p.click(0)
    fail(True)
    told = []
    fw.mock('stock_eq_trampoline', lambda *_: told.append(p.card.state().hold))
    p.fire(p.dialog, O['EVT_DESTROY'])
    assert p.card.state().hold and not told
    assert p.text(p.caller.children[-1]) == 'EQ off. Level may still be reduced'
    if retry == 'output':
        output(b'usb')
        assert owner(p.card) == '3.5mm' and not told
        fail(False)
        output(b'usb')
        assert owner(p.card) == 'usb'
    else:
        fail(False)
        p.top = p.caller
        fw.fn('centre_return_open', None, C.c_void_p, C.c_int)(p.caller.addr, 22)
        p.fire(p.top, O['EVT_DESTROY'])
    assert p.card.state().mode == EQ_OFF and not p.card.state().hold
    assert told and told[0] == 0


def chord(p):
    """Centre + Return through the window manager's input hook, 1.5 s after anything before it."""
    send = p.fw.fn('ringnav_input', C.c_int, C.c_void_p, C.c_void_p)
    for key, kind, after in (('CENTER', 'DOWN', 1500), ('RETURN', 'DOWN', 40), ('CENTER', 'UP', 100), ('RETURN', 'UP', 20)):
        p.now += after
        send(p.wm.addr, key_event(O['KEY_' + key], O['EVT_KEY_' + kind]))


@pytest.mark.parametrize('over', [None, 'equalizer_page', 'bootvol_page', 'playset_page'], ids=['the panel', 'presets', 'width', 'DSE'])
def test_the_gesture_closes_the_panel_and_leaves_a_page_opened_from_it(fw, stock_bytes, over):
    for at in 'KEY_LOCKOUT', 'BOOT_KEY_GUARD', 'RETURN_RELEASE_LATCH':
        stock_bytes(O[at], 1)
    fw.mock('stock_input_trampoline', lambda *_: 0)
    p = Panel(fw)
    p.fire(p.dialog, O['EVT_KEY_UP'], key_event(O['KEY_PLAY'], O['EVT_KEY_UP']))  # a track key's release isn't Return's
    assert not fw.calls('window_close')
    if over:
        p.window(over)
    chord(p)
    assert [a[0] for _, a in fw.calls('window_close')] == ([] if over else [p.dialog.addr])
    assert p.routes == [b'dialog/sortselect_dialog']


def test_the_ui_loop_closes_an_idle_panel(fw, stock_bytes):
    loop = Loop(fw, stock_bytes)
    p = Panel(fw, EQ_3)
    p.click(0)
    p.now += 4999
    loop.run(None)
    assert not fw.calls('window_close')
    p.now += 1
    loop.run(None)
    assert [a[0] for _, a in fw.calls('window_close')] == [p.dialog.addr]


def test_the_key_and_paint_hooks_reach_the_panel(fw, keys):
    p = Panel(fw)
    for _ in range(2):
        assert keys(O['KEY_NEXT']) == STOP
    assert keys(O['KEY_CENTER']) == STOP and p.labels(2) == ['Dynamics', 'Auto']
    fw.mock('stock_paint_bg_trampoline', lambda *_: 0)
    canvas = Canvas(fw)
    fw.fn('ringnav_paint_bg', C.c_int, C.c_void_p, C.c_void_p)(p.dialog.addr, canvas.addr)
    drawn = p.paint().px
    assert drawn and canvas.px == drawn


def test_dse_can_start_from_the_panel_while_mono_is_on(fw):
    p = Panel(fw, MONO=3, NIGHTLISTEN=2)
    p.click(3)
    assert p.labels(3) == ['DSE', 'Spatial']
    assert not fw.fn('opt_on', C.c_int, C.c_int)(0) and not pod_value(fw, 'POD_NIGHT_LISTENING')


def test_bypassed_channels_explain_why_without_overwriting_the_preset(fw):
    p = Panel(fw, MONO=1, DYNAMICS=1)
    assert p.labels(0)[1] == 'Off' and p.labels(2) == ['Dynamics', 'Bypassed']
    assert label_inks(p, 2) == [mix(0xffffff, 0x3a3a3c, 1, 4)] * 2  # at rest, and quiet
    p.click(2)
    assert p.text(p.dialog.children[-1]) == 'Turn off Mono Audio'
    assert pod_value(fw, 'POD_DYNAMICS') == 1


@pytest.mark.parametrize('playing, why', [('dsd', 'DSD bypasses sound effects'), ('app', 'Play music on the Q2'),
                                         ('phone', 'Play music on the Q2'), ('speaker', 'Play music on the Q2'),
                                         ('flac', None)])
def test_dsd_and_another_players_sound_bypass_every_control(fw, mcl, records, library, playing, why):
    """Before Mono Audio's own reason, and with nothing saved by a tap."""
    fw.mock('mclGetPlayStatus', lambda *_: 2)
    fw.mock('mclGetOutputWay', lambda *_: 1)
    Queue(fw, mcl, [records.song(b'/mnt/mmc/a.dsf' if playing == 'dsd' else b'/mnt/mmc/a.flac')])
    if playing == 'app':
        source(fw)
    fw.var('bt__recv_pageflag', C.c_ubyte).value = 2 if playing == 'phone' else 0
    speaker_on(fw, library).value = playing == 'speaker'
    p = Panel(fw, EQ_PEQ, STEREOWIDTH=6, WIDTHMODE=1, DYNAMICS=1, SURROUND=1, MONO=int(why is not None))
    assert [p.labels(i)[1] for i in range(4)] == (['Bypassed'] * 4 if why else ['On', 'On', 'Low', 'Studio'])
    if why:
        files = dict(p.card.files)
        for i in range(4):
            p.click(i)
            assert p.text(p.dialog.children[-1]) == why
        assert not fw.calls('write_int_config') and p.card.files == files


@pytest.mark.parametrize('how', ['centre', 'tap'])
@pytest.mark.parametrize('crossfeed, mode', [(2, 0), (2, 2), (0, 0)])
def test_surround_tile_cycles_both_rooms_and_only_announces_crossfeed_changes(fw, crossfeed, mode, how):
    p = Panel(fw, CROSSFEED=crossfeed, SURROUND=mode, DSEXROOM=3, STEREOWIDTH=6, DYNAMICS=2)
    assert p.labels(3) == ['DSE', 'Paused' if mode else 'Off']
    if how == 'centre':
        p.key('PREV')
    for i, name in enumerate(('Spatial', 'Studio', 'Spatial', 'Studio')):
        timers = len(fw.calls('timer_add'))
        if how == 'centre':
            assert p.key('CENTER')
        else:
            p.touch(3)
            p.poll(100)
            p.fire(p.buttons[3], O['EVT_POINTER_UP_BEFORE'], key_event(0, O['EVT_POINTER_UP_BEFORE']))
            p.pressed = 0
            p.click(3)
        assert p.routes == [b'dialog/sortselect_dialog']
        assert p.labels(3) == ['DSE', name] and pod_value(fw, 'POD_CROSSFEED') == crossfeed
        if i == 0 and crossfeed:
            assert p.text(p.dialog.children[-1]) == 'Crossfeed: Paused'
        else:
            assert len(fw.calls('timer_add')) == timers
        if i == 0:  # Resuming keeps the saved controls.
            assert p.labels(1)[1:] == ['On', 'Hold · 110%'] and p.labels(2)[1] == 'Low'
        else:
            assert p.labels(1)[1:] == ['Auto', 'Hold · Bias 0'] and p.labels(2)[1] == ('Off' if name == 'Studio' else 'Auto')
            assert pod_value(fw, 'POD_CONTRAST') == (name == 'Spatial')
        assert pod_value(fw, 'POD_WIDTH') == 6
        assert pod_value(fw, 'POD_ROOM') == (3 if name == 'Spatial' else 4)
        assert pod_value(fw, 'POD_SURROUND') == 1


@pytest.mark.parametrize('mode, key, label', [(0, b'SURROUND', 'Off'), (1, b'DSEXROOM', 'Spatial')])
def test_surround_tile_keeps_power_and_room_on_a_failed_write(fw, mode, key, label):
    p = Panel(fw, DSEXROOM=3, SURROUND=mode)
    fw.mock('write_int_config', lambda v, s, k, *_: -int(C.string_at(k) == key))
    p.click(3)
    assert p.labels(3) == ['DSE', label] and pod_value(fw, 'POD_ROOM') == 3
    assert p.text(p.dialog.children[-1]) == 'Could not save setting'


@pytest.mark.parametrize('status, room, label', [(2, 4, 'Studio'), (3, 7, 'On')])
def test_panel_tracks_room_availability_without_changing_the_preset(fw, status, room, label):
    fw.mock('mclGetPlayStatus', lambda *_: status)
    fw.mock('mclGetOutputWay', lambda *_: 1)
    p = Panel(fw, SURROUND=1, DSEXROOM=room, DYNAMICS=1)
    shared = Shared(fw)
    fw.fn('crossfeed_sync', None)()
    feed = shared.files['/tmp/q2crossfeed']
    setting = feed.value
    feed.unavailable = 1
    p.poll(500)
    assert p.labels(3) == ['DSE', 'Bypassed'] and p.labels(2) == ['Dynamics', 'Low']
    feed.unavailable = 0
    p.poll(499)
    assert p.labels(3) == ['DSE', 'Bypassed']
    p.poll(1)
    assert p.labels(3) == ['DSE', label] and feed.value == setting
    assert not fw.calls('write_int_config')


@pytest.mark.parametrize('mode, label', [(0, 'Off'), (2, 'Paused')])
def test_panel_resumes_presets_off_before_comparing_rooms(fw, mode, label):
    p = Panel(fw, SURROUND=mode, CROSSFEED=1, DSEXROOM=7, DSEDIRECT=93, DSECONTRAST=2)
    assert p.labels(3) == ['DSE', label]
    p.click(3)
    assert p.labels(3) == ['DSE', 'On'] and pod_value(fw, 'POD_ROOM') == 5
    assert p.labels(1) == ['Smart Width', 'Off', 'Hold · 140%'] and p.labels(2) == ['Dynamics', 'High']
    assert pod_value(fw, 'POD_CONTRAST') == 2 and pod_value(fw, 'POD_SURROUND') == 1
    assert p.faces(p.paint())[3] == rgba(fw.fn('flat_on', C.c_uint)())
    p.click(3)
    assert [p.labels(i)[1] for i in (1, 2, 3)] == ['Auto', 'Off', 'Studio']
    assert pod_value(fw, 'POD_WIDTH') == 9 and not pod_value(fw, 'POD_CONTRAST')


def test_panel_tracks_the_output_and_resumes_surround_without_a_write(fw):
    fw.mock('mclGetPlayStatus', lambda *_: 2)
    fw.mock('mclGetOutputWay', lambda *_: 2)
    p = Panel(fw, SURROUND=1, DYNAMICS=1)
    assert p.labels(3) == ['DSE', 'Bypassed'] and p.labels(2) == ['Dynamics', 'Low']
    p.click(3)
    assert p.text(p.dialog.children[-1]) == 'Connect headphones'
    fw.mock('mclGetOutputWay', lambda *_: 1)
    p.poll(500)
    assert p.labels(3) == ['DSE', 'Studio'] and not fw.calls('write_int_config')


@pytest.mark.parametrize('result', ['playing', 'home', 'refused', 'unloaded'])
def test_hold_return_from_dse_settings_can_cross_the_panel_to_now_playing(fw, st, stand_in, result):
    p = Panel(fw, EQ_3, HOLDRETURN=int(result == 'home'))
    p.click(0)
    assert p.card.state().hold == 1
    p.key('PREV')
    assert centre_hold(fw) == STOP and p.routes[-1] == b'playset/playset_page'
    page = p.window('playset_page')
    home = p.window('home_page', top=False)
    p.wm.children[:] = [home, p.caller, p.dialog, page]
    hold = Hold(fw, p, stand_in, hold_home=b'1' if result == 'home' else b'0', loaded=result != 'unloaded')

    def close(wm, w, *_):
        assert w == p.dialog.addr
        if result == 'refused':
            return 1
        p.wm.children.remove(p.dialog)
        return 0

    def switch(name, ctx, *_):
        # Stock refuses to bring an existing playing_page past an open dialog.
        if p.dialog in p.wm.children:
            return 2
        p.wm.children.remove(p.caller)
        p.wm.children.append(p.caller)
        return 0

    fw.mock('window_manager_close_window_force', close)
    fw.mock('navigator_switch_to_with_context', switch)
    pages = hold()
    assert hold.latch() == 1
    assert len(fw.calls('window_manager_close_window_force')) == int(result != 'unloaded')
    if result in ('refused', 'unloaded'):
        assert pages == ['home_page', 'playing_page', 'sortselect_dialog', 'playset_page']
        assert not fw.calls('navigator_switch_to_with_context') and p.card.state().hold == 1
        return
    p.fire(p.dialog, O['EVT_DESTROY'])
    assert p.card.state().hold == 0
    if result == 'home':
        assert pages == ['home_page']
    else:
        assert pages == ['home_page', 'playset_page', 'playing_page']
        assert st('np_origin', C.c_void_p).value == page.addr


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
    assert len(fw.calls('window_manager_close_window_force')) == 1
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
