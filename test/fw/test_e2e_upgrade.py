"""End to end, the queue, checkpoint, ratings and resume files as releases 1.9.0 (afaeac7e), 1.9.9 (c851e2bd), 2.0.0
(e6045117) and 2.0.4 (bd67ebcf) wrote them, read by this firmware (docs/internals.md, Audio writes and the queue
checkpoint; Ratings; Resume): all four share one layout, this firmware's own session writes the same bytes, and the
test fails when a later change stops reading them.
The session, on music_card's card with Memory Playback at Location: ten minutes of the podcast; Alpha's First from
Dawn into Noon, Noon given three hearts; the album made a favourite from its hold menu; Shuffle Songs, a song and five
seconds, a Play Next and an Add to Queue from Songs, another song, Next, seven seconds, one more Play Next, a pause, a
minute, and the power-off. This firmware comes back paused in Fall at its seventh second and plays on as
PLAYED, takes the podcast to its tenth minute when it is picked, and reads Noon's three hearts and the album's five.
The pending Play Next word, the checkpoint's second, the seen flags, the history and the resume file's places after
the first are not told apart by this data."""
import base64
import ctypes as C
import zlib

from test_e2e_library import (EPISODE, LOCATION, PAUSED, SONG, music_card, q2, restart, text_of,  # noqa: F401
                              title_of)

# zlib, then base64. Decoded: the queue is snapshot version 3, ten songs, at the sixth, second 7, shuffled, one Play
# Next pending; its checkpoint says the same song and second; one song has three hearts and one album five; the
# resume file's first place is the podcast at 600 s.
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
PLAYED = ['Fall', 'Other', 'Rise', 'Other', 'Dusk', 'Dawn', 'Rise', 'Dawn', 'Noon', 'Gem', 'Other', 'Fall', 'Dawn', 'Rise',
          'Dusk']


def test_an_upgrade_keeps_the_queue_the_place_and_the_ratings_a_release_left(q2, restart):
    files, tags = music_card()
    tags[EPISODE]['seconds'] = 45 * 60
    q = q2(files, tags)
    q.update()  # the database an upgrade keeps, as a scan of the same card fills it
    q.disk.files.update({path: zlib.decompress(base64.b64decode(data)) for path, data in LEFT.items()})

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
