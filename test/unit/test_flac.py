"""tools/peq.py flac_words: the words the FLAC fast paths patch. And those paths themselves, patch/flac_*.c, compiled as
the player's payload is and run on a MIPS: what they decode, and what they leave to stock's own."""
import gc
import random
import shutil
import struct
import subprocess

import pytest

import build
import peq
from test_build import mips

SYMBOLS = {'flac_sync_check': 0x00b01234, 'flac_lpc32': 0x00b12340, 'flac_lpc64': 0x00b22340,
           'flac_output_s16i': 0x00b30000, 'flac_output_s32i': 0x00b40000,
           'flac_output_s16p': 0x00b50000, 'flac_output_s32p': 0x00b60000}


def test_flac_words_none():
    assert peq.flac_words(False, {}) == ()


def test_flac_words_all_in_order():
    words = peq.flac_words(True, SYMBOLS)
    assert words[:5] == tuple(
        (site, 0x0c10adc4, build.jal(0xb01234)) for site in (0x5b77f4, 0x5b78a8, 0x5b7a90, 0x5b7af0, 0x5b7b60))
    assert words[5:9] == (
        (0x40a1dc, 0x3c02005c, 0x3c0200b1), (0x40a1e4, 0x2442bd0c, 0x34422340),
        (0x40a1ec, 0x3c02005c, 0x3c0200b2), (0x40a1f0, 0x2442be8c, 0x34422340))
    assert [w[0] for w in words[9:]] == [0x40a2b4, 0x40a2b8, 0x40a24c, 0x40a250, 0x40a2e8, 0x40a2ec, 0x40a280, 0x40a284]
    assert words[9][2] == 0x3c0200b3 and words[-1][2] == 0x34420000
    assert len(words) == 5 + 4 + 8 and words[0][0] == 0x5b77f4 and words[5][0] == 0x40a1dc and words[9][0] == 0x40a2b4


LPC = {'flac_lpc32': 0x5bbd0c, 'flac_lpc64': 0x5bbe8c}  # each with stock's own (V1.39), as below
OUTPUT = {'flac_output_s16i': 0x5b91d0, 'flac_output_s32i': 0x5ba068, 'flac_output_s16p': 0x5b9ef0, 'flac_output_s32p': 0x5bbb8c}
BEAT = 0x42b710  # stock's locked heartbeat, which also answers whether to stop
ALIVE, STOPS = 0xb122a8, (0xb122ac, 0xb122b0)
DATA, COEFFICIENTS, PLANES, INPUTS, LEFT, RIGHT = (mips['HEAP'] + 0x10000 * i for i in range(6))


class Player:
    """The fast paths on a MIPS, with stock's functions stood in for: each notes its five arguments and answers self.answer."""
    def __init__(self, elf):
        gc.collect()  # a hooked Unicorn is in a cycle, and holds 1 GB of address space until it's collected
        self.u, self.at, self.stock, self.answer = mips['player'](elf.read_bytes()), build.symbols(elf), [], 0

        def note(address, *args):
            self.stock.append((address, *args))
            return self.answer
        stock = BEAT, *LPC.values(), *OUTPUT.values()
        for page in sorted({address & ~4095 for address in (*stock, ALIVE)}): self.u.mem_map(page, 4096)
        mips['stub_calls'](self.u, stock, note, 5)

    def call(self, name, *args):
        sp = mips['STACK']
        for i, value in enumerate(args[4:]): mips['word'](self.u, sp + 16 + 4 * i, value)
        return mips['call'](self.u, self.at[name], *args[:4], sp=sp)

    def write(self, address, values):
        self.u.mem_write(address, struct.pack(f'<{len(values)}I', *(v & 0xffffffff for v in values)))

    def words(self, address, n):
        return list(struct.unpack(f'<{n}i', self.u.mem_read(address, 4 * n)))


@pytest.fixture(scope='module')
def elf(tmp_path_factory):
    if not all(map(shutil.which, ('clang', 'ld.lld', 'readelf'))): pytest.skip('need clang, ld.lld and readelf')
    out = tmp_path_factory.mktemp('flac')
    subprocess.run(['clang', *build.FLAGS, '-mnan=2008', '-c', *(build.ROOT/'patch'/name for name in peq.FLAC_SOURCES)], cwd=out, check=True)
    subprocess.run(['ld.lld', '-m', 'elf32ltsmip', f'-Ttext={peq.PLAYER_BASE:#x}', '-e', 'flac_lpc32',
                    *(out/name.replace('.c', '.o') for name in peq.FLAC_SOURCES), '-o', out/'flac.elf'], check=True)
    return out/'flac.elf'


@pytest.fixture
def player(elf):
    return Player(elf)


