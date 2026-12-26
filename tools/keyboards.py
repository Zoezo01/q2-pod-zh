"""Letter pages for the Q2's shared keyboard. A build has one asset per choice in
language.c, so opening a field pays for English and at most one extra layout."""

from typing import NamedTuple


# A layout can override the eight letter groups, the three typewriter rows, the letters
# reached by the accent key, and Shift. A dedicated layout (no groups) has its own rows
# even when the English side of the keyboard uses large keys.
LATIN = 'abc def ghi jkl mno pqrs tuv wxyz'
QWERTY = 'qwertyuiop asdfghjkl zxcvbnm'
QWERTZ = 'qwertzuiop asdfghjkl yxcvbnm'
Key = str | tuple[str, str]


class Layout(NamedTuple):
    rows: str = QWERTY
    marks: str = ''
    groups: str = LATIN
    shifted: str = ''


SOUTH = Layout('qwertzuiopšđ asdfghjklčć yxcvbnmž', 'čćđšž')
NORDIC = Layout('qwertyuiopå asdfghjklöä zxcvbnm', 'åäöé')
SCANDINAVIAN = Layout('qwertyuiopå asdfghjklæø zxcvbnm', 'æøåé')
ALPHABETS = {
    'ru': Layout('йцукенгшщзхъ фывапролджэ ячсмитьбюё', '', 'абвг деёжз ийкл мноп рсту фхцч шщъы ьэюя'),
    'ar': Layout('ضصثقفغعهخحجد شسيبلاتنمكط ئءؤرىةوزظذ', 'أإآـًٌٍَُِّْ٠١٢٣٤٥٦٧٨٩', ''),
    'be': Layout('йцукенгшўзх фывапролджэ ячсмітьбюё', '', 'абвг дежз ёійк лмно прст уўфх цчшы ьэюя'),
    'bs': SOUTH,
    'bg': Layout('явертъуиопшщ асдфгхйклж зючцбнмь', '', 'абвг дежз ийкл мноп рсту фхцч шщъь юя'),
    'ca': Layout('qwertyuiop asdfghjklç zxcvbnm', 'àçèéíïòóúü·'),
    'cm': Layout('qwfpgjluy; arstdhneio zxcvbkm', '', '', 'QWFPGJLUY: ARSTDHNEIO ZXCVBKM'),
    'cs': Layout(QWERTZ, 'áčďéěíňóřšťúůýž'),
    'da': SCANDINAVIAN,
    'nl': Layout(QWERTY, 'áàäéèëêíïóöúüĳ'),
    'dv': Layout("',.pyfgcrl aoeuidhtns ;qjkxbmwvz", '', '', '"<>PYFGCRL AOEUIDHTNS :QJKXBMWVZ'),
    'fi': NORDIC,
    'fr': Layout('azertyuiop qsdfghjklm wxcvbn', 'éèêëàâæçîïôœùûüÿ'),
    'de': Layout('qwertzuiopü asdfghjklöä yxcvbnmß', 'äöüß'),
    'el': Layout('ςερτυθιοπ ασδφγηξκλ ζχψωβνμ', 'άέήίόύώϊϋΐΰ', 'αβγ δεζ ηθι κλμ νξο πρσς τυφ χψω'),
    'hu': Layout('qwertzuiopőú asdfghjkléá yxcvbnmöü', 'áéíóöőúüű'),
    'is': Layout('qwertyuiopð asdfghjklæ zxcvbnmöþ', 'áéíóúýæöðþ'),
    'it': Layout(QWERTY, 'àèéìíòóùú'),
    'ko': Layout('ㅂㅈㄷㄱㅅㅛㅕㅑㅐㅔ ㅁㄴㅇㄹㅎㅗㅓㅏㅣ ㅋㅌㅊㅍㅠㅜㅡ', '', '',
                 'ㅃㅉㄸㄲㅆㅛㅕㅑㅒㅖ ㅁㄴㅇㄹㅎㅗㅓㅏㅣ ㅋㅌㅊㅍㅠㅜㅡ'),
    'lt': Layout(QWERTY, 'ąčęėįšųūž'),
    'no': Layout('qwertyuiopå asdfghjkløæ zxcvbnm', 'æøåé'),
    'fa': Layout('ضصثقفغعهخحجچ شسیبلاتنمکگپ ظطزرذدئوژ', 'آأؤإءةيىكۀ۰۱۲۳۴۵۶۷۸۹', ''),
    'pl': Layout(QWERTY, 'ąćęłńóśźż'),
    'pt': Layout('qwertyuiop asdfghjklç zxcvbnm', 'ãõáàâçéêíóôúü'),
    'ro': Layout(QWERTY, 'ăâîșțşţ'),
    'sk': Layout(QWERTZ, 'áäčďéíĺľňóôŕšťúýž'),
    'sl': SOUTH,
    'es': Layout('qwertyuiop asdfghjklñ zxcvbnm', 'ñáéíóúü¿¡'),
    'sv': NORDIC,
    'th': Layout('ๆไำพะัีรนยบล ฟหกดเ้่าสวง ผปแอิืทมใฝ', 'ภถุึคตจขชฃฅๅู฿๐๑๒๓๔๕๖๗๘๙', '',
                 '๐"ฎฑธํ๊ณฯญฐ, ฤฆฏโฌ็๋ษศซ. ()ฉฮฺ์?ฒฬฦ'),
    'tr': Layout('qwertyuıopğü asdfghjklşi zxcvbnmöç', 'çğıöşüâîû'),
    'uk': Layout('йцукенгшщзхї фівапролджє ячсмитьбюґ', '', 'абвгґ деєжз иіїй клмн опрс туфх цчшщ ьюя'),
    'vi': Layout(QWERTY, 'ăâđêôơưáàảãạắằẳẵặấầẩẫậéèẻẽẹếềểễệíìỉĩịóòỏõọốồổỗộớờởỡợúùủũụứừửữựýỳỷỹỵ'),
}
CODES = (*ALPHABETS, 'ja', 'zh')


