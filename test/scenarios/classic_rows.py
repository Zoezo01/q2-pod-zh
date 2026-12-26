"""Classic's rows and fonts, reboots, Key Tone, Home's menus, page transitions and Library's labels."""
from q2emu import *
load=HOOKS['ui_loader_load_widget_with_parent'][0]

for answer,want in ((0,[]),(10,[(0,'ROWART')])):
    m,view,_=display({},cls=RestartMachine,setup=classic_light); m.answer=answer; m.prompts=[]
    m.handlers[payload_syms['stock_reboot_trampoline']]='stock_reboot'
    art=m.nodes[view]['children'][-1]; f,ctx=m.handler(m.nodes[art]['children'][0],O['EVT_CLICK']); m.calls=[]
    assert m.call(address=f,args=(ctx,m.event,0,0),gap=0)==0 and m.prompts==['Restart to apply?']
    assert [(c[1],m.text(c[3])) for c in m.calls if c[0]=='write_int_config']==want and row_text(m,art)=='Row Art: On'
    assert [c[0] for c in m.calls if c[0]=='stock_reboot']==['stock_reboot'][:answer==10]
# Modern restarts from Classic too: OK saves THEME and Modern's presets where they differ (Cobalt, Square over a stored
# Rounded, Time in Title Off, Centred Now Playing On; Light Mode is On already), and Classic runs until the restart.
m,view,_=display({'ROUNDED':'1'},sub=4,cls=RestartMachine,setup=classic_light); classic_light_on(m); m.answer=10; m.prompts=[]
m.handlers[payload_syms['stock_reboot_trampoline']]='stock_reboot'; m.calls=[]
assert m.call(address=payload_syms['theme_pick'],args=(2,0,0,0),gap=0)==0 and m.prompts==['Restart to apply?']
writes=[(c[1],m.text(c[3])) for c in m.calls if c[0]=='write_int_config']
assert writes==[(2,'THEME'),(0,'TIMETITLE'),(4,'ACCENT'),(0,'ROUNDED'),(1,'NPCENTRED')],writes
assert [c[0] for c in m.calls if c[0]=='stock_reboot']==['stock_reboot']
t=m.call(address=payload_syms['theme'],args=(0,0,0,0),gap=0)&0xffffffff
assert m.text(m.get(t))=='Classic'
# Show Wordmark, Library on Home and Row Preview are plain choices (no set): on the booted set a click saves Off at once and asks nothing.
for sub,i,key,label in ((DISPLAY_STATUS,3,'SHOWQ2POD','Show Wordmark'),(DISPLAY_HOME,5,'HOMELIB','Library on Home'),
                       (DISPLAY_HOME,6,'ROWPREVIEW','Row Preview')):
    m,view,_=display({'TIMETITLE':'1'},sub=sub,cls=RestartMachine,setup=classic_light); classic_light_on(m); m.prompts=[]
    row=m.nodes[view]['children'][i]; f,ctx=m.handler(m.nodes[row]['children'][0],O['EVT_CLICK']); m.calls=[]
    assert m.call(address=f,args=(ctx,m.event,0,0),gap=0)==0 and m.prompts==[] and row_text(m,row)==label+': Off'
    assert [(c[1],m.text(c[3])) for c in m.calls if c[0]=='write_int_config']==[(0,key)],key
passed()
# The restart test applies the chosen theme's presets: from a booted Classic with Row Art Off (classic-light-text),
# Classic with its preset (On) boots classic_light, another set; with Row Art On, the set running. Minimal and Modern:
# always. From SET0, Classic restarts and Minimal and Modern don't.
for art,want in (('0',1),('1',0)):
    k=Machine(); k.config['ROWART']=art; classic_light_boot(k)
    assert [k.call(address=payload_syms['theme_restart'],args=(t,0,0,0),gap=0) for t in (1,0,2)]==[want,1,1],art
k=Machine(); assert [k.call(address=payload_syms['theme_restart'],args=(t,0,0,0),gap=0) for t in (0,1,2)]==[0,1,0]
passed()
# Classic's rows take its font inline in every state, at its title size, once (a second layout writes
# nothing); a title outside the font's characters falls back to bold.ttf (Cyrillic) or, when bold
# lacks them too, the stock font (CJK), at that size. Minimal's and Modern's rows get no font at all; Modern's
# Home rows stay bold, Classic's are in its font.
CLASSIC_LIGHT_T=theme_builtins()[1]; PX=CLASSIC_LIGHT_T['font_px[ROLE_TITLE]']
STATES=('normal','focused','disable')
fk,fb,ft=font_row(classic_light,'Title')
assert [fk.nodes[ft][f'style:{s}:font_name'] for s in STATES]==['classic-light']*3 and [fk.nodes[ft][f'style:{s}:font_size'] for s in STATES]==[PX]*3
fk.calls=[]; native_row_layout(fk,fb); assert not [c for c in fk.calls if c[0]=='widget_set_prop_str']
fk,fb,ft=font_row(classic_light,'Навстречу ветру'); assert [(fk.nodes[ft][f'style:{s}:font_name'],fk.nodes[ft][f'style:{s}:font_size']) for s in STATES]==[('bold',22)]*3  # 0.83 of 27: as tall as the face's capitals
fk,fb,ft=font_row(classic_light,'Moscow Москва'); assert fk.nodes[ft]['style:normal:font_name']=='bold' and fk.nodes[ft]['style:normal:font_size']==22  # one face a label: its Latin letters too
fk,fb,ft=font_row(classic_light,'日本語 Title'); assert fk.nodes[ft]['style:normal:font_name']=='default' and fk.nodes[ft]['style:normal:font_size']==22  # stock's face, its capitals as tall as bold's
for setup in (None,lambda k: k.config.update(THEME='2')):  # Minimal and Modern
    ck,cb,ct=font_row(setup,'Title'); assert not [p for p in ck.nodes[ct] if p.endswith(':font_name') or p=='_font']
# One label from Latin to Cyrillic and back: the answer changes with the text, so nothing stale stays. Minimal's
# Cyrillic never takes the scale: its px is the style's, nothing written.
fw=fk.node('hscroll_label',text='Songs'); fl=lambda t,want: (fk.nodes[fw].__setitem__('text',t),fk.call(address=payload_syms['theme_font'],args=(fw,0,-2,0),gap=0),[(fk.nodes[fw][f'style:{s}:font_name'],fk.nodes[fw][f'style:{s}:font_size']) for s in STATES]==[want]*3)[-1]
assert fl('Songs',('classic-light',27)) and fl('Песни',('bold',22)) and fl('Songs',('classic-light',27)) and fl('歌',('default',22)); passed()
# A virtual table binds a pooled row's text with no relayout (table_client's load loop, #217): ringnav_table_load runs stock's on_load_data (a PIC
# call), then each label its layout gave a face finds it again for the new text, at its own role's size (a title 27, a tall title 28); a label never
# themed stays as it was. Minimal's rows have no faces: the bind is stock's.
from build import TABLE_LOAD_CALL
assert struct.unpack_from('<I',demo,fileoff(demo,TABLE_LOAD_CALL))[0]==jal(payload_syms['ringnav_table_load'])
for setup in (classic_light,None): table_load_faces(setup)
passed()
for config,face in (({},'default'),):
    ck=Machine(); ck.config.update(config); cw=ck.node('hscroll_label',text='Песни'); ck.call(address=payload_syms['theme_font'],args=(cw,3,-1,0),gap=0)
    assert ck.nodes[cw]['style:normal:font_name']==face and 'style:normal:font_size' not in ck.nodes[cw],config
passed()
for setup,face in ((lambda k: k.config.update(THEME='2'),'default'),(classic_light,'classic-light')):  # Modern's Home: stock's face
    SETUP[:]=[setup]; hk=QueueMachine(); SETUP.clear(); home=asset_tree(hk,HOME_PAGE);  # QueueMachine reads THEME in its constructor hk.handlers[HOOKS['home_page_init'][0]+12]='stock_home'
    hk.call(address=HOOKS['home_page_init'][0],args=(home,0,0,0),gap=0)
    labels=[n for n,v in hk.nodes.items() if v['type']=='hscroll_label' and v.get('style:normal:font_name')]
    assert labels and {hk.nodes[l]['style:normal:font_name'] for l in labels}=={face},face
passed()
# The fast-scroll letter (draw_centred) takes Classic's face under Classic, the system font under Minimal and Modern.
for setup,face in ((classic_light,'classic-light'),(lambda k: None,'default'),(lambda k: k.config.update(THEME='2'),'default')):
    lm=Machine(); setup(lm); lm.word(lm.canvas+O['CANVAS_ALIGN_V'],2); lm.word(lm.canvas+O['CANVAS_ALIGN_H'],3)
    lw,les=lm.page_list(40,extent=40*48,name='allmusic_page')
    for e in les: lm.nodes[e]['text']='row'
    lm.paint(lw,gap=0)
    for _ in range(4): lm.call(gap=100)
    lm.paint(lw,gap=0); assert [l['font'][0] for l in lm.letters]==[face],(face,lm.letters)
passed()
CONFIG.clear(); CONFIG.update(ACCENT='3'); m=scrub_page()
assert m.nodes[m.slider][FG]==FILL_HI; passed()  # Minimal: no accent
for cfg in (dict(THEME='1',CLASSIC_LIGHT_ACCENT='3'),dict(THEME='2')):  # Classic, Modern (ACCENT 3, as above)
    CONFIG.update(cfg); m=QueueMachine(queue=3,pos=1); m.handlers[playing+12]='stock_playing'
    m.slider=m.node('slider','slider_play',max=225,value=100)
    m.win=m.top=m.node('window','playing_page',[m.slider,m.node('label','label_playtime')]); m.word(m.win+O['W_PARENT'],m.wm)
    m.call(address=playing,args=(m.win,7,0,0),gap=0)
    assert m.nodes[m.slider][FG]==signed(color_t(ACCENTS[3][2])); centre(m)
    assert m.nodes[m.slider][FG]==-1; centre(m,50); assert m.nodes[m.slider][FG]==signed(color_t(ACCENTS[3][2]))
    assert {m.nodes[m.slider][f'style:{s}:fg_color'] for s in ('normal','pressed','over','focused')}=={m.nodes[m.slider][FG]}; passed()  # a touch keeps the accent
    assert all(m.nodes[m.slider][f'style:{s}:icon']==0 for s in ('normal','pressed','over','focused','disable')); passed()  # no knob: stock's default slider style would supply rounded_n/_o/_p

# Home at init (Minimal and Modern; Classic's in classic_light_home): Split halves the screen and shows the art; Full
# widens the list to the screen and its rows' tap targets to HOME_FULL_ROW (Modern: HOME_MODERN_ROW) and hides it.
for config,listw,roww,shown in (({'HOME':'1'},375,O['HOME_FULL_ROW'],0),({},O['HOME_SPLIT_W'],O['HOME_SPLIT_W'],1),
                                ({'HOME':'1','THEME':'2'},375,O['HOME_MODERN_ROW'],0),({'THEME':'2'},O['HOME_SPLIT_W'],O['HOME_SPLIT_W'],1)):
    CONFIG.clear(); CONFIG.update(config); m=CoverflowMachine(); m.open()
    rowsw=[m.get(w+O['W_W']) for w in [m.list,*m.imgs]]
    assert rowsw==[listw]+[roww]*len(HOME_ROWS) and m.nodes[m.art].get('visible',1)==shown,(config,rowsw); passed()
# A page list on the half's paper: page_list writes black inline, the colour hook answers the half's paper for it and the page.
for light,paper in (('1',0xffffffff),('0',0xff000000)):
    SETUP[:]=[lambda k:(k.config.update(LIGHT=light),classic_light(k))]; pp=CoverflowMachine(); SETUP.clear(); classic_light_on(pp); pp.top=pp.node('window','era_page')
    lv=pp.call(address=payload_syms['page_list'],args=(pp.top,pp.top,0,pp.string('Era')),stack=(4,64),gap=0)&0xffffffff; lv=pp.get(lv+O['W_PARENT'])
    assert pp.nodes[lv]['type']=='list_view' and pp.nodes[lv]['style:normal:bg_color']==-0x1000000
    for w in (pp.top,lv): begin(pp,w); assert style_color(pp,0xff000000,'bg_color')[1]==paper,light
passed()
CONFIG.clear()

# Wheel precision (docs/internals.md, Wheel movement): every tick moves, the list ends, and Key Tone
# moved from the press to the row change.
KEYDOWN=HOOKS['on_wm_keydown_before_fun'][0]
TONE=syms['g_keytone_flag']; SOUND_LATCH=0xa51270; KEY_LATCH=0xa51268  # stock: one click a press; wheel lockout
def audible(m,tone=1):
    """Key Tone as on the device: the real stock buzzeer_switch runs, and only the system() command it
    hands the MCU, the hardware boundary, is mocked."""
    m.handlers.pop(syms['buzzeer_switch'],None); m.mock('system@GLIBC_2.0'); m.byte(TONE,tone)
    m.handlers[syms['pthread_create@GLIBC_2.2']]='thread:run'  # the click's worker, run at once
    return m
def press(m,key=NEXT,gap=1000):
    """The window manager's key-down-before through the stock entry (iPod: the hook), leaving the stock
    latches as stock does. Returns its buzzer commands; the Key Tone byte must come back as it was."""
    tone=bytes(m.u.mem_read(TONE,1))
    m.down=m.call(key,address=KEYDOWN,event_type=O['EVT_KEY_DOWN_BEFORE'],gap=gap,debounce=True)
    assert bytes(m.u.mem_read(TONE,1))==tone
    return buzzes(m)
def lift(m,key=NEXT):
    """Its key-up-before, at once; m.ret is the hook's result."""
    tone=bytes(m.u.mem_read(TONE,1))
    m.ret=m.call(key,event_type=O['EVT_KEY_UP_BEFORE'],gap=0,debounce=True)
    assert bytes(m.u.mem_read(TONE,1))==tone and m.u.mem_read(SOUND_LATCH,1)==b'\0'
    return buzzes(m)
def tick(m,key=NEXT,gap=1000): return press(m,key,gap)+lift(m,key)
def debounced(m):
    """Stock's wheel lockout after a button runs out: on_wm_timer_setup_state counts it down."""
    for _ in range(8): assert m.call(address=syms['on_wm_timer_setup_state'],args=(0,0,0,0),gap=0,debounce=True)==8
    assert m.u.mem_read(KEY_LATCH,1)==b'\0'
def routed(m,status=3,way=0,po=0,bal=0):
    """Key Tone's routing (ringnav_buzzer): the stock leaves run on these play status, output way and jacks."""
    for n in ('mclGetPlayStatus','mclGetOutputWay'): m.handlers.pop(syms[n],None)
    m.word(PLAY_STATUS,status); m.word(OUTPUT_WAY,way); m.byte(syms['g_po_status'],po); m.byte(syms['g_bal_status'],bal)
    return m
# Every Key Tone click (stock's three and ringnav()'s) goes through buzzeer_switch: with nothing plugged
# in, the buzzer as stock, playing or not; with either jack plugged in or a Bluetooth (1) or USB (2)
# output, none; Key Tone off, none.
for kw,want in (({'status':1},1),({},1),({'status':2},1),({'po':1},0),({'bal':1},0),({'way':1},0),
                ({'way':2},0),({'status':2,'po':1},0)):
    m=routed(audible(Machine()),**kw); m.call(address=syms['buzzeer_switch'],args=(1,0,0,0))
    assert buzzes(m)==want,kw
m=routed(audible(Machine(),tone=0)); m.call(address=syms['buzzeer_switch'],args=(1,0,0,0)); assert not buzzes(m); passed()
# Click With Headphones (IPOD KEYTONEHP=1): the buzzer clicks with either jack or BT/USB too, as stock; Key
# Tone off is still silent.
for kw,tone,want in (({'po':1},1,1),({'bal':1},1,1),({'way':1},1,1),({'way':2},1,1),({'po':1},0,0),({},0,0)):
    m=Machine(); m.config['KEYTONEHP']='1'; m=routed(audible(m,tone=tone),**kw)
    m.call(address=syms['buzzeer_switch'],args=(1,0,0,0)); assert buzzes(m)==want,(kw,tone)
