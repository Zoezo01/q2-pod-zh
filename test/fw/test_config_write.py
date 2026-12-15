"""Settings writer: the real ringnav_config_write (system.c) over stand-ins for stock's writer and the flash."""
import ctypes as C

import pytest

INI = '/mnt/data/config.ini'
NEW = INI + '.new'
WHOLE = b"[SYSSET]\nBLUETOOTH=0\n" + b"".join(b"KEY%d=%s\n" % (i, b"v" * 80) for i in range(60))


def name(path):
    return C.string_at(path).decode()


class Flash:
    """The flash's files as a dict, and stock's toolsWriteConfig past its hook: it rewrites the file it is given in
    place, as stock does (a blank line or one with a NUL dropped, the key replaced or added in its section), or leaves
    it as `fault` says: ('keep', n) is a full /tmp or flash, only the first n bytes written. `during` is the flash
    as stock's writer found it."""
    def __init__(self, fw, files, fault=None):
        self.files, self.fds, self.depth, self.events, self.fault = dict(files), {}, 0, [], fault
        self.during = {}
        self.save = fw.fn('ringnav_config_write', C.c_int, C.c_char_p, C.c_char_p, C.c_char_p, C.c_char_p)
        fw.mock('fw_pthread_mutex_lock', lambda *_: self.lock(0))
        fw.mock('fw_pthread_mutex_unlock', lambda *_: self.lock(1))
        self.errno = fw.fn('fw___errno_location', C.POINTER(C.c_int))
        fw.mock('fw_access', self.access)
        fw.mock('toolsCopyFile', self.copy)
        fw.mock('stock_config_write_trampoline', self.stock)
        fw.mock('fw_fopen', self.open)
        fw.mock('fw_fileno', lambda f, *_: f)
        fw.mock('fw_fsync', self.sync)
        fw.mock('fw_fread', self.read)
        fw.mock('fw_ferror', lambda f, *_: self.fault == ('read', self.fds[f][0]))
        fw.mock('fw_fclose', lambda f, *_: self.fds.pop(f) and 0)
        fw.mock('fw_rename', self.rename)
        fw.mock('fw_unlink', lambda path, *_: self.files.pop(name(path), None) and 0)

    def lock(self, held):
        assert self.depth == held
        self.depth = 1 - held
        return 0

    def access(self, path, *_):
        if name(path) in self.files:
            return 0
        self.errno()[0] = 2  # ENOENT
        return -1

    def copy(self, src, dst, *_):
        src, dst = name(src), name(dst)
        self.events.append(('copy', src, dst))
        if self.fault == 'copy' or src not in self.files:
            return -1
        self.files[dst] = self.files[src]
        return len(self.files[src])

    def stock(self, path, section, key, value, *_):
        assert self.depth == 1
        path, key = name(path), C.string_at(key)
        self.events.append(('stock', path))
        self.during = dict(self.files)
        if self.fault == 'stock':
            return -1
        kept = [line for line in self.files.get(path, b'').splitlines(keepends=True)
                if line.strip() and b'\0' not in line]
        header = b'[' + C.string_at(section) + b']'
        entry = key + b'=' + C.string_at(value) + b'\n'
        inside = False
        for i, line in enumerate(kept):
            if not inside:
                inside = line.lstrip().startswith(header)
            elif line.lstrip().startswith(b'['):
                kept.insert(i, entry)
                break
            elif line.lstrip().startswith(key + b'='):
                kept[i] = entry
                break
        else:
            if not inside:
                kept.append(header + b'\n')
            kept.append(entry)
        new = b''.join(kept)
        self.files[path] = new[:self.fault[1]] if isinstance(self.fault, tuple) and self.fault[0] == 'keep' else new
        return 0

    def open(self, path, *_):
        path = name(path)
        if self.fault == 'open' and path.endswith('.new') or not any(
                f == path or f.startswith(path + '/') for f in self.files):
            return 0
        handle = max(self.fds, default=4) + 1
        self.fds[handle] = [path, 0]
        return handle

    def sync(self, fd, *_):
        self.events.append(('sync', self.fds[fd][0]))
        return -(self.fault == 'sync')

    def read(self, buf, size, count, f, *_):
        path, at = self.fds[f]
        data = self.files.get(path, b'')[at:at + size * count]  # a folder reads as nothing
        C.memmove(buf, data, len(data))
        self.fds[f][1] += len(data)
        return len(data) // size

    def rename(self, old, new, *_):
        old, new = name(old), name(new)
        self.events.append(('rename', old, new))
        if self.fault == 'rename':
            return -1
        self.files[new] = self.files.pop(old)
        return 0


