"""Upgrade with a full 1.2.3 ring of listening positions, then keep listening across two restarts."""
from test_e2e_library import PAUSED, RESUME_FILE, q2, restart  # noqa: F401 (fixtures)
from test_nav_hold import places_file
from test_nav_library_pages import file_key

SHOW = '/mnt/mmc/Podcasts/Show'


def pause_and_save(q):
    q.call('player_play_pause')
    q.play_for(5)  # the UI loop sees the time stand still and saves it
    assert q.status == PAUSED


def test_the_first_new_episode_keeps_all_32_old_places_and_the_oldest_can_move_again(q2, restart):
    names = [f'Episode {i:02}.mp3' for i in range(1, 34)]
    paths = [f'{SHOW}/{name}' for name in names]
    files = {path: b'\0' * 64 for path in paths}
    tags = {path: dict(title=name, seconds=45 * 60) for path, name in zip(paths, names)}

    # 1.2.3 (a3108266, navigation.c): 32 little-endian pairs of path hash and seconds, newest first.
    old = [(file_key(path.encode()), 600 + i) for i, path in enumerate(paths[:32])]
    files[RESUME_FILE] = places_file(*old, slots=32)
    q = q2(files, tags)
    q.folder(SHOW)
    q.pick_file(names[32])
    q.play_for(45)
    assert q.opened == [paths[32]] and not q.seeks
    pause_and_save(q)
    added = (file_key(paths[32].encode()), 45)
    assert files[RESUME_FILE] == places_file(added, *old)

    # Reopen the oldest episode. Updating it moves that one entry ahead of the new one.
    q = restart(q)
    q.folder(SHOW)
    q.pick_file(names[31])
    q.play_for(15)
    key, seconds = old[-1]
    assert q.opened == [paths[31]] and q.seeks == [seconds]
    later = q.elapsed()
    assert seconds < later <= seconds + 15
    pause_and_save(q)
    assert files[RESUME_FILE] == places_file((key, later), added, *old[:-1])

    # A fresh player must actually seek to the edited, newly added and untouched positions.
    q = restart(q)
    q.folder(SHOW)
    for index in (31, 32, 0):
        q.pick_file(names[index])
        q.play_for(3)
    assert q.opened == [paths[31], paths[32], paths[0]]
    assert q.seeks == [later, 45, old[0][1]]
