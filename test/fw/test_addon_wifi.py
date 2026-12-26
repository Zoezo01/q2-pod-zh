"""patch/addon_wifi.c: card apps whose q2app says wifi=1 start with the Wi-Fi link and stop once it has been
gone ADDON_WIFI_DOWN_MS; a user's Stop holds until Wi-Fi is back after being gone
ADDON_WIFI_DOWN_MS or more."""
import ctypes as C

from test_addon import MOUNTED, App, ap, card
from test_netupdate import JOB_INSTALL, Sh, apps

DOWN_MS = 10000
RUN = (b'Q2_APP_DIR=/mnt/mmc/.vpn /bin/sh /mnt/mmc/.vpn/run',)


class Link:
    """The Wi-Fi link (stock's networkGetConnectStatus) and the follower's poll."""
    def __init__(self, fw, world, up=0):
        self.fw, self.world, self.up, self.signal = fw, world, up, 0
        fw.mock('networkGetConnectStatus', lambda *_: self.up)
        fw.mock('get_wifisignal', lambda *_: self.signal)
        self.poll_fn = fw.fn('addon_wifi_poll', None)

    def poll(self, up=None, ms=0):
        if up is not None:
            self.up = up
        self.world.ms += ms
        self.poll_fn()

    def starts(self):
        return self.world.of('system').count(RUN)

    def stops(self):
        return sum(1 for c in self.world.of('system') if c[0].startswith(b'kill 1234 '))


def vpn_app(fw, **more):
    world = card(fw, vpn=b'name=Tunnel\nwifi=1\n', **more)
    return world, Link(fw, world)


def vpn(fw):
    return [ap(fw).a[i] for i in range(ap(fw).n) if ap(fw).a[i].id == b'vpn'][0]


def running(world, link):
    """The follower's start took: the loop's pid file is there."""
    world.files[b'/tmp/q2-vpn'] = b'1234'


def running_vpn(fw):
    world, link = vpn_app(fw)
    link.poll(1)
    running(world, link)
    return world, link


def test_link_up_launches(fw):
    world, link = vpn_app(fw)
    link.poll(0)
    assert link.starts() == 0
    link.poll(1, 500)
    assert link.starts() == 1 and vpn(fw).launched == 1
    running(world, link)
    for _ in range(5):
        link.poll(1, 500)
    assert link.starts() == 1


def test_the_first_link_scans_the_card(fw):
    world, link = vpn_app(fw)  # no Streaming visit, no scan: as at boot
    assert ap(fw).n == 0
    link.poll(1)
    assert link.starts() == 1


def test_a_link_before_the_card_mounts_starts_the_app_once_it_does(fw):
    """At boot Wi-Fi can connect half a minute before the card mounts: the link's scan waits for the card."""
    world, link = vpn_app(fw)
    del world.files[b'/proc/mounts']
    link.poll(1)
    link.poll(1, 5000)
    assert link.starts() == 0
    world.files[b'/proc/mounts'] = MOUNTED
    link.poll(1, 1000)
    assert link.starts() == 1 and vpn(fw).launched == 1


def test_while_the_card_is_out_the_mounts_are_read_once_a_second_then_not_at_all(fw):
    world, link = vpn_app(fw)
    del world.files[b'/proc/mounts']
    opened, real = [], world.fopen
    fw.mock('fw_fopen', lambda path, mode, *_: opened.append(C.string_at(path)) or real(path, mode))
    link.poll(1)
    for _ in range(9):
        link.poll(1, 100)  # 0.9 s more: one read
    assert opened.count(b'/proc/mounts') == 1
    link.poll(1, 100)
    assert opened.count(b'/proc/mounts') == 2
    world.files[b'/proc/mounts'] = MOUNTED
    link.poll(1, 1000)
    for _ in range(20):
        link.poll(1, 1000)
    assert opened.count(b'/proc/mounts') == 3 and link.starts() == 1


