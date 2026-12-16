"""Card app releases checked in memory. No extraction and no GitHub access."""
import io
import stat
import zipfile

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


def test_root_is_reported_even_with_windows_line_endings():
    assert check_app.check('q2-example', package(b'game=0\r\nroot=1\r\n')) == ['root']


@pytest.mark.parametrize('repo', ['q2-', 'q2-Example', 'me/q2-example', 'q2-' + 'x' * 16, 'q2-tidal', 'q2-themes'])
def test_bad_or_reserved_id(repo):
    with pytest.raises(ValueError, match='app id'):
        check_app.check(repo, package())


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


def test_symlinks_cannot_stand_in_for_card_files():
    link = zipfile.ZipInfo('.example/link')
    link.external_attr = stat.S_IFLNK << 16
    with pytest.raises(ValueError, match='regular files'):
        check_app.check('q2-example', package(extra=[link]))


def test_unpacked_size_is_bounded_before_reading_members(monkeypatch):
    monkeypatch.setattr(zipfile.ZipFile, 'infolist', lambda z: [type('File', (), {'file_size': (1 << 30) + 1})])
    with pytest.raises(ValueError, match='1 GiB'):
        check_app.check('q2-example', package())
