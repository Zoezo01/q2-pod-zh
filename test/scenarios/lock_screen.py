"""Mono Audio, the lock screen and its clock, card pictures, the pack's fonts and a theme's pictures."""
from q2emu import *
BLANK=''  # Check for Updates' detail before any check, under a theme with no separators

# Mono Audio with the EQ off and the player stopped (mono_sync): the filter is not attached until something
# plays (peq_chain), then is attached; once the filter is in (peq_chained) a later sync does not attach it again.
class MonoStoppedMachine(MonoMachine):
    def __init__(self):
        super().__init__(); self.word(syms['g_equalizer_flag'],0); self.handlers.pop(syms['mclGetPlayStatus'],None)
        self.word(PLAY_STATUS,1); self.handlers[payload_syms['peq_attach']]='mono:peq_attach'
m,rows,texts,icons,click=settings_page('audioset','scroll_view_playset',stock_rows=13,sub=PLAY_CHANNELS,cls=MonoStoppedMachine)
assert click(0)==[(1,'Q2POD','MONO')] and not [c for c in m.calls if c[0]=='mono:peq_attach']
m.word(PLAY_STATUS,2)
m.call(address=payload_syms['mono_sync'],args=(0,0,0,0),gap=0)
assert [c[0] for c in m.calls].count('mono:peq_attach')==1
m.word(payload_syms['peq_chained'],1)  # what the attach's peq_stock_eq leaves, as any EQ switch this boot
m.call(address=payload_syms['mono_sync'],args=(0,0,0,0),gap=0)
assert 'mono:peq_attach' not in [c[0] for c in m.calls]; passed()
# Playback keeps the first four rows and puts Library & Folders one wheel step back from the top.
m,rows,texts,icons,click=settings_page('audioset','scroll_view_playset',stock_rows=13)
assert m.nodes[m.settings_view]['children']==[m.entries[i] for i in (3,2,7)]+rows; passed()
for i in range(len(rows)):
    button=m.nodes[rows[i]]['children'][0]
    assert m.nodes[m.nodes[button]['children'][-1]]['image']=='list_into'
passed()

# Lock screen (docs/internals.md#lock-screen). The picture list gains the six built-ins between
# stock's default and the card images, once however often it is rebuilt, and a picked built-in
# survives stock's reset of a picture that is no file.
WALLS=['q2pod:'+n for n in ('aurora','sunrise','graphite','tide','ember','black')]
class LockMachine(QueueMachine):
    reset=False
    def hook(self,u,address,size,unused):
        if address==syms['strcpy@GLIBC_2.0']:
            a,b=[u.reg_read(r) for r in REGS[:2]]
            self.u.mem_write(a,self.raw(b)+b'\0'); self.returns(a); return
        if self.handlers.get(address)=='stock_saverlist' and self.reset:
            self.u.mem_write(syms['g_screensaver_picture'],b'screensaver_default\0')
        return super().hook(u,address,size,unused)
def lock_machine(picture='screensaver_default',config={}):
    m=LockMachine(); m.config.update(config); m.restack=True
    for h in ('saverlist','saverrows','saver','savercover'): m.handlers[int(manifest['patch_symbols'][f'stock_{h}_trampoline'],16)]='stock_'+h
    m.u.mem_write(syms['g_screensaver_picture'],picture.encode()+b'\0')
    return m
# Startup and list validation call the same narrow access wrapper, without repair writes.
for picture in WALLS+['q2pod:invalid','/mnt/mmc/missing.jpg','/mnt/mmc/exists.jpg']:
    m=lock_machine(picture); m.present.add('/mnt/mmc/exists.jpg')
    result=m.call(address=payload_syms['lockscreen_access'],args=(m.string(picture),4,0,0),gap=0)
    assert (result==0)==(picture in WALLS or picture.endswith('/exists.jpg'))
    assert not any(c[0]=='toolsWriteConfig' for c in m.calls)
passed()
# Execute config_init's real validation/copy block, including the patched access call.
for picture in WALLS+['screensaver_default','/mnt/mmc/missing.jpg','/mnt/mmc/exists.jpg']:
    m=lock_machine(); m.present.add('/mnt/mmc/exists.jpg')
    path=m.string(picture); stack=0x7000f000
    for _ in range(2):
        m.calls=[]; m.u.reg_write(UC_MIPS_REG_SP,stack); m.word(stack+24,0xa40120)
        m.u.reg_write(UC_MIPS_REG_GP,0xa40120); m.u.reg_write(UC_MIPS_REG_S0,path)
        m.u.emu_start(0x5087c4,0x508814,count=100000)
        assert m.u.reg_read(UC_MIPS_REG_PC)==0x508814
        expected='screensaver_default' if picture.endswith('/missing.jpg') else picture
        assert m.text(syms['g_screensaver_picture'])==expected
        assert not any(c[0]=='toolsWriteConfig' for c in m.calls)
passed()
cards=['/mnt/mmc/lockscreenimage/a.jpg','/mnt/mmc/lockscreenimage/b.png']
m=lock_machine('q2pod:tide'); m.reset=True
m.word(syms['p_deque_screensaverlist'],m.deque([m.string(n) for n in ['screensaver_default',*cards]],'char*'))
listed=lambda:[m.text(e) for e in m.items(m.get(syms['p_deque_screensaverlist']))]
for _ in range(2):
    m.calls=[]; assert m.call(address=HOOKS['get_screensaver_image'][0],args=(0,0,0,0),gap=0)==0
    assert listed()==['screensaver_default',*WALLS,*cards] and m.text(syms['g_screensaver_picture'])=='q2pod:tide'
    assert not [c for c in m.calls if c[0]=='toolsWriteConfig']
m.u.mem_write(syms['g_screensaver_picture'],cards[0].encode()+b'\0'); m.reset=False; m.calls=[]
assert m.call(address=HOOKS['get_screensaver_image'][0],args=(0,0,0,0),gap=0)==0
assert listed()==['screensaver_default',*WALLS,*cards] and not [c for c in m.calls if c[0]=='toolsWriteConfig']; passed()
# The Lock screen page's list: Layout right after Time show, then Clock and Return Unlocks, iconless and 78 high as stock's rows,
# Standard unless Q2POD LOCKCLOCK is 1; the built-ins' thumbnails lose their (file://) image.
def lock_page(config={}):
    m=lock_machine(config=config)
    m.word(syms['p_deque_screensaverlist'],m.deque([m.string(n) for n in ['screensaver_default',*WALLS,cards[0]]],'char*'))
    stock=[m.entry(0) for _ in range(2)]
    thumbs=[m.node('image',f'image_{i}',image='file://x') for i in range(8)]
    grid=[m.node('list_item','',thumbs[i:i+3]) for i in range(0,8,3)]
    view=m.node('scroll_view','scroll_view',stock+grid)
    for e in m.nodes[view]['children']: m.word(e+O['W_PARENT'],view)
    m.top=m.node('window','screensaver_page',[m.node('list_view','list_view',[view])]); m.nodes[m.wm]={'children':[m.top]}
    assert m.call(address=HOOKS['screensaver_rows'][0],args=(m.top,0,0,0),gap=0)==0 and m.calls[0][:2]==('stock_saverrows',m.top)
    row=m.nodes[view]['children'][2]; button=m.nodes[row]['children'][0]; label=m.nodes[button]['children'][-1]
    return m,row,button,label,thumbs
m,row,button,label,thumbs=lock_page()
assert len(m.nodes[named(m,m.top,'scroll_view')]['children'])==8 and m.get(row+O['W_H'])==78  # 2 stock rows, Layout, Clock, Return Unlocks, 3 grid rows
assert len(m.nodes[button]['children'])==1 and m.get(label+O['W_X'])==10 and m.nodes[label]['text']=='Clock: Standard'
assert [m.nodes[t]['image'] for t in thumbs]==['file://x']+['']*6+['file://x']
def clock_click():
    m.calls=[]; f,ctx=m.handler(button,O['EVT_CLICK']); assert m.call(address=f,args=(ctx,m.event,0,0),gap=0)==0
    return [(c[1],m.text(c[2]),m.text(c[3])) for c in m.calls if c[0]=='write_int_config']
assert clock_click()==[(1,'Q2POD','LOCKCLOCK')] and m.nodes[label]['text']=='Clock: Large'
assert clock_click()==[(0,'Q2POD','LOCKCLOCK')] and m.nodes[label]['text']=='Clock: Standard'; passed()
m,_,_,label,_=lock_page({'LOCKCLOCK':'1'}); assert m.nodes[label]['text']=='Clock: Large'; passed()
# Layout (Q2POD LOCKLAYOUT, Default unless 1) follows Time show, 78 high; a click saves the other and has the rows built again a
# loop pass later: Clock under Default, Background and Slider under At a Glance, then Return Unlocks (Q2POD LOCKRETURN, On
# unless 0), and under At a Glance Wheel Unlocks (Q2POD LOCKWHEEL, Off unless 1).
def layout_row(m,at):
    row=m.nodes[named(m,m.top,'scroll_view')]['children'][at]; button=m.nodes[row]['children'][0]
    return row,button,next(c for c in m.nodes[button]['children'] if 'text' in m.nodes[c])  # a switch's image follows its label
m,_,_,_,_=lock_page(); row,button,label=layout_row(m,1)
assert m.nodes[layout_row(m,3)[2]]['text']=='Return Unlocks' and m.get(layout_row(m,3)[0]+O['W_H'])==78
assert m.get(row+O['W_H'])==78 and m.nodes[label]['text']=='Layout: Default'
m.calls=[]; f,ctx=m.handler(button,O['EVT_CLICK']); assert m.call(address=f,args=(ctx,m.event,0,0),gap=0)==0
assert [(c[1],m.text(c[2]),m.text(c[3])) for c in m.calls if c[0]=='write_int_config']==[(1,'Q2POD','LOCKLAYOUT')] and m.nodes[label]['text']=='Layout: At a Glance'
assert not [c for c in m.calls if c[0]=='stock_saverrows']; passed()  # not inside the row's own click
m,_,_,_,_=lock_page({'LOCKLAYOUT':'1'}); row,button,label=layout_row(m,1)
assert len(m.nodes[named(m,m.top,'scroll_view')]['children'])==10 and m.nodes[label]['text']=='Layout: At a Glance'  # no Clock
assert [m.nodes[layout_row(m,i)[2]]['text'] for i in (2,3,4)]==['Background: Cover Colour','Slider: Flat','Return Unlocks']
assert m.nodes[layout_row(m,5)[2]]['text']=='Wheel Unlocks'; passed()  # off until set: the wheel stays the volume
# Background steps its three values, Slider its three (Q2POD LOCKSLIDER: Flat, Classic, Off)
m,_,_,_,_=lock_page({'LOCKLAYOUT':'1'}); row,button,label=layout_row(m,2)
for want in ('Background: Plain','Background: Blurred Cover','Background: Cover Colour'):
    m.calls=[]; f,ctx=m.handler(button,O['EVT_CLICK']); assert m.call(address=f,args=(ctx,m.event,0,0),gap=0)==0 and m.nodes[label]['text']==want
row,button,label=layout_row(m,3)
for value,want in ((1,'Slider: Classic'),(2,'Slider: Off'),(0,'Slider: Flat')):
    m.calls=[]; f,ctx=m.handler(button,O['EVT_CLICK']); assert m.call(address=f,args=(ctx,m.event,0,0),gap=0)==0 and m.nodes[label]['text']==want
    assert [(c[1],m.text(c[2]),m.text(c[3])) for c in m.calls if c[0]=='write_int_config']==[(value,'Q2POD','LOCKSLIDER')]
passed()
# Classic hides this page's toolbar: its switch is the list's first row, reading what stock's hidden img_switch shows; the row's click is
# that image's, a loop pass later as stock rebuilds the list it's in. Stock's rows follow. Minimal keeps its toolbar and gets no row.
def lock_switch(boot):
    SETUP[:]=[classic_light] if boot is classic_light_on else []; m=lock_machine(); SETUP.clear(); boot(m); sw=m.node('image','img_switch',image='switch_off'); stock=[m.entry(0) for _ in range(2)]
    view=m.node('scroll_view','scroll_view',stock); m.top=m.node('window','screensaver_page',[m.node('view','view_navbar',[sw],visible=0),m.node('list_view','list_view',[view])])
    for e in stock: m.word(e+O['W_PARENT'],view)
    m.nodes[m.wm]={'children':[m.top]}; m.handlers[syms['button_create']]='button_create'
    assert m.call(address=HOOKS['screensaver_rows'][0],args=(m.top,0,0,0),gap=0)==0
    return m,sw,view,stock
m,sw,view,stock=lock_switch(classic_light_on)
rows=m.nodes[view]['children']; assert len(rows)==6 and rows[1]==stock[0] and rows[5]==stock[1]  # the switch, Show Time, Layout, Clock, Return Unlocks, Custom
button=m.nodes[rows[0]]['children'][0]; label,value=m.nodes[button]['children'][:2]
assert m.nodes[label]['text']=='Lock Screen' and m.nodes[value]['text']=='Off'
f,ctx=m.handler(button,O['EVT_CLICK']); assert m.call(address=f,args=(ctx,m.event,0,0),gap=0)==0 and not m.dispatched()
m.nodes[sw]['image']='switch_on'; m.advance(0); assert [c[1] for c in m.dispatched()]==[sw] and m.nodes[value]['text']=='On'; passed()
m,sw,view,stock=lock_switch(lambda _:None); assert m.nodes[view]['children'][0]==stock[0] and len(m.nodes[view]['children'])==5; passed()
# The Sleep Timer opens at the previous duration. One tick and Centre start a new one. Running, Off is first.
for boot in (classic_light_on,lambda _:None):
    m,view,panel=sleep_page(boot,45)
    assert m.selected(view)==3 and not m.nodes[panel]['visible']
    assert m.call()==11 and m.selected(view)==4 and m.confirm()==11 and m.get(syms['g_sleep_time'])==3600
    assert m.get(syms['g_sleepflag'])&255 and [c[0] for c in m.calls].count('navigator_back')==1
    assert [(c[1],m.text(c[2]),m.text(c[3])) for c in m.calls if c[0]=='write_int_config']==[(60,'Q2POD','SLEEPMIN')]
    m,view,panel=sleep_page(boot,60,3541)
    assert m.selected(view)==0 and m.confirm()==11 and not m.get(syms['g_sleep_time']) and not (m.get(syms['g_sleepflag'])&255)
    assert not any(c[0]=='write_int_config' for c in m.calls); passed()
    m,view,panel=sleep_page(boot)
    m.click(m.nodes[view]['children'][-1])
    assert m.nodes[panel]['visible'] and m.nodes[panel]['enable']
    for name in ('tselector_hour','tselector_min','btn_enter'):
        w=named(m,panel,name); x,y,ww,h=screen_box(m,w)
        assert m.nodes[w]['visible'] and m.nodes[w]['enable'] and 0<=x<x+ww<=375 and 0<=y<y+h<=290
    m.click(named(m,panel,'btn_enter'))
    assert m.get(syms['g_sleep_time'])==1800; passed()