passed()
# The click's own write (tone_worker). The cases above have no /dev/mcu, so they sound through stock's
# command. With one, the worker hands the MCU what cmd_mcu write_str buzzer does: libhardware2's
# mcu_write_data_timeout request with the string, its length with the NUL and cmd_mcu's timeout, twelve
# bytes as the Q2's kernel reads them, then closes it, and stock's command never runs.
class McuMachine(Machine):
    def __init__(self):
        super().__init__(); self.mcu=[]
        for n in ('open','ioctl','close'): self.handlers[syms[n+'@GLIBC_2.0']]='mcu:'+n
    def hook(self,u,address,size,unused):
        name=self.handlers.get(address,''); a,b,c=[u.reg_read(r) for r in REGS[:3]]
        if not name.startswith('mcu:'): return super().hook(u,address,size,unused)
        if name=='mcu:open': assert (self.text(a),b)==('/dev/mcu',2); self.mcu.append('open'); ret=9
        elif name=='mcu:ioctl': self.mcu.append((a,b,self.text(self.get(c)),self.get(c+4),self.get(c+8))); ret=7
        else: self.mcu.append(('close',a)); ret=0
        self.returns(ret,clobber=True)
m=routed(audible(McuMachine())); m.call(address=syms['buzzeer_switch'],args=(1,0,0,0))
assert m.mcu==['open',(9,0x80044d76,'buzzer',7,300000),('close',9)] and not buzzes(m); passed()
# A reboot keeps the place (playback.c ringnav_reboot): Restart (device_reboot) and the firmware update's
# dialog, which stops the player before it flashes, save as power-off does (save_memoryplay_info, which
# ringnav_savequeue hooks) before stock runs, with the dialog's arguments; a stopped player (1) saves nothing.
for entry,stock in (('device_reboot','reboot'),('dialog_checkfw_dialog_init','checkfw')):
    for status in (1,2,3):
        m=Machine(); m.handlers.pop(syms['mclGetPlayStatus'],None); m.word(PLAY_STATUS,status)
        m.handlers[payload_syms[f'stock_{stock}_trampoline']]='stock_'+stock
        m.call(address=syms[entry],args=(0x1234,0x5678,0,0),gap=0)
        got=[c for c in m.calls if c[0] in ('save_memoryplay_info','stock_'+stock)]
        assert [c[0] for c in got]==['save_memoryplay_info'][:status!=1]+['stock_'+stock],(entry,status)
        assert stock!='checkfw' or got[-1][1:3]==(0x1234,0x5678)
passed()

def turn(m,w,gaps,key=NEXT):
    got=[]
    for gap in gaps: assert m.call(key,gap=gap)==11; got.append(m.selected(w))
    return got
# 1. Every tick moves, however soon after the last (the wheel's ticks are real travel).
# Short and long lists and virtual tables, from row 0.
for table in (False,True):
    for count in (16,40):
        for gaps in ((1000,80),(1000,140),(1000,100,100),(1000,50,100),(1000,100,141,100,100)):
            m=Machine()
            if table:
                w,rs,es=m.table_page(n=4,name='playerqueue_page',rebind=True); m.word(w+O['TABLE_ROWS'],count)
            else: w,es=m.page_list(count,extent=count*48)
            m.paint(w); assert turn(m,w,gaps)==list(range(1,len(gaps)+1)),(table,count,gaps)
            passed()
# Home as built: the same, its ends bump then wrap after a pause, and Centre opens the row that is highlighted.
m=Machine(); view,imgs=home_list(m); click_target(m,imgs[2]); m.paint(view)
assert turn(m,view,(1000,100,100,1000,100,100,1000,100,400))==[1,2,3,4,5,6,7,7,0]
assert m.get(view+O['SCROLL_Y'])==0 and turn(m,view,(1000,400,100,100,100),PREV)==[0,7,6,5,4]
assert m.confirm()==11 and m.dispatched()[0][1]==imgs[4]; passed()
# A BUTTONS dialog: the same between its buttons, and nothing scrolls.
m=Machine(); d=m.node('dialog','confirminfo_dialog'); m.word(d+O['W_PARENT'],m.wm); m.top=d
buttons=[m.entry(d,220) for _ in range(3)]; m.nodes[d]['children']=buttons
for b,x in zip(buttons,(20,147,274)): m.word(b+O['W_X'],x); m.word(b+O['W_W'],80); m.word(b+O['W_H'],80)
m.paint(d); got=[]
for gap in (1000,100,100): assert m.call(gap=gap)==11 and not m.moved(); got.append(m.selected(d))
assert got==[1,2,2] and m.confirm()==11 and m.dispatched()[0][1]==buttons[2]; passed()

# 4. List ends. Reaching an end ends the run, and every
# tick against an end bumps and re-arms the stop, so ticks below the pause never wrap, and only a tick
# EDGE_PAUSE_MS after the last one does, once. The tick after the wrap is a first one.
def ring(name='playlist_page'):
    m=Machine(); w,es=m.page_list(6,height=96,extent=288,name=name); m.paint(w)
    assert turn(m,w,(1000,)*5)==[1,2,3,4,5]
    return m,w,es
m,w,es=ring()
short_gaps=(100,150,150,O['EDGE_PAUSE_MS']-1)
for gap in (100,*short_gaps):
    assert m.call(gap=gap)==11 and m.selected(w)==5 and m.get(w+O['SCROLL_Y'])==192,gap
    m.paint(w,gap=0); assert m.sel()==(0,42,240,48)  # bumped against the end
assert m.call(gap=O['EDGE_PAUSE_MS'])==11 and m.selected(w)==0 and m.get(w+O['SCROLL_Y'])==0
m.paint(w,gap=0); assert m.sel()==(0,0,240,48)
assert turn(m,w,(100,100,100))==[1,2,3] and turn(m,w,(100,100,100),PREV)==[2,1,0]
assert m.call(PREV,gap=100)==11 and m.selected(w)==0
m.paint(w,gap=0); assert m.sel()==(0,6,240,48)   # bumped down at the top, on the first tick
assert m.call(PREV,gap=O['EDGE_PAUSE_MS'])==11 and m.selected(w)==5; passed()
# A list that loads more at its end keeps hard ends: no bump and no wrap, however long the pause.
m,w,es=ring('tidal_mycollection_page')
for gap in (100,O['EDGE_PAUSE_MS'],1000):
    assert m.call(gap=gap)==11 and m.selected(w)==5
    m.paint(w,gap=0); assert m.sel()==(0,48,240,48)
passed()

# 5. Key Tone follows the row. Each tick is the pair the window manager delivers: key-down-before
# through the hook and the stock callback, then key-up-before. The count is the buzzer commands
# the real buzzeer_switch issues. On Home as built, four ticks leave rows 1, 2, 3, 4 and click
# once each; stock's one-click-per-press latch is set by the press and cleared by the
# release, as without the hook.
def home_machine(tone=1):
    m=audible(Machine(),tone); view,imgs=home_list(m); click_target(m,imgs[2]); m.paint(view)
    return m,view
m,view=home_machine(); got=[]
for gap in (1000,100,100,1000):
    n=press(m,gap=gap); assert n==0 and m.down==0 and m.u.mem_read(SOUND_LATCH,1)==b'\x01'
    got.append((n+lift(m),m.selected(view))); assert m.ret==11
assert got==[(1,1),(1,2),(1,3),(1,4)],got; passed()
# Slow ticks click on every row; Home's end bumps silently, then the wrap after a pause clicks;
# a repaint and a long wait add nothing.
m,view=home_machine()
assert [tick(m) for _ in range(7)]==[1]*7 and m.selected(view)==7
assert [tick(m,gap=gap) for gap in (1000,50,400,100)]==[0,0,1,1] and m.selected(view)==1
m.paint(view); assert not buzzes(m)
m.advance(10000); assert not buzzes(m); passed()
# buzzeer_switch also runs when it is silent, so its calls are not the count: stock always calls
# it on the press, with Key Tone held off; a row change adds the release's call.
m,view=home_machine(); seen=[]
m.u.hook_add(UC_HOOK_CODE,lambda u,a,size,x: seen.append(u.mem_read(TONE,1)[0]),begin=syms['buzzeer_switch'],end=syms['buzzeer_switch'])
assert tick(m)==1 and seen==[0,1] and tick(m,gap=100)==1 and seen==[0,1,0,1]; passed()
# An accelerated step is one click however many rows it takes (100ms ticks step
# 1,1,1,2,2,3,3,4,4,5,5,6,6,7,7,8 rows).
m,w,es=long_list(100,audible(Machine()))
assert [tick(m,gap=100) for _ in range(16)]==[1]*16 and m.selected(w)==65; passed()
# An end bump is silent and the wrap clicks once; the tick after it is a first one and clicks.
m=audible(Machine()); w,es=m.page_list(6,height=96,extent=288,name='playlist_page'); m.paint(w)
assert sum(tick(m) for _ in range(5))==5 and m.selected(w)==5
assert [tick(m,gap=gap) for gap in short_gaps]==[0,0,0,0] and m.selected(w)==5
assert tick(m,gap=O['EDGE_PAUSE_MS'])==1 and m.selected(w)==0
assert tick(m,gap=100)==1 and m.selected(w)==1; passed()
# Rejected input is silent: a finger down, a window animation (held, its tick plays after),
# stock's wheel lockout after a button (until its countdown ends), and a turn while the screen
# is locked still clicks as stock.
m,w,es=long_list(8,audible(Machine()))
for field in ('pressed','animating'):
    setattr(m,field,1); assert tick(m)==0 and m.ret==11 and m.selected(w)==0; setattr(m,field,0)
m.advance(O['HOLD_POLL_MS']); assert m.selected(w)==1 and not m.timers  # the slide's tick plays after it
assert press(m,RETURN)==1 and lift(m,RETURN)==0 and m.ret==0 and m.u.mem_read(KEY_LATCH,1)==b'\x08'
assert tick(m)==0 and m.ret==11 and m.selected(w)==1
debounced(m); assert tick(m)==1 and m.selected(w)==2; passed()
# Restoring the selection is not a step: a recreated page recalls its row on paint silently.
m,w,es=long_list(20,audible(Machine()))
assert [tick(m) for _ in range(6)]==[1]*6 and m.selected(w)==6
w2,es2=m.page_list(20,extent=960,name='allmusic_page'); m.paint(w2)
assert m.selected(w2)==6 and not buzzes(m); passed()
# Centre is a button: its press clicks as stock, and the delayed confirmation adds nothing.
m,w,es=long_list(8,audible(Machine()))
assert press(m,CENTER)==1 and lift(m,CENTER)==0 and m.ret==11
m.advance(O['DOUBLE_CLICK_MS']); assert m.clicks==[es[0]] and not buzzes(m); passed()

# 6. The Key Tone setting. Off: everything above is silent and the rows still move. The click
# uses the setting at the moment of the step, and the byte is never left changed: press() and
# lift() check it after every call, whatever its value.
m,view=home_machine(tone=0)
assert [tick(m) for _ in range(4)]==[0,0,0,0] and m.selected(view)==4 and m.u.mem_read(TONE,1)==b'\0'; passed()
m,view=home_machine()
assert press(m)==0; m.byte(TONE,0); assert lift(m)==0 and m.selected(view)==1      # switched off in between
assert press(m)==0; m.byte(TONE,1); assert lift(m)==1 and m.selected(view)==2      # and back on
m.byte(TONE,0x5a); assert tick(m)==1 and m.u.mem_read(TONE,1)==b'\x5a'; passed()
# The paths outside row navigation sound exactly as the stock binary does, press for press,
# and do what they did: the volume, a scrub, the carousels, the pixel-scroll fallback, the
# buttons, a held key, a double press, and the wheel with the screen off or locked.
def stock(keys,**flags):
    s=audible(Machine(patched=False))
    for flag,value in flags.items(): s.byte(syms[flag],value)
    out=[]
    for key in keys:
        out.append(press(s,key)); s.call(key,address=HOOKS['on_wm_keyup_before_fun'][0],gap=0,debounce=True)
    return out
m=audible(Machine()); m.page('playing_page')
assert [tick(m,key) for key in (NEXT,PREV,NEXT)]==stock((NEXT,PREV,NEXT))==[1,1,1] and m.ret==0; passed()
m=audible(scrub_page()); centre(m); debounced(m)  # the double press's stock wheel lockout runs out
assert [tick(m,gap=100) for _ in range(3)]==stock((NEXT,)*3)==[1,1,1] and m.nodes[m.slider]['value']==130; passed()
m=audible(CoverflowMachine()); m.open()
assert [tick(m,gap=20) for _ in range(2)]==[1,1] and slide(m,m.slide)[3]==120; passed()
m=audible(Machine()); m.page('sysset_page','slide_menu')
assert tick(m)==1 and [c[0] for c in m.moved()]==['slide_menu_scroll_to_next']; passed()
m=audible(Machine()); w=m.page(t='table_client')
assert [tick(m,gap=100) for _ in range(3)]==[1,1,1] and m.get(w+O['TABLE_TOP'])==288; passed()
keys=(CENTER,RETURN,O['KEY_PLAY'],222,223)
m,w,es=long_list(8,audible(Machine()))
assert [tick(m,key) for key in keys]==stock(keys)==[1]*5 and m.selected(w)==0; passed()
# Either jack or Bluetooth in: the buttons and a row change are silent.
for kw in ({'po':1},{'bal':1},{'way':1}):
    m,w,es=long_list(8,routed(audible(Machine()),**kw))
    assert tick(m)==0 and m.selected(w)==1 and [tick(m,key) for key in keys]==[0]*5
    assert m.u.mem_read(TONE,1)==b'\x01'
passed()
# Music playing with nothing plugged in: the speaker still clicks.
m,w,es=long_list(8,routed(audible(Machine()),status=2))
assert tick(m)==1 and m.selected(w)==1 and [tick(m,key) for key in keys]==[1]*5; passed()
# A held key clicks once: stock's latch holds through its repeats and the long-press event.
m,w,es=long_list(8,audible(long_machine()))
assert [press(m,RETURN),press(m,RETURN,gap=500)]==[1,0]; long_return(m); assert not buzzes(m) and lift(m,RETURN)==0
assert len(destinations(m))==0 and press(m,RETURN)==1; passed()
m,w,es=long_list(3,audible(Machine()))
assert press(m,CENTER)==1 and m.release()==11 and press(m,CENTER,gap=100)==1 and m.release()==0 and m.screens==[0]; passed()
for flags in (dict(g_backlight_status=0),dict(g_backlight_status=0,g_keylock_flag=1,g_keylock_mode=1),
              dict(g_lockscreen_pageflag=1),dict(g_testmode_flag=1)):
    m,w,es=long_list(8,audible(Machine()))
    for flag,value in flags.items(): m.byte(syms[flag],value)
    locked='g_keylock_flag' in flags
    first=tick(m); ui_pass(m)  # each key its own pass, as its 1000 ms gap makes it: dark, a pass clicks once
    assert [first,tick(m,CENTER)]==stock((NEXT,CENTER),**flags)==[0 if locked else 1,1],flags
    assert m.selected(w)==0; passed()
# Screen off, the ticks one idle slept through are dispatched in one pass and click once (tone_dark); the
# next pass clicks again. Lit, each clicks, as stock.
for lit,want in ((0,[1,0,1]),(1,[1,1,1])):
    m,w,es=long_list(8,audible(Machine())); m.byte(syms['g_backlight_status'],lit)
    got=[tick(m),tick(m)]; ui_pass(m); assert got+[tick(m)]==want,lit
passed()
# Between a press and its release the page may change. List to volume: the silenced press is
# spent, the volume step is stock's, and the next press there clicks. Volume to list: stock
# already clicked, so the row change adds none.
m,w,es=long_list(8,audible(Machine())); lst=m.top
assert press(m)==0; m.page('playing_page'); assert lift(m)==0 and m.ret==0 and m.selected(w)==0
assert tick(m)==1 and m.ret==0
assert press(m)==1; m.top=lst; assert lift(m)==0 and m.ret==11 and m.selected(w)==1
assert tick(m)==1 and m.selected(w)==2; passed()
# A recreated page between the two, or a surface rebuilt at the same address: one click for the
# one row change on the live list.
m,w,es=long_list(8,audible(Machine()))
assert press(m)==0; w2,es2=m.page_list(8,extent=8*48,name='allmusic_page'); m.paint(w2,gap=0)
assert lift(m)==1 and m.selected(w2)==1 and m.selected(w)==0
wiped(m,w2); m.paint(w2,gap=0); assert m.selected(w2)==1 and tick(m)==1 and m.selected(w2)==2; passed()
# A dropped release (AWTK aborts pressed keys when windows change) leaves nothing behind. The
# next pair on the list clicks once. A new press elsewhere is stock's again: stock's own latch,
# still set by the dropped press, skips one click there, then the volume clicks as before. A
# release without its press moves the row silently, and a button's press takes the ownership
# back (stock's lockout then rejects that wheel release). Key Tone is never left off.
m,w,es=long_list(8,audible(Machine())); lst=m.top
assert press(m)==0 and tick(m)==1 and m.selected(w)==1
assert press(m)==0; m.page('playing_page'); assert [tick(m),tick(m)]==[0,1] and m.ret==0
m.top=lst; assert lift(m)==0 and m.ret==11 and m.selected(w)==2
assert press(m)==0 and press(m,RETURN)==0 and lift(m)==0 and m.ret==11 and m.selected(w)==2
assert lift(m,RETURN)==0 and press(m,RETURN)==1 and lift(m,RETURN)==0
debounced(m); assert tick(m)==1 and m.selected(w)==3
m.advance(10000); assert not buzzes(m) and m.u.mem_read(TONE,1)==b'\x01'; passed()
CONFIG.clear()

