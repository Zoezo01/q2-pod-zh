"""Setters, the selection's bounds, touch and wheel, the clock and the activation gates every page shares."""
from q2emu import *

# Machines share clean ELF pages. Writes to a segment or its zero-filled tail stay private.
def check_mappings():
    a, b = Machine(), Machine()
    for _, (kind, off, base, _, size, mem, _, _) in segments(demo):
        if kind != 1 or not size: continue
        assert a.u.mem_read(base, 1) == demo[off:off+1]
        a.byte(base, demo[off] ^ 1)
        assert a.u.mem_read(base, 1)[0] == demo[off] ^ 1
        assert b.u.mem_read(base, 1) == demo[off:off+1]
        if mem > size:
            b.byte(base + size, 1)
            assert b.u.mem_read(base + size, 1) == b'\1'
            assert a.u.mem_read(base + size, 1) == b'\0'
check_mappings()

# The failed-exec path exits through the kernel, without libc's copied buffers or handlers.
m=Machine(); exited=[]
def child_syscall(u,number,unused):
    exited.append((u.reg_read(UC_MIPS_REG_V0),u.reg_read(UC_MIPS_REG_A0)))
    u.reg_write(UC_MIPS_REG_PC,0x1000000)
m.u.hook_add(UC_HOOK_INTR,child_syscall)
m.call(address=payload_syms['child_exit'],args=(127,0,0,0),gap=0)
assert exited==[(4001,127)];passed()

# Speed's 42x61 image hit targets highlight only the visible 42x24 buttons (#135).
m=Machine(); w=m.page('playermore_page'); row=m.node('button',style='s_btn_forwardspeed')
m.word(row+O['W_PARENT'],w); m.nodes[w]['children']=[row]
buttons=[]
for x in (120,177,231,283):
    e=m.entry(row,9); m.nodes[e]['type']='image'
    m.word(e+O['W_X'],x); m.word(e+O['W_W'],42); m.word(e+O['W_H'],61); buttons.append(e)
m.nodes[row]['children']=buttons; m.word(w+O['W_W'],375)
m.paint(w)
for i in range(4):
    if i: assert m.call()==11
    m.paint(w)
    inset=2
    assert m.selected(w)==i and m.rounded[0]['rect']==((120,177,231,283)[i]+inset,9+inset,42-2*inset,24-2*inset)
assert m.confirm()==11 and m.dispatched()[0][1]==buttons[-1]; passed()

# Execute the stock offset setter after cancelling an animator headed to either boundary.
# Cover selected rows and the pixel-scroll fallback.
for populated in (False,True):
    for endpoint,key,selected,want in ((0,O['KEY_NEXT'],4,204),
                                      (864,O['KEY_PREV'],5,180)):
        m=Machine(); w,es=m.page_list(20 if populated else 0)
        m.word(w+0x74,syms['g_scroll_view_vtable'])
        m.paint(w)
        m.nodes[w]['_ringnav_index']=selected if populated else -1
        top=120 if endpoint==0 else 240
        m.word(w+O['SCROLL_Y'],top)
        animator=m.alloc(0x80); m.word(animator+0x64,endpoint)
        m.word(w+O['VIEW_ANIMATOR'],animator)
        del m.handlers[syms['scroll_view_set_offset']]
        m.mock('widget_animator_scroll_create','widget_animator_on',
               'widget_animator_start','widget_dispatch_simple_event')
        assert m.call(key)==11
        active=m.get(w+O['VIEW_ANIMATOR'])
        expected=want if populated else top+(48 if endpoint==0 else -48)
        assert active==0 and m.get(w+O['SCROLL_Y'])==expected
        assert any(c[0]=='widget_animator_destroy' and c[1]==animator for c in m.calls)
        passed()

for t,off in [('scroll_view',O['SCROLL_Y']),('table_client',O['TABLE_TOP'])]:
    m=Machine(); w=m.page(t=t)
    for _ in range(20): assert m.call()==11
    assert m.get(w+off)==min(20*manifest['ring_step_pixels'],720 if t=='scroll_view' else 4560)
    assert m.call(O['KEY_PREV'])==11 and m.moved()
    for _ in range(120): m.call(O['KEY_PREV'])
    assert m.get(w+off)==0
    # Empty/short lists consume input without turning into volume changes.
    m.word(w+(O['VIEW_CONTENT_H'] if t=='scroll_view' else O['TABLE_ROWS']),0)
    assert m.call()==11 and m.get(w+off)==0
    passed()

for name in ['playing_page','volume_dialog','saverscreen_page','usbmode_page','unknown_page']:
    m=Machine(); m.page(name); assert m.call()==0 and not m.moved(); passed()
# A volume dialog in front that is not yet the window manager's key target (its open event comes on the pass's idle): the
# tick would pass it and open another dialog over it (#303). The filter steps the volume and the dialog's slider and stops
# the key, at the limit too; dark as lit.
for lit in (1,0):
    m=Machine(); m.mock('device_set_volume','write_int_config'); slider=m.node('slider','slider_vol')
    m.top=m.node('dialog','volume_dialog',[slider])
    for name,v in (('g_backlight_status',lit),('g_volume',30),('g_maxvolume',31)): m.byte(syms[name],v)
    assert [m.call(O['KEY_NEXT']) for _ in range(3)]==[11]*3 and m.u.mem_read(syms['g_volume'],1)[0]==31 and m.nodes[slider]['value']==31
    assert m.call(O['KEY_PREV'])==11 and m.u.mem_read(syms['g_volume'],1)[0]==30 and m.nodes[slider]['value']==30; passed()
for flag,value in GATES:
    m=Machine(); m.page(); m.byte(syms[flag],value); assert m.call()==0 and not m.moved(); passed()
# The Bluetooth receiver's gear opens Audio settings: its wheel navigates, while the player
# and its volume dialog still pass wheel input to stock volume handling.
for flag in (1,2):
    m=Machine(); m.page('audiosetting_page'); m.byte(syms['bt__recv_pageflag'],flag)
    assert m.call()==11 and m.moved()
    assert m.call(O['KEY_PREV'])==11 and m.moved(); passed()
    for name in ('bluetoothrecv_page','volume_dialog'):
        m=Machine(); m.page(name); m.byte(syms['bt__recv_pageflag'],flag)
        assert m.call()==0 and not m.moved(); passed()
for field in ['animating','pressed']:
    m=Machine(); m.page(); setattr(m,field,1); assert m.call()==11 and not m.moved(); passed()

m=Machine(); w=m.page('home_page','slide_menu')
assert m.call()==11 and m.get(m.get(w+O['SLIDE_ANIMATOR'])+O['ANIM_X_TO'])==(-240&0xffffffff)
assert m.call(O['KEY_PREV'])==11 and len(m.slides)==1; passed()
m=Machine(); hidden=m.node(visible=0); shown=m.node(); pages=m.node('pages',children=[hidden,shown],active=1)
m.top=m.node('window','artistinfo_page',[pages]); assert m.call()==11 and m.moved()[0][1]==shown; passed()
m.nodes[hidden]['visible']=1
assert m.call()==11 and m.moved()[0][1]==shown; passed()
m.top=m.node('window','sysset_page',[hidden,shown]); assert m.call()==11 and m.moved()[-1][1]==hidden; passed()
# Run the stock setters so incorrect shared offsets cannot make the mocks agree with a bug.
for setter,field in (('scroll_view_set_xslidable','VIEW_HORIZONTAL'),
                     ('scroll_view_set_yslidable','VIEW_VERTICAL'),
                     ('scroll_view_set_snap_to_page','VIEW_SNAP')):
    m=Machine(); vert=m.node(); excluded=m.node()
    m.word(excluded+0x74,syms['g_scroll_view_vtable'])
    value=0 if field=='VIEW_VERTICAL' else 1
    assert m.call(address=syms[setter],args=(excluded,value,0,0))==0
    assert m.u.mem_read(excluded+O[field],1)==bytes([value])
    m.top=m.node('window','sysset_page',[excluded,vert])
    assert m.call()==11 and m.moved()[0][1]==vert
    passed()
