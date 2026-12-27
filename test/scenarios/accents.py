"""Accents, stock's reds, Light Mode's flip and the pictures they map."""
from q2emu import *
import q2emu

# Accent (docs/internals.md#accent). The mapping: stock red blended with a neutral becomes the same
# blend of the preset's red tone, alpha kept; greys, other hues and every Crimson color stay.
ps=payload_syms; RED=(0xff,0x14,0x48)
# WCAG contrast of each preset: white text on the bar's top, the progress fill on its track, and
# white on the red tone (Graphite's silver is chosen for its lit look instead; Crimson is stock).
for i,(top,bottom,light,tone,_) in enumerate(ACCENTS[:O['CUSTOM_ACCENT']]):
    pale=perceived(top)>O['GLYPH_LIGHT_MAX']  # Pink: near-black text on it, white on its light tone alone
    assert ratio(0x171717 if pale else 0xffffff,top)>=4.5 and ratio(light,O['TRACK_COLOR'])>=3,i
    assert i in (0,O['CRIMSON'],O['MINIMAL_ACCENT']) or ratio(0xffffff,light if pale else tone)>=3,i
assert ACCENTS[0][:2] == (0x424242, 0x424242)
assert all(top==bottom for top,bottom,*_ in ACCENTS)
assert ratio(O['NP_ARTIST_RGB'], 0) > ratio(0xaaaaaa, 0) >= 7
passed()
def rgba(r,g,b,a=255): return r|g<<8|b<<16|a<<24
def blend(t,k,to,a=255): return rgba(*(round(t*x+k) for x in to),a)
for (preset,accent),column in ((p,c) for p in enumerate(ACCENTS[:O['CUSTOM_ACCENT']]) for c in (2,3)):  # light and red tones
    hi=(accent[column]>>16,accent[column]>>8&255,accent[column]&255)
    same=preset==O['CRIMSON']
    # Red and Burgundy overlap stock red's blends. Image edges are only mapped once,
    # but a slider's final tone passes the style hook again and must stay exact.
    again=accent[0] not in (0xc3281c,0x8f5958)
    assert mapped(color_t(accent[column]),preset,column)==color_t(accent[column])
    for c in (rgba(0,0,0),rgba(255,255,255),rgba(0x80,0x80,0x80),rgba(0x2b,0x2b,0x2b,0x40),  # greys
              rgba(0xff,0x9f,0x0a),rgba(0x16,0x9a,0xa6),rgba(0xff,0,0xff),rgba(0x0a,0x84,0xff),  # other hues
              *(color_t(c) for a in ACCENTS for c in a if a not in (ACCENTS[1],ACCENTS[12]))):  # outside stock red blends
        assert mapped(c,preset,column)==c,(preset,hex(c))
    table=[(rgba(*RED),blend(1,0,hi)),                         # pure red
           (rgba(*RED,0x40),blend(1,0,hi,0x40)),               # translucent #FF144840: alpha kept
           (rgba(0x7f,0x0a,0x24),blend(0.5,0,hi)),             # red on black, half coverage
           (rgba(*(round((x+255)/2) for x in RED)),blend(0.5,127.5,hi)),  # anti-aliased onto white
           (rgba(0x3d,0x19,0x20),blend(0.153,21.6,hi))]        # the pressed tint
    for c,want in table:
        got=mapped(c,preset,column)
        assert (got==c) if same else close(got,want),(preset,hex(c),hex(got),hex(want))
        if not same and again: assert mapped(got,preset,column)==got
    passed()

# Settings: IPOD/ACCENT, HOME and BATTERY come from the stock config.ini once, a missing or bad value
# is the default; the style color hook returns stock values under Crimson and maps under others.
red=color_t(0xff1448); grey=color_t(0x808080)
# Each theme keeps its own accent: Classic CLASSIC_LIGHT_ACCENT (Classic Blue, Cobalt's tones, unless chosen; no
# Ivory), Modern ACCENT (Graphite unless chosen; no Ivory, so MINIMAL_ACCENT not among them), Minimal (no THEME, or 0)
# MINIMAL_ACCENT, whose default draws as Graphite whatever ACCENT holds.
C={'THEME':'1'}; K='CLASSIC_LIGHT_ACCENT'; BLUE=9  # Classic Blue's row
M={'THEME':'2'}
for config,preset in (({},0),({**C,K:'1'},1),({**C,K:'2'},2),({**C,K:'3','HOME':'1'},3),({**C,K:'7'},BLUE),({**C},BLUE),
                      ({**C,K:'15'},BLUE),({**C,K:'4'},4),({**C,K:'5'},5),({**C,K:'6'},6),({**C,K:'9'},BLUE),({'ACCENT':'1'},0),
                      ({'MINIMAL_ACCENT':'1'},1),({'MINIMAL_ACCENT':'6'},6),({'MINIMAL_ACCENT':'7'},0),({'MINIMAL_ACCENT':'8'},8),({**C,K:'8'},8),
                      ({**C,'MINIMAL_ACCENT':'2'},BLUE),({**C,'ACCENT':'2'},BLUE),({'ACCENT':'2','THEME':'0'},0),({'MINIMAL_ACCENT':'2','THEME':'9'},2),  # 9: past the themes, Minimal
                      ({**M,'ACCENT':'1'},1),({**M,'ACCENT':'2'},2),({**M,'ACCENT':'3','HOME':'1'},3),({**M,'ACCENT':'7'},0),({**M},0),
                      ({**M,'ACCENT':'15'},0),({**M,'ACCENT':'10'},10),({**C,K:'10'},10),({'MINIMAL_ACCENT':'10'},10),({**M,'ACCENT':'4'},4),({**M,'ACCENT':'8'},8),({**M,'MINIMAL_ACCENT':'2'},0),({**M,K:'2'},0)):
    m=Machine(); m.config=config
    ret,got,out=style_color(m,red)
    assert ret==out and got==(red if preset==O['CRIMSON'] else color_t(ACCENTS[preset][3])),(config,hex(got))
    # Text takes the red tone, every other color property the light tone (Graphite: silver text,
    # #6E6E6E fills under white text).
    for name in ('highlight_text_color','bg_color','fg_color','border_color','selected_fg_color'):
        want=ACCENTS[preset][3 if name.endswith('text_color') else 2]
        assert style_color(m,red,name)[1]==(red if preset==O['CRIMSON'] else color_t(want)),(config,name)
    assert style_color(m,grey)[1]==grey
    assert len(m.config_reads)==23,m.config_reads  # every key, once, on first use
    passed()
