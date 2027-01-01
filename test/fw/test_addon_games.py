"""patch/addon.c and games.c: a card game's process and input (its keys, touches and wheel, Now Playing over it),
the sound it takes and gives back, its dim and volume, its idle end, and the card going away under it."""
import ctypes as C
import re

import pytest

import host
from conftest import O, Config, Game, block
from test_addon import APP_UID, DROP, SECRETS, SND, ap, card, names, owned, playing_source, scan, shelf, syscalls
from test_addon_stream import addon_poll
from test_headset import Hs  # each file keeps its own state's mirror
from test_netupdate import JOB_INSTALL, Sh  # test_netupdate.py keeps netupdate.c's App Store mirror

KEY_DOWN, KEY_UP, KEY_LONG = O['EVT_KEY_DOWN'], O['EVT_KEY_UP'], O['EVT_KEY_LONG']
RETURN, CENTRE = O['KEY_RETURN'], 218
SNAKE_SOCK = b'/tmp/q2-snake.input.sock'


class CardGame:
    """Card games as Library's Games runs them: fork, exec and waitpid stubbed, what reaches a game's input
    socket caught, toasts read, and the UI loop's addon_poll."""
    PID = 4242

    def __init__(self, fw, world=None, **games):
        self.fw = fw
        self.world = world or card(fw, **(games or {'snake': b'name=Snake\ngame=1\n'}))  # world: a Page's, for its screen rows
        self.sent, self.toasts, self.switched, self.status, self.exited = [], [], [], 0, False  # switched: game_with_view's
        fw.mock('fw_fork', lambda *_: self.PID)
        fw.mock('fw_socket', lambda *_: 9)
        fw.mock('fw_sendto', lambda sock, buf, n, flags, to, *_: self.sent.append((C.string_at(to + 2), C.string_at(buf, n))))
        fw.mock('fw_waitpid', self.waitpid)
        fw.mock('navigator_to_with_context', lambda path, info, *_: self.toasts.append(C.string_at(info + 8)))
        fw.fn('addon_games', C.c_int)()

    def waitpid(self, pid, status, options, *_):
        assert pid == self.PID and options == 1  # WNOHANG: the UI loop never waits for it
        if not self.exited:
            return 0
        C.c_int.from_address(status).value = self.status
        return pid

    def start(self, k=0):
        return self.fw.fn('addon_game_start', C.c_int, C.c_int)(k)

    def on(self):
        return self.fw.var('addon__gm', Game).pid

    def event(self, type, a, b=0):
        e = block(self.fw, size=0x40)
        C.c_int.from_address(e).value = type
        C.c_int.from_address(e + 0x18).value, C.c_int.from_address(e + 0x1c).value = a, b  # EVENT_KEY is EVENT_X
        return self.fw.fn('addon_game_input', C.c_int, C.c_void_p)(e)

    def key(self, type, code):
        return self.event(type, code)

    def touch(self, type, x, y):
        """A touch at the portrait panel's x, y."""
        return self.event(type, x, y)

    def poll(self, ms=16):
        addon_poll(self.fw, self.world, ms)

    def feed(self, path, body, ms=16):
        """path written as the game writes it, then a poll ms on."""
        self.world.files[path] = body
        self.poll(ms)

    def finish(self):
        """The game's process gone, then a poll."""
        self.exited = True
        self.poll()

    def kills(self):
        return self.world.of('chapter_kill')


SWITCH = b'name=Switch\ngame=1\naudio=2\n'
SOUND = b'/tmp/q2-switch.audio'
VIEW = b'/tmp/q2-switch.view'
QUIT = b'/tmp/q2-switch.quit'


def game_with_view(fw):
    g = CardGame(fw, switch=SWITCH + b'gameview=1\n')
    current = [1]
    names = [C.create_string_buffer(n) for n in (b'games_page', b'playing_page', b'home_page', b'playermore_page')]  # 4: a page over Now Playing
    fw.mock('window_manager_get_top_window', lambda *_: current[0])
    fw.mock('widget_get_prop_str', lambda w, key, default, *_: C.addressof(names[w - 1]) if C.string_at(key) == b'name' else default)
    fw.mock('navigator_window_is_exist', lambda name, *_: C.string_at(name) == b'playing_page' and current[0] in (2, 4))
    fw.var('g_backlight_status', C.c_ubyte).value = 1

    def switch(name, context, *_):  # each switch asked for is kept: its page and context
        g.switched.append((C.string_at(name), list((C.c_int * 4).from_address(context)) if context else None))
        current[0] = 2
        return 0
    fw.mock('navigator_switch_to_with_context', switch)
    fw.mock('navigator_back', lambda *_: current.__setitem__(0, 1) or 0)
    return g, current


def ringnav_key(fw, kind, code):
    event = block(fw, size=0x40)
    C.c_int.from_address(event).value = kind
    C.c_int.from_address(event + 0x18).value = code
    fw.fn('ringnav_input', C.c_int, C.c_void_p, C.c_void_p)(0, event)


@pytest.mark.parametrize('how', ['return', 'over', 'home', 'cancel', 'crash'])
def test_game_can_give_now_playing_the_screen_and_keys(fw, how):
    g, current = game_with_view(fw)
    g.world.files[VIEW] = b'open'
    g.world.files[QUIT] = b'off'
    assert g.start() == 1 and VIEW not in g.world.files and QUIT not in g.world.files
    playback = [171, 222, 223]
    for key in playback:
        assert g.key(KEY_DOWN, key) == 1 and g.key(KEY_UP, key) == 1
    assert [m for _, m in g.sent] == [f'k {edge} {key}'.encode() for key in playback for edge in ('d', 'u')]
    game_front = fw.fn('addon_game_front', C.c_int)
    assert game_front() == 1
    g.world.files[VIEW] = b'now\n'  # a line end allowed
    chowned = owned(fw)
    g.poll(500)
    assert g.world.files[VIEW] == b'open' and current[0] == 2
    assert chowned() == [VIEW]  # the game's to remove (sticky /tmp)
    assert g.on() == g.PID and game_front() == 0
    assert fw.var('wheel_raw', C.c_int).value == 0
    travel = fw.var('wheel_travel', C.c_int)
    travel.value = 7
    g.poll()
    assert travel.value == 7  # Now Playing's lyrics and Cover Flow take it
    assert fw.calls('reset_poweroptions_timer')[-1][1][:3] == (1, 0, 0)  # the screen and Auto power-off on their timers
    for key in playback:
        assert g.key(KEY_DOWN, key) == 0 and g.key(KEY_UP, key) == 0
    assert len(g.sent) == 6
    if how == 'return':  # Now Playing's own Return: stock's, and the page closes
        assert g.key(KEY_DOWN, RETURN) == 0 and g.key(KEY_UP, RETURN) == 0 and len(g.sent) == 6
        current[0] = 1
        fw.var('g_backlight_status', C.c_ubyte).value = 0
        g.poll()
        assert game_front() == 0  # dark: the first lit pass hands it back
        fw.var('g_backlight_status', C.c_ubyte).value = 1
        g.poll()
    elif how == 'over':  # a page over Now Playing keeps it, then its Back
        current[0] = 4
        g.poll()
        assert game_front() == 0 and g.world.files[VIEW] == b'open'
        current[0] = 1
        g.poll()
    elif how == 'home':  # Hold Return: Home from a page over Now Playing closes it and the games page
        assert g.key(KEY_DOWN, RETURN) == 0  # held as it closes
        current[0] = 3
        g.poll()
        assert g.key(KEY_DOWN, RETURN) == 0 and g.key(KEY_UP, RETURN) == 0 and len(g.sent) == 6  # stock's to its release
        assert g.key(KEY_DOWN, RETURN) == 1 and g.sent[-1][1] == b'k d 170'
        g.key(KEY_UP, RETURN)
    elif how == 'cancel':
        del g.world.files[VIEW]
        fw.var('g_backlight_status', C.c_ubyte).value = 0
        g.poll(500)
        assert game_front() == 0  # dark: in front, nothing would light it
        fw.var('g_backlight_status', C.c_ubyte).value = 1
        g.poll(500)
    else:
        g.finish()
    assert current[0] == (3 if how == 'home' else 1) and VIEW not in g.world.files
    assert game_front() == (how != 'crash') and fw.var('wheel_raw', C.c_int).value == (how != 'crash')
    if how != 'crash':
        fw.var('wheel_raw', C.c_int).value = 0  # lyric_poll's hand-back as Now Playing went
        g.poll()
        assert fw.var('wheel_raw', C.c_int).value == 1


def test_game_view_waits_for_the_game_to_give_back_the_audio(fw):
    g, current = game_with_view(fw)
    assert g.start() == 1
    g.world.files[SOUND] = b'game'
    g.feed(VIEW, b'now', 500)
    assert current[0] == 1 and g.world.files[VIEW] == b'now'
    g.feed(SOUND, b'music', 500)
    assert current[0] == 2 and g.world.files[VIEW] == b'open' and SOUND not in g.world.files


@pytest.mark.parametrize('code', [CENTRE, RETURN])
def test_a_key_held_into_now_playings_open_is_no_pages(fw, code):
    g, current = game_with_view(fw)
    assert g.start() == 1
    assert g.key(KEY_DOWN, code) == 1
    g.feed(VIEW, b'now', 500)
    assert current[0] == 2
    sent = len(g.sent)
    assert g.key(KEY_DOWN, code) == 1 and g.key(KEY_UP, code) == 1 and len(g.sent) == sent
    assert g.key(KEY_DOWN, code) == 0  # the next press is Now Playing's


def now_playing_opened(g, current):
    """A gameview game's .view asks for Now Playing: it opens over the game."""
    g.feed(VIEW, b'now', 500)
    assert current[0] == 2


def game_given_back(g, current):
    """Now Playing closed: the game in front again, a UI pass on."""
    current[0] = 1
    g.poll()


def test_a_key_held_into_now_playing_stays_eaten_when_the_game_ends_there(fw):
    """A key held into Now Playing's open is eaten to its release, the game's end on the way changing nothing: the
    page under the game never gets half a press."""
    g, current = game_with_view(fw)
    assert g.start() == 1 and g.key(KEY_DOWN, CENTRE) == 1
    now_playing_opened(g, current)
    g.finish()
    assert g.key(KEY_UP, CENTRE) == 1  # the held key's release: eaten
    assert g.key(KEY_DOWN, RETURN) == 0 and g.key(KEY_UP, RETURN) == 0  # Return is stock's again


