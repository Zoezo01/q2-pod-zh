"""Show Sample Rate on the Q2 (patch/samplerate.c in the firmware's build): the live reading's two questions that
test/unit/test_samplerate.py's host build answers with a stub (is the output Bluetooth, is the playing song DSD), and
the text the status bar's tick keeps. That file has the parsing and the text themselves."""
import ctypes as C

import pytest

from test_onlinematch import Queue, records  # noqa: F401  the play queue and its songs

HEADPHONE, BLUETOOTH, USB = 0, 1, 2  # mclGetOutputWay


class Pcm:
    """Card 0's playback PCM as /proc/asound shows it open at a rate and format, RUNNING; no other card. The output
    way is the headphone jack's until a test sets another. An open's first read gives its file, the next 0."""
    def __init__(self, fw, rate=44100, fmt=b'S32_LE'):
        self.rate, self.fmt, self.way, self.open, self.fds = rate, fmt, HEADPHONE, {}, 2
        fw.mock('fw_open', self.opened)
        fw.mock('fw_read', self.read)
        fw.mock('fw_close', lambda fd, *_: self.open.pop(fd, None) and 0)
        fw.mock('mclGetOutputWay', lambda *_: self.way)
        fw.mock('mclGetPlayStatus', lambda *_: 2)
        self.now = fw.fn('sr_now', C.c_int, C.c_int, C.c_char_p, C.c_uint)

    def opened(self, path, *_):
        text = {b'/proc/asound/card0/pcm0p/sub0/hw_params': b'access: RW_INTERLEAVED\nformat: %s\nrate: %d (%d/1)\n'
                % (self.fmt, self.rate, self.rate),
                b'/proc/asound/card0/pcm0p/sub0/status': b'state: RUNNING\n'}.get(C.string_at(path))
        if text is None:
            return -1
        self.fds += 1
        self.open[self.fds] = [text]
        return self.fds

    def read(self, fd, buf, size, *_):
        data = self.open[fd].pop()[:size] if self.open[fd] else b''
        C.memmove(buf, data, len(data))
        return len(data)

    def text(self, mode=1):
        """The bar's text for a read: sr_now's answer is its length, and it leaves no file open behind it."""
        buf = C.create_string_buffer(16)
        assert self.now(mode, buf, len(buf)) == len(buf.value) and not self.open
        return buf.value


def test_bluetooth_shows_no_rate(fw):
    pcm = Pcm(fw)
    assert pcm.text() == b'44.1k'
    pcm.way = USB
    assert pcm.text() == b'44.1k'
    pcm.way = BLUETOOTH  # the PCM still open underneath: a USB DAC's display shows only what comes over its cable
    assert pcm.text() == b''
    pcm.way = HEADPHONE
    assert pcm.text() == b'44.1k' and pcm.text(mode=0) == b''  # and none with Show Sample Rate off


@pytest.mark.parametrize('rate, name, text', [
    (176400, b'x.dsf', b'DSD64'), (176400, b'x.DFF', b'DSD64'), (176400, b'x.ISO', b'DSD64'),  # in any case
    (176400, b'x.Dsf', b'DSD64'),
    (176400, b'x.flac.dsf', b'DSD64'),      # the last extension is the file's
    (352800, b'x.dsf', b'DSD128'),          # 16 DSD bits a frame: the rate over 44,100, times 16
    (88200, b'x.dsf', b'88.2k'),            # under 176.4 kHz no PCM carries DoP: the player made PCM of it
    (176400, b'x.flac', b'176.4k'), (176400, b'x.dsf.flac', b'176.4k'), (176400, b'x.dsfx', b'176.4k'),
    (176400, b'dsf', b'176.4k')])           # a name with no extension
def test_a_dsd_song_on_a_fast_pcm_reads_as_dsd(fw, mcl, records, rate, name, text):
    """DoP (docs/internals.md, Sample rate in the status bar): the playing song's file decides, not the PCM's format,
    which is the same 32-bit PCM for a FLAC at that rate."""
    pcm, pcm_text = Pcm(fw, rate), b'%sk' % str(rate / 1000).encode()
    Queue(fw, mcl, [records.song(b'/mnt/mmc/A/a.flac'), records.song(b'/mnt/mmc/A/' + name)], pos=1)
    assert pcm.text() == text
    mcl.pos = 0  # the FLAC before it plays
    assert pcm.text() == pcm_text
    mcl.pos = 2  # past the queue's end: no song
    assert pcm.text() == pcm_text


def test_dop_uses_the_active_output_and_ignores_a_stopped_queue(fw, mcl, records):
    pcm = Pcm(fw, 705600)
    Queue(fw, mcl, [records.song(b'/mnt/mmc/a.dsf')], pos=0)
    assert pcm.text() == b'705.6k'
    pcm.way = USB
    assert pcm.text() == b'DSD256'
    fw.mock('mclGetPlayStatus', lambda *_: 1)
    assert pcm.text() == b'705.6k'


def test_no_queue_is_no_dsd_song(fw, mcl):
    assert Pcm(fw, 352800).text() == b'352.8k'


def test_the_ticks_read_says_when_the_text_changes(fw):
    """bar_rate_stale: 1 only when the text differs from the last read's, so the bar repaints then and not each
    second."""
    pcm, stale = Pcm(fw), fw.fn('bar_rate_stale', C.c_int)
    setting = fw.var('sr_setting', C.c_int)
    # pod_value reads the config on its first call, so the setting is written after it
    assert stale() == 0  # Show Sample Rate off: no text, as before
    setting.value = 1
    assert (stale(), stale()) == (1, 0)
    pcm.rate = 96000
    assert (stale(), stale()) == (1, 0)
    pcm.way = BLUETOOTH
    assert (stale(), stale()) == (1, 0)  # the text goes: one repaint takes it off the bar
    pcm.way = HEADPHONE
    assert (stale(), stale()) == (1, 0)
    setting.value = 0
    assert (stale(), stale()) == (1, 0)  # switched off: the text goes the same way
    assert not pcm.open  # the tick's reads close their files too
