"""End to end, an upgrade over a listening session's data (docs/internals.md, Audio writes and the queue checkpoint;
Ratings; Resume): the files releases 1.9.0 (afaeac7e), 1.9.9 (c851e2bd), 2.0.0 (e6045117) and 2.0.4 (bd67ebcf) each
left in /mnt/data, written by that release's own firmware on its own test_e2e_library model and read here by this one.
The session, on music_card's card with Memory Playback at Location: ten minutes of the podcast; Alpha's First from
Dawn into Noon, Noon given three hearts; the album made a favourite from its hold menu; Shuffle Songs, a song and five
seconds, a Play Next and an Add to Queue from Songs, another song, Next, seven seconds, one more Play Next, a pause, a
minute, and the power-off. What each release did with its files after its own restart is what is asked of this
firmware: all four came back paused in Fall at its seventh second and played on as PLAYED, took the podcast to its
tenth minute when it was picked, and read Noon's three hearts and the album's five."""
import base64
import ctypes as C
import zlib

import pytest

from test_e2e_library import (EPISODE, LOCATION, PAUSED, SONG, music_card, q2, restart, text_of,  # noqa: F401
                              title_of)

# zlib, then base64. The four releases left the same bytes, but for the Library scope's lines, which 2.0.4 turned round.
LEFT = {
    '/mnt/data/ringnav-queue': (
        'eNrzCzIKZGZgYDjGxMCw5L7+US4gmxWI2YGYEcoGAZAaFqgY4weIPAeSGjaoPEgdE1QPJ5RmhJrHDFXLAVXLBNWHrA4ZMCLRjGhm'
        'cSDZq4GkRz83r0Q/NzdZ37e0ODNZ3zGnICNR3y2zqLhE38BQwSWxPE8vLScxmWg9Rgp++fkk6jFWcCktziaoxym1BMlp/iUZqUXE'
        '6QlOTc7PSwFpCsosTiVNj5GCW2JODvluU8Ktx6s0L1vfOzW1QN89NZe0ECMyZnD6HgAPKoul'),
    '/mnt/data/ringnav-queue-elapsed': 'eNrj2xLnveS+/lFWBgYGdiAGAC67A+8=',
    '/mnt/data/ringnav-ratings': 'eNrtwTENAAAIAzDkkPDOvwFMIYOn7aS3AAAAAAAAAAAAAAAAAAAAgFcHwgcBUw==',
    '/mnt/data/ringnav-album-ratings': 'eNrtwTERAAAIBCB3z3If1IzGcAFm0wUAAAAAAAAAAAAAAAAAAAC8OkKnARk=',
    '/mnt/data/ringnav-resume': 'eNrtwTENADAIALAFcdOAOOTw4gkfpO2vnowHAAAAHLbcnwLO',
}
SCOPE = {'1.9.0 to 2.0.0': b'0/mnt/mmc/Music/Junk\n1/mnt/mmc/Music/Junk/Keep\n',
         '2.0.4': b'1/mnt/mmc/Music/Junk/Keep\n0/mnt/mmc/Music/Junk\n'}
PLAYED = ['Fall', 'Other', 'Rise', 'Other', 'Dusk', 'Dawn', 'Rise', 'Dawn', 'Noon', 'Gem', 'Other', 'Fall', 'Dawn', 'Rise',
          'Dusk']


@pytest.mark.parametrize('release', SCOPE)
def test_an_upgrade_keeps_the_queue_the_place_and_the_ratings_a_release_left(q2, restart, release):
    files, tags = music_card()
    tags[EPISODE]['seconds'] = 45 * 60
    q = q2(files, tags)
    q.update()  # the database an upgrade keeps, as a scan of the same card fills it
    q.disk.files.update({path: zlib.decompress(base64.b64decode(data)) for path, data in LEFT.items()})
    q.disk.files['/mnt/data/q2-library-scope'] = SCOPE[release]

    q = restart(q, LOCATION)  # this firmware's first boot
    q.boot_resume()
    assert [title_of(q, p) for p in q.opened] == PLAYED[:1] and q.status == PAUSED
    q.call('player_play_pause')
    assert q.elapsed() == 7 and q.seeks == []
    q.play_for((len(PLAYED) - 1) * SONG)
    assert [title_of(q, p) for p in q.opened] == PLAYED  # the shuffle goes on in its order, the edits in it

    seeks = len(q.seeks)
    q.folder(EPISODE.rsplit('/', 1)[0])
    q.pick_file(EPISODE.rsplit('/', 1)[1])
    q.play_for(3)
    assert q.seeks[seeks:] == [600]  # the podcast, back at its tenth minute

    q.albums()
    q.open_album('First', 'Alpha')
    q.pick('Noon')
    key = q.fw.fn('listen_key', C.c_uint, C.c_void_p)(q.now())
    assert q.fw.fn('rate_kept', C.c_int, C.c_int, C.c_uint)(0, key) == 3
    q.albums()
    (row,) = [r for r in q.rows() if (text_of(r, 'album'), text_of(r, 'album_artist')) == ('First', 'Alpha')]
    assert q.fw.fn('rate_kept', C.c_int, C.c_int, C.c_uint)(1, q.fw.fn('album_id', C.c_uint, C.c_void_p)(row)) == 5
    assert q.toasts == []
