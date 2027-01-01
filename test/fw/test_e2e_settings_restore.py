"""Restore another player's settings without taking its wired or Bluetooth levels."""
import ctypes as C
from configparser import ConfigParser

import pytest

from conftest import POD, pod_value
from test_crossfeed import mix
from test_e2e_system import now_playing, output
from test_navigation import A_MAC, B_MAC, bt_device
from test_setup import BACKUP, CONFIG, CONFIRM, PREFS, reset, saved  # noqa: F401 (fixtures)


def boot_imported(q):
    """Load the file the firmware wrote into the flash model and set the boot volume globals from it, as stock does on
    boot."""
    ini = ConfigParser(interpolation=None)
    ini.read_string(q.flash.files[CONFIG].decode())
    q.flash.ini = {(section.encode(), key.upper().encode()): value.encode()
                   for section in ini.sections() for key, value in ini.items(section)}
    q.power_on()
    q.var('g_maxvolume').value = ini.getint('PLAYSET', 'MAXVOLUME')
    q.var('g_volume').value = ini.getint('PLAYSET', 'VOLUME')


def test_imported_hidden_playback_and_cover_choices_take_effect_on_boot(saved):
    q, said = saved
    files = q.flash.files
    choices = b'XFADESMOOTH=1\nDSEXROOM=0\nCFCARDS=0\nBLUR_1_=7\n'
    files[CONFIG] = PREFS.replace(b'[IPOD]', choices + b'[IPOD]')
    q.tap('Export Settings')
    assert said[-1] == 'Settings saved to SD card'
    local = b'XFADESMOOTH=0\nDSEXROOM=1\nCFCARDS=1\nBLUR_1_=0\n'
    files[CONFIG] = PREFS.replace(b'[IPOD]', local + b'[IPOD]')
    q.tap('Import Settings')
    assert len(q.fw.calls('stock_reboot_trampoline')) == 1
    try:
        boot_imported(q)
        now_playing(q)  # loads the restored theme
        keys = ('POD_XFADE_SMOOTH', 'POD_ROOM', 'POD_CF_CARDS', 'POD_BLUR', 'POD_CF_BLUR', 'POD_POPUP_BLUR')
        assert [pod_value(q.fw, key) for key in keys] == [1, 4, 0, 1, 1, 1]
    finally:
        q.close()


@pytest.mark.parametrize('contrast', [b'', b'DSECONTRAST=0\n', b'DSECONTRAST=2\n'])
@pytest.mark.parametrize('width, smart', [(9, 0), (9, 2), (21, 1)])
def test_restored_spatial_dynamics_off_survives_both_preset_changes(saved, contrast, width, smart):
    q, said = saved
    files = q.flash.files
    choices = (b'SURROUND=1\nDSEXROOM=1\nSTEREOWIDTH=%d\nWIDTHMODE=%d\nDYNAMICS=1\n'
               b'DSEXDSP=81\nDSE1DSP=0\nDSESPDSP=115\nDSEFDSP=8\nDSESTDSP=123\nBLUR_1_=7\nBLUR_4_slate=15\n') % (width, smart) + contrast
    files[CONFIG] = PREFS.replace(b'[IPOD]', choices + b'[IPOD]')
    q.tap('Export Settings')
    assert said[-1] == 'Settings saved to SD card'
    files[CONFIG] = PREFS.replace(b'[IPOD]', b'DSEXDSP=0\nDSE1DSP=125\nBLUR_1_=0\n[IPOD]')
    q.tap('Import Settings')
    assert len(q.fw.calls('stock_reboot_trampoline')) == 1
    assert set(choices.splitlines()) <= set(files[CONFIG].splitlines())
    try:
        boot_imported(q)
        step = q.fw.fn('channel_step', C.c_int, C.c_int)
        studio = 17 if width == 21 else width
        assert pod_value(q.fw, 'POD_ROOM') == 4 and mix(q.fw) == (studio, smart, 2)
        assert pod_value(q.fw, 'POD_CONTRAST') == (int(contrast.split(b'=')[1]) if contrast else 1)
        for expected in (3, 5, 4, 3):
            assert step(POD['POD_ROOM']) and pod_value(q.fw, 'POD_ROOM') == expected
            assert mix(q.fw) == (8 if expected == 3 and width == 21 else studio, 2, 0)
            assert pod_value(q.fw, 'POD_CONTRAST') == (expected != 4)
        assert step(POD['POD_SURROUND']) and mix(q.fw) == (studio, 2, 1)
    finally:
        q.close()


