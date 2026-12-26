"""Card app releases checked in memory. No extraction and no GitHub access."""
import io
import re
import stat
import zipfile
from pathlib import Path

import pytest

import check_app


def package(manifest=b'name=Example\n', run=True, extra=(), binary=b'program'):
    stream = io.BytesIO()
    with zipfile.ZipFile(stream, 'w') as z:
        z.writestr('.example/', b'')
        if binary is not None:
            z.writestr('.example/q2-example', binary)
        if manifest is not None:
            z.writestr('.example/q2app', manifest)
        if run:
            z.writestr('.example/run', b'#!/bin/sh\n')
        for path in extra:
            z.writestr(path, b'contents')
    return stream


def test_release_assets_and_defaults_are_allowed():
    assert check_app.check('q2-example', package(extra=['.example/defaults/settings.ini', '.example/icon.png']),
                           ['profiles/', 'old.ini']) == []


@pytest.mark.parametrize('key,disclosure', [('game', []), ('lang', []), ('takeover', ['takeover'])])
def test_direct_launch_and_language_packs_need_no_run(key, disclosure):
    assert check_app.check('example', package(f'{key}=1\n'.encode(), run=False)) == disclosure


def test_movable_releases_keep_the_same_zip_and_privileges():
    assert check_app.check('q2-example', package(b'relocatable=1\r\n')) == []
    with pytest.raises(ValueError, match='0 or 1 for relocatable'):
        check_app.check('q2-example', package(b'relocatable=yes\n'))


def test_root_is_reported_even_with_windows_line_endings():
    assert check_app.check('q2-example', package(b'game=0\r\nroot=1\r\n')) == ['root']


@pytest.mark.parametrize('repo', ['q2-', 'q2-Example', 'me/q2-example', 'q2-' + 'x' * 16, 'q2-tidal', 'q2-themes'])
def test_bad_or_reserved_id(repo):
    with pytest.raises(ValueError, match='app id'):
        check_app.check(repo, package())


def test_every_id_the_firmware_reserves_is_refused():
    define = re.findall(r'#define CARD_RESERVED((?:.*\\\n)*.*)', (Path(__file__).parents[2]/'patch/peq.h').read_text())
    assert {'q2', 'player'} <= set(re.findall('"([a-z0-9-]+)"', define[0])) <= check_app.RESERVED


@pytest.mark.parametrize('args,reason', [
    (dict(binary=None), 'q2-example'), (dict(binary=b''), 'q2-example'), (dict(manifest=None), 'q2app'),
    (dict(manifest=b'x' * 511), '510 bytes'), (dict(run=False), 'run'), (dict(manifest=b'root=yes'), '0 or 1'),
])
def test_incomplete_app(args, reason):
    with pytest.raises(ValueError, match=reason):
        check_app.check('q2-example', package(**args))


@pytest.mark.parametrize('path', ['userDATA/', 'userdata/history/db', 'settings.cfg', '.login', 'Credentials.json', 'token',
                                  'Tokens.json', 'profiles/a/save', 'Legacy/Preferences.ini'])
def test_personal_files_and_author_declared_paths(path):
    with pytest.raises(ValueError, match='personal data'):
        check_app.check('q2-example', package(extra=['.example/' + path]), ['Profiles/', 'legacy/preferences.ini'])


@pytest.mark.parametrize('path', ['../outside', '.example/state', '/data', 'a\\b', ''])
def test_keep_paths_are_relative_to_the_app_folder(path):
    with pytest.raises(ValueError, match='relative'):
        check_app.check('q2-example', package(), [path])


@pytest.mark.parametrize('path', ['.else/file', '.example/../settings', '.example/./foo', '.example/a\\b',
                                  '.example/a\nb', '.example/b.', '.example/a//b', '.example/Q2APP'])
def test_invalid_or_duplicate_path(path):
    with pytest.raises(ValueError, match='regular files|Duplicate path'):
        check_app.check('q2-example', package(extra=[path]))


@pytest.mark.parametrize('name', ['a:b', 'what?', 'a*', 'a|b', '<a', 'a>', 'a"b', 'x' * 256, 'a:b/file', '🎵' * 128])
def test_names_the_card_cannot_store(name):
    with pytest.raises(ValueError, match='cannot store the name'):
        check_app.check('q2-example', package(extra=['.example/' + name]))


@pytest.mark.parametrize('name', ['x' * 255, 'é' * 255, '🎵' * 127, "Señor's [1] & co, 50%; #1 (日本語).txt", 'été/夜.png'])
def test_long_and_international_names_are_allowed(name):
    assert check_app.check('q2-example', package(extra=['.example/' + name])) == []


def release(method, spoil):
    """A release whose program is packed with method, its bytes in the ZIP changed by spoil(ZIP, program's first byte, size)."""
    stream = io.BytesIO()
    with zipfile.ZipFile(stream, 'w') as z:
        z.writestr('.example/q2app', b'name=Example\n')
        z.writestr('.example/run', b'#!/bin/sh\n')
        z.writestr('.example/q2-example', bytes(range(256)) * 64, method)
        info = z.getinfo('.example/q2-example')
    data = bytearray(stream.getvalue())
    spoil(data, info.header_offset + 30 + len(info.filename), info.compress_size)
    return io.BytesIO(data)


METHODS = [zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED, zipfile.ZIP_BZIP2, zipfile.ZIP_LZMA]


@pytest.mark.parametrize('method', METHODS)
def test_every_entry_is_read(method):
    assert check_app.check('q2-example', release(method, lambda data, at, size: None)) == []

    def damage(data, at, size):
        data[at + size // 2:at + size // 2 + 8] = b'\xff' * 8
    with pytest.raises(ValueError, match='Damaged in the ZIP: .example/q2-example|Cannot unpack the ZIP'):
        check_app.check('q2-example', release(method, damage))


def test_an_entry_the_installer_cannot_open_is_refused():
    def flag(data, at, size):  # encrypted, in the entry's own header and the ZIP's directory
        data[at - len('.example/q2-example') - 30 + 6] |= 1
        data[data.rindex(b'PK\x01\x02') + 8] |= 1
    with pytest.raises(ValueError, match='Cannot unpack the ZIP: .*encrypted'):
        check_app.check('q2-example', release(zipfile.ZIP_DEFLATED, flag))

    def rename(data, at, size):  # another name in the entry's own header
        data[at - 1:at] = b'X'
    with pytest.raises(ValueError, match='Damaged in the ZIP: .example/q2-example'):
        check_app.check('q2-example', release(zipfile.ZIP_DEFLATED, rename))


def test_symlinks_cannot_stand_in_for_card_files():
    link = zipfile.ZipInfo('.example/link')
    link.external_attr = stat.S_IFLNK << 16
    with pytest.raises(ValueError, match='regular files'):
        check_app.check('q2-example', package(extra=[link]))


def test_unpacked_size_is_bounded_before_reading_members(monkeypatch):
    monkeypatch.setattr(zipfile.ZipFile, 'infolist', lambda z: [type('File', (), {'file_size': (1 << 30) + 1})])
    with pytest.raises(ValueError, match='1 GiB'):
        check_app.check('q2-example', package())