def test_a_chord_held_into_now_playing_ends_no_game(fw):
    """Return and Centre held end a gameview game in front; held into Now Playing's open they are Now Playing's to
    their release, whatever time passes."""
    g, current = game_with_view(fw)
    assert g.start() == 1
    g.world.ms += 1
    g.key(KEY_DOWN, RETURN)
    g.key(KEY_DOWN, CENTRE)
    now_playing_opened(g, current)
    g.poll(1000)
    assert g.kills() == []


def test_after_an_eaten_release_the_chord_still_ends_the_game(fw):
    """A release eaten under Now Playing frees its button: back in front, the chord held ends the game."""
    g, current = game_with_view(fw)
    assert g.start() == 1
    g.world.ms = 1001  # odd, as held() starts it
    g.key(KEY_DOWN, RETURN)
    now_playing_opened(g, current)
    assert g.key(KEY_UP, RETURN) == 1  # eaten
    game_given_back(g, current)
    g.world.ms += 200
    g.key(KEY_DOWN, RETURN)
    g.key(KEY_DOWN, CENTRE)
    g.poll(1200)
    assert g.kills() == [(4242, 15)]


def test_play_pressed_with_the_chord_that_ended_the_game_still_down_is_only_the_game_s(fw):
    """Play is no part of the chord: pressed with both still down it is only the game's key, and Return let go (eaten)
    and pressed again is the game's."""
    g, _ = game_with_view(fw)
    assert g.start() == 1
    g.world.ms = 1001  # odd, as held() starts it
    g.key(KEY_DOWN, RETURN)
    g.key(KEY_DOWN, CENTRE)
    g.poll(1200)
    assert g.kills() == [(4242, 15)]
    assert g.key(KEY_DOWN, O['KEY_PLAY']) == 1 and g.key(KEY_UP, O['KEY_PLAY']) == 1
    assert (b'/tmp/q2-switch.input.sock', b'k d %d' % O['KEY_PLAY']) in g.sent
    assert g.key(KEY_UP, RETURN) == 1  # eaten, to its release
    g.poll(1200)
    n = len(g.sent)
    assert g.key(KEY_DOWN, RETURN) == 1 and g.sent[n:] == [(b'/tmp/q2-switch.input.sock', b'k d %d' % RETURN)]


def test_a_touch_and_a_key_on_now_playing_are_each_their_own(fw):
    """A touch carries its x where a key's code sits: one on Now Playing (stock's) is no Centre press of stock's, so a
    Centre press once the game is back in front is the game's; and a key pressed on Now Playing is no touch, so a touch
    back in front is the game's too."""
    g, current = game_with_view(fw)
    assert g.start() == 1
    now_playing_opened(g, current)
    sent = list(g.sent)
    assert g.touch(0xff, 218, 100) == 0 and g.touch(0x103, 218, 100) == 0 and g.sent == sent  # 218: Centre's code
    game_given_back(g, current)
    assert g.key(KEY_DOWN, CENTRE) == 1 and g.sent[-1] == (b'/tmp/q2-switch.input.sock', b'k d 218')
    g.key(KEY_UP, CENTRE)
    now_playing_opened(g, current)
    g.key(KEY_DOWN, CENTRE)
    g.key(KEY_UP, CENTRE)
    game_given_back(g, current)
    assert g.touch(0xff, 218, 100) == 1 and g.sent[-1][1].startswith(b't d ')


def test_a_touch_while_a_key_pressed_on_now_playing_is_still_down_is_the_game_s(fw):
    """A key pressed on Now Playing stays stock's to its release, the game in front again or not; a touch meanwhile is
    no key, wherever its x falls (EVENT_KEY is EVENT_X): back in front, it is the game's."""
    g, current = game_with_view(fw)
    assert g.start() == 1
    now_playing_opened(g, current)
    assert g.key(KEY_DOWN, CENTRE) == 0  # Now Playing's, to its release
    game_given_back(g, current)
    n = len(g.sent)
    assert g.touch(0xff, CENTRE, 100) == 1 and g.touch(0x103, CENTRE, 100) == 1
    sock = b'/tmp/q2-switch.input.sock'
    assert g.sent[n:] == [(sock, b't d 100 %d' % (319 - CENTRE)), (sock, b't u 100 %d' % (319 - CENTRE))]
    assert g.key(KEY_UP, CENTRE) == 0


def test_a_key_held_across_two_opens_of_now_playing_stays_eaten(fw):
    g, current = game_with_view(fw)
    assert g.start() == 1 and g.key(KEY_DOWN, CENTRE) == 1
    now_playing_opened(g, current)
    game_given_back(g, current)
    now_playing_opened(g, current)
    assert g.key(KEY_UP, CENTRE) == 1


def test_return_held_s_release_while_the_game_ends_is_eaten_and_the_next_press_is_stock_s(fw):
    """The hold that ended a game is eaten to its release; once the game has gone, the next press is stock's, not
    eaten again at each pass of its end."""
    g = CardGame(fw)
    held(g)
    assert g.key(KEY_UP, RETURN) == 1
    g.poll()  # still ending
    g.finish()
    assert g.key(KEY_DOWN, RETURN) == 0


@pytest.mark.parametrize('off', [False, True])
def test_game_force_close_uses_both_buttons_and_can_be_disabled(fw, off):
    g, _ = game_with_view(fw)
    assert g.start() == 1

    def key(kind, code):
        ringnav_key(fw, kind, code)

    g.world.ms += 1
    key(KEY_DOWN, RETURN)
    g.poll(1800)
    assert not g.kills() and g.sent[-1][1] == b'k d 170'
    key(KEY_UP, RETURN)
    g.world.ms += 200  # past a hold's ghost
    key(KEY_DOWN, RETURN)
    key(KEY_DOWN, CENTRE)
    assert g.sent[-1][1] == b'k d 218'  # the stock Centre chord filter wasn't run
    g.poll(1199)
    assert not g.kills()
    if off:
        g.world.files[QUIT] = b'off'  # made in the hold's last pass, it still counts
    g.poll(1)
    assert g.kills() == ([] if off else [(4242, 15)])
    if not off:
        g.finish()
        assert g.key(KEY_UP, RETURN) == g.key(KEY_UP, CENTRE) == 1


@pytest.mark.parametrize('view', [False, True])
def test_a_hold_let_go_before_its_time_ends_nothing(fw, view):
    """Return held GAME_HOLD_MS ends a game, Return and Centre GAME_CHORD_MS a gameview game: let go sooner, it
    plays on."""
    g = game_with_view(fw)[0] if view else CardGame(fw)
    assert g.start() == 1
    g.world.ms = 1001  # an odd ms: the press is stamped as it is (| 1), as held() does
    g.key(KEY_DOWN, RETURN)
    if view:
        g.key(KEY_DOWN, CENTRE)
    g.poll(600 if view else 300)
    g.key(KEY_UP, CENTRE if view else RETURN)
    g.poll(1000)
    assert not g.kills()


@pytest.mark.parametrize('view', [False, True])
def test_a_hold_runs_through_its_repeats(fw, view):
    """A held key repeats as more presses; none starts its hold again."""
    g = game_with_view(fw)[0] if view else CardGame(fw)
    assert g.start() == 1
    g.world.ms = 1001  # an odd ms: the press is stamped as it is (| 1), as held() does
    keys = (RETURN, CENTRE) if view else (RETURN,)
    for key in keys:
        g.key(KEY_DOWN, key)
    for _ in range(11 if view else 6):
        g.poll(100)
        for key in keys:
            g.key(KEY_DOWN, key)
        assert not g.kills()
    g.poll(100)
    assert g.kills() == [(4242, 15)]


def test_keys_pressed_on_now_playing_are_its_to_their_releases(fw):
    """Every key pressed while Now Playing is over the game is Now Playing's until it is let go, the game in front
    again or not. It pins addon_game_input's own answer: the input gates before it are not run here."""
    g, current = game_with_view(fw)
    assert g.start() == 1
    g.feed(VIEW, b'now', 500)
    sent = len(g.sent)
    assert g.key(KEY_DOWN, RETURN) == g.key(KEY_UP, RETURN) == 0
    assert g.key(KEY_DOWN, CENTRE) == g.key(KEY_DOWN, RETURN) == 0
    current[0] = 1
    g.poll()
    assert fw.fn('addon_game_front', C.c_int)() == 1
    assert g.key(KEY_UP, CENTRE) == g.key(KEY_UP, RETURN) == 0 and len(g.sent) == sent
    assert g.key(KEY_DOWN, CENTRE) == g.key(KEY_UP, CENTRE) == 1 and len(g.sent) == sent + 2


def test_a_gameview_game_keeps_returns_ghost_filter(fw):
    g, _ = game_with_view(fw)
    assert g.start() == 1
    g.world.ms += 1
    ringnav_key(fw, KEY_DOWN, RETURN)
    g.world.ms += 800
    ringnav_key(fw, KEY_UP, RETURN)
    g.world.ms += 100
    sent = len(g.sent)
    ringnav_key(fw, KEY_DOWN, RETURN)
    assert len(g.sent) == sent  # the hold's ghost, dropped as for any game


@pytest.mark.parametrize('view', [True, False])  # the same app with gameview=1, and without
def test_a_view_game_s_view_and_quit_files_go_at_its_end(fw, view):
    """A gameview game's two files are removed as it ends; a game without gameview=1 has none of its own, and files of
    those names are left."""
    g = game_with_view(fw)[0] if view else CardGame(fw, switch=SWITCH)
    assert g.start() == 1
    g.world.files[VIEW], g.world.files[QUIT] = b'later', b''
    g.finish()
    assert g.on() == 0 and (VIEW in g.world.files, QUIT in g.world.files) == (not view, not view)


def test_a_game_without_gameview_leaves_files_named_view_and_quit_at_its_start(fw):
    """As at its end: a game without gameview=1 has no .view or .quit of its own, so its start removes neither."""
    g = CardGame(fw, switch=SWITCH)
    g.world.files[VIEW], g.world.files[QUIT] = b'now', b''
    assert g.start() == 1 and g.world.files[VIEW] == b'now' and g.world.files[QUIT] == b''


def test_a_game_without_gameview_never_has_its_view_file_read(fw):
    """Only a gameview=1 game's .view is read: a file of that name beside another game is left, and Now Playing stays
    shut."""
    g = CardGame(fw)
    assert g.start() == 1
    g.world.files[b'/tmp/q2-snake.view'] = b'now'
    opened = []
    fw.mock('fw_fopen', lambda path, mode, *_: opened.append(C.string_at(path)) or 0)
    g.poll(500)
    g.poll(500)
    assert b'/tmp/q2-snake.view' not in opened and g.world.files[b'/tmp/q2-snake.view'] == b'now'
    assert not fw.calls('navigator_switch_to_with_context')