@pytest.mark.parametrize('bias', [b'', b'DSEFBIAS=10\nDSESTBIAS=11\nDSEDIRBIAS=20\nWIDTHBIAS=1\n'])
def test_auto_dynamics_and_width_survive_backup_together(saved, bias):
    q, _ = saved
    files = q.flash.files
    settings = (b'SURROUND=1\nDSEXROOM=3\nSTEREOWIDTH=21\nWIDTHMODE=2\nDYNAMICS=3\n'
                b'DSEFDSP=155\nDSEDIRECT=164\nDSESTDSP=167\n') + bias
    files[CONFIG] = PREFS.replace(b'[IPOD]', settings + b'[IPOD]')
    q.tap('Export Settings')
    files[CONFIG] = PREFS.replace(b'[IPOD]', b'DSEFBIAS=8\nWIDTHBIAS=2\n[IPOD]')
    q.tap('Import Settings')
    assert set(settings.splitlines()) <= set(files[CONFIG].splitlines())
    try:
        boot_imported(q)
        assert mix(q.fw) == (8, 2, 3)
        assert q.fw.fn('width_bias', C.c_int)() == (10 if bias else 0)
        assert q.fw.fn('channel_step', C.c_int, C.c_int)(POD['POD_SURROUND'])
        assert mix(q.fw) == (17, 2, 3)
        assert q.fw.fn('width_bias', C.c_int)() == (1 if bias else 0)
    finally:
        q.close()


def test_importing_room_off_restores_dse_without_a_room(saved):
    q, _ = saved
    files = q.flash.files
    settings = b'SURROUND=1\nDSEXROOM=7\nDSEDIRECT=93\nDSECONTRAST=2\nBLUR_4_slate=15\n'
    files[CONFIG] = PREFS.replace(b'[IPOD]', settings + b'[IPOD]')
    q.tap('Export Settings')
    files[CONFIG] = PREFS
    q.tap('Import Settings')
    assert set(settings.splitlines()) <= set(files[CONFIG].splitlines())
    try:
        boot_imported(q)
        assert pod_value(q.fw, 'POD_ROOM') == 5 and pod_value(q.fw, 'POD_SURROUND') == 1
        assert mix(q.fw) == (9, 0, 2) and pod_value(q.fw, 'POD_CONTRAST') == 2
        step = q.fw.fn('channel_step', C.c_int, C.c_int)
        assert step(POD['POD_SURROUND']) and mix(q.fw) == (9, 0, 0)
        assert step(POD['POD_SURROUND']) and mix(q.fw) == (9, 0, 2)
    finally:
        q.close()