def test_a_short_drop_keeps_the_app(fw):
    world, link = running_vpn(fw)
    link.poll(0, 100)
    link.poll(0, DOWN_MS - 101)
    link.poll(1, 500)
    assert (link.starts(), link.stops()) == (1, 0)


def test_a_long_drop_stops_once(fw):
    world, link = running_vpn(fw)
    link.poll(0, 100)
    link.poll(0, DOWN_MS - 1)
    assert link.stops() == 0
    link.poll(0, 1)
    assert link.stops() == 1 and vpn(fw).launched == 0 and vpn(fw).wifi_off == 0
    for _ in range(3):
        link.poll(0, 1000)
    assert link.stops() == 1
    del world.files[b'/tmp/q2-vpn']  # its loop ended on the TERM
    link.poll(1, 500)  # the link back: started again
    assert link.starts() == 2


def test_a_user_stop_holds_until_wifi_is_back_after_a_long_drop(fw):
    world, link = running_vpn(fw)
    fw.fn('addon_stop', None)()  # Stop Streaming Services
    del world.files[b'/tmp/q2-vpn']
    for _ in range(4):
        link.poll(1, 500)
    assert link.starts() == 1
    link.poll(0, 500)
    link.poll(1, 500)  # a blip: the same link, the Stop kept
    assert link.starts() == 1
    link.poll(0, 500)
    link.poll(0, DOWN_MS)
    link.poll(1, 500)  # back after 10 s gone
    assert link.starts() == 2


def test_a_blip_doesnt_scan_the_card_again(fw):
    world, link = running_vpn(fw)
    del world.files[b'/mnt/mmc/.vpn/q2-vpn']  # a scan now would find it gone
    link.poll(0, 100)
    link.poll(1, 500)
    assert vpn(fw).present == 1


def test_an_app_that_ended_itself_stays_off_until_wifi_is_back_after_a_long_drop(fw):
    world, link = vpn_app(fw)
    link.poll(1)
    world.ms += 20000  # its start window over, no pid file: it ended (exit 0, or a sign-out)
    fw.fn('addon__poll_one', None, C.POINTER(App))(C.pointer(vpn(fw)))
    assert vpn(fw).launched == 0 and vpn(fw).wifi_off == 1
    for _ in range(4):
        link.poll(1, 500)
    assert link.starts() == 1
    link.poll(0, 500)
    link.poll(0, DOWN_MS)
    link.poll(1, 500)
    assert link.starts() == 2


def test_an_app_gone_from_the_card_since_the_scan_isnt_started(fw):
    # an App Store remove with the link up scans nothing: the follower checks the binary itself
    world, link = running_vpn(fw)
    link.poll(0, 100)
    link.poll(0, DOWN_MS)
    del world.files[b'/tmp/q2-vpn'], world.files[b'/mnt/mmc/.vpn/q2-vpn']
    world.files[b'/proc/mounts'] = b''  # the next link waits for the remount before trusting any paths
    link.poll(1, 500)
    assert link.starts() == 1
    world.files[b'/proc/mounts'] = MOUNTED
    link.poll(1, 1000)
    assert link.starts() == 1 and vpn(fw).present == 0


def test_an_app_taken_off_the_card_under_wifi_is_not_started_again(fw):
    world, link = running_vpn(fw)
    for name in b'q2app', b'q2-vpn':
        del world.files[b'/mnt/mmc/.vpn/' + name]
    del world.files[b'/tmp/q2-vpn']
    fw.fn('addon_forget', None, C.c_char_p)(b'.vpn')  # the App Store's Remove
    for _ in range(4):
        link.poll(1, 500)
    assert link.starts() == 1 and (vpn(fw).present, vpn(fw).launched) == (0, 0)


