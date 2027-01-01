"""tools/build.py's helpers: synthetic images and UI files stand in for stock's."""
import ctypes
import gc
import hashlib
import html
import html.parser
import io
from mmap import mmap
import pathlib
import re
import runpy
import shutil
import struct
import subprocess
import tarfile
import zipfile

import pytest

import build
import ipod
import keyboards
import theme


def image(size=0x400000, base=0x400000, null=False):
    """A little MIPS ELF: one LOAD segment, at base from file offset 0x1000; null: a PT_NOTE and a final PT_NULL slot too."""
    data = bytearray(0x1000 + size)
    struct.pack_into('<I', data, 28, 52)
    struct.pack_into('<HH', data, 42, 32, 3 if null else 1)
    struct.pack_into('<8I', data, 52, 1, 0x1000, base, base, size, size, 5, 0x1000)
    if null:
        struct.pack_into('<8I', data, 84, 4, 0x1000, base, base, 32, 32, 4, 4)
    return data


NULL = (0,) * 8


def program(*rows, size=0x1000, phoff=52):
    """size bytes of ELF whose program headers, from phoff, are rows: (type, offset, vaddr, paddr, filesz, memsz, flags, align)."""
    data = bytearray(size)
    struct.pack_into('<I', data, 28, phoff)
    struct.pack_into('<HH', data, 42, 32, len(rows))
    for i, row in enumerate(rows):
        struct.pack_into('<8I', data, phoff + 32 * i, *row)
    return data


@pytest.mark.parametrize('number,tag', [(1, 'V001i'), (35, 'V00Zi'), (36, 'V010i'), (46655, 'VZZZi'), (46656, 'V001i'), (46657, 'V002i')])
def test_dev_tag(number, tag):
    assert build.dev_tag(number) == tag


def refuse_git(*args):
    raise subprocess.CalledProcessError(128, args)


def test_dev_build_counts_across_worktrees(tmp_path, monkeypatch):
    # Two worktrees of one repository share the counter, so the second's first --dev build has a new tag.
    (tmp_path/'repo.git').mkdir()
    calls = []
    monkeypatch.setattr(build, 'run', lambda *args: calls.append(args) or '../repo.git\n')  # relative, as a plain checkout's git answers
    tags = []
    for checkout in ('a', 'b', 'a'):
        (tmp_path/checkout).mkdir(exist_ok=True)
        (tmp_path/checkout/'.git').write_text('gitdir: elsewhere\n')  # a worktree's .git is a file
        monkeypatch.setattr(build, 'ROOT', tmp_path/checkout)
        tags.append(build.dev_tag(build.dev_build()))
    assert tags == ['V001i', 'V002i', 'V003i']
    assert calls[1] == ('git', '-C', tmp_path/'b', 'rev-parse', '--git-common-dir')
    assert (tmp_path/'repo.git/build-number').read_text() == '3\n'


@pytest.mark.parametrize('worktree', [True, False], ids=['worktree', 'archive'])
def test_dev_build_holds_the_lock_from_first_read_through_last_replace(tmp_path, monkeypatch, worktree):
    import fcntl
    monkeypatch.setattr(build, 'ROOT', tmp_path)
    lock = tmp_path/'.build-number.lock'
    if worktree:
        (tmp_path/'.git').write_text('gitdir: elsewhere\n')
        (tmp_path/'repo.git').mkdir()
        monkeypatch.setattr(build, 'run', lambda *_: 'repo.git\n')
        lock = tmp_path/'repo.git/build-number.lock'

    # Probe with a second open at each read and replacement, without depending on scheduling.
    def under_lock(operation):
        def checked(*args):
            with lock.open('a') as other, pytest.raises(BlockingIOError):
                fcntl.flock(other, fcntl.LOCK_EX | fcntl.LOCK_NB)
            return operation(*args)
        return checked
    for name in ('read_text', 'replace'):
        monkeypatch.setattr(pathlib.Path, name, under_lock(getattr(pathlib.Path, name)))
    assert build.dev_build() == 1
    with lock.open('a') as other:
        fcntl.flock(other, fcntl.LOCK_EX | fcntl.LOCK_NB)


@pytest.mark.parametrize('failure', ['git', 'read'])
def test_dev_build_never_resets_an_unreachable_shared_counter(tmp_path, monkeypatch, failure):
    (tmp_path/'.git').mkdir()
    shared = tmp_path/'.git/build-number'
    shared.write_text('17\n')
    monkeypatch.setattr(build, 'ROOT', tmp_path)
    monkeypatch.setattr(build, 'run', refuse_git if failure == 'git' else lambda *_: '.git\n')
    read = pathlib.Path.read_text
    def unavailable(path):
        if path == shared: raise PermissionError
        return read(path)
    monkeypatch.setattr(pathlib.Path, 'read_text', unavailable)
    with pytest.raises(subprocess.CalledProcessError if failure == 'git' else PermissionError):
        build.dev_build()
    assert read(shared) == '17\n' and not (tmp_path/'.build-number').exists()


def test_dev_build_after_an_empty_counter(tmp_path, monkeypatch):
    # A counter emptied by a power loss mid-write counts as 0, not a crash on int('').
    (tmp_path/'.build-number').write_text('')
    monkeypatch.setattr(build, 'ROOT', tmp_path)
    monkeypatch.setattr(build, 'run', refuse_git)  # a source archive: not a git checkout
    assert build.dev_build() == 1 and (tmp_path/'.build-number').read_text() == '1\n'


def test_dev_build_ignores_an_enclosing_repository(tmp_path, monkeypatch):
    # A source archive unpacked inside another repo has no .git of its own: git must not be asked.
    monkeypatch.setattr(build, 'ROOT', tmp_path)
    monkeypatch.setattr(build, 'run', lambda *args: pytest.fail('asked git'))
    assert build.dev_build() == 1 and not (tmp_path/'.git').exists()


def test_jumps():
    assert build.j(0x450000) == 0x08114000 and build.jal(0x450000) == 0x0c114000
    assert build.j(0x7) == 0x08000001 and build.jal(0x7) == 0x0c000001


def test_need():
    assert build.need(0, 'unused') == 0 and build.need(b'', 'unused') == b''  # only None fails
    with pytest.raises(ValueError, match=r'^Missing x$'):
        build.need(None, 'Missing x')
    with pytest.raises(ValueError, match=r'^Unexpected time zone UTC$'):
        build.timezone_offset('UTC')


def test_segments():
    """Each header's file offset and its eight words, unsigned: a kernel's addresses are past 2^31."""
    rows = [(1, 0x1000, 0x80000000, 0x80000000, 0x400, 0x800, 7, 0x1000), (4, 0x1100, 0x80000100, 0x80000100, 0x24, 0x24, 4, 4), NULL]
    assert build.segments(program(*rows, phoff=64)) == [(64, rows[0]), (96, rows[1]), (128, rows[2])]


def test_segments_wants_32_byte_headers():
    data = program(NULL)
    struct.pack_into('<H', data, 42, 56)  # ELF64's
    with pytest.raises(ValueError, match='^Unexpected ELF program header size$'):
        build.segments(data)


def two_loads():
    """A note whose offset disagrees with its LOAD's, a note where nothing is loaded, then two LOAD
    segments, the first with 0x800 bytes of bss."""
    return program((4, 0x300, 0x400100, 0x400100, 0x40, 0x40, 4, 4), (4, 0x340, 0x500000, 0x500000, 0x40, 0x40, 4, 4),
                   (1, 0, 0x400000, 0x400000, 0x800, 0x1000, 5, 0x1000), (1, 0x1800, 0x411800, 0x411800, 0x100, 0x200, 6, 0x1000),
                   NULL, size=0x1900)


def test_fileoff():
    data = two_loads()
    assert [build.fileoff(data, a) for a in (0x400000, 0x400100, 0x4007ff, 0x411800, 0x4118ff)] == [0, 0x100, 0x7ff, 0x1800, 0x18ff]


@pytest.mark.parametrize('address', [0x3fffff, 0x400800, 0x410fff, 0x411900, 0x500000])
def test_fileoff_refuses_what_the_file_does_not_hold(address):
    with pytest.raises(ValueError, match=f'^Unmapped address {address:x}$'):
        build.fileoff(two_loads(), address)


def sectioned(e_type=3, name=b'.pdr', kind=1, flags=0, offset=0x100, filesz=0x100, twice=False, shnum=5, shentsize=40,
              vaddr=0):
    """An ELF32 whose LOAD segment holds file offsets 0 to filesz, then sections .text, .bss (NOBITS at .pdr's offset,
    as a linker leaves it), name (0x40 bytes of 0x5a at offset; kind and flags its type and flags) and .shstrtab, named
    name as well if twice; shnum and shentsize are its header's, and vaddr the address the segment is mapped at."""
    names = b'\0.text\0.bss\0' + name + b'\0.shstrtab\0'
    data = program((1, 0, vaddr, vaddr, filesz, filesz + 0x400, 7, 0x1000), size=0x300)
    data[:6] = b'\x7fELF\1\1'  # 32-bit, little-endian
    struct.pack_into('<H', data, 16, e_type)
    data[0x80:0x100] = b'\x11' * 0x80
    data[offset:offset + 0x40] = b'\x5a' * 0x40
    data[0x140:0x140 + len(names)] = names
    struct.pack_into('<I', data, 32, 0x180)
    struct.pack_into('<HHH', data, 46, shentsize, shnum, 4)
    for i, row in enumerate([(0,) * 10, (1, 1, 6, 0x80, 0x80, 0x80, 0, 0, 4, 0), (7, 8, 3, 0x100, 0x100, 0x400, 0, 0, 16, 0),
                             (12, kind, flags, 0, offset, 0x40, 0, 0, 4, 0),
                             (12 if twice else 13 + len(name), 3, 0, 0, 0x140, len(names), 0, 0, 1, 0)]):
        struct.pack_into('<10I', data, 0x180 + 40 * i, *row)
    return bytes(data)


def test_pseudo_files_keeps_bytes_separate_from_inode_edits():
    header = (b'/ D 10 755 0 0\na R 20 644 0 0 3 0 0\nb R 20 644 0 0 2 3 0\n'
              b'link S 20 777 0 0 a\n# START OF DATA - DO NOT MODIFY\n#\n')
    image = bytearray(header + b'a\0bXY')
    metadata, files = build.pseudo_files(image)
    assert metadata == header and set(files) == {'a', 'b'}
    assert image[files['a']] == b'a\0b' and image[files['b']] == b'XY'
    stream = io.BytesIO(b'# comment\n \n' + image)
    assert build.pseudo_inodes(stream) == [line.split()[:6] for line in header.splitlines()[:4]]
    assert stream.read() == b'a\0bXY'
    with pytest.raises(ValueError, match='Missing'):
        build.pseudo_files(b'no marker')
    with pytest.raises(ValueError, match='Missing'):
        build.pseudo_inodes(io.BytesIO(b'no marker'))
    with pytest.raises(ValueError, match='Incomplete'):
        build.pseudo_inodes(io.BytesIO(header[:-2]))
    with pytest.raises(ValueError, match='Truncated pseudo file: b'):
        build.pseudo_files(image[:-1])
    with pytest.raises(ValueError, match='No stock file data'):
        build.pseudo_files(b'# START OF DATA - DO NOT MODIFY\n#\n')


@pytest.mark.parametrize('name', [b'a', b'lib', b'long-library-name'])
def test_rewrite_pseudo_moves_the_data_and_only_clears_the_pdr(tmp_path, name):
    elf = sectioned()
    header = (b'one R 1 644 0 0 3 0 0\nlib R 2 755 0 0 %d 3 0\n' % len(elf)
              + b'# START OF DATA - DO NOT MODIFY\n#\n')
    path = tmp_path/'root.pseudo'
    path.write_bytes(header + b'x\0y' + elf + b'tail')
    changed = header.replace(b'lib', name)
    with path.open('r+b') as f, mmap(f.fileno(), 0) as image:
        original, files = build.pseudo_files(image)
        build.rewrite_pseudo(image, len(original), changed, files)
    assert path.read_bytes() == changed + b'x\0y' + build.zero_pdr(elf, 'lib') + b'tail'


@pytest.mark.parametrize('data,zeroed', [(sectioned(), True), (sectioned(e_type=2), True), (sectioned(flags=1), True),
                                         (sectioned(e_type=1), False), (sectioned(name=b'.pdx'), False), (sectioned(shnum=0, shentsize=0), False),
                                         (b'\x7fELF\2\1' + sectioned()[6:], False), (b'\x89PNG\r\n\x1a\n' + bytes(56), False),
                                         (sectioned(vaddr=0x400000), True), (sectioned(offset=0x2c0), True)])
def test_zero_pdr(data, zeroed):
    # A library's or an executable's .pdr, writable or not: those 0x40 bytes alone become zeros. A kernel module, no .pdr,
    # no section headers, an ELF64, not an ELF: as it is. A LOAD segment mapped at 0x400000 holds its file bytes, not its
    # addresses, so the .pdr after them is zeroed; so is one that ends the file
    at = data.find(b'\x5a' * 0x40)  # the .pdr's bytes, wherever sectioned() put them
    assert build.zero_pdr(data, 'x') == (data[:at] + bytes(0x40) + data[at + 0x40:] if zeroed else data)


@pytest.mark.parametrize('data,message', [*((d, r'\.pdr is not a section of its own outside every segment') for d in (
    sectioned(filesz=0x120), sectioned(flags=2), sectioned(kind=8), sectioned(offset=0x140), sectioned(offset=0x180),
    sectioned(offset=0x34), sectioned(twice=True), sectioned(offset=0x2e0)[:0x300], sectioned(offset=0x1a8),
    sectioned(vaddr=0x400000, filesz=0x120))),
    (sectioned(shentsize=56), 'unexpected ELF section header size')])
def test_zero_pdr_refuses_anything_but_a_pdr_of_its_own_outside_every_segment(data, message):
    # Inside the LOAD segment, allocated, NOBITS, over .shstrtab, the section headers or the program headers, a second
    # .pdr, past the file's end, over a later section header, inside a LOAD segment mapped at another address than its
    # file offset; section headers of another size: the build stops
    with pytest.raises(ValueError, match=rf'^x: {message}$'):
        build.zero_pdr(data, 'x')


# Stock's shape: sections of KEY=value lines. Only a key's own line counts, not one whose
# name ends or starts with the key's.
RESET_CONFIG = (b'[SYSTEM]\nLANGUAGE=1\nCOVERMODE=1\nXCOVERMODE=1\nSTANDBYMODE=1\nSTANDBYMODE2=1\n'
                b'SAVEPOWERMODE=0\nXSAVEPOWERMODE=0\n'
                b'[PLAY]\nWHEELMODE=1\nPLAYMODE=1\nNAVHIDE=0')


def test_default_config():
    # Auto-shutdown starts at 10 minutes. Enlarged Album Art, Standby and the Wheel Function start off.
    assert build.default_config(RESET_CONFIG) == (b'[SYSTEM]\nLANGUAGE=1\nCOVERMODE=0\nXCOVERMODE=1\nSTANDBYMODE=0\nSTANDBYMODE2=1\n'
                                                  b'SAVEPOWERMODE=4\nXSAVEPOWERMODE=0\n'
                                                  b'[PLAY]\nWHEELMODE=0\nPLAYMODE=1\nNAVHIDE=0')


@pytest.mark.parametrize('setting', [b'COVERMODE=1', b'STANDBYMODE=1', b'WHEELMODE=1', b'SAVEPOWERMODE=0'])
@pytest.mark.parametrize('wrong', ['gone', 'changed', 'twice'])
def test_default_config_requires_each_stock_setting_once(setting, wrong):
    line = b'\n%s\n' % setting
    replacement = {'gone': b'\n', 'changed': b'\n%s2\n' % setting[:-1], 'twice': line + line[1:]}[wrong]
    config = RESET_CONFIG.replace(line, replacement)
    assert config != RESET_CONFIG
    with pytest.raises(ValueError, match=r'^Unexpected default config\.ini$'):
        build.default_config(config)


def appendable(size=0x10001):
    """A LOAD from offset 0 (its paddr 0, as some linkers leave it), a dynamic segment inside it, and the final PT_NULL slot."""
    return program((1, 0, 0x400000, 0, 0x800, 0x1000, 5, 0x1000), (2, 0x700, 0x400700, 0x400700, 0x80, 0x80, 6, 4), NULL, size=size)


def test_append_payload():
    data = appendable()
    before = bytes(data)
    build.append_payload(data, b'\x11' * 6, 0x401001, 'x')
    assert struct.unpack_from('<8I', data, 52 + 64) == (1, 0x20000, 0x401001, 0x401001, 6, 6, 5, 0x10000)
    assert data[:52 + 64] == before[:52 + 64] and data[52 + 96:0x10001] == before[52 + 96:]
    assert data[0x10001:] == bytes(0x20000 - 0x10001) + b'\x11' * 6


def test_append_payload_on_a_64k_boundary_pads_nothing():
    data = appendable(0x20000)
    build.append_payload(data, b'\x22' * 4, 0x500000, 'x')
    assert len(data) == 0x20004 and data[0x20000:] == b'\x22' * 4
    assert struct.unpack_from('<2I', data, 52 + 64) == (1, 0x20000)


@pytest.mark.parametrize('base', [0x400800, 0x401000])
def test_append_payload_refuses_an_overlap(base):
    with pytest.raises(ValueError, match='^x: payload mapping overlaps$'):
        build.append_payload(appendable(), b'', base, 'x')


@pytest.mark.parametrize('rows', [[(1, 0, 0x400000, 0, 0x800, 0x1000, 5, 0x1000), NULL, (2, 0x700, 0x400700, 0x400700, 0x80, 0x80, 6, 4)],
                                  [(1, 0, 0x400000, 0, 0x800, 0x1000, 5, 0x1000), NULL, NULL],
                                  [(1, 0, 0x400000, 0, 0x800, 0x1000, 5, 0x1000)]])
def test_append_payload_wants_one_final_null_slot(rows):
    with pytest.raises(ValueError, match='^x: no final PT_NULL slot$'):
        build.append_payload(program(*rows), b'', 0x500000, 'x')


LOAD, NOTE, STACK = (1, 0, 0x400000, 0, 0x800, 0x1000, 5, 0x1000), (4, 0x100, 0x400100, 0, 0x20, 0x20, 4, 4), (0x6474e551, 0, 0, 0, 0, 0, 6, 16)


