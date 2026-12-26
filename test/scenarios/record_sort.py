"""The library and folder sorts (patch/record_sort.c, tools/build.py RECORD_SORTS): stock's ten calls of
libcstl's algo_sort_if go to ringnav_record_sort, libcstl 2.2.0's sort with each row moved by its 88 bytes. Here the MIPS
build runs it over rows in emulated memory with stock's own album order (0x509ea0: disc, then track) on
test/fw/record_sort_cases.py's ALBUM_ORDER lists, which stock's algo_sort_if sorted on the Q2's libcstl: the same number
of questions, the same order, every row's bytes its own, one list down to the depth limit's heap sort. A list of another
element type, part of a deque or no comparator goes to stock's algo_sort_if as it came, word for word, before a row
moves. Check the import loads and the calls at all ten sites independently of the build table."""
from q2emu import *

sys.path.append(str(ROOT/'test/fw'))  # record_sort_cases.py: stock's answers, recorded by its own libcstl
from record_sort_cases import ALBUM_ORDER, fnv

SORT = payload_syms['ringnav_record_sort']
ALBUM_LESS = 0x509ea0  # getMusicByAlbum's comparator: two loads each, one store of the answer, no call
OFTEN_LESS = 0x509ec4  # descending play count
FOLDER_LESS = 0x5cab40
for load, at in ((0x5dee3c, 0x5dee40), (0x5df074, 0x5df078), (0x5df440, 0x5df444), (0x5d950c, 0x5d9510),
                 (0x50d870, 0x50d894), (0x50df20, 0x50df44), (0x50e174, 0x50e198), (0x50e440, 0x50e464),
                 (0x50e70c, 0x50e730), (0x50e9d8, 0x50e9fc)):
    assert struct.unpack_from('<I', demo, fileoff(demo, load))[0] == 0x8f99fa58, hex(load)
    assert struct.unpack_from('<I', demo, fileoff(demo, at))[0] == jal(SORT), hex(at)
assert any(c['depth_limit'] for c in ALBUM_ORDER)