def test_an_app_whose_q2app_is_gone_isnt_started_by_the_next_link(fw):
    # a folder without its q2app is no app, its binary there or not: the next link's scan finds it gone
    world, link = running_vpn(fw)
    link.poll(0, 100)
    link.poll(0, DOWN_MS)
    del world.files[b'/tmp/q2-vpn'], world.files[b'/mnt/mmc/.vpn/q2app']  # deleted by hand meanwhile
    link.poll(1, 500)
    assert link.starts() == 1 and vpn(fw).present == 0


def test_a_long_drop_during_usb_storage_stops_the_app_waiting_to_start_again(fw):
    world, link = running_vpn(fw)
    fw.mock('sleep_ms', lambda *_: world.files.pop(b'/tmp/q2-vpn', None))
    fw.fn('addon_card_away', None)()
    assert vpn(fw).relaunch == 1
    link.poll(0, 100)
    link.poll(0, DOWN_MS)  # gone 10 s with the card away: no relaunch once it is back
    assert vpn(fw).relaunch == 0


def test_card_away_and_back_launches_once(fw):
    world, link = running_vpn(fw)
    fw.mock('sleep_ms', lambda *_: world.files.pop(b'/tmp/q2-vpn', None))
    vpn(fw).wifi_hold = 1
    fw.fn('addon_card_away', None)()
    assert vpn(fw).relaunch == 1 and vpn(fw).wifi_hold == 0
    link.poll(1, 500)  # the follower leaves it to the relaunch
    assert link.starts() == 1
    fw.mock('navigator_window_is_exist', lambda *_: 0)  # USB mode's page gone: the card is back
    world.ms += 3000
    fw.fn('addon__poll_one', None, C.POINTER(App))(C.pointer(vpn(fw)))
    link.poll(1, 500)
    assert link.starts() == 2 and vpn(fw).launched == 1


def test_wifi_1_written_from_the_computer_starts_the_app_once_the_card_is_back(fw):
    """USB storage's card is read again once it is back: the link, which the cable holds up, never came
    anew, and without the read the app would wait for the next link or a visit to its page."""
    world, link = vpn_app(fw)
    world.files[b'/mnt/mmc/.vpn/q2app'] = b'name=Tunnel\n'
    link.poll(1)
    assert link.starts() == 0 and vpn(fw).wifi == 0
    fw.fn('addon_card_away', None)()
    mounts = world.files.pop(b'/proc/mounts')
    world.files[b'/mnt/mmc/.vpn/q2app'] = b'name=Tunnel\nwifi=1\n'
    link.poll(1, 1000)
    assert link.starts() == 0  # the card is the computer's still
    world.files[b'/proc/mounts'] = mounts
    link.poll(1, 1000)
    assert link.starts() == 1 and vpn(fw).wifi == 1
    running(world, link)
    for _ in range(3):
        link.poll(1, 1000)
    assert link.starts() == 1


def test_an_app_put_on_the_card_from_the_computer_starts_once_it_is_back(fw):
    world = card(fw, foo=b'name=Foo\n')
    link = Link(fw, world)
    link.poll(1)
    assert link.starts() == 0
    fw.fn('addon_card_away', None)()
    mounts = world.files.pop(b'/proc/mounts')
    world.files[b'/mnt/mmc/.vpn/q2app'] = b'name=Tunnel\nwifi=1\n'
    world.files[b'/mnt/mmc/.vpn/q2-vpn'] = b'ELF'
    world.dirs[b'/mnt/mmc'].append(b'.vpn')
    link.poll(1, 1000)
    world.files[b'/proc/mounts'] = mounts
    link.poll(1, 1000)
    assert link.starts() == 1


def test_no_wifi_apps_does_nothing(fw):
    world = card(fw, foo=b'name=Foo\n')
    link = Link(fw, world)
    link.poll(1)
    link.poll(0, 500)
    link.poll(0, DOWN_MS)
    assert world.of('system') == []


