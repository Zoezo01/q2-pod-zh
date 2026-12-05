"""discs.c: an album's song rows show "Disc N" on the first song of each disc: which rows (disc_head), the caption in
Cover Flow's lists (disc_caption), on the album page's rows and on Go to Album's pooled ones. A record is a buffer with
its album's name at REC_ALBUM and its disc at REC_DISC."""
import ctypes as C
import struct

import pytest

from conftest import Config, Files, O, libc
from test_nav_display_library import Rows, Ui, default_layout, geometry, stand_in  # noqa: F401  the last three are fixtures

SPACING = 6
ALBUM = 0xff10
GREY = 0xffaaaaaa
W_H = 3  # a box's height


class Songs:
    """The shown list: a record a disc, all of one album unless albums says otherwise; a deque is this object's."""
    def __init__(self, fw):
        self.fw, self.recs, self.keep = fw, [], []
        fw.mock('fw_deque_at', lambda d, i, *_: C.addressof(self.recs[i]))
        fw.mock('fw_deque_size', lambda d, *_: len(self.recs))
        fw.var('fw_ctx_p_deque_showlist', C.c_uint).value = 0x1000

    def show(self, discs, album=b'Album'):
        self.recs = []
        for d in discs:
            buf = C.create_string_buffer(0x100)
            if album is not None:
                name = C.create_string_buffer(album)
                self.keep.append(name)
                C.c_void_p.from_buffer(buf, O['REC_ALBUM']).value = C.addressof(name)
            C.c_int.from_buffer(buf, O['REC_DISC']).value = d
            self.recs.append(buf)

    def heads(self, discs, **kw):
        self.show(discs, **kw)
        head = self.fw.fn('disc_head', C.c_int, C.c_void_p, C.c_uint)
        return [i for i in range(len(discs)) if head(0x1000, i)]


@pytest.mark.parametrize('discs, starts', [
    ([1, 1, 2, 2], [0, 2]),
    ([1, 2, 3], [0, 1, 2]),            # three discs of one song each
    ([9, 9, 10, 10, 12], [0, 2, 4]),
    ([2, 2, 3], [0, 2]),               # the first disc isn't on the card
    ([0, 0, 1, 1, 2], [2, 4]),         # untagged songs sort first: no heading, and the discs keep theirs
    ([0, 1, 2], [1, 2]),
    ([0, 0, 2, 2], [2]),               # disc 1's songs have no number: the other disc shows where it starts
    ([0, 2, 3], [1, 2]),
    ([-1, 1, 2], [1, 2]),
    ([1, 1, 2, 1000], [0, 2]),         # a disc over 999 is no disc: the first still has its heading
])
def test_each_disc_s_first_song_has_the_heading(fw, discs, starts):
    assert Songs(fw).heads(discs) == starts


@pytest.mark.parametrize('discs', [
    [1, 1, 1], [1], [0], [0, 0, 0],    # one disc, or none
    [0, 0, 1, 1],                      # one disc and untagged songs: an album of one disc
    [7, 7],                            # one disc, whatever its number
    [1, 1, 1000],                      # one disc and one over 999, which counts for nothing
])
def test_an_album_of_one_disc_shows_none(fw, discs):
    assert Songs(fw).heads(discs) == []


@pytest.mark.parametrize('saved, starts', [(None, [0, 2]), (b'1', [0, 2]), (b'0', [])])
def test_disc_headings_off_shows_none(fw, saved, starts):
    Config(fw, **({} if saved is None else {'DISCHEADINGS': saved}))
    assert Songs(fw).heads([1, 1, 2, 2]) == starts


def test_a_disc_above_999_is_garbage(fw):
    assert Songs(fw).heads([1, 1, 2, 2 ** 31 - 1]) == [0, 2]


@pytest.mark.parametrize('album', [b'', None])
def test_songs_of_no_album_show_none(fw, album):  # the Unknown album: many albums' songs, sorted by disc
    assert Songs(fw).heads([1, 1, 2, 2], album=album) == []


@pytest.fixture
def ui(fw):
    ui = Ui(fw)
    fw.mock('widget_get_canvas', lambda *_: 1)
    fw.mock('widget_get_text', lambda w, *_: wide(ui, ui.at[w].text))
    fw.mock('canvas_measure_text', lambda c, s, n, *_: 8.0 * n)  # "Disc 1" is 48 px
    fw.mock('tk_str_start_with', lambda s, p, *_: C.string_at(s).startswith(C.string_at(p)))
    return ui


