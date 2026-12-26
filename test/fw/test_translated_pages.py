"""Pages walked with a language in which each of Q2 Pod's own texts t (tools/langpack.py's list) reads [t]: whatever shows
outside brackets skipped tr() and stays English in every language (docs/internals.md#languages)."""
import re

import pytest

import langpack
from conftest import Config
from test_language import COPY, lang, lines  # noqa: F401 (lang: a fixture)
from test_nav_display_library import Settings
from test_nav_display_library import Ui as Pages
from test_nav_library_pages import (ERA_ALBUMS, EraDb, Files, Library, LENGTHS, PLAYS_FILE, Probe, call, clock_text, lengths, plays, song,  # noqa: F401
                                    ui)
from test_peq_page import ACTIVE, EVT_VALUE_CHANGED, IMPORT, SAVED, Canvas, Card, Page, page, paint, peak, saved, state

UNITS = r'\b(Hz|dB|Q|L|R|x)\b|\.peq|\.txt|Manual \d\d'  # a preset's own name among them
DECADE = 'Musik aus den Jahren um 19%02d'


@pytest.fixture(scope='module')
def translations():
    """Mark both halves of a caption and value that the EQ page can display separately."""
    rows = [(t, t, DECADE if t == '%02ds' else f'[{t}]'.replace(': ', ']: ['))
            for t, _ in langpack.own_strings() if '\t' not in t and '\n' not in t]
    return lines(*rows, ('gain_low', 'Low', '[Low]'), ('gain_high', 'High', '[High]'))


@pytest.fixture
def marked(fw, lang, translations):  # noqa: F811
    """Load the translation table before the page's own files stand in for it."""
    lang.files[COPY] = translations
    Config(fw, LANG='de')
    assert lang.tr('Presets') == '[Presets]'


def english(texts):
    """The texts with a word outside brackets."""
    def bare(text):
        while (cut := re.sub(r'\[[^][]*\]', '', text)) != text:
            text = cut
        return re.search('[A-Za-z]', re.sub(UNITS, '', text))
    return [t for t in texts if bare(t)]


class Walk:
    """The EQ page's Advanced tab, each screen read as it opens."""
    def __init__(self, p):
        self.p = p.advanced()
        self.read()

    def read(self):
        assert not english(self.p.text[w] for w in self.p.alive if self.p.text.get(w))

    def click(self, *rows):
        for row in rows:
            self.p.click(row)
            self.read()

    def back(self, n=1):
        for _ in range(n):
            self.p.ret()
            self.read()


def test_the_eq_pages_screens_are_all_in_the_language(fw, marked):
    w = Walk(page(fw, state(fw, peq=peak(fw, 6)), {f'{SAVED}/1.peq': b'x', f'{IMPORT}/2.txt': b'Filter 1: ON PK Fc none\n'}))
    w.click('[Reset to defaults]', '[Reset all bands? Confirm]')
    assert w.p.title() == '[Reset; choose Apply to activate]'
    w.click('[Balance]', '[Centre]', '[Preamp]', '[Auto', '1  [Peaking]', '[Band]', '[Channels]', '[Channels]', '[Type]', '[Type]')
    for value in '[Frequency]', 'Q', '[Gain]':
        w.click(value)
        w.back()
    w.back()
    w.click('[Presets]', '[Stock presets]')
    w.back()
    w.click('[Import from SD /EQ]', '2.txt')
    assert w.p.title().startswith('[Line 1]: [[')
    w.back()
    w.click('[Save editor preset]', *('[Output gain]', '[Crossfeed]', '[Realistic Surround]', '[Smart Width]', '[Dynamics]') * 3, '[Stereo Width]')
    w.back()
    w.click('[Save as Manual 03]')
    assert w.p.title() == '[Preset saved; active EQ unchanged]'
    w.click('[Update]', '[Cancel replacement]')
    w.p.card.fail_writes = True
    w.click('[Save as Manual 04]')
    assert w.p.title() == '[Save failed; settings unchanged]'


def test_the_eq_pages_answers_about_presets_are_in_the_language(fw, marked):
    w = Walk(page(fw, files={f'{SAVED}/{n}.peq': b'x' for n in range(200)}))
    w.click('[Presets]')
    assert w.p.title() == '[Presets 1/2]'
    w.click('[Next page]', '[Previous page]', '0.peq')
    assert w.p.title() == '[Cannot read preset; settings unchanged]'
    for name, said in (('5', '[Name taken; preset kept]'), ('5/6', '[Name not allowed; preset kept]'), ('500', '[Renamed to 500]')):
        w.click('[Rename a preset]', '1.peq')
        w.p.text[w.p.edit()] = name
        w.p.handler(w.p.edit(), EVT_VALUE_CHANGED)()
        w.p.settle()
        assert w.p.title() == said
    w.click('[Rename a preset]', '10.peq')
    fw.mock('fw_rename', lambda *_: -1)
    w.p.text[w.p.edit()] = '600'
    w.p.handler(w.p.edit(), EVT_VALUE_CHANGED)()
    w.p.settle()
    assert w.p.title() == '[Rename failed; preset kept]'
    w.click('[Delete a preset]', '100.peq', '[Delete 100.peq? Confirm]')
    assert w.p.title() == '[Deleted 100.peq; active EQ unchanged]'
    fw.mock('fw_unlink', lambda *_: -1)
    w.click('101.peq', '[Delete 101.peq? Confirm]')
    assert w.p.title() == '[Delete failed; preset kept]'


