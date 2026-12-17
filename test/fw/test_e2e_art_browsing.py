"""Cover Flow under memory pressure, moving to another letter before a cover arrives."""
import ctypes as C

from conftest import O, Files
from test_coverflow import (ART, CF_WIDE_REACH, MINIMAL, Fx, Rec, Ring, Shelf, Split, Th, art, bitmap, cf,
                            deque_of, py_key, themed)

GREY = 0xff3a3a3a  # the fallback when the theme has no placeholder image


def test_a_late_cover_during_a_low_memory_jump_never_covers_the_next_album(fw):
    themed(fw, MINIMAL, BIGLIBRARY=1)
    names = [f'{letter}{i:03}' for letter in 'ABCD' for i in range(256)]
    shelf = Shelf(fw, n=len(names), index=0, scoped=0)
    # Only album names distinguish these covers. A low pointer leaves the adjacent artist word
    # zero on the host, so no fixed-address artist mapping is needed.
    records = [Rec() for _ in names]
    for record, name in zip(records, names):
        C.c_void_p.from_address(record.p + O['REC_ALBUM']).value = Split.album(name.encode())
    deque_of(fw, records)
    cf(fw).albums = 0x5000
    fw.fn('cf_restyle', None)()

    def jump(start, to):
        letter = C.c_uint()
        at = start + shelf.g.coverflow_jump(shelf.p, start, 1, C.byref(letter))
        assert letter.value == ord(to) and names[at] == to + '000'
        return at

    b = jump(0, 'B')
    c = jump(b, 'C')
    d = jump(c, 'D')

    def cover(at):
        return art(py_key(b'', names[at].encode()))

    mem = '/proc/meminfo'
    disk = Files(fw, {mem: b'MemAvailable: 18000 kB\n'})
    for at, red in [(b, 10), (c, 20), (d, 30)]:
        disk.files[cover(at) + '.half'] = bytes([red, 0, 0, 255]) * (ART // 2) ** 2

    frame = C.create_string_buffer(64)
    fw.mock('bitmap_create_ex', lambda *_: C.addressof(frame))
    fw.mock('widget_load_image', lambda *_: 1)  # the plain grey placeholder
    fw.mock('fw_pthread_create', lambda *_: 0)  # run one real loader step at a time
    step = fw.fn('coverflow_loader__ld_step', C.c_int)
    ring = fw.fn('coverflow_render__fx_ring', None, C.c_int, C.c_int, C.c_void_p)
    fx, th = fw.var('fx', Fx), fw.var('th', Th)

    def front(at):
        window = Ring()
        ring(at, len(names), window.at)
        centre = window.wide[CF_WIDE_REACH]
        assert centre is not None  # even while the cover loads, the placeholder must be there
        return C.c_uint.from_address(centre).value

    # Move on while B's read is in flight. Its slot cannot be taken back until the read finishes.
    during = []

    def read(out, size, count, handle, *_):
        if disk.open[handle][0] == cover(b) + '.half':
            during.append(front(c))
        return disk.fread(out, size, count, handle)

    fw.mock('fw_fread', read)
    assert fw.fn('fx_open', C.c_int)()
    try:
        th.on = th.jump = 1
        th.goal = c
        assert front(b) == GREY and fx.todo and fx.no_more and not fx.more
        assert step() and during == [GREY]
        assert front(c) == GREY and fx.todo
        assert step() and front(c) == 0xff140000  # C's half copy, never B's

        # Landing upgrades C to its full cover. The next trip by letters can use extra slots again.
        disk.files[mem] = b'MemAvailable: 64000 kB\n'
        fw.mock('fw_access', lambda path, *_: 0 if C.string_at(path).decode() == cover(c) else -1)
        bitmap(fw, 1, 1, (C.c_ubyte * 4)(0, 40, 0, 255))
        th.on = th.jump = 0
        assert front(c) == 0xff002800 and not fx.no_more
        th.on = th.jump = th.enter = 1
        th.goal = d
        assert front(d) == GREY and fx.more
        assert step() and front(d) == 0xff1e0000
    finally:
        fw.fn('fx_close', None)()
    assert not fx.stage and not fx.tex and not fx.more