def wide(ui, text):
    ui.strings.setdefault('wide', []).append((C.c_uint * (len(text) + 1))(*map(ord, text)))
    return C.addressof(ui.strings['wide'][-1])


def caption_of(w):
    return next((c for c in w.children if c.name == 'disc'), None)


def coverflow_row(fw, ui, right, centred, x=36, w=303, time=None):
    """Our own row of a Cover Flow list: its title, its second line or its time, then the caption of a disc 2."""
    songs = Songs(fw)
    songs.show([2])
    item = ui.add('list_item', None, (0, 0, 375, 64))
    title = ui.add('hscroll_label', item, (x, 4, w, 32))
    ui.add('hscroll_label', item, time or (x, 36, w, 24))
    fw.fn('disc_caption', None, C.c_void_p, C.c_void_p, C.c_int, C.c_int)(
        item.addr, C.addressof(songs.recs[0]), right, centred)
    return item, title, item.children[1], caption_of(item)


def test_a_caption_ends_at_the_right_and_the_row_s_text_before_it(fw, ui):
    Config(fw, THEME=b'1')
    item, title, detail, cap = coverflow_row(fw, ui, 355, 0)
    assert cap.text == 'Disc 2' and item.children[-1] is cap  # last: no index moves
    assert cap.box == (355 - 56, 0, 56, 64)  # the text and 8 px, the row's height
    assert cap.props['style:normal:text_align_h'] == b'right'
    assert cap.props['style:normal:text_color'] & 0xffffffff == GREY  # the second line's: the theme's own muted ink
    assert title.box == (36, 4, 355 - 56 - 8 - 36, 32) and detail.box == (36, 36, 355 - 56 - 8 - 36, 24)


def test_a_centred_title_stays_centred(fw, ui):
    Config(fw, THEME=b'0')
    _, title, detail, cap = coverflow_row(fw, ui, 355, 1)
    for label in (title, detail):
        x, _, w, _ = label.box
        assert 2 * x + w == 2 * 36 + 303 and x + w == cap.box[0] - 8


def test_a_caption_stands_left_of_the_panel_s_time(fw, ui):
    Config(fw, THEME=b'1')
    _, title, time, cap = coverflow_row(fw, ui, 224, 0, x=12, w=212, time=(232, 0, 50, 32))
    assert time.box == (232, 0, 50, 32) and cap.box[0] + cap.box[2] == 224
    assert title.box[0] == 12 and title.box[0] + title.box[2] == cap.box[0] - 8


def test_a_long_translation_is_cut_and_an_unmeasured_one_fits_its_box(fw, ui):
    Config(fw, THEME=b'0')
    fw.mock('canvas_measure_text', lambda c, s, n, *_: 300.0)
    assert coverflow_row(fw, ui, 355, 0)[3].box[2] == 96
    fw.mock('widget_get_canvas', lambda *_: 0)
    cap = coverflow_row(fw, ui, 355, 0)[3]
    assert cap.box[2] == 72
    assert ('hscroll_label_set_only_focus', (cap.addr, 1)) in [(n, a[:2]) for n, a in fw.calls('hscroll_label_set_only_focus')]


def classinfo(fw, cls, everything=0):
    info = fw.var('fw_ctx_g_local_classinfo_save', C.c_ubyte * 912)
    C.c_int.from_buffer(info).value = cls
    info[8] = everything


def album_rows(fw, ui, n):
    """The album page's rows, built as stock's loop does: a list_item each, its button by albuminfo_row."""
    fw.mock('albuminfo_row', lambda item, i, *_: ui.add('button', ui.at[item], (20, 0, 335, 68), f'albuminfo_{i}') and 5)
    build, out = fw.fn('ringnav_album_row', C.c_int, C.c_void_p, C.c_int), []
    for i in range(n):
        item = ui.add('list_item', None, (0, 72 * i, 375, 72))
        assert build(item.addr, i) == 5
        out.append(caption_of(item.children[0]))
    return out


