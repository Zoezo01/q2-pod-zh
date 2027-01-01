"""The pause between detents, Artist info, Playlists' rows, a list's hold menu, Queue and shuffled queues."""
from q2emu import *

# Boundary wheel turns restore drawing and cancel momentum even without selection movement.
for virtual in (False,True):
    m=Machine()
    w,rs=m.list_surface(virtual,rebind=False)
    m.paint(w); m.touch()
    anim=O['TABLE_ANIMATOR'] if virtual else O['VIEW_ANIMATOR']
    m.word(w+anim,0x1234)
    assert m.call(O['KEY_PREV'])==11 and m.selected(w)==0 and m.get(w+anim)==0
    m.paint(w); assert m.drawn()
    passed()
# Touch on a page without a supported pane also hides the next page's outline.
m=Machine(); m.page('playing_page'); m.touch(); w,es=m.page_list(3)
m.paint(w); assert not m.drawn()
m.call(O['KEY_PLAY']); m.paint(w); assert not m.drawn()
m.call(); m.paint(w); assert m.drawn(); passed()

# Immediate table rebinding replaces widgets, not just their indices. Centre resolves new rows.
m=Machine(); w,rs,es=m.table_page(); m.glide=False
old=list(es)
def replace_pool(a,offset):
    global rs,es
    rs=[m.node('table_row') for _ in range(4)]
    es=[m.entry(r) for r in rs]
    m.nodes[a]['children']=rs
    for r,e in zip(rs,es):
        m.nodes[r]['children']=[e]; m.word(r+O['W_PARENT'],a)
    m.bind(rs,offset)
    for e in old: m.nodes.pop(e,None)
m.rebind=replace_pool
m.word(w+O['TABLE_ANIMATOR'],0x1234)
m.call(); m.call()
assert m.selected(w)==2 and m.get(w+O['TABLE_TOP'])==60
assert m.get(w+O['TABLE_ANIMATOR'])==0
m.confirm(); assert m.clicks==[es[1]] and m.clicks[0] not in old
passed()

# The theme's end bump: Minimal's 6 px, and on Classic's list the wheel at the end moves nothing.
for setup,px in (([],6),([classic_light],0)):
    SETUP[:]=setup
    try: m,w,es=walk(6,5,height=96,extent=288,name='playlist_page')
    finally: SETUP.clear()
    assert m.call(gap=100)==11 and m.selected(w)==5
    m.paint(w,gap=0); assert m.sel()[1]==48-px
passed()
# Ring lists bump at both ends and hard-stop while the wheel keeps turning; the first
# same-direction detent after a pause wraps to the other end.
m,w,es=walk(6,5,height=96,extent=288,name='playlist_page'); assert m.get(w+O['SCROLL_Y'])==192
assert m.call(gap=100)==11 and m.selected(w)==5 and m.get(w+O['SCROLL_Y'])==192
m.paint(w,gap=0)
assert m.sel()==(0,42,240,48)   # bumped up against the end
for _ in range(3): assert m.call(gap=100)==11 and m.selected(w)==5   # still spinning: hard stop
assert m.call(gap=O['EDGE_PAUSE_MS'])==11 and m.selected(w)==0 and m.get(w+O['SCROLL_Y'])==0
m.paint(w,gap=0); assert m.sel()==(0,0,240,48)
assert m.call(O['KEY_PREV'],gap=100)==11 and m.selected(w)==0
m.paint(w,gap=0); assert m.sel()==(0,6,240,48)   # bumped down at the top
assert m.call(O['KEY_PREV'],gap=100)==11 and m.selected(w)==0
assert m.call(O['KEY_PREV'],gap=O['EDGE_PAUSE_MS'])==11 and m.selected(w)==5 and m.get(w+O['SCROLL_Y'])==192
m.paint(w,gap=0); assert m.sel()==(0,48,240,48)
passed()

# The pause is measured from the last stopped detent, to the millisecond.
m=Machine(); w,es=m.page_list(6,height=96,extent=288,name='folder_page')
m.folder('/sd/albums')
m.paint(w)
for _ in range(5): assert m.call()==11
assert m.call(gap=100)==11 and m.selected(w)==5
assert m.call(gap=O['EDGE_PAUSE_MS']-1)==11 and m.selected(w)==5
m.paint(w,gap=0); assert m.sel()==(0,42,240,48)
assert m.call(gap=O['EDGE_PAUSE_MS']-1)==11 and m.selected(w)==5   # re-armed, not wrapped
assert m.call(gap=O['EDGE_PAUSE_MS'])==11 and m.selected(w)==0
passed()

# Virtual music tables carry over too; the wrap lands on the first logical row.
m=Machine(); w,rs,es=m.table_page(n=4,rebind=True)
m.word(w+O['W_H'],96); m.word(w+O['TABLE_ROWS'],20)
m.paint(w)
for _ in range(19): assert m.call()==11
assert m.selected(w)==19 and m.get(w+O['TABLE_TOP'])==864
assert m.call(gap=100)==11 and m.selected(w)==19
assert m.call(gap=O['EDGE_PAUSE_MS'])==11 and m.selected(w)==0 and m.get(w+O['TABLE_TOP'])==0
assert any(c[0]=='table_client_set_yoffset' for c in m.calls)
passed()

# The Library's Albums grid (album_page, 0xf003) carries over at its ends as Artists do, and so do an album's
# songs (0xff10) on the same page. The class is set before the list loads, as the
# Library sets it: changing it under a live list reloads the list and drops the bump.
for cls in (0xf003,0xff10):
    m=Machine(); m.word(syms['g_class_type'],cls)
    w,es=m.page_list(6,height=96,extent=288,name='album_page'); m.paint(w)
    for _ in range(5): assert m.call()==11
    assert m.call(gap=100)==11 and m.selected(w)==5
    m.paint(w,gap=0)
    assert m.call(gap=O['EDGE_PAUSE_MS'])==11 and m.selected(w)==0,(cls,m.selected(w))
    passed()
# Library -> Albums as a grid (album_page, album_modetype 1, stock's PLAYSET ALBUMTYPE): stock's table rows hold three
# album tiles, album row*3+cell of the showlist, and on_load_data (0x4a57c8) hides a last row's missing ones. The wheel
# steps album by album, left to right and on to the next row, which it scrolls in, both ways; Centre opens the tile
# selected and the card is on it; a tap selects its tile; the album comes back with a recreated page. Pools of four
# 48 px rows, rebound as they scroll.
ti=O['TILE_INSET']
for theme in ('0','1','2'):
    m,w,rs=album_grid(10); m.config['THEME']=theme; m.paint(w); assert m.selected(w)==0
    def ticks(key,n): return [(m.call(key),m.selected(w),m.get(w+O['TABLE_TOP']))[1:] for _ in range(n)]
    assert ticks(O['KEY_NEXT'],4)==[(1,0),(2,0),(3,12),(4,12)]
    m.paint(w); assert m.rounded[-1]['rect']==(14+118+ti,48-12+ti,110-2*ti,48-2*ti),m.rounded[-1]
    assert m.confirm()==11 and m.dispatched()[-1][1]==album_tile(m,rs,4)
    assert ticks(O['KEY_NEXT'],5)==[(5,12),(6,60),(7,60),(8,60),(9,96)]
    assert m.confirm()==11 and m.dispatched()[-1][1]==album_tile(m,rs,9)
    assert ticks(O['KEY_PREV'],9)==[(8,84),(7,84),(6,84),(5,36),(4,36),(3,36),(2,0),(1,0),(0,0)]
    m.click(album_tile(m,rs,2)); assert m.selected(w)==2
    assert ticks(O['KEY_NEXT'],5)==[(3,12),(4,12),(5,12),(6,60),(7,60)]
    m,w,rs=album_grid(10,m=m); m.paint(w); assert m.selected(w)==7 and m.get(w+O['TABLE_TOP'])==60,(m.selected(w),m.get(w+O['TABLE_TOP']))
    passed()
# Seven albums: the last row's one album ends the list, no empty cell is ever selected, and the ends carry over album to
# album as Albums' list does.
m,w,rs=album_grid(7); m.paint(w)
assert [(m.call(),m.selected(w))[1] for _ in range(6)]==[1,2,3,4,5,6] and m.nodes[album_tile(m,rs,6)]['visible']
assert m.call(gap=100)==11 and m.selected(w)==6
assert m.call(gap=O['EDGE_PAUSE_MS'])==11 and m.selected(w)==0 and m.get(w+O['TABLE_TOP'])==0
assert m.call(O['KEY_PREV'],gap=100)==11 and m.selected(w)==0
assert m.call(O['KEY_PREV'],gap=O['EDGE_PAUSE_MS'])==11 and m.selected(w)==6 and m.get(w+O['TABLE_TOP'])==48
passed()
# The speed ramp and SHORT_LIST_MAX count albums, the grid's entries, as every list counts its rows: 16 albums step one
# a tick however fast, and a fast run over 60 albums takes the steps Songs' 60 rows take and stops on the last album.
m,w,rs=album_grid(16); m.paint(w); assert [(m.call(gap=60),m.selected(w))[1] for _ in range(15)]==list(range(1,16)); passed()
m,w,rs=album_grid(60); m.paint(w); fast=[(m.call(gap=60),m.selected(w))[1] for _ in range(40)]
sm=Machine(); smw,_,_=sm.table_page(rebind=True); sm.word(smw+O['TABLE_ROWS'],60); sm.paint(smw)
assert fast==[(sm.call(gap=60),sm.selected(smw))[1] for _ in range(40)] and fast[-1]==59 and m.get(w+O['TABLE_TOP'])==20*48-96,fast
passed()
# A rescan that shrinks the list under the page: albums past its end are no longer selectable, and once stock reloads
# the table the wheel goes on from a shown album.
m,w,rs=album_grid(10); m.paint(w)
for _ in range(9): m.call()
assert m.selected(w)==9
m.albums=4; m.paint(w); assert m.selected(w)<4
m.word(w+O['TABLE_ROWS'],2); m.word(w+O['TABLE_TOP'],0); m.rebind(w,0); m.paint(w); m.call()
assert 0<=m.selected(w)<4 and m.nodes[album_tile(m,rs,m.selected(w))]['visible'],m.selected(w); passed()
# Albums' list form keeps one entry a row.
m,w,rs=album_grid(10,grid=0); m.paint(w)
assert [(m.call(),m.selected(w))[1] for _ in range(4)]==[1,2,3,4] and m.confirm()==11 and m.dispatched()[-1][1]==album_tile(m,rs,4,1)
passed()
# Under the page sliding in over it, an album's songs, which take the showlist (12 here), the grid keeps the count it had:
# its card stays on the album opened, the 21st, past the songs' count.
m,w,rs=album_grid(30); m.paint(w)
for _ in range(20): m.call()
assert m.selected(w)==20
m.page_list(3,name='albuminfo_page'); m.nodes[m.top]['anim_hint']='htranslate'; m.albums=12; cards=len(m.rounded); m.paint(w,gap=0)
assert m.selected(w)==20 and len(m.rounded)>cards and m.rounded[-1]['rect'][0]==14+118*2+ti,m.rounded[cards:]; passed()
# Albums' list form binds no row past the showlist's end (ALBUM_ROW_BOUND): stock's on_load_data (0x4a57c8) bound the row
# at the list's size too, which read past an album's songs while they held the showlist (the reported crash).
def album_row_bound():
    k=QueueMachine(page='album_page',cls=O['CLASS_ALBUMS'],rows=10); k.word(syms['album_modetype'],0); r=k.node('table_row')
    def bind(i): k.calls=[]; k.call(address=0x4a57c8,args=(0,i,r,0),gap=0); return [c[0] for c in k.calls]
    assert bind(9)==['deque_size','widget_lookup'] and bind(10)==bind(11)==['deque_size']
