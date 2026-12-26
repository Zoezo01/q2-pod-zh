"""record_sort.c: stock's library and folder calls of libcstl's algo_sort_if (tools/build.py RECORD_SORTS) sort with
libcstl 2.2.0's own algorithm, each row moved by its 88 bytes. record_sort_cases.py's lists were sorted by stock's own
algo_sort_if on the Q2's libcstl: this sort must ask the comparator the same questions in the same order, with the answer
word as stock's left it, and leave the rows in stock's order, each row's bytes its own; and hand a list it does not
cover to stock's algo_sort_if before moving a row. test/patch.py runs the MIPS build with stock's album order."""
import ctypes as C

import pytest

from record_sort_cases import CASES, fnv

REC = 0x58  # REC_SIZE: an stSongInfo
DEQUE_TYPE = 0x100  # offsets.inc: a libcstl deque's element type record (its size, then its name)


class It(C.Structure):
    _fields_ = [('w', C.c_void_p * 7)]


LESS = C.CFUNCTYPE(None, C.c_void_p, C.c_void_p, C.POINTER(C.c_uint))


class Rows:
    """A deque as record_sort.c reads one: its element type's record at DEQUE_TYPE, separate 16-row blocks, and the
    iterators deque_begin and deque_end write (the element, block bounds, map slot, deque).
    Row i holds its serial i at +0, its key at +0x3c and bytes of its own elsewhere."""
    def __init__(self, fw, keys, size=REC, name=b'stSongInfo', discs=None, start=16):
        self.n = len(keys)
        self.type = (C.c_ubyte * 264)()
        C.c_int.from_buffer(self.type).value = size
        self.type[4:4 + len(name)] = name
        self.head = (C.c_ubyte * 0x140)()
        C.c_void_p.from_buffer(self.head, DEQUE_TYPE).value = C.addressof(self.type)
        self.start = start
        self.blocks = [(C.c_ubyte * (REC * 16))() for _ in range(1 + (start + self.n) // 16)]
        self.slots = (C.c_void_p * len(self.blocks))(*(C.addressof(b) for b in self.blocks))
        for i, k in enumerate(keys):
            row = self.at(i)
            C.memmove(row, bytes((i * 7 + j * 13) & 255 for j in range(REC)), REC)
            C.c_uint32.from_address(row).value = i
            C.c_int32.from_address(row + 0x3c).value = k
            if discs: C.c_int32.from_address(row + 0x40).value = discs[i]
        self.before = {i: self.bytes(i) for i in range(self.n)}
        self.begin, self.end = self.it(0), self.it(self.n)
        fw.mock('fw_deque_size', lambda d, *_: self.n if d == C.addressof(self.head) else 0)
        fw.mock('fw_deque_begin', lambda out, d, *_: C.memmove(out, C.addressof(self.begin), C.sizeof(It)) and 0)
        fw.mock('fw_deque_end', lambda out, d, *_: C.memmove(out, C.addressof(self.end), C.sizeof(It)) and 0)

    def at(self, i):
        block, offset = divmod(self.start + i, 16)
        return C.addressof(self.blocks[block]) + REC * offset

    def it(self, i):
        # deque_init's begin is one past the spare block, even after pushes at the back.
        block = (self.start + i) // 16 if i else 0
        base = C.addressof(self.blocks[block])
        slot = C.addressof(self.slots) + block * C.sizeof(C.c_void_p)
        return It((self.at(i) if i else base + self.start * REC, base, base + 16 * REC, slot, C.addressof(self.head), 0, 0))

    def bytes(self, i): return C.string_at(self.at(i), REC)
    def serials(self): return [C.c_uint32.from_address(self.at(i)).value for i in range(self.n)]

    def whole(self):
        """Every row is one row of the list, whole, and each once."""
        serials = self.serials()
        assert sorted(serials) == list(range(self.n))
        assert all(self.bytes(i) == self.before[s] for i, s in enumerate(serials))


def sort(fw, rows, less, first=None, last=None):
    fw.fn('ringnav_record_sort', None, It, It, LESS)(first or rows.begin, last or rows.end, less)


def asker(rows, rule):
    """A comparator by rule (serial, key, serial, key, the word as found) -> the answer or None to leave the word, that
    keeps each question as (serial, serial, word found, word left) and every address outside the live rows."""
    asked, others = [], set()
    rowset = {rows.at(i) for i in range(rows.n)}

    def less(a, b, out):
        if a not in rowset or b not in rowset:
            others.update({a, b} - rowset)
            return
        sa, sb, was = C.c_uint32.from_address(a).value, C.c_uint32.from_address(b).value, out[0]
        got = rule(sa, C.c_int32.from_address(a + 0x3c).value, sb, C.c_int32.from_address(b + 0x3c).value, was)
        if got is not None: out[0] = got
        asked.append((sa, sb, was, out[0]))
    return LESS(less), asked, others


RULES = {'key': lambda sa, ka, sb, kb, was: int(ka < kb), 'killer': lambda sa, ka, sb, kb, was: int(ka < kb),
         'skip': lambda sa, ka, sb, kb, was: int(ka < kb) if (sa ^ sb) & 3 else None}


@pytest.mark.parametrize('case', CASES, ids=[f"{c['cmp']}-{c['n']}-{c['trace']:08x}" for c in CASES])
@pytest.mark.parametrize('start', [7, 16])  # partly consumed first block and a fresh deque
def test_the_same_questions_and_order_as_stocks_sort(fw, case, start):
    rows = Rows(fw, case['keys'], start=start)
    less, asked, others = asker(rows, RULES[case['cmp']])
    sort(fw, rows, less)
    assert len(asked) == case['count']
    assert fnv([w for q in asked for w in q]) == case['trace']
    assert fnv(rows.serials()) == case['order']
    rows.whole()
    assert not any(rows.blocks[0][:start * REC])
    assert not any(rows.blocks[-1][(start + rows.n) % 16 * REC:])
    assert not others  # both the insertion candidate and the pivot stay in the deque
    assert not fw.calls('fw_algo_sort_if') and not fw.calls('fw_deque_at')


@pytest.mark.parametrize('start', [0, 1, 7, 15, 16])
def test_insertion_walk_crosses_blocks_and_stops_at_the_first_live_row(fw, start):
    # The lowest key stays first, so every later insertion walks to it across the block boundaries.
    keys = [0, *range(63, 0, -1)]
    rows = Rows(fw, keys, start=start)
    less, asked, others = asker(rows, RULES['key'])
    sort(fw, rows, less)
    assert rows.serials() == [0, *range(63, 0, -1)]
    assert [b for a, b, *_ in asked if a == 63] == [0, *range(1, 63), 0]
    assert not others
    rows.whole()
    assert not any(rows.blocks[0][:start * REC])


@pytest.mark.parametrize('start', [0, 1, 7, 15, 16])
@pytest.mark.parametrize('n', [33, 257])  # insertion and partition scans
def test_sort_starts_at_the_first_live_row_and_leaves_the_rest_of_each_block_alone(fw, start, n):
    keys = list(range(n, 0, -1))
    rows = Rows(fw, keys, start=start)
    less, *_ = asker(rows, RULES['key'])
    sort(fw, rows, less)
    assert rows.serials() == list(reversed(range(len(keys))))
    rows.whole()
    assert not any(rows.blocks[0][:start * REC])
    assert not any(rows.blocks[-1][(start + len(keys)) % 16 * REC:])
    assert not fw.calls('fw_algo_sort_if') and not fw.calls('fw_deque_at')


def test_the_depth_limit_cases_are_there():
    """The heap sort below the depth limit, the 200-row insertion sort's last size and the introsort's first."""
    assert any(c['depth_limit'] for c in CASES if c['cmp'] == 'killer') and any(c['depth_limit'] for c in CASES if c['cmp'] == 'skip')
    assert {200, 201} <= {c['n'] for c in CASES}


@pytest.mark.parametrize('n', [50, 200, 201, 300])
@pytest.mark.parametrize('how', ['before', 'flip'])
def test_a_comparator_stock_cannot_sort_with_stays_in_the_list(fw, n, how):
    """Every row before every other, itself too, or answers that turn over each time: stock's scans would leave the
    list. Here every question is of the list's rows and each row ends whole, once."""
    rows = Rows(fw, list(range(n)))
    flips = iter(range(10 ** 9))
    rule = {'before': lambda *_: 1, 'flip': lambda *_: next(flips) & 1}[how]
    less, asked, others = asker(rows, rule)
    sort(fw, rows, less)
    assert asked and not others
    rows.whole()


@pytest.mark.parametrize('n', [201, 300])
def test_each_partition_starts_with_a_cleared_word(fw, n):
    """libcstl's _algo_intro_sort_if clears its answer word on entry and is called again for the right part (here the
    loop); its median of three has a word of its own and asks rows only. With the pivot before every row and a row
    against the pivot left to the word, stock's backward scan would read the row before row 0, so each partition ends
    on the guard with the word at 1: the next partition's first forward question must still find it cleared."""
    rows = Rows(fw, list(range(n)))
    found = []
    # Two true answers choose the middle row. Leave the forward scan's word alone,
    # then answer true for all n backward comparisons, right down to the guard.
    partition = n + 3
    depth = 2 * (n.bit_length() - 1)

    def less(a, b, out):
        step = len(found) % partition
        found.append(out[0])
        if step != 2: out[0] = 1
    sort(fw, rows, LESS(less))
    assert found[:partition * depth] == ([0, 1, 0, 0] + [1] * (n - 1)) * depth
    rows.whole()


@pytest.mark.parametrize('n', [0, 1])
def test_no_rows_to_order_ask_nothing(fw, n):
    rows = Rows(fw, list(range(n)))
    less, asked, _ = asker(rows, RULES['key'])
    sort(fw, rows, less)
    assert not asked and not fw.calls('fw_algo_sort_if') and not fw.calls('fw_deque_at')


@pytest.mark.parametrize('kind', ['size', 'name', 'first', 'last', 'no comparator', 'no deque', 'no type record', 'first map slot',
                                  'last map slot', 'other deque', 'block size', 'misaligned', 'past block', 'no map'])
def test_a_list_it_does_not_cover_is_stocks_before_a_row_moves(fw, kind):
    """Another element type, part of a deque, no comparator or no type record: stock's algo_sort_if gets the call as it
    came (the six words a host stub sees), and no row was read."""
    rows = Rows(fw, [3, 1, 2, 0, 5, 4], size=0x50 if kind == 'size' else REC, name=b'stLyricInfo' if kind == 'name' else b'stSongInfo')
    deque = C.addressof(rows.head)  # every word its own, so a word handed on in another's place shows
    if kind == 'block size': rows.begin.w[2] += REC
    if kind == 'misaligned': rows.begin.w[0] -= 1
    if kind == 'past block': rows.begin.w[0] += REC
    if kind == 'no map': rows.begin.w[3] = None
    first, last = rows.it(1) if kind == 'first' else It(rows.begin.w), rows.it(rows.n - 1) if kind == 'last' else It(rows.end.w)
    if kind == 'no deque': first.w[4] = None
    if kind == 'other deque': last.w[4] = deque + 8
    if kind == 'first map slot': first.w[3] += 8
    if kind == 'last map slot': last.w[3] += 8
    if kind == 'no type record': C.c_void_p.from_buffer(rows.head, DEQUE_TYPE).value = None
    less, asked, _ = asker(rows, RULES['key'])
    sort(fw, rows, LESS() if kind == 'no comparator' else less, first, last)
    (call,) = fw.calls('fw_algo_sort_if')
    assert list(call[1]) == [first.w[k] or 0 for k in range(6)]
    assert not asked and not fw.calls('fw_deque_at') and rows.serials() == list(range(rows.n))