def saved(flash, path=INI):
    return flash.save(path.encode(), b'SYSSET', b'BLUETOOTH', b'1')


def test_a_save_rewrites_a_copy_and_renames_it_over_the_file(fw):
    """Stock's writer truncates the file it is given and writes it again: it is given the copy, so the file is whole
    whenever it is cut off. The copy is on the flash before the rename, and the folder after."""
    flash = Flash(fw, {INI: WHOLE})
    assert saved(flash) == 0
    assert flash.during == {INI: WHOLE, NEW: WHOLE}
    assert flash.files == {INI: WHOLE.replace(b'BLUETOOTH=0', b'BLUETOOTH=1')}
    assert flash.events == [('copy', INI, NEW), ('stock', NEW), ('sync', NEW), ('rename', NEW, INI),
                            ('sync', '/mnt/data')]
    assert flash.depth == 0 and not flash.fds


def test_a_file_that_is_there_takes_the_copy_whatever_its_mode(fw):
    """A save goes through config.ini.new whenever access(path, F_OK) finds config.ini, whatever its mode."""
    flash = Flash(fw, {INI: WHOLE})
    fw.mock('fw_access', lambda path, mode, *_: 0 if name(path) in flash.files and not mode else -1)  # F_OK alone
    assert saved(flash) == 0 and flash.events[:2] == [('copy', INI, NEW), ('stock', NEW)]


LAST = WHOLE.rindex(b'KEY59=')  # where the file's last line starts


@pytest.mark.parametrize('fault', ['copy', 'stock', 'open', 'sync', 'rename', ('keep', 0), ('keep', 4096),
                                   ('keep', LAST), ('keep', LAST + 6), ('keep', len(WHOLE) - 2),
                                   ('read', INI), ('read', NEW)])
def test_a_save_that_fails_leaves_the_file_as_it_was(fw, fault):
    """A copy that can't be made, stock's writer failing, a copy that isn't on the flash, comes out empty or is a
    line short, is cut inside the last value, fails to read back, or a rename refused."""
    assert fault != ('keep', 4096) or len(WHOLE) > 4096 + 300  # a page of it, lines short
    flash = Flash(fw, {INI: WHOLE}, fault)
    assert saved(flash) == -1
    assert flash.files == {INI: WHOLE} and flash.depth == 0 and not flash.fds
    assert all(event[1] != INI for event in flash.events if event[0] == 'stock')  # never stock's truncate on the file


@pytest.mark.parametrize('whole, expected', [
    (b'[SYSSET]\nBLUETOOTH=0\n', b'[SYSSET]\nBLUETOOTH=1\n'),
    (b'[SYSSET]\n[OTHER]\nBLUETOOTH=2\n', b'[SYSSET]\nBLUETOOTH=1\n[OTHER]\nBLUETOOTH=2\n'),
    (b'[OTHER]\nBLUETOOTH=2\n', b'[OTHER]\nBLUETOOTH=2\n[SYSSET]\nBLUETOOTH=1\n'),
])
def test_a_save_needs_the_whole_value_and_every_other_setting(fw, whole, expected):
    for cut in range(len(expected)):
        flash = Flash(fw, {INI: whole}, ('keep', cut))
        assert saved(flash) == -1 and flash.files == {INI: whole}, cut
        assert not flash.fds and not flash.depth
    flash = Flash(fw, {INI: whole})
    assert saved(flash) == 0 and flash.files == {INI: expected}


@pytest.mark.parametrize('junk', [b'\n' * 400, b' \t\r\n' * 100, b'\0' * 600 + b'\n', b'\0' * 300 + b'junk\n',
                                  b'A=1\0tail\n'])
def test_a_save_drops_what_stocks_writer_does(fw, junk):
    """Blank lines and NULs in the file, however many, between two lines and at its end: stock's writer cleans
    them out, and the copy is no line short for it."""
    head = b'[SYSSET]\nBLUETOOTH=0\n'
    flash = Flash(fw, {INI: head + junk + WHOLE[len(head):] + junk[:-1]})
    assert saved(flash) == 0
    assert flash.files == {INI: WHOLE.replace(b'BLUETOOTH=0', b'BLUETOOTH=1')}