def predicted(samples, coefficients, shift):
    """FLAC's linear prediction (RFC 9639): the sum of the last samples, each by its coefficient (the oldest first), shifted down."""
    return sum(c * s for c, s in zip(coefficients, samples[-len(coefficients):])) >> shift


@pytest.mark.parametrize('path, bits, precision', [('flac_lpc32', 16, 12), ('flac_lpc64', 24, 15)])
def test_a_flac_s_residuals_decode_to_its_samples(player, path, bits, precision):
    """Orders 1 to 12 at the shifts FLAC has, on full-scale noise: the hardest on the sum's width and sign."""
    rand, wide = random.Random(1), 0
    for order in range(1, 13):
        for shift in (0, 1, 9, 15):
            # Even at order 12, the residual has to fit a signed word before reconstruction.
            top = 1 << min(precision - 1, 4 + shift)
            coefficients = [rand.randrange(-top, top) for _ in range(order)]
            samples = [rand.randrange(-1 << (bits - 1), 1 << (bits - 1)) for _ in range(order + 40)]
            residuals = [s - predicted(samples[:i], coefficients, shift) if i >= order else s for i, s in enumerate(samples)]
            assert all(abs(r) < 1 << 31 for r in residuals)
            wide += any(abs(predicted(samples[:i], coefficients, 0)) >> 31 for i in range(order, len(samples)))
            player.write(DATA, [*residuals, 77])
            player.write(COEFFICIENTS, coefficients)
            player.call(path, DATA, COEFFICIENTS, order, shift, len(samples))
            assert player.words(DATA, len(samples) + 1) == [*samples, 77], (order, shift)
    assert player.stock == []
    assert (wide > 0) == (path == 'flac_lpc64')  # sums past 32 bits: only the wide path is given them


@pytest.mark.parametrize('path', LPC)
@pytest.mark.parametrize('order, shift', [(13, 9), (32, 9), (8, -1), (8, 32)])
def test_what_the_fast_prediction_does_not_cover_goes_to_stock_s_whole(player, path, order, shift):
    player.write(DATA, range(40))
    player.call(path, DATA, COEFFICIENTS, order, shift, 40)
    assert player.stock == [(LPC[path], DATA, COEFFICIENTS, order, shift & 0xffffffff, 40)]
    assert player.words(DATA, 40) == list(range(40))


@pytest.mark.parametrize('name', OUTPUT)
@pytest.mark.parametrize('channels', [1, 2])
@pytest.mark.parametrize('shift', [0, 8])
def test_samples_reach_their_own_channel_at_the_output_s_width(player, name, channels, shift):
    """s16 or s32; i: left and right in turn, p: a plane each. Nothing past the block's length."""
    size, planar = 2 if 's16' in name else 4, name.endswith('p')
    limit = 1 << (8 * size - 1 - shift)
    sides = [[-limit, limit - 1, -1, 0, 5], [limit - 2, 1, -limit + 1, 9, -3]][:channels]
    player.write(LEFT, sides[0]), player.write(RIGHT, sides[-1])
    player.write(INPUTS, [LEFT, RIGHT]), player.write(PLANES, [DATA, COEFFICIENTS])
    for plane in (DATA, COEFFICIENTS): player.u.mem_write(plane, b'\xa5' * 64)
    for length in (0, 5):
        player.call(name, PLANES, INPUTS, channels, length, shift)
        planes = [side[:length] for side in sides]
        if not planar: planes = [[s for pair in zip(*planes) for s in pair]]
        for plane, samples in zip((DATA, COEFFICIENTS), [*planes, []]):
            out = b''.join((s << shift).to_bytes(size, 'little', signed=True) for s in samples)
            assert player.u.mem_read(plane, 64) == out + b'\xa5' * (64 - len(out)), length
    assert player.stock == []


@pytest.mark.parametrize('name', OUTPUT)
def test_more_than_two_channels_go_to_stock_s_output(player, name):
    player.call(name, PLANES, INPUTS, 6, 4096, 8)
    assert player.stock == [(OUTPUT[name], PLANES, INPUTS, 6, 4096, 8)]


@pytest.mark.parametrize('stops, stop', [((0, 0), 0), ((1, 0), 1), ((0, 1), 1), ((2, 2), 0)])
def test_a_stop_is_seen_at_each_residual(player, stops, stop):
    """While the watch hasn't taken the last heartbeat, without its lock; once it has, a new one is stock's to give, with its answer."""
    for address, value in zip(STOPS, stops): mips['word'](player.u, address, value)
    mips['word'](player.u, ALIVE, 1)
    assert player.call('flac_sync_check') == stop and player.stock == []
    for player.answer, alive in (0, 0), (1, 0), (0, 2):  # taken, or not a byte a heartbeat leaves
        player.stock.clear(); mips['word'](player.u, ALIVE, alive)
        assert player.call('flac_sync_check') == player.answer and [c[0] for c in player.stock] == [BEAT]