def test_a_dimmed_game_s_view_is_read_every_half_second_only(fw):
    """Dimmed, game_files runs every pass for the dim file, but the view is still read every ADDON_POLL_MS."""
    g, current = game_with_view(fw)  # its panel is on (g_backlight_status 1), so the dim file dims it
    assert g.start() == 1
    g.feed(b'/tmp/q2-switch.dim', b'', 500)
    g.world.files[VIEW] = b'now'
    for _ in range(3):
        g.poll(16)
    assert current[0] == 1 and not g.switched
    g.poll(500)
    assert current[0] == 2


def test_a_game_s_sound_request_waits_while_now_playing_is_over_it(fw):
    """A sound request made under Now Playing waits: the game takes no sound and stock's player is left alone."""
    g, current = game_with_view(fw)
    assert g.start() == 1
    g.feed(VIEW, b'now', 500)
    assert current[0] == 2
    g.feed(SOUND, b'game', 500)
    assert fw.var('addon__gm', Game).audio == 0 and g.world.files[SOUND] == b'game'
    assert not fw.calls('player_stop') and not fw.calls('player_save_stop')


def test_a_centre_dropped_on_now_playing_stays_dropped_after_the_hand_back(fw):
    g, current = game_with_view(fw)
    assert g.start() == 1
    g.feed(VIEW, b'now', 500)
    sent = len(g.sent)
    g.world.ms += 1
    ringnav_key(fw, KEY_DOWN, RETURN)
    g.world.ms += 100
    ringnav_key(fw, KEY_DOWN, CENTRE)  # with an edge key: chord_gate's
    current[0] = 3  # Hold Return: Home
    g.poll()
    ringnav_key(fw, KEY_DOWN, CENTRE)  # its repeat
    ringnav_key(fw, KEY_UP, CENTRE)
    assert fw.fn('addon_game_front', C.c_int)() == 1 and len(g.sent) == sent


@pytest.mark.parametrize('under', [False, True], ids=['in front', 'under now playing'])
def test_a_gameview_game_s_centre_with_return_held_skips_the_rim_s_drop_only_in_front(fw, under):
    """chord_gate drops a Centre pressed within its window of Return's edge, except for a gameview game in front
    (addon_game_keys): there the game gets it; under Now Playing the drop holds, and stock never sees that Centre."""
    g, current = game_with_view(fw)
    assert g.start() == 1
    if under:
        g.feed(VIEW, b'now', 500)
        assert current[0] == 2
    codes = []
    fw.mock('stock_input_trampoline', lambda ctx, e, *_: codes.append(C.c_int.from_address(e + 0x18).value) or 0)
    sent = len(g.sent)
    g.world.ms += 1
    ringnav_key(fw, KEY_DOWN, RETURN)
    g.world.ms += 100
    ringnav_key(fw, KEY_DOWN, CENTRE)  # with an edge key: chord_gate's window
    centre = (b'/tmp/q2-switch.input.sock', b'k d %d' % CENTRE)
    assert (centre in g.sent[sent:], CENTRE in codes) == ((False, False) if under else (True, False))


def test_a_game_without_gameview_keeps_the_rim_s_drop_of_a_centre_pressed_with_return(fw):
    """Only a gameview game in front skips chord_gate's drop (addon_game_keys), and an eaten Centre: another game in
    front gets no Centre pressed within the window of Return's edge, nor its release, as no page does."""
    g = CardGame(fw)
    fw.var('g_backlight_status', C.c_ubyte).value = 1
    assert g.start() == 1
    g.world.ms += 1
    ringnav_key(fw, KEY_DOWN, RETURN)
    g.world.ms += 100
    ringnav_key(fw, KEY_DOWN, CENTRE)  # with an edge key: chord_gate's window
    ringnav_key(fw, KEY_UP, CENTRE)
    assert g.sent == [(SNAKE_SOCK, b'k d %d' % RETURN)]


def test_an_eaten_centre_pressed_with_return_held_is_eaten_once_and_the_next_press_is_stock_s(fw):
    """A Centre down at a game's end whose release was lost is eaten once more, to its release, Return held:
    chord_gate lets that press through to be eaten (addon_game_keys), so its release clears the eat and the press after
    it is stock's."""
    g = CardGame(fw)
    fw.var('g_backlight_status', C.c_ubyte).value = 1
    assert g.start() == 1
    g.world.ms += 1
    ringnav_key(fw, KEY_DOWN, CENTRE)  # the game's; its release lost
    g.finish()
    codes = []
    fw.mock('stock_input_trampoline', lambda ctx, e, *_: codes.append(C.c_int.from_address(e + 0x18).value) or 0)
    g.world.ms += 1000
    ringnav_key(fw, KEY_DOWN, RETURN)
    g.world.ms += 100
    ringnav_key(fw, KEY_DOWN, CENTRE)  # with an edge key: chord_gate's window
    ringnav_key(fw, KEY_UP, CENTRE)
    ringnav_key(fw, KEY_UP, RETURN)
    g.world.ms += 1000
    ringnav_key(fw, KEY_DOWN, CENTRE)
    assert codes == [RETURN, RETURN, CENTRE]


def test_now_playing_over_a_game_is_no_idle_and_its_back_restarts_the_count(fw):
    g, current = game_with_view(fw)
    assert g.start() == 1
    g.feed(VIEW, b'now', 500)
    g.poll(130000)
    assert not g.kills()
    current[0] = 1
    g.poll()
    assert not g.kills()


def test_a_return_held_on_now_playing_as_the_game_ends_is_not_the_next_games(fw):
    g, _ = game_with_view(fw)
    assert g.start() == 1
    g.feed(VIEW, b'now', 500)
    assert g.key(KEY_DOWN, RETURN) == 0
    g.finish()
    g.exited = False
    assert g.start() == 1 and g.key(KEY_DOWN, RETURN) == 1


@pytest.mark.parametrize('asked', [b'now', b'now\r\n'])  # a Windows line end allowed too
def test_a_view_is_answered_through_its_tmp_file_and_stays_up_while_its_file_is_there(fw, asked):
    """The answer is written whole to <file>.tmp beside the file and renamed over it, and the window manager repainted
    over what the game drew. Now Playing then stays up while the file is there, and "now" written again under it opens
    nothing more."""
    g, current = game_with_view(fw)
    fw.mock('window_manager', lambda *_: 0x9000)
    assert g.start() == 1
    g.feed(VIEW, asked, 500)
    assert g.world.files[VIEW] == b'open' and current[0] == 2 and [old for old, new in g.world.of('rename') if new == VIEW] == [VIEW + b'.tmp']
    assert [a[0] for _, a in fw.calls('widget_invalidate_force')] == [0x9000]
    g.poll(500)
    g.poll(500)
    assert fw.fn('addon_game_front', C.c_int)() == 0 and len(g.switched) == 1
    g.feed(VIEW, b'now', 500)
    assert len(g.switched) == 1 and g.world.files[VIEW] == b'now'


def test_a_view_answer_that_can_t_be_written_opens_nothing(fw):
    g, current = game_with_view(fw)
    assert g.start() == 1
    g.world.fail_write = lambda name: name == VIEW + b'.tmp'
    g.feed(VIEW, b'now', 500)
    assert fw.fn('addon_game_front', C.c_int)() == 1 and g.switched == [] and current[0] == 1


def switched(fw, playing=2):
    """An audio=2 game running over local music that plays (2), is paused (3) or stopped (1)."""
    g = CardGame(fw, switch=SWITCH)
    fw.mock('mclGetPlayStatus', lambda *_: playing)
    fw.mock('check_forbid_play_no_headset', lambda *_: 0)
    g.world.files[SOUND] = b'game\n'  # an earlier run's
    assert g.start() == 1
    return g, fw.var('addon__gm', Game)


def test_a_game_that_can_switch_the_sound_starts_without_it_the_music_left_playing(fw):
    g, gm = switched(fw)
    assert (gm.audio, gm.swap) == (0, 1) and SOUND not in g.world.files
    assert not fw.calls('player_stop') and not fw.calls('player_save_stop') and not fw.calls('mclSetMute')
    assert g.key(KEY_DOWN, O['KEY_PLAY']) == 0  # the music's key, as under any game without the sound
    g.poll(499)
    assert not fw.calls('player_save_stop')


TAKE_STOPS = ('player_save_stop', 'player_stop', 'mclOrderStop')


@pytest.mark.parametrize('playing, stop, resumed', [(2, 'player_save_stop', [(0,)]), (3, 'player_save_stop', [(1,)]),
                                                    (1, 'mclOrderStop', [])])
def test_a_game_takes_the_sound_and_gives_it_back_the_music_where_it_was(fw, playing, stop, resumed):
    """Stopped, as after a queue's natural end that left hciplayer's PCM open, mcl-orderstop closes it: stock's stop
    sends hciplayer nothing then."""
    g, gm = switched(fw, playing)
    g.feed(SOUND, b'game', 500)
    assert gm.audio == 1 and [n for n in TAKE_STOPS for _ in fw.calls(n)] == [stop]
    kept = stop == 'player_save_stop'
    assert g.world.files[SOUND] == b'plughw:0,0\n' and fw.calls('mclSetMute')  # the jack readied, dac_take
    assert g.key(KEY_DOWN, O['KEY_PLAY']) == 1 and g.sent[-1] == (b'/tmp/q2-switch.input.sock', b'k d %d' % O['KEY_PLAY'])
    g.poll(500)
    assert len(fw.calls('player_save_stop')) == kept and g.world.files[SOUND] == b'plughw:0,0\n'  # its answer, left
    g.feed(SOUND, b'music\n', 500)
    assert gm.audio == 0 and SOUND not in g.world.files
    assert [a[:1] for _, a in fw.calls('player_save_start')] == resumed
    assert g.key(KEY_DOWN, O['KEY_PLAY']) == 0


def test_a_switching_game_that_never_took_the_sound_leaves_paused_music_paused_at_its_end(fw):
    """Only a game that has the sound gives it back (sound_back): music paused under one that never took it stays
    paused, not stopped."""
    g, gm = switched(fw, 3)
    assert gm.audio == 0
    g.status, g.exited = 0, True
    g.poll()
    assert not fw.calls('player_stop') and not fw.calls('player_save_start') and not fw.calls('mclSetSavePlayStatus')


def test_a_game_that_ends_with_the_sound_gives_it_back(fw):
    g, gm = switched(fw, 3)
    g.feed(SOUND, b'game\n', 500)
    g.status, g.exited = 11, True  # SIGSEGV
    g.poll()
    assert (gm.pid, gm.audio) == (0, 0) and [a[:1] for _, a in fw.calls('player_save_start')] == [(1,)]


