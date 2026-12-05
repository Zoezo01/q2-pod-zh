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
    (b'a' * 200, b'a' * 127),
    (b'a' * 200 + b'\n', b'a' * 127 + b'\n'),
])
def test_scan_names_decode(fw, text, want):
    assert scan(fw, text) == want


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
