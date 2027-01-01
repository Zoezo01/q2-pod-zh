"""Icons, Display and the pages that reuse its list, Classic's and Modern's looks, themes switched live."""
from q2emu import *
from langpack import read_table

import subprocess
for name in ('local_album','list_folder','list_tidal','player_playlist',
             'small_stream','stream_app','tidal_fav_add','play_fav'):
    png=subprocess.check_output(['unsquashfs','-cat',str(B/'rootfs.squashfs'),
                                 'release/assets/default/raw/images/xx/'+name+'.png'])
    raw=imagemagick('png:-','-depth','8','rgba:-',data=png)
    colors=list(dict.fromkeys((raw[i]<<16|raw[i+1]<<8|raw[i+2],raw[i+3]) for i in range(0,len(raw),4)))
    sample=colors[::max(1,len(colors)//32)]
    got=image_pixels({},name,sample)
    assert all(c>>16==(c>>8&255)==(c&255) for c,a in got),name
    assert [a for c,a in got]==[a for c,a in sample],name
    if name in ('list_folder','list_tidal','player_playlist'): assert got==sample,name
passed()

m,main,_=display({},sub=0)
kids=m.nodes[main]['children']
assert len(kids)==6 and [row_text(m,r) for r in kids[2:4]+kids[5:]]==['Smart Awake','Night Shift: Off','Cover Flow']
keep_lit=kids[2]
assert m.icons_set==['system_display','switch_off','display_backlight','list_into','playset_covermode','list_into']
f,ctx=m.handler(m.nodes[kids[5]]['children'][0],O['EVT_CLICK']); m.calls=[]
assert ctx==2 and m.call(address=f,args=(ctx,m.event,0,0),gap=0)==0 and m.opened[-1]==('systemset/display_page',None) and m.get(payload_syms['display_sub'])==0; passed()
cfv=display_page(m,2); cf_refresh,cf_sort,cf_big,cf_position,cf_durations,cf_cards,cf_dup_albums,cf_dup_songs,cf_art_log,cf_blur=m.nodes[cfv]['children']
assert [row_text(m,r) for r in m.nodes[cfv]['children']]==['Refresh Cover Flow','Sort: Album','Fast Navigation','Position Bar',
    'Scan Song Durations','Show Action Covers','Hide Duplicate Albums','Hide Duplicate Songs','Log Failed Artwork','Blurred Background']
assert m.icons_set==['system_update','playset_covermode','playset_covermode','switch_off','playset_covermode','switch_off',
                     'playset_covermode','switch_on','playset_covermode','switch_on','playset_covermode','switch_on','playset_covermode','switch_on',
                     'playset_covermode','switch_off','playset_covermode','switch_off']
ctl=display_page(m,3); wheel,hold,gesture,scrub_one,keyboard,tone,hp,lock,wake,guard=m.nodes[ctl]['children']
assert [row_text(m,r) for r in (hold,gesture,scrub_one,keyboard)]==['Hold Return: Recent','Shortcut Gesture','Single Press Scrub','Keyboard']
assert m.handler(m.nodes[keyboard]['children'][0],O['EVT_CLICK'])[1]==DISPLAY_KEYBOARD
kb_rows=m.nodes[display_page(m,DISPLAY_KEYBOARD)]['children']
assert [row_text(m,r) for r in kb_rows]==['Extra Layout: Off','Full Keyboard','Wheel Typing','Keyboard Fonts']
assert all(switch_image(m,r)=='switch_off' for r in kb_rows[1:3]); passed()
# Show in Library uses the Library's stock keys and translated strings, including unavailable rows.
en=dict(read_table((B/'strings/en_US.bin').read_bytes()))
hv=display_page(m,5)
shown=[en.get(row_text(m,r),row_text(m,r)) for r in m.nodes[hv]['children']]
assert shown==['Genres','Era','Favourites','Ratings','Recently Added','Recently Played','Most Played','Hi-Res','Long Songs',
               'Podcasts','Audiobooks','Apps','Games','App Store','Upload Scrobbles']
assert m.icons_set[::2]==['system_display']*len(shown)
assert m.icons_set[1::2]==['switch_off' if r in ('Favourites','Hi-Res','Long Songs') else 'switch_on' for r in shown]; passed()
home_rows=m.nodes[display_page(m,DISPLAY_HOME)]['children']
layout,shortcut,pinned,folder,stream,full_cover=home_rows
assert [row_text(m,r) for r in home_rows]==['Layout: Split','Shortcut: Playlists','Pinned App: None','Show Folder','Show Streaming','Full Cover']
assert not m.nodes[full_cover]['visible'] and switch_image(m,full_cover)=='switch_off'
assert switch_image(m,folder)==switch_image(m,stream)=='switch_on'
bar_rows=m.nodes[display_page(m,DISPLAY_STATUS)]['children']
status_row,battery,time_title,show_q2,show_eq,rate=bar_rows
assert [row_text(m,r) for r in bar_rows]==['Style: Theme','Battery: Icon','Time in Title: Only on Home','Show Wordmark: Off','Show EQ: On','Show Sample Rate']
playing_rows=m.nodes[display_page(m,DISPLAY_PLAYING)]['children']
centred,np_status,fade_buttons,colour_bg,art,anim=playing_rows
assert [row_text(m,r) for r in playing_rows]==['Layout: Left','Show Status Bar','Fade Buttons','Coloured Background','playset_covermode','Animate Now Playing']
assert not m.nodes[fade_buttons]['visible'] and not m.nodes[colour_bg]['visible'] and m.nodes[np_status].get('visible',1)
view=display_page(m,1); kids=m.nodes[view]['children']
theme,light,accent,corners,home_link,status_link,playing_link,blur,popup_blur,still,ends=kids
assert [row_text(m,r) for r in kids]==['Theme: Minimal','Light Mode: Off','Accent: Ivory','Rounded Corners','Home Screen','Status Bar','Now Playing','Blur','Popup Blur','Reduce Motion','Show Both Ends']
for r,sub in zip(kids[4:7],(DISPLAY_HOME,DISPLAY_STATUS,DISPLAY_PLAYING)):
    assert m.handler(m.nodes[r]['children'][0],O['EVT_CLICK'])==(payload_syms['display_open'],sub)
assert m.icons_set==['system_display']*4+['switch_off','playset_covermode','list_into','system_display','list_into','playset_covermode','list_into']+['system_display','switch_off']*4
assert not m.nodes[popup_blur]['visible'] and switch_image(m,blur)==switch_image(m,cf_blur)=='switch_off'
rows=[accent,layout,battery,theme]
assert all(m.nodes[r]['type']=='list_item' and m.nodes[r]['style']=='s_listitem_black' for r in rows)
buttons=[m.nodes[r]['children'][0] for r in rows]; labels=[m.nodes[b]['children'][1] for b in buttons]
for b,l in zip(buttons,labels):
    icon=m.nodes[b]['children'][0]  # stock's 0x4c6c94 icon geometry, which the row layouter maps
    assert m.nodes[icon]['type']=='image' and [m.get(icon+O[k]) for k in ('W_X','W_Y','W_W','W_H')]==[10,0,52,70]
    assert m.nodes[b]['style']=='s_btn_listitem' and [m.get(b+O[k]) for k in ('W_X','W_Y','W_W','W_H')]==[20,0,335,70]
    assert m.nodes[l]['type']=='hscroll_label' and m.nodes[l]['style']=='s_scrlabel_white24l' and m.get(l+O['W_X'])==72
def texts(): return [m.nodes[l]['text'] for l in labels]
# Smart Awake (IPOD KEEPLIT, #57): a switch, off unless chosen, that only saves.
keep_label=m.nodes[m.nodes[keep_lit]['children'][0]]['children'][1]; assert m.nodes[keep_label]['text']=='Smart Awake'
f,ctx=m.handler(m.nodes[keep_lit]['children'][0],O['EVT_CLICK']); m.calls=[]
assert m.call(address=f,args=(ctx,m.event,0,0),gap=0)==0 and not did(m,'image_manager_unload_all')
assert [(c[1],m.text(c[2]),m.text(c[3])) for c in m.calls if c[0]=='write_int_config']==[(1,'IPOD','KEEPLIT')]
m.call(address=f,args=(ctx,m.event,0,0),gap=0)
# Time in Title (IPOD TIMETITLE): Only on Home until chosen, then Off, then On.
title_label=m.nodes[m.nodes[time_title]['children'][0]]['children'][1]; assert m.nodes[title_label]['text']=='Time in Title: Only on Home'
f,ctx=m.handler(m.nodes[time_title]['children'][0],O['EVT_CLICK']); m.calls=[]
assert m.call(address=f,args=(ctx,m.event,0,0),gap=0)==0 and not did(m,'image_manager_unload_all')
assert [(c[1],m.text(c[2]),m.text(c[3])) for c in m.calls if c[0]=='write_int_config']==[(0,'IPOD','TIMETITLE')]
m.call(address=f,args=(ctx,m.event,0,0),gap=0)
# Single Press Scrub (IPOD SCRUBSINGLE): a switch, off unless chosen, that only saves.
one_label=m.nodes[m.nodes[scrub_one]['children'][0]]['children'][1]; assert m.nodes[one_label]['text']=='Single Press Scrub'
f,ctx=m.handler(m.nodes[scrub_one]['children'][0],O['EVT_CLICK']); m.calls=[]
assert m.call(address=f,args=(ctx,m.event,0,0),gap=0)==0 and not did(m,'image_manager_unload_all')
assert [(c[1],m.text(c[2]),m.text(c[3])) for c in m.calls if c[0]=='write_int_config']==[(1,'IPOD','SCRUBSINGLE')]
m.call(address=f,args=(ctx,m.event,0,0),gap=0)
# Now Playing (IPOD NPCENTRED): the selection changes only the next Now Playing's asset.
centred_label=m.nodes[m.nodes[centred]['children'][0]]['children'][1]; assert m.nodes[centred_label]['text']=='Layout: Left'
f,ctx=m.handler(m.nodes[centred]['children'][0],O['EVT_CLICK']); m.calls=[]
assert m.call(address=f,args=(ctx,m.event,0,0),gap=0)==0 and not did(m,'image_manager_unload_all')
assert [(c[1],m.text(c[2]),m.text(c[3])) for c in m.calls if c[0]=='write_int_config']==[(1,'IPOD','NPCENTRED')]
load=HOOKS['ui_loader_load_widget_with_parent'][0]; m.handlers[int(manifest['patch_symbols']['stock_ui_load_trampoline'],16)]='stock_ui_load'
def loaded(name):
    m.calls=[]; m.call(address=load,args=(m.string(name),0,0,0),gap=0)
    return [m.text(c[1]) for c in m.calls if c[0]=='stock_ui_load']
assert loaded('playing_page')==['playing_page_stock'] and loaded('home_page')==['home_page']
assert m.nodes[centred_label]['text']=='Layout: Centred'
assert all(m.nodes[r]['visible'] for r in (fade_buttons,colour_bg))
m.call(address=f,args=(ctx,m.event,0,0),gap=0)
assert m.nodes[centred_label]['text']=='Layout: Left' and loaded('playing_page')==['playing_page']; passed()
# Geometry sets: the first system_bar load rewrites only the stock immediates whose set value differs.
settings_m=m  # the Appearance cases go on with it below
PAGE=4096  # the Q2's kernel page: mprotect's rounding unit
def booted(values=(),fail=lambda page:False,geom=0):
    m=Machine(); m.u.mem_protect(*DEMO_TEXT,5); m.record_syscalls(fail)
    m.handlers[int(manifest['patch_symbols']['stock_ui_load_trampoline'],16)]='stock_ui_load'
    for name,v in values: set_value(m,name,v)
    if geom: set_geom(m,geom)
    before={a:m.get(a) for a in SITES}
    m.call(address=load,args=(m.string('system_bar'),0,0,0),gap=0)
    return m,before
m,before=booted()
assert m.syscalls==[] and {a:m.get(a) for a in SITES}==before; passed()
m,before=booted((('pitch',28),))
pages=sorted({a&~(PAGE-1) for a,v in SITES.items() if v=='pitch'}); assert len(pages)>1
# All or nothing: every page goes RWX first, lowest first, and only then is any word written.
assert m.syscalls==[(4125,p,PAGE,7) for p in pages]+[s for p in pages for s in ((4147,p,PAGE,3),(4125,p,PAGE,5))]
assert {a:m.get(a) for a in SITES}=={a:(w&0xffff0000|28 if SITES[a]=='pitch' else w) for a,w in before.items()}
assert [p for b,e,p in m.u.mem_regions() for q in pages if b<=q<=e]==[5]*len(pages)
m.call(address=load,args=(m.string('system_bar'),0,0,0),gap=0); assert len(m.syscalls)==3*len(pages); passed()  # once a boot
# An mprotect that fails on the second page puts the first back to R-X and writes no word.
gm,gbefore=booted((('pitch',28),),fail=lambda page:page==pages[1])
assert gm.syscalls==[(4125,pages[0],PAGE,7),(4125,pages[1],PAGE,7),(4125,pages[0],PAGE,5)]
assert {a:gm.get(a) for a in SITES}==gbefore
assert [p for b,e,p in gm.u.mem_regions() for q in pages if b<=q<=e]==[5]*len(pages); passed()
# A set theme_boot did not write is not applied: with every mprotect failing (or after a Theme switch,
# which writes theme_t.geom), the windows still load as SET0's, which theme_boot left in the code.
def boot_vals(g): return struct.unpack(f'<{len(VALUE_NAMES)}H',m.u.mem_read(payload_syms['boot_values']+2*len(VALUE_NAMES)*g,2*len(VALUE_NAMES)))
assert any(boot_vals(GEOM_CLASSIC_LIGHT)[i]!=boot_vals(0)[i] for i in range(len(VALUE_NAMES)))  # the real row differs from the code
gm,gbefore=booted(fail=lambda page:True,geom=GEOM_CLASSIC_LIGHT)
assert [s[3] for s in gm.syscalls]==[7] and {a:gm.get(a) for a in SITES}==gbefore
def gloaded(name,sets):
    gm.word(payload_syms['ui_redirects'],gm.string(name)); gm.byte(payload_syms['ui_redirects']+4,sets)
    gm.calls=[]; gm.call(address=load,args=(gm.string(name),0,0,0),gap=0)
    return [gm.text(c[1]) for c in gm.calls if c[0]=='stock_ui_load']
assert gloaded('home_page',2)==['home_page'] and gloaded('home_page',1)==['ipod_home_page']; passed()
# A set's own window: <set>_<name>, in its folder; other names load as asked.
m=Machine(); m.record_syscalls(); m.handlers[int(manifest['patch_symbols']['stock_ui_load_trampoline'],16)]='stock_ui_load'
def redirect(name): m.word(payload_syms['ui_redirects'],m.string(name)); m.u.mem_write(payload_syms['ui_redirects']+4,b'\1')
redirect('system_bar'); assert loaded('system_bar')==['ipod_system_bar'] and loaded('home_page')==['home_page']
redirect('dialog/volume_dialog'); assert loaded('dialog/volume_dialog')==['dialog/ipod_volume_dialog']; passed()
# Classic's first system_bar writes its set (every pitch word 32) and loads the set's own bar.
nm=Machine(); assert classic_light_boot(nm)==['classic-light_system_bar']
assert {nm.get(a)&0xffff for a,v in SITES.items() if v=='pitch'}=={32}; passed()
# classic_light_boot's options reach the machine: rowart sets the config, fail sees each RWX page it is asked.
nm=Machine(); tried=[]; assert classic_light_boot(nm,rowart='0',fail=lambda page:tried.append(page)) and nm.config['ROWART']=='0' and tried; passed()
# A set this boot can't write reads as Minimal, THEME kept: a theme's Appearance only runs on its own set.
nm=Machine(); minimal_t=nm.call(address=payload_syms['theme'],args=(0,0,0,0),gap=0)
classic_light_boot(nm,fail=lambda page:True)
assert nm.call(address=payload_syms['theme'],args=(0,0,0,0),gap=0)==minimal_t and nm.config['THEME']=='1'; passed()
# client_h() follows the written set: 290 when Classic's boot fails, 294 once its set is written.
for fail,want in ((lambda page:True,290),(lambda page:False,294)):
    cm,_=booted(fail=fail,geom=GEOM_CLASSIC_LIGHT)
    assert cm.call(address=payload_syms['client_h'],args=(0,0,0,0),gap=0)==want
passed()
# The path a set's window loads by lives in ringnav_ui_load's own frame (stack), so a window stock loads
# while loading another cannot overwrite it: Classic's Songs loads as its set's copy.
nm=Machine(); classic_light_boot(nm); nm.calls=[]
nm.call(address=HOOKS['ui_loader_load_widget_with_parent'][0],args=(nm.string('localmusic/allmusic_page'),0,0,0),gap=0)
assert [(nm.text(c[1]),0x70000000<=c[1]<0x70010000) for c in nm.calls if c[0]=='stock_ui_load']==[('localmusic/classic-light_allmusic_page',True)]; passed()
# Pin: a payload page's black flips to Classic's paper, with no dark island there.
pm=classic_light_on(Machine()); pw,_=pm.page_list(3,name='allmusic_page'); begin(pm,pw)
assert style_color(pm,0xff000000,'bg_color')[1]==0xffffffff; passed()
# Classic's bar (BAR_GLOSS): the scheme's bar stops, one row per pixel over the 25 rows above the
# line, the light half's second line #848584 over the last of them (dark has none), then the #5a595a
# line in the last row. These are final colours, the light half's here (classic_light()
# stores LIGHT=1): Light Mode's flip touches none.
# The LCD fill is restored, and the paint, the title's included (Home, then a stock page's navbar
# title, then that page again), stays under the 100,000-instruction cap.
nb=classic_light_on(Machine()); nbar=classic_light_bar(nb,nb.node('hscroll_label','label_title'))
def gpaint(win):
    nb.top=win; nb.word(win+O['W_PARENT'],nb.wm); nb.bands=[]; gcost=[0]
    ghook=nb.u.hook_add(UC_HOOK_CODE,lambda *a: gcost.__setitem__(0,gcost[0]+1),begin=BASE,end=SCRATCH-1)
    nb.call(address=HOOKS['widget_on_paint_background'][0],args=(nbar,nb.canvas,0,0),gap=0); nb.u.hook_del(ghook)
    return gcost[0]
gnav=nb.node('window','allmusic_page',[nb.node('view','view_navbar',[nb.node('hscroll_label',text='Songs')],visible=0)])
gcost=[gpaint(nb.node('window','home_page')),gpaint(gnav),gpaint(gnav)]
grows=[b[:5] for b in nb.bands]
assert [r[:4] for r in grows]==[(0,j,375,1) for j in range(25)]+[(0,24,375,1),(0,25,375,1)],grows[:2]
assert (grows[0][4],grows[24][4],grows[25][4],grows[26][4])==(color_t(0xffffff),color_t(0x9c9e9c),color_t(0x848584),color_t(0x5a595a))
assert all(a>=b for j in range(24) for a,b in zip(channels(grows[j][4]),channels(grows[j+1][4])))  # every stop darkens
assert nb.lcd_colors()==LCD_COLORS and max(gcost)<100000,gcost
# The dark half (LIGHT=0): flat #1c1c1c, one fill (paint_stops), over a #333333 hairline.
nd=Machine(); nd.config['LIGHT']='0'; classic_light_on(nd); ndbar=classic_light_bar(nd)
nd.call(address=HOOKS['widget_on_paint_background'][0],args=(ndbar,nd.canvas,0,0),gap=0)
gdrows=[b[:5] for b in nd.bands]
assert gdrows==[(0,0,375,25,color_t(0x1c1c1c)),(0,25,375,1,color_t(0x333333))],[(r[:4],hex(r[4])) for r in gdrows]; passed()
# The title (label_title, Classic's bar only) names the top window: Home "Q2 Pod", Now Playing,
# Coverflow, the EQ page (its 48 px row is the tabs' own label), a stock page's hidden navbar title, a payload page's 48 px caption row. A dialog keeps
# the window's title, and an unchanged title is not written again.
btm=Machine(); btm.config['TIMETITLE']='1'; classic_light_on(btm); bttl=btm.node('hscroll_label','label_title'); btbar=classic_light_bar(btm,bttl)
def bt_titled(win):
    btm.top=win; btm.word(win+O['W_PARENT'],btm.wm)
    btm.call(address=HOOKS['widget_on_paint_background'][0],args=(btbar,btm.canvas,0,0),gap=0)
    return btm.nodes[bttl].get('text')
btnav=btm.node('view','view_navbar',[btm.node('image','img_return'),btm.node('hscroll_label',text='Songs')],visible=0)
btcap=btm.node('hscroll_label',text='Shuffle'); btm.word(btcap+O['W_H'],48); btwins={}
for bt_name,bt_kids,bt_want in (('home_page',[],'Q2 Pod'),('playing_page',[],'Now Playing'),('coverflow_page',[],'Cover Flow'),
                                ('equalizer_page',[],'EQ'),
                                ('allmusic_page',[btnav],'Songs'),('shuffle_page',[btcap],'Shuffle')):
    btwins[bt_name]=btm.node('window',bt_name,bt_kids); assert bt_titled(btwins[bt_name])==bt_want,bt_name
assert bt_titled(btm.node('dialog','sortselect_dialog'))=='Shuffle'
btm.calls=[]; assert bt_titled(btwins['shuffle_page'])=='Shuffle'  # the same title again: not written
# The play state sits by the battery (img_state) on every page, Home's own list too, its title kept. Stopped, it hides.
psm=Machine(); psm.config['TIMETITLE']='1'; classic_light_on(psm); psm.handlers.pop(syms['mclGetPlayStatus'],None)
psttl=psm.node('hscroll_label','label_title'); psst=psm.node('image','img_state',visible=0)
psm.word(psst+O['W_W'],18); psbar=classic_light_bar(psm,psm.node('view','view_right',[psst]),psttl)
pshome,pssongs=psm.node('window','home_page'),psm.node('window','allmusic_page',[psm.node('view','view_navbar',[psm.node('image','img_return'),psm.node('hscroll_label',text='Songs')],visible=0)])
def ps_bar(win,status):  # (title, title shown, by the battery) after two bar paints, the image's name when shown
    psm.word(0xa55cc4,status); psm.top=win; psm.word(win+O['W_PARENT'],psm.wm)
    for _ in range(2): psm.call(address=HOOKS['widget_on_paint_background'][0],args=(psbar,psm.canvas,0,0),gap=0)
    shown=lambda w: psm.nodes[w].get('visible',1) and psm.nodes[w].get('image')
    return psm.nodes[psttl].get('text'),psm.nodes[psttl].get('visible',1),shown(psst)
assert ps_bar(pshome,0)==('Q2 Pod',1,0)
assert ps_bar(pshome,2)==('Q2 Pod',1,'classic_light_play_l') and ps_bar(pshome,3)==('Q2 Pod',1,'classic_light_pause_l')
assert ps_bar(pssongs,2)==('Songs',1,'classic_light_play_l') and ps_bar(pssongs,0)==('Songs',1,0)
assert ps_bar(pshome,0)==('Q2 Pod',1,0); passed()
assert not [c for c in btm.calls if c[0]=='widget_set_text_utf8' and c[1]==bttl]
# The source is found once per top window: painting it again looks nothing up, and a navbar title
# rewritten under the same window is followed.
def bt_looked(): return [btm.text(c[2]) for c in btm.calls if c[0]=='widget_lookup']  # the last paint's (call clears calls)
assert bt_titled(btwins['allmusic_page'])=='Songs' and 'view_navbar' in bt_looked()
assert bt_titled(btwins['allmusic_page'])=='Songs' and 'view_navbar' not in bt_looked()
btm.nodes[btm.nodes[btnav]['children'][1]]['text']='Albums'; assert bt_titled(btwins['allmusic_page'])=='Albums'
# A caption rebuilt under a live window (page_list) drops the cached one; the next paint finds the new.
f,ctx=next((f,ctx) for t,f,ctx in btm.nodes[btcap]['handlers'] if t==O['EVT_DESTROY']); assert bt_titled(btwins['shuffle_page'])=='Shuffle'
btm.call(address=f,args=(ctx,btm.event,0,0),gap=0)
btcap2=btm.node('hscroll_label',text='Genres'); btm.word(btcap2+O['W_H'],48); btm.nodes[btwins['shuffle_page']]['children']=[btcap2]
assert bt_titled(btwins['shuffle_page'])=='Genres'
# A title outside the Classic face falls back and never blanks: bold.ttf at 0.83 of the bar's size, then stock's at it.
# The next Latin title takes the Classic face back; a long Cyrillic title still fits the sync's buffers.
for bt_text,bt_face in (('Навстречу Ветру','bold'),('日本語','default'),('Songs','classic-light'),('Н'*60,'bold')):
    btm.nodes[btm.nodes[btnav]['children'][1]]['text']=bt_text; assert bt_titled(btwins['allmusic_page'])==bt_text
    assert [btm.nodes[bttl][f'style:{s}:font_name'] for s in ('normal','focused','disable')]==[bt_face]*3,bt_text
    assert [btm.nodes[bttl][f'style:{s}:font_size'] for s in ('normal','focused','disable')]==[21 if bt_face=='classic-light' else 17]*3,bt_text
    btm.call(address=payload_syms['bar_title_fits'],args=(btm.nodes[btnav]['children'][1],0,0,0),gap=0)
    assert btm.font==(bt_face,21 if bt_face=='classic-light' else 17),(bt_text,btm.font)  # measured as it is drawn
passed()
# Actual Now Playing init/np_sync, across themes and text changes; preserve each theme's intent.
for theme_id in ('0','1','2'):
    q=built_with(LoadQueue,dict(THEME=theme_id),queue=3,pos=1)
    ph=HOOKS['playing_page_init'][0]; q.handlers[ph+12]='stock_playing'
    title=q.node('hscroll_label','scrlabel_title',text='Your Song')
    slider=q.node('slider','slider_play',max=225,value=1)
    elapsed=q.node('label','label_playtime'); remain=q.node('label','label_ipod_remain')
    q.win=q.top=q.node('window','playing_page',[title,slider,elapsed,remain]); parents(q,q.win)
    q.word(q.win+O['W_PARENT'],q.wm); place(q,q.win,0,26,375,294)
    q.word(syms['system_bar'],q.node('window','system_bar'))
    assert q.call(address=ph,args=(q.win,7,0,0),gap=0)==0
    wanted=theme_id!='0'  # ROLE_NP: Classic and Modern ask for a bold face, Minimal for stock's
    for text in ('小城故事','ハナノイロ -Acoustic-','日本語 English','Your Song'):
        q.nodes[title]['text']=text
        q.call(address=payload_syms['np_sync'],args=(q.win,0,0,0),gap=0)
        expected=wanted and text!='Your Song'
        assert bool(q.nodes[title].get('_q2_bold_fallback',0))==expected,(theme_id,text,q.nodes[title])
        q.calls=[]
        q.call(address=payload_syms['font_weight_paint'],args=(title,q.canvas,0,0),gap=0)
        assert len([c for c in q.calls if c[0]=='widget_vtable_on_paint_self'])==int(expected)
    passed()

# Classic battery (BATT_CLASSIC_LIGHT): body 26x13 on rows 5 to 17, its soft edge's column at x 0 of the slot (screen 286): a
# #717070 outline with half-covered corners, #5b6c52 along the bottom, a hollow nub, the dark rows inside, the level's stops
# over its 11 inner rows, the last column shaded. Light only: the soft edge and the emboss. Charging fills
# it and draws classic_light_bolt; low is a 3 px #d9402e sliver; full on power draws classic_light_plug; Percent and Icon + Percent draw the
# digits in Classic's bar size. Everything stays under the instruction cap.
LINE,PAPER,EDGE=color_t(0x717070),color_t(0xffffff),color_t(0x5b6c52); y=5; BX=2; BW=24
SOFT=[(0,y,1,13,a_(0,51)),(1,y-1,26,1,a_(0,28))]
EMPTY=(0x56585d,0x5a5b62,0x606269,0x686a70,0x73757b,0x85878d,0x898b92,0x8f9198,0x9a9ca1,0x9fa2a5,0x797b7c)  # the 13 stops mixed over 11 rows
def body_bands(line):
    return [(BX,y,BW,1,line),(1,y+1,1,11,line),(26,y+1,1,11,line),(27,9,1,1,line),(27,13,1,1,line),(28,10,1,3,line),
            (1,y,1,1,line&0xffffff|191<<24),(26,y,1,1,line&0xffffff|191<<24),(28,9,1,1,line&0xffffff|191<<24),(28,13,1,1,line&0xffffff|191<<24),
            (1,y+12,1,1,line&0xffffff|128<<24),(26,y+12,1,1,line&0xffffff|128<<24),
            (BX,y+12,BW,1,EDGE),*((BX,y+1+j,BW,1,color_t(c)) for j,c in enumerate(EMPTY))]
EMBOSS=[(1,19,25,1,a_(0xffffff,179)),(27,14,2,2,a_(0xffffff,153))]
ROWS=(0x90b27d,0xc9eeb1,0xd5f5bd,0xb8e896,0xa7e27d,0x92ce68,0x61a43a,0x4e972c,0x539c32,0x57a336,0x539933)
outline=SOFT+body_bands(LINE); LEVEL=len(outline)
bm,bw_,bands=classic_light_battery_bar(0)
assert bm.get(bw_['view_battery']+O['W_W'])==29 and bm.get(bw_['view_battery']+O['W_H'])==22  # the row's height, not the bar's 26
assert bm.get(bw_['img_bt']+O['W_Y'])==1 and bm.get(bw_['img_wifi']+O['W_Y'])&0xffffffff==0xffffffff  # a row down, a row up
assert bands[:LEVEL]==outline
SHADE=[(25,y+1,1,11,a_(0,64))]
assert bands[LEVEL:]==[(BX,y+1+j,12,1,color_t(c)) for j,c in enumerate(ROWS)]+SHADE+EMBOSS,bands[LEVEL:]  # 50%: the last column's shade over the dark rows
# The dark half (LIGHT=0): the stated dark.line #717070, the light half's, no soft edge or emboss; the level's hues and the dark rows as they are.
bm,bw_,dark=classic_light_battery_bar(0,light='0')
assert dark==body_bands(LINE)+bands[LEVEL:-2]; passed()
bm,bw_,bands=classic_light_battery_bar(0,'bar_battery','100%')  # full: the level's last column shaded
assert bands[LEVEL:]==[(BX,y+1+j,BW,1,color_t(c)) for j,c in enumerate(ROWS)]+SHADE+EMBOSS,bands[LEVEL:]; passed()
bm,bw_,bands=classic_light_battery_bar(0,'bar_charge','63%')  # full, then the bolt: the generated image on the inside, at its real size
assert [b[:4] for b in bands[LEVEL:LEVEL+11]]==[(BX,y+1+j,BW,1) for j in range(11)] and 'classic_light_bolt' in [bm.text(c[2]) for c in bm.calls if c[0]=='widget_load_image']
assert bm.image_draws==[((0,0,BW,11),(BX,y+1,BW,11))],bm.image_draws
# Full on power, a Q2 on the charger: the plain icon's status from stock, the cable from stock's flag, both memory; the
# level full and the plug drawn. Either one alone: no glyph. Charging wins over Full. Percent Inside keeps its digits, no glyph.
bm,bw_,bands=classic_light_battery_bar(0,'bar_battery','100%',state=2,cable=1)
assert bands[LEVEL:LEVEL+11]==[(BX,y+1+j,BW,1,color_t(c)) for j,c in enumerate(ROWS)] and 'classic_light_plug' in [bm.text(c[2]) for c in bm.calls if c[0]=='widget_load_image']
assert bm.image_draws==[((0,0,BW,11),(BX,y+1,BW,11))],bm.image_draws
for state,cable in ((2,0),(1,1),(0,1)):
    bm,bw_,bands=classic_light_battery_bar(0,'bar_battery','100%',state=state,cable=cable); assert not bm.image_draws,(state,cable)
bm,bw_,bands=classic_light_battery_bar(0,'bar_charge','100%',state=2,cable=1); assert 'classic_light_plug' not in [bm.text(c[2]) for c in bm.calls if c[0]=='widget_load_image']
bm,bw_,bands=classic_light_battery_bar(3,'bar_battery','100%',state=2,cable=1); assert not bm.image_draws and [l['text'] for l in bm.letters]==['100']; passed()
bm,bw_,bands=classic_light_battery_bar(3,'bar_charge','63%')  # Percent Inside: digits, no bolt
assert not bm.image_draws; passed()
bm,bw_,bands=classic_light_battery_bar(0,'bar_lowcharge','5%')
assert bands[LEVEL:]==[(BX,y+1,3,11,color_t(0xd9402e))]+SHADE+EMBOSS; passed()
bm,bw_,bands=classic_light_battery_bar(1)  # Percent: the digits and sign alone, no body
assert [l['text'] for l in bm.letters]==['50%'] and bands[:LEVEL]!=outline; passed()
for mode in (2,3):  # Percent Inside (digits in the body), and the stored value that reads as it
    bm,bw_,bands=classic_light_battery_bar(mode); letters=[(l['text'],l['rect']) for l in bm.letters]
    assert letters==[('50',(BX,y+1,BW,11))]*2 and bands[:LEVEL]==outline and bm.get(bw_['view_battery']+O['W_W'])==29,(mode,letters); passed()
# Percent Inside's digits read in both halves: dark on the level, whatever its colour (the gloss, full while
# charging, the sliver when low), and past its end white, on the dark rows, in both halves.
# Each part is clipped to its side of the level's end, and the canvas's clip comes back.
for lt,past in (('1',0xffffff),('0',0xffffff)):
    for batt_img,batt_text,f in (('bar_battery','50%',12),('bar_battery','100%',24),('bar_charge','63%',24),('bar_lowcharge','5%',3),('bar_battery','0%',0)):
        bm,bw_,bands=classic_light_battery_bar(3,batt_img,batt_text,lt); digits=batt_text[:-1]
        want=[(digits,(BX,y+1,BW,11),color_t(0),(BX,y+1,f,11))][:f>0]+[(digits,(BX,y+1,BW,11),color_t(past),(BX+f,y+1,BW-f,11))][:f<BW]
        assert [(l['text'],l['rect'],l['color'],l['clip']) for l in bm.letters]==want,(lt,batt_img,batt_text,bm.letters)
        assert bm.clip not in [w[3] for w in want]
passed()
# Classic's bar shows no EQ (its label is off-screen: tools/ipod.py), so the payload leaves the label as stock set it
# and it takes none of the group's room. Percent Inside, the width of the icon, keeps its digits beside Wi-Fi, a wide
# codec badge or not.
for status,eq in ((0,0),(2,0),(0,1),(2,1)):
    bm,bw_,bands=classic_light_battery_bar(3,status=status,eq=eq,wifi=1)
    assert (bm.nodes[bw_['img_state']]['visible'],bm.nodes[bw_['label_eq']]['visible'])==(int(status==2),eq),(status,eq)
    assert bm.get(bw_['view_battery']+O['W_W'])==29 and [l['text'] for l in bm.letters]==['50']*2,(status,eq)
passed()
# Classic's play state is its own art (tools/art.py), by state and half, in place of stock's glyph; the image hook leaves
# any classic_light_ image as drawn. Classic keeps stock's.
for lt,mark in (('1','l'),('0','d')):
    for status,name in ((2,'play'),(3,'pause')):
        bm,bw_,bands=classic_light_battery_bar(0,status=status,light=lt); assert bm.nodes[bw_['img_state']].get('image')==f'classic_light_{name}_{mark}',(status,lt)
same=bytes([0x48,0x14,0xff,0x80,0x80,0x80,0x80,0xff])+b'\xee'*4  # image()'s pixels
assert image({},'classic_light_play_l',prep=classic_light)==[same,same] and image({'LIGHT':'0'},'classic_light_bolt',prep=classic_light)==[same,same]
assert image({'THEME':'1','LIGHT':'1'},'bar_play')!=[same,same]; passed()
# Sort's bars and the volume's speakers are marks, not final art: drawn white, they flip to the ink on the light half's paper (black) and stay white
# on the dark half's. The theme's other art stays final.
bars=[bytes([0xff,0xff,0xff,0xff]),bytes([0,0,0,0])]; barw=lambda v: bytes([v,v,v,0xff])+bytes([0,0,0,0])+b'\xee'*4
ink0=image({'LIGHT':'1'},'bar_aac',prep=classic_light)[0][0]
assert image({'LIGHT':'1'},'classic_light_sort_bars',prep=classic_light,px=bars)==[barw(ink0)]*2 and ink0<0x40,image({'LIGHT':'1'},'classic_light_sort_bars',prep=classic_light,px=bars)
assert image({'LIGHT':'0'},'classic_light_sort_bars',prep=classic_light,px=bars)==[barw(0xff)]*2
for v in ('lo','hi'):
    assert image({'LIGHT':'1'},'classic_light_vol_'+v,prep=classic_light,px=bars)==[barw(ink0)]*2 and image({'LIGHT':'0'},'classic_light_vol_'+v,prep=classic_light,px=bars)==[barw(0xff)]*2
assert image({'LIGHT':'1'},'classic_light_chevron',prep=classic_light,px=bars)==[barw(0xff)]*2; passed()
# The codec badge (bar_aac, ...) is the scheme's ink, its alpha kept: Classic's monochrome marks.
ink=bytes([0,0,0,0x80,0,0,0,0xff])+b'\xee'*4
assert image({},'bar_aac',prep=classic_light)==[ink,ink] and image({'THEME':'1'},'bar_aac')!=[ink,ink]
white=bytes([0xff,0xff,0xff,0x80,0xff,0xff,0xff,0xff])+b'\xee'*4  # the dark half's ink
assert image({'LIGHT':'0'},'bar_aac',prep=classic_light)==[white,white]; passed()
# Classic: its own white chevron (classic_light_chevron, tools/art.py) on the selected row only, in drill lists at x 317 and
# on Home at x 168, by declaration. Stock's own list_into images (Library, Folder, categories) are emptied, and
# paint_into draws the chevron over the selected row's alone, with nothing cleared under it (the gloss stays).
cm=classic_light_on(Machine()); cw,_=cm.page_list(10,height=96,extent=480,name='playlist_page'); window(cm,'playlist_page',cw)
cm.paint(cw)
assert cm.icons==[(317+25,24,(0,0,240,96))] and 'classic_light_chevron' in [cm.text(c[2]) for c in cm.calls if c[0]=='widget_load_image'],cm.icons  # its box at 317, the stub image 50 wide
cm.call(); cm.paint(cw); assert cm.icons==[(317+25,72-cm.get(cw+O['SCROLL_Y']),(0,0,240,96))],cm.icons  # the row as scrolled
cm.touch(); cm.paint(cw); assert not cm.icons; passed()  # no selection, no chevron
assert image({},'list_into',prep=classic_light)==[bytes(8)+b'\xee'*4]*2; passed()
# paint_into: stock's own list_into image on a row of the selected accent (Folder's, the Library's,
# the categories'). Classic's is emptied, so the white `>` goes at the image's centre in both halves,
# over nothing cleared (no fill_box: the band shows); an unselected row's gets none. Minimal's Light
# Mode clears the glyph's middle half in the accent first; its dark half keeps stock's own.
into_restore=['canvas_set_fill_color']  # the LCD fill put back, and no other fill
for into_half in ('1','0'):  # Classic, both halves: the chevron alone, its box at screen x 317, centred on the row
    into_m,into_icons,into_fills=into_paint('1',into_half)
    assert into_icons==[(317+25,24)] and [c[0] for c in into_fills]==into_restore and not into_m.rounded and not into_m.bands,(into_half,into_icons,into_fills)
    assert 'classic_light_chevron' in [into_m.text(c[2]) for c in into_m.calls if c[0]=='widget_load_image']
into_m,into_icons,into_fills=into_paint('1','1',row=1); assert not into_icons and not into_fills,(into_icons,into_fills)  # the row under no band
into_m,into_icons,into_fills=into_paint('0','1')  # Minimal Light: the middle half cleared in the accent, then the white `>`
assert into_icons==[(25,24)] and [c[0] for c in into_fills]==['canvas_fill_rounded_rect']+into_restore
assert [(r['kind'],r['rect'],r['color']) for r in into_m.rounded]==[('fill',(13,12,25,25),color_t(ACCENTS[1][0]))],into_m.rounded
into_m,into_icons,into_fills=into_paint('0','0'); assert not into_icons and not into_fills; passed()  # Minimal dark: stock's own
# Classic keeps values in the trailing column and its visibility switches on Show in Library.
def classic_light_display(config={},sub=1):
    CONFIG.clear(); CONFIG.update(config); dm=classic_light_new(QueueMachine); dm.restack=True; dm.rockbox_mode=0o100755
    dm.handlers[tramp['display']]='stock_display'
    return dm,display_page(dm,sub)
dm,dv=classic_light_display()
def title_value(r):  # (title, value) of a value row, or None
    b=dm.nodes[r]['children'][0]; kids=[dm.nodes[k] for k in dm.nodes[b]['children']]
    v=[k['text'] for k in kids if k['name']=='_setting_value']
    return (kids[1]['text'],v[0]) if v else None
assert [title_value(r) for r in dm.nodes[dv]['children']]==[('Theme','Classic'),('Light Mode','On'),('Accent','Classic Blue'),
    ('Rounded Corners','Off'),None,None,None,('Blur','Off'),('Popup Blur','Off'),('Reduce Motion','Off'),('Show Both Ends','Off'),('Row Art','On')]
for sub,values in [
    (DISPLAY_HOME,[('Layout','Split'),('Shortcut','Playlists'),('Pinned App','None'),('Show Folder','On'),('Show Streaming','On'),('Library on Home','On'),('Row Preview','On'),('Full Cover','Off')]),
    (DISPLAY_STATUS,[('Style','Theme'),('Battery','Icon'),('Time in Title','Only on Home'),('Show Wordmark','Off'),('Show Sample Rate','Off')]),
    (DISPLAY_PLAYING,[('Layout','Left'),('Show Status Bar','On'),('Fade Buttons','On'),('Coloured Background','On'),('playset_covermode','Off'),('Animate Now Playing','On')])]:
    dm,dv=classic_light_display(sub=sub)
    assert [title_value(r) for r in dm.nodes[dv]['children']]==values
    assert not {'switch_on','switch_off'} & set(dm.icons_set)
dm,dv=classic_light_display(sub=5)
assert len(dm.nodes[dv]['children'])==15 and all(switch_image(dm,r) for r in dm.nodes[dv]['children']); passed()
# Controls' switches read On/Off as values under Classic.
dm,dv=classic_light_display(sub=3)
assert ('Single Press Scrub','Off') in [title_value(r) for r in dm.nodes[dv]['children']]; passed()
# Library & Folders keeps Playlist View and Artist View together as full-text choices.
for stored,word in (('0','List'),('1','Cover Flow')):
    dm,_,dtexts,*_=settings_page('audioset','scroll_view_playset',{'PLAYLISTCF':stored},stock_rows=13,sub=PLAY_LIBRARY,cls=lambda:classic_light_new(QueueMachine))
    assert dtexts()[1:3]==['Artist View: Cover Flow','Playlist View: '+word],stored
    assert not {'switch_on','switch_off'} & {dm.text(c[2]) for c in dm.calls if c[0]=='image_base_set_image'}; passed()
# Radio rows: select draws the ink tick (13x8, an original drawing) centred in its image;
# unselect draws nothing; stock's ring images are empty under Classic.
rm=classic_light_on(Machine()); rimg=rm.node('image','img_sel',image='select'); rm.word(rimg+O['W_W'],50); rm.word(rimg+O['W_H'],28)
rm.paint(rimg)
ntick=[(19+x,10+dy,w,1,color_t(0)) for dy,x,w in ((0,11,2),(1,10,2),(2,9,2),(3,8,2),(4,0,2),(4,7,2),(5,1,2),(5,6,2),(6,2,2),(6,5,2),(7,3,3))]
assert [b[:5] for b in rm.bands]==ntick
rm.nodes[rimg]['image']='unselect'; rm.paint(rimg); assert not rm.bands
assert image({},'select',prep=classic_light)==image({},'unselect',prep=classic_light)==[bytes(8)+b'\xee'*4]*2; passed()
m=settings_m
# Classic Home: the stops band across the split list (no Minimal dot) and the white `>` on that row
# alone (the 32 px rows are test/build.py's per-set Home check).
hm=classic_light_on(Machine()); hv,himgs=home_list(hm); click_target(hm,himgs[2]); hm.clip=(0,0,375,320); hm.paint(hv)
assert not hm.rounded and hm.bands and all(b[0]==0 and b[2]==HOME_LIST_W for b in hm.bands[:hm.sel()[3]])
assert len(hm.icons)==1 and hm.icons[0][0]==168+25 and 'classic_light_chevron' in [hm.text(c[2]) for c in hm.calls if c[0]=='widget_load_image']; passed()
# Library & Folders. Artist View and Playlist View both default to Cover Flow.
lib,_,lib_text,_,lib_click=settings_page('audioset','scroll_view_playset',stock_rows=13,sub=PLAY_LIBRARY)
for v,mode in ((2,'List'),(0,'Grid'),(1,'Cover Flow')):
    assert lib_click(1)==[(v,'Q2POD','ARTISTCF')] and lib_text()[1]=='Artist View: '+mode
passed()
for v,mode in ((0,'List'),(1,'Cover Flow')):
    assert lib_click(2)==[(v,'Q2POD','PLAYLISTCF')] and lib_text()[2]=='Playlist View: '+mode
passed()
# Sort and Refresh Cover Flow (coverflow.c), the library Coverflow's Sort and Refresh cards
# before: no saved order is Album; Refresh empties the art cache for the next open, and stock's Library covers
# with AWTK's cached bitmaps, with a toast.
sort_label,refresh_label=(m.nodes[m.nodes[r]['children'][0]]['children'][1] for r in (cf_sort,cf_refresh))
assert m.nodes[sort_label]['text']=='Sort: Album' and m.nodes[refresh_label]['text']=='Refresh Cover Flow'
f,ctx=m.handler(m.nodes[cf_refresh]['children'][0],O['EVT_CLICK']); m.mock('opendir@GLIBC_2.0'); m.calls=[]
assert m.call(address=f,args=(ctx,m.event,0,0),gap=0)==0 and m.toasts[-1][3]=='Cover Flow rebuilds artwork next time'
assert [m.text(c[1]) for c in m.calls if c[0]=='opendir@GLIBC_2.0']==['/mnt/mmc/.coverflow','/mnt/mmc/.sldp']
assert did(m,'image_manager_unload_all') and m.nodes[refresh_label]['text']=='Refresh Cover Flow'; passed()
# Shortcut: no key is Playlists, shown; 0 with no SHORTCUT_APP is the app rockbox, named by its id with no scan.
for config,first,shown in (({},'Playlists',1),({'SHORTCUT':'0'},'rockbox',1)):
    CONFIG.clear(); CONFIG.update(config); d=Machine(); CONFIG.clear(); d.rockbox_mode=0o100755
    assert d.text(d.call(address=payload_syms['ipod_home_shortcut'],args=(0,0,0,0),gap=0))==first
    assert d.call(address=payload_syms['ipod_home_shown'],args=(0,0,0,0),gap=0)==shown
passed()
# Shortcut: Playlists (7) opens the Library's Playlists list, as stock's Home does (context 0: not Add to Playlist).
CONFIG.clear(); CONFIG['SHORTCUT']='7'; d=Machine(); del CONFIG['SHORTCUT']
assert d.text(d.call(address=payload_syms['ipod_home_shortcut'],args=(0,0,0,0),gap=0))=='Playlists'
d.calls=[]; d.call(address=payload_syms['home_shortcut_open'],args=(0,d.event,0,0),gap=0)
assert [(d.text(c[1]),c[2]) for c in d.calls if c[0]=='navigator_to_with_context']==[('localmusic/playlist_page',0)]; passed()
assert texts()==['Accent: Ivory','Layout: Split','Battery: Icon','Theme: Minimal']; passed()
def click(i):
    m.calls=[]; f,ctx=m.handler(buttons[i],O['EVT_CLICK'])
    assert m.call(address=f,args=(ctx,m.event,0,0),gap=0)==0
    return [c[1:] for c in m.calls if c[0]=='write_int_config']
def pick_accent(value):
    m.calls=[]; assert m.call(address=payload_syms['accent_pick'],args=(value,0,0,0),gap=0)==0
    return [c[1:] for c in m.calls if c[0]=='write_int_config']
def pick_theme(t):  # the Theme picker's row for theme t (theme_pick), the Appearance page underneath
    m.calls=[]; assert m.call(address=payload_syms['theme_pick'],args=(t,0,0,0),gap=0)==0
    return [c[1:] for c in m.calls if c[0]=='write_int_config']
# Initialize the real Home asset on this machine, then toggle the cached Appearance settings.
home=asset_tree(m,HOME_PAGE)
m.handlers[HOOKS['home_page_init'][0]+12]='stock_home'
m.call(address=HOOKS['home_page_init'][0],args=(home,0,0,0),gap=0)
art=named(m,home,'img_homeart')
def home_bounds(full,modern=False):
    x0,end=(O['HOME_MODERN_TEXT_X'],O['HOME_MODERN_LABEL_END']) if modern else (HOME_TEXT_X,O['HOME_LABEL_END' if full else 'HOME_SPLIT_LABEL_END'])
    split=O['HOME_SPLIT_W']
    row=(O['HOME_MODERN_ROW'] if modern else O['HOME_FULL_ROW']) if full else split
    for name in ('list_view_home','list_view_homeset'):
        menu=named(m,home,name)
        assert m.get(menu+O['W_W'])==(375 if full else split)
        assert m.get(menu+O['W_Y'])==(0 if modern else O['HOME_TOP'])
        for r in m.nodes[m.nodes[menu]['children'][0]]['children']:
            label=m.nodes[r]['children'][0]
            x,y,width,height=wbox(m,label)
            assert x==x0 and width>0 and x+width==row-end and m.get(r+O['W_W'])==row
    assert m.nodes[art]['visible']==(not full)
    assert tuple(signed(m.get(art+O[k])) for k in ('W_X','W_Y','W_W','W_H'))==(split,0,375-split,290)
def carousel(on):
    """Home: Carousel: stock's carousel and arrows in the lists' place, the art hidden; else the
    main list, the carousel hidden, neither taking taps while hidden."""
    def shown(name):
        w=named(m,home,name); n=m.nodes[w]
        taps=n.get('sensitive',int(n['asset'].get('sensitive')!='false'))
        assert n['visible']==taps,name
        return n['visible']
    assert [shown(n) for n in ('slide_menu','img_left','img_right','list_view_home','list_view_homeset')]==[on]*3+[not on,0]
    if on: assert not m.nodes[art]['visible']
shortcut_button=m.nodes[shortcut]['children'][0]
sf,sc=m.handler(shortcut_button,O['EVT_CLICK'])
under=m.top; m.calls=[]; m.call(address=sf,args=(sc,m.event,0,0),gap=0)  # the row opens its picker, a Display sub-page
assert m.opened[-1]==('systemset/display_page',None) and not [c for c in m.calls if c[0]=='write_int_config']
m.stack.pop(); m.top=under  # the picker's page, as its press leaves it (navigator_back, mocked below)
# A pick (shortcut_pick) saves it and Home's row names it at once; None hides the row, and the carousel's card keeps
# the default's name.
m.mock('navigator_back')
for value,label in ((5,'Shuffle'),(4,'Rated Albums'),(12,'Rated Artists'),(7,'Playlists'),(1,'Artists'),(2,'Albums'),(6,'Games'),(8,'Podcasts'),
                    (9,'Audiobooks'),(11,'None'),(3,'Favourites')):
    m.calls=[]; m.call(address=payload_syms['shortcut_pick'],args=(value,m.event,0,0),gap=0)
    assert [(w[1],m.text(w[3])) for w in m.calls if w[0]=='write_int_config']==[(value,'SHORTCUT')] and did(m,'navigator_back')
    assert m.nodes[m.nodes[shortcut_button]['children'][1]]['text']=='Shortcut: '+label
    assert m.nodes[named(m,home,'label_rockbox')]['text']==('Playlists' if label=='None' else label)
    assert bool(m.nodes[named(m,home,'btn_rockbox')]['visible'])==(label!='None')
home_bounds(False); carousel(False)
writes=click(1); assert [(w[0],m.text(w[2])) for w in writes]==[(1,'HOME')] and texts()[1]=='Layout: Full'
home_bounds(True); carousel(False)
assert not [c for c in m.calls if c[0]=='image_manager_unload_all']; passed()
writes=click(1); assert [(w[0],m.text(w[2])) for w in writes]==[(2,'HOME')] and texts()[1]=='Layout: Carousel'
carousel(True); assert not [c for c in m.calls if c[0]=='image_manager_unload_all']; passed()
click(1); assert texts()[1]=='Layout: Split'; home_bounds(False); carousel(False); passed()
# Rounded Corners: a switch, off with no key; a click saves it on, and Theme leaves it alone.
corners_label=m.nodes[m.nodes[corners]['children'][0]]['children'][1]; assert m.nodes[corners_label]['text']=='Rounded Corners'
def corners_switch(): return [m.nodes[c]['image'] for c in m.nodes[m.nodes[corners]['children'][0]]['children'] if m.nodes[c].get('name')=='_setting_switch']
assert corners_switch()==['switch_off']
f,ctx=m.handler(m.nodes[corners]['children'][0],O['EVT_CLICK']); m.calls=[]
assert m.call(address=f,args=(ctx,m.event,0,0),gap=0)==0 and corners_switch()==['switch_on']
assert [(c[1],m.text(c[3])) for c in m.calls if c[0]=='write_int_config']==[(1,'ROUNDED')] and ('widget_invalidate_force',m.wm) in [c[:2] for c in m.calls]
# Light Mode: no key is Off; its row opens its page (display_open, DISPLAY_LIGHT), whose own row's click (setting_click) saves On, then
# Auto (LIGHT=2), then Off; each drops the cached images and repaints, and Appearance's row follows.
light_label=m.nodes[m.nodes[light]['children'][0]]['children'][1]; assert m.nodes[light_label]['text']=='Light Mode: Off'
open_light,light_sub=m.handler(m.nodes[light]['children'][0],O['EVT_CLICK'])
assert open_light==payload_syms['display_open']
under,wm=m.top,m.nodes[m.wm]
light_rows=m.nodes[display_page(m,light_sub)]['children']
assert [row_text(m,r) for r in light_rows]==['Light Mode: Off','Auto From: 7:00 AM','Auto Until: 7:00 PM']
f,ctx=f_light,ctx_light=m.handler(m.nodes[light_rows[0]]['children'][0],O['EVT_CLICK'])
m.top,m.nodes[m.wm]=under,wm
for value,text in ((1,'On'),(2,'Auto'),(0,'Off')):
    m.calls=[]; assert m.call(address=f,args=(ctx,m.event,0,0),gap=0)==0 and m.nodes[light_label]['text']=='Light Mode: '+text
    assert [(c[1],m.text(c[3])) for c in m.calls if c[0]=='write_int_config']==[(value,'LIGHT')]
    assert ('image_manager_unload_all',0x1000500) in [c[:2] for c in m.calls] and ('widget_invalidate_force',m.wm) in [c[:2] for c in m.calls]
    if value==2:  # Auto: the clock's minute drops the images and repaints as the hour crosses, once
        for clock,flip in (((6,59),1),((6,59),0),((7,0),1),((7,1),0),((19,0),1)):
            m.clock=clock; m.calls=[]
            m.call(address=payload_syms['clock_due'],args=(0,0,0,0),gap=0,clear=False)
            assert [c[:2] for c in m.calls if c[0]=='image_manager_unload_all']==[('image_manager_unload_all',0x1000500)]*flip,clock
        m.clock=(18,14)
        m.call(address=payload_syms['clock_due'],args=(0,0,0,0),gap=0,clear=False)
passed()
# Theme: Modern, on Minimal's set, applies at once: its preset (Light Mode on, Cobalt, square corners, Split, Time
# in Title off, Centred Now Playing on), Home laid out with its own text inset and chevron row, and the accent's bar; back to Minimal, its
# saved Ivory, rounded corners, Time in Title on and Centred Now Playing off. Only changes are saved.
writes=pick_theme(2); assert [(w[0],m.text(w[1]),m.text(w[2])) for w in writes]==[(2,'IPOD','THEME'),(0,'IPOD','TIMETITLE'),(1,'IPOD','LIGHT'),(4,'IPOD','ACCENT'),(0,'IPOD','ROUNDED'),(1,'IPOD','NPCENTRED')]
assert corners_switch()==['switch_off'] and m.nodes[light_label]['text']=='Light Mode: On'
assert ('image_manager_unload_all',0x1000500) in [c[:2] for c in m.calls] and ('widget_invalidate_force',m.wm) in [c[:2] for c in m.calls]
kids=m.nodes[view]['children']
assert kids==[rows[3],light,rows[0],corners,home_link,status_link,playing_link,blur,popup_blur,still,ends] and m.nodes[rows[0]].get('visible',1)==1
assert texts()==['Accent: Cobalt','Layout: Split','Battery: Icon','Theme: Modern']; home_bounds(False,True); passed()
# Theme, the first row, keeps the selection, and the very next paint is the preset's Cobalt bar.
m.paint(view); assert m.selected(view)==0 and [m.bands[i][4] for i in (0,1,47)]==[color_t(ACCENTS[4][i]) for i in (4,0,1)]; passed()
click(1); assert texts()[1]=='Layout: Full'; home_bounds(True,True); click(1); carousel(True)
click(1); home_bounds(False,True); carousel(False); passed()
# The preset's rows are the user's after it: Light Mode back off (On, Auto, Off) stays off.
for _ in range(2): m.call(address=f_light,args=(ctx_light,m.event,0,0),gap=0)
assert m.nodes[light_label]['text']=='Light Mode: Off'
for value,name in ((5,'Tangerine'),(12,'Burgundy'),(13,'Mountain Green'),(0,'Graphite'),(1,'Crimson'),(2,'Tidal'),(3,'Champagne'),(4,'Cobalt'),(5,'Tangerine')):  # Ivory skipped
    writes=pick_accent(value)
    assert len(writes)==1 and writes[0][0]==value and m.text(writes[0][1])=='IPOD' and m.text(writes[0][2])=='ACCENT'
    assert ('image_manager_unload_all',0x1000500) in [c[:2] for c in m.calls] and ('widget_invalidate_force',m.wm) in [c[:2] for c in m.calls]
    assert texts()[0]=='Accent: '+name
    m.paint(view)
    assert {b[4]&0xffffff for b in m.bands if b[1]>m.bands[0][1]}=={color_t(ACCENTS[value][0])&0xffffff}
    assert m.bands[0][4]==color_t(ACCENTS[value][4]); passed()
writes=pick_theme(0); assert [(w[0],m.text(w[2])) for w in writes]==[(0,'THEME'),(1,'TIMETITLE'),(1,'ROUNDED'),(0,'NPCENTRED')]
assert texts()[3]=='Theme: Minimal' and corners_switch()==['switch_on'] and m.nodes[light_label]['text']=='Light Mode: Off'
m.paint(view); assert m.selected(view)==0
kids=m.nodes[view]['children']
assert kids==[rows[3],light,rows[0],corners,home_link,status_link,playing_link,blur,popup_blur,still,ends] and texts()[0]=='Accent: Ivory' and texts()[1]=='Layout: Split'
home_bounds(False)
m.paint(view); assert not m.bands and m.rounded[0]['color']==color_t(0xeeeeec); passed()
# Light Mode's Auto survives a Theme change; the other preset rows are the user's to change after.
m.call(address=f_light,args=(ctx_light,m.event,0,0),gap=0); m.call(address=f_light,args=(ctx_light,m.event,0,0),gap=0)
assert m.nodes[light_label]['text']=='Light Mode: Auto'
for t in (2,0):
    writes=pick_theme(t); assert 'LIGHT' not in [m.text(w[2]) for w in writes] and m.nodes[light_label]['text']=='Light Mode: Auto'
    assert texts()[0]==('Accent: Tangerine' if t==2 else 'Accent: Ivory')
m.call(address=f_light,args=(ctx_light,m.event,0,0),gap=0); assert m.nodes[light_label]['text']=='Light Mode: Off'; passed()
# Minimal's accents (MINIMAL_ACCENT): Ivory, then Modern's; a coloured one is the card's fill.
for value,name in ((1,'Crimson'),(2,'Tidal'),(3,'Champagne'),(4,'Cobalt'),(5,'Tangerine'),(12,'Burgundy'),(13,'Mountain Green'),(7,'Ivory'),(0,'Graphite')):
    writes=pick_accent(value); assert [(w[0],m.text(w[2])) for w in writes]==[(value,'MINIMAL_ACCENT')] and texts()[0]=='Accent: '+name
    m.paint(view); assert not m.bands and m.rounded[0]['color']==color_t(0xeeeeec if value==7 else ACCENTS[value][0])
passed()
bar=m.node('window','system_bar'); m.word(syms['system_bar'],bar)
for value,name in ((1,'Percent'),(2,'Icon + Percent'),(3,'Percent Inside'),(0,'Icon')):
    writes=click(2); assert [(w[0],m.text(w[2])) for w in writes]==[(value,'BATTERY')] and texts()[2]=='Battery: '+name
    assert ('widget_invalidate_force',bar) in [c[:2] for c in m.calls] and not [c for c in m.calls if c[0]=='image_manager_unload_all']
passed()
m,view,rows=display({'ACCENT':'2','HOME':'1','BATTERY':'2','SHORTCUT':'1'})
assert row_text(m,rows[2])=='Accent: Ivory' and row_text(m,rows[0])=='Theme: Minimal'
assert row_text(m,m.nodes[display_page(m,DISPLAY_HOME)]['children'][0])=='Layout: Full'
assert row_text(m,m.nodes[display_page(m,DISPLAY_STATUS)]['children'][1])=='Battery: Icon + Percent'; passed()
m,view,rows=display({'BATTERY':'3'},sub=DISPLAY_STATUS); assert row_text(m,rows[1])=='Battery: Percent Inside'; passed()
# A takeover app's hand-over (docs/boot.md#apps-that-take-over-the-device): it saves the queue as power-off does,
# stops the player and kills demo (test/fw/test_addon.py has its flag).
m,names=hand_over()
texts=[m.text(c[1]) for c in m.calls if c[0] in ('fopen','system')]  # the shell
assert texts==['killall checkappprocess.sh; killall -9 hciplayer; sync; kill -9 $PPID'],texts
assert [n for n in names if n in ('save_memoryplay_info','player_stop','system')]==['save_memoryplay_info','player_stop','system']; passed()
# ipod_home_shown follows the card: Shortcut 0 with no SHORTCUT_APP is the app rockbox, its launcher there or not.
m=Machine(); m.rockbox_mode=0; m.config['SHORTCUT']='0'
assert m.call(address=payload_syms['ipod_home_shown'],args=(0,0,0,0),gap=0)==0
m.rockbox_mode=0o100755
assert m.call(address=payload_syms['ipod_home_shown'],args=(0,0,0,0),gap=0)==1; passed()
# The wheel walks onto the new rows and Centre clicks them, as any fixed settings list.
m,view,_=display({},sub=0)
m.paint(view)
for _ in range(3): m.call()
assert m.selected(view)==3 and m.confirm()==11 and m.dispatched()[0][1]==m.nodes[m.nodes[view]['children'][3]]['children'][0]; passed()
# PEQ's value edit has action_text "done": stock edit_on_event reports the keyboard's OK only for it (or "next").
stock=(B/'stock-demo').read_bytes()
def at(va,n): return next(stock[o+va-v:o+va-v+n] for _,(t,o,v,_,f,*_) in segments(stock) if t==1 and v<=va<v+f)
assert at(0x62ad28,4)==bytes.fromhex('4c58a524') and at(0x79584c,5)==b'done\0'; passed()  # edit_on_event: strcmp(action_text, "done")

def tree(m,view):
    return [(wbox(m,i),[(wbox(m,b),[wbox(m,c) for c in m.nodes[b]['children']]) for b in m.nodes[i]['children']])
            for i in m.nodes[view]['children']]
# Stock's own lists under Classic take its settings rows, the same rule as any page of 78 px rows: Update Library's three, More's, each 28 px, its labels holding the 27 px font,
# the selection on the row. More's speed row keeps 78 px: its four 42 x 61 buttons don't fit, and set_child would hide them as leading images. Its icon goes, its labels take the fonts,
# in boxes that hold them, and its buttons stay stock's. Minimal's More isn't a settings list: the row keeps stock's shape. A switch row's click stays stock's button's.
def stock_row(m,view,children,h=0):
    item=m.node('list_item'); button=m.node('button','0',children); m.nodes[item]['children']=[button]; m.word(item+O['W_W'],0); m.word(item+O['W_PARENT'],view); m.word(button+O['W_PARENT'],item)
    m.word(item+O['W_H'],h); m.nodes[view]['children'].append(item)
    em=m.alloc(4); it=m.alloc(0x28); m.word(button+O['W_EMITTER'],em); m.word(em,it); m.word(it+O['EMIT_TYPE'],O['EVT_CLICK'])  # stock's builder gives the row's button its click
    for k,v in zip(('W_X','W_Y','W_W','W_H'),(20,0,335,70)): m.word(button+O[k],v)
    for c in children: m.word(c+O['W_PARENT'],button)
    return item,button
def box(m,kind,name,x,y,w,h):
    c=m.node(kind,name)
    for k,v in zip(('W_X','W_Y','W_W','W_H'),(x,y,w,h)): m.word(c+O[k],v)
    return c
def speed_row(m,view):
    labels=[box(m,'hscroll_label','title',72,12,40,20),box(m,'hscroll_label','note',72,44,253,16)]; images=[box(m,'image',f'img_forward_{i}',x,9,42,61) for i,x in enumerate((120,177,231,283))]
    icon=box(m,'image','image',10,0,52,70); item,button=stock_row(m,view,[icon,*labels,*images]); return item,button,icon,labels,images
m,view=stock_list(classic_light_on,32)
label=box(m,'hscroll_label','hscroll_label',72,0,204,70); sw=box(m,'image','image1',276,0,50,70); ab,ab_button=stock_row(m,view,[box(m,'image','image',10,0,52,70),label,sw],78)
plain,_=stock_row(m,view,[box(m,'hscroll_label','hscroll_label_1',10,0,266,70)],0)
item,button,icon,labels,images=speed_row(m,view)
m.handlers[int(manifest['patch_symbols']['stock_playermore_trampoline'],16)]='stock_playermore'
assert m.call(address=HOOKS['playermore_page_init'][0],args=(m.top,0,0,0),gap=0)==0; lay(m,view)
assert wbox(m,ab)[3]==32 and wbox(m,plain)[3]==32 and wbox(m,item)[3]==78 and wbox(m,item)[1]==64
assert wbox(m,ab_button)==(0,0,375,32) and wbox(m,label)[3]==32 and m.nodes[label]['style:normal:font_size']==27 and wbox(m,sw)[3]==32
assert wbox(m,button)==(20,0,335,70) and [wbox(m,i) for i in images]==[(x,9,42,61) for x in (120,177,231,283)] and all(m.nodes[i]['visible'] for i in images)
assert not m.nodes[icon]['visible'] and wbox(m,labels[0])==(0,8,118,28) and m.nodes[labels[0]]['style:normal:font_size']==17
assert wbox(m,labels[1])==(0,43,253,18) and m.nodes[labels[1]]['style:normal:font_size']==17; passed()
# The selection reaches each laid-out row at the row's height: More's, its speed row's whole 78 px, Update Library's and Lock Screen's.
m.paint(view); assert m.selected(view)==0 and m.sel()==(0,0,375,32),(m.selected(view),m.sel())
m.call(); m.paint(view); assert m.selected(view)==1 and m.sel()==(0,32,375,32),(m.selected(view),m.sel())
m.call(); m.paint(view); assert m.selected(view)==2 and m.sel()==(0,64,375,78),(m.selected(view),m.sel())
for page in ('updatemusic_page','screensaver_page'):
    m,view=stock_list(classic_light_on,32); m.nodes[m.top]['name']=page
    for _ in range(3): stock_row(m,view,[box(m,'hscroll_label','hscroll_label',72,0,204,70)],78)
    lay(m,view); m.paint(view); assert m.selected(view)==0 and m.sel()==(0,0,375,32),(page,m.selected(view),m.sel())
    m.call(); m.paint(view); assert m.selected(view)==1 and m.sel()==(0,32,375,32),(page,m.selected(view),m.sel())
passed()
# The artist page's Albums grid under Classic (stock 0x4ae53c: three 110 x 160 tiles to a 160 px list_item of
# list_view_album). Its item_height, the set's pitch, made each row one pitch high: the rows overlapped, and stock's
# list painter, culling a row by its own box (0x602658), left the tiles' covers and names unpainted under the
# selection card. The rows keep their height for the layout and the item_height is back after it; text rows in such
# a list still take the pitch. The wheel moves the card from tile to tile inside each tile, the selected album's name
# in the selection's white over it, the others' in the page's ink.
def grid_rows(m,view,n):
    rows,tiles,names=[],[],[]
    for r in range(n):
        item=m.node('list_item'); m.word(item+O['W_PARENT'],view); m.word(item+O['W_H'],160); m.nodes[view]['children'].append(item); rows.append(item)
        for x in (14,132,250):
            cover=box(m,'image',f'imgalbum_{len(tiles)}',0,0,110,110); name=box(m,'hscroll_label','',0,116,110,20)
            b=box(m,'button',f'album_{len(tiles)}',x,0,110,160); m.nodes[b]['children']=[cover,name]; m.word(b+O['W_PARENT'],item)
            for c in (cover,name): m.word(c+O['W_PARENT'],b)
            em=m.alloc(4); it=m.alloc(0x28); m.word(b+O['W_EMITTER'],em); m.word(em,it); m.word(it+O['EMIT_TYPE'],O['EVT_CLICK'])
            m.nodes[item]['children'].append(b); tiles.append(b); names.append(name)
    return rows,tiles,names
m,view=stock_list(classic_light_on,32); m.nodes[m.top]['name']='artistinfo_page'
lst=m.get(view+O['W_PARENT']); m.word(lst+O['ROW_HEIGHT'],32); m.word(lst+O['W_W'],375)
rows,tiles,names=grid_rows(m,view,2)
lay(m,view)
assert [wbox(m,r)[1::2] for r in rows]==[(0,160),(160,160)] and m.get(view+O['VIEW_CONTENT_H'])==320
assert m.get(lst+O['ROW_HEIGHT'])==32
assert all(wbox(m,n)[1]+wbox(m,n)[3]<=wbox(m,m.get(m.get(n+O['W_PARENT'])+O['W_PARENT']))[3] for n in names)
t,_=stock_row(m,view,[box(m,'hscroll_label','hscroll_label',72,0,204,70)],78); m.nodes[view]['children']=[t]; lay(m,view); assert wbox(m,t)[3]==32; passed()
m,view=stock_list(classic_light_on,32); m.nodes[m.top]['name']='artistinfo_page'
lst=m.get(view+O['W_PARENT']); m.word(lst+O['ROW_HEIGHT'],32); m.word(lst+O['W_W'],375)
rows,tiles,names=grid_rows(m,view,2); lay(m,view); i=O['TILE_INSET']
m.paint(view); assert m.selected(view)==0 and m.rounded[-1]['rect']==(14+i,i,110-2*i,160-2*i),m.rounded[-1]
for k in (1,2,3):
    m.call(); m.paint(view); assert m.selected(view)==k and m.rounded[-1]['rect']==(14+118*(k%3)+i,160*(k//3)-m.get(view+O['SCROLL_Y'])+i,110-2*i,160-2*i),(k,m.rounded[-1],m.get(view+O['SCROLL_Y']))
white=color_t(0xffffff)
for n,want in ((names[3],white),(names[0],None)):
    m.paint(n); got=style_color(m,white)[1]; assert (got==want) if want else got!=white,(hex(got),)
passed()
# The artist page's title: load_artistinfo_list writes "%s" of the record's artist, glibc's "(null)" for an artist
# with no name; the tab's load writes the language's Unknown Artist over it before the navbar is built from it, and
# leaves a named artist's alone.
for stock,want,keys in (('(null)','Unknown Artist',['player_unknown']),('Baroness','Baroness',[]),('(null) Jazz','(null) Jazz',[])):
    m=TitleMachine(page='artistinfo_page',cls=0xff01,rows=2); m.keys=[]; m.word(syms['g_local_classinfo_save'],0xff01)
    m.split=[m.song('Baroness')]; m.word(m.split[0]+O['REC_ALBUM_ARTIST'],m.string('Baroness'))
    m.u.mem_write(O['ARTIST_TITLE'],stock.encode()+b'\0')
    for tab in (1,0): m.call(address=HOOKS['load_localartist_list'][0],args=(tab,0,0,0),gap=0)
    assert m.text(O['ARTIST_TITLE'])==want and m.keys==keys,(stock,m.text(O['ARTIST_TITLE']),m.keys)
passed()
m,view=stock_list(lambda _:None,78); item,button,icon,labels,images=speed_row(m,view)
m.handlers[int(manifest['patch_symbols']['stock_playermore_trampoline'],16)]='stock_playermore'
assert m.call(address=HOOKS['playermore_page_init'][0],args=(m.top,0,0,0),gap=0)==0; lay(m,view)
assert m.nodes[icon]['visible'] and wbox(m,labels[0])==(72,12,40,20) and 'style:normal:font_size' not in m.nodes[labels[0]]; passed()
# On a folder queue More leaves Queue, Add to Playlist, Look up Album and Look up Artist to the hold menu.
# The wheel skips those rows. Song Options and Download Cover & Lyrics get a chevron when selected.
def more_rows(boot):
    m,view=stock_list(boot,32 if boot is classic_light_on else 78); labels=[]
    m.word(O['MCL_TYPE'],1); m.restack=True
    for _ in range(6):
        labels.append(box(m,'hscroll_label','hscroll_label',72,0,253,70)); stock_row(m,view,[box(m,'image','image',10,0,52,70),labels[-1]])
    ab=box(m,'hscroll_label','hscroll_label',72,0,200,70); stock_row(m,view,[box(m,'image','image',10,0,52,70),ab,box(m,'image','img_abmode',276,0,50,70)])
    speed_row(m,view)
    m.handlers[int(manifest['patch_symbols']['stock_playermore_trampoline'],16)]='stock_playermore'
    assert m.call(address=HOOKS['playermore_page_init'][0],args=(m.top,0,0,0),gap=0)==0; lay(m,view)
    rows=m.nodes[view]['children']
    assert [i for i,item in enumerate(rows) if m.nodes[item]['visible']]==[0,3,6,7,8]
    assert [wbox(m,rows[i])[1] for i in (0,3,6,7,8)]==[i*(32 if boot is classic_light_on else 78) for i in range(5)]
    return m,view,[labels[2],labels[5]],ab
m,view,labels,ab=more_rows(classic_light_on)
assert [wbox(m,l)[0]+wbox(m,l)[2] for l in labels]==[316,350] and all(wbox(m,l)[3]>=27 and m.nodes[l]['style:normal:font_size']==27 for l in labels)
options=m.nodes[m.nodes[view]['children'][0]]['children'][0]
arrow=m.nodes[options]['children'][-1]  # Song Options has its own list_into image, painted with the button
for row,want in enumerate([0,1,0,0]):
    m.paint(view); assert m.selected(view)==row and [i[:2] for i in m.icons]==([(317+25,m.sel()[1]+16)] if want else []),(row,m.icons,m.sel())
    m.paint(arrow); assert [i[:2] for i in m.icons]==([(317+25,16)] if row==0 else [])
    m.call()
m.paint(view); assert m.selected(view)==4 and not m.icons
m.touch(); m.paint(view); assert not m.icons; passed()
m,view,labels,ab=more_rows(lambda _:None); assert all(len(m.nodes[i]['children'])==1 for i in m.nodes[view]['children']) and not m.icons; passed()  # Minimal's stays stock's
# ... a selected-only chevron's other rows pay for no row test: a paint's cost per row, on a drill list, held by the cheap tests first.
chev_row=(chev_cost(30)-chev_cost(10))/20; assert chev_row<500,chev_row; passed()
# ... as it reaches Queue's, a table row of the new pitch; the separators and chevrons of a list of one-line rows stay off it.
qm=classic_light_on(Machine()); qw,qr,qe=qm.table_page(name='playerqueue_page'); qm.word(qw+O['ROW_HEIGHT'],32); qm.word(qw+O['W_W'],375)
for i,(r,e) in enumerate(zip(qr,qe)): qm.word(r+O['W_Y'],i*32); qm.word(r+O['W_H'],32); qm.word(e+O['W_H'],32)
qm.paint(qw); assert qm.selected(qw)==0 and qm.sel()[1::2]==(0,32) and not qm.icons; passed()
# Stock's own table rows: Queue's, Go to's and Special Folders' titles find their face as they're bound, a CJK title in stock's, under Classic; Queue's alone goes to the text inset
# (x 0 in its button at 20). Minimal's bind is stock's and nothing else. A row's layout is the compact one under Classic, stock's under Minimal.
for boot,classic in ((classic_light_on,True),(lambda _:None,False)):
    m=Machine(); boot(m); m.mock('widget_set_text_utf8','widget_move_resize','widget_set_children_layout')
    q=box(m,'hscroll_label','scrlabel_name',10,0,315,28); folder=box(m,'hscroll_label','listsscrlabel',128,0,140,28)
    bind=lambda w,t: m.call(address=payload_syms['stock_row_text'],args=(w,m.string(t),0,0),gap=0)
    assert bind(q,'Billie Jean')==0 and bind(folder,'Music')==0
    assert m.nodes[q]['text']=='Billie Jean'
    if classic:
        assert wbox(m,q)==(0,0,325,28) and wbox(m,folder)==(128,0,140,28) and m.nodes[q]['style:normal:font_name']=='classic-light' and m.nodes[q]['style:normal:font_size']==27
        m.nodes[q]['text']=''; bind(q,'\u5468\u6770\u502b'); assert m.nodes[q]['style:normal:font_name']=='default'
    else: assert wbox(m,q)==(10,0,315,28) and 'style:normal:font_name' not in m.nodes[q]
    row=m.node('button'); m.call(address=payload_syms['stock_set_row_layout'],args=(row,m.string('default(r=1,c=0,s=14)'),0,0),gap=0)
    vtable=m.get(m.get(row+O['W_CHILDREN_LAYOUT'])+O['CHILDREN_LAYOUT_VTABLE'])
    assert m.get(vtable+8)==payload_syms['compact_row_layout'] if classic else vtable==O['DEFAULT_LAYOUT_VTABLE']
passed()
# Queue's playing row: the build makes the red style white for every theme, so under a re-pitched set the row says so inline, red for the playing row, white (the ink) on any
# other, each bind; stock's use_style call comes here. The style hook then treats it as any stock red. Minimal keeps stock's call and no inline colour.
assert struct.unpack_from('<I',demo,fileoff(demo,0x53e9cc))[0]==0x0c000000|payload_syms['stock_row_style']>>2
for boot,classic in ((classic_light_on,True),(lambda k:k.config.update(THEME='0'),False)):
    m=Machine(); boot(m); q=box(m,'hscroll_label','scrlabel_name',10,0,315,28); use=lambda n: m.call(address=payload_syms['stock_row_style'],args=(q,m.string(n),0,0),gap=0)
    use('s_scrlabel_red24l'); on=m.nodes[q].get('style:normal:text_color'); use('s_scrlabel_white24l'); off=m.nodes[q].get('style:normal:text_color')
    assert m.nodes[q]['style']=='s_scrlabel_white24l'
    assert (on&0xffffffff,off&0xffffffff)==(color_t(O['STOCK_RED']),0xffffffff) if classic else (on,off)==(None,None)
passed()
# Quick Settings' swipe up, Classic: stock's handler starts it only from y 295 down, so a touch from y 250 on that's gone 10 px up counts as from there, the slider's or not, until the
# slider has it. Above y 250 (the buttons), below 295 (stock's own), a short move or another window: left alone. Minimal: left alone.
def qs_new(boot,start,state=3,name='statusbar_dialog'):
    m=Machine(); boot(m); win=m.top=m.node('dialog',name); m.word(win+O['W_PARENT'],m.wm); m.word(syms['g_dropdown_menu_state'],state); m.word(syms['g_pressdown_y'],start); return m,win
m,win=qs_new(classic_light_on,281); assert qs_move(m,win,272)==281 and qs_move(m,win,271)==O['QS_SWIPE_STOCK']; passed()
m,win=qs_new(classic_light_on,250); assert qs_move(m,win,240)==O['QS_SWIPE_STOCK']; passed()
for boot,start,state,name in ((classic_light_on,249,3,'statusbar_dialog'),(classic_light_on,300,3,'statusbar_dialog'),(classic_light_on,281,2,'statusbar_dialog'),(classic_light_on,281,3,'playing_page'),(lambda k:k.config.update(THEME='0'),281,3,'statusbar_dialog')):
    m,win=qs_new(boot,start,state,name); assert qs_move(m,win,100)==start,(start,state,name)
m,win=qs_new(classic_light_on,281); sl=m.node('slider','slider_backlight'); m.nodes[win]['children']=[sl]; m.word(sl+O['W_PARENT'],win); ev=lambda t,x,y:(m.word(m.event+O['EVENT_Y'],y),m.call(x,address=HOOKS['widget_dispatch'][0],args=(sl,m.event,0,0),event_type=t,gap=0))
ev(O['EVT_POINTER_DOWN']-1,100,281); ev(O['EVT_POINTER_MOVE_BEFORE']-1,120,281); assert qs_move(m,win,200,120)==281; passed()  # the slider has it
# More's Speed row when its cells are the wheel's stops, Classic: the band across the whole row, the cells on the paper, the wheel's framed white, the row's text in the band's ink.
for half,face in (('1',0xffffffff),('0',0xff000000)):
    sm,sv=stock_list(lambda k:(k.config.update(LIGHT=half),classic_light_on(k)),32); it,bt,ic,ls,ims=speed_row(sm,sv); sm.word(bt+O['W_EMITTER'],0); sm.nodes[bt]['style']='s_btn_forwardspeed'
    for im in ims:
        em=sm.alloc(4); itm=sm.alloc(0x28); sm.word(im+O['W_EMITTER'],em); sm.word(em,itm); sm.word(itm+O['EMIT_TYPE'],O['EVT_CLICK'])
    sm.handlers[int(manifest['patch_symbols']['stock_playermore_trampoline'],16)]='stock_playermore'; sm.call(address=HOOKS['playermore_page_init'][0],args=(sm.top,0,0,0),gap=0); lay(sm,sv)
    sm.paint(sv); assert sm.selected(sv)==0
    band=[r for r in sm.bands if r[0]==0 and r[2]==375]; assert band and min(r[1] for r in band)==0 and max(r[1]+r[3] for r in band)==78,band[:2]
    plates=[r for r in sm.rounded if r['kind']=='fill']; assert [r['rect'] for r in plates]==[(x,9,42,24) for x in (140,197,251,303)] and {r['color'] for r in plates}=={face},(half,plates)
    assert [r['rect'] for r in sm.rounded if r['kind']!='fill']==[(140,9,42,24),(141,10,40,22)]
passed()
# The playlist More page under a set without settings icons: no 50 px icons on its 28 px rows, the text at the column, in the row's face. Minimal keeps them.
def pl_more(boot):
    m=Machine(); boot(m); m.handlers[int(manifest['patch_symbols']['stock_playlistsmore_trampoline'],16)]='stock_playlistsmore'
    b=[(box(m,'image',i,10,0,52,28),box(m,'hscroll_label',l,72,0,253,28)) for i,l in (('img_rename','label_rename'),('img_del','label_del'))]
    win=m.top=m.node('window','playlistsmore_page',[x for p in b for x in p]); m.word(win+O['W_PARENT'],m.wm)
    assert m.call(address=HOOKS['localmusic_playlistsmore_page_init'][0],args=(win,1,0,0),gap=0)==0
    return m,win,b
m,win,pl=pl_more(classic_light_on)
for img,lab in pl: assert m.nodes[img]['visible']==0 and wbox(m,lab)[0]==0 and m.nodes[lab]['style:normal:font_size']==27
passed()
m,win,pl=pl_more(lambda k:k.config.update(THEME='0'))
for img,lab in pl: assert m.nodes[img].get('visible',1) and wbox(m,lab)[0]==72
passed()
# Rows at the top and bottom of the four visible slots: text bands, icons and the trailing
# bitmaps' ink (switch_off/on span 0..50 x 13..38 of their 50px square; list_into and ticks fit
# inside) stay clear of the rounded glass, and nothing overlaps.
def check_row(m,item,slot):
    top=30+m.get(m.get(m.get(item+O['W_PARENT'])+O['W_PARENT'])+O['W_Y'])+slot*SET['ROW']
    for b in m.nodes[item]['children']:
        bx,by,bw,bh=wbox(m,b)
        assert (bx,by,bw,bh)==(0,0,375,wbox(m,item)[3])
        icon=label=trail=None
        for c in m.nodes[b]['children']:
            x,y,w,h=wbox(m,c); kind=m.nodes[c]['type']
            if kind=='image' and w==SET['ICON']:
                icon=(x,y,w,h); box=(x,top+y,w,h)
                assert (x,h)==(SET['ICON_X'],SET['ICON']) and y*2+h==bh and m.nodes[c]['draw_type']==O['IMAGE_DRAW_SCALE_DOWN']
            elif kind=='image':  # stock's > in the lists' column (Local Music's 302), the others ending SET_EDGE in
                into=m.nodes[c].get('image')=='list_into'
                assert w==50 and x==(302 if into else 375-SET['EDGE']-50), (x,w); trail=x; box=(x,top+y+(h-50)//2+13,50,25)
            else:
                label=(x,w); size=20 if h<30 else 24
                box=(x,top+y+(h-size)//2,w,size)
            x,y,w,h=box; inset=max(corner_inset(y),corner_inset(y+h))
            assert inset<=x and x+w<=375-inset, (m.nodes[c]['type'],box,inset)
        if icon and label: assert label[0]==icon[0]+icon[2]+SET['GAP']
        elif label: assert label[0]==SET['TEXT_X']
        if label and not trail: assert label[0]+label[1]==375-SET['TEXT_X']
        if label and trail: assert label[0]+label[1]<=trail+30  # the chevron's glyph starts 20px in
# Classic's Theme picker: its rows lose the icon, not the mark. Each takes the column of stock's own (Language's tick): the stored
# theme's select draws the tick, the others' unselect nothing, and the picker opens on it. Any other leading image still hides.
m,view=settings('display',default=32,sub=4,boot=classic_light_on); m.rockbox_mode=0; lay(m,view)
marks=[m.nodes[m.nodes[r]['children'][0]]['children'][0] for r in m.nodes[view]['children']]
assert [m.nodes[i]['image'] for i in marks]==['unselect','unselect','select','unselect'] and all(m.nodes[i]['visible'] for i in marks)  # Classic is third, Classic Modern last
assert {wbox(m,i) for i in marks}=={(375-SET['EDGE']-50,0,50,32)},[wbox(m,i) for i in marks]
assert m.paint(view)==0 and m.selected(view)==2,m.selected(view)
# Opened by a tap, its first paint comes with the pointer still down, which keeps other lists from recalling: a picker arrives
# on its option all the same, so a Centre there does not take the first row. Language's the same.
m,view=settings('display',default=32,sub=4,boot=classic_light_on); lay(m,view); m.pressed=1
assert m.paint(view)==0 and m.selected(view)==2,m.selected(view)
m=classic_light_on(Machine()); m.pressed=1; w,es=m.page_list(4,name='language_page'); m.nodes[es[2]]['children']=[m.node('image',image='select')]
m.paint(w); assert m.selected(w)==2,m.selected(w)
m=classic_light_on(Machine()); m.pressed=1; w,es=m.page_list(4,name='display_page'); m.paint(w); assert m.selected(w)==0,m.selected(w)
m=Machine(); m.pressed=1; w,es=m.page_list(4,name='language_page'); m.nodes[es[2]]['children']=[m.node('image',image='select')]
m.paint(w); assert m.selected(w)==0,m.selected(w)
# Stock skips hidden rows. Centred shows Fade Buttons and Coloured Background, so check their icons there too.
for layout in ('0','1'):
    m,view=settings('display',default=32,sub=DISPLAY_PLAYING,boot=lambda k:(k.config.update(CLASSIC_NP=layout),classic_light_on(k)))
    lay(m,view)
    for r in m.nodes[view]['children']:
        if m.nodes[r]['visible']:
            button=m.nodes[r]['children'][0]
            assert not m.nodes[m.nodes[button]['children'][0]]['visible'],row_text(m,r)
passed()
# Under Modern the picker keeps its leading mark and its place, and opens on the stored theme, by a tap too, or a Centre there
# would take Minimal, whose presets overwrite Light Mode, accent and corners.
m,view=settings('display',sub=4,boot=lambda k:k.config.update(THEME='2')); lay(m,view)
marks=[m.nodes[m.nodes[r]['children'][0]]['children'][0] for r in m.nodes[view]['children']]
assert [m.nodes[i]['image'] for i in marks]==['unselect','select','unselect','unselect'] and wbox(m,marks[0])[0]==SET['ICON_X']  # Modern is second
m.paint(view); assert m.selected(view)==1,m.selected(view)
m,view=settings('display',sub=4,boot=lambda k:k.config.update(THEME='2')); lay(m,view); m.pressed=1
m.paint(view); assert m.selected(view)==1,m.selected(view); passed()
# Accent opens on the saved choice. The right-hand swatch is painted on the row after its children.
for boot,chosen in ((lambda k:k.config.update(THEME='2',ACCENT='2'),'Tidal'), (classic_light_on,'Classic Blue')):
    m,view=settings('display',sub=8,boot=boot); lay(m,view)
    rows=m.nodes[view]['children']
    m.paint(view)
    assert row_text(m,rows[m.selected(view)])==chosen
    for r in rows:
        m.paint(r)
        assert m.rounded[-1]['rect'][2:]==(18,18) and m.rounded[-1]['radius']==9
        assert m.rounded[-1]['rect'][0] > 250
# A stock row with a second text line under its title (Bluetooth's Quality, 0x4c3b58: the title at y 12, the
# detail at y 44 of its 70 px body), under a set whose row is too short for both (Classic's 32), takes two rows, so
# nothing overlaps the next row. Its one-line neighbours keep the set's row, and a row at SET0's height stays.
m,view=settings(0x4c62ec,default=32,boot=classic_light_on); item,title,detail=stacked_row(m,view); assert lay(m,view)==0
rows=[i for i in m.nodes[view]['children'] if m.nodes[i]['visible']]; hs=[wbox(m,i)[3] for i in rows]
assert hs[1]==64 and set(hs[:1]+hs[2:])=={32},hs
ys=[wbox(m,i)[1] for i in rows]; assert all(y+h==ny for y,h,ny in zip(ys,hs,ys[1:])),(ys,hs)
_,ty,_,th=wbox(m,title); _,dy,_,dh=wbox(m,detail); assert 0<=ty and ty+th<=dy and dy+dh<=64,(ty,th,dy,dh)
after=tree(m,view); assert lay(m,view)==0 and tree(m,view)==after  # a later layout changes nothing
m,view=settings(0x4c62ec); item,*_=stacked_row(m,view); assert lay(m,view)==0 and wbox(m,item)[3]==SET['ROW']; passed()
# Its stock icon goes under Classic: 64 px is no Streaming row (52), the only one with an icon there.
m,view=settings(0x4c62ec,default=32,boot=classic_light_on); item,title,detail=stacked_row(m,view)
b=m.nodes[item]['children'][0]; lead=m.node('image')
for k,v in zip(('W_X','W_Y','W_W','W_H'),(10,0,O['SET_STOCK_ICON'],70)): m.word(lead+O[k],v)
m.nodes[b]['children'][:0]=[lead]; assert lay(m,view)==0 and wbox(m,item)[3]==64 and not m.nodes[lead]['visible']
assert wbox(m,title)[0]==SET['TEXT_X']; passed()
# A paired device's row (0x4c37cc): a 50 px icon at x 0, its two lines at x 52, a trailing image. A set without settings
# icons hides that icon too, and the lines start at the text column, not left of it. The trailing image stays.
m,view=settings(0x4c62ec,default=32,boot=classic_light_on); item,title,detail=stacked_row(m,view)
b=m.nodes[item]['children'][0]; lead,trail=m.node('image'),m.node('image')
for c,box in ((lead,(0,0,50,70)),(trail,(282,0,50,70))):
    for k,v in zip(('W_X','W_Y','W_W','W_H'),box): m.word(c+O[k],v)
for c in (title,detail): m.word(c+O['W_X'],52)
m.nodes[b]['children'][:0]=[lead]; m.nodes[b]['children'].append(trail); assert lay(m,view)==0
assert not m.nodes[lead]['visible'] and m.nodes[trail]['visible'] and wbox(m,item)[3]==64
assert wbox(m,title)[0]==wbox(m,detail)[0]==SET['TEXT_X'],(wbox(m,title),SET['TEXT_X']); passed()
for classic in (0,2):  # Minimal's and Modern's; Classic's below (classic_light_boot)
    CONFIG['THEME']=str(classic)
    for builder in (0x4caa14, 0x4c62ec, 0x4d3c2c, 0x4d5fe0, 'display'):  # language, Date and Time, System settings, Wi-Fi, Display
        m,view=settings(builder); items=[i for i in m.nodes[view]['children'] if m.nodes[i]['visible']]
        before=tree(m,view); assert lay(m,view)==0 and m.layouts==1
        assert m.get(m.get(view+O['W_PARENT'])+O['W_Y'])==(0 if classic else SET['TOP'])
        assert [wbox(m,i)[1] for i in items]==[SET['ROW']*k for k in range(len(items))], builder  # 78px items too
        assert all(wbox(m,i)[3]==SET['ROW'] for i in items)
        for item in items: check_row(m,item,0); check_row(m,item,SET['ROWS']-1)
        after=tree(m,view); assert after!=before
        assert lay(m,view)==0 and tree(m,view)==after, builder  # a later layout changes nothing
        passed()
# However often Theme flips between Minimal and Modern (picking the current one does nothing), the
# first three rows stay together, cached pages take the new inset and the wheel and a tap reach Accent.
CONFIG.clear(); m,view=settings('display',sub=1); items=m.nodes[view]['children']; theme,light,accent=items[:3]
button=lambda i: m.nodes[i]['children'][0]
cached=m.node('list_view'); library=m.node('list_view')
m.word(cached+O['LIST_DEFAULT_ITEM_HEIGHT'],SET['ROW']); m.word(cached+O['ROW_HEIGHT'],0); m.word(cached+O['W_Y'],SET['TOP'])
m.word(library+O['W_Y'],0); m.word(library+O['LIST_DEFAULT_ITEM_HEIGHT'],72)
previous=m.node('window','sysset_page',[cached,library]); m.nodes[m.wm]['children'].insert(0,previous)
for classic in (0,2,0,2,0,2):  # each a Theme pick, from Minimal: no restart
    assert m.call(address=payload_syms['theme_pick'],args=(classic,0,0,0),gap=0)==0
    assert m.get(cached+O['W_Y'])==(0 if classic else SET['TOP'])  # cached page, before any layout
    assert m.get(m.get(view+O['W_PARENT'])+O['W_Y'])==(0 if classic else SET['TOP'])
    assert m.get(library+O['W_Y'])==0
    assert lay(m,view)==0 and m.nodes[view]['children'][:3]==[theme,light,accent] and m.nodes[accent].get('visible',1)==1
    assert m.get(m.get(view+O['W_PARENT'])+O['W_Y'])==(0 if classic else SET['TOP'])
    shown=[i for i in items if m.nodes[i]['visible']]; after=shown[shown.index(theme)+2]
    assert after==accent
    assert [wbox(m,i)[1] for i in shown]==[SET['ROW']*k for k in range(len(shown))]
    for i in shown: check_row(m,i,0)
    m.paint(view)
    for _ in range(m.selected(view)): m.call(O['KEY_PREV'])  # to the top and no further: one more carries over to the last row
    for _ in range(shown.index(after)): m.call()
    m.paint(view); assert m.selected(view)==shown.index(after)
    assert m.confirm()==11 and m.dispatched()[0][1]==button(after)
    m.click(button(shown[1])); m.click(button(after)); assert m.selected(view)==shown.index(after)
passed()
# A list whose default_item_height is not SET_ROW (local pages, Home) keeps its rows as built.
m,view=settings(0x4d3c2c,default=72); before=tree(m,view); lay(m,view); after=tree(m,view)
assert [r[1] for r in after]==[r[1] for r in before] and all(r[0][3]==72 for r in after); passed()
# Classic's settings rows: 32 px from the list's top (its list is found by the set's row), 40 px icons hidden,
# the text where a row without an icon starts; a SET0 68 px list is not a Classic settings list.
for builder in (0x4caa14, 0x4d3c2c, 'display'):  # language, System settings, Display
    CONFIG.clear(); m,view=settings(builder,default=32,boot=classic_light_boot); items=[i for i in m.nodes[view]['children'] if m.nodes[i]['visible']]
    assert lay(m,view)==0 and m.get(m.get(view+O['W_PARENT'])+O['W_Y'])==0
    assert [wbox(m,i)[1] for i in items]==[32*k for k in range(len(items))] and {wbox(m,i)[3] for i in items}=={32},builder
    for i in items:
        for c in m.nodes[m.nodes[i]['children'][0]]['children']:
            x,y,w_,h=wbox(m,c)
            if m.nodes[c]['type']=='image' and w_==O['SET_STOCK_ICON']: assert not m.nodes[c]['visible'],builder
            elif m.nodes[c]['type']=='hscroll_label' and m.nodes[c]['name']!='_setting_value': assert x==SET['TEXT_X'] and 0<=y and y+h<=32,(builder,x,y,h)
passed()
# No settings label the payload builds is cut off (docs/internals.md#settings-labels): in every theme, each row's text, Classic's
# value too, fits its laid-out box, a value row at each value a Centre steps it to (Sort at each of coverflow.c's names) and a
# slider's row at its widest. AWTK draws each glyph's stb advance, ascent - descent scaled to the size and rounded, no kerning;
# the box less hscroll_label's 2 px each side. A string key's text is stock's translation. Network Update and Lock Screen get
# stock's rows as its page built them. ponytail: pages built elsewhere aren't run (internals lists them).
FACES={}
def text_room(face,px,text,w):  # px text needs beyond a w px box
    f=FACES.get(face) or FACES.setdefault(face,TTFont(B/f'{face}.ttf',lazy=True)); cmap=f.getBestCmap(); scale=px/(f['hhea'].ascent-f['hhea'].descent)
    return sum(int(f['hmtx'][cmap[ord(ch)]][0]*scale+0.5) for ch in text)+4-w
def label_room(m,c,text=None):  # px its text needs beyond its box
    n=m.nodes[c]; face=n.get('style:normal:font_name','default'); px=n.get('style:normal:font_size') or int(re.search(r'(\d+)[lcr]$',n['style'])[1])
    return text_room(face,px,text or n['text'],wbox(m,c)[2])
stock_page=lambda name: lambda k: k.handlers.__setitem__(int(manifest['patch_symbols'][f'stock_{name}_trampoline'],16),'stock_'+name)
SORTS=re.findall(r'"(Sort: [^"]+)"',re.search(r'sort_names\[\] = \{([^}]*)',(ROOT/'patch/coverflow.c').read_text())[1]); assert len(SORTS)==7,SORTS
playset=HOOKS['playset_playset_page_init'][0]
for boot,row in ((lambda k:k.config.update(THEME='0'),SET['ROW']),(lambda k:k.config.update(THEME='2'),SET['ROW']),(classic_light_boot,32)):
    groups=(0,1,2,3,5,8,DISPLAY_HOME,DISPLAY_STATUS,DISPLAY_PLAYING,DISPLAY_CHARGING,DISPLAY_TAGS)
    for builder,sub,more,rows in ([('display',s,None,0) for s in groups]+
                                  [(playset,s,None,0) for s in range(PLAY_LIBRARY+1)]+
                                  [(HOOKS['systemset_sysset_page_init'][0],0,None,0),
                                  (HOOKS['systemset_powermanager_page_init'][0],0,stock_page('power'),0),
                                  (HOOKS['btmenu_rows'][0],0,lambda k:(stock_page('btrows')(k),k.byte(syms['g_bluetoothflag'],1)),5),
                                  (HOOKS['systemset_fwupdate_page_init'][0],0,stock_page('fwupdate'),2),(HOOKS['screensaver_rows'][0],0,stock_page('saverrows'),2),
                                  (HOOKS['screensaver_rows'][0],0,lambda k:(stock_page('saverrows')(k),k.config.update(LOCKLAYOUT='1')),2)]):  # At a Glance's rows
        CONFIG.clear(); CONFIG.update(WHEELSENSITIVITY='200',RESUMEMIN='120',XFADE='1',XFADESEC='15',LIGHT='2',NPCENTRED='1',CLASSIC_NP='1')
        if builder==playset and sub==PLAY_CHANNELS: CONFIG.update(STEREOWIDTH='10',CROSSFEED='1',SURROUND='2')
        if builder==playset and sub==PLAY_DSE: CONFIG.update(SURROUND='1',DSECONTRAST='2')
        m,view=settings(builder,default=row,sub=sub,boot=lambda k:(boot(k),k.byte(syms['g_keytone_flag'],1),
                                      builder==playset and k.word(payload_syms['playset_sub'],sub),more and more(k)))
        if builder==playset and sub in (PLAY_CHANNELS,PLAY_DSE): m.word(payload_syms['peq_chained'],1)  # width is already playing
        if rows: stock_rows(m,view,rows); assert m.call(address=builder,args=(m.top,5,0,0),gap=0,count=5_000_000)==0
        lay(m,view); assert m.nodes[view]['children'],builder
        if m.config.get('LOCKLAYOUT')=='1': assert any(m.nodes[c].get('text')=='Wheel Unlocks' for c in m.nodes),'At a Glance rows built'
        if builder==playset and sub==PLAY_DSE:
            contrast=m.nodes[view]['children'][5]
            assert m.nodes[contrast]['visible'] and row_text(m,contrast)=='Spectral Contrast: Presence only'
        for r in m.nodes[view]['children']:
            b=m.nodes[r]['children'][0]; f,ctx=m.nodes[b].get('click',(0,0)); seen=[]
            while m.nodes[r].get('visible',1):  # a value row: Centre until its text comes round; a switch, a chevron or stock's row stays
                labels=list(row_labels(m,r)); texts=[m.nodes[c]['text'] for c in labels]
                if texts in seen: break
                seen.append(texts)
                for c in labels:
                    word=m.nodes[c]['text']
                    for text in SORTS if word in SORTS else (en.get(word,word),):
                        assert label_room(m,c,text)<=0,(builder,sub,text,label_room(m,c,text))
                if f<BASE or not texts or any(k.get('image')=='list_into' or k.get('name')=='_setting_switch' or k.get('name')=='_setting_value' and k.get('text') in ('On','Off')
                                              for k in (m.nodes[k] for k in m.nodes[b]['children'])): break
                assert m.call(address=f,args=(ctx,m.event,0,0),gap=0)==0
        if builder==HOOKS['btmenu_rows'][0]:  # the switch, Options and Scan now
            _,options,_=m.nodes[view]['children']
            f,sub=m.nodes[m.nodes[options]['children'][0]]['click']
            assert f==payload_syms['display_open']
            # Run stock's Quality builder and measure the English title and codec in their own boxes.
            def quality_boot(k):
                boot(k)
                k.handlers.pop(syms['btmenu_setting_row_build'])
                k.byte(syms['g_btcoding'],2)
            m,view=settings('display',default=row,sub=sub,boot=quality_boot)
            lay(m,view)
            quality,*prefs=m.nodes[view]['children']
            button=m.nodes[quality]['children'][0]
            title,detail=[c for c in m.nodes[button]['children'] if m.nodes[c]['type']=='hscroll_label']
            for c,text in ((title,'Quality'),(detail,'LDAC Connection (auto)')):
                assert m.nodes[c]['visible'] and en[m.nodes[c]['text']]==text and label_room(m,c,text)<=0,(row,text,wbox(m,c))
            _,ty,_,th=wbox(m,title); _,dy,_,dh=wbox(m,detail)
            assert 0<=ty and ty+th<=dy and dy+dh<=wbox(m,quality)[3],(row,ty,th,dy,dh)
            labels=[c for pref in prefs for c in row_labels(m,pref)]
            assert len(labels)>=4 and all(label_room(m,c)<=0 for c in labels)
CONFIG.clear()
# Setup's Tips rows (setup.c's tips), which only the device builds, fit in every theme as label_room measures: page_row_detail's
# caption in the theme's tall face at its px (the 20 px style's where it sets none), the line under it in its meta face at
# its px or 16, each in the row's 375 - 2 * page_x box.
TIPS_TEXT=re.findall(r'N_\("([^"]+)"\),\s*N_\("([^"]+)"\)',re.search(r'tips\[\]\[2\] = \{(.*?)\n\};',(ROOT/'patch/setup.c').read_text(),re.S)[1])
assert len(TIPS_TEXT)==14,TIPS_TEXT
for tip_theme in theme_builtins():
    for tip,role,px in [(c,'ROLE_TALL',20) for c,_ in TIPS_TEXT]+[(d,'ROLE_META',16) for _,d in TIPS_TEXT]:
        tip_face=('default','bold','classic-light')[tip_theme[f'font[{role}]']]  # theme_fonts.c font_faces
        assert text_room(tip_face,tip_theme[f'font_px[{role}]'] or px,tip,375-2*tip_theme['page_x'])<=0,(tip_theme['name'],tip)
passed()
CONFIG.clear(); m,view=settings(0x4d3c2c,boot=classic_light_boot); before=tree(m,view); lay(m,view)
after=tree(m,view); assert [r[1] for r in after]==[r[1] for r in before] and all(r[0][3]==SET['ROW'] for r in after); passed()  # rows as built, stacked at the list's 68
# A 78px item some other builder made (no stock settings button) keeps its height and children.
m,view=settings(0x4d3c2c); odd=m.node('list_item'); other=m.node('button')
m.nodes[odd]['children']=[other]; m.word(odd+O['W_H'],78); m.word(odd+O['W_W'],0)
for k,v in (('W_X',8),('W_Y',0),('W_W',359),('W_H',70)): m.word(other+O[k],v)
m.nodes[view]['children'].append(odd); lay(m,view)
assert wbox(m,odd)[3]==78 and wbox(m,other)==(8,0,359,70); passed()
# The wheel walks the laid-out rows, the bar spans the whole 68px row, the list
# scrolls to keep the row in view, and Centre and a tap reach the same button.
m,view=settings(0x4d3c2c); lay(m,view); items=m.nodes[view]['children']
buttons=[m.nodes[i]['children'][0] for i in items]
m.paint(view); assert m.selected(view)==0
for k in range(1,len(items)):
    m.call(); m.paint(view); i=k; assert m.selected(view)==i
    y=wbox(m,items[i])[1]-signed(m.get(view+O['SCROLL_Y']))
    assert 0<=y and y+SET['ROW']<=SET['ROWS']*SET['ROW'], (k,y)
    assert not m.bands and m.sel()[2:]==(375,SET['ROW'])
assert m.confirm()==11 and m.dispatched()[0][1]==buttons[-1]; passed()
m.click(buttons[2]); assert m.selected(view)==2
# Playback wraps up to Library & Folders. System skips the hidden Language and retired stock rows.
m,view=settings(playset); lay(m,view); m.paint(view)
m.call(O['KEY_PREV']); m.call(O['KEY_PREV'],gap=O['EDGE_PAUSE_MS'])
library=m.nodes[m.nodes[view]['children'][-1]]['children'][0]
assert m.selected(view)==9 and m.nodes[library]['click']==(payload_syms['playset_open'],PLAY_LIBRARY)
assert m.confirm()==11 and m.dispatched()[0][1]==library
m,view=settings(HOOKS['systemset_sysset_page_init'][0]); lay(m,view); m.paint(view)
buttons=[m.nodes[r]['children'][0] for r in m.nodes[view]['children']]
m.click(buttons[3]); assert m.selected(view)==3
for _ in range(4): m.call()
assert m.selected(view)==7 and m.confirm()==11 and m.dispatched()[0][1]==buttons[8]
m.call(); m.call()
assert m.selected(view)==9 and m.confirm()==11 and m.dispatched()[0][1]==buttons[10]
passed()

# The payload's own accent drawing follows the preset, live: the bar, Now Playing's fill and
# the fill a scrub restores.
m,view,rows=display({'ACCENT':'2'}); m.paint(view)
assert not m.bands and m.rounded[-1]['color']==color_t(0xeeeeec); passed()
# Classic's band: Tidal's first stop, then Champagne's after a click on Accent (the row after Light Mode).
CL_SEL=lambda i: color_t(theme_builtins()[1]['schemes'][i]['sel'][0][1])
m,view,rows=display({'CLASSIC_LIGHT_ACCENT':'2'},setup=classic_light); m.paint(view)
assert CL_SEL(2) in [b[4] for b in m.bands]; passed()
pick_accent(3); m.paint(view); assert CL_SEL(3) in [b[4] for b in m.bands] and CL_SEL(2) not in [b[4] for b in m.bands]; passed()
# Appearance follows the active theme. Only Classic adds Row Art. An unknown theme falls back to Minimal.
m,view,rows=display({'THEME':'1','CLASSIC_LIGHT_ACCENT':'7'})
assert [row_text(m,r) for r in rows][:3]==['Theme: Classic','Light Mode: Off','Accent: Classic Blue']
for config,name,accent in (({'THEME':'2','ACCENT':'7'},'Modern','Graphite'),({'THEME':'9'},'Minimal','Ivory')):
    m,view,rows=display(config)
    assert [row_text(m,r) for r in rows]==['Theme: '+name,'Light Mode: Off','Accent: '+accent,'Rounded Corners',
                                        'Home Screen','Status Bar','Now Playing','Blur','Popup Blur','Reduce Motion','Show Both Ends']
passed()
# Classic's stops painter: a 52 px selected row is the #94c7de top line, Classic Blue's six stops over the
# 50 rows below it and the #004184 edge on its last, full width and square, its colours final
# (unflipped), within the 100,000-instruction cap of one paint hook.
NB=((0,0x08a6e7),(17,0x009ade),(38,0x008ade),(58,0x007dde),(79,0x006dd6),(100,0x0065d6)); NB_TOP=0x94c7de
sk=classic_light_on(Machine()); sw,ses=sk.page_list(5,height=260,extent=1000)
for i,e in enumerate(ses): sk.word(e+O['W_Y'],52*i); sk.word(e+O['W_H'],52)
count=[0]; counter=sk.u.hook_add(UC_HOOK_CODE,lambda *a: count.__setitem__(0,count[0]+1))
sk.call(address=HOOKS['widget_on_paint_background'][0],args=(sw,sk.canvas,0,0)); sk.u.hook_del(counter)
y0=sk.bands[0][1]
# the row taller than the set's pitch has its own row 1 and ends on its own two rows, offsets 50 and 51 (the stops fill between)
sk_rows={}  # the band over the whole row: the four lines draw over it, last
for b in sk.bands: sk_rows[b[1]-y0]=b[4]
assert [sk_rows[j] for j in range(52)]==[color_t(NB_TOP),color_t(0x27ade5)]+[color_t(stops_row(NB,j,52)) for j in range(2,50)]+[color_t(0x004aa3),color_t(0x688db3)]
assert sorted(sk_rows)==list(range(52)) and {(b[0],b[2],b[3]) for b in sk.bands}=={(0,sk.get(sw+O['W_W']),1)}
assert count[0]<100000,count[0]
cost_line('classic selection row',count[0])
print(f'Classic selection on a 52 px row: {count[0]} instructions'); passed()
# Songs' action bar under Classic: what stock builds in it (it does again on a refresh) takes the plain row's shape: the label at
# the list's text x in the row's font, Play All's image a hit area over the left with no icon, Sort's the three bars right. Both
# stay stock's own widgets, their handlers kept. Classic's page keeps stock's.
am=classic_light_on(Machine()); al,ap,asort,abar=action_page(am)
boxof=lambda w: tuple(am.get(w+O[k]) for k in ('W_X','W_Y','W_W','W_H'))
assert boxof(al)==(20,0,280,32) and boxof(ap)==(0,0,300,32) and boxof(asort)==(301,0,48,32)
assert am.nodes[asort]['image']=='classic_light_sort_bars' and am.nodes[al]['style:normal:font_name']=='classic-light' and am.nodes[al]['style:normal:font_size']==27
am.calls=[]; am.call(address=HOOKS['widget_on_paint_background'][0],args=(abar,am.canvas,0,0),gap=0); assert not [c for c in am.calls if c[0]=='widget_move_resize'],am.calls  # shaped once
am.word(al+O['W_H'],50); am.call(address=HOOKS['widget_on_paint_background'][0],args=(abar,am.canvas,0,0),gap=0); assert boxof(al)==(20,0,280,32)  # stock's refresh: again
am=classic_light_on(Machine()); al,ap,asort,abar=action_page(am,sorts=False)
assert boxof(al)==(20,0,280,32) and boxof(ap)==(0,0,300,32); passed()  # Recently Added's has no Sort
# The separators, final colours in each half. A Songs row's 3 px at offsets 49 to 51, across the list, none on the selected
# row, under the paint hook's cap. Albums' rows have none, nor do Classic's. Play All's row has them at offsets 25 to 27.
for light in ('1','0'):
    m,w=song_list(lambda k:(k.config.update(LIGHT=light),classic_light_on(k)))
    y0=m.bands[0][1]; lines=m.bands[56:]  # the band's first: 52 rows and its 4 lines
    assert [(b[1]-y0,b[4]) for b in lines]==[(52*i+49+j,color_t(SEP[light][j])) for i in range(1,7) for j in range(3)],light
    assert {(b[0],b[2],b[3]) for b in lines}=={(0,375,1)}
    count=[0]; counter=m.u.hook_add(UC_HOOK_CODE,lambda *a: count.__setitem__(0,count[0]+1))
    m.call(address=HOOKS['widget_on_paint_background'][0],args=(w,m.canvas,0,0),gap=0); m.u.hook_del(counter)
    assert count[0]<100000,count[0]
    cost_line(f'classic songs band light={light}',count[0])
print(f'Classic Songs band and separators: {count[0]} instructions')
assert not sep_bands(song_list(classic_light_on,address=0x4a6a80)[0]),'Albums'
assert not sep_bands(song_list(lambda k:k.config.update(THEME='1'))[0]),'Classic'
for light in ('1','0'):
    am=Machine(); am.config['LIGHT']=light; classic_light_on(am); al,ap,asort,abar=action_page(am); aview=am.top and am.nodes[am.top]['children'][0]
    am.word(aview+O['W_W'],375); am.bands=[]; am.call(address=HOOKS['widget_on_paint_background'][0],args=(aview,am.canvas,0,0),gap=0)
    assert [(b[1],b[2],b[3],b[4]) for b in am.bands]==[(25+j,375,1,color_t(SEP[light][j])) for j in range(3)],(light,am.bands)
am=Machine(); am.config['THEME']='1'; aview=am.node('view','view_navbar_allplay'); am.bands=[]; am.call(address=HOOKS['widget_on_paint_background'][0],args=(aview,am.canvas,0,0),gap=0); assert not am.bands
passed()
# Classic's lists take the whole window, so rows draw down to the glass, but the selection's scroll stops where the set's
# list_end says (256: below it the glass hides a row's text): the wheel's last row ends there, past stock's own end.
# A list lower in its window (Songs under Play All) stops at the same screen row. Under other themes, stock's end.
for lthm,ly,lend in (('1',0,672-256),('1',32,672-224),('0',0,672-294),('2',0,672-294)):
    lm=Machine(); lm.config.update(THEME=lthm)
    if lthm=='1': classic_light_on(lm)
    lw,les=lm.page_list(14,height=294-ly,extent=672,name='playlist_page'); window(lm,'playlist_page',lw); lm.word(lw+O['W_Y'],ly); lm.paint(lw)
    tops=[]
    for _ in range(16):
        lm.call(); lm.paint(lw); tops.append(lm.get(lw+O['SCROLL_Y']))
    if lthm!='1': lend=672-294+ly
    assert max(tops)==lend,(lthm,ly,max(tops),lend)
passed()
# Classic's bar names a payload page by its 48 px caption, the first in any of the window's children (Games' list follows its empty
# sheet). An app's page rebuilds its caption under the live window; the bar's new text is forced on to the panel just after the paint
# that wrote it (an invalidate in that paint is lost and the bar then redraws only the clock's rect).
tm=classic_light_on(Machine()); tl=tm.node('hscroll_label','title',text='Games'); tm.word(tl+O['W_H'],48)
tsheet=tm.node('view','sheet'); tlist=tm.node('view','list',[tl]); tm.top=tm.node('window','games_page',[tsheet,tlist]); tm.word(tm.top+O['W_PARENT'],tm.wm)
tbar_label=tm.node('hscroll_label','label_title'); tbar=classic_light_bar(tm,tbar_label)
tpaint=lambda: (tm.call(address=HOOKS['widget_on_paint_background'][0],args=(tbar,tm.canvas,0,0),gap=0),tm.nodes[tbar_label].get('text'))[1]
tdue=payload_syms['title_due']; tforced=lambda: ('widget_invalidate_force',tbar_label) in [c[:2] for c in tm.calls]
tadded=lambda: [x[:2] for x in tm.calls if x[:2]==('timer_add',tdue)]
assert tpaint()=='Games' and tadded() and not tforced(); tm.advance(1,clear=True); assert tforced()
assert tpaint()=='Games' and not tadded()  # no change, none forced
tm.nodes[tl]['text']='Renamed'; assert tpaint()=='Renamed' and tadded(); tm.advance(1,clear=True); assert tforced(); passed()
# Time in Title under Classic: the bar names the page in its own label either way. On, the clock keeps its label, off it makes way
# for the title (stock's bar would have two names), and comes back on a page with no title, in its own face.
ttm,ttc,show=tt_bar('1')
assert show(ttm.node('window','playing_page'))==('Now Playing','6:14') and show(ttm.node('window','bare_page'))==('','6:14'); passed()
ttm,ttc,show=tt_bar('0'); clock=show(ttm.node('window','bare_page'))
assert clock==('','6:14') and show(ttm.node('window','playing_page'))==('Now Playing','')
ttm.clock=(18,15); ttm.advance(61000); assert ttm.nodes[ttc]['text']==''  # the clock's minute stays out of it
assert show(ttm.node('window','bare_page'))==('','6:15')
assert not any(k.endswith('font_name') for k in ttm.nodes[ttc]); passed()
# Off, Home keeps its title whether or not music plays: the clock stays out, with no flip as music starts or stops.
hm=Machine(); hm.config['TIMETITLE']='0'; classic_light_on(hm); hm.clock_minutes=True; hm.handlers.pop(syms['mclGetPlayStatus'],None)
htt,hcl=hm.node('hscroll_label','label_title'),hm.node('hscroll_label','label_clock')
hbar=classic_light_bar(hm,htt,hcl,hm.node('image','img_state',visible=0))
hhome=hm.node('window','home_page'); hm.top=hhome; hm.word(hhome+O['W_PARENT'],hm.wm)
for status in (0,2,0):
    hm.word(0xa55cc4,status)
    for _ in range(2): hm.call(address=HOOKS['widget_on_paint_background'][0],args=(hbar,hm.canvas,0,0),gap=0); hm.advance(1)
    assert (hm.nodes[htt].get('text'),hm.nodes[htt].get('visible',1),hm.nodes[hcl].get('text'))==('Q2 Pod',1,''),status
passed()
# ... and with Show Wordmark off too, its title empty: no clock on Home, nor under a pop-up over it; an untitled page has it.
hm=Machine(); hm.config['TIMETITLE']='0'; hm.config['SHOWQ2POD']='0'; classic_light_on(hm); hm.clock_minutes=True
htt,hcl=hm.node('hscroll_label','label_title'),hm.node('hscroll_label','label_clock'); hbar=classic_light_bar(hm,htt,hcl)
def hshow(win):
    hm.top=win; hm.word(win+O['W_PARENT'],hm.wm)
    for _ in range(2): hm.call(address=HOOKS['widget_on_paint_background'][0],args=(hbar,hm.canvas,0,0),gap=0); hm.advance(1)
    return hm.nodes[htt].get('text',''),hm.nodes[hcl].get('text')
assert hshow(hm.node('window','bare_page'))==('','6:14') and hshow(hm.node('window','home_page'))==('','')
assert hshow(hm.node('dialog','confirminfo_dialog'))==('','') and hshow(hm.node('window','bare_page'))==('','6:14'); passed()
# Off, the title takes the clock's room up to EQ's box (view_right's x plus its own, 222), and its own width back on a page
# with no title; on, it keeps its own.
for wtt,wwide in (('0',222-54),('1',98)):
    wm=Machine(); wm.config['TIMETITLE']=wtt; classic_light_on(wm); wm.clock_minutes=True
    wt,wc,weq=wm.node('hscroll_label','label_title'),wm.node('hscroll_label','label_clock'),wm.node('label','label_eq'); wr=wm.node('view','view_right',[weq])
    for n,x,w in ((wt,54,98),(wr,200,115),(weq,22,28)): wm.word(n+O['W_X'],x); wm.word(n+O['W_W'],w)
    wm.word(weq+O['W_PARENT'],wr); wb=classic_light_bar(wm,wt,wc,wr)
    def wshow(win):
        wm.top=win; wm.word(win+O['W_PARENT'],wm.wm)
        wm.call(address=HOOKS['widget_on_paint_background'][0],args=(wb,wm.canvas,0,0),gap=0); wm.advance(1)
        return wm.get(wt+O['W_W'])
    wgot=wshow(wm.node('window','playing_page')),wshow(wm.node('window','bare_page')); assert wgot==(wwide,98),(wtt,wgot)
passed()
# Classic (list.art.placeholder 38): stock's 52 px grey tiles (Folder view's folder and song) are drawn 38 px in their
# middle, the rest clear; a cover keeps the row's size, and another list_ image is left alone.
fm=classic_light_on(Machine()); fm.handlers[tramp['image']]='stock_image'
def ftile(name):
    bm=fm.alloc(0x60); data=fm.alloc(4*52*52)
    fm.word(bm,52); fm.word(bm+4,52); fm.word(bm+8,4*52); fm.u.mem_write(bm+0xe,struct.pack('<H',3)); fm.word(bm+0x14,data)
    fm.u.mem_write(data,(bytes([0,0,255,255])+bytes([0x80,0x80,0x80,255])*51)*52)  # column 0 red (BGRA): scaled, it lands at 7
    fm.call(address=HOOKS['image_manager_add'][0],args=(0x1000500,fm.string(name),bm,0),gap=0,count=20_000_000)
    raw=bytes(fm.u.mem_read(data,4*52*52)); return lambda x,y,c=3: raw[4*(52*y+x)+c]
for fname in ('list_folder','list_song'):
    fa=ftile(fname); assert [fa(x,26) for x in (6,7,44,45)]==[0,255,255,0] and [fa(26,y) for y in (6,7,44,45)]==[0,255,255,0],fname
    assert fa(7,26,2)>0xf0 and fa(7,26,0)<0x10 and fa(8,26,2)<0xa0,fname  # the red column, the tile's edge
for fname in ('file:///mnt/mmc/.downpic/fd1.jpg','list_tf','list_album'): fa=ftile(fname); assert fa(0,0)==fa(51,26)==255,fname
passed()
# With no row to select the wheel scrolls the view itself, to its own end, not list_end's 42 px past it.
for lthm,lend in (('1',672-294),('0',672-294),('2',672-294)):
    lm=Machine(); lm.config.update(THEME=lthm)
    if lthm=='1': classic_light_on(lm)
    lw,les=lm.page_list(14,height=294,extent=672,name='playlist_page'); window(lm,'playlist_page',lw); lm.nodes[lw]['children']=[]; lm.paint(lw)
    tops=[]
    for _ in range(40):
        lm.call(); lm.paint(lw); tops.append(lm.get(lw+O['SCROLL_Y']))
    assert max(tops)==lend,(lthm,max(tops),lend)
passed()
# Classic's thumbnails are square by default and round under Rounded Corners.
for theme_,rounded in (('1','0'),('1','1'),('0','1'),('2','1')):
    m=Machine(); m.config.update(THEME=theme_,ROUNDED=rounded); m.handlers[tramp['image']]='stock_image'
    if theme_=='1': classic_light_on(m)
    w,h,stride=52,52,208; bm=m.alloc(0x60); data=m.alloc(stride*h)
    m.word(bm,w); m.word(bm+4,h); m.word(bm+8,stride); m.u.mem_write(bm+0xc,struct.pack('<HH',3,1)); m.word(bm+0x14,data)
    m.u.mem_write(data,bytes(bytearray([47,47,47,255]*(w*h))))
    m.call(address=HOOKS['image_manager_add'][0],args=(0x1000500,m.string('file:///mnt/mmc/.sldp/album0.jpg'),bm,0),gap=0)
    assert bytes(m.u.mem_read(data,4))[3]==(255 if rounded=='0' else 0),theme_
passed()
# Text on the band is sel_text, white, whatever the row's own ink.
sk=Machine(); classic_light(sk); sw,srows=sk.page_list(3); slabels=[]
for row in srows:
    l=sk.node('hscroll_label'); sk.nodes[row]['children'].append(l); sk.word(l+O['W_PARENT'],row); slabels.append(l)
begin(sk,sw); begin(sk,srows[0]); begin(sk,slabels[0])
assert style_color(sk,0xffaaaaaa)[1]==0xffffffff and style_color(sk,0x80000000)[1]==0x80ffffff
end(sk,slabels[0]); end(sk,srows[0]); end(sk,sw); passed()
# A row's second line: the theme's muted grey off the band, the light half's #6b6d6b on
# white, the dark half's its flip on black. On the band it is sel_text's white, in both halves.
for mlight,mwant in (('1',0xff6b6d6b),('0',0xff949294)):
    sk=Machine(); sk.config['LIGHT']=mlight; classic_light(sk); sw,srows=sk.page_list(3); slabels=[]
    for row in srows:
        l=sk.node('hscroll_label'); sk.nodes[row]['children'].append(l); sk.word(l+O['W_PARENT'],row); slabels.append(l)
    begin(sk,sw); begin(sk,srows[1]); begin(sk,slabels[1]); assert style_color(sk,0xffaaaaaa)[1]==mwant,mlight
    end(sk,slabels[1]); end(sk,srows[1]); begin(sk,srows[0]); begin(sk,slabels[0]); assert style_color(sk,0xffaaaaaa)[1]==0xffffffff,mlight
    end(sk,slabels[0]); end(sk,srows[0]); end(sk,sw)
passed()
# Classic's halves. With ROUNDED=1 the band is a pill. NPCENTRED left by Modern still opens
# Left in Classic until the owner chooses Centred in CLASSIC_NP. LIGHT=0 is
# its dark half (no flip: stock's black and white), LIGHT=1 its light half on #ffffff and #000000, each
# its own scheme row. Modern, booted on the same keys, takes all three. Minimal and Modern keep one
# row for both halves: their Light Mode is the run-time flip.
def np_loaded(k):
    k.handlers[int(manifest['patch_symbols']['stock_ui_load_trampoline'],16)]='stock_ui_load'
    k.call(address=load,args=(k.string('playing_page'),0,0,0),gap=0)
    return [k.text(c[1]) for c in k.calls if c[0]=='stock_ui_load']
def lit(k): return k.call(address=payload_syms['ipod_light'],args=(0,0,0,0),gap=0)
hidden=dict(LIGHT='0',ROUNDED='1',NPCENTRED='1')
nk=Machine(); classic_light(nk); nk.config.update(hidden)
assert lit(nk)==0 and style_color(nk,0xff000000,'bg_color')[1]==0xff000000 and style_color(nk,0xffffffff)[1]==0xffffffff
nw,_=nk.page_list(5,extent=1000); nk.paint(nw); inset=O['SEL_INSET']
assert [(c['rect'],c['radius']) for c in nk.rounded]==[((inset,0,240-2*inset,48),24)] and np_loaded(nk)==['playing_page']
nl=Machine(); classic_light(nl); nl.config.update(hidden,LIGHT='1',CLASSIC_NP='1')
assert lit(nl)==1 and half_of(nl)!=half_of(nk)
assert np_loaded(nl)==['playing_page_stock']
assert style_color(nl,0xff000000,'bg_color')[1]==0xffffffff and style_color(nl,0xffffffff)[1]==0xff000000
# the image hook's glyph pass takes the half's ink: a white glyph turns black in the light half, stays white in the dark
assert light_image({'LIGHT':'1'},'scover_wait0',False,prep=classic_light)[:4]==bytes([0,0,0,0xff])
assert light_image({'LIGHT':'0'},'scover_wait0',False,prep=classic_light)[:4]==bytes([0xff]*4)
ck=Machine(); ck.config.update(THEME='2',**hidden)
assert ck.call(address=payload_syms['ipod_light'],args=(0,0,0,0),gap=0)==0 and np_loaded(ck)==['playing_page_stock']
cw,_=ck.page_list(5,extent=1000); ck.paint(cw); assert min(b[0] for b in ck.bands)==O['SEL_INSET']  # Rounded: the pill
for th in ('0','2'):  # Minimal and Modern: the same row in both halves
    rows=[]
    for light in '01':
        k=Machine(); k.config.update(THEME=th,LIGHT=light); rows.append(half_of(k))
    assert rows[0]==rows[1],th
lk=Machine(); lk.config.update(THEME='2',LIGHT='1'); assert style_color(lk,0xff000000,'bg_color')[1]==color_t(0xf4f4f4)
passed()
# Light Mode's Auto under Classic: by day (the mock's 18:14) the light half; when the clock's minute crosses
# 19:00 (clock_due, as the Light Mode Auto case drives it) the images drop once and the dark half draws.
au=Machine(); au.config['LIGHT']='2'; classic_light(au); day=half_of(au)
assert lit(au)==1 and style_color(au,0xff000000,'bg_color')[1]==0xffffffff
au.clock=(19,0); au.calls=[]; au.call(address=payload_syms['clock_due'],args=(0,0,0,0),gap=0,clear=False)
assert [c[:2] for c in au.calls if c[0]=='image_manager_unload_all']==[('image_manager_unload_all',0x1000500)]
assert lit(au)==0 and half_of(au)!=day and style_color(au,0xff000000,'bg_color')[1]==0xff000000; passed()
# A one-mode scheme ignores Light Mode: Classic's scheme patched to SCHEME_LIGHT (scheme_t.mode, SCHEME_MODE_OFF,
# read from the dark row) draws its light row under LIGHT=0, and SCHEME_DARK its dark row under LIGHT=1.
probe=Machine(); probe.config['LIGHT']='0'; classic_light(probe); dark_row=half_of(probe)
probe=Machine(); classic_light(probe); light_row=half_of(probe)
for mode,stored,want in ((1,'0',light_row),(2,'1',dark_row)):
    om=Machine(); om.config['LIGHT']=stored; classic_light(om); om.u.mem_write(dark_row+SCHEME_MODE_OFF,bytes([mode]))
    assert lit(om)==(mode==1) and half_of(om)==want,mode
passed()
# THEME=1: its Appearance is Theme and Classic's own options.
m,view,rows=display({'THEME':'1'},setup=classic_light)
assert [row_text(m,r) for r in rows]==['Theme: Classic','Light Mode: On','Accent: Classic Blue','Rounded Corners: Off',
                                    'Home Screen','Status Bar','Now Playing','Blur: Off','Popup Blur: Off','Reduce Motion: Off','Show Both Ends: Off','Row Art: On']; passed()
# Classic's Accent is Classic Blue (its own row) by default and for a stored value
# Classic does not offer (Ivory, 7) or cannot read (15). The picker offers the shared colours,
# then Classic Blue, each band its own gloss: Classic Blue's stops, the others derived from their tones.
for stored,name in ((None,'Classic Blue'),('7','Classic Blue'),('15','Classic Blue'),('4','Cobalt')):
    m,view,rows=display({} if stored is None else {'CLASSIC_LIGHT_ACCENT':stored},setup=classic_light)
    assert row_text(m,rows[2])=='Accent: '+name,stored
m,view,rows=display({},setup=classic_light)
for value,name in ((0,'Graphite'),(1,'Crimson'),(2,'Tidal'),(3,'Champagne'),(4,'Cobalt'),(5,'Tangerine'),(12,'Burgundy'),(13,'Mountain Green'),(9,'Classic Blue')):
    pick_accent(value)
    assert [(c[1],m.text(c[3])) for c in m.calls if c[0]=='write_int_config']==[(value,'CLASSIC_LIGHT_ACCENT')] and row_text(m,rows[2])=='Accent: '+name
    a=ACCENTS[value][0]; m.paint(view)  # the first row: the top line, a pale accent's (Pink's) one rose line halfway to its edge
    top=NB_TOP if value==9 else mix(int(derive_gloss(ACCENTS[value])[-1][1][1:],16),int(turn(GLOSS_EDGE,a)[1:],16)) if pale_tone(a) else int(turn(GLOSS_TOP,a)[1:],16)
    assert m.bands[0][4]==color_t(top),(name,hex(m.bands[0][4]))
passed()
# Row Art is Classic's own option (assets/themes/classic-light/theme.xml: key ROWART, values Off and On, each naming
# the set it boots), drawn and cycled by the generic own-option row: the payload has no Row Art code. Its
# key is read 15th, after CLASSIC_LIGHT_ACCENT, on unless chosen; Centre writes the next value under the theme's
# key; the stored value picks the set the first system_bar boots: Off classic-light-text, On (or unreadable) classic-light.
m,view,rows=display({},setup=classic_light); art=m.nodes[view]['children'][-1]
assert [row_text(m,r) for r in rows]==['Theme: Classic','Light Mode: On','Accent: Classic Blue','Rounded Corners: Off',
                                    'Home Screen','Status Bar','Now Playing','Blur: Off','Popup Blur: Off','Reduce Motion: Off','Show Both Ends: Off','Row Art: On']
assert m.config_reads[15:22]==[('/mnt/data/config.ini','IPOD',k,v) for k,v in (('STATUSBAR','0'),('SHOWEQ','1'),('SHOWQ2POD','1'),('CLASSIC_LIGHT_ACCENT','9'),('HOMELIB','1'),('ROWPREVIEW','1'),('ROWART','1'))]
assert art_boot({})==art_boot({'ROWART':'1'})==art_boot({'ROWART':'2'})==['classic-light_system_bar']
assert art_boot({'ROWART':'0'})==['classic-light-text_system_bar']
passed()
# Battery under Classic takes Icon, Percent or Percent Inside (theme.xml's values, 9db418f7): the row cycles those three
# and writes the key as usual. A stored Icon + Percent reads as Percent Inside and stays stored; a key that is not
# stored reads as Icon. Minimal and Classic on the same build keep all four, whatever Classic's values say.
m,view,_=display({},setup=classic_light,sub=DISPLAY_STATUS); row=m.nodes[view]['children'][1]; f,ctx=m.handler(m.nodes[row]['children'][0],O['EVT_CLICK'])
assert row_text(m,row)=='Battery: Icon'
for value,name in ((1,'Percent'),(3,'Percent Inside'),(0,'Icon'),(1,'Percent')):
    m.calls=[]; assert m.call(address=f,args=(ctx,m.event,0,0),gap=0)==0
    assert [(c[1],m.text(c[3])) for c in m.calls if c[0]=='write_int_config']==[(value,'BATTERY')] and row_text(m,row)=='Battery: '+name
passed()
for stored in ('2',):
    m,view,_=display({'BATTERY':stored},setup=classic_light,sub=DISPLAY_STATUS); row=m.nodes[view]['children'][1]; f,ctx=m.handler(m.nodes[row]['children'][0],O['EVT_CLICK'])
    assert row_text(m,row)=='Battery: Percent Inside' and not [c for c in m.calls if c[0]=='write_int_config'] and m.config['BATTERY']==stored
    assert m.call(address=payload_syms['ipod_battery'],args=(0,0,0,0),gap=0)==3
    m.calls=[]; m.call(address=f,args=(ctx,m.event,0,0),gap=0)  # from what it reads as: on to Icon
    assert [(c[1],m.text(c[3])) for c in m.calls if c[0]=='write_int_config']==[(0,'BATTERY')] and row_text(m,row)=='Battery: Icon'
passed()
for t in ('0','2'):  # Minimal and Modern: every value is its own (Classic's Icon + Percent reads as Percent Inside, above)
    def on_t(k,t=t): classic_light(k); k.config['THEME']=t
    for stored,name in (('0','Icon'),('1','Percent'),('2','Icon + Percent'),('3','Percent Inside')):
        m,view,rows=display({'BATTERY':stored},setup=on_t,sub=DISPLAY_STATUS)
        assert m.call(address=payload_syms['ipod_battery'],args=(0,0,0,0),gap=0)==int(stored) and row_text(m,rows[1])=='Battery: '+name,(t,stored)
passed()
# Theme opens the picker (Display's page again, its rows the themes) and writes nothing; the current
# theme's row holds select.
m,view,rows=display({'THEME':'1'}); f,ctx=m.handler(m.nodes[rows[0]]['children'][0],O['EVT_CLICK']); m.calls=[]
assert m.call(address=f,args=(ctx,m.event,0,0),gap=0)==0 and m.opened[-1]==('systemset/display_page',None)
assert m.get(payload_syms['display_sub'])==0 and not [c for c in m.calls if c[0]=='write_int_config']
m,view,_=display({},sub=4)
assert [row_text(m,r) for r in m.nodes[view]['children']]==['Minimal','Modern','Classic','Classic Modern'] and m.icons_set==['select','unselect','unselect','unselect']
m,view,_=display({'THEME':'2'},sub=4); assert m.icons_set==['unselect','select','unselect','unselect']  # the tick by stored THEME
# The current theme's own row does nothing; a live pick (Minimal to Modern, one set) applies at once and moves the check.
m,view,rows=display({}); pview=display_page(m,4); m.calls=[]
assert m.call(address=payload_syms['theme_pick'],args=(0,0,0,0),gap=0)==0 and not [c for c in m.calls if c[0]=='write_int_config']
writes=pick_theme(2); assert [(w[0],m.text(w[2])) for w in writes][:1]==[(2,'THEME')] and row_text(m,rows[0])=='Theme: Modern'
assert [m.nodes[m.nodes[m.nodes[r]['children'][0]]['children'][0]]['image'] for r in m.nodes[pview]['children']]==['unselect','select','unselect','unselect']  # Modern's row is the second
# Classic needs its own set: the confirm asks; Cancel writes nothing and stays Minimal; OK writes THEME and Classic's
# presets in option order (Light Mode On unless Auto is stored; Classic Blue; Time in Title, Library on Home and Row Art
# On where they were Off; the battery as stored), then restarts through device_reboot (the queue saved first); the
# running theme stays Minimal until the restart, Light Mode as it was.
for answer,light,want in ((0,'0',[]),(10,'0',[(1,'THEME'),(1,'TIMETITLE'),(1,'LIGHT'),(9,'CLASSIC_LIGHT_ACCENT'),(1,'HOMELIB'),(1,'ROWART')]),
                          (10,'2',[(1,'THEME'),(1,'TIMETITLE'),(9,'CLASSIC_LIGHT_ACCENT'),(1,'HOMELIB'),(1,'ROWART')])):
    m,view,_=display({'CLASSIC_LIGHT_ACCENT':'4','ROWART':'0','HOMELIB':'0','TIMETITLE':'0','LIGHT':light,'BATTERY':'3'},sub=4,cls=RestartMachine)
    lit=m.call(address=payload_syms['ipod_light'],args=(0,0,0,0),gap=0)
    m.answer=answer; m.prompts=[]; m.handlers[payload_syms['stock_reboot_trampoline']]='stock_reboot'; m.calls=[]
    assert m.call(address=payload_syms['theme_pick'],args=(1,0,0,0),gap=0)==0 and m.prompts==['Restart to apply?']
    writes=[(c[1],m.text(c[3])) for c in m.calls if c[0]=='write_int_config']
    assert writes==want,writes
    assert [c[0] for c in m.calls if c[0] in ('write_int_config','stock_reboot')]==['write_int_config']*len(want)+['stock_reboot'][:answer==10]
    t=m.call(address=payload_syms['theme'],args=(0,0,0,0),gap=0)&0xffffffff
    assert m.text(m.get(t))=='Minimal' and m.call(address=payload_syms['ipod_light'],args=(0,0,0,0),gap=0)==lit
passed()
# From a booted Classic, Minimal needs SET0's code back: a restart too. Row Art the same; Cancel keeps On.
m,view,_=display({},sub=4,cls=RestartMachine,setup=classic_light); m.u.mem_protect(*DEMO_TEXT,5); m.record_syscalls(); m.prompts=[]
m.handlers[int(manifest['patch_symbols']['stock_ui_load_trampoline'],16)]='stock_ui_load'
m.call(address=load,args=(m.string('system_bar'),0,0,0),gap=0); m.calls=[]
m.call(address=payload_syms['theme_pick'],args=(0,0,0,0),gap=0)
assert m.prompts==['Restart to apply?'] and not [c for c in m.calls if c[0]=='write_int_config']
