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
    as stock's writer found it. ('open', path, mode) is a refused fopen, ('close', path, mode) a failed fclose."""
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
        fw.mock('fw_fseek', self.seek)
        fw.mock('fw_ftell', lambda f, *_: self.fds[f][1])
        fw.mock('fw_fwrite', self.append)
        fw.mock('fw_ferror', lambda f, *_: self.fault == ('read', self.fds[f][0]))
        fw.mock('fw_fclose', self.close)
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

    def open(self, path, mode, *_):
        path, mode = name(path), name(mode)
        if self.fault == ('open', path, mode):
            return 0
        if self.fault == 'open' and path.endswith('.new') or not any(
                f == path or f.startswith(path + '/') for f in self.files):
            return 0
        handle = max(self.fds, default=4) + 1
        self.fds[handle] = [path, 0, mode]
        return handle

    def close(self, f, *_):
        path, _at, mode = self.fds.pop(f)  # a failed fclose lets go of the file too
        return -(self.fault == ('close', path, mode))

    def sync(self, fd, *_):
        self.events.append(('sync', self.fds[fd][0]))
        return -(self.fault == 'sync')

    def read(self, buf, size, count, f, *_):
        path, at = self.fds[f][:2]
        data = self.files.get(path, b'')[at:at + size * count]  # a folder reads as nothing
        C.memmove(buf, data, len(data))
        self.fds[f][1] += len(data)
        return len(data) // size

    def seek(self, f, offset, whence, *_):
        assert whence == 2
        at = len(self.files[self.fds[f][0]]) + offset
        if at < 0 or self.fault == 'seek' and at == self.fds[f][1]:  # back to the end, the last byte read
            return -1
        self.fds[f][1] = at
        return 0

    def append(self, buf, size, count, f, *_):
        path = self.fds[f][0]
        assert path.endswith('.new')  # never the file itself
        if self.fault == 'append':
            return 0
        self.files[path] += C.string_at(buf, size * count)
        return count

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
    whenever it is cut off. The copy is on the flash before the rename, and the file's new name and its folder after."""
    flash = Flash(fw, {INI: WHOLE})
    assert saved(flash) == 0
    assert flash.during == {INI: WHOLE, NEW: WHOLE}
    assert flash.files == {INI: WHOLE.replace(b'BLUETOOTH=0', b'BLUETOOTH=1')}
    assert flash.events == [('copy', INI, NEW), ('stock', NEW), ('sync', NEW), ('rename', NEW, INI),
                            ('sync', INI), ('sync', '/mnt/data')]
    assert flash.depth == 0 and not flash.fds


SCROBBLE = '/mnt/mmc/.q2/data/scrobble.ini'


def test_the_card_s_scrobble_ini_is_on_the_card_under_its_name(fw):
    """FAT writes a renamed file's first cluster and size with its inode, up to half a minute later: a card pulled before
    then would hold no tokens at all, the old file replaced. The value counts as saved even if that sync fails, as the
    file reads back with it."""
    held = b'[SCROBBLE]\nTOKEN=0123-abc\nUSER=J\xc3\xb6rg\nPASSWORD=p=w\nAUTO=0'
    for fails in False, True:
        flash = Flash(fw, {SCROBBLE: held})
        renamed = []
        sync, rename = flash.sync, flash.rename
        fw.mock('fw_rename', lambda *a: renamed.append(1) or rename(*a))
        fw.mock('fw_fsync', lambda fd, *_: sync(fd) or -(fails and bool(renamed)))
        assert flash.save(SCROBBLE.encode(), b'SCROBBLE', b'AUTO', b'1') == 0
        assert flash.files == {SCROBBLE: held[:-1] + b'1\n'}
        after = flash.events[flash.events.index(('rename', SCROBBLE + '.new', SCROBBLE)) + 1:]
        assert after == [('sync', SCROBBLE), ('sync', '/mnt/mmc/.q2/data')] and not flash.fds and not flash.depth


def test_a_file_that_is_there_takes_the_copy_whatever_its_mode(fw):
    """A save goes through config.ini.new whenever access(path, F_OK) finds config.ini, whatever its mode."""
    flash = Flash(fw, {INI: WHOLE})
    fw.mock('fw_access', lambda path, mode, *_: 0 if name(path) in flash.files and not mode else -1)  # F_OK alone
    assert saved(flash) == 0 and flash.events[:2] == [('copy', INI, NEW), ('stock', NEW)]


LAST = WHOLE.rindex(b'KEY59=')  # where the file's last line starts


@pytest.mark.parametrize('fault', ['copy', 'stock', 'open', 'sync', 'rename', ('keep', 0), ('keep', 4096),
                                   ('keep', LAST), ('keep', LAST + 6), ('keep', len(WHOLE) - 2),
                                   ('read', INI), ('read', NEW), ('open', INI, 'rb'), ('open', NEW, 'rb'),
                                   ('close', INI, 'rb'), ('close', NEW, 'rb'), ('close', NEW, 'rb+')])
def test_a_save_that_fails_leaves_the_file_as_it_was(fw, fault):
    """A copy that can't be made, stock's writer failing, a copy that isn't on the flash, comes out empty or is a
    line short, is cut inside the last value, fails to read back, or a rename refused. The same goes for a file that
    can't be opened to compare the two, and for a close that fails."""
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


