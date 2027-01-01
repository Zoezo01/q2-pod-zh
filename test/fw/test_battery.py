"""battery.c: Battery History's record on the flash (a fall appends, an unplug starts again, its bound, a reload,
a damaged file), the log it exports to the card, the rows of its page and the graph over them."""
import calendar
import ctypes as C
import struct
import time

import pytest

from conftest import O, Config, Files
from test_peq_page import Canvas  # the EQ graph's canvas: the rectangles filled and the texts drawn

RECORD, LOG = '/mnt/data/q2-battery', '/mnt/mmc/battery-log.txt'
VOLTAGE = '/sys/devices/i2c-0/0-0062/cw2015_voltage'
MAGIC, ROWS = 0x31484251, 100
PAGE, EVT_CLICK = 0x7000, O['EVT_CLICK']
SEL, COUNT = b'_ringnav_index', b'_ringnav_count'
NOON = calendar.timegm((2026, 11, 11, 12, 0, 0))  # the clock in UTC, as localtime here reads it
MOUNTS = b'/dev/mmcblk0p1 /mnt/mmc vfat rw 0 0\n'


class Q2:
    """The flash and card's files, the wall clock (UTC as the local time), the cable and the level."""
    def __init__(self, fw, files=None):
        self.fw, self.files, self.now = fw, Files(fw, files), NOON
        fw.mock('fw_time', lambda *_: self.now)
        fw.mock('fw_localtime_r', self.local)
        self.tick = fw.fn('battery_tick', None, C.c_int, C.c_int)

    def local(self, at, out, *_):
        tm = time.gmtime(C.c_long.from_address(at).value)
        for k, v in enumerate([tm.tm_sec, tm.tm_min, tm.tm_hour, tm.tm_mday, tm.tm_mon - 1, tm.tm_year - 1900]):
            C.c_int.from_address(out + 4 * k).value = v
        return out

    def poll(self, level, cable=0, minutes=0):
        """charge_poll's pass, minutes after the last."""
        self.now += 60 * minutes
        self.tick(level, cable)

    def rows(self):
        """The record on the flash: [(time, level)]."""
        data = self.files.files[RECORD]
        magic, n = struct.unpack_from('<II', data)
        assert magic == MAGIC and len(data) == 8 + 10 * ROWS
        return [struct.unpack_from('<II', data, 8 + 8 * k) for k in range(n)]

    def reboot(self):
        """A power-off and on: the payload's memory zeroed, the flash kept."""
        bh = C.c_char.in_dll(self.fw.lib, 'battery__bh')
        C.memset(C.addressof(bh), 0, self.fw.sizes['battery__bh'])

    def log(self):
        out = C.create_string_buffer(8192)
        n = self.fw.fn('battery_log', C.c_uint, C.c_char_p, C.c_uint)(out, len(out))
        return out.raw[:n].decode()


@pytest.fixture
def q2(fw):
    return Q2(fw)


@pytest.fixture
def estimate(fw):
    fw.var('fw_ctx_g_power_chargestate', C.c_int).value = 1
    fw.mock('toolsGetChargeStatus', lambda *_: 1)
    minutes = fw.fn('battery__charge_minutes', C.c_uint, C.c_int, C.c_int, C.c_int)
    now = 0xffff0000  # the monotonic millisecond counter will wrap
    fw.mock('time_now_ms', lambda *_: now & 0xffffffff)

    def sample(level, seconds=60, cable=1, target=80):
        nonlocal now
        now += seconds * 1000
        return minutes(level, cable, target)
    return sample


def test_the_estimate_needs_two_rises_and_uses_only_the_last_four_steps(estimate):
    assert estimate(70, 0) == estimate(71, 20) == estimate(72, 39) == 0
    assert estimate(73, 1) == 3  # 7% left at 3% a minute, rounded up
    assert estimate(73, 30) == 3  # a repeated level does not advance the window
    assert estimate(74, 30) == 4  # 71 to 74 took 100 seconds
    assert estimate(76, 60) == 3  # 72 to 76 took 121 seconds
    assert estimate(80) == 0


def test_an_hour_s_charge_is_estimated_from_its_last_steps_alone(estimate):
    for level in range(20, 60):
        estimate(level, 120)  # two minutes a percent, then one
    assert [estimate(level, 60) for level in range(60, 71)][3:] == list(range(17, 9, -1))


@pytest.mark.parametrize('reason', ['unplug', 'held', 'otg', 'full', 'invalid', 'fall', 'stall',
                                    'discharging', 'unreadable'])