def test_append_payload_keeps_its_state_out_of_its_code():
    """Code nothing writes, then state nothing runs: two LOADs, in address order as the kernel wants them, for the last
    slot and PT_NOTE's; the other headers stay as they were, in their order."""
    data = program(LOAD, NOTE, STACK, NULL, size=0x10001)
    before = bytes(data)
    build.append_payload(data, b'\x11' * 6, 0x500000, 'x', (0x510000, b'\x22' * 3, 0x30))
    assert [row for _, row in build.segments(data)] == [
        LOAD, STACK, (1, 0x20000, 0x500000, 0x500000, 6, 6, 5, 0x10000), (1, 0x30000, 0x510000, 0x510000, 3, 0x30, 6, 0x10000)]
    assert data[:52] == before[:52] and data[52 + 128:0x10001] == before[52 + 128:]
    assert data[0x20000:] == b'\x11' * 6 + bytes(0x10000 - 6) + b'\x22' * 3


@pytest.mark.parametrize('rows', [[LOAD, STACK, NULL], [LOAD, NOTE, NOTE, NULL]])
def test_append_payload_wants_one_note_to_put_its_state_in(rows):
    with pytest.raises(ValueError, match='^x: no single PT_NOTE to replace$'):
        build.append_payload(program(*rows), b'', 0x500000, 'x', (0x510000, b'', 4))


@pytest.mark.parametrize('size, at, refused', [(0x10000, 0x510000, False), (0x10001, 0x510000, True), (4, 0x510800, True)])
def test_append_payload_wants_its_state_past_the_code_on_pages_of_its_own(size, at, refused):
    if refused:
        with pytest.raises(ValueError, match='^x: state not on a 64 KB boundary past its payload$'):
            build.append_payload(program(LOAD, NOTE, NULL), bytes(size), 0x500000, 'x', (at, b'', 4))
    else:
        build.append_payload(program(LOAD, NOTE, NULL), bytes(size), 0x500000, 'x', (at, b'', 4))


@pytest.mark.parametrize('size,refused', [(build.SCRATCH - build.BASE - 1, False), (build.SCRATCH - build.BASE, False),
                                          (build.SCRATCH - build.BASE + 1, True)])
def test_check_layout_payload_may_reach_its_scratch_page(size, refused):
    # The payload occupies [BASE, BASE+size): ending exactly at SCRATCH is accepted, one byte more refused
    ps = {'__scratch_start': build.SCRATCH, '__scratch_end': build.SCRATCH}
    if refused:
        with pytest.raises(ValueError, match='^Payload overlaps its scratch page$'):
            build.check_layout(bytes(size), ps)
    else:
        build.check_layout(bytes(size), ps)


@pytest.mark.parametrize('end,refused', [(build.SCRATCH + 0x40000, False), (build.SCRATCH + 0x40001, True)])
def test_check_layout_scratch_state_may_fill_256_kb(end, refused):
    # Scratch state of exactly 256 KB is accepted, one byte more refused
    ps = {'__scratch_start': build.SCRATCH, '__scratch_end': end}
    if refused:
        with pytest.raises(ValueError, match='^Scratch state exceeds its 256 KB$'):
            build.check_layout(b'', ps)
    else:
        build.check_layout(b'', ps)


def test_check_layout_wants_the_scratch_state_at_its_page():
    # A link that put the scratch state anywhere but SCRATCH is refused
    with pytest.raises(ValueError, match='^Scratch state moved$'):
        build.check_layout(b'', {'__scratch_start': build.SCRATCH + 4, '__scratch_end': build.SCRATCH + 4})


STOCK_ROOTFS = 50_688_000  # V1.39's rootfs.squashfs as packaged


@pytest.mark.parametrize('size,message', [
    (STOCK_ROOTFS - 524_288, None),
    (STOCK_ROOTFS - 524_287, r'leaves 524,287 bytes of stock size free, 1 short of ROOTFS_FREE_MIN \(524,288\)'),
    (STOCK_ROOTFS, r'leaves 0 bytes of stock size free, 524,288 short of ROOTFS_FREE_MIN \(524,288\)'),
    (STOCK_ROOTFS + 1, 'exceeds stock size')])
def test_check_rootfs_size_keeps_512_kib_of_stock_size_free(size, message):
    # Exactly ROOTFS_FREE_MIN left is accepted, one byte less refused; over stock's size refused as before the floor
    if message:
        with pytest.raises(ValueError, match=rf'^Repacked rootfs {message}$'):
            build.check_rootfs_size(size, STOCK_ROOTFS)
    else:
        build.check_rootfs_size(size, STOCK_ROOTFS)


@pytest.mark.parametrize('label,minutes', [('GMT+0 London', 0), ('GMT-3:30 St. John\'s', -210), ('GMT+12:45 Chatham', 765),
                                           ('GMT-12 Baker Island', -720), ('GMT+5:30 Kolkata', 330)])
def test_timezone_offset(label, minutes):
    assert build.timezone_offset(label) == minutes


def test_instruction_guard_checks_the_whole_sequence_including_the_delay_slot():
    demo = image(size=64)
    start = 0x400008
    words = (0x8f99f69c, 0x0320f809, 0x8ea40000)
    offset = build.fileoff(demo, start)
    struct.pack_into('<3I', demo, offset, *words)
    build.check_words(demo, start, words, 'queue size')
    for i in range(len(words)):
        demo[offset + 4*i] ^= 1
        with pytest.raises(ValueError, match='^0x400008: unexpected queue size$'):
            build.check_words(demo, start, words, 'queue size')
        demo[offset + 4*i] ^= 1


def test_filter_page_keeps_the_four_keys_and_accepts_nos_at_boot():
    demo = image()
    start = build.fileoff(demo, 0x781f20)
    with pytest.raises(ValueError, match='Unexpected DAC filter labels'):
        build.patch_filter_page(demo)
    keys = [b'filter_fast', b'filter_slow', b'filter_delayfast', b'filter_delayslow']
    demo[start:start + 256] = b''.join(k.ljust(64, b'\0') for k in keys)
    sites = (0x4ba7c4, 0x4baea0, 0x4ba568, 0x4ba610, 0x507e80)
    for addr, old in zip(sites, (0x00122980, 0x24020004, 0x2e030004, 0x24020004, 0x2c440004)):
        struct.pack_into('<I', demo, build.fileoff(demo, addr), old)
    build.patch_filter_page(demo)
    assert demo[start:start + 256] == b''.join(k.ljust(32, b'\0') for k in [*keys, b'NOS']).ljust(256, b'\0')
    assert [struct.unpack_from('<I', demo, build.fileoff(demo, a))[0] for a in sites] == [
        0x00122940, 0x24020005, 0x2e030005, 0x24020005, 0x2c440005]


def test_deque_reads_fit_their_two_stock_functions(monkeypatch):
    raw = b'x' * 0x40000
    with pytest.raises(ValueError, match='Unexpected libcstl'):
        build.patch_deque(raw)
    monkeypatch.setattr(build, 'sha', lambda _: '91d6c02ceb93bea8eb1a7e980668223bdb89e8eadfb19ea15fb0b0ad73ae615a')
    def assembled(src, base):
        assert src == 'deque'
        return size + at, {'deque_at': base + len(size)}
    monkeypatch.setattr(build, 'assemble', assembled)
    size, at = b's' * 144, b'a' * 184
    assert build.patch_deque(raw) == raw[:0x391f4] + size + raw[0x39284:0x3ab04] + at + raw[0x3abbc:]
    for size, at in ((b's' * 148, b'a' * 4), (b's' * 4, b'a' * 188), (b'', b'a' * 4)):
        with pytest.raises(ValueError, match='Deque patch exceeds its slot'):
            build.patch_deque(raw)


def test_pressure_filter_requires_the_exact_stock_library(monkeypatch):
    raw = bytes(0x1000)
    with pytest.raises(ValueError, match='Unexpected tslib pressure filter'):
        build.patch_pthres(raw)
    monkeypatch.setattr(build, 'sha', lambda _: 'ff1d42f0f25ce1b0ea17d4bad93c21f00a765e85e6877207b02837c9b6692055')
    patched = build.patch_pthres(raw)
    assert len(patched) == len(raw)
    assert struct.unpack_from('<I', patched, 0x968)[0] == 0x24040024  # allocate 36 bytes per reader


@pytest.mark.parametrize('path', build.SYNCLINK_LIBRARIES)
def test_a_synclink_library_is_the_known_one_and_only_its_words_change(monkeypatch, path):
    words = build.SYNCLINK_LIBRARIES[path][1]
    raw = program((1, 0, 0, 0, 0x20000, 0x20000, 5, 0x1000), size=0x20000)
    expected = raw.copy()
    for at, old, new in words:
        struct.pack_into('<I', raw, at, old), struct.pack_into('<I', expected, at, new)
    with pytest.raises(ValueError, match=f'^Unexpected {path}$'):
        build.patch_synclink(bytes(raw), path)
    monkeypatch.setitem(build.SYNCLINK_LIBRARIES, path, (build.sha(raw), words))
    assert build.patch_synclink(bytes(raw), path) == bytes(expected)
    raw[words[-1][0]] ^= 1
    monkeypatch.setitem(build.SYNCLINK_LIBRARIES, path, (build.sha(raw), words))
    with pytest.raises(ValueError):
        build.patch_synclink(bytes(raw), path)


def test_dac_boost_off_requires_both_stock_output_levels():
    module = bytearray(0x3000)
    for at in (0x2ee0, 0x2fe8):
        with pytest.raises(ValueError, match='Unexpected CS43131 output level'):
            build.dac_no_boost(module)
        struct.pack_into('<2I', module, at-4, 0x80000, 0x31)
    quiet = build.dac_no_boost(module)
    assert module[0x2ee0] == module[0x2fe8] == 0x31
    assert quiet[0x2ee0] == quiet[0x2fe8] == 0x30


def test_dac_filter_refuses_an_unknown_module_or_a_function_that_would_not_fit(monkeypatch):
    raw = bytes(0x8000)
    with pytest.raises(ValueError, match='Unexpected CS43131 module'):
        build.patch_dac_filter(raw)
    monkeypatch.setattr(build, 'sha', lambda _: '43c95bb3f92e07f9461007b5de3b304fe3670025bbe6c2226d18864b3d3101f5')
    monkeypatch.setattr(build, 'assemble', lambda *_: (bytes(0x115), {}))
    with pytest.raises(ValueError, match='DAC filter exceeds its slot'):
        build.patch_dac_filter(raw)
    labels = {k: 0x10000 + 8 * i for i, k in enumerate(('state', 'delay', 'filters', 'writer'))}
    monkeypatch.setattr(build, 'assemble', lambda *_: (b'code', labels))
    patched = build.patch_dac_filter(raw)
    assert len(patched) == len(raw) and patched[0x135c:0x1360] == b'code'
    assert struct.unpack_from('<4I', patched, 0x6294) == (0x12ec, 0x1205, 0x12f0, 0x1206)
    assert struct.unpack_from('<4I', patched, 0x6a3c) == (0x38, 0x1205, 0x40, 0x1206)


def test_airplay_items_requires_the_stock_receiver_and_fits_in_its_loop(monkeypatch):
    raw = b'\xff' * 0x6000
    with pytest.raises(ValueError, match='Unexpected AirPlay receiver'):
        build.patch_airplay_items(raw)
    monkeypatch.setattr(build, 'sha', lambda _: '9c8a98d65fd07467f5ded4c5a9b17146cd7299ad21c1a06137c6728eb960dc89')
    monkeypatch.setattr(build, 'airplay_words', lambda raw, words, purpose: raw)
    monkeypatch.setattr(build, 'assemble', lambda *a: (bytes(0x84), {}))
    with pytest.raises(ValueError, match='AirPlay item patch exceeds its slot'):
        build.patch_airplay_items(raw)
    monkeypatch.setattr(build, 'assemble', lambda *a: (repr(a).encode().ljust(0x80), {}))
    code = repr(('airplay_items', 0x405010, '-DBASE=0x405010')).encode().ljust(0x80)
    assert build.patch_airplay_items(raw) == b'\xff' * 0x5010 + code + b'\xff' * (0x6000 - 0x5090)
    monkeypatch.setattr(build, 'assemble', lambda *_: (b'code', {}))
    assert build.patch_airplay_items(raw)[0x500f:0x5091] == b'\xffcode' + bytes(0x7c) + b'\xff'


def test_msc_remove_requires_the_stock_module_and_fits_before_the_irq_path(monkeypatch):
    raw = b'\xff' * 0xa000
    with pytest.raises(ValueError, match='Unexpected SD slot module'):
        build.patch_msc_remove(raw)
    monkeypatch.setattr(build, 'sha', lambda _: 'f251ccd853ca737cfb36c23ddf787fe6209e9545ce2e7bfdd33f8fa8ece30faf')
    monkeypatch.setattr(build, 'assemble', lambda *_: (bytes(0x6c), {}))
    with pytest.raises(ValueError, match='SD slot patch exceeds its slot'):
        build.patch_msc_remove(raw)
    monkeypatch.setattr(build, 'assemble', lambda *_: (b'code', dict(free_hi=0x10040)))
    patched = build.patch_msc_remove(raw)
    assert len(patched) == len(raw) and patched[0x2ef:0x2f8] == b'\xffcode' + bytes(4) and patched[0x357:0x359] == b'\0\xff'
    assert struct.unpack_from('<4I', patched, 0x88d8) == (0x2c0, 0x17005, 0x2c4, 0x17006)
    assert patched[0x88e8:0x8919] == bytes(0x30) + b'\xff'


def test_aic_clocks_require_the_stock_module_and_layout(monkeypatch):
    raw = bytes(0x6800)
    with pytest.raises(ValueError, match='Unexpected AIC module'):
        build.patch_aic_clocks(raw)
    monkeypatch.setattr(build, 'sha', lambda _: '97b141982aa39a0551aa0505cbf041ab4001d4a136bc3b5637ca11a1292d591c')
    monkeypatch.setattr(build, 'assemble', lambda *_: (bytes(0x1508), {}))
    with pytest.raises(ValueError, match='Unexpected AIC clock patch size'):
        build.patch_aic_clocks(raw)
    labels = dict(prepare=0x1146c, enable=0x11484, undo=0x114cc)
    monkeypatch.setattr(build, 'assemble', lambda *_: (b'x' * 0x1504, labels))
    patched = build.patch_aic_clocks(raw)
    assert len(patched) == len(raw)
    assert patched[0x70+0x5a4:0x70+0x5cc] == bytes(0x28)
    assert struct.unpack_from('<4I', patched, 0x55c0) == (0x146c, 0x9205, 0x1470, 0x9206)


def zones():
    demo = image()
    start = build.fileoff(demo, 0x782f90)
    labels = [b'timedate_auto', *[f'stock{i}'.encode() for i in range(26)], b'timezone_gmt+12']
    demo[start:start + 28 * 64] = b''.join(l.ljust(64, b'\0') for l in labels)
    for address, old in ((0x4c1d48, 0x00102980), (0x4c2048, 0x2402001c), (0x4c2564, 0x2402001c), (0x508998, 0x2c43001b)):
        struct.pack_into('<I', demo, build.fileoff(demo, address), old)
    return demo, start


def test_patch_timezones():
    demo, start = zones()
    build.patch_timezones(demo)
    table = demo[start:start + 28 * 64]
    rows = [table[i:i + 32].split(b'\0')[0] for i in range(0, 32 * (len(build.TIMEZONES) + 1), 32)]
    assert rows == [b'timedate_auto', *[z[0].encode() for z in build.TIMEZONES]]
    assert table[32 * (len(build.TIMEZONES) + 1):] == bytes(len(table) - 32 * (len(build.TIMEZONES) + 1))
    count = len(build.TIMEZONES) + 1
    assert [struct.unpack_from('<I', demo, build.fileoff(demo, a))[0] for a in (0x4c1d48, 0x4c2048, 0x4c2564, 0x508998)] == [
        0x00102940, 0x24020000 | count, 0x24020000 | (count - 1), 0x2c430000 | (count - 1)]
    assert len(demo) == len(zones()[0])


@pytest.mark.parametrize('offset,value', [(0, b'x'), (27 * 64, b'x')])
def test_patch_timezones_wants_stock_labels(offset, value):
    demo, start = zones()
    demo[start + offset:start + offset + 64] = value.ljust(64, b'\0')
    with pytest.raises(ValueError, match='^Unexpected timezone labels$'):
        build.patch_timezones(demo)


def test_patch_timezones_table_must_fit(monkeypatch):
    demo, _ = zones()
    monkeypatch.setattr(build, 'TIMEZONES', build.TIMEZONES * 2)
    with pytest.raises(ValueError, match='^Timezone labels exceed stock table$'):
        build.patch_timezones(demo)


def test_patch_timezones_table_may_fill_up(monkeypatch):
    demo, start = zones()
    monkeypatch.setattr(build, 'TIMEZONES', build.TIMEZONES[:1] * 55)
    build.patch_timezones(demo)
    assert demo[start + 55 * 32:start + 55 * 32 + 8] == build.TIMEZONES[0][0].encode()[:8]
    demo, _ = zones()
    monkeypatch.setattr(build, 'TIMEZONES', build.TIMEZONES[:1] * 56)
    with pytest.raises(ValueError, match='^Timezone labels exceed stock table$'):
        build.patch_timezones(demo)


def test_patch_timezones_counts_are_fields_of_the_word(monkeypatch):
    demo, _ = zones()
    monkeypatch.setattr(build, 'TIMEZONES', build.TIMEZONES[:2])
    build.patch_timezones(demo)
    assert [struct.unpack_from('<I', demo, build.fileoff(demo, a))[0] for a in (0x4c2048, 0x4c2564, 0x508998)] == [0x24020003, 0x24020002, 0x2c430002]


def test_patch_timezones_label_must_fit(monkeypatch):
    demo, _ = zones()
    monkeypatch.setattr(build, 'TIMEZONES', (('x' * 32, 'UTC'),))
    with pytest.raises(ValueError, match='^Timezone labels exceed stock table$'):
        build.patch_timezones(demo)


def test_patch_timezones_longest_label_fits(monkeypatch):
    demo, start = zones()
    monkeypatch.setattr(build, 'TIMEZONES', (('x' * 31, 'UTC'),))
    build.patch_timezones(demo)
    assert demo[start + 32:start + 63] == b'x' * 31 and demo[start + 63] == 0


@pytest.mark.parametrize('address', [0x4c1d48, 0x4c2048, 0x4c2564, 0x508998])
def test_patch_timezones_wants_stock_code(address):
    demo, _ = zones()
    struct.pack_into('<I', demo, build.fileoff(demo, address), 0)
    with pytest.raises(ValueError, match=f'^Unexpected timezone code at {address:x}$'):
        build.patch_timezones(demo)


@pytest.mark.parametrize('path', sorted(build.WEB))
def test_patch_web(path):
    text = 'head\n' + '\n'.join(old for old, _ in build.WEB[path]) + '\ntail'
    out = build.patch_web(path, text.encode()).decode()
    assert out == 'head\n' + '\n'.join(new for _, new in build.WEB[path]) + '\ntail' or all(new in out for _, new in build.WEB[path])
    assert out.startswith('head\n') and out.endswith('\ntail')


