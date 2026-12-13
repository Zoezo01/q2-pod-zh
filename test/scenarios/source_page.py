"""A card app as Now Playing's source (patch/source.c): its page in the flat layout and in Classic's."""
from q2emu import *

SRC_STATE='/tmp/q2-fm.state'
class SourceMachine(SpotMachine):
    """SpotMachine's clock, thumbnailer and output, with the card app fm's socket answering."""
    def hook(self,u,address,size,unused):
        if self.handlers.get(address,'')=='s:connect@GLIBC_2.0':
            b=u.reg_read(REGS[1]); assert self.text(b+2)=='/tmp/q2-fm.sock'
            self.calls.append(('connect',0,b,0)); self.returns(0,clobber=True); return
        return super().hook(u,address,size,unused)
    def open(self):
        self.calls=[]
        self.call(address=payload_syms['source_open'],args=(0,self.string('FM'),0,0),gap=0,count=5_000_000)
        self.page=self.top; assert self.nodes[self.page]['name']=='sourcenp_page'
        return self.nodes[self.page]['children'][:2]
    def say_playing(self,cover=1):
        """fm's status file says playing, as poll_one hands it over (behind a newline, as state_read reads it), its cover beside it."""
        raw=(f'\nstate=playing\ntrack=t1\ntitle=Song\nartist=A, B\nalbum=LP\nduration=200000\nposition=10000\n'
             f'at={self.now+500}\ncover={cover}\ncodec=MP3\nbitrate=128\n')
        self.files[SRC_STATE+'.jpg']=bytearray(b'cover'); self.calls=[]
        self.call(address=payload_syms['source_poll'],args=(0,self.string('fm'),self.string(raw),0),gap=0,count=5_000_000)
def within(m,x,w):
    while x and x!=w: x=m.get(x+O['W_PARENT']) if m.get(x+O['W_PARENT']) in m.nodes else 0
    return x==w
def shown(m,w): return [m.nodes[x].get('text') for x in m.nodes if m.nodes[x]['type']=='hscroll_label' and x!=w and within(m,x,w) and m.nodes[x].get('text') is not None]

saved=dict(CONFIG)
# Flat: before fm plays the page says Nothing playing; once it plays, the app's name, the cover
# (its art's size), the title, artist and album, the codec and bitrate, and the times.
CONFIG.clear()
m=SourceMachine({}); m.play=1; m.byte(syms['g_volume'],40); info,msg=m.open(); m.advance(0)
assert not m.nodes[info]['visible'] and m.nodes[msg]['visible'] and shown(m,msg)==['Nothing playing']
m.say_playing(); m.advance(250)
assert m.nodes[info]['visible'] and not m.nodes[msg]['visible']
assert shown(m,info)==['FM','Song','A, B','LP','MP3 128 kbps','0:10','-3:10']
assert m.thumbs==[(SRC_STATE+'.jpg','/tmp/q2src.jpg',166,166)] and m.files['/tmp/q2-fm.out']==b'plughw:0,0 h40\n'
m.advance(2500); assert shown(m,info)[5:]==['0:12','-3:08'] and len(m.thumbs)==1; m.close(); passed()
# Classic (stream_ipod): the local page's places, the cover at the art's width; the
# app's name and the play state left to the title bar.
CONFIG.clear(); CONFIG.update(THEME='1',LIGHT='0')
c=SourceMachine({}); c.play=1; c.top=c.node('window','home_page'); cinfo,_=c.open(); c.say_playing(); c.advance(250)
A=O['NP_IPOD_ART']; rows={c.nodes[w].get('text'):w for w in c.nodes if c.nodes[w]['type']=='hscroll_label' and within(c,w,cinfo)}
assert c.thumbs==[(SRC_STATE+'.jpg','/tmp/q2src.jpg',A,A)]
assert [wbox(c,rows[t]) for t in ('Song','A, B','LP')]==[(O['NP_IPOD_TEXT_X'],O['NP_IPOD_TEXT_Y']+dy,375-16-O['NP_IPOD_TEXT_X'],h) for dy,h in ((0,28),(34,22),(62,22))]
assert (c.nodes[rows['Song']]['style:normal:font_name'],c.nodes[rows['Song']]['style:normal:font_size'])==('classic-light',27)
assert c.nodes[rows['FM']]['visible']==0 and 'MP3 128 kbps' in rows
c.close(); CONFIG.clear(); CONFIG.update(saved); passed()
