"""patch/wifi_name.c: a network's name decodes the way wpa_supplicant's printf escapes read back (a doubled
backslash, an escaped quote, a hex byte and the control escapes), and a saved name's or password's closing quote is
the last one on its config line. A name without an escape or a quote comes out byte for byte. A name from a scan
line keeps the line's newline, which stock's caller drops (test/patch.py runs stock's code around it)."""
import ctypes as C

import pytest


def scan(fw, text):
    dst = C.create_string_buffer(129)
    fw.fn('wifi_name_scan', None, C.c_char_p, C.c_char_p)(text, dst)
    return dst.value


@pytest.mark.parametrize('text, want', [
    (b'plain name', b'plain name'),
    (b"Tom's 'Home' & co", b"Tom's 'Home' & co"),
    (b'Sam\\xe2\\x80\\x99s iPhone', 'Sam’s iPhone'.encode()),
    (b'\\xe4\\xb8\\xad\\xe6\\x96\\x87', '中文'.encode()),
    (b'\\xc4\\xe3\\xd3\\xc3', b'\xc4\xe3\xd3\xc3'),
    (b'\\xE2\\x80\\x99', '’'.encode()),
    (b'a\\\\b', b'a\\b'),
    (b'a\\"b', b'a"b'),
    (b'\\"Home\\"', b'"Home"'),
    (b'\\\\xe2', b'\\xe2'),
    (b'x\\ty', b'x\ty'),
    (b'x\\ey', b'x\x1by'),
    (b'\\q', b'\\q'),
    (b'\\xZZ', b'\\xZZ'),
    (b'\\x4', b'\\x4'),
    (b'end\\', b'end\\'),
    (b'a\\x00b', b'a'),
    (b'a\\nb', b'a'),
    (b'a\nb', b'a\n'),
    (b'Home\n', b'Home\n'),
    (b'a\\x00b\n', b'a\n'),
    (b'a\\nb\n', b'a\n'),
    (b'a\\\n', b'a\\\n'),
    (b'\n', b'\n'),
    (b'', b''),
    (b'\\x41' * 40, b'A' * 40),
    (b'a\\rb', b'a'),
    (b'a' * 200, b'a' * 127),
    (b'a' * 200 + b'\n', b'a' * 127 + b'\n'),
])
def test_scan_names_decode(fw, text, want):
    assert scan(fw, text) == want


def test_a_name_decoded_over_a_longer_one_is_its_own(fw):
    dst = C.create_string_buffer(129)
    decode = fw.fn('wifi_name_scan', None, C.c_char_p, C.c_char_p)
    decode(b'The longer network name\n', dst)
    decode(b'Home\n', dst)
    assert dst.value == b'Home\n'


def close(fw, line, at):
    base = C.create_string_buffer(line)
    ret = fw.fn('wifi_name_close', C.c_void_p, C.c_void_p)(C.addressof(base) + at)
    return None if ret is None else ret - C.addressof(base)


def test_a_name_with_quotes_ends_at_its_closing_quote(fw):
    line = b'network={\n\tssid="Tom "Home""\n\tkey_mgmt=NONE\n}\n'
    start = line.index(b'ssid="') + 6
    assert close(fw, line, start + 1) == line.index(b'\n', start) - 1


def test_a_password_with_quotes_ends_at_its_closing_quote(fw):
    line = b'network={\n\tssid="x"\n\tpsk="pass"word""\n\tkey_mgmt=WPA-PSK\n}\n'
    start = line.index(b'psk="') + 5
    assert close(fw, line, start + 1) == line.index(b'\n', start) - 1


def test_an_empty_name_ends_at_its_own_quote(fw):
    line = b'network={\n\tssid=""\n\tkey_mgmt=NONE\n}\n'
    start = line.index(b'ssid="') + 6
    assert close(fw, line, start + 1) == line.index(b'\n', start) - 1


def test_a_line_without_a_closing_quote_gets_stock_strchr_answer(fw):
    line = b'network={\n\tssid=x\n\tidentity="y"\n}\n'
    start = line.index(b'ssid=') + 5
    assert close(fw, line, start + 1) == line.index(b'"', line.index(b'identity'))


def test_the_closing_quote_is_looked_for_in_the_text_alone(fw):
    """Never past the text's end, whatever the buffer holds after it: in a line with no newline, and in text with no
    closing quote at all, where strchr finds none."""
    line = b'\tssid="ab"\0"'
    start = line.index(b'ssid="') + 6
    assert close(fw, line, start + 1) == line.index(b'"', start)
    line = b'\tssid="ab\n\0"x'
    assert close(fw, line, start + 1) is None


HEAD, FLAGS = b'aa:bb:cc:dd:ee:ff\t2412\t-40\t', b'[WPA2-PSK-CCMP][WPS][ESS]'


def rows(fw, text):
    """What stock's loop gets for a scan result: each row, in stock's 0x100 bytes with nothing written past them."""
    left, got = [text], []
    def fgets(buf, size, f, *_):
        line = left[0][:left[0].find(b'\n') + 1 or None][:size - 1]
        left[0] = left[0][len(line):]
        if line: C.memmove(buf, line + b'\0', len(line) + 1)
        return buf if line else 0
    fw.mock('fw_fgets', fgets)
    read = fw.fn('wifi_scan_row', C.c_void_p, C.c_void_p, C.c_int, C.c_void_p)
    while True:
        buf = C.create_string_buffer(b'\x7f' * 0x140, 0x140)
        if not read(C.addressof(buf), 0x100, 0x77): return got
        assert buf.raw[0x100:] == b'\x7f' * 0x40
        got.append(buf.value)


@pytest.mark.parametrize('row', [HEAD + FLAGS + b'\tHome\n', HEAD + b'[ESS]\t\n', HEAD + b'[ESS]\t' + b'\\x00' * 32 + b'\n', HEAD + b'x' * 64 + b'\t' + b'\\xe5' * 32 + b'\n',
                                 b'aa:bb:cc:dd:ee:ff\t5180\t-100\t[ESS]\ta\tb\n', HEAD + FLAGS + b'\tno line end'])
def test_a_scan_row_reaches_stock_as_it_is(fw, row):
    assert rows(fw, row) == [row]


@pytest.mark.parametrize('row', [b'\n', b'aa:bb:cc:dd:ee:ff\n', b'aa:bb:cc:dd:ee:ff\t2412\t-40\t[ESS]\n', b'a' * 18 + b'\t2412\t-40\t[ESS]\tx\n',
                                 b'aa:bb:cc:dd:ee:ff\t' + b'1' * 16 + b'\t-40\t[ESS]\tx\n', b'aa:bb:cc:dd:ee:ff\t2412\t' + b'1' * 16 + b'\t[ESS]\tx\n',
                                 HEAD + b'\tunknown\n', b'a' * 900 + b'\t\t\t\tx\n', b'x' * 511 + b'\n', b'x' * 512 + b'\n'])
def test_a_row_stock_has_no_room_for_is_left_out_and_the_next_is_read(fw, row):
    good = HEAD + b'[ESS]\tHome\n'
    assert rows(fw, good + row + good) == [good, good]


def test_long_flags_are_cut_and_the_name_after_them_is_whole(fw):
    flags, name = b'[WPA2-EAP+PSK+SAE-CCMP+GCMP-256]' * 8, b'\\xe5' * 32
    assert rows(fw, HEAD + flags + b'\t' + name + b'\n') == [HEAD + flags[:64] + b'\t' + name + b'\n']