# Shuffle and Most Played: after stock's 11 Local Music rows, more in the same widgets and styles,
# moved first. The Shuffle row opens shuffle_page; its Shuffle Songs row saves shuffle as the
# play-mode setting does and plays every song (library class 0xf001) from a random track, leaving the staging deque
# as it was. Picks leave the page open; an empty library only says so. Most Played plays the
# counted songs, most played first, and leaves the play mode alone.
m=built_with(ShuffleMachine,dict(HIDEFAV='0',HIDEHIRES='0',HIDELONG='0',SHORTCUT='3')); stock=[m.node('list_item') for _ in range(11)]
view=m.node('scroll_view','scroll_view_localmusic',stock); m.top=m.node('window','localmusic_page',[view])
assert m.call(address=HOOKS['localmusic_page_init'][0],args=(m.top,5,0,0),gap=0)==0
assert m.calls[0][:3]==('stock_localmusic',m.top,5)
# Library order: Search, Shuffle; Artist, Album, All Songs, Genre, Era, Playlist, Favourites, Ratings;
# Recently Added, Recent, Most Played, Frequent (hidden: Most Played is its list), Hi-Res, Long Songs; Apps (hidden: no
# card app for it), Games (hidden: no card game), App Store; then Update Library, last (stock rows by get_localmusic_showinfo index).
search,*kids=m.nodes[view]['children']; row,era,rated,top,long=kids[0],kids[5],kids[8],kids[11],kids[14]
button=m.nodes[search]['children'][0]; icon,label,into=m.nodes[button]['children']
assert m.nodes[icon]['image']=='navbar_search' and m.nodes[label]['text']=='Search' and m.handler(button,O['EVT_CLICK'])==(syms['stock_search'],0)
assert [kids[i] for i in (*range(1,5),6,7,9,10,12,13,18)]==[stock[i] for i in (3,2,1,4,10,6,9,8,7,5,0)] and m.nodes[row]['style']=='s_listitem_black'
icon,label,into=m.nodes[m.nodes[era]['children'][0]]['children']
assert m.nodes[icon]['image']=='local_era' and m.nodes[label]['text']=='Era' and m.nodes[into]['image']=='list_into'
icon,label,into=m.nodes[m.nodes[kids[16]]['children'][0]]['children']
assert m.nodes[icon]['image']=='local_games' and m.nodes[label]['text']=='Games' and len(kids)==19
for k,image,text,fn in ((15,'local_apps','Apps','addon_apps'),(17,'local_store','App Store','shelf_open')):
    button=m.nodes[kids[k]]['children'][0]; icon,label,into=m.nodes[button]['children']
    assert m.nodes[icon]['image']==image and m.nodes[label]['text']==text and m.handler(button,O['EVT_CLICK'])[0]==payload_syms[fn]
icon,label,into=m.nodes[m.nodes[long]['children'][0]]['children']
assert m.nodes[icon]['image']=='local_longsongs' and m.nodes[label]['text']=='Long Songs'
assert [k for k in kids if not m.nodes[k].get('visible',1)]==[stock[7],kids[15],kids[16]]  # Frequent, and Apps and Games with no card app or game for them
# The stock click reads the button's original name. It opens Home's Favourites list.
fav=m.node('button','6'); m.word(fav+0x10,m.string('6')); m.nodes[stock[6]]['children']=[fav]
nav=m.handlers[syms['navigator_to_with_context']]; m.mock('navigator_to_with_context')
for click in (0x538c2c,payload_syms['home_shortcut_open']):
    assert m.call(address=click,args=(fav,m.event,0,0),gap=0)==0
    assert [(m.text(c[1]),c[2]) for c in m.calls if c[0]=='navigator_to_with_context']==[('localmusic/allmusic_page',0xf00a)]
m.handlers[syms['navigator_to_with_context']]=nav
icon,label,into=m.nodes[m.nodes[top]['children'][0]]['children']
assert m.nodes[icon]['image']=='local_frequentplay' and m.nodes[label]['text']=='Most Played'
icon,label,into=m.nodes[m.nodes[rated]['children'][0]]['children']
assert m.nodes[icon]['image']=='local_fav' and m.nodes[label]['text']=='Ratings' and m.nodes[into]['image']=='list_into'
# The Shuffle row: the local_shuffle icon, its label and stock's list_into trailing image, as the
# stock Local Music categories place them. Its button has no name, so stock's row click ignores it.
button=m.nodes[row]['children'][0]; icon,label,into=m.nodes[button]['children']
assert (library_body,library_icon_w,library_icon_x,library_draw_type)==(68,52,8,1)
assert m.nodes[button]['style']=='s_btn_listitem' and [m.get(button+O[k]) for k in ('W_X','W_Y','W_W','W_H')]==[20,0,335,library_body]
assert m.nodes[icon]['image']=='local_shuffle'
for k in (row,rated,top,long): library_geometry(m,k)
assert m.nodes[label]['style']=='s_scrlabel_white24l' and m.nodes[label]['text']=='Shuffle' and not m.nodes[button].get('name')
assert m.nodes[into]['image']=='list_into' and [m.get(into+O[k]) for k in ('W_X','W_Y','W_W','W_H')]==[282,0,50,library_body]
f,ctx=m.handler(button,O['EVT_CLICK'])
assert m.call(address=f,args=(ctx,m.event,0,0),gap=0)==0
# It opens the menu: a black shuffle_page holding the three 48px rows and the grey note under them.
# The note is no tap target, so the wheel never lands on it. A second press opens nothing new.
page=m.top; assert m.nodes[page]['name']=='shuffle_page' and m.nodes[page]['style:normal:bg_color']==-0x1000000
assert m.call(address=f,args=(ctx,m.event,0,0),gap=0)==0 and m.top==page
m.page=page; menu=m.find('scroll_view'); rows=m.nodes[menu]['children']
def caption(r): return m.nodes[m.nodes[r]['children'][0]]['text']
assert [m.get(r+O['W_H']) for r in rows]==[48]*3 and [caption(r) for r in rows]==['Shuffle Songs','Shuffle Albums','Shuffle Folders']
assert m.texts()==['Shuffle']+[caption(r) for r in rows]+['Albums and folders take a moment to shuffle']
note=m.nodes[page]['children'][-1]
assert m.nodes[note]['type']=='hscroll_label' and m.nodes[note]['style:normal:text_color']==-0x555556 and m.nodes[note]['style:normal:font_size']==16 and not m.nodes[note].get('handlers')
# Shuffle Songs from the menu: the stock play-mode save, a random start, the staging deque kept.
def called(n): return [c[1:3] for c in m.calls if c[0]==n]
f0,ctx0=m.handler(rows[0],O['EVT_CLICK']); m.stock_load=1; m.handlers[payload_syms['playback_shuffle']]='stock_playback_shuffle'  # a payload call: no t9
assert m.call(address=f0,args=(ctx0,m.event,0,0),gap=0)==0
assert called('config_playmode')==[(2,1)] and called('stock_playback_shuffle') and len(m.plays)==1 and m.plays[0][0]=='playing_page' and m.plays[0][2] in (0,1) and m.plays[0][3:]==(0xf001,2)
assert called('getAllMusic')==[(3,1)] and m.get(payload_syms['library_music'])==0
assert m.names(m.get(syms['tools_pdeq_directory']))==['staged'] and not m.toasts and m.top==page; passed()
# The note's place and font. Minimal: under the rows, stock's face. Classic: centred at the page's foot in its
# own face at 16 px, the muted grey, its box holding the font and its text, the box's corners clear of the glass.
for t in ('0',):
    CONFIG['THEME']=t; nm=ShuffleMachine(); del CONFIG['THEME']; note=shuffle_note(nm)
    assert [nm.get(note+O[k]) for k in ('W_X','W_Y','W_W','W_H')]==[20,200,335,24] and 'style:normal:font_name' not in nm.nodes[note],t
nm=classic_light_new(ShuffleMachine); classic_light_on(nm); note=shuffle_note(nm)
x,y,w,h=[nm.get(note+O[k]) for k in ('W_X','W_Y','W_W','W_H')]; assert (x,y,w,h)==(46,262,283,24) and x+w/2==375/2 and y+h<=294
assert nm.nodes[note]['style:normal:font_name']=='classic-light' and h>=16 and nm.nodes[note]['style']=='s_scrlabel_white20c'
assert x>=max(corner_inset(26+y),corner_inset(26+y+h))
nf=TTFont(B/'classic-light.ttf'); nc=nf.getBestCmap(); nh=nf['hhea']
assert sum(nf['hmtx'][nc[ord(c)]][0] for c in nm.nodes[note]['text'])*16/(nh.ascent-nh.descent)+4<=w; passed()
m.found=[]; m.plays=[]; m.calls=[]
assert m.call(address=f0,args=(ctx0,m.event,0,0),gap=0)==0
assert not called('config_playmode') and not m.plays and m.toasts[-1][0]=='dialog/msginfo_dialog' and m.toasts[-1][3]=='Update Library first' and m.top==page; passed()
# The other two rows queue and group the whole library, then play from the first shuffled group;
# the same handler runs with the row's index, and the page stays for another pick.
m.found=[m.song('T1'),m.song('T2')]; m.toasts=[]
for i in (1,2):
    m.plays=[]; m.calls=[]
    f2,ctx2=m.handler(rows[i],O['EVT_CLICK']); assert f2==f0 and ctx2==i
    assert m.call(address=f2,args=(ctx2,m.event,0,0),gap=0)==0 and m.top==page
    assert called('getAllMusic')==[(3,1)] and m.get(payload_syms['library_music'])==0
    assert m.plays and m.plays[-1][0]=='playing_page' and signed(m.plays[-1][3])==0xf001 and not m.toasts; passed()