for preset in range(4):
    m=Machine(); m.config['ACCENT']=str(preset); w,rows=m.page_list(3)
    labels=[]
    for row in rows:
        l=m.node('hscroll_label'); m.nodes[row]['children'].append(l); m.word(l+O['W_PARENT'],row); labels.append(l)
    begin(m,w); begin(m,rows[0]); begin(m,labels[0])
    assert style_color(m,0xffffffff)[1]==0xff171717
    assert style_color(m,0xffaaaaaa)[1]==0xff484848
    assert style_color(m,0x66ffffff)[1]==0x66171717
    end(m,labels[0]); end(m,rows[0]); begin(m,rows[1]); begin(m,labels[1])
    assert style_color(m,0xffffffff)[1]==0xffffffff
    end(m,labels[1]); end(m,rows[1]); end(m,w)
    m.call(); begin(m,w); begin(m,labels[0]); assert style_color(m,0xffffffff)[1]==0xffffffff
    begin(m,labels[1]); assert style_color(m,0xffffffff)[1]==0xff171717
    end(m,labels[1]); end(m,w)
    m.touch(); begin(m,w); begin(m,labels[1]); assert style_color(m,0xffffffff)[1]==0xffffffff
    # Unselected metadata takes Minimal's quieter grey; Classic its own second line (dark half: #949294).
    assert style_color(m,0xffaaaaaa)[1]==0xff000000|O['SUDO_MUTED']
    k=Machine(); k.config.update(CLASSIC_LIGHT_ACCENT=str(preset),THEME='1'); kw,_=k.page_list(3); k.touch(); begin(k,kw)
    assert style_color(k,0xffaaaaaa)[1]==0xff949294
    k=Machine(); k.config.update(ACCENT=str(preset),THEME='2'); kw,_=k.page_list(3); k.touch(); begin(k,kw)
    assert style_color(k,0xffaaaaaa)[1]==0xffaaaaaa  # Modern keeps stock's
# Minimal with another accent: its card keeps the rows' own ink, metadata stock's grey there only.
m=Machine(); m.config['MINIMAL_ACCENT']='4'; w,rows=m.page_list(3)
begin(m,w); begin(m,rows[0]); assert style_color(m,0xffffffff)[1]==0xffffffff and style_color(m,0xffaaaaaa)[1]==0xffaaaaaa
end(m,rows[0]); begin(m,rows[1]); assert style_color(m,0xffaaaaaa)[1]==0xff000000|O['SUDO_MUTED']
end(m,rows[1]); end(m,w)
# Modern's coloured bar: the selected row's second line soft white (Cobalt's), in both halves, under its white; Graphite's grey bar keeps stock's.
for light in '01':
    m=Machine(); m.config.update(ACCENT='4',THEME='2',LIGHT=light); w,rows=m.page_list(3)
    begin(m,w); begin(m,rows[0]); assert (style_color(m,0xffaaaaaa)[1],style_color(m,0xffffffff)[1])==(color_t(0xd7e3f7),0xffffffff),light
    end(m,rows[0]); end(m,w)
m=Machine(); m.config.update(ACCENT='0',THEME='2'); w,rows=m.page_list(3)
begin(m,w); begin(m,rows[0]); assert style_color(m,0xffaaaaaa)[1]==0xffaaaaaa
end(m,rows[0]); begin(m,rows[1]); assert style_color(m,0xffaaaaaa)[1]==0xffaaaaaa
end(m,rows[1]); end(m,w)
m=Machine(); view,imgs=home_list(m); begin(m,view)
labels=[m.nodes[m.get(img+O['W_PARENT'])]['children'][0] for img in imgs]
begin(m,labels[0]); assert style_color(m,0xffffffff)[1]==0xffffffff
end(m,labels[0]); begin(m,labels[1]); assert style_color(m,0xffffffff)[1]==0xffaaaaaa
end(m,labels[1]); end(m,view); passed()