class RowsMachine(Machine):
    """libcstl's deque as record_sort.c reads one: blocks in emulated memory, the element type's
    record at DEQUE_TYPE (0x100), the iterators deque_begin and deque_end write; algo_sort_if recorded, not run.
    Row i holds its serial i at +0, its track at +0x3c, its disc at +0x40 and bytes of its own elsewhere."""
    def __init__(self, tracks, discs, size=0x58, name=b'stSongInfo'):
        super().__init__()
        for n in ('deque_size', 'deque_at', 'deque_begin', 'deque_end', 'algo_sort_if'): self.handlers[syms[n]] = 'r:' + n
        self.asked = 0; self.stock = []
        self.u.hook_add(UC_HOOK_CODE, lambda *_: setattr(self, 'asked', self.asked + 1), begin=ALBUM_LESS, end=ALBUM_LESS)
        self.type = self.alloc(0x110); self.word(self.type, size); self.u.mem_write(self.type + 4, name + b'\0')
        self.deque = self.alloc(0x140); self.word(self.deque + 0x100, self.type)
        # Start one past a spare block, as deque_init does. Leave a gap after each block.
        blocks = [self.alloc(16 * 0x58 + 32) for _ in range(2 + len(tracks) // 16)]
        slots = self.alloc(4 * len(blocks))
        for i, block in enumerate(blocks): self.word(slots + 4 * i, block)
        self.rows = [blocks[1 + i // 16] + i % 16 * 0x58 for i in range(len(tracks))]
        for i, (track, disc) in enumerate(zip(tracks, discs)):
            self.u.mem_write(self.rows[i], bytes((i * 7 + k * 13) & 255 for k in range(0x58)))
            self.word(self.rows[i], i); self.word(self.rows[i] + 0x3c, track); self.word(self.rows[i] + 0x40, disc)
        self.before = {i: bytes(self.u.mem_read(r, 0x58)) for i, r in enumerate(self.rows)}
        # every word of an iterator its own, so a word handed on in another's place shows
        self.begin = self.it(blocks[0], 16, slots)
        self.end = self.it(blocks[-1], len(tracks) % 16, slots + 4 * (len(blocks) - 1))

    def it(self, block, i, slot): return [block + i * 0x58, block, block + 16 * 0x58, slot, self.deque, 0x55, 0x66]

    def hook(self, u, address, size, unused):
        name = self.handlers.get(address, '')
        if not name.startswith('r:'): return super().hook(u, address, size, unused)
        assert u.reg_read(UC_MIPS_REG_T9) == address, name
        a, b = u.reg_read(REGS[0]), u.reg_read(REGS[1]); ret = 0
        if name == 'r:deque_size': ret = len(self.rows)
        elif name == 'r:deque_at': raise AssertionError('sort rebuilt an iterator for a row')
        elif name in ('r:deque_begin', 'r:deque_end'):
            for k, w in enumerate(self.begin if name == 'r:deque_begin' else self.end): self.word(a + 4 * k, w)
        else:  # o32: the first iterator's first four words in a0-a3, the rest of the call at sp+16 onwards
            sp = u.reg_read(UC_MIPS_REG_SP)
            self.stock.append([a, b, u.reg_read(REGS[2]), u.reg_read(REGS[3])] + [self.get(sp + 16 + 4 * k) for k in range(11)])
        self.returns(ret, clobber=True)

    def sort(self, first=None, last=None, less=ALBUM_LESS):
        first, last = first or self.begin, last or self.end
        self.call(address=SORT, args=first[:4], stack=(*first[4:], *last, less), gap=0, count=400_000_000)

    def serials(self): return [self.get(r) for r in self.rows]

    def whole(self):
        assert sorted(self.serials()) == list(range(len(self.rows)))
        assert all(bytes(self.u.mem_read(r, 0x58)) == self.before[self.get(r)] for r in self.rows)


instructions = 0
def count_block(u, address, size, unused):
    global instructions
    instructions += size // 4

for case in ALBUM_ORDER:  # stock's questions and order, every row whole, nothing handed to stock's sort
    m = RowsMachine(case['keys'], case['discs'])
    m.u.hook_add(UC_HOOK_BLOCK, count_block)
    m.sort()
    assert m.asked == case['count'] and fnv(m.serials()) == case['order'] and not m.stock, (case['n'], m.asked)
    assert not any(c[0] == 'memcpy' for c in m.calls)  # copies of one row and swaps stay in the sorter
    m.whole()
cost_line('album record sorts', instructions)
assert instructions < 375_000, instructions  # 379k with a copy of each pivot
# Already ordered tracks still get both comparisons, without saving or shifting a row.
m = RowsMachine(range(200), [0] * 200)
instructions = 0
m.u.hook_add(UC_HOOK_BLOCK, count_block)
m.sort()
assert m.serials() == list(range(200)) and m.asked == 398 and instructions < 13_000, instructions
m.whole()
# Inserting at the front of a reverse-sorted list shifts 19,900 rows.
# Move each contiguous part together, including across several block boundaries.
m = RowsMachine(range(200, 0, -1), [0] * 200)
instructions = 0
m.u.hook_add(UC_HOOK_BLOCK, count_block)
m.sort()
assert m.serials() == list(range(199, -1, -1)) and m.asked == 199
assert instructions < 145_000, instructions  # 148k rebuilding the gap address in each block
m.whole()
copies = [c for c in m.calls if c[0] in ('memcpy', 'memmove')]
assert len(copies) < 3500 and any(c[3] == 15 * 0x58 for c in copies)
passed()
m = RowsMachine([2, 9, 1, 9], [0] * 4)
m.sort(less=OFTEN_LESS)
assert m.serials() == [1, 3, 0, 2] and not m.stock
m.whole()
# The stock folder comparator puts a subdirectory before a song regardless of name.
m = RowsMachine([0, 0], [0, 0])
for r, kind in zip(m.rows, (8, 4)): m.word(r + 0x34, kind)
m.sort(less=FOLDER_LESS)
assert m.serials() == [1, 0] and not m.stock
assert not any(c[0] in ('memcpy', 'memmove') for c in m.calls)  # adjacent rows exchange in place
passed()
# another element type, part of a deque, or no comparator: stock's algo_sort_if gets the call as it came, word for word,
# with no row read or moved
for kind in ('size', 'name', 'first', 'last', 'no comparator'):
    m = RowsMachine([3, 1, 2, 0], [0] * 4, size=0x50 if kind == 'size' else 0x58, name=b'stLyricInfo' if kind == 'name' else b'stSongInfo')
    first = m.it(m.rows[0], 1, m.end[3]) if kind == 'first' else m.begin
    last = m.it(m.rows[0], 3, m.end[3]) if kind == 'last' else m.end
    less = 0 if kind == 'no comparator' else ALBUM_LESS
    m.sort(first, last, less)
    assert m.stock == [[*first, *last, less]] and not m.asked and m.serials() == [0, 1, 2, 3], (kind, m.stock)
passed()