# Return leaves the menu; a later press opens a fresh one. (key()'s advance clears calls, so the
# navigator_back check drives the page's own handler.)
m.plays=[]
assert m.key()==11
fk,ck=m.handler(page,O['EVT_KEY_UP'])
ev=m.alloc(0x40); m.word(ev,O['EVT_KEY_UP']); m.word(ev+O['EVENT_KEY'],O['KEY_RETURN'])
assert m.call(address=fk,args=(ck,ev,0,0),gap=0)==11 and [c[0] for c in m.calls].count('navigator_back')==1
m.close(); assert m.call(address=f,args=(ctx,m.event,0,0),gap=0)==0 and m.top!=page and m.nodes[m.top]['name']=='shuffle_page'; passed()
# Classic (no Library icons): Search first, iconless, its press the pull-down's stock search.
cm=classic_light_on(classic_light_new(ShuffleMachine))  # its own names: the cases below go on with m's Library
cview=cm.node('scroll_view','scroll_view_localmusic',[cm.node('list_item') for _ in range(11)]); cm.top=cm.node('window','localmusic_page',[cview])
assert cm.call(address=HOOKS['localmusic_page_init'][0],args=(cm.top,5,0,0),gap=0)==0
ckids=cm.nodes[cview]['children']; cbutton=cm.nodes[ckids[0]]['children'][0]; clabel=cm.nodes[cbutton]['children'][0]
assert len(ckids)==19 and cm.nodes[clabel]['text']=='Search' and cm.nodes[cm.nodes[cm.nodes[ckids[1]]['children'][0]]['children'][1]]['text']=='Shuffle'
assert cm.handler(cbutton,O['EVT_CLICK'])==(syms['stock_search'],0); passed()
def home_settings(full,modern=0):
        # Home's Rockbox row shows only while the card has Rockbox: hidden, it moves after Settings, so the
        # list's layout leaves no gap; it comes back after Folder once the card has it.
        CONFIG['THEME']=str(2*modern); CONFIG['SHORTCUT']='0'; CONFIG['HOME']=str(full); m=ShuffleMachine(); del CONFIG['THEME']; del CONFIG['SHORTCUT']; del CONFIG['HOME']; m.rockbox_mode=0; view,imgs=home_list(m)
        assert m.call(address=home_hook[0],args=(m.top,0,0,0),gap=0)==0
        btn=named(m,m.top,'btn_rockbox'); order=lambda: [m.nodes[r]['name'][4:] for r in m.nodes[view]['children']]
        assert order()==['playing','localmusic','coverflow','folder','stream','settings','rockbox','pinned'] and not m.nodes[btn]['visible']
        assert m.nodes[btn]['sensitive']==0  # hidden rows keep their taps: Streaming's would launch Rockbox
        m.rockbox_mode=0o100755; m.call(address=payload_syms['coverflow_home_layout'],args=(0,0,0,0),gap=0)
        assert order()==['playing','localmusic','coverflow','folder','rockbox','stream','settings','pinned'] and m.nodes[btn]['visible'] and m.nodes[btn]['sensitive']==1; passed()
        # Its click and Settings' are bound at Home init. Settings slides the Settings list, stock's
        # Playback and System setting rows (stock binds them), into the list's place from the right,
        # the art staying; the wheel walks it, and Return slides the list back from the left with
        # its row kept.
        assert m.handler(named(m,m.top,'img_rockbox'),O['EVT_CLICK'])[0]==payload_syms['home_shortcut_open']
        m.mock('widget_animator_prop_create','widget_animator_prop_set_params','widget_animator_start')
        lst,sets,art=(named(m,m.top,n) for n in ('list_view_home','list_view_homeset','img_homeart'))
        sview=named(m,m.top,'scroll_view_homeset'); assert not m.nodes[sets]['visible']
        assert m.get(lst+O['W_Y'])==m.get(sets+O['W_Y'])==(0 if modern else O['HOME_TOP'])
        if modern:
            png=subprocess.check_output(['unsquashfs','-cat',str(B/'rootfs.squashfs'),
                                         'release/assets/default/raw/images/xx/list_into.png'])
            rgba=imagemagick('png:-','-depth','8','rgba:-',data=png)
            ink=[(i//4%50,i//4//50) for i in range(0,len(rgba),4) if rgba[i+3]]
        def arrow(v):  # Modern's chevron rides its bar, inside the glass
            if not modern: return
            m.clip=(0,0,375,320); m.paint(v)
            roww=O['HOME_MODERN_ROW'] if full else O['HOME_SPLIT_W']
            x,y,_=m.icons[0]
            shift=O['HOME_FULL_CHEVRON_SHIFT'] if full else O['HOME_CHEVRON_SHIFT']
            assert x==roww-O['CHEVRON_W']+25+shift and y==m.sel()[1]+SET0.home_row//2
            # Check the shipped glyph's ink, including its tapered ends, against the glass.
            for ix,iy in ink:
                inset=corner_inset(30+y-25+iy)
                assert inset<=x-25+ix<375-inset
        arrow(view)
        assert m.nodes[sets].get('sensitive')==0  # hidden rows take no taps on the top level
        for img in (named(m,m.top,'img_playset'),named(m,m.top,'img_sysset')): click_target(m,img)
        m.paint(view)
        for _ in range(6): m.call()
        assert m.selected(view)==6
        arrow(view)
        m.calls=[]; f,ctx=m.handler(named(m,m.top,'img_settings'),O['EVT_CLICK'])
        assert m.call(address=f,args=(ctx,m.event,0,0),gap=0)==0
        assert m.nodes[sets]['visible'] and not m.nodes[lst]['visible'] and m.nodes[art]['visible']==(not full) and m.nodes[sets]['animated']=='x'
        assert m.nodes[sets]['sensitive']==1 and m.nodes[lst]['sensitive']==0
        assert [c[1:3] for c in m.calls if c[0]=='widget_move_resize'][:1]==[(sets,375 if full else O['HOME_SPLIT_W'])]; passed()
        assert next(c[2] for c in m.calls if c[0]=='widget_animator_prop_create')==O['PAGE_SLIDE_MS']==200
        m.advance(199); assert signed(m.get(sets+O['W_X']))>0
        m.advance(1); assert m.get(sets+O['W_X'])==0 and not m.props
        m.paint(sview); arrow(sview); assert m.selected(sview)==0 and m.call()==11 and m.selected(sview)==1; arrow(sview); passed()
        m.calls=[]; assert m.call(O['KEY_RETURN'])==11
        assert m.nodes[lst]['visible'] and not m.nodes[sets]['visible'] and m.nodes[lst]['animated']=='x'
        assert m.nodes[lst]['sensitive']==1 and m.nodes[sets]['sensitive']==0
        assert [c[1:3] for c in m.calls if c[0]=='widget_move_resize'][:1]==[(lst,-(375 if full else O['HOME_SPLIT_W'])&0xffffffff)]
        assert next(c[2] for c in m.calls if c[0]=='widget_animator_prop_create')==200
        m.advance(200); assert m.get(lst+O['W_X'])==0 and not m.props
        m.paint(view); assert m.selected(view)==6; passed()
        # Return on Home's main list selects Now Playing; Return there opens it without starting a track.
        m.calls=[]; assert m.call(O['KEY_RETURN'])==11 and m.selected(view)==0 and not destinations(m)
        m.calls=[]; assert m.call(O['KEY_RETURN'])==11 and m.selected(view)==0
        dest=destinations(m); assert len(dest)==1 and m.text(dest[0][1])=='playing_page'
        assert [m.get(dest[0][2]+4*i) for i in range(4)]==[0,0,255,2]
        assert not any(c[0]=='player_start' for c in m.calls); passed()
# Classic, Home's Split: the Library row slides the Library's rows in, as Settings' list: the page's own constructor fills the
# list (the view is found by name), what it sets on a window goes again, the rows take Home's shape, the art stays, and Return
# slides back. The bar's title follows the open list: "Library", "Settings", "Q2 Pod". Home's Full and Carousel keep stock's page.
kept=m  # the next case's machine, after these
CONFIG['TIMETITLE']='1'; m=classic_light_home(); del CONFIG['TIMETITLE']
lib=named(m,m.top,'list_view_homelib'); lview=named(m,m.top,'scroll_view_localmusic'); lst=named(m,m.top,'list_view_home'); art=named(m,m.top,'img_homeart')
sets=named(m,m.top,'list_view_homeset'); assert not m.nodes[lib]['visible'] and m.nodes[lib]['sensitive']==0
ltitle=m.node('hscroll_label','label_title'); lbar=classic_light_bar(m,ltitle)
assert ltitled(m,lbar,ltitle)=='Q2 Pod'
lrows=[]
for i in range(11):
    llabel=m.node('hscroll_label',text='Row'); limg=m.node('image'); lbutton=m.node('button',str(i),[limg,llabel]); m.word(lbutton+O['W_X'],20); m.word(lbutton+O['W_W'],335); m.word(lbutton+O['W_H'],28)
    m.word(llabel+O['W_X'],10); lrows.append(m.node('list_item','list_item',[lbutton]))
m.nodes[lview]['children']=lrows
f,ctx=m.handler(named(m,m.top,'img_library'),O['EVT_CLICK']); assert f==payload_syms['home_library'] and ctx==m.top; m.calls=[]
assert m.call(address=f,args=(ctx,m.event,0,0),gap=0)==0
assert next(c for c in m.calls if c[0]=='stock_localmusic')[1]==lib and next(c for c in m.calls if c[0]=='local_bg')[1]==lib
assert next(c for c in m.calls if c[0]=='widget_off_by_ctx')[1:3]==(lib,lib) and next(c for c in m.calls if c[0]=='widget_layout')[1]==lib
assert m.nodes[lib]['visible'] and m.nodes[lib]['sensitive']==1 and not m.nodes[lst]['visible'] and m.nodes[lst]['sensitive']==0 and m.nodes[art]['visible'] and m.nodes[lib]['animated']=='x'
for r in m.nodes[lview]['children']:
    lb=m.nodes[r]['children'][0]; assert m.get(lb+O['W_X'])==0 and m.get(lb+O['W_W'])==O['HOME_SPLIT_W'],lb
    ll=[c for c in m.nodes[lb]['children'] if m.nodes[c]['type']=='hscroll_label'][0]; assert m.get(ll+O['W_X'])==20 and m.get(ll+O['W_W'])==147  # text to x 165, hscroll_label's 2 px past it
assert ltitled(m,lbar,ltitle)=='Library'; passed()
m.calls=[]; assert m.call(O['KEY_RETURN'])==11 and m.nodes[lst]['visible'] and not m.nodes[lib]['visible'] and ltitled(m,lbar,ltitle)=='Q2 Pod'; passed()
f,ctx=m.handler(named(m,m.top,'img_settings'),O['EVT_CLICK']); m.call(address=f,args=(ctx,m.event,0,0),gap=0); assert ltitled(m,lbar,ltitle)=='Settings'; passed()
m.call(O['KEY_RETURN']); assert ltitled(m,lbar,ltitle)=='Q2 Pod'
# Open it again: the list comes back with the same rows (the real constructor rebuilds them, the mock keeps them; stock's constructor runs, its count no longer stock's; Classic's Search first), in Home's shape.
lbefore=list(m.nodes[lview]['children']); m.calls=[]; f,ctx=m.handler(named(m,m.top,'img_library'),O['EVT_CLICK']); assert m.call(address=f,args=(ctx,m.event,0,0),gap=0)==0
assert m.nodes[lview]['children']==lbefore and len(lbefore)==19 and any(c[0]=='stock_localmusic' for c in m.calls) and not any(c[0]=='widget_restack' for c in m.calls)
assert m.nodes[lib]['visible'] and ltitled(m,lbar,ltitle)=='Library'
for r in lbefore:
    lb=m.nodes[r]['children'][0]; assert m.get(lb+O['W_X'])==0 and m.get(lb+O['W_W'])==O['HOME_SPLIT_W'],lb
m.call(O['KEY_RETURN']); assert m.nodes[lst]['visible'] and ltitled(m,lbar,ltitle)=='Q2 Pod'; passed()
for mode in ('1','2'):
    m=classic_light_home(mode); f,ctx=m.handler(named(m,m.top,'img_library'),O['EVT_CLICK']); m.calls=[]; m.call(address=f,args=(ctx,m.event,0,0),gap=0)
    assert any(c[0]=='on_home_music_onclick' for c in m.calls) and not any(c[0]=='stock_localmusic' for c in m.calls),mode
passed()
# Library on Home off (HOMELIB 0): Split's Library row opens the Library page, as Full's does.
CONFIG['HOMELIB']='0'; m=classic_light_home(); del CONFIG['HOMELIB']
f,ctx=m.handler(named(m,m.top,'img_library'),O['EVT_CLICK']); m.calls=[]; m.call(address=f,args=(ctx,m.event,0,0),gap=0)
assert any(c[0]=='on_home_music_onclick' for c in m.calls) and not any(c[0]=='stock_localmusic' for c in m.calls); passed()

m=kept
def pane_cases():
    # Row Preview off (ROWPREVIEW 0): every row shows Now Playing's pane, and nothing is counted or read from the card.
    m=pane_home(ROWPREVIEW='0'); view=named(m,m.top,'scroll_view_home'); pane_nocover(m); m.advance(1500); m.paint(view)
    assert not m.closed_db and pane_shows(m)==(['classic_light_note'],['3 Songs'])
    for row in range(1,7):
        m.call(); assert pane_shows(m)==(['classic_light_note'],['3 Songs']),row
    passed()
    m=pane_home(); view=named(m,m.top,'scroll_view_home'); m.call(address=payload_syms['coverflow_home_art'],args=(m.top,0,0,0),gap=0)
    m.advance(1500); m.paint(view); assert pane_shows(m)==([],[])  # a cover: Now Playing's and the Library's rows show it, and no caption
    m.call(); assert pane_shows(m)==([],[]); m.call(); assert pane_shows(m)==(['classic_light_icon_stack'],['6 Albums']); passed()
    m=pane_home(SHORTCUT='6'); view=named(m,m.top,'scroll_view_home'); pane_nocover(m)
    m.advance(1500); assert m.closed_db
    m.paint(view); want=[(['classic_light_note'],['3 Songs']),(['classic_light_note'],['7 Songs']),(['classic_light_icon_stack'],['6 Albums']),(['classic_light_icon_folder'],[]),
                         (['classic_light_icon_game'],[]),(['classic_light_icon_wave'],['3 Services']),(['classic_light_icon_gear'],['4.0 GB Free'])]
    assert pane_shows(m)==want[0],pane_shows(m)
    for row in range(1,7):
        m.calls=[]; assert m.call()==11
        assert not [c[0] for c in m.calls if c[0] in ('sqlite3_open','sqlite3_exec','statfs','opendir@GLIBC_2.0','fopen@GLIBC_2.2','toolsReadConfig')],row  # the wheel's path reads nothing
        assert ('widget_invalidate_force',P_ART:=m.get(named(m,m.top,'img_homeart')+O['W_PARENT'])) in [c[:2] for c in m.calls],row  # the pane joins the row's frame
        assert pane_shows(m)==want[row],(row,pane_shows(m))
    cost=[0]; hook=m.u.hook_add(UC_HOOK_CODE,lambda *a: cost.__setitem__(0,cost[0]+1),begin=BASE,end=SCRATCH-1)
    pane_shows(m); m.u.hook_del(hook); assert cost[0]<100000,cost
    cost_line('classic pane settings',cost[0])
    print(f'Classic pane on Settings: {cost[0]} instructions'); passed()
    # Library on Home off (HOMELIB 0), and a set without home_lib, whose Streaming row keeps stock's img_stream: Streaming's pane either way.
    for homelib,stock_name in (('0',0),('1',1)):
        m=pane_home(SHORTCUT='6',HOMELIB=homelib); view=named(m,m.top,'scroll_view_home'); pane_nocover(m)
        if stock_name: m.nodes[named(m,m.top,'img_services')]['name']='img_stream'
        m.advance(1500); m.paint(view)
        for _ in range(5): m.call()
        assert pane_shows(m)==want[5],(homelib,pane_shows(m))
    passed()
    m=pane_home(); m.db.execute("delete from songtable where id>1"); m.advance(1500); view=named(m,m.top,'scroll_view_home'); pane_nocover(m); m.paint(view)
    for _ in range(2): m.call()
    assert pane_shows(m)[1]==['1 Album']; m.call(O['KEY_RETURN']); m.call(); assert pane_shows(m)[1]==['1 Song']; passed()
    # Rockbox as the Shortcut's row: the game icon alone, a game count wouldn't match what it opens. A scan running: its counts are
    # unknown, and a row shows its icon alone.
    m=pane_home(SHORTCUT='0'); m.advance(1500); view=named(m,m.top,'scroll_view_home'); pane_nocover(m); m.paint(view)
    for _ in range(4): m.call()
    assert pane_shows(m)==(['classic_light_icon_game'],[]); passed()
    # Podcasts or Audiobooks as the Shortcut: Folder's icon alone, as the Library's song count leaves them out.
    m=pane_home(SHORTCUT='8'); m.advance(1500); view=named(m,m.top,'scroll_view_home'); pane_nocover(m); m.paint(view)
    for _ in range(4): m.call()
    assert pane_shows(m)==(['classic_light_icon_folder'],[]); passed()
    # Library's list: Shuffle's note and the song count, under Search; its other rows the Library's; Settings' list the gear.
    m=pane_home(); m.advance(1500); art=named(m,m.top,'img_homeart'); lib=named(m,m.top,'list_view_homelib'); lview=named(m,m.top,'scroll_view_localmusic'); pane_nocover(m)
    m.nodes[lview]['children']=[m.entry(lview,i*28) for i in range(11)]
    for i,want in ((1,'classic_light_icon_note'),(0,'classic_light_note'),(3,'classic_light_note')):
        m.call(address=payload_syms['coverflow_home_row'],args=(lview,m.nodes[lview]['children'][i],i,0),gap=0); assert pane_shows(m)==([want],['7 Songs']),i
    sets=named(m,m.top,'scroll_view_homeset'); m.call(address=payload_syms['coverflow_home_row'],args=(sets,m.nodes[sets]['children'][0],0,0),gap=0); assert pane_shows(m)==(['classic_light_icon_gear'],['4.0 GB Free']); passed()
pane_cases()

def home_back(full):
    CONFIG['HOME']=str(full); m=NavigationMachine(); del CONFIG['HOME']
    view,imgs=home_list(m); home=m.top; m.order=[home]; m.sync_order(); m.paint(view)
    assert m.call(O['KEY_RETURN'])==11 and m.nodes[m.top]['name']=='playing_page'
    assert not any(c[0]=='player_start' for c in m.calls)
    m.call(O['KEY_RETURN'],address=0x54157c,args=(m.top,m.event,0,0),gap=0)
    assert m.top==home; passed()
    # Screen, lock and held-release gates still precede the shortcut; animation also blocks it.
    for flag,value in GATES+[(None,1)]:
        m=Machine(); view,imgs=home_list(m); m.paint(view)
        if flag: m.byte(syms[flag],value)
        else: m.animating=value
        m.call(O['KEY_RETURN'])
        assert not destinations(m), flag
    m=long_machine(); view,imgs=home_list(m); m.paint(view)
    long_return(m); m.call(O['KEY_RETURN'],gap=0)
    assert not destinations(m); passed()
def home_carousel():
    # Home: Carousel at init: stock's carousel and arrows in the lists' place, the lists and the art
    # hidden and taking no taps. The carousel's own Coverflow and Shortcut cards open what their rows
    # do, the Shortcut's labelled as the setting; Return leaves the carousel to stock.
    CONFIG.update(HOME='2',SHORTCUT='5'); m=ShuffleMachine(); del CONFIG['HOME'],CONFIG['SHORTCUT']; view,imgs=home_list(m)
    assert m.call(address=home_hook[0],args=(m.top,0,0,0),gap=0)==0
    for name,on in (('slide_menu',1),('img_left',1),('img_right',1),('list_view_home',0),('list_view_homeset',0)):
        n=m.nodes[named(m,m.top,name)]; assert n['visible']==n['sensitive']==on,name
    assert not m.nodes[named(m,m.top,'img_homeart')]['visible']
    slide=named(m,m.top,'slide_menu')
    for row in ('coverflow','rockbox'):
        assert m.handler(named(m,slide,'img_'+HOME_OURS.get(row,row)),O['EVT_CLICK'])[0]==m.handler(named(m,m.top,'img_'+HOME_OURS.get(row,row)),O['EVT_CLICK'])[0]
    assert m.nodes[named(m,slide,'label_rockbox')]['text']==m.nodes[named(m,m.top,'label_rockbox')]['text']=='Shuffle'
    m.calls=[]; m.call(O['KEY_RETURN']); m.call(O['KEY_RETURN']); assert not destinations(m); passed()
    # A card centred (its SEL written), then a page sliding over Home: Home's snapshot shows the card
    # alone, no list selection (dot, bar or chevron) on the carousel.
    m=Machine(); w=m.page('home_page','slide_menu'); m.word(w+O['SLIDE_INDEX'],1)
    assert m.confirm()==11 and m.selected(w)==1
    m.word(w+O['W_PARENT'],m.top); m.word(m.top+O['W_PARENT'],m.wm)
    m.page_list(3,name='display_page'); m.nodes[m.top]['anim_hint']=HINT
    m.paint(w,gap=0); assert not m.drawn() and not m.icons; passed()
home_carousel()
for full in (0,1):
    home_settings(full); home_settings(full,1); home_back(full)
# The theme's swap: Home's Settings list pushes in over its ms and easing; a list still sliding starts
# again from its rest, and at ms 0 the list is simply there.
def home_swap_motion():
    CONFIG.update(SHORTCUT='0',HOME='0'); m=ShuffleMachine(); del CONFIG['SHORTCUT'],CONFIG['HOME']; m.rockbox_mode=0; view,imgs=home_list(m)
    assert m.call(address=home_hook[0],args=(m.top,0,0,0),gap=0)==0
    m.mock('widget_animator_prop_create','widget_animator_prop_set_params','widget_animator_start'); sets=named(m,m.top,'list_view_homeset')
    set_motion(m,'swap',300,2); f,ctx=m.handler(named(m,m.top,'img_settings'),O['EVT_CLICK'])
    def push(): m.calls=[]; m.call(address=f,args=(ctx,m.event,0,0),gap=0); return [c for c in m.calls if c[0]=='widget_animator_prop_create']
    assert push()[0][2]==300 and m.nodes[sets]['animated_easing']==2
    m.advance(299); assert signed(m.get(sets+O['W_X']))>0; m.advance(1); assert m.get(sets+O['W_X'])==0
    m.call(O['KEY_RETURN']); push(); m.advance(100); x=signed(m.get(sets+O['W_X'])); assert 0<x<O['HOME_SPLIT_W']
    m.call(O['KEY_RETURN']); assert push(); assert signed(m.get(sets+O['W_X']))==O['HOME_SPLIT_W']
    m.advance(300); assert m.get(sets+O['W_X'])==0
    m.call(O['KEY_RETURN']); m.advance(300); set_motion(m,'swap',0,0); assert not push() and m.nodes[sets]['visible'] and m.get(sets+O['W_X'])==0; passed()
home_swap_motion()
# Most Played opens a black mostplayed_page list (nothing played: "No plays yet", no rows); a second
# press while it is open does nothing. Its rows are the top PLAYS_TOP, most played first and, among
# equal counts, the most recently counted (earlier slot) first; a row plays that ranked list as a
# library queue (0xf001) from itself, leaving the play mode alone.
f,ctx=m.handler(m.nodes[top]['children'][0],O['EVT_CLICK'])
m.found=[m.song(n) for n in ('T1','T2','T3')]; m.calls=[]; toasts=len(m.toasts)
assert m.call(address=f,args=(ctx,m.event,0,0),gap=0)==0 and not m.plays and len(m.toasts)==toasts
m.page=m.top; assert m.nodes[m.page]['name']=='mostplayed_page' and m.nodes[m.page]['style:normal:bg_color']==-0x1000000
assert m.texts()==['No plays yet'] and not m.nodes[m.find('scroll_view')]['children']
assert m.call(address=f,args=(ctx,m.event,0,0),gap=0)==0 and m.top==m.page; m.close(); passed()
# page_list under Classic: the bar holds the caption, so the page has no title row: the list from y 0 down to
# client_h() (294, a page without "h" too). Plain rows 28 px; a detail row Songs' two lines at
# 52 px; a row with an empty detail centres its title over the separators. The mock measures 10 px a character.
def classic_light_client(pm,fail=lambda page:False):
    classic_light(pm); pm.u.mem_protect(*DEMO_TEXT,5); pm.record_syscalls(fail)
    pm.handlers[int(manifest['patch_symbols']['stock_ui_load_trampoline'],16)]='stock_ui_load'
    pm.call(address=load,args=(pm.string('system_bar'),0,0,0),gap=0)
    return pm.call(address=payload_syms['client_h'],args=(0,0,0,0),gap=0)
pm=classic_light_new(CoverflowMachine); assert classic_light_client(pm)==294; pbar=page_bar(pm)
# An empty page: its message the first line, in the row's box and face; the bar keeps the page's name. A theme with a title row keeps the message there.
pm.top=pm.node('window','tidal_downloads'); plist(pm,'No downloads yet',0,48)
pm.call(address=payload_syms['page_empty'],args=(pm.top,pm.string('Tidal Downloads'),0,0),gap=0)
pe_msg=[c for c in pm.nodes[pm.top]['children'] if pm.nodes[c]['type']=='hscroll_label' and pm.nodes[c]['visible']]
assert [pm.nodes[c]['text'] for c in pe_msg]==['No downloads yet'] and box(pm,pe_msg[0])[3]>=pm.nodes[pe_msg[0]]['style:normal:font_size'] and pm.nodes[pe_msg[0]].get('name','')==''
assert pm.nodes[pbar]['text']=='Tidal Downloads',pm.nodes[pbar]['text']; passed()
pmin=CoverflowMachine(); pmin.config.update(THEME='0'); pmin.top=pmin.node('window','tidal_downloads'); plist(pmin,'No downloads yet',0,48); pmin_kids=list(pmin.nodes[pmin.top]['children'])
pmin.call(address=payload_syms['page_empty'],args=(pmin.top,pmin.string('Tidal Downloads'),0,0),gap=0)
assert pmin.nodes[pmin.top]['children']==pmin_kids and [pmin.nodes[c]['text'] for c in page_kids(pmin,'hscroll_label') if pmin.nodes[c]['visible']]==['No downloads yet']; passed()
pm.top=pm.node('window','shuffle_page'); pm.calls=[]
view=plist(pm,'Shuffle',20,48)
lv,=page_kids(pm,'list_view'); title,=page_kids(pm,'hscroll_label')
assert [c[:4] for c in pm.calls if c[0]=='list_view_create']==[('list_view_create',pm.top,0,0)]
assert signed(pm.get(lv+O['W_H']))==294 and pm.nodes[lv]['item_height']==32 and pm.nodes[view]['virtual_h']==20*32
assert pm.nodes[title]['text']=='Shuffle' and pm.nodes[title]['visible']==0 and box(pm,title)[3]==0 and pm.nodes[pbar]['text']=='Shuffle'
row=prow(pm,view,3,'Shuffle Songs'); assert box(pm,row)==[0,96,375,32]
cap=pm.nodes[row]['children'][0]; assert box(pm,cap)==[20,0,335,32]
assert pm.nodes[cap]['style:normal:font_name']=='classic-light' and pm.nodes[cap]['style:normal:font_size']==27
# A detail row: the boxes hold their fonts, 28 px and 17 px, the glyphs centred on Songs' rows (y 1, 24 high; y 29, 16 high).
pm.top=pm.node('window','mostplayed_page'); dview=plist(pm,'Played',4,64); d=prow(pm,dview,1,'Song','12 plays')
cap,det=pm.nodes[d]['children'][:2]
assert box(pm,d)==[0,52,375,52] and box(pm,cap)==[20,-1,335,28] and box(pm,det)==[20,28,335,18] and pm.nodes[dview]['virtual_h']==4*52
assert pm.nodes[cap]['style:normal:font_size']==28 and pm.nodes[det]['style:normal:font_size']==17 and pm.nodes[det]['text']=='12 plays'
assert pm.nodes[det]['style:normal:text_color']==-0x555556
# An empty detail, plain and with a chevron: the title centred on the row above its 3 px of separator.
assert box(pm,pm.nodes[prow(pm,dview,2,'Cancel','')]['children'][0])==[20,0,335,49]
assert box(pm,pm.nodes[prow(pm,dview,3,'Download','',into=True)]['children'][0])==[20,0,296,49]
passed()
# Minimal keeps every box: a 48 px title in the column over 48 px rows and 64 px detail rows, the 290 fallback, no name
# and no font written, the chevron's image on show, and nothing asked of the bar.
for pt_ in ('0',):
    pe=built_with(CoverflowMachine,dict(THEME=pt_))
    pe.top=pe.node('window','era_page'); ev=plist(pe,'Era',3,64)
    et,=page_kids(pe,'hscroll_label'); el,=page_kids(pe,'list_view')
    assert box(pe,et)==[36,0,303,48] and pe.nodes[et]['name']=='' and pe.nodes[et]['visible'] and next(c[3] for c in pe.calls if c[0]=='list_view_create')==48
    assert pe.nodes[el]['item_height']==64 and box(pe,el)[3]==3*64 and pe.nodes[ev]['virtual_h']==3*64
    pe.top=pe.node('window','games_page'); plist(pe,'Games',20,48); gl,=page_kids(pe,'list_view'); assert box(pe,gl)[3]==290-48
    d=prow(pe,ev,1,'Song','12 plays'); cap,det=pe.nodes[d]['children'][:2]
    assert box(pe,d)==[0,64,375,64] and box(pe,cap)==[36,4,303,32] and box(pe,det)==[36,36,303,24] and pe.nodes[d]['name']==''
    assert 'style:normal:font_name' not in pe.nodes[cap] and pe.nodes[det]['style:normal:font_size']==16
    r=prow(pe,ev,0,'Row'); assert box(pe,r)==[0,0,375,48] and box(pe,pe.nodes[r]['children'][0])==[36,0,303,48]
    e=prow(pe,ev,2,'Blank',''); assert box(pe,pe.nodes[e]['children'][0])==[36,4,303,32]
    i=prow(pe,ev,2,'Blank','',into=True); assert box(pe,pe.nodes[i]['children'][0])==[36,0,280,64] and pe.nodes[pe.nodes[i]['children'][-1]]['visible']
    assert not [c for c in pe.calls if c[0]=='widget_get_canvas']
passed()
# A caption that says what the page is, where the bar can't: its own first line, a row high, the list under it, left-aligned in
# the row's face. No rows (n 0), too wide for the bar's 94 px (10 characters here), or a title its caller keeps and writes again.
pl=classic_light_new(CoverflowMachine); classic_light_client(pl); plbar=page_bar(pl)
for caption,n,keep,shown in (('Remove Downloads?',3,False,True),('Exactly90!',3,False,True),('Exactly90',3,False,False),('No plays',0,False,True),('Cover',4,True,True)):
    pl.top=pl.node('window','prompt_page'); plist(pl,caption,n,64,keep)
    pt,=page_kids(pl,'hscroll_label'); ll,=page_kids(pl,'list_view')
    assert pl.nodes[pt]['text']==caption and pl.nodes[pt]['visible']==shown,caption
    top=next(c[3] for c in pl.calls if c[0]=='list_view_create')
    if shown:
        assert box(pl,pt)==[20,0,335,32] and top==32 and pl.nodes[pt]['style:normal:font_size']==27,caption
        assert box(pl,ll)[3]==min(n*52,294-32)
    else: assert top==0
# page_retitle writes the caption and the bar's. A failed boot has no bar: the client is SET0's 290, and every caption shows.
pl.top=pl.node('window','measure_page'); plist(pl,'Measuring',1,48,True); mt,=page_kids(pl,'hscroll_label')
pl.call(address=payload_syms['page_retitle'],args=(pl.top,mt,pl.string('Measured 1/2'),0),gap=0)
assert pl.nodes[mt]['text']=='Measured 1/2' and pl.nodes[plbar]['text']=='Measured 1/2'
pf=classic_light_new(CoverflowMachine); assert classic_light_client(pf,fail=lambda page:True)==290
pf.top=pf.node('window','games_page'); plist(pf,'Games',20,48)  # 20 rows: past the clamp to n * item_h
pl2,=page_kids(pf,'list_view'); assert next(c[3] for c in pf.calls if c[0]=='list_view_create')+box(pf,pl2)[3]==290; passed()
# The bar names the page from a hidden caption. A page of two lists: the first's, then, the second on show over it and the
# source dropped (title_gone), the second's; a list on show wins over a hidden one that comes first.
pn=classic_light_new(CoverflowMachine); classic_light_client(pn); nbar=page_bar(pn); pn.top=pn.node('window','lists_page')
pa=pn.node('view','albums'); pg_=pn.node('view','grid',visible=0); pn.nodes[pn.top]['children']=[pa,pg_]
psync=lambda: pn.call(address=payload_syms['bar_title_sync'],args=(pn.top,0,0,0),gap=0)
pn.call(address=payload_syms['page_title'],args=(pa,pn.string('Albums'),1,0),gap=0); psync(); assert pn.nodes[nbar]['text']=='Albums'
pn.call(address=payload_syms['page_title'],args=(pg_,pn.string('Summer'),1,0),gap=0); pn.nodes[pa]['visible']=0; pn.nodes[pg_]['visible']=1
pn.call(address=payload_syms['title_gone'],args=(0,0,0,0),gap=0); psync(); assert pn.nodes[nbar]['text']=='Summer'; passed()
# A page under Now Playing that writes its caption ("Preparing artwork" four times a second) leaves the bar alone; on top again, the bar reads it.
pu=classic_light_new(CoverflowMachine); classic_light_client(pu); ubar=page_bar(pu); uunder=pu.top=pu.node('window','measure_page'); plist(pu,'Measuring',1,48,True); ucap,=page_kids(pu,'hscroll_label')
usync=lambda w: pu.call(address=payload_syms['bar_title_sync'],args=(w,0,0,0),gap=0)
usync(uunder); assert pu.nodes[ubar]['text']=='Measuring'; unp=pu.top=pu.node('window','playing_page'); usync(unp); assert pu.nodes[ubar]['text']=='Now Playing'; pu.calls=[]
pu.call(address=payload_syms['page_retitle'],args=(uunder,ucap,pu.string('Preparing artwork'),0),gap=0); pu.call(address=payload_syms['page_list'],args=(uunder,uunder,0,pu.string('Preparing')),stack=(1,48),gap=0)
assert pu.nodes[ubar]['text']=='Now Playing' and not [c for c in pu.calls if c[0]=='widget_set_text_utf8' and c[1]==ubar]
pu.top=uunder; usync(uunder); assert pu.nodes[ubar]['text']=='Preparing'; passed()
# A drill row (row_into): its list_into image hidden, so the selection's white chevron (paint_chevrons) shows on the selected row
# only. The separators reach a page list's two-line rows, none on the selected one, in each half; plain rows have none.
pc=classic_light_new(CoverflowMachine); classic_light_client(pc); page_bar(pc); pc.top=pc.page=pc.node('window','ratings_page')
cv=plist(pc,'Ratings',4,48); rows=[prow(pc,cv,i,f'Row {i}',into=True) for i in range(4)]
assert all(pc.nodes[pc.nodes[r]['children'][-1]]['visible']==0 for r in rows)
pc.word(cv+O['W_W'],375); pc.call(address=payload_syms['ringnav_select'],args=(cv,2,4,0),gap=0); pc.paint(cv)
assert [y for _,y,_ in pc.icons]==[2*32+16]; assert not sep_bands(pc); passed()
# A page list's separators in each half.
for light in ('1','0'):
    SETUP[:]=[lambda k:(k.config.update(LIGHT=light),classic_light(k))]; psep=CoverflowMachine(); SETUP.clear(); classic_light_client(psep); page_bar(psep); psep.top=psep.page=psep.node('window','era_page')
    sv=plist(psep,'Era',4,64); [prow(psep,sv,i,f'Row {i}','x') for i in range(4)]
    psep.word(sv+O['W_W'],375); psep.call(address=payload_syms['ringnav_select'],args=(sv,1,4,0),gap=0); psep.paint(sv)
    lines=[b for b in psep.bands if b[3]==1 and b[4] in [color_t(c) for c in SEP[light]]]
    assert [(b[1],b[4]) for b in lines]==[(52*i+49+j,color_t(SEP[light][j])) for i in (0,2,3) for j in range(3)],light
passed()
# A long scroll view under the paint hook's cap, under Classic: stock's 28 px rows have no name read, and of 500 rows of the
# two-line height only a screenful has, named or not, wherever the view is scrolled. A pull past the top shows the first rows.
assert not long_view(28)[1]; assert not sep_bands(long_view(52)[0]) and len(long_view(52)[1])<=6
lm,read=long_view(52,'_page_tall'); assert len(read)==5 and [b[1] for b in sep_bands(lm)]==[52*i+49+j for i in range(1,6) for j in range(3)]
lm,read=long_view(52,'_page_tall',top=-1); assert len(read)==4 and [b[1] for b in sep_bands(lm)]==[52*i+49+j for i in range(2,6) for j in range(3)]; passed()
# Streaming under Classic, Row Art on: its rows lay out as settings rows at 52 px, the service icon 40 px centred (y 6) on
# the art rows' columns: x 22, the text's box at x 80 (hscroll_label's 2 px margin puts its ink at x 82, as Albums'); Row Art off:
# 28 px, no icon, the label at the text column. The built-in set: 68 px as ever, the icon at SET_ICON_X and the label after it.
for rowart,row,icon in ((1,52,True),(0,28,False),(None,SET['ROW'],True)):
    def prep(sm,rowart=rowart): rowart is None or classic_light_on(sm,str(rowart)); sm.handlers[int(manifest['patch_symbols']['stock_stream_trampoline'],16)]='stock_stream'
    sm,sv=settings(HOOKS['stream_page_init'][0],default=row,boot=prep)
    assert lay(sm,sv)==0
    items=[i for i in sm.nodes[sv]['children'] if sm.nodes[i]['visible']]
    assert items and all(wbox(sm,i)[3]==row for i in items)
    for i in items:
        b=sm.nodes[i]['children'][0]; kids=sm.nodes[b]['children']
        lead=[c for c in kids if sm.nodes[c]['type']=='image' and sm.nodes[c]['visible'] and wbox(sm,c)[0]<SET['TEXT_X']+SET['ICON_X']]
        label=next(c for c in kids if sm.nodes[c]['type']=='hscroll_label')
        ix,tx=(22,80) if rowart else (SET['ICON_X'],SET['ICON_X']+SET['ICON']+SET['GAP'])
        assert wbox(sm,i)[0]==wbox(sm,b)[0]==0
        if icon: assert [wbox(sm,c) for c in lead]==[(ix,(row-SET['ICON'])//2,SET['ICON'],SET['ICON'])]
        else: assert not lead
        assert wbox(sm,label)[0]==(tx if icon else SET['TEXT_X'])
passed()
# A failed theme_boot under Classic leaves stock's set: its settings rows keep stock's icon column and text, not the theme's art columns; those are Streaming's with an icon.
def failed(sm): classic_light_boot(sm,fail=lambda page:True); sm.handlers[int(manifest['patch_symbols']['stock_stream_trampoline'],16)]='stock_stream'
sm,sv=settings(HOOKS['stream_page_init'][0],default=SET['ROW'],boot=failed); assert lay(sm,sv)==0
items=[i for i in sm.nodes[sv]['children'] if sm.nodes[i]['visible']]; assert items
for i in items:
    b=sm.nodes[i]['children'][0]; kids=sm.nodes[b]['children']; label=next(c for c in kids if sm.nodes[c]['type']=='hscroll_label')
    assert [wbox(sm,c) for c in kids if sm.nodes[c]['type']=='image' and sm.nodes[c]['visible'] and wbox(sm,c)[0]<SET['TEXT_X']+SET['ICON_X']]==[(SET['ICON_X'],(SET['ROW']-SET['ICON'])//2,SET['ICON'],SET['ICON'])]
    assert wbox(sm,label)[0]==SET['ICON_X']+SET['ICON']+SET['GAP']
passed()
# A page starting with a row that takes no click: the selection, and so the missing separator, is the selected row's, not the child at its index among the clickable ones.
lm=classic_light_on(Machine()); lw,les=lm.page_list(3,height=266,extent=4*52); les=list(les); lm.word(lw+O['W_W'],375)
head=lm.node('list_item','_page_tall'); lm.word(head+O['W_PARENT'],lw); lm.nodes[lw]['children'].insert(0,head)
for i,e in enumerate([head,*les]): lm.word(e+O['W_Y'],i*52); lm.word(e+O['W_H'],52); lm.nodes[e]['name']='_page_tall'
lm.call(address=payload_syms['ringnav_select'],args=(lw,1,3,0),gap=0); lm.paint(lw); assert lm.selected(lw)==1
assert [b[1] for b in sep_bands(lm)]==[lm.get(e+O['W_Y'])+49+j for e in [head,les[0],les[2]] for j in range(3)]; passed()
# Geometry sets: Edit Playlist's row follows the live pitch and body, as the page's asset rows do.
m=PlaylistEditMachine(); set_value(m,'pitch',28); set_value(m,'body',26); m.open_editor(28,26); passed()
gm=PlaylistEditMachine(); set_geom(gm,GEOM_CLASSIC_LIGHT); gm.open_editor(); passed()  # the set theme_boot wrote, SET0
# Classic and Minimal push Settings in over 200 ms with the same easing.
m=classic_light_home(); swap_values(m,200,8)
CONFIG.update(SHORTCUT='0',HOME='0'); m=ShuffleMachine(); del CONFIG['SHORTCUT'],CONFIG['HOME']; m.rockbox_mode=0; home_list(m)
assert m.call(address=home_hook[0],args=(m.top,0,0,0),gap=0)==0; m.mock('widget_animator_prop_create','widget_animator_prop_set_params','widget_animator_start')
swap_values(m,200,8); passed()
# Windows from the theme: what each kind's hint does to a window as it loads or opens.
OTHER_HINT='htranslate(duration=270,easing=linear)'; FADE_HINT='fade(duration=300,easing=quadratic_out)'; ASSET_HINT=f"htranslate(duration={O['PAGE_SLIDE_MS']})"
EXTRA=('playerqueue_page','playermore_page','playerjumpinfo_page')
PAYLOAD=('shuffle_page','mostplayed_page','ratings_page','rated_page','era_page','era_albums_page','upnext_page','playlistedit_page','streamconf_page','games_page','apps_page')
DIALOGS=('confirminfo_dialog','addplaylist_dialog','sortselect_dialog')
# Classic's pages open as Minimal's: a stock page with a slide keeps the asset's, over Home or anything else, and nothing is written.
for t in '01':
    for below in ('home_page','album_page',None):
        m=motion_machine(t)
        if below: motion_over(m,below)
        w=motion_load(m,'localmusic/albuminfo_page',anim_hint=ASSET_HINT); assert m.nodes[w]['anim_hint']==ASSET_HINT and hint_writes(m)==0,(t,below)
passed()
# A theme's page hint holds over any window, Home included.
for below in ('album_page','home_page'):
    m=motion_machine('1'); set_hint(m,'page',FADE_HINT); motion_over(m,below); assert m.nodes[motion_load(m,'localmusic/albuminfo_page',anim_hint=ASSET_HINT)]['anim_hint']==FADE_HINT,below
passed()
# Queue, More and Go to, a page with no slide, and the payload's own pages stay instant in every theme, over Home too.
for t in '01':
    m=motion_machine(t); assert all('anim_hint' not in m.nodes[motion_load(m,n)] for n in (*EXTRA,'wifi_page')),t
    for name in (*PAYLOAD,'addon_page','sourcenp_page','chapters_page'):
        m=motion_machine(t); assert 'anim_hint' not in m.nodes[motion_open(m,name)],(t,name)
        motion_over(m,'home_page'); assert 'anim_hint' not in m.nodes[motion_open(m,name)],(t,name)
passed()
# A theme with a Cover Flow hint: its page takes it, and no other page does.
m=motion_machine('1'); set_hint(m,'coverflow',FADE_HINT); assert m.nodes[motion_open(m,'coverflow_page')]['anim_hint']==FADE_HINT; passed()
# Every theme's is the split, over Home or any page, and the hint's first write gives stock's factory the split, once.
# Each case is a function: this script's globals (m, f, ctx...) are later cases' own.
SPLIT_HINT='split(duration=200,easing=sin_inout)'
def split_registers():
    for t,below in (('0','home_page'),('1','home_page'),('1','album_page'),('1',None)):
        m=motion_machine(t); m.mock('window_animator_factory',prefix='one:')
        if below: motion_over(m,below)
        assert m.nodes[motion_open(m,'coverflow_page')]['anim_hint']==SPLIT_HINT,below
        regs=[c for c in m.calls if c[0]=='window_animator_factory_register']; assert [(a,m.text(b)) for _,a,b,_ in regs]==[(1,'split')],below
        assert motion_open(m,'coverflow_page') and not any(c[0]=='window_animator_factory_register' for c in m.calls),below
    # Its create is window_animator_create's of a vtable laid out as stock's slides': at least WA_SIZE, the halves
    # drawn as the window underneath, the page between them as the window opening, stock's own easing.
    m.calls=[]; m.call(address=regs[0][3],args=(1,0,0,0),gap=0)
    (_,opening,vt,_),=[c for c in m.calls if c[0]=='window_animator_create']
    assert opening==1 and m.text(m.get(vt))==m.text(m.get(vt+4))=='split' and m.get(vt+8)==O['WA_SIZE']
    assert [m.get(vt+4*i) for i in range(3,9)]==[0,0,0,payload_syms['split_halves'],payload_syms['split_between'],0]
    # No factory yet (stock's made at its UI's start): nothing is registered, and the next hint asks again.
    m=motion_machine('1'); motion_open(m,'coverflow_page'); assert not any(c[0]=='window_animator_factory_register' for c in m.calls)
    m.mock('window_animator_factory',prefix='one:'); motion_open(m,'coverflow_page'); assert sum(c[0]=='window_animator_factory_register' for c in m.calls)==1
split_registers(); passed()
# A frame: the page underneath parts at HOME_SPLIT_W, each half by its own width (rounded as stock's slides), and the
# page opening shows between them, every column drawn once; the source in the lcd's pixels, each window's own rows.
def split_frame(p,ratio=1.0):
    m=Machine(); wa=m.alloc(O['WA_SIZE']); canvas=m.alloc(0x40); lcd=m.alloc(0x200); m.word(canvas+O['CANVAS_LCD'],lcd)
    for off,y,h in (('WA_PREV_WIN',0,320),('WA_CURR_WIN',30,290)):
        win=m.node('window')
        for k,v in zip(('W_X','W_Y','W_W','W_H'),(0,y,375,h)): m.word(win+O[k],v)
        m.word(wa+O[off],win)
    m.word(wa+O['WA_CANVAS'],canvas)
    for off,v in (('WA_RATIO',ratio),('WA_PERCENT',p)): m.u.mem_write(wa+O[off],struct.pack('<f',v))
    for name in ('split_halves','split_between'): assert m.call(address=payload_syms[name],args=(wa,0,0,0),gap=0)==0
    assert all(d[0]==lcd for d in m.lcd_draws)
    return [({wa+O['WA_PREV_IMG']:'under',wa+O['WA_CURR_IMG']:'opening'}[img],src,dst) for _,img,src,dst in m.lcd_draws]
def split_frames():
    s=O['HOME_SPLIT_W']
    assert split_frame(0)==[('under',(0,0,s,320),(0,0,s,320)),('under',(s,0,375-s,320),(s,0,375-s,320))]
    assert split_frame(0.5)==[('under',(94,0,93,320),(0,0,93,320)),('under',(s,0,94,320),(281,0,94,320)),('opening',(93,30,188,290),(93,30,188,290))]
    assert split_frame(1)==[('opening',(0,30,375,290),(0,30,375,290))]
    assert split_frame(0.5,2.0)[0]==('under',(188,0,186,640),(0,0,93,320))
    for p in [i/40 for i in range(41)]:
        columns=sorted((int(dst[0]),int(dst[0]+dst[2])) for _,_,dst in split_frame(p))
        assert columns[0][0]==0 and columns[-1][1]==375 and all(a[1]==b[0] for a,b in zip(columns,columns[1:])),(p,columns)
split_frames(); passed()
# An artist's covers, over their page opened unseen (cf_veil), cut in: no open hint until they are open, then the
# split again for Return's close. Stock reads anim_hint as the open hint, so the handler finds it empty.
def split_cut_in():
    m=at_theme('1',CoverflowMachine); m.handlers[syms['widget_set_prop_str']]='widget_set_prop_str'
    page=m.open(); assert m.nodes[page]['anim_hint']==SPLIT_HINT and 'open_anim_hint' not in m.nodes[page]
    m=at_theme('1',CoverflowMachine); m.handlers[syms['widget_set_prop_str']]='widget_set_prop_str'; m.config['ARTISTCF']='1'
    dq=m.deque(m.albums[:2]); m.top=m.node('window','artistinfo_page'); m.stack=[m.top]
    assert m.call(address=payload_syms['coverflow_artist'],args=(dq,0,0,0),gap=0)==1; page=m.top
    assert m.nodes[page]['anim_hint']==SPLIT_HINT and m.nodes[page]['open_anim_hint']==''
    opened,ctx=m.handler(page,O['EVT_WINDOW_OPEN']); m.nodes[page]['anim_hint']=''
    assert m.call(address=opened,args=(ctx,m.event,0,0),gap=0)==7 and m.nodes[page]['anim_hint']==SPLIT_HINT
    # Artist View: List is rows, never the flow: no split when open, nor on Return (it closed to Search with one).
    m=at_theme('1',CoverflowMachine); m.handlers[syms['widget_set_prop_str']]='widget_set_prop_str'; m.config['ARTISTCF']='2'
    dq=m.deque(m.albums[:2]); m.top=m.node('window','artistinfo_page'); m.stack=[m.top]
    assert m.call(address=payload_syms['coverflow_artist'],args=(dq,0,0,0),gap=0)==1; page=m.top
    for t,f,ctx in m.nodes[page]['handlers']:
        if t==O['EVT_WINDOW_OPEN']: m.call(address=f,args=(ctx,m.event,0,0),gap=0)
    assert m.nodes[page]['anim_hint']=='' and not m.nodes[page].get('open_anim_hint')
    # So are Go to Album's and Era's one album's tracks (coverflow_goto_album).
    m=at_theme('1',CoverflowMachine); m.handlers[syms['widget_set_prop_str']]='widget_set_prop_str'; top=m.top
    assert m.call(address=payload_syms['coverflow_goto_album'],args=(m.albums[0],0,0,0),gap=0)==1 and m.top!=top
    assert m.nodes[m.top]['anim_hint']=='' and not m.nodes[m.top].get('open_anim_hint')
split_cut_in(); passed()
# Now Playing takes one hint for both directions, unless disabled in Appearance.
PLAYING_HINT='htranslate(duration=200,easing=sin_inout)'
for hint in (PLAYING_HINT,OTHER_HINT):
    m=motion_machine('1')
    if hint!=PLAYING_HINT: set_hint(m,'playing',hint)
    np=motion_load(m,'playing_page')
    assert m.nodes[np]['anim_hint']==hint and not {'open_anim_hint','close_anim_hint'}&set(m.nodes[np])
m=motion_machine('1'); m.config['NPANIM']='0'; np=motion_load(m,'playing_page')
assert not {'anim_hint','open_anim_hint','close_anim_hint'}&set(m.nodes[np]); passed()
# The list under Now Playing draws its held row while Now Playing slides out.
def under_np(hint):
    q=vol_np(); vol_closed(q)
    if hint: q.nodes[q.win]['anim_hint']=hint
    w,_=q.page_list(3); q.paint(w); assert q.call()==11 and q.selected(w)==1; q.word(w+O['W_PARENT'],q.top); q.word(q.top+O['W_PARENT'],q.wm)
    q.top=q.win; bare(q); q.strokes=[]; q.paint(w,gap=0); return q,w
q,w=under_np(OTHER_HINT); assert q.drawn() and q.selected(w)==1
q,w=under_np(None); assert not q.drawn(); passed()
# Dialogs show at once under Classic: a confirm, add to playlist and the hold menu take no hint, and keep their dim as the asset has it.
for name in DIALOGS:
    m=motion_machine('1'); d=motion_load(m,name,'dialog',highlight='default(alpha=200)')
    assert 'anim_hint' not in m.nodes[d] and m.nodes[d]['highlight']=='default(alpha=200)' and hint_writes(m)==0,name
passed()
LOCK_CLOSE='slide_left(duration=200,easing=cubic_out)'  # saverscreen_page's, stock's
# Reduce Motion: a page's own slide goes at its load, Now Playing and Cover Flow take none, and a page that has none is not touched.
def still_windows():
    for t in '0123':
        m=motion_machine(t); m.config['REDUCEMOTION']='1'; motion_over(m,'home_page')
        assert m.nodes[motion_load(m,'localmusic/albuminfo_page',anim_hint=ASSET_HINT)]['anim_hint']=='',t
        assert not any('anim_hint' in m.nodes[w] for w in (motion_load(m,'playing_page'),motion_load(m,'wifi_page'),motion_open(m,'coverflow_page'),motion_open(m,'shuffle_page'))),t
        # the lock screen slides away by a close hint of its own, and has no other
        for on in '10':
            m=motion_machine(t); m.config['REDUCEMOTION']=on; lock=m.nodes[motion_load(m,'saverscreen_page',close_anim_hint=LOCK_CLOSE)]
            assert lock['close_anim_hint']==('' if on=='1' else LOCK_CLOSE) and 'anim_hint' not in lock,(t,on)
    # An artist's covers then cut in with no hint to take back, and Return closes them at once.
    m=at_theme('1',CoverflowMachine); m.handlers[syms['widget_set_prop_str']]='widget_set_prop_str'; m.config.update(ARTISTCF='1',REDUCEMOTION='1')
    dq=m.deque(m.albums[:2]); m.top=m.node('window','artistinfo_page'); m.stack=[m.top]
    assert m.call(address=payload_syms['coverflow_artist'],args=(dq,0,0,0),gap=0)==1
    for t,f,ctx in m.nodes[m.top]['handlers']:
        if t==O['EVT_WINDOW_OPEN']: m.call(address=f,args=(ctx,m.event,0,0),gap=0)
    assert not any(m.nodes[m.top].get(k) for k in ('anim_hint','open_anim_hint','close_anim_hint'))
still_windows(); passed()
# The volume dialog is no window slide, and a dialog not named here stays as it is.
m=motion_machine('1'); d=motion_load(m,'dialog/volume_dialog','dialog'); assert 'anim_hint' not in m.nodes[d]
m=motion_machine('1'); d=motion_load(m,'dialog/other_dialog','dialog',highlight='default(alpha=200)'); assert 'anim_hint' not in m.nodes[d] and m.nodes[d]['highlight']=='default(alpha=200)'; passed()
# The artist veil keeps the theme's hint: cleared to open unseen, the push back for its own Return.
SETUP[:]=[classic_light]
try: am=ArtistCoverflow(page='localclass_page',cls=0xff01,rows=2)
finally: SETUP.clear()
am.handed=[]; am.config['ARTISTCF']='1'; am.split=[am.song('Baroness'),am.song('STP')]; am.word(am.row(1)+O['REC_ALBUM'],am.string('Other album'))
for r in am.split: am.word(r+O['REC_ALBUM_ARTIST'],am.get(r+O['REC_NAME']))
am.found=[am.split[0]]; am.artist_page('artistinfo_page'); am.nodes[am.top]['anim_hint']=OTHER_HINT
am.call(address=HOOKS['load_localartist_list'][0],args=(1,0,0,0),gap=0); assert am.nodes[am.top]['anim_hint']==''
am.advance(0); assert am.handed==[1] and am.nodes[am.top]['anim_hint']==OTHER_HINT; passed()
# A sliding page of ours holds wheel ticks as a stock page does.
m=motion_machine('1'); p=motion_open(m,'shuffle_page'); m.nodes[p]['anim_hint']=ASSET_HINT
w,es=m.page_list(10); m.top=p; m.nodes[p]['children']=[w]; m.word(w+O['W_PARENT'],p); m.paint(w); m.animating=1
for gap in (1000,20,20): assert m.call(gap=gap)==11
assert m.selected(w)==0; m.animating=0
for i in (1,2,3): m.advance(O['HOLD_POLL_MS']); assert m.selected(w)==i
assert not m.timers; passed()
# Minimal writes a hint only for Now Playing and Cover Flow.
for t in ('0',):
    m=motion_machine(t); hints=0; motion_over(m,'home_page')
    for n,kw in (('playing_page',{}),('localmusic/albuminfo_page',{'anim_hint':ASSET_HINT}),*((n,{'highlight':'default(alpha=200)'}) for n in (*DIALOGS,*EXTRA))):
        motion_load(m,n,**kw); hints+=hint_writes(m)
    motion_open(m,'shuffle_page'); hints+=hint_writes(m); assert hints==1,t
    assert m.nodes[motion_open(m,'coverflow_page')]['anim_hint']==SPLIT_HINT,t
passed()
# The Library rows follow the constructor's live body and icon x, whichever group the audit gave them.
m=ShuffleMachine(); m.record_syscalls(); m.handlers[int(manifest['patch_symbols']['stock_ui_load_trampoline'],16)]='stock_ui_load'
set_value(m,SITES[0x539060],60); set_value(m,SITES[0x539198],6)
m.call(address=load,args=(m.string('system_bar'),0,0,0),gap=0)
stock=[m.node('list_item') for _ in range(11)]; view=m.node('scroll_view','scroll_view_localmusic',stock); m.top=m.node('window','localmusic_page',[view])
assert m.call(address=HOOKS['localmusic_page_init'][0],args=(m.top,5,0,0),gap=0)==0
button=m.nodes[m.nodes[view]['children'][0]]['children'][0]; icon=m.nodes[button]['children'][0]
assert m.get(button+O['W_H'])==60 and m.get(icon+O['W_X'])==6; passed()
# Classic's Library is text whatever Row Art says (ROWART 0 or 1): 32 px rows, no icon; the label starts at text_x (20), the
# button at 20. The Library's constructor sites take the set's lib_ values; Albums' (0x4a6b50) keep 52 px with Row Art on,
# 32 off: Row Art decides the album covers alone.
for lra,lalbum in (('0',32),('1',52)):
    SETUP[:]=[lambda k: classic_light(k).config.update(ROWART=lra)]; lm=ShuffleMachine(); SETUP.clear(); classic_light_on(lm,rowart=lra)  # its constructor reads THEME
    lstock=[lm.node('list_item') for _ in range(11)]; lv=lm.node('scroll_view','scroll_view_localmusic',lstock)
    lm.top=lm.node('window','localmusic_page',[lv])
    assert lm.call(address=HOOKS['localmusic_page_init'][0],args=(lm.top,5,0,0),gap=0)==0
    lbutton=lm.nodes[lm.nodes[lv]['children'][0]]['children'][0]; lkids=lm.nodes[lbutton]['children']
    assert lm.get(lbutton+O['W_H'])==32,lra
    assert lm.get(0x539060)&0xffff==32 and lm.get(0x4a6b50)&0xffff==lalbum,lra
passed()
# ... and stock's own rows (0x539028: an icon at x 8, a label at x 72, list_into at x 282, all the row's height) take
# the same route as the added ones: no row shows an icon, every label starts at text_x on screen (the button sits at 20)
# and its right edge stays, Row Art on or off.
for lra in ('0','1'):
    lm,lbuttons=library_page(lra); lkids=library_labels(lm,lbuttons); assert len(lkids)>11
    for lb,ll in zip(lbuttons,lkids):
        lleading=lm.nodes[lb]['children'][:lm.nodes[lb]['children'].index(ll)]
        assert not [c for c in lleading if lm.nodes[c]['visible']],lm.nodes[ll].get('text')
        assert signed(lm.get(lb+O['W_X']))+signed(lm.get(ll+O['W_X']))==20,lm.nodes[ll].get('text')
    assert {m_x+m_w for m_x,m_w in [(signed(lm.get(ll+O['W_X'])),lm.get(ll+O['W_W'])) for ll in lkids if lm.nodes[ll].get('text','').startswith('Row')]}=={325}
passed()
# Every Library label, stock's and the added ones, Row Art on and off, takes the list titles' role: Classic's face
# at title_px. Classic's stay the style's.
for lra in ('1','0'):
    lm,lbuttons=library_page(lra)
    for ll in library_labels(lm,lbuttons):
        for st_ in ('normal','focused','disable'):
            assert (lm.nodes[ll].get(f'style:{st_}:font_name'),lm.nodes[ll].get(f'style:{st_}:font_size'))==('classic-light',27),(lra,st_,lm.nodes[ll].get('text'))
lm=ShuffleMachine(); lm.config['THEME']='1'; lstock=[lm.node('list_item') for _ in range(11)]
lv=lm.node('scroll_view','scroll_view_localmusic',lstock); lm.top=lm.node('window','localmusic_page',[lv])
assert lm.call(address=HOOKS['localmusic_page_init'][0],args=(lm.top,5,0,0),gap=0)==0
assert not [k for n in lm.nodes.values() for k in n if str(k).endswith('font_name')]; passed()
m=ShuffleMachine(); m.found=[m.song(f'T{i}') for i in range(130)]
m.word(m.found[1]+O['REC_ARTIST'],0)  # untagged: the count alone
slots=[(fnv('/p/T3'),5),(fnv('/p/T1'),2),(fnv('/p/T7'),5)]+[(fnv(f'/p/T{i}'),1) for i in range(8,130)]
m.counts=b''.join(struct.pack('<2I',*e) for e in slots).ljust(8*O['PLAYS_SLOTS'],b'\0')
m.calls=[]
assert m.call(address=f,args=(ctx,m.event,0,0),gap=0,count=50_000_000)==0; m.page=m.top
# Only the counted songs' rows are read, uncopied: a pass over songtable's ids and paths, then those rows by id, scoped
# to music there. A copy of the whole library OOM-killed demo on a 47,000-song library.
reads=[m.text(c[2]) for c in m.calls if c[0] in ('toolsQueryDbTable','dbquery')]
assert not called('getAllMusic') and len(reads)==2 and reads[0]=='select id,fileurl,time from songtable'
assert reads[1].startswith('select * from songtable not indexed where id in (')
assert reads[1].endswith(f") and {MUSIC_WHERE.replace(LIBRARY_SCOPE,'1')} order by time_create desc,id")  # no scope rules
assert sorted(map(int,re.search(r'in \(([\d,]*)\)',reads[1])[1].split(',')))==[1,3,7]+list(range(8,130))
assert not [c for c in m.calls if c[0] in ('deque_init_copy','deque_assign')]
assert m.names(m.get(syms['tools_pdeq_directory']))==['staged']
ranked=['T3','T7','T1']+[f'T{i}' for i in range(8,130)][:O['PLAYS_TOP']-3]
# Each 64px row: the title over its artist (when tagged) and play count, in 16px stock grey.
details=['Artist · 5 plays','Artist · 5 plays','2 plays']+['Artist · 1 play']*(O['PLAYS_TOP']-3)
assert m.texts()==['Most Played']+[x for p in zip(ranked,details) for x in p]
rows=m.nodes[m.find('scroll_view')]['children']; assert len(rows)==O['PLAYS_TOP']
assert [(m.get(rows[1]+O['W_Y']),m.get(rows[1]+O['W_H']))]==[(64,64)]
title,detail=m.nodes[rows[1]]['children']
assert m.nodes[title]['style']==m.nodes[detail]['style'] and m.nodes[title]['style']=='s_scrlabel_white20l' and m.get(title+O['W_Y'])+m.get(title+O['W_H'])<=m.get(detail+O['W_Y'])
assert m.nodes[detail]['style:normal:text_color']==-0x555556 and m.nodes[detail]['style:normal:font_size']==16
assert m.get(detail+O['W_Y'])+m.get(detail+O['W_H'])<=64
r=m.nodes[m.find('scroll_view')]['children'][2]; g,c=m.handler(r,O['EVT_CLICK'])
assert m.call(address=g,args=(c,m.event,0,0),gap=0)==0
assert m.queued==ranked and m.plays==[('playing_page',m.plays[0][1],2,0xf001,2)] and not called('config_playmode'); passed()
# A Play/Pause hold on a row opens the song menu, as Coverflow's tracks do, over the ranked list.
m.handlers[syms['navigator_to']]='q:navigator_to'; view=m.find('scroll_view'); m.paint(view); m.call()
m.press(100); assert m.hold()==11 and m.nodes[m.title]['text']=='T7' and m.release()==0
assert m.labels()==['Play Next','Add to Queue','Add to Favourites','Go to Artist','Start Selection']; passed()
# Opened again, the kept tracks are ranked again without reading the library; a library change reads it again.
m.close(); m.found=m.found[:8]; m.calls=[]
assert m.call(address=f,args=(ctx,m.event,0,0),gap=0,count=50_000_000)==0 and not called('toolsQueryDbTable')
m.page=m.top; assert m.texts()==['Most Played']+[x for p in zip(ranked,details) for x in p]
m.close(); m.calls=[]; m.rescan(); m.calls=[]
assert m.call(address=f,args=(ctx,m.event,0,0),gap=0,count=50_000_000)==0 and called('toolsQueryDbTable')
m.page=m.top; assert m.texts()==['Most Played']+[x for p in zip(ranked[:3],details[:3]) for x in p]; passed()
# Without memory for the fetch's SQL (songs_by_id's calloc refused, as test/playback.py refuses songs_by_path's), the
# whole library is read once, as getAllMusic(3) gives it, and ranked the same.
m=FetchRefused(); m.found=[m.song(f'T{i}') for i in range(130)]; m.word(m.found[1]+O['REC_ARTIST'],0)
m.counts=b''.join(struct.pack('<2I',*e) for e in slots).ljust(8*O['PLAYS_SLOTS'],b'\0'); m.calls=[]
assert m.call(address=f,args=(ctx,m.event,0,0),gap=0,count=50_000_000)==0; m.page=m.top
assert m.refused==1 and [c[0] for c in called('getAllMusic')]==[3]
assert m.texts()==['Most Played']+[x for p in zip(ranked,details) for x in p]; passed()

# View Queue on a shuffle (Now Playing's hold menu, Up Next's list): the playing track first here (nothing played
# yet), marked and selected, then the next. A Play/Pause hold on a row plays its track next, a move, not Play Next's
# copy, the queue as it was; the rows are taken again with the pick after the playing row, the selection there, with
# no menu, toast or play/pause. A row already next stays there; playback is not touched; once the queue changes
# under the page a hold says so and takes the rows again from the live queue, the playing row selected.
m=CoverflowMachine(page='playing_page',pos=1); q=m.deque([m.song(c) for c in 'ABCDE'])
m.word(syms['mcl_pdeqplaylist'],q); m.word(O['MCL_POOL'],m.deque(list(range(5)),'int'))
assert m.call(address=payload_syms['playback_set'],args=(0,1,0,0),gap=0)==1
m.press(10); assert m.hold()==11 and 'Up Next' not in m.labels(); m.release()
m.pick(m.labels().index('View Queue')); m.advance(0); m.page=m.top; assert m.nodes[m.page]['name']=='upnext_page'
now,*up=m.texts()[1::2]; assert now=='\u25b6 B' and len(up)==4 and 'B' not in up and m.texts()[0]=='View Queue'
view=m.find('scroll_view'); m.paint(view); assert m.selected(view)==0
m.call(); m.call(); assert m.selected(view)==2
m.press(20); assert m.hold()==11 and m.release()==0 and not m.toasts
want=[now,up[1],up[0]]+up[2:]; assert m.texts()[1::2]==want and m.names()==list('ABCDE') and m.mcl('MCL_POS')==1
view=m.find('scroll_view'); assert m.selected(view)==1 and not m.playback() and m.top==m.page
m.paint(view); m.call(O['KEY_NEXT']); assert m.selected(view)==2
m.call(O['KEY_PREV']); assert m.selected(view)==1
toasts=len(m.toasts); m.press(30); assert m.hold()==11 and m.release()==0 and len(m.toasts)==toasts
assert m.texts()[1::2]==want and m.names()==list('ABCDE')
m.deqs[q][1][4]=m.song('F'); m.call(O['KEY_NEXT']); toasts=len(m.toasts)
m.press(40); assert m.hold()==11 and m.release()==0 and len(m.toasts)==toasts+1 and m.toasts[-1][3]=='Queue changed'
fresh=m.texts()[1::2]; assert fresh[:2]==[now,up[1]] and 'F' in fresh and 'E' not in fresh and m.selected(m.find('scroll_view'))==0
m.close(); passed()

# Ratings (ratings.c rate_*): 5 hearts are stock's My Fav, 1-4 kept in /mnt/data/ringnav-ratings by listen_key with
# the hearts in its low three bits. Now Playing's heart: stock's click (0x540488, bound to img_fav with the window) is
# swapped for one telling a tap, stock's toggle that leaves nothing kept, from a RATE_HOLD_MS hold, which opens the
# picker: five of the heart's images on a dark panel, the wheel moving the rating, Centre saving and Return leaving it.
m=RateMachine()
# Bound: stock's click off img_fav, the payload's click and press on, the fill hidden; nothing read yet beyond the file.
assert ('widget_off_by_func',m.fav,O['EVT_CLICK'],FAV_CLICK) in m.calls and m.badge() is None and m.panel() is None
assert [t for t,f,ctx in m.nodes[m.fav]['handlers']]==[O['EVT_CLICK'],O['EVT_POINTER_DOWN']]
assert m.nodes[m.nodes[m.get(m.fav+O['W_PARENT'])]['children'][-1]]['sensitive']==0; passed()  # the fill leaves the heart its taps
# A tap is stock's heart: B (playing) into My Fav, nothing kept; again, out. Its click returns 0, as stock's:
# a STOP would skip the slide_view's own release and leave its grab on the window.
assert m.tap()==0 and m.favs=={'B'} and m.nodes[m.fav]['image']=='play_fav' and m.kept()==[]
assert m.tap()==0 and m.favs==set(); passed()
# A press shorter than the hold, then its click: still the tap.
def aborts(): return [c for c in m.calls if c[0]=='widget_dispatch_event_to_target_recursive' and m.get(c[2])==O['EVT_POINTER_ABORT']]
m.calls=[]; m.heart(O['RATE_HOLD_MS']-1); assert m.panel() is None and not aborts() and m.tap(press=False)==0 and m.favs=={'B'}; passed()
# A hold opens the picker on 5 (My Fav), aborting the press so the slide_view drops its grab; its release's click does nothing.
m.calls=[]; m.heart(); assert m.hearts()==['play_fav']*5 and m.caption()=='5 of 5' and [c[1] for c in aborts()]==[m.np]
assert m.tap(press=False)==0 and m.favs=={'B'}; passed()
# The wheel moves the rating within 0-5; Return leaves it as it was.
m.top=m.np
for k,want in ((O['KEY_NEXT'],5),(O['KEY_PREV'],4),(O['KEY_PREV'],3)): assert m.call(k)==11
assert m.hearts()==['play_fav']*3+['play_unfav']*2 and m.caption()=='3 of 5' and m.favs=={'B'}
assert m.call(O['KEY_RETURN'])==11 and m.panel() is None and m.favs=={'B'} and m.kept()==[]; passed()
# Centre saves 3: My Fav out through stock's own click, 3 kept, the fill on the empty heart.
m.heart()
for _ in range(2): m.call(O['KEY_PREV'])
assert m.call(O['KEY_CENTER'])==11 and m.panel() is None and m.favs==set()
assert m.kept()==[(key_of('B')&~7)|3] and m.badge()=='3'; passed()
# Down to 0 clears it; a tap on the third heart saves 3 again; a tap on the heart (into My Fav) leaves nothing kept.
m.heart()
for _ in range(4): m.call(O['KEY_PREV'])
assert m.caption()=='Unrated' and m.hearts()==['play_unfav']*5
m.call(O['KEY_CENTER']); assert m.kept()==[] and m.badge() is None and m.favs==set()
m.heart(); p=m.panel(); assert m.nodes[p]['sensitive']==1; heart=[h for h in m.nodes[p]['children'] if m.nodes[h]['type']=='image'][2]
# The hold's own release lands on the picker, which opened under the finger: with no press on a heart, or one within
# RATE_SETTLE_MS of the opening, it picks nothing (#303). A press after that and its click are the tap.
f,ctx=m.handler(heart,O['EVT_CLICK']); d,dctx=m.handler(heart,O['EVT_POINTER_DOWN'])
assert m.call(address=f,args=(ctx,m.event,0,0),gap=0)==11 and m.panel()==p and m.kept()==[]
m.call(address=d,args=(dctx,m.event,0,0),gap=0); assert m.call(address=f,args=(ctx,m.event,0,0),gap=0)==11 and m.panel()==p and m.kept()==[]
m.now+=400; m.call(address=d,args=(dctx,m.event,0,0),gap=0); m.call(address=f,args=(ctx,m.event,0,0),gap=0)
assert m.panel() is None and m.nodes[p]['sensitive']==0 and m.kept()==[(key_of('B')&~7)|3] and m.badge()=='3'
assert m.tap()==0 and m.favs=={'B'} and m.kept()==[] and m.badge() is None; passed()
# A tap or a saved rating makes the card's copy due, 5 s on; a picker left unsaved doesn't.
rc_due=payload_syms['rc_due']; m.word(rc_due,0); m.heart(); m.call(O['KEY_RETURN']); assert not m.get(rc_due)
assert m.tap()==0 and m.get(rc_due)==1
m.word(rc_due,0); m.heart(); m.call(O['KEY_NEXT']); m.call(O['KEY_CENTER']); assert m.get(rc_due)==1 and m.kept()==[(key_of('B')&~7)|1]
assert m.tap()==0 and m.favs=={'B'} and m.kept()==[]; passed()
# Kept across boots; the fill follows the playing track on the UI tick.
assert m.tap()==0 and m.favs==set(); m.heart(); m.call(O['KEY_NEXT']); m.call(O['KEY_NEXT']); m.call(O['KEY_CENTER'])
m2=RateMachine(m.files['/mnt/data/ringnav-ratings']); assert m2.badge()=='2'
m2.word(O['MCL_POS'],0); m2.advance(500); assert m2.badge() is None; passed()
# Hold Play/Pause on Now Playing: Rate last, with the hearts, and no Next/Previous album outside Shuffle Albums/Folders; its row opens the same picker.
m2.word(O['MCL_POS'],1); m2.handlers[syms['navigator_to']]='q:navigator_to'; m2.press(100)
assert m2.hold()==11 and m2.labels()[-2:]==['Group by: Album','Rate  ♥♥♡♡♡'] and m2.release()==0
m2.pick(len(m2.labels())-1); m2.advance(0); m2.top=m2.np; assert m2.caption()=='2 of 5' and m2.call(O['KEY_RETURN'])==11; passed()
# More…: last, below Rate, while Now Playing has its img_more; its row clicks that as a tap would
m3=RateMachine(); more=m3.node('image','img_more'); m3.nodes[m3.np]['children'].append(more); m3.word(more+O['W_PARENT'],m3.np)
m3.handlers[syms['navigator_to']]='q:navigator_to'; m3.press(100)
assert m3.hold()==11 and m3.labels()[-2:]==['Rate','More…'] and m3.release()==0
m3.pick(len(m3.labels())-1); m3.advance(0)
assert [m3.get(c[2]) for c in m3.dispatched() if c[1]==more]==[O['EVT_CLICK']]; passed()
# Ratings: Top Rated (4-5), Loved (5), All Rated and Disliked (1), most hearts first, then title order.
m=RateMachine(b''.join(struct.pack('<I',(fnv(path)&~7)|h) for path,h in (('/p/A',1),('/mnt/mmc/Audiobooks/C.m4b',4),('/mnt/mmc/Podcasts/E.mp3',2))).ljust(4*O['RATE_SLOTS'],b'\0'))
m.found=[m.song(n) for n in ('A','B','C','D','E')]; m.fav_songs=[m.song('D')]
m.word(m.found[2]+O['REC_PATH'],m.string('/mnt/mmc/Audiobooks/C.m4b'))
m.word(m.found[4]+O['REC_PATH'],m.string('/mnt/mmc/Podcasts/E.mp3'))
m.top=m.node('window','localmusic_page'); view=m.node('scroll_view','scroll_view_localmusic',[m.node('list_item') for _ in range(11)])
m.nodes[m.top]['children']=[view]; m.call(address=HOOKS['localmusic_page_init'][0],args=(m.top,5,0,0),gap=0)
f,ctx=m.handler(m.nodes[m.nodes[view]['children'][9]]['children'][0],O['EVT_CLICK'])
assert m.call(address=f,args=(ctx,m.event,0,0),gap=0)==0; menu=m.top; m.page=menu
assert m.nodes[menu]['name']=='ratings_page' and m.texts()==['Ratings','Top Rated','Loved','Albums','Artists','All Rated','Disliked']
want={0:['D','C'],1:['D'],2:['D','C','E','A'],3:['A']}
hearts={'D':'♥♥♥♥♥','C':'♥♥♥♥♡','E':'♥♥♡♡♡','A':'♥♡♡♡♡'}
for i,names in want.items():
    row=m.nodes[m.find('scroll_view',menu)]['children'][i+2*(i>=2)]; g,c=m.handler(row,O['EVT_CLICK'])  # Albums and Artists aside
    assert m.call(address=g,args=(c,m.event,0,0),gap=0,count=50_000_000)==0; m.page=m.top
    assert m.nodes[m.page]['name']=='rated_page'
    assert [c for c in m.calls if c[0]=='getAllMusic'][-1][1:]==(0,0)
    assert m.texts()==[('Top Rated','Loved','All Rated','Disliked')[i]]+[x for n in names for x in (n,hearts[n]+' · Artist')],m.texts()
    if i==2:  # a row plays the list from there, as a library queue
        r=m.nodes[m.find('scroll_view')]['children'][1]; g,c=m.handler(r,O['EVT_CLICK'])
        assert m.call(address=g,args=(c,m.event,0,0),gap=0)==0 and m.queued==names and m.plays[-1][2:]==(1,0xf001,2)
    m.close(); m.page=menu
m.found=[m.song('Z')]; m.fav_songs=[]; m.calls=[]; row=m.nodes[m.find('scroll_view',menu)]['children'][0]; g,c=m.handler(row,O['EVT_CLICK'])
m.call(address=g,args=(c,m.event,0,0),gap=0); m.page=m.top
assert m.texts()==['Top Rated','No songs yet','Hold the heart on Now Playing to rate']; passed()
# A Ratings list's cost, in payload instructions: each song looks itself up in My Fav's keys and in the kept, each
# sorted, not in every rated one. 1,000 songs, 250 My Fav rows and 250 kept, 12 of each in the library (so few rows
# are built), All Rated: 626,420 measured, where walking every rated key took 6,265,139 (12 a song and key).
names=[f'S{i}' for i in range(1000)]; kept=[*names[500:512],*(f'K{i}' for i in range(238))]
m=RateMachine(b''.join(struct.pack('<I',(key_of(n)&~7)|1+i%4) for i,n in enumerate(kept)).ljust(4*O['RATE_SLOTS'],b'\0'))
m.found=[m.song(n) for n in names]; m.fav_songs=[m.song(n) for n in [*names[:12],*(f'F{i}' for i in range(238))]]
m.call(address=payload_syms['ratings_menu'],args=(0,m.event,0,0),gap=0); menu=m.top
g,c=m.handler(m.nodes[m.find('scroll_view',menu)]['children'][4],O['EVT_CLICK'])
cost=[0]; hook=m.u.hook_add(UC_HOOK_CODE,lambda *a: cost.__setitem__(0,cost[0]+1),begin=BASE,end=SCRATCH-1)
assert m.call(address=g,args=(c,m.event,0,0),gap=0,count=50_000_000)==0; m.u.hook_del(hook); m.page=m.top
assert m.texts()[:3]==['All Rated','S0','♥♥♥♥♥ · Artist'] and len(m.texts())==1+2*24,m.texts()
assert cost[0]<1_000_000,cost
cost_line('ratings list 1000 songs 500 rated',cost[0]); passed()

# Long Songs: over LONG_SONG_S, longest first, whatever Scan Song Durations is. Each file is statted on a worker and
# one whose signature the cache lacks probed once by TagLib (a CUE track with both ends among them: the file's length
# serves its other tracks), kept by path key in the shared duration cache; 0 for an unreadable file.
cached=duration_cache(('/p/E',1200))
m=built_with(RateMachine,dict(HIDELONG='0')); m.files[DUR_CACHE]=cached
m.found=[m.song(n) for n in 'ABCDE']; m.word(m.found[2]+O['REC_CUE_END'],900)
m.lengths={'/p/A':700,'/p/B':300}
m.top=m.node('window','localmusic_page'); view=m.node('scroll_view','scroll_view_localmusic',[m.node('list_item') for _ in range(11)])
m.nodes[m.top]['children']=[view]; m.call(address=HOOKS['localmusic_page_init'][0],args=(m.top,5,0,0),gap=0)
f,ctx=m.handler(m.nodes[m.nodes[view]['children'][15]]['children'][0],O['EVT_CLICK'])
assert m.call(address=f,args=(ctx,m.event,0,0),gap=0)==0; m.page=m.top
assert m.nodes[m.page]['name']=='longsongs_page' and m.texts()==['Measuring songs…','Cancel'] and len(m.threads)==1
worker,arg=m.threads[0]; assert m.call(address=worker,args=(arg,0,0,0),gap=0)==0 and sorted(m.probed)==['/p/A','/p/B','/p/C','/p/D']
m.advance(250)
want=['Long Songs','E','Artist · 20:00','C','Artist · 15:00','A','Artist · 11:40']
assert m.texts()==want,m.texts()
saved=duration_pairs(m.files[DUR_CACHE],['/p/'+n for n in 'ABCDE']); assert saved=={'/p/A':700,'/p/B':300,'/p/C':0,'/p/D':0,'/p/E':1200}
r=m.nodes[m.find('scroll_view')]['children'][2]; g,c=m.handler(r,O['EVT_CLICK'])
assert m.call(address=g,args=(c,m.event,0,0),gap=0)==0 and m.queued==['E','C','A']; passed()
# Again: a whole pass covered this library, so no worker: the list at once. Cancel keeps what was measured.
m.close(); m.probed=[]; m.threads=[]; m.call(address=f,args=(ctx,m.event,0,0),gap=0); m.page=m.top
assert not m.threads and not m.probed and m.texts()==want; m.close(); passed()
m=built_with(RateMachine,dict(HIDELONG='0')); m.found=[m.song(n) for n in 'AB']; m.lengths={'/p/A':700,'/p/B':900}
m.top=m.node('window','localmusic_page'); view=m.node('scroll_view','scroll_view_localmusic',[m.node('list_item') for _ in range(11)])
m.nodes[m.top]['children']=[view]; m.call(address=HOOKS['localmusic_page_init'][0],args=(m.top,5,0,0),gap=0)
f,ctx=m.handler(m.nodes[m.nodes[view]['children'][15]]['children'][0],O['EVT_CLICK']); m.call(address=f,args=(ctx,m.event,0,0),gap=0); m.page=m.top
cancel=m.nodes[m.find('scroll_view')]['children'][0]; g,c=m.handler(cancel,O['EVT_CLICK']); m.call(address=g,args=(c,m.event,0,0),gap=0)
worker,arg=m.threads[0]; m.call(address=worker,args=(arg,0,0,0),gap=0); assert m.probed==[]  # cancelled before the first
m.advance(250); assert m.texts()==['Long Songs','No songs over 10 minutes'] and m.joins==[77]; passed()
# Two CUE tracks to the end of one file probe it once and keep one cache entry.
m=built_with(RateMachine,dict(HIDELONG='0')); m.found=[m.song('A'),m.song('A')]; m.lengths={'/p/A':1300}; m.word(m.found[1]+O['REC_CUE_START'],600)
m.top=m.node('window','localmusic_page'); view=m.node('scroll_view','scroll_view_localmusic',[m.node('list_item') for _ in range(11)])
m.nodes[m.top]['children']=[view]; m.call(address=HOOKS['localmusic_page_init'][0],args=(m.top,5,0,0),gap=0)
f,ctx=m.handler(m.nodes[m.nodes[view]['children'][15]]['children'][0],O['EVT_CLICK']); m.call(address=f,args=(ctx,m.event,0,0),gap=0); m.page=m.top
worker,arg=m.threads[0]; m.call(address=worker,args=(arg,0,0,0),gap=0); m.advance(250)
assert duration_pairs(m.files[DUR_CACHE],['/p/A'])=={'/p/A':1300} and len(m.files[DUR_CACHE])==8+24 and m.probed==['/p/A']
assert m.texts()==['Long Songs','A','Artist · 21:40','A','Artist · 11:40']; passed()

# Upload Scrobbles: the second-last row, above Update Library, only with an account in the card's .scrobble.ini (a
# ListenBrainz token or all four Last.fm keys). Without Wi-Fi it only says so; otherwise scrobble.c's thread
# starts, a second press finds it running, and a timer reports the result once the thread ends.
m=ShuffleMachine(); m.config.update(USER='u',PASSWORD='p',API_KEY='k')  # no API_SECRET: no row
view=m.node('scroll_view','scroll_view_localmusic',[m.node('list_item') for _ in range(11)]); m.top=m.node('window','localmusic_page',[view])
assert m.call(address=HOOKS['localmusic_page_init'][0],args=(m.top,5,0,0),gap=0)==0 and len(m.nodes[view]['children'])==19
assert ('/mnt/mmc/.q2/data/scrobble.ini','LASTFM','API_SECRET','') in m.config_reads
m.config['TOKEN']='tok'; m.nodes[view]['children']=[m.node('list_item') for _ in range(11)]
assert m.call(address=HOOKS['localmusic_page_init'][0],args=(m.top,5,0,0),gap=0)==0 and len(m.nodes[view]['children'])==20
button=m.nodes[m.nodes[view]['children'][-2]]['children'][0]; icon,label=m.nodes[button]['children']
assert m.nodes[icon]['image']=='local_scrobble' and m.nodes[label]['text']=='Upload Scrobbles' and not m.nodes[button].get('name')
library_geometry(m,m.nodes[view]['children'][-2])
f,ctx=m.handler(button,O['EVT_CLICK'])
assert m.call(address=f,args=(ctx,m.event,0,0),gap=0)==0 and m.toasts[-1][3]=='Connect to Wi-Fi first' and not m.threads
m.wifi=3; assert m.call(address=f,args=(ctx,m.event,0,0),gap=0)==0 and m.toasts[-1][3]=='Uploading scrobbles' and len(m.threads)==1
assert m.call(address=f,args=(ctx,m.event,0,0),gap=0)==0 and m.toasts[-1][3]=='Already uploading' and len(m.threads)==1
m.advance(2000); assert m.toasts[-1][3]=='Already uploading' and not m.joins  # still uploading
worker,arg=m.threads[0]; assert m.call(address=worker,args=(arg,0,0,0),gap=0)==0  # no log on the card
m.advance(600); assert m.toasts[-1][3]=='Nothing to upload' and m.joins==[77] and not m.timers; passed()
# [SCROBBLE] AUTO=1 (scrobble_auto): the oldest unsent listen waits 3 h, 4 min less per listen, never under 1 h.
auto=lambda n: m.call(address=payload_syms['scrobble_auto_ms'],args=(n,0,0,0),gap=0)
assert [auto(n)//60000 for n in (0,1,10,30,31,1000)]==[180,176,140,60,60,60]; passed()


# thumb reads the header first: a PNG over 1024 px, or a progressive JPEG over 1024 px, goes to ffmpeg alone, as
# stock would decode it whole in demo (#216); a smaller one, or a baseline JPEG of any size, stays with stock.
heads={'/mnt/mmc/a/a.png':(png_head(4000,4000),1),'/mnt/mmc/a/b.png':(png_head(1024,1024),0),'/mnt/mmc/a/c.jpg':(frame_jpeg(0xc2,3000,3000),1),
       '/mnt/mmc/a/d.jpg':(frame_jpeg(0xc2,1024,1024),0),'/mnt/mmc/a/e.jpg':(frame_jpeg(0xc0,4000,4000),0)}
thumb_m=ThumbMachine({p:d for p,(d,_) in heads.items()})
for p,(_,ff) in heads.items():
    thumb_m.thumbs=[]; thumb_m.forks=0  # ffmpeg's fork refused, so thumb answers 0
    assert thumb_m.call(address=ps['thumb'],args=(thumb_m.string(p),thumb_m.string('/tmp/x.jpg'),160,160),gap=0,count=5_000_000)==1-ff,p
    assert (len(thumb_m.thumbs),thumb_m.forks)==(1-ff,ff),p
passed()