class Reaped:
    """A game under USB storage's wait (addon_card_away): sleep_ms moves the clock, and the game goes after `goes` sleeps,
    None never. Its end is waitpid's once, as the kernel's: asked again, -1."""
    def __init__(self, fw, g, goes):
        self.sleeps, self.pid = 0, g.PID

        def sleep(ms, *_):
            g.world.ms += ms
            self.sleeps += 1

        def waitpid(pid, status, options, *_):
            assert pid == g.PID and options == 1  # WNOHANG
            if goes is None or self.sleeps < goes:
                return 0
            pid, self.pid = self.pid, -1
            if pid > 0:  # -1, no child left, writes no status
                C.c_int.from_address(status).value = g.status
            return pid
        fw.mock('sleep_ms', sleep)
        fw.mock('fw_waitpid', waitpid)
        fw.fn('addon_card_away', None)()


@pytest.mark.parametrize('app', [0, 1], ids=['alone', 'an app too'])
def test_the_card_going_away_ends_a_game_and_waits_for_it(fw, app):
    """A game runs from the card and saves there: it is gone before stock unmounts for USB storage."""
    g = CardGame(fw)
    assert g.start() == 1
    if app:  # its loop outlasts the wait: the game's end alone doesn't stop it
        g.world.files[b'/tmp/q2-a'] = b'1234'
        a = ap(fw)
        a.a[a.n].pid, a.n = b'/tmp/q2-a', a.n + 1
    r = Reaped(fw, g, 4)
    assert g.kills() == [(g.PID, 15)] and r.sleeps == (60 if app else 4)
    g.poll()
    assert g.on() == 0 and not g.toasts and g.kills() == [(g.PID, 15)]


def test_a_game_that_couldn_t_start_is_told_after_usb_storage_s_wait_saw_it_end(fw):
    g = CardGame(fw)
    assert g.start() == 1
    g.status = 127 << 8  # its exec failed: the wait takes the status, game_poll's own waitpid gets none
    Reaped(fw, g, 1)
    g.poll()
    assert g.on() == 0 and g.toasts == [b"It couldn't start"]
    fw.mock('fw_waitpid', lambda *_: -1)  # the next run ends with no status to read
    assert g.start() == 1
    g.poll()
    assert g.on() == 0 and len(g.toasts) == 1  # and isn't told the last one's


def test_a_game_still_there_when_usb_storage_s_wait_ends_is_killed(fw):
    g = CardGame(fw)
    assert g.start() == 1
    assert Reaped(fw, g, None).sleeps == 60 and g.kills() == [(g.PID, 15), (g.PID, 9)]


def test_usb_dac_mode_leaves_a_game_running(fw):
    g = CardGame(fw)
    assert g.start() == 1
    fw.var('g_usbmode', C.c_ubyte).value = 1  # the card stays mounted
    assert Reaped(fw, g, None).sleeps == 0 and not g.kills() and g.on() == g.PID


@pytest.mark.parametrize('playing', [2, 3])
def test_a_game_ended_for_usb_storage_starts_no_song_from_the_card(fw, playing):
    g, gm = switched(fw, playing)
    g.feed(SOUND, b'game', 500)
    assert (gm.audio, gm.back) == (1, playing)
    Reaped(fw, g, 1)
    g.poll()
    assert (gm.pid, gm.audio) == (0, 0) and not fw.calls('player_save_start')


def played_at(fw, sec):
    def time(at, total, *_):
        C.c_int.from_address(at).value, C.c_int.from_address(total).value = sec, 300
        return 0
    fw.mock('mclGetPlayTime', time)


@pytest.mark.parametrize('how', ['music', 'end', 'crash'])
def test_an_output_change_under_the_game_still_leaves_the_music_to_resume(fw, how):
    """A jack, USB or Bluetooth change under the game runs stock's player_save_stop and player_save_start on the
    stopped player: the start is refused and stock's mclSetSavePlayStatus(1) would leave player_save_start nothing."""
    g, gm = switched(fw, 2)
    played_at(fw, 95)
    g.feed(SOUND, b'game\n', 500)
    fw.mock('mclGetSavePlayStatus', lambda *_: 1)  # what the output change left
    fw.mock('mclGetPlayStatus', lambda *_: 3)  # its refused start, paused on nothing
    if how == 'music':
        g.feed(SOUND, b'music\n', 500)
    else:
        g.status, g.exited = (0 if how == 'end' else 11), True
        g.poll()
    order = [(n, a[:1]) for n, a in fw.calls() if n in ('mclSetSavePlayStatus', 'mclSetStartSeekTime', 'player_save_start', 'player_stop')]
    assert order == [('mclSetSavePlayStatus', (2,)), ('mclSetStartSeekTime', (95,)), ('player_save_start', (0,))]


def test_the_game_has_the_sound_through_the_take(fw):
    """player_save_stop sleeps 0.4 s: an A2DP link coming up meanwhile must find the sound the game's."""
    g, gm = switched(fw)
    seen = []
    fw.mock('player_save_stop', lambda *_: seen.append(fw.fn('addon_game_audio', C.c_int)()) or 0)
    g.feed(SOUND, b'game\n', 500)
    assert seen == [1]


@pytest.mark.parametrize('how', ['a game with the sound starts', 'a running game takes it'])
def test_the_sound_going_to_a_game_pauses_a_source_and_is_a_manual_change(fw, how):
    """A playing source app is told to pause as before any local start (source_yield), and the headset counts a manual
    change (headset_manual)."""
    if how == 'a game with the sound starts':
        g = CardGame(fw, snake=b'name=Snake\ngame=1\naudio=1\n')
    else:
        g, _ = switched(fw)
    src, ears = playing_source(fw), fw.var('headset__hs', Hs)
    fw.mock('sleep_ms', lambda ms, *_: setattr(g.world, 'ms', g.world.ms + ms))  # no state file: the source reads as not playing, so source_yield returns after one 20 ms sleep
    epoch = ears.epoch
    if how == 'a game with the sound starts':
        assert g.start() == 1
    else:
        g.feed(SOUND, b'game', 500)
    assert fw.fn('addon_game_audio', C.c_int)() == 1
    assert src.local == 1 and (b'/tmp/q2-x.sock', b's') in g.sent and ears.epoch > epoch


@pytest.mark.parametrize('status, stop', [(2, 'player_stop'), (3, 'player_stop'), (1, 'mclOrderStop')])
def test_a_game_with_the_sound_starts_with_hciplayer_off_the_pcm_whatever_the_music_did(fw, status, stop):
    """Stopped, as after a queue's natural end that left hciplayer's PCM open, mcl-orderstop closes it before the fork:
    stock's stop sends hciplayer nothing then."""
    g = CardGame(fw, snake=b'name=Snake\ngame=1\naudio=1\n')
    fw.mock('mclGetPlayStatus', lambda *_: status)
    assert g.start() == 1
    order = [n for n, _ in fw.calls()]
    assert [n for n in order if n in TAKE_STOPS] == [stop] and order.index(stop) < order.index('fw_fork')


def test_a_game_taking_the_sound_over_bluetooth_is_told_the_device_and_its_volume_and_the_dac_is_left(fw):
    """The 40 is g_volume as it stands: with no Bluetooth volume sync, headset_gain gives it as is."""
    g, gm = switched(fw)
    fw.mock('mclGetOutputWay', lambda *_: 1)
    fw.var('g_volume', C.c_ubyte).value = 40
    g.feed(SOUND, b'game', 500)
    assert g.world.files[SOUND] == b'plug:bluealsa 40\n' and not fw.calls('mclSetMute')  # no DAC to ready: that is the jack's


def test_a_game_gives_now_playing_the_screen_the_way_stock_s_own_button_opens_it(fw):
    """playback_np opens Now Playing with the context stock's own button gives it (on_backplay_click, 0x4f2514). The
    game's switch and playback_np's, seen through the same stand-in, are the same page with the same context."""
    g, current = game_with_view(fw)
    assert g.start() == 1
    g.feed(VIEW, b'now', 500)
    fw.fn('playback_np', None)()
    assert g.switched == [(b'playing_page', [0, 0, 0xff, 2])] * 2


def test_centre_and_return_together_over_now_playing_leave_the_game_behind_its_keys(fw):
    g, current = game_with_view(fw)
    assert g.start() == 1
    now_playing_opened(g, current)
    Config(fw, CENTRERETURN=14)
    window = C.create_string_buffer(b'window')
    fw.mock('widget_get_type', lambda *_: C.addressof(window))
    for kind, code in (KEY_DOWN, CENTRE), (KEY_DOWN, RETURN), (KEY_UP, CENTRE), (KEY_UP, RETURN):
        g.world.ms += 40
        ringnav_key(fw, kind, code)
    game_given_back(g, current)
    sent = len(g.sent)
    assert g.key(KEY_DOWN, CENTRE) == 1 and g.sent[sent:][0][1] == b'k d 218'


def test_a_dimmed_game_reads_its_sound_request_every_500_ms_still(fw):
    g, gm = switched(fw)
    fw.var('g_backlight_status', C.c_ubyte).value = 1
    g.feed(b'/tmp/q2-switch.dim', b'1', 500)
    opened = []
    real = g.world.fopen
    fw.mock('fw_fopen', lambda path, mode, *_: opened.append(C.string_at(path)) or real(path, mode))
    for _ in range(10):
        g.poll(16)
    assert opened.count(SOUND) == 0
    g.poll(340)
    assert opened.count(SOUND) == 1


def test_music_asked_with_no_take_leaves_a_paused_queue_alone(fw):
    g, gm = switched(fw, 3)
    g.feed(SOUND, b'music\n', 500)
    assert not fw.calls('player_stop') and not fw.calls('player_save_start') and SOUND not in g.world.files


def test_nothing_to_resume_clears_a_pause_stuck_on_nothing(fw):
    g, gm = switched(fw, 1)
    g.feed(SOUND, b'game\n', 500)
    fw.mock('mclGetPlayStatus', lambda *_: 3)
    g.feed(SOUND, b'music\n', 500)
    assert len(fw.calls('mclOrderStop')) == len(fw.calls('player_stop')) == 1  # the take's, then the stuck pause's
    assert not fw.calls('player_save_start')


def test_a_second_game_request_answers_without_readying_the_jack_again(fw):
    g, gm = switched(fw)
    g.feed(SOUND, b'game\n', 500)
    mutes = len(fw.calls('mclSetMute'))
    g.feed(SOUND, b'game\n', 500)
    assert len(fw.calls('mclSetMute')) == mutes and len(fw.calls('player_save_stop')) == 1
    assert g.world.files[SOUND] == b'plughw:0,0\n'


