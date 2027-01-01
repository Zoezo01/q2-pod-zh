"""patch/theme_motion.c: a picked theme's motion (FORMAT.md, Motion): motion.png's frames over Now Playing's playing.png
while a song plays, the selected row's text fading in at a wheel step (fade), and the selection tile blinking with
select2.png (blink), all on one timer that only a paint starts and that ends itself once nothing moves."""
import ctypes as C
import struct

import pytest

from conftest import O, rgba
from test_card_theme import DST, INDEX, PAIR, start, theme_file, card  # noqa: F401 (card: a fixture)
from test_nav_hold import Menu
from test_nav_loop import Clock
from test_nav_paint import Canvas, paint_bg, rect, strings, style_color, world  # noqa: F401 (world: a fixture)
from test_nav_painters import Ui, g, mix
from test_theme_pictures import Pictures, picked, png

CELL = 22
# playing.png 300 x 200, centred in Now Playing's 375 x 294: its top left at 37, 47
X0, Y0 = 37, 47
NP_FILES = {'playing.png': png(300, 200, kind=6), 'motion.png': png(256, 128, kind=6)}
HUBS = (b'motion cell 22', b'motion 0 loop 6 118 161 233 161')
TWINKLES = (b'motion cell 22', b'motion 0 once 4 0 0', b'motion 1 once 4 30 0', b'motion 2 once 4 60 0')
PLAYING, PAUSED = 2, 3  # mclGetPlayStatus
# a light page's pair, its channels apart so a swap fails: color text and color select-text
TEXT, MUTED, SELECT_TEXT = 0x102030, 0x405060, 0xc0a080
COLOURS = (b'color bg #f4ecd8', b'color text #102030', b'color muted #405060', b'color select #303850',
           b'color select-text #c0a080')


def ours(fw, timers):
    """theme_motion.c's own among timers (timer_add's (fn, ...), numbered from 1): their numbers."""
    tick = C.cast(fw.lib.theme_motion__tick, C.c_void_p).value
    return [k + 1 for k, t in enumerate(timers) if t[0] == tick]


def fade_at(fw):
    return fw.var('theme_fade_at', C.c_uint)


class Player:
    """mclGetPlayStatus, set by the test."""
    def __init__(self, fw, status=PLAYING):
        self.status = status
        fw.mock('mclGetPlayStatus', lambda *_: self.status)


