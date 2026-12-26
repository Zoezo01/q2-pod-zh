"""Two-set typing through the same keys as the Q2, including combined vowels and final clusters."""
import ctypes as C
import struct
import unicodedata

import pytest

from conftest import O
from test_kb_cursor import Keyboard, GONE, STOP


STARTS = 'ㄱㄲㄴㄷㄸㄹㅁㅂㅃㅅㅆㅇㅈㅉㅊㅋㅌㅍㅎ'
VOWELS = 'ㅏ ㅐ ㅑ ㅒ ㅓ ㅔ ㅕ ㅖ ㅗ ㅗㅏ ㅗㅐ ㅗㅣ ㅛ ㅜ ㅜㅓ ㅜㅔ ㅜㅣ ㅠ ㅡ ㅡㅣ ㅣ'.split()
FINALS = [''] + 'ㄱ ㄲ ㄱㅅ ㄴ ㄴㅈ ㄴㅎ ㄷ ㄹ ㄹㄱ ㄹㅁ ㄹㅂ ㄹㅅ ㄹㅌ ㄹㅍ ㄹㅎ ㅁ ㅂ ㅂㅅ ㅅ ㅆ ㅇ ㅈ ㅊ ㅋ ㅌ ㅍ ㅎ'.split()


@pytest.fixture
def type_keys(fw):
    step = fw.fn('hangul_step', C.c_int, C.c_int, C.c_int, C.c_void_p)
    out = (C.c_int * 2)()

    def run(keys):
        text = ''
        for key in keys:
            n = step(ord(text[-1]) if text else 0, ord(key) if key != '<' else 0, out)
            if n:
                text = text[:-1] + ''.join(map(chr, out[:n]))
            elif key == '<':
                text = text[:-1]
            else:
                text += key
        return text
    return run


def test_every_modern_syllable_from_the_keys_on_the_two_set_keyboard(type_keys):
    for syllable in range(0xac00, 0xd7a4):
        jamo = list(map(ord, unicodedata.normalize('NFD', chr(syllable))))
        keys = STARTS[jamo[0] - 0x1100] + VOWELS[jamo[1] - 0x1161]
        if len(jamo) == 3:
            keys += FINALS[jamo[2] - 0x11a7]
        assert type_keys(keys) == chr(syllable)


@pytest.mark.parametrize('keys, word', [
    ('ㅎㅏㄴㄱㅡㄹ', '한글'), ('ㅅㅓㅇㅜㄹ', '서울'), ('ㅇㅡㅁㅇㅏㄱ', '음악'), ('ㅅㅏㄹㅏㅇ', '사랑'),
    ('ㅇㅣㄹㄱㅇㅓ', '읽어'), ('ㄷㅏㄹㄱㅏ', '달가'), ('ㄱㅏㅂㅅㅣ', '갑시'), ('ㅇㅏㄴㄴㅕㅇ', '안녕'),
    ('ㄲㅗㅊ', '꽃'), ('ㄱㅏㄸㅏ', '가따'), ('ㅎㅏㄴ<', '하'), ('ㅎㅏㄴ<<', 'ㅎ'),
    ('ㄱㅏㅂㅅ<', '갑'), ('ㄱㅗㅏ<', '고'), ('ㅗㅣ<', 'ㅗ'), ('ㅎ<', ''), ('ㄱㅏㅏ', '가ㅏ')])
def test_two_set_words_and_backspace(type_keys, keys, word):
    assert type_keys(keys) == word


def test_korean_only_replaces_the_last_jamo_in_the_active_edit(fw):
    k = Keyboard(fw, text='Mix ', cursor=4)
    ui = k.ui
    row = k.spaces[0].parent
    row.parent.name = 'lower_ko'
    fw.fn('kb_cursor', None, C.c_void_p)(k.kb.addr)
    click = fw.fn('kb_hangul_click', C.c_int, C.c_void_p)
    button = ui.add('button', row)
    k.selected = (4, 4)
    typed = []

    def commit(im, text, *_):
        letters = C.string_at(text).decode()
        a, b = k.selected
        typed.append((a, b, letters))
        ui.set_text(k.box, ui.text(k.box)[:a] + letters + ui.text(k.box)[b:])
        k.cursor = a + len(letters)
        k.selected = (k.cursor, k.cursor)
        return 0

    fw.mock('input_method_commit_text', commit)

    event = C.create_string_buffer(64)
    struct.pack_into('<i', event, O['EVENT_TYPE'], O['EVT_CLICK'])
    dispatch = fw.fn('ringnav_dispatch', C.c_int, C.c_void_p, C.c_void_p)

    def key(name, touch=False):
        button.name = name
        ui.set_text(button, name)
        if touch:
            return dispatch(button.addr, C.addressof(event)) == STOP
        return click(button.addr)

    for c in 'ㅎㅏㄴ':
        assert key(c, touch=True)
    assert not fw.calls('stock_dispatch_trampoline')
    assert ui.text(k.box) == 'Mix 한'
    assert typed == [(4, 4, 'ㅎ'), (4, 5, '하'), (4, 5, '한')]
    assert key('key:backspace') and ui.text(k.box) == 'Mix 하'
    assert not key('page:upper_ko')
    assert key('ㄴ') and ui.text(k.box) == 'Mix 한'
    assert key('ㅏ') and ui.text(k.box) == 'Mix 하나'
    k.cursor, k.selected = 4, (4, 4)
    assert key('ㄱ') and ui.text(k.box) == 'Mix ㄱ하나'
    assert not key('page:lower')
    assert key('ㅏ') and ui.text(k.box) == 'Mix ㄱㅏ하나'
    k.event(k.kb, GONE)
    assert not key('ㄱ')
