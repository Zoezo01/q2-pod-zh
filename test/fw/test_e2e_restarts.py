"""End to end, the App Store and the restarts a choice needs (docs/internals.md#languages, and shelf_hold_restart): a
language pack installed, picked, updated, changed on a computer and removed, each from the next start; and the choices
that restart the Q2, held while an app installs. A start is test_e2e_network's Q2 with what the last one left on the card
and in the flash."""
import ctypes as C
import hashlib
import io
from configparser import ConfigParser

import pytest

import host
from test_e2e_network import AppStore, GitHub, World, app_zip, s

CONFIG, CONFIRM = '/mnt/data/config.ini', 'dialog/confirminfo_dialog'
LISTED = 'me/q2-foo Foo\n[Languages]\nme/q2-langs Languages\n'
WAIT = 'Wait until the App Store finishes'


class Ini(ConfigParser):
    def optionxform(self, key):  # its keys' case kept
        return key


class Start(World):
    """A Q2 switched on, on Wi-Fi, its real UI loop running and config.ini read and written as stock does. asked: its
    confirms, each answered yes."""
    def __init__(self, fw, files):
        super().__init__(fw)
        for path, data in files.items():
            self.card.put(path, data, count=False)
        sums = {}
        self.mock('tk_sha256_init', lambda ctx, *_: sums.__setitem__(ctx, hashlib.sha256()))
        self.mock('tk_sha256_hash', lambda ctx, data, n, *_: sums[ctx].update(C.string_at(data, n)))
        self.mock('tk_sha256_done', lambda ctx, out, *_: C.memmove(out, sums.pop(ctx).digest(), 32) and 0)
        self.mock('toolsReadConfig', self.read)
        self.mock('toolsWriteConfig', lambda path, section, key, value, *_: self.write(s(section), s(key), s(value)))
        self.mock('write_int_config', lambda value, section, key, *_: self.write(s(section), s(key), str(value)))
        self.asked = []
        navigate = self.ui.navigate
        self.mock('navigator_to_with_context', lambda path, info, *_: self.asked.append(s(info + 8)) or 10
                  if s(path) == CONFIRM else navigate(path, info))
        self.mock('stock_language_trampoline', lambda *_: 0)
        self.byte('g_backlight_status', 1)
        self.ui.wifi = 3
        ui_loop = self.fn('ringnav_sleep', C.c_int, C.c_void_p)
        self.ui.loop.append(lambda: ui_loop(None))

    def ini(self):
        ini = Ini(interpolation=None)
        ini.read_string(self.card.files[CONFIG].decode())
        return ini

    def read(self, path, section, key, out, default, *_):
        value = self.ini().get(s(section), s(key), fallback=s(default) if default else '').encode()
        C.memmove(out, value + b'\0', len(value) + 1)

    def write(self, section, key, value):
        ini, out = self.ini(), io.StringIO()
        if not ini.has_section(section):
            ini.add_section(section)
        ini.set(section, key, value)
        ini.write(out, space_around_delimiters=False)
        self.card.put(CONFIG, out.getvalue().encode())
        return 0

    def languages(self):
        """System settings' Language page."""
        page = self.ui.new(0, 'window', 'systemset_language_page')
        self.ui.new(page, 'view', 'scroll_view_language')
        self.fn('ringnav_language', C.c_int, C.c_void_p, C.c_void_p)(page, None)
        return page

    def choose(self, page, text):
        """A settings page's row, its label in a button."""
        (label,) = [c for c in self.ui.under(page) if self.ui.get(c).text == text]
        self.ui.click(self.ui.get(label).parent)

    def restarts(self):
        return len(self.fw.calls('stock_reboot_trampoline'))


@pytest.fixture
def start(library, tmp_path):
    runs = []

    def boot():
        (tmp_path/str(len(runs))).mkdir()
        files = {CONFIG: b'[PLAYSET]\nMEMORYPLAY=2\n[SYSSET]\n'}
        if runs:
            files = {p: d for p, d in runs[-1].card.files.items() if p.startswith('/mnt/')}
        runs.append(Start(host.Fw(library, tmp_path/str(len(runs))), files))
        return runs[-1]
    yield boot
    errors = [e for w in runs for e in w.errors]
    for w in runs:
        w.fw.close()
    if errors:
        raise errors[0]