def upper(code, text):
    """One key, one character. Keep letters whose Unicode uppercase expands to several."""
    if code == 'tr':
        text = text.replace('i', 'İ')
    return ''.join(c.upper() if len(c.upper()) == 1 else c for c in text)


def letter_pages(stock, code, full):
    """Use stock page changes within the same field. Numbers and symbols lead back to
    the same alphabet and size in lower case, as on the original keypad."""
    pages = dict(stock)

    def extras(suffix, label):
        back = ('page:lower' + suffix, label)
        pages['symnum' + suffix] = (*stock['symnum'][:3], ('.', back, 'keyboard_space'))
        pages['symbol' + suffix] = (*stock['symbol'][:3], (back, ('page:symnum' + suffix, '123'), 'keyboard_space'))

    layout = ALPHABETS.get(code)
    for wide in range(1 + full):
        size = '_full' if wide else ''
        for case in ('lower', 'upper'):
            shift = 'keyboard_' + case
            upper_case = case == 'upper'
            bottom: list[Key] = []
            if code:
                target = {'ja': 'kana', 'zh': 'chinese'}.get(code, case + '_' + code + (size if layout and layout.groups else ''))
                bottom.append(('page:' + target, code.upper()))
            if full:
                bottom.append(('page:' + case + ('' if wide else '_full'), 'T9' if wide else 'ABC'))
            bottom.extend(['keyboard_space', ('page:symnum' + size, '123'), ('page:symbol' + size, 'sym')])
            if wide:
                a, b, c = (QWERTY.upper() if upper_case else QWERTY).split()
                rows = (tuple(a), tuple(b), (shift, *c, 'keyboard_del'))
                bottom.append('keyboard_enter')
            else:
                rows = stock[case][:3]
            if code or full:
                pages[case + size] = (*rows, tuple(bottom))
        if wide:
            extras(size, 'abc')
        if not layout or (wide and not layout.groups):
            continue

        suffix = '_' + code + size
        label = {'ru': 'абв', 'be': 'абв', 'bg': 'абв', 'uk': 'абв', 'el': 'αβγ'}.get(code, 'abc' if layout.groups else code.upper())
        extras(suffix, label)
        direct = wide or not layout.groups
        for case in ('lower', 'upper'):
            shift = 'keyboard_' + case
            upper_case = case == 'upper'
            bottom = [('page:' + case + size, 'EN')]
            if full and layout.groups:
                bottom.append(('page:' + case + '_' + code + ('' if wide else '_full'), 'T9' if wide else label.upper()))
            bottom.extend(['keyboard_space', ('page:symnum' + suffix, '123'), ('page:symbol' + suffix, 'sym')])
            marks = upper(code, layout.marks) if upper_case else layout.marks
            more = ('page:' + case + suffix + '_0', '+')
            if direct:
                letters = (layout.shifted or upper(code, layout.rows)) if upper_case else layout.rows
                a, b, c = letters.split()
                keys: list[list[Key]] = [list(a), list(b), [shift, *c, 'keyboard_del']]
                if code in ('ar', 'fa'):
                    keys[2][0] = more  # no capitals, use Shift's place for the other letters
                elif marks:
                    if len(c) < 10:
                        keys[2].insert(-1, more)
                    else:
                        keys[1].append(more)
                rows = tuple(tuple(row) for row in keys)
                bottom.append('keyboard_enter')
            else:
                groups = upper(code, layout.groups) if upper_case else layout.groups
                k = ['opt:' + group for group in groups.split()]
                rows = ((more if marks else 'opt:.@_-', k[0], k[1], 'keyboard_del'),
                        (k[2], k[3], k[4], shift), (k[5], k[6], k[7], 'keyboard_enter'))
            pages[case + suffix] = (*rows, tuple(bottom))

            # The accent key opens up to 27 letters at a time. Keep the alphabet's
            # Shift, backspace and space. Vietnamese has more than one such page.
            for index, start in enumerate(range(0, len(marks), 27)):
                part = marks[start:start + 27]
                n = (len(part) + 2) // 3
                tail: list[Key] = [('page:' + case + suffix, label), 'keyboard_space']
                if len(marks) > 27:
                    other = index + 1 if start + 27 < len(marks) else 0
                    tail.append(('page:' + case + suffix + '_' + str(other), str(other + 1)))
                tail.append('keyboard_enter')
                last = (*part[2*n:], 'keyboard_del')
                if code not in ('ar', 'fa'):
                    last = (shift, *last)
                pages[case + suffix + '_' + str(index)] = (tuple(part[:n]), tuple(part[n:2*n]), last, tuple(tail))
    return pages