# Cover Flow's panel: on the selected row the title and the length are white over the band, in either half; on the others its ink and its muted.
for light,ink,muted in (('0',0xffffffff,0xff949294),('1',0xff000000,0xff6b6d6b)):
    CONFIG['LIGHT']=light; m=classic_light_new(FlipMachine); del CONFIG['LIGHT']; m.open(); m.found=[m.song(f'T{i}') for i in range(3)]; [m.word(r+O['REC_CUE_END'],225) for r in m.found]; m.tracks(0); m.advance(300)
    m.u.hook_add(UC_HOOK_CODE,m.hook,begin=tramp['color'],end=tramp['color'])  # FlipMachine runs fast: a payload address hooks on its own
    view=m.find('scroll_view'); m.word(view+O['W_W'],294); m.paint(view); m.call(); m.paint(view); assert m.selected(view)==1
    for i,want in ((1,(0xffffffff,0xffffffff)),(0,(ink,muted))):
        row=m.nodes[view]['children'][i]; t,dur=m.row_labels(i); begin(m,view); begin(m,row); begin(m,t); got=style_color(m,0xffffffff)[1]; end(m,t); begin(m,dur)
        assert (got,style_color(m,m.nodes[dur]['style:normal:text_color']&0xffffffff)[1])==want,(light,i); end(m,dur); end(m,row); end(m,view)
    passed()
# Decorative action labels may be disabled themselves; availability belongs to the button.
for label_name in ('label_del','label_rename'):
    m=Machine(); label=m.node('hscroll_label',label_name); m.nodes[label]['enable']=0
    button=m.node('button','button',[label]); item=m.node('list_item','item',[button])
    m.word(label+O['W_PARENT'],button); m.word(button+O['W_PARENT'],item)
    for enabled in (1,0,1):
        m.nodes[button]['enable']=enabled
        begin(m,label)
        assert style_color(m,0xffaaaaaa)[1]==(0xffffffff if enabled else 0xff000000|O['SUDO_MUTED'])
    m.nodes[item]['enable']=0; begin(m,label)
    assert style_color(m,0xffffffff)[1]==0xff000000|O['SUDO_MUTED']
passed()

m=Machine(); style_color(m,red)
# config_value passes its default in decimal: SHORTCUT's SETTING_N_SHORTCUT (14) is out of range, so no shortcut
assert m.config_reads==[('/mnt/data/config.ini','IPOD',key,'0') for key in ('ACCENT','HOME','BATTERY','THEME')]+[('/mnt/data/config.ini','IPOD','SHORTCUT','14'),('/mnt/data/config.ini','IPOD','ROUNDED','1'),('/mnt/data/config.ini','IPOD','LIGHT','0'),('/mnt/data/config.ini','IPOD','KEEPLIT','0'),('/mnt/data/config.ini','IPOD','NPCENTRED','0'),('/mnt/data/config.ini','IPOD','KEYTONEHP','0'),('/mnt/data/config.ini','IPOD','SCRUBSINGLE','0'),('/mnt/data/config.ini','IPOD','TIMETITLE','2'),('/mnt/data/config.ini','IPOD','MINIMAL_ACCENT','0'),('/mnt/data/config.ini','IPOD','SHORTCUT_APP','rockbox')]+[('/mnt/data/config.ini','IPOD',key,v) for key,v in (('PINNED_APP',''),('STATUSBAR','0'),('SHOWEQ','1'),('SHOWQ2POD','1'),('CLASSIC_LIGHT_ACCENT','9'),('HOMELIB','1'),('ROWPREVIEW','1'),('ROWART','1'))]+[('/mnt/data/config.ini','Q2POD','BLUR_0_','0')]; passed()
# theme()/scheme(): the active built-in and its scheme, settings read on first use. THEME out of
# range is Minimal; Classic's stored Ivory and an out-of-range CLASSIC_LIGHT_ACCENT are Classic Blue, on Cobalt's
# tones; Modern's stored Ivory and an out-of-range ACCENT are Graphite's scheme; a missing MINIMAL_ACCENT is Graphite, a stored Ivory
# the card (flags 1); Crimson is raw red (flags 2) in each.
K,BLUE='CLASSIC_LIGHT_ACCENT',9  # Classic Blue's row
for config,name,want in (({},'Minimal',0),({'MINIMAL_ACCENT':'7'},'Minimal',7),({'THEME':'1'},'Classic',BLUE),({'THEME':'9','MINIMAL_ACCENT':'3'},'Minimal',3),
                         ({'THEME':'1',K:'7'},'Classic',BLUE),({'THEME':'1',K:'15'},'Classic',BLUE),
                         ({'THEME':'1',K:'1'},'Classic',1),({'MINIMAL_ACCENT':'1'},'Minimal',1),({'THEME':'1',K:'8'},'Classic',8),
                         ({'THEME':'2'},'Modern',0),({'THEME':'2','ACCENT':'7'},'Modern',0),({'THEME':'2','ACCENT':'15'},'Modern',0),
                         ({'THEME':'2','ACCENT':'1'},'Modern',1),({'THEME':'2','ACCENT':'8'},'Modern',8)):
    k=Machine(); k.config=dict(config); k.seed={}
    t=k.call(address=payload_syms['theme'],args=(0,0,0,0),gap=0)&0xffffffff
    assert k.text(k.get(t))==name and len(k.config_reads)==23,config
    s=k.call(address=payload_syms['scheme'],args=(0,0,0,0),gap=0)&0xffffffff
    flags=k.u.mem_read(s+4,1)[0]  # scheme_t: tones @0, flags @4
    assert k.get(s)==payload_syms['accents']+20*want and flags==(1 if name=='Minimal' and want==7 else 2 if want==1 else 0),(config,flags)
