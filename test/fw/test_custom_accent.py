"""Appearance's Custom swatch, editor, saved input and the colours drawn from it."""
import ctypes as C
import colorsys
import struct

import pytest

import host
from conftest import Config, Files, O, rgba
from test_card_theme import scheme
from test_card_theme_colors import ratio
from test_nav_display_library import (COMPACT, PICK, Prompts, ThemeCard, Ui, appearance, button_of, free, pick, picks, preset, readings,
                                      remember_looks, theme_of, theme_picker, theme_txt, writes)
from test_nav_display_library import tap as tap_row
from test_nav_paint import Canvas, bitmaps, image_add, px, strings  # noqa: F401
from test_nav_painters import Page, Scheme, layout, text_ink  # noqa: F401 (fixture)

INI = '/mnt/data/config.ini'
CUSTOM = O['CUSTOM_ACCENT']
SLOTS = ['MINIMAL_ACCENT', 'CLASSIC_LIGHT_ACCENT', 'ACCENT', 'CLASSIC_LIGHT_ACCENT']
OLD = {6: 0x903868, 8: 0x647f34, 10: 0xffbbdd, 11: 0xc3281c}


def saved(key, rgb):
    return {key: CUSTOM, **{key + '_' + c: rgb >> shift & 255 for c, shift in zip('RGB', (16, 8, 0))}}


def config(values):
    return b'[PLAYSET]\nVOLUME=23\n[SYSSET]\n[IPOD]\n' + ''.join(f'{k}={v}\n' for k, v in values.items()).encode()


def editor(fw, **values):
    fw.var('g_backlight_status', C.c_ubyte).value = 1
    fw.mock('stock_systemset_trampoline', lambda *_: 0)
    ui = Ui(fw)
    page = appearance(fw, ui, **values)
    ui.click(button_of(page.view(), 'Accent'))
    picker = page.view()
    ui.click(button_of(picker, 'Custom'))
    assert page.title() == 'Custom'
    return ui, page, picker


def preview(fw):
    canvas = Canvas(fw)
    fw.fn('accent_preview', None, C.c_void_p)(canvas.p)
    labels = [t[0] for t in canvas.texts]
    assert labels[:4] == ['Hue', 'Strength', 'Hex', '#']
    assert labels[10] == 'Apply'
    return int(''.join(labels[4:10]), 16), labels[11:], canvas.rounded[-1][1], canvas.texts[10][2]


def turn(fw, page, *steps):
    edit = fw.fn('edit_key', C.c_int, C.c_void_p, C.c_uint)
    win = page.pages[-1].addr
    for step in steps:
        if step:
            assert edit(win, O['KEY_NEXT' if step > 0 else 'KEY_PREV']) == 1
        else:  # Centre's single-press callback
            fw.fn('setting_edit__edit_single', C.c_int, C.c_void_p)(None)


def tap(ui, page, x, row, *, release=None, abort=False):
    view = page.view()
    win = page.pages[-1]
    up = O['EVT_POINTER_ABORT' if abort else 'EVT_POINTER_UP_BEFORE']
    for w, kind, (px, field) in ((view, O['EVT_POINTER_DOWN'], (x, row)), (win, up, release or (x, row))):
        y = view.box[1] + (view.box[3] - 4 * 56) // 2 + 56 * field + 28
        event = C.create_string_buffer(64)
        struct.pack_into('I', event, O['EVENT_TYPE'], kind)
        struct.pack_into('ii', event, O['EVENT_X'], px, y)
        (handler,) = [(fn, ctx) for addr, evt, fn, ctx in ui.handlers if addr == w.addr and evt == kind]
        C.CFUNCTYPE(C.c_int, C.c_void_p, C.c_void_p)(handler[0])(handler[1], event)


def back(ui, page):
    win = page.pages.pop()
    free(ui, win)
    ui.wm.children.remove(win)