@pytest.mark.parametrize('section, value', [(b'S' * 254, b'1'), (b'S', b'1' * 254)])
def test_a_section_or_entry_one_byte_too_long_cannot_replace_the_file(fw, section, value):
    flash = Flash(fw, {INI: WHOLE})
    assert flash.save(INI.encode(), section, b'K', value) == -1
    assert flash.files == {INI: WHOLE} and not flash.fds and not flash.depth
    section, value = section[:253], value[:253]
    assert flash.save(INI.encode(), section, b'K', value) == 0
    assert flash.files == {INI: WHOLE + b'[' + section + b']\nK=' + value + b'\n'}


def test_a_last_line_without_its_newline_is_a_line(fw):
    """Stock's default config.ini ends "NAVHIDE=0": a copy without that line is a line short."""
    whole = b'[SYSSET]\nBLUETOOTH=0\nWHEELMODE=0\nNAVHIDE=0'
    flash = Flash(fw, {INI: whole}, ('keep', whole.rindex(b'NAVHIDE')))
    assert saved(flash) == -1 and flash.files == {INI: whole}
    flash = Flash(fw, {INI: whole})
    assert saved(flash) == 0 and flash.files == {INI: whole.replace(b'BLUETOOTH=0', b'BLUETOOTH=1') + b'\n'}


@pytest.mark.parametrize('whole, expected', [
    (b'[OTHER]\nA=1', b'[OTHER]\nA=1\n[SYSSET]\nBLUETOOTH=1\n'),  # a new section
    (b'[OTHER]\r\nA=1', b'[OTHER]\r\nA=1\n[SYSSET]\nBLUETOOTH=1\n'),
    (b'[SYSSET]\nA=1', b'[SYSSET]\nA=1\nBLUETOOTH=1\n'),  # a new key in the last section
    (b'[SYSSET]', b'[SYSSET]\nBLUETOOTH=1\n'),
    (b'[SYSSET]\nBLUETOOTH=0', b'[SYSSET]\nBLUETOOTH=1\n'),  # the last line itself
])
def test_a_save_after_a_last_line_without_its_newline(fw, whole, expected):
    """A scrobble.ini written by hand: the line stock adds doesn't run into the last one. A newline that can't be
    written fails the save and leaves the file as it was."""
    flash = Flash(fw, {INI: whole})
    assert saved(flash) == 0 and flash.files == {INI: expected}
    assert flash.depth == 0 and not flash.fds
    for fault in 'append', 'seek':
        flash = Flash(fw, {INI: whole}, fault)
        assert saved(flash) == -1 and flash.files == {INI: whole}, fault
        assert flash.depth == 0 and not flash.fds


@pytest.mark.parametrize('operation', ['fseek', 'ftell', 'fread'])
def test_a_failed_last_byte_check_stops_before_stock(fw, operation):
    flash = Flash(fw, {INI: WHOLE})
    fw.mock('fw_' + operation, lambda *_: 0 if operation == 'fread' else -1)
    assert saved(flash) == -1 and flash.files == {INI: WHOLE}
    assert flash.events == [('copy', INI, NEW)] and not flash.fds


def test_a_long_line_broken_in_two_is_refused(fw):
    """Only the file's last line may gain a newline: one 255 characters into a longer line changes its value."""
    long = b'NOTE=' + b'x' * 250
    whole = b'[OTHER]\n' + long + b'y\n[SYSSET]\nBLUETOOTH=0\n'
    flash = Flash(fw, {INI: whole})
    assert saved(flash) == 0 and flash.files == {INI: whole.replace(b'BLUETOOTH=0', b'BLUETOOTH=1')}
    flash = Flash(fw, {INI: whole})

    def split(path, *args):
        flash.stock(path, *args)
        flash.files[NEW] = flash.files[NEW].replace(long, long + b'\n')
        return 0
    fw.mock('stock_config_write_trampoline', split)
    assert saved(flash) == -1 and flash.files == {INI: whole}


@pytest.mark.parametrize('whole, line, wrong', [
    (b'[SYSSET]\nBLUETOOTH=0\nWHEELMODE=0\n', b'BLUETOOTH=1', b'BLUETOOTH=3'),
    (b'[SYSSET]\nBLUETOOTH=0\nWHEELMODE=0\n', b'WHEELMODE=0', b'WHEELMODE=1'),
    (b'[OTHER]\nA=1\n', b'[SYSSET]', b'[SYSSED]'),
    (b'[OTHER]\nA=1\n', b'BLUETOOTH=1', b'BLUETOOTH=3'),
], ids=['value', 'other setting', 'new section', 'value in a new section'])
def test_a_copy_with_one_wrong_character_is_refused(fw, whole, line, wrong):
    """The copy has all its lines, each as long as it should be, but in the file's place it would change a setting the
    user didn't touch, or lose the one being saved."""
    flash = Flash(fw, {INI: whole})
    assert saved(flash) == 0 and line in flash.files[INI]
    flash = Flash(fw, {INI: whole})

    def damage(path, *args):
        flash.stock(path, *args)
        flash.files[NEW] = flash.files[NEW].replace(line, wrong)
        return 0
    fw.mock('stock_config_write_trampoline', damage)
    assert saved(flash) == -1 and flash.files == {INI: whole}
    assert 'rename' not in [event[0] for event in flash.events] and not flash.fds and not flash.depth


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
