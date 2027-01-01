import ctypes as C
import itertools
from types import SimpleNamespace

import pytest

from conftest import O, Card, Config, Dirent, channels_low_first as rgb, rgba

NEXT, RETURN = 173, 170
MINIMAL, CLASSIC, MODERN = b'0', b'1', b'2'
PAGE = 0x7000


def api(fw):
    ptr, i = C.c_void_p, C.c_int
    fns = {'games_open': (i, ptr, ptr), 'games__closed': (i, ptr, ptr), 'games__leave': (i, ptr)}
    return SimpleNamespace(**{k.replace('games__', ''): fw.fn(k, v[0], *v[1:]) for k, v in fns.items()})


class Page:
    """The Games chooser open on stubs: a timer list and the card."""
    def __init__(self, fw, files=None):
        self.fw, self.g, self.card = fw, api(fw), Card(fw, files, access=False)
        self.timers = []
        fw.mock('window_create', lambda *_: PAGE)
        fw.mock('widget_get_prop_int', lambda w, k, d, *_: 290 if C.string_at(k) == b'h' else d)
        fw.mock('timer_add', self.timer)
        self.view = C.create_string_buffer(0x400)
        fw.mock('scroll_view_create', lambda *_: C.addressof(self.view))
        widgets = itertools.count(0x7300)  # the chooser's list, then each row's
        fw.mock('widget_factory_create_widget', lambda *_: next(widgets))
        fw.mock('list_item_create', lambda *_: 0x7100)
        fw.mock('widget_get_child', lambda *_: 0x7200)
        self.g.games_open(None, None)

    def timer(self, fn, ctx, ms, *_):
        self.timers.append((fn, ms))
        return len(self.timers)

    def close(self):
        self.g.closed(None, None)


def test_a_second_open_opens_no_page_a_failed_page_leaves_it_closed_and_closing_reopens(fw):
    g = api(fw)
    opened = fw.var('games__g', C.c_uint * 2)  # the timer, then whether the page is open
    p = Page(fw)
    assert opened[1] == 1
    pages = len(fw.calls('window_create'))
    g.games_open(None, None)
    assert len(fw.calls('window_create')) == pages
    p.close()
    assert opened[1] == 0
    fw.mock('window_create', lambda *_: 0)
    g.games_open(None, None)
    assert opened[1] == 0
    fw.mock('window_create', lambda *_: PAGE)
    g.games_open(None, None)
    assert opened[1] == 1


def test_leaving_the_chooser_goes_back_to_the_library(fw):
    p = Page(fw)
    p.g.leave(None)
    assert fw.calls('navigator_back')


EVT_CLICK, EVT_KEY_UP, EVENT_KEY, RET_STOP = O['EVT_CLICK'], O['EVT_KEY_UP'], O['EVENT_KEY'], 11  # return_key's


def run(fn):
    """A timer's function, run as the next loop pass would."""
    return C.CFUNCTYPE(C.c_int, C.c_void_p)(fn)(None)


def handlers(fw, event, widget=None):
    """The (function, context) pairs widget_on gave event, in order (on widget, if given)."""
    return [(a[2], a[3]) for _, a in fw.calls('widget_on') if a[1] == event and widget in (None, a[0])]


def press(handler, event=None):
    fn, ctx = handler
    return C.CFUNCTYPE(C.c_int, C.c_void_p, C.c_void_p)(fn)(ctx, event)


def card_apps(fw, apps):
    """The card's folders, one .<id> a card app with its q2app as given ({id: text}), and a music folder: the
    files for Card."""
    listing = [Dirent(d_name=b'.' + k.encode()) for k in apps] + [Dirent(d_name=b'Music')]
    at = [0]

    def readdir(d, *_):
        at[0] += 1
        return C.addressof(listing[at[0] - 1]) if at[0] <= len(listing) else 0
    fw.mock('fw_opendir', lambda path, *_: 0x6000 if C.string_at(path) == b'/mnt/mmc' else 0)
    fw.mock('fw_readdir', readdir)
    return {f'/mnt/mmc/.{k}/q2app': v for k, v in apps.items()}