album_row_bound(); passed()
# A list that loads more at its end (stock's Tidal lists whose scroll-end handler fetches the next page) keeps hard ends;
# one-row lists never wrap.
for name in ('tidal_viewall_page','tidal_search_dialog'):
    m,w,es=walk(6,5,height=96,extent=288,name=name)
    assert m.call(gap=100)==11 and m.selected(w)==5
    m.paint(w,gap=0); assert m.sel()==(0,48,240,48)
    assert m.call(gap=100)==11 and m.selected(w)==5
    passed()
# Every other list carries over as Library lists do: the hold menu, Now Playing's More page, settings, View Queue.
for name in ('playermore_page','sortselect_dialog','playset_page','sysset_page','display_page','playerqueue_page'):
    m,w,es=walk(6,5,height=96,extent=288,name=name)
    assert m.call(gap=100)==11 and m.selected(w)==5
    assert m.call(gap=O['EDGE_PAUSE_MS'])==11 and m.selected(w)==0,(name,m.selected(w))
    passed()
m=Machine(); w,es=m.page_list(1,height=96,extent=96,name='playlist_page')
m.paint(w)
for _ in range(3): assert m.call(gap=100)==11 and m.selected(w)==0
m.paint(w,gap=0); assert m.sel()==(0,0,240,48)
passed()


sel=lambda m:[c[:2] for c in m.calls if c[0].startswith('batch_')]

for callback,button,pages in (
    (0x4af608,'track', ['artistinfo_page']),
    (0x4a7c98,'albuminfo', ['artistinfo_page','albuminfo_page']),
    (0x53b7e0,'', ['playerjumpinfo_page']),
):
    for lookup in (False,True):
        for selected in (0,2):
            m=LookupMachine(['home_page','playing_page']+pages,selected,lookup)
            w=m.node('button',f'{button}_{selected}'); m.word(w+0x10,m.string(f'{button}_{selected}'))
            m.word(w+0x78,selected); m.word(m.event+0x10,w)
            assert m.call(address=callback,args=(w,m.event,0,0),gap=0)==0
            assert m.opened[-1]==('playing_page',['Row 0','Row 1','Row 2'],selected,0xf001,2)
            unwind=lookup or callback==0x53b7e0
            assert [m.nodes[w]['name'] for w in m.stack]==(['home_page'] if unwind else ['home_page','playing_page']+pages)
            assert m.backs==0
            assert m.closed==(list(reversed(pages))+['playing_page'] if unwind else [])
            passed()

# Now Playing More's Artist info (stock's 0x53d41c, build.py MORE_ARTIST_CLOSE, #303) closes the artist page and the
# album page the song was played from before it opens the artist's: stock asked for both by name and closed them by
# their asset paths, which no window is named, so a second artist page shared the first's record and each close freed it.
m=LookupMachine(['home_page','localclass_page','artistinfo_page','albuminfo_page','playing_page','playermore_page'],lookup=False)
m.byte(syms['g_play_id3_info']+0x504,1); m.word(O['MCL_POS'],1)  # the playing track names an artist
assert m.call(address=0x53d41c,args=(m.top,m.event,0,0),gap=0)==0
assert m.closed==['playermore_page','artistinfo_page','albuminfo_page'] and m.backs==0
assert m.opened==[('localmusic/artistinfo_page',0xf001,m.items(m.get(syms['mcl_pdeqplaylist']))[1])]
assert m.u.mem_read(syms['g_songerinfo_flag'],1)==b'\1'; passed()
# Under Album Artist its row is named by the album artist (build.py MORE_ARTIST_ROW), as Go to Artist's: a copy, the
# queue's row left as it was.
m=LookupMachine(['home_page','playing_page','playermore_page'],lookup=False)
m.word(O['MCL_POS'],1); m.word(syms['artist_type'],1)
row=m.items(m.get(syms['mcl_pdeqplaylist']))[1]; m.word(row+O['REC_ALBUM_ARTIST'],m.string('Band'))
m.mock('player_set_coverinfo','usleep@GLIBC_2.0','toolsGetFileSize')
m.call(address=syms['player_get_id3info'],args=(0,0,0,0),gap=0)  # stock leaves the album artist in the queue only
assert m.call(address=0x53d41c,args=(m.top,m.event,0,0),gap=0)==0
page,cls,r=m.opened[-1]
assert page=='localmusic/artistinfo_page' and cls==0xf001 and r!=row and m.text(m.get(r+O['REC_ARTIST']))=='Band'
assert m.get(r+O['REC_PATH'])==m.get(row+O['REC_PATH']) and m.text(m.get(row+O['REC_ARTIST']))=='Artist'; passed()

# Now Playing targets the queue even when the last browsed list has unrelated rows.
for state in (3,2):  # paused and playing both expose the same actions
    m=playing_menu(); m.handlers.pop(syms['mclGetPlayStatus'],None); m.word(0xa55cc4,state)
    m.press(5000); assert m.release()==1
    m.press(6000); assert m.hold()==11 and m.labels()==SONG_MENU[:2]+['View Queue', 'Save Queue as Playlist']+SONG_MENU[2:]+["Shuffle","Repeat","Group by: Album"]
    assert m.nodes[m.title]['text']=='B' and m.release()==0
    m.press(7000); assert m.release()==1 and m.get(0xa55cc4)==state; passed()
# A tagged song's menu is titled by its tag, not its file name.
m=playing_menu(); m.word(m.items(m.get(syms['mcl_pdeqplaylist']))[1]+O['REC_TITLE'],m.string('Bee'))
m.press(6000); assert m.hold()==11 and m.nodes[m.title]['text']=='Bee'; passed()
# A song in a hidden folder isn't in the Library: no Go to rows, unless its app's q2app has goto=1 (addon_goes).
m=playing_menu(); m.word(m.items(m.get(syms['mcl_pdeqplaylist']))[1]+O['REC_PATH'],m.string('/mnt/mmc/.podcasts/Show/B.mp3'))
m.press(6000); assert m.hold()==11 and m.labels()==SONG_MENU[:2]+['View Queue', 'Save Queue as Playlist']+SONG_MENU[2:4]+["Shuffle","Repeat","Group by: Album"],m.labels(); passed()
# A folder play's untagged record: the player's parsed title once it has parsed that file.
m=playing_menu(); id3=syms['g_play_id3_info']; m.u.mem_write(id3,b'/p/B\0'); m.u.mem_write(id3+O['ID3_TITLE'],b'Parsed\0')
m.press(6000); assert m.hold()==11 and m.nodes[m.title]['text']=='Parsed'; passed()
m=playing_menu(); assert m.run(2) is None and m.opened[-1][0]=='playerqueue_page' and m.names()==['A','B','C'] and not m.playback(); passed()
for action,expected,said in ((0,['A','B','B','C'],None),(1,['A','B','C','B'],None)):
    m=playing_menu(); assert m.run(action)==said and m.names()==expected and not m.playback(); passed()
m=playing_menu(); assert m.run(4) is None
assert [c[2:] for c in m.calls if c[0]=='batch_add_file']==[(0xf00a,m.get(syms['mcl_pdeqplaylist']))]
assert sel(m)[:2]==[('batch_init_selectrecord',3),('batch_set_selectitem',1)]; passed()
m=playing_menu(); m.favs.add('B'); assert m.run(4) is None
assert [c[1] for c in m.calls if c[0]=='deleteMusicFromFav']==[m.items(m.get(syms['mcl_pdeqplaylist']))[1]]; passed()
m=playing_menu(); m.run(5)
assert m.opened[-1]==('localmusic/playlist_page',0x2f001)
assert sel(m)==[('batch_init_selectrecord',3),('batch_set_selectitem',1)]; passed()
for action,page in ((6,'playerjumpinfo_page'),(7,'localmusic/artistinfo_page')):
    m=playing_menu(); m.config['ARTISTCF']='0'; m.run(action); assert m.opened[-1][0]==page
    if action==7: assert m.opened[-1][2]==m.items(m.get(syms['mcl_pdeqplaylist']))[1]
    passed()
for stage in ('open','action'):
    for change in ('advance','replace','resize','other','song','cue','stream'):
        m=playing_menu(); m.press(100)
        if stage=='action': assert m.hold()==11; m.release(); m.pick(0)
        else: assert m.call(O['KEY_PLAY'],address=syms['on_wm_keylong_fun'],event_type=O['EVT_KEY_LONG'],gap=0)==11
        q=m.get(syms['mcl_pdeqplaylist'])
        if change=='advance': m.word(O['MCL_POS'],2)
        elif change=='replace': m.word(syms['mcl_pdeqplaylist'],m.deque([m.song(c) for c in 'ABC']))
        elif change=='resize': m.items(q).append(m.song('D'))
        elif change=='other': m.word(m.items(q)[0]+O['REC_PATH'],m.string('/different'))
        elif change=='song': m.word(m.items(q)[1]+O['REC_PATH'],m.string('/different'))
        elif change=='cue': m.word(m.items(q)[1]+O['REC_CUE_START'],123)
        else: m.word(O['MCL_TYPE'],5)
        m.advance(0)
        if stage=='open': assert m.nodes[m.top]['name']=='playing_page'
        else: assert m.names(q)==(['A','B','C','D'] if change=='resize' else ['A','B','C'])
        assert not m.playback(); passed()
