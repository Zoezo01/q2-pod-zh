#!/usr/bin/env python3
"""Run patch/coverflow.c's art cache on the host: the library query, the modal art build on a real
pthread, the stock art calls and their locks. Built 32-bit (-m32, like test/peq.py's player) so the
stSongInfo pointer offsets hold. The stock calls are stubbed; UI widgets are plain records."""
import ast
import json
import pathlib
import re
import sqlite3
import subprocess
import tempfile
import sys; sys.path.insert(0, sys.path[0] + '/../tools')  # tools/ first
from build import FUNCTIONS, ROOT
from peq import LIBC

PROTOTYPES = {**FUNCTIONS, **LIBC}  # the stock calls the host shims stand in for
HERE = pathlib.Path(__file__).resolve().parent  # the C programs below are test/host_c/*.inc
# The tick cases' shelf: side covers at coverflow.c's first sine table's 60 degrees (CF_ANGLE)
SHELF_60 = {'cf.x1': 112, 'cf.xs': 48, 'cf.z1': 90, 'cf.zs': 20, 'cf.eye': 300, 'cf.tilt': 60, 'cf.horizon': 50, 'cf.swing': 0}
# The thumb cases' shelf and follower: the door's swing, the eye drawn back mid-turn, no arch
SHELF_180 = {'cf.eye': 94, 'cf.tilt': 89, 'cf.x1': 116, 'cf.xs': 34, 'cf.z1': 77, 'cf.zs': 1, 'cf.horizon': 63, 'cf.swing': 1,
             'cf.lift': 20, 'cf.eye_turn': 150, 'cf.art_persp': 13, 'cf.arch_span': 0, 'cf.land_ms': 0}