def heard(fw):
    toasts = []
    fw.mock('navigator_to_with_context', lambda page, info, *_: toasts.append(C.string_at(info + 8)))  # toast's dialog
    return toasts


# The paint helpers the App Store's tests (test_netupdate.py) read as well.
CANVAS_LCD, LCD_FILL = O['CANVAS_LCD'], O['LCD_FILL_COLOR']


def dark(color):
    return max(rgb(color)) < 0x40


def light(color):
    return min(rgb(color)) > 0xc0


def grey(color):
    return len(set(rgb(color))) == 1


def ink(fw, color):
    return fw.fn('ui_ink', C.c_uint, C.c_uint)(color)


def tone(fw, k=2):
    """accent_tone(k) as it reaches stock, through Light Mode's ink."""
    return ink(fw, rgba(fw.fn('accent_tone', C.c_uint, C.c_int)(k)))


class Op(SimpleNamespace):
    """One call: kind 'fill' (a rectangle), 'round' (a rounded box), 'frame' (a rounded outline's stroke), 'text',
    'arc' (a vgcanvas stroke), 'dot' (a vgcanvas fill) or 'cap' (the line cap set), its colour and rect."""


class Canvas:
    """A canvas and its LCD (whose fill colour stock's setter writes). rounds=False: it declines to round,
    as stock does without a vgcanvas; vg=0: no vgcanvas at all."""
    def __init__(self, fw, vg=0x7a00, rounds=True, fill=0xff123456):
        self.raw, self.lcd = C.create_string_buffer(0x100), C.create_string_buffer(0x200)
        C.c_void_p.from_buffer(self.raw, CANVAS_LCD).value = C.addressof(self.lcd)
        self.p, self.ops, self.fill, self.ink, self.px, self.stroke, self.paint = C.addressof(self.raw), [], fill, 0, 0, 0, 0
        declined = 0 if rounds else 1

        def rect(p):
            return tuple((C.c_int * 4).from_address(p))

        def word(p):
            return C.c_uint.from_address(p).value

        def add(kind, color, box=None, **kw):
            self.ops.append(Op(kind=kind, color=color & 0xffffffff, rect=box, **kw))
        fw.mock('canvas_set_fill_color', lambda c, v, *_: setattr(self, 'fill', v & 0xffffffff))
        fw.mock('canvas_fill_rect', lambda c, *box: add('fill', self.fill, tuple(C.c_int(v).value for v in box[:4])))
        fw.mock('canvas_fill_rounded_rect', lambda c, box, g, v, *_: add('round', word(v), rect(box)) or declined)
        fw.mock('canvas_stroke_rounded_rect', lambda c, box, g, v, *_: add('frame', word(v), rect(box)) or declined)
        fw.mock('canvas_set_font', lambda c, face, px, *_: setattr(self, 'px', px))
        fw.mock('canvas_measure_text', lambda c, s, n, *_: 8.0 * n)
        fw.mock('canvas_set_text_color', lambda c, v, *_: setattr(self, 'ink', v))
        fw.mock('canvas_draw_text_in_rect', lambda c, s, n, box, *_: add(
            'text', self.ink, rect(box), text=''.join(map(chr, (C.c_uint * n).from_address(s))), px=self.px))
        fw.mock('canvas_get_vgcanvas', lambda *_: vg)
        fw.mock('vgcanvas_set_stroke_color', lambda g, v, *_: setattr(self, 'stroke', v))
        fw.mock('vgcanvas_stroke', lambda *_: add('arc', self.stroke))
        fw.mock('vgcanvas_set_fill_color', lambda g, v, *_: setattr(self, 'paint', v))
        fw.mock('vgcanvas_fill', lambda *_: add('dot', self.paint))
        fw.mock('vgcanvas_set_line_cap', lambda g, s, *_: add('cap', 0, text=C.string_at(s).decode()))

    @property
    def fill(self):
        return C.c_uint.from_buffer(self.lcd, LCD_FILL).value

    @fill.setter
    def fill(self, value):
        C.c_uint.from_buffer(self.lcd, LCD_FILL).value = value