for kw in ({'queue':0},{'queue':1},{'queue':3}):
    m=playing_menu(**kw)
    if kw['queue']==3: m.word(O['MCL_TYPE'],5)
    m.press(100); assert m.hold()==0 and m.nodes[m.top]['name']=='playing_page'; passed()
m=playing_menu(); m.airplay=2; m.press(100); assert m.hold()==0; passed()

# The existing non-pooled playlist rows are guarded at their final click dispatch.
for stale in (False,True):
    m=PlayingPlaylistMachine(); m.run(5)
    assert m.nodes[m.top]['name']=='playlist_page'
    for row in m.playlist_rows:
        f,ctx=m.handler(row,O['EVT_CLICK']); assert f!=m.STOCK_PICK and ctx==row
    if stale: m.word(O['MCL_POS'],2)
    f,ctx=m.handler(m.playlist_rows[2],O['EVT_CLICK'])
    assert m.call(address=f,args=(ctx,m.event,0,0),gap=0)==0  # a STOP would leave the scroll_view its grab
    assert m.added==([] if stale else ['B'])
    if not stale: assert sel(m)==[('batch_init_selectrecord',3),('batch_set_selectitem',1)]
    f,ctx=m.handler(m.top,O['EVT_DESTROY']); m.call(address=f,args=(ctx,m.event,0,0),gap=0)
    m.top=m.stack[0]; m.press(200); assert m.hold()==11; passed()

for count in (0,3):
    for mode in (0,1,2):
        m=PlaylistMachine(count,mode); kids=m.rebuild()
        assert len(kids)==count+(0 if mode else 1)
        previous=len(kids); kids=m.rebuild(); assert len(kids)==previous
        # Restacking leaves stock's numeric button names/context unchanged.
        if count:
            row=kids[0 if mode else 1]
            button=m.nodes[row]['children'][0]
            assert m.nodes[button]['name']=='0'
            assert m.handler(button,O['EVT_CLICK'])==(m.STOCK_PICK,button)
        passed()

for stale in (False,True):
    m=PlaylistMachine(3,2)
    # Open through Now Playing so the picker is tracked, then rebuild as creation does.
    m.top=m.stack[0]; m.run(5); page=m.top
    m.view=m.nodes[page]['children'][0]; m.nodes[m.view]['name']='scroll_view'
    m.word(syms['p_deque_playlist'],m.deque([m.song('Created')]))
    kids=m.rebuild(); button=m.nodes[kids[0]]['children'][0]
    f,ctx=m.handler(button,O['EVT_CLICK']); assert f!=m.STOCK_PICK
    if stale: m.word(O['MCL_POS'],2)
    assert m.call(address=f,args=(ctx,m.event,0,0),gap=0)==0
    assert m.added==([] if stale else ['B']); passed()

# Classic's Playlists: rows over stock's own page. Stock's toolbar builder, row builder, row click and
# its handlers run for real; each hidden widget's click runs its real handlers, nested, as stock's dispatch.
NEW,EDIT,IMPORT='New Playlist…','Select Playlists…','Import Playlists'

# The list: stock's rows two lines high, its tile row and toolbar hidden; New Playlist and Edit
# Playlists head it and Import Playlists ends it, each 32 px; the bar says Playlists; none of select mode's other rows show.
m=ClassicPlaylistMachine(); kids=m.rebuild()
assert m.rows()==[NEW,EDIT]+LISTS+[IMPORT] and m.bar()=='Playlists'
assert m.nodes[kids[0]]['visible']==0 and m.nodes[m.nav]['visible']==0
assert [m.row_text(r) for r in kids[1:4]]==['Select All',NEW,EDIT]
for row,text in zip(kids[4:7],LISTS):
    button=m.nodes[row]['children'][0]; info=next(k for k in m.nodes[button]['children'] if m.nodes[k]['name']=='view_info')
    title,second=m.nodes[info]['children']
    assert m.get(row+O['W_H'])==52 and m.get(button+O['W_H'])==52 and m.get(button+O['W_W'])==375
    assert m.nodes[row]['name']=='_page_tall'
    # A label draws nothing in a box shorter than its font: 28 and 17 px under Classic.
    assert m.nodes[second]['text']=='3 Songs' and m.get(title+O['W_H'])==28 and m.get(second+O['W_H'])==18
    assert signed(m.get(title+O['W_Y']))==-1 and m.get(second+O['W_Y'])==28 and m.get(info+O['W_X'])==20 and m.get(info+O['W_W'])==289
    more=next(k for k in m.nodes[button]['children'] if m.nodes[k]['name'].startswith('img_more'))
    assert m.nodes[more]['visible']==1 and m.get(more+O['W_X'])==321 and m.nodes[more]['image']=='unselect'
action=[r for r in kids if m.row_text(r)==NEW][0]
assert m.get(action+O['W_H'])==32 and m.get(m.nodes[m.nodes[action]['children'][0]]['children'][0]+O['W_H'])==32>=27
# ... the separators: every shown row but the list's last.
assert [m.nodes[r]['name'] for r in kids if m.nodes[r]['visible']]==['_page_tall']*5+['']; passed()

# New Playlist and Select Playlists head the list; the page opens on its first playlist below them, as stock's and the
# iPod's lists of playlists alone do. The wheel reaches them, and Centre reaches stock's own handlers.
m=ClassicPlaylistMachine(); m.rebuild(); m.paint(m.view); assert m.selected(m.view)==2 and m.rows()[2]=='List 0'
cpm_wheel(m,O['KEY_NEXT'],2); assert m.selected(m.view)==4
cpm_wheel(m,O['KEY_PREV'],3); assert m.selected(m.view)==1 and not m.dialogs
cpm_wheel(m,O['KEY_PREV']); assert m.selected(m.view)==0
cpm_centre(m); assert m.dialogs==['dialog/addplaylist_dialog'] and m.navbar()==0
cpm_wheel(m,O['KEY_NEXT']); cpm_centre(m); assert m.navbar()==1 and m.dialogs==['dialog/addplaylist_dialog']; passed()
# ... an empty list opens on New Playlist.
m=ClassicPlaylistMachine(0); m.rebuild(); m.paint(m.view); assert m.selected(m.view)==0; passed()

# Select Playlists is stock's select mode with its toolbar hidden: Select All first, Import and Done last, the bar's own
# word; the selection goes on the first playlist. Return leaves the mode, not the page, and stock's rows come back.
m=ClassicPlaylistMachine(); m.rebuild(); m.paint(m.view); cpm_wheel(m,O['KEY_PREV']); cpm_centre(m)
assert m.navbar()==1 and m.marks==[0,0,0] and m.nodes[m.nav]['visible']==0
assert m.rows()==['Select All']+LISTS+['Import Playlists','Done'] and m.bar()=='Select Playlists' and m.selected(m.view)==1
button=m.row_button('List 0'); choice=next(k for k in m.nodes[button]['children'] if m.nodes[k]['name'].startswith('img_choice'))
info=next(k for k in m.nodes[button]['children'] if m.nodes[k]['name']=='view_info')
assert m.nodes[choice]['visible']==1 and m.get(choice+O['W_X'])==333 and m.get(info+O['W_X'])==20 and m.get(info+O['W_W'])==309
f,ctx=m.handler(m.top,O['EVT_KEY_UP']); assert f!=0x4f2a24
ev=m.alloc(0x40); m.word(ev,O['EVT_KEY_UP']); m.word(ev+O['EVENT_KEY'],O['KEY_RETURN'])
assert m.call(address=f,args=(ctx,ev,0,0),gap=0,clear=False)==11; m.advance(0,clear=False)
assert m.navbar()==0 and m.top in m.stack and m.rows()==[NEW,EDIT]+LISTS+[IMPORT] and m.bar()=='Playlists' and m.selected(m.view)==2
# ... and out of it, Return is stock's: the page closes.
assert m.call(address=f,args=(ctx,ev,0,0),gap=0,clear=False)==11 and any(c[0]=='q:window_close' or c[0]=='window_close' for c in m.calls); passed()

# Marks name their count: Export and Delete appear once one is marked, the selection stays on its row as they do.
m=ClassicPlaylistMachine(); m.rebuild(); m.paint(m.view); m.tap(m.row_button(EDIT)); m.stack_rows(); m.paint(m.view)
cpm_wheel(m,O['KEY_NEXT']); assert m.selected(m.view)==2
cpm_centre(m); assert m.marks==[0,1,0] and m.bar()=='1 Selected' and m.selected(m.view)==2
assert m.rows()==['Select All']+LISTS+['Import Playlists','Export 1 Playlist','Delete 1 Playlist…','Done']
m.tap(m.row_button('List 0')); assert m.marks==[1,1,0] and m.bar()=='2 Selected' and m.rows()[-3:-1]==['Export 2 Playlists','Delete 2 Playlists…']
# ... and a mark taken back takes its rows with it: none marked, no Export or Delete (the count ran before the mark).
m.tap(m.row_button('List 0')); m.tap(m.row_button('List 1')); assert m.marks==[0,0,0] and m.bar()=='Select Playlists'
assert m.rows()[-2:]==['Import Playlists','Done']
m.tap(m.row_button('List 1')); m.tap(m.row_button('List 0')); assert m.marks==[1,1,0] and m.bar()=='2 Selected'
m.tap(m.row_button('Select All')); assert m.marks==[1,1,1] and m.bar()=='3 Selected' and m.rows()[-2]=='Delete 3 Playlists…'
# ... and then reads Deselect All, which clears them: stock's toggle on g_allselect_flag.
assert m.rows()[0]=='Deselect All' and m.u.mem_read(O['G_ALLSELECT_FLAG'],1)==b'\1'
m.tap(m.row_button('Deselect All')); assert m.marks==[0,0,0] and m.bar()=='Select Playlists' and m.rows()[-2:]==['Import Playlists','Done']
assert m.rows()[0]=='Select All'
# ... every row marked by hand sets the flag too, so it reads Deselect All and clears them.
for name in LISTS: m.tap(m.row_button(name))
assert m.marks==[1,1,1] and m.rows()[0]=='Deselect All'
m.tap(m.row_button('Deselect All')); assert m.marks==[0,0,0] and m.rows()[0]=='Select All'; passed()