# coverflow.c, the files split from it, coverflow_thumb.c, coverflow_letters.c, coverflow_loader.c, coverflow_land.c and playlist_art.c as one unit, so the shim's
# stubs are defined once
CF_SOURCES = '#include "coverflow.c"\n#include "coverflow_home.c"\n#include "coverflow_art.c"\n#include "coverflow_albums.c"\n#include "coverflow_render.c"\n#include "coverflow_thumb.c"\n#include "coverflow_letters.c"\n#include "coverflow_loader.c"\n#include "coverflow_land.c"\n#include "playlist_art.c"\n#include "coverflow_position.c"\n#include "persistence.c"\n'
SHIM_H = r"""
/* The shim's stock objects are records of its own behind void *: patch/stock_types.h's names are void here,
 * so every stub keeps the signature it was written with. tools/tidy.sh and the Q2's build hold the types. */
#define Q2_STOCK_TYPES_H
typedef void widget_t, event_t, canvas_t, vgcanvas_t, widget_animator_t, widget_factory_t, image_manager_t,
    input_method_t;
extern char system_bar[];
#include <dirent.h>
#include <errno.h>
#include <pthread.h>
#include <sys/stat.h>
#include <sys/wait.h>
typedef int (*handler)(void *, void *);
extern pthread_mutex_t shim_parse, shim_play;
extern void *shim_dir;
#define parse_cover_mutex ((const unsigned char *)&shim_parse)
#define g_playcover_mutex ((const unsigned char *)&shim_play)
#define tools_pdeq_directory ((const unsigned char *)&shim_dir)
static unsigned char shim_artist_type[4] __attribute__((unused)); /* Artists: Artist */
#define artist_type shim_artist_type
#define pthread_mutex_lock shim_lock
#define pthread_mutex_unlock shim_unlock
int shim_join(pthread_t, void **);
#define pthread_join shim_join
#define statfs shim_statfs
#define __fxstat shim_fxstat
#define __xstat shim_xstat /* o32's stat: st_size word 12, st_mtime word 16 */
#define tk_snprintf snprintf
void toolsTimeItoa(char *, int);
extern void *shim_queue;
extern unsigned char shim_covertype;
extern char shim_lastcover[1024], shim_id3[2716];
#define mcl_pdeqplaylist ((const unsigned char *)&shim_queue)
#define g_lastcover_url ((const unsigned char *)shim_lastcover)
#define g_play_id3_info ((const unsigned char *)shim_id3)
#define g_playcover_type shim_covertype
extern unsigned char shim_memory[0x800];
#define g_memory_info shim_memory
#define g_backlight_status 0 /* dark: Home's cover never pans here */
#define g_lockscreen_pageflag 0
extern unsigned char shim_guide;
#define g_guideflag shim_guide
int shim_lock(void *), shim_unlock(void *), shim_statfs(const char *, void *);
int shim_xstat(int, const char *, void *), shim_fxstat(int, int, void *);
int tk_str_start_with(const char *, const char *);
const unsigned *widget_get_text(void *);
int canvas_set_font(void *, const char *, unsigned);
float canvas_measure_text(void *, const unsigned *, unsigned);
""" + ''.join(f'{r} {n}({a});\n' for n in """
canvas_fill_rect getAllAlbum getMusicByAlbum toolsQueryDbTable toolsUpdateDbTable toolsGetUserStop album_row toolsThumbSpecCover toolsGetAlbumCover toolsGetExternCover _create_deque deque_init_copy deque_clear
deque_init _deque_push_back deque_pop_back
deque_assign deque_destroy deque_size deque_at window_create widget_factory
widget_factory_create_widget image_create hscroll_label_create set_hscroll_label_attribute
slide_menu_set_value slide_menu_item_width list_view_create scroll_view_create scroll_view_set_offset list_item_create image_set_draw_type
image_base_set_image widget_load_image widget_unload_image widget_set_name widget_use_style
widget_set_text_utf8 widget_restack widget_animator_prop_create widget_animator_prop_set_params widget_animator_start widget_set_visible widget_get_prop_int widget_set_prop_int
widget_get_prop_str widget_on widget_destroy_children widget_invalidate_force
widget_count_children widget_get_child widget_lookup widget_lookup_by_type widget_move_resize widget_resize widget_get_canvas widget_get_visible
canvas_get_clip_rect canvas_set_clip_rect widget_set_sensitive widget_get_type tk_strcmp widget_animator_destroy
timer_add timer_remove navigator_back_to_home navigator_back navigator_window_is_exist window_manager_close_window_force navigator_to_with_context bitmap_create_ex bitmap_destroy bitmap_unlock_buffer
bitmap_lock_buffer_for_read bitmap_lock_buffer_for_write bitmap_get_line_length
canvas_draw_image slide_menu_set_spacer window_manager window_manager_get_top_window window_manager_is_animating time_now_ms sleep_ms
widget_to_local widget_animator_pause window_manager_get_pointer_pressed image_manager image_manager_unload_bitmap_by_name image_manager_unload_all
on_home_music_onclick on_home_stream_onclick widget_layout widget_destroy widget_paint canvas_translate widget_set_prop_str
canvas_offline_create canvas_offline_begin_draw canvas_offline_end_draw canvas_offline_destroy
sqlite3_open sqlite3_exec sqlite3_close reset_poweroptions_timer getMusicByPlayList getAllPlayList exportPlayList db_song_row_callback
""".split() for r, a in [PROTOTYPES[n]]) + r"""
int stock_canvas_set_fill_color(void *, unsigned);
void *shim_calloc(size_t, size_t);
#define calloc shim_calloc
void shim_free(void *);
#define free shim_free
#include <stdio.h>
extern void shim_read(size_t) __attribute__((weak)); /* the tests' clock: half copies take half_ms */
static inline size_t shim_fread(void *p, size_t s, size_t n, FILE *f) {
    if (shim_read) shim_read(s * n);
    return (fread)(p, s, n, f);
}
#define fread(p, s, n, f) shim_fread(p, s, n, f)
#include <semaphore.h>
#include <string.h>
/* The tests' loader: run on a thread of its own, or step by step at each wake-up (shim_wake), and
   a half copy's install takes half_ms on the fake clock (shim_install). */
extern int shim_thread(pthread_t *, void *(*)(void *), void *) __attribute__((weak));
extern int shim_wake(sem_t *) __attribute__((weak));
extern void shim_install(void) __attribute__((weak));
static inline int shim_create(pthread_t *t, const pthread_attr_t *a, void *(*f)(void *), void *x) {
    return shim_thread ? shim_thread(t, f, x) : (pthread_create)(t, a, f, x);
}
static inline int shim_post(sem_t *s) { return shim_wake ? shim_wake(s) : (sem_post)(s); }
/* ponytail: any 25.6 KB memcpy counts as a half copy's install; none other in coverflow.c yet */
__attribute__((weak, noinline)) void *shim_memcpy(void *d, const void *s, size_t n) {
    if (shim_install && n == 80 * 80 * 4) shim_install();
    return (memcpy)(d, s, n);
}
#define pthread_create(t, a, f, x) shim_create(t, a, f, x)
#define sem_post(s) shim_post(s)
#define memcpy(d, s, n) shim_memcpy(d, s, n)
"""