def test_patch_web_index_blanks_a_framed_page():
    out = build.patch_web('usr/share/web/index.html', ''.join(old for old, _ in build.WEB['usr/share/web/index.html']).encode()).decode()
    assert '<meta charset="utf-8"><script>if(top!==self){stop();document.documentElement.remove()}</script>' in out


NAMES = ['Music', 'R&B', 'A&amp;B', '<b>x</b>', '<img src=x>', '"Heroes" (1977)', "it's", '\'"><i>', '中文 ё 🎧', '100% &lt;']


class Crumbs(html.parser.HTMLParser):
    """The breadcrumb as a browser reads it: its tags, each folder's data-path, and each text."""
    def __init__(self, text):
        super().__init__()
        self.tags, self.paths, self.texts = [], [], []
        self.feed(text)
        self.close()

    def handle_starttag(self, tag, attrs):
        self.tags.append(tag)
        self.paths += [v for k, v in attrs if k == 'data-path']

    def handle_data(self, data):
        self.texts.append(data)


def joined(line, names):
    """What a line of index.js that joins strings with + makes: names holds its variables' values."""
    out = ''
    for part in line.split(' + '):
        encoded = re.fullmatch(r'tmpl\.encode\((.+)\)', part)  # blueimp's, which escapes < > & " and '
        out += part[1:-1] if part[0] == "'" == part[-1] else html.escape(names[encoded[1]]) if encoded else names[part]
    return out


@pytest.mark.parametrize('name', NAMES)
def test_a_folder_s_name_is_text_in_the_transfer_page_s_breadcrumb(name):
    """Whatever a folder is called, its name shows as it is, its link holds its path, and it adds no element to the page."""
    link, last = (new for old, new in build.WEB['usr/share/web/js/index.js'] if old.startswith("'<li ") and 'components' in old)
    crumbs = Crumbs(joined(link, {'subpath': '/Top/', 'components[i]': 'Top'}) + joined(link, {'subpath': f'/Top/{name}/', 'components[i]': name})
                    + joined(last, {'components[components.length - 1]': name}))
    assert crumbs.tags == ['li', 'a', 'li', 'a', 'li']
    assert crumbs.paths == ['/Top/', f'/Top/{name}/'] and crumbs.texts == ['Top', name, name]


def test_patch_web_replaces_every_occurrence(monkeypatch):
    monkeypatch.setitem(build.WEB, 'x', [('a', 'b')])
    assert build.patch_web('x', b'a a') == b'b b'


def test_patch_web_wants_every_string(monkeypatch):
    monkeypatch.setitem(build.WEB, 'x', [('a', 'b'), ('expected text in this page and far more than the message keeps', 'c')])
    with pytest.raises(ValueError) as e:
        build.patch_web('x', b'a')
    assert str(e.value) == f"Unexpected x: {'expected text in this page and far more than the message keeps'[:40]!r}"


def test_patch_web_leaves_no_chinese(monkeypatch):
    monkeypatch.setitem(build.WEB, 'x', [('a', 'b')])
    for text in ('a 中'.encode(), 'a 　'.encode(), 'a ＀'.encode(), 'a ￯'.encode(), 'a 鿿'.encode()):
        with pytest.raises(ValueError, match='^Chinese left in x$'):
            build.patch_web('x', text)


def ui(*children, name='root', **props):
    return ['window', [0, 0, 375, 320], {'name': name, **props}, list(children)]


def label(text, **props):
    return ['label', [1, 2, 3, 4], {'text': text, **props}, []]


def texts(data):
    return [n[2].get('text') for n in ipod.walk(ipod.decode(data))][1:]


def test_english_ui_shared_table():
    data = ipod.encode(ui(label('文件夹'), label('plain'), label('取消'), ['view', [0, 0, 1, 1], {}, []]))
    assert texts(build.english_ui('home_page.bin', data)) == ['Folder', 'plain', 'Cancel', None]
    assert [n[2].get('tr_text') for n in ipod.walk(ipod.decode(build.english_ui('home_page.bin', data)))][1:] == [
        'Folder', None, 'Cancel', None]  # a language pack's line for each English it wrote


def test_english_ui_per_asset_wins():
    data = ipod.encode(ui(label('专辑'), label('风格'), label('歌手')))
    assert texts(build.english_ui('dialog/search_dialog.bin', data)) == ['Albums', 'Genres', 'Artists']
    assert texts(build.english_ui('other.bin', data)) == ['Album', 'Genre', 'Artists']


def test_english_ui_key_test_page():
    assert texts(build.english_ui('testmode/test_key.bin', ipod.encode(ui(label('中'))))) == ['Centre']


def test_english_ui_about_page_keeps_polish():
    data = ipod.encode(ui(label('a，b'), label('plain')))
    assert texts(build.english_ui('systemset/screensaver_about.bin', data)) == ['a, b', 'plain']


def test_english_ui_about_page_refuses_real_chinese():
    with pytest.raises(ValueError, match=r'^Chinese left in systemset/screensaver_about.bin$'):
        build.english_ui('systemset/screensaver_about.bin', ipod.encode(ui(label('文件夹'))))


def test_english_ui_unknown_text_stops_the_build():
    with pytest.raises(KeyError):
        build.english_ui('home_page.bin', ipod.encode(ui(label('未知'))))


# Stock's kb_default_t9 as V1.39 ships it: each page's keys (an image key by its bg_image, a key whose label isn't
# its name past opt: as name and label), its rows' geometry and the props t9_layout reads. build.T9_STOCK holds
# these keys' names and labels, so a key here that isn't stock's fails every test that builds it.
STOCK_T9 = {
    'lower': (('page:symnum', '123'), 'opt:@?%', 'opt:abc', 'opt:def', 'keyboard_del', ('page:chinese', 'EN'),
              'opt:ghi', 'opt:jkl', 'opt:mno', 'keyboard_lower', ('page:symbol', 'sym'), 'opt:pqrs', 'opt:tuv',
              'opt:wxyz', 'keyboard_enter', '_', '.', 'keyboard_space'),
    'upper': (('page:symnum', '123'), 'opt:@?%', 'opt:ABC', 'opt:DEF', 'keyboard_del', ('page:chinese', 'EN'),
              'opt:GHI', 'opt:JKL', 'opt:MNO', 'keyboard_upper', ('page:symnum', 'sym'), 'opt:PQRS', 'opt:TUV',
              'opt:WXYZ', 'keyboard_enter', '_', '.', 'keyboard_space'),
    'symnum': ('opt:+-', '1', '2', '3', 'keyboard_del', 'opt:*/', '4', '5', '6', '0', '.', '7', '8', '9',
               'keyboard_enter', ('page:lower', 'abc'), ('page:symbol', 'sym'), 'keyboard_space'),
    'symbol': ('opt:<=>', 'opt:()|', 'opt:[]_', 'opt:{}~', 'keyboard_del', 'opt:!?%', ('opt:\\*/', '\\&*/'), 'opt:《》',
               'opt:$@#', 'opt:.,', 'opt:^"', "opt:'`", 'opt:+-', 'opt::;', 'keyboard_enter', ('page:lower', 'abc'),
               ('page:symnum', '123'), 'keyboard_space'),
    'chinese': (('page:symnum', '123'), 'opt:@?%', ('key:2', 'ABC'), ('key:3', 'DEF'), 'keyboard_del',
                ('page:lower', '中'), ('key:4', 'GHI'), ('key:5', 'JKL'), ('key:6', 'MNO'), 'keyboard_lower',
                ('page:symnum', 'sym'), ('key:7', 'PQRS'), ('key:8', 'TUV'), ('key:9', 'WXYZ'), 'keyboard_enter', '_',
                '.', 'keyboard_space'),
}
IMAGE_NAMES = {'keyboard_del': 'key:backspace', 'keyboard_lower': 'page:upper', 'keyboard_upper': 'page:lower',
               'keyboard_enter': 'action', 'keyboard_space': 'space'}


def stock_t9():
    def button(spec, w=0):
        if spec in IMAGE_NAMES:
            props = {'style': 's_btn_kb_item', 'name': IMAGE_NAMES[spec], 'style:normal:bg_image': spec,
                     'style:pressed:bg_image': spec + '_down'}
        else:
            name, text = spec if isinstance(spec, tuple) else (spec, spec.removeprefix('opt:'))
            props = {'name': name, 'style': 's_btn_kb_item', 'text': text}
        return ['button', [0, 0, w, 0], props, []]

    def page(name, keys):
        rows = [['view', [0, 4 + 54 * i, 375, 50], {'children_layout': 'default(c=5,r=1,xm=6,s=5)'},
                 [button(k) for k in keys[5 * i:5 * i + 5]]] for i in range(3)]
        rows.append(['view', [55, 166, 266, 50], {'children_layout': 'default(r=1,c=0,s=5)'},
                     [button(k, w) for k, w in zip(keys[15:], (68, 68, 120))]])
        return ['clip_view', [0, 0, 100, 100], {'name': name, **({'lang': 'zh_cn'} if name == 'chinese' else {})}, rows]

    return ['keyboard', [0, 60, 100, 260], {'name': 'kb_default_t9'},
            [['candidates', [10, 0, 355, 40], {'name': 'candidates'}, []],
             ['pages', [0, 40, 100, 221], {'self_layout': 'default(x=0,y=40,w=100%,h=221)', 'name': 'panel'},
              [page(name, keys) for name, keys in STOCK_T9.items()]]]]


def t9_pages(root):
    return {page[2]['name']: page[3] for page in root[3][1][3]}


def key_names(rows):
    return [b[2]['name'] for row in rows for b in row[3]]


def typed(rows):
    """What a page's keys type, as stock's keyboard types them: an opt: key each character of its label, a key named
    by one character that one."""
    return {c for row in rows for b in row[3] for c in (b[2].get('text', '') if b[2]['name'].startswith('opt:') else
                                                         b[2]['name'] if len(b[2]['name']) == 1 else '')}


def test_t9_pages_are_four_keys_wide_over_stocks_inset_row():
    assert list(t9_pages(build.t9_layout(stock_t9()))) == list(build.T9_PAGES)  # kana is opt-in
    root = ipod.decode(build.english_ui('kb_default_t9.bin', ipod.encode(stock_t9())))
    pages = t9_pages(root)
    assert key_names(pages['lower']) == ['opt:.@_-', 'opt:abc', 'opt:def', 'key:backspace', 'opt:ghi', 'opt:jkl',
                                         'opt:mno', 'page:upper', 'opt:pqrs', 'opt:tuv', 'opt:wxyz', 'action',
                                         'page:symbol', 'page:symnum', 'space']
    # the arrow, the capitals' one case key: language.c's; stock's capitals' sym opened 123
    assert key_names(pages['upper']) == ['opt:.@_-', 'opt:ABC', 'opt:DEF', 'key:backspace', 'opt:GHI', 'opt:JKL',
                                         'opt:MNO', 'page:lower', 'opt:PQRS', 'opt:TUV', 'opt:WXYZ', 'action',
                                         'page:symbol', 'page:symnum', 'space']
    assert key_names(pages['symnum']) == ['1', '2', '3', 'key:backspace', '4', '5', '6', '0', '7', '8', '9', 'action',
                                          '.', 'page:lower', 'space']
    assert key_names(pages['symbol']) == ['opt:<=>', 'opt:()|', 'opt:[]_', 'opt:{}~', 'key:backspace', 'opt:!?%',
                                          'opt:\\&*/', 'opt:«»', 'opt:$@#', 'opt:.,', 'opt:^"', "opt:'`", 'opt:+-',
                                          'opt::;', 'action', 'page:lower', 'page:symnum', 'space']
    assert key_names(pages['chinese']) == ['opt:.@_-', 'key:2', 'key:3', 'key:backspace', 'key:4', 'key:5', 'key:6',
                                           'page:lower', 'key:7', 'key:8', 'key:9', 'action', 'page:symbol',
                                           'page:symnum', 'space']
    assert list(pages) == list(build.T9_PAGES)  # the kana pages are kb_kana.bin's alone
    assert {name: [b[2].get('text') for row in rows for b in row[3] if b[2]['name'].startswith('page:')]
            for name, rows in pages.items()} == {'lower': [None, 'sym', '123'], 'upper': [None, 'sym', '123'],
                                                 'symnum': ['abc'], 'symbol': ['abc', '123'],
                                                 'chinese': ['abc', 'sym', '123']}
    for name, rows in pages.items():
        assert [r[1] for r in rows] == [[0, 4, 375, 60], [0, 68, 375, 60], [0, 132, 375, 60], [55, 196, 266, 60]]
        assert all(r[0] == 'view' for r in rows)
        assert all(b[0] == 'button' for r in rows for b in r[3])
        assert all(b[1] == [0, 0, 0, 0] for r in rows[:3] for b in r[3])  # the row sizes its keys
        assert rows[3][2]['visible'] == rows[3][2]['enable'] == 'true'
        assert [b[1][2] for b in rows[3][3]] == [68, 68, 120]
        assert all(b[2]['text'] == b[2]['name'][4:] for r in rows for b in r[3] if b[2]['name'].startswith('opt:'))
        # stock's edge margin and gaps, a column for each key
        assert [r[2]['children_layout'] for r in rows] == [f'default(c={5 if name == "symbol" else 4},r=1,xm=6,s=5)'
                                                           ] * 3 + ['default(r=1,c=0,s=5)']
    strip, panel = root[3]
    assert strip[2]['visible'] == 'false'
    assert panel[1] == [0, 0, 100, 260] and panel[2]['self_layout'] == 'default(x=0,y=0,w=100%,h=260)'


def test_t9_keeps_stocks_image_keys_and_pinyin():
    pages = t9_pages(ipod.decode(build.english_ui('kb_default_t9.bin', ipod.encode(stock_t9()))))
    arrow = pages['lower'][1][3][3][2]
    assert arrow == {'style': 's_btn_kb_item', 'name': 'page:upper', 'style:normal:bg_image': 'keyboard_lower',
                     'style:pressed:bg_image': 'keyboard_lower_down'}
    assert pages['upper'][1][3][3][2]['style:normal:bg_image'] == 'keyboard_upper'
    assert [b[2]['text'] for row in pages['chinese'] for b in row[3] if b[2]['name'][4:].isdigit()] == [
        'ABC', 'DEF', 'GHI', 'JKL', 'MNO', 'PQRS', 'TUV', 'WXYZ']  # key:2 to key:9, pinyin's


def test_t9_loses_no_character():
    stock = set().union(*map(typed, t9_pages(stock_t9()).values()))
    pages = t9_pages(ipod.decode(build.english_ui('kb_default_t9.bin', ipod.encode(stock_t9()))))
    assert stock - {'《', '》'} <= set().union(*map(typed, pages.values())) and {'«', '»'} <= typed(pages['symbol'])
    assert {'.', '@', '_', '-'} <= typed(pages['lower']) and '.' in typed(pages['symnum'])


@pytest.mark.parametrize('asset', sorted(build.KEYBOARDS))
def test_keyboard_options_only_add_the_chosen_layouts_and_every_page_key_works(asset):
    kana, code, full = build.KEYBOARDS[asset]
    root = ipod.decode(build.english_ui(asset, ipod.encode(stock_t9())))
    assert root[2]['name'] == 'kb_default_t9'
    pages = t9_pages(root)
    assert ('kana' in pages, 'lower_ru' in pages, 'lower_full' in pages, 'lower_ru_full' in pages) == (
        kana, code == 'ru', full, code == 'ru' and full)
    if code:
        dest = {'ja': 'kana', 'zh': 'chinese'}.get(code, 'lower_' + code)
        labels = {b[2].get('text'): b[2]['name'] for row in pages['lower'] for b in row[3]}
        assert labels[code.upper()] == 'page:' + dest
        assert any(b[2]['name'] == 'page:lower' and b[2].get('text') == 'EN' for row in pages[dest] for b in row[3])
        # All letter pages are reachable, and all have a way back to English.
        links = {p: {s[5:] for s in key_names(rows) if s.startswith('page:')} for p, rows in pages.items()}
        reached = {'lower'}
        while (more := set().union(*(links[p] for p in reached)) - reached):
            reached |= more
        assert reached == set(pages) - ({'chinese'} if code != 'zh' else set())
        back = {'lower'}
        while (more := {p for p in reached if links[p] & back} - back):
            back |= more
        assert back == reached
    for name, rows in pages.items():
        assert len(rows) == 4 and key_names(rows).count('space') == 1
        assert all(k[5:] in pages for k in key_names(rows) if k.startswith('page:'))
        for _, (x, _, w, _), props, buttons in rows:
            assert 0 <= x and x + w <= 375
            gap = int(props['children_layout'].split('s=')[-1].removesuffix(')'))
            if buttons[0][1][2]:
                widths = [b[1][2] for b in buttons]
                assert min(widths) >= 27 and sum(widths) + gap * (len(widths) - 1) == w
            else:
                assert (w - 12 - gap * (len(buttons) - 1)) // len(buttons) >= 28
        if name.startswith('lower') and not name[-1].isdigit():
            suffix = name[5:]
            if name not in ('lower_ar', 'lower_fa'):
                assert ('page:upper' + suffix) in key_names(rows)
                assert ('page:lower' + suffix) in key_names(pages['upper' + suffix])
            for extra in ('symnum', 'symbol'):
                assert 'page:' + extra + suffix in key_names(rows)
                assert 'page:' + name in key_names(pages[extra + suffix])


@pytest.mark.parametrize('code, row', [('cm', 'qwfpgjluy;'), ('dv', "',.pyfgcrl"), ('ko', 'ㅂㅈㄷㄱㅅㅛㅕㅑㅐㅔ'),
                                       ('de', 'qwertzuiopü'), ('fr', 'azertyuiop'), ('uk', 'йцукенгшщзхї')])
def test_keyboard_typewriter_rows(code, row):
    pages = t9_pages(ipod.decode(build.english_ui(f'kb_{code}_full.bin', ipod.encode(stock_t9()))))
    name = 'lower_' + code + ('_full' if code not in ('ko', 'dv', 'cm') else '')
    assert key_names(pages[name][:1]) == list(row)


@pytest.mark.parametrize('code, extra, capitals', [('vi', 'ắộầẹớữỵ', 'ẮỘẦẸỚỮỴ'), ('tr', 'çğıöşü', 'ÇĞİIÖŞÜ'),
                                                  ('el', 'άέήίόύώ', 'ΆΈΉΊΌΎΏ'), ('ro', 'ăâîșț', 'ĂÂÎȘȚ')])