def test_an_interrupted_charge_needs_fresh_readings(fw, st, estimate, reason):
    assert [estimate(i) for i in (60, 61, 62)] == [0, 0, 18]
    # Stock can leave its cached state at Charging while the charger reports Discharging.
    status = {'full': 2, 'discharging': -1, 'unreadable': 0}.get(reason, 1)
    fw.mock('toolsGetChargeStatus', lambda *_: status)
    otg = fw.var('g_last_otgid', C.c_ubyte)
    st('charge_held').value = reason == 'held'
    otg.value = reason == 'otg'
    assert estimate({'fall': 61, 'invalid': 0}.get(reason, 62),
                    900 if reason == 'stall' else 60, cable=reason != 'unplug') == 0
    status, st('charge_held').value, otg.value = 1, 0, 0
    assert estimate(63) == 0
    assert estimate(64) == (16 if reason == 'stall' else 11 if reason == 'fall' else 0)


def test_each_fall_of_a_percent_is_a_row_and_one_write(fw, q2):
    q2.poll(90)
    q2.poll(90, minutes=5)
    q2.poll(89, minutes=5)
    q2.poll(89, minutes=5)
    q2.poll(87, minutes=5)
    assert q2.rows() == [(NOON, 90), (NOON + 600, 89), (NOON + 1200, 87)]  # a fall of two is one row
    assert len([a for _, a in fw.calls('fw_rename') if C.string_at(a[1]) == RECORD.encode()]) == 3


def test_a_level_back_up_a_little_is_no_row_and_no_write(fw, q2):
    q2.poll(80)
    q2.poll(79, minutes=1)
    writes = len(fw.calls('fw_rename'))
    q2.poll(81, minutes=1)  # the gauge's rebound
    q2.poll(79, minutes=1)
    assert q2.rows() == [(NOON, 80), (NOON + 60, 79)] and len(fw.calls('fw_rename')) == writes
    q2.poll(78, minutes=1)
    assert q2.rows()[-1] == (NOON + 240, 78)


def test_charging_keeps_the_history_and_the_unplug_starts_a_new_one(q2):
    q2.poll(50)
    q2.poll(40, minutes=60)
    q2.poll(60, cable=1, minutes=30)
    q2.poll(95, cable=1, minutes=60)
    assert q2.rows() == [(NOON, 50), (NOON + 3600, 40)]  # kept while on the charger
    q2.poll(95, minutes=1)
    assert q2.rows() == [(NOON + 9060, 95)]


def test_a_charge_no_larger_than_a_rebound_still_starts_a_new_history_at_the_unplug(q2):
    q2.poll(50)
    q2.poll(40, minutes=60)
    q2.poll(41, cable=1, minutes=5)  # on the charger for a moment
    q2.poll(41, minutes=1)
    assert q2.rows() == [(NOON + 3960, 41)]


def test_a_boot_on_the_charger_starts_at_the_unplug(q2):
    q2.poll(70, cable=1)
    assert RECORD not in q2.files.files
    q2.poll(71, minutes=10)
    assert q2.rows() == [(NOON + 600, 71)]


def test_a_full_discharge_stays_inside_its_bound(q2):
    for level in range(100, 0, -1):
        q2.poll(level, minutes=6)
        q2.poll(level + 2, minutes=1)  # rebounds never add a row
    assert [p for _, p in q2.rows()] == list(range(100, 0, -1))
    q2.poll(0, minutes=6)  # not a level: demo powers off first
    assert len(q2.rows()) == ROWS


def test_the_history_survives_a_power_off(q2):
    q2.poll(60)
    q2.poll(59, minutes=10)
    q2.reboot()
    q2.poll(60, minutes=30)  # rested, the level reads a little higher
    q2.poll(58, minutes=5)
    assert q2.rows() == [(NOON, 60), (NOON + 600, 59), (NOON + 2700, 58)]


