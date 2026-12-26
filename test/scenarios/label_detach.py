"""A scrolling label's focus handlers go with its row (marquee.c ringnav_detach_parent), in stock's own widget code."""
from q2emu import *

class WidgetMachine(Machine):
    """Stock's widgets as they are: made, focused and destroyed by its code, on a heap that spoils what is freed."""
    REST=('widget_invalidate','widget_invalidate_force','widget_set_need_update_style','widget_set_need_relayout_children',
          'widget_is_keyboard','log_get_log_level','time_now_ms','timer_remove','timer_remove_all_by_ctx_and_type',
          'idle_exist','idle_remove_all_by_ctx_and_type','widget_destroy_animator','widget_set_state','hscroll_label_stop','log_notify')
    def __init__(self,patched=True):
        super().__init__(patched)
        self.handlers.clear(); self.mock(*self.REST,prefix='rest:')
        for n in ('memset','memcpy','memmove'): self.handlers[syms[n+'@GLIBC_2.0']]=n
        self.handlers[syms['strcmp@GLIBC_2.0']]='tk_strcmp'; self.mock('strlen@GLIBC_2.0','strncpy@GLIBC_2.0')
        self.mock('tk_alloc','tk_calloc','tk_realloc','tk_free',prefix='heap:')
        self.mock('hscroll_label_start','idle_add','widget_is_window_opened','widget_get_window','widget_get_prop_int',prefix='own:')
        self.blocks={}; self.started=[]; self.queued=[]; self.inside={}; self.window=self.alloc()
    def hook(self,u,address,size,_):
        name=self.handlers.get(address,''); a,b,c=(u.reg_read(r) for r in REGS[:3])
        if address in self.inside: return self.returns(self.inside[address](a,b))
        if not name.startswith(('heap:','own:')): return super().hook(u,address,size,_)
        ret=0
        if name in ('heap:tk_alloc','heap:tk_calloc'):
            n=a*b if name=='heap:tk_calloc' else a
            ret=self.alloc(n+16); self.blocks[ret]=n; u.mem_write(ret,bytes(n) if name=='heap:tk_calloc' else b'\xa5'*n)
        elif name=='heap:tk_realloc':
            old=bytes(u.mem_read(a,min(self.blocks[a],b))) if a else b''
            ret=self.alloc(b+16); self.blocks[ret]=b; u.mem_write(ret,old)
            if a: self.free(a)
        elif name=='heap:tk_free':
            if a: self.free(a)
        elif name=='own:hscroll_label_start': self.started.append(a)
        elif name=='own:idle_add': self.queued.append((a,b)); ret=1
        elif name=='own:widget_is_window_opened': ret=1
        elif name=='own:widget_get_window': ret=self.window
        elif name=='own:widget_get_prop_int': ret=3  # WINDOW_STAGE_OPENED: its widgets take the focus
        self.returns(ret,clobber=True)
    def free(self,a):
        n=self.blocks.pop(a)  # a KeyError is a double free
        self.u.mem_write(a,struct.pack('<I',0x42d60000)*(n//4))  # the crash log's: no address in the Q2's map
    def do(self,name,*args): return self.call(address=syms.get(name,name),args=(*args,0,0,0,0)[:4],gap=0,stack=(40,))
    def make(self,kind,parent=0): return self.do(kind+'_create',parent,0,0,300)&0xffffffff
    def idles(self):
        while self.queued: self.do(*self.queued.pop(0))
    def focus(self,w,on=1): return self.do('widget_set_focused_internal',w,on)
    def handlers_of(self,w):
        """(event, context, tag) of each of w's handlers."""
        item=self.get(w+O['W_EMITTER']) and self.get(self.get(w+O['W_EMITTER'])); out=[]
        while item: out.append((self.get(item+O['EMIT_TYPE']),self.get(item),self.get(item+16))); item=self.get(item+O['EMIT_NEXT'])
        return out
    def rows(self,n=3,button=False):
        """A list of n rows, a label in each (in a button in it)."""
        view=self.make('view'); rows=[]
        for _ in range(n):
            row=self.make('list_item',view); rows.append((row,self.make('hscroll_label',self.make('button',row) if button else row)))
        return view,rows

EVENTS=(O['EVT_FOCUS'],O['EVT_BLUR'])
def listens(*labels): return sorted((e,label,label) for label in labels for e in EVENTS)

# A list whose rows are rebuilt while it has the focus: stock keeps the freed labels'
# handlers, and the list's next blur reads one's vtable (q2-crash.log: 0x67e780, from widget_is_instance_of).
for patched in (False,True):
    m=WidgetMachine(patched); view,rows=m.rows(); labels=[label for _,label in rows]
    assert sorted(m.handlers_of(view))==listens(*labels)
    m.focus(rows[0][0]); assert m.get(view+O['W_FOCUS'])&0x80
    m.do('widget_destroy_children',view); m.idles()
    assert sorted(m.handlers_of(view))==([] if patched else listens(*labels))
    if patched: m.focus(view,0); passed(); continue
    try: m.focus(view,0)
    except UcError: assert m.u.reg_read(UC_MIPS_REG_PC)==0x67e780 and m.u.reg_read(UC_MIPS_REG_RA)==0x672cac; passed()
    else: raise AssertionError('stock read no freed label')
# One row of three goes: the others' labels still listen, and the list's own handlers (tag 0) stay, with a child slot
# already emptied too.
m=WidgetMachine(); view,rows=m.rows(); row,gone=rows[1]; kept=[rows[0][1],rows[2][1]]
m.do('widget_on',view,O['EVT_CLICK'],0x1000020,7); m.make('view',row)
m.word(m.get(m.get(row+0x5c)+8)+4,0)  # its children darray's second
m.do('widget_destroy',row); m.idles()
assert sorted(m.handlers_of(view))==sorted([*listens(*kept),(O['EVT_CLICK'],7,0)]); passed()
for label in kept: m.do('hscroll_label_set_only_parent_focus',label,1)
m.focus(rows[0][0]); assert set(m.started)==set(kept); passed()  # and scroll on the list's focus, as before
# A label in a button listens on the row, which outlives a button destroyed alone.
m=WidgetMachine(); view,rows=m.rows(button=True); row,label=rows[0]
assert not m.handlers_of(view) and sorted(m.handlers_of(row))==listens(label)
m.focus(row); m.do('widget_destroy_children',row); m.idles(); assert not m.handlers_of(row); m.focus(row,0); passed()
# The list's own blur rebuilds it: the labels' handlers behind the one running go from under stock's dispatch.
for at in (0,1):  # before the labels' handlers, and after them
    m=WidgetMachine(); view=m.make('view'); ran=[]
    def rebuild(*_): ran.append(1); m.nested(syms['widget_destroy_children'],view); return 0
    m.inside[0x1000020]=rebuild
    if not at: m.do('widget_on',view,O['EVT_BLUR'],0x1000020,0)
    row=m.make('list_item',view); m.make('hscroll_label',row); m.make('hscroll_label',m.make('list_item',view))
    if at: m.do('widget_on',view,O['EVT_BLUR'],0x1000020,0)
    m.focus(row); m.focus(view,0); m.idles()
    assert ran==[1] and m.handlers_of(view)==[(O['EVT_BLUR'],0,0)]; passed()