@pytest.mark.parametrize('look', range(4))
@pytest.mark.parametrize('old,rgb', OLD.items())
def test_retired_selection_survives_cancel_and_is_kept_when_a_preset_is_chosen(fw, look, old, rgb):
    key = SLOTS[look]
    values = {'THEME': look, key: old}
    disk = Files(fw, {INI: config(values)})
    ui, page, picker = editor(fw, **values)
    assert [name for name, mark in picks(picker) if mark == 'select'] == ['Custom']
    assert scheme(fw)[0] == host.tools_theme.ACCENT_TONES[old]
    assert preview(fw)[0] == rgb
    turn(fw, page, 0, 1)
    assert preview(fw)[0] != rgb
    back(ui, page)
    assert disk.files == {INI: config(values)} and not writes(fw)
    assert scheme(fw)[0] == host.tools_theme.ACCENT_TONES[old]
    ui.click(button_of(picker, 'Cobalt'))
    assert fw.fn('accent', C.c_int)() == 4
    for k, v in (saved(key, rgb) | {key: 4}).items():
        assert f'{k}={v}\n'.encode() in disk.files[INI]


def test_hex_changes_preview_only_until_apply_and_reopens_without_rounding(fw, library, tmp_path):
    values = {'THEME': 2, 'ACCENT': 0}
    disk = Files(fw, {INI: config(values)})
    ui, page, picker = editor(fw, **values)
    parent = page.pages[-3].find('scroll_view_display')
    assert preview(fw)[0] == 0x424242
    turn(fw, page, 1, 1, 0)
    for steps in (3, 5, 3, 5, 3, 5):  # #777777, between the two text thresholds
        turn(fw, page, *([1] * steps), 0)
    requested, adjusted, fill, ink = preview(fw)
    assert requested == 0x777777 and len(adjusted) == 1
    actual = int(adjusted[0][1:], 16)
    assert fill == rgba(actual) and ink == rgba(0xffffff) and ratio(actual, 0xffffff) >= 4.5
    assert disk.files == {INI: config(values)} and readings(parent)['Accent'] == 'Graphite'
    disk.fail_rename = True
    turn(fw, page, 1, 0)
    assert not fw.calls('navigator_back') and not fw.calls('image_manager_unload_all')
    assert preview(fw)[0] == requested and disk.files == {INI: config(values)}
    assert picks(picker)[1] == ('Graphite', 'select') and readings(parent)['Accent'] == 'Graphite'
    disk.fail_rename = False
    turn(fw, page, 0)
    assert len(fw.calls('navigator_back')) == len(fw.calls('image_manager_unload_all')) == 1
    assert readings(parent)['Accent'] == 'Custom' and picks(picker)[0] == ('Custom', 'select')
    assert [m for _, m in picks(picker)].count('select') == 1
    assert scheme(fw)[0][0] == actual
    canvas = Canvas(fw)
    fw.fn('accent_paint', None, C.c_void_p, C.c_void_p)(picker.children[0].addr, canvas.p)
    assert canvas.rounded[-1][1] == fill
    current = dict(line.split('=') for line in disk.files[INI].decode().splitlines() if '=' in line)
    assert current == {k: str(v) for k, v in {'VOLUME': 23, 'THEME': 2, **saved('ACCENT', requested)}.items()}
    back(ui, page)
    ui.click(button_of(picker, 'Custom'))
    assert preview(fw) == (requested, adjusted, fill, ink)
    other = host.Fw(library, tmp_path)
    try:
        editor(other, **current)
        assert scheme(other)[0][0] == actual and preview(other) == (requested, adjusted, fill, ink)
    finally:
        other.close()


def test_wheel_wraps_and_touch_picks_values_digits_and_apply(fw):
    disk = Files(fw, {INI: config({'THEME': 0})})
    ui, page, picker = editor(fw)
    tap(ui, page, 120, 0)
    turn(fw, page, -1)
    assert preview(fw)[0] == 0xffe5e8
    turn(fw, page, 1)
    tap(ui, page, 350, 1)
    assert preview(fw)[0] == 0xff0000
    tap(ui, page, 340, 2)
    turn(fw, page, -1)
    assert preview(fw)[0] == 0xff000f
    tap(ui, page, 128, 2)
    turn(fw, page, 1)
    assert preview(fw)[0] == 0x0f000f
    tap(ui, page, 170, 3)
    assert len(fw.calls('navigator_back')) == 1 and picks(picker)[0] == ('Custom', 'select')
    assert b'MINIMAL_ACCENT_B=15\n' in disk.files[INI]