@pytest.mark.parametrize('cls, everything, shown', [
    (ALBUM, 0, True), (ALBUM, 1, True),                     # an album's songs; +8 is the last All row's, not its own
    (0xff11, 0, True), (0xff12, 0, True), (0xff14, 0, True),  # an artist's, a genre's, a composer's album
    (0xff11, 1, False), (0xff12, 1, False), (0xff14, 1, False),  # their All rows: every album's songs
    (0xff09, 0, False), (0xff13, 0, False), (0xf001, 0, False),  # Search's genre, a playlist, Songs
])
def test_the_album_page_s_rows_take_captions_where_they_show_one_album(fw, ui, cls, everything, shown):
    Config(fw, THEME=b'0')
    songs = Songs(fw)
    songs.show([1, 1, 2, 2])
    classinfo(fw, cls, everything)
    caps = album_rows(fw, ui, 4)
    assert [c.text if c else None for c in caps] == (['Disc 1', None, 'Disc 2', None] if shown else [None] * 4)
    assert all(c.box[W_H] == 68 for c in caps if c)


@pytest.mark.parametrize('theme, geom', [(b'0', 'GEOM_IPOD'), (b'1', 'GEOM_CLASSIC_LIGHT')])
@pytest.mark.parametrize('choice', [0, 1])
def test_the_album_page_s_layouter_ends_the_title_before_the_caption(fw, ui, st, geometry, default_layout, theme, geom, choice):  # noqa: F811
    """compact_row_layout's width for the title, with the caption and (in multi-select) the tick box, against its
    width with the caption hidden: less by the caption and one spacing."""
    rows = Rows(fw, ui, st, geometry, theme=theme, geom=geom)
    classinfo(fw, ALBUM)
    Songs(fw).show([1, 2])
    button = rows.row(32, ('image', (0, 0, 48, 32), 'img_choice0'), ('view', (8, 0, 250, 32), 'view_info', [
        ('hscroll_label', (0, 0, 250, 32), 'labeltrack_0'), ('hscroll_label', (0, 16, 250, 16), 'labelartist_0')]))
    button.children[0].visible = choice
    title = button.children[1].children[0]
    fw.mock('albuminfo_row', lambda *_: 0)
    item = ui.add('list_item', None, (0, 0, 375, 32))
    item.children.append(button)
    fw.fn('ringnav_album_row', C.c_int, C.c_void_p, C.c_int)(item.addr, 0)
    cap = caption_of(button)
    widths = []
    for shown in (1, 0):
        cap.visible = shown
        button.children[1].box = (8, 0, 250, 32)
        rows(button)
        widths.append(title.box[2])
        assert cap.visible == shown  # Classic's one-line row hides what leads its title, not this
    assert widths[1] - widths[0] == cap.box[2] + SPACING


def test_go_to_album_s_pooled_button_takes_the_caption_of_the_row_it_shows(fw, ui, st, geometry):  # noqa: F811
    """A recycled button: each bind writes its row's caption, or hides it; the text's boxes give up what it takes and
    get it back; another list of the same length is read anew, as nothing of a list is kept."""
    Config(fw, THEME=b'0')
    st('settings_read').value, st('geom').value = 0, geometry[0]['GEOM_IPOD']
    songs, bind = Songs(fw), fw.fn('ringnav_songlist_row', C.c_int, C.c_void_p, C.c_int)
    fw.mock('songlist_row', lambda *_: 9)
    classinfo(fw, ALBUM)
    button = ui.add('button', None, (20, 0, 335, 70), 'btn_table_row')
    info = ui.add('view', button, (72, 0, 200, 70), 'view_info')
    name = ui.add('hscroll_label', info, (0, 11, 200, 20), 'scrlabel_name')
    by = ui.add('view', info, (0, 40, 200, 16), 'view_artist')
    artist = ui.add('hscroll_label', by, (42, 0, 151, 26), 'scrlabel_artist')

    def widths():
        return [w.box[2] for w in (info, name, by, artist)]

    songs.show([1, 1, 1])
    assert bind(button.addr, 0) == 9 and not caption_of(button) and not fw.calls('widget_resize')  # one disc: untouched
    songs.show([1, 1, 2])  # another album of three songs in the same deque
    bind(button.addr, 1)
    assert not caption_of(button)
    bind(button.addr, 2)
    cap = caption_of(button)
    assert (cap.text, cap.visible) == ('Disc 2', 1) and cap.box[2] == 56
    assert widths() == [185, 185, 185, 136]  # 15 px over the 41 that stood free
    bind(button.addr, 1)  # recycled for a song that starts no disc
    assert not cap.visible and widths() == [200, 200, 200, 151]
    bind(button.addr, 0)
    assert (cap.text, cap.visible) == ('Disc 1', 1) and [c.name for c in button.children].count('disc') == 1
    assert fw.calls('widget_layout_children')[-1][1][0] == button.addr
    songs.show([3, 3, 3])
    bind(button.addr, 0)
    assert not cap.visible and widths() == [200, 200, 200, 151]