# Export in select mode reaches stock's handler, marked: exportPlayList's first argument 0 and the marks kept. The card has
# the lists before stock goes on (ringnav_export).
m=ClassicPlaylistMachine(); m.rebuild(); m.tap(m.row_button(EDIT)); m.stack_rows(); m.tap(m.row_button('List 1'))
m.tap(m.row_button('Export 1 Playlist'))
assert m.confirms and m.exports==[(0,[0,1,0])] and not m.deletes
assert [m.text(c[1]) if c[1] else c[0] for c in m.calls if c[0] in ('exportPlayList','system@GLIBC_2.0')][-2:]==['exportPlayList','sync']
# A dialog's close is stock's mode's end: its foreground handler rebuilds, and the rows follow.
m.answer=0; assert m.call(address=m.REBUILD_DONE,args=(m.top,0,0,0),gap=0,clear=False)==0; m.stack_rows()
assert m.navbar()==0 and m.rows()==[NEW,EDIT]+LISTS+[IMPORT] and m.bar()=='Playlists'
# ... and Export all goes through Select All.
m.tap(m.row_button(EDIT)); m.stack_rows(); m.tap(m.row_button('Select All')); m.answer=10; m.tap(m.row_button('Export 3 Playlists'))
assert m.exports[-1]==(0,[1,1,1]); passed()

# Delete takes stock's confirm, once: Cancel deletes nothing, and OK deletes the marked. A row scrolled past or a selection
# moved can't reach it: each row clicks its own action, and a turn of the wheel cancels a pending Centre.
m=ClassicPlaylistMachine(); m.rebuild(); m.paint(m.view); m.tap(m.row_button(EDIT)); m.stack_rows(); m.paint(m.view)
m.tap(m.row_button('List 2')); m.stack_rows(); m.paint(m.view)
assert m.rows()[-2]=='Delete 1 Playlist…'
cpm_wheel(m,O['KEY_NEXT'],5); assert m.selected(m.view)==6   # Delete's row
m.call(O['KEY_CENTER']); m.call(O['KEY_PREV'],gap=10); m.advance(O['DOUBLE_CLICK_MS'],clear=False); m.advance(0,clear=False); m.paint(m.view)
assert not m.confirms and not m.deletes and m.selected(m.view)==5  # Export's row, never fired
cpm_wheel(m,O['KEY_PREV'],3); assert m.selected(m.view)==2
cpm_centre(m); assert m.marks==[0,1,1] and not m.confirms and not m.deletes  # the row's mark, nothing more
m.answer=0; m.tap(m.row_button('Delete 2 Playlists…')); assert len(m.confirms)==1 and not m.deletes
m.answer=10; m.tap(m.row_button('Delete 2 Playlists…')); assert len(m.confirms)==2 and m.deletes==[[0,1,1]]; passed()

# Import is a row of the list, empty or not, and of Select Playlists; an empty list's label holds its font.
m=ClassicPlaylistMachine(0); kids=m.rebuild()
assert m.rows()==[NEW,'Import Playlists'] and m.nodes[m.row_button(NEW)]['visible']
note=next(k for k in m.nodes[m.top]['children'] if m.nodes[k]['name']=='_pl_none')
assert m.nodes[note]['text']=='No Playlists' and m.nodes[note]['visible']==1 and m.get(note+O['W_H'])==32>=27 and m.get(note+O['W_Y'])==124
m.tap(m.row_button('Import Playlists')); assert m.confirms and any(c[0]=='importPlayList' for c in m.calls)
m.lists('Made'); m.rebuild(); assert m.rows()==[NEW,EDIT,'Made',IMPORT] and m.nodes[note]['visible']==0
for mode in (0,1):
    if mode: m.tap(m.row_button(EDIT)); m.stack_rows()
    n=sum(c[0]=='importPlayList' for c in m.calls); m.tap(m.row_button(IMPORT)); assert m.navbar()==mode and sum(c[0]=='importPlayList' for c in m.calls)==n+1
passed()

# The picker: no toolbar, the list's rows without dots, New Playlist first (no Edit), opening on the first playlist,
# and a tap where dots would be picks, never More.
m=ClassicPlaylistMachine(3,1); kids=m.rebuild(); m.paint(m.view)
assert m.rows()==[NEW]+LISTS and m.bar()=='Playlists' and m.selected(m.view)==1
assert [m.nodes[r]['name'] for r in kids]==['_page_tall']*3+['']
button=m.row_button('List 1'); more=next(k for k in m.nodes[button]['children'] if m.nodes[k]['name'].startswith('img_more'))
assert m.nodes[more]['visible']==0
f,ctx=m.handler(button,O['EVT_CLICK']); assert f!=m.STOCK_PICK
m.tap(m.row_button(NEW)); assert m.dialogs==['dialog/addplaylist_dialog']
ev=m.alloc(0x30); m.word(ev,O['EVT_CLICK']); m.word(ev+O['EVENT_X'],300)
m.mock('tk_thread_create','tk_thread_start','widget_set_enable')
m.call(address=f,args=(ctx,ev,0,0),gap=0,clear=False); assert not m.mores and any(c[0]=='tk_thread_create' for c in m.calls); passed()

# A playlist row's click runs pl_pick alone, which counts the marks after stock's: every dress is on stock's fresh rows,
# PLAYLIST_PICK their one.
m=ClassicPlaylistMachine(); m.rebuild(); m.rebuild()
for t in LISTS: assert [f for e,f,c in m.nodes[m.row_button(t)]['handlers'] if e==O['EVT_CLICK']]==[payload_syms['pl_pick']]
passed()
# A row's More: in the normal list a tap on the dots is stock's, and the hold finds the row by them; a row of ours has no
# menu, so its hold does nothing under Classic (never Play/Pause).
m=ClassicPlaylistMachine(); m.rebuild(); m.paint(m.view)
ev=m.alloc(0x30); m.word(ev,O['EVT_CLICK']); m.word(ev+O['EVENT_X'],300)
m.nested(0x4b49b0,m.row_button('List 2'),ev,0,0); assert m.mores==[2]
m.press(100); assert m.hold()==11 and m.nodes[m.top]['name']=='sortselect_dialog' and m.labels()[-1]=='More\u2026'
m=ClassicPlaylistMachine(); m.rebuild(); m.paint(m.view); cpm_wheel(m,O['KEY_PREV'],2)
assert m.selected(m.view)==0
m.press(200); before=m.top; assert m.hold()==11 and m.top==before; passed()

# Dots and tick: the theme's own, in the row's coordinates, grey, none on the band (its chevron's): 18 px across, centred in the row.
m=ClassicPlaylistMachine(); m.rebuild(); m.paint(m.view); assert m.selected(m.view)==2
for t,dots in (('List 0',[]),('List 1',[(16,24,4,4),(23,24,4,4),(30,24,4,4)])):
    more=next(k for k in m.nodes[m.row_button(t)]['children'] if m.nodes[k]['name'].startswith('img_more'))
    m.call(address=HOOKS['widget_on_paint_background'][0],args=(more,m.canvas,0,0),gap=0)
    m.rounded=[]; m.call(address=HOOKS['widget_on_paint_border'][0],args=(more,m.canvas,0,0),gap=0,clear=False)
    assert [r['rect'] for r in m.rounded]==dots, t
passed()
m.tap(m.row_button(EDIT)); m.stack_rows(); m.tap(m.row_button('List 1'))
choice=next(k for k in m.nodes[m.row_button('List 1')]['children'] if m.nodes[k]['name'].startswith('img_choice'))
assert m.nodes[choice]['image']=='select' and m.marks==[0,1,0]
m.call(address=HOOKS['widget_on_paint_border'][0],args=(choice,m.canvas,0,0),gap=0)
assert [c[2:] for c in m.calls if c[0]=='canvas_fill_rect'][0]==(18,22); passed()

# The list's `>` sits in stock's More hit (x from 286): a tap left of the dots' column at the edge (x from 333), the `>`'s
# with it, opens the playlist, the dots are More; in select mode any tap marks. The picker draws no `>`: a pick adds and closes.
m=ClassicPlaylistMachine(); m.rebuild(); m.paint(m.view); assert m.icons
for x in (330,300):
    m.calls.clear(); m.tap(m.row_button('List 2'),x); assert not m.mores and any(c[0]=='navigator_to_with_context' for c in m.calls), x
m.tap(m.row_button('List 2'),340); assert m.mores==[2]
# ... the band's row draws its `>` and no dots: a tap there opens to the edge, its More is the hold's
assert m.selected(m.view)==2; m.calls.clear(); m.tap(m.row_button('List 0'),340)
assert m.mores==[2] and any(c[0]=='navigator_to_with_context' for c in m.calls)
m.tap(m.row_button(EDIT)); m.stack_rows(); m.tap(m.row_button('List 2'),330); assert m.mores==[2] and m.marks==[0,0,1]
m=ClassicPlaylistMachine(3,1); m.rebuild(); m.icons=[]; m.paint(m.view); assert not m.icons; passed()

# A page destroyed in select mode (held Return to Home) clears stock's flag; one destroyed outside it leaves the flag alone.
m=ClassicPlaylistMachine(); m.rebuild()
gone=[(f,ctx) for t,f,ctx in m.nodes[m.top]['handlers'] if t==O['EVT_DESTROY']]; assert len(gone)==1; f,ctx=gone[0]
m.byte(syms['g_navbar_status'],1); m.call(address=f,args=(ctx,0,0,0),gap=0,clear=False); assert m.navbar()==1
m.byte(syms['g_navbar_status'],0); m.tap(m.row_button(EDIT)); m.stack_rows(); assert m.navbar()==1
m.call(address=f,args=(ctx,0,0,0),gap=0,clear=False); assert m.navbar()==0; passed()