passed()
# A paint before any config read draws a built-in theme, never zeroed scratch.
k=Machine(); k.config=dict(THEME='1'); kw,_=k.page_list(5,extent=1000); assert k.config_reads==[]
k.paint(kw); assert len(k.config_reads)==23 and k.bands[0][4]==color_t(0x08a6e7),hex(k.bands[0][4])  # Classic Blue's band's top row: the dark half's, no light rim
k=Machine(); k.config=dict(THEME='2',ACCENT='4'); kw,_=k.page_list(5,extent=1000); assert k.config_reads==[]
k.paint(kw); assert len(k.config_reads)==23 and [k.bands[i][4] for i in (0,1,47)]==[color_t(ACCENTS[4][i]) for i in (4,0,1)]
k=Machine(); k.config={}; kw,_=k.page_list(5,extent=1000); k.paint(kw)
assert not k.bands and k.rounded[-1]['color']==color_t(O['MINIMAL_FILL']); passed()
# THEME=1 is Classic, on its own CLASSIC_LIGHT_ACCENT, whose stored value outside
# Classic's colours (15: none, 7: Ivory) is its default, Classic Blue (Cobalt's tones); Modern's ACCENT is not Classic's.
for config,want in (({},9),({'CLASSIC_LIGHT_ACCENT':'2'},2),({'CLASSIC_LIGHT_ACCENT':'7'},9),({'CLASSIC_LIGHT_ACCENT':'10'},10),({'ACCENT':'2'},9)):
    k=classic_light(Machine()); k.config.update(config)
    t=k.call(address=payload_syms['theme'],args=(0,0,0,0),gap=0)&0xffffffff
    assert k.text(k.get(t))=='Classic' and len(k.config_reads)==23 and [r[2] for r in k.config_reads[15:]]==['STATUSBAR','SHOWEQ','SHOWQ2POD','CLASSIC_LIGHT_ACCENT','HOMELIB','ROWPREVIEW','ROWART','BLUR_1_'],config
    s=k.call(address=payload_syms['scheme'],args=(0,0,0,0),gap=0)&0xffffffff
    assert k.get(s)==payload_syms['accents']+20*want,config
passed()

# Gradients: the leaf's null checks, then the caller's stops mapped (nr @8, stops @0xc).
def gradient(config,stops,same_out=True,vt_get=True,style=True):
    m=Machine(); m.config=config
    out=m.alloc(0x4c); other=m.alloc(0x4c); vt=m.alloc(0x20); st=m.alloc(8)
    m.word(st,vt); m.word(vt+0x18,GET if vt_get else 0)
    def get(u):
        assert u.reg_read(UC_MIPS_REG_T9)==GET and u.reg_read(UC_MIPS_REG_A0)==st and u.reg_read(UC_MIPS_REG_A2)==out
        g=out if same_out else other
        m.word(g+8,len(stops))
        for i,c in enumerate(stops): m.word(g+0xc+8*i,c); m.word(g+0x10+8*i,i)
        m.returns(g)
    m.get_gradient=get
    ret=m.call(address=ps['ringnav_style_gradient'],args=(st if style else 0,0,out,0),gap=0)&0xffffffff
    g=out if same_out else other
    return ret,[m.get(g+0xc+8*i) for i in range(len(stops))],out,other
ret,cols,out,_=gradient({},[red,grey,color_t(0x7f0a24)])
assert ret==out and cols==[color_t(ACCENTS[0][2]),grey,mapped(color_t(0x7f0a24),0,2)]; passed()
assert gradient({'CLASSIC_LIGHT_ACCENT':'1','THEME':'1'},[red,grey])[1]==[red,grey]; passed()
assert gradient({'ACCENT':'1','THEME':'2'},[red,grey])[1]==[red,grey]; passed()
assert gradient({'ACCENT':'1'},[red])[1]==[color_t(ACCENTS[0][2])]; passed()  # Minimal: Graphite
ret,cols,_,other=gradient({},[red],same_out=False); assert ret==other and cols==[red]; passed()
assert gradient({},[red],vt_get=False)[0]==0 and gradient({},[red],style=False)[0]==0; passed()
# Through stock style_get_color, which asks style_get_gradient first for every color: its call
# is left unmapped, so the color hook still gives text the red tone and fills the light tone.
for name,column in (('text_color',3),('bg_color',2)):
    m=Machine(); vt=m.alloc(0x20); st=m.alloc(8); m.word(st,vt); m.word(vt+0x14,0x1000700); m.word(vt+0x18,GET)
    def get(u):
        g=u.reg_read(UC_MIPS_REG_A2); m.word(g+8,1); m.word(g+0xc,red)
        m.returns(g)
    m.get_gradient=get; out=m.alloc(4)
    m.call(address=HOOKS['style_get_color'][0],args=(out,st,m.string(name),0),gap=0)
    assert m.get(out)==color_t(ACCENTS[0][column]),(name,hex(m.get(out))); passed()

# Light Mode: neutral colours flip between LIGHT_PAPER and LIGHT_INK, other hues stay; red takes
# the accent's own tones (Graphite's: its silver, flipped dark), a red tint over black the same
# tint over paper; gradient stops alike.
P,K=O['LIGHT_PAPER'],O['LIGHT_INK']
flipv=lambda v: P-v*(P-K)//255
paper,ink=0xff000000|P*0x010101,0xff000000|K*0x010101
g=flipv(0xd8)*0x010101
for config,text,fill in (({'LIGHT':'1'},g,g),({'LIGHT':'1','MINIMAL_ACCENT':'4'},ACCENTS[4][3],ACCENTS[4][2]),
                         ({'LIGHT':'1','THEME':'2','ACCENT':'1'},ACCENTS[1][3],ACCENTS[1][2])):  # Classic's light half is its own (classic_light cases)
    m=Machine(); m.config=config
    assert style_color(m,red)[1]==color_t(text) and style_color(m,red,'bg_color')[1]==color_t(fill),config
    assert style_color(m,0xff000000)[1]==paper and style_color(m,0xffffffff)[1]==ink and style_color(m,grey)[1]==0xff000000|flipv(0x80)*0x010101
    assert style_color(m,0xffff8000)[1]==0xffff8000  # another hue
    tint=style_color(m,color_t(0x3d1920),'bg_color')[1]  # stock's pressed tint: light now, of the tone
    assert all(c>0x90 for c in tint.to_bytes(4,'little')[:3]),hex(tint)
    assert gradient(config,[0xff000000,0xffffffff])[1]==[paper,ink]; passed()