@pytest.mark.parametrize('was, jack', [(2, 0), (2, 1), (3, 0), (3, 1)])
def test_a_game_gets_the_jack_back_once_before_its_volume_and_sound_replies(fw, was, jack):
    # Stock switches from Bluetooth to wired with the DAC off. On USB unplug with the player
    # stopped even the way stays at USB until config_outputchannel runs.
    out, way = fw.var('g_headset_output', C.c_ubyte), C.c_int(was - 1)
    out.value = was
    fw.var('g_volume', C.c_ubyte).value = 40
    fw.mock('mclGetOutputWay', lambda *_: way.value)
    fw.mock('config_outputchannel', lambda *_: setattr(way, 'value', 0))
    g, _ = switched(fw)
    g.feed(SOUND, b'game', 500)
    g.poll()  # record the starting volume and output
    assert not fw.calls('config_outputchannel')
    out.value = jack
    if was == 2:
        way.value = 0
    g.feed(SOUND, b'game', 500)
    assert g.sent == [(b'/tmp/q2-switch.input.sock', b'v 40')]
    assert g.world.files[SOUND] == b'plughw:0,0\n'
    assert [a[:2] for _, a in fw.calls('config_outputchannel')] == [(jack, 2)]
    g.feed(SOUND, b'game', 500)
    assert len(fw.calls('config_outputchannel')) == 1


def test_a_game_owning_audio_from_launch_only_readies_the_jack_on_return_from_bluetooth_or_usb(fw):
    out = fw.var('g_headset_output', C.c_ubyte)
    out.value = 2
    fw.mock('mclGetOutputWay', lambda *_: max(0, out.value - 1))
    g = CardGame(fw, snake=b'name=Snake\ngame=1\naudio=1\n')
    assert g.start() == 1
    for output in (0, 1, 0, 2, 3, 1):  # Bluetooth drops before the first poll
        out.value = output
        g.poll()
    assert [a[:2] for _, a in fw.calls('config_outputchannel')] == [(0, 2), (1, 2)]


def test_a_game_leaves_a_return_to_the_jack_to_stock_until_it_takes_the_sound(fw):
    out = fw.var('g_headset_output', C.c_ubyte)
    out.value = 2
    g, _ = switched(fw)
    out.value = 0
    g.poll()
    assert not fw.calls('config_outputchannel')
    g.feed(SOUND, b'game', 500)
    g.poll()
    assert [a[:2] for _, a in fw.calls('config_outputchannel')] == [(0, 2)]


def test_headphones_required_is_left_to_stock_s_resume(fw):
    """player_save_start pauses the queue itself without an output; check_forbid_play_no_headset would open
    stock's no-headset page under the game."""
    g, gm = switched(fw)
    fw.mock('check_forbid_play_no_headset', lambda *_: 1)
    g.feed(SOUND, b'game\n', 500)
    g.feed(SOUND, b'music\n', 500)
    assert not fw.calls('check_forbid_play_no_headset') and [a[:1] for _, a in fw.calls('player_save_start')] == [(0,)]


@pytest.mark.parametrize('text, takes', [(b'game', 1), (b'game\r\n', 1), (b'Game\n', 0), (b'gam', 0), (b'game now\n', 0),
                                         (b'plughw:0,0\n', 0), (b'', 0), (b'music\n', 0)])
def test_the_sound_s_request(fw, text, takes):
    g, gm = switched(fw)
    g.world.files[SOUND] = text
    chowned = owned(fw)
    g.poll(500)
    assert gm.audio == takes and len(fw.calls('player_save_stop')) == takes
    assert (SOUND in g.world.files) == (text != b'music\n')
    assert chowned() == [SOUND] * takes  # the answer: the game's to replace
    assert [old for old, new in g.world.of('rename') if new == SOUND] == [SOUND + b'.tmp'] * takes  # written whole beside it, then put in place


@pytest.mark.parametrize('manifest', [b'name=Snake\ngame=1\n', b'name=Snake\ngame=1\naudio=1\n', b'name=Snake\ngame=1\naudio=3\n'])
def test_a_game_without_audio_2_never_reads_the_sound_s_file(fw, manifest):
    g = CardGame(fw, snake=manifest)
    g.world.files[b'/tmp/q2-snake.audio'] = b'game\n'
    assert g.start() == 1
    opened = []
    fw.mock('fw_fopen', lambda path, mode, *_: opened.append(C.string_at(path)) or 0)
    g.poll(500)
    assert b'/tmp/q2-snake.audio' not in opened and b'/tmp/q2-snake.audio' in g.world.files
    assert fw.var('addon__gm', Game).audio == (manifest.endswith(b'audio=1\n'))


DIM = b'/tmp/q2-snake.dim'


def dimmable(fw, lightness=40, lit=1):
    g = CardGame(fw)
    fw.var('g_backlight_status', C.c_ubyte).value = lit
    fw.var('g_lightness', C.c_ubyte).value = lightness
    g.world.files[DIM] = b''  # an earlier run's
    assert g.start() == 1 and DIM not in g.world.files
    return g


def backlight(fw):
    return [a[0] for _, a in fw.calls('toolSetBackLight')]


def test_the_screen_timeout_leaves_a_games_dim_request_alone_behind_now_playing(fw):
    g = dimmable(fw)
    g.feed(DIM, b'1', 500)
    fw.var('addon__gm', Game).native = 1
    seconds = fw.var('fw_ctx_g_backlight_time', C.c_int)
    poll = fw.fn('dim_poll', None)
    seconds.value = 3
    poll()
    seconds.value = 30
    poll()
    assert backlight(fw) == [1]


def test_a_game_dims_the_panel_and_brings_it_back_the_setting_untouched(fw):
    g = dimmable(fw)
    g.feed(DIM, b'1', 499)
    assert backlight(fw) == []  # looked at every ADDON_POLL_MS
    g.poll(1)
    assert backlight(fw) == [1] and fw.var('addon__gm', Game).dim == 1
    g.poll()
    assert backlight(fw) == [1]
    del g.world.files[DIM]
    g.poll()  # every pass while dimmed
    assert backlight(fw) == [1, 41] and fw.var('g_lightness', C.c_ubyte).value == 40
    assert not fw.calls('write_int_config')


@pytest.mark.parametrize('status', [0, 11])  # its own end, a SIGSEGV
def test_a_game_that_ends_dimmed_gives_the_panel_back(fw, status):
    g = dimmable(fw, 7)
    g.feed(DIM, b'1', 500)
    g.status, g.exited = status, True
    g.poll()
    assert backlight(fw) == [1, 8] and DIM not in g.world.files


def test_a_game_that_ends_dimmed_with_the_screen_off_leaves_the_panel_to_stock(fw):
    g = dimmable(fw)
    g.feed(DIM, b'1', 500)
    fw.var('g_backlight_status', C.c_ubyte).value = 0
    g.status, g.exited = 0, True
    g.poll()
    assert backlight(fw) == [1] and DIM not in g.world.files


def test_the_screen_turned_off_ends_the_dim_and_stock_relights_it(fw):
    g = dimmable(fw)
    g.feed(DIM, b'1', 500)
    fw.var('g_backlight_status', C.c_ubyte).value = 0
    g.poll()
    assert backlight(fw) == [1] and DIM not in g.world.files and fw.var('addon__gm', Game).dim == 0
    g.feed(DIM, b'1', 500)  # asked in the dark: let go
    assert backlight(fw) == [1] and DIM not in g.world.files
    fw.var('g_backlight_status', C.c_ubyte).value = 1
    g.status, g.exited = 0, True
    g.poll()
    assert backlight(fw) == [1]  # nothing of the game's left to undo


def test_a_game_that_never_asks_never_touches_the_panel(fw):
    g = dimmable(fw)
    for _ in range(4):
        g.poll(500)
    g.status, g.exited = 0, True
    g.poll()
    assert backlight(fw) == []


def test_a_game_that_never_dims_costs_one_unlink_at_its_start_lit_or_dark(fw):
    """A game that never writes its .dim costs one unlink, at its start: none at a look with the screen off, nor at its
    end."""
    g = dimmable(fw)
    g.poll(500)
    fw.var('g_backlight_status', C.c_ubyte).value = 0
    for _ in range(3):
        g.poll(500)
    g.finish()
    assert g.world.of('unlink').count((DIM,)) == 1


VOLUME = b'/tmp/q2-snake.volume'


def loud(fw, level=30, most=100, way=0):
    """A game with the sound (audio=1) running at volume level under the Maximum volume most, on output way."""
    g = CardGame(fw, snake=b'name=Snake\ngame=1\naudio=1\n')
    fw.mock('mclGetOutputWay', lambda *_: way)
    fw.var('g_volume', C.c_ubyte).value, fw.var('g_maxvolume', C.c_ubyte).value = level, most
    g.world.files[VOLUME] = b'99'  # an earlier run's
    assert g.start() == 1 and VOLUME not in g.world.files
    g.poll()  # the level it started at: nothing to tell
    assert g.sent == [] and fw.var('g_volume', C.c_ubyte).value == level
    return g


def volumes(fw):
    """Each level set since the game's fork, as its dac_take set the DAC's before: device_set_volume's level and
    notify, then what was saved and where."""
    log = fw.calls()
    start = max(k for k, (name, _) in enumerate(log) if name == 'fw_fork')
    saved = [(a[0], C.string_at(a[1]), C.string_at(a[2])) for _, a in fw.calls('write_int_config')]
    return [a[:2] for name, a in log[start:] if name == 'device_set_volume'], saved


def test_a_game_with_the_sound_asks_for_the_volume(fw):
    g = loud(fw)
    g.feed(VOLUME, b'?\n')  # every pass, not every ADDON_POLL_MS
    assert g.sent == [(SNAKE_SOCK, b'v 30')] and volumes(fw) == ([], [])
    g.poll(500)
    assert len(g.sent) == 1 and g.world.files[VOLUME] == b'?\n'  # answered once, the file left


@pytest.mark.parametrize('text', [b'41', b'41\n', b'41\r\n'])
def test_a_game_with_the_sound_sets_the_volume_as_the_wheel_does(fw, text):
    g = loud(fw)
    g.feed(VOLUME, text)
    assert fw.var('g_volume', C.c_ubyte).value == 41 and g.sent == [(SNAKE_SOCK, b'v 41')]
    assert volumes(fw) == ([(41, 1)], [(41, b'PLAYSET', b'VOLUME')])


@pytest.mark.parametrize('most, asked, level', [(60, b'80', 60), (60, b'60', 60), (60, b'59', 59), (100, b'150', 100), (100, b'100', 100),
                                                (100, b'999999', 100), (100, b'0', 0), (0, b'5', 0), (120, b'110', 100),
                                                (120, b'101', 100)])
