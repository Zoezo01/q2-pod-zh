"""The status bar shows the output rate in either gap, with existing widgets taking priority."""
from q2emu import Machine, O, UC_MIPS_REG_A0, UC_MIPS_REG_A1, UC_MIPS_REG_A2, passed, payload_syms, syms


class RateMachine(Machine):
    def hook(self, u, address, size, unused):
        a, b, c = (u.reg_read(r) for r in (UC_MIPS_REG_A0, UC_MIPS_REG_A1, UC_MIPS_REG_A2))
        if address == syms['open@GLIBC_2.0']:
            path = self.text(a)
            if path == '/proc/asound/card0/pcm0p/sub0/hw_params':
                return self.returns(51)
            if path == '/proc/asound/card0/pcm0p/sub0/status':
                return self.returns(52)
        elif address == syms['read@GLIBC_2.0'] and a in (51, 52):
            data = (b'format: S16_LE\nrate: 96000 (96000/1)\n' if a == 51 else b'state: RUNNING\n')[:c]
            u.mem_write(b, data)
            return self.returns(len(data))
        elif address == syms['close@GLIBC_2.0'] and a in (51, 52):
            return self.returns(0)
        elif address == syms['canvas_measure_text']:
            self.char_px = 8 if self.font[1] > 16 else 6
        return super().hook(u, address, size, unused)

    def box(self, kind, name, geometry, children=(), **props):
        widget = self.node(kind, name, children, **props)
        for field, value in zip(('W_X', 'W_Y', 'W_W', 'W_H'), geometry):
            self.word(widget + O[field], value)
        for child in children:
            self.word(child + O['W_PARENT'], widget)
        return widget

    def run(self, fn, *args):
        return self.call(address=payload_syms[fn], args=(args + (0,)*4)[:4], gap=0)

    def rates(self, bar):
        self.letters.clear()
        self.run('bar_rate_paint', bar, self.canvas)
        return self.letters.copy()


for theme, classic in ((0, False), (1, True), (2, False), (3, True)):
    m = RateMachine()
    m.mock('strstr@GLIBC_2.0')
    m.config.update(THEME=str(theme), TIMETITLE='1')
    if classic:
        left = m.box('hscroll_label', 'label_title', (57, -1, 109, 25), text='Q2 Pod')
        clock = m.box('hscroll_label', 'label_clock', (135, -1, 105, 25))
    else:
        left = m.box('label', 'label_idle', (24, 0, 30, 30))
        clock = m.box('hscroll_label', 'label_clock', (146, 0, 83, 30))
    slot = m.box('view', 'view_battery', (304, 0, 30, 22))
    row = m.box('view', 'view_right', (0, 0, 375, 22), [slot])
    bar = m.box('window', 'system_bar', (0, 0, 375, 26 if classic else 30), [left, clock, row])
    m.run('theme')
    m.run('pod_settings')
    m.run('bar_state_sync', bar)
    assert not m.rates(bar), theme  # off by default

    m.word(payload_syms['sr_setting'], 1)
    rate, = m.rates(bar)
    assert rate['text'] == '96k' and rate['font'][1] == 15, (theme, rate)
    assert (rate['rect'][0] > 187) == classic, (theme, rate)

    # Filling the right gap makes Classic use the space after the short visible title,
    # even though the box containing "Q2 Pod" reaches almost to the clock.
    m.word(slot + O['W_X'], 221)
    rate, = m.rates(bar)
    assert rate['rect'][0] < 187, (theme, rate)
    if classic:
        m.nodes[left]['text'] = 'An especially long scrolling title'
    else:
        m.word(left + O['W_W'], 130)
    assert not m.rates(bar), theme

    m.word(slot + O['W_X'], 304)
    rate, = m.rates(bar)
    assert rate['rect'][0] > 187, (theme, rate)
    passed()
