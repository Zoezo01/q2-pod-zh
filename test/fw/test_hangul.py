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


class Korean(Keyboard):
    """The keyboard on its lower_ko page, with one key to relabel. typed: each commit's selection and letters;
    refuses: the focused box turns the commit down."""
    def __init__(self, fw, text='Mix ', cursor=4):
        super().__init__(fw, text=text, cursor=cursor)
        row = self.spaces[0].parent
        row.parent.name = 'lower_ko'
        fw.fn('kb_cursor', None, C.c_void_p)(self.kb.addr)
        self.click = fw.fn('kb_hangul_click', C.c_int, C.c_void_p)
        self.button = self.ui.add('button', row)
        self.selected = (cursor, cursor)
        self.typed: list = []
        self.refuses = False
        fw.mock('input_method_commit_text', self.commit)

    def commit(self, im, text, *_):
        letters = C.string_at(text).decode()
        box = self.ui.nodes[C.c_void_p.from_address(C.addressof(self.im) + O['IM_WIDGET']).value]
        a, b = self.selected
        self.typed.append((a, b, letters))
        if self.refuses:
            return 1
        self.ui.set_text(box, self.ui.text(box)[:a] + letters + self.ui.text(box)[b:])
        self.cursor = a + len(letters)
        self.selected = (self.cursor, self.cursor)
        return 0

    def key(self, name, touch=False):
        """Press the key, labelled with its name."""
        self.button.name = name
        self.ui.set_text(self.button, name)
        if touch:
            event = C.create_string_buffer(64)
            struct.pack_into('<i', event, O['EVENT_TYPE'], O['EVT_CLICK'])
            dispatch = self.fw.fn('ringnav_dispatch', C.c_int, C.c_void_p, C.c_void_p)
            return dispatch(self.button.addr, C.addressof(event)) == STOP
        return self.click(self.button.addr)


def test_korean_only_replaces_the_last_jamo_in_the_active_edit(fw):
    k = Korean(fw)
    ui, key, typed = k.ui, k.key, k.typed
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


def test_a_vowel_does_not_join_the_same_consonant_in_another_text_box(fw):
    k = Korean(fw)
    assert k.key('ㅎ')
    other = k.ui.add('edit', k.ui.window('rename_dialog', top=False))
    k.ui.set_text(other, 'Mix ㅎ')
    C.c_void_p.from_address(C.addressof(k.im) + O['IM_WIDGET']).value = other.addr
    assert k.key('ㅏ') and k.ui.text(other) == 'Mix ㅎㅏ'


@pytest.mark.parametrize('at, text', [(1, 'ㅎㅏ ㅎ'), (0, 'ㅏㅎ ㅎ')], ids=['after an equal consonant', 'at the start'])
def test_a_vowel_does_not_join_where_the_cursor_has_moved_to(fw, at, text):
    k = Korean(fw, text='ㅎ ', cursor=2)
    assert k.key('ㅎ') and k.ui.text(k.box) == 'ㅎ ㅎ'
    k.cursor, k.selected = at, (at, at)
    assert k.key('ㅏ') and k.ui.text(k.box) == text


def test_a_vowel_does_not_join_once_the_letter_before_the_cursor_is_replaced(fw):
    k = Korean(fw)
    assert k.key('ㅎ')
    k.ui.set_text(k.box, 'Mix ㄱ')  # as long as before, the cursor where it was
    assert k.key('ㅏ') and k.ui.text(k.box) == 'Mix ㄱㅏ'


def test_a_letter_the_box_refused_is_not_left_open_to_a_vowel(fw):
    k = Korean(fw, text='Mix ㅎ', cursor=5)
    k.refuses = True
    assert k.key('ㅎ') and k.ui.text(k.box) == 'Mix ㅎ'  # still the keyboard's press
    k.refuses = False
    assert k.key('ㅏ') and k.ui.text(k.box) == 'Mix ㅎㅏ'


@pytest.mark.parametrize('label', [None, 'ㅎㅏ'], ids=['icon', 'two jamo'])
def test_a_key_that_is_not_one_jamo_is_stocks_and_ends_the_composition(fw, label):
    k = Korean(fw)
    for c in 'ㅎㅏㄴ':
        assert k.key(c)
    other = k.ui.add('button', k.button.parent)
    if label is not None:  # an icon key's text was never set
        k.ui.set_text(other, label)
    assert not k.click(other.addr) and len(k.typed) == 3
    assert k.key('ㅏ') and k.ui.text(k.box) == 'Mix 한ㅏ'