# Return in select mode: the latest click of a pass wins (Done over a Delete just tapped), and without Done's target it is stock's.
m=ClassicPlaylistMachine(); m.rebuild(); m.tap(m.row_button(EDIT)); m.stack_rows(); m.tap(m.row_button('List 1'))
ev=m.alloc(0x30); m.word(ev,O['EVT_CLICK']); m.on_click(m.row_button('Delete 1 Playlist…'),ev)
f,ctx=m.handler(m.top,O['EVT_KEY_UP']); key=m.alloc(0x40); m.word(key,O['EVT_KEY_UP']); m.word(key+O['EVENT_KEY'],O['KEY_RETURN'])
assert m.call(address=f,args=(ctx,key,0,0),gap=0,clear=False)==11; m.advance(0,clear=False)
assert not m.confirms and not m.deletes and m.navbar()==0 and m.rows()==[NEW,EDIT]+LISTS+[IMPORT]
m.tap(m.row_button(EDIT)); m.stack_rows()
for w,v in m.nodes.items():  # stock's Done gone from every widget it was bound to
    if (O['EVT_CLICK'],0x4b475c) in [h[:2] for h in v.get('handlers',())]: m.word(m.get(m.get(w+O['W_EMITTER']))+12,0)
assert m.call(address=f,args=(ctx,key,0,0),gap=0,clear=False)==11 and any(c[0] in ('q:window_close','window_close') for c in m.calls); passed()

# Stock's relayout of a playlist row (its own layouter, compact_row_layout) keeps pl_fit's places.
m=ClassicPlaylistMachine(); m.rebuild(); button=m.row_button('List 1')
info=next(k for k in m.nodes[button]['children'] if m.nodes[k]['name']=='view_info'); title,second=m.nodes[info]['children']
more=next(k for k in m.nodes[button]['children'] if m.nodes[k]['name'].startswith('img_more'))
assert m.get(m.get(button+O['W_CHILDREN_LAYOUT'])+O['CHILDREN_LAYOUT_VTABLE'])!=O['DEFAULT_LAYOUT_VTABLE']
native_row_layout(m,button)
assert (m.get(info+O['W_X']),m.get(info+O['W_W']),m.get(more+O['W_X']),m.get(more+O['W_W']))==(20,289,321,50)
assert signed(m.get(title+O['W_Y']))==-1 and m.get(second+O['W_Y'])==28; passed()

# Each playlist row's art (playlist_art.c), under Row Art alone (Classic's): stock's 52 px image takes the playlist's
# small art by name once its file is made, stock's placeholder till then. The songs are read once a rebuild; a build
# finished asks again for its playlist's rows alone (an ask can queue a failed one anew); the page closed stops the
# builds and the rows hear no more.
PL_ART=lambda cd: f'file:///mnt/mmc/.coverflow/pl_{cd}_0000abcd_s.jpg'
m=ClassicPlaylistMachine(rowart='1'); m.art={11:PL_ART(11)}; m.rebuild()
buttons=[m.row_button(name) for name in LISTS]
assert [m.nodes[pl_art_of(m,b)]['image'] for b in buttons]==['playlist_default',PL_ART(11),'playlist_default']
assert m.refreshes==1 and m.asks==[(10,'List 0',1),(11,'List 1',1),(12,'List 2',1)]
m.asks=[]; m.art[12]=PL_ART(12); pl_ready(m,12)
assert m.asks==[(12,'List 2',1)] and m.nodes[pl_art_of(m,buttons[2])]['image']==PL_ART(12) and m.refreshes==1
m.asks=[]; pl_ready(m,99); assert not m.asks  # a playlist no longer listed
# ... a playlist emptied, or left with albums without art: its re-ask finds none, and its row shows the placeholder, not
# the old 2x2.
del m.art[12]; pl_ready(m,12); assert m.nodes[pl_art_of(m,buttons[2])]['image']=='playlist_default'
m.art[12]=PL_ART(12); pl_ready(m,12); assert m.nodes[pl_art_of(m,buttons[2])]['image']==PL_ART(12)
# ... the image cache dropped (Light Mode, Corners, Theme: image_manager_unload_all): the rows hold names, not bitmaps, so
# stock's image paint loads each again by name; a rebuild names them again.
assert not [c for c in m.calls if c[0] in ('widget_load_image','image_manager_unload_all','image_manager_unload_bitmap_by_name')]
m.rebuild(); assert [m.nodes[pl_art_of(m,m.row_button(name))]['image'] for name in LISTS]==['playlist_default',PL_ART(11),PL_ART(12)]
f,ctx=m.handler(m.top,O['EVT_DESTROY']); m.call(address=f,args=(ctx,0,0,0),gap=0,clear=False)
assert m.stops==1; m.asks=[]; pl_ready(m,12); assert not m.asks; passed()
# ... Import, which writes every song it reads, stops the builds before stock's import runs; its rebuild asks again.
m=ClassicPlaylistMachine(rowart='1'); m.rebuild(); m.tap(m.row_button(EDIT)); m.stack_rows(); stops=m.stops
m.tap(m.row_button('Import Playlists')); assert m.stops==stops+1 and any(c[0]=='importPlayList' for c in m.calls); passed()
# Minimal and Modern, which have no Row Art, keep plain rows: stock's placeholder, nothing asked, read or stopped;
# and the Add to Playlist picker shares the page and stays as it is.
for theme,mode in (('0',0),('2',0),('0',1),('0',2)):
    CONFIG.update(THEME=theme); m=PlaylistMachine(0,mode); CONFIG.clear(); pl_art_lists(m,3); m.art={11:PL_ART(11)}; kids=m.rebuild()
    assert [m.nodes[pl_art_of(m,m.nodes[r]['children'][0])]['image'] for r in kids[-3:]]==['playlist_default']*3
    assert not m.asks and not m.refreshes and not [h for h in m.nodes[m.top].get('handlers',()) if h[0]==O['EVT_DESTROY']]; passed()
# Classic with Row Art on: a playlist's row is an album row, its art at x 22 and 52 px, the text from 80 to the dots'
# column; the dots, and select mode's marks, where they were.
m=ClassicPlaylistMachine(rowart='1'); m.art={11:PL_ART(11)}; m.rebuild()
assert m.rows()==[NEW,EDIT]+LISTS+[IMPORT] and m.asks==[(10,'List 0',1),(11,'List 1',1),(12,'List 2',1)]
for name,image in zip(LISTS,('playlist_default',PL_ART(11),'playlist_default')):
    button=m.row_button(name); art=pl_art_of(m,button); info=next(k for k in m.nodes[button]['children'] if m.nodes[k]['name']=='view_info')
    more=next(k for k in m.nodes[button]['children'] if m.nodes[k]['name'].startswith('img_more'))
    assert m.nodes[art]['visible'] and m.nodes[art]['image']==image and [m.get(art+O[k]) for k in ('W_X','W_Y','W_W','W_H')]==[22,0,52,52]
    assert (m.get(info+O['W_X']),m.get(info+O['W_W']),m.get(more+O['W_X']),m.nodes[more]['visible'])==(80,229,321,1)
m.art[12]=PL_ART(12); pl_ready(m,12); assert m.nodes[pl_art_of(m,m.row_button('List 2'))]['image']==PL_ART(12)
native_row_layout(m,m.row_button('List 1')); info=next(k for k in m.nodes[m.row_button('List 1')]['children'] if m.nodes[k]['name']=='view_info')
assert (m.get(info+O['W_X']),m.get(info+O['W_W']))==(80,229)
m.tap(m.row_button(EDIT)); m.stack_rows(); button=m.row_button('List 0'); art=pl_art_of(m,button)
choice=next(k for k in m.nodes[button]['children'] if m.nodes[k]['name'].startswith('img_choice'))
info=next(k for k in m.nodes[button]['children'] if m.nodes[k]['name']=='view_info')
assert m.nodes[art]['visible'] and m.get(art+O['W_X'])==22 and m.get(choice+O['W_X'])==333 and (m.get(info+O['W_X']),m.get(info+O['W_W']))==(80,249); passed()
# ... the picker keeps its text rows; with Row Art off, the rows are as they were (the tests above), their art hidden
# and none built for them.
for mode,rowart in ((1,'1'),(0,'0')):
    m=ClassicPlaylistMachine(3,mode,rowart); m.art={11:PL_ART(11)}; m.rebuild()
    for name in LISTS:
        button=m.row_button(name); info=next(k for k in m.nodes[button]['children'] if m.nodes[k]['name']=='view_info')
        assert not m.nodes[pl_art_of(m,button)]['visible'] and (m.get(info+O['W_X']),m.get(info+O['W_W']))==(20,289)
    assert not m.asks and not m.refreshes; passed()

# Stock's add mode is one global, left by a picker however it closes: a page coming back rebuilds as what it opened as.
for cls in (PlaylistMachine,ClassicPlaylistMachine):
    m=cls(3,0); kids=m.rebuild(); home=m.top; shown=len(kids)
    picker=m.node('window','playlist_page',[m.node('scroll_view','scroll_view')]); m.word(m.nodes[picker]['children'][0]+O['W_PARENT'],picker)
    m.word(m.mode,1); m.top,m.view=picker,m.nodes[picker]['children'][0]
    if cls is ClassicPlaylistMachine: m.nav=m.node('view','view_navbar',visible=0); m.nodes[picker]['children'].insert(0,m.nav)
    kids=m.rebuild(); assert m.get(m.mode)==1 and len(kids)==3+(cls is ClassicPlaylistMachine)
    m.top,m.view=home,m.nodes[home]['children'][-1]
    if cls is ClassicPlaylistMachine: m.nav=m.nodes[home]['children'][0]
    kids=m.rebuild(); assert m.get(m.mode)==0 and len(kids)==shown; passed()

# Playlist View: Cover Flow (Display, PLAYLISTCF): the page opens unseen (opacity 0, no slide) and its playlists go to
# Cover Flow on the next pass (coverflow_playlists, test/coverflow.py), the page shown under them for their Return; once
# per page, so coming back to it shows the list. Library's row, Home's list and shortcut 7 all open it through this
# rebuild. Off, the Add to Playlist picker, no playlists, or the page gone or covered first: the list, as before. Every
# theme, Row Art or not: the covers are the playlists' art.
pl_veiled=lambda m: m.u.mem_read(m.top+0x34,1)[0]==0 and m.nodes[m.top]['anim_hint']==''
pl_shown=lambda m: m.u.mem_read(m.top+0x34,1)[0]==0xff and m.nodes[m.top]['anim_hint']==PL_HINT
for base,theme,kw in ((PlaylistMachine,None,{}),(PlaylistMachine,'2',{}),(ClassicPlaylistMachine,None,{}),(ClassicPlaylistMachine,None,{'rowart':'1'})):
    m=pl_cf(base,theme=theme,**kw); m.rebuild()
    assert pl_veiled(m) and not m.handed and m.refreshes==1; m.advance(0,clear=False)  # one read of the songs, rows and covers
    assert bool(m.asks)==bool(kw),(base,theme,m.asks)  # the rows' art under Row Art alone
    assert m.handed==[['List 0','List 1']] and pl_shown(m),(base,theme)
    m.rebuild(); m.advance(0,clear=False); assert len(m.handed)==1 and pl_shown(m); passed()  # back on the page: the list
