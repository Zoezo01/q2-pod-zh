"""Plain lyrics: a .lrc with no time stamps shows as untimed lines (patch/lyrics.c), LRC ID tags are no
lyric, and LRCLIB's plain lyrics are saved when no result has synced ones (patch/onlinematch.c)."""
import ctypes as C
import json
import re

import pytest

import faults
from test_lyrics import FAR, Loader, lrc, state, stock_words, taglib  # noqa: F401 (fixtures)
from test_onlinematch import (LJ_CARD, LJ_DONE, LRC_NONE, LRC_PLAIN, LRC_SAVED, LRCLIB, Card, Net, Track, Written,
                              album, keyinfo, lrclib, search)


@pytest.fixture(scope='module')
def library(library, tmp_path_factory):
    return faults.wrapped(library, tmp_path_factory.mktemp('faults'))


BOM = b'\xef\xbb\xbf'


class Lyric(Written):
    """Written, with fopen truncating the file as "w" does: its text is the last file's."""
    def __init__(self, fw):
        super().__init__(fw)
        fw.mock('fw_fopen', lambda p, *_: (self.paths.append(C.string_at(p)), setattr(self, 'text', b''), 1)[2])


def plain_reply(*results):
    return json.dumps(list(results)).encode()


def test_a_stamp_less_lrc_shows_its_lines_untimed_when_stock_read_none(fw, mcl, stock_words):
    loader = Loader(fw, mcl, b'First line\n\n  Second line  \n')
    assert loader.load() == 1
    assert loader.list == [(FAR, b'First line'), (FAR, b'Second line')]  # blank lines go, the spaces at the ends too
    assert not state(fw).next  # nothing timed to publish


def test_a_tags_timed_lyrics_beat_a_stamp_less_lrc(fw, mcl, stock_words, taglib):
    loader = Loader(fw, mcl, b'Words\n')
    loader.playing(b'/mnt/mmc/a.flac')
    taglib({'LYRICS': b'[00:01.00]tag\n'})
    assert loader.load() == 1 and loader.list == [(1, b'tag')]
    assert state(fw).next  # its times are published


@pytest.mark.parametrize('tags', [{'LYRICS': b'plain tag\n'}, {'UNSYNCEDLYRICS': b'plain tag\n'},
                                  {'LYRICS': b'[ar:Me]\n'}, {}])
def test_a_stamp_less_lrc_beats_a_tags_plain_lyrics(fw, mcl, stock_words, taglib, tags):
    loader = Loader(fw, mcl, b'Words\n')
    loader.playing(b'/mnt/mmc/a.flac')
    taglib(tags)
    assert loader.load() == 1 and loader.list == [(FAR, b'Words')]
    assert not state(fw).next


@pytest.mark.parametrize('lrc_, tag', [(b'Words\n', b'[00:01.00]tag\n'), (b'Words\n', b'plain tag\n'),
                                       (b'Words\n', b'[ar:Me]\n'), (b'[00:01.00]a\n', b'plain tag\n')])
def test_the_lyrics_a_load_does_not_show_are_freed(fw, mcl, stock_words, taglib, lrc_, tag):
    loader = Loader(fw, mcl, lrc_)
    loader.playing(b'/mnt/mmc/a.flac')
    taglib({'LYRICS': tag})
    loader.load()
    held = faults.held(fw)
    loader.load()
    assert faults.held(fw) == held


@pytest.mark.parametrize('raw', [b'[ar:Me]\n[ti:Song]\n', b'  \n\n', b''])
def test_an_lrc_with_nothing_to_show_gives_way_to_the_tags(fw, mcl, stock_words, taglib, raw):
    loader = Loader(fw, mcl, raw)
    loader.playing(b'/mnt/mmc/a.flac')
    taglib({'UNSYNCEDLYRICS': b'[ar:Me]\nplain tag\n'})
    assert loader.load() == 1 and loader.list == [(FAR, b'plain tag')]


def test_a_stamped_lrc_that_stock_read_none_of_still_gives_way_to_the_tags(fw, mcl, stock_words, taglib):
    loader = Loader(fw, mcl, b'[00:01.00]a\n')
    loader.playing(b'/mnt/mmc/a.flac')
    taglib({'LYRICS': b'[00:02.00]tag\n'})
    assert loader.load() == 1 and loader.list == [(2, b'tag')]


def test_a_stamp_less_lrc_keeps_its_brackets(fw, mcl, stock_words):
    loader = Loader(fw, mcl, b'[Chorus]\nSung [2x] here\n')
    assert loader.load() == 1 and loader.list == [(FAR, b'[Chorus]'), (FAR, b'Sung [2x] here')]