def test_go_to_album_under_classic_leaves_the_boxes_to_its_layouter(fw, ui, st, geometry):  # noqa: F811
    Config(fw, THEME=b'1')
    st('settings_read').value, st('geom').value = 0, geometry[0]['GEOM_CLASSIC_LIGHT']
    Songs(fw).show([1, 2])
    fw.mock('songlist_row', lambda *_: 0)
    classinfo(fw, ALBUM)
    button = ui.add('button', None, (20, 0, 335, 32), 'btn_table_row')
    info = ui.add('view', button, (0, 0, 335, 32), 'view_info')
    fw.fn('ringnav_songlist_row', C.c_int, C.c_void_p, C.c_int)(button.addr, 0)
    assert caption_of(button).text == 'Disc 1' and info.box[2] == 335
    assert fw.calls('widget_layout_children')[-1][1][0] == button.addr


def test_what_a_caption_may_not_do_on_a_row_of_another_list(fw, ui):  # Search's genre, whose rows stock binds alike
    Config(fw, THEME=b'0')
    Songs(fw).show([1, 2])
    fw.mock('songlist_row', lambda *_: 0)
    classinfo(fw, 0xff09)
    button = ui.add('button', None, (20, 0, 335, 70), 'btn_table_row')
    fw.fn('ringnav_songlist_row', C.c_int, C.c_void_p, C.c_int)(button.addr, 0)
    assert not button.children


@pytest.mark.parametrize('theme, scoped, shown', [
    (0, 2, True), (1, 2, True), (2, 2, True),  # Minimal's list, Classic's turned panel, Modern's list
    (1, 4, False),                             # a playlist's songs on that panel, of many albums
])
def test_cover_flow_s_tracks_take_captions_at_the_row_s_right(fw, theme, scoped, shown):
    """to_tracks' own rows, from the album's songs to the labels' boxes. No song has a length."""
    from test_coverflow import Cf, Fx, themed
    from test_nav_library_pages import Songs as Records, Ui as Pages
    Files(fw)
    ui, song = Pages(fw), Records()
    themed(fw, theme)
    fw.mock('widget_move_resize', lambda w, *box: struct.pack_into('<4i', ui.blocks[w], 0, *(C.c_int(v).value for v in box[:4])))
    fw.mock('widget_resize', lambda w, *size: struct.pack_into('<2i', ui.blocks[w], 8, *(C.c_int(v).value for v in size[:2])))
    fw.mock('bitmap_create_ex', lambda *_: libc.calloc(1, 0x48))
    tracks = [song(b'/m/%d.flac' % i, b'Song %d' % i, album=b'Blue', track=i, disc=d) for i, d in enumerate((1, 1, 2))]
    staging = fw.var('fw_ctx_tools_pdeq_directory', C.c_uint)
    for query in ('getMusicByAlbum', 'getMusicByPlayList'):
        fw.mock(query, lambda *_: ui.deques[staging.value].extend(tracks) or len(tracks))
    c = fw.var('cf', Cf)
    page = ui.new('window_create', 0, 0, 0, 0, 0)
    c.page, c.body, c.covers, c.scoped, c.album = page, page, ui.new('view', page, 0, 0, 0, 0), scoped, 0
    fw.var('fx', Fx).frame = 1
    c.albums = ui.deques.new([song(title=b'Mix', album=b'Blue', id_=-1)])
    fw.fn('coverflow__to_tracks', C.c_int, C.c_void_p)(None)
    items = ui.kids[ui.view(page)]
    caps = [next((k for k in ui.kids[w] if ui.name.get(k) == 'disc'), None) for w in items]
    assert [k and ui.text[k] for k in caps] == (['Disc 1', None, 'Disc 2'] if shown else [None] * 3)
    for item, cap in zip(items, caps):
        if cap:
            x, y, w, h = struct.unpack_from('<4i', ui.blocks[cap])
            tx, _, tw, _ = struct.unpack_from('<4i', ui.blocks[ui.kids[item][0]])
            assert x + w == (294 - 12 if theme == 1 else 355) and tx + tw <= x - 8
            assert (y, h) == (0, struct.unpack_from('<4i', ui.blocks[item])[3])