@pytest.mark.parametrize('restart', [False, True])
def test_a_refused_history_write_recovers_on_the_next_drop_and_exports_after_reboot(fw, q2, restart):
    fw.var('g_time24h_flag', C.c_ubyte).value = 1
    q2.poll(60)
    q2.poll(59, minutes=10)
    original = q2.files.files[RECORD]
    q2.files.fail_rename = True
    attempts = len(fw.calls('fw_rename'))
    q2.poll(58, minutes=10)
    assert [C.string_at(a[1]) for _, a in fw.calls('fw_rename')[attempts:]] == [RECORD.encode()]
    assert q2.files.files[RECORD] == original
    assert q2.log().endswith('58% | 12:20\n')

    if restart:
        q2.reboot()  # only the first two samples reached flash
    q2.files.fail_rename = False
    q2.poll(57, minutes=10)
    rows = [(NOON, 60), (NOON + 600, 59)]
    if not restart:
        rows.append((NOON + 1200, 58))
    assert q2.rows() == rows + [(NOON + 1800, 57)]

    q2.reboot()
    q2.poll(57)
    q2.files.files['/proc/mounts'] = MOUNTS
    page = Page(fw)
    page.open()
    page.tap(0)
    expected = '11 Nov 2026\n60% | 12:00\n59% | 12:10\n'
    if not restart:
        expected += '58% | 12:20\n'
    assert page.toasts == ['Saved to battery-log.txt']
    assert q2.files.files[LOG] == (expected + '57% | 12:30\n').encode()
    assert LOG + '.tmp' not in q2.files.files


def test_a_charge_while_powered_off_starts_again(q2):
    q2.poll(30)
    q2.reboot()
    q2.poll(80, minutes=120)
    assert q2.rows() == [(NOON + 7200, 80)]


@pytest.mark.parametrize('damage', [
    lambda d: d[:-1],  # short
    lambda d: struct.pack('<I', 0) + d[4:],  # another layout
    lambda d: d[:4] + struct.pack('<I', ROWS + 1) + d[8:],  # more rows than it holds
    lambda d: d[:8 + 8 * 1 + 4] + struct.pack('<I', 61) + d[8 + 8 * 2:],  # a level that rose
    lambda d: d[:12] + struct.pack('<I', 101) + d[16:],  # over 100%
    lambda d: d[:8 + 8 * 1 + 4] + struct.pack('<I', 0) + d[8 + 8 * 2:],  # a level of 0%
])
def test_a_damaged_record_is_ignored_and_the_next_poll_starts_again(fw, damage):
    first = Q2(fw)
    first.poll(60)
    first.poll(59, minutes=10)
    q2 = Q2(fw, {RECORD: damage(first.files.files[RECORD])})
    first.reboot()
    fw.fn('battery__bh_load', None)()
    assert q2.log() == ''  # dropped whole
    q2.poll(58, minutes=20)
    assert q2.rows() == [(NOON + 1200, 58)]


def test_voltage_is_optional_and_kept_with_the_drop_across_a_reboot(q2):
    q2.poll(99)
    q2.files.files[RECORD] = q2.files.files[RECORD][:8 + 8 * ROWS]  # the previous QBH1 layout
    q2.reboot()
    q2.files.files[VOLTAGE] = b'4156'
    q2.poll(98, minutes=10)
    q2.files.files[VOLTAGE] = b'4090\n'
    q2.poll(98, minutes=10)
    q2.reboot()
    q2.poll(97, minutes=10)
    assert q2.rows() == [(NOON, 99), (NOON + 600, 98), (NOON + 1800, 97)]
    assert q2.log().splitlines()[1:] == ['99% | 12:00 PM', '98% | 12:10 PM | 4156 mV', '97% | 12:30 PM | 4090 mV']


@pytest.mark.parametrize('bad', [b'', b'0', b'410x', b'-410', b'4.10', b'38000', b'9999', b'4100\nx'])
def test_bad_voltage_preserves_the_plain_log(q2, bad):
    q2.files.files[VOLTAGE] = bad
    q2.poll(90)
    assert q2.log().endswith('90% | 12:00 PM\n')


@pytest.mark.parametrize('mv', [1999, 5001, 65535])
def test_a_bad_saved_voltage_loses_only_that_reading(q2, mv):
    q2.files.files[VOLTAGE] = b'4100\n'
    q2.poll(90)
    q2.poll(89, minutes=10)
    data = bytearray(q2.files.files[RECORD])
    struct.pack_into('<H', data, 8 + 8 * ROWS, mv)
    q2.files.files[RECORD] = bytes(data)
    q2.reboot()
    q2.poll(89)
    assert q2.log().splitlines()[1:] == ['90% | 12:00 PM', '89% | 12:10 PM | 4100 mV']


def test_a_voltage_read_error_after_four_digits_omits_the_voltage(fw, q2):
    q2.files.files[VOLTAGE] = b'4100'
    fw.mock('fw_ferror', lambda *_: 1)
    q2.poll(90)
    assert q2.log().endswith('90% | 12:00 PM\n') and not q2.files.open