def test_a_changed_motion_tag_keeps_the_old_backup_until_a_clean_export_and_import(saved):
    q, said = saved
    files = q.flash.files
    original = files[BACKUP]
    files[CONFIG] = PREFS.replace(b'[IPOD]', b'REDUCEMOTION=1\n[IPOD]')
    staged = []

    def close(f, *_):
        path, _, written = q.disk.open[f]
        result = q.disk.fclose(f)
        if path == BACKUP + '.tmp' and written is not None and not staged:
            # A different valid tag, with the same size and checksum in the 99-slot layout.
            staged.append(written)
            files[path] = written[:-2] + b'rm'
        return result

    q.fw.mock('fw_fclose', close)
    q.tap('Export Settings')
    assert len(staged) == 1 and len(staged[0]) == 208 and staged[0].endswith(b'RM')
    assert said[-1] == 'Could not export settings' and files[BACKUP] == original
    assert BACKUP + '.tmp' not in files and not q.fw.calls('stock_reboot_trampoline')

    q.tap('Export Settings')
    assert said[-1] == 'Settings saved to SD card' and files[BACKUP] == staged[0]
    files[CONFIG] = PREFS.replace(b'VOLUME=35', b'VOLUME=12')
    q.tap('Import Settings')
    assert len(q.fw.calls('stock_reboot_trampoline')) == 1
    assert b'REDUCEMOTION=1' in files[CONFIG].splitlines() and b'VOLUME=12' in files[CONFIG].splitlines()


@pytest.mark.parametrize('failure', ['rename', 'unmount', 'usb'])
def test_retrying_a_settings_import_restores_the_layout_but_keeps_this_players_levels(saved, monkeypatch, failure):
    q, said = saved
    files = q.flash.files
    # Export a backup from a player that listens at other levels.
    files[CONFIG] = (b'[PLAYSET]\nVOLUME=65\nMAXVOLUME=95\nBT_VOLUME=60\n[SYSSET]\nTIME24H=1\n'
                     b'[Q2POD]\nBTV001122334455=80\nBTVAABBCCDDEEFF=10\n[IPOD]\nNPCENTRED=1\n')
    q.tap('Export Settings')
    assert said == ['Settings saved to SD card'] * 2
    backup = files[BACKUP]

    # The receiving player has its own volume limit and two paired devices. Refuse the first save.
    local = (b'[PLAYSET]\nVOLUME=18\nMAXVOLUME=42\nBT_VOLUME=13\n[SYSSET]\nTIME24H=0\n'
             b'[Q2POD]\nSETUP=0\nBTV001122334455=21\nBTVAABBCCDDEEFF=73\n[IPOD]\nNPCENTRED=0\n')
    files[CONFIG] = local
    # The backup has already been read when the confirmation opens. The card can
    # disappear or pass to USB storage before the listener accepts.
    dialog = q.dialog
    with monkeypatch.context() as fault:
        def interrupt(name):
            if name == CONFIRM:
                if failure == 'unmount':
                    fault.delitem(files, '/proc/mounts')
                elif failure == 'usb':
                    fault.setattr(q.var('g_usblink_status'), 'value', 2)
                else:
                    fault.setattr(q.disk, 'fail_rename', True)
            return dialog(name)

        fault.setattr(q, 'dialog', interrupt)
        q.tap('Import Settings')
    assert said[-1] == 'Could not import settings' and not q.fw.calls('stock_reboot_trampoline')
    assert files[CONFIG] == local and files[BACKUP] == backup and CONFIG + '.new' not in files

    q.tap('Import Settings')
    assert len(q.fw.calls('stock_reboot_trampoline')) == 1 and files[BACKUP] == backup
    try:
        boot_imported(q)
        assert now_playing(q) == b'playing_page_stock'  # the imported centred layout
        # from the imported file: the backup's VOLUME and MAXVOLUME were not taken
        assert q.var('g_volume').value == 18 and q.var('g_maxvolume').value == 42
        assert q.flash.get('Q2POD', 'BTVAABBCCDDEEFF') == '73'  # the import left this device's stored level as it was
        # A remembered level, a remembered level above the local limit, then an unknown device.
        for mac, expected in [(A_MAC, 21), (B_MAC, 42), ('11:22:33:44:55:66', 13)]:
            bt_device(q.fw, mac)
            output(q, 1)
            assert q.var('g_volume').value == expected
            output(q, 0)
            assert q.var('g_volume').value == 18
        assert [args[0] for _, args in q.fw.calls('device_set_volume')] == [21, 18, 42, 18, 13, 18]
    finally:
        q.close()