def test_keyboard_plus_key_reaches_extra_letters_in_both_cases(code, extra, capitals):
    pages = t9_pages(ipod.decode(build.english_ui(f'kb_{code}_full.bin', ipod.encode(stock_t9()))))
    for case, letters in [('lower', extra), ('upper', capitals)]:
        for size in ('', '_full'):
            page = case + '_' + code + size
            plus = [b[2]['name'] for r in pages[page] for b in r[3] if b[2].get('text') == '+']
            assert plus == ['page:' + page + '_0']
            available = typed(pages[page])
            for i in range(3 if code == 'vi' else 1):
                marks = pages[f'{page}_{i}']
                available |= typed(marks)
                assert 'page:' + page in key_names(marks)
            assert set(letters) <= available


@pytest.mark.parametrize('full', [False, True])
@pytest.mark.parametrize('code', sorted(keyboards.ALPHABETS))
def test_every_letter_of_an_extra_layout_can_be_typed_in_both_cases(code, full):
    """On the large keys, the typewriter rows and the + pages, of 27 letters each: Vietnamese fills three."""
    layout = keyboards.ALPHABETS[code]
    pages = t9_pages(ipod.decode(build.english_ui(f'kb_{code}{"_full" * full}.bin', ipod.encode(stock_t9()))))
    shifted = layout.shifted or keyboards.upper(code, layout.rows)
    for page, letters in [(f'lower_{code}', layout.rows + layout.marks), (f'upper_{code}', shifted + keyboards.upper(code, layout.marks))]:
        for size in ('', '_full') if page + '_full' in pages else ('',):
            plus = [typed(rows) for name, rows in pages.items() if re.fullmatch(page + size + r'_\d+', name)]
            assert set(letters) - {' '} <= typed(pages[page + size]).union(*plus)


def test_keyboard_combining_marks_type_only_the_mark_on_the_dotted_circle():
    for asset, mark in [('kb_th.bin', '้'), ('kb_ar.bin', 'َ')]:
        root = ipod.decode(build.english_ui(asset, ipod.encode(stock_t9())))
        keys = [b[2] for b in ipod.walk(root) if b[2].get('text') == '◌' + mark]
        assert keys and all(k['name'] == mark for k in keys)


def test_ru_and_full_keys_keep_case_and_layout_and_type_every_letter():
    pages = t9_pages(ipod.decode(build.english_ui('kb_ru_full.bin', ipod.encode(stock_t9()))))
    for case, letters in [('lower', str.lower), ('upper', str.upper)]:
        groups = [b[2]['text'] for row in pages[case + '_ru'] for b in row[3] if b[2]['name'].startswith('opt:')]
        assert groups[1:] == letters('абвг деёжз ийкл мноп рсту фхцч шщъы ьэюя').split()
        assert groups[2][2] == letters('ё')  # the third press
        assert typed(pages[case + '_ru_full']) == set(letters('абвгдеёжзийклмнопрстуфхцчшщъыьэюя'))
        assert typed(pages[case + '_full']) == set(letters('abcdefghijklmnopqrstuvwxyz'))
        for suffix, lang, layout, other, toggle in [('', 'RU', 'ABC', '_ru', '_full'),
                                                   ('_ru', 'EN', 'АБВ', '', '_ru_full'),
                                                   ('_full', 'RU', 'T9', '_ru_full', ''),
                                                   ('_ru_full', 'EN', 'T9', '_full', '_ru')]:
            keys = [b[2] for b in pages[case + suffix][-1][3]]
            assert [(b['text'], b['name']) for b in keys[:2]] == [
                (lang, 'page:' + case + other), (layout, 'page:' + case + toggle)]
        assert pages[case + '_ru_full'][2][3][-1][1][2] >= 32  # delete image


def test_t9_leaves_no_chinese_and_no_tr_text():
    root = ipod.decode(build.english_ui('kb_default_t9.bin', ipod.encode(stock_t9())))
    assert not any(build.CJK.search(n[2].get('text', '')) or 'tr_text' in n[2] for n in ipod.walk(root))
    # kb_kana.bin: CJK text only on the kana pages, no tr_text anywhere
    root = ipod.decode(build.english_ui(build.KANA_UI, ipod.encode(stock_t9())))
    assert not any('tr_text' in n[2] for n in ipod.walk(root))
    for page in root[3][1][3]:
        if page[2]['name'] not in build.T9_KANA:
            assert not any(build.CJK.search(n[2].get('text', '')) for n in ipod.walk(page))


# Every kana default.ttf keeps, ぁ to ん and ァ to ヶ (ゔ, ゕ and ゖ it has not), and the marks ー、。・〜.
EVERY_KANA = {chr(c) for c in range(0x3041, 0x3094)} | {chr(c) for c in range(0x30a1, 0x30f7)} | set('ー、。・〜')


def test_t9_kana_pages_type_a_kana_a_press():
    """A Japanese pack's keyboard, kb_kana.bin (language.c starts on 'kana'): kb_default_t9.bin's tree and root name
    with the kana pages after its own, four rows of five across, the symbols page's keys. Rows 1 and 2 lead to the
    pages of the set, each labelled with its page's first kana (123 last in the marked set); row 3 is the page's row,
    plain keys named as they type, so one press types a kana and the page stays; row 4 is the toggle, labelled with the
    first kana of the row it opens, カナ (the same row in katakana) or abc, then stock's space, delete and enter. Rows 1
    and 2 and the toggle have the muted label (SUDO_MUTED) in normal and over; no key has a size of its own."""
    t9 = ipod.decode(build.english_ui('kb_default_t9.bin', ipod.encode(stock_t9())))
    root = ipod.decode(build.english_ui(build.KANA_UI, ipod.encode(stock_t9())))
    assert root[2]['name'] == 'kb_default_t9'  # language_keyboard's and Classic's kb_open's name
    kana = root[3][1][3][len(build.T9_PAGES):]
    root[3][1][3][len(build.T9_PAGES):] = []
    assert root == t9  # kb_default_t9.bin's tree, plus the kana pages
    pages = {page[2]['name']: page[3] for page in kana}
    # Compare freshly generated key specs with the keyboard built from the table loaded at import.
    specs = build.kana_pages()
    assert list(specs) == list(pages) == list(build.T9_KANA) and len(pages) == 38
    row = {n: ''.join(b[2]['text'] for b in pages[n][2][3]) for n in build.T9_KANA}
    assert [row[n] for n in build.T9_KANA] == [
        'あいうえお', 'かきくけこ', 'さしすせそ', 'たちつてと', 'なにぬねの', 'はひふへほ', 'まみむめも', 'や「ゆ」よ', 'らりるれろ',
        'わをんー〜', 'がぎぐげご', 'ざじずぜぞ', 'だぢづでど', 'ばびぶべぼ', 'ぱぴぷぺぽ', 'ぁぃぅぇぉ', 'っゃゅょゎ', 'ー、。・〜',
        '！？～ゐゑ',
        'アイウエオ', 'カキクケコ', 'サシスセソ', 'タチツテト', 'ナニヌネノ', 'ハヒフヘホ', 'マミムメモ', 'ヤ「ユ」ヨ', 'ラリルレロ',
        'ワヲンー〜', 'ガギグゲゴ', 'ザジズゼゾ', 'ダヂヅデド', 'バビブベボ', 'パピプペポ', 'ァィゥェォ', 'ッャュョヮ', 'ー、。・〜',
        'ヴヵヶヰヱ']
    muted = {f'style:{s}:text_color': '#8C8C8C' for s in ('normal', 'over')}
    labels, scripts = {}, {}
    for name in build.T9_KANA:
        rows = pages[name]
        assert [r[1] for r in rows] == [[0, y, 375, 60] for y in (4, 68, 132, 196)]
        assert [r[2]['children_layout'] for r in rows] == ['default(c=5,r=1,xm=6,s=5)'] * 4
        heads, own, (flip, script, *image) = rows[0][3] + rows[1][3], rows[2][3], rows[3][3]
        i = int(name[4:] or 0)
        to = [f'{name[:4]}{j or ""}' for j in (range(10) if i < 10 else range(10, 19))] + ['symnum'] * (i >= 10)
        first, second, letters, commands = specs[name]
        assert len(first) == len(second) == 5
        assert first + second == tuple((f'page:{n}', row[n][0] if n in row else '123', 1) for n in to)
        assert letters == tuple(row[name])
        assert commands == ((flip[2]['name'], flip[2]['text'], 1), (script[2]['name'], script[2]['text']),
                            'keyboard_space', 'keyboard_del', 'keyboard_enter')
        assert [b[2]['name'] for b in heads] == [f'page:{n}' for n in to]
        assert [b[2]['text'] for b in heads] == [row[n][0] if n in row else '123' for n in to]
        assert all(b[2] == {'name': b[2]['name'], 'style': 's_btn_kb_item', 'text': b[2]['text'], **muted}
                   for b in (*heads, flip))
        assert all(b[2] == {'name': b[2]['text'], 'style': 's_btn_kb_item', 'text': b[2]['text']} and
                   len(b[2]['text']) == 1 for b in own)
        assert script[2] == {'name': script[2]['name'], 'style': 's_btn_kb_item', 'text': script[2]['text']}
        assert [b[2]['name'] for b in image] == ['space', 'key:backspace', 'action']
        assert all(b[2]['name'].startswith('page:') for b in (flip, script))
        assert flip[2]['text'] == row[flip[2]['name'][5:]][0]  # the first kana of the row it opens
        labels[name] = flip[2]['text']
        scripts[name] = (script[2]['text'], script[2]['name'][5:])
    # the toggle both ways: a plain row to its marked one (な, ま, ら and わ to ー), a marked row back to its plain one
    assert [labels[n] for n in build.T9_KANA] == [*'ぁがざだーばーっーーかさたははあやわわ', *'ァガザダーバーッーーカサタハハアヤワワ']
    for name, (text, to) in scripts.items():
        assert (text, to) == (('カナ', name.replace('kana', 'kata')) if name.startswith('kana') else ('abc', 'lower'))
    assert EVERY_KANA <= set().union(*(typed(pages[n]) for n in build.T9_KANA))
    # every label in default.ttf's cut (ゔゕゖ and ヷヸヹヺ are not in it)
    keep = build.cjk_keep(set())
    texts = {c for n in build.T9_KANA for r in pages[n] for b in r[3] for c in b[2].get('text', '')}
    assert all(keep(ord(c)) for c in texts) and not texts & set('ゔゕゖヷヸヹヺ')


def test_t9_refuses_a_keyboard_it_doesnt_know():
    other, moved, gone, relabelled, no_enter = (stock_t9() for _ in range(5))
    other[2]['name'] = 'kb_other'
    moved[3][1][3][0][3][0][1] = [0, 5, 375, 50]
    del gone[3][1][3][4]
    next(n for n in ipod.walk(relabelled) if n[2].get('name') == 'opt:$@#')[2]['text'] = '$@#€'
    for n in ipod.walk(no_enter):
        if n[2].get('name') == 'action':
            del n[2]['style:normal:bg_image']
    for tree, message in ((other, 'Unexpected T9 keyboard'), (moved, 'Unexpected T9 rows'), (gone, 'Unexpected T9 pages'),
                          (relabelled, 'Unexpected T9 keys'), (no_enter, 'T9 has no keyboard_enter key')):
        with pytest.raises(ValueError, match=f'^{message}$'):
            build.english_ui('kb_default_t9.bin', ipod.encode(tree))


def test_english_ui_other_keyboards_keep_their_names():
    data = ipod.encode(ui(label('取消', name='page:chinese'), label('取消', name='opt:《》')))
    root = ipod.decode(build.english_ui('other.bin', data))
    assert [n[2]['name'] for n in root[3]] == ['page:chinese', 'opt:《》']


def test_english_ui_refuses_a_file_it_cannot_rewrite():
    data = bytearray(ipod.encode(ui()))
    data[4 + 31] = 1  # stray byte in the widget type's padding
    with pytest.raises(ValueError, match=r'^x: UI round trip differs$'):
        build.english_ui('x', bytes(data))


VIETNAMESE = (0x1ea3, 0x1ef9, 0x1a1, 0x1b0)  # ả ỹ ơ ư


def in_macro(ranges, u):
    """u inside one of a *_RANGES macro's lo,hi runs."""
    bounds = [int(v, 16) for v in ranges[ranges.index('{') + 1:-1].split(',')]
    return any(lo <= u <= hi for lo, hi in zip(bounds[::2], bounds[1::2]))


def test_bold_font():
    from fontTools.ttLib import TTFont
    font_bytes, ranges = build.bold_font()
    font = TTFont(io.BytesIO(font_bytes))
    source = TTFont(build.ROOT/'assets/fonts/LiberationSans-Bold.ttf')
    have = sorted(u for u in source.getBestCmap() if any(a <= u <= b for a, b in build.FACE_RANGES)) + [build.PLAY_MARK]
    assert sorted(font.getBestCmap()) == have and 0x41 in have and 0x2013 in have and 0x4e2d not in have
    assert all(u in have and in_macro(ranges, u) for u in VIETNAMESE)
    for rec in font['name'].names:
        if rec.nameID in (1, 3, 4, 6, 16, 17, 18, 21, 22):
            assert 'Liberation' not in str(rec)
    names = {rec.nameID: str(rec) for rec in font['name'].names}
    assert names[1].startswith('Q2 Pod Sans') and names[6].startswith('Q2PodSans')
    assert names[0] == str(source['name'].getName(0, 3, 1, 0x409))  # the copyright notice stays
    assert font['head'].created == source['head'].created and font['head'].modified == source['head'].modified
    m = re.fullmatch(r'#define BOLD_RANGES \{([0-9a-fx,]+)\}', ranges)
    assert m, ranges
    bounds = [int(v, 16) for v in m[1].split(',')]
    assert sorted(u for lo, hi in zip(bounds[::2], bounds[1::2]) for u in range(lo, hi + 1)) == have
    assert bounds[:2] == [0x20, 0x7e]  # runs, not single characters
    assert not {'fpgm', 'prep', 'cvt '} & set(font.keys())  # no hints: stb_truetype runs none
    assert not any(getattr(font['glyf'][g], 'program', None) and font['glyf'][g].program.getBytecode() for g in font.getGlyphOrder())
    assert [t for t in sorted(font.reader.tables, key=lambda t: font.reader.tables[t].offset)] == \
           [t for t in sorted(source.reader.tables, key=lambda t: source.reader.tables[t].offset) if t in font.reader.tables]


def test_bold_font_refuses_the_reserved_name(tmp_path, monkeypatch):
    from fontTools.ttLib import TTFont
    font = TTFont(build.ROOT/'assets/fonts/LiberationSans-Bold.ttf')
    for rec in font['name'].names:
        if rec.nameID == 4:
            rec.string = 'Liberation Mono'
    (tmp_path/'assets/fonts').mkdir(parents=True)
    font.save(tmp_path/'assets/fonts/LiberationSans-Bold.ttf')
    monkeypatch.setattr(build, 'ROOT', tmp_path)
    with pytest.raises(ValueError, match='^Bold font name 4 keeps Liberation$'):
        build.bold_font()


def test_bold_font_must_keep_its_characters(monkeypatch):
    from fontTools import subset
    keep = subset.Subsetter.populate
    monkeypatch.setattr(subset.Subsetter, 'populate', lambda self, unicodes: keep(self, unicodes=unicodes[:-1]))
    with pytest.raises(ValueError, match='^Bold font subset lost characters$'):
        build.bold_font()


def test_classic_light_font():
    from fontTools.ttLib import TTFont
    font_bytes, ranges = build.classic_light_font()
    font, source = TTFont(io.BytesIO(font_bytes)), TTFont(build.ROOT/'assets/fonts/texgyreheros-bold.otf')
    have = sorted(u for u in source.getBestCmap() if any(a <= u <= b for a, b in build.FACE_RANGES)) + [build.PLAY_MARK]
    assert sorted(font.getBestCmap()) == have and 0x41 in have and 0xe9 in have
    assert all(u in have and in_macro(ranges, u) for u in VIETNAMESE)
    names = {rec.nameID: str(rec) for rec in font['name'].names}
    assert names[1].replace(' ', '').startswith('Q2PodClassicLight') and names[6].startswith('Q2PodClassicLight')  # the Windows record is TeXGyreHeros, unspaced
    assert all(len(names[i]) <= 31 for i in (1, 4, 6))  # AWTK font names
    for i in (1, 3, 4, 6, 16, 17, 18, 21, 22):
        assert 'TeX Gyre' not in names.get(i, '') and 'TeXGyre' not in names.get(i, '')
    assert names[0] == str(source['name'].getName(0, 3, 1, 0x409))
    assert names[7] == str(source['name'].getName(7, 3, 1, 0x409))
    assert 'Modified version of TeX Gyre Heros Bold' in names[10] and 'gust.org.pl' in names[10]  # LPPL 6(a), 6(b), 6(d)2
    assert 'U+25B6' in names[10] and 'U+25B6' in (build.ROOT/'assets/fonts/README-classic-light.txt').read_text()  # 6(b): every change
    assert 'hints removed' in names[10] and 'hints removed' in (build.ROOT/'assets/fonts/README-classic-light.txt').read_text()
    assert (build.ROOT/'assets/fonts/README-classic-light.txt').exists() and (build.ROOT/'assets/fonts/GUST-FONT-LICENSE.txt').exists()
    if 'CFF ' in font:
        assert 'TeXGyre' not in str(font['CFF '].cff.fontNames) + font['CFF '].cff.topDictIndex[0].FullName + font['CFF '].cff.topDictIndex[0].FamilyName
        hints = {'hstem', 'vstem', 'hstemhm', 'vstemhm', 'hintmask', 'cntrmask'}
        for charstring in font['CFF '].cff.topDictIndex[0].CharStrings.values():
            charstring.decompile()
            assert not hints & set(charstring.program)  # stb_truetype runs no hints: none are kept
    assert re.fullmatch(r'#define CLASSIC_LIGHT_RANGES \{0x20,0x7e,[0-9a-fx,]+\}', ranges)
    assert 'CFF ' in font and 'glyf' not in font  # the chosen outline form