assert light_image({'LIGHT':'1'},'scover_wait0',False)==bytes([K,K,K,0xff])+bytes(4); passed()
assert light_image({'LIGHT':'1'},'scover_wait0',True)==bytes([0xff,0xff,0xff,0xff,0x44,0x44,0x44,0xff]); passed()
assert light_image({},'scover_wait0',False)==bytes([0xff]*4)+bytes(4); passed()
assert light_image({'LIGHT':'1'},'file:///tmp/coverpic.jpg',False)[:4]==bytes([0xff]*4); passed()
# The lock screen's hint, stock's white marks, stays white over the wallpapers and the dark page in a theme's own
# light half; any other mark takes its ink, and Minimal's Light Mode flips the hint as any mark.
assert light_image({'LIGHT':'1'},'scrsaver_slide',False,classic_light)[:4]==bytes([0xff]*4)
assert light_image({'LIGHT':'1'},'scover_wait0',False,classic_light)[:4]==bytes([0,0,0,0xff])
assert light_image({'LIGHT':'1'},'scrsaver_slide',False)[:4]==bytes([K,K,K,0xff]); passed()
# Gain's switch keeps its white thumb in a theme's own light half, as switch_on and switch_off do; Minimal's Light Mode flips it, as before.
for gain in ('gain_low','gain_high'):
    assert light_image({'LIGHT':'1'},gain,False,classic_light)[:4]==bytes([0xff]*4) and light_image({'LIGHT':'1'},gain,False)[:4]==bytes([K,K,K,0xff])
passed()

hi=ACCENTS[0][3]; want=bytes([hi&255,hi>>8&255,hi>>16,0x80])+bytes([0x80,0x80,0x80,0xff])+b'\xee'*4
assert image({},'switch_on')==[want,want]; passed()
# Q2_TRACE's hook answers: the style hook's colour (the word at v0); the image hook's v0 and the pixels it mapped.
saved,q2emu.TRACE=q2emu.TRACE,io.StringIO(); m=Machine(); m.config={}; style_color(m,color_t(0xff1448))
assert q2emu.TRACE.getvalue().splitlines()[-1]=='ret\tringnav_style_color\t%08x'%color_t(ACCENTS[0][3])
px=image({},'switch_on')
assert q2emu.TRACE.getvalue().splitlines()[-1]=='ret\tringnav_image_add\t00000000\t'+hashlib.sha1(b''.join(px)).hexdigest()[:12]
q2emu.TRACE=saved; passed()
stock=bytes([0x48,0x14,0xff,0x80,0x80,0x80,0x80,0xff])+b'\xee'*4
for config,name,fmt in (({'CLASSIC_LIGHT_ACCENT':'1','THEME':'1'},'switch_on',3),({},'file:///tmp/coverpic.jpg',3),({},'/mnt/mmc/a/cover.jpg',3),
                        ({},'https://resources.tidal.com/images/a/320x320.jpg',3),({},'switch_on',5),
                        ({},'menu_music',3),({'THEME':'1','CLASSIC_LIGHT_ACCENT':'4'},'menu_coverflowdown',3),({'LIGHT':'1'},'menu_folder',3),
                        ({'ACCENT':'1','THEME':'2'},'switch_on',3),({'THEME':'2','ACCENT':'4'},'menu_coverflowdown',3)):  # Home: Carousel's cards
    assert image(config,name,fmt)==[stock,stock],(config,name,fmt); passed()

# Classic and Modern under Square: thumbnails keep their square corners, a playlist's art too.
for t in ('1','2'):
  for name in ('file:///mnt/mmc/.sldp/album0.jpg','file:///mnt/mmc/.coverflow/pl_3_0000abcd_s.jpg'):
    CONFIG.update(THEME=t); m=Machine(); CONFIG.clear(); m.handlers[tramp['image']]='stock_image'
    w,h,stride=60,52,248; bm=m.alloc(0x60); data=m.alloc(stride*h); m.word(bm,w); m.word(bm+4,h); m.word(bm+8,stride)
    m.u.mem_write(bm+0xc,struct.pack('<HH',3,1)); m.word(bm+0x14,data); source=(bytes([47,47,47,255])*w+b'\xee'*8)*h; m.u.mem_write(data,source)
    m.call(address=HOOKS['image_manager_add'][0],args=(0x1000500,m.string(name),bm,0),gap=0)
    assert bytes(m.u.mem_read(data,stride*h))==source,(t,name); passed()