# TEST is the C of test/host_c/coverflow_*.inc, one file per part, cut between top-level C items, in this order.
PARTS = ('shims', 'depth', 'sort', 'thumb', 'pages', 'letters', 'half', 'playlist_art', 'playlists', 'resume', 'main')
TEST = ''.join((HERE/'host_c'/f'coverflow_{p}.inc').read_text() for p in PARTS)


# Stands in for stock ffmpeg: "ffmpeg" in its output (the last argument) for a .webp source or a
# track under Ffok/, else a failure; a playlist's 2x2 (-filter_complex) writes "tile" and leaves its
# arguments, a line each, in ffmpeg.args, but playlist 66's fails, an exit of its own.
FFMPEG_STUB = r"""#!/bin/sh
for a; do [ "$prev" = -i ] && { src=$a; [ -e "$a" ] || gone=1; }; prev=$a; done
printf '%s\n' "$src" >> "$0.runs"
case " $* " in *" -filter_complex "*) printf '%s\n' "$@" > "$0.args"; case $a in */pl_66_*) exit 1;; esac; [ -z "$gone" ] || exit 1; printf tile > "$a"; exit 0;; esac
case $src in *.webp|*/Ffok/*) printf ffmpeg > "$a";; */Fkill/*|*/Big.png) kill -9 $$;;
  */_explaylist_data/*) grep -q '^picture$' "$src" && printf '%s' "${src##*/}" > "$a" || exit 1;; *) exit 1;; esac
"""