@pytest.mark.parametrize('face', ['bold_font', 'classic_light_font'])
def test_both_faces_are_given_a_play_mark_on_the_middle_of_their_capitals(face):
    """View Queue's mark (row_layout.c stock_row_style): neither source has U+25B6, and a title holding
    a character its face lacks leaves that face."""
    from fontTools.pens.recordingPen import RecordingPen
    from fontTools.ttLib import TTFont
    font_bytes, ranges = getattr(build, face)()
    font = TTFont(io.BytesIO(font_bytes))
    assert ranges.endswith(',0x25b6,0x25b6}')
    name, cap = font.getBestCmap()[build.PLAY_MARK], font['OS/2'].sCapHeight
    pen = RecordingPen()
    font.getGlyphSet()[name].draw(pen)
    points = [args[0] for op, args in pen.value if op in ('moveTo', 'lineTo')]
    assert [op for op, _ in pen.value] == ['moveTo', 'lineTo', 'lineTo', 'closePath']  # a triangle
    xs, ys = sorted(x for x, _ in points), sorted(y for _, y in points)
    assert xs[0] == xs[1] and ys[1] == (ys[0] + ys[2]) // 2  # an upright edge on the left, its point level with the middle
    assert abs(ys[0] + ys[2] - cap) <= 1  # on the capitals' middle
    assert abs((ys[2] - ys[0]) / cap - .78) < .005 and abs((xs[2] - xs[0]) / cap - .70) < .005
    # at a Classic row's title px, bold standing in at FACE_FALLBACK_PCT of it (script.c),
    # the upright edge lies on a pixel's, so it is drawn sharp
    px = next(t for t in theme.builtins() if t['id'] == 'classic-light')['font_px[ROLE_TITLE]']
    pct = re.search(r'#define FACE_FALLBACK_PCT (\d+)', (build.ROOT/'patch/script.c').read_text())
    assert pct
    pixel = (font['hhea'].ascent - font['hhea'].descent) / (px if face == 'classic_light_font' else (px * int(pct[1]) + 50) // 100)
    assert abs(xs[0] / pixel - 1) < .02
    advance, bearing = font['hmtx'][name]
    assert bearing == xs[0] and advance == xs[2] + bearing  # as much room after it as before
    area = sum(x0 * y1 - x1 * y0 for (x0, y0), (x1, y1) in zip(points, points[1:] + points[:1]))
    if 'CFF ' in font:  # the charstring's own width is the advance; outer contours run counter-clockwise
        charstring = font['CFF '].cff.topDictIndex[0].CharStrings[name]
        charstring.draw(RecordingPen())
        assert charstring.width == advance and area > 0
    else:  # and clockwise in glyf
        assert area < 0
    assert font['maxp'].numGlyphs == len(font.getGlyphOrder()) and font.getGlyphOrder()[-1] == name


@pytest.mark.parametrize('face, src', [('bold_font', 'LiberationSans-Bold.ttf'), ('classic_light_font', 'texgyreheros-bold.otf')])
def test_the_faces_keep_every_other_glyph_as_drawn(face, src):
    """assets/fonts/README-classic-light.txt: no outline or metric of the original's is changed; the
    mark is the one glyph added, at the end."""
    from fontTools.pens.recordingPen import DecomposingRecordingPen
    from fontTools.ttLib import TTFont
    font, source = TTFont(io.BytesIO(getattr(build, face)()[0])), TTFont(build.ROOT/'assets/fonts'/src)
    def drawn(font, name):  # components decomposed: the subset drops post's names, so a component's is uniXXXX
        glyphs = font.getGlyphSet()
        pen = DecomposingRecordingPen(glyphs)
        glyphs[name].draw(pen)
        return pen.value, font['hmtx'][name]
    cmap, was = font.getBestCmap(), source.getBestCmap()
    assert all(drawn(font, cmap[u]) == drawn(source, was[u]) for u in cmap if u != build.PLAY_MARK)
    assert font.getGlyphOrder()[-1] == cmap[build.PLAY_MARK]


HEART = [(50, -10), (1250, -10), (1250, 1490), (50, 1490)]
EMPTY_HEART = [(2, 84), (77, 159), (152, 84), (77, 9)]  # stock's ♡ box: x from 2, y up to 159
FONT_ORDER = ('post', 'name', 'cmap', 'OS/2', 'glyf', 'loca', 'hmtx', 'maxp', 'hhea', 'head')


def hearts_font(empty=EMPTY_HEART, composite=False, drop=()):
    """A TrueType font with the stock font's quirks: curly quotes on wide glyphs of their own, and a
    ♡ smaller than its ♥. drop leaves characters out of its Unicode cmaps. Its tables are in
    FONT_ORDER, neither sorted nor fontTools' own order."""
    from fontTools.fontBuilder import FontBuilder
    from fontTools.pens.ttGlyphPen import TTGlyphPen
    from fontTools.ttLib.sfnt import SFNTReader, SFNTWriter
    from fontTools.ttLib.tables._c_m_a_p import CmapSubtable

    def outline(points):
        pen = TTGlyphPen(None)
        pen.moveTo(points[0])
        for p in points[1:]:
            pen.lineTo(p)
        pen.closePath()
        return pen.glyph()

    metrics = {'.notdef': (1000, 100), 'quotesingle': (600, 100), 'quotedbl': (800, 100), 'quoteleft': (2048, 100),
               'quotedblleft': (2048, 100), 'heart': (1300, 50), 'heartwhite': (2048, 2)}
    fb = FontBuilder(2048, isTTF=True)
    fb.setupGlyphOrder(list(metrics))
    cmap = {0x22: 'quotedbl', 0x27: 'quotesingle', 0x2018: 'quoteleft', 0x2019: 'quoteleft', 0x201c: 'quotedblleft',
            0x201d: 'quotedblleft', 0x2661: 'heartwhite', 0x2665: 'heart'}
    fb.setupCharacterMap({c: g for c, g in cmap.items() if c not in drop})
    glyphs = {name: outline([(100, 1000), (300, 1000), (300, 1400), (100, 1400)]) for name in metrics}
    glyphs['heart'] = outline(HEART)
    glyphs['heartwhite'] = outline(empty)
    if composite:
        pen = TTGlyphPen(glyphs)
        pen.addComponent('heart', (1, 0, 0, 1, 0, 0))
        glyphs['heartwhite'] = pen.glyph()
    fb.setupGlyf(glyphs)
    fb.setupHorizontalMetrics(metrics)
    fb.setupHorizontalHeader(ascent=1854, descent=-434)
    fb.setupNameTable({'familyName': 'Hearts', 'styleName': 'Regular'})
    fb.setupOS2()
    fb.setupPost()
    mac = CmapSubtable.newSubtable(6)  # Mac Roman: its codes aren't Unicode (0xd4 is ‘)
    mac.platformID, mac.platEncID, mac.language = 1, 0, 0
    mac.cmap = {0x22: 'quotedbl', 0x27: 'quotesingle', 0xd4: 'quoteleft', 0xd5: 'quoteleft'}
    fb.font['cmap'].tables.append(mac)
    fb.font['head'].created = fb.font['head'].modified = 0xb0000000
    fb.font.recalcTimestamp = False
    built = io.BytesIO()
    fb.save(built)
    reader, out = SFNTReader(io.BytesIO(built.getvalue())), io.BytesIO()
    writer = SFNTWriter(out, len(reader.tables), reader.sfntVersion)
    for tag in FONT_ORDER:
        writer[tag] = reader[tag]
    writer.close()
    return out.getvalue()


def cmaps(data):
    from fontTools.ttLib import TTFont
    return {(t.platformID, t.platEncID): dict(t.cmap) for t in TTFont(io.BytesIO(data))['cmap'].tables}


def test_font_quotes_maps_curly_quotes_to_straight():
    src = hearts_font()
    before, after = cmaps(src), cmaps(build.font_quotes(src))
    unicode = [p for p in after if p != (1, 0)]
    assert unicode and sorted(after) == sorted(before)
    for p in unicode:
        assert after[p] == {**before[p], 0x2018: 'quotesingle', 0x2019: 'quotesingle', 0x201c: 'quotedbl', 0x201d: 'quotedbl'}
    assert after[(1, 0)] == before[(1, 0)]


def test_font_quotes_fits_the_empty_heart_to_the_full_one():
    from fontTools.ttLib import TTFont
    font = TTFont(io.BytesIO(build.font_quotes(hearts_font())))
    glyf, hmtx = font['glyf'], font['hmtx']
    # ♡ stretched onto ♥'s box: x 2..152 onto 50..1250 (8 times), y 9..159 onto -10..1490 (10 times)
    assert list(glyf['heartwhite'].coordinates) == [(50 + (x - 2) * 8, -10 + (y - 9) * 10) for x, y in EMPTY_HEART]
    empty = glyf['heartwhite']
    assert (empty.xMin, empty.yMin, empty.xMax, empty.yMax) == (50, -10, 1250, 1490)
    assert list(glyf['heart'].coordinates) == HEART
    assert hmtx['heart'] == hmtx['heartwhite'] == (1300 + 32, 50)  # ♥'s advance and a gap, the shared box's side bearing
    assert hmtx['quotesingle'] == (600, 100) and hmtx['quoteleft'] == (2048, 100)


def test_font_quotes_keeps_the_rest_of_the_font():
    from fontTools.ttLib import TTFont
    src = hearts_font()
    before, after = TTFont(io.BytesIO(src)), TTFont(io.BytesIO(build.font_quotes(src)))
    assert after['head'].modified == before['head'].modified == 0xb0000000  # reproducible
    assert after['head'].created == before['head'].created
    assert sorted(after.reader.tables, key=lambda t: after.reader.tables[t].offset) == list(FONT_ORDER)
    for tag in ('post', 'name', 'OS/2', 'maxp'):
        assert after.reader[tag] == before.reader[tag]


@pytest.mark.parametrize('font,message', [
    (dict(drop=(0x27,)), 'Font without straight quotes'), (dict(drop=(0x22,)), 'Font without straight quotes'),
    (dict(empty=[(x + 1, y) for x, y in EMPTY_HEART]), 'Unexpected ♡ glyph'),
    (dict(empty=[(x, y + 1) for x, y in EMPTY_HEART]), 'Unexpected ♡ glyph'),
    (dict(composite=True), 'Unexpected ♡ glyph')])
def test_font_quotes_wants_the_stock_glyphs(font, message):
    with pytest.raises(ValueError, match=f'^{message}$'):
        build.font_quotes(hearts_font(**font))


# A font with stock's letters and marks in their boxes (xMin, xMax, yMin, yMax), and its advance.
LOWER, CAPITAL = (9, 133, 0, 136, 142), (2, 168, 0, 183, 170)
LETTERS_FONT = {'a': LOWER, 'e': LOWER, 'o': LOWER, 'u': LOWER, 'y': LOWER, 'i': (17, 39, 0, 183, 56),
                '\u0131': (22, 46, 0, 138, 68), 'A': CAPITAL, 'E': CAPITAL, 'I': CAPITAL, 'U': CAPITAL,
                'Y': CAPITAL, 'O': (2, 168, 0, 200, 170), '\xe2': (9, 133, 0, 200, 142),
                '\u0300': (-94, -48, 151, 186, 0), '\u0301': (-88, -42, 151, 186, 0), '\u0302': (-110, -32, 151, 186, 0),
                '\u0303': (-113, -29, 155, 183, 0), '\u0306': (-108, -34, 152, 185, 0), '\u0309': (-98, -44, 185, 229, 0),
                '\u031b': (-26, 14, 84, 155, 0), '\u0323': (-82, -60, -54, -28, 0), '\u0325': (-94, -48, -54, -8, 0),
                'S': CAPITAL, 's': LOWER, 'T': CAPITAL, 't': LOWER, '\u0326': (-83, -57, -54, -12, 0),
                '\u1ea1': LOWER}


def letters_font(drop=(), move=None):
    """LETTERS_FONT as a TrueType font, glyphs named by code point: drop leaves characters out, move
    shifts one's box right a unit."""
    from fontTools.fontBuilder import FontBuilder
    from fontTools.pens.ttGlyphPen import TTGlyphPen
    from fontTools.ttLib.tables._c_m_a_p import CmapSubtable
    names = {ord(c): f'u{ord(c):04X}' for c in LETTERS_FONT if c not in drop}
    glyphs = {'.notdef': TTGlyphPen(None).glyph()}
    for c, (x0, x1, y0, y1, _) in LETTERS_FONT.items():
        if c in drop: continue
        dx, pen = int(c == move), TTGlyphPen(None)
        pen.moveTo((x0 + dx, y0))
        for point in ((x0 + dx, y1), (x1 + dx, y1), (x1 + dx, y0)): pen.lineTo(point)
        pen.closePath()
        glyphs[names[ord(c)]] = pen.glyph()
    fb = FontBuilder(256, isTTF=True)
    fb.setupGlyphOrder(list(glyphs))
    fb.setupCharacterMap(names)
    fb.setupGlyf(glyphs)
    fb.setupHorizontalMetrics({'.notdef': (100, 0), **{names[ord(c)]: (m[4], m[0] + int(c == move)) for c, m in LETTERS_FONT.items() if c not in drop}})
    fb.setupHorizontalHeader(ascent=230, descent=-60)
    fb.setupNameTable({'familyName': 'Letters', 'styleName': 'Regular'})
    fb.setupOS2()
    fb.setupPost()
    mac = CmapSubtable.newSubtable(6)  # Mac Roman, as stock's font has: its codes aren't Unicode
    mac.platformID, mac.platEncID, mac.language = 1, 0, 0
    mac.cmap = {0x61: 'u0061'}
    fb.font['cmap'].tables.append(mac)
    fb.font['head'].created = fb.font['head'].modified = 0xb0000000
    fb.font.recalcTimestamp = False
    out = io.BytesIO()
    fb.save(out)
    return out.getvalue()


def letter_parts(font, c):
    """c's glyph as (component, x, y) for each part, its letters by character."""
    cmap = font.getBestCmap()  # by the font's own names: font_letters keeps none (post 3.0), so fontTools makes them up
    glyph, back = font['glyf'][cmap[ord(c)]], {name: chr(u) for u, name in cmap.items()}
    return [(back[p.glyphName], p.x, p.y) for p in glyph.components]


def test_font_letters_maps_every_stock_letter_to_a_composite_of_its_own_glyphs():
    from fontTools.ttLib import TTFont
    src = letters_font()
    before, after = TTFont(io.BytesIO(src)), TTFont(io.BytesIO(build.font_letters(src)))
    letters = [u for lo, hi in build.STOCK_LETTERS for u in range(lo, hi + 1)]
    cmap = after.getBestCmap()
    assert len(letters) == 98 and all(u in cmap for u in letters)
    added = [u for u in letters if u not in before.getBestCmap()]
    assert len(added) == 97 and after['maxp'].numGlyphs == before['maxp'].numGlyphs + 97
    for u in added:
        glyph = after['glyf'][cmap[u]]
        assert after.getGlyphID(cmap[u]) >= before['maxp'].numGlyphs and glyph.isComposite()  # a glyph of its own
        assert all(after.getGlyphID(p.glyphName) < before['maxp'].numGlyphs for p in glyph.components)  # stock's glyphs, by id
        assert after['hmtx'][cmap[u]][1] == glyph.xMin
    assert len({after.getGlyphID(cmap[u]) for u in added}) == 97 and after['post'].formatType == 3  # a glyph each; no names
    # By glyph ids, as in letter_parts
    assert after.getGlyphID(cmap[0x1ea1]) == before.getGlyphID('u1EA1') and not after['glyf'][cmap[0x1ea1]].isComposite()  # ạ was there: left alone
    assert {u: after.getGlyphID(n) for u, n in after['cmap'].getcmap(1, 0).cmap.items()} == {0x61: before.getGlyphID('u0061')}
    assert after['head'].modified == before['head'].modified == 0xb0000000 and after['head'].created == before['head'].created


@pytest.mark.parametrize('letter,parts,advance', [
    ('ả', [('a', 0, 0), ('\u0309', 142, -33)], 142),           # centred on the ink, 16 over a lowercase top
    ('Ả', [('A', 0, 0), ('\u0309', 156, 6)], 170),             # 8 over a capital's
    ('ấ', [('a', 0, 0), ('\u0302', 142, 1), ('\u0301', 192, 13)], 142),   # never stock's â; acute beside ^
    ('ầ', [('a', 0, 0), ('\u0302', 142, 1), ('\u0300', 94, 25)], 142),    # the grave on ^'s left, in and up
    ('ẫ', [('a', 0, 0), ('\u0302', 142, 1), ('\u0303', 142, 35)], 142),   # the tilde stacks over ^
    ('ắ', [('a', 0, 0), ('\u0306', 142, 0), ('\u0301', 142, 37)], 142),   # stacked over a lowercase breve
    ('Ắ', [('A', 0, 0), ('\u0306', 156, 39), ('\u0301', 204, 52)], 170),  # beside on a capital
    ('Ằ', [('A', 0, 0), ('\u0306', 156, 39), ('\u0300', 102, 52)], 170),  # Ắ's mirror: beside a breve it stays low
    ('Ẵ', [('A', 0, 0), ('\u0306', 156, 39), ('\u0303', 156, 72)], 170),  # tilde stacked, top 255
    ('Ỗ', [('O', 0, 0), ('\u0302', 156, 57), ('\u0303', 156, 73)], 170),  # clamped to 256 (91 stacked)
    ('ỉ', [('\u0131', 0, 0), ('\u0309', 105, -31)], 68),       # dotless i under a mark above
    ('ị', [('i', 0, 0), ('\u0323', 99, 0)], 56),               # the dot keeps i's dot
    ('ỵ', [('y', 0, 0), ('\u0323', 166, 0)], 142),             # the dot under y's stem
    ('Ỵ', [('Y', 0, 0), ('\u0323', 156, 0)], 170),             # centred under a capital Y
    ('Ș', [('S', 0, 0), ('\u0326', 156, 0)], 170),
    ('ț', [('t', 0, 0), ('\u0326', 142, 0)], 142),
    ('ơ', [('o', 0, 0), ('\u031b', 142, 0)], 156),             # the horn at the advance, which grows
    ('Ư', [('U', 0, 0), ('\u031b', 170, 47)], 184),            # raised by the base's top over o's
    ('Ợ', [('O', 0, 0), ('\u031b', 170, 64), ('\u0323', 156, 0)], 184)])
def test_font_letters_places_the_marks(letter, parts, advance):
    from fontTools.ttLib import TTFont
    font = TTFont(io.BytesIO(build.font_letters(letters_font())))
    assert letter_parts(font, letter) == parts
    assert not any(hasattr(p, 'transform') for p in font['glyf'][font.getBestCmap()[ord(letter)]].components)
    assert font['hmtx'][font.getBestCmap()[ord(letter)]][0] == advance


@pytest.mark.parametrize('font,message', [
    (dict(move='\u0302'), 'Unexpected combining marks'), (dict(move='\u0323'), 'Unexpected combining marks'),
    (dict(drop='\u0309'), "Font without its letters' parts"), (dict(drop='\u0131'), "Font without its letters' parts")])
def test_font_letters_wants_the_stock_glyphs(font, message):
    with pytest.raises(ValueError, match=f'^{message}$'):
        build.font_letters(letters_font(**font))


def test_font_letters_refuses_a_mark_it_has_no_rule_for(monkeypatch):
    monkeypatch.setattr(build, 'STOCK_LETTERS', ((0x1e01, 0x1e01),))  # ḁ: a and a ring below
    with pytest.raises(ValueError, match=r'^No rule for U\+0325$'):
        build.font_letters(letters_font())


def strings_bin(pairs):
    """A strings/*.bin: u16 0, u16 pair count, a u32 file offset to each key and value, then the NUL-ended text."""
    texts = [t for pair in pairs for t in pair]
    offsets, at = [], 4 + 4 * len(texts)
    for t in texts:
        offsets.append(at)
        at += len(t) + 1
    return struct.pack(f'<HH{len(texts)}I', 0, len(pairs), *offsets) + b''.join(t + b'\0' for t in texts)


def test_relabel():
    # in an order of their own, so each change moves offsets past it that later ones have moved too;
    # each label between two others
    pairs = [(b'powerm_sleep', b'Sleep Timer')]
    for k, old, _ in reversed(build.LABELS):
        pairs += [(k, old), (k + b'_next', b'Kept')]
    new = {k: n for k, _, n in build.LABELS}
    out = build.relabel(strings_bin(pairs))
    assert isinstance(out, bytes) and out == strings_bin([(k, new.get(k, v)) for k, v in pairs])


@pytest.mark.parametrize('change', ['renamed', 'missing', 'twice'])
def test_relabel_wants_each_stock_label(change):
    pairs = [(b'powerm_sleep', b'Sleep Timer'), *[(k, old) for k, old, _ in build.LABELS]]
    key = build.LABELS[1][0]
    if change == 'renamed':
        pairs[2] = (key, build.LABELS[1][2])
    elif change == 'missing':
        del pairs[2]
    else:
        pairs.append(pairs[2])
    with pytest.raises(ValueError, match=f'^Unexpected {key.decode()} label$'):
        build.relabel(strings_bin(pairs))


SOI = b'\xff\xd8'


def segment(marker, body):
    """A JPEG marker segment: its length counts itself and the body."""
    return bytes([0xff, marker]) + struct.pack('>H', len(body) + 2) + body


def frame(marker=0xc0, bits=8, height=375, width=320, components=3):
    """A start of frame: precision, lines, samples per line, then 3 bytes for each component, numbered
    from 1 as JFIF does."""
    return segment(marker, struct.pack('>BHHB', bits, height, width, components) +
                   b''.join(bytes((c, 0x11, 0)) for c in range(1, components + 1)))


JFIF = segment(0xe0, b'JFIF\0\1\1\0\0\1\0\1\0\0')


@pytest.mark.parametrize('head', [
    JFIF + segment(0xdb, bytes(65)),
    b'\xff\xff\xff' + JFIF[1:],  # fill bytes before a marker
    b'\xff\x01\xff\xd0\xff\xd7',  # TEM and RSTn stand alone, with no length
    frame(0xc4, height=1, width=1) + frame(0xc8, height=1, width=1) + frame(0xcc, height=1, width=1),  # DHT, JPG, DAC
    segment(0xe2, bytes(0x7ffe))])  # an ICC profile's APP2 may run to 32 KB
def test_jpeg_size(head):
    assert build.jpeg_size(SOI + head + frame() + segment(0xda, bytes(10)) + b'\xff\xd9') == (320, 375)


@pytest.mark.parametrize('width,height', [(1, 1), (65535, 40000)])
def test_jpeg_size_dimensions(width, height):
    assert build.jpeg_size(SOI + JFIF + frame(width=width, height=height)) == (width, height)


NOT_BASELINE_RGB = 'Logo must be an 8-bit, three-component baseline JPEG (not grayscale/CMYK)'


@pytest.mark.parametrize('data,message', [
    (b'', 'Logo must be a JPEG'), (b'\x89PNG\r\n\x1a\n', 'Logo must be a JPEG'),
    (SOI, 'No JPEG size marker'), (SOI + JFIF, 'No JPEG size marker'),
    (SOI + b'\xff\xd9' + frame(), 'No JPEG size marker'),  # EOI: the image ended
    (SOI + b'\xff\xda' + frame(), 'No JPEG size marker'),  # a scan before any frame
    (SOI + b'\0' + frame(), 'Malformed JPEG'),
    (SOI + JFIF + b'\xff\xff', 'Truncated JPEG marker'),
    (SOI + b'\xff\x00' + frame(), 'Malformed JPEG marker'),  # a stuffed zero, not a marker
    (SOI + SOI + frame(), 'Malformed JPEG marker'),
    (SOI + b'\xff\xe0\x00', 'Truncated JPEG segment'),
    (SOI + b'\xff\xe0\x00\x00', 'Invalid JPEG segment length'), (SOI + b'\xff\xe0\x00\x01' + frame(), 'Invalid JPEG segment length'),
    (SOI + JFIF[:-1], 'Invalid JPEG segment length'), (SOI + frame()[:-1], 'Invalid JPEG segment length'),
    (SOI + segment(0xc0, struct.pack('>BHHB', 8, 375, 320, 3) + bytes(6)), 'Invalid JPEG frame length'),
    (SOI + segment(0xc0, struct.pack('>BHHB', 8, 375, 320, 2) + bytes(9)), 'Invalid JPEG frame length'),
    (SOI + segment(0xc0, struct.pack('>BHH', 8, 375, 320)), 'Invalid JPEG frame length'),
    *((SOI + frame(m), NOT_BASELINE_RGB) for m in (0xc1, 0xc2, 0xc3, 0xc5, 0xc6, 0xc7, 0xc9, 0xca, 0xcb, 0xcd, 0xce, 0xcf)),
    (SOI + frame(bits=12), NOT_BASELINE_RGB), (SOI + frame(components=1), NOT_BASELINE_RGB),
    (SOI + frame(components=4), NOT_BASELINE_RGB), (SOI + frame(components=0), NOT_BASELINE_RGB),
    (SOI + frame(width=0), 'Invalid JPEG dimensions'), (SOI + frame(height=0), 'Invalid JPEG dimensions')])  # 0: DNL's
def test_jpeg_size_refuses(data, message):
    with pytest.raises(ValueError, match=f'^{re.escape(message)}$'):
        build.jpeg_size(data)


def test_source_sha256_hashes_every_input_by_path(tmp_path, monkeypatch):
    monkeypatch.setattr(build, 'ROOT', tmp_path)
    files = ['LICENSE', 'assets/icons/a.png', 'assets/b.jpg', 'patch/c.c', 'tools/d.py', 'tools/g.S',
             'docs/manual/build.py', 'docs/manual/guide.html']
    for name in files:
        (tmp_path/name).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path/name).write_text(name)
    for name in ('tools/note.txt', 'docs/other.md', 'test/x.py', 'tools/sub/deep.py'):
        (tmp_path/name).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path/name).write_text(name)
    expected = hashlib.sha256()
    for name in sorted(files):
        expected.update(name.encode() + b'\0')
        expected.update(name.encode())
    assert build.source_sha256() == expected.hexdigest()