def test_a_level_is_never_over_100_nor_the_maximum_volume(fw, most, asked, level):
    g = loud(fw, most=most)
    g.feed(VOLUME, asked)
    assert fw.var('g_volume', C.c_ubyte).value == level and g.sent == [(SNAKE_SOCK, b'v %d' % level)]
    assert volumes(fw) == ([(level, 1)], [(level, b'PLAYSET', b'VOLUME')])


@pytest.mark.parametrize('left, kept', [(1, 0), (-1, -1)])  # -1: the DAC was off at the start; dac_take powered it on and left the flag, as spot_poll does
def test_a_game_with_the_sound_clears_a_dac_off_countdown_and_leaves_a_flag_of_minus_one_alone(fw, left, kept):
    g = loud(fw)
    dac = fw.var('fw_ctx_g_dacoff_time', C.c_int)
    dac.value = left
    g.poll()
    assert dac.value == kept


@pytest.mark.parametrize('text', [b'', b'\n', b'41x', b'x41', b'-1', b'+41', b' 41', b'4 1', b'4\n1', b'??', b'? 41', b'v 41', b'41.5', b'1234567'])
def test_a_volume_request_that_means_nothing_is_ignored(fw, text):
    """Six bytes are read: a longer file is cut there, and what follows a number's digits makes it none."""
    g = loud(fw)
    g.feed(VOLUME, text)
    g.poll(500)
    ignored = text != b'1234567'  # its first six digits: a number over the limit, clamped
    assert (g.sent == []) == ignored and (volumes(fw) == ([], [])) == ignored and g.world.files[VOLUME] == text


@pytest.mark.parametrize('text, level', [(b'41\n\n\nx', 30), (b'41\n\n\n\nx', 41)])  # a sixth byte, a seventh
def test_a_volume_file_is_read_to_its_sixth_byte(fw, text, level):
    """state_read, six bytes at most: a sixth byte after a level's digits makes it no level, and a seventh is never
    read."""
    g = loud(fw)
    g.feed(VOLUME, text)
    assert fw.var('g_volume', C.c_ubyte).value == level and (g.sent == [(SNAKE_SOCK, b'v 41')]) == (level == 41)


@pytest.mark.parametrize('text', [b'', b'\n'])
def test_a_volume_file_emptied_after_a_level_sets_nothing(fw, text):
    """Not the request already acted on, and no number: the level stays where the request put it."""
    g = loud(fw)
    g.feed(VOLUME, b'41')
    g.feed(VOLUME, text)
    g.poll(500)
    assert fw.var('g_volume', C.c_ubyte).value == 41 and volumes(fw) == ([(41, 1)], [(41, b'PLAYSET', b'VOLUME')])
    assert g.sent == [(SNAKE_SOCK, b'v 41')]


def test_the_same_volume_request_is_acted_on_once(fw):
    g = loud(fw)
    g.world.files[VOLUME] = b'41'
    for _ in range(40):  # past ADDON_POLL_MS too
        g.poll()
    g.feed(VOLUME, b'41\n')  # written again, the same level
    assert volumes(fw)[0] == [(41, 1)] and len(g.sent) == 1
    g.feed(VOLUME, b'40')
    g.feed(VOLUME, b'41')  # another since: asked for again
    assert volumes(fw)[0] == [(41, 1), (40, 1), (41, 1)] and [m for _, m in g.sent] == [b'v 41', b'v 40', b'v 41']


def ended_and_started_again(g):
    """The game ended (its child reaped), then started again: its second run."""
    g.finish()
    g.exited = False
    assert g.on() == 0 and g.start() == 1


def test_a_game_ended_dimmed_leaves_the_next_run_s_panel_alone(fw):
    """game_start clears the last run's dim: a run that never dims never touches the panel."""
    g = CardGame(fw)
    fw.var('g_backlight_status', C.c_ubyte).value = 1
    assert g.start() == 1
    g.feed(b'/tmp/q2-snake.dim', b'', 500)
    assert fw.calls('toolSetBackLight')
    g.finish()
    g.exited = False
    g.world.files[b'/tmp/q2-snake.dim'] = b''  # left over from the last run
    assert g.on() == 0 and g.start() == 1
    n = len(fw.calls('toolSetBackLight'))
    g.poll(500)
    g.poll(500)
    assert len(fw.calls('toolSetBackLight')) == n


def test_a_second_run_s_request_is_acted_on_though_it_is_the_last_run_s_text(fw):
    """game_start forgets the last run's request (gm.vreq): a second run that asks for the same level as the last one's,
    after the level has moved, is answered."""
    g = loud(fw)
    g.feed(VOLUME, b'41')
    ended_and_started_again(g)
    fw.var('g_volume', C.c_ubyte).value = 20  # the wheel, between the runs
    g.feed(VOLUME, b'41')
    assert fw.var('g_volume', C.c_ubyte).value == 41


def test_a_second_run_is_told_nothing_of_a_level_that_moved_between_the_runs(fw):
    """The first due pass records the level the run starts at (gm.vsent, emptied by game_start), and tells nothing: the
    last run's record is not compared with it."""
    g = loud(fw)
    g.feed(VOLUME, b'41')
    ended_and_started_again(g)
    g.sent.clear()
    fw.var('g_volume', C.c_ubyte).value = 35  # the wheel, between the runs
    g.poll(500)
    assert g.sent == []


def test_after_the_level_moves_by_other_means_the_game_s_next_request_is_acted_on(fw):
    """A level moved by other means is told, the game's request file removed and its request forgotten whole
    (gm.vreq emptied): the next request is acted on, the same level as before."""
    g = loud(fw)
    g.feed(VOLUME, b'41')
    fw.var('g_volume', C.c_ubyte).value = 20  # the wheel moves it
    g.poll(500)
    g.feed(VOLUME, b'41')
    assert fw.var('g_volume', C.c_ubyte).value == 41


@pytest.mark.parametrize('way, usbvol, control, told', [
    (0, 0, 0, b'v 41'),      # the jack: the DAC applies it
    (1, 0, 0, b'v 41 41'),   # Bluetooth: hciplayer's soft volume is the game's to apply
    (2, 1, -2, b'v 41 41'),  # a variable USB volume on a DAC with no control: soft too
    (2, 1, 0, b'v 41 h41'),  # the DAC's own control applies it: to show only
    (2, 0, -2, b'v 41 h41'),  # a fixed USB volume
])
def test_the_volume_s_datagram_says_what_the_second_argument_would_be_now(fw, mixer, way, usbvol, control, told):
    fw.var('g_usbvol_mode', C.c_ubyte).value = usbvol
    mixer.value = control
    g = loud(fw, way=way)
    g.feed(VOLUME, b'41')
    assert g.sent == [(SNAKE_SOCK, told)]
    g.feed(VOLUME, b'?')
    assert g.sent[1:] == [(SNAKE_SOCK, told)]


def test_a_volume_change_by_other_means_is_told_every_half_second(fw):
    g = loud(fw)
    level = fw.var('g_volume', C.c_ubyte)
    level.value = 35  # a headset's key
    g.poll(483)
    assert g.sent == []  # compared every ADDON_POLL_MS
    g.poll(1)
    assert g.sent == [(SNAKE_SOCK, b'v 35')]
    g.poll(500)
    assert len(g.sent) == 1  # told once
    fw.mock('mclGetOutputWay', lambda *_: 1)  # the output too: Bluetooth now
    g.poll(500)
    assert g.sent[1:] == [(SNAKE_SOCK, b'v 35 35')] and volumes(fw) == ([], [])


def test_a_change_by_other_means_removes_the_request_so_its_level_can_be_asked_again(fw):
    g = loud(fw)
    level = fw.var('g_volume', C.c_ubyte)
    g.feed(VOLUME, b'41')
    g.poll(500)
    assert VOLUME in g.world.files  # nothing changed since: it stands
    level.value = 42
    g.poll(500)
    assert g.sent[-1] == (SNAKE_SOCK, b'v 42') and VOLUME not in g.world.files and level.value == 42  # not set back
    g.feed(VOLUME, b'41')
    assert level.value == 41 and g.sent[-1] == (SNAKE_SOCK, b'v 41') and volumes(fw)[0] == [(41, 1), (41, 1)]


@pytest.mark.parametrize('manifest', [b'name=Snake\ngame=1\n', b'name=Snake\ngame=1\naudio=2\n'])
def test_a_game_without_the_sound_never_has_its_volume_file_read(fw, manifest):
    g = CardGame(fw, snake=manifest)
    fw.var('g_volume', C.c_ubyte).value, fw.var('g_maxvolume', C.c_ubyte).value = 30, 100
    assert g.start() == 1
    g.world.files[VOLUME] = b'41'
    opened = []
    real = g.world.fopen
    fw.mock('fw_fopen', lambda path, mode, *_: opened.append(C.string_at(path)) or real(path, mode))
    g.poll()
    g.poll(500)
    assert VOLUME not in opened and g.sent == [] and fw.var('g_volume', C.c_ubyte).value == 30
    if manifest.endswith(b'audio=2\n'):  # once it holds the sound, as an audio=1 game
        g.feed(b'/tmp/q2-snake.audio', b'game', 500)
        g.poll()
        assert fw.var('g_volume', C.c_ubyte).value == 41 and g.sent == [(SNAKE_SOCK, b'v 41')]
        g.feed(b'/tmp/q2-snake.audio', b'music', 500)
        g.feed(VOLUME, b'50', 500)  # the music's again: left unread
        assert fw.var('g_volume', C.c_ubyte).value == 41 and len(g.sent) == 1
    g.status, g.exited = 0, True
    g.poll()
    assert VOLUME not in g.world.files  # removed at its end, read or not


@pytest.mark.parametrize('status', [0, 11])  # its own end, a SIGSEGV
def test_a_game_s_volume_file_goes_at_its_end(fw, status):
    g = loud(fw)
    g.feed(VOLUME, b'41')
    g.status, g.exited = status, True
    g.poll()
    assert VOLUME not in g.world.files and fw.var('g_volume', C.c_ubyte).value == 41  # the level stays


@pytest.mark.parametrize('asks', [True, False])
def test_a_game_s_next_run_starts_with_nothing_asked_or_told(fw, asks):
    g = loud(fw)
    level = fw.var('g_volume', C.c_ubyte)
    g.feed(VOLUME, b'41')
    g.status, g.exited = 0, True
    g.poll()
    level.value, g.exited = 30, False  # turned down on Now Playing meanwhile
    assert g.start() == 1
    if asks:
        g.world.files[VOLUME] = b'41'  # the last run's level, before its first pass
    g.poll()
    g.poll(500)
    assert level.value == (41 if asks else 30) and [m for _, m in g.sent[1:]] == ([b'v 41'] if asks else [])