def pack(text):
    """A release of the language pack, its 简体中文 table for the App Store's first row (中文版：只收 zh_CN)."""
    return {'.langs/q2-langs': 'binary', '.langs/q2app': 'name=Languages\nhidden=1\nlang=1\n',
            '.langs/lang/zh_CN.tsv': f'# 简体中文\nCheck for Updates\tCheck for Updates\t{text}\n'}


def store_with(w, tag, text):
    """The App Store open, with the pack's release tag in it: its page, and its first row's caption."""
    GitHub(w, LISTED).release('me/q2-langs', tag, pack(text))
    store = AppStore(w)
    w.ui.run(500)
    return store, store.all_rows()[0][0]


def test_a_language_pack_shows_from_the_next_start_at_its_install_update_and_remove(start):
    w = start()
    store, shown = store_with(w, '1.0', 'Eins')
    assert shown == 'Check for Updates'
    store.press('Languages')
    w.ui.run(500)
    assert w.ui.toasts == ['Languages is ready in System settings']
    page = w.languages()
    assert w.ui.texts(page) == ['English', '简体中文']
    w.choose(page, '简体中文')
    assert w.asked == ['Restart to apply?'] and w.restarts() == 1

    w = start()
    store, shown = store_with(w, '2.0', 'Zwei')
    assert shown == 'Eins' and ('Languages', 'Update') in store.all_rows()
    store.press('Languages')
    w.ui.run(500)
    assert ('Languages', 'Installed') in store.all_rows() and store.all_rows()[0][0] == 'Eins'

    w = start()
    store, shown = store_with(w, '2.0', 'Zwei')
    assert shown == 'Zwei'
    # USB storage: a computer has the card, puts a newer pack on it and gives it back
    mounts = w.card.files.pop('/proc/mounts')
    w.ui.run(5000)
    w.card.put('/mnt/mmc/.langs/lang/zh_CN.tsv', pack('Drei')['.langs/lang/zh_CN.tsv'].encode())
    w.card.files['/proc/mounts'] = mounts
    w.ui.run(5000)

    w = start()
    store, shown = store_with(w, '2.0', 'Zwei')
    assert shown == 'Drei'
    store.press('Languages')
    store.press('Languages')  # the first asks
    w.ui.run(500)
    assert ('Languages', 'Install') in store.all_rows() and not w.card.exists('/mnt/mmc/.langs')

    w = start()
    assert store_with(w, '2.0', 'Zwei')[1] == 'Check for Updates' and w.ui.texts(w.languages()) == ['English']


@pytest.mark.parametrize('choice', ['DAC Boost', 'Import Settings', 'Language'])
def test_a_choice_that_restarts_the_q2_waits_for_an_install_and_then_goes_ahead(start, choice):
    w = start()
    transfer = w.fn('settings_transfer', C.c_int, C.c_void_p, C.c_void_p)
    transfer(None, None)  # Export Settings
    w.write('PLAYSET', 'MEMORYPLAY', '0')
    for path, data in pack('Eins').items():
        w.card.put('/mnt/mmc/' + path, data.encode())
    choose = {'DAC Boost': lambda: w.fn('settings__dac_boost_click', C.c_int, C.c_void_p, C.c_void_p)(1, None),
              'Import Settings': lambda: transfer(1, None),
              'Language': lambda: w.choose(w.languages(), '简体中文')}[choice]

    GitHub(w, LISTED).release('me/q2-foo', '1.0', app_zip('x' * 40000), during=lambda sent: choose())
    store = AppStore(w)
    w.ui.run(500)
    config = w.card.files[CONFIG]
    w.ui.toasts.clear()
    w.shell.watch = lambda command: choose()  # unpacking and moving too
    store.press('Foo')
    w.ui.run(500)
    w.shell.watch = None
    assert len(w.ui.toasts) > 5 and set(w.ui.toasts[:-1]) == {WAIT} and w.ui.toasts[-1] == 'Foo is ready in Streaming'
    assert not w.asked and not w.restarts() and w.card.files[CONFIG] == config

    choose()
    assert len(w.asked) == 1 and w.restarts() == 1 and w.card.files[CONFIG] != config
    assert w.card.files['/mnt/mmc/.foo/q2-foo'] == b'x' * 40000