def test_compile_helper(tmp_path, monkeypatch):
    commands = []
    def run(*args):
        commands.append(args)
        if args[0] == 'ld.lld':
            (tmp_path/'helper').write_bytes(b'linked')
    monkeypatch.setattr(build, 'run', run)
    monkeypatch.setattr(build, 'FLAGS', ['-a', '-mno-abicalls', '-b', '-G0'])
    cat = {'lib/libc.so': b'libc', 'usr/lib/libz.so': b'libz', 'lib/ld-2.28.so': b'loader'}.__getitem__
    assert build.compile_helper(tmp_path, cat, 'tool', 'helper', ['lib/libc.so', 'usr/lib/libz.so']) == b'linked'
    assert (tmp_path/'libc.so').read_bytes() == b'libc' and (tmp_path/'libz.so').read_bytes() == b'libz'
    assert (tmp_path/'ld-2.28.so').read_bytes() == b'loader'  # the stack guard's value
    objs = [tmp_path/'tool.o', tmp_path/'start.o']
    flags = ('clang', '-a', '-b', '-mnan=2008', '-mabs=2008', '-mabicalls', '-fstack-protector-strong', '-c')
    assert commands[:2] == [(*flags, build.ROOT/'patch/tool.c', '-o', objs[0]), (*flags, build.ROOT/'patch/start.c', '-o', objs[1])]
    assert commands[2] == ('ld.lld', '-m', 'elf32ltsmip', '-e', '__start', '--dynamic-linker', '/lib/ld-linux-mipsn8.so.1',
                           '--image-base=0x400000', '-z', 'noexecstack', '--gc-sections', '-s', '--hash-style=sysv', '--build-id=none',
                           *objs, tmp_path/'libc.so', tmp_path/'libz.so', tmp_path/'ld-2.28.so', '-o', tmp_path/'helper')


def test_assemble_commands(monkeypatch):
    commands = []
    def run(*args):
        commands.append(args)
        if args[0] == 'llvm-objcopy':
            args[-1].write_bytes(b'code')
        return ''
    monkeypatch.setattr(build, 'run', run)
    monkeypatch.setattr(build, 'symbols', lambda path: {'path': path.name})
    assert build.bt_silence() == (b'code', {'path': 's.elf'})
    cc, ld, objcopy = commands
    obj, elf, binary = cc[-1], ld[-1], objcopy[-1]
    assert (obj.name, elf.name, binary.name) == ('s.o', 's.elf', 's.bin') and obj.parent == elf.parent == binary.parent
    assert cc == ('clang', '--target=mipsel-linux-gnu', '-march=mips32r2', '-mno-abicalls', '-fno-pic', '-DBUDGET=192000', '-DSTATE=0x460000', '-c',
                  build.ROOT/'tools/bt_silence.S', '-o', obj)
    assert ld == ('ld.lld', '-m', 'elf32ltsmip', '-Ttext=0x450400', '-e', '0x450400', obj, '-o', elf)
    assert objcopy == ('llvm-objcopy', '-O', 'binary', '-j', '.text', elf, binary)


def test_got_names_each_slot(monkeypatch):
    # readelf -AW's GOT listing: an import by its name less the version, a local slot by the function at its address.
    # A slot holding no symbol's address (the lazy resolver's 0, a page) and the lines around the slots name nothing.
    listing = """Primary GOT:
 Canonical gp value: 00a40120

 Reserved entries:
   Address     Access  Initial Purpose
  00a38130 -32752(gp) 00000000 Lazy resolver

 Local entries:
   Address     Access  Initial
  00a3b89c -18564(gp) 005db5f0
  00a38140 -32736(gp) 00790000

 Global entries:
   Address     Access  Initial Sym.Val. Type    Ndx Name
  00a3f7c4  -2396(gp) 0077d110 0077d110 FUNC    UND strcpy@GLIBC_2.0
"""
    calls = []
    monkeypatch.setattr(build, 'run', lambda *args: calls.append(args) or listing)
    syms = {'toolsGetExternCover': 0x5db5f0, 'unknown': 0}
    assert build.got('demo', syms) == {'toolsGetExternCover': -18564, 'strcpy': -2396}
    assert calls == [('readelf', '-AW', 'demo')]


@pytest.mark.skipif(not shutil.which('llvm-objcopy'), reason='no LLVM')
def test_bt_silence():
    code, symbols = build.bt_silence()
    assert len(code) % 4 == 0 and len(code) > 0
    for name in ('timeout', 'fill', 'read'):
        assert build.BT_SILENCE <= symbols[name] < build.BT_SILENCE + len(code)
    assert symbols['timeout'] == build.BT_SILENCE  # its entry
    assert (symbols['quiet'], symbols['silent']) == (build.BT_SILENCE_STATE, build.BT_SILENCE_STATE + 4)


def test_bt_receive_pins_the_worker_and_only_hooks_idle_close_and_successful_open(monkeypatch):
    raw = image(0xa000, null=True)
    with pytest.raises(ValueError, match='Unexpected bluealsa-aplay'):
        build.patch_bt_receive(raw)
    monkeypatch.setattr(build, 'sha', lambda _: 'b23d32462cf3a8537ae257349b25934ace806fefb08710151b6505eeb3320b3a')
    sites = {0x406948: (0x409020, 'idle'), 0x406b88: (0x4092d0, 'ready')}
    for site, (old, _) in sites.items():
        struct.pack_into('<I', raw, build.fileoff(raw, site), build.jal(old))
    code, symbols = build.assemble('bt_receive', 0x420000, f'-DSILENCE_BYTES={build.BT_RECEIVE_BYTES}', '-DSTATE=0x430000')
    patched = build.patch_bt_receive(raw)
    (_, segment), (_, state) = build.segments(patched)[-2:]
    assert segment[2:] == (0x420000, 0x420000, len(code), len(code), 5, 0x10000) and patched[segment[1]:][:len(code)] == code
    assert (symbols['held'], symbols['silence']) == (0x430000, 0x430010)
    assert state[2:] == (0x430000, 0x430000, 4, 16 + 128 * 1024, 6, 0x10000) and patched[state[1]:] == b'\xff' * 4  # held: -1
    for site, (_, name) in sites.items():
        assert build.word(patched, site) == build.jal(symbols[name])
        struct.pack_into('<I', raw, build.fileoff(raw, site), build.jal(symbols[name]))
    header = build.segments(raw)[1][0]  # PT_NOTE's and the last slot
    raw[header:header+64] = patched[header:header+64]
    assert patched[:len(raw)] == raw


def bluealsa():
    raw = image(0x4e000, 0x400000, null=True)
    for caller, _ in build.BT_PCM_CALLERS:
        struct.pack_into('<I', raw, build.fileoff(raw, caller - 8), 0x0c10516c)  # jal io_poll_and_read_pcm, 0x4145b0
    for address, old, *_ in build.BT_SILENCE_SITES + build.BT_SUSPEND_SITES:
        struct.pack_into('<I', raw, build.fileoff(raw, address), old)
    struct.pack_into('<I', raw, build.fileoff(raw, build.BT_SINK_DEFAULT[0]), build.BT_SINK_DEFAULT[1])
    struct.pack_into('<I', raw, build.fileoff(raw, 0x4176e4), 0x02203025)  # AAC: move a2,s1
    struct.pack_into('<I', raw, build.fileoff(raw, 0x4176ec), 0x02403825)  # AAC: move a3,s2
    return bytes(raw)


@pytest.fixture
def silence(monkeypatch):
    symbols = {'timeout': build.BT_SILENCE, 'fill': build.BT_SILENCE + 8, 'read': build.BT_SILENCE + 16}
    monkeypatch.setattr(build, 'bt_silence', lambda: (b'\x11' * 24, symbols))
    return symbols


def payload(out):
    _, header = build.segments(out)[-2]
    assert header[:3] == (1, header[1], build.BT_DROP_PAYLOAD)
    return bytes(out[header[1]:header[1] + header[4]]), header


def test_patch_bluealsa_payload(silence):
    out = build.patch_bluealsa(bluealsa())
    data, header = payload(out)
    assert header[3] == build.BT_DROP_PAYLOAD and header[6] == 5
    at, state = build.segments(out)[-1]
    assert state == (1, state[1], build.BT_SILENCE_STATE, build.BT_SILENCE_STATE, 8, 8, 6, 0x10000) and out[state[1]:] == bytes(8)
    fill = build.BT_SILENCE - build.BT_DROP_PAYLOAD
    suspend = build.BT_SUSPEND - build.BT_DROP_PAYLOAD
    code, symbols = build.assemble('bt_suspend', build.BT_SUSPEND)
    assert data[fill:suspend] == (b'\x11' * 24).ljust(suspend - fill, b'\0')
    assert data[suspend:] == code
    for address, _, name in build.BT_SUSPEND_SITES:
        assert build.BT_SUSPEND <= symbols[name] < build.BT_SUSPEND + len(code)
        assert build.word(out, address) == build.j(symbols[name])
    # tools/bt_drop.S, zero-padded to BT_SILENCE: the words patch_bluealsa listed before it
    assert build.sha(data[:fill]) == 'd01ae08d18eb2ea6bf055f2ce2337573c20262ad5c204ee5667ff7a574235886'


def test_patch_bluealsa_hooks(silence):
    raw = bluealsa()
    out = build.patch_bluealsa(raw)
    assert struct.unpack_from('<2I', out, build.fileoff(raw, build.BT_DROP)) == (build.j(build.BT_DROP_PAYLOAD), 0)
    reset = build.BT_DROP_PAYLOAD + 21 * 4
    assert struct.unpack_from('<2I', out, build.fileoff(raw, build.BT_DROP_HANDLER)) == (build.j(reset), 0)
    # The AAC sender passes both elapsed-time offsets to the RTP writer on resume.
    assert build.word(out, 0x4176e4) == build.word(raw, 0x4176e4)
    assert build.word(out, 0x4176ec) == build.word(raw, 0x4176ec)
    expected = {0x41463c: build.j(silence['timeout']), 0x414664: build.j(silence['fill']), 0x414668: 0x00002825,
                0x414734: build.jal(silence['read']), 0x42d07c: 0x00414780}
    for address, new in expected.items():
        assert struct.unpack_from('<I', out, build.fileoff(raw, address))[0] == new


def test_patch_bluealsa_leaves_the_a2dp_sink_to_its_options(silence):
    raw = bluealsa()
    address, old, new = build.BT_SINK_DEFAULT
    assert struct.unpack_from('<I', build.patch_bluealsa(raw), build.fileoff(raw, address))[0] == new  # sh to sb
    bad = bytearray(raw)
    struct.pack_into('<I', bad, build.fileoff(raw, address), old ^ 1)
    with pytest.raises(ValueError, match=r'^0x\w+: unexpected instruction \(Bluetooth profile default\)$'):
        build.patch_bluealsa(bytes(bad))


def test_patch_bluealsa_refuses_a_moved_caller(silence):
    raw = bytearray(bluealsa())
    struct.pack_into('<I', raw, build.fileoff(raw, build.BT_PCM_CALLERS[3][0] - 8), 0)
    with pytest.raises(ValueError, match='^Bluetooth PCM caller mismatch$'):
        build.patch_bluealsa(bytes(raw))


@pytest.mark.parametrize('site', range(5))
def test_patch_bluealsa_refuses_a_moved_site(silence, site):
    raw = bytearray(bluealsa())
    struct.pack_into('<I', raw, build.fileoff(raw, build.BT_SILENCE_SITES[site][0]), 0xdead)
    with pytest.raises(ValueError, match=r'^0x\w+: unexpected instruction \(Bluetooth silence site\)$'):
        build.patch_bluealsa(bytes(raw))


@pytest.mark.parametrize('site', build.BT_SUSPEND_SITES)
def test_patch_bluealsa_refuses_a_moved_suspend_site(silence, site):
    raw = bytearray(bluealsa())
    struct.pack_into('<I', raw, build.fileoff(raw, site[0]), 0xdead)
    with pytest.raises(ValueError, match=r'^0x\w+: unexpected instruction \(Bluetooth suspend site\)$'):
        build.patch_bluealsa(bytes(raw))