def test_card_games_are_games_rows_by_name_not_streaming_rows(fw):
    CardGame(fw, snake=b'name=Snake\ngame=1\n', chess=b'name=chess\ngame=1\n', foo=b'name=Foo\n')
    name = fw.fn('addon_game_name', C.c_char_p, C.c_int)
    assert fw.fn('addon_games_last', C.c_int)() == 2 and [name(k) for k in range(-1, 3)] == [None, b'chess', b'Snake', None]
    assert scan(fw) == 1 and names(fw, 'addon_name') == [None, b'Foo', None]
    where = fw.fn('addon_where', C.c_char_p, C.c_char_p)
    assert (where(b'snake'), where(b'chess')) == (b"Library's Games",) * 2 and (where(b'foo'), where(b'none')) == (b'Streaming',) * 2


@pytest.mark.parametrize('row, press', [(b'library', 'addon_lib_open'), (b'streaming', 'addon_open')])
def test_a_game_starts_from_a_library_or_streaming_row_too(fw, row, press):
    g = CardGame(fw, snake=b'name=Snake\ngame=1\nrow=%s\n' % row)
    assert fw.fn('addon_games_last', C.c_int)() == 0  # no Games row
    fw.fn(press, C.c_int, C.c_void_p, C.c_void_p)(0, None)
    assert g.on() == g.PID and fw.var('wheel_raw', C.c_int).value == 1
    g.key(KEY_DOWN, CENTRE)
    assert g.sent == [(SNAKE_SOCK, b'k d 218')]


@pytest.mark.parametrize('row', [b'library', b'streaming'])
def test_the_shortcut_finds_a_game_whose_row_is_elsewhere(fw, row):
    g = CardGame(fw, snake=b'name=Snake\ngame=1\nrow=%s\n' % row, tools=b'name=Tools\nrow=games\nhidden=1\n')
    opened = fw.fn('addon_open_app', C.c_int, C.c_char_p)
    assert opened(b'tools') == -1 and opened(b'nothere') == -1 and not g.on()  # hidden, or no such app
    assert opened(b'snake') == 0 and g.on() == g.PID


@pytest.mark.parametrize('manifest, owner, drops', [(b'name=Snake\ngame=1\n', APP_UID, True), (b'name=Snake\ngame=1\nroot=1\n', APP_UID, False),
                                                    (b'name=Snake\ngame=1\n', 0, False)])  # the card not mounted for the apps' uid: root, as an app's run
def test_a_games_child_drops_root_after_closing_demos_files_unless_root_1(fw, manifest, owner, drops):
    g = CardGame(fw, snake=manifest)
    g.world.owner[b'/mnt/mmc'] = owner
    g.world.dirs[b'/dev/snd'] = [b'.', b'..', *SND]
    g.world.files.update(dict.fromkeys(SECRETS, b'login'))
    fw.mock('fw_fork', lambda *_: 0)
    made = syscalls(fw)
    g.start()
    calls = fw.calls()
    order = [n for n, _ in calls]
    fork, execl = order.index('fw_fork'), order.index('fw_execl')
    assert made == (DROP if drops else []) and 'cf_syscall' not in order[:fork] + order[execl:]
    assert not drops or max(i for i in range(fork, execl) if order[i] == 'fw_close') < order.index('cf_syscall', fork)


def test_a_game_runs_over_the_screen_taking_the_wheels_raw_travel(fw):
    g = CardGame(fw)
    travel = fw.var('wheel_travel', C.c_int)
    travel.value = 25  # the menu's spin before it
    assert g.on() == 0 and g.start() == 1 and g.on() == g.PID
    assert fw.var('wheel_raw', C.c_int).value == 1 and travel.value == 0
    assert g.start() == 0 and len(fw.calls('fw_fork')) == 1  # one at a time
    g.key(KEY_DOWN, CENTRE)
    assert g.sent == [(SNAKE_SOCK, b'k d 218')]


def test_the_child_runs_the_game_first_for_the_oom_killer_and_with_none_of_demos_files(fw):
    g = CardGame(fw)
    fw.mock('fw_fork', lambda *_: 0)
    fw.mock('fw_open', lambda *_: 5)
    env = []
    fw.mock('fw_setenv', lambda name, value, over, *_: env.append((C.string_at(name), C.string_at(value), over)) or 0)
    g.start()
    calls = fw.calls()
    order = [n for n, _ in calls]
    opened, wrote = fw.calls('fw_open')[0][1], fw.calls('fw_write')[0][1]
    assert C.string_at(opened[0]) == b'/proc/self/oom_score_adj' and wrote[0] == 5 and C.string_at(wrote[1], wrote[2]) == b'1000'
    execl = order.index('fw_execl')
    closed = [a[0] for n, a in calls[:execl] if n == 'fw_close']
    assert closed == [5, *range(3, 1024)]
    binary = b'/mnt/mmc/.snake/q2-snake'
    assert [C.string_at(p) if p else p for p in calls[execl][1][:3]] == [binary, binary, 0]
    assert order[execl + 1] == 'child_exit' and calls[execl + 1][1][0] == 127  # its exec failed
    assert env[0] == (b'Q2_APP_DIR', b'/mnt/mmc/.snake', 1)
    (name, value, over), = env[1:]  # the child's own, after demo's files: the theme's pop-up (test_games)
    assert order.index('fw_setenv') == execl - 2 and name == b'Q2_POPUP' and over == 1
    assert value.split()[0] in (b'minimal', b'modern', b'classic') and len(value.split()) in (7, 71)


def test_a_game_off_the_card_says_so(fw):
    g = CardGame(fw)
    del g.world.files[b'/mnt/mmc/.snake/q2-snake']
    assert g.start() == 0 and g.toasts == [b"It isn't on the card"] and not fw.calls('fw_fork')


@pytest.mark.parametrize('repo, waits', [(b'me/snake', 1), (b'me/other', 0)])  # the App Store's job is this game, or another app
def test_a_game_the_app_store_is_replacing_waits_for_it(fw, repo, waits):
    g = CardGame(fw)
    shelf(fw, repo)
    sh = fw.var('netupdate__sh', Sh)
    sh.running, sh.job, sh.app = 1, JOB_INSTALL, 0  # installing app 0
    assert g.start() == 1 - waits and g.toasts == [b'Wait until the App Store finishes'] * waits and len(fw.calls('fw_fork')) == 1 - waits
    if waits:
        sh.running = 0
        assert g.start() == 1


def test_a_fork_that_fails_runs_nothing(fw):
    g = CardGame(fw)
    fw.mock('fw_fork', lambda *_: -1)
    assert g.start() == 0 and g.on() == 0 and fw.var('wheel_raw', C.c_int).value == 0


@pytest.mark.parametrize('type,code,sent', [
    (KEY_DOWN, RETURN, b'k d 170'), (KEY_UP, RETURN, b'k u 170'), (KEY_DOWN, CENTRE, b'k d 218'), (KEY_UP, CENTRE, b'k u 218'),
    (KEY_LONG, CENTRE, None), (KEY_LONG, RETURN, None),
])
def test_keys_reach_the_game_by_awtks_codes(fw, type, code, sent):
    g = CardGame(fw)
    g.start()
    assert g.key(type, code) == 1 and g.sent == ([(SNAKE_SOCK, sent)] if sent else [])


@pytest.mark.parametrize('type,what', [(0xff, b'd'), (0x100, b'd'), (0x101, b'm'), (0x102, b'm'), (0x103, b'u'), (0x104, b'u'), (0x107, b'u')])
def test_touches_reach_the_game_in_the_landscape_views_pixels(fw, type, what):
    g = CardGame(fw)
    g.start()
    # the view is the panel turned anticlockwise: the panel's top left (0, 0) is its bottom left (0, 319)
    assert g.touch(type, 0, 0) == 1 and g.touch(type, 319, 374) == 1 and g.touch(type, 10, 200) == 1
    assert g.sent == [(SNAKE_SOCK, b't %s %s' % (what, xy)) for xy in (b'0 319', b'374 0', b'200 309')]


def test_other_events_are_the_games_but_say_nothing(fw):
    g = CardGame(fw)
    g.start()
    assert g.event(0x105, 1, 2) == 1 and g.event(O['EVT_CLICK'], 1, 2) == 1 and g.sent == []


@pytest.mark.parametrize('code', [O['KEY_PLAY'], O['KEY_BACK_BTN'], O['KEY_FWD_BTN']])
@pytest.mark.parametrize('type', [KEY_DOWN, KEY_UP, KEY_LONG])
def test_play_and_the_side_buttons_stay_the_musics(fw, code, type):
    g = CardGame(fw)
    g.start()
    assert g.key(type, code) == 0 and g.sent == []


def test_with_no_game_running_input_is_stocks(fw):
    g = CardGame(fw)
    running_ = fw.fn('addon_game_input', C.c_int, C.c_void_p)
    assert g.key(KEY_DOWN, RETURN) == 0 and g.touch(0xff, 1, 1) == 0 and running_(None) == 0 and g.sent == []
    g.start()
    assert running_(None) == 1


def held(g):
    """Return held on a running game, from an odd ms (| 1 stamps it as it is), until its TERM: that ms."""
    g.start()
    g.world.ms = 1001
    g.key(KEY_DOWN, RETURN)
    g.key(KEY_DOWN, RETURN)  # its repeat: not a new press
    g.poll(699)
    assert g.kills() == []
    g.poll(1)
    assert g.kills() == [(4242, 15)]
    return g.world.ms


@pytest.mark.parametrize('quit_file', [False, True])  # a quit file is a gameview game's say over the hold: no say of this game's
def test_return_held_ends_the_game_and_its_long_press_and_release_are_dropped(fw, quit_file):
    g = CardGame(fw)
    if quit_file:
        g.world.files[b'/tmp/q2-snake.quit'] = b''
    held(g)
    assert g.key(KEY_LONG, RETURN) == 1 and g.key(KEY_UP, RETURN) == 1
    assert g.sent == [(SNAKE_SOCK, b'k d 170')] * 2  # neither sent: the game was told to end
    assert g.key(KEY_DOWN, RETURN) == 1 and g.sent[-1] == (SNAKE_SOCK, b'k d 170')  # still running: the next is its


@pytest.mark.parametrize('x', [RETURN, O['KEY_PLAY'], O['KEY_BACK_BTN'], O['KEY_FWD_BTN']])
def test_a_touch_whose_x_is_a_key_s_code_is_still_a_touch(fw, x):
    """A touch's x sits where a key's code does (EVENT_KEY is EVENT_X). With Return eaten (held to end the game, the
    game still there) a finger at x 170 is the game's all the same, and so is one at Play's or a side button's code."""
    g = CardGame(fw)
    held(g)
    n = len(g.sent)
    assert g.touch(0xff, x, 0) == 1 and g.touch(0x103, x, 0) == 1
    assert g.sent[n:] == [(SNAKE_SOCK, b't d 0 %d' % (319 - x)), (SNAKE_SOCK, b't u 0 %d' % (319 - x))]