def test_a_last_line_without_its_newline_is_a_line(fw):
    """Stock's default config.ini ends "NAVHIDE=0": a copy without that line is a line short."""
    whole = b'[SYSSET]\nBLUETOOTH=0\nWHEELMODE=0\nNAVHIDE=0'
    flash = Flash(fw, {INI: whole}, ('keep', whole.rindex(b'NAVHIDE')))
    assert saved(flash) == -1 and flash.files == {INI: whole}
    flash = Flash(fw, {INI: whole})
    assert saved(flash) == 0 and flash.files == {INI: whole.replace(b'BLUETOOTH=0', b'BLUETOOTH=1')}


def test_an_empty_file_takes_a_save(fw):
    """A config.ini an earlier firmware left empty fills again from its first save, unless that comes out empty."""
    flash = Flash(fw, {INI: b''})
    assert saved(flash) == 0
    assert flash.files == {INI: b'[SYSSET]\nBLUETOOTH=1\n'}
    flash = Flash(fw, {INI: b''}, ('keep', 0))
    assert saved(flash) == -1 and flash.files == {INI: b''}


@pytest.mark.parametrize('result', [0, -1])
def test_a_file_not_there_yet_is_stocks_to_create(fw, result):
    flash = Flash(fw, {}, 'stock' if result else None)
    assert saved(flash) == result
    assert flash.events == [('stock', INI)] and flash.depth == 0
    assert flash.files == ({} if result else {INI: b'[SYSSET]\nBLUETOOTH=1\n'})


@pytest.mark.parametrize('error', [5, 13])  # EIO, EACCES
def test_an_access_error_never_hands_the_original_to_the_writer(fw, error):
    flash = Flash(fw, {INI: WHOLE}, ('keep', 20))
    flash.errno()[0] = error
    fw.mock('fw_access', lambda *_: -1)
    assert saved(flash) == -1
    assert flash.files == {INI: WHOLE} and not flash.events and flash.depth == 0


@pytest.mark.parametrize('length', [295, 296])
def test_an_existing_file_needs_room_for_the_copys_name(fw, length):
    """The copy's name is the file's and ".new" in 300 bytes: a 296-character path leaves no room for its NUL."""
    path = '/mnt/data/' + 'x' * (length - len('/mnt/data/'))
    flash = Flash(fw, {path: WHOLE})
    if length == 295:
        assert saved(flash, path) == 0 and ('rename', path + '.new', path) in flash.events
    else:
        assert saved(flash, path) == -1 and not flash.events and flash.files == {path: WHOLE}


def read_as_stock(fw, flash):
    """toolsReadConfig: the section and key in any case, the value trimmed; out left alone for a missing key."""
    def read(path, section, key, out, _default, *_):
        assert flash.depth == 1
        inside = False
        for line in flash.files.get(name(path), b'').splitlines():
            line = line.strip()
            if line.startswith(b'['):
                inside = line[1:-1].strip().lower() == C.string_at(section).lower()
            elif inside and line.split(b'=')[0].strip().lower() == C.string_at(key).lower():
                value = line.partition(b'=')[2].strip()
                C.memmove(out, value + b'\0', len(value) + 1)
                return 1
        return -1
    fw.mock('toolsReadConfig', read)


@pytest.mark.parametrize('line', [b'BLUETOOTH=1', b' bluetooth = 1 \r'])
def test_a_value_the_file_already_reads_as_is_not_written(fw, line):
    files = {INI: b'[SYSSET]\n' + line + b'\n'}
    flash = Flash(fw, files)
    read_as_stock(fw, flash)
    assert saved(flash) == 0
    assert flash.files == files and flash.events == [] and flash.depth == 0 and not flash.fds


@pytest.mark.parametrize('text, value', [(b'[SYSSET]\nBLUETOOTH=0\n', b'1'), (b'[SYSSET]\nBLUETOOTH=10\n', b'1'),
                                         (b'[OTHER]\nBLUETOOTH=1\n', b'1'), (b'[SYSSET]\n', b'1'),
                                         (b'[SYSSET]\nBLUETOOTH=\n', b''), (b'[SYSSET]\n', b''),
                                         (b'[SYSSET]\nBLUETOOTH=1\n', b'')])
def test_a_changed_missing_or_empty_value_is_written(fw, text, value):
    flash = Flash(fw, {INI: text})
    read_as_stock(fw, flash)
    assert flash.save(INI.encode(), b'SYSSET', b'BLUETOOTH', value) == 0
    assert ('rename', NEW, INI) in flash.events


def test_a_file_not_there_yet_is_stock_s_to_create(fw):
    flash = Flash(fw, {})
    read_as_stock(fw, flash)
    assert saved(flash) == 0
    assert flash.events == [('stock', INI)]