def test_a_plain_app_is_not_stopped_by_a_drop(fw):
    world, link = vpn_app(fw, foo=b'name=Foo\n')
    link.poll(1)
    running(world, link)
    foo = [ap(fw).a[i] for i in range(ap(fw).n) if ap(fw).a[i].id == b'foo'][0]
    foo.launched = 1
    link.poll(0, 100)
    link.poll(0, DOWN_MS)
    assert foo.launched == 1 and link.stops() == 1


def test_a_signal_dip_while_connected_is_no_drop(fw):
    world, link = running_vpn(fw)
    link.signal = 0  # the bars at 0 for a poll, the connect status still up
    link.poll(1, DOWN_MS + 1)
    assert (link.starts(), link.stops()) == (1, 0)


def test_an_app_store_update_doesnt_hold_the_app_off(fw):
    # the update's worker kills the app (addon_quit) and the UI's poll sees it gone, as if it ended itself;
    # addon_forget, once the new files are in place, lets the follower start it again on the same link
    world, link = vpn_app(fw)
    link.poll(1)
    world.ms += 20000
    fw.fn('addon__poll_one', None, C.POINTER(App))(C.pointer(vpn(fw)))  # its pid file gone: the update stopped it
    assert vpn(fw).wifi_off == 1
    fw.fn('addon_forget', None, C.c_char_p)(b'.vpn')
    link.poll(1, 500)
    assert vpn(fw).wifi_off == 0 and link.starts() == 2


def test_a_link_back_while_the_app_is_still_ending_waits_for_it(fw):
    # stopped after a long drop, its loop still saving on its TERM (pid file there) when the link returns:
    # run would exit at once and the app end later as if by itself; the start waits for the loop to go
    world, link = running_vpn(fw)
    link.poll(0, 100)
    link.poll(0, DOWN_MS)
    assert link.stops() == 1
    world.files[b'/proc/1234'] = b''  # the loop still running
    link.poll(1, 500)  # back; the old loop not gone yet
    assert link.starts() == 1
    del world.files[b'/tmp/q2-vpn'], world.files[b'/proc/1234']  # now it is
    link.poll(1, 500)
    assert link.starts() == 2 and vpn(fw).launched == 1


def test_a_stale_pid_file_from_before_a_restart_doesnt_hold_the_start(fw):
    # demo restarted (a crash, the emulator's reboot) with /tmp kept: the old loop is gone, its pid file not
    world, link = vpn_app(fw)
    world.files[b'/tmp/q2-vpn'] = b'4242\n'  # no /proc/4242
    link.poll(1)
    assert link.starts() == 1


# bt=1: the same follower on Bluetooth's switch (g_bluetoothflag), stopped at the next pass once it is off
PAD = (b'Q2_APP_DIR=/mnt/mmc/.pad /bin/sh /mnt/mmc/.pad/run',)


class Bt(Link):
    """Bluetooth's switch (stock's g_bluetoothflag) and the followers' poll; the link down."""
    def poll(self, on=None, ms=0):
        if on is not None:
            self.fw.var('g_bluetoothflag', C.c_ubyte).value = on
        super().poll(0, ms)

    def starts(self):
        return self.world.of('system').count(PAD)


def pad_app(fw, q2app=b'name=Pad\nbt=1\nhidden=1\n', **more):
    world = card(fw, pad=q2app, **more)
    return world, Bt(fw, world)


def pad(fw):
    return [ap(fw).a[i] for i in range(ap(fw).n) if ap(fw).a[i].id == b'pad'][0]


def test_bluetooth_on_starts_a_hidden_bt_app_and_off_stops_it(fw):
    world, bt = pad_app(fw)
    bt.poll(0)
    assert bt.starts() == 0
    bt.poll(1, 500)  # on: the card scanned, the app started, hidden as it is
    assert bt.starts() == 1 and pad(fw).launched == 1
    world.files[b'/tmp/q2-pad'] = b'1234'
    for _ in range(5):
        bt.poll(1, 500)
    assert (bt.starts(), bt.stops()) == (1, 0)
    bt.poll(0, 500)  # off: stopped at the next pass
    bt.poll(0, 500)
    assert bt.stops() == 1 and pad(fw).launched == 0
    bt.poll(0, 500)
    assert bt.stops() == 1
    del world.files[b'/tmp/q2-pad']
    bt.poll(1, 500)
    assert bt.starts() == 2