def words(ops):
    """The texts as (text, colour, rect), a run of letters drawn one by one (a theme's spaced capitals) as its word."""
    out = []
    for o in ops:
        if o.kind != 'text':
            continue
        last = out[-1] if out else None
        if last and len(o.text) == 1 and (last[1], last[2][1], last[2][3]) == (o.color, o.rect[1], o.rect[3]) and \
                o.rect[0] == last[2][0] + last[2][2]:
            out[-1] = (last[0] + o.text, o.color, (*last[2][:2], last[2][2] + o.rect[2], last[2][3]))
        else:
            out.append((o.text, o.color, o.rect))
    return out


def test_the_chooser_lists_the_card_s_games_by_name_and_each_row_starts_its_own(fw):
    files = card_apps(fw, {'zork': b'name=Zork\ngame=1\n', 'tunes': b'name=Tunes\n', 'blocks': b'name=Blocks\ngame=1\n'})
    texts = []
    fw.mock('widget_set_text_utf8', lambda w, s, *_: texts.append(C.string_at(s).decode()))
    Page(fw, files)
    assert texts[-2:] == ['Blocks', 'Zork']  # Tunes isn't a game
    rows = handlers(fw, EVT_CLICK)
    assert len(rows) == 2
    fw.mock('fw_fork', lambda *_: 4242)
    toasts, tried = heard(fw), []
    fw.mock('fw_access', lambda path, *_: tried.append(C.string_at(path)) or len(tried) == 1)  # Blocks' isn't there
    press(rows[0])  # Blocks, the card's first by name
    assert tried == [b'/mnt/mmc/.blocks/q2-blocks'] and not fw.fn('addon_game_front', C.c_int)() and len(toasts) == 1
    press(rows[1])  # Zork, its second, over the whole screen
    assert fw.fn('addon_game_front', C.c_int)() == 1 and tried[-1] == b'/mnt/mmc/.zork/q2-zork'


def test_with_no_card_game_the_chooser_says_no_games(fw):
    texts = []
    fw.mock('widget_set_text_utf8', lambda w, s, *_: texts.append(C.string_at(s).decode()))
    Page(fw)
    assert 'No games' in texts and handlers(fw, EVT_CLICK) == []


def test_return_in_the_chooser_goes_back_to_the_library_from_the_next_pass(fw):
    p = Page(fw)
    keyup, = handlers(fw, EVT_KEY_UP, PAGE)
    event = C.create_string_buffer(0x40)
    C.c_int.from_buffer(event, EVENT_KEY).value = NEXT
    assert press(keyup, event) == 0 and not p.timers  # any other key is stock's
    C.c_int.from_buffer(event, EVENT_KEY).value = RETURN
    assert press(keyup, event) == RET_STOP and not fw.calls('navigator_back')
    run(p.timers[-1][0])
    assert fw.calls('navigator_back')