def test_patch_bluealsa_silence_must_fit(silence, monkeypatch):
    monkeypatch.setattr(build, 'BT_SUSPEND', build.BT_SILENCE + 20)
    with pytest.raises(ValueError, match='^Bluetooth silence payload too long$'):
        build.patch_bluealsa(bluealsa())


def test_patch_bluealsa_payload_may_fill_its_room(silence, monkeypatch):
    words = 21 + 1 + sum(4 + (6 if offset is not None else 9) for _, offset in build.BT_PCM_CALLERS) + 2
    monkeypatch.setattr(build, 'BT_SILENCE', build.BT_DROP_PAYLOAD + words * 4)
    assert build.patch_bluealsa(bluealsa())
    monkeypatch.setattr(build, 'BT_SILENCE', build.BT_DROP_PAYLOAD + words * 4 - 4)
    with pytest.raises(ValueError, match='^Bluetooth DROP payload too long$'):
        build.patch_bluealsa(bluealsa())


def test_patch_bluealsa_names_itself_in_a_mapping_error(silence):
    raw = bytearray(bluealsa())
    struct.pack_into('<H', raw, 44, 2)  # no final PT_NULL slot
    with pytest.raises(ValueError, match='^bluealsa: no final PT_NULL slot$'):
        build.patch_bluealsa(bytes(raw))


def test_patch_bluealsa_payload_must_fit(silence, monkeypatch):
    monkeypatch.setattr(build, 'BT_SILENCE', build.BT_DROP_PAYLOAD + 8)
    with pytest.raises(ValueError, match='^Bluetooth DROP payload too long$'):
        build.patch_bluealsa(bluealsa())


# The TagLib cover library's layout (test/m4b.py): the M4A test's beq at SITE to the MP4 extractor
# (0x1040004a, to SITE + 4 + 0x4a * 4), the next format's test after its delay slot, gp and strcasecmp's GOT slot.
SITE, MP4, NEXT, GP, STRCASECMP = 0x125ac, 0x126d8, 0x125b4, 0x327e0, 0x327e0 - 0x7e90


def taglib():
    lib = program((1, 0x1000, 0x12000, 0x12000, 0x1000, 0x1000, 5, 0x1000), (1, 0x2000, 0x2a000, 0x2a000, 0x1000, 0x1000, 5, 0x1000),
                  (0, 0, 0, 0, 0, 0, 5, 0x1000), size=0x3000)
    struct.pack_into('<I', lib, build.fileoff(lib, SITE), 0x1040004a)
    return bytes(lib)


@pytest.fixture
def tag_c(monkeypatch):
    lib = taglib()
    monkeypatch.setattr(build, 'TAG_C_SHA', hashlib.sha256(lib).hexdigest())  # the pin is stock's library
    return lib


mips = runpy.run_path(str(pathlib.Path(__file__).resolve().parents[1]/'mips.py'))  # test/'s harness


def dispatch(lib, ext, load):
    """Where lib's cover dispatch goes for ext, entered at SITE with strcasecmp's answer for m4a in v0,
    loaded at load; and what else strcasecmp was asked to compare ext with."""
    from unicorn import UC_HOOK_CODE
    from unicorn.mips_const import (UC_MIPS_REG_A0, UC_MIPS_REG_A1, UC_MIPS_REG_GP, UC_MIPS_REG_PC, UC_MIPS_REG_RA,
                                    UC_MIPS_REG_S0, UC_MIPS_REG_SP, UC_MIPS_REG_V0)
    scratch = 0x2000000
    gc.collect()  # a hooked Unicorn is in a cycle, and holds 1 GB of address space until it's collected
    u = mips['machine'](lib, scratch, load)
    strcasecmp, name, sp = scratch, scratch + 0x100, scratch + 0x8000
    mips['word'](u, load + STRCASECMP, strcasecmp)  # as the loader fills the GOT
    mips['word'](u, sp + 16, load + GP)  # o32: the caller's gp, saved
    u.mem_write(name, ext.encode() + b'\0')
    for reg, value in ((UC_MIPS_REG_S0, name), (UC_MIPS_REG_GP, load + GP), (UC_MIPS_REG_SP, sp),
                       (UC_MIPS_REG_V0, int(ext.lower() != 'm4a'))):
        u.reg_write(reg, value)
    compared, reached = [], []

    def string(p):
        return bytes(u.mem_read(p, 16)).split(b'\0')[0]

    def hook(u, address, size, _):
        if address == strcasecmp:
            a, b = string(u.reg_read(UC_MIPS_REG_A0)), string(u.reg_read(UC_MIPS_REG_A1))
            compared.append(b)
            u.reg_write(UC_MIPS_REG_V0, int(a.lower() != b.lower()))
            u.reg_write(UC_MIPS_REG_PC, u.reg_read(UC_MIPS_REG_RA))
        elif address - load in (MP4, NEXT):
            reached.append(address - load)
            u.emu_stop()
    u.hook_add(UC_HOOK_CODE, hook)
    u.emu_start(load + SITE, 0, count=32)
    return reached, compared


@pytest.mark.parametrize('load', [0, 0x7700000])  # a shared library goes anywhere
@pytest.mark.parametrize('ext,goes,compared', [
    ('m4a', MP4, []), ('M4A', MP4, []), ('m4b', MP4, [b'm4b']), ('M4B', MP4, [b'm4b']), ('m4B', MP4, [b'm4b']),
    ('mp3', NEXT, [b'm4b']), ('m4bx', NEXT, [b'm4b']), ('m4', NEXT, [b'm4b'])])
def test_patch_m4b_cover_sends_m4b_to_the_mp4_extractor(tag_c, load, ext, goes, compared):
    assert dispatch(build.patch_m4b_cover(tag_c), ext, load) == ([goes], compared)


def test_cover_dispatch_without_the_patch():
    assert dispatch(taglib(), 'm4b', 0) == ([NEXT], []) and dispatch(taglib(), 'm4a', 0) == ([MP4], [])


def test_patch_m4b_cover_segment(tag_c):
    out = build.patch_m4b_cover(tag_c)
    at, header = build.segments(out)[-1]
    offset = header[1]
    assert header == (1, offset, 0x30000, 0x30000, 48, 48, 5, 0x10000)  # read and execute: nothing in it changes
    assert offset % 0x10000 == 0 and offset >= len(tag_c) and len(out) == offset + 48
    assert out[len(tag_c):offset] == bytes(offset - len(tag_c)) and isinstance(out, bytes)
    assert build.sha(out[offset:]) == 'a9f3205b7b2a2d884d56614bb7f293cc25259b4b138eba82d27740d73d61d457'  # tools/m4b_cover.S
    # in the library itself, only the M4A branch and the PT_NULL slot change
    site = build.fileoff(tag_c, SITE)
    rest = bytearray(out[:len(tag_c)])
    assert rest[site:site + 4] != tag_c[site:site + 4]
    rest[site:site + 4], rest[at:at + 32] = tag_c[site:site + 4], tag_c[at:at + 32]
    assert rest == tag_c


def test_patch_m4b_cover_wants_the_pinned_library():
    with pytest.raises(ValueError, match='^Unexpected TagLib cover library$'):
        build.patch_m4b_cover(taglib())


def test_patch_m4b_cover_wants_the_m4a_branch(monkeypatch):
    lib = bytearray(taglib())
    struct.pack_into('<I', lib, build.fileoff(lib, SITE), 0x1040004b)
    monkeypatch.setattr(build, 'TAG_C_SHA', hashlib.sha256(lib).hexdigest())
    with pytest.raises(ValueError, match=r'^0x\w+: unexpected instruction \(TagLib M4A cover branch\)$'):
        build.patch_m4b_cover(bytes(lib))


def test_patch_m4b_cover_names_itself_in_a_mapping_error(monkeypatch):
    raw = bytearray(taglib())
    struct.pack_into('<H', raw, 44, 2)  # no final PT_NULL slot
    monkeypatch.setattr(build, 'TAG_C_SHA', build.sha(raw))
    with pytest.raises(ValueError, match='^TagLib cover: no final PT_NULL slot$'):
        build.patch_m4b_cover(bytes(raw))


def test_the_dlna_library_is_the_known_one_and_only_its_words_change(monkeypatch):
    raw = program((1, 0, 0, 0, 0x268000, 0x268000, 5, 0x1000), size=0x268000)
    expected = raw.copy()
    for at, old, new in build.DLNA_REQUESTS:
        struct.pack_into('<I', raw, at, old), struct.pack_into('<I', expected, at, new)
    with pytest.raises(ValueError, match='^Unexpected DLNA library$'):
        build.patch_dlna(bytes(raw))
    monkeypatch.setattr(build, 'DLNA_SHA', build.sha(raw))
    assert build.patch_dlna(bytes(raw)) == bytes(expected)


def test_patch_id3_frames_changes_only_the_two_empty_frame_checks_the_pic_size_the_chapters_and_the_ape_tag_s(monkeypatch):
    raw = program((1, 0x1000, 0x50000, 0x50000, 0x4f000, 0x4f000, 5, 0x1000), size=0x50000)
    # The nine instructions in the file, at a different offset from their loaded addresses.
    words = [(0xe2a0, 0x0040b825, 0x24570001), (0x13d0c, 0x1040005c, 0), (0x215d4, 0x00402825, 0x2445fffc),
             (0x34ff0, 0x1440ffa3, 0x1000ffa3), (0x38550, 0x1440ff70, 0x1000ff70),
             (0x4e440, 0x8f998f5c, 0x2442ffdf), (0x4e444, 0x0320f809, 0x3c0301e0), (0x4e448, 0x00408825, 0x0043102b), (0x4e44c, 0x0051102b, 0)]
    expected = raw.copy()
    for offset, old, new in words:
        struct.pack_into('<I', raw, offset, old)
        struct.pack_into('<I', expected, offset, new)
    with pytest.raises(ValueError, match='^Unexpected TagLib library$'):
        build.patch_id3_frames(bytes(raw))
    monkeypatch.setattr(build, 'TAGLIB_SHA', build.sha(raw))
    lengths = []
    monkeypatch.setattr(build, 'patch_lengths', lengths.append)  # the test below
    out = build.patch_id3_frames(bytes(raw))
    assert isinstance(out, bytes) and out == expected == lengths[0]


def test_patch_lengths_changes_only_its_30_words():
    raw = program((1, 0x1000, 0x92000, 0x92000, 0x71000, 0x71000, 5, 0x1000), size=0x72000)
    expected = raw.copy()
    words = {  # loaded address: stock's, ours
        0x92ebc: ('02402025 0050102b', '02602025 0051102b'),
        0xb90a8: ('16e0ffdc 8f9983cc 1200ffdb 00002825', '16e0ffdb 2602ffff 2c421000 1040ffd8'),
        0xbf014: ('1220ffb4', '8fa30030'),
        0xbf01c: ('8fa30030 2471ffe8 3c03000f 3463ffe9 0223182b 1060003f 8fa30044',
                  '2464ffe8 00041d02 14600042 8fa30044 1220ffae 00808825 00000000'),
        0xefcd0: ('26060010 02402825 0320f809 02a02025 8fbc0010', '28e20000 0002380b 02402825 1000ffc5 26060010'),
        0x10155c: ('00759021', '00759025'), 0x101570: ('00529021', '00529025'),
        0x101ee4: ('02c32021', '02c32025'), 0x101eec: ('00641821 03c3202a', '00641825 03c3202b'),
        0x102148: ('02832021', '02832025'), 0x102150: ('00641821 03c3202a', '00641825 03c3202b'),
        0x102714: ('02c32021', '02c32025'), 0x10271c: ('00641821 03c3202a', '00641825 03c3202b'),
    }
    for at, (old, new) in words.items():
        for image, text in (raw, old), (expected, new):
            image[at-0x91000:at-0x91000+len(text.split())*4] = b''.join(int(w, 16).to_bytes(4, 'little') for w in text.split())
    build.patch_lengths(raw)
    assert raw == expected


RANGES = ['#define BOLD_RANGES {0x20,0x7e}', '#define CLASSIC_LIGHT_RANGES {0x20,0x7e,0x2013,0x2014}']


def test_playlist_import_checks_the_parser_before_deleting_a_list():
    data = image()
    first, reload, result, parse, songs, advance = build.M3U_IMPORT
    lw = {name: 0x8f990000 + i * 4 for i, name in enumerate(
        ['deque_at', 'checkPlayListByName', 'load_localclass_list', 'toolsParseM3u8Format', 'deque_size',
         *(n for n, *_ in build.M3U_IO)])}
    ps = {name: 0xb10000 + i * 32 for i, name in enumerate(
        ['addon_m3u_at', 'ringnav_localclass', *(e for _, e, *_ in build.M3U_IO)])}

    def put(at, *words):
        struct.pack_into(f'<{len(words)}I', data, build.fileoff(data, at), *words)

    call, gp = 0x0320f809, 0x8fbc0010
    put(first, lw['deque_at'], 0x02802825, call, 0x02202025, gp, lw['checkPlayListByName'])
    put(reload, 0x0411eb5d)
    put(result, 0x16a20017)
    put(parse, lw['deque_at'], 0x02802825, call, 0x02202025, gp, lw['toolsParseM3u8Format'],
        0x8f92a95c, call, 0x8c44000c, gp, lw['deque_size'])
    put(advance, lw['load_localclass_list'], 0x3404f00b, 0x0411eb24, 0x26940001)
    for name, _, *calls in build.M3U_IO:
        for at in calls:
            put(at - {0x5d9f70: 12, 0x5d9ee8: 16}.get(at, 4), lw[name])
            put(at, call)
    moved = data.copy()
    struct.pack_into('<I', moved, build.fileoff(moved, 0x5d9e88), lw['feof'])
    with pytest.raises(ValueError, match='expected fclose'):
        build.patch_m3u_import(moved, lw, ps)
    build.patch_m3u_import(data, lw, ps)
    assert build.word(data, first + 4) == build.jal(ps['addon_m3u_at'])
    assert build.word(data, first + 12) == ipod.branch(0x10400000, first + 12, advance)
    assert build.word(data, reload) == 0
    assert build.word(data, parse) == ipod.branch(0x06a10000, parse, songs)
    for _, entry, *calls in build.M3U_IO:
        assert all(build.word(data, at) == build.jal(ps[entry]) for at in calls)


def stock_h(dev=0, repo=build.REPO):
    from theme import builtins
    context = {name: f'0x{0x700000 + 16 * i:x}u' for i, name in enumerate(build.CONTEXT_DATA)}  # as demo's symbols
    return build.stock_header(context, RANGES, builtins(), dev, repo)


@pytest.mark.parametrize('dev,beta,repo,version,tag,flag', [(0, 0, build.REPO, build.VERSION, build.VERSION, '0'),
                                                            (0, 2, build.REPO, f'{build.VERSION} beta 2', build.VERSION, '0'),
                                                            (7, 2, 'someone/q2-fork', f'{build.VERSION} dev 7', '', '1')])
def test_stock_header_versions(dev, beta, repo, version, tag, flag, monkeypatch):
    monkeypatch.setattr(build, 'BETA', beta)
    header = stock_h(dev, repo)
    lines = header.splitlines()
    assert header.endswith('\n') and all(line.startswith('#define ') for line in lines)
    macros = dict(line.split(' ', 2)[1:] for line in lines)
    assert len(macros) == len(lines) and [f'#define {name} {macros[name]}' for name in ('BOLD_RANGES', 'CLASSIC_LIGHT_RANGES')] == RANGES
    assert macros['Q2POD_VERSION'] == f'"{version}"' and macros['Q2POD_DEV'] == flag
    assert macros['Q2POD_TAG'] == f'"{tag}"'  # a dev build has none, and takes any release
    assert macros['Q2POD_REPO'] == f'"{repo}"'
    assert macros['Q2POD_UA'] == f'"Q2Pod/{build.VERSION} (https://github.com/DiamondBond/q2-pod)"'  # the app's contact, not the fork's
    assert macros['bt_showcoding'] == '((const unsigned char *)0x700000u)'


@pytest.mark.skipif(not shutil.which('clang'), reason='no clang')
def test_stock_header_is_c(tmp_path, monkeypatch):
    """stock.h as the payload's C reads it: built into a host library whose data ctypes reads back."""
    monkeypatch.setattr(build, 'BETA', 0)
    import art
    import ipod
    import theme
    themes = theme.builtins()
    (tmp_path/'stock.h').write_text(stock_h())
    (tmp_path/'h.c').write_text(f'''#include "stock.h"
const int h_ints[] = {{RING_STEP, THEME_N, THEME_KEYS, Q2POD_DEV}};
const char *const h_strings[] = {{TAKEOVER_FLAG, STOCK_VERSION, Q2POD_VERSION, Q2POD_TAG, Q2POD_REPO, Q2POD_UA}};
const char *const h_zones[] = TIMEZONE_NAMES;
const char *const h_cities[] = TIMEZONE_CITIES;
const int h_order[] = TIMEZONE_ORDER;
const char h_icons[] = SETTINGS_ICON_NAMES;
const char h_lit[] = QS_LIT;
const unsigned char *const h_context[] = {{{', '.join(build.CONTEXT_DATA)}}};
const unsigned char *const h_round[] = ROUND_COVER;
const unsigned short h_bold[] = BOLD_RANGES;
const unsigned long h_sizes[] = {{sizeof h_zones / sizeof *h_zones, sizeof h_cities / sizeof *h_cities,
    sizeof h_order / sizeof *h_order, sizeof h_icons, sizeof h_lit, sizeof h_round / sizeof *h_round, sizeof h_bold / sizeof *h_bold}};
''')
    subprocess.run(['clang', '-shared', '-fPIC', '-std=c11', '-Wall', '-Wextra', '-Werror', str(tmp_path/'h.c'), '-o', str(tmp_path/'h.so')],
                   check=True)
    lib = ctypes.CDLL(str(tmp_path/'h.so'))

    def array(kind, name, n):
        return list((kind * n).in_dll(lib, name))
    zones, cities, order, icons, lit, rounds, bold = array(ctypes.c_ulong, 'h_sizes', 7)
    assert array(ctypes.c_int, 'h_ints', 4) == [build.RING_STEP, len(themes), len(theme.theme_keys(themes)), 0]
    assert [s.decode() for s in array(ctypes.c_char_p, 'h_strings', 6)] == [
        build.TAKEOVER_FLAG, 'V1.39', build.VERSION, build.VERSION, build.REPO, f'Q2Pod/{build.VERSION} (https://github.com/DiamondBond/q2-pod)']
    assert [s.decode() for s in array(ctypes.c_char_p, 'h_zones', zones)] == [zone for _, zone in build.TIMEZONES]
    # each row's city, its label after the offset
    cities = [s.decode() for s in array(ctypes.c_char_p, 'h_cities', cities)]
    assert len(cities) == len(build.TIMEZONES) and "St. John's" in cities
    assert all(re.fullmatch(rf'GMT[+-]\d+(:\d\d)? {re.escape(city)}', label) for (label, _), city in zip(build.TIMEZONES, cities))
    # every saved index once, west to east by standard offset, then by label
    order = array(ctypes.c_int, 'h_order', order)
    rows = [(build.timezone_offset(build.TIMEZONES[i][0]), build.TIMEZONES[i][0]) for i in order]
    assert sorted(order) == list(range(len(build.TIMEZONES))) and rows == sorted(rows)
    # named_in's lists: NUL-separated names, an empty one last
    icons, lit = ((ctypes.c_char * n).in_dll(lib, name).raw for n, name in ((icons, 'h_icons'), (lit, 'h_lit')))
    assert icons.endswith(b'\0\0') and all(n.endswith('.png') for n in ipod.SETTINGS_ICONS)
    assert sorted(icons[:-2].split(b'\0')) == sorted(n.removesuffix('.png').encode() for n in ipod.SETTINGS_ICONS)
    assert lit.endswith(b'\0\0') and lit[:-2].split(b'\0') == [f'drop_{n}'.encode() for n, (_, on, _) in art.QS_BUTTONS.items() if on]
    assert array(ctypes.c_void_p, 'h_context', len(build.CONTEXT_DATA)) == [0x700000 + 16 * i for i in range(len(build.CONTEXT_DATA))]
    # by radius: r rows of r pixels for each corner, NULL between
    assert rounds == max(art.CORNERS) + 1
    for r, p in enumerate(array(ctypes.c_void_p, 'h_round', rounds)):
        assert (ctypes.string_at(p, r * r) if p else None) == (bytes(art.corner_cover(r)) if r in art.CORNERS else None)
    assert array(ctypes.c_ushort, 'h_bold', bold) == [0x20, 0x7e]