# Two navigable panes: only the pane that already holds the selection is used.
m=Machine(); a,b,_,_=m.panes(96)
m.nodes[a]['_ringnav_index']=0
assert m.call()==11 and m.call()==11
assert m.moved()[-1][1]==a
m.nodes[b]['_ringnav_index']=0
assert m.call()==11 and not m.moved(); passed()
for attribute in ['visible','enable']:
    m=Machine(); w=m.page(); m.nodes[w][attribute]=0; assert m.call()==11 and not m.moved(); passed()
# Wheel scrolling sets the offset immediately from the current viewport.
m=Machine(); w=m.page(); m.word(w+O['SCROLL_Y'],100)
assert m.call()==11 and m.moved()[0][0]=='scroll_view_set_offset' and m.moved()[0][3]==148
assert m.get(w+O['SCROLL_Y'])==148 and m.get(w+O['VIEW_ANIMATOR'])==0; passed()

# Painting establishes selection without a sacrificial button press or native focus.
m=Machine(); w,entries=m.page_list(5,extent=1000)
assert m.paint(w)==0 and m.selected(w)==0
# The bar is painted behind the rows: every band precedes the border hook, which draws nothing.
names=[c[0] for c in m.calls]
bg,border=names.index('stock_paint_bg'),names.index('stock_paint')
assert all(bg<i<border for i,n in enumerate(names) if n=='canvas_fill_rounded_rect')
assert not m.bands and not m.strokes and m.global_alpha==0
# Minimal: one off-white card over the full surface width, square (Corners: Square, no key).
[card]=m.rounded; inset=O['SEL_INSET']
assert card['kind']=='fill' and card['rect']==(0,0,240,48) and card['radius']==0
assert card['color']==color_t(0xeeeeec) and card['clip']==(0,0,240,96)
assert m.clip==(0,0,240,240) and m.lcd_colors()==LCD_COLORS
assert not any(m.get(e+O['W_FOCUS'])&0x80 for e in entries); passed()
# Corners: Rounded insets it SEL_INSET from each side, a pill.
k=Machine(); k.config['ROUNDED']='1'; kw,_=k.page_list(5,extent=1000); k.paint(kw)
assert [(c['rect'],c['radius']) for c in k.rounded]==[((inset,0,240-2*inset,48),24)]
# A left image the round end would cut shrinks it; hidden (Folder's multi-select check) it doesn't.
for visible,radius in ((1,2),(0,24)):
    k=Machine(); k.config['ROUNDED']='1'; kw,es=k.page_list(5,extent=1000)
    check=k.node('image','img_choice',visible=visible); k.nodes[es[0]]['children']=[check]
    for o,v in zip(('W_X','W_Y','W_W','W_H'),(8,0,50,48)): k.word(check+O[o],v)
    k.paint(kw); assert [c['radius'] for c in k.rounded]==[radius],(visible,k.rounded)
# Theme: Modern draws the accent's bar (its highlight, then Graphite's flat fill) instead, full
# width; under Corners: Rounded the same inset pill, each band's ends the pixels a 48px circle's arc crosses, at
# their coverage.
k=Machine(); k.config['THEME']='2'; kw,_=k.page_list(5,extent=1000); k.paint(kw)
assert [b[:3] for b in k.bands]==[(0,j,240) for j in range(48)]
k=Machine(); k.config.update(THEME='2',ROUNDED='1'); kw,_=k.page_list(5,extent=1000); k.paint(kw)
want=[]
for band_y in range(48):
    n,part=pill_row(band_y,48,24)
    color=color_t(ACCENTS[0][4 if band_y==0 else 0])
    want.append((inset+n,band_y,240-2*inset-2*n,1,color))
    for x,alpha in part:
        edge=(color&0xffffff)|alpha<<24
        want.extend([(inset+x,band_y,1,1,edge),(240-inset-1-x,band_y,1,1,edge)])
