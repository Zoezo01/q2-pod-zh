"""End to end, what a page in front keeps doing with no key pressed, under the UI loop's own pass (ringnav_sleep): the
lyrics follow their song and Smart Awake keeps them lit, Now Playing takes a song's cover once the player has it, Tidal
Downloads lists each copy as it is kept, Cover Flow follows the album that plays, the lock screen names the song
skipped to, and an AirPlay speaker's volume takes the earphones' place while it plays. Each page is its own tests'
model."""
import ctypes as C

import pytest

from conftest import Deques
from test_airplay import CAST_OFF, CAST_ON, Tap
from test_coverflow import Rec, Shelf, cf
from test_nav_library_pages import TIDAL_SONGS, call, song  # noqa: F401 (fixture)
from test_nav_library_pages import Card as Downloads
from test_nav_library_pages import Ui as Lists
from test_nav_painters import Ui as Painted
from test_nav_playing import CLASSIC, Lyrics, centre, now, st, theme, ui  # noqa: F401 (fixtures)


@pytest.fixture
def ui_pass(fw):
    loop = fw.fn('ringnav_sleep', C.c_int, C.c_void_p)
    return lambda: loop(None)


def test_smart_awake_keeps_the_lyrics_lit_and_following_until_the_song_is_paused(fw, ui, mcl, st, ui_pass):  # noqa: F811
    theme(fw, st, CLASSIC, KEEPLIT=1)
    lyrics, last = Lyrics(fw, ui, mcl, st, sec=30), [ui.now]
    fw.mock('reset_poweroptions_timer', lambda *_: last.append(ui.now))  # stock's screen timeout starts over

    def dark(seconds):
        """The page left alone: whether a Screen Off Time of 10 s ran out."""
        out = False
        for _ in range(seconds):
            for _ in range(20):
                ui.now += 50
                ui_pass()
                out |= ui.now - last[-1] >= 10_000
            lyrics.sec += lyrics.status == 2
        return out
    assert not dark(9) and lyrics.y() == centre(3)
    assert not dark(12) and lyrics.y() == centre(5)
    lyrics.status = 3
    assert dark(12) and lyrics.y() == centre(5)


def test_now_playing_takes_a_songs_cover_once_the_player_has_it(fw, ui, now, ui_pass):  # noqa: F811
    ui_pass()
    assert ui.prop(now.cover, b'image') != b'file:///tmp/coverpic.jpg'
    fw.var('fw_ctx_g_lastcover_url', C.c_char * 1024).value = now.paths[2].value
    fw.var('g_playcover_type', C.c_ubyte).value = 1
    ui_pass()
    assert ui.prop(now.cover, b'image') == b'file:///tmp/coverpic.jpg'


def test_an_open_tidal_downloads_page_lists_a_track_once_its_copy_is_kept(fw, song, ui_pass):  # noqa: F811
    pages, newest = Lists(fw), max(TIDAL_SONGS, key=TIDAL_SONGS.__getitem__).decode()
    card = Downloads(fw, pages, song, TIDAL_SONGS)
    del card.files[newest]
    call(fw, 'tidal_downloads')
    ui_pass()
    assert pages.captions(pages.top())[1:3] == ['Middle', 'Old One']
    card.files[newest] = b'new'
    fw.var('tidal_revision', C.c_uint).value += 1  # tidal.c's, at each copy it keeps
    ui_pass()
    assert pages.captions(pages.top())[1:4] == ['New One', 'Middle', 'Old One']


def test_cover_flow_follows_the_album_that_plays(fw, mcl, ui_pass):
    queue = Deques(fw)
    albums = [Rec(name, path=f'/m/{name}/1.flac') for name in 'ABCDEF']
    shelf = Shelf(fw, n=len(albums) + 1, index=0, scoped=0)
    cf(fw).albums = queue.new([r.p for r in albums])
    fw.var('fw_ctx_mcl_pdeqplaylist', C.c_void_p).value = queue.new([albums[0].p, albums[2].p])
    ui_pass()
    assert not shelf.goals
    mcl.pos = 1  # the first album ends
    ui_pass()
    assert shelf.goals == [-220]  # a glide two covers on


def test_the_lock_screen_names_the_song_skipped_to_under_it(fw, ui_pass):
    screen = Painted(fw)
    card = screen.add('view', screen.window('saverscreen_page'), name='view_playinfo')
    title, artist = (screen.add('hscroll_label', card, name=name) for name in ('scrlabel_title', 'scrlabel_artist'))
    fw.var('g_lockscreen_pageflag', C.c_ubyte).value = fw.var('g_backlight_status', C.c_ubyte).value = 1
    song, band = fw.var('fw_ctx_g_song_name', C.c_char * 512), fw.var('fw_ctx_g_song_artist', C.c_char * 256)
    for name, by in (b'First', b'One'), (b'Next', b'Two'):
        song.value, band.value = name, by
        ui_pass()
        assert (screen.text(title), screen.text(artist)) == (name.decode(), by.decode())


def test_a_speakers_volume_takes_the_earphones_place_while_it_plays(fw, ui_pass):
    tap = Tap(fw)
    ui_pass()
    earphones = tap.volume.value
    tap.app(state=CAST_ON, spk=30)
    tap.ms += 1000
    ui_pass()
    assert tap.volume.value == 30 != earphones
    tap.app(state=CAST_OFF)
    tap.ms += 1000
    ui_pass()
    assert tap.volume.value == earphones