def test_bluetooth_on_before_the_card_mounts_starts_the_app_once_it_does(fw):
    world, bt = pad_app(fw)
    del world.files[b'/proc/mounts']
    bt.poll(1)
    bt.poll(1, 5000)
    assert bt.starts() == 0
    world.files[b'/proc/mounts'] = MOUNTED
    bt.poll(1, 1000)
    assert bt.starts() == 1


def test_a_user_stop_holds_until_bluetooth_is_turned_on_again(fw):
    world, bt = pad_app(fw)
    bt.poll(1)
    world.files[b'/tmp/q2-pad'] = b'1234'
    fw.fn('addon_stop', None)()  # Stop Streaming Services
    del world.files[b'/tmp/q2-pad']
    for _ in range(4):
        bt.poll(1, 500)
    assert bt.starts() == 1 and pad(fw).wifi_off == 1
    bt.poll(0, 500)
    bt.poll(0, 500)
    bt.poll(1, 500)
    assert bt.starts() == 2


def test_usb_storage_leaves_the_bt_app_to_its_relaunch(fw):
    world, bt = pad_app(fw)
    bt.poll(1)
    world.files[b'/tmp/q2-pad'] = b'1234'
    fw.mock('sleep_ms', lambda *_: world.files.pop(b'/tmp/q2-pad', None))
    fw.fn('addon_card_away', None)()
    assert pad(fw).relaunch == 1
    bt.poll(1, 500)
    assert bt.starts() == 1
    fw.mock('navigator_window_is_exist', lambda *_: 0)  # USB mode's page gone: the card is back
    world.ms += 3000
    fw.fn('addon__poll_one', None, C.POINTER(App))(C.pointer(pad(fw)))
    bt.poll(1, 500)
    assert bt.starts() == 2 and pad(fw).launched == 1


def test_the_app_store_replacing_the_bt_app_holds_its_start(fw):
    world, bt = pad_app(fw)
    sh = fw.var('netupdate__sh', Sh)
    apps(fw, b'me/q2-pad')
    sh.running, sh.job, sh.app = 1, JOB_INSTALL, 0  # an update replacing .pad's files (shelf_busy)
    assert fw.fn('shelf_busy', C.c_char_p)() == b'.pad'
    bt.poll(1)
    bt.poll(1, 500)
    assert bt.starts() == 0 and pad(fw).launched == 0
    sh.running = 0
    fw.fn('addon_forget', None, C.c_char_p)(b'.pad')
    bt.poll(1, 500)
    assert bt.starts() == 1


def test_bluetooth_leaves_wifi_and_plain_apps_alone_and_wifi_leaves_bt_apps(fw):
    world, bt = pad_app(fw, vpn=b'name=Tunnel\nwifi=1\n', foo=b'name=Foo\n')
    bt.poll(1)
    assert bt.starts() == 1 and world.of('system').count(RUN) == 0
    world.files[b'/tmp/q2-pad'] = b'1234'
    bt.up = 1
    bt.poll_fn()  # the link up: the Wi-Fi app's, not a second Pad
    assert bt.starts() == 1 and world.of('system').count(RUN) == 1
    assert fw.fn('addon_running', C.c_int)() == 0  # neither holds Smart Wi-Fi's radio


def poll_one(fw, a):
    fw.fn('addon__poll_one', None, C.POINTER(App))(C.pointer(a))


def retry(fw, a):
    """Retry (app_stop's restart): the app asked to end, and started again once its loop has gone."""
    fw.fn('addon__app_stop', None, C.POINTER(App), C.c_int)(C.pointer(a), 1)


