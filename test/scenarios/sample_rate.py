"""Show Sample Rate on the status bar (samplerate.c): the tick reads the rate and the bar's paint only draws it, in
the room bar_sync's icons and the clock leave, at the battery number's size and ink."""
from q2emu import *

PCM = {'/proc/asound/card0/pcm0p/sub0/hw_params': (51, b'format: S16_LE\nrate: 96000 (96000/1)\n'),
       '/proc/asound/card0/pcm0p/sub0/status': (52, b'state: RUNNING\n')}


class RateMachine(Machine):
    opened = 0

    def hook(self, u, address, size, unused):
        a, b, c = (u.reg_read(r) for r in (UC_MIPS_REG_A0, UC_MIPS_REG_A1, UC_MIPS_REG_A2))
        if address == syms['open@GLIBC_2.0']:
            self.opened += 1
            return self.returns(PCM.get(self.text(a), (-1,))[0])
        if address == syms['read@GLIBC_2.0'] and a in (51, 52):
            data = next(d for f, d in PCM.values() if f == a)[:c]
            u.mem_write(b, data)
            return self.returns(len(data))
        if address == syms['close@GLIBC_2.0'] and a in (51, 52):
            return self.returns(0)
        return super().hook(u, address, size, unused)

    def box(self, kind, name, geometry, children=(), **props):
        w = self.node(kind, name, children, **props)
        for field, v in zip(('W_X', 'W_Y', 'W_W', 'W_H'), geometry): self.word(w + O[field], v)
        for c in children: self.word(c + O['W_PARENT'], w)
        return w

    def paint(self, w=None):
        self.call(address=HOOKS['widget_on_paint_background'][0], args=(w or self.bar, self.canvas, 0, 0), gap=0)

    def rate(self):
        """The bar painted twice (the slot placed where the row's layout puts it after the first) and its timers run:
        the rate's letters, and whether a third paint with nothing changed armed a repaint."""
        self.paint(); self.word(self.slot + O['W_X'], self.edge - self.get(self.slot + O['W_W'])); self.paint()
        self.advance(0); self.letters = []; self.calls = []; self.paint()
        again = ('timer_add', payload_syms['bar_repaint']) in [c[:2] for c in self.calls]
        return [t for t in self.letters if t['text'] == '96k'], again


def rate_bar(classic, title='Q2 Pod', playing=0, bt=0, wifi=0, **config):
    """A bar as tools/ipod.py lays it out: Classic's title, clock and right-hand group ending 60 px in, or Minimal's
    play state, EQ and Q2 mark, its clock's box and its group ending 10 px in; the rate's switch on."""
    m = RateMachine(); m.mock('strstr@GLIBC_2.0')
    m.config.update(SAMPLERATE='1', **config)
    if classic:  # q2emu's classic_light_boot, the config after Classic's (THEME 3: Classic Modern, on Classic's set)
        classic_light(m); m.config.update(config); m.record_syscalls(lambda page: False)
        m.handlers[int(manifest['patch_symbols']['stock_ui_load_trampoline'], 16)] = 'stock_ui_load'
        m.call(address=HOOKS['ui_loader_load_widget_with_parent'][0], args=(m.string('system_bar'), 0, 0, 0), gap=0)
    if playing: m.handlers.pop(syms['mclGetPlayStatus'], None); m.word(0xa55cc4, 2)
    right = [m.box('image', 'img_bt', (0, 0, 42, 22), image=O_GLYPH, visible=bt), m.box('image', 'img_wifi', (0, 0, 14, 22), visible=wifi),
             m.box('label', 'label_battery', (0, 0, 42, 22), text='50%', visible=0), m.box('view', 'view_battery', (0, 0, 30, 22), visible=0),
             m.box('image', 'img_battery', (0, 0, 26, 22), image='bar_battery')]
    if classic:
        right[2:2] = [m.box('image', 'img_state', (0, 0, 18, 22), visible=0)]
        right.append(m.box('label', 'label_eq', (230, -200, 28, 22)))
        row = m.box('view', 'view_right', (0, 0, 375, 22), right)
        kids = [m.box('hscroll_label', 'label_title', (57, -1, 109, 25), text=title),
                m.box('hscroll_label', 'label_clock', (135, -1, 105, 25)), row]
    else:
        left = m.box('view', 'view_left', (0, 0, 120, 30), [m.box('image', 'img_state', (10, 0, 16, 30), visible=0),
                                                             m.box('label', 'label_eq', (30, 0, 28, 30), visible=0)])
        row = m.box('view', 'view_right', (0, 0, 375, 30), right)
        kids = [left, row, m.box('label', 'label_idle', (10, 0, 28, 30), text='Q2', visible=0),
                m.box('hscroll_label', 'label_clock', (70, 0, 235, 30))]
    m.bar = m.box('window', 'system_bar', (0, 0, 375, 26 if classic else 30), kids)
    m.word(m.bar + O['W_PARENT'], m.wm); m.word(syms['system_bar'], m.bar)
    m.slot, m.edge = named(m, m.bar, 'view_battery'), 315 if classic else 365
    m.call(address=payload_syms['pod_settings'], args=(0, 0, 0, 0), gap=0)
    assert m.call(address=payload_syms['pod_value'], args=(POD['POD_SAMPLERATE'], 0, 0, 0), gap=0) == 1
    return m