def test_an_eaten_return_s_release_frees_return_alone(fw):
    """Centre's press, while Return is eaten and still down, goes to the game; its release, after the game has ended, is
    eaten as any key down at its end is: Return's release between the two has not cleared it. Its own release is no
    page's, and its next press stock's."""
    g = CardGame(fw)
    held(g)
    n = len(g.sent)
    assert g.key(KEY_DOWN, CENTRE) == 1 and g.sent[n:] == [(SNAKE_SOCK, b'k d %d' % CENTRE)]  # the game's: never eaten
    assert g.key(KEY_UP, RETURN) == 1
    g.finish()
    assert g.on() == 0 and g.key(KEY_UP, CENTRE) == 1 and g.key(KEY_DOWN, CENTRE) == 0 and g.key(KEY_DOWN, RETURN) == 0


def test_play_stays_now_playing_s_while_return_is_eaten(fw):
    """Only Return's and Centre's events are a game's buttons: Play's go on to stock while an eaten Return is down."""
    g = CardGame(fw)
    held(g)
    assert g.key(KEY_DOWN, O['KEY_PLAY']) == 0 and g.key(KEY_UP, O['KEY_PLAY']) == 0


def test_the_held_returns_release_after_the_game_has_gone_stays_out_of_stocks_games(fw):
    g = CardGame(fw)
    held(g)
    g.finish()
    assert g.on() == 0 and g.key(KEY_UP, RETURN) == 1 and g.key(KEY_DOWN, RETURN) == 0


def test_a_game_still_there_three_seconds_after_its_term_is_killed(fw):
    g = CardGame(fw)
    term = held(g)
    g.poll(2999)
    assert g.kills() == [(4242, 15)] and g.world.ms == term + 2999
    g.poll(1)
    assert g.kills() == [(4242, 15), (4242, 9)]


GAME_KILL_MS = int(host.tools_build.need(re.search(r'^#define GAME_KILL_MS (\d+)', (host.ROOT/'patch/addon.c').read_text(), re.M), 'No GAME_KILL_MS')[1])


def test_a_game_told_to_end_twice_is_termed_once_and_killed_its_grace_after_the_first(fw):
    """game_end once its TERM is sent changes nothing: the KILL still comes GAME_KILL_MS after that TERM."""
    g = CardGame(fw)
    term = held(g)
    g.poll(1000)
    fw.fn('addon__game_end', None)()  # asked again before the kill
    assert g.kills() == [(4242, 15)]
    g.poll(GAME_KILL_MS - 1001)
    assert g.kills() == [(4242, 15)] and g.world.ms == term + GAME_KILL_MS - 1
    g.poll(1)
    assert g.kills() == [(4242, 15), (4242, 9)]


def test_a_game_that_outlives_its_kill_is_killed_again_its_grace_on(fw):
    """KILLed as often as it takes: a game still there GAME_KILL_MS after its KILL gets another, and none before."""
    g = CardGame(fw)
    held(g)
    g.poll(GAME_KILL_MS + 1)  # a pass a ms after the grace
    assert g.kills() == [(4242, 15), (4242, 9)]
    g.poll(16)
    assert g.kills() == [(4242, 15), (4242, 9)]
    g.poll(GAME_KILL_MS)
    assert g.kills() == [(4242, 15), (4242, 9), (4242, 9)]


def test_a_game_started_after_one_told_to_end_is_not_killed_for_it(fw):
    """A game's start clears the time of the last one's TERM: three seconds on from it, nothing is killed."""
    g = CardGame(fw)
    held(g)
    g.finish()
    assert g.on() == 0
    g.exited = False
    assert g.start() == 1
    g.poll(3000)
    assert g.kills() == [(4242, 15)] and g.on() == g.PID


def test_the_wheels_travel_reaches_the_game_once_a_pass(fw):
    g = CardGame(fw)
    g.start()
    travel = fw.var('wheel_travel', C.c_int)
    travel.value = -37
    g.poll()
    assert g.sent == [(SNAKE_SOCK, b'w -37')] and travel.value == 0
    g.poll()
    assert len(g.sent) == 1


def test_a_game_left_idle_two_minutes_is_ended(fw):
    g = CardGame(fw)
    g.start()
    g.poll(119999)
    g.key(KEY_DOWN, CENTRE)  # input: idle from here
    g.poll(119999)
    assert g.kills() == []
    g.poll(1)
    assert g.kills() == [(4242, 15)]


def test_the_wheel_s_travel_is_input_for_the_idle_count(fw):
    """GAME_IDLE_MS, two minutes, counts from the last travel sent to the game, as from a key."""
    g = CardGame(fw)
    g.start()
    g.poll(119999)
    fw.var('wheel_travel', C.c_int).value = 3
    g.poll(1)
    g.poll(119999)
    assert g.kills() == []
    g.poll(1)
    assert g.kills() == [(4242, 15)]


@pytest.mark.parametrize('manifest, count, ended', [(b'name=Snake\ngame=1\naudio=1\n', 0, []), (b'name=Snake\ngame=1\n', 7, [(4242, 15)])])
def test_a_game_with_the_sound_keeps_the_dac_on_and_its_idle_end_is_its_own(fw, manifest, count, ended):
    """With the sound (audio=1) each pass sets a positive count to 0, so the DAC stays on, and two idle minutes end
    nothing: that quit is the game's own. A game without the sound leaves the count, and is ended then."""
    g = CardGame(fw, snake=manifest)
    g.start()
    dac = fw.var('fw_ctx_g_dacoff_time', C.c_int)
    dac.value = 7  # stock's count, started
    g.poll()
    assert dac.value == count
    g.poll(120000)
    assert g.kills() == ended


SEEN_FILE = b'/tmp/q2-addon.seen'


@pytest.mark.parametrize('ago', [30, 119])  # used half a minute ago; a second under the two minutes
def test_an_apps_seen_file_touched_in_the_last_two_minutes_counts_as_input(fw, ago):
    g = CardGame(fw)
    g.start()
    g.world.files[SEEN_FILE] = b''
    g.world.mtime[SEEN_FILE] = g.world.now - ago  # a controller another app reads
    g.poll(120000)
    assert g.kills() == []
    g.world.now += 120 - ago  # the app stopped touching it: idle from the touch, two minutes after it
    g.poll((120 - ago) * 1000 - 1)
    assert g.kills() == []
    g.poll(1)
    assert g.kills() == [(4242, 15)]


def test_the_seen_file_is_statted_with_the_q2_s_stat_version(fw):
    """Every __xstat in patch/ passes 3; another value counts no touch."""
    STAT_VER = 3
    g = CardGame(fw)
    stat = g.world.stat
    fw.mock('fw___xstat', lambda version, path, info, *_: stat(version, path, info) if version == STAT_VER else -1)
    g.start()
    g.world.files[SEEN_FILE] = b''
    g.world.mtime[SEEN_FILE] = g.world.now - 30
    g.poll(120000)
    assert g.kills() == []


@pytest.mark.parametrize('ago', [120, 200, -5])  # as old as the idle time, older, ahead of the clock
def test_a_seen_file_not_touched_lately_is_no_input(fw, ago):
    g = CardGame(fw)
    g.start()
    g.world.files[SEEN_FILE] = b''
    g.world.mtime[SEEN_FILE] = g.world.now - ago
    g.poll(120000)
    assert g.kills() == [(4242, 15)]


def test_smart_awake_keeps_an_idle_game(fw):
    Config(fw, KEEPLIT=b'1')
    g = CardGame(fw)
    g.start()
    g.poll(120000)
    g.poll(120000)
    assert g.kills() == [] and g.on() == g.PID


def test_a_game_s_input_socket_is_a_unix_datagram_one(fw):
    AF_UNIX, SOCK_DGRAM = 1, 1  # MIPS numbering (asm/socket.h): SOCK_DGRAM is 2 on x86
    g = CardGame(fw)
    made = []
    fw.mock('fw_socket', lambda domain, kind, protocol, *_: made.append((domain, kind, protocol)) or 9)
    g.start()
    assert made == [(AF_UNIX, SOCK_DGRAM, 0)]


def test_the_seen_file_is_statted_once_each_idle_time(fw):
    """One __xstat of the seen file each GAME_IDLE_MS: kept awake, it is statted again a whole idle time on."""
    Config(fw, KEEPLIT=b'1')
    g = CardGame(fw)
    g.start()
    paths = []
    def stat(version, path, info, *_):
        paths.append(C.string_at(path))  # an app lookup can pass a temporary buffer
        return g.world.stat(version, path, info)
    fw.mock('fw___xstat', stat)
    looks = lambda: paths.count(SEEN_FILE)
    g.poll(120000)
    assert looks() == 1
    g.poll(16)
    g.poll(16)
    assert looks() == 1
    g.poll(120000)
    assert looks() == 2 and g.kills() == []


@pytest.mark.parametrize('status,toast', [(0, []), (127 << 8, [b"It couldn't start"]), (9, [])])
def test_a_game_that_has_gone_gives_the_screen_back(fw, status, toast):
    g = CardGame(fw)
    g.start()
    g.exited, g.status = True, status
    g.poll()
    assert g.on() == 0 and fw.var('wheel_raw', C.c_int).value == 0 and fw.calls('fw_close')[-1][1][0] == 9
    assert len(fw.calls('widget_invalidate_force')) == 1 and g.toasts == toast  # its exec failed: the child's 127
    assert g.key(KEY_DOWN, RETURN) == 0  # input is stock's again


def test_the_screen_and_standby_stay_on_while_a_game_runs(fw):
    g = CardGame(fw)
    g.start()
    g.poll()
    assert [c[1][:3] for c in fw.calls('reset_poweroptions_timer')] == [(1, 1, 1)]
    g.finish()
    g.poll()
    assert len(fw.calls('reset_poweroptions_timer')) == 1


@pytest.mark.parametrize('status, stops', [(3, 1), (1, 0)])
def test_the_game_with_the_sound_ending_clears_a_pause_stuck_on_nothing(fw, status, stops):
    """A jack or USB change under the game ran stock's player_save_start(1): the start failed, the pause stuck."""
    card(fw)
    gm = fw.var('addon__gm', Game)
    gm.pid, gm.audio = 77, 1
    fw.mock('fw_waitpid', lambda *_: 77)
    fw.mock('mclGetPlayStatus', lambda *_: status)
    fw.fn('addon_poll', None)()
    assert gm.pid == 0 and gm.audio == 0 and len(fw.calls('player_stop')) == stops