# Custom reuses stock's two selectors. The minute starts the countdown without a separate OK stop.
m,view,panel=sleep_page(classic_light_on,94)
minute=named(m,panel,'tselector_min'); m.nodes[minute]['options']=60
assert m.selected(view)==7  # 94 minutes, between 90 and 105
for i in (8,9,10): assert m.call()==11 and m.selected(view)==i  # 105, 120, Custom
assert m.confirm()==11 and m.nodes[panel]['visible']
assert m.get(minute+O['SELECTOR_INDEX'])==34 and m.confirm()==11 and m.call()==11 and m.confirm()==11
assert m.get(syms['g_sleep_time'])==95*60; passed()
# The lock window: a built-in drops stock's picture name (the wallpaper paints over it); Large lays
# the date, battery and time out across the top; Standard and card pictures stay stock's.
def lock_window(picture,config={}):
    m=lock_machine(picture,config)
    w={n:m.node(k,n) for k,n in (('image','img_screensaver'),('digit_clock','clock_time'),('digit_clock','clock_date'),
                                   ('label','label_battery'),('image','img_battery'))}
    m.nodes[w['img_screensaver']]['image']=picture
    info=m.node('view','view_timeinfo',[w[n] for n in ('clock_time','label_battery','img_battery','clock_date')])
    m.top=m.node('window','saverscreen_page',[m.node('gesture','app_gesture',[w['img_screensaver'],info])])
    assert m.call(address=HOOKS['saverscreen_page_init'][0],args=(m.top,0,0,0),gap=0)==0
    box=lambda n:tuple(signed(m.get(w[n]+O[k])) for k in ('W_X','W_Y','W_W','W_H'))
    return m,w,info,box
m,w,info,box=lock_window('q2pod:aurora',{'LOCKCLOCK':'1'})
assert m.nodes[w['img_screensaver']]['image']=='' and box('clock_time')[::2]==(0,375) and box('clock_date')[:3]==(0,0,375)
assert m.nodes[w['clock_time']]['style:normal:text_align_h']=='center' and m.nodes[w['clock_time']]['style:normal:font_size']>70
assert signed(m.get(info+O['W_Y']))+box('clock_time')[1]+box('clock_time')[3]<=190 and not m.nodes[w['img_battery']]['visible']
assert box('label_battery')[2]>=60 and box('label_battery')[0]+box('label_battery')[2]<=375; passed()
# Battery: Icon keeps the percentage off the Large clock; every percentage mode shows it (iPod only).
for mode in range(4):
    CONFIG.update(BATTERY=str(mode)); m,w,_,_=lock_window('q2pod:aurora',{'LOCKCLOCK':'1'}); CONFIG.clear()
    assert m.nodes[w['label_battery']]['visible']==(mode!=0) and not m.nodes[w['img_battery']]['visible']
passed()
m,w,info,box=lock_window(cards[0])
assert m.nodes[w['img_screensaver']]['image']==cards[0] and 'style:normal:font_size' not in m.nodes[w['clock_time']]; passed()
# A new cover: stock sets img_playcover by the same name and never invalidates it; the hook does.
m=lock_machine(); cover=m.node('image','img_playcover'); m.top=m.node('window','saverscreen_page',[m.node('view','view_playinfo',[cover])])
assert m.call(address=HOOKS['saver_cover'][0],args=(m.top,0,0,0),gap=0)==0
assert [c[:2] for c in m.calls if c[0] in ('stock_savercover','widget_invalidate_force')]==[('stock_savercover',m.top),('widget_invalidate_force',cover)]; passed()
# Classic's info screen: stock's window, its widgets in screen pixels, painted in the picture's border hook.
def put(m,w,*g):
    for k,v in zip(('W_X','W_Y','W_W','W_H'),g): m.word(w+O[k],v)
def blank(m): m.bands=[]; m.letters=[]; m.rounded=[]; m.image_draws=[]; m.calls=[]
def lock_cl(large=0,light='1',picture='screensaver_default',battery='1',status=0,clock=(16,42),bar_y=None):
    m=built_with(lock_machine,dict(THEME='1',LIGHT=light,LOCKCLOCK=str(large),BATTERY=battery),picture)
    w={n:m.node(k,n) for k,n in (('image','img_screensaver'),('view','view_shade'),('digit_clock','clock_time'),('digit_clock','clock_date'),('label','label_battery'),
                                  ('progress_bar','pgbar_battery'),('image','img_playcover'),('hscroll_label','scrlabel_title'),('hscroll_label','scrlabel_artist'),('image','img_slide'))}
    w['img_battery']=m.node('image','img_battery',[w['pgbar_battery']]); m.nodes[w['img_battery']]['image']='scrsaver_battery'
    w['view_timeinfo']=m.node('view','view_timeinfo',[w[n] for n in ('clock_time','label_battery','img_battery','clock_date')])
    w['view_playinfo']=m.node('view','view_playinfo',[w[n] for n in ('img_playcover','scrlabel_title','scrlabel_artist')])
    m.nodes[w['img_screensaver']]['image']=picture; m.nodes[w['clock_date']]['format']='Y-MM-DD'; m.nodes[w['clock_date']]['text']='Nov 5, 2026'; m.nodes[w['label_battery']]['text']='82%'
    put(m,w['img_screensaver'],0,0,375,320); put(m,w['clock_time'],72,0,151,50)
    m.top=m.node('window','saverscreen_page',[m.node('gesture','app_gesture',[w['img_screensaver'],w['view_shade'],w['view_timeinfo'],w['view_playinfo'],w['img_slide']])]); parents(m,m.top)
    m.handlers.pop(syms['mclGetPlayStatus'],None); m.word(0xa55cc4,status); m.clock=clock; m.mock('widget_paint')  # paint_bar's, of the real bar
    if bar_y is not None:  # the bar's title found first, as on a lock that isn't right after boot
        bar_t=m.node('hscroll_label','label_title'); m.word(bar_t+O['W_X'],6); m.word(bar_t+O['W_Y'],bar_y&0xffffffff); bg(m,classic_light_bar(m,bar_t))
    assert m.call(address=HOOKS['saverscreen_page_init'][0],args=(m.top,0,0,0),gap=0)==0
    m.image_size=(96,96); return m,w
def lock_paint(m,w): blank(m); m.call(address=HOOKS['widget_on_paint_border'][0],args=(w['img_screensaver'],m.canvas,0,0),gap=0,count=400000); return m.image_draws
# The info screen under Classic, Standard: the page, no bar of its own (it paints the real one, below), face at 29,54, both trays; date's format "MMM D, Y"; no shade.
lk,w=lock_cl(); box_=lambda n: screen_box(lk,w[n]); font_=lambda n:(lk.nodes[w[n]]['style:normal:font_name'],lk.nodes[w[n]]['style:normal:font_size'])
assert lk.nodes[w['clock_date']]['format']=='MMM D, Y' and box_('clock_date')==(0,0,187,25) and lk.nodes[w['view_shade']]['visible']==0
# ... the date is the real bar's title: at its text's column (2 px into the label's box) and row, wherever the set puts them, left, as far as the bar's middle; with no bar title yet, at 0.
for bar_y in (-1,2): lkb,wb=lock_cl(bar_y=bar_y); assert screen_box(lkb,wb['clock_date'])==(8,bar_y,179,25) and lkb.nodes[wb['clock_date']]['style:normal:text_align_h']=='left',bar_y
assert box_('clock_time')==(134,44,219,116) and font_('clock_time')==('classic-light',112) and lk.nodes[w['clock_time']]['style:normal:text_align_h']=='center'
assert lk.nodes[w['label_battery']]['visible']==0  # the status bar has the battery
assert box_('img_playcover')==(28,198,60,60) and box_('scrlabel_title')==(100,202,245,28) and font_('scrlabel_title')==('classic-light',27) and box_('scrlabel_artist')==(100,229,245,22) and font_('scrlabel_artist')==('classic-light',21)
assert box_('img_slide')==(177,288,21,7) and lk.nodes[w['img_slide']]['draw_type']==O['IMAGE_DRAW_FILL'] and lk.get(w['img_slide']+0x34)&255==216 and lk.nodes[w['scrlabel_artist']]['style:normal:text_color']>>24&255==0xc8 and lk.nodes[w['view_playinfo']]['style:normal:bg_color']==0
draws=lock_paint(lk,w)
assert [d[1][:2] for d in draws]==[(173,284),(29,54)] and (0,26,375,294,color_t(0x63717b)) in [b[:5] for b in lk.bands] and lk.nodes[w['img_screensaver']]['image']==''
assert [lk.text(c[2]) for c in lk.calls if c[0]=='widget_load_image']==['classic_light_hint_shadow','classic_light_clock_dark']
assert not [b for b in lk.bands if b[1]<26]  # nothing of its own on the bar's rows
trays=[b for b in lk.bands if b[0]>=16 and b[0]+b[2]<=359 and b[3]==1 and b[4]>>24==0xff and b[4] in (color_t(0x474e58),color_t(0x14161b))]
tray_in=corner_in(9); assert [b[:4] for b in trays]==[(16+tray_in,y,343-2*tray_in,1) for y in (44,159,186,269)]  # each opaque between its corners' pixels
assert not lk.letters and box_('clock_date')[2:]==(187,25) and font_('clock_date')==('classic-light',21) and lk.lcd_colors()==LCD_COLORS; passed()
# ... each label takes the face its text has, as stock writes it after the window loads: bold for Cyrillic, the system font for CJK, at the fallback's size; a paint with nothing new restyles nothing.
lk.nodes[w['scrlabel_title']]['text']='Песня'; lk.nodes[w['scrlabel_artist']]['text']='歌手'; lk.nodes[w['clock_date']]['text']='Ноя 5, 2026'; lock_paint(lk,w)
assert font_('scrlabel_title')[0]=='bold' and font_('scrlabel_title')[1]<27 and font_('scrlabel_artist')[0]=='default' and font_('clock_date')==('bold',17)
lk.calls=[]; lock_paint(lk,w); assert not [c for c in lk.calls if c[0]=='widget_set_prop_str']; passed()
# Its lock screen hides stock's battery image: stock's timer writes the image back, never its visibility.
lk,w=lock_cl(); assert lk.nodes[w['img_battery']]['visible']==0 and lk.nodes[w['pgbar_battery']]['visible']==0
passed()
# Its labels reach the screen white in either half, as the wallpapers want: the style hook turns what they store. The date is the bar's title, in its ink: dark on Light Mode's bar.
for light in '01':
    lc,lw=lock_cl(light=light)
    for n in ('clock_time','clock_date','scrlabel_title'):
        begin(lc,lw[n]); out=lc.alloc(4); lc.word(out,lc.nodes[lw[n]]['style:normal:text_color']&0xffffffff); lc.handlers[int(manifest['patch_symbols']['stock_color_trampoline'],16)]='stock_color'
        lc.call(address=HOOKS['style_get_color'][0],args=(out,0x1234,lc.string('text_color'),0),gap=0); ink=lc.get(out)
        assert (ink==0xffffffff)==(n!='clock_date' or light=='0'),(light,n,hex(ink))
    passed()
# ... Large: clock_time at 166 px, in a box that holds it, its middle the tray's, no face, tray 128 high.
lk,w=lock_cl(large=1); assert screen_box(lk,w['clock_time'])==(16,24,343,168) and wbox(lk,w['view_timeinfo'])[3]>=192 and lk.nodes[w['clock_time']]['style:normal:font_size']==166 and lk.nodes[w['clock_time']]['style:normal:font_name']=='classic-light'
draws=lock_paint(lk,w); assert [d[1][:2] for d in draws]==[(173,284)] and color_t(0x14161b) in [b[4] for b in lk.bands if b[1]==171]; passed()
# ... Large's clock box reaches y 192, over the card's top rows: AWTK looks through a widget's children last to first, stock's window has the card after the clock, so those taps are the card's.
gesture=lk.nodes[lk.top]['children'][0]; kids=lk.nodes[gesture]['children']
stock_kids=[c[2]['name'] for c in decode(subprocess.check_output(['unsquashfs','-cat',str(B/'rootfs.squashfs'),'release/assets/default/raw/ui/saverscreen_page.bin']))[3][0][3]]
assert [lk.nodes[k]['name'] for k in kids]==stock_kids
def tapped(x,y):
    for k in reversed(kids):
        bx,by,bw,bh=screen_box(lk,k)
        if lk.nodes[k]['visible'] and bx<=x<bx+bw and by<=y<by+bh: return k
assert all(tapped(x,y)==w['view_playinfo'] for x in (16,187,358) for y in range(185,192)) and tapped(187,184)==w['view_timeinfo']; passed()
# A corner painter with no table for its radius takes a hard corner: a ring whose radius, or its radius less one, has none (and 0, its less-one off the table's front).
def ring(R):
    lk,_=lock_cl(); r=lk.alloc(16)
    for i,v in enumerate((20,40,60,30)): lk.word(r+4*i,v)
    blank(lk); lk.call(address=payload_syms['round_ring'],args=(lk.canvas,r,R,0xff112233),gap=0); return lk
for R in (14,2,0):  # 14 has no table; 2 has, 1 hasn't
    rows={}; [rows.setdefault(b[1],[]).append(b) for b in ring(R).bands]; assert sorted(rows)==list(range(40,70))
    for y in range(41,69): assert len(rows[y])==2 and rows[y][0][0]<=rows[y][1][0] and rows[y][0][0]-20==20+60-1-rows[y][1][0],(R,y)  # its sides, mirrored
    assert rows[55][0][0]==20 and rows[55][1][0]==79 and (R in (0,2) or rows[42][0][0]>20)
passed()
# The pale form's lit cell keeps its fade's 30 rows: a taller cell has no shade past them.
lk,_=lock_cl(); r=lk.alloc(16)
for i,v in enumerate((20,40,60,44)): lk.word(r+4*i,v)
blank(lk); lk.call(address=payload_syms['pale_lit'],args=(lk.canvas,r,1,0),gap=0); assert all(fill_at(lk,80,y) for y in (42,46)) and not [b for b in lk.bands if b[0]>=80 and b[1]>=40+27]; passed()
# ... a picture: no page image; a chosen picture the same; the trays still paint, and nothing of its own on the bar's rows.
for pic in ('q2pod:aurora','/mnt/mmc/lockscreenimage/a.jpg'):
    lk,w=lock_cl(picture=pic); draws=lock_paint(lk,w); assert [d[1][:2] for d in draws][-1]==(29,54) and not [b for b in lk.bands if b[:4]==(0,26,375,294)] and [lk.text(c[2]) for c in lk.calls if c[0]=='widget_load_image']==['classic_light_hint_shadow','classic_light_clock_dark']
    assert not [b for b in lk.bands if b[1]<26] and color_t(0x474e58) in [b[4] for b in lk.bands] and lk.nodes[w['img_screensaver']]['image']==('' if 'q2pod' in pic else pic)
    passed()
lk,w=lock_cl(picture='q2pod:black',light='1'); lock_paint(lk,w); assert (0,26,375,294,color_t(0)) in [b[:5] for b in lk.bands]; passed()  # Black keeps black, in the light half too
# ... Auto Light Mode's turn with the screen up: time, title and artist, the artist keeping its alpha; the date, on the bar, keeps the plain white the style hook flips, as the bar's title.
lk,w=lock_cl(light='2'); lk.nodes[lk.wm]={'children':[lk.top]}; links=lambda: [lk.nodes[w[n]]['style:normal:text_color']&0xffffffff for n in ('clock_date','clock_time','scrlabel_title','scrlabel_artist')]
lock_paint(lk,w); assert links()==[color_t(0xffffff)]+[color_t(0)]*2+[color_t(0)&0xffffff|0xc8000000]; half_turn(lk,19); assert links()==[color_t(0xffffff)]*3+[color_t(0xffffff)&0xffffff|0xc8000000]; passed()
# ... stock's battery is hidden whatever the Battery setting says: the bar's own shows it.
for mode in range(4):
    lk,w=lock_cl(battery=str(mode)); assert [lk.nodes[w[n]]['visible'] for n in ('label_battery','img_battery','pgbar_battery')]==[0,0,0]
    lock_paint(lk,w); assert not [b for b in lk.bands if b[1]<26]
