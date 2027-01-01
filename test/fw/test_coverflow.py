"""coverflow.c on its device path: Home's pan and cubic filter, the shelf's geometry, touch, the album order and the art cache."""
import ctypes as C
import math
import pathlib
import random
import re
import sqlite3
import struct
import unicodedata
from types import SimpleNamespace

import pytest

import faults
import host
import test_playlist_art
from conftest import O, POD, Card as BaseCard, Config, Deques, Dirent, Externpic, Files, Rows, ask_cover, block, c_enum, claim, fnv1a, high_halves, in_fork, libc, ogg as ogg_file

ROOT = pathlib.Path(__file__).resolve().parents[2]
CX, TOP, ART, ONE, MISS = 187, 13, 160, 65536, 99
VIEW_W, VIEW_H = 375, 220
HOME_PW, HOME_H = 188, 290
PREPARING, COVERS, TRACKS = range(3)
ARTIST_ALBUMS, RATED_ALBUMS = 1, 2
CF_REACH, CF_WIDE_REACH = 3, 7  # the ring's slots either side of the centre: fx_ring's, and its callers' window
SORT_ALBUM, SORT_ARTIST, SORT_ADDED, SORT_PLAYED, SORT_RANDOM, SORT_RATING, SORT_YEAR = range(7)
FNV = 2166136261
r = C.byref


class Cf(C.Structure):
    _fields_ = [*((k, C.c_void_p) for k in 'page body covers slide name artist title albums tracks stock'.split()),
                *((k, C.c_int) for k in 'sort sort_read year_old artists on_sort resort held_id'.split()),
                ('jobs', C.c_void_p), ('thread', C.c_ulong), ('timer', C.c_uint), ('title_timer', C.c_uint), ('titled', C.c_int),
                ('saved_album', C.c_uint), ('albums_gen', C.c_uint),
                *((k, C.c_int) for k in 'screen album running text_albums done total cancel scoped all_sort'.split()),
                *((k, C.c_void_p) for k in 'all_albums all_stock also'.split()), ('appearing', C.c_int),
                ('favs', C.c_void_p), ('faving', C.c_int)]


class Touch(C.Structure):
    _fields_ = [*((k, C.c_int) for k in 'down drag caught x y from_ n'.split()), ('sx', C.c_int * 8), ('st', C.c_uint * 8)]


class Home(C.Structure):
    _fields_ = [*((k, C.c_void_p) for k in 'win art list sets lib stream'.split()), ('carousel', C.c_void_p * 3),
                *((k, C.c_uint) for k in 'key repaint drift drift_ms drift_last'.split()), ('from_', C.c_void_p),
                *((k, C.c_uint) for k in 'written paper album'.split()),
                ('tex', C.c_void_p), ('frame', C.c_void_p), ('blur', C.c_void_p),
                *((k, C.c_int) for k in 'tw rx ry u0 v0 du dv pane'.split()),
                *((k, C.c_void_p) for k in 'row row_image row_label svc'.split()), ('svc_name', C.c_char * 72),
                ('app', C.c_void_p), ('app_name', C.c_char * 72), ('app_look', C.c_int),
                *((k, C.c_int) for k in 'kind songs albums services games free_tenths counted counting got_songs got_albums'.split()),
                ('count_thread', C.c_ulong), *((k, C.c_uint) for k in 'asked pane_read count_timer pane_timer'.split()),
                ('ring', (C.c_uint * HOME_PW) * 4), ('clip', C.c_int * 4), ('clipped', C.c_int), ('playing', C.c_int),
                ('view', C.c_void_p), ('content', C.c_int), ('pin', C.c_int), ('caption_key', C.c_uint)]


class Row(C.Structure):
    _fields_ = [('a', C.c_void_p), ('j', C.c_uint)]


class Pose(C.Structure):
    _fields_ = [(k, C.c_int) for k in 'xc zc c s bright eye'.split()]


class Job(C.Structure):
    _fields_ = [('track', C.c_char_p), ('key', C.c_uint), ('shared', C.c_int)]


def api(fw):
    ptr, i, u = C.c_void_p, C.c_int, C.c_uint
    fns = {'coverflow_home__bspline_w': (None, u, ptr), 'home_sharpen': (None, ptr, i, i), 'coverflow_home__home_fit': (None, u, u, ptr, ptr),
           'coverflow_home__home_render': (None, ptr, i, i, i), 'coverflow_home__drift_at': (i, i, u), 'coverflow_home__pan_u': (i,),
           'coverflow_home__pan_v': (i,), 'coverflow__velocity': (i, u), 'coverflow__sample': (None, i, u),
           'coverflow__round_stride': (i, i, i), 'coverflow__floor_div': (i, i, i), 'covers_live': (i,),
           'coverflow_hit': (i, i, i, i), 'coverflow_render': (None, ptr, i, i, ptr), 'pose': (None, i, ptr),
           'project': (i, ptr, i), 'unproject': (i, ptr, i, ptr, ptr), 'coverflow_render__slot': (i, i, i, i),
           'coverflow_albums__lower': (u, ptr, u, ptr, ptr), 'coverflow_albums__album_in': (i, ptr, u, ptr), 'coverflow_albums__album_index': (i, ptr),
           'coverflow_albums__name_cmp': (i, ptr, ptr), 'coverflow_albums__tie': (i, i, ptr, ptr), 'coverflow_albums__by_key': (i, ptr, ptr),
           'album_cmp': (i, ptr, ptr), 'album_id': (u, ptr), 'album_dir': (u, C.c_char_p, i),
           'folder_cmp': (i, ptr, ptr), 'cover_artist': (C.c_char_p, ptr), 'coverflow_albums__initial': (u, i),
           'coverflow_jump': (i, ptr, i, i, ptr), 'coverflow__bound': (i, i, i, i),
           'coverflow__release': (None, i), 'coverflow__touch': (i, ptr, ptr), 'stride_of': (i, ptr),
           'coverflow__stamp': (u, ptr), 'coverflow__lift': (None, i, u), 'coverflow__sort_saved': (i,),
           'coverflow_sort_name': (C.c_char_p,), 'coverflow_sort_step': (None,), 'coverflow__sort_next': (i, i),
           'blob_io': (i, C.c_char_p, C.c_char_p, ptr, u, i), 'file_size': (C.c_long, C.c_char_p),
           'coverflow_art__ff_run': (i, C.c_char_p, C.c_char_p, i, i, ptr, ptr), 'build_art': (None, ptr),
           'coverflow__worker': (ptr, ptr), 'art_strike': (None, C.c_char_p), 'coverflow_clean_end': (None,),
           'thumb': (i, C.c_char_p, C.c_char_p, i, i),
           'coverflow_art__grid_cover': (i, C.c_char_p, C.c_char_p, i, i, i), 'coverflow_album_cover': (i, C.c_char_p, C.c_char_p, i, i),
           'coverflow_grid_cover': (i, C.c_char_p, C.c_char_p, i, i), 'coverflow_folder_cover': (i, C.c_char_p, C.c_char_p, i, i),
           'coverflow_player_cover': (i, C.c_char_p, C.c_char_p, i, i), 'coverflow_art__marked_empty': (i, C.c_char_p),
           'now_cover': (C.c_ubyte, ptr, ptr), 'hash_bytes': (u, u, ptr, u), 'fnv': (u, u, C.c_char_p),
           'album_ident': (u, C.c_char_p, C.c_char_p, C.c_char_p)}
    fw.fn('cf_restyle', None)()  # the theme's Cover Flow values, as the page's open copies them
    return SimpleNamespace(**{k.split('__')[-1]: fw.fn(k, v[0], *v[1:]) for k, v in fns.items()})




def exact(ctype, n):
    """n zeroed ctypes in a calloc of exactly their size, so the sanitizer sees an overrun; free with libc.free."""
    return (ctype * n).from_address(libc.calloc(n, C.sizeof(ctype)))


class Split:
    """Strings for a record holding both album and artist: an 8-byte pointer at 0x14 runs into 0x18, so the album goes
    under 4 GB (its high half, the artist's low half, 0) and each artist on a 4 GB boundary (its low half 0, its high
    half one of this file's: conftest.high_halves). Both are in the sanitizer's application memory; mapped once a
    process, never freed."""
    low = at = 0
    artists = {}
    highs = high_halves(0x40)

    @classmethod
    def album(cls, s):
        if not cls.low:
            cls.low = libc.mmap(0, 1 << 20, 3, 0x62, -1, 0)  # MAP_PRIVATE | MAP_ANONYMOUS | MAP_32BIT
            assert cls.low and cls.low < 1 << 32
            cls.at = cls.low
        p, cls.at = cls.at, cls.at + len(s) + 1
        assert cls.at < cls.low + (1 << 20)
        C.memmove(p, s + b'\0', len(s) + 1)
        return p

    @classmethod
    def artist(cls, s):
        if s not in cls.artists:
            p = cls.highs[len(cls.artists)] << 32
            assert libc.mmap(p, 0x1000, 3, 0x100022, -1, 0) == p  # MAP_FIXED_NOREPLACE
            C.memmove(p, s + b'\0', len(s) + 1)
            cls.artists[s] = p
        return cls.artists[s]


class Rec:
    """A stSongInfo as far as a 64-bit host can hold one: an 8-byte pointer at 0x14 overruns 0x18, so album and artist
    share a record only through Split's addresses."""
    def __init__(self, album=None, path=None, artist=None, album_artist=None, id=0):
        self.raw, self.keep = C.create_string_buffer(0x60), []
        struct.pack_into('<i', self.raw, 0, id)
        both = album is not None and artist is not None
        for off, s in ((0x0c, path), (0x14, album), (0x18, artist), (0x24, album_artist)):
            if s is None:
                continue
            s = s if isinstance(s, bytes) else s.encode()
            if both and off in (0x14, 0x18):
                p = Split.album(s) if off == 0x14 else Split.artist(s)
                struct.pack_into('<I' if off == 0x14 else '<Q', self.raw, off, p)  # the album's high half is the artist's
            else:
                self.keep.append(C.create_string_buffer(s))
                struct.pack_into('<Q', self.raw, off, C.addressof(self.keep[-1]))
        self.p = C.addressof(self.raw)


def test_hash_bytes_is_fnv1a_by_its_published_vectors(fw):
    g = api(fw)
    for data, want in ((b'', 0x811c9dc5), (b'a', 0xe40c292c), (b'foobar', 0xbf9cf968)):
        assert g.hash_bytes(FNV, data, len(data)) == want
    assert g.hash_bytes(g.hash_bytes(FNV, b'foo', 3), b'bar', 3) == 0xbf9cf968  # it chains


def test_hash_bytes_hostile_sweep(fw):
    g, rng = api(fw), random.Random(1)
    for _ in range(2000):
        data = rng.randbytes(rng.randrange(0, 64))
        p = block(fw, data, len(data))
        assert g.hash_bytes(FNV, p, len(data)) == fnv1a(data)


# Home's cubic filter

def test_bspline_weights_sum_to_256_and_are_never_negative(fw):
    g = api(fw)
    for t in range(256):
        w = (C.c_uint * 4)()
        g.bspline_w(t, w)
        assert sum(w) == 256, t
        assert all(x <= 256 for x in w), t  # unsigned: a negative would wrap past this


def test_bspline_weights_are_the_cubic_b_spline(fw):
    g = api(fw)
    for t in range(256):
        f = t / 256
        want = ((1 - f) ** 3 / 6, (3 * f**3 - 6 * f**2 + 4) / 6, (-3 * f**3 + 3 * f**2 + 3 * f + 1) / 6, f**3 / 6)
        w = (C.c_uint * 4)()
        g.bspline_w(t, w)
        for k in range(4):
            assert abs(w[k] - 256 * want[k]) <= 1.5, (t, k)


def test_bspline_at_phase_0_is_a_sixth_four_sixths_a_sixth(fw):
    w = (C.c_uint * 4)()
    api(fw).bspline_w(0, w)
    assert list(w) == [43, 171, 42, 0]


def test_bspline_mirrors_about_half_a_texel(fw):
    g = api(fw)
    for t in range(1, 256):
        a, b = (C.c_uint * 4)(), (C.c_uint * 4)()
        g.bspline_w(t, a)
        g.bspline_w(256 - t, b)
        assert all(abs(a[k] - b[3 - k]) <= 1 for k in range(4)), t


def sharpened(values):
    out = []
    for i, c in enumerate(values):
        prev, nxt = values[max(i - 1, 0)], values[min(i + 1, len(values) - 1)]
        out.append(0xff000000)
        for s in (0, 8, 16):
            v = (6 * (c >> s & 255) - (prev >> s & 255) - (nxt >> s & 255) + 2) >> 2
            out[-1] |= min(255, max(0, v)) << s
    return out


def test_sharpen_is_the_kernel_with_its_ends_their_own_neighbours(fw):
    g, rng = api(fw), random.Random(1)
    g.home_sharpen(None, 0, 1)
    for n in (1, 2, 3, 8, 64):
        t = exact(C.c_uint, n)
        t[:] = [rng.getrandbits(32) for _ in range(n)]
        want = sharpened(list(t))
        g.home_sharpen(t, n, 1)
        assert list(t) == want
        libc.free(C.addressof(t))


def test_sharpen_leaves_a_flat_area_alone_and_clamps_an_edge(fw):
    g = api(fw)
    t = (C.c_uint * 4)(0x804020, 0x804020, 0x804020, 0x804020)
    g.home_sharpen(t, 4, 1)
    assert list(t) == [0xff804020] * 4
    t = (C.c_uint * 4)(0, 0, 0xffffff, 0xffffff)
    g.home_sharpen(t, 4, 1)
    assert [x & 255 for x in t] == [0, 0, 255, 255]  # would ring below 0 and past 255


def test_sharpen_clips_red_and_blue_independently(fw):
    # Sweep across both clipping thresholds with the other channel at the opposite end.
    line = []
    for x in range(256):
        side = x | (255 - x) << 16
        line.extend((side, 0xab8054, side, 0x5480ab))
    t = (C.c_uint * len(line))(*line)
    api(fw).home_sharpen(t, len(line), 1)
    assert list(t) == sharpened(line)


def test_sharpen_walks_a_column_by_its_step(fw):
    g, rng = api(fw), random.Random(2)
    step, n = 5, 7
    data = [rng.getrandbits(32) for _ in range(step * (n - 1) + 1)]
    t = (C.c_uint * len(data))(*data)
    g.home_sharpen(t, n, step)
    assert list(t[::step]) == sharpened(data[::step])
    for i, v in enumerate(t):
        assert i % step == 0 or v == data[i]


def home_tex(fw, tw, th, value):
    """home.tex at tw x th inside its border, each texel value(memory column, memory row), in an exact allocation."""
    home = fw.var('coverflow_home__home', Home)
    ts = tw + 3
    tex = exact(C.c_uint, ts * (th + 3))
    for y in range(th + 3):
        for x in range(ts):
            tex[y * ts + x] = value(x, y)
    home.tex, home.tw = C.addressof(tex), tw
    return tex


def test_a_flat_cover_renders_flat_at_any_phase(fw):
    g = api(fw)
    tex = home_tex(fw, 206, 319, lambda x, y: 0xff123456)
    d = exact(C.c_uint, HOME_PW * HOME_H)
    for u, v in ((0, 0), (128, 128), (257, 3), (1111, 2222), (18 * 256, 29 * 256)):
        g.home_render(d, HOME_PW, u, v)
        assert all(x == 0xff123456 for x in d), (u, v)
    libc.free(C.addressof(d))
    libc.free(C.addressof(tex))


def test_pan_rounds_each_colour_independently_on_both_passes(fw):
    g, rng = api(fw), random.Random(45)
    tex = home_tex(fw, HOME_PW, HOME_H, lambda x, y: rng.getrandbits(32))
    d = exact(C.c_uint, HOME_PW * HOME_H)
    wx, wy = (C.c_uint * 4)(), (C.c_uint * 4)()
    for u, v in ((0, 255), (127, 128), (41, 173)):
        g.bspline_w(u, wx)
        g.bspline_w(v, wy)
        g.home_render(d, HOME_PW, u, v)
        for y in (0, 73, HOME_H - 1):
            for x in range(HOME_PW):
                start = y * (HOME_PW + 3) + x
                want = 0xff000000
                for shift in (0, 8, 16):
                    col = [(128 + sum((tex[p + i] >> shift & 255) * w for i, w in enumerate(wx))) >> 8
                           for p in (start + j * (HOME_PW + 3) for j in range(4))]
                    want |= ((128 + sum(c * w for c, w in zip(col, wy))) >> 8) << shift
                assert d[y * HOME_PW + x] == want, (x, y, u, v)
    libc.free(C.addressof(d))
    libc.free(C.addressof(tex))


def test_a_ramp_comes_out_at_the_sub_pixel_position(fw):
    """A cubic B-spline reproduces straight lines: the output of a ramp reads the position sampled."""
    g = api(fw)
    tex = home_tex(fw, 206, 200 + 90, lambda x, y: 0xff400000 | x | min(y, 255) << 8)
    d = exact(C.c_uint, HOME_PW * HOME_H)
    for u, v in ((0, 0), (64, 0), (128, 128), (1000, 192), (16 * 256 + 37, 0)):
        g.home_render(d, HOME_PW, u, v)
        for py, px in ((0, 0), (100, 50), (150, 187), (163, 100)):
            c = d[py * HOME_PW + px]
            assert abs((c & 255) - (u / 256 + px + 1)) <= 1, (u, v, px)
            assert abs((c >> 8 & 255) - (v / 256 + py + 1)) <= 1, (u, v, py)
            assert c >> 16 == 0xff40
    libc.free(C.addressof(d))
    libc.free(C.addressof(tex))


def test_render_at_the_pan_s_far_corner_stays_inside_the_border(fw):
    g = api(fw)
    tw, th = 206, 319
    tex = home_tex(fw, tw, th, lambda x, y: 0xff000000)
    d = exact(C.c_uint, HOME_PW * HOME_H)
    g.home_render(d, HOME_PW, (tw - HOME_PW) * 256, (th - HOME_H) * 256)  # an overrun is the sanitizer's
    assert d[-1] == 0xff000000
    libc.free(C.addressof(d))
    libc.free(C.addressof(tex))


def test_render_honours_the_bitmap_s_pitch(fw):
    g = api(fw)
    tex = home_tex(fw, 206, 319, lambda x, y: 0xffffffff)
    pitch = HOME_PW + 12
    d = exact(C.c_uint, pitch * HOME_H)
    g.home_render(d, pitch, 300, 300)
    assert all(d[y * pitch + HOME_PW - 1] == 0xffffffff and d[y * pitch + HOME_PW] == 0 for y in range(0, HOME_H, 7))
    libc.free(C.addressof(d))
    libc.free(C.addressof(tex))


def test_classic_slanted_cover_matches_the_mips_frame_including_edges_and_reflection(fw):
    ptr, i, u = C.c_void_p, C.c_int, C.c_uint
    render = fw.fn('slant_render', None, ptr, i, i, i, ptr, i, u)
    # A changing colour in every channel exercises both half-column averages and the fade.
    tex = (u * (64 * 64))(*(0xff000000 | k * 0xba7ded & 0xffffff for k in range(64 * 64)))
    frame = (u * (35 * 40))()
    render(frame, 35, 32, 40, tex, 64, 244)
    assert fnv1a(bytes(frame)) == 0x1c6863ee


# Home's pan

def fit(fw, w, h):
    a, b = C.c_int(), C.c_int()
    api(fw).home_fit(w, h, r(a), r(b))
    return a.value, b.value


@pytest.mark.parametrize('w, h', ((0, 0), (0, 100), (100, 0), (8193, 100), (100, 8193), (2**31, 2**31)))
def test_home_fit_unknown_sizes_fill_the_panel(fw, w, h):
    assert fit(fw, w, h) == (HOME_PW, HOME_H)


def test_home_fit_just_covers_the_panel_at_its_proportions(fw):
    rng = random.Random(3)
    for _ in range(500):
        w, h = rng.randint(1, 8192), rng.randint(1, 8192)
        fw_, fh = fit(fw, w, h)
        assert fw_ >= HOME_PW and fh >= HOME_H
        assert fw_ == HOME_PW or fh == HOME_H  # one side exact: just covering
        if fw_ == HOME_PW:
            assert fh == math.ceil(HOME_PW * h / w)
        else:
            assert fw_ == math.ceil(HOME_H * w / h)


@pytest.mark.parametrize('w, h, want', (
    (188, 290, (188, 290)), (376, 580, (188, 290)), (500, 500, (290, 290)), (1000, 100, (2900, 290)), (100, 1000, (188, 1880)),
    (8192, 8192, (290, 290)), (8192, 1, (2375680, 290)), (1, 8192, (188, 1540096))))
def test_home_fit_exact_cases(fw, w, h, want):
    assert fit(fw, w, h) == want


@pytest.mark.parametrize('period', (20000, 26000))
def test_drift_is_a_ping_pong_of_its_period(fw, period):
    g = api(fw)
    home = fw.var('coverflow_home__home', Home)
    at = lambda ms: (setattr(home, 'drift_ms', ms), g.drift_at(30, period))[1]
    step = 30 * 256 // (period >> 4) + 1  # time counts in 16 ms steps
    assert at(0) == 0
    assert at(period) == 30 * 256  # the far end
    assert abs(at(period // 2) - 15 * 256) <= step
    assert abs(at(period + period // 2) - 15 * 256) <= step  # on the way back
    assert at(2 * period) == 0  # a whole cycle later
    assert at(2 * period + 123) == at(123)
    for ms in range(0, period, 997):
        assert at(ms) == at(2 * period - ms), ms
        assert at(ms) <= at(ms + 16)  # rising to the far end


def test_drift_range_zero_never_moves(fw):
    g = api(fw)
    fw.var('coverflow_home__home', Home).drift_ms = 7777
    assert g.drift_at(0, 20000) == 0


def test_drift_holds_its_largest_range_in_32_bits(fw):
    g = api(fw)
    fw.var('coverflow_home__home', Home).drift_ms = 26000
    assert g.drift_at(99, 26000) == 99 * 256


def test_the_pan_starts_at_the_old_crop_and_moves_each_axis_by_its_own_period(fw):
    g = api(fw)
    home = fw.var('coverflow_home__home', Home)
    home.u0, home.v0, home.rx, home.ry = 10, 20, 18, 29
    assert (g.pan_u(), g.pan_v()) == (10 * 256, 20 * 256)
    home.drift_ms = 20000
    assert g.pan_u() == (10 + 18) * 256  # X's far end
    assert g.pan_v() == 20 * 256 + 29 * 256 * (20000 >> 4) // (26000 >> 4)


# The shelf's geometry

def pose(g, t):
    p = Pose()
    g.pose(t, r(p))
    return p


def test_the_angle_tables_are_cosine_and_sine_to_60_degrees(fw):
    cos, sin = fw.var('coverflow_render__cf_cos', C.c_int * 17), fw.var('coverflow_render__cf_sin', C.c_int * 17)
    for k in range(17):
        a = math.radians(60 * k / 16)
        assert abs(cos[k] - 65536 * math.cos(a)) <= 1 and abs(sin[k] - 65536 * math.sin(a)) <= 1, k


def test_a_side_cover_s_pose_by_its_distance(fw):
    g = api(fw)
    p = pose(g, 0)
    assert (p.xc, p.zc, p.c, p.s, p.bright) == (0, 0, 65536, 0, 256)
    p = pose(g, ONE)
    assert (p.xc, p.zc, p.c, p.s, p.bright) == (16 * 128, 16 * 77, 0, 65536, 192)  # #329's shelf: edge-on
    p = pose(g, 2 * ONE)
    assert (p.xc, p.zc, p.bright) == (16 * (128 + 35), 16 * 77, 128)
    assert pose(g, 3 * ONE).bright == 128  # the third out stays (CF_THIRD)
    # and every one past it, drawn whole for as long as any of it shows (a thumb theme's wide ring)
    assert pose(g, 13 * ONE // 4).bright == pose(g, 7 * ONE // 2).bright == pose(g, 15 * ONE // 2).bright == 128


def test_a_cover_s_pose_is_continuous_and_keeps_turning_in_step(fw):
    g = api(fw)
    last = pose(g, 0)
    for t in range(256, 3 * ONE, 257):
        p = pose(g, t)
        assert 0 <= p.xc - last.xc <= 16 and 0 <= p.zc - last.zc <= 16 and last.bright - 2 <= p.bright <= last.bright, t
        assert abs(math.hypot(p.c, p.s) - 65536) < 90  # the 90 degree table's chords: 5.6 degrees a step
        last = p


def test_the_arch_sets_the_centre_back_and_turns_the_shelf_over_its_span(fw):
    g = api(fw)
    arch = fw.fn('arch_pose', None, C.c_int, C.c_void_p)
    th = fw.var('th', Th)
    th.on, th.arch = 1, 1
    span = THEMES[MINIMAL]['cf.arch_span'] * ONE // 100
    # Halfway along the arch the turn is half the side cover's, already at its full depth.
    for t, turn in ((0, 0), (span // 2, ONE // 2), (span, ONE)):
        p, shelf, angle = Pose(), pose(g, t), pose(g, turn)
        arch(t, r(p))
        assert (p.xc, p.bright, p.eye) == (shelf.xc, shelf.bright, shelf.eye)
        assert (p.c, p.s, p.zc) == (angle.c, angle.s, pose(g, max(t, ONE)).zc)


def test_project_and_unproject_are_inverse(fw):
    g = api(fw)
    for t in (0, 1000, ONE // 2, ONE, 3 * ONE // 2):
        p = pose(g, t)
        for u in range(-1260, 1261, 40):
            dx = g.project(r(p), u)
            got, h = C.c_int(), C.c_int()
            assert g.unproject(r(p), dx, r(got), r(h)), (t, u)
            assert abs(got.value - u) <= 16, (t, u)
            assert h.value > 0


def test_unproject_misses_past_the_cover_s_edge(fw):
    g = api(fw)
    p = pose(g, 0)
    u, h = C.c_int(), C.c_int()
    assert g.unproject(r(p), 1279, r(u), r(h)) and u.value == 1279 and h.value == ART * 256
    assert not g.unproject(r(p), 1280, r(u), r(h))
    assert g.unproject(r(p), -1280, r(u), r(h))
    assert not g.unproject(r(p), -1281, r(u), r(h))


def test_the_ring_slot_nearest_first_and_the_side_being_left_farther(fw):
    g = api(fw)
    assert g.slot(0, 0, 0) == 3
    assert (g.slot(100, 1, 0), g.slot(100, 1, 1)) == (4, 2)  # moving right: the right cover is nearer
    assert (g.slot(-100, 1, 0), g.slot(-100, 1, 1)) == (2, 4)


class Ring:
    """The seven covers round the centre, ring[j] the cover j - 3, in a thumb theme's wide ring of
    fifteen (its shelf draws seven a side), the ends left out: .at is what coverflow_render takes."""
    def __init__(self, *covers):
        self.wide = (C.c_void_p * 15)(*([None] * 4 + list(covers)))
        self.at = C.c_void_p(C.addressof(self.wide) + 4 * C.sizeof(C.c_void_p))

    def __setitem__(self, j, cover):
        self.wide[j + 4] = cover


def corner_inset(fw):
    """coverflow_render fills cf_inset once."""
    g = api(fw)
    d = exact(C.c_uint, VIEW_W * VIEW_H)
    ring = Ring()  # kept alive: coverflow_render reads its array
    g.coverflow_render(d, VIEW_W, 0, ring.at)
    libc.free(C.addressof(d))
    return g


def test_hit_the_centre_cover_s_own_box(fw):
    g = api(fw)
    assert g.coverflow_hit(0, CX, 93) == 0
    assert g.coverflow_hit(0, CX - 80, 93) == 0 and g.coverflow_hit(0, CX + 79, 93) == 0
    assert g.coverflow_hit(0, CX, TOP) == 0 and g.coverflow_hit(0, CX, TOP + ART - 1) == 0
    assert g.coverflow_hit(0, CX, TOP - 1) == MISS
    assert g.coverflow_hit(0, CX, TOP + ART) == MISS  # the reflection is no target


def test_hit_a_rounded_corner_is_left_out(fw):
    g = corner_inset(fw)
    assert g.coverflow_hit(0, CX - 80, TOP) == MISS and g.coverflow_hit(0, CX + 79, TOP + ART - 1) == MISS
    assert g.coverflow_hit(0, CX - 70, TOP) == 0  # past the 11 px corner
    assert g.coverflow_hit(0, CX - 80, TOP + 20) == 0


def test_hit_across_the_shelf_at_rest(fw):
    g = api(fw)
    got = [g.coverflow_hit(0, x, 93) for x in range(VIEW_W)]
    hits = [h for h in got if h != MISS]
    assert sorted(set(hits)) == [-3, -2, -1, 0, 1, 2, 3]  # the third out stays, at CF_BRIGHT2
    assert hits == sorted(hits)
    assert got[0] == -3 and got[-1] == 3  # the third out runs off the frame
    assert got[CX - 81] == -1 and got[CX + 80] == 1


def test_hit_mirrors_about_the_centre_line(fw):
    g = api(fw)
    for x in range(0, 2 * CX, 3):
        for y in (40, 93, 150):
            a, b = g.coverflow_hit(0, x, y), g.coverflow_hit(0, 2 * CX - 1 - x, y)
            assert a == (b if b == MISS else -b), (x, y)


def texture(j):
    """A flat cover whose green over red says which: brightness scales both. The screen's BGRA8888."""
    t = exact(C.c_uint, ART * ART)
    t[:] = [0xfff00000 | (30 + 30 * j) << 8] * (ART * ART)
    return t


def bgra(p):
    """A colour red low (RGBA8888) as a texture and the frame hold it: the screen's BGRA8888, red at
    bit 16."""
    return p & 0xff00ff00 | (p & 255) << 16 | p >> 16 & 255


def test_hit_names_the_cover_drawn_there(fw):
    g = api(fw)
    ring = [texture(j) for j in range(7)]
    d = exact(C.c_uint, VIEW_W * VIEW_H)
    wide = Ring(*[C.addressof(t) for t in ring])
    pointers = wide.at
    checked = 0
    for frac in (0, 8000, 16000, 32767, -8000, -32768):
        g.coverflow_render(d, VIEW_W, frac, pointers)

        def cover(x, y):
            c = d[y * VIEW_W + x]
            red, green = c >> 16 & 255, c >> 8 & 255  # BGRA8888
            if red < 8:
                return None
            return round(((green / red * 240) - 30) / 30)
        for y in (26, 45, 70, 90):  # above the horizon: no reflection reaches here
            for x in range(2, VIEW_W - 2):
                if len({cover(x + k, y) for k in (-2, -1, 0, 1, 2)} | {cover(x, y - 1), cover(x, y + 1)}) > 1:
                    continue  # an edge's blend
                j = cover(x, y)
                got = g.coverflow_hit(frac, x, y)
                if j is None:  # nothing drawn: no cover, or one past the seven this ring holds
                    assert got == MISS or abs(got) > 3, (frac, x, y)
                elif abs((j - 3) * ONE - frac) < 13 * ONE // 4:  # at least a quarter bright
                    assert got == j - 3, (frac, x, y)
                    checked += 1
    assert checked > 2000
    for t in (*ring, d):
        libc.free(C.addressof(t))


def test_the_centre_cover_comes_out_texel_for_texel(fw):
    g = api(fw)
    tex = exact(C.c_uint, ART * ART)
    tex[:] = [0xff000000 | x | y << 8 | 0x55 << 16 for x in range(ART) for y in range(ART)]  # a texture: by columns
    d = exact(C.c_uint, VIEW_W * VIEW_H)
    ring = Ring()
    ring[3] = C.addressof(tex)
    g.coverflow_render(d, VIEW_W, 0, ring.at)
    for y in range(12, ART - 12):
        for x in range(ART):
            assert d[(TOP + y) * VIEW_W + CX - 80 + x] == tex[x * ART + y], (x, y)
    for t in (tex, d):
        libc.free(C.addressof(t))


def test_thin_lines_on_a_side_cover_do_not_blink_as_it_turns(fw):
    """Red in alternate columns, green in alternate rows, blue a ramp across the art."""
    g = api(fw)
    tex = exact(C.c_uint, ART * ART)
    tex[:] = [0xff000000 | (x % 2) * 0xff0000 | (y % 2) * 0xff00 | x for x in range(ART) for y in range(ART)]
    d = exact(C.c_uint, VIEW_W * VIEW_H)
    ring = Ring()
    ring[4] = C.addressof(tex)
    horizon = THEMES[MINIMAL]['cf.horizon']
    for frac in range(-ONE // 16, ONE // 16 + 1, ONE // 256):
        g.coverflow_render(d, VIEW_W, frac, ring.at)
        p = pose(g, ONE - frac)
        for dx in range(85, 103):  # the steep part, several texture columns to a pixel
            u, h = C.c_int(), C.c_int()
            assert g.unproject(r(p), 16 * dx + 8, r(u), r(h))
            top = TOP * 256 + ART * 256 * horizon // 100 - h.value * horizon // 100
            for y in (72, 112, 132):
                pixel = d[y * VIEW_W + CX + dx]
                red, green, blue = pixel >> 16 & 255, pixel >> 8 & 255, pixel & 255
                v = (y * 256 + 128 - top) * ART / h.value - .5
                # The narrow stripes average to half red. The rows blend at their
                # projected centres, and the ramp still points at the same column.
                assert abs(red - p.bright / 2) <= 3, (frac, dx, y)
                assert abs(green - (1 - abs(v % 2 - 1)) * p.bright) <= 4, (frac, dx, y)
                assert abs(blue - (u.value / 16 + ART / 2 - .5) * p.bright / 256) <= 2, (frac, dx, y)
    for t in (tex, d):
        libc.free(C.addressof(t))


def test_the_reflection_mirrors_the_cover_and_fades_out_in_46_px(fw):
    g = api(fw)
    tex = exact(C.c_uint, ART * ART)
    tex[:] = [0xff000000 | (y + 60) << 16 for x in range(ART) for y in range(ART)]  # red
    d = exact(C.c_uint, VIEW_W * VIEW_H)
    ring = Ring()
    ring[3] = C.addressof(tex)
    g.coverflow_render(d, VIEW_W, 0, ring.at)
    bottom = TOP + ART
    for k in range(46):
        red = d[(bottom + k) * VIEW_W + CX] >> 16 & 255  # BGRA8888
        mirrored = ART - 1 - k + 60
        assert abs(red - mirrored * 90 / 256 * (1 - (k + .5) / 46)) <= 2, k
    assert all(d[y * VIEW_W + CX] == 0xff000000 for y in range(bottom + 46, VIEW_H))
    for t in (tex, d):
        libc.free(C.addressof(t))


def test_every_pixel_of_a_frame_is_opaque_and_stays_in_the_frame(fw):
    g = api(fw)
    ring = [texture(j) for j in range(7)]
    d = exact(C.c_uint, VIEW_W * VIEW_H)
    wide = Ring(*[C.addressof(t) for t in ring])
    pointers = wide.at
    for frac in range(-32768, 32768, 7001):
        g.coverflow_render(d, VIEW_W, frac, pointers)
        assert all(x >> 24 == 255 for x in d)
    for t in (*ring, d):
        libc.free(C.addressof(t))


def test_covers_mirror_when_the_frame_does(fw):
    g = api(fw)
    tex = exact(C.c_uint, ART * ART)
    tex[:] = [0xff000000 | (x + 40) | (y + 40) << 8 for x in range(ART) for y in range(ART)]
    flip = exact(C.c_uint, ART * ART)
    flip[:] = [0xff000000 | (ART - 1 - x + 40) | (y + 40) << 8 for x in range(ART) for y in range(ART)]
    a, b = exact(C.c_uint, VIEW_W * VIEW_H), exact(C.c_uint, VIEW_W * VIEW_H)
    ring = Ring()
    for frac in (0, 12345, -ONE // 4):
        ring[2], ring[4] = C.addressof(tex), None
        g.coverflow_render(a, VIEW_W, frac, ring.at)
        ring[2], ring[4] = None, C.addressof(flip)
        g.coverflow_render(b, VIEW_W, -frac, ring.at)
        for y in range(0, VIEW_H, 11):
            for x in range(0, 2 * CX):
                assert a[y * VIEW_W + x] == b[y * VIEW_W + 2 * CX - 1 - x], (frac, x, y)
    for t in (tex, flip, a, b):
        libc.free(C.addressof(t))


# The row at speed, going by letters and folding back onto the chosen album

@pytest.mark.parametrize('fast', (0, 1))
def test_the_row_window_starts_at_the_last_cover_with_width_only_in_fast_navigation(fw, style, fast):
    Config(fw, BIGLIBRARY=fast)
    fw.fn('cf_restyle', None)()
    window = fw.fn('coverflow_window', C.c_int, C.c_int)
    th = fw.var('th', Th)
    th.on = 1
    cfs = C.addressof(fw.var('cfs', C.c_char))
    C.c_short.from_address(cfs + style['row_width']).value = 100
    for direction in (-1, 1):
        th.lead = direction * 3
        # At full narrowing only the facing cover, then one neighbour each side, has width.
        for edge, behind in ((100, 0), (200, 1)):
            C.c_short.from_address(cfs + style['row_edge']).value = edge
            shift = CF_WIDE_REACH - behind if fast else 0
            assert window(0) == direction * (3 + shift)


@pytest.fixture
def letter_frame(fw):
    """Keep each album's colour as the renderer moves its fifteen-cover window."""
    Config(fw, BIGLIBRARY=1)
    g = api(fw)
    window = fw.fn('coverflow_window', C.c_int, C.c_int)
    th = fw.var('th', Th)
    art = [texture(j) for j in range(6)]
    covers = [C.addressof(t) for t in art] + [None]  # one missing texture
    d = exact(C.c_uint, VIEW_W * VIEW_H)

    def frame(frac=0, album=0):
        centre = album + (window(frac) if th.on and not th.fold else 0)
        ring = Ring()
        for i in range(-CF_WIDE_REACH, CF_WIDE_REACH + 1):
            ring[CF_REACH + i] = covers[(centre + i) % len(covers)]
        g.coverflow_render(d, VIEW_W, frac, ring.at)
        return bytes(d)

    yield frame
    for buf in (*art, d):
        libc.free(C.addressof(buf))


@pytest.mark.parametrize('direction', (-1, 1))
def test_the_row_keeps_each_album_in_place_at_both_ends_of_the_entry_into_letters(fw, letter_frame, direction):
    th = fw.var('th', Th)
    th.on, th.pos, th.lead = 1, direction * .25, direction * 3
    th.vel, th.lead_v = direction * .016, direction * .009
    frac = int(th.pos * ONE)
    moving = letter_frame(frac)
    th.jump, th.lean, th.enter = 1, -direction, THEMES[MINIMAL]['cf.enter_albums']
    assert letter_frame(frac) == moving
    th.enter /= 2
    advancing = letter_frame(frac)
    th.lead_v = 0
    stopped = letter_frame(frac)
    assert advancing != stopped
    th.lead_v = -direction * .009  # a reversal can't send the facing point backwards
    assert letter_frame(frac) == stopped
    th.enter = 1e-5  # still entering, but the travel rounds to its end in 16.16
    last = letter_frame(frac)
    assert last != moving
    at = fw.fn('coverflow_hold', C.c_float)()
    album = math.floor(at + .5)
    th.enter = th.lead = 0
    assert letter_frame(int((at - album) * ONE), album) == last


@pytest.mark.parametrize('lean', (-1, 1))
@pytest.mark.parametrize('tilt, row_key', ((90, 72), (60, 99)))
def test_the_fold_lands_on_the_still_shelf_even_across_clock_wrap(fw, letter_frame, style, lean, tilt, row_key):
    th = fw.var('th', Th)
    cfs = C.addressof(fw.var('cfs', C.c_char))
    C.c_short.from_address(cfs + style['tilt']).value = tilt
    # Nearly parallel edges put the eye beyond the integer projection's range.
    C.c_short.from_address(cfs + style['row_key']).value = row_key
    th.on, th.lean, th.lead = 1, lean, -3 * lean
    fw.fn('coverflow_hold', C.c_float)()
    th.lead, th.fold, th.fold_at = 0, 1, 0xffffff80
    now = th.fold_at
    fw.mock('time_now_ms', lambda *_: now & 0xffffffff)
    progress = fw.fn('fold_t16', C.c_int)
    start = letter_frame()
    now += 225  # halfway through CF_FOLD_MS, across the 32-bit clock's wrap
    assert progress() == ONE // 2
    middle = letter_frame()
    now += 225
    landed = letter_frame()
    assert start != middle != landed
    th.on = th.fold = 0
    fw.var('coverflow_render__cf_still', C.c_int).value = 1
    assert landed == letter_frame()


# A decoded image into a texture

def bitmap(fw, w, h, pixels, format=1, stride=None, loads=True):
    """widget_load_image: a bitmap_t of w, h and format, pixels the bytes its lock gives."""
    def load(owner, url, b, *_):
        if not loads:
            return 1
        C.c_uint.from_address(b).value, C.c_uint.from_address(b + 4).value = w, h
        C.c_ushort.from_address(b + 14).value = format
        return 0
    fw.mock('widget_load_image', load)
    fw.mock('bitmap_lock_buffer_for_read', lambda *_: C.addressof(pixels))
    fw.mock('bitmap_get_line_length', lambda *_: stride or 4 * w)


def rgba(w, h, colour):
    data = bytes(b for y in range(h) for x in range(w) for b in colour(x, y))
    return (C.c_ubyte * len(data)).from_buffer_copy(data)


def decoded(fw, unload=1, bar=0):
    out = exact(C.c_uint, ART * ART)
    ok = fw.fn('cf_decode', C.c_int, C.c_char_p, C.c_void_p, C.c_int, C.c_uint)(b'x', out, unload, bar)
    return ok, out


def test_decode_a_square_cover_is_copied(fw):
    pixels = rgba(ART, ART, lambda x, y: (x, y, 7, 255))
    bitmap(fw, ART, ART, pixels)
    ok, out = decoded(fw)
    assert ok == 1 and all(out[x * ART + y] == bgra(0xff070000 | y << 8 | x) for y in range(ART) for x in range(ART))  # by columns
    assert fw.calls('widget_unload_image')


def test_decode_a_wide_cover_sits_between_black_bars(fw):
    pixels = rgba(320, 160, lambda x, y: (200, 0, 0, 255))
    bitmap(fw, 320, 160, pixels)
    _, out = decoded(fw)
    column = [out[80 * ART + y] for y in range(ART)]
    assert column == [0xff000000] * 40 + [0xffc80000] * 80 + [0xff000000] * 40
    _, out = decoded(fw, bar=0xf4)  # the landing's: Now Playing's paper
    assert [out[80 * ART + y] for y in range(ART)] == [0xfff4f4f4] * 40 + [0xffc80000] * 80 + [0xfff4f4f4] * 40


def test_decode_a_tall_cover_too(fw):
    pixels = rgba(80, 160, lambda x, y: (0, 200, 0, 255))
    bitmap(fw, 80, 160, pixels)
    _, out = decoded(fw)
    assert [out[x * ART + 80] for x in range(ART)] == [0xff000000] * 40 + [0xff00c800] * 80 + [0xff000000] * 40


def test_decode_scales_by_the_nearest_texel_from_a_larger_one(fw):
    pixels = rgba(320, 320, lambda x, y: (x // 2, y // 2, 0, 255))
    bitmap(fw, 320, 320, pixels)
    _, out = decoded(fw)
    assert all(out[x * ART + y] == 0xff000000 | y << 8 | x << 16 for y in (0, 80, 159) for x in (0, 80, 159))


def test_decode_blends_a_transparent_pixel_over_the_black_page(fw):
    pixels = rgba(ART, ART, lambda x, y: (200, 100, 50, 128))
    bitmap(fw, ART, ART, pixels)
    _, out = decoded(fw)
    assert out[0] == 0xff000000 | (200 * 128 // 255) << 16 | (100 * 128 // 255) << 8 | 50 * 128 // 255


BITMAP_ORDERS = ((0, 1, 2, 3), (3, 2, 1, 0), (2, 1, 0, 3), (1, 2, 3, 0))


@pytest.mark.parametrize('format, order', tuple(enumerate(BITMAP_ORDERS, 1)))
def test_a_disc_fills_its_corners_and_bars_with_its_own_top_grey(fw, format, order):
    def pixel(x, y):
        channels = [0] * 4
        if (x, y) == (2, 0):
            for at, value in zip(order, (97, 98, 99, 255)):
                channels[at] = value
        return channels
    bitmap(fw, 4, 2, rgba(4, 2, pixel), format)
    ok, out = decoded(fw, bar=0xfffffffe)  # CF_DISC
    assert ok and out[0] == out[40] == out[ART * ART - 1] == 0xff616161
    assert out[80 * ART + 40] == 0xff616263 and len(fw.calls('bitmap_unlock_buffer')) == 1


@pytest.mark.parametrize('format, order', tuple(enumerate(BITMAP_ORDERS, 1)))
def test_decode_reads_each_32_bit_format(fw, format, order):
    r_, g_, b_ = 10, 20, 30
    colour = [0] * 4
    colour[order[0]], colour[order[1]], colour[order[2]], colour[order[3]] = r_, g_, b_, 255
    pixels = rgba(ART, ART, lambda x, y: colour)
    bitmap(fw, ART, ART, pixels, format)
    assert decoded(fw)[1][0] == 0xff000000 | r_ << 16 | g_ << 8 | b_


@pytest.mark.parametrize('order', BITMAP_ORDERS)
def test_home_filter_averages_alpha_over_paper_in_each_format(fw, order):
    ptr, i, u = C.c_void_p, C.c_int, C.c_uint
    draw = fw.fn('coverflow_home__box_filter', None, ptr, u, ptr, u, u, ptr, i, i, i, i, i, u)
    rng, paper = random.Random(27), bytes((11, 125, 239))
    for w, h, aw, ah in ((1, 1, 1, 1), (2, 3, 7, 5), (7, 5, 3, 3), (16, 16, 4, 4),
                         (31, 23, 7, 4), (49, 73, 4, 5)):
        stride = w * 4 + 3
        data = rng.randbytes(h * stride)
        out = (u * (ah * (aw + 1)))()
        draw(data, stride, bytes(order), w, h, out, aw + 1, aw, ah, 0, aw, int.from_bytes(paper, 'little'))
        for y in range(ah):
            y0 = y * h // ah
            y1 = max(y0 + 1, (y + 1) * h // ah)
            for x in range(aw):
                x0 = x * w // aw
                x1 = max(x0 + 1, (x + 1) * w // aw)
                pixels = [j * stride + k * 4 for j in range(y0, y1, (y1 - y0 + 3) // 4)
                          for k in range(x0, x1, (x1 - x0 + 3) // 4)]
                want = 0xff000000
                for channel, bg in enumerate(paper):
                    total = sum(bg * 255 + (data[p + order[channel]] - bg) * data[p + order[3]] for p in pixels)
                    want |= total // (255 * len(pixels)) << (8 * channel)
                assert out[y * (aw + 1) + x] == want
            assert out[y * (aw + 1) + aw] == 0
        for left, cols in {(0, 1), (aw - 1, 1), (aw // 3, aw - aw // 3)}:  # some of the columns: the same texels
            part = exact(u, ah * cols)
            draw(data, stride, bytes(order), w, h, part, cols, aw, ah, left, cols, int.from_bytes(paper, 'little'))
            assert list(part) == [out[y * (aw + 1) + left + x] for y in range(ah) for x in range(cols)]
            libc.free(C.addressof(part))


def test_decode_honours_the_stride(fw):
    data = bytearray((ART * 4 + 8) * ART)
    for y in range(ART):
        data[y * (ART * 4 + 8):y * (ART * 4 + 8) + ART * 4] = bytes((1, y, 3, 255)) * ART
    pixels = (C.c_ubyte * len(data)).from_buffer(data)
    bitmap(fw, ART, ART, pixels, stride=ART * 4 + 8)
    assert decoded(fw)[1][159] == 0xff010003 | 159 << 8  # texel 0, 159


@pytest.mark.parametrize('w, h, format', ((0, 160, 1), (160, 0, 1), (4097, 160, 1), (160, 4097, 1), (160, 160, 0), (160, 160, 5)))
def test_decode_refuses_what_it_can_t_read(fw, w, h, format):
    pixels = (C.c_ubyte * 4)()
    bitmap(fw, w, h, pixels, format)
    assert decoded(fw)[0] == 0 and fw.calls('widget_unload_image')


@pytest.mark.parametrize('stride', [7, 0x40000004, 0xffffffff])
def test_decode_refuses_a_short_or_wrapping_cover_stride_before_locking(fw, stride):
    bitmap(fw, 2, 4, (C.c_ubyte * 32)(), stride=stride)
    assert decoded(fw)[0] == 0 and fw.calls('widget_unload_image')
    assert not fw.calls('bitmap_lock_buffer_for_read')


def test_decode_of_no_image_or_a_kept_one(fw):
    pixels = rgba(ART, ART, lambda x, y: (1, 2, 3, 255))
    bitmap(fw, ART, ART, pixels, loads=False)
    assert decoded(fw)[0] == 0
    bitmap(fw, ART, ART, pixels)
    assert decoded(fw, unload=0)[0] == 1 and not fw.calls('widget_unload_image')  # a theme image: the manager keeps it


def tex_rig(fw, w, h, pixels, **kw):
    bitmap(fw, w, h, pixels, **kw)
    frame = C.create_string_buffer(0x40)
    fw.mock('bitmap_create_ex', lambda *_: C.addressof(frame))
    return fw.fn('coverflow_home__home_tex', C.c_int, C.c_char_p), fw.var('coverflow_home__home', Home), frame


@pytest.mark.parametrize('stride', [7, 0x40000004, 0xffffffff])
def test_home_and_classic_skip_bad_cover_rows_before_locking(fw, stride):
    tex, home, _ = tex_rig(fw, 2, 4, (C.c_ubyte * 32)(), stride=stride)
    assert tex(b'x') == 0 and not home.tex and fw.calls('widget_unload_image')
    url = C.create_string_buffer(b'cover.jpg')
    fw.mock('widget_get_prop_str', lambda *_: C.addressof(url))
    fw.fn('coverflow_slant', None, C.c_void_p, C.c_void_p, C.c_uint)(None, None, 0)
    assert len(fw.calls('widget_load_image')) == 2
    assert not fw.calls('bitmap_lock_buffer_for_read')


def test_home_tex_zooms_a_cover_by_a_tenth_with_its_pan_s_margin(fw):
    pixels = rgba(300, 300, lambda x, y: (10, 20, 30, 255))
    tex, home, frame = tex_rig(fw, 300, 300, pixels)
    assert tex(b'x') == 1
    assert (home.rx, home.ry) == (29, 29)  # the fit, 290 square, plus 10%
    assert (home.tw, home.u0) == (2 + 188 + 29 + 3, 2)  # the panel at the old crop, its pan and the filters' reach
    assert (home.v0, home.du) == (0, -1)  # the frame not drawn yet
    assert struct.unpack_from('<H', frame, 0xc)[0] & 1  # opaque


# 290 high: each crop from none to three columns, a square, then the widest that pans. The last two: 16:9 and tall.
@pytest.mark.parametrize('w, h', (*((188 + k, 290) for k in range(8)), (290, 290), (630, 290), (320, 180), (100, 200)))
def test_home_tex_draws_as_the_whole_cover_s_texture_wherever_the_pan_goes(fw, w, h):
    ptr, i, u = C.c_void_p, C.c_int, C.c_uint
    g, data = api(fw), random.Random(w).randbytes(w * h * 4)
    tex, home, _ = tex_rig(fw, w, h, (C.c_ubyte * len(data)).from_buffer_copy(data))
    assert tex(b'x') == 1
    fit_w, fit_h = (i * 1)(), (i * 1)()
    fw.fn('coverflow_home__home_fit', None, u, u, ptr, ptr)(w, h, fit_w, fit_h)
    aw, ah = fit_w[0] * 11 // 10, fit_h[0] * 11 // 10
    ts = aw + 3
    whole = exact(u, ts * (ah + 3))
    first = C.addressof(whole) + (ts + 1) * 4
    fw.fn('coverflow_home__box_filter', None, ptr, u, ptr, u, u, ptr, i, i, i, i, i, u)(
        data, w * 4, bytes((0, 1, 2, 3)), w, h, first, ts, aw, ah, 0, aw, 0)
    for y in range(ah):
        g.home_sharpen(first + y * ts * 4, aw, 1)
    for x in range(aw):
        g.home_sharpen(first + x * 4, ah, ts)
    rows = [whole[y * ts + 1:y * ts + 1 + aw] for y in range(1, ah + 1)]
    rows = [[row[0], *row, row[-1], row[-1]] for row in (rows[0], *rows, rows[-1], rows[-1])]
    whole[:] = [texel for row in rows for texel in row]
    part, tw, part_u, part_v = home.tex, home.tw, home.u0 * 256, home.v0 * 256
    whole_u = (fit_w[0] - HOME_PW) // 2 * 256
    frames = [exact(u, HOME_PW * HOME_H) for _ in range(2)]
    for du, dv in ((0, 0), (home.rx * 256, home.ry * 256), (home.rx * 256 - 1, 0), (777, home.ry * 256 - 1), (128, 300)):
        g.home_render(frames[0], HOME_PW, part_u + du, part_v + dv)
        home.tex, home.tw = C.addressof(whole), aw
        g.home_render(frames[1], HOME_PW, whole_u + du, part_v + dv)
        home.tex, home.tw = part, tw
        assert bytes(frames[0]) == bytes(frames[1]), (du, dv)
    for block in (whole, *frames):
        libc.free(C.addressof(block))


def test_home_tex_a_flat_cover_stays_flat_out_to_its_border(fw):
    pixels = rgba(300, 300, lambda x, y: (10, 20, 30, 255))
    tex, home, _ = tex_rig(fw, 300, 300, pixels)
    tex(b'x')
    ts = home.tw + 3
    data = (C.c_uint * (ts * (319 + 3))).from_address(home.tex)
    assert all(v == 0xff1e140a for v in data)


def test_home_tex_blends_over_the_black_page(fw):
    pixels = rgba(300, 300, lambda x, y: (200, 200, 200, 128))
    tex, home, _ = tex_rig(fw, 300, 300, pixels)
    tex(b'x')
    want = 200 * 128 * 255 // (255 * 255)
    assert (C.c_uint * 8).from_address(home.tex)[5] & 255 == want


def test_home_tex_a_load_that_fails_says_so(fw):
    pixels = (C.c_ubyte * 4)()
    tex, _, _ = tex_rig(fw, 300, 300, pixels, loads=False)
    assert tex(b'x') == -1


@pytest.mark.parametrize('w, h, format', ((8192, 1, 1), (1, 8192, 1), (300, 300, 5), (300, 300, 0), (8193, 300, 1), (0, 300, 1)))
def test_home_tex_a_cover_it_won_t_pan_stays_still(fw, w, h, format):
    pixels = (C.c_ubyte * 4)()
    tex, home, _ = tex_rig(fw, w, h, pixels, format=format)
    assert tex(b'x') == 0 and home.tw == 0 and fw.calls('widget_unload_image')


# Touch: a fling's speed

def touches(fw, *samples):
    g = api(fw)
    for x, t in samples:
        g.sample(x, t)
    return g


def test_velocity_with_no_samples_or_one(fw):
    g = api(fw)
    assert g.velocity(0) == 0
    g.sample(10, 100)
    assert g.velocity(100) == 0  # no time passed


def test_velocity_is_px_a_second(fw):
    assert touches(fw, (0, 0), (10, 10), (20, 20)).velocity(20) == 1000


def test_velocity_is_signed(fw):
    assert touches(fw, (100, 0), (80, 10)).velocity(10) == -2000


def test_velocity_resting_60_ms_is_none(fw):
    g = touches(fw, (0, 0), (10, 10))
    assert g.velocity(70) == 1000
    assert g.velocity(71) == 0


def test_velocity_looks_back_100_ms_only(fw):
    g = touches(fw, (0, 0), (500, 10), (510, 110), (520, 120))
    assert g.velocity(120) == 1000
    g = touches(fw, (900, 0), (950, 20), (1050, 120))
    assert g.velocity(120) == 1000  # exactly 100 ms back is in: 100 px in 100 ms


@pytest.mark.parametrize('start, end, want', ((0, 100, 6000), (100, 0, -6000), (0, 60, 6000)))
def test_velocity_clamps_a_burst_of_queued_moves(fw, start, end, want):
    assert touches(fw, (start, 0), (end, 10)).velocity(10) == want


def test_velocity_the_ring_keeps_the_last_8(fw):
    g = api(fw)
    for k in range(30):
        g.sample(5 * k + (9000 if k < 22 else 0), 10 * k)  # the first 22, far off, have left the ring
    assert g.velocity(290) == 500
    assert fw.var('coverflow__tc', Touch).n == 30


def test_velocity_through_the_clock_s_wrap(fw):
    base = 2**32 - 15
    assert touches(fw, (0, base), (10, base + 10), (20, (base + 20) % 2**32)).velocity((base + 20) % 2**32) == 1000


def test_sample_fills_the_ring_in_order(fw):
    g = api(fw)
    tc = fw.var('coverflow__tc', Touch)
    for k in range(9):
        g.sample(k, 100 + k)
    assert list(tc.sx) == [8, 1, 2, 3, 4, 5, 6, 7] and tc.st[0] == 108 and tc.n == 9


@pytest.mark.parametrize('a, b, q', ((7, 2, 3), (-7, 2, -4), (6, 2, 3), (-6, 2, -3), (0, 5, 0), (-1, 5, -1), (1, 5, 0)))
def test_floor_div_rounds_down_past_zero(fw, a, b, q):
    assert api(fw).floor_div(a, b) == q


@pytest.mark.parametrize('off, want', ((0, 0), (54, 0), (55, 110), (56, 110), (-54, 0), (-55, 0), (-56, -110), (165, 220), (-165, -110), (110, 110)))
def test_round_stride_to_the_nearest_whole_cover(fw, off, want):
    assert api(fw).round_stride(off, 110) == want


def cf(fw):
    return fw.var('cf', Cf)


@pytest.mark.parametrize('slide, screen, timer, live', ((1, COVERS, 0, 1), (0, COVERS, 0, 0), (1, TRACKS, 0, 0), (1, PREPARING, 0, 0), (1, COVERS, 5, 0)))
def test_covers_live_needs_the_covers_with_no_change_pending(fw, slide, screen, timer, live):
    c = cf(fw)
    c.slide, c.screen, c.timer = slide, screen, timer
    assert api(fw).covers_live() == live


class Shelf:
    """An artist's slide_menu: its index, offset and animator in plain memory, n albums, stride 110."""
    def __init__(self, fw, n=4, index=1, offset=0, scoped=ARTIST_ALBUMS):
        self.fw, self.g, self.raw, self.anim = fw, api(fw), C.create_string_buffer(0x200), C.create_string_buffer(0x100)
        self.p = C.addressof(self.raw)
        self.set(0x78, index)
        self.set(0x84, 10)  # the spacer
        self.set(0x94, offset)
        fw.mock('widget_count_children', lambda *_: n)
        fw.mock('slide_menu_item_width', lambda *_: 100)
        fw.mock('widget_animator_scroll_create', lambda *_: C.addressof(self.anim))
        fw.mock('widget_animator_on', lambda *_: 1)
        self.goals = []
        fw.mock('widget_animator_scroll_set_params', lambda a, x0, y0, x1, y1, _: self.goals.append(C.c_int(x1).value))
        c = cf(fw)
        c.slide, c.screen, c.scoped = self.p, COVERS, scoped

    def set(self, off, v):
        struct.pack_into('<i', self.raw, off, v)

    def get(self, off):
        return struct.unpack_from('<i', self.raw, off)[0]

    @property
    def ms(self):
        return struct.unpack_from('<i', self.anim, 0x20)[0]


def test_stride_is_an_item_and_its_spacer(fw):
    s = Shelf(fw)
    assert s.g.stride_of(s.p) == 110


def test_the_library_s_covers_are_unbounded(fw):
    s = Shelf(fw, scoped=0)
    assert s.g.bound(9999, 110, 1) == 9999 and s.g.bound(-9999, 110, -1) == -9999


def test_bound_stops_at_the_ends_without_rubber(fw):
    s = Shelf(fw, n=4, index=1)
    hi, lo = 110, -220  # one album before this one, two after
    assert [s.g.bound(x, 110, 0) for x in (hi, hi + 1, 500, lo, lo - 1, -500, 0)] == [hi, hi, hi, lo, lo, lo, 0]


def test_the_rubber_band_is_ios_s_and_never_reaches_half_a_cover(fw):
    s = Shelf(fw, n=4, index=1)
    d = 2 * 110 // 5
    assert s.g.bound(50, 110, 1) == 50  # inside: nothing
    last = 110
    for x in range(1, 2000, 7):
        got = s.g.bound(110 + x, 110, 1)
        want = x * .55 / (1 + x * .55 / d)
        assert abs(got - 110 - want) <= 1, x
        assert last <= got < 110 + 55, x  # it gives ever less, and the centre stays clear of the wrap
        last = got
    assert s.g.bound(-220 - 100, 110, 1) == -220 - (s.g.bound(110 + 100, 110, 1) - 110)  # the other end alike


def test_unbound_undoes_the_rubber_band(fw):
    s = Shelf(fw, n=4, index=1)
    for x in range(1, 300, 3):
        shown = s.g.bound(110 + x, 110, 1)  # both truncate, so the finger lies between two shown pixels' inverses
        if shown > 110 and shown + 1 - 110 < 44:
            assert s.g.bound(shown, 110, -1) <= 110 + x <= s.g.bound(shown + 1, 110, -1) + 1, x


def test_unbound_inside_or_past_the_band_s_limit_is_itself(fw):
    s = Shelf(fw, n=4, index=1)
    assert s.g.bound(50, 110, -1) == 50
    assert s.g.bound(110 + 44, 110, -1) == 110 + 44  # a is d: the formula would divide by nothing


@pytest.mark.parametrize('offset, want', ((40, 0), (60, 110), (-40, 0), (-60, -110), (0, 0)))
def test_a_release_with_no_speed_settles_on_the_nearest_cover(fw, offset, want):
    s = Shelf(fw, scoped=0, offset=offset)
    s.g.release(0)
    if offset:
        assert s.goals == [want] and s.ms == 280


def test_a_release_at_rest_does_nothing(fw):
    s = Shelf(fw, scoped=0)
    s.g.release(0)
    assert not s.goals and not fw.calls('widget_animator_scroll_create')


def test_a_flick_carries_400_ms_and_lands_on_a_whole_cover(fw):
    s = Shelf(fw, scoped=0, offset=0)
    s.g.release(900)  # 1100 px/s of offset: 440 px on
    assert s.goals == [440]
    assert s.ms == 3000 * 440 // 1100  # cubic out starts at three times the mean


def test_a_flick_never_goes_back_against_itself(fw):
    s = Shelf(fw, scoped=0, offset=50)
    s.g.release(250)
    assert s.goals[-1] >= 110


def test_a_backward_flick_never_goes_forward(fw):
    s = Shelf(fw, scoped=0, offset=-50)
    s.g.release(-250)
    assert s.goals[-1] <= -110


@pytest.mark.parametrize('offset, v, ms', ((0, 123, 1400), (100, 131, 280), (0, 900, 1200)))
def test_a_glide_is_three_times_its_mean_time_within_its_limits(fw, offset, v, ms):
    s = Shelf(fw, scoped=0, offset=offset)
    s.g.release(v)
    assert s.ms == ms


def test_a_flick_past_an_artist_s_last_album_stops_there(fw):
    s = Shelf(fw, n=4, index=1, offset=100)
    s.g.release(3000)
    assert s.goals == [110]


def event(kind, x=0, y=0, t=1):
    raw = C.create_string_buffer(0x40)
    struct.pack_into('<i', raw, 0, kind)
    struct.pack_into('<I', raw, 8, t)
    struct.pack_into('<ii', raw, 0x18, x, y)
    return raw


DOWN, MOVE, UP, ABORT = 0x100, 0x102, 0x104, 0x107


def test_a_touch_stamps_its_own_time_or_the_clock_s(fw):
    g = api(fw)
    fw.mock('time_now_ms', lambda *_: 777)
    assert g.stamp(event(UP, t=55)) == 55 and g.stamp(event(UP, t=0)) == 777


def test_a_drag_moves_the_covers_after_the_slop(fw):
    s = Shelf(fw, scoped=0, offset=0)
    touch = s.g.touch
    touch(None, event(DOWN, 100, 50))
    tc = fw.var('coverflow__tc', Touch)
    assert tc.down and not tc.drag
    touch(None, event(MOVE, 107, 50))
    assert not tc.drag and s.get(0x94) == 0  # inside the slop: still a tap
    touch(None, event(MOVE, 110, 50))
    assert tc.drag and tc.x == 110 and s.get(0x94) == 0  # no jump by the slop
    touch(None, event(MOVE, 200, 50))
    assert s.get(0x94) == 110  # 90 px of finger is one album


def test_a_mostly_vertical_touch_is_stock_s(fw):
    s = Shelf(fw, scoped=0)
    s.g.touch(None, event(DOWN, 100, 50))
    s.g.touch(None, event(MOVE, 102, 70))
    assert not fw.var('coverflow__tc', Touch).down


def test_a_touch_on_a_changing_screen_is_not_taken(fw):
    s = Shelf(fw, scoped=0)
    cf(fw).timer = 3
    s.g.touch(None, event(DOWN, 100, 50))
    assert not fw.var('coverflow__tc', Touch).down


def test_a_touch_catches_a_moving_shelf_and_settles_it(fw):
    s = Shelf(fw, scoped=0, offset=70)
    struct.pack_into('<Q', s.raw, 0xc8, C.addressof(s.anim))
    s.g.touch(None, event(DOWN, 100, 50))
    tc = fw.var('coverflow__tc', Touch)
    assert tc.caught and fw.calls('widget_animator_pause')
    s.g.touch(None, event(UP, 100, 50, t=5))
    assert s.goals == [110]


def test_an_aborted_drag_settles_without_a_throw(fw):
    s = Shelf(fw, scoped=0)
    s.g.touch(None, event(DOWN, 100, 50, t=1))
    for k in range(1, 5):
        s.g.touch(None, event(MOVE, 100 + 10 * k, 50, t=10 * k))
    s.g.touch(None, event(ABORT, 140, 50, t=41))
    assert s.goals == [s.g.round_stride(s.get(0x94), 110)] and s.ms == 280


def test_the_lost_release_ends_at_the_next_key(fw):
    s = Shelf(fw, scoped=0, offset=70)
    s.g.touch(None, event(DOWN, 100, 50))
    s.g.lift(1, 0)
    assert not fw.var('coverflow__tc', Touch).down


# Albums apart

def test_album_cmp_the_name_case_aside(fw):
    g = api(fw)
    assert g.album_cmp(Rec('Abbey Road', '/a/x').p, Rec('ABBEY ROAD', '/a/y').p) == 0
    assert g.album_cmp(Rec('Abbey', '/a/x').p, Rec('Help', '/a/x').p) < 0


def test_album_cmp_tagged_names_come_first(fw):
    g = api(fw)
    assert g.album_cmp(Rec('Abbey', '/a/x').p, Rec('', '/a/x').p) < 0
    assert g.album_cmp(Rec(None, '/a/x').p, Rec('Abbey', '/a/x').p) > 0


def test_album_cmp_a_compilation_stays_one_album_across_folders(fw):
    g = api(fw)
    a, b = Rec('Hits', '/m/1/a.mp3', album_artist='Various'), Rec('Hits', '/m/2/b.mp3', album_artist='various')
    other = Rec('Hits', '/m/1/a.mp3', album_artist='Other')
    assert g.album_cmp(a.p, b.p) == 0 and g.album_cmp(a.p, other.p) != 0


def test_album_cmp_an_album_artist_on_one_side_tells_them_apart(fw):
    g = api(fw)
    a, b = Rec('Hits', '/m/a.mp3', album_artist='X'), Rec('Hits', '/m/a.mp3')
    assert g.album_cmp(a.p, b.p) < 0 and g.album_cmp(b.p, a.p) > 0


def test_album_cmp_otherwise_the_folder_disc_folders_as_one(fw):
    g = api(fw)
    assert g.album_cmp(Rec('A', '/m/A/CD1/1.flac').p, Rec('A', '/m/A/CD2/1.flac').p) == 0
    assert g.album_cmp(Rec('A', '/m/A/Disc 1/1.flac').p, Rec('A', '/m/A/disk_02/1.flac').p) == 0
    assert g.album_cmp(Rec('A', '/m/A/1.flac').p, Rec('A', '/m/B/1.flac').p) != 0
    assert g.album_cmp(Rec('A', '/m/a/1.flac').p, Rec('A', '/m/A/1.flac').p) != 0  # folders keep their case


def test_folder_cmp_keeps_disc_folders_apart(fw):
    g = api(fw)
    assert g.folder_cmp(Rec('A', '/m/A/CD1/1.flac').p, Rec('A', '/m/A/CD2/1.flac').p) != 0
    assert g.folder_cmp(Rec('A', '/m/A/1.flac').p, Rec('B', '/m/A/2.flac').p) == 0


def test_a_path_with_no_folder_or_none_at_all_compares(fw):
    g = api(fw)
    assert g.album_cmp(Rec('A').p, Rec('A', 'x.mp3').p) == 0
    assert g.album_cmp(Rec('A').p, Rec('A', '/m/x.mp3').p) != 0


@pytest.mark.parametrize('path, disc, want', (
    ('/m/A/1.flac', 0, '/m/A'), ('/m/A/CD1/1.flac', 1, '/m/A'), ('/m/A/CD1/1.flac', 0, '/m/A/CD1'), ('/m/A/cd12/1.flac', 1, '/m/A'),
    ('/m/A/CD 2/1.flac', 1, '/m/A'), ('/m/A/CD-2/1.flac', 1, '/m/A'), ('/m/A/Disc 2/1.flac', 1, '/m/A'), ('/m/A/DISK_03/1.flac', 1, '/m/A'),
    ('/m/A/disc3/1.flac', 1, '/m/A'), ('/m/A/Track1/1.flac', 1, '/m/A/Track1'), ('/m/ABCD1/1.flac', 1, '/m/ABCD1'),
    ('/m/2001/1.flac', 1, '/m/2001'), ('/CD1/1.flac', 1, ''), ('x.flac', 1, ''), ('/x.flac', 1, ''), ('CD1/x.flac', 1, 'CD1'), ('', 1, ''),
    ('/m/Disc/1.flac', 1, '/m/Disc'), ('/m/dis1/1.flac', 1, '/m/dis1')))
def test_album_dir(fw, path, disc, want):
    assert api(fw).album_dir(path.encode(), disc) == len(want)


def test_album_dir_hostile_sweep(fw):
    rng = random.Random(4)
    album_dir = fw.fn('album_dir', C.c_uint, C.c_void_p, C.c_int)
    for _ in range(2000):
        s = bytes(rng.choices(b'/CDcdDISKik 12_-a.', k=rng.randrange(0, 24)))
        p = block(fw, s + b'\0', len(s + b'\0'))
        assert album_dir(p, 1) <= album_dir(p, 0) <= len(s), s


def records(rng):
    names = (None, '', 'Abbey', 'ABBEY', 'Help', 'help!', 'Zoo')
    artists = (None, '', 'X', 'x', 'Y')
    dirs = ('/m/A/', '/m/a/', '/m/A/CD1/', '/m/A/CD2/', '/m/B/', 'top', '')
    return [Rec(rng.choice(names), rng.choice(dirs) + 't.mp3', album_artist=rng.choice(artists), id=k + 1) for k in range(40)]


def sign(x):
    return (x > 0) - (x < 0)


def test_album_cmp_is_an_order_qsort_can_trust(fw):
    g, rng = api(fw), random.Random(5)
    v = records(rng)
    table = [[sign(g.album_cmp(a.p, b.p)) for b in v] for a in v]
    n = len(v)
    for i in range(n):
        assert table[i][i] == 0
        for j in range(n):
            assert table[i][j] == -table[j][i]
            for k in range(n):
                if table[i][j] <= 0 and table[j][k] <= 0:
                    assert table[i][k] <= 0, (i, j, k)


def test_album_id_is_the_same_exactly_when_album_cmp_says_so(fw):
    g, rng = api(fw), random.Random(6)
    v = records(rng)
    for a in v:
        for b in v:
            assert (g.album_id(a.p) == g.album_id(b.p)) == (g.album_cmp(a.p, b.p) == 0)


def test_album_id_the_unknown_card_is_one_album_and_never_0(fw):
    g = api(fw)
    assert g.album_id(Rec('x', '/a/1', id=-1).p) == g.album_id(Rec('y', '/b/2', id=-1).p) != 0


def test_fnv_separates_its_fields(fw):
    g = api(fw)
    assert g.fnv(g.fnv(FNV, b'ab'), b'c') != g.fnv(g.fnv(FNV, b'a'), b'bc')
    assert g.fnv(FNV, None) == FNV * 16777619 % 2**32


def test_fnv_is_fnv1a_and_its_separator_for_every_byte(fw):
    g, rng = api(fw), random.Random(7)
    for b in range(1, 256):
        assert g.fnv(FNV, bytes([b])) == fnv1a(bytes([b])) * 16777619 % 2**32
    for _ in range(500):
        h, data = rng.getrandbits(32), bytes(rng.randrange(1, 256) for _ in range(rng.randrange(64)))
        assert g.fnv(h, data) == fnv1a(data, h) * 16777619 % 2**32


def test_album_ident_is_fnv1a_of_the_ascii_lowered_names_for_every_byte(fw):
    # saved album ratings are keyed on it, so no byte, 0x80 to 0xff included, may hash differently
    g, rng = api(fw), random.Random(8)
    low = lambda s: bytes(b + 32 if 65 <= b <= 90 else b for b in s)
    pairs = [(bytes([b]), bytes([256 - b])) for b in range(1, 256)]
    name = lambda: bytes(rng.randrange(1, 256) for _ in range(rng.randrange(1, 32)))
    pairs += [(name(), name()) for _ in range(300)]
    for x, y in pairs:
        h = fnv1a(low(y), fnv1a(low(x)) * 16777619 % 2**32) * 16777619 % 2**32
        assert g.album_ident(x, y, b'/a/b.flac') == h | (h == 0), (x, y)


def rows(*recs, order=None):
    v = (Row * max(1, len(recs)))()
    for i, rec in enumerate(recs):
        v[i].a, v[i].j = rec.p, i if order is None else order[i]
    return v


def test_name_cmp_case_aside_and_no_name_is_empty(fw):
    g = api(fw)
    assert g.name_cmp(Rec('abc').p, Rec('ABC').p) == 0
    assert g.name_cmp(Rec('abc').p, Rec('abd').p) < 0
    assert g.name_cmp(Rec(None).p, Rec('').p) == 0


def test_a_tie_goes_by_the_list_s_order(fw):
    g = api(fw)
    a, b = Row(None, 3), Row(None, 7)
    assert g.tie(0, r(a), r(b)) < 0 and g.tie(0, r(b), r(a)) > 0 and g.tie(0, r(a), r(a)) == 0
    assert g.tie(5, r(a), r(b)) == 5 and g.tie(-5, r(b), r(a)) == -5


def test_by_name_and_by_album_sort_with_ties_in_order(fw):
    g = api(fw)
    recs = [Rec('b', '/1/x'), Rec('A', '/2/x'), Rec('a', '/1/x'), Rec('B', '/1/x')]
    for cmp, want in ((fw.lib.coverflow_albums__name_cmp, [1, 2, 0, 3]), (fw.lib.album_cmp, [2, 1, 0, 3])):
        v = rows(*recs)
        set_row_key(fw, cmp)
        libc.qsort(v, 4, C.sizeof(Row), C.cast(fw.lib.coverflow_albums__by_key, C.c_void_p))
        assert [row.j for row in v] == want


CMP = C.CFUNCTYPE(C.c_int, C.c_void_p, C.c_void_p)


def test_an_ordered_album_index_needs_only_adjacent_comparisons(fw):
    sort = fw.fn('coverflow_albums__sort_rows', None, C.c_void_p, C.c_uint, CMP)
    v = (Row * 128)(*(Row(i + 1, i) for i in range(128)))
    pairs = []
    cmp = CMP(lambda a, b: pairs.append((a, b)) or a - b)
    sort(v, len(v), cmp)
    assert pairs == [(i, i + 1) for i in range(1, len(v))]
    v[-1].a = 1  # the last pair is out of order, the two equal keys keep their order
    sort(v, len(v), cmp)
    assert [row.j for row in v] == [0, 127, *range(1, 127)]


@pytest.mark.parametrize('values', ([], [5], [1, 3, 5], [1, 1, 1], [1, 2, 2, 2, 3], list(range(100))))
def test_lower_is_the_first_not_before(fw, values):
    g = api(fw)
    v = (Row * max(1, len(values)))()
    for i, x in enumerate(values):
        v[i].a = x + 1000
    cmp = CMP(lambda a, b: a - b)
    for probe in range(-1, 102):
        want = next((i for i, x in enumerate(values) if x >= probe), len(values))
        assert g.lower(v, len(values), probe + 1000, cmp) == want, probe


def set_row_key(fw, cmp):
    """album_rows' comparator: coverflow_albums.c's row_key, which by_key sorts the rows by."""
    fw.var('coverflow_albums__row_key', C.c_void_p).value = C.cast(cmp, C.c_void_p).value


def sorted_rows(fw, recs):
    v = rows(*recs)
    set_row_key(fw, fw.lib.album_cmp)
    libc.qsort(v, len(recs), C.sizeof(Row), C.cast(fw.lib.coverflow_albums__by_key, C.c_void_p))
    return v


def test_album_in_finds_a_row_s_album_or_says_none(fw):
    g = api(fw)
    recs = [Rec('Zoo', '/z/1'), Rec('Abbey', '/a/1'), Rec('Help', '/h/1')]
    v = sorted_rows(fw, recs)
    for j, rec in enumerate(recs):
        assert g.album_in(v, 3, rec.p) == j
    assert g.album_in(v, 3, Rec('abbey', '/a/2').p) == 1  # the same album by album_cmp
    assert g.album_in(v, 3, Rec('Abbey', '/b/1').p) == -1
    assert g.album_in(v, 3, Rec('Zzz', '/z/1').p) == -1
    assert g.album_in(v, 0, recs[0].p) == -1


def test_album_in_two_rows_of_one_album_gives_the_first(fw):
    g = api(fw)
    recs = [Rec('B', '/b/1'), Rec('A', '/a/1'), Rec('a', '/a/2')]
    assert g.album_in(sorted_rows(fw, recs), 3, recs[2].p) == 1


def test_album_index_reads_the_stock_rows(fw):
    g = api(fw)
    recs = [Rec('Zoo', '/z/1'), Rec('Abbey', '/a/1')]
    v = sorted_rows(fw, recs)
    fw.var('coverflow_albums__stock_rows', C.c_void_p).value = C.addressof(v)
    fw.var('coverflow_albums__stock_n', C.c_uint).value = 2
    assert g.album_index(recs[0].p) == 0 and g.album_index(recs[1].p) == 1 and g.album_index(Rec('No', '/z/1').p) == -1


@pytest.mark.parametrize('kind, aa, want', ((1, 'Various', b'Various'), (1, '', b'Song Artist'), (1, None, b'Song Artist'), (0, 'Various', b'Song Artist')))
def test_cover_artist_is_the_album_artist_only_when_artists_says_so(fw, kind, aa, want):
    fw.var('fw_ctx_artist_type', C.c_int).value = kind
    assert api(fw).cover_artist(Rec(artist='Song Artist', album_artist=aa).p) == want


# Letters and jumps

class Albums:
    def __init__(self, fw, names=None, artists=None, unknown=(), scoped=0, sort=SORT_ALBUM):
        self.recs = [Rec(artist=n) if artists else Rec(n, id=-1 if i in unknown else 0) for i, n in enumerate(names or artists)]
        fw.mock('fw_deque_at', lambda d, i, *_: self.recs[i].p)
        fw.mock('fw_deque_size', lambda *_: len(self.recs))
        c = cf(fw)
        c.albums, c.slide, c.screen, c.scoped, c.sort = 0x5000, 0x6000, COVERS, scoped, sort
        self.g = api(fw)

    def jump(self, start, step):
        letter = C.c_uint(0xdead)
        return self.g.coverflow_jump(0x6000, start, step, r(letter)), letter.value


@pytest.mark.parametrize('name, want', (
    ('Abbey', 'A'), ('abbey', 'A'), ('zoo', 'Z'), ('1984', '#'), ('', '#'), ('!!!', '#'), (' Spaced', 'S'), ('The Wall', 'W'), ('A Night', 'N'),
    (' \tThe Wall', 'W'), (' \r\n', '#'), (' ' * 94 + 'Z', 'Z'), (' ' * 95 + 'Z', '#'),
    ('An Awesome', 'A'), ('the', 'T'), ('Thee', 'T'), ('Étude', 'É'), ('étude', 'é'), ('日本', '日'), ('Ñ', 'Ñ'), ('😀 Smile', '😀'),
    ('¿Qué?', '#'), ('«Live»', '#'), ('１２', '#'), ('‘Tis', '#'), ('　Wide', '#')))
def test_initial_of_an_album(fw, name, want):
    a = Albums(fw, [name])
    assert a.g.initial(0) == ord(want)


def test_initial_the_unknown_row_is_hash(fw):
    assert Albums(fw, ['Abbey'], unknown=(0,)).g.initial(0) == ord('#')


def test_initial_goes_by_the_artist_in_artist_order(fw):
    a = Albums(fw, artists=['The Beatles'], sort=SORT_ARTIST)
    assert a.g.initial(0) == ord('B')


def test_by_album_artist_the_letters_are_the_album_artists(fw):
    """Artists set to Album Artist: the covers' order, so a turn's letter and its stops, go by it, whoever sings the first
    song of a compilation."""
    fw.var('fw_ctx_artist_type', C.c_int).value = 1
    names = [('Abba', 'Abba'), ('Various', 'Queen'), ('Various', 'Beck'), ('Zappa', 'Zappa')]
    covers = Albums(fw, artists=[n for n, _ in names], sort=SORT_ARTIST)
    covers.recs = [Rec(artist=sings, album_artist=owner) for owner, sings in names]
    assert [chr(covers.g.initial(i)) for i in range(4)] == ['A', 'V', 'V', 'Z']
    assert covers.jump(0, 1) == (1, ord('V')) and covers.jump(1, 1) == (2, ord('Z'))  # past both of Various's


@pytest.mark.parametrize('song, shown', [
    (dict(album='Comp', artist='Beck', path='/m/C/2.flac'), 1),  # the page's own album, another of its singers
    (dict(album='Comp', artist='Queen', path='/m/D/1.flac'), 0),  # its namesake in another folder
    (dict(album='Other', artist='Queen', path='/m/C/3.flac'), 0)])
def test_go_to_album_has_nowhere_to_go_only_from_the_page_of_that_album(fw, song, shown):
    ALBUM_TRACKS = 3
    page = Rec(album='Comp', artist='Queen', path='/m/C/1.flac')
    track = Rec(**song)
    q = Deques(fw)
    c = cf(fw)
    c.page, c.scoped, c.albums = 0x77, ALBUM_TRACKS, q.new([page.p])
    assert fw.fn('coverflow_shows_album', C.c_int, C.c_void_p)(track.p) == shown


@pytest.mark.parametrize('raw', (b'\xc3', b'\xc3A', b'\xe2\x82', b'\xe2\x82A', b'\xf0\x9f\x98', b'\xf0\x9f\x98A'))
def test_initial_a_cut_sequence_is_hash(fw, raw):
    assert Albums(fw, [raw]).g.initial(0) == ord('#')


def test_initial_any_bytes_stay_in_bounds(fw):
    rng = random.Random(7)
    a = Albums(fw, ['x'])
    for _ in range(2000):
        a.recs = [Rec(rng.randbytes(rng.randrange(0, 12)).replace(b'\0', b'A'))]
        assert 0 <= a.g.initial(0) <= 0x1fffff


def test_the_misc_table_is_sorted_and_is_numbers_punctuation_and_separators():
    source = (ROOT/'patch/coverflow_albums.c').read_text()
    body = source[source.index('initial_misc[] = {'):source.index('/* Initial of the active')]
    table = [(int(a, 16), int(b, 16)) for a, b in re.findall(r'MISC\((0x[0-9a-f]+), (0x[0-9a-f]+)\)', body)]
    assert len(table) == body.count('MISC(') and all(a <= b < a + 256 for a, b in table)  # the span in a byte
    assert all(x[1] < y[0] for x, y in zip(table, table[1:]))
    listed = {c for a, b in table for c in range(a, b + 1)}
    for c in listed:
        assert unicodedata.category(chr(c))[0] in 'NPZCS', hex(c)  # Cn: newer than this python's Unicode
    if tuple(map(int, unicodedata.unidata_version.split('.'))) <= (16, 0, 0):  # the table's version
        missing = [c for c in range(0xa0, 0x20000) if unicodedata.category(chr(c))[0] in 'NPZ' and c not in listed]
        assert not missing, [hex(c) for c in missing[:20]]


FIVE = ['Abba', 'Air', 'Beck', 'Blur', 'Cream']


@pytest.mark.parametrize('start, want', ((0, (2, ord('B'))), (1, (1, ord('B'))), (2, (2, ord('C'))), (3, (1, ord('C'))), (4, (1, 0))))
def test_jump_forward_lands_on_the_next_letter(fw, start, want):
    assert Albums(fw, FIVE).jump(start, 1) == want


@pytest.mark.parametrize('start, want', ((4, (2, ord('B'))), (3, (3, ord('A'))), (2, (2, ord('A')))))
def test_jump_back_lands_on_the_group_s_start(fw, start, want):
    assert Albums(fw, FIVE).jump(start, -1) == want


@pytest.mark.parametrize('start', (0, 1))
def test_jump_back_from_the_first_letter_wraps_to_the_last_album(fw, start):
    assert Albums(fw, FIVE).jump(start, -1) == (start + 1, 0)


def test_jump_one_album_only(fw):
    assert Albums(fw, ['Abba']).jump(0, 1) == (1, 0)
    assert Albums(fw, ['Abba']).jump(0, -1) == (1, 0)


def test_jump_the_utility_cards_and_other_orders_step_one_by_one(fw):
    a = Albums(fw, FIVE)
    assert a.jump(-1, 1) == (1, 0) and a.jump(5, 1) == (1, 0)
    c = cf(fw)
    c.sort = SORT_ARTIST + 1
    assert a.jump(0, 1) == (1, 0)
    c.sort, c.scoped = SORT_ALBUM, 1
    assert a.jump(0, 1) == (1, 0)
    c.scoped, c.screen = 0, TRACKS
    assert a.jump(0, 1) == (1, 0)
    c.screen = COVERS
    letter = C.c_uint(0xdead)
    assert a.g.coverflow_jump(0x6001, 0, 1, r(letter)) == 1 and letter.value == 0


# The files


class Card(BaseCard):
    """'a' opens create a missing file and keep what it holds; fputs writes like fwrite."""
    def __init__(self, fw, files=None):
        super().__init__(fw, files)
        fw.mock('fw_fputs', lambda s, f, *_: self.fwrite(s, 1, len(C.string_at(s)), f) and 0)

    def fopen(self, path, mode, *_):
        if C.string_at(mode)[:1] == b'a':
            self.files.setdefault(self.name(path), b'')
        return super().fopen(path, mode, *_)


def test_file_size(fw):
    g = api(fw)
    Card(fw, {'/a': b'12345', '/e': b''})
    assert g.file_size(b'/a') == 5 and g.file_size(b'/e') == 0 and g.file_size(b'/none') == -1


def test_blob_io_a_write_goes_through_its_temporary(fw):
    g = api(fw)
    card = Card(fw)
    buf = (C.c_ubyte * 4)(1, 2, 3, 4)
    assert g.blob_io(b'/a', b'/a.tmp', buf, 4, 1) == 1
    assert card.files == {'/a': bytes(buf)}
    out = (C.c_ubyte * 4)()
    assert g.blob_io(b'/a', b'/a.tmp', out, 4, 0) == 1 and bytes(out) == bytes(buf)


def test_blob_io_a_short_read_zeroes_the_buffer(fw):
    g = api(fw)
    Card(fw, {'/a': b'123'})
    out = (C.c_ubyte * 4)(9, 9, 9, 9)
    assert g.blob_io(b'/a', b'/a.tmp', out, 4, 0) == 0 and bytes(out) == bytes(4)


def test_blob_io_no_file_leaves_the_buffer(fw):
    g = api(fw)
    Card(fw)
    out = (C.c_ubyte * 4)(9, 9, 9, 9)
    assert g.blob_io(b'/a', b'/a.tmp', out, 4, 0) == 0 and bytes(out) == b'\x09' * 4


def test_blob_io_a_failed_sync_or_rename_is_a_failed_write(fw):
    g = api(fw)
    card = Card(fw, {'/a': b'old!'})
    buf = (C.c_ubyte * 4)(1, 2, 3, 4)
    card.fail_sync = True
    assert g.blob_io(b'/a', b'/a.tmp', buf, 4, 1) == 0 and card.files == {'/a': b'old!'}  # its part gone with it
    card.fail_sync, card.fail_rename = False, True
    assert g.blob_io(b'/a', b'/a.tmp', buf, 4, 1) == 0 and card.files == {'/a': b'old!'}


@pytest.mark.parametrize('step', ['fw_fflush', 'fw_fclose'])
def test_blob_io_a_failed_flush_or_close_is_a_failed_write_too(fw, step):
    """The last bytes can fail to reach the flash at the flush or at the close: neither may go on to the rename,
    which would put a short file over the last whole one."""
    g = api(fw)
    card = Card(fw, {'/a': b'old!'})
    fw.mock(step, lambda *_: -1)
    buf = (C.c_ubyte * 4)(1, 2, 3, 4)
    assert g.blob_io(b'/a', b'/a.tmp', buf, 4, 1) == 0 and card.files == {'/a': b'old!'}


def test_blob_io_a_save_that_ran_out_of_room_gives_it_back_to_the_next(fw):
    """A flash with 10 bytes free beside the old files: a 40-byte save fails with 10 of its bytes written. They go, so
    the 8-byte save after it fits, and both old files were whole all along."""
    g = api(fw)
    card = Card(fw, {'/queue': b'q' * 20, '/ratings': b'r' * 8})
    size = 28 + 10

    def fwrite(p, n, count, f, *_):
        free = size - sum(map(len, card.files.values()))
        card.fwrite(p, 1, min(n * count, free), f)
        return count if n * count <= free else 0
    fw.mock('fw_fwrite', fwrite)
    big, small = (C.c_ubyte * 40)(*[1] * 40), (C.c_ubyte * 8)(*[2] * 8)
    assert g.blob_io(b'/queue', b'/queue.tmp', big, 40, 1) == 0
    assert card.files == {'/queue': b'q' * 20, '/ratings': b'r' * 8}
    assert g.blob_io(b'/ratings', b'/ratings.tmp', small, 8, 1) == 1
    assert card.files == {'/queue': b'q' * 20, '/ratings': bytes(small)}


def test_blob_io_an_empty_write_s_temporary_stays_for_copy_buf(fw):
    g = api(fw)
    card = Card(fw, {'/a': b'old!'})
    assert g.blob_io(b'/a', b'/a.tmp', b'', 0, 1) == 0 and card.files == {'/a': b'old!', '/a.tmp': b''}


FF_WAIT_MS = 10000


def statuses(fw, status):
    fw.mock('fw_fork', lambda *_: 1234)

    def wait(pid, out, *_):
        C.c_int.from_address(out).value = status
        return pid
    fw.mock('fw_waitpid', wait)


@pytest.mark.parametrize('status, exited', ((0, 1), (1 << 8, 1), (127 << 8, 0), (9, 0), (0x80 | 9, 0)))
def test_ff_run_a_run_that_reached_ffmpeg_s_own_exit(fw, status, exited):
    g = api(fw)
    Card(fw, {'/d.ff': b'jpg'})
    statuses(fw, status)
    got = C.c_int(-1)
    ok = g.ff_run(b'/s', b'/d', 160, 160, r(got), budget())
    assert got.value == exited and ok == (status == 0)
    assert fw.var('ff_kills', C.c_uint).value == (0 if exited else 1)


def test_ff_run_success_renames_the_picture_into_place(fw):
    g = api(fw)
    card = Card(fw, {'/d.ff': b'jpg'})
    statuses(fw, 0)
    assert g.ff_run(b'/s', b'/d', 160, 160, r(C.c_int()), budget()) == 1 and card.files == {'/d': b'jpg'}


def test_ff_run_a_picture_the_card_refuses_to_rename_counts_as_killed(fw):
    """The picture decoded, so the failure is the card's, and nothing is marked as having no art for it."""
    g = api(fw)
    card = Card(fw, {'/d.ff': b'jpg'})
    card.fail_rename = True
    statuses(fw, 0)
    got = C.c_int(-1)
    assert g.ff_run(b'/s', b'/d', 160, 160, r(got), budget()) == 0 and got.value == 0
    assert fw.var('ff_kills', C.c_uint).value == 1 and not card.files


def test_ff_run_an_empty_or_failed_output_leaves_the_destination_alone(fw):
    g = api(fw)
    card = Card(fw, {'/d.ff': b'', '/d': b'old'})
    statuses(fw, 0)
    assert g.ff_run(b'/s', b'/d', 160, 160, r(C.c_int()), budget()) == 0 and card.files == {'/d': b'old'}
    card.files['/d.ff'] = b'partial'
    statuses(fw, 9)
    assert g.ff_run(b'/s', b'/d', 160, 160, r(C.c_int()), budget()) == 0 and card.files == {'/d': b'old'}


def test_ff_run_a_refused_fork_counts_as_killed(fw):
    g = api(fw)
    Card(fw)
    fw.mock('fw_fork', lambda *_: -1)
    got = C.c_int(-1)
    assert g.ff_run(b'/s', b'/d', 160, 160, r(got), budget()) == 0 and got.value == 0
    assert fw.var('ff_kills', C.c_uint).value == 1


def test_ff_run_a_signal_mid_wait_waits_again(fw):
    g = api(fw)
    Card(fw, {'/d.ff': b'jpg'})
    fw.mock('fw_fork', lambda *_: 1234)
    errno = C.c_int(4)
    fw.mock('fw___errno_location', lambda *_: C.addressof(errno))
    tries = []

    def wait(pid, out, *_):
        tries.append(pid)
        if len(tries) == 1:
            return -1
        C.c_int.from_address(out).value = 0
        return pid
    fw.mock('fw_waitpid', wait)
    assert g.ff_run(b'/s', b'/d', 160, 160, r(C.c_int()), budget()) == 1 and len(tries) == 2



def budget(ms=FF_WAIT_MS):
    """A request's ffmpeg time, as ff_run takes it."""
    return r(C.c_uint(ms))


class Hung:
    """ffmpeg's child on a damaged file, ending by itself at exits_at ms (None: never), on a clock sleep_ms moves:
    a look (WNOHANG) answers 0 until then; chapter_kill's SIGKILL ends it (status 9), unless stuck (in the card's
    I/O: it never ends). A blocking wait is answered 0 and counted, so a wait without a limit fails the test."""
    def __init__(self, fw, exits_at=None, status=0, stuck=False):
        self.now, self.exits_at, self.status, self.stuck = 0, exits_at, status, stuck
        self.killed, self.blocked, self.forks = [], 0, 0
        fw.mock('fw_fork', self.fork)
        fw.mock('time_now_ms', lambda *_: self.now)
        fw.mock('sleep_ms', lambda ms, *_: setattr(self, 'now', self.now + ms))
        fw.mock('chapter_kill', self.kill)
        fw.mock('fw_waitpid', self.wait)

    def fork(self, *_):
        self.dead, self.forks = 0, self.forks + 1
        return 1234

    def kill(self, pid, sig, *_):
        self.killed.append((pid, sig))
        self.dead = not self.stuck

    def wait(self, pid, out, options, *_):
        ended = self.exits_at is not None and self.now >= self.exits_at
        if not (self.dead or ended):
            self.blocked += options != 1
            return 0
        C.c_int.from_address(out).value = 9 if self.dead else self.status
        return pid


def test_ff_run_a_hung_ffmpeg_is_killed_at_the_limit_and_fails(fw):
    g = api(fw)
    card = Card(fw, {'/d.ff': b'part'})
    hung = Hung(fw)
    got, left = C.c_int(-1), C.c_uint(FF_WAIT_MS)
    assert g.ff_run(b'/s', b'/d', 160, 160, r(got), r(left)) == 0 and hung.killed == [(1234, 9)] and not hung.blocked
    assert FF_WAIT_MS <= hung.now <= FF_WAIT_MS + 20 and got.value == 0 and card.files == {} and left.value == 0
    assert fw.var('ff_kills', C.c_uint).value == 1  # as the kernel's kill: no "no art" marker follows


def test_ff_run_a_killed_child_that_never_dies_is_given_up_after_a_second(fw):
    """A child in the card's I/O (a failing card) outlives SIGKILL: after FF_GRACE_MS of looks it is left unreaped
    and the run counts as killed, rather than a blocking reap holding the caller."""
    g = api(fw)
    Card(fw)
    hung = Hung(fw, stuck=True)
    got = C.c_int(-1)
    assert g.ff_run(b'/s', b'/d', 160, 160, r(got), budget()) == 0 and hung.killed == [(1234, 9)]
    assert not hung.blocked and hung.now <= FF_WAIT_MS + 1000 + 20 and got.value == 0
    assert fw.var('ff_kills', C.c_uint).value == 1


@pytest.mark.parametrize('ms', [0, 19])  # under a poll's 20 ms: a start would only be killed at its first look
def test_ff_run_with_its_request_s_time_spent_starts_no_ffmpeg(fw, ms):
    g = api(fw)
    Card(fw)
    hung = Hung(fw)
    got = C.c_int(-1)
    assert g.ff_run(b'/s', b'/d', 160, 160, r(got), budget(ms)) == 0 and hung.forks == 0 and got.value == 0
    assert fw.var('ff_kills', C.c_uint).value == 1  # a kill's failure: no marker


@pytest.mark.parametrize('clock', ['back', 'stuck'])
def test_ff_run_a_clock_stepped_back_or_stuck_mid_wait_still_kills_within_the_limit(fw, clock):
    """time_now_ms is stock's CLOCK_MONOTONIC; still, a clock set back 50 s mid-wait reads as past the limit (the
    difference is unsigned), and one that stops is caught by each look counting its 20 ms sleep. Without that
    count the stuck clock is let go only after ten times the sleeps, and the test fails."""
    g = api(fw)
    Card(fw)
    hung = Hung(fw)
    hung.now, sleeps = 50000, []

    def sleep(ms, *_):
        sleeps.append(ms)
        if clock == 'back':
            hung.now = 0 if len(sleeps) == 5 else hung.now + ms
        elif len(sleeps) > 10 * FF_WAIT_MS // 20:
            hung.now += FF_WAIT_MS  # the guard's stand-in, so a wait without the count ends rather than hangs
    fw.mock('sleep_ms', sleep)
    assert g.ff_run(b'/s', b'/d', 160, 160, r(C.c_int()), budget()) == 0 and hung.killed == [(1234, 9)]
    assert sum(sleeps) <= FF_WAIT_MS + 20


@pytest.mark.parametrize('at', [20, FF_WAIT_MS - 20])
def test_ff_run_an_ffmpeg_that_ends_within_the_limit_is_not_killed(fw, at):
    g = api(fw)
    card = Card(fw, {'/d.ff': b'jpg'})
    hung = Hung(fw, exits_at=at)
    left = C.c_uint(FF_WAIT_MS)
    assert g.ff_run(b'/s', b'/d', 160, 160, r(C.c_int()), r(left)) == 1 and not hung.killed and card.files == {'/d': b'jpg'}
    assert left.value == FF_WAIT_MS - at  # what it ran is taken from the request's time


def test_build_art_a_hung_ffmpeg_leaves_no_marker_so_the_next_open_retries(fw):
    g = api(fw)
    card = Card(fw, {'/m/a.mp3': b''})
    builder(fw, card, ff=0)
    hung = Hung(fw)
    g.build_art(r(job(b'/m/a.mp3')))
    assert hung.killed and art(0xabc) not in card.files


BESIDE = tuple(f'{name}.{ext}' for name in ('cover', 'folder', 'front', 'albumart', 'album', 'artwork')
               for ext in ('jpg', 'jpeg', 'png', 'webp'))


def test_build_art_an_album_whose_every_file_hangs_costs_one_budget(fw):
    """All folder images and the track share one FF_WAIT_MS. One run starts and is killed, and the later
    names start none (each is still looked at)."""
    g = api(fw)
    card = Card(fw, {'/m/a.mp3': b'', **{'/m/' + n: b'x' for n in BESIDE}})
    builder(fw, card)  # stock decodes none of them
    hung = Hung(fw)
    g.build_art(r(job(b'/m/a.mp3')))
    assert hung.forks == 1 and hung.killed == [(1234, 9)] and hung.now <= FF_WAIT_MS + 20
    assert art(0xabc) not in card.files  # a kill: retried at the next open


def test_build_art_a_folder_image_stock_reads_still_counts_after_the_budget_is_spent(fw):
    """cover.jpg hangs ffmpeg and spends the album's time; folder.jpg, which stock decodes in demo with no ffmpeg,
    is still read and is the album's art."""
    g = api(fw)
    card = Card(fw, {'/m/a.mp3': b'', '/m/cover.jpg': b'x', '/m/folder.jpg': b'x'})
    builder(fw, card)

    def stock(src, dst, *_):
        if C.string_at(src) != b'/m/folder.jpg':
            return 0
        card.files[C.string_at(dst).decode()] = b'art'
        return 1
    fw.mock('toolsThumbSpecCover', stock)
    hung = Hung(fw)
    g.build_art(r(job(b'/m/a.mp3')))
    assert hung.forks == 1 and hung.killed and card.files[art(0xabc)] == b'art'


PL_AT = '/mnt/mmc/.coverflow/pl_3_00000001'


def pl_runs(fw, card, plan, cancel_at=None):
    """Each ffmpeg a playlist job starts takes 1000 ms of a clock sleep_ms moves; plan[i] is the i-th run's end:
    'none' (exit 1, no picture), 'cover' (album k's picture), 'tile' (the 2x2). cancel_at: the run during which the
    page closes (pl.cancel)."""
    st = dict(now=0, at=0, run=-1, k=0)
    pl = fw.var('playlist_art__pl', test_playlist_art.Pl)
    pl.cancel = 0

    def fork(*_):
        st['run'] += 1
        st['at'] = st['now']
        if st['run'] == cancel_at:
            pl.cancel = 1
        return 1234

    def wait(pid, out, *_):
        if st['now'] - st['at'] < 1000:
            return 0
        what = plan[st['run']]
        if what == 'cover':
            card.files[f"{PL_AT}_{st['k']}.tmp.jpg.ff"] = b'jpg'
            st['k'] += 1
        elif what == 'tile':
            card.files[PL_AT + '.tmp.jpg.ff'] = b'2x2'
        C.c_int.from_address(out).value = 1 << 8 if what == 'none' else 0
        return pid
    fw.mock('fw_fork', fork)
    fw.mock('fw_waitpid', wait)
    fw.mock('time_now_ms', lambda *_: st['now'])
    fw.mock('sleep_ms', lambda ms, *_: st.__setitem__('now', st['now'] + ms))
    fw.mock('chapter_kill', lambda *_: pytest.fail('a healthy run killed'))
    fw.mock('toolsGetAlbumCover', lambda *_: 0)
    fw.mock('toolsThumbSpecCover', lambda src, dst, *_: card.files.__setitem__(C.string_at(dst).decode(), b's') or 1)
    return st, pl


def pl_albums(fw, card, n):
    tracks = [(str(100 + i), f'/m/{i}/a.flac', f'Album {i}', 'Artist', '') for i in range(n)]
    card.files.update({t[1]: b'' for t in tracks})
    return test_playlist_art.songs(fw, tracks)


def test_a_playlist_of_artless_albums_then_four_with_art_still_gets_its_2x2(fw):
    """Twelve albums without art (a quick failing ffmpeg each, here 1 s) before four with art: each album try has
    its own FF_WAIT_MS, as a Cover Flow album has, and the 2x2 its own, so none is starved by the others."""
    card = Card(fw, {'/mnt/mmc/.coverflow': b''})
    s = pl_albums(fw, card, 16)
    st, _ = pl_runs(fw, card, ['none'] * 12 + ['cover'] * 4 + ['tile'])
    four = fw.fn('playlist_art__four', C.c_int, C.c_void_p, C.c_char_p, C.c_uint)
    assert four(C.byref(s), PL_AT.encode(), fw.var('ff_kills', C.c_uint).value) == 1
    assert st['run'] == 16 and card.files[PL_AT + '.jpg'] == b'2x2' and PL_AT + '_s.jpg' in card.files


def test_a_playlist_s_small_copy_is_synced_before_the_2x2_is_named(fw):
    card = Card(fw, {'/mnt/mmc/.coverflow': b''})
    s = pl_albums(fw, card, 16)
    pl_runs(fw, card, ['cover'] * 4 + ['tile'])
    fw.mock('fw_fileno', lambda f, *_: f)
    synced = []
    fw.mock('fw_fsync', lambda f, *_: synced.append((card.open[f][0], PL_AT + '.jpg' in card.files)) or 0)
    four = fw.fn('playlist_art__four', C.c_int, C.c_void_p, C.c_char_p, C.c_uint)
    assert four(C.byref(s), PL_AT.encode(), fw.var('ff_kills', C.c_uint).value) == 1
    assert [e for e in synced if e[0].startswith(PL_AT)] == [(PL_AT + '_s.jpg', False), (PL_AT + '.jpg', True)]


def test_a_playlist_job_cancelled_mid_way_stops_before_the_2x2(fw):
    card = Card(fw, {'/mnt/mmc/.coverflow': b''})
    s = pl_albums(fw, card, 6)
    st, pl = pl_runs(fw, card, ['cover'] * 6 + ['tile'], cancel_at=1)
    four = fw.fn('playlist_art__four', C.c_int, C.c_void_p, C.c_char_p, C.c_uint)
    assert four(C.byref(s), PL_AT.encode(), fw.var('ff_kills', C.c_uint).value) == 0
    assert st['run'] == 1 and pl.cancel == 1  # no further album, no 2x2
    assert not any(p.startswith(PL_AT) for p in card.files)  # nothing named, no marker


def refuse(fw, card, path):
    """A card with room that refuses path as a file's new name."""
    fw.mock('fw_statfs', room)
    fw.mock('fw_rename', lambda old, new, *_: -1 if card.name(new) == path else card.rename(old, new))


@pytest.mark.parametrize('refused', ['.tmp.jpg', '_s.jpg', '.jpg'])
def test_a_2x2_the_card_refuses_a_name_is_built_at_the_next_ask(fw, refused):
    card = Card(fw, {'/mnt/mmc/.coverflow': b''})
    s = pl_albums(fw, card, 4)
    four = fw.fn('playlist_art__four', C.c_int, C.c_void_p, C.c_char_p, C.c_uint)
    pl_runs(fw, card, ['cover'] * 4 + ['tile'])
    refuse(fw, card, PL_AT + refused)
    assert four(C.byref(s), PL_AT.encode(), fw.var('ff_kills', C.c_uint).value) == 0
    assert not any(p.startswith(PL_AT) for p in card.files)  # no marker, nor a part of it
    pl_runs(fw, card, ['cover'] * 4 + ['tile'])
    fw.mock('fw_rename', card.rename)
    assert four(C.byref(s), PL_AT.encode(), fw.var('ff_kills', C.c_uint).value) == 1
    assert card.files[PL_AT + '.jpg'] == b'2x2'


@pytest.mark.parametrize('refused', ['.tmp.jpg', '_s.jpg', '.jpg'])
def test_a_playlist_s_own_picture_the_card_refuses_a_name_is_built_at_the_next_ask(fw, refused):
    card = Card(fw, {'/mnt/mmc/.coverflow': b''})
    src, at = test_playlist_art.own_picture(fw, card)
    builder(fw, card, thumb=True, ff=0)
    fw.mock('fw_fork', lambda *_: card.files.update({at + '.tmp.jpg.ff': b'jpg'}) or 1234)
    build = fw.fn('playlist_art__pl_build', C.c_int, C.c_void_p, C.c_void_p, C.c_int)
    j, b = test_playlist_art.Job(b'3', 3), test_playlist_art.Batch(n=1)
    refuse(fw, card, at + refused)
    assert build(r(j), r(b), 1) == 0 and set(card.files) == {'/mnt/mmc/.coverflow', src}
    fw.mock('fw_rename', card.rename)
    assert build(r(j), r(b), 1) == 1 and card.files[at + '.jpg'] == b'jpg' and card.files[at + '_s.jpg'] == b'art'


def test_build_art_a_cancelled_worker_writes_no_marker(fw):
    """Cover Flow closed mid-album: the album gets no verdict, even one its ffmpeg gave as the picture's fault."""
    g = api(fw)
    card = Card(fw, {'/m/a.mp3': b''})
    builder(fw, card, ff=1 << 8)
    c = cf(fw)
    c.cancel = 0
    fw.mock('fw_fork', lambda *_: setattr(c, 'cancel', 1) or 1234)
    g.build_art(r(job(b'/m/a.mp3')))
    assert c.cancel == 1 and art(0xabc) not in card.files


def test_player_cover_with_every_candidate_hanging_holds_its_lock_one_budget(fw):
    """Now Playing's art runs under stock's g_playcover_mutex, which Cover Flow's worker waits for: hanging cover
    files and the track are one FF_WAIT_MS in all."""
    g = api(fw)
    Card(fw, {'/m/a.flac': b'', **{'/m/' + n: b'x' for n in BESIDE}})
    fw.mock('toolsGetExternCover', lambda *_: 0)
    hung = Hung(fw)
    assert g.coverflow_player_cover(b'/m/a.flac', b'/d', 240, 240) == 0
    assert hung.forks == 1 and hung.killed == [(1234, 9)] and hung.now <= FF_WAIT_MS + 20


def test_grid_cover_a_hung_ffmpeg_is_not_a_miss(fw):
    g = api(fw)
    ogg_rig(fw)
    hung = Hung(fw)
    g.coverflow_grid_cover(b'/m/a.ogg', b'/d', 1, 1)
    g.coverflow_grid_cover(b'/m/a.ogg', b'/d', 1, 1)
    assert len(hung.killed) == 2  # each ask its own budget: tried again, as a slow card may manage it then


def art(key, suffix=''):
    return f'/mnt/mmc/.coverflow/{key:08x}.jpg{suffix}'


def job(track, key=0xabc, shared=0):
    return Job(track, key, shared)


def builder(fw, card, cover=False, thumb=False, ff=None):
    """The art calls: stock's cover read, stock's thumbnailer, and ffmpeg's exit status (None: a refused fork)."""
    fw.mock('fw_statfs', room)
    fw.mock('toolsGetAlbumCover', lambda t, dst, *_: (card.files.update({C.string_at(dst).decode(): b'art'}), 1)[1] if cover else 0)
    fw.mock('toolsThumbSpecCover', lambda src, dst, *_: (card.files.update({C.string_at(dst).decode(): b'art'}), 1)[1] if thumb else 0)
    if ff is None:
        fw.mock('fw_fork', lambda *_: -1)
    else:
        statuses(fw, ff)


def test_build_art_embedded_art_is_the_cache_file(fw):
    g = api(fw)
    card = Card(fw, {'/m/a.mp3': b''})
    builder(fw, card, cover=True)
    j = job(b'/m/a.mp3')
    g.build_art(r(j))
    assert card.files[art(0xabc)] == b'art' and art(0xabc, '.tmp') not in card.files


@pytest.mark.parametrize('size, whole', [(0, 0), (100, 0), (80 * 80 * 4, 1)])
def test_a_half_copy_cut_short_is_removed_and_a_whole_one_kept(fw, size, whole):
    """A power cut can leave a copy short: it reads as none, and goes, so the next idle pass makes it again."""
    disk = Files(fw, {art(0xabc, '.half'): b'\x01' * size})
    tex = C.create_string_buffer(ART * ART * 4)
    assert fw.fn('half_read', C.c_int, C.c_uint, C.c_void_p)(0xabc, tex) == whole
    assert (art(0xabc, '.half') in disk.files) == bool(whole)


@pytest.mark.parametrize('failure', ['open', 'write', 'close', 'rename'])
def test_a_half_copy_the_card_won_t_take_whole_leaves_neither_it_nor_its_temporary(fw, failure):
    """A card that refuses the file, fills up, fails at the close or won't rename keeps no .half.tmp and no .half:
    nothing short is left to read as the cover, and the next idle pass makes it again."""
    card = Card(fw)
    if failure == 'open':
        fw.mock('fw_fopen', lambda *_: 0)
    elif failure == 'write':
        fw.mock('fw_fwrite', lambda *_: 0)  # its one item not written
    card.fail_close, card.fail_rename = failure == 'close', failure == 'rename'
    tex = C.create_string_buffer(ART * ART * 4)
    fw.fn('coverflow_loader__half_make', None, C.c_uint, C.c_void_p)(0xabc, tex)
    assert card.files == {} and card.unlinked == [art(0xabc, '.half.tmp')]  # unlinked even where it was never made


def test_build_art_syncs_the_cover_once_it_has_its_name(fw):
    """An empty file is the no-art marker, so the cover's own name is synced once the rename has put it in place."""
    g = api(fw)
    card = Card(fw, {'/m/a.mp3': b''})
    builder(fw, card, cover=True)
    fw.mock('fw_fileno', lambda f, *_: f)
    synced = []
    fw.mock('fw_fsync', lambda f, *_: synced.append((card.open[f][0], art(0xabc) in card.files)) or 0)
    g.build_art(r(job(b'/m/a.mp3')))
    assert synced == [(art(0xabc), True)]


@pytest.mark.parametrize('name', BESIDE)
def test_build_art_the_image_beside_the_track_is_next(fw, name):
    g = api(fw)
    card = Card(fw, {'/m/a.mp3': b'', '/m/' + name: b'x'})
    builder(fw, card, thumb=True)
    j = job(b'/m/a.mp3')
    g.build_art(r(j))
    assert card.files[art(0xabc)] == b'art'


def test_build_art_existing_names_take_priority_over_the_new_ones(fw):
    g = api(fw)
    card = Card(fw, {'/m/a.mp3': b'', '/m/folder.webp': b'x', '/m/front.jpg': b'y', '/m/cover.jpeg': b'z'})
    builder(fw, card)

    def stock(src, dst, *_):
        card.files[C.string_at(dst).decode()] = card.files[C.string_at(src).decode()]
        return 1
    fw.mock('toolsThumbSpecCover', stock)
    g.build_art(r(job(b'/m/a.mp3')))
    assert card.files[art(0xabc)] == b'x'


def test_build_art_a_folder_too_long_for_its_cover_s_path_lends_no_file(fw):
    """Cut at the buffer, the cover's path is a prefix: whatever file that names is not the album's art."""
    g = api(fw)
    folder = '/m/' + 'x' * 1011  # with "/cover.jpg" one byte over the 1024-byte path
    card = Card(fw, {folder + '/a.mp3': b'', folder + '/cover.jp': b'x'})
    builder(fw, card, thumb=True, ff=0)
    g.build_art(r(job((folder + '/a.mp3').encode())))
    assert card.files[art(0xabc)] == b''  # nothing of its own: the marker


def test_build_art_a_shared_folder_s_cover_is_not_this_album_s(fw):
    g = api(fw)
    card = Card(fw, {'/m/a.mp3': b'', **{'/m/' + name: b'x' for name in BESIDE}})
    builder(fw, card, thumb=True, ff=0)
    j = job(b'/m/a.mp3', shared=1)
    g.build_art(r(j))
    assert card.files[art(0xabc)] == b''  # none of its own: the "no art" marker


def test_build_art_no_art_leaves_an_empty_marker(fw):
    g = api(fw)
    card = Card(fw, {'/m/a.mp3': b''})
    builder(fw, card, ff=0)
    j = job(b'/m/a.mp3')
    g.build_art(r(j))
    assert card.files[art(0xabc)] == b'' and art(0xabc, '.tmp') not in card.files


def test_space_lost_during_an_album_write_leaves_it_for_the_next_open(fw):
    g = api(fw)
    card = Card(fw, {'/m/a.mp3': b''})
    builder(fw, card, cover=True)
    card.fail_rename = True
    fw.mock('fw_statfs', lambda *_: 0)  # no blocks left
    g.build_art(r(job(b'/m/a.mp3')))
    assert set(card.files) == {'/m/a.mp3'}
    card.fail_rename = False
    fw.mock('fw_statfs', room)
    g.build_art(r(job(b'/m/a.mp3')))
    assert card.files[art(0xabc)] == b'art'


@pytest.mark.parametrize('log', [0, 1])
def test_build_art_retries_a_refused_ffmpeg_rename(fw, log):
    g = api(fw)
    Config(fw, CFARTLOG=str(log))
    dst = art(0xabc)
    card = Card(fw, {'/m/a.mp3': b''})
    builder(fw, card, ff=0)
    fw.mock('fw_fork', lambda *_: card.files.update({dst + '.tmp.ff': b'jpg'}) or 1234)
    refuse(fw, card, dst + '.tmp')
    g.build_art(r(job(b'/m/a.mp3')))
    expected = {'/m/a.mp3': b''}
    if log:
        expected[CRASH_LOG] = b'== cover flow art stopped\n/m/a.mp3\n'
    assert card.files == expected
    fw.mock('fw_rename', card.rename)
    g.build_art(r(job(b'/m/a.mp3')))
    assert card.files == {**expected, dst: b'jpg'}


@pytest.mark.parametrize('previous', [None, b'previous'])
def test_build_art_a_refused_final_rename_keeps_the_destination_and_retries(fw, previous):
    """ff_wait saved the picture. Only the last rename in build_art failed."""
    g = api(fw)
    Config(fw, CFARTLOG='1')
    dst = art(0xabc)
    card = Card(fw, {'/m/a.mp3': b'', dst + '.tmp.ff': b'jpg'})
    if previous:
        card.files[dst] = previous
    builder(fw, card, ff=0)
    refuse(fw, card, dst)
    g.build_art(r(job(b'/m/a.mp3')))
    assert len(fw.calls('fw_rename')) == 2
    assert card.files == ({'/m/a.mp3': b'', dst: previous} if previous else {'/m/a.mp3': b''})
    fw.mock('fw_rename', card.rename)
    card.files[dst + '.tmp.ff'] = b'jpg'
    g.build_art(r(job(b'/m/a.mp3')))
    assert card.files == {'/m/a.mp3': b'', dst: b'jpg'}


def test_build_art_a_killed_ffmpeg_leaves_no_marker_so_the_next_open_retries(fw):
    g = api(fw)
    card = Card(fw, {'/m/a.mp3': b''})
    builder(fw, card, ff=9)
    j = job(b'/m/a.mp3')
    g.build_art(r(j))
    assert art(0xabc) not in card.files


@pytest.mark.parametrize('on', [0, 1])
def test_build_art_log_failed_artwork_names_a_killed_ffmpeg_s_album_at_each_build(fw, on):
    """On: each build whose ffmpeg was stopped appends the heading and the track; still no marker, so the next open
    tries again and logs again. Off: q2-crash.log untouched."""
    g = api(fw)
    Config(fw, CFARTLOG=str(on))
    card = Card(fw, {'/m/a.mp3': b'', '/m/cover.jpg': b'x', CRASH_LOG: b'== date\n'})
    builder(fw, card, ff=9)
    for _ in range(2):
        g.build_art(r(job(b'/m/a.mp3')))
    assert art(0xabc) not in card.files
    assert card.files[CRASH_LOG] == b'== date\n' + b'== cover flow art stopped\n/m/a.mp3\n' * 2 * on


@pytest.mark.parametrize('gone', [0, 1])
def test_build_art_log_failed_artwork_logs_no_ffmpeg_that_exited_nor_a_gone_card(fw, gone):
    g = api(fw)
    Config(fw, CFARTLOG='1')
    card = Card(fw, {'/m/a.mp3': b''})
    builder(fw, card, ff=9 if gone else 0)
    if gone:  # the card goes while ffmpeg runs, which then dies with it
        fw.mock('fw_waitpid', lambda pid, out, *_: (card.files.pop('/m/a.mp3'), setattr(C.c_int.from_address(out), 'value', 9), pid)[2])
    g.build_art(r(job(b'/m/a.mp3')))
    assert CRASH_LOG not in card.files and (art(0xabc) in card.files) != gone  # exited, no art: the marker


def test_build_art_with_the_storage_gone_touches_nothing(fw):
    g = api(fw)
    card = Card(fw)
    builder(fw, card, cover=True)
    j = job(b'/m/a.mp3')
    g.build_art(r(j))
    assert not card.files and not fw.calls('toolsGetAlbumCover')


def test_build_art_holds_both_stock_locks_round_stock_s_call(fw):
    g = api(fw)
    card = Card(fw, {'/m/a.mp3': b''})
    builder(fw, card, cover=True)
    order = []
    fw.mock('fw_pthread_mutex_lock', lambda m, *_: order.append(('lock', m)))
    fw.mock('fw_pthread_mutex_unlock', lambda m, *_: order.append(('unlock', m)))
    j = job(b'/m/a.mp3')
    g.build_art(r(j))
    assert [k for k, _ in order] == ['lock', 'lock', 'unlock', 'unlock']
    assert order[0][1] == order[3][1] and order[1][1] == order[2][1] and order[0][1] != order[1][1]


BUILDING = '/mnt/mmc/.coverflow/building'
CRASH_LOG = '/mnt/mmc/q2-crash.log'


def room(path, fs, *_):
    """statfs: 256 MB free on the card, so the worker goes on to its next album."""
    words = (C.c_uint * 32).from_address(fs)
    words[1], words[7] = 4096, 65536


def test_the_worker_notes_each_album_before_its_build_and_drops_the_note_after_the_last(fw):
    g = api(fw)
    card = Card(fw, {'/m/a.mp3': b'', '/m/b.mp3': b''})
    builder(fw, card, ff=0)
    fw.mock('fw_statfs', room)
    noted = []
    fw.mock('toolsGetAlbumCover', lambda *_: noted.append(card.files.get(BUILDING)) or 0)
    jobs = (Job * 2)(Job(b'/m/a.mp3', 0xa, 0), Job(b'/m/b.mp3', 0xb, 0))
    c = cf(fw)
    c.jobs, c.total, c.done, c.cancel = C.addressof(jobs), 2, 0, 0
    assert g.worker(None) is None and c.done == 2
    assert noted == [struct.pack('<I', 0xa) + b'/m/a.mp3', struct.pack('<I', 0xb) + b'/m/b.mp3']
    assert set(card.files) == {'/m/a.mp3', '/m/b.mp3', art(0xa), art(0xb)}  # no note, no temporary


def test_strike_marks_the_album_the_last_build_never_finished_and_drops_the_note(fw):
    g = api(fw)
    card = Card(fw, {BUILDING: struct.pack('<I', 0xabc) + b'/m/a.flac', CRASH_LOG: b'== date\n'})
    g.art_strike(BUILDING.encode())
    assert card.files == {art(0xabc): b'', CRASH_LOG: b'== date\n== cover flow skipped\n/m/a.flac\n'}


def test_strike_of_a_note_torn_before_its_key_marks_nothing(fw):
    g = api(fw)
    card = Card(fw, {BUILDING: b'\xbc\x0a'})
    g.art_strike(BUILDING.encode())
    assert card.files == {}


def test_strike_leaves_a_cover_that_was_made_and_no_note_marks_nothing(fw):
    g = api(fw)
    card = Card(fw, {BUILDING: struct.pack('<I', 0xabc), art(0xabc): b'art'})
    g.art_strike(BUILDING.encode())
    assert card.files == {art(0xabc): b'art'}
    g.art_strike(BUILDING.encode())
    assert card.files == {art(0xabc): b'art'}


def test_a_build_holds_standby_and_auto_shutdown_off(fw):
    """Nothing plays and no key is pressed while a big library's covers are made: stock's countdowns start again at
    each of the page's polls, the screen's not."""
    c = cf(fw)
    c.total, c.running, held = 3, 1, []
    fw.mock('reset_poweroptions_timer', lambda *a: held.append(a[:3]) or 0)
    fw.mock('timer_add', lambda *_: 9)
    poll = fw.fn('coverflow__poll', C.c_int, C.c_void_p)
    for c.done in range(3):
        assert poll(None) == 0 and c.timer == 9
    assert held == [(1, 1, 0)] * 3


def test_a_clean_end_drops_the_note(fw):
    g = api(fw)
    card = Card(fw, {BUILDING: struct.pack('<I', 0xabc), BUILDING.replace('building', 'pl-building'): struct.pack('<I', 0xdef)})
    g.coverflow_clean_end()
    assert card.files == {}


@pytest.mark.parametrize('during', ['cover', 'note'])
def test_a_clean_end_mid_build_stops_the_worker_before_the_next_album_s_note(fw, during):
    """Power-off while album a builds (during its cover read, or as its note is synced): b is never begun, so no
    note of b's outlives demo to strike it at the next boot, and a's note goes with the worker."""
    g = api(fw)
    card = Card(fw, {'/m/a.mp3': b'', '/m/b.mp3': b''})
    builder(fw, card, ff=0)
    fw.mock('fw_statfs', room)
    if during == 'cover':
        fw.mock('toolsGetAlbumCover', lambda *_: g.coverflow_clean_end() or 0)
    else:
        fw.mock('fw_fsync', lambda *_: g.coverflow_clean_end() or 0)
    jobs = (Job * 2)(Job(b'/m/a.mp3', 0xa, 0), Job(b'/m/b.mp3', 0xb, 0))
    c = cf(fw)
    c.jobs, c.total, c.done, c.cancel = C.addressof(jobs), 2, 0, 0
    assert g.worker(None) is None and c.done == (during == 'cover')
    assert set(card.files) == {'/m/a.mp3', '/m/b.mp3'}  # a stopped mid-album gets no verdict either


@pytest.mark.parametrize('mode, stops', [(0, True), (2, True), (1, False)], ids=['storage', 'charging', 'usb dac'])
def test_usb_storage_joins_the_art_worker_before_stock_hands_over_the_card(fw, mode, stops):
    """The build writes covers to the card, which the computer has: it ends first. USB DAC leaves the Q2 the card."""
    c = cf(fw)
    c.running, c.thread = 1, 0x55
    fw.var('g_usbmode', C.c_byte).value = mode
    order: list[tuple] = []
    fw.mock('fw_pthread_join', lambda t, *_: order.append(('join', t, c.cancel)) and 0)
    fw.mock('stock_usbmode_trampoline', lambda *_: order.append(('stock', c.running)) or 3)
    fw.mock('timer_add', lambda *_: 9)
    assert fw.fn('ringnav_usbmode', C.c_int, *[C.c_void_p] * 4)(None, None, None, None) == 3
    assert order == ([('join', 0x55, 1), ('stock', 0)] if stops else [('stock', 1)])
    assert c.timer == (9 if stops else 0)  # the covers follow


def png(w, h):
    """A PNG's signature and IHDR: all of the file thumb reads."""
    return b'\x89PNG\r\n\x1a\n' + struct.pack('>I4sIIBBBBB', 13, b'IHDR', w, h, 8, 6, 0, 0, 0) + bytes(4)


def segment(marker, body):
    return struct.pack('>BBH', 0xff, marker, len(body) + 2) + body


APP0, EXIF = segment(0xe0, b'JFIF\0' + bytes(9)), segment(0xe1, b'Exif\0\0' + bytes(2000))
DQT, DHT, DAC = segment(0xdb, bytes(65)), segment(0xc4, bytes(28)), segment(0xcc, bytes(2))


def jpeg(sof, w, h, *before, parts=3, scan=None):
    """A JPEG to its scan: SOI, the segments before, the frame header (8 bits, parts components), SOS (scan of them,
    by default all)."""
    frame = segment(sof, struct.pack('>BHHB', 8, h, w, parts) + bytes(3 * parts))
    scan = parts if scan is None else scan
    return b'\xff\xd8' + b''.join(before) + frame + segment(0xda, bytes([scan]) + bytes(2 * scan + 3)) + bytes(64)


def decoy(skipped):
    """A big progressive JPEG after two bytes libjpeg steps over (a marker with no length, or a stuffed 0xff00).
    Read as a segment, those two take the frame's own marker for their length, 0xffc2, and that many bytes on,
    inside the comment that follows the frame, sits a 16 x 16 baseline frame header no decoder reads."""
    real, small = jpeg(0xc2, 8000, 8000)[2:21], jpeg(0xc0, 16, 16)[2:21]
    body = bytearray(65533)
    at = 4 + 0xffc2 - (4 + len(real) + 4)  # where the walk lands, as an offset into the comment
    body[at:at + len(small)] = small
    return b'\xff\xd8' + skipped + real + segment(0xfe, bytes(body)) + segment(0xda, bytes(10)) + bytes(64)


def late(head):
    """A PNG whose IHDR follows another chunk."""
    return head[:8] + struct.pack('>I', 1) + b'quPd' + bytes(5) + head[8:]


DRI, COM, APP14 = segment(0xdd, bytes(2)), segment(0xfe, b'made by hand'), segment(0xee, b'Adobe' + bytes(7))


@pytest.mark.parametrize('head, big', (
    (png(4000, 4000), 1), (png(1025, 16), 1), (png(16, 1025), 1), (png(70000, 1), 1), (png(1, 70000), 1),
    (png(1024, 1024), 0), (png(4000, 4000)[:20], 0),
    (jpeg(0xc2, 3000, 3000, APP0, EXIF, DQT, DHT, DAC), 1), (jpeg(0xc2, 1025, 16), 1), (jpeg(0xc2, 16, 1025), 1),
    (jpeg(0xc6, 2000, 2000), 1), (jpeg(0xca, 2000, 2000), 1), (jpeg(0xce, 2000, 2000), 1), (jpeg(0xc9, 2000, 2000), 1),
    (jpeg(0xc0, 4000, 4000, scan=1), 1), (jpeg(0xc1, 16, 1025, scan=2), 1), (jpeg(0xc0, 1024, 1024, scan=1), 0),
    (jpeg(0xc0, 4000, 4000, parts=1), 1), (jpeg(0xc0, 1024, 1024, parts=1), 0), (jpeg(0xc0, 4000, 4000, parts=4), 0),
    (jpeg(0xc0, 4000, 4000, *[APP0] * 63), 1), (jpeg(0xc0, 4000, 4000, *[APP0] * 62), 0),
    (late(png(4000, 4000)), 1), (late(png(16, 16)), 1),
    (jpeg(0xc2, 1024, 1024, APP0), 0), (jpeg(0xc0, 4000, 4000, APP0, EXIF), 0), (jpeg(0xc1, 4000, 4000), 0),
    (jpeg(0xc2, 3000, 3000, *[APP0] * 63), 1), (jpeg(0xc2, 3000, 3000, *[APP0] * 64), 1),
    (jpeg(0xc2, 3000, 3000, APP0, b'\xff'), 1), (jpeg(0xc0, 4000, 4000, b'\xff\xff', APP0, b'\xff'), 0),
    (b'\xff\xd8' + bytes(64), 1),
    (decoy(b'\xff\x01'), 1), (decoy(b'\xff\xd0'), 1), (decoy(b'\xff\xd7'), 1), (decoy(b'\xff\x00'), 1),
    (jpeg(0xc0, 4000, 4000, APP0, DRI, COM, APP14, DQT), 0), (jpeg(0xc2, 3000, 3000, APP0, DRI, COM, APP14, DQT), 1),
    (b'RIFF\0\0\0\0WEBPVP8 ' + bytes(16), 0)))
def test_thumb_sends_a_picture_stock_would_decode_whole_to_ffmpeg(fw, head, big):
    """Stock's PNG reader expands the whole image before its 1024 px test, libjpeg holds the full-size coefficients of a
    JPEG it reads in passes (progressive, arithmetic, hierarchical, or a first scan short of a component) at any
    scale, and stock's folder-image finder decodes a one-component JPEG unscaled, all in demo, the OOM killer's pick
    (#216): those over 1024 px go to ffmpeg alone, whose child the kernel kills first, even one ffmpeg can't decode. A
    colour JPEG whose first scan holds every component decodes scaled in one pass, so it stays with stock, as does what
    thumb can't size (a cut-short PNG header, another type). A JPEG whose first scan isn't found in its first 64
    segments counts as one read in passes. A PNG that doesn't begin with its header is one of unknown size too, and
    goes to ffmpeg whatever the header says further on.
    Fill bytes before a marker are stepped over, and a JPEG whose frame header isn't found in its first 64 segments
    goes to ffmpeg, as it may be a big progressive one (GHSA-w54x-mvfw-c7v3). So does one with a marker that carries
    no length before its frame header: libjpeg steps over it, and a length read there led to a frame header of the
    file's own choosing."""
    g = api(fw)
    card = Card(fw, {'/p/a': head, '/d.ff': b'jpg'})
    builder(fw, card, thumb=True, ff=0)
    assert g.thumb(b'/p/a', b'/d', 160, 160) == 1 and card.files['/d'] == (b'jpg' if big else b'art')
    assert len(fw.calls('toolsThumbSpecCover')) == 1 - big and len(fw.calls('fw_fork')) == big


TAG, UNSIZED = b'/tmp/.tmp_picture', b'\xff\xd8' + bytes(64)


@pytest.mark.parametrize('hook, src, head, refused', (
    ('png_thumb', TAG, png(4000, 4000), 1), ('png_thumb', TAG, png(1025, 16), 1), ('png_thumb', TAG, png(16, 1025), 1),
    ('png_thumb', TAG, late(png(4000, 4000)), 1), ('png_thumb', TAG, png(1024, 1024), 0), ('png_thumb', TAG, jpeg(0xc0, 4000, 4000), 0),
    ('jpeg_thumb', TAG, jpeg(0xc2, 3000, 3000, APP0, EXIF), 1), ('jpeg_thumb', TAG, jpeg(0xc2, 16, 1025), 1),
    ('jpeg_thumb', TAG, UNSIZED, 1), ('jpeg_thumb', TAG, jpeg(0xc2, 1024, 1024), 0), ('jpeg_thumb', TAG, jpeg(0xc0, 4000, 4000), 0),
    ('png_thumb', b'/m/cover.png', png(4000, 4000), 0), ('jpeg_thumb', b'/m/cover.jpg', jpeg(0xc2, 3000, 3000), 0),
    ('png_thumb', b'/tmp/.tmp_picture2', png(4000, 4000), 0)))
def test_an_embedded_picture_stock_would_hold_whole_is_none_from_stock(fw, hook, src, head, refused):
    """toolsGetAlbumCover gives the picture it wrote to /tmp/.tmp_picture to stock's PNG or JPEG thumbnailer by a call
    of its own, so thumb's test is made again at those routines' entries: such a picture is no art from stock, and no
    ffmpeg starts there (the caller's fallback runs it, in its own time). Any other goes on into stock with the call's
    arguments, and so does another caller's file, a folder image, which a picture probe's hook checked before."""
    stock = f'stock_{hook}_trampoline'
    card = Card(fw, {src.decode(): head})
    builder(fw, card, ff=0)
    fw.mock(stock, lambda *_: 1)
    got = fw.fn('ringnav_' + hook, C.c_int, C.c_char_p, C.c_char_p, C.c_int, C.c_int)(src, b'/d', 160, 150)
    assert got == 1 - refused and not fw.calls('fw_fork')
    calls = [(C.string_at(s), C.string_at(d), w, h) for s, d, w, h, *_ in (args for _, args in fw.calls(stock))]
    assert calls == ([] if refused else [(src, b'/d', 160, 150)])


def probe(fw):
    return fw.fn('ringnav_picture_info', C.c_int, C.c_char_p, *[C.c_void_p] * 5)


@pytest.mark.parametrize('hook, n', (('picture_info', 6), ('picture_probe', 5)))
@pytest.mark.parametrize('head, refused', (
    (png(1024, 1024), 0), (jpeg(0xc0, 4000, 4000, APP0, EXIF), 0), (jpeg(0xc2, 1024, 1024), 0),
    (b'RIFF\0\0\0\0WEBPVP8 ' + bytes(16), 0), (png(4000, 4000), 1), (late(png(4000, 4000)), 1),
    (jpeg(0xc2, 3000, 3000, APP0, EXIF), 1), (UNSIZED, 1),
    (jpeg(0xc0, 4000, 4000, scan=1), 1), (jpeg(0xc0, 4000, 4000, parts=1), 1), (jpeg(0xca, 2000, 2000), 1)))
def test_a_picture_stock_s_finder_reads_is_checked_before_stock_reads_it(fw, hook, n, head, refused):
    """toolsGetTidalPictureInfo reads the type and size of each picture toolsGetExternCover (a folder's images) and
    toolsTidalSpecCover (Tidal's and AirPlay's covers) look at, a JPEG's with jpeg_start_decompress, before any
    decoder, and toolsGetPictureInfo does the same for toolsThumbSpecCover (Folder view's own folder images, online
    thumbnails), the lock screen's pictures and Now Playing's cover file: one stock would hold whole is no picture
    there, stock's body never runs and no ffmpeg starts; any other goes on into it with all its arguments, and its
    answer comes back."""
    builder(fw, Card(fw, {'/m/cover.jpg': head}), ff=0)
    stock = f'stock_{hook}_trampoline'
    fw.mock(stock, lambda *_: 1)
    path, outs = b'/m/cover.jpg', [C.c_int() for _ in range(n - 1)]
    fn = fw.fn('ringnav_' + hook, C.c_int, C.c_char_p, *[C.c_void_p] * (n - 1))
    assert fn(path, *[C.addressof(o) for o in outs]) == 1 - refused and not fw.calls('fw_fork')
    calls = [(C.string_at(a[0]), *a[1:n]) for _, a in fw.calls(stock)]
    assert calls == ([] if refused else [(path, *[C.addressof(o) for o in outs])])


def test_a_file_name_too_long_for_stock_s_finder_is_cut(fw):
    """toolsGetExternCover copies the file name into 512 bytes of its stack: one that fits goes on as the same pointer,
    a longer one, as a playlist's line can give, cut to fit in the same folder."""
    got = []
    fw.mock('stock_extern_cover_trampoline', lambda track, dst, w, h, *_: got.append((track, C.string_at(track), C.string_at(dst), w, h)) or 1)
    find = fw.fn('ringnav_extern_cover', C.c_int, C.c_void_p, C.c_char_p, C.c_int, C.c_int)
    for path, kept in ((b'/m/a.mp3', 1), (b'/m/' + b'a' * 511, 1), (b'/m/' + b'a' * 512, 0), (b'/' + b'd' * 600 + b'/' + b'a' * 700, 0),
                       (b'/' + b'd' * 1021 + b'/a', 1)):
        track = C.create_string_buffer(path)
        assert find(track, b'/d', 60, 61) == 1
        at, name, *rest = got.pop()
        assert (at == C.addressof(track)) == kept and rest == [b'/d', 60, 61]
        assert name == (path if kept else path[:path.rindex(b'/') + 512][:1023])
        assert kept or len(name.split(b'/')[-1]) <= 511
    for path in (None, b'a' * 600, b'/m/' + b'd' * 1020 + b'/song.mp3'):
        assert find(path, b'/d', 60, 61) == 0 and not got


def finder(fw, card):
    """Stock's folder-image finder over /m: cover.jpg first, as it puts the cover and folder names first, then the
    folder's other picture, back.jpg; the first its probe (ringnav_picture_info, stock's body answering) passes is
    stock's decoder's, written to dst."""
    info = probe(fw)
    fw.mock('stock_picture_info_trampoline', lambda *_: 1)

    def find(track, dst, *_):
        for name in ('/m/cover.jpg', '/m/back.jpg'):
            if name in card.files and info(name.encode(), 0, 0, 0, 0, 0) == 1:
                card.files[C.string_at(dst).decode()] = b'stock ' + name.encode()
                return 1
        return 0
    fw.mock('toolsGetExternCover', find)


@pytest.mark.parametrize('head, refused', ((jpeg(0xc2, 3000, 3000), 1), (jpeg(0xc0, 3000, 3000, parts=1), 1),
                                           (jpeg(0xc2, 1000, 1000), 0)))
def test_player_cover_a_folder_image_kept_from_stock_goes_to_ffmpeg(fw, head, refused):
    """Now Playing: a cover.jpg stock would hold whole goes to ffmpeg before stock's finder is asked, which would
    refuse it and show the folder's back.jpg instead; a small one is stock's, with no process."""
    g = api(fw)
    player_rig(fw)
    card = Card(fw, {'/m/a.mp3': b'', '/m/cover.jpg': head, '/m/back.jpg': jpeg(0xc0, 600, 600),
                     '/m/front.jpg': jpeg(0xc2, 3000, 3000), '/d.ff': b'jpg'})
    builder(fw, card, ff=0)
    finder(fw, card)
    assert g.coverflow_player_cover(b'/m/a.mp3', b'/d', 240, 240) == 1
    assert card.files['/d'] == (b'jpg' if refused else b'stock /m/cover.jpg') and len(fw.calls('fw_fork')) == refused
    assert len(fw.calls('toolsGetExternCover')) == 1 - refused


@pytest.mark.parametrize('head, refused', ((jpeg(0xc2, 3000, 3000), 1), (png(4000, 4000), 1), (jpeg(0xc2, 1000, 1000), 0)))
def test_album_cover_a_folder_image_kept_from_stock_goes_to_ffmpeg_whatever_the_track(fw, head, refused):
    """The Albums grid's call gives a cover.jpg stock would hold whole to ffmpeg, as on Now Playing, for an MP3 album
    too, before stock's finder, which would show the folder's back.jpg instead; a small one is the finder's, with no
    process. A track row's call, which has no folder fallback, asks no finder."""
    g = api(fw)
    card = Card(fw, {'/m/a.mp3': b'', '/m/cover.jpg': head, '/m/back.jpg': jpeg(0xc0, 600, 600), '/d.ff': b'jpg'})
    builder(fw, card, ff=0)
    finder(fw, card)
    assert g.coverflow_grid_cover(b'/m/a.mp3', b'/d', 110, 110) == 0 and not fw.calls('toolsGetExternCover')
    assert g.coverflow_album_cover(b'/m/a.mp3', b'/d', 110, 110) == 1
    assert card.files['/d'] == (b'jpg' if refused else b'stock /m/cover.jpg') and len(fw.calls('fw_fork')) == refused
    assert len(fw.calls('toolsGetExternCover')) == 1 - refused


def test_album_cover_a_big_cover_ffmpeg_fails_on_is_a_miss_after_one_show(fw):
    """An MP3 album whose only picture is a cover.jpg stock would hold whole and ffmpeg can't decode: its first row
    tries ffmpeg on the cover, the finder (which refuses it) and ffmpeg on the track, and shows none; the next asks
    nothing, leaving stock's own fallback."""
    g = api(fw)
    card = Card(fw, {'/m/a.mp3': b'', '/m/cover.jpg': jpeg(0xc2, 3000, 3000)})
    builder(fw, card, ff=0)
    finder(fw, card)
    assert g.coverflow_album_cover(b'/m/a.mp3', b'/d', 110, 110) == 0 and '/d' not in card.files
    assert len(fw.calls('fw_fork')) == 2 and len(fw.calls('toolsGetExternCover')) == 1
    assert g.coverflow_album_cover(b'/m/a.mp3', b'/d', 110, 110) == 0
    assert len(fw.calls('fw_fork')) == 2 and len(fw.calls('toolsGetExternCover')) == 1


def test_album_cover_a_track_row_s_miss_leaves_the_album_row_its_cover(fw):
    """An Ogg track's row (Folder view) that ffmpeg found no picture in is remembered apart from its album's row,
    which still gives the folder's big cover.jpg to ffmpeg rather than leave stock's finder its back.jpg."""
    g = api(fw)
    card = Card(fw, {'/m/a.opus': b'', '/m/cover.jpg': jpeg(0xc2, 3000, 3000), '/m/back.jpg': jpeg(0xc0, 600, 600)})
    builder(fw, card, ff=0)
    finder(fw, card)
    assert g.coverflow_grid_cover(b'/m/a.opus', b'/d', 110, 110) == 0 and len(fw.calls('fw_fork')) == 1
    card.files['/d.ff'] = b'jpg'
    assert g.coverflow_album_cover(b'/m/a.opus', b'/d', 110, 110) == 1 and card.files['/d'] == b'jpg'
    assert len(fw.calls('fw_fork')) == 2 and not fw.calls('toolsGetExternCover')


def test_album_cover_an_mp3_album_with_nothing_kept_from_stock_costs_no_process(fw):
    """An MP3 album without art: the call asks stock's finder once and, with nothing kept from stock, leaves the row
    to stock's own fallback, starting no ffmpeg on the cover.jpg stock's decoder failed on."""
    g = api(fw)
    card = Card(fw, {'/m/a.mp3': b'', '/m/cover.jpg': b'x'})
    builder(fw, card, ff=0)
    fw.mock('toolsGetExternCover', lambda *_: 0)
    assert g.coverflow_album_cover(b'/m/a.mp3', b'/d', 110, 110) == 0
    assert len(fw.calls('toolsGetExternCover')) == 1 and not fw.calls('fw_fork') and '/d' not in card.files


@pytest.mark.hostile('coverflow_art.c:ringnav_airplay_art')
def test_an_airplay_cover_name_reaches_stock_only_as_the_receiver_writes_it(fw):
    """ringnav_airplay_art at airplaySetArtcoverInfo's entry: the receiver's own cover-<32 hex digits>.jpg or .png goes
    on to stock, the same pointer; any other name goes nowhere, so stock keeps the cover it had."""
    fw.mock('stock_airplay_art_trampoline', lambda *_: None)
    art = fw.fn('ringnav_airplay_art', None, C.c_void_p)
    md5 = b'0123456789abcdef' * 2
    taken = [block(fw, b'cover-' + md5 + ext) for ext in (b'.jpg', b'.png')]
    refused = [b'', b'\xff' * 255, b'cover-' + md5[:-1] + b'\xff.jpg', b'/etc/passwd', b'../../mnt/mmc/a.webp',
               b'cover-' + md5 + b'.jpg/../../x.jpg', b'../cover-' + md5 + b'.jpg', b'..', b'.cover-' + md5 + b'.jpg',
               b'.' + md5 + b'.jpg', b'cover-' + md5[:16] + b' ' + md5[17:] + b'.jpg', b'cover-' + md5 + b'.jpg ',
               b'cover-$(id)' + md5[5:] + b'.jpg', b'cover-`id`' + md5[4:] + b'.jpg', b'cover-' + md5[:-1] + b';.jpg',
               b'cover-' + md5 + b'.jpg;id', b'cover-' + md5 + b'.jpg|id', b'cover-' + md5 + b'.jpg&', b'cover-' + md5 + b".jpg'",
               b'Cover-' + md5 + b'.jpg', b'cover-' + md5.upper() + b'.jpg', b'cover-' + md5 + b'.JPG',
               b'cover-' + md5[:-1] + b'g.jpg', b'cover-' + md5[:-1] + b'.jpg', b'cover-' + md5 + b'0.jpg',
               b'cover-' + md5 + b'.gif', b'cover-' + md5 + b'.jpgx', b'cover-' + md5 + b'.jp', b'cover-', b'now_playing',
               b'cover-' + md5 + b'.png/../x.png', b'cover-' + md5[:-1] + b':.jpg', b'cover_' + md5 + b'.jpg']
    for name in refused:
        art(block(fw, name))
    art(None)
    assert not fw.calls('stock_airplay_art_trampoline')
    for name in taken:
        art(name)
    assert [args[0] for _, args in fw.calls('stock_airplay_art_trampoline')] == taken


def test_a_cover_task_s_name_stays_in_the_cover_thread_s_buffer(fw):
    copy = fw.fn('ringnav_cover_name', None, C.c_void_p, C.c_char_p)
    for n, kept in ((0, 0), (279, 279), (415, 415), (416, 415), (1000, 415)):  # 279: the library's longest title
        out = C.create_string_buffer(b'\xff' * 600, 600)
        copy(out, b'n' * n)
        assert out.raw == b'n' * kept + b'\0' + b'\xff' * (599 - kept)
    copy(out, b'100%s')
    assert out.value == b'100%s'


def ogg_rig(fw, cover=0, status=1 << 8, ogg=b'/m/a.ogg'):
    card = Card(fw, {ogg.decode(): b''})
    fw.mock('toolsGetAlbumCover', lambda *_: cover)
    statuses(fw, status)
    return card


def test_grid_cover_stock_s_hit_needs_no_ffmpeg(fw):
    g = api(fw)
    ogg_rig(fw, cover=1)
    assert g.coverflow_grid_cover(b'/m/a.ogg', b'/d', 1, 1) == 1 and not fw.calls('fw_fork')


@pytest.mark.parametrize('track', (b'/m/a.mp3', b'/m/a', b'/m/a.ogg.bak'))
def test_grid_cover_only_ogg_goes_to_ffmpeg(fw, track):
    g = api(fw)
    ogg_rig(fw)
    assert g.coverflow_grid_cover(track, b'/d', 1, 1) == 0 and not fw.calls('fw_fork')


@pytest.mark.parametrize('track', (b'/m/a.OGG', b'/m/a.opus', b'/m/a.Opus'))
def test_grid_cover_an_ogg_by_any_case_does(fw, track):
    g = api(fw)
    ogg_rig(fw, ogg=track)
    g.coverflow_grid_cover(track, b'/d', 1, 1)
    assert fw.calls('fw_fork')


def test_grid_cover_a_picture_kept_from_stock_goes_to_ffmpeg_whatever_the_track(fw):
    """An .mp3 whose tag holds a 4000 px PNG: stock's thumbnailer is kept from it, so toolsGetAlbumCover has no art, and
    the row's cover comes from ffmpeg as an Ogg's does. A track stock just had no art for still costs no process."""
    g = api(fw)
    card = ogg_rig(fw, ogg=b'/m/a.mp3')
    card.files['/tmp/.tmp_picture'] = png(4000, 4000)
    thumbnailer = fw.fn('ringnav_png_thumb', C.c_int, C.c_char_p, C.c_char_p, C.c_int, C.c_int)
    fw.mock('toolsGetAlbumCover', lambda *_: thumbnailer(TAG, b'/d', 1, 1))
    assert g.coverflow_grid_cover(b'/m/a.mp3', b'/d', 1, 1) == 0 and len(fw.calls('fw_fork')) == 1
    fw.mock('toolsGetAlbumCover', lambda *_: 0)
    assert g.coverflow_grid_cover(b'/m/b.mp3', b'/d', 1, 1) == 0 and len(fw.calls('fw_fork')) == 1


def test_grid_cover_a_miss_is_remembered(fw):
    g = api(fw)
    ogg_rig(fw)
    assert g.coverflow_grid_cover(b'/m/a.ogg', b'/d', 1, 1) == 0
    assert g.coverflow_grid_cover(b'/m/a.ogg', b'/d', 1, 1) == 0
    assert len(fw.calls('fw_fork')) == 1


@pytest.mark.parametrize('ask', ['coverflow_grid_cover', 'coverflow_album_cover'])
def test_an_ogg_file_s_own_picture_is_made_each_time_it_is_asked_for(fw, ask):
    """Refresh Cover Flow clears the Library's covers too, and they are asked for again."""
    g = api(fw)
    card = Card(fw, {'/m/a.opus': b''})
    builder(fw, card, ff=0)
    for _ in range(2):
        card.files.pop('/d', None)
        card.files['/d.ff'] = b'jpg'
        assert getattr(g, ask)(b'/m/a.opus', b'/d', 110, 110) == 1 and card.files['/d'] == b'jpg'
    assert len(fw.calls('fw_fork')) == 2


@pytest.mark.parametrize('ask', ['coverflow_grid_cover', 'coverflow_album_cover'])
def test_grid_cover_retries_a_refused_rename_without_losing_the_old_picture(fw, ask):
    cover = getattr(api(fw), ask)
    card = ogg_rig(fw, status=0)
    card.files.update({'/d': b'old', '/d.ff': b'jpg'})
    card.fail_rename = True
    assert cover(b'/m/a.ogg', b'/d', 110, 110) == 0
    assert card.files == {'/m/a.ogg': b'', '/d': b'old'}
    card.fail_rename = False
    card.files['/d.ff'] = b'jpg'
    assert cover(b'/m/a.ogg', b'/d', 110, 110) == 1
    assert card.files == {'/m/a.ogg': b'', '/d': b'jpg'}
    assert len(fw.calls('fw_fork')) == 2


def test_grid_cover_a_killed_ffmpeg_or_a_gone_card_is_not_a_miss(fw):
    g = api(fw)
    card = ogg_rig(fw, status=9)
    g.coverflow_grid_cover(b'/m/a.ogg', b'/d', 1, 1)
    g.coverflow_grid_cover(b'/m/a.ogg', b'/d', 1, 1)
    assert len(fw.calls('fw_fork')) == 2
    statuses(fw, 1 << 8)
    del card.files['/m/a.ogg']
    g.coverflow_grid_cover(b'/m/a.ogg', b'/d', 1, 1)
    g.coverflow_grid_cover(b'/m/a.ogg', b'/d', 1, 1)
    assert len(fw.calls('fw_fork')) == 4


def test_grid_cover_the_lock_is_dropped_for_ffmpeg(fw):
    g = api(fw)
    ogg_rig(fw)
    order = []
    fw.mock('fw_pthread_mutex_unlock', lambda *_: order.append('unlock'))
    fw.mock('fw_pthread_mutex_lock', lambda *_: order.append('lock'))
    fw.mock('fw_fork', lambda *_: (order.append('fork'), -1)[1])
    g.coverflow_grid_cover(b'/m/a.ogg', b'/d', 1, 1)
    assert order == ['unlock', 'fork', 'lock']


def test_grid_cover_the_ring_of_misses_overwrites_the_oldest(fw):
    g = api(fw)
    tracks = [b'/m/%d.ogg' % k for k in range(1025)]
    ogg_rig(fw)
    Card(fw, {t.decode(): b'' for t in tracks})
    runs = []

    def wait(pid, out, *_):
        runs.append(pid)
        C.c_int.from_address(out).value = 1 << 8
        return pid
    fw.mock('fw_waitpid', wait)
    for t in tracks:
        g.coverflow_grid_cover(t, b'/d', 1, 1)
    assert len(runs) == 1025
    g.coverflow_grid_cover(tracks[1024], b'/d', 1, 1)
    assert len(runs) == 1025  # the last, remembered
    g.coverflow_grid_cover(tracks[0], b'/d', 1, 1)
    assert len(runs) == 1026  # the first, overwritten


def test_album_cover_tries_the_folder_image_before_a_process(fw):
    g = api(fw)
    ogg_rig(fw)
    fw.mock('toolsGetExternCover', lambda *_: 1)
    assert g.coverflow_album_cover(b'/m/a.ogg', b'/d', 1, 1) == 1 and not fw.calls('fw_fork')


class Listing:
    def __init__(self, fw, names, d_type=8):
        self.entries = [Dirent(0, 0, 0, d_type, n) for n in names]
        self.at, self.opens = 0, []

        def opendir(path, *_):
            self.opens.append(C.string_at(path))
            self.at = 0
            return 0x2000
        fw.mock('fw_opendir', opendir)
        fw.mock('fw_readdir', self.read)

    def read(self, *_):
        self.at += 1
        return C.addressof(self.entries[self.at - 1]) if self.at <= len(self.entries) else 0


class TestArtMemory(faults.NoRoom):
    @pytest.mark.parametrize('failure', ['first block', 'growth', 'none'])
    def test_a_large_cover_index_is_sorted_or_discarded_whole(self, fw, failure):
        keys = [0xffffffff, *range(2048, -1, -1)]
        listing = Listing(fw, [b'00000000.half', b'cover.jpg', b'00000001.jpg.tmp', *(b'%08x.jpg' % k for k in keys)])
        read = fw.fn('art_keys', C.POINTER(C.c_uint), C.POINTER(C.c_uint))
        release = fw.fn('__wrap_free', None, C.c_void_p)
        held = faults.held(fw)
        n = C.c_uint()
        if failure != 'none':
            faults.arm(fw, calloc_from=1 if failure == 'first block' else 0, realloc=2 if failure == 'growth' else 0)
            assert not read(C.byref(n)) and faults.failed(fw) == 1
            assert faults.held(fw) == held and len(fw.calls('fw_closedir')) == 1
            assert listing.at == (0 if failure == 'first block' else 3 + 1025)
            faults.arm(fw)
        found = read(C.byref(n))
        try:
            assert n.value == len(keys) and found[:n.value] == sorted(keys)
        finally:
            release(found)
        assert faults.held(fw) == held and len(fw.calls('fw_closedir')) == len(listing.opens)

    def test_a_failed_greyscale_png_read_releases_the_rows_and_their_table(self, fw):
        alloc = fw.fn('__wrap_calloc', C.c_void_p, C.c_size_t, C.c_size_t)
        release = fw.fn('png_rows_free', None, C.c_void_p, C.c_int)
        held = faults.held(fw)
        release(None, 8)  # failed before the table was allocated
        assert faults.held(fw) == held
        rows = (C.c_void_p * 8).from_address(alloc(8, C.sizeof(C.c_void_p)))
        for i in range(len(rows)):
            rows[i] = alloc(64, 1)
        assert faults.held(fw) == held + 9
        release(rows, len(rows))
        assert faults.held(fw) == held


def folder_rig(fw, names, art_for=()):
    Card(fw)
    tried = []

    def cover(t, *_):
        tried.append(C.string_at(t))
        return C.string_at(t) in art_for
    fw.mock('toolsGetAlbumCover', cover)
    return Listing(fw, names), tried


def test_folder_cover_tries_the_first_song_by_name_first(fw):
    g = api(fw)
    _, tried = folder_rig(fw, [b'03.mp3', b'01.mp3', b'02.mp3'], art_for=(b'/m/01.mp3',))
    assert g.coverflow_folder_cover(b'/m/03.mp3', b'/d', 1, 1) == 1
    assert tried == [b'/m/01.mp3']


def test_folder_cover_skips_dot_files_folders_and_other_kinds(fw):
    g = api(fw)
    _, tried = folder_rig(fw, [b'._01.mp3', b'00.flac', b'02.mp3'], art_for=(b'/m/02.mp3',))
    assert g.coverflow_folder_cover(b'/m/05.mp3', b'/d', 1, 1) == 1 and tried == [b'/m/02.mp3']


def test_folder_cover_the_first_song_with_no_art_falls_to_stock_s_walk_and_stays_bare(fw):
    g = api(fw)
    listing, tried = folder_rig(fw, [b'01.mp3', b'02.mp3'], art_for=(b'/m/03.mp3',))
    assert g.coverflow_folder_cover(b'/m/02.mp3', b'/d', 1, 1) == 0
    assert tried == [b'/m/01.mp3', b'/m/02.mp3']
    tried.clear()
    assert g.coverflow_folder_cover(b'/m/03.mp3', b'/d', 1, 1) == 1
    assert tried == [b'/m/03.mp3'] and len(listing.opens) == 1  # the same walk: no second listing


def test_folder_cover_the_first_song_itself_is_not_tried_twice(fw):
    g = api(fw)
    _, tried = folder_rig(fw, [b'01.mp3'])
    assert g.coverflow_folder_cover(b'/m/01.mp3', b'/d', 1, 1) == 0 and tried == [b'/m/01.mp3']


def test_folder_cover_a_hit_ends_the_walk_and_the_next_lists_again(fw):
    g = api(fw)
    listing, _ = folder_rig(fw, [b'01.mp3'], art_for=(b'/m/01.mp3',))
    g.coverflow_folder_cover(b'/m/02.mp3', b'/d', 1, 1)
    g.coverflow_folder_cover(b'/m/03.mp3', b'/d', 1, 1)
    assert len(listing.opens) == 2


def test_folder_cover_another_folder_lists_again(fw):
    g = api(fw)
    listing, _ = folder_rig(fw, [b'01.mp3'])
    g.coverflow_folder_cover(b'/m/a/02.mp3', b'/d', 1, 1)
    g.coverflow_folder_cover(b'/m/ab/02.mp3', b'/d', 1, 1)
    assert listing.opens == [b'/m/a', b'/m/ab']


@pytest.mark.parametrize('track', (b'noslash.mp3', b'/m/noext', b'/m.d/noext', b'/' + b'x' * 600 + b'/a.mp3'))
def test_folder_cover_what_it_can_t_list_is_stock_s_song_alone(fw, track):
    g = api(fw)
    listing, tried = folder_rig(fw, [b'01.mp3'])
    g.coverflow_folder_cover(track, b'/d', 1, 1)
    assert tried == [track] and not listing.opens


def test_art_keys_lists_a_mixed_cache_once_and_sorts_the_unsigned_keys(fw):
    # more than 2 * 1,024, so the array doubles twice; the keys come in no order, about half above 0x7fffffff
    keys = random.Random(5).sample(range(1 << 32), 2600)
    names = [b'%08x.jpg' % k for k in keys]
    # not covers: the worker's files and names art_name turns down (7 or 9 digits, uppercase, other suffixes)
    others = [b'.', b'..', b'building', b'pl-building', b'0123456.jpg', b'0123456ab.jpg', b'0123456A.jpg',
              b'0123456a.JPG', b'0123456a.png', b'0123456a.jpg.half']
    for i, other in enumerate(others):
        names.insert(250 * i, other)  # among the covers
    listing = Listing(fw, names)
    n = C.c_uint()
    found = fw.fn('art_keys', C.POINTER(C.c_uint), C.POINTER(C.c_uint))(r(n))
    try:
        assert found and n.value == len(keys) and found[:n.value] == sorted(keys)
    finally:
        libc.free(found)
    assert listing.opens == [b'/mnt/mmc/.coverflow'] and len(fw.calls('fw_closedir')) == 1


def player_rig(fw, id3_path=b'/m/a.mp3', artist=b'Art', album=b'Alb'):
    buf = fw.var('fw_ctx_g_play_id3_info', C.c_char * 2716)
    C.memmove(C.addressof(buf), id3_path + b'\0', len(id3_path) + 1)
    C.memmove(C.addressof(buf) + 0x504, artist + b'\0', len(artist) + 1)
    C.memmove(C.addressof(buf) + 0x404, album + b'\0', len(album) + 1)


def tags_key(g, artist, album):
    return g.fnv(g.fnv(FNV, artist), album)


def test_marked_empty_is_the_cache_s_empty_file_of_the_parsed_track(fw):
    g = api(fw)
    player_rig(fw)
    card = Card(fw, {art(tags_key(g, b'Art', b'Alb')): b''})
    assert g.marked_empty(b'/m/a.mp3')
    card.files[art(tags_key(g, b'Art', b'Alb'))] = b'jpeg'
    assert not g.marked_empty(b'/m/a.mp3')
    del card.files[art(tags_key(g, b'Art', b'Alb'))]
    assert not g.marked_empty(b'/m/a.mp3')


def test_marked_empty_another_track_says_nothing(fw):
    g = api(fw)
    player_rig(fw, id3_path=b'/m/other.mp3')
    Card(fw, {art(tags_key(g, b'Art', b'Alb')): b''})
    assert not g.marked_empty(b'/m/a.mp3')


def test_player_cover_stock_s_external_first_then_ffmpeg_unless_marked_empty(fw):
    g = api(fw)
    player_rig(fw)
    card = Card(fw, {})
    fw.mock('fw_fork', lambda *_: -1)
    fw.mock('toolsGetExternCover', lambda *_: 1)
    assert g.coverflow_player_cover(b'/m/a.mp3', b'/d', 1, 1) == 1 and not fw.calls('fw_fork')
    fw.mock('toolsGetExternCover', lambda *_: 0)
    assert g.coverflow_player_cover(b'/m/a.mp3', b'/d', 1, 1) == 0 and len(fw.calls('fw_fork')) == 1
    card.files[art(tags_key(g, b'Art', b'Alb'))] = b''
    assert g.coverflow_player_cover(b'/m/a.mp3', b'/d', 1, 1) == 0 and len(fw.calls('fw_fork')) == 1  # no process


def test_now_cover_needs_the_player_to_have_parsed_this_track(fw):
    g = api(fw)
    url = fw.var('fw_ctx_g_lastcover_url', C.c_char * 1024)
    C.memmove(C.addressof(url), b'/m/a.mp3\0', 9)
    fw.var('g_playcover_type', C.c_ubyte).value = 2
    out = C.c_char_p()
    rec = Rec('A', '/m/a.mp3')
    assert g.now_cover(rec.p, r(out)) == 2 and (out.value or b'').endswith(b'/tmp/externpic.jpg')
    assert g.now_cover(Rec('A', '/m/b.mp3').p, r(out)) == 0 and out.value is None
    assert g.now_cover(None, r(out)) == 0


@pytest.mark.parametrize('kind, name', ((1, b'coverpic.jpg'), (2, b'externpic.jpg'), (4, b'externpic.jpg'), (3, None), (0, None), (5, None), (9, None)))
def test_now_cover_each_type_s_file(fw, kind, name):
    g = api(fw)
    url = fw.var('fw_ctx_g_lastcover_url', C.c_char * 1024)
    C.memmove(C.addressof(url), b'/m/a.mp3\0', 9)
    fw.var('g_playcover_type', C.c_ubyte).value = kind
    out = C.c_char_p()
    assert g.now_cover(Rec('A', '/m/a.mp3').p, r(out)) == kind
    assert (out.value.rsplit(b'/')[-1] if out.value else None) == name


SORT_FILE = '/mnt/data/ringnav-coversort'


def int_bytes(v):
    return v.to_bytes(4, 'little', signed=True)


@pytest.mark.parametrize('sort, name', ((0, b'Sort: Album'), (1, b'Sort: Artist'), (2, b'Sort: Recently Added'), (3, b'Sort: Most Played'),
                                         (4, b'Sort: Random'), (6, b'Sort: Year')))
def test_the_library_s_sort_reads_back(fw, sort, name):
    g = api(fw)
    Card(fw, {SORT_FILE: int_bytes(sort)})
    assert g.sort_saved() == sort and g.coverflow_sort_name() == name


@pytest.mark.parametrize('data', (None, b'', b'\x01', int_bytes(5), int_bytes(7), int_bytes(-1), int_bytes(2**31 - 1)))
def test_a_bad_sort_file_is_album(fw, data):
    g = api(fw)
    Card(fw, {} if data is None else {SORT_FILE: data})
    assert g.sort_saved() == SORT_ALBUM and g.coverflow_sort_name() == b'Sort: Album'


def test_sort_file_hostile_sweep(fw):
    g, rng = api(fw), random.Random(8)
    card = Card(fw)
    for _ in range(2000):
        data = rng.randbytes(rng.choice((0, 1, 3, 4, 4, 4, 5)))
        card.files = {SORT_FILE: data}
        card.open = {}
        want = int.from_bytes(data[:4], 'little') if len(data) >= 4 else 0
        assert g.sort_saved() == (want if want in (0, 1, 2, 3, 4, 6) else 0)


def test_sort_step_walks_the_library_s_six_orders_and_wraps(fw):
    g = api(fw)
    card = Card(fw, {SORT_FILE: int_bytes(0)})
    seen = []
    for _ in range(6):
        g.coverflow_sort_step()
        seen.append(int.from_bytes(card.files[SORT_FILE], 'little'))
    assert seen == [SORT_ARTIST, SORT_YEAR, SORT_ADDED, SORT_PLAYED, SORT_RANDOM, SORT_ALBUM]
    assert cf(fw).resort == 1


@pytest.mark.parametrize('where', ['display', 'hold', 'rated hold', 'rated card'])
def test_a_failed_sort_save_keeps_the_order_and_says_so(fw, where):
    g, c = api(fw), cf(fw)
    c.scoped = 2 if where.startswith('rated') else 0
    c.sort = SORT_ARTIST
    path = '/mnt/data/ringnav-ratedsort' if c.scoped else SORT_FILE
    card = Card(fw, {path: int_bytes(c.sort)})
    card.fail_rename = True
    toasts = []
    fw.mock('navigator_to_with_context', lambda name, info, *_: toasts.append(C.string_at(info + 8)) or 0)
    if where == 'display':
        g.coverflow_sort_step()
    elif where == 'rated card':
        c.timer = 1
        fw.fn('coverflow__resort', C.c_int, C.c_void_p)(None)
    else:
        album = C.create_string_buffer(256)
        fw.fn('coverflow_sort_pick', None, C.c_int, C.c_void_p)(SORT_YEAR, album)
    assert toasts == [b'Could not save setting']
    assert c.sort == SORT_ARTIST and card.files[path] == int_bytes(SORT_ARTIST)
    assert not (c.resort or c.timer or c.held_id or c.on_sort or fw.calls('timer_add'))


def test_sort_next_in_the_page_s_own_orders(fw):
    g = api(fw)
    c = cf(fw)
    c.sort = SORT_YEAR
    assert g.sort_next(1) == SORT_ADDED and g.sort_next(0) == SORT_YEAR
    c.sort = SORT_RATING  # not one of the library's
    assert g.sort_next(1) == SORT_ALBUM
    c.scoped = 2
    assert g.sort_next(0) == SORT_RATING and g.sort_next(1) == SORT_ALBUM
    c.sort = SORT_PLAYED
    assert g.sort_next(1) == SORT_RATING  # the rated orders wrap
    c.sort = SORT_RANDOM  # not a rated order
    assert g.sort_next(1) == SORT_RATING


def test_the_library_generation_moves_before_and_after_a_scan(fw):
    gen = fw.var('library_gen', C.c_uint)
    during = []
    Files(fw, {'/proc/mounts': b'/dev/mmcblk0p1 /mnt/mmc vfat rw 0 0\n'})
    fw.mock('stock_scan_all_trampoline', lambda *_: during.append(gen.value))
    fw.fn('coverflow_scan_all', C.c_int, C.c_void_p, C.c_void_p)(None, None)
    assert during == [1] and gen.value == 2


@pytest.mark.parametrize('back', [False, True])
def test_update_library_drops_nothing_while_home_still_counts_the_songs(fw, back):
    """Stock drops songtable first, which a count's reader makes fail: the scan waits for it, and Back ends the wait
    with the library as it was."""
    Files(fw, {'/proc/mounts': b'/dev/mmcblk0p1 /mnt/mmc vfat rw 0 0\n'})
    home, waits, scanned = fw.var('coverflow_home__home', Home), [], []
    home.counting, stop = 1, [0]

    def usleep(us, *_):
        waits.append(us)
        assert not scanned
        if len(waits) == 3:
            home.counting, stop[0] = int(back), int(back)
        elif len(waits) == 9:
            home.counting = 0  # a wait Back did not end
    fw.mock('fw_usleep', usleep)
    fw.mock('toolsGetUserStop', lambda *_: stop[0])
    fw.mock('stock_scan_all_trampoline', lambda *_: scanned.append(len(waits)))
    fw.fn('coverflow_scan_all', C.c_int, C.c_void_p, C.c_void_p)(None, None)
    assert len(waits) == 3 and scanned == ([] if back else [3])
    assert fw.var('library_gen', C.c_uint).value == (0 if back else 2)


# Stock's songtable, as demo's CREATE TABLE text has it: VARCHAR columns, so text affinity, which LIKE
# needs to use a NOCASE index.
SONGTABLE = ('create table songtable(id INTEGER PRIMARY KEY AUTOINCREMENT, filename VARCHAR(512), fileurl VARCHAR(1024), '
             'album VARCHAR(512), songer VARCHAR(256), style VARCHAR(128), name VARCHAR(512), composer VARCHAR(256), '
             'albumsonger VARCHAR(256), year INTEGER, track INTEGER, cd_num INTEGER, time INTEGER, time_end INTEGER, '
             'time_create INTEGER, Initial INTEGER, bitdepth INTEGER, samprate INTEGER)')


@pytest.mark.parametrize('scan', ['scan_all', 'scan_folder'])
def test_a_scan_ends_by_indexing_what_stock_looks_up_alone(fw, scan):
    """An album's songs, Recently Added and a file's row read the whole table without an index. Update
    Local Music drops the table, so the indexes come after stock's own writes."""
    made, during = [], []
    Files(fw, {'/proc/mounts': b'/dev/mmcblk0p1 /mnt/mmc vfat rw 0 0\n'})
    fw.mock('toolsUpdateDbTable', lambda db, sql, *_: made.append((C.string_at(db), C.string_at(sql).decode())) or 1)
    fw.mock(f'stock_{scan}_trampoline', lambda *_: during.append(len(made)))
    fw.fn(f'coverflow_{scan}', C.c_int, C.c_void_p, C.c_void_p)(None, None)
    assert during == [0] and [db for db, _ in made] == [b'/mnt/data/database.db']
    sent = []
    fw.mock('stock_dbquery_trampoline', lambda db, sql, *_: sent.append(C.string_at(sql).decode()))
    query = fw.fn('ringnav_library_query', C.c_int, C.c_char_p, C.c_char_p, C.c_void_p, C.c_int)
    music = fw.var('library_music', C.c_int)
    for staged in (0, 1):  # staged_music's subquery too
        music.value = staged
        for sql in (b"select * from songtable where album like 'Abbey Road'",  # getMusicByAlbum
                    b"select * from songtable where album like 'Abbey Road' and albumsonger like 'The Beatles'",
                    b'select * from songtable ORDER BY time_create desc limit 100;'):  # getAllRecentAddRecord
            query(b'/mnt/data/database.db', sql, None, 0)
    assert len(sent) == 6
    row = "filename='a.flac' and fileurl='/mnt/mmc/a.flac' and time=0 and time_end=0"
    song = "('a.flac','/mnt/mmc/a.flac',0,0)"
    sent += [f'select * from {table} where (filename,fileurl,time,time_end)={song} limit 1'
             for table in ('songtable', 'myfav')]
    sent += [f'delete from songtable where {row}', f"update songtable set album='b' where {row}",
             "select * from playlist where (filename,fileurl,time,time_end,cd_num)=('a.flac','/mnt/mmc/a.flac',0,0,3) limit 1",
             'select * from playlist where id>100 and cd_num=3 order by id']
    bare, indexed = sqlite3.connect(':memory:'), sqlite3.connect(':memory:')
    for db in bare, indexed:
        for table in ('songtable', 'playlist', 'myfav'):
            db.execute(SONGTABLE.replace('songtable', table))
    indexed.executescript(made[0][1])
    indexed.executescript(made[0][1])  # the next scan leaves playlist and myfav in place
    plan = lambda db, sql: ' '.join(row[-1] for row in db.execute('explain query plan ' + sql))  # noqa: E731
    for sql in sent:
        assert 'INDEX' not in plan(bare, sql) and 'USING INDEX' in plan(indexed, sql), sql
    assert 'playlist_filename' in plan(indexed, sent[-2])
    assert 'playlist_cd' in plan(indexed, sent[-1]) and 'TEMP B-TREE' not in plan(indexed, sent[-1])
    assert 'COVERING INDEX playlist_cd' in plan(indexed, 'select count(*) from playlist where id>100 and cd_num=3')
    # and the same rows in the same order: songs of one second (a CUE image's tracks) stay in rowid order
    songs = [(i, f'{i}.flac', f'/mnt/mmc/{i}.flac', ('Abbey Road', 'abbey road')[i % 2], 'The Beatles', i // 3)
             for i in range(1, 10)]
    for db in bare, indexed:
        db.executemany('insert into songtable(id, filename, fileurl, album, songer, time_create) values (?, ?, ?, ?, ?, ?)', songs)
    for sql in sent[:6]:
        assert bare.execute(sql).fetchall() == indexed.execute(sql).fetchall(), sql
    # oldest first would walk the index backwards and reverse one second's songs: the hook adds id, stock's order
    asc, sent[:] = 'select * from songtable ORDER BY time_create asc;', []
    for staged in (0, 1):
        music.value = staged
        query(b'/mnt/data/database.db', asc.encode(), None, 0)
    assert len(sent) == 2
    for sql in sent:
        assert sql.endswith(' ORDER BY time_create asc, id') and indexed.execute(sql).fetchall() == bare.execute(asc).fetchall(), sql


@pytest.mark.parametrize('result, mask, btime, want', ((0, 0x800, 1700000000, 1700000000), (0, 0xfff, 1234, 1234),
                                                       (-1, 0x800, 1700000000, 99), (0, 0x7ff, 1700000000, 99), (0, 0x800, 0, 99)))
def test_a_song_is_dated_by_its_creation_stamp_where_the_card_keeps_one(fw, result, mask, btime, want):
    """statx's stx_btime (word 20) when its mask says it holds one, else stock's own date (#170, #188)."""
    asked = []

    def statx(dirfd, path, flags, m, buf, *_):
        asked.append((C.c_int(dirfd).value, C.string_at(path), flags, m))
        sx = (C.c_uint * 64).from_address(buf)
        sx[0], sx[20] = mask, btime
        return result
    fw.mock('ringnav_statx', statx)
    fw.mock('stock_file_created_trampoline', lambda path, *_: 99)
    assert fw.fn('ringnav_file_created', C.c_int, C.c_char_p)(b'/mnt/mmc/a.flac') == want
    assert asked == [(-100, b'/mnt/mmc/a.flac', 0, 0x800)]  # AT_FDCWD, STATX_BTIME


def xiph_h(name):
    """A size patch/xiph.h defines: a number, or a number shifted."""
    m = re.search(rf'^#define {name} \(?(\d+)(?: << (\d+))?\)?', (ROOT/'patch/xiph.h').read_text(), re.M)
    assert m, name
    return int(m[1]) << int(m[2] or 0)


OGG_TAGS_MAX = xiph_h('OGG_TAGS_MAX')


def ogg(size):
    """An Ogg Vorbis file's first two packets, the comment header (packet 1, what OGG_TAGS_MAX measures) size bytes
    long with its '\\x03vorbis' start."""
    return ogg_file(b'\x01vorbis' + bytes(23), b'\x03vorbis' + bytes(size - 7))


@pytest.mark.parametrize('track, size, stock', ((b'/m/a.ogg', OGG_TAGS_MAX + 1, False), (b'/m/a.OGG', OGG_TAGS_MAX + 1, False),
                                                (b'/m/a.ogg', OGG_TAGS_MAX, True), (b'/m/a.ogg', 1000, True),
                                                (b'/m/a.opus', OGG_TAGS_MAX + 1, True), (b'/m/a', OGG_TAGS_MAX + 1, True)))
def test_stock_reads_no_picture_out_of_an_ogg_comment_header_over_the_cap(fw, track, size, stock):
    """TagLib's whole parse of one over OGG_TAGS_MAX would get demo killed, a byte over it as surely as more; one at
    the cap is still stock's. Stock reads no .opus picture at all."""
    files = Files(fw, {track.decode(): ogg(size)})
    fw.mock('stock_album_cover_trampoline', lambda *_: 1)
    got = fw.fn('ringnav_album_cover', C.c_int, C.c_char_p, C.c_char_p, C.c_int, C.c_int)(track, b'/tmp/.tmp_picture', 160, 150)
    assert got == stock and not files.open
    calls = [(C.string_at(t), C.string_at(d), w, h) for t, d, w, h, *_ in (args for _, args in fw.calls('stock_album_cover_trampoline'))]
    assert calls == ([(track, b'/tmp/.tmp_picture', 160, 150)] if stock else [])


def test_stock_s_embedded_art_read_runs_under_a_lock_of_its_own(fw):
    """Stock's list thread and its Now Playing thread hold a lock each around toolsGetAlbumCover, whose body writes,
    decodes and removes the one /tmp/.tmp_picture: the hook's own lock is around the whole of it."""
    held = []
    fw.mock('fw_pthread_mutex_lock', lambda lock, *_: held.append(lock) and 0)
    fw.mock('fw_pthread_mutex_unlock', lambda lock, *_: held.remove(lock))
    fw.mock('stock_album_cover_trampoline', lambda *_: len(held))
    cover = fw.fn('ringnav_album_cover', C.c_int, C.c_char_p, C.c_char_p, C.c_int, C.c_int)
    assert cover(b'/m/a.flac', b'/m/a.jpg', 160, 160) == 1 and not held
    locks = [args[0] for _, args in fw.calls('fw_pthread_mutex_lock')]
    assert cover(b'/m/b.mp3', b'/m/b.jpg', 160, 160) == 1 and not held
    assert [args[0] for _, args in fw.calls('fw_pthread_mutex_lock')] == locks * 2  # one lock, every caller's


@pytest.mark.parametrize('writer, stock, walks', (('coverflow_scan_folder', 'stock_scan_folder_trampoline', True),
                                                  ('coverflow_delete_song', 'stock_delete_song_trampoline', False)))
def test_each_songtable_writer_moves_the_generation_round_stock_s_write(fw, writer, stock, walks):
    """A list queried while one runs (an odd generation) is never kept; a scan first walks the card for folder markers."""
    gen = fw.var('library_gen', C.c_uint)
    during = []
    fw.mock(stock, lambda a, b, *_: during.append((gen.value, a, b)) or 7)
    assert fw.fn(writer, C.c_int, C.c_void_p, C.c_void_p)(0x11, 0x22) == 7  # stock's answer, passed on
    assert during == [(1, 0x11, 0x22)] and gen.value == 2
    names = [name for name, _ in fw.calls()]
    assert ('fw_fopen' in names[:names.index(stock)]) == walks  # the marker walk writes its rules first


# What navigation.c asks of the open page

def py_key(artist, album):
    """album_key: FNV-1a of the artist, then of the album, each closed by a multiply (fnv's separator)."""
    return fnv1a(album, fnv1a(artist) * 16777619 % 2**32) * 16777619 % 2**32


FX_POOL = int(host.tools_build.need(re.search(r'^#define FX_POOL (\d+)', (ROOT/'patch/coverflow.h').read_text(), re.M), 'No FX_POOL')[1])
LD_SLOTS = int(host.tools_build.need(re.search(r'^#define LD_SLOTS (\d+)', (ROOT/'patch/coverflow.h').read_text(), re.M), 'No LD_SLOTS')[1])
LD_FREE, LD_WANT, LD_READ, LD_READY = range(4)  # coverflow.h's enum: a request's state


class Ld(C.Structure):
    _fields_ = [('key', C.c_uint), *((k, C.c_int) for k in 'album rank state ok'.split())]


class Fx(C.Structure):
    _fields_ = [('frame', C.c_void_p), ('tex', C.c_void_p), ('album', C.c_int * FX_POOL), ('art', C.c_void_p * FX_POOL),
                ('half', C.c_ubyte * FX_POOL),
                *((k, C.c_int) for k in 'c frac drawn style lead arch todo mode letters_at next prev halves'.split()),
                ('half_at', C.c_uint), ('half_ms', C.c_int), ('full_ms', C.c_int),
                ('ld', Ld * LD_SLOTS), ('stage', C.c_void_p), ('gate', C.c_uint * 8), ('loader', C.c_ulong),
                ('ld_on', C.c_int), ('ld_stop', C.c_int), ('paint_at', C.c_uint), ('more', C.c_void_p), ('no_more', C.c_int),
                ('blur', C.c_void_p), ('blurred', C.c_int)]


def deque_of(fw, recs):
    fw.mock('fw_deque_size', lambda *_: len(recs))
    fw.mock('fw_deque_at', lambda d, i, *_: recs[i].p if i < len(recs) else 0)


@pytest.mark.parametrize('short', [False, True])
def test_a_half_copy_is_spread_in_columns_or_replaced_by_the_full_cover(fw, short):
    rec = Rec('One', artist='Band')
    deque_of(fw, [rec])
    cf(fw).albums = 0x5000
    key = fw.fn('album_key', C.c_uint, C.c_void_p)(rec.p)
    data = bytes(rgba(80, 80, lambda x, y: (x, y, 7, 255)))
    disk = Card(fw, {art(key, '.half'): data[:-1] if short else data, art(key): b'jpg'})
    bitmap(fw, 1, 1, rgba(1, 1, lambda *_: (1, 2, 3, 255)))
    fx = fw.var('fx', Fx)
    tex = (C.c_uint * (ART * ART))()
    fx.tex = C.addressof(tex)
    fill = fw.fn('fx_fill', None, C.c_int, C.c_int, C.c_int)
    fill(0, 0, 1)
    assert fx.art[0] == fx.tex and fx.half[0] == (not short)
    assert (art(key, '.half') in disk.files) == (not short)
    if not short:
        assert not fw.calls('widget_load_image')
        for x, y in [(0, 0), (8, 12), (77, 30), (79, 79)]:
            for i in range(2):
                for j in range(2):
                    assert tex[(2 * x + i) * ART + 2 * y + j] == 0xff000007 | x << 16 | y << 8
        fill(0, 0, 0)  # at rest it needs the full texture
    assert not fx.half[0] and tex[0] == tex[-1] == 0xff010203
    assert len(fw.calls('widget_load_image')) == len(fw.calls('widget_unload_image')) == 1


def test_an_index_past_the_albums_gets_the_no_art_cover_and_reads_nothing(fw):
    """An action card's index (Sort, New Playlist), at rest and going by letters."""
    recs = [Rec(name, artist='Band') for name in ('One', 'Bare', 'Past')]
    deque_of(fw, recs)
    fw.mock('fw_deque_size', lambda *_: 2)  # two albums: a read past them would find the third's half copy
    cf(fw).albums = 0x5000
    key = fw.fn('album_key', C.c_uint, C.c_void_p)
    copy = bytes(rgba(80, 80, lambda *_: (1, 2, 3, 255)))
    Card(fw, {art(key(recs[0].p), '.half'): copy, art(key(recs[2].p), '.half'): copy})
    base = fw.fn('fx_base', C.c_int)()
    tex = (C.c_uint * ((base + 1) * ART * ART))()
    fx = fw.var('fx', Fx)
    fx.tex = C.addressof(tex)
    fill = fw.fn('fx_fill', None, C.c_int, C.c_int, C.c_int)
    for slot, a, half in ((0, 0, 1), (1, 1, 0), (2, 2, 0), (3, 2, 1)):
        fill(slot, a, half)
    no_art = fx.tex + base * ART * ART * 4
    assert list(fx.art[:4]) == [fx.tex, no_art, no_art, no_art] and list(fx.half[:4]) == [1, 0, 0, 0]
    assert not fw.calls('widget_load_image')


def test_a_failed_cover_loader_is_retried_only_on_the_next_trip_by_letters(fw):
    rec = Rec('One', artist='Band')
    deque_of(fw, [rec])
    cf(fw).albums = 0x5000
    fx = fw.var('fx', Fx)
    fw.mock('fw_pthread_create', lambda *_: 1)
    ask = fw.fn('ld_ask', None, C.c_void_p, C.c_int)
    want = (C.c_int * 1)(1)
    ask(want, 1)
    ask(want, 1)
    assert fx.ld_on < 0 and fx.stage and len(fw.calls('fw_pthread_create')) == 1
    fw.fn('fx_unletter', None, C.c_int)(0)
    assert not fx.ld_on and not fx.stage and not fw.calls('fw_pthread_join')
    fw.mock('fw_pthread_create', lambda *_: 0)
    fw.mock('fw_sem_post', lambda *_: 0)
    fw.mock('fw_pthread_join', lambda *_: 0)
    ask(want, 1)
    assert fx.ld_on == 1 and fx.stage and fx.ld[0].state == LD_WANT and fx.ld[0].album == 1
    assert len(fw.calls('fw_pthread_create')) == 2 and len(fw.calls('fw_sem_post')) == 1
    fw.fn('ld_quit', None)()
    assert len(fw.calls('fw_pthread_join')) == 1 and not fx.stage and not fx.ld_on
    assert all(slot.state == LD_FREE for slot in fx.ld)


@pytest.mark.parametrize('big', [0, 1])
def test_a_cover_loader_that_can_t_start_leaves_the_frame_to_read_the_half_copies(fw, big):
    """Going by letters: two a frame with Fast Navigation off; on, budgeted as half copies, not as decodes."""
    Config(fw, BIGLIBRARY=big)  # Fast Navigation
    recs = [Rec(name, artist='Band') for name in ('One', 'Two', 'Three')]
    deque_of(fw, recs)
    cf(fw).albums = 0x5000
    key = fw.fn('album_key', C.c_uint, C.c_void_p)
    files = {'/proc/meminfo': b'MemAvailable: 12000 kB\n'}  # no room for the letters' windows
    for i, rec in enumerate(recs, 1):
        files[art(key(rec.p))] = b'jpg'
        files[art(key(rec.p), '.half')] = bytes(rgba(80, 80, lambda x, y, i=i: (i, 0, 0, 255)))
    Card(fw, files)
    fw.mock('fw_pthread_create', lambda *_: 1)
    fw.mock('time_now_ms', lambda *_: 0)
    th, fx = fw.var('th', Th), fw.var('fx', Fx)
    th.on, th.jump, th.goal = 1, 1, 2  # going by letters, the row still on its way
    tex = (C.c_uint * ((fw.fn('fx_base', C.c_int)() + 1) * ART * ART))()
    fx.tex, fx.full_ms = C.addressof(tex), 50  # the last decode was slow
    ring = (C.c_void_p * (2 * CF_WIDE_REACH + 1))()
    window = fw.fn('coverflow_render__fx_window', None, C.c_int, C.c_int, C.c_void_p)

    def frame():
        window(0, 3, C.addressof(ring) + (CF_WIDE_REACH - CF_REACH) * C.sizeof(C.c_void_p))
        pixels = []
        for j in (0, 1, -1):
            p = ring[CF_WIDE_REACH + j]
            assert p
            pixels.append(C.c_uint.from_address(p).value)
        return pixels, fx.todo

    copies = [0xff010000, 0xff020000, 0xff030000]
    assert frame() == ((copies, 0) if big else ([*copies[:2], 0], 1))  # the placeholder's texels are 0
    assert frame() == (copies, 0)
    assert fx.ld_on == -1 and len(fw.calls('fw_pthread_create')) == 1 and not fw.calls('widget_load_image')
    fw.fn('ld_quit', None)()


def test_an_unwanted_half_copy_in_flight_finishes_before_its_slot_is_reused(fw):
    recs = [Rec(f'Album {i}', artist='Band') for i in range(4)]
    deque_of(fw, recs)
    cf(fw).albums = 0x5000
    fx = fw.var('fx', Fx)
    fx.ld_on = 1
    fw.mock('fw_sem_post', lambda *_: 0)
    ask = fw.fn('ld_ask', None, C.c_void_p, C.c_int)
    ask((C.c_int * 3)(1, 2, 3), 3)
    assert [(s.album, s.state, s.rank) for s in fx.ld[:3]] == [(i + 1, LD_WANT, i) for i in range(3)]
    fx.ld[0].state, fx.ld[1].state = LD_READ, LD_READY
    ask((C.c_int * 2)(3, 4), 2)
    assert fx.ld[0].state == LD_READ and fx.ld[0].album == 1
    assert fx.ld[1].state == LD_FREE and fx.ld[2].rank == 0
    assert [(s.album, s.rank) for s in fx.ld if s.state == LD_WANT] == [(3, 0), (4, 1)]
    fx.ld[0].state = LD_READY
    ask(None, 0)
    assert all(slot.state == LD_FREE for slot in fx.ld)
    assert len(fw.calls('fw_sem_post')) == 2


def test_a_half_copy_read_for_an_album_since_re_keyed_is_not_used_and_its_cover_is_asked_for_again(fw):
    """Refresh Cover Flow re-keys the albums while the loader reads: the copy is the old album's, so it is not drawn
    as the cover now at that index. Its slot is freed and fx.todo has the next frame ask again."""
    rec = Rec('One', artist='Band')
    deque_of(fw, [rec])
    cf(fw).albums = 0x5000
    key = fw.fn('album_key', C.c_uint, C.c_void_p)(rec.p)
    tex, stage = (C.c_uint * (ART * ART))(), (C.c_uint * (80 * 80))()
    fx = fw.var('fx', Fx)
    fx.tex, fx.stage = C.addressof(tex), C.addressof(stage)
    ld = fx.ld[0]
    ld.key, ld.album, ld.ok, ld.state = key + 1, 1, 1, LD_READY  # read whole, under the key the album had
    fw.fn('ld_take', None, C.c_int, C.c_int, C.c_int)(0, 0, 0)
    assert fx.todo == 1 and ld.state == LD_FREE
    assert not fx.art[0] and not fx.half[0]  # nothing spread into the pool's slot


def test_a_cover_that_won_t_decode_leaves_no_half_copy_of_its_empty_texture(fw):
    """The idle pass finds the album's cover and no half copy, and the decode fails: a copy of the blank texture would
    show black for the cover going by letters until Refresh Cover Flow, so nothing is written."""
    Config(fw, BIGLIBRARY=1)  # Fast Navigation
    recs = [Rec(str(i), artist='Band') for i in range(34)]
    deque_of(fw, recs)
    cf(fw).albums = 0x5000
    key = fw.fn('album_key', C.c_uint, C.c_void_p)
    done, bad = key(recs[0].p), key(recs[32].p)
    files = {art(done): b'jpg', art(done, '.half'): b'copy', art(bad): b'jpg'}
    card = Card(fw, files.copy())

    def spacious(path, fs, *_):  # 4 GB free of 4 GB: over Fast Navigation's reserve
        words = (C.c_uint * 32).from_address(fs)
        words[1], words[3], words[7] = 4096, 1 << 20, 1 << 20
    fw.mock('fw_statfs', spacious)
    loads: list[str] = []
    fw.mock('widget_load_image', lambda owner, url, *_: loads.append(C.string_at(url).decode()) or 1)  # refused
    fx = fw.var('fx', Fx)
    fx.tex = 1  # the page's textures are open
    now = 0
    fw.mock('time_now_ms', lambda *_: now)
    step = fw.fn('coverflow_halves', None)
    step()
    assert not loads and fx.halves == 32  # one copy already made and 31 absent covers exhaust this pass
    step()
    assert loads == ['file://' + art(bad)] and fx.halves == 33
    now = 100
    step()
    assert fx.halves == 33  # even a failed decode at time zero leaves a gap, counted from 1
    now += 1
    step()
    assert fx.halves == 34 and card.files == files  # no .half or .half.tmp for the bad cover


def test_switching_cover_flow_blur_redraws_a_settled_shelf_without_a_swipe(fw):
    settings = Config(fw, BLUR_0_=2)
    shelf = Shelf(fw, n=1, index=0, scoped=0)
    cf(fw).page, cf(fw).albums = 0x7000, 0x5000
    rec = Rec('One', artist='Band')
    deque_of(fw, [rec])
    path = art(fw.fn('album_key', C.c_uint, C.c_void_p)(rec.p))
    Files(fw, {path: b'cover', '/proc/meminfo': b'MemAvailable: 64000 kB\n'})
    images = Bitmaps(fw, {'file://' + path: (16, 16, rgba(16, 16, lambda x, y: (0, 64, 230, 255)))})
    fw.fn('cf_restyle', None)()
    assert fw.fn('fx_open', C.c_int)()
    fx, canvas = fw.var('fx', Fx), Canvas(fw)
    paint = fw.fn('coverflow_paint', None, C.c_void_p, C.c_void_p)
    paint(shelf.p, canvas.p)
    assert fx.drawn and fx.blurred == 1
    reads = images.reads
    paint(shelf.p, canvas.p)
    assert images.reads == reads
    settings.values[b'BLUR_0_'] = b'0'
    fw.fn('theme_blur_load', None, C.c_void_p, C.c_void_p)(None, None)
    paint(shelf.p, canvas.p)
    assert fx.drawn and not fx.blurred
    fw.fn('fx_close', None)()


def test_the_track_panel_stands_on_the_plain_page_and_the_blur_returns_with_the_shelf(fw):
    """Classic's track panel stands on the plain page, as its status bar does: the shelf drawn for the turn has no
    blur, and the next paint of the settled shelf brings it back."""
    Config(fw, BLUR_0_=2)
    shelf = Shelf(fw, n=1, index=0, scoped=0)
    cf(fw).page, cf(fw).albums = 0x7000, 0x5000
    rec = Rec('One', artist='Band')
    deque_of(fw, [rec])
    path = art(fw.fn('album_key', C.c_uint, C.c_void_p)(rec.p))
    Files(fw, {path: b'cover', '/proc/meminfo': b'MemAvailable: 64000 kB\n'})
    images = Bitmaps(fw, {'file://' + path: (16, 16, rgba(16, 16, lambda x, y: (0, 64, 230, 255)))})
    fw.fn('cf_restyle', None)()
    assert fw.fn('fx_open', C.c_int)()
    fx, canvas = fw.var('fx', Fx), Canvas(fw)
    paint = fw.fn('coverflow_paint', None, C.c_void_p, C.c_void_p)
    paint(shelf.p, canvas.p)
    blurred = pixels_of(images, fx.frame)[4]
    fw.var('fl', Flip).panel = 0x6000  # the track panel stands
    fw.fn('flip_sides', None)()
    rows = pixels_of(images, fx.frame)
    assert rows[0] == rows[4] == rows[8] != blurred and fx.blurred == 1
    fw.var('fl', Flip).panel = 0
    paint(shelf.p, canvas.p)
    assert pixels_of(images, fx.frame)[4] == blurred
    fw.fn('fx_close', None)()


def test_cover_flows_blur_follows_the_settled_album_and_the_bar_follows_the_blur(fw, st):
    """docs/internals.md: Cover Flow samples the centre cover when the shelf settles, and holds the last until then."""
    Config(fw, BLUR_0_=2)
    shelf = Shelf(fw, n=3, index=0, scoped=0)
    page = cf(fw).page = 0x7000
    cf(fw).albums = 0x5000
    recs = [Rec(name, artist='Band') for name in ('Red', 'Blue', 'None')]
    deque_of(fw, recs)
    paths = [art(fw.fn('album_key', C.c_uint, C.c_void_p)(rec.p)) for rec in recs]
    Files(fw, {**dict.fromkeys(paths[:2], b'cover'), '/proc/meminfo': b'MemAvailable: 64000 kB\n'})
    images = Bitmaps(fw, {'file://' + path: (16, 16, rgba(16, 16, lambda x, y, c=c: c))
                          for path, c in zip(paths, [(230, 0, 0, 255), (0, 0, 230, 255)])})
    fw.fn('cf_restyle', None)()
    assert fw.fn('fx_open', C.c_int)()
    fx, canvas, bar = fw.var('fx', Fx), Canvas(fw), fw.fn('bar_blur', C.c_void_p, C.c_void_p, C.c_void_p)
    repaint = st('bar_timer', C.c_uint)
    fw.mock('timer_add', lambda *_: 7)

    def paint(index, sliding=0):
        """Until the shelf's covers are in: the hue of the background, and whether the status bar is to be repainted."""
        shelf.set(0x78, index)
        struct.pack_into('<Q', shelf.raw, O['SLIDE_ANIMATOR'], sliding)
        repaint.value = 0
        for _ in range(4):
            fw.fn('coverflow_paint', None, C.c_void_p, C.c_void_p)(shelf.p, canvas.p)
        if not fx.blurred:
            assert not bar(page, None)
            return None, bool(repaint.value)
        assert bar(page, None) == fx.blur and not bar(0x7001, None)
        p = pixels_of(images, fx.blur)[150][150]
        return 'red' if p >> 16 & 255 > p & 255 else 'blue', bool(repaint.value)

    assert paint(0) == ('red', True) and paint(0) == ('red', False)
    assert paint(1, sliding=1) == ('red', False)
    assert paint(1) == ('blue', True)
    assert paint(2) == (None, True)
    assert paint(0) == ('red', True)
    cf(fw).screen = TRACKS
    assert not bar(page, None)
    fw.fn('fx_close', None)()


def test_playlist_art_refresh_only_drops_the_affected_cover_flow_blur(fw):
    shelf = Shelf(fw, n=2, scoped=PLAYLISTS)
    recs = [Rec('First'), Rec('Second')]
    for i, rec in enumerate(recs):
        struct.pack_into('<i', rec.raw, O['REC_DISC'], i + 10)
    deque_of(fw, recs)
    cf(fw).page, cf(fw).albums = 0x7000, 0x5000
    fx = fw.var('fx', Fx)
    fx.frame, fx.blurred, fx.drawn = 1, 2, 1
    fx.album[:2], fx.art[:2] = (1, 2), (10, 20)
    ready = fw.fn('coverflow__playlist_ready', None, C.c_int)
    ready(10)
    assert fx.blurred == 2 and fx.art[1] == 20 and not fx.drawn
    fx.drawn = 1
    ready(11)
    assert not fx.blurred and not fx.drawn and not fx.art[1] and shelf.p == cf(fw).slide


def test_the_live_album_is_the_centre_card_while_the_covers_show(fw):
    s = Shelf(fw, n=3, index=1, scoped=RATED_ALBUMS)  # the rated albums: two, then their Sort card
    recs = [Rec('A'), Rec('B')]
    deque_of(fw, recs)
    c = cf(fw)
    c.page, c.albums = 0x7000, 0x5000
    album = fw.fn('coverflow_album', C.c_void_p, C.c_void_p)
    assert album(0x7000) == recs[1].p
    assert album(0x7001) is None  # another page's
    s.set(0x78, 2)
    assert album(0x7000) is None  # the Sort card is no album
    s.set(0x78, 0)
    assert album(0x7000) == recs[0].p
    c.timer = 9
    assert album(0x7000) is None  # a screen change is pending
    c.timer, c.screen = 0, TRACKS
    assert album(0x7000) is None
    c.screen, c.albums = COVERS, 0
    assert album(0x7000) is None


def test_the_track_list_and_its_scope_are_the_open_album_s(fw):
    recs = [Rec('Abbey', artist='Beatles'), Rec('Help', artist='Beatles')]
    deque_of(fw, recs)
    c = cf(fw)
    c.page, c.albums, c.tracks, c.album, c.screen = 0x7000, 0x5000, 0x5100, 1, TRACKS
    tracks, scope = fw.fn('coverflow_tracks', C.c_void_p, C.c_void_p), fw.fn('coverflow_scope', C.c_uint, C.c_void_p)
    assert tracks(0x7000) == 0x5100 and scope(0x7000) == py_key(b'Beatles', b'Help')
    c.album = 0
    assert scope(0x7000) == py_key(b'Beatles', b'Abbey')  # each album remembers its own track
    assert tracks(0x7001) is None and scope(0x7001) == 0
    c.screen = COVERS
    assert tracks(0x7000) is None and scope(0x7000) == 0


@pytest.mark.parametrize('remembered', [0, 2])
def test_artist_favourites_never_borrow_the_previous_albums_position(fw, remembered):
    c = cf(fw)
    c.page, c.albums, c.tracks, c.screen = 0x7000, 0x5000, 0x5100, TRACKS
    c.scoped, c.faving, c.album = ARTIST_ALBUMS, 1, remembered
    fw.mock('fw_deque_size', lambda *_: 2)
    rec = Rec('Help', artist='Beatles')
    fw.mock('fw_deque_at', lambda *_: rec.p)
    assert fw.fn('coverflow_scope', C.c_uint, C.c_void_p)(c.page) == 0
    assert not fw.calls('fw_deque_at')


def test_which_slide_menu_is_the_covers_and_which_stops_at_its_ends(fw):
    c = cf(fw)
    slide, bounded = fw.fn('coverflow_slide', C.c_int, C.c_void_p), fw.fn('coverflow_bounded', C.c_int, C.c_void_p)
    assert not slide(None) and not bounded(None)
    c.slide = 0x6000
    assert slide(0x6000) and not slide(0x6001) and not bounded(0x6000)  # the library's wrap round
    c.scoped = ARTIST_ALBUMS
    assert bounded(0x6000) and not bounded(0x6001)
    c.scoped = 2  # the rated albums wrap like the library's
    assert not bounded(0x6000)


def test_folder_cover_a_first_song_too_long_to_name_is_stock_s_song_alone(fw):
    g = api(fw)
    folder = b'/' + b'd' * 300
    first = b'a' * 246 + b'.mp3'  # fits the listing's 256, not the folder's 512 with it
    listing, tried = folder_rig(fw, [first])
    assert g.coverflow_folder_cover(folder + b'/z.mp3', b'/d', 1, 1) == 0
    assert listing.opens == [folder] and tried == [folder + b'/z.mp3']


class Query:
    """toolsQueryDbTable over rows (id, album, artist, track, album artist), each through the C's own callback as stock's
    sqlite3_exec runs it; album_row, stock's row maker, puts a record of the first four columns on the staging deque."""
    ROW = C.CFUNCTYPE(C.c_int, C.c_void_p, C.c_int, C.c_void_p, C.c_void_p)

    def __init__(self, fw, q, rows):
        self.made, self.sql, self.listed = [], [], None  # listed: the caller's list, which must be empty by the SQL
        staging = fw.var('fw_ctx_tools_pdeq_directory', C.c_void_p)

        def query(db, sql, cb, sort, *_):
            assert C.string_at(db) == b'/mnt/data/database.db' and not sort
            self.sql.append(C.string_at(sql).decode())
            assert self.listed is None or not q[self.listed]  # the split writes directly to the empty list
            for row in rows:
                v = (C.c_char_p * 5)(*[None if x is None else str(x).encode() for x in row])
                assert Query.ROW(cb)(0, 5, C.addressof(v), 0) == 0
            return len(rows)

        def album_row(a, n, v, c, *_):
            assert n == 4  # the album artist is the callback's own
            cols = (C.c_char_p * 4).from_address(v)
            self.made.append(Rec(cols[1], cols[3], id=int(cols[0] or 0)))
            q[staging.value].append(self.made[-1].p)
        fw.mock('toolsQueryDbTable', query)
        fw.mock('album_row', album_row)


def field(p, off):
    s = C.c_void_p.from_address(p + off).value
    return None if s is None else C.string_at(s).decode()


def test_split_makes_a_name_s_row_one_card_per_album_in_its_place(fw):
    """getAllAlbum groups by name alone; ALBUM_SQL's rows, the fifth column the album artist, tell its albums apart."""
    q = Deques(fw)
    hits, abbey, lost, unknown = Rec('Hits', '/m/H1/1.flac', id=1), Rec('Abbey', '/m/A/1.flac', id=3), \
        Rec('Lost', '/m/L/1.flac', id=9), Rec('Unknown Album', id=-1)
    names, listed = q.new([hits.p, abbey.p, lost.p, unknown.p]), q.new()
    staging = fw.var('fw_ctx_tools_pdeq_directory', C.c_void_p)
    staging.value = 0x4321
    query = Query(fw, q, [(1, 'Hits', 'A', '/m/H1/1.flac', 'Various'), (2, 'hits', 'A', '/m/H2/1.flac', 'Other'),
                          (4, 'Hits', 'A', '/m/H3/1.flac', 'various'), (3, 'Abbey', 'B', '/m/A/1.flac', ''),
                          (5, 'Zed', 'Z', '/m/Z/1.flac', None)])
    query.listed = listed
    fw.fn('coverflow_split', None, C.c_void_p, C.c_void_p, C.c_int)(names, listed, 0)
    assert q[names] == [hits.p, abbey.p, lost.p, unknown.p]
    assert not fw.calls('fw_deque_init_copy') and not fw.calls('fw_deque_assign')
    got = [(field(p, 0x14), field(p, 0x24)) for p in q[listed]]
    assert got == [('Hits', 'Various'), ('hits', 'Other'), ('Abbey', ''), ('Lost', None), ('Unknown Album', None)]
    assert q[listed][2] == query.made[3].p and q[listed][3] == lost.p  # the query's row; a name it missed stays
    assert query.sql[0].startswith('select id,album,songer,') and ' order by ' not in query.sql[0]
    assert staging.value == 0x4321  # the staging pointer leaves no trace
    assert set(q.lists) == {names, listed}  # only the borrowed names and the destination


@pytest.mark.parametrize('on', [0, 1])
def test_hide_duplicate_albums_keeps_the_first_card_of_a_name_and_artist(fw, on):
    """album_cmp keeps a name's albums in other folders apart, each a card; on (CFDUPALBUMS), a card named as one before
    it by the same artist, ASCII case aside, goes: the first stays where it was."""
    Config(fw, CFDUPALBUMS=str(on))
    q = Deques(fw)
    albums = [(1, 'Abbey', 'Beatles', '/m/A/1.flac'), (2, 'abbey', 'BEATLES', '/m/B/1.mp3'), (3, 'Abbey', 'Other', '/m/C/1.flac'),
              (4, 'Help', 'Beatles', '/m/H/1.flac'), (5, 'Abbey', 'Beatles', '/m/D/1.flac')]
    made = [Rec(a, p, artist=s, id=i) for i, a, s, p in albums]
    listed = q.new([rec.p for rec in made])
    Query(fw, q, [(i, a, s, p, None) for i, a, s, p in albums])
    staging = fw.var('fw_ctx_tools_pdeq_directory', C.c_void_p)

    def album_row(a, n, v, c, *_):  # with the artist, which Query's rows leave out
        cols = (C.c_char_p * 4).from_address(v)
        made.append(Rec(cols[1], cols[3], artist=cols[2], id=int(cols[0] or 0)))
        q[staging.value].append(made[-1].p)
    fw.mock('album_row', album_row)
    music = fw.fn('music_albums', C.c_void_p, C.c_void_p, C.c_int)(listed, 0)
    out = fw.fn('album_copies', C.c_void_p, C.c_void_p)(music)
    paths = [field(p, 0x0c) for p in q[out]]
    assert paths == (['/m/A/1.flac', '/m/C/1.flac', '/m/H/1.flac'] if on else [x[3] for x in albums])
    assert set(q.lists) == {music} and music == out  # no replacement list, even with duplicates


def test_filtering_a_unique_list_leaves_the_original_records_in_place(fw):
    Config(fw, CFDUPALBUMS='1')
    q = Deques(fw)
    recs = [Rec('A', '/m/A/1.flac'), Rec('B', '/m/B/1.flac'), Rec('a', '/m/A/2.flac')]
    albums = q.new([recs[0].p, recs[1].p])
    tracks = q.new([recs[0].p, recs[2].p])
    assert fw.fn('album_copies', C.c_void_p, C.c_void_p)(albums) == albums
    assert fw.fn('album_only', C.c_int, C.c_void_p, C.c_void_p, C.c_int)(tracks, recs[2].p, 1) == 1
    assert not fw.calls('fw__create_deque') and not fw.calls('fw_deque_assign')


def test_song_order_looks_up_only_moved_rows_once_per_slot(fw):
    q = Rows(fw)
    recs = [Rec('A', f'/m/A/{i}.flac') for i in range(7)]
    tracks = q.rows(r.p for r in recs)
    before = [C.string_at(r, O['REC_SIZE']) for r in q[tracks]]
    to = (C.c_uint * 7)(4, 2, 7, 5, 1, 3, 6)
    fw.fn('songs_order', None, C.c_void_p, C.POINTER(C.c_uint), C.c_uint)(tracks, to, len(to))
    assert [C.string_at(r, O['REC_SIZE']) for r in q[tracks]] == [before[i] for i in (4, 1, 5, 0, 3, 6, 2)]
    assert sorted(args[1] for _, args in fw.calls('fw_deque_at')) == [0, 2, 3, 4, 5, 6]


@pytest.mark.parametrize('sequence', [(0, 1, 2), (2, 1, 0, 4, 3), (*range(1, 32), 0), (4, 1, 5, 0, 3, 6, 2)])
def test_track_sort_moves_whole_rows_using_only_the_original_lookups(fw, sequence):
    q = Rows(fw)
    recs = [Rec('A', f'/m/A/{i:02}.flac', id=i) for i in sequence]
    tracks = q.rows(r.p for r in recs)
    original = {i: C.string_at(r, O['REC_SIZE']) for i, r in zip(sequence, q[tracks])}
    order = fw.fn('album_tracks_in_order', C.c_void_p, C.c_void_p, C.c_void_p)
    assert order(tracks, q[tracks][0]) == tracks
    assert [C.string_at(r, O['REC_SIZE']) for r in q[tracks]] == [original[i] for i in sorted(sequence)]
    assert [args[1] for _, args in fw.calls('fw_deque_at')] == list(range(len(sequence)))


def test_order_album_tracks_borrows_a_row_from_the_same_list_and_never_copies_it(fw):
    q = Rows(fw)
    recs = [Rec('B', '/m/B/1.flac'), Rec('A', '/m/A/2.flac'), Rec('A', '/m/A/1.flac'), Rec('B', '/m/B/2.flac')]
    tracks = q.rows(r.p for r in recs)
    order = fw.fn('album_tracks_in_order', C.c_void_p, C.c_void_p, C.c_void_p)
    assert order(tracks, q[tracks][2]) == tracks
    assert [field(r, 0x0c) for r in q[tracks]] == ['/m/A/1.flac', '/m/A/2.flac']
    assert q.peak == 4 and q.live() == 2 and not fw.calls('fw__create_deque')


def test_album_only_keeps_the_album_s_tracks_in_order_and_where_the_track_went(fw):
    q = Rows(fw)
    recs = [Rec('A', '/m/A/1.flac'), Rec('B', '/m/B/1.flac'), Rec('a', '/m/A/2.flac'), Rec('A', '/m/X/1.flac'),
            Rec('A', '/m/A/3.flac')]
    listed = q.rows(r.p for r in recs)
    only = fw.fn('album_only', C.c_int, C.c_void_p, C.c_void_p, C.c_int)
    assert only(listed, q[listed][2], 2) == 1
    assert [field(r, 0x0c) for r in q[listed]] == ['/m/A/1.flac', '/m/A/2.flac', '/m/A/3.flac']
    assert q.peak == 5 and q.live() == 3 and not fw.calls('fw_deque_assign')
    other = q.new([recs[1].p, recs[3].p])
    assert only(other, recs[0].p, 1) == 1 and q[other] == [recs[1].p, recs[3].p]  # none of it: untouched
    assert len(q.lists) == 2


def test_album_only_keeps_the_unknown_album_card_s_songs_and_the_resumed_one(fw):
    """Stock's resume finds every untagged song (getMusicByAlbum(NULL), without MUSIC_WHERE): the card's are kept,
    spoken and scoped-out ones are not, unless one is what was playing."""
    Files(fw, {'/mnt/data/q2-library-scope': b'0/mnt/mmc/Hidden\n'})
    fw.mock('tk_str_start_with', lambda s, prefix, *_: C.string_at(s).startswith(C.string_at(prefix)))
    q = Rows(fw)
    recs = [Rec(path='/mnt/mmc/Loose A/x.flac'), Rec(path='/mnt/mmc/Podcasts/Show/1.mp3'),
            Rec(path='/mnt/mmc/Hidden/h.flac'), Rec(path='/mnt/mmc/Loose B/y.flac'), Rec(path='/mnt/mmc/Loose/b.m4b'),
            Rec(path='/mnt/mmc/audiobooks/Book/1.mp3'), Rec('A', '/mnt/mmc/A/1.flac')]
    only = fw.fn('album_only', C.c_int, C.c_void_p, C.c_void_p, C.c_int)
    for i, kept in ((3, [0, 3]), (1, [0, 1, 3]), (2, [0, 2, 3]), (4, [0, 3, 4])):
        listed = q.rows(r.p for r in recs)
        assert only(listed, q[listed][i], i) == kept.index(i)
        assert [field(r, 0x0c) for r in q[listed]] == [field(recs[k].p, 0x0c) for k in kept]


@pytest.fixture(scope='module')
def style(library):
    """cf_style_t's field offsets in this build."""
    return host.offsets(library.parent/'coverflow.o', 'cf_style_t')


def test_a_far_cover_s_pose_holds_for_a_wide_spacing(fw, style):
    """xs and zs as far as the theme's range takes them: a cover 22 out (entry_window's) stays exact, no wrap."""
    g = api(fw)
    cfs = C.addressof(fw.var('cfs', C.c_char))
    x1, z1 = (C.c_short.from_address(cfs + style[f]).value for f in ('x1', 'z1'))
    for f in ('xs', 'zs'):
        C.c_short.from_address(cfs + style[f]).value = 799
    p = pose(g, 22 * ONE)
    assert (p.xc, p.zc) == (16 * (x1 + 21 * 799), 16 * (z1 + 21 * 799))


def test_without_a_third_cover_the_second_fades_out_over_the_next_step(fw, style):
    g = api(fw)
    third = C.c_short.from_address(C.addressof(fw.var('cfs', C.c_char)) + style['third'])
    second = pose(g, 2 * ONE).bright
    assert third.value and pose(g, 3 * ONE).bright == second  # the theme's: the third stays
    third.value = 0
    assert pose(g, 2 * ONE).bright == second
    assert pose(g, 5 * ONE // 2).bright == second // 2
    assert pose(g, 3 * ONE).bright == 0 and pose(g, 4 * ONE).bright == 0
    last = second
    for t in range(2 * ONE, 3 * ONE, 999):
        b = pose(g, t).bright
        assert b <= last
        last = b


@pytest.mark.parametrize('scoped', (ARTIST_ALBUMS, 0))
def test_an_artist_s_shelf_shows_no_cover_past_its_ends(fw, scoped):
    t = themed(fw, MINIMAL)
    frame = C.create_string_buffer(0x40)
    fw.mock('bitmap_create_ex', lambda *_: C.addressof(frame))
    fw.mock('widget_load_image', lambda *_: 1)  # nothing decodes: the placeholder
    n = 3
    deque_of(fw, [Rec() for _ in range(n)])
    c = cf(fw)
    c.albums, c.slide, c.scoped = 0x5000, 0x6000, scoped
    fw.fn('cf_restyle', None)()
    assert fw.fn('fx_open', C.c_int)() == 1
    wide = (C.c_void_p * (2 * CF_WIDE_REACH + 1))()  # the callers' window, ring[0] CF_REACH slots left of its centre
    ring = C.addressof(wide) + (CF_WIDE_REACH - CF_REACH) * C.sizeof(C.c_void_p)
    fw.fn('coverflow_render__fx_ring', None, C.c_int, C.c_int, C.c_void_p)(0, n, ring)
    reach = CF_WIDE_REACH if t['cf.thumb'] else CF_REACH  # a thumb theme's row reaches further
    js = range(-CF_WIDE_REACH, CF_WIDE_REACH + 1)  # each slot's place from the centre album, the first
    # an artist's shelf: its three albums alone; the library's small shelf repeats round its wrap
    assert [int(bool(p)) for p in wide] == [int(abs(j) <= reach and (not scoped or 0 <= j < n)) for j in js]
    fw.fn('fx_close', None)()


# Next or a track's end moves the queue to another album: covers resting on its last one follow it, a few albums at a
# tap's glide, farther at once (TAIL_GLIDE 4); covers turned to another album, or moving, are left alone.
@pytest.mark.parametrize('centre, offset, to, want', [(0, 0, 2, [-220]), (0, 0, 5, []), (1, 0, 2, []), (0, 20, 2, [])])
def test_the_covers_follow_the_queue_s_album_from_its_last_alone(fw, mcl, centre, offset, to, want):
    q = Deques(fw)
    albums = [Rec(a, path=f'/m/{a}/1.flac') for a in 'ABCDEF']
    s = Shelf(fw, n=len(albums) + 1, index=centre, offset=offset, scoped=0)
    c = cf(fw)
    c.albums = q.new([r.p for r in albums])
    fw.var('fw_ctx_mcl_pdeqplaylist', C.c_void_p).value = q.new([albums[0].p, albums[to].p])
    tail = fw.fn('coverflow_tail', None)
    tail()  # first sight: album A, nothing to follow from
    assert not s.goals and not fw.calls('slide_menu_set_value')
    mcl.pos = 1
    tail()
    assert s.goals == want
    moved = [a[1] for _, a in fw.calls('slide_menu_set_value')]
    assert moved == ([to] if to > 4 and not centre and not offset else [])
    tail()  # the same song: nothing again
    assert s.goals == want and len(fw.calls('slide_menu_set_value')) == len(moved)


class Position(C.Structure):  # coverflow_position.c's position
    _fields_ = [('parent', C.c_void_p), ('slide', C.c_void_p), ('pos', C.c_float), ('x', C.c_int), ('r', C.c_int * 4),
                ('dirty', C.c_int), ('moved', C.c_uint), ('timer', C.c_uint), ('alpha', C.c_uint), ('held', C.c_int),
                ('album', C.c_int), ('finger', C.c_int)]


# A finger scrubbing the position bar holds the covers as a finger on them does: the queue's next album waits for the lift.
def test_the_covers_wait_for_a_scrub_s_lift_to_follow_the_queue(fw, mcl):
    q = Deques(fw)
    albums = [Rec(a, path=f'/m/{a}/1.flac') for a in 'ABCDEF']
    s = Shelf(fw, n=len(albums) + 1, index=0, scoped=0)
    cf(fw).albums = q.new([r.p for r in albums])
    fw.var('fw_ctx_mcl_pdeqplaylist', C.c_void_p).value = q.new([albums[0].p, albums[2].p])
    tail, position = fw.fn('coverflow_tail', None), fw.var('coverflow_position__position', Position)
    tail()  # first sight: album A
    mcl.pos = 1
    position.held = 1
    tail()
    assert not s.goals
    position.held = 0
    tail()
    assert s.goals == [-220]


# None of these positions gives the covers an album to follow from when the queue reaches C.
@pytest.mark.parametrize('pos, tag', [(3, 'B'), (1, None), (1, ''), (1, 'Z')],
                         ids=['past the end', 'no album tag', 'empty album tag', 'album off the shelf'])
def test_the_covers_stay_when_the_queue_has_no_album_on_the_shelf(fw, mcl, pos, tag):
    q = Deques(fw)
    albums = [Rec(a, path=f'/m/{a}/1.flac') for a in 'ABC']
    albums.append(Rec(path='/m/U/1.flac'))  # album_cmp would match an untagged song in this folder
    other = Rec(tag, path='/m/U/2.flac')
    s = Shelf(fw, n=len(albums) + 1, index=0, scoped=0)
    cf(fw).albums = q.new([r.p for r in albums])
    fw.var('fw_ctx_mcl_pdeqplaylist', C.c_void_p).value = q.new([albums[0].p, other.p, albums[2].p])
    tail = fw.fn('coverflow_tail', None)
    tail()  # first sight: album A
    mcl.pos = pos
    tail()
    assert not s.goals and not fw.calls('slide_menu_set_value')
    mcl.pos = 2
    tail()  # album C
    assert not s.goals and not fw.calls('slide_menu_set_value')


# Covers still in a glide (an animator stands) are left alone, whether the queue's album is near or far.
@pytest.mark.parametrize('to', [2, 5])
def test_the_covers_leave_a_glide_in_flight_alone_when_the_queue_moves(fw, mcl, to):
    q = Deques(fw)
    albums = [Rec(a, path=f'/m/{a}/1.flac') for a in 'ABCDEF']
    s = Shelf(fw, n=len(albums) + 1, index=0, scoped=0)
    cf(fw).albums = q.new([r.p for r in albums])
    fw.var('fw_ctx_mcl_pdeqplaylist', C.c_void_p).value = q.new([albums[0].p, albums[to].p])
    tail = fw.fn('coverflow_tail', None)
    tail()  # first sight: album A
    animator = C.c_void_p.from_address(s.p + O['SLIDE_ANIMATOR'])
    animator.value = C.addressof(s.anim)
    mcl.pos = 1
    tail()
    assert animator.value == C.addressof(s.anim) and not s.goals and not fw.calls('slide_menu_set_value')
    animator.value = None
    tail()  # settling doesn't replay the change that happened during the glide
    assert not s.goals and not fw.calls('slide_menu_set_value')


# The same glides back along the row: an album up to TAIL_GLIDE earlier is a near glide the other way, farther at once.
@pytest.mark.parametrize('to, want, jumped', [(1, [440], []), (0, [], [0])])
def test_the_covers_follow_the_queue_s_album_back_along_the_row(fw, mcl, to, want, jumped):
    q = Deques(fw)
    albums = [Rec(a, path=f'/m/{a}/1.flac') for a in 'ABCDEF']
    s = Shelf(fw, n=len(albums) + 1, index=5, scoped=0)
    cf(fw).albums = q.new([r.p for r in albums])
    fw.var('fw_ctx_mcl_pdeqplaylist', C.c_void_p).value = q.new([albums[5].p, albums[to].p])
    tail = fw.fn('coverflow_tail', None)
    tail()  # first sight: album F
    mcl.pos = 1
    tail()
    assert s.goals == want
    assert [a[1] for _, a in fw.calls('slide_menu_set_value')] == jumped


# A scoped list, the album's track panel and the thumb wheel keep the covers where they are: the queue's change is not
# taken meanwhile, so the covers follow it once they end.
@pytest.mark.parametrize('hold', ['artist albums', 'playlists', 'track panel', 'thumb wheel'])
def test_the_covers_wait_for_a_scoped_list_the_panel_or_the_thumb_wheel_to_follow_the_queue(fw, mcl, hold):
    q = Deques(fw)
    albums = [Rec(a, path=f'/m/{a}/1.flac') for a in 'ABCDEF']
    s = Shelf(fw, n=len(albums) + 1, index=0, scoped=0)
    cf(fw).albums = q.new([r.p for r in albums])
    fw.var('fw_ctx_mcl_pdeqplaylist', C.c_void_p).value = q.new([albums[0].p, albums[2].p])
    held = {'artist albums': (cf(fw), 'scoped', ARTIST_ALBUMS),
            'playlists': (cf(fw), 'scoped', PLAYLISTS),
            'track panel': (fw.var('fl', Flip), 'panel', 0x6000),
            'thumb wheel': (fw.var('th', Th), 'on', 1)}
    owner, field, on = held[hold]
    tail = fw.fn('coverflow_tail', None)
    tail()  # first sight: album A
    setattr(owner, field, on)
    mcl.pos = 1
    tail()
    assert not s.goals and not fw.calls('slide_menu_set_value')
    setattr(owner, field, 0)
    tail()
    assert s.goals == [-220]


def test_a_tap_in_the_flat_fallback_opens_the_centre_cover_alone(fw):
    s = Shelf(fw, n=4, index=1, scoped=0)
    deque_of(fw, [Rec(), Rec(), Rec()])
    c = cf(fw)
    c.albums = 0x5000
    timers = []
    fw.mock('timer_add', lambda fn, ctx, ms, *_: timers.append((fn, ms)) or 5)

    def tap(x, y):
        c.timer = 0
        timers.clear()
        s.g.touch(None, event(DOWN, x, y, t=1))
        s.g.touch(None, event(UP, x, y, t=2))
        return timers
    opens = [(C.cast(fw.lib.coverflow__to_tracks, C.c_void_p).value, 0)]
    assert tap(CX, 50) == opens and c.album == 1 and c.timer == 5
    assert tap(CX - 79, 0) == opens and tap(CX + 79, ART - 1) == opens
    assert not tap(CX + 80, 50) and not tap(CX, ART) and not tap(CX - 120, 50)  # no side cover to aim at
    s.set(0x94, 20)  # moving: the centre cover settles rather than opens
    assert not tap(CX, 50) and s.goals == [0]


# Stock's widgets, for the pages and Home

THEMES = host.tools_theme.builtins()
MINIMAL, CLASSIC, MODERN = range(3)
EVT_CLICK, EVT_WINDOW_FOREGROUND = O['EVT_CLICK'], O['EVT_WINDOW_FOREGROUND']
PANE_NOW, PANE_LIBRARY, PANE_SHUFFLE, PANE_COVERFLOW, PANE_FOLDER, PANE_GAMES, PANE_ROCKBOX, PANE_STREAM, PANE_SETTINGS, \
    PANE_SERVICE, PANE_SLEEP = range(11)
SPLIT_W, BACK_W = 187, 294


def themed(fw, theme, **keys):
    """config.ini's [IPOD] keys as navigation.c reads them at its first theme(): Theme, and any others."""
    Config(fw, THEME=theme, **keys)
    fw.mock('fw___xstat', lambda *_: -1)  # no Rockbox on the card
    fw.mock('tk_str_start_with', lambda s, prefix, *_: C.string_at(s).startswith(C.string_at(prefix)))
    return THEMES[theme]


def address(fw, name):
    return C.cast(getattr(fw.lib, name), C.c_void_p).value


def rect(p):
    return tuple((C.c_int * 4).from_address(p))


class Widget:
    def __init__(self, kind, parent, name=''):
        self.type, self.parent, self.name, self.kids = kind, parent, name, []
        self.text, self.image, self.style, self.visible, self.sensitive = None, '', '', 1, 1
        self.props, self.on = {}, []


class Ui:
    """Stock's widgets: each a zeroed block of the C's own heap (its box at W_X to W_H, its parent at W_PARENT, a
    slide_menu's fields), its tree, name, text, image, properties and handlers here; the timers, the window manager's
    windows and top one, what was invalidated and the animators made."""
    HANDLER = C.CFUNCTYPE(C.c_int, C.c_void_p, C.c_void_p)
    TIMER = C.CFUNCTYPE(C.c_int, C.c_void_p)

    def __init__(self, fw):
        self.fw, self.w, self.cstrs, self.keep, self.timers, self.dirty, self.animators = fw, {}, {}, [], {}, [], []
        self.calloc = fw.fn('calloc', C.c_void_p, C.c_size_t, C.c_size_t)
        self.top = self.animating = self.ids = 0
        self.animate = True
        self.wm = self.make(0, 'window_manager')
        for name, kind in (('window_create', 'window'), ('image_create', 'image'), ('list_view_create', 'list_view'),
                           ('scroll_view_create', 'scroll_view'), ('list_item_create', 'list_item'),
                           ('hscroll_label_create', 'hscroll_label')):
            fw.mock(name, lambda parent, x, y, w, h, *_, k=kind: self.make(parent, k, x, y, w, h))
        fw.mock('widget_factory', lambda *_: 1)
        fw.mock('widget_factory_create_widget', lambda f, kind, parent, x, y, w, *_: self.make(parent, self.str(kind), x, y, w))
        for name, prop in (('widget_set_name', 'name'), ('widget_use_style', 'style'), ('image_base_set_image', 'image')):
            fw.mock(name, lambda w, s, *_, p=prop: setattr(self[w], p, self.str(s)))
        fw.mock('widget_set_text_utf8', lambda w, s, *_: setattr(self[w], 'text', self.str(s) if s else None))
        fw.mock('widget_get_text', lambda w, *_: self.wide(self[w].text))
        fw.mock('widget_get_text_utf8', self.text_utf8)
        fw.mock('widget_set_visible', lambda w, v, *_: setattr(self[w], 'visible', v))
        fw.mock('widget_get_visible', lambda w, *_: self[w].visible)
        fw.mock('widget_set_sensitive', lambda w, v, *_: setattr(self[w], 'sensitive', v))
        fw.mock('widget_on', lambda w, evt, fn, ctx, *_: self[w].on.append((evt, fn, ctx)) or len(self[w].on))
        fw.mock('widget_destroy_children', lambda w, *_: self.drop(self[w].kids[:]))
        fw.mock('widget_destroy', lambda w, *_: self.drop([w]))
        fw.mock('widget_count_children', lambda w, *_: len(self[w].kids))
        fw.mock('widget_get_child', lambda w, i, *_: self[w].kids[i] if i < len(self[w].kids) else 0)
        fw.mock('widget_move_resize', lambda w, x, y, ww, h, *_: self.box(w, x, y, ww, h))
        fw.mock('widget_get_prop_str', self.prop_str)
        fw.mock('widget_set_prop_str', lambda w, k, v, *_: self[w].props.__setitem__(self.str(k), self.str(v)))
        fw.mock('widget_set_prop_int', lambda w, k, v, *_: self[w].props.__setitem__(self.str(k), C.c_int(v).value))
        fw.mock('widget_get_prop_int', lambda w, k, d, *_: self[w].props.get(self.str(k), C.c_int(d).value))
        fw.mock('widget_lookup', lambda w, name, *_: self.lookup(w, self.str(name)))
        fw.mock('widget_lookup_by_type', lambda w, t, *_: next((k for k in self[w].kids if self[k].type == self.str(t)), 0))
        fw.mock('widget_get_type', lambda w, *_: self.cstr(self[w].type))
        fw.mock('widget_restack', lambda w, i, *_: self.restack(w, i))
        fw.mock('widget_invalidate_force', lambda w, r, *_: self.dirty.append((w, rect(r) if r else None)))
        fw.mock('timer_add', self.add_timer)
        fw.mock('timer_remove', lambda i, *_: self.timers.pop(i, None) and 0)
        fw.mock('window_manager', lambda *_: self.wm)
        fw.mock('window_manager_get_top_window', lambda *_: self.top)
        fw.mock('window_manager_is_animating', lambda *_: self.animating)
        fw.mock('widget_animator_prop_create', self.animator)

    def __getitem__(self, w):
        return self.w[w] if w in self.w else self.w.setdefault(0, Widget('none', 0))

    @staticmethod
    def str(s):
        return C.string_at(s).decode() if s else ''

    def cstr(self, s):
        return C.addressof(self.cstrs.setdefault(s, C.create_string_buffer(s.encode())))

    def wide(self, text):
        if text is None:
            return 0
        self.keep.append((C.c_uint * (len(text) + 1))(*map(ord, text)))
        return C.addressof(self.keep[-1])

    def text_utf8(self, w, out, size, *_):
        data = (self[w].text or '').encode()[:size - 1]
        C.memmove(out, data + b'\0', len(data) + 1)
        return 0

    def make(self, parent, kind, x=0, y=0, w=0, h=0, name=''):
        p = self.calloc(1, 0x200)
        self.w[p] = Widget(kind, parent, name)
        self.box(p, x, y, w, h)
        C.c_void_p.from_address(p + 0x48).value = parent or None  # W_PARENT
        if parent:
            self[parent].kids.append(p)
        return p

    def box(self, w, *xywh):
        if w in self.w:
            (C.c_int * 4).from_address(w)[:] = [C.c_int(v).value for v in xywh]

    def at(self, w):
        return rect(w)

    def drop(self, ws):
        for w in ws:
            if self[w].parent in self.w and w in self[self[w].parent].kids:
                self[self[w].parent].kids.remove(w)
            self.w.pop(w, None)

    def restack(self, w, i):
        kids = self[self[w].parent].kids
        kids.remove(w)
        kids.insert(i, w)

    def lookup(self, w, name):
        for k in self[w].kids if w else ():
            if self[k].name == name:
                return k
            found = self.lookup(k, name)
            if found:
                return found
        return 0

    def prop_str(self, w, k, d, *_):
        k = self.str(k)
        value = self[w].image if k == 'image' else self[w].name if k == 'name' else self[w].props.get(k)
        return self.cstr(value) if value is not None else d

    def add_timer(self, fn, ctx, ms, *_):
        self.ids += 1
        self.timers[self.ids] = (fn, ctx, ms)
        return self.ids

    def timer(self, fn):
        """The timer running fn: (its id, ms), or None."""
        return next(((i, ms) for i, (f, _, ms) in self.timers.items() if f == fn), None)

    def fire(self, i):
        fn, ctx, ms = self.timers.pop(i)
        r = Ui.TIMER(fn)(ctx)
        if r == 8:  # RET_REPEAT
            self.timers[i] = (fn, ctx, ms)
        return r

    def animator(self, w, ms, delay, easing, prop, *_):
        if not self.animate:
            return 0
        self.animators.append((w, ms, easing, self.str(prop)))
        return self.calloc(1, 0x80)

    def handlers(self, w, evt=EVT_CLICK):
        return [(fn, ctx) for e, fn, ctx in self[w].on if e == evt]

    def click(self, w, evt=EVT_CLICK, event=0):
        return [Ui.HANDLER(fn)(ctx, event) for fn, ctx in self.handlers(w, evt)]

    def named(self, name):
        return next(w for w, x in self.w.items() if x.name == name)

    def of(self, kind, parent=None):
        return [w for w, x in self.w.items() if x.type == kind and (parent is None or x.parent == parent)]


class Homes:
    """A Home window as the asset lays it out: the art, the main list's rows, the Settings, Library and Streaming lists
    (hidden, two rows each: a button with its label and icon), and Carousel's slide_menu and arrows."""
    ROWS = ('img_playing', 'img_library', 'img_cover_flow', 'img_folder', 'img_rockbox', 'img_pinned', 'img_services', 'img_settings')

    def __init__(self, ui, carousel=False, rockbox=False):
        self.ui = ui
        self.win = ui.make(ui.wm, 'window', 0, 30, 375, 290)
        self.art = ui.make(self.win, 'image', 0, 0, 375, 290, name='img_homeart')
        self.main = ui.make(self.win, 'list_view', 0, 0, 375, 290, name='list_view_home')
        self.view = ui.make(self.main, 'scroll_view', 0, 0, 375, 290)
        self.rows = {name: ui.make(self.view, 'image', 0, 70 * i, 375, 70, name=name) for i, name in enumerate(self.ROWS)}
        if rockbox:
            ui[self.rows['img_rockbox']].name = 'btn_rockbox'
            ui.make(self.rows['img_rockbox'], 'label', name='label_rockbox')
        self.lists = {}
        for k in ('homeset', 'homelib', 'homestream'):
            self.lists[k] = ui.make(self.win, 'list_view', 0, 0, 375, 290, name='list_view_' + k)
            ui[self.lists[k]].visible = 0
            view = ui.make(self.lists[k], 'scroll_view', 0, 0, 375, 290)
            for i in range(2):
                row = ui.make(view, 'view', 0, 60 * i, 375, 60)
                b = ui.make(row, 'button', 10, 60 * i, 355, 60)
                ui.make(b, 'hscroll_label', 80, 10, 200, 40)
                ui[ui.make(b, 'image', 10, 10, 50, 50)].image = ('stream_app', 'file:///mnt/mmc/apps/x/icon.png')[i]
        self.sets, self.lib, self.stream = self.lists['homeset'], self.lists['homelib'], self.lists['homestream']
        self.carousel = []
        if carousel:
            self.carousel = [ui.make(self.win, 'slide_menu', name='slide_menu'), ui.make(self.win, 'image', name='img_left'),
                             ui.make(self.win, 'image', name='img_right')]
            for name in ('img_cover_flow', 'img_rockbox', 'label_rockbox'):
                ui.make(self.carousel[0], 'image', name=name)
            for w in self.carousel:
                ui[w].visible = 0
        ui.top = self.win

    def open(self, fw, result=0):
        fw.mock('stock_home_trampoline', lambda *_: result)
        return fw.fn('coverflow_home', C.c_int, C.c_void_p, C.c_void_p)(self.win, 0)


def home_open(fw, theme=CLASSIC, carousel=False, rockbox=False, **keys):
    t = themed(fw, theme, **keys)
    ui = Ui(fw)
    h = Homes(ui, carousel, rockbox)
    h.open(fw)
    return t, ui, h, fw.var('coverflow_home__home', Home)


def test_home_binds_its_cards_and_lists_and_asks_the_pane_s_counts_after_boot(fw):
    themed(fw, CLASSIC)
    ui = Ui(fw)
    h = Homes(ui, carousel=True)
    assert h.open(fw, 5) == 5  # stock's answer
    home = fw.var('coverflow_home__home', Home)
    assert (home.win, home.art, home.list, home.sets, home.lib, home.stream) == (h.win, h.art, h.main, h.sets, h.lib, h.stream)
    assert list(home.carousel) == h.carousel
    assert not any(ui[w].sensitive for w in (h.art, h.sets, h.lib, h.stream))  # taps find the shown list's rows
    want = {'img_cover_flow': ('coverflow_open', 0), 'img_rockbox': ('home_shortcut_open', 0),
            'img_pinned': ('home_pinned_open', 0),
            'img_settings': ('coverflow_home__home_settings', 0), 'img_library': ('coverflow_home__home_library', h.win),
            'img_services': ('coverflow_home__home_streaming', h.win)}
    for row, (fn, ctx) in want.items():
        assert ui.handlers(h.rows[row]) == [(address(fw, fn), ctx)], row
    on_card = [ui.handlers(ui.lookup(h.carousel[0], n)) for n in ('img_cover_flow', 'img_rockbox')]
    assert on_card == [[(address(fw, 'coverflow_open'), 0)], [(address(fw, 'home_shortcut_open'), 0)]]
    # the Library list's Apps row after an App Store install or remove, then the pane's counts
    assert ui.handlers(h.win, EVT_WINDOW_FOREGROUND) == [(address(fw, 'addon_apps_sync'), h.win),
                                                          (address(fw, 'coverflow_home__home_foreground'), 0)]
    assert ui.timer(address(fw, 'coverflow_home__home_counts'))[1] > 0  # not in boot's first paints: later


def test_a_theme_without_the_pane_asks_no_counts(fw):
    _, ui, h, _ = home_open(fw, MINIMAL)
    assert ui.handlers(h.win, EVT_WINDOW_FOREGROUND) == [(address(fw, 'addon_apps_sync'), h.win)]  # the Library list's
    assert not ui.timer(address(fw, 'coverflow_home__home_counts'))


def test_settings_slides_in_over_the_list_and_return_slides_the_list_back(fw):
    t, ui, h, _ = home_open(fw)
    title, back = fw.fn('coverflow_home_title', C.c_char_p), fw.fn('coverflow_home_back', C.c_int, C.c_void_p)
    assert title() == b'' and not back(h.win)
    ui.box(h.sets, 50, 0, SPLIT_W, 290)  # a list still sliding goes to its rest first
    ui.click(h.rows['img_settings'])
    assert not ui[h.main].visible and not ui[h.main].sensitive and ui[h.sets].visible and ui[h.sets].sensitive
    assert ui.at(h.sets)[0] == SPLIT_W and ui.animators == [(h.sets, t['motion.swap.ms'], t['motion.swap.easing'], 'x')]
    assert ui[h.art].visible and title() == b'Settings'
    ui.click(h.rows['img_settings'])  # open already: nothing moves
    assert len(ui.animators) == 1
    assert not back(h.art)
    assert fw.fn('navigation__page_release', C.c_int, C.c_uint)(O['KEY_RETURN']) == 11  # STOP
    assert ui[h.main].visible and ui[h.main].sensitive and not ui[h.sets].visible and not ui[h.sets].sensitive
    assert ui.at(h.main)[0] == -SPLIT_W and ui.animators[-1][0] == h.main  # in from the left
    assert title() == b'' and not back(h.win)


def test_a_swap_with_no_animator_shows_the_list_in_place(fw):
    _, ui, h, _ = home_open(fw)
    ui.animate = False
    ui.click(h.rows['img_settings'])
    assert ui[h.sets].visible and ui.at(h.sets)[0] == 0


@pytest.mark.parametrize('bar', (False, True))
def test_a_hold_going_home_shows_the_main_list_at_once(fw, bar):
    _, ui, h, _ = home_open(fw)
    ui.click(h.rows['img_settings'])
    top = fw.fn('coverflow_home_top', None)
    over, first = ui.make(0, 'window'), []
    if bar:  # the bar, application_init's first window, under them all
        first = [ui.make(0, 'window')]
        fw.var('fw_ctx_system_bar', C.c_void_p).value = first[0]
    ui[ui.wm].kids[:] = first + [over, h.win]  # Home over another window: not the bottom one
    top()
    assert ui[h.sets].visible
    ui[ui.wm].kids[:] = first + [h.win, over]
    animated = len(ui.animators)
    top()
    assert ui[h.main].visible and ui[h.main].sensitive and not ui[h.sets].visible and len(ui.animators) == animated
    top()  # nothing open: nothing to do
    assert ui[h.main].visible


def test_home_owns_its_four_lists_rows(fw):
    themed(fw, CLASSIC)
    ui = Ui(fw)
    h = Homes(ui)
    owns = fw.fn('coverflow_home_owns', C.c_int, C.c_void_p)
    assert not owns(h.rows['img_library'])  # before Home's bind
    h.open(fw)
    for k, lst in h.lists.items():
        assert owns(ui[ui[lst].kids[0]].kids[0]), k
    assert owns(h.rows['img_library']) and owns(h.main) and not owns(h.art) and not owns(h.win) and not owns(None)


@pytest.fixture
def stock_bg():
    """Stock's background handlers library_rows and stream_rows call by address (LOCALMUSIC_BG, STREAM_BG): each a
    stand-in counting its calls. Unlike test_navigation's stock_stub and test_playback's Wheel, which run only in
    in_fork's child, these run in this process, so the gcov counts of the C they reach are kept (a forked child's
    are lost); the teardown after the yield puts the original bytes back whether or not the test passed."""
    counts, saved = (C.c_long * 2)(), []
    for k, name in enumerate(('LOCALMUSIC_BG', 'STREAM_BG')):
        at = O[name]
        claim(at)
        code = b'\x48\xb8' + struct.pack('<Q', C.addressof(counts) + 8 * k) + b'\x48\xff\x00\x31\xc0\xc3'  # ++*counter; return 0
        saved.append((at, C.string_at(at, len(code))))
        C.memmove(at, code, len(code))
    yield counts
    for at, data in saved:
        C.memmove(at, data, len(data))


def rows_of(ui, lst):
    return [ui[r].kids[0] for r in ui[ui[lst].kids[0]].kids]


def test_the_library_row_slides_its_rows_in_split_s_shape(fw, stock_bg):
    t, ui, h, _ = home_open(fw)
    ui.click(h.rows['img_library'])
    assert stock_bg[0] == 1  # library_rows filled it, as the page's constructor
    assert ui[h.lib].visible and not ui[h.main].visible and fw.fn('coverflow_home_title', C.c_char_p)() == b'Library'
    for b in rows_of(ui, h.lib):
        assert ui.at(b)[::2] == (0, SPLIT_W) and ui.at(b)[3] == 60  # Home's rows' width, their own height
        label = ui.of('hscroll_label', b)[0]
        assert ui.at(label)[0] == t['home_text_x'] and ui.at(label)[2] == SPLIT_W - t['home_text_x'] - t['home_label_end[0]']
    ui.click(h.rows['img_library'])
    assert stock_bg[0] == 1  # open already


@pytest.mark.parametrize('keys', ({'HOME': '1'}, {'HOMELIB': '0'}))
def test_the_library_row_opens_the_page_in_full_or_without_library_on_home(fw, stock_bg, keys):
    _, ui, h, _ = home_open(fw, **keys)
    fw.mock('on_home_music_onclick', lambda *_: 7)
    assert ui.click(h.rows['img_library']) == [7] and stock_bg[0] == 0 and not ui[h.lib].visible


def test_the_streaming_row_takes_home_s_row_height_and_decodes_the_build_s_icons(fw, stock_bg):
    _, ui, h, home = home_open(fw)
    home.kind, home.row = PANE_SERVICE, 0x1234
    loads = []
    fw.mock('widget_load_image', lambda owner, url, *_: loads.append((owner, C.string_at(url))) or 1)
    ui.click(h.rows['img_services'])
    assert stock_bg[1] == 1 and ui[h.stream].visible and fw.fn('coverflow_home_title', C.c_char_p)() == b'Streaming'
    assert home.kind == PANE_STREAM and not home.row  # the rows the pane read are rebuilt
    for b in rows_of(ui, h.stream):
        assert ui.at(b) == (0, 0, SPLIT_W, 70)  # the main list's row height
        assert ui.at(ui.of('hscroll_label', b)[0])[1::2] == (0, 70)
    assert loads == [(h.art, b'classic_light_stream_app')]  # a card app's own file waits for the pane
    ui.click(h.rows['img_services'])
    assert stock_bg[1] == 1


def test_the_streaming_row_opens_the_page_in_full(fw, stock_bg):
    _, ui, h, _ = home_open(fw, HOME='1')
    fw.mock('on_home_stream_onclick', lambda *_: 9)
    assert ui.click(h.rows['img_services']) == [9] and stock_bg[1] == 0


@pytest.mark.parametrize('pin, preview, kind', [('@apps', '1', PANE_NOW), ('@games', '1', PANE_GAMES), ('@games', '0', PANE_NOW)])
def test_empty_pinned_lists_keep_their_preview_instead_of_streaming_s(fw, stock_bg, pin, preview, kind):
    _, ui, h, home = home_open(fw, PINNED_APP=pin, ROWPREVIEW=preview)
    fw.mock('button_create', lambda parent, x, y, w, height, *_: ui.make(parent, 'button', x, y, w, height))
    ui[ui[h.stream].kids[0]].name = 'scroll_view_streamsset'
    ui.click(h.rows['img_pinned'])
    assert ui[h.stream].visible and len(rows_of(ui, h.stream)) == 1
    assert home.kind == kind and not home.row


@pytest.mark.parametrize('pin, title, names', [('@apps', b'Apps', ['Atlas', 'Zebra']), ('@games', b'Games', ['Blocks'])])
def test_pinned_lists_use_split_s_left_side_and_return_to_the_same_home(fw, stock_bg, pin, title, names):
    from test_addon import card
    _, ui, h, home = home_open(fw, PINNED_APP=pin)
    card(fw, zebra=b'name=Zebra\nrow=library\n', atlas=b'name=Atlas\nrow=library\n', blocks=b'name=Blocks\ngame=1\n',
         radio=b'name=Radio\n', server=b'name=Server\nrow=network\n', secret=b'name=Secret\nrow=library\nhidden=1\n')
    fw.mock('button_create', lambda parent, x, y, w, height, *_: ui.make(parent, 'button', x, y, w, height))
    view = ui[h.stream].kids[0]
    ui[view].name = 'scroll_view_streamsset'
    ui[view].props['_ringnav_index'] = 9
    top = fw.fn('coverflow_home_title', C.c_char_p)
    back = fw.fn('coverflow_home_back', C.c_int, C.c_void_p)
    for _ in range(2):
        ui.click(h.rows['img_pinned'])
        assert top() == title and ui[h.stream].visible and not ui[h.main].visible and ui[h.art].visible
        assert [ui[ui.of('hscroll_label', b)[0]].text for b in rows_of(ui, h.stream)] == names
        assert all(ui.at(b) == (0, 0, SPLIT_W, 70) for b in rows_of(ui, h.stream))
        assert ui[view].props['_ringnav_index'] == -1
        assert back(h.win) == 1 and ui[h.main].visible and not ui[h.stream].visible
    assert not stock_bg[1] and not fw.calls('stock_stream_trampoline')
    ui.click(h.rows['img_services'])
    assert top() == b'Streaming' and stock_bg[1] == 1 and not home.pin
    assert all(ui[ui.of('hscroll_label', b)[0]].text not in names for b in rows_of(ui, h.stream))


@pytest.mark.parametrize('home', ('0', '1', '2'))
@pytest.mark.parametrize('theme', (MINIMAL, CLASSIC, MODERN))
@pytest.mark.parametrize('shortcut, shown, label', (('0', 0, 'rockbox'), ('6', 1, 'Games'), ('11', 0, 'Playlists'),
                                                    ('12', 1, 'Rated Artists'), ('13', 1, 'Sleep Timer'),
                                                    ('14', 1, 'Playlists')))
def test_the_shortcut_row_sits_after_folder_unless_rockbox_is_missing_or_none(fw, theme, home, shortcut, shown, label):
    # None hides the row in every layout and theme; the carousel's card stays, naming the default as with no choice. A
    # card app not on the card hides it too, named by its id
    themed(fw, theme, SHORTCUT=shortcut, HOME=home)
    ui = Ui(fw)
    h = Homes(ui, carousel=True, rockbox=True)
    rockbox = h.rows['img_rockbox']
    ui.restack(rockbox, 0)
    h.open(fw)
    rows = ui[h.view].kids
    assert rows.index(rockbox) == (rows.index(h.rows['img_folder']) + 1 if shown else len(rows) - 1)  # else last
    assert [r for r in rows if r != rockbox] == [h.rows[n] for n in h.ROWS if n != 'img_rockbox']  # the others keep their order
    assert ui[rockbox].visible == shown and ui[rockbox].sensitive == shown
    assert ui[ui.named('label_rockbox')].text == label and ui[ui.lookup(h.carousel[0], 'label_rockbox')].text == label


# Home Screen → Show Streaming / Show Folder off: the row goes last, as Rockbox's does, and takes no taps; the
# others keep their order, Rockbox after Folder's place.
@pytest.mark.parametrize('folder, stream', ((0, 0), (1, 0), (0, 1), (1, 1)))
def test_hidden_folder_and_streaming_rows_go_last_and_take_no_taps(fw, folder, stream):
    themed(fw, CLASSIC, HOME='1', HIDEFOLDER=str(folder), HIDESTREAM=str(stream))
    ui = Ui(fw)
    h = Homes(ui, rockbox=True)
    ui[h.rows['img_folder']].name, ui[h.rows['img_services']].name = 'btn_folder', 'btn_stream'
    ui.restack(h.rows['img_folder'], 6)  # from anywhere: a row shown again goes back to its place
    h.open(fw)
    hidden = [h.rows[n] for n, off in (('img_folder', folder), ('img_services', stream)) if off]
    assert ui[h.view].kids == [h.rows[n] for n in h.ROWS if h.rows[n] not in hidden] + hidden
    for n in ('img_folder', 'img_services'):
        assert ui[h.rows[n]].visible == ui[h.rows[n]].sensitive == (h.rows[n] not in hidden)


@pytest.mark.parametrize('switch, row', [('POD_HIDE_FOLDER', 'img_folder'), ('POD_HIDE_STREAM', 'img_services')])
def test_show_folder_and_show_streaming_change_an_open_home_at_once(fw, switch, row):
    themed(fw, CLASSIC, HOME='1')
    ui = Ui(fw)
    h = Homes(ui, rockbox=True)
    ui[h.rows['img_folder']].name, ui[h.rows['img_services']].name = 'btn_folder', 'btn_stream'
    h.open(fw)
    whole = list(ui[h.view].kids)
    click, row = fw.fn('pod_click', C.c_int, C.c_void_p, C.c_void_p), h.rows[row]
    click(POD[switch], None)
    assert ui[h.view].kids == [w for w in whole if w != row] + [row] and not ui[row].visible and not ui[row].sensitive
    click(POD[switch], None)
    assert ui[h.view].kids == whole and ui[row].visible and ui[row].sensitive


# Now Playing's row shows only while a song is loaded (queue_loaded), as an iPod's: with none it goes last, as a hidden
# Folder does, and takes no taps; loaded, it is back first.
def now_playing_home(fw, loaded, home='1', theme=CLASSIC):
    themed(fw, theme, HOME=home)
    fw.var('fw_ctx_mcl_pdeqplaylist', C.c_void_p).value = Deques(fw).new([1]) if loaded else 0
    ui = Ui(fw)
    h = Homes(ui, rockbox=True)
    ui[h.rows['img_playing']].name = 'btn_playing'
    return ui, h


@pytest.mark.parametrize('home', ('0', '1'))
@pytest.mark.parametrize('loaded', (0, 1))
def test_now_playing_s_row_shows_only_while_a_song_is_loaded(fw, mcl, loaded, home):
    ui, h = now_playing_home(fw, loaded, home)
    row = h.rows['img_playing']
    ui.restack(row, 6)  # from anywhere: shown again, it goes back first
    h.open(fw)
    others = [h.rows[n] for n in h.ROWS if n != 'img_playing']
    assert ui[h.view].kids == ([row] + others if loaded else others + [row])
    assert ui[row].visible == ui[row].sensitive == loaded


@pytest.mark.parametrize('front', ['Home', 'a page over it'])
def test_homes_now_playing_row_follows_the_queue_as_the_bar_paints(fw, mcl, front):
    ui, h = now_playing_home(fw, 0)
    h.open(fw)
    row, queue = h.rows['img_playing'], fw.var('fw_ctx_mcl_pdeqplaylist', C.c_void_p)
    bar = ui.make(0, 'system_bar', 0, 0, 375, 30)
    for name, kind in (('img_bt', 'image'), ('img_wifi', 'image'), ('label_battery', 'label'), ('view_battery', 'view'),
                       ('img_battery', 'image')):
        ui.make(bar, kind, 0, 0, 20, 30, name=name)
    if front != 'Home':
        ui.top = ui.make(0, 'window', 0, 30, 375, 290, name='album_page')
    sync = fw.fn('bar_sync', None, C.c_void_p)
    for songs in ([1], [], [1]):
        queue.value = Deques(fw).new(songs) if songs else 0
        sync(bar)
        assert (ui[h.view].kids.index(row) == 0, ui[row].visible) == (bool(songs), bool(songs))


def test_carousel_s_now_playing_card_with_nothing_loaded_opens_nothing(fw, mcl):
    """ponytail: the card stays (docs/internals.md, Home: Carousel); its press, stock's on_backplay_click with class
    0xff, is refused: the window it made closes unbuilt and Home stays as it was."""
    themed(fw, CLASSIC, HOME='2')
    fw.var('fw_ctx_mcl_pdeqplaylist', C.c_void_p).value = 0
    ui = Ui(fw)
    h = Homes(ui, carousel=True)
    h.open(fw)
    before = [(w, ui[w].visible) for w in (h.main, *h.carousel)]
    closed = []
    fw.mock('window_close', lambda w, *_: closed.append(w) or 0)
    np = ui.make(0, 'window', 0, 30, 375, 290, name='playing_page')
    ctx = (C.c_int * 4)(0, 0, 0xff, 2)
    assert fw.fn('ringnav_playing', C.c_int, C.c_void_p, C.c_void_p)(np, C.addressof(ctx)) == 11  # STOP
    assert closed == [np] and [(w, ui[w].visible) for w in (h.main, *h.carousel)] == before
    assert all(ui[w].visible for w in h.carousel) and not fw.calls('stock_playing_trampoline')


@pytest.mark.parametrize('sel, after', ((0, 0), (3, 2), (-1, -1)))
def test_the_row_going_moves_the_selection_with_its_rows(fw, mcl, sel, after):
    # a live list: the count and the selection move with the row, so the wheel's ring and the row under the
    # selection stay (navigation.c's load would drop a selection whose count changed); on the row itself the
    # selection goes to the row that takes its place
    ui, h = now_playing_home(fw, 1)
    h.open(fw)
    ui[h.view].props.update({'_ringnav_count': 8, '_ringnav_index': sel})
    fw.var('fw_ctx_mcl_pdeqplaylist', C.c_void_p).value = 0
    fw.fn('coverflow_home_layout', None)()
    assert ui[h.view].props == {'_ringnav_count': 7, '_ringnav_index': after}
    assert ui[h.view].kids[-1] == h.rows['img_playing'] and not ui[h.rows['img_playing']].visible
    fw.var('fw_ctx_mcl_pdeqplaylist', C.c_void_p).value = Deques(fw).new([1])
    fw.fn('coverflow_home_layout', None)()  # loaded again: back first, the selection on the same row (Library)
    assert ui[h.view].props == {'_ringnav_count': 8, '_ringnav_index': after + 1 if after >= 0 else -1}
    assert ui[h.view].kids[0] == h.rows['img_playing'] and ui[h.rows['img_playing']].visible


def test_the_bar_s_pass_lays_home_out_again_only_when_a_song_loads_or_goes(fw, mcl):
    # bar_sync calls coverflow_home_sync at each bar paint, Home on screen or under a page: no poll of its own
    ui, h = now_playing_home(fw, 0)
    h.open(fw)
    sync, row = fw.fn('coverflow_home_sync', None), h.rows['img_playing']
    fw.var('fw_ctx_mcl_pdeqplaylist', C.c_void_p).value = Deques(fw).new([1])
    sync()
    assert ui[h.view].kids[0] == row and ui[row].visible
    fw.var('fw_log_n', C.c_int).value = 0
    sync()  # unchanged: nothing laid out
    assert not fw.calls('widget_restack')


@pytest.mark.parametrize('show, want', (('1', b'Q2 Pod'), ('0', b'')))
def test_show_q2_pod_off_leaves_home_s_title_empty(fw, show, want):
    home_open(fw, SHOWQ2POD=show, TIMETITLE='0')
    assert fw.fn('coverflow_home_title', C.c_char_p)() == want


@pytest.mark.parametrize('mode', (1, 2))
def test_full_and_carousel_close_an_open_list_and_carousel_shows_its_cards(fw, mode):
    themed(fw, CLASSIC, HOME=str(mode))
    ui = Ui(fw)
    h = Homes(ui, carousel=True)
    ui[h.lib].visible = 1
    h.open(fw)
    assert not ui[h.lib].visible and not ui[h.art].visible
    assert all(ui[w].visible == (mode == 2) for w in h.carousel)
    assert ui[h.main].visible == (mode != 2) and not ui[h.sets].visible


def test_split_puts_the_carousel_away(fw):
    themed(fw, CLASSIC)
    ui = Ui(fw)
    h = Homes(ui, carousel=True)
    for w in h.carousel:
        ui[w].visible = 1
    ui[h.main].visible = 0
    h.open(fw)
    assert not any(ui[w].visible or ui[w].sensitive for w in h.carousel) and ui[h.main].visible and ui[h.art].visible


# Split's pane: what the highlighted row shows

def home_row(fw, surface, row, id=0, painting=0):
    fw.fn('coverflow_home_row', None, C.c_void_p, C.c_void_p, C.c_int, C.c_int)(surface, row, id, painting)
    return fw.var('coverflow_home__home', Home).kind


def pane_rect(fw, h):
    return h.win, (SPLIT_W, 0, HOME_PW, fw.fn('client_h', C.c_int)())


@pytest.mark.parametrize('name, kind', (('img_library', PANE_LIBRARY), ('img_cover_flow', PANE_COVERFLOW), ('img_folder', PANE_FOLDER),
                                        ('img_services', PANE_STREAM), ('img_stream', PANE_STREAM), ('img_settings', PANE_SETTINGS),
                                        ('img_unknown', PANE_LIBRARY)))
def test_the_pane_follows_the_highlighted_row(fw, name, kind):
    _, ui, h, _ = home_open(fw)
    row = ui.make(h.view, 'image', name=name)
    ui.dirty.clear()
    assert home_row(fw, h.view, row) == kind
    assert ui.dirty == [pane_rect(fw, h)]  # on a wheel move the pane joins the row's frame
    ui.dirty.clear()
    home_row(fw, h.view, row)
    assert not ui.dirty  # the same row: nothing compared or drawn again


@pytest.mark.parametrize('shortcut, kind', (('6', PANE_GAMES), ('0', PANE_ROCKBOX), ('5', PANE_SHUFFLE), ('8', PANE_FOLDER),
                                            ('9', PANE_FOLDER), ('1', PANE_LIBRARY), ('4', PANE_LIBRARY)))
def test_the_shortcut_row_shows_what_its_shortcut_opens(fw, shortcut, kind):
    _, ui, h, _ = home_open(fw, SHORTCUT=shortcut)
    assert home_row(fw, h.view, h.rows['img_rockbox']) == kind


def test_a_paint_s_row_change_shows_in_the_next_frame(fw):
    _, ui, h, home = home_open(fw)
    ui.dirty.clear()
    assert home_row(fw, h.view, h.rows['img_cover_flow'], painting=1) == PANE_COVERFLOW
    assert not ui.dirty  # a paint can't invalidate: AWTK drops it with the frame
    i, ms = ui.timer(address(fw, 'coverflow_home__pane_after'))
    assert ms == 0 and home.pane_timer == i
    ui.fire(i)
    assert ui.dirty == [pane_rect(fw, h)] and not home.pane_timer


def test_the_pane_in_home_s_other_lists(fw):
    _, ui, h, _ = home_open(fw)
    sets_view, lib_view, stream_view = (ui[lst].kids[0] for lst in (h.sets, h.lib, h.stream))
    assert home_row(fw, sets_view, ui[sets_view].kids[0]) == PANE_SETTINGS
    assert home_row(fw, lib_view, ui[lib_view].kids[0], id=0) == PANE_LIBRARY  # Search
    assert home_row(fw, lib_view, ui[lib_view].kids[1], id=1) == PANE_SHUFFLE
    assert home_row(fw, stream_view, ui[stream_view].kids[0]) == PANE_SERVICE
    ui.dirty.clear()
    home_row(fw, stream_view, ui[stream_view].kids[1])
    assert ui.dirty == [pane_rect(fw, h)]  # another service: drawn again though the kind stays


def test_the_pane_finds_a_service_row_s_icon_and_name(fw):
    _, ui, h, home = home_open(fw)
    stream_view = ui[h.stream].kids[0]
    row = ui.make(stream_view, 'view')
    label, icon = ui.make(row, 'hscroll_label'), ui.make(row, 'image')
    home_row(fw, stream_view, row)
    assert (home.row, home.row_image, home.row_label) == (row, icon, label)


@pytest.mark.parametrize('theme, keys, follows', ((CLASSIC, {'ROWPREVIEW': '0'}, True), (MINIMAL, {}, False),
                                                  (CLASSIC, {'HOME': '1'}, False), (CLASSIC, {'ART': ''}, False)))
def test_without_row_preview_the_pane_is_now_playing_s_and_without_the_pane_rows_change_nothing(fw, theme, keys, follows):
    _, ui, h, home = home_open(fw, theme, **{k: v for k, v in keys.items() if k != 'ART'})
    if 'ART' in keys:
        home.art = 0
    home.kind = PANE_GAMES
    kind = home_row(fw, h.view, h.rows['img_settings'])
    assert (kind, home.row) == ((PANE_NOW, h.rows['img_settings']) if follows else (PANE_GAMES, None))


@pytest.mark.parametrize('kind, counts, want', (
    (PANE_SHUFFLE, dict(songs=1), b'1 Song'), (PANE_LIBRARY, dict(songs=12), b'12 Songs'), (PANE_COVERFLOW, dict(albums=1), b'1 Album'),
    (PANE_COVERFLOW, dict(albums=704), b'704 Albums'), (PANE_GAMES, dict(games=4), b'4 Games'), (PANE_GAMES, dict(games=1), b'1 Game'),
    (PANE_STREAM, dict(services=5), b'5 Services'), (PANE_STREAM, dict(services=1), b'1 Service'),
    (PANE_SETTINGS, dict(free_tenths=412), b'41.2 GB Free'), (PANE_SETTINGS, dict(free_tenths=5), b'0.5 GB Free'),
    (PANE_LIBRARY, {}, b''), (PANE_COVERFLOW, dict(songs=3), b''), (PANE_SETTINGS, {}, b''), (PANE_FOLDER, dict(songs=9), b''),
    (PANE_ROCKBOX, dict(games=9), b'')))
def test_the_pane_s_caption_counts_what_its_row_opens(fw, kind, counts, want):
    home = fw.var('coverflow_home__home', Home)
    home.kind = kind
    for k, v in counts.items():
        setattr(home, k, v)
    t = C.create_string_buffer(20)
    assert fw.fn('coverflow_home__pane_caption', C.c_int, C.c_void_p, C.c_uint)(t, 20) == len(want) and t.value == want


@pytest.mark.parametrize('queued, want', ((0, b''), (1, b'1 Song'), (12, b'12 Songs')))
def test_now_playing_s_pane_counts_the_queue(fw, mcl, queued, want):
    q = Deques(fw)
    if queued:
        fw.var('fw_ctx_mcl_pdeqplaylist', C.c_void_p).value = q.new(range(1, queued + 1))
    t = C.create_string_buffer(20)
    assert fw.fn('coverflow_home__pane_caption', C.c_int, C.c_void_p, C.c_uint)(t, 20) == len(want) and t.value == want


def test_home_s_counts_wait_out_a_scan_and_forget_what_it_will_change(fw):
    _, ui, h, home = home_open(fw)
    counts = fw.fn('coverflow_home__home_counts', C.c_int, C.c_void_p)
    claim(O['SCAN_THREAD'])
    saved = C.string_at(O['SCAN_DONE'], 8)
    try:
        C.c_int.from_address(O['SCAN_THREAD']).value, C.c_int.from_address(O['SCAN_DONE']).value = 1, 0
        home.songs, home.albums, home.counted = 40, 3, 1
        ui.dirty.clear()
        assert counts(None) == 8 and (home.songs, home.albums, home.counted) == (0, 0, 0)  # looks again until it ends
        assert ui.dirty == [pane_rect(fw, h)]
        assert counts(None) == 8 and len(ui.dirty) == 1  # nothing shown to take back
        assert not fw.calls('fw_pthread_create')
    finally:
        C.memmove(O['SCAN_DONE'], saved, 8)


def test_a_refused_count_thread_is_asked_again_at_the_next_home(fw):
    _, ui, h, home = home_open(fw)
    fw.mock('fw_pthread_create', lambda *_: 11)
    counts = fw.fn('coverflow_home__home_counts', C.c_int, C.c_void_p)
    assert counts(None) == 0 and not home.counting and not home.count_timer and home.pane_read & 1  # the card's reads still run
    counts(None)
    assert len(fw.calls('fw_pthread_create')) == 2


def test_home_s_foreground_asks_the_counts_again_sooner_than_boot_and_reads_the_row_afresh(fw):
    _, ui, h, home = home_open(fw)
    _, boot = ui.timer(address(fw, 'coverflow_home__home_counts'))
    ui.timers.clear()
    home.count_timer, home.row = 0, h.rows['img_settings']
    ui.click(h.win, EVT_WINDOW_FOREGROUND)
    i, ms = ui.timer(address(fw, 'coverflow_home__home_counts'))
    assert 0 < ms < boot and home.count_timer == i  # once Home has slid back, not after a boot's paints
    assert not home.row  # Row Preview may have changed in Settings


# The pan's timer

def drifting(fw, light=1):
    home = fw.var('coverflow_home__home', Home)
    home.tw, home.rx, home.ry, home.u0, home.v0 = 300, 18, 29, 10, 0
    home.du, home.dv = 10 * 256, 0
    fw.var('g_backlight_status', C.c_ubyte).value = light
    return home


def test_the_pan_steps_while_it_shows_capped_after_a_stall(fw):
    _, ui, h, _ = home_open(fw)
    home = drifting(fw)
    now = [1000]
    fw.mock('time_now_ms', lambda *_: now[0])
    drift = fw.fn('coverflow_home__home_drift', C.c_int, C.c_void_p)
    tick, cap = O['DRIFT_TICK_MS'], O['DRIFT_MAX_STEP_MS']
    home.drift, home.drift_last, home.drift_ms = 3, 1000 - tick, 0
    ui.dirty.clear()
    assert drift(None) == 8 and home.drift_ms == tick and home.drift_last == 1000  # a tick on time keeps its time
    assert ui.dirty == [pane_rect(fw, h)]  # the pan moved: the panel repaints
    now[0] = 61000
    assert drift(None) == 8 and home.drift_ms == tick + cap  # a stalled loop never jumps
    home.drift_ms = 2 * O['DRIFT_X_MS'] * O['DRIFT_Y_MS'] - 1
    now[0] += tick
    drift(None)
    assert home.drift_ms == tick - 1  # whole cycles of both axes: no wrap mid-cycle


def test_a_pan_that_has_not_moved_repaints_nothing(fw):
    _, ui, h, _ = home_open(fw)
    home = drifting(fw)
    home.rx = home.ry = 0  # no margin: nothing to pan across
    fw.mock('time_now_ms', lambda *_: 1100)
    ui.dirty.clear()
    assert fw.fn('coverflow_home__home_drift', C.c_int, C.c_void_p)(None) == 8 and not ui.dirty


@pytest.mark.parametrize('change', ('dark', 'locked', 'covered', 'sliding', 'still', 'pane', 'row'))
def test_the_pan_stops_once_it_no_longer_shows(fw, change):
    _, ui, h, _ = home_open(fw)
    home = drifting(fw)
    if change == 'dark':
        fw.var('g_backlight_status', C.c_ubyte).value = 0
    elif change == 'locked':
        fw.var('g_lockscreen_pageflag', C.c_ubyte).value = 1
    elif change == 'covered':
        ui.top = ui.make(0, 'window')
    elif change == 'sliding':
        ui.animating = 1
    elif change == 'still':
        home.tw = 0
    elif change == 'pane':
        home.pane = 1
    else:
        home.kind = PANE_SETTINGS
    home.drift = 4
    ui.dirty.clear()
    assert fw.fn('coverflow_home__home_drift', C.c_int, C.c_void_p)(None) == 0 and not home.drift and not ui.dirty


def test_a_home_paint_arms_the_pan_once_while_it_shows(fw, mcl):
    _, ui, h, _ = home_open(fw)
    home = drifting(fw)
    fw.mock('time_now_ms', lambda *_: 4321)
    fw.fn('coverflow_home_art', None, C.c_void_p)(h.win)
    i, ms = ui.timer(address(fw, 'coverflow_home__home_drift'))
    assert ms == O['DRIFT_TICK_MS'] and home.drift == i and home.drift_last == 4321
    home.tw = 300
    fw.fn('coverflow_home_art', None, C.c_void_p)(h.win)
    assert len([t for t in ui.timers.values() if t[0] == address(fw, 'coverflow_home__home_drift')]) == 1


# A card app's URL queue: its songs have no path and a cover by URL leaves g_lastcover_url "", so a paint between the
# song change and its cover's request shows the last song's file, still in place, under the new album. A quick skip
# asks for the next cover while the last one downloads: that lands first, then the next one with no paint between
# its type 0 and 2. Home keys the file written, so each download is shown.
@in_fork
def test_home_shows_each_cover_a_url_queue_downloads(fw, mcl):
    _, ui, h, _ = home_open(fw)
    fw.var('g_backlight_status', C.c_ubyte).value = 1
    recs = [Rec(path='') for _ in range(2)]
    fw.var('fw_ctx_mcl_pdeqplaylist', C.c_uint).value = Deques(fw).new([rec.p for rec in recs])
    fw.var('fw_ctx_g_lastcover_url', C.c_char * 1024).value = b''
    kind, pic = fw.var('g_playcover_type', C.c_ubyte), Externpic(fw)
    def downloaded(size=20000):
        pic.write(size)
        kind.value = 2
    def paint():
        fw.fn('coverflow_home_art', None, C.c_void_p)(h.win)
        return len(fw.calls('image_manager_unload_bitmap_by_name'))
    mcl.pos = 0
    player_rig(fw, id3_path=b'', album=b'One')
    ask_cover(fw)
    downloaded()
    assert paint() == 1
    mcl.pos = 1
    player_rig(fw, id3_path=b'', album=b'Two')
    assert paint() == 2  # the last song's file, under the new album
    ask_cover(fw)
    downloaded()  # the first song's cover again, still downloading at the skip
    assert paint() == 3
    kind.value = 0  # the thread takes the second song's request: no paint sees it
    downloaded(31000)
    assert paint() == 4
    assert paint() == 4


class HomeSongs:
    """Split Home over a queue of library songs, each (artist, album): play() moves to a song, whose cover is still to
    come; write() is the cover thread's file for it, a new one: an open file keeps what it held; paint() is a Home
    paint, and gives the covers it loaded."""
    FILES = {1: '/tmp/coverpic.jpg', 2: '/tmp/externpic.jpg'}

    def __init__(self, fw, mcl, songs, theme=CLASSIC, **keys):
        _, self.ui, self.h, self.home = home_open(fw, theme, **keys)
        self.fw, self.mcl, self.songs = fw, mcl, songs
        self.recs = [Rec(path=f'/m/{i}.mp3') for i in range(len(songs))]
        fw.var('fw_ctx_mcl_pdeqplaylist', C.c_uint).value = Deques(fw).new([rec.p for rec in self.recs])
        self.card, self.writes, self.on_load = Card(fw), 0, None
        grey = rgba(290, 290, lambda x, y: (50, 50, 50, 255))
        self.bitmaps = Bitmaps(fw, {'file://' + f: (290, 290, grey) for f in self.FILES.values()})
        self.times, self.modes, self.held = {}, {}, set()
        fw.mock('fw___xstat', lambda version, path, info, *_: self.stat(C.string_at(path).decode(), info))
        fw.mock('fw___fxstat', lambda version, f, info, *_: self.stat(self.card.open[f][0], info))
        fw.mock('fw_fileno', lambda f, *_: f)
        fw.mock('fw_fopen', self.fopen)
        fw.mock('fw_fclose', lambda f, *_: self.held.remove(f) or 0)
        fw.mock('widget_load_image', self.load)

    def load(self, w, url, b, *_):
        if self.on_load:
            self.on_load()
        return self.bitmaps.load(w, url, b)

    def fopen(self, path, mode, *_):
        f = self.card.fopen(path, mode)
        self.held |= {f} - {0}
        self.modes[f] = C.string_at(mode)
        return f

    def stat(self, path, info):
        if path not in self.times:
            return -1
        words = (C.c_uint * 36).from_address(info)
        words[12], words[16], words[17] = len(self.card.files.get(path, b'')), self.times[path], 0
        return 0

    def play(self, i):
        self.mcl.pos = i
        artist, album = self.songs[i]
        player_rig(self.fw, f'/m/{i}.mp3'.encode(), artist, album)

    def write(self, data, kind=1):
        self.writes += 1
        for path in self.FILES.values():  # both removed first
            gone = f'{path} {self.writes}'
            for f in self.held:
                if self.card.open[f][0] == path:
                    self.card.open[f][0], self.times[gone], self.card.files[gone] = gone, self.times[path], self.card.files[path]
            self.card.files.pop(path, None)
        if kind in self.FILES:
            self.times[self.FILES[kind]] = self.writes
            if data is None:
                self.card.files.pop(self.FILES[kind], None)
            else:
                self.card.files[self.FILES[kind]] = data
        self.fw.var('g_playcover_type', C.c_ubyte).value = kind
        self.fw.var('fw_ctx_g_lastcover_url', C.c_char * 1024).value = f'/m/{self.mcl.pos}.mp3'.encode()

    def paint(self):
        self.bitmaps.loads.clear()
        self.fw.fn('coverflow_home_art', None, C.c_void_p)(self.h.win)
        assert self.held == {self.home.from_} - {None}  # no other file left open
        return [url.rsplit('/', 1)[1] for url in self.bitmaps.loads]

    def start(self, data):
        self.play(0)
        self.write(data)
        assert self.paint() == ['coverpic.jpg'] and self.home.tw


JPEG = bytes(range(256)) * 20 + b'end'  # over one read, and not whole words
ALBUM = [(b'Art', b'Alb')] * 4


def test_blurred_home_keeps_one_still_frame_and_aligns_the_labels_with_the_cover(fw, mcl):
    s = HomeSongs(fw, mcl, [(b'A very long artist name', b'Alb')], BLUR_1_=1)
    s.start(JPEG)
    assert s.home.blur and not s.home.frame and not s.home.tex
    fw.mock('window_manager_get_top_window', lambda *_: s.home.win)
    assert fw.fn('bar_blur', C.c_void_p, C.c_void_p, C.c_void_p)(s.home.win, None) == s.home.blur
    canvas = Canvas(fw)
    fw.fn('coverflow_home__home_paint', None, C.c_void_p)(canvas.p)
    assert canvas.images[0][0] == s.home.blur
    assert all(box[0] == (HOME_PW - 128) // 2 and box[0] + box[2] <= HOME_PW - 8 for _, box, _ in canvas.texts)
    assert canvas.texts[-1][0].endswith('…')


@pytest.mark.parametrize('written', [False, True])
def test_same_art_repaints_the_split_caption_without_another_decode(fw, mcl, written):
    s = HomeSongs(fw, mcl, ALBUM, BLUR_1_=1)
    s.start(JPEG)
    image = s.home.blur
    s.play(1)
    if written:
        s.write(JPEG)
    assert s.paint() == [] and s.home.blur == image
    s.ui.dirty.clear()
    s.ui.fire(s.home.pane_timer)
    assert s.ui.dirty == [pane_rect(fw, s.h)]
    assert s.paint() == [] and not s.home.pane_timer


@pytest.mark.parametrize('late', [False, True])
def test_a_still_split_updates_the_title_without_a_pause_or_another_decode(fw, mcl, late):
    s = HomeSongs(fw, mcl, ALBUM, BLUR_1_=1)
    title = C.addressof(fw.var('fw_ctx_g_play_id3_info', C.c_char * 2716)) + O['ID3_TITLE']
    C.memmove(title, b'First\0', 6)
    s.start(JPEG)
    s.ui.fire(s.home.repaint)
    s.ui.dirty.clear()
    s.bitmaps.loads.clear()
    image = s.home.blur
    tick = fw.fn('ringnav_showface', C.c_int, C.c_void_p)
    lit = fw.var('g_backlight_status', C.c_ubyte)
    s.play(1)
    s.write(JPEG)
    if late:  # The queue and the cover move before the title arrives.
        s.paint()
        s.ui.fire(s.home.pane_timer)
        s.ui.dirty.clear()
    C.memmove(title, b'Second\0', 7)
    lit.value = 0
    tick(None)
    assert not s.home.pane_timer
    lit.value = 1
    tick(None)
    assert s.home.pane_timer
    s.ui.fire(s.home.pane_timer)
    assert s.ui.dirty == [pane_rect(fw, s.h)]
    canvas = Canvas(fw)
    fw.fn('coverflow_home__home_paint', None, C.c_void_p)(canvas.p)
    assert canvas.texts[0][0] == 'Second'
    tick(None)
    assert not s.home.pane_timer and not s.home.repaint
    assert s.home.blur == image and not s.bitmaps.loads


def test_tracks_of_one_cue_file_change_the_caption_without_another_decode(fw, mcl):
    s = HomeSongs(fw, mcl, ALBUM, BLUR_1_=1)
    s.recs = [s.recs[0]] * len(ALBUM)  # one path for every track
    s.start(JPEG)
    fw.var('fw_ctx_mcl_pdeqplaylist', C.c_uint).value = Deques(fw).new([rec.p for rec in s.recs])
    assert s.paint() == [] and not s.home.pane_timer
    s.mcl.pos = 1
    assert s.paint() == [] and s.home.pane_timer
    s.ui.dirty.clear()
    s.ui.fire(s.home.pane_timer)
    assert s.ui.dirty == [pane_rect(fw, s.h)]


def test_home_drops_the_blur_for_a_song_with_no_cover_and_blurs_the_next(fw, mcl):
    s = HomeSongs(fw, mcl, ALBUM, BLUR_1_=1)
    bar = fw.fn('bar_blur', C.c_void_p, C.c_void_p, C.c_void_p)
    s.start(JPEG)
    assert s.home.blur and bar(s.h.win, None) == s.home.blur
    s.play(1)
    s.write(None, 3)
    s.paint()
    assert not s.home.blur and not bar(s.h.win, None)
    s.play(2)
    s.write(JPEG)
    assert s.paint() == ['coverpic.jpg'] and s.home.blur


@pytest.mark.parametrize('short', ['memory', 'bitmap'])
def test_home_keeps_its_plain_cover_while_there_is_no_room_to_blur_it(fw, mcl, short):
    """docs/internals.md: low memory leaves the original painter in charge."""
    s = HomeSongs(fw, mcl, ALBUM, BLUR_1_=1)
    s.card.files['/proc/meminfo'] = b'MemAvailable: %d kB\n' % (12000 if short == 'memory' else 64000)
    make = s.bitmaps.create
    if short == 'bitmap':
        fw.mock('bitmap_create_ex', lambda *_: 0)
    s.play(0)
    s.write(JPEG)
    assert set(s.paint()) == {'coverpic.jpg'} and not s.home.blur
    assert s.home.tw or s.ui[s.h.art].image.endswith('/coverpic.jpg')
    s.card.files['/proc/meminfo'] = b'MemAvailable: 64000 kB\n'
    fw.mock('bitmap_create_ex', make)
    s.play(1)
    s.write(JPEG + b'other')
    assert s.paint() == ['coverpic.jpg'] and s.home.blur


@pytest.mark.parametrize('w,h', [(256, 128), (128, 256)])
def test_split_foreground_crops_the_middle_square_without_squeezing(fw, mcl, w, h):
    s = HomeSongs(fw, mcl, ALBUM, BLUR_1_=1)

    def colour(x, y):
        return (0, 220, 0, 255) if 64 <= (x if w > h else y) < 192 else (220, 0, 0, 255)
    s.bitmaps.images['file:///tmp/coverpic.jpg'] = (w, h, rgba(w, h, colour))
    s.start(JPEG)
    pixels = pixels_of(s.bitmaps, s.home.blur)
    left = (HOME_PW - 128) // 2
    assert {p & 0xffffff for row in pixels[66:194] for p in row[left:left + 128]} == {0x00dc00}


def test_status_bar_uses_the_split_page_below_stacked_popups(fw, mcl):
    s = HomeSongs(fw, mcl, ALBUM, BLUR_1_=1)
    s.start(JPEG)
    ui = s.ui
    ui[ui.wm].kids.append(s.home.win)
    ui.make(ui.wm, 'dialog')
    ui.top = ui.make(ui.wm, 'dialog')
    bar = fw.fn('bar_blur', C.c_void_p, C.c_void_p, C.c_void_p)
    assert bar(None, None) == s.home.blur
    s.home.pane = 1
    assert not bar(None, None)
    s.home.pane = 0
    ui.top = ui.make(ui.wm, 'window')
    assert not bar(None, None)


def test_home_reads_a_cover_only_of_the_last_one_s_size(fw, mcl):
    """An album's one cover is kept from its second song on; covers that differ in size are never read."""
    s = HomeSongs(fw, mcl, ALBUM)
    s.play(0)
    other = b'x' + JPEG[1:]
    for data, read, loads in ((JPEG, 0, 1), (JPEG, 1, 0), (JPEG, 1, 0), (JPEG[:-1], 0, 1), (JPEG, 0, 1), (other, 1, 1), (other, 1, 0)):
        before = len(fw.calls('fw_fread'))
        s.write(data)
        assert len(s.paint()) == loads and (len(fw.calls('fw_fread')) > before) == read
        assert s.modes[s.home.from_] == b'rbe'  # closed in the programs demo starts
        assert s.card.open[s.home.from_][0] == '/tmp/coverpic.jpg'  # and no removed one's memory held


@pytest.mark.parametrize('size', (0, 128 * 1024 + 1))
def test_home_never_holds_or_compares_empty_or_oversized_covers(fw, mcl, size):
    s = HomeSongs(fw, mcl, ALBUM)
    s.start(b'a' * size)
    assert not s.held
    before = len(fw.calls('fw_fread'))
    s.write(b'a' * size)
    assert s.paint() == ['coverpic.jpg'] and not s.held
    assert len(fw.calls('fw_fread')) == before


@pytest.mark.parametrize('size', (1, 2047, 2048, 2049, 4096, 4097, 128 * 1024))
def test_home_compares_a_cover_to_its_last_byte_whatever_its_size(fw, mcl, size):
    s = HomeSongs(fw, mcl, ALBUM)
    s.start(b'a' * size)
    for data, loads in ((b'a' * size, 0), (b'a' * (size - 1) + b'b', 1), (b'b' + b'a' * (size - 1), size > 1), (b'a' * size, 1)):
        s.write(data)
        assert len(s.paint()) == loads


def test_home_with_no_file_left_to_open_loads_each_cover(fw, mcl):
    """demo's file limit, on the load (nothing held) or on the compare (the held one goes)."""
    s = HomeSongs(fw, mcl, ALBUM)
    s.card.fail_open = 24  # EMFILE
    s.play(0)
    for _ in range(2):
        s.write(JPEG)
        assert s.paint() == ['coverpic.jpg'] and s.home.tw and not s.home.from_
    s.card.fail_open = 0
    s.start(JPEG)
    s.card.fail_open = 24
    s.write(JPEG)
    assert s.paint() == ['coverpic.jpg'] and s.home.tw and not s.home.from_


def test_home_holds_one_file_however_many_covers_come_while_it_is_hidden(fw, mcl):
    s = HomeSongs(fw, mcl, ALBUM)
    s.start(JPEG)
    held = s.home.from_
    for i in range(9):
        s.play(i % 4)
        s.write(bytes([i]) * 5000)
        assert s.held == {held}
    s.write(JPEG)
    assert s.paint() == [] and s.home.from_ != held


@pytest.mark.parametrize('late', (JPEG, b'x' + JPEG[1:], JPEG + b'longer'), ids=('same', 'another', 'same prefix'))
def test_home_rechecks_a_cover_replaced_between_stat_and_open(fw, mcl, late):
    """An open file with a different timestamp cannot establish a match, even if its first bytes agree."""
    s = HomeSongs(fw, mcl, ALBUM)
    s.start(JPEG)
    s.write(JPEG)
    opened = s.fopen
    def lands(*a):
        fw.mock('fw_fopen', opened)
        s.write(late)
        return opened(*a)
    fw.mock('fw_fopen', lands)
    assert s.paint() == ['coverpic.jpg'] and not s.held
    assert s.paint() == ['coverpic.jpg'] and s.paint() == []


def test_home_loads_the_cover_once_after_a_restart(fw, mcl):
    """demo's state is zeroed and its files closed; the last run's cover is still in /tmp if only demo restarted."""
    s = HomeSongs(fw, mcl, ALBUM)
    s.start(JPEG)
    C.memset(C.addressof(s.home), 0, C.sizeof(s.home))
    s.held.clear()
    s.fw.var('g_playcover_type', C.c_ubyte).value = 0
    s.fw.var('fw_ctx_g_lastcover_url', C.c_char * 1024).value = b''
    s.h.open(fw)
    assert 'coverpic.jpg' not in s.paint() and not s.home.tw and not s.home.from_  # no song has claimed it
    s.write(JPEG)
    assert s.paint() == ['coverpic.jpg'] and s.home.tw
    s.play(1)
    s.write(JPEG)
    assert s.paint() == []


def test_a_new_home_window_closes_the_last_one_s_file(fw, mcl):
    s = HomeSongs(fw, mcl, ALBUM)
    s.start(JPEG)
    s.h.open(fw)
    assert not s.held
    assert s.paint() == ['coverpic.jpg'] and s.home.tw


@pytest.mark.parametrize('broken', ('closed', 'another file', 'unreadable', 'seek failed', 'cut short', 'new one gone'))
def test_home_loads_the_cover_when_the_files_cannot_be_compared(fw, mcl, broken):
    s = HomeSongs(fw, mcl, ALBUM)
    data = b'a' * 6000 if broken == 'cut short' else JPEG  # each block the last one again
    s.start(data)
    s.write(data)
    if broken == 'closed':  # under demo's feet: EBADF
        fw.mock('fw___fxstat', lambda version, f, info, *_: s.stat(s.card.open[f][0], info) or -1)
    elif broken == 'another file':  # its number taken by one since
        s.card.open[s.home.from_][0] = '/tmp/other'
        s.card.files['/tmp/other'], s.times['/tmp/other'] = JPEG, 77
    elif broken == 'unreadable':  # neither: no two reads that fail are the same picture
        fw.mock('fw_fread', lambda *_: 0)
    elif broken == 'seek failed':
        fw.mock('fw_fseek', lambda *_: -1)
    elif broken == 'cut short':  # after its size was read
        fw.mock('fw_fread', lambda buf, size, n, f, *_: s.card.fread(buf, size, n, f)
                if f == s.home.from_ or s.card.open[f][1] < 2048 else 0)
    else:  # removed for the next song once its size was read
        opened = s.fopen
        def gone(*a):
            s.card.files.pop('/tmp/coverpic.jpg', None)
            s.times.pop('/tmp/coverpic.jpg', None)
            return opened(*a)
        fw.mock('fw_fopen', gone)
    assert s.paint() == ['coverpic.jpg']
    if broken == 'new one gone':
        assert not s.home.from_
        fw.mock('fw_fopen', opened)
        s.write(JPEG)
        assert s.paint() == ['coverpic.jpg'] and s.home.from_


@pytest.mark.parametrize('seed', range(8))
def test_home_never_shows_another_song_s_cover_once_its_own_is_written(fw, st, mcl, seed):
    """Songs, covers, Home's layout, its paper and the file limit in any order. What tex was made from is the file the
    song has, or while that is to come the last song's of the same album; paint() finds no second file open."""
    rng = random.Random(seed)
    songs = [(b'Art', album) for album in (b'One', b'One', b'Two', b'', b'')]
    s = HomeSongs(fw, mcl, songs, CLASSIC_MODERN)
    pictures = [JPEG, b'x' + JPEG[1:], JPEG[:-1] + b'x', JPEG[:-1], JPEG * 2]
    page = fw.fn('flat_page', C.c_uint)
    made = written = owner = shown_on = None
    song = loads = 0
    s.play(0)
    for _ in range(400):
        step = rng.randrange(10)
        if step < 3:
            song = rng.randrange(len(songs))
            s.play(song)
        elif step < 7:
            written, owner = rng.choice(pictures[:2] if seed % 2 else pictures), song
            kind = rng.choice((1, 2))
            s.write(written, kind)
        elif step == 7:
            fw.fn('coverflow_home_layout', None)()
        elif step == 8:
            st('light').value ^= 1
            s.home.key = 0  # as Light Mode's own layout has Home look again
        else:
            s.card.fail_open = rng.choice((0, 0, 24))
        if rng.randrange(3):
            loaded = s.paint()
            loads += bool(loaded)
            if any(name in ('coverpic.jpg', 'externpic.jpg') for name in loaded):
                made = written, page()
            if song == owner:
                assert s.home.tw and made == (written, page())
                shown_on = songs[song]
            elif s.home.tw:
                assert not loaded and songs[song] == shown_on and songs[song][1]
    assert loads


def test_home_compares_with_no_file_written_over_in_place(fw, mcl):
    """The held file is then the new one itself, or holds what tex was not made from."""
    s = HomeSongs(fw, mcl, ALBUM)
    s.start(JPEG)
    other = b'x' + JPEG[1:]
    s.card.files['/tmp/coverpic.jpg'], s.times['/tmp/coverpic.jpg'] = other, 50
    assert s.paint() == ['coverpic.jpg']
    s.card.files['/tmp/coverpic.jpg'], s.times['/tmp/coverpic.jpg'] = JPEG, 51
    s.write(JPEG)  # before Home painted
    assert s.paint() == ['coverpic.jpg']


def test_home_keeps_its_cover_while_an_album_s_songs_carry_the_same_one(fw, mcl):
    s = HomeSongs(fw, mcl, ALBUM)
    s.start(JPEG)
    s.ui.timers.clear()
    dropped = len(fw.calls('image_manager_unload_bitmap_by_name'))
    for i, kind in ((1, 1), (2, 2), (3, 1)):  # embedded or the folder's, the same picture
        s.play(i)
        assert s.paint() == []  # its cover not written yet
        s.write(JPEG, kind)
        assert s.paint() == [] and s.home.tw
    assert not s.ui.timer(address(fw, 'coverflow_home__home_repaint'))
    assert len(fw.calls('image_manager_unload_bitmap_by_name')) == dropped


@pytest.mark.parametrize('data', (JPEG[:-1] + b'x', b'x' + JPEG[1:], JPEG[:4096], JPEG + b'more'),
                         ids=('last byte', 'first byte', 'cut at a read', 'longer'))
def test_home_loads_a_song_s_own_cover_on_the_same_album(fw, mcl, data):
    s = HomeSongs(fw, mcl, ALBUM)
    s.start(JPEG)
    s.play(1)
    assert s.paint() == []
    s.write(data)
    assert s.paint() == ['coverpic.jpg'] and s.paint() == []


@pytest.mark.parametrize('songs, kept', (([(b'Art', b'Alb'), (b'Art', b'Other')], False), ([(b'Art', b'Alb'), (b'Else', b'Alb')], False),
                                         ([(b'', b'')] * 2, False), ([(b'Art', b'')] * 2, False), ([(b'', b'Alb')] * 2, True)),
                         ids=('album', 'artist', 'untagged', 'no album', 'no artist'))
def test_home_waits_for_a_song_s_cover_on_the_last_one_s_only_within_an_album(fw, mcl, songs, kept):
    s = HomeSongs(fw, mcl, songs)
    s.start(JPEG)
    s.play(1)
    loads = s.paint()
    assert not loads if kept else len(loads) == 1 and loads[0] not in ('coverpic.jpg', 'externpic.jpg')  # Cover Flow's
    assert bool(s.home.tw) == kept
    s.write(JPEG)
    assert s.paint() == ([] if kept else ['coverpic.jpg'])  # the placeholder shows: the same picture loads again


def test_home_s_cover_kept_from_another_album_is_that_album_s_from_then_on(fw, mcl):
    s = HomeSongs(fw, mcl, [(b'Art', b'One'), (b'Art', b'Two'), (b'Art', b'Two'), (b'Art', b'One')])
    s.start(JPEG)
    s.play(1)
    s.write(JPEG)  # written before Home painted
    assert s.paint() == []
    s.play(2)
    assert s.paint() == []
    s.play(3)
    assert len(s.paint()) == 1 and not s.home.tw


def test_home_drops_the_album_s_cover_once_a_song_is_known_to_have_none(fw, mcl):
    s = HomeSongs(fw, mcl, ALBUM)
    s.start(JPEG)
    s.play(1)
    assert s.paint() == []
    s.write(None, 3)
    assert len(s.paint()) == 1 and not s.home.tw  # Cover Flow's, none here: the placeholder
    s.play(2)
    s.write(JPEG)
    assert s.paint() == ['coverpic.jpg'] and s.home.tw


def test_home_s_layout_loads_the_same_cover_again(fw, mcl):
    """A Theme or Home change: the panel, its paper and the art's place may all differ."""
    s = HomeSongs(fw, mcl, ALBUM)
    s.start(JPEG)
    fw.fn('coverflow_home_layout', None)()
    assert not s.held  # List and Carousel, which paint no cover, keep no file open
    assert s.paint() == ['coverpic.jpg']
    fw.fn('coverflow_home_layout', None)()
    s.play(1)
    assert len(s.paint()) == 1  # nothing to wait on either
    s.write(JPEG)
    assert s.paint() == ['coverpic.jpg']


def test_home_loads_a_cover_it_cannot_read_or_pan_each_time(fw, mcl):
    s = HomeSongs(fw, mcl, ALBUM)
    s.start(JPEG)
    for i in (1, 2):
        s.play(i)
        s.write(None)  # no file to compare
        assert s.paint() == ['coverpic.jpg'] and not s.home.from_
    s.bitmaps.images['file:///tmp/coverpic.jpg'] = (4000, 100, (C.c_ubyte * 1600000)())  # too long for DRIFT_TEXELS
    for i in (3, 0, 1):
        s.play(i)
        s.write(JPEG)
        assert s.paint()[:1] == ['coverpic.jpg'] and not s.home.tw and not s.home.from_


def test_home_does_not_wait_on_a_cover_that_stays_still(fw, mcl):
    """Its image is the player's file, which the next song's removes."""
    s = HomeSongs(fw, mcl, ALBUM)
    s.bitmaps.images['file:///tmp/coverpic.jpg'] = (4000, 100, (C.c_ubyte * 1600000)())
    s.play(0)
    s.write(JPEG)
    assert s.paint()[0] == 'coverpic.jpg' and not s.home.tw and s.home.album
    s.play(1)
    loads = s.paint()
    assert loads and 'coverpic.jpg' not in loads


def test_home_showing_cover_flow_s_for_a_bad_cover_shows_the_next_album_s_too(fw, mcl):
    """One file no decoder takes on two albums: what shows is each one's own from Cover Flow."""
    s = HomeSongs(fw, mcl, [(b'Art', b'One'), (b'Art', b'Two')])
    images, one, two = s.bitmaps.images, *(f'file://{art(tags_key(api(fw), b"Art", album))}' for album in (b'One', b'Two'))
    images[one] = images[two] = images.pop('file:///tmp/coverpic.jpg')
    for i, url in ((0, one), (0, one), (1, two)):
        s.play(i)
        s.write(JPEG)
        assert s.paint() == ['coverpic.jpg', url.rsplit('/', 1)[1]] and s.home.tw


def test_home_trusts_no_cover_written_again_while_it_was_read(fw, mcl):
    """The next song's file lands between the compare and the decode, so half of it may be what was decoded."""
    s = HomeSongs(fw, mcl, ALBUM)
    s.play(0)
    s.write(JPEG)
    s.on_load = lambda: s.times.update({'/tmp/coverpic.jpg': 99})
    assert s.paint() == ['coverpic.jpg'] and not s.home.from_
    s.on_load = None
    s.play(1)
    s.write(JPEG)
    assert s.paint() == ['coverpic.jpg'] and s.home.from_


def test_home_loads_the_same_cover_again_on_another_paper(fw, st, mcl):
    """What a cover with alpha is laid over (home_tex)."""
    s = HomeSongs(fw, mcl, ALBUM, CLASSIC_MODERN)
    s.start(JPEG)
    page = fw.fn('flat_page', C.c_uint)
    was, st('light').value = page(), 1
    assert page() != was
    s.play(1)
    s.write(JPEG)
    assert s.paint() == ['coverpic.jpg']


def test_home_blur_rebuilds_once_when_light_mode_changes_on_the_same_song(fw, st, mcl):
    s = HomeSongs(fw, mcl, ALBUM, CLASSIC_MODERN, BLUR_3_=1)
    s.start(JPEG)
    frame = s.home.blur
    assert frame and not s.paint()
    st('light').value = 1
    assert s.paint() == ['coverpic.jpg'] and s.home.blur == frame
    assert not s.paint()


def test_a_dark_screen_arms_no_pan(fw, mcl):
    _, ui, h, _ = home_open(fw)
    drifting(fw, light=0)
    fw.fn('coverflow_home_art', None, C.c_void_p)(h.win)
    assert not ui.timer(address(fw, 'coverflow_home__home_drift'))


# A Streaming row's icon in the pane

class Bitmaps:
    """widget_load_image by url: a bitmap_t (w @0, h @4, format @0xe) whose lock reads its pixels; bitmap_create_ex a
    blank one the C writes into."""
    def __init__(self, fw, images=None, create=True):
        self.images, self.made, self.loads, self.unloads, self.data, self.reads = images or {}, [], [], [], {}, 0
        self.keep = []
        fw.mock('widget_load_image', self.load)
        fw.mock('widget_unload_image', lambda owner, b, *_: self.unloads.append(b))
        fw.mock('bitmap_lock_buffer_for_read', self.read)
        fw.mock('bitmap_lock_buffer_for_write', lambda b, *_: C.addressof(self.data[b][0]))
        fw.mock('bitmap_get_line_length', lambda b, *_: self.data[b][1])
        fw.mock('bitmap_create_ex', self.create if create else lambda *_: 0)

    def read(self, b, *_):
        self.reads += 1
        return C.addressof(self.data[b][0])

    def load(self, owner, url, b, *_):
        url = C.string_at(url).decode()
        self.loads.append(url)
        if url not in self.images:
            return 1
        self.put(b, *self.images[url])
        return 0

    def put(self, b, w, h, pixels, fmt=1):
        (C.c_uint * 2).from_address(b)[:] = [w, h]
        C.c_ushort.from_address(b + 14).value = fmt
        self.data[b] = (pixels, 4 * w)

    def create(self, w, h, line, fmt, *_):
        block, pixels = (C.c_uint * 16)(w, h, line), (C.c_ubyte * (h * line))()
        C.c_ushort.from_address(C.addressof(block) + 14).value = fmt
        self.made.append((block, pixels))
        self.data[C.addressof(block)] = (pixels, line)
        return C.addressof(block)


ICON = 'file:///mnt/mmc/apps/x/icon.png'


def scaled(fw, bitmaps, w, h, colour, px, name=ICON, fmt=1):
    src = (C.c_uint * 64)()
    bitmaps.put(C.addressof(src), w, h, rgba(w, h, colour), fmt)
    bitmaps.keep.append(src)
    return fw.fn('coverflow_home__pane_scaled', C.c_void_p, C.c_void_p, C.c_char_p, C.c_uint)(C.addressof(src), name.encode(), px), \
        C.addressof(src)


def pixels_of(bitmaps, b):
    pixels, line = bitmaps.data[b]
    return [list((C.c_uint * (line // 4)).from_buffer(pixels, y * line)) for y in range(len(pixels) // line)]


@pytest.mark.parametrize('w, h', [(209, 209), (209, 104), (104, 209)])
def test_player_art_copies_the_centred_cover_by_columns_and_keeps_it_after_a_track_change(fw, w, h):
    ui = Ui(fw)
    art = ui.make(ui.wm, 'image', w=209, h=209)
    ui[art].image = 'cover'
    pixels = rgba(w, h, lambda x, y: (x, y, 9, 255))
    b = Bitmaps(fw, {'cover': (w, h, pixels)})
    copy = fw.fn('cf_player_art', C.c_void_p, C.c_void_p, C.c_int, C.c_int)
    tex = copy(art, 209, 1)
    assert tex and b.loads == ['cover'] and not b.unloads
    left, top = (209 - w) // 2, (209 - h) // 2  # a longer side of 209: texel for texel, clear bars either side
    try:
        C.memset(pixels, 0, len(pixels))
        out = (C.c_uint * (209 * 209)).from_address(tex)
        assert all(out[x * 209 + y] == (0xff000009 | (x - left) << 16 | (y - top) << 8
                                        if left <= x < left + w and top <= y < top + h else 0)
                   for x in range(209) for y in range(209))
    finally:
        libc.free(tex)


def test_player_art_s_scaled_cover_stops_at_the_first_row_of_its_bar(fw):
    ui = Ui(fw)
    art = ui.make(ui.wm, 'image', w=178, h=218)
    ui[art].image = 'cover'
    Bitmaps(fw, {'cover': (209, 104, rgba(209, 104, lambda x, y: (17, 34, 51, 255)))})
    tex = fw.fn('cf_player_art', C.c_void_p, C.c_void_p, C.c_int, C.c_int)(art, 178, 1)
    assert tex
    try:
        out = (C.c_uint * (178 * 178)).from_address(tex)
        # 88 rows from 45; the step, rounded down, would still be inside the picture at row 133
        assert all(out[x * 178 + y] == (0xff112233 if 45 <= y < 133 else 0) for x in range(178) for y in range(178))
    finally:
        libc.free(tex)


def test_player_art_pads_a_wide_cover_before_slanting_and_reuses_the_frame(fw):
    ui = Ui(fw)
    art = ui.make(ui.wm, 'image', w=178, h=218)
    ui[art].image = 'cover'
    b = Bitmaps(fw, {'cover': (32, 16, rgba(32, 16, lambda x, y: (17, 34, 51, 255)))})
    copy = fw.fn('cf_player_art', C.c_void_p, C.c_void_p, C.c_int, C.c_int)
    for _ in range(2):
        tex = copy(art, 178, 0)
        assert tex
        try:
            column = (C.c_uint * 178).from_address(tex + 89 * 178 * 4)
            assert column[89] == 0xff112233
            assert column[25] == column[152] != column[89]
        finally:
            libc.free(tex)
    assert len(b.made) == len(fw.calls('bitmap_lock_buffer_for_write')) == 1
    fw.fn('coverflow_slant_close', None)()
    assert len(fw.calls('bitmap_destroy')) == 1


@pytest.mark.parametrize('flat', [0, 1])
def test_player_art_skips_unsuitable_covers_and_recovers_after_a_failed_decode(fw, flat):
    ui = Ui(fw)
    art = ui.make(ui.wm, 'image', w=178, h=218)
    b = Bitmaps(fw)
    disk = Files(fw, {'/proc/meminfo': b'MemAvailable: 12000 kB\n'})
    copy = fw.fn('cf_player_art', C.c_void_p, C.c_void_p, C.c_int, C.c_int)
    ui[art].image = 'cover'
    assert not copy(art, 178, flat) and not b.loads
    disk.files['/proc/meminfo'] = b'MemAvailable: 64000 kB\n'
    assert not copy(art, ART, flat) and not copy(art, 210, flat)
    for name in ('', 'play_defaultcover'):
        ui[art].image = name
        assert not copy(art, 178, flat)
    assert not b.loads
    ui[art].image = 'cover'
    assert not copy(art, 178, flat)  # file gone
    pixels = rgba(8, 8, lambda x, y: (17, 34, 51, 255))
    b.images['cover'] = (8, 8, pixels, 5)
    assert not copy(art, 178, flat) and not b.reads
    b.images['cover'] = (8, 8, pixels)
    tex = copy(art, 178, flat)
    assert tex and b.loads == ['cover'] * 3
    libc.free(tex)


def test_pane_scaled_keeps_a_flat_icon_flat_at_the_theme_s_size(fw):
    b = Bitmaps(fw)
    out, src = scaled(fw, b, 2, 2, lambda x, y: (200, 100, 50, 255), 7)
    assert out != src and rect(out)[:2] == (7, 7)
    assert all(p == 0xff3264c8 for row in pixels_of(b, out) for p in row)  # RGBA8888, its bytes r, g, b, a
    assert fw.var('coverflow_home__home', Home).svc_name == ICON.encode()


def test_pane_scaled_weighs_by_alpha_so_a_transparent_pixel_lends_no_colour(fw):
    b = Bitmaps(fw)
    out, _ = scaled(fw, b, 2, 1, lambda x, y: (0, 0, 255, 255) if x == 0 else (255, 0, 0, 0), 8)
    for row in pixels_of(b, out):
        assert all(p & 255 == 0 for p in row)  # no red from the transparent pixel
        alphas = [p >> 24 for p in row]
        assert alphas[0] == 255 and alphas[-1] == 0 and alphas == sorted(alphas, reverse=True)
        assert all(p >> 16 & 255 == 255 for p in row if p >> 24)  # what shows is the opaque pixel's blue, whole
        assert row[-1] == 0


def test_pane_scaled_stretches_an_edge_over_one_pixel_not_the_stretch(fw):
    """#303: a card app's 52 px icon at 96 px was soft, plain bilinear blending every edge over two pixels."""
    b = Bitmaps(fw)
    out, _ = scaled(fw, b, 2, 1, lambda x, y: (0, 0, 0, 255) if x == 0 else (255, 255, 255, 255), 8)
    for row in pixels_of(b, out):
        reds = [p & 255 for p in row]
        assert reds == sorted(reds) and len([r for r in reds if 0 < r < 255]) <= 1, reds


def test_pane_scaled_scales_an_app_once(fw):
    b = Bitmaps(fw)
    out, _ = scaled(fw, b, 4, 4, lambda x, y: (9, 9, 9, 255), 6)
    reads = b.reads
    again, _ = scaled(fw, b, 4, 4, lambda x, y: (1, 2, 3, 255), 6)
    assert again == out and b.reads == reads and len(b.made) == 1


@pytest.mark.parametrize('w, h, fmt, create', ((513, 4, 1, True), (4, 513, 1, True), (0, 4, 1, True), (4, 4, 5, True), (4, 4, 0, True),
                                               (4, 4, 1, False)))
def test_pane_scaled_leaves_what_it_can_t_scale_as_it_is(fw, w, h, fmt, create):
    b = Bitmaps(fw, create=create)
    out, src = scaled(fw, b, w, h, lambda x, y: (1, 2, 3, 255), 6, fmt=fmt)
    assert out == src and not fw.var('coverflow_home__home', Home).svc_name


class Canvas:
    """A canvas whose LCD holds a fill colour: the images, texts (in the last font's px), fonts and filled rects drawn."""
    def __init__(self, fw):
        self.lcd, self.raw = (C.c_char * 0x200)(), (C.c_char * 0x100)()
        C.c_uint.from_buffer(self.lcd, O['LCD_FILL_COLOR']).value = 0x12345678
        C.c_void_p.from_buffer(self.raw, O['CANVAS_LCD']).value = C.addressof(self.lcd)
        self.p = C.addressof(self.raw)
        self.images, self.texts, self.fonts, self.fills, self.rects = [], [], [('', 0)], [], []
        fw.mock('canvas_draw_image', lambda c, b, s, d, *_: self.images.append((b, rect(s), rect(d))))
        fw.mock('canvas_draw_text_in_rect', lambda c, s, n, r, *_: self.texts.append(
            (''.join(map(chr, (C.c_uint * n).from_address(s))), rect(r), self.fonts[-1][1])))
        fw.mock('canvas_set_font', lambda c, face, px, *_: self.fonts.append((C.string_at(face).decode() if face else '', px)))
        fw.mock('canvas_measure_text', lambda c, s, n, *_: n * self.fonts[-1][1] * .75)
        fw.mock('canvas_set_fill_color', lambda c, colour, *_: self.fills.append(colour & 0xffffffff))
        fw.mock('canvas_fill_rect', lambda c, x, y, w, h, *_: self.rects.append((self.fills[-1], *(C.c_int(v).value for v in (x, y, w, h)))))


def test_album_blur_keeps_native_rows_and_reuses_the_frame(fw):
    bitmaps, out = Bitmaps(fw), C.c_void_p()
    disk = Files(fw, {'/proc/meminfo': b'MemAvailable: 12000 kB\n'})
    blur = fw.fn('cover_blur', C.c_int, C.c_void_p, C.c_void_p, C.c_void_p, C.c_uint, C.c_uint, C.c_uint, C.c_int)
    args = (r(out), rgba(16, 16, lambda x, y: (y * 17, 0, 0, 255)), (C.c_ubyte * 3)(0, 1, 2), 16, 16, 64, 1)
    assert not blur(*args) and not out.value and not bitmaps.made
    disk.files['/proc/meminfo'] = b'MemAvailable: 64000 kB\n'
    assert blur(*args) and blur(*args) and len(bitmaps.made) == 1
    b, pixels = bitmaps.made[0]
    assert tuple(b[:3]) == (375, 320, 375 * 4)
    assert pixels[0] == pixels[1] == 0 and pixels[3] == 255
    red = [sum(pixels[(y + j) * 1500 + 4 * i + 2] for j in range(4) for i in range(4)) / 16 for y in range(0, 320, 4)]
    assert max(red) > min(red) + 20 and max(abs(a - b) for a, b in zip(red, red[1:])) <= 4


BLUR = c_enum('BLUR_LOCK')


def blurred_pixels(fw, kind, light=False):
    bitmaps, out = Bitmaps(fw), C.c_void_p()
    blur = fw.fn('cover_blur', C.c_int, C.c_void_p, C.c_void_p, C.c_void_p, C.c_uint, C.c_uint, C.c_uint, C.c_int)
    art = rgba(16, 16, lambda x, y: (0, 0, 0, 255) if light else (255, 255, 255, 255))
    assert blur(r(out), art, (C.c_ubyte * 3)(0, 1, 2), 16, 16, 64, BLUR[kind])
    return bytes(bitmaps.made[0][1])


@pytest.mark.parametrize('light, glass, dim, top, bottom', [
    (False, False, None, 64, 82), (True, False, None, 76, 94),
    (False, True, None, 76, 94), (True, True, None, 82, 91),
    (False, False, 0, 0, 18), (False, False, 40, 40, 58), (False, True, 40, 40, 58),
    (True, False, 40, 40, 58), (True, True, 40, 40, 58),
    (False, False, 90, 90, 100), (True, True, 90, 90, 100),
])
def test_blur_dim_controls_cover_blur_tint(fw, light, glass, dim, top, bottom):
    lines = [b'q2theme 1', b'blur on', b'color bg #ffffff' if light else b'color bg #000000']
    if glass:
        lines.append(b'material glass')
    if dim is not None:
        lines.append(b'blur dim %d' % dim)
    blob = b'\n'.join(lines + [b'end']) + b'\n'
    Files(fw, {'/proc/meminfo': b'MemAvailable: 64000 kB\n', '/mnt/data/q2pod-theme': blob})
    themed(fw, MINIMAL)
    pixels = blurred_pixels(fw, 'BLUR_PAGE', light)
    for y, tint in [(0, top), (316, bottom)]:
        # Average one full 4 x 4 dither pattern at each end of the cover.
        red = sum(pixels[((y + j) * 375 + i) * 4 + 2] for j in range(4) for i in range(4)) / 16
        assert abs(red - (tint if light else 100 - tint) * 255 // 100) < 1


@pytest.mark.parametrize('material', [b'', b'material glass\n'])
def test_blur_dim_leaves_the_lock_screen_and_popups_alone(fw, material):
    theme = b'q2theme 1\nblur on\ncoverflow blur on\npopup blur on\n' + material
    disk = Files(fw, {'/mnt/data/q2pod-theme': theme + b'end\n'})
    themed(fw, MINIMAL)
    before = {kind: blurred_pixels(fw, kind) for kind in BLUR}
    disk.files['/mnt/data/q2pod-theme'] = theme + b'blur dim 40\nend\n'
    fw.fn('card_theme_load', None)()
    changed = {kind for kind in BLUR if blurred_pixels(fw, kind) != before[kind]}
    assert changed == {'BLUR_PAGE', 'BLUR_HOME', 'BLUR_SHELF'}


def screen_pixels(canvas):
    fb = (C.c_uint * (375 * 320))()
    for key, value in [('LCD_W', 375), ('LCD_H', 320), ('LCD_FORMAT', 3), ('LCD_LINE_LENGTH', 375 * 4)]:
        C.c_int.from_buffer(canvas.lcd, O[key]).value = value
    C.c_void_p.from_buffer(canvas.lcd, O['LCD_OFFLINE_FB']).value = C.addressof(fb)
    return fb


def test_halo_restores_just_the_corners_and_blends_the_edge_symmetrically(fw):
    bitmaps, canvas = Bitmaps(fw), Canvas(fw)
    fb = screen_pixels(canvas)
    bg = bitmaps.create(375, 320, 375 * 4, 3)
    C.memset(bitmaps.data[bg][0], 255, 375 * 320 * 4)
    clip = (C.c_int * 4)(0, 0, 375, 320)
    fw.mock('canvas_get_clip_rect', lambda c, out, *_: C.memmove(out, clip, 16) and 0)
    draw = fw.fn('blur_circle', C.c_int, C.c_void_p, C.c_void_p, C.c_int, C.c_int, C.c_int)
    assert draw(canvas.p, bg, 127, 80, 120)
    top = fb[80 * 375 + 127:80 * 375 + 247]
    assert top[0] == 0xffffffff and any(0 < (p & 255) < 255 for p in top) and not fb[140 * 375 + 187]
    assert top == top[::-1] == fb[199 * 375 + 127:199 * 375 + 247]
    assert not fb[80 * 375 + 126] and not draw(canvas.p, bg, -1, 0, 120)
    C.c_int.from_buffer(canvas.lcd, O['LCD_FORMAT']).value = 1
    assert not draw(canvas.p, bg, 127, 80, 120)


@pytest.mark.parametrize('box', [(-1, 0, 5, 5), (0, -1, 5, 5), (0, 0, 0, 5), (0, 0, 5, 0),
                                 (370, 0, 6, 5), (0, 315, 5, 6), (0, 0, 10, 10)])
def test_a_popup_without_a_safe_capture_leaves_the_next_one_free(fw, box):
    Config(fw, BLUR_0_=5)
    fw.fn('accent', C.c_int)()
    bitmaps, canvas = Bitmaps(fw), Canvas(fw)
    fb = screen_pixels(canvas)
    capture = fw.fn('popup_capture', None, C.c_void_p, C.c_void_p, C.c_void_p)
    fw.mock('widget_on', lambda *_: 0)
    capture(1, canvas.p, (C.c_int * 4)(*box))
    assert not bitmaps.made and bool(fw.calls('widget_on')) == (box == (0, 0, 10, 10))
    fw.mock('widget_on', lambda *_: 1)
    capture(2, canvas.p, (C.c_int * 4)(365, 310, 10, 10))
    assert len(bitmaps.made) == 1 and not any(fb)
    fw.fn('cover_blur__panel_gone', C.c_int, C.c_void_p, C.c_void_p)(2, None)
    assert len(fw.calls('bitmap_destroy')) == 1


def test_popup_samples_only_its_rectangle_once_and_releases_it_on_close(fw):
    Config(fw, BLUR_0_=5)
    fw.fn('accent', C.c_int)()
    bitmaps, canvas = Bitmaps(fw), Canvas(fw)
    fb = screen_pixels(canvas)
    fw.mock('widget_on', lambda *_: 1)
    box = (C.c_int * 4)(38, 248, 299, 56)
    draw = fw.fn('popup_blur', C.c_int, C.c_void_p, C.c_void_p, C.c_void_p, C.c_int)
    assert draw(1, canvas.p, box, 12) and draw(1, canvas.p, box, 12)
    assert not draw(2, canvas.p, box, 12) and len(bitmaps.made) == 1 and not any(fb)
    assert tuple(bitmaps.made[0][0][:3]) == (299, 56, 299 * 4)
    for _, (x, y, w, h), dst in canvas.images:
        assert 0 <= x < x + w <= 299 and 0 <= y < y + h <= 56 and dst == (x + 38, y + 248, w, h)
    fw.fn('cover_blur__panel_gone', C.c_int, C.c_void_p, C.c_void_p)(1, None)
    assert len(fw.calls('bitmap_destroy')) == 1


def test_each_popup_blurs_the_screen_it_opens_over(fw):
    """One snapshot a dialog, even at the address of the one before it, and only its own close lets it go."""
    Config(fw, BLUR_0_=5)
    fw.fn('accent', C.c_int)()
    bitmaps, canvas = Bitmaps(fw), Canvas(fw)
    fb = screen_pixels(canvas)
    fw.mock('widget_on', lambda *_: 1)
    box = (C.c_int * 4)(38, 248, 299, 56)
    draw = fw.fn('popup_blur', C.c_int, C.c_void_p, C.c_void_p, C.c_void_p, C.c_int)
    gone = fw.fn('cover_blur__panel_gone', C.c_int, C.c_void_p, C.c_void_p)
    for n, (dialog, colour) in enumerate([(1, 0xffe00000), (1, 0xff0000e0), (2, 0xffe00000)], 1):
        fb[:] = [colour] * len(fb)
        canvas.images.clear()
        assert draw(dialog, canvas.p, box, 12) and len(bitmaps.made) == n
        gone(3, None)  # another window's
        assert draw(dialog, canvas.p, box, 12) and len(bitmaps.made) == n and len(fw.calls('bitmap_destroy')) == n - 1
        shown = canvas.images[-1][0]
        p = pixels_of(bitmaps, shown)[28][150]
        assert (p >> 16 & 255 > p & 255) == (colour == 0xffe00000)
        gone(dialog, None)
        assert len(fw.calls('bitmap_destroy')) == n


def service_rig(fw, icon, name='Spotify', images=None, **keys):
    t, ui, h, home = home_open(fw, **keys)
    row = ui.make(0, 'view')
    image, label = ui.make(row, 'image'), ui.make(row, 'hscroll_label')
    ui[image].image, ui[label].text = icon, name
    home.kind, home.row, home.row_image, home.row_label = PANE_SERVICE, row, image, label
    bitmaps, canvas = Bitmaps(fw, images), Canvas(fw)

    def paint():
        canvas.images.clear(), canvas.texts.clear()
        fw.fn('home_pane_paint', None, C.c_void_p, C.c_int, C.c_int, C.c_int, C.c_int)(canvas.p, 5, -3, HOME_PW, 294)
        assert canvas.fills[-1] == 0x12345678  # the LCD's fill back
    return t, ui, home, bitmaps, canvas, paint


def icon_at(t, side):
    return (0, 0, side, side), (5 + t['pane_svc_x'], -3 + t['pane_svc_y'], side, side)


def name_at(t):
    return 5, -3 + t['pane_count_y'], t['pane_count_w'], 24


def test_a_built_in_service_s_pane_is_its_icon_and_name(fw):
    t, ui, home, b, canvas, paint = service_rig(fw, 'stream_app')
    side = t['pane_svc_px']
    b.images['classic_light_stream_app'] = (side, side, rgba(1, 1, lambda x, y: (0, 0, 0, 0)))  # the build's, made at it
    paint()
    assert b.loads == ['classic_light_stream_app'] and not b.unloads  # the build's copy, at the pane's size
    assert [i[1:] for i in canvas.images] == [icon_at(t, side)] and not b.made  # drawn as it is: nothing scaled
    assert canvas.texts == [('Spotify', name_at(t), t['pane_count_px'])]


def test_a_card_app_s_icon_is_scaled_to_the_pane_once_and_its_file_let_go(fw):
    t, ui, home, b, canvas, paint = service_rig(fw, ICON, images={ICON: (64, 64, rgba(64, 64, lambda x, y: (5, 6, 7, 255)))})
    side = t['pane_svc_px']
    paint()
    assert canvas.images == [(home.svc, *icon_at(t, side))] and rect(home.svc)[:2] == (side, side)
    assert len(b.unloads) == 1  # the app's file leaves the image cache
    paint()
    assert canvas.images == [(home.svc, *icon_at(t, side))] and b.loads == [ICON] and len(b.made) == 1


PANE = 'file:///mnt/mmc/.mixtape/pane.png'
CLASSIC_MODERN = 3


def png_head(w, h):
    return b'\x89PNG\r\n\x1a\n\0\0\0\rIHDR' + struct.pack('>II', w, h)


def app_rig(fw, theme=CLASSIC, w=10, h=6, light=0, files=True):
    """Home's pane on the Shortcut row with a card app as the Shortcut, its pane.png a w x h white bar on clear."""
    t, ui, h_, home = home_open(fw, theme, SHORTCUT='0', SHORTCUT_APP='mixtape', LIGHT=str(light))
    home.kind = PANE_ROCKBOX
    Files(fw, {PANE[7:]: png_head(w, h)} if files else {})
    bitmaps, canvas = Bitmaps(fw, {PANE: (w, h, rgba(w, h, lambda x, y: (255, 255, 255, 255 if 0 < x < w - 1 else 0)))}), Canvas(fw)

    def paint():
        canvas.images.clear()
        fw.fn('home_pane_paint', None, C.c_void_p, C.c_int, C.c_int, C.c_int, C.c_int)(canvas.p, 5, -3, HOME_PW, 294)
    return t, home, bitmaps, canvas, paint


@pytest.mark.parametrize('theme', (CLASSIC, CLASSIC_MODERN))
def test_split_repaints_between_two_apps_and_falls_back_to_games(fw, theme):
    _, ui, h, home = home_open(fw, theme, SHORTCUT='0', SHORTCUT_APP='mixtape', PINNED_APP='beats')
    other = 'file:///mnt/mmc/.beats/pane.png'
    files = {path[7:]: png_head(8, 8) for path in (PANE, other)}
    Files(fw, files)
    bitmaps = Bitmaps(fw, {path: (8, 8, rgba(8, 8, lambda x, y: (255, 255, 255, 255))) for path in (PANE, other)})
    canvas = Canvas(fw)
    for name, path in [('img_rockbox', PANE), ('img_pinned', other), ('img_rockbox', PANE), ('img_pinned', None)]:
        ui.dirty.clear()
        home_row(fw, h.view, h.rows[name])
        assert ui.dirty == [pane_rect(fw, h)]
        if not path:
            Files(fw, {})
        fw.fn('home_pane_paint', None, C.c_void_p, C.c_int, C.c_int, C.c_int, C.c_int)(canvas.p, 0, 0, HOME_PW, 294)
        assert bitmaps.loads[-1] == (path or ('classic_light_icon_game' if theme == CLASSIC else 'flat_pane_icon_game'))


@pytest.mark.parametrize('theme, gear', [(CLASSIC, 'classic_light_icon_gear'), (CLASSIC_MODERN, 'flat_pane_icon_gear')])
def test_a_sleep_timer_shortcut_shows_the_gear_with_no_caption(fw, theme, gear):
    _, ui, h, home = home_open(fw, theme, SHORTCUT='13')
    assert home_row(fw, h.view, h.rows['img_rockbox']) == PANE_SLEEP
    bitmaps = Bitmaps(fw, {gear: (96, 96, (C.c_ubyte * (96 * 96 * 4))())})
    canvas = Canvas(fw)
    fw.fn('home_pane_paint', None, C.c_void_p, C.c_int, C.c_int, C.c_int, C.c_int)(canvas.p, 0, 0, HOME_PW, 294)
    assert bitmaps.loads == [gear] and len(canvas.images) == 1 and not canvas.texts


def test_a_card_app_s_pane_png_takes_the_games_icon_s_place_in_classic_s_look(fw):
    t, home, b, canvas, paint = app_rig(fw)
    paint()
    assert canvas.images == [(home.app, (0, 0, 96, 96), (5 + t['pane_icon_x'], -3 + t['pane_icon_y'], 96, 96))]
    assert b.loads == [PANE] and len(b.unloads) == 1  # the file leaves the image cache
    rows = pixels_of(b, home.app)
    bar = [p for p in rows[48][43:53]]  # the 10 x 6 bar, centred in the 96 px box: x 43-52, y 45-50
    assert bar[0] == 0 and bar[-1] == 0 and all(p & 0xffffff == 0xffffff for p in bar[1:-1])
    assert all(p == 0 for row in rows[:45] + rows[51:] for p in row)
    inner, edge = rows[47][47] >> 24, rows[47][44] >> 24
    assert 0 < inner < edge <= 255  # the gradient's fill, the outline over it at the clear's side
    paint()
    assert b.loads == [PANE] and len(canvas.images) == 1  # drawn from its copy


def test_an_apps_pane_png_put_on_the_card_since_shows_once_home_is_back_after_a_minute(fw):
    """docs/librespot.md: read when the row is first shown, and again once Home comes back a minute or more later."""
    _, home, bitmaps, canvas, paint = app_rig(fw, files=False)
    now = [100000]
    fw.mock('time_now_ms', lambda *_: now[0])
    fw.mock('fw_pthread_create', lambda *_: 11)  # the counts' thread, not this test's
    back = fw.fn('coverflow_home__home_counts', C.c_int, C.c_void_p)
    back(None)
    paint()
    bitmaps.loads.clear()
    paint()
    assert bitmaps.loads == ['classic_light_icon_game']
    Files(fw, {PANE[7:]: png_head(10, 6)})
    for later, shown in (30000, False), (60001, True):
        now[0] = 100000 + later
        back(None)
        bitmaps.loads.clear()
        paint()
        assert (PANE in bitmaps.loads) == shown, later


def test_a_card_app_s_icon_put_on_the_card_since_shows_once_home_is_back_after_a_minute(fw):
    """The App Store updates a card app's icon in place: its pane shows the new one once Home is back a minute later."""
    now = [100000]
    t, ui, home, b, canvas, paint = service_rig(fw, ICON, images={ICON: (52, 52, rgba(52, 52, lambda x, y: (200, 100, 50, 255)))})
    fw.mock('time_now_ms', lambda *_: now[0])
    fw.mock('fw_pthread_create', lambda *_: 11)  # the counts' thread, not this test's
    back = fw.fn('coverflow_home__home_counts', C.c_int, C.c_void_p)
    back(None)
    paint()
    old = pixels_of(b, home.svc)[20][20]
    b.images[ICON] = (52, 52, rgba(52, 52, lambda x, y: (5, 6, 7, 255)))
    now[0] += 60001
    back(None)
    paint()
    assert pixels_of(b, home.svc)[20][20] != old


@pytest.mark.parametrize('light, ink', ((0, 0xffffff), (1, 0x1e1c1c)))
def test_a_card_app_s_pane_png_in_the_flat_look_is_the_ink_whole(fw, light, ink):
    t, home, b, canvas, paint = app_rig(fw, CLASSIC_MODERN, light=light)
    paint()
    assert len(canvas.images) == 1 and canvas.images[0][0] == home.app
    assert {p for row in pixels_of(b, home.app) for p in row} == {0, 0xff000000 | ink}  # RGBA8888's bytes r, g, b, a


@pytest.mark.parametrize('w, h, fmt', [(0, 6, 1), (10, 0, 1), (97, 6, 1), (10, 97, 1), (10, 6, 0), (10, 6, 5)])
def test_pane_png_checks_the_decoded_bitmap_even_after_a_valid_header(fw, w, h, fmt):
    _, home, b, _, paint = app_rig(fw)
    b.images[PANE] = (w, h, b.images[PANE][2], fmt)
    paint()
    assert b.loads == [PANE, 'classic_light_icon_game'] and len(b.unloads) == 1
    assert not home.app and not b.made and not b.reads


def test_a_full_size_pane_png_keeps_an_outline_at_the_bitmap_edges(fw):
    _, home, b, _, paint = app_rig(fw, w=96, h=96)
    b.images[PANE] = (96, 96, rgba(96, 96, lambda x, y: (0, 0, 0, 255)))
    paint()
    rows = pixels_of(b, home.app)
    assert rows[1][1] >> 24 > rows[48][48] >> 24 > rows[94][94] >> 24 > 0
    for line in (rows[48], [row[48] for row in rows]):
        assert line[0] >> 24 > line[1] >> 24 and line[-1] >> 24 > line[-2] >> 24


@pytest.mark.parametrize('failure', ['create', 'read', 'write'])
def test_pane_png_falls_back_and_releases_only_the_locks_it_got(fw, failure):
    _, home, b, canvas, paint = app_rig(fw)
    b.images['classic_light_icon_game'] = (96, 96, rgba(1, 1, lambda x, y: (0, 0, 0, 0)))
    fail = {'create': 'bitmap_create_ex', 'read': 'bitmap_lock_buffer_for_read', 'write': 'bitmap_lock_buffer_for_write'}
    fw.mock(fail[failure], lambda *_: 0)
    paint()
    assert b.loads == [PANE, 'classic_light_icon_game'] and home.app_look == -1
    assert len(canvas.images) == len(b.unloads) == 1 and canvas.images[0][0] != home.app
    unlocked = [args[0] for _, args in fw.calls('bitmap_unlock_buffer')]
    assert unlocked == (b.unloads if failure == 'write' else [])
    paint()
    assert b.loads == [PANE, 'classic_light_icon_game', 'classic_light_icon_game']


@pytest.mark.parametrize('w, h, files', ((97, 6, True), (10, 97, True), (10, 6, False)))
def test_a_card_app_without_a_pane_png_that_fits_keeps_the_games_icon(fw, w, h, files):
    t, home, b, canvas, paint = app_rig(fw, w=w, h=h, files=files)
    b.images['classic_light_icon_game'] = (96, 96, rgba(1, 1, lambda x, y: (0, 0, 0, 0)))
    paint()
    assert b.loads == ['classic_light_icon_game'] and not home.app
    paint()
    assert b.loads == ['classic_light_icon_game'] * 2  # its file not looked for again


def test_a_service_icon_that_won_t_load_shows_the_card_apps_own(fw):
    t, ui, home, b, canvas, paint = service_rig(fw, 'stream_gone', images={'classic_light_stream_app': (90, 80, rgba(1, 1, lambda x, y: (0, 0, 0, 0)))})
    paint()
    assert b.loads == ['classic_light_stream_gone', 'classic_light_stream_app'] and not b.unloads
    assert [i[1:] for i in canvas.images] == [((0, 0, 90, 80), icon_at(t, 0)[1][:2] + (t['pane_svc_px'],) * 2)]
    b.images.clear()
    paint()
    assert not canvas.images and canvas.texts  # no icon at all: the name still shows


def test_a_long_service_name_shrinks_to_three_quarters_then_loses_its_end(fw):
    t, ui, home, b, canvas, paint = service_rig(fw, 'stream_app', name='Spotify Connect Receiver')
    paint()
    (text, box, px), = canvas.texts
    px0 = t['pane_count_px']
    assert box == name_at(t) and px <= px0 * 3 // 4
    assert text.endswith('…') and 'Spotify Connect Receiver'.startswith(text[:-1])
    assert len(text) * (px0 * 3 // 4) * .75 <= box[2] < (len(text) + 1) * (px0 * 3 // 4) * .75  # as much as fits


def test_a_service_s_pane_stays_when_its_page_closes(fw):
    """Return from a Streaming app's page: Home's foreground comes before its list names the row again, and the pane
    must not blank for that frame."""
    t, ui, home, b, canvas, paint = service_rig(fw, 'stream_app')
    side = t['pane_svc_px']
    b.images['classic_light_stream_app'] = (side, side, rgba(1, 1, lambda x, y: (0, 0, 0, 0)))
    paint()
    assert len(canvas.images) == 1 and len(canvas.texts) == 1
    ui.click(home.win, EVT_WINDOW_FOREGROUND)
    paint()
    assert len(canvas.images) == 1 and len(canvas.texts) == 1


def test_a_service_s_row_is_forgotten_on_return_once_row_preview_is_off(fw):
    t, ui, home, b, canvas, paint = service_rig(fw, 'stream_app', ROWPREVIEW='0')
    ui.click(home.win, EVT_WINDOW_FOREGROUND)
    assert not home.row


def test_no_service_row_or_name_draws_no_service(fw):
    t, ui, home, b, canvas, paint = service_rig(fw, 'stream_app', name='')
    ui[home.row_label].text = None
    paint()
    assert not canvas.texts
    home.row = 0
    paint()
    assert not canvas.images and not canvas.texts


# The pages' pieces, shared with navigation.c

def bar_title(fw, ui, scratch, width):
    """Classic's bar title, width px: a caption of n characters measures 10 n px."""
    bar = ui.make(0, 'hscroll_label', 0, 0, width, 30)
    C.c_void_p.from_address(C.addressof(fw.var('st', C.c_char)) + scratch['bar_title']).value = bar
    fw.mock('widget_get_canvas', lambda *_: 0x1234)
    fw.mock('canvas_measure_text', lambda c, s, n, *_: float(n * 10))


def page_title(fw, body, caption, n):
    return fw.fn('page_title', C.c_void_p, C.c_void_p, C.c_char_p, C.c_int)(body, caption, n)


def test_minimal_s_page_title_is_its_own_row(fw):
    t = themed(fw, MINIMAL)
    ui = Ui(fw)
    title = page_title(fw, ui.make(0, 'view'), b'Albums', 3)
    assert ui.at(title) == (t['page_x'], 0, 375 - 2 * t['page_x'], t['page_title_h']) and ui[title].text == 'Albums'
    assert ui[title].visible and not ui[title].name  # nothing for a bar to read


@pytest.mark.parametrize('rows, width, hidden', ((3, 200, True), (3, 40, False), (0, 200, False)))
def test_classic_s_bar_holds_the_caption_unless_it_is_all_the_page_says_or_won_t_fit(fw, scratch, rows, width, hidden):
    t = themed(fw, CLASSIC)
    ui = Ui(fw)
    bar_title(fw, ui, scratch, width)
    title = page_title(fw, ui.make(0, 'view'), b'Albums', rows)
    assert ui[title].name == '_page_title' and ui[title].text == 'Albums'  # what the bar reads
    assert ui[title].visible == (not hidden)
    if not hidden:  # the page's first line, a row high, in the page's text column
        x, y, w, h = ui.at(title)
        assert (x, y, h) == (fw.fn('page_x', C.c_int)(), 0, t['page_row']) and x + w == 375 - x


def page_list_or(fw, page, body, name, none, n, item_h=48):
    return fw.fn('page_list_or', C.c_void_p, C.c_void_p, C.c_void_p, C.c_char_p, C.c_char_p, C.c_int, C.c_int)(
        page, body, name, none, n, item_h)


@pytest.mark.parametrize('theme', (MINIMAL, CLASSIC))
def test_an_empty_page_says_so_and_a_bar_still_reads_its_name(fw, theme):
    themed(fw, theme)
    ui = Ui(fw)
    page = ui.make(0, 'window')
    body = ui.make(page, 'view')
    page_list_or(fw, page, body, b'Most Played', b'No plays yet', 0)
    labels = ui.of('hscroll_label', body)
    assert [ui[w].text for w in labels if ui[w].visible] == ['No plays yet']
    read = [ui[w].text for w in labels if ui[w].name == '_page_title' and not ui[w].visible]
    assert read == (['Most Played'] if theme == CLASSIC else [])
    assert ui.at(ui.of('list_view', body)[0])[3] == 0  # no rows


@pytest.mark.parametrize('n, rows', ((3, 3), (30, None)))
def test_a_page_list_s_rows_run_from_its_title_to_the_page_s_bottom_or_its_last_row(fw, n, rows):
    t = themed(fw, MINIMAL)
    ui = Ui(fw)
    page = ui.make(0, 'window')
    body = ui.make(page, 'view')
    view = page_list_or(fw, page, body, b'Albums', b'None', n)
    lv, row = ui[view].parent, t['page_row']
    room = fw.fn('client_h', C.c_int)() - t['page_title_h']
    assert ui.at(lv) == (0, t['page_title_h'], 375, rows * row if rows else room)
    assert ui[lv].props['item_height'] == row and ui[view].props['virtual_h'] == n * row and ui[view].props['yslidable'] == 1
    assert [ui[w].text for w in ui.of('hscroll_label', body)] == ['Albums'] and ui[body].visible


def page_row_detail(fw, view, index, caption, detail, click=0x1234, into=False):
    name = 'page_row_detail_into' if into else 'page_row_detail'
    return fw.fn(name, C.c_void_p, C.c_void_p, C.c_int, C.c_char_p, C.c_char_p, C.c_void_p)(view, index, caption, detail, click)


@pytest.mark.parametrize('theme', (MINIMAL, CLASSIC))
def test_a_row_with_a_detail_puts_its_caption_over_it_in_the_page_s_text_column(fw, theme):
    t = themed(fw, theme)
    ui = Ui(fw)
    item = page_row_detail(fw, ui.make(0, 'scroll_view'), 2, b'Song', b'3 plays')
    h = t['page_detail']
    assert ui.at(item) == (0, 2 * h, 375, h) and ui.handlers(item) == [(0x1234, 2)]  # the third of the taller rows
    caption, detail = ui.of('hscroll_label', item)
    assert (ui[caption].text, ui[detail].text) == ('Song', '3 plays')
    (cx, cy, cw, ch), (dx, dy, dw, dh) = ui.at(caption), ui.at(detail)
    x = fw.fn('page_x', C.c_int)()
    assert cx == dx == x and cw == dw == 375 - 2 * x  # page_x's text column, its margins even
    assert 2 * cy + ch < 2 * dy + dh and cy + ch <= h and dy + dh <= h  # the caption over the detail, both ending in the row
    grey = ui[detail].props['style:normal:text_color'] & 0xffffffff
    r, g, b, a = (grey >> s & 255 for s in (0, 8, 16, 24))
    assert a == 255 and r == g == b < 255  # stock's second line: an opaque grey, dimmer than the caption's white
    assert ui[item].name == ('_page_tall' if t['sep'] else '')  # its separators' row


@pytest.mark.parametrize('theme', (MINIMAL, CLASSIC))
def test_an_empty_detail_centres_the_caption_above_the_theme_s_separators(fw, theme):
    t = themed(fw, theme)
    ui = Ui(fw)
    item = page_row_detail(fw, ui.make(0, 'scroll_view'), 0, b'Song', b'')
    over = ui.of('hscroll_label', page_row_detail(fw, ui.make(0, 'scroll_view'), 0, b'Song', b'3 plays'))[0]
    caption, detail = ui.of('hscroll_label', item)
    h, sep = t['page_detail'], len(t['sep'])
    _, y, _, ch = ui.at(caption)
    assert ui.at(caption)[::2] == ui.at(over)[::2]  # the same text column
    if sep:
        assert 2 * y + ch == h - sep  # centred in the row above its separators
    else:
        assert ui.at(caption) == ui.at(over)  # where it stands over a detail
    assert ui[detail].text == ''  # kept for whoever writes it


CHEVRON_GLYPH = 322  # row_into: stock's list_into glyph spans x 322 to 332 on a full-width row, as on the Library's


@pytest.mark.parametrize('theme', (MINIMAL, CLASSIC))
def test_a_row_into_another_page_ends_its_labels_before_the_chevron(fw, theme):
    t = themed(fw, theme)
    ui = Ui(fw)
    view = ui.make(0, 'scroll_view')
    item = page_row_detail(fw, view, 1, b'Albums', b'', into=True)
    h, sep, x = t['page_detail'], len(t['sep']), fw.fn('page_x', C.c_int)()
    caption, detail = ui.of('hscroll_label', item)
    (cx, cy, cw, ch), (dx, _, dw, _) = ui.at(caption), ui.at(detail)
    assert cx == dx == x and 2 * cy + ch == h - sep  # centred in the row (above any separators), beside the chevron
    assert cw == dw > 0 and x + cw <= CHEVRON_GLYPH  # both labels end before its glyph
    chevron, = ui.of('image', item)
    vx, vy, vw, vh = ui.at(chevron)
    assert vx <= CHEVRON_GLYPH and CHEVRON_GLYPH + 10 <= vx + vw <= 375 and (vy, vh) == (0, h)  # the glyph in it, a row high
    assert ui[chevron].image == 'list_into' and ui[chevron].visible == (not t['chevron_sel'])  # else the selection's
    fw.fn('page_row_into', None, C.c_void_p, C.c_int, C.c_char_p, C.c_void_p)(view, 2, b'Songs', 0)
    row = ui[view].kids[-1]
    lx, ly, lw, lh = ui.at(ui.of('hscroll_label', row)[0])
    assert ui.at(row)[3] == t['page_row'] and (lx, ly, lh) == (x, 0, t['page_row']) and 0 < lw <= CHEVRON_GLYPH - x


@pytest.mark.parametrize('theme', (MINIMAL, CLASSIC))
def test_a_level_slides_in_from_the_side_it_comes_from_where_the_theme_moves_levels(fw, theme):
    t = themed(fw, theme)
    ui = Ui(fw)
    lv = ui.make(0, 'list_view', 30, 48, 375, 200)
    view = ui.make(lv, 'scroll_view')
    push = fw.fn('page_push', C.c_int, C.c_void_p, C.c_int)
    ms = t['motion.inplace.ms']
    if not ms:
        assert push(view, 1) == 0 and ui.at(lv)[0] == 30 and not ui.animators
        return
    assert push(view, 1) == 1 and ui.at(lv)[0] == 375  # from its rest at 0, a width to the right
    assert ui.animators == [(lv, ms, t['motion.inplace.easing'], 'x')]
    assert push(view, -1) == 1 and ui.at(lv)[0] == -375
    assert push(view, 0) == 0 and push(None, 1) == 0 and len(ui.animators) == 2
    ui.animate = False
    assert push(view, 1) == 0 and ui.at(lv)[0] == 0  # no animator: the list at x 0


# The covers' captions

class Th(C.Structure):
    _fields_ = [*((k, C.c_float) for k in 'pos vel goal lead lead_v rate tau ticks seen seen_lead stretch'.split()),
                *((k, C.c_uint) for k in 'at tick_at edge_at letter_at'.split()),
                *((k, C.c_int) for k in 'raw on finger held dir dead early clicked bounced capped jump beat jump_to lean fold'.split()),
                ('fold_at', C.c_uint), *((k, C.c_float) for k in 'enter fold_off fold_vel hold_lead hold_run hold_xrun hold_xs'.split()),
                ('hold_k', C.c_int), ('arch', C.c_float), ('seen_arch', C.c_float)]


def captions(fw, theme, scoped=0, albums=(('Abbey', 'Beatles'), ('Help', 'Beatles')), also=0, appearing=0, favs=0):
    t = themed(fw, theme)
    ui = Ui(fw)
    recs = [Rec(n, artist=a) for n, a in albums]
    deque_of(fw, recs)
    c = cf(fw)
    c.albums, c.scoped, c.screen, c.also, c.appearing, c.favs = 0x5000, scoped, COVERS, also, appearing, favs
    c.slide = ui.make(0, 'slide_menu')
    cards = (bool(also) and not appearing) + (bool(favs) and not appearing) + (len(recs) > 1) if scoped == ARTIST_ALBUMS else scoped != 0
    for _ in range(len(recs) + cards):
        ui.make(c.slide, 'image')
    c.name, c.artist = ui.make(0, 'hscroll_label'), ui.make(0, 'hscroll_label')
    return t, ui, c, fw.fn('titles', None, C.c_uint)


def test_the_captions_name_the_centre_album_and_its_artist(fw):
    _, ui, c, titles = captions(fw, MINIMAL)
    titles(1)
    assert (ui[c.name].text, ui[c.artist].text) == ('Help', 'Beatles') and c.titled == 2
    assert ui[c.name].props['xoffset'] == 0 and ui[c.artist].props['xoffset'] == 0
    ui[c.name].text = 'stale'
    titles(1)
    assert ui[c.name].text == 'stale'  # once each time it changes
    assert 'style:normal:font_name' not in ui[c.name].props  # Minimal's captions keep the style's face


# An artist's covers: Also Appears On… only while there are albums it appears on and its own show, then All
# albums; with none, All Albums alone, as before; their own All Albums while those albums show.
@pytest.mark.parametrize('scoped, also, appearing, at, card', ((ARTIST_ALBUMS, 0x6000, 0, 2, 'Also Appears On\u2026'),
                                                               (ARTIST_ALBUMS, 0x6000, 0, 3, 'All Albums'),
                                                               (ARTIST_ALBUMS, 0, 0, 2, 'All Albums'),
                                                               (ARTIST_ALBUMS, 0x6000, 1, 2, 'All Albums'), (2, 0, 0, 2, 'Sort: Rating')))
def test_the_card_after_the_albums_is_named_for_what_it_does(fw, scoped, also, appearing, at, card):
    _, ui, c, titles = captions(fw, MINIMAL, scoped, also=also, appearing=appearing)
    c.sort = SORT_RATING
    titles(at)
    assert (ui[c.name].text, ui[c.artist].text) == (card, '')


# An artist with songs in My Fav: Favourites after Also Appears On… (when it has one), before All Albums; none while
# the albums it appears on show.
@pytest.mark.parametrize('also, appearing, cards', ((0x6000, 0, ['Also Appears On\u2026', 'Favourites', 'All Albums']),
                                                   (0, 0, ['Favourites', 'All Albums']),
                                                   (0x6000, 1, ['All Albums'])))
def test_an_artist_s_favourites_have_a_card_of_their_own(fw, also, appearing, cards):
    _, ui, c, titles = captions(fw, MINIMAL, ARTIST_ALBUMS, also=also, appearing=appearing, favs=0x7000)
    named = []
    for at in range(2, 2 + len(cards)):
        titles(at)
        named.append(ui[c.name].text)
    assert named == cards


def test_classic_s_captions_are_in_now_playing_s_face(fw):
    t, ui, c, titles = captions(fw, CLASSIC)
    titles(0)
    for w in (c.name, c.artist):
        assert ui[w].props['style:normal:font_name'] == 'classic-light' and ui[w].props['style:normal:font_size'] == t['font_px[ROLE_NP]']


@pytest.mark.parametrize('state', ('covers', 'thumb', 'tracks', 'gone'))
def test_the_captions_catch_up_with_the_frame_after_the_paint(fw, state):
    _, ui, c, titles = captions(fw, MINIMAL)
    fw.var('fx', Fx).c = 1
    c.title_timer = 7
    if state == 'thumb':
        fw.var('th', Th).on = 1
    elif state == 'tracks':
        c.screen = TRACKS
    elif state == 'gone':
        c.slide = 0
    assert fw.fn('retitle', C.c_int, C.c_void_p)(None) == 0 and not c.title_timer
    assert ui[c.name].text == ('Help' if state == 'covers' else None)


# The flip's panel paint, shared with navigation.c's hold menu

@pytest.mark.parametrize('light', (0, 1))
def test_the_panel_s_paper_header_shadow_and_border(fw, light):
    themed(fw, CLASSIC, LIGHT=str(light))
    canvas = Canvas(fw)
    paint = fw.fn('coverflow_panel_paint', None, C.c_void_p, C.c_int, C.c_int, C.c_int, C.c_int, C.c_int)
    paint(canvas.p, 40, 9, 57, 285, 0)
    paper, *head = canvas.rects
    assert paper[1:] == (40, 9, BACK_W, 285) and paper[0] >> 24 == 255 and bool(paper[0] & 0xffffff) == bool(light)
    assert [r[1:] for r in head] == [(40, 9 + j, BACK_W, 1) for j in range(57)]
    assert len({r[0] >> 24 for r in head}) == 1  # one alpha all the way down
    assert all(r[0] >> 16 & 255 > max(r[0] >> 8 & 255, r[0] & 255) for r in head)  # a blue: RGBA8888, b the third byte
    for s in (0, 8, 16):  # lighter row by row
        assert [r[0] >> s & 255 for r in head] == sorted(r[0] >> s & 255 for r in head)
    assert head[-1][0] != head[0][0]
    canvas.rects.clear()
    paint(canvas.p, 40, 9, 57, 285, 1)
    shadow, border = canvas.rects[:8], canvas.rects[8:]
    assert [r[1:] for r in shadow] == [(40, 9 + 55 + j, BACK_W, 1) for j in range(8)]  # over the header's foot and the rows
    alpha = [r[0] >> 24 for r in shadow]
    assert all(not r[0] & 0xffffff for r in shadow) and alpha[0] == alpha[-1] == 0 and max(alpha) > 0
    assert [r[1:] for r in border] == [(39, 8, BACK_W + 2, 1), (39, 9 + 285, BACK_W + 2, 1), (39, 9, 1, 285), (40 + BACK_W, 9, 1, 285)]
    assert len({r[0] for r in border}) == 1 and border[0][0] >> 24 == 255  # one opaque colour all round
    assert (border[0][0] & 255 > 0x80) == bool(light)


# The album panel's rows: the title runs to the length's text, not to the box reserved for it

def panel_row(fw, text, canvas=1):
    """panel_fit on two fake widgets, the length's box 66 wide (88 from an hour) and the title's 194; a character measures 10 px."""
    wide = (C.c_uint * (len(text) + 1))(*map(ord, text))
    title, time = bytearray(0x80), bytearray(0x80)
    for w, (width, height) in ((title, (194, 45)), (time, (88 if len(text) > 5 else 66, 45))):
        C.c_int.from_buffer(w, O['W_W']).value, C.c_int.from_buffer(w, O['W_H']).value = width, height
    bufs = {C.addressof((C.c_char * 0x80).from_buffer(w)): w for w in (title, time)}
    fw.mock('widget_get_canvas', lambda *a: 0x1000 * canvas)
    fw.mock('widget_get_text', lambda *a: C.addressof(wide))
    fw.mock('canvas_measure_text', lambda c, s, n, *a: 10.0 * n)
    fit = fw.fn('coverflow__panel_fit', None, C.c_void_p, C.c_void_p, C.c_uint)
    fit(C.addressof((C.c_char * 0x80).from_buffer(title)), C.addressof((C.c_char * 0x80).from_buffer(time)), len(text))
    return list(bufs.values()), fw.calls('widget_resize'), fw.calls('widget_move_resize'), title, time


@pytest.mark.parametrize('text,w', [('4:01', 40), ('14:57', 50), ('1:02:03', 70)])
def test_a_panel_title_runs_to_its_length_s_own_text(fw, text, w):
    _, resize, move, title, time = panel_row(fw, text)
    gap, box = 8, w + 4  # hscroll_label paints in its width less two 2 px margins, and scrolls a text wider than that
    assert [a[1:3] for _, a in resize] == [(BACK_W - 12 - box - gap - 12, 45)]  # from x 12, ending gap before the box
    assert [a[1:5] for _, a in move] == [(BACK_W - 12 - box, 0, box, 45)]  # the length stays at the right margin


def test_a_panel_length_too_wide_for_its_reserve_keeps_it(fw):
    _, resize, move, *_ = panel_row(fw, '10:00:00')  # 80 px and its margins against the 88 px reserve: 84 fits
    assert [a[3] for _, a in move] == [84]
    _, resize, move, *_ = panel_row(fw, '100:00:00')  # 90 px: left alone
    assert len(resize) == 1 and len(move) == 1


def test_a_panel_row_keeps_its_reserve_with_no_canvas(fw):
    _, resize, move, *_ = panel_row(fw, '4:01', canvas=0)
    assert not resize and not move


# A playlist's songs whose file is gone (a moved or renamed file's old row, which stock's playlist table keeps)

PLAYLISTS, PANEL_MUTED = 4, C.c_int(0xffaaaaaa).value


def playlist_panel(fw, files, card=True):
    """Classic's panel over a playlist of five songs, the files on the card those in files; its Ui, items, songs and
    their Songs, which keeps the records alive."""
    from test_nav_library_pages import Songs, Ui as PageUi
    ui = PageUi(fw)
    song = Songs()
    themed(fw, CLASSIC)
    tracks = [song(b'/mnt/mmc/%d.flac' % i, b'Song %d' % i) for i in range(5)]
    staging = fw.var('fw_ctx_tools_pdeq_directory', C.c_uint)
    fw.mock('getMusicByPlayList', lambda *_: ui.deques[staging.value].extend(tracks) or len(tracks))
    have = {f'/mnt/mmc/{i}.flac' for i in files} | ({'/tmp/mmc_add'} if card else set())
    fw.mock('fw_access', lambda path, *_: 0 if C.string_at(path).decode() in have else -1)
    fw.mock('bitmap_create_ex', lambda *_: libc.calloc(1, 0x48))
    c = cf(fw)
    page = ui.new('window_create', 0, 0, 0, 0, 0)
    c.page, c.body, c.covers, c.scoped, c.album = page, page, ui.new('view', page, 0, 0, 0, 0), PLAYLISTS, 0
    fw.var('fx', Fx).frame = 1
    c.albums = ui.deques.new([song(title=b'Mix', disc=3)])
    fw.fn('coverflow__to_tracks', C.c_int, C.c_void_p)(None)
    items = ui.kids[ui.view(page)]
    assert len(items) == 5
    return ui, items, tracks, song


def test_a_playlist_s_gone_song_is_dimmed_and_marked_missing(fw):
    ui, items, *_ = playlist_panel(fw, files=(0, 2, 4))
    assert [ui.text[ui.kids[w][1]] for w in items] == ['', 'Missing', '', 'Missing', '']  # else the artist's line
    titles = [ui.kids[w][0] for w in items]
    assert [ui.props.get((t, 'style:normal:text_color')) for t in titles] == [None, PANEL_MUTED, None, PANEL_MUTED, None]
    assert len([c for c in fw.calls('fw_access') if C.string_at(c[1][0]).startswith(b'/mnt/mmc/')]) == 5  # once a row


def test_a_playlist_song_plays_the_playlist_without_its_gone_ones(fw):
    ui, items, tracks, _ = playlist_panel(fw, files=(0, 2, 4))
    ui.handler(items[2], EVT_CLICK)()
    assert ui.played == [([tracks[0], tracks[2], tracks[4]], 1, 0xf001)]  # the row's own place among those left
    assert len([c for c in fw.calls('fw_access') if C.string_at(c[1][0]).startswith(b'/mnt/mmc/')]) == 6  # its own file


def test_a_playlist_song_back_since_its_panel_opened_plays_too(fw):
    ui, items, tracks, _ = playlist_panel(fw, files=(0, 4))
    fw.mock('fw_access', lambda *_: 0)  # 2 is back
    ui.handler(items[2], EVT_CLICK)()
    assert ui.played == [([tracks[0], tracks[2], tracks[4]], 1, 0xf001)]


@pytest.mark.parametrize('card, said', [(True, 'File not found'), (False, 'Storage unavailable')])
def test_a_gone_playlist_song_says_why_it_doesn_t_play(fw, card, said):
    ui, items, *_ = playlist_panel(fw, files=(0,), card=card)
    ui.handler(items[1], EVT_CLICK)()
    assert not ui.played and ui.text[cf(fw).title] == said


# Classic's landing (coverflow_land.c): its state from the click to the hand-over, on the device path. test/coverflow.py
# runs it from the panel's click on the host; here the tick and the paint over Now Playing's window, with the C's own
# buffers (calloc'd: land_end frees them).

from test_nav_loop import Clock, Flip, Land  # noqa: E402
import test_nav_paint  # noqa: E402  its theme(): the settings the C reads

W_W, CANVAS_LCD, LCD_FILL_COLOR, REC_PATH = O['W_W'], O['CANVAS_LCD'], O['LCD_FILL_COLOR'], O['REC_PATH']
FLIP_H, BACK_W, BACK_H = 294, 294, 285
RET_REPEAT = 8


def test_the_landing_turns_from_its_click_until_its_motion_ends(fw):
    clock = Clock(fw, 1000)
    land, flip = fw.var('coverflow_land__land', Land), fw.var('fl', Flip)
    turning, landing, end = fw.fn('coverflow_turning', C.c_int), fw.fn('coverflow_landing', C.c_int), fw.fn('coverflow_land__land_end', None)
    assert not turning() and not landing()
    flip.dir = 1
    assert turning() and not landing()
    flip.dir = 0
    land.front, land.ms = libc.calloc(4, 1), -1  # clicked, no paint yet
    assert turning() and landing()
    land.ms, land.t0, land.len = 0, 1000, 400
    clock.now = 1399
    assert turning()
    clock.now = 1400
    assert not turning() and landing()  # held
    land.frame = libc.calloc(0x48, 1)
    end()
    assert not landing() and len(fw.calls('bitmap_destroy')) == 1
    end()
    assert len(fw.calls('bitmap_destroy')) == 1  # nothing left to free


class Run:
    """A landing past its press, over Now Playing's window win: the tick and the paint, the clock, the queue's song."""
    def __init__(self, fw, mcl, path=b'/mnt/mmc/a.flac'):
        test_nav_paint.theme(fw, test_nav_paint.CLASSIC)
        self.fw, self.clock = fw, Clock(fw, 1000)
        self.land = land = fw.var('coverflow_land__land', Land)
        self.win, self.art, self.px = C.create_string_buffer(0x100), C.create_string_buffer(0x100), (C.c_uint * (375 * FLIP_H))()
        struct.pack_into('<ii', self.art, W_W, 178, 218)
        self.lcd, self.canvas = C.create_string_buffer(0x200), C.create_string_buffer(0x100)
        struct.pack_into('<Q', self.canvas, CANVAS_LCD, C.addressof(self.lcd))
        struct.pack_into('<I', self.lcd, LCD_FILL_COLOR, 0x12345678)
        self.path, self.rec = C.create_string_buffer(path), C.create_string_buffer(0x100)
        struct.pack_into('<Q', self.rec, REC_PATH, C.addressof(self.path))
        land.from_[:] = [40, 9, BACK_W, BACK_H]
        land.to[:] = [16, 22, 178]
        land.len, land.travel, land.out_ms, land.np_at, land.np_ms = 400, 55, 110, 90, 100
        land.win, land.art = C.addressof(self.win), C.addressof(self.art)
        land.frame, land.back, land.front = libc.calloc(0x48, 1), libc.calloc(BACK_W * BACK_H, 4), libc.calloc(160 * 160, 4)
        land.path, land.ms, land.at = fw.fn('coverflow_land__song_key', C.c_uint, C.c_void_p)(self.rec), -1, 1000
        self.top, self.pressed, self.timer = land.win, 0, 7
        fw.mock('window_manager_get_top_window', lambda *_: self.top)
        fw.mock('window_manager_get_pointer_pressed', lambda *_: self.pressed)
        fw.mock('timer_add', lambda *_: self.timer)
        fw.var('fw_ctx_mcl_pdeqplaylist', C.c_void_p).value = 1  # the queue: one song, the landing's
        fw.mock('fw_deque_size', lambda *_: 1)
        fw.mock('fw_deque_at', lambda *_: C.addressof(self.rec))
        fw.mock('bitmap_lock_buffer_for_write', lambda *_: C.addressof(self.px))
        fw.mock('bitmap_lock_buffer_for_read', lambda *_: C.addressof(self.px))
        fw.mock('bitmap_get_line_length', lambda *_: 375 * 4)
        self.tick_fn = fw.fn('coverflow_land__land_tick', C.c_int, C.c_void_p)
        self.paint_fn = fw.fn('land_paint', None, C.c_void_p, C.c_void_p)

    def tick(self, at):
        self.clock.now = at
        return self.tick_fn(None)

    def run_to(self, at):  # the motion's ticks on time, every 16 ms, to at: the last one's return
        ret = None
        while self.clock.now < at:
            ret = self.tick(min(self.clock.now + 16, at))
        return ret

    def paint(self, at=None, w=None):
        if at is not None:
            self.clock.now = at
        draws, fills = len(self.fw.calls('canvas_draw_image')), len(self.fw.calls('canvas_fill_rect'))
        self.paint_fn(w or self.land.win, C.addressof(self.canvas))
        return len(self.fw.calls('canvas_draw_image')) - draws, len(self.fw.calls('canvas_fill_rect')) - fills

    def invalidated(self):
        return self.fw.calls('widget_invalidate_force')[-1][1][:2]


def test_the_landing_runs_from_its_first_paint_and_hands_over(fw, mcl):
    run = Run(fw, mcl)
    land, win = run.land, run.land.win
    assert run.tick(1500) == RET_REPEAT  # no paint yet: it waits
    assert run.paint(w=C.addressof(run.art)) == (0, 0)  # only its window's paint
    assert run.paint(2000) == (1, 0) and land.t0 == 2000 and land.got == 1  # ms 0, opaque: the whole frame
    assert run.tick(2016) == RET_REPEAT and run.invalidated() == (win, 0) and land.back
    assert run.run_to(2120) == RET_REPEAT and run.invalidated() == (win, 0) and not land.back  # veiled; face up
    assert run.paint() == (1, 1)  # the veil and the face: the art's box is land_art's, under the page dots
    assert run.run_to(2216) == RET_REPEAT and run.paint() == (1, 0)
    assert run.run_to(2300) == RET_REPEAT and run.invalidated()[1]  # only the face's boxes now
    assert run.run_to(2400) == 0 and land.timer == 7 and land.got == 2  # landed: the hold's tick
    assert run.paint() == (0, 0)  # nothing over Now Playing's children: the landed frame is land_art's
    assert run.tick(2450) == RET_REPEAT  # Now Playing's art not this song's yet
    assert run.tick(4400) == 0 and not land.front and run.invalidated() == (C.addressof(run.art), 0)


def test_a_late_tick_slows_the_landing(fw, mcl):  # more than two ticks late: one tick on from the frame, t0 slid
    run = Run(fw, mcl)
    land = run.land
    run.paint(2000)
    assert run.tick(2050) == RET_REPEAT and (land.ms, land.t0) == (16, 2034)
    assert run.tick(2066) == RET_REPEAT and (land.ms, land.t0) == (32, 2034)
    assert run.tick(2098) == RET_REPEAT and (land.ms, land.t0) == (64, 2034)  # two ticks: its own step
    assert run.tick(2198) == RET_REPEAT and (land.ms, land.t0) == (80, 2118)
    assert run.run_to(2517) == RET_REPEAT and land.ms == 399
    assert run.tick(2518) == 0 and land.got == 2 and land.t0 == 2118  # landed at the slid t0's 400
    assert run.tick(4517) == RET_REPEAT and run.tick(4518) == 0 and not land.front  # the hold: its own 2000 from there


@pytest.mark.parametrize('case', ['pressed', 'top', 'song', 'cue', 'none', 'dark', 'no_hold_timer'])
def test_the_landing_ends_at_once(fw, mcl, case):
    run = Run(fw, mcl)
    if case == 'dark':
        assert run.tick(2999) == RET_REPEAT and run.tick(3000) == 0 and not run.land.front  # no first paint within LAND_FIRST_PAINT_MS
        return
    run.paint(1000)
    if case == 'no_hold_timer':
        run.timer = 0
        assert run.run_to(1400) == 0 and not run.land.front
        return
    run.pressed = case == 'pressed'
    run.top = 0 if case == 'top' else run.top
    if case == 'song':
        run.path.value = b'/mnt/mmc/b.flac'
    if case == 'cue':  # the next track of a CUE image: the same path
        struct.pack_into('<i', run.rec, O['REC_CUE_START'], 240)
    if case == 'none':
        fw.mock('fw_deque_size', lambda *_: 0)
    assert run.tick(1100) == 0 and not run.land.front and run.invalidated() == (run.land.win or C.addressof(run.win), 0)


@pytest.mark.parametrize('scope, name', [(ARTIST_ALBUMS, 'artistinfo_page'), (PLAYLISTS, 'playlist_page')])
@pytest.mark.parametrize('between', [None, 'other_page'])
def test_return_from_scoped_covers_closes_only_the_page_directly_under_them(fw, scope, name, between):
    ui, c = Ui(fw), cf(fw)
    under = ui.make(ui.wm, 'window')
    ui[under].name = name
    if between:
        ui[ui.make(ui.wm, 'window')].name = between
    c.scoped, c.screen, c.page = scope, COVERS, ui.make(ui.wm, 'window')
    ui.top = c.page
    order = []
    fw.mock('window_manager_close_window_force', lambda wm, win, *_: order.append(win))
    fw.mock('navigator_back', lambda *_: order.append('back'))
    event = (C.c_int * 16)()
    event[O['EVENT_KEY'] // 4] = O['KEY_RETURN']
    assert fw.fn('coverflow__keyup', C.c_int, C.c_void_p, C.c_void_p)(None, event) == 11
    assert order == (['back'] if between else [under, 'back'])


@pytest.mark.parametrize('x, y, captured', [(-40, 26, True), (41, 26, True), (-41, 26, False), (42, 26, False),
                                            (0, -1, False), (0, 310, True), (0, 311, False)])
def test_the_panel_snapshot_crops_the_translated_screen_and_pads_missing_rows(fw, x, y, captured):
    canvas, ui = Canvas(fw), Ui(fw)
    fb = screen_pixels(canvas)
    c, fl = cf(fw), fw.var('fl', Flip)
    c.page = ui.make(ui.wm, 'window', x, y, 375, 294)
    fl.panel = ui.make(c.page, 'view', 40, 9, BACK_W, BACK_H)
    out = (C.c_uint * (BACK_W * BACK_H))()
    fl.back = C.addressof(out)
    if captured:
        start = (9 + y) * 375 + 40 + x
        fb[start], fb[start + BACK_W - 1] = 0x112233, 0x445566
    fw.mock('canvas_offline_create', lambda *_: canvas.p)
    assert fw.fn('flip_capture', C.c_int)() == captured
    assert not ui[fl.panel].visible and len(fw.calls('canvas_offline_destroy')) == 1
    if captured:
        assert out[0] == 0xff112233 and out[BACK_W - 1] == 0xff445566
    if not captured or y == 310:
        assert set(out[BACK_W:]) == {0xff000000}
        if not captured:
            assert out[0] == 0xff000000


@pytest.mark.parametrize('over, acts', [(None, True), ('window', False), ('dialog', True)])
def test_a_return_under_a_page_not_yet_taking_keys_is_dropped(fw, over, acts):
    """keyup: a page opened over Cover Flow's (Now Playing from a pick) takes keys only from its open event, after the
    pass's input. A Return before then still comes to Cover Flow's page, which drops it: it would turn the panel back
    unseen. Under a dialog or a toast the Return is Cover Flow's, as on its own."""
    ui, c, flip = Ui(fw), cf(fw), fw.var('fl', Flip)
    c.page, flip.panel = ui.make(0, 'window'), ui.make(0, 'view')
    ui.top = ui.make(0, over) if over else c.page
    e = (C.c_int * 16)()
    e[O['EVENT_KEY'] // 4] = O['KEY_RETURN']
    assert fw.fn('coverflow__keyup', C.c_int, C.c_void_p, C.c_void_p)(None, e) == 11  # RET_STOP
    assert bool(ui.timer(address(fw, 'coverflow__flip_close'))) == acts


def test_the_landing_goes_with_its_window(fw, mcl):
    run = Run(fw, mcl)
    gone = fw.fn('coverflow_land__land_gone', C.c_int, C.c_void_p, C.c_void_p)
    assert gone(C.addressof(run.art), None) == 0 and run.land.front  # another window's
    assert gone(C.addressof(run.win), None) == 0 and not run.land.front


def test_the_landing_s_art_is_drawn_in_the_art_s_own_paint(fw, mcl):
    """land_art, from coverflow_slant: the art's box in the paper (Now Playing's own art not shown), once landed the
    landed frame at the art's place; what Now Playing paints after the art (the page dots) stays on top."""
    run = Run(fw, mcl)
    art, land = run.fw.fn('land_art', None, C.c_void_p, C.c_void_p), run.land
    fills = lambda: [c[1][1:5] for c in fw.calls('canvas_fill_rect')]
    art(land.win, C.addressof(run.canvas))
    assert not fills() and not fw.calls('canvas_draw_image')  # another widget's paint
    run.paint(2000)
    run.run_to(2200)
    before = len(fw.calls('canvas_draw_image'))
    art(land.art, C.addressof(run.canvas))
    assert fills()[-1] == (0, 0, 178, 218) and len(fw.calls('canvas_draw_image')) == before  # in the motion: paper
    run.run_to(2400)
    rects = []  # its src and dst, read while they live (dst is on land_art's stack)
    fw.mock('canvas_draw_image', lambda c, b, src, dst, *_: rects.append([list((C.c_int * 4).from_address(r)) for r in (src, dst)]))
    art(land.art, C.addressof(run.canvas))
    assert fills()[-1] == (0, 0, 178, 218) and land.got == 2
    assert rects == [[list(land.box), [0, 0, 178, 218]]] and list(land.box) == [16, 22, 178, 218]


def test_centred_s_landing_is_a_whole_screen_and_draws_over_stock_s_art(fw, mcl):
    """Full screen: the frame and the veil are 320 rows. Centred's art has no slanted paint of its own, so the image's
    border hook fills its box, and the landed frame there is not opaque: the ground shows at its corners."""
    run = Run(fw, mcl)
    art, land = run.art, run.land
    run.px = (C.c_uint * (375 * 320))()
    struct.pack_into('<ii', art, W_W, 209, 209)
    land.from_[:], land.to[:] = [40, 35, BACK_W, BACK_H], [83, 12, 209]
    land.l_top, land.flat = 26, 1
    fills, rects = lambda: [c[1][1:5] for c in fw.calls('canvas_fill_rect')], []
    fw.mock('canvas_draw_image', lambda c, b, src, dst, *_: rects.append([list((C.c_int * 4).from_address(r)) for r in (src, dst)]))
    paint = lambda w: run.paint_fn(w, C.addressof(run.canvas))
    paint(land.win)
    assert rects.pop() == [[0, 0, 375, 320]] * 2 and land.got == 1 and C.c_ushort.from_address(land.frame + 0xc).value & 1
    paint(land.art)
    assert fills() == [(0, 0, 209, 209)] and not rects  # in the motion: the ground alone
    run.run_to(1120)
    paint(land.win)
    assert fills()[-1] == (0, 0, 375, 320) and rects.pop() == [list(land.box)] * 2
    run.run_to(1400)
    assert land.got == 2 and list(land.box) == [83, 12, 209, 209] and not C.c_ushort.from_address(land.frame + 0xc).value & 1
    before = len(fills())
    paint(land.win)
    assert len(fills()) == before and not rects  # nothing over Now Playing's children
    paint(land.art)
    assert fills()[-1] == (0, 0, 209, 209) and rects == [[[83, 12, 209, 209], [0, 0, 209, 209]]]
    assert run.tick(3400) == 0 and not land.front and run.invalidated() == (C.addressof(run.art), 0)
    before = len(fills())
    paint(C.addressof(run.art))
    assert len(fills()) == before  # handed over: its own art


def test_left_s_art_is_left_to_its_slanted_paint(fw, mcl):
    run = Run(fw, mcl)
    run.paint(2000)
    assert run.paint(w=run.land.art) == (0, 0)
    run.run_to(2400)
    assert run.land.got == 2 and run.paint(w=run.land.art) == (0, 0)


@pytest.mark.parametrize('n', (1, 2, 5, 80, 160))
def test_transpose_turns_rows_to_columns(fw, n):
    t = (C.c_uint * (n * n))(*range(n * n))
    fw.fn('cf_transpose', None, C.c_void_p, C.c_int)(t, n)
    assert list(t) == [x * n + y for y in range(n) for x in range(n)]