def test_the_log_dates_each_day_over_its_rows(fw, q2):
    q2.poll(99)
    q2.poll(98, minutes=75)
    q2.poll(97, minutes=12 * 60)  # 01:15 the next day
    fw.var('g_time24h_flag', C.c_ubyte).value = 1
    assert q2.log() == '11 Nov 2026\n99% | 12:00\n98% | 13:15\n\n12 Nov 2026\n97% | 01:15\n'
    fw.var('g_time24h_flag', C.c_ubyte).value = 0
    assert q2.log().split('\n')[1:3] == ['99% | 12:00 PM', '98% | 1:15 PM']


def test_the_log_dates_the_same_day_of_another_month_or_year(fw, q2):
    fw.var('g_time24h_flag', C.c_ubyte).value = 1
    q2.poll(99)
    q2.poll(98, minutes=30 * 24 * 60)
    q2.poll(97, minutes=365 * 24 * 60)
    assert q2.log() == '11 Nov 2026\n99% | 12:00\n\n11 Dec 2026\n98% | 12:00\n\n11 Dec 2027\n97% | 12:00\n'


def test_a_12_hour_clock_reads_midnight_as_12_am_and_the_morning_as_am(fw, q2):
    q2.now = NOON - 12 * 3600
    q2.poll(99)
    q2.poll(98, minutes=9 * 60 + 5)
    fw.var('g_time24h_flag', C.c_ubyte).value = 0
    assert q2.log().split('\n')[1:3] == ['99% | 12:00 AM', '98% | 9:05 AM']


def test_a_clock_never_set_logs_the_time_since_the_start(q2):
    q2.now = 3600
    q2.poll(99)
    q2.poll(98, minutes=75)
    assert q2.log() == 'Clock not set: times since the start\n99% | +0:00\n98% | +1:15\n'


def test_a_clock_lost_after_the_start_logs_no_time_for_the_rows_since(fw, q2):
    fw.var('g_time24h_flag', C.c_ubyte).value = 1
    q2.poll(99)
    q2.now = 3600  # back at 1970: neither a time of day nor a time since the start
    q2.poll(98)
    assert q2.log() == '11 Nov 2026\n99% | 12:00\n98% | --:--\n'


def xs(fw, q2):
    """bh_x for each row and for now, over a plot from 0 to 300."""
    x = fw.fn('battery__bh_x', C.c_int, C.c_uint, C.c_int, C.c_int, C.c_uint, C.c_int)
    rows = q2.rows()
    sets = [a >= 1600000000 for a, _ in rows]  # CLOCK_SET's side
    forward = int(all(b >= a for (a, _), (b, _) in zip(rows, rows[1:])) and len(set(sets)) == 1)
    return [x(i, 0, 300, q2.now, forward) for i in range(len(rows) + 1)]


def test_the_graph_spreads_rows_kept_while_the_clock_was_unset_once_it_is_set(fw, q2):
    q2.now = 3600
    for k, level in enumerate((90, 80, 70)):
        q2.poll(level, minutes=60 * bool(k))
    q2.now = NOON  # the clock set since: now is no measure of these rows
    assert xs(fw, q2) == [0, 150, 300, 300]


@pytest.mark.parametrize('hours, now, expected', [
    ((0, 1), 3, [0, 100, 300]),
    ((0, 1), .5, [0, 300, 300]),  # the clock was put back
    ((0, 20), 30, [0, 200, 300]),
    ((0, 200 * 24), 400 * 24, [0, 150, 300]),  # 200 days in seconds, x 300, is past 32 bits
    ((0,), 0, [0, 300]),  # no time passed yet: evenly by row
])
def test_the_graph_runs_by_time_up_to_now(fw, q2, hours, now, expected):
    for k, hour in enumerate(hours):
        q2.now = NOON + 3600 * hour
        q2.poll(90 - 10 * k)
    q2.now = NOON + int(3600 * now)
    assert xs(fw, q2) == expected


