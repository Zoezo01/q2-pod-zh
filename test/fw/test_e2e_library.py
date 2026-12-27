"""End to end, from a card's files to what plays: Update Library and the folder markers (library_scope.c), the
Library's lists (library_pages.c, coverflow_albums.c), a pick, the queue's order, Up Next and Play Next (playback.c, upnext.c),
a restart's resume (resume.c resume_poll, playback.c's snapshot), the gapless preload (playback.c), Crossfade's
choice of fade (crossfade.c) and an audiobook's chapters (chapters.c).

The firmware runs through the entry points the build hooks into stock (tools/build.py HOOKS: a stock call the build
hooks reaches the payload's hook here too), and each hook's trampoline reaches a small model of stock's own body. Only
stock is stood in for (Q2 below): its database as sqlite3 over the card's files, its player as a queue position and a
clock, its pages as widgets that remember their text. Every journey is a chain: what one step leaves, the next uses."""
import ctypes as C
import random
import re
import sqlite3
import struct

import pytest

import host
from conftest import NAVIGATION_SOURCE, O, Deques, Dirent, high_halves, libc
from test_nav_library_pages import file_key

FIXED = 0x100022  # MAP_PRIVATE | MAP_ANONYMOUS | MAP_FIXED_NOREPLACE
STRINGS = 'name path title album artist genre composer album_artist cover'.split()  # REC_NAME on, a word apart
RESUME_FILE, XFADE_FILE = '/mnt/data/ringnav-resume', '/tmp/q2xfade'
SONGS, ALBUMS, ALBUM = 0xf001, 0xf003, 0xff10  # stock's list classes: all songs, all albums, an album's songs
STOPPED, PLAYING, PAUSED = 1, 2, 3
LIST_PLAY, REPEAT_ONE, SHUFFLE, REPEAT_ALL = range(4)  # stock's play modes (MCL_MODE)
AUDIO = ('.flac', '.mp3', '.m4a', '.m4b', '.dsf', '.ogg')
ROW = C.CFUNCTYPE(C.c_int, C.c_void_p, C.c_int, C.POINTER(C.c_char_p), C.POINTER(C.c_char_p))  # sqlite3_exec's
NAVIGATION = NAVIGATION_SOURCE


def enum(prefix):
    """One of the UI's enums from 1, by name: queue_menu.c's row kinds (QM_) and actions (QA_)."""
    body = host.tools_build.need(re.search(r'enum \{\s*(' + prefix + r'\w+ = 1,.*?)\};', NAVIGATION, re.S), prefix)[1]
    return {name: i + 1 for i, name in enumerate(re.findall(prefix + r'(\w+)', body))}


QM, QA = enum('QM_'), enum('QA_')
# Stock entry points the build hooks (tools/build.py HOOKS) that these journeys reach: here too each goes to its hook.
HOOKED = ('mclLoadPlayList', 'mclNextSong', 'mclPrevSong', 'mclStartPlayer', 'player_start', 'player_start_queue',
          'player_change_music', 'player_seek_time', 'player_seek_start', 'player_play_pause', 'toolsQueryDbTable',
          'load_localclass_list', 'load_album_detaillist', 'scanAllMusicFile', 'memeory_startplayer',
          'save_memoryplay_info', 'mcl_preload', 'mcl_open_preload', 'mclSetPlayMode', 'mclSetPlaySpeed')


class Memory:
    """Stock's records as the firmware reads them here. Each lies below 2 GB, as crossfade.c keeps one in an int (in a
    MAP_32BIT block, wherever the kernel finds room). Its string fields lie 4 bytes apart (stock's 32-bit layout) and
    each read takes 8, so a field's low word is its string's and the next field's low word that string's high half:
    every word from the path's on names a 4 GB block of its own (in BLOCK, this file's high halves:
    conftest.high_halves), where its string sits."""
    BLOCK, SIZE = high_halves(16 * 256), 0x60

    def __init__(self):
        self.maps, self.n = [], 0
        self.low = libc.mmap(0, 0x10000, 3, 0x62, -1, 0)  # MAP_PRIVATE | MAP_ANONYMOUS | MAP_32BIT
        assert self.low and self.low + 0x10000 <= 1 << 31
        self.maps.append((self.low, 0x10000))

    def map(self, at, size):
        assert libc.mmap(at, size, 3, FIXED, -1, 0) == at, hex(at)
        self.maps.append((at, size))

    def record(self, kind=8, id_=0, track=0, disc=0, cue=(0, 0), **strings):
        assert self.n < 256
        j, r = self.n, self.low + self.n * self.SIZE
        self.n += 1
        words = [0x100] + [self.BLOCK[16 * j + k] for k in range(9)]
        for k, name in enumerate(STRINGS):
            value = strings.pop(name, '').encode()
            at = words[k + 1] << 32 | words[k]
            self.map(at & ~0xfff, 0x2000)
            C.memmove(at, value + b'\0', len(value) + 1)
        assert not strings, strings
        body = (C.c_char * self.SIZE).from_address(r)
        struct.pack_into('<10I', body, O['REC_NAME'], *words)
        for field, value in (('ID', id_), ('TYPE', kind), ('TRACK', track), ('DISC', disc), ('CUE_START', cue[0]),
                             ('CUE_END', cue[1])):
            struct.pack_into('<i', body, O['REC_' + field], value)
        return r

    def close(self):
        for at, size in self.maps:
            libc.munmap(at, size)


def text_of(r, field):
    p = C.c_void_p.from_address(r + O['REC_' + field.upper()]).value
    return C.string_at(p).decode() if p else None


def int_of(r, field):
    return C.c_int.from_address(r + O['REC_' + field.upper()]).value