@pytest.mark.parametrize('fault', [None, 'members', 'model'])
def test_read_stock_streams_the_rootfs_and_keeps_the_member_metadata(tmp_path, monkeypatch, fault):
    info = b'Other\nV1.39\n' if fault == 'model' else b'Shanling Q2\nV1.39\n'
    files = {'firmware_v20.info': info, 'recovery-update': None,
             'recovery-update/xImage': b'kernel', 'recovery-update/rootfs.squashfs': b'R' * 1048577}
    if fault == 'members': del files['recovery-update/xImage']
    tar = io.BytesIO()
    with tarfile.open(fileobj=tar, mode='w') as t:
        for name, data in files.items():
            m = tarfile.TarInfo(name)
            m.mtime = 123456
            if data is None: m.type = tarfile.DIRTYPE
            else: m.size = len(data)
            t.addfile(m, io.BytesIO(data) if data is not None else None)
    stock, sq = tmp_path/'stock.zip', tmp_path/'stock.squashfs'
    with zipfile.ZipFile(stock, 'w', zipfile.ZIP_DEFLATED) as z:
        z.writestr('Q2 Firmware V1.39/update.tar', tar.getvalue())
    monkeypatch.setattr(build, 'ZIP_SHA', hashlib.sha256(stock.read_bytes()).hexdigest())
    read = zipfile.ZipExtFile.read

    def bounded(stream, n=-1):
        assert 0 < n <= 1 << 20
        return read(stream, n)

    monkeypatch.setattr(zipfile.ZipExtFile, 'read', bounded)
    if fault:
        with pytest.raises(ValueError, match='Unexpected package members' if fault == 'members' else 'Wrong model/version'):
            build.read_stock(stock, sq)
        return
    members, blobs = build.read_stock(stock, sq)
    assert [m.name for m in members] == list(files) and all(m.mtime == 123456 for m in members)
    assert blobs == {'firmware_v20.info': info, 'recovery-update/xImage': b'kernel'}
    assert sq.read_bytes() == files['recovery-update/rootfs.squashfs']


@pytest.mark.parametrize('failure', ['write', 'readback', 'rename'])
def test_an_interrupted_update_never_gets_its_final_name(tmp_path, monkeypatch, failure):
    dest = tmp_path/'update.tar'

    def fail(*args):
        assert not dest.exists()
        raise OSError(failure)

    def members():
        yield tarfile.TarInfo('firmware_v20.info')
        if failure == 'write':
            # Staging under the output keeps the final rename on the same filesystem.
            assert any(p.is_file() for p in tmp_path.rglob('*'))
            fail()  # the first member has already been written

    blobs = {'firmware_v20.info': b'Q2\n'}
    with monkeypatch.context() as fault:
        if failure == 'readback':
            fault.setattr('thirdparty.sha256', fail)
        if failure == 'rename':
            fault.setattr(pathlib.Path, 'replace', fail)
        with pytest.raises(OSError, match=f'^{failure}$'):
            build.write_update(tmp_path, members(), blobs)
    assert not list(tmp_path.iterdir())
    digest = build.write_update(tmp_path, [tarfile.TarInfo('firmware_v20.info')], blobs)
    assert digest == hashlib.sha256(dest.read_bytes()).hexdigest()


def test_write_update_preserves_stock_metadata_and_uses_the_new_sizes(tmp_path):
    folder = tarfile.TarInfo('recovery-update')
    folder.type, folder.mode = tarfile.DIRTYPE, 0o755
    rootfs = tarfile.TarInfo('recovery-update/rootfs.squashfs')
    rootfs.size, rootfs.mtime = 1, 123456789
    data = b'R' * 513
    digest = build.write_update(tmp_path, [folder, rootfs], {rootfs.name: data})
    dest = tmp_path/'update.tar'
    assert list(tmp_path.iterdir()) == [dest]
    raw = dest.read_bytes()
    assert raw.startswith(folder.tobuf(format=tarfile.GNU_FORMAT))
    assert digest == hashlib.sha256(raw).hexdigest()
    with tarfile.open(dest) as archive:
        directory, image = archive.getmembers()
        assert directory.isdir() and directory.name == folder.name and directory.mode == 0o755
        assert image.name == rootfs.name and image.mtime == 123456789 and image.size == len(data)
        payload = archive.extractfile(image)
        assert payload is not None and payload.read() == data


def test_build_refuses_a_zip_that_is_not_the_audited_one(tmp_path):
    zip_path = tmp_path/'stock.zip'
    zip_path.write_bytes(b'not the audited ZIP')
    with pytest.raises(ValueError, match='^Unsupported ZIP: SHA-256 differs from audited original$'):
        build.build(zip_path, tmp_path/'out', None)


@pytest.mark.parametrize('version,beta', [('1.7.10', 0), ('1.7', 0), ('1.7.6.0', 0), ('10.7.6', 0), ('17.6', 0), ('1.76', 0),
                                          ('1.x.6', 0), ('1-7-6', 0), ('1.8.0', 10), ('1.8.0', -1)])
def test_build_refuses_a_version_not_of_three_single_digits(tmp_path, monkeypatch, version, beta):
    # 17.6 and 1.76 pack to a 5-character tag too, so the tag's length alone let them through; refused before the ZIP is read
    monkeypatch.setattr(build, 'VERSION', version)
    monkeypatch.setattr(build, 'BETA', beta)
    with pytest.raises(ValueError, match='^VERSION must be three single digits'):
        build.build(tmp_path/'no such.zip', tmp_path/'out', None)
    assert not (tmp_path/'out').exists()


@pytest.mark.parametrize('version,beta,ok', [('1.8.0', 0, True), ('1.8.0', 2, True), ('0.0.1', 9, True), ('9.9.9', 0, True),
                                             ('17.6', 0, False), ('1.8.0', 10, False)])
def test_version_ok(version, beta, ok):
    assert build.version_ok(version, beta) == ok


@pytest.mark.parametrize('lines, built', [('API_KEY=' + 'ab' * 16 + '\nAPI_SECRET=' + '0f' * 16 + '\n', True),
                                          ('API_KEY=' + 'ab' * 16 + '\n', False), (None, False)])
def test_lastfm_app_builds_in_the_pair_xored_with_its_pad_or_nothing(tmp_path, monkeypatch, lines, built):
    """lastfm_app.h's rows are the pad, then the key and the secret XORed with it: neither is in the header as text.
    Half a pair, or no file, writes no header."""
    ini = tmp_path/'lastfm.ini'
    if lines is not None:
        ini.write_text(lines)
    monkeypatch.setenv('Q2_LASTFM', str(ini))
    build.lastfm_app(tmp_path)
    header = tmp_path/'lastfm_app.h'
    assert header.exists() == built
    if built:
        pad, key, secret = (bytes(map(int, r.split(','))) for r in re.findall(r'\{([0-9,]+)\}', header.read_text()))
        assert bytes(a ^ b for a, b in zip(key, pad)) == b'ab' * 16 and bytes(a ^ b for a, b in zip(secret, pad)) == b'0f' * 16
        assert 'abab' not in header.read_text() and '0f0f' not in header.read_text()


@pytest.mark.parametrize('missing', ['API_KEY', 'API_SECRET', None])
def test_lastfm_retry_drops_an_old_header_when_the_pair_is_incomplete(tmp_path, monkeypatch, capsys, missing):
    ini = tmp_path/'lastfm.ini'
    monkeypatch.setenv('Q2_LASTFM', str(ini))
    lines = 'API_KEY=' + 'ab' * 16 + '\nAPI_SECRET=' + '0f' * 16 + '\n'
    ini.write_text(lines)
    build.lastfm_app(tmp_path)
    header = tmp_path/'lastfm_app.h'
    assert header.exists()
    if missing:
        ini.write_text(re.sub(missing + r'=\S+', missing + '= ', lines))
    else:
        ini.unlink()
    build.lastfm_app(tmp_path)
    assert not header.exists()
    assert capsys.readouterr().out == (f'{ini} has no {missing}: no Last.fm pair built in\n' if missing else '')


def strings_table(*pairs):
    """A strings/*.bin as relabel reads it: a u16 0, a u16 pair count, a u32 offset to each key and value, then the strings."""
    body, offsets = b'', []
    for s in [t for pair in pairs for t in pair]:
        offsets.append(4 + 8 * len(pairs) + len(body))  # past the header: 4 bytes and 8 a pair
        body += s.encode() + b'\0'
    return struct.pack('<HH', 0, len(pairs)) + struct.pack(f'<{len(offsets)}I', *offsets) + body


def test_string_chars_reads_each_key_and_text_of_a_table():
    assert build.string_chars(strings_table(('History_record', '历史记录'), ('a', 'é'))) == set(map(ord, 'History_record历史记录aé'))


def test_cjk_codec_chars_are_the_codecs_characters_in_their_byte_ranges():
    chars = build.cjk_codec_chars()
    assert {'中', '日', '한', '「', '一'} <= {chr(c) for c in chars}  # GB2312, JIS X 0208, KS X 1001, Big5 level 1
    assert not any(c < 0x80 for c in chars)


@pytest.mark.parametrize('keep, kept', [('common', {'中', 'A'}), ('minimal', {'A'}), ('full', {'中', 'A'})])
def test_cjk_keep_follows_cjk_keep(monkeypatch, keep, kept):
    monkeypatch.setattr(build, 'CJK_KEEP', keep)
    rare = '\U00020000'  # a block character no codec or string has: dropped unless full
    keeps = build.cjk_keep({ord('A')})
    assert keeps(ord('A')) and keeps(ord('é')) and keeps(0x2116) == 1 and (keeps(ord('中')) == ('中' in kept))
    assert keeps(0x10000) and (keeps(ord(rare)) == (keep == 'full'))


def test_cjk_drop_bits_are_lsb_first_over_the_blocks_only():
    bits = build.cjk_drop_bits(lambda c: c in (0x1100, 0x1101, 0x1200, 0xfaff))
    assert bits[0] == 0b11 and bits[(0xfaff - 0x1100) >> 3] == 1 << ((0xfaff - 0x1100) & 7)
    assert sum(bin(b).count('1') for b in bits) == 3  # 0x1200 is no block: no bit
    index, pages = build.cjk_drop_pages(bits)  # the first and last pages have bits, the 232 between one empty page
    assert len(index) == 234 and index[0] == 0 and index[1] == index[-2] == 1 and index[-1] == 2 and len(pages) == 3
    assert build.cjk_drop_macro(bits).startswith('#define CJK_DROPPED {{0x3,')
    assert build.cjk_drop_macro(bits).endswith('\n#define CJK_PAGES {0,1,' + '1,' * 231 + '2}')


def cjk_test_font(chars):
    """A TrueType font with a box for each of chars (its own cmap), names and metrics as FontBuilder writes them."""
    from fontTools.fontBuilder import FontBuilder
    from fontTools.pens.ttGlyphPen import TTGlyphPen
    names = ['.notdef'] + [f'g{c:x}' for c in chars]

    def box():
        pen = TTGlyphPen(None)
        pen.moveTo((0, 0)), pen.lineTo((0, 500)), pen.lineTo((500, 500)), pen.closePath()
        return pen.glyph()

    fb = FontBuilder(1000, isTTF=True)
    fb.setupGlyphOrder(names)
    fb.setupCharacterMap({c: f'g{c:x}' for c in chars})
    fb.setupGlyf({n: box() for n in names})
    fb.setupHorizontalMetrics({n: (500, 0) for n in names})
    fb.setupHorizontalHeader(ascent=800, descent=-200)
    fb.setupNameTable({'familyName': 'Cut', 'styleName': 'Regular'})
    fb.setupOS2()
    fb.setupPost()
    out = io.BytesIO()
    fb.save(out)
    return out.getvalue()


def test_cut_font_keeps_the_chosen_characters_and_the_name_table():
    from fontTools.ttLib import TTFont
    font = cjk_test_font([0x41, 0x4e00, 0x4e02, 0x3042, 0x20000])
    cut = build.cut_font(font, lambda c: c in (0x41, 0x4e00))
    assert set(TTFont(io.BytesIO(cut)).getBestCmap()) == {0x41, 0x4e00}
    assert build.font_names(cut) == build.font_names(font)


def test_cjk_fonts_cuts_default_and_packs_every_block_character_with_the_drop_bitmap():
    from fontTools.ttLib import TTFont

    def cmap(data):
        return set(TTFont(io.BytesIO(data)).getBestCmap())
    font = cjk_test_font([0x41, 0x4e00, 0x4e02, 0x3042, 0x20000])
    cut, pack, macro = build.cjk_fonts(font, build.string_chars(strings_table(('A', '丂'))))  # stock's own: kept, codecs or not
    assert cmap(cut) == {0x41, 0x4e00, 0x3042, 0x4e02}  # 一 and あ are in the codecs, 丂 in stock's strings; U+20000 goes
    assert cmap(pack) == {0x4e00, 0x4e02, 0x3042, 0x20000}  # cjk.ttf: every block character, the same glyphs
    assert macro.startswith('#define CJK_DROPPED {') and macro.endswith('}')
    assert build.font_names(cut) == build.font_names(pack) == build.font_names(font)


def test_cjk_fonts_full_cuts_nothing_above_u_ffff_either(monkeypatch):
    from fontTools.ttLib import TTFont
    monkeypatch.setattr(build, 'CJK_KEEP', 'full')
    cut, pack, macro = build.cjk_fonts(cjk_test_font([0x41, 0x4e02, 0x20000]), set())
    assert set(TTFont(io.BytesIO(cut)).getBestCmap()) == {0x41, 0x4e02, 0x20000}


BLUETOOTHD_SHA = '75282531b4c8f7ad5bfaa41a50b5ed0ab0b4c0974136df13b456300f2a2da6ee'


def bluetooth_daemon():
    """Stock's hook sites, with its file offsets mapped at the same offsets in memory."""
    raw = program((1, 0, 0, 0, 0x13f000, 0x13f000, 5, 0x1000), NULL, size=0x13f000)
    for offset, word, _ in build.CODEC_RECORD + build.LINK_LOSS + build.REPLY_SIZES: struct.pack_into('<I', raw, offset, word)
    for offset, word in [(0x11f6dc, 0x38c14), (0x3d0bc, 0x24040044), (0x3d260, 0x8f9995b0),
                         (0x39c38, 0x8f8595b0), (0x3e930, 0x8e110000),
                         (0x3e934, 0x9622002e), (0x3d474, 0x34440106), (0x3d488, 0x34422106),
                         (0x39ac8, 0x24490009), (0x39acc, 0x2463ffff), (0x39ad0, 0x306300ff), (0x39ad4, 0x00694821), (0x39ad8, 0x24420008),
                         (0x3e2c0, 0x10400018), (0x3e270, 0x10920041), (0x3e370, 0x027e1821), (0x3e374, 0x03c01025), (0x3e378, 0x24040001),
                         (0x3e388, 0x00441004), (0x36b50, 0x8f828548), (0x36b5c, 0x2442ba14), (0x3e538, 0x8f878548), (0x3e548, 0x24e7b90c)]:
        struct.pack_into('<I', raw, offset, word)
    return bytes(raw)


@pytest.mark.skipif(not all(map(shutil.which, ('clang', 'llvm-objcopy', 'readelf'))), reason='need clang, llvm-objcopy and readelf')
def test_bluetooth_player(tmp_path, monkeypatch):
    raw = bluetooth_daemon()
    with pytest.raises(ValueError, match='Unexpected bluetoothd'):
        build.patch_avrcp(tmp_path, raw)
    monkeypatch.setattr(build, 'sha', lambda _: BLUETOOTHD_SHA)
    patched = build.patch_avrcp(tmp_path, raw)
    assert patched[0x3bf74:0x3c260] != raw[0x3bf74:0x3c260]
    assert struct.unpack_from('<I', patched, 0x11f6dc)[0] == 0x140100
    assert struct.unpack_from('<I', patched, 0x3d260)[0] == 0x27991be0  # disconnect
    assert struct.unpack_from('<I', patched, 0x39c38)[0] == 0x27851be0  # adapter removal
    _, ph = build.segments(patched)[-1]
    assert ph[6] == 5
    for name, addr in [('disconnect', 0x140000), ('subscribe', 0x140100), ('tick', 0x140500), ('change', 0x140900), ('elements', 0x140d00), ('items', 0x140f00)]:
        code = (tmp_path / (name + '.bin')).read_bytes()
        offset = ph[1] + addr - ph[2]
        assert code and patched[offset:offset + len(code)] == code
    with pytest.raises(ValueError, match='position hook mismatch'):
        build.patch_avrcp(tmp_path, raw[:0x39c38] + bytes(4) + raw[0x39c3c:])