for base in (PlaylistMachine,ClassicPlaylistMachine):
    for count,mode,on in ((2,0,'0'),(2,1,'1'),(2,2,'1'),(0,0,'1')):
        m=pl_cf(base,count,mode,on); m.rebuild(); m.advance(0,clear=False)
        assert not m.handed and pl_shown(m),(base,count,mode,on); passed()
m=pl_cf(PlaylistMachine); m.rebuild()
f,ctx=m.handler(m.top,O['EVT_DESTROY']); m.call(address=f,args=(ctx,0,0,0),gap=0,clear=False)
m.advance(0,clear=False); assert not m.handed and m.stops==1; passed()  # Minimal's page: the covers' builds stop too
# ... or another window over it by the next pass: no covers, the page shown under it.
m=pl_cf(PlaylistMachine); m.rebuild(); page=m.top; m.top=m.node('window','other_page'); m.stack.append(m.top)
m.advance(0,clear=False); m.top=page; assert not m.handed and pl_shown(m); passed()
# Centre on a playlist under Minimal and Modern (coverflow.c): a click at x 0 on its row on the Playlists page under
# the covers, which stay; its list opens over them, so Return comes back to them, as from an album. The row is found
# by the playlist's cd_num: the list may have been read again, reordered, since the covers copied it.
for base in (PlaylistMachine,ClassicPlaylistMachine):
    m=pl_cf(base,count=3,on='0'); m.rebuild(); page=pl_under(m); m.clicks=[]; xs=[]
    m.on_click=lambda w,e,f=m.on_click: (xs.append(m.get(e+O['EVENT_X'])),f and f(w,e))
    m.call(address=payload_syms['playlist_open'],args=(page,10,0,0),gap=0,clear=False)  # List 0, now the third row
    assert [m.nodes[c]['name'] for c in m.clicks]==['2'] and xs==[0],(base,m.clicks); passed()
# ... stock's own row click, run from under the covers, opens the playlist as a tap on the page itself does.
opens=lambda m: [(c[0],m.text(c[1])) for c in m.calls if c[0]=='navigator_to_with_context']
picked=lambda m: m.get(syms['g_local_classinfo_save']+4)  # the cd_num of the playlist stock opens
m=pl_cf(ClassicPlaylistMachine,count=3,on='0'); m.rebuild(); pl_under(m); m.top=m.stack[-2]; m.stack.pop()
m.calls.clear(); m.tap(m.row_button('List 0')); tapped=opens(m)
assert tapped==[('navigator_to_with_context','localmusic/allmusic_page')] and picked(m)==10,(tapped,picked(m))
m=pl_cf(ClassicPlaylistMachine,count=3,on='0'); m.rebuild(); page=pl_under(m); m.calls.clear()
m.call(address=payload_syms['playlist_open'],args=(page,10,0,0),gap=0,clear=False); m.advance(0,clear=False)
assert opens(m)==tapped and picked(m)==10 and m.top==m.stack[-1] and m.nodes[m.top]['name']=='coverflow_page',(opens(m),tapped); passed()
# ... with stock's add mode left at 1 (a song's Add to Playlist picker over the covers) or 2 (Now Playing's, left with
# Return), still the open: the page's own mode, 0, goes back before stock's click reads it, which would add instead.
for left in (1,2):
    m=pl_cf(ClassicPlaylistMachine,count=3,on='0'); m.rebuild(); page=pl_under(m); m.calls.clear(); m.word(m.mode,left)
    m.call(address=payload_syms['playlist_open'],args=(page,10,0,0),gap=0,clear=False); m.advance(0,clear=False)
    assert opens(m)==tapped and picked(m)==10 and m.get(m.mode)==0,(left,opens(m),picked(m)); passed()
# ... stock finds the row by the playlist's place in the live list, in name order, and the page's rows are the list as it
# was built: one past them (a playlist added since sorts in, a song's Add to Playlist → New under the covers, and pushes
# the last ones past) has no row there, and the covers close, for the page to build its rows again as it comes to the
# front. Appended last, the new one is that one.
m=pl_cf(PlShut,count=3,on='0'); m.rebuild(); page=pl_under(m); m.calls.clear()
made=m.song('Made',4); m.word(made+O['REC_TITLE'],m.string('Made')); m.word(made+O['REC_DISC'],13)
m.word(syms['p_deque_playlist'],m.deque(m.items(m.get(syms['p_deque_playlist']))+[made]))
m.call(address=payload_syms['playlist_open'],args=(page,13,0,0),gap=0,clear=False); m.advance(0,clear=False)
assert m.shut==1 and not opens(m),(m.shut,opens(m)); passed()
# ... sorted in first, the new one opens from the first row, and the last of the old ones, now past the rows, closes them.
m=pl_cf(PlShut,count=3,on='0'); m.rebuild(); page=m.top; m.top=m.node('window','coverflow_page'); m.stack.append(m.top)
made=m.song('Made',4); m.word(made+O['REC_TITLE'],m.string('Made')); m.word(made+O['REC_DISC'],13)
m.word(syms['p_deque_playlist'],m.deque([made]+m.items(m.get(syms['p_deque_playlist']))))
m.calls.clear(); m.call(address=payload_syms['playlist_open'],args=(page,13,0,0),gap=0,clear=False); m.advance(0,clear=False)
assert m.shut==0 and opens(m)==tapped and picked(m)==13,(m.shut,opens(m),picked(m))
m.calls.clear(); m.call(address=payload_syms['playlist_open'],args=(page,12,0,0),gap=0,clear=False); m.advance(0,clear=False)
assert m.shut==1 and not opens(m),(m.shut,opens(m)); passed()

# Back from an opened playlist keeps its row: opening one writes the browsing state the other lists' memory hashes.
for cls in (PlaylistMachine,ClassicPlaylistMachine):
    m=cls(3,0); kids=m.rebuild(); m.paint(m.view)
    for _ in range(2): m.call(O['KEY_NEXT'])
    m.paint(m.view); row=m.selected(m.view); assert row==2+2*(cls is ClassicPlaylistMachine)
    m.u.mem_write(syms['g_local_classinfo_save']+4,b'\x07\0\0\0'); m.word(syms['g_class_type'],0xff13)
    kids=m.rebuild(); m.paint(m.view); assert m.selected(m.view)==row; passed()

# Classic: a recreated page comes back on the remembered playlist by its name, New and Edit above it and a playlist
# added before it shifting it down; the picker keeps its own.
m=ClassicPlaylistMachine(); m.rebuild(); m.paint(m.view); cpm_wheel(m,O['KEY_NEXT']); assert m.rows()[m.selected(m.view)]=='List 1'
m.lists('Added',*LISTS)
page=m.node('window','playlist_page',[m.node('scroll_view','scroll_view')]); m.word(m.nodes[page]['children'][0]+O['W_PARENT'],page)
m.nav=m.node('view','view_navbar',visible=0); m.nodes[page]['children'].insert(0,m.nav)
m.stack[-1]=m.top=page; m.view=m.nodes[page]['children'][-1]; m.rebuild(); m.paint(m.view)
assert m.rows()==[NEW,EDIT,'Added']+LISTS+[IMPORT] and m.rows()[m.selected(m.view)]=='List 1'; passed()

# Short press toggles once; a hold opens one menu titled by its row, its release is swallowed and
# the next short press toggles again. A repeated long event of the same press opens nothing.
m=QueueMachine(); page=m.top
m.press(5000); assert m.release()==1
m.press(6000); assert m.hold()==11 and m.nodes[m.top]['name']=='sortselect_dialog'
assert {c[1:] for c in m.calls if c[0]=='widget_off_by_func'}=={(m.top,O['EVT_KEY_UP'],O['SORTSELECT_KEYUP']),(m.back,O['EVT_CLICK'],O['SORTSELECT_CLOSE'])}
assert m.nodes[m.title]['text']=='Row 0' and m.labels()==[*SONG_MENU,'Start Selection']
assert m.hold()==0 and not any(c[0]=='navigator_to' for c in m.calls) and len(m.stack)==2
assert m.release()==0
m.press(6500); assert m.release()==1; passed()
# Return (the replaced dialog key-up) dismisses without the stock sort flag; other keys pass.
f,ctx=m.handler(m.top,O['EVT_KEY_UP']); ev=m.alloc(0x40); m.word(ev,O['EVT_KEY_UP']); m.word(ev+O['EVENT_KEY'],O['KEY_NEXT'])
assert m.call(address=f,args=(ctx,ev,0,0),gap=0)==0 and m.top!=page
m.word(ev+O['EVENT_KEY'],O['KEY_RETURN']); assert m.call(address=f,args=(ctx,ev,0,0),gap=0)==11
assert m.top==page and not m.toasts and m.names()==['A','B','C'] and m.u.mem_read(syms['g_sort_changeflag'],1)==b'\0'
passed()
# A dropped release (AWTK aborts keys when windows change) leaves a latch that must not eat a later
# press: the press time differs.
m=QueueMachine(); m.press(1); assert m.hold()==11
m.u.mem_write(m.status+O['INPUT_KEYS'],bytes(O['INPUT_KEY_SIZE'])); m.press(2); assert m.release()==1; passed()
# The hold cancels a pending centre click. Wheel and centre then act on the menu only and the list
# keeps its selection. Touch and centre arrive as the same click and run once.
m=QueueMachine(); m.call(); m.call(); assert m.selected(m.surface)==2
m.call(O['KEY_CENTER']); m.press(100); m.hold(); m.release(); m.advance(300); assert not m.dispatched()
m.paint(m.view); assert m.call()==11 and m.selected(m.view)==1 and m.selected(m.surface)==2
assert m.confirm()==11 and m.dispatched()[0][1]==m.nodes[m.view]['children'][1]
m.pick(1); m.pick(1); m.advance(0); blink_out(m)
assert m.names()==['A','B','C','Row 2'] and not m.toasts
assert m.top==page and m.selected(m.surface)==2 and not m.playback(); passed()
# Play next lands after the playing track, on the logical row of a recycled table. Later tracks,
# the shuffle pool and the previous index shift; duplicates stay; playback is never touched.
m=QueueMachine(); m.word(O['MCL_LASTPOS'],2)
assert m.run(0,steps=4) is None and m.names()==['A','Row 4','B','C']
assert m.pool()==[0,2,3,1] and m.mcl('MCL_LASTPOS')==3 and m.mcl('MCL_POS')==0
m.run(0); assert m.names()==['A','Row 4','Row 4','B','C'] and not m.playback(); passed()
# Stock fills a separate shuffle pool on each load. Only that pool changes size in the loop.
m=QueueMachine()
for n in (1,37,0):
    songs=m.deque([m.song(str(i)) for i in range(n)])
    assert m.call(address=syms['mclLoadPlayList'],args=(songs,0,0xf001,0),gap=0)==0
    assert m.pool()==list(range(n)) and m.names()==[str(i) for i in range(n)]
    queue=m.get(syms['mcl_pdeqplaylist'])
    assert sum(c[:2]==('deque_size',queue) for c in m.calls)==1
