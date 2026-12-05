"""The library scan's step into a subfolder (patch/scan_subfolder.c): a listing of its own."""
import ctypes as C

from conftest import O

PARENT, OWN = 0x1000, 0x2000


def test_a_subfolder_lists_into_its_own_deque(fw):
    listing = C.c_void_p.from_address(O['SCAN_LISTING'])
    steps: list[tuple] = []
    was, listing.value = listing.value, PARENT
    fw.mock('fw__create_deque', lambda name, *_: steps.append(('create', C.string_at(name))) or OWN)
    fw.mock('fw_deque_init', lambda d, *_: steps.append(('init', d)))
    fw.mock('fw_deque_destroy', lambda d, *_: steps.append(('destroy', d, listing.value)))
    fw.mock('toolsLoadAllFile', lambda path, table, check, *_: steps.append(('walk', C.string_at(path), C.string_at(table), check, listing.value)))
    try:
        fw.fn('ringnav_scan_subfolder', None, C.c_char_p, C.c_char_p, C.c_int)(C.create_string_buffer(b"/m/it's/sub"), b'songtable', 1)
        assert listing.value == PARENT
    finally:
        listing.value = was
    walk = b"/m/it's/sub", b'songtable', 1
    assert steps == [('create', b'stSongInfo'), ('init', OWN), ('walk', *walk, OWN), ('destroy', OWN, PARENT)]