class Page:
    """Battery & Charging's Battery History page on stubs: its rows' labels, a row's tap and the toasts."""
    def __init__(self, fw):
        self.fw, self.texts, self.children, self.items, self.toasts, self.boxes = fw, {}, {}, [], [], {}
        self.buffers, self.lists = [], []
        fw.mock('window_create', lambda *_: PAGE)
        self.top = PAGE  # the window on top: a toast's, while its modal loop runs
        fw.mock('window_manager_get_top_window', lambda *_: self.top)
        fw.mock('list_view_create', lambda parent, x, y, w, h, *_: self.widget(x, y, w, h))
        fw.mock('scroll_view_create', self.scroll)
        fw.mock('list_item_create', lambda *_: self.items.append(self.widget()) or self.items[-1])
        fw.mock('hscroll_label_create', self.label)
        fw.mock('widget_set_text_utf8', lambda w, s, *_: self.texts.__setitem__(w, C.string_at(s).decode()))
        self.props = {}
        fw.mock('widget_get_prop_int', self.prop)
        fw.mock('widget_set_prop_int', lambda w, key, v, *_: self.props.__setitem__((w, C.string_at(key)), C.c_int(v).value))
        fw.mock('widget_move_resize', lambda w, x, y, width, h, *_: self.boxes.__setitem__(w, (x, y, width, h)))
        fw.mock('widget_factory_create_widget', self.made)
        fw.mock('navigator_to_with_context', lambda page, info, *_: self.toasts.append(C.string_at(info + 8).decode()))
        fw.mock('navigator_window_is_exist', lambda *_: 0)
        fw.mock('fw_statfs', self.statfs)
        self.free = 64 << 20

    def widget(self, x=0, y=0, w=0, h=0):
        self.buffers.append(C.create_string_buffer(0x400))
        p = C.addressof(self.buffers[-1])
        struct.pack_into('<iiii', self.buffers[-1], 0, x, y, w, h)
        self.boxes[p] = (x, y, w, h)
        return p

    def scroll(self, parent, x, y, w, h, *_):
        self.items.clear()
        p = self.widget(x, y, w, h)
        self.lists.append(p)
        C.c_void_p.from_address(p + O['W_PARENT']).value = parent
        return p

    def made(self, factory, kind, parent, x, y, *_):
        """The graph's view: its height is a seventh argument, which a stub doesn't pass on."""
        self.graph = self.widget(x, y)
        return self.graph

    def label(self, parent, *_):
        p = self.widget()
        self.children.setdefault(parent, []).append(p)
        return p

    def prop(self, w, key, default, *_):
        name = C.string_at(key)
        return 290 if name == b'h' else self.props.get((w, name), C.c_int(default).value)

    @property
    def view(self):
        """The list's scroll view, the latest built."""
        return self.lists[-1]

    def statfs(self, path, out, *_):
        C.c_uint.from_address(out + 4).value, C.c_uint.from_address(out + 28).value = 1, self.free
        return 0

    def open(self):
        assert self.fw.fn('battery_history', C.c_int, C.c_void_p, C.c_void_p)(None, None) == 0

    @property
    def captions(self):
        return [self.texts.get(self.children[item][0]) for item in self.items]

    def tap(self, row):
        (fn, ctx), = [(a[2], a[3]) for _, a in self.fw.calls('widget_on') if a[0] == self.items[row] and a[1] == EVT_CLICK]
        return C.CFUNCTYPE(C.c_int, C.c_void_p, C.c_void_p)(fn)(ctx, None)


def test_the_page_lists_export_then_each_row_a_day_s_first_dated(fw, q2):
    fw.var('g_time24h_flag', C.c_ubyte).value = 1
    q2.poll(99)
    q2.poll(98, minutes=12 * 60 + 30)
    page = Page(fw)
    page.open()
    assert page.captions == ['Export Log', '99% | 12:00, 11 Nov', '98% | 00:30, 12 Nov']
    graph = [a for _, a in fw.calls('widget_factory_create_widget')]
    assert len(graph) == 1 and graph[0][2] == PAGE  # over the list, which starts below it
    gy = graph[0][4]
    (x, y, w, h), = [page.boxes[a[0]] for _, a in fw.calls('widget_move_resize') if a[0] in page.boxes]  # the list
    assert y > gy and y + h <= 290 and h >= 48  # under the graph, to the page's foot at most


def paint(fw, widget):
    """ringnav_paint's call for one widget, on a canvas of its own."""
    canvas = Canvas(fw)
    fw.fn('battery_paint', None, C.c_void_p, C.c_void_p)(widget, canvas.p)
    return canvas


def graph(fw, page):
    """The open page's graph painted 220 px high, 20 of them its margins, so 2 px a percent: its three
    guide lines top to bottom, each row's level line left to right and the steps between them, as (x, y, w, h),
    and the canvas."""
    C.c_int.from_address(page.graph + O['W_H']).value = 220
    canvas = paint(fw, page.graph)
    guides = sorted((r[1:] for r in canvas.rects if r[4] == 1), key=lambda r: r[1])
    levels = sorted((r[1:] for r in canvas.rects if r[4] == 2), key=lambda r: r[0])
    steps = sorted(r[1:] for r in canvas.rects if r[3] == 2 and r[4] > 2)
    return guides, levels, steps, canvas