def main():
    import argparse, os
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--captures', type=pathlib.Path,
                    help='write the renderer\'s frames (rest, quarter, half, three-quarter turns, one album) as PNGs here')
    a = ap.parse_args()
    # shim_themes stands in for the generated themes[]: each theme's .home_* fields must match the
    # offsets.inc expressions tools/theme.py ROLE_MACROS gives it (0, unset in the shim, left out).
    from theme import ROLE_MACROS, builtins, stops_c, half, accent_default, validate, ThemeError
    def home_fields(text):
        return [re.findall(r'\.(home_(?!pane)\w+) = (\{[^}]*\}|[^,{}\n]+)', t.split('.n_opts')[0]) for t in text]
    nav = [[(k, v) for k, v in (('home_top', m['home_top']), ('home_full_row', m['home_full_row']),
                                ('home_text_x', m['home_text_x']),
                                ('home_label_end', f'{{ {m["home_label_end[0]"]}, {m["home_label_end[1]"]} }}')) if v != '0']
           for m in (ROLE_MACROS['minimal'], ROLE_MACROS['modern'])]
    shim = re.search(r'shim_themes\[3\] = \{(.*?)\} \};', TEST, re.S)[1].split('},\n')
    norm = lambda fs: [[(k, ' '.join(v.split())) for k, v in f] for f in fs]
    assert norm(home_fields(shim[::2])) == norm(nav), 'shim_themes drifted from tools/theme.py ROLE_MACROS'
    page = [tuple(map(int, re.search(r'\.page_row = (\d+), \.page_detail = (\d+), \.page_title_h = (\d+), \.page_x = (\d+), \.page_cap_y = (-?\d+), \.page_cap_h = (\d+), \.page_det_y = (\d+), \.page_det_h = (\d+)', t).groups())) for t in shim]
    assert page == [tuple(t[f] for f in ('page_row', 'page_detail', 'page_title_h', 'page_x', 'page_cap_y', 'page_cap_h', 'page_det_y', 'page_det_h')) for t in builtins()[:len(page)]], 'shim_themes page rows drifted from the theme files'
    # Classic's are its theme.xml's, resolved; home_top 0 is unset in the shim.
    classic_light, tight = builtins()[1], re.sub(r'\s', '', shim[1])
    assert classic_light['home_top'] == 0 and f"home_label_end={{{classic_light['home_label_end[0]']},{classic_light['home_label_end[1]']}}}" in tight
    d = classic_light['schemes'][max(accent_default(classic_light), 0)]  # the halves as emit() writes them
    panes = [half(classic_light, light, d['paper'], d['ink'])['home_pane'] for light in (False, True)]
    assert 'shim_pane[2]={' + ','.join(stops_c(p).replace(' ', '') for p in panes) + '}' in re.sub(r'\s', '', TEST), 'shim_themes drifted from Classic'
    assert '.home_pane=shim_pane,' in tight, 'shim_themes drifted from Classic'
    assert 'pane_shadow_a={' + ','.join(map(str, classic_light['pane_shadow_a'])) in tight, 'shim_themes drifted from Classic'
    for field in ('home_text_x', 'home_full_row', 'pane_shadow', 'pane_shadow_w', 'pane_light_a', 'pane_note_x', 'pane_note_y', 'pane_count_y', 'pane_count_w', 'pane_count_px'):
        assert int(re.search(rf'\.{field}=(\w+)', tight)[1], 0) == classic_light[field], f'shim_themes drifted from Classic: {field}'
    # Each theme's .cf, as designated initialisers, so neither a CF_ROLES change nor a field reorder drifts.
    cf_style = [f'-DCF_STYLE{i}={{ ' + ', '.join(f'.{f[3:]} = {v}' for f, v in m.items() if f.startswith('cf.')) + ' }'
                for i, m in enumerate(({**ROLE_MACROS['minimal'], **SHELF_60, 'cf.art_persp': builtins()[0]['cf.art_persp']},))]
    cf_style += [f'-DCF_{f[3:].upper()}={v}' for f, v in SHELF_60.items() if f not in ('cf.tilt', 'cf.swing')]  # CF_X1 ...: the fixture's own
    # The wheel's numbers are retuned on the device: these cases pin the model, with its own fixed ones.
    # (letters off: thumb_shipped has them on the shipped numbers)
    fixture = {**classic_light, **SHELF_180, 'cf.ticks_album': 13, 'cf.fast_at': 25, 'cf.fast_full': 120, 'cf.jump_ticks': 0}
    cf_style.append('-DCF_STYLE1={ ' + ', '.join(f'.{f[3:]} = {v}' for f, v in fixture.items() if f.startswith('cf.')) + ' }')
    cf_style.append('-DCF_SHIPPED={ ' + ', '.join(f'.{f[3:]} = {v}' for f, v in classic_light.items() if f.startswith('cf.')) + ' }')
    cf_style.append('-DCF_SHIPPED0={ ' + ', '.join(f'.{f[3:]} = {v}' for f, v in builtins()[0].items() if f.startswith('cf.')) + ' }')
    cf_style.append('-DCF_SHIPPED2={ ' + ', '.join(f'.{f[3:]} = {v}' for f, v in builtins()[2].items() if f.startswith('cf.')) + ' }')
    cf_style.append('-DPINNED_FRAMES=0x3c0f81b4u')
    # The built-in numbers the checks use, as these files have them
    cf_style += [f'-D{k}={v}' for k, v in re.findall(r'^#define (CF_FOLD_MS|CF_ENTER_SPEED|FOLD_FROM|FOLD_TO|ENTER_RUN|LD_SLOTS|FX_ENTER_MS|FX_LETTERS_MS|FX_SLACK_MS|FX_LATE_MS|HALF_GAP_MS) (\d+)',
                                                 ''.join((ROOT/'patch'/f).read_text() for f in ('coverflow.h', 'coverflow_render.c', 'coverflow_letters.c', 'coverflow_loader.c')), re.M)]
    def accepts(t):
        try:
            validate(t, 't.xml')
        except ThemeError:
            return False
        return True
    # edge_drawn's held row at the smallest row_out tools/theme.py takes, each built-in theme's
    cf_style.append('-DCF_ROW_OUT_MIN={ ' + ', '.join(str(next(r for r in range(101) if accepts({**t, 'cf.row_out': r}))) for t in builtins()[:3]) + ' }')  # Classic Modern's shelf is Classic's
    source = ((ROOT/'patch/offsets.inc').read_text() + (ROOT/'patch/coverflow_albums.c').read_text()).replace('\\\n', '')
    def macro(name):
        if name == 'LIBRARY_SCOPE_TOKEN':
            return '1'
        line = re.search(r'^#define ' + name + r' (.*)$', source, re.M)[1]
        return ''.join(ast.literal_eval(x) if x.startswith('"') else macro(x)
                       for x in re.findall(r'"(?:[^"\\]|\\.)*"|[A-Z_]+', line))
    # Marker expansion is executed against real SQLite by test/library_scope.py and the MIPS
    # wrapper tests. These base predicates also apply when no directories have markers.
    music_where = macro('MUSIC_WHERE')
    sql, covers = macro('MUSIC_ALBUM_SQL'), macro('COVER_SQL')
    with sqlite3.connect(':memory:') as db:
        db.execute('create table songtable(id,album,songer,fileurl,albumsonger,track,cd_num)')
        paths = ['/mnt/mmc/Audiobooks/Book/01.mp3', '/mnt/mmc/aUdIoBoOkS/02.flac',
                 '/mnt/mmc/Music/book.M4B', '/mnt/mmc/Music/song.flac',
                 '/mnt/mmc/Audiobooks Extra/song.mp3', '/mnt/mmc/Music/book.m4b.mp3',
                 '/mnt/mmc/Podcasts/Show/episode.mp3', '/mnt/mmc/pOdCaStS/untagged.mp3',
                 '/mnt/mmc/Podcasts Extra/song.mp3', '/mnt/mmc/Music/Podcasts/song.mp3']
        db.executemany('insert into songtable values (?,"Shared","Artist",?,"Artist",1,1)', enumerate(paths))
        assert {r[0] for r in db.execute('select id from songtable where '+music_where)} == {3,4,5,8,9}
        rows = db.execute(sql).fetchall()
        assert len(rows) == 1 and rows[0][3] in paths[3:]
        assert db.execute(covers).fetchone()[:5] == rows[0]
        db.execute('delete from songtable where id >= 3')
        assert not db.execute(sql).fetchall()
        assert db.execute(covers).fetchone()[3] is None  # the group's place, no music
        db.execute("insert into songtable(id,album,songer,fileurl,albumsonger) values (10,NULL,'Artist','/mnt/mmc/Music/untagged.mp3',NULL)")
        assert db.execute(sql).fetchone()[:2] == (-1, 'Unknown Album')
        db.execute("update songtable set fileurl='/mnt/mmc/Audiobooks/untagged.mp3' where id=10")
        assert not db.execute(sql).fetchall()
        db.execute("update songtable set fileurl='/mnt/mmc/PODCASTS/untagged.mp3' where id=10")
        assert not db.execute(sql).fetchall()
        for path in ('/mnt/mmc/Discovery/weekly/01.flac', '/mnt/mmc/dIsCoVeRy/01.flac'):
            db.execute('update songtable set fileurl=? where id=10', (path,))
            assert db.execute(sql).fetchone()[:2] == (-1, 'Unknown Album')
        for path in ('/mnt/mmc/Discovery Extra/01.flac', '/mnt/mmc/Music/Discovery/01.flac'):
            db.execute('update songtable set fileurl=? where id=10', (path,))
            assert db.execute(sql).fetchone()[:2] == (-1, 'Unknown Album')
        # An album's art track (ALBUM_TRACK): its lowest disc, then track, then path, whatever order its
        # rows went in (the order the files were copied); no track number counts as 0.
        db.execute('delete from songtable')
        album = '/mnt/mmc/Music/Album/'
        for i, (name, track, disc) in enumerate((('d2t1.flac', 1, 2), ('d1t3.flac', 3, 1), ('z.flac', 2, 1), ('a.flac', 2, 1))):
            db.execute('insert into songtable(id,album,songer,fileurl,albumsonger,track,cd_num) values (?,"Album","Artist",?,"Artist",?,?)', (20 + i, album + name, track, disc))
        def art():
            path = db.execute(sql).fetchone()[3]
            assert db.execute(covers).fetchone()[3] == path
            return path
        assert art() == album + 'a.flac'
        db.execute("update songtable set track=1 where id=22")
        assert art() == album + 'z.flac'
        db.execute("update songtable set track=NULL where id=21")
        assert art() == album + 'd1t3.flac'
        # A number outside 0-9999 (a date as the track, or -1) takes its bound: the path stays whole.
        db.execute("update songtable set track=-1 where id=21")
        assert art() == album + 'd1t3.flac'
        db.execute("update songtable set track=20231015 where id=21")
        assert art() == album + 'z.flac'
        db.execute("update songtable set cd_num=-1 where id=20")
        assert art() == album + 'd2t1.flac'

    with tempfile.TemporaryDirectory(prefix='q2-coverflow-check-') as directory:
        tmp = pathlib.Path(directory)
        (tmp/'shim.h').write_text(SHIM_H)
        (tmp/'coverflow_all.c').write_text(CF_SOURCES)
        (tmp/'test.c').write_text(TEST)
        (tmp/'ffmpeg').write_text(FFMPEG_STUB)
        (tmp/'ffmpeg').chmod(0o755)
        def cc(src):  # each source on its own, so they compile at once
            return subprocess.Popen(['cc', '-m32', '-pthread', '-DPEQ_HOST', f'-DPEQ_ROOT="{tmp}/coverflow_test-root"',
                        f'-DART_FFMPEG="{tmp}/ffmpeg"', '-D_GNU_SOURCE', '-O1', '-Wall', '-Wextra', '-Werror', '-Wno-unused-result', '-Wno-unused-parameter', '-Wno-unused-function',
                        *cf_style, '-I', str(ROOT/'patch'), '-include', str(tmp/'shim.h'), '-c', str(tmp/src), '-o', str(tmp/f'coverflow_test-{src}.o')])
        objects = [cc(src) for src in ('coverflow_all.c', 'test.c')]
        assert all(o.wait() == 0 for o in objects), 'the host tests did not build'
        subprocess.run(['cc', '-m32', '-pthread', str(tmp/'coverflow_test-coverflow_all.c.o'), str(tmp/'coverflow_test-test.c.o'), '-lm', '-Wl,--wrap=fopen', '-o', str(tmp/'coverflow_test')], check=True)
        binary = tmp/'coverflow_test'
        env = dict(os.environ)
        spins = json.loads((ROOT/'test/fixtures/coverflow_spins.json').read_text())  # real_spins' input
        (tmp/'spins').write_text(spins['library'] + '\n' + ''.join(
            f"{k} {r['start']} {r['lands']} {len(r['passes'])}\n" + ''.join(f'{m} {t} {h}\n' for m, t, h in r['passes'])
            for k, r in spins['runs'].items()))
        env['CF_SPINS'] = str(tmp/'spins')
        if a.captures:  # capture the reflection intensity
            (tmp/'frames').mkdir()
            env['CF_CAPTURES'] = str(tmp/'frames')
        subprocess.run([str(binary)], check=True, env=env)
        if a.captures:
            a.captures.mkdir(parents=True, exist_ok=True)
            from ipod import inc, imagemagick
            size = f"{inc('CF_VIEW_W')}x{inc('CF_VIEW_H')}"
            for raw in sorted((tmp/'frames').glob('*.rgba')):  # RGBA8888 rows, the frame's byte order
                (a.captures/(raw.stem + '.png')).write_bytes(imagemagick(
                    '-size', size, '-depth', '8', 'rgba:-', '-alpha', 'off', 'png:-', data=raw.read_bytes()))
    print('Coverflow: art order, ffmpeg fallback, locks, markers, resume, cancel, Refresh, album list reuse, low space and empty library passed;'
          ' depth renderer (exact centre, clipping, symmetry, reflection, continuity),'
          ' its texture window, centre click, small libraries and flat fallback passed;'
          ' Sort by artist, year, recently added, most played and random, kept across opens, passed; an artist\'s albums alone passed;'
          ' Home art sources, fit, clip, cache and Split/Full layout in every theme, and Classic\'s pane, passed; Classic\'s slanted art and its one frame\'s key passed;'
          ' playlist art (own picture, 2x2, bad picture, songs changed mid-build, card full or gone) passed; playlists as covers (captions, art filling in, no letters, Centre, the Classic turn-over, Return) passed;'
          ' Classic\'s flip into an album\'s panel and back, the scoped pages\' cards, Go to Album, the Cancel row, a card that fills mid-build and the Unknown Album card\'s resume after a restart passed.')


if __name__ == '__main__':
    main()