def test_strength_stops_at_both_ends_and_a_second_tap_steps_only_that_hex_digit(fw):
    ui, page, _ = editor(fw, THEME=0, **saved('MINIMAL_ACCENT', 0xff0000))
    turn(fw, page, 1, 0, 1)  # Strength, Centre, one step past full red
    assert preview(fw)[0] == 0xff0000
    turn(fw, page, *([-1] * 10))
    assert preview(fw)[0] == 0xffe5e5
    turn(fw, page, 1)
    assert preview(fw)[0] == 0xffcccc
    for x, rgb in [(119, 0xffcccc), (158, 0x0fcccc), (159, 0x0fcccc), (159, 0x00cccc)]:
        tap(ui, page, x, 2)  # 119..158 pick the first digit, 159 the next
        assert preview(fw)[0] == rgb
    assert not writes(fw)


def test_apply_needs_a_press_and_release_on_the_button(fw):
    original = config({'THEME': 0})
    disk = Files(fw, {INI: original})
    ui, page, picker = editor(fw)
    tap(ui, page, 120, 0)
    tap(ui, page, 120, 3, abort=True)
    for outside in [(11, 3), (359, 3), (120, 2), (120, 4)]:
        tap(ui, page, 120, 3, release=outside)
        tap(ui, page, *outside, release=(120, 3))
    assert disk.files[INI] == original and not fw.calls('navigator_back')
    tap(ui, page, 120, 3)
    assert len(fw.calls('navigator_back')) == 1 and picks(picker)[0] == ('Custom', 'select') and disk.files[INI] != original


@pytest.mark.parametrize('look, name, rgb', [(0, 'Ivory', 0xeeeeec), (1, 'Crimson', 0xe81232), (2, 'Crimson', 0xe8123f)])
@pytest.mark.parametrize('light', [0, 1])
def test_back_from_custom_keeps_the_preset_swatch_and_adds_a_rim_in_light_mode(fw, look, name, rgb, light):
    """Minimal's card fill, Classic's middle stop and Modern's top tone."""
    ui, page, picker = editor(fw, THEME=look, LIGHT=light)
    back(ui, page)
    row = button_of(picker, name).parent
    row.box = (0, 0, 375, 48)
    canvas = Canvas(fw)
    fw.fn('accent_paint', None, C.c_void_p, C.c_void_p)(row.addr, canvas.p)
    rim = [(rgba(0xbcbcbc), 12)] if light else []
    assert [box[1:] for box in canvas.rounded] == rim + [(rgba(0xffffff), 11), (rgba(rgb), 9)]


@pytest.mark.parametrize('look', range(4))
@pytest.mark.parametrize('bad', [None, -1, 256])
def test_an_incomplete_custom_colour_uses_the_themes_default_accent(fw, look, bad):
    key = SLOTS[look]
    values = saved(key, 0x123456)
    if bad is None:
        del values[key + '_G']
    else:
        values[key + '_G'] = bad
    Config(fw, THEME=look, **values)
    default = next(o['def'] for o in theme_of(look)['opts'] if o['setting'] == 'SETTING_ACCENT')
    assert fw.fn('accent', C.c_int)() == default
    assert not writes(fw)


@pytest.mark.parametrize('light', [0, 1])
@pytest.mark.parametrize('rgb', [None, 0x777777, 0x3a7bd5])
def test_progress_uses_the_selection_or_the_custom_mark_for_this_half(fw, layout, light, rgb):
    Config(fw, THEME=2, LIGHT=light, **({} if rgb is None else saved('ACCENT', rgb)))
    current = Scheme(fw, layout)
    band = fw.fn('progress_band', C.c_void_p)()
    _, stops = layout
    n = C.c_ubyte.from_address(band + stops['n']).value
    colours = list((C.c_uint * n).from_address(band + stops['rgb']))
    if rgb is None:
        assert colours == current.sel
        return
    assert colours == [current.tones[2]] * 2
    tone = fw.fn('accent_tone', C.c_uint, C.c_int)
    assert tone(0) == current.tones[0]
    for k in (2, 3):
        if light and rgb == 0x777777:
            # A grey mark goes through Light Mode's ink, arriving at the chosen brightness.
            drawn = fw.fn('ui_ink', C.c_uint, C.c_uint)(rgba(tone(k)))
            assert abs((drawn & 255) - (current.tones[k] & 255)) <= 1
        else:
            assert tone(k) == current.tones[k]


