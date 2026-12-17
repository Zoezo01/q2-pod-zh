"""One flash for the Now Playing preference and a song's hearts, through a refused save and two restarts."""
import ctypes as C
import re

import pytest

from test_config_write import INI, NEW, name
from test_e2e_system import appearance, now_playing, q2  # noqa: F401 (fixture)

RATINGS = '/mnt/data/ringnav-ratings'
SONG = 0x12345678
PAGES = [b'playing_page', b'playing_page_stock', b'playing_page_original']


def connect_flash(q2):
    """Back this one setting with a file on the same Disk as ratings. Stock converts the integer to
    text and rewrites the key in the copy. The firmware validates and installs that copy."""
    fw, files = q2.fw, q2.disk.files
    save = fw.fn('ringnav_config_write', C.c_int, C.c_char_p, C.c_void_p, C.c_void_p, C.c_char_p)

    def read(path, section, key, out, default, *_):
        if (name(section), name(key)) != ('IPOD', 'NPCENTRED'):
            return q2.read_config(path, section, key, out, default)
        match = re.search(rb'^NPCENTRED=(\d+)$', files[name(path)], re.M)
        if match is None:
            return q2.read_config(path, section, key, out, default)
        value = match[1]
        C.memmove(out, value + b'\0', len(value) + 1)
        return 0

    def write(value, section, key, *_):
        text = b'%d' % C.c_int(value).value
        if (name(section), name(key)) == ('IPOD', 'NPCENTRED'):
            return save(INI.encode(), section, key, text)
        return q2.put(section, key, text)

    def copy(src, dst, *_):
        files[name(dst)] = files[name(src)]
        return len(files[name(dst)])

    def rewrite(path, section, key, value, *_):
        if (name(section), name(key)) != ('IPOD', 'NPCENTRED'):
            return -1
        entry = b'NPCENTRED=' + C.string_at(value)
        files[name(path)] = re.sub(rb'^NPCENTRED=\d+$', entry, files[name(path)], flags=re.M)
        return 0

    fw.mock('toolsReadConfig', read)
    fw.mock('stock_write_config_trampoline', write)
    fw.mock('fw_access', lambda path, *_: 0 if name(path) in files else -1)
    fw.mock('toolsCopyFile', copy)
    fw.mock('stock_config_write_trampoline', rewrite)


def edit(q2, hearts):
    appearance(q2)
    q2.screen.click('Now Playing:')
    return q2.fw.fn('rate_keep', C.c_int, C.c_int, C.c_uint, C.c_int)(0, SONG, hearts)


def check(q2, layout, hearts):
    assert now_playing(q2) == PAGES[layout]
    assert q2.fw.fn('rate_kept', C.c_int, C.c_int, C.c_uint)(0, SONG) == hearts


@pytest.mark.parametrize('refuse', [(INI,), (RATINGS,), (INI, RATINGS)], ids=['preference', 'rating', 'both'])
def test_edits_survive_independently_and_can_be_saved_again(q2, refuse):
    files = q2.flash.files
    files[INI] = b'[IPOD]\nNPCENTRED=0\nROUNDED=1\n'
    connect_flash(q2)
    assert edit(q2, 2) == 1
    check(q2, 1, 2)
    saved = {path: files[path] for path in (INI, RATINGS)}
    refused = []

    def rename(src, dst, *_):
        if name(dst) in refuse:
            refused.append(name(dst))
            return -1
        return q2.disk.rename(src, dst)

    q2.fw.mock('fw_rename', rename)
    assert edit(q2, 4) == (-1 if RATINGS in refuse else 1)
    assert tuple(refused) == refuse
    for path in refuse:
        assert files[path] == saved[path]
    assert NEW not in files
    layout = 1 if INI in refuse else 2
    hearts = 2 if RATINGS in refuse else 4
    assert q2.dialogs == (['dialog/msginfo_dialog'] if INI in refuse else [])
    assert q2.screen.row('Now Playing:') == ('Now Playing: Centred' if INI in refuse else 'Now Playing: Centred 1.x')
    check(q2, layout, hearts)

    q2.power_on()
    connect_flash(q2)
    check(q2, layout, hearts)
    assert edit(q2, 3) == 1
    q2.power_on()
    connect_flash(q2)
    check(q2, (layout + 1) % len(PAGES), 3)