# There the disc placeholders are squared too: a transparent corner takes the top edge's grey, a half
# covered pixel blends onto it, the rest and the row padding stay; Minimal and Modern under Round keep
# the rounded disc, and another image under square art is untouched.
for config,name,square in (({'THEME':'1'},'play_defaultcover',1),({'THEME':'2'},'default_album_flow',1),({'THEME':'2'},'default_album_small',1),
                           ({'THEME':'2','ROUNDED':'1'},'play_defaultcover',0),({},'play_defaultcover',0),({'THEME':'1'},'default_album_home',0)):
  for fmt in (1,2):
    CONFIG.update(config); m=Machine(); CONFIG.clear(); m.handlers[tramp['image']]='stock_image'
    w,h,stride=6,4,32; bm=m.alloc(0x60); data=m.alloc(stride*h); m.word(bm,w); m.word(bm+4,h); m.word(bm+8,stride)
    m.u.mem_write(bm+0xc,struct.pack('<HH',2,fmt)); m.word(bm+0x14,data)
    at=((0,1,2,3),(3,2,1,0))[fmt-1]
    def px(c,a): p=bytearray(4); [p.__setitem__(o,v) for o,v in zip(at,(*c,a))]; return bytes(p)
    tile=px((119,118,117),255); rows=[[tile]*w for _ in range(h)]; rows[0][0]=px((0,0,0),0); rows[3][5]=px((255,255,255),102)
    source=b''.join(b''.join(r)+b'\xee'*8 for r in rows); m.u.mem_write(data,source)
    m.call(address=HOOKS['image_manager_add'][0],args=(0x1000500,m.string(name),bm,0),gap=0)
    out=bytes(m.u.mem_read(data,stride*h)); want=bytearray(source)
    if square:
        want[0:4]=tile; want[3*stride+20:3*stride+24]=px(tuple((255*102+e*153+127)//255 for e in (119,118,117)),255)
        assert m.get(bm+0xc)&1,(config,name)
    assert out==bytes(want),(config,name,fmt,out.hex()); passed()
# Artwork is rounded before caching, including the cached opacity flag. Straight RGB and row
# padding survive; every byte order and an already transparent source corner are supported. A playlist's row art (its
# 2x2 or its own picture, in Cover Flow's cache, the 52 px _s.jpg) is rounded as an album's; Cover Flow's own covers,
# a playlist's 160 px one among them, are not: Cover Flow insets their corners itself.
ROUNDED_ART=('file:///mnt/mmc/.sldp/','file:///mnt/mmc/.coverflow/pl')
for name in ('file:///mnt/mmc/.sldp/album0.jpg', 'file:///tmp/coverpic.jpg',
             'file:///tmp/externpic.jpg', 'file:///tmp/album_tidal.jpg', 'file:///mnt/mmc/photo.jpg',
             'file:///mnt/mmc/.coverflow/pl_3_0000abcd_s.jpg', 'file:///mnt/mmc/.coverflow/plc_3_0000abcd_s.jpg',
             'file:///mnt/mmc/.coverflow/pl_3_0000abcd.jpg', 'file:///mnt/mmc/.coverflow/plc_3_0000abcd.jpg',
             'file:///mnt/mmc/.coverflow/0000abcd.jpg'):
    for fmt in range(1,5):
        m=Machine(); m.handlers[tramp['image']]='stock_image'
        w,h,stride=60,52,248; bm=m.alloc(0x60); data=m.alloc(stride*h)
        m.word(bm,w); m.word(bm+4,h); m.word(bm+8,stride)
        m.u.mem_write(bm+0xc,struct.pack('<HH',3,fmt)); m.word(bm+0x14,data)
        alpha=(3,0,3,0)[fmt-1]
        pixel=bytearray([47]*4); pixel[alpha]=255
        source=bytearray((pixel*w+b'\xee'*8)*h); source[alpha]=0
        m.u.mem_write(data,bytes(source))
        args=(0x1000500,m.string(name),bm,0)
        m.call(address=HOOKS['image_manager_add'][0],args=args,gap=0)
        rounded=bytes(m.u.mem_read(data,stride*h))
        if not name.startswith(ROUNDED_ART) or ('/.coverflow/' in name and not name.endswith('_s.jpg')):
            assert rounded==source and m.get(bm+0xc)&1,name
        else:
            assert not m.get(bm+0xc)&1 and m.get(bm+0xc)&2,name
            assert all(rounded[y*stride+4*x+alpha]==0 for x,y in ((0,0),(w-1,0),(0,h-1),(w-1,h-1)))
            assert rounded[4*(w//2)+alpha]==rounded[(h//2)*stride+alpha]==255
            assert all(rounded[i]==value for i,value in enumerate(source) if i%stride>=w*4 or i%4!=alpha)
            assert any(0<rounded[y*stride+4*x+alpha]<255 for y in range(4) for x in range(4))
            m.call(address=HOOKS['image_manager_add'][0],args=args,gap=0)
            assert bytes(m.u.mem_read(data,stride*h))==rounded
        passed()

def pixels(config,name,colors):
    return [c for c,_ in image_pixels(config,name,[(c,255) for c in colors])]
for preset,config in [(p,c) for p in CLASSIC for c in ({'CLASSIC_LIGHT_ACCENT':str(p),'THEME':'1'},{'ACCENT':str(p),'THEME':'2'})]:
    disc,glyph=pixels(config,'confirm_ok',[0xff1448,0xffffff])
    assert disc==S and glyph==0xffffff and ratio(glyph,disc)>=4.5,(preset,hex(disc))
    disc,glyph=pixels(config,'confirm_cancel',[0xff4871,0xffe4ea])
    assert ratio(glyph,disc)>=4.5 and ratio(disc,0)<ratio(glyph,0),(preset,hex(disc),hex(glyph))
    assert pixels(config,'confirm_okdown',[0x7f0a24])[0]<S  # pressed: darker than the disc
    assert pixels(config,'switch_on',[0xff1448])==[0xff1448 if preset==O['CRIMSON'] else ACCENTS[preset][3]]
    passed()

# Quick settings: the active controls' stock red discs (#FF1448, white glyph, pink anti-aliased
# glyph edges) take the accent's red tone, as everything red does; on a tone brighter than
# GLYPH_LIGHT_MAX (Graphite's silver) the glyph turns CONFIRM_SURFACE so it stays legible, else
# it stays white. Glyph and edges keep 3:1 on the disc and transparent pixels are untouched.
# Inactive (#444444) and disabled discs keep their stock greys, and an active disc reads clearly
# apart from them. The brightness suns, on black rather than a disc, keep the accent's red tone.
disc=[(0xff1448,255),(0xffffff,255),(0xffc0d0,255),(0xff1448,0),(0x000000,0)]  # disc, glyph, glyph edge, transparent
for preset,config in [(p,c) for p in CLASSIC for c in ({'CLASSIC_LIGHT_ACCENT':str(p),'THEME':'1','LIGHT':'0'},{'ACCENT':str(p),'THEME':'2'})]:  # Classic's dark half: Light Mode's tones are tested below
    tone=0xff1448 if preset==O['CRIMSON'] else ACCENTS[preset][3]
    light=preset!=O['CRIMSON'] and perceived(tone)>O['GLYPH_LIGHT_MAX']
    for name in ACTIVE:
        (d,da),(g,ga),(e,ea),*clear=image_pixels(config,name,disc)
        assert d==tone and da==255 and g==(S if light else 0xffffff),(preset,name,hex(d),hex(g))
        assert ratio(g,d)>=3 and ratio(e,d)>=2,(preset,name,hex(d),hex(e))
        assert max(ratio(d,0x444444),ratio(0x444444,d))>=1.5,(preset,name,hex(d))  # reads apart from inactive
        assert [a for _,a in clear]==[0,0],(preset,name)  # transparency kept
    assert light==(preset in (0,10))  # only Graphite's silver and Pink take the dark glyph
    for name in INACTIVE+('drop_highgaindisable','drop_lowgaindisable'):
        grey=[(0x444444,255),(0xffffff,255),(0x5b5b5b,255),(0x222222,255)]
        assert image_pixels(config,name,grey)==grey,(preset,name)
    red=[(0xff1448,255)]
    for name in ('drop_lighleft','drop_lightright','eqdrop_dot','dropdown','xdrop_bt'):
        assert image_pixels(config,name,red)==[(tone,255)],(preset,name)
    # Red under white is a surface and takes the light tone, so the white stays legible (4.5:1
    # on Graphite, not white on silver): a switch's knob, a disc's glyph, or the label over a
    # btn_ image, which holds no white itself. A red mark alone (a tick, the knob-less pixels
    # of the tests above) keeps the red tone, and transparent white is not a glyph.
    lit=0xff1448 if preset==O['CRIMSON'] else ACCENTS[preset][2]
    for name in ('switch_on','add','dec','mulselect'):
        assert image_pixels(config,name,disc[:2])==[(lit,255),(0xffffff,255)] and ratio(0xffffff,lit)>=3,(preset,name)
        assert image_pixels(config,name,[(0xffffff,255),(0xff1448,255)])==[(0xffffff,255),(lit,255)],(preset,name)
    for name in ('btn_enter','btn_red'):
        assert image_pixels(config,name,red)==[(lit,255)],(preset,name)
    # Pressed images (#7F0A24, a disc's glyph #7F7F7F) follow: darker than the same red alone.
    alone=image_pixels(config,'sleepdot',[(0x7f0a24,255)])[0][0]  # Classic empties select (paint_radio's tick)
    for name,px in (('btn_enterdown',[(0x7f0a24,255)]),('add_down',[(0x7f0a24,255),(0x7f7f7f,255)])):
        dim=image_pixels(config,name,px)
        assert dim[1:]==px[1:] and (dim[0][0]<alone if preset in (0,10) else dim[0][0]==alone),(preset,name,hex(dim[0][0]))
    assert image_pixels(config,'sleepdot',red+[(0xffffff,0)])==[(tone,255),(0xffffff,0)],preset
    # The settings rows' category icons keep their stock colours, red ones included (list_into is emptied).
    pink=[(0xcf2f53,255),(0xff1448,255),(0xffffff,255)]
    for name in ('system_netservice','netservice_dlna','wifiset_wifi','display_backlight','system_language'):
        assert image_pixels(config,name,pink)==pink,(preset,name)
    # A cover whose file name starts like an asset stays unmapped.
    assert image_pixels(config,'file:///mnt/mmc/drop_bt.png',red)==red
    # Modern keeps stock's radio rings, in the tone, and list_into's white, grey under Pink (Classic empties both).
    if config['THEME']=='2':
        assert image_pixels(config,'select',red+[(0xffffff,0)])==[(tone,255),(0xffffff,0)],preset
        into=O['MINIMAL_CHEVRON'] if preset==10 else 0xffffff
        assert image_pixels(config,'list_into',[(0xffffff,255),(0xffffff,0)])==[(into,255),(into,0)]
    passed()
# Minimal: the settings icons' discs turn MINIMAL_CHEVRON, their glyphs stay white, edges blend
# by saturation against the disc's, and list_into's ink is MINIMAL_CHEVRON, alpha kept; other
# images take Graphite whatever ACCENT holds.
ink=O['MINIMAL_CHEVRON']
px=[(0xff1448,255),(0xff8aa4,255),(0xffffff,255),(0xff1448,128),(0xffffff,0)]
for icon in (px,[(0x00a0ff,255),(0xffffff,255)],[(0xc425ff,255),(0xffffff,255)]):
    got=image_pixels({},'system_netservice',icon)
    assert got[0]==(ink,255) and (0xffffff,255) in got,got
for config in ({},{'ACCENT':'2'}):
    assert image_pixels(config,'system_netservice',px)==[(ink,255),(0xbcbcbc,255),(0xffffff,255),(ink,128),(0xffffff,0)]
    assert image_pixels(config,'list_into',px)==[(O['MINIMAL_CHEVRON'],a) for _,a in px]
    assert image_pixels(config,'list_delete',[(0xffffff,255),(0xffffff,0)])==[(O['MINIMAL_CHEVRON'],255),(O['MINIMAL_CHEVRON'],0)]
    # Codec badges take SUDO_MUTED, legible on black and on the selected card; other img_ art doesn't.
    assert image_pixels(config,'img_flac',[(0xff1448,255),(0xff1448,0)])==[(O['SUDO_MUTED'],255),(O['SUDO_MUTED'],0)]
    assert image_pixels(config,'img_delete',[(0xff1448,255)])!=[(O['SUDO_MUTED'],255)]
    assert image_pixels({**config,'THEME':'1'},'img_flac',[(0xff1448,255)])!=[(O['SUDO_MUTED'],255)]
    assert image_pixels(config,'switch_on',disc[:2])==[(ACCENTS[0][2],255),(0xffffff,255)]
    assert image_pixels(config,'file:///mnt/mmc/system_netservice',px)==px
    # Active Delete keeps stock's white; the pressed/disabled glyph keeps its grey.
    assert image_pixels(config,'navbar_delete',[(0xffffff,255)])==[(0xffffff,255)]
    assert image_pixels(config,'navbar_deletedown',[(0x777777,255)])==[(0x777777,255)]
    for name in ('navbar_add','home_stream','img_edit','stream_app','tidal_fav_add','play_fav','btn_blue'):
        got=image_pixels(config,name,[(0x158bcd,255),(0xff1448,128),(0xffffff,0)])
        assert all(c>>16 == (c>>8&255) == (c&255) for c,a in got), (name,got)
        assert [a for c,a in got]==[255,128,0]
    # A card app's Streaming icon (addon.c, by its path on the card) greys as stream_app does,
    # its white glyph white and alpha kept; Classic keeps it, and the app's other images stay.
    for name in ('file:///mnt/mmc/.deezer/icon-40.png','file:///mnt/mmc/.deezer/icon.png'):
        got=image_pixels(config,name,[(0xa238ff,255),(0xffffff,255),(0x2800ff,128)])
        assert all(c>>16 == (c>>8&255) == (c&255) for c,a in got) and got[1]==(0xffffff,255),(name,got)
        assert [a for c,a in got]==[255,255,128] and got[0]!=got[2]
        assert image_pixels({**config,'THEME':'1'},name,[(0xa238ff,255)])==[(0xa238ff,255)]
    for name in ('file:///mnt/mmc/.deezer/cover.png','file:///mnt/mmc/Music/icon.png','file:///mnt/mmc/.deezer/icon.png.jpg'):
        assert image_pixels(config,name,[(0xa238ff,255)])==[(0xa238ff,255)],name
    for name in ('local_album','local_shuffle','list_tidal','small_stream','player_playlist'):
        assert image_pixels(config,name,px)==[(ink,255),(0xbcbcbc,255),(0xffffff,255),(ink,128),(0xffffff,0)],name
        grey=[(0x777777,255),(0xffffff,255),(0xbcbcbc,128),(0xffffff,0)]
        assert image_pixels(config,name,grey)==grey,name
    for name in ('default_album_big','play_defaultcover','playlist_default','tidal_user','tidal_shanling',
                 'bar_charge','bar_lowcharge','/mnt/mmc/local_photo.png','https://example.org/play_fav.png'):
        colors=[(0x12a3ce,128),(0xffffff,0)]
        assert image_pixels(config,name,colors)==colors,name
passed()

# Ivory's card is Minimal's alone: Classic with a stored 7 paints and maps images as its default, Classic Blue, and Modern
# as Graphite, dark and light.
for light in ('0','1'):
    for ivory,graphite in (({'THEME':'1','CLASSIC_LIGHT_ACCENT':v,'LIGHT':light} for v in ('7','9')),
                           ({'THEME':'2','ACCENT':v,'LIGHT':light} for v in ('7','0'))):
        assert drawn_list(ivory)==drawn_list(graphite),light
        for name in ('list_into','bt_refresh','list_delete','switch_on','img_flac'):
            assert image_pixels(ivory,name,px)==image_pixels(graphite,name,px),(light,name)
passed()

# Packaged icon pixels: monochrome, alpha preserved and existing grey glyphs unchanged.
for fmt in (1,2,3,4):
    assert image_pixels({},'local_album',px,fmt)==image_pixels({},'local_album',px)
    assert image_pixels({},'stream_app',px,fmt)==image_pixels({},'stream_app',px)
for name in ACTIVE:
    active=image_pixels({},name,disc[:2]); inactive=image_pixels({},INACTIVE[0],[(0x444444,255),(0xffffff,255)])
    assert active==[(0xd8d8d8,255),(S,255)] and inactive==[(0x444444,255),(0xffffff,255)]
    assert ratio(active[0][0],active[1][0])>=3
passed()