# What popup_env writes for each theme and Light Mode (accent 0, or Cobalt under Modern). popup_env's code is
# unchanged since, so a change here is a change to every card game's menus.
POPUP = {
    (MINIMAL, b'0', b'0'): 'minimal 000000 4a4a4a ffffff 8c8c8c ffffff ffffff',
    (CLASSIC, b'0', b'0'): 'classic 000000 333333 ffffff ffffff 0081de ffffff 1c1c1c 1c1c1c 1c1c1c 1c1c1c 1c1c1c 1c1c1c 1c1c1c 1c1c1c 1c1c1c 1c1c1c 1c1c1c 1c1c1c 1c1c1c 1c1c1c 1c1c1c 1c1c1c 1c1c1c 1c1c1c 1c1c1c 1c1c1c 1c1c1c 1c1c1c 1c1c1c 1c1c1c 1c1c1c 1c1c1c 1c1c1c 1c1c1c 1c1c1c 1c1c1c 1c1c1c 1c1c1c 08a6e7 06a3e5 04a1e3 039fe1 019ce0 009ade 0098de 0095de 0093de 0090de 008ede 008bde 0089de 0087de 0085de 0083de 0081de 007fde 007cdd 007adc 0078db 0075da 0073d9 0070d7 006ed6 006cd6 006bd6 0069d6 0068d6 0067d6 0066d6 004184',
    (MODERN, b'4', b'0'): 'modern 1c1c1c 3a3a3a ffffff aaaaaa 2a6ad8 ffffff',
    (MINIMAL, b'0', b'1'): 'minimal f4f4f4 b4b4b4 161616 7b7b7b 161616 161616',
    (CLASSIC, b'0', b'1'): 'classic ffffff 5a595a 000000 000000 0081de ffffff ffffff fcfcfc f9f9f9 f6f6f6 f3f3f3 f0f0f0 ededed eaeaea e7e7e7 e4e3e4 e1e0e1 deddde dbd9db d8d6d8 d5d3d5 d2cfd2 cfcccf cbc8cb c7c4c7 c3c0c3 bfbcbf bbb8bb b7b4b7 b3b0b3 afacaf aba9ab a9a7a9 a6a5a6 a3a3a3 a1a1a1 9e9f9e 9c9e9c 94c7de 06a3e5 04a1e3 039fe1 019ce0 009ade 0098de 0095de 0093de 0090de 008ede 008bde 0089de 0087de 0085de 0083de 0081de 007fde 007cdd 007adc 0078db 0075da 0073d9 0070d7 006ed6 006cd6 006bd6 0069d6 0068d6 0067d6 0066d6 004184',
    (MODERN, b'4', b'1'): 'modern dcdcdc c2c2c2 161616 606060 2a6ad8 f4f4f4',
}


@pytest.mark.parametrize('light_mode', (b'0', b'1'))
@pytest.mark.parametrize('theme, accent', ((MINIMAL, b'0'), (MODERN, b'4'), (CLASSIC, b'0')))
def test_a_card_game_s_q2_popup_is_unchanged(fw, theme, accent, light_mode):
    Config(fw, THEME=theme, ACCENT=accent, LIGHT=light_mode)
    out = C.create_string_buffer(512)
    fw.fn('popup_env', None, C.c_char_p, C.c_uint)(out, 512)
    assert out.value.decode() == POPUP[theme, accent, light_mode]


def test_a_grey_custom_accent_gives_the_chosen_row_its_own_readable_pair_in_light_mode(fw):
    # The pick and its text are final colours, as the lists draw them; a flip would give 4d4d4d, which hides its text.
    Config(fw, THEME=MODERN, ACCENT=O['CUSTOM_ACCENT'], LIGHT=b'1', ACCENT_R=192, ACCENT_G=192, ACCENT_B=192)
    out = C.create_string_buffer(512)
    fw.fn('popup_env', None, C.c_char_p, C.c_uint)(out, 512)
    assert out.value.decode().split()[-2:] == ['c0c0c0', '171717']


@pytest.mark.parametrize('light_mode, edge', ((b'0', 'c0c0c0'), (b'1', '171717')))
def test_a_custom_accent_flattens_classic_s_popup_band_and_edges_it_only_against_a_close_page(fw, light_mode, edge):
    Config(fw, THEME=CLASSIC, LIGHT=light_mode, CLASSIC_LIGHT_ACCENT=O['CUSTOM_ACCENT'],
           CLASSIC_LIGHT_ACCENT_R=192, CLASSIC_LIGHT_ACCENT_G=192, CLASSIC_LIGHT_ACCENT_B=192)
    out = C.create_string_buffer(512)
    fw.fn('popup_env', None, C.c_char_p, C.c_uint)(out, 512)
    words, built_in = out.value.decode().split(), POPUP[CLASSIC, b'0', light_mode].split()
    assert words[:5] == built_in[:5] and words[7:39] == built_in[7:39]  # the page and title strip stay
    assert words[5:7] == ['c0c0c0', '171717']
    assert words[39:] == ['c0c0c0'] * 31 + [edge]