assert [b[:5] for b in k.bands]==want
# Coverage and geometry mirror at both ends and across the horizontal centre; the top row, where the arc runs
# shallow, shades every pixel it crosses and not one.
shape=lambda y: [(b[0],b[2],b[3],b[4]>>24) for b in k.bands if b[1]==y]
assert all(shape(y)==shape(47-y) for y in range(24))
top=[(x-inset,a) for x,w,_,a in shape(0) if w==1 and x<120]
assert len(top)>=3 and [a for _,a in top]==sorted(a for _,a in top) and [x for x,_ in top]==list(range(top[0][0],shape(0)[0][0]-inset))
passed()
# Cards stay two pixels inside all three columns, including scrolled first/last rows.
for modern in (0,1):
    for offset in (0, 24):
        for selected in range(6):
            g=Machine(); g.config.update(THEME=str(2*modern),ACCENT='2'); gw=g.page('album_page'); tiles=[g.entry(gw,(i//3)*48) for i in range(6)]
            g.nodes[gw]['children']=tiles
            for i,t in enumerate(tiles): g.word(t+O['W_X'],80*(i%3)); g.word(t+O['W_W'],80)
            g.word(gw+O['W_H'],96); g.word(gw+O['SCROLL_Y'],offset)
            g.paint(gw)
            g.nodes[gw]['_ringnav_index']=selected
            g.paint(gw)
            x,y,width,height=g.rounded[-1]['rect']
            assert g.selected(gw)==selected, (offset,selected,g.selected(gw),g.rounded)
            assert (x,width,height)==(80*(selected%3)+2,76,44)
            assert y==48*(selected//3)-g.get(gw+O['SCROLL_Y'])+2
            assert g.rounded[-1]['radius']==0  # Corners: Square
            assert g.rounded[-1]['color']==color_t(ACCENTS[2][0] if modern else O['MINIMAL_FILL']); passed()
# Touch mode draws nothing; the wheel brings the bar back.
c=Machine(); cw,_=c.page_list(5,extent=1000); c.paint(cw)
c.touch(); c.paint(cw); assert not c.drawn() and c.clip==(0,0,240,240)
c.call(); c.paint(cw); assert c.selected(cw)==1 and c.sel()==(0,36,240,48); passed()
# Status bar: a solid darker fill on the bar widget alone, no highlight, LCD fill restored.
s=Machine(); s.config['TIMETITLE']='1'; s.clock_minutes=True; title=s.node('hscroll_label','label_clock')
def top_level(t,name,children=()):
    w=s.node(t,name,children); s.word(w+O['W_PARENT'],s.wm); return w
bar=top_level('system_bar','system_bar',[title]); s.word(bar+O['W_W'],375); s.word(bar+O['W_H'],30)
s.word(syms['system_bar'],bar)
def bg(w): return s.call(address=HOOKS['widget_on_paint_background'][0],args=(w,s.canvas,0,0),gap=0)
assert bg(bar)==0 and [b[:5] for b in s.bands]==[(0,0,375,30,color_t(O['BAR_COLOR']))]
assert s.lcd_colors()==LCD_COLORS; passed()
for light,color in (('0',O['BAR_COLOR']),('1',O['LIGHT_BAR'])):  # Modern's black, as Minimal's; an iPod's grey in Light Mode
    k=Machine(); k.config.update(THEME='2',LIGHT=light); kb=k.node('system_bar','system_bar'); k.word(syms['system_bar'],kb)
    k.word(kb+O['W_PARENT'],k.wm); k.word(kb+O['W_W'],375); k.word(kb+O['W_H'],30)
    k.call(address=HOOKS['widget_on_paint_background'][0],args=(kb,k.canvas,0,0))
    assert [b[:5] for b in k.bands]==[(0,0,375,30,color_t(color))],light
passed()
# A pressed grid tile (the album grid's three 110 px buttons in a table_row) greys its selection
# card inside the tile, rounded under Rounded Corners; the row draws nothing, the tile no stock box.
for rounded in ('0','1'):
    t=Machine(); t.config['ROUNDED']=rounded
    tiles=[t.node('button','button1',style='s_btn_listitem') for _ in range(3)]
    row=t.node('table_row','table_row',tiles,style='s_tablerow_black'); t.word(row+O['W_W'],365); t.word(row+O['W_H'],160)
    for x,b in zip((14,132,250),tiles):
        t.word(b+O['W_PARENT'],row); t.word(b+O['W_X'],x); t.word(b+O['W_W'],110); t.word(b+O['W_H'],160)
    def stock(w):  # paints w's background; whether stock's box was drawn
        t.call(address=HOOKS['widget_on_paint_background'][0],args=(w,t.canvas,0,0),gap=0)
        return any(c[0]=='stock_paint_bg' for c in t.calls)
    card=(O['TILE_INSET'],)*2+(110-2*O['TILE_INSET'],160-2*O['TILE_INSET'])
    for b in tiles:
        t.nodes[b]['state_for_style']='pressed'
        assert stock(row) and not t.rounded
        assert not stock(b) and [(r['rect'],r['radius'],r['color']) for r in t.rounded]==[(card,O['SEL_RADIUS']*int(rounded),O['PRESS_GREY'])]
        t.nodes[b]['state_for_style']=''
    passed()
# The clock: local time as 12-hour h:mm AM/PM, written only when the minute shown changes, from a
# timer due at the next minute (clock_show). A paint reads no time; the bar's first paint and a new
# 24-hour setting run the clock on the next pass. The mock's localtime is always at :59, so the
# next minute is a second away.
def clock(): return s.nodes[title].get('text')
def writes(): return [c for c in s.calls if c[0]=='widget_set_text_utf8']
def reads(): return [c for c in s.calls if c[0] in ('time@GLIBC_2.0','localtime_r')]
def minute(ms=1000): s.advance(ms)
s.advance(0); assert clock()=='6:14 PM'; passed()  # the gradient check's paint above started it
# Time in Title off: the bar names the page in front (Now Playing, or stock's title in its hidden
# navbar, a settings page's unnamed first child); a pop-up leaves it; a shown navbar or no title is the clock.
t,label,show,page=title_machine(TIMETITLE='0'); time=show(page(None))
assert time=='6:14 PM' and show(page('Albums'))=='Albums' and t.nodes[label].get('style:normal:font_name','default')=='default'
assert show(page('Display',name=''))=='Display' and show(t.node('dialog','volume_dialog'))=='Display' and show(t.node('keyboard','kb_default'))=='Display'
assert show(t.node('window','coverflow_page'))=='Cover Flow'
assert show(page('Bootvol',shown=1))==time and show(page('Empty'))=='Empty' and show(page(''))==time and show(page(None))==time; passed()
show(page('Albums')); assert t.wrote; show(t.top); assert not t.wrote; passed()  # only a new title is written
t.clock=(6,15); t.advance(61000); assert t.nodes[label]['text']=='Albums'  # the clock's minute leaves a title alone
assert show(page(None))=='6:15 AM'; passed()
# ... and Home is named as Classic's bar names it, Q2 Pod, or nothing with Show Wordmark off: no clock either way.
assert show(t.node('window','home_page'))=='Q2 Pod' and show(t.node('dialog','volume_dialog'))=='Q2 Pod' and show(page(None))=='6:15 AM'
t,label,show,page=title_machine(TIMETITLE='0',SHOWQ2POD='0'); home=t.node('window','home_page')
assert show(page('Albums'))=='Albums' and show(home)=='' and t.wrote; show(home); assert not t.wrote and t.nodes[label]['text']==''
t.clock=(6,15); t.advance(61000); assert t.nodes[label]['text']=='' and show(page(None))=='6:15 AM'
t,label,show,page=title_machine(SHOWQ2POD='0'); assert show(t.node('window','home_page'))=='6:14 PM'; passed()  # on, Home's clock
t,label,show,page=title_machine(TIMETITLE='0',THEME='2'); assert show(page('Albums'))=='Albums' and t.nodes[label]['style:normal:font_name']=='bold'
assert show(page(None))=='6:14 PM' and t.nodes[label]['style:normal:font_name']=='default'; passed()
t,label,show,page=title_machine(TIMETITLE='1'); assert show(page('Albums'))=='6:14 PM'
t,label,show,page=title_machine(); assert show(page('Albums'))=='Albums' and show(page(None))==''
assert show(t.node('window','home_page'))=='6:14 PM' and show(page('Songs'))=='Songs'; passed()
for h,mi,want in ((0,0,'12:00 AM'),(0,5,'12:05 AM'),(9,7,'9:07 AM'),(11,59,'11:59 AM'),(12,0,'12:00 PM'),
                  (12,59,'12:59 PM'),(13,0,'1:00 PM'),(23,59,'11:59 PM')):
    s.clock=(h,mi); minute(); assert clock()==want,(h,mi,clock())
passed()
# Repaints read no time and leave the label alone; the next minute rewrites it.
bg(bar); assert not reads() and not writes(); passed()
s.clock=(0,0); minute(); assert clock()=='12:00 AM' and len(writes())==1; passed()
# Stock's 24-hour toggle updates on the pass after the next paint, including leading zeroes.
s.u.mem_write(syms['g_time24h_flag'], b'\x01')
bg(bar); s.advance(0); assert clock()=='00:00' and len(writes())==1
bg(bar); s.advance(0); assert not writes()
for h,mi,want in ((0,5,'00:05'),(9,7,'09:07'),(12,0,'12:00'),(18,14,'18:14'),(23,59,'23:59')):
    s.clock=(h,mi); minute(); assert clock()==want,(h,mi,clock())
s.u.mem_write(syms['g_time24h_flag'], b'\x00')
bg(bar); s.advance(0); assert clock()=='11:59 PM' and len(writes())==1
bg(bar); s.advance(0); assert not writes(); passed()
# A failed time or localtime shows --:-- once and tries again a minute later.
for fail in ('time','localtime'):
    s.clock=fail; minute(); assert clock()=='--:--' and len(writes())==1
    minute(); assert not writes()
    s.clock=(7,30); minute(60000); assert clock()=='7:30 AM'
passed()
# Past 2038 time() wraps; read unsigned and taken 28 years back, localtime keeps the 32-bit range.
s.wall=(86400+3*883612800,86400+2*883612800); s.clock=(7,31); minute(); assert clock()=='7:31 AM'
s.wall=(86400,86400); s.clock=(7,30); minute(); assert clock()=='7:30 AM'; passed()
# Pages, a dialog on top and pages with their own navbar all keep the clock; their paints read no
# time and write nothing.
heading=s.node('hscroll_label',text='System Setting')
nav=s.node('view','view_navbar',[s.node('image','img_return'),heading],visible=0)
pages=[top_level('window',n,[nav] if n=='sysset_page' else []) for n in
       ('sysset_page','home_page','playing_page','coverflow_page','tidal_main_page')]+[top_level('dialog','sortselect_dialog')]
for pg in pages:
    s.top=pg; bg(pg)
    assert clock()=='7:30 AM' and not writes() and not reads()
passed()
s.clock=(19,31); s.top=pages[-1]; minute(); assert clock()=='7:31 PM' and len(writes())==1; passed()
# The codec badge and the Battery setting (bar_sync, on each bar paint): stock sets img_bt's image
# each second; a new badge shows CODEC_MS, fades out and BT_GLYPH fades in over CODEC_STEPS steps
# each way, and BT_GLYPH then replaces the badge stock sets again. The battery shows the icon, the
# percentage or both in view_battery, and the icon while the group's ink would reach past BATT_ROOM.
# The percentage is sized to its digits once the first paint measured them (10 px each here).
def battery_checks():
    def battery_bar(mode,**config):
        b=Machine(); b.config={'BATTERY':str(mode),**config}
        level=b.node('progress_bar','progress_battery',value=50)
        w={n:b.node(t,n,list(c),visible=v,**kw) for n,t,c,v,kw in (
            ('img_bt','image',(),1,dict(image='bar_ldac')),('img_wifi','image',(),1,{}),
            ('label_battery','label',(),0,{}),('view_battery','view',(),0,{}),
            ('img_battery','image',(level,),1,dict(image='bar_battery')))}
        b.word(w['img_wifi']+O['W_W'],14); b.word(w['view_battery']+O['W_H'],30)
        row=b.node('view','view_right',list(w.values())); b.word(row+O['W_H'],30); b.word(w['view_battery']+O['W_PARENT'],row)
        bar=b.node('system_bar','system_bar',[row])
        w['progress_battery']=level
        b.word(bar+O['W_PARENT'],b.wm); b.word(syms['system_bar'],bar)
        def paint(x=bar):  # a frame, then the bar_repaint it may arm (timer 0: right after the frame)
            b.call(address=HOOKS['widget_on_paint_background'][0],args=(x,b.canvas,0,0),gap=0)
            b.advance(0,clear=False)
        return b,bar,w,paint
    def shown(b,w): return [n for n in ('img_battery','label_battery','view_battery') if b.nodes[w[n]]['visible']]
    def alpha(b,w): return b.get(w['img_bt']+0x34)&255
    b,bar,w,paint=battery_bar(1); paint()
    # LDAC's badge (36px of ink) and Wi-Fi leave no room for the percentage: the icon, until it fades.
    assert b.nodes[w['img_bt']]['image']=='bar_ldac' and alpha(b,w)==255 and shown(b,w)==['view_battery'] and len(b.timers)==1
    b.advance(O['CODEC_MS']-1); paint(); assert b.nodes[w['img_bt']]['image']=='bar_ldac' and alpha(b,w)==255
    steps=[]
    for _ in range(2*O['CODEC_STEPS']):
        b.advance(O['CODEC_STEP_MS'] if steps else 1); steps.append((alpha(b,w),b.nodes[w['img_bt']]['image']))
    n=O['CODEC_STEPS']
    assert steps==[(255*abs(n-k)//n,'bar_ldac' if k<n else O_GLYPH) for k in range(1,2*n+1)] and not b.timers, steps
    paint(); assert shown(b,w)==['view_battery'] and b.get(w['view_battery']+O['W_W'])==O['BATT_PCT_W']; passed()
    # Stock's next tick sets the badge again: the glyph goes straight back, with no new fade.
    b.nodes[w['img_bt']]['image']='bar_ldac'; paint()
    assert b.nodes[w['img_bt']]['image']==O_GLYPH and not b.timers and shown(b,w)==['view_battery']; passed()
    # A new codec flashes again; AAC's narrow badge leaves room, so the percentage stays.
    b.nodes[w['img_bt']]['image']='bar_aac'; paint()
    assert b.nodes[w['img_bt']]['image']=='bar_aac' and len(b.timers)==1 and shown(b,w)==['view_battery']; passed()
    # Bluetooth off ends the flash; a reconnect with the same codec flashes again.
    b.nodes[w['img_bt']]['visible']=0; paint(); assert not b.timers and alpha(b,w)==255
    b.nodes[w['img_bt']]['visible']=1; paint(); assert len(b.timers)==1; passed()
    # Icon + Percent: the outline, nub and level in one colour, canvas state restored; charging
    # is a full BATT_CHARGE_RGB icon, low the accent's red tone; the slot repaints only when one
    # of them changes (bar_repaint).
    b,bar,w,paint=battery_bar(2); b.nodes[w['img_bt']]['visible']=0
    lcd=lambda: (b.lcd_colors(),b.get(b.lcd+O['LCD_TEXT_COLOR']),b.get(b.canvas+O['CANVAS_ALIGN_V']),b.get(b.canvas+O['CANVAS_ALIGN_H']))
    b.nodes[w['label_battery']]['text']='50%'
    paint(); assert shown(b,w)==['view_battery']; before=lcd()
    def slot(): b.bands=[]; b.letters=[]; paint(w['view_battery']); assert lcd()==before; return b.bands,b.letters
    bw,bh,y=O['BATT_BODY_W'],O['BATT_BODY_H'],(30+1-O['BATT_BODY_H'])//2-O['BATT_PCT_DY']
    measured=False
    for image,value,rgb,text in (('bar_battery',0,0xffffff,'0'),('bar_battery',1,0xffffff,'1'),('bar_battery',50,0xffffff,'50'),('bar_battery',100,0xffffff,'100'),('bar_battery',88,0xffffff,'88'),('bar_charge',63,O['BATT_CHARGE_RGB'],'63'),('bar_charge',100,O['BATT_CHARGE_RGB'],'100'),
                                 ('bar_lowcharge',5,O['BATT_LOW_RGB'],'5')):
        # the level is label_battery's text: stock zeroes progress_battery while charging
        b.nodes[w['img_battery']]['image']=image; b.nodes[w['label_battery']]['text']=f'{value}%'
        b.nodes[w['progress_battery']]['value']=0 if image=='bar_charge' else value
        b.calls=[]; paint(); assert ('widget_invalidate_force',bar) in [c[:2] for c in b.calls]  # the whole bar, after the frame
        b.calls=[]; paint(); assert ('widget_invalidate_force',bar) not in [c[:2] for c in b.calls]
        pct=10*len(text)+10 if measured else O['BATT_PCT_W']
        assert b.get(w['view_battery']+O['W_W'])==bw+O['BATT_NUB_W']+O['BATT_GAP']+pct
        bands,letters=slot(); measured=True
        fill=bw-4 if image=='bar_charge' else (bw-4)*value//100
        expected=[(1,y,bw-2,1,color_t(rgb)),(1,y+bh-1,bw-2,1,color_t(rgb)),(0,y+1,1,bh-2,color_t(rgb)),
                  (bw-1,y+1,1,bh-2,color_t(rgb)),(bw,y+(bh-O['BATT_NUB_H'])//2,O['BATT_NUB_W'],O['BATT_NUB_H'],color_t(rgb)),
                  (2,y+2,fill,bh-4,color_t(rgb))]
        assert [x[:5] for x in bands]==expected
        assert [(l['text'],l['rect'],l['color'],l['font'],l['align']) for l in letters]==[(text+'%',(bw+O['BATT_NUB_W']+O['BATT_GAP'],0,pct,30),color_t(rgb),('default',O['BATT_PX']),(1,1))]
    # Modern, as Minimal: the level white, green only while charging (full), red when low.
    b,bar,w,paint=battery_bar(0,THEME='2'); b.nodes[w['img_bt']]['visible']=0
    for image,fill in (('bar_battery',0xffffff),('bar_lowcharge',O['BATT_LOW_RGB'])):
        b.nodes[w['img_battery']]['image']=image; b.nodes[w['label_battery']]['text']='50%'
        paint(); paint(w['view_battery']); paint(); b.bands=[]; paint(w['view_battery'])
        assert b.bands[-1][2:5]==((O['BATT_BODY_W']-4)*50//100,O['BATT_BODY_H']-4,color_t(fill)),b.bands[-1]
    passed()
    # Percent: the digits alone, in a slot their width, the charge colour, after the first paint.
    b,bar,w,paint=battery_bar(1); b.nodes[w['img_bt']]['visible']=0
    for image,value,rgb in (('bar_battery',100,0xffffff),('bar_battery',88,0xffffff),('bar_charge',7,O['BATT_CHARGE_RGB'])):
        b.nodes[w['img_battery']]['image']=image; b.nodes[w['label_battery']]['text']=f'{value}%'
        paint(); paint(w['view_battery']); paint(); before=lcd(); bands,letters=slot()
        pct=10*len(str(value))+10
        assert b.get(w['view_battery']+O['W_W'])==pct and not bands
        assert [(l['text'],l['rect'],l['color']) for l in letters]==[(f'{value}%',(0,0,pct,30),color_t(rgb))]

    # Percent Inside: the two fills meet at the level. Bold digits centre on the whole body.
    for theme in (0,2):
        b,bar,w,paint=battery_bar(3); b.config['THEME']=str(theme)
        b.nodes[w['img_bt']]['visible']=0
        for image,rgb in (('bar_battery',O['BATT_INSIDE_RGB']),('bar_charge',O['BATT_CHARGE_RGB']),('bar_lowcharge',O['BATT_LOW_RGB'])):
            for value in (0,1,9,10,63,99,100):
                b.nodes[w['img_battery']]['image']=image
                b.nodes[w['label_battery']]['text']=f'{value}%'
                paint(); before=lcd(); bands,letters=slot()
                bw,bh,nh=O['BATT_INSIDE_W'],O['BATT_INSIDE_H'],O['BATT_NUB_H']; y=(30+1-bh)//2
                assert b.get(w['view_battery']+O['W_W'])==bw+O['BATT_NUB_W']
                ink=O['BATT_INSIDE_RGB']
                edge,empty=[(ink&255)*p//100*0x010101 for p in (45,14)]
                nub=color_t(rgb if value==100 else edge); ny=y+(bh-nh)//2
                body=(0,y,bw-1,bh)
                filled=max(3,((bw-1)*value+50)//100) if value else 0
                expected=[]
                for x,width,c,text in ((0,filled,rgb,0),(filled,bw-1-filled,edge,ink)):
                    if width:
                        assert bands[0][5]==(x,y,width,bh)
                        rows,bands=round_box(bands,*body,5)
                        assert rows==[color_t(c)]*bh
                        if text:
                            rows,bands=round_box(bands,1,y+1,bw-3,bh-2,4)
                            assert rows==[color_t(empty)]*(bh-2)
                        expected.append((str(value),body,color_t(text),('bold',O['BATT_INSIDE_PX']),(1,1)))
                assert [x[:5] for x in bands]==[(bw,ny,1,nh,nub),(bw+1,ny+1,1,nh-2,nub)]
                assert [(l['text'],l['rect'],l['color'],l['font'],l['align']) for l in letters]==expected
    # Percent Inside fits beside the widest codec and Wi-Fi.
    b,bar,w,paint=battery_bar(3); b.nodes[w['label_battery']]['text']='100%'
    b.nodes[w['img_bt']]['image']='bar_aptxhd'
    paint(); assert b.get(w['view_battery']+O['W_W'])==O['BATT_INSIDE_W']+O['BATT_NUB_W']
    # A crowded codec temporarily uses the small icon and recovers without a level change.
    b,bar,w,paint=battery_bar(2); b.nodes[w['label_battery']]['text']='100%'
    b.nodes[w['img_bt']]['image']='bar_aptxhd'
    paint(); assert b.get(w['view_battery']+O['W_W'])==O['BATT_BODY_W']+O['BATT_NUB_W']
    b.advance(O['CODEC_MS'])
    for _ in range(O['CODEC_STEPS']): b.advance(O['CODEC_STEP_MS'])
    b.calls=[]; paint()
    assert b.get(w['view_battery']+O['W_W'])>O['BATT_BODY_W']+O['BATT_NUB_W']+O['BATT_GAP']
    assert ('widget_invalidate_force',bar) in [c[:2] for c in b.calls]
    for invalid in ('4','9','-1','33','bad',''):
        b,bar,w,paint=battery_bar(invalid); paint()
        assert b.get(w['view_battery']+O['W_W'])==O['BATT_BODY_W']+O['BATT_NUB_W']

    for mode in range(4):
        for bt in (0,1):
            for wifi in (0,1):
                b,bar,w,paint=battery_bar(mode)
                b.nodes[w['img_bt']].update(visible=bt,image=O_GLYPH)
                b.nodes[w['img_wifi']]['visible']=wifi
                b.nodes[w['label_battery']]['text']='100%'
                paint()
                assert shown(b,w)==['view_battery']
                assert b.get(w['view_battery']+O['W_W'])==(O['BATT_PCT_W'] if mode==1 else (O['BATT_INSIDE_W'] if mode==3 else O['BATT_BODY_W'])+O['BATT_NUB_W']+(O['BATT_GAP']+O['BATT_PCT_W'] if mode==2 else 0))
    passed()
    # The slot takes its row's height, which the icons centre on (Classic's 22 px row under its 26 px bar), not the
    # bar's: 22, then 30 again.
    b,bar,w,paint=battery_bar(1); row=b.get(w['view_battery']+O['W_PARENT'])
    for row_h in (22,30):
        b.word(row+O['W_H'],row_h); b.word(w['view_battery']+O['W_H'],0); paint()
        assert b.get(w['view_battery']+O['W_H'])==row_h
    passed()
battery_checks()
assert m.confirm()==11 and m.dispatched()[0][1]==entries[0]; passed()
assert m.call()==11 and m.selected(w)==1 and m.get(w+O['SCROLL_Y'])==12
assert m.call()==11 and m.selected(w)==2 and m.get(w+O['SCROLL_Y'])==60
assert m.confirm()==11 and m.dispatched()[0][1]==entries[2]; passed()
# The separate Play/Pause key remains native even with an active selection.
assert m.call(O['KEY_PLAY'])==0 and not m.dispatched(); passed()
# Touching a different row selects it before the native callback runs; no extra click.
assert m.touch()==0
m.on_click=lambda a,b: (None if m.selected(w)==1 else (_ for _ in ()).throw(AssertionError('late selection')))
assert m.click(entries[1])==0 and len(m.dispatched())==1 and m.selected(w)==1
m.on_click=None
assert m.confirm()==11 and m.dispatched()[0][1]==entries[1]; passed()
# Native touch focus may move anywhere without altering the logical selection.
m.word(entries[4]+O['W_FOCUS'],0x80)
assert m.confirm()==11 and m.dispatched()[0][1]==entries[1]; passed()
# Swipe preserves selection during momentum; settle adopts the visible row nearest the centre.
m.touch(); m.word(w+O['SCROLL_Y'],110); m.word(w+O['VIEW_ANIMATOR'],0x1234)
m.paint(w); assert m.selected(w)==1
m.word(w+O['VIEW_ANIMATOR'],0); m.paint(w); assert m.selected(w)==3
assert m.confirm()==11 and m.dispatched()[0][1]==entries[3]; passed()
# Wheel interrupts touch momentum, and centre while a finger is down is consumed without a click.
m.touch(); m.word(w+O['VIEW_ANIMATOR'],0x1234)
assert m.call(O['KEY_PREV'])==11 and m.get(w+O['VIEW_ANIMATOR'])==0 and m.selected(w)==2
m.pressed=1
assert m.confirm()==11 and not m.dispatched()
assert m.call()==11 and m.selected(w)==2
m.pressed=0; passed()
# A press with no pointer event for STALE_TOUCH_MS is healed once per pass of ringnav_sleep: an abort to the
# top window's targets, so a row can't click, then the release stock never got, at the touch's last place. Only
# events that reach the window manager count, pointer events only: a key is no finger, and a move is. A --dev
# build also notes it in q2-wheel.log; a release build opens no file.
m.handlers[payload_syms['stock_input_trampoline']]='stock_input'
m.handlers[HOOKS['main_loop_sleep_default'][0]+12]='stock_sleep'
m.mock('widget_dispatch_event_to_target_recursive')
def wm_event(kind): return m.call(address=HOOKS['window_manager_dispatch_input_event'][0],args=(m.wm,m.event,0,0),event_type=kind,gap=0)
def heal():
    m.calls=[]; m.call(address=HOOKS['main_loop_sleep_default'][0],args=(0x1234,0,0,0),gap=0)
    return [c for c in m.calls if c[0] in ('widget_dispatch_event_to_target_recursive','stock_input')]
def opens(): return [c for c in m.calls if c[0]=='fopen@GLIBC_2.2' and m.text(c[1])=='/mnt/data/q2-wheel.log']
m.word(m.event+O['EVENT_Y'],44); m.call(33,address=HOOKS['window_manager_dispatch_input_event'][0],args=(m.wm,m.event,0,0),event_type=O['EVT_POINTER_FIRST'],gap=0); m.pressed=1  # the event's x is its key's word
assert not heal(); m.now+=O['STALE_TOUCH_MS']-1; assert not heal() and not opens()
m.now+=1; steps=heal()
assert [c[0] for c in steps]==['widget_dispatch_event_to_target_recursive','stock_input']
assert steps[0][1]==m.top and m.pointer_inits[steps[0][2]]==(O['EVT_POINTER_ABORT'],0,0)
assert steps[1][1]==m.wm and m.pointer_inits[steps[1][2]]==(O['EVT_POINTER_UP_BEFORE']-1,33,44)
assert len(opens())==(1 if manifest['dev'] else 0)
if manifest['dev']: assert m.text(opens()[0][2])=='ab'
assert not heal()  # still pressed (stock's flag not what it reads): one try per STALE_TOUCH_MS, not every pass
m.now+=O['STALE_TOUCH_MS']; assert len(heal())==2
m.pressed=0; m.now+=O['STALE_TOUCH_MS']; assert not heal()  # nothing pressed: nothing to do
assert m.call()==11 and m.selected(w)==3; m.paint(w); assert m.drawn()
wm_event(O['EVT_POINTER_FIRST']); m.pressed=1; m.now+=O['STALE_TOUCH_MS']-1; wm_event(O['EVT_POINTER_FIRST']+2); m.now+=1; assert not heal()  # a move
wm_event(O['EVT_KEY_DOWN']); m.now+=O['STALE_TOUCH_MS']; assert len(heal())==2  # a key is no finger
m.pressed=0; passed()

m,w,es=walk(10,5,name='allmusic_page'); assert m.get(w+O['SCROLL_Y'])==204
w2,es2=m.page_list(10,extent=1000,name='allmusic_page')
assert m.paint(w2)==0 and m.selected(w2)==5 and m.get(w2+O['SCROLL_Y'])==204
assert m.sel()==(0,36,240,48)
assert m.confirm()==11 and m.dispatched()[0][1]==es2[5]; passed()
# The theme's recall: Minimal glides its 300 ms; Classic's list shows the remembered row at once.
for setup,ms in (([],300),([classic_light],0)):
    SETUP[:]=setup
    try: rm,_,_=walk(10,5,name='allmusic_page')
    finally: SETUP.clear()
    rw,_=rm.page_list(10,extent=1000,name='allmusic_page'); rm.calls=[]
    assert rm.paint(rw)==0 and rm.selected(rw)==5 and rm.get(rw+O['SCROLL_Y'])==204
    assert rm.moved()[0][0]==('scroll_view_scroll_delta_to' if ms else 'scroll_view_set_offset') and rm.nodes[rw].get('glide_ms',0)==ms
passed()

# Memory is per audited context: visiting another page leaves it alone.
w3,es3=m.page_list(10,extent=1000,name='display_page')
assert m.paint(w3)==0 and m.selected(w3)==0
w4,es4=m.page_list(10,extent=1000,name='allmusic_page')
assert m.paint(w4)==0 and m.selected(w4)==5; passed()
# A fixed menu opened forward starts at its top, the iPod's rule; a picker opens on its checked option, and a Return
# shows the page under it on the row it was left on.
fm,f0,_=walk(10,5); under=fm.top
f1,_=fm.page_list(10,extent=1000)
assert fm.paint(f1)==0 and fm.selected(f1)==0
pw,pes=fm.page_list(6,extent=1000,name='playmode_page'); fm.nodes[pes[2]]['children']=[fm.node('image',image='select')]
assert fm.paint(pw)==0 and fm.selected(pw)==2
fm.top=under; fm.word(fm.wm+O['W_KEY_TARGET'],under)
assert fm.paint(f0)==0 and fm.selected(f0)==5; passed()

# A stale remembered row is ignored when the new list is shorter.
w5,es5=m.page_list(2,extent=300,name='allmusic_page')
assert m.paint(w5)==0 and m.selected(w5)==0
assert m.confirm()==11 and m.dispatched()[0][1]==es5[0]; passed()

# A settled swipe stores the row the user sees, not the pre-swipe selection.
m=Machine(); w,es=m.page_list(10,extent=1000,name='allmusic_page')
m.paint(w); m.touch(); m.word(w+O['SCROLL_Y'],240); m.word(w+O['VIEW_ANIMATOR'],0x1234)
m.paint(w); assert m.selected(w)==0
m.word(w+O['VIEW_ANIMATOR'],0); m.paint(w); assert m.selected(w)==5
w2,es2=m.page_list(10,extent=1000,name='allmusic_page')
assert m.paint(w2)==0 and m.selected(w2)==5 and m.get(w2+O['SCROLL_Y'])==204; passed()

# Position memory follows row text across a recreation, not just the index.
m,w,es=walk(6,4,[f'track {i}' for i in range(6)],name='allmusic_page')
w2,es2=m.page_list(6,extent=1000,name='allmusic_page'); m.label(es2,[f'track {i}' for i in (4,0,1,2,3,5)])
assert m.paint(w2)==0 and m.selected(w2)==0
assert m.confirm()==11 and m.dispatched()[0][1]==es2[0]; passed()
# The same recall with (rows, detents, texts before, texts after recreation, recalled row).
for n,steps,before,after,want in (
        (6,3,[],[],3),  # rows without text fall back to the remembered index
        # Duplicate row text restores the occurrence the user left, not the first duplicate.
        (6,4,['Intro']*6,['Intro']*6,4),
        # After a re-sort, equal-text rows resolve to the occurrence nearest the old position.
        (6,4,[None]*4+['dup'],[None,'dup',None,None,None,'dup'],5),
        (6,3,[None]*3+['dup'],[None,None,'dup',None,'dup'],2),  # equal distance keeps the earlier
        # Two rows share a title; the second text decides before proximity does.
        (4,1,[('Intro','Artist A'),('Intro','Artist B'),'Intro','Intro'],
             ['Intro','Intro',('Intro','Artist A'),('Intro','Artist B')],3),
        # A subtitle missing from the recreated rows never blocks the primary match.
        (4,1,['Intro',('Intro','Artist B'),'Intro','Intro'],['Intro',None,None,'Intro'],0)):
    m,w,es=walk(n,steps,before,name='allmusic_page')
    w2,es2=m.page_list(n,extent=1000,name='allmusic_page'); m.label(es2,after)
    assert m.paint(w2)==0 and m.selected(w2)==want
    passed()


# An interrupted recall glide keeps the remembered row instead of adopting a visible one.
m,w,es=walk(10,5,name='allmusic_page'); w2,es2=m.page_list(10,extent=1000,name='allmusic_page'); m.glide=False
assert m.touch()==0
m.paint(w2); assert m.selected(w2)==5
w3,es3=m.page_list(10,extent=1000,name='allmusic_page')
assert m.paint(w3)==0 and m.selected(w3)==5; passed()
# A wheel detent after recreation interrupts recall and sets the offset immediately.
m,w,es=walk(10,5,name='allmusic_page'); w2,es2=m.page_list(10,extent=1000,name='allmusic_page'); m.glide=False
assert m.call()==11 and m.selected(w2)==6
assert m.moved()[-1][0]=='scroll_view_set_offset' and m.moved()[-1][3]==252; passed()

# A live list whose row count changes resets the selection without re-reading the table.
m,w,es=walk(10,5)
m.nodes[w]['children']=es[:6]; m.word(w+O['VIEW_CONTENT_H'],6*48); m.word(w+O['SCROLL_Y'],0)
m.paint(w); assert m.selected(w)==0; passed()



for start in (0,0xfffffff0):
    for key,direction in ((O['KEY_NEXT'],1),(O['KEY_PREV'],-1)):
        for count in (3,4,5):
            m=Machine(); m.now=start; w=m.page('home_page','slide_menu')
            assert m.call(key,gap=0)==11
            a,origin,goal,duration=slide(m,w)
            assert (origin,goal,duration)==(0,-direction*240,200)
            for i in range(1,count):
                m.advance(30); live=signed(m.get(w+O['SLIDE_OFFSET']))
                assert m.call(key,gap=0)==11
                assert slide(m,w)==(a,live,-direction*240*(i+1),120)
            m.advance(120)
            assert not m.slides and m.get(w+O['SLIDE_ANIMATOR'])==0
            assert m.get(w+O['SLIDE_OFFSET'])==0
            assert m.get(w+O['SLIDE_INDEX'])==(direction*count)%7
            assert m.nodes[m.nodes[w]['children'][(direction*count)%7]]['focused']==1
            m.advance(126); m.call(key,gap=0)
            assert slide(m,w)[3]==200
            m.advance(200); settled=m.get(w+O['SLIDE_INDEX']); m.advance(500)
            assert m.get(w+O['SLIDE_INDEX'])==settled and not m.slides
            passed()
# The theme's carousel steps: a glide takes its kind's ms and easing, fast ticks too.
# Classic's are 200 and 120 ms, sin_inout; another theme's rows are read the same way.
m=classic_light_new(Machine); w=m.page('home_page','slide_menu'); step_ticks(m,w,(0,200,8),(50,120,8))
m=Machine(); w=m.page('home_page','slide_menu'); set_motion(m,'step',250,2); set_motion(m,'step_fast',170,4)
step_ticks(m,w,(0,250,2),(50,170,4)); passed()
# A step's ms of 0 is an immediate move: no animator, a running one gone, the index there at once.
m=Machine(); w=m.page('home_page','slide_menu'); set_motion(m,'step',0,0); m.calls=[]
assert m.call(gap=500)==11 and not m.slides and m.get(w+O['SLIDE_ANIMATOR'])==0 and m.get(w+O['SLIDE_INDEX'])==1 and m.get(w+O['SLIDE_OFFSET'])==0
assert 'widget_animator_scroll_create' not in [c[0] for c in m.calls]
set_motion(m,'step',250,8); assert m.call(gap=500)==11 and slide(m,w)[3]==250
set_motion(m,'step_fast',0,0); assert m.call(gap=50)==11 and m.get(w+O['SLIDE_ANIMATOR'])==0 and m.get(w+O['SLIDE_OFFSET'])==0; passed()
# Stock's own glide of Home's cards: its arrows' (slide_menu_scroll_to_next and _prev) and a swipe's let-go, which calls
# slide_menu_scroll_to (0x60a240). Reduce Motion lands it in the same call, over a glide already running too.
def stock_glide():
    for reduce in '01':
        for name,step in (('slide_menu_scroll_to_next',1),('slide_menu_scroll_to_prev',-1),(0x60a240,1),('midway',1)):
            m=Machine(); w=m.page('home_page','slide_menu')
            for a in ('slide_menu_scroll_to_next','slide_menu_scroll_to_prev'): m.handlers.pop(syms[a],None)
            m.config['REDUCEMOTION']='0' if name=='midway' else reduce; first=m.get(w+O['SLIDE_INDEX'])
            if name=='midway':
                m.call(address=syms['slide_menu_scroll_to_next'],args=(w,0,0,0),gap=0); m.advance(50); assert m.get(w+O['SLIDE_OFFSET'])
                m.word(payload_syms['reduce_motion'],int(reduce))
            at=0x60a240 if name==0x60a240 else syms['slide_menu_scroll_to_next' if name=='midway' else name]
            m.call(address=at,args=(w,-240&0xffffffff if at==0x60a240 else 0,0,0),gap=0)
            if reduce=='0':
                assert m.slides and m.get(w+O['SLIDE_INDEX'])==first,name
                m.advance(600)
            elif name!='midway': assert not m.slides and not m.get(w+O['SLIDE_ANIMATOR']),name
            m.advance(600)
            assert not m.slides and not m.get(w+O['SLIDE_ANIMATOR']) and not m.get(w+O['SLIDE_OFFSET']),(reduce,name)
            if name!='midway': assert m.get(w+O['SLIDE_INDEX'])==(first+step)%7 and m.nodes[m.nodes[w]['children'][(first+step)%7]]['focused']==1,(reduce,name)
stock_glide(); passed()
# Reversal at either speed starts at the live position and actually travels backward,
# even when multiple intended destinations have accumulated.
for fast in (False,True):
    for key,reverse,sign in ((O['KEY_NEXT'],O['KEY_PREV'],1),(O['KEY_PREV'],O['KEY_NEXT'],-1)):
        m=Machine(); w=m.page('home_page','slide_menu'); m.call(key,gap=0)
        if fast:
            for _ in range(3): m.call(key,gap=20)
        m.advance(30); live=signed(m.get(w+O['SLIDE_OFFSET']))
        a=m.get(w+O['SLIDE_ANIMATOR']); m.call(reverse,gap=0)
        active,origin,goal,duration=slide(m,w)
        assert active==a and origin==live and duration==200 and (goal-live)*sign>0
        m.advance(200)
        assert m.get(w+O['SLIDE_INDEX'])==(-goal//240)%7 and not m.slides
        assert m.nodes[m.nodes[w]['children'][(-goal//240)%7]]['focused']==1
        passed()
# Exact fast-window boundary, stock rejection, and interaction resets.
for gap,want in ((200,120),(201,200)):
    m=Machine(); w=m.page('home_page','slide_menu'); m.call(gap=0); m.call(gap=gap)
    assert slide(m,w)[3]==want; passed()
for action in ('touch','center','click','leave','animating','pressed','unusable','missing'):
    m=Machine(); w=m.page('home_page','slide_menu'); home=m.top; m.call(gap=0)
    if action=='touch': m.call(address=HOOKS['on_wm_tsdown_before_fun'][0],gap=20)
    elif action=='center': m.release(20)
    elif action=='click': m.click(m.nodes[w]['children'][0],gap=20)
    elif action=='leave': m.page('playing_page'); m.call(gap=20); m.top=home
    elif action=='unusable':
        m.byte(syms['g_backlight_status'],0); m.call(gap=20); m.byte(syms['g_backlight_status'],1)
    elif action=='missing': m.call(args=(m.wm,0,0,0),gap=20)
    else: setattr(m,action,1); m.call(gap=20); setattr(m,action,0)
    assert m.call(gap=1)==11 and slide(m,w)[3]==200; passed()
# Stock's wheel lockout after Centre guards only its first LOCKOUT_KEEP x 100 ms, then clears.
m=Machine(); w=m.page('home_page','slide_menu'); m.call(gap=0)
m.byte(0xa51268,8); assert m.call(O['KEY_PREV'],gap=20,debounce=True)==11
assert not m.moved(); m.byte(0xa51268,0); m.call(gap=20); assert slide(m,w)[3]==120; passed()
m=Machine(); w=m.page('home_page','slide_menu'); m.call(gap=0)
m.byte(0xa51268,8-O['LOCKOUT_KEEP']); m.call(gap=20)
assert m.u.mem_read(O['KEY_LOCKOUT'],1)==b'\0' and slide(m,w)[3]==120; passed()
# Animator and callback allocation failures settle through stock selection.
for failure in ('slide_fail','slide_on_fail'):
    m=Machine(); w=m.page('home_page','slide_menu'); setattr(m,failure,True)
    m.call(gap=0)
    assert m.get(w+O['SLIDE_INDEX'])==1 and not m.get(w+O['SLIDE_ANIMATOR'])
    assert not m.slides and not m.slide_callbacks
    assert m.nodes[m.nodes[w]['children'][1]]['focused']==1
    setattr(m,failure,False); m.call(gap=20); assert slide(m,w)[3]==200; passed()

# A native activation also ends the prior wheel gesture when no pointer-down was delivered.
for home in (False,True):
    m=Machine(); w,es=m.page_list(40,extent=1920)
    if home:
        m.nodes[m.top]['name']='home_page'; m.nodes[w]['type']='slide_menu'
        m.word(w+O['SLIDE_INDEX'],0)
    m.call(gap=0)
    if not home: m.call(gap=50)
    m.click(es[0 if home else 2],gap=50)
    assert m.call(gap=50)==11
    if home: assert slide(m,w)[3]==200
    else: assert m.selected(w)==3
    passed()

# Centre consumes a touch interruption once; its second release must not stop the recall
# glide again and replace the armed row with a different visible row.
m=Machine(); w,es=m.page_list(10,name='allmusic_page'); m.paint(w)
for _ in range(5): m.call()
w,es=m.page_list(10,name='allmusic_page'); m.touch(); m.glide=False
assert m.release()==11 and m.selected(w)==5
assert m.release(100)==0 and m.screens==[0]
m.advance(300)
assert not m.clicks and not m.timers
passed()

# Rejecting an expired confirmation must not restore or consume the new scope's recall.
for virtual in (False,True):
    m=Machine()
    if virtual: w,rs,es=m.table_page(n=20)
    else: w,es=m.page_list(20,name='allmusic_page')
    off=O['TABLE_TOP'] if virtual else O['SCROLL_Y']
    m.paint(w)
    for _ in range(12): m.call()
    m.word(syms['g_class_type'],2); m.word(w+off,0); m.paint(w); m.release()
    before=dict(m.nodes[w])
    m.word(syms['g_class_type'],0xf001); m.advance(300)
    assert not m.clicks and not m.moved() and m.get(w+off)==0
    assert m.nodes[w]==before, 'rejected confirmation changed live selection properties'
    m.paint(w)
    assert m.selected(w)==12 and m.get(w+off)==540
    passed()

# Touch mode survives settling, unsupported pages, recreation and native clicks anywhere.
for virtual in (False,True):
    for click_only in (False,True):
        m=Machine()
        w,rs=m.list_surface(virtual)
        m.paint(w); assert m.drawn()
        if click_only: m.click(m.node('button'))
        else: m.touch()
        assert any(c[0]=='widget_invalidate_force' and c[1]==m.top for c in m.calls)
        off=O['TABLE_TOP'] if virtual else O['SCROLL_Y']
        anim=O['TABLE_ANIMATOR'] if virtual else O['VIEW_ANIMATOR']
        m.word(w+off,110)
        if virtual: m.bind(rs,110)
        m.word(w+anim,0x1234)
        m.paint(w); assert not m.drawn()
        m.word(w+anim,0); m.paint(w)
        assert m.selected(w)==3 and not m.drawn()
        old=m.top; m.page('playing_page'); m.touch(); m.call()
        m.top=old; m.paint(w); assert not m.drawn()
        # Returning to a recreated list preserves remembered selection, still without drawing.
        w,rs=m.list_surface(virtual)
        m.paint(w); assert m.selected(w)==3 and not m.drawn()
        m.confirm(); m.paint(w); assert m.drawn()  # centre-generated click stays visible
        m.touch(); m.pressed=1; m.call(); m.paint(w)
        assert not m.drawn()  # rejected wheel does not restore drawing
        m.pressed=0; m.call(); m.paint(w); assert m.drawn()
        passed()