def test_a_hidden_wifi_app_is_not_started_by_the_link(fw):
    """A hidden app is started only by Bluetooth (addon_follow_start): the link leaves a hidden wifi=1 app off."""
    world = card(fw, vpn=b'name=Tunnel\nwifi=1\nhidden=1\n')
    link = Link(fw, world)
    link.poll(1)
    link.poll(1, 500)
    assert link.starts() == 0 and world.of('system') == []


def test_an_app_that_says_wifi_and_bt_is_bluetooth_s_alone(fw):
    """bt wins (follows): Bluetooth starts an app that says both, and the link's long drop doesn't stop it."""
    world = card(fw, both=b'name=Both\nwifi=1\nbt=1\n')
    bt = Bt(fw, world)
    bt.poll(1)
    starts = lambda: world.of('system').count((b'Q2_APP_DIR=/mnt/mmc/.both /bin/sh /mnt/mmc/.both/run',))
    assert starts() == 1
    world.files[b'/tmp/q2-both'] = b'1234'
    bt.up = 1
    bt.poll_fn()  # the link up, so its long drop below stops the link's own apps
    bt.poll(1, 100)
    bt.poll(1, DOWN_MS)  # the link gone long enough to stop the link's apps
    assert starts() == 1 and bt.stops() == 0


def test_an_app_waiting_on_retry_is_started_by_its_own_poll_alone(fw):
    """A Retry-pending app is its own poll_one's to start once its old loop has gone, not the link's as well."""
    world, link = running_vpn(fw)
    vpn(fw).wifi_hold = 1
    retry(fw, vpn(fw))
    assert vpn(fw).wifi_hold == 0
    del world.files[b'/tmp/q2-vpn']  # the old loop gone
    link.poll(1, 500)
    world.ms += 500
    poll_one(fw, vpn(fw))
    link.poll(1, 500)
    assert link.starts() == 2


def test_a_long_drop_also_stops_an_app_waiting_on_retry(fw):
    """An app about to start again (Retry, its old loop still there) is stopped by a long drop as a running one is: once
    its loop goes it is not started again."""
    world, link = running_vpn(fw)
    retry(fw, vpn(fw))
    link.poll(0, 100)
    link.poll(0, DOWN_MS)
    del world.files[b'/tmp/q2-vpn']
    world.ms += 500
    poll_one(fw, vpn(fw))
    assert (link.starts(), link.stops()) == (1, 2)  # two stops: Retry's own, then the long drop's


def test_a_long_drop_sends_nothing_to_an_app_that_ended_itself(fw):
    """Only a running app, or one about to start again, is stopped: one that ended by itself gets no command."""
    world, link = vpn_app(fw)
    link.poll(1)
    world.ms += 20000  # its start window over, no pid file: it ended
    poll_one(fw, vpn(fw))
    link.poll(0, 100)
    link.poll(0, DOWN_MS)
    assert world.of('system') == [RUN]


def test_a_wifi_link_keeps_the_user_s_stop_of_a_bluetooth_app(fw):
    """A link forgets the user's stops of the link's apps only (addon_follow_release): a Bluetooth app's stays."""
    world, bt = pad_app(fw)
    bt.poll(1)
    world.files[b'/tmp/q2-pad'] = b'1234'
    fw.fn('addon_stop', None)()  # Stop Streaming Services
    del world.files[b'/tmp/q2-pad']
    bt.poll(1, 500)
    bt.poll(1, 500)
    bt.up = 1
    bt.poll_fn()  # Bt's poll keeps the link down: up for this pass only, a new link
    bt.poll(1, 500)
    assert bt.starts() == 1


def test_no_bt_apps_does_nothing(fw):
    world = card(fw, foo=b'name=Foo\n')
    bt = Bt(fw, world)
    bt.poll(1)
    bt.poll(0, 500)
    bt.poll(0, 500)
    assert world.of('system') == []