@pytest.mark.parametrize('look', range(4))
def test_each_key_restores_its_own_input_including_zero(fw, look):
    values = saved('ACCENT', 0) | saved('MINIMAL_ACCENT', 0xffffff) | saved('CLASSIC_LIGHT_ACCENT', 0xffbbdd)
    ui, page, picker = editor(fw, THEME=look, **values)
    rgb = [0xffffff, 0xffbbdd, 0, 0xffbbdd][look]
    assert preview(fw)[0] == scheme(fw)[0][0] == rgb
    back(ui, page)
    ui.click(button_of(picker, 'Tidal'))
    ui.click(button_of(picker, 'Custom'))
    assert preview(fw)[0] == rgb and writes(fw) == [(SLOTS[look], 2)]


def test_a_custom_accent_comes_back_with_its_theme(fw):
    """docs/changelog.md: each theme remembers its accent, though another on its base has mixed a colour since."""
    mixed = 0x3a7bd5
    mine = {k: b'%d' % v for k, v in saved('MINIMAL_ACCENT', mixed).items()}
    disk = Files(fw, {INI: config({'THEME': 0})})
    ui, page, _ = theme_picker(fw, **mine)
    values = remember_looks(fw, **mine)
    shown = scheme(fw)[0][0]
    pick(ui, page, theme_of(2))
    values.update({k.encode(): b'%d' % v for k, v in saved('MINIMAL_ACCENT', 0x112233).items()})
    pick(ui, page, theme_of(0))
    assert fw.fn('accent', C.c_int)() == CUSTOM and scheme(fw)[0][0] == shown
    kept = dict(line.split('=') for line in disk.files[INI].decode().splitlines() if '=' in line)
    assert {k: kept[k] for k in mine} == {k: str(v) for k, v in saved('MINIMAL_ACCENT', mixed).items()}


def test_a_failed_custom_accent_restore_leaves_the_colour_on_disk_intact(fw):
    fw.mock('stock_systemset_trampoline', lambda *_: 0)
    mine = saved('MINIMAL_ACCENT', 0x3a7bd5)
    other = saved('MINIMAL_ACCENT', 0x112233)
    disk = Files(fw, {INI: config(other)})
    ui, page, _ = theme_picker(fw, **mine)
    values = remember_looks(fw, **mine)
    pick(ui, page, theme_of(2))
    values.update({k.encode(): b'%d' % v for k, v in other.items()})
    disk.fail_rename = True
    toasts = []
    fw.mock('navigator_to_with_context', lambda path, info, *_: toasts.append(C.string_at(info + 8)))
    pick(ui, page, theme_of(0))
    assert toasts == [b'Could not save setting']
    assert disk.files == {INI: config(other)}


@pytest.mark.parametrize('refused', [True, False])
def test_moderns_first_pick_keeps_a_retired_accent_as_its_custom_input(fw, refused):
    fw.mock('stock_systemset_trampoline', lambda *_: 0)
    old = 8
    disk = Files(fw, {INI: config({'ACCENT': old})})
    ui, page, _ = theme_picker(fw, ACCENT=old)
    disk.fail_rename = refused
    modern = theme_of(2)
    pick(ui, page, modern)
    if refused:
        assert disk.files == {INI: config({'ACCENT': old})}
        assert scheme(fw)[0] == host.tools_theme.ACCENT_TONES[old]
    else:
        chosen = preset(modern, 'SETTING_ACCENT')
        assert fw.fn('accent', C.c_int)() == chosen
        for k, v in (saved('ACCENT', OLD[old]) | {'ACCENT': chosen}).items():
            assert f'{k}={v}\n'.encode() in disk.files[INI]