def tick(m):
    m.opened = 0
    assert m.call(address=payload_syms['bar_rate_stale'], args=(0, 0, 0, 0), gap=0) == 1 and m.opened
    m.opened = 0


# The tick reads; the bar's paints never open a file. Minimal puts the rate after the Q2 mark, clear of the widest
# clock ("12:59 PM", 80 px at the mock's 10 a character); Classic beside its icons while they leave room, else after
# a short title, and nowhere when the title fills its box. A paint that moves it repaints the bar once.
m = rate_bar(0, TIMETITLE='1')
assert m.rate() == ([], False) and not m.opened  # the switch on, no tick yet: nothing
tick(m); (r,), again = m.rate()
assert r['rect'][0] == 10 + 28 + O['STATUS_GAP'] and r['rect'][2] == 30 and not again and not m.opened, r
passed()
for kw, x in ((dict(), 315 - 29 - O['STATUS_GAP'] - 30), (dict(playing=1, bt=1, wifi=1), 57 + 2 + 60 + O['STATUS_GAP'])):
    m = rate_bar(1, TIMETITLE='1', **kw); tick(m); (r,), again = m.rate()
    assert r['rect'][0] == x and not again and not m.opened, (kw, r)
m.nodes[named(m, m.bar, 'label_title')]['text'] = 'Recently Added Songs'
assert m.rate() == ([], False)
passed()
# On Home the default left-aligned clock replaces the wordmark. The rate fits between it and the battery.
m = rate_bar(0); m.top = m.node('window', 'home_page')
tick(m); (r,), again = m.rate()
assert m.nodes[named(m, m.bar, 'label_clock')]['style:normal:text_align_h'] == 'left'
assert 10 + 80 + O['STATUS_GAP'] <= r['rect'][0] and r['rect'][0] + r['rect'][2] <= m.get(m.slot + O['W_X']) - O['STATUS_GAP']
assert not again and not m.opened
passed()
# Its ink and face are the battery number's (Percent; its size Classic's bar size under Classic's look) in all four
# themes and both halves, and under another theme's Status Bar.
for theme, statusbar in (('9', '0'), ('2', '0'), ('1', '0'), ('3', '0'), ('1', '1'), ('3', '2'), ('2', '3')):
    for light in '01':
        m = rate_bar(theme in '13', THEME=theme, LIGHT=light, BATTERY='1', STATUSBAR=statusbar); tick(m); (r,), _ = m.rate()
        m.letters = []; m.paint(m.slot); pct, = [t for t in m.letters if t['text'] == '50%']
        assert (r['color'], r['font'][0]) == (pct['color'], pct['font'][0]), (theme, light, statusbar, r, pct)
passed()