def test_lrc_id_tags_are_no_lines_unsynced(fw):
    assert lrc(fw, b'[AR:Me]\n[offset:+5]\n[re:x]\n[Verse: loud]\n[Chorus]\n[ti:Song]\n') == [
        (FAR, b'[Verse: loud]', []), (FAR, b'[Chorus]', [])]
    assert lrc(fw, b'[ar:Me] more\n') == [(FAR, b'[ar:Me] more', [])]


def test_plain_lyrics_save_when_no_result_has_synced_ones(fw):
    Net(fw, {LRCLIB: plain_reply({'syncedLyrics': None, 'plainLyrics': 'Plain one\n\nPlain two\n'})})
    file = Written(fw)
    assert search(fw) == LRC_PLAIN
    assert file.paths == [b'/a/1.lrc.part'] and file.text == BOM + b'Plain one\n\nPlain two\n'


def test_a_later_synced_result_beats_an_earlier_plain_one(fw):
    Net(fw, {LRCLIB: plain_reply({'plainLyrics': 'Plain'}, {'syncedLyrics': '[00:01.00] Sung\n'})})
    file = Written(fw)
    assert search(fw) == LRC_SAVED and file.text == BOM + b'[00:01.00] Sung\n'


def test_a_plain_opening_line_with_a_colon_is_saved_whole(fw):
    Net(fw, {LRCLIB: plain_reply({'plainLyrics': 'You : me\nHello\n'})})
    file = Written(fw)
    assert search(fw) == LRC_PLAIN and file.text == BOM + b'You : me\nHello\n'


def test_a_saved_plain_line_has_no_bracket_stock_takes_for_a_stamp(fw):
    Net(fw, {LRCLIB: plain_reply({'plainLyrics': 'Chorus [2x] and [Chorus]\n[00:01] x'})})
    file = Written(fw)
    assert search(fw) == LRC_PLAIN
    assert file.text == BOM + b'Chorus (2x) and [Chorus]\n(00:01) x'
    assert not re.search(rb'\[\d', file.text)  # stock's .lrc reader reads a saved file first


def test_instrumental_and_empty_results_find_nothing(fw):
    Net(fw, {LRCLIB: plain_reply({'instrumental': True, 'syncedLyrics': None, 'plainLyrics': None},
                                 {'plainLyrics': ''}, {'plainLyrics': ' \r\n\t\n'})})
    file = Written(fw)
    assert search(fw) == LRC_NONE and file.paths == []


@pytest.mark.parametrize('blank', ['\u00a0\n', '\ufeff\u3000\r\n\u200b', '\v\f'])
def test_plain_lyrics_the_loader_would_trim_to_nothing_are_passed_over(fw, blank):
    Net(fw, {LRCLIB: plain_reply({'plainLyrics': blank}, {'plainLyrics': '\u00a0Words\n'})})
    file = Written(fw)
    assert search(fw) == LRC_PLAIN and file.text == BOM + '\u00a0Words\n'.encode()
    Net(fw, {LRCLIB: plain_reply({'plainLyrics': blank})})
    assert search(fw) == LRC_NONE


@pytest.mark.parametrize('tags', ['[ar:Me]\n[ti:Song]\n', '\ufeff[AR:Me] \r\n\u00a0[ti:Song]\u3000', '[by:x]', '<00:01.00>[ti:Song]'])
def test_plain_lyrics_of_only_id_tags_are_passed_over(fw, tags):
    Net(fw, {LRCLIB: plain_reply({'plainLyrics': tags}, {'plainLyrics': 'Words\n'})})
    file = Written(fw)
    assert search(fw) == LRC_PLAIN and file.text == BOM + b'Words\n'
    Net(fw, {LRCLIB: plain_reply({'plainLyrics': tags})})
    assert search(fw) == LRC_NONE


@pytest.mark.parametrize('words', ['[ar:Me]\n\nWords', '[ar:Me] more', '[Verse: loud]', '[ar:Me', '[ti:Song]\r\rWords\r'])
def test_plain_lyrics_with_a_line_to_show_are_saved_whole(fw, words):
    Net(fw, {LRCLIB: plain_reply({'plainLyrics': words}, {'plainLyrics': 'Other\n'})})
    file = Written(fw)
    assert search(fw) == LRC_PLAIN and file.text == BOM + words.encode()


def test_a_stamp_alone_in_plain_lyrics_hides_no_other_line(fw):
    Net(fw, {LRCLIB: plain_reply({'plainLyrics': '[00:01.00]\nWords\n'})})
    file = Written(fw)
    assert search(fw) == LRC_PLAIN and file.text == BOM + b'(00:01.00)\nWords\n'


def test_plain_is_not_taken_when_it_is_not_allowed(fw):
    Net(fw, {LRCLIB: plain_reply({'plainLyrics': 'Plain'})})
    file = Written(fw)
    assert search(fw, plain=0) == LRC_NONE and file.paths == []