# Now Playing
class Np:
    """A pick's start with lines, then Now Playing lit on top on its art page, a song at status, painted once."""
    def __init__(self, fw, card, st, world, lines, files=None, status=PLAYING, page=0, first=True, **config):
        self.fw, self.st, self.world = fw, st, world
        picked(fw, card, NP_FILES if files is None else files, 'compact', lines, **config)
        self.clock, self.player = Clock(fw), Player(fw, status)
        g(fw, 'g_backlight_status', 1)
        self.win = world.window('playing_page', box=(0, 26, 375, 294))
        st('np_win', C.c_void_p).value = self.win
        st('np_open_layout').value = fw.fn('np_layout', C.c_int)()
        self.slide = st('np_slide', C.c_void_p).value = world.add(self.win, 'slide_view', 'slide_view', value=page)
        self.canvas = Canvas(fw)
        self.pics = Pictures(fw, card)
        if first:
            self.paint()

    def paint(self):
        """The window painted again: the frames drawn (each draw but playing.png's whole), [(src, dst)]."""
        self.pics.draws.clear()
        paint_bg(self.fw, self.win, self.canvas)
        return [(src, dst) for _, src, dst in self.pics.draws if src != (0, 0, 300, 200)]

    def frames(self):
        """Each frame drawn now, by row: {row: frame}."""
        return {src[1] // src[3]: src[0] // src[2] for src, _ in self.paint()}

    def timers(self):
        return ours(self.fw, self.world.timers)

    def fire(self, ms=40):
        """The clock on ms, then the timer: its answer."""
        self.clock.now += ms
        return self.world.fire(self.timers()[-1])


@pytest.mark.hostile('theme_motion.c:theme_motion_words')
@pytest.mark.parametrize('line, places', [
    (b'motion 0 loop 2 0 0', 1), (b'motion 0 loop 16 0 0', 1), (b'motion 0 loop 1 0 0', 0), (b'motion 0 loop 17 0 0', 0),
    (b'motion 0 once 2 0 0', 1), (b'motion 0 once 9 0 0', 1), (b'motion 0 once 1 0 0', 0), (b'motion 0 once 10 0 0', 0),
    (b'motion 0 state 2 0 0', 1), (b'motion 0 state 2 0 0 9 9', 2), (b'motion 0 state 1 0 0', 0),
    (b'motion 0 state 3 0 0', 0), (b'motion 0 state 2 0 294', 0),
    (b'motion 3 loop 2 0 0', 1), (b'motion 4 loop 2 0 0', 0), (b'motion -1 loop 2 0 0', 0),
    (b'motion 0 loop 2 374 293', 1), (b'motion 0 loop 2 375 0', 0), (b'motion 0 loop 2 0 294', 0),
    (b'motion 0 loop 2 -1 0', 0), (b'motion 0 loop 2 0 0 9 9', 2), (b'motion 0 loop 2 0 0 9 9 8 8', 0),
    (b'motion 0 loop 2 0 0 9', 0), (b'motion 0 loop 2 0', 0), (b'motion 0 loop\t2 0 0', 0), (b'motion 0 loop  2 0 0', 0),
    (b'motion 0 loop 2 0 0 ', 0), (b'motion 0 Loop 2 0 0', 0), (b'motion 0 spin 2 0 0', 0), (b'motion  0 loop 2 0 0', 0),
    (b'motion 0 loop 2 0 0\r', 1), (b'motion 0 loop x 0 0', 0)])
def test_each_motion_line_is_taken_within_its_bounds(fw, card, st, world, line, places):
    """The next art-page paint draws row R at each place (a CR before the LF ends a line)."""
    np = Np(fw, card, st, world, (b'motion cell 8', line))
    assert len(np.paint()) == places


@pytest.mark.hostile('theme_motion.c:theme_motion_words')
@pytest.mark.parametrize('cell, taken', [(b'8', 1), (b'48', 1), (b'7', 0), (b'49', 0), (b'08', 1), (b'8 8', 0), (b'', 0)])
def test_a_cell_is_8_to_48(fw, card, st, world, cell, taken):
    np = Np(fw, card, st, world, (b'motion cell ' + cell, b'motion 0 loop 2 0 0'))
    side = int(cell) if taken else 0
    assert np.paint() == ([((0, 0, side, side), (X0, Y0, side, side))] if taken else [])


def test_the_last_line_of_each_wins_and_a_row_past_motion_png_is_dropped(fw, card, st, world):
    """Two lines for row 0, the second drawn; row 1's 12 frames of 22 px pass motion.png's 256 px, row 3's (3 + 1) x
    22 its 87; a later cell line wins too."""
    np = Np(fw, card, st, world, (b'motion cell 30', b'motion 0 loop 2 5 5', b'motion cell 22', b'motion 0 loop 3 7 7',
                                  b'motion 1 loop 12 0 0', b'motion 2 loop 11 40 0', b'motion 3 loop 2 80 0'),
            files={'playing.png': png(300, 200, kind=6), 'motion.png': png(256, 87, kind=6)})
    assert np.paint() == [((0, 0, CELL, CELL), (X0 + 7, Y0 + 7, CELL, CELL)),
                          ((0, 2 * CELL, CELL, CELL), (X0 + 40, Y0, CELL, CELL))]


def test_frames_are_drawn_over_playing_png_at_their_places(fw, card, st, world):
    """After playing.png's draw: the row's current frame at each place, from playing.png's centred top left."""
    np = Np(fw, card, st, world, HUBS)
    np.pics.draws.clear()
    paint_bg(fw, np.win, np.canvas)
    assert [(n, dst) for n, _, dst in np.pics.draws] == [(0, (X0, Y0, 300, 200)), (1, (X0 + 118, Y0 + 161, CELL, CELL)),
                                                         (1, (X0 + 233, Y0 + 161, CELL, CELL))]
    np.fire(80)  # a frame on
    assert [src for src, _ in np.paint()] == [(CELL, 0, CELL, CELL)] * 2


@pytest.mark.hostile('theme_pictures.c:theme_pictures_words')
@pytest.mark.parametrize('box', [b'-1 0 1 1', b'0 -1 1 1', b'0 0 0 1', b'374 0 2 1', b'0 319 1 2',
                                 b'0 0 1', b'0 0 x 1', b'0 0 1 0'])
def test_bad_slide_box_leaves_the_picture_on_the_art_page_only(fw, card, st, world, box):
    np = Np(fw, card, st, world, (b'playing slide ' + box,), page=1)
    assert np.pics.draws == []


def test_swiping_back_brings_in_only_the_frames_on_the_sliding_picture(fw, card, st, world):
    """The left hub slides, the right one stays on page 0. The same offset in either direction
    clips 10 px from the left hub and leaves the bottom strip in place."""
    np = Np(fw, card, st, world, (*HUBS, b'playing slide 0 0 200 190'), page=1)
    pinned = [((0, 190, 300, 10), (37, 237, 300, 10)), ((200, 0, 100, 190), (237, 47, 100, 190))]
    assert np.paint() == pinned
    world[np.slide].props['xoffset'] = -210
    moving = [((128, 0, 72, 190), (0, 47, 72, 190)), ((10, 0, 12, 22), (0, 208, 12, 22))]
    assert np.paint() == pinned + moving
    world[np.slide].props.update(value=0, xoffset=165)
    assert np.paint() == pinned + moving + [((0, 0, 22, 22), (270, 208, 22, 22))]


@pytest.mark.parametrize('x, y, moves', [(100, 50, True), (199, 149, True), (99, 50, False), (100, 49, False),
                                         (200, 50, False), (100, 150, False)])
def test_a_frame_moves_with_a_swipe_only_from_inside_the_slide_box(fw, card, st, world, x, y, moves):
    lines = (b'motion cell 22', b'motion 0 loop 2 %d %d' % (x, y), b'playing slide 100 50 100 100')
    np = Np(fw, card, st, world, lines)
    world[np.slide].props['xoffset'] = 60
    assert np.paint()[-1] == ((0, 0, CELL, CELL), (X0 + x - 60 * moves, Y0 + y, CELL, CELL))


@pytest.mark.parametrize('box, parts', [
    (b'310 210 10 10', [((0, 0, 300, 200), (37, 47, 300, 200))]),  # wholly outside: the picture stays whole
    (b'290 190 20 20', [((0, 0, 300, 190), (37, 47, 300, 190)), ((0, 190, 290, 10), (37, 237, 290, 10)),
                        ((290, 190, 10, 10), (267, 237, 10, 10))])])
def test_a_slide_box_reaching_past_the_picture_is_cut_to_it(fw, card, st, world, box, parts):
    np = Np(fw, card, st, world, (b'playing slide ' + box,))
    world[np.slide].props['xoffset'] = 60
    np.paint()
    assert [(src, dst) for _, src, dst in np.pics.draws] == parts


@pytest.mark.parametrize('away', ['dark', 'covered', 'closed'])
def test_partial_slide_repaint_stops_when_dark_covered_or_closed_and_can_restart(fw, card, st, world, away):
    np = Np(fw, card, st, world, (b'playing slide 0 0 300 190',))
    np.canvas.clip = (0, 100, 375, 120)
    world[np.slide].props['xoffset'] = 60
    np.paint()
    timer = len(world.timers)
    assert world.timers[-1][2] == 16
    if away == 'dark':
        g(fw, 'g_backlight_status', 0)
    elif away == 'covered':
        world.window('localmusic_page')
    else:
        st('np_win', C.c_void_p).value = 0  # the page has closed
    world.invalid.clear()
    assert world.fire(timer) == 7 and not world.invalid
    g(fw, 'g_backlight_status', 1)
    world.top = np.win
    st('np_win', C.c_void_p).value = np.win
    np.paint()
    assert len(world.timers) == timer + 1
    assert world.fire(timer + 1) == 8 and world.invalid == [(np.win, None)]
    world[np.slide].props['xoffset'] = 0
    assert world.fire(timer + 1) == 7


@pytest.mark.parametrize('clip', [(1, 0, 374, 480), (0, 0, 374, 480)])  # cut on the left, on the right
def test_a_repaint_cut_at_a_side_asks_for_the_window_until_the_box_is_offscreen(fw, card, st, world, clip):
    np = Np(fw, card, st, world, (b'playing slide 0 0 300 190',))
    np.canvas.clip = clip
    world[np.slide].props['xoffset'] = 60
    np.paint()
    assert world.timers[-1][2] == 16
    world[np.slide].props.update(value=1, xoffset=10)  # settling on the next page, the box past the left edge
    world.invalid.clear()
    assert world.fire(len(world.timers)) == 7 and world.invalid == [(np.win, None)]


@pytest.mark.parametrize('keep', [False, True])
def test_a_repaint_of_the_slide_box_band_asks_for_the_window_only_with_kept_icons(fw, card, st, world, keep):
    lines = (b'playing lock centred', b'playing icons slide', b'playing slide 0 0 300 190')
    np = Np(fw, card, st, world, lines + (b'playing icons keep',) * keep)
    world.add(np.win, 'img_playmode', 'image', (300, 240, 60, 60))
    fw.fn('np_marks_page', None, C.c_void_p)(np.win)
    np.canvas.clip = (0, 73, 375, 190)  # the box's band on screen: whole for the picture, above the kept icons
    world[np.slide].props['xoffset'] = 60
    np.paint()
    assert [t[2] for t in world.timers].count(16) == keep
    if keep:
        world.invalid.clear()
        assert world.fire(len(world.timers)) == 8 and world.invalid == [(np.win, None)]


@pytest.mark.parametrize('lines', [(), (b'motion cell 22',), (b'motion cell 22', b'motion 0 loop 12 0 0')])
def test_a_theme_without_a_row_to_move_starts_no_timer(fw, card, st, world, lines):
    """A pick with playing.png and motion.png but no motion line, a cell line alone, or a row motion.png can't hold
    (12 frames of 22 px past its 256): Now Playing playing draws the picture alone and starts nothing; nor does
    painting it again."""
    np = Np(fw, card, st, world, lines, files=NP_FILES)
    assert np.paint() == [] and np.timers() == [] and fade_at(fw).value == 0


def test_now_playing_painted_again_adds_no_second_timer(fw, card, st, world):
    np = Np(fw, card, st, world, HUBS)
    for _ in range(3):
        np.paint()
        assert np.fire() == 8
    assert len(np.timers()) == 1


@pytest.mark.parametrize('case', ['playing', 'paused', 'stopped', 'dark', 'page 1', 'another on top', 'animating',
                                  'centred', 'locked centred'])
def test_the_timer_starts_on_the_art_page_while_playing(fw, card, st, world, case):
    status = {'paused': PAUSED, 'stopped': 1}.get(case, PLAYING)
    if case == 'animating':
        fw.mock('window_manager_is_animating', lambda *_: 1)
    lines = (*HUBS, b'playing lock centred') if case == 'locked centred' else HUBS
    np = Np(fw, card, st, world, lines, status=status, page=1 if case == 'page 1' else 0, first=False,
            NPCENTRED=1 if case == 'centred' else 0)
    if case == 'dark':
        g(fw, 'g_backlight_status', 0)
    if case == 'another on top':
        world.window('localmusic_page')
    np.paint()
    assert len(np.timers()) == (case in ('playing', 'locked centred'))


@pytest.mark.parametrize('case', ['art', 'covered', 'lyrics', 'dark', 'animating', 'paused'])
def test_motion_runs_under_volume_only_on_now_playing(fw, card, st, world, case):
    np = Np(fw, card, st, world, HUBS)
    assert np.timers()
    if case == 'covered':
        world.window('localmusic_page')
    elif case == 'lyrics':
        world[np.slide].props['value'] = 1
    elif case == 'dark':
        g(fw, 'g_backlight_status', 0)
    elif case == 'animating':
        fw.mock('window_manager_is_animating', lambda *_: 1)
    elif case == 'paused':
        np.player.status = PAUSED
    world.window('volume_dialog', 'dialog')
    world.invalid.clear()
    assert np.fire(80) == (8 if case == 'art' else 7)
    cells = [(np.win, (X0 + x, Y0 + 161, CELL, CELL)) for x in (118, 233)]
    assert world.invalid == (cells if case == 'art' else [])


@pytest.mark.parametrize('case', ['pause', 'dark', 'gone', 'page 1', 'another on top'])
def test_the_timer_ends_itself(fw, card, st, world, case):
    """The next tick answers RET_REMOVE; the next paint where it should run starts it again."""
    np = Np(fw, card, st, world, HUBS)
    assert np.timers() and world.timers[np.timers()[0] - 1][2] == 40
    if case == 'pause':
        np.player.status = PAUSED
    elif case == 'dark':
        g(fw, 'g_backlight_status', 0)
    elif case == 'gone':
        st('np_win', C.c_void_p).value = 0
        world.window('localmusic_page')
    elif case == 'page 1':
        world[np.slide].props['value'] = 1
    else:
        world.window('localmusic_page')
    assert np.fire() == 7
    np.player.status, world.top = PLAYING, np.win
    st('np_win', C.c_void_p).value = np.win
    world[np.slide].props['value'] = 0
    g(fw, 'g_backlight_status', 1)
    np.paint()
    assert len(np.timers()) == 2 and np.fire() == 8


def test_a_loop_row_steps_each_80_ms_and_stops_dead_on_pause(fw, card, st, world):
    """On a clock of play time: ticks 65 ms on catch up by the time gone, not by ticks; at Pause the row holds the frame
    it is on, and Play goes on from there."""
    np = Np(fw, card, st, world, HUBS)
    seen = []
    for ms in (40, 65, 65, 40, 40):
        assert np.fire(ms) == 8
        seen.append(np.frames()[0])
    assert seen == [0, 1, 2, 2, 3]  # 40, 105, 170, 210, 250 ms of play (by ticks 160 ms would still be frame 1)
    np.player.status = PAUSED
    assert np.fire(40) == 7 and np.frames() == {0: 3}
    np.clock.now += 5000
    np.player.status = PLAYING
    assert np.frames() == {0: 3} and np.fire(40) == 8 and np.frames() == {0: 3}  # 290 ms: still frame 3
    assert np.fire(40) == 8 and np.frames() == {0: 4}


@pytest.mark.parametrize('idle', [PAUSED, 1])
def test_state_rows_switch_together_and_hold_until_playback_changes(fw, card, st, world, idle):
    np = Np(fw, card, st, world, (b'motion cell 22', b'motion 0 state 2 0 0 30 0', b'motion 2 state 2 60 0'),
            status=idle)
    assert np.frames() == {0: 0, 2: 0} and not np.timers()
    np.player.status = PLAYING
    assert np.frames() == {0: 1, 2: 1}  # even before the first tick
    np.fire()
    world.invalid.clear()
    for _ in range(60):
        assert np.fire() == 8 and np.frames() == {0: 1, 2: 1}
    assert not world.invalid
    np.player.status = idle
    assert np.fire() == 7
    assert world.invalid == [(np.win, (X0 + x, Y0, CELL, CELL)) for x in (0, 30, 60)]
    assert np.frames() == {0: 0, 2: 0} and len(np.timers()) == 1


def test_state_does_not_take_a_turn_or_wait_for_once_to_finish(fw, card, st, world):
    np = Np(fw, card, st, world, (*TWINKLES, b'motion 1 state 2 30 0'))
    for _ in range(25):
        np.fire()
    assert np.frames() == {0: 0, 1: 1, 2: 1}
    np.player.status = PAUSED
    assert np.fire() == 8 and np.frames() == {0: 0, 1: 0, 2: 1}


def test_state_repaints_when_paused_before_the_first_tick(fw, card, st, world):
    np = Np(fw, card, st, world, (b'motion cell 22', b'motion 0 state 2 0 0'))
    assert np.frames() == {0: 1}
    world.invalid.clear()
    np.player.status = PAUSED
    assert np.fire() == 7 and world.invalid == [(np.win, (X0, Y0, CELL, CELL))]
    assert np.frames() == {0: 0}


def test_a_late_tick_counts_at_most_80_ms(fw, card, st, world):
    """A stall of a second steps the row as two ticks would, not a second's worth."""
    np = Np(fw, card, st, world, HUBS)
    assert np.fire(1000) == 8 and np.frames() == {0: 1}


def test_once_rows_take_turns_one_each_second_and_rest_on_frame_0(fw, card, st, world):
    """Three rows of 4 frames: row 0's frames 1 to 3 from 0, 120 and 240 ms, frame 0 from 360; row 1's from 1 s, row
    2's from 2 s, row 0's again from 3 s. Paused mid-run, the run finishes and no new one starts; at Play the round goes
    on."""
    np = Np(fw, card, st, world, TWINKLES)
    at, seen = 0, {}
    for ms in [40] * 80:
        np.fire(ms)
        at += ms
        seen[at] = tuple(np.frames()[r] for r in range(3))
    assert [seen[t] for t in (40, 120, 240, 360, 1000, 1120, 1360, 2000, 2360, 3000, 3200)] == [
        (1, 0, 0), (2, 0, 0), (3, 0, 0), (0, 0, 0), (0, 1, 0), (0, 2, 0), (0, 0, 0), (0, 0, 1), (0, 0, 0), (1, 0, 0),
        (2, 0, 0)]
    np.player.status = PAUSED  # at 3200 ms, row 0's run under way
    assert [np.fire() for _ in range(5)] == [8, 8, 8, 8, 7]  # 3240 to 3360: the run's end, then nothing moves
    assert np.frames() == {0: 0, 1: 0, 2: 0}
    np.player.status = PLAYING
    np.paint()
    for _ in range(16):  # the round's clock, stopped at 3360, on to 4000: row 1's turn
        np.fire()
    assert np.frames() == {0: 0, 1: 1, 2: 0}


def test_a_late_tick_after_a_pause_starts_no_next_run(fw, card, st, world):
    """Two once rows of 9 frames: row 0's run ends at 960 ms, row 1's turn comes at 1000. Paused on row 0's last
    frame, a tick 80 ms late passes into row 1's turn: row 0 rests and row 1 doesn't start."""
    np = Np(fw, card, st, world, (b'motion cell 22', b'motion 0 once 9 0 0', b'motion 1 once 9 30 0'))
    for ms in [40] * 23 + [30]:
        np.fire(ms)
    assert np.frames() == {0: 8, 1: 0}  # 950 ms
    np.player.status = PAUSED
    assert np.fire(80) == 8 and np.frames() == {0: 0, 1: 0} and np.fire() == 7


def test_a_frame_change_repaints_its_cells_only(fw, card, st, world):
    """Now Playing's window, each place's 22 px cell in its own coordinates, and nothing else."""
    np = Np(fw, card, st, world, HUBS)
    world.invalid.clear()
    np.fire(40)
    assert world.invalid == []  # frame 0 still
    np.fire(40)
    assert world.invalid == [(np.win, (X0 + 118, Y0 + 161, CELL, CELL)), (np.win, (X0 + 233, Y0 + 161, CELL, CELL))]


# The rows: the fade and the blink
class Rows:
    """A pick's start with lines (files beside), then a lit list of four 48 px rows on a window on top, the canvas at
    the list's place (0, 26), its row index selected and painted (paint_selection); timer_add's timers and the
    invalidations kept."""
    def __init__(self, fw, card, st, lines, files=None, theme='compact', name='localmusic_page', index=1, studio=False,
                 scope=1, **config):
        self.fw, self.st = fw, st
        if studio:  # the Studio's file, lines and no pictures; none without lines (a built-in theme)
            if lines:
                card.files[DST] = theme_file(b'name Studio', *lines)
            strings(fw)
            start(fw, THEME=INDEX[theme], **config)
        else:
            picked(fw, card, files or {}, theme, lines, **config)
        self.clock = Clock(fw)
        self.timers, self.invalid = [], []
        fw.mock('timer_add', lambda fn, ctx, ms, *_: self.timers.append((fn, ctx, ms)) or len(self.timers))
        fw.mock('widget_invalidate_force', lambda w, r, *_: self.invalid.append((w, rect(r))))
        self.ui = Ui(fw)
        for flag, value in (('g_backlight_status', 1), ('g_usblink_status', 0), ('g_poweroff_state', 0)):
            g(fw, flag, value)
        self.win, self.view, self.rows = self.page(name, scope)
        self.canvas = Canvas(fw)
        struct.pack_into('<ii', self.canvas.raw, 0, 0, 26)  # CANVAS_X, CANVAS_Y: the list's place on the screen
        self.pics = Pictures(fw, card)
        st('last_input', C.c_uint).value = self.clock.now
        self.paint(index)

    def page(self, name, scope=1):
        """A window on top, its list and the list's four buttons: (window, list, buttons)."""
        win = self.ui.window(name)
        view = self.ui.add('scroll_view', win, (0, 26, 375, 294), 'scroll_view_list')
        view.byte_at(O['VIEW_VERTICAL']).value, view.int_at(O['VIEW_CONTENT_H']).value = 1, 4 * 48
        rows = [self.ui.add('button', self.ui.add('list_item', view, (0, i * 48, 375, 48)), (20, 0, 335, 48),
                            f'row{i}').clickable() for i in range(4)]
        view.props.update({'_ringnav_count': 4, '_ringnav_scope': scope})
        return win, view, rows

    def paint(self, index=None, view=None):
        view = view or self.view
        if index is not None:
            view.props['_ringnav_index'] = index
        self.pics.nine.clear()
        self.fw.fn('navigation__paint_selection', None, C.c_void_p, C.c_void_p)(view.addr, self.canvas.p)
        return [n for n, _ in self.pics.nine]

    def ours(self):
        return ours(self.fw, self.timers)

    def fire(self, ms=40):
        self.clock.now += ms
        fn = self.timers[self.ours()[-1] - 1][0]
        return C.CFUNCTYPE(C.c_int, C.c_void_p)(fn)(0)

    def ink(self, widget, stock=0xffffff):
        """The text colour of a label in widget, stock's stock: 0xRRGGBB."""
        self.st('paint_w', C.c_void_p).value = widget.addr
        c = style_color(self.fw, rgba(stock), b'text_color')
        return (c & 255) << 16 | c & 0xff00 | c >> 16 & 255


@pytest.mark.parametrize('line, taken', [(b'fade 40', 1), (b'fade 200', 1), (b'fade 39', 0), (b'fade 201', 0),
                                         (b'fade 120 120', 0), (b'fade', 0), (b'fade x', 0)])
@pytest.mark.hostile('theme_motion.c:theme_motion_words')
def test_a_fade_is_40_to_200_ms(fw, card, st, line, taken):
    rows = Rows(fw, card, st, (*COLOURS, line))
    rows.paint(2)
    assert len(rows.ours()) == taken and (fade_at(fw).value != 0) == taken


@pytest.mark.parametrize('line, taken', [(b'blink 200', 1), (b'blink 2000', 1), (b'blink 199', 0), (b'blink 2001', 0),
                                         (b'blink -530', 0), (b'blink 530 530', 0)])
@pytest.mark.hostile('theme_motion.c:theme_motion_words')
def test_a_blink_is_200_to_2000_ms(fw, card, st, line, taken):
    """Seen at MS after the last input: select2.png's turn."""
    rows = Rows(fw, card, st, (line,), {'select.png': png(12, 32, kind=6), 'select2.png': png(12, 32, kind=6)})
    ms = int(line.split()[1].lstrip(b'-'))
    rows.clock.now += ms
    assert rows.paint() == [taken]


@pytest.mark.parametrize('theme', ['classic-light', 'classic-modern', 'minimal', 'modern', 'compact'])
def test_built_in_themes_start_no_timer_and_keep_their_colours(fw, card, st, theme):
    """Without a card theme a row change paints as before: no timer of theme_motion.c's, no fade, the selection's ink
    moved with it and nothing mixed."""
    rows = Rows(fw, card, st, (), theme=theme, studio=True)
    before = [rows.ink(r) for r in rows.rows]
    rows.paint(2)
    after = [rows.ink(r) for r in rows.rows]
    assert rows.ours() == [] and fade_at(fw).value == 0
    assert after == [before[0], before[0], before[1], before[3]]


def test_a_pick_without_a_fade_line_keeps_its_colours(fw, card, st):
    rows = Rows(fw, card, st, COLOURS)
    rows.paint(2)
    assert rows.ours() == [] and [rows.ink(r) for r in rows.rows] == [TEXT, TEXT, SELECT_TEXT, TEXT]


def test_the_fade_mixes_at_0_half_and_full(fw, card, st):
    """The newly selected row's text from color text to select-text, its quieter line from the stated muted; the row
    it left the other way."""
    rows = Rows(fw, card, st, (*COLOURS, b'fade 120'))
    rows.paint(2)
    new, left, other = rows.rows[2], rows.rows[1], rows.rows[3]
    for ms, j in ((0, 0), (60, 60), (60, 120)):
        rows.clock.now += ms
        assert rows.ink(new) == mix(TEXT, SELECT_TEXT, j, 120) and rows.ink(left) == mix(TEXT, SELECT_TEXT, 120 - j, 120)
        assert rows.ink(new, 0xaaaaaa) == mix(MUTED, SELECT_TEXT, j, 120)
        assert rows.ink(left, 0xaaaaaa) == mix(MUTED, SELECT_TEXT, 120 - j, 120)
        assert rows.ink(other) == TEXT and rows.ink(other, 0xaaaaaa) == MUTED


@pytest.mark.parametrize('theme, page', [('compact', COLOURS), ('minimal', COLOURS),
                                         ('compact', (b'color bg #000000', b'color text #8a8a8a', b'color muted #6e6e6e',
                                                      b'color select #000000', b'color select-text #ffffff'))])
def test_the_fade_starts_and_ends_on_the_rows_own_colours(fw, card, st, theme, page):
    """On a light or a dark page, under compact or Minimal's lists: at 0 ms the new row's title and quieter line are
    those of a row the fade doesn't touch, and the row it left has the selected ink; at the end the other way round."""
    rows = Rows(fw, card, st, (*page, b'fade 120'), theme=theme)
    rows.paint(2)
    new, left, other = rows.rows[2], rows.rows[1], rows.rows[3]
    plain = (rows.ink(other), rows.ink(other, 0xaaaaaa))
    rows.clock.now += 120
    lit = (rows.ink(new), rows.ink(new, 0xaaaaaa))
    assert (rows.ink(left), rows.ink(left, 0xaaaaaa)) == plain
    rows.clock.now -= 120
    assert (rows.ink(new), rows.ink(new, 0xaaaaaa)) == plain and (rows.ink(left), rows.ink(left, 0xaaaaaa)) == lit
    assert plain != lit


@pytest.mark.parametrize('theme', ['compact', 'modern'])
def test_a_fade_starts_only_on_a_row_change_on_the_same_surface(fw, card, st, theme):
    rows = Rows(fw, card, st, (*COLOURS, b'fade 120'), theme=theme)
    assert rows.ours() == []  # a first paint
    rows.paint(1)
    assert rows.ours() == []  # the same row
    _, other, _ = rows.page('localmusic_page')
    rows.paint(2, other)
    assert rows.ours() == []  # another surface
    rows.paint(1, other)
    assert len(rows.ours()) == 1 and fade_at(fw).value


def test_another_surface_ends_a_fade(fw, card, st):
    """A page painted mid-fade paints its rows unmixed, and the next tick answers RET_REMOVE."""
    rows = Rows(fw, card, st, (*COLOURS, b'fade 120'))
    rows.paint(2)
    _, view, buttons = rows.page('localmusic_page')
    rows.paint(1, view)
    assert fade_at(fw).value == 0 and [rows.ink(b) for b in buttons] == [TEXT, SELECT_TEXT, TEXT, TEXT]
    assert rows.ink(rows.rows[1]) == TEXT and rows.fire() == 7


@pytest.mark.parametrize('full', [0, 1])
def test_a_row_change_on_homes_rows_starts_one(fw, card, st, full):
    """Compact's Home, Split and Full: its rows' ink follows the list_item (sel_accent, the button's parent)."""
    rows = Rows(fw, card, st, (*COLOURS, b'fade 120'), name='home_page', scope=0, HOME=full)
    rows.paint(2)
    assert len(rows.ours()) == 1 and st('sel_accent', C.c_void_p).value == rows.rows[2].parent.addr
    assert rows.ink(rows.rows[2]) == TEXT and rows.ink(rows.rows[1]) == SELECT_TEXT  # 0 ms


def test_the_row_left_is_found_by_its_id(fw, card, st):
    """Rows are pooled: once the list moves, the widget now showing the left id is tinted, the one that showed it is
    not."""
    rows = Rows(fw, card, st, (*COLOURS, b'fade 120'))
    rows.paint(2)
    menu = fw.var('g_menu', Menu)
    menu.id[0], menu.id[1] = 1, 0  # row 0's widget now shows id 1, row 1's id 0
    r = (C.c_int * 4)(0, 96, 375, 48)
    fw.fn('theme_motion_row', None, C.c_void_p, C.c_void_p, C.c_void_p)(rows.view.addr, rows.canvas.p, r)
    assert rows.ink(rows.rows[0]) == SELECT_TEXT and rows.ink(rows.rows[1]) == TEXT


def test_fades_over_a_blink_add_no_second_timer(fw, card, st):
    rows = Rows(fw, card, st, (*COLOURS, b'fade 120', b'blink 530'),
                {'select.png': png(12, 32, kind=6), 'select2.png': png(12, 32, kind=6)})
    for index in (2, 3, 2):
        rows.paint(index)
        assert fade_at(fw).value and rows.fire() == 8
    assert len(rows.ours()) == 1


@pytest.mark.parametrize('lit', [1, 0])
def test_each_fade_tick_repaints_the_surface_and_it_ends(fw, card, st, lit):
    """The window on top, the list's rect in its coordinates, each tick and once more at the end, none with the screen
    dark; then RET_REMOVE and no fade."""
    rows = Rows(fw, card, st, (*COLOURS, b'fade 120'))
    rows.paint(2)
    rows.invalid.clear()
    g(fw, 'g_backlight_status', lit)
    assert [rows.fire() for _ in range(3)] == [8, 8, 7]
    assert rows.invalid == [(rows.win.addr, (0, 26, 375, 294))] * 3 * lit and fade_at(fw).value == 0
    assert rows.ink(rows.rows[2]) == SELECT_TEXT and rows.ink(rows.rows[1]) == TEXT


# The grow: Home's selected row's text
HOME_FONTS = (b'page home_page', b'font btn_playing 28', b'font btn_localmusic 28', b'font btn_coverflow 28')


def home_rows(fw, card, st, lines, name='home_page', label_h=32, theme='compact'):
    """Rows on name shaped as tools/ipod.py lays out Home's first four: each a view named for its row holding its label
    (label_h high) first and its tap image (the button, img_*) after; the last, btn_folder, has no font line. Painted
    on row 1 first, so the grow's first paint is a step to row 2."""
    rows = Rows(fw, card, st, (*COLOURS, *HOME_FONTS, *lines), name=name, scope=0, theme=theme)
    labels = []
    for tap, row_name in zip(rows.rows, ('btn_playing', 'btn_localmusic', 'btn_coverflow', 'btn_folder')):
        row = tap.parent
        row.name, tap.name = row_name, 'img_' + row_name[4:]
        labels.append(rows.ui.add('hscroll_label', row, (15, 8, 300, label_h)))
        row.children.insert(0, row.children.pop())  # the label is the row's child 0, as card_rules_home reads it
    rows.paint(1)
    return rows, labels


def px(labels):
    return [label.props.get('_card_px') for label in labels]


@pytest.mark.parametrize('line, taken', [(b'grow 1', 1), (b'grow 16', 16), (b'grow 0', 0), (b'grow 17', 0),
                                         (b'grow 3 3', 0), (b'grow', 0), (b'grow x', 0)])
@pytest.mark.hostile('theme_motion.c:theme_motion_words')
def test_a_grow_is_1_to_16_px(fw, card, st, line, taken):
    """No fade line: the selected row is that much bigger at once, on every state the label paints in."""
    rows, labels = home_rows(fw, card, st, (line,), label_h=48)
    rows.paint(2)
    assert px(labels) == ([28, 28, 28 + taken, None] if taken else [None] * 4)
    if taken:
        assert {labels[2].props[f'style:{s}:font_size'] for s in ('normal', 'focused', 'disable')} == {28 + taken}


@pytest.mark.parametrize('theme', ['compact', 'modern'])
def test_the_grow_follows_the_fade_and_the_row_left_shrinks(fw, card, st, theme):
    """At 0 ms the new row is its font line's size and the row it left is grown; at the end the other way round, and
    half way the new row's share is rounded down to a whole px. A row with no font line is never written."""
    rows, labels = home_rows(fw, card, st, (b'fade 120', b'grow 3'), theme=theme)
    rows.paint(2)
    seen = [px(labels)]
    for ms in (60, 60):
        rows.clock.now += ms
        rows.paint()
        seen.append(px(labels))
    assert seen == [[28, 31, 28, None], [28, 30, 29, None], [28, 28, 31, None]]


def test_the_grow_is_held_to_the_labels_height_and_written_only_on_a_change(fw, card, st):
    rows, labels = home_rows(fw, card, st, (b'grow 8',), label_h=30)
    rows.paint(2)
    writes = len(fw.calls('widget_set_prop_int'))
    rows.paint(2)
    assert px(labels) == [28, 28, 30, None] and len(fw.calls('widget_set_prop_int')) == writes


def test_the_grow_is_homes_alone(fw, card, st):
    """A list on another page whose rows have Home's names keeps its sizes."""
    rows, labels = home_rows(fw, card, st, (b'grow 3',), name='localmusic_page')
    rows.paint(2)
    assert px(labels) == [None] * 4


def test_the_blink_is_solid_after_input_then_alternates_and_stops_after_15_s(fw, card, st):
    """select.png from 0 to 529 ms after the last input, select2.png from 530 to 1059, select.png from 1060; from 15 s
    on select.png, the timer ending. Each half change repaints the selected row, in its window's coordinates."""
    rows = Rows(fw, card, st, (b'blink 530',), {'select.png': png(12, 32, kind=6), 'select2.png': png(12, 32, kind=6)})
    assert len(rows.ours()) == 1
    start_at, seen = rows.clock.now, []
    for at in (0, 529, 530, 1059, 1060, 1590, 14999, 15000):
        rows.clock.now = start_at + at
        seen.append(rows.paint()[0])
    assert seen == [0, 0, 1, 1, 0, 1, 0, 0]  # 14999 / 530 is 28: solid
    rows.clock.now = start_at
    rows.invalid.clear()
    answers = [rows.fire(530) for _ in range(3)]
    assert answers == [8, 8, 8] and rows.invalid == [(rows.win.addr, (0, 74, 375, 48))] * 3  # off, on, off
    rows.clock.now = start_at + 14990
    assert rows.fire(10) == 7


def test_the_blink_ends_with_the_screen_dark(fw, card, st):
    rows = Rows(fw, card, st, (b'blink 530',), {'select.png': png(12, 32, kind=6), 'select2.png': png(12, 32, kind=6)})
    g(fw, 'g_backlight_status', 0)
    assert rows.fire() == 7


@pytest.mark.parametrize('files, studio', [({'select.png': png(12, 32, kind=6)}, False),
                                           ({'select2.png': png(12, 32, kind=6)}, False), ({}, True)])
def test_a_blink_without_both_tiles_or_on_a_studio_file_does_nothing(fw, card, st, files, studio):
    rows = Rows(fw, card, st, (b'blink 530',), files, studio=studio)
    rows.clock.now += 530
    assert rows.ours() == [] and rows.paint() in ([], [0])


# The pick's two new files
@pytest.mark.hostile('theme_pictures.c:tp_read')
@pytest.mark.parametrize('name, w, h, read', [('motion.png', 256, 128, 1), ('motion.png', 257, 22, 0),
                                              ('motion.png', 22, 129, 0), ('select2.png', 3, 3, 1),
                                              ('select2.png', 2, 32, 0), ('select2.png', 12, 2, 0),
                                              ('select2.png', 129, 32, 0)])
def test_the_new_pictures_are_held_to_their_boxes(fw, card, st, world, name, w, h, read):
    np = Np(fw, card, st, world, (), files={'select.png': png(12, 32, kind=6), name: png(w, h, kind=6)})
    assert len(np.pics.loads) == 1 + read


@pytest.mark.hostile('theme_pictures.c:tp_read')
@pytest.mark.parametrize('name', ['motion.png', 'select2.png'])
@pytest.mark.parametrize('size, read', [(64 << 10, 1), ((64 << 10) + 1, 0)])
def test_the_new_pictures_are_at_most_64_kb(fw, card, st, world, name, size, read):
    data = png(3, 3, kind=6)
    np = Np(fw, card, st, world, (), files={name: data + b'\0' * (size - len(data))})
    assert len(np.pics.loads) == read


def test_a_pick_copied_without_the_new_files_stays_still(fw, card, st, world):
    """An older firmware's pick: theme.txt with the lines, no motion.png or select2.png copy. It paints as without
    them and starts no timer."""
    np = Np(fw, card, st, world, (*HUBS, b'blink 530'), files={'playing.png': png(300, 200, kind=6),
                                                                'select.png': png(12, 32, kind=6)})
    assert np.paint() == [] and np.timers() == []


def test_auto_switches_both_pictures_after_the_start_guard_without_decoding_again(fw, card, st, world):
    card.files[PAIR] = theme_file(b'name Night', b'base compact', b'pair pictures', b'color bg #121212')
    card.files.update({PAIR + '.' + name: data for name, data in NP_FILES.items()})
    np = Np(fw, card, st, world, (*HUBS, b'pair night', b'color bg #ffffff'), LIGHT=2)
    assert len(np.pics.loads) == 4
    fw.fn('card_theme_ran', None)()
    for hour, images in [(7, [0, 1, 1]), (19, [2, 3, 3]), (7, [0, 1, 1])]:
        fw.fn('light_apply', None, C.c_void_p)((C.c_int * 11)(0, 0, hour))
        np.paint()
        assert [image for image, _, _ in np.pics.draws] == images and len(np.pics.loads) == 4