class Disk:
    """The card and the flash: files by path, folders as their paths imply; stdio, open/write/mmap, stat, access and the
    folder listing over them. A restart hands the same files to the next firmware."""
    def __init__(self, fw, files):
        self.files = files
        self.handles, self.dirs, self.fds, self.shared = {}, {}, {}, {}
        self.errno, self.n = C.c_int(2), 0x2000
        for name in ('fopen', 'fread', 'fwrite', 'fseek', 'ftell', 'fclose', 'rename', 'unlink', 'access', '__xstat',
                     'opendir', 'readdir', 'open', 'write', 'close', 'mmap'):
            fw.mock('fw_' + name, getattr(self, name.strip('_')))
        for name in ('fflush', 'fsync', 'fileno', 'munmap', 'closedir'):
            fw.mock('fw_' + name, lambda *_: 0)
        fw.mock('fw___errno_location', lambda *_: C.addressof(self.errno))

    def handle(self):
        self.n += 1
        return self.n

    def folder(self, path):
        return any(f.startswith(path + '/') for f in self.files)

    def fopen(self, path, mode, *_):
        path, mode = C.string_at(path).decode(), C.string_at(mode).decode()
        if 'r' in mode and path not in self.files:
            return 0
        f = self.handle()
        self.handles[f] = [path, 0, b'' if 'w' in mode else self.files.setdefault(path, b'') if 'a' in mode else None]
        return f

    def fread(self, out, size, count, f, *_):
        state = self.handles[f]
        data = self.files[state[0]]
        have = max(0, min(count, (len(data) - state[1]) // size)) if size else 0
        C.memmove(out, data[state[1]:state[1] + have * size], have * size)
        state[1] += have * size
        return have

    def fwrite(self, data, size, count, f, *_):
        self.handles[f][2] = (self.handles[f][2] or b'') + C.string_at(data, size * count)
        return count

    def fseek(self, f, offset, whence, *_):
        state = self.handles[f]
        target = C.c_long(offset).value + {0: 0, 1: state[1], 2: len(self.files[state[0]])}[whence]
        if target < 0:
            return -1
        state[1] = target
        return 0

    def ftell(self, f, *_):
        return self.handles[f][1]

    def fclose(self, f, *_):
        path, _, written = self.handles.pop(f)
        if written is not None:
            self.files[path] = written
        return 0

    def rename(self, old, new, *_):
        old, new = C.string_at(old).decode(), C.string_at(new).decode()
        if old not in self.files:
            return -1
        self.files[new] = self.files.pop(old)
        if old in self.shared:
            self.shared[new] = self.shared.pop(old)
        return 0

    def unlink(self, path, *_):
        return 0 if self.files.pop(C.string_at(path).decode(), None) is not None else -1

    def access(self, path, mode, *_):
        path = C.string_at(path).decode()
        return 0 if path in self.files or self.folder(path) else -1

    def xstat(self, version, path, out, *_):
        path = C.string_at(path).decode()
        words = C.cast(out, C.POINTER(C.c_uint))
        if path in self.files:
            words[5], words[12] = 0o100644, len(self.files[path])
        elif self.folder(path):
            words[5], words[12] = 0o40755, 4096
        else:
            return -1
        return 0

    def opendir(self, path, *_):
        path = C.string_at(path).decode()
        if not self.folder(path):
            return 0
        entries = {}
        for f in self.files:
            if f.startswith(path + '/'):
                rest = f[len(path) + 1:]
                entries.setdefault(rest.split('/')[0], 4 if '/' in rest else 8)
        d = self.handle()
        self.dirs[d] = [list(entries.items()), Dirent()]
        return d

    def readdir(self, d, *_):
        entries, entry = self.dirs[d]
        if not entries:
            return 0
        name, kind = entries.pop(0)
        entry.d_name, entry.d_type = name.encode(), kind
        return C.addressof(entry)

    def open(self, path, flags, mode, *_):
        fd = self.handle()
        self.fds[fd] = C.string_at(path).decode()
        self.files[self.fds[fd]] = b''
        return fd

    def write(self, fd, data, n, *_):
        if fd not in self.fds:
            return -1
        self.files[self.fds[fd]] += C.string_at(data, n)
        return n

    def close(self, fd, *_):
        self.fds.pop(fd, None)
        return 0

    def mmap(self, at, size, prot, flags, fd, *_):
        if fd not in self.fds:
            return -1
        cell = self.shared[self.fds[fd]] = C.c_int()
        return C.addressof(cell)


class Library:
    """Stock's database.db: songtable in sqlite3, which a scan fills from the card's audio files and their tags, one
    row a CUE track, and toolsQueryDbTable, which runs a query and calls its row callback with each row's text, as
    sqlite3_exec does."""
    COLUMNS = ('id integer primary key, fileurl, filename, title, album, songer, albumsonger, genre, composer, track, '
               'cd_num, year, time, time_end, time_create, samprate')

    def __init__(self, tags):
        self.tags = tags
        self.db = sqlite3.connect(':memory:')
        self.db.execute(f'create table songtable ({self.COLUMNS})')

    def scan(self, files):
        self.db.execute('delete from songtable')
        for path in files:
            if not path.lower().endswith(AUDIO) or not path.startswith('/mnt/mmc/'):
                continue
            t = self.tags.get(path, {})
            for start, end, title in t.get('cue', [(0, 0, t.get('title', ''))]):
                self.db.execute('insert into songtable (fileurl, filename, title, album, songer, albumsonger, genre, '
                                'composer, track, cd_num, year, time, time_end, time_create, samprate) values '
                                '(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)',
                                (path, path.rsplit('/', 1)[1], title, t.get('album', ''), t.get('artist', ''),
                                 t.get('album_artist', ''), '', '', t.get('track', 0), t.get('disc', 0), t.get('year', ''),
                                 start, end, 0, t.get('rate', 44100)))

    def query(self, sql, row, ctx):
        rows = self.db.execute(sql)
        names = [(d[0] or '').encode() for d in rows.description]
        n = 0
        for values in rows.fetchall():
            argv = (C.c_char_p * len(names))(*[None if v is None else str(v).encode() for v in values])
            cols = (C.c_char_p * len(names))(*names)
            ROW(row)(ctx, len(names), argv, cols)
            n += 1
        return n


class Q2:
    """Stock's side of a Q2 these journeys walk: the card, its library, the player, the pages, the clock, config.ini.
    A stock entry point the build hooks goes to its hook (HOOKED); the hook's trampoline, stock's own body, is the
    model's. What the user would notice is kept: the files the player was told to open (opened), the seconds it was
    told to seek to (seeks), the toasts, the pages opened and each widget's text."""
    def __init__(self, fw, mcl, scratch, qm_fields, memory, files, tags=None, config=None, library=None):
        self.fw, self.mcl, self.scratch, self.qm_fields, self.memory = fw, mcl, scratch, qm_fields, memory
        files.setdefault('/proc/mounts', b'/dev/mmcblk0p1 /mnt/mmc vfat rw 0 0\n')  # the card is in (card_mounted)
        self.disk = Disk(fw, files)
        fw.mock('fw_statfs', lambda path, fs, *_: C.memmove(fs + 28, struct.pack('<I', 4096), 4) and
                C.memmove(fs + 4, struct.pack('<I', 4096), 4) and 0)  # 16 MiB free
        self.library = library or Library(tags or {})
        self.config = dict(config or {})
        self.ms = 1_000_000
        self.status, self.file_sec, self.start_seek = STOPPED, 0, None
        self.opened, self.seeks, self.toasts, self.pages, self.texts = [], [], [], [], {}
        self.blocks, self.keep, self.made, self.children, self.handlers, self.np = [], [], [], {}, {}, {}
        self.timers, self.timer_n = {}, 0
        self.preloads, self.gapless, self.sent, self.speeds = [], [], [], []
        self.random = random.Random(7)
        self.deques = Deques(fw)
        self.pool, self.queue, showlist, self.staging = (self.deques.new() for _ in range(4))
        fw.var('fw_ctx_mcl_pdeqplaylist', C.c_uint).value = self.queue
        fw.var('fw_ctx_p_deque_showlist', C.c_uint).value = showlist
        fw.var('fw_ctx_tools_pdeq_directory', C.c_uint).value = self.staging
        C.c_uint64.from_address(O['MCL_POOL']).value = self.pool
        mcl.fd = mcl.lastpos = mcl.prepos = -1
        self.song_row, self.album_row = ROW(self.make_song), ROW(self.make_album)
        self.hooks = {}
        for name in HOOKED:
            hook = getattr(fw.lib, host.tools_build.HOOKS[name][1])
            hook.restype, hook.argtypes = C.c_long, [C.c_long] * 6
            self.hooks[name] = lambda *a, hook=hook: C.c_int(hook(*a, *[0] * (6 - len(a)))).value
            if name in fw.stubs:
                fw.mock(name, self.hooks[name])
        model = {
            # the player (mcl and player_*)
            'stock_load_trampoline': self.load, 'stock_start_player_trampoline': self.start,
            'stock_next_trampoline': self.next_song, 'stock_prev_trampoline': self.prev_song,
            'stock_change_trampoline': self.change, 'stock_seek_start_trampoline': self.seek_start,
            'stock_seek_time_trampoline': self.seek, 'stock_player_start_trampoline': self.player_start,
            'stock_start_queue_trampoline': self.start_queue, 'stock_pause_trampoline': self.pause,
            'stock_preload_trampoline': self.preload, 'stock_open_preload_trampoline': self.open_preload,
            'stock_mode_trampoline': self.mode,
            'config_playmode': lambda mode, *_: self.call('mclSetPlayMode', mode),
            'stock_speed_trampoline': lambda mode, *_: self.speeds.append(mode),
            'fw_send': lambda fd, data, n, *_: self.sent.append(C.string_at(data, n)) or n,
            'mclStop': self.stop, 'mclGetPlayStatus': lambda *_: self.status, 'mclGetPlayTime': self.play_time,
            'player_playtime_and_length': self.track_time, 'player_playtime': lambda *_: self.elapsed() or 0,
            'mclSetStartSeekTime': self.start_at, 'mclSetSeek': self.seek_file, 'mcl_shuffle_pick': self.shuffle_pick,
            # the library: its scan, queries and lists
            'stock_scan_all_trampoline': self.scan, 'stock_dbquery_trampoline': self.dbquery,
            'getAllMusic': self.all_music, 'getAllAlbum': self.all_albums, 'getMusicByAlbum': self.by_album,
            'album_row': lambda ctx, n, v, c, *_: self.make_album(ctx, n, C.cast(v, C.POINTER(C.c_char_p)), 0),
            'db_song_row_callback': lambda ctx, n, v, c, *_: self.make_song(ctx, n, C.cast(v, C.POINTER(C.c_char_p)),
                                                                            C.cast(c, C.POINTER(C.c_char_p))),
            'stock_localclass_trampoline': self.localclass, 'stock_detail_trampoline': self.album_detail,
            'toolsLoadDirectory': self.load_directory,
            # pages and the rest
            'navigator_to_with_context': self.navigate, 'navigator_switch_to_with_context': self.navigate,
            'navigator_back': self.back, 'navigator_to': lambda name, *_: self.pages.append(C.string_at(name).decode()),
            'time_now_ms': lambda *_: self.ms & 0xffffffff, 'fw_clock_gettime': self.clock_gettime,
            'fw_time': lambda *_: 1_750_000_000 + self.ms // 1000, 'toolsReadConfig': self.read_config,
            'tk_str_start_with': lambda s, p, *_: C.string_at(s).startswith(C.string_at(p)),
            'fw__deque_push_back': self.push_back, 'fw_deque_pop_back': lambda q, *_: self.deques[q].pop(),
            'widget_set_text_utf8': lambda w, s, *_: self.texts.__setitem__(w, C.string_at(s).decode()),
            'timer_add': self.add_timer, 'timer_remove': lambda t, *_: self.timers.pop(t, None) and 0,
            'widget_factory_create_widget': lambda f, kind, parent, *_: self.widget(parent, C.string_at(kind).decode()),
        }
        for kind in ('window_create', 'scroll_view_create', 'list_item_create', 'image_create', 'hscroll_label_create',
                     'list_view_create', 'button_create'):
            model[kind] = lambda parent, *_, kind=kind: self.widget(parent, kind)
        model['window_create'] = lambda *_: self.pages.append(self.widget(0, 'window_create')) or self.pages[-1]
        model['widget_on'] = lambda w, event, fn, ctx, *_: self.handlers.__setitem__((w, event), (fn, ctx)) or 1
        model['widget_destroy_children'] = lambda w, *_: self.children.pop(w, None) and 0
        for name, fn in model.items():
            fw.mock(name, fn)

    def st(self, name, ctype=C.c_int):
        """navigation.c's state (scratch_t st), by field."""
        return ctype.from_address(C.addressof(self.fw.var('st', C.c_char)) + self.scratch[name])

    def qm(self, name, ctype=C.c_int):
        """queue_menu.c's state (qm), by field."""
        return ctype.from_address(C.addressof(self.fw.var('queue_menu__qm', C.c_char)) + self.qm_fields[name])

    # Pages: AWTK's widgets as zeroed blocks that keep their parent, children, text and handlers.
    def widget(self, parent, kind='widget'):
        self.blocks.append(C.create_string_buffer(0x400))
        w = C.addressof(self.blocks[-1])
        struct.pack_into('<Q', self.blocks[-1], O['W_PARENT'], parent)
        self.children.setdefault(parent, []).append(w)
        self.made.append((kind, w))
        return w

    def last(self, kind):
        return [w for k, w in self.made if k == kind][-1]

    def rows_of(self, view):
        """A list's rows as they show: each row's caption and detail (its labels' text, in order)."""
        return [tuple(self.texts.get(label) for label in self.children.get(item, [])) for item in self.children.get(view, [])]

    def tap(self, caption, view=None):
        """The row of view (the last list made) showing caption, tapped: its click handler runs."""
        view = view or self.last('scroll_view_create')
        (item,) = [item for item in self.children.get(view, []) if self.texts.get(self.children[item][0]) == caption]
        fn, ctx = self.handlers[item, O['EVT_CLICK']]
        return C.CFUNCTYPE(C.c_int, C.c_void_p, C.c_void_p)(fn)(ctx, None)

    def now_playing(self):
        """Now Playing's position and album labels, as each of its paints writes them (np_sync)."""
        if not self.np:
            self.np = {name: self.widget(0) for name in ('np_win', 'np_title', 'np_pos', 'np_album', 'np_slider', 'np_remain')}
            for name, w in self.np.items():
                self.st(name, C.c_void_p).value = w
        self.fw.fn('np_sync', C.c_int, C.c_void_p)(self.np['np_win'])
        return self.texts.get(self.np['np_pos']), self.texts.get(self.np['np_album'])

    def back(self, *_):
        """navigator_back: the page on top closes, and a payload page's destroy handler runs, as AWTK's does."""
        top = self.pages.pop() if self.pages else None
        if isinstance(top, int) and (top, O['EVT_DESTROY']) in self.handlers:
            fn, ctx = self.handlers[top, O['EVT_DESTROY']]
            C.CFUNCTYPE(C.c_int, C.c_void_p, C.c_void_p)(fn)(ctx, None)
        return 0

    def add_timer(self, fn, ctx, ms, *_):
        self.timer_n += 1
        self.timers[self.timer_n] = fn, ctx
        return self.timer_n

    def run_timers(self):
        """The main loop's due timers, each once: one that asks to go on (RET_REPEAT) stays."""
        for t, (fn, ctx) in list(self.timers.items()):
            if t in self.timers and C.CFUNCTYPE(C.c_int, C.c_void_p)(fn)(ctx) != 8:
                self.timers.pop(t, None)

    # The queue menu: a Play/Pause hold on a row, as ringnav_keylong takes it, then a pick in its menu, which runs
    # once the dialog has closed (qm_run) and finds its row again before it acts.
    def menu(self, kind, cls, at, rows, r, action):
        st, qm = self.st, self.qm
        qm('qm_kind').value, qm('qm_cls', C.c_uint).value, qm('qm_action').value = kind, cls, action
        st('qm_idx', C.c_uint).value, st('qm_rows', C.c_uint).value = at, rows
        qm('qm_hash', C.c_uint).value = self.fw.fn('rec_hash', C.c_uint, C.c_void_p)(r)
        qm('qm_browse', C.c_uint).value = self.fw.fn('queue_menu__browse_hash', C.c_uint)()
        st('qm_dialog', C.c_void_p).value = self.widget(0, 'dialog')
        self.fw.fn('queue_menu__qm_run', C.c_int, C.c_void_p)(None)

    def hold(self, title, action):
        """A hold on the list's song row showing title."""
        rows = self.rows()
        (at,) = [i for i, r in enumerate(rows) if text_of(r, 'title') == title]
        self.menu(QM['SONG'], self.fw.var('fw_ctx_g_class_type', C.c_int).value, at, len(rows), rows[at], action)

    def hold_playing(self, action):
        """A hold on Now Playing: the track playing."""
        q = self.deques[self.queue]
        self.qm('qm_queue', C.c_void_p).value = self.queue
        self.qm('qm_queue_hash', C.c_uint).value = self.fw.fn('queue_hash', C.c_uint, C.c_void_p)(self.queue)
        self.menu(QM['PLAYING'], SONGS, self.mcl.pos, len(q), q[self.mcl.pos], action)

    # Calls, as stock's code makes them.
    def call(self, name, *args):
        """A stock entry point by name, as stock's code calls it: its hook (HOOKED)."""
        return self.hooks[name](*args)

    def push_back(self, q, value, *_):
        if q & 0xffffffff == self.pool:  # a deque of int: deque_at hands out a pointer to one
            self.keep.append(C.c_int(value))
            value = C.addressof(self.keep[-1])
        self.deques[q].append(value)

    def read_config(self, path, section, key, out, default, *_):
        value = self.config.get(C.string_at(key).decode())
        value = value.encode() if value is not None else C.string_at(default)
        C.memmove(out, value + b'\0', len(value) + 1)
        return 0

    def clock_gettime(self, which, ts, *_):
        t = C.cast(ts, C.POINTER(C.c_long))
        t[0], t[1] = self.ms // 1000, self.ms % 1000 * 1_000_000
        return 0

    # The library.
    def scan(self, *_):
        self.library.scan(self.disk.files)
        return 0

    def update(self):
        """Library → Update Library: stock's scan thread runs the hooked scan."""
        return self.call('scanAllMusicFile', 0, 0)

    def dbquery(self, db, sql, row, ctx, *_):
        return self.library.query(C.string_at(sql).decode(), row, ctx)

    def directory(self):
        return self.fw.var('fw_ctx_tools_pdeq_directory', C.c_uint).value

    @property
    def showlist(self):
        """The showlist's deque now, read at each use as stock reads it: while an album's songs show, the Albums
        list's waits aside (library_lists.c albums_again)."""
        return self.fw.var('fw_ctx_p_deque_showlist', C.c_uint).value

    def make_song(self, ctx, n, values, columns):
        row = {columns[i].decode(): (values[i] or b'').decode() for i in range(n)}
        r = self.memory.record(
            id_=int(row['id']), name=row['filename'], path=row['fileurl'], title=row['title'], album=row['album'],
            artist=row['songer'], album_artist=row['albumsonger'], track=int(row['track'] or 0),
            disc=int(row['cd_num'] or 0), cue=(int(row['time'] or 0), int(row['time_end'] or 0)))
        self.deques[self.directory()].append(r)
        return 0

    def make_album(self, ctx, n, v, c):
        """getAllAlbum's row (stock's album_row, 0x50a944): id, album, songer and the art track's path."""
        r = self.memory.record(kind=4, id_=int(v[0]), album=(v[1] or b'').decode(), artist=(v[2] or b'').decode(),
                               path=(v[3] or b'').decode())
        self.deques[self.directory()].append(r)
        return 0

    def query(self, sql, row):
        """A stock query function's body: toolsQueryDbTable, which the build hooks."""
        db, sql = C.create_string_buffer(b'/mnt/data/database.db'), C.create_string_buffer(sql.encode())
        return self.call('toolsQueryDbTable', C.addressof(db), C.addressof(sql), C.cast(row, C.c_void_p).value, 0)

    def all_music(self, sort, *_):
        return self.query('select * from songtable order by ' + ('id' if sort == 3 else 'title collate nocase'),
                          self.song_row)

    def all_albums(self, *_):
        count = self.query("select id,album,songer,fileurl from songtable where ifnull(album,'')<>'' "
                           'group by album collate nocase order by album collate nocase', self.album_row)
        staging = self.deques[self.directory()]
        if staging:  # getAllAlbum appends an Unknown row whenever it has any
            staging.append(self.memory.record(kind=4, id_=-1, album='Unknown Album'))
        return count

    def by_album(self, name, *_):
        where = "ifnull(album,'')=''" if not name else "album='%s' collate nocase" % C.string_at(name).decode().replace("'", "''")
        return self.query('select * from songtable where ' + where + ' order by cd_num, track, fileurl', self.song_row)

    def classinfo(self):
        return (C.c_char * 912).in_dll(self.fw.lib, 'fw_ctx_g_local_classinfo_save')

    def localclass(self, cls, *_):
        """load_localclass_list copies detail queries from the staging deque to the showlist."""
        staging = self.deques[self.directory()]
        staging.clear()
        if cls == ALBUM:
            info = self.classinfo()
            self.by_album(None if info[9] != b'\0' else C.addressof(info) + 0xd)
        self.deques[self.showlist][:] = staging
        staging.clear()
        return len(self.deques[self.showlist])

    def album_detail(self, cls, r, *_):
        """load_album_detaillist: an Albums row's name and artist in the classinfo, then its songs (0xff10)."""
        info = self.classinfo()
        C.memset(C.addressof(info), 0, 912)
        album, artist = (text_of(r, 'album') or '').encode(), (text_of(r, 'artist') or '').encode()
        info[9] = int_of(r, 'id') == -1
        C.memmove(C.addressof(info) + 0xd, album, len(album))
        C.memmove(C.addressof(info) + 0x10d, artist, len(artist))
        self.fw.var('fw_ctx_g_class_type', C.c_int).value = ALBUM
        return self.call('load_localclass_list', ALBUM)

    def load_directory(self, path, *_):
        """toolsLoadDirectory: a folder's audio files as untagged records, into the staging deque."""
        path = C.string_at(path).decode() if isinstance(path, int) else path.value.decode()
        names = sorted({f[len(path) + 1:] for f in self.disk.files if f.startswith(path + '/') and '/' not in f[len(path) + 1:]})
        rows = self.deques[self.directory()]
        for name in names:
            tags = self.library.tags.get(f'{path}/{name}', {})
            if not name.lower().endswith(AUDIO):
                continue
            # a file with a CUE sheet lists its tracks, each its title and its start and end in the file
            for start, end, title in tags.get('cue', [(0, 0, '')]):
                rows.append(self.memory.record(name=title or name, path=f'{path}/{name}', title=title, cue=(start, end)))
        return len(rows)

    def rows(self):
        return list(self.deques[self.showlist])

    def songs(self):
        """Library → Songs: the titles its rows show."""
        self.fw.var('fw_ctx_g_class_type', C.c_int).value = SONGS
        assert self.fw.fn('ringnav_localclass', C.c_int, C.c_int)(SONGS) == len(self.rows())
        return [text_of(r, 'title') for r in self.rows()]

    def albums(self):
        """Library → Albums: each row's album and album artist (else artist); the Unknown row as None."""
        self.fw.var('fw_ctx_g_class_type', C.c_int).value = ALBUMS
        assert self.fw.fn('ringnav_localclass', C.c_int, C.c_int)(ALBUMS) == len(self.rows())
        return [None if int_of(r, 'id') == -1 else (text_of(r, 'album'), text_of(r, 'album_artist') or text_of(r, 'artist'))
                for r in self.rows()]

    def open_album(self, name, artist):
        """An Albums row picked: its songs' titles, as its page lists them."""
        (r,) = [r for r in self.rows() if text_of(r, 'album') == name and (text_of(r, 'album_artist') or text_of(r, 'artist')) == artist]
        self.fw.fn('ringnav_album_detail', C.c_int, C.c_int, C.c_void_p)(ALBUMS, r)
        return [text_of(r, 'title') for r in self.rows()]

    def pick(self, title, cls=ALBUM):
        """A song row of the list on show picked: its page plays the list from there (player_start, mode 2)."""
        (at,) = [i for i, r in enumerate(self.rows()) if text_of(r, 'title') == title]
        return self.call('player_start', self.showlist, at, cls, 2)

    def folder(self, path):
        """Folder view at path: its listing (toolsLoadDirectory) is the list on show; the file names."""
        self.deques[self.directory()].clear()
        self.load_directory(C.create_string_buffer(path.encode()))
        self.deques[self.showlist][:] = self.deques[self.directory()]
        self.deques[self.directory()].clear()
        return [text_of(r, 'name') for r in self.rows()]

    def pick_file(self, name):
        """A file of the folder on show picked: a folder play (class 1) from it."""
        (at,) = [i for i, r in enumerate(self.rows()) if text_of(r, 'name') == name]
        return self.call('player_start', self.showlist, at, 1, 2)

    # The player.
    def now(self):
        q = self.deques[self.queue]
        return q[self.mcl.pos] if 0 <= self.mcl.pos < len(q) else None

    def length(self, r):
        tags = self.library.tags.get(text_of(r, 'path'), {})
        cue = int_of(r, 'cue_start'), int_of(r, 'cue_end')
        return (cue[1] or tags.get('seconds', 240)) - cue[0]

    def load(self, q, at, kind, *_):
        """mclLoadPlayList: the queue copied, its position and class, and Shuffle's pool all of it; no play."""
        self.deques[self.queue][:] = self.deques[q]
        self.mcl.pos, self.mcl.type, self.mcl.preload, self.mcl.prepos = C.c_int(at).value, C.c_int(kind).value, 0, -1
        self.deques[self.pool].clear()
        for i in range(len(self.deques[q])):
            self.push_back(self.pool, i)
        return 0

    def pool_left(self):
        return [C.c_int.from_address(a).value for a in self.deques[self.pool]]

    def shuffle_pick(self, forward, *_):
        """Stock Shuffle's pick (mcl_shuffle_pick): the playing index leaves the pool, refilled once empty, and the
        position goes to one left there at random."""
        pool = self.deques[self.pool]
        pool[:] = [a for a in pool if C.c_int.from_address(a).value != self.mcl.pos]
        if not pool:
            for i in range(len(self.deques[self.queue])):
                if i != self.mcl.pos:
                    self.push_back(self.pool, i)
        self.mcl.pos = C.c_int.from_address(self.random.choice(pool)).value
        return 0

    def start(self, *_):
        """mclStartPlayer: the queue's file at its position opens and plays, from a set start time if any."""
        r = self.now()
        if r is None:
            return -1
        self.opened.append(text_of(r, 'path') if not int_of(r, 'cue_start') else (text_of(r, 'path'), int_of(r, 'cue_start')))
        # Stock takes the saved second instead of the CUE start, both relative to the file.
        self.file_sec = int_of(r, 'cue_start') if self.start_seek is None else self.start_seek
        self.status, self.start_seek = PLAYING, None
        self.mcl.preload, self.mcl.prepos = 0, -1
        return 0

    def stop(self, *_):
        self.status = STOPPED
        return 0

    def elapsed(self):
        """The track's seconds played (a CUE track's from its start), None while stopped."""
        r = self.now()
        return None if self.status == STOPPED or r is None else self.file_sec - int_of(r, 'cue_start')

    def track_time(self, sec, total, *_):
        """player_playtime_and_length: the track's seconds and its length; -1 while stopped."""
        if self.elapsed() is None:
            return -1
        C.c_int.from_address(sec).value, C.c_int.from_address(total).value = self.elapsed(), self.length(self.now())
        return 0

    def play_time(self, sec, total, *_):
        r = self.now()
        C.c_int.from_address(sec).value = self.file_sec if r is not None and self.status != STOPPED else 0
        C.c_int.from_address(total).value = self.length(r) + int_of(r, 'cue_start') if r is not None else 0
        return 0

    def start_at(self, sec, *_):
        self.start_seek = sec
        return 0

    def next_song(self, automatic, *_):
        """mclNextSong outside advanced play: the next row, Repeat One's own again, Repeat All's wrap, Shuffle's pick;
        a list's end stops."""
        n, at = len(self.deques[self.queue]), self.mcl.pos
        if automatic and self.mcl.preload == 1 and 0 <= self.mcl.prepos < n:
            # Gapless: the decoder opened ahead takes over at the change, no new start
            self.mcl.pos, self.mcl.preload, self.mcl.prepos = self.mcl.prepos, 0, -1
            r = self.now()
            self.opened.append(text_of(r, 'path'))
            self.gapless.append(text_of(r, 'path'))
            self.file_sec = int_of(r, 'cue_start')
            return 0
        if self.mcl.mode == SHUFFLE:  # its pick, at the call the build makes ringnav_shuffle's
            self.fw.fn('ringnav_shuffle', C.c_int, C.c_int)(1)
            return self.call('mclStartPlayer')
        if automatic and self.mcl.mode == REPEAT_ONE:
            to = at
        elif at + 1 < n:
            to = at + 1
        elif self.mcl.mode == REPEAT_ALL or not automatic:
            to = 0
        else:
            return self.stop() or -1
        self.mcl.pos = to
        return self.call('mclStartPlayer')

    def preload(self, *_):
        """mcl_preload outside advanced play: List Play's and Repeat All's next (Repeat All's wrap), opened ahead."""
        n, at = len(self.deques[self.queue]), self.mcl.pos
        to = at + 1 if at + 1 < n else 0 if self.mcl.mode == REPEAT_ALL else -1
        if self.mcl.mode not in (LIST_PLAY, REPEAT_ALL) or to < 0:
            return 0
        self.mcl.prepos = to
        return self.call('mcl_open_preload')

    def open_preload(self, *_):
        """mcl_open_preload: the file at MCL_PREPOS opens ahead, for the change to take over."""
        self.mcl.preload = 1
        self.preloads.append(text_of(self.deques[self.queue][self.mcl.prepos], 'path'))
        return 0

    def prev_song(self, *_):
        n = len(self.deques[self.queue])
        self.mcl.pos = self.mcl.pos - 1 if self.mcl.pos > 0 else n - 1
        return self.call('mclStartPlayer')

    def change(self, forward, *_):
        """player_change_music: at the queue's ends stock wraps itself, but for Repeat All, which as everywhere else
        goes through mclNextSong(0) or mclPrevSong."""
        n, at = len(self.deques[self.queue]), self.mcl.pos
        if (forward and at + 1 >= n or not forward and at == 0) and self.mcl.mode != REPEAT_ALL:
            self.mcl.pos = 0 if forward else n - 1
            return self.call('mclStartPlayer')
        return self.call('mclNextSong', 0) if forward else self.call('mclPrevSong')

    def seek_start(self, *_):
        """player_seek_start: past 10 s back to the start, and 1; else 0, Previous changes track."""
        if (self.elapsed() or 0) > 10:
            self.seek(0)
            return 1
        return 0

    def seek(self, sec, *_):
        """The player told to seek to sec of the track."""
        r = self.now()
        self.seeks.append(C.c_int(sec).value)
        self.file_sec = (int_of(r, 'cue_start') if r is not None else 0) + C.c_int(sec).value
        return 0

    def seek_file(self, sec, *_):
        self.seeks.append(C.c_int(sec).value - int_of(self.now(), 'cue_start'))
        self.file_sec = C.c_int(sec).value
        return 0

    def player_start(self, q, at, cls, mode, *_):
        """player_start: the list loads as the queue and plays from at; paused unless mode 2."""
        self.call('mclLoadPlayList', q, at, cls)
        self.call('mclStartPlayer')
        if mode != 2:
            self.status = PAUSED
        return 0

    def start_queue(self, at, *_):
        self.mcl.pos = at
        return self.call('mclStartPlayer')

    def pause(self, *_):
        self.status = {PLAYING: PAUSED, PAUSED: PLAYING}.get(self.status, self.status)
        return 0

    def mode(self, mode, *_):
        self.mcl.mode = mode
        return 0

    def navigate(self, name, context=0, *_):
        name = C.string_at(name).decode()
        if name == 'dialog/msginfo_dialog':  # a toast: it closes by itself
            self.toasts.append(C.string_at(context + 8).decode())
            return 0
        self.pages.append(name)
        if name == 'playing_page' and context:
            # playing_page_init: player_start with its context's queue, unless class 0xff (Now Playing as it is)
            dq = C.c_void_p.from_address(context).value
            idx, cls, mode = struct.unpack('<3i', C.string_at(context + 8, 12))
            if cls != 0xff:
                self.call('player_start', dq, idx, cls, mode)
        return 0

    def boot_resume(self):
        """Home's boot resume (home_page_init): memeory_startplayer rebuilds the queue and names its track and class,
        then Now Playing's start, which the build makes a paused one on Home (ringnav_boot). The queue rebuilt."""
        out = self.deques.new()
        at = self.call('memeory_startplayer', out)
        cls = C.c_int.in_dll(self.fw.lib, 'fw_ctx_g_memory_info').value
        self.fw.fn('ringnav_boot', None, C.c_char_p, C.c_void_p)(b'playing_page', (C.c_int * 4)(out, at, cls, 3))
        return out

    # Keys and time.
    def next_key(self):
        return self.call('player_change_music', 1)

    def previous_key(self):
        """player_prev_music: on a track playing or paused its seek to the start first, which the build hooks; under
        11 s, or stopped, the track before."""
        if self.status == STOPPED or not self.call('player_seek_start'):
            self.call('player_change_music', 0)

    def ui_pass(self):
        """main_loop_sleep_default, the UI loop's pass, which the build hooks (ringnav_sleep)."""
        self.fw.fn('ringnav_sleep', C.c_int, C.c_void_p)(None)

    def play_for(self, seconds):
        """The clock runs on a second at a time, a UI pass each, as mclAutoChange: with Gapless on, 6 s before a
        track's end the next opens ahead (mcl_preload); at its end it changes by itself (mclNextSong(1))."""
        for _ in range(seconds):
            self.ms += 1000
            r = self.now()
            if self.status == PLAYING and r is not None:
                self.file_sec += 1
                left = self.length(r) - (self.file_sec - int_of(r, 'cue_start'))
                if left == 6 and self.mcl.preload == 0 and C.c_ubyte.from_address(O['MCL_GAPLESS']).value:
                    self.call('mcl_preload')  # with Gapless on, 6 s before the end
                if left <= 0:
                    self.call('mclNextSong', 1)
            self.ui_pass()


@pytest.fixture
def q2(fw, mcl, scratch, qm_fields):
    """A Q2 for the test's firmware (or a restart's), its records in the test's Memory."""
    memory = Memory()
    yield lambda files, tags=None, config=None, firmware=None, library=None: Q2(
        firmware or fw, mcl, scratch, qm_fields, memory, files, tags, config, library)
    memory.close()


SONG = 30  # a song's seconds
ALPHA, BETA = '/mnt/mmc/Music/Alpha/First/', '/mnt/mmc/Music/Beta/'


def music_card():
    """Two artists' albums, one name twice (First: Alpha's and Beta's), a folder marked database.ignore with one
    marked database.unignore inside it, an audiobook and a podcast. Each song's title is its name."""
    tags = {}
    def song(path, title, album, artist, track):
        tags['/mnt/mmc/Music/' + path] = dict(title=title, album=album, artist=artist, album_artist=artist, track=track,
                                              seconds=SONG)
    song('Alpha/First/01 Dawn.flac', 'Dawn', 'First', 'Alpha', 1)
    song('Alpha/First/02 Noon.flac', 'Noon', 'First', 'Alpha', 2)
    song('Alpha/First/03 Dusk.flac', 'Dusk', 'First', 'Alpha', 3)
    song('Beta/First/01 Other.flac', 'Other', 'First', 'Beta', 1)
    song('Beta/Second/01 Rise.flac', 'Rise', 'Second', 'Beta', 1)
    song('Beta/Second/02 Fall.flac', 'Fall', 'Second', 'Beta', 2)
    song('Junk/Ringtone.mp3', 'Ringtone', '', '', 0)
    song('Junk/Demos/Demo.flac', 'Demo', 'Demos', 'Alpha', 1)
    song('Junk/Keep/Gem.flac', 'Gem', 'Kept', 'Gamma', 1)
    tags['/mnt/mmc/Audiobooks/Novel/Novel.m4b'] = dict(title='Novel', album='Novel', artist='Author')
    tags['/mnt/mmc/Podcasts/Show/Episode 1.mp3'] = dict(title='Episode 1', album='Show', artist='Host')
    files = {path: b'\0' * 64 for path in tags}
    files['/mnt/mmc/Music/Junk/database.ignore'] = b''
    files['/mnt/mmc/Music/Junk/Keep/.database.unignore'] = b''
    return files, tags


def title_of(q, path):
    return q.library.tags[path]['title']


def album_of(q, path):
    t = q.library.tags[path]
    return t['album'], t['album_artist']


# Update Library, the folder markers and the Library's lists.
def test_a_marked_folder_stays_out_of_the_songs_and_albums_until_its_marker_goes(q2):
    files, tags = music_card()
    q = q2(files, tags)
    q.update()
    assert sorted(q.songs()) == ['Dawn', 'Dusk', 'Fall', 'Gem', 'Noon', 'Other', 'Rise']
    assert sorted(q.albums(), key=str) == [('First', 'Alpha'), ('First', 'Beta'), ('Kept', 'Gamma'), ('Second', 'Beta')]
    del files['/mnt/mmc/Music/Junk/database.ignore']  # taken off the card, then Update again
    q.update()
    assert sorted(q.songs()) == ['Dawn', 'Demo', 'Dusk', 'Fall', 'Gem', 'Noon', 'Other', 'Ringtone', 'Rise']
    albums = q.albums()
    assert albums[-1] is None and sorted(albums[:-1]) == [('Demos', 'Alpha'), ('First', 'Alpha'), ('First', 'Beta'),
                                                         ('Kept', 'Gamma'), ('Second', 'Beta')]


@pytest.fixture
def mixed_rates(q2, fw):
    """Two editions with identical tags, a CD-only artist and an album with just one qualifying track."""
    files, tags = music_card()
    for path, t in list(tags.items()):
        if path.startswith(ALPHA):
            copy = path.replace('First/', 'First CD/')
            files[copy], tags[copy] = files[path], t.copy()
            t['rate'] = 96000
        elif t['title'] == 'Rise':
            t['rate'] = 88000
        elif t['title'] == 'Gem':
            t['rate'] = 87999
        elif t['title'] in ('Demo', 'Novel', 'Episode 1'):
            t['rate'] = 192000
    q = q2(files, tags, config={'ALBUMSKIP': '1'})
    q.update()
    fw.mock('getAllHr', lambda *_: q.query('select * from songtable where samprate >= 88000 ORDER BY samprate DESC',
                                          q.song_row))
    return q


def test_hi_res_albums_keep_their_own_rows_queue_and_next_album_after_return(mixed_rates, fw):
    q = mixed_rates
    regular = q.albums()
    active = fw.var('hires_active', C.c_int)
    active.value = 1
    albums = [('First', 'Alpha'), ('Second', 'Beta')]
    assert q.albums() == albums == q.albums()
    paths = [ALPHA + name + '.flac' for name in ('01 Dawn', '02 Noon', '03 Dusk')]
    cover = fw.fn('coverflow_cover_tracks', C.c_void_p, C.c_void_p)(q.rows()[0])
    assert [text_of(r, 'path') for r in q.deques[cover]] == paths
    q.menu(QM['ALBUM'], ALBUMS, 0, 2, q.rows()[0], QA['ADD'])
    assert [text_of(r, 'path') for r in q.deques[q.queue]] == paths
    assert q.open_album(*albums[0]) == ['Dawn', 'Noon', 'Dusk']
    q.pick('Dawn')
    active.value = 0
    assert q.albums() == regular and len(regular) == 4
    q.play_for(4 * SONG)
    assert q.opened == paths + [BETA + 'Second/01 Rise.flac']
    assert q.open_album(*albums[0]) == ['Dawn', 'Dawn', 'Noon', 'Noon', 'Dusk', 'Dusk']


def test_albums_is_the_whole_library_again_straight_after_hi_res(mixed_rates, fw):
    q, active = mixed_rates, fw.var('hires_active', C.c_int)
    regular = q.albums()
    active.value = 1
    assert q.albums() == [('First', 'Alpha'), ('Second', 'Beta')]
    active.value = 0
    assert q.albums() == regular and len(regular) == 4


def test_opening_hi_res_does_not_filter_the_next_album_of_a_regular_queue(mixed_rates, fw):
    q = mixed_rates
    q.albums()
    q.open_album('First', 'Beta')
    q.pick('Other')
    active = fw.var('hires_active', C.c_int)
    active.value = 1
    assert q.albums() == [('First', 'Alpha'), ('Second', 'Beta')]
    q.play_for(SONG)
    assert active.value and title_of(q, q.opened[-1]) == 'Gem'


def test_hi_res_artist_hold_and_all_songs_share_the_scanned_rate_cutoff(mixed_rates, fw):
    q = mixed_rates
    fw.var('hires_active', C.c_int).value = 1
    fw.mock('getAllArtist', lambda *_: q.query("select id,'',songer,fileurl from songtable group by songer", q.album_row))
    fw.mock('getMusicBySonger', lambda who, *_: q.query("select * from songtable where songer like '%s'" %
                                                      C.string_at(who).decode(), q.song_row))
    assert q.call('load_localclass_list', 0xf004) == 2
    assert [text_of(r, 'artist') for r in q.rows()] == ['Alpha', 'Beta']
    q.menu(QM['GROUP'], 0xf004, 1, 2, q.rows()[1], QA['NEXT'])
    assert [text_of(r, 'title') for r in q.deques[q.queue]] == ['Rise']
    assert q.call('load_localclass_list', 0xf002) == 4
    assert [text_of(r, 'title') for r in q.rows()] == ['Dawn', 'Noon', 'Dusk', 'Rise']


def test_hi_res_keeps_the_view_and_memory_playback_queue_across_a_restart(mixed_rates, restart, fw):
    q = mixed_rates
    fw.var('g_memory_play', C.c_ubyte).value = TRACK
    fw.mock('write_int_config', lambda v, section, key, *_: q.config.update({C.string_at(key).decode(): str(v)}) or 0)
    fw.fn('hires_pick', None, C.c_int)(1)
    fw.var('hires_active', C.c_int).value = 1
    q.albums()
    q.open_album('First', 'Alpha')
    q.pick('Noon')
    q.call('save_memoryplay_info')
    q = restart(q, TRACK)
    assert q.fw.fn('hires_view', C.c_int)() == 1 and not q.fw.var('hires_active', C.c_int).value
    q.boot_resume()
    q.call('player_play_pause')
    q.play_for(2 * SONG)
    assert q.opened == [ALPHA + '02 Noon.flac', ALPHA + '03 Dusk.flac']


def test_cover_flow_s_most_played_sums_each_album_as_the_whole_library_did(q2):
    """Cover Flow's Most Played order (library_lists.c album_plays) sums each album's listens over the counted songs'
    rows alone, fetched by id, as it summed them over every record getAllMusic(3) gave through the query hook: the two
    Firsts apart by album artist, a song whose album artist is NULL by its own, and a counted audiobook, podcast and
    song of a database.ignore'd folder left out, one of a database.unignore'd folder kept."""
    files, tags = music_card()
    dark = '/mnt/mmc/Music/Beta/Second/03 Dark.flac'
    tags[dark] = dict(title='Dark', album='Second', artist='Beta', track=3, seconds=SONG)
    files[dark] = b'\0' * 64
    q = q2(files, tags)
    q.update()
    q.library.db.execute("update songtable set albumsonger=null where fileurl=?", (dark,))
    plays = {'Alpha/First/01 Dawn.flac': 3, 'Beta/First/01 Other.flac': 4, 'Beta/Second/01 Rise.flac': 1,
             'Beta/Second/03 Dark.flac': 2, 'Junk/Demos/Demo.flac': 5, 'Junk/Keep/Gem.flac': 6, 'Gone.flac': 9}
    table = [(file_key(b'/mnt/mmc/Music/' + path.encode()), n) for path, n in plays.items()]
    table += [(file_key(b'/mnt/mmc/Audiobooks/Novel/Novel.m4b'), 7), (file_key(b'/mnt/mmc/Podcasts/Show/Episode 1.mp3'), 8)]
    slots = b''.join(struct.pack('<2I', *t) for t in table)
    files['/mnt/data/ringnav-plays'] = slots.ljust(8 * O['PLAYS_SLOTS'], b'\0')
    albums = [('First', 'Alpha'), ('First', 'Beta'), ('Kept', 'Gamma'), ('Second', 'Beta'), ('Second', ''),
              ('Demos', 'Alpha'), ('Novel', ''), ('Show', '')]  # the last three's songs are left out

    def album_of(r):
        album = text_of(r, 'album'), text_of(r, 'album_artist')
        return albums.index(album) if album in albums else -1
    of = C.CFUNCTYPE(C.c_int, C.c_void_p)(album_of)
    album_plays = q.fw.fn('album_plays', None, C.c_void_p, C.c_void_p)
    sql, query = [], q.library.query
    q.library.query = lambda text, row, ctx: sql.append(text) or query(text, row, ctx)
    sums = (C.c_uint * len(albums))()
    album_plays(C.cast(of, C.c_void_p), sums)
    assert list(sums) == [3, 4, 6, 1, 2, 0, 0, 0]
    assert not q.fw.calls('getAllMusic') and sql[0] == 'select id,fileurl,time from songtable'
    assert len(sql) == 2 and sql[1].startswith('select * from songtable not indexed where id in (')
    count = dict(table)  # main: every record getAllMusic(3) gives, scoped to music, through the query hook
    staged = q.fw.fn('staged', C.c_void_p, C.c_void_p, C.c_void_p, C.POINTER(C.c_int))
    whole = q.deques[staged(C.cast(q.fw.lib.songs_unsorted, C.c_void_p), 1, C.byref(C.c_int()))]
    want = [0] * len(albums)
    for r in whole:
        if count.get(file_key(text_of(r, 'path').encode())):
            want[of(r)] += count[file_key(text_of(r, 'path').encode())]
    assert len(whole) == 8 and list(sums) == want


# A list played: an album to its end, gapless, a folder's speed, and the queue menu's Play Next and Add to Queue.
def test_an_album_picked_from_its_list_plays_on_to_its_end_and_stops_there(q2):
    files, tags = music_card()
    q = q2(files, tags)
    q.update()
    q.albums()
    assert q.open_album('First', 'Alpha') == ['Dawn', 'Noon', 'Dusk']  # Beta's First is another album
    q.pick('Noon')
    assert q.opened == [ALPHA + '02 Noon.flac'] and q.now_playing() == ('2 of 3', 'First')
    q.play_for(SONG)  # Noon ends by itself
    assert q.opened[1:] == [ALPHA + '03 Dusk.flac'] and q.now_playing() == ('3 of 3', 'First')
    q.play_for(3)
    q.next_key()  # on the album's last track: the album is over, not round to its first (stock's own Next wraps)
    assert len(q.opened) == 2 and q.status == STOPPED
    q.pick('Dusk')
    q.play_for(SONG)  # and its end by itself stops too
    assert q.opened[2:] == [ALPHA + '03 Dusk.flac'] and q.status == STOPPED
    q.call('mclSetPlayMode', REPEAT_ALL)  # Play Mode: stock's Repeat All goes round
    q.pick('Dusk')
    q.play_for(SONG)
    assert q.opened[3:] == [ALPHA + '03 Dusk.flac', ALPHA + '01 Dawn.flac'] and q.now_playing() == ('1 of 3', 'First')


def test_gapless_takes_over_the_next_opened_ahead_and_a_play_next_closes_a_stale_one(q2):
    files, tags = music_card()
    q = q2(files, tags)
    C.c_ubyte.from_address(O['MCL_GAPLESS']).value = 1
    q.mcl.fd = 7  # the player's socket
    q.update()
    q.albums()
    q.open_album('First', 'Alpha')
    q.pick('Dawn')
    q.play_for(SONG - 6)
    assert q.preloads == [ALPHA + '02 Noon.flac']  # Noon, opened ahead
    q.songs()
    q.hold('Rise', QA['NEXT'])  # now Rise is next: the decoder holding Noon is told to let it go
    assert q.sent == [rb'{mcl-closegapless\null}']
    q.play_for(6)
    assert q.opened[1:] == [BETA + 'Second/01 Rise.flac'] and q.gapless == []  # Rise, from a cold start
    q.play_for(3 * SONG)
    assert [title_of(q, p) for p in q.opened] == ['Dawn', 'Rise', 'Noon', 'Dusk'] and q.status == STOPPED
    assert q.gapless == q.preloads[1:] == [ALPHA + '02 Noon.flac', ALPHA + '03 Dusk.flac']  # the rest seamless


@pytest.mark.parametrize('retry', [False, True])
def test_a_folder_speed_change_with_a_gapless_track_open_only_replaces_it_after_a_save(q2, restart, retry):
    q = q2(*music_card())
    C.c_ubyte.from_address(O['MCL_GAPLESS']).value = 1
    q.mcl.fd = 7
    q.update()
    q.albums()
    q.open_album('First', 'Alpha')
    q.pick('Dawn')
    q.call('mclSetPlaySpeed', 2)
    q.play_for(SONG - 6)
    noon, dusk = ALPHA + '02 Noon.flac', ALPHA + '03 Dusk.flac'
    assert q.preloads == [noon]
    files = q.disk.files
    speed, = [path for path in files if path.startswith('/mnt/data/ringnav-speed-')]
    saved = files[speed]

    def rename(src, dst, *_):
        return -1 if C.string_at(dst) == speed.encode() else q.disk.rename(src, dst)

    q.fw.mock('fw_rename', rename)
    before = len(q.speeds)
    q.call('mclSetPlaySpeed', 3)
    assert q.toasts[-1] == 'Could not save folder speed' and q.speeds[before:] == [2]
    assert files[speed] == saved and speed + '.tmp' not in files and not q.sent
    q.fw.mock('fw_rename', q.disk.rename)
    if retry:
        q.call('mclSetPlaySpeed', 3)
        assert q.sent == [rb'{mcl-closegapless\null}'] and files[speed] != saved

    q.play_for(6 + SONG)
    assert q.opened == [ALPHA + '01 Dawn.flac', noon, dusk]
    assert q.gapless == ([dusk] if retry else [noon, dusk])
    assert q.speeds[-1] == (3 if retry else 2)
    q = restart(q)
    q.albums()
    q.open_album('First', 'Alpha')
    q.pick('Dawn')
    assert q.speeds == [3 if retry else 2]


def test_a_folders_speed_holds_across_its_tracks_and_the_next_folder_plays_at_its_own(q2):
    files, tags = music_card()
    q = q2(files, tags)
    C.c_ubyte.from_address(O['MCL_GAPLESS']).value = 1
    q.update()
    q.albums()
    q.open_album('First', 'Alpha')
    q.pick('Dawn')
    q.songs()
    q.hold('Rise', QA['ADD'])
    assert q.speeds == [0]  # Dawn starts at its folder's speed: none chosen, normal
    q.call('mclSetPlaySpeed', 2)  # Now Playing's speed, chosen while Dawn plays
    assert q.speeds == [0, 2]
    q.play_for(3 * SONG)
    assert [title_of(q, p) for p in q.opened] == ['Dawn', 'Noon', 'Dusk', 'Rise']
    assert q.gapless == q.preloads == [ALPHA + '02 Noon.flac', ALPHA + '03 Dusk.flac']  # one folder: seamless
    assert q.speeds == [0, 2, 0]  # Rise, from another folder, was never opened ahead: a fresh start at its own
    q.call('mclSetPlayMode', REPEAT_ALL)
    q.play_for(SONG)  # round to Dawn: its folder's speed came back with it
    assert title_of(q, q.opened[-1]) == 'Dawn' and q.speeds == [0, 2, 0, 2]


def test_play_next_and_add_to_queue_join_the_album_playing(q2):
    files, tags = music_card()
    q = q2(files, tags)
    q.update()
    q.albums()
    q.open_album('First', 'Alpha')
    q.pick('Dawn')
    q.songs()  # Library → Songs, while Dawn plays
    q.hold('Rise', QA['NEXT'])
    q.hold('Gem', QA['ADD'])
    assert q.toasts == [] and q.now_playing() == ('1 of 5', 'First')
    q.play_for(SONG)
    assert q.opened[1:] == [BETA + 'Second/01 Rise.flac'] and q.now_playing() == ('2 of 5', 'Second')
    q.play_for(4 * SONG)
    assert [title_of(q, p) for p in q.opened] == ['Dawn', 'Rise', 'Noon', 'Dusk', 'Gem'] and q.status == STOPPED


@pytest.mark.parametrize('memory', range(3), ids=['off', 'track', 'location'])
def test_restore_previous_queue_returns_to_the_album_and_its_additions_once(q2, memory):
    q = q2(*music_card())
    q.fw.var('g_memory_play', C.c_ubyte).value = memory
    available = q.fw.fn('playback_has_previous', C.c_int)
    q.update()
    q.albums()
    q.open_album('First', 'Alpha')
    q.pick('Dawn')
    q.play_for(SONG + 14)
    q.songs()
    q.hold('Rise', QA['NEXT'])
    q.hold('Gem', QA['ADD'])
    assert not available()
    q.pick('Other', SONGS)
    q.play_for(6)
    assert available()
    q.hold_playing(QA['RESTORE_QUEUE'])
    assert not available() and q.elapsed() == 14 and q.status == PLAYING
    assert q.now_playing() == ('2 of 5', 'First')
    q.play_for(4 * SONG - 14)
    assert [title_of(q, p) for p in q.opened] == ['Dawn', 'Noon', 'Other', 'Noon', 'Rise', 'Dusk', 'Gem']
    assert q.status == STOPPED and not q.toasts


def test_restore_keeps_the_latest_queue_and_waits_for_a_playable_output_and_card(q2):
    files, tags = music_card()
    q = q2(files, tags)
    q.update()
    q.songs()
    q.pick('Gem', SONGS)
    q.albums()
    q.open_album('First', 'Alpha')
    q.pick('Dusk')
    q.play_for(12)
    q.call('player_play_pause')
    q.songs()
    q.pick('Fall', SONGS)
    q.play_for(4)
    q.fw.mock('check_forbid_play_no_headset', lambda *_: 1)
    q.hold_playing(QA['RESTORE_QUEUE'])
    assert q.elapsed() == 4 and title_of(q, q.opened[-1]) == 'Fall'
    q.fw.mock('check_forbid_play_no_headset', lambda *_: 0)
    missing = {p: files.pop(p) for p in list(files) if p.startswith(ALPHA)}
    q.hold_playing(QA['RESTORE_QUEUE'])
    assert q.toasts == ['Could not restore previous queue']
    assert q.elapsed() == 4 and title_of(q, q.opened[-1]) == 'Fall'
    files.update(missing)
    q.hold_playing(QA['RESTORE_QUEUE'])
    assert q.elapsed() == 12 and title_of(q, q.opened[-1]) == 'Dusk'
    assert not q.fw.fn('playback_has_previous', C.c_int)()


@pytest.mark.parametrize('change', ['place', 'refused', 'reordered', 'lost file', 'low space'])
def test_picking_another_song_reuses_only_an_unchanged_large_return_queue(q2, change):
    q = q2(*music_card())
    q.update()
    names = q.songs()
    q.deques[q.showlist].extend([q.rows()[names.index('Gem')]] * (1000 - len(names)))
    slot = '/mnt/data/ringnav-queue-previous'
    writes = []
    free = 3  # MiB, enough for the snapshot and two left over

    def space(path, fs, *_):
        words = (C.c_uint * 32).from_address(fs)
        words[1], words[7] = 4096, free * 256

    def opened(path, mode, *_):
        if C.string_at(path).decode() == slot + '.tmp':
            writes.append(free)
        return q.disk.fopen(path, mode)

    q.fw.mock('fw_statfs', space)
    q.fw.mock('fw_fopen', opened)
    q.pick('Dawn', SONGS)
    q.play_for(5)
    q.pick('Noon', SONGS)
    assert slot in q.disk.files and writes == [3]
    q.play_for(12)
    if change in ('reordered', 'low space'):
        rows = q.deques[q.queue]
        rows[0], rows[-1] = rows[-1], rows[0]
    if change == 'lost file':
        del q.disk.files[slot]
    if change == 'refused':
        q.fw.mock('stock_player_start_trampoline', lambda *_: -1)
    if change in ('place', 'low space'):
        free = 2
    q.pick('Dusk', SONGS)
    q.fw.mock('stock_player_start_trampoline', q.player_start)
    assert writes == ([3, 3] if change in ('reordered', 'lost file') else [3])
    assert title_of(q, q.opened[-1]) == ('Noon' if change == 'refused' else 'Dusk')
    if change == 'low space':
        assert not q.fw.fn('playback_has_previous', C.c_int)() and slot not in q.disk.files
        return
    q.hold_playing(QA['RESTORE_QUEUE'])
    assert (title_of(q, q.opened[-1]), q.elapsed()) == (('Dawn', 5) if change == 'refused' else ('Noon', 12))
    expected = list(names) + ['Gem'] * (1000 - len(names))
    if change == 'reordered':
        expected[0], expected[-1] = expected[-1], expected[0]
    assert [text_of(r, 'title') for r in q.deques[q.queue]] == expected
    assert slot not in q.disk.files


@pytest.mark.parametrize('failure', ['save', 'publish', 'refused'])
def test_restore_never_skips_back_two_queues(q2, failure):
    q = q2(*music_card())
    available = q.fw.fn('playback_has_previous', C.c_int)
    q.update()
    q.songs()
    q.pick('Gem', SONGS)
    q.albums()
    q.open_album('First', 'Alpha')
    q.pick('Dusk')
    assert available()
    slot = b'/tmp/q2-previous-queue'

    def rename(src, dst, *_):
        if C.string_at(dst) == (slot if failure == 'publish' else slot + b'.new'):
            return -1
        return q.disk.rename(src, dst)

    q.songs()
    q.fw.mock('fw_rename', rename)
    if failure == 'refused':
        q.fw.mock('stock_player_start_trampoline', lambda *_: -1)
    q.pick('Fall', SONGS)
    q.fw.mock('fw_rename', q.disk.rename)
    q.fw.mock('stock_player_start_trampoline', q.player_start)
    if failure == 'refused':  # Dusk never gave way to Fall, so Gem is still the previous queue
        assert available() and title_of(q, q.opened[-1]) == 'Dusk'
        q.hold_playing(QA['RESTORE_QUEUE'])
        assert title_of(q, q.opened[-1]) == 'Gem'
    else:
        assert title_of(q, q.opened[-1]) == 'Fall' and not available()
        assert not any(p.startswith(slot.decode()) for p in q.disk.files)


# Library → Shuffle, and Up Next: View Queue while a shuffle is on.
def shuffle_albums(q):
    q.fw.fn('shuffle_menu', C.c_int, C.c_void_p, C.c_void_p)(None, None)
    q.tap('Shuffle Albums')


def up_next(q):
    """View Queue in a shuffle: its rows after the playing one (the one marked ▶), each its title over its
    artist."""
    q.fw.fn('up_next', None)()
    rows = q.rows_of(q.last('scroll_view_create'))
    playing, = [k for k, (title, _) in enumerate(rows) if title.startswith('\u25b6 ')]
    return rows[playing + 1:]


@pytest.mark.parametrize('other', ['song', 'Shuffle Songs', 'Shuffle Albums'])
def test_restore_previous_queue_keeps_shuffle_draws_history_and_play_next(q2, other):
    q = q2(*music_card())
    q.update()
    q.fw.fn('shuffle_menu', C.c_int, C.c_void_p, C.c_void_p)(None, None)
    shuffle = q.last('scroll_view_create')
    q.tap('Shuffle Songs')
    q.play_for(2 * SONG + 5)
    last, playing = q.opened[-2:]
    q.songs()
    q.hold('Gem', QA['NEXT'])
    before = up_next(q)
    q.back()
    if other == 'song':
        q.albums()
        q.open_album('First', 'Beta')
        q.pick('Other')
    else:
        q.tap(other, shuffle)  # the same menu stays open beneath Now Playing
    q.play_for(3)
    q.hold_playing(QA['RESTORE_QUEUE'])
    assert q.mcl.mode == SHUFFLE and q.opened[-1] == playing and q.elapsed() == 5
    assert up_next(q) == before and before[0][0] == 'Gem'
    q.back()
    q.previous_key()
    assert q.opened[-1] == last
    q.albums()
    q.open_album('Second', 'Beta')
    q.pick('Fall')
    assert q.mcl.mode == LIST_PLAY  # Shuffle Songs still puts the original mode back


@pytest.mark.parametrize('back', [0, 1])
def test_restore_brings_back_a_large_shuffled_queue_where_it_was(q2, back):
    """More songs than a restart keeps as they are, shuffled and repeated: the same place in it, before and after."""
    q = q2(*music_card())
    q.update()
    names = q.songs()
    q.deques[q.showlist].extend([q.rows()[names.index('Gem')]] * (1000 - len(names)))
    q.pick('Dawn', SONGS)
    for kind, value in ((0, 1), (1, 5)):  # Shuffle Songs, Repeat All
        assert q.fw.fn('playback_set', C.c_int, C.c_int, C.c_int)(kind, value) == 1
    q.play_for(3 * SONG)
    for _ in range(back):
        q.previous_key()
    q.play_for(5)

    def upcoming():
        coming = (C.c_int * 50)()
        assert q.fw.fn('playback_upcoming', C.c_int, C.c_void_p, C.c_int)(coming, 50) == 50
        return q.mcl.pos, list(coming)

    before = upcoming()
    q.albums()
    q.open_album('First', 'Beta')
    q.pick('Other')
    q.play_for(3)
    q.hold_playing(QA['RESTORE_QUEUE'])
    assert upcoming() == before and len(q.deques[q.queue]) == 1000 and q.elapsed() == 5
    q.previous_key()
    q.next_key()
    assert upcoming() == before


@pytest.mark.parametrize('reused', [False, True], ids=['another album', 'the same list again'])
def test_restore_brings_back_the_shuffle_buttons_place_in_a_large_queue(q2, reused):
    """docs/internals.md: past 999 songs the list is a file, and the button's history, held pick and unplayed pool stay
    in memory, also when a pick in the same list leaves the file as it is."""
    q = q2(*music_card())
    q.update()
    q.call('mclSetPlayMode', SHUFFLE)
    names = q.songs()
    q.deques[q.showlist].extend([q.rows()[names.index('Gem')]] * (1000 - len(names)))
    q.pick('Dawn', SONGS)
    if reused:
        q.play_for(5)
        q.pick('Noon', SONGS)  # Dawn's queue is kept, and its file serves Noon's
    heard = [q.mcl.pos]
    for _ in range(3):
        q.play_for(SONG)
        heard.append(q.mcl.pos)
    q.previous_key()
    q.play_for(4)

    def place():
        return q.mcl.pos, q.elapsed(), q.mcl.mode, q.pool_left(), q.fw.fn('playback_held', C.c_int)()

    before = place()
    assert before[:3] == (heard[2], 4, SHUFFLE) and len(before[3]) > 990
    if not reused:
        q.albums()
        q.open_album('Second', 'Beta')
    q.pick('Dusk' if reused else 'Rise', *[SONGS] * reused)
    q.play_for(3)
    q.hold_playing(QA['RESTORE_QUEUE'])
    assert place() == before and len(q.deques[q.queue]) == 1000
    walked = []
    for key in (q.previous_key, q.previous_key, q.next_key, q.next_key, q.next_key):
        key()
        walked.append(q.mcl.pos)
    assert walked == [heard[i] for i in (1, 0, 1, 2, 3)]


def test_restore_while_walking_back_through_shuffle_songs(q2):
    q = q2(*music_card())
    q.update()
    q.fw.fn('shuffle_menu', C.c_int, C.c_void_p, C.c_void_p)(None, None)
    q.tap('Shuffle Songs')
    q.play_for(4 * SONG)
    path = q.opened[-4:]
    for _ in range(3):
        q.previous_key()
    q.play_for(4)
    assert q.opened[-1] == path[0]
    before = up_next(q)
    q.back()
    q.albums()
    q.open_album('Second', 'Beta')
    q.pick('Rise' if title_of(q, path[0]) != 'Rise' else 'Fall')
    q.hold_playing(QA['RESTORE_QUEUE'])
    assert q.opened[-1] == path[0] and q.elapsed() == 4 and up_next(q) == before
    q.back()
    q.play_for(3 * SONG - 4)
    assert q.opened[-4:] == path


@pytest.mark.parametrize('previous', [0, 2])
def test_restore_the_shuffle_buttons_history_pool_and_held_draw(q2, previous):
    q = q2(*music_card())
    q.update()
    q.call('mclSetPlayMode', SHUFFLE)
    q.songs()
    q.pick('Dawn', SONGS)
    q.play_for(3 * SONG)
    for _ in range(previous):
        q.previous_key()
    q.play_for(4)
    here, pool, held = q.opened[-1], q.pool_left(), q.fw.fn('playback_held', C.c_int)()
    q.albums()
    q.open_album('Second', 'Beta')
    q.pick('Rise')
    q.call('mclSetPlayMode', LIST_PLAY)
    q.hold_playing(QA['RESTORE_QUEUE'])
    assert q.opened[-1] == here and q.elapsed() == 4 and q.pool_left() == pool and q.mcl.mode == SHUFFLE
    assert held >= 0 and q.fw.fn('playback_held', C.c_int)() == held
    q.play_for(SONG - 4)
    assert q.mcl.pos == held
    q.previous_key()
    assert q.opened[-1] == here


@pytest.mark.parametrize('gone', [False, True], ids=['all there', 'two gone'])
def test_restore_brings_back_what_the_shuffle_button_played(q2, gone):
    """Previous goes back through the songs heard before the other list, and Next retraces them. A song gone from the card
    meanwhile drops out of them, or of the ones left to play."""
    files, tags = music_card()
    q = q2(files, tags)
    q.update()
    q.call('mclSetPlayMode', SHUFFLE)
    q.songs()
    q.pick('Dawn', SONGS)
    q.play_for(4 * SONG)
    heard = list(q.opened)
    q.previous_key()
    q.play_for(4)
    unheard = [p for p in (text_of(r, 'path') for r in q.deques[q.queue]) if p not in heard]
    assert len(heard) == 5 and len(unheard) == 2 and q.now_playing()[0] == '4 of 7'
    q.albums()
    q.open_album('Second', 'Beta')
    q.pick('Rise')
    if gone:
        for path in heard[1], unheard[0]:
            del files[path]
        heard, unheard = heard[:1] + heard[2:], unheard[1:]
    q.hold_playing(QA['RESTORE_QUEUE'])
    assert q.opened[-1] == heard[-2] and q.elapsed() == 4
    if not gone:
        assert q.now_playing()[0] == '4 of 7'
    q.next_key()
    assert q.opened[-1] == heard[-1]
    for path in heard[-2::-1]:
        q.previous_key()
        assert q.opened[-1] == path
    for path in heard[1:]:
        q.next_key()
        assert q.opened[-1] == path
    n = len(q.opened)
    q.play_for(len(unheard) * SONG)
    assert sorted(q.opened[n:]) == sorted(unheard)  # the rest of the pass, each once


@pytest.mark.parametrize('ended', [False, True], ids=['playing', 'ended'])
def test_restore_is_offered_for_a_queue_that_was_playing_and_never_for_the_one_before_it(q2, ended):
    q = q2(*music_card())
    available = q.fw.fn('playback_has_previous', C.c_int)
    q.update()
    q.songs()
    q.pick('Gem', SONGS)
    q.albums()
    q.open_album('Second', 'Beta')
    q.pick('Fall')
    assert available()  # Songs, from Gem
    q.play_for(SONG if ended else 5)
    assert q.status == (STOPPED if ended else PLAYING)
    q.albums()
    q.open_album('First', 'Beta')
    q.pick('Other')
    q.play_for(3)
    assert bool(available()) != ended
    q.hold_playing(QA['RESTORE_QUEUE'])
    assert title_of(q, q.opened[-1]) == ('Other' if ended else 'Fall') and q.elapsed() == (3 if ended else 5)


@pytest.mark.parametrize('first', ['large', 'small'])
def test_one_return_queue_is_kept_whatever_the_size_of_the_last(q2, first):
    """A queue of over 999 songs waits on the internal storage, a smaller one in RAM: the last goes as the next is kept."""
    small, large = '/tmp/q2-previous-queue', '/mnt/data/ringnav-queue-previous'
    q = q2(*music_card())
    q.update()
    kept = lambda: [p for p in q.disk.files if p.startswith((small, large))]

    def album():
        q.albums()
        q.open_album('First', 'Alpha')
        q.pick('Dusk')

    def songs():
        names = q.songs()
        q.deques[q.showlist].extend([q.rows()[names.index('Gem')]] * (1000 - len(names)))
        q.pick('Dawn', SONGS)

    steps = [songs, album, songs] if first == 'large' else [album, songs, album]
    for step in steps[:2]:
        step()
        q.play_for(5)
    assert kept() == [large if first == 'large' else small]
    steps[2]()
    assert kept() == [small if first == 'large' else large]


@pytest.mark.parametrize('poll', [True, False], ids=['with display updates', 'quick presses'])
def test_the_shuffle_button_retraces_listening_history_in_both_directions(q2, poll):
    files, tags = music_card()
    q = q2(files, tags)
    q.update()
    q.call('mclSetPlayMode', SHUFFLE)
    q.songs()
    q.pick('Dawn', SONGS)
    q.ui_pass()
    for _ in range(4):
        q.call('mclNextSong', 1)
        if poll:
            q.ui_pass()
    heard, pool = list(q.opened), q.pool_left()
    assert len(heard) == len(set(heard)) == 5
    for k in range(3, -1, -1):
        q.previous_key()
        if poll:
            q.ui_pass()
            assert q.now_playing()[0] == f'{k + 1} of 7'
        assert q.opened[-1] == heard[k]
        assert q.fw.fn('playback_held', C.c_int)() == [text_of(r, 'path') for r in q.deques[q.queue]].index(heard[k + 1])
    q.previous_key()
    assert q.opened[-1] == heard[0]
    for k in range(1, 5):
        q.next_key()
        if poll:
            q.ui_pass()
        assert q.opened[-1] == heard[k]
    assert q.pool_left() == pool and q.now_playing()[0] == '5 of 7'
    q.play_for(SONG)
    assert q.opened[-1] not in heard


@pytest.mark.parametrize('gapless', [0, 1])
def test_songs_that_end_by_themselves_retrace_what_previous_went_back_over(q2, gapless):
    q = q2(*music_card())
    q.update()
    C.c_ubyte.from_address(O['MCL_GAPLESS']).value, q.mcl.fd = gapless, 7
    q.call('mclSetPlayMode', SHUFFLE)
    q.songs()
    q.pick('Dawn', SONGS)
    q.play_for(3 * SONG)
    heard, pool = list(q.opened), q.pool_left()
    for _ in range(3):
        q.previous_key()
    q.play_for(3 * SONG)
    assert q.opened[-4:] == heard and q.pool_left() == pool
    q.play_for(SONG)
    assert q.opened[-1] not in heard


@pytest.mark.parametrize('then', ['next', 'the end', 'restore'])
def test_play_next_after_previous_comes_before_the_songs_previous_left(q2, then):
    q = q2(*music_card())
    q.update()
    q.call('mclSetPlayMode', SHUFFLE)
    q.songs()
    q.pick('Dawn', SONGS)
    q.play_for(3 * SONG)
    q.previous_key(), q.previous_key()
    pick = next(t for t in ('Gem', 'Rise', 'Fall', 'Dusk') if t not in [title_of(q, p) for p in q.opened[-3:]])
    q.hold(pick, QA['NEXT'])
    if then == 'restore':
        q.albums()
        q.open_album('First', 'Beta')
        q.pick('Other')
        q.hold_playing(QA['RESTORE_QUEUE'])
    if then == 'the end':
        q.play_for(SONG)
    else:
        q.next_key()
    assert title_of(q, q.opened[-1]) == pick


def test_view_queue_keeps_the_shuffle_buttons_history_and_next_song(q2):
    files, tags = music_card()
    q = q2(files, tags)
    q.update()
    q.call('mclSetPlayMode', SHUFFLE)
    q.songs()
    q.pick('Dawn', SONGS)
    q.play_for(2 * SONG)
    first, second, current = [title_of(q, p) for p in q.opened]
    pool = q.pool_left()
    held = q.fw.fn('playback_held', C.c_int)()
    assert held >= 0
    next_song = text_of(q.deques[q.queue][held], 'title')
    q.hold_playing(QA['QUEUE'])
    assert [title for title, _ in q.rows_of(q.last('scroll_view_create'))] == [first, second, '▶ ' + current, next_song]
    assert q.pool_left() == pool and q.now_playing()[0] == '3 of 7'
    q.play_for(SONG)
    assert title_of(q, q.opened[-1]) == next_song and q.now_playing()[0] == '4 of 7'


def test_shuffle_albums_plays_each_album_whole_in_turn_as_up_next_said(q2):
    files, tags = music_card()
    q = q2(files, tags)
    C.c_ubyte.from_address(O['MCL_GAPLESS']).value = 1
    q.update()
    shuffle_albums(q)
    assert len(q.opened) == 1
    rows = up_next(q)
    q.play_for(7 * SONG)
    played = [title_of(q, p) for p in q.opened]
    assert played[1:] == [title for title, _ in rows] and q.status == STOPPED  # Up Next was right; one pass, then stop
    assert q.gapless == q.preloads == q.opened[1:]  # each next opened ahead, in the shuffle's order, and taken over
    assert sorted(played) == sorted(q.songs())  # every song the Library shows, once
    albums = [album_of(q, p) for p in q.opened]
    runs = [a for i, a in enumerate(albums) if not i or albums[i - 1] != a]
    assert sorted(runs) == [('First', 'Alpha'), ('First', 'Beta'), ('Kept', 'Gamma'), ('Second', 'Beta')]  # each whole
    for album in runs:
        tracks = [q.library.tags[p]['track'] for p in q.opened if album_of(q, p) == album]
        assert tracks == sorted(tracks)  # and in its order


def test_shuffle_albums_goes_on_to_its_next_album_where_the_speed_changes(q2):
    """An album with a speed of its own can't be opened ahead from one at another speed (ringnav_open_preload): the
    change then starts Up Next's song afresh, not the queue's next row."""
    files, tags = music_card()
    q = q2(files, tags)
    C.c_ubyte.from_address(O['MCL_GAPLESS']).value = 1
    q.update()
    q.albums()
    q.open_album('First', 'Alpha')
    q.pick('Dawn')
    q.call('mclSetPlaySpeed', 2)  # kept for Alpha's folder
    shuffle_albums(q)
    first, rows = len(q.opened), [title for title, _ in up_next(q)]
    q.play_for(7 * SONG)
    assert [title_of(q, p) for p in q.opened[first:]] == rows and q.status == STOPPED
    assert 0 < len(q.gapless) < len(rows)  # the changes of speed were starts, the others gapless


def test_a_replay_from_view_queue_replaces_the_gapless_preload_then_the_pass_plays_on(q2):
    from test_e2e_shuffle_wake import hold_row  # that module imports this one, so not at the top

    files, tags = music_card()
    q = q2(files, tags)
    C.c_ubyte.from_address(O['MCL_GAPLESS']).value = 1
    q.mcl.fd = 7  # the player's socket
    q.update()
    shuffle_albums(q)
    first = title_of(q, q.opened[0])
    upcoming = [title for title, _ in up_next(q)]

    q.play_for(SONG - 6)
    assert [title_of(q, path) for path in q.preloads] == upcoming[:1]
    hold_row(q, 1)  # already next, so the decoder opened ahead should take over
    q.play_for(SONG)
    assert q.gapless == q.opened[1:] and not q.sent
    assert [title_of(q, path) for path in q.preloads] == upcoming[:2]

    # Six seconds before the second change, ask to hear the first song again.
    hold_row(q, 0)
    assert q.sent == [rb'{mcl-closegapless\null}']
    assert [title for title, _ in up_next(q)] == [first] + upcoming[1:]
    q.back()
    q.play_for(6 + len(upcoming) * SONG)
    assert [title_of(q, path) for path in q.opened] == [first, upcoming[0], first] + upcoming[1:]
    assert [title_of(q, path) for path in q.gapless] == upcoming and q.status == STOPPED


def test_a_pick_from_up_next_plays_it_and_previous_gives_back_what_it_jumped(q2):
    files, tags = music_card()
    q = q2(files, tags)
    q.update()
    shuffle_albums(q)
    first = q.opened[0]
    q.hold_playing(QA['QUEUE'])  # View Queue: in a shuffle, Up Next
    playing, *rows = q.rows_of(q.last('scroll_view_create'))
    page = q.pages[-1]
    assert playing[0] == '\u25b6 ' + title_of(q, first) and len(rows) == 6  # nothing played before it
    q.tap(rows[2][0])  # the third: two jumped
    assert title_of(q, q.opened[-1]) == rows[2][0] and page not in q.pages  # it plays, and Up Next closes
    q.play_for(3)
    q.previous_key()  # 3 s in: back to the track the pick left
    assert q.opened[-1] == first
    q.play_for(SONG)  # on in the order from there: the jumped tracks come back
    assert title_of(q, q.opened[-1]) == rows[0][0]
    q.play_for(6 * SONG)
    assert [title_of(q, p) for p in q.opened[4:]] == [title for title, _ in rows[1:]] and q.status == STOPPED


def test_shuffle_songs_plays_each_song_once_a_pass_and_the_next_list_picked_plays_as_before(q2):
    files, tags = music_card()
    q = q2(files, tags)
    q.update()
    q.fw.fn('shuffle_menu', C.c_int, C.c_void_p, C.c_void_p)(None, None)
    q.tap('Shuffle Songs')
    assert q.mcl.mode == SHUFFLE  # saved as stock's Shuffle
    rows = [title for title, _ in up_next(q)]
    assert len(rows) == 6 + 7  # the rest of this pass, then the whole of the next (Repeat All)
    q.play_for(13 * SONG)
    played = [title_of(q, p) for p in q.opened]
    assert played[1:] == rows and q.status == PLAYING  # as Up Next said, across the passes
    assert sorted(played[:7]) == sorted(played[7:]) == sorted(q.songs())  # each pass every song once
    q.albums()
    q.open_album('Second', 'Beta')
    q.pick('Rise')  # another list: the play mode Shuffle Songs replaced, List Play, is back
    assert q.mcl.mode == LIST_PLAY
    q.play_for(2 * SONG)
    assert [title_of(q, p) for p in q.opened[14:]] == ['Rise', 'Fall'] and q.status == STOPPED


def test_an_albums_own_shuffle_plays_only_its_songs_each_once_a_pass(q2):
    files, tags = music_card()
    q = q2(files, tags)
    q.update()
    q.albums()
    q.menu(QM['ALBUM'], ALBUMS, 0, 4, q.rows()[0], QA['SHUFFLE'])
    q.play_for(9 * SONG - 1)
    played = [title_of(q, p) for p in q.opened]
    assert [sorted(played[i:i + 3]) for i in range(0, len(played), 3)] == [['Dawn', 'Dusk', 'Noon']] * 3


# Crossfade's fade for the next change, which hciplayer's filter reads from /tmp/q2xfade.
ECHO = BETA + 'Second/03 Echo.dsf'


def fade(q):
    """The fade the next change gets, in ms, and the stops counted: none until one is first asked for."""
    cell = q.disk.shared.get(XFADE_FILE)
    return (0, 0) if cell is None else (cell.value & 0xffff, cell.value >> 16)


def test_crossfade_fades_into_another_album_only_and_never_into_dsd(q2):
    files, tags = music_card()
    tags[ECHO] = dict(title='Echo', album='Second', artist='Beta', album_artist='Beta', track=3, seconds=SONG)
    files[ECHO] = b'\0' * 64
    q = q2(files, tags, config={'XFADE': '1', 'XFADESEC': '6'})
    gapless = C.c_ubyte.from_address(O['MCL_GAPLESS'])
    gapless.value = 1
    q.update()
    q.albums()
    q.open_album('First', 'Alpha')
    q.pick('Noon')
    q.songs()
    q.hold('Other', QA['ADD'])  # First too, but Beta's
    q.hold('Echo', QA['ADD'])
    q.ui_pass()
    assert fade(q) == (0, 0)  # Noon into Dusk: one album, gapless
    q.play_for(SONG)
    assert title_of(q, q.opened[-1]) == 'Dusk' and fade(q) == (6000, 0)  # into another album of the same name
    gapless.value = 0
    q.ui_pass()
    assert fade(q) == (0, 0)  # stock's Gapless off: no fade either
    gapless.value = 1
    q.play_for(SONG)
    assert title_of(q, q.opened[-1]) == 'Other' and fade(q) == (0, 0)  # into DSD, which skips the filter
    q.play_for(SONG)
    assert title_of(q, q.opened[-1]) == 'Echo' and fade(q) == (0, 0)  # the last: nothing after it
    q.play_for(SONG)
    assert q.status == STOPPED and fade(q) == (0, 1)  # the queue's end is a stop, counted once
    q.play_for(3)
    assert fade(q) == (0, 1)


def test_play_next_replaces_a_preloaded_fade_with_a_dsd_track(q2):
    files, tags = music_card()
    tags[ECHO] = dict(title='Echo', album='Second', artist='Beta', album_artist='Beta', track=3, seconds=SONG)
    files[ECHO] = b'\0' * 64
    q = q2(files, tags, config={'XFADE': '1', 'XFADESEC': '6'})
    C.c_ubyte.from_address(O['MCL_GAPLESS']).value = 1
    q.mcl.fd = 7
    q.update()
    q.albums()
    q.open_album('First', 'Alpha')
    q.pick('Noon')
    q.songs()
    q.hold('Rise', QA['NEXT'])
    q.play_for(SONG - 6)
    assert [title_of(q, p) for p in q.preloads] == ['Rise'] and fade(q) == (6000, 0)

    # The gapless decoder already has Rise. Echo takes its slot but bypasses the fade filter.
    q.hold('Echo', QA['NEXT'])
    q.ui_pass()
    assert q.sent == [rb'{mcl-closegapless\null}'] and fade(q) == (0, 0)
    q.play_for(6)
    assert q.opened[-1] == ECHO and not q.gapless
    q.play_for(SONG)
    assert title_of(q, q.opened[-1]) == 'Rise' and fade(q) == (6000, 0)  # Rise into Dusk
    q.play_for(2 * SONG)
    assert [title_of(q, p) for p in q.opened] == ['Noon', 'Echo', 'Rise', 'Dusk']
    assert q.status == STOPPED and fade(q) == (0, 1)


def test_under_stock_shuffle_crossfade_asks_about_the_very_track_that_plays_next(q2):
    files, tags = music_card()
    tags[ECHO] = dict(title='Echo', album='Second', artist='Beta', album_artist='Beta', track=3, seconds=SONG)
    files[ECHO] = b'\0' * 64
    q = q2(files, tags, config={'XFADE': '1', 'XFADESEC': '6'})
    C.c_ubyte.from_address(O['MCL_GAPLESS']).value = 1
    q.update()
    q.call('mclSetPlayMode', SHUFFLE)  # Play Mode: stock's Shuffle, which draws each next at the change
    q.songs()
    q.pick('Dawn', SONGS)
    asked = []
    for _ in range(24):
        q.play_for(SONG - 1)
        drawn = len(q.pool_left()) >= 2  # drawn ahead; with one left the pool refills at the change, unknown
        ms = fade(q)[0]
        q.play_for(1)
        if drawn:
            asked.append((ms, q.opened[-1] == ECHO))
    # Stock's pool holds the queue's 8 at the first change and loses the track left at each; emptied, it refills with
    # the 7 not playing. So the 8th, 15th and 22nd changes draw at the change and the other 21 were drawn ahead. The
    # first 7 are one pass over the pool, the 7 tracks after Dawn each once: the DSD file comes next once among them.
    assert len(asked) == 24 - 3 and sum(dsd for _, dsd in asked[:7]) == 1
    # no fade into the DSD file exactly when it comes next: the fade was set for the track that then played
    assert all((ms == 0) == dsd for ms, dsd in asked)


# A restart: Memory Playback's queue and a long track's place.
@pytest.fixture
def restart(library, tmp_path, q2):
    """Power off and on: the next firmware, freshly loaded, with the card and the flash as they were (the database
    on it too), and stock's player globals zeroed as at boot."""
    loaded = []

    def boot(q, memory_play=0):
        (tmp_path/f'boot{len(loaded)}').mkdir()
        loaded.append(host.Fw(library, tmp_path/f'boot{len(loaded)}'))
        C.memset(O['MCL_POOL'], 0, O['MCL_FD'] + 4 - O['MCL_POOL'])
        loaded[-1].var('g_memory_play', C.c_ubyte).value = memory_play
        return q2(q.disk.files, config=q.config, firmware=loaded[-1], library=q.library)
    yield boot
    for f in loaded:
        f.close()


EPISODE = '/mnt/mmc/Podcasts/Show/Episode 1.mp3'
NOVEL = '/mnt/mmc/Audiobooks/Novel/Novel.m4b'


TRACK, LOCATION = 1, 2  # Memory Playback


def place(q, path):
    """The resume ring's saved place for path (resume.c spots: RESUME_SLOTS of key, seconds), None for none."""
    words = 2 * O['RESUME_SLOTS']
    ring = struct.unpack(f'<{words}I', q.disk.files.get(RESUME_FILE, bytes(4 * words)))
    return next((ring[i + 1] for i in range(0, words, 2) if ring[i] == file_key(path.encode())), None)


@pytest.mark.parametrize('path', [EPISODE, NOVEL])
@pytest.mark.parametrize('memory_play', [TRACK, LOCATION])
def test_a_long_file_paused_and_powered_off_comes_back_at_its_place(q2, restart, memory_play, path):
    files, tags = music_card()
    tags[path]['seconds'] = 45 * 60
    q = q2(files, tags)
    q.fw.var('g_memory_play', C.c_ubyte).value = memory_play
    q.update()
    folder, name = path.rsplit('/', 1)
    assert q.folder(folder) == [name]
    q.pick_file(name)
    q.play_for(10 * 60)
    q.call('player_play_pause')  # paused at about 10:00
    at = q.elapsed()
    q.play_for(5)
    assert place(q, path) == at  # the place is kept as the time stands still
    q.call('save_memoryplay_info')  # the power-off page's save

    q = restart(q, memory_play)
    out = q.boot_resume()
    assert [text_of(r, 'path') for r in q.deques[out]] == [path]
    assert q.opened == [path] and q.status == PAUSED  # paused on Home until Play
    q.play_for(3)
    assert q.seeks == [] and q.elapsed() == (0 if memory_play == TRACK else at)  # a paused boot waits
    q.call('player_play_pause')
    q.play_for(3)
    # Location starts at the second the snapshot kept; Track at 0, and the episode's own place takes it there
    assert q.seeks == ([at] if memory_play == TRACK else []) and at < q.elapsed() <= at + 3
    seeks, opened, toasts, sec = list(q.seeks), len(q.opened), len(q.toasts), q.elapsed()
    if path == EPISODE:  # a podcast: Previous goes 15 s back and Next 30 s on, asking nothing, and the place follows
        q.previous_key()
        assert q.seeks == seeks + [sec - 15]
        q.next_key()
        q.next_key()
        assert q.seeks == seeks + [sec - 15, sec + 15, sec + 45] and len(q.opened) == opened and len(q.toasts) == toasts
        q.call('player_play_pause')
        q.play_for(5)
        assert q.elapsed() == sec + 45 and place(q, path) == sec + 45
        return
    # Previous past 10 s: stock starts a track over, but on a place it only asks, and plays on
    q.previous_key()
    q.play_for(4)
    assert q.seeks == seeks and len(q.opened) == opened and len(q.toasts) == toasts + 1 and q.elapsed() == sec + 4
    q.previous_key()  # more than 3 s after it asked: it asks again
    q.play_for(1)
    assert q.seeks == seeks and len(q.toasts) == toasts + 2 and place(q, path) == at
    q.previous_key()  # pressed again within the 3 s: from its start, and the place goes with it
    q.play_for(1)
    assert q.seeks == seeks + [0] and len(q.opened) == opened and q.elapsed() == 1 and place(q, path) is None


def test_the_jump_to_a_saved_place_is_marked_for_a_crossfade_under_way(q2):
    files, tags = music_card()
    rise = BETA + 'Second/01 Rise.flac'
    tags[rise]['seconds'] = 45 * 60
    files[RESUME_FILE] = struct.pack('<Ii', file_key(rise.encode()), 20 * 60)
    q = q2(files, tags, config={'XFADE': '1', 'XFADESEC': '6'})
    C.c_ubyte.from_address(O['MCL_GAPLESS']).value = 1
    marked, seek = [], q.seek
    q.fw.mock('stock_seek_time_trampoline', lambda sec, *_: marked.append(fade(q)[0] & 0x8000) or seek(sec))
    q.update()
    q.albums()
    q.open_album('First', 'Alpha')
    q.pick('Noon')
    q.songs()
    q.hold('Rise', QA['NEXT'])
    q.play_for(SONG - 1)
    assert fade(q) == (6000, 0)
    q.play_for(4)
    assert q.opened[-1] == rise and q.seeks == [20 * 60] and marked == [0x8000]
    q.next_key()
    q.ui_pass()
    assert q.opened[-1] != rise and not fade(q)[0] & 0x8000  # the next change starts without it


def test_picking_another_file_before_play_after_a_restart_keeps_both_places(q2, restart):
    files, tags = music_card()
    tags[EPISODE]['seconds'] = tags[NOVEL]['seconds'] = 45 * 60
    q = q2(files, tags)
    q.fw.var('g_memory_play', C.c_ubyte).value = TRACK
    q.update()

    def pick_path(player, path):
        folder, name = path.rsplit('/', 1)
        player.folder(folder)
        player.pick_file(name)

    pick_path(q, NOVEL)
    q.play_for(90)
    pick_path(q, EPISODE)
    q.play_for(45)
    q.call('player_play_pause')
    q.play_for(5)
    assert place(q, NOVEL) == 90 and place(q, EPISODE) == 45
    q.call('save_memoryplay_info')

    q = restart(q, TRACK)
    q.boot_resume()
    q.play_for(3)
    assert q.opened == [EPISODE] and q.status == PAUSED and q.elapsed() == 0 and not q.seeks

    # Leave before Play. The paused zero mustn't replace the episode's place when the book opens.
    pick_path(q, NOVEL)
    q.play_for(3)
    assert q.seeks == [90] and place(q, EPISODE) == 45
    pick_path(q, EPISODE)
    q.play_for(3)
    assert q.opened == [EPISODE, NOVEL, EPISODE] and q.seeks == [90, 45]


def test_a_podcast_skipped_to_its_end_goes_on_to_the_next_episode(q2):
    files, tags = music_card()
    second = EPISODE.replace('1.mp3', '2.mp3')
    files[second], tags[second] = files[EPISODE], dict(tags[EPISODE], title='Episode 2')
    tags[EPISODE]['seconds'] = tags[second]['seconds'] = 45 * 60
    q = q2(files, tags)
    q.update()
    q.folder('/mnt/mmc/Podcasts/Show')
    q.pick_file('Episode 1.mp3')
    q.play_for(44 * 60 + 50)
    q.next_key()
    assert q.seeks == [45 * 60 - 1] and q.opened == [EPISODE]
    q.play_for(3)  # its last second, then a change nobody pressed for
    assert q.seeks == [45 * 60 - 1] and q.opened == [EPISODE, second] and q.elapsed() == 2


@pytest.mark.parametrize('large', [False, True], ids=['album', 'past 999'])
def test_the_shuffle_button_keeps_play_next_across_a_restart_once(q2, restart, large):
    q = q2(*music_card())
    q.fw.var('g_memory_play', C.c_ubyte).value = LOCATION
    q.update()
    q.call('mclSetPlayMode', SHUFFLE)
    q.songs()
    q.pick('Dawn', SONGS)
    if large:
        songs = q.deques[q.queue]
        songs[:] = [q.now()] * 999
        q.mcl.pos = 998
    q.play_for(6)
    q.hold('Gem', QA['NEXT'])
    q.call('save_memoryplay_info')

    q = restart(q, LOCATION)
    q.fw.fn('ringnav_bootmode', C.c_int, C.c_int, C.c_int)(SHUFFLE, 0)
    q.boot_resume()
    q.call('player_play_pause')
    assert q.elapsed() == 6 and title_of(q, q.opened[-1]) == 'Dawn'
    assert q.fw.fn('shuffle_forced', C.c_int)() == q.mcl.pos + 1
    q.next_key()
    assert title_of(q, q.opened[-1]) == 'Gem'
    q.call('save_memoryplay_info')

    q = restart(q, LOCATION)
    q.fw.fn('ringnav_bootmode', C.c_int, C.c_int, C.c_int)(SHUFFLE, 0)
    q.boot_resume()
    assert q.fw.fn('shuffle_forced', C.c_int)() == -1


def test_a_shuffle_restarted_with_memory_playback_plays_on_in_the_order_it_had(q2, restart):
    files, tags = music_card()
    q = q2(files, tags)
    q.fw.var('g_memory_play', C.c_ubyte).value = TRACK
    q.update()
    q.fw.fn('shuffle_menu', C.c_int, C.c_void_p, C.c_void_p)(None, None)
    q.tap('Shuffle Songs')
    rows = [title for title, _ in up_next(q)]
    q.play_for(2 * SONG + 5)  # the third song of the pass, 5 s in
    playing = title_of(q, q.opened[-1])
    assert playing == rows[1]
    q.call('save_memoryplay_info')

    q = restart(q, TRACK)
    q.boot_resume()
    q.call('player_play_pause')
    assert [title_of(q, p) for p in q.opened] == [playing] and q.elapsed() == 0  # Track: the song, from its start
    assert [title for title, _ in up_next(q)] == rows[2:]  # Up Next as it was
    q.play_for(11 * SONG)
    assert [title_of(q, p) for p in q.opened[1:]] == rows[2:]  # the rest of the pass, then the next as it was drawn


@pytest.mark.parametrize('mode', [LIST_PLAY, SHUFFLE])
def test_the_play_mode_put_back_at_start_up_is_no_choice_that_ends_the_shuffle(q2, restart, mode):
    """The start puts the saved play mode back (ringnav_bootmode) before Memory Playback's queue. A mode the user
    chooses ends the hold menu's shuffle and its saved queue; this one must not."""
    files, tags = music_card()
    q = q2(files, tags)
    q.fw.var('g_memory_play', C.c_ubyte).value = TRACK
    q.update()
    shuffle_albums(q)
    q.fw.fn('playback_set', C.c_int, C.c_int, C.c_int)(0, 1)
    q.play_for(SONG + 5)
    rows = [title for title, _ in up_next(q)]
    q.call('save_memoryplay_info')

    q = restart(q, TRACK)
    q.fw.fn('ringnav_bootmode', C.c_int, C.c_int, C.c_int)(mode, 0)
    q.boot_resume()
    q.call('player_play_pause')
    assert q.mcl.mode == mode and [title for title, _ in up_next(q)] == rows
    q.play_for(len(rows) * SONG)
    assert [title_of(q, p) for p in q.opened[1:]] == rows


# Audiobooks: an M4B's chapters (ffmpeg's ffmetadata) and a CUE book's place.


CHAPTERS = (b';FFMETADATA1\ntitle=Novel\n' + b''.join(
    b'[CHAPTER]\nTIMEBASE=1/1000\nSTART=%d\nEND=%d\ntitle=%s\n' % (start * 1000, end * 1000, title)
    for start, end, title in ((0, 1200, b'Opening'), (1200, 3000, b'The Road'), (3000, 5400, b'The Sea'),
                              (5400, 10800, b'Home'))))


class Ffmpeg:
    """/usr/bin/ffmpeg as chapters.c runs it, forked onto a pipe: its ffmetadata, then a clean exit."""
    def __init__(self, q, output):
        self.output, self.left, self.runs = output, b'', 0
        q.fw.mock('chapter_pipe2', self.pipe2)
        q.fw.mock('fw_fork', lambda *_: 4321)
        q.fw.mock('fw_fcntl', lambda *_: 0)
        q.fw.mock('fw_read', self.read)
        q.fw.mock('fw_waitpid', lambda pid, status, *_: C.c_int.from_address(status).__setattr__('value', 0) or pid)

    def pipe2(self, fds, flags, *_):
        C.cast(fds, C.POINTER(C.c_int))[0], C.cast(fds, C.POINTER(C.c_int))[1] = 5, 6
        self.left, self.runs = self.output, self.runs + 1
        return 0

    def read(self, fd, out, n, *_):
        chunk, self.left = self.left[:n], self.left[n:]
        C.memmove(out, chunk, len(chunk))
        return len(chunk)


def chapters(q):
    """Now Playing's hold → Chapters, once ffmpeg has answered: its rows, each a title over its start."""
    q.hold_playing(QA['CHAPTERS'])
    q.run_timers()
    return q.rows_of(q.last('scroll_view_create'))


def test_an_audiobooks_chapter_takes_it_there_and_its_place_follows_it(q2):
    files, tags = music_card()
    tags[NOVEL]['seconds'] = 3 * 3600
    q = q2(files, tags)
    Ffmpeg(q, CHAPTERS)
    q.update()
    q.folder('/mnt/mmc/Audiobooks/Novel')
    q.pick_file('Novel.m4b')
    q.play_for(3)
    q.call('player_seek_time', 25 * 60)  # a scrub to 25:00
    q.play_for(60)
    assert chapters(q) == [('Opening', '0:00:00'), ('The Road', '0:20:00'), ('The Sea', '0:50:00'), ('Home', '1:30:00')]
    page = q.pages[-1]
    q.tap('The Sea')
    assert q.seeks[-1] == 3000 and page not in q.pages  # there, and the page closes
    q.play_for(65)
    assert 3065 - 60 < place(q, NOVEL) <= 3065  # the place moves on with the listening
    q.folder('/mnt/mmc/Podcasts/Show')
    q.pick_file('Episode 1.mp3')
    q.play_for(5)
    assert place(q, NOVEL) == 3065  # another track: the book's place where it was left
    q.folder('/mnt/mmc/Audiobooks/Novel')
    q.pick_file('Novel.m4b')
    q.play_for(3)
    assert q.seeks[-1] == 3065  # back to the book: where it was
    playing = len(q.opened), list(q.seeks), q.elapsed()
    q.pick_file('Novel.m4b')
    assert (len(q.opened), q.seeks, q.elapsed()) == playing  # its row again, playing on its place: nothing starts over
    q.folder('/mnt/mmc/Podcasts/Show')
    q.pick_file('Episode 1.mp3')
    q.play_for(5)
    q.folder('/mnt/mmc/Audiobooks/Novel')
    q.pick_file('Novel.m4b')
    assert chapters(q)[1] == ('The Road', '0:20:00')
    q.tap('The Road')  # a chapter picked as the book starts, before its place could take it back
    q.play_for(5)
    assert q.seeks[-1] == 1200 and q.elapsed() == 1205  # the chapter, not the place


SAGA = '/mnt/mmc/Audiobooks/Saga/Saga.mp3'


@pytest.mark.parametrize('mode, elapsed', [(TRACK, 0), (LOCATION, 105)])
def test_restore_previous_queue_seeks_within_the_right_cue_track(q2, restart, mode, elapsed):
    files, tags = music_card()
    tags[SAGA] = dict(album='Saga', artist='Teller', seconds=2400,
                      cue=[(0, 600, 'Part 1'), (600, 1500, 'Part 2'), (1500, 0, 'Part 3')])
    files[SAGA] = b'\0' * 64
    q = q2(files, tags)
    q.fw.var('g_memory_play', C.c_ubyte).value = mode
    q.update()
    q.folder('/mnt/mmc/Audiobooks/Saga')
    q.pick_file('Part 2')
    q.play_for(100)
    q.songs()
    q.pick('Dawn', SONGS)
    q.play_for(3)
    q.hold_playing(QA['RESTORE_QUEUE'])
    assert q.opened[-1] == (SAGA, 600) and q.elapsed() == 100
    q.play_for(5)
    assert q.elapsed() == 105 and not q.seeks
    q.call('save_memoryplay_info')
    q = restart(q, mode)
    q.boot_resume()
    assert q.opened == [(SAGA, 600)] and q.elapsed() == elapsed


def test_a_cue_books_place_is_the_files_and_resume_takes_it_back_into_the_chapter(q2):
    files, tags = music_card()
    tags[SAGA] = dict(album='Saga', artist='Teller', seconds=2400,
                      cue=[(0, 600, 'Part 1'), (600, 1500, 'Part 2'), (1500, 0, 'Part 3')])
    files[SAGA] = b'\0' * 64
    q = q2(files, tags)
    q.update()
    assert q.folder('/mnt/mmc/Audiobooks/Saga') == ['Part 1', 'Part 2', 'Part 3']
    q.pick_file('Part 2')
    q.play_for(20)
    assert place(q, SAGA) is None  # a chapter's first 30 s keep the book's place as it was
    q.play_for(80)
    q.folder('/mnt/mmc/Podcasts/Show')
    q.pick_file('Episode 1.mp3')
    q.play_for(3)
    assert place(q, SAGA) == 600 + 100  # the file's second: the chapter's start and what was heard of it
    q.folder('/mnt/mmc/Audiobooks/Saga')
    q.pick_file('Part 3')
    q.play_for(3)
    assert q.opened[-1] == (SAGA, 1500) and q.seeks == [] and q.elapsed() == 3  # a chapter picked: from its start
    q.folder('/mnt/mmc/Podcasts/Show')
    q.pick_file('Episode 1.mp3')
    q.play_for(3)
    assert place(q, SAGA) == 700  # Part 3's 3 s were no place
    q.folder('/mnt/mmc/Audiobooks/Saga')
    q.hold('Part 1', QA['RESUME'])  # the hold menu's Resume on any of its rows
    q.play_for(3)
    # the chapter holding the place, then into it once it plays (a new track waits a poll), and on from there
    assert q.opened[-1] == (SAGA, 600) and q.seeks == [100] and 100 < q.elapsed() <= 100 + 3


def saga(q2, *others):
    """A Q2 with a CUE book in three parts, others (files) beside it in its folder."""
    files, tags = music_card()
    tags[SAGA] = dict(album='Saga', artist='Teller', seconds=2400,
                      cue=[(0, 600, 'Part 1'), (600, 1500, 'Part 2'), (1500, 0, 'Part 3')])
    for path in (SAGA, *others):
        files[path] = b'\0' * 64
    q = q2(files, tags)
    q.update()
    return q


def hear(q, part, seconds, start=0):
    """A part of the book picked in its folder and heard from start, then a podcast."""
    q.folder('/mnt/mmc/Audiobooks/Saga')
    q.pick_file(part)
    if start:
        q.call('player_seek_time', start)
    q.play_for(seconds)
    q.folder('/mnt/mmc/Podcasts/Show')
    q.pick_file('Episode 1.mp3')
    q.play_for(3)


def test_a_cue_book_left_near_the_end_of_a_middle_part_goes_on_there(q2):
    """Only the last part's end is the book's: a place in the last 30 s of another is one to go on from."""
    q = saga(q2)
    hear(q, 'Part 2', 10, start=880)  # 10 s before Part 3
    assert place(q, SAGA) == 600 + 890
    q.folder('/mnt/mmc/Audiobooks/Saga')
    q.hold('Part 1', QA['RESUME'])
    q.play_for(3)
    assert q.opened[-1] == (SAGA, 600) and q.seeks[-1] == 890
    hear(q, 'Part 3', 10, start=880)
    assert place(q, SAGA) is None  # the book's own end: finished


def test_a_cue_books_first_part_is_a_part_as_the_others_are(q2):
    """docs/manual/guide.html: a chapter you select plays from its start, and becomes your position after 30 seconds.
    The first part starts where the file does, which makes it no plain file."""
    q = saga(q2)
    hear(q, 'Part 2', 100)
    hear(q, 'Part 1', 20)
    assert place(q, SAGA) == 700  # 20 s of Part 1 are no place yet
    hear(q, 'Part 1', 100)
    assert place(q, SAGA) == 100
    q.folder('/mnt/mmc/Audiobooks/Saga')
    q.pick_file('Part 1')
    q.play_for(8)
    assert q.opened[-1] == SAGA and q.seeks == [] and q.elapsed() == 8  # from its start, not from the place


def test_the_first_chapter_picked_as_a_book_starts_is_where_it_plays(q2):
    """The book's place would take it from its first seconds to where it was left (resume_poll): not once the user has
    picked the chapter there."""
    files, tags = music_card()
    tags[NOVEL]['seconds'] = 3 * 3600
    q = q2(files, tags)
    Ffmpeg(q, CHAPTERS)
    q.update()
    q.disk.files[RESUME_FILE] = struct.pack('<2I', file_key(NOVEL.encode()), 3060).ljust(8 * O['RESUME_SLOTS'], b'\0')
    q.folder('/mnt/mmc/Audiobooks/Novel')
    q.pick_file('Novel.m4b')
    chapters(q)
    q.tap('Opening')
    q.play_for(8)
    assert q.seeks == [0] and q.elapsed() == 8


def test_a_book_stopped_within_a_second_of_a_chapter_pick_comes_back_to_the_chapter(q2):
    files, tags = music_card()
    tags[NOVEL]['seconds'] = 3 * 3600
    q = q2(files, tags)
    Ffmpeg(q, CHAPTERS)
    q.update()
    for start in (0, 1):  # the second time from the chapter the first came back to
        q.folder('/mnt/mmc/Audiobooks/Novel')
        q.pick_file('Novel.m4b')
        q.play_for(8)
        if not start:
            chapters(q)
            q.tap('The Sea')
            assert q.seeks == [3000]
            q.stop()  # before resume_poll's next look
            q.play_for(1)
            assert place(q, NOVEL) == 3000
    assert q.seeks == [3000, 3000] and q.elapsed() > 3000


def test_the_long_recording_playing_picked_again_goes_on_from_its_second(q2):
    """Its row in View Queue leaves it playing; its row in another list starts that list on it, then takes it back."""
    files, tags = music_card()
    dawn = ALPHA + '01 Dawn.flac'
    tags[dawn]['seconds'] = 45 * 60
    q = q2(files, tags)
    q.update()
    q.songs()
    q.pick('Dawn', SONGS)
    q.fw.fn('playback_set', C.c_int, C.c_int, C.c_int)(0, 1)  # the hold menu's Shuffle All Songs: View Queue is Up Next
    q.call('player_seek_time', 20 * 60)
    q.play_for(5)
    q.hold_playing(QA['QUEUE'])
    # Now Playing as it is: playback_np's context is laid out for the device's 32-bit pointers, so navigate can't read it
    q.fw.mock('navigator_switch_to_with_context', lambda name, *_: q.pages.append(C.string_at(name).decode()))
    q.tap('\u25b6 Dawn')
    q.play_for(3)
    assert q.opened == [dawn] and q.seeks == [20 * 60] and q.elapsed() == 20 * 60 + 8 and q.pages[-1] == 'playing_page'
    q.folder(ALPHA[:-1])
    q.pick_file('01 Dawn.flac')
    q.play_for(3)
    assert q.opened == [dawn, dawn] and q.seeks[1:] == [20 * 60 + 8] and q.elapsed() > 20 * 60 + 8