def test_a_custom_accent_is_saved_again_before_the_restart_into_its_theme(fw, st):
    """Two installed themes on one base share its accent key: Custom is the same number in both, so the colour tells."""
    mine, theirs = 0x3a7bd5, 0x112233
    slate, ember = (theme_txt(name=n) for n in (b'Slate', b'Ember'))
    card = ThemeCard(fw, [('slate', slate), ('ember', ember)], {PICK: ember, INI: config(saved('ACCENT', theirs))})
    ui, page, _ = theme_picker(fw, THEME=COMPACT, THEME_ID=b'ember', **saved('ACCENT', theirs))
    values = remember_looks(fw, THEME_ID=b'slate', **saved('ACCENT', mine))
    recolour, theme = fw.fn('custom_cache', None, C.c_void_p, C.c_uint), fw.fn('theme', C.c_void_p)()
    recolour(theme, mine)
    fw.fn('theme_remember', None)()  # as Slate was left
    values.update({k.encode(): b'%d' % v for k, v in saved('ACCENT', theirs).items()})
    values[b'THEME_ID'] = b'ember'
    recolour(theme, theirs)
    Prompts(fw, 10, st)
    at_restart = []
    fw.mock('stock_reboot_trampoline', lambda *_: at_restart.append(card.files[INI].decode()))
    tap_row(ui, page, 'Slate')
    kept = dict(line.split('=') for line in at_restart[0].splitlines() if '=' in line)
    assert {k: kept[k] for k in saved('ACCENT', mine)} == {k: str(v) for k, v in saved('ACCENT', mine).items()}


def test_wheel_grid_and_exact_hex_in_both_halves_and_auto(fw, st):
    Config(fw, THEME=1, **saved('CLASSIC_LIGHT_ACCENT', 0))
    theme = fw.fn('theme', C.c_void_p)()
    cache = fw.fn('custom_cache', None, C.c_void_p, C.c_uint)
    wheel = fw.fn('accent_pick__wheel_rgb', C.c_uint, C.c_int, C.c_int)
    text = fw.fn('sel_text', C.c_uint, C.c_void_p)
    inputs = set()
    for hue in range(60):
        for strength in range(1, 11):
            rgb = wheel(hue, strength)
            want = colorsys.hsv_to_rgb(hue / 60, strength / 10, 1)
            assert all(abs((rgb >> k & 255) - x * 255) < 0.51 for k, x in zip((16, 8, 0), want))
            inputs.add(rgb)
    assert len(inputs) == 600
    for rgb in inputs | {0, 0xffffff, 0x777777, 0x808080, 0xffff00, 0xffbbdd, 0x8f5958, 0x5e785b}:
        cache(theme, rgb)
        for light in (0, 1):
            st('light').value = light
            tones, _, s = scheme(fw)
            fill, bottom, progress, marks, _ = tones
            ink = text(s)
            assert fill == bottom and ratio(ink, fill) >= 4.5
            if max(ratio(rgb, 0xffffff), ratio(rgb, 0x171717)) >= 4.5:
                assert fill == rgb
            assert ratio(marks, 0xffffff) >= 3 and ratio(marks, 0xf4f4f4 if light else 0x2c2c2e) >= 3
            assert ratio(progress, 0xcecece if light else 0x585758) >= 3
            st('light').value = 2
            st('light_day').value = light
            assert scheme(fw)[0] == tones


@pytest.mark.parametrize('look', range(4))
@pytest.mark.parametrize('light,rgb,ink', [(0, 0, 0xffffff), (1, 0xffffff, 0x171717)])
def test_a_selection_matching_the_page_has_an_edge_and_its_own_text(fw, st, look, light, rgb, ink):
    values = saved(SLOTS[look], rgb) | {'LIGHT': light, 'ROUNDED': 0}
    page = Page(fw, look, **{k: str(v).encode() for k, v in values.items()})
    page.paint()
    assert page.canvas.boxes == [((0, 48, 375, 48), rgba(ink), 0), ((1, 49, 373, 46), rgba(rgb), 0)]
    assert text_ink(fw, st, page.rows[1].children[0]) == rgba(ink)


@pytest.mark.parametrize('light', (0, 1))
@pytest.mark.parametrize('rgb', (0, 0xffffff, 0xffbbdd, 0xffff00, 0x777777))
def test_switch_with_white_knob_uses_the_mark_colour_and_greys_stay_neutral(fw, bitmaps, light, rgb):
    strings(fw)
    Config(fw, THEME=2, LIGHT=light, **saved('ACCENT', rgb))
    marks = scheme(fw)[0][3]
    bm = bitmaps(fw, [[px(0xff1448), px(0xffffff)]], fmt=1)
    image_add(fw, b'switch_on', bm)
    assert bm.rows() == [[px(marks), px(0xffffff)]]
    assert ratio(marks, 0xffffff) >= 3