def test_synced_lyrics_under_the_folded_names_beat_plain_ones_under_the_others(fw):
    def answer(url):
        if 'Hataalii' in url:
            return plain_reply({'syncedLyrics': '[00:01.00] Sung\n'})
        return plain_reply({'plainLyrics': 'Plain\n'})
    net = Net(fw, {LRCLIB: (answer,)})
    file = Lyric(fw)
    assert lrclib(fw, 'Hataałii'.encode(), 'Ł'.encode()) == LRC_SAVED
    assert len(net.urls) == 2 and file.text == BOM + b'[00:01.00] Sung\n'


def test_plain_lyrics_stay_when_the_folded_names_find_none(fw):
    def answer(url):
        return plain_reply({'plainLyrics': 'Plain\n'}) if 'Hataa%' in url else b'[]'
    net = Net(fw, {LRCLIB: (answer,)})
    file = Lyric(fw)
    assert lrclib(fw, 'Hataałii'.encode(), 'Ł'.encode()) == LRC_PLAIN
    assert len(net.urls) == 2 and file.paths == [b'/a/1.lrc.part'] and file.text == BOM + b'Plain\n'


def test_plain_lyrics_stay_when_the_folded_names_cannot_be_reached(fw):
    def answer(url):
        return plain_reply({'plainLyrics': 'Plain\n'}) if 'Hataa%' in url else None
    Net(fw, {LRCLIB: (answer,)})
    file = Lyric(fw)
    assert lrclib(fw, 'Hataałii'.encode(), 'Ł'.encode()) == LRC_PLAIN and file.text == BOM + b'Plain\n'


def test_the_plain_lyrics_of_neither_name_are_taken_when_not_allowed(fw):
    net = Net(fw, {LRCLIB: plain_reply({'plainLyrics': 'Plain\n'})})
    file = Written(fw)
    assert lrclib(fw, 'Hataałii'.encode(), 'Ł'.encode(), plain=0) == LRC_NONE
    assert len(net.urls) == 2 and file.paths == []


def test_download_cover_and_lyrics_takes_no_plain_lyrics(fw):
    """Its page shows timed lines alone, and its Done with none takes the saved copy away."""
    Net(fw, {LRCLIB: plain_reply({'plainLyrics': 'Plain\n'})})
    file = Written(fw)
    fw.mock('online_getkeyword_info', keyinfo(b'T', b'', b'A'))
    assert fw.fn('ringnav_lyric_search', C.c_int, C.c_char_p, C.c_char_p)(b'kw', b'/tmp/out') == 1
    assert file.paths == []


def test_the_album_job_takes_plain_lyrics(fw):
    Net(fw, {LRCLIB: plain_reply({'plainLyrics': 'Plain\n'})})
    file, track = Written(fw), Track(title=b'T', artist=b'A')
    fetch = fw.fn('onlinematch__al_fetch', C.c_int, C.c_void_p, C.c_char_p, C.c_void_p)
    assert fetch(C.addressof(track), b'/a/1.lrc.part', None) == LRC_PLAIN and file.text == BOM + b'Plain\n'


SHADOW = b'/mnt/mmc/.downpic/1.lrc'


@pytest.mark.parametrize('answer, log, saved, had', [
    (LRC_PLAIN, [('unlink', b'/a/1.lrc.part')], 0, 1),
    (LRC_SAVED, [('rename', b'/a/1.lrc.part', b'/a/1.lrc'), ('unlink', SHADOW)], 1, 0)])
def test_a_songs_saved_copy_goes_for_timed_lyrics_alone(fw, answer, log, saved, had):
    """The copy Download Cover & Lyrics once saved may be timed: plain lyrics leave it, and the song has lyrics."""
    card = Card(fw, b'/a/1.flac', SHADOW)
    state_, job, _ = album(fw, card, [b'/a/1.flac'], [answer], shadow=SHADOW)
    assert state_ == LJ_DONE and (job.saved, job.had, job.none) == (saved, had, 0) and card.log == log


def test_a_plain_track_is_saved_and_counted_as_saved(fw):  # its .downpic name, as every track has, and no such copy
    card = Card(fw, b'/a/1.flac')
    state_, job, asked = album(fw, card, [b'/a/1.flac'], [LRC_PLAIN], shadow=SHADOW)
    assert state_ == LJ_DONE and job.saved == 1 and len(asked) == 1
    assert card.log == [('rename', b'/a/1.lrc.part', b'/a/1.lrc'), ('unlink', SHADOW)]


def test_a_plain_track_whose_rename_fails_ends_the_job_as_a_card_error(fw):
    card = Card(fw, b'/a/1.flac', b'/a/2.flac')
    fw.mock('fw_rename', lambda *_: -1)
    state_, job, asked = album(fw, card, [b'/a/1.flac', b'/a/2.flac'], [LRC_PLAIN])
    assert state_ == LJ_CARD and job.saved == 0 and len(asked) == 1
    assert b'/a/1.lrc.part' not in card.files