passed()
# ... the window is full-screen, so it paints the real status bar itself, with the bar's own play state and battery; a hidden card has no tray.
lk,w=lock_cl(status=2); lbar=classic_light_bar(lk,lk.node('hscroll_label','label_title')); draws=lock_paint(lk,w)
assert [c[1:3] for c in lk.calls if c[0]=='widget_paint']==[(lbar,lk.canvas)] and not [b for b in lk.bands if b[1]<26] and (278,7) not in [d[1][:2] for d in draws]; passed()
lk,w=lock_cl(); lk.nodes[w['view_playinfo']]['visible']=0; lock_paint(lk,w); assert not [b for b in lk.bands if b[1]==186 and b[2]>300]; passed()
# ... the bar's battery starting to charge, as its icon says, repaints the screen at the next look: nothing else repaints the bar under a full-screen window.
lk,w=lock_cl(); icon=lk.node('image','img_battery',image='bar_battery'); pct=lk.node('label','label_battery',text='82%'); sbar=lk.node('system_bar','system_bar',[icon,pct]); parents(lk,sbar); lk.word(sbar+O['W_PARENT'],lk.wm); lk.word(syms['system_bar'],sbar)
bg(lk,sbar); lock_paint(lk,w); assert [c[1] for c in lk.calls if c[0]=='widget_paint'][-1]==sbar; lk.advance(1000)
lk.calls=[]; lk.advance(1000); assert ('widget_invalidate_force',w['img_screensaver']) not in [c[:2] for c in lk.calls]
lk.nodes[icon]['image']='bar_charge'; lk.advance(1000); assert ('widget_invalidate_force',w['img_screensaver']) in [c[:2] for c in lk.calls]; passed()
# ... hands at 16:42 on the dark face; a minute later the timer repaints it; the timer goes with the page.
lk,w=lock_cl(); lock_paint(lk,w); info_tick=payload_syms['info_tick']; ticks=lambda: [t for t in lk.timers.values() if t[1]==info_tick]
assert hand_tip(lk,44,112) and hand_tip(lk,94,121) and not hand_tip(lk,110,102) and len(ticks())==1  # minute at 252 degrees, hour at 138
lk.advance(1000); assert ('widget_invalidate_force',w['img_screensaver']) not in [c[:2] for c in lk.calls]
lk.clock=(16,43); lk.advance(1000); assert ('widget_invalidate_force',w['img_screensaver']) in [c[:2] for c in lk.calls]
lock_paint(lk,w); assert hand_tip(lk,44,109) and not hand_tip(lk,43,114); lk.calls=[]; lk.advance(1000); assert ('widget_invalidate_force',w['img_screensaver']) not in [c[:2] for c in lk.calls]
lk.word(0xa55cc4,2); lk.advance(1000); assert ('widget_invalidate_force',w['img_screensaver']) in [c[:2] for c in lk.calls]  # the play state the same (the bar's battery: above)
lk.clock=(16,44); lock_paint(lk,w); lk.advance(1000); assert ('widget_invalidate_force',w['img_screensaver']) in [c[:2] for c in lk.calls]  # a paint clipped to stock's clock, as its minute turns, doesn't hide the new minute from the tick
# ... the screen off, the timer stops at its next look; the first loop pass with it lit starts it again and repaints the whole screen, so no stale hands show.
lock_paint(lk,w); lk.advance(1000); lk.byte(syms['g_backlight_status'],0); lk.clock=(16,45); lk.calls=[]; lk.advance(1000); assert not ticks() and ('widget_invalidate_force',w['img_screensaver']) not in [c[:2] for c in lk.calls]; lk.advance(5000); assert not ticks()
lk.handlers[HOOKS['main_loop_sleep_default'][0]+12]='stock_sleep'; loop=lambda: lk.call(address=HOOKS['main_loop_sleep_default'][0],args=(0x1234,0,0,0),gap=0)
loop(); assert not ticks()  # dark: still nothing armed
lk.byte(syms['g_backlight_status'],1); lk.calls=[]; loop(); assert len(ticks())==1 and ('widget_invalidate_force',lk.wm) in [c[:2] for c in lk.calls]
lock_paint(lk,w); assert hand_tip(lk,42,102) and not hand_tip(lk,44,112); lk.calls=[]; lk.advance(1000); assert ('widget_invalidate_force',w['img_screensaver']) not in [c[:2] for c in lk.calls]; loop(); assert len(ticks())==1
lk.clock=(16,46); lk.advance(1000); assert ('widget_invalidate_force',w['img_screensaver']) in [c[:2] for c in lk.calls]
f,ctx=next((f,c) for t,f,c in lk.nodes[w['img_screensaver']]['handlers'] if t==O['EVT_DESTROY']); lk.call(address=f,args=(ctx,lk.event,0,0),gap=0); assert not ticks(); passed()
# Classic's T9 keyboard: stock's window, each key painted under stock's text in the background hook.
def kb_new(light='1',theme_='1'):
    k=LoadPlain(); k.config.update(THEME=theme_,LIGHT=light); keys={}
    def row(*names):
        v=k.node('view','',[]); 
        for n,t in names: keys[n]=k.node('button',n,text=t); k.nodes[v]['children'].append(keys[n]); put(k,keys[n],0,0,68,50)
        return v
    lower=k.node('clip_view','lower',[row(('page:symnum','123'),('opt:abc','abc'),('key:backspace','')),row(('page:upper',''),('action','')),row(('_','_'),('.','.'),('space',''))])
    cand=k.node('candidates','candidates'); root=k.node('keyboard','kb_default_t9',[cand,k.node('pages','panel',[lower])]); parents(k,root); k.word(root+O['W_PARENT'],k.wm)
    put(k,root,0,60,375,260); ui_loaded(k,'kb_default_t9',root); k.image_size=(22,18); return k,root,keys,cand
