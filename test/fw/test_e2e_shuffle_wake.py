"""Shuffle a library, move songs in View Queue and carry on after a suspend to RAM."""
import ctypes as C

from test_e2e_library import PLAYING, SHUFFLE, STOPPED, q2, title_of, up_next  # noqa: F401 (q2: a fixture)
from test_playback import QUEUE_FILE, snapshot


def hold_row(q, row):
    """The wheel selects a row. The Play/Pause hold moves it once dispatch returns."""
    view = q.last('scroll_view_create')

    def prop(widget, key, default, *_):
        return row if widget == view and C.string_at(key) == b'_ringnav_index' else default

    q.fw.mock('widget_get_prop_int', prop)
    assert q.fw.fn('un_hold', C.c_int, C.c_void_p)(q.pages[-1]) == 1
    q.run_timers()


def test_edited_shuffle_plays_on_after_standby(q2):
    # Short tracks let the player finish the whole pass by natural changes.
    titles = [f'Song {i:03}' for i in range(192)]
    tags = {f'/mnt/mmc/Music/{title}.flac': dict(title=title, artist='Alpha', album='Set', seconds=1)
            for title in titles}
    q = q2({path: b'\0' * 64 for path in tags}, tags)
    q.update()
    q.fw.fn('shuffle_menu', C.c_int, C.c_void_p, C.c_void_p)(None, None)
    q.tap('Shuffle Songs')
    assert q.mcl.mode == SHUFFLE
    order = [title_of(q, q.opened[-1])] + [title for title, _ in up_next(q)]
    n = len(titles)
    assert sorted(order[:n]) == sorted(order[n:]) == titles  # this pass and the next

    # Each hold brings a distant song just after the playing row, ahead of earlier picks.
    for row in (n - 1, 129):
        hold_row(q, row)
        order.insert(1, order.pop(row))
        assert [title for title, _ in up_next(q)] == order[1:]
    q.back()

    # Take the first pick, then enter Standby before the next UI pass can save it.
    q.next_key()
    assert title_of(q, q.opened[-1]) == order[1]
    q.stop()  # stock stops the player before toolsIntoStandby
    suspended = []
    q.fw.mock('stock_standby_trampoline', lambda *_: suspended.append(q.disk.files.get(QUEUE_FILE)))
    q.fw.fn('ringnav_standby', C.c_int)()
    saved, = suspended
    queue = snapshot(saved)
    assert queue['n'] == n
    assert queue['songs'][queue['pos']][0] == q.opened[-1].encode()
    pending, = queue['pending']
    assert title_of(q, queue['songs'][pending][0].decode()) == order[2]

    # Same player after wake. Next takes the outstanding pick, then the shuffle runs on.
    q.ui_pass()
    assert q.status == STOPPED and q.mcl.mode == SHUFFLE
    assert [title for title, _ in up_next(q)] == order[2:]
    q.back()
    q.next_key()
    assert q.status == PLAYING and title_of(q, q.opened[-1]) == order[2]
    q.play_for(n - 2)
    assert [title_of(q, path) for path in q.opened] == order[:n + 1]