def test_the_graph_steps_down_through_each_level_from_the_start_to_now(fw, q2):
    q2.poll(90)
    q2.poll(60, minutes=60)
    q2.now += 2 * 3600  # the second level has held twice as long as the first did
    page = Page(fw)
    page.open()
    (top, half, bottom), (first, last), steps, canvas = graph(fw, page)
    assert {text[0] for text in canvas.texts} == {'100%', '50%', '0%'}
    assert top[1] + 200 == half[1] + 100 == bottom[1] and top[0] == half[0] == bottom[0]
    left, width = top[0], top[2]
    assert [bottom[1] - (y + 1) for _, y, _, _ in (first, last)] == [180, 120]  # each line's middle at its level
    # from the plot's left edge to its right, the one step down a third of the way along
    assert first[0] == left and first[0] + first[2] - 1 == last[0] == left + width // 3
    assert last[0] + last[2] - 1 == left + width
    assert [(x + 1, y, y + h - 2) for x, y, _, h in steps] == [(last[0], first[1], last[1])]
    assert canvas.fill == canvas.lcd_fill  # the LCD's own fill back


@pytest.mark.parametrize('clock', [
    (3600, 7200, NOON, NOON + 3600),  # set mid-history
    (NOON, NOON + 3600, NOON - 3600, NOON + 1800),  # put back to an hour before the start, then on past it
])
def test_the_graph_spaces_the_rows_evenly_when_their_times_don_t_run_forward_on_one_clock(fw, q2, clock):
    for at, level in zip(clock, (90, 80, 70, 60)):
        q2.now = at
        q2.poll(level)
    page = Page(fw)
    page.open()
    (top, _, _), levels, _, _ = graph(fw, page)
    assert [x - top[0] for x, _, _, _ in levels] == [k * top[2] // 4 for k in range(4)]


def test_only_the_open_page_s_graph_is_painted_on(fw, q2):
    q2.poll(90)
    page = Page(fw)
    page.open()
    canvas = paint(fw, page.view)  # ringnav_paint passes every widget
    assert not canvas.rects and not canvas.texts
    (fn, ctx), = [(a[2], a[3]) for _, a in fw.calls('widget_on') if a[0] == PAGE and a[1] == O['EVT_DESTROY']]
    C.CFUNCTYPE(C.c_int, C.c_void_p, C.c_void_p)(fn)(ctx, None)
    for widget in (page.graph, None):  # the page gone, its graph's widget may be another's by now
        assert not paint(fw, widget).rects


def test_no_history_says_to_unplug(fw, q2):
    q2.poll(70, cable=1)
    page = Page(fw)
    page.open()
    assert page.items == [] and 'Unplug to start' in page.texts.values()
    assert not fw.calls('widget_factory_create_widget')  # no graph


@pytest.mark.parametrize('usb, mounted, free, said', [
    (0, 1, 64 << 20, 'Saved to battery-log.txt'),
    (1, 1, 64 << 20, 'The card is in use over USB'),
    (0, 0, 64 << 20, 'Storage unavailable'),
    (0, 1, 1000, 'The card is full'),
])
def test_export_writes_the_log_whole_or_says_why_not(fw, q2, usb, mounted, free, said):
    q2.poll(99)
    q2.poll(98, minutes=60)
    page = Page(fw)
    page.free = free
    fw.mock('navigator_window_is_exist', lambda name, *_: usb and C.string_at(name) == b'usbmode_page')
    if mounted:
        q2.files.files['/proc/mounts'] = MOUNTS
    page.open()
    page.tap(0)
    assert page.toasts == [said]
    assert q2.files.files.get(LOG) == (q2.log().encode() if usb == 0 and mounted and free > 1000 else None)
    assert LOG + '.tmp' not in q2.files.files


def test_an_export_the_card_refuses_leaves_no_temporary_file(fw, q2):
    q2.poll(99)
    page = Page(fw)
    q2.files.files['/proc/mounts'] = MOUNTS
    q2.files.fail_rename = True
    page.open()
    page.tap(0)
    assert page.toasts == ["Couldn't save"] and not {LOG, LOG + '.tmp'} & set(q2.files.files)


def test_an_export_the_card_refuses_is_never_called_saved_for_the_log_before_it(fw, q2):
    q2.poll(99)
    page = Page(fw)
    q2.files.files['/proc/mounts'] = MOUNTS
    page.open()
    page.tap(0)
    first = q2.files.files[LOG]
    q2.poll(98)
    q2.files.fail_rename = True
    page.tap(0)
    assert page.toasts[1:] == ["Couldn't save"] and q2.files.files[LOG] == first and LOG + '.tmp' not in q2.files.files


@pytest.mark.parametrize('fails', [False, True])
def test_an_export_says_saved_once_the_log_is_on_the_card_under_its_name(fw, q2, fails):
    """The toast is when the card comes out: the log's first cluster and size are written with its new name's inode,
    which only a sync under that name does at once."""
    q2.poll(99)
    page = Page(fw)
    q2.files.files['/proc/mounts'] = MOUNTS
    page.open()
    events = []
    rename = fw.fn('fw_rename', C.c_int, C.c_char_p, C.c_char_p)
    fw.mock('fw_fsync', lambda *_: events.append(('sync', LOG in q2.files.files)) or -(fails and LOG in q2.files.files))
    page.tap(0)
    assert events == [('sync', False), ('sync', True)] and q2.files.files[LOG] == q2.log().encode()
    assert page.toasts == ["Couldn't save" if fails else 'Saved to battery-log.txt']


def test_every_row_takes_the_wheel(fw, q2):
    """ringnav's wheel and Centre go only to rows with a click handler: each history row needs one too."""
    q2.poll(99)
    q2.poll(98, minutes=10)
    page = Page(fw)
    page.open()
    clicks = {a[0]: a[2] for _, a in fw.calls('widget_on') if a[1] == EVT_CLICK}
    assert len(page.items) == 3 and all(clicks.get(item) for item in page.items)
    assert page.tap(2) == 0 and page.toasts == []  # a history row's Centre does nothing


def lit(fw, on):
    fw.var('g_backlight_status', C.c_ubyte).value = on


@pytest.mark.parametrize('interruption', [None, 'discharging', 'replug'])
def test_the_charge_poll_updates_battery_history_for_the_current_target(fw, st, q2, interruption):
    lit(fw, 1)
    cable = fw.var('g_usbdet_value', C.c_ubyte)
    level = fw.var('fw_ctx_g_power_capacity', C.c_int)
    fw.var('fw_ctx_g_power_chargestate', C.c_int).value = 1
    fw.mock('toolsGetChargeStatus', lambda *_: 1)
    fw.mock('time_now_ms', lambda *_: (q2.now - NOON) * 1000)
    poll = fw.fn('system__charge_poll', None)
    Config(fw, CHARGELIMIT=b'1')
    cable.value = 1
    if interruption == 'replug':
        fw.mock('stock_usb_detect_trampoline', lambda *_: cable.value)
        fw.fn('ringnav_usb_config', C.c_int)()
    page = Page(fw)
    page.open()
    for pct in (70, 71, 72):
        q2.now += 60
        level.value = pct
        poll()
    assert 'About 8 min to 80%' in page.texts.values()
    st('charge_once').value = 1
    q2.now += 5
    poll()
    assert 'About 28 min to 100%' in page.texts.values() and RECORD not in q2.files.files
    if interruption == 'discharging':
        fw.mock('toolsGetChargeStatus', lambda *_: -1)
        page.texts.clear()
        q2.now += 5
        poll()
        assert 'Unplug to start' in page.texts.values() and RECORD not in q2.files.files
    if interruption == 'replug':
        # USB saw both edges, but the UI still sees a charging cable and the same level.
        detect = fw.fn('ringnav_usb_detect', C.c_int)
        for connected in (0, 1):
            cable.value = connected
            detect()
        page.texts.clear()
        q2.now += 1
        poll()
        assert not st('charge_once').value and 'Unplug to start' in page.texts.values()
        level.value = 73
        q2.now += 60
        poll()
        assert not any('min to' in text for text in page.texts.values())
        level.value = 74
        q2.now += 60
        poll()
        assert 'About 6 min to 80%' in page.texts.values() and RECORD not in q2.files.files
    builds = len(page.lists)
    cable.value = 0
    q2.now += 5
    poll()
    assert page.captions[0] == 'Export Log' and q2.rows() == [(q2.now, 74 if interruption == 'replug' else 72)]
    assert len(page.lists) == builds + 1


def charging(fw, q2):
    """Battery History open while the Q2 charges."""
    lit(fw, 1)
    fw.mock('toolsGetChargeStatus', lambda *_: 1)
    fw.mock('time_now_ms', lambda *_: (q2.now - NOON) * 1000)
    page = Page(fw)
    page.open()
    return page


def test_the_estimate_follows_a_change_of_the_charge_limit(fw, st, q2):
    Config(fw, CHARGELIMIT=b'1')
    st('charge_once').value = 1  # to full this once
    page = charging(fw, q2)
    for level in (70, 71, 72):
        q2.poll(level, cable=1, minutes=1)
    assert 'About 28 min to 100%' in page.texts.values()
    builds = len(page.lists)
    q2.poll(72, cable=1, minutes=1)
    assert len(page.lists) == builds  # nothing new: the page stays
    st('charge_once').value = 0
    q2.poll(73, cable=1, minutes=9)  # the same 28 minutes, now to the limit
    assert 'About 28 min to 80%' in page.texts.values() and len(page.lists) == builds + 1


@pytest.mark.parametrize('level', [0, 101])
def test_an_unplug_with_no_real_level_takes_the_estimate_down_and_records_nothing(fw, q2, level):
    page = charging(fw, q2)
    for pct in (70, 71, 72):
        q2.poll(pct, cable=1, minutes=1)
    assert 'About 28 min to 100%' in page.texts.values()
    builds = len(page.lists)
    page.texts.clear()
    q2.poll(level)
    assert 'Unplug to start' in page.texts.values() and len(page.lists) == builds + 1
    assert RECORD not in q2.files.files
    q2.poll(72)
    assert q2.rows() == [(q2.now, 72)]


def test_the_rows_recorded_stay_listed_under_the_estimate_while_charging(fw, q2):
    q2.poll(50)
    page = charging(fw, q2)
    q2.poll(70, cable=1, minutes=1)
    q2.poll(71, cable=1, minutes=1)
    page.texts.clear()
    q2.poll(72, cable=1, minutes=1)
    assert 'About 28 min to 100%' in page.texts.values() and 'Battery History' not in page.texts.values()
    assert page.captions == ['Export Log', '50% | 12:00 PM, 11 Nov']


def test_a_new_row_shows_on_the_open_page_where_the_wheel_left_it(fw, q2):
    lit(fw, 1)
    q2.poll(99)
    q2.poll(98, minutes=10)
    page = Page(fw)
    page.open()
    view = page.view
    page.props[view, SEL], page.props[view, b'yoffset'] = 2, 48
    builds = len(page.lists)
    q2.poll(98, minutes=5)  # nothing new: the page stays
    assert len(page.lists) == builds
    q2.poll(97, minutes=5)
    assert page.captions[1:] == ['99% | 12:00 PM, 11 Nov', '98% | 12:10 PM', '97% | 12:20 PM'] and page.view != view
    assert page.props[page.view, SEL] == 2 and page.props[page.view, COUNT] == 4
    assert [a[:3] for _, a in fw.calls('scroll_view_set_offset')][-1] == (page.view, 0, 48)
    assert len([a for _, a in fw.calls('widget_factory_create_widget')]) == 2  # the graph drawn again


def test_a_row_while_dark_shows_at_the_first_lit_poll(fw, q2):
    lit(fw, 1)
    q2.poll(99)
    page = Page(fw)
    page.open()
    lit(fw, 0)
    builds = len(page.lists)
    q2.poll(98, minutes=10)
    q2.poll(98, minutes=1)
    assert len(page.lists) == builds  # nothing drawn while the screen is off
    lit(fw, 1)
    q2.poll(98, minutes=1)
    assert len(page.lists) == builds + 1 and page.captions[-1] == '98% | 12:10 PM'
    q2.poll(98, minutes=1)
    assert len(page.lists) == builds + 1  # once


def test_a_closed_page_is_not_drawn(fw, q2):
    lit(fw, 1)
    q2.poll(99)
    page = Page(fw)
    page.open()
    (fn, ctx), = [(a[2], a[3]) for _, a in fw.calls('widget_on') if a[0] == PAGE and a[1] == O['EVT_DESTROY']]
    C.CFUNCTYPE(C.c_int, C.c_void_p, C.c_void_p)(fn)(ctx, None)
    builds = len(page.lists)
    q2.poll(98, minutes=10)
    assert len(page.lists) == builds


def test_a_row_while_the_export_toast_is_up_waits_for_the_toast(fw, q2):
    """toast()'s modal loop polls the battery under Export Log's own click: the clicked row must not be freed."""
    lit(fw, 1)
    q2.poll(99)
    page = Page(fw)
    q2.files.files['/proc/mounts'] = MOUNTS
    page.open()
    builds = len(page.lists)

    def toast(*_):
        page.top = 0x9000  # the toast's window
        q2.poll(98, minutes=10)  # a percent falls under it
        assert len(page.lists) == builds  # the rows stay
        page.top = PAGE
        return 0
    fw.mock('navigator_to_with_context', toast)
    page.tap(0)
    q2.poll(98, minutes=1)  # the first poll after the toast
    assert len(page.lists) == builds + 1 and page.captions[-1] == '98% | 12:10 PM'
    q2.poll(98, minutes=1)
    assert len(page.lists) == builds + 1