passed()
# An artist's albums use the stock detail queries (Albums, below Coverflow's); a folder row loads
# like folder_enter, then its subfolders in listing order, dot folders skipped. Only songs join, in
# order, and the staging deque is restored.
for cls,artist_type,page,query in ((0xff01,1,'album_page',('getMusicByAlbumAndAlbumSonger','Album','Artist')),
        (0xff01,0,'localclass_page',('getMusicByAlbumAndSonger','Album','Artist')),
        (0xf001,0,'folder_page',('toolsLoadDirectory','/mnt/sd/Music/Row 0/dir',None))):
    m=QueueMachine(page=page,cls=cls,pos=2); m.word(syms['g_artist_type'],artist_type)
    if page=='folder_page':
        m.word(m.row(0)+O['REC_TYPE'],4); m.listings['/mnt/sd/Music/Row 0/dir']=[m.song('T3'),m.song('.hidden',4)]
    want=['A','B','C','T1','T3','T2'] if page=='folder_page' else ['A','B','C','T1','T2']
    assert m.run(1) is None and m.names()==want and m.query[:3]==query, m.query
    assert page!='folder_page' or [m.text(c[1]) for c in m.calls if c[0]=='toolsLoadDirectory']==['/mnt/sd/Music/Row 0','/mnt/sd/Music/Row 0/dir']
    assert m.names(m.get(syms['tools_pdeq_directory']))==['staged'] and m.pool()==list(range(len(want)))
    passed()
# Artist, composer and genre rows, and their album lists, use batch_add_file's per-class queries.
for cls,artist_type,query in ((0xf004,0,('getMusicBySonger','Artist',None)),(0xf004,1,('getMusicByAlbumArtist','Artist',None)),
        (0xf005,0,('getMusicByComposer','Comp',None)),(0xf006,0,('getMusicByGenre','Pop',None)),
        (0xff02,0,('getMusicByAlbumAndComposer','Album','Comp')),(0xff03,0,('getMusicByAlbumAndGenre','Album','Pop'))):
    m=QueueMachine(page='localclass_page',cls=cls,pos=2); m.word(syms['g_artist_type'],artist_type)
    m.word(m.row(0)+0x20,m.string('Comp')); m.word(m.row(0)+0x1c,m.string('Pop'))
    assert m.run(1) is None and m.names()==['A','B','C','T1','T2'] and m.query[:3]==query, m.query
    assert m.query[3]==0 or cls<0xff00; passed()
# Queue category expansion uses music scope; folder expansion still includes spoken tracks.
for cls in (0xf004,0xf005,0xf006,0xff01,0xff02,0xff03,1):
    for action in (0,1):
        m=ScopedQueueMachine(page='folder_page' if cls==1 else 'localclass_page',cls=cls)
        m.found=[m.song('Music'),m.song('Episode'),m.song('Book')]
        for r,path in zip(m.found,('/mnt/mmc/Music/song.flac','/mnt/mmc/pOdCaStS/episode.mp3','/mnt/mmc/elsewhere/BOOK.M4B')):
            m.word(r+O['REC_PATH'],m.string(path))
        m.word(m.row(0)+0x20,m.string('Comp')); m.word(m.row(0)+0x1c,m.string('Pop'))
        if cls==1: m.word(m.row(0)+O['REC_TYPE'],4)
        assert m.run(action) is None
        added=['Music','Episode','Book'] if cls==1 else ['Music']
        assert m.names()==(['A']+added+['B','C'] if action==0 else ['A','B','C']+added)
        assert m.get(payload_syms['library_music'])==0
        assert m.names(m.get(syms['tools_pdeq_directory']))==['staged']
passed()
# An Unknown row (id -1) queries the empty name; an artist's All songs row (-2) sets the flag.
m=QueueMachine(page='localclass_page',cls=0xf004); m.word(m.row(0)+O['REC_ID'],-1); m.run(1)
assert m.query[:2]==('getMusicBySonger',None); passed()
m=QueueMachine(page='localclass_page',cls=0xff01); m.word(m.row(0)+O['REC_ID'],-2); m.run(1)
assert m.query==('getMusicByAlbumAndSonger','Album','Artist',1); passed()
GROUP=['Play Next','Add to Queue','Shuffle','Add to Playlist']
for kw,setup,want in (({},None,('Row 0',[*SONG_MENU,'Start Selection'])),
        ({},lambda m:m.favs.add('Row 0'),('Row 0',[*SONG_MENU[:2],'Remove from Favourites',*SONG_MENU[3:],'Start Selection'])),
        ({},lambda m:m.open_pages.update({'artistinfo_page','playerjumpinfo_page'}),('Row 0',[*SONG_MENU[:4],'Start Selection'])),
        ({'cls':0xff10,'page':'album_page'},None,('Row 0',[*SONG_MENU[:4],'Go to Artist','Start Selection'])),
        ({},lambda m:m.word(m.row(0)+O['REC_ALBUM'],0),('Row 0',[*SONG_MENU[:4],'Go to Artist','Start Selection'])),
        ({'cls':0xf003,'page':'album_page'},None,('Album',[*GROUP[:3],'Add to Favourites','Rate Album',GROUP[3],'Go to Artist','Sort: Album'])),
        ({'cls':0xff01,'page':'album_page'},None,('Album',GROUP)),
        # An artist's tabs set classinfo +0, not g_class_type: Albums first, then Songs after an album.
        ({'cls':0xff07,'page':'artistinfo_page'},lambda m:m.word(syms['g_local_classinfo_save'],0xff01),('Album',GROUP)),
        ({'cls':0xff01,'page':'artistinfo_page'},lambda m:(m.word(syms['g_local_classinfo_save'],0xff07),m.open_pages.add('artistinfo_page')),('Row 0',[*SONG_MENU[:5],'Start Selection'])),
        ({'cls':0xf004,'page':'localclass_page'},None,('Artist',[*GROUP[:3],'Add to Favourites','Rate Artist',GROUP[3]])),
        ({'cls':0xf006,'page':'localclass_page'},lambda m:m.word(m.row(0)+0x1c,m.string('Pop')),('Pop',GROUP)),
        ({'page':'folder_page','cls':1},lambda m:m.word(m.row(0)+O['REC_TYPE'],4),('Row 0',GROUP))):
    assert menu(QueueMachine(**kw),setup)==want, (kw,want); passed()
# Favourites: Add runs batch-select's Add to My Fav for the row alone, which tags a folder file;
# Remove deletes it, and on My Fav itself flags the list to reload as Now Playing's heart does.
m=QueueMachine(); assert m.run(2,steps=3) is None and m.names()==['A','B','C']
assert sel(m)==[('batch_init_selectrecord',20),('batch_set_selectitem',3),('batch_add_file',0xf001)]
assert [c[2:] for c in m.calls if c[0]=='batch_add_file']==[(0xf00a,m.get(syms['p_deque_showlist']))]; passed()
for cls,flag in ((0xf001,0),(0xf00a,1)):
    m=QueueMachine(cls=cls); m.favs.add('Row 0'); assert m.run(2) is None
    assert [c[1] for c in m.calls if c[0]=='deleteMusicFromFav']==[m.row(0)] and m.u.mem_read(syms['g_delete_flag'],1)[0]==flag
    passed()
# Add to playlist opens the stock playlist page in its add mode (context: 1 << 16 | class). A song's
# row is selected first, as the batch Add to playlist does, and the page adds it itself; an album's
# row selects nothing: its own songs are added at the pick (playlists.c pl_add_songs).
for kw,row,chosen in (({},3,[('batch_init_selectrecord',20),('batch_set_selectitem',1)]),({'cls':0xf003,'page':'album_page'},5,[])):
    m=QueueMachine(**kw); assert m.run(row,steps=1) is None
    assert m.opened[-1]==('localmusic/playlist_page',0x10000|m.get(syms['g_class_type']))
    assert sel(m)==chosen and m.names()==['A','B','C']; passed()
# Shuffle plays the collection's songs from a random one with shuffle saved, as Shuffle Songs.
# Then the payload's Shuffle Songs takes the queue over (test/playback.py), so Up Next has an order.
m=QueueMachine(cls=0xf004,page='localclass_page'); m.stock_load=1; m.handlers[payload_syms['playback_shuffle']]='stock_playback_shuffle'  # a payload call: no t9
assert m.run(2) is None
assert m.opened[-1][:2]==('playing_page',['T1','T2']) and m.opened[-1][2] in (0,1) and m.opened[-1][3:]==(0xf001,2) and [c[1:3] for c in m.calls if c[0]=='config_playmode']==[(2,1)]
assert [c[0] for c in m.calls].count('stock_playback_shuffle')==1; passed()
m=QueueMachine(cls=0xf004,page='localclass_page'); m.found=[]; assert m.run(2)=='Queue unchanged' and m.opened[-1][0]!='playing_page'; passed()
# The Queue menu's Shuffle drawing a long track that's playing isn't a pick of it: another song, the queue replaced as for
# any draw. Alone in the list it opens Now Playing, with no mode change, no load and no "Queue unchanged".
m=KeepsMachine(cls=0xf004,page='localclass_page'); m.stock_load=1; assert m.run(2) is None and m.opened[-1][0]=='playing_page' and m.opened[-1][2]!=m.drawn[0] and not m.nps
assert [c[1:3] for c in m.calls if c[0]=='config_playmode']==[(2,1)]; passed()
m=KeepsMachine(cls=0xf004,page='localclass_page'); m.found=m.found[:1]; assert m.run(2) is None and m.nps==1 and not [c for c in m.calls if c[0]=='config_playmode'] and m.opened[-1][0]!='playing_page'; passed()
# Go to album fills the album query as Now Playing's Album info and opens playerjumpinfo_page; Go to
# artist opens artistinfo_page with {class, record}. Closing either puts the browsing state back.
info=syms['g_local_classinfo_save']
for row,want in ((4,'playerjumpinfo_page'),(5,'localmusic/artistinfo_page')):
    m=QueueMachine(); m.config['ARTISTCF']='0'; m.u.mem_write(info,bytes(range(256))*3+bytes(144)); before=bytes(m.u.mem_read(info,912))
    page=m.top; assert m.run(row,steps=2) is None and m.opened[-1][0]==want and m.top!=page
    if row==4:
        assert m.get(info)==0xff10 and m.u.mem_read(info+9,1)==b'\0' and m.text(info+0xd)=='Album' and m.text(info+0x10d)=='Artist'
    else: assert m.opened[-1][1:]==(0xf001,m.row(2))
    f,ctx=m.handler(m.top,O['EVT_WINDOW_CLOSE']); m.call(address=f,args=(ctx,m.event,0,0),gap=0)
    assert bytes(m.u.mem_read(info,912))==before and m.names()==['A','B','C']; passed()