def key_paint(k,b): blank(k); bg(k,b); return [c for c in k.bands if c[3]==1 and c[4]>>24==0xff]
# The T9 keyboard: plain, function and Done keys' stops by name; Light and dark identical; the space key; the delete glyph.
for light in '01':
    k,root,keys,cand=kb_new(light); key=lambda n: key_paint(k,keys[n])
    assert key('opt:abc')[0][4]==color_t(0xfbfbfb) and key('opt:abc')[-1][4]==color_t(0xdadbdd) and key('page:symnum')[0][4]==color_t(0x9aa1a9) and key('action')[0][4]==color_t(0x7cb0ec) and key('key:backspace')[-1][4]==color_t(0x6a7384)
    key('opt:abc'); assert [(l['text'],l['rect'][:2],l['color'],l['font']) for l in k.letters]==[('abc',(0,1),0xffffffff,('classic-light',27)),('abc',(0,0),color_t(0x111111),('classic-light',27))]
    assert [b[:4] for b in k.bands if b[4]>>24==0xcc]==[(corner_in(6,1),50,68-2*corner_in(6,1),1),(corner_in(6),51,68-2*corner_in(6),1)]  # the foot's two rows, between their corners' pixels
    assert 'stock_paint_bg' not in [c[0] for c in k.calls] and k.lcd_colors()==LCD_COLORS
    key('page:symnum'); assert [(l['text'],l['rect'][:2],l['color'],l['font']) for l in k.letters]==[('123',(0,-1),0x77000000,('classic-light',24)),('123',(0,0),0xffffffff,('classic-light',24))]
    key('action'); assert k.letters[1]['text']=='Done' and k.letters[1]['font']==('classic-light',24)
    key('space'); assert k.letters[1]['text']=='space' and k.letters[1]['font']==('classic-light',24) and k.letters[1]['color']==color_t(0x555555)
    key('key:backspace'); assert not k.letters and k.image_draws[0][1][:2]==(23,16) and [k.text(c[2]) for c in k.calls if c[0]=='widget_load_image']==['classic_light_kb_del']
    key('page:upper'); assert [k.text(c[2]) for c in k.calls if c[0]=='widget_load_image']==['classic_light_kb_shift']
    blank(k); bg(k,root); ramp=[b for b in k.bands if b[2]==375]; assert [b[1] for b in ramp]==list(range(260)) and ramp[0][4]==color_t(0x8b93a0) and ramp[259][4]==color_t(sum(((a*(70-69)+b*69)//70)<<sh for a,b,sh in ((0x53,0x44,16),(0x5d,0x4e,8),(0x69,0x5a,0))))
    assert k.nodes[cand]['style:normal:bg_color']==0
    key('opt:abc'); assert key_ink(k)==0xffffff  # stock's own text clears while a key paints
passed()
# Search under Classic: stock's dialog, over the bar, which it paints; the rows' sites hold the approved pitch.
def search_new(light='1',theme_='1'):
    q=LoadPlain(); q.config.update(THEME=theme_,LIGHT=light); q.mock('widget_paint')
    if theme_=='1': classic_light_boot(q)
    n={}
    def add(kind,name,*kids,**kw): n[name]=q.node(kind,name,list(kids),**kw); return n[name]
    tabs=[add('tab_button',t,text=l) for t,l in (('btn_track','track'),('btn_artist','Artist'),('btn_album','Album'),('btn_genre','Genre'))]  # stock's init writes these
    q.nodes[n['btn_track']]['value']=1
    group=add('tab_button_group','tab_button_group',*tabs)
    views=[add('view','view_'+t,q.node('list_view','list_view',[add('scroll_view','scroll_view_'+t)]),add('label',f'label_{t}_msg')) for t in ('track','artist','album','genre')]
    win=q.node('dialog','search_dialog',[add('view','view_navbar',add('image','img_return')),add('list_item','list_item_search',add('edit','search_edit'),add('image','img_search')),
        add('view','view',q.node('list_view','list_view',[])),add('tab_control','tab_control',group,add('pages','pages',*views)),add('view','view_tip',add('label','label_tip'))])
    parents(q,win); q.word(win+O['W_PARENT'],q.wm); put(q,win,0,0,375,320); q.top=win; q.nodes[q.wm]=dict(type='window_manager',name='',children=[win],visible=1)
    q.bar_title=q.node('hscroll_label','label_title'); q.bar=q.node('window','system_bar',[q.bar_title]); q.word(q.bar+O['W_PARENT'],q.wm); q.word(syms['system_bar'],q.bar)
    ui_loaded(q,'dialog/search_dialog',win); q.image_size=(34,33)
    q.handlers[int(manifest['patch_symbols']['stock_search_init_trampoline'],16)]='stock_search_init'
    assert q.call(address=HOOKS['dialog_search_dialog_init'][0],args=(win,0,0,0),gap=0)==0
    q.nodes[n['tab_control']]['visible']=q.nodes[n['view_tip']]['visible']=0; return q,win,n  # stock's init shows the history (0x49d088 with 0)
TABS=('btn_track','btn_artist','btn_album','btn_genre')
# Search: the flat dark bar's rows and line in the strip at 26, in either half, field 24,33, tabs 24,71, the lit tab's cell; a tab's tap is stock's; rows at 52 with their fonts; the bar says Search.
for light in '10':
    q,win,n=search_new(light); q.nodes[n['tab_control']]['visible']=1  # results: stock shows the tabs
    blank(q); bg(q,win); strip=[b[:5] for b in q.bands if b[2]==375 and (b[3]==1 or b[1]==26)]  # its rows one fill: one colour
    assert strip==[(0,26,375,81,color_t(0x1c1c1c)),(0,107,375,1,color_t(0x333333))] and q.lcd_colors()==LCD_COLORS
    assert ('widget_paint',q.bar) in [c[:2] for c in q.calls] and q.nodes[q.bar_title]['text']=='Search' and q.nodes[n['view_navbar']]['visible']==0 and q.nodes[n['view_navbar']]['enable']==0
    assert sb(q,n['list_item_search'])==(24,33,327,30) and sb(q,n['search_edit'])==(24,33,327,30) and sb(q,n['tab_button_group'])==(24,71,327,30) and sb(q,n['pages'])==(0,108,375,212) and q.nodes[n['pages']]['self_layout']==('0','44','375','212')
    assert [d[1] for d in q.image_draws[:3]]==[(24,33,15,31),(39,33,297,31),(336,33,15,31)] and q.image_draws[3][1][:2]==(34,40) and [d[0] for d in q.image_draws[:3]]==[(0,0,15,31),(15,0,2,31),(17,0,15,31)]
    assert [q.text(c[2]) for c in q.calls if c[0]=='widget_load_image']==['classic_light_field','classic_light_field_glass']
    assert q.nodes[n['search_edit']]['style:normal:bg_color']==0 and q.nodes[n['search_edit']]['style:empty:margin_left']==32 and q.nodes[n['search_edit']]['style:focused:font_size']==26 and q.nodes[n['img_search']]['image']==''
    assert all(q.nodes[n['search_edit']][f'style:{state}:font_size']==19 for state in ('empty','empty_focus','empty_over')) and 14.8*19<=327-32 and wbox(q,n['search_edit'])[3]>=26  # stock's long hint fits the field, a size of its own; typed text keeps 26
    assert all(q.nodes[n['search_edit']][f'style:{state}:margin_{side}']==0 for state in ('normal','focused','disable','error','empty','empty_focus','over','empty_over','changed') for side in ('top','bottom'))  # a 26 px font in a 30 px box: nothing of stock's style to eat its height
    assert q.nodes[n['btn_track']]['style:normal_of_active:bg_color']==0 and q.nodes[n['btn_genre']]['style:focused_of_active:font_size']==21 and q.nodes[n['btn_album']]['style:normal:font_name']=='classic-light'
    assert [wbox(q,n[t])[0] for t in TABS]==[0,81,163,245] and [wbox(q,n[t])[2] for t in TABS]==[81,82,82,82] and not q.nodes[n['btn_track']].get('handlers')  # the tabs' clicks stay stock's
    blank(q); q.call(address=HOOKS['widget_on_paint_border'][0],args=(win,q.canvas,0,0),gap=0); assert (0,108,375,1,0x55000000) in [b[:5] for b in q.bands]
    blank(q); bg(q,n['tab_button_group']); cells=[b for b in q.bands if b[4]==color_t(0x08a6e7)]
    assert {l['font'] for l in q.letters}=={('classic-light',21)} and 0x4dffffff not in [b[4] for b in q.bands] and not [b for b in q.bands if b[2]==1 and 81<=b[0]<=84] and not [b for b in q.bands if b[4]>>24==0x44 and b[4]&0xffffff==0]
    assert cells and all(b[0]>=0 and b[0]+b[2]<=81 for b in cells) and [l['text'] for l in q.letters]==['Songs','Artists','Albums','Genres'] and q.letters[0]['rect']==(0,-1,81,30) and q.letters[0]['color']==0x4d000000
    assert color_t(0x647ca0 if light=='1' else 0x14171c) in [b[4] for b in q.bands if b[1]==0]
    lit=lambda y: [b[:3] for b in q.bands if b[1]==y and b[4]>>24==0xff and b[2]>1 and b[2]<300]  # a row of the lit cell, the track's own rows aside
    assert all(len(lit(y))==1 and 0<lit(y)[0][0]<=6 and sum(lit(y)[0][::2])==81 for y in (0,29,30)) and lit(15)==[(0,15,81)]  # the first: the track's round end left, square right
    q.nodes[n['btn_track']]['value']=0; q.nodes[n['btn_album']]['value']=1; blank(q); bg(q,n['tab_button_group']); cells=[b for b in q.bands if b[4]==color_t(0x08a6e7)]; assert cells and all(b[0]>=163 and b[0]+b[2]<=245 for b in cells)
    assert all(lit(y)==[(163,y,82)] for y in (0,15,30)) and not [b for b in q.bands if b[2]==1 and 245<=b[0]<=248]  # a middle one fills its slot, square both sides
    q.nodes[n['btn_album']]['value']=0; q.nodes[n['btn_genre']]['value']=1; blank(q); bg(q,n['tab_button_group']); assert not fill_at(q,327,2)  # the last tab: no shade past the track
    assert all(len(lit(y))==1 and lit(y)[0][0]==245 and 321<=sum(lit(y)[0][::2])<327 for y in (0,29,30)) and lit(15)==[(245,15,82)]  # square left, the track's round end right
    for t in ('track','artist','album','genre'):
        assert q.nodes[q.get(n['scroll_view_'+t]+O['W_PARENT'])]['default_item_height']==52 and q.nodes[n[f'label_{t}_msg']]['style:normal:font_size']==15
    assert all(q.nodes[n['label_tip']][f'style:{state}:font_size']==15 for state in ('normal','disable','focused'))
    f,ctx=next((f,c) for t,f,c in q.nodes[win]['handlers'] if t==O['EVT_DESTROY']); q.call(address=f,args=(ctx,q.event,0,0),gap=0); blank(q); bg(q,win); bg(q,n['tab_button_group']); assert not q.image_draws and color_t(0x1c1c1c) not in [b[4] for b in q.bands]  # gone with the dialog
    passed()
# ... the history (stock's view, and view_tip when there is none) shows without the tabs, so it sits in their place, right under the
# field: the strip ends 7 rows under it, as it starts 7 above, with its line and shadow there, and the list fills the rest. Results
# put the strip back to 108 under the tabs, and the history comes back where it was; stock never moves either view.
for light in '10':
    q,win,n=search_new(light); hl=q.nodes[n['view']]['children'][0]
    def strip_at(end):
        blank(q); bg(q,win); strip=[b[:5] for b in q.bands if b[2]==375 and (b[3]==1 or b[1]==26)]
        assert strip==[(0,26,375,end-27,color_t(0x1c1c1c)),(0,end-1,375,1,color_t(0x333333))] and q.lcd_colors()==LCD_COLORS
        blank(q); q.call(address=HOOKS['widget_on_paint_border'][0],args=(win,q.canvas,0,0),gap=0); assert [b[1] for b in q.bands if b[4]==0x55000000]==[end]
    strip_at(71); assert sb(q,n['view'])==(0,71,375,249) and sb(q,hl)[2:]==(375,199) and sb(q,n['view_tip'])==(0,71,375,249) and 71+50+199==320
    assert sb(q,n['list_item_search'])==(24,33,327,30)  # the field stays: 33 to 64, its strip 26 to 71
    q.nodes[n['tab_control']]['visible']=1; strip_at(108); assert sb(q,n['tab_button_group'])==(24,71,327,30) and sb(q,n['pages'])==(0,108,375,212)
    q.nodes[n['tab_control']]['visible']=0; strip_at(71); assert sb(q,n['view'])==(0,71,375,249) and sb(q,hl)[2:]==(375,199)
    passed()
q,win,n=search_new(theme_='0'); assert sb(q,n['view'])[1]!=71 and sb(q,n['view_tip'])[1]!=71; passed()  # Minimal keeps stock's
# ... the tabs' words go on once, after stock's init wrote its own, and no paint writes them; Minimal keeps stock's.
q,win,n=search_new(); order=[c[0] for c in q.calls]; assert order.index('stock_search_init')<order.index('widget_set_text') and order.count('widget_set_text')==4,order
q.nodes[n['btn_album']]['text']='Album'; q.calls=[]; blank(q); bg(q,n['tab_button_group']); assert 'widget_set_text' not in [c[0] for c in q.calls] and q.nodes[n['btn_album']]['text']=='Album'; passed()
q,win,n=search_new(theme_='0'); assert q.nodes[n['btn_track']]['text']=='track' and 'widget_set_text' not in [c[0] for c in q.calls] and 'stock_search_init' in [c[0] for c in q.calls]; passed()
# ... Auto Light Mode's turn: the tabs' and the field's ink follow the half, in every state.
q,win,n=search_new('2'); tinks=lambda: {q.nodes[n['btn_album']][f'style:{s}:text_color']&0xffffffff for s in ('normal','pressed','over','disable','focused','normal_of_active','pressed_of_active','over_of_active','disable_of_active','focused_of_active')}
einks=lambda: {q.nodes[n['search_edit']][f'style:{s}:text_color']&0xffffffff for s in ('normal','focused','disable','error','empty','empty_focus','over','empty_over','changed')}
fresh=search_new('0')[0:3:2]; fresh_e=fresh[0].nodes[fresh[1]['search_edit']]['style:empty:text_color']&0xffffffff
blank(q); bg(q,win); assert tinks()=={color_t(0)} and len(einks())==1
half_turn(q,19); assert tinks()=={color_t(0xffffff)} and einks()=={fresh_e}; passed()
# The history's delete buttons, stock's s_btn_cancel_navbar (each row's X) and s_btn_delete_navbar (the header's trash): no border, whose
# opaque black Light Mode turns white over the selection; the X is the theme's mark in the half's ink, 3 px runs 15 x 13 centred,
# not stock's image; the trash keeps stock's.
inks=set()
for light in '10':
    q,win,n=search_new(light); lv=q.nodes[n['view']]['children'][0]
    x=q.node('button','',[],style='s_btn_cancel_navbar'); trash=q.node('button','',[],style='s_btn_delete_navbar'); other=q.node('button','',[],style='s_btn_listitem')
    q.nodes[lv]['children']=[q.node('list_item','',[x,other])]; q.nodes[n['view']]['children'].insert(0,q.node('list_item','saerch_list_item',[trash])); parents(q,win)
    for b in (x,trash,other): put(q,b,325,0,50,50)
    blank(q); bg(q,x); runs=[b[:4] for b in q.bands]; inks|={b[4] for b in q.bands}
    assert len(runs)==25 and {r[2:] for r in runs}=={(3,1)} and {r[1] for r in runs}==set(range(19,32)) and min(r[0] for r in runs)==18 and max(r[0]+r[2] for r in runs)==33 and 'stock_paint_bg' not in [c[0] for c in q.calls]
    assert len({b[4] for b in q.bands})==1 and q.lcd_colors()==LCD_COLORS
    blank(q); bg(q,trash); assert 'stock_paint_bg' in [c[0] for c in q.calls] and not q.bands
    for b,stock in ((x,0),(trash,0),(other,1)):
        blank(q); q.call(address=HOOKS['widget_on_paint_border'][0],args=(b,q.canvas,0,0),gap=0); assert ('stock_paint' in [c[0] for c in q.calls])==stock
    passed()
assert len(inks)==2; passed()  # each half its own ink
# Stock's search_edit is disabled, so hint and query paint in that state: the hint's size while it's empty, the typed text's otherwise; written once per change.
q,win,n=search_new(); dis=lambda: q.nodes[n['search_edit']]['style:disable:font_size']
blank(q); bg(q,win); assert dis()==19; q.nodes[n['search_edit']]['text']='abc'; blank(q); bg(q,win); assert dis()==26
q.calls=[]; blank(q); bg(q,win); assert not [c for c in q.calls if c[0]=='widget_set_prop_int' and c[1]==n['search_edit']]
q.nodes[n['search_edit']]['text']=''; kroot=q.node('keyboard','kb_default_t9',[]); q.word(kroot+O['W_PARENT'],q.wm); ui_loaded(q,'kb_default_t9',kroot); blank(q); bg(q,win); assert dis()==14 and 14.8*14<=244-32 and 14.8*19<=327-32; passed()
# ... the keyboard up: the dark bar's rows from row 0, its line above the keyboard, the chevron and the field at 72,15; the toolbar back for the chevron's tap; no bar under it; closed, as it was.
q,win,n=search_new(); kroot=q.node('keyboard','kb_default_t9',[]); q.word(kroot+O['W_PARENT'],q.wm); ui_loaded(q,'kb_default_t9',kroot)
HINT_W=14.8  # stock's hint in default.ttf, px across per px of font
assert all(q.nodes[n['search_edit']][f'style:{state}:font_size']==14 for state in ('empty','empty_focus','empty_over')) and HINT_W*14<=244-32 and q.nodes[n['search_edit']]['style:focused:font_size']==26  # over the keyboard the hint fits the shorter field
assert sb(q,n['list_item_search'])==(72,15,244,30) and q.nodes[n['view_navbar']]['visible']==1 and q.nodes[n['view_navbar']]['enable']==1 and wbox(q,n['img_return'])==(30,10,40,40) and q.nodes[n['img_return']]['style']=='default'
blank(q); bg(q,win); ramp=[b for b in q.bands if b[2]==375]; assert [b[:5] for b in ramp]==[(0,0,375,59,color_t(0x1c1c1c)),(0,59,375,1,color_t(0x333333))] and 'widget_paint' not in [c[0] for c in q.calls]
assert [d[1][:2] for d in q.image_draws]==[(42,18),(72,15),(87,15),(301,15),(82,22)] and [q.text(c[2]) for c in q.calls if c[0]=='widget_load_image'][0]=='classic_light_kb_back'
f,ctx=next((f,c) for t,f,c in q.nodes[kroot]['handlers'] if t==O['EVT_DESTROY']); q.call(address=f,args=(ctx,q.event,0,0),gap=0)
assert sb(q,n['list_item_search'])==(24,33,327,30) and q.nodes[n['view_navbar']]['visible']==0; blank(q); bg(q,kroot); assert not q.bands; passed()
# Every Search row site holds the set's value, Row Art off too, and stock's under Minimal.
SEARCH_SITES={0x49d5f0:52,0x49e930:52,0x49f4a0:52,0x49d628:52,0x49e968:52,0x49f4dc:52,0x49f87c:52,0x49cf58:52,0x49d044:52,0x49d7ac:52,0x49eaf0:52,0x49f2e4:52,0x49cf60:0,0x49d7fc:1,0x49eb40:1,0x49d7f0:28,0x49eb34:28,0x49d8a4:29,0x49eba8:29,0x49d898:20,0x49eb9c:20}
STOCK_SITES={0x49d5f0:78,0x49e930:78,0x49f4a0:78,0x49d628:70,0x49e968:70,0x49f4dc:70,0x49f87c:70,0x49cf58:70,0x49d044:70,0x49d7ac:70,0x49eaf0:70,0x49f2e4:70,0x49cf60:50,0x49d7fc:11,0x49eb40:14,0x49d7f0:24,0x49eb34:24,0x49d8a4:41,0x49eba8:41,0x49d898:16,0x49eb9c:16}
imm=lambda m,a: m.get(a)&0xffff
for boot in (classic_light_on,lambda k: classic_light_on(k,'0')):
    k=boot(Machine()); assert {a:imm(k,a) for a in SEARCH_SITES}==SEARCH_SITES
for t_ in '0':
    k=Machine(); k.config.update(THEME=t_); assert {a:imm(k,a) for a in STOCK_SITES}==STOCK_SITES
passed()
# Stock's Songs builder under Classic: rows at 52, two lines of text, the title 28 px and the second line 17, each box holding its font; under Minimal, stock's rows of 78.
k=search_rows(classic_light_on); button,=[n_ for n_,v in k.nodes.items() if v['type']=='button']; native_row_layout(k,button); kids=k.nodes[button]['children']
items=[n_ for n_,v in k.nodes.items() if v['type']=='list_item']; assert [signed(k.get(i+O['W_H'])) for i in items]==[52] and signed(k.get(button+O['W_H']))==52
info=next(c for c in kids if k.nodes[c]['type']=='view'); title,meta=k.nodes[info]['children'][:2]
assert k.nodes[kids[0]]['visible']==0 and k.nodes[title]['style:normal:font_size']==28 and k.nodes[meta]['style:normal:font_size']==17 and k.nodes[title]['style:normal:font_name']=='classic-light'
assert wbox(k,title)[1]==1 and wbox(k,title)[3]==28 and wbox(k,meta)[1]==29 and wbox(k,meta)[3]==20; passed()
# ... a row with stock's chevron last (Artists, Albums, Genres): its text ends before the chevron at 323; with none, at the set's 350.
k=search_rows(classic_light_on); button,=[n_ for n_,v in k.nodes.items() if v['type']=='button']; native_row_layout(k,button); info=next(c for c in k.nodes[button]['children'] if k.nodes[c]['type']=='view')
sr_end=lambda: signed(k.get(info+O['W_W']))
sr_w=sr_end(); sr_into=k.node('image','img_into',image='list_into'); k.nodes[button]['children'].append(sr_into); k.word(sr_into+O['W_PARENT'],button); k.word(sr_into+O['W_W'],50); k.word(sr_into+O['W_H'],52); native_row_layout(k,button)
assert sr_w-sr_end()==40,(sr_w,sr_end()); passed()
k=search_rows(lambda k: k.config.update(THEME='0')); button,=[n_ for n_,v in k.nodes.items() if v['type']=='button']; items=[n_ for n_,v in k.nodes.items() if v['type']=='list_item']
assert [signed(k.get(i+O['W_H'])) for i in items]==[78] and signed(k.get(button+O['W_H']))==70; passed()
# Boxes hold their fonts and nothing crosses the glass: every rect above, at y 280 for the hint.
RECTS=[(226,0,48,26),(278,7,10,11),(294,7,26,13),(16,44,343,128),(16,186,343,84),(29,54,96,96),(134,44,219,116),(28,198,60,60),(100,202,245,28),(100,229,245,22),(172,281,30,16),
       (42,18,13,24),(72,15,244,30),(5,104,68,50),(302,212,68,50),(55,266,68,50),(24,33,327,30),(24,71,327,30),(0,108,375,1)]
def clear_glass(x,y,w,h):
    return x==0 and w==375 or (corner_inset(y)<=x and corner_inset(y+h-1)<=x and x+w<=375-max(corner_inset(y),corner_inset(y+h-1)))
assert not [r for r in RECTS if not clear_glass(*r)],[r for r in RECTS if not clear_glass(*r)]
for h,px in ((25,22),(26,13),(116,112),(168,166),(28,27),(22,21),(30,26),(28,27),(20,17),(30,21),(48,27),(48,24)): assert h>px
cf=TTFont(CLASSIC_LIGHT_FONT_SRC,lazy=True); cs=lambda px: px/(cf['hhea'].ascent-cf['hhea'].descent); adv=lambda s: sum(cf['hmtx'][cf.getBestCmap()[ord(c)]][0] for c in s)
assert adv('23:58')*cs(112)<=219 and adv('23:58')*cs(166)<=343 and adv('Genres')*cs(21)<=81; passed()
# Minimal: stock's clock format, stock's layout (Large as today), the keyboard and Search as today, no images.
for t_ in '0':
    lk=built_with(lock_machine,dict(THEME=t_,LOCKCLOCK='1'))
    d=lk.node('digit_clock','clock_date'); d_=lk.node('digit_clock','clock_time'); pc=lk.node('label','label_battery'); bt_=lk.node('image','img_battery'); inf=lk.node('view','view_timeinfo',[d_,pc,bt_,d]); im=lk.node('image','img_screensaver'); lk.nodes[d]['format']='Y-MM-DD'
    lk.top=lk.node('window','saverscreen_page',[lk.node('gesture','app_gesture',[im,inf])]); parents(lk,lk.top); lk.call(address=HOOKS['saverscreen_page_init'][0],args=(lk.top,0,0,0),gap=0)
    blank(lk); lk.call(address=HOOKS['widget_on_paint_border'][0],args=(im,lk.canvas,0,0),gap=0)
    assert lk.nodes[d]['format']=='Y-MM-DD' and not lk.image_draws and not lk.bands and wbox(lk,d_)[2:]==(375,124) and lk.nodes[d_]['style:normal:font_size']==116 and not [t for t in lk.timers.values() if t[1]==payload_syms['info_tick']]
    k_,root,keys,cand=kb_new('1',t_); blank(k_); bg(k_,keys['opt:abc']); assert key_ink(k_)>>24==0xff; bg(k_,root); assert not k_.bands and 'style:normal:bg_color' not in k_.nodes[cand]
    q,win,n=search_new('1',t_); blank(q); bg(q,win); bg(q,n['tab_button_group'])
    assert not q.image_draws and not q.bands,(q.image_draws,q.bands)
    assert 'widget_paint' not in [c[0] for c in q.calls] and q.nodes[n['view_navbar']]['visible']==1 and wbox(q,n['tab_control'])[1]==0 and 'style:normal:bg_color' not in q.nodes[n['btn_track']] and q.nodes[q.bar_title].get('text')!='Search'
    passed()

# The power poll, on the UI loop. Charge limit: the charger stops (switch_charge_enable(0), the
# active-low charge enable) at CHARGE_STOP, again whenever it charges meanwhile, and is handed
# back at CHARGE_RESUME: on, or USB mode's own choice while its page is open. Every CHARGE_POLL_MS.
m=PowerMachine({'CHARGELIMIT':'1'})
for pct,charging,want in ((79,2,[]),(80,2,[0]),(79,0,[]),(78,2,[0]),(76,0,[]),(75,0,[1]),(79,2,[])):
    level(m,pct,charging); assert m.pass_()[0]==want,(pct,charging); passed()
level(m,90); assert m.pass_(O['CHARGE_POLL_MS']-1)[0]==[] and m.pass_(1)[0]==[0]; passed()  # polled, not every pass
m.open_pages=['usbmode_page']; m.byte(syms['g_usbdac_chargeflag'],0); level(m,70); assert m.pass_()[0]==[0]; passed()
m=PowerMachine(); level(m,95,2); assert m.pass_()[0]==[]; passed()  # the limit off: stock charges
# The same for the other presses that start a job: Network Update's download, an Apps install and
# Download Album Lyrics each start once, not cancelled by the held press ("Cancelling…").
m=SmartRadio(); resume=int(manifest['patch_symbols']['stock_fwupdate_trampoline'],16); m.handlers[resume]='stock_fwupdate'
m.u.hook_add(UC_HOOK_CODE,m.hook,begin=resume,end=resume); m.mock('strcpy@GLIBC_2.0','widget_set_tr_text')
m.word(syms['g_power_capacity'],80)  # Network Update's own battery check passes
view=m.node('scroll_view','scroll_view_fwupdate'); m.top=m.node('window','fwupdate_page',[view])
for i in range(2):
    row=m.node('list_item'); m.nodes[view]['children'].append(row); assert m.call(address=0x4c8760,args=(row,i,0,0),gap=0)==0
assert m.call(address=HOOKS['systemset_fwupdate_page_init'][0],args=(m.top,5,0,0),gap=0,count=5_000_000)==0
online=m.nodes[m.nodes[view]['children'][1]]['children'][0]; label=m.nodes[online]['children'][0]
m.poll(1); m.poll(SW_IDLE); assert m.flag()==0; m.nodes[m.wm]['children']=[m.top]
def nu_press():
    f,ctx=[(f,c) for t,f,c in m.nodes[online]['handlers'] if t==O['EVT_CLICK']][-1]
    assert m.call(address=f,args=(ctx,m.event,0,0),gap=0,count=5_000_000)==0
nu_press(); assert m.toasts[-1][3]==SW_WAIT and not m.threads
m.advance(500); m.link=1; nu_press(); assert m.toasts[-1][3]==SW_WAIT and not m.threads
m.advance(500,clear=False); assert len(m.threads)==1 and m.nodes[label]['text']=='Checking…'; passed()
m=SmartShelf({SOURCES_LIST:bytearray((ROOT/'sources.list').read_bytes())}); m.rockbox_mode=0
m.poll(1); m.poll(SW_IDLE); assert m.flag()==0
apps_open(m); m.nodes[m.wm]['children']=[m.page]
deezer=(m.labels().index('Deezer')-1)//2; m.row(deezer); assert m.toasts[-1][3]==SW_WAIT and not m.threads
m.advance(500); m.link=1; m.row(deezer); assert m.toasts[-1][3]==SW_WAIT and not m.threads
m.advance(500,clear=False); assert len(m.threads)==1 and m.labels()[2*deezer+2]=='Checking…'; passed()
m=SmartAlbumLyrics(); button=m.nodes[m.more()[5]]['children'][0]; label=m.nodes[button]['children'][1]
m.found=[m.song('T1'),m.song('T2')]
for ms in (1,SW_IDLE):  # power_poll's: its settings, then Smart Wi-Fi's
    m.now+=ms; m.call(address=payload_syms['pod_settings'],args=(0,0,0,0),gap=0); m.call(address=payload_syms['smart_poll'],args=(0,0,0,0),gap=0)
assert m.flag()==0; m.nodes[m.wm]['children']=[m.top]
def al_press():
    f,ctx=m.handler(button,O['EVT_CLICK']); assert m.call(address=f,args=(ctx,m.event,0,0),gap=0,count=5_000_000)==0
al_press(); assert m.toasts[-1][3]==SW_WAIT and not m.threads
m.advance(500); m.link=1; al_press(); assert m.toasts[-1][3]==SW_WAIT and not m.threads
m.advance(500,clear=False); assert len(m.threads)==1 and m.nodes[label]['text']=='Downloading 1 of 2'; passed()

# M4B is spoken audio anywhere, at short duration; persistence and CUE rules stay shared.
for path in ('/mnt/mmc/Novel.m4b','/mnt/mmc/Music/Novel.M4B','/mnt/mmc/Novel.m4B'):
    m=ResumeMachine(); r=m.items(m.get(syms['mcl_pdeqplaylist']))[0]
    m.word(r+O['REC_PATH'],m.string(path)); plays_on(m,0,200,pos=0,n=110)
    assert m.places()==[(fnv(path),61)] and '/mnt/data/ringnav-plays' not in m.files and '/mnt/mmc/.q2/data/scrobbler.log' not in m.files
    m.poll(110,200,n=3)
    files=m.files
    m=ResumeMachine(files); r=m.items(m.get(syms['mcl_pdeqplaylist']))[0]; m.word(r+O['REC_PATH'],m.string(path))
    m.poll(0,200,pos=0,n=2); plays_on(m,1,200,n=2); assert m.seeks==[110]
    m.poll(195,200,n=3); assert not m.places()
    passed()
m=ResumeMachine(); r=m.items(m.get(syms['mcl_pdeqplaylist']))[0]
m.word(r+O['REC_PATH'],m.string('/mnt/mmc/cue.m4b')); m.word(r+O['REC_CUE_START'],200)
plays_on(m,0,200,pos=0,n=110); assert m.places()==[(fnv('/mnt/mmc/cue.m4b'),261)] and not m.seeks; passed()  # its file's place

# Mock only player endpoints, exercising the actual routing and ear/AVRCP state machine.
for owner in (1,4):
    m=HeadsetMachine(owner); m.byte(syms['g_backlight_status'],0)
    m.ears(3); assert m.playing and not m.actions
    m.ears(2); assert not m.playing and m.actions==[(owner,'pause')]
    m.command(201); m.command(164); assert not m.playing and len(m.actions)==1
    m.ears(0); m.ears(1); assert not m.playing  # other bud alone does not resume
    m.ears(3); assert m.playing and m.actions[-1]==(owner,'play')
    m.ears(2); m.fn('headset_manual'); m.ears(3); assert not m.playing
    m=HeadsetMachine(owner); m.ears(3); m.command(201); m.ears(2); m.ears(3); assert m.playing
    m=HeadsetMachine(owner); m.ears(0); m.ears(3); assert not m.playing  # initial report establishes state
    m=HeadsetMachine(owner); m.ears(3); m.ears(2); m.owner=1 if owner!=1 else 4; m.ears(3); assert not m.playing
    m=HeadsetMachine(owner); m.ears(3); m.ears(2)
    if owner!=1: m.session+=1
    else: m.word(O['MCL_POS'],1)
    m.ears(3); assert not m.playing
    m=HeadsetMachine(owner); m.command(163); m.command(163,gap=1); assert len(m.actions)==1
    m.command(165); assert len(m.actions)==2 and all(a[0]==owner for a in m.actions)
    passed()
m=HeadsetMachine(); good=bytes([4,0,4,0,6,0,0,2])
for packet in (b'',good[:7],good+b'\0',bytes([4,0,4,0,6,0,3,0]),bytes([4,1,4,0,6,0,0,0])):
    p=m.alloc(max(1,len(packet))); m.u.mem_write(p,packet)
    assert m.call(address=payload_syms['ringnav_aap_parse'],args=(p,len(packet),0,0),gap=0)==0
p=m.alloc(8); m.u.mem_write(p,good); assert m.call(address=payload_syms['ringnav_aap_parse'],args=(p,8,0,0),gap=0)==2; passed()
# on_wm_idle_status's player_mainscheduling (its status round trip) runs every MAINSCHEDULING_MS, a second
# while dark with nothing playing, or dark mid-track.
from build import MAINSCHEDULING_CALL
assert struct.unpack_from('<I',demo,fileoff(demo,MAINSCHEDULING_CALL[0]))[0]==jal(payload_syms['ringnav_mainscheduling'])
m=Machine()
def scheduled(): return sum(c[0]=='player_mainscheduling' for c in m.calls)
def schedule(): m.call(address=payload_syms['ringnav_mainscheduling'],args=(0,0,0,0),gap=0,clear=False)
for wait,runs in ((0,1),(50,0),(50,1),(99,0),(1,1)):
    m.now+=wait; m.calls=[]; schedule(); assert scheduled()==runs,(wait,runs)
m.word(payload_syms['dark_quiet'],1); m.now+=100; m.calls=[]; schedule(); assert scheduled()==0
m.now+=900; schedule(); assert scheduled()==1; m.word(payload_syms['dark_quiet'],0)
# Playing, from a second before the track's end (player_playtime_and_length: 225 s) until
# MAINSCHEDULING_END_MS after, every pass: a change without Gapless starts as soon as stock's did.
# Paused there, it stays paced.
m.handlers.pop(syms['mclGetPlayStatus']); m.word(PLAY_STATUS,2)
m.playtime=223; m.now+=100; schedule(); m.calls=[]; m.now+=10; schedule(); assert scheduled()==0
m.playtime=224; m.now+=10; m.calls=[]; schedule(); schedule(); assert scheduled()==2
del m.playtime; m.now+=1900; schedule(); m.calls=[]; m.now+=10; schedule(); assert scheduled()==1
m.now+=90; m.calls=[]; schedule(); assert scheduled()==0
m.playtime=224; m.word(PLAY_STATUS,3); m.now+=100; schedule(); m.calls=[]; m.now+=10; schedule()
assert scheduled()==0; passed()
# Dark and playing, a second apart from a track's second 2 while more than MAINSCHEDULING_NEAR_S (7 s)
# of a known length remain; stock's 100 ms again from there (Gapless's next file goes under 6 s from
# the end), and for a track that short, an unknown length, its first seconds, paused or lit.
m.byte(syms['g_backlight_status'],0); m.word(PLAY_STATUS,2); m.playtime=100; m.now+=5000; schedule()
for wait,runs in ((100,0),(899,0),(1,1),(100,0)):
    m.now+=wait; m.calls=[]; schedule(); assert scheduled()==runs,(wait,runs)
m.playtime=217; m.now+=100; m.calls=[]; schedule(); assert scheduled()==0  # 8 s left
m.playtime=218; m.calls=[]; schedule(); assert scheduled()==1              # 7 s left: at once
m.now+=99; m.calls=[]; schedule(); assert scheduled()==0
m.now+=1; m.calls=[]; schedule(); assert scheduled()==1
def paced(): # 100 ms apart, not a second
    m.now+=5000; schedule(); m.now+=100; m.calls=[]; schedule(); return scheduled()==1
m.playtime=2; m.length=6; assert paced()                                     # a 6 s file
m.length=0; assert paced(); del m.length                                     # no length known
m.playtime=1; assert paced()                                                 # a track's first seconds
m.playtime=100; m.word(PLAY_STATUS,3); assert paced(); m.word(PLAY_STATUS,2) # paused
m.byte(syms['g_backlight_status'],1); assert paced()                         # lit
m.byte(syms['g_backlight_status'],0); m.word(payload_syms['dark_quiet'],1)   # quiet: a second still
m.now+=5000; schedule(); m.now+=100; m.calls=[]; schedule(); assert scheduled()==0
m.word(payload_syms['dark_quiet'],0); m.byte(syms['g_backlight_status'],1); del m.playtime; passed()

# Chapter subprocess syscalls use Linux o32 and pass the filename through argv.
for name,number,args,error in (('chapter_pipe2',4328,(0x1001000,0x80000,0,0),False),
                                ('chapter_pipe2',4328,(0x1001000,0x80000,0,0),True),
                                ('chapter_kill',4037,(123,9,0,0),False),
                                ('chapter_execv',4011,(0x1001000,0x1002000,99,0),False)):
    m=Machine(); seen=[]
    def chapter_syscall(u,interrupt,unused):
        seen.append((u.reg_read(UC_MIPS_REG_V0),*[u.reg_read(r) for r in REGS[:3]]))
        u.reg_write(UC_MIPS_REG_A3,int(error)); u.reg_write(UC_MIPS_REG_V0,13 if error else 0)
    m.u.hook_add(UC_HOOK_INTR,chapter_syscall)
    result=m.call(address=payload_syms[name],args=args,gap=0)
    assert result==(-1 if error else 0)
    assert seen==[(number,args[0],args[1],0 if name=='chapter_execv' else args[2])]; passed()

for ext,shown in (('m4b',True),('M4B',True),('M4b',True),('mp3',False),('m4b.mp3',False)):
    m=playing_menu(); r=m.items(m.get(syms['mcl_pdeqplaylist']))[1]
    m.word(r+O['REC_PATH'],m.string('/p/book.'+ext))
    m.press(6000); assert m.hold()==11 and ('Chapters' in m.labels())==shown; passed()
# A spoken file in any format has Chapters (ffmpeg reads ID3, FLAC and Ogg chapters too); a CUE track
# other than an M4B's doesn't, the first (start 0, end set) included, as its sheet lists them.
for path,cue,end,shown in (('/mnt/mmc/Audiobooks/Book/01.mp3',0,0,True),('/mnt/mmc/podcasts/Show/e.MP3',0,0,True),
                           ('/mnt/mmc/AUDIOBOOKS/b.flac',0,0,True),('/mnt/mmc/Music/book.mp3',0,0,False),
                           ('/mnt/mmc/AudiobooksX/b.mp3',0,0,False),('/p/Audiobooks/b.mp3',0,0,False),
                           ('/mnt/mmc/Audiobooks/b.mp3',10,0,False),('/mnt/mmc/Audiobooks/b.mp3',0,300,False),
                           ('/p/b.m4b',10,0,True),('/p/b.m4b',0,300,True)):
    m=playing_menu(); r=m.items(m.get(syms['mcl_pdeqplaylist']))[1]
    m.word(r+O['REC_PATH'],m.string(path)); m.word(r+O['REC_CUE_START'],cue); m.word(r+O['REC_CUE_END'],end)
    m.press(6000); assert m.hold()==11 and ('Chapters' in m.labels())==shown,path; passed()
# An M4B CUE track: rows on the track's clock (playtime 70 is CUE-relative), as the seek is. The chapter
# playing at the cue start shows at 0:00 and earlier ones go; from the cue end on, none.
for cue,end,want,gone,index,to in ((70,0,('Chapter 2','0:00:00','日本語','0:00:50'),'Opening',1,50),
                                   (50,100,('Opening','0:00:00','Chapter 2','0:00:10'),'日本語',1,10)):
    m=ChapterMachine(); m.word(m.track+O['REC_CUE_START'],cue); m.word(m.track+O['REC_CUE_END'],end)
    m.open_chapters(); m.advance(50); view=m.find('scroll_view'); m.paint(view)
    assert all(t in m.texts() for t in want) and gone not in m.texts() and len(m.rows())==2,m.texts()
    assert m.nodes[view]['_ringnav_index']==index
    m.choose(index)
    assert [(c[0],c[1]) for c in m.calls if c[0] in ('player_seek_time','mclSetSeek')]==[('player_seek_time',to)]
    passed()
m=ChapterMachine(path='/mnt/mmc/Audiobooks/Book ; $x/01.mp3'); m.open_chapters(); m.advance(50)
assert 'Chapter 2' in m.texts() and '日本語' in m.texts(); passed()
for state in (2,3):
    m=ChapterMachine(); m.word(0xa55cc4,state); m.open_chapters()
    assert 'Loading chapters…' in m.texts()
    m.advance(50); view=m.find('scroll_view'); m.paint(view)
    assert m.nodes[view]['_ringnav_index']==1
    assert 'Chapter 2' in m.texts() and '0:01:00' in m.texts() and '日本語' in m.texts()
    m.choose(2)
    seeks=[c for c in m.calls if c[0] in ('player_seek_time','mclSetSeek','mclSetResume')]
    assert [(c[0],c[1]) for c in seeks]==[('player_seek_time' if state==2 else 'mclSetSeek',120)]
    assert any(c[0]=='navigator_back' for c in m.calls); passed()
# A book whose MP4 index would not fit in RAM: a toast, and no ffmpeg.
m=ChapterMachine(); m.fits=0; m.press(6000); assert m.hold()==11; m.release()
m.pick(m.labels().index('Chapters')); m.advance(0)
assert m.nodes[m.top]['name']!='chapters_page' and m.toasts[-1][3]=='Too long to read chapters on the Q2'; passed()
m=ChapterMachine(); m.open_chapters(); m.advance(50); m.word(O['MCL_POS'],2); m.choose(1)
assert not any(c[0] in ('player_seek_time','mclSetSeek') for c in m.calls)
assert any(c[0]=='navigator_back' for c in m.calls); passed()
for count,failed,title in ((0,False,'No embedded chapters'),(0,True,'Could not read chapters')):
    m=ChapterMachine(count,failed); m.open_chapters(); m.advance(50)
    assert title in m.texts() and not m.rows(); passed()
# An empty page under Classic, one per module: the message stays as the first line, and the bar reads the page's name.
for count_failed,title in (((0,False),'No embedded chapters'),((0,True),'Could not read chapters')):
    m=classic_light_new(ChapterMachine,count=count_failed[0],failed=count_failed[1]); ebar=page_bar(m); m.open_chapters(); m.advance(50); shows_empty(m,ebar,title,'Chapters'); passed()
m=classic_light_new(ShuffleMachine); ebar=page_bar(m); empty_row(m); shows_empty(m,ebar,'No plays yet','Most Played'); passed()
m=classic_light_new(SpotMachine,files={}); ebar=page_bar(m); erows=stream_rows(m); f,ctx=m.handler(erows['Tidal Downloads'],O['EVT_CLICK']); m.call(address=f,args=(ctx,m.event,0,0),gap=0,count=5_000_000); shows_empty(m,ebar,'Download Playing Songs','Tidal Downloads'); passed()  # no songs: Download All's row alone, the bar the page's name
m=classic_light_new(CoverflowMachine,page='playing_page',pos=0); ebar=page_bar(m); q=m.deque([m.song('A')]); m.word(syms['mcl_pdeqplaylist'],q); m.word(O['MCL_POOL'],m.deque([0],'int')); assert m.call(address=payload_syms['playback_set'],args=(0,1,0,0),gap=0)==1
m.word(O['MCL_POS'],1); m.call(address=payload_syms['up_next'],args=(0,0,0,0),gap=0); m.page=m.top; shows_empty(m,ebar,'Nothing to play next','View Queue'); passed()  # no track playing: no rows
m=ChapterMachine(ready=False); m.open_chapters(); m.advance(50)
f,ctx=m.handler(m.page,O['EVT_DESTROY']); m.call(address=f,args=(ctx,m.event,0,0),gap=0)
assert m.cancelled==1
m.advance(50); assert m.freed==1 and not m.timers; passed()

# Centre/wheel and touch reach the same guarded row handler.
for touch in (False,True):
    m=ChapterMachine(); m.open_chapters(); m.advance(50); view=m.find('scroll_view'); m.paint(view)
    if touch:
        m.choose(2)
    else:
        assert m.call(O['KEY_NEXT'],gap=0)==11
        assert m.nodes[view]['_ringnav_index']==2
        m.on_click=lambda w,e: m.nested(m.handler(w,O['EVT_CLICK'])[0],m.handler(w,O['EVT_CLICK'])[1],e)
        assert m.confirm()==11
    assert any(c[0]=='player_seek_time' and c[1]==120 for c in m.calls); passed()

class ChapterResumeMachine(ChapterMachine):
    def __init__(self):
        super().__init__()
        self.files=resume_place(85,'/mnt/mmc/Book ; $x.M4B'); self.open={}; self.play=(0,225)
        self.seeks=[]; self.opens=self.renames=0; self.epoch=1700000000
        self.handlers[sleep_hook+12]='stock_sleep'
        for name in ('fopen@GLIBC_2.2','fread@GLIBC_2.0','fwrite@GLIBC_2.0','fclose@GLIBC_2.2',
                     'rename@GLIBC_2.0','access@GLIBC_2.0','time@GLIBC_2.0',
                     'player_playtime_and_length','player_seek_time'):
            self.handlers[syms[name]]='r:'+name
        self.handlers[payload_syms['stock_seek_time_trampoline']]='r:player_seek_time'
    def hook(self,u,address,size,unused):
        if self.handlers.get(address,'').startswith('r:'): return ResumeMachine.hook(self,u,address,size,unused)
        return super().hook(u,address,size,unused)
    poll=ResumeMachine.poll
for polls in (0,1,2):  # before first resume poll, during settling, or with a restore pending
    m=ChapterResumeMachine()
    if polls: m.poll(0,225,pos=1,n=polls)
    m.open_chapters(); m.advance(50); m.choose(0)
    assert m.seeks==[0]
    m.poll(0,225,n=2); m.poll(1,225,n=3)
    assert m.seeks==[0], (polls,m.seeks); passed()

# Stream threads (tidal.c): Tidal's poll always parks on its gate, lit or dark, whatever the queue;
# a Tidal track asked for posts it once stock's get_tidal_trackurl has run. Baidu's poll only ever
# waits, so it never wakes.
m=Machine(); m.mock('usleep@GLIBC_2.0','sem_wait@GLIBC_2.2','sem_post@GLIBC_2.2')
m.handlers[payload_syms['stock_tidaltrack_trampoline']]='stock_tidaltrack'
def stream_calls(name,*args):
    m.calls=[]; m.call(address=payload_syms[name],args=(*args,0,0,0,0)[:4],gap=0,clear=False)
    return [c[0].split('@')[0] for c in m.calls]
for lit,queue in ((1,0x20),(0,0xf001),(0,0x20)):
    m.byte(syms['g_backlight_status'],lit); m.word(O['MCL_TYPE'],queue)
    assert stream_calls('ringnav_tidal_poll',196608)==['sem_wait']
# under tidal.c's lock first: a song Download All had asked the thread for gives way to the one to play
assert stream_calls('ringnav_tidal_track')==['pthread_mutex_lock','pthread_mutex_unlock','stock_tidaltrack','sem_post']
assert stream_calls('ringnav_baidu_poll',10000)==['sem_wait']
passed()

# EQ per Output (headset.c eq_output_key): what plays names the output; nothing is asked while the
# setting is off, and with no output in use the EQ stays where it is.
for kw,want in ((dict(headset=0,po=1),['3.5mm']),(dict(headset=1,bal=1),['4.4mm']),(dict(headset=1,po=1,bal=1),['4.4mm']),
                (dict(headset=0,po=1,bal=1),['3.5mm']),(dict(headset=0),[]),(dict(headset=1),[]),(dict(headset=0,bal=1),[]),
                (dict(way=2,headset=3),['usb']),(dict(way=2,headset=3,po=1),['usb']),
                (dict(way=1,headset=2,links=[(a_mac,3)]),[a_mac]),
                (dict(way=1,headset=2,links=[(a_mac,3),(b_mac,5)]),[a_mac]),(dict(way=1,headset=2,links=[(a_mac,5)]),[]),
                (dict(way=1,headset=2),[]),(dict(headset=0,po=1,on=0),[])):
    assert EqOutputMachine(**kw).poll()==want,kw
m=EqOutputMachine(headset=0,po=1); m.poll(); m.call(address=payload_syms['headset_eq_poll'],args=(0,0,0,0),gap=100); assert m.keys==['3.5mm']; passed()
# Advanced EQ's row (peq_ui.c): off unless set, and turning it off forgets whose EQ plays.
for config,on in (({},0),({'EQOUTPUT':'1'},1)):
    m=EqRowMachine(); m.config.update(config); m.handlers[payload_syms['eq_output_forget']]='eq_output_forget'
    assert m.call(address=payload_syms['pod_value'],args=(POD['POD_EQ_OUTPUT'],0,0,0),gap=0)==on,config
    m.calls=[]; m.call(address=payload_syms['ringnav_eq_output_toggle'],args=(0,0,0,0),gap=0)
    assert [(c[1],m.text(c[2]),m.text(c[3])) for c in m.calls if c[0]=='write_int_config']==[(1-on,'Q2POD','EQOUTPUT')],config
    assert m.forgets==on and m.call(address=payload_syms['pod_value'],args=(POD['POD_EQ_OUTPUT'],0,0,0),gap=0)==1-on,config
passed()

# Light Mode's inverse flip (Cover Flow's panel ink in coverflow.c, the pop-up band in games.c's popup_env) follows the scheme's paper and ink, clamped as tools/theme.py's;
# Classic's flip returns a face's grey exactly; dark: v itself.
for own,v,want in ((False,0x40,(0xf4-0x40)*255//(0xf4-0x16)),(False,0x10,255),(False,0xf8,0),(True,0x40,0xbf),(True,0,0xff),(True,0xff,0)):
    um=Machine(); um.config.update(THEME='0',LIGHT='1')
    if own: classic_light_on(um)
    assert um.call(address=payload_syms['unflip'],args=(v,0,0,0),gap=0)==want,(own,v)
um=Machine(); um.config.update(THEME='1',LIGHT='1'); classic_light_on(um); face=um.call(address=payload_syms['unflip'],args=(0xf2,0,0,0),gap=0)
assert um.call(address=payload_syms['ui_ink'],args=(0xff000000|face*0x010101,0,0,0),gap=0)&0xffffffff==0xfff2f2f2
um=Machine(); um.config.update(THEME='0',LIGHT='0'); assert um.call(address=payload_syms['unflip'],args=(0x40,0,0,0),gap=0)==0x40; passed()
# Classic's scrollbar: a thumb alone, no track, 4 px wide and 2 px in from the list's right edge, its ends round
# (their corner pixels at a radius 2 corner's coverage); in proportion to the page and at its place, clear of the glass
# (from screen y 59 to 261), over the rows. Stock's bar is clear. Its own h is not the list's: a list of 96 under a bar of 240.
m_,parent,bar=sb_machine(True,960,480); before=m_.lcd_colors()
assert sb_drawn(m_,parent)==sb_thumb(40,16,0x8f98a8)  # the 16 px floor, halfway
assert m_.lcd_colors()==before
assert sb_stock(m_,bar)==0x808080 and sb_stock(m_,bar,'bg_color')==0x808080; passed()
# Its length is the page's share of the whole content: 96 of 480 is 19 rows of the 96 px track, and at the content's
# last value it ends with the track.
m_,parent,bar=sb_machine(True,480,240); assert sb_drawn(m_,parent)==sb_thumb(38,19,0x8f98a8)
m_.word(bar+O['BAR_VALUE'],480); assert sb_drawn(m_,parent)==sb_thumb(77,19,0x8f98a8); passed()
# The dark half (LIGHT=0).
m_,parent,bar=sb_machine(True,960,480,'0'); assert sb_drawn(m_,parent)==sb_thumb(40,16,0x6e7380); passed()
# The longest thumb, content just over the list on a track of 202: its ends and one fill, inside the instruction cap; five rows has a middle of one.
m_,parent,bar=sb_machine(True,257,0,y=26,h=256); assert sb_drawn(m_,parent)==sb_thumb(33,201,0x8f98a8); passed()
m_,parent,bar=sb_machine(True,960,0,y=256); assert sb_drawn(m_,parent)==sb_thumb(0,5,0x8f98a8); passed()
# A huge list doesn't overflow: halfway and the end of 100 M px, on the 96 px track; a value past its range stays on the track.
m_,parent,bar=sb_machine(True,100_000_000,50_000_000); assert sb_drawn(m_,parent)==sb_thumb(40,16,0x8f98a8)
m_.word(bar+O['BAR_VALUE'],100_000_000); assert sb_drawn(m_,parent)==sb_thumb(80,16,0x8f98a8)
m_.word(bar+O['BAR_VALUE'],(-20)&0xffffffff); assert sb_drawn(m_,parent)==sb_thumb(0,16,0x8f98a8); passed()
# Its ends stop at the glass: a list from screen y 30 starts the track at 59, 29 rows into the list; one running to 296
# ends it at 261; a track shorter than the floor is the whole thumb.
m_,parent,bar=sb_machine(True,960,0,y=30); assert sb_drawn(m_,parent)==sb_thumb(29,16,0x8f98a8); passed()
m_,parent,bar=sb_machine(True,960,960,y=200); assert sb_drawn(m_,parent)==sb_thumb(45,16,0x8f98a8); passed()
m_,parent,bar=sb_machine(True,960,960,y=250); assert sb_drawn(m_,parent)==sb_thumb(0,11,0x8f98a8); passed()
# A table_view's the same: stock's virtual height is its content, its own code run here: rows x row height, at least the client's h.
m_,parent,bar=sb_machine(True,960,480,table=True); sb_w=m_.nodes[parent]['children'][0]; assert m_.call(address=syms['table_client_get_virtual_h'],args=(sb_w,0,0,0),gap=0)==960,m_.call(address=syms['table_client_get_virtual_h'],args=(sb_w,0,0,0),gap=0)
assert sb_drawn(m_,parent)==sb_thumb(40,16,0x8f98a8),sb_drawn(m_,parent)
m_.word(sb_w+O['ROW_HEIGHT'],40); assert sb_drawn(m_,parent)==sb_thumb(48,16,0x8f98a8); passed()  # 800 of content moves the thumb: the row height is stock's, not the fixture's 48
# ... before its first scroll too: stock sets a table's bar only from its client's scroll, so its max is still none (Songs builds its bar in code), or an asset's 1000.
for at_rest in (0,1000):
    m_,parent,bar=sb_machine(True,960,0,table=True); m_.word(bar+O['BAR_MAX'],at_rest); assert sb_drawn(m_,parent)==sb_thumb(0,16,0x8f98a8)
    m_.word(bar+O['BAR_MAX'],960); assert sb_drawn(m_,parent)==sb_thumb(0,16,0x8f98a8)
m_,parent,bar=sb_machine(True,480,0,table=True); m_.word(bar+O['BAR_MAX'],0); assert sb_drawn(m_,parent)==sb_thumb(0,19,0x8f98a8); passed()
# Nothing scrolls, nothing drawn, though stock's max is never under the bar's own 240 (a 6-row menu); stock's bar stays clear.
for table in (False,True):
    m_,parent,bar=sb_machine(True,96,0,table=table); assert sb_drawn(m_,parent)==[]
    assert sb_stock(m_,bar)==0x808080; passed()
# A list with no bar, a bar that has no range yet, a track wholly under the glass: nothing, and no crash.
m_,parent,bar=sb_machine(True,960,0); m_.nodes[parent]['children']=m_.nodes[parent]['children'][:1]; assert sb_drawn(m_,parent)==[]
m_,parent,bar=sb_machine(True,960,0); m_.word(bar+O['BAR_MAX'],0); assert sb_drawn(m_,parent)==[]
m_,parent,bar=sb_machine(True,960,0,y=261); assert sb_drawn(m_,parent)==[]; passed()
# Minimal: nothing drawn, stock's bar keeps its colour.
m_,parent,bar=sb_machine(False,960,0); m_.config['THEME']='0'; assert sb_drawn(m_,parent)==[]
assert sb_stock(m_,bar)>>24==0xff; passed()
# New Playlist and Rename under Classic, as they load: stock's edit at the keyboard's field, stock's Return under the chevron,
# the status bar over the page's ramp, a field with no glass, a hint in the muted that holds in either half, and the bar's word.
def pl_box(name,item,edit,light='1'):
    q=built_with(LoadQueue,dict(THEME='1',LIGHT=light))  # stored before QueueMachine's constructor reads it
    q.mock('widget_paint'); classic_light_boot(q)
    n={}
    def add(kind,w,*kids): n[w]=q.node(kind,w,list(kids)); return n[w]
    win=q.node('dialog',name,[add('list_item',item,add('edit',edit)),add('image','img_return')])
    parents(q,win); q.word(win+O['W_PARENT'],q.wm); put(q,win,0,0,375,320); q.top=win; q.nodes[q.wm]=dict(type='window_manager',name='',children=[win],visible=1)
    q.bar_title=q.node('hscroll_label','label_title'); q.bar=q.node('window','system_bar',[q.bar_title]); q.word(q.bar+O['W_PARENT'],q.wm); q.word(syms['system_bar'],q.bar)
    ui_loaded(q,'dialog/'+name,win); q.image_size=(34,33); return q,win,n
for name,item,edit,title,tips in (('addplaylist_dialog','list_item_ssedit','ssedit','New Playlist','Playlist Name'),
                                  ('renameplaylist_dialog','list_item_edit','edit','Rename','Road Trip')):
    q,win,n=pl_box(name,item,edit)
    r=q.song('x'); q.word(r+O['REC_TITLE'],q.string('Road Trip')); q.word(syms['p_deque_playlist'],q.deque([q.song('y'),r])); q.word(0xa40e50,1)
    bg(q,q.bar); q.nodes[n[edit]]['tips']='stock'; q.advance(0,clear=False)  # stock's init wrote its own
    assert q.nodes[n[edit]]['tips']==tips and q.nodes[n[edit]]['style:empty:margin_left']==15
    assert sb(q,n[item])==sb(q,n[edit])==(72,28,244,30) and sb(q,n['img_return'])==(30,26,42,34) and q.nodes[n['img_return']]['style']=='default'
    assert q.nodes[n[item]]['style:normal:bg_color']==0 and q.nodes[q.bar_title]['text']==title
    blank(q); bg(q,win)
    assert [q.text(c[2]) for c in q.calls if c[0]=='widget_load_image']==['classic_light_kb_back','classic_light_field'] and ('widget_paint',q.bar) in [c[:2] for c in q.calls]
    rows=[b[1] for b in q.bands if b[2]==375 and b[3]==1]; assert rows==list(range(320)); passed()

# A long name's hint takes the size that fits, at the field's own width.
q,win,n=pl_box('renameplaylist_dialog','list_item_edit','edit')
r=q.song('x'); q.word(r+O['REC_TITLE'],q.string('Coding - Hacking Mode and Then Some')); q.word(syms['p_deque_playlist'],q.deque([r])); q.word(0xa40e50,0); q.advance(0,clear=False)
assert q.nodes[n['edit']]['style:empty:font_size']==214*100//(39*35+1); passed()

# More: its rows from the top under Classic, the row's whole width; Rename and Edit Playlist drill, Delete Playlist asks.
def pl_more():
    m=classic_light_new(PlaylistEditMachine); classic_light_boot(m,'1'); more=m.node('window','playlistsmore_page'); m.word(more+O['W_PARENT'],m.wm)
    m.word(more+O['W_W'],375); m.word(more+O['W_H'],290); m.top=more; m.stack.append(more); rows=[]
    for i,(item,name) in enumerate((('item_rename','label_rename'),('item_del','label_del'))):
        button=m.node('button'); label=m.node('hscroll_label',name); m.nodes[button]['children'].append(label); m.word(label+O['W_PARENT'],button)
        row=m.node('list_item',item,children=[button]); m.word(button+O['W_PARENT'],row); m.word(row+O['W_PARENT'],more); m.word(row+O['W_Y'],i*32); m.nodes[more]['children'].append(row); rows.append(row)
    m.call(address=HOOKS['localmusic_playlistsmore_page_init'][0],args=(more,0,0,0),gap=0)
    return m,more,rows
m,more,rows=pl_more(); added=m.nodes[more]['children'][-1]
assert wbox(m,added)[1]==64 and wbox(m,added)[3]==32
for row,mark in zip((rows[0],rows[1],added),(True,False,True)):
    button=m.nodes[row]['children'][0]; label=next(k for k in m.nodes[button]['children'] if m.nodes[k]['type']=='hscroll_label')
    assert wbox(m,button)==(0,0,375,32) and wbox(m,label)[0]==20
    last=m.nodes[row]['children'][-1]; assert (last!=button and m.nodes[last]['visible']==0 and wbox(m,last)[0]==302)==mark
passed()

# Add Songs: the bar holds the task's name and the list starts at its Search row, its long rows still only as selected.
m,more,rows=pl_more(); f,ctx=m.handler(m.nodes[m.nodes[more]['children'][-1]]['children'][0],O['EVT_CLICK'])
m.call(address=f,args=(ctx,m.event,0,0),gap=0); m.page=m.top; m.view=m.find('scroll_view')
m.choose(0); assert m.showlabels()[0]=='Search' and m.nodes[m.nodes[m.page]['children'][0]]['text']=='Add Songs'
assert any(c[0]=='hscroll_label_set_only_focus' for c in m.calls); passed()
# A cover picked for a song is sized into .downpic/<file name>.jpg, which stock names in
# 0x400 bytes: the thumbnailers' copy (ringnav_cover_copy, at COPY_CALLS) goes through its own whole .part. The CUE
# parser's conversion (ringnav_iconv_cmd_0x200) single-quotes its path within its 0x200 bytes.
dst='/mnt/mmc/.downpic/'+'y'*(0x3ff-22)+'.jpg'; other=dst[:0x20f]  # .part cut to the 0x210 bytes it once had
m=LyricSaveMachine({'/tmp/online/thumb3.jpg':LRC,other:b'other'}); cmd=m.alloc(0x61b)
m.call(address=payload_syms['ringnav_cover_copy'],args=(cmd,0x61b,0x7906ac,m.string('/tmp/online/thumb3.jpg')),stack=(m.string(dst),),gap=0)
assert m.text(cmd)==':' and m.files=={'/tmp/online/thumb3.jpg':LRC,other:b'other',dst:LRC}
cmd=m.alloc(0x200); m.call(address=payload_syms['ringnav_iconv_cmd_0x200'],args=(cmd,0x78a078,m.string("/mnt/mmc/$x/it's.cue"),0x791294),gap=0)
assert m.text(0x78a078)=='iconv -f unicodelittle -t utf-8 "%s" > %s'
assert m.text(cmd)=="iconv -f unicodelittle -t utf-8 '/mnt/mmc/$x/it'\\''s.cue' >/tmp/tempcue.cue"; passed()
# AirPlay's cover (coverflow_art.c ringnav_airplay_art, at airplaySetArtcoverInfo): stock keeps a name the receiver
# writes as /tmp/dirairplay/<name> and raises its changed flag; any other name leaves both as they were.
m=Machine(); good='cover-'+'0123456789abcdef'*2+'.png'
m.call(address=HOOKS['airplaySetArtcoverInfo'][0],args=(m.string(good),0,0,0),gap=0)
assert m.text(0xa55988)=='/tmp/dirairplay/'+good and m.get(0xa55b94)==1
m.word(0xa55b94,0); m.call(address=HOOKS['airplaySetArtcoverInfo'][0],args=(m.string('../../mnt/mmc/$(x).jpg'),0,0,0),gap=0)
assert m.text(0xa55988)=='/tmp/dirairplay/'+good and m.get(0xa55b94)==0; passed()

# A playlist cover's hold under Minimal: Import Playlists, the menu's last row, runs once the menu's dialog is destroyed
# and from the pass after (playlists_edit 2), as New Playlist does.
m=ClosingCoverMachine(); m.closing=[]; m.press(100); assert m.hold()==11 and m.release()==0; dlg=m.top
assert m.labels()[-1]=='Import Playlists'; m.pick(6); m.advance(0,clear=False); m.advance(0,clear=False)
assert m.closing==[dlg] and m.top==dlg and not m.edits,(m.closing,m.edits)
m.stack.remove(dlg); m.top=m.stack[-1]
for t,f,ctx in list(m.nodes[dlg].get('handlers',())):
    if t==O['EVT_DESTROY']: m.call(address=f,args=(ctx,m.event,0,0),gap=0,clear=False)
assert not m.edits; m.advance(0,clear=False)
assert m.edits==[2] and [o[0] for o in m.opened]==['dialog/sortselect_dialog'],(m.edits,m.opened); passed()
# ... which closes the covers and, from the pass after, clicks stock's own Import on the Playlists page under them: its
# question, then stock's importPlayList of the whole folder.
m=pl_edit(2,classic=False); assert m.shut==1 and m.top==m.page and len(m.confirms)==1 and m.imports==[None],(m.confirms,m.imports); passed()
# Compact (THEME 4), Modern on Classic's 32 px rows and a base for card themes: its first system_bar writes its own set
# (every pitch word 32) and loads its own bar; Appearance shows it with Modern's rows; the picker offers the four
# others, none ticked.
cm=Machine(); cm.config['THEME']='4'; cm.record_syscalls(); cm.handlers[int(manifest['patch_symbols']['stock_ui_load_trampoline'],16)]='stock_ui_load'
cm.call(address=HOOKS['ui_loader_load_widget_with_parent'][0],args=(cm.string('system_bar'),0,0,0),gap=0)
assert [cm.text(c[1]) for c in cm.calls if c[0]=='stock_ui_load']==['compact_system_bar'] and {cm.get(a)&0xffff for a,v in SITES.items() if v=='pitch'}=={32}
tramp={n:int(manifest['patch_symbols'][f'stock_{n}_trampoline'],16) for n in ('color','image','display')}  # display's, rebound since
m,view,_=display({'THEME':'4'})
assert [row_text(m,r) for r in m.nodes[view]['children']]==['Theme: Compact','Light Mode: Off','Accent: Graphite',
    'Rounded Corners','Home Screen','Status Bar','Now Playing','Reduce Motion','Show Both Ends']
assert [row_text(m,r) for r in m.nodes[display_page(m,DISPLAY_STATUS)]['children']]==[
    'Style: Theme','Battery: Icon','Time in Title: Only on Home','Show Wordmark: Off','Show Sample Rate']
m,view,_=display({'THEME':'4'},sub=4)
assert [row_text(m,r) for r in m.nodes[view]['children']]==['Minimal','Modern','Classic','Classic Modern'] and m.icons_set==['unselect']*4; passed()
# An installed theme picked (theme_pick.c): its copy, Slate on Compact, is this start's. The Theme row names it, and the
# picker lists the built-ins, the card's two themes by name in its order, then Theme (the Studio's file there),
# Slate ticked. Slate's update (theme_sync) copies it again, with a font at its cap and a picture.
class PickMachine(QueueMachine):
    files={}  # read_all's answers, whole
    def __init__(self):
        super().__init__(); self.present.add('/mnt/mmc/Q2Pod/theme.txt')
        self.present.update(p for p in self.files if p.startswith('/mnt/mmc/'))
        self.scope_tree['/mnt/mmc/.q2/themes']=[('slate',4)]
        self.scope_tree['/mnt/mmc/Q2Pod/themes']=[('ember',4)]
        self.mock('statfs@GLIBC_2.0')
    def hook(self,u,address,size,unused):
        name=self.handlers.get(address,'')
        if name=='statfs@GLIBC_2.0': self.word(u.reg_read(REGS[1])+4,4096); self.word(u.reg_read(REGS[1])+28,1<<20); return self.returns(0)  # 4 GB free
        if address==payload_syms['card_mounted']: return self.returns(1)  # the card in, for pick_copy's moves
        if address==payload_syms['blob_io'] and self.text(u.reg_read(REGS[0]))=='/mnt/data/q2pod-theme.try': return self.returns(1)  # the start's count kept
        if name=='fopen@GLIBC_2.2' and self.text(u.reg_read(REGS[0])).startswith('/mnt/data/q2pod-theme.pick') and (self.text(u.reg_read(REGS[1]))=='wb' or self.text(u.reg_read(REGS[0])) in self.scope_files):  # its copies, kept as SCOPE_RULES's
            f=self.alloc(4); self.scope_open[f]=[self.text(u.reg_read(REGS[0])),self.text(u.reg_read(REGS[1]))=='wb',b'']; return self.returns(f)
        path=self.text(u.reg_read(REGS[0])) if address==payload_syms['read_all'] else None
        if path not in self.files: return super().hook(u,address,size,unused)
        p=self.alloc(len(self.files[path])+1); u.mem_write(p,self.files[path]+b'\0'); self.word(u.reg_read(REGS[2]),len(self.files[path])); return self.returns(p)
slate=b'q2theme 1\nname Slate\nbase compact\nend\n'  # a pick, which the guard counts
PickMachine.files={'/mnt/data/q2pod-theme.pick':slate,'/mnt/mmc/.q2/themes/slate/theme.txt':slate,
                   '/mnt/mmc/Q2Pod/themes/ember/theme.txt':b'q2theme 1\nname Ember Glow\nbase Modern\nend\n'}
m,view,_=display({'THEME':'4','THEME_ID':'slate'},cls=PickMachine)
assert row_text(m,m.nodes[view]['children'][0])=='Theme: Slate'
m,view,_=display({'THEME':'4','THEME_ID':'slate'},sub=4,cls=PickMachine)
assert [row_text(m,r) for r in m.nodes[view]['children']]==['Minimal','Modern','Classic','Classic Modern','Slate','Ember Glow','Theme']
assert m.icons_set==['unselect']*4+['select','unselect','unselect']
font,picture=bytes(range(256))*512,b'\x89PNG\r\n\x1a\n'+bytes(range(250))*160  # 131,072 and 40,008 bytes
got={'/mnt/data/q2pod-theme.pick':slate,'/mnt/data/q2pod-theme.pick.regular.ttf':font,'/mnt/data/q2pod-theme.pick.bar.png':picture}
PickMachine.files.update({'/mnt/mmc/.q2/themes/slate/regular.ttf':font,'/mnt/mmc/.q2/themes/slate/bar.png':picture})
m.present|={'/mnt/data/q2pod-theme.pick','/mnt/mmc/.q2/themes/slate/regular.ttf','/mnt/mmc/.q2/themes/slate/bar.png'}
m.call(address=payload_syms['theme_sync'],args=(m.string('slate'),0,0,0),gap=0)
assert {p:d for p,d in m.scope_files.items() if p.startswith('/mnt/data/')}==got,sorted(m.scope_files); passed()
# The App Store's Themes tab (netupdate.c, docs/internals.md#q2-shelf): the card's themes.list read as the page opens,
# its themes of this firmware's level after Next twice, each one's state from its theme.txt's version line; Previous
# twice is Apps again.
m=ShelfMachine({SOURCES_LIST:bytearray(b'me/q2-foo Foo\n'),'/mnt/mmc/.q2/store/themes.list':bytearray(b'# id  version  level  Name\nchalk  2  1  Chalk\nslate  1  1  Slate Night\nup  3  1  Up\nhigh  1  9  High\n'),
                '/mnt/mmc/Q2Pod/themes/chalk/theme.txt':bytearray(b'q2theme 1\nname Chalk\nversion 2\nbase compact\nend\n'),
                '/mnt/mmc/Q2Pod/themes/up/theme.txt':bytearray(b'q2theme 1\nname Up\nversion 2\nbase compact\nend\n')})
m.rockbox_mode=0; m.wifi=-1; apps_open(m)
tab=lambda key: m.call(address=payload_syms['store_tabs_key'],args=(m.page,O[key],0,0),gap=0,count=5_000_000)
assert tab('KEY_FWD_BTN')==1 and tab('KEY_FWD_BTN')==1 and m.labels()==['App Store','Check for Updates',BLANK,'Chalk','Installed','Slate Night','Install','Up','Update']
assert tab('KEY_FWD_BTN')==1 and m.labels()[3]=='Chalk' and tab('KEY_BACK_BTN')==1 and tab('KEY_BACK_BTN')==1 and m.labels()[3:]==['Foo','Install']
m.close(); passed()
# A picked theme of level 2 (card_theme.c), its start's count kept here: the flip draws stock's white in its text and
# black in its page, the selection's tone is its select, its muted is final, and its select-text the row's
class LevelMachine(PickMachine):
    def __init__(self):
        super().__init__(); self.scope_tree['/mnt/mmc/Q2Pod/themes']=[('stated',4)]
stated=(b'q2theme 1\nname Stated\nbase compact\naccent #b8471f\ncolor bg #e9dfc9\ncolor text #2b1d12\ncolor muted #5a4431\n'
          b'color select #b8471f\ncolor select-text #f3ebda\ncolor bar #432f22\ncolor bar-text #f3ebda\ncolor line #c9bfa9\ncaps bar\nend\n')
LevelMachine.files={'/mnt/data/q2pod-theme.pick':stated,'/mnt/mmc/Q2Pod/themes/stated/theme.txt':stated}
m,view,_=display({'THEME':'4','THEME_ID':'stated'},cls=LevelMachine)
assert row_text(m,m.nodes[view]['children'][0])=='Theme: Stated'
fn=lambda name,*a: m.call(address=payload_syms[name],args=(*a,0,0,0,0)[:4],gap=0)&0xffffffff
assert fn('ui_ink',0xffffffff)==0xff121d2b and fn('ui_ink',0xff000000)==0xffc9dfe9 and fn('accent_tone',0)==0xb8471f
muted=m.alloc(4); m.word(muted,0x80aaaaaa)
assert fn('card_theme_muted',muted)==1 and m.get(muted)==0x8031445a
assert fn('sel_text',fn('scheme'))==0xf3ebda; passed()
# A picked theme's fonts (theme_fonts.c), a pick with no other line, which the guard counts: the start maps each copy and
# checks it (face_file), then the glyph hook runs stock's own stbtt_FindGlyphIndex (0x688144) on each face's
# stbtt_fontinfo (STB_INFO): a character the face maps draws in it, regular.ttf's for default, bold.ttf's for bold and
# classic-light; one it doesn't, and any other face asked, as asked.
def face_ttf(first,last):  # sfnt_whole's tables, empty but the cmap's (3,1) format 4: first..last to glyphs 1 on, and hhea's ascent and descent
    sub=struct.pack('>7H',4,32,0,4,4,1,0)+struct.pack('>2HH2H2h4x',last,0xffff,0,first,0xffff,1-first,1)
    tables=[('cmap',struct.pack('>4HI',0,1,3,1,12)+sub),('glyf',bytes(4)),('head',bytes(54)),('hhea',struct.pack('>4xhh28x',800,-200)),('hmtx',bytes(4)),('loca',bytes(4)),('maxp',bytes(6))]
    d,body=struct.pack('>IH6x',0x10000,len(tables)),b''
    for tag,t in tables: d+=tag.encode()+bytes(4)+struct.pack('>II',12+16*len(tables)+len(body),len(t)); body+=t
    return d+body
class FontMachine(PickMachine):
    copies={'/mnt/data/q2pod-theme.pick.regular.ttf':face_ttf(0x41,0x42),'/mnt/data/q2pod-theme.pick.bold.ttf':face_ttf(0x41,0x41)}
    def __init__(self):
        super().__init__(); self.scope_tree['/mnt/mmc/Q2Pod/themes']=[('faces',4)]; self.scope_files.update(self.copies); self.maps={}; self.faces={}
        self.mock('fseek@GLIBC_2.0','ftell@GLIBC_2.0','mmap@GLIBC_2.0','munmap@GLIBC_2.0')
        self.handlers.pop(syms['stbtt_FindGlyphIndex'])  # stock's own runs
    def hook(self,u,address,size,unused):
        name=self.handlers.get(address,''); a,b=(u.reg_read(r) for r in REGS[:2])
        if name in ('fseek@GLIBC_2.0','ftell@GLIBC_2.0','fileno@GLIBC_2.0') and a in self.scope_open:  # the stream is its descriptor
            return self.returns({'fseek@GLIBC_2.0':0,'ftell@GLIBC_2.0':len(self.scope_files[self.scope_open[a][0]]),'fileno@GLIBC_2.0':a}[name])
        if name=='mmap@GLIBC_2.0':
            path=self.scope_open[self.get(u.reg_read(UC_MIPS_REG_SP)+16)][0]; p=self.alloc(b); u.mem_write(p,self.scope_files[path][:b]); self.maps[p]=path; return self.returns(p)
        if address==syms['font_stb_create']:  # a face_t whose stbtt_fontinfo stb's init would fill: its bytes, its cmap's subtable
            tag=self.maps[b].split('.')[-2]; d=bytes(u.mem_read(b,124)); g=self.alloc(4); f=self.faces[tag]=self.alloc(0x100); self.handlers[g]='glyph:'+tag+'.ttf'
            cmap=next(struct.unpack_from('>I',d,20+16*i)[0] for i in range(7) if d[12+16*i:16+16*i]==b'cmap')
            u.mem_write(f,self.raw(a)+b'\0'); self.word(f+O['FONT_GET_GLYPH'],g); self.word(f+O['STB_INFO']+4,b); self.word(f+O['STB_INFO']+0x2c,cmap+12)
            return self.returns(f)
        return super().hook(u,address,size,unused)
faces=b'q2theme 1\nname Faces\nbase compact\nend\n'
FontMachine.files={'/mnt/data/q2pod-theme.pick':faces,'/mnt/mmc/Q2Pod/themes/faces/theme.txt':faces}
m,view,_=display({'THEME':'4','THEME_ID':'faces'},cls=FontMachine)
m.call(address=payload_syms['card_theme_load'],args=(0,0,0,0),gap=0)  # the start's read again: QueueMachine's paint ran it before the mocks
assert row_text(m,m.nodes[view]['children'][0])=='Theme: Faces' and sorted(m.maps.values())==sorted(FontMachine.copies)
assert sorted(m.faces)==['bold','regular'] and {m.text(f) for f in m.faces.values()}=={'q2-theme'}
asked={}
for n in ('default','bold','classic-light','other'):
    asked[n]=m.alloc(0x40); g=m.alloc(4); m.handlers[g]='glyph:'+n; m.u.mem_write(asked[n],n.encode()+b'\0'); m.word(asked[n]+O['FONT_GET_GLYPH'],g)
def drawn(n,c):  # whose get_glyph draws c asked in face n
    assert m.call(address=payload_syms['ringnav_font_glyph'],args=(asked[n],ord(c),20,m.alloc(16)),gap=0)==0
    return [k[0][6:] for k in m.calls if k[0].startswith('glyph:')]
assert [drawn('default',c) for c in 'ABC']==[['regular.ttf'],['regular.ttf'],['default']]
assert [drawn('bold',c) for c in 'AB']==[['bold.ttf'],['bold']] and drawn('classic-light','A')==['bold.ttf'] and drawn('other','A')==['other']; passed()
# A picked theme's pictures (theme_pictures.c), its start's count kept here: at the first draw each copy's head is read
# and the picture decoded once into a bitmap of its own; the backdrop, opaque in the screen's order, from the screen's
# top under a list's window, the bar over the bar, the tile by stock's nine-patch; no select.png, none read.
class PictureMachine(PickMachine):
    pictures={}  # each copy there: its head's w, h and colour type
    def __init__(self):
        self.nine=[]; self.made=[]; self.loads=[]; super().__init__(); self.scope_tree['/mnt/mmc/Q2Pod/themes']=[('pictured',4)]
    def hook(self,u,address,size,unused):
        name=self.handlers.get(address,''); a,b,c,d=[u.reg_read(r) for r in REGS]
        if name=='fopen@GLIBC_2.2' and self.text(a).startswith('/mnt/data/q2pod-theme.pick.'):  # a copy, read: its head
            path=self.text(a); ret=0
            if path in self.pictures:
                w,h,kind=self.pictures[path]; ret=self.alloc(4); self.scope_open[ret]=[path,False,b'']
                self.scope_files[path]=b'\x89PNG\r\n\x1a\n'+struct.pack('>I4sIIBBBBB',13,b'IHDR',w,h,8,kind,0,0,0)
        elif address==syms['fseek@GLIBC_2.0']: ret=0
        elif address==syms['ftell@GLIBC_2.0']: ret=len(self.scope_files[self.scope_open[a][0]])
        elif name=='widget_load_image':  # stb's RGBA8888, each pixel (x, y, 7, 100)
            path=self.text(b)[7:]; self.loads.append(path); w,h,_=self.pictures[path]; data=self.alloc(w*h*4)
            u.mem_write(data,bytes(v for y in range(h) for x in range(w) for v in (x,y,7,100)))
            self.word(c,w); self.word(c+4,h); self.word(c+8,w*4); u.mem_write(c+0xc,struct.pack('<HH',0,1)); self.word(c+0x14,data); ret=0
        elif name=='bitmap_lock_buffer_for_read': ret=self.get(a+0x14)
        elif name=='bitmap_create_ex':
            ret=self.alloc(0x48); self.word(ret,a); self.word(ret+4,b); self.word(ret+8,c); u.mem_write(ret+0xc,struct.pack('<HH',0,d))
            self.word(ret+0x14,self.alloc(b*c)); self.made.append(ret)
        elif name=='canvas_draw_image_patch9': self.nine.append((b,tuple(signed(self.get(c+4*i)) for i in range(4)))); ret=0
        else: return super().hook(u,address,size,unused)
        self.returns(ret,clobber=True)
pictured=b'q2theme 1\nname Pictured\nbase compact\nend\n'
PictureMachine.files={'/mnt/data/q2pod-theme.pick':pictured,'/mnt/mmc/Q2Pod/themes/pictured/theme.txt':pictured}
PictureMachine.pictures={'/mnt/data/q2pod-theme.pick.bar.png':(4,2,6),'/mnt/data/q2pod-theme.pick.select.png':(3,3,6),
                         '/mnt/data/q2pod-theme.pick.backdrop.png':(4,2,6)}
m,view,_=display({'THEME':'4','THEME_ID':'pictured'},cls=PictureMachine)
assert row_text(m,m.nodes[view]['children'][0])=='Theme: Pictured'
fn=lambda name,*a: m.call(address=payload_syms[name],args=(*a,0,0,0,0)[:4],gap=0)
win=m.node('window','localmusic_page'); m.word(win+O['W_Y'],26); bar=m.node('system_bar','system_bar'); m.word(bar+O['W_Y'],0)
m.image_draws=[]; m.nine=[]; fn('theme_pictures_paint',win,m.canvas)  # the draws of this case alone, not the rows' first paint
assert m.loads==['/mnt/data/q2pod-theme.pick.bar.png','/mnt/data/q2pod-theme.pick.select.png','/mnt/data/q2pod-theme.pick.backdrop.png']
assert len(m.made)==3 and m.image_draws==[((0,0,4,2),(0,-26,4,2))],m.image_draws
backdrop=m.made[2]; assert struct.unpack('<HH',bytes(m.u.mem_read(backdrop+0xc,4)))==(1,3)  # opaque, BGRA8888
assert bytes(m.u.mem_read(m.get(backdrop+0x14),8))==bytes((7,0,0,255,7,0,1,255))
assert struct.unpack('<HH',bytes(m.u.mem_read(m.made[0]+0xc,4)))==(0,1) and bytes(m.u.mem_read(m.get(m.made[0]+0x14),4))==bytes((0,0,7,100))
fn('theme_pictures_bar',bar,m.canvas); r=m.alloc(16); [m.word(r+4*i,v) for i,v in enumerate((0,48,375,48))]
assert m.image_draws[1:]==[((0,0,4,2),(0,0,4,2))],m.image_draws
assert fn('theme_pictures_select',win,m.canvas,r)==1 and m.nine==[(m.made[1],(0,48,375,48))],m.nine
fn('theme_pictures_paint',win,m.canvas); assert len(m.loads)==3 and len(m.made)==3 and len(m.image_draws)==3,(m.loads,m.image_draws); passed()