@pytest.mark.parametrize('listed', ['no folder', 'none in it'])
def test_the_eq_page_says_why_it_lists_no_presets_in_the_language(fw, marked, listed):
    p = page(fw)
    if listed == 'none in it':
        p.card.folders.add(SAVED)
    w = Walk(p)
    w.click('[Presets]')
    assert w.p.title() == ('[No presets found]' if listed == 'none in it' else '[Folder missing or unavailable]')


@pytest.mark.parametrize('owner', ['3.5mm', '4.4mm', 'usb', 'AA:BB'])
def test_the_eq_page_names_its_output_and_its_tabs_in_the_language(fw, marked, owner):
    card = Card(fw, {ACTIVE: saved(state(fw)), '/mnt/data/peq-outputs/owner': b'Q2OWNER\0' + owner.encode().ljust(20, b'\0')})
    p = Page(fw, card, {('Q2POD', 'EQOUTPUT'): '1'}).open()
    assert p.title().startswith('[EQ for ') and not english([p.title()])
    p.tab(300)
    p.tab(100)
    for view in p.e3.view, p.bar():
        canvas = Canvas(fw)
        paint(fw, view, canvas)
        texts = [t for t, *_ in canvas.texts]
        assert texts and not english(texts)


def test_the_librarys_own_lists_are_in_the_language(fw, marked, song, ui, clock_text):  # noqa: F811
    def shows(name, *ctx):
        call(fw, name, *ctx)
        texts = [t for t in ui.shown(ui.top()) if t] + [t for row in ui.rows(ui.top()) for t in row if t]
        assert texts and not english(texts)
        return ui.top()
    Files(fw, {PLAYS_FILE: plays((b'/m/1.flac', 1), (b'/m/2.flac', 5))})
    library = Library(fw, ui, [song(b'/m/1.flac', b'1', b'11'), song(b'/m/2.flac', b'2', b'22')])
    ui.close(shows('most_played'))
    ui.close(shows('shuffle_menu'))
    ui.close(shows('ratings_menu'))
    fw.mock('getAllFav', lambda *_: 0)
    for row in 0, 1, 4, 5:  # Top Rated, Loved, All Rated, Disliked, with none
        ui.close(shows('rated_open', row))
    del library.songs[:]
    shows('shuffle_menu')
    ui.click(ui.top(), 0)
    assert ui.toasts == ['[Update Library first]']


def test_long_songs_measures_and_lists_none_in_the_language(fw, marked, song, ui):  # noqa: F811
    Library(fw, ui, [song(b'/m/1.flac', b'1')])
    Files(fw, {LENGTHS: lengths()})
    probe = Probe(fw, {b'/m/1.flac': 60})
    call(fw, 'long_songs')
    page = ui.top()
    ui.fire('ls_poll')
    assert '[Measuring songs… 0/1]' in ui.shown(page) and ui.rows(page) == [('[Cancel]', None)]
    probe.run()
    ui.fire('ls_poll')
    assert '[Long Songs]' in ui.shown(page) and ui.rows(page) == [('[No songs over 10 minutes]', None)]


def test_eras_pages_are_in_the_language_with_room_for_a_long_decade(fw, marked, ui):  # noqa: F811
    db = EraDb(fw, decades=[(b'1990', b'3')], albums=[(b'%d' % i, b'', *a[2:]) for i, a in enumerate(ERA_ALBUMS)])
    call(fw, 'era_menu')
    assert ui.rows(ui.top()) == [(DECADE % 90, '[3 albums]')]
    ui.click(ui.top(), 0)
    page = ui.top()
    assert DECADE % 90 in ui.shown(page) and ui.rows(page)[:2] == [('[Play All]', '[3 albums]'), ('[Shuffle]', '[Every song, shuffled]')]
    ui.close(page)
    ui.close(ui.top())
    db.decades = []
    call(fw, 'era_menu')
    assert ui.toasts == ['[No dated albums yet]']


@pytest.mark.parametrize('pack', [0, 1])
def test_system_settings_has_its_language_row_only_with_a_language_pack(fw, lang, pack):  # noqa: F811
    if pack:
        lang.pack('langs', {'zh_CN': lines()})  # 中文版：语言包要带 zh_CN 表才有语言一行
    view = Settings(fw, Pages(fw)).view
    shown = [item.name for item in view.children if item.visible and item.name]
    assert ('stock_0' in shown) == bool(pack)