# An empty queue is filled by the stock loader without starting playback.
m=QueueMachine(queue=0); assert m.run(0) is None and m.names()==['Row 0'] and m.mcl('MCL_POS')==0
assert m.mcl('MCL_TYPE')==0xf001 and m.pool()==[0] and not m.playback(); passed()
# Gapless: a preload of pos+1 is closed exactly when the new tracks land there.
for row,pos,closed in ((0,0,True),(1,0,False),(1,2,True)):
    m=QueueMachine(pos=pos); m.word(O['MCL_PRELOAD'],1); m.word(O['MCL_FD'],9); m.run(row)
    assert (m.sent==[(9,b'{mcl-closegapless\\null}',23,0)] and m.mcl('MCL_PRELOAD')==-1) if closed else (not m.sent and m.mcl('MCL_PRELOAD')==1)
    passed()
# Shuffle: the patched mclNextSong call runs the stock pick, then plays the Play next track once.
assert struct.unpack_from('<I',demo,fileoff(demo,SHUFFLE_CALL[0]))[0]==jal(payload_syms['ringnav_shuffle'])
from build import WIFI_NAME_CALLS
# Wi-Fi names: the two decoder calls and a saved name's and password's closing quote are the payload's
# (patch/wifi_name.c). Stock's own code around each call, on what wpa_supplicant writes for a name: its row on the
# Wi-Fi page, the network joined (which stock compares with the row) and the saved name are the name's own bytes.
def wifi_names():
    for address, _, name in WIFI_NAME_CALLS: assert struct.unpack_from('<I',demo,fileoff(demo,address))[0]==jal(payload_syms[name])
    m=Machine(); sp,gp=0x70008000,GP
    def run(start,end,saved_gp,**regs):  # part of a stock function: its frame at sp, its gp, the registers it holds there
        m.word(sp+saved_gp,gp)
        for r,v in dict(regs,SP=sp,GP=gp).items(): m.u.reg_write(globals()['UC_MIPS_REG_'+r],v)
        m.u.emu_start(start,end,count=100_000); assert m.u.reg_read(UC_MIPS_REG_PC) in (end-4,end)  # unicorn may name the last one run
    for escaped,name in ((b'Home',b'Home'),(b'A',b'A'),(b' two words ',b' two words '),(b'x'*32,b'x'*32),(b'100%s',b'100%s'),
                         (b'a\\"b',b'a"b'),(b'\\"',b'"'),(b'\\"Home\\"',b'"Home"'),(b'a\\\\b',b'a\\b'),(b'end\\\\',b'end\\'),
                         (b'\\\\x41',b'\\x41'),(b'\\\\\\"',b'\\"'),(b'Sam\\xe2\\x80\\x99s',b'Sam\xe2\x80\x99s'),
                         (b'\\xd0\\x96'*16,b'\xd0\x96'*16),(b'\\xc4\\xe3',b'\xc4\xe3'),(b'a\\tb\\e',b'a\tb\x1b'),
                         (b'',b''),(b'\\x00'*8,b'')):  # the last two are hidden networks
        row=b'aa:bb:cc:dd:ee:ff\t2412\t-40\t[WPA2-PSK-CCMP][ESS]\t'+escaped+b'\n'
        m.u.mem_write(sp+0x40,row+b'\0'); m.word(sp+0x31c,0x5c51fc)
        run(0x5c7284,0x5c72e8,0x38,S3=sp+0x40,S6=sp+0x40+row.rindex(b'\t'),S4=0)
        assert m.raw(sp+0x144)==name,(escaped,m.raw(sp+0x144))
        m.u.mem_write(syms['g_wifiStatus'],bytes(0xf8)); m.u.mem_write(syms['g_wifiStatus']+0x12,escaped)
        m.word(0xa55d14,2); out=m.alloc(256)
        assert m.call(address=syms['networkGetConnectName'],args=(out,0,0,0),gap=0)==1 and m.raw(out)==name,(escaped,m.raw(out))
        if not name or min(name)<32 or max(name)>126: continue  # the supplicant saves such a name in hex, stock's to read
        for key,start,end,ptr in ((b'ssid="',0x5c8a48,0x5c8aa8,'S2'),(b'psk="',0x5c8bc4,0x5c8c18,'V0')):
            block=b'network={\n\t'+key+name+b'"\n\tkey_mgmt=WPA-PSK\n}\nnetwork={\n\tssid="B"\n}\n'
            conf=m.alloc(256); m.u.mem_write(conf,block+b'\0')
            run(start,end,0x10,**{'V0':0,'S0':sp+0x98,ptr:conf+block.index(key)})
            assert m.raw(sp+0x98)==name,(key,name,m.raw(sp+0x98))
    passed()
wifi_names()
# Stock's whole scan read (networkGetWifiResult) over a result with rows its stack has no room for: the networks around
# them are listed, and it returns to its caller.
from build import WIFI_ROW_CALL
class ScanRows(Machine):
    def __init__(self,rows):
        super().__init__(); self.file=[b"Selected interface 'wlan0'\n",b'bssid / frequency / signal level / flags / ssid\n',*rows]; self.found=[]; self.word(0xa3f74c,0x1000014); self.handlers[0x1000014]='rows:malloc'
        for n in ('strcpy@GLIBC_2.0','system@GLIBC_2.0','fopen@GLIBC_2.2','fgets@GLIBC_2.0','feof@GLIBC_2.0','fclose@GLIBC_2.2','strchr@GLIBC_2.0','deque_clear','deque_size',
                  'networkSSidRemoveDuplicate','_deque_push_back'): self.handlers[syms[n]]='rows:'+n.split('@')[0]
    def hook(self,u,address,size,unused):
        name=self.handlers.get(address,''); a,b,c=(u.reg_read(r) for r in REGS[:3])
        if not name.startswith('rows:'): return super().hook(u,address,size,unused)
        name=name[5:]; ret=0
        if name=='strcpy': u.mem_write(a,self.raw(b)+b'\0'); ret=a
        elif name=='malloc': ret=self.alloc(a)
        elif name=='fopen': ret=0x77
        elif name=='feof': ret=not self.file
        elif name=='fgets' and self.file:
            row,self.file[0]=self.file[0][:b-1],self.file[0][b-1:]; u.mem_write(a,row+b'\0'); ret=a
            if not self.file[0]: self.file.pop(0)
        elif name=='strchr': at=self.raw(a).find(bytes([b])); ret=a+at if at>=0 else 0
        elif name=='_deque_push_back': self.found.append((self.raw(self.get(b)),self.raw(self.get(b+4)),signed(self.get(b+0x10)),signed(self.get(b+0x14))))
        self.returns(ret)
near=lambda ssid,flags=b'[WPA2-PSK-CCMP][ESS]',head=b'aa:bb:cc:dd:ee:ff\t2412\t-40\t': head+flags+b'\t'+ssid+b'\n'
m=ScanRows([near(b'Home'),near(b'long flags',b'[WPA2-EAP+PSK+SAE-CCMP+GCMP-256]'*8),near(b'no flags',b''),near(b'Open',b'[ESS]'),b'aa:bb:cc:dd:ee:ff\t2412\n',near(b'x',head=b'aa:bb:cc:dd:ee:ff\t'+b'1'*200+b'\t-40\t'),b'y'*1200+b'\n',near(b'Caf\\xc3\\xa9')])
assert m.call(address=syms['networkGetWifiResult'],args=(0x1234,0,0,0),gap=0)==1
assert [f[0] for f in m.found]==[b'Home',b'long flags',b'Open',b'Caf\xc3\xa9'],m.found
assert [f[1] for f in m.found]==[b'[WPA2-PSK-CCMP][ESS]',(b'[WPA2-EAP+PSK+SAE-CCMP+GCMP-256]'*2)[:64],b'[ESS]',b'[WPA2-PSK-CCMP][ESS]'] and {f[2:] for f in m.found}=={(2412,-40)},m.found; passed()
m=QueueMachine(mode=2); m.run(0,steps=5); assert m.names()==['A','Row 5','B','C']
# Screen off, the window manager does not paint: stock blanks the framebuffer but paints on. A window
# animation still paints.
for light,animating in ((1,0),(0,0),(0,1)):
    s=Machine(); s.handlers[sleep_hook+12]='stock_sleep'
    vt=s.alloc(16); s.word(s.wm+0x94,vt); s.word(vt+0xc,0x400100); s.handlers[0x400100]='wm_vt_paint'
    s.byte(syms['g_backlight_status'],light); s.animating=animating
    s.call(address=sleep_hook,args=(0x1234,0,0,0),gap=0)  # the pass that sees the screen go off
    s.calls=[]; s.call(address=WM_PAINT_LEAF[1],args=(s.wm,0,0,0),gap=0,clear=False)
    assert ('wm_vt_paint' in [c[0] for c in s.calls])==bool(light or animating), (light,animating)
passed()
for want in (1,3):
    m.call(address=syms['mclNextSong'],args=(0,0,0,0),gap=0)
    assert m.picks[-1]==1 and m.mcl('MCL_POS')==want and any(c[0]=='mclStartPlayer' for c in m.calls)
passed()
